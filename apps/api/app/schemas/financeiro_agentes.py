"""M-726: o que entra e sai de Cadastros › Financeiro › Fornecedor / Cliente. M-1099 (18/12/2026):
um cadastro só, o Parceiro (o `papel` é só informação); entram `ativo` e `company_id` (Empresa do
grupo) e a lista traz A pagar e A receber. M-1100: o Parceiro modelo sem papel, com a Categoria
sugerida.

Os campos chegam como texto livre e são limpos aqui (espaços das pontas; vazio = sem valor). A
conferência que depende de mais de um campo (Tipo × CPF/CNPJ × Inscrição estadual) é feita na rota,
depois de juntar o que já está gravado com o que mudou (services/financeiro_agentes.conferir).
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.models.financeiro_contas import MODELO_NOME_MAX

Papel = Literal["fornecedor", "cliente"]
TipoPessoa = Literal["PJ", "PF"]
FormaPagamento = Literal["pix", "transferencia"]

Nome = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def _vazio_vira_nada(valor: object) -> object:
    if isinstance(valor, str):
        valor = valor.strip()
        return valor or None
    return valor


class _Campos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tipo_pessoa: TipoPessoa | None = None
    documento: Annotated[str, StringConstraints(max_length=30)] | None = None
    inscricao_estadual: Annotated[str, StringConstraints(max_length=30)] | None = None
    endereco: Annotated[str, StringConstraints(max_length=300)] | None = None
    email: Annotated[str, StringConstraints(max_length=200)] | None = None
    telefone: Annotated[str, StringConstraints(max_length=40)] | None = None
    contato: Annotated[str, StringConstraints(max_length=120)] | None = None
    # M-747: os dados de pagamento (só do Fornecedor; no Cliente a rota recusa).
    forma_pagamento: FormaPagamento | None = None
    chave_pix: Annotated[str, StringConstraints(max_length=140)] | None = None
    banco: Annotated[str, StringConstraints(max_length=80)] | None = None
    agencia: Annotated[str, StringConstraints(max_length=20)] | None = None
    conta: Annotated[str, StringConstraints(max_length=30)] | None = None
    # M-971: o Cliente modelo / Fornecedor modelo (do mesmo papel; a rota confere). null = sem
    # modelo. M-1100: o Parceiro modelo (qualquer um).
    modelo_id: UUID | None = None
    # M-1099: a Empresa do grupo (Cadastros › Empresas; null = nenhuma).
    company_id: UUID | None = None

    @field_validator(
        "tipo_pessoa",
        "documento",
        "inscricao_estadual",
        "endereco",
        "email",
        "telefone",
        "contato",
        "forma_pagamento",
        "chave_pix",
        "banco",
        "agencia",
        "conta",
        "modelo_id",
        "company_id",
        mode="before",
    )
    @classmethod
    def vazio(cls, valor: object) -> object:
        return _vazio_vira_nada(valor)


class AgenteCreate(_Campos):
    nome: Nome
    # M-1099: a caixinha Ativo (marcada ao incluir).
    ativo: bool = True


class AgentePatch(_Campos):
    nome: Nome | None = None
    ativo: bool | None = None

    @field_validator("nome", "ativo", mode="before")
    @classmethod
    def nome_obrigatorio(cls, valor: object) -> object:
        if valor is None:
            raise ValueError("Campo obrigatório.")
        return valor


class AgenteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # M-1099: só informação (o cadastro de onde veio); vazio no parceiro novo.
    papel: Papel | None = None
    nome: str
    tipo_pessoa: TipoPessoa | None
    documento: str | None
    inscricao_estadual: str | None
    endereco: str | None
    email: str | None
    telefone: str | None
    contato: str | None
    forma_pagamento: FormaPagamento | None = None
    chave_pix: str | None = None
    banco: str | None = None
    agencia: str | None = None
    conta: str | None = None
    com_dados_de_pagamento: bool = False
    # M-971: o modelo do cadastro e o nome dele (a lista traz junto; null = sem modelo, "—").
    modelo_id: UUID | None = None
    modelo_nome: str | None = None
    # M-1100: a Categoria sugerida do modelo (a janela Incluir da conta preenche a Categoria).
    modelo_categoria_id: UUID | None = None
    # M-1099: Ativo, a Empresa do grupo (o id e o apelido) e as somas das contas em aberto (null =
    # nenhuma conta, "—" na tela; a Receber soma todas até o passo 4).
    ativo: bool = True
    company_id: UUID | None = None
    empresa_nome: str | None = None
    a_pagar: Decimal | None = None
    a_receber: Decimal | None = None
    created_at: datetime
    updated_at: datetime


# M-971 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo.
NomeModelo = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MODELO_NOME_MAX)
]


class ModeloIn(BaseModel):
    """M-1100: o Nome e a Categoria sugerida (opcional; null = sem). No PATCH a categoria só muda
    se vier."""

    model_config = ConfigDict(extra="forbid")

    nome: NomeModelo
    categoria_id: UUID | None = None

    @field_validator("categoria_id", mode="before")
    @classmethod
    def vazio(cls, valor: object) -> object:
        return _vazio_vira_nada(valor)


class ModeloOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nome: str
    # M-1100: a Categoria sugerida e o nome com o grupo ("Compras › IMPORTADO"; null = "—").
    categoria_id: UUID | None = None
    categoria_nome: str | None = None
    # Quantos parceiros usam o modelo (o Excel e a lixeira).
    usos: int = 0
    created_at: datetime
    updated_at: datetime
