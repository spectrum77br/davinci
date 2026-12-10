"""Pedidos › subaba Manutenção (M-694 + M-703, Prévia 130 Parte B, aprovada em 09/12/2026).

A lista dos lançamentos da Devolução com condição Manutenção (`devolutions`), uma linha por
lançamento, com o técnico ou já de volta: a peça com o técnico
(`devolucao_painel.manutencao_pendente`) ou já finalizada (o destino escolhido, Novo / Usado /
Sucata). Sem o corte de 92 dias da subaba Pedidos. Técnico, Serviço e Valor são gravados no MESMO
lançamento (`tecnico`, `servico`, `custo_manutencao`): os mesmos campos da Devolução e do
Reembolso. Mudou de condição na Devolução, sai da lista.

Aqui ficam as contas da lista, sem rota (routers/pedido_manutencao.py):

* O cadastro de Técnico e o de Serviço (Cadastros › Pedidos, P-683 / Prévia 129) AINDA NÃO
  EXISTEM: `tecnicos_do_cadastro` e `servicos_do_cadastro` são o ÚNICO lugar que os lê e devolvem
  a lista vazia. Quando o cadastro existir, é só ligar aqui: a tela e a gravação já leem daqui.
* Código e Custo pelo Estoque (`codigo_e_custo`, PURA). A fonte de "ativo no Estoque" e do custo
  é o cadastro do ERP (Estoque › Produtos) pela MESMA leitura do acerto da Vendas (M-526) e da
  Importação: o CSV de produtos do ERP (services/pricing/linhas_do_cadastro_leitura:
  `buscar_produtos_do_erp` e `ler_produtos_csv`), com a Situação e o Custo ("Custo inicial" = o
  cost_price, o que a coluna Custo do Estoque mostra). Uma leitura por lista, nunca uma por código.
    a) código ativo no Estoque: o código como está e o custo dele × quantidade;
    b) inativo (ou sem cadastro), e o código sem a tag de envio ativo: o código sem a tag (dica
       "dg023 (no pedido: dg023.ra)") e o custo dele × quantidade;
    c) nenhum ativo: o código sem a tag e o `custo_produto` gravado no lançamento, como está.
  a e b nunca usam o custo_produto. Sem a leitura do Estoque: o código do lançamento e o Custo "—"
  com o motivo na dica (nunca um número velho ou o da Devolução no lugar).
* O centro de custo da peça, para o Serviço (só os serviços dele): o do cadastro do produto (M-515,
  importacao_estoque.centros_de_custo); sem cadastro, pelo começo do código (dg/z/a Celular,
  b Mala, uaf Eletro); sem centro, todos os serviços.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.produto_tag_envio import tag_de_envio
from app.services.sku_tag_envio import tag_do_sku

logger = structlog.get_logger(__name__)

CONDICAO_MANUTENCAO = "Manutenção"
# A leitura do Estoque inteiro (o CSV do ERP) não segura a lista mais que isto.
TIMEOUT_ESTOQUE = 15.0
# O Valor do conserto: o que cabe num número da tela (99.999.999,99).
VALOR_MAX = 99_999_999.99
NOME_MAX = 120
SEM_ESTOQUE = "Não foi possível ler o Estoque agora."
DICA_ATIVO = "Custo do produto no Estoque"
_CENTAVO = Decimal("0.01")
# Sem o cadastro do produto: o centro pelo começo do código (a regra da Prévia 130).
_CENTRO_PELO_COMECO = (
    ("uaf", "Eletro"),
    ("dg", "Celular"),
    ("z", "Celular"),
    ("a", "Celular"),
    ("b", "Mala"),
)


# --------------------------------------------------------------- os cadastros (P-683, não feitos)


@dataclass(frozen=True)
class ServicoDoCadastro:
    nome: str
    centro: str | None = None  # None = vale para todo centro de custo


async def tecnicos_do_cadastro(session: AsyncSession) -> list[str]:
    """Os nomes do cadastro de Técnico (Cadastros › Pedidos › Técnico, P-683), A–Z. O cadastro
    ainda não existe: lista vazia (a tela mostra "Nenhum técnico cadastrado ainda…"). O ÚNICO
    lugar que o lê: a lista e a gravação (que só aceita nome daqui ou o que já está escrito)."""
    del session
    return []


async def servicos_do_cadastro(session: AsyncSession) -> list[ServicoDoCadastro]:
    """Os serviços do cadastro de Serviço (P-683), cada um com o centro de custo dele, A–Z. O
    cadastro ainda não existe: lista vazia. O ÚNICO lugar que o lê."""
    del session
    return []


def servicos_do_centro(servicos: Iterable[ServicoDoCadastro], centro: str | None) -> list[str]:
    """Os nomes que valem para a peça: os do centro dela (e os sem centro); sem centro, todos."""
    alvo = (centro or "").strip().casefold()

    def vale(s: ServicoDoCadastro) -> bool:
        dele = (s.centro or "").strip().casefold()
        return not alvo or not dele or dele == alvo

    return sorted({s.nome for s in servicos if vale(s)}, key=str.casefold)


def centro_pelo_codigo(sku: str | None) -> str | None:
    s = (sku or "").strip().lower()
    for comeco, centro in _CENTRO_PELO_COMECO:
        if s.startswith(comeco):
            return centro
    return None


async def centros_das_pecas(session: AsyncSession, skus: Iterable[str]) -> dict[str, str | None]:
    """{código: centro de custo}: o do cadastro do produto; sem ele, pelo começo do código. A
    leitura do cadastro que falhar não derruba a lista (fica a regra do começo do código)."""
    codigos = sorted({(s or "").strip() for s in skus if (s or "").strip()})
    do_cadastro: Mapping[str, str | None] = {}
    if codigos:
        try:
            from app.services.importacao_estoque import centros_de_custo

            async with session.begin_nested():
                do_cadastro = await centros_de_custo(session, codigos)
        except Exception as e:  # noqa: BLE001 — sem o cadastro, a regra do começo do código
            logger.warning("pedido_manutencao.centros_falhou", erro=type(e).__name__)
    return {c: (do_cadastro.get(c) or centro_pelo_codigo(c)) for c in codigos}


# --------------------------------------------------------------- o Estoque (cadastro do ERP)


@dataclass(frozen=True)
class NoEstoque:
    ativo: bool
    excluido: bool
    custo: Decimal | None
    # M-695: o nome (a Descrição do cadastro) e o código como está no Estoque, para a janela
    # "Finalizar manutenção" (services/manutencao_finalizar).
    nome: str | None = None
    sku: str | None = None


def _ordem(p: NoEstoque) -> int:
    return 0 if p.ativo else 2 if p.excluido else 1


def indice_do_estoque(produtos: Iterable[Any]) -> dict[str, NoEstoque]:
    """PURA. {código minúsculo: NoEstoque} dos produtos do CSV do ERP (`ProdutoErp`). Código em
    mais de um registro: vale o ativo; senão o inativo; o excluído por último."""
    out: dict[str, NoEstoque] = {}
    for p in produtos:
        chave = str(p.sku or "").strip().lower()
        if not chave:
            continue
        novo = NoEstoque(
            ativo=p.ativo,
            excluido=p.excluido,
            custo=p.custo,
            nome=(p.nome or "").strip() or None,
            sku=str(p.sku).strip(),
        )
        velho = out.get(chave)
        if velho is None or _ordem(novo) < _ordem(velho):
            out[chave] = novo
    return out


async def ler_estoque() -> dict[str, NoEstoque] | None:
    """O cadastro do ERP numa leitura (o CSV de produtos). None = não deu para ler (fora do ar,
    lento demais, CSV sem as colunas): a lista mostra o Custo "—" com o motivo."""
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    try:
        texto = await asyncio.wait_for(leitura.buscar_produtos_do_erp(), TIMEOUT_ESTOQUE)
        return indice_do_estoque(leitura.ler_produtos_csv(texto))
    except Exception as e:  # noqa: BLE001 — sem o Estoque: o Custo fica "—" com o motivo
        logger.warning("pedido_manutencao.estoque_falhou", erro=type(e).__name__, msg=str(e)[:200])
        return None


@dataclass(frozen=True)
class CodigoCusto:
    codigo: str | None
    codigo_dica: str | None
    custo: float | None
    custo_dica: str | None
    caso: str  # "ativo" | "sem_tag" | "devolucao" | "sem_leitura"


def brl(valor: Decimal | float) -> str:
    """1234.5 → "1.234,50"."""
    q = Decimal(str(valor)).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
    inteiro, centavos = f"{abs(q):.2f}".split(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{'-' if q < 0 else ''}{grupos},{centavos}"


def _vezes(unitario: Decimal | None, quantidade: int) -> float | None:
    if unitario is None:
        return None
    return float((Decimal(unitario) * quantidade).quantize(_CENTAVO, rounding=ROUND_HALF_UP))


def codigo_e_custo(
    sku: str | None,
    quantidade: int | None,
    custo_produto: float | None,
    estoque: Mapping[str, NoEstoque] | None,
    tags: Sequence[str],
    gravadas: Mapping[str, str],
) -> CodigoCusto:
    """PURA. O Código e o Custo da linha (ver o começo do arquivo). `tags`: a lista Tag de envio
    de Cadastros; `gravadas`: a Tag de envio escolhida no cadastro dos códigos sem tag
    (produto_tag_envio.tags_gravadas), o "armazém" do código sem a tag."""
    codigo = (sku or "").strip()
    qtd = max(1, int(quantidade or 1))
    gravado = None if custo_produto is None else round(float(custo_produto), 2)
    if not codigo:
        dica = "Sem código no lançamento: custo gravado na Devolução"
        return CodigoCusto(None, None, gravado, dica, "devolucao")
    if estoque is None:
        return CodigoCusto(codigo, None, None, SEM_ESTOQUE, "sem_leitura")

    def com_unidades(dica: str, unitario: Decimal | None) -> str:
        if qtd == 1 or unitario is None:
            return dica
        return f"{dica} · {qtd} unidades de {brl(unitario)}"

    p = estoque.get(codigo.lower())
    if p is not None and p.ativo:
        custo = _vezes(p.custo, qtd)
        return CodigoCusto(codigo, None, custo, com_unidades(DICA_ATIVO, p.custo), "ativo")
    tag = tag_do_sku(codigo, list(tags))
    sem = codigo[: -len(tag)] if tag else codigo
    dica_codigo = f"{sem} (no pedido: {codigo})" if tag else None
    if tag:
        q = estoque.get(sem.lower())
        if q is not None and q.ativo:
            armazem = tag_de_envio(sem, list(tags), gravadas)
            dica = f"{codigo} não existe mais: trocado pelo código sem a tag" + (
                f" (custo do armazém {armazem})" if armazem else ""
            )
            custo = _vezes(q.custo, qtd)
            return CodigoCusto(sem, dica_codigo, custo, com_unidades(dica, q.custo), "sem_tag")
    if p is not None and not p.excluido:
        motivo = "está inativo no Estoque"
    else:
        motivo = "não tem cadastro no Estoque"
    dica = f"{codigo} {motivo}: custo gravado na Devolução"
    return CodigoCusto(sem, dica_codigo, gravado, dica, "devolucao")


# --------------------------------------------------------------- o Valor e os nomes gravados


def nome_gravado(valor: str | None) -> str | None:
    """O nome como vai para o lançamento: sem espaços em volta; vazio = None ("—")."""
    t = (valor or "").strip()
    return t or None


def valor_gravado(valor: float | None) -> float | None:
    """O Valor do conserto como vai para o `custo_manutencao`: em centavos; None apaga."""
    if valor is None:
        return None
    return float(Decimal(str(valor)).quantize(_CENTAVO, rounding=ROUND_HALF_UP))
