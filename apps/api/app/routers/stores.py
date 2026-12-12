from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select, text
from sqlalchemy import delete as sa_delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin, require_permission, user_scope
from app.models import (
    Cadastro,
    CadastroStatus,
    CadastroStore,
    CadastroTipo,
    Company,
    Integration,
    Marketplace,
    Store,
    StoreInfo,
    StoreStatus,
    User,
)
from app.models.plataforma import como_plataforma
from app.schemas.companies import (
    StoreAccountCreate,
    StoreAccountEmail,
    StoreAccountEmailOut,
    StoreCreate,
    StoreOut,
    StorePatch,
)
from app.services.cadastro_availability import (
    available_cadastros,
    chave_conta,
    normalize_cadastro_code,
    ocupacao_global,
    quem_usa,
)
from app.services.plataformas import codigos_das_plataformas, plataformas_do_cadastro

logger = structlog.get_logger()
router = APIRouter(prefix="/api/stores", tags=["stores"])


async def _to_marketplace(session: AsyncSession, v: str) -> Marketplace:
    """O código da plataforma da conta. M-757 (Prévia 144, 12/12/2026): além dos 11 de sempre,
    vale o código de uma plataforma incluída no cadastro Cadastros › Contas › Plataforma (a coluna
    nova da Empresas tem o "+"); ele vem como `CodigoPlataforma` (str com `.value`, como o membro
    do enum). Fora dos dois: 400, como antes."""
    try:
        return Marketplace(v)
    except ValueError:
        pass
    if v and v in codigos_das_plataformas(await plataformas_do_cadastro(session)):
        return como_plataforma(v, Marketplace)
    raise HTTPException(400, detail={"code": "marketplace_invalid", "value": v})


def _to_status(v: str) -> StoreStatus:
    try:
        return StoreStatus(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "status_invalid", "value": v}) from e


@router.get("", response_model=list[StoreOut])
async def list_stores(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("empresa", "view"))],
    company_id: UUID | None = Query(None),
    marketplace: str | None = Query(None),
    status_q: str | None = Query(None, alias="status"),
) -> list[StoreOut]:
    stmt = select(Store)
    if company_id:
        stmt = stmt.where(Store.company_id == company_id)
    if marketplace:
        stmt = stmt.where(Store.marketplace == await _to_marketplace(session, marketplace))
    if status_q:
        stmt = stmt.where(Store.status == _to_status(status_q))
    rows = (await session.execute(stmt)).scalars().all()
    return [StoreOut.model_validate(s) for s in rows]


@router.post("", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
async def create_store(
    body: StoreCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("empresa", "edit"))],
) -> StoreOut:
    company = (
        await session.execute(select(Company).where(Company.id == body.company_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(404, detail={"code": "company_not_found"})
    mk = await _to_marketplace(session, body.marketplace)
    # Gate: the marketplace has to be in `companies.enabled_marketplaces`. The
    # default value seeded by 0033 contains every canonical marketplace, so
    # legacy companies are unaffected; toggling one off makes the "+" cell
    # render as a red X on the frontend and rejects writes here.
    enabled = company.enabled_marketplaces or []
    if mk.value not in enabled:
        raise HTTPException(
            403,
            detail={"code": "marketplace_not_enabled", "marketplace": mk.value},
        )
    s = Store(
        company_id=body.company_id,
        marketplace=mk,
        apelido_override=body.apelido_override,
        status=_to_status(body.status) if body.status else StoreStatus.PENDING,
        notes=body.notes,
        bling_store_id=body.bling_store_id,
    )
    session.add(s)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if "uq_stores_company_id_marketplace" in str(e.orig):
            raise HTTPException(409, detail={"code": "store_already_exists"}) from e
        raise
    await session.refresh(s)
    logger.info("store_created", id=str(s.id), company_id=str(s.company_id), marketplace=s.marketplace.value)
    return StoreOut.model_validate(s)


@router.post("/account", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
async def create_store_account(
    body: StoreAccountCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    user: Annotated[User, Depends(require_permission("empresa", "edit"))],
    _cad: Annotated[User, Depends(require_permission("cadastro", "edit"))],
    _info: Annotated[User, Depends(require_permission("lojas_info", "edit"))],
) -> StoreOut:
    """Cria conta, dados da loja e vínculos em uma única transação."""
    mk = await _to_marketplace(session, body.marketplace)
    company = (await session.execute(
        select(Company).where(Company.id == body.company_id).with_for_update()
    )).scalar_one_or_none()
    if company is None:
        raise HTTPException(404, detail={"code": "company_not_found"})
    if mk.value not in (company.enabled_marketplaces or []):
        raise HTTPException(403, detail={"code": "marketplace_not_enabled"})
    existing = (await session.execute(select(Store.id).where(
        Store.company_id == company.id, Store.marketplace == mk,
    ))).scalar_one_or_none()
    # A matriz também reconhece lojas cadastradas diretamente em StoreInfo.
    platforms = (
        ("ml", "mercadolivre", "mercado livre") if mk == Marketplace.ML else (mk.value,)
    )
    store_names = (await session.execute(select(StoreInfo.account_name).where(
        func.lower(func.trim(StoreInfo.platform)).in_(platforms)
    ))).scalars().all()
    account_key = "".join(company.apelido.split()).lower()
    if existing is not None or any(
        "".join((name or "").split()).lower() == account_key for name in store_names
    ):
        raise HTTPException(409, detail={"code": "store_already_exists"})

    selection = {
        CadastroTipo.FONE: body.phone_id,
        CadastroTipo.EMAIL: body.email_id,
        CadastroTipo.SERVIDOR: body.server_id,
    }
    rows = (await session.execute(
        select(Cadastro).where(Cadastro.id.in_(selection.values()))
        .order_by(Cadastro.id).with_for_update()
    )).scalars().all()
    by_id = {row.id: row for row in rows}
    for tipo, cadastro_id in selection.items():
        row = by_id.get(cadastro_id)
        if row is None or row.tipo != tipo:
            raise HTTPException(
                409, detail={"code": "cadastro_unavailable", "tipo": tipo.value}
            )

    # Serializa o mesmo recurso no marketplace, inclusive códigos duplicados
    # em cadastros diferentes. Telefone e e-mail têm reserva independente em
    # outro marketplace; servidor (perfil do AdsPower) é único em todos eles, e
    # por isso a chave dele ignora o marketplace — senão duas criações
    # simultâneas em plataformas diferentes passariam pelo mesmo servidor.
    lock_keys = sorted(
        "store-account:{}:{}:{}".format(
            "*" if ocupacao_global(tipo) else mk.value,
            tipo.value,
            normalize_cadastro_code(by_id[cid].codigo),
        )
        for tipo, cid in selection.items()
    )
    for key in lock_keys:
        await session.execute(text(
            "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"
        ), {"key": key})
    for tipo, cadastro_id in selection.items():
        available = await available_cadastros(session, tipo, mk)
        if cadastro_id not in {c.id for c in available}:
            raise HTTPException(
                409, detail={"code": "cadastro_unavailable", "tipo": tipo.value}
            )

    store = Store(company_id=company.id, marketplace=mk, status=StoreStatus.ACTIVE)
    session.add(store)
    await session.flush()
    session.add(StoreInfo(
        user_id=user.id, platform=mk.value, account_name=company.apelido,
        phone=by_id[body.phone_id].codigo.strip(),
        email=by_id[body.email_id].codigo.strip(),
        server=by_id[body.server_id].codigo.strip(),
    ))
    for cadastro_id in selection.values():
        session.add(CadastroStore(
            cadastro_id=cadastro_id, store_id=store.id, alias=company.apelido,
        ))
    await session.commit()
    await session.refresh(store)
    logger.info("store_account_created", id=str(store.id), marketplace=mk.value)
    return StoreOut.model_validate(store)


def _plataformas(mk: Marketplace) -> tuple[str, ...]:
    """Como o marketplace aparece em store_info.platform (ML tem apelidos)."""
    return ("ml", "mercadolivre", "mercado livre") if mk == Marketplace.ML else (mk.value,)


@router.put("/account/email", response_model=StoreAccountEmailOut)
async def trocar_email_da_conta(
    body: StoreAccountEmail,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _u: Annotated[User, Depends(require_permission("empresa", "edit"))],
    _cad: Annotated[User, Depends(require_permission("cadastro", "edit"))],
    user: Annotated[User, Depends(require_permission("lojas_info", "edit"))],
) -> StoreAccountEmailOut:
    """Troca o e-mail da conta pelo balão da loja em Empresas.

    O e-mail do balão É o da aba Lojas (store_info.email), então gravar aqui
    já muda lá — e na vw_perfis, que os robôs do AdsPower leem. O vínculo do
    e-mail velho em Cadastros passa para o novo, para a lista de livres soltar
    o velho e não oferecer o novo para outra conta; outros e-mails ligados à
    loja (ex.: de recuperação) ficam como estão. Mesmas permissões da criação
    de conta, porque mexe nas três telas, e o mesmo escopo de equipe da aba
    Lojas (quem não vê a loja lá não troca aqui).
    """
    mk = await _to_marketplace(session, body.marketplace)
    novo = body.email.strip()
    if not novo:
        raise HTTPException(422, detail={"code": "email_vazio"})
    company = (await session.execute(
        select(Company).where(Company.id == body.company_id)
    )).scalar_one_or_none()
    if company is None:
        raise HTTPException(404, detail={"code": "company_not_found"})
    conta = chave_conta(company.apelido)
    infos = [
        info for info in (await session.execute(
            select(StoreInfo).where(
                func.lower(func.trim(StoreInfo.platform)).in_(_plataformas(mk)),
                func.regexp_replace(
                    func.lower(StoreInfo.account_name), r"\s+", "", "g"
                ) == conta,
                StoreInfo.archived_at.is_(None),
                user_scope(StoreInfo, user),
            ).order_by(StoreInfo.created_at, StoreInfo.id).with_for_update()
        )).scalars().all()
        if chave_conta(info.account_name) == conta
    ]
    if not infos:
        raise HTTPException(404, detail={"code": "store_info_not_found"})
    codigo = normalize_cadastro_code(novo)
    anterior = infos[0].email
    velhos = {normalize_cadastro_code(i.email) for i in infos} - {"", codigo}

    # Mesma ordem de travas da criação de conta (linhas de Cadastro primeiro,
    # trava do código depois) — na ordem inversa as duas rotas se esperariam.
    mesmos = (await session.execute(
        select(Cadastro).where(
            Cadastro.tipo == CadastroTipo.EMAIL,
            func.lower(func.trim(Cadastro.codigo)) == codigo,
        ).order_by(Cadastro.id).with_for_update()
    )).scalars().all()
    await session.execute(text(
        "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"
    ), {"key": f"store-account:{mk.value}:{CadastroTipo.EMAIL.value}:{codigo}"})

    novo_cadastro = next((c for c in mesmos if c.status == CadastroStatus.ACTIVE), None)
    if mesmos and novo_cadastro is None:
        raise HTTPException(409, detail={"code": "email_desativado", "codigo": mesmos[0].codigo})
    store = (await session.execute(select(Store).where(
        Store.company_id == company.id, Store.marketplace == mk,
    ))).scalar_one_or_none()
    outra = await quem_usa(
        session, CadastroTipo.EMAIL, mk, novo,
        conta=company.apelido, store_id=store.id if store else None,
    )
    if outra:
        raise HTTPException(409, detail={"code": "email_em_uso", "conta": outra})

    for info in infos:
        info.email = novo

    cadastros_velhos = [
        c for c in (await session.execute(
            select(Cadastro).where(Cadastro.tipo == CadastroTipo.EMAIL)
        )).scalars().all()
        if normalize_cadastro_code(c.codigo) in velhos
    ]
    if store is not None:
        if cadastros_velhos:
            await session.execute(sa_delete(CadastroStore).where(
                CadastroStore.store_id == store.id,
                CadastroStore.cadastro_id.in_([c.id for c in cadastros_velhos]),
            ))
        if novo_cadastro is not None and (await session.execute(
            select(CadastroStore.cadastro_id).where(
                CadastroStore.store_id == store.id,
                CadastroStore.cadastro_id == novo_cadastro.id,
            )
        )).first() is None:
            session.add(CadastroStore(
                cadastro_id=novo_cadastro.id, store_id=store.id, alias=company.apelido,
            ))
    # Vínculo importado (planilha antiga) de e-mail velho apontando para esta
    # conta neste marketplace também prenderia o velho: solta.
    for cad in cadastros_velhos:
        links = dict(cad.raw_links or {})
        soltar = [
            plat for plat, valor in links.items()
            if isinstance(valor, str) and chave_conta(valor) == conta
            and (plat or "").strip().lower() in _plataformas(mk)
        ]
        if soltar:
            for plat in soltar:
                links.pop(plat)
            cad.raw_links = links
    await session.commit()
    logger.info(
        "store_account_email_trocado", company_id=str(company.id),
        marketplace=mk.value, lojas=len(infos), em_cadastros=novo_cadastro is not None,
    )
    return StoreAccountEmailOut(
        email=novo, anterior=anterior,
        em_cadastros=novo_cadastro is not None, lojas_atualizadas=len(infos),
    )


@router.patch("/{store_id}", response_model=StoreOut)
async def patch_store(
    store_id: UUID,
    body: StorePatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("empresa", "edit"))],
) -> StoreOut:
    s = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail={"code": "store_not_found"})
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] is not None:
        data["status"] = _to_status(data["status"])
    prev_integration_id = s.integration_id
    for k, v in data.items():
        setattr(s, k, v)
    # Mirror the link on the integration side so projections that read
    # integrations.store_id (and any reverse joins) stay in sync.
    if "integration_id" in data and data["integration_id"] != prev_integration_id:
        if prev_integration_id is not None:
            old = (
                await session.execute(select(Integration).where(Integration.id == prev_integration_id))
            ).scalar_one_or_none()
            if old is not None and old.store_id == s.id:
                old.store_id = None
        if data["integration_id"] is not None:
            new = (
                await session.execute(select(Integration).where(Integration.id == data["integration_id"]))
            ).scalar_one_or_none()
            if new is None:
                raise HTTPException(404, detail={"code": "integration_not_found"})
            new.store_id = s.id
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if "uq_stores_integration_id" in str(e.orig):
            raise HTTPException(409, detail={"code": "integration_already_linked"}) from e
        if "uq_integrations_store_id" in str(e.orig):
            raise HTTPException(409, detail={"code": "store_already_linked"}) from e
        raise
    await session.refresh(s)
    return StoreOut.model_validate(s)


@router.delete("/{store_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_store(
    store_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _u: Annotated[User, Depends(require_permission("empresa", "delete"))],
) -> None:
    """Removes the Store + every shadow record tied to it.

    - `cadastros_stores` rows are dropped automatically by the FK cascade.
    - `store_info` is loosely coupled (matched by `(platform, account_name)`,
      not an FK) so we delete by hand: every store_info row whose platform
      matches the Store's marketplace and whose `account_name` (lowered)
      equals the company's apelido (lowered) is removed.
    """
    s = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail={"code": "store_not_found"})
    company = (
        await session.execute(select(Company).where(Company.id == s.company_id))
    ).scalar_one_or_none()
    if company is not None and company.apelido:
        await session.execute(
            sa_delete(StoreInfo).where(
                and_(
                    StoreInfo.platform == s.marketplace.value,
                    func.lower(StoreInfo.account_name) == company.apelido.strip().lower(),
                )
            )
        )
    await session.delete(s)
    await session.commit()
    return None


@router.post("/{store_id}/unlink-integration", response_model=StoreOut)
async def unlink_integration(
    store_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("empresa", "edit"))],
) -> StoreOut:
    s = (await session.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail={"code": "store_not_found"})
    if s.integration_id is not None:
        old = (
            await session.execute(select(Integration).where(Integration.id == s.integration_id))
        ).scalar_one_or_none()
        if old is not None and old.store_id == s.id:
            old.store_id = None
    s.integration_id = None
    await session.commit()
    await session.refresh(s)
    return StoreOut.model_validate(s)
