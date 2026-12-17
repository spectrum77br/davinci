"""Aba Chamados › IA de Chamado (Vinicius, 24/09/2026).

"Essa aba que vai criar é onde eu vou ensinar ele, e onde vai criando um manual —
quando acontecer isso e isso você faz isso". A IA de Chamado é o cérebro dos
chamados (hoje o Hermes no Mac Santiago, `chamados_cerebros`); aqui a pessoa:

- liga/desliga (desligada, ela não recebe caso nenhum e não decide nada — é o
  próprio servidor que trava, ver `routers/chamados.agent_analisar/analise`);
- escreve o manual (`chamados_ia_regras`), que a IA lê a cada passada;
- vê o que ela decidiu (as análises que ela gravou nos chamados) e marca ✓ acertou
  / ✗ errou. O ✗ leva a correção: vira instrução no chamado (a IA refaz na
  próxima passada) e aprendizado (vai pra IA a cada passada, ver
  `routers/chamados.agent_cerebro`).

Sem modo teste (decisão dele): ligada = decide de verdade.
"""

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin, require_permission
from app.models import (
    Chamado,
    ChamadoCerebro,
    ChamadoIaAvaliacao,
    ChamadoIaRegra,
    ChamadoMensagem,
    ChamadoProposta,
    User,
)
from app.models.chamado import CANAIS
from app.routers.chamados import (
    _clausula_do_usuario,
    _exigir_da_equipe,
    _trabalho_do_cerebro,
)
from app.schemas.chamados import (
    IaAvaliacaoIn,
    IaAvaliacaoOut,
    IaDecisaoOut,
    IaEstadoIn,
    IaEstadoOut,
    IaRegraIn,
    IaRegraOut,
    IaRegraPatch,
    PropostaOut,
    PropostasOut,
)
from app.services import chamados as svc
from app.services import chamados_lista
from app.services.excluir_varios import (
    MOTIVO_NAO_ENCONTRADO,
    LoteIn,
    id_uuid,
    responder_lote,
)
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()
# incluído ANTES do router da aba (senão "/ia" cairia em "/{chamado_id}")
router = APIRouter(prefix="/api/chamados/ia", tags=["chamados"])

_DECISOES = 40


def _nome(user: User | None) -> str | None:
    return nome_do_usuario(user) if user is not None else None


def _plataforma(valor: str | None) -> str | None:
    v = (valor or "").strip().lower()
    return None if v in ("", "todas") else v


async def _ia(session: AsyncSession) -> ChamadoCerebro:
    """O cérebro que a aba mostra e liga/desliga: o que está com a guarda
    (`exclusivo`); sem nenhum com a guarda, o mais antigo (como sempre foi).

    15/12/2026 (Marco: "vai fazendo td q dar pra gente so ativar"): na troca de
    guarda pro Gerente de Chamados a aba passa a mostrar e a ligar/desligar o
    gerente sem ninguém mexer na tela. Enquanto a guarda é da IA de Chamado (a
    mais antiga), nada muda."""
    ia = (
        await session.execute(
            select(ChamadoCerebro)
            .where(ChamadoCerebro.revoked_at.is_(None))
            .order_by(ChamadoCerebro.exclusivo.desc(), ChamadoCerebro.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if ia is None:
        raise HTTPException(404, detail={"code": "ia_sem_cadastro"})
    return ia


async def _nomes_dos_cerebros(session: AsyncSession) -> list[str]:
    """Os nomes que assinam decisão (todo cérebro cadastrado, com ou sem a guarda):
    depois da troca as decisões de quem saiu continuam na lista e aceitam ✓/✗."""
    return list(
        (
            await session.execute(
                select(ChamadoCerebro.nome).where(ChamadoCerebro.revoked_at.is_(None))
            )
        ).scalars()
    )


async def _nomes(session: AsyncSession, ids: set[UUID | None]) -> dict[UUID, str | None]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {
        u.id: _nome(u)
        for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()
    }


async def _decisoes_out(
    session: AsyncSession,
    ia: ChamadoCerebro,
    mensagem_id: UUID | None = None,
    *,
    equipe=None,
) -> list[IaDecisaoOut]:
    q = (
        select(ChamadoMensagem, Chamado, ChamadoIaAvaliacao)
        .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
        .outerjoin(ChamadoIaAvaliacao, ChamadoIaAvaliacao.mensagem_id == ChamadoMensagem.id)
        .where(
            ChamadoMensagem.tipo == "analise",
            ChamadoMensagem.autor_nome.in_(await _nomes_dos_cerebros(session)),
        )
    )
    if mensagem_id is not None:
        q = q.where(ChamadoMensagem.id == mensagem_id)
    else:
        # 25/09: decisão escondida pela lixeirinha do histórico sai da lista também
        q = q.where(ChamadoMensagem.excluida_at.is_(None))
    if equipe is not None:
        # Equipe (30/10/2026): só as decisões nos chamados da equipe.
        q = q.where(equipe)
    rows = (
        await session.execute(q.order_by(ChamadoMensagem.created_at.desc()).limit(_DECISOES))
    ).all()
    nomes = await _nomes(session, {av.updated_by for _m, _c, av in rows if av is not None})
    # M-1026 (Prévia 180): o nº do pedido na plataforma (e a plataforma) que o chamado não gravou
    # vem do espelho, em lote.
    vazios = await chamados_lista.vazios_da_leitura(session, (ch for _m, ch, _av in rows))
    return [
        IaDecisaoOut(
            mensagem_id=m.id,
            chamado_id=ch.id,
            pedido_bling=ch.pedido_bling,
            pedido_marketplace=vazios.pedido_marketplace(ch),
            plataforma=vazios.plataforma(ch),
            conta=ch.conta,
            quando=m.created_at,
            texto=m.texto,
            avaliacao=(
                IaAvaliacaoOut(
                    certo=av.certo,
                    correcao=av.correcao,
                    autor=nomes.get(av.updated_by),
                    quando=av.updated_at,
                )
                if av is not None
                else None
            ),
        )
        for m, ch, av in rows
    ]


async def _regras_out(session: AsyncSession) -> list[IaRegraOut]:
    regras = (
        (await session.execute(select(ChamadoIaRegra).order_by(ChamadoIaRegra.created_at)))
        .scalars()
        .all()
    )
    nomes = await _nomes(session, {r.updated_by or r.created_by for r in regras})
    return [
        IaRegraOut(
            id=r.id,
            quando=r.quando,
            faca=r.faca,
            plataforma=r.plataforma,
            ativa=r.ativa,
            autor=nomes.get(r.updated_by or r.created_by),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in regras
    ]


@router.get("", response_model=IaEstadoOut)
async def estado(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "view"))],
) -> IaEstadoOut:
    ia = await _ia(session)
    # Equipe (30/10/2026): o "esperando" e as decisões contam só os chamados
    # da equipe; o manual e o liga/desliga são da IA, iguais pra todos.
    equipe = await _clausula_do_usuario(session, user)
    trabalho = _trabalho_do_cerebro(None, list(CANAIS)).order_by(None)
    if equipe is not None:
        trabalho = trabalho.where(equipe)
    esperando = (
        await session.execute(select(func.count()).select_from(trabalho.subquery()))
    ).scalar_one()
    return IaEstadoOut(
        nome=ia.nome,
        ligada=ia.ligada,
        exclusivo=ia.exclusivo,
        ultima_passada=ia.last_used_at,
        esperando=esperando,
        regras=await _regras_out(session),
        decisoes=await _decisoes_out(session, ia, equipe=equipe),
    )


@router.get("/propostas", response_model=PropostasOut)
async def propostas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    abertos: bool = True,
) -> PropostasOut:
    """14/12/2026 (Marco): a lista Casos do Gerente da Chamados: cada chamado com o que o Gerente
    de Chamados responderia (`chamado_propostas`), do mais recente para o mais antigo. Só do
    administrador, como o Gerente inteiro (M-823). `abertos=false` traz também os já encerrados."""
    q = select(ChamadoProposta, Chamado).join(Chamado, Chamado.id == ChamadoProposta.chamado_id)
    if abertos:
        q = q.where(Chamado.resolvido.is_(False))
    linhas = (await session.execute(q.order_by(ChamadoProposta.updated_at.desc()).limit(500))).all()
    n_abertos = (
        await session.execute(
            select(func.count()).select_from(Chamado).where(Chamado.resolvido.is_(False))
        )
    ).scalar_one()
    com = (
        await session.execute(
            select(func.count())
            .select_from(ChamadoProposta)
            .join(Chamado, Chamado.id == ChamadoProposta.chamado_id)
            .where(Chamado.resolvido.is_(False))
        )
    ).scalar_one()
    # M-1026 (Prévia 180): o nº do pedido na plataforma vai junto e a plataforma vai pelo código
    # (o valor gravado é livre: 'mercado livre', 'tiktok shop', 'meli'); o que o chamado não
    # gravou vem do espelho, em lote.
    vazios = await chamados_lista.vazios_da_leitura(session, (ch for _p, ch in linhas))
    return PropostasOut(
        propostas=[
            PropostaOut(
                chamado_id=ch.id,
                pedido_bling=ch.pedido_bling,
                pedido_marketplace=vazios.pedido_marketplace(ch),
                plataforma=svc.plataforma_canonica(vazios.plataforma(ch)) or None,
                conta=ch.conta,
                origem=ch.origem,
                resolvido=ch.resolvido,
                aberto_em=ch.created_at,
                valor_sugerido=ch.valor_sugerido,
                valor_recuperado=ch.valor_recuperado,
                gerente=p.cerebro_nome,
                ficha=p.ficha,
                trava=p.trava,
                faria=p.faria,
                texto=p.texto,
                prova=p.prova,
                por_onde=p.por_onde,
                diferente=p.diferente,
                se_nao=p.se_nao,
                proxima_olhada=p.proxima_olhada,
                atualizada_em=p.updated_at,
            )
            for p, ch in linhas
        ],
        abertos=n_abertos,
        sem_proposta=max(0, n_abertos - com),
    )


@router.patch("", response_model=IaEstadoOut)
async def ligar(
    body: IaEstadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> IaEstadoOut:
    ia = await _ia(session)
    if ia.ligada != body.ligada:
        ia.ligada = body.ligada
        await session.commit()
        logger.info("chamados_ia_ligada", ligada=ia.ligada, por=_nome(user))
    return await estado(session, user)


@router.post("/regras", response_model=IaRegraOut, status_code=status.HTTP_201_CREATED)
async def criar_regra(
    body: IaRegraIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> IaRegraOut:
    r = ChamadoIaRegra(
        quando=body.quando,
        faca=body.faca,
        plataforma=_plataforma(body.plataforma),
        created_by=user.id,
        updated_by=user.id,
    )
    session.add(r)
    await session.commit()
    await session.refresh(r)
    logger.info("chamados_ia_regra_criada", regra=str(r.id), por=_nome(user))
    return next(x for x in await _regras_out(session) if x.id == r.id)


@router.patch("/regras/{regra_id}", response_model=IaRegraOut)
async def editar_regra(
    regra_id: UUID,
    body: IaRegraPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> IaRegraOut:
    r = await session.get(ChamadoIaRegra, regra_id)
    if r is None:
        raise HTTPException(404, detail={"code": "regra_nao_encontrada"})
    campos = body.model_fields_set
    if "quando" in campos:
        if not body.quando:
            raise HTTPException(422, detail={"code": "quando_vazio"})
        r.quando = body.quando
    if "faca" in campos:
        if not body.faca:
            raise HTTPException(422, detail={"code": "faca_vazio"})
        r.faca = body.faca
    if "plataforma" in campos:
        r.plataforma = _plataforma(body.plataforma)
    if "ativa" in campos and body.ativa is not None:
        r.ativa = body.ativa
    r.updated_by = user.id
    await session.commit()
    await session.refresh(r)
    return next(x for x in await _regras_out(session) if x.id == r.id)


async def _regra(session: AsyncSession, regra_id: UUID) -> ChamadoIaRegra:
    r = await session.get(ChamadoIaRegra, regra_id)
    if r is None:
        raise HTTPException(404, detail={"code": "regra_nao_encontrada"})
    return r


async def _apagar_regra(session: AsyncSession, regra_id: UUID, user: User) -> None:
    """Apagar UMA regra, como sempre foi: a que não existe é 404; o registro no log depois do
    commit. A lixeira das marcadas (M-565) chama esta mesma função para cada regra."""
    r = await _regra(session, regra_id)
    await session.delete(r)
    await session.commit()
    logger.info("chamados_ia_regra_apagada", regra=str(regra_id), por=_nome(user))


@router.delete("/regras/{regra_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_regra(
    regra_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> Response:
    await _apagar_regra(session, regra_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ==================================== M-565: as regras marcadas do Manual
# Harry 06/12/2026, pedido do dono (regra 18, a peça da M-550: services/excluir_varios.py): a
# caixinha em cada regra e, na barra, Desativar (ou Ativar, com todas as marcadas desativadas) e a
# lixeira. Cada regra passa pelo MESMO caminho de hoje: a mesma permissão (editar chamados, a do
# PATCH e do DELETE), a regra que não existe mais é recusada, e a mesma gravação — apagar é o
# DELETE de hoje (`_apagar_regra`, com o registro no log); desativar/ativar grava `ativa` e quem
# mexeu, como o PATCH {ativa} do botão da linha (sem registro no log, como hoje). A que já está
# desativada (no Ativar: já ativa) é recusada com o motivo e segue marcada na tela. Um commit por
# regra que passou; a recusada não para as outras. O Histórico fica como hoje (o gatilho da tabela
# marca cada transação da pessoa). A IA lê só as ativas: nada muda no uso delas.
MSG_REGRA_NAO_ENCONTRADA = "Regra não encontrada (já foi excluída?)."
MSG_JA_DESATIVADA = "já desativada"
MSG_JA_ATIVA = "já ativa"
_RESUMO_QUANDO = 80


def _quando_resumido(quando: str | None) -> str:
    t = " ".join((quando or "").split())
    return f"{t[:_RESUMO_QUANDO].rstrip()}…" if len(t) > _RESUMO_QUANDO else t


async def _uma_regra_do_lote(fazer, id_: str) -> None:
    """A ação de hoje numa regra marcada; o "não existe" com a frase da tela."""
    try:
        await fazer(id_uuid(id_))
    except HTTPException as e:
        d = e.detail
        codigo = d.get("code") if isinstance(d, dict) else d
        if e.status_code == 404 and codigo in ("regra_nao_encontrada", MOTIVO_NAO_ENCONTRADO):
            raise HTTPException(
                404,
                detail={"code": "regra_nao_encontrada", "mensagem": MSG_REGRA_NAO_ENCONTRADA},
            ) from e
        raise


async def _nomes_das_regras(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O "quando" resumido de cada id (para a recusa da regra que a tela não conhece)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(str(i)))
        except (ValueError, TypeError):
            continue
    if not uuids:
        return {}
    linhas = (
        await session.execute(
            select(ChamadoIaRegra.id, ChamadoIaRegra.quando).where(ChamadoIaRegra.id.in_(uuids))
        )
    ).all()
    return {str(i): _quando_resumido(q) for i, q in linhas}


async def _ativa_do_lote(session: AsyncSession, regra_id: UUID, ativa: bool, user: User) -> None:
    """Desativar (ou ativar) UMA regra marcada: a mesma gravação do PATCH {ativa} de hoje."""
    r = await _regra(session, regra_id)
    if r.ativa == ativa:
        raise HTTPException(
            409,
            detail={
                "code": "regra_ja_ativa" if ativa else "regra_ja_desativada",
                "mensagem": MSG_JA_ATIVA if ativa else MSG_JA_DESATIVADA,
            },
        )
    r.ativa = ativa
    r.updated_by = user.id


@router.post("/regras/excluir-varios")
async def excluir_varias_regras(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> dict:
    """Apagar as regras marcadas (cada uma como o DELETE de hoje). Sem detalhe por regra: o "só
    conferir" é recusado e nada sai."""

    async def fazer_um(id_: str) -> None:
        await _uma_regra_do_lote(lambda rid: _apagar_regra(session, rid, user), id_)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        nomes=lambda ids: _nomes_das_regras(session, ids),
        sessao=session,
    )


@router.post("/regras/desativar-varios")
async def desativar_varias_regras(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> dict:
    """Desativar as regras marcadas (cada uma como o "desativar" de hoje); a que já está
    desativada é recusada."""

    async def fazer_um(id_: str) -> None:
        await _uma_regra_do_lote(lambda rid: _ativa_do_lote(session, rid, False, user), id_)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        nomes=lambda ids: _nomes_das_regras(session, ids),
        sessao=session,
        chave="desativados",
    )


@router.post("/regras/ativar-varios")
async def ativar_varias_regras(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados_ia", "edit"))],
) -> dict:
    """Ativar as regras marcadas (cada uma como o "ativar" de hoje); a que já está ativa é
    recusada."""

    async def fazer_um(id_: str) -> None:
        await _uma_regra_do_lote(lambda rid: _ativa_do_lote(session, rid, True, user), id_)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        nomes=lambda ids: _nomes_das_regras(session, ids),
        sessao=session,
        chave="ativados",
    )


async def _decisao_da_ia(
    session: AsyncSession, mensagem_id: UUID, user: User
) -> tuple[ChamadoCerebro, ChamadoMensagem, Chamado]:
    ia = await _ia(session)
    m = await session.get(ChamadoMensagem, mensagem_id)
    if (
        m is None
        or m.tipo != "analise"
        or m.autor_nome not in await _nomes_dos_cerebros(session)
    ):
        raise HTTPException(404, detail={"code": "decisao_nao_encontrada"})
    ch = await session.get(Chamado, m.chamado_id)
    assert ch is not None
    # Equipe (30/10/2026): decisão em chamado de outra equipe → 403, como na aba.
    await _exigir_da_equipe(session, user, ch.id)
    return ia, m, ch


@router.put("/decisoes/{mensagem_id}/avaliacao", response_model=IaDecisaoOut)
async def avaliar(
    mensagem_id: UUID,
    body: IaAvaliacaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> IaDecisaoOut:
    """✓/✗ numa decisão. No ✗, a correção vira instrução no chamado — a IA refaz
    na próxima passada — salvo `refazer: false` (avaliação dada ao fechar o
    chamado) ou chamado Concluído: aí fica só o aprendizado."""
    ia, m, ch = await _decisao_da_ia(session, mensagem_id, user)
    av = (
        await session.execute(
            select(ChamadoIaAvaliacao).where(ChamadoIaAvaliacao.mensagem_id == m.id)
        )
    ).scalar_one_or_none()
    if av is None:
        av = ChamadoIaAvaliacao(mensagem_id=m.id, chamado_id=ch.id, created_by=user.id)
        session.add(av)
    mudou_correcao = not body.certo and (av.certo is not False or av.correcao != body.correcao)
    av.certo = body.certo
    av.correcao = None if body.certo else body.correcao
    av.updated_by = user.id
    if mudou_correcao and body.refazer and not ch.resolvido:
        session.add(
            svc.nova_mensagem(
                ch,
                texto=(
                    f"Correção de {_nome(user) or 'uma pessoa'} sobre a decisão da {m.autor_nome} "
                    f"de {m.created_at.astimezone(svc.SAO_PAULO):%d/%m %H:%M}: {body.correcao}"
                ),
                tipo="instrucao",
                direcao="sistema",
                autor_nome=_nome(user) or "usuário",
                autor_id=user.id,
                status="registrada",
            )
        )
    await session.commit()
    logger.info("chamados_ia_avaliacao", mensagem=str(m.id), certo=body.certo, por=_nome(user))
    return (await _decisoes_out(session, ia, mensagem_id=m.id))[0]


@router.delete("/decisoes/{mensagem_id}/avaliacao", response_model=IaDecisaoOut)
async def desfazer_avaliacao(
    mensagem_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> IaDecisaoOut:
    """Tira o ✓/✗ (a instrução que o ✗ mandou continua no histórico)."""
    ia, m, _ch = await _decisao_da_ia(session, mensagem_id, user)
    av = (
        await session.execute(
            select(ChamadoIaAvaliacao).where(ChamadoIaAvaliacao.mensagem_id == m.id)
        )
    ).scalar_one_or_none()
    if av is not None:
        await session.delete(av)
        await session.commit()
    return (await _decisoes_out(session, ia, mensagem_id=m.id))[0]
