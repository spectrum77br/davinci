"""Atendimento unificado: a caixa de conversas de todas as lojas (25/09/2026).

Eduardo quer "o Duoke nosso": Shopee, Mercado Livre, TikTok e Amazon numa
fila só, com a IA deixando a resposta pronta e a pessoa conferindo. Plano em
`docs/atendimento-unificado.md`.

Por que tabelas PRÓPRIAS e não `dm_conversas`/`dm_mensagens`: o robô do
Instagram varre aquelas tabelas e responde sozinho. Conversa de marketplace
lá dentro seria respondida por um robô que não conhece pedido, prazo nem as
regras de cada loja. O Instagram aparece na tela por um adaptador SÓ LEITURA
sobre as tabelas dele (`services/atendimento/instagram.py`).

Dez tabelas:

  `atendimento_canais`     — uma por (integração × canal). Guarda o MODO da
                             loja (observar/humano/copiloto/auto), a saúde da
                             leitura e o cursor da consulta periódica.
  `atendimento_conversas`  — uma por conversa na plataforma. Os campos
                             `ultima_*`, `aguardando_resposta` e
                             `prazo_resposta_em` são DERIVADOS das mensagens
                             (`services/atendimento/gravar.recalcular`) para a
                             lista ordenar e filtrar sem varrer mensagem.
  `atendimento_mensagens`  — entrada imutável E saída na mesma linha, no
                             vocabulário de `dm_mensagens`/`chamado_mensagem`.
  `atendimento_rascunhos`  — o que a IA sugeriu, com o porquê e o custo.
  `atendimento_avaliacoes` — o que a pessoa FEZ com a sugestão (enviou igual,
                             editou, descartou, escreveu do zero). É o
                             material do aprendizado: resposta aprovada por
                             pessoa vira exemplo.
  `atendimento_regras`     — o manual "QUANDO → FAÇA" da IA. Só muda por
                             pessoa; a IA nunca escreve as próprias regras.
  `atendimento_modelos`    — respostas prontas (macros) da tela, para todos ou de uma equipe.

Parte 2 (28/09/2026):

  `atendimento_categorias`       — a lista oficial de ASSUNTOS (o manual base
                                   importado), com a descrição que a IA usa
                                   para classificar. Vazia = vale a lista de
                                   `constantes.CATEGORIAS`.
  `atendimento_pedidos_comprador` — índice (loja × pedido → comprador) para o
                                   cartão "Cliente": a Shopee não filtra
                                   pedido por comprador, então o DaVinci
                                   anota cada pedido que já vê passar.
  `atendimento_avaliacoes_loja`  — as avaliações que o comprador deixou na
                                   loja (Shopee `get_comment`), casadas com ele
                                   pelo pedido e pelo usuário. Desde a 0358
                                   (02/10/2026) também a opinião do produto
                                   do ML, a mídia, a resposta e a PENDÊNCIA
                                   (avaliações no atendimento, RF8).

Duas travas vivem NO BANCO, não na aplicação, pelo mesmo motivo do
`uq_dm_resposta_em_voo`: dois workers (ou duas abas) podem tentar, só um grava.

  `uq_atendimento_envio_em_voo`      — uma resposta `enviando` por conversa.
  `uq_atendimento_rascunho_pendente` — um rascunho `pendente` por conversa.

`autor` × `origem`: autor é QUEM escreveu na plataforma (cliente, loja,
sistema, mediador; `equipe` na nota interna); origem é POR ONDE saiu
(pelo DaVinci por pessoa, pela IA, ou fora do DaVinci — Duoke, Seller
Center, celular). É a origem `externo` que diz
"alguém já respondeu por fora, cale-se", e é ela que aposenta o rascunho.

Etiqueta = status atual (01/10/2026, migration 0353): a conversa ganha
`etiqueta` (+ desde, manual, secundárias, automática) e duas tabelas —

  `atendimento_etiquetas_historico` — uma linha por mudança de etiqueta (a
                                      linha do tempo), sistema ou pessoa.
  `atendimento_reclamacoes`         — reclamação/mediação/devolução da
                                      PLATAFORMA (ML, Shopee, TikTok), só
                                      leitura, ligada à conversa do pedido.

Carrinho e redes (02/10/2026, migration 0362): o canal ganha a origem
EXTERNA (`externo_ref`, `rede_social_id`) e entram três tabelas —

  `atendimento_carrinhos`   — o carrinho abandonado do lojista nos sites
                              (Charlots, Uranyx), por episódio, até o desfecho
                              (recuperado / não recuperado / resolvido).
  `atendimento_publicacoes` — a mídia do Instagram/Facebook (própria ou a que
                              marcou a marca) por trás das conversas de
                              comentário: o cartão "Detalhes da publicação".
  `atendimento_comentarios` — cada comentário lido, ligado à conversa da
                              pessoa naquela publicação.

Mensagens automáticas (05/10/2026, migration 0366 — docs/atendimento-automacoes.md):
o DaVinci recria as automações que o Duoke manda hoje, começando em MODO
SECO (registra o que mandaria e compara com o Duoke; nada sai) —

  `atendimento_automacao_regras`    — automação × loja: o modo (desligado,
                                      simular, enviar), o texto em partes, o
                                      atraso, o horário e as condições.
  `atendimento_automacao_registros` — uma linha por alvo × automação (pedido,
                                      conversa, comprador ou mensagem): quando
                                      sairia, o que o motor decidiu e por quê,
                                      e o que o Duoke fez. Sem texto nenhum.

Troca de produto (07/10/2026, migration 0379 — item 4, fase 4c):

  `atendimento_trocas` — uma linha por troca de item no pedido em
                         "Aguardando Cancelamento" por falta de estoque: o
                         antes e o depois, o aceite do cliente (a prova) e
                         cada passo no Bling (`passos`). Não é atômica: o
                         `estado` diz onde parou e o `retomar` segue dali.

Agente de atendimento (20/10/2026, migration 0420 — o Claude Haiku com
ferramentas SÓ DE LEITURA no lugar da IA de uma chamada, canal por canal):
o canal ganha `agente` (o botão "Agente (Claude)", só admin),
`auto_orientacao` (os assuntos de orientação que podem sair sozinhos) e
`auto_agente` (os outros assuntos em que o agente pode sair sozinho), e
entram quatro tabelas —

  `atendimento_fatos`         — fatos da loja com ESCOPO (global, plataforma,
                                loja, anúncio, produto, SKU ou marca), que o
                                agente cita como `fato:<id>`. Só vale o ATIVO,
                                e ativo exige aprovação (quem e quando).
  `atendimento_pares`         — pergunta × resposta da equipe, já mascaradas e
                                generalizadas: exemplos de TOM, nunca fato.
  `atendimento_agente_replay` — o replay noturno (sombra): o que o agente
                                teria feito em cada gatilho do dia, mascarado.
                                Nunca vira rascunho nem envio.
  `atendimento_site_produtos` — o instantâneo das páginas de PRODUTO dos sites
                                da marca (Uranyx, Charlots), 3ª fonte do
                                `ver_anuncio` (depois do anúncio e do cadastro).

Os valores válidos das colunas de estado estão em
`services/atendimento/constantes.py` — um lugar só, lido pelo model, pelo
sync, pela IA e pela tela.
"""

from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Date, DateTime, Time

from app.models.base import Base, TimestampMixin
from app.services.atendimento.busca_texto import tsv_de


class AtendimentoCanal(Base, TimestampMixin):
    """Uma caixa de entrada: (integração × canal).

    O ML tem DOIS canais por conta (pergunta pré-venda e mensagem pós-venda),
    com prazo, limite de caracteres e API diferentes — por isso o canal é
    linha própria e o modo é por canal, não por loja.

    Temu e AliExpress (30/09/2026) não têm API de chat: a loja é lida pelo
    robô do Mac mini (um perfil do AdsPower por loja) e o canal é
    (`robo_perfil_id` × canal), SEM integração. O cron do sync nunca o vê
    (junta com `integrations`); quem o escreve é `services/atendimento/robo.py`.

    Sites e redes (02/10/2026, migration 0362) também não têm integração nem
    robô: o canal EXTERNO é identificado por `externo_ref` ("site:charlots",
    "rede:instagram:<ig_user_id>", "rede:facebook:<page_id>") — ver
    `services/atendimento/canais_externos.py`. O cron do sync também nunca o
    vê; quem o escreve é o leitor de cada um (`carrinhos.py`, `redes.py`).
    """

    __tablename__ = "atendimento_canais"
    __table_args__ = (
        UniqueConstraint("integration_id", "canal"),
        # Um canal por perfil do AdsPower (loja lida pelo robô do Mac mini).
        UniqueConstraint("robo_perfil_id"),
        # Um canal por (origem externa, caixa): o site pode ganhar outra caixa
        # (o SAC) com a mesma referência.
        UniqueConstraint("externo_ref", "canal"),
        # Todo canal tem por onde ler: a integração (API da loja), o robô OU
        # a origem externa (site, rede social).
        CheckConstraint(
            "integration_id IS NOT NULL OR robo_perfil_id IS NOT NULL"
            " OR externo_ref IS NOT NULL",
            name="tem_origem",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # CASCADE: canal sem integração não tem como ler nem enviar. A conversa,
    # essa sim, sobrevive (SET NULL lá embaixo) — histórico não se apaga.
    # NULL só nas lojas do ROBÔ (Temu/AliExpress, migration 0347): elas não
    # têm integração, e criar uma poria a loja na mira de todo worker que
    # percorre `integrations` (factory → TemuClient sem credencial).
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=True,
    )
    # O perfil do AdsPower (`user_id` da API local dele) que o robô mantém
    # aberto no chat da loja. É a identidade da loja do robô: o nome da loja e
    # o último sinal ficam em `cursor["robo"]` (services/atendimento/robo.py).
    robo_perfil_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # A origem EXTERNA (0362): "site:<site>" | "rede:<plataforma>:<id da conta
    # na rede>". O nome que a tela mostra fica em `cursor["externo"]["nome"]`.
    externo_ref: Mapped[str | None] = mapped_column(String(191), nullable=True)
    # A conta do cadastro Redes Sociais por trás do canal de rede (0362): é
    # por ela que a barra de lojas junta o Direct (`dm_conversas.
    # rede_social_id`) e os comentários da MESMA conta numa linha só. SET
    # NULL: apagar a conta do cadastro não apaga a caixa nem o histórico.
    rede_social_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("redes_sociais.id", ondelete="SET NULL"),
        nullable=True,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    canal: Mapped[str] = mapped_column(String(16), nullable=False)
    # Toda loja nasce em `observar` (só lê). Enquanto o Duoke estiver ligado,
    # é ele quem responde; o DaVinci assume loja por loja, por decisão de
    # pessoa na tela — nunca por deploy.
    modo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="observar", server_default=text("'observar'")
    )
    # novo | ok | sem_escopo | erro | desligado. `sem_escopo` é o 401/403 de
    # permissão (TikTok sem `seller.customer_service`, ML Poofy): não adianta
    # insistir a cada 2 minutos.
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="novo", server_default=text("'novo'")
    )
    # Onde a consulta parou (formato de cada plataforma). Só o adaptador lê.
    cursor: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Migração de leitura por escopo (comprador/afiliado). Separado do cursor:
    # o sync pode substituí-lo, mas não pode apagar a autoridade de leitura.
    notificacoes_migracao: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # O número que a PLATAFORMA diz ter de não lidas — o termômetro de que a
    # leitura está completa, comparado com o que temos aqui.
    nao_lidas_plataforma: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ultimo_ok_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_erro_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Mensagem de operação (código/HTTP), nunca texto de comprador.
    ultimo_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Categorias liberadas para envio automático NESTE canal (modo `auto`).
    # Vazia = nada sai sozinho, mesmo com o modo ligado.
    auto_categorias: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # O AGENTE (Claude) responde neste canal no lugar da IA de uma chamada
    # (20/10/2026, decisão 2 do dono): o botão "Agente (Claude)" da tela de
    # canais, só admin. Vale com a chave Claude e o interruptor geral
    # (`agente_config.agente_ligado`); sem chave, o canal segue no legado.
    agente: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Os assuntos de ORIENTAÇÃO (`constantes.ASSUNTOS_ORIENTACAO`) que o
    # rascunho do agente pode mandar sozinho neste canal — um a um, com o
    # clique do dono depois do replay. Vazia = todos vão para pessoa. Os
    # assuntos legados continuam em `auto_categorias`.
    auto_orientacao: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Os OUTROS assuntos (de `auto_categorias`) em que o rascunho do AGENTE
    # pode sair sozinho (decisão 8 da spec, revisão de 20/10/2026): o dono
    # marca depois do eval, só onde o agente empatou ou ganhou do legado.
    # Vazia = nesses assuntos o agente não sai sozinho (o legado segue pelo
    # `auto_categorias`, como sempre).
    auto_agente: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Comentários do INSTAGRAM (28/10/2026, migration 0436): responder sozinho,
    # em público, quem pede a continuação do Reels em série, com o horário do
    # próximo episódio (`services/atendimento/redes_continuacao.py`). Libera SÓ
    # essa resposta — o modo do canal segue valendo para o resto. NULL =
    # desligado; preenchido = desde quando (comentário anterior não entra).
    auto_continuacao_desde: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AtendimentoConversa(Base, TimestampMixin):
    __tablename__ = "atendimento_conversas"
    __table_args__ = (UniqueConstraint("integration_id", "canal", "externo_id"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # SET NULL (não CASCADE) nos dois: desligar uma loja não apaga o que o
    # cliente escreveu — por isso plataforma/canal/conta ficam em SNAPSHOT.
    canal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_canais.id", ondelete="SET NULL"),
        nullable=True,
    )
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    canal: Mapped[str] = mapped_column(String(16), nullable=False)
    # Nome da integração no momento em que a conversa entrou.
    conta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Id da conversa NA PLATAFORMA: conversation_id da Shopee, pack/pergunta
    # do ML, thread do e-mail da Amazon. Mesmo tamanho do `mid` de
    # `dm_mensagens`: cabe o Message-ID de e-mail, o maior dos quatro.
    externo_id: Mapped[str] = mapped_column(String(191), nullable=False)
    comprador_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    comprador_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Foto do comprador: SÓ a URL que a própria API de chat entrega (Shopee
    # `to_avatar`, participante da TikTok). ML e Amazon não têm — a tela
    # mostra as iniciais. Endereço da imagem, nunca o arquivo (28/09/2026,
    # "a pessoa que enviou a mensagem" igual ao Duoke).
    comprador_avatar: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O elo com o resto do DaVinci (Bling, logística, chamados, devoluções).
    pedido_marketplace: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    anuncio_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    anuncio_titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ── Derivados das mensagens (gravar.recalcular) ─────────────────────
    ultima_mensagem_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # Uma linha, até 160 caracteres: é o que a lista mostra.
    ultima_mensagem_resumo: Mapped[str | None] = mapped_column(Text, nullable=True)
    ultima_autor: Mapped[str | None] = mapped_column(String(16), nullable=True)
    ultima_do_cliente_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultima_da_loja_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # A última mensagem da LOJA de qualquer tipo — até a automática (o robô e
    # as campanhas do Duoke, o cartão da Shopee), menos a que falhou e a nota
    # interna (migration 0396, 14/10/2026). É o lado da loja do "Falta
    # responder" igual ao Duoke (`services/atendimento/pendente.py`); a fila
    # de verdade (`aguardando_resposta`) continua pela `ultima_da_loja_em`.
    ultima_loja_qualquer_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # O cliente falou por último e ninguém respondeu (nem por fora).
    aguardando_resposta: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"), index=True
    )
    # Relógio do SLA de cada plataforma (ML pergunta 1 h, Amazon 24 h...).
    # É a coluna do filtro "vencendo" e do alerta de prazo no sino (M-20).
    prazo_resposta_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # Não lidas segundo a PLATAFORMA. O DaVinci só marca como lido quando a
    # pessoa que mexe ABRE a conversa de uma loja em que ele responde
    # (14/10/2026, services/atendimento/lida.py) — e só zera isto depois que
    # a plataforma aceitou.
    nao_lidas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # "VISTO NO DAVINCI" (migration 0399, 15/10/2026): até onde uma PESSOA
    # que mexe na caixa VIU a conversa na tela do DaVinci — gravado quando
    # ela abre (1,5 s aberta com a aba visível, em qualquer modo de loja) e,
    # com ela aberta, a cada mensagem nova (POST /visto ou /lida,
    # `services/atendimento/lida.py`). No relógio do DaVinci: a CHEGADA
    # (`created_at`) da mensagem mais nova que a tela mostrava. Como no
    # Duoke, abrir zera o número da conversa: o número da Caixa conta só a
    # mensagem do cliente que chegou depois dele
    # (`services/atendimento/pendente.py`). Nunca vai à plataforma; NULL =
    # ninguém abriu ainda.
    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Corte comprovado e exceções não lidas da migração. Colunas próprias:
    # um sync com `dados` antigo não pode sobrescrever o snapshot importado.
    notificacoes_corte_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notificacoes_iniciais: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Epoch própria: leituras anteriores à migração não apagam os IDs que
    # a fonte comprova como não lidos. /visto avança este marco e o legado.
    notificacoes_visto_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # aberta | respondida | fechada | bloqueada
    situacao: Mapped[str] = mapped_column(
        String(16), nullable=False, default="aberta", server_default=text("'aberta'")
    )
    # Por que a plataforma não deixa responder (ML pós-venda bloqueada,
    # mediação aberta...). Texto de operação, sem dado pessoal.
    bloqueio_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Janela de envio da plataforma, quando ela existe.
    pode_enviar_ate: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # "Não é necessária resposta" (o "obrigado" da Amazon): tira da fila sem
    # fingir que alguém respondeu.
    sem_resposta_necessaria: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # ── As horas do "Não precisa de resposta" da PESSOA (migration 0487) ──
    # Moravam em `dados` até 16/11/2026: a releitura do sync (o ML relendo o
    # pack, a Magalu) segurava um retrato velho da conversa e regravava
    # `dados` inteiro, apagando o que o PATCH tinha gravado no meio. Coluna
    # própria só muda quando alguém a escreve. Quem grava: `gravar`.
    # O corte: até onde a tela mostrava no "Não precisa"/"Fechar"; vira o
    # `visto_em` quando a fala nova reabre (`gravar._aplicar_processado_ate`).
    processado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A hora do clique "Não precisa" (relógio do banco): conta como resposta
    # no tempo de resposta das Métricas. O "Precisa de resposta" apaga.
    sem_resposta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A hora do "Precisa de resposta" (o desfazer, relógio do banco): a IA não
    # remarca sozinha o turno que a pessoa desfez (`sem_demanda.desfeito_pela_pessoa`).
    precisa_resposta_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    atribuido_a: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Desliga a IA NESTA conversa (a pessoa assumiu, ou o assunto é delicado).
    ia_pausada: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Sobras de cada plataforma que a tela ou o adaptador querem guardar.
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # ── Etiqueta = status atual (RF1, migration 0353) ────────────────────
    # Quem grava é `services/atendimento/etiqueta` (recalcular_etiqueta e a
    # troca à mão) — NUNCA direto: a função aplica a prioridade e escreve o
    # histórico. Valores em `constantes.ETIQUETAS`. NULL = ainda não calculada.
    etiqueta: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    etiqueta_desde: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Um atendente trocou à mão. Vale até o PRÓXIMO acontecimento automático:
    # quando a etiqueta que o motor calcula (`etiqueta_automatica`) mudar.
    etiqueta_manual: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # As outras etiquetas abertas ao mesmo tempo, da mais urgente para a
    # menos (o indicador pequeno da lista). Nunca traz a de base
    # (pré/pós-venda) nem a própria `etiqueta`.
    etiquetas_secundarias: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # O que o MOTOR calculou da última vez, valendo ou não. Com a troca à
    # mão ligada, é por ela que se sabe se "aconteceu algo" desde a troca.
    etiqueta_automatica: Mapped[str | None] = mapped_column(String(24), nullable=True)


class AtendimentoEtiquetaHistorico(Base):
    """Uma mudança de etiqueta da conversa — o que a linha do tempo mostra.

    "Etiqueta mudou de Pós-venda para Reclamação". Escrita só por
    `services/atendimento/etiqueta`. `por_user_id` NULL = sistema (o motor);
    preenchido = troca à mão. A primeira classificação da conversa (de NULL
    para alguma) não vira linha: não é mudança.
    """

    __tablename__ = "atendimento_etiquetas_historico"
    __table_args__ = (
        # A linha do tempo de UMA conversa, em ordem.
        Index("ix_atendimento_etiquetas_historico_conversa_id_em", "conversa_id", "em"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Nome à mão: pela convenção passaria dos 63 caracteres do Postgres.
    conversa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_conversas.id",
            ondelete="CASCADE",
            name="fk_atendimento_etiquetas_historico_conversa",
        ),
        nullable=False,
    )
    de: Mapped[str | None] = mapped_column(String(24), nullable=True)
    para: Mapped[str] = mapped_column(String(24), nullable=False)
    # O acontecimento ("Reclamação 5582543195 aberta no ML", "Trocada à mão").
    # Texto de operação, sem dado pessoal.
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    por_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AtendimentoReclamacao(Base, TimestampMixin):
    """Reclamação, mediação ou devolução da PLATAFORMA (ML, Shopee, TikTok).

    O espelho do que a plataforma diz (RF2): lido por
    `services/atendimento/reclamacoes.py` (ML, claims) e
    `reclamacoes_devolucoes.py` (devoluções/disputas de Shopee e TikTok que a
    Logística já lê). SÓ LEITURA na plataforma: nenhuma ação sai daqui.

    ABERTA = `encerrada_em IS NULL`. O `status` é o da plataforma, cru — cada
    uma tem o seu vocabulário —, e é o que a tela mostra. A etiqueta da
    conversa (Reclamação/Devolução) sai daqui por `etiqueta_fatos`, casando
    por `conversa_id` OU por (plataforma, `pedido_marketplace`).
    """

    __tablename__ = "atendimento_reclamacoes"
    __table_args__ = (
        # Idempotência da leitura: a mesma reclamação volta em toda rodada.
        UniqueConstraint("plataforma", "externo_id"),
        # "Abertas, por prazo" — a fila da reclamação vencendo.
        Index("ix_atendimento_reclamacoes_status_prazo_em", "status", "prazo_em"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # A conta da loja. SET NULL: desligar a loja não apaga a reclamação.
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    # A conversa a que ela foi ligada (a do pedido, ou a conversa
    # `canal = 'reclamacao'` criada para ela). SET NULL: a conversa some, a
    # reclamação fica.
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    # Id NA PLATAFORMA (claim_id do ML, return_sn da Shopee, return_id do TikTok).
    externo_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # reclamacao | mediacao | devolucao (constantes.TIPOS_RECLAMACAO)
    tipo: Mapped[str] = mapped_column(String(16), nullable=False)
    # Status da plataforma, cru (ML `opened`/`closed`, Shopee `REQUESTED`,
    # TikTok `RETURN_OR_REFUND_REQUEST_PENDING`...).
    status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Motivo da plataforma (código/descrição do motivo), nunca texto do comprador.
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O elo com a conversa e o resto do DaVinci (mesmo tamanho da conversa).
    pedido_marketplace: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    # Até quando a LOJA tem de agir (o prazo que a plataforma dá). Relógio da
    # plataforma.
    prazo_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    aberta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    encerrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # O resto do que a plataforma devolve (etapa, resolução, devolução física,
    # quem precisa agir) — material da tela e de depuração.
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # M-822 (migration 0631): quando a linha virou chamado na tela Chamados
    # (services/chamados_atendimento.py, chave CHAMADOS_ATENDIMENTO_ATIVA). Uma vez
    # só: chamado excluído não volta.
    chamado_aberto_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AtendimentoMensagem(Base, TimestampMixin):
    __tablename__ = "atendimento_mensagens"
    __table_args__ = (
        # Idempotência do sync NO BANCO: a mesma mensagem volta em toda
        # rodada de consulta. Nullable de propósito — a nossa resposta só
        # ganha id da plataforma depois de enviada, e o Postgres deixa vários
        # NULL conviverem no índice único.
        UniqueConstraint("conversa_id", "externo_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    conversa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    externo_id: Mapped[str | None] = mapped_column(String(191), nullable=True)
    # cliente | loja | sistema | mediador | equipe — QUEM escreveu.
    # `mediador` (0353): a plataforma falando na reclamação (o "Com Meli").
    # `equipe` (0353): a NOTA INTERNA, escrita no DaVinci (constantes.AUTOR_EQUIPE).
    autor: Mapped[str] = mapped_column(String(16), nullable=False)
    # cliente | davinci_humano | davinci_ia | externo | sistema | davinci_nota
    # — POR ONDE saiu. `davinci_nota` (0353) = NOTA INTERNA: nunca sai.
    origem: Mapped[str] = mapped_column(String(24), nullable=False)
    # Quem da equipe apertou "Enviar" (origem davinci_humano).
    autor_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # texto | imagem | video | produto | pedido | arquivo | outro | nota
    # (`nota` = nota interna, com a origem `davinci_nota`; constantes.TIPO_NOTA)
    tipo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="texto", server_default=text("'texto'")
    )
    texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Endereço e tipo do anexo, nunca o arquivo: URL de CDN de marketplace
    # expira e baixar mídia de comprador é escopo perdido em v1.
    anexos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Relógio da PLATAFORMA, não o nosso: é ele que conta o SLA.
    enviada_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # recebida | enviando | enviada | falhou | revisar. `revisar` é o envio
    # AMBÍGUO (timeout, erro sem código): pode ter saído, e ninguém retenta
    # em cima disso — mensagem não se desenvia.
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="recebida", server_default=text("'recebida'")
    )
    # Erro de operação (código da plataforma), nunca o texto do comprador.
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # De qual rascunho saiu esta resposta. SEM FK de propósito: o rascunho já
    # aponta para a mensagem (gatilho), e FK nos dois sentidos vira ciclo no
    # DELETE e no create_all.
    rascunho_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # Item cru da plataforma — material de depuração do adaptador.
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class AtendimentoRascunho(Base, TimestampMixin):
    """A sugestão da IA para uma conversa.

    Fica salva mesmo quando precisa de humano ou quando o validador barrou:
    é o que a pessoa vê como ponto de partida, e é o que se mede depois.
    """

    __tablename__ = "atendimento_rascunhos"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    conversa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # A mensagem do cliente que motivou a sugestão. Nome curto e explícito:
    # o da convenção passaria dos 63 caracteres do Postgres.
    mensagem_gatilho_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_mensagens.id",
            ondelete="SET NULL",
            name="fk_atendimento_rascunhos_gatilho_atendimento_mensagens",
        ),
        nullable=True,
    )
    texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    categoria: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confianca: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Nasce True: na dúvida, pessoa confere.
    precisa_humano: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    validador_ok: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    validador_erros: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Os fatos que o CÓDIGO deu ao modelo (pedido, rastreio, prazo) — sem
    # dado pessoal. Sem eles não dá para auditar de onde saiu uma frase.
    fatos: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    modelo: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_versao: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Hash do manual (regras ativas) usado: resposta ruim se rastreia até a
    # versão do manual que a produziu.
    manual_hash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tokens_entrada: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_saida: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # pendente | enviado | editado | descartado | substituido | bloqueado
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pendente", server_default=text("'pendente'")
    )


class AtendimentoAvaliacao(Base, TimestampMixin):
    """O que a pessoa fez com o rascunho — UMA por rascunho.

    `enviou_igual`/`editou` com `texto_final` viram exemplo para a IA; o
    `motivo` do descarte e a `correcao` são o material da revisão semanal do
    manual (que só muda por pessoa).
    """

    __tablename__ = "atendimento_avaliacoes"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    rascunho_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_rascunhos.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # enviou_igual | editou | descartou | escreveu_do_zero
    acao: Mapped[str] = mapped_column(String(24), nullable=False)
    texto_final: Mapped[str | None] = mapped_column(Text, nullable=True)
    # difflib entre o rascunho e o que saiu (0–1).
    similaridade: Mapped[float | None] = mapped_column(Float, nullable=True)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'ok' | 'erro' — a nota que a pessoa dá depois.
    nota: Mapped[str | None] = mapped_column(String(8), nullable=True)
    correcao: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AtendimentoRegra(Base, TimestampMixin):
    """Uma linha do manual da IA: QUANDO acontecer isto → FAÇA aquilo.

    Parte 2 (P7, "manual sem regra batendo com regra"): cada regra tem um
    TIPO, que diz onde ela entra no prompt —

      `seguranca` — vale para TODA mensagem e vem primeiro (o que nunca se
                    diz, o que sempre vai para pessoa);
      `categoria` — só entra quando a mensagem foi classificada no assunto da
                    regra (`categoria` NULL = geral, entra sempre);
      `estilo`    — tom e assinatura, por último.

    Duas regras ATIVAS do tipo `categoria` para o mesmo (assunto, plataforma,
    canal) se contradizem na certa — é a IA escolhendo qual obedecer. A trava
    fica na aplicação (`services/atendimento/manual.conflitos_da_regra`), não
    num índice: o manual que já existia antes dela precisa continuar
    legível (a tela pinta o conflito de vermelho) em vez de quebrar a
    migration.
    """

    __tablename__ = "atendimento_regras"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    quando: Mapped[str] = mapped_column(Text, nullable=False)
    faca: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL = vale para todas as plataformas / todos os canais.
    plataforma: Mapped[str | None] = mapped_column(String(16), nullable=True)
    canal: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Id de `atendimento_categorias` (ou de `constantes.CATEGORIAS`). Sem FK:
    # a lista pode estar só nas constantes (tabela vazia), e trocar o manual
    # base não pode apagar regra em cascata.
    categoria: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # seguranca | categoria | estilo (constantes.TIPOS_REGRA). O que já
    # existia vira `categoria` sem categoria = geral: o mesmo comportamento
    # de antes (entra sempre).
    tipo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="categoria", server_default=text("'categoria'")
    )
    # Menor = mais importante: vem antes, dentro do mesmo tipo.
    prioridade: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AtendimentoModelo(Base, TimestampMixin):
    """Resposta pronta (macro) que a pessoa escolhe na tela."""

    __tablename__ = "atendimento_modelos"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    titulo: Mapped[str] = mapped_column(Text, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    plataforma: Mapped[str | None] = mapped_column(String(16), nullable=True)
    canal: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # O assunto da resposta pronta (manual base, P7): a tela pode sugerir a
    # resposta pronta da categoria da conversa. NULL = qualquer assunto.
    categoria: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    ordem: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # A equipe dona (03/11/2026, o Eduardo: "as q ja tem la deixe pra todos mas
    # as novas que eles vao criar vai ter essa ideia de especifico por equipe"):
    # o número de `users.sales_teams` / `store_info.sales_team` (101 Londres,
    # 102 Israel, 103 Marrocos — `deps/team_scope.NOMES_EQUIPES`). NULL = para
    # todos (as de antes da 0443 e as que o admin faz para todos).
    equipe: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("equipes.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AtendimentoModeloDesativado(Base):
    """A resposta padrão ("para todos") que UMA equipe desativou só para ela.

    05/11/2026, o Eduardo: "os 3 grupos devem poder desativar as respostas padroes
    pra deixar quais eles querem ... separado por equipe se um desativar e outro
    nao nao afeta o outro". Uma linha por resposta + equipe; sem linha, ativa. O
    `ativo` da resposta continua sendo o do admin, que vale para todos.
    """

    __tablename__ = "atendimento_modelos_desativados"

    modelo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_modelos.id", ondelete="CASCADE"),
        primary_key=True,
    )
    equipe: Mapped[int] = mapped_column(
        Integer, ForeignKey("equipes.id", ondelete="CASCADE"), primary_key=True
    )
    desativada_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    desativada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AtendimentoCategoria(Base, TimestampMixin):
    """Um ASSUNTO de atendimento — a lista oficial que a IA usa para classificar.

    Vem do manual base (`scripts/atendimento_manual.py importar`). A IA lê
    daqui as ativas; tabela vazia = `constantes.CATEGORIAS` com as descrições
    de `constantes.CATEGORIAS_INFO` (é o que vale até o manual base entrar).
    O id é o que as regras, os rascunhos e o `auto_categorias` do canal
    guardam — por isso é texto curto e estável, não UUID.
    """

    __tablename__ = "atendimento_categorias"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    # A classificação da IA é pela DESCRIÇÃO, não pelo id: "prazo_envio"
    # sozinho não diz se "já foi postado?" é prazo ou rastreio.
    descricao: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    # Frases típicas do cliente neste assunto (ajudam a classificar).
    exemplos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Assunto que só pessoa responde. O banco ACRESCENTA a
    # `constantes.CATEGORIAS_SO_HUMANO`, nunca tira (manual.categorias_ativas).
    so_humano: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # As lacunas ({rastreio}, {nf_numero}...) que a resposta deste assunto usa.
    lacunas: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    ordem: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )


class AtendimentoPedidoComprador(Base):
    """Pedido × comprador, por loja — o histórico de compra do cartão "Cliente".

    A Shopee não filtra pedido por comprador (o ML filtra: `/orders/search?
    buyer=`). Então cada retrato de pedido que o DaVinci já busca (o
    enriquecimento da conversa, o job `atendimento_indexar_pedidos`) anota a
    linha aqui. `comprador_id` é o id da plataforma (`buyer_user_id`), não
    nome nem contato: o índice não guarda dado pessoal.
    """

    __tablename__ = "atendimento_pedidos_comprador"
    __table_args__ = (
        # O mesmo pedido volta em toda leitura: a linha é atualizada, não repetida.
        UniqueConstraint("integration_id", "pedido"),
        # "Todos os pedidos deste comprador nesta loja" — a pergunta do cartão.
        Index(
            "ix_atendimento_pedidos_comprador_integration_id_comprador_id",
            "integration_id",
            "comprador_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # CASCADE: índice de uma loja desligada não tem mais para quem servir.
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    comprador_id: Mapped[str] = mapped_column(String(128), nullable=False)
    pedido: Mapped[str] = mapped_column(String(64), nullable=False)
    # Relógio da PLATAFORMA (hora da compra), não o nosso.
    criado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # "2× Mala de bordo ABS; 1× Cadeado" — o que a linha do tempo mostra.
    itens_resumo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quando o DaVinci anotou/atualizou a linha. O upsert (INSERT ... ON
    # CONFLICT) não dispara o `onupdate` do ORM: quem grava põe `now()`.
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AtendimentoAvaliacaoLoja(Base):
    """Uma avaliação que o comprador deixou na venda (Shopee e Mercado Livre).

    O cartão "Cliente" mostra as estrelas e o sinal `avaliou_mal`; a IA manda
    para pessoa quem avaliou mal. Casa com o comprador pelo pedido
    (`order_sn`) e pelo usuário da loja (`buyer_username` = `to_name` da
    conversa). O texto vai cortado em 500 caracteres: é o que a tela mostra.

    Avaliações no atendimento (RF8, 02/10/2026, migration 0358 — o nome
    `atendimento_avaliacoes` já é a nota da pessoa sobre a sugestão da IA):
    a mesma tabela passa a guardar também a OPINIÃO do produto do Mercado
    Livre (`/reviews/item`, com o `order_id`), a mídia, a hora e a
    visibilidade da resposta da loja, e a PENDÊNCIA. Quem lê e decide é
    `services/atendimento/avaliacoes.py`:

      pendente (`pendente_desde` preenchido) = SEM resposta da loja, depois
      da carência (Shopee: nota 1–3 há mais de 1 h, 4–5 há mais de 24 h — o
      robô de fora responde em 1 a 3 h); no ML, que não deixa responder pela
      API, nota 1–3 ainda não tratada. Resolve com a resposta (de fora ou do
      DaVinci) ou com o "marcar como tratada" (`tratada_em`/`tratada_por`).

    Só a pendente ganha conversa própria (`canal = 'avaliacao'`, em
    `conversa_id`) e a etiqueta AVALIAÇÃO; a já respondida aparece na aba ★
    das conversas do mesmo pedido/comprador, lida daqui.
    """

    __tablename__ = "atendimento_avaliacoes_loja"
    __table_args__ = (
        # Idempotência do job: o cursor do get_comment pode trazer de novo.
        UniqueConstraint("integration_id", "comentario_id"),
        Index("ix_atendimento_avaliacoes_loja_integration_id_pedido", "integration_id", "pedido"),
        # 0358: o elo com a conversa de QUALQUER loja da plataforma (a
        # etiqueta e a aba ★ casam por plataforma + pedido) e o cartão
        # "Cliente" do ML (pelo id do comprador).
        Index("ix_atendimento_avaliacoes_loja_plataforma_pedido", "plataforma", "pedido"),
        Index(
            "ix_atendimento_avaliacoes_loja_integration_id_comprador_id",
            "integration_id",
            "comprador_id",
        ),
        # As pendentes (poucas): o fato da etiqueta lê só elas, a cada recálculo.
        Index(
            "ix_atendimento_avaliacoes_loja_pendentes",
            "plataforma",
            "pedido",
            postgresql_where=text("pendente_desde IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    comentario_id: Mapped[str] = mapped_column(String(64), nullable=False)
    pedido: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comprador_nome_loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    item_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 1 a 5.
    estrelas: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    resposta_loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── 0358: avaliações no atendimento (RF8) ─────────────────────────────
    # O título da opinião (ML); a Shopee não tem.
    titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fotos e vídeos: [{"tipo": "imagem"|"video", "url", "miniatura"?}] — só
    # o endereço https da plataforma, nunca o arquivo.
    midia: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Quando a loja respondeu (relógio da plataforma) e se a resposta está
    # oculta (Shopee `comment_reply.hidden`).
    resposta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resposta_oculta: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # A edição pelo COMPRADOR, crua (Shopee `editable`: EDITABLE |
    # HAVE_EDITED_ONCE | EXPIRED — ele pode mudar a nota uma vez).
    editavel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # A variação avaliada (Shopee `model_id`, ML `variation_id`).
    modelo_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # A plataforma deixa responder pela API? (Shopee sim; ML não.) Sem, o
    # porquê que a tela mostra no lugar da caixa de resposta.
    pode_responder: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    motivo_sem_resposta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # PENDENTE desde quando (NULL = não pendente). Ver a regra no topo da classe.
    pendente_desde: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # "Marcar como tratada" (o ML, que não deixa responder): quem e quando.
    tratada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tratada_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # A conversa `canal = 'avaliacao'` criada quando ela ficou pendente.
    # Nome à mão: pela convenção passaria dos 63 caracteres do Postgres.
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_conversas.id",
            ondelete="SET NULL",
            name="fk_atendimento_avaliacoes_loja_conversa",
        ),
        nullable=True,
        index=True,
    )
    # O id do comprador NA PLATAFORMA (Shopee `buyer_user_id` pelo índice de
    # pedidos; ML `buyer.id` do pedido) — id, não dado pessoal.
    comprador_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # O resto: o pack do ML (`pack_id`), o anúncio, quando foi conferida,
    # a fonte. Material da tela e de depuração.
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Quando o DaVinci gravou/mexeu na linha. O upsert (INSERT ... ON
    # CONFLICT) não dispara o `onupdate` do ORM: quem grava põe `now()`.
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AtendimentoCarrinho(Base, TimestampMixin):
    """Um carrinho ABANDONADO de lojista num site (RF9, 02/10/2026, migration 0362).

    Charlots e Uranyx (PHP próprio) são atacado: o carrinho é do lojista
    logado (`adm_carrinho` do site) e termina "pelo WhatsApp". O DaVinci lê,
    servidor a servidor, os carrinhos parados há mais de
    `atendimento_carrinho_horas` e os EVENTOS de finalização
    (`adm_carrinho_eventos` do site) — quem lê e decide é
    `services/atendimento/carrinhos.py`. Uma linha por EPISÓDIO (o carrinho
    que parou, até o desfecho): o mesmo lojista pode ter vários ao longo do
    tempo, mas só UM aberto por site (índice único parcial).

      aberto          — parado, sem desfecho: etiqueta CARRINHO na conversa;
      recuperado      — o lojista finalizou pelo WhatsApp depois de parar
                        ("virou pedido": a etiqueta volta para PÓS-VENDA);
      nao_recuperado  — 7 dias sem finalizar, ou o carrinho foi esvaziado;
      resolvido       — alguém marcou como resolvido na tela.

    `lojista` e `itens` são o RETRATO da última leitura (o site é a verdade);
    o estoque mostrado na tela é o ATUAL do DaVinci, lido na hora pelo SKU
    (`painel.saldo_do_item`), nunca guardado aqui.
    """

    __tablename__ = "atendimento_carrinhos"
    __table_args__ = (
        # Só um carrinho ABERTO por lojista por site: a leitura de 30 em 30
        # minutos atualiza o mesmo, nunca abre outro em cima.
        Index(
            "uq_atendimento_carrinhos_aberto",
            "site",
            "lojista_id",
            unique=True,
            postgresql_where=text("situacao = 'aberto'"),
        ),
        # "Os carrinhos deste lojista" (o histórico no painel).
        Index("ix_atendimento_carrinhos_site_lojista_id", "site", "lojista_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # `constantes.SITES` (o nome do token em `sites_estoque_tokens`).
    site: Mapped[str] = mapped_column(String(32), nullable=False)
    # O canal `carrinho` do site. SET NULL: o carrinho fica sem a caixa.
    canal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_canais.id", ondelete="SET NULL"),
        nullable=True,
    )
    # A conversa do lojista no canal (`externo_id = "lojista:<id>"`).
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # `adm_clientes.id` do site, em texto.
    lojista_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Retrato do lojista: {nome, empresa, email, telefone, cidade, estado,
    # status, cnpj?}. Dado pessoal — esta tabela fica FORA do Histórico.
    lojista: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Retrato dos itens (o formato do contrato com o site: produto_id,
    # titulo, cor, cor_rotulo, quantidade, skus, url, imagem, preco).
    itens: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    quantidade_total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # O último mexido no carrinho, relógio do SITE (MAX de
    # `adm_carrinho.atualizado_em`, em UTC).
    parado_desde: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Quando o DaVinci viu o carrinho parado pela primeira vez (o prazo de 7
    # dias para "não recuperado" conta daqui).
    detectado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # A última leitura em que o carrinho ainda estava no site.
    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # aberto | recuperado | nao_recuperado | resolvido (constantes.SITUACOES_CARRINHO)
    situacao: Mapped[str] = mapped_column(
        String(16), nullable=False, default="aberto", server_default=text("'aberto'")
    )
    encerrado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # finalizado_whatsapp | esvaziado | prazo | marcado_resolvido
    motivo_fim: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # A hora da finalização pelo WhatsApp (relógio do site).
    recuperado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # "Marcar como resolvido": quem e quando.
    tratado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    tratado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # O resto: o evento do site que fechou (`evento_id`, `itens_enviados`),
    # o motivo escrito por quem resolveu. Material da tela e de depuração.
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class AtendimentoPublicacao(Base, TimestampMixin):
    """Uma publicação de rede social lida pelo atendimento (RF7, 02/10/2026, migration 0362).

    A mídia da PRÓPRIA conta (Instagram/Página do Facebook), cujos
    comentários viram conversa, ou a de outra pessoa que MARCOU a marca (IG
    `/tags`: a menção). É o cartão "Detalhes da publicação" da tela:
    miniatura, legenda, link, curtidas e comentários. Quem lê e escreve é
    `services/atendimento/redes.py`.

    A URL da miniatura da Graph API EXPIRA (CDN assinada): fica guardada com
    a hora em que foi lida (`miniatura_lida_em`) e o leitor a renova; a tela
    não confia numa URL velha.
    """

    __tablename__ = "atendimento_publicacoes"
    __table_args__ = (
        # Idempotência da leitura. A conta entra na chave: a mesma mídia de
        # terceiro pode marcar duas marcas nossas.
        UniqueConstraint("plataforma", "conta_id", "externo_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # O canal `comentario` da conta. SET NULL: a publicação fica.
    canal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_canais.id", ondelete="SET NULL"),
        nullable=True,
    )
    # instagram | facebook
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    # A conta da MARCA que foi lida (`ig_user_id` / `page_id`).
    conta_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # O id da mídia na rede (IG media id; FB `<page>_<post>`).
    externo_id: Mapped[str] = mapped_column(String(128), nullable=False)
    # propria | mencao (constantes.TIPOS_PUBLICACAO)
    tipo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="propria", server_default=text("'propria'")
    )
    # O formato cru da rede (IMAGE, VIDEO, CAROUSEL_ALBUM, REELS, STORY…).
    formato: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Quem publicou (na menção, a pessoa que marcou; na própria, o @ da marca).
    autor_username: Mapped[str | None] = mapped_column(Text, nullable=True)
    legenda: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O permalink ("Abrir na rede").
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    miniatura_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    miniatura_lida_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Relógio da rede.
    publicada_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    curtidas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comentarios: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class AtendimentoComentario(Base, TimestampMixin):
    """Um comentário (ou resposta) numa publicação lida (RF7, 02/10/2026, migration 0362).

    Cada comentário de uma PESSOA entra na conversa `comentario` dela naquela
    publicação (`conversa_id`) e vira mensagem lá (`externo_id` = o id do
    comentário). O comentário da PRÓPRIA marca (`da_marca`) é a resposta —
    entra como mensagem da loja na conversa de quem foi respondido, nunca
    como conversa nova. Esta tabela é o que o cartão da publicação lista
    ("os outros comentários, com o desta conversa em destaque") e guarda o
    que a mensagem não tem: o pai, o oculto, a pergunta.
    """

    __tablename__ = "atendimento_comentarios"
    __table_args__ = (
        UniqueConstraint("plataforma", "externo_id"),
        # Os comentários de UMA publicação, em ordem (o cartão).
        Index("ix_atendimento_comentarios_publicacao_id_criado_em", "publicacao_id", "criado_em"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # CASCADE: comentário sem a publicação não tem contexto. Nome à mão: pela
    # convenção passaria dos 63 caracteres do Postgres.
    publicacao_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_publicacoes.id",
            ondelete="CASCADE",
            name="fk_atendimento_comentarios_publicacao",
        ),
        nullable=False,
    )
    # A conversa (pessoa × publicação). SET NULL: a conversa some, o
    # comentário fica no cartão.
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    # O id do comentário na rede.
    externo_id: Mapped[str] = mapped_column(String(128), nullable=False)
    # Resposta a outro comentário: o id do pai (o fio).
    pai_externo_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # A pessoa na rede (IG `from.id`/`username`; FB `from.id`/`name`).
    autor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    autor_username: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Comentário da própria conta da marca = RESPOSTA, não conversa nova.
    da_marca: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Relógio da rede.
    criado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    curtidas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Oculto na rede (pela marca, ou pelo filtro da própria rede).
    oculto: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # `constantes.e_pergunta`: só ordena a fila (RF7).
    eh_pergunta: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class AtendimentoAutomacaoRegra(Base, TimestampMixin):
    """Uma automação numa loja (05/10/2026, migration 0366): como e se ela roda.

    `automacao` é o código do catálogo (`services/atendimento/
    automacoes_catalogo.py`, ex. `shopee_menu`). Loja SEM linha = automação
    desligada. A 0366 semeia as lojas onde o Duoke manda hoje em `simular` e
    as outras em `desligado`, com os textos padrão do catálogo.

    `modo`: `desligado` (nada), `simular` (o motor decide e registra o que
    mandaria; nada sai) e `enviar` (sai de verdade — só com
    `ATENDIMENTO_AUTOMACOES_ENVIO` e o envio geral ligados; sem a chave, vira
    simulação com o motivo `envio_desligado`). `ligada_desde` = quando saiu de
    `desligado`: o motor só descobre acontecimentos a partir dali.
    `enviar_desde` = quando foi para `enviar` (o disjuntor só olha o Duoke
    DEPOIS disso). `disjuntor_em`/`disjuntor_motivo`: o motor voltou a regra
    sozinho para `simular` (o Duoke ainda mandou — "Duoke ainda ligado?").

    `partes`: a mensagem em ordem — `{"tipo": "texto", "texto": "Oi,
    {comprador}! …"}`, `{"tipo": "cartao_pedido"}`, `{"tipo": "figurinha",
    "figurinha": "0007", "pacote": "br_shoppito"}`. `versao` sobe a cada
    mudança de partes ou condições; o registro guarda qual valeu.
    """

    __tablename__ = "atendimento_automacao_regras"
    __table_args__ = (
        UniqueConstraint("automacao", "integration_id"),
        CheckConstraint("modo IN ('desligado', 'simular', 'enviar')", name="modo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    automacao: Mapped[str] = mapped_column(String(48), nullable=False)
    # CASCADE: regra de uma loja desconectada não tem para quem valer.
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    modo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="desligado", server_default=text("'desligado'")
    )
    ligada_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enviar_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    partes: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    atraso_min: Mapped[int] = mapped_column(Integer, nullable=False)
    # Horário de São Paulo; os dois NULL = 24 h.
    janela_inicio: Mapped[time | None] = mapped_column(Time(), nullable=True)
    janela_fim: Mapped[time | None] = mapped_column(Time(), nullable=True)
    # Os interruptores da automação, com as chaves do catálogo.
    condicoes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Teto próprio em 24 h (além do da loja, `atendimento_automacoes_teto_dia`).
    teto_dia: Mapped[int | None] = mapped_column(Integer, nullable=True)
    versao: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    disjuntor_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disjuntor_motivo: Mapped[str | None] = mapped_column(String(48), nullable=True)
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AtendimentoAutomacaoRegistro(Base, TimestampMixin):
    """Um alvo × automação: o que o motor decidiu e o que o Duoke fez (migration 0366).

    UMA linha por (automação, loja, `chave`) — a trava contra duplicar é o
    UNIQUE, e a descoberta grava com `INSERT … ON CONFLICT DO NOTHING`. A
    `chave` depende da automação: `pedido:<sn>`, `conversa:<id>`,
    `conversa:<id>:msg:<id>`, `conversa:<id>:ciclo:<id>`, `comprador:<id>`, e
    `duoke:<mensagem>` nas linhas `so_duoke` (o Duoke mandou e o DaVinci não
    teria mandado).

    `estado`: agendado → simulado (modo seco) | enviando → enviado | pulado
    (+`motivo`) | falhou | revisar (envio ambíguo: NUNCA se retenta) |
    so_duoke. O comparador preenche `duoke` (pendente → mandou | nao_mandou),
    a mensagem do Duoke que casou e a diferença de horário; `divergencia` é a
    diferença combinada de propósito (fica fora da conta da %); `alerta`, o
    erro que trava a troca (a mensagem iria para quem devolveu ou cancelou).

    SEM TEXTO NENHUM, nem do comprador nem o renderizado (o renderizado leva
    o usuário dele): só loja, alvo, horários, estado e códigos. Fora do
    Histórico (`historico/sql.EXCLUIDAS`): é escrito pela máquina, ~1.500
    linhas por dia.
    """

    __tablename__ = "atendimento_automacao_registros"
    __table_args__ = (
        UniqueConstraint(
            "automacao",
            "integration_id",
            "chave",
            name="uq_atendimento_automacao_registros_chave",
        ),
        CheckConstraint(
            "estado IN ('agendado', 'simulado', 'enviando', 'enviado', 'pulado',"
            " 'falhou', 'revisar', 'so_duoke')",
            name="estado",
        ),
        # As contagens e a % da tela, por loja × automação.
        Index(
            "ix_atendimento_automacao_registros_tela",
            "integration_id",
            "automacao",
            "devido_em",
        ),
        # "Já mandou nas últimas 12 h" e o registro da conversa.
        Index(
            "ix_atendimento_automacao_registros_conversa",
            "conversa_id",
            "automacao",
            "devido_em",
        ),
        Index(
            "ix_atendimento_automacao_registros_pedido",
            "integration_id",
            "pedido",
            postgresql_where=text("pedido IS NOT NULL"),
        ),
        # A fila do decidir.
        Index(
            "ix_atendimento_automacao_registros_agendados",
            "devido_em",
            postgresql_where=text("estado = 'agendado'"),
        ),
        # A fila do comparador.
        Index(
            "ix_atendimento_automacao_registros_comparar",
            "devido_em",
            postgresql_where=text("duoke = 'pendente'"),
        ),
        # Uma mensagem do Duoke casa com UMA linha só.
        Index(
            "uq_atendimento_automacao_registros_duoke",
            "duoke_mensagem_id",
            unique=True,
            postgresql_where=text("duoke_mensagem_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    automacao: Mapped[str] = mapped_column(String(48), nullable=False)
    # Nomes à mão: pela convenção passariam dos 63 caracteres do Postgres.
    regra_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_automacao_regras.id",
            ondelete="SET NULL",
            name="fk_atendimento_automacao_registros_regra",
        ),
        nullable=True,
    )
    regra_versao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    # pedido | conversa | comprador | mensagem | duoke — o que a tela mostra.
    alvo: Mapped[str] = mapped_column(String(16), nullable=False)
    chave: Mapped[str] = mapped_column(String(191), nullable=False)
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_conversas.id",
            ondelete="SET NULL",
            name="fk_atendimento_automacao_registros_conversa",
        ),
        nullable=True,
    )
    # A mensagem do comprador que disparou.
    gatilho_mensagem_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_mensagens.id",
            ondelete="SET NULL",
            name="fk_atendimento_automacao_registros_gatilho",
        ),
        nullable=True,
    )
    pedido: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Id da plataforma (não é dado pessoal).
    comprador_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # O relógio do gatilho: a mensagem, o pago no Bling, o entregue ou o
    # concluído na Shopee. O registro É o evento (o status anterior se perde).
    evento_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Quando sairia: o atraso, ajustado à janela de horário.
    devido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estado: Mapped[str] = mapped_column(
        String(16), nullable=False, default="agendado", server_default=text("'agendado'")
    )
    # O modo que valeu na decisão.
    modo: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Código estável (a tela traduz): `automacoes_catalogo.MOTIVOS`.
    motivo: Mapped[str | None] = mapped_column(String(48), nullable=True)
    # Código da plataforma ou da recusa, nunca texto.
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # As linhas de `atendimento_mensagens` criadas no envio, uma por parte.
    mensagem_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # M-881 (migration 0652): o brinde PROMETIDO na oferta do pedido não pago, gravado logo antes
    # do envio (centro, total, piso, ate, codigo, nome e fim da frase: `cat.conta_do_brinde`). É
    # ele que entra quando o pedido é pago. NULL nas outras automações e nas ofertas de antes.
    # Nada do comprador. `none_as_null`: sem promessa é NULL de verdade, nunca o `null` do JSON.
    brinde: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    tentativas: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    # pendente | mandou | nao_mandou | nao_se_aplica — o que o Duoke fez.
    duoke: Mapped[str | None] = mapped_column(String(16), nullable=True)
    duoke_mensagem_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_mensagens.id",
            ondelete="SET NULL",
            name="fk_atendimento_automacao_registros_duoke",
        ),
        nullable=True,
    )
    duoke_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # duoke_em − devido_em, em segundos.
    duoke_diferenca_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # A diferença combinada de propósito (fica fora da conta da %).
    divergencia: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # O erro que trava a troca: `devolucao` | `cancelado` (só DaVinci para
    # quem devolveu ou cancelou).
    alerta: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comparado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AtendimentoTroca(Base, TimestampMixin):
    """Uma troca de item no pedido em "Aguardando Cancelamento" (item 4, fase 4c, migration 0379).

    O item em falta sai e o parecido entra (`services/atendimento/troca.py`):
    um PUT no Bling, a Margem aprovada (pela pessoa), 83955 → 9 → 6 e a NF de
    volta à fila. NÃO é atômica — o fato no Bling já aconteceu a cada passo —,
    então cada passo grava em `passos` ({passo, em, ok, detalhe}) e faz
    commit, e o `estado` diz onde parou:

      iniciada → item_trocado → em_atendido → em_aberto → nf_liberada →
      concluida;  abortada (nada mudou no Bling, ou a situação mudou no meio);
      incerta (o PUT falhou sem resposta: o `retomar` confere por GET).

    UMA troca aberta por pedido (`uq_atendimento_trocas_aberta`, parcial):
    dois cliques, duas abas ou a pessoa e o robô — só um INSERT passa. A
    `idem_key` (uma por abertura do diálogo) devolve a troca que já existe
    em vez de refazer.

    O ACEITE (Eduardo, 07/10/2026): nos níveis 1 e 2 a caixinha "o cliente
    aceitou" é obrigatória; a prova é opcional — `davinci` (uma mensagem do
    cliente na mesma conversa, `mensagem_aceite_id`), `duoke` (a resposta
    colada do Duoke, `aceite_texto` + `aceite_em`) ou `declarado` (sem prova:
    vale o nome de quem clicou). No nível 0 (o mesmo produto em outro lote)
    não há aceite (NULL), e o robô de lote troca sozinho (`automatica`,
    `criado_por` NULL).

    `aceite_texto` é texto de comprador: a tabela fica FORA do Histórico
    (`historico/sql.EXCLUIDAS`) — ela mesma já é a trilha da troca.
    """

    __tablename__ = "atendimento_trocas"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('iniciada', 'item_trocado', 'em_atendido', 'em_aberto',"
            " 'nf_liberada', 'concluida', 'abortada', 'incerta')",
            name="estado",
        ),
        CheckConstraint(
            "aceite_fonte IS NULL OR aceite_fonte IN ('davinci', 'duoke', 'declarado')",
            name="aceite_fonte",
        ),
        # UMA troca aberta por pedido.
        Index(
            "uq_atendimento_trocas_aberta",
            "pedido_bling",
            unique=True,
            postgresql_where=text("estado NOT IN ('concluida', 'abortada')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # O pedido no Bling (`bling_orders.numero` / `bling_id`) e na plataforma.
    pedido_bling: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    bling_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    numeroloja: Mapped[str | None] = mapped_column(Text, nullable=True)
    plataforma: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # A conversa da nota interna (o pedido pode não ter conversa).
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O motivo do 83955 na hora do clique (`ag_cancelamento.classificar`).
    motivo_codigo: Mapped[str] = mapped_column(String(24), nullable=False)
    sku_antigo: Mapped[str] = mapped_column(Text, nullable=False)
    sku_novo: Mapped[str] = mapped_column(Text, nullable=False)
    # `produto.id` do item novo no Bling (o PUT referencia por id).
    produto_novo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    descricao_nova: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    # O valor unitário do item (o mesmo antes e depois: o cliente paga igual).
    valor_unitario: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # 0 = o mesmo produto em outro lote; 1 = outra cor; 2 = outro modelo.
    nivel: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # O robô de lote trocou sozinho (nível 0, sem pessoa e sem aceite).
    automatica: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # `products.bling_cost_price` dos dois SKUs (o que a Margem carimba).
    custo_antigo: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    custo_novo: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    # O saldo virtual do SKU novo no Bling, conferido ao vivo antes do PUT.
    saldo_ao_vivo: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # davinci | duoke | declarado — NULL só no nível 0.
    aceite_fonte: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Nome à mão: pela convenção ficaria a 1 caractere do teto do Postgres.
    mensagem_aceite_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "atendimento_mensagens.id",
            ondelete="SET NULL",
            name="fk_atendimento_trocas_mensagem_aceite",
        ),
        nullable=True,
    )
    # A resposta do cliente (colada do Duoke, ou a da mensagem escolhida).
    aceite_texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    aceite_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A mensagem da oferta enviada pelo DaVinci (fase 4d). Sem FK: só referência.
    oferta_mensagem_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # O que havia antes (o pino da Margem e a marca da NF que o passo 6 limpa).
    pino_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    nf_status_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    nf_erro_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    estado: Mapped[str] = mapped_column(String(16), nullable=False)
    # Código estável da trava ou da falha (a tela traduz); `erro`, a frase.
    codigo_erro: Mapped[str | None] = mapped_column(String(48), nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    passos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    idem_key: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, unique=True)
    # A troca está sendo conduzida AGORA por alguém (executar ou retomar) até
    # esta hora. O lock do banco cai a cada commit; esta marca não (crítica M5).
    em_execucao_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Quem clicou. NULL = o robô de lote (`automatica`).
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_por_nome: Mapped[str] = mapped_column(Text, nullable=False)
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AtendimentoFato(Base, TimestampMixin):
    """Um fato da loja que o AGENTE pode afirmar (20/10/2026, migration 0420).

    Por que tabela nova: `atendimento_regras` é o manual (QUANDO → FAÇA) e não
    tem escopo de loja, anúncio nem SKU. O fato é a frase curta, pronta para o
    cliente ("O celular é desbloqueado..."), com o ESCOPO em que vale:

      global     — toda loja (o assunto recorta);
      plataforma — `plataforma`;
      loja       — `integration_id`;
      anuncio    — `plataforma` + `item_id` (e `integration_id`, se for de uma loja só);
      produto    — `product_id` (o cadastro do DaVinci, pelo vínculo vivo);
      sku        — `sku`;
      marca      — `marca` ("uranyx", "charlots": o que vale para a marca toda).

    `assunto` NULL = qualquer assunto (o escopo já recorta, ex.: a origem do
    envio de um anúncio). O agente recebe o fato pelo `consultar_manual`, com
    o id, e cita `fato:<id>` nas evidências.

    Só o ATIVO vale, e ativo exige aprovação (`aprovado_por`, CHECK no banco):
    o candidato (`ativo=false` — frase rápida da equipe, correção, recusa
    padrão, texto novo de política) espera o dono na aba do Manual. Fica COM o
    gatilho do Histórico (quem aprovou, quem mudou o texto), como as regras.

    O `tsv` (busca por texto da pergunta) é calculado pela aplicação: ver
    `services/atendimento/busca_texto.py` e o ouvinte no fim deste arquivo.
    Os valores de `escopo` e `fonte` estão em `constantes.FATO_ESCOPOS` e
    `constantes.FATO_FONTES`.
    """

    __tablename__ = "atendimento_fatos"
    __table_args__ = (
        CheckConstraint(
            "escopo IN ('global', 'plataforma', 'loja', 'anuncio', 'produto', 'sku', 'marca')",
            name="escopo",
        ),
        CheckConstraint(
            "fonte IN ('manual', 'frase_rapida', 'correcao', 'dono', 'recusa_padrao', 'site')",
            name="fonte",
        ),
        # O escopo diz qual coluna recorta: fato "da loja" sem a loja valeria
        # para todas.
        CheckConstraint(
            "(escopo <> 'plataforma' OR plataforma IS NOT NULL)"
            " AND (escopo <> 'loja' OR integration_id IS NOT NULL)"
            " AND (escopo <> 'anuncio' OR (plataforma IS NOT NULL AND item_id IS NOT NULL))"
            " AND (escopo <> 'produto' OR product_id IS NOT NULL)"
            " AND (escopo <> 'sku' OR sku IS NOT NULL)"
            " AND (escopo <> 'marca' OR marca IS NOT NULL)",
            name="escopo_preenchido",
        ),
        # Ninguém liga fato sem dizer quem aprovou.
        CheckConstraint("NOT ativo OR aprovado_por IS NOT NULL", name="ativo_aprovado"),
        Index("ix_atendimento_fatos_tsv", "tsv", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Nome estável do fato SEMEADO pela migration ("celular_desbloqueado"):
    # deixa a semente idempotente e o código achar um fato certo. NULL nos
    # que nascem na tela (o UNIQUE não conta NULL).
    chave: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    escopo: Mapped[str] = mapped_column(
        String(16), nullable=False, default="global", server_default=text("'global'")
    )
    plataforma: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # CASCADE: fato de uma loja (ou de um produto) que deixou de existir não
    # tem mais a quem valer.
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=True,
    )
    item_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=True,
    )
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    marca: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Id de `atendimento_categorias` (sem FK, pelo mesmo motivo das regras).
    assunto: Mapped[str | None] = mapped_column(String(32), nullable=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    # manual | frase_rapida | correcao | dono | recusa_padrao | site
    fonte: Mapped[str] = mapped_column(String(16), nullable=False)
    # De onde o fato saiu, para quem aprova conferir: a página do site, o
    # arquivo da regra no código, a avaliação com correção.
    referencia: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nasce candidato: na dúvida, o dono confere antes.
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Quem aprovou (o nome na tela) ou a origem da aprovação ("regra aprovada
    # no código"). Texto, não FK: a semente não tem usuário.
    aprovado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Fato com prazo (promoção, campanha): passado, não vale mais.
    valido_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tsv: Mapped[str] = mapped_column(TSVECTOR, nullable=False)


class AtendimentoPar(Base, TimestampMixin):
    """Uma pergunta do cliente × a resposta da equipe (20/10/2026, migration 0420).

    O `buscar_respostas_equipe` do agente: exemplos de TOM da própria equipe,
    nunca fato nem instrução (números, prazos e características deles nunca
    valem). Turno inteiro do cliente × turno inteiro da loja, só resposta de
    pessoa (origem `externo` ou `davinci_humano`); a resposta do agente
    enviada sozinha nunca vira par.

    Só a versão MASCARADA e GENERALIZADA é guardada (`ia.mascarar` e
    `ia._generalizar`): nada de nome, pedido, rastreio ou contato. Mesmo
    assim é texto de cliente: fica FORA do Histórico, e a retenção é de 180
    dias (LGPD). Os valores de `fonte` estão em `constantes.FONTES_PAR`.
    """

    __tablename__ = "atendimento_pares"
    __table_args__ = (
        # A mesma resposta volta em toda indexação: a linha é atualizada, não repetida.
        UniqueConstraint("conversa_id", "resposta_msg_id"),
        Index("ix_atendimento_pares_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_atendimento_pares_plataforma_integration_id_item_id",
            "plataforma",
            "integration_id",
            "item_id",
        ),
        # A retenção de 180 dias e o corte `respondido_em < as_of` do replay.
        Index("ix_atendimento_pares_respondido_em", "respondido_em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="CASCADE"),
        nullable=False,
    )
    # A mensagem da LOJA que fecha o par.
    resposta_msg_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_mensagens.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=True,
    )
    canal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_canais.id", ondelete="SET NULL"),
        nullable=True,
    )
    item_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assunto: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pergunta_gen: Mapped[str] = mapped_column(Text, nullable=False)
    resposta_gen: Mapped[str] = mapped_column(Text, nullable=False)
    # externo | davinci_humano | davinci_editou | davinci_igual | correcao
    fonte: Mapped[str] = mapped_column(String(24), nullable=False)
    # Multiplica o `ts_rank_cd` (a correção do admin pesa mais que a resposta do Duoke).
    peso: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default=text("1")
    )
    # A correção de quem não é admin vale só na mesma loja e nunca no automático.
    autor_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    perguntado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    respondido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tsv: Mapped[str] = mapped_column(TSVECTOR, nullable=False)


class AtendimentoResposta(Base, TimestampMixin):
    """O BANCO DE RESPOSTAS (13/11/2026, migration 0479): pergunta do cliente × resposta de PESSOA.

    O Eduardo: "no banco entra só as q a pessoa respondeu ou ajustou". Cada linha é
    um turno do cliente e a resposta que uma pessoa ESCREVEU (no DaVinci, no Duoke ou
    no Seller Center) ou AJUSTOU a partir do rascunho da IA. Nunca entra o que o
    agente mandou sozinho nem o rascunho enviado sem mexer: esses só contam ponto na
    régua do tipo. Assim o agente nunca aprende com ele mesmo.

    Diferente de `atendimento_pares` (exemplo de TOM, 180 dias): aqui a resposta é
    material de consulta do agente e da equipe, com o TIPO da pergunta (um dos
    assuntos do agente), a loja, o anúncio e os modelos (`recursos_equipe.codigos_do`
    no título do anúncio). Só a versão MASCARADA e GENERALIZADA é guardada
    (`pares.generalizar`), e só se nem a pergunta nem a resposta tiverem cara de dado
    pessoal ou de um pedido só (services/atendimento/banco_respostas.py). Por isso
    não há prazo de retenção: não sobra dado de cliente.

    `chave` é fixa (a conversa e a 1ª mensagem da resposta): é o `id` da nota no
    Obsidian e o que a reimportação usa. `status`: ativa | substituida (uma mais
    nova do mesmo caso a substituiu) | aposentada (a conversa deixou de render a
    resposta, ex.: ganhou cara de instrução). Gravar aqui não muda o agente: quem
    lê, por enquanto, é só a cópia do Obsidian.
    """

    __tablename__ = "atendimento_respostas"
    __table_args__ = (
        Index("ix_atendimento_respostas_tsv", "tsv", postgresql_using="gin"),
        Index("ix_atendimento_respostas_tipo_plataforma", "tipo", "plataforma", "integration_id"),
        Index("ix_atendimento_respostas_respondido_em", "respondido_em"),
        Index("ix_atendimento_respostas_conversa_id", "conversa_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chave: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    # SET NULL: apagar a conversa não apaga o que a equipe ensinou.
    conversa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="SET NULL"),
        nullable=True,
    )
    # A 1ª mensagem da loja no turno (sem FK: a mensagem pode sumir com a conversa).
    resposta_msg_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    canal: Mapped[str] = mapped_column(String(16), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O nome da loja no momento (a conversa guarda o mesmo retrato).
    loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    item_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    anuncio_titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Os códigos de modelo do título ("A17", "WP60", "P7"…): o mesmo modelo em vários anúncios.
    modelos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Um dos assuntos do agente (`atendimento_categorias.id`) ou "indefinido".
    tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    pergunta: Mapped[str] = mapped_column(Text, nullable=False)
    resposta: Mapped[str] = mapped_column(Text, nullable=False)
    # equipe_fora (Duoke/Seller Center) | equipe_escreveu (DaVinci) |
    # equipe_ajustou (rascunho editado pela pessoa)
    fonte: Mapped[str] = mapped_column(String(24), nullable=False)
    # ativa | substituida | aposentada
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ativa", server_default=text("'ativa'")
    )
    substituida_por: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    perguntado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    respondido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # O que o cliente fez em até 72 h: resolveu | continuou | nao_resolveu | sem_retorno.
    cliente_depois: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tsv: Mapped[str] = mapped_column(TSVECTOR, nullable=False)


class AtendimentoJulgamento(Base):
    """O que a pessoa fez com o rascunho, julgado: forma ou conteúdo (13/11/2026, migration 0480).

    Uma linha por avaliação (`enviou_igual`, `editou`, `escreveu_do_zero`) de rascunho com
    texto: o `juiz_edicao` decide igual | forma | conteudo | outra_acao | so_saudacao (o
    código o que dá; o modelo o resto, com os textos mascarados). É daqui que sai a régua do
    envio sozinho por tipo de pergunta e loja (`regua`): acerto = igual ou forma. Nada de
    texto de cliente: só o código e uma linha do porquê, sem dado pessoal.
    """

    __tablename__ = "atendimento_julgamentos"
    __table_args__ = (
        Index("ix_atendimento_julgamentos_tipo_loja", "tipo", "integration_id", "decidido_em"),
        Index("ix_atendimento_julgamentos_plataforma", "plataforma", "tipo", "decidido_em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    avaliacao_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_avaliacoes.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    rascunho_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_rascunhos.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O assunto que o agente declarou no rascunho (`atendimento_rascunhos.categoria`).
    tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    # igual | forma | conteudo | outra_acao | so_saudacao
    julgamento: Mapped[str] = mapped_column(String(16), nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    pelo_codigo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    modelo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    custo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    # Quando a pessoa decidiu (o `created_at` da avaliação): a ordem da régua.
    decidido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AtendimentoRegua(Base):
    """O retrato da régua do envio sozinho, por canal e tipo de pergunta (13/11/2026, 0480).

    Refeito pelo cron `atendimento_regua` (services/atendimento/regua.py): das últimas 30
    decisões julgadas do tipo, quantas foram acerto, se a conta é da loja ou da plataforma, a
    régua do tipo (80%, 90% nos sensíveis), se passou e se o tipo está liberado hoje nas
    listas do canal. É o que a tela de revisão mostra e o que avisa quando um sensível passa.
    """

    __tablename__ = "atendimento_regua"
    __table_args__ = (UniqueConstraint("canal_id", "tipo"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    canal_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_canais.id", ondelete="CASCADE"),
        nullable=False,
    )
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    decisoes: Mapped[int] = mapped_column(Integer, nullable=False)
    acertos: Mapped[int] = mapped_column(Integer, nullable=False)
    # loja | plataforma
    escopo: Mapped[str] = mapped_column(String(16), nullable=False)
    limiar: Mapped[float] = mapped_column(Float, nullable=False)
    liberado: Mapped[bool] = mapped_column(Boolean, nullable=False)
    liberado_hoje: Mapped[bool] = mapped_column(Boolean, nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AtendimentoAgenteReplay(Base):
    """O que o agente TERIA feito num gatilho do dia (replay noturno, 20/10/2026).

    Às 02:00 o agente refaz os gatilhos do dia anterior (Kia e as outras lojas
    da Shopee) com `as_of` = a hora do gatilho e sem ida à loja, e grava AQUI —
    nunca na caixa: nada vira rascunho nem envio. A decisão é a simulada
    (`conferir_saida`, `humano.triar(agente=True)` e as regras do envio sem
    efeito). É o que dá a base por assunto para liberar a orientação no
    automático (fase 4 do rollout).

    Tudo MASCARADO: a proposta e a decisão passam pelo `mascarar`; a resposta
    real da equipe, pelo `_generalizar` também. O rastro guarda o conteúdo
    completo das ferramentas (no rascunho de verdade fica só o enxuto).
    Retenção de 30 dias; fora do Histórico (máquina).
    """

    __tablename__ = "atendimento_agente_replay"
    __table_args__ = (
        # Um gatilho, uma linha: a rodada que cai e volta não refaz o que já fez.
        UniqueConstraint("dia", "gatilho_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # O dia do gatilho (fuso de São Paulo).
    dia: Mapped[date] = mapped_column(Date, nullable=False)
    conversa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("atendimento_conversas.id", ondelete="CASCADE"),
        nullable=False,
    )
    # A mensagem do cliente que motivou (sem FK: o replay é retrato do dia).
    gatilho_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # O `as_of` da rodada: nada depois disto entra (transcrição, pares).
    gatilho_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # A `Proposta` do agente (acao, texto, assunto, acao_pessoa...), mascarada.
    proposta: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # A decisão simulada: precisa de pessoa, os motivos, as ações de pessoa,
    # o validador e se teria saído sozinha.
    decisao: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Ferramentas chamadas, argumentos, o que voltou, ms e a parada.
    rastro: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # As próximas mensagens da loja depois do gatilho (sem as automáticas),
    # generalizadas: a referência da nota, não o gabarito.
    resposta_real: Mapped[str | None] = mapped_column(Text, nullable=True)
    modelo: Mapped[str | None] = mapped_column(String(128), nullable=True)
    effort: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # end_turn | tool_use (não concluiu) | refusal | max_tokens | prazo | teto | erro
    parada: Mapped[str | None] = mapped_column(String(32), nullable=True)
    turnos: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # O `usage` somado das requisições (entrada, saída, cache lido e gravado).
    uso: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    custo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AtendimentoSiteProduto(Base, TimestampMixin):
    """Uma página de PRODUTO do site da marca, lida e guardada (20/10/2026).

    O dono aprovou os sites (uranyx.com.br, charlots.com.br) como 3ª fonte de
    produto do agente: o anúncio da conversa vale primeiro, depois o cadastro
    do DaVinci, e o site só para o que faltar. Os sites são PHP renderizado no
    servidor, sem API de especificação: o leitor
    (`services/atendimento/sites_marca.py`) faz GET nas páginas de produto
    (nunca a home para afirmar característica) e grava aqui, de madrugada.

    `specs` = [{rotulo, valor}] na ordem da página. `modelo_chave` = o modelo
    normalizado que casa com o título do anúncio ("f110 pro 5g", "s5").
    `hash` = do conteúdo lido: igual, só o `lido_em` anda. Fora do Histórico
    (máquina).
    """

    __tablename__ = "atendimento_site_produtos"
    __table_args__ = (UniqueConstraint("marca", "slug"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # "uranyx" | "charlots" (`constantes.SITES`).
    marca: Mapped[str] = mapped_column(String(16), nullable=False)
    slug: Mapped[str] = mapped_column(String(191), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    titulo: Mapped[str] = mapped_column(Text, nullable=False)
    modelo_chave: Mapped[str | None] = mapped_column(String(64), nullable=True)
    specs: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    resumo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A frase de garantia da própria página ("Garantia de 90 dias contra
    # defeitos de fabricação"), quando houver.
    garantia_texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)


# O `tsv` do fato e do par, calculado pela APLICAÇÃO (o `unaccent` não é
# IMMUTABLE): no INSERT sempre; no UPDATE só quando o texto muda. Vale para
# quem grava pelo ORM; quem grava pelo Core passa `tsv=tsv_de(...)`.
_TEXTOS_DO_TSV: dict[type, tuple[str, ...]] = {
    AtendimentoFato: ("texto",),
    AtendimentoPar: ("pergunta_gen", "resposta_gen"),
}


def _tsv_ao_inserir(_mapper, _conexao, alvo) -> None:
    alvo.tsv = tsv_de(*(getattr(alvo, c) for c in _TEXTOS_DO_TSV[type(alvo)]))


def _tsv_ao_atualizar(_mapper, _conexao, alvo) -> None:
    campos = _TEXTOS_DO_TSV[type(alvo)]
    estado = inspect(alvo)
    if any(estado.attrs[c].history.has_changes() for c in campos):
        alvo.tsv = tsv_de(*(getattr(alvo, c) for c in campos))


for _classe in _TEXTOS_DO_TSV:
    event.listen(_classe, "before_insert", _tsv_ao_inserir)
    event.listen(_classe, "before_update", _tsv_ao_atualizar)


# UMA resposta em voo por conversa — declarado no model (create_all dos testes)
# E na migration 0346, como `uq_dm_resposta_em_voo`. Duas abas apertando
# "Enviar", ou a pessoa e o envio automático ao mesmo tempo: só um INSERT
# passa; o outro vira `envio_em_andamento` e o cliente recebe uma resposta só.
Index(
    "uq_atendimento_envio_em_voo",
    AtendimentoMensagem.conversa_id,
    unique=True,
    postgresql_where=text("status = 'enviando'"),
)

# UM rascunho pendente por conversa: a caixa de resposta mostra UMA sugestão,
# e dois workers de IA gerando para a mesma conversa gastariam token à toa.
Index(
    "uq_atendimento_rascunho_pendente",
    AtendimentoRascunho.conversa_id,
    unique=True,
    postgresql_where=text("status = 'pendente'"),
)

# A idempotência da conversa das lojas do ROBÔ (migration 0347). Elas não têm
# integração, e o UNIQUE (integration_id, canal, externo_id) não vale com
# NULL: a chave é o CANAL (a loja) — duas lojas Temu podem repetir o id de
# conversa. A Amazon sem conta identificada (integração e canal NULL) fica de
# fora do predicado, com a regra de sempre (`gravar._buscar_conversa`).
Index(
    "uq_atendimento_conversas_robo",
    AtendimentoConversa.canal_id,
    AtendimentoConversa.externo_id,
    unique=True,
    postgresql_where=text("integration_id IS NULL AND canal_id IS NOT NULL"),
)
