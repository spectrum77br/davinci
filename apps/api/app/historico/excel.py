"""O Excel do Histórico (M-966): o período inteiro, com as colunas, os filtros e a busca da tela.

O .xlsx é escrito aqui, em partes, e não pelo openpyxl: um ano são mais de 100 mil linhas, que ele
leva uns 13 s para escrever (com a API parada enquanto isso) e assim saem em menos de 1 s.
"""

from __future__ import annotations

import asyncio
import re
import zipfile
from collections.abc import Sequence
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from sqlalchemy import select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import leitura, nomes
from app.historico.lista import BRT
from app.models import HistoricoAlteracao as A
from app.models import HistoricoEvento as E
from app.models import User
from app.services.quem_fez import nome_ou_traco

TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAIS_LINHAS = 1_048_575  # o que cabe numa planilha, fora o cabeçalho
LOTE = 5_000
# chave (a da tela) → título e largura
COLUNAS: dict[str, tuple[str, int]] = {
    "nome": ("Nome", 22),
    "local": ("Local", 46),
    "acao": ("Ação", 80),
    "horario": ("Horário", 20),
}


def colunas(pedidas: str | None) -> list[str]:
    """As visíveis, na ordem da tela; nenhuma conhecida = as quatro."""
    quais = dict.fromkeys((pedidas or "").split(","))
    return [c for c in quais if c in COLUNAS] or list(COLUNAS)


# --- o arquivo --------------------------------------------------------------------

_NS = "http://schemas.openxmlformats.org"
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_FIXOS = {
    "[Content_Types].xml": (
        f'<Types xmlns="{_NS}/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{TIPO}.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="'
        'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="'
        'application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>'
    ),
    "_rels/.rels": (
        f'<Relationships xmlns="{_NS}/package/2006/relationships"><Relationship Id="rId1" '
        f'Type="{_NS}/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    ),
    "xl/workbook.xml": (
        f'<workbook xmlns="{_NS}/spreadsheetml/2006/main" '
        f'xmlns:r="{_NS}/officeDocument/2006/relationships">'
        '<sheets><sheet name="Histórico" sheetId="1" r:id="rId1"/></sheets></workbook>'
    ),
    "xl/_rels/workbook.xml.rels": (
        f'<Relationships xmlns="{_NS}/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{_NS}/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_NS}/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/></Relationships>'
    ),
    # Estilos: 0 comum, 1 cabeçalho (negrito, fundo claro), 2 data e hora.
    "xl/styles.xml": (
        f'<styleSheet xmlns="{_NS}/spreadsheetml/2006/main">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy\\ hh:mm:ss"/></numFmts>'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid">'
        '<fgColor rgb="FFF1F5F9"/><bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
        '</cellStyleXfs><cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" '
        'applyFill="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
        "</cellStyles></styleSheet>"
    ),
}
# O que o XML não aceita (o Excel diria que o arquivo está com defeito).
_PROIBIDO = re.compile("[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]")
_MAIOR_TEXTO = 32_767  # o que cabe numa célula
_DIA_ZERO = datetime(1899, 12, 30)


class Planilha:
    """Escreve a planilha linha a linha, já comprimindo."""

    def __init__(self, titulos: Sequence[str], larguras: Sequence[int]) -> None:
        self._saida = BytesIO()
        self._zip = zipfile.ZipFile(self._saida, "w", zipfile.ZIP_DEFLATED)
        for nome, xml in _FIXOS.items():
            self._zip.writestr(nome, _XML + xml)
        self._folha = self._zip.open("xl/worksheets/sheet1.xml", "w", force_zip64=True)
        cols = "".join(
            f'<col min="{i}" max="{i}" width="{n}" customWidth="1"/>'
            for i, n in enumerate(larguras, 1)
        )
        self._folha.write(
            (
                f'{_XML}<worksheet xmlns="{_NS}/spreadsheetml/2006/main"><sheetViews>'
                '<sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
                'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                f"<cols>{cols}</cols><sheetData>"
            ).encode()
        )
        self._n = 0
        self.linhas([titulos], estilo=1)

    def linhas(self, linhas: Sequence[Sequence[str | datetime]], estilo: int = 0) -> None:
        partes: list[str] = []
        for linha in linhas:
            self._n += 1
            partes.append(f'<row r="{self._n}">')
            for coluna, v in zip("ABCD", linha, strict=False):
                if isinstance(v, datetime):
                    dias = (v - _DIA_ZERO).total_seconds() / 86_400
                    partes.append(f'<c r="{coluna}{self._n}" s="2"><v>{dias:.9f}</v></c>')
                    continue
                if not v:
                    continue  # célula vazia de verdade
                texto = escape(_PROIBIDO.sub("", v)[:_MAIOR_TEXTO])
                partes.append(
                    f'<c r="{coluna}{self._n}" s="{estilo}" t="inlineStr">'
                    f'<is><t xml:space="preserve">{texto}</t></is></c>'
                )
            partes.append("</row>")
        self._folha.write("".join(partes).encode())

    def fechar(self) -> bytes:
        self._folha.write(b"</sheetData></worksheet>")
        self._folha.close()
        self._zip.close()
        return self._saida.getvalue()


# --- as linhas --------------------------------------------------------------------


async def _itens_sem_nome(session: AsyncSession, lote) -> dict[int, str]:
    """O nome do item que não foi congelado no evento, como a lista da tela faz."""
    ids = [r.alteracao_id for r in lote if r.alteracao_id and not r.item and r.operacao != "X"]
    if not ids:
        return {}
    alteracoes = (await session.execute(select(A).where(A.id.in_(ids)))).scalars().all()
    fk_nomes = await leitura.nomes_de_fk(session, alteracoes)
    return {a.id: leitura.item(a, fk_nomes) for a in alteracoes}


def _linha(r, itens: dict[int, str], quais: Sequence[str]) -> list[str | datetime]:
    item = r.rotulo if r.operacao == "X" else r.item or itens.get(r.alteracao_id)
    valores = {
        "nome": nome_ou_traco(r.nome) if r.ator_id else (r.ator_nome or "Sistema"),
        "local": nomes.tela_de_hoje(r.tela) if r.tela else "",
        "acao": leitura.texto_da_acao(r, r.operacao, r.tabela, item),
        "horario": r.criado_em.astimezone(BRT).replace(tzinfo=None, microsecond=0),
    }
    return [valores[c] for c in quais]


async def gerar(session: AsyncSession, onde: list, quais: Sequence[str]) -> bytes:
    """O arquivo, com todas as linhas de `onde`, da mais nova para a mais antiga."""
    primeira = (
        select(A.id, A.operacao, A.tabela, A.rotulo, A.item)
        .where(A.req_id == E.req_id)
        .order_by(A.id)
        .limit(1)
        .lateral()
    )
    consulta = (
        select(
            E.criado_em, E.ator_id, E.ator_nome, E.tela, E.acao, E.status, E.n_alteracoes,
            E.itens_texto, User.name.label("nome"), primeira.c.id.label("alteracao_id"),
            primeira.c.operacao, primeira.c.tabela, primeira.c.rotulo, primeira.c.item,
        )
        .select_from(E)
        .outerjoin(User, User.id == E.ator_id)
        .outerjoin(primeira, true())
        .where(*onde)
        .order_by(E.criado_em.desc(), E.id.desc())
        .limit(MAIS_LINHAS)
        .execution_options(yield_per=LOTE)
    )
    planilha = Planilha([COLUNAS[c][0] for c in quais], [COLUNAS[c][1] for c in quais])
    resultado = await session.stream(consulta)
    async for lote in resultado.partitions():
        itens = await _itens_sem_nome(session, lote)

        def escrever(lote=lote, itens=itens) -> None:
            planilha.linhas([_linha(r, itens, quais) for r in lote])

        await asyncio.to_thread(escrever)
    return await asyncio.to_thread(planilha.fechar)
