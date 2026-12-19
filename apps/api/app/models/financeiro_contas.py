"""Financeiro: os cadastros de Fornecedor e Cliente (M-726) e as Contas (M-727), Prévia 137,
10/12/2026.

Cadastros › Financeiro › Fornecedor e › Cliente. Os dois são iguais: uma tabela só
(`financeiro_agentes`), separada pelo `papel`. É o "Agente" da Contas (Pagar/Receber) e da aba
Gerente da Contas.

- `tipo_pessoa`: 'PJ' (pessoa jurídica) ou 'PF' (pessoa física); vazio nos nomes da carga inicial
  (não se inventa dado).
- `documento`: CNPJ (PJ, 14, aceita o alfanumérico) ou CPF (PF, 11), sem pontuação.
- `inscricao_estadual`: só PJ — números ou "isento".
- `origem`: 'carga_m726' nos nomes criados pela carga inicial (scripts/financeiro_carga.py), para o
  --desfazer achar só o que ela criou; vazio no que a tela cria.
- M-747 (Prévia 142, 11/12/2026): o Fornecedor ganha `forma_pagamento` ('pix' ou 'transferencia'),
  `chave_pix`, `banco`, `agencia` e `conta` (opcionais no cadastro; "com dados de pagamento" =
  `com_dados_de_pagamento`). O Cliente nasce com as 4 plataformas (`origem` 'carga_m747').

M-727: Financeiro › Contas (abas Pagar e Receber) numa tabela só (`financeiro_contas`), separada
pelo `tipo`. Cada linha é UMA conta; o Parcelamento e a Frequência lançam várias de uma vez (o mesmo
`grupo_id`), cada uma com a sua posição:
- `parcela_tipo` 'so_conta' (Parcela "—"), 'parcelamento' ("3/12") ou 'frequencia' ("Pagamento
  mensal · dez.26", o texto sai do vencimento: services/financeiro_contas.rotulo_parcela);
- `agente_id`: o Fornecedor (Pagar) ou o Cliente (Receber) do cadastro da M-726 — o papel certo é
  conferido no servidor; RESTRICT: o cadastro usado não sai;
- `centro_custo_id`: Cadastros › Centro de custo; RESTRICT (o centro em uso não sai);
- `origem`: 'fatura' ou 'conta_a_receber' nas contas copiadas das telas antigas pela carga (o `id`
  é o mesmo da linha de lá); 'reembolso' na conta gerada por um reembolso (M-750, com o
  `reembolso_id`); 'manutencao' (M-865) e 'devolucao' (M-867) nas lançadas pelo botão Financeiro da
  Pedidos; vazio no que a tela cria.
- `pago_em` e `pago_por` (15/12/2026, migration 0656): a BAIXA da conta a pagar (o botão Pago da
  aba Pagar). Vazio = em aberto. A conta paga não se edita, não se exclui e não se estorna: antes
  é preciso desfazer o Pago.

M-1093 (Financeiro fase 2, 17/12/2026): Cadastros › Financeiro › Categoria (`financeiro_categorias`,
a classe FinanceiroCategoria no fim deste arquivo). M-1101 (passo 3, migration 0702): ligada à
conta.

M-1099 (Financeiro passo 3, 18/12/2026, migration 0700): Fornecedor e Cliente viraram um cadastro
só,
o PARCEIRO (Cadastros › Financeiro › Parceiro). O `papel` não separa mais nada: fica só como
informação (vazio no que a tela nova grava); nome e CPF/CNPJ não se repetem na tabela inteira; o
parceiro ganha `ativo` e `company_id` ("Empresa do grupo"). M-1100 (migration 0701): o Parceiro
modelo também sem papel, com a Categoria sugerida (`categoria_id`).

M-1101 (Financeiro passo 3, 18/12/2026, migration 0702): a conta ganha Empresa (`company_id`),
Categoria (`categoria_id`), Nº do documento (`numero_documento`, até 60), Mês de referência
(`competencia`, sempre o dia 1) e Conta financeira prevista (`banco_id`), todos opcionais no banco
(a conta antiga fica sem), e `origem_id` (o id do que gerou a conta, par com `origem`; sem FK).

M-1107 (migration 0704): as junções lançam pela porta única (services/financeiro_lancar
.criar_conta) com origem + origem_id — Reembolso = o reembolso, Compras e DUIMP = o lote,
Comissão = a foto do mês; as outras seguem pela tabela delas. A conta de lote antiga
('importacao_lote:<id>') virou 'compras' + o id; a de reembolso ganhou origem_id = reembolso_id.
Índice único parcial (origem, origem_id, tipo, parcela) onde há origem_id.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

PAPEIS = ("fornecedor", "cliente")
TIPOS_PESSOA = ("PJ", "PF")
# M-747 (Prévia 142, Parte B, 11/12/2026): os dados de pagamento do Fornecedor. Com PIX vale a
# Chave PIX; com Transferência, Banco, Agência e Conta (o campo que não vale fica vazio).
FORMAS_PAGAMENTO = ("pix", "transferencia")
MODELO_NOME_MAX = 60


class FinanceiroAgenteModelo(Base, TimestampMixin):
    """M-971 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e › Fornecedor
    modelo. M-1100 (18/12/2026, migration 0701): um cadastro só, o PARCEIRO MODELO (Cadastros ›
    Financeiro › Parceiro modelo), sem papel.

    Nome obrigatório, até 60, único na tabela sem diferenciar maiúscula ("Loja" e "loja" são o
    mesmo). O modelo usado por algum parceiro não sai (RESTRICT em `FinanceiroAgente.modelo_id`; a
    rota recusa antes, dizendo quantos usam). Excluir APAGA de vez.

    M-1100: `categoria_id` = a "Categoria sugerida" (Cadastros › Financeiro › Categoria, opcional;
    RESTRICT: a categoria usada por um modelo não sai, só se desativa). A janela Incluir da conta
    preenche a Categoria com ela."""

    __tablename__ = "financeiro_agente_modelos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {MODELO_NOME_MAX}", name="nome_tamanho"),
        Index("uq_financeiro_agente_modelos_nome", text("lower(nome)"), unique=True),
        Index("ix_financeiro_agente_modelos_categoria_id", "categoria_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    categoria_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categorias.id", ondelete="RESTRICT"),
        nullable=True,
    )


class FinanceiroAgente(Base, TimestampMixin):
    """O Parceiro (M-1099): quem paga ou recebe conta. `papel` ('fornecedor' | 'cliente' | vazio)
    é só a informação de onde ele nasceu; nada filtra por ele. Nome (sem diferenciar maiúscula) e
    CPF/CNPJ não se repetem na tabela. `ativo` falso tira o parceiro das listas de escolha (o que já
    aponta para ele continua); `company_id` = a Empresa do grupo (Cadastros › Empresas) que este
    parceiro é, opcional (RESTRICT: a empresa que é parceiro não sai)."""

    __tablename__ = "financeiro_agentes"
    __table_args__ = (
        CheckConstraint(
            "tipo_pessoa IS NULL OR tipo_pessoa IN ('PJ', 'PF')", name="tipo_pessoa_valido"
        ),
        CheckConstraint("inscricao_estadual IS NULL OR tipo_pessoa = 'PJ'", name="ie_so_pj"),
        CheckConstraint(
            "forma_pagamento IS NULL OR forma_pagamento IN ('pix', 'transferencia')",
            name="forma_pagamento_valida",
        ),
        Index("uq_financeiro_agentes_nome", text("lower(nome)"), unique=True),
        Index(
            "uq_financeiro_agentes_documento",
            "documento",
            unique=True,
            postgresql_where=text("documento IS NOT NULL"),
        ),
        Index("ix_financeiro_agentes_modelo_id", "modelo_id"),
        Index("ix_financeiro_agentes_company_id", "company_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # M-1099: só informação (o cadastro de onde veio); vazio no que a tela do Parceiro grava.
    papel: Mapped[str | None] = mapped_column(Text, nullable=True)
    nome: Mapped[str] = mapped_column(Text)
    tipo_pessoa: Mapped[str | None] = mapped_column(Text)
    documento: Mapped[str | None] = mapped_column(Text)
    inscricao_estadual: Mapped[str | None] = mapped_column(Text)
    endereco: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    telefone: Mapped[str | None] = mapped_column(Text)
    contato: Mapped[str | None] = mapped_column(Text)
    origem: Mapped[str | None] = mapped_column(Text)
    forma_pagamento: Mapped[str | None] = mapped_column(Text)
    chave_pix: Mapped[str | None] = mapped_column(Text)
    banco: Mapped[str | None] = mapped_column(Text)
    agencia: Mapped[str | None] = mapped_column(Text)
    conta: Mapped[str | None] = mapped_column(Text)
    # M-971: o Cliente modelo / Fornecedor modelo (do MESMO papel, conferido na rota). Vazio = sem
    # modelo ("—" na tela); RESTRICT: o modelo em uso não sai.
    modelo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agente_modelos.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # M-1099 (migration 0700): Ativo (padrão sim) e a Empresa do grupo (opcional).
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
    )

    @property
    def com_dados_de_pagamento(self) -> bool:
        """M-747, a REGRA "com dados de pagamento" (só ele recebe conta a pagar de reembolso,
        M-750): CPF/CNPJ e Forma preenchidos e, além deles, a Chave PIX (PIX) ou Banco, Agência e
        Conta (Transferência)."""
        if not self.documento:
            return False
        if self.forma_pagamento == "pix":
            return bool(self.chave_pix)
        if self.forma_pagamento == "transferencia":
            return bool(self.banco and self.agencia and self.conta)
        return False


TIPOS_CONTA = ("pagar", "receber")
PARCELA_TIPOS = ("so_conta", "parcelamento", "frequencia")
FREQUENCIAS = ("semanal", "quinzenal", "mensal", "semestral", "anual")
# O papel do cadastro de cada aba. M-1099: só informação (a conta aceita qualquer parceiro).
PAPEL_DO_TIPO = {"pagar": "fornecedor", "receber": "cliente"}
# M-1101: o Nº do documento (texto livre, até 60).
NUMERO_DOCUMENTO_MAX = 60


class FinanceiroConta(Base, TimestampMixin):
    __tablename__ = "financeiro_contas"
    __table_args__ = (
        CheckConstraint("tipo IN ('pagar', 'receber')", name="tipo_valido"),
        CheckConstraint(
            "(parcela_tipo = 'so_conta' AND parcela_numero IS NULL AND parcela_total IS NULL"
            " AND frequencia IS NULL)"
            " OR (parcela_tipo = 'parcelamento' AND frequencia IS NULL"
            " AND parcela_numero IS NOT NULL AND parcela_total IS NOT NULL"
            " AND parcela_numero BETWEEN 1 AND parcela_total)"
            " OR (parcela_tipo = 'frequencia' AND frequencia IS NOT NULL"
            " AND frequencia IN ('semanal', 'quinzenal', 'mensal', 'semestral', 'anual')"
            " AND parcela_numero IS NOT NULL AND parcela_total IS NOT NULL"
            " AND parcela_numero BETWEEN 1 AND parcela_total)",
            name="parcela_coerente",
        ),
        CheckConstraint("pago_em IS NULL OR tipo = 'pagar'", name="pago_so_a_pagar"),
        # M-1101 (migration 0702): o Mês de referência é sempre o dia 1 do mês.
        CheckConstraint(
            "competencia IS NULL OR extract(day FROM competencia) = 1", name="competencia_dia_1"
        ),
        CheckConstraint(
            f"numero_documento IS NULL OR length(numero_documento) <= {NUMERO_DOCUMENTO_MAX}",
            name="numero_documento_tamanho",
        ),
        Index(
            "uq_financeiro_contas_reembolso_id",
            "reembolso_id",
            unique=True,
            postgresql_where=text("reembolso_id IS NOT NULL"),
        ),
        Index(
            "uq_financeiro_contas_lancar_chave",
            "lancar_chave",
            unique=True,
            postgresql_where=text("lancar_chave IS NOT NULL"),
        ),
        # M-1107 (migration 0704): o mesmo origem + origem_id não lança duas vezes (as parcelas de
        # um lançamento têm números diferentes).
        Index(
            "uq_financeiro_contas_origem_id",
            "origem",
            "origem_id",
            "tipo",
            text("COALESCE(parcela_numero, 0)"),
            unique=True,
            postgresql_where=text("origem_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    tipo: Mapped[str] = mapped_column(Text)
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("centros_custo.id", ondelete="RESTRICT"), index=True
    )
    agente_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("financeiro_agentes.id", ondelete="RESTRICT"), index=True
    )
    observacao: Mapped[str | None] = mapped_column(Text)
    emissao: Mapped[date | None] = mapped_column(Date)
    vencimento: Mapped[date] = mapped_column(Date, index=True)
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    parcela_tipo: Mapped[str] = mapped_column(Text, default="so_conta", server_default="so_conta")
    parcela_numero: Mapped[int | None] = mapped_column(Integer)
    parcela_total: Mapped[int | None] = mapped_column(Integer)
    frequencia: Mapped[str | None] = mapped_column(Text)
    grupo_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), index=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    origem: Mapped[str | None] = mapped_column(Text)
    pago_em: Mapped[date | None] = mapped_column(Date)
    pago_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # M-750 (Prévia 142, Parte E): a conta gerada por um reembolso (`origem` 'reembolso') guarda o
    # id dele (tabela `reembolsos`; sem FK de volta: o reembolso com conta não é excluído, e é ele
    # que aponta para a conta, com SET NULL). Um reembolso tem no máximo uma conta.
    reembolso_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    # M-865 (14/12/2026, migration 0649): a conta lançada pelo botão Financeiro de outra tabela
    # (services/financeiro_lancar) guarda a chave do envio da tela (Idempotency-Key) e a impressão
    # do corpo: o 2º clique devolve esta conta, e a mesma chave com outro corpo é recusada.
    lancar_chave: Mapped[str | None] = mapped_column(Text)
    lancar_assinatura: Mapped[str | None] = mapped_column(Text)
    # M-1101 (Financeiro passo 3, 18/12/2026, migration 0702). As três chaves são RESTRICT: a
    # empresa, a categoria e a conta financeira usadas numa conta não saem.
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id", ondelete="RESTRICT"), index=True
    )
    categoria_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categorias.id", ondelete="RESTRICT"),
        index=True,
    )
    numero_documento: Mapped[str | None] = mapped_column(Text)
    competencia: Mapped[date | None] = mapped_column(Date)
    # A Conta financeira prevista (Cadastros › Banco, M-1067): de onde se espera pagar/receber.
    banco_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("bancos.id", ondelete="RESTRICT"), index=True
    )
    # O id do que gerou a conta (o lote, o reembolso…), par com `origem`. Sem FK: cada origem é de
    # uma tabela. As junções gravam (pedido próprio); a conta à mão fica sem.
    origem_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))


# M-1093 (Financeiro fase 2, 17/12/2026): os tipos da categoria financeira, a lista fixa de antes.
# M-1115 (19/12/2026): o Tipo virou cadastro (FinanceiroCategoriaTipo); a coluna `tipo` da categoria
# ficou guardada, sem uso, para a migration 0711 poder voltar. 'fora_resultado' = não entra no
# resultado (compra de mercadoria, consórcio, financiamento, investimento, retirada…).
TIPOS_CATEGORIA = ("despesa", "receita", "fora_resultado")
CATEGORIA_NOME_MAX = 100
# A "falta de grupo" no índice único do nome: as categorias sem grupo disputam o nome entre si.
SEM_GRUPO = "00000000-0000-0000-0000-000000000000"

# M-1115: o "Aparece em" do Tipo (em que aba a categoria dele pode ser escolhida) e o efeito no
# lucro (para o balancete que vem depois).
APARECE_EM = ("pagar", "receber", "ambos")
EFEITOS = ("aumenta", "diminui", "nao_entra")
# Os lados (Pagar, Receber) de cada "Aparece em".
LADOS = {"pagar": ("pagar",), "receber": ("receber",), "ambos": ("pagar", "receber")}
# O tipo da lista fixa de antes que cada "Aparece em" quer dizer (a tela de antes agrupa e filtra
# por ele, e o downgrade da 0711 volta por ele): só Pagar = despesa, só Receber = receita, os dois =
# fora do resultado. Os três tipos da carga batem: Despesa (pagar), Receita (receber), Fora do
# resultado (ambos).
TIPO_ANTIGO = {"pagar": "despesa", "receber": "receita", "ambos": "fora_resultado"}


class FinanceiroCategoriaGrupo(Base, TimestampMixin):
    """M-1115 (Prévia 201, aprovada pelo dono em 19/12/2026): o Grupo da categoria financeira, um
    cadastro próprio (antes era outra categoria, pelo `parent_id`).

    - `nome`: obrigatório, até 100, único sem diferenciar maiúscula.
    - `ativo`: padrão sim. O grupo em uso (com categoria) não sai: se desativa. O inativo some das
      listas de escolha; a categoria que já tem continua com ele.

    Carga (migration 0711): um grupo para cada categoria que tinha categorias dentro. O Histórico
    grava pelo gatilho."""

    __tablename__ = "financeiro_categoria_grupos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {CATEGORIA_NOME_MAX}", name="nome_tamanho"),
        Index("uq_financeiro_categoria_grupos_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class FinanceiroCategoriaTipo(Base, TimestampMixin):
    """M-1115 (Prévia 201, aprovada pelo dono em 19/12/2026): o Tipo da categoria financeira, um
    cadastro próprio (antes era a lista fixa 'despesa' | 'receita' | 'fora_resultado').

    - `nome`: como o do Grupo (obrigatório, até 100, único sem diferenciar maiúscula).
    - `aparece_em`: 'pagar' | 'receber' | 'ambos' (obrigatório): em que aba a categoria do tipo pode
      ser escolhida (conta a pagar/receber e Regra de lançamento).
    - `efeito`: 'aumenta' | 'diminui' | 'nao_entra' (obrigatório): o efeito no lucro, para o
      balancete que vem depois.
    - `ativo`: como o do Grupo.

    Carga (migration 0711): Despesa (pagar, diminui), Fora do resultado (ambos, não entra) e Receita
    (receber, aumenta). O Histórico grava pelo gatilho."""

    __tablename__ = "financeiro_categoria_tipos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {CATEGORIA_NOME_MAX}", name="nome_tamanho"),
        CheckConstraint("aparece_em IN ('pagar', 'receber', 'ambos')", name="aparece_em_valido"),
        CheckConstraint("efeito IN ('aumenta', 'diminui', 'nao_entra')", name="efeito_valido"),
        Index("uq_financeiro_categoria_tipos_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    aparece_em: Mapped[str] = mapped_column(Text, nullable=False)
    efeito: Mapped[str] = mapped_column(Text, nullable=False)
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class FinanceiroCategoria(Base, TimestampMixin):
    """M-1093 (Financeiro fase 2, prévia 188 aprovada pelo dono em 17/12/2026): Cadastros ›
    Financeiro › Categoria, a categoria financeira (o plano de contas).

    - `nome`: obrigatório, até 100; único dentro do mesmo grupo sem diferenciar maiúscula ("Frete"
      sem grupo e "FRETE" dentro de Transporte podem; dois "Frete" sem grupo, não).
    - `grupo_id` (M-1115, migration 0711): o Grupo (FinanceiroCategoriaGrupo), opcional. RESTRICT:
      o grupo em uso não sai.
    - `tipo_id` (M-1115): o Tipo (FinanceiroCategoriaTipo), obrigatório. RESTRICT. A categoria não
      precisa ter o tipo das outras do grupo (IMOBILIZADO (ATIVO), dentro de Material, é fora do
      resultado).
    - `ativa`: padrão sim. A categoria que não pode sair (em uso) se desativa.
    - `bling_id`: o código da categoria no Bling (as 64 da carga única,
      scripts/financeiro_categorias_carga.py); opcional e único. A tela não mostra nem grava.
    - `parent_id_antigo` e `tipo_antigo` (as colunas `parent_id` e `tipo`): o grupo (outra
      categoria) e o tipo da lista fixa de ANTES da M-1115. Ficam guardados como estavam na
      migration 0711, sem uso (nem FK) — o downgrade da 0711 os refaz a partir do grupo e do tipo.

    M-1101 (fase 3, migration 0702): a conta a pagar/receber aponta para ela (`categoria_id`,
    RESTRICT: a categoria em uso se desativa). O Histórico grava pelo gatilho (migration 0699)."""

    __tablename__ = "financeiro_categorias"
    __table_args__ = (
        CheckConstraint("tipo IN ('despesa', 'receita', 'fora_resultado')", name="tipo_valido"),
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {CATEGORIA_NOME_MAX}", name="nome_tamanho"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="grupo_outra"),
        Index(
            "uq_financeiro_categorias_grupo_nome",
            text(f"coalesce(grupo_id, '{SEM_GRUPO}'::uuid)"),
            text("lower(nome)"),
            unique=True,
        ),
        Index(
            "uq_financeiro_categorias_bling_id",
            "bling_id",
            unique=True,
            postgresql_where=text("bling_id IS NOT NULL"),
        ),
        Index("ix_financeiro_categorias_parent_id", "parent_id"),
        Index("ix_financeiro_categorias_grupo_id", "grupo_id"),
        Index("ix_financeiro_categorias_tipo_id", "tipo_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    grupo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categoria_grupos.id", ondelete="RESTRICT"),
        nullable=True,
    )
    tipo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categoria_tipos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    bling_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Guardados da lista fixa de antes (sem uso; ver o docstring).
    parent_id_antigo: Mapped[UUID | None] = mapped_column(
        "parent_id", PG_UUID(as_uuid=True), nullable=True
    )
    tipo_antigo: Mapped[str | None] = mapped_column("tipo", Text, nullable=True)
