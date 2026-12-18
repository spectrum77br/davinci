"""Cadastros › Produtos: a LISTA OFICIAL de categorias e tags de envio (M-29, migration 0508).

Pedido M-29 do Harry (24/11/2026): uma tabela Tipo | Nome, com os tipos "Categoria" e
"Tag de envio" no começo. Os filtros Tags e Categoria do Produtos 2 (M-30) leem esta lista.

  • `produto_cadastro_tipos` — os tipos. `chave` marca os dois tipos que têm regra ('categoria',
    'tag_envio'): a regra segue o tipo mesmo depois de renomeado (renomear tipo é permitido).
    Tipo criado na tela fica sem chave (só lista).
  • `produto_cadastros` — os nomes de cada tipo. Nome repetido no mesmo tipo é recusado, sem
    olhar maiúsculas ("Celular" = "celular"): índice único em (tipo_id, lower(nome)).

A ligação produto → categoria NÃO mora aqui: continua na base do ERP (own_categories /
own_product_categories) e é pelo NOME. Por isso excluir ou renomear uma Categoria que ainda tem
produto é recusado no servidor (routers/produto_cadastros.py). A tag de envio do produto é o fim
do SKU (dg105.sp e dg105.sp+a001.sp têm .sp): nada é gravado por produto.

M-107 (27/11/2026, migration 0521): o tipo "Cor" (chave 'cor'), na Tabela "Produtos 2". A cor
de cada produto mora no DaVinci, em `produto_regras.cor_id` (pelo código sem a tag de envio, a
chave da Margem mín), apontando para o NOME da cor aqui (o id): renomear a cor muda o que todos os
produtos mostram; cor em uso não sai (a mesma regra da Categoria, routers/produto_cadastros.py).

M-122 (28/11/2026, migration 0522): o tipo "Condição" (chave 'condicao'), na Tabela "Produtos 2",
que já nasce com Avulso, Novo e Salvado. Desde a M-201 (30/11/2026) o produto tem UMA condição só
(ou nenhuma): a marca é uma linha de `produto_regra_condicoes` (models/produto_regras.py, pela
mesma chave sku_base) apontando para o id do nome aqui — renomear muda o que os produtos mostram;
condição em uso não sai nem muda de tipo.

M-203 (01/12/2026, migration 0537 com a carga das 8): `produto_cadastros.centro_custo_id` — o
Centro de custo de cada CATEGORIA (só o tipo de chave 'categoria'; nos outros fica vazia), como a
Categoria de venda tem o dela. FK RESTRICT para `centros_custo`: centro com categoria ligada não
sai (a aba Centro de custo já recusa antes, services/centros_custo.uso_do_centro). O produto sem
centro escolhido e sem linha na Tabela de Preços herda o centro gravado na categoria dele (a de
mesmo nome; services/produto_regras.centro_por_categoria).

M-208 (01/12/2026, migration 0538 com a carga dos 8 kits e dos 16 modelos): os tipos "Composição"
(chave 'composicao') e "Modelo" (chave 'modelo'), as sub-abas "Produtos composição" e "Produtos
modelo". Neles o `centro_custo_id` é OBRIGATÓRIO (quem garante é a rota) e o nome é único POR
CENTRO ("Kit 1" em Celular e em Eletro); a Composição tem também a `estrutura` (texto livre, pode
ficar vazia: "+a001", as peças que vêm depois do produto principal no código do kit; ver
services/produto_composicao). O índice do nome passou a ser (tipo_id, centro_custo_id,
lower(nome)) NULLS NOT DISTINCT: nos tipos sem centro (Cor, Condição, Tag de envio) o vazio conta
como um valor só, então o nome segue único POR TIPO; na Categoria (que tem centro desde a M-203) a
rota segue recusando o nome repetido no tipo e, desde a migration 0540 (revisão de 01/12/2026), o
banco também: índice único PARCIAL `uq_produto_cadastros_tipo_nome_por_tipo` (tipo_id, lower(nome))
em todo tipo fora da Composição e do Modelo. Esse índice NÃO está declarado aqui (a condição leva
os ids dos dois tipos, que mudam de um banco para outro; o schema dos testes não o tem — o teste
da 0540 o sobe). O produto guarda a escolha em
`produto_regras.composicao_id` / `produto_modelo_id` (M-210, migration 0539), FK RESTRICT: em uso
não sai.

M-361 (migration 0556): `produto_tag_cidades` — a Cidade de onde cada TAG DE ENVIO sai. Tabela à
parte, e não coluna em `produto_cadastros`, para quem lê o cadastro não depender da migration. Uma
linha por tag com cidade (ver services/tag_cidade).
"""

from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

CHAVE_CATEGORIA = "categoria"
CHAVE_TAG_ENVIO = "tag_envio"
CHAVE_COR = "cor"  # M-107 (migration 0521)
CHAVE_CONDICAO = "condicao"  # M-122 (migration 0522)
CHAVE_COMPOSICAO = "composicao"  # M-208 (migration 0538)
CHAVE_MODELO = "modelo"  # M-208 (migration 0538)
# M-208: os tipos com centro de custo obrigatório e nome único POR CENTRO.
CHAVES_POR_CENTRO: tuple[str, ...] = (CHAVE_COMPOSICAO, CHAVE_MODELO)
NOME_MAX = 60
# M-208 (migration 0538): a estrutura da Composição ("+a003+a019+a020"), texto livre.
ESTRUTURA_MAX = 120
# M-361: a Cidade da Tag de envio ("São Bernardo do Campo"), até 60 letras.
CIDADE_MAX = 60
TEXTO_DESCRICAO_MAX = 60


class ProdutoCadastroTipo(TimestampMixin, Base):
    __tablename__ = "produto_cadastro_tipos"
    __table_args__ = (Index("uq_produto_cadastro_tipos_nome", text("lower(nome)"), unique=True),)

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(String(NOME_MAX), nullable=False)
    chave: Mapped[str | None] = mapped_column(String(30), nullable=True, unique=True)


class ProdutoCadastro(TimestampMixin, Base):
    __tablename__ = "produto_cadastros"
    __table_args__ = (
        # M-208 (migration 0538): único por (tipo, centro, nome); o centro vazio conta como um
        # valor só (NULLS NOT DISTINCT) — nos tipos sem centro, único por tipo, como antes.
        Index(
            "uq_produto_cadastros_tipo_centro_nome",
            "tipo_id",
            "centro_custo_id",
            text("lower(nome)"),
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tipo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastro_tipos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    nome: Mapped[str] = mapped_column(String(NOME_MAX), nullable=False)
    # M-203: o Centro de custo da Categoria; M-208: também da Composição e do Modelo, onde é
    # obrigatório (vazio nos outros tipos). RESTRICT: centro com cadastro ligado não sai.
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("centros_custo.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # M-208 (migration 0538): a estrutura da Composição ("+a001"; vazia nos outros tipos).
    estrutura: Mapped[str | None] = mapped_column(String(ESTRUTURA_MAX), nullable=True)


class ProdutoTagCidade(TimestampMixin, Base):
    """M-361: a Cidade de uma Tag de envio (.cd → Saltinho)."""

    __tablename__ = "produto_tag_cidades"

    produto_cadastro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="CASCADE"),
        primary_key=True,
    )
    cidade: Mapped[str] = mapped_column(String(CIDADE_MAX), nullable=False)


class ProdutoTagFornecedor(TimestampMixin, Base):
    """M-869 (migration 0646): o Fornecedor de uma Tag de envio (.cd → mega), de Cadastros ›
    Financeiro › Fornecedor. Tabela à parte, como a da Cidade. O fornecedor excluído deixa a tag
    sem fornecedor (SET NULL), sem erro."""

    __tablename__ = "produto_tag_fornecedores"

    produto_cadastro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="CASCADE"),
        primary_key=True,
    )
    fornecedor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agentes.id", ondelete="SET NULL"),
        nullable=True,
    )
    # M-1105 (18/12/2026, migration 0703): a "Empresa pagadora" da tag (a empresa da conta da
    # Conferência, na Regra de lançamento); opcional. RESTRICT: a empresa usada aqui não sai. A
    # linha só sai com os dois vazios (services/tag_fornecedor.gravar).
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )


class ProdutoComposicaoTexto(TimestampMixin, Base):
    """M-741 (migration 0603): o "Texto na descrição" de uma Composição (Kit 7 → "+ Óculos"), que
    vai no fim da Descrição do kit criado sozinho pelo Incluir › Novo produto. Só no banco (nenhuma
    tela mostra). Tabela à parte, como a da Cidade: quem lê o cadastro não depende da migration."""

    __tablename__ = "produto_composicao_textos"

    produto_cadastro_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="CASCADE"),
        primary_key=True,
    )
    texto: Mapped[str] = mapped_column(String(TEXTO_DESCRICAO_MAX), nullable=False)
