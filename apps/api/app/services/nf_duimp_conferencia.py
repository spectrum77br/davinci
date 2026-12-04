"""M-277 (02/12/2026): conferência "hoje × depois" da DUIMP da nota — SÓ LEITURA.

Antes de ligar cada chave da DUIMP (config.py: NF_DUIMP_PRODUTO_PRIMEIRO,
NF_DUIMP_KIT_PELAS_PECAS e NF_DUIMP_SO_PRODUTO; services/nf_emissao_gerar.
duimp_com_origem), a equipe roda a carga de novo e esta conferência; só liga com
a lista vazia ou com o ok do dono nela. Um Excel em que as duas primeiras abas
têm todos os produtos ativos (simples e kits) e os da Importação:

  aba "Produto primeiro"  as três chaves desligadas × só a 1ª ligada;
  aba "Kit pelas peças"   as três chaves desligadas × as duas da M-277 ligadas.

Em cada uma, no alto, "N produtos conferidos · N iguais · N diferentes" e só
as linhas diferentes (o texto da DUIMP; a origem sozinha não conta), A–Z pelo
código: Código | Descrição | DUIMP de hoje | De onde vem hoje | DUIMP depois |
De onde vem depois (Produto, Kit, Peças, Importação, Segmento ou "—").

M-284 (02/12/2026): a aba "Kit pelas peças" já sai com a vírgula (o kit com as
DUIMPs das peças separadas por ", ", a igual uma vez só) e diz, no alto, quantos
kits mudam só por trocar " | " por ", ". A linha cujo texto "depois" não cabe na
observação da nota (nf_emissao_gerar.LIMITE_OBSERVACAO) sai em vermelho, e o
alto diz quantas são.

M-407 (03/12/2026): o que a chave "Só o produto" (M-406) mudaria na nota, ligada
ou não: a regra em vigor sem ela × com ela (as duas da M-277 como estão). Mais
três abas, e no alto da 1ª aba a regra em vigor (`frase_da_regra`):

  aba "Só o produto"  os códigos das duas abas acima, os dos pedidos em aberto ou na fila da NF e
                      todo código vendido nos últimos 60 dias, ativo ou não; só os que mudam, pelo
                      texto final da nota, letra por letra ("Some" num kit sem "+": a composição
                      dele ainda não foi lida do Bling, e a nota esperaria: nf.KIT_NAO_LIDO);
  aba "Pedidos"       a DUIMP da observação dos pedidos em aberto ou na fila da NF, só dos
                      faturadores com a DUIMP na observação: os que mudam ou passam do limite;
  aba "Segmento"      os códigos que ficam com o texto do segmento (a última reserva), mudem ou não.

Uma fonte que não dá para ler derruba a conferência inteira: nunca sai um Excel com parte dos
códigos. `conferir` devolve as abas (o alto e as linhas) sem montar o Excel.

O texto é o que a nota leva no faturador com a DUIMP ligada (observacao_duimp);
nos outros a nota sai sem DUIMP de qualquer jeito.

Quem usa: GET /api/nf-cadastro/duimp/conferencia.xlsx (só administrador) e o
comando scripts/nf_duimp_conferencia.py (dentro do container da api). Nada é
gravado: as duas leem em transação somente-leitura.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, NfFaturador
from app.services import nf_emissao_gerar as nf
from app.services import nf_falta_duimp_ncm as fila_nf
from app.services.rentabilidade_xlsx import _header
from app.services.vigia_etiquetas import _ROTULO_PLATAFORMA

_SCHEMA = get_settings().database_schema
_BRT = ZoneInfo("America/Sao_Paulo")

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

# As abas da M-407.
ABA_SO_PRODUTO, ABA_PEDIDOS, ABA_SEGMENTO = "Só o produto", "Pedidos", "Segmento"
COLUNAS_SO_PRODUTO = (
    "Código",
    "Descrição",
    "DUIMP hoje",
    "De onde vem hoje",
    "DUIMP só do produto",
    "De onde vem depois",
    "O que muda",
)
COLUNAS_PEDIDOS = (
    "Pedido",
    "Plataforma",
    "Conta",
    "DUIMP hoje",
    "DUIMP só do produto",
    "O que muda",
)
COLUNAS_SEGMENTO = ("Código", "Descrição", "Texto do segmento")
SOME, APARECE, OUTRO_TEXTO = "Some", "Aparece", "Outro texto"
PASSA_DO_LIMITE = "Passa do limite"
DIAS_VENDIDOS = 60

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

# M-407: os códigos vendidos desde o corte e os dos pedidos dados. Só fica de fora o que a nota não
# lê (`nf._ITENS_SQL`): o item excluído. A descrição é a da venda mais recente.
_VENDIDOS_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(btrim(item_codigo)))
        item_codigo    AS sku,
        item_descricao AS nome
    FROM "{_SCHEMA}".bling_orders
    WHERE (data >= :corte OR numero = ANY(:numeros))
      AND situacao IS DISTINCT FROM 'excluido'
      AND btrim(coalesce(item_codigo, '')) <> ''
    ORDER BY lower(btrim(item_codigo)), data DESC NULLS LAST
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
    def colunas(self) -> tuple[str, ...]:
        return COLUNAS

    @property
    def linhas(self) -> tuple[tuple[str, ...], ...]:
        return tuple(lin.valores() for lin in self.diferentes)

    @property
    def vermelhas(self) -> tuple[bool, ...]:
        """As `linhas` em vermelho no Excel."""
        return tuple(lin.passa_do_limite for lin in self.diferentes)

    @property
    def passam_do_limite(self) -> int:
        return sum(1 for lin in self.diferentes if lin.passa_do_limite)

    @property
    def resumo(self) -> str:
        partes = [_resumo(self.conferidos, len(self.diferentes), "produtos ")]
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


@dataclass(frozen=True)
class AbaSoProduto:
    """Uma das abas da M-407: o alto e as linhas, prontos."""

    titulo: str
    resumo: str
    colunas: tuple[str, ...]
    linhas: tuple[tuple[str, ...], ...]

    @property
    def vermelhas(self) -> tuple[bool, ...]:
        return (False,) * len(self.linhas)


def _milhar(n: int) -> str:
    """2797 → "2.797"."""
    return f"{n:,}".replace(",", ".")


def frase_da_regra() -> str:
    """A regra em vigor, lida da configuração do servidor (M-407, item 2)."""
    regra = nf.regra_duimp_em_vigor()
    if regra.so_produto:
        return "Regra em vigor: só o produto"
    if regra.produto_primeiro:
        return "Regra em vigor: produto primeiro"
    return "Regra em vigor: com a Importação"


_Codigos = dict[str, tuple[str, str]]  # chave (minúscula) → (código como está gravado, descrição)


async def _produtos(session: AsyncSession) -> tuple[_Codigos, _Codigos]:
    """Os produtos ativos do Estoque e os da Importação; e o Estoque inteiro, com os inativos. A
    descrição é a do Estoque (mesmo inativo); sem produto, o modelo da Importação."""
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
    return out, {r["chave"]: (r["sku"], (r["nome"] or "").strip() or VAZIO) for r in produtos}


async def _pedidos(session: AsyncSession) -> set[str]:
    """Os pedidos em aberto e os da fila da NF."""
    em_aberto = select(BlingOrder.numero).where(
        BlingOrder.situacao == fila_nf.SITUACAO_EM_ABERTO, BlingOrder.numero.is_not(None)
    )
    return set((await session.execute(em_aberto)).scalars()) | await fila_nf._na_fila(session)


async def _itens_com_duimp(session: AsyncSession, pedidos: set[str]) -> dict[str, list]:
    """Pedido → os itens dele, como a nota os lê; só os de faturador com a DUIMP na observação."""
    com_duimp = select(NfFaturador.id).where(NfFaturador.observacao_duimp)
    faturadores = set((await session.execute(com_duimp)).scalars())
    por_pedido: dict[str, list] = {}
    rows = await session.execute(nf._ITENS_SQL, {"numeros": sorted(pedidos)})
    for r in rows.mappings():
        por_pedido.setdefault(r["numero"], []).append(r)
    return {n: i for n, i in por_pedido.items() if nf._faturador_do_pedido(i) in faturadores}


async def _vendidos(session: AsyncSession, pedidos: set[str], estoque: _Codigos) -> _Codigos:
    """Os códigos dos `pedidos` e os vendidos nos últimos 60 dias (o dia é o de Brasília)."""
    dia = datetime.now(_BRT).date() - timedelta(days=DIAS_VENDIDOS)
    corte = datetime.combine(dia, time.min, _BRT)
    rows = await session.execute(_VENDIDOS_SQL, {"corte": corte, "numeros": sorted(pedidos)})
    out: _Codigos = {}
    for r in rows.mappings():
        sku = r["sku"].strip()
        chave = sku.lower()  # a chave da nota (nf._montar_pedidos)
        out[chave] = estoque.get(chave) or (sku, (r["nome"] or "").strip() or VAZIO)
    return out


async def conferir(session: AsyncSession) -> list[AbaConferencia | AbaSoProduto]:
    """As cinco abas. Só lê (o chamador abre a transação somente-leitura) e em lote: o número de
    consultas não cresce com a lista."""
    produtos, estoque = await _produtos(session)
    pedidos = await _pedidos(session)
    itens = await _itens_com_duimp(session, pedidos)
    codigos = {**await _vendidos(session, pedidos, estoque), **produtos}
    # Cada regra é lida uma vez só, para todos os códigos.
    sem_a_nova = replace(nf.regra_duimp_em_vigor(), so_produto=False)
    com_a_nova = replace(sem_a_nova, so_produto=True)
    textos = {
        regra: await nf.duimp_com_origem(session, set(codigos), regra)
        for regra in {nf.REGRA_DE_ANTES, *(r for _, r in ABAS), sem_a_nova, com_a_nova}
    }
    hoje, depois = (sem_a_nova, textos[sem_a_nova]), (com_a_nova, textos[com_a_nova])
    so_produto, segmento = _abas_so_produto(codigos, hoje, depois)
    return [*_abas_m277(produtos, textos), so_produto, _aba_pedidos(itens, hoje, depois), segmento]


def _abas_m277(produtos: _Codigos, textos: dict) -> list[AbaConferencia]:
    """As abas "Produto primeiro" e "Kit pelas peças": as três chaves desligadas × cada regra."""
    chaves = set(produtos)
    hoje = textos[nf.REGRA_DE_ANTES]
    abas: list[AbaConferencia] = []
    for titulo, regra in ABAS:
        depois = textos[regra]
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


# Uma regra e o que ela dá: código → (texto, de onde vem).
_Leitura = tuple[nf.RegraDuimp, dict[str, tuple[str, str]]]


def _o_que_muda(hoje: str, depois: str) -> str:
    if not depois:
        return SOME
    return OUTRO_TEXTO if hoje else APARECE


def _resumo(conferidos: int, diferentes: int, nome: str = "") -> str:
    return (
        f"{_milhar(conferidos)} {nome}conferidos · {_milhar(conferidos - diferentes)} iguais"
        f" · {_milhar(diferentes)} diferentes"
    )


def _abas_so_produto(
    codigos: _Codigos, hoje: _Leitura, depois: _Leitura
) -> tuple[AbaSoProduto, AbaSoProduto]:
    """As abas "Só o produto" e "Segmento"."""

    def final(chave: str, leitura: _Leitura) -> tuple[str, str]:
        regra, textos = leitura
        texto, origem = textos.get(chave, (None, VAZIO))
        return nf.juntar_itens([texto], regra) or "", origem  # o que a nota leva com um item só

    linhas: list[tuple[str, ...]] = []
    segmento: list[tuple[str, ...]] = []
    for chave in sorted(codigos, key=nf._ordem_natural):
        antes_t, antes_o = final(chave, hoje)
        novo_t, novo_o = final(chave, depois)
        if novo_o == nf.ORIGEM_SEGMENTO:
            segmento.append((*codigos[chave], novo_t))
        if antes_t != novo_t:
            linhas.append(
                (
                    *codigos[chave],
                    antes_t or VAZIO,
                    antes_o,
                    novo_t or VAZIO,
                    novo_o,
                    _o_que_muda(antes_t, novo_t),
                )
            )
    com_segmento = f"{_milhar(len(segmento))} com o texto do segmento"
    resumo = f"{_resumo(len(codigos), len(linhas))} · {com_segmento}"
    return (
        AbaSoProduto(ABA_SO_PRODUTO, resumo, COLUNAS_SO_PRODUTO, tuple(linhas)),
        AbaSoProduto(ABA_SEGMENTO, com_segmento, COLUNAS_SEGMENTO, tuple(segmento)),
    )


def _aba_pedidos(itens: dict[str, list], hoje: _Leitura, depois: _Leitura) -> AbaSoProduto:
    """A aba "Pedidos": a parte da DUIMP da observação de cada pedido, pela função da nota."""
    (regra_hoje, mapa_hoje), (regra_depois, mapa_depois) = hoje, depois
    textos_hoje = {s: t for s, (t, _) in mapa_hoje.items()}
    textos_depois = {s: t for s, (t, _) in mapa_depois.items()}

    def observacao(do_pedido: list, textos: dict, regra: nf.RegraDuimp) -> tuple[str, bool]:
        """(a DUIMP, a observação passa do limite da M-284?)"""
        pedido = do_pedido[0]["plataforma"], do_pedido[0]["numeroloja"]
        obs, fora = nf._observacao_no_limite(*pedido, textos, do_pedido, regra)
        sem_duimp = nf._observacao_pedido(*pedido, None) or ""  # o "Pedido N" do ML
        duimp = (obs or "").removeprefix(sem_duimp).strip()
        return duimp, fora > 0 or not nf._cabe_na_observacao(obs)

    linhas: list[tuple[str, ...]] = []
    diferentes = 0
    for numero in sorted(itens, key=nf._ordem_natural):
        antes, _ = observacao(itens[numero], textos_hoje, regra_hoje)
        novo, passa = observacao(itens[numero], textos_depois, regra_depois)
        diferentes += antes != novo
        if antes == novo and not passa:
            continue
        cab = itens[numero][0]
        plataforma = (cab["plataforma"] or "").strip()
        linhas.append(
            (
                numero,
                _ROTULO_PLATAFORMA.get(plataforma.lower(), plataforma) or VAZIO,
                (cab["conta"] or "").strip() or VAZIO,
                antes or VAZIO,
                novo or VAZIO,
                PASSA_DO_LIMITE if passa else _o_que_muda(antes, novo),
            )
        )
    resumo = _resumo(len(itens), diferentes, "pedidos ")
    return AbaSoProduto(ABA_PEDIDOS, resumo, COLUNAS_PEDIDOS, tuple(linhas))


def _so_separador(hoje: str, depois: str) -> bool:
    """M-284, item 9: o texto de depois é o de hoje com ", " no lugar de " | "
    (as mesmas DUIMPs, na mesma ordem)."""
    return depois == hoje.replace(nf.SEPARADOR_ITENS, nf.SEPARADOR_PECAS)


_LARGURAS = {"Código": 22, "Descrição": 48}
# A linha que não cabe na observação da nota (M-284): o "ruim" do Excel (fundo e letra vermelhos).
_PASSA_FUNDO = PatternFill(fill_type="solid", start_color="FFC7CE", end_color="FFC7CE")
_PASSA_LETRA = Font(color="9C0006")


def _largura(coluna: str) -> int:
    return 60 if coluna.startswith(("DUIMP", "Texto")) else _LARGURAS.get(coluna, 18)


def planilha(abas: list[AbaConferencia | AbaSoProduto]) -> BytesIO:
    """O Excel: em cada aba, o alto (na 1ª, antes, a regra em vigor), o cabeçalho e as linhas."""
    wb = Workbook()
    wb.remove(wb.active)
    for n, aba in enumerate(abas):
        ws = wb.create_sheet(aba.titulo)
        alto = [aba.resumo] if n else [frase_da_regra(), aba.resumo]
        for i, frase in enumerate(alto, start=1):
            ws.cell(i, 1, frase).font = Font(bold=True)
        _header(ws, len(alto) + 1, aba.colunas)
        linhas = zip(aba.linhas, aba.vermelhas, strict=True)
        for i, (linha, vermelha) in enumerate(linhas, start=len(alto) + 2):
            for j, valor in enumerate(linha, start=1):
                # Sempre texto: "=" não vira fórmula, e o caractere que o Excel recusa fica à vista.
                cel = ws.cell(i, j, ILLEGAL_CHARACTERS_RE.sub("\ufffd", valor))
                cel.data_type = "s"
                cel.alignment = Alignment(vertical="top", wrap_text=True)
                if vermelha:
                    cel.fill, cel.font = _PASSA_FUNDO, _PASSA_LETRA
        for j, coluna in enumerate(aba.colunas, start=1):
            ws.column_dimensions[get_column_letter(j)].width = _largura(coluna)
        ws.freeze_panes = f"A{len(alto) + 2}"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
