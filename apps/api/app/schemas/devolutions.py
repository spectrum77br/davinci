from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


LINK_ENVIO_INVALIDO_MSG = "Link de envio precisa ser um endereço http(s)"


def _link_envio_http(value: str | None) -> str | None:
    """Vinicius 21/09: o "Link envio", quando informado, tem que ser URL http(s).
    A operadora digitava "nao ha, nao recebido" só pra passar na trava da mala/
    eletro e o texto ia parar no QR do cartão da disputa da Shopee. Vazio vira
    None (o create/patch já limpam antes); 422 `link_envio_invalido` no resto."""
    if value is None:
        return None
    if not value.lower().startswith(("http://", "https://")):
        raise PydanticCustomError("link_envio_invalido", LINK_ENVIO_INVALIDO_MSG)
    return value


class BlingStockResultOut(BaseModel):
    ok: bool
    action: str
    sku: str | None = None
    bling_product_id: int | None = None
    message: str = ""
    # 07/12/2026 (M-596): action "faltam_campos" = o código novo não foi criado; os campos que
    # faltam, na ordem da janela (o `message` traz "Falta preencher: …. Nada foi criado.").
    faltam: list[str] = []


# 07/12/2026 (M-596): as respostas da janela "Criar novo" (o `campos` da confirmação), junto com
# `estoque_nova_tag: "-"`: {nome, cor_id, centro_custo_id, categoria_id, custo, ncm,
# duimp_padrao}, todas opcionais (vazio = vale o do original). Quem confere é a rota
# (services/devolucao_produto_novo.limpar_respostas → 422 {code, message, campo}).
CamposDoNovo = dict[str, Any] | None


class EstoqueTentarDeNovoIn(BaseModel):
    # Obrigatório quando a entrada está "sem confirmação": a pessoa conferiu no
    # extrato do Bling que ela não existe (senão lançar de novo dobra o estoque).
    confirmo_conferi_no_bling: bool = False
    # M-596: respostas novas para o código que ainda não foi criado (None = as guardadas).
    estoque_novo_campos: CamposDoNovo = None


class EstoqueJaEntrouIn(BaseModel):
    # O SKU em que a pessoa viu a entrada no extrato do Bling (não precisa
    # quando o que faltava conferir era o ESTORNO da entrada anterior).
    sku: str | None = Field(default=None, max_length=80)
    # A entrada que o DaVinci mandou foi em outro produto e a pessoa confirma
    # que está neste (lançamento à mão em outro SKU).
    confirmo_outro_sku: bool = False


class DevolucaoAnexoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    content_type: str
    size_bytes: int
    # Nome devolvido pelo upload no ML (foto já enviada como evidência).
    ml_file_name: str | None = None
    created_at: datetime


class DevolutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    data: datetime | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    conta: str
    sku: str | None = None
    produtos: str | None = None
    custo_produto: float | None = None
    condicao_produto: str | None = None
    link_abertura: str | None = None
    reembolso: bool
    motivo_devolucao: str | None = None
    # Link da prova da expedição (obrigatório pra mala/eletro com motivo de chamado).
    link_envio: str | None = None
    custo_manutencao: float | None = None
    tecnico: str | None = None
    devolver_estoque: bool = False
    manutencao: bool = False
    observacao: str | None = None
    troca_sku: str | None = None
    troca_condicao: str | None = None
    estoque_suffix: str | None = None
    quantidade: int = 1
    estoque_destino_sku: str | None = None
    estoque_nova_tag: str | None = None
    # 07/12/2026 (M-596): as respostas guardadas da janela "Criar novo" (as mesmas chaves de
    # `campos` da confirmação, já limpas); None = nenhuma.
    estoque_novo_campos: dict[str, Any] | None = None
    manutencao_destino: str | None = None
    tag: str | None = None
    data_devolvido_estoque: datetime | None = None
    prazo: datetime | None = None
    prazo_contestacao: datetime | None = None
    aviso_prazo_at: datetime | None = None
    estoque_mov_sku: str | None = None
    estoque_mov_bling_id: int | None = None
    estoque_mov_action: str | None = None
    estoque_mov_qty: int | None = None
    estoque_mov_revertido_at: datetime | None = None
    # Resultado da entrada no Bling (0421): ok | falhou | conferindo |
    # sem_confirmacao | None (não se aplica). Já vem "efetivo": linha antiga
    # com movimento registrado sai como ok.
    estoque_status: str | None = None
    estoque_erro: str | None = None
    estoque_tentativa_at: datetime | None = None
    # Produto da entrada que o Bling respondeu com erro (o que está sendo
    # conferido) — a tela cita ele na pergunta do "Tentar de novo".
    estoque_conferir_sku: str | None = None
    # "auto_retry" = o Bling recusou por excesso de chamadas e o DaVinci tenta
    # de novo sozinho (até 5 vezes; contador em estoque_auto_tentativas).
    estoque_conferir_action: str | None = None
    estoque_auto_tentativas: int | None = None
    # M-695 (10/12/2026): finalizado pela janela "Finalizar manutenção" do Pedidos (quando).
    manutencao_finalizada_em: datetime | None = None
    # A observação com que a entrada desta linha vai (ou foi) ao Bling, calculada no servidor
    # (devolution_stock_return._obs): "Devolução pedido N"; finalizada pela subaba Manutenção do
    # Pedidos, "Manutenção finalizada · pedido N". O "Tentar de novo" e o "Já entrou" da tela
    # mandam procurar ESTE texto no extrato (procurar o outro levaria a lançar de novo).
    estoque_obs: str | None = None

    @model_validator(mode="after")
    def _estoque_status_efetivo(self) -> "DevolutionOut":
        if (
            self.estoque_status is None
            and self.estoque_mov_bling_id is not None
            and self.estoque_mov_revertido_at is None
        ):
            self.estoque_status = "ok"
        if self.estoque_obs is None:
            from app.services.devolution_stock_return import _obs

            self.estoque_obs = _obs(self)
        return self

    created_at: datetime
    updated_at: datetime
    bling_stock_result: BlingStockResultOut | None = None
    # Nome do cliente (bling_orders.nome_destinatario via número do pedido).
    # Preenchido só pela listagem — devolutions não guarda o nome.
    cliente: str | None = None
    # Chamado MAIS RECENTE do pedido na aba Chamados (casado por pedido_bling).
    # Preenchidos só pela listagem/exportação — devolutions não guarda chamado.
    tem_chamado: bool = False
    chamado_numero: str | None = None
    chamado_resolvido: bool | None = None
    # Abertura automática no Mercado Livre (mensagem `abertura` do chamado):
    # pendente | enviada | falhou; `chamado_ml_erro` = código/erro quando não
    # está enviada (ex.: devolucao_sem_foto, return_review_indisponivel).
    chamado_ml_status: str | None = None
    chamado_ml_erro: str | None = None
    # Quando a contestação saiu (só com status `enviada`): foto anexada depois
    # não vai mais pra plataforma — a tela avisa (08/10, 298350).
    chamado_enviada_at: datetime | None = None
    # Plataforma do chamado (ml | tiktok | shopee | amazon…) — rotula o status.
    chamado_plataforma: str | None = None
    # Mensagem ao comprador pedindo a senha (motivo "Bloqueado"; só Shopee tem
    # canal): pendente | enviada | falhou | cancelada | sem_canal, com a data do
    # envio e o erro quando não saiu. Preenchido só pela listagem.
    senha_status: str | None = None
    senha_enviada_at: datetime | None = None
    senha_erro: str | None = None
    # Só na resposta do PATCH que trocou o motivo com chamado aberto (21/09):
    # atualizado (mesmo chamado, contestação ainda não saiu) | atualizado_sem_api
    # (idem, plataforma sem API: abrir na mão) | substituido (antigo Encerrado +
    # novo aberto) | ja_enviada (plataforma já está com a contestação antiga) |
    # encerrado / kit_parcial (motivo deixou de pedir chamado). O front mostra o
    # aviso correspondente.
    chamado_troca_motivo: str | None = None
    # Situação ATUAL do pedido no Bling (espelho bling_orders, via número do
    # pedido) — coluna "Status Bling" da aba Lançamentos (Vinicius 17/09).
    # Preenchidos pela listagem/create/patch; devolutions não guarda.
    situacao_bling_id: int | None = None
    situacao_bling_nome: str | None = None
    # Fotos/vídeos anexados à linha (metadados; blob pelo endpoint /anexos/{id}).
    anexos: list[DevolucaoAnexoOut] = []


class DevolutionCreate(BaseModel):
    data: datetime | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    conta: str = Field(min_length=1)
    sku: str | None = None
    produtos: str | None = None
    custo_produto: float | None = None
    condicao_produto: str | None = None
    link_abertura: str | None = None
    reembolso: bool = False
    motivo_devolucao: str | None = None
    link_envio: str | None = None
    custo_manutencao: float | None = None
    tecnico: str | None = None
    devolver_estoque: bool = False
    observacao: str | None = None
    troca_sku: str | None = None
    troca_condicao: str | None = None
    estoque_suffix: str | None = None
    quantidade: int = 1
    estoque_destino_sku: str | None = None
    estoque_nova_tag: str | None = None
    estoque_novo_campos: CamposDoNovo = None  # M-596
    manutencao_destino: str | None = None

    @field_validator(
        "pedido_bling",
        "pedido_marketplace",
        "sku",
        "produtos",
        "condicao_produto",
        "link_abertura",
        "motivo_devolucao",
        "link_envio",
        "tecnico",
        "observacao",
        "troca_sku",
        "troca_condicao",
        "estoque_suffix",
        "estoque_destino_sku",
        "estoque_nova_tag",
        "manutencao_destino",
        mode="before",
    )
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("link_envio")
    @classmethod
    def link_envio_http(cls, value: str | None) -> str | None:
        return _link_envio_http(value)

    @field_validator("conta")
    @classmethod
    def clean_conta(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("conta cannot be blank")
        return value

    @model_validator(mode="after")
    def validate_link_required(self) -> "DevolutionCreate":
        exige_link = self.condicao_produto in ("Extraviado", "Sucata", "Manutenção")
        if exige_link and not self.link_abertura:
            raise ValueError("link_abertura obrigatório para Extraviado / Sucata / Manutenção")
        return self


class DevolutionPatch(BaseModel):
    data: datetime | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    conta: str | None = None
    sku: str | None = None
    produtos: str | None = None
    custo_produto: float | None = None
    condicao_produto: str | None = None
    link_abertura: str | None = None
    reembolso: bool | None = None
    motivo_devolucao: str | None = None
    link_envio: str | None = None
    custo_manutencao: float | None = None
    tecnico: str | None = None
    devolver_estoque: bool | None = None
    observacao: str | None = None
    troca_sku: str | None = None
    troca_condicao: str | None = None
    estoque_suffix: str | None = None
    quantidade: int | None = None
    estoque_destino_sku: str | None = None
    estoque_nova_tag: str | None = None
    estoque_novo_campos: CamposDoNovo = None  # M-596
    manutencao_destino: str | None = None

    @field_validator(
        "pedido_bling",
        "pedido_marketplace",
        "conta",
        "sku",
        "produtos",
        "condicao_produto",
        "link_abertura",
        "motivo_devolucao",
        "link_envio",
        "tecnico",
        "observacao",
        "troca_sku",
        "troca_condicao",
        "estoque_suffix",
        "estoque_destino_sku",
        "estoque_nova_tag",
        "manutencao_destino",
        mode="before",
    )
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("link_envio")
    @classmethod
    def link_envio_http(cls, value: str | None) -> str | None:
        return _link_envio_http(value)


class StockCorrectionIn(BaseModel):
    """Correção manual de estoque: adiciona unidades de um SKU ao estoque Bling
    com a MESMA lógica de devolução (Novo/Usado → bin existente ou código novo),
    sem criar registro de devolução nem alterar situação de pedido."""

    sku: str = Field(min_length=1)
    condicao_produto: str = Field(min_length=1)
    quantidade: int = Field(default=1, ge=1)
    produtos: str | None = None
    custo_produto: float | None = None
    observacao: str | None = None
    troca_sku: str | None = None
    troca_condicao: str | None = None
    estoque_suffix: str | None = None
    estoque_destino_sku: str | None = None
    estoque_nova_tag: str | None = None
    estoque_novo_campos: CamposDoNovo = None  # M-596
    manutencao_destino: str | None = None

    @field_validator(
        "produtos",
        "observacao",
        "troca_sku",
        "troca_condicao",
        "estoque_suffix",
        "estoque_destino_sku",
        "estoque_nova_tag",
        "manutencao_destino",
        mode="before",
    )
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("sku", "condicao_produto")
    @classmethod
    def clean_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("cannot be blank")
        return value


class DevolutionPage(BaseModel):
    items: list[DevolutionOut]
    # `total` conta LINHAS (uma por SKU do pedido); `total_pedidos` conta
    # pedidos distintos (linha sem número de pedido conta 1). Mesmo par para
    # reembolso. Todos com os filtros da listagem, não só da página.
    total: int
    total_pedidos: int
    reembolso_itens: int
    reembolso_pedidos: int
    limit: int
    offset: int


class DevolutionProductOut(BaseModel):
    """Item da busca de produtos do modal de troca (Modal 1)."""

    sku: str
    name: str
    cost_price: float | None = None
    saldo_virtual_total: int | None = None


class SkuSuffixVariant(BaseModel):
    suffix: str
    sku: str
    name: str | None = None
    exists: bool


class CampoNovoOut(BaseModel):
    """M-596: um dos 11 campos do código novo. `resposta` = a chave em `campos` da confirmação
    (None = a pessoa não muda: Formato, Código, Categoria de venda, Condição); `id` = o id do
    cadastro (Cor, Centro de custo, Categoria em Cadastros › Produtos, Categoria de venda,
    Condição); `falta` = ninguém tem."""

    campo: str
    resposta: str | None = None
    valor: str | float | None = None
    id: str | None = None
    falta: bool = False
    # 07/12/2026 (M-596, acabamento): a janela pergunta este campo (o que falta e tem resposta; o
    # Centro de custo também quando falta a Categoria de venda dele).
    pergunta: bool = False


class OpcaoNovoOut(BaseModel):
    id: str
    nome: str


class CentroNovoOut(OpcaoNovoOut):
    """O centro de custo e o que o código novo teria nele (trocar o centro recalcula)."""

    categoria_venda_id: str | None = None
    categoria_venda: str | None = None
    condicao: str


class CategoriaNovoOut(OpcaoNovoOut):
    centro_custo_id: str | None = None


class OpcoesNovoOut(BaseModel):
    cores: list[OpcaoNovoOut] = []
    centros: list[CentroNovoOut] = []
    categorias: list[CategoriaNovoOut] = []


class CodigoNovoOut(BaseModel):
    """O código que "Criar novo" vai criar (M-464). `tag_envio` vazia: a pessoa escolhe depois.
    M-596: `origem` = o código de onde ele sai; `campos` = os 11 obrigatórios; `faltam` = os que
    a pessoa tem de preencher (sem eles nada é criado); `motivo` = por que a Categoria de venda e
    a Condição; `opcoes` = as listas da janela."""

    sku: str
    tag_envio: str | None
    condicao: str
    origem: str | None = None
    campos: list[CampoNovoOut] = []
    faltam: list[str] = []
    motivo: str = ""
    opcoes: OpcoesNovoOut = OpcoesNovoOut()
    # 07/12/2026 (M-596, acabamento): o ERP não respondeu ("ERP fora do ar, tente de novo em
    # instantes."): a janela não deixa criar agora.
    erro: str | None = None


class SkuSuffixesOut(BaseModel):
    """Os estoques que já existem de um SKU e o código novo (janela de devolver ao estoque)."""

    base: str
    allowed_suffixes: list[str]
    variants: list[SkuSuffixVariant]
    novo: CodigoNovoOut


class DevolutionLookupOut(BaseModel):
    data: datetime | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    conta: str
    sku: str | None = None
    produtos: str | None = None
    quantidade: int | None = None
    custo_produto: float | None = None
    nome_destinatario: str | None = None
    cep_destino: str | None = None
    endereco_destino: str | None = None
    numero_destino: str | None = None
    complemento_destino: str | None = None
    bairro_destino: str | None = None
    cidade_destino: str | None = None
    uf_destino: str | None = None
    # True quando já existe devolução lançada para este pedido+sku (front esmaece).
    ja_devolvido: bool = False
    # Situação atual do pedido no Bling (pra escolher pra onde mandar já no lançamento).
    situacao_bling_id: int | None = None
    situacao_bling_nome: str | None = None


class SituacaoBlingOut(BaseModel):
    id: int
    nome: str


class SituacoesBlingOut(BaseModel):
    """Situações ATIVAS do Bling (catálogo situacao_bling) — dropdown "Status
    Bling" da aba Lançamentos."""

    items: list[SituacaoBlingOut]


class SituacaoBlingPatch(BaseModel):
    """Mudar a situação do pedido no Bling na mão (Vinicius 17/09: "alterar
    status bling em Lançamentos e selecionar pra qual quer alterar")."""

    situacao_id: int


class SituacaoBlingResult(BaseModel):
    pedido_bling: str
    situacao_id: int
    situacao_nome: str | None = None
    # True = o Bling recusou a transição direta e a mudança passou por
    # "Aguardando Devolução" antes (caminhos de mão única do Bling).
    via_desvio: bool = False


FilaDevolucao = Literal["acompanhamento", "fraude"]
# Vídeo da expedição (17/09): 'nao_solicitado' → 'pendente' (a equipe do SKU
# fica travada na aba Pedidos do Controle de Estoque até responder) →
# 'enviado' (link) | 'sem_video' (respondeu "não tenho o vídeo" + motivo).
# Apagar o link (com motivo) volta pra 'pendente'.
VideoStatus = Literal["nao_solicitado", "pendente", "enviado", "sem_video"]


class AcompanhamentoVideoFields(BaseModel):
    """Estado do vídeo da expedição de UM pedido (grão = pedido, espelhado em
    todas as linhas/itens). Nomes de quem pediu/respondeu já resolvidos."""

    video_status: VideoStatus = "nao_solicitado"
    video_link: str | None = None
    video_solicitado_em: datetime | None = None
    video_solicitado_por: str | None = None
    video_enviado_em: datetime | None = None
    video_enviado_por: str | None = None
    # Motivo de "não tenho o vídeo" (resposta da equipe sem link).
    video_sem_motivo: str | None = None
    # Motivo dado por quem apagou o link — a equipe vê "refazer: ...".
    video_refazer_motivo: str | None = None


class AcompanhamentoVideoOut(AcompanhamentoVideoFields):
    pedido_bling: str


class AcompanhamentoVideoSolicitarIn(BaseModel):
    """Solicitar (ou pedir de novo) o vídeo. `motivo` só faz sentido quando o
    link anterior foi apagado ("refazer: ...") — omitido na 1ª solicitação."""

    motivo: str | None = Field(default=None, max_length=500)


class AcompanhamentoPrazoFields(BaseModel):
    """Prazos da aba (12/11/2026, services/devolucao_prazo_acompanhamento): 45 dias em
    devolução sem o pacote chegar → lançar Não devolvido + Problemas +
    chamado (por enquanto só AVISA); Amazon 14 dias sem o cliente postar e
    sem reembolso → cancelar a devolução no Seller Central.

    `prazo_estado`: "vencido" | "vence_logo" (faltam 5 dias ou menos) |
    "excecao" (passou de 45 dias, mas extraviado / não recebido) | None.
    `prazo_origem`: "padrao" (45 dias) | "observacao" (prazo novo escrito na
    observação). `prazo_texto` é o balão."""

    prazo_estado: Literal["vencido", "vence_logo", "excecao"] | None = None
    prazo_ate: date | None = None
    prazo_dias_restantes: int | None = None
    prazo_origem: Literal["padrao", "observacao"] | None = None
    prazo_texto: str | None = None
    amazon_cancelar: bool = False
    amazon_cancelar_texto: str | None = None


class AcompanhamentoItemOut(AcompanhamentoVideoFields, AcompanhamentoPrazoFields):
    """Linha (por ITEM do pedido) da aba Acompanhamento — pedidos hoje em
    'Aguardando Devolução' (83957) no Bling, com cliente e rastreio manual."""

    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    data: datetime | None = None
    # Dia em que o pedido entrou em Aguardando Devolução (carimbo do ingest).
    aguardando_devolucao_data: date | None = None
    dias_em_devolucao: int | None = None
    # True = a data acima é ESTIMADA (sinal da Logística / backfill), não a
    # entrada real — o front mostra "≈" e convida a corrigir na mão.
    aguardando_devolucao_data_estimada: bool = False
    # "Chegou em": dia em que o marketplace confirmou que o pacote de volta
    # chegou no vendedor (Eduardo 10/09). None = ainda não confirmou — a
    # Shopee nunca preenche, o status dela fala do caso e não do pacote.
    devolucao_chegou_em: date | None = None
    plataforma: str | None = None
    loja: str | None = None
    cliente: str | None = None
    cidade: str | None = None
    uf: str | None = None
    sku: str | None = None
    produto: str | None = None
    quantidade: int | None = None
    rastreio: str | None = None
    localizacao: str | None = None
    localizacao_data: datetime | None = None
    # Quando há devolução VIVA (Shopee/TikTok), `localizacao` passa a ser o
    # status da devolução e a entrega original ("Pedido entregue") vem aqui
    # (tooltip). None = sem devolução viva (localizacao é a entrega mesmo).
    entrega_localizacao: str | None = None
    # A IDA (envio original) chegou ao cliente? "entregue" | "a_caminho" |
    # "falhou" | None (16/11/2026: na Fraude, reembolso pedido sem ter recebido).
    ida_situacao: str | None = None
    # True quando o pedido já tem devolução LANÇADA na aba de lançamentos.
    lancada: bool = False
    # Observação livre por PEDIDO (10/09): recado pra quem acompanha o pacote;
    # existe antes de a devolução ser lançada.
    observacao: str | None = None
    # "Prazo p/ responder" (16/09): até quando o marketplace espera uma ação da
    # loja neste caso (UTC) e qual ação, em PT. None = nada pendente da loja.
    # Passado o prazo a plataforma decide sozinha.
    prazo_resposta: datetime | None = None
    acao_resposta: str | None = None
    # "Reembolso" (17/09): True = já saiu dinheiro do nosso (a plataforma
    # devolveu ao cliente e desconta da loja); False = não saiu (caso vivo, ou
    # a plataforma pagou do próprio bolso); None = não se sabe. Valor/data do
    # que foi devolvido ao cliente; `detalhe` é o texto do balão.
    reembolso: bool | None = None
    reembolso_valor: float | None = None
    reembolso_em: datetime | None = None
    reembolso_detalhe: str | None = None
    # PAINEL (17/09): 'acompanhamento' = volta pacote; 'fraude' = só dinheiro
    # (chegou vazio, reembolso sem devolução, mediação). `fila_manual` = alguém
    # moveu na mão (a regra automática não mexe mais).
    fila: FilaDevolucao = "acompanhamento"
    fila_manual: bool = False


class AcompanhamentoOut(BaseModel):
    items: list[AcompanhamentoItemOut]
    total_pedidos: int


class AcompanhamentoRastreioPatch(BaseModel):
    """Edição inline de rastreio/localização (e "Em devolução desde") na aba
    Acompanhamento. `em_devolucao_desde` (data) vale mais que o automático;
    None/omitido não mexe; "" limpa (volta ao automático). Campos
    ausentes não são tocados; string vazia limpa o campo."""

    rastreio: str | None = None
    localizacao: str | None = None
    # "Em devolução desde" na mão (Eduardo 03/09, caso 287144). Enviado como
    # null LIMPA (volta ao automático); omitido não mexe.
    em_devolucao_desde: date | None = None
    # Observação livre (10/09): "" limpa; omitido não mexe.
    observacao: str | None = None
    # Mover entre os painéis (17/09): 'acompanhamento' | 'fraude'. Omitido não
    # mexe. Fixa a escolha (vale mais que a regra automática). 'regra'
    # (10/11) solta o pedido: volta pro painel que a plataforma indica. Só
    # admin ou quem tem `devolucoes_mover` (edit).
    fila: FilaDevolucao | Literal["regra"] | None = None


class AcompanhamentoRastreioOut(AcompanhamentoPrazoFields):
    pedido_bling: str
    # Observação livre por PEDIDO (espelhada na linha depois de editar).
    observacao: str | None = None
    rastreio: str | None = None
    localizacao: str | None = None
    localizacao_data: datetime | None = None
    # "Em devolução desde" efetivo + dias (mesma conta do GET), pro front
    # espelhar na linha depois de editar.
    aguardando_devolucao_data: date | None = None
    dias_em_devolucao: int | None = None
    # True = a data acima é ESTIMADA (sinal da Logística / backfill), não a
    # entrada real — o front mostra "≈" e convida a corrigir na mão.
    aguardando_devolucao_data_estimada: bool = False
    # Dia em que o pacote de volta chegou no vendedor (mesma conta do GET).
    devolucao_chegou_em: date | None = None
    # Quando há devolução VIVA (Shopee/TikTok), `localizacao` passa a ser o
    # status da devolução e a entrega original ("Pedido entregue") vem aqui
    # (tooltip). None = sem devolução viva (localizacao é a entrega mesmo).
    entrega_localizacao: str | None = None
    # "Prazo p/ responder" + ação (mesma conta do GET), pro front espelhar.
    prazo_resposta: datetime | None = None
    acao_resposta: str | None = None
    # "Reembolso" (mesma conta do GET), pro front espelhar.
    reembolso: bool | None = None
    reembolso_valor: float | None = None
    reembolso_em: datetime | None = None
    reembolso_detalhe: str | None = None
    # Painel efetivo (mesma conta do GET), pro front espelhar.
    fila: FilaDevolucao = "acompanhamento"
    fila_manual: bool = False
