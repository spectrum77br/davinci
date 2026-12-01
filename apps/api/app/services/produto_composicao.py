"""Composição e Produto modelo do produto no Produtos 2 (M-208/M-210, 01/12/2026).

Pedido do dono (Prévia 65, 01/12/2026): "Em produto composição, você deve escolher o centro de
custo, nomear a composição e falar qual a estrutura da composição. Exemplo, composição kit 1 no
centro de custo de celular. A estrutura vai ser sempre mais 001." e "Aí a estrutura vai linkar com
um anúncio na tabela de produtos 2, conforme a tag inicial do produto."

Os cadastros moram em Cadastros › Produtos (models/produto_cadastro.py): o tipo "Composição"
(chave 'composicao', com a `estrutura`, ex.: "+a001") e o tipo "Modelo" (chave 'modelo'), cada
nome num centro de custo (`centro_custo_id`, obrigatório nesses dois tipos). O produto guarda a
escolha em `produto_regras.composicao_id` e `produto_regras.produto_modelo_id` (migration 0539),
pela chave `sku_base` (o código sem a tag de envio: vale para todas as tags), como a Cor.

* A ESTRUTURA é comparada NORMALIZADA (`normalizar_estrutura`): minúsculas, sem espaços em volta
  das peças, sem a tag de envio do fim de cada peça e com um "+" na frente de cada peça:
  " + A003 + a004.pi " → "+a003+a004". Vazia (ou só "+") → None (não reconhece nada).
* COMPOSIÇÃO RECONHECIDA PELO CÓDIGO (regra viva, vale para kit novo): sem composição escolhida,
  vale a do centro de custo do produto cuja estrutura é IGUAL a tudo o que vem no código depois do
  produto principal (a 1ª peça), sem as tags (`resto_do_codigo`): dg002.pi+a001.pi → "+a001" →
  Kit 1; dg002.pi+a003.pi+a019.pi+a020.pi → "+a003+a019+a020" → Kit 8 (nunca "termina com": o
  Kit 7, "+a020", não casa). Código sem "+" não reconhece nada. Duas composições do mesmo centro
  com a mesma estrutura: vale a primeira em ordem A–Z com o número na ordem (`ordem_natural`).
* A estrutura DEVOLVIDA leva a tag do produto principal em cada peça (`com_tag`): "+a001" em
  dg002.pi → "+a001.pi"; produto sem tag → como está.
* A escolha (PUT) só aceita um cadastro do tipo certo e do centro de custo que vale no produto (o
  escolhido; senão o herdado) — `conferir_escolha`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CentroCusto, ProdutoCadastro, ProdutoCadastroTipo
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO
from app.services.sku_tag_envio import numeracao_do_sku, tag_do_sku

ORIGEM_ESCOLHIDA = "escolhida"
ORIGEM_RECONHECIDA = "reconhecida"


def ordem_natural(nome: str | None) -> tuple:
    """A–Z de gente (sem acento e sem maiúsculas) com o NÚMERO na ordem: Kit 1, Kit 2 … Kit 10;
    M1 … M6, ME1, ME2, P1 … P8. As partes alternam sempre texto e número (o re.split com o grupo
    começa por texto), então duas chaves nunca comparam texto com número; o nome como está só
    desempata."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", str(nome or "")) if not unicodedata.combining(c)
    ).casefold()
    partes = tuple(int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", sem_acento)))
    return (partes, str(nome or ""))


def normalizar_estrutura(texto: str | None, tags: Sequence[str]) -> str | None:
    """A estrutura como se compara: "+a001" → "+a001"; " + A003 + a004.pi " → "+a003+a004";
    "a001" → "+a001"; "", "+" ou None → None."""
    lista = list(tags)
    pecas = [p.strip() for p in str(texto or "").strip().lower().split("+")]
    pecas = [numeracao_do_sku(p, lista) for p in pecas if p]
    return "".join("+" + p for p in pecas) if pecas else None


def resto_do_codigo(base: str | None) -> str | None:
    """O que vem no código depois do produto principal (a 1ª peça), da chave sem as tags:
    "dg002+a001" → "+a001"; "dg002+a003+a019+a020" → "+a003+a019+a020"; "dg002" → None."""
    pecas = str(base or "").split("+")
    if len(pecas) < 2 or not all(pecas[1:]):
        return None
    return "".join("+" + p for p in pecas[1:])


def tag_principal(sku: str | None, tags: Sequence[str]) -> str | None:
    """A tag de envio do produto principal (a 1ª peça): dg002.pi+a001.pi → ".pi"; dg002 → None."""
    return tag_do_sku(str(sku or "").split("+")[0], list(tags))


def com_tag(estrutura: str | None, tag: str | None) -> str | None:
    """A estrutura (normalizada) com a tag do produto principal em cada peça: "+a003+a004" e
    ".pi" → "+a003.pi+a004.pi"; sem tag → como está."""
    if not estrutura:
        return None
    if not tag:
        return estrutura
    return "".join("+" + p + tag for p in estrutura.split("+")[1:])


@dataclass(frozen=True)
class CadastroCentro:
    """Uma Composição ou um Modelo de Cadastros › Produtos, com o centro de custo dele."""

    id: UUID
    nome: str
    chave: str
    centro_custo_id: UUID | None
    centro_custo: str | None
    estrutura: str | None  # como foi gravada (só na Composição)


@dataclass(frozen=True)
class Catalogo:
    """As Composições e os Modelos, lidos de uma vez (uma consulta)."""

    composicoes: dict[UUID, CadastroCentro]
    modelos: dict[UUID, CadastroCentro]
    tags: tuple[str, ...] = ()

    def reconhecida(self, centro_id: UUID | None, resto: str | None) -> CadastroCentro | None:
        """A composição do centro cuja estrutura normalizada é igual ao `resto` do código (a
        primeira em ordem natural, se mais de uma)."""
        if centro_id is None or not resto:
            return None
        achadas = [
            c
            for c in self.composicoes.values()
            if c.centro_custo_id == centro_id
            and normalizar_estrutura(c.estrutura, self.tags) == resto
        ]
        return min(achadas, key=lambda c: ordem_natural(c.nome), default=None)


def ordenados(cadastros: Sequence[CadastroCentro]) -> list[CadastroCentro]:
    """Por centro de custo e nome, em A–Z com o número na ordem (o menu e a aba de Cadastros)."""
    return sorted(cadastros, key=lambda c: (ordem_natural(c.centro_custo), ordem_natural(c.nome)))


async def carregar(session: AsyncSession, tags: Sequence[str] = ()) -> Catalogo:
    """Todas as Composições e todos os Modelos, com o nome do centro, numa consulta."""
    linhas = (
        await session.execute(
            select(
                ProdutoCadastro.id,
                ProdutoCadastro.nome,
                ProdutoCadastroTipo.chave,
                ProdutoCadastro.centro_custo_id,
                CentroCusto.nome,
                ProdutoCadastro.estrutura,
            )
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .outerjoin(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave.in_((CHAVE_COMPOSICAO, CHAVE_MODELO)))
        )
    ).all()
    composicoes: dict[UUID, CadastroCentro] = {}
    modelos: dict[UUID, CadastroCentro] = {}
    for cid, nome, chave, centro_id, centro_nome, estrutura in linhas:
        c = CadastroCentro(cid, nome, chave, centro_id, centro_nome, estrutura)
        (composicoes if chave == CHAVE_COMPOSICAO else modelos)[cid] = c
    return Catalogo(composicoes, modelos, tuple(tags))


@dataclass(frozen=True)
class ComposicaoDoProduto:
    cadastro: CadastroCentro | None
    origem: str | None  # "escolhida" | "reconhecida" | None
    estrutura: str | None  # a normalizada, com a tag do produto principal em cada peça
    tag: str | None  # a tag do produto principal (".pi"; None sem tag)


def composicao_do_produto(
    sku: str,
    base: str,
    escolhida_id: UUID | None,
    centro_id: UUID | None,
    catalogo: Catalogo,
) -> ComposicaoDoProduto:
    """A escolhida (gravada no produto); sem ela, a reconhecida pelo código no centro que vale
    (`centro_id`); senão nenhuma. A escolhida que sumiu do cadastro não acontece (FK RESTRICT)."""
    tag = tag_principal(sku, catalogo.tags)
    escolhida = catalogo.composicoes.get(escolhida_id) if escolhida_id is not None else None
    if escolhida is not None:
        estrutura = normalizar_estrutura(escolhida.estrutura, catalogo.tags)
        return ComposicaoDoProduto(escolhida, ORIGEM_ESCOLHIDA, com_tag(estrutura, tag), tag)
    achada = catalogo.reconhecida(centro_id, resto_do_codigo(base))
    if achada is None:
        return ComposicaoDoProduto(None, None, None, tag)
    estrutura = normalizar_estrutura(achada.estrutura, catalogo.tags)
    return ComposicaoDoProduto(achada, ORIGEM_RECONHECIDA, com_tag(estrutura, tag), tag)


def campos(composicao: ComposicaoDoProduto, modelo: CadastroCentro | None) -> dict[str, str | None]:
    """Os campos da Composição e do Produto modelo no GET de um produto e na lista (os mesmos
    nomes nos dois)."""
    c = composicao.cadastro
    return {
        "composicao_id": str(c.id) if c is not None else None,
        "composicao": c.nome if c is not None else None,
        "composicao_estrutura": composicao.estrutura,
        "composicao_origem": composicao.origem,
        "composicao_centro_custo_id": (
            str(c.centro_custo_id) if c is not None and c.centro_custo_id else None
        ),
        "composicao_centro_custo": c.centro_custo if c is not None else None,
        "produto_modelo_id": str(modelo.id) if modelo is not None else None,
        "produto_modelo": modelo.nome if modelo is not None else None,
        "produto_modelo_centro_custo_id": (
            str(modelo.centro_custo_id) if modelo is not None and modelo.centro_custo_id else None
        ),
        "produto_modelo_centro_custo": modelo.centro_custo if modelo is not None else None,
    }


# --------------------------------------------------------------- a escolha (PUT)

MSG_COMPOSICAO = (
    "Composição não encontrada: ela pode ter sido excluída em Cadastros › Produtos composição. "
    "Feche e abra o produto de novo."
)
MSG_MODELO = (
    "Modelo não encontrado: ele pode ter sido excluído em Cadastros › Produtos modelo. Feche e "
    "abra o produto de novo."
)
MSG_SEM_CENTRO = "Escolha o centro de custo antes."


@dataclass(frozen=True)
class Campo:
    """O que muda entre a Composição e o Produto modelo na escolha."""

    chave: str  # o tipo de Cadastros › Produtos
    coluna: str  # a coluna de produto_regras
    nao_encontrado: str
    code_invalido: str
    code_sem_centro: str
    code_outro_centro: str

    def outro_centro(self, centro: str) -> str:
        if self.chave == CHAVE_COMPOSICAO:
            return f"Escolha uma composição do centro de custo {centro}."
        return f"Escolha um modelo do centro de custo {centro}."


COMPOSICAO = Campo(
    CHAVE_COMPOSICAO,
    "composicao_id",
    MSG_COMPOSICAO,
    "composicao_invalida",
    "composicao_sem_centro",
    "composicao_outro_centro",
)
MODELO = Campo(
    CHAVE_MODELO,
    "produto_modelo_id",
    MSG_MODELO,
    "produto_modelo_invalido",
    "produto_modelo_sem_centro",
    "produto_modelo_outro_centro",
)


class EscolhaRecusadaError(ValueError):
    def __init__(self, code: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem


def _uuid(v: object) -> UUID | None:
    try:
        return UUID(str(v))
    except (TypeError, ValueError):
        return None


async def conferir_escolha(
    session: AsyncSession,
    campo: Campo,
    v: object,
    centro: CentroCusto | None,
    atual: UUID | None,
) -> UUID | None:
    """A composição (ou o modelo) escolhida no PUT: vazio (null ou "") tira a escolha; senão um id
    do tipo certo de Cadastros › Produtos e do centro de custo que vale no produto (`centro`: o
    escolhido, senão o herdado). Mandar de novo a que já está gravada (`atual`) passa mesmo se o
    centro mudou depois (nada muda). Recusa com `EscolhaRecusadaError`."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    cid = _uuid(v) if isinstance(v, str) else None
    linha = (
        (
            await session.execute(
                select(ProdutoCadastro.id, ProdutoCadastro.centro_custo_id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.id == cid, ProdutoCadastroTipo.chave == campo.chave)
            )
        ).first()
        if cid is not None
        else None
    )
    if linha is None:
        raise EscolhaRecusadaError(campo.code_invalido, campo.nao_encontrado)
    if linha.id == atual:
        return linha.id
    if centro is None:
        raise EscolhaRecusadaError(campo.code_sem_centro, MSG_SEM_CENTRO)
    if linha.centro_custo_id != centro.id:
        raise EscolhaRecusadaError(campo.code_outro_centro, campo.outro_centro(centro.nome))
    return linha.id
