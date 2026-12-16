"""Escopo por equipe de vendas (Fase 2).

Usuário não-admin COM equipe(s) só enxerga os dados das lojas da sua equipe;
admin e usuário SEM equipe permanecem irrestritos (veem tudo). Cobre o
resolver central (`resolve_team_scope`) e a aplicação em Integrações, Anúncios,
Reembolso e Logística.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.team_scope import resolve_team_scope
from app.models import (
    BlingOrder,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    Logistica,
    Refund,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)

PERM = {
    "integracoes": {"view": True, "edit": True},
    "anuncios": {"view": True, "edit": True},
    "reembolso": {"view": True, "edit": True},
    "logistica": {"view": True, "edit": True},
}


def _mk_user(role: UserRole, teams: list[int] | None) -> User:
    email = f"team-{uuid.uuid4().hex[:6]}@davinci-test.com"
    return User(
        open_id=f"email:{email}",
        email=email,
        role=role,
        status=UserStatus.ACTIVE,
        permissions=PERM,
        sales_teams=teams,
    )


@pytest_asyncio.fixture
async def scope_setup(db: AsyncSession) -> dict:
    """Duas lojas: uma da equipe 101, outra da 102. Cada uma com integração,
    anúncio, reembolso e logística próprios."""
    owner = _mk_user(UserRole.ADMIN, None)
    db.add(owner)
    await db.flush()

    def _seed(team: int, tag: str) -> dict:
        integ = Integration(
            user_id=owner.id,
            platform=IntegrationPlatform.SHOPEE,
            name=f"conta-{tag}",
            credentials=b"x",
        )
        db.add(integ)
        return {"integ": integ, "team": team, "tag": tag}

    a = _seed(101, "alpha")
    b = _seed(102, "beta")
    await db.flush()

    for s in (a, b):
        info = StoreInfo(
            user_id=owner.id,
            platform="shopee",
            account_name=f"conta-{s['tag']}",
            integration_id=s["integ"].id,
            bling_store_id=f"loja{s['team']}",
            sales_team=s["team"],
        )
        db.add(info)
        db.add(
            Listing(
                user_id=owner.id,
                integration_id=s["integ"].id,
                platform=IntegrationPlatform.SHOPEE,
                external_id=f"ext-{s['tag']}",
                title=f"anuncio {s['tag']}",
                status=ListingStatus.ACTIVE,
            )
        )
        db.add(BlingOrder(numero=f"ped{s['team']}", loja=f"loja{s['team']}"))
        db.add(
            Refund(
                pedido_bling=f"ped{s['team']}",
                conta=f"conta-{s['tag']}",
                plataforma="shopee",
            )
        )
        db.add(
            Logistica(
                pedido_bling=f"ped{s['team']}",
                conta=f"conta-{s['tag']}",
                plataforma="Shopee",
            )
        )
    await db.commit()
    return {
        "integ_alpha": a["integ"].id,
        "integ_beta": b["integ"].id,
    }


@pytest.mark.asyncio
async def test_resolver_admin_and_no_team_unrestricted(
    db: AsyncSession, scope_setup: dict
):
    admin = _mk_user(UserRole.ADMIN, [101])
    no_team = _mk_user(UserRole.USER, None)
    for u in (admin, no_team):
        scope = await resolve_team_scope(db, u)
        assert scope.unrestricted is True


@pytest.mark.asyncio
async def test_resolver_team_user_restricted(db: AsyncSession, scope_setup: dict):
    u = _mk_user(UserRole.USER, [101])
    scope = await resolve_team_scope(db, u)
    assert scope.unrestricted is False
    assert scope_setup["integ_alpha"] in scope.integration_ids
    assert scope_setup["integ_beta"] not in scope.integration_ids
    assert scope.bling_store_ids == {"loja101"}
    assert scope.account_names == {"conta-alpha"}


@pytest.mark.asyncio
async def test_resolver_resolve_integracao_sem_fk_por_nome_plataforma(
    db: AsyncSession, scope_setup: dict
):
    """Loja da equipe SEM `integration_id` preenchido ainda deve trazer a
    integração pro escopo, casando por (nome, plataforma) — senão as contas do
    membro somem do Sync de estoque / Integrações."""
    owner = _mk_user(UserRole.ADMIN, None)
    db.add(owner)
    await db.flush()
    integ = Integration(
        user_id=owner.id,
        platform=IntegrationPlatform.ML,
        name="marquezini",
        credentials=b"x",
    )
    db.add(integ)
    await db.flush()
    # loja da equipe 103 SEM o FK (integration_id=None), mas com nome+plataforma
    # que casam a integração acima
    db.add(
        StoreInfo(
            user_id=owner.id,
            platform="ml",
            account_name="marquezini",
            integration_id=None,
            bling_store_id="loja3",
            sales_team=103,
        )
    )
    await db.commit()

    u = _mk_user(UserRole.USER, [103])
    scope = await resolve_team_scope(db, u)
    assert scope.unrestricted is False
    assert integ.id in scope.integration_ids


@pytest.mark.asyncio
async def test_integrations_and_listings_scoped(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    u = _mk_user(UserRole.USER, [101])
    db.add(u)
    await db.commit()
    auth_as(u)

    r = await client.get("/api/integrations")
    ids = {i["id"] for i in r.json()}
    assert str(scope_setup["integ_alpha"]) in ids
    assert str(scope_setup["integ_beta"]) not in ids

    r = await client.get("/api/listings")
    titles = {i["title"] for i in r.json()["items"]}
    assert "anuncio alpha" in titles
    assert "anuncio beta" not in titles


@pytest.mark.asyncio
async def test_refunds_and_logistica_scoped(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    u = _mk_user(UserRole.USER, [101])
    db.add(u)
    await db.commit()
    auth_as(u)

    r = await client.get("/api/refunds")
    contas = {i["conta"] for i in r.json()["items"]}
    assert "conta-alpha" in contas
    assert "conta-beta" not in contas

    r = await client.get("/api/logistica")
    pedidos = {i["pedido_bling"] for i in r.json()}
    assert "ped101" in pedidos
    assert "ped102" not in pedidos


@pytest.mark.asyncio
async def test_refund_que_o_proprio_usuario_lancou_nao_some_da_lista(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    """Quem lança um reembolso SEMPRE o enxerga, mesmo fora da sua equipe.

    O POST não valida escopo: dava pra gravar um reembolso de conta de outra
    equipe e a linha sumia da lista de quem acabou de criá-la. A pessoa achava
    que não tinha salvado e relançava o mesmo pedido — foi o que aconteceu no
    pedido 289662 em 20-21/08/2026, pego depois na conferência.
    """
    u = _mk_user(UserRole.USER, [101])
    db.add(u)
    await db.commit()
    auth_as(u)

    # conta-beta é da equipe 102; o pedido também não é de loja da 101.
    created = await client.post(
        "/api/refunds",
        json={"pedido_bling": "ped-fora", "conta": "conta-beta", "plataforma": "shopee"},
    )
    assert created.status_code == 201

    r = await client.get("/api/refunds")
    assert r.status_code == 200
    body = r.json()
    pedidos = {i["pedido_bling"] for i in body["items"]}
    assert "ped-fora" in pedidos, "o autor tem que ver o que ele mesmo lançou"
    # E continua sem enxergar o que é da outra equipe e não foi ele que criou.
    assert "ped102" not in pedidos
    # O rodapé conta o mesmo conjunto da lista.
    assert body["total"] == len(body["items"])


@pytest.mark.asyncio
async def test_nao_ve_o_que_outra_pessoa_lancou_em_outra_equipe(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    """Regressão de segurança do ramo `created_by`.

    O teste vizinho só prova que o autor enxerga o que é dele. Aqui a linha de
    outra equipe tem um autor IDENTIFICADO e diferente — se o ramo novo casasse
    errado (por exemplo comparando com NULL ou ignorando o id), o reembolso da
    outra equipe apareceria.
    """
    outro = _mk_user(UserRole.USER, [102])
    eu = _mk_user(UserRole.USER, [101])
    db.add_all([outro, eu])
    await db.flush()
    db.add(
        Refund(
            pedido_bling="ped-do-outro",
            conta="conta-beta",
            plataforma="shopee",
            created_by=outro.id,
        )
    )
    await db.commit()
    auth_as(eu)

    r = await client.get("/api/refunds")
    assert r.status_code == 200
    pedidos = {i["pedido_bling"] for i in r.json()["items"]}
    assert "ped-do-outro" not in pedidos
    assert "ped102" not in pedidos


@pytest.mark.asyncio
async def test_seletor_de_plataforma_nao_encolhe_com_o_filtro_escolhido(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    """O seletor lista as plataformas da equipe, não a que já está filtrada.

    Aplicar o `where` inteiro nessa consulta deixava só a plataforma
    selecionada na lista, e a pessoa ficava presa nela sem como voltar.
    """
    u = _mk_user(UserRole.USER, [101])
    db.add(u)
    await db.flush()
    db.add_all(
        [
            Refund(pedido_bling="ped101", conta="conta-alpha", plataforma="ml", created_by=u.id),
            Refund(pedido_bling="ped101", conta="conta-alpha", plataforma="amazon", created_by=u.id),
        ]
    )
    await db.commit()
    auth_as(u)

    r = await client.get("/api/refunds?platform=ml")
    assert r.status_code == 200
    corpo = r.json()
    assert {i["plataforma"] for i in corpo["items"]} == {"ml"}, "a lista respeita o filtro"
    # ...mas o seletor continua oferecendo as outras, senão não dá pra trocar.
    assert "amazon" in corpo["platforms"]
    assert "shopee" in corpo["platforms"]


@pytest.mark.asyncio
async def test_equipe_sem_loja_cadastrada_ainda_ve_o_que_lancou(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    """Equipe que não existe em store_info zerava a lista inteira (`1=0`).

    Caso real: um usuário com as equipes 201 e 10001, que não têm nenhuma loja,
    via a tela de Reembolso sempre vazia — inclusive o que ele mesmo lançava.
    """
    u = _mk_user(UserRole.USER, [9999])
    db.add(u)
    await db.commit()
    auth_as(u)

    created = await client.post(
        "/api/refunds",
        json={"pedido_bling": "ped-sem-equipe", "conta": "qualquer", "plataforma": "shopee"},
    )
    assert created.status_code == 201

    r = await client.get("/api/refunds")
    pedidos = {i["pedido_bling"] for i in r.json()["items"]}
    assert pedidos == {"ped-sem-equipe"}


@pytest.mark.asyncio
async def test_admin_sees_both(
    db: AsyncSession,
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    scope_setup: dict,
):
    admin = _mk_user(UserRole.ADMIN, None)
    db.add(admin)
    await db.commit()
    auth_as(admin)

    r = await client.get("/api/integrations")
    ids = {i["id"] for i in r.json()}
    assert str(scope_setup["integ_alpha"]) in ids
    assert str(scope_setup["integ_beta"]) in ids
