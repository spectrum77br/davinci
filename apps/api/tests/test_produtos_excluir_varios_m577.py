"""M-577 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Operação › Produtos, excluir
os marcados. POST /api/products/bulk-delete no contrato da peça (services/excluir_varios.py).

Cada marcado passa pela MESMA exclusão de um produto do DELETE de hoje (`_excluir_um_produto`):
- a mesma permissão (produtos › excluir): quem não tem é recusado inteiro (403), nada sai — também
  no "só conferir"; quem tem, mesmo sem ser administrador, exclui;
- apaga o produto e os vínculos dele com os anúncios; o não marcado fica;
- a recusa de hoje continua recusa, com o SKU e o motivo, e o item fica inteiro (os vínculos dele
  voltam): o produto que outra tabela segura (dependência que impede a exclusão) e o que não
  existe; os outros seguem;
- até 1.000 de uma vez: 1.001 recusa todos sem apagar nenhum;
- o "só conferir" (a MESMA URL, `so_conferir`): por id, "N vínculos com anúncios" ou "sem
  vínculos"; só lê — nada é apagado, nem com os ids "confirmados";
- o DELETE de um produto continua igual (204; 404; 409);
- o Histórico fica como hoje (o gatilho de products/product_links, da pessoa), também no que
  passa depois de um recusado.
Só produtos criados pelo próprio teste (banco de teste).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text

from app.config import get_settings
from app.models import (
    Company,
    HistoricoAlteracao,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Marketplace,
    Product,
    ProductLink,
    Store,
    StoreStatus,
    User,
    UserRole,
)
from app.routers.products import MOTIVO_PRODUTO_NAO_ENCONTRADO
from app.security.cipher import encrypt_json
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE, MOTIVO_NAO_ENCONTRADO

URL = "/api/products/bulk-delete"
# A tabela que o teste cria para segurar um produto (como uma tabela que hoje impediria a
# exclusão): a recusa "possui dependências que impedem exclusão".
TRAVA = "t_m577_trava"

SO_VE = {"produtos": {"view": True, "edit": True, "delete": False}}
EXCLUI = {"produtos": {"view": True, "edit": True, "delete": True}}


async def _admin(make_user, auth_as) -> User:
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    return eu


async def _integracao(db, user: User) -> Integration:
    company = Company(razao_social="ACME", apelido=f"acme-{uuid.uuid4().hex[:6]}")
    db.add(company)
    await db.flush()
    store = Store(
        company_id=company.id,
        marketplace=Marketplace.SHOPEE,
        status=StoreStatus.ACTIVE,
        bling_store_id=1,
    )
    db.add(store)
    await db.flush()
    integ = Integration(
        user_id=user.id,
        store_id=store.id,
        platform=IntegrationPlatform.SHOPEE,
        name="shopee-teste",
        credentials=encrypt_json({"access_token": "x", "expires_at": 9999999999}),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _produto(db, dono: User, n: int, *, vinculos: int = 0, integ=None) -> Product:
    p = Product(user_id=dono.id, sku=f"TESTE-P{n}", name=f"Produto teste {n}", stock=0, min_stock=0)
    db.add(p)
    await db.flush()
    for i in range(vinculos):
        db.add(
            ProductLink(
                user_id=dono.id,
                product_id=p.id,
                integration_id=integ.id,
                store_id=integ.store_id,
                platform=IntegrationPlatform.SHOPEE,
                external_id=f"m577-{n}-{i}",
                external_sku=p.sku,
                last_sync_status=LinkSyncStatus.OK,
            )
        )
    await db.commit()
    await db.refresh(p)
    return p


async def _foto(db):
    """Os produtos e os vínculos inteiros: nada pode mudar quando a rota recusa ou só confere."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (Product, ProductLink)
    }


async def _existem(db, *ids) -> set[str]:
    linhas = (await db.execute(select(Product.id).where(Product.id.in_(ids)))).scalars().all()
    return {str(x) for x in linhas}


async def _vinculos_de(db, pid) -> int:
    return len(
        (await db.execute(select(ProductLink.id).where(ProductLink.product_id == pid))).all()
    )


class _Trava:
    """Uma tabela de verdade que segura o produto (FK RESTRICT), criada e apagada pelo teste."""

    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        await self.db.execute(
            text(
                f"CREATE TABLE {TRAVA} (id serial PRIMARY KEY, product_id uuid NOT NULL "
                "REFERENCES products(id) ON DELETE RESTRICT)"
            )
        )
        await self.db.commit()
        return self

    async def segurar(self, p: Product) -> None:
        await self.db.execute(
            text("INSERT INTO t_m577_trava (product_id) VALUES (:p)"), {"p": p.id}
        )
        await self.db.commit()

    async def __aexit__(self, *exc):
        await self.db.rollback()
        await self.db.execute(text(f"DROP TABLE IF EXISTS {TRAVA}"))
        await self.db.commit()


# ─────────────────────────────────────────── excluir, como o DELETE de hoje


@pytest.mark.asyncio
async def test_exclui_os_marcados_e_os_vinculos(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    integ = await _integracao(db, eu)
    p1 = await _produto(db, eu, 1, vinculos=2, integ=integ)
    p2 = await _produto(db, eu, 2)
    p3 = await _produto(db, eu, 3, vinculos=1, integ=integ)
    a, b = str(p1.id), str(p2.id)

    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}

    assert await _existem(db, p1.id, p2.id, p3.id) == {str(p3.id)}, "o não marcado fica"
    assert await _vinculos_de(db, p1.id) == 0, "os vínculos do excluído saem junto"
    assert await _vinculos_de(db, p3.id) == 1


@pytest.mark.asyncio
async def test_em_uso_e_recusado_inteiro_e_os_outros_seguem(db, client, make_user, auth_as):
    """(g) O produto que outra tabela segura é recusado com o SKU e o motivo de hoje e fica
    inteiro — os vínculos dele também (o item sai inteiro ou não sai); o outro sai."""
    eu = await _admin(make_user, auth_as)
    integ = await _integracao(db, eu)
    p3 = await _produto(db, eu, 3, vinculos=2, integ=integ)
    p4 = await _produto(db, eu, 4, vinculos=1, integ=integ)
    a, b = str(p3.id), str(p4.id)

    async with _Trava(db) as trava:
        await trava.segurar(p3)
        r = await client.post(URL, json={"ids": [a, b]})
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["excluidos"] == [b]
        [recusa] = corpo["recusados"]
        assert (recusa["id"], recusa["nome"]) == (a, "TESTE-P3 · Produto teste 3")
        assert recusa["motivo"].startswith(
            "Produto 'TESTE-P3' possui dependências que impedem exclusão."
        )
        assert await _existem(db, p3.id, p4.id) == {a}
        assert await _vinculos_de(db, p3.id) == 2, "os vínculos do recusado voltam"
        assert await _vinculos_de(db, p4.id) == 0


@pytest.mark.asyncio
async def test_inexistente_e_id_torto_sao_recusados(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    p1 = await _produto(db, eu, 1)
    sumido, torto = str(uuid.uuid4()), "nao-e-id"

    r = await client.post(URL, json={"ids": [sumido, torto, str(p1.id)]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [str(p1.id)]
    assert corpo["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": MOTIVO_PRODUTO_NAO_ENCONTRADO},
        {"id": torto, "nome": torto, "motivo": MOTIVO_NAO_ENCONTRADO},
    ]


# ─────────────────────────────────────────── quem pode, quantos, o "só conferir"


@pytest.mark.asyncio
@pytest.mark.parametrize("so_conferir", [False, True])
async def test_sem_permissao_de_excluir_e_recusado_inteiro(
    db, client, make_user, auth_as, so_conferir
):
    """(i) Não administrador sem "excluir" em Produtos (só ver e editar): recusado inteiro, nada
    sai — nem a consulta da janela responde."""
    dono = await make_user(role=UserRole.ADMIN)
    p1 = await _produto(db, dono, 1)
    auth_as(await make_user(permissions=SO_VE))
    antes = await _foto(db)

    r = await client.post(URL, json={"ids": [str(p1.id)], "so_conferir": so_conferir})
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == {"code": "forbidden", "resource": "produtos", "action": "delete"}
    assert await _foto(db) == antes


@pytest.mark.asyncio
async def test_nao_administrador_com_permissao_de_excluir_exclui(db, client, make_user, auth_as):
    """A permissão é a de hoje (produtos › excluir), não "só administrador"."""
    dono = await make_user(role=UserRole.ADMIN)
    p1 = await _produto(db, dono, 1)
    auth_as(await make_user(permissions=EXCLUI))

    r = await client.post(URL, json={"ids": [str(p1.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(p1.id)]
    assert await _existem(db, p1.id) == set()


@pytest.mark.asyncio
async def test_mil_e_um_recusa_todos_sem_apagar(db, client, make_user, auth_as):
    """(h) 1.001 ids (um deles de verdade): todos recusados, nenhum apagado."""
    eu = await _admin(make_user, auth_as)
    p1 = await _produto(db, eu, 1)
    ids = [str(p1.id), *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


@pytest.mark.asyncio
async def test_so_conferir_diz_os_vinculos_e_nao_apaga_nada(db, client, make_user, auth_as):
    """A consulta da janela usa a MESMA URL do Excluir: devolve os vínculos por id e o que não
    existe como recusado — e nada sai, nem com os ids "confirmados" e "vistos"."""
    eu = await _admin(make_user, auth_as)
    integ = await _integracao(db, eu)
    p1 = await _produto(db, eu, 1, vinculos=2, integ=integ)
    p2 = await _produto(db, eu, 2)
    p3 = await _produto(db, eu, 3, vinculos=1, integ=integ)
    a, b, c, sumido = str(p1.id), str(p2.id), str(p3.id), str(uuid.uuid4())
    antes = await _foto(db)

    r = await client.post(
        URL,
        json={
            "ids": [a, b, c, sumido],
            "so_conferir": True,
            "confirmados": [a, b, c],
            "vistos": {a: "2 vínculos com anúncios", b: "sem vínculos"},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "detalhes": {a: "2 vínculos com anúncios", b: "sem vínculos", c: "1 vínculo com anúncio"},
        "recusados": [{"id": sumido, "nome": sumido, "motivo": MOTIVO_PRODUTO_NAO_ENCONTRADO}],
    }
    assert await _foto(db) == antes, "conferir não apaga nada"


# ─────────────────────────────────────────── o DELETE de hoje e o Histórico


@pytest.mark.asyncio
async def test_o_delete_de_um_produto_continua_igual(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    integ = await _integracao(db, eu)
    p1 = await _produto(db, eu, 1, vinculos=2, integ=integ)
    p2 = await _produto(db, eu, 2, vinculos=1, integ=integ)

    r = await client.delete(f"/api/products/{p1.id}")
    assert r.status_code == 204, r.text
    assert await _existem(db, p1.id) == set()
    assert await _vinculos_de(db, p1.id) == 0

    r = await client.delete(f"/api/products/{uuid.uuid4()}")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "product_not_found"

    async with _Trava(db) as trava:
        await trava.segurar(p2)
        r = await client.delete(f"/api/products/{p2.id}")
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "product_has_dependencies"
        assert await _existem(db, p2.id) == {str(p2.id)}
        assert await _vinculos_de(db, p2.id) == 1


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "products", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_recusado_no_comeco_nao_atrapalha_e_o_historico_e_da_pessoa(db, client, make_user):
    """(j) Pelo login de verdade (a pessoa lida na mesma sessão do lote): o 1º marcado é recusado
    (rollback); os dois seguintes saem e a exclusão de cada um está no Histórico, da pessoa, como
    a exclusão de um produto de hoje."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    p3 = await _produto(db, eu, 3)
    p1, p2 = await _produto(db, eu, 1), await _produto(db, eu, 2)
    a, b = str(p1.id), str(p2.id)
    antes = len(await _exclusoes(db))

    async with _Trava(db) as trava:
        await trava.segurar(p3)
        r = await client.post(URL, json={"ids": [str(p3.id), a, b]})
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["excluidos"] == [a, b]
        assert [x["id"] for x in corpo["recusados"]] == [str(p3.id)]

    novas = (await _exclusoes(db))[antes:]
    assert sorted(x.registro_id for x in novas) == sorted([a, b]), "só os excluídos"
    assert {x.ator_id for x in novas} == {eu.id}
