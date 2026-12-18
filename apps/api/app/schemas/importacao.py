"""Pydantic schemas for the Importação module."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ── Config ─────────────────────────────────────────────────────────────


class ImportConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    # Categoria foi adicionada em 0132 (config era singleton, virou
    # uma row por categoria). Exposta pra o frontend confirmar qual
    # config está editando.
    categoria: str
    tempo_reposicao: int
    tempo_estoque: int
    # M-739: os armazéns de Cadastros › Tag de envio (A–Z, com o ponto), para a janela Fechar lote.
    tags_envio: list[str] = Field(default_factory=list)


# Teto dos prazos em dias — o mesmo que a Tabela de Preços aceita ao editar.
PRAZO_MAXIMO_DIAS = 999


class ImportConfigPatch(BaseModel):
    # Dias, de 0 a PRAZO_MAXIMO_DIAS. São os prazos da Reposição na Importação
    # e na Tabela de Preços (GET /api/pricing/reposicao-config).
    tempo_reposicao: int | None = Field(default=None, ge=0, le=PRAZO_MAXIMO_DIAS)
    tempo_estoque: int | None = Field(default=None, ge=0, le=PRAZO_MAXIMO_DIAS)


# ── Cotação (parâmetros globais por categoria + patch por produto) ─────


class ImportCotacaoParamsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    categoria: str
    taxa_cambio: Decimal
    frete_regular_pct: Decimal
    frete_swap_pct: Decimal
    frete_acessorios_pct: Decimal
    adicional: Decimal


class ImportCotacaoParamsPatch(BaseModel):
    taxa_cambio: Decimal | None = None
    frete_regular_pct: Decimal | None = None
    frete_swap_pct: Decimal | None = None
    frete_acessorios_pct: Decimal | None = None
    adicional: Decimal | None = None


class ImportProductCotacaoPatch(BaseModel):
    """Patch só dos 3 campos da aba Cotação. Endpoint separado pra
    deixar o autosave do ImportProductPatch (aba Importação/Mala) e
    o autosave da Cotação isolados."""
    valor_usd: Decimal | None = None
    valor_brl_realizado: Decimal | None = None
    frete_type: str | None = None


# ── Product ────────────────────────────────────────────────────────────


class ImportProductBase(BaseModel):
    # Categoria do selector top-level (mala/eletro/celular). Imutável após
    # criar — por isso fica fora do ImportProductPatch.
    categoria: str = "mala"
    fornecedor: str | None = None
    modelo_china: str | None = None
    cor_china: str | None = None
    fechamento: str | None = None
    tsa: int | None = None
    modelo_bling: str | None = None
    sku: str
    cor: str | None = None
    custo_bling: Decimal = Decimal("0")
    estoque_bling: int | None = None
    consumo_diario: Decimal | None = None
    maior_media_30d: Decimal | None = None
    duimp: str | None = None
    # NCM do produto (migration 0226) — usado pelo faturador com
    # ncm_fonte='importacao'; a regra de emissão é ligada depois.
    ncm: str | None = None
    # Cotação (aba Cotação do Celular, migration 0119). `valor_brl_previsto`
    # NÃO entra aqui — é calculado em tempo real no frontend.
    valor_usd: Decimal | None = None
    valor_brl_realizado: Decimal | None = None
    frete_type: str | None = "regular"


class ImportProductCreate(ImportProductBase):
    pass


class ImportProductPatch(BaseModel):
    fornecedor: str | None = None
    modelo_china: str | None = None
    cor_china: str | None = None
    fechamento: str | None = None
    tsa: int | None = None
    modelo_bling: str | None = None
    sku: str | None = None
    cor: str | None = None
    custo_bling: Decimal | None = None
    estoque_bling: int | None = None
    consumo_diario: Decimal | None = None
    maior_media_30d: Decimal | None = None
    duimp: str | None = None
    ncm: str | None = None


class EstoqueParteOut(BaseModel):
    """Um SKU do Bling que entra no estoque da linha, com o saldo dele."""
    sku: str
    estoque: int


class ChinaOut(BaseModel):
    """M-270 (02/12/2026): os dados da China do produto, como a lista do Estoque devolve
    (services/produto_modelo_mala: do próprio código ou herdados da família)."""
    modelo: str | None = None
    cor: str | None = None
    fornecedor: str | None = None


class ImportProductOut(ImportProductBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    # Computed fields appended by the router (not stored).
    # Vendas reais dos últimos 30 dias (coluna "30d", 02/11/2026 —
    # services/vendas_periodo); nunca o consumo manual gravado. None só nas
    # respostas de UM produto (create/patch), que não calculam.
    vendas_30d: int | None = Field(default=None, ge=0)
    # Celular: os lotes que somam o estoque_bling (a019.ci, a019.sp, ...).
    # None em mala/eletro (SKU exato) e quando o SKU não está no Bling.
    estoque_partes: list[EstoqueParteOut] | None = None
    memoria_consumo: Decimal | None = None
    reposicao_estoque: int | None = None
    saldo_reposicao: int | None = None
    # "media do custo" — computed no GET /products como
    # Σ(qty × custoBRL_lote) / Σ(qty) dos ImportLoteItem do produto.
    # NÃO existe no DB (dropada na migration 0123). Endpoints que
    # respondem 1 produto (create/patch) devolvem None.
    custo_realizado: Decimal | None = None
    # Generated by `generate_mala_name(modelo_bling, sku, cor)` — kept on
    # the response so the frontend grid can show the canonical display
    # name without duplicating the rule. Always recomputed (never stored).
    nome_gerado: str = ""
    # Bling sync state — see model for state machine.
    bling_sync_status: str | None = None
    bling_sync_marked_at: datetime | None = None
    bling_product_id: int | None = None
    bling_sync_error: str | None = None
    bling_sync_attempted_at: datetime | None = None
    bling_sync_done_at: datetime | None = None
    # Quantities keyed by lote_id (str) → quantity. The frontend uses
    # this to render dynamic per-lote columns without needing a second
    # request per row.
    lote_quantidades: dict[str, int] = {}
    # Paralelo a lote_quantidades, só pra Celular: valor unitário em
    # USD do produto NAQUELE lote. Ausente / valor null → operador
    # ainda não preencheu.
    lote_valores_usd: dict[str, Decimal | None] = {}
    # Paralelo, só pra Celular: custo BRL manual unitário do produto
    # NAQUELE lote. Usado quando o lote não tem taxa/frete e a fórmula
    # valor_usd × taxa × (1+frete) + adicional não se aplica (migration
    # 0128). Ausente / null → operador ainda não preencheu.
    lote_custos_manuais: dict[str, Decimal | None] = {}
    # Migration 0138 (Celular). Override por (produto, lote) do SKU
    # destino pra entrada de estoque no Bling. Frontend usa pra mostrar
    # o valor atual do dropdown; null = comportamento default (vai pro
    # SKU do próprio ImportProduct). Paralelo a `lote_item_ids` — o
    # PATCH precisa do item_id.
    lote_target_skus: dict[str, str | None] = {}
    lote_item_ids: dict[str, str] = {}
    # M-270 (02/12/2026): o que o Estoque diz da linha (services/importacao_estoque.
    # campos_do_estoque), só no GET /products; vazio = null. `codigo_estoque`: o código do produto
    # do Estoque da linha (sem produto, o sku); `nome_estoque`: o nome dele (sem produto, o
    # modelo_bling); `centro_custo`: o escolhido no produto, senão o herdado; `china`, `cor` e
    # `produto_modelo`: os da lista do Estoque; `produto_modelo_fabricante`: o da M-250 (pelo
    # código sem a tag), só o gravado (M-514; vazio = null). No GET
    # /products, `cor` também é a do Estoque (só na resposta: a gravada na linha não muda).
    codigo_estoque: str | None = None
    nome_estoque: str | None = None
    china: ChinaOut | None = None
    produto_modelo: str | None = None
    produto_modelo_fabricante: str | None = None
    centro_custo: str | None = None
    # M-519 (06/12/2026): "Compras desligado; fica até o lote fechar" na linha de Compras = Não
    # (ou kit) que só fica por ter quantidade em lote aberto; None nas outras.
    dica_compras: str | None = None
    # M-673 (09/12/2026): a Descrição, o Código e a Cor como o Estoque › Produtos mostra, pelo
    # código exato com a tag (services/importacao_estoque.campos_do_cadastro), só no GET /products.
    # `descricao`: o products.name do cadastro do ERP; `codigo`: o código sem a tag de envio
    # (a019.cd → a019); `cor_cadastro`: a Cor do cadastro (sem cor, ""). None = não deu para ler:
    # a tela mostra o valor de antes (nome_estoque, codigo_estoque, cor) só nesse campo.
    descricao: str | None = None
    codigo: str | None = None
    cor_cadastro: str | None = None
    created_at: datetime
    updated_at: datetime


# ── Lote ───────────────────────────────────────────────────────────────


class ImportLoteCreate(BaseModel):
    nome: str
    abertura: date
    categoria: str = "mala"
    transportadora: str | None = None
    obs: str | None = None
    # Pra celular, se não passar, backend prefilla com ImportCotacaoParams.
    taxa: Decimal | None = None
    frete_pct: Decimal | None = None
    adicional: Decimal | None = None


class ImportLotePatch(BaseModel):
    nome: str | None = None
    abertura: date | None = None
    fechamento: date | None = None
    realizado: Decimal | None = None
    transportadora: str | None = None
    obs: str | None = None
    # Override do previsto computed. Pra zerar de volta pro computed,
    # mande explicitamente null (model_dump exclude_unset=True respeita).
    previsto_manual: Decimal | None = None
    # Params da fórmula do custo BRL por lote (Celular, migration 0122).
    taxa: Decimal | None = None
    frete_pct: Decimal | None = None
    adicional: Decimal | None = None
    # Nº da DI (migration 0214) — editável direto no header do lote.
    di_numero: str | None = None
    # M-753 (migration 0623): o Fornecedor do lote (Cadastros › Financeiro › Fornecedor). null tira.
    fornecedor_id: UUID | None = None
    # M-1105 (migration 0703): a Empresa compradora (Cadastros › Empresas). null tira.
    company_id: UUID | None = None


class ImportLoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    categoria: str = "mala"
    nome: str
    abertura: date
    fechamento: date | None = None
    realizado: Decimal
    transportadora: str | None = None
    obs: str | None = None
    # Override do previsto (quando NULL, _enrich_lote calcula via SUM).
    # Frontend usa pra saber se mostra o valor como editável (manual) ou
    # como label (computed).
    previsto_manual: Decimal | None = None
    # Params do custo BRL por lote (Celular). Em Mala ficam NULL.
    taxa: Decimal | None = None
    frete_pct: Decimal | None = None
    adicional: Decimal | None = None
    # Computed by the router:
    previsto: Decimal = Decimal("0")
    # M-270 item 8 (02/12/2026): previsto − realizado só quando há realizado; realizado vazio ou
    # 0 → 0,00 (services/importacao_lote_contas.saldo_do_lote).
    saldo: Decimal = Decimal("0")
    prazo: int | None = None  # days between abertura and fechamento
    is_aberto: bool = True
    # Migration 0138 (Celular). Agregado da entrada de estoque no Bling
    # disparada ao fechar o lote. Frontend mostra um badge no header
    # do lote. NULL = nunca rodou (lote aberto); preenchido = job rodou
    # e gerou esses contadores. Usado só pra display.
    bling_stock_total: int = 0
    bling_stock_sent: int = 0
    bling_stock_skipped: int = 0
    bling_stock_errors: int = 0
    # Simulação + DI (migration 0214). Blobs NÃO vão na listagem — só
    # os derivados booleanos; PDFs servidos por endpoints dedicados.
    di_numero: str | None = None
    tem_simulacao_pdf: bool = False
    tem_di_pdf: bool = False
    di_pagamento: dict | None = None
    # M-753 (migration 0623): o Fornecedor (id e nome) e para onde foi o pagamento ao fechar
    # ('frete' | 'contas'; vazio nos lotes de antes).
    fornecedor_id: UUID | None = None
    fornecedor: str | None = None
    pagamento_destino: str | None = None
    # M-1105 (migration 0703): a Empresa compradora (id e apelido).
    company_id: UUID | None = None
    empresa: str | None = None


class ImportLoteFechadoOut(ImportLoteOut):
    """M-739: a resposta do Fechar lote (e do retentar) — o lote com a contagem por produto e
    armazém e as partes que falharam: [{codigo, armazem, motivo}]."""

    falhas: list[dict[str, str]] = Field(default_factory=list)


class ImportLoteResumoItemOut(ImportLoteOut):
    """M-272 (02/12/2026): um lote no resumo de todos os lotes (GET /api/importacao/lotes/resumo):
    todos os campos do GET /lotes, com os mesmos nomes e formatos, mais:
    `centros_custo` — os Centros de custo (A–Z, sem repetir) dos produtos com quantidade no lote
    (o escolhido no produto; vazio, o herdado); lista vazia se não houver;
    `produtos` — quantos produtos têm quantidade maior que 0;
    `quantidade` — a soma das quantidades."""
    centros_custo: list[str] = []
    produtos: int = 0
    quantidade: int = 0


class ImportLotesResumoTotaisOut(BaseModel):
    """M-272: os totais do resumo. `saldo` é a soma dos saldos dos lotes (não previsto − realizado
    dos totais)."""
    lotes: int = 0
    previsto: Decimal = Decimal("0.00")
    realizado: Decimal = Decimal("0.00")
    saldo: Decimal = Decimal("0.00")
    quantidade: int = 0


class ImportLotesResumoOut(BaseModel):
    """M-272: o resumo dos lotes de Celular, Eletro e Mala numa resposta só."""
    items: list[ImportLoteResumoItemOut] = []
    totais: ImportLotesResumoTotaisOut = ImportLotesResumoTotaisOut()


class DiPagamentoIn(BaseModel):
    """Lançamento do pagamento da DUIMP em Contas › Pagar (M-1108/M-1109,
    18/12/2026; antes da M-1109 ia para o Bling).

    O valor total é dividido em N parcelas iguais (resto de centavos na
    última), vencimentos espaçados por período a partir do 1º vencimento.
    `parceiro_id` (obrigatório): o parceiro escolhido na janela (Cadastros ›
    Financeiro › Parceiro), em nome de quem saem as contas.
    `valor_total` em reais, até 2 casas (3 casas = 422): o que fica gravado no
    lote (`di_pagamento.valor_total`) é o mesmo total das contas.
    """
    parceiro_id: UUID
    valor_total: Decimal = Field(gt=0, decimal_places=2)
    parcelas: int = Field(ge=1, le=60)
    periodo: Literal["mensal", "semanal"] = "mensal"
    primeiro_vencimento: date


class DiPagamentoPreviaOut(BaseModel):
    """M-1109: o que a janela "Pagamento da DUIMP" mostra (GET …/di-pagamento).
    `parceiro_id`/`parceiro`: o sugerido (a linha DUIMP da Regra de
    lançamento; vazio sem ele). Empresa, Categoria e Centro: só leitura (vazios
    = "—"). `lancado`: o pagamento deste lote já foi lançado."""
    parceiro_id: UUID | None = None
    parceiro: str | None = None
    empresa: str | None = None
    categoria: str | None = None
    centro_custo: str | None = None
    numero_documento: str
    origem: str
    lancado: bool = False


# ── LoteItem (quantity per SKU per lote) ───────────────────────────────


class ImportLoteItemUpsert(BaseModel):
    product_id: UUID
    quantidade: int
    # Pra celular: valor unitário em USD POR LOTE. Quando None, item
    # fica sem valor próprio (cai pra produto.valor_usd no frontend).
    valor_usd: Decimal | None = None


class ImportLoteItemPatch(BaseModel):
    """Patch de atributos editáveis do item.

    - `pago`: toggle da aba Frete.
    - `custo_manual`: aba Importação Celular — custo BRL unitário
      digitado pelo operador quando o lote não tem taxa/frete (a
      fórmula valor_usd × taxa × (1+frete) + adicional não se aplica).
      `None` explícito limpa.
    - `bling_stock_target_sku`: aba Importação Celular — SKU destino
      override pra entrada de estoque no Bling ao fechar lote.
      `None` explícito limpa (volta a usar o SKU do ImportProduct).
    """
    pago: bool | None = None
    custo_manual: Decimal | None = None
    bling_stock_target_sku: str | None = None


# ── Frete (aba Frete do Celular, etapa 4) ─────────────────────────────


class ImportFreteRow(BaseModel):
    """Linha agregada da aba Frete. Mistura:
      * items de lotes (uma linha por lote_item — modelo, qtd, valor)
      * ajustes manuais (linha de ImportResumo com transportadora set,
        modelo/qtd/valor todos None — só saldo)
    `id` é o id da fonte (lote_item ou resumo); `kind` distingue."""
    kind: str  # 'item' | 'ajuste'
    id: UUID
    transportadora: str | None = None
    lote_id: UUID | None = None
    lote_nome: str | None = None
    abertura: date | None = None
    fechamento: date | None = None
    modelo_bling: str | None = None
    sku: str | None = None
    quantidade: int | None = None
    valor_unit: Decimal | None = None
    total: Decimal | None = None
    frete_pct: Decimal | None = None
    saldo: Decimal | None = None
    pago: bool = False
    obs: str | None = None


class ImportFreteList(BaseModel):
    rows: list[ImportFreteRow]
    transportadoras: list[str]  # distinct, pra dropdown
    # Cards de resumo no topo da aba.
    total_a_entregar: Decimal = Decimal("0")  # lotes sem fechamento
    saldo_a_pagar: Decimal = Decimal("0")     # lotes fechados, !pago


class ImportFreteAjusteCreate(BaseModel):
    """Body do POST /lote_ajuste — cria uma row em import_resumo com
    `transportadora` setada (linha avulsa que aparece na aba Frete)."""
    transportadora: str
    abertura: date
    saldo: Decimal
    obs: str | None = None
    # Identificador opcional do ajuste (ex: "AJ-001"). Espelha o
    # `lote_nome` exibido na aba Frete; patchable via PATCH /resumo.
    lote_nome: str | None = None
    categoria: str = "celular"


# ── Resumo ─────────────────────────────────────────────────────────────


class ImportResumoCreate(BaseModel):
    data: date
    lote_id: UUID | None = None
    lote_nome: str | None = None
    saldo: Decimal
    obs: str | None = None
    categoria: str = "mala"
    transportadora: str | None = None


class ImportResumoPatch(BaseModel):
    """Edição de uma linha do Resumo. Originalmente só `obs`; estendido
    pra cobrir ajustes manuais da aba Frete (transportadora, data,
    saldo, lote_nome). Esvaziar `transportadora` removeria a row da aba
    Frete — bloqueado no router."""
    transportadora: str | None = None
    data: date | None = None
    saldo: Decimal | None = None
    lote_nome: str | None = None
    obs: str | None = None


class ImportResumoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    categoria: str = "mala"
    data: date
    lote_id: UUID | None = None
    lote_nome: str | None = None
    saldo: Decimal
    obs: str | None = None
    transportadora: str | None = None
    # ImportResumo is intentionally append-only (no TimestampMixin)
    # so the model doesn't expose created_at — keep the schema in sync
    # or the GET endpoint 500s on Pydantic validation.


class ImportResumoList(BaseModel):
    items: list[ImportResumoOut]
    total: Decimal


# ── Cotação ────────────────────────────────────────────────────────────


class CotacaoFabricanteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    nome: str
    obs1: str | None = None
    obs2: str | None = None
    obs3: str | None = None
    obs4: str | None = None
    ordem: int


class CotacaoFabricantePatch(BaseModel):
    nome: str | None = None
    obs1: str | None = None
    obs2: str | None = None
    obs3: str | None = None
    obs4: str | None = None
    ordem: int | None = None


class CotacaoProdutoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    nome: str
    ordem: int


class CotacaoProdutoPatch(BaseModel):
    nome: str | None = None
    ordem: int | None = None


class CotacaoValorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    fabricante_id: UUID
    produto_id: UUID
    capacidade: str | None = None
    valor_real: Decimal | None = None
    valor_usd: Decimal | None = None


class CotacaoValorUpsert(BaseModel):
    fabricante_id: UUID
    produto_id: UUID
    capacidade: str | None = None
    valor_real: Decimal | None = None
    valor_usd: Decimal | None = None


class CotacaoGridOut(BaseModel):
    """Grid completo da aba Cotação. Frontend monta o lookup
    `valores[produto_id][fabricante_id] = {...}` a partir desta lista."""
    fabricantes: list[CotacaoFabricanteOut]
    produtos: list[CotacaoProdutoOut]
    valores: list[CotacaoValorOut]


# ── Kit (aba Kit — matriz produto × variação) ────────────────────────


class ImportKitVariationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    label: str
    ordem: int
    highlight: bool
    obs: str | None = None


class ImportKitVariationCreate(BaseModel):
    """POST /importacao/kit/variations body. `categoria` ∈ (mala, celular);
    `code` é validado conforme a categoria pelo router."""
    categoria: str
    code: str
    label: str


class ImportKitBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    modelo_bling: str | None = None
    sku_base: str
    cor: str | None = None
    ordem: int


class ImportKitMarkOut(BaseModel):
    """Célula marcada. Inclui `id` (pra resync), estado do sync com
    o Bling (fase 2) e estado do sync com pricing_products (fase 3).
    Frontend usa `${base_id}::${variation_id}` como chave do lookup."""
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    base_id: UUID
    variation_id: UUID
    bling_product_id: int | None = None
    bling_sync_status: str | None = None  # 'pending' | 'sent' | 'error'
    bling_sync_error: str | None = None
    bling_sync_attempted_at: datetime | None = None
    bling_sync_done_at: datetime | None = None
    pricing_product_id: UUID | None = None
    pricing_sync_status: str | None = None  # 'pending' | 'sent' | 'error'
    pricing_sync_error: str | None = None
    pricing_sync_done_at: datetime | None = None


class ImportKitGridOut(BaseModel):
    variations: list[ImportKitVariationOut]
    bases: list[ImportKitBaseOut]
    marks: list[ImportKitMarkOut]


class ImportKitMarkToggle(BaseModel):
    base_id: UUID
    variation_id: UUID
    marked: bool


# ── M-615: prévia da lixeira do Estoque › Produtos ──────────────────


class PreviaExclusaoItemIn(BaseModel):
    """Um item como a lixeira manda ao product.delete ({"sku", "version"}); só o sku conta."""

    model_config = ConfigDict(extra="ignore")

    sku: str = Field(max_length=200)


class PreviaExclusaoIn(BaseModel):
    """Os códigos que a lixeira vai excluir, com a tag (ex.: dg1021.pi): em `skus` ou em `items`
    (o mesmo corpo do product.delete). Até 1000, como o lote do ERP."""

    skus: list[str] = Field(default_factory=list, max_length=1000)
    items: list[PreviaExclusaoItemIn] = Field(default_factory=list, max_length=1000)

    def codigos(self) -> list[str]:
        """Os códigos sem espaços em volta, sem repetir (maiúscula/minúscula = o mesmo), na ordem
        (os de `items` primeiro)."""
        vistos: set[str] = set()
        out: list[str] = []
        for bruto in (*(i.sku for i in self.items), *self.skus):
            codigo = str(bruto or "").strip()
            if codigo and codigo.lower() not in vistos:
                vistos.add(codigo.lower())
                out.append(codigo)
        return out


class PreviaExclusaoOut(BaseModel):
    """Um código que está na Compras e o que acontece com a linha dele se for excluído."""

    codigo: str
    nome: str | None = None
    # O Estoque do cadastro (o Disponível do ERP, a coluna Estoque do Produtos 2); None = o ERP não
    # respondeu ou não sabe.
    estoque: float | None = None
    vendas_30d: int = 0
    quantidade_em_lote: int = 0
    categoria: str
    # O código da linha na Compras (pode ser outra tag do mesmo número).
    codigo_compras: str
    resultado: str


# ── M-987 (Prévia 157, Parte A): o Simulador de importação de Compras ──


class SimuladorCampos(BaseModel):
    """Os 18 campos do Simulador (alíquotas em fração: 0.18 = 18%)."""

    frete_seguro_usd: float
    frete_nacional_brl: float
    inspecao_usd: float
    aliquota_ii: float
    aliquota_ipi: float
    aliquota_pis: float
    aliquota_cofins: float
    aliquota_afrmm: float
    armazenagem_brl: float
    corretagem_cambio_brl: float
    despachante_honorarios_brl: float
    despachante_sda_brl: float
    taxa_bl_brl: float
    taxa_siscomex_brl: float
    aliquota_icms: float
    aliquota_impostos_fed: float
    aliquota_taxas_gerais: float
    aliquota_intermediacao: float


class SimuladorOut(SimuladorCampos):
    model_config = ConfigDict(from_attributes=True)

    # O PTAX de venda e o dia dele; None = nunca buscado (o Banco Central não respondeu).
    cambio_dia: float | None = None
    data_cambio: date | None = None
    pode_editar: bool = False


class SimuladorPatch(BaseModel):
    """Muda um ou mais campos; o câmbio não (é o do dia, automático)."""

    model_config = ConfigDict(extra="forbid")

    frete_seguro_usd: Decimal | None = None
    frete_nacional_brl: Decimal | None = None
    inspecao_usd: Decimal | None = None
    aliquota_ii: Decimal | None = None
    aliquota_ipi: Decimal | None = None
    aliquota_pis: Decimal | None = None
    aliquota_cofins: Decimal | None = None
    aliquota_afrmm: Decimal | None = None
    armazenagem_brl: Decimal | None = None
    corretagem_cambio_brl: Decimal | None = None
    despachante_honorarios_brl: Decimal | None = None
    despachante_sda_brl: Decimal | None = None
    taxa_bl_brl: Decimal | None = None
    taxa_siscomex_brl: Decimal | None = None
    aliquota_icms: Decimal | None = None
    aliquota_impostos_fed: Decimal | None = None
    aliquota_taxas_gerais: Decimal | None = None
    aliquota_intermediacao: Decimal | None = None


def _sem_booleano(v: object) -> object:
    """true/false no `proprio` não vira 1/0 (como no PATCH do Simulador): a tela mandou algo
    errado."""
    if isinstance(v, dict) and any(isinstance(x, bool) for x in v.values()):
        raise ValueError("proprio: só números (true/false não valem)")
    return v


class SimuladorCalcularIn(BaseModel):
    valor_unitario_usd: Decimal = Field(gt=0, max_digits=14, decimal_places=4)
    quantidade: int = Field(gt=0, le=10_000_000)
    # Os itens que o produto mudou só para ele (as chaves dos campos e "cambio").
    proprio: dict[str, Decimal | float | int | None] | None = None

    _proprio_sem_booleano = field_validator("proprio", mode="before")(_sem_booleano)


class SimuladorLinhaOut(BaseModel):
    label: str
    usd: float
    brl: float
    aliquota: float | None = None
    destaque: bool = False


class SimuladorCalculoOut(BaseModel):
    cambio: float
    data_cambio: date | None = None
    # True = o câmbio é o que o produto mudou só para ele (não o do dia).
    cambio_proprio: bool = False
    linhas: list[SimuladorLinhaOut]
    total_processo_usd: float
    total_processo_brl: float
    valor_unidade_usd: float
    valor_unidade_brl: float
    fator: float


# ── M-988 (Prévia 157, Parte B): a Cotação em lista ─────────────────


class CotacaoItemOut(BaseModel):
    id: UUID
    categoria: str
    produto: str
    descricao: str | None = None
    moq: int | None = None
    valor_usd: float | None = None
    # O preço base digitado (o fator não mexe nele).
    valor_brl: float | None = None
    fator: float | None = None
    fornecedor_id: UUID | None = None
    fornecedor_nome: str | None = None
    # Só os itens do Simulador que este produto mudou ({} = tudo do Simulador).
    simulador_proprio: dict[str, float] = Field(default_factory=dict)
    # Quantos arquivos (fotos e PDFs) a linha tem: o número da coluna Fotos.
    arquivos: int = 0
    criado_por_nome: str | None = None
    criado_em: datetime
    atualizado_em: datetime


class _CotacaoItemCampos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    descricao: str | None = Field(default=None, max_length=5000)
    moq: int | None = Field(default=None, ge=0, le=2_000_000_000)
    valor_usd: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    valor_brl: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    fornecedor_id: UUID | None = None


class CotacaoItemCreate(_CotacaoItemCampos):
    categoria: Literal["mala", "eletro", "celular"]
    produto: str = Field(default="", max_length=300)


class CotacaoItemPatch(_CotacaoItemCampos):
    produto: str | None = Field(default=None, max_length=300)


class CotacaoUsarFatorIn(BaseModel):
    quantidade: int = Field(gt=0, le=10_000_000)
    # Sem ele, o Valor USD da linha.
    valor_usd: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    proprio: dict[str, Decimal | float | int | None] | None = None

    _proprio_sem_booleano = field_validator("proprio", mode="before")(_sem_booleano)


class CotacaoPdfOut(BaseModel):
    ok: bool
    nome: str | None = None
    aviso: str | None = None


class CotacaoUsarFatorOut(BaseModel):
    item: CotacaoItemOut
    calculo: SimuladorCalculoOut
    # O PDF da simulação nas Fotos (Parte C, M-989); None = não gerado.
    pdf: CotacaoPdfOut | None = None


# ── M-989 (Prévia 157, Parte C): as Fotos da Cotação, no MEGA ──


class CotacaoArquivoOut(BaseModel):
    id: UUID
    nome: str
    tipo: Literal["foto", "pdf"]
    tamanho: int | None = None
    enviado_por_nome: str | None = None
    enviado_em: datetime


class CotacaoArquivosOut(BaseModel):
    # Onde estão (ou vão ficar, no 1º envio) os arquivos da linha no MEGA.
    pasta: str
    arquivos: list[CotacaoArquivoOut]
    pode_editar: bool


class CotacaoArquivoTiradoOut(BaseModel):
    ok: bool
    # False = saiu da lista, mas o MEGA não levou o arquivo para a lixeira (ver `aviso`).
    mega: bool
    aviso: str | None = None
