"""11/12/2026 — Eduardo: "quando o pedido estiver em aguardando cancelamento, não pode aparecer
para imprimir etiqueta". Vale também para o já Cancelado.

As duas rotas de impressão (routers/estoque.py) leem a situação NA HORA em bling_orders:
- GET /api/estoque/pedidos/{n}/etiqueta: 83955 ou 12 → 409 (`pedido_aguardando_cancelamento` /
  `pedido_cancelado`, com a frase) e nada carimbado; `carimbar=false` (a consulta da aba Notas
  Fiscais) continua abrindo. Aberta numa aba (Accept text/html), a mesma frase vem numa página.
- POST /api/estoque/pedidos/etiquetas: um só desses no lote recusa o lote INTEIRO (409
  `pedidos_nao_imprimem`, com os números e a situação de cada um), sem carimbar ninguém.
- POST /api/pedidos-venda/expedicao devolve `nao_imprime` para a tela Pedidos trocar o botão.
As outras situações (6, 21, 15) imprimem e carimbam como antes.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, update

from app.models import BlingOrder, UserRole
from app.models.nf import NfEtiquetaArquivo
from app.services import erp_acesso

PERM_VIEW = {"controle_estoque": {"view": True, "edit": False, "delete": False}}
PRONTA = datetime(2026, 12, 11, 10, 35, tzinfo=UTC)
LOTE = "/api/estoque/pedidos/etiquetas"


def _pdf(texto: str) -> bytes:
    import fitz  # PyMuPDF

    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((20, 20), texto, fontsize=10, fontname="helv")
    return doc.tobytes()


def _etiqueta(numero: str) -> str:
    return f"/api/estoque/pedidos/{numero}/etiqueta"


# número → situação no espelho do Bling (texto, como em bling_orders.situacao).
PEDIDOS = {
    "970083": "83955",  # Aguardando cancelamento
    "970012": "12",  # Cancelado
    "970006": "6",  # Em aberto
    "970021": "21",  # Em digitação
    "970015": "15",  # Em andamento
}


@pytest.fixture
async def pedidos(db) -> None:
    for i, (numero, situacao) in enumerate(PEDIDOS.items()):
        db.add(BlingOrder(
            bling_id=970000 + i, numero=numero, item_codigo=f"sku-{numero}",
            item_index=0, situacao=situacao, em_andamento_data=date(2026, 12, 11),
        ))
        db.add(NfEtiquetaArquivo(
            pedido_bling=numero,
            filename=f"etiqueta_{numero}.pdf",
            content_type="application/pdf",
            size_bytes=1,
            blob=_pdf(f"ETIQUETA {numero}"),
            created_at=PRONTA,
        ))
    await db.commit()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN, permissions=PERM_VIEW)
    auth_as(u)
    return u


async def _carimbos(db) -> dict[str, datetime | None]:
    linhas = (await db.execute(
        select(NfEtiquetaArquivo.pedido_bling, NfEtiquetaArquivo.impressa_em)
    )).all()
    return dict(linhas)


@pytest.mark.parametrize(
    ("numero", "code", "frase"),
    [
        ("970083", "pedido_aguardando_cancelamento",
         "O pedido 970083 está em Aguardando cancelamento: a etiqueta não pode ser impressa."),
        ("970012", "pedido_cancelado",
         "O pedido 970012 está cancelado: a etiqueta não pode ser impressa."),
    ],
)
async def test_uma_etiqueta_em_cancelamento_recusa_e_nao_carimba(
    client, db, admin, pedidos, numero, code, frase,
):
    r = await client.get(_etiqueta(numero))
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "code": code, "message": frase, "pedido": numero, "situacao": PEDIDOS[numero],
    }
    # Aberta numa aba (o botão das telas é um link): a mesma frase numa página, e não o PDF.
    r = await client.get(_etiqueta(numero), headers={"Accept": "text/html,*/*;q=0.8"})
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("text/html")
    assert "application/pdf" not in r.headers["content-type"]
    assert frase in r.text and "Nada foi marcado como impresso" in r.text
    assert (await _carimbos(db))[numero] is None


@pytest.mark.parametrize("numero", ["970006", "970021", "970015"])
async def test_as_outras_situacoes_imprimem_e_carimbam_como_antes(
    client, db, admin, pedidos, numero,
):
    r = await client.get(_etiqueta(numero))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert (await _carimbos(db))[numero] is not None


@pytest.mark.parametrize("numero", ["970083", "970012"])
async def test_a_consulta_da_aba_notas_fiscais_continua_abrindo(
    client, db, admin, pedidos, numero,
):
    """carimbar=false é auditoria (o pedido já foi): abre o PDF e não carimba, como hoje."""
    r = await client.get(_etiqueta(numero), params={"carimbar": "false"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert (await _carimbos(db))[numero] is None


async def test_lote_com_um_em_cancelamento_recusa_inteiro_e_nao_carimba_ninguem(
    client, db, admin, pedidos,
):
    selecao = ["970006", "970083", "970021", "970012", "970015"]
    r = await client.post(LOTE, json={"pedidos": selecao})
    assert r.status_code == 409, r.text
    assert r.headers["content-type"].startswith("application/json")
    det = r.json()["detail"]
    assert det["code"] == "pedidos_nao_imprimem"
    assert det["pedidos"] == ["970083", "970012"], "na ordem da seleção"
    assert det["situacoes"] == [
        {"pedido": "970083", "code": "pedido_aguardando_cancelamento", "situacao": "83955",
         "nome": "Aguardando cancelamento"},
        {"pedido": "970012", "code": "pedido_cancelado", "situacao": "12", "nome": "Cancelado"},
    ]
    assert det["message"] == (
        "Nada foi impresso. Pedido cancelado ou aguardando cancelamento não imprime etiqueta: "
        "970083 (Aguardando cancelamento), 970012 (Cancelado). Tire da seleção e imprima de novo."
    )
    assert set((await _carimbos(db)).values()) == {None}, "nada carimbado"
    # Também com o relatório e com um só deles.
    r = await client.post(LOTE, json={"pedidos": ["970012"], "incluir_relatorio": True})
    assert r.status_code == 409 and r.json()["detail"]["pedidos"] == ["970012"]
    assert set((await _carimbos(db)).values()) == {None}


async def test_lote_sem_cancelamento_imprime_como_antes(client, db, admin, pedidos):
    r = await client.post(LOTE, json={"pedidos": ["970015", "970006", "970021"]})
    assert r.status_code == 200, r.text
    assert r.headers["x-etiquetas-total"] == "3"
    carimbos = await _carimbos(db)
    assert all(carimbos[n] is not None for n in ("970015", "970006", "970021"))
    assert carimbos["970083"] is None and carimbos["970012"] is None


async def test_a_situacao_e_lida_na_hora(client, db, admin, pedidos):
    """O pedido muda para Aguardando cancelamento depois que a tela carregou: a impressão recusa."""
    assert (await client.post(LOTE, json={"pedidos": ["970021"]})).status_code == 200
    await db.execute(
        update(BlingOrder).where(BlingOrder.numero == "970006").values(situacao="83955")
    )
    await db.commit()
    r = await client.post(LOTE, json={"pedidos": ["970006"]})
    assert r.status_code == 409 and r.json()["detail"]["pedidos"] == ["970006"]
    r = await client.get(_etiqueta("970006"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pedido_aguardando_cancelamento"
    assert (await _carimbos(db))["970006"] is None


async def test_a_tela_pedidos_recebe_quem_nao_imprime(
    client, db, make_user, auth_as, monkeypatch, pedidos,
):
    """A leitura da expedição da tela Pedidos: `nao_imprime` com o nome curto; null nas outras."""
    u = await make_user(role=UserRole.ADMIN, email="harry-1112@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": list(PEDIDOS)})
    assert r.status_code == 200, r.text
    lido = r.json()["pedidos"]
    assert {n: p["nao_imprime"] for n, p in lido.items()} == {
        "970083": {"code": "pedido_aguardando_cancelamento", "situacao": "83955",
                   "nome": "Aguardando cancelamento"},
        "970012": {"code": "pedido_cancelado", "situacao": "12", "nome": "Cancelado"},
        "970006": None,
        "970021": None,
        "970015": None,
    }
    assert all(p["etiqueta_em"] for p in lido.values())
