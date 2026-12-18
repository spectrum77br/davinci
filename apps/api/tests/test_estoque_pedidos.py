"""Filtro da aba `/controle-estoque/pedidos`: inclui situacao 83953 (Entregue)
como verde, mantém 15 verde, 21 (Em digitação = etiqueta enviada, canônico
desde 03/09/2026) e 83965 (Enviado Etiqueta, legado) vermelhos, esconde 6.

Fix companion: antes 83953 sumia da aba quando o Bling marcava entregue —
pedido continuava com `em_andamento_data` válido mas não era selecionado.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, User, UserRole, UserStatus

PERM_VIEW = {"controle_estoque": {"view": True, "edit": False, "delete": False}}


@pytest_asyncio.fixture
async def admin_view(db: AsyncSession) -> User:
    """Admin pra não cair no filtro de stock_tags."""
    u = User(
        open_id=f"email:av-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"av-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions=PERM_VIEW,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def four_orders(db: AsyncSession) -> dict[str, int]:
    """Pedidos cobrindo cada situação relevante (5 no dia 28/05 + 2 de
    devolução em 23-25/05)."""
    d = date(2026, 5, 28)
    orders = [
        BlingOrder(
            bling_id=910001, numero="910001", item_codigo="sku-15",
            item_index=0, situacao="15", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=910002, numero="910002", item_codigo="sku-83953",
            item_index=0, situacao="83953", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=910003, numero="910003", item_codigo="sku-83965",
            item_index=0, situacao="83965", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=910007, numero="910007", item_codigo="sku-21",
            item_index=0, situacao="21", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=910004, numero="910004", item_codigo="sku-6",
            item_index=0, situacao="6", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=910005, numero="910005", item_codigo="sku-83957",
            item_index=0, situacao="83957", em_andamento_data=date(2026, 5, 25),
        ),
        BlingOrder(
            bling_id=910006, numero="910006", item_codigo="sku-545902",
            item_index=0, situacao="545902", em_andamento_data=date(2026, 5, 23),
        ),
    ]
    db.add_all(orders)
    await db.commit()
    return {o.numero: o.bling_id for o in orders}


@pytest.mark.asyncio
async def test_aba_inclui_83953_como_enviado(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], four_orders: dict[str, int],
):
    """83953 (Entregue) aparece na aba com status="enviado" (verde)."""
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-28&data_fim=2026-05-28"
    )
    assert r.status_code == 200, r.text
    by_numero = {p["pedido_bling"]: p for p in r.json()["data"]}

    # 83953 presente + verde
    assert "910002" in by_numero
    assert by_numero["910002"]["status"] == "enviado"

    # 15 continua presente + verde
    assert "910001" in by_numero
    assert by_numero["910001"]["status"] == "enviado"

    # 83965 (legado) com data presente + vermelho
    assert "910003" in by_numero
    assert by_numero["910003"]["status"] == "nao_enviado"

    # 21 (Em digitação = etiqueta enviada) com data presente + vermelho
    assert "910007" in by_numero
    assert by_numero["910007"]["status"] == "nao_enviado"

    # 6 NÃO aparece (não pertence ao fluxo da aba)
    assert "910004" not in by_numero


@pytest.mark.asyncio
async def test_aba_inclui_devolucao_e_resolvido_como_enviado(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], four_orders: dict[str, int],
):
    """83957 (Aguardando Devolução) e 545902 (Resolvido) ficam visíveis
    como verde — pedido já saiu do estoque, fluxo de devolução é tratado
    em outra aba."""
    auth_as(admin_view)
    # Janela 23-25/05 cobre os 2 cenários novos.
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-23&data_fim=2026-05-25"
    )
    assert r.status_code == 200, r.text
    by_numero = {p["pedido_bling"]: p for p in r.json()["data"]}

    # 83957 (Aguardando Devolução) — verde
    assert "910005" in by_numero
    assert by_numero["910005"]["status"] == "enviado"

    # 545902 (Resolvido) — verde
    assert "910006" in by_numero
    assert by_numero["910006"]["status"] == "enviado"


@pytest.mark.asyncio
async def test_filtro_status_nao_enviado_inclui_etiqueta_com_data(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], four_orders: dict[str, int],
):
    """Bug guard: filtro status=nao_enviado deve retornar pedidos com etiqueta
    enviada — situacao IN (21, 83965-legado) — mesmo quando têm
    em_andamento_data carimbada (o sync de etiqueta carimba data provisória).
    Antes do fix o filtro usava `em_andamento_data IS NULL` — divergia do
    classificador do payload (que é por situacao) e zerava a aba mesmo
    havendo etiquetas."""
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-28&data_fim=2026-05-28"
        "&status=nao_enviado"
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    numeros = {p["pedido_bling"] for p in data}
    # 83965 (legado) com em_andamento_data SET (sku-83965 → 910003) deve aparecer.
    assert "910003" in numeros, "83965 com data carimbada deveria estar em 'nao_enviado'"
    # 21 (canônico) idem (sku-21 → 910007).
    assert "910007" in numeros, "21 com data carimbada deveria estar em 'nao_enviado'"
    # Todos os retornados são status=nao_enviado.
    assert all(p["status"] == "nao_enviado" for p in data)
    # 15/83953 (enviados) NÃO aparecem.
    assert "910001" not in numeros
    assert "910002" not in numeros


@pytest.mark.asyncio
async def test_filtro_status_enviado_exclui_etiqueta(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], four_orders: dict[str, int],
):
    """Espelho: status=enviado lista 15/83953 (e 83957/545902 se em range),
    NÃO inclui 21 nem 83965 (legado) mesmo se em_andamento_data setada."""
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-28&data_fim=2026-05-28"
        "&status=enviado"
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    numeros = {p["pedido_bling"] for p in data}
    assert "910001" in numeros  # situacao=15
    assert "910002" in numeros  # situacao=83953
    assert "910003" not in numeros  # situacao=83965 (legado) — não é "enviado"
    # 21 é etiqueta provisória, não "enviado": guarda que 21 continue em
    # _SITUACAO_NAO_VERDE depois de sair de _SITUACAO_NAO_ENVIADO (senão
    # 21 com data viraria VERDE).
    assert "910007" not in numeros
    assert all(p["status"] == "enviado" for p in data)


@pytest.mark.asyncio
async def test_pedido_sem_produto_aparece_com_zero_unidades(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """17/12/2026, o pedido fake: a lixeira deixou o pedido sem produto e o espelho guarda só a
    linha do pedido, sem código. Na aba e no relatório de separação ele aparece com 0 unidades
    (não 1: não há peça a separar) e não pede vídeo."""
    from app.routers.estoque import _linhas_relatorio

    db.add(BlingOrder(
        bling_id=910010, numero="910010", item_codigo=None, item_quantidade=None,
        item_index=0, situacao="83953", em_andamento_data=date(2026, 5, 28),
    ))
    await db.commit()
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-28&data_fim=2026-05-28"
    )
    assert r.status_code == 200, r.text
    (linha,) = [p for p in r.json()["data"] if p["pedido_bling"] == "910010"]
    assert (linha["sku"], linha["quantidade"], linha["pede_video"]) == (None, 0, False)
    (rel,) = await _linhas_relatorio(db, ["910010"], admin_view)
    assert (rel["sku"], rel["quantidade"]) == ("", 0)
    # M-1042: sem nº da plataforma, o relatório usa o nº que a venda já tem.
    assert rel["pedido_marketplace"] == "910010"
    assert "pedido_bling" not in rel


@pytest.mark.asyncio
async def test_relatorio_usa_o_numero_da_plataforma_ou_o_de_hoje(
    db: AsyncSession, admin_view: User,
):
    """M-1042: a coluna "Pedido Bling" sai do relatório; "Pedido Marketplace" é o nº da
    plataforma e, sem ele (balcão), o nº que a venda já tem."""
    from app.routers.estoque import _linhas_relatorio

    d = date(2026, 12, 17)
    db.add_all([
        BlingOrder(
            bling_id=914711, numero="314711", numeroloja="2612162AWPSD54",
            item_codigo="mala.24", item_index=0, situacao="15", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=913800, numero="313800", numeroloja=None,
            item_codigo="mala.20", item_index=0, situacao="15", em_andamento_data=d,
        ),
    ])
    await db.commit()
    linhas = await _linhas_relatorio(db, ["314711", "313800"], admin_view)
    por_sku = {ln["sku"]: ln["pedido_marketplace"] for ln in linhas}
    assert por_sku == {"mala.24": "2612162AWPSD54", "mala.20": "313800"}
    assert all("pedido_bling" not in ln for ln in linhas)


def test_relatorio_pdf_sem_a_coluna_do_bling():
    """M-1042: o PDF tem 7 colunas, "Pedido Marketplace" logo depois de "Nome da Loja", e não
    escreve "Bling" em lugar nenhum."""
    import fitz

    from app.services.estoque_relatorio_pdf import _COLUNAS, relatorio_pedidos_pdf

    assert [rot for _, rot, _ in _COLUNAS] == [
        "Data Envio", "Nome da Loja", "Pedido Marketplace", "Cliente", "Código (SKU)", "Qtd",
        "Descrição",
    ]
    linha = {
        "data_envio": "2026-12-17", "loja": "Presencial", "corte": "",
        "pedido_marketplace": "313800", "cliente": "Cliente de teste", "sku": "mala.20",
        "quantidade": 1, "produto": "Mala 20",
    }
    pdf = relatorio_pedidos_pdf([linha], "Relatório de pedidos — 17/12/2026 — 1 pedido(s)")
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        texto = doc[0].get_text()
    assert "Pedido Marketplace" in texto
    assert "313800" in texto
    assert "Bling" not in texto
