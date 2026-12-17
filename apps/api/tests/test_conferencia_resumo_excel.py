"""O Excel do Resumo da Conferência (M-430): a planilha, célula a célula contra
a resposta da rota do Resumo (fixtures/conferencia_resumo.json, o exemplo do
contrato), e a rota resumo.xlsx (permissão, parâmetros e nome do arquivo)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

from app.routers import marketing_conferencia_excel as rota
from app.services.conferencia_shopee import resumo_excel

URL = "/api/marketing/conferencia-shopee/resumo.xlsx"
EXEMPLO = json.loads(
    (Path(__file__).parent / "fixtures" / "conferencia_resumo.json").read_text("utf-8")
)
VERDE, VERMELHO = "00059669", "00DC2626"


def _resumo(*centros: str, **campos) -> dict:
    """O exemplo com estes centros (o valor de cada um é o do Celular)."""
    r = {**copy.deepcopy(EXEMPLO), **campos}
    r["centros"] = [{"id": f"id-{c}", "nome": c} for c in centros]
    for linha in r["linhas"]:
        for v in (*linha["valores"], linha["variacao"]["valores"]):
            v.update({f"id-{c}": v["id-celular"] for c in centros})
    return r


def _aba(resumo: dict):
    wb = load_workbook(BytesIO(resumo_excel.excel(resumo)))
    assert wb.sheetnames == ["Resumo"]
    return wb["Resumo"]


def _cor(c) -> str | None:
    return c.font.color.rgb if c.font.color else None


def test_celula_a_celula_igual_a_rota():
    ws = _aba(EXEMPLO)
    assert ws["A1"].value == (
        "Shopee · Semanal · Celular, Eletro · Atualizado em 02/12/2026 às 14:02"
    )
    assert ws.max_row == 13 and ws.max_column == 16  # 10 linhas; Métrica + 5 blocos de 3
    assert ws.freeze_panes == "B4" and not ws.sheet_view.showGridLines and not ws._charts
    assert {str(m) for m in ws.merged_cells.ranges} == {
        "A2:A3", "B2:D2", "E2:G2", "H2:J2", "K2:M2", "N2:P2"
    }
    assert [c.value for c in ws[2] if c.value] == [
        "Métrica", "01/11 a 07/11", "08/11 a 14/11", "15/11 a 21/11", "22/11 a 28/11",
        "Variação (22/11–28/11 × 15/11–21/11)",
    ]
    assert [c.value for c in ws[3]][1:] == ["Celular", "Eletro", "Geral"] * 5
    for c in (*ws[2], *ws[3]):
        if isinstance(c, MergedCell):  # o openpyxl não lê o estilo do miolo da mescla
            continue
        assert c.font.b and c.fill.fgColor.rgb == "00F3F4F6"
        assert c.alignment.horizontal == ("left" if c.column == 1 else "center")

    formatos = {"dinheiro": "#,##0.00", "inteiro": "#,##0", "porcentagem": r"0.00\%"}
    chaves = ("id-celular", "id-eletro", "geral")
    for r, linha in enumerate(EXEMPLO["linhas"], 4):
        assert ws.cell(r, 1).value == linha["rotulo"]
        assert ws.cell(r, 1).alignment.horizontal == "left"
        for b, valores in enumerate(linha["valores"]):
            for j, chave in enumerate(chaves):
                c = ws.cell(r, 2 + b * 3 + j)
                esperado = valores[chave]
                assert c.value == ("—" if esperado is None else esperado), c.coordinate
                assert c.number_format == formatos[linha["tipo"]]
        for c in ws[r][1:]:
            assert c.font.b == (ws.cell(3, c.column).value == "Geral"), c.coordinate
            assert c.alignment.horizontal == "center"
            lados = (c.border.left, c.border.right)
            assert c.border.bottom.style and not any(x and x.style for x in lados)


def test_variacao_texto_e_cor():
    ws = _aba(EXEMPLO)
    visto = {ws.cell(r, 1).value: [(c.value, _cor(c)) for c in ws[r][13:]] for r in range(4, 14)}
    assert visto["Vendas no período (R$)"] == [
        ("−5,7%", VERMELHO), ("−5,6%", VERMELHO), ("−5,7%", VERMELHO)
    ]
    assert visto["Vendas Ads (R$)"][0] == ("+4,0%", VERDE)
    assert visto["Impressões afiliados"] == [("—", None)] * 3
    # Empate: sem sinal nem cor.
    assert visto["Conversão Ads"][:2] == [("0,00 p.p.", None), ("+0,22 p.p.", VERDE)]
    assert visto["% investimento / vendas"][:2] == [("+0,51 p.p.", VERMELHO), ("−1,16 p.p.", VERDE)]
    assert visto["Investimento afiliados (R$)"][:2] == [("+6,2%", None), ("−100,0%", None)]


def test_taxa_ja_em_porcentagem_e_anterior_zero():
    r = _resumo("Celular")
    conversao = next(x for x in r["linhas"] if x["chave"] == "conversao_ads")
    conversao["valores"][3]["id-Celular"] = 0.27
    conversao["variacao"]["valores"]["id-Celular"] = 0.14
    vendas = next(x for x in r["linhas"] if x["chave"] == "vendas_ads")
    vendas["valores"][2]["id-Celular"] = 0.0
    vendas["variacao"]["valores"]["id-Celular"] = None
    ws = _aba(r)
    assert (ws["E9"].value, ws["E9"].number_format) == (0.27, r"0.00\%")
    assert ws["F9"].value == "+0,14 p.p."
    assert (ws["D5"].value, ws["F5"].value) == (0, "—")


@pytest.mark.parametrize(
    ("centros", "embaixo"),
    [
        (["Mala"], ["Mala"]),
        (["Celular", "Mala"], ["Celular", "Mala", "Geral"]),
        (["Celular", "Eletro", "Mala"], ["Celular", "Eletro", "Mala", "Geral"]),
    ],
)
def test_geral_so_com_dois_ou_mais(centros, embaixo):
    ws = _aba(_resumo(*centros))
    assert [c.value for c in ws[3]][1:] == embaixo * 5
    # O rótulo da Variação cabe no bloco dela.
    ini = ws.max_column - len(embaixo) + 1
    letras = [ws.cell(3, c).column_letter for c in range(ini, ws.max_column + 1)]
    assert sum(ws.column_dimensions[x].width for x in letras) > len(EXEMPLO["variacao_rotulo"])


def test_nenhum_centro_so_a_metrica():
    r = _resumo()
    for linha in r["linhas"]:
        linha["valores"] = [{"geral": None}] * 4
        linha["variacao"]["valores"] = {"geral": None}
    ws = _aba(r)
    assert ws["A1"].value == "Shopee · Semanal · Atualizado em 02/12/2026 às 14:02"
    assert ws.max_column == 1 and ws.max_row == 13 and ws["A2"].value == "Métrica"


def test_tiktok_sem_leitura_sai_tudo_traco():
    r = _resumo("Celular", "Mala", plataforma="tiktok", plataforma_nome="TikTok",
                atualizado_em=None, atualizado_texto="Atualizado em —")
    for linha in r["linhas"]:
        for v in (*linha["valores"], linha["variacao"]["valores"]):
            v.update(dict.fromkeys(v))
    ws = _aba(r)
    assert ws["A1"].value == "TikTok · Semanal · Celular, Mala · Atualizado em —"
    assert {c.value for linha in ws["B4:P13"] for c in linha} == {"—"}


@pytest.mark.parametrize("modo", ["diario", "semanal", "quinzenal", "mensal"])
def test_nome_do_arquivo(modo):
    nome = resumo_excel.nome_arquivo({"plataforma": "shopee", "modo": modo}, date(2026, 12, 4))
    assert nome == f"conferencia-shopee-{modo}-04-12-2026.xlsx"


# ───────────────────────────────────────────────────────────── a rota


@pytest.fixture
def pedidos(monkeypatch):
    """A função do Resumo de mentira: guarda o que a rota pediu."""
    from app.main import app

    if not any(getattr(r, "path", "") == URL for r in app.routes):
        app.include_router(rota.router)
    feitos: list[tuple] = []

    async def montar(session, plataforma, modo, centros, agora, departamentos=None):
        feitos.append((plataforma, modo, centros, agora, departamentos))
        return {**EXEMPLO, "plataforma": plataforma, "modo": modo}

    monkeypatch.setattr(rota.resumo, "montar", montar)
    # 22:30 do dia 4 em São Paulo: o arquivo é do dia 4.
    monkeypatch.setattr(rota, "_agora", lambda: datetime(2026, 12, 5, 1, 30, tzinfo=UTC))
    return feitos


@pytest.mark.asyncio
async def test_rota_passa_o_layout_e_baixa_o_arquivo(client, make_user, auth_as, pedidos):
    auth_as(await make_user(permissions={"marketing": {"view": True}}))
    r = await client.get(URL, params={"plataforma": "tiktok", "modo": "mensal", "centros": "a,b"})
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"] == (
        'attachment; filename="conferencia-tiktok-mensal-04-12-2026.xlsx"'
    )
    assert load_workbook(BytesIO(r.content)).sheetnames == ["Resumo"]
    # Vazio (nenhum centro) não é o mesmo que sem o parâmetro (todos).
    await client.get(f"{URL}?centros=")
    await client.get(URL)
    assert [p[:3] for p in pedidos] == [
        ("tiktok", "mensal", "a,b"), ("shopee", "semanal", ""), ("shopee", "semanal", None)
    ]
    # M-1000: sem cerca (centros_custo NULL), o Resumo sai sem corte de centros.
    assert [p[4] for p in pedidos] == [None, None, None]
    assert (await client.get(URL, params={"modo": "anual"})).status_code == 422


@pytest.mark.asyncio
async def test_rota_sem_permissao(client, make_user, auth_as, pedidos):
    auth_as(None)
    assert (await client.get(URL)).status_code == 401
    auth_as(await make_user(permissions={}))
    assert (await client.get(URL)).status_code == 403
    assert pedidos == []
