"""Estoque (antigo Produtos 2) › aba Movimentação (M-253, dono 02/12/2026) — o servidor.

"Cada tag vai poder ver apenas a sua movimentação": entrada (quem inseriu, data e hora) e saída
(todos os pedidos) por produto e período, só produtos simples.

De onde vem cada coisa:
  * Os produtos: os simples ativos do Controle de Estoque (as mesmas cláusulas do GET
    /api/estoque/produtos, routers/estoque.py), menos os que o ERP diz que são serviço.
  * Nome, categoria e situação: os do ERP, como a lista Produtos mostra; Cor, Produto modelo,
    Condição e os dados da China: os do cadastro do DaVinci (os mesmos de POST
    /api/produto-regras/lista, sem pedir a permissão da Tabela de Preços).
  * Entrada e saída: os lançamentos FÍSICOS do ERP (o espelho do Bling), nos dias de Brasília;
    fora a reserva (físico 0) e o "saldo e reserva de abertura" (05/11). O banco do ERP é outro:
    o servidor pergunta ao serviço `erp` pela rede interna (settings.erp_interno_url, como
    services/produto_cadastros.py), em rotas só de leitura (erp_local/movement_report.py).
    Uma pergunta para a lista inteira (mais uma para os pedidos, M-380), nunca uma por produto.
  * Saldo (físico) e reserva: os de agora do Controle de Estoque (products.stock + reserva).
  * Conferido: a marca mais nova do período em stock_checks (aba Estoque), com a mesma regra de
    quem vê do Controle de Estoque; basta um dia.
  * Número, tag de envio e Condição (M-379): o número é o código sem a tag de Cadastros › Tag de
    envio (erp_local/numero.py); a tag de envio é a coluna de tag em que o código aparece na aba
    Produtos (a regra de erp_local/static/product-number.js, aqui no servidor); a Condição é a
    do cadastro. Sem os cadastros: número = o código, sem tag e sem Condição.
  * Pedidos enviados (M-380): os números de pedido, sem repetir, das saídas do código no período
    (os mesmos que /saidas mostra em "pedido"; kit: em cada peça), numa terceira rota só de
    leitura do ERP, uma para todos os códigos. Saída manual, transferência e "Ajuste automático"
    não entram. O dia de cada pedido (o do lançamento da saída, em Brasília) fica no servidor.
  * Pedidos conferidos (M-381): dos enviados, os que saíram num dia com a marca de Conferido do
    código feita no próprio dia (em Brasília); marca feita depois não conta. Servem para pagar o
    estoque de terceiros.
  * Aba Conferência (M-633): os mesmos pedidos conferidos, por dia e por armazém (a tag de envio
    do código), cada pedido uma vez por armazém, no primeiro dia em que valeu (`conferencia`).
  * O detalhe de um produto: cada venda é uma linha por pedido (hora em que saiu, quem vazio);
    entrada/saída manual (E3/S7, M-252) e transferência (T12, M-245) ligadas pelo espelho
    trazem a hora, o nome e a observação delas; o resto do lançamento é "Ajuste automático".
    A soma é sempre a da lista.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local.numero import numero as numero_do_codigo
from app.models import (
    EstoqueTransferencia,
    Product,
    ProdutoCadastro,
    ProdutoRegra,
    ProdutoRegraCondicao,
    User,
    UserRole,
)
from app.models.stock_check import StockCheck
from app.services import produto_composicao as pcomp
from app.services import produto_modelo_mala as pmm
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.produto_regras import base_valida
from app.services.produto_tag_envio import tag_de_envio, tag_gravada, tags_gravadas
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio
from app.services.sku_tags import sql_clause_for_tag

logger = structlog.get_logger()

BRT = ZoneInfo("America/Sao_Paulo")

# Ligada em 03/12/2026 com o ok do Eduardo ("258 ok"). Em True: só administrador (403 admin_only). A
# cerca por tag já vale por baixo: com isto em False, quem tem stock_tags vê só as suas.
# M-258: é a ÚNICA chave do acesso por tag — o portão da tela (/api/erp-gate/authorize-tela), a
# chave `erp_movimentacao` do /api/auth/me (menu e página) e estas leituras leem daqui
# (services/erp_acesso.so_movimentacao). Ligar = trocar para False, junto com o Caddy.
SO_ADMINISTRADOR = False

PERIODO_INVALIDO = "Período inválido."
ERP_FORA = "Não foi possível ler a movimentação."
NAO_ENCONTRADO = "Produto não encontrado."
AJUSTE = "Ajuste automático"

ATOR_ERP = "davinci-api/movimentacao"  # cabeçalho HTTP: só ASCII
TIMEOUT_ERP = 25.0
ROTA_LISTA = "/api/erp-local/movimentacao"
ROTA_LANCAMENTOS = "/api/erp-local/movimentacao/lancamentos"
ROTA_PEDIDOS = "/api/erp-local/movimentacao/pedidos"  # M-380

# Origem de cada ligação no espelho (erp_local/bling_mirror.py).
VENDA, TRANSFERENCIA, MANUAIS = "envio", "transferencia", ("entrada", "saida")

_DIA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Os testes ligam aqui o próprio app do ERP (httpx.ASGITransport); em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class ErpForaError(Exception):
    """O ERP não respondeu, ou respondeu algo que não dá para ler: a tela recebe 503, nunca 0."""


def periodo(de: str | None, ate: str | None) -> tuple[date, date] | None:
    """(de, ate) ou None: vazio, data que não existe, fora de AAAA-MM-DD ou invertido."""
    dias = []
    for valor in (de, ate):
        texto = (valor or "").strip()
        if not _DIA.match(texto):
            return None
        try:
            dias.append(date.fromisoformat(texto))
        except ValueError:
            return None
    if dias[0] > dias[1]:
        return None
    return dias[0], dias[1]


async def ler_erp(rota: str, params: dict[str, str]) -> dict:
    """GET numa rota só de leitura do ERP, pela rede interna. Como services/produto_cadastros.py:
    o ERP confia em X-ERP-Actor/X-ERP-Role só porque o Caddy os apaga do navegador; aqui a API
    se apresenta como uma pessoa comum (papel "user"), que só lê."""
    url = get_settings().erp_interno_url.rstrip("/") + rota
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.get(
                url, params=params, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"}
            )
        if r.status_code != 200:
            logger.warning("estoque_movimentacao.erp_resposta", rota=rota, status=r.status_code)
            raise ErpForaError
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("estoque_movimentacao.erp_fora", rota=rota, erro=type(e).__name__)
        raise ErpForaError from None
    if not isinstance(dados, dict):
        raise ErpForaError
    return dados


def _dec(v: Any) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        raise ErpForaError from None
    if not d.is_finite():
        raise ErpForaError
    return d


def _num(d: Decimal) -> int | float:
    """Número da resposta: inteiro quando é inteiro (o normal), senão decimal."""
    return int(d) if d == d.to_integral_value() else float(d)


def _iso(momento: datetime) -> str:
    """Hora ISO com fuso, no de Brasília."""
    return momento.astimezone(BRT).isoformat(timespec="seconds")


def _momento(v: Any) -> datetime | None:
    try:
        m = datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None
    return m.astimezone(UTC) if m.tzinfo else None


# ------------------------------------------------------------------ título limpo (a Descrição)
# Porte de erp_local/static/product-title.js (tituloLimpo), a Descrição da lista Produtos: a do
# p2TituloOf com as colunas Cor e Produto modelo à vista e sem Condição (o nome sem a cor e sem o
# que os dados da China já guardam no parêntese do fornecedor). As regras estão comentadas lá.

# M-462: o AVULSO do fim sai sempre; estas, só com a condição marcada.
_TITULO_CONDICOES = {"salvado": ("SALVADO", "AVARIADO")}
_TITULO_COR_APELIDOS = {"azul tiffany": ("tiffany",), "burgundy": ("bordo",)}
_TITULO_COND_FIM = re.compile(r"\s+(AVULSO|SALVADO|AVARIADO)$", re.IGNORECASE)
_TITULO_PAREN_FIM = re.compile(r"\s*\([^()]*\)$")


def titulo_norm(v: Any) -> str:
    texto = unicodedata.normalize("NFD", "" if v is None else str(v))
    texto = "".join(c for c in texto if not 0x300 <= ord(c) <= 0x36F)
    return re.sub(r"\s+", " ", texto.lower()).strip()


def _chave(v: Any) -> str:
    return re.sub(r"[\s-]+", "", titulo_norm(v))


def _paren_china(paren: str, china: dict) -> str | None:
    modelo, cor = _chave(china.get("modelo")), _chave(china.get("cor"))
    fornecedor = _chave(china.get("fornecedor"))
    partes = [x.strip() for x in paren[1:-1].split(" - ")]
    fica = [True] * len(partes)
    sigla = _chave(partes[0])
    tem_sigla = len(sigla) > 1 and fornecedor.startswith(sigla)
    tirou = False
    for campo, com_sigla in ((modelo, tem_sigla), (cor, False)):
        if not campo:
            continue
        for n, x in enumerate(partes):
            if fica[n] and (
                _chave(x) == campo or (com_sigla and n > 0 and sigla + _chave(x) == campo)
            ):
                fica[n] = False
                tirou = True
                break
    if not tirou:
        return None
    if fica[0] and tem_sigla:
        fica[0] = False
    sobra = [x for n, x in enumerate(partes) if fica[n]]
    return f"({' - '.join(sobra)})" if sobra else ""


def _mesma_cor(texto: str, cor: str) -> bool:
    a, b = titulo_norm(texto).split(" "), titulo_norm(cor).split(" ")
    return (
        bool(b[0])
        and len(a) == len(b)
        and all(
            w == b[i]
            or (len(w) > 1 and w.endswith("a") and b[i].endswith("o") and w[:-1] == b[i][:-1])
            for i, w in enumerate(a)
        )
    )


def _titulo_limpo_base(
    nome: Any, cor_nome: Any = None, condicoes: list[str] | None = None, china: Any = None
) -> str:
    """A regra de antes da M-515 (tituloLimpoBase)."""
    original = "" if nome is None else str(nome)
    cor = titulo_norm(cor_nome)
    marcadas = {titulo_norm(c) for c in condicoes or []}
    tira = {"AVULSO", *(w for k, ws in _TITULO_CONDICOES.items() if k in marcadas for w in ws)}
    com_china = isinstance(china, dict) and bool(
        _chave(china.get("modelo")) or _chave(china.get("cor"))
    )
    t = re.sub(r"\s+", " ", original).strip()
    tirou_cor = tirou_condicao = tirou_china = paren = False
    fim: list[str] = []
    while True:
        m = _TITULO_COND_FIM.search(t)
        if m:
            if m.group(1).upper() in tira:
                tirou_condicao = True
            else:
                fim.insert(0, m.group(1))
            t = t[: m.start()]
            continue
        m = None if paren else _TITULO_PAREN_FIM.search(t)
        if m:
            paren = True
            texto = m.group(0).strip()
            sem = _paren_china(texto, china) if com_china else None
            if sem is not None:
                tirou_china = True
                texto = sem
            if texto:
                fim.insert(0, texto)
            t = t[: m.start()]
            continue
        break
    if cor:
        mais = t.find(" + ")
        principal, resto = (t, "") if mais < 0 else (t[:mais], t[mais:])
        traco = principal.rfind(" - ")
        sem_cor: str | None = None
        cores = [cor, *_TITULO_COR_APELIDOS.get(cor, ())]
        if traco >= 0:
            if any(_mesma_cor(principal[traco + 3 :], c) for c in cores):
                sem_cor = principal[:traco]
        else:
            palavras = principal.split(" ")
            for c in cores:
                n = len(c.split(" "))
                if len(palavras) > n and _mesma_cor(" ".join(palavras[-n:]), c):
                    sem_cor = re.sub(r"[\s-]+$", "", " ".join(palavras[:-n]))
                    break
        if sem_cor is not None and sem_cor.strip():
            t = sem_cor.rstrip() + resto
            tirou_cor = True
    if (not tirou_cor and not tirou_condicao and not tirou_china) or not t.strip():
        return original
    return " ".join([t.strip(), *fim])


# M-515 (06/12/2026): a regra da mala, só no Centro de custo Mala (os passos 0–4 estão comentados no
# product-title.js). `produto` = {"modelo": o Produto modelo, "centro": o Centro de custo que vale,
# "composto": é kit}. Os padrões são os do JS ([0-9] e \Z no lugar de \d e $, que aqui pegam mais).
_MALA_CARACTERISTICAS = ("premium", "trava tripla", "trava dupla", "duplo")
_MALA_DT = re.compile(r"\([^()]*\)|(^|\s)dt(?=\s|\Z)", re.IGNORECASE)
_MALA_TAMANHO_FIM = re.compile(r"\s+tamanho\s+([0-9]+(?:\.[0-9]+)*)\s*\Z", re.IGNORECASE)
_MALA_PECAS = re.compile(r"\([^()]*\)|[^\s()]+")
_MALA_KIT = re.compile(r"^Mala(\s+tamanho\s+[0-9]+(?:\.[0-9]+)+)(?=\s|\Z)", re.IGNORECASE)


def _da_mala(produto: Any) -> bool:
    return isinstance(produto, dict) and titulo_norm(produto.get("centro")) == "mala"


def _mala_antes(nome: str) -> str:
    """Passo 0: sem o "dt" solto (fora de parêntese) e sem o "tamanho N" repetido no fim."""
    t = _MALA_DT.sub(lambda m: m.group(0) if m.group(0).startswith("(") else m.group(1), nome)
    m = _MALA_TAMANHO_FIM.search(t)
    if m and re.search(
        r"(^|\s)tamanho\s+" + re.escape(m.group(1)) + r"(?=\s|\Z)", t[: m.start()], re.IGNORECASE
    ):
        return t[: m.start()]
    return t


def _mala_depois(texto: str, produto: dict) -> str:
    """Passos 1 a 4, sobre a Descrição de hoje."""
    palavras = {w for w in titulo_norm(produto.get("modelo")).split(" ") if w}

    def peca(m: re.Match) -> str:
        x = m.group(0)
        if not x.startswith("("):
            return "" if titulo_norm(x) in palavras else x
        fica = [
            p.strip()
            for p in x[1:-1].split(" - ")
            if titulo_norm(p.strip()) in _MALA_CARACTERISTICAS
        ]
        return f"({' - '.join(fica)})" if fica else ""

    t = re.sub(r"\s+", " ", _MALA_PECAS.sub(peca, texto)).strip()
    return _MALA_KIT.sub(r"Kit Malas\1", t) if produto.get("composto") else t


def titulo_limpo(
    nome: Any,
    cor_nome: Any = None,
    condicoes: list[str] | None = None,
    china: Any = None,
    produto: Any = None,
) -> str:
    """tituloLimpo(nome, corNome, condicoesNomes, china, produto).texto."""
    hoje = _titulo_limpo_base(nome, cor_nome, condicoes, china)
    if not _da_mala(produto):
        return hoje
    original = "" if nome is None else str(nome)
    antes = _mala_antes(original)
    base = hoje if antes == original else _titulo_limpo_base(antes, cor_nome, condicoes, china)
    return _mala_depois(base, produto) or hoje


# ------------------------------------------------------------------ cerca e produtos


def tags_do_usuario(user: User) -> list[str] | None:
    """A cerca do Controle de Estoque, sem parâmetro de tag: None = administrador (tudo); senão
    as stock_tags dele (sem nenhuma: 403 no_stock_tag)."""
    from app.routers.estoque import _resolve_tags

    return _resolve_tags(user, None)


def _onde_produtos(tags: list[str] | None) -> list:
    """As cláusulas do GET /api/estoque/produtos (simples ativos, sem "+", sem os números de
    caixa), com a cerca por tag; sem o filtro com/sem estoque."""
    from app.routers.estoque import _active_simple_product_clauses, _baseline_sku_exclusions

    onde = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        onde.append(or_(*[sql_clause_for_tag(Product.sku, t) for t in tags]))
    return onde


def _no_erp(sku: str, erp: dict[str, dict], minusculos: dict[str, list[str]]) -> dict | None:
    """O produto como o ERP o guarda: o mesmo código, ou o único que só muda nas maiúsculas
    (a mesma regra de erp_local/movement_report.code)."""
    if sku in erp:
        return erp[sku]
    achados = minusculos.get(sku.lower(), [])
    return erp[achados[0]] if len(achados) == 1 else None


@dataclass
class Cadastro:
    cor: str | None
    produto_modelo: str | None
    condicoes: list[str]
    china: dict | None
    # M-515: o Centro de custo que vale no produto (o escolhido; vazio, o herdado); None = não lido.
    centro: str | None = None
    # M-643: o Produto modelo fabricante digitado no cadastro (M-250, o mesmo da lista Produtos);
    # vazio = "". Só para a busca: não entra na Descrição.
    produto_modelo_fabricante: str = ""

    def produto(self, composto: bool) -> dict:
        """O 5º argumento de `titulo_limpo` (a regra da mala, só no centro Mala)."""
        return {"modelo": self.produto_modelo, "centro": self.centro, "composto": composto}


async def _cadastros(session: AsyncSession, skus: list[str]) -> tuple[dict[str, Cadastro], list]:
    """Cor, Produto modelo, Condições e dados da China de cada código, como a lista Produtos os
    recebe de POST /api/produto-regras/lista — uma consulta para a lista inteira por tabela."""
    tags = await tags_de_envio(session)
    bases = {sku: b for sku in skus if (b := base_valida(sku, tags))}
    unicas = sorted(set(bases.values()))
    regras: dict[str, ProdutoRegra] = {}
    marcadas: dict[str, list[str]] = {}
    nomes: dict[Any, str] = {}
    if unicas:
        regras = {
            r.sku_base: r
            for r in (
                await session.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base.in_(unicas)))
            ).scalars()
        }
        cor_ids = sorted({r.cor_id for r in regras.values() if r.cor_id}, key=str)
        if cor_ids:
            nomes = dict(
                (
                    await session.execute(
                        select(ProdutoCadastro.id, ProdutoCadastro.nome).where(
                            ProdutoCadastro.id.in_(cor_ids)
                        )
                    )
                ).all()
            )
        lidas: dict[str, list[str]] = {}
        for b, nome in (
            await session.execute(
                select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
                .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
                .where(ProdutoRegraCondicao.sku_base.in_(unicas))
            )
        ).all():
            lidas.setdefault(b, []).append(nome)
        marcadas = {b: sorted(v, key=ordem_nome) for b, v in lidas.items()}
    catalogo = await pcomp.carregar(session, tags)
    china = await pmm.carregar_china(session)
    centros = await _centros(session, skus)
    out: dict[str, Cadastro] = {}
    for sku in skus:
        base = bases.get(sku)
        regra = regras.get(base) if base else None
        modelo = (
            catalogo.modelos.get(regra.produto_modelo_id)
            if regra is not None and regra.produto_modelo_id is not None
            else None
        )
        out[sku] = Cadastro(
            cor=nomes.get(regra.cor_id) if regra is not None and regra.cor_id else None,
            produto_modelo=((modelo.nome or "").strip() or None) if modelo is not None else None,
            condicoes=marcadas.get(base, []) if base else [],
            china=china.do_produto(sku).out(),
            centro=centros.get(sku.strip()),
            # M-643: da mesma regra já lida acima (nenhuma consulta a mais).
            produto_modelo_fabricante=(
                (regra.produto_modelo_fabricante or "").strip() if regra is not None else ""
            ),
        )
    return out, tags


async def _centros(session: AsyncSession, skus: list[str]) -> dict[str, str | None]:
    """M-515: o Centro de custo de cada código, pela conta única da Importação (o escolhido;
    vazio, o herdado da linha da Tabela de Preços ou da categoria), numa leitura só. Com erro: {}
    — a Descrição fica a de hoje (sem a regra da mala), nada cai."""
    from app.services.importacao_estoque import centros_de_custo

    try:
        async with session.begin_nested():
            return await centros_de_custo(session, skus)
    except Exception as e:  # noqa: BLE001 — sem o centro, a Descrição é a de antes
        logger.warning("estoque_movimentacao.centro_falhou", erro=type(e).__name__)
        return {}


# ------------------------------------------------------------------ número e tag de envio (M-379)
# Porte de numeroLer e numeroAgrupar de erp_local/static/product-number.js (a função única da aba
# Produtos). A aba não usa aquela função porque ela depende de leituras que a Movimentação não faz
# (cadastros e produtos do ERP); a regra é a mesma. O número é o de erp_local/numero.py (os casos
# de erp_local_tests/numero_casos.json).

TAG_PADRAO = ".cd"  # NUMERO_TAG_PADRAO: mala e eletro sem tag no código
_FIM_FORA = re.compile(r".(\.[a-z]{2})\Z")  # fim fora do cadastro (ponto e duas letras: .us)
_CATEGORIA_PADRAO = re.compile(r"(?:mala|eletro)", re.IGNORECASE | re.ASCII)


def tag_do_codigo(
    sku: str | None,
    categoria: Any,
    tags: list[str],
    gravadas: Mapping[str, str] | None = None,
) -> tuple[str | None, bool]:
    """numeroLer: (tag, escrita). A tag de Cadastros que TODAS as peças têm no fim (escrita); sem
    ela, a Tag de envio do cadastro do produto (`gravadas`, M-463); sem tag nenhuma e sem fim fora
    do cadastro (como .us), mala ou eletro (a categoria começa por Mala ou Eletro) vão para ".cd",
    se ele está no cadastro; o resto (tags diferentes entre as peças, celular sem tag, fim fora do
    cadastro): None, só no Total."""
    lista = [t for t in tags if t and "+" not in t]
    pecas: list[tuple[str, str]] = []
    for parte in str(sku or "").lower().split("+"):
        peca = parte.strip()
        tag = tag_do_sku(peca, lista) or ""
        fim = None if tag else _FIM_FORA.search(peca)
        pecas.append((tag, fim.group(1) if fim else ""))
    escrita = pecas[0][0] if all(t == pecas[0][0] for t, _ in pecas) else ""
    if escrita:
        return escrita, True
    gravada = tag_gravada(sku, lista, gravadas or {})
    if gravada:
        return gravada, False
    padrao = (
        not any(t for t, _ in pecas)
        and not any(f for _, f in pecas)
        and _CATEGORIA_PADRAO.match(str(categoria or "").strip()) is not None
        and TAG_PADRAO in lista
    )
    return (TAG_PADRAO if padrao else None), False


def tags_no_numero(codigos: list[tuple[str, str | None, bool]]) -> list[str | None]:
    """numeroAgrupar: (número, tag, escrita) de cada linha, na ordem da lista → a tag em que cada
    uma aparece. Dois códigos do mesmo número na mesma tag: fica o que traz a tag escrita; empate,
    o 1º da lista; o outro fica None (só no Total)."""
    dono: dict[tuple[str, str], int] = {}
    for i, (numero, tag, escrita) in enumerate(codigos):
        if tag is None:
            continue
        j = dono.get((numero, tag))
        if j is None or (escrita and not codigos[j][2]):
            dono[(numero, tag)] = i
    ficam = set(dono.values())
    return [tag if i in ficam else None for i, (_, tag, _) in enumerate(codigos)]


def _dia_de_brasilia(momento: datetime) -> date:
    return momento.astimezone(BRT).date()


async def _conferidos(
    session: AsyncSession, user: User, skus: list[str], de: date, ate: date
) -> dict[str, tuple[str | None, datetime, set[date]]]:
    """A marca de conferido mais nova do período por código (aba Estoque): {sku: (quem, quando,
    dias)}. Quem vê as de todos (administrador ou controle_estoque_see_all) vê a de qualquer
    pessoa; os outros, só as suas (a regra de routers/estoque.py).
    M-381 (03/12/2026): dias = os que têm marca feita no próprio dia, por qualquer das pessoas que
    quem pede vê: a linha da marca nasceu ou foi mexida por último nele, em Brasília (a hora exata
    da 1ª marca não fica guardada)."""
    from app.routers.estoque import _user_sees_all_checks

    if not skus:
        return {}
    onde = [
        StockCheck.section == "estoque",
        StockCheck.reference_date >= de,
        StockCheck.reference_date <= ate,
        StockCheck.conferido.is_(True),
        StockCheck.reference_id.in_(skus),
    ]
    if not _user_sees_all_checks(user):
        onde.append(StockCheck.user_id == user.id)
    linhas = (
        await session.execute(
            select(
                StockCheck.reference_id,
                StockCheck.reference_date,
                StockCheck.created_at,
                StockCheck.updated_at,
                User.name,
                User.email,
            )
            .join(User, User.id == StockCheck.user_id)
            .where(and_(*onde))
            .order_by(StockCheck.reference_id, StockCheck.updated_at.desc())
        )
    ).all()
    out: dict[str, tuple[str | None, datetime, set[date]]] = {}
    for r in linhas:
        if r.reference_id not in out:  # a 1ª linha de cada código é a marca mais nova
            quem = (r.name or "").strip() or r.email or None
            out[r.reference_id] = (quem, r.updated_at, set())
        if r.reference_date in (_dia_de_brasilia(r.created_at), _dia_de_brasilia(r.updated_at)):
            out[r.reference_id][2].add(r.reference_date)
    return out


def _dia_do_erp(v: Any) -> date:
    texto = v if isinstance(v, str) else ""
    if not _DIA.match(texto):
        raise ErpForaError
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise ErpForaError from None


async def pedidos_enviados(de: date, ate: date) -> dict[str, dict[str, list[date]]]:
    """M-380: os pedidos das saídas de cada código no período, numa leitura só do ERP (para
    todos os códigos): {código do ERP: {pedido: [dias]}}, os pedidos na ordem do ERP (o
    lançamento mais antigo primeiro), sem repetir. O dia é o do lançamento da saída em Brasília
    (o que põe a peça na Saída do dia), nunca o shipped_at do pedido; fica aqui no servidor.
    Resposta que não dá para ler: ErpForaError (503), nunca pedidos zerados."""
    dados = await ler_erp(ROTA_PEDIDOS, {"de": de.isoformat(), "ate": ate.isoformat()})
    produtos = dados.get("produtos")
    if not isinstance(produtos, list):
        raise ErpForaError
    out: dict[str, dict[str, list[date]]] = {}
    for item in produtos:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("sku"), str)
            or not isinstance(item.get("pedidos"), list)
        ):
            raise ErpForaError
        pedidos = out.setdefault(item["sku"], {})
        for pedido in item["pedidos"]:
            if (
                not isinstance(pedido, dict)
                or not isinstance(pedido.get("numero"), str)
                or not pedido["numero"]
                or not isinstance(pedido.get("dias"), list)
            ):
                raise ErpForaError
            dias = pedidos.setdefault(pedido["numero"], [])
            for valor in pedido["dias"]:
                dia = _dia_do_erp(valor)
                if dia not in dias:
                    dias.append(dia)
            dias.sort()
    return out


async def _produtos_e_pedidos(
    session: AsyncSession, tags: list[str] | None, de: date, ate: date
) -> tuple[list[tuple[Any, dict | None]], dict[str, dict[str, list[date]]]]:
    """Os produtos da lista de quem pede, cada um com a sua linha do ERP (ou None), menos os que
    o ERP diz que são serviço, em ordem de código; e os pedidos das saídas (M-380). A mesma
    leitura da Movimentação e da Conferência (M-633). ERP fora: ErpForaError."""
    produtos = (
        await session.execute(
            select(Product.sku, Product.name, Product.stock, Product.reserved_stock)
            .where(and_(*_onde_produtos(tags)))
            .order_by(Product.sku)
        )
    ).all()
    # As somas e (M-380) os pedidos das saídas: duas leituras do ERP ao mesmo tempo, cada uma para
    # todos os códigos. Qualquer uma que falhe: 503, nunca zero.
    dados, pedidos_erp = await asyncio.gather(
        ler_erp(ROTA_LISTA, {"de": de.isoformat(), "ate": ate.isoformat()}),
        pedidos_enviados(de, ate),
        return_exceptions=True,
    )
    if isinstance(dados, BaseException):
        raise dados
    if isinstance(pedidos_erp, BaseException):
        raise pedidos_erp
    linhas_erp = dados.get("produtos")
    if not isinstance(linhas_erp, list):
        raise ErpForaError
    erp: dict[str, dict] = {}
    minusculos: dict[str, list[str]] = {}
    for item in linhas_erp:
        if not isinstance(item, dict) or not isinstance(item.get("sku"), str):
            raise ErpForaError
        erp[item["sku"]] = item
        minusculos.setdefault(item["sku"].lower(), []).append(item["sku"])

    escolhidos = []
    for p in produtos:
        if not p.sku:
            continue
        no_erp = _no_erp(p.sku, erp, minusculos)
        if no_erp is not None and no_erp.get("tipo") == "service":
            continue  # serviço não tem estoque (kind do ERP)
        escolhidos.append((p, no_erp))
    return escolhidos, pedidos_erp


async def lista(
    session: AsyncSession, user: User, de: date, ate: date
) -> tuple[list[dict], list[str]]:
    """(linhas, tags_envio). Uma linha por produto (mesmo sem movimento), só os campos do pedido
    (vazio null, número 0), em ordem de código. tags_envio: as de Cadastros › Tag de envio, A–Z;
    quem só vê algumas tags recebe só as tag_envio das suas linhas; sem os cadastros, []."""
    tags = tags_do_usuario(user)
    escolhidos, pedidos_erp = await _produtos_e_pedidos(session, tags, de, ate)
    skus = [p.sku for p, _ in escolhidos]

    cadastros: dict[str, Cadastro] = {}
    tags_envio: list[str] = []
    gravadas: dict[str, str] = {}
    lidos = False
    try:
        async with session.begin_nested():
            cadastros, tags_envio = await _cadastros(session, skus)
            gravadas = await tags_gravadas(session)  # M-463
        lidos = True
    except Exception as e:  # noqa: BLE001 — sem o cadastro, a Descrição é o nome (em dúvida)
        logger.warning("estoque_movimentacao.cadastro_falhou", erro=type(e).__name__)
        cadastros, tags_envio = {}, []
    conferidos = await _conferidos(session, user, skus, de, ate)

    # M-379: número e tag de envio de cada linha (sem os cadastros: o código, sem tag). Dois
    # códigos do mesmo número na mesma tag: olha só as linhas desta resposta (sem kits: a lista
    # não tem código com "+").
    leituras: list[tuple[str, str | None, bool]] = []
    for p, no_erp in escolhidos:
        if not lidos:
            leituras.append((p.sku, None, False))
            continue
        tag, escrita = tag_do_codigo(p.sku, (no_erp or {}).get("categoria"), tags_envio, gravadas)
        leituras.append((numero_do_codigo(p.sku, tags_envio), tag, escrita))
    na_tag = tags_no_numero(leituras)
    if not lidos:
        tags_resposta: list[str] = []
    elif tags is None:
        tags_resposta = sorted({t for t in tags_envio if t and "+" not in t})
    else:
        tags_resposta = sorted({t for t in na_tag if t})

    out: list[dict] = []
    for (p, no_erp), (numero, _, _), tag_envio in zip(escolhidos, leituras, na_tag, strict=True):
        nome = (no_erp or {}).get("nome") or p.name or None
        c = cadastros.get(p.sku)
        # p2TituloOf com Cor e Produto modelo à vista, sem Condição; em dúvida, só sem o AVULSO.
        # M-515: com o Produto modelo e o Centro de custo (a regra da mala); kit = o tipo do ERP.
        composto = (no_erp or {}).get("tipo") == "kit"
        descricao = titulo_limpo(
            nome,
            c.cor if c else None,
            [],
            c.china if c else None,
            c.produto(composto) if c else None,
        )
        marca = conferidos.get(p.sku)
        reserva = int(p.reserved_stock or 0)
        # M-380: pelo código como o ERP o guarda (o mesmo das somas); sem ele, nenhum.
        pedidos = pedidos_erp.get(no_erp["sku"], {}) if no_erp else {}
        # M-381: a marca é pelo código do DaVinci (p.sku); o pedido vale se saiu num dia conferido.
        dias_conferidos: set[date] = marca[2] if marca else set()
        out.append(
            {
                "sku": p.sku,
                "numero": numero,
                "tag_envio": tag_envio,
                "nome": nome,
                "produto_modelo": c.produto_modelo if c else None,
                "cor": c.cor if c else None,
                # M-643: para a busca da tela (vazio = ""); a Descrição não muda.
                "produto_modelo_fabricante": c.produto_modelo_fabricante if c else "",
                "condicao": ", ".join(c.condicoes) if c and c.condicoes else None,
                "categoria": (no_erp or {}).get("categoria") or None,
                # M-626: o Centro de custo da Descrição (M-515, `_centros`); sem ele, null.
                "centro_custo": (c.centro or None) if c else None,
                "situacao": (no_erp or {}).get("situacao") or "Ativo",
                "tag": tag_de_envio(p.sku, tags_envio, gravadas) if c else None,
                "descricao": descricao or None,
                "entrada": _num(_dec(no_erp.get("entrada", 0))) if no_erp else 0,
                "saida": _num(_dec(no_erp.get("saida", 0))) if no_erp else 0,
                "saldo": int(p.stock or 0) + reserva,
                "reserva": reserva,
                "pedidos_enviados": list(pedidos),
                "pedidos_conferidos": [
                    n for n, dias in pedidos.items() if not dias_conferidos.isdisjoint(dias)
                ],
                "conferido": marca is not None,
                "conferido_por": marca[0] if marca else None,
                "conferido_em": _iso(marca[1]) if marca else None,
            }
        )
    return out, tags_resposta


# ------------------------------------------------------------------ aba Conferência (M-633)
# Pedido do dono (07/12/2026): uma tabela como a do Excel — os dias nas linhas, os armazéns (as tags
# de envio) nas colunas e, em cada casa, os pedidos conferidos no dia. Sem regra nova: os mesmos
# produtos, pedidos e marcas da Movimentação (`_produtos_e_pedidos`, `_conferidos`); o armazém é a
# tag do código (`tag_do_codigo`, direto, sem a regra dos dois códigos do mesmo número).


def _centro_chave(nome: Any) -> str:
    """O Centro de custo para comparar (sem espaços em volta, sem maiúsculas)."""
    return str(nome or "").strip().casefold()


def _ordem_pedido(numero: str) -> tuple[int, str]:
    """Os números de pedido em ordem de número (os mais curtos antes: 9999 vem antes de 10000)."""
    return len(numero), numero


async def conferencia(
    session: AsyncSession, user: User, de: date, ate: date, centros_pedidos: list[str]
) -> dict[str, Any]:
    """{de, ate, tags, centros, dias: [{data, pedidos: {tag: [números]}}]}, todos os dias do
    período (sem pedidos: listas vazias).
      * Conferido: o pedido saiu (lançamento da venda, dia de Brasília) num dia em que o código tem
        marca de Conferido feita no próprio dia — a regra de "pedidos_conferidos" da lista, com a
        mesma cerca das marcas (quem não vê as de todos conta só as suas).
      * Armazém: a tag do código (`tag_do_codigo`); pedido com itens em dois armazéns conta em
        cada um, no mesmo armazém uma vez só, no PRIMEIRO dia em que valeu (a soma da coluna é o
        total sem repetir). Código sem tag, ou com tag fora de `tags`, fica de fora.
      * tags: administrador, as de Cadastros › Tag de envio (A–Z, mesmo zeradas); os outros, as
        dos códigos que vê. centros: os Centros de custo (`_centros`) dos códigos que a pessoa vê,
        A–Z, sem o filtro (o menu não encolhe); `centros_pedidos` vazio = todos.
    ERP fora: ErpForaError (503), nunca zero."""
    tags = tags_do_usuario(user)
    escolhidos, pedidos_erp = await _produtos_e_pedidos(session, tags, de, ate)
    skus = [p.sku for p, _ in escolhidos]
    tags_envio = await tags_de_envio(session)
    gravadas = await tags_gravadas(session)  # M-463
    centros = await _centros(session, skus)
    conferidos = await _conferidos(session, user, skus, de, ate)

    tag_de: dict[str, str] = {}
    for p, no_erp in escolhidos:
        tag, _ = tag_do_codigo(p.sku, (no_erp or {}).get("categoria"), tags_envio, gravadas)
        if tag:
            tag_de[p.sku] = tag
    if tags is None:
        colunas = sorted({t for t in tags_envio if t and "+" not in t})
    else:
        colunas = sorted(set(tag_de.values()))
    centros_lista = sorted(
        {c.strip() for c in (centros.get(s.strip()) for s in skus) if c and c.strip()},
        key=ordem_nome,
    )
    filtro = {_centro_chave(c) for c in centros_pedidos if _centro_chave(c)}

    # (armazém, pedido) → o primeiro dia do período em que ele valeu ali.
    primeiro: dict[tuple[str, str], date] = {}
    for p, no_erp in escolhidos:
        tag = tag_de.get(p.sku)
        marca = conferidos.get(p.sku)
        if tag is None or tag not in colunas or marca is None or no_erp is None:
            continue
        if filtro and _centro_chave(centros.get(p.sku.strip())) not in filtro:
            continue
        for numero, dias in pedidos_erp.get(no_erp["sku"], {}).items():
            valem = [d for d in dias if d in marca[2] and de <= d <= ate]
            if not valem:
                continue
            chave = (tag, numero)
            dia = min(valem)
            if chave not in primeiro or dia < primeiro[chave]:
                primeiro[chave] = dia

    por_dia: dict[date, dict[str, list[str]]] = {
        de + timedelta(days=n): {t: [] for t in colunas} for n in range((ate - de).days + 1)
    }
    for (tag, numero), dia in primeiro.items():
        por_dia[dia][tag].append(numero)
    for casas in por_dia.values():
        for numeros in casas.values():
            numeros.sort(key=_ordem_pedido)
    return {
        "de": de.isoformat(),
        "ate": ate.isoformat(),
        "tags": colunas,
        "centros": centros_lista,
        "dias": [{"data": dia.isoformat(), "pedidos": casas} for dia, casas in por_dia.items()],
    }


# ------------------------------------------------------------------ detalhe de um produto


class ForaDaListaError(Exception):
    """O código não está na lista de quem pede (exista ou não)."""


async def _produto_da_lista(session: AsyncSession, tags: list[str] | None, sku: str) -> str:
    """O código como o Controle de Estoque o guarda, se ele está na lista de quem pede."""
    texto = (sku or "").strip()
    if not texto or len(texto) > 120:
        raise ForaDaListaError
    achados = (
        (
            await session.execute(
                select(Product.sku).where(
                    and_(*_onde_produtos(tags), func.lower(Product.sku) == texto.lower())
                )
            )
        )
        .scalars()
        .all()
    )
    if texto in achados:
        return texto
    if len(achados) == 1:
        return achados[0]
    raise ForaDaListaError


async def _nomes_das_transferencias(session: AsyncSession, numeros: set[int]) -> dict[int, str]:
    if not numeros:
        return {}
    return {
        n: nome
        for n, nome in (
            await session.execute(
                select(EstoqueTransferencia.numero, EstoqueTransferencia.criado_por_nome).where(
                    EstoqueTransferencia.numero.in_(sorted(numeros))
                )
            )
        ).all()
        if nome
    }


async def lancamentos(
    session: AsyncSession, user: User, sku: str, de: date, ate: date, sinal: int
) -> list[dict]:
    """As entradas (sinal 1) ou as saídas (-1) de um produto no período, mais nova primeiro:
    [{data_hora, quem, quantidade, observacao}] (+ pedido nas saídas). Levanta ForaDaListaError."""
    tags = tags_do_usuario(user)
    codigo = await _produto_da_lista(session, tags, sku)
    dados = await ler_erp(
        ROTA_LANCAMENTOS, {"sku": codigo, "de": de.isoformat(), "ate": ate.isoformat()}
    )
    postados = dados.get("lancamentos")
    if not isinstance(postados, list):
        raise ErpForaError
    if dados.get("tipo") == "service":
        raise ForaDaListaError

    linhas: list[dict] = []
    vendas: dict[str, dict] = {}
    transferencias: list[tuple[dict, int]] = []
    for lanc in postados:
        if not isinstance(lanc, dict):
            raise ErpForaError
        fisico = _dec(lanc.get("fisico"))
        criado = _momento(lanc.get("criado_em"))
        if criado is None:
            raise ErpForaError
        if (fisico > 0) != (sinal > 0):
            continue
        total, usado = abs(fisico), Decimal(0)
        for v in lanc.get("vinculos") or []:
            if not isinstance(v, dict):
                raise ErpForaError
            origem = v.get("origem")
            if origem not in (VENDA, TRANSFERENCIA, *MANUAIS):
                continue  # o que não se sabe explicar fica no "Ajuste automático"
            qtd = _dec(v.get("quantidade"))
            usado += qtd
            hora = _momento(v.get("hora")) or criado
            if origem == VENDA:
                pedido = str(v.get("numero") or "")
                venda = vendas.setdefault(
                    pedido, {"momento": hora, "quantidade": Decimal(0), "pedido": pedido}
                )
                venda["quantidade"] += qtd
                venda["momento"] = max(venda["momento"], hora)
                continue
            linha = {
                "momento": hora,
                "quem": (v.get("quem") or "").strip() or None,
                "quantidade": qtd,
                "observacao": (v.get("observacao") or "").strip() or None,
            }
            linhas.append(linha)
            numero = str(v.get("numero") or "")
            if origem == TRANSFERENCIA and numero[1:].isdigit():
                transferencias.append((linha, int(numero[1:])))
        resto = total - usado
        if resto > 0:
            linhas.append(
                {"momento": criado, "quem": None, "quantidade": resto, "observacao": AJUSTE}
            )

    # Transferência ligada (M-245): o nome de quem a lançou (T12: da transferência 12).
    nomes = await _nomes_das_transferencias(session, {n for _, n in transferencias})
    for linha, numero in transferencias:
        linha["quem"] = nomes.get(numero)

    for venda in vendas.values():
        linhas.append(
            {
                "momento": venda["momento"],
                "quem": None,
                "quantidade": venda["quantidade"],
                "observacao": None,
                "pedido": venda["pedido"] or None,
            }
        )
    linhas.sort(key=lambda linha: linha["momento"], reverse=True)
    out = []
    for linha in linhas:
        item = {
            "data_hora": _iso(linha["momento"]),
            "quem": linha["quem"],
            "quantidade": _num(linha["quantidade"]),
            "observacao": linha["observacao"],
        }
        if sinal < 0:
            item["pedido"] = linha.get("pedido")
        out.append(item)
    return out


def admin(user: User) -> bool:
    return user.role == UserRole.ADMIN
