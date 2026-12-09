from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

Servico = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ValorFatura = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]


class FaturaOut(BaseModel):
    id: UUID
    servico: str
    detalhes: str | None = None
    plano: str | None = None
    valor: Decimal | None = None
    data_vencimento: date
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class FaturaCreate(BaseModel):
    servico: Servico
    detalhes: str | None = None
    plano: str | None = None
    valor: ValorFatura | None = None
    data_vencimento: date


class FaturaPatch(BaseModel):
    servico: Servico | None = None
    detalhes: str | None = None
    plano: str | None = None
    valor: ValorFatura | None = None
    data_vencimento: date | None = None

    @field_validator("servico", "data_vencimento", mode="before")
    @classmethod
    def nao_apagar_obrigatorios(cls, valor: object) -> object:
        if valor is None:
            raise ValueError("Campo obrigatório.")
        return valor
