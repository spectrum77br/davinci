"""Cadastros › Origem fiscal (M-532, migration 0581): as origens da mercadoria da SEFAZ.

Pedido do dono (06/12/2026, Prévia 104): "Na tabela de cadastro, crie um subitem cadastro, origem
fiscal, e crie todas as origens fiscais conforme foto 1." Uma linha por origem: o Código (0 a 8,
fixo e único: é a chave) e a Descrição. A tabela já nasce com as 9 origens (ORIGENS, os textos
exatos do pedido); no alterar, só a Descrição muda.

O produto guarda o Código em `produto_regras.origem_fiscal` (FK RESTRICT para cá: origem em uso não
sai; a rota recusa antes, dizendo quantos produtos usam). A nota fiscal NÃO lê esta tabela nem o
campo do produto (o NF Faturador e a NF-e do ERP continuam como estão; o `tax.origin` do ERP é
outro campo e não muda).

Nos testes o schema nasce do `create_all`: o `after_create` abaixo põe as 9 origens, como a
migration faz na produção (os mesmos textos; o teste confere).
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, SmallInteger, String, event
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# FIXOS: a migration 0581 escreve os mesmos (o teste confere).
CODIGO_MIN = 0
CODIGO_MAX = 8
CHECK_CODIGO = "codigo BETWEEN 0 AND 8"
DESCRICAO_MAX = 200
CHECK_DESCRICAO = "btrim(descricao) <> ''"
# As 9 origens do pedido (foto 1), textos exatos.
ORIGENS: tuple[tuple[int, str], ...] = (
    (0, "Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8"),
    (1, "Estrangeira - Importação direta, exceto a indicada no código 6"),
    (2, "Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7"),
    (
        3,
        "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou "
        "igual a 70%",
    ),
    (
        4,
        "Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos "
        "básicos de que tratam as legislações citadas nos Ajustes",
    ),
    (5, "Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%"),
    (6, "Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX"),
    (
        7,
        "Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da "
        "CAMEX",
    ),
    (8, "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%"),
)
# A origem do produto novo depois da carga (e a que a carga grava em todos): 0 - Nacional.
ORIGEM_PADRAO = 0
# O nome da carga da M-532 em `produto_regras_cargas` (o roteiro
# scripts/produto_origem_fiscal_carga_m532.py grava o mesmo; o teste confere).
CARGA_ORIGEM_M532 = "origem_fiscal_m532"


class OrigemFiscal(Base):
    __tablename__ = "origens_fiscais"
    __table_args__ = (
        CheckConstraint(CHECK_CODIGO, name="codigo"),
        CheckConstraint(CHECK_DESCRICAO, name="descricao"),
    )

    codigo: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    descricao: Mapped[str] = mapped_column(String(DESCRICAO_MAX), nullable=False)


@event.listens_for(OrigemFiscal.__table__, "after_create")
def _nove_origens(target, connection, **_kw) -> None:
    connection.execute(target.insert(), [{"codigo": c, "descricao": d} for c, d in ORIGENS])
