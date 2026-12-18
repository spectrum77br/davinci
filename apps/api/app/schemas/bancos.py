from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class BancoIn(BaseModel):
    """POST e PATCH. Aceita qualquer valor: quem recusa é services/bancos.py, com a frase da tela
    (o 422 do FastAPI devolveria a agência e a conta digitadas).

    M-1067: os campos da conta financeira. `senha` é a senha extra, pedida só quando o saldo
    inicial ou a data do saldo mudam (nunca fica gravada nem vai para o Histórico)."""

    company_id: Any = None
    banco: Any = None
    agencia: Any = None
    conta: Any = None
    tipo: Any = None
    nome: Any = None
    saldo_inicial: Any = None
    data_saldo: Any = None
    ativa: Any = None
    plataforma: Any = None
    store_info_id: Any = None
    senha: Any = None


class ContaMarketplaceOut(BaseModel):
    """M-1067: uma conta de Cadastros › Contas ligada ao banco (store_info.banco_id)."""

    id: UUID
    nome: str
    plataforma: str
    arquivada: bool = False


class BancoOut(BaseModel):
    id: UUID
    company_id: UUID | None
    empresa: str | None
    banco: str | None
    agencia: str | None
    conta: str | None
    # M-1067: a conta financeira.
    tipo: str = "banco"
    nome: str = ""
    saldo_inicial: Decimal | None = None
    data_saldo: date | None = None
    ativa: bool = True
    plataforma: str | None = None
    store_info_id: UUID | None = None
    # Só na carteira: o nome da conta financeira do banco ligado à conta de marketplace dela
    # (store_info.banco_id); None = a conta não tem banco.
    saca_para: str | None = None
    # Só no banco: as contas de Cadastros › Contas ligadas a ele (as arquivadas também, marcadas).
    contas_marketplace: list[ContaMarketplaceOut] = Field(default_factory=list)


class BancoOpcaoOut(BaseModel):
    """A lista de escolha: nunca leva agência, conta nem CNPJ. `empresa` só vai para o Consórcio."""

    id: UUID
    banco: str
    empresa: str | None = None
