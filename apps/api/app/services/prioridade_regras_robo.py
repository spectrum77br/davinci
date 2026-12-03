"""O robô da prioridade e as regras por dia e horário do produto (M-360): a conta e o registro.

Pedido do dono (03/12/2026): "numa regra específica, vou poder enviar para uma tag de envio, um
produto em determinada hora e depois de determinada hora enviar para outro tag de envio." Vale a
hora em que o pedido ENTROU; a específica vale mais que a geral; sem estoque na 1ª tag, a 2ª. Começa
só registrando: nada daqui troca pedido.

* A CONTA (`decidir`): onde as regras deixam cada item de um pedido e qual regra valeu. Não lê o
  banco e só conhece o saldo pelo `client` e pelo `cache` que recebe, como as contas de hoje
  (services/prioridade_estoque), que ela usa: com os da rodada, a mesma conta serve para trocar de
  verdade (parte 2, M-367).
* OBSERVAR (`observar`): depois das trocas gravadas da rodada de 2 minutos, refaz a rodada numa
  cópia dos saldos de antes delas e grava, em `prioridade_regras_registro`, onde a conta de hoje e
  a das regras deixariam cada item. O produto só com o 1º (ou sem nada) e o pedido Flex ficam fora
  do registro, mas o que a conta de hoje dá a eles sai da cópia. O pedido sem o saldo lido entra no
  registro só com o que é da 1ª vez (o código e a hora), e a conta fica para a próxima rodada.
"""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice, zip_longest
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import BlingOrder, PrioridadeRegraRegistro, Product, ProdutoPrioridadeRegra
from app.services import nf_emissao_gerar
from app.services import prioridade_estoque as prio
from app.services import produto_prioridade as pprio
from app.services.estoque_familia import LOTES_DE_VENDA, irmaos
from app.services.prioridade_estoque_movimentos import pecas_que_mudam
from app.services.produto_prioridade_regras import Regras, _de_linhas

_SP = ZoneInfo("America/Sao_Paulo")
SEM_REGRA = "—"
# Códigos consultados no Bling além dos que a rodada já leu (2 chamadas a cada 100) e o tempo deles:
# sobra para gravar dentro do limite da rodada (prioridade_estoque._OBSERVAR_S).
_CODIGOS_MAX = 100
_CONSULTA_S = 10


# ---------------------------------------------------------------- a conta


@dataclass(frozen=True)
class Destino:
    """Onde a conta das regras deixa um item e a regra que valeu ("—": nenhuma)."""

    codigo: str
    regra: str = SEM_REGRA


def com_regras(codigo: str, regras: Mapping[str, Regras]) -> bool:
    """O número do item (no kit, o da 1ª peça) tem 2º na geral ou específica. Os outros seguem só a
    conta de hoje."""
    info = prio.analisa_codigo(codigo)
    r = regras.get(info[0]) if info else None
    return r is not None and (len(r.geral) > 1 or bool(r.especificas))


def tentativas(
    base: str, regras: Regras, entrada: datetime, ativas: Collection[str]
) -> dict[str, str]:
    """As tags das regras do número, na ordem de tentativa ("sp"), com o nome da regra de cada uma:
    a específica da hora em que o pedido entrou e as da geral. Fica de fora a tag em que o número
    não está em `ativas` (os códigos simples e ativos)."""
    local = entrada.astimezone(_SP)
    hora = local.time().replace(second=0, microsecond=0)  # 11:59:40 conta como 11:59
    ordem = [
        (e.tag, e.texto())
        for e in regras.especificas
        if local.weekday() in e.dias and e.de <= hora <= e.ate
    ]
    ordem += [(tag, f"Geral {i}º") for i, tag in enumerate(regras.geral, 1)]
    nomes: dict[str, str] = {}
    for tag, nome in ordem:
        if base + tag in ativas:
            nomes.setdefault(tag[1:], nome)
    return nomes


async def decidir(
    client,
    cache: dict,
    *,
    qtd_por_codigo: Mapping[str, int],
    entrada: datetime,
    regras: Mapping[str, Regras],
    ativas: Collection[str],
    estoque_unico: bool,
    existentes: set[str],
    reserva: dict[str, int],
    chegada: Collection[str] = (),
) -> dict[str, Destino]:
    """Onde cada item do pedido fica pelas regras, com a hora em que ele entrou. Item sem tag e kit
    com tags misturadas não saem no resultado (não são tocados); .cd e .us ficam onde estão.
    `chegada`: as tags em que o pedido entrou, se ele pode já ter sido trocado (o desempate do
    estoque único é por elas).

    Saldo que o Bling não respondeu levanta `prioridade_estoque._ConsultaFalhouError`: o pedido
    fica para a próxima rodada. Quem chama desconta do `cache` o que o pedido levou."""
    destinos: dict[str, Destino] = {}
    tags: dict[str, dict[str, str]] = {}
    itens: list[tuple[str, str, str, int]] = []
    for cod, qtd in qtd_por_codigo.items():
        info = prio.analisa_codigo(cod)
        if info is None:
            continue
        base, tag = info
        destinos[cod] = Destino(cod)
        if tag in LOTES_DE_VENDA:
            itens.append((cod, base, tag, qtd))
            tags[cod] = tentativas(base, regras.get(base, Regras()), entrada, ativas)

    if estoque_unico and len(itens) > 1:
        plano = await _estoque_so(client, cache, itens, tags, existentes, reserva, chegada)
        if plano is not None:
            alvos = {t["antigo"]: t["alvo"] for t in plano["trocas"]}
            for cod, regra in tags.items():
                destinos[cod] = Destino(alvos.get(cod, cod), regra.get(plano["estoque"], SEM_REGRA))
            return destinos

    # Item a item: a primeira tag das regras com saldo para a quantidade inteira; sem nenhuma, a
    # atual e as irmãs, como hoje. Cada tag precisa cobrir também o que os itens anteriores do
    # pedido levaram para ela.
    levados: dict[str, list[tuple[str, str, str, int]]] = defaultdict(list)
    for item in itens:
        cod, _base, atual, _qtd = item
        ordem = [*tags[cod], atual]
        if prio._redireciona(cod):
            ordem += [i.rsplit(".", 1)[1] for i in irmaos(cod) if i in existentes]
        for tag in ordem:
            if await prio._cobertura(client, cache, [*levados[tag], item], tag, reserva):
                regra_da_tag = tags[cod].get(tag, SEM_REGRA)
                destinos[cod] = Destino(prio.sku_alvo(cod, atual, tag), regra_da_tag)
                if tag != atual:
                    levados[tag].append(item)
                break
    return destinos


async def _estoque_so(
    client,
    cache: dict,
    itens: list[tuple[str, str, str, int]],
    tags: Mapping[str, Mapping[str, str]],
    existentes: set[str],
    reserva: dict[str, int],
    chegada: Collection[str],
) -> dict | None:
    """O pedido inteiro num estoque só: a votação de hoje (`_plano_estoque_unico`) entre as 1ªs tags
    dos itens, depois entre as 2ªs e assim por diante; nenhuma cobre tudo, o resto da conta de hoje
    (o estoque em que já está, o que tem mais peça). None: item a item."""
    atuais = set(chegada) or {tag for _cod, _base, tag, _qtd in itens}
    for nivel in zip_longest(*tags.values()):
        votos = Counter(t for t in nivel if t)
        for n in sorted(set(votos.values()), reverse=True):
            viaveis = [
                plano
                for estoque in sorted(votos)
                if votos[estoque] == n
                and (plano := await prio._cobertura(client, cache, itens, estoque, reserva))
            ]
            if viaveis:
                return max(
                    viaveis, key=lambda p: ({p["estoque"]} == atuais, p["total"], -len(p["trocas"]))
                )
    plano = await prio._plano_estoque_unico(
        client,
        cache,
        qtd_por_codigo={cod: qtd for cod, _base, _tag, qtd in itens},
        mapa={},
        redireciona=prio._redireciona,
        existentes=existentes,
        reserva=reserva,
    )
    if plano is None:  # só há o estoque em que o pedido já está: com tudo nele, não se divide
        plano = await prio._cobertura(client, cache, itens, itens[0][2], reserva)
    return plano if plano and plano.get("estoque") else None


async def ler_regras(session: AsyncSession) -> dict[str, Regras]:
    """As regras de todos os números, como o GET lê as de um (o 1º é a prioridade de hoje)."""
    primeiras = await prio._mapa_prioridades(session)
    linhas: dict[str, list[ProdutoPrioridadeRegra]] = defaultdict(list)
    for r in (await session.execute(select(ProdutoPrioridadeRegra))).scalars():
        linhas[r.sku_base].append(r)
    return {
        base: _de_linhas(primeiras.get(base), linhas.get(base, ()))
        for base in {*primeiras, *linhas}
    }


# ---------------------------------------------------------------- observar


class _Pedido(NamedTuple):
    """Um pedido da rodada, como prioridade_estoque o anotou. `trocas`: as da conta de hoje."""

    numero: str
    bling_id: int
    itens: dict[str, int]
    trocas: list[dict]
    flex: bool
    reserva: dict[str, int]


class _Entrada(NamedTuple):
    """A hora em que o pedido entrou e o que o registro já diz dele: a vez na fila dos saldos (sem a
    conta primeiro, depois o visto há mais tempo) e as tags em que os itens chegaram."""

    hora: datetime
    vez: tuple[bool, datetime]
    chegada: frozenset[str] = frozenset()


def _trocar(saiu: Counter, antigo: str, alvo: str, qtd: int) -> None:
    """A troca de um item no que saiu do saldo de cada peça (negativo: voltou)."""
    saem, entram = pecas_que_mudam(antigo, alvo)
    saiu.update({peca: n * qtd for peca, n in entram.items()})
    saiu.subtract({peca: n * qtd for peca, n in saem.items()})


class _Copia(dict):
    """Os saldos de antes das trocas, menos o que a conta já deu, no lugar do cache da rodada: quem
    lê por `prioridade_estoque._buscar` nunca chega ao Bling. Código sem resposta vale como a
    consulta que falhou.

    O saldo do kit é o da peça que falta primeiro, como no Bling: o fone dividido por todos os kits
    não pode sair do saldo de cada um. Do próprio kit, só vale que ele existe."""

    def __init__(self, lidos: Mapping[str, dict | None]):
        super().__init__(lidos)
        self.saiu: Counter = Counter()

    def __contains__(self, _chave: object) -> bool:
        return True

    def __getitem__(self, chave: str) -> dict | None:
        prod = self.get(chave, prio._FALHOU)
        if prod is None:
            return None  # não há produto
        _saem, pecas = pecas_que_mudam("", chave)
        saldos = {peca: prio._saldo(self.get(peca)) for peca in pecas}
        if prod is prio._FALHOU or None in saldos.values():
            return prio._FALHOU
        return {**prod, "stock": min((saldos[p] - self.saiu[p]) // n for p, n in pecas.items())}


async def observar(vistos: list[tuple]) -> None:
    """Grava onde as regras deixariam os itens da rodada que acabou. `vistos`: o que ela anotou
    (`prioridade_estoque._anotar`), na ordem. Sem as tabelas no banco, não faz nada."""
    visto_em = datetime.now(UTC)
    pedidos: list[_Pedido] = []
    lidos: dict[str, dict | None] = {}
    trocado: Counter = Counter()
    for tipo, *dados in vistos:
        if tipo == "pedido":
            pedidos.append(_Pedido(*dados))
        elif tipo == "trocas":
            for t in dados[0]:
                _trocar(trocado, t["antigo"], t["alvo"], t["qtd"])
        else:
            chave, prod = dados
            if chave not in lidos:
                lidos[chave] = _antes(prod, trocado[chave])

    async with session_scope() as session:
        if not await _tabelas_no_banco(session):
            return
        # O tipo de envio pode chegar depois da 1ª rodada: o Flex não fica no registro.
        if flex := [p.bling_id for p in pedidos if p.flex]:
            await session.execute(
                delete(PrioridadeRegraRegistro).where(PrioridadeRegraRegistro.bling_id.in_(flex))
            )
        regras = await ler_regras(session)
        observados = [
            p for p in pedidos if not p.flex and any(com_regras(c, regras) for c in p.itens)
        ]
        if not observados:
            return
        entradas = await _entradas(session, [p.bling_id for p in observados], visto_em)
        # Com mais códigos do que cabe numa rodada, ninguém fica para trás.
        na_vez = sorted(
            (p for p in observados if p.bling_id in entradas),
            key=lambda p: entradas[p.bling_id].vez,
        )
        codigos = list(dict.fromkeys(c for p in na_vez for c in _codigos(p.itens)))
        ativos, existentes = await _ativos(session, codigos)
        simples = {b + tag for b, r in regras.items() for tag in r.tags}
        ativas = {c for c, p in (await pprio._do_cadastro(session, simples)).items() if p.opcao}
        client = await nf_emissao_gerar._bling_client_opt(session)

    consultar: dict[str, int] = {}
    for c in codigos:
        if c in lidos:
            continue
        if c not in ativos:
            lidos[c] = None  # não há produto nela
        elif (pid := ativos[c]) is not None:
            if "+" in c:
                lidos[c] = {"id": pid, "sku": c}
            else:
                consultar[c] = pid
    saldos = await _consultar(client, dict(islice(consultar.items(), _CODIGOS_MAX)))
    for c, saldo in saldos.items():
        lidos[c] = _antes({"id": ativos[c], "sku": c, "stock": saldo}, trocado[c])

    # Na ordem do robô (o pedido Flex primeiro, depois do mais antigo para o mais novo).
    copia = _Copia(lidos)
    linhas: list[dict] = []
    for p in pedidos:
        hoje = {t["antigo"]: t["alvo"] for t in p.trocas}
        ficam = hoje
        if (entrada := entradas.get(p.bling_id)) is not None:
            destinos: dict[str, Destino] = {}
            try:
                destinos = await decidir(
                    None,
                    copia,
                    qtd_por_codigo=p.itens,
                    entrada=entrada.hora,
                    regras=regras,
                    ativas=ativas,
                    estoque_unico=get_settings().prioridade_pedido_estoque_unico,
                    existentes=existentes,
                    reserva=p.reserva,
                    chegada=entrada.chegada,
                )
            except prio._ConsultaFalhouError:
                pass  # sem saldo lido: a conta fica para a próxima rodada
            else:
                ficam = {cod: d.codigo for cod, d in destinos.items()}
            linhas += [
                {**linha, "entrada_em": entrada.hora, "visto_em": visto_em}
                for linha in _linhas(p, hoje, destinos, regras)
            ]
        for cod, alvo in ficam.items():
            _trocar(copia.saiu, cod, alvo, p.itens[cod])
    if linhas:
        await _gravar(linhas)


def _antes(prod: dict | None, saiu: int) -> dict | None:
    """O produto com o saldo de antes das trocas (sem saldo lido, como está)."""
    if not prod or prod.get("stock") is None:
        return prod
    return {**prod, "stock": float(prod["stock"]) + saiu}


async def _tabelas_no_banco(session: AsyncSession) -> bool:
    nomes = [str(m.__table__) for m in (ProdutoPrioridadeRegra, PrioridadeRegraRegistro)]
    return None not in (await session.execute(select(*map(func.to_regclass, nomes)))).one()


def _codigos(itens: Collection[str]) -> list[str]:
    """Os códigos de que a conta pode precisar: cada item nas tags de venda e, no kit, as peças."""
    codigos: list[str] = []
    for cod in itens:
        info = prio.analisa_codigo(cod)
        if info is not None and info[1] in LOTES_DE_VENDA:
            for lote in sorted(LOTES_DE_VENDA):
                alvo = prio._chave(prio.sku_alvo(cod, info[1], lote))
                codigos += [alvo, *alvo.split("+")]
    return codigos


async def _entradas(
    session: AsyncSession, bling_ids: list[int], agora: datetime
) -> dict[int, _Entrada]:
    """A hora em que cada pedido entrou é a guardada no registro; na 1ª vez, a da linha mais antiga
    dele em `bling_orders` (`data` só tem o dia). O Tirar do painel apaga a linha do item e a que
    fica pode ser mais nova."""
    o, r = BlingOrder, PrioridadeRegraRegistro
    entradas: dict[int, _Entrada] = {}
    for bling_id, criada in await session.execute(
        select(o.bling_id, func.min(o.created_at))
        .where(o.bling_id.in_(bling_ids))
        .group_by(o.bling_id)
    ):
        entradas[bling_id] = _Entrada(criada, (False, agora))
    for bling_id, guardada, feita, visto, skus in await session.execute(
        select(
            r.bling_id,
            func.min(r.entrada_em),
            func.bool_and(r.tag_regras.is_not(None)),
            func.min(r.visto_em),
            func.array_agg(r.sku),
        )
        .where(r.bling_id.in_(bling_ids))
        .group_by(r.bling_id)
    ):
        tags = {info[1] for sku in skus if (info := prio.analisa_codigo(sku))}
        entradas[bling_id] = _Entrada(guardada, (feita, visto), frozenset(tags & LOTES_DE_VENDA))
    return entradas


async def _ativos(
    session: AsyncSession, codigos: Collection[str]
) -> tuple[dict[str, int | None], set[str]]:
    """O id no Bling dos produtos ativos (a situação vazia conta, como em produto_prioridade) e
    quais deles o robô de hoje aceita como lote irmão (só a situação A)."""
    chave = func.lower(func.btrim(Product.sku))
    ativos: dict[str, int | None] = {}
    existentes: set[str] = set()
    for codigo, pid, irmao in await session.execute(
        select(chave, func.max(Product.bling_product_id), func.bool_or(Product.situacao == "A"))
        .where(func.coalesce(Product.situacao, "").in_(("", "A")), chave.in_(codigos))
        .group_by(chave)
    ):
        ativos[codigo] = pid
        if irmao:
            existentes.add(codigo)
    return ativos, existentes


async def _consultar(client, ids: Mapping[str, int]) -> dict[str, float]:
    """O saldo virtual de agora dos códigos que a rodada não leu. O que não respondeu fica fora."""
    if client is None or not ids:
        return {}
    from app.routers.nf import _saldos_bling

    # Sem renovar o token: o limite de tempo poderia cortar a renovação no meio e o DaVinci perderia
    # a conta do Bling. Vencido, a consulta falha e a rodada seguinte do robô renova.
    getattr(client, "creds", {}).pop("refresh_token", None)
    try:
        async with asyncio.timeout(_CONSULTA_S):
            saldos = await _saldos_bling(client, set(ids.values()))
    except TimeoutError:
        return {}
    return {
        c: virtual for c, pid in ids.items() if (virtual := saldos.get(pid, (None,))[0]) is not None
    }


def _linhas(
    p: _Pedido,
    hoje: Mapping[str, str],
    destinos: Mapping[str, Destino],
    regras: Mapping[str, Regras],
) -> list[dict]:
    """As linhas do registro de um pedido: uma por número com regras (no kit, o código inteiro sem
    as tags). O mesmo número em duas tags no pedido vira uma linha só. Sem `destinos` (a conta não
    terminou), só o que é da 1ª vez."""
    por_numero: dict[str, list[str]] = defaultdict(list)
    for cod in p.itens:
        if com_regras(cod, regras):
            por_numero["+".join(prio._base_de(x) for x in cod.split("+"))].append(cod)

    def junto(valores: Iterable[str]) -> str:
        return ", ".join(dict.fromkeys(valores))

    def tags(codigos: Iterable[str]) -> str:
        return junto(info[1] for c in codigos if (info := prio.analisa_codigo(c)))

    return [
        {
            "bling_id": p.bling_id,
            "sku_base": base,
            "numero": p.numero,
            "sku": codigos[0],
            "quantidade": sum(p.itens[c] for c in codigos),
            "tag_hoje": tags(hoje.get(c, c) for c in codigos) if destinos else None,
            "tag_regras": tags(destinos[c].codigo for c in codigos) if destinos else None,
            "regra": junto(destinos[c].regra for c in codigos) if destinos else None,
        }
        for base, codigos in por_numero.items()
    ]


async def _gravar(linhas: list[dict]) -> None:
    """Sempre na mesma ordem e só por cima do visto antes: duas rodadas que se encontram aqui não
    travam uma à outra nem a atrasada apaga a nova. A linha sem a conta só entra se não houver
    outra."""
    r = PrioridadeRegraRegistro
    stmt = pg_insert(r).values(sorted(linhas, key=lambda x: (x["bling_id"], x["sku_base"])))
    async with session_scope() as session:
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[r.bling_id, r.sku_base],
                set_={c: stmt.excluded[c] for c in ("tag_hoje", "tag_regras", "regra", "visto_em")},
                where=and_(
                    stmt.excluded.tag_regras.is_not(None), r.visto_em < stmt.excluded.visto_em
                ),
            )
        )
