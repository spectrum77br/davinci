"""M-727: Financeiro › Contas (Pagar e Receber). As regras: services/financeiro_contas.py."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

TipoConta = Literal["pagar", "receber"]
Frequencia = Literal["semanal", "quinzenal", "mensal", "semestral", "anual"]
# Sem "maior que zero" aqui: a Pagar aceita zero e negativo (crédito), como a Contas a pagar de
# antes (M-575/a195081c); a Receber só maior que zero, como a Contas a receber de antes. A regra
# fica em services/financeiro_contas.conferir_valor.
Valor = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
Observacao = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
# M-1101: o Nº do documento (texto livre, até 60; o mesmo limite do CHECK da migration 0702).
NumeroDocumento = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
PARCELAS_MAX = 120
# M-1101 (6): a Situação da conta, calculada no servidor com o dia de Brasília.
Situacao = Literal["em_aberto", "vencendo_hoje", "vencida", "paga"]


class Parcelamento(BaseModel):
    """Nº de parcelas, o intervalo (só Mensal) e "O valor é": o Total (dividido; os centavos que
    sobram vão na última) ou o De cada parcela."""

    model_config = ConfigDict(extra="forbid")

    parcelas: int = Field(ge=2, le=PARCELAS_MAX)
    intervalo: Literal["mensal"] = "mensal"
    valor_e: Literal["total", "parcela"] = "total"


class Repeticao(BaseModel):
    """Frequência OU Parcelamento, um de cada vez. Nenhum = uma conta só (Parcela "—")."""

    model_config = ConfigDict(extra="forbid")

    frequencia: Frequencia | None = None
    parcelamento: Parcelamento | None = None

    @model_validator(mode="after")
    def um_de_cada_vez(self) -> "Repeticao":
        if self.frequencia and self.parcelamento:
            raise ValueError("Escolha Frequência ou Parcelamento, não os dois.")
        return self


class _Campos(BaseModel):
    """M-1101 (Financeiro passo 3, 18/12/2026): + Empresa, Categoria, Nº do documento, Mês de
    referência e Conta financeira prevista, todos OPCIONAIS aqui (a conta antiga segue editável sem
    eles). A M-1102 exige Empresa e Categoria só no Incluir (routers/financeiro_contas.incluir)."""

    model_config = ConfigDict(extra="forbid")

    centro_custo_id: UUID | None = None
    emissao: date | None = None
    observacao: Observacao | None = None
    valor: Valor | None = None
    company_id: UUID | None = None
    categoria_id: UUID | None = None
    numero_documento: NumeroDocumento | None = None
    # O Mês de referência: qualquer dia do mês vale e é gravado como o dia 1.
    competencia: date | None = None
    banco_id: UUID | None = None

    @field_validator("observacao", "numero_documento")
    @classmethod
    def vazio_e_nada(cls, v: str | None) -> str | None:
        return v or None

    @field_validator("competencia")
    @classmethod
    def dia_1(cls, v: date | None) -> date | None:
        return v.replace(day=1) if v else None


class ContaIn(_Campos):
    """O Incluir: o Fornecedor (Pagar) ou o Cliente (Receber) e o (1º) vencimento são
    obrigatórios."""

    agente_id: UUID
    vencimento: date
    repeticao: Repeticao | None = None


class ContaPatch(_Campos):
    """O editar de UMA conta (a posição na parcela/frequência não muda)."""

    agente_id: UUID | None = None
    vencimento: date | None = None

    @field_validator("agente_id", "vencimento", mode="before")
    @classmethod
    def nao_apagar_obrigatorios(cls, v: object) -> object:
        if v is None:
            raise ValueError("Campo obrigatório.")
        return v


class PreviaItem(BaseModel):
    parcela: str
    vencimento: date
    valor: Decimal | None = None


class PagamentoOut(BaseModel):
    """Para quem e como pagar: os dados do cadastro do Fornecedor (M-747)."""

    forma: Literal["pix", "transferencia"]
    chave_pix: str | None = None
    banco: str | None = None
    agencia: str | None = None
    conta: str | None = None
    documento: str | None = None


class VistoIn(BaseModel):
    """O que a janela do Pago mostrava: o valor, o Fornecedor e os dados de pagamento."""

    model_config = ConfigDict(extra="forbid")

    valor: Decimal | None
    agente_id: UUID | None
    pagamento: PagamentoOut | None


class PagoIn(BaseModel):
    """O botão Pago: o dia em que o pagamento foi feito; sem ele, hoje. Com `visto`, a baixa só
    entra se a conta ainda é a que a pessoa viu."""

    model_config = ConfigDict(extra="forbid")

    pago_em: date | None = None
    visto: VistoIn | None = None


class ContaOut(BaseModel):
    id: UUID
    tipo: TipoConta
    centro_custo_id: UUID | None = None
    centro_custo: str | None = None
    agente_id: UUID | None = None
    agente: str | None = None
    observacao: str | None = None
    emissao: date | None = None
    vencimento: date
    valor: Decimal | None = None
    parcela: str
    parcela_tipo: str
    parcela_numero: int | None = None
    parcela_total: int | None = None
    frequencia: str | None = None
    grupo_id: UUID | None = None
    origem: str | None = None
    # M-1101: os campos novos com os nomes (empresa = apelido; categoria = "Grupo › Nome"; a conta
    # financeira pelo nome), a Situação e o rótulo da origem ("Compras · EL06", "Reembolso"…; vazio
    # na conta à mão e nas copiadas das telas antigas). `origem_id` da conta de lote antiga
    # ('importacao_lote:<id>') = o id do lote.
    company_id: UUID | None = None
    empresa: str | None = None
    categoria_id: UUID | None = None
    categoria: str | None = None
    numero_documento: str | None = None
    competencia: date | None = None
    banco_id: UUID | None = None
    conta_financeira: str | None = None
    origem_id: UUID | None = None
    origem_rotulo: str | None = None
    situacao: Situacao
    # 15/12/2026, só na Pagar: como pagar, o motivo escrito no reembolso e a baixa.
    pagamento: PagamentoOut | None = None
    motivo: str | None = None
    pago_em: date | None = None
    pago_por: str | None = None
    created_at: datetime
    updated_at: datetime


# ──────── M-1101 (9): GET /api/financeiro/contas/opcoes — as listas da janela da conta ────────


class OpcaoEmpresa(BaseModel):
    id: UUID
    nome: str  # o apelido


class OpcaoCategoria(BaseModel):
    """Só as ATIVAS. `nome` = "Grupo › Nome" (sem grupo, só o nome).

    M-1115 (19/12/2026): o Grupo e o Tipo do cadastro (`grupo_id`, `grupo`, `tipo_id`, `tipo_nome`
    e `aparece_em`: a aba em que a categoria pode ser escolhida). O `tipo` de antes (a lista fixa,
    pelo "Aparece em": só Pagar = despesa, só Receber = receita, os dois = fora do resultado) fica
    até a tela nova (M-1116)."""

    id: UUID
    nome: str
    grupo_id: UUID | None = None
    grupo: str | None = None
    tipo_id: UUID
    tipo_nome: str
    aparece_em: Literal["pagar", "receber", "ambos"]
    tipo: Literal["despesa", "receita", "fora_resultado"]


class OpcaoContaFinanceira(BaseModel):
    """Só as ativas do tipo banco (as que a conta aceita), com a empresa."""

    id: UUID
    nome: str
    company_id: UUID | None = None
    empresa: str | None = None


class OpcaoParceiro(BaseModel):
    """Só os ATIVOS, sem PIX nem conta de banco; `modelo_categoria_id` = a Categoria sugerida do
    Parceiro modelo dele (M-1100)."""

    id: UUID
    nome: str
    modelo_categoria_id: UUID | None = None


class OpcoesOut(BaseModel):
    empresas: list[OpcaoEmpresa]
    categorias: list[OpcaoCategoria]
    contas_financeiras: list[OpcaoContaFinanceira]
    parceiros: list[OpcaoParceiro]
