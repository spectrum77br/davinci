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
NOME_MAX = 60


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
        Index("uq_produto_cadastros_tipo_nome", "tipo_id", text("lower(nome)"), unique=True),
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
    # M-203: o Centro de custo da Categoria (vazio nos outros tipos). RESTRICT: centro com
    # categoria ligada não sai.
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("centros_custo.id", ondelete="RESTRICT"),
        nullable=True,
    )
