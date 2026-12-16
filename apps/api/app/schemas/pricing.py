import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
)

from app.schemas.users import STOCK_TAGS, CommercialTeam

# --------------------------------------------------------------- pricing accounts

_DIAS_NO_MES = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _dia_mes(valor: str) -> str:
    """Desconto até / Cupom até (M-11): só "DD/MM" com dia e mês que existem
    (sem ano: 29/02 vale)."""
    m = re.fullmatch(r"(\d{2})/(\d{2})", valor)
    if not m or not 1 <= int(m[2]) <= 12 or not 1 <= int(m[1]) <= _DIAS_NO_MES[int(m[2]) - 1]:
        raise ValueError("use dia/mês válido, ex.: 26/06")
    return valor


def duas_casas(valor: Decimal | None) -> Decimal | None:
    """% com as 2 casas do banco (NUMERIC(5,2)), arredondado meio para cima.

    Revisão da M-56 (25/11/2026): a conferência do Custo total tem de usar o
    valor que FICA gravado; sem isto, 3,333 + 3,333 + 3,333 = 9,999 passava num
    teto de 9,99 e o banco gravava 3,33 × 3 = 9,99 (ou o contrário: a mensagem
    mostrava um número que não é o gravado)."""
    if valor is None:
        return None
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# "26/06" (sem ano) e % de 0 a 100 (4 = 4%; o banco guarda 2 casas) — o mesmo
# CHECK do banco (migration 0502); fora disso, 422 em vez de erro do banco. O %
# já sai com as 2 casas do banco (`duas_casas`).
DiaMes = Annotated[str, AfterValidator(_dia_mes)]
PctConta = Annotated[Decimal, Field(ge=0, le=100), AfterValidator(duas_casas)]


class PricingAccountBase(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    platform: str
    listing_type: str | None = None
    # Inputs may set the root either via `segment_id` (preferred) or via the
    # legacy `department` slug; outputs always include both for UI compat.
    segment_id: UUID | None = None
    department: str | None = None
    kit_number: int = Field(default=1, ge=1, le=8)
    commission: Decimal | None = None
    margin1: Decimal | None = None
    shipping1: Decimal | None = None
    margin2: Decimal | None = None
    shipping2: Decimal | None = None
    margin3: Decimal | None = None
    shipping3: Decimal | None = None
    margin4: Decimal | None = None
    shipping4: Decimal | None = None
    margin5: Decimal | None = None
    shipping5: Decimal | None = None
    # M-93 (migration 0520): posições 6..10 (até 10 categorias de venda por tabela de Contas).
    margin6: Decimal | None = None
    shipping6: Decimal | None = None
    margin7: Decimal | None = None
    shipping7: Decimal | None = None
    margin8: Decimal | None = None
    shipping8: Decimal | None = None
    margin9: Decimal | None = None
    shipping9: Decimal | None = None
    margin10: Decimal | None = None
    shipping10: Decimal | None = None
    server: str | None = None
    email: str | None = None
    phone: str | None = None
    shipping_address: str | None = None
    return_address: str | None = None
    observation: str | None = None
    observation2: str | None = None
    observation3: str | None = None
    discount: str | None = None
    affiliate: str | None = None
    ads: str | None = None
    coupon: str | None = None
    offer: str | None = None
    # M-11: os campos da tela no lugar de discount/coupon/affiliate/offer.
    desconto_ate: DiaMes | None = None
    cupom_ate: DiaMes | None = None
    afiliado_pct: PctConta | None = None
    oferta_limite_pct: PctConta | None = None
    # M-55/M-56 (25/11/2026): Desconto % e Custo total % (este só o ADM grava).
    desconto_pct: PctConta | None = None
    custo_total_pct: PctConta | None = None
    # M-85 (26/11/2026): Margem mínima % (25 = 25%), só o ADM vê e grava. M-86:
    # preenchida, o Custo total é calculado pelo servidor (não se digita).
    margem_minima_pct: PctConta | None = None
    # M-586 (07/12/2026): a caixinha "Salvado" (Vendas › Contas) — marcada, a linha Salvado
    # precisa de anúncio nesta conta (cartão vermelho sem ele, mesmo sem preço).
    exige_anuncio_salvado: bool = False
    store_info_id: UUID | None = None
    integration_id: UUID | None = None
    sort_order: int = 0
    # Slot ↔ segment binding. Each slot{N}_segment_id pins the segment that
    # margin{N}/shipping{N} apply to (e.g. slot1=Acessórios, slot2=Diversos).
    # NULL means "not assigned"; UI falls back to TYPE_HEADERS ordering when
    # rendering. Mirrors the columns added by migration 0048.
    slot1_segment_id: UUID | None = None
    slot2_segment_id: UUID | None = None
    slot3_segment_id: UUID | None = None
    slot4_segment_id: UUID | None = None
    slot5_segment_id: UUID | None = None
    slot6_segment_id: UUID | None = None
    slot7_segment_id: UUID | None = None
    slot8_segment_id: UUID | None = None
    slot9_segment_id: UUID | None = None
    slot10_segment_id: UUID | None = None


class PricingAccountCreate(PricingAccountBase):
    password: str | None = None


class PricingAccountPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    platform: str | None = None
    listing_type: str | None = None
    segment_id: UUID | None = None
    department: str | None = None
    kit_number: int | None = Field(default=None, ge=1, le=8)
    commission: Decimal | None = None
    margin1: Decimal | None = None
    shipping1: Decimal | None = None
    margin2: Decimal | None = None
    shipping2: Decimal | None = None
    margin3: Decimal | None = None
    shipping3: Decimal | None = None
    margin4: Decimal | None = None
    shipping4: Decimal | None = None
    margin5: Decimal | None = None
    shipping5: Decimal | None = None
    # M-93 (migration 0520): posições 6..10 (até 10 categorias de venda por tabela de Contas).
    margin6: Decimal | None = None
    shipping6: Decimal | None = None
    margin7: Decimal | None = None
    shipping7: Decimal | None = None
    margin8: Decimal | None = None
    shipping8: Decimal | None = None
    margin9: Decimal | None = None
    shipping9: Decimal | None = None
    margin10: Decimal | None = None
    shipping10: Decimal | None = None
    server: str | None = None
    email: str | None = None
    password: str | None = None
    phone: str | None = None
    shipping_address: str | None = None
    return_address: str | None = None
    observation: str | None = None
    observation2: str | None = None
    observation3: str | None = None
    discount: str | None = None
    affiliate: str | None = None
    ads: str | None = None
    coupon: str | None = None
    offer: str | None = None
    # M-11: os campos da tela no lugar de discount/coupon/affiliate/offer.
    desconto_ate: DiaMes | None = None
    cupom_ate: DiaMes | None = None
    afiliado_pct: PctConta | None = None
    oferta_limite_pct: PctConta | None = None
    desconto_pct: PctConta | None = None
    custo_total_pct: PctConta | None = None
    margem_minima_pct: PctConta | None = None
    # M-586: só true/false (null = 422; fora do pedido = não mexe). Quem edita Contas grava.
    exige_anuncio_salvado: bool = False
    store_info_id: UUID | None = None
    integration_id: UUID | None = None
    sort_order: int | None = None
    slot1_segment_id: UUID | None = None
    slot2_segment_id: UUID | None = None
    slot3_segment_id: UUID | None = None
    slot4_segment_id: UUID | None = None
    slot5_segment_id: UUID | None = None
    slot6_segment_id: UUID | None = None
    slot7_segment_id: UUID | None = None
    slot8_segment_id: UUID | None = None
    slot9_segment_id: UUID | None = None
    slot10_segment_id: UUID | None = None


class EquipeDaConta(BaseModel):
    """Uma equipe de vendas que enxerga a conta: o número de
    store_info.sales_team (101/102/103) e o rótulo da tela ("Equipe 1/2/3")."""

    numero: int
    nome: str


class PricingAccountOut(PricingAccountBase):
    model_config = ConfigDict(from_attributes=True)
    # M-10 (18/11/2026): kit, comissão, margens e fretes saem null para quem
    # não é administrador (routers/pricing.py, _CAMPOS_SO_ADMIN).
    kit_number: int | None = None
    id: UUID
    user_id: UUID
    has_password: bool = False
    created_at: datetime
    updated_at: datetime
    # Resolved segment names for each slot (read-only; router fills these).
    slot1_segment_name: str | None = None
    slot2_segment_name: str | None = None
    slot3_segment_name: str | None = None
    slot4_segment_name: str | None = None
    slot5_segment_name: str | None = None
    slot6_segment_name: str | None = None
    slot7_segment_name: str | None = None
    slot8_segment_name: str | None = None
    slot9_segment_name: str | None = None
    slot10_segment_name: str | None = None
    # Catálogo ML (06/10/2026). Só saída: a filha nasce/morre pelo
    # POST /accounts/{id}/catalogo. Na filha (canal='catalogo') comissão,
    # margens, fretes, kit_number e anotações saem com os valores da BASE
    # (a filha não guarda números). Na base, `conta_catalogo_id` é a filha
    # (None = catálogo desligado).
    canal: str = "kit"
    conta_base_id: UUID | None = None
    conta_catalogo_id: UUID | None = None
    # Margem própria do catálogo (07/10/2026), só na filha: {"1".."10" (M-93): margem
    # própria do tipo, ou null = usa a da base}. Os margin1..10 acima continuam
    # com os da base. Grava com PATCH /accounts/{filha} {"marginN": ...} (só
    # margens; null volta à da base). Desligar o catálogo apaga a filha e as
    # margens próprias: ao religar, a filha nova nasce sem nenhuma.
    margens_catalogo: dict[str, Decimal | None] | None = None
    # M-53 (25/11/2026): o Clássico e o Premium da mesma conta ML de kit têm o
    # mesmo `par_id` (a aba Contas junta os dois numa linha; gravar numa linha
    # grava nas duas). Null = linha sem par (as outras plataformas, a coluna de
    # catálogo e conta ML com um tipo só).
    par_id: UUID | None = None
    # Coluna "Equipe" da aba Contas (03/11/2026): as equipes de vendas cuja
    # cerca deixa ver esta conta (a loja dela, pela régua de
    # `escopo_das_equipes`). Vazia = sem equipe. A filha sai com as da base.
    # Preenchida no /accounts e nas respostas de UMA conta (create/patch/
    # department/catálogo); o /grid não calcula (a grade não mostra).
    equipes: list[EquipeDaConta] = []


class ContaCatalogoIn(BaseModel):
    ativo: bool


# Comissão é fração (0.14 = 14%), como `commission`.
ComissaoMl = Annotated[Decimal | None, Field(ge=0, lt=1)]


class ComissaoMlIn(BaseModel):
    """M-53: a comissão do Clássico e a do Premium da conta ML, gravadas
    juntas (PUT /accounts/{id}/comissao-ml). Null apaga."""

    classico: ComissaoMl
    premium: ComissaoMl


class ComissaoMlOut(BaseModel):
    classico: PricingAccountOut
    premium: PricingAccountOut


class ContaCatalogoOut(BaseModel):
    ativo: bool
    conta: PricingAccountOut
    conta_catalogo: PricingAccountOut | None = None


# --------------------------------------------------------------- pricing products

# M-293 (02/12/2026): a Prioridade de estoque deixou de ser gravada pela Tabela de Preços. Ela é
# escolhida no Estoque, dentro do produto (`produto_regras.prioridade_estoque`, PUT
# /api/produto-regras/{sku}), e é de lá que o robô lê. A coluna da linha
# (`pricing_products.prioridade_estoque`) fica PARADA no banco (não é apagada) e ainda sai na
# resposta, só para leitura: o PATCH que a manda recebe 400 `prioridade_pelo_estoque` (para todos,
# qualquer valor, null também) e o POST de produto novo não a grava. O validador de antes
# (SUFFIX_TAGS) saiu: um valor inválido também recebe o 400 com o texto, não um 422.


class PricingProductBase(BaseModel):
    sku: str = Field(min_length=1, max_length=2048)
    name: str = Field(min_length=1, max_length=512)
    # Either `segment_id` (preferred, must be a leaf) or the legacy
    # (`department` + `product_type`) pair. Router resolves to segment_id.
    segment_id: UUID | None = None
    department: str | None = None
    product_type: int | None = None
    bling_cost_price: Decimal | None = None
    cost_kit1: Decimal = Decimal("0")
    cost_kit2: Decimal | None = None
    cost_kit3: Decimal | None = None
    cost_kit4: Decimal | None = None
    cost_kit5: Decimal | None = None
    cost_kit6: Decimal | None = None
    cost_kit7: Decimal | None = None
    cost_kit8: Decimal | None = None
    # Custo base do anúncio de catálogo do ML (coluna "Catálogo"). None = sem.
    preco_catalogo: Decimal | None = None
    description: str | None = None
    model: str | None = None
    ean: str | None = None
    is_active: bool = True
    # Link das fotos do produto (pasta do MEGA com todas as cores).
    fotos_url: str | None = None
    # Caminho da pasta na conta MEGA (gerido pela sincronização/upload).
    fotos_path: str | None = None
    product_id: UUID | None = None
    # Tag de estoque prioritária da linha (Eduardo 2026-08-27). M-293 (02/12/2026): só leitura — a
    # coluna fica parada no banco; a prioridade que vale é a do produto, no Estoque. O POST de
    # produto novo ignora o que vier aqui (routers/pricing.create_product); o PATCH recusa.
    prioridade_estoque: str | None = None
    # Prazo da garantia do produto, em meses (coluna "Garantia (meses)",
    # 06/11/2026). None = sem prazo cadastrado; 0 = sem garantia ("se for
    # avulso não tem garantia", 06/11/2026).
    garantia_meses: int | None = Field(None, ge=0, le=120)


class PricingProductCreate(PricingProductBase):
    pass


class PricingProductPatch(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=2048)
    name: str | None = Field(default=None, min_length=1, max_length=512)
    segment_id: UUID | None = None
    department: str | None = None
    product_type: int | None = None
    bling_cost_price: Decimal | None = None
    cost_kit1: Decimal | None = None
    cost_kit2: Decimal | None = None
    cost_kit3: Decimal | None = None
    cost_kit4: Decimal | None = None
    cost_kit5: Decimal | None = None
    cost_kit6: Decimal | None = None
    cost_kit7: Decimal | None = None
    cost_kit8: Decimal | None = None
    preco_catalogo: Decimal | None = None
    description: str | None = None
    model: str | None = None
    ean: str | None = None
    is_active: bool | None = None
    fotos_url: str | None = None
    product_id: UUID | None = None
    # M-293 (02/12/2026): a Prioridade é escolhida no Estoque, dentro do produto. Fica aqui só para
    # o PATCH que ainda a mandar (qualquer valor, null também) receber 400 prioridade_pelo_estoque
    # ("Nada foi gravado.") em vez de ser ignorado calado — o molde do certificacao_id abaixo.
    prioridade_estoque: str | None = None
    # Coluna Modelo da aba Produtos: só leitura desde a M-69 (26/11/2026).
    # Fica aqui só para o PATCH que ainda o mandar receber 400
    # certificado_pela_certificacoes ("definido em Importação › Certificações")
    # em vez de ser ignorado calado.
    certificacao_id: UUID | None = None
    # Coluna "Garantia (meses)" (06/11/2026): 0 a 120 (0 = sem garantia);
    # null apaga o prazo. Produto cujo certificado tem garantia: grava no
    # CERTIFICADO e vale para todos os produtos dele (null aí = 422
    # garantia_do_certificado: apaga-se na Certificações).
    garantia_meses: int | None = Field(None, ge=0, le=120)
    # Coluna Validade (06/11/2026): era o Fim do certificado, editado pela sub-aba Produtos.
    # M-529 (06/12/2026): a Validade muda só na Compras › Certificações; fica aqui só para o
    # PATCH que ainda a mandar receber 400 validade_pela_certificacoes (nada gravado) em vez de
    # ser ignorado calado — o molde do certificacao_id acima.
    certificado_fim: date | None = None


class CertificacaoDoProdutoOut(BaseModel):
    """A linha da Certificações do produto: a da coluna SKU da Certificações
    ou, sem ela, a gravada (certificacao_id) — M-69,
    services/certificacao_produto.py. Só saída."""

    id: UUID
    produto: str | None = None
    modelo: str | None = None
    certificado: str | None = None  # anatel / inmetro / anvisa / isento
    numero: str | None = None
    fim: date | None = None  # validade (coluna Fim da Certificações)
    # Garantia (meses) do certificado (06/11/2026). Com valor, a coluna
    # Garantia (meses) do produto vem dele; None = o produto tem a dele.
    garantia_meses: int | None = None


class PricingProductOut(PricingProductBase):
    model_config = ConfigDict(from_attributes=True)
    sku: str = Field(max_length=2048)
    name: str = Field(max_length=512)
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    # Contagem de mídias na pasta do MEGA (NULL = nunca contado).
    fotos_count: int | None = None
    videos_count: int | None = None
    # Embalagens: subpasta "Embalagens" dentro da pasta de fotos (29/09/2026).
    # Só saída — quem grava é o envio/contagem do MEGA (routers/pricing_mega),
    # por isso Patch e Import não ganham estes campos.
    embalagens_url: str | None = None
    embalagens_path: str | None = None
    embalagens_count: int | None = None
    midias_contadas_em: datetime | None = None
    # Colunas Modelo / Nº do certificado / Validade da aba Produtos
    # (05/11/2026). Desde a M-69 (26/11/2026): o certificado da coluna SKU da
    # Certificações; sem ele, o gravado (certificacao_id). A ligação pelo nome
    # saiu.
    certificacao_id: UUID | None = None
    certificacao: CertificacaoDoProdutoOut | None = None
    # Os códigos da linha ("dg052,dg053") caem em certificados DIFERENTES na
    # coluna SKU: os nomes deles (Modelo, senão Nome comercial, Número,
    # Produto). O sistema não escolhe sozinho: vale o gravado e a tela avisa.
    certificacao_conflito: list[str] = Field(default_factory=list)
    # M-296 (02/12/2026): a coluna Prioridade da aba Produtos, só leitura — a prioridade do
    # produto no Estoque (produto_regras.prioridade_estoque, pelo número sem a tag) para os números
    # da linha, como texto pronto: ".sp", ".sp (2 de 4)", ".ci (1 de 4) · .sp (2 de 4)"; None =
    # nenhum (a tela mostra "—"). Só saída (services/pricing/prioridade_linha). A grade não lê
    # (fica None; a aba Tabela não mostra a coluna). A `prioridade_estoque` acima é a coluna
    # antiga da linha, que a tela não usa mais.
    prioridade_produto: str | None = None


class PricingProductImportItem(BaseModel):
    """Lenient row used by /products/import — empty SKUs are skipped, not rejected."""
    sku: str = ""
    name: str = ""
    segment_id: UUID | None = None
    department: str | None = None
    product_type: int | None = None
    bling_cost_price: Decimal | None = None
    cost_kit1: Decimal = Decimal("0")
    cost_kit2: Decimal | None = None
    cost_kit3: Decimal | None = None
    cost_kit4: Decimal | None = None
    cost_kit5: Decimal | None = None
    cost_kit6: Decimal | None = None
    cost_kit7: Decimal | None = None
    cost_kit8: Decimal | None = None
    preco_catalogo: Decimal | None = None
    description: str | None = None
    model: str | None = None
    ean: str | None = None
    is_active: bool = True
    product_id: UUID | None = None


class PricingProductImport(BaseModel):
    """Bulk import payload (idempotent on (user_id, sku))."""
    items: list[PricingProductImportItem]


class PricingProductImportResult(BaseModel):
    created: int
    updated: int
    skipped: int


# -------------------------------------------------------------- pricing overrides

class PricingOverrideBase(BaseModel):
    pricing_product_id: UUID
    pricing_account_id: UUID
    price_override: Decimal | None = None
    cell_status: str = "auto"
    # Optional on the upsert path: if absent we preserve whatever's
    # already stored. The dedicated /overrides/cell-color endpoint is
    # the canonical way to set it.
    cell_color: str | None = None


class PricingOverrideUpsert(PricingOverrideBase):
    pass


class PricingOverrideCellStatus(BaseModel):
    pricing_product_id: UUID
    pricing_account_id: UUID
    cell_status: str


class PricingOverrideCellColor(BaseModel):
    pricing_product_id: UUID
    pricing_account_id: UUID
    cell_color: str | None = None  # None = clear the highlight


class PricingOverrideOut(PricingOverrideBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime


# ----------------------------------------------------------------- push + grid

class PricingPushIn(BaseModel):
    pricing_account_id: UUID
    pricing_product_id: UUID


class PricingPushBatchIn(BaseModel):
    items: list[PricingPushIn]


class PricingPushItemOut(BaseModel):
    pricing_account_id: UUID
    pricing_product_id: UUID
    ok: bool
    code: str
    detail: str | None = None
    price: Decimal | None = None
    item_id: str | None = None
    variation_id: str | None = None
    cached: bool = False
    # O detalhe do envio (conta usada e um item por anúncio em `links`) — a tela
    # conta os anúncios que receberam o preço.
    payload: dict | None = None


class PricingPushOut(BaseModel):
    results: list[PricingPushItemOut]


class PricingGridCatalogoAnuncio(BaseModel):
    external_id: str
    status: str | None = None  # active/paused/under_review/closed/inactive (lido na varredura)
    listing_type: str | None = None
    sincronizado_com: list[str] = []
    # Motivo de ESTE anúncio não receber: mesmo_anuncio (outra linha da tabela
    # também casa com ele) | sincronizado | pausado | em_revisao | encerrado |
    # so_catalogo (célula de Kit: o anúncio é da coluna Catálogo).
    bloqueio: str | None = None
    # M-329 (03/12/2026): só no bloqueado 'pausado' com status 'paused' — o
    # estoque do produto do vínculo (o da conferência, lotes de venda somados);
    # null nos outros, produto inativo, vínculo morto ou erro na leitura.
    estoque_produto: int | None = None
    # M-329: só nos bloqueados pausado/em_revisao/encerrado — há na célula
    # outro anúncio ativo, sem bloqueio, do mesmo produto? null nos outros.
    outro_ativo: bool | None = None


class PricingGridCatalogo(BaseModel):
    """Célula de conta de catálogo: para onde vai o preço e, se não vai, por quê."""
    anuncios: list[PricingGridCatalogoAnuncio] = []
    # None | sem_anuncio | mesmo_anuncio | sincronizado | pausado | em_revisao |
    # encerrado | sem_tipo | sem_preco_catalogo | so_catalogo (só célula de Kit)
    bloqueio: str | None = None
    texto: str | None = None


class PricingGridSalvadoAnuncio(BaseModel):
    """M-586 (07/12/2026): um anúncio vinculado VIVO da célula (vínculo morto não entra)."""

    external_id: str
    variation_id: str | None = None
    # O status gravado na varredura (hoje só o ML guarda: active/paused/under_review/closed/
    # inactive); null = não lido (Shopee, TikTok...).
    status: str | None = None
    # Como o M-329: só no ML com status 'paused' — o estoque do produto do vínculo (lotes de
    # venda somados); null nos outros, produto inativo ou erro na leitura.
    estoque_produto: int | None = None


class PricingGridSalvado(BaseModel):
    """M-586: célula de linha Salvado (todos os códigos com a Condição Salvado) numa conta de
    Kit com a caixinha Salvado marcada e com integração — com preço ou sem. `anuncios` = os
    vínculos vivos que casam com a linha (a régua da Conferência e do envio); [] = sem anúncio
    nesta conta (cartão vermelho "Salvado sem anúncio nesta conta")."""

    anuncios: list[PricingGridSalvadoAnuncio] = []


class PricingGridCell(BaseModel):
    pricing_account_id: UUID
    pricing_product_id: UUID
    price: Decimal | None = None
    # computed | override | locked | disabled | missing_inputs | sucata (M-864, 14/12/2026: linha
    # SUCATA — price null e cell_status "auto" em toda conta; a tela mostra "—" e não envia).
    source: str
    cell_status: str = "auto"
    has_override: bool = False
    cell_color: str | None = None
    # Nas colunas de catálogo (conta canal='catalogo'). Na de Kit só quando a
    # conta tem o catálogo ligado e o único anúncio que casa é de catálogo
    # (bloqueio 'so_catalogo'); None nas outras.
    catalogo: PricingGridCatalogo | None = None
    # M-586: só na célula de linha Salvado × conta de Kit marcada (com integração); None nas
    # outras (e se a leitura falhar: a tela não acende o "sem anúncio" por ela).
    salvado: PricingGridSalvado | None = None


class CondicaoDoCodigoOut(BaseModel):
    """M-195: um código da linha (peça de `pecas_da_linha`) e as condições dele, como o Produtos 2
    mostra (A–Z; [] = sem condição)."""

    codigo: str
    nomes: list[str] = Field(default_factory=list)


class ModeloDoCodigoOut(BaseModel):
    """M-288 (02/12/2026): um código da linha (a mesma peça e a mesma ordem de `condicao_codigos`)
    e o Produto modelo dele (`produto_regras.produto_modelo_id`; [] = sem modelo)."""

    codigo: str
    nomes: list[str] = Field(default_factory=list)


class CondicaoVendaDoCodigoOut(BaseModel):
    """M-288 (02/12/2026): um código da linha com Condição de venda que vale e o resumo dele, o
    mesmo do Estoque ("até 31/12 · piso 5%"). Só para o administrador."""

    codigo: str
    resumo: str


class CampoDoCadastroOut(BaseModel):
    """M-528 (06/12/2026): uma coluna do cadastro na linha da tela Vendas, juntando os códigos da
    linha (services/pricing/colunas_cadastro). Todos com o mesmo valor → `valor` e `divergente`
    False; diferem ou algum não tem → o valor que mais aparece entre os que têm (a tela mostra em
    cinza), `divergente` True e `diferentes` = quem difere, pronto para a dica ("dg115: sem
    medida", "dg054: 0,45"). Nenhum com valor → None (a tela mostra "—"); 0 é 0."""

    valor: int | float | str | None = None
    divergente: bool = False
    diferentes: list[str] = Field(default_factory=list)


class PricingGridProductOut(PricingProductOut):
    """A linha da grade = a do /products + a coluna Condição (M-195, 30/11/2026) + Produto modelo,
    Categoria de venda e Condição de venda (M-288, 02/12/2026; services/pricing/cadastro_linha)."""

    # As condições da linha: soma das peças, sem repetir, A–Z ([] = sem condição).
    condicao_nomes: list[str] = Field(default_factory=list)
    # As de cada código da linha, na ordem dela (a dica da célula).
    condicao_codigos: list[CondicaoDoCodigoOut] = Field(default_factory=list)
    # M-288: os Produtos modelo das peças, sem repetir, A–Z (número na ordem); [] = nenhum.
    modelo_nomes: list[str] = Field(default_factory=list)
    # M-288: um por código da linha, na ordem de `condicao_codigos` (a dica).
    modelo_codigos: list[ModeloDoCodigoOut] = Field(default_factory=list)
    # M-288: o NOME da categoria de venda da linha (`segment_id`), mesmo inativa; None = sem.
    categoria_venda: str | None = None
    # M-288, só administrador ([] e None para os outros): a Condição de venda das peças que
    # valem — os resumos sem repetir, na ordem das peças; cada código com o seu; e o MAIOR piso,
    # em % (número: 5 = 5%; 0 é piso; None = nenhuma tem piso).
    condicao_venda_resumos: list[str] = Field(default_factory=list)
    condicao_venda_codigos: list[CondicaoVendaDoCodigoOut] = Field(default_factory=list)
    condicao_venda_piso: float | None = None
    # M-528 (06/12/2026): os códigos do sku da linha, A–Z com o número na ordem (dg052 < dg115;
    # b113.20 < b113.24) — a célula Código e a dica com todos.
    codigos: list[str] = Field(default_factory=list)
    # M-528: Dimensões REAIS do cadastro do produto (cm e kg; nunca as de anúncio) e a Categoria
    # do cadastro (Celular, Mala, Mala Kit, Acessórios…) — vazias quando o cadastro não pôde ser
    # lido (`cadastro_erp_lido` da grade).
    comprimento_cm: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    largura_cm: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    altura_cm: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    peso_kg: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    # M-528: Certificado ("Anatel", "Inmetro"…) e Modelo do certificado, os do Produtos 2.
    certificado: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    modelo_certificado: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    # M-528: Garantia (meses) — a do produto quando existir (M-525); até lá a da linha
    # (`garantia_meses` acima, que não muda).
    garantia: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    # M-528: o Centro de custo do produto (em branco no produto: o do departamento da linha).
    centro_custo: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    categoria: CampoDoCadastroOut = Field(default_factory=CampoDoCadastroOut)
    # M-547 (06/12/2026): a coluna Cor — as cores de TODOS os códigos da linha, sem repetir, A–Z
    # sem acento ([] = nenhum código com cor); e a de cada código, na ordem de `codigos` (a dica;
    # None = código sem cor).
    cores: list[str] = Field(default_factory=list)
    cores_por_codigo: dict[str, str | None] = Field(default_factory=dict)


class PricingGridOut(BaseModel):
    accounts: list[PricingAccountOut]
    products: list[PricingGridProductOut]
    cells: list[PricingGridCell]
    # M-195: os nomes do tipo Condição de Cadastros › Produtos, A–Z (as opções do filtro).
    condicoes_cadastradas: list[str] = Field(default_factory=list)
    # M-288 (02/12/2026), só com departamento, sem repetir, A–Z com o número na ordem:
    # Cadastros › Produtos modelo do centro de custo do departamento ([] sem centro);
    modelos_cadastrados: list[str] = Field(default_factory=list)
    # Cadastros › Produtos composição do mesmo centro — só administrador ([] para os outros);
    kits_cadastrados: list[str] = Field(default_factory=list)
    # as categorias de venda ATIVAS do departamento (os filhos ativos da raiz).
    categorias_venda_cadastradas: list[str] = Field(default_factory=list)
    # M-528 (06/12/2026): False = o cadastro do ERP não respondeu e as Dimensões e a Categoria das
    # linhas vieram vazias por isso (a tela pode avisar em vez de mostrar "—").
    cadastro_erp_lido: bool = False


# ---------------------------------------------------------- competitor (9d)

class CompetitorPriceRow(BaseModel):
    item_id: str
    title: str
    price: float
    currency: str
    permalink: str
    seller_id: int | None = None
    condition: str | None = None
    sold_quantity: int | None = None
    available_quantity: int | None = None
    thumbnail: str | None = None


# ----------------------------------------------------------------- store_info (9d)

class StoreExcecao(BaseModel):
    """Regra de exceção de envio da loja (campo "Exceções" da tela Lojas).

    A UF vem do campo "Restrição" da loja (uf_restrictions) — pedido pra
    essas UFs é barrado e a regra diz o que PODE ir mesmo assim:
      - tipo "valor":   o valor total do pedido é < `valor`;
      - tipo "sku":     algum item tem um dos SKUs em `termos`;
      - tipo "palavra": o nome de algum item contém uma palavra de `termos`.
    (Regras antigas salvas com `uf` seguem válidas — a chave é ignorada.)
    """

    tipo: Literal["valor", "sku", "palavra"]
    valor: float | None = None
    termos: list[str] | None = None


def normaliza_etiqueta_horarios(v: str | None) -> str | None:
    """"HH:MM" separados por vírgula, ordenados e sem repetir.

    Aceita "10:00" / "10h" / "1000" e devolve None quando vazio (= contínuo:
    a etiqueta é impressa assim que a NF fecha).
    """
    if v is None:
        return None
    saida: set[str] = set()
    for bruto in str(v).replace(";", ",").split(","):
        txt = bruto.strip().lower().replace("h", ":")
        if not txt:
            continue
        if ":" not in txt and txt.isdigit() and len(txt) in (3, 4):
            txt = f"{txt[:-2]}:{txt[-2:]}"
        hora, _, minuto = txt.partition(":")
        minuto = minuto or "0"
        if not hora.isdigit() or not minuto.isdigit():
            raise ValueError(f"horário inválido: {bruto}")
        h, m = int(hora), int(minuto)
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"horário inválido: {bruto}")
        saida.add(f"{h:02d}:{m:02d}")
    return ", ".join(sorted(saida)) or None


def normaliza_hora_sabado(v: str | None) -> str | None:
    """Um único "HH:MM" (BRT). Vazio = a loja não emite no sábado."""
    saida = normaliza_etiqueta_horarios(v)
    if saida and "," in saida:
        raise ValueError("informe um único horário para o sábado")
    return saida


def normaliza_faturador_por_tipo(v: dict | None) -> dict[str, str] | None:
    """Faturador POR TIPO (migration 0228): {"celular": "<uuid>", …}.

    Valores como UUID em string (a coluna é JSONB — UUID objeto quebraria o
    json.dumps do driver). Chaves vazias/valores vazios caem fora; dict vazio
    vira None (= regra única, nf_faturador_id).
    """
    if not v:
        return None
    saida: dict[str, str] = {}
    for chave, valor in v.items():
        slug = str(chave or "").strip().lower()
        if not slug or not valor:
            continue
        try:
            saida[slug] = str(UUID(str(valor)))
        except ValueError as exc:  # noqa: PERF203
            raise ValueError(f"faturador inválido para {slug}") from exc
    return saida or None


def normaliza_tags_estoque(v: str | None) -> str | None:
    """Slugs de estoque separados por vírgula, na ordem canônica de STOCK_TAGS.

    Ex. "SP, pi" → "pi, sp". Vazio = nenhum estoque marcado.
    """
    if v is None:
        return None
    escolhidas = {t.strip().lower() for t in str(v).replace(";", ",").split(",") if t.strip()}
    invalidas = escolhidas - set(STOCK_TAGS)
    if invalidas:
        raise ValueError(f"tag de estoque inválida: {', '.join(sorted(invalidas))}")
    return ", ".join(t for t in STOCK_TAGS if t in escolhidas) or None


# M-676: os centros de custo que a Restrição da conta pode barrar (ordem alfabética do rótulo).
RESTRICAO_CENTROS = ("celular", "eletro", "mala")


def normaliza_restricao_centros(v: list[str] | None) -> list[str] | None:
    """M-676: ["Eletro", "celular"] → ["celular", "eletro"]; vazio → None (nenhum marcado)."""
    if v is None:
        return None
    escolhidos = {str(c).strip().lower() for c in v if str(c).strip()}
    invalidos = escolhidos - set(RESTRICAO_CENTROS)
    if invalidos:
        raise ValueError(f"centro de custo inválido: {', '.join(sorted(invalidos))}")
    return [c for c in RESTRICAO_CENTROS if c in escolhidos] or None


class StoreInfoBase(BaseModel):
    platform: str = Field(min_length=1, max_length=64)
    segment: str | None = None
    freight: str | None = None
    cpf_name: str | None = None
    account_name: str | None = None
    server: str | None = None
    cnpj: str | None = None
    email: str | None = None
    observation: str | None = None
    shipping_address: str | None = None
    return_address: str | None = None
    phone: str | None = None
    link: str | None = None
    integration_id: UUID | None = None
    sort_order: int = 0
    # Lojas screen extras (migration 0043).
    bling_store_id: str | None = None
    upseseller: bool | None = None
    duoker: bool | None = None
    uf_restrictions: list[str] | None = None
    # Exceções de envio por loja (migration 0216) — ver StoreExcecao.
    excecoes: list[StoreExcecao] | None = None
    # M-676 (migration 0598): os centros de custo que a Restrição barra.
    restricao_centros: list[str] | None = None
    # Código interno de acesso (migration 0136), independente da equipe comercial.
    sales_team: int | None = None
    commercial_team: CommercialTeam | None = None
    # NF automáticas (migration 0196): cadastros Faturador/Etiqueta/Impressão.
    nf_faturador_id: UUID | None = None
    # Faturador POR TIPO (migration 0228) — contas com 2+ tipos na coluna
    # Tipo: {"celular": "<uuid>", "eletro": "<uuid>"}. None = regra única.
    nf_faturador_por_tipo: dict[str, str] | None = None
    # Faturador da NF PRODUTO (migration 0226) — coluna "Faturador produto".
    nf_faturador_produto_id: UUID | None = None
    nf_etiqueta_id: UUID | None = None
    nf_impressao_id: UUID | None = None
    # Horários (BRT) em que as etiquetas da loja são impressas (migration
    # 0222), ex. "10:00, 14:00". Vazio = contínuo.
    etiqueta_horarios: str | None = None
    # Sábado (migration 0223) — só Mercado Livre. Correios segue contínuo;
    # agência emite uma vez neste horário, só nos estoques marcados.
    etiqueta_sabado_horario: str | None = None
    etiqueta_sabado_tags: str | None = None

    _norm_horarios = field_validator("etiqueta_horarios")(normaliza_etiqueta_horarios)
    _norm_sabado_hora = field_validator("etiqueta_sabado_horario")(normaliza_hora_sabado)
    _norm_sabado_tags = field_validator("etiqueta_sabado_tags")(normaliza_tags_estoque)
    _norm_fat_tipo = field_validator("nf_faturador_por_tipo")(normaliza_faturador_por_tipo)
    _norm_centros = field_validator("restricao_centros")(normaliza_restricao_centros)


class StoreInfoCreate(StoreInfoBase):
    password: str | None = None


class StoreInfoPatch(BaseModel):
    platform: str | None = None
    segment: str | None = None
    freight: str | None = None
    cpf_name: str | None = None
    account_name: str | None = None
    server: str | None = None
    cnpj: str | None = None
    email: str | None = None
    observation: str | None = None
    shipping_address: str | None = None
    return_address: str | None = None
    phone: str | None = None
    password: str | None = None
    link: str | None = None
    integration_id: UUID | None = None
    sort_order: int | None = None
    bling_store_id: str | None = None
    upseseller: bool | None = None
    duoker: bool | None = None
    uf_restrictions: list[str] | None = None
    excecoes: list[StoreExcecao] | None = None
    restricao_centros: list[str] | None = None
    sales_team: int | None = None
    commercial_team: CommercialTeam | None = None
    nf_faturador_id: UUID | None = None
    nf_faturador_por_tipo: dict[str, str] | None = None
    nf_faturador_produto_id: UUID | None = None
    nf_etiqueta_id: UUID | None = None
    nf_impressao_id: UUID | None = None
    # Tipos de Impressão ADICIONAIS da conta (migration 0544): a lista inteira, que troca a
    # anterior. O principal (`nf_impressao_id`) é o único que o robô da NF lê.
    nf_impressao_extra_ids: list[UUID] | None = Field(default=None, max_length=20)
    # A tag de envio do Flex (M-357, migration 0557): ".sp" ou null. Também em tabela à parte.
    flex_tag: str | None = None
    # O banco da conta (M-440), só da empresa com o mesmo CNPJ; null tira.
    banco_id: UUID | None = None
    etiqueta_horarios: str | None = None
    etiqueta_sabado_horario: str | None = None
    etiqueta_sabado_tags: str | None = None

    _norm_horarios = field_validator("etiqueta_horarios")(normaliza_etiqueta_horarios)
    _norm_sabado_hora = field_validator("etiqueta_sabado_horario")(normaliza_hora_sabado)
    _norm_sabado_tags = field_validator("etiqueta_sabado_tags")(normaliza_tags_estoque)
    _norm_fat_tipo = field_validator("nf_faturador_por_tipo")(normaliza_faturador_por_tipo)
    _norm_centros = field_validator("restricao_centros")(normaliza_restricao_centros)


class StoreInfoOut(StoreInfoBase):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    has_password: bool = False
    # Tipos de Impressão adicionais da conta (migration 0544), sem o principal.
    nf_impressao_extra_ids: list[UUID] = []
    # A tag de envio do Flex (M-357, migration 0557). Só sai quando a rota a lê: sem a tabela no
    # banco, a resposta é a de antes (ver _sem_flex_nao_lido).
    flex_tag: str | None = None
    # O banco da conta (M-440): só o nome, sem agência e conta.
    banco_id: UUID | None = None
    banco_nome: str | None = None
    # Computed fields (mirroring the SSH "Tipo / Tab.Preço / Integração" badges)
    departments: list[str] = []
    has_pricing: bool = False
    has_integration: bool = False
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @model_serializer(mode="wrap")
    def _sem_flex_nao_lido(self, padrao: SerializerFunctionWrapHandler):
        dados = padrao(self)
        if "flex_tag" not in self.model_fields_set:
            dados.pop("flex_tag", None)
        return dados


class StoreInfoCentroOut(BaseModel):
    """M-979: um centro de custo da coluna "Centro de custo" de Cadastros › Contas › Contas.
    `slug` é o da raiz em Segmentos (o mesmo que vem em `StoreInfoOut.departments`); `nome` é o
    nome do centro em Cadastros › Centro de custo."""

    slug: str
    nome: str


# ---------------------------------------------------------------- auto-match (9d)

class AutoMatchResult(BaseModel):
    matched: int
    skipped: int
    accounts: list[UUID] = []


class AccountSetDepartmentIn(BaseModel):
    department: str
