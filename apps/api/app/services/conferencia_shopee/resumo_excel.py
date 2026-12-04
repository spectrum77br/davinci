"""O Excel do Resumo da Conferência (M-430): a mesma tabela da tela.

Recebe pronta a resposta da rota do Resumo e só formata — nenhum número é
refeito aqui. Uma aba só: a linha do que foi pedido, o cabeçalho em 2 linhas
(período em cima, centro de custo embaixo) e as linhas, com a Variação no fim.
Não é o Excel do relatório gravado (saida.excel), que vai no Threema.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from io import BytesIO
from math import ceil

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.services.conferencia_shopee.calculo import _decimais

# As taxas já vêm em % (0,27 = 0,27%): o % é só um sinal no fim, nunca o formato
# de porcentagem, que multiplica por 100. Escrito `\%` e não `"%"`: no Excel é
# igual, mas a prévia do Mac e do iPhone lê `"%"` como porcentagem (27,00%).
_FORMATO = {"dinheiro": "#,##0.00", "inteiro": "#,##0", "porcentagem": r"0.00\%"}
# unidade da Variação → (casas, o que vai depois do número)
_VARIACAO = {"%": (1, "%"), "p.p.": (2, " p.p.")}
_VERDE, _VERMELHO = "059669", "DC2626"

_FONTE = "Arial"
_CINZA = PatternFill("solid", fgColor="F3F4F6")
_LINHA = Border(bottom=Side(style="thin", color="D1D5DB"))
_CENTRO = Alignment(horizontal="center", vertical="center")
_ESQUERDA = Alignment(horizontal="left", vertical="center")

_CAB = 2  # 1ª das 2 linhas do cabeçalho
_LARGURA_METRICA = 30
_LARGURA_MINIMA = 14


def nome_arquivo(resumo: Mapping, hoje: date) -> str:
    """conferencia-shopee-semanal-04-12-2026.xlsx (o dia é o do download)."""
    return f"conferencia-{resumo['plataforma']}-{resumo['modo']}-{hoje:%d-%m-%Y}.xlsx"


def _titulo(resumo: Mapping) -> str:
    centros = ", ".join(c["nome"] for c in resumo["centros"])
    partes = (
        resumo["plataforma_nome"], resumo["modo_nome"], centros, resumo["atualizado_texto"]
    )
    return " · ".join(p for p in partes if p)


def _variacao(valor: float | None, unidade: str) -> str | None:
    if valor is None:
        return None
    casas, sufixo = _VARIACAO[unidade]
    sinal = "" if not valor else "+" if valor > 0 else "−"
    return f"{sinal}{_decimais(abs(valor), casas)}{sufixo}"


def _cor(valor: float | None, bom: str) -> str | None:
    if not valor or bom == "neutro":
        return None
    return _VERDE if (valor > 0) == (bom == "sobe") else _VERMELHO


def _cabecalho(ws, linha: int, col: int, valor: str, ate_linha: int, ate_col: int) -> None:
    """Pinta o trecho inteiro depois de mesclar: o merge_cells troca as células
    de dentro por outras sem estilo."""
    if (ate_linha, ate_col) != (linha, col):
        ws.merge_cells(
            start_row=linha, start_column=col, end_row=ate_linha, end_column=ate_col
        )
    ws.cell(linha, col).value = valor
    for r in range(linha, ate_linha + 1):
        for c in range(col, ate_col + 1):
            cel = ws.cell(r, c)
            cel.font, cel.fill, cel.border = Font(name=_FONTE, size=10, bold=True), _CINZA, _LINHA
            cel.alignment = _ESQUERDA if c == 1 else _CENTRO


def _celula(ws, linha: int, col: int, valor: float | str | None, fonte: Font):
    c = ws.cell(linha, col, "—" if valor is None else valor)
    c.font, c.border, c.alignment = fonte, _LINHA, _CENTRO
    return c


def excel(resumo: Mapping) -> bytes:
    colunas = [(c["id"], c["nome"]) for c in resumo["centros"]]
    if len(colunas) > 1:
        colunas.append(("geral", "Geral"))
    n = len(colunas)

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = ws.cell(_CAB + 2, 2)
    ws.cell(1, 1, _titulo(resumo)).font = Font(name=_FONTE, size=10)

    _cabecalho(ws, _CAB, 1, "Métrica", _CAB + 1, 1)
    ws.column_dimensions["A"].width = _LARGURA_METRICA
    # Nenhum centro marcado: só a coluna Métrica, como na tela.
    rotulos = [*(p["rotulo"] for p in resumo["periodos"]), resumo["variacao_rotulo"]] if n else []
    for b, rotulo in enumerate(rotulos):
        ini = 2 + b * n
        _cabecalho(ws, _CAB, ini, rotulo, _CAB, ini + n - 1)
        # O rótulo da Variação é comprido: com 1 centro, só cabe alargando.
        largura = max(_LARGURA_MINIMA, ceil((len(rotulo) + 2) / n))
        for j, (_, nome) in enumerate(colunas):
            _cabecalho(ws, _CAB + 1, ini + j, nome, _CAB + 1, ini + j)
            ws.column_dimensions[get_column_letter(ini + j)].width = max(largura, len(nome) + 2)

    for r, linha in enumerate(resumo["linhas"], _CAB + 2):
        metrica = ws.cell(r, 1, linha["rotulo"])
        metrica.font, metrica.border = Font(name=_FONTE, size=10), _LINHA
        metrica.alignment = _ESQUERDA
        variacao = linha["variacao"]
        for j, (chave, _) in enumerate(colunas):
            negrito = chave == "geral"
            fonte = Font(name=_FONTE, size=10, bold=negrito)
            for b, valores in enumerate(linha["valores"]):
                c = _celula(ws, r, 2 + b * n + j, valores[chave], fonte)
                c.number_format = _FORMATO[linha["tipo"]]
            v = variacao["valores"][chave]
            fonte = Font(name=_FONTE, size=10, bold=negrito, color=_cor(v, linha["bom"]))
            col = 2 + len(linha["valores"]) * n + j
            _celula(ws, r, col, _variacao(v, variacao["unidade"]), fonte)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
