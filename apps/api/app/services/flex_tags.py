"""O botão Flex de Estoque › Anúncios (M-1112, 18/12/2026): ligar e desligar o Flex por tag.

Pedido do dono: "Um Botão chamado flex. Nesse botão tem que existir uma forma de desligar o flex
das tags que podem enviar em massa nos anúncios. Ou seja, o sistema só desliga o flex se dentro
desse botão for desligado." Quem mexe: "somente ADM" (role ADMIN — não `flex_config.pode_ajustar`,
que também aceita o e-mail do cairo).

- A tag (linha de Cadastros › Tag de envio: .sp, .cd) desligada fica em `flex_tag_desligada`
  (sem linha = ligada; entra no Histórico). Vale para TODAS as contas com essa tag na coluna Flex de
  Cadastros › Contas (a tag do cadastro, não só a em uso: a .cd que espera liberação também).
- Desligar: a regra do robô quer DESLIGADO nessas contas com o motivo "Desligado no botão Flex por
  FULANO em dd/mm" (`flex_motor`, `integracoes_desligadas`) e nada é ligado; um job do worker
  (`flex_emergencia_run`, o caminho da emergência, que passa por cima do bloqueio da conta) desliga
  na hora todos os anúncios ligados delas e guarda quais (`flex_tag_desligou`).
- Ligar: apaga a linha, enfileira uma rodada (tudo volta pela regra do saldo) e o job liga de novo
  exatamente os que o botão desligou nas contas que o robô ainda não controla pelo saldo.
- Cada troca vira linha no `flex_log` com a ação "tag_flex" (sem anúncio).

Revisão de 18/12/2026:
- Cada DESLIGAR feito com a tag desligada (o job, a emergência e a rodada) entra na lista
  `flex_tag_desligou` na hora da escrita, na mesma transação da trilha (`flex_motor._escrever`);
  cada LIGAR do job de ligar tira o anúncio dela na hora. Um job que morre no meio não perde nada.
- Ligar a tag enquanto o desligamento dela (ou a emergência) ainda roda: 409, "espere o
  desligamento terminar". O job confere a tag a cada passo e dentro da trava de cada anúncio.
- Com a tag ligada e sem trabalho rodando, o que não voltou no último Ligar fica em `nao_voltaram`
  (a janela mostra) e o PUT ligado=true tenta de novo.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    FlexAnuncioEstado,
    FlexEmergencia,
    FlexLog,
    FlexTagDesligada,
    FlexTagDesligou,
    ProdutoCadastro,
    StoreInfo,
    StoreInfoFlex,
    User,
)
from app.services import flex_config
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

_SP = ZoneInfo("America/Sao_Paulo")
MOTIVO_BOTAO = "Desligado no botão Flex"
PLATAFORMAS = {"ml": "Mercado Livre", "shopee": "Shopee"}
ESPERA_LIBERACAO = "Espera liberação"
SEM_TAG_EM_USO = "Sem tag em uso no Flex"
# O trabalho da tag que parou de gravar andamento há mais que isto morreu (worker reiniciado).
_TRABALHO_VALE = timedelta(minutes=10)


def motivo_desligada(nome: str | None, em: datetime) -> str:
    """O motivo da regra e da tela: "Desligado no botão Flex por FULANO em dd/mm"."""
    quando = em.astimezone(_SP).strftime("%d/%m")
    return f"{MOTIVO_BOTAO} por {nome or '—'} em {quando}"


@dataclass(frozen=True)
class ContaDaTag:
    """Uma conta de Cadastros › Contas com tag na coluna Flex."""

    store_id: UUID
    tag_id: UUID
    tag: str  # ".sp"
    plataforma: str  # "ml" | "shopee"
    conta: str
    integration_id: UUID | None
    # Por que o robô NÃO liga e desliga pelo saldo nesta conta (None = liga e desliga).
    porque: str | None

    @property
    def controla(self) -> bool:
        return self.porque is None


async def contas_das_tags(session: AsyncSession) -> list[ContaDaTag]:
    """As contas do ML e da Shopee não arquivadas com tag na coluna Flex, com a integração (a regra
    do robô: `flex_tag_conta`) e o porquê de o robô não mexer pelo saldo. Só lê."""
    from app.services import flex_tag_conta, flex_tag_em_uso

    linhas = (
        await session.execute(
            select(StoreInfoFlex.store_info_id, StoreInfoFlex.flex_tag_id, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == StoreInfoFlex.flex_tag_id)
            .join(StoreInfo, StoreInfo.id == StoreInfoFlex.store_info_id)
            .where(StoreInfo.archived_at.is_(None))
        )
    ).all()
    tag_da_loja = {sid: (tid, (nome or "").strip().lower()) for sid, tid, nome in linhas}
    if not tag_da_loja:
        return []
    contas = [c for c in await flex_tag_conta._contas(session) if c.store_id in tag_da_loja]
    situacoes = await flex_tag_em_uso.situacao(session, contas)
    ativo = flex_config.tag_por_conta() == flex_config.TAG_ATIVO
    out: list[ContaDaTag] = []
    for c in contas:
        tag_id, tag = tag_da_loja[c.store_id]
        porque = c.motivo
        x = situacoes.get(c.store_id)
        if porque is None and ativo and (x is None or x.tag is None):
            porque = ESPERA_LIBERACAO if x is not None and x.espera_liberacao else SEM_TAG_EM_USO
        out.append(
            ContaDaTag(
                store_id=c.store_id,
                tag_id=tag_id,
                tag=tag,
                plataforma=c.plataforma,
                conta=c.conta,
                integration_id=c.integration_id,
                porque=porque,
            )
        )
    return out


async def _desligadas(session: AsyncSession) -> dict[UUID, tuple[datetime, str]]:
    """{tag: (quando, quem)} das tags desligadas no botão."""
    linhas = (
        await session.execute(
            select(FlexTagDesligada, User).outerjoin(
                User, User.id == FlexTagDesligada.desligada_por
            )
        )
    ).all()
    return {d.tag_id: (d.desligada_em, nome_do_usuario(u)) for d, u in linhas}


async def integracoes_desligadas(session: AsyncSession) -> dict[UUID, tuple[UUID, str]]:
    """{integração: (tag, motivo)} das contas cuja tag na coluna Flex de Cadastros › Contas está
    desligada no botão Flex — a regra do robô quer DESLIGADO nelas e nada é ligado. Conta que troca
    de tag no cadastro segue na hora a situação da tag nova. Sem tag desligada: 1 SELECT."""
    desligadas = await _desligadas(session)
    if not desligadas:
        return {}
    from app.services import flex_tag_conta

    lojas = (
        await session.execute(
            select(StoreInfoFlex.store_info_id, StoreInfoFlex.flex_tag_id)
            .join(StoreInfo, StoreInfo.id == StoreInfoFlex.store_info_id)
            .where(StoreInfoFlex.flex_tag_id.in_(list(desligadas)), StoreInfo.archived_at.is_(None))
        )
    ).all()
    tag_da_loja = dict(lojas)
    integracao = await flex_tag_conta.integracao_das_contas(session, list(tag_da_loja))
    out: dict[UUID, tuple[UUID, str]] = {}
    for loja, iid in integracao.items():
        tag = tag_da_loja[loja]
        em, nome = desligadas[tag]
        out[iid] = (tag, motivo_desligada(nome, em))
    return out


def _desligando(
    trabalhos: dict[UUID | None, FlexEmergencia], tag_id: UUID, agora: datetime
) -> FlexEmergencia | None:
    """O desligamento vivo da tag, ou a emergência (todas as tags) rodando."""
    for linha in (trabalhos.get(tag_id), trabalhos.get(None)):
        if linha is not None and linha.acao != "ligar" and _trabalho_vivo(linha, agora):
            return linha
    return None


def _trabalho_vivo(linha: FlexEmergencia | None, agora: datetime) -> bool:
    if linha is None:
        return False
    corte = agora - _TRABALHO_VALE
    if linha.status == "na_fila":
        return (linha.atualizado_em or linha.pedido_em) >= corte
    return linha.status == "rodando" and linha.atualizado_em >= corte


def _andamento(linha: FlexEmergencia | None, agora: datetime) -> dict[str, Any] | None:
    """O andamento do job da tag ("Desligando… N de M" / "Ligando… N de M" na tela)."""
    if not _trabalho_vivo(linha, agora):
        return None
    resumo = dict(linha.resumo or {})
    # `total` 0: o job ainda confere as contas (a tela mostra só "Desligando…"). O PUT já grava
    # um total provisório (os ligados conhecidos), trocado pelo de verdade com os alvos prontos.
    total = int(resumo.get("total") or resumo.get("alvos") or 0)
    feitos = min(int(resumo.get("processados") or 0), total) if total else 0
    return {"id": linha.id, "acao": linha.acao, "feitos": feitos, "total": total}


async def _ultimos_trabalhos(session: AsyncSession) -> dict[UUID | None, FlexEmergencia]:
    """O trabalho mais novo de cada tag (None = a emergência, todas as tags)."""
    linhas = (
        await session.execute(
            select(FlexEmergencia)
            .where(FlexEmergencia.pedido_em >= func.now() - timedelta(days=2))
            .order_by(FlexEmergencia.pedido_em.desc())
        )
    ).scalars()
    out: dict[UUID | None, FlexEmergencia] = {}
    for linha in linhas:
        out.setdefault(linha.tag_id, linha)
    return out


async def _contagens(
    session: AsyncSession, contas: list[ContaDaTag], desligada: bool, agora: datetime
) -> dict[str, int]:
    """Na loja agora: ligados; desligados com saldo (só nas contas que o robô controla);
    não autorizados; religados nos últimos 30 dias por terem sido desligados na conta."""
    todas = sorted({c.integration_id for c in contas if c.integration_id}, key=str)
    controla = sorted(
        {c.integration_id for c in contas if c.integration_id and c.controla}, key=str
    )
    if not todas:
        return {
            "ligados": 0,
            "desligados_com_saldo": 0,
            "nao_autorizados": 0,
            "nao_autorizados_plataformas": [],
            "religados_30d": 0,
        }
    e = FlexAnuncioEstado
    com_saldo: Any = and_(e.desejado == "ligado")
    if desligada:
        # Com a tag desligada a regra quer desligado: os que voltam a ligar são os com saldo
        # (o saldo da última decisão do robô).
        com_saldo = and_(e.motivo.like(f"{MOTIVO_BOTAO}%"), e.saldo_sp >= 1)
    linha = (
        await session.execute(
            select(
                func.count().filter(e.observado == "ligado"),
                func.count().filter(
                    e.integration_id.in_(controla),
                    e.observado == "desligado",
                    e.nao_autorizado_em.is_(None),
                    com_saldo,
                ),
                func.count().filter(e.nao_autorizado_em.is_not(None)),
            ).where(e.integration_id.in_(todas))
        )
    ).one()
    # A tela diz quem recusa ("o Mercado Livre recusa ligar").
    recusam = (
        await session.execute(
            select(e.plataforma)
            .where(e.integration_id.in_(todas), e.nao_autorizado_em.is_not(None))
            .group_by(e.plataforma)
        )
    ).scalars()
    from app.services.flex_motor import MOTIVO_RELIGADO

    religados = (
        await session.execute(
            select(func.count()).where(
                FlexLog.acao == "ligar",
                FlexLog.resultado == "ok",
                FlexLog.motivo.like(f"{MOTIVO_RELIGADO}%"),
                FlexLog.criado_em >= agora - timedelta(days=30),
                FlexLog.integration_id.in_(todas),
            )
        )
    ).scalar_one()
    return {
        "ligados": int(linha[0] or 0),
        "desligados_com_saldo": int(linha[1] or 0),
        "nao_autorizados": int(linha[2] or 0),
        "nao_autorizados_plataformas": sorted(PLATAFORMAS.get(p, p) for p in recusam),
        "religados_30d": int(religados or 0),
    }


async def _na_lista(session: AsyncSession) -> dict[UUID, dict[UUID, int]]:
    """{tag: {integração: quantos}} da lista `flex_tag_desligou` (o que o botão desligou e ainda
    não voltou)."""
    linhas = (
        await session.execute(
            select(FlexTagDesligou.tag_id, FlexTagDesligou.integration_id, func.count()).group_by(
                FlexTagDesligou.tag_id, FlexTagDesligou.integration_id
            )
        )
    ).all()
    out: dict[UUID, dict[UUID, int]] = defaultdict(dict)
    for tag_id, iid, n in linhas:
        out[tag_id][iid] = int(n)
    return out


def _nao_voltaram(lista: dict[UUID, int], contas: list[ContaDaTag]) -> int:
    """Quantos da lista estão nas contas da tag que o robô ainda não controla pelo saldo (nas
    outras, tudo volta pela regra: o job de ligar os tira da lista)."""
    fora = {c.integration_id for c in contas if c.integration_id and not c.controla}
    return sum(n for iid, n in lista.items() if iid in fora)


async def listar(session: AsyncSession, *, pode_mudar: bool) -> dict[str, Any]:
    """GET /api/flex/tags: uma linha por tag da coluna Flex de Cadastros › Contas (e a desligada
    que ficou sem conta), em A–Z. Só lê.

    `nao_voltaram` (revisão de 18/12/2026): com a tag ligada e sem trabalho rodando, quantos que o
    botão desligou não voltaram no último Ligar (a falha fica na lista) — a janela oferece "Tentar
    de novo" (o PUT ligado=true com a tag já ligada)."""
    agora = datetime.now(UTC)
    contas = await contas_das_tags(session)
    desligadas = await _desligadas(session)
    trabalhos = await _ultimos_trabalhos(session)
    na_lista = await _na_lista(session)
    por_tag: dict[UUID, list[ContaDaTag]] = defaultdict(list)
    nomes: dict[UUID, str] = {}
    for c in contas:
        por_tag[c.tag_id].append(c)
        nomes[c.tag_id] = c.tag
    faltam = [t for t in desligadas if t not in nomes]
    if faltam:
        q = select(ProdutoCadastro.id, ProdutoCadastro.nome).where(ProdutoCadastro.id.in_(faltam))
        nomes |= {i: (n or "").strip().lower() for i, n in (await session.execute(q)).all()}
    tags: list[dict[str, Any]] = []
    for tag_id in sorted(nomes, key=lambda t: (nomes[t], str(t))):
        lista = sorted(por_tag.get(tag_id, []), key=lambda c: (c.plataforma, c.conta.lower()))
        desligada = desligadas.get(tag_id)
        por_plataforma: dict[str, list[str]] = defaultdict(list)
        for c in lista:
            por_plataforma[c.plataforma].append(c.conta)
        trabalho = _andamento(trabalhos.get(tag_id), agora) or _andamento(
            trabalhos.get(None), agora
        )
        tags.append(
            {
                "tag_id": tag_id,
                "tag": nomes[tag_id],
                "ligado": desligada is None,
                "desligada_em": desligada[0] if desligada else None,
                "desligada_por": desligada[1] if desligada else None,
                "contas_por_plataforma": [
                    {"plataforma": PLATAFORMAS.get(p, p), "contas": sorted(n, key=str.lower)}
                    for p, n in sorted(
                        por_plataforma.items(), key=lambda x: PLATAFORMAS.get(x[0], x[0])
                    )
                ],
                "contas": [
                    {
                        "store_id": c.store_id,
                        "plataforma": PLATAFORMAS.get(c.plataforma, c.plataforma),
                        "conta": c.conta,
                        "controla": c.controla,
                        "porque": c.porque,
                    }
                    for c in lista
                ],
                **await _contagens(session, lista, desligada is not None, agora),
                "andamento": trabalho,
                "nao_voltaram": (
                    _nao_voltaram(na_lista.get(tag_id, {}), lista)
                    if desligada is None and trabalho is None
                    else 0
                ),
            }
        )
    return {"tags": tags, "pode_mudar": pode_mudar}


class TagError(Exception):
    def __init__(self, codigo: str, detalhe: str) -> None:
        super().__init__(detalhe)
        self.codigo, self.detalhe = codigo, detalhe


def _log_troca(
    tag: str, ligado: bool, nome: str, por: UUID | None, contas: int, *, texto: str | None = None
) -> FlexLog:
    from app.services import flex_motor

    acao = texto or f"{'ligou' if ligado else 'desligou'} o Flex da tag {tag}"
    return flex_motor._log(
        acao="tag_flex",
        modo=flex_config.modo(),
        resultado="ok",
        estado_antes="desligado" if ligado else "ligado",
        estado_depois="ligado" if ligado else "desligado",
        motivo=(
            f"botão Flex: {nome} {acao} ({contas} conta(s))"
            if texto is None
            else f"botão Flex: {nome} {acao} na tag {tag} ({contas} conta(s))"
        ),
        por=por,
    )


async def _trabalho(
    session: AsyncSession,
    *,
    tag_id: UUID | None,
    acao: str,
    iids: list[UUID],
    por: UUID | None,
    total: int | None = None,
) -> FlexEmergencia:
    from app.services import flex_motor

    m = flex_config.modo()
    # `botao_flex`: o job alcança exatamente as contas do escopo (a .cd fora da lista do Flex
    # também), guarda o que desligou e põe o motivo da tag (flex_motor._executar_emergencia).
    resumo = {**flex_motor._resumo_emergencia(m, flex_config.pode_escrever(m)), "botao_flex": True}
    if total is not None:
        # O total provisório da tela ("Desligando… 0 de N"): o job leva minutos conferindo as
        # contas antes de saber os alvos de verdade (e troca este número por eles).
        resumo["total"] = total
    linha = FlexEmergencia(
        por=por,
        escopo=sorted(str(i) for i in iids),
        modo=m,
        status="na_fila",
        aprovados=[],
        resumo=resumo,
        atualizado_em=datetime.now(UTC),
        tag_id=tag_id,
        acao=acao,
    )
    session.add(linha)
    await session.flush()
    return linha


async def mudar(
    session: AsyncSession, tag_id: UUID, *, ligado: bool, user: User
) -> FlexEmergencia | None:
    """PUT /api/flex/tags/{tag_id}: liga ou desliga o Flex da tag (o administrador já conferido
    na rota). Grava a linha (ou apaga), a trilha "tag_flex" e o trabalho do worker; o commit e a
    fila são da rota. Devolve o trabalho (None = nada a fazer: já estava assim e sem trabalho)."""
    contas = [c for c in await contas_das_tags(session) if c.tag_id == tag_id]
    atual = await session.get(FlexTagDesligada, tag_id, with_for_update=True)
    if not contas and atual is None:
        tag = await session.get(ProdutoCadastro, tag_id)
        if tag is None:
            raise TagError("tag_nao_encontrada", "tag não encontrada")
        raise TagError("tag_sem_conta", "nenhuma conta usa esta tag na coluna Flex")
    nome_tag = contas[0].tag if contas else ((await session.get(ProdutoCadastro, tag_id)).nome)
    iids = sorted({c.integration_id for c in contas if c.integration_id}, key=str)
    agora = datetime.now(UTC)
    trabalhos = await _ultimos_trabalhos(session)
    vivo = trabalhos.get(tag_id)
    total: int | None = None
    if ligado:
        # Revisão de 18/12/2026: ligar com o desligamento ainda rodando deixava a tag "Ligado" e o
        # job desligando tudo (ele só lia as marcas no começo) — nada voltava sozinho.
        if (desligando := _desligando(trabalhos, tag_id, agora)) is not None:
            quem = "a emergência do Flex" if desligando.tag_id is None else "o desligamento da tag"
            raise TagError(
                "desligando",
                f"espere o desligamento terminar: {quem} ainda está rodando "
                "(a janela mostra o andamento)",
            )
        if atual is None:
            if _trabalho_vivo(vivo, agora):
                return vivo
            # A tag já está ligada: o que não voltou no último Ligar (a falha fica na lista) é
            # tentado de novo; sem nada na lista, nada a fazer.
            pendentes = _nao_voltaram((await _na_lista(session)).get(tag_id, {}), contas)
            if not pendentes:
                return None
            session.add(
                _log_troca(
                    nome_tag,
                    True,
                    nome_do_usuario(user),
                    user.id,
                    len(contas),
                    texto=f"tentou de novo ligar {pendentes} anúncio(s) que não voltaram",
                )
            )
            return await _trabalho(
                session, tag_id=tag_id, acao="ligar", iids=iids, por=user.id, total=pendentes
            )
        await session.delete(atual)
        total = _nao_voltaram((await _na_lista(session)).get(tag_id, {}), contas)
    else:
        if atual is not None and _trabalho_vivo(vivo, agora) and vivo.acao == "desligar":
            return vivo
        if atual is None:
            session.add(FlexTagDesligada(tag_id=tag_id, desligada_em=agora, desligada_por=user.id))
            # As aprovações das contas saem (o motor de antes ligaria com uma aprovação velha).
            if iids:
                await session.execute(
                    FlexAnuncioEstado.__table__.update()
                    .where(
                        FlexAnuncioEstado.integration_id.in_(iids),
                        FlexAnuncioEstado.aprovado_em.is_not(None),
                    )
                    .values(aprovado_em=None, aprovado_por=None, atualizado_em=agora)
                )
        if iids:
            total = int(
                (
                    await session.execute(
                        select(func.count()).where(
                            FlexAnuncioEstado.integration_id.in_(iids),
                            FlexAnuncioEstado.observado == "ligado",
                        )
                    )
                ).scalar_one()
                or 0
            )
    session.add(_log_troca(nome_tag, ligado, nome_do_usuario(user), user.id, len(contas)))
    linha = await _trabalho(
        session,
        tag_id=tag_id,
        acao="ligar" if ligado else "desligar",
        iids=iids,
        por=user.id,
        total=total,
    )
    logger.warning(
        "flex_tag_mudou", tag=nome_tag, ligado=ligado, por=str(user.id), contas=len(contas)
    )
    return linha


async def desligar_todas(
    session: AsyncSession, user: User, *, trabalho: bool = True
) -> FlexEmergencia | None:
    """M-1114: a emergência desliga todas as tags com a mesma marca do botão (com quem apertou) e
    um trabalho só, que desliga também a conta sem tag (as da lista do Flex). Nada volta até um
    administrador ligar a tag na janela Flex. O commit e a fila são da rota.

    `trabalho=False`: só as marcas e as aprovações (já há uma emergência rodando). Devolve o
    trabalho (None: sem `trabalho`, ou nenhuma conta no Flex)."""
    agora = datetime.now(UTC)
    contas = await contas_das_tags(session)
    ja = {d.tag_id for d in (await session.execute(select(FlexTagDesligada))).scalars()}
    for tag_id, tag in sorted({(c.tag_id, c.tag) for c in contas}, key=lambda x: x[1]):
        if tag_id in ja:
            continue
        session.add(FlexTagDesligada(tag_id=tag_id, desligada_em=agora, desligada_por=user.id))
        n = sum(1 for c in contas if c.tag_id == tag_id)
        session.add(_log_troca(tag, False, nome_do_usuario(user), user.id, n))
        ja.add(tag_id)
    iids = {c.integration_id for c in contas if c.integration_id} | set(flex_config.contas())
    if not iids:
        return None
    await session.execute(
        FlexAnuncioEstado.__table__.update()
        .where(
            FlexAnuncioEstado.integration_id.in_(list(iids)),
            FlexAnuncioEstado.aprovado_em.is_not(None),
        )
        .values(aprovado_em=None, aprovado_por=None, atualizado_em=agora)
    )
    if not trabalho:
        return None
    linha = await _trabalho(
        session, tag_id=None, acao="desligar", iids=sorted(iids, key=str), por=user.id
    )
    logger.warning("flex_emergencia_tags", por=str(user.id), tags=len(ja), contas=len(iids))
    return linha


async def guardar_um(
    session: AsyncSession, tag_id: UUID, integration_id: UUID, external_id: str, plataforma: str
) -> None:
    """O anúncio que acabou de ser desligado com a tag desligada entra na lista (para ligar de novo
    exatamente estes nas contas que o robô não controla pelo saldo). Chamado por
    `flex_motor._escrever`, na mesma transação da escrita e da trilha (revisão de 18/12/2026: antes
    a lista só era gravada no fim do job, e o que a rodada desligava ficava de fora)."""
    from sqlalchemy.dialects.postgresql import insert

    await session.execute(
        insert(FlexTagDesligou)
        .values(
            tag_id=tag_id,
            integration_id=integration_id,
            external_id=external_id,
            plataforma=plataforma,
        )
        .on_conflict_do_nothing(index_elements=["tag_id", "integration_id", "external_id"])
    )


async def tirar_um(
    session: AsyncSession, tag_id: UUID, integration_id: UUID, external_id: str
) -> None:
    """O anúncio voltou (ligou, ou já estava ligado): sai da lista, na transação da escrita."""
    await session.execute(
        delete(FlexTagDesligou).where(
            FlexTagDesligou.tag_id == tag_id,
            FlexTagDesligou.integration_id == integration_id,
            FlexTagDesligou.external_id == external_id,
        )
    )


async def para_religar(session: AsyncSession, tag_id: UUID) -> list[FlexTagDesligou]:
    """Os anúncios que o botão desligou na tag, nas contas que o robô AINDA NÃO controla pelo saldo
    (os das que ele controla voltam pela regra: saem da lista aqui)."""
    contas = await contas_das_tags(session)
    da_tag = {c.integration_id: c for c in contas if c.tag_id == tag_id and c.integration_id}
    controladas = [iid for iid, c in da_tag.items() if c.controla]
    # Também sai o que é de conta que deixou a tag (trocou na coluna Flex de Cadastros › Contas).
    await session.execute(
        delete(FlexTagDesligou).where(
            FlexTagDesligou.tag_id == tag_id,
            or_(
                FlexTagDesligou.integration_id.in_(controladas),
                FlexTagDesligou.integration_id.not_in(list(da_tag) or [tag_id]),
            ),
        )
    )
    return list(
        (
            await session.execute(
                select(FlexTagDesligou)
                .where(FlexTagDesligou.tag_id == tag_id)
                .order_by(FlexTagDesligou.integration_id, FlexTagDesligou.external_id)
            )
        ).scalars()
    )


async def tag_desligada(session: AsyncSession, tag_id: UUID) -> bool:
    return await session.get(FlexTagDesligada, tag_id) is not None
