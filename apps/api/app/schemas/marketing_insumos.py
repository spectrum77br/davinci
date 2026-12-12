"""M-788: o que entra e sai de Cadastros › Marketing › Tipos e Insumos.

Os textos chegam livres e são limpos aqui (espaços das pontas; vazio = sem valor). O valor aceita
vazio, zero e negativo, como a Contas › Pagar (schemas/financeiro_contas.Valor).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.marketing_insumos import INSUMO_NOME_MAX, OBS_MAX, TIPO_NOME_MAX

NomeTipo = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TIPO_NOME_MAX)
]
NomeInsumo = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=INSUMO_NOME_MAX)
]
Valor = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
# Sem strip: as quebras de linha da Obs ficam (só os espaços das pontas saem, no validador).
Obs = Annotated[str, StringConstraints(max_length=OBS_MAX)]


def _obrigatorio(valor: object) -> object:
    if valor is None:
        raise ValueError("Campo obrigatório.")
    return valor


class TipoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeTipo


class TipoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    # Quantos insumos usam o tipo (a janela da lixeira avisa que ele não sai).
    insumos: int = 0
    created_at: datetime
    updated_at: datetime


class _CamposInsumo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vencimento: date | None = None
    valor: Valor | None = None
    obs: Obs | None = None

    @field_validator("obs", mode="before")
    @classmethod
    def obs_limpa(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class InsumoIn(_CamposInsumo):
    """O Incluir: Tipo e Nome obrigatórios."""

    tipo_id: UUID
    nome: NomeInsumo


class InsumoPatch(_CamposInsumo):
    """O editar: só o que mudou. Tipo e Nome não se apagam."""

    tipo_id: UUID | None = None
    nome: NomeInsumo | None = None

    @field_validator("tipo_id", "nome", mode="before")
    @classmethod
    def nao_apaga(cls, v: object) -> object:
        return _obrigatorio(v)


class InsumoOut(BaseModel):
    id: UUID
    tipo_id: UUID
    tipo: str
    nome: str
    vencimento: date | None
    valor: Decimal | None
    obs: str | None
    created_at: datetime
    updated_at: datetime
