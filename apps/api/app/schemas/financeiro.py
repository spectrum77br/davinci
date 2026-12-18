from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.models.financeiro import CERTIFICADOS
from app.services.certificacao_produto import skus_da_entrada

# O que a tela de Certificações aceita gravar (M-603, 07/12/2026): sem o
# 'isento' — produto isento não entra nesta tabela. A trava do banco
# (CERTIFICADOS) continua aceitando 'isento'; só a entrada nova deixa de aceitar.
CERTIFICADOS_ACEITOS = tuple(c for c in CERTIFICADOS if c != "isento")

# ── Consórcio ──────────────────────────────────────────────────────────


class ConsorcioOut(BaseModel):
    id: UUID
    credito: Decimal | None = None
    emp: str | None = None
    grupo: int | None = None
    cota: int | None = None
    alienacao: str | None = None
    nf: str | None = None
    parc_a_pagar: int | None = None
    lance: Decimal | None = None
    valor_parc: Decimal | None = None
    atualizado: date | None = None
    fundo_reserva: str | None = None
    obs: str | None = None
    imposto1_manual: Decimal | None = None
    banco: str | None = None
    # O banco escolhido da aba Banco (M-441), sem agência e conta.
    banco_id: UUID | None = None
    banco_nome: str | None = None
    banco_empresa: str | None = None
    created_at: datetime
    updated_at: datetime


class ConsorcioPatch(BaseModel):
    credito: Decimal | None = None
    emp: str | None = None
    grupo: int | None = None
    cota: int | None = None
    alienacao: str | None = None
    nf: str | None = None
    parc_a_pagar: int | None = None
    lance: Decimal | None = None
    valor_parc: Decimal | None = None
    atualizado: date | None = None
    fundo_reserva: str | None = None
    obs: str | None = None
    # null volta ao automático (1% do crédito); 0 zera.
    imposto1_manual: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    # Texto livre (M-396): sem espaço nas pontas; vazio apaga.
    banco: str | None = None
    banco_id: UUID | None = None  # null tira

    @field_validator("banco")
    @classmethod
    def _banco_aparado(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


# M-804 (11/12/2026, pedido do dono): o "% do imposto" do Consórcio, um só para todas as cotas
# (GET e PUT /api/financeiro/consorcio/imposto). Sem valor gravado vale 7, o Imposto 7% de antes.
CONSORCIO_IMPOSTO_PADRAO = Decimal(7)


class ConsorcioImpostoOut(BaseModel):
    percentual: float


class ConsorcioImpostoIn(BaseModel):
    """Número com ponto (7.5), de 0 a 100, até 2 casas. Vazio, nulo, texto (mesmo "7.5" entre
    aspas), sim/não, negativo, acima de 100 ou 3 casas: 422."""

    percentual: Decimal

    @field_validator("percentual", mode="before")
    @classmethod
    def _so_numero(cls, v: object) -> Decimal:
        if isinstance(v, bool) or not isinstance(v, int | float):
            raise ValueError("o % do imposto é um número, de 0 a 100")
        d = Decimal(str(v))
        if not d.is_finite() or d < 0 or d > 100:
            raise ValueError("o % do imposto vai de 0 a 100")
        if d.as_tuple().exponent < -2 and d != d.quantize(Decimal("0.01")):
            raise ValueError("o % do imposto tem no máximo 2 casas")
        # -0 vira 0 (senão "-0.00" ficaria gravado e apareceria assim no Histórico).
        return d.quantize(Decimal("0.01")) + Decimal("0.00")


# ── Suprimentos ────────────────────────────────────────────────────────


class SuprimentosOut(BaseModel):
    id: UUID
    produto: str | None = None
    modelo: str | None = None
    nome_comercial: str | None = None
    certificado: str | None = None
    numero: str | None = None
    valor: Decimal | None = None
    inicio: date | None = None
    fim: date | None = None
    campos_manuais: list[str] | None = None
    pdf_nome: str | None = None
    tem_pdf: bool = False
    anatel_numero: str | None = None
    anatel_dados: dict | None = None
    anatel_consultado_em: datetime | None = None
    anatel_encontrado: bool | None = None
    inmetro_chave: str | None = None
    inmetro_dados: dict | None = None
    inmetro_consultado_em: datetime | None = None
    inmetro_encontrado: bool | None = None
    # Garantia (meses) do certificado (06/11/2026): vale para todos os
    # produtos da Tabela de Preços dele. None = não define; 0 = sem garantia.
    garantia_meses: int | None = None
    # Coluna SKU (M-69, 26/11/2026): os SKUs sem a tag ("dg017", "dg018"), em
    # ordem. É a ligação do certificado com os produtos.
    skus: list[str] = Field(default_factory=list)
    # Só na resposta de quem gravou a coluna SKU: SKUs que não existem em
    # produto nenhum ("dg999 não existe em nenhum produto"). Grava assim mesmo.
    avisos: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SuprimentosPatch(BaseModel):
    produto: str | None = None
    modelo: str | None = None
    nome_comercial: str | None = None
    # Anatel, Inmetro ou Anvisa (M-68, só manual); '' = sem. Isento saiu na
    # M-603 (produto isento não entra nesta tabela). Grava em
    # minúsculas (é o que as consultas e a Tabela de Preços comparam).
    certificado: str | None = None
    numero: str | None = None
    valor: Decimal | None = None
    inicio: date | None = None
    fim: date | None = None
    # 0 a 120 (0 = sem garantia); null = o certificado não define o prazo (os
    # produtos ficam com o que têm).
    garantia_meses: int | None = Field(None, ge=0, le=120)
    # Coluna SKU (M-69): lista ou texto ("dg017, dg018; dg019.ra"). Vírgula,
    # ponto e vírgula, espaço e quebra de linha separam; cada SKU é gravado sem
    # a tag; vazios saem e repetidos viram um só. null ou "" = sem SKU.
    skus: list[str] | str | None = None

    @field_validator("skus")
    @classmethod
    def _skus_sem_tag(cls, valor: list[str] | str | None) -> list[str]:
        return skus_da_entrada(valor)

    @field_validator("certificado")
    @classmethod
    def _certificado_aceito(cls, valor: str | None) -> str | None:
        # Fora da lista o banco recusaria (trava da 0083/0512) com erro 500.
        if valor is None:
            return None
        limpo = valor.strip().lower()
        if limpo and limpo not in CERTIFICADOS_ACEITOS:
            raise ValueError("Certificado: use Anatel, Inmetro, Anvisa ou deixe vazio.")
        return limpo


class CertificacoesFonteStatusOut(BaseModel):
    cnpj: str
    nome_empresa: str
    automatico: bool = True
    periodicidade: str = "diaria"
    ultimo_sucesso_em: datetime | None = None
    ultima_tentativa_em: datetime | None = None
    proxima_tentativa_em: datetime | None = None
    erro: str | None = None
    source_updated_at: datetime | None = None
    fonte_url: str
    resumo: dict | None = None


class CertificacoesAnatelStatusOut(CertificacoesFonteStatusOut):
    pass


class CertificacoesHistoricoOut(BaseModel):
    id: UUID
    ocorrido_em: datetime
    evento: str
    fonte: str = "anatel"
    chave_fonte: str | None = None
    antes: dict | None = None
    depois: dict


# ── Simulação ──────────────────────────────────────────────────────────


class SimulacaoOut(BaseModel):
    id: UUID
    numero_cotacao: str | None = None
    cliente: str | None = None
    data: date | None = None
    processo: str | None = None
    exportador: str | None = None
    pais_origem: str | None = None
    descricao: str | None = None
    fornecedor: str | None = None
    quantidade: int | None = None
    ncm: str | None = None
    descricao_ncm: str | None = None
    invoice_numero: str | None = None
    porto_origem: str | None = None
    porto_destino: str | None = None
    etd: date | None = None
    eta: date | None = None
    taxa_cambio: Decimal | None = None
    frete_seguro_usd: Decimal | None = None
    valor_unitario_usd: Decimal | None = None
    aliquota_ii: Decimal | None = None
    aliquota_ipi: Decimal | None = None
    aliquota_pis: Decimal | None = None
    aliquota_cofins: Decimal | None = None
    taxa_siscomex_brl: Decimal | None = None
    armazenagem_brl: Decimal | None = None
    despachante_sda_brl: Decimal | None = None
    despachante_honorarios_brl: Decimal | None = None
    corretagem_cambio_brl: Decimal | None = None
    inspecao_brl: Decimal | None = None
    outras_taxas_brl: Decimal | None = None
    taxa_bl_brl: Decimal | None = None
    aliquota_taxas_gerais: Decimal | None = None
    aliquota_impostos_fed: Decimal | None = None
    aliquota_icms: Decimal | None = None
    frete_nacional_usd: Decimal | None = None
    aliquota_intermediacao: Decimal | None = None
    lote_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


# Patch reusa todos os campos opcionais (model_dump(exclude_unset=True)
# permite editar 1 célula por vez sem mexer no resto).
class SimulacaoPatch(BaseModel):
    numero_cotacao: str | None = None
    cliente: str | None = None
    data: date | None = None
    processo: str | None = None
    exportador: str | None = None
    pais_origem: str | None = None
    descricao: str | None = None
    fornecedor: str | None = None
    quantidade: int | None = None
    ncm: str | None = None
    descricao_ncm: str | None = None
    invoice_numero: str | None = None
    porto_origem: str | None = None
    porto_destino: str | None = None
    etd: date | None = None
    eta: date | None = None
    taxa_cambio: Decimal | None = None
    frete_seguro_usd: Decimal | None = None
    valor_unitario_usd: Decimal | None = None
    aliquota_ii: Decimal | None = None
    aliquota_ipi: Decimal | None = None
    aliquota_pis: Decimal | None = None
    aliquota_cofins: Decimal | None = None
    taxa_siscomex_brl: Decimal | None = None
    armazenagem_brl: Decimal | None = None
    despachante_sda_brl: Decimal | None = None
    despachante_honorarios_brl: Decimal | None = None
    corretagem_cambio_brl: Decimal | None = None
    inspecao_brl: Decimal | None = None
    outras_taxas_brl: Decimal | None = None
    taxa_bl_brl: Decimal | None = None
    aliquota_taxas_gerais: Decimal | None = None
    aliquota_impostos_fed: Decimal | None = None
    aliquota_icms: Decimal | None = None
    frete_nacional_usd: Decimal | None = None
    aliquota_intermediacao: Decimal | None = None
    lote_id: UUID | None = None


# ── NCM Cache ──────────────────────────────────────────────────────────


class NCMOut(BaseModel):
    ncm: str
    descricao: str | None = None
    aliquota_ii: Decimal | None = None
    aliquota_ipi: Decimal | None = None
    aliquota_pis: Decimal | None = None
    aliquota_cofins: Decimal | None = None
    fetched_at: datetime
    updated_at: datetime
    # `cached` = True quando veio do banco; False quando acabou de bater
    # na brasilapi. Front pode mostrar um indicador "consultado agora".
    cached: bool = True


class NCMPatch(BaseModel):
    aliquota_ii: Decimal | None = None
    aliquota_ipi: Decimal | None = None
    aliquota_pis: Decimal | None = None
    aliquota_cofins: Decimal | None = None


# ── DNP ────────────────────────────────────────────────────────────────


class DNPConfigOut(BaseModel):
    dolar_dia: Decimal | None = None
    certificado: Decimal | None = None
    updated_at: datetime


class DNPConfigPatch(BaseModel):
    dolar_dia: Decimal | None = None
    certificado: Decimal | None = None


class DNPProdutoOut(BaseModel):
    id: UUID
    produto: str | None = None
    link: str | None = None
    fabrica: str | None = None
    modelo: str | None = None
    moq: int | None = None
    descricao: str | None = None
    foto_url: str | None = None
    valor_usd: Decimal | None = None
    projecao_compra: int | None = None
    fator: Decimal | None = None
    venda_estimada: Decimal | None = None
    frete: Decimal | None = None
    comissao: Decimal | None = None
    inmetro: str | None = None
    obs: str | None = None
    created_at: datetime
    updated_at: datetime


class DNPProdutoPatch(BaseModel):
    produto: str | None = None
    link: str | None = None
    fabrica: str | None = None
    modelo: str | None = None
    moq: int | None = None
    descricao: str | None = None
    # foto_url is set via the dedicated photo-upload endpoint, not by
    # the cell-by-cell PATCH used for the rest of the row.
    valor_usd: Decimal | None = None
    projecao_compra: int | None = None
    fator: Decimal | None = None
    venda_estimada: Decimal | None = None
    frete: Decimal | None = None
    comissao: Decimal | None = None
    inmetro: str | None = None
    obs: str | None = None


# ── Valuation (relatório 3 meses) ────────────────────────────────────────
# Porta web do antigo PDF faturamento_3meses_pdf.py (projeto ClaudeCode).
# Mesmas regras de cálculo; lê davinci.bling_orders / valuation / stores /
# situacao_bling ao vivo (atualizadas pela rotina diária das 5h).


class ValuationMesOut(BaseModel):
    """Saldos = último valor preenchido do mês, campo a campo (cada robô
    grava num horário; a linha do dia fica parcial entre eles); rentabilidade
    = SUM do mês (fluxo). `data_snapshot` = data mais recente com algum saldo;
    `*_em` = data da leitura de cada saldo (tooltip da célula). Valores em
    float (arredondados) p/ o front consumir como número direto no JSON."""

    mes: date
    caixa: float | None = None
    receber: float | None = None
    estoque: float | None = None
    total: float | None = None
    rentabilidade: float | None = None
    data_snapshot: date | None = None
    caixa_em: date | None = None
    receber_em: date | None = None
    estoque_em: date | None = None


class OperacionalLinhaOut(BaseModel):
    """Uma métrica do quadro "Operacional — 3 meses". `valores` tem um item por
    mês, alinhado a `OperacionalSecaoOut.meses`. `formato` diz como o front
    renderiza: 'brl' (moeda; Reembolso pode vir com sinal) ou 'pct' (Taxa de
    Perdimento). Valor None = sem dado no mês (Taxa quando faturamento = 0)."""

    chave: str
    label: str
    formato: str  # 'brl' | 'pct'
    descricao: str  # explicação da fórmula (tooltip "informativo" no hover)
    valores: list[float | None]


class OperacionalSecaoOut(BaseModel):
    """Quadro operacional dos últimos 3 meses (substitui a antiga Eficácia).
    `meses` = 1º-dia-do-mês de cada coluna; `linhas` = as métricas, em ordem."""

    meses: list[date]
    linhas: list[OperacionalLinhaOut]


class ComercialMembroOut(BaseModel):
    """Um membro (ex. "1.1") dentro de uma empresa, com duas séries por mês
    (alinhadas a `ComercialSecaoOut.meses`): `aguardando_devolucao` (R$ dos
    pedidos em Aguardando Devolução) e `taxa_devolucao` (%)."""

    label: str
    aguardando_devolucao: list[float | None]
    taxa_devolucao: list[float | None]


class ComercialEmpresaOut(BaseModel):
    """Resumo de uma equipe do cadastro (M-937: uma por equipe de Cadastros ›
    Venda › Equipe, com o Nome, A–Z; "Sem equipe" no fim, só com dados).

    `empresa` e `membros` mantêm o formato anterior da API; `empresa` é o
    número da equipe (None = sem equipe) e `membros` fica vazio.
    """

    empresa: int | None = None
    label: str
    aguardando_devolucao: list[float | None]
    taxa_devolucao: list[float | None]
    membros: list[ComercialMembroOut]


class ComercialSecaoOut(BaseModel):
    """Total geral e resumos por equipe comercial, sem divisão por membro.

    `empresas` mantém o nome anterior da API para compatibilidade.
    """

    meses: list[date]
    total_aguardando_devolucao: list[float | None]
    total_taxa_devolucao: list[float | None]
    desc_aguardando_devolucao: str
    desc_taxa_devolucao: str
    empresas: list[ComercialEmpresaOut]


class FaturamentoGrpLinhaOut(BaseModel):
    """Uma linha (marketplace ou categoria) de um mês. Faturamento considera
    as situações aplicáveis; custo/rentabilidade/margem só Entregue."""

    grp: str
    faturamento: float
    custo: float
    rentabilidade: float
    margem: float | None = None  # rentabilidade / custo (%)
    # M-1065 (no lugar do Giro, que passava de 100%; só no bloco por CATEGORIA, None por
    # plataforma):
    #   pct_vendido = custo dos produtos vendidos da categoria ÷ (esse vendido + o estoque que
    #   sobrou no fim do mês) × 100, até 100%;
    #   meses_vender = estoque que sobrou ÷ vendido do mês (no mês em andamento, projetado).
    # O estoque: de 12/2026 em diante, o do Estoque do DaVinci pelo centro de custo; antes, a foto
    # do Bling. Kit compartilha o estoque da categoria-base (Celular Kit → Celular, Mala Kit →
    # Mala); Acessórios Celular e Insumos caem no estoque de Celular.
    pct_vendido: float | None = None
    meses_vender: float | None = None


class FaturamentoMesSecaoOut(BaseModel):
    mes: date
    linhas: list[FaturamentoGrpLinhaOut]
    total_faturamento: float
    total_custo: float
    total_rentabilidade: float
    total_margem: float | None = None
    total_pct_vendido: float | None = None
    total_meses_vender: float | None = None


class ValuationReportOut(BaseModel):
    gerado_em: datetime
    situacoes_label: str
    valuation_meses: list[ValuationMesOut]
    operacional: OperacionalSecaoOut
    comercial: ComercialSecaoOut
    por_marketplace: list[FaturamentoMesSecaoOut]
    por_categoria: list[FaturamentoMesSecaoOut]


# ── Dashboard da Valuation (M-1062, Prévia 156, 17/12/2026) ─────────────
# GET /api/financeiro/valuation/dashboard (services/valuation_dashboard). A régua é a da Margem
# operacional do Resumo; o estoque que sobrou é o do Estoque do DaVinci (o ERP).


class DashboardPlataformaOut(BaseModel):
    codigo: str  # "" = sem plataforma
    nome: str


class DashboardCentroOut(BaseModel):
    id: str  # "" = sem centro de custo
    nome: str


class DashboardOpcoesOut(BaseModel):
    plataformas: list[DashboardPlataformaOut]
    centros: list[DashboardCentroOut]
    produtos: list[str]


class DashboardTotaisOut(BaseModel):
    faturamento: float
    rentabilidade: float
    rentabilidade_pct: float | None = None  # rentabilidade ÷ faturamento × 100
    custo_vendido: float  # preço de custo × quantidade
    # O estoque que sobrou no fim (null: antes de 03/12/2026 ou o ERP fora do ar).
    estoque_fim: float | None = None
    pct_vendido: float | None = None  # vendido ÷ (vendido + estoque) × 100, até 100
    meses_para_vender: float | None = None  # estoque ÷ (vendido ÷ meses)
    pedidos: int


class DashboardPontoOut(BaseModel):
    data: date  # o dia, ou o 1º dia do mês
    faturamento: float
    rentabilidade: float
    base: float  # o divisor da Rentabilidade % do ponto
    custo_vendido: float
    pedidos: int


class DashboardSerieOut(DashboardTotaisOut):
    chave: str  # "total" sem Comparar; liga a série à rota /horario
    nome: str
    pontos: list[DashboardPontoOut]


class ValuationDashboardOut(BaseModel):
    inicio: date
    fim: date
    agrupar: str
    comparar: list[str]
    opcoes: DashboardOpcoesOut
    totais: DashboardTotaisOut
    series: list[DashboardSerieOut]


# M-1063: a soma das vendas por hora do dia (GET /api/financeiro/valuation/dashboard/horario), das
# vendas que o ERP lê direto das contas (a hora existe desde 09/11/2026).


class HorarioHoraOut(BaseModel):
    hora: int  # 0-23, São Paulo
    valor: float
    pedidos: int
    pct: float  # valor da hora ÷ valor da série com hora × 100


class HorarioSerieOut(BaseModel):
    chave: str  # a mesma da série do Dashboard
    nome: str
    horas: list[HorarioHoraOut]
    melhores: list[int]  # as 3 horas de maior valor, em ordem de hora


class ValuationHorarioOut(BaseModel):
    series: list[HorarioSerieOut]
    pedidos: int  # vendas com hora no conjunto
    horas: list[HorarioHoraOut]
    fortes: list[int]  # as 6 de maior valor
    pct_fortes: float  # quanto do valor as 6 somam (%)
    fracas: list[int]  # as 5 de menor valor


# ── Estoque Bling (aba "Estoque Bling" da página Valuation) ──────────────


class EstoqueBlingLocalOut(BaseModel):
    local: str  # PI, SA, SP, RA, CD, CI, US, Eletro, Mala, Outros
    qtd: int
    valor: float


class ValuationUnlockIn(BaseModel):
    password: str


class ValuationUnlockOut(BaseModel):
    token: str
    expires_in: int  # segundos


class EstoqueBlingSnapshotOut(BaseModel):
    """Último snapshot diário do estoque Bling, gravado pelo cron arq
    `valuation_estoque_snapshot` (~08h BRT). `data` é a data SP do crawl;
    `updated_at` é o momento exato em que o snapshot foi gravado."""

    data: date
    updated_at: datetime
    total_qtd: int
    total_valor: float
    locais: list[EstoqueBlingLocalOut]


# ── Saldo por marketplace (aba "Saldo Marketplace" da página Valuation) ──
# Snapshot gravado pela rotina externa AdsPower Contabilidade (run_all.py),
# desktop-only. Uma célula por loja × marketplace mostra disponível / a receber.


class SaldoMarketplaceCelulaOut(BaseModel):
    disponivel: float | None = None
    a_receber: float | None = None
    # Nota operacional quando não há valor real (ex.: "Deslogado",
    # "Verificação pendente"). Quando presente, a página mostra a nota
    # em vez de "—" / "R$ 0,00". Célula com nota não entra nos totais.
    nota: str | None = None


class SaldoMarketplaceLojaOut(BaseModel):
    loja: str
    # chave = marketplace (ml, shopee, amazon, …). Só vêm os presentes.
    saldos: dict[str, SaldoMarketplaceCelulaOut]
    # Total a receber da loja (soma dos a_receber dos marketplaces presentes).
    total_a_receber: float


class SaldoMarketplaceSnapshotOut(BaseModel):
    """Último snapshot diário de saldos por loja/marketplace. `total_a_receber`
    coincide com valuation.receber do dia (aba Resumo → "A Receber")."""

    data: date
    updated_at: datetime
    # Colunas da planilha, em ordem fixa preferida + extras no fim.
    marketplaces: list[str]
    lojas: list[SaldoMarketplaceLojaOut]
    total_a_receber: float
    total_disponivel: float
