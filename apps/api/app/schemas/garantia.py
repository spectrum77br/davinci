"""Contrato do Painel de Garantia Uranyx (routers/garantias.py).

CPF/NF/nome são conferidos no router (erro com `campo`, embaixo do campo na
tela); aqui ficam só tipos, tamanhos e o `extra="forbid"` — que é o que
recusa (422) quem tentar mandar a data inicial ou os prazos (RN01).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.atendimento_painel import FichaOut


def _texto(v):
    return v.strip() if isinstance(v, str) else v


class GarantiaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Nº do pedido no Bling ou no marketplace.
    pedido: str = Field(min_length=1, max_length=64)
    nf_numero: str = Field(min_length=1, max_length=20)
    nf_serie: str | None = Field(default=None, max_length=5)
    cliente_nome: str = Field(min_length=3, max_length=200)
    cpf: str = Field(min_length=11, max_length=20)

    _v_texto = field_validator(
        "pedido", "nf_numero", "nf_serie", "cliente_nome", "cpf", mode="before"
    )(_texto)


class GarantiaUpdate(BaseModel):
    """Correção do que foi INFORMADO. Data inicial, prazos e data de cadastro
    não estão aqui de propósito (RN01/RN05)."""

    model_config = ConfigDict(extra="forbid")

    pedido: str | None = Field(default=None, min_length=1, max_length=64)
    nf_numero: str | None = Field(default=None, min_length=1, max_length=20)
    nf_serie: str | None = Field(default=None, max_length=5)
    cliente_nome: str | None = Field(default=None, min_length=3, max_length=200)
    cpf: str | None = Field(default=None, min_length=11, max_length=20)

    _v_texto = field_validator(
        "pedido", "nf_numero", "nf_serie", "cliente_nome", "cpf", mode="before"
    )(_texto)


class AtendimentoCreate(BaseModel):
    """Vincular à garantia (§5.1): o resto vem da conversa."""

    model_config = ConfigDict(extra="forbid")

    conversa_id: str = Field(min_length=1, max_length=64)
    tipo_problema: Literal["hardware", "software"]
    solucao: str = Field(min_length=3, max_length=4000)
    # Vazio = resumo automático (as últimas falas do cliente).
    resumo: str | None = Field(default=None, max_length=4000)
    # Vazio = as mensagens mais recentes da conversa (sem as de sistema).
    mensagem_ids: list[UUID] | None = Field(default=None, max_length=200)

    _v_texto = field_validator("solucao", "resumo", "conversa_id", mode="before")(_texto)


# Filtro de status da lista (06/11/2026, o prazo único por produto): Ativa ·
# Expirada · Aguardando entrega · Entregue — sem data no DaVinci · Vence em 30
# dias · Sem prazo cadastrado · Sem garantia (o prazo 0: "se for avulso não tem
# garantia"). Saem "Somente software" e "Hardware vence em 30 dias".
StatusFiltro = Literal[
    "todos",
    "ativa",
    "expirada",
    "aguardando_entrega",
    "entregue_sem_data",
    "vence_30d",
    "sem_prazo",
    "sem_garantia",
]


class ListaFiltro(BaseModel):
    """POST /api/garantias/lista. POST (e não GET com query) porque a busca
    leva nome e CPF: no corpo, eles não vão para o log de acesso do uvicorn
    nem do Caddy (que gravam o endereço com a query)."""

    model_config = ConfigDict(extra="forbid")

    busca: str | None = Field(default=None, max_length=100)
    status: StatusFiltro = "todos"
    # `pedido`: a data do pedido de garantia (28/10/2026). `venda`: o dia da
    # compra no Bling (05/11/2026, "se eu colocar uma data, filtra o saldo
    # daqueles dias") — as garantias das vendas feitas no período.
    periodo: Literal["cadastro", "entrega", "pedido", "venda"] = "cadastro"
    de: date | None = None
    ate: date | None = None
    com_atendimento_no_mes: bool = False
    # Garantia automática (28/10/2026): a vista "Conversas" do painel ordena
    # pela última mensagem das conversas ligadas e pode mostrar só as que têm
    # conversa; `origem` separa as do robô das cadastradas na tela.
    ordem: Literal["cadastro", "atividade"] = "cadastro"
    com_conversa: bool = False
    origem: Literal["todas", "robo", "manual"] = "todas"
    # 06/11/2026: "todas as vendas com nota" (o padrão) ou "garantia acionada"
    # (a garantia com o SAC confirmado, encerrado ou não). Sai o "só pedidos de
    # garantia", que dependia da detecção pelas conversas.
    mostrar: Literal["todas", "acionada"] = "todas"
    # A garantia por produto (28/10/2026): a linha do produto abre os pedidos
    # dela (os ids que o Resumo mandou).
    ids: list[int] | None = Field(default=None, max_length=2000)
    # As 3 partes do painel (04/11/2026): o departamento da pílula (a linha do
    # produto decide — `garantia_resumo.mapa_das_linhas`), a linha do Resumo
    # (a `chave` dela: todas as garantias daquele produto) e a aba Atendimento
    # (só quem está em atendimento agora, o mais urgente primeiro).
    # A aba Atendimento (06/11/2026): só os casos do SAC confirmados e não
    # encerrados, o mais antigo (o formulário) primeiro.
    departamento: Literal["celular", "mala", "eletro"] | None = None
    produto: str | None = Field(default=None, max_length=200)
    em_atendimento: bool = False
    limite: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0)

    _v_texto = field_validator("busca", "produto", mode="before")(_texto)


class BuscaVinculo(BaseModel):
    """POST /api/garantias/busca ("Vincular à garantia"): o termo no corpo,
    pelo mesmo motivo da lista."""

    model_config = ConfigDict(extra="forbid")

    q: str = Field(min_length=1, max_length=100)

    _v_texto = field_validator("q", mode="before")(_texto)


class PessoaRef(BaseModel):
    id: UUID | None = None
    nome: str


class PrazoOut(BaseModel):
    fim: date
    dias_total: int
    dias_restantes: int
    coberto_hoje: bool


class EntregaOut(BaseModel):
    data: date | None = None
    origem: str | None = None
    origem_rotulo: str | None = None
    # Instante cru da fonte (UTC) e a última conferência do robô.
    em: datetime | None = None
    verificada_em: datetime | None = None


class EmAtendimentoOut(BaseModel):
    """Por que a garantia está em atendimento agora (04/11/2026,
    services/garantia_atendimento.py): o 1º motivo em aberto, o texto do
    selo e desde quando."""

    motivo: Literal[
        "no_tecnico", "sem_condicao", "voltando", "plataforma_decidindo", "pedido_sem_resposta"
    ]
    rotulo: str
    desde: datetime | None = None
    # No técnico com o prazo de 30 dias vencido.
    vencido: bool = False


class SacDaLinhaOut(BaseModel):
    """O caso do SAC da linha (06/11/2026): o confirmado e aberto mais
    antigo; senão o aberto sem confirmação mais antigo; senão o encerrado mais
    recente (`garantia_sac.ordem_dos_casos`). Sem confirmação: o protocolo, a
    data e o botão Confirmar; com: "Garantia acionada"."""

    id: int
    protocolo: str
    recebido_em: datetime
    confirmado_em: datetime | None = None
    confirmado_por: PessoaRef | None = None
    encerrado_em: datetime | None = None
    # pessoa | terminou
    encerrado_motivo: str | None = None


class GarantiaLinhaOut(BaseModel):
    id: int
    cliente_nome: str
    cpf_mascarado: str | None
    nf_numero: str
    nf_serie: str
    pedido_bling: str
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    data_inicio: date | None = None
    fim_hardware: date | None = None
    fim_software: date | None = None
    status: str
    status_rotulo: str
    # "Aguardando entrega" de pedido que o Bling JÁ dá como entregue: falta
    # a data no DaVinci (o rótulo vira "Entregue — sem data no DaVinci").
    entregue_sem_data: bool = False
    atendimentos: int = 0
    criado_em: datetime
    # Garantia automática (28/10/2026).
    origem: str = "manual"
    # Pedido de garantia (28/10/2026): quando e de onde; `nao_e_pedido` = a
    # pessoa disse "não é pedido de garantia".
    pedido_em: datetime | None = None
    pedido_origem: str | None = None
    pedido_origem_rotulo: str | None = None
    nao_e_pedido: bool = False
    # A frase do pedido: a mensagem do cliente (só para quem lê o Atendimento)
    # ou o motivo da devolução por defeito.
    pedido_trecho: str | None = None
    conversas: int = 0
    # O aparelho na tela Devoluções (30/10/2026): no_tecnico | consertado |
    # perdido | devolvido — ou, sem a devolução lançada, reembolso |
    # a_caminho (a plataforma ou o Reembolso) — e o texto do selo ("No técnico
    # · faltam 5 dias"); o gasto (conserto + aparelho perdido) só para admin.
    devolucao_situacao: str | None = None
    devolucao_rotulo: str | None = None
    # No técnico com o prazo de 30 dias vencido (o dia em São Paulo).
    devolucao_vencido: bool = False
    devolucao_gasto: float | None = None
    # A conversa ligada com a mensagem mais recente (a prévia só para quem lê
    # o Atendimento, e nunca de conversa de e-mail).
    ultima_mensagem_em: datetime | None = None
    ultima_previa: str | None = None
    ultima_autor: str | None = None
    ultima_plataforma: str | None = None
    # As 3 partes do painel (04/11/2026): o departamento da linha do produto
    # (celular | mala | eletro; só a lista manda) e, de quem está em
    # atendimento agora, o motivo (o selo da aba Atendimento).
    departamento: str | None = None
    atendimento: EmAtendimentoOut | None = None
    # As colunas da lista (06/11/2026, "Painel de Garantia: alterações"):
    # o nome sem o apelido do fim ("Maria Souza (maria123)" → "Maria Souza"),
    # o produto da Tabela de Preços pelo SKU (fora dela, a descrição do item,
    # com `produto_na_tabela` False — o alerta), o prazo do produto e o fim
    # único, a situação do pedido no Bling (o nome) e o caso do SAC.
    nome: str = ""
    produto_nome: str | None = None
    produto_na_tabela: bool = False
    garantia_meses: int | None = None
    fim_garantia: date | None = None
    status_pedido: str | None = None
    sac: SacDaLinhaOut | None = None


class IndicadoresOut(BaseModel):
    """Os cartões da aba Garantia e a linha embaixo deles (06/11/2026): Ativas
    · Vence em 30 dias · Sem prazo cadastrado · Atendimentos no mês (os casos
    do SAC confirmados no mês). Com a pílula, só o departamento dela — sem os
    filtros da barra. A base são todas as vendas vivas que a pessoa enxerga."""

    ativas: int
    vence_30d: int
    sem_prazo: int
    atendimentos_no_mes: int
    # O prazo 0 na Tabela de Preços (vendido sem garantia): não é cartão, só
    # entra na linha embaixo deles.
    sem_garantia: int = 0
    # As garantias com o SAC confirmado (Garantia acionada).
    acionadas: int = 0
    aguardando_entrega: int
    # Dentro de `aguardando_entrega`: as que o Bling já dá como entregues.
    entregue_sem_data: int
    expiradas: int
    total: int
    # As vendas com garantia que a pessoa enxerga (= `total` desde 06/11).
    vendidas: int = 0


class AbaOut(BaseModel):
    # Todas as garantias (as vendas com nota) e os casos em atendimento agora
    # (o SAC confirmado e não encerrado, 06/11/2026).
    garantias: int = 0
    atendimento: int = 0


class AbasOut(BaseModel):
    """As pílulas e as abas (04/11/2026): o que a pessoa enxerga em cada
    departamento (o escopo dela), sem os filtros da barra — como os cartões."""

    celular: AbaOut
    mala: AbaOut
    eletro: AbaOut


class PedidoSemGarantiaOut(BaseModel):
    """A busca não achou garantia, mas achou o PEDIDO (dentro do escopo da
    pessoa): por que ele ainda não tem garantia (04/11/2026 — o SAC procura
    pelo nº da plataforma). Nunca traz CPF nem nome."""

    pedido_bling: str
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    data: datetime | None = None
    situacao: str | None = None
    produto_uranyx: bool = False
    motivo: Literal[
        "antes_das_notas",
        "cancelado",
        "pendencia",
        "sem_nf_produto",
        "sem_produto_uranyx",
        "outro",
    ]
    # Uma frase para a tela.
    motivo_texto: str
    # A pessoa pode cadastrar a garantia (a janela "Nova garantia").
    pode_cadastrar: bool = False


class GarantiaListaOut(BaseModel):
    itens: list[GarantiaLinhaOut]
    total: int
    indicadores: IndicadoresOut
    hoje: date
    abas: AbasOut
    pedido_sem_garantia: PedidoSemGarantiaOut | None = None
    # Os casos do SAC sem garantia ligada (o contador "SAC sem pedido"): só
    # para quem tem escopo irrestrito — o SAC do site não tem loja.
    sac_sem_pedido: int = 0


class ItemOut(BaseModel):
    descricao: str | None = None
    sku: str | None = None
    quantidade: int | None = None
    uranyx: bool = False


class AnexoOut(BaseModel):
    mensagem_id: str | None = None
    tipo: str
    nome: str | None = None
    url_original: str | None = None
    baixado: bool = False
    # Por que não baixou: sem_link (ML), link_expirado, maior_que_8mb,
    # tipo_nao_suportado, host_nao_permitido, limite_de_anexos, erro_ao_baixar.
    motivo: str | None = None
    # GET autenticado do arquivo guardado.
    arquivo_url: str | None = None
    content_type: str | None = None
    tamanho: int | None = None


class AtendimentoOut(BaseModel):
    id: int
    garantia_id: int
    data_atendimento: datetime
    atendente: PessoaRef
    conversa_id: UUID
    conversa_link: str
    conversa_plataforma: str | None = None
    conversa_canal: str | None = None
    conversa_conta: str | None = None
    conversa_pedido: str | None = None
    resumo: str
    mensagens: list[dict[str, Any]]
    anexos: list[AnexoOut]
    tipo_problema: str
    # Congelada no vínculo (auditoria) …
    cobertura: str
    cobertura_rotulo: str
    fim_considerado: date | None = None
    # … e a de hoje, com os prazos atuais (difere se a entrega foi corrigida
    # depois, ou se a garantia estava Aguardando entrega).
    cobertura_hoje: str
    cobertura_hoje_rotulo: str
    solucao: str
    criado_em: datetime


class PedidoMarcar(BaseModel):
    """PUT /api/garantias/{id}/pedido: a pessoa marca (true) ou diz "não é
    pedido de garantia" (false)."""

    model_config = ConfigDict(extra="forbid")

    pedido: bool


class PermissoesOut(BaseModel):
    cadastrar: bool
    registrar_atendimento: bool
    ver_cpf: bool
    ver_log: bool


class ContatoOut(BaseModel):
    """O contato do comprador na aba Dados (09/11/2026): o e-mail e o telefone.
    Vem do formulário do SAC do site (o que o cliente digitou) ou do cadastro
    do contato do pedido no Bling (hoje só a Amazon tem). Completo só para
    quem vê o CPF completo; senão, mascarado e sem link."""

    email: str | None = None
    # O e-mail da plataforma que só repassa a mensagem por ela (o da Amazon).
    email_repassador: bool = False
    # "sac" | "bling"
    email_fonte: str | None = None
    # "(19) 98888-7777" (mascarado: "(19) 9****-7777").
    telefone: str | None = None
    telefone_fonte: str | None = None
    # Celular = o que tem WhatsApp (a tela chama de "WhatsApp"); fixo = "Telefone".
    celular: bool = False
    # https://wa.me/55… — só do celular e com o contato completo.
    whatsapp_link: str | None = None
    completo: bool = False
    # Sem e-mail e sem telefone, por quê: "plataforma" (Mercado Livre, Shopee
    # e TikTok não informam), "lendo" (o robô ainda não leu o Bling) ou
    # "sem_cadastro" (o Bling não tem).
    vazio: str | None = None


class GarantiaDetalheOut(GarantiaLinhaOut):
    # Completo só para quem pode ver (`garantias_cpf`); senão, mascarado.
    cpf: str | None
    cpf_completo: bool
    nf_chave: str | None = None
    nf_emitente_cnpj: str | None = None
    itens: list[ItemOut]
    entrega: EntregaOut
    hardware: PrazoOut | None = None
    software: PrazoOut | None = None
    criado_por: PessoaRef
    atualizado_em: datetime | None = None
    atualizado_por: PessoaRef | None = None
    atendimentos_lista: list[AtendimentoOut]
    permissoes: PermissoesOut
    contato: ContatoOut | None = None


class GarantiaSalvaOut(GarantiaDetalheOut):
    # Avisos que não bloquearam: pedido_sem_produto_uranyx,
    # pedido_ja_tem_garantia, cpf_diferente_do_pedido, nf_nao_e_do_pedido,
    # nf_de_embalagem, aguardando_entrega, entregue_sem_data.
    # O CPF completo só sai no GET do detalhe (que grava "consultou"); a
    # resposta de cadastrar/corrigir/conferir a entrega vem mascarada.
    avisos: list[str] = []


class LogOut(BaseModel):
    id: int
    acao: str
    campo: str | None = None
    valor_anterior: str | None = None
    valor_novo: str | None = None
    detalhe: str | None = None
    pessoa: PessoaRef
    em: datetime


class NotaSugeridaOut(BaseModel):
    numero: str
    serie: str
    chave: str
    emitida_em: datetime | None = None
    valor: float | None = None
    papel: Literal["produto", "embalagem", "indefinida"]


class PrazosPreviaOut(BaseModel):
    data_inicio: date | None = None
    fim_hardware: date | None = None
    fim_software: date | None = None
    status: str
    status_rotulo: str
    entregue_sem_data: bool = False


class PedidoParaCadastroOut(BaseModel):
    pedido_bling: str
    pedido_marketplace: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    data_pedido: datetime | None = None
    situacao: str | None = None
    itens: list[ItemOut]
    produto_uranyx: bool
    entrega: EntregaOut
    prazos: PrazosPreviaOut
    notas: list[NotaSugeridaOut]
    nf_sugerida: NotaSugeridaOut | None = None
    nome_sugerido: str | None = None
    # 'nf' (comprador da NF de produto) | 'destinatario_entrega'
    nome_origem: str | None = None
    # Completo só para quem vê CPF; o mascarado sempre que houver.
    cpf_sugerido: str | None = None
    cpf_sugerido_mascarado: str | None = None
    garantias_existentes: list[GarantiaLinhaOut]
    avisos: list[str]


class VinculoOut(BaseModel):
    atendimento_id: int
    garantia_id: int
    data_atendimento: datetime
    tipo_problema: str
    cobertura: str
    cobertura_rotulo: str


class SituacaoConversaOut(BaseModel):
    """O bloco "Garantia" do painel da conversa. Nunca traz o CPF."""

    conversa_id: UUID
    pedido_encontrado: bool
    pedido_bling: str | None = None
    pedido_marketplace: str | None = None
    produto_uranyx: bool = False
    cpf_conhecido: bool = False
    # §5.3: o CPF do pedido não tem garantia cadastrada (pedido com produto
    # Uranyx). Só acende quando o DaVinci SABE o CPF.
    alerta_cpf_sem_garantia: bool = False
    garantias: list[GarantiaLinhaOut]
    # O que a busca do "Vincular à garantia" já vem preenchida (ponto 4).
    busca_sugerida: str | None = None
    vinculos: list[VinculoOut]


class HistoricoConversaOut(BaseModel):
    id: UUID
    plataforma: str
    canal: str
    comprador_nome: str | None = None
    conta: str | None = None
    pedido_marketplace: str | None = None
    como: str  # 'pedido' | 'comprador'
    link: str
    email: bool = False
    # SAC do site (28/10/2026): o protocolo do formulário (US-26-NNNN).
    protocolo: str | None = None


class HistoricoMensagemOut(BaseModel):
    id: UUID
    conversa_id: UUID
    autor: str
    origem: str
    tipo: str
    texto: str | None = None
    anexos: list[dict[str, Any]] = []
    enviada_em: datetime | None = None
    status: str | None = None
    # SAC do site (28/10/2026): é o e-mail do formulário (o cartão da tela).
    formulario_sac: bool = False
    # É a mensagem em que o cliente pediu a garantia (a tela destaca).
    pedido_garantia: bool = False


class HistoricoMarcoOut(BaseModel):
    """Um aviso no meio da linha do tempo: a compra, a entrega, outro pedido
    do mesmo comprador (daí para baixo a conversa pode ser dele) e cada
    atendimento registrado na garantia."""

    tipo: str  # 'compra' | 'entrega' | 'outro_pedido' | 'atendimento'
    em: datetime
    texto: str
    atendimento_id: int | None = None
    # A data da compra (Bling) e a entrega sem instante não têm hora certa.
    sem_hora: bool = False


class HistoricoOut(BaseModel):
    garantia_id: int
    # A pessoa não lê o Atendimento (ou nenhuma conversa está no escopo dela).
    restrito: bool = False
    conversas: list[HistoricoConversaOut] = []
    mensagens: list[HistoricoMensagemOut] = []
    marcos: list[HistoricoMarcoOut] = []
    # A partir de quando as mensagens das conversas por comprador contam.
    desde: datetime | None = None
    # Cortou as mais antigas (passou de MAX_HISTORICO).
    cortadas: int = 0


class ResumoDepartamentoOut(BaseModel):
    # celular | eletro | mala (os três sempre, nesta ordem — a alfabética desde
    # a M-23, 23/11/2026; services/categorias_ordem.py)
    chave: str
    nome: str
    vendidas: int
    pediram: int = 0
    # Em reais, só para admin: a soma das linhas do departamento.
    saldo: float | None = None
    gasto: float | None = None


class ResumoProdutoOut(BaseModel):
    """Uma linha da garantia por produto: o produto da Tabela de Preços (o
    modelo, com as cores juntas) ou o SKU vendido fora dela."""

    chave: str
    departamento: str
    nome: str
    skus: list[str]
    na_tabela: bool = True
    vendidas: int
    pediram: int = 0
    # Dos que pediram, os que SEGUIRAM (30/10/2026): o aparelho voltou (tela
    # Devoluções), está voltando (devolução aceita na plataforma) ou teve
    # reembolso (Reembolso "Cliente" ou pago pela plataforma).
    seguiram: int = 0
    # Dos PEDIDOS, de onde veio o pedido (a coluna Atendimento da tela):
    # mensagem, sac e devolucao.
    origens: dict[str, int] = {}
    # Manutenção (30/10/2026): dos que pediram, o aparelho na tela Devoluções —
    # consertados e perdidos (Extraviado/Sucata). Uma garantia conta numa só.
    consertos: int = 0
    perdidos: int = 0
    # Em reais, só para admin (None para os outros). O gasto (04/11/2026: "o
    # gasto é baseado na tabela de reembolso") dos que pediram = o conserto +
    # os aparelhos perdidos + o reembolso ao cliente, da tela Reembolso. O
    # saldo de TODAS as vendas = base − comissão − frete do Bling (a planilha
    # de rentabilidade). A % da tela é gasto ÷ saldo × 100.
    gasto: float | None = None
    gasto_conserto: float | None = None
    gasto_perdidos: float | None = None
    gasto_cliente: float | None = None
    saldo: float | None = None
    # Os ids das garantias com pedido (a linha abre a lista delas).
    pedidos: list[int] = []
    # Os mesmos ids por coluna da tela (a célula abre só os dela): mensagem,
    # sac, devolucao, consertos, perdidos e gasto (este só para admin). Coluna
    # sem pedido não vem.
    pedidos_por_coluna: dict[str, list[int]] = {}


class ResumoOut(BaseModel):
    """POST /api/garantias/resumo (só admin, 04/11/2026): a garantia por
    produto — as vendas com garantia e os pedidos de garantia por produto e
    por departamento (a % a tela calcula: gasto ÷ saldo × 100)."""

    vendidas: int
    pediram: int
    seguiram: int = 0
    hoje: date
    # Os valores em reais (saldo e gasto) vêm só para admin.
    ve_valores: bool = False
    departamentos: list[ResumoDepartamentoOut]
    produtos: list[ResumoProdutoOut]


class RegrasOut(BaseModel):
    meses_hardware: int
    meses_software: int
    ultimo_dia_coberto: bool
    cadastro_antes_da_entrega: bool
    garantia_por: str
    vinculo_automatico: bool
    recalcular_quando_entrega_mudar: bool
    dias_alerta_hardware: int
    # Data do atendimento sem mensagens escolhidas: a 1ª do cliente no trecho
    # atual da conversa (pausa de até N dias não abre trecho novo).
    dias_pausa_atendimento: int
    status: dict[str, str]
    coberturas: dict[str, str]
    origens_entrega: dict[str, str]


# ── Garantia × SAC (06/11/2026) ──────────────────────────────────────────────


class SacConfirmar(BaseModel):
    """POST /api/garantias/sac/{id}/confirmar: com a garantia vencida, a tela
    pergunta antes e manda `ciente_vencida`."""

    model_config = ConfigDict(extra="forbid")

    ciente_vencida: bool = False


class SacVincular(BaseModel):
    """POST /api/garantias/sac/{id}/vincular: o SAC sem pedido ligado à mão."""

    model_config = ConfigDict(extra="forbid")

    garantia_id: int


class SacOut(SacDaLinhaOut):
    """O caso depois de confirmar, encerrar ou vincular."""

    garantia_id: int | None = None
    conversa_id: UUID
    # pedido | nf | cpf_produto | manual
    vinculo: str | None = None
    encerrado_por: PessoaRef | None = None


class SacSemPedidoOut(BaseModel):
    """Um SAC sem garantia ligada (o painel "SAC sem pedido"). Sem CPF."""

    id: int
    protocolo: str
    recebido_em: datetime
    nome: str | None = None
    pedido_citado: str | None = None
    nota_fiscal: str | None = None
    modelo: str | None = None
    local_compra: str | None = None
    loja_vendedor: str | None = None


class SacSemPedidoListaOut(BaseModel):
    itens: list[SacSemPedidoOut]
    total: int


class SacCampoOut(BaseModel):
    rotulo: str
    valor: str | None = None


class SacSecaoOut(BaseModel):
    titulo: str
    campos: list[SacCampoOut]


class SacAnexoOut(BaseModel):
    """Um arquivo do e-mail do formulário (a Documentação do Resumo do SAC).
    `papel` = qual foto é, pelo nome que o formulário cita depois do rótulo."""

    id: str
    nome: str | None = None
    tipo: str | None = None
    tamanho: int | None = None
    papel: str | None = None
    # GET autenticado (/api/garantias/sac/{id}/anexos/{anexo}).
    url: str


class SacDetalheOut(BaseModel):
    """GET /api/garantias/{id}/sac: o Resumo do SAC no topo da conversa (o
    caso mais recente da garantia). CPF mascarado (completo só com
    `garantias_cpf`)."""

    id: int
    protocolo: str
    recebido_em: datetime
    conversa_id: UUID
    confirmado_em: datetime | None = None
    confirmado_por: PessoaRef | None = None
    encerrado_em: datetime | None = None
    encerrado_por: PessoaRef | None = None
    encerrado_motivo: str | None = None
    secoes: list[SacSecaoOut]
    anexos: list[SacAnexoOut]


# ── A aba Garantia do Atendimento (M-737/M-738, Prévia 140, 10/12/2026) ──────


class GarantiaFormularioOut(BaseModel):
    """Uma linha da aba Garantia do Atendimento: um formulário do SAC do site.
    Nome, CPF (mascarado sem `garantias_cpf`), contato, a data do defeito, o
    defeito, a queda, a conexão, as fotos e o vídeo vêm do formulário; a NF,
    a Produto descrição, o modelo e o Centro de custo, da venda achada (o
    produto do Estoque). Sem venda: `reconhecida` falso e o que o cliente
    digitou (`nf_cliente`, `produto_cliente`). `conversa_id` (M-898): a conversa
    do formulário no Atendimento. `estoque_*` (M-897): o cadastro
    do aparelho vendido no Estoque › Produtos; o `estoque_custo` (o Custo do
    produto, não o do conserto) só para quem o vê lá."""

    id: int
    protocolo: str
    recebido_em: datetime
    nome: str | None = None
    cpf: str | None = None
    email: str | None = None
    telefone: str | None = None
    cep: str | None = None
    endereco: str | None = None
    reconhecida: bool = False
    nota_fiscal: str | None = None
    nf_cliente: str | None = None
    produto_descricao: str | None = None
    produto_modelo: str | None = None
    centro_custo: str | None = None
    produto_cliente: str | None = None
    data_defeito: date | None = None
    data_defeito_texto: str | None = None
    defeito: str | None = None
    queda: bool | None = None
    conexao: str | None = None
    fotos: list[SacAnexoOut] = Field(default_factory=list)
    video: SacAnexoOut | None = None
    custo: float | None = None
    confirmado: bool = False
    finalizado: bool = False
    encerrado_em: datetime | None = None
    garantia_id: int | None = None
    conversa_id: UUID
    estoque_codigo: str | None = None
    estoque_descricao: str | None = None
    estoque_produto_modelo: str | None = None
    estoque_cor: str | None = None
    estoque_condicao: str | None = None
    estoque_custo: float | None = None


class GarantiaFormulariosOut(BaseModel):
    itens: list[GarantiaFormularioOut]
    total: int
    prazo_dias: int


class GarantiaEmailOut(BaseModel):
    """Um e-mail trocado com o cliente do formulário (M-877): `direcao` é
    "inbound" (recebido) ou "sent" (enviado); `pasta`, o nome que a aba E-mail
    mostra (Entrada, Enviados, *uranyx). `texto` (M-899): o que foi escrito
    nele, sem a citação; null no que não abre e no do formulário
    (`formulario`), que tem CPF e endereço. `de_terceiro`: não é do cliente nem
    foi para ele (o técnico, um recado interno)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recebido_em: datetime
    direcao: str
    de: str | None = None
    de_nome: str | None = None
    assunto: str
    pasta: str
    tem_anexos: bool
    texto: str | None = None
    anexos: list[SacAnexoOut] = Field(default_factory=list)
    formulario: bool = False
    de_terceiro: bool = False


class GarantiaEmailsOut(BaseModel):
    itens: list[GarantiaEmailOut]
    total: int


class SacCustoIn(BaseModel):
    """PUT /api/garantias/sac/{id}/custo: o Custo (R$) digitado na linha; null apaga."""

    model_config = ConfigDict(extra="forbid")

    custo: Decimal | None = None


class SacCustoOut(BaseModel):
    id: int
    custo: float | None = None
    # Com a venda achada: a linha do Reembolso (Manutenção, Motivo "Garantia <protocolo>").
    no_reembolso: bool = False


class NfDoSiteOut(BaseModel):
    """A rota do site: só se a NF é reconhecida (a do produto de uma venda). Nenhum dado pessoal."""

    reconhecida: bool


class GarantiaEmailInteiroOut(BaseModel):
    """GET /api/garantias/sac/{id}/emails/{message_id} (M-899): o e-mail
    inteiro, com a citação, como no cartão da Caixa. Só texto, nunca HTML; null
    no que não abre e no do formulário."""

    id: UUID
    recebido_em: datetime
    direcao: str
    pasta: str
    de: str | None = None
    de_nome: str | None = None
    para: list[str] = Field(default_factory=list)
    cc: list[str] = Field(default_factory=list)
    # Só quando é outro endereço que não o do De (o sinal de golpe).
    reply_to: list[str] = Field(default_factory=list)
    assunto: str
    texto: str | None = None
    links_removidos: int = 0
    formulario: bool = False
    de_terceiro: bool = False
    anexos: list[SacAnexoOut] = Field(default_factory=list)


class GarantiaConsertoOut(BaseModel):
    """O aparelho da venda (`garantia_resumo.desfechos`), com o rótulo da lista: "No técnico ·
    faltam 5 dias". Os reais do rótulo são só do administrador."""

    situacao: str | None = None
    rotulo: str | None = None
    vencido: bool = False


class GarantiaDaFichaOut(BaseModel):
    """A garantia da venda ligada ao caso do SAC (M-902). `plataforma` é o código cru; `conta`, o
    nome da loja hoje. `hardware` e `software` são os prazos do certificado; `prazo_meses` e
    `fim_garantia`, o prazo da venda."""

    garantia_id: int
    pedido: str
    pedido_loja: str | None = None
    plataforma: str | None = None
    conta: str | None = None
    nf_numero: str
    nf_serie: str
    entrega: EntregaOut
    prazo_meses: int | None = None
    fim_garantia: date | None = None
    hardware: PrazoOut | None = None
    software: PrazoOut | None = None
    conserto: GarantiaConsertoOut | None = None


class GarantiaFichaOut(FichaOut):
    """GET /api/garantias/sac/{id}/ficha (M-902): a ficha do pedido, só para ler, e a garantia.
    `motivo` "sem_venda" = o caso sem a venda (`garantia` null); nos outros `sem_ficha` a garantia
    vem, porque é do banco."""

    garantia: GarantiaDaFichaOut | None = None


# ── O laudo do caso do SAC (M-900, Prévia 162, 15/12/2026) ───────────────────


class SacLaudoOut(BaseModel):
    """O laudo técnico do caso: `laudo_status` é "rascunho", "salvo" ou null (sem laudo);
    `linha_do_agente`, a frase de baixo quando o Agente redigiu. `pode_editar`: quem registra
    atendimento."""

    laudo_diagnostico: str | None = None
    laudo_tecnico: str | None = None
    laudo_status: str | None = None
    laudo_gerado_em: datetime | None = None
    laudo_gerado_por: str | None = None
    laudo_salvo_em: datetime | None = None
    laudo_salvo_por: str | None = None
    linha_do_agente: str | None = None
    pode_editar: bool = False


class SacLaudoVisto(BaseModel):
    """Os textos que a tela tinha lido do servidor quando a pessoa escreveu (null = vazio)."""

    model_config = ConfigDict(extra="forbid")

    laudo_diagnostico: str | None = None
    laudo_tecnico: str | None = None


class SacLaudoIn(BaseModel):
    """PUT /api/garantias/sac/{id}/laudo. O campo que não vem (ou vem null) fica como está; ""
    apaga. Com `visto`, se o banco já tem outro texto, 409 `laudo_mudou` e nada é gravado."""

    model_config = ConfigDict(extra="forbid")

    laudo_diagnostico: str | None = Field(default=None, max_length=4_000)
    laudo_tecnico: str | None = Field(default=None, max_length=20_000)
    salvar: bool = False
    visto: SacLaudoVisto | None = None


class SacLaudoGerarIn(BaseModel):
    """POST /api/garantias/sac/{id}/laudo/gerar. Sem `laudo_diagnostico`, vale o gravado.
    `substituir`: a pessoa confirmou que o laudo que existe pode ser trocado."""

    model_config = ConfigDict(extra="forbid")

    laudo_diagnostico: str | None = Field(default=None, max_length=4_000)
    substituir: bool = False
