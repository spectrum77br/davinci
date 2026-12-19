"""M-1118 (19/12/2026): o que entra e sai dos cadastros Banco e Categoria da conta financeira.

Entra: o nome (obrigatório, até 100; o servidor grava em minúsculas), na categoria o que ela faz
(`funciona_como`: banco, caixa ou carteira) e, no banco, a categoria (`categoria_id`). Campo a mais
é recusado (422), como na Categoria de contas. No PATCH só o que veio muda; null não apaga (422).
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.models.banco import CADASTRO_NOME_MAX

FuncionaComo = Literal["banco", "caixa", "carteira"]
NomeCadastro = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CADASTRO_NOME_MAX)
]


def _sem_nulo(valor: object) -> object:
    if valor is None:
        raise ValueError("obrigatório")
    return valor


class CategoriaContaIn(BaseModel):
    """Incluir: Categoria * e O que a conta pede *; Ativa marcada se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCadastro
    funciona_como: FuncionaComo
    ativa: bool = True


class CategoriaContaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeCadastro | None = None
    funciona_como: FuncionaComo | None = None
    ativa: bool | None = None

    _obrigatorios = field_validator("nome", "funciona_como", "ativa")(_sem_nulo)


class CategoriaContaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    funciona_como: FuncionaComo
    ativa: bool
    created_at: datetime
    updated_at: datetime


class BancoCadastroIn(BaseModel):
    """Incluir: Banco * e Categoria * (só uma que funciona como banco ou carteira); Ativo marcado
    se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCadastro
    categoria_id: UUID
    ativo: bool = True


class BancoCadastroPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeCadastro | None = None
    categoria_id: UUID | None = None
    ativo: bool | None = None

    _obrigatorios = field_validator("nome", "categoria_id", "ativo")(_sem_nulo)


class BancoCadastroOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    categoria_id: UUID
    # O nome da categoria e o que ela faz, para a coluna Categoria e o menu da conta financeira.
    categoria: str = ""
    funciona_como: FuncionaComo | None = None
    ativo: bool
    created_at: datetime
    updated_at: datetime
