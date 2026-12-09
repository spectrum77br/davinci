from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Descricao = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Valor = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class _Campos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    pagador: str | None = None
    data_recebimento: date | None = None

    @field_validator("data_recebimento")
    @classmethod
    def recebimento_efetivo(cls, valor: date | None) -> date | None:
        if valor and valor > datetime.now(ZoneInfo("America/Sao_Paulo")).date():
            raise ValueError("A data de recebimento não pode estar no futuro.")
        return valor

    @field_validator("pagador")
    @classmethod
    def normalizar_pagador(cls, valor: str | None) -> str | None:
        return valor or None


class ContaAReceberCreate(_Campos):
    descricao: Descricao
    valor: Valor
    vencimento: date


class ContaAReceberPatch(_Campos):
    descricao: Descricao | None = None
    valor: Valor | None = None
    vencimento: date | None = None

    @field_validator("descricao", "valor", "vencimento", mode="before")
    @classmethod
    def nao_apagar_campo_obrigatorio(cls, valor: object) -> object:
        if valor is None:
            raise ValueError("Campo obrigatório.")
        return valor


class ContaAReceberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    descricao: str
    pagador: str | None
    valor: Decimal
    vencimento: date
    data_recebimento: date | None
