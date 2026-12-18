"""Flex (ML Envios Flex / Shopee Entrega Direta) — migration 0364.

Procedimento: /Users/admmarketing/Downloads/procedimento-flex.md; análise com
os fatos das APIs: relatorios/Flex_analise_02-10-2026.md.

Cinco tabelas, todas escritas pela MÁQUINA (por isso fora do Histórico, ver
historico/sql.EXCLUIDAS):

  • `flex_pedido` — o pedido que a plataforma diz que sai pelo Flex. Nasce no
    `marketplace_shipment_check` (roda de minuto em minuto nos pedidos em
    aberto) com o envio que ele já lê — sem chamada extra. É dele que sai o
    "saldo Flex" da família: o .sp livre MENOS os pedidos Flex que ainda não
    foram baixados no .sp (`no_sp = false`). Pedido Flex SEMPRE sai do .sp.
  • `flex_anuncio_estado` — UMA linha por anúncio (conta + anúncio, não por
    variação: o Flex do ML e o da Shopee valem para o anúncio inteiro). Guarda
    o que a regra quer (`desejado`), o que a plataforma diz que está
    (`observado`) e a fila de escrita (tentativas, próxima tentativa, erro).
    Comparar só com a última decisão do DaVinci não basta: o estado muda fora
    daqui (capacidade estourada, o vendedor no painel, a Shopee tirando a loja
    do canal por uma semana).
  • `flex_log` — só inserção: cada decisão/escrita com o estado de antes e o
    de depois, para poder desfazer (como a troca de SKU).
  • `flex_conta` — a conta PODE ter Flex? (ML: assinatura do Flex em
    `/flex/sites/MLB/users/{id}/subscriptions/v1`; Shopee: o canal Entrega
    Direta ligado na LOJA, `get_channel_list`) — guardado ~1 h para não
    perguntar a cada rodada — e a última descoberta dos anúncios da conta
    (todos os ids do ML, para achar o anúncio que o DaVinci não conhece).
  • `flex_emergencia` — o botão "Desligar tudo" vira um job do worker; a
    linha guarda o andamento que a tela consulta.

Os valores fechados são TEXT com CHECK — nada de enum do Postgres (valor novo
em enum pede migration e não volta atrás).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Valores fechados (espelhados nos CHECK da migration 0367).
FLEX_PLATAFORMAS = ("ml", "shopee")
FLEX_DESEJADO = ("ligado", "desligado", "inelegivel")
FLEX_OBSERVADO = ("ligado", "desligado")
FLEX_MODOS = ("desligado", "observar", "piloto", "ativo")
# `pedido_sp` / `pedido_sem_sp`: o robô de prioridade levou o pedido Flex para
# o .sp / o .sp não cobria e ficou o aviso (etapa 2, services/prioridade_estoque).
# `decidir`: a regra mudou o que quer para o anúncio (etapa 3, flex_motor) —
# só a MUDANÇA vira linha, não cada rodada. `acertar_estoque`: uma pessoa
# disse que acertou no Bling o estoque de um pedido Flex que saiu de São
# Bernardo sem passar pelo .sp (routers/flex.py).
FLEX_ACOES = (
    "decidir",
    "ligar",
    "desligar",
    "pedir_aprovacao",
    "aprovar",
    "emergencia",
    "ler",
    "pedido_sp",
    "pedido_sem_sp",
    "acertar_estoque",
    # M-1112 (18/12/2026): o botão Flex de Estoque › Anúncios ligou ou desligou uma tag (sem
    # anúncio; NÃO "decidir"/"aprovar": flex_tag_em_uso._trocas lê essas como troca de tag).
    "tag_flex",
)
FLEX_RESULTADOS = ("ok", "erro", "simulado", "pendente", "ignorado")
# Status do anúncio na plataforma, nos nomes da importação (ListingStatus):
# o da Shopee (NORMAL, UNLIST…) é traduzido para estes (flex_api).
FLEX_STATUS_ANUNCIO = ("active", "paused", "under_review", "inactive", "closed")
FLEX_EMERGENCIA_STATUS = ("na_fila", "rodando", "concluida", "falhou")
# M-1112 (18/12/2026): o trabalho da linha da `flex_emergencia` — desligar (a emergência e o botão
# Flex desligando uma tag) ou ligar (o botão Flex ligando a tag de novo).
FLEX_EMERGENCIA_ACOES = ("desligar", "ligar")
# Lotes de venda (services/estoque_familia.LOTES_DE_VENDA) — o do Flex é um deles.
FLEX_LOTES = ("ci", "pi", "ra", "sa", "sp")


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    """Texto do CHECK. NULL passa (NULL IN (...) não é falso): a coluna que
    aceita vazio continua aceitando — quem proíbe vazio é o NOT NULL."""
    lista = ", ".join(f"'{v}'" for v in valores)
    return f"{coluna} IN ({lista})"


class FlexPedido(Base):
    """Pedido de venda cujo envio é Flex, por `bling_id` (um pedido do Bling)."""

    __tablename__ = "flex_pedido"
    __table_args__ = (CheckConstraint(_in("plataforma", FLEX_PLATAFORMAS), name="plataforma"),)

    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    # Conta do pedido. SET NULL: a linha continua valendo para o saldo do .sp
    # mesmo se a integração for apagada.
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Número do pedido no marketplace (o `numeroloja` do Bling).
    numeroloja: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Valor cru da plataforma: ML `self_service`; Shopee "90022 · Shopee
    # Entrega Direta" (canal e transportadora). Ver services/flex_envio.
    envio_tipo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Despachar até" (o mesmo prazo que o shipment check grava em
    # bling_orders.marketplace_ship_deadline).
    prazo: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detectado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Todos os itens do pedido já estão no lote .sp (o Bling baixa de São
    # Bernardo). Falso = o pedido ainda reserva em outro lote e tem que ser
    # descontado do saldo Flex. Escrito pelo shipment check (a partir do
    # espelho) e pelo robô de prioridade logo depois de trocar para o .sp.
    no_sp: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # O lote do local de saída do Flex para ESTE pedido (aba Flex › Local de
    # saída; .sp de fábrica): o de quando ele foi detectado — ou o de agora,
    # enquanto o robô de prioridade ainda o trata (em aberto). O pedido que já
    # saiu fica com o seu: trocar o local depois não muda o acerto dele.
    # `no_sp` quer dizer "já no lote DESTE pedido" (o nome é do tempo do .sp).
    lote: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'sp'"))
    # M-373 (0560): o lote é a tag da conta? Vazio = o do local de saída; falso = a conta não sai da
    # cidade da tag dela (services/flex_pedido_tag). `deferred`: o resto não lê a coluna.
    tag_da_conta: Mapped[bool | None] = mapped_column(Boolean, nullable=True, deferred=True)
    # 0588 (07/12/2026): os anúncios que VENDERAM este pedido, como a plataforma diz (ML
    # `order_items[].item.id`; Shopee `item_list[].item_id`), lidos pelo shipment check na mesma
    # chamada. O pedido Flex sem peça no local desliga o Flex deles (services/flex_venda) — mesmo o
    # anúncio sem vínculo vivo no DaVinci. Vazio = não lido (o pedido de antes da 0588).
    anuncios: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True, deferred=True)
    # Aviso para a operação: o .sp não cobre o pedido Flex e o robô de
    # prioridade NÃO o trocou de lote (services/prioridade_estoque). Volta a
    # NULL quando o pedido vai para o .sp.
    alerta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quando o robô de prioridade levou o pedido para o .sp. O `products.stock`
    # do .sp só cai quando o webhook de estoque do Bling chega (e o da reserva
    # às vezes não chega): até o produto ser atualizado DEPOIS deste instante,
    # o motor continua descontando o pedido do saldo Flex (flex_motor).
    sp_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Pedido Flex que SAIU (em andamento/atendido) sem ter ido ao .sp: o Bling
    # baixou o outro lote, mas a peça saiu de São Bernardo — o .sp do Bling fica
    # com peça a mais. O motor segue descontando até uma pessoa dizer que
    # acertou o estoque no Bling (transferência para o .sp) — este carimbo.
    acertado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acertado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FlexAnuncioEstado(Base):
    """Estado do Flex de UM anúncio (conta + anúncio)."""

    __tablename__ = "flex_anuncio_estado"
    __table_args__ = (
        CheckConstraint(_in("plataforma", FLEX_PLATAFORMAS), name="plataforma"),
        CheckConstraint(_in("desejado", FLEX_DESEJADO), name="desejado"),
        CheckConstraint(_in("observado", FLEX_OBSERVADO), name="observado"),
        CheckConstraint(_in("status_anuncio", FLEX_STATUS_ANUNCIO), name="status_anuncio"),
        # A tela lista só os que esperam uma pessoa: índice minúsculo.
        Index(
            "ix_flex_anuncio_estado_aguardando",
            "integration_id",
            postgresql_where=text("aguardando_aprovacao"),
        ),
    )

    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # Id do anúncio na plataforma (ML `MLB…`, Shopee `item_id`) — o mesmo
    # `product_links.external_id`.
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    # O que a regra quer: ligado | desligado | inelegivel (+ o porquê).
    desejado: Mapped[str] = mapped_column(Text, nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O que a plataforma disse da última vez que foi lida (NULL = não lido).
    observado: Mapped[str | None] = mapped_column(Text, nullable=True)
    observado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # LIGAR espera uma pessoa aprovar na tela (orientação do ML: a ativação
    # deve ser decisão deliberada do vendedor). Desligar não espera.
    aguardando_aprovacao: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    aprovado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    aplicado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tentativas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    proxima_tentativa: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A plataforma RECUSOU ligar (ML 403 "item down" / 404; Shopee sem o canal
    # no anúncio): o motor não tenta ligar de novo — a regra vira `inelegivel`
    # com este motivo até uma pessoa aprovar outra vez (aprovar limpa). Só
    # trava o LIGAR: desligar segue valendo (é o lado seguro).
    recusa: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-1111 (18/12/2026, 0710), com a chave FLEX_PELO_ESTOQUE: "Não autorizado". A recusa que não
    # é passageira (tudo menos 429, 5xx e rede) ao LIGAR conta em `recusas` (seguidas; o texto
    # fica em `ultimo_erro`), desde `recusa_desde`; na 3ª com 24 h ou mais desde a 1ª, o anúncio
    # vira Não autorizado (`nao_autorizado_em`): 1 tentativa por dia por 7 dias e depois para
    # (`recusa` com o texto: a regra o põe em `inelegivel`). Sai sozinho com uma leitura que
    # mostra o Flex ligado, com o anúncio passando de pausado a ativo ou ligando.
    recusas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    recusa_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    nao_autorizado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # M-1111: lido desligado com a regra querendo ligado e sem o DaVinci ter desligado — alguém
    # desligou na conta. A religada dele vai para a trilha com "religado: desligado fora do
    # DaVinci" (a janela Flex conta as dos últimos 30 dias). Some quando liga ou a regra muda.
    desligado_fora_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Menor saldo Flex entre as famílias do anúncio e quais famílias são
    # (texto, "dg053,dg054") — o que a tela mostra ao lado da decisão.
    saldo_sp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    familias: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fila de leitura justa (revisão de 02/10/2026): a última TENTATIVA de ler
    # o Flex na plataforma, tenha dado certo ou não — a fila anda em rodízio
    # por ela. Leitura que falha (404, 403, token quebrado) não volta ao topo
    # da fila: espera `proxima_leitura`, que cresce com `leitura_falhas`
    # seguidas — antes um anúncio que nunca era lido ficava em 1º lugar em
    # TODA rodada e tomava as vagas de leitura das outras contas.
    leitura_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    leitura_falhas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    proxima_leitura: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Status do anúncio na plataforma (active | paused | under_review |
    # inactive | closed) e quando foi visto: pela descoberta da conta (ML,
    # busca por status), pela leitura da Shopee (`item_status`) ou pela
    # importação (`listings.status`) — vale o mais novo. Anúncio que não está
    # ativo não ocupa vaga da família e não pede aprovação; com Flex ligado,
    # desliga (ao ser reativado não volta vendendo Flex sem controle).
    status_anuncio: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 0481 (13/11/2026): uma pessoa desligou o Flex deste anúncio — no DaVinci
    # ("Desligar selecionados", emergência; `desligado_mao_por` = quem) ou no
    # painel da plataforma (lido desligado com a regra querendo ligado;
    # `desligado_mao_por` NULL). Com "Aprovar sozinho" ligado, o sistema NÃO
    # religa este anúncio sozinho: ele espera alguém clicar Aprovar. Some quando
    # alguém aprova ou o anúncio é lido ligado.
    desligado_mao_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    desligado_mao_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # 0491 (16/11/2026): TODAS as variações do anúncio da Shopee como a Shopee
    # mostrou (`get_model_list`): [{"id", "sku", "estoque"}]. A importação
    # guarda um modelo só por anúncio (a última linha gravada vence), e a regra
    # ora via a variação sem vínculo ("xx1"), ora não: o robô desligava e
    # religava os mesmos anúncios a cada 1–3 h. NULL = nunca lida (vale a
    # importação); `modelos_em` = quando foi lida.
    modelos: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    modelos_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A última tentativa de ler a lista (deu certo ou não) e quantas falharam
    # seguidas: quem falha espera mais a cada vez e vai para o fim da fila —
    # não toma a vez dos outros anúncios nem das outras lojas.
    modelos_falhas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    modelos_tentativa_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FlexConta(Base):
    """A conta PODE ter Flex? E a última descoberta dos anúncios dela.

    ML: `GET /flex/sites/MLB/users/{user_id}/subscriptions/v1` — lista de
    assinaturas com `status` "in"/"pending"/"out" (algumas contas respondem
    404/403). Só "in" tem Flex. Shopee: `get_channel_list` da LOJA — o canal
    Entrega Direta (90022) precisa estar `enabled` (e sem `mask_channel_id`)
    na loja; em 02/10/2026 ele existe nas 14 lojas e está desligado em todas.
    Conta que não pode ter Flex não tem leitura nem escrita por anúncio: os
    anúncios dela ficam "não pode ter Flex" com o motivo da conta, sem pedir
    aprovação (antes cada um pedia, e a aprovação não ligava nada)."""

    __tablename__ = "flex_conta"
    __table_args__ = (CheckConstraint(_in("plataforma", FLEX_PLATAFORMAS), name="plataforma"),)

    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    # True = pode ter Flex; False = não pode (out/pending/404/403, canal
    # desligado na loja); NULL = ainda não deu para saber.
    flex_ativo: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # O que a plataforma respondeu, cru: "in", "pending", "out", "http_404",
    # "sem_assinatura" (ML); "in", "out", "sem_canal" (Shopee).
    status: Mapped[str | None] = mapped_column(Text, nullable=True)
    detalhe: Mapped[str | None] = mapped_column(Text, nullable=True)
    # De onde o motoboy do Flex sai (ML, assinatura "in"): CEP só com dígitos
    # e cidade da `origin` da assinatura (mais de uma: separados por vírgula).
    # O motor só mexe na conta cuja saída está em `flex_origem_ceps` (São
    # Bernardo — Eduardo, 08/10/2026). NULL = não lida ainda / conta sem Flex.
    origem_cep: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem_cidade: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quando a origem foi lida de verdade (a resposta trouxe a `origin`). A
    # trava só confia nela por algumas horas (flex_motor._VALIDADE_ORIGEM): a
    # resposta sem `origin` ou a plataforma fora do ar não a renovam.
    origem_lida_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Última conferência que trouxe resposta (a "validade" de ~1 h conta
    # daqui) e o erro da última que não trouxe (rede, 5xx) — nesse caso vale
    # a resposta anterior e a próxima rodada pergunta de novo.
    lido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Descoberta (ML): todos os ids da conta (ativos e pausados) — o anúncio
    # que o DaVinci não conhece entra no estado para ser desligado.
    descoberta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    descoberta_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    descoberta_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    descoberta_novos: Mapped[int | None] = mapped_column(Integer, nullable=True)
    descoberta_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FlexLocal(Base):
    """De onde o motoboy do Flex sai (Eduardo, 08/10/2026: "o motoboy vai
    sair de São Bernardo" e "não vai ser pra sempre fixo em São Bernardo, eu
    quero poder alterar"). Uma linha só (id = 1), editada na aba Flex:

    - `cidade`: a cidade da SAÍDA do Flex, como o Mercado Livre mostra na
      assinatura (`origin.city.name`). O motor só mexe na conta cuja saída
      do Flex é nessa cidade (sem diferença de acento/maiúscula);
    - `lote`: o lote do estoque de lá (`.sp` = São Bernardo). É o estoque que
      liga/desliga o Flex e para onde o pedido Flex vai.

    Sem linha vale São Bernardo do Campo / .sp (services/flex_local). Editada
    por pessoas: fica COM o gatilho do Histórico."""

    __tablename__ = "flex_local"
    __table_args__ = (
        CheckConstraint("id = 1", name="uma_linha"),
        CheckConstraint(_in("lote", FLEX_LOTES), name="lote"),
        CheckConstraint("length(btrim(cidade)) > 0", name="cidade"),
    )

    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, server_default=text("1")
    )
    cidade: Mapped[str] = mapped_column(Text, nullable=False)
    lote: Mapped[str] = mapped_column(Text, nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Quem trocou (sem FK, como o log: sobrevive ao usuário apagado).
    atualizado_por: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class FlexAjuste(Base):
    """As chaves do Flex que mandam o robô ESCREVER (Vinicius, 11/11/2026:
    "e se precisar tirar de onde tá e colocar onde nós conseguimos ver?").
    Uma linha só (id = 1), trocada na aba Flex por admin ou pelo gerente:

    - `modo`: desligado / observar / piloto / ativo (o `flex_modo` do .env);
    - `shopee_escrita`: o motor liga/desliga a Entrega Direta nos anúncios
      da Shopee (o `flex_shopee_escrita`);
    - `pedido_no_sp`: o robô de prioridade leva o pedido Flex para o lote do
      local de saída (o `flex_pedido_no_sp`, com a espera da NF junto);
    - `kits` (0475, 12/11/2026): o anúncio de kit entra no Flex (o `flex_kits`);
    - `contas` (0477, 12/11/2026): as contas em que o robô mexe (o `flex_contas`).

    Campo NULL = vale o .env (services/flex_config) — sem linha, nada muda.
    Editada por pessoas: fica COM o gatilho do Histórico."""

    __tablename__ = "flex_ajuste"
    __table_args__ = (
        CheckConstraint("id = 1", name="uma_linha"),
        CheckConstraint(_in("modo", FLEX_MODOS), name="modo"),
    )

    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, server_default=text("1")
    )
    modo: Mapped[str | None] = mapped_column(Text, nullable=True)
    shopee_escrita: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    pedido_no_sp: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 0475 (12/11/2026): kit entra no Flex (o `flex_kits`) — só com o kit .sp
    # cadastrado no Bling, que tem o estoque da peça mais escassa.
    kits: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 0477 (12/11/2026): integration_id das contas em que o robô mexe (o
    # `flex_contas`). Lista vazia = nenhuma conta; NULL = vale o .env.
    contas: Mapped[list[UUID] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )
    # 0481 (13/11/2026): o sistema aprova sozinho LIGAR o anúncio que passou
    # em todas as conferências (o `flex_aprovar_sozinho`); NULL = vale o .env.
    aprovar_sozinho: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Quem trocou (sem FK, como o log: sobrevive ao usuário apagado).
    atualizado_por: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class FlexEmergencia(Base):
    """Um clique no "Desligar tudo (emergência)". O pedido HTTP só tira as
    aprovações (na hora: nada volta a ligar) e põe o job na fila; o worker
    desliga e vai gravando o andamento em `resumo`, que a tela consulta.

    M-1112 (18/12/2026): também o trabalho do botão Flex de Estoque › Anúncios — `tag_id` (a
    tag ligada ou desligada; NULL = a emergência, todas) e `acao` (desligar | ligar). Com
    `tag_id`, o `escopo` são exatamente as contas da tag em Cadastros › Contas (fora da lista do
    Flex também)."""

    __tablename__ = "flex_emergencia"
    __table_args__ = (
        CheckConstraint(_in("status", FLEX_EMERGENCIA_STATUS), name="status"),
        CheckConstraint(_in("modo", FLEX_MODOS), name="modo"),
        CheckConstraint(_in("acao", FLEX_EMERGENCIA_ACOES), name="acao"),
        Index("ix_flex_emergencia_pedido_em", "pedido_em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    pedido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Quem pediu (sem FK, como o log: sobrevive ao usuário apagado).
    por: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # Contas da equipe de quem pediu (texto dos ids); NULL = todas as de
    # `flex_contas` (admin ou usuário sem equipe).
    escopo: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    modo: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    # Anúncios que tinham aprovação quando o botão foi apertado ([conta,
    # anúncio]): também são alvo, mesmo lidos desligados — a rodada pode
    # estar no meio de ligá-los.
    aprovados: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    resumo: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    tag_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="SET NULL"),
        nullable=True,
    )
    acao: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'desligar'"))


class FlexTagDesligada(Base):
    """M-1112 (18/12/2026): a tag de envio (linha de Cadastros › Tag de envio: .sp, .cd) com o
    Flex desligado no botão Flex de Estoque › Anúncios (ou pela emergência). Sem linha = ligada.
    Enquanto houver linha, a regra quer DESLIGADO em todas as contas com essa tag na coluna Flex de
    Cadastros › Contas e nada é ligado nelas. Entra no Histórico."""

    __tablename__ = "flex_tag_desligada"

    tag_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="CASCADE"),
        primary_key=True,
    )
    desligada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    desligada_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class FlexTagDesligou(Base):
    """M-1112: os anúncios que o botão Flex (ou a emergência) desligou, por tag. Ligar a tag de
    novo volta a ligar exatamente estes nas contas que o robô ainda não controla pelo saldo (as
    outras voltam pela regra). Escrita da máquina: fora do Histórico."""

    __tablename__ = "flex_tag_desligou"

    tag_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="CASCADE"),
        primary_key=True,
    )
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    desligado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FlexRoboNaoMexe(Base):
    """0595 (09/12/2026): anúncio em que o robô do Flex não liga nem desliga
    (pedido do dono, anúncio a anúncio). O robô continua lendo; uma pessoa
    ainda desliga pela tela. Tirar a linha = volta a seguir a regra."""

    __tablename__ = "flex_robo_nao_mexe"

    # Sem FK de propósito (ver a migration): a linha de conta apagada não faz nada.
    integration_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Quem pediu e por quê, em texto para a tela ("dono 09/12: airfryer sem lote").
    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FlexLog(Base):
    """Trilha do Flex: só inserção, uma linha por decisão/escrita."""

    __tablename__ = "flex_log"
    __table_args__ = (
        CheckConstraint(_in("plataforma", FLEX_PLATAFORMAS), name="plataforma"),
        CheckConstraint(_in("acao", FLEX_ACOES), name="acao"),
        CheckConstraint(_in("estado_antes", FLEX_DESEJADO), name="estado_antes"),
        CheckConstraint(_in("estado_depois", FLEX_DESEJADO), name="estado_depois"),
        CheckConstraint(_in("modo", FLEX_MODOS), name="modo"),
        CheckConstraint(_in("resultado", FLEX_RESULTADOS), name="resultado"),
        Index("ix_flex_log_anuncio", "integration_id", "external_id", "criado_em"),
        Index("ix_flex_log_criado_em", "criado_em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Sem FK de propósito: o log sobrevive à conta apagada.
    integration_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    external_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    plataforma: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Pedido do Bling (as ações `pedido_*`): sem FK, como a conta.
    bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    saldo_sp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    acao: Mapped[str] = mapped_column(Text, nullable=False)
    estado_antes: Mapped[str | None] = mapped_column(Text, nullable=True)
    estado_depois: Mapped[str | None] = mapped_column(Text, nullable=True)
    modo: Mapped[str] = mapped_column(Text, nullable=False)
    resultado: Mapped[str] = mapped_column(Text, nullable=False)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O porquê da decisão (`decidir`) ou da escrita, em texto para a tela.
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quem fez: a pessoa (aprovar, emergência, sincronizar pela tela). NULL =
    # o robô. Sem FK, como a conta: o log sobrevive ao usuário apagado.
    por: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class FlexTagConta(Base):
    """O que o robô faria em cada conta pela tag de envio dela (M-365, migration 0558): a foto da
    última rodada de observar (services/flex_tag_conta), refeita inteira a cada hora. A conferência
    (services/flex_conferencia) só lê a hora.
    `motivo`: por que o robô não mexeria na conta (NULL = mexeria)."""

    __tablename__ = "flex_tag_conta"

    store_info_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    tag: Mapped[str | None] = mapped_column(Text, nullable=True)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    ligaria: Mapped[int] = mapped_column(Integer, nullable=False)
    desligaria: Mapped[int] = mapped_column(Integer, nullable=False)
    # Anúncios que ainda não se sabe se estão com Flex: fora das duas contas acima.
    sem_leitura: Mapped[int] = mapped_column(Integer, nullable=False)
    calculado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FlexTagLeitura(Base):
    """O Flex, como a plataforma mostra, do anúncio de conta que o robô não move hoje (M-365): lido
    na rodada de observar, fora do que a tela e o vigia leem (`flex_anuncio_estado`). `observado`
    NULL = nunca deu para ler."""

    __tablename__ = "flex_tag_leitura"
    __table_args__ = (CheckConstraint(_in("observado", FLEX_OBSERVADO), name="observado"),)

    integration_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    observado: Mapped[str | None] = mapped_column(Text, nullable=True)
    reler_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
