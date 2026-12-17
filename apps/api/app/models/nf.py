from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class NfFaturador(Base, TimestampMixin):
    """Cadastro do FATURADOR (emissor da NF). Cada linha é um TIPO de faturador,
    e a lista é EXTENSÍVEL — o admin pode incluir um tipo novo manualmente e a
    regra dele é programada depois.

    Tipos iniciais (spec 25/07): bling avulso, bling avulso celular, bling
    exclusivo (0,1%), upseller 2%, upseller 1%, upseller 70%, upseller 100%.

    Como cada tipo emite:
    - `modo` = destino do fluxo: 'bling' (manda uma planilha p/ outro Bling) ou
      'upseller' (manda pro serviço Upseller).
    - `nf_cheia` = True emite pelo valor cheio do pedido (avulso); False usa
      `percentual` do valor (exclusivo 0,1% / upseller 2,1,70,100%).
    - `sku_fonte` = de onde vem o SKU: 'principal' (ou vazio) usa o SKU do
      produto no Bling principal; qualquer outro valor é o SKU LITERAL da NF
      ('a001' no bling avulso celular, 'e3'/'m200' nos upseller — lá o produto
      é casado pelo SKU e só existem os de embalagem/mala).
    - `nome_fonte` = 'produto' (nome do produto) ou 'embalagem' (nome fixo).
    - `ncm` = NCM default (4202.12.10 na maioria; 3923.21.10 nos upseller de
      mala 70/100). A Joana valida/corrige o NCM quando não bate.
    - `ads_power`/`usuario`/`senha_enc` = credenciais do destino (AdsPower da
      contabilidade). Senha guardada criptografada.
    """

    __tablename__ = "nf_faturador"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    # 'bling' | 'upseller' (destino do fluxo de emissão).
    modo: Mapped[str] = mapped_column(Text, nullable=False)
    # True = NF pelo valor cheio do pedido; False = usa percentual.
    nf_cheia: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    # Percentual do valor a emitir quando não é NF cheia (0.1 / 2 / 1 / 70 / 100).
    percentual: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    # 'principal'/vazio = SKU do produto do Bling principal; senão SKU literal.
    sku_fonte: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'produto' (nome do produto) | 'embalagem' (nome fixo).
    nome_fonte: Mapped[str | None] = mapped_column(Text, nullable=True)
    ncm: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migration 0226: de onde vem o NCM da nota. NULL/'padrao' = usa o `ncm`
    # fixo acima; 'importacao' = usa o NCM cadastrado no produto da tela
    # Importação (import_products.ncm), com o `ncm` fixo como RESERVA quando
    # o produto não tem NCM. (Cadastro — a regra de emissão é ligada depois.)
    # M-278 (02/12/2026): 'produto' = o NCM do produto no Estoque em cada
    # linha (produto_regras.ncm), o `ncm` fixo quando o produto não tem
    # (services/nf_ncm). Só ele muda a nota; 'importacao' segue sem efeito.
    # Texto sem trava no banco: o valor novo não precisou de migration.
    ncm_fonte: Mapped[str | None] = mapped_column(Text, nullable=True)
    ads_power: Mapped[str | None] = mapped_column(Text, nullable=True)
    usuario: Mapped[str | None] = mapped_column(Text, nullable=True)
    senha_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migration 0226: True = a nota deste faturador leva o número da DUIMP
    # cadastrado na Importação do produto (campo sim/não, igual `nf_cheia`).
    # (Cadastro — a regra de emissão é ligada depois.)
    observacao_duimp: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class NfCatalogoMala(Base, TimestampMixin):
    """Catálogo de valor CHEIO da NF de MALA (aba `catalogo mala` do xlsx). A NF
    cheia de mala NÃO usa o valor de VENDA — usa um valor fixo por (modelo,
    tamanho), casado com o NCM 4202.12.10.

    - `modelo` = rótulo do catálogo (abs / pp / pp ziper duplo + roda / me1 /
      me2 / …). É o nome do modelo tal como está na planilha. O resolver casa
      automático: a família da mala (M1..M6 → abs, P1..P6 → pp, ME1 → me1,
      ME2 → me2) vem do NOME do produto, então o SKU do pedido resolve o modelo
      sem vínculo manual.
    - `tamanho` = tamanho (ou faixa) do catálogo. Pode ser um único ('20') ou uma
      FAIXA com segmentos separados por ponto ('08.10' = 8 e 10). NULL nos itens
      sem tamanho (acessórios: toy, encosto, mochila, kits).
    - `valor` = valor cheio da NF pra essa (modelo, tamanho).
    - `ncm` = NCM da NF (default 4202.12.10).
    """

    __tablename__ = "nf_catalogo_mala"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    modelo: Mapped[str] = mapped_column(Text, nullable=False)
    tamanho: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ncm: Mapped[str | None] = mapped_column(
        Text, nullable=True, server_default=text("'4202.12.10'")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class NfEtiqueta(Base, TimestampMixin):
    """Cadastro da ETIQUETA (onde a NF já emitida é inserida na plataforma p/
    liberar a etiqueta). Excel aba NF R14–R22: `plataforma | regra etiqueta`.
    Lista EXTENSÍVEL.

    Regras (spec 25/07):
    - `plataforma` = amazon / ml / shopee / tiktok / magalu / temu / shein /
      aliexpress / …
    - `modo` = 'amazon' (insere a NF no site da Amazon, agenda e libera a
      etiqueta — usa AdsPower) ou 'upseller' (insere tudo pelo Upseller e
      imprime a etiqueta por lá). Só a Amazon foge do upseller. NULL =
      plataforma ainda sem regra (temu/shein/aliexpress).
    - `ads_power` = perfil AdsPower (usado no modo amazon).
    """

    __tablename__ = "nf_etiqueta"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    # 'amazon' | 'upseller' | NULL (sem regra ainda).
    modo: Mapped[str | None] = mapped_column(Text, nullable=True)
    ads_power: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class NfFaturamento(Base, TimestampMixin):
    """Status por ETAPA de um pedido no fluxo de NF automática (faturamento →
    etiqueta → impressão). Uma linha por pedido; a AUTOMAÇÃO (fases seguintes)
    grava/atualiza os status aqui. O painel (aba NF R37–R39) LÊ isso via LEFT
    JOIN com os pedidos do Bling — pedido sem linha aqui aparece 'pendente'.

    Cada `status_*` é um texto curto ('ok' | 'erro' | 'pendente' | ...) e o
    `erro_*` guarda a mensagem quando a etapa falhou (ex. "Erro de impressão").
    """

    __tablename__ = "nf_faturamento"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Número do pedido no Bling (chave de casamento com bling_orders.numero).
    pedido_bling: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status_faturamento: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro_faturamento: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_etiqueta: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro_etiqueta: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_impressao: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro_impressao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-1009 (Prévia 177, migração 0688): o último recado da nota escrito no pedido ("Sem estoque
    # — saldo negativo: …", "restrição"), o mesmo das Observações do Bling, e quando. Gravado por
    # `nf_auto_enfileirar.gravar_recado` sem mexer no `updated_at` nem nos status.
    recado: Mapped[str | None] = mapped_column(Text, nullable=True)
    recado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NfNota(Base, TimestampMixin):
    """A NF-e EMITIDA, lida do XML autorizado pela SEFAZ.

    O robô da nuvem baixa o XML de cada nota que sai (Upseller/Bling) e o
    coletor sobe pra cá. Guarda o que a nota tem de fato — número, chave,
    valor, emitente, protocolo — e o XML assinado inteiro (o arquivo é a
    prova fiscal; guardar só os campos perderia a assinatura).

    Chave natural = `chave` (os 44 dígitos), então subir o mesmo XML duas
    vezes atualiza a mesma linha em vez de duplicar.

    `pedido_bling` é NULO enquanto a nota não casa com um pedido: o XML traz
    em `<xPed>` o número INTERNO do Upseller (ex. "UP2NYY224934"), que não é
    o número do pedido no Bling — o casamento vai pelo CPF/CNPJ do
    destinatário + nome + data (mesma técnica das etiquetas em lote).
    """

    __tablename__ = "nf_nota"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Chave de acesso da NF-e (44 dígitos) — identidade da nota.
    chave: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    # Número do pedido no Bling (casa com bling_orders.numero). NULL = ainda
    # não casou; o coletor re-tenta o casamento nas passadas seguintes.
    pedido_bling: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    numero: Mapped[str] = mapped_column(Text, nullable=False)
    serie: Mapped[str | None] = mapped_column(Text, nullable=True)
    emitente_cnpj: Mapped[str | None] = mapped_column(Text, nullable=True)
    emitente_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    # CPF/CNPJ do destinatário, só dígitos — é por ele que a nota acha o pedido.
    destinatario_doc: Mapped[str | None] = mapped_column(Text, nullable=True)
    destinatario_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Valor total da nota (vNF). NÃO é o total do pedido: no faturador
    # percentual a nota sai por uma fração do pedido.
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    data_emissao: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Protocolo de autorização da SEFAZ (nProt) + cStat/xMotivo. cStat '100' =
    # autorizada; sem protocolo = nota ainda não transmitida.
    protocolo: Mapped[str | None] = mapped_column(Text, nullable=True)
    situacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    situacao_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # <xPed> do 1º item = número do pedido no Upseller (não serve pro Bling).
    upseller_pedido: Mapped[str | None] = mapped_column(Text, nullable=True)
    xml: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class NfCommand(Base, TimestampMixin):
    """OUTBOX da importação da planilha avulsa (Fase 3a-4). Um comando =
    UM faturador com o subconjunto de pedidos daquela loja/AdsPower + o CSV
    CONGELADO no momento do enfileiramento (imune a drift dos dados).

    O executor LOCAL (marionete/AdsPower, fora deste repo) faz poll de
    `POST /nf-cadastro/agent/lease` (X-Agent-Token), abre o AdsPower do
    faturador, loga no Bling destino, importa a planilha como VENDA AVULSA e
    reporta em `POST /nf-cadastro/agent/commands/{id}/result`. O login
    (ads_power/usuario/senha descriptografada) é entregue no LEASE, nunca
    persistido no comando.

    - `numeros` = pedidos do Bling cobertos por este comando (JSONB).
    - `planilha` = CSV congelado (bytea) — o arquivo que o executor sobe.
    - `status` = pending → claimed → done | failed.
    - A cada done/failed a etapa `status_faturamento` de cada pedido em
      `nf_faturamento` é atualizada (ok / erro).
    """

    __tablename__ = "nf_command"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    faturador_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_faturador.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'import_avulsa'")
    )
    numeros: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    planilha: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nome_arquivo: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    source: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'manual'")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # AdsPower do comando (etiqueta ML: perfil do cadastro Etiqueta, NÃO do
    # faturador). None → o lease cai no ads_power do faturador (fluxo antigo).
    ads_power: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Pedido que alguém mandou na mão pelo "Enfileirar" do painel. Passa na
    # frente da fila em todas as etapas (os elos encadeados herdam) e a
    # etiqueta dele sai no loop contínuo do robô, sem esperar o passe horário.
    urgente: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class NfImpressao(Base, TimestampMixin):
    """Cadastro da IMPRESSÃO (como a etiqueta é impressa depois que a NF foi
    emitida + inserida na plataforma). Excel aba NF R26–R29:
    `tipo | regra impressao | visualização | etiqueta | declaração | nota`.
    Lista EXTENSÍVEL. Nota: uma loja pode ter 2 faturadores/impressões.

    3 tipos iniciais (spec 25/07):
    - `agencia`: pega etiqueta + declaração no upseller → Controle de Estoque
      (usa_etiqueta + usa_declaracao). Na declaração, a tabela
      "IDENTIFICAÇÃO DOS BENS" é REESCRITA com os itens atuais do pedido no
      Bling (06/11/2026: SKU, descrição/variação do item do pedido, QTD e
      Total) — na subida da etiqueta e de novo na impressão, se o pedido
      mudou depois (`services/nf_etiqueta_declaracao.py`). O resto da
      declaração fica como veio.
    - `correios`: pega etiqueta + NF no upseller (Correios não aceita
      declaração, só NF) → usa_etiqueta + usa_nota. Usado pelo Mercado Livre.
    - `proprio`: faz a etiqueta no Melhor Envio (só a Amazon), confere o valor
      vs frete projetado (Tabela de Preços → Contas) → usa_etiqueta + usa_nota.

    `visualizacao` = regra de tratamento ao imprimir (remetente=destinatário,
    apaga número/cód. barras/chave da NF, apaga nome do marketplace).
    """

    __tablename__ = "nf_impressao"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    visualizacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    usa_etiqueta: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    usa_declaracao: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    usa_nota: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class NfEtiquetaArquivo(Base, TimestampMixin):
    """Etiqueta (já TRANSFORMADA pela regra de visualização — remetente =
    destinatário, sem número/cód. barras/chave da NF, sem nome do marketplace)
    guardada por pedido, pronta pra impressão em Controle de Estoque → Pedidos.

    A DECLARAÇÃO DE CONTEÚDO (06/11/2026) e o rodapé de picking da Shopee
    (09/11/2026: o transform apaga o do Upseller e `nf_etiqueta_picking`
    redesenha com o SKU/quantidade do pedido no Bling) já saem da subida com
    os itens do Bling; a impressão realinha a CÓPIA impressa com os itens
    atuais (troca depois da subida) sem regravar este blob.

    O blob fica no próprio banco (bytea), servido por endpoint autenticado por
    cookie — mesmo desenho de `logistica_status_anexo`. Chaveada por
    `pedido_bling` (igual `nf_faturamento`): uma etiqueta por pedido, a etapa de
    transformação regrava (upsert) quando reprocessa.
    """

    __tablename__ = "nf_etiqueta_arquivo"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Número do pedido no Bling (chave de casamento com bling_orders.numero).
    pedido_bling: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # DANFE do Bling (fluxo correios/ML): a NF vem do Bling via "Gerar PDF
    # DANFE", capturada pela marionete e gravada aqui. Quando presente, o botão
    # "Imprimir Etiqueta" serve etiqueta + NF juntadas (correios não aceita
    # declaração). NULL = fluxo agência (só etiqueta).
    nf_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nf_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # DANFE da NF de 100% (produto) que vai DENTRO DA CAIXA (28/09/2026): os
    # Correios seguem com a de 1% (`nf_pdf`, viaja com a etiqueta) e passam a
    # levar também esta. Imprime DEPOIS da de 1%; a tela avisa qual é a da
    # caixa (o aviso não sai no papel). NULL = pedido sem a segunda nota.
    nf_caixa_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nf_caixa_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Quando a etiqueta saiu da impressora pela PRIMEIRA vez (a reimpressão não
    # sobrescreve). NULL = nunca impressa. É o sinal que o Controle de Estoque
    # usa pra marcar "Impressa" e evitar duplicidade na impressão em lote.
    impressa_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Código de rastreio IMPRESSO na etiqueta que o DaVinci não tinha em outro
    # lugar (01/12/2026, migration 0541): Anjun da Temu sem API (`AJ` + 15) e
    # Shein (`GC` + 16), lido do PDF CRU na subida
    # (`services/nf_etiqueta_codigo`). A câmera da bancada abre o pedido por
    # ele. NULL = etiqueta sem um desses códigos (ou com dois diferentes).
    rastreio_impresso: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
