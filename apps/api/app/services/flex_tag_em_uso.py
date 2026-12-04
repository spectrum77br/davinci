"""O robô do Flex pela tag de cada conta (M-370, 03/12/2026): `flex_tag_por_conta` em "ativo".

A tag escolhida em Cadastros › Contas não mexe no robô sozinha: ele segue a tag EM USO
(`store_info_flex`), posta pelo comando de entrada (scripts/flex_tag_entrada_m370), pela rodada
(`da_rodada`) ou por um administrador (`liberar`). Cada troca vira linha em `flex_log`, sem anúncio.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, NamedTuple
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_client
from app.db import session_scope
from app.historico.contexto import DESMARCAR_TRANSACAO
from app.models import (
    FlexAnuncioEstado,
    FlexLog,
    FlexPedido,
    ProdutoCadastro,
    StoreInfo,
    StoreInfoFlex,
)
from app.services import alerts, flex_config, flex_local, flex_motor, flex_tag_conta
from app.services.estoque_familia import LOTES_DE_VENDA
from app.services.flex_local import LocalFlex, TagDaConta, TagsEmUso
from app.services.flex_tag_conta import TAG_DO_CODIGO_SEM_TAG, ContaTag, SemTag
from app.services.sku_tag_envio import tags_de_envio
from app.services.store_info_flex import ROTULOS, tabela_no_ar, tags_das_contas

logger = structlog.get_logger()

# Quanto vale a última leitura boa dos códigos sem tag (`_ler_codigos_sem_tag`).
_CODIGOS_VALEM = timedelta(days=7)

_ENTRADA = "antes: None"  # o fim do motivo da linha de `flex_log` em que a conta entrou em uso


# ---- As tags em uso ----------------------------------------------------------------


async def ler(local: LocalFlex) -> TagsEmUso | None:
    """As tags em uso agora; None = a chave vale como "observar". Se não der para ler, fica o que
    `local` já trazia."""
    try:
        async with session_scope() as s:
            return await _em_uso(s, local)
    except Exception as exc:  # noqa: BLE001 — a tela e o robô seguem com a última leitura boa
        logger.warning("flex_tag_em_uso_nao_leu", erro=str(exc)[:200])
        return local.contas


async def _em_uso(session: AsyncSession, local: LocalFlex) -> TagsEmUso | None:
    if not await tabela_no_ar(session):
        return None
    vale = flex_config.FLEX_PEDIDO_POR_CONTA and await _pedido_aceita_a_tag(session)
    linhas = (
        await session.execute(
            select(
                StoreInfo.id,
                StoreInfo.archived_at,
                StoreInfoFlex.tag_em_uso,
                StoreInfoFlex.cidade_em_uso,
                func.lower(ProdutoCadastro.nome).label("escolhida"),
            )
            .outerjoin(StoreInfoFlex, StoreInfoFlex.store_info_id == StoreInfo.id)
            .outerjoin(ProdutoCadastro, ProdutoCadastro.id == StoreInfoFlex.flex_tag_id)
            # Com duas na mesma integração, vale a mais antiga em uso.
            .order_by(StoreInfoFlex.em_uso_desde.desc())
        )
    ).all()
    # Conta em "—" não tem tag em uso, nem que a linha ainda a traga.
    tags = {
        x.id: TagDaConta(cidade=x.cidade_em_uso or "", lote=x.tag_em_uso.lstrip("."))
        for x in linhas
        if x.tag_em_uso and x.escolhida and (vale or x.escolhida != f".{local.lote}")
    }
    trocas = await _trocas(session)
    ultima = {t.loja: t for t in trocas}
    existem = {x.id for x in linhas}
    excluidas = {loja: t.tag for loja, t in ultima.items() if t.tag and loja not in existem}
    tags = excluidas | tags
    if not tags:
        # O comando de entrada já rodou? Então, sem nenhuma conta em uso (todas em "—", ou a tabela
        # esvaziada), o robô não volta sozinho ao local de saída.
        return TagsEmUso() if vale and trocas else None
    escolhidas = {x.id: x.escolhida for x in linhas if x.archived_at is None}
    integracao = await flex_tag_conta.integracao_das_contas(session, escolhidas)
    na_integracao: dict[UUID, set[str | None]] = defaultdict(set)
    for loja, iid in integracao.items():
        na_integracao[iid].add(escolhidas[loja])
    ligadas = {integracao[loja]: tag for loja, tag in tags.items() if loja in integracao}
    # Renomeada, com o nome repetido, arquivada ou excluída, a conta perde a integração: fica na
    # última dela. A da excluída pode já ser de outra conta, em "—" ou em outra tag.
    perdidas: dict[UUID, TagDaConta] = {}
    for loja, tag in tags.items():
        if loja in ultima and loja not in integracao:
            iid = ultima[loja].integracao
            if loja in existem or na_integracao.get(iid, set()) <= {f".{tag.lote}"}:
                perdidas[iid] = tag
    contas = perdidas | ligadas
    if vale:
        so_desligam = {iid for iid in contas if iid not in ligadas or len(na_integracao[iid]) > 1}
    else:
        # Como em "observar", menos a conta que está em outra tag: por ela, só desliga.
        contas = {iid: t for iid, t in contas.items() if t.lote != local.lote}
        if not contas:
            return None
        so_desligam = set(contas)
    return TagsEmUso(
        contas,
        resto_no_local=not vale,
        so_desligam=frozenset(so_desligam),
        liberadas={
            t.integracao: t.liberada for t in trocas if t.liberada and t.integracao in contas
        },
        entrou={t.integracao: t.entrou for t in trocas if t.entrou},
    )


class _Troca(NamedTuple):
    loja: UUID  # a conta de Cadastros › Contas
    integracao: UUID
    tag: TagDaConta | None  # None = passou a "—"
    liberada: datetime | None  # quando, se foi um administrador
    entrou: datetime | None  # quando, se a conta não tinha tag em uso


async def _pedido_aceita_a_tag(session: AsyncSession) -> bool:
    """A 0560 já rodou neste banco? Com a lista fixa, o pedido Flex não guarda a tag da conta."""
    tabela = FlexPedido.__table__
    sql = text(
        "SELECT NOT EXISTS (SELECT 1 FROM pg_constraint"
        " WHERE conname = 'ck_flex_pedido_lote' AND conrelid = to_regclass(:tabela))"
    )
    nome = f'"{tabela.schema}".{tabela.name}'
    return bool((await session.execute(sql, {"tabela": nome})).scalar_one())


async def _trocas(session: AsyncSession) -> list[_Troca]:
    """As linhas de `flex_log` que são da conta, não de um anúncio (o índice começa por ela), da
    mais velha à mais nova. Em `sku`, a conta e, se não passou a "—", a tag e a cidade."""
    log = FlexLog
    colunas = (log.integration_id, log.sku, log.acao, log.criado_em, log.motivo)
    linhas = await session.execute(
        select(*colunas)
        .where(
            FlexLog.integration_id.in_(flex_config.contas()),
            FlexLog.external_id.is_(None),
            FlexLog.acao.in_(("decidir", "aprovar")),
        )
        .order_by(FlexLog.id)
    )
    out: list[_Troca] = []
    for iid, sku, acao, em, motivo in linhas:
        loja, _, em_uso = sku.partition(" ")
        tag, _, cidade = em_uso.partition(" ")
        da_conta = TagDaConta(cidade=cidade, lote=tag.lstrip(".")) if tag else None
        liberada = em if acao == "aprovar" else None
        entrou = em if (motivo or "").endswith(_ENTRADA) else None
        out.append(_Troca(UUID(loja), iid, da_conta, liberada, entrou))
    return out


async def por_em_uso(
    session: AsyncSession,
    linha: StoreInfoFlex,
    conta: ContaTag,
    cidade: str | None,
    *,
    liberada_por: UUID | None = None,
    refazer: bool = True,
) -> None:
    """A tag da conta passa a ser a em uso. `refazer`: a aprovação feita antes, que pode ser de
    outra tag, é refeita na rodada (só a entrada, que não muda a decisão, a mantém). Não faz
    commit."""
    antes = linha.tag_em_uso
    linha.tag_em_uso, linha.cidade_em_uso = conta.tag, cidade
    linha.em_uso_desde = flex_motor._agora()
    est = FlexAnuncioEstado
    anuncios = update(est).where(est.integration_id == conta.integration_id)
    if liberada_por:
        # A 1ª leitura dali em diante diz o que já está ligado (`flex_motor._ligados_pelo_davinci`).
        await session.execute(anuncios.values(observado=None, observado_em=None))
    if refazer:
        pendentes = or_(est.aguardando_aprovacao, est.aprovado_em.is_not(None))
        nada = {"aguardando_aprovacao": False, "aprovado_em": None, "aprovado_por": None}
        await session.execute(anuncios.where(pendentes).values(nada))
    session.add(
        flex_motor._log(
            acao="aprovar" if liberada_por else "decidir",
            modo=flex_config.modo(),
            resultado="ok",
            integration_id=conta.integration_id,
            plataforma=conta.plataforma,
            sku=f"{conta.store_id} {conta.tag} {cidade or ''}".strip(),
            motivo=f"tag em uso na conta: {conta.tag} ({cidade or 'sem Cidade'}); antes: {antes}",
            por=liberada_por,
        )
    )


async def registrar_saida(session: AsyncSession, loja: UUID) -> None:
    """A conta em uso passou a "—": se for excluída depois, o robô não segue a tag que ela tinha.
    Não faz commit."""
    await flex_config.carregar()
    ultima = {t.loja: t for t in await _trocas(session)}.get(loja)
    if ultima is not None:
        session.add(
            flex_motor._log(
                acao="decidir",
                modo=flex_config.modo(),
                resultado="ok",
                integration_id=ultima.integracao,
                sku=str(loja),
                motivo="conta sem tag em uso: — em Cadastros › Contas",
            )
        )


# ---- A rodada do robô --------------------------------------------------------------


async def da_rodada(
    local: LocalFlex, contas: Collection[UUID]
) -> tuple[LocalFlex, Collection[UUID]]:
    """As tags em uso, acertadas com Cadastros › Contas, e as contas em que a rodada entra. Na conta
    que não der para ler nada é ligado, o desligar vale pela última leitura boa e os administradores
    são avisados."""
    em_uso = local.contas
    if em_uso is None:
        return local, contas
    onde: set[str] = set()
    falhou = False
    if em_uso.resto_no_local:
        tags = ", ".join(sorted({f".{t.lote}" for t in em_uso.contas.values()}))
        await _avisar("Flex: conta em outra tag", f"Nada foi ligado nas contas em {tags}.")
    else:
        try:
            async with session_scope() as s:
                # No pedido de uma pessoa (aprovar), a troca continua sendo do robô no Histórico.
                await s.execute(DESMARCAR_TRANSACAO)
                # Se `carregar` não conseguiu ler, ainda não se sabe se a chave vale.
                lidas = await _em_uso(s, local)
                if lidas is None or lidas.resto_no_local:
                    return await da_rodada(replace(local, contas=lidas), contas)
                nao_lidas = await _acertar(s, local)
                await s.flush()
                lidas = await _em_uso(s, local) or TagsEmUso()
                lidas = replace(lidas, so_desligam=lidas.so_desligam | nao_lidas)
                paradas = await flex_motor.integracoes_permitidas(s, lidas.so_desligam & {*contas})
                onde = {f"{ROTULOS[i.platform]} {i.name}" for i in paradas.values()}
            em_uso = lidas
        except Exception as exc:  # noqa: BLE001 — a rodada segue, só desligando
            logger.warning("flex_tag_em_uso_nao_acertou", erro=str(exc)[:200])
            em_uso = replace(em_uso, so_desligam=frozenset(em_uso.contas))
            onde, falhou = set(), True
    for lote in sorted({t.lote for t in em_uso.contas.values()} - LOTES_DE_VENDA):
        da_tag = {i for i, t in em_uso.contas.items() if t.lote == lote}
        (sem_tag, sem_composicao), leu = await _ler_codigos_sem_tag(lote)
        com_codigos = {
            i: replace(em_uso.contas[i], sem_tag=sem_tag, sem_composicao=sem_composicao)
            for i in da_tag
        }
        em_uso = replace(em_uso, contas={**em_uso.contas, **com_codigos})
        if not leu:
            em_uso = replace(em_uso, so_desligam=em_uso.so_desligam | da_tag)
            onde.add(f"contas em .{lote}")
        if not (leu or sem_tag):  # sem eles, quase toda mala do .cd pareceria fora da tag
            contas = frozenset(contas) - da_tag
    if not em_uso.contas:
        contas = frozenset()
    if falhou or onde or not em_uso.contas:
        em = f" em {', '.join(sorted(onde))}" if onde and not falhou else ""
        await _avisar("Flex: tags das contas não lidas", f"Nada foi ligado{em}.")
    return replace(local, contas=em_uso), contas


async def _acertar(session: AsyncSession, local: LocalFlex) -> set[UUID]:
    """A tag em uso segue a escolhida. Conta sem nenhuma entra só com a tag e a Cidade do local de
    saída; com outra, espera `liberar`. Devolve as integrações em uso cuja tag não deu para ler."""
    contas = await flex_tag_conta._contas(session)
    linhas = {f.store_info_id: f for f in (await session.execute(select(StoreInfoFlex))).scalars()}
    cadastro = await tags_de_envio(session)
    nao_lidas: set[UUID] = set()
    for c in contas:
        linha = linhas.get(c.store_id)
        if linha is None:
            continue
        if linha.flex_tag_id is None:
            linha.tag_em_uso = linha.cidade_em_uso = linha.em_uso_desde = None
        elif linha.tag_em_uso is None:
            if c.motivo is None and do_local(c, local):
                await por_em_uso(session, linha, c, c.cidade)
        elif (
            c.tag is None
            or c.integration_id is None
            or c.motivo == flex_tag_conta.INTEGRACAO_REPETIDA
            or (c.plataforma == "ml" and not c.cidade)
            # A .cd renomeada: o código da mala não tem tag, e nada mudou no estoque.
            or (linha.tag_em_uso == TAG_DO_CODIGO_SEM_TAG and linha.tag_em_uso not in cadastro)
        ):
            if c.integration_id:
                nao_lidas.add(c.integration_id)
        elif c.tag != linha.tag_em_uso:
            await por_em_uso(session, linha, c, c.cidade)
        elif c.cidade and not flex_local.mesma_cidade(c.cidade, linha.cidade_em_uso):
            await por_em_uso(session, linha, c, c.cidade, refazer=False)
    return nao_lidas


async def _ler_codigos_sem_tag(lote: str, kits: bool | None = None) -> tuple[SemTag, bool]:
    """Os códigos sem tag que são o próprio produto no lote (.cd, .dv), e se deu para ler agora;
    senão, os da última rodada, que o Redis guarda (o worker reinicia a cada publicação). No .cd,
    nenhum, ou metade dos de antes, não é mudança: é leitura que falhou, a não ser que dure
    `_CODIGOS_VALEM`. `kits`: com eles (o padrão é a chave "Kits entram")."""
    kits = flex_config.kits() if kits is None else kits
    da_tag = f".{lote}"
    chave = f"flex:codigos_do_{lote}:{'com' if kits else 'sem'}_kits"
    antes: SemTag = frozenset(), frozenset()
    try:
        if guardados := await redis_client.redis.get(chave):
            sem_tag, sem_composicao = json.loads(guardados)
            antes = frozenset(sem_tag), frozenset(sem_composicao)
        async with session_scope() as s:
            lidos = await flex_tag_conta._sem_tag(s, kits=kits, da_tag=da_tag)
        if da_tag != TAG_DO_CODIGO_SEM_TAG or len(lidos[0]) * 2 > len(antes[0]):
            guardar = json.dumps([sorted(codigos) for codigos in lidos])
            await redis_client.redis.set(chave, guardar, ex=_CODIGOS_VALEM)
            return lidos, True
    except Exception as exc:  # noqa: BLE001 — valem os da última rodada
        logger.warning("flex_tag_em_uso_codigos_sem_tag", lote=lote, erro=str(exc)[:200])
    return antes, False


async def _avisar(titulo: str, mensagem: str) -> None:
    """No sino dos administradores, até um por hora."""
    chave = f"flex_tag_em_uso:{titulo}:{flex_motor._agora():%Y%m%d%H}"
    await alerts.avisar_administradores(titulo, mensagem, dedupe_key=chave)


# ---- Liberar uma conta e a situação de cada uma --------------------------------------


@dataclass(frozen=True)
class Situacao:
    """O que a conferência mostra de cada conta."""

    tag: str | None  # a em uso (".sp")
    desde: datetime | None
    espera_liberacao: bool


def do_local(conta: ContaTag, local: LocalFlex) -> bool:
    """A tag da conta e a Cidade dela são as do local de saída?"""
    return conta.tag == f".{local.lote}" and flex_local.mesma_cidade(conta.cidade, local.cidade)


async def situacao(session: AsyncSession, contas: Iterable[ContaTag]) -> dict[UUID, Situacao]:
    """{conta: Situacao} das contas de `flex_tag_conta.calcular`. Só lê, com qualquer chave."""
    if not await tabela_no_ar(session):
        return {}
    linhas = {f.store_info_id: f for f in (await session.execute(select(StoreInfoFlex))).scalars()}
    local = flex_local.atual()
    out: dict[UUID, Situacao] = {}
    for c in contas:
        linha = linhas.get(c.store_id)
        tag = linha.tag_em_uso if linha and linha.flex_tag_id else None
        espera = tag is None and c.motivo is None and not do_local(c, local)
        out[c.store_id] = Situacao(tag, linha.em_uso_desde if tag else None, espera)
    return out


async def liberar(
    session: AsyncSession, iid: UUID, tag: str, *, confirmar: bool, por: UUID
) -> dict[str, Any]:
    """O que o robô faria na conta que espera liberação. Com `confirmar`, põe a tag dela em uso e
    ele passa a mexer nela na rodada seguinte. Não faz commit."""
    regra = flex_motor.FlexRegraError
    contas = [c for c in await flex_tag_conta.calcular(session, iid) if c.integration_id == iid]
    situacoes = await situacao(session, contas)
    contas = [c for c in contas if (x := situacoes.get(c.store_id)) and x.espera_liberacao]
    if not contas:
        raise regra("nada_a_liberar", "esta conta não espera liberação")
    conta = contas[0]
    if conta.tag != f".{tag.strip().lower().lstrip('.')}":
        raise regra("outra_tag", f"a tag da conta agora é {conta.tag}")
    if confirmar:
        em_uso = flex_local.atual().contas
        if em_uso is None or em_uso.resto_no_local:
            raise regra("chave_desligada", "a tag por conta ainda não está valendo no Flex")
        for c in contas:
            # Outra pessoa pode ter liberado a conta, ou trocado a tag dela, enquanto calculava.
            linha = await session.get(
                StoreInfoFlex, c.store_id, with_for_update=True, populate_existing=True
            )
            tag_agora = (await tags_das_contas(session, [c.store_id]) or {}).get(c.store_id)
            if linha is None or linha.tag_em_uso or not tag_agora:
                raise regra("nada_a_liberar", "esta conta não espera mais liberação")
            if tag_agora.strip().lower() != c.tag:
                raise regra("outra_tag", f"a tag da conta agora é {tag_agora}")
            await por_em_uso(session, linha, c, c.cidade, liberada_por=por)
    return {
        "conta": f"{ROTULOS[conta.plataforma]} {conta.conta}",
        "tag": conta.tag,
        "cidade": conta.cidade,
        "ligaria": conta.ligaria,
        "desligaria": conta.desligaria_por_motivo,
        "sem_leitura": conta.sem_leitura,
        "liberada": confirmar,
    }
