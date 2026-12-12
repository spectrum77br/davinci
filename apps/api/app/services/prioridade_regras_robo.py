"""O robô da prioridade e as regras por dia e horário do produto (M-360 e M-367): a conta, a troca e
o registro.

Pedido do dono (03/12/2026): "numa regra específica, vou poder enviar para uma tag de envio, um
produto em determinada hora e depois de determinada hora enviar para outro tag de envio." Vale a
hora em que o pedido ENTROU; a específica vale mais que a geral; sem estoque na 1ª tag, a 2ª. A
chave (`prioridade_regras_modo`) nasce desligada; em "observar", nada daqui troca pedido.

* A CONTA (`decidir`): onde as regras deixam cada item de um pedido e qual regra valeu. Não lê o
  banco e só conhece o saldo pelo `client` e pelo `cache` que recebe, como as contas de hoje
  (services/prioridade_estoque), que ela usa: com os da rodada, a mesma conta troca de verdade.
* TROCAR (`da_volta`, só em "ativo"): quais pedidos da volta seguem as regras (os que entraram a
  partir de `prioridade_regras_desde` e têm produto com 2º ou específica) e as trocas de cada um. A
  hora em que o pedido entrou é guardada antes da troca, que pode recriar a linha dele.
* OBSERVAR (`observar`): depois das trocas gravadas da rodada de 2 minutos, refaz a rodada numa
  cópia dos saldos de antes delas e grava, em `prioridade_regras_registro`, onde a conta de hoje e
  a das regras deixariam cada item. O produto só com o 1º (ou sem nada) e o pedido Flex ficam fora
  do registro, mas o que a conta de hoje dá a eles sai da cópia. O pedido sem o saldo lido entra no
  registro só com o que é da 1ª vez (o código e a hora), e a conta fica para a próxima rodada. Em
  "ativo", a tag das regras é aquela em que o item ficou (no pedido de antes do desde também, sem
  regra), e o que se calcula é onde a conta de hoje deixaria o pedido que as regras decidiram.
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

import structlog
from sqlalchemy import and_, case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AlertSeverity,
    BlingOrder,
    MargemAudit,
    PrioridadeRegraRegistro,
    Product,
    ProdutoPrioridadeRegra,
)
from app.services import nf_emissao_gerar
from app.services import prioridade_estoque as prio
from app.services import produto_prioridade as pprio
from app.services.alerts import avisar_administradores
from app.services.estoque_familia import LOTES_DE_VENDA, irmaos
from app.services.prioridade_estoque_movimentos import pecas_que_mudam
from app.services.produto_prioridade_regras import Regras, _de_linhas

logger = structlog.get_logger()

_SP = ZoneInfo("America/Sao_Paulo")
SEM_REGRA = "—"
# Códigos consultados no Bling além dos que a rodada já leu (2 chamadas a cada 100) e o tempo deles:
# sobra para gravar dentro do limite da rodada (prioridade_estoque._OBSERVAR_S).
_CODIGOS_MAX = 100
_CONSULTA_S = 10


# ---------------------------------------------------------------- a conta


@dataclass(frozen=True)
class Destino:
    """Onde a conta das regras deixa um item e a regra que valeu ("—": nenhuma). `estoque_unico`: a
    tag, quando o pedido inteiro ficou num estoque só."""

    codigo: str
    regra: str = SEM_REGRA
    estoque_unico: str | None = None


def _alem_do_1o(r: Regras) -> bool:
    return len(r.geral) > 1 or bool(r.especificas)


def com_regras(codigo: str, regras: Mapping[str, Regras]) -> bool:
    """O número do item (no kit, o da 1ª peça) tem 2º na geral ou específica. Os outros seguem só a
    conta de hoje."""
    info = prio.analisa_codigo(codigo)
    r = regras.get(info[0]) if info else None
    return r is not None and _alem_do_1o(r)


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
        # M-463: como na conta de hoje, o item com o .dv em 1º vai para lá sozinho, se houver peça;
        # sem ela, vale a tag seguinte dele.
        juntos = []
        for item in itens:
            if next(iter(tags[item[0]]), None) == "dv":
                if await prio._cobertura(client, cache, [item], "dv", reserva):
                    continue
                del tags[item[0]]["dv"]
            juntos.append(item)
        deles = {item[0]: tags[item[0]] for item in juntos}
        plano = None
        if len(juntos) > 1:
            plano = await _estoque_so(client, cache, juntos, deles, existentes, reserva, chegada)
        if plano is not None:
            alvos = {t["antigo"]: t["alvo"] for t in plano["trocas"]}
            unico = plano["estoque"]
            for cod, regra in deles.items():
                destinos[cod] = Destino(alvos.get(cod, cod), regra.get(unico, SEM_REGRA), unico)
            itens = [item for item in itens if item not in juntos]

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
        votos = Counter(t for t in nivel if t in LOTES_DE_VENDA)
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


async def ler_regras(
    session: AsyncSession, primeiras: Mapping[str, str] | None = None
) -> dict[str, Regras]:
    """As regras de todos os números, como o GET lê as de um. O 1º é a prioridade de hoje
    (`primeiras`, se quem chama já a leu)."""
    if primeiras is None:
        primeiras = await prio._mapa_prioridades(session)
    linhas: dict[str, list[ProdutoPrioridadeRegra]] = defaultdict(list)
    for r in (await session.execute(select(ProdutoPrioridadeRegra))).scalars():
        linhas[r.sku_base].append(r)
    return {
        base: _de_linhas(primeiras.get(base), linhas.get(base, ()))
        for base in {*primeiras, *linhas}
    }


async def _simples_ativas(session: AsyncSession, regras: Mapping[str, Regras]) -> set[str]:
    """As tags das regras em que cada número existe, simples e ativo."""
    simples = {b + tag for b, r in regras.items() for tag in r.tags}
    return {c for c, p in (await pprio._do_cadastro(session, simples)).items() if p.opcao}


# ---------------------------------------------------------------- trocar (só em "ativo")


@dataclass(frozen=True)
class Volta:
    """Os pedidos que nesta volta não seguem a conta de hoje, com a hora em que cada um entrou
    (None: não deu para guardá-la). `regras` None: não foram lidas."""

    entradas: Mapping[str, datetime | None]
    regras: Mapping[str, Regras] | None = None
    ativas: Collection[str] = ()

    async def trocas(
        self,
        client,
        cache: dict,
        *,
        numero: str,
        bling_id: int,
        qtd_por_codigo: dict[str, int],
        estoque_unico: bool,
        summary: dict,
        descontos: prio._Descontos,
        existentes: set[str],
        reserva: dict[str, int],
    ) -> list[dict]:
        """As trocas de UM pedido, como as de `prioridade_estoque._decidir_pedido`, e a `regra` que
        levou o item à tag nova (None: nenhuma, como na irmã com saldo). `_ConsultaFalhouError`: o
        pedido fica para a próxima volta."""
        if self.regras is None:
            # Ninguém troca. O pedido num estoque sem a peça espera: o check de estoque da NF o
            # mandaria para Aguardando Cancelamento com peça em outro.
            for cod in qtd_por_codigo:
                info = prio.analisa_codigo(cod)
                if info is not None and info[1] in LOTES_DE_VENDA:
                    if await prio._lote_atual_nao_cobre(client, cache, cod):
                        raise prio._ConsultaFalhouError(cod)
            return []
        entrada = self.entradas[numero]
        if entrada is None:
            raise prio._ConsultaFalhouError("hora de entrada não guardada")
        destinos = await decidir(
            client,
            cache,
            qtd_por_codigo=qtd_por_codigo,
            entrada=entrada,
            regras=self.regras,
            ativas=self.ativas,
            estoque_unico=estoque_unico,
            existentes=existentes,
            reserva=reserva,
        )
        summary["avaliados"] += len(destinos)
        trocas: list[dict] = []
        for cod, d in destinos.items():
            if prio.analisa_codigo(d.codigo) == prio.analisa_codigo(cod):
                continue
            alvo = cache[prio._chave(d.codigo)]
            trocas.append(
                {
                    "antigo": cod,
                    "alvo": d.codigo,
                    "alvo_id": int(alvo["id"]),
                    "alvo_nome": alvo.get("name"),
                    "qtd": qtd_por_codigo[cod],
                    "necessaria": await prio._lote_atual_nao_cobre(client, cache, cod),
                    "regra": d.regra if d.regra != SEM_REGRA else None,
                    "estoque_unico": d.estoque_unico,
                }
            )
            descontos.descontar(alvo, qtd_por_codigo[cod])
        # O item que muda só conta na tag nova depois do PUT que deu certo (`observar`).
        mudam = {t["antigo"] for t in trocas}
        prio._anotar(
            "regras", bling_id, {c: Destino(c) if c in mudam else d for c, d in destinos.items()}
        )
        return trocas


async def da_volta(
    session: AsyncSession, pedidos: Mapping[str, list], mapa: Mapping[str, str]
) -> Volta:
    """Quais dos `pedidos` (número → linhas, sem os Flex) as regras decidem nesta volta. `mapa`: o
    de `_mapa_prioridades`. Sem as tabelas no banco, nenhum: todos seguem a conta de hoje.

    Não lidas as regras, ninguém troca: a conta de hoje mandaria os da tarde para a 1ª tag."""
    agora = datetime.now(UTC)
    inicio = get_settings().prioridade_regras_inicio
    assert inicio is not None  # sem ela, o modo não é "ativo"
    try:
        async with session.begin_nested():
            if not await _tabelas_no_banco(session):
                return Volta({})
            if mapa is prio._MAPA_NAO_LIDO:
                raise RuntimeError("a prioridade dos produtos não foi lida")
            regras = await ler_regras(session, mapa)
            vistos = [
                _Pedido(n, int(linhas[0].bling_id), _quantidades(linhas), [], False, {})
                for n, linhas in pedidos.items()
                if any(com_regras(x.item_codigo, regras) for x in linhas)
            ]
            if not vistos:
                return Volta({})
            # A conta de hoje não olha o cadastro: o produto só com o 1º, no pedido de um com
            # regras, também não.
            ativas = await _simples_ativas(session, regras)
            ativas |= {b + t for b, r in regras.items() if not _alem_do_1o(r) for t in r.geral}
    except Exception as exc:  # noqa: BLE001 — o Flex segue
        logger.error("prioridade_regras_nao_lidas", erro=repr(exc)[:300])
        await avisar_administradores(
            "Regras de prioridade não lidas: nenhum pedido trocado pela prioridade.",
            severity=AlertSeverity.ERROR,
            dedupe_key=f"prioridade_regras_nao_lidas:{agora.astimezone(_SP):%Y-%m-%dT%H}",
        )
        prio._RODADA.set(None)  # a volta sem as regras fica fora do registro
        return Volta(dict.fromkeys(pedidos))

    horas: dict[int, datetime | None] = {p.bling_id: None for p in vistos}
    novas: list[dict] = []
    try:
        async with session.begin_nested():
            entradas = await _entradas(session, list(horas), agora)
            guardadas = await _guardadas(session, list(horas))
        horas = {i: entradas[i].hora for i in horas}
        novas = [
            {**linha, "entrada_em": horas[p.bling_id], "visto_em": agora}
            for p in vistos
            for linha in _linhas(p, None, {}, regras)
            if (p.bling_id, linha["sku_base"]) not in guardadas
        ]
        if novas and not prio._SIMULANDO.get():  # M-706: a volta de Observar não grava
            await _gravar(novas)
    except Exception as exc:  # noqa: BLE001 — os sem a hora guardada ficam para a próxima volta
        horas |= {linha["bling_id"]: None for linha in novas}
        logger.warning("prioridade_regras_entrada_nao_guardada", erro=repr(exc)[:300])
    seguem = {p.numero: horas[p.bling_id] for p in vistos}
    return Volta({n: h for n, h in seguem.items() if h is None or h >= inicio}, regras, ativas)


def _quantidades(linhas: Iterable) -> dict[str, int]:
    soma: Counter = Counter()
    for x in linhas:
        soma[x.item_codigo] += int(x.item_quantidade or 1)
    return dict(soma)


async def _guardadas(session: AsyncSession, bling_ids: list[int]) -> set[tuple[int, str]]:
    r = PrioridadeRegraRegistro
    linhas = await session.execute(select(r.bling_id, r.sku_base).where(r.bling_id.in_(bling_ids)))
    return {(bling_id, base) for bling_id, base in linhas}


# ---------------------------------------------------------------- observar


class _Pedido(NamedTuple):
    """Um pedido da rodada, como prioridade_estoque o anotou. `trocas`: as da conta que valeu."""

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
    ativo = get_settings().prioridade_regras == "ativo"
    pelas_regras: dict[int, dict[str, Destino]] = {}  # os pedidos que as regras decidiram
    ficaram: dict[int, dict[str, Destino]] = {}  # onde os itens estão, depois das trocas feitas
    # M-706: a volta leu o Estoque de venda (Ligado): o resto da conta também lê por ele.
    estoque = None
    for tipo, *dados in vistos:
        if tipo == "estoque":
            estoque = dados[0]
        elif tipo == "pedido":
            pedidos.append(p := _Pedido(*dados))
            ficaram[p.bling_id] = {c: Destino(c) for c in p.itens}
            ficaram[p.bling_id] |= pelas_regras.get(p.bling_id, {})
        elif tipo == "regras":
            bling_id, destinos = dados
            pelas_regras[bling_id] = destinos
        elif tipo == "trocas":  # do último pedido
            for t in dados[0]:
                _trocar(trocado, t["antigo"], t["alvo"], t["qtd"])
                destino = Destino(t["alvo"], t.get("regra") or SEM_REGRA)
                ficaram[pedidos[-1].bling_id][t["antigo"]] = destino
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
            (
                p
                for p in observados
                if p.bling_id in entradas and (p.bling_id in pelas_regras or not ativo)
            ),
            key=lambda p: entradas[p.bling_id].vez,
        )
        codigos = list(dict.fromkeys(c for p in na_vez for c in _codigos(p.itens, regras)))
        ativos, existentes = await _ativos(session, codigos)
        ativas = await _simples_ativas(session, regras)
        chegaram = await _chegaram(session, [p for p in pedidos if p.bling_id in pelas_regras])
        client = await nf_emissao_gerar._bling_client_opt(session)
    if estoque is not None:
        existentes = estoque.nos_armazens  # M-706: os armazéns do número, pelo Estoque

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
    if estoque is not None:
        # M-706: o saldo que a volta não leu sai da mesma leitura do Estoque, não do Bling.
        saldos = {
            c: saldo for c in consultar if (saldo := estoque.saldo_do_registro(c)) is not None
        }
    else:
        saldos = await _consultar(client, dict(islice(consultar.items(), _CODIGOS_MAX)))
    for c, saldo in saldos.items():
        lidos[c] = _antes({"id": ativos[c], "sku": c, "stock": saldo}, trocado[c])

    with prio._lendo_do_estoque(estoque):
        linhas = await _registro_da_rodada(
            pedidos,
            copia=_Copia(lidos),
            entradas=entradas,
            chegaram=chegaram,
            ficaram=ficaram,
            pelas_regras=pelas_regras,
            regras=regras,
            ativas=ativas,
            existentes=existentes,
            ativo=ativo,
            visto_em=visto_em,
        )
    if linhas:
        await _gravar(linhas)


async def _registro_da_rodada(
    pedidos: list[_Pedido],
    *,
    copia: _Copia,
    entradas: Mapping[int, _Entrada],
    chegaram: Mapping[int, dict[str, str]],
    ficaram: dict[int, dict[str, Destino]],
    pelas_regras: Mapping[int, dict[str, Destino]],
    regras: Mapping[str, Regras],
    ativas: Collection[str],
    existentes: set[str],
    ativo: bool,
    visto_em: datetime,
) -> list[dict]:
    """As linhas do registro da rodada (a conta de hoje e a das regras de cada pedido), na cópia
    dos saldos de antes das trocas. Não lê o banco."""
    # A conta de hoje parte de onde o pedido chegou, não de onde as regras já o puseram.
    for i, p in enumerate(pedidos):
        if (chegou := chegaram.get(p.bling_id)) is not None:
            itens: Counter = Counter()
            for cod, veio in chegou.items():
                _trocar(copia.saiu, cod, veio, p.itens[cod])
                itens[veio] += p.itens[cod]
            ficou = ficaram[p.bling_id]
            ficaram[p.bling_id] = {veio: ficou[cod] for cod, veio in chegou.items()}
            pedidos[i] = p._replace(itens=dict(itens), trocas=[])

    # Na ordem do robô (o pedido Flex primeiro, depois do mais antigo para o mais novo).
    linhas: list[dict] = []
    for p in pedidos:
        hoje: dict[str, str] | None = {t["antigo"]: t["alvo"] for t in p.trocas}
        deixa = hoje
        if (entrada := entradas.get(p.bling_id)) is not None:
            destinos = ficaram[p.bling_id] if ativo else {}
            try:
                if p.bling_id in pelas_regras:
                    deixa = hoje = await _conta_de_hoje(p, copia, regras, existentes)
                elif not ativo:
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
                    deixa = {cod: d.codigo for cod, d in destinos.items()}
            except prio._ConsultaFalhouError:
                hoje = None  # sem saldo lido: a conta fica para a próxima rodada
            linhas += [
                {**linha, "entrada_em": entrada.hora, "visto_em": visto_em}
                for linha in _linhas(p, hoje, destinos, regras)
            ]
        for cod, alvo in deixa.items():
            _trocar(copia.saiu, cod, alvo, p.itens[cod])
    return linhas


async def _chegaram(session: AsyncSession, pedidos: Iterable[_Pedido]) -> dict[int, dict[str, str]]:
    """O código em que cada item de agora entrou, antes das trocas deste robô: o registro só guarda
    o dos números com regras, e o pedido num estoque só leva os outros junto."""
    chegaram = {p.bling_id: {cod: cod for cod in p.itens} for p in pedidos}
    if not chegaram:
        return {}
    a = MargemAudit
    for bling_id, antigo, novo in await session.execute(
        select(a.bling_id, a.valor_antigo, a.valor_novo)
        .where(a.bling_id.in_([str(i) for i in chegaram]), a.origem == "prioridade_estoque")
        .order_by(a.created_at.desc())
    ):
        itens = chegaram[int(bling_id)]
        for cod, veio in itens.items():
            if prio._chave(veio) == prio._chave(novo):
                itens[cod] = antigo
    return chegaram


async def _conta_de_hoje(
    p: _Pedido, copia: _Copia, regras: Mapping[str, Regras], existentes: set[str]
) -> dict[str, str]:
    """As trocas que a conta de hoje (`_decidir_pedido`) faria no pedido que as regras decidiram.
    Nada é trocado: no log dela, o pedido sai marcado."""
    trocas = await prio._decidir_pedido(
        None,
        {c: copia[c] for c in _codigos(p.itens, regras)},
        numero=f"{p.numero} (só a conta)",
        qtd_por_codigo=p.itens,
        mapa={b: r.geral[0][1:] for b, r in regras.items() if r.geral},
        estoque_unico=get_settings().prioridade_pedido_estoque_unico,
        summary=Counter(),
        descontos=prio._Descontos(),
        existentes=existentes,
        reserva=p.reserva,
    )
    return {t["antigo"]: t["alvo"] for t in trocas}


def _antes(prod: dict | None, saiu: int) -> dict | None:
    """O produto com o saldo de antes das trocas (sem saldo lido, como está)."""
    if not prod or prod.get("stock") is None:
        return prod
    return {**prod, "stock": float(prod["stock"]) + saiu}


async def _tabelas_no_banco(session: AsyncSession) -> bool:
    nomes = [str(m.__table__) for m in (ProdutoPrioridadeRegra, PrioridadeRegraRegistro)]
    return None not in (await session.execute(select(*map(func.to_regclass, nomes)))).one()


def _codigos(itens: Collection[str], regras: Mapping[str, Regras]) -> list[str]:
    """Os códigos de que a conta pode precisar: cada item nas tags de venda e nas das regras dele e,
    no kit, as peças."""
    codigos: list[str] = []
    for cod in itens:
        info = prio.analisa_codigo(cod)
        if info is not None and info[1] in LOTES_DE_VENDA:
            das_regras = {tag[1:] for tag in regras.get(info[0], Regras()).tags}
            for lote in sorted(LOTES_DE_VENDA | das_regras):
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
    hoje: Mapping[str, str] | None,
    destinos: Mapping[str, Destino],
    regras: Mapping[str, Regras],
) -> list[dict]:
    """As linhas do registro de um pedido: uma por número com regras (no kit, o código inteiro sem
    as tags). O mesmo número em duas tags no pedido vira uma linha só. Sem `hoje` (a conta de hoje
    não terminou) ou sem `destinos` (a das regras), o que é dela fica vazio."""
    por_numero: dict[str, list[str]] = defaultdict(list)
    for cod in p.itens:
        if com_regras(cod, regras):
            por_numero["+".join(prio._base_de(x) for x in cod.split("+"))].append(cod)

    def junto(valores: Iterable[str]) -> str:
        return ", ".join(dict.fromkeys(valores))

    def tags(codigos: Iterable[str]) -> str:
        return junto(info[1] for c in codigos if (info := prio.onde_ficou(c)))

    return [
        {
            "bling_id": p.bling_id,
            "sku_base": base,
            "numero": p.numero,
            "sku": codigos[0],
            "quantidade": sum(p.itens[c] for c in codigos),
            "tag_hoje": tags(hoje.get(c, c) for c in codigos) if hoje is not None else None,
            "tag_regras": tags(destinos[c].codigo for c in codigos) if destinos else None,
            "regra": junto(destinos[c].regra for c in codigos) if destinos else None,
        }
        for base, codigos in por_numero.items()
    ]


async def _gravar(linhas: list[dict]) -> None:
    """Sempre na mesma ordem e só por cima do visto antes: duas rodadas que se encontram aqui não
    travam uma à outra nem a atrasada apaga a nova. A linha sem a conta das regras só entra se não
    houver outra; a sem a de hoje não apaga a que já estava lá nem conta como vista."""
    r = PrioridadeRegraRegistro
    stmt = pg_insert(r).values(sorted(linhas, key=lambda x: (x["bling_id"], x["sku_base"])))
    nova = stmt.excluded
    async with session_scope() as session:
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[r.bling_id, r.sku_base],
                set_={
                    "tag_hoje": func.coalesce(nova.tag_hoje, r.tag_hoje),
                    "tag_regras": nova.tag_regras,
                    "regra": nova.regra,
                    "visto_em": case((nova.tag_hoje.is_(None), r.visto_em), else_=nova.visto_em),
                },
                where=and_(nova.tag_regras.is_not(None), r.visto_em < nova.visto_em),
            )
        )
