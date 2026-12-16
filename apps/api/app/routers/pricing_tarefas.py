"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026).

O departamento das listas vem por `segment_id` (a raiz) ou por `dept` (o slug do `?dept=` da
tela, a mesma régua do `/accounts`): quem vê a Tabela de Preços sem a permissão `segmentos`
não lê /api/segments e não tem o id da raiz.

Tarefas (tabela `pricing_tarefas`; os centros em `pricing_tarefa_centros`, M-501):
- GET    /api/pricing/tarefas?segment_id=   — M-823 (Eduardo 12/12/2026): só o administrador
  (o Gerente inteiro é só dele; quem não é leva 403 {"code": "admin_only"}; até 12/12 era a
  permissão `tabela_precos_tarefas`). TODAS as tarefas do departamento, sem a cerca de equipe
  da Contas. M-501
  (05/12/2026): com o centro (`segment_id` ou `dept`), as que têm aquele centro entre os
  seus; sem nenhum dos dois, todas as tarefas, cada uma uma vez só.
- GET    /api/pricing/tarefas/opcoes?segment_id= — o mesmo view: o que os menus oferecem e o
  total do "Todas (N)" das células; usuários e equipes da Cobrança só para o administrador.
  M-501: `segment_id` (ou `dept`) pode vir repetido — a união das contas dos centros.
- POST   /api/pricing/tarefas               — só administrador (201). M-501: `segment_ids`
  (ou o `segment_id` sozinho, a tela de antes).
- PATCH  /api/pricing/tarefas/{id}          — só administrador; corpo parcial (M-501: troca
  os centros com `segment_ids` ou `segment_id`).
- DELETE /api/pricing/tarefas/{id}          — só administrador (204; a confirmação é na tela).
- POST   /api/pricing/tarefas/excluir-varios — só administrador. M-573 (06/12/2026, pedido do
  dono; regra 18, a peça da M-550): Vendas › Tarefas exclui as MARCADAS de uma vez, pela lixeira
  da barra (a lixeira de cada linha saiu). Contrato em `services/excluir_varios.py`; cada tarefa
  passa pela MESMA exclusão do DELETE (`_excluir_tarefa`).
Gerentes (M-718, 10/12/2026; services/gerentes.py): a tarefa tem área (`area`, migration 0608):
"vendas" (as de antes; o padrão) ou a tela do Gerente ("estoque"…). A lista, as opções e o Resumo
leem uma área por vez (`?area=`; ausente = Vendas, como antes), para quem vê a tela da área (a
Vendas com as permissões de antes; o Estoque, quem abre o Estoque). O POST grava a área do corpo
(ausente = Vendas); a edição não a muda. A melhoria vale na linha de uma área cujo Resumo a pessoa
lê.

M-722 (10/12/2026): a área sem centro (a Marketing, `AREAS_SEM_CENTRO`) lê a lista e o Resumo sem
`segment_id`/`dept` (são ignorados); as opções dela trazem as marcas e as redes sociais no lugar das
plataformas e das contas.

M-728 (10/12/2026): a Contas (Financeiro › Contas › Gerente) também é sem o centro da Vendas: as
opções trazem os centros do cadastro e os agentes (Fornecedor e Cliente); o Resumo dela, o centro e
o Agente da tarefa de cada linha (de hoje). É só do administrador: quem não é leva 403
{"code": "admin_only"} nas leituras (`gerentes.exigir`), como a tela da Contas.

M-801 (11/12/2026): a Valuation (só do administrador, como a Contas) e a Compras (quem tem o ver de
`importacao`) também sem centro: as opções sem centros, agentes, marcas e redes (só os usuários do
menu, para o administrador); o Resumo delas nasce vazio (nada grava nele).
Criar, editar e excluir são conferidos na rota (`require_admin`), como em /tarefas. As regras
da M-218 (422 com frase curta) ficam em `services/precos_tarefas.aplicar`. M-504 (05/12/2026): o
corpo aceita a cobrança "nenhuma" e o Informativo (`informativo_tipo`, `informativo_usuario_id`;
sem o campo, a tarefa nova fica "nenhum" e a edição não mexe), com os usuários do mesmo menu.

Resumo (tabela `pricing_tarefas_resumo`, gravada pelo disparo do worker):
- GET   /api/pricing/resumo?segment_id=&de=&ate=&erro= — M-823: só o administrador (até 12/12,
  a permissão `tabela_precos`).
  O centro é o GRAVADO na linha: desde a M-501, o da conta (a tarefa pode ter vários).
  Só as linhas cuja equipe GRAVADA é de quem vê (`users.sales_teams`, como a aba Contas;
  administrador e quem tem `tabela_precos_todas_contas` veem tudo). `erro` (true/false) filtra
  ANTES do teto: a tela abre com Erro = Sim e a pendência antiga não pode sumir atrás das
  linhas sem erro. Mais novas primeiro, no máximo `TETO_RESUMO` linhas (`cortado` diz se
  havia mais).
- PATCH /api/pricing/resumo/{id}/melhoria    — o administrador (M-823) escreve e edita a melhoria
  (só linha com erro); o aviso "Escreva a melhoria" da linha sai do sino.
- PATCH /api/pricing/resumo/{id}/melhoria-equipe — M-828 (13/12/2026): a Melhoria da equipe (a
  orientação ao gerente, em qualquer linha; vazia limpa). Só o administrador.
- POST /api/pricing/resumo/excluir-varios — M-828: exclui só as linhas MARCADAS do Resumo (ids, até
  1.000), cada uma conferida de novo. Só o administrador.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import PricingTarefa, PricingTarefaResumo, User, UserRole
from app.models.pricing_tarefa import AREA_CONTAS, AREA_MARKETING, AREA_VENDAS, AREAS_SEM_CENTRO
from app.schemas.pricing_tarefas import (
    MelhoriaEquipeIn,
    MelhoriaIn,
    ResumoListaOut,
    ResumoOut,
    TarefaCreate,
    TarefaOut,
    TarefaPatch,
    TarefasOpcoesOut,
)
from app.services import gerentes
from app.services import precos_tarefas as svc
from app.services.equipes import equipes_do_cadastro
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.precos_tarefas_disparo import itens_da_tarefa

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pricing", tags=["pricing"])

# M-828: a frase da linha que já saiu do Resumo (ou que a pessoa não lê) e o tamanho da Melhoria
# da equipe.
MOTIVO_RESUMO_SUMIU = "Esta linha já não está no Resumo."
LIMITE_MELHORIA_EQUIPE = 2000


def _recusa(e: svc.TarefaInvalidaError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=e.mensagem)


def _ver_area(oque: gerentes.Oque):
    """M-718: quem lê a lista de tarefas (`oque="tarefas"`) ou o Resumo da área do `?area=`
    (ausente = a Vendas). Área sem tela: 422 "Área inválida."; quem não é administrador: 403
    {"code": "admin_only"} (M-823, Eduardo 12/12/2026: o Gerente é só do administrador; até 12/12,
    o 403 no formato do `require_permission`)."""

    async def dep(
        user: Annotated[User, Depends(require_active_user)],
        area: str | None = Query(None),
    ) -> User:
        gerentes.exigir(user, gerentes.validar_area(area), oque)
        return user

    return dep


async def _departamento(session: AsyncSession, segment_id: UUID | None, dept: str | None) -> UUID:
    """A raiz do departamento: o `segment_id` ou, sem ele, a do slug `dept` (400
    invalid_department se não existir, como no `/accounts`)."""
    if segment_id is not None:
        return segment_id
    if dept:
        from app.routers.pricing import _resolve_root_segment_id  # tardio: o router importa muito

        raiz = await _resolve_root_segment_id(session, dept)
        if raiz is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        return raiz
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "segment_id_required"}
    )


async def _centros_da_consulta(
    session: AsyncSession, segment_ids: list[UUID] | None, depts: list[str] | None
) -> list[UUID]:
    """M-501: os centros das opções, com `segment_id` e `dept` repetidos (a união das contas
    dos centros marcados). As mesmas regras de `_departamento`: o `segment_id` vale antes do
    slug; slug que não é raiz, 400; nenhum dos dois, 422."""
    if segment_ids:
        return list(dict.fromkeys(segment_ids))
    if depts:
        return list(dict.fromkeys([await _departamento(session, None, d) for d in depts]))
    return [await _departamento(session, None, None)]


async def _tarefa(session: AsyncSession, tarefa_id: UUID, *, travar: bool = False) -> PricingTarefa:
    """`travar` (a edição, M-345): SELECT … FOR UPDATE e a linha relida do banco. O disparo
    reserva com FOR UPDATE SKIP LOCKED: enquanto a edição segura a linha, ele passa reto e a
    pega no tique seguinte; se ele a reservou antes, a edição espera e lê o horário que ele
    gravou (a troca de frequência compara com esse)."""
    t = await session.get(
        PricingTarefa,
        tarefa_id,
        with_for_update=True if travar else None,
        populate_existing=travar,
    )
    if t is None:
        raise HTTPException(404, detail={"code": "tarefa_not_found"})
    return t


# =============================================================================
# Tarefas (M-218)
# =============================================================================


@router.get("/tarefas", response_model=list[TarefaOut])
async def listar_tarefas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_ver_area("tarefas"))],
    segment_id: UUID | None = Query(None),
    dept: str | None = Query(None),
    area: str | None = Query(None),
) -> list[TarefaOut]:
    # M-501: com o centro, as tarefas que o têm entre os seus (a tela de antes lê um
    # departamento por vez); sem ele, todas, uma vez só. M-718: só as da área (ausente =
    # Vendas): a lista de cada Gerente é própria.
    area_ok = gerentes.validar_area(area)
    stmt = select(PricingTarefa).where(PricingTarefa.area == area_ok)
    # M-722: a área sem centro ignora o centro pedido (as tarefas dela não têm).
    if area_ok not in AREAS_SEM_CENTRO and (segment_id is not None or dept):
        raiz = await _departamento(session, segment_id, dept)
        stmt = stmt.where(svc.clausula_tarefas_do_centro(raiz))
    rows = (await session.execute(stmt)).scalars().all()
    return await svc.tarefas_out(session, rows)


@router.get("/tarefas/opcoes", response_model=TarefasOpcoesOut)
async def opcoes_das_tarefas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver_area("tarefas"))],
    segment_id: list[UUID] | None = Query(None),
    dept: list[str] | None = Query(None),
    area: str | None = Query(None),
) -> TarefasOpcoesOut:
    # M-718: as opções são as mesmas em toda área (centros, plataformas, contas e usuários); o
    # `?area=` só decide quem lê.
    # Quem só vê recebe as plataformas e as contas (o "Todas (N)" das células, M-219 item 4);
    # os usuários e as equipes da Cobrança são do menu, que só o administrador abre.
    # M-722: a área sem centro (a Marketing): as marcas e as redes no lugar dos centros, das
    # plataformas e das contas (sem `segment_id`/`dept`).
    area_ok = gerentes.validar_area(area)
    if area_ok in AREAS_SEM_CENTRO:
        return await svc.opcoes_sem_centro(
            session, area_ok, com_usuarios=user.role == UserRole.ADMIN
        )
    centros = await _centros_da_consulta(session, segment_id, dept)
    return await svc.opcoes(session, centros, com_usuarios=user.role == UserRole.ADMIN)


@router.post("/tarefas", response_model=TarefaOut, status_code=status.HTTP_201_CREATED)
async def criar_tarefa(
    body: TarefaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> TarefaOut:
    # M-718: o Gerente da tarefa nova (ausente = Vendas); área sem tela, 422.
    area = gerentes.validar_area(body.area)
    t = PricingTarefa(criado_por=admin.id, ativo=True, area=area)
    try:
        centros = await svc.aplicar(session, t, body.model_dump(), nova=True)
    except svc.TarefaInvalidaError as e:
        raise _recusa(e) from e
    session.add(t)
    await session.flush()
    # M-501: os centros depois da tarefa (a FK da ligação aponta para ela). M-722: a tarefa sem
    # centro (Marketing) não tem nenhum.
    if t.segment_id is not None:
        await svc.gravar_centros(session, t.id, centros or [t.segment_id])
    await session.commit()
    await session.refresh(t)
    logger.info(
        "precos_tarefa_criada",
        id=str(t.id),
        segment_id=str(t.segment_id),
        segment_ids=[str(c) for c in centros or ()],
        area=area,
    )
    return (await svc.tarefas_out(session, [t]))[0]


@router.patch("/tarefas/{tarefa_id}", response_model=TarefaOut)
async def editar_tarefa(
    tarefa_id: UUID,
    body: TarefaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> TarefaOut:
    t = await _tarefa(session, tarefa_id, travar=True)
    try:
        centros = await svc.aplicar(session, t, body.model_dump(exclude_unset=True), nova=False)
    except svc.TarefaInvalidaError as e:
        await session.rollback()
        raise _recusa(e) from e
    if centros is not None:
        # M-501: trocou os centros (a linha da tarefa segue travada até o commit).
        await svc.gravar_centros(session, t.id, centros)
    await session.commit()
    await session.refresh(t)
    return (await svc.tarefas_out(session, [t]))[0]


async def _excluir_tarefa(session: AsyncSession, tarefa_id: UUID) -> None:
    """A exclusão de UMA tarefa (o DELETE de hoje e cada marcada do excluir-varios, M-573): a
    tarefa tem que existir (404 "tarefa_not_found"); sai do banco. As linhas do Resumo ficam
    (tarefa_id vira NULL pela FK: a foto do disparo continua) e os centros dela saem junto (a
    ligação é CASCADE). O commit fica com quem chama."""
    t = await _tarefa(session, tarefa_id)
    await session.delete(t)
    await session.flush()


@router.delete("/tarefas/{tarefa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_tarefa(
    tarefa_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> Response:
    await _excluir_tarefa(session, tarefa_id)
    await session.commit()
    logger.info("precos_tarefa_excluida", id=str(tarefa_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# M-573 (06/12/2026, pedido do dono; regra 18, a peça da M-550): a lixeira da barra exclui as
# tarefas MARCADAS de uma vez. A que não existe mais volta recusada com esta frase (o DELETE de
# hoje continua com o código "tarefa_not_found").
MOTIVO_TAREFA_SUMIU = "Tarefa não encontrada (já tinha saído)."


def _nome_curto(texto: str | None, limite: int = 80) -> str:
    """O nome da tarefa como a tela mostra em negrito: a 1ª linha de `itens_da_tarefa`
    ("desconto 1.se o produto…" → "desconto"); comprida, cortada com "…"."""
    try:
        itens = itens_da_tarefa(texto or "")
    except Exception:  # noqa: BLE001 — o nome nunca derruba o lote
        itens = []
    nome = " ".join((itens[0] if itens else (texto or "")).split())
    return nome if len(nome) <= limite else nome[: limite - 1].rstrip() + "…"


async def _nomes_tarefas(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada marcada nos recusados: "tarefa · Centro de custo · Plataforma", como a
    janela lista (há nomes repetidos: "desconto · Celular · Amazon" e "desconto · Celular · ML")."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    if not uuids:
        return {}
    tarefas = (
        (await session.execute(select(PricingTarefa).where(PricingTarefa.id.in_(uuids))))
        .scalars()
        .all()
    )
    centros = await svc.centros_das_tarefas(session, tarefas)
    nomes_centros = await svc.nomes_dos_centros(
        session, {c for lista in centros.values() for c in lista}
    )
    await svc.ler_plataformas_da_vendas(session)  # M-769: os nomes do cadastro, lidos uma vez
    out: dict[str, str] = {}
    for t in tarefas:
        partes = [_nome_curto(t.tarefa)]
        centro = ", ".join(nomes_centros.get(c, "") for c in centros.get(t.id, []) if c)
        if centro:
            partes.append(centro)
        plataformas = sorted(
            (svc.rotulo_plataforma(p) for p in t.plataformas or []), key=str.casefold
        )
        if plataformas:
            partes.append(", ".join(plataformas))
        out[str(t.id)] = " · ".join(partes)
    return out


@router.post("/tarefas/excluir-varios")
async def excluir_varias_tarefas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    """Exclui as tarefas marcadas (contrato em app/services/excluir_varios.py).

    Cada uma passa pela MESMA exclusão do DELETE de hoje (`_excluir_tarefa`): só administrador
    (a mesma dependência; quem não é recebe 403 "admin_only" e nada sai), a tarefa tem que
    existir (a que já saiu volta recusada com o motivo e não para as outras), um commit por
    tarefa, até 1.000 de uma vez. O Resumo já gravado fica como o DELETE deixa (tarefa_id
    NULL). Sem detalhe por tarefa: o "só conferir" é recusado sem ler nem apagar nada. O
    Histórico registra cada uma como hoje (o gatilho das tabelas), nada a mais. Com a tarefa
    fora do banco, o disparo do worker não a acha mais: a cobrança e o informativo param."""

    async def fazer_um(id_: str) -> None:
        try:
            await _excluir_tarefa(session, id_uuid(id_))
        except HTTPException as e:
            if e.status_code == status.HTTP_404_NOT_FOUND:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND,
                    detail={"code": "tarefa_not_found", "mensagem": MOTIVO_TAREFA_SUMIU},
                ) from e
            raise

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_tarefas(session, ids),
    )
    for id_ in r.get("excluidos", []):
        logger.info("precos_tarefa_excluida", id=id_, via="excluir_varios")
    return r


# =============================================================================
# Resumo (M-221)
# =============================================================================


@router.get("/resumo", response_model=ResumoListaOut)
async def listar_resumo(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver_area("resumo"))],
    segment_id: UUID | None = Query(None),
    dept: str | None = Query(None),
    de: date | None = Query(None),
    ate: date | None = Query(None),
    erro: bool | None = Query(None),
    area: str | None = Query(None),
) -> ResumoListaOut:
    if de is not None and ate is not None and de > ate:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A data inicial precisa ser antes da final.",
        )
    area_ok = gerentes.validar_area(area)
    sem_centro = area_ok in AREAS_SEM_CENTRO
    await equipes_do_cadastro(session)  # M-928: o Nome das equipes da linha (`resumo_out`)
    equipes = await svc.equipes_que_ve(session, user)
    filtros = [
        # M-718: só as linhas da área (ausente = Vendas).
        PricingTarefaResumo.area == area_ok,
        svc.clausula_resumo_visivel(equipes),
        svc.clausula_periodo(de, ate),
    ]
    # M-722: a área sem centro (a Marketing) lê sem o centro.
    if not sem_centro:
        filtros.append(
            PricingTarefaResumo.segment_id == await _departamento(session, segment_id, dept)
        )
    if erro is not None:
        filtros.append(PricingTarefaResumo.erro.is_(erro))
    rows = (
        (
            await session.execute(
                select(PricingTarefaResumo)
                .where(*filtros)
                .order_by(*svc.ordem_do_resumo())
                .limit(svc.TETO_RESUMO + 1)
            )
        )
        .scalars()
        .all()
    )
    linhas = [svc.resumo_out(r) for r in rows[: svc.TETO_RESUMO]]
    if area_ok == AREA_CONTAS:
        # M-728: o centro do cadastro e o Agente da tarefa de cada linha (os de hoje).
        da_contas = await svc.centro_e_agente_das_linhas(session, rows[: svc.TETO_RESUMO])
        for out in linhas:
            if out.tarefa_id in da_contas:
                out.centro_custo, out.agente = da_contas[out.tarefa_id]
    elif area_ok == AREA_MARKETING:
        # M-722: as marcas e as redes da tarefa de cada linha (as de hoje). M-801: a Valuation e
        # a Compras não têm marcas nem redes (e nada grava no Resumo delas).
        da_tarefa = await svc.marcas_e_redes_das_linhas(session, rows[: svc.TETO_RESUMO])
        for out in linhas:
            if out.tarefa_id in da_tarefa:
                out.marcas, out.redes = da_tarefa[out.tarefa_id]
    return ResumoListaOut(linhas=linhas, cortado=len(rows) > svc.TETO_RESUMO)


async def _le_algum_resumo(user: Annotated[User, Depends(require_active_user)]) -> User:
    """M-718: quem não lê o Resumo de nenhuma área (M-823: quem não é administrador) recebe o
    403 {"code": "admin_only"}, numa dependência: o 403 vem antes do 422 do corpo."""
    if not gerentes.areas_do_resumo(user):
        gerentes.exigir(user, AREA_VENDAS, "resumo")
    return user


@router.patch("/resumo/{resumo_id}/melhoria", response_model=ResumoOut)
async def gravar_melhoria(
    resumo_id: UUID,
    body: MelhoriaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_le_algum_resumo)],
) -> ResumoOut:
    # M-718: a linha é de uma área; a de uma área cujo Resumo a pessoa não lê fica fora da cerca
    # (404).
    areas = gerentes.areas_do_resumo(user)
    await equipes_do_cadastro(session)  # M-928, como no GET
    equipes = await svc.equipes_que_ve(session, user)
    linha = (
        await session.execute(
            select(PricingTarefaResumo).where(
                PricingTarefaResumo.id == resumo_id,
                PricingTarefaResumo.area.in_(areas),
                svc.clausula_resumo_visivel(equipes),
            )
        )
    ).scalar_one_or_none()
    if linha is None:
        # Fora da cerca é como se não existisse.
        raise HTTPException(404, detail={"code": "resumo_not_found"})
    if not linha.erro:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Só a linha com erro recebe melhoria.",
        )
    texto = (body.melhoria or "").strip()
    if not texto:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Escreva a melhoria.")
    linha.melhoria = texto
    linha.melhoria_por = user.id
    linha.melhoria_por_nome = svc.nome_do_usuario(user)
    linha.melhoria_em = datetime.now(UTC)
    await svc.tirar_aviso_da_melhoria(session, linha.id)
    await session.commit()
    await session.refresh(linha)
    return svc.resumo_out(linha)


async def _linha_do_resumo(
    session: AsyncSession, user: User, resumo_id: UUID, *, travar: bool = False
) -> PricingTarefaResumo:
    """A linha do Resumo dentro da cerca de quem pede (as áreas cujo Resumo lê e as equipes que vê);
    fora dela é como se não existisse (404 `resumo_not_found`)."""
    consulta = select(PricingTarefaResumo).where(
        PricingTarefaResumo.id == resumo_id,
        PricingTarefaResumo.area.in_(gerentes.areas_do_resumo(user)),
        svc.clausula_resumo_visivel(await svc.equipes_que_ve(session, user)),
    )
    if travar:
        consulta = consulta.with_for_update()
    linha = (await session.execute(consulta)).scalar_one_or_none()
    if linha is None:
        raise HTTPException(
            404, detail={"code": "resumo_not_found", "mensagem": MOTIVO_RESUMO_SUMIU}
        )
    return linha


@router.patch("/resumo/{resumo_id}/melhoria-equipe", response_model=ResumoOut)
async def gravar_melhoria_equipe(
    resumo_id: UUID,
    body: MelhoriaEquipeIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_le_algum_resumo)],
) -> ResumoOut:
    """M-828 (13/12/2026): a Melhoria da equipe — a orientação ao gerente, digitada na linha (com
    ou sem erro). Texto vazio (ou só espaços) limpa. Grava só os campos novos (`melhoria_equipe*`);
    o `melhoria` antigo (o texto do robô) fica como está. Só o administrador (M-823): quem não é
    leva 403 {"code": "admin_only"} (a dependência, antes do corpo). Escrita, tira do sino o aviso
    "Escreva a melhoria" da linha (a coluna Melhoria da tela agora é esta). O robô (M-829) lê a
    mais recente da mesma tarefa, plataforma e conta."""
    await equipes_do_cadastro(session)  # M-928, como no GET
    linha = await _linha_do_resumo(session, user, resumo_id, travar=True)
    texto = (body.melhoria_equipe or "").strip()
    if len(texto) > LIMITE_MELHORIA_EQUIPE:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"A Melhoria tem no máximo {LIMITE_MELHORIA_EQUIPE} letras.",
        )
    if texto:
        linha.melhoria_equipe = texto
        linha.melhoria_equipe_por = user.id
        linha.melhoria_equipe_por_nome = svc.nome_do_usuario(user)
        linha.melhoria_equipe_em = datetime.now(UTC)
        await svc.tirar_aviso_da_melhoria(session, linha.id)
    else:
        linha.melhoria_equipe = None
        linha.melhoria_equipe_por = None
        linha.melhoria_equipe_por_nome = None
        linha.melhoria_equipe_em = None
    await session.commit()
    await session.refresh(linha)
    return svc.resumo_out(linha)


async def _nomes_do_resumo(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada linha marcada nos recusados: "tarefa · Plataforma · conta" (o título)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    if not uuids:
        return {}
    linhas = (
        (
            await session.execute(
                select(PricingTarefaResumo).where(PricingTarefaResumo.id.in_(uuids))
            )
        )
        .scalars()
        .all()
    )
    await svc.ler_plataformas_da_vendas(session)
    return {
        str(r.id): " · ".join(
            p for p in (_nome_curto(r.tarefa), svc.rotulo_plataforma(r.plataforma), r.conta) if p
        )
        for r in linhas
    }


@router.post("/resumo/excluir-varios")
async def excluir_varias_linhas_do_resumo(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_le_algum_resumo)],
) -> dict:
    """M-828 (13/12/2026): exclui as linhas MARCADAS do Resumo (contrato em
    app/services/excluir_varios.py). Só os ids enviados (até 1.000), nunca por filtro, tarefa,
    conta ou "tudo"; cada um conferido de novo: tem de existir e ser de uma área (e equipe) cujo
    Resumo a pessoa lê — a de fora volta recusada ("Esta linha já não está no Resumo.") e não para
    as outras. Só o administrador (M-823; quem não é leva 403 {"code": "admin_only"} e nada sai).
    Apaga só a linha da `pricing_tarefas_resumo` (com o erro e a Melhoria dela) e tira do sino o
    aviso "Escreva a melhoria" da linha; nunca a tarefa, nem nada fora do Resumo. Um commit por
    linha. Se o erro continuar, o gerente aponta de novo na próxima rodada (M-829). O "só conferir"
    não existe aqui (é recusado sem ler nem apagar nada)."""

    async def fazer_um(id_: str) -> None:
        try:
            resumo_id = UUID(str(id_))
        except ValueError as e:
            raise HTTPException(
                404, detail={"code": "resumo_not_found", "mensagem": MOTIVO_RESUMO_SUMIU}
            ) from e
        linha = await _linha_do_resumo(session, user, resumo_id, travar=True)
        await svc.tirar_aviso_da_melhoria(session, linha.id)
        await session.delete(linha)
        await session.flush()

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_do_resumo(session, ids),
    )
    for id_ in r.get("excluidos", []):
        logger.info("precos_resumo_excluido", id=id_, via="excluir_varios", por=str(user.id))
    return r
