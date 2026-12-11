"""11/12/2026 — Eduardo: "quando o pedido estiver em aguardando cancelamento, não pode aparecer
para imprimir etiqueta". Vale também para o já Cancelado.

As duas rotas de impressão (routers/estoque.py) leem a situação NA HORA em bling_orders:
- GET /api/estoque/pedidos/{n}/etiqueta: 83955 ou 12 → 409 (`pedido_aguardando_cancelamento` /
  `pedido_cancelado`, com a frase) e nada carimbado. Aberta numa aba (Accept text/html), a mesma
  frase vem numa página. `carimbar=false` (a consulta da aba Notas Fiscais) continua abrindo SÓ
  para quem tem a aba (permissão Notas Fiscais "ver", ou administrador), e cada consulta dessas
  fica no log da API; o operador do armazém leva o mesmo 409 (revisão de 11/12: com
  `?carimbar=false` no endereço ele abria e imprimia o pedido em cancelamento, sem carimbo).
- POST /api/estoque/pedidos/etiquetas: um só desses no lote recusa o lote INTEIRO (409
  `pedidos_nao_imprimem`, com os números e a situação de cada um), sem carimbar ninguém.
- POST /api/pedidos-venda/expedicao devolve `nao_imprime` para a tela Pedidos trocar o botão.
As outras situações (6, 21, 15) imprimem e carimbam como antes.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, update
from structlog.testing import capture_logs

from app.models import BlingOrder, UserRole
from app.models.nf import NfEtiquetaArquivo
from app.services import erp_acesso

PERM_VIEW = {"controle_estoque": {"view": True, "edit": False, "delete": False}}
# Quem tem a aba Notas Fiscais (a consulta de auditoria, `carimbar=false`).
PERM_FISCAL = {**PERM_VIEW, "notas_fiscais": {"view": True, "edit": False, "delete": False}}
CONSULTA_NO_LOG = "etiqueta_consulta_pedido_sem_impressao"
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


# --- a consulta (`carimbar=false`) não é porta dos fundos ---------------------------------------
# Revisão de 11/12/2026: com `?carimbar=false` no endereço, o operador do armazém abria (e
# imprimia) a etiqueta do pedido em Aguardando cancelamento, sem carimbo e sem rastro. A consulta
# desses pedidos é só de quem tem a aba Notas Fiscais.

# número → (situação, SKU do armazém SA): dentro da cerca do operador com a tag "sa".
PEDIDOS_SA = {
    "971083": ("83955", "a055.sa"),
    "971012": ("12", "a060.sa"),
    "971015": ("15", "a055.sa"),
}


@pytest.fixture
async def pedidos_sa(db) -> None:
    for i, (numero, (situacao, sku)) in enumerate(PEDIDOS_SA.items()):
        db.add(BlingOrder(
            bling_id=971000 + i, numero=numero, item_codigo=sku,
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
def pessoa(db, make_user, auth_as):
    """Entra como uma pessoa comum (não administrador) com estas permissões e tags."""
    async def _entrar(permissions: dict, tags: list[str] | None):
        u = await make_user(role=UserRole.USER, permissions=permissions)
        u.stock_tags = tags
        await db.commit()
        auth_as(u)
        return u

    return _entrar


@pytest.mark.parametrize(
    ("numero", "code", "frase"),
    [
        ("971083", "pedido_aguardando_cancelamento",
         "O pedido 971083 está em Aguardando cancelamento: a etiqueta não pode ser impressa."),
        ("971012", "pedido_cancelado",
         "O pedido 971012 está cancelado: a etiqueta não pode ser impressa."),
    ],
)
async def test_o_operador_do_armazem_nao_abre_nem_pela_consulta(
    client, db, pessoa, pedidos_sa, numero, code, frase,
):
    """Só Controle de Estoque "ver" + a tag do armazém, pedido dentro da cerca dele."""
    await pessoa(PERM_VIEW, ["sa"])
    # Todas as formas de escrever "não carimbar" no endereço.
    for valor in ("false", "0", "no", "off", "f", "n"):
        r = await client.get(_etiqueta(numero), params={"carimbar": valor})
        assert r.status_code == 409, (valor, r.text[:200])
        assert r.json()["detail"] == {
            "code": code, "message": frase, "pedido": numero, "situacao": PEDIDOS_SA[numero][0],
        }
    # Aberta numa aba (o botão "Imprimir" do aviso de vídeo da tela antiga é um link).
    r = await client.get(
        _etiqueta(numero), params={"carimbar": "false"},
        headers={"Accept": "text/html,*/*;q=0.8"},
    )
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("text/html")
    assert frase in r.text and "%PDF" not in r.text
    # E imprimindo de verdade, como já era.
    assert (await client.get(_etiqueta(numero))).status_code == 409
    assert (await _carimbos(db))[numero] is None


async def test_o_operador_segue_consultando_os_outros_pedidos(client, db, pessoa, pedidos_sa):
    """Nada muda na consulta do pedido que imprime: abre o PDF e não carimba."""
    await pessoa(PERM_VIEW, ["sa"])
    with capture_logs() as logs:
        r = await client.get(_etiqueta("971015"), params={"carimbar": "false"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert (await _carimbos(db))["971015"] is None
    assert [e for e in logs if e["event"] == CONSULTA_NO_LOG] == []
    assert (await client.get(_etiqueta("971015"))).status_code == 200
    assert (await _carimbos(db))["971015"] is not None


@pytest.mark.parametrize("tags", [None, ["sa"]], ids=["auditor_sem_armazem", "operador_com_a_aba"])
@pytest.mark.parametrize("numero", ["971083", "971012"])
async def test_quem_tem_a_aba_notas_fiscais_consulta_e_fica_no_log(
    client, db, pessoa, pedidos_sa, numero, tags,
):
    """A consulta da aba Notas Fiscais (auditoria) continua abrindo o pedido em cancelamento para
    quem tem a aba; não carimba e deixa o rastro no log da API. Imprimir, nem ele."""
    u = await pessoa(PERM_FISCAL, tags)
    with capture_logs() as logs:
        r = await client.get(_etiqueta(numero), params={"carimbar": "false"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert (await _carimbos(db))[numero] is None
    [ev] = [e for e in logs if e["event"] == CONSULTA_NO_LOG]
    assert (ev["pedido"], ev["situacao"], ev["user_id"]) == (
        numero, PEDIDOS_SA[numero][0], str(u.id),
    )
    if tags:  # quem imprime (tem armazém) continua sem imprimir o pedido em cancelamento
        assert (await client.get(_etiqueta(numero))).status_code == 409
        assert (await _carimbos(db))[numero] is None


async def test_a_consulta_do_administrador_tambem_fica_no_log(client, db, admin, pedidos):
    with capture_logs() as logs:
        r = await client.get(_etiqueta("970083"), params={"carimbar": "false"})
        assert r.status_code == 200, r.text
        # O pedido que imprime não é notícia.
        r = await client.get(_etiqueta("970015"), params={"carimbar": "false"})
        assert r.status_code == 200, r.text
    eventos = [e for e in logs if e["event"] == CONSULTA_NO_LOG]
    assert [(e["pedido"], e["situacao"], e["user_id"]) for e in eventos] == [
        ("970083", "83955", str(admin.id)),
    ]
    assert set((await _carimbos(db)).values()) == {None}
