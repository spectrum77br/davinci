"""M-1093 (Financeiro fase 2, 17/12/2026): o que entra e sai de Cadastros › Financeiro › Categoria.

Entra: nome, grupo (`parent_id`, opcional), tipo e ativa. O `bling_id` só sai (é da carga única;
a tela não mostra nem grava): mandá-lo é recusado (422), como qualquer campo a mais. O vazio no
grupo ("" ou null) = sem grupo.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.models.financeiro_contas import CATEGORIA_NOME_MAX

TipoCategoria = Literal["despesa", "receita", "fora_resultado"]
NomeCategoria = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CATEGORIA_NOME_MAX)
]


def _vazio_vira_nada(valor: object) -> object:
    if isinstance(valor, str) and not valor.strip():
        return None
    return valor


class CategoriaIn(BaseModel):
    """Incluir: Nome * e Tipo *; Grupo opcional; Ativa marcada se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria
    parent_id: UUID | None = None
    tipo: TipoCategoria
    ativa: bool = True

    _grupo = field_validator("parent_id", mode="before")(_vazio_vira_nada)


class CategoriaPatch(BaseModel):
    """Editar: só o que veio muda (o que não veio fica como está)."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria | None = None
    parent_id: UUID | None = None
    tipo: TipoCategoria | None = None
    ativa: bool | None = None

    _grupo = field_validator("parent_id", mode="before")(_vazio_vira_nada)

    @field_validator("nome", "tipo", "ativa")
    @classmethod
    def _sem_nulo(cls, valor: object) -> object:
        # Nome, Tipo e Ativa são obrigatórios na linha: null não apaga (422).
        if valor is None:
            raise ValueError("obrigatório")
        return valor


class CategoriaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    parent_id: UUID | None
    # O nome do grupo (a categoria pai), para a coluna Grupo; sem grupo, null.
    grupo: str | None = None
    tipo: TipoCategoria
    ativa: bool
    bling_id: str | None
    # Quantas categorias estão dentro dela (só uma categoria sem grupo pode ter).
    filhas: int = 0
    created_at: datetime
    updated_at: datetime
