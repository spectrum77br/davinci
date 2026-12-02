"""M-277 (02/12/2026): conferência "hoje × depois" da DUIMP da nota — SÓ LEITURA.

Antes de ligar cada chave da DUIMP (config.py: NF_DUIMP_PRODUTO_PRIMEIRO e
NF_DUIMP_KIT_PELAS_PECAS; services/nf_emissao_gerar.duimp_com_origem), a equipe
roda a carga de novo e esta conferência; só liga com a lista vazia ou com o ok
do dono nela. Um Excel da regra em vigor × a nova, com todos os produtos
ativos (simples e kits) e os da Importação:

  aba "Produto primeiro"  a regra em vigor × só a 1ª chave ligada;
  aba "Kit pelas peças"   a regra em vigor × as duas ligadas.

Em cada aba, no alto, "N produtos conferidos · N iguais · N diferentes" e só
as linhas diferentes (o texto da DUIMP; a origem sozinha não conta), A–Z pelo
código: Código | Descrição | DUIMP de hoje | De onde vem hoje | DUIMP depois |
De onde vem depois (Produto, Kit, Peças, Importação, Segmento ou "—").

M-284 (02/12/2026): a aba "Kit pelas peças" já sai com a vírgula (o kit com as
DUIMPs das peças separadas por ", ", a igual uma vez só) e diz, no alto, quantos
kits mudam só por trocar " | " por ", ". A linha cujo texto "depois" não cabe na
observação da nota (nf_emissao_gerar.LIMITE_OBSERVACAO) sai em vermelho, e o
alto diz quantas são.

O texto é o que a nota leva no faturador com a DUIMP ligada (observacao_duimp);
nos outros a nota sai sem DUIMP de qualquer jeito.

Quem usa: GET /api/nf-cadastro/duimp/conferencia.xlsx (só administrador) e o
comando scripts/nf_duimp_conferencia.py (dentro do container da api). Nada é
gravado: as duas leem em transação somente-leitura.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import nf_emissao_gerar as nf
from app.services.rentabilidade_xlsx import _header

_SCHEMA = get_settings().database_schema

COLUNAS = (
    "Código",
    "Descrição",
    "DUIMP de hoje",
    "De onde vem hoje",
    "DUIMP depois",
    "De onde vem depois",
)
ABAS = (
    ("Produto primeiro", nf.REGRA_PRODUTO_PRIMEIRO),
    ("Kit pelas peças", nf.REGRA_KIT_PELAS_PECAS),
)
VAZIO = nf.SEM_ORIGEM  # "—"

# Produtos do Estoque: ativos = situação 'A' ou vazia (a regra de
# services/pricing/estoque_linha.produto_ativo). Um código por linha (o
# cadastro pode repetir o SKU): a grafia e o nome do mais recente, o ativo antes.
_PRODUTOS_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(btrim(sku)))
        lower(btrim(sku)) AS chave,
        btrim(sku)        AS sku,
        name              AS nome,
        upper(btrim(coalesce(situacao, ''))) IN ('', 'A') AS ativo
    FROM "{_SCHEMA}".products
    WHERE btrim(coalesce(sku, '')) <> ''
    ORDER BY lower(btrim(sku)),
             (upper(btrim(coalesce(situacao, ''))) IN ('', 'A')) DESC,
             updated_at DESC
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

_IMPORTACAO_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(btrim(sku)))
        lower(btrim(sku)) AS chave,
        btrim(sku)        AS sku,
        modelo_bling      AS nome
    FROM "{_SCHEMA}".import_products
    WHERE btrim(coalesce(sku, '')) <> ''
    ORDER BY lower(btrim(sku)), updated_at DESC
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


@dataclass(frozen=True)
class LinhaConferencia:
    codigo: str
    descricao: str
    hoje: str
    origem_hoje: str
    depois: str
    origem_depois: str
    # M-284, item 8: o texto "depois" sozinho já não cabe na observação da nota (a emissão
    # mandaria só as DUIMPs inteiras que cabem, com aviso). No Excel, a linha em vermelho.
    passa_do_limite: bool = False

    def valores(self) -> tuple[str, ...]:
        return (
            self.codigo,
            self.descricao,
            self.hoje,
            self.origem_hoje,
            self.depois,
            self.origem_depois,
        )


@dataclass(frozen=True)
class AbaConferencia:
    titulo: str
    conferidos: int
    iguais: int
    diferentes: tuple[LinhaConferencia, ...]
    # M-284, item 9 (só na aba "Kit pelas peças"; None nas outras): quantos kits mudam só por
    # trocar " | " por ", " (as mesmas DUIMPs, na mesma ordem).
    so_separador: int | None = None

    @property
    def passam_do_limite(self) -> int:
        return sum(1 for lin in self.diferentes if lin.passa_do_limite)

    @property
    def resumo(self) -> str:
        partes = [
            f"{_milhar(self.conferidos)} produtos conferidos · {_milhar(self.iguais)} iguais"
            f" · {_milhar(len(self.diferentes))} diferentes"
        ]
        if self.so_separador is not None:
            n = self.so_separador
            partes.append(
                f"{_milhar(n)} {'kit muda' if n == 1 else 'kits mudam'} só por trocar"
                ' " | " por ", "'
            )
        if n := self.passam_do_limite:
            partes.append(
                f"{_milhar(n)} não {'cabe' if n == 1 else 'cabem'} na observação da nota"
                f" ({_milhar(nf.LIMITE_OBSERVACAO)} letras), em vermelho"
            )
        return " · ".join(partes)


def _milhar(n: int) -> str:
    """2797 → "2.797"."""
    return f"{n:,}".replace(",", ".")


async def _produtos(session: AsyncSession) -> dict[str, tuple[str, str]]:
    """Chave (minúscula) → (código como está gravado, descrição): os produtos
    ativos do Estoque e os da Importação. A descrição é a do Estoque (mesmo
    inativo); sem produto, o modelo da Importação."""
    produtos = (await session.execute(_PRODUTOS_SQL)).mappings().all()
    importacao = (await session.execute(_IMPORTACAO_SQL)).mappings().all()
    do_estoque = {r["chave"]: r for r in produtos}
    out = {
        r["chave"]: (r["sku"], (r["nome"] or "").strip() or VAZIO) for r in produtos if r["ativo"]
    }
    for r in importacao:
        if r["chave"] in out:
            continue
        p = do_estoque.get(r["chave"])
        nome = (p["nome"] if p is not None else None) or r["nome"]
        out[r["chave"]] = (
            p["sku"] if p is not None else r["sku"],
            (nome or "").strip() or VAZIO,
        )
    return out


async def conferir(session: AsyncSession) -> list[AbaConferencia]:
    """As duas abas. Só lê (o chamador abre a transação somente-leitura)."""
    produtos = await _produtos(session)
    chaves = set(produtos)
    hoje = await nf.duimp_com_origem(session, chaves, nf.regra_duimp_em_vigor())
    abas: list[AbaConferencia] = []
    for titulo, regra in ABAS:
        depois = await nf.duimp_com_origem(session, chaves, regra)
        diferentes: list[LinhaConferencia] = []
        so_separador = 0
        for chave in sorted(chaves, key=nf._ordem_natural):
            antes_t, antes_o = hoje.get(chave, (None, VAZIO))
            novo_t, novo_o = depois.get(chave, (None, VAZIO))
            if antes_t == novo_t:
                continue
            if antes_t and novo_t and _so_separador(antes_t, novo_t):
                so_separador += 1
            codigo, descricao = produtos[chave]
            diferentes.append(
                LinhaConferencia(
                    codigo=codigo,
                    descricao=descricao,
                    hoje=str(antes_t or VAZIO),
                    origem_hoje=antes_o,
                    depois=str(novo_t or VAZIO),
                    origem_depois=novo_o,
                    passa_do_limite=not nf._cabe_na_observacao(novo_t),
                )
            )
        abas.append(
            AbaConferencia(
                titulo=titulo,
                conferidos=len(chaves),
                iguais=len(chaves) - len(diferentes),
                diferentes=tuple(diferentes),
                so_separador=so_separador if regra.pelas_pecas else None,
            )
        )
    return abas


def _so_separador(hoje: str, depois: str) -> bool:
    """M-284, item 9: o texto de depois é o de hoje com ", " no lugar de " | "
    (as mesmas DUIMPs, na mesma ordem)."""
    return depois == hoje.replace(nf.SEPARADOR_ITENS, nf.SEPARADOR_PECAS)


_LARGURAS = (22, 48, 60, 18, 60, 18)
# A linha que não cabe na observação da nota (M-284): o "ruim" do Excel (fundo e letra vermelhos).
_PASSA_FUNDO = PatternFill(fill_type="solid", start_color="FFC7CE", end_color="FFC7CE")
_PASSA_LETRA = Font(color="9C0006")


def planilha(abas: list[AbaConferencia]) -> BytesIO:
    """O Excel: uma aba por chave, o resumo na 1ª linha, o cabeçalho na 2ª."""
    wb = Workbook()
    wb.remove(wb.active)
    for aba in abas:
        ws = wb.create_sheet(aba.titulo)
        ws.cell(1, 1, aba.resumo).font = Font(bold=True)
        _header(ws, 2, COLUNAS)
        for i, linha in enumerate(aba.diferentes, start=3):
            for j, valor in enumerate(linha.valores(), start=1):
                cel = ws.cell(i, j, valor)
                cel.alignment = Alignment(vertical="top", wrap_text=True)
                if linha.passa_do_limite:
                    cel.fill, cel.font = _PASSA_FUNDO, _PASSA_LETRA
        for j, largura in enumerate(_LARGURAS, start=1):
            ws.column_dimensions[chr(ord("A") + j - 1)].width = largura
        ws.freeze_panes = "A3"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
