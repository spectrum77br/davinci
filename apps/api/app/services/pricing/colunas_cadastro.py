"""Colunas do cadastro na tela Vendas (M-528, 06/12/2026) — a parte do servidor.

Pedido do dono (05/12/2026): "Acrescentar em vendas as seguintes colunas: codigo (...), dimensões,
comprimento real, largura real, altura real, peso em quilos reais, certificado, modelo do
certificado, garantia em meses, centro de custo, categoria (...)". Aqui só o GET /api/pricing/grid
GANHA campos por linha (nada sai, nada muda de nome; preço, células e contas iguais); a tela, o
Layout e o Excel vêm à parte.

Por linha:
  • `codigos` — os códigos do sku da linha como estão guardados (`pecas_da_linha`: no Celular a
    base sem a tag, na Mala com o tamanho, no Eletro com a voltagem), A–Z com o número na ordem
    (`ordem_natural`: dg052 < dg115; b113.20 < b113.24).
  • Para cada código, pela chave do Produtos 2 (`base_valida`: o código sem a tag de envio):
      - Comprimento, Largura, Altura (cm) e Peso (kg) REAIS e a Categoria: os do cadastro do
        produto no ERP (length_cm, width_cm, height_cm, gross_weight_kg e a categoria — Celular,
        Mala, Mala Kit, Acessórios…, a mesma da lista do Produtos 2), lidos numa chamada só pela
        rede interna (GET /api/erp-local/vendas-cadastro, como a Movimentação). NUNCA as medidas
        de anúncio (produto_regras.*_anuncio_*). Os códigos do ERP de um mesmo produto (dg052.sp,
        dg052.ci) contam juntos, pela chave: vale o valor que mais aparece entre eles.
      - Certificado e Modelo do certificado: os do Produtos 2 (a lista, services/produto_regras:
        `certificado_do_produto` pela família do código e `modelo_do_produto`), com esta linha
        como a linha do produto.
      - Garantia (meses): a digitada no produto (M-525, `produto_regras.garantia_meses`, em
        `garantia_por_base`); produto sem ela: a da linha (`pricing_products.garantia_meses`).
        0 é 0.
      - Centro de custo: o escolhido no produto (`produto_regras.centro_custo_id`); em branco, o
        do departamento da linha (o herdado — o que a coluna do Produtos 2 mostra).
  • Cada campo vira {valor, divergente, diferentes} (`resumir`): todos os códigos com o mesmo
    valor → esse valor e divergente False; diferem ou algum não tem → o valor que mais aparece
    entre os que têm (empate: o do primeiro código), divergente True e `diferentes` = quem difere,
    pronto para a dica ("dg115: sem medida", "dg054: 0,45"). Nenhum com valor → None (a tela
    mostra "—").

Leitura: 1 chamada ao ERP + até 5 consultas por chamada, qualquer que seja o número de linhas
(as regras dos produtos, os centros de custo e as 3 das certificações), cada uma protegida: a que
falhar deixa os campos DELA vazios e vai para o registro, sem derrubar a grade. ERP fora:
`erp_lido` False (Dimensões e Categoria vazias por isso). Só leitura: nada é gravado.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import CentroCusto, ProdutoRegra
from app.services import produto_certificado as pc
from app.services.certificacao_produto import Ligacoes, carregar_ligacoes
from app.services.pricing.cadastro_linha import _ler
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.produto_composicao import ordem_natural
from app.services.produto_regras import base_valida

logger = structlog.get_logger()

ROTA_ERP = "/api/erp-local/vendas-cadastro"
ATOR_ERP = "davinci-api/vendas"  # cabeçalho HTTP: só ASCII
TIMEOUT_ERP = 8.0
# Os testes ligam aqui o próprio app do ERP (httpx.ASGITransport); em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None

# Campo da linha → campo do ERP (as medidas reais) e a categoria.
MEDIDAS_ERP = {
    "comprimento_cm": "length_cm",
    "largura_cm": "width_cm",
    "altura_cm": "height_cm",
    "peso_kg": "gross_weight_kg",
}
CATEGORIA_ERP = "categoria"

# O que a dica diz de um código sem o valor.
SEM = {
    "comprimento_cm": "sem medida",
    "largura_cm": "sem medida",
    "altura_cm": "sem medida",
    "peso_kg": "sem medida",
    "certificado": "sem certificado",
    "modelo_certificado": "sem modelo",
    "garantia": "sem prazo",
    "centro_custo": "sem centro de custo",
    "categoria": "sem categoria",
}
CAMPOS = tuple(SEM)


def numero_br(valor: Decimal, casas_min: int = 0) -> str:
    """Número no formato brasileiro, com até 3 casas (a precisão do cadastro) e pelo menos
    `casas_min`: 20 → "20"; 28,5 → "28,5"; peso (2 casas) 0,5 → "0,50", 2,53 → "2,53"."""
    inteiro, _, casas = f"{valor.quantize(Decimal('0.001')):f}".partition(".")
    casas = casas.rstrip("0").ljust(casas_min, "0")
    return inteiro + ("," + casas if casas else "")


def _texto_do_valor(campo: str, valor: Any) -> str:
    if isinstance(valor, Decimal):
        return numero_br(valor, 2 if campo == "peso_kg" else 0)
    return str(valor)


def garantia_do_codigo(da_linha: int | None, do_produto: int | None = None) -> int | None:
    """M-525 (Garantia digitada no produto): a do produto vence; sem ela (None), a da linha. 0 é 0
    (sem garantia); None = sem prazo."""
    return do_produto if do_produto is not None else da_linha


def _mais_comum[V](valores: Iterable[V | None]) -> V | None:
    """O valor que mais aparece entre os que existem (empate: o primeiro na ordem); None se
    nenhum existe."""
    com_valor = [v for v in valores if v is not None]
    if not com_valor:
        return None
    contagem = Counter(com_valor)
    maior = max(contagem.values())
    return next(v for v in com_valor if contagem[v] == maior)


@dataclass(frozen=True)
class CampoDaLinha:
    valor: Any = None
    divergente: bool = False
    diferentes: tuple[str, ...] = ()

    def como_dict(self) -> dict[str, Any]:
        valor = float(self.valor) if isinstance(self.valor, Decimal) else self.valor
        return {"valor": valor, "divergente": self.divergente, "diferentes": list(self.diferentes)}


def resumir(campo: str, por_codigo: Sequence[tuple[str, Any]]) -> CampoDaLinha:
    """A regra do pedido (itens 3 e 4) para um campo: `por_codigo` = (código, valor ou None), na
    ordem dos códigos da linha."""
    valor = _mais_comum(v for _, v in por_codigo)
    if valor is None:
        return CampoDaLinha()
    diferentes = tuple(
        f"{c}: {SEM[campo] if v is None else _texto_do_valor(campo, v)}"
        for c, v in por_codigo
        if v is None or v != valor
    )
    return CampoDaLinha(valor, bool(diferentes), diferentes)


@dataclass(frozen=True)
class ColunasDaLinha:
    codigos: tuple[str, ...]
    campos: Mapping[str, CampoDaLinha]

    def como_dict(self) -> dict[str, Any]:
        return {
            "codigos": list(self.codigos),
            **{c: self.campos[c].como_dict() for c in CAMPOS},
        }


def _medida(v: object) -> Decimal | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and d >= 0 else None


def _texto(v: object) -> str | None:
    return (v.strip() or None) if isinstance(v, str) else None


def cadastro_por_base(
    produtos: Iterable[Mapping[str, Any]], tags: Sequence[str], bases: set[str]
) -> dict[str, dict[str, Decimal | str | None]]:
    """{chave: {campo da linha: valor}} só das chaves pedidas, a partir da lista do ERP. Os
    códigos do ERP de uma mesma chave (as tags de envio) contam juntos: o valor que mais aparece
    entre os que têm, em ordem de código no empate."""
    por_base: dict[str, list[Mapping[str, Any]]] = {}
    for p in produtos:
        sku = p.get("sku") if isinstance(p, Mapping) else None
        base = base_valida(sku, tags) if isinstance(sku, str) else None
        if base is not None and base in bases:
            por_base.setdefault(base, []).append(p)
    out: dict[str, dict[str, Decimal | str | None]] = {}
    for base, itens in por_base.items():
        itens = sorted(itens, key=lambda p: ordem_natural(p["sku"]))
        campos: dict[str, Decimal | str | None] = {
            campo: _mais_comum(_medida(p.get(chave)) for p in itens)
            for campo, chave in MEDIDAS_ERP.items()
        }
        campos["categoria"] = _mais_comum(_texto(p.get(CATEGORIA_ERP)) for p in itens)
        out[base] = campos
    return out


async def ler_cadastro_do_erp() -> list[Mapping[str, Any]] | None:
    """A lista do ERP (GET /api/erp-local/vendas-cadastro), pela rede interna, como a
    Movimentação: o ERP confia em X-ERP-Actor/X-ERP-Role só porque o Caddy os apaga do navegador;
    aqui a API se apresenta como uma pessoa comum (papel "user"), que só lê. None = o ERP não
    respondeu ou respondeu algo que não dá para ler (vai para o registro)."""
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_ERP
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
        if r.status_code != 200:
            logger.warning("pricing_grid_cadastro_erp_resposta", status=r.status_code)
            return None
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("pricing_grid_cadastro_erp_fora", erro=type(e).__name__)
        return None
    produtos = dados.get("produtos") if isinstance(dados, dict) else None
    if not isinstance(produtos, list):
        logger.warning("pricing_grid_cadastro_erp_resposta", status=r.status_code, forma="lista")
        return None
    return produtos


@dataclass(frozen=True)
class LeitorColunas:
    """Lido UMA vez para a grade (`carregar_colunas`) e perguntado por linha (`linha`)."""

    tags: tuple[str, ...]
    # False = o ERP não respondeu: Dimensões e Categoria saem vazias por isso.
    erp_lido: bool = False
    # chave → {campo: valor} do cadastro do ERP (medidas em Decimal, categoria em texto).
    erp_por_base: Mapping[str, Mapping[str, Decimal | str | None]] = field(default_factory=dict)
    # chave → o nome do Centro de custo ESCOLHIDO no produto.
    centro_por_base: Mapping[str, str] = field(default_factory=dict)
    # chave → o Modelo digitado no produto (`produto_regras.modelo`).
    modelo_por_base: Mapping[str, str] = field(default_factory=dict)
    # raiz (departamento) → o nome do centro de custo dela (o herdado).
    centro_por_raiz: Mapping[UUID, str] = field(default_factory=dict)
    # None = as certificações não puderam ser lidas (Certificado e Modelo vazios).
    ligacoes: Ligacoes | None = None
    # M-525: chave → a Garantia (meses) digitada no produto. Vazio até ela existir.
    garantia_por_base: Mapping[str, int] = field(default_factory=dict)

    def linha(
        self,
        sku_linha: str | None,
        *,
        raiz_id: UUID | None,
        certificacao_id: UUID | None,
        modelo_linha: str | None,
        garantia_linha: int | None,
    ) -> ColunasDaLinha:
        codigos = tuple(sorted(pecas_da_linha(sku_linha), key=ordem_natural))
        herdado = self.centro_por_raiz.get(raiz_id) if raiz_id is not None else None
        por_campo: dict[str, list[tuple[str, Any]]] = {c: [] for c in CAMPOS}
        for codigo in codigos:
            base = base_valida(codigo, self.tags)
            erp = self.erp_por_base.get(base, {}) if base is not None else {}
            for campo in (*MEDIDAS_ERP, "categoria"):
                por_campo[campo].append((codigo, erp.get(campo)))
            cert = (
                pc.certificado_do_produto(codigo, certificacao_id, self.ligacoes).cert
                if self.ligacoes is not None
                else None
            )
            modelo = pc.modelo_do_produto(
                cert, self.modelo_por_base.get(base) if base else None, modelo_linha
            )
            por_campo["certificado"].append((codigo, (pc.tipo(cert) or None) if cert else None))
            por_campo["modelo_certificado"].append((codigo, modelo.valor))
            por_campo["garantia"].append(
                (
                    codigo,
                    garantia_do_codigo(
                        garantia_linha, self.garantia_por_base.get(base) if base else None
                    ),
                )
            )
            escolhido = self.centro_por_base.get(base) if base is not None else None
            por_campo["centro_custo"].append((codigo, escolhido or herdado))
        return ColunasDaLinha(codigos, {c: resumir(c, por_campo[c]) for c in CAMPOS})


async def _regras(
    session: AsyncSession, bases: Sequence[str]
) -> tuple[dict[str, UUID], dict[str, str], dict[str, int]]:
    """({chave: id do centro escolhido}, {chave: modelo digitado}, {chave: Garantia digitada no
    produto, M-525}) dos produtos com regra."""
    centros: dict[str, UUID] = {}
    modelos: dict[str, str] = {}
    garantias: dict[str, int] = {}
    for base, centro_id, modelo, garantia in (
        await session.execute(
            select(
                ProdutoRegra.sku_base,
                ProdutoRegra.centro_custo_id,
                ProdutoRegra.modelo,
                ProdutoRegra.garantia_meses,
            ).where(ProdutoRegra.sku_base.in_(bases))
        )
    ).tuples():
        if centro_id is not None:
            centros[base] = centro_id
        if modelo and modelo.strip():
            modelos[base] = modelo
        if garantia is not None:
            garantias[base] = int(garantia)
    return centros, modelos, garantias


async def _centros(session: AsyncSession) -> list[tuple[UUID, str, UUID | None]]:
    return list(
        (
            await session.execute(select(CentroCusto.id, CentroCusto.nome, CentroCusto.segment_id))
        ).tuples()
    )


async def carregar_colunas(
    session: AsyncSession,
    pecas: Iterable[str],
    *,
    tags: Sequence[str],
) -> LeitorColunas:
    """`pecas` = as peças da grade (`pecas_da_grade`); `tags` = as do leitor da Condição (não
    consulta de novo). Grade vazia: nada é lido."""
    tags = tuple(tags)
    pecas = list(pecas)
    if not pecas:
        return LeitorColunas(tags=tags, erp_lido=True)
    bases = sorted({b for p in pecas if (b := base_valida(p, tags)) is not None})
    produtos = await ler_cadastro_do_erp()
    erp_por_base = cadastro_por_base(produtos, tags, set(bases)) if produtos is not None else {}
    centro_ids: dict[str, UUID] = {}
    modelos: dict[str, str] = {}
    garantias: dict[str, int] = {}
    if bases:
        centro_ids, modelos, garantias = await _ler(
            session, "regras_dos_codigos", lambda: _regras(session, bases), ({}, {}, {})
        )
    centros = await _ler(session, "centros_de_custo", lambda: _centros(session), [])
    nome_do_centro = {cid: nome for cid, nome, _ in centros}
    ligacoes = await _ler(session, "certificacoes", lambda: carregar_ligacoes(session), None)
    return LeitorColunas(
        tags=tags,
        erp_lido=produtos is not None,
        erp_por_base=erp_por_base,
        centro_por_base={
            b: nome_do_centro[cid] for b, cid in centro_ids.items() if cid in nome_do_centro
        },
        modelo_por_base=modelos,
        garantia_por_base=garantias,
        centro_por_raiz={seg: nome for _, nome, seg in centros if seg is not None},
        ligacoes=ligacoes,
    )
