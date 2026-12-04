from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StatusDetalheOut(BaseModel):
    """Uma linha do balãozinho da coluna "Status Plataforma": o campo já
    traduzido + desde quando está assim."""

    campo: str
    rotulo: str
    valor: str
    # ISO-8601 UTC de quando esse campo mudou; None quando ainda não há carimbo
    # (linha antiga, que se carimba sozinha no próximo 🔄/recarregar).
    em: str | None = None
    # plataforma = data oficial do canal | aprox = melhor estimativa do canal |
    # davinci = instante em que o DaVinci viu mudar. Ver logistica_datas.
    fonte: str | None = None


class LogisticaProdutoOut(BaseModel):
    """Um item do pedido (espelho bling_orders, uma linha por item): alimenta a
    coluna "Produto" do painel — nome + SKU. Derivado, só leitura."""

    sku: str | None = None
    nome: str | None = None
    quantidade: int | None = None


class MensagemClienteOut(BaseModel):
    """Uma mensagem mandada (ou tentada) ao comprador da Amazon pelo robô.
    `enviado_em` vazio + `erro` = falhou; o robô retenta até 3 vezes."""

    evento: str
    evento_label: str = ""
    assunto: str = ""
    enviado_em: datetime | None = None
    erro: str | None = None
    tentativas: int = 0


class ChamadoAbaOut(BaseModel):
    """Ticket do mesmo pedido na aba Chamados (o aberto mais recente; se só há
    encerrado, o encerrado mais recente). É o que responde "já abriram chamado?"
    quando a linha ainda não tem protocolo: ticket aberto SEM nº = alguém ainda
    precisa abrir na plataforma (na Amazon, o SAFE-T no Seller Central — não há
    API); ticket com nº = aberto (o motor copia o nº pra linha em até 5 min)."""

    id: UUID
    chamado: str | None = None
    canal: str
    origem: str
    resolvido: bool = False
    data: date | None = None
    created_at: datetime


class MensagemTemplateOut(BaseModel):
    """Texto de um evento da mensagem ao cliente (tela Logística › Mensagens ao
    cliente). `padrao`=True quando ainda é o texto do código (sem linha no banco)."""

    evento: str
    label: str
    assunto: str
    corpo: str
    ativo: bool = True
    padrao: bool = True


class MensagemTemplateIn(BaseModel):
    assunto: str
    corpo: str
    ativo: bool = True


class MensagemTesteIn(BaseModel):
    """Teste do texto de um evento: vai pra um e-mail SEU (nunca pro cliente),
    montado com o pedido Bling dado ou com um exemplo."""

    email: str
    pedido_bling: str | None = None


class MensagemTesteOut(BaseModel):
    ok: bool = True
    assunto: str
    corpo: str
    pedido: str = ""
    # O teste levou o cartão de rastreio anexado? (o exemplo não tem rastreio
    # que o 17track conheça, então sai sem imagem)
    cartao: bool = False


class MensagemAgoraIn(BaseModel):
    """Disparo controlado: manda a mensagem de um evento pro COMPRADOR de um
    pedido escolhido, agora. Diferente do teste, esta chega no cliente."""

    pedido_bling: str


class MensagemAgoraOut(BaseModel):
    ok: bool = True
    assunto: str
    corpo: str
    pedido: str = ""
    destinatario: str = ""
    cartao: bool = False


class MensagensClienteConfigOut(BaseModel):
    """Estado do envio ao cliente: a chave global (.env) + os textos + os campos
    que o texto pode usar entre chaves."""

    envio_ligado: bool
    remetente: str
    placeholders: dict[str, str] = Field(default_factory=dict)
    templates: list[MensagemTemplateOut] = Field(default_factory=list)


class TrackenEventoOut(BaseModel):
    em: datetime | None = None
    descricao: str | None = None
    observacao: str | None = None


class TrackenOut(BaseModel):
    """O que a transportadora do Flex (TRACKen) diz do pacote — coluna
    "Tracken" da aba Flex (13/11/2026). Só para quem vê o Flex."""

    model_config = ConfigDict(from_attributes=True)

    achado: bool = False
    remessa: str | None = None
    status: str | None = None
    ultimo_evento: str | None = None
    ultimo_em: datetime | None = None
    previsao: date | None = None
    entregue_em: datetime | None = None
    recebedor: str | None = None
    observacao: str | None = None
    tentativas: int = 0
    # Algum evento pede atenção (devolução, tentativa, extravio…).
    problema: bool = False
    historico: list[TrackenEventoOut] = Field(default_factory=list)
    lido_em: datetime | None = None
    erro: str | None = None


class TrackenAlvoOut(BaseModel):
    """Um pedido Flex que a tela consulta no Tracken (o servidor leva 403).
    `cep` = o do Bling; `cep_entrega` = o que a loja diz (o da etiqueta) — a
    tela busca com ele primeiro (services/tracken)."""

    logistica_id: UUID
    pedido: str | None = None
    rastreio: str | None = None
    cep: str | None = None
    cep_entrega: str | None = None


class CepDivergenteOut(BaseModel):
    """Aba Flex (30/11/2026): o CEP do Bling não é o da entrega que a loja diz
    (o cliente mudou o endereço na loja depois da compra). "00000-000".
    `nf_segura`: a NF automática do DaVinci está segurando este pedido até o
    endereço ser corrigido no Bling (False no ML com NF_AUTO_ML=false, no
    pedido que já passou do "Em aberto" etc. — a dica não promete o que não
    acontece)."""

    bling: str
    entrega: str
    nf_segura: bool = False


class TrackenResultadoItemIn(BaseModel):
    """A resposta crua do Tracken para UM pedido, como a tela recebeu.
    `lista` = a `list` da resposta (vazia = não achou); `erro` = não deu."""

    logistica_id: UUID
    lista: list[dict] | None = Field(default=None, max_length=20)
    erro: str | None = Field(default=None, max_length=300)


class TrackenResultadoIn(BaseModel):
    itens: list[TrackenResultadoItemIn] = Field(max_length=300)
    # Código da leitura que pegou a vez (`/tracken/alvos?leitura=`): renova a vez.
    leitura: str | None = Field(default=None, max_length=64)


class TrackenFimIn(BaseModel):
    leitura: str = Field(min_length=1, max_length=64)


class LogisticaOut(BaseModel):
    id: UUID
    data: date | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    # Itens do pedido (nome + SKU), do espelho bling_orders pelo pedido_bling.
    # Vazio quando a linha não tem pedido_bling ou o espelho não conhece o
    # pedido. Derivado — o front só renderiza (coluna "Produto").
    produtos: list[LogisticaProdutoOut] = Field(default_factory=list)
    meli_status: dict[str, str] = Field(default_factory=dict)
    # Assinatura em PT p/ exibir na coluna "Status Plataforma" (derivada de
    # meli_status; vazia quando não há assinatura). O front só renderiza.
    status_plataforma: str = ""
    # A mesma assinatura ABERTA campo a campo, com a data de cada um — alimenta
    # o balãozinho da coluna. Derivada (meli_status × status_datas × plataforma).
    status_detalhe: list[StatusDetalheOut] = Field(default_factory=list)
    rastreio: str | None = None
    localizacao: str | None = None
    # Quando a `localizacao` veio dos CORREIOS (push/pull do 17track). Vazio = o
    # que está na coluna ainda é o proxy do marketplace, não o físico. Só leitura.
    localizacao_at: datetime | None = None
    rastreio_lido_em: datetime | None = None
    # Última LEITURA do Status Plataforma (enrich/sweep), mesmo sem mudança.
    status_lido_em: datetime | None = None
    # Divergência ML × rastreio físico dos Correios (auto-calculada; só leitura).
    divergencia: str | None = None
    status_bling: str | None = None
    chamado: str | None = None
    observacao: str | None = None
    # Abertura automática do chamado (motor do recarregar): última tentativa e
    # motivo da recusa (só leitura; vazio = nunca tentou / abriu).
    chamado_auto_at: datetime | None = None
    chamado_auto_erro: str | None = None
    # ---- Amazon (projeto de 15/09/2026) ----
    # 'dba' | 'proprio' | 'fba' | None — separa as abas "Amazon DBA" e "Envio
    # próprio" (services/logistica_amazon_canal). Só leitura.
    amazon_canal: str | None = None
    amazon_canal_label: str = ""
    servico_envio: str | None = None
    # ---- Flex (02/10/2026) ----
    # Tipo de envio cru da plataforma (ML `self_service`, `cross_docking`…;
    # Shopee "90022 · Shopee Entrega Direta") e se é Flex. NULL = ainda não
    # lido. Alimenta a aba Flex e o selo "Flex" nas abas ML/Shopee. Só leitura.
    envio_tipo: str | None = None
    envio_flex: bool | None = None
    # M-373: a cidade e a tag de onde o pedido Flex sai; só vem com a tag por conta valendo.
    flex_saida: dict[str, str] | None = Field(default=None, exclude_if=lambda v: v is None)
    # Coluna "Tracken" da aba Flex (13/11/2026): a transportadora do Flex.
    tracken: TrackenOut | None = None
    # Aba Flex (30/11/2026): só quando o CEP do Bling difere do da entrega.
    cep_divergente: CepDivergenteOut | None = None
    postagem_data: date | None = None
    # Previsão de entrega dos Correios (objeto de postagem do Bling) e data
    # máxima de entrega da Amazon (LatestDeliveryDate). Só leitura.
    previsao_correios: date | None = None
    prazo_entrega_amazon: date | None = None
    entregue_em: datetime | None = None
    problema_correios: str | None = None
    # Pacote de VOLTA (devolução), da tabela da aba Acompanhamento
    # (devolucao_rastreio — manual vence o automático): código, último evento
    # e quando. As colunas Rastreio/Localização acima são da IDA; sem isto o
    # 293379 mostrava "Pedido entregue" com a volta apreendida (20/10).
    # `volta_grave` = o evento é perda do produto (apreensão, extravio…). Só leitura.
    volta_rastreio: str | None = None
    volta_localizacao: str | None = None
    volta_localizacao_em: datetime | None = None
    volta_grave: bool = False
    cliente_nome: str | None = None
    cliente_email: str | None = None
    # Última leitura do pedido no Bling (serviço, rastreio, contato). No Envio
    # próprio sem `…BR` a tela mostra "Bling lido há X" pra deixar claro que a
    # etiqueta ainda não chegou — a cidade na Localização é só o destino.
    bling_enriquecido_em: datetime | None = None
    # Carimbos dos avisos Threema do robô (um por tipo).
    aviso_previsao_correios_at: datetime | None = None
    aviso_prazo_amazon_3d_at: datetime | None = None
    aviso_prazo_amazon_vencido_at: datetime | None = None
    # Mensagens mandadas ao comprador (histórico; só leitura).
    mensagens_cliente: list[MensagemClienteOut] = Field(default_factory=list)
    # Ticket da aba Chamados do pedido (ver ChamadoAbaOut). Só leitura.
    chamado_aba: ChamadoAbaOut | None = None
    # Suspensão de entrega no Melhor Envio pelo robô: pendente | solicitada |
    # falhou (+ quando foi pedida e o detalhe do robô). Só leitura.
    suspensao_status: str | None = None
    suspensao_em: datetime | None = None
    suspensao_detalhe: str | None = None
    # Casador da aba Status: regra que casa com a chave (status_plataforma)
    # deste pedido. `acao_match`=achou regra; `acao_status_id`=id da linha da
    # aba Status que casou; `acao_resumo`=o que o sistema faria (só leitura,
    # derivado — o front só renderiza).
    acao_match: bool = False
    acao_status_id: UUID | None = None
    acao_resumo: list[str] = Field(default_factory=list)
    # `acao_monitorar`=alguma regra casada pede monitoramento (fica no painel);
    # `acao_resolvido`=chegou ao fim da cadeia de status (nada mais a fazer). O
    # front oculta a linha quando resolvido E sem monitorar (painel de pendências).
    acao_monitorar: bool = False
    acao_resolvido: bool = False
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class RoboLeaseIn(BaseModel):
    """Executor local pedindo trabalho (X-Agent-Token). `acoes` = o que ESTA
    máquina faz; sem ele é um executor antigo, que recebe tudo menos as ações
    exclusivas (logistica_robo.ACOES_EXCLUSIVAS)."""

    limit: int = Field(default=5, ge=1, le=20)
    acoes: list[str] | None = None


class RoboHeartbeatIn(BaseModel):
    """Sinal de vida do executor do Melhor Envio (a cada ~60 s). Quem lê é a
    Ouvidoria (vigia_robo_melhorenvio)."""

    agent_name: str = Field(default="executor", min_length=1, max_length=48)
    version: str | None = None
    adspower_ok: bool | None = None
    info: dict = Field(default_factory=dict)


class RoboComandoOut(BaseModel):
    id: UUID
    # Vazio em tarefa que não é de um pedido da Logística (Tuta, senha TikTok).
    logistica_id: UUID | None = None
    acao: str
    payload: dict = Field(default_factory=dict)
    attempts: int = 0


class RoboLeaseOut(BaseModel):
    comandos: list[RoboComandoOut] = Field(default_factory=list)


class RoboResultadoIn(BaseModel):
    """Desfecho de um comando: done (o robô clicou em Solicitar) ou failed
    (não achou o envio, sem login, tela mudou…). `result` é o detalhe."""

    status: str = Field(pattern="^(done|failed)$")
    result: str | None = None


class AtualizarRastreioOut(BaseModel):
    """Botão ⟳ da Localização: `resultado` = atualizado | consultando |
    encerrado | sem_quota | recusado | 17track_indisponivel |
    sem_rastreio_no_bling (linha Amazon ainda sem `…BR`: o Bling foi lido na
    hora e também não tem o código); `linha` = a linha já com o que o
    17track/Bling devolveu."""

    resultado: str
    detalhe: str | None = None
    linha: LogisticaOut


class LogisticaCreate(BaseModel):
    data: date | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    meli_status: dict[str, str] = Field(default_factory=dict)
    rastreio: str | None = None
    localizacao: str | None = None
    status_bling: str | None = None
    chamado: str | None = None
    observacao: str | None = None


class LogisticaPatch(BaseModel):
    data: date | None = None
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    meli_status: dict[str, str] | None = None
    rastreio: str | None = None
    localizacao: str | None = None
    status_bling: str | None = None
    chamado: str | None = None
    observacao: str | None = None


# ---- Aba "Status" (logistica_status) ----


class AnexoOut(BaseModel):
    id: UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class LogisticaStatusOut(BaseModel):
    id: UUID
    plataforma: str | None = None
    status_plataforma: str | None = None
    # Estados do Bling de onde a regra parte, separados por ";" (vazio = qualquer).
    status_atual: str | None = None
    # Palavras que precisam aparecer na Localização, separadas por ";" (vazio =
    # sem condição).
    localizacao_contem: str | None = None
    alterar_status_bling: str | None = None
    monitoramento: bool = False
    abrir_chamado: bool = False
    abrir_reembolso: bool = False
    mensagem_chamado: str | None = None
    mensagem_bling: str | None = None
    mensagem_threema: str | None = None
    # O 👤 de antes, congelado (reserva de emergência): quem recebe agora é
    # escolhido em Cadastros › Envios Threema (tarefa 16, F4/C11).
    threema_recipients: str | None = None
    # O que o POST/PATCH não gravou (o 👤 é ignorado, não 422).
    avisos: list[str] = Field(default_factory=list)
    anexos: list[AnexoOut] = Field(default_factory=list)
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class LogisticaStatusCreate(BaseModel):
    plataforma: str | None = None
    status_plataforma: str | None = None
    # Um ou vários estados do Bling: lista ou texto separado por ";" (é como a
    # coluna guarda e o Out devolve). Vazio = vale de qualquer estado.
    status_atual: str | list[str] | None = None
    # Condição na Localização: lista ou texto separado por ";". Vazio = nenhuma.
    localizacao_contem: str | list[str] | None = None
    alterar_status_bling: str | None = None
    monitoramento: bool = False
    abrir_chamado: bool = False
    abrir_reembolso: bool = False
    mensagem_chamado: str | None = None
    mensagem_bling: str | None = None
    mensagem_threema: str | None = None
    threema_recipients: str | None = None


class LogisticaStatusPatch(BaseModel):
    plataforma: str | None = None
    status_plataforma: str | None = None
    status_atual: str | list[str] | None = None
    localizacao_contem: str | list[str] | None = None
    alterar_status_bling: str | None = None
    monitoramento: bool | None = None
    abrir_chamado: bool | None = None
    abrir_reembolso: bool | None = None
    mensagem_chamado: str | None = None
    mensagem_bling: str | None = None
    mensagem_threema: str | None = None
    threema_recipients: str | None = None


class StatusRepetidaLinha(BaseModel):
    id: UUID
    status_atual: str | None = None
    acoes: list[str] = Field(default_factory=list)


class StatusRepetidaGrupo(BaseModel):
    """Linhas da aba Status que fazem a mesma coisa e viram uma só: fica a
    `manter_id` com `status_atual_final`; as `apagar_ids` saem."""

    plataforma: str | None = None
    status_plataforma: str | None = None
    localizacao_contem: str | None = None
    manter_id: UUID
    apagar_ids: list[UUID]
    status_atual_final: str
    acoes: list[str] = Field(default_factory=list)
    linhas: list[StatusRepetidaLinha]


class StatusRepetidaConflito(BaseModel):
    """Mesma chave e mesmo Status Atual, mas ações diferentes: não se junta."""

    plataforma: str | None = None
    status_plataforma: str | None = None
    localizacao_contem: str | None = None
    linhas: list[StatusRepetidaLinha]


class StatusRepetidasOut(BaseModel):
    grupos: list[StatusRepetidaGrupo]
    conflitos: list[StatusRepetidaConflito]


class StatusJuntarGrupoIn(BaseModel):
    manter_id: UUID
    apagar_ids: list[UUID]


class StatusJuntarIn(BaseModel):
    grupos: list[StatusJuntarGrupoIn]


class StatusJuntarOut(BaseModel):
    juntados: int
    linhas_apagadas: int
    # Grupo da prévia que mudou até a confirmação (alguém editou uma linha):
    # não mexe, a pessoa abre a prévia de novo.
    pulados: int


class ThreemaDestinatarioOut(BaseModel):
    """Um item do seletor do 👤 da tela de antes da F4 (`id` + `nome`). Desde a
    tarefa 16 a rota devolve só o item do Cadastro, sem ID do Threema."""

    id: str
    nome: str


class EnviarThreemaIn(BaseModel):
    """Corpo do envio: pedido/loja opcionais pra compor o cabeçalho da
    mensagem. `recipients` (a escolha avulsa da tela de antes) é ignorado:
    quem recebe vem de Cadastros › Envios Threema (tarefa 16, F4/C11)."""

    recipients: list[str] | None = None
    pedido: str | None = None
    loja: str | None = None


class EnviarThreemaOut(BaseModel):
    """Resultado do envio da mensagem_threema de uma linha da aba Status."""

    sent: list[str] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)
    # O que o envio ignorou (a escolha avulsa de uma aba velha).
    avisos: list[str] = Field(default_factory=list)


class MensagemBlingPreviewOut(BaseModel):
    """Dry-run da Mensagem Bling: o que SERIA escrito nas Observações do pedido
    (nenhuma escrita foi feita). `put_body` é o corpo exato do PUT."""

    bling_order_id: int
    mensagem: str
    observacoes_atual: str | None = None
    observacoes_novo: str
    put_body: dict


class MensagemBlingOut(BaseModel):
    """Resultado de aplicar a Mensagem Bling nas Observações do pedido."""

    bling_order_id: int
    observacoes_novo: str


class StatusBlingPreviewOut(BaseModel):
    """Dry-run da mudança de situação: mostra a transição da regra
    (`situacao_de` → `situacao_alvo`, nome + id), a situação ATUAL do pedido no
    Bling e se a mudança se aplica. `ja_no_alvo`=pedido já está na situação
    alvo; `aplicavel`=pedido está no `situacao_de` (ou a regra não exige um "de"
    específico), então a mudança pode seguir sem regredir."""

    bling_order_id: int
    situacao_de: str | None = None
    situacao_de_id: int | None = None
    situacao_alvo: str
    situacao_alvo_id: int
    situacao_atual_id: int | None = None
    situacao_atual_nome: str | None = None
    ja_no_alvo: bool = False
    # Robô já aplicou esse alvo com esta assinatura e um humano tirou dali:
    # não reaplica até a plataforma mudar (09/09).
    override_humano: bool = False
    aplicavel: bool = True


class StatusBlingOut(BaseModel):
    """Resultado de mudar a situação do pedido no Bling."""

    bling_order_id: int
    situacao_alvo: str
    situacao_alvo_id: int


class RecarregarOut(BaseModel):
    """Confirmação de que a recarga em massa (enriquecer ML + aplicar status no
    Bling) foi enfileirada em background. `job_id` deixa o front acompanhar o
    andamento em GET /recarregar/{job_id} e avisar quando terminar."""

    enqueued: bool = True
    job_id: str | None = None


class RecarregarStatusOut(BaseModel):
    """Andamento da recarga em massa: `status` é o estado do job no arq
    (queued/deferred/in_progress/complete/failed/not_found). Quando complete,
    `resumo` traz os contadores do serviço (status_refresh, cleanup,
    enrich_updated, status_aplicados…) pro toast do front."""

    status: str
    resumo: dict[str, int] | None = None


# ---- Sugestão de Status Bling (a partir dos status do Meli) ----


class SugestaoIn(BaseModel):
    """Seleção parcial dos 8 campos de status do Meli."""

    meli_status: dict[str, str] = Field(default_factory=dict)


class CandidatoOut(BaseModel):
    status_bling: str
    matches: int


class SugestaoOut(BaseModel):
    candidatos: list[CandidatoOut]


class OpcoesOut(BaseModel):
    """Campos + opções distintas (pra popular os selects do formulário)."""

    field_order: list[str]
    field_labels: dict[str, str]
    field_options: dict[str, list[str]]
    # Nomes das situações do Bling (davinci.situacao_bling), pra o dropdown de
    # "Alterar Status Bling" na aba Status.
    status_bling_options: list[str] = Field(default_factory=list)


class ExportColunaIn(BaseModel):
    titulo: str = Field(min_length=1, max_length=80)
    # "data" = a célula vem "YYYY-MM-DD" e vira data de verdade no Excel.
    tipo: Literal["texto", "data"] = "texto"


class LogisticaExportIn(BaseModel):
    """Botão "Excel" do painel: as linhas que a tela está mostrando (todas as
    páginas, já filtradas) com o texto de cada coluna como aparece na tabela.
    `aba` = nome da aba da planilha (ex. "Amazon Envio próprio")."""

    aba: str = Field(max_length=60)
    colunas: list[ExportColunaIn] = Field(min_length=1, max_length=40)
    linhas: list[list[str | None]] = Field(max_length=50_000)


class FlexNaoEntregueAvisoOut(BaseModel):
    """Um aviso anterior deste botão no pedido (nota no histórico do chamado)."""

    em: datetime
    texto: str


class FlexNaoEntreguePreviewOut(BaseModel):
    """Janela do botão "Não conseguiu entregar" (aba Flex, 16/11/2026): os
    textos prontos (editáveis), o que o Tracken disse e o que vai acontecer
    com o chamado do pedido."""

    plataforma: Literal["ml", "shopee"]
    plataforma_label: str
    canal_mensagem: str
    # Mercado Livre: até 350 letras na mensagem ao cliente. Shopee: None.
    limite_cliente: int | None = None
    cliente_nome: str | None = None
    motivo: str | None = None
    tentativa_em: datetime | None = None
    tentativas: int = 0
    texto_chamado: str
    texto_cliente: str
    # "aberto" (chamado novo do botão, ou abertura de novo) · "acrescentado"
    # (abertura do ML ainda na fila ganha a novidade) · "instrucao" (vai como
    # instrução pra IA, no chamado que o botão já abriu).
    chamado_acao: Literal["aberto", "acrescentado", "instrucao"]
    chamado_id: UUID | None = None
    avisos: list[FlexNaoEntregueAvisoOut] = Field(default_factory=list)


class FlexNaoEntregueIn(BaseModel):
    texto_chamado: str = Field(min_length=1, max_length=4000)
    texto_cliente: str = Field(default="", max_length=4000)
    mandar_mensagem: bool = True


class FlexNaoEntregueOut(BaseModel):
    linha: LogisticaOut
    chamado_id: UUID
    chamado_acao: Literal["aberto", "acrescentado", "instrucao"]
    # enviada · falhou · incerta (sem confirmação) · nao_pedida
    mensagem_status: Literal["enviada", "falhou", "incerta", "nao_pedida"]
    mensagem_erro: str | None = None
