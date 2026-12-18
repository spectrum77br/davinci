"""Badge `conferencia_estoque` da aba Envios e o ✓ do admin no envio.

Dia com o ✓ do envio (stock_checks section='envio', conferido=true) é "total"
sem olhar os produtos: produto novo na tag não regride o dia para "parcial".
Tirar o ✓ faz o dia voltar a ser contado pelos produtos (M-1038, 17/12/2026: a
tabela estoque_dia_finalizado, que guardava o dia mesmo depois de desmarcar, saiu).
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingEnvioEvento,
    Product,
    StockCheck,
    User,
    UserRole,
    UserStatus,
)

PERM = {"controle_estoque": {"view": True, "edit": True, "delete": False}}

_DIA = date(2026, 6, 5)


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:fd-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"fd-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions=PERM,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


# Produtos existiam antes de _DIA (denominador do dia = 2).
_ANTES = datetime(2026, 6, 1, tzinfo=UTC)


async def _seed_products_and_order(db: AsyncSession, admin: User) -> None:
    """2 produtos ativos (criados antes de _DIA) + 1 evento de envio no
    ledger em _DIA (envios=1, denominador do dia=2).

    Insere o BlingEnvioEvento direto (shipping_day=_DIA) em vez de
    depender do trigger de bling_orders, que carimbaria 'hoje' e deixaria
    o teste frágil à data corrente."""
    for sku in ("aa1.sa", "aa2.sa"):
        db.add(Product(
            user_id=admin.id, sku=sku, name=f"prod {sku}",
            stock=10, min_stock=0, situacao="A", formato="S",
            created_at=_ANTES,
        ))
    db.add(BlingEnvioEvento(
        bling_id=910001, item_index=0, item_codigo="aa1.sa",
        numero="910001", shipping_day=_DIA,
    ))
    await db.commit()


async def _get_envios_dia(client: AsyncClient) -> dict:
    r = await client.get(
        f"/api/estoque/envios?data_inicio={_DIA.isoformat()}&data_fim={_DIA.isoformat()}"
    )
    assert r.status_code == 200, r.text
    items = r.json()["data"]
    assert len(items) == 1, items
    return items[0]


@pytest.mark.asyncio
async def test_dia_sem_lock_e_produto_novo_cai_pra_parcial(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """Comportamento atual preservado pra dias NÃO finalizados:
    1 conferido de 2 produtos → 'parcial'."""
    auth_as(admin)
    await _seed_products_and_order(db, admin)
    # Conferiu só 1 dos 2.
    db.add(StockCheck(
        user_id=admin.id, section="estoque",
        reference_id="aa1.sa", reference_date=_DIA, conferido=True,
    ))
    await db.commit()

    item = await _get_envios_dia(client)
    assert item["conferencia_estoque"] == "parcial"


@pytest.mark.asyncio
async def test_dia_travado_continua_total_mesmo_com_produto_novo(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """O ✓ do admin no envio força 'total' independente do count atual de
    produtos. Reproduz o bug do operador: produto novo entra na tag,
    total_produtos cresce, mas o dia com ✓ no envio continua 'total'."""
    auth_as(admin)
    await _seed_products_and_order(db, admin)
    # Confere só 1 dos 2 (espelha o cenário do bug).
    db.add(StockCheck(
        user_id=admin.id, section="estoque",
        reference_id="aa1.sa", reference_date=_DIA, conferido=True,
    ))
    # Admin tinha dado o ✓ do envio no dia.
    db.add(StockCheck(
        user_id=admin.id, section="envio",
        reference_id=_DIA.isoformat(), reference_date=_DIA, conferido=True,
    ))
    await db.commit()

    item = await _get_envios_dia(client)
    assert item["conferencia_estoque"] == "total"


@pytest.mark.asyncio
async def test_check_admin_envio_deixa_o_dia_total(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """POST /check (section=envio, admin, conferido=true) deixa o dia
    'total' na aba Envios, mesmo com 1 de 2 produtos conferidos."""
    auth_as(admin)
    await _seed_products_and_order(db, admin)
    db.add(StockCheck(
        user_id=admin.id, section="estoque",
        reference_id="aa1.sa", reference_date=_DIA, conferido=True,
    ))
    await db.commit()
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "parcial"

    r = await client.post(
        f"/api/estoque/check?section=envio&reference_id={_DIA.isoformat()}"
        f"&reference_date={_DIA.isoformat()}&conferido=true"
    )
    assert r.status_code == 200, r.text
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "total"


@pytest.mark.asyncio
async def test_desmarcar_o_envio_volta_a_contar_pelos_produtos(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """Tirar o ✓ do envio faz o dia voltar a ser contado pelos produtos:
    1 de 2 conferidos → 'parcial' de novo (M-1038)."""
    auth_as(admin)
    await _seed_products_and_order(db, admin)
    db.add(StockCheck(
        user_id=admin.id, section="estoque",
        reference_id="aa1.sa", reference_date=_DIA, conferido=True,
    ))
    await db.commit()
    # Tica.
    r = await client.post(
        f"/api/estoque/check?section=envio&reference_id={_DIA.isoformat()}"
        f"&reference_date={_DIA.isoformat()}&conferido=true"
    )
    assert r.status_code == 200, r.text
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "total"
    # Destica.
    r = await client.post(
        f"/api/estoque/check?section=envio&reference_id={_DIA.isoformat()}"
        f"&reference_date={_DIA.isoformat()}&conferido=false"
    )
    assert r.status_code == 200, r.text
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "parcial"


@pytest.mark.asyncio
async def test_produto_criado_depois_nao_regride_dia_ja_conferido(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """Bug: dia com TODOS os produtos conferidos ('total') regredia pra
    'parcial' ao entrar produto novo no Bling, porque o novo inflava o
    denominador de TODOS os dias anteriores. Com o denominador POR DIA
    (só conta produtos criados até o dia), um produto criado DEPOIS de
    _DIA não entra no denominador de _DIA — o dia continua 'total' sem
    precisar de lock."""
    auth_as(admin)
    await _seed_products_and_order(db, admin)  # 2 produtos criados antes de _DIA
    # Conferiu os 2 produtos existentes em _DIA → dia = 'total'.
    for sku in ("aa1.sa", "aa2.sa"):
        db.add(StockCheck(
            user_id=admin.id, section="estoque",
            reference_id=sku, reference_date=_DIA, conferido=True,
        ))
    await db.commit()
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "total"

    # Entra produto novo no Bling DEPOIS de _DIA (created_at = hoje).
    db.add(Product(
        user_id=admin.id, sku="aa3.sa", name="prod novo",
        stock=10, min_stock=0, situacao="A", formato="S",
    ))
    await db.commit()

    # Dia continua 'total' — o produto novo só conta do dia da criação
    # pra frente, não regride _DIA pra 'parcial'.
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "total"


@pytest.mark.asyncio
async def test_sku_duplicado_nao_impede_dia_fechar_total(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """Bug: dia com TODOS os SKUs conferidos ('total' na aba Estoque)
    aparecia 'parcial' na aba Envios quando havia SKU DUPLICADO (2 linhas
    de Product com o mesmo SKU). A conferência é keyed por SKU
    (StockCheck.reference_id = SKU), mas o denominador contava LINHAS de
    Product → SKU duplicado inflava o total e o dia nunca fechava. Com o
    denominador dedupando por SKU, 1 check basta pro dia ficar 'total'."""
    auth_as(admin)
    # 1 SKU único (aa9.sa) mas em DUAS linhas de Product, ambas criadas
    # antes de _DIA. O denominador tem que contar esse SKU 1 vez.
    for _ in range(2):
        db.add(Product(
            user_id=admin.id, sku="aa9.sa", name="prod dup",
            stock=10, min_stock=0, situacao="A", formato="S",
            created_at=_ANTES,
        ))
    db.add(BlingEnvioEvento(
        bling_id=910009, item_index=0, item_codigo="aa9.sa",
        numero="910009", shipping_day=_DIA,
    ))
    # 1 check no SKU → cobre a conferência inteira do dia.
    db.add(StockCheck(
        user_id=admin.id, section="estoque",
        reference_id="aa9.sa", reference_date=_DIA, conferido=True,
    ))
    await db.commit()

    # Sem o dedupe: denom=2 (2 linhas), conf=1 → 'parcial'.
    # Com o dedupe: denom=1 (1 SKU), conf=1 → 'total'.
    assert (await _get_envios_dia(client))["conferencia_estoque"] == "total"


@pytest.mark.asyncio
async def test_produto_situacao_formato_null_aparece_no_estoque(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], admin: User,
):
    """Bug: produto importado do Bling com situacao/formato NULL (o
    importer nem sempre popula) sumia da aba Estoque, porque o filtro
    exigia situacao='A' AND formato='S' estrito. O resto do app trata
    NULL como ativo/simples. Agora a aba Estoque também: NULL aparece."""
    auth_as(admin)
    db.add(Product(
        user_id=admin.id, sku="z0215", name="Tecno Spark go 1 - AVULSO",
        stock=5, min_stock=0, situacao=None, formato=None,
        created_at=_ANTES,
    ))
    await db.commit()

    r = await client.get(
        f"/api/estoque/produtos?data_inicio={_DIA.isoformat()}"
        f"&data_fim={_DIA.isoformat()}"
    )
    assert r.status_code == 200, r.text
    skus = [row["sku"] for row in r.json()["data"]]
    assert "z0215" in skus
