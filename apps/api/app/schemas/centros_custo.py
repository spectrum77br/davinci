"""Cadastros › Centro de custo (M-76): formatos da API /api/centros-custo."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class CentroCustoOut(BaseModel):
    id: UUID
    nome: str
    # Celular, Eletro e Mala: não mudam de nome e não saem.
    fixo: bool
    # A raiz de Cadastros › Segmentos (só os fixos têm; centro novo nasce sem).
    segment_id: UUID | None
    # M-136: só para ver — a tabela de contas ligada ao centro ("Contas Celular"…), o mesmo texto
    # da coluna "Tabela" de Cadastros › Produtos. Centro sem raiz (segment_id vazio): None.
    tabela_contas: str | None = None
    # M-153: a caixinha "Tabela de Preços" (verdadeira e travada em Celular, Eletro e Mala).
    tabela_precos: bool = False
    # M-674: a caixinha "Compras" (verdadeira e travada em Celular, Eletro e Mala).
    compras: bool = False


class TabelaPrecosIn(BaseModel):
    """M-153: marcar (true) ou desmarcar (false) a caixinha "Tabela de Preços" do centro."""

    tabela_precos: bool


class ComprasIn(BaseModel):
    """M-674: marcar (true) ou desmarcar (false) a caixinha "Compras" do centro."""

    compras: bool


class CentroCustoIn(BaseModel):
    # O limite de 60 letras é conferido depois de tirar os espaços (mensagem em português).
    nome: str = Field(min_length=1, max_length=200)


class UsoCentroOut(BaseModel):
    categorias: int
    contas: int
    lojas: int
    produtos: int
    produtos_tabela: int
    produtos_cadastro: int
    # M-73: produtos do Produtos 2 com este centro escolhido (produto_regras.centro_custo_id).
    produtos_centro: int = 0
    bloqueia: bool
    mensagem: str | None
