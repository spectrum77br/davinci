"""17/12 (M-1071): a planilha de rentabilidade sem a coluna "Nº Pedido". O nº que
aparece é o da plataforma (sem ele, o nº que o pedido já tem); as fórmulas, o total, o
filtro e a aba Resumo andaram uma coluna junto."""

from __future__ import annotations

from datetime import date
from io import BytesIO

from openpyxl import load_workbook

from app.services.rentabilidade_xlsx import build_rentabilidade_xlsx


def _linhas() -> list[dict]:
    return [
        {
            "data_sp": date(2026, 12, 16),
            "numero": "314711",
            "numeroloja": "2612162AWPSD54",
            "loja": "205000001",
            "situacao_nome": "Atendido",
            "base": 100.0,
            "com": 10.0,
            "frete": 5.0,
            "custo": 50.0,
        },
        {
            "data_sp": date(2026, 12, 17),
            "numero": "313800",
            "numeroloja": None,  # balcão
            "loja": "205000002",
            "situacao_nome": "Atendido",
            "base": 200.0,
            "com": 0.0,
            "frete": 0.0,
            "custo": 120.0,
        },
    ]


def test_planilha_sem_numero_do_pedido_e_formulas_acertadas() -> None:
    buf = build_rentabilidade_xlsx(
        _linhas(),
        {"205000001": "oliveira", "205000002": "balcão"},
        date(2026, 12, 16),
        date(2026, 12, 17),
    )
    wb = load_workbook(BytesIO(buf.getvalue()))
    ws = wb["Pedidos"]
    cab = [c.value for c in ws[1]]
    assert cab == [
        "Data",
        "Nº Pedido Marketplace",
        "Conta",
        "Situação",
        "Base (R$)",
        "Comissão (R$)",
        "Frete (R$)",
        "Custo (R$)",
        "Lucro (R$)",
        "Margem %",
    ]
    assert "Nº Pedido" not in cab
    # o nº na plataforma; o balcão sai com o nº que já tem
    assert ws["B2"].value == "2612162AWPSD54" and ws["B3"].value == "313800"
    assert ws["C2"].value == "oliveira" and ws["E2"].value == 100.0 and ws["H2"].value == 50.0
    # Lucro = Base − Comissão − Frete − Custo; Margem = Lucro ÷ Custo
    assert ws["I2"].value == "=E2-F2-G2-H2"
    assert ws["J2"].value == '=IFERROR(I2/H2,"-")'
    assert ws["I3"].value == "=E3-F3-G3-H3"
    # linha de totais em E..I e a margem do total
    assert ws["A4"].value == "TOTAL"
    assert [ws[f"{c}4"].value for c in "EFGHI"] == [f"=SUM({c}2:{c}3)" for c in "EFGHI"]
    assert ws["J4"].value == '=IFERROR(I4/H4,"-")'
    assert ws["K1"].value is None and ws["K2"].value is None  # nada sobrou na coluna K
    assert ws.auto_filter.ref == "A1:J4"
    # aba Resumo: Conta em $C e os valores em $E..$I
    rs = wb["Resumo"]
    assert rs["B3"].value == "=COUNTIF(Pedidos!$C$2:$C$3,$A3)"
    assert rs["C3"].value == "=SUMIF(Pedidos!$C$2:$C$3,$A3,Pedidos!$E$2:$E$3)"
    assert rs["D3"].value == "=SUMIF(Pedidos!$C$2:$C$3,$A3,Pedidos!$F$2:$F$3)"
    assert rs["E3"].value == "=SUMIF(Pedidos!$C$2:$C$3,$A3,Pedidos!$G$2:$G$3)"
    assert rs["F3"].value == "=SUMIF(Pedidos!$C$2:$C$3,$A3,Pedidos!$H$2:$H$3)"
    assert rs["G3"].value == "=SUMIF(Pedidos!$C$2:$C$3,$A3,Pedidos!$I$2:$I$3)"
    # por Dia: a data continua em $A; lucro em $I e custo em $H
    assert rs["K3"].value == "=COUNTIF(Pedidos!$A$2:$A$3,$J3)"
    assert rs["L3"].value == "=SUMIF(Pedidos!$A$2:$A$3,$J3,Pedidos!$I$2:$I$3)"
    assert rs["M3"].value == (
        '=IFERROR(SUMIF(Pedidos!$A$2:$A$3,$J3,Pedidos!$I$2:$I$3)'
        '/SUMIF(Pedidos!$A$2:$A$3,$J3,Pedidos!$H$2:$H$3),"-")'
    )
