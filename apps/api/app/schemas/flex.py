"""Respostas da API do Flex por anúncio (routers/flex.py)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


def _nulo(valor: Any) -> bool:
    return valor is None


class FlexContaOut(BaseModel):
    """Uma conta de `flex_contas`. `existe=False`: o id não é de uma conta
    ML/Shopee ativa (digitado errado, arquivada, outra plataforma).

    O Flex DA CONTA (`flex_conta`, conferido pelo motor de hora em hora — a
    tela não chama a plataforma): `flex_ativo` True = pode ter Flex (ML:
    assinatura "in"; Shopee: Entrega Direta ligada na loja), False = não
    pode, None = ainda não conferida. `flex_status` é o valor cru ("in",
    "out", "pending", "http_404", "sem_canal"…) e `flex_motivo` a frase que
    os anúncios dela mostram quando a conta não pode."""

    id: UUID
    nome: str | None = None
    plataforma: str | None = None
    existe: bool = True
    # Shopee: o shop_id da loja (público — é o que aparece no link do anúncio,
    # shopee.com.br/product/<loja>/<anúncio>); a tela monta o link com ele.
    loja_id: str | None = None
    flex_ativo: bool | None = None
    flex_status: str | None = None
    flex_detalhe: str | None = None
    flex_motivo: str | None = None
    # De onde o motoboy do Flex sai (ML): CEP(s) só com dígitos e cidade(s)
    # da assinatura; `flex_origem_ok` True = na cidade do local de saída,
    # False = fora ou não lida (o motor não mexe na conta), None = conta sem
    # Flex (ou da Shopee).
    flex_origem_cep: str | None = None
    flex_origem_cidade: str | None = None
    flex_origem_ok: bool | None = None
    # M-373: a tag em uso da conta, sem o ponto, e a cidade dela; só vêm com a tag por conta valendo
    # (sem elas, a tela diz as do local de saída).
    tag: str | None = Field(default=None, exclude_if=_nulo)
    cidade: str | None = Field(default=None, exclude_if=_nulo)
    flex_lido_em: datetime | None = None
    flex_erro: str | None = None
    # Descoberta dos anúncios da conta (ML): quando, se leu tudo, quantos
    # ids e quantos o DaVinci não conhecia.
    descoberta_em: datetime | None = None
    descoberta_ok: bool | None = None
    descoberta_total: int | None = None
    descoberta_novos: int | None = None
    descoberta_erro: str | None = None


class FlexLocalOut(BaseModel):
    """De onde o motoboy do Flex sai (aba Flex › Local de saída): a cidade
    (como o ML mostra na saída do Flex de cada conta) e o lote do estoque de
    lá. O motor só mexe na conta cuja saída é nessa cidade."""

    cidade: str
    lote: str
    atualizado_em: datetime | None = None
    atualizado_por: str | None = None  # nome de quem trocou
    # Só na resposta da troca: anúncios com Flex LIGADO em contas que deixam
    # de ser controladas (a saída do Flex delas não é na cidade nova) — o
    # robô não mexe mais neles; a emergência continua desligando.
    ligados_fora: int | None = None


class FlexLocalIn(BaseModel):
    cidade: str = Field(min_length=1, max_length=100)
    lote: str = Field(min_length=2, max_length=3)
    # O local que a tela mostrava ao abrir o formulário: se outro admin trocou
    # nesse meio tempo, 409 (ninguém sobrescreve sem ver).
    cidade_antes: str | None = Field(default=None, max_length=200)
    lote_antes: str | None = Field(default=None, max_length=3)


class FlexAjustesOut(BaseModel):
    """De onde vêm o modo, a escrita da Shopee e o pedido no .sp: "tela"
    (trocado na aba Flex) ou "servidor" (o .env) — e quem trocou por último."""

    modo_origem: str = "servidor"
    shopee_escrita_origem: str = "servidor"
    pedido_no_sp_origem: str = "servidor"
    kits_origem: str = "servidor"
    # 0477 (12/11/2026): a lista de contas em que o robô mexe.
    contas_origem: str = "servidor"
    # 0481 (13/11/2026): "Aprovar sozinho".
    aprovar_sozinho_origem: str = "servidor"
    atualizado_em: datetime | None = None
    atualizado_por: str | None = None  # nome de quem trocou


class FlexAjustesIn(BaseModel):
    """Troca na tela (11/11/2026). Os valores que a tela mostrava ao abrir o
    formulário vão junto: se alguém trocou nesse meio tempo, 409."""

    modo: Literal["desligado", "observar", "piloto", "ativo"]
    shopee_escrita: bool
    pedido_no_sp: bool
    # 0475 (12/11/2026): "Kits entram". Sem o campo (tela antiga) = não mexe.
    kits: bool | None = None
    modo_antes: str | None = Field(default=None, max_length=20)
    shopee_escrita_antes: bool | None = None
    pedido_no_sp_antes: bool | None = None
    kits_antes: bool | None = None
    # 0477 (12/11/2026): as contas em que o robô mexe (integration_id). Sem o
    # campo (tela antiga) = não mexe. `contas_antes`: as marcadas que a tela
    # mostrava (só as contas ativas — as de `contas_opcoes`).
    contas: list[UUID] | None = Field(default=None, max_length=500)
    contas_antes: list[UUID] | None = Field(default=None, max_length=500)
    # 0481 (13/11/2026): "Aprovar sozinho". Sem o campo (tela antiga) = não mexe.
    aprovar_sozinho: bool | None = None
    aprovar_sozinho_antes: bool | None = None


class FlexContaOpcaoOut(BaseModel):
    """Uma conta que PODE entrar no Flex (ML ou Shopee, ativa) — para quem
    troca as chaves marcar/desmarcar. `no_flex`: está na lista do robô."""

    id: UUID
    nome: str
    plataforma: str
    no_flex: bool


class FlexConfigOut(BaseModel):
    """A configuração em vigor — os números como o motor os usa (já
    normalizados). Nenhum segredo."""

    modo: str
    pode_escrever: bool
    contas: list[FlexContaOut]
    n_liga: int
    n_desliga: int
    kits: bool
    # 0481 (13/11/2026): o sistema aprova sozinho o LIGAR que passou em tudo.
    aprovar_sozinho: bool = False
    max_anuncios_por_familia: int
    teto_escritas_por_rodada: int
    shopee_canais: list[str]
    shopee_escrita: bool
    intervalo_min: int
    pedido_no_sp: bool
    # Local de saída do Flex (editável por admin) e as cidades de saída que
    # o motor leu nas contas (sugestões para trocar).
    local: FlexLocalOut | None = None
    # M-373: com a tag por conta valendo, as cidades e as tags de todas as contas, para os textos.
    cidade: str | None = Field(default=None, exclude_if=_nulo)
    lote: str | None = Field(default=None, exclude_if=_nulo)
    pode_alterar_local: bool = False
    cidades_vistas: list[str] = []
    lotes: list[str] = []
    # Modo / escrita da Shopee / pedido no .sp trocados na tela (11/11/2026).
    ajustes: FlexAjustesOut | None = None
    pode_ajustar: bool = False
    # 0477: as contas ML/Shopee ativas para marcar (só para quem pode ajustar).
    contas_opcoes: list[FlexContaOpcaoOut] = []


class FlexAnuncioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    integration_id: UUID
    conta: str | None = None
    external_id: str
    plataforma: str
    titulo: str | None = None
    desejado: str
    motivo: str | None = None
    # O mesmo motivo numa frase para o dono (services/flex_textos) — o
    # `motivo` cru continua aqui para quem confere a trilha.
    motivo_claro: str | None = None
    observado: str | None = None
    observado_em: datetime | None = None
    aguardando_aprovacao: bool
    # `aprovado_em` com `aprovado_por` vazio = o sistema aprovou ("Aprovar
    # sozinho", 13/11/2026).
    aprovado_por: UUID | None = None
    aprovado_em: datetime | None = None
    aplicado_em: datetime | None = None
    # Uma pessoa desligou (no DaVinci ou no painel da plataforma): o sistema
    # não religa sozinho — espera alguém aprovar. `desligado_mao_por` vazio =
    # foi no painel da plataforma.
    desligado_mao_em: datetime | None = None
    desligado_mao_por: UUID | None = None
    tentativas: int
    proxima_tentativa: datetime | None = None
    ultimo_erro: str | None = None
    recusa: str | None = None
    saldo_sp: int | None = None
    familias: str | None = None
    # Fila de leitura: leitura que falhou espera (`proxima_leitura`).
    leitura_em: datetime | None = None
    leitura_falhas: int = 0
    proxima_leitura: datetime | None = None
    # Status do anúncio na plataforma (active, paused, under_review,
    # inactive, closed) e quando foi visto.
    status_anuncio: str | None = None
    status_em: datetime | None = None
    atualizado_em: datetime


class FlexResumoOut(BaseModel):
    """Contagem de TODOS os anúncios avaliados (sem os filtros da lista) —
    o quadro do topo da tela."""

    # Anúncios que a regra avaliou (tem linha de estado) — inclui os que a
    # plataforma ainda não leu (`nao_lidos`): conferidos = avaliados − nao_lidos.
    avaliados: int = 0
    ligados: int = 0  # a plataforma diz que o Flex está ligado
    aguardando: int = 0  # esperando uma pessoa aprovar o ligar
    desligar: int = 0  # ligado na plataforma, mas a regra quer desligado
    nao_lidos: int = 0  # o DaVinci ainda não leu o estado na plataforma
    # Flex ligado (última leitura) em conta liberada que o robô NÃO controla:
    # sem Flex conferido, ou com a saída do Flex fora da cidade do local de
    # saída. Ninguém desliga sozinho — só a emergência ou uma pessoa.
    sem_controle: int = 0
    # 11/11/2026 (tela no padrão de Chamados): anúncios com peça livre em São
    # Bernardo (saldo >= 1), com peça para ter Flex (saldo >= n_liga) e, dos com
    # peça, os de conta que ainda não está pronta (o robô não mexe nela).
    com_peca: int = 0
    da_para_ter: int = 0
    conta_nao_pronta: int = 0


class FlexAnunciosOut(BaseModel):
    total: int
    itens: list[FlexAnuncioOut]
    resumo: FlexResumoOut = Field(default_factory=FlexResumoOut)


class FlexAprovarOut(BaseModel):
    aprovado: bool
    modo: str
    aplicado: bool
    estado: FlexAnuncioOut | None = None
    motor: dict[str, Any] | None = None
    # A rodada do motor estava em andamento: a ligação foi para a fila do
    # worker (tenta de novo em seguida) — a aprovação continua valendo.
    na_fila: bool = False


class FlexDesligarOut(BaseModel):
    """Uma pessoa desligou o Flex de um anúncio ("Desligar selecionados")."""

    modo: str
    # O tipo da escrita: ok, ja_desligado, ocupado (outro processo no anúncio),
    # repetir (passageiro — inclui a Shopee confirmando), erro, inelegivel…
    resultado: str
    # Desligado agora ou já estava desligado na plataforma.
    desligado: bool
    estado: FlexAnuncioOut | None = None


class FlexLiberarIn(BaseModel):
    """Liberar uma conta pela tag de envio dela (M-370)."""

    tag: str  # a que se espera na conta (".cd"); outra = 409
    confirmar: bool = False


class FlexLiberarOut(BaseModel):
    """O que o robô faria na conta e se ela foi liberada agora (`confirmar`)."""

    conta: str
    tag: str
    cidade: str | None
    ligaria: int
    # falta_de_saldo, sem_vinculo, sem_produto_na_tag e outros.
    desligaria: dict[str, int]
    sem_leitura: int
    liberada: bool


class FlexEmergenciaOut(BaseModel):
    """Um "Desligar tudo": o job e o andamento (a tela consulta até
    `status` ser "concluida" ou "falhou"). `resumo`: alvos, desligados,
    restantes… — e `motivo` quando não havia o que fazer (sem job, `id`
    None)."""

    id: int | None = None
    status: str | None = None
    modo: str
    escreve: bool
    pedido_em: datetime | None = None
    iniciado_em: datetime | None = None
    terminado_em: datetime | None = None
    erro: str | None = None
    # Já havia uma emergência na fila/rodando: a resposta é ela (não cria
    # outra).
    ja_em_andamento: bool = False
    resumo: dict[str, Any] = Field(default_factory=dict)


class FlexSincronizarOut(BaseModel):
    enfileirado: bool
    modo: str
    motivo: str | None = None


class FlexLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    criado_em: datetime
    integration_id: UUID | None = None
    conta: str | None = None
    external_id: str | None = None
    plataforma: str | None = None
    bling_id: int | None = None
    sku: str | None = None
    saldo_sp: int | None = None
    acao: str
    estado_antes: str | None = None
    estado_depois: str | None = None
    modo: str
    resultado: str
    erro: str | None = None
    motivo: str | None = None
    por: UUID | None = None


class FlexPedidoOut(BaseModel):
    """Pedido Flex detectado (flex_pedido) com o que o Bling diz dele."""

    bling_id: int
    numero: str | None = None
    plataforma: str
    integration_id: UUID | None = None
    conta: str | None = None
    numeroloja: str | None = None
    envio_tipo: str | None = None
    prazo: datetime | None = None
    detectado_em: datetime
    no_sp: bool
    # O lote do local de saída deste pedido (flex_pedido.lote).
    lote: str = "sp"
    # M-373: de onde o pedido sai, com a tag por conta valendo (a da tag gravada nele).
    cidade: str | None = Field(default=None, exclude_if=_nulo)
    alerta: str | None = None
    situacao: str | None = None
    skus: list[str] = []
    # Saiu (em andamento/atendido) sem ter ido ao .sp: o Bling baixou o outro
    # lote e a peça saiu de São Bernardo — o saldo Flex segue descontando até
    # uma pessoa marcar que acertou o estoque no Bling.
    acerto_pendente: bool = False
    acertado_em: datetime | None = None


class FlexAcertoOut(BaseModel):
    bling_id: int
    acertado_em: datetime


# M-1112 (18/12/2026): o botão Flex de Estoque › Anúncios (por tag de armazém).
class FlexTagContasOut(BaseModel):
    plataforma: str  # "Mercado Livre" | "Shopee"
    contas: list[str]


class FlexTagContaOut(BaseModel):
    """Uma conta da tag: se o robô liga e desliga pelo saldo nela, ou por que não."""

    store_id: UUID
    plataforma: str
    conta: str
    controla: bool
    porque: str | None = None


class FlexTagAndamentoOut(BaseModel):
    """O trabalho do botão em andamento ("Desligando… N de M" / "Ligando… N de M")."""

    id: int
    acao: Literal["desligar", "ligar"]
    feitos: int
    total: int


class FlexTagOut(BaseModel):
    tag_id: UUID
    tag: str
    ligado: bool
    desligada_em: datetime | None = None
    desligada_por: str | None = None
    contas_por_plataforma: list[FlexTagContasOut]
    contas: list[FlexTagContaOut]
    ligados: int
    desligados_com_saldo: int
    nao_autorizados: int
    # "Mercado Livre", "Shopee": quem recusa ligar (a tela escreve "o Mercado Livre recusa ligar").
    nao_autorizados_plataformas: list[str] = []
    religados_30d: int
    andamento: FlexTagAndamentoOut | None = None


class FlexTagsOut(BaseModel):
    tags: list[FlexTagOut]
    # Só administrador liga ou desliga (role ADMIN).
    pode_mudar: bool


class FlexTagIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ligado: bool
