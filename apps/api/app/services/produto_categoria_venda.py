"""Categoria de venda no cadastro do Produtos 2 (M-143, 28/11/2026).

Pedido M-143 do Harry (aprovado na prévia de 28/11/2026): "desbloquear, o campo categoria de venda
e preencher via checkbox. Se a conta centro de custo for conta de celular, liberar as categorias de
venda do conta celular. Se o centro de custo for conta mala, liberar as categorias de venda do conta
mala."

As opções são as categorias ATIVAS da tabela de contas (os filhos, em `segments`, da raiz
`centros_custo.segment_id`) do Centro de custo que vale no produto (o escolhido ou, em branco, o
herdado), em A–Z. Três casos (`caso`):

* "produto" — SEM linha na Tabela de Preços: liberada; a escolha fica NO PRODUTO
  (`produto_regras.categoria_venda_id`, chave sku_base), grava na hora (PUT /api/produto-regras,
  só administrador) e NÃO muda preço nenhum. Categoria guardada que não é da tabela do centro que
  vale (o centro herdado mudou por fora, pela Categoria do ERP) conta como vazia
  (`guardada_outra`), sem ser apagada.
* "linha" — COM linha e centro em branco ou do departamento da linha: como antes, na linha inteira
  (PATCH /api/pricing/products/{id} com product_type, com confirmação na tela); nada vai para
  produto_regras.
* "linha_outro_centro" — COM linha e Centro de custo escolhido de outro departamento: travada com a
  categoria da linha (o product_type da Mala gravaria em silêncio a categoria do Celular da mesma
  posição, e o segment_id da Mala mudaria o departamento da linha inteira).
* "sem_centro" / "sem_tabela" — sem linha e sem centro, ou com um centro sem tabela de contas:
  travada, "—".

Quando o produto ganha linha, vale só a da linha: a guardada deixa de ser lida (não é apagada).
Nada de preço, aba Contas, Margem mín herdada, DUIMP, nota ou envio de preços lê a guardada.

M-525 (06/12/2026): com a carga inicial de Vendas GRAVADA (services/produto_compras_vendas
.carga_vendas_gravada), a categoria de venda passa a ser SEMPRE a do produto: o caso "produto" vale
também com linha (o centro herdado é o da linha), grava em produto_regras e não mexe na linha nem
no preço. Antes da carga (ou com ela desfeita), tudo como acima.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from app.models import CentroCusto, Segment
from app.services.produto_cadastros import ordem as ordem_nome

CASO_PRODUTO = "produto"
CASO_LINHA = "linha"
CASO_LINHA_OUTRO_CENTRO = "linha_outro_centro"
CASO_SEM_CENTRO = "sem_centro"
CASO_SEM_TABELA = "sem_tabela"
# M-525: a nota do caso "produto" no produto com linha (carga de Vendas gravada).
# M-527 (06/12/2026): a Tabela de Preços virou "tela Vendas" no que a pessoa vê.
_NOTA_COM_LINHA = " Fica no produto: a linha da tela Vendas e o preço não mudam."


def tabela_contas(nome: str) -> str:
    """ "Contas Celular", "Contas Mala" (o mesmo de routers/produto_cadastros.tabela_contas)."""
    return f"Contas {nome}"


def opcoes_az(filhas: list[Segment]) -> list[Segment]:
    """As categorias ATIVAS, em A–Z (sem acento e sem maiúsculas). Só a ordem na tela muda: o
    product_type (a posição) de cada uma continua o mesmo."""
    return sorted((s for s in filhas if s.active), key=lambda s: ordem_nome(s.name))


def product_type(seg: Segment) -> int:
    return int(seg.sort_order) + 1


@dataclass(frozen=True)
class CategoriaVenda:
    caso: str
    nota: str
    segmento: Segment | None = None  # a que aparece na caixa (None = "—")
    origem: str | None = None  # "linha" | "produto" | None
    centro_nome: str | None = None  # o centro que vale (o da linha nos casos com linha)
    tabela: str | None = None  # "Contas Mala"
    opcoes: list[Segment] = field(default_factory=list)
    guardada_outra: Segment | None = None  # guardada de outra tabela (conta como vazia)
    tabela_da_outra: str | None = None


def do_produto_sem_linha(
    centro: CentroCusto | None,
    raiz: Segment | None,
    filhas: list[Segment],
    guardada: Segment | None,
    raiz_da_guardada: Segment | None,
    com_linha: bool = False,
) -> CategoriaVenda:
    """Caso "produto" (sem linha): `centro` = o centro que vale (escolhido ou herdado), `raiz` = a
    tabela de contas dele (None = o centro não tem), `filhas` = as categorias da raiz, `guardada` =
    a de produto_regras.categoria_venda_id e `raiz_da_guardada` = a tabela dela. M-525:
    `com_linha` = o produto tem linha e a carga de Vendas está gravada (só a nota muda)."""
    if centro is None:
        return CategoriaVenda(CASO_SEM_CENTRO, "Escolha primeiro o centro de custo.")
    if raiz is None:
        return CategoriaVenda(
            CASO_SEM_TABELA,
            f"O centro de custo {centro.nome} não tem tabela de contas: sem categorias de venda "
            "para escolher.",
            centro_nome=centro.nome,
        )
    tabela = tabela_contas(centro.nome)
    valida = guardada is not None and guardada.parent_id == raiz.id
    return CategoriaVenda(
        CASO_PRODUTO,
        f"Categorias de {tabela} (pelo centro de custo {centro.nome})."
        + (_NOTA_COM_LINHA if com_linha else ""),
        segmento=guardada if valida else None,
        origem="produto" if valida else None,
        centro_nome=centro.nome,
        tabela=tabela,
        opcoes=opcoes_az(filhas),
        guardada_outra=guardada if guardada is not None and not valida else None,
        tabela_da_outra=(
            tabela_contas(raiz_da_guardada.name)
            if guardada is not None and not valida and raiz_da_guardada is not None
            else None
        ),
    )


def da_linha(
    centro_escolhido_id: UUID | None,
    linha_centro: CentroCusto | None,
    linha_raiz: Segment | None,
    linha_segmento: Segment | None,
    filhas: list[Segment],
) -> CategoriaVenda:
    """Casos com linha: a categoria é a da linha (`linha_segmento`, a folha); o centro escolhido de
    outro departamento trava (o mesmo teste da tela de antes: escolhido ≠ centro da linha)."""
    folha = (
        linha_segmento
        if linha_segmento is not None
        and linha_raiz is not None
        and linha_segmento.id != linha_raiz.id
        else None
    )
    nome = (
        linha_centro.nome
        if linha_centro is not None
        else (linha_raiz.name if linha_raiz is not None else None)
    )
    tabela = tabela_contas(nome) if nome else None
    if centro_escolhido_id is not None and centro_escolhido_id != getattr(linha_centro, "id", None):
        dep = linha_raiz.name if linha_raiz is not None else "—"
        # A raiz da linha que não é centro de custo (o Catálogo antigo): não há centro para voltar.
        volta = (
            f"volte o centro de custo para {linha_centro.nome}"
            if linha_centro is not None
            else "deixe o centro de custo em branco"
        )
        return CategoriaVenda(
            CASO_LINHA_OUTRO_CENTRO,
            f"A linha da tela Vendas é do {dep}: a categoria de venda é a da linha. Para "
            f"mudar, {volta}.",
            segmento=folha,
            origem="linha" if folha is not None else None,
            centro_nome=nome,
            tabela=tabela,
        )
    return CategoriaVenda(
        CASO_LINHA,
        (
            f"Categorias de {tabela}. Vale para a linha inteira da tela Vendas e muda o "
            "preço (pede confirmação)."
            if tabela
            else "A linha da tela Vendas não tem departamento: sem categorias de venda."
        ),
        segmento=folha,
        origem="linha" if folha is not None else None,
        centro_nome=nome,
        tabela=tabela,
        opcoes=opcoes_az(filhas) if linha_raiz is not None else [],
    )


def out(cv: CategoriaVenda) -> dict:
    """O bloco `categoria_venda` do GET de um produto."""
    seg = cv.segmento
    return {
        "caso": cv.caso,
        "editavel": cv.caso in (CASO_PRODUTO, CASO_LINHA),
        "segment_id": str(seg.id) if seg is not None else None,
        "nome": seg.name if seg is not None else None,
        "ativa": bool(seg.active) if seg is not None else None,
        "product_type": product_type(seg) if seg is not None else None,
        "origem": cv.origem,
        "centro_custo": cv.centro_nome,
        "tabela": cv.tabela,
        "opcoes": [
            {"segment_id": str(o.id), "nome": o.name, "product_type": product_type(o)}
            for o in cv.opcoes
        ],
        "nota": cv.nota,
        "guardada_outra_tabela": (
            {
                "segment_id": str(cv.guardada_outra.id),
                "nome": cv.guardada_outra.name,
                "tabela": cv.tabela_da_outra,
            }
            if cv.guardada_outra is not None
            else None
        ),
    }


def aviso_apagada(seg: Segment, raiz: Segment | None) -> str:
    """M-143 item 5: a tela mostra este texto quando o PUT do centro apagou a categoria guardada."""
    tabela = tabela_contas(raiz.name) if raiz is not None else "outra tabela de contas"
    return f'A categoria de venda "{seg.name}" era de {tabela} e foi apagada. Escolha a nova.'
