from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import (
    Cadastro,
    CadastroStatus,
    CadastroStore,
    CadastroTipo,
    Company,
    Marketplace,
    Store,
    StoreInfo,
    User,
)
from app.models.plataforma import como_plataforma
from app.schemas.companies import (
    CadastroCreate,
    CadastroDetailOut,
    CadastroGridOut,
    CadastroGridRow,
    CadastroGridStoreCell,
    CadastroOut,
    CadastroPatch,
    CadastroRawLinkResolve,
    CadastroStoreLink,
    CadastroStoresPut,
)
from app.services.cadastro_availability import available_cadastros
from app.services.excluir_varios import LoteIn, responder_lote
from app.services.plataformas import (
    codigos_das_plataformas,
    nome_da_plataforma,
    ordem_da_plataforma,
    plataformas_do_cadastro,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/api/cadastros", tags=["cadastros"])


def _norm_conta(s: str | None) -> str:
    """Nome de conta comparável: minúsculas e SEM espaços ("dream 2" == "dream2")."""
    return "".join((s or "").split()).lower()


def _to_tipo(v: str) -> CadastroTipo:
    try:
        return CadastroTipo(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "tipo_invalid", "value": v}) from e


def _to_status(v: str) -> CadastroStatus:
    try:
        return CadastroStatus(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "status_invalid", "value": v}) from e


async def _celulas(
    session: AsyncSession,
    cadastros: list[Cadastro],
    *,
    so_estes: bool = False,
    plataformas: list[dict] | None = None,
) -> dict[UUID, dict[str, list[CadastroGridStoreCell]]]:
    """As células de plataforma de cada cadastro (o que a grade mostra nas colunas das
    plataformas): os vínculos de `cadastros_stores` e, depois, as contas de `store_info` com o
    código no phone/email/server da mesma plataforma. M-555 (06/12/2026): saiu de dentro da grade
    para a janela do excluir vários mostrar os MESMOS vínculos de cada conta (`so_estes`: só lê os
    vínculos dos cadastros pedidos; a grade lê todos, como antes). M-757 (12/12/2026): uma coluna
    por plataforma do cadastro Cadastros › Contas › Plataforma (`plataformas`, a lista de
    services/plataformas; sem ela, lida aqui); conta de um código fora do cadastro ganha a coluna
    dela no fim (nada some)."""
    if plataformas is None:
        plataformas = await plataformas_do_cadastro(session)
    codigos = codigos_das_plataformas(plataformas)
    links_q = select(CadastroStore)
    stores_q = select(Store)
    companies_q = select(Company)
    if so_estes:
        links_q = links_q.where(CadastroStore.cadastro_id.in_([c.id for c in cadastros]))
    links = (await session.execute(links_q)).scalars().all()
    if so_estes:
        stores_q = stores_q.where(Store.id.in_([link.store_id for link in links]))
    stores = {s.id: s for s in (await session.execute(stores_q)).scalars().all()}
    if so_estes:
        companies_q = companies_q.where(Company.id.in_([s.company_id for s in stores.values()]))
    companies = {c.id: c for c in (await session.execute(companies_q)).scalars().all()}

    by_cad: dict[UUID, list[CadastroStore]] = {}
    for link in links:
        by_cad.setdefault(link.cadastro_id, []).append(link)

    # Index store_info by tipo so we can also mark a cadastro as "in use" when
    # its codigo appears in `store_info.phone`/`email`/`server` of any loja —
    # even when no explicit cadastros_stores link exists. Keys are
    # (platform_lower, codigo_lower); values are the account_name to show.
    si_rows = (
        await session.execute(
            select(StoreInfo.platform, StoreInfo.account_name, StoreInfo.phone, StoreInfo.email, StoreInfo.server)
        )
    ).all()
    si_index: dict[CadastroTipo, dict[tuple[str, str], str]] = {
        CadastroTipo.FONE: {},
        CadastroTipo.EMAIL: {},
        CadastroTipo.SERVIDOR: {},
    }
    for plat, name, phone, email, server in si_rows:
        plat_l = (plat or "").strip().lower()
        nm = (name or "").strip()
        for tipo, val in (
            (CadastroTipo.FONE, phone),
            (CadastroTipo.EMAIL, email),
            (CadastroTipo.SERVIDOR, server),
        ):
            if val and plat_l:
                si_index[tipo].setdefault((plat_l, val.strip().lower()), nm or "")

    out: dict[UUID, dict[str, list[CadastroGridStoreCell]]] = {}
    for cad in cadastros:
        cells: dict[str, list[CadastroGridStoreCell]] = {mk: [] for mk in codigos}
        # Marks marketplaces already accounted for by FK link, keyed by alias
        # (lower) so we can avoid duplicating a row from store_info when the
        # same name was already linked through cadastros_stores.
        covered: dict[str, set[str]] = {mk: set() for mk in codigos}
        for link in by_cad.get(cad.id, []):
            s = stores.get(link.store_id)
            if not s:
                continue
            company = companies.get(s.company_id)
            # Dedup key uses company.apelido (canonical) so an FK cell with
            # apelido_override "Shopee Poofy" + store_info entry "poofy" are
            # recognized as the same loja and don't render twice. Sem espaços,
            # como no grid de companies ("dream 2" == "dream2").
            canonical = _norm_conta(company.apelido if company else "")
            display = (company.apelido if company else "") or s.apelido_override or ""
            cells.setdefault(s.marketplace.value, []).append(
                CadastroGridStoreCell(
                    store_id=s.id,
                    alias=link.alias,
                    company_apelido=display,
                    store_status=s.status.value,
                )
            )
            if canonical:
                covered.setdefault(s.marketplace.value, set()).add(canonical)
        # Fold in store_info-only matches for this cadastro's tipo.
        idx = si_index.get(cad.tipo, {})
        if idx:
            cod = (cad.codigo or "").strip().lower()
            for mk in codigos:
                apelido = idx.get((mk, cod))
                if apelido is None:
                    continue
                if _norm_conta(apelido) in covered[mk]:
                    continue  # already represented by an FK link
                cells[mk].append(
                    CadastroGridStoreCell(
                        store_id=None,
                        alias=None,
                        company_apelido=apelido,
                        store_status="active",
                        from_store_info=True,
                    )
                )
        out[cad.id] = cells
    return out


@router.get("/grid", response_model=CadastroGridOut)
async def cadastros_grid(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "view"))],
) -> CadastroGridOut:
    cadastros = (await session.execute(select(Cadastro).order_by(Cadastro.tipo, Cadastro.codigo))).scalars().all()
    # M-757: as colunas são as plataformas do cadastro, na ordem dele.
    plataformas = await plataformas_do_cadastro(session)
    celulas = await _celulas(session, list(cadastros), plataformas=plataformas)
    rows = [
        CadastroGridRow(cadastro=CadastroOut.model_validate(cad), cells=celulas[cad.id])
        for cad in cadastros
    ]
    return CadastroGridOut(marketplaces=_colunas(plataformas, celulas.values()), rows=rows)


def _colunas(plataformas: list[dict], celulas) -> list[str]:
    """Os códigos das colunas: os do cadastro, na ordem dele, e no fim os que só aparecem nas
    células (conta de um código fora do cadastro: nada some)."""
    codigos = codigos_das_plataformas(plataformas)
    for cells in celulas:
        for mk in cells:
            if mk not in codigos:
                codigos.append(mk)
    return codigos


async def _marketplace_da_grade(session: AsyncSession, marketplace: str) -> Marketplace:
    """O código da coluna (minúsculo, sem espaço nas pontas). M-757: além dos 11 de sempre, o de uma
    plataforma incluída no cadastro (a coluna nova); fora dos dois, 400 como antes."""
    valor = (marketplace or "").strip().lower()
    try:
        return Marketplace(valor)
    except ValueError:
        pass
    if valor and valor in codigos_das_plataformas(await plataformas_do_cadastro(session)):
        return como_plataforma(valor, Marketplace)
    raise HTTPException(400, detail={"code": "marketplace_invalid", "value": marketplace})


@router.get("/available", response_model=list[CadastroOut])
async def list_available_cadastros(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "view"))],
    tipo: str,
    marketplace: str,
) -> list[CadastroOut]:
    """Recursos ativos sem vínculo explícito, em Lojas ou importado nesta plataforma."""
    cad_tipo = _to_tipo(tipo)
    mk = await _marketplace_da_grade(session, marketplace)
    rows = await available_cadastros(session, cad_tipo, mk)
    return [CadastroOut.model_validate(c) for c in rows]


@router.get("", response_model=list[CadastroOut])
async def list_cadastros(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "view"))],
    tipo: str | None = Query(None),
    store_id: UUID | None = Query(None),
    search: str | None = Query(None),
) -> list[CadastroOut]:
    stmt = select(Cadastro)
    if tipo:
        stmt = stmt.where(Cadastro.tipo == _to_tipo(tipo))
    if search:
        like = f"%{search.lower()}%"
        stmt = stmt.where(or_(Cadastro.codigo.ilike(like), Cadastro.label.ilike(like)))
    if store_id:
        stmt = stmt.join(CadastroStore, CadastroStore.cadastro_id == Cadastro.id).where(
            CadastroStore.store_id == store_id
        )
    rows = (await session.execute(stmt.order_by(Cadastro.tipo, Cadastro.codigo))).scalars().all()
    return [CadastroOut.model_validate(c) for c in rows]


@router.get("/{cadastro_id}", response_model=CadastroDetailOut)
async def get_cadastro(
    cadastro_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "view"))],
) -> CadastroDetailOut:
    c = (await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})
    links = (
        await session.execute(select(CadastroStore).where(CadastroStore.cadastro_id == c.id))
    ).scalars().all()
    out = CadastroDetailOut.model_validate(c)
    out.stores = [CadastroStoreLink(store_id=link.store_id, alias=link.alias) for link in links]
    return out


@router.post("", response_model=CadastroOut, status_code=status.HTTP_201_CREATED)
async def create_cadastro(
    body: CadastroCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "edit"))],
) -> CadastroOut:
    cad = Cadastro(
        tipo=_to_tipo(body.tipo),
        provedor=body.provedor,
        responsavel_id=body.responsavel_id,
        codigo=body.codigo,
        label=body.label,
        status=_to_status(body.status) if body.status else CadastroStatus.ACTIVE,
        obs=body.obs,
    )
    session.add(cad)
    await session.flush()
    if body.store_ids:
        for sid in body.store_ids:
            session.add(CadastroStore(cadastro_id=cad.id, store_id=sid))
    await session.commit()
    await session.refresh(cad)
    return CadastroOut.model_validate(cad)


@router.patch("/{cadastro_id}", response_model=CadastroOut)
async def patch_cadastro(
    cadastro_id: UUID,
    body: CadastroPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "edit"))],
) -> CadastroOut:
    c = (await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})
    data = body.model_dump(exclude_unset=True)
    if "tipo" in data and data["tipo"] is not None:
        data["tipo"] = _to_tipo(data["tipo"])
    if "status" in data and data["status"] is not None:
        data["status"] = _to_status(data["status"])
    for k, v in data.items():
        setattr(c, k, v)
    await session.commit()
    await session.refresh(c)
    return CadastroOut.model_validate(c)


async def _apagar(session: AsyncSession, c: Cadastro) -> None:
    """A exclusão de UM cadastro (o DELETE de hoje e cada conta do excluir vários): apaga a linha;
    os vínculos com as plataformas (`cadastros_stores`) saem junto pelo FK em cascata. O Histórico
    registra pelo gatilho do banco (o cadastro e cada vínculo), como sempre."""
    await session.delete(c)
    await session.flush()


@router.delete("/{cadastro_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cadastro(
    cadastro_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "delete"))],
) -> None:
    c = (await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})
    await _apagar(session, c)
    await session.commit()
    return None


# ---------------------------------------------------------------- excluir vários (M-555)
# Cadastros › Contas e-mail / celular / servidor (Harry 06/12/2026, pedido do dono; regra 18, a
# peça comum da M-550 — services/excluir_varios.py): POST /api/cadastros/excluir-varios, uma rota
# para as três sub-abas (`tipo`: email, fone ou servidor). Em CADA id, a mesma permissão do DELETE
# de hoje (`cadastro` › excluir) e, nesta ordem: a conta existe; é do tipo pedido (a de outra
# sub-aba volta recusada e fica); a janela mostrou os vínculos dela e eles não mudaram (a mesma
# confirmação de hoje, "esta ação é irreversível", agora com os vínculos de cada conta); então a
# exclusão de hoje (`_apagar`: desfaz os vínculos com as plataformas). Não é tudo ou nada: cada
# conta sai inteira ou não sai, e as recusadas voltam com o motivo. Com `so_conferir`, só lê e
# devolve os vínculos de cada conta (o que a grade mostra nas colunas das plataformas, ex. "ML
# jlas2"; "sem vínculo"). O DELETE de um por vez continua.

# As sub-abas (Contas e-mail / celular / servidor) e o nome de cada tipo nas frases.
_TIPOS_DO_LOTE = (CadastroTipo.EMAIL, CadastroTipo.FONE, CadastroTipo.SERVIDOR)
_ROTULO_TIPO = {
    CadastroTipo.EMAIL: "e-mail",
    CadastroTipo.FONE: "celular",
    CadastroTipo.SERVIDOR: "servidor",
    CadastroTipo.DOMINIO: "domínio",
}
SEM_VINCULO = "sem vínculo"
MSG_CONTA_SUMIU = "Conta não encontrada (pode já ter sido excluída)."
MSG_SEM_JANELA = "Confira os vínculos na janela antes de excluir."
MSG_VINCULOS_MUDARAM = "Os vínculos mudaram depois que a janela abriu. Abra de novo para conferir."


class ExcluirContasIn(LoteIn):
    """O corpo do excluir vários: o da peça (ids, confirmados, vistos, so_conferir) e o tipo da
    sub-aba de onde a pessoa marcou."""

    tipo: str = ""


def _tipo_do_lote(v: str) -> CadastroTipo:
    try:
        tipo = CadastroTipo((v or "").strip().lower())
    except ValueError:
        tipo = None
    if tipo not in _TIPOS_DO_LOTE:
        raise HTTPException(
            400,
            detail={
                "code": "tipo_invalid",
                "mensagem": "Escolha Contas e-mail, celular ou servidor.",
            },
        )
    return tipo


def msg_tipo_errado(atual: CadastroTipo, pedido: CadastroTipo) -> str:
    return f"É conta de {_ROTULO_TIPO.get(atual, atual.value)}, não de {_ROTULO_TIPO[pedido]}."


async def _conta_do_tipo(session: AsyncSession, id_: str, tipo: CadastroTipo) -> Cadastro:
    """A conta do id, se existe e é do tipo pedido; senão, a recusa (404 / 409)."""
    sumiu = {"code": "cadastro_not_found", "mensagem": MSG_CONTA_SUMIU}
    try:
        uid = UUID(str(id_))
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(404, detail=sumiu) from e
    c = (await session.execute(select(Cadastro).where(Cadastro.id == uid))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail=sumiu)
    if c.tipo != tipo:
        raise HTTPException(
            409,
            detail={
                "code": "tipo_errado",
                "tipo": c.tipo.value,
                "mensagem": msg_tipo_errado(c.tipo, tipo),
            },
        )
    return c


def texto_vinculos(
    cells: dict[str, list[CadastroGridStoreCell]], plataformas: list[dict] | None = None
) -> str:
    """Os vínculos de uma conta, como a grade mostra: "ML jlas2, Shopee kia" (na ordem das
    colunas; na mesma coluna, em ordem alfabética, para a janela e o Excluir lerem o mesmo texto);
    nenhum: "sem vínculo". M-780 (12/12/2026): o nome é o Nome do cadastro de Plataforma
    ("AliExpress jlas2", "TikTok x"), na ordem do cadastro (`plataformas`; sem ela, a última lida
    neste processo); código fora do cadastro vai no fim, com o código, como hoje."""
    ordem = sorted(cells, key=lambda mk: (ordem_da_plataforma(mk, plataformas), mk))
    partes = [
        f"{nome_da_plataforma(mk, plataformas)} {nome}".strip()
        for mk in ordem
        for nome in sorted(
            (cell.company_apelido or cell.alias or "" for cell in cells.get(mk, [])),
            key=str.lower,
        )
    ]
    return ", ".join(partes) if partes else SEM_VINCULO


async def _vinculos(session: AsyncSession, c: Cadastro) -> str:
    plataformas = await plataformas_do_cadastro(session)
    celulas = await _celulas(session, [c], so_estes=True, plataformas=plataformas)
    return texto_vinculos(celulas[c.id], plataformas)


async def _nomes_contas(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O Código de cada id (para a recusa que a tela não listou)."""
    uids: dict[UUID, str] = {}
    for id_ in ids:
        try:
            uids[UUID(id_)] = id_
        except ValueError:
            continue
    if not uids:
        return {}
    q = select(Cadastro.id, Cadastro.codigo).where(Cadastro.id.in_(list(uids)))
    rows = (await session.execute(q)).all()
    return {uids[i]: cod for i, cod in rows}


@router.post("/excluir-varios")
async def excluir_varios_cadastros(
    body: ExcluirContasIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "delete"))],
) -> dict:
    """Excluir as contas marcadas numa sub-aba (até 1.000), cada uma pela exclusão de hoje; com
    `so_conferir`, só os vínculos de cada uma para a janela (nada sai)."""
    tipo = _tipo_do_lote(body.tipo)

    async def conferir_um(id_: str) -> str:
        return await _vinculos(session, await _conta_do_tipo(session, id_, tipo))

    async def fazer_um(id_: str) -> None:
        c = await _conta_do_tipo(session, id_, tipo)
        # A confirmação de hoje ("esta ação é irreversível") só vale para a conta cuja janela
        # mostrou os vínculos — e os MESMOS de agora.
        if not body.confirmado(id_):
            raise HTTPException(
                409, detail={"code": "sem_confirmacao", "mensagem": MSG_SEM_JANELA}
            )
        if not body.confirmado(id_, detalhe=await _vinculos(session, c)):
            raise HTTPException(
                409, detail={"code": "vinculos_mudaram", "mensagem": MSG_VINCULOS_MUDARAM}
            )
        await _apagar(session, c)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_contas(session, ids),
    )


@router.post("/{cadastro_id}/stores", status_code=status.HTTP_204_NO_CONTENT)
async def add_cadastro_store_link(
    cadastro_id: UUID,
    body: CadastroStoreLink,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "edit"))],
) -> None:
    """Adds a single (cadastro, store) link without clobbering existing ones —
    used by the Empresas "Nova conta" flow to mark fone/email codes as
    in-use the moment a new Store is created."""
    cad = (
        await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))
    ).scalar_one_or_none()
    if cad is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})
    s = (await session.execute(select(Store).where(Store.id == body.store_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail={"code": "store_not_found"})
    existing = (
        await session.execute(
            select(CadastroStore).where(
                CadastroStore.cadastro_id == cadastro_id,
                CadastroStore.store_id == body.store_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(CadastroStore(
            cadastro_id=cadastro_id, store_id=body.store_id, alias=body.alias,
        ))
    else:
        existing.alias = body.alias
    await session.commit()


@router.put("/{cadastro_id}/stores", response_model=CadastroDetailOut)
async def put_cadastro_stores(
    cadastro_id: UUID,
    body: CadastroStoresPut,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "edit"))],
) -> CadastroDetailOut:
    c = (await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})

    desired = {link.store_id: link.alias for link in body.links}
    if desired:
        existing_stores = (
            await session.execute(select(Store.id).where(Store.id.in_(desired.keys())))
        ).scalars().all()
        if len(existing_stores) != len(desired):
            raise HTTPException(400, detail={"code": "store_not_found"})

    await session.execute(delete(CadastroStore).where(CadastroStore.cadastro_id == c.id))
    for sid, alias in desired.items():
        session.add(CadastroStore(cadastro_id=c.id, store_id=sid, alias=alias))
    await session.commit()

    out = CadastroDetailOut.model_validate(c)
    out.stores = [CadastroStoreLink(store_id=sid, alias=a) for sid, a in desired.items()]
    return out


@router.post("/{cadastro_id}/raw-links/{marketplace}/resolve", response_model=CadastroOut)
async def resolve_raw_link(
    cadastro_id: UUID,
    marketplace: str,
    body: CadastroRawLinkResolve,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("cadastro", "edit"))],
) -> CadastroOut:
    c = (await session.execute(select(Cadastro).where(Cadastro.id == cadastro_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "cadastro_not_found"})

    store = (
        await session.execute(select(Store).where(Store.id == body.store_id))
    ).scalar_one_or_none()
    if store is None:
        raise HTTPException(400, detail={"code": "store_not_found"})
    if store.marketplace.value != marketplace:
        raise HTTPException(
            400,
            detail={"code": "marketplace_mismatch", "expected": marketplace, "got": store.marketplace.value},
        )

    existing_link = (
        await session.execute(
            select(CadastroStore).where(
                CadastroStore.cadastro_id == c.id,
                CadastroStore.store_id == body.store_id,
            )
        )
    ).scalar_one_or_none()
    if existing_link is None:
        session.add(CadastroStore(cadastro_id=c.id, store_id=body.store_id, alias=body.alias))
    else:
        existing_link.alias = body.alias

    new_raw = dict(c.raw_links or {})
    new_raw.pop(marketplace, None)
    c.raw_links = new_raw

    await session.commit()
    await session.refresh(c)
    return CadastroOut.model_validate(c)
