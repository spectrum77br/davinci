from typing import Any
from uuid import UUID

from pydantic import BaseModel


class BancoIn(BaseModel):
    """POST e PATCH. Aceita qualquer valor: quem recusa é services/bancos.py, com a frase da tela
    (o 422 do FastAPI devolveria a agência e a conta digitadas)."""

    company_id: Any = None
    banco: Any = None
    agencia: Any = None
    conta: Any = None


class BancoOut(BaseModel):
    id: UUID
    company_id: UUID
    empresa: str
    banco: str
    agencia: str
    conta: str


class BancoOpcaoOut(BaseModel):
    """A lista de escolha: nunca leva agência, conta nem CNPJ. `empresa` só vai para o Consórcio."""

    id: UUID
    banco: str
    empresa: str | None = None
