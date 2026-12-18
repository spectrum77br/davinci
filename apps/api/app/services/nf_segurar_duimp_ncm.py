"""M-302 (02/12/2026): quem SEGURA o pedido sem DUIMP ou sem NCM no produto.

Pedido do dono: "Bloqueie o faturamento e a troca de situação e avise ao emissor que está faltando
o número da [DUIMP] para cadastrar no produto" e o mesmo "Se estiver sem um NCM" (Prévia 79). A
REGRA, as duas chaves (NF_EXIGIR_DUIMP e NF_EXIGIR_NCM, nascem "desligado") e os textos são da
M-301 (services/nf_falta_duimp_ncm): aqui ela só é APLICADA, lida UMA vez por passada
(`nf_falta_duimp_ncm.avaliar`, num savepoint da sessão de quem chama).

ONDE SEGURA (só a falta numa chave em "ativo"; "observar" só aparece no Painel):
  - robô da NF (`conferir_no_robo`, chamado por nf_auto_enfileirar logo depois do CEP da loja e
    ANTES do corte das 30 vagas): tira os bloqueados SEM marca — nada em nf_faturamento nem no
    pedido. Voltam sozinhos na passada depois do cadastro, nos 7 dias que o robô olha; depois,
    Enfileirar à mão. Não tomam a vaga dos novos;
  - Enfileirar e Gerar planilha (routers/nf.py, `separar`): tiram os bloqueados antes de tudo
    (prioridade, estoque, gerador) e os põem nos pulados {numero, motivo, bloqueado: true}, o
    motivo = o texto longo ("falta o NCM do produto dg1021.pi"). Nenhum saiu: o 422 de hoje. O
    Em aberto com "erro" também é conferido, mesmo com o comando falho que o recuperador ainda
    devolveria (o clique monta planilha nova);
  - recuperador (services/nf_recuperar): o órfão bloqueado sai do "gerar de novo" e espera como
    está — sem erro, sem perder a tentativa e sem ocupar as 30 vagas. Segue conferido mesmo
    depois dos 7 dias da janela dos órfãos (a prova de que ele segurou é o aviso no sino), e
    volta sozinho depois do cadastro;
  - Painel da NF (routers/nf.py, GET /faturamento): o campo `bloqueio`, calculado na leitura.

O SINO (`avisar`), só em "ativo": em toda passada do robô, todo pedido que o Painel mostra
bloqueado (`numeros_do_painel`: 7 dias, qualquer plataforma — também ML e Amazon, que só entram na
fila à mão); no recuperador, o que ele segurar. Um aviso por pedido, produto e falta, sem repetir,
no molde do CEP da loja (services/cep_loja.avisar_segurados: WARNING, equipe da loja, o código no
payload; Tipo "NF" na tela Alertas). Ex.: "Nota parada: falta o NCM do dg1021.pi" · "Pedido
311870: cadastre o NCM no produto (Estoque) para faturar e mudar a situação. Ele volta sozinho."

Chaves desligadas (como nascem): nada aqui consulta o banco — quem chama segue como hoje.
Falha ao ler a regra: ninguém é segurado (e o aviso por hora da M-301, menos no GET do Painel).
Nenhum pedido muda de situação ou status; nada é escrito fora do DaVinci; nenhum texto cita o
Bling.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Alert, AlertSeverity, AlertType, BlingOrder, StoreInfo
from app.services import nf_falta_duimp_ncm as regra
from app.services.plataformas import nome_da_plataforma

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema

ORIGEM = "nf_parada_duimp_ncm"
# Começo da `dedupe_key` do aviso por pedido (services/alertas_cerca: Tipo "NF").
PREFIXO_AVISO = "nf_parada:"
# Os 7 dias que o robô olha (nf_auto_enfileirar._CANDIDATE_WINDOW) e o Painel abre por padrão.
JANELA_DIAS = 7

# ---------------------------------------------------------------- textos do sino e do pulado

# Pelos tipos que faltam no código: (o que falta, o que cadastrar).
_SINO: dict[frozenset[str], tuple[str, str]] = {
    frozenset({regra.TIPO_DUIMP}): ("falta a DUIMP", "a DUIMP"),
    frozenset({regra.TIPO_NCM}): ("falta o NCM", "o NCM"),
    frozenset({regra.TIPO_DUIMP, regra.TIPO_NCM}): ("faltam a DUIMP e o NCM", "a DUIMP e o NCM"),
}


def _tipos(tipos: Iterable[str]) -> frozenset[str]:
    return frozenset(t for t in tipos if t in regra.TIPOS)


def titulo_aviso(sku: str, tipos: Iterable[str]) -> str:
    """ "Nota parada: falta o NCM do dg1021.pi" (DUIMP: "falta a DUIMP do"; os dois: "faltam a
    DUIMP e o NCM do")."""
    return f"Nota parada: {_SINO[_tipos(tipos)][0]} do {sku}"


def _pedido_do_aviso(numero: str, numeroloja: str | None, plataforma: str | None) -> str:
    """M-1072: o pedido pelo nº NA PLATAFORMA ("Shopee 2612162AWPSD54"; sem a plataforma, só o
    nº); sem ele, o nº que o pedido já tem ("314711")."""
    na_loja = (numeroloja or "").strip()
    if not na_loja:
        return numero
    nome = nome_da_plataforma(plataforma).strip() if plataforma else ""
    return f"{nome} {na_loja}" if nome else na_loja


def mensagem_aviso(
    numero: str,
    tipos: Iterable[str],
    numeroloja: str | None = None,
    plataforma: str | None = None,
) -> str:
    """ "Pedido 311870: cadastre o NCM no produto (Estoque) para faturar e mudar a situação. Ele
    volta sozinho." (DUIMP: "cadastre a DUIMP"; os dois: "cadastre a DUIMP e o NCM"). Com o nº da
    plataforma (M-1072): "Pedido Shopee 2612162AWPSD54: cadastre…"."""
    pedido = _pedido_do_aviso(numero, numeroloja, plataforma)
    return (
        f"Pedido {pedido}: cadastre {_SINO[_tipos(tipos)][1]} no produto (Estoque) para faturar "
        "e mudar a situação. Ele volta sozinho."
    )


def chave_aviso(numero: str, sku: str, tipos: Iterable[str]) -> str:
    """Um aviso por pedido, produto e falta: a passada de 2 em 2 min não repete; se a falta do
    produto muda (cadastrou a DUIMP e ainda falta o NCM), sai um aviso novo com a de agora."""
    ts = _tipos(tipos)
    return f"{PREFIXO_AVISO}{numero}:{sku}:{'+'.join(t for t in regra.TIPOS if t in ts)}"


def pulado(numero: str, bloqueio: regra.Bloqueio) -> dict[str, Any]:
    """O pulado do Enfileirar e do Gerar planilha: o motivo é o texto longo da M-301."""
    return {"numero": numero, "motivo": bloqueio.texto_longo, "bloqueado": True}


# ---------------------------------------------------------------- Enfileirar e Gerar planilha


@dataclass(frozen=True)
class Separacao:
    """Os números de quem chama, separados: `livres` (na ordem e como vieram) e `bloqueados`
    (número → bloqueio em "ativo", um por número)."""

    livres: list[str]
    bloqueados: dict[str, regra.Bloqueio] = field(default_factory=dict)
    avaliacao: regra.Avaliacao | None = None  # None = chaves desligadas (nada consultado)

    @property
    def pulados(self) -> list[dict[str, Any]]:
        return [pulado(n, b) for n, b in self.bloqueados.items()]

    @property
    def avisou(self) -> bool:
        """A leitura pode ter posto um aviso por hora na sessão (a falha, ou o mínimo de DUIMP ou
        de NCM — o sino do mínimo só em "ativo"; em "observar" o aviso vem sem sino e gravar não
        custa nada): quem não grava mais nada (Gerar planilha, o 422) tem de gravá-lo."""
        av = self.avaliacao
        return av is not None and (av.falhou or av.aviso is not None)


async def separar(
    session: AsyncSession,
    numeros: Iterable[object],
    *,
    avisar: bool = True,
    modos: regra.Modos | None = None,
) -> Separacao:
    """A regra para os números escolhidos na tela (Enfileirar, Gerar planilha). Chaves
    desligadas: devolve tudo livre, SEM consulta. Falha: ninguém é segurado.

    Os dois caminhos à mão sempre montam planilha NOVA: o comando falho que o recuperador ainda
    devolveria não conta como vivo (`falho_vivo=False`) — o Em aberto com "erro" também é
    conferido (M-302, item 3)."""
    nums = list(numeros)
    modos = modos or regra.modos_em_vigor()
    if modos.desligadas:
        return Separacao(livres=nums)
    av = await regra.avaliar(
        session,
        [str(n).strip() for n in nums],
        modos=modos,
        avisar=avisar,
        falho_vivo=False,
    )
    presos = av.bloqueados
    livres: list[str] = []
    bloqueados: dict[str, regra.Bloqueio] = {}
    for n in nums:
        chave = str(n).strip()
        b = av.bloqueio(chave) if chave in presos else None
        if b is None:
            livres.append(n)
        else:
            bloqueados.setdefault(chave, b)
    if bloqueados:
        logger.info(
            "nf_parada_duimp_ncm_pulados",
            pedidos={n: b.texto for n, b in bloqueados.items()},
        )
    return Separacao(livres=livres, bloqueados=bloqueados, avaliacao=av)


# ---------------------------------------------------------------- robô da NF


# Os pedidos que o Painel da NF mostra Em aberto e pendentes nos últimos `dias` — as mesmas lojas
# do Painel (routers/nf._FATURAMENTO_SQL: loja não arquivada com algum cadastro de NF), de
# qualquer plataforma. O resto do item 6 (sem nota, sem etiqueta, fora da fila) quem confere é a
# regra (`nf_falta_duimp_ncm.elegiveis`).
_PAINEL_SQL = text(
    f"""
    SELECT DISTINCT bo.numero
    FROM "{_SCHEMA}".bling_orders bo
    JOIN "{_SCHEMA}".store_info si ON si.bling_store_id::text = bo.loja
    LEFT JOIN "{_SCHEMA}".nf_faturamento nf ON nf.pedido_bling = bo.numero
    WHERE bo.data >= now() - make_interval(days => :dias)
      AND bo.numero IS NOT NULL
      AND bo.situacao = :em_aberto
      AND si.archived_at IS NULL
      AND (
          si.nf_faturador_id IS NOT NULL
          OR si.nf_etiqueta_id IS NOT NULL
          OR si.nf_impressao_id IS NOT NULL
      )
      AND COALESCE(nf.status_faturamento, 'pendente') = 'pendente'
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


async def numeros_do_painel(session: AsyncSession, dias: int = JANELA_DIAS) -> list[str]:
    """Os pedidos Em aberto e pendentes que o Painel mostra nos últimos `dias`. Uma consulta."""
    rows = await session.execute(_PAINEL_SQL, {"dias": dias, "em_aberto": regra.SITUACAO_EM_ABERTO})
    return sorted(str(n) for n in rows.scalars().all())


async def conferir_no_robo(
    session: AsyncSession, candidatos: list[str], summary: dict
) -> list[str]:
    """O passo do robô da NF (logo depois de `_conferir_cep_loja`, antes do corte das 30 vagas).
    Devolve os `candidatos` sem os bloqueados — SEM marca nenhuma. A regra é lida uma vez, para os
    candidatos e para todos os pedidos do Painel (7 dias, qualquer plataforma), e o sino avisa
    todo pedido que o Painel mostra bloqueado. Chaves desligadas: devolve os candidatos sem
    consultar nada. Falha: ninguém é segurado (a regra manda o aviso por hora)."""
    modos = regra.modos_em_vigor()
    if modos.desligadas:
        return candidatos
    try:
        async with session.begin_nested():
            painel = await numeros_do_painel(session)
    except Exception:  # noqa: BLE001 — a regra nunca segura ninguém por erro
        logger.exception("nf_parada_duimp_ncm_painel_falhou")
        summary["duimp_ncm_falhou"] = True
        await regra.avisar_falha(session)
        return candidatos
    av = await regra.avaliar(session, [*candidatos, *painel], modos=modos)
    if av.falhou:
        summary["duimp_ncm_falhou"] = True
        return candidatos
    presos = av.bloqueados
    segurados = [n for n in candidatos if n in presos]
    if segurados:
        summary["segurados_duimp_ncm"] = len(segurados)
        logger.info(
            "nf_auto_enfileirar_falta_duimp_ncm",
            pedidos={n: av.bloqueio(n).texto for n in segurados},
        )
    if presos:
        summary["bloqueados_duimp_ncm"] = len(presos)
        avisados = await avisar(session, {n: av.bloqueios[n] for n in presos})
        if avisados:
            summary["avisos_duimp_ncm"] = avisados
    return [n for n in candidatos if n not in presos]


# ---------------------------------------------------------------- o sino


@dataclass(frozen=True)
class _Loja:
    plataforma: str | None = None
    conta: str | None = None
    integration_id: UUID | None = None
    numeroloja: str | None = None


async def _lojas(session: AsyncSession, numeros: Iterable[str]) -> dict[str, _Loja]:
    """Número → a loja do pedido (plataforma, conta e integração, para a equipe do aviso) e o
    número no marketplace. Uma consulta, como a do CEP da loja (services/cep_loja.conferir_nf)."""
    nums = sorted({str(n) for n in numeros if n})
    if not nums:
        return {}
    rows = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.numeroloja,
                func.lower(func.trim(StoreInfo.platform)),
                StoreInfo.account_name,
                StoreInfo.integration_id,
            )
            .outerjoin(
                StoreInfo,
                (StoreInfo.bling_store_id == BlingOrder.loja) & StoreInfo.archived_at.is_(None),
            )
            .where(BlingOrder.numero.in_(nums))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    out: dict[str, _Loja] = {}
    for numero, numeroloja, plataforma, conta, integ in rows:
        a = out.get(str(numero)) or _Loja()
        out[str(numero)] = _Loja(
            plataforma=a.plataforma or plataforma,
            conta=a.conta or conta,
            integration_id=a.integration_id or integ,
            numeroloja=a.numeroloja or numeroloja,
        )
    return out


def avisos_dos_bloqueios(
    bloqueios: Mapping[str, regra.Bloqueio | None],
) -> list[tuple[str, str, frozenset[str]]]:
    """(pedido, produto, tipos que faltam) de cada aviso: só os bloqueios em "ativo"; um por
    pedido e produto, com a falta inteira do produto (a DUIMP, o NCM ou os dois)."""
    out: list[tuple[str, str, frozenset[str]]] = []
    for numero in sorted(bloqueios):
        b = bloqueios[numero]
        if b is None or b.modo != regra.ATIVO:
            continue
        por_sku: dict[str, set[str]] = {}
        for f in b.faltas:
            por_sku.setdefault(f.sku, set()).add(f.tipo)
        out.extend((str(numero), sku, frozenset(por_sku[sku])) for sku in b.skus)
    return out


async def avisar(session: AsyncSession, bloqueios: Mapping[str, regra.Bloqueio | None]) -> int:
    """Item 7: um aviso no sino por pedido, produto e falta, sem repetir — só em "ativo". No
    molde do CEP da loja: WARNING, escopo "equipe" da loja do pedido (sem a loja, o
    administrador), o código no payload, um savepoint por aviso. Uma consulta confere os que já
    estão no sino (a passada de 2 em 2 min não regrava nada) e outra lê as lojas dos novos.
    Nunca levanta: o aviso não derruba a passada. Devolve quantos avisos novos saíram."""
    from app.models.alert import ESCOPO_EQUIPE
    from app.services.alerts import emit_alert

    avisos = {chave_aviso(n, s, ts): (n, s, ts) for n, s, ts in avisos_dos_bloqueios(bloqueios)}
    if not avisos:
        return 0
    try:
        async with session.begin_nested():
            ja = set(
                (
                    await session.execute(
                        select(Alert.dedupe_key).where(Alert.dedupe_key.in_(sorted(avisos)))
                    )
                )
                .scalars()
                .all()
            )
            novos = {c: a for c, a in avisos.items() if c not in ja}
            lojas = await _lojas(session, {a[0] for a in novos.values()}) if novos else {}
    except Exception as e:  # noqa: BLE001 — o aviso nunca derruba a passada
        logger.warning("nf_parada_duimp_ncm_aviso_falhou", err=type(e).__name__)
        return 0
    criados = 0
    for chave, (numero, sku, tipos) in novos.items():
        loja = lojas.get(numero) or _Loja()
        try:
            async with session.begin_nested():
                criado = await emit_alert(
                    session,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.WARNING,
                    title=titulo_aviso(sku, tipos),
                    message=mensagem_aviso(numero, tipos, loja.numeroloja, loja.plataforma),
                    payload={
                        "origem": ORIGEM,
                        "pedido_bling": numero,
                        "numeroloja": loja.numeroloja,
                        "sku": sku,
                        "faltas": [t for t in regra.TIPOS if t in tipos],
                    },
                    dedupe_key=chave,
                    escopo=ESCOPO_EQUIPE,
                    integration_id=loja.integration_id,
                    plataforma=loja.plataforma,
                    conta=loja.conta,
                )
            criados += int(criado is not None)
        except Exception as e:  # noqa: BLE001 — o aviso nunca derruba a passada
            logger.warning(
                "nf_parada_duimp_ncm_aviso_falhou", pedido=numero, sku=sku, err=type(e).__name__
            )
    return criados
