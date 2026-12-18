"""Importação — controle de pedidos de importação (malas / China).

Schema follows the financeiro pattern: no user_id / company_id, the
data is org-wide and gated at the API by the `importacao` permission.

See migration 0088_importacao_tables for table comments.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class ImportConfig(Base, TimestampMixin):
    """Parâmetros da fórmula de reposição POR CATEGORIA (migration 0132).

    Antes era singleton (id=1) com tempo_reposicao/tempo_estoque globais
    — o valor da mala vazava pro celular. Agora uma row por categoria
    (mala/celular/eletro), espelhando o padrão de ImportCotacaoParams.
    """
    __tablename__ = "import_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, unique=True, index=True,
    )
    tempo_reposicao: Mapped[int] = mapped_column(Integer, nullable=False, default=150)
    tempo_estoque: Mapped[int] = mapped_column(Integer, nullable=False, default=60)


class ImportProduct(Base, TimestampMixin):
    __tablename__ = "import_products"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    fornecedor: Mapped[str | None] = mapped_column(String(100), nullable=True)
    modelo_china: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cor_china: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fechamento: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # TSA = count of TSA locks on the suitcase (1, 2, 3) or NULL for none.
    # v1 stored this as a boolean — migration 0090 widened to integer
    # because the operator distinguishes between "no TSA" and "1 cadeado".
    tsa: Mapped[int | None] = mapped_column(Integer, nullable=True)
    modelo_bling: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sku: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    cor: Mapped[str | None] = mapped_column(String(50), nullable=True)
    custo_bling: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"))
    # Manual-fill fields — Bling sync is a future epic.
    estoque_bling: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consumo_diario: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    maior_media_30d: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    # Número da DUIMP do despacho, digitado à mão pelo operador.
    duimp: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migration 0226: NCM do produto, digitado à mão (coluna depois da DUIMP
    # na tela Importação). Usado pelo faturador com ncm_fonte='importacao';
    # NULL = sem NCM próprio (a nota cai no NCM padrão do faturador).
    ncm: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Bling sync state — NULL = never marked, 'pending' = operator
    # clicked "Enviar pro Bling" (worker enfileirado), 'sent' = produto
    # simples criado no Bling com sucesso, 'error' = última tentativa
    # falhou. Worker em `app.services.import_product_bling_create`.
    bling_sync_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bling_sync_marked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Fase real (migration 0102): rastreio completo do ciclo.
    bling_product_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    bling_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    bling_sync_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    bling_sync_done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # ── Cotação (aba Cotação do Celular, migration 0119) ───────────
    # valor_usd: custo unitário em USD (operador preenche).
    # valor_brl_realizado: valor R$ pago em pedidos anteriores
    #   (operador preenche, serve de comparação com previsto).
    # frete_type: 'regular' | 'swap' | 'acessorios' — define
    #   qual frete_pct usar na fórmula do previsto. Default 'regular'.
    # `valor_brl_previsto` NÃO é coluna — é calculado em tempo real no
    # frontend a partir desses + ImportCotacaoParams.
    valor_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    valor_brl_realizado: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    frete_type: Mapped[str | None] = mapped_column(String(20), nullable=True, default="regular")
    # Nota: `custo_realizado` NÃO é coluna — foi adicionado na migration
    # 0122 e dropado na 0123. É computed no GET /products como média
    # ponderada Σ(qty × custoBRL_lote) / Σ(qty) dos ImportLoteItem do
    # produto. ImportProductOut.custo_realizado é populado pelo router.


class ImportCotacaoParams(Base, TimestampMixin):
    """Parâmetros globais da aba Cotação por categoria. Seed inicial só
    pra celular (migration 0119) com defaults validados pelo operador;
    mala/eletro podem ter sua linha futura."""
    __tablename__ = "import_cotacao_params"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, unique=True, index=True,
    )
    taxa_cambio: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), nullable=False, default=Decimal("5.10"),
    )
    frete_regular_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), nullable=False, default=Decimal("0.16"),
    )
    frete_swap_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), nullable=False, default=Decimal("0.06"),
    )
    frete_acessorios_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), nullable=False, default=Decimal("0.20"),
    )
    adicional: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("12.00"),
    )


class ComprasSimulador(Base, TimestampMixin):
    """M-987 (Prévia 157, Parte A; 16/12/2026): o Simulador de importação de Compras, UMA linha
    só (id = 1), o MESMO para Celular, Eletro e Mala (decisão do dono). Os valores de fábrica
    (migration 0680) são os da planilha de cotação 67why AF2 do dono.

    Alíquotas em FRAÇÃO (0,18 = 18%). Frete nacional em R$ e inspeção em US$: para a conta
    (services/simulacao_pdf.calcular) o frete vira US$ (÷ câmbio) e a inspeção vira R$ (× câmbio).

    O câmbio do dia é o PTAX de venda do Banco Central (services/compras_simulador), buscado
    sozinho e NUNCA misturado com o de Compras (a Taxa de cada lote e import_cotacao_params).
    `cambio_buscado_em` = a última tentativa de busca (deu certo ou não), para não repetir a cada
    leitura no fim de semana, quando o PTAX do dia não existe."""

    __tablename__ = "compras_simulador"
    __table_args__ = (CheckConstraint("id = 1", name="uma_linha"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    frete_seguro_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    frete_nacional_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    inspecao_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    aliquota_ii: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_ipi: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_pis: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_cofins: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_afrmm: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    armazenagem_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    corretagem_cambio_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    despachante_honorarios_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    despachante_sda_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    taxa_bl_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    taxa_siscomex_brl: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    aliquota_icms: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_impostos_fed: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_taxas_gerais: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    aliquota_intermediacao: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    cambio_dia: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    data_cambio: Mapped[date | None] = mapped_column(Date, nullable=True)
    cambio_buscado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ImportLote(Base, TimestampMixin):
    __tablename__ = "import_lotes"
    __table_args__ = (
        CheckConstraint(
            "pagamento_destino IS NULL OR pagamento_destino IN ('frete', 'contas', 'antes')",
            name="pagamento_destino_valido",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    nome: Mapped[str] = mapped_column(String(50), nullable=False)
    abertura: Mapped[date] = mapped_column(Date, nullable=False)
    fechamento: Mapped[date | None] = mapped_column(Date, nullable=True)
    realizado: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0"))
    # Aba Frete do Celular (migration 0120). Não exigidos pra mala — ficam
    # NULL e a aba Frete da mala (se existir no futuro) decide se usa.
    transportadora: Mapped[str | None] = mapped_column(String(100), nullable=True)
    obs: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Override do `previsto` computed (migration 0121). Quando NULL,
    # _enrich_lote calcula via SUM(qty × custo_bling) — Mala usa assim.
    # Quando setado, sobrescreve — Celular permite operador editar
    # diretamente no header de lote ativo.
    previsto_manual: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # Params da fórmula do "custo BRL" do body, POR LOTE (migration 0122).
    # Celular: prefilled da ImportCotacaoParams na criação; operador edita
    # por lote (taxa/frete podem variar entre remessas). Mala: NULL.
    taxa: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    frete_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    adicional: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Simulação + DI (migration 0214): PDF da simulação anexada ao lote,
    # nº/PDF da DI anexados manualmente e o estado do pagamento (no Bling até a
    # M-1109; desde ela, em Contas › Pagar: destino "contas" e conta_ids).
    simulacao_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    di_numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    di_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    di_pdf_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    di_pagamento: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # M-753 (Prévia 143, 11/12/2026, migration 0623): o Fornecedor do lote (Cadastros › Financeiro ›
    # Fornecedor, M-726) e para onde foi o pagamento ao fechar: 'frete' (fica na aba Frete, como
    # sempre) ou 'contas' (lançado na Contas › Pagar; o lote sai da aba Frete). Vazio nos lotes de
    # antes: continuam na aba Frete.
    fornecedor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agentes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    pagamento_destino: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-1105 (18/12/2026, migration 0703): a "Empresa compradora" do lote (a empresa das contas da
    # Compras e da DUIMP, na Regra de lançamento); opcional. RESTRICT: a empresa usada aqui não sai.
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )


class ImportLoteItem(Base, TimestampMixin):
    __tablename__ = "import_lote_items"
    __table_args__ = (
        UniqueConstraint("lote_id", "product_id", name="uq_import_lote_items_lote_product"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lote_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_lotes.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Aba Frete do Celular (migration 0120). FALSE por default. Não toca
    # em items existentes (TRUE só após operador marcar manualmente).
    pago: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE"),
    )
    # Aba Importação Celular (migration 0122). Valor unitário em USD do
    # produto NAQUELE LOTE — mesmo produto em lotes diferentes pode ter
    # valor distinto (remessas com câmbio/preço diferentes).
    # `ImportProduct.valor_usd` (etapa 3) continua existindo: é a
    # referência global usada pela aba Cotação. Frontend usa item.valor_usd
    # quando há lote selecionado; cai pro produto.valor_usd como default.
    valor_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Migration 0128. Custo BRL unitário manual — usado quando o lote
    # não tem taxa/frete_pct (ex: I48, acessórios em massa sem
    # transportadora regular). Nesse caso a fórmula valor_usd × taxa
    # × (1+frete) + adicional não se aplica e o operador digita o
    # custo BRL direto. Quando o lote TEM taxa/frete, é ignorado.
    custo_manual: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Migration 0136. Rastreio da entrada de estoque no Bling disparada
    # ao fechar o lote (categoria 'celular'). status: NULL | 'pending'
    # | 'sent' | 'error' | 'skipped'. `pushed_at` preenchido => job
    # pula em re-execuções (idempotente).
    bling_stock_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bling_stock_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    bling_stock_pushed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Migration 0138. Override do SKU destino da entrada de estoque no
    # Bling. NULL = vai pro SKU do ImportProduct (default); preenchido =
    # operador escolheu redirecionar (ex.: i203.sa → i203.sp). Só celular
    # usa — frontend só expõe o dropdown nessa categoria.
    bling_stock_target_sku: Mapped[str | None] = mapped_column(
        String(50), nullable=True,
    )


class ImportLoteDivisao(Base, TimestampMixin):
    """M-739 (migration 0604): a divisão do lote fechado entre os armazéns — uma linha por item e
    armazém, com a quantidade que entra ali e a situação da Entrada no Estoque do DaVinci
    ('pendente' | 'lancada' | 'erro'). `entrada` = o número da Entrada (E123), a lançada aqui ou
    a que já existia à mão com a observação do lote. Reabrir o lote não apaga: a parte lançada
    não é lançada de novo."""

    __tablename__ = "import_lote_divisoes"
    __table_args__ = (
        UniqueConstraint("item_id", "armazem", name="uq_import_lote_divisoes_item_armazem"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lote_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_lotes.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_lote_items.id", ondelete="CASCADE"),
        nullable=False,
    )
    armazem: Mapped[str] = mapped_column(String(20), nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    situacao: Mapped[str] = mapped_column(
        String(12), nullable=False, default="pendente", server_default=text("'pendente'"),
    )
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    entrada: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lancado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ImportResumo(Base):
    """Lançamentos financeiros: auto-criados ao fechar um lote +
    inserções manuais (devoluções, ajustes)."""
    __tablename__ = "import_resumo"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    data: Mapped[date] = mapped_column(Date, nullable=False)
    lote_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_lotes.id", ondelete="SET NULL"),
        nullable=True,
    )
    lote_nome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    saldo: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0"))
    obs: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Setado em "ajuste manual de frete" (aba Frete > botão Ajuste). Quando
    # NÃO null, a linha aparece na agregação da aba Frete; quando null,
    # é só um lançamento avulso normal (aba Resumo, etapas anteriores).
    transportadora: Mapped[str | None] = mapped_column(String(100), nullable=True)


# ── Cotação (aba independente — comparação produto × fabricante) ─────


class CotacaoFabricante(Base, TimestampMixin):
    """Bloco de coluna (3 sub-cols: capacidade/R$/USD) + 4 obs livres
    no cabeçalho. `ordem` preserva a ordem de exibição na tabela."""
    __tablename__ = "cotacao_fabricantes"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    nome: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    obs1: Mapped[str | None] = mapped_column(Text, nullable=True)
    obs2: Mapped[str | None] = mapped_column(Text, nullable=True)
    obs3: Mapped[str | None] = mapped_column(Text, nullable=True)
    obs4: Mapped[str | None] = mapped_column(Text, nullable=True)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CotacaoProduto(Base, TimestampMixin):
    """Linha da tabela de cotação (um produto comparado entre fabricantes)."""
    __tablename__ = "cotacao_produtos"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    nome: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CotacaoValor(Base, TimestampMixin):
    """Célula no cruzamento produto × fabricante. Tudo digitado manualmente,
    sem fórmulas. capacidade é texto livre (operador escreve "20cm",
    "8 peças", "tamanho M", etc.)."""
    __tablename__ = "cotacao_valores"
    __table_args__ = (
        UniqueConstraint(
            "fabricante_id", "produto_id",
            name="uq_cotacao_valores_fab_prod",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    fabricante_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cotacao_fabricantes.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    produto_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cotacao_produtos.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    capacidade: Mapped[str | None] = mapped_column(String(50), nullable=True)
    valor_real: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    valor_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)


class CotacaoItem(Base, TimestampMixin):
    """M-988 (Prévia 157, Parte B; 16/12/2026): a Cotação de Compras em LISTA, igual nos três
    departamentos. Cada linha = um produto de um fornecedor (a matriz cotacao_produtos ×
    cotacao_fabricantes × cotacao_valores do Eletro e da Mala foi copiada pela migration 0681 e
    fica guardada; o Celular começa vazio).

    - `valor_brl` = o PREÇO BASE digitado (o dono: "R$240 é o preço base da Air Fryer para entrar
      no sistema"): nunca calculado, o fator não mexe nele.
    - `fator` = custo que chega ÷ US$ de origem, gravado no "Usar fator" (vazio até lá).
    - `simulador_proprio` = só os itens do Simulador (M-987) que este produto mudou para ele
      (câmbio, frete, inspeção…); vazio = tudo do Simulador.
    - `fornecedor_id` → Cadastros › Financeiro › Fornecedor (SET NULL: o cadastro que sai deixa a
      linha sem fornecedor, não some com ela).
    - Excluir = `excluido_em` (sai da lista; nada é apagado de vez)."""

    __tablename__ = "cotacao_itens"
    __table_args__ = (
        CheckConstraint(
            "categoria IN ('celular', 'eletro', 'mala')", name="categoria_valida"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    produto: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    valor_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    valor_brl: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    fator: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    fornecedor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agentes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    simulador_proprio: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    excluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    excluido_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # M-989: a pasta da linha no MEGA (<raiz do departamento>/Cotação/<produto>), gravada no
    # primeiro envio; os envios seguintes vão para ela mesmo que o nome do produto mude.
    pasta_mega: Mapped[str | None] = mapped_column(Text, nullable=True)


class CotacaoArquivo(Base):
    """M-989 (Prévia 157, Parte C; 16/12/2026): as Fotos de uma linha da Cotação, guardadas no
    MEGA (na pasta da linha). `tipo` = "foto" ou "pdf" (o PDF da simulação, que o "Usar fator"
    gera, e PDF anexado). `caminho` = o arquivo no MEGA (a pasta + o nome), único: o nome que
    repete na pasta ganha " (2)". O ✕ apaga a linha daqui e manda o arquivo para a lixeira do
    MEGA."""

    __tablename__ = "cotacao_arquivos"
    __table_args__ = (
        CheckConstraint("tipo IN ('foto', 'pdf')", name="tipo_valido"),
        UniqueConstraint("caminho", name="uq_cotacao_arquivos_caminho"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("cotacao_itens.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    tipo: Mapped[str] = mapped_column(String(10), nullable=False)
    caminho: Mapped[str] = mapped_column(Text, nullable=False)
    tamanho: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    enviado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    enviado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


# ── Kit (aba Kit — matriz produto × variação) ────────────────────────


class ImportKitVariation(Base, TimestampMixin):
    """Coluna da matriz: uma das 22 variações de kit (8, 12+18,
    8+12+20+24+a075+bp003+a076, etc). Seed fixo via migration 0099.
    `code` não é UNIQUE — Excel tem duplicata legítima nas posições
    19/20 (operador anotou "corrigir, separar por cor de mochila")."""
    __tablename__ = "import_kit_variations"
    # UNIQUE composta por categoria — cada categoria (mala/celular)
    # tem seu próprio range de ordem (mala 1-22, celular 1-4).
    # Migration 0117 fez essa transição (antes era UNIQUE(ordem) global).
    # Não há UNIQUE em (categoria, code) global porque mala tem code
    # duplicado legítimo (pos 19/20). A migration 0117 cria PARTIAL
    # UNIQUE só pra celular via raw SQL (CREATE UNIQUE INDEX ... WHERE
    # categoria = 'celular') — não modelável em SQLAlchemy
    # UniqueConstraint, fica fora do __table_args__.
    __table_args__ = (
        UniqueConstraint("categoria", "ordem", name="uq_import_kit_variations_cat_ordem"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False)
    highlight: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    obs: Mapped[str | None] = mapped_column(Text, nullable=True)


class ImportKitBase(Base, TimestampMixin):
    """Linha da matriz: família-produto (M2 lisa b001 branca, P5 seta
    b099, mochila bp001 bege, etc). Seed fixo via migration 0099."""
    __tablename__ = "import_kit_bases"
    __table_args__ = (
        UniqueConstraint("sku_base", name="uq_import_kit_bases_sku_base"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    modelo_bling: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sku_base: Mapped[str] = mapped_column(String(50), nullable=False)
    cor: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False)


class ImportKitMark(Base):
    """Célula: existe sse "x" marcado no cruzamento base × variação.
    Sem TimestampMixin — toggle é alto-volume, só created_at importa
    pra audit (deletes não deixam histórico)."""
    __tablename__ = "import_kit_marks"
    __table_args__ = (
        UniqueConstraint(
            "base_id", "variation_id", name="uq_import_kit_marks_base_var",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    categoria: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mala",
        server_default=text("'mala'"), index=True,
    )
    base_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_kit_bases.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    variation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_kit_variations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("now()"),
    )
    # Estado de sincronização com o Bling. Migration 0100. O worker
    # `create_bling_kit_for_mark` é idempotente — pula se
    # bling_product_id já está preenchido.
    bling_product_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    bling_sync_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bling_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    bling_sync_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    bling_sync_done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Fase 3 (migration 0101): após o Bling create dar 'sent', criar/
    # atualizar pricing_product em /pricing/tabela. Agrupa cores do
    # mesmo modelo×variation em uma só row (sku comma-separated).
    pricing_product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_products.id", ondelete="SET NULL"),
        nullable=True,
    )
    pricing_sync_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    pricing_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    pricing_sync_done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
