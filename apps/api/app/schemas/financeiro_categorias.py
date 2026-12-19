"""M-1093 (Financeiro fase 2, 17/12/2026): o que entra e sai de Cadastros › Financeiro › Categoria.

Entra: nome, grupo, tipo e ativa. O `bling_id` só sai (é da carga única; a tela não mostra nem
grava): mandá-lo é recusado (422), como qualquer campo a mais. O vazio no grupo ("" ou null) = sem
grupo.

M-1115 (19/12/2026): o Grupo e o Tipo viraram cadastros próprios (`grupo_id`, `tipo_id`). Até a
tela nova (aba Contas, M-1116) estar no ar, a categoria continua aceitando e devolvendo os de antes
(`parent_id` = a categoria-grupo, `tipo` = 'despesa' | 'receita' | 'fora_resultado', `filhas`): o
servidor traduz (services/financeiro_categorias). Mandar o de antes e o novo juntos é recusado.
Também aqui o que entra e sai do Grupo e do Tipo.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

from app.models.financeiro_contas import CATEGORIA_NOME_MAX

# A lista fixa de antes (a tela de antes manda e lê): só Pagar, só Receber e os dois.
TipoCategoria = Literal["despesa", "receita", "fora_resultado"]
ApareceEm = Literal["pagar", "receber", "ambos"]
Efeito = Literal["aumenta", "diminui", "nao_entra"]
NomeCategoria = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CATEGORIA_NOME_MAX)
]


def _vazio_vira_nada(valor: object) -> object:
    if isinstance(valor, str) and not valor.strip():
        return None
    return valor


def _um_dos_dois(modelo: BaseModel, novo: str, antigo: str) -> None:
    if novo in modelo.model_fields_set and antigo in modelo.model_fields_set:
        raise ValueError(f"mande {novo} ou {antigo}, não os dois")


class CategoriaIn(BaseModel):
    """Incluir: Nome * e Tipo * (`tipo_id`, ou o `tipo` de antes); Grupo opcional (`grupo_id`, ou
    o `parent_id` de antes); Ativa marcada se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria
    grupo_id: UUID | None = None
    tipo_id: UUID | None = None
    ativa: bool = True
    # Os de antes (a tela de antes): a categoria-grupo e o tipo da lista fixa.
    parent_id: UUID | None = None
    tipo: TipoCategoria | None = None

    _grupo = field_validator("grupo_id", "parent_id", "tipo_id", mode="before")(_vazio_vira_nada)

    @model_validator(mode="after")
    def _tipo_obrigatorio(self) -> "CategoriaIn":
        _um_dos_dois(self, "grupo_id", "parent_id")
        _um_dos_dois(self, "tipo_id", "tipo")
        if self.tipo_id is None and self.tipo is None:
            raise ValueError("tipo obrigatório")
        return self


class CategoriaPatch(BaseModel):
    """Editar: só o que veio muda (o que não veio fica como está)."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria | None = None
    grupo_id: UUID | None = None
    tipo_id: UUID | None = None
    ativa: bool | None = None
    parent_id: UUID | None = None
    tipo: TipoCategoria | None = None

    _grupo = field_validator("grupo_id", "parent_id", "tipo_id", mode="before")(_vazio_vira_nada)

    @field_validator("nome", "tipo_id", "tipo", "ativa")
    @classmethod
    def _sem_nulo(cls, valor: object) -> object:
        # Nome, Tipo e Ativa são obrigatórios na linha: null não apaga (422).
        if valor is None:
            raise ValueError("obrigatório")
        return valor

    @model_validator(mode="after")
    def _um_de_cada(self) -> "CategoriaPatch":
        _um_dos_dois(self, "grupo_id", "parent_id")
        _um_dos_dois(self, "tipo_id", "tipo")
        return self


class CategoriaOut(BaseModel):
    id: UUID
    nome: str
    # M-1115: o Grupo e o Tipo do cadastro (o nome, e do tipo o "Aparece em" e o efeito no lucro).
    grupo_id: UUID | None = None
    grupo: str | None = None
    tipo_id: UUID
    tipo_nome: str
    aparece_em: ApareceEm
    efeito: Efeito
    ativa: bool
    bling_id: str | None
    created_at: datetime
    updated_at: datetime
    # Os de antes, para a tela de antes (até a M-1116): `parent_id` = a categoria sem grupo com o
    # nome do grupo (se houver), `tipo` = o da lista fixa pelo "Aparece em" (só Pagar = despesa, só
    # Receber = receita, os dois = fora do resultado) e `filhas` = quantas estão no grupo que tem o
    # nome dela.
    parent_id: UUID | None = None
    tipo: TipoCategoria
    filhas: int = 0


# ------------------------------------------------------------------ M-1115: o Grupo e o Tipo


class GrupoIn(BaseModel):
    """Incluir grupo: Grupo * (o nome); Ativo marcado se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria
    ativo: bool = True


class GrupoPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria | None = None
    ativo: bool | None = None

    @field_validator("nome", "ativo")
    @classmethod
    def _sem_nulo(cls, valor: object) -> object:
        if valor is None:
            raise ValueError("obrigatório")
        return valor


class GrupoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    ativo: bool
    created_at: datetime
    updated_at: datetime


class TipoIn(BaseModel):
    """Incluir tipo: Tipo *, Aparece em * e Efeito no lucro *; Ativo marcado se não vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria
    aparece_em: ApareceEm
    efeito: Efeito
    ativo: bool = True


class TipoPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeCategoria | None = None
    aparece_em: ApareceEm | None = None
    efeito: Efeito | None = None
    ativo: bool | None = None

    @field_validator("nome", "aparece_em", "efeito", "ativo")
    @classmethod
    def _sem_nulo(cls, valor: object) -> object:
        if valor is None:
            raise ValueError("obrigatório")
        return valor


class TipoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    aparece_em: ApareceEm
    efeito: Efeito
    ativo: bool
    created_at: datetime
    updated_at: datetime
