"""Vocabulário do atendimento unificado — um lugar só.

O model, os adaptadores, a IA, o router e a tela falam as mesmas palavras;
se cada um escrevesse a sua string, um `"pos-venda"` contra `"pos_venda"`
bastaria para uma conversa sumir da fila sem erro nenhum.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ── Plataformas e canais ──────────────────────────────────────────────────
# O Instagram NÃO entra aqui: aparece na tela por um adaptador só leitura
# sobre `dm_conversas` e tem robô próprio (services/instagram_dm.py).
#
# `PLATAFORMAS` são as lidas POR API da loja: é a lista que o cron do sync
# (`sync.garantir_canais`/`_canais_da_rodada`) percorre, com o cliente da
# integração. Temu e AliExpress NÃO entram nela de propósito: não têm API de
# chat, e o `TemuClient` da factory não pode ser acionado para ler conversa
# (nem com credencial vazia). Quem precisa da caixa inteira usa
# `PLATAFORMAS_CAIXA`; o que não foi revisto continua ignorando as lojas do
# robô — o erro, se houver, é a loja não aparecer, nunca uma chamada à Temu.
# Magalu (30/09/2026): três APIs do vendedor — perguntas, chat e SAC —, lidas
# pelo `MagaluClient` da integração (`services/atendimento/magalu.py`).
# Carrefour (30/10/2026): as mensagens da Mirakl (inbox), lidas e respondidas
# pelo `CarrefourClient` da integração (`services/atendimento/carrefour.py`).
PLATAFORMAS = ("shopee", "ml", "tiktok", "amazon", "magalu", "carrefour")

# Lidas pelo ROBÔ do Mac mini (30/09/2026): um perfil do AdsPower por loja
# com a lista de conversas do Seller Center aberta; o robô só ESCUTA o que a
# página já recebe e repassa ao DaVinci (`services/atendimento/robo.py`). A
# resposta é dada pela pessoa no Seller Center: o envio por aqui fica
# bloqueado (`enviar`), e a IA só sugere.
PLATAFORMAS_ROBO = ("temu", "aliexpress")

# Tudo o que aparece na caixa (lista, resumo, manual da IA, cron da IA).
PLATAFORMAS_CAIXA = PLATAFORMAS + PLATAFORMAS_ROBO

# Lidas por um CANAL EXTERNO (02/10/2026): nem integração de marketplace nem
# robô do Mac mini. O canal é identificado por `atendimento_canais.externo_ref`
# (migration 0362, `services/atendimento/canais_externos.py`):
#   site      — Charlots e Uranyx (PHP próprio na Hostinger): o carrinho
#               abandonado do lojista logado, lido do site servidor a
#               servidor com o MESMO token do estoque (`sites_estoque_tokens`);
#               `externo_ref = "site:<site>"`;
#   instagram — comentários e menções da conta (RF7), pelo token do usuário
#               de sistema do app "DaVinci Publicador"
#               (`redes_sociais_tokens`); `externo_ref =
#               "rede:instagram:<ig_user_id>"`. O Direct continua no adaptador
#               só leitura (`instagram.py`, sobre `dm_conversas`);
#   facebook  — comentários dos posts da Página; `externo_ref =
#               "rede:facebook:<page_id>"`;
#   whatsapp  — o Zap (RF10, 19/10/2026, docs/zap/desenho.md): UM canal por
#               número de WhatsApp das lojas, pela Cloud API oficial da Meta
#               (webhook → `atendimento_zap_eventos` → worker);
#               `externo_ref = "zap:<phone_number_id>"`, `canal = 'zap'`.
# FORA de `PLATAFORMAS_CAIXA` de propósito: o cron do sync, o da IA (que só
# sugere no clique aqui) e o manual não as veem. Nada sai pelo DaVinci por
# elas enquanto o envio estiver desligado (`enviar` não tem adaptador delas:
# recusa como somente leitura).
PLATAFORMA_SITE = "site"
PLATAFORMA_INSTAGRAM = "instagram"
PLATAFORMA_FACEBOOK = "facebook"
PLATAFORMA_WHATSAPP = "whatsapp"
PLATAFORMAS_REDE = (PLATAFORMA_INSTAGRAM, PLATAFORMA_FACEBOOK)
PLATAFORMAS_EXTERNAS = (PLATAFORMA_SITE, *PLATAFORMAS_REDE, PLATAFORMA_WHATSAPP)
# O que o filtro `?plataforma=` da lista aceita (a caixa + as externas; o
# Instagram também traz as DMs do adaptador). A Netshoes (30/10/2026) só tem os
# e-mails da loja: o menu Plataforma a mostra e a lista do chat vem vazia.
PLATAFORMA_NETSHOES = "netshoes"
PLATAFORMAS_LISTA = (*PLATAFORMAS_CAIXA, *PLATAFORMAS_EXTERNAS, PLATAFORMA_NETSHOES)

CANAL_CHAT = "chat"
CANAL_PERGUNTA = "pergunta"
CANAL_POS_VENDA = "pos_venda"
CANAL_EMAIL = "email"
# SAC da Magalu: o protocolo de pós-venda (ticket), com prazo próprio
# (`due_date`) e a Magalu mediando. Não é o "pós-venda" do ML (outra API,
# outro limite, outra regra de bloqueio).
CANAL_SAC = "sac"
# Reclamação/mediação/devolução da plataforma (RF2, 01/10/2026): a conversa
# que nasce da reclamação do ML (as mensagens do comprador e do mediador, o
# "Com Meli"), com `externo_id` = id da reclamação. NÃO entra em
# `CANAIS_POR_PLATAFORMA`: não é uma caixa lida pelo cron do sync
# (`sync.garantir_canais` criaria um canal por conta ML e o adaptador de chat
# tentaria lê-lo) — quem a escreve é `services/atendimento/reclamacoes.py`.
CANAL_RECLAMACAO = "reclamacao"
# `atendimento_reclamacoes.dados.fonte` da linha que veio da aba Logística.
FONTE_LOGISTICA = "logistica"
# Avaliação de venda PENDENTE (RF8, 02/10/2026): a conversa que nasce quando
# uma avaliação fica sem resposta da loja (Shopee) ou com nota 1–3 sem
# tratar (ML), com `externo_id` = id da avaliação na plataforma. Como a
# reclamação, NÃO entra em `CANAIS_POR_PLATAFORMA` (não é caixa lida pelo
# sync): quem a escreve é `services/atendimento/avaliacoes.py`. A resposta
# dela é PÚBLICA (aparece no anúncio), por outro endpoint que o chat.
CANAL_AVALIACAO = "avaliacao"
# Carrinho abandonado do site (RF9, 02/10/2026): UMA conversa por lojista
# por site (`externo_id = "lojista:<id do site>"`), no canal do site; cada
# carrinho parado vira uma linha de `atendimento_carrinhos` e uma mensagem
# nela. Quem escreve é `services/atendimento/carrinhos.py`.
CANAL_CARRINHO = "carrinho"
# Comentário e menção nas redes (RF7, 02/10/2026): UMA conversa por (pessoa,
# publicação) no canal da conta; cada comentário é uma linha de
# `atendimento_comentarios` e uma mensagem nela. O comentário da própria
# marca é a RESPOSTA (autor loja), nunca conversa nova. Quem escreve é
# `services/atendimento/redes.py`.
CANAL_COMENTARIO = "comentario"
# WhatsApp (RF10; 02/10/2026 só o NOME): a conversa do Zap entra na mesma
# `atendimento_conversas` com `canal = 'zap'` e vira a aba "Zap" da conversa
# do pedido (`services/atendimento/abas.py`). Desde 19/10/2026 (Onda 1 de
# docs/zap/desenho.md) o leitor grava com `plataforma = 'whatsapp'`
# (`PLATAFORMA_WHATSAPP`), no canal externo do número. O formato antigo — Zap
# com a plataforma da venda — continua recusado para sempre
# (`motivo_canal_sem_envio`, premissa P2).
CANAL_ZAP = "zap"
# E-mail do TUTA (RF5, o outro dev; 02/10/2026 só o NOME): `canal = 'email'`
# com `dados.fonte = 'tuta'`. Na Amazon o canal `email` é o da PLATAFORMA (o
# comprador escrevendo pela Amazon, `amazon_email.py`); é esta marca que
# separa o e-mail do Tuta de uma venda Amazon do e-mail da Amazon — nas abas
# (`abas.e_contato`: aba E-mail × Pós-venda) e no envio (o `enviar.py` vai
# rotear por ela: o Tuta responde pelo Tuta, nunca pelo SMTP da Amazon).
# Até esse roteamento existir, o envio RECUSA (`motivo_canal_sem_envio`).
FONTE_TUTA = "tuta"

# Canais SEM envio no DaVinci (trava de 05/10/2026): o e-mail do Tuta e o Zap
# ainda não têm adaptador (o outro dev, RF5/RF10). Gravados com a plataforma
# da venda (shopee/ml/tiktok/magalu/amazon) e o `canal_id` da loja, eles
# cairiam no adaptador do MARKETPLACE, que manda o texto para o
# `comprador_id` — ali, o e-mail ou o telefone do contato — e só falharia
# por acaso. O `enviar` recusa ANTES de qualquer adaptador (código
# `canal_sem_envio`, com esta frase na tela) e a IA não os pega (nem o cron,
# nem o "Sugerir", nem o automático). O e-mail da AMAZON sem a marca do
# Tuta é o canal da plataforma (`amazon_email.py`, SMTP) e continua como está.
MOTIVO_TUTA_SEM_ENVIO = (
    "E-mail do Tuta: o envio do e-mail do Tuta ainda não existe no DaVinci. "
    "Responda pelo próprio Tuta."
)
MOTIVO_ZAP_SEM_ENVIO = (
    "Zap (WhatsApp): o envio do Zap ainda não existe no DaVinci. Responda pelo Duoke."
)
# Zap no formato NOVO (`plataforma='whatsapp'`, Onda 2 de docs/zap/desenho.md,
# 26/10/2026): o envio existe, mas SÓ por pessoa — a IA não sugere nem envia
# (P8), a mensagem automática nunca. O mesmo padrão do e-mail da ponte
# (`MOTIVO_EMAIL_SO_PESSOA`): o `enviar._destino` desvia o Zap ANTES desta
# régua (`_destino_zap`, com as travas do §6.3), e todo o resto que a lê (o
# cron e o "Sugerir" da IA, a automática, a Caixa Humano) continua de fora.
# O Zap no formato ANTIGO (com a plataforma da venda) segue com
# `MOTIVO_ZAP_SEM_ENVIO` para sempre (premissa P2).
MOTIVO_ZAP_SO_PESSOA = "No Zap quem responde é uma pessoa (a IA não sugere nem envia)."
# O e-mail que a PONTE da Central levou à conversa (`dados.fonte='tuta'` +
# `dados.mail`, 08/10/2026): a pessoa responde pela caixa da conversa (a fila
# da Central de e-mail); a IA e a mensagem automática NUNCA respondem e-mail.
# É a frase do "Sugerir resposta" e da automática nessa conversa (a velha, "o
# envio ainda não existe", enganava).
MOTIVO_EMAIL_SO_PESSOA = (
    "E-mail: a IA não sugere nem manda resposta de e-mail (nem a mensagem automática). "
    "Quem responde é uma pessoa, pela caixa de resposta desta conversa."
)

# Chat de AFILIADO da Shopee (15/10/2026): o criador de conteúdo que divulga a
# loja conversa com ela num chat à parte (`business_type` 11), que a lista
# padrão da API não traz — o Duoke mostra (com o selo "parceiro") e conta no
# número da loja. O DaVinci lê (`shopee.py`, com `dados.afiliado = true`) e
# conta no número (`pendente.do_comprador_no_numero`: a fala do afiliado é
# `sistema` com o `from_id` dele = o `comprador_id` da conversa).
# 29/10/2026, o dono: "afiliados não tá dando pra ver no comunicador e no
# duoke dá, queria que desse pra ver ali também" — a PESSOA responde por aqui
# (`enviar._destino` deixa passar só `ORIGEM_HUMANO`; o `send_message` vai
# com `business_type` 11 + `conversation_id`, `shopee.negocio_do_envio`, e a
# resposta que a Shopee puser noutro chat vira `revisar`). A IA (cron,
# "Sugerir", automático, agente), a mensagem automática e a Caixa Humano
# continuam de fora pela mesma trava dos canais sem envio: a régua abaixo
# segue devolvendo a frase (só pessoa), como no Zap do número.
CHAVE_AFILIADO = "afiliado"
MOTIVO_AFILIADO_SO_PESSOA = (
    "Chat de afiliado da Shopee: quem responde é uma pessoa (a IA não sugere nem envia, "
    "nem a mensagem automática)."
)


def e_chat_de_afiliado(plataforma: str | None, dados: object) -> bool:
    """A conversa é o chat de AFILIADO da Shopee (`dados.afiliado = true`)? PURA."""
    return plataforma == "shopee" and isinstance(dados, dict) and dados.get(CHAVE_AFILIADO) is True


def motivo_canal_sem_envio(canal: str | None, plataforma: str | None, dados: object) -> str | None:
    """A frase de por que esta conversa não sai pelo DaVinci (None = o canal tem envio). PURA.

    A régua é a de `abas.e_contato`: o Zap sempre; o e-mail fora da Amazon
    (só o Tuta grava e-mail fora dela) ou com a marca `dados.fonte = 'tuta'`;
    e o chat de afiliado da Shopee (15/10/2026, `e_chat_de_afiliado`).
    O cron da IA filtra o mesmo no SQL (`ia._sql_canal_sem_envio`).

    Zap (26/10/2026, Onda 2): o do número de WhatsApp (`whatsapp`) responde
    por PESSOA (`MOTIVO_ZAP_SO_PESSOA`; o envio desvia antes, em
    `enviar._destino_zap`); o com a plataforma da venda, nunca.

    Chat de afiliado (29/10/2026): também só PESSOA (`MOTIVO_AFILIADO_SO_PESSOA`;
    o `enviar._destino` deixa passar só a origem `davinci_humano`).
    """
    if canal == CANAL_ZAP:
        return MOTIVO_ZAP_SO_PESSOA if plataforma == PLATAFORMA_WHATSAPP else MOTIVO_ZAP_SEM_ENVIO
    if e_chat_de_afiliado(plataforma, dados):
        return MOTIVO_AFILIADO_SO_PESSOA
    if canal != CANAL_EMAIL:
        return None
    fonte = dados.get("fonte") if isinstance(dados, dict) else None
    marca = "" if fonte is None or isinstance(fonte, bool) else str(fonte).strip()
    if marca == FONTE_TUTA and isinstance(dados, dict) and isinstance(dados.get("mail"), dict):
        # A conversa da ponte: responde a PESSOA (a IA e a automática nunca).
        return MOTIVO_EMAIL_SO_PESSOA
    if plataforma != "amazon" or marca == FONTE_TUTA:
        return MOTIVO_TUTA_SEM_ENVIO
    return None


# Os canais de cada plataforma externa (NÃO entram em
# `CANAIS_POR_PLATAFORMA`: o sync não lê nenhum deles).
CANAIS_EXTERNOS: dict[str, tuple[str, ...]] = {
    PLATAFORMA_SITE: (CANAL_CARRINHO,),
    PLATAFORMA_INSTAGRAM: (CANAL_COMENTARIO,),
    PLATAFORMA_FACEBOOK: (CANAL_COMENTARIO,),
    # Uma caixa por número de WhatsApp (canal externo `zap:<phone_number_id>`).
    PLATAFORMA_WHATSAPP: (CANAL_ZAP,),
}

# Canais que são SEMPRE depois da compra, com ou sem número de pedido gravado
# na conversa: pós-venda do ML (pack), SAC da Magalu, e-mail da Amazon, a
# reclamação e a avaliação. Nos demais (chat), o que decide é o pedido
# ligado; a pergunta no anúncio é sempre antes. É a regra dos filtros
# Pré-venda/Pós-venda da lista e da etiqueta (`etiqueta_fatos.e_pos_venda`)
# — um lugar só.
CANAIS_SEMPRE_POS_VENDA = (
    CANAL_POS_VENDA,
    CANAL_SAC,
    CANAL_EMAIL,
    CANAL_RECLAMACAO,
    CANAL_AVALIACAO,
)

# O ML tem DUAS caixas por conta, com API, prazo e limite diferentes:
# pergunta pré-venda (pública, no anúncio) e mensagem pós-venda (por pack).
CANAIS_POR_PLATAFORMA: dict[str, tuple[str, ...]] = {
    "shopee": (CANAL_CHAT,),
    "ml": (CANAL_PERGUNTA, CANAL_POS_VENDA),
    "tiktok": (CANAL_CHAT,),
    "amazon": (CANAL_EMAIL,),
    # Magalu: pergunta pré-venda (no anúncio), chat com o cliente (aberto pelo
    # produto, segue depois da compra) e SAC (protocolo de pós-venda).
    "magalu": (CANAL_PERGUNTA, CANAL_CHAT, CANAL_SAC),
    # Carrefour: as threads de mensagem da Mirakl (do pedido, da oferta, com o
    # Carrefour) numa caixa só — a thread diz com quem é.
    "carrefour": (CANAL_CHAT,),
    # Um canal por loja do robô, sem integração por trás (a migration 0347
    # explica): `atendimento_canais.robo_perfil_id` é o perfil do AdsPower.
    "temu": (CANAL_CHAT,),
    "aliexpress": (CANAL_CHAT,),
}

# ── Quem responde, por canal ──────────────────────────────────────────────
# observar = só lê (é como TODA loja nasce; o Duoke segue respondendo)
# humano   = a equipe responde pelo DaVinci
# copiloto = a IA sugere, a pessoa confere e envia
# auto     = a IA envia sozinha, só nas categorias liberadas no canal
MODO_OBSERVAR = "observar"
MODO_HUMANO = "humano"
MODO_COPILOTO = "copiloto"
MODO_AUTO = "auto"
MODOS = (MODO_OBSERVAR, MODO_HUMANO, MODO_COPILOTO, MODO_AUTO)
MODOS_QUE_ENVIAM = (MODO_HUMANO, MODO_COPILOTO, MODO_AUTO)
# Loja do robô: nada sai pelo DaVinci, então `humano` (a equipe responde por
# aqui) e `auto` (a IA envia) não fazem sentido. Observar = só lê; copiloto =
# a IA escreve a sugestão sozinha (cron) e a pessoa cola no Seller Center.
MODOS_ROBO = (MODO_OBSERVAR, MODO_COPILOTO)
# Canal EXTERNO (site, redes — `CANAIS_EXTERNOS`): o modo que cada um aceita
# na aba Lojas. O site não tem por onde responder (sem Zap/e-mail por
# enquanto): só observar. As redes podem chegar a `humano` (a resposta
# pública/privada sai pela tela, com o envio ligado); IA sozinha, nunca.
MODOS_EXTERNOS: dict[str, tuple[str, ...]] = {
    PLATAFORMA_SITE: (MODO_OBSERVAR,),
    PLATAFORMA_INSTAGRAM: (MODO_OBSERVAR, MODO_HUMANO),
    PLATAFORMA_FACEBOOK: (MODO_OBSERVAR, MODO_HUMANO),
    # Zap: observar (quem responde é o Duoke) ou, desde a Onda 2 (26/10/2026,
    # junto com o envio), `humano` — só admin liga (PATCH /canais), e o envio
    # ainda depende das chaves e do botão do número. IA nunca (P8).
    PLATAFORMA_WHATSAPP: (MODO_OBSERVAR, MODO_HUMANO),
    # A Amazon só de e-mail (30/10/2026, `canais_externos.PREFIXO_AMAZON`): a
    # resposta é a mesma das outras Amazon (o Gmail), sempre por pessoa.
    "amazon": (MODO_OBSERVAR, MODO_HUMANO),
}

# Saúde da leitura do canal. `sem_escopo` = a plataforma disse "sem
# permissão" (TikTok sem `seller.customer_service`, ML com 403 de política,
# Magalu sem o escopo da caixa no token — reautorizar a loja): não é erro
# passageiro, não adianta insistir a cada rodada.
# `sem_endpoint` (02/10/2026) = só do canal do SITE: a rota de leitura do
# carrinho ainda não está publicada no site (404) — publicar o pacote do
# carrinho na Hostinger; até lá o site não é lido.
STATUS_CANAL_SEM_ENDPOINT = "sem_endpoint"
STATUS_CANAL = ("novo", "ok", "sem_escopo", "erro", "desligado", STATUS_CANAL_SEM_ENDPOINT)
# Só das lojas do robô:
#   parado      — o robô não dá sinal (pulso) há mais de
#                 `atendimento_robo_parado_min` minutos: o Mac mini, o
#                 AdsPower ou o robô caiu. Calculado na LEITURA (nenhum pulso
#                 chega para avisar que parou), nunca gravado.
#   sessao_caiu — o robô avisou que o Seller Center saiu da conta no perfil
#                 do AdsPower: tenta login com o cadastro de Lojas; captcha,
#                 código ou falha no cadastro precisam de intervenção.
STATUS_CANAL_PARADO = "parado"
STATUS_CANAL_SESSAO_CAIU = "sessao_caiu"

# ── Prazo de resposta (horas corridas) ───────────────────────────────────
# ML pergunta: quem pergunta no anúncio compra de quem responde primeiro.
# Amazon: a métrica é 24 h corridas, fim de semana e feriado contam.
SLA_HORAS: dict[tuple[str, str], int] = {
    ("shopee", CANAL_CHAT): 12,
    ("ml", CANAL_PERGUNTA): 1,
    ("ml", CANAL_POS_VENDA): 24,
    ("tiktok", CANAL_CHAT): 24,
    ("amazon", CANAL_EMAIL): 24,
    # Temu: a página traz um prazo por conversa (`countDownInfo.deadlineTime`,
    # guardado em `dados.robo.prazo_plataforma`), mas é só visual e o valor
    # real ainda não foi visto numa loja com conversa. 24 h até conferir.
    ("temu", CANAL_CHAT): 24,
    ("aliexpress", CANAL_CHAT): 24,
    # Magalu: pergunta e chat não têm prazo oficial publicado — vale o padrão
    # da caixa (sem entrada aqui de propósito). O SAC tem o prazo POR
    # PROTOCOLO (`due_date`), que o adaptador guarda em
    # `dados[CHAVE_PRAZO_PLATAFORMA]` e o `gravar` usa no lugar deste número;
    # sem `due_date`, o padrão.
    # Externas (02/10/2026): o carrinho parado e o comentário entram na fila
    # "Falta responder" com o prazo padrão — escrito aqui para ninguém achar
    # que foi esquecido. A pergunta no comentário só ordena (RF7: "isso só
    # ordena; não tira nada da fila"), pelo prazo próprio que o leitor das
    # redes pode gravar em `dados[CHAVE_PRAZO_PLATAFORMA]`.
    (PLATAFORMA_SITE, CANAL_CARRINHO): 24,
    (PLATAFORMA_INSTAGRAM, CANAL_COMENTARIO): 24,
    (PLATAFORMA_FACEBOOK, CANAL_COMENTARIO): 24,
    # Zap (P16): 24 h, igual à janela do WhatsApp — passou dela, só modelo pago.
    (PLATAFORMA_WHATSAPP, CANAL_ZAP): 24,
}
SLA_PADRAO_HORAS = 24

# O prazo que a PRÓPRIA plataforma deu para esta conversa (ISO 8601, UTC),
# em `atendimento_conversas.dados`. Vale mais que o SLA fixo
# (`gravar._derivar`) quando é posterior à mensagem do cliente — ou quando foi
# LIDO depois dela (`CHAVE_PRAZO_LIDO_EM`): aí vale mesmo vencido, que é a
# verdade da plataforma. Hoje: SAC da Magalu.
CHAVE_PRAZO_PLATAFORMA = "prazo_plataforma"
CHAVE_PRAZO_LIDO_EM = "prazo_plataforma_lido_em"

# De quem é a vez, quando a PRÓPRIA plataforma diz (SAC da Magalu: o status
# do protocolo), em `dados`. Sem a chave, a fila sai das mensagens (quem falou
# por último). Com ela: None = não é a vez da loja; ISO = é a vez da loja
# desde esse momento — resposta da loja DEPOIS dele (o envio pelo DaVinci)
# tira da fila até a leitura seguinte.
CHAVE_VEZ_DA_LOJA = "vez_da_loja_desde"

# ── Limite de caracteres por resposta ─────────────────────────────────────
# ML pós-venda: 350 — acima disso a API recusa a mensagem inteira.
LIMITE_CARACTERES: dict[tuple[str, str], int] = {
    ("shopee", CANAL_CHAT): 1000,
    ("ml", CANAL_PERGUNTA): 2000,
    ("ml", CANAL_POS_VENDA): 350,
    ("tiktok", CANAL_CHAT): 2000,
    ("amazon", CANAL_EMAIL): 2000,
    # Temu: o botão do Seller Center só habilita até 2000 (código da tela).
    # AliExpress: a tela não tem limite no campo; fica o padrão, que é o que
    # cabe numa resposta de chat sem virar e-mail.
    ("temu", CANAL_CHAT): 2000,
    ("aliexpress", CANAL_CHAT): 1000,
    # Magalu (doc de 30/09/2026): chat 2200, SAC 3000. A resposta de pergunta
    # não tem limite documentado: fica o padrão da caixa.
    ("magalu", CANAL_CHAT): 2200,
    ("magalu", CANAL_SAC): 3000,
    # Carrefour (M12): a API aceita de 3 a 50.000; a caixa é de chat, fica 2000.
    ("carrefour", CANAL_CHAT): 2000,
    # Resposta PÚBLICA à avaliação da Shopee (`reply_comment`): 500, o teto
    # do campo no Seller Center (a confirmar na documentação da API).
    ("shopee", CANAL_AVALIACAO): 500,
    # Resposta PÚBLICA a comentário (RF7): o Instagram corta em 2.200 (o
    # mesmo teto da legenda); a Página do Facebook aceita bem mais, 8.000.
    (PLATAFORMA_INSTAGRAM, CANAL_COMENTARIO): 2200,
    (PLATAFORMA_FACEBOOK, CANAL_COMENTARIO): 8000,
    # Texto do WhatsApp (Cloud API): 4.096 caracteres por mensagem.
    (PLATAFORMA_WHATSAPP, CANAL_ZAP): 4096,
    # Mensagem na reclamação do ML (28/10/2026): a doc não fixa o teto; 2.000
    # é o contador do Duoke na caixa "To Meli" (a maior que a loja mandou em
    # produção até aqui tinha 694).
    ("ml", CANAL_RECLAMACAO): 2000,
}
LIMITE_PADRAO_CARACTERES = 1000

# ── Para quem vai a mensagem na reclamação do ML (28/10/2026) ─────────────
# A tela escolhe "Para o comprador" ou "Para o Mercado Livre (mediador)"; o ML
# chama de `receiver_role` e só libera cada um pela AÇÃO da loja na
# reclamação (`players[respondent].available_actions`, doc "Gerenciar
# mensagem de uma reclamação"): ao comprador na etapa `claim`, ao mediador
# na etapa `dispute` (com a mediação aberta, o ML não deixa falar direto com
# o comprador). Destino → (receiver_role, a ação que libera).
PARA_COMPRADOR = "comprador"
PARA_MEDIADOR = "mediador"
DESTINOS_RECLAMACAO: dict[str, tuple[str, str]] = {
    PARA_COMPRADOR: ("complainant", "send_message_to_complainant"),
    PARA_MEDIADOR: ("mediator", "send_message_to_mediator"),
}
ROTULO_DESTINO_RECLAMACAO = {
    PARA_COMPRADOR: "Para o comprador",
    PARA_MEDIADOR: "Para o Mercado Livre (mediador)",
}
# `dados.destinos` da conversa da reclamação: os destinos que o ML libera AGORA
# (relidos a cada rodada do cron das reclamações).
CHAVE_DESTINOS_RECLAMACAO = "destinos"


def destino_da_mensagem(payload: object) -> str | None:
    """A quem a fala da LOJA na reclamação foi (`payload.para` = o `receiver_role`
    do ML) → `comprador` | `mediador`; None sem destino conhecido. PURA."""
    para = payload.get("para") if isinstance(payload, dict) else None
    return next((d for d, (papel, _) in DESTINOS_RECLAMACAO.items() if papel == para), None)


def destinos_da_reclamacao(dados: object) -> list[str]:
    """Os destinos liberados na conversa da reclamação (`dados.destinos`), na ordem. PURA."""
    brutos = dados.get(CHAVE_DESTINOS_RECLAMACAO) if isinstance(dados, dict) else None
    if not isinstance(brutos, list):
        return []
    return [d for d in DESTINOS_RECLAMACAO if d in brutos]

# ── Autor × origem ────────────────────────────────────────────────────────
# autor = QUEM escreveu na plataforma; origem = POR ONDE saiu.
# Uma resposta da loja pode ter saído pelo DaVinci (pessoa ou IA) ou por fora
# (Duoke, Seller Center, celular) — e é a origem `externo` que diz "alguém
# já respondeu por fora, a IA se cala".
AUTOR_CLIENTE = "cliente"
AUTOR_LOJA = "loja"
AUTOR_SISTEMA = "sistema"
# A plataforma falando NA reclamação (o mediador do ML, o "Com Meli"; 01/10/2026).
# Não é o comprador nem a loja: não conta como fala do cliente na fila nem
# como resposta da loja.
AUTOR_MEDIADOR = "mediador"
AUTORES = (AUTOR_CLIENTE, AUTOR_LOJA, AUTOR_SISTEMA, AUTOR_MEDIADOR)
# Quem escreveu a NOTA INTERNA (01/10/2026): a equipe, no DaVinci — não é
# autor de plataforma (fica fora de AUTORES: a nota não passa pelo
# `gravar_mensagem`). NÃO é `sistema`: o SAC da Magalu usa a última
# mensagem `sistema` para decidir de quem é a vez e para quem vai a
# resposta — uma nota `sistema` mandaria a resposta ao lugar errado.
AUTOR_EQUIPE = "equipe"

ORIGEM_CLIENTE = "cliente"
ORIGEM_HUMANO = "davinci_humano"
ORIGEM_IA = "davinci_ia"
ORIGEM_EXTERNO = "externo"
ORIGEM_SISTEMA = "sistema"
# NOTA INTERNA (01/10/2026): escrita pela equipe no DaVinci, só a equipe vê.
# Nunca é enviada, não conta como resposta, fica fora da pendência e não vai
# para a IA como fala do comprador. Vem com `tipo = TIPO_NOTA`.
ORIGEM_NOTA = "davinci_nota"
# MENSAGEM AUTOMÁTICA DO DAVINCI (05/10/2026, docs/atendimento-automacoes.md):
# o motor de automações (`services/atendimento/automacoes.py`) — menu,
# respostas das opções, "aguarde", convite, "ficou alguma dúvida", pedido
# recebido, entregue e pós-conclusão — no lugar do Duoke. A linha nasce com
# `payload.automacao` ({"codigo", "registro_id", "regra_versao", "parte"}),
# e é por essa marca que a régua (`e_mensagem_automatica`), a fila, a
# métrica e a IA sabem que ninguém da equipe escreveu.
ORIGEM_AUTO = "davinci_auto"
# As que NÓS mandamos: só elas podem ser "adotadas" quando o sync traz de
# volta a mensagem que acabamos de enviar (e só elas vão para "A conferir"
# quando o envio fica ambíguo). A nota NÃO entra: ela não sai.
ORIGENS_DAVINCI = (ORIGEM_HUMANO, ORIGEM_IA, ORIGEM_AUTO)

# Tipo da mensagem da nota interna (os outros tipos vêm da plataforma:
# texto, imagem, video, produto, pedido, arquivo, outro).
TIPO_NOTA = "nota"


def e_nota(origem: str | None, tipo: str | None = None) -> bool:
    """A mensagem é NOTA INTERNA? Quem monta fila, prévia, pendência e prompt pula ela."""
    return origem == ORIGEM_NOTA or tipo == TIPO_NOTA


# ── Estados da mensagem ───────────────────────────────────────────────────
# Entrada: `recebida`. Saída: enviando → enviada | falhou | revisar.
# `revisar` é o envio AMBÍGUO (timeout, erro sem código): pode ter saído, e
# NUNCA se retenta em cima — mensagem não se desenvia.
MSG_RECEBIDA = "recebida"
MSG_ENVIANDO = "enviando"
MSG_ENVIADA = "enviada"
MSG_FALHOU = "falhou"
MSG_REVISAR = "revisar"
# O `erro` da `revisar` que uma pessoa marcou "Não saiu" (POST
# /mensagens/{id}/conferir). No Zap, o status da Meta que chega depois para
# ela (pelo `biz_opaque`) desfaz a marcação: SAIU (`zap_entrada._status`).
ERRO_CONFERIDO_NAO_SAIU = "conferido: não saiu"
# O `erro` da mensagem da LOJA APAGADA na plataforma (03/11/2026, o "Retirar"
# do Duoke): pelo botão "apagar" do DaVinci (POST /mensagens/{id}/apagar,
# `services/atendimento/apagar.py`) ou por fora (a equipe no Duoke/Seller
# Center — a leitura da Shopee reconhece). Fica `falhou` porque o comprador
# não vê mais: o que já deixa `falhou` de fora (a fila, o "respondida", o
# envio repetido, a reconferência) vale sem migration. O texto continua na linha, só
# para a equipe; a tela troca o "não saiu" pelo selo "apagada" e não oferece
# "tentar de novo".
ERRO_APAGADA = "apagada pela loja"

# ── Situação da conversa ──────────────────────────────────────────────────
CONVERSA_ABERTA = "aberta"
CONVERSA_RESPONDIDA = "respondida"
CONVERSA_FECHADA = "fechada"
CONVERSA_BLOQUEADA = "bloqueada"

# ── Etiqueta = status atual da conversa (RF1, decidido em 01/10/2026) ─────
# UMA etiqueta por conversa, que muda sozinha quando o status muda
# (PÓS-VENDA → RECLAMAÇÃO). Quem calcula e grava é
# `services/atendimento/etiqueta.recalcular_etiqueta` — ninguém grava a
# coluna direto. CANAL NUNCA É ETIQUETA: e-mail, Zap e a própria reclamação
# são `canal`; a etiqueta é o status do pedido.
ETIQUETA_PRE_VENDA = "pre_venda"
ETIQUETA_POS_VENDA = "pos_venda"
ETIQUETA_RECLAMACAO = "reclamacao"
ETIQUETA_DEVOLUCAO = "devolucao"
ETIQUETA_AG_CANCELAMENTO = "ag_cancelamento"
# Avaliação de venda SEM resposta da loja (RF8, 02/10/2026): "AVALIAÇÃO até
# ser respondida; depois volta ao status anterior" — a pendência é o fato
# (`atendimento_avaliacoes_loja.pendente_desde`), e quando ela acaba o motor
# devolve a etiqueta que os outros fatos dão (a base ou a urgente de antes).
ETIQUETA_AVALIACAO = "avaliacao"
# Carrinho abandonado do site (RF9, 02/10/2026): CARRINHO enquanto o
# carrinho do lojista estiver aberto (`atendimento_carrinhos.situacao =
# 'aberto'`). Recuperado (o lojista finalizou pelo WhatsApp) → PÓS-VENDA
# ("virou pedido"); não recuperado em 7 dias ou resolvido à mão → a base
# (pré-venda: não há pedido).
ETIQUETA_CARRINHO = "carrinho"
# Mídia (RF7, 02/10/2026): a etiqueta PRÓPRIA das conversas de comentário e
# menção das redes. É uma BASE (como pré/pós-venda): não é "algo aberto" num
# pedido, é o que a conversa é — nunca vira indicador secundário. Rosa na tela.
ETIQUETA_MIDIA = "midia"
# Da MAIS urgente para a menos: duas coisas abertas ao mesmo tempo, vale a
# primeira e a outra vira o indicador pequeno (`etiquetas_secundarias`).
# As que vêm depois entram NO LUGAR CERTO desta ordem quando a fonte existir:
# `sac`, `atacado` e `duvidas_sugestoes` (sites) ainda sem lugar decidido.
# A Mídia fica por último: é a base das conversas de rede (nada de pedido
# compete com ela) e só aparece na ordem para o menu Filtrar e a troca à mão.
PRIORIDADE_ETIQUETAS: tuple[str, ...] = (
    ETIQUETA_RECLAMACAO,
    ETIQUETA_AG_CANCELAMENTO,
    ETIQUETA_DEVOLUCAO,
    ETIQUETA_AVALIACAO,
    ETIQUETA_CARRINHO,
    ETIQUETA_PRE_VENDA,
    ETIQUETA_POS_VENDA,
    ETIQUETA_MIDIA,
)
ETIQUETAS = PRIORIDADE_ETIQUETAS
# A etiqueta de BASE (sem nada aberto): pelo pedido ligado — e a Mídia nas
# conversas de comentário/menção. Nunca aparece como indicador secundário:
# toda conversa tem uma delas.
ETIQUETAS_BASE = (ETIQUETA_PRE_VENDA, ETIQUETA_POS_VENDA, ETIQUETA_MIDIA)
# Como a tela escreve (o histórico também: "de Pós-venda para Reclamação").
ROTULO_ETIQUETA: dict[str, str] = {
    ETIQUETA_PRE_VENDA: "Pré-venda",
    ETIQUETA_POS_VENDA: "Pós-venda",
    ETIQUETA_RECLAMACAO: "Reclamação",
    ETIQUETA_DEVOLUCAO: "Devolução",
    ETIQUETA_AG_CANCELAMENTO: "Ag. cancelamento",
    ETIQUETA_AVALIACAO: "Avaliação",
    ETIQUETA_CARRINHO: "Carrinho",
    ETIQUETA_MIDIA: "Mídia",
}


def rotulo_etiqueta(etiqueta: str | None) -> str:
    """"Reclamação", "Pós-venda"... — o id cru para etiqueta que ainda não tem nome."""
    if not etiqueta:
        return "—"
    return ROTULO_ETIQUETA.get(etiqueta, etiqueta)


# ── Troca de produto (item 4, fase 4b, 05/10/2026) ───────────────────────
# O texto da OFERTA de troca que a pessoa copia e manda ao comprador do pedido
# em "Aguardando Cancelamento" por falta de estoque
# (`troca_sugestoes.texto_oferta`). SEM NÚMERO (nem do pedido, nem preço,
# nem quantidade), SEM PRAZO e SEM MARGEM: só os nomes dos produtos, "pelo
# mesmo valor, sem custo a mais" e "se preferir, cancelamos". O lote irmão
# que o robô de lote já trocaria sozinho (nível 0) não tem texto.
TEXTO_OFERTA_TROCA = (
    "Olá! O produto que você comprou ({original}) ficou sem estoque. "
    "Podemos enviar no lugar: {novo} — pelo mesmo valor, sem custo a mais para você. "
    "Se preferir, cancelamos o pedido. Podemos seguir com a troca?"
)
# O MESMO produto de outro lote do estoque, quando o robô de lote não está
# ligado para a linha (crítica M1): o comprador confirma antes.
TEXTO_OFERTA_MESMO_PRODUTO = (
    "Olá! Para enviar o seu pedido ({original}), vamos separar o mesmo produto de "
    "outro lote do nosso estoque — pelo mesmo valor, sem custo a mais para você. "
    "Se preferir, cancelamos o pedido. Podemos seguir assim?"
)


# ── Reclamações, mediações e devoluções da plataforma (RF2) ──────────────
# `atendimento_reclamacoes.tipo`. A reclamação do ML que subiu para a
# plataforma decidir é `mediacao`; Shopee/TikTok: disputa = `reclamacao`,
# pedido de devolução/reembolso = `devolucao`.
RECLAMACAO_TIPO_RECLAMACAO = "reclamacao"
RECLAMACAO_TIPO_MEDIACAO = "mediacao"
RECLAMACAO_TIPO_DEVOLUCAO = "devolucao"
TIPOS_RECLAMACAO = (
    RECLAMACAO_TIPO_RECLAMACAO,
    RECLAMACAO_TIPO_MEDIACAO,
    RECLAMACAO_TIPO_DEVOLUCAO,
)
# Os tipos que viram a etiqueta RECLAMAÇÃO (o resto, DEVOLUÇÃO). ABERTA =
# `encerrada_em IS NULL` — o `status` é o da plataforma, cru (cada uma tem o
# seu vocabulário), e não decide nada sozinho.
TIPOS_QUE_SAO_RECLAMACAO = (RECLAMACAO_TIPO_RECLAMACAO, RECLAMACAO_TIPO_MEDIACAO)

# ── Avaliações de venda (RF8, 02/10/2026) ─────────────────────────────────
# As plataformas lidas (`services/atendimento/avaliacoes.py`). TikTok,
# Magalu e Amazon ficam de fora: sem API de avaliação para o vendedor.
PLATAFORMAS_AVALIACAO = ("shopee", "ml")
# As que deixam a LOJA responder pela API (resposta pública, no anúncio).
PLATAFORMAS_RESPONDEM_AVALIACAO = frozenset({"shopee"})
# Nota "baixa" (1–3): o destaque na lista e, no ML, o que vira pendência.
NOTA_BAIXA_AVALIACAO = 3

# ── Sites: carrinho abandonado (RF9, 02/10/2026) ──────────────────────────
# Os sites lidos (o nome é o do token em `sites_estoque_tokens`, o mesmo do
# GET /api/sites/estoque) e o endereço de produção de cada um. O endereço
# pode ser trocado sem deploy de código por `atendimento_sites_urls` (o
# ensaio local aponta para o PHP no localhost).
SITES = ("charlots", "uranyx")
NOME_SITE: dict[str, str] = {"charlots": "Charlots", "uranyx": "Uranyx"}
URL_SITE: dict[str, str] = {
    "charlots": "https://charlots.com.br",
    "uranyx": "https://uranyx.com.br",
}
# A rota de LEITURA que cada site expõe ao DaVinci (o contrato exato está no
# topo de `services/atendimento/carrinhos.py` e no LEIA-ME do pacote do site):
# GET, `Authorization: Bearer <token do site>`.
ROTA_CARRINHOS_DO_SITE = "/api/davinci/carrinhos"
# `atendimento_carrinhos.situacao`. ABERTO = parado há mais de
# `atendimento_carrinho_horas` e ainda sem desfecho. Só um aberto por
# (site, lojista) — índice único parcial no banco.
CARRINHO_ABERTO = "aberto"
# O lojista finalizou pelo WhatsApp depois de o carrinho ficar parado (o
# evento `finalizado` do site): "virou pedido".
CARRINHO_RECUPERADO = "recuperado"
# Passou `CARRINHO_DIAS_RECUPERACAO` sem finalizar, ou o lojista esvaziou o
# carrinho sem pedir.
CARRINHO_NAO_RECUPERADO = "nao_recuperado"
# Alguém da equipe marcou como resolvido na tela (sem lembrete por enquanto).
CARRINHO_RESOLVIDO = "resolvido"
SITUACOES_CARRINHO = (
    CARRINHO_ABERTO,
    CARRINHO_RECUPERADO,
    CARRINHO_NAO_RECUPERADO,
    CARRINHO_RESOLVIDO,
)
# Por que o carrinho saiu de aberto (`atendimento_carrinhos.motivo_fim`).
FIM_CARRINHO_FINALIZADO = "finalizado_whatsapp"
FIM_CARRINHO_ESVAZIADO = "esvaziado"
FIM_CARRINHO_PRAZO = "prazo"
FIM_CARRINHO_RESOLVIDO = "marcado_resolvido"
# RF9: "sem compra depois de um prazo [sugestão: 7 dias] → não recuperado".
CARRINHO_DIAS_RECUPERACAO = 7

# ── Redes: comentários e menções (RF7, 02/10/2026) ────────────────────────
# Só as publicações dos últimos N dias são lidas (mídia mais velha raramente
# ganha comentário novo, e cada uma custa uma chamada à Graph API).
MIDIA_DIAS_LEITURA = 30
# `atendimento_publicacoes.tipo`: a publicação da PRÓPRIA conta (os
# comentários dela viram conversa) ou a de outra pessoa que MARCOU a marca
# (IG `/tags`: a menção vira conversa com a legenda dela).
PUBLICACAO_PROPRIA = "propria"
PUBLICACAO_MENCAO = "mencao"
TIPOS_PUBLICACAO = (PUBLICACAO_PROPRIA, PUBLICACAO_MENCAO)
# Resposta privada a um comentário ("Responder no Direct"): uma mensagem,
# até 7 dias depois do comentário (regra da Meta para o Instagram).
RESPOSTA_PRIVADA_DIAS = 7
# RF7: "Perguntas vão para o topo: comentário com '?' ou palavras como ..."
# Só ORDENA (o leitor das redes dá à pergunta um prazo mais curto); não tira
# nada da fila. Sem acento e minúsculas (comparação por palavra inteira,
# depois de `normalizar_inicio`).
PALAVRAS_PERGUNTA: tuple[str, ...] = (
    "quanto",
    "qual",
    "quais",
    "quando",
    "onde",
    "como",
    "tem",
    "vende",
    "vendem",
    "entrega",
    "entregam",
    "frete",
    "prazo",
    "preco",
    "valor",
    "link",
    "cupom",
    "disponivel",
    "aluga",
    "alugam",
)
# A pergunta no comentário ganha este prazo (horas) em vez do padrão.
SLA_PERGUNTA_COMENTARIO_HORAS = 4

# ── Estados do rascunho da IA ─────────────────────────────────────────────
# substituido = alguém respondeu sem usar a sugestão (pelo DaVinci ou por fora)
# bloqueado   = a IA não produziu texto que possa sair
RASCUNHO_PENDENTE = "pendente"
RASCUNHO_ENVIADO = "enviado"
RASCUNHO_EDITADO = "editado"
RASCUNHO_DESCARTADO = "descartado"
RASCUNHO_SUBSTITUIDO = "substituido"
RASCUNHO_BLOQUEADO = "bloqueado"

# O que a pessoa fez com a sugestão — o material do aprendizado.
# `observou` = nota dada à sugestão AINDA pendente, no modo observação (nada
# sai pelo DaVinci; a pessoa só diz se a IA acertou). Nunca vira exemplo para
# a IA, e é PROVISÓRIA: quando a sugestão sai da caixa (enviada pelo DaVinci,
# substituída pela resposta de fora, descartada), a ação vira a de verdade e
# a nota fica.
AVALIACAO_OBSERVOU = "observou"
# O nome que o router usa (contrato da parte 2): um lugar só para a string.
ACAO_OBSERVOU = AVALIACAO_OBSERVOU
AVALIACAO_ACOES = (
    "enviou_igual",
    "editou",
    "descartou",
    "escreveu_do_zero",
    AVALIACAO_OBSERVOU,
)
# O que saiu pelo DaVinci com o texto da sugestão (igual ou editado): o
# `texto_final` é resposta aprovada por pessoa.
ACOES_QUE_SAIRAM = ("enviou_igual", "editou")
# A REVISÃO DIÁRIA do que saiu sozinho (13/11/2026, o Eduardo): o envio da IA não grava
# avaliação (não conta como aprovação da equipe); a revisão grava esta, com a nota (👍/👎)
# e a correção. Fora de `AVALIACAO_ACOES` de propósito: só a tela da revisão a cria. O
# juiz a conta na régua do assunto (ok = acerto, erro = erro), e a correção entra no banco.
AVALIACAO_AUTOMATICO = "automatico"
# A nota que a pessoa dá (👍/👎).
NOTA_OK = "ok"
NOTA_ERRO = "erro"

# ── Mensagem sem texto da plataforma ──────────────────────────────────────
# O que não é texto, imagem, vídeo, produto nem pedido (figurinha, aviso,
# FAQ, cupom...) e não traz texto próprio: o balão e a prévia da lista
# mostram um RÓTULO em português. O código cru da API ("[sticker]",
# "[EMOTICONS]", "[faq_liveagent]") não diz nada a quem atende — e a IA lê o
# mesmo texto. O conteúdo cru continua no `payload` da mensagem.
ROTULO_TIPO_PLATAFORMA = {
    # Shopee (`message_type`, minúsculo)
    "sticker": "Figurinha",
    "notification": "Aviso da plataforma",
    "system": "Aviso da plataforma",
    "faq": "Pergunta do FAQ",
    "faq_liveagent": "Pergunta do FAQ",
    "bundle_message": "Resposta automática (FAQ)",
    "voucher": "Cupom",
    # TikTok (`type`, maiúsculo na API; a chave aqui é em minúsculo)
    "emoticons": "Figurinha",
    "coupon_card": "Cupom",
    "allocated_service": "Atendente designado",
    "buyer_enter_from_transfer": "Conversa transferida",
    # WhatsApp (`messages[].type` da Cloud API; o `sticker` já está acima)
    "audio": "Áudio",
    "location": "Localização",
    "contacts": "Contato",
    "interactive": "Botão",
    "button": "Botão",
}
ROTULO_TIPO_DESCONHECIDO = "Mensagem"


def rotulo_tipo_plataforma(tipo: str | None) -> str:
    """"[Figurinha]", "[Aviso da plataforma]"... — "[Mensagem]" para o que não conhecemos."""
    chave = (tipo or "").strip().lower()
    return f"[{ROTULO_TIPO_PLATAFORMA.get(chave, ROTULO_TIPO_DESCONHECIDO)}]"


# ── Categorias de atendimento ─────────────────────────────────────────────
# A lista OFICIAL de assuntos até o manual base entrar: com a tabela
# `atendimento_categorias` preenchida, a IA lê de lá
# (`manual.categorias_ativas`); vazia, vale esta. Um lugar só no código —
# ninguém mais escreve a lista.
CATEGORIAS = (
    "rastreio",
    "prazo_envio",
    "nota_fiscal",
    "duvida_produto",
    "troca_devolucao",
    "cancelamento",
    "defeito",
    "reembolso",
    "garantia",
    "endereco",
    "desconto",
    "reclamacao_forte",
    "agradecimento",
    "outro",
)
# Assunto que envolve dinheiro, direito do consumidor (art. 49 do CDC) ou dado
# pessoal: a IA pode sugerir, mas quem envia é pessoa — sempre.
CATEGORIAS_SO_HUMANO = (
    "troca_devolucao",
    "cancelamento",
    "defeito",
    "reembolso",
    "garantia",
    "endereco",
    "desconto",
    "reclamacao_forte",
)

# Nome e DESCRIÇÃO de cada assunto: a IA classifica pela descrição, não pelo
# id ("prazo_envio" sozinho não diz se "já foi postado?" é prazo ou
# rastreio). É o que vale com a tabela `atendimento_categorias` vazia.
CATEGORIAS_INFO: dict[str, tuple[str, str]] = {
    "rastreio": (
        "Rastreio",
        "O pedido JÁ FOI ENVIADO e o cliente quer saber onde está, por que não chegou "
        "ou o código de rastreio.",
    ),
    "prazo_envio": (
        "Prazo de envio",
        "O pedido AINDA NÃO FOI ENVIADO e o cliente quer saber quando vai ser postado "
        "ou despachado.",
    ),
    "nota_fiscal": ("Nota fiscal", "Pede a nota fiscal (NF-e, DANFE) ou um dado dela."),
    "duvida_produto": (
        "Dúvida sobre o produto",
        "Pergunta sobre o produto: medida, cor, material, compatibilidade, "
        "disponibilidade, como usar.",
    ),
    "troca_devolucao": (
        "Troca ou devolução",
        "Quer trocar (tamanho, cor, modelo) ou devolver o produto.",
    ),
    "cancelamento": ("Cancelamento", "Quer cancelar a compra, ou pergunta se ainda dá."),
    "defeito": (
        "Defeito ou avaria",
        "O produto chegou quebrado, com defeito, danificado, faltando peça ou diferente "
        "do anúncio.",
    ),
    "reembolso": ("Reembolso", "Quer o dinheiro de volta, estorno, ou pergunta dele."),
    "garantia": ("Garantia", "Pergunta sobre a garantia ou quer acioná-la."),
    "endereco": ("Endereço", "Quer mudar ou confirmar o endereço de entrega."),
    "desconto": ("Desconto", "Pede desconto, cupom, preço menor ou frete grátis."),
    "reclamacao_forte": (
        "Reclamação forte",
        "Cliente irritado: ameaça Procon, Reclame Aqui ou Justiça, fala em golpe ou xinga.",
    ),
    "agradecimento": (
        "Agradecimento",
        "Só agradece, elogia ou confirma que recebeu — não pede nada.",
    ),
    "outro": ("Outro assunto", "Nenhum dos assuntos acima."),
}

# ── Lacunas ───────────────────────────────────────────────────────────────
# As únicas lacunas que a IA pode escrever na resposta; o CÓDIGO preenche
# com o dado do pedido (ia.preencher). O manual base diz quais cada assunto
# usa (`atendimento_categorias.lacunas`).
LACUNAS = (
    "numero_pedido",
    "rastreio",
    "transportadora",
    "previsao_entrega",
    "data_envio",
    "nf_numero",
)

# ── Caixa Humano (09/10/2026) ─────────────────────────────────────────────
# Ao lado da Caixa, só o que a IA NÃO pode responder e falta responder — o
# que ela mandaria para pessoa (`services/atendimento/humano.py`). Os códigos
# dos motivos, da MAIS importante para a menos (o chip da lista mostra o
# primeiro). Ficam gravados em `atendimento_conversas.dados.humano`: só o
# código, nunca texto de comprador.
HUMANO_RECLAMACAO = "reclamacao"
HUMANO_AG_CANCELAMENTO = "ag_cancelamento"
HUMANO_DEVOLUCAO = "devolucao"
HUMANO_CHAMADO = "chamado"
HUMANO_AVALIACAO = "avaliacao"
HUMANO_ALERTA = "alerta"
HUMANO_XINGAMENTO = "xingamento"
HUMANO_ATENDENTE = "atendente"
HUMANO_INSTRUCAO = "instrucao"
HUMANO_EMAIL = "e_mail"
HUMANO_PEDIDO_NAO_ACHADO = "pedido_nao_achado"
HUMANO_SEM_DADO = "sem_dado"
HUMANO_ASSUNTO = "assunto"
# O canal com o AGENTE (Claude, 20/10/2026, spec 6.6): a régua "ação de
# pessoa" (`agente.acao_pessoa.gatilhos`) no lugar do assunto só de pessoa —
# os códigos da ação (`segurar_envio`, `enviar_arquivo_nf`...) vão nos
# `assuntos` da triagem. Fica onde o assunto fica na ordem.
HUMANO_ACAO_PESSOA = "acao_pessoa"
HUMANO_SO_ANEXO = "so_anexo"
HUMANO_IA = "ia"
# "Ou responde ou vai para pessoa" (14/10/2026, o dono no piloto da Kia): na
# loja num modo da Caixa Humano (hoje o Automático), a IA não respondeu em
# `humano.ESPERA_IA_MIN` minutos depois da última mensagem do cliente (fora
# da janela de 7 dias dela, limite do provedor, sugestão barrada ou que não
# saiu, conversa que ela nem pegou). Não é gravado: entra na hora, pela
# consulta (`humano.ia_sem_resposta_sql`), como a IA pausada.
HUMANO_IA_SEM_RESPOSTA = "ia_sem_resposta"
# A conversa BLOQUEADA (a plataforma não deixa responder pelo DaVinci: a
# reclamação só leitura, a avaliação do ML, a janela do TikTok) entra só com
# um motivo de ESTADO (`HUMANO_DE_ESTADO`), e com este junto: quem resolve
# é uma pessoa, na plataforma.
HUMANO_BLOQUEADA = "bloqueada"
# A triagem desta conversa deu erro: na dúvida, ela aparece (e a rodada só
# tenta de novo na revisão de 30 min, sem travar a fila).
HUMANO_FALHA = "falha"
# Não é gravado: a tela pausou a IA nesta conversa (entra na hora, pela consulta).
HUMANO_IA_PAUSADA = "ia_pausada"
# A oferta do brinde saiu nesta conversa (05/11/2026): a IA não sabe dela e poderia
# negar o brinde; por 7 dias, quem responde é pessoa (`ia._oferta_de_brinde_recente`).
HUMANO_OFERTA_BRINDE = "oferta_de_brinde"
# Os motivos do estado do pedido/conversa (os únicos que põem a bloqueada na Caixa Humano).
HUMANO_DE_ESTADO = frozenset(
    {
        HUMANO_RECLAMACAO,
        HUMANO_AG_CANCELAMENTO,
        HUMANO_DEVOLUCAO,
        HUMANO_CHAMADO,
        HUMANO_AVALIACAO,
    }
)
ORDEM_HUMANO: tuple[str, ...] = (
    HUMANO_RECLAMACAO,
    HUMANO_AG_CANCELAMENTO,
    HUMANO_DEVOLUCAO,
    HUMANO_CHAMADO,
    HUMANO_AVALIACAO,
    HUMANO_BLOQUEADA,
    HUMANO_ALERTA,
    HUMANO_XINGAMENTO,
    HUMANO_ATENDENTE,
    HUMANO_INSTRUCAO,
    HUMANO_EMAIL,
    HUMANO_PEDIDO_NAO_ACHADO,
    HUMANO_SEM_DADO,
    HUMANO_ACAO_PESSOA,
    HUMANO_ASSUNTO,
    HUMANO_SO_ANEXO,
    HUMANO_IA,
    HUMANO_OFERTA_BRINDE,
    HUMANO_IA_SEM_RESPOSTA,
    HUMANO_FALHA,
    HUMANO_IA_PAUSADA,
)
# Como a tela escreve (a API manda junto; a tela só tem reserva para código novo).
ROTULO_HUMANO: dict[str, str] = {
    HUMANO_RECLAMACAO: "Reclamação aberta",
    HUMANO_AG_CANCELAMENTO: "Pedido em Ag. cancelamento",
    HUMANO_DEVOLUCAO: "Pedido com devolução",
    HUMANO_CHAMADO: "Pedido com chamado aberto",
    HUMANO_AVALIACAO: "Avaliação com nota baixa",
    HUMANO_BLOQUEADA: "Bloqueada: responder na plataforma",
    HUMANO_ALERTA: "Procon, Justiça ou golpe",
    HUMANO_XINGAMENTO: "Cliente exaltado",
    HUMANO_ATENDENTE: "Pediu atendente",
    HUMANO_INSTRUCAO: "Texto com cara de instrução",
    HUMANO_EMAIL: "E-mail: só pessoa",
    HUMANO_PEDIDO_NAO_ACHADO: "Pedido não achado no sistema",
    HUMANO_SEM_DADO: "Falta dado (rastreio/NF)",
    HUMANO_ACAO_PESSOA: "Ação de pessoa",
    HUMANO_ASSUNTO: "Assunto só de pessoa",
    HUMANO_SO_ANEXO: "Só foto/vídeo/arquivo",
    HUMANO_IA: "A IA marcou: precisa de pessoa",
    HUMANO_OFERTA_BRINDE: "Oferta de brinde enviada",
    HUMANO_IA_SEM_RESPOSTA: "A IA não respondeu",
    HUMANO_FALHA: "Não deu para triar: confira",
    HUMANO_IA_PAUSADA: "IA pausada",
}


def rotulo_humano(codigo: str) -> str:
    """"Reclamação aberta", "Pediu atendente"... — o código cru para motivo sem nome."""
    return ROTULO_HUMANO.get(codigo, codigo)


# ── Manual da IA: tipo da regra (parte 2, P7) ─────────────────────────────
# A ordem da tupla é a ordem no prompt:
#   seguranca — vale para TODA mensagem e vem primeiro;
#   categoria — só entra quando a mensagem foi classificada no assunto dela
#               (sem categoria = geral, entra sempre);
#   estilo    — tom e assinatura, por último.
TIPO_REGRA_SEGURANCA = "seguranca"
TIPO_REGRA_CATEGORIA = "categoria"
TIPO_REGRA_ESTILO = "estilo"
TIPOS_REGRA = (TIPO_REGRA_SEGURANCA, TIPO_REGRA_CATEGORIA, TIPO_REGRA_ESTILO)
# Menor = mais importante (vem antes dentro do mesmo tipo).
PRIORIDADE_REGRA_PADRAO = 100


# ── Agente de atendimento (Claude, 20/10/2026) ───────────────────────────
# O agente com ferramentas só de leitura, ligado canal por canal
# (`agente_config.agente_ligado`). O legado (canal sem agente) não lê nada
# daqui: `CATEGORIAS_SO_HUMANO` continua valendo para ele e para a Caixa
# Humano desses canais, sem mudança.
#
# O `prompt_versao` do rascunho do agente: é por ele que o envio, o reenvio,
# a reavaliação e a Caixa Humano sabem que a régua é a do agente (ações de
# pessoa + `auto_orientacao`) e não a do assunto.
PROMPT_VERSAO_AGENTE = "ag1"

# Os assuntos de ORIENTAÇÃO: os 14 "só pessoa" do manual base menos
# `reclamacao_forte` e `marca_autorizacao`, que caem sempre num gatilho de
# pessoa (código `juridico_fraude_ofensa`). No caminho do agente o assunto não
# manda para pessoa: ele orienta (spec 6.4) e só vai para pessoa com uma ação
# (`ACOES_PESSOA`). Sai sozinho só o assunto que o dono pôs no
# `auto_orientacao` do canal, um a um, depois do replay.
ASSUNTOS_ORIENTACAO: tuple[str, ...] = (
    "cancelamento",
    "troca_devolucao",
    "reembolso",
    "garantia",
    "defeito",
    "item_errado_faltando",
    "entrega_nao_recebida",
    "endereco",
    "desconto",
    "divergencia_anuncio",
    "substituicao_estoque",
    "outro",
)

# Os assuntos de DADO DO PRODUTO que, com o agente, NUNCA saem sozinhos (a
# decisão do Eduardo da revisão 2 de 20/10/2026; o código passou a garantir no
# ajuste r3): `ficha.CATEGORIAS_DA_FICHA` + resistência à água e condição. A
# trava do envio (`ia.trava_do_agente`), o pré-filtro do reenvio, a rota do
# canal (o `auto_agente` recusa com 422) e a trava da ficha no automático
# (`ia.conferir_saida(agente=True)`, mesmo sem a ficha). A mesma lista da tela
# (`AtendimentoPlataforma.vue`, "sempre pessoa confere"). Liberações do dono de
# 23/10/2026: menos a água, saem sozinhos pelo anúncio da conversa
# (`ASSUNTOS_LIBERADOS_PELO_ANUNCIO`, logo abaixo) — o `auto_agente` continua sem eles.
ASSUNTOS_SO_PESSOA_NO_AGENTE: tuple[str, ...] = (
    "o_que_e_o_anuncio",
    "espec_celular",
    "espec_mala",
    "espec_eletro",
    "espec_outros",
    "conteudo_da_caixa",
    "duvida_produto",
    "resistencia_agua",
    "originalidade_condicao",
)

# Liberações do dono (23/10/2026, L1 e L2: "quero que ele responda quase tudo, como um
# atendente humano"): dos assuntos acima, os que saem SOZINHOS quando a resposta se apoia
# só nos dados do ANÚNCIO DA CONVERSA (título, atributos, descrição, variações e as
# especificações de fonte "anuncio"), cita a ficha dele e passa por todas as checagens
# (`checagens.liberacao_pelo_anuncio`, marca `fatos.agente.produto_pelo_anuncio`), com o
# assunto no `auto_categorias` do canal — o `auto_agente` continua sem eles (a rota recusa).
# A condição (L2) só como a "condicao" que o anúncio declara. Fora: a resistência à água
# (continua só pelo título e sempre com pessoa).
ASSUNTO_CONDICAO = "originalidade_condicao"
ASSUNTOS_LIBERADOS_PELO_ANUNCIO: tuple[str, ...] = tuple(
    a for a in ASSUNTOS_SO_PESSOA_NO_AGENTE if a != "resistencia_agua"
)

# As decisões do dono de 05/11/2026 sobre o Mercado Livre. Endereço: a loja nunca altera o endereço
# de uma compra, postada ou não ("o mercado livre não permite alterarmos dados do cliente por
# questão de segurança", 91e36877), e a ação `alterar_endereco` não existe lá.
PLATAFORMAS_SEM_ALTERAR_ENDERECO = frozenset({"ml"})
RESPOSTA_ENDERECO_ML = (
    "O Mercado Livre não permite que a loja altere o endereço de uma compra, por questão de "
    "segurança."
)
# Atacado: a resposta da equipe, palavra por palavra (070f1828, 378b1cd9, 8f27c582). É fixa e o
# envio só a aceita igual (`enviar._texto_com_isencao_do_agente`).
FRASE_ATACADO_ML = "20% de desconto, informe o modelo específico que envie um anúncio de atacado"

# A régua "ação de pessoa" (spec 6.3): vai para pessoa só quando alguém
# precisa AGIR (anexar, mudar, segurar, abrir chamado, analisar) ou DECIDIR
# (exceção, desconto, brinde, fora da plataforma), ou bate trava dura. O
# código detecta o que dá e sempre vence; o modelo pode acrescentar, nunca
# tirar. Na ordem da régua (é a ordem do prompt e do `Literal` da saída).
ACAO_AG_CANCELAMENTO = "ag_cancelamento"
ACAO_JURIDICO_FRAUDE_OFENSA = "juridico_fraude_ofensa"
ACAO_RECLAMACAO_ABERTA = "reclamacao_aberta"
ACAO_AVALIACAO_BAIXA = "avaliacao_baixa"
ACAO_INSTRUCAO = "instrucao"
ACAO_PEDIU_PESSOA = "pediu_pessoa"
ACAO_SEGURAR_ENVIO = "segurar_envio"
ACAO_ALTERAR_ENDERECO = "alterar_endereco"
ACAO_ENVIAR_ARQUIVO_NF = "enviar_arquivo_nf"
ACAO_ANALISAR_EVIDENCIA = "analisar_evidencia"
ACAO_ABRIR_CHAMADO = "abrir_chamado"
ACAO_APROVAR_FORA_DA_PLATAFORMA = "aprovar_fora_da_plataforma"
ACAO_DESCONTO_BRINDE = "desconto_brinde"
ACAO_EXCECAO = "excecao"
ACAO_DADO_INDISPONIVEL = "dado_indisponivel"
ACOES_PESSOA: tuple[str, ...] = (
    ACAO_AG_CANCELAMENTO,
    ACAO_JURIDICO_FRAUDE_OFENSA,
    ACAO_RECLAMACAO_ABERTA,
    ACAO_AVALIACAO_BAIXA,
    ACAO_INSTRUCAO,
    ACAO_PEDIU_PESSOA,
    ACAO_SEGURAR_ENVIO,
    ACAO_ALTERAR_ENDERECO,
    ACAO_ENVIAR_ARQUIVO_NF,
    ACAO_ANALISAR_EVIDENCIA,
    ACAO_ABRIR_CHAMADO,
    ACAO_APROVAR_FORA_DA_PLATAFORMA,
    ACAO_DESCONTO_BRINDE,
    ACAO_EXCECAO,
    ACAO_DADO_INDISPONIVEL,
)
# Como a tela escreve (o motivo do rascunho e o chip da Caixa Humano).
ROTULO_ACAO_PESSOA: dict[str, str] = {
    ACAO_AG_CANCELAMENTO: "Pedido em Ag. cancelamento",
    ACAO_JURIDICO_FRAUDE_OFENSA: "Procon, Justiça, golpe ou ofensa",
    ACAO_RECLAMACAO_ABERTA: "Reclamação aberta",
    ACAO_AVALIACAO_BAIXA: "Avaliação com nota baixa",
    ACAO_INSTRUCAO: "Texto com cara de instrução",
    ACAO_PEDIU_PESSOA: "Insistiu em falar com pessoa",
    ACAO_SEGURAR_ENVIO: "Segurar o envio (cancelamento antes da postagem)",
    ACAO_ALTERAR_ENDERECO: "Alterar o endereço antes da postagem",
    ACAO_ENVIAR_ARQUIVO_NF: "Enviar o arquivo da NF",
    ACAO_ANALISAR_EVIDENCIA: "Analisar foto ou vídeo",
    ACAO_ABRIR_CHAMADO: "Abrir chamado (entrega)",
    ACAO_APROVAR_FORA_DA_PLATAFORMA: "Aprovar fora da plataforma",
    ACAO_DESCONTO_BRINDE: "Desconto, brinde ou condição especial",
    ACAO_EXCECAO: "Exceção à política",
    ACAO_DADO_INDISPONIVEL: "Falta o dado para responder",
}


def rotulo_acao_pessoa(codigo: str) -> str:
    """ "Analisar foto ou vídeo"... — o código cru para ação sem nome."""
    return ROTULO_ACAO_PESSOA.get(codigo, codigo)


# Fatos da loja (`atendimento_fatos`): os ESCOPOS e as FONTES válidos — os
# mesmos dos CHECKs da tabela (o teste confere).
FATO_ESCOPO_GLOBAL = "global"
FATO_ESCOPO_PLATAFORMA = "plataforma"
FATO_ESCOPO_LOJA = "loja"
FATO_ESCOPO_ANUNCIO = "anuncio"
FATO_ESCOPO_PRODUTO = "produto"
FATO_ESCOPO_SKU = "sku"
FATO_ESCOPO_MARCA = "marca"
FATO_ESCOPOS: tuple[str, ...] = (
    FATO_ESCOPO_GLOBAL,
    FATO_ESCOPO_PLATAFORMA,
    FATO_ESCOPO_LOJA,
    FATO_ESCOPO_ANUNCIO,
    FATO_ESCOPO_PRODUTO,
    FATO_ESCOPO_SKU,
    FATO_ESCOPO_MARCA,
)
FATO_FONTE_MANUAL = "manual"
FATO_FONTE_FRASE_RAPIDA = "frase_rapida"
FATO_FONTE_CORRECAO = "correcao"
FATO_FONTE_DONO = "dono"
# Recusa padrão (spec 5.2): aprovada, o agente responde a recusa sozinho
# ("não enviamos brinde nem amostra"); sem ela, vai para pessoa decidir.
FATO_FONTE_RECUSA_PADRAO = "recusa_padrao"
# A página de produto do site da marca (aprovada como fonte em 20/10/2026).
FATO_FONTE_SITE = "site"
FATO_FONTES: tuple[str, ...] = (
    FATO_FONTE_MANUAL,
    FATO_FONTE_FRASE_RAPIDA,
    FATO_FONTE_CORRECAO,
    FATO_FONTE_DONO,
    FATO_FONTE_RECUSA_PADRAO,
    FATO_FONTE_SITE,
)

# De onde veio cada par pergunta × resposta da equipe (`atendimento_pares`):
# a resposta dada fora do DaVinci (Duoke, Seller Center), a escrita pela
# pessoa no DaVinci, o rascunho que a pessoa editou ou mandou igual, e a
# correção da avaliação negativa. A resposta do agente enviada sozinha NUNCA
# vira par.
PAR_FONTE_EXTERNO = "externo"
PAR_FONTE_HUMANO = "davinci_humano"
PAR_FONTE_EDITOU = "davinci_editou"
PAR_FONTE_IGUAL = "davinci_igual"
PAR_FONTE_CORRECAO = "correcao"
FONTES_PAR: tuple[str, ...] = (
    PAR_FONTE_EXTERNO,
    PAR_FONTE_HUMANO,
    PAR_FONTE_EDITOU,
    PAR_FONTE_IGUAL,
    PAR_FONTE_CORRECAO,
)


@dataclass
class ResultadoSync:
    """O que um adaptador devolve de uma rodada de leitura de um canal.

    `status` vai para `atendimento_canais.status` (ok | sem_escopo | erro).
    `erro` é texto de OPERAÇÃO (código, HTTP) — nunca conteúdo de comprador.
    """

    status: str = "ok"
    conversas_novas: int = 0
    conversas_atualizadas: int = 0
    mensagens_novas: int = 0
    nao_lidas: int | None = None
    erro: str | None = None


@dataclass
class ResultadoEnvio:
    """O que um adaptador devolve de um envio.

    ok=True e `externo_id` = saiu. `ambiguo=True` = pode ter saído (timeout,
    erro sem código): vira `revisar` e NUNCA se retenta. `bloqueio` = a
    plataforma não deixa mais responder nesta conversa (a conversa vira
    `bloqueada` com esse motivo). `payload` = resposta crua, para depurar.
    """

    ok: bool
    externo_id: str | None = None
    ambiguo: bool = False
    erro: str | None = None
    bloqueio: str | None = None
    payload: dict = field(default_factory=dict)


def sla_horas(plataforma: str, canal: str) -> int:
    """Horas corridas para responder antes de a conversa contar como atrasada."""
    return SLA_HORAS.get((plataforma, canal), SLA_PADRAO_HORAS)


def limite_caracteres(plataforma: str, canal: str) -> int:
    """Tamanho máximo de uma resposta no canal (o validador e a tela usam)."""
    return LIMITE_CARACTERES.get((plataforma, canal), LIMITE_PADRAO_CARACTERES)


def reclamacao_aberta(dados: object) -> bool:
    """A conversa tem reclamação/mediação aberta no ML (`dados.claim_ids`)?

    O adaptador do ML regrava `claim_ids` a cada leitura do pack. Com ela
    aberta, quem responde é pessoa: o que se diz ali entra na mediação.

    Medido em produção (01/10/2026): o ML NÃO esvazia `claim_ids` quando a
    reclamação acaba (nem tira a de cancelamento). Aqui isso só deixa a IA e
    o envio mais cautelosos (pessoa responde); a ETIQUETA usa a regra estrita
    de `etiqueta_fatos._claims_do_pack` (chat bloqueado pela reclamação).
    """
    return isinstance(dados, dict) and bool(dados.get("claim_ids"))


# Temu e AliExpress: nada sai pelo DaVinci (a pessoa responde no Seller
# Center) — o automático nunca vale para elas.
# A Amazon saiu daqui em 15/12/2026 (o Marco: "temos que liberar a Amazon pro agente do
# atendimento também responder automaticamente"): com o canal em `auto` e o agente ligado, o
# rascunho que passa nas travas sai pelo e-mail da conta, como o da pessoa. O motivo de antes (a
# resposta dada no Seller Central não chegava à caixa: o silêncio não provava que ninguém
# respondeu) ficou menor desde 08/10/2026 — a cópia do Seller Central entra na conversa quando só
# uma casa; no empate ela espera a escolha da pessoa, e ali o agente pode responder de novo.
PLATAFORMAS_SEM_AUTO = frozenset(PLATAFORMAS_ROBO)


# ── Resposta automática da loja (Duoke) ───────────────────────────────────
# O robô do Duoke responde sozinho ("selecione sua dúvida", "sua mensagem foi
# recebida"...) pela mesma API da pessoa, então chega como mensagem DA LOJA.
# Ela não responde o comprador: a conversa continua esperando uma pessoa
# (01/10/2026: a Shopee ATV tinha 7 conversas esperando e a Caixa mostrava 2).
# Começo do texto, sem acento e em minúsculas; medido em 13 lojas Shopee
# (2.499 / 638 / 259 envios). Modelo novo do Duoke = acrescentar aqui.
RESPOSTAS_AUTOMATICAS: tuple[str, ...] = (
    # Robô de atendimento do Duoke (Shopee, ML e TikTok).
    "ola, por favor selecione sua duvida",
    "ola, a sua mensagem foi recebida",
    "descreva sua duvida que assim que um atendente",
    # As respostas das opções 1, 2, 3 e 5 do robô (05/10/2026). Contavam como
    # "a loja respondeu", mas são o robô: medido em produção (14 dias), na
    # Shopee 125 das 152 saíram exatamente 12 h depois do menu (o ciclo do
    # robô), nenhuma entre 5 min e 12 h, e as outras em ciclos seguintes; no
    # ML, o mesmo. A opção 1 do ML tem texto próprio.
    "a entrega e feita pela shopee, nao temos acesso ao transporte",
    "a entrega e feita pelo mercado livre, nao temos acesso ao transporte",
    "todos nossos produtos sao enviados com nota fiscal",
    "o pedido pode ser encerrado a qualquer momento antes do envio",
    "por favor, descreva qual e o defeito do produto",
    # Campanhas automáticas (pedido, entrega, carrinho, "ficou alguma
    # dúvida?"). Na Shopee chegam como `sistema`; no TikTok, como da LOJA.
    # Nenhuma responde o que o comprador perguntou. O "bom dia! ficou alguma
    # dúvida em que eu possa te ajudar" SAIU em 05/10/2026: é pessoa (medido
    # em 14 dias: nenhuma a 12 h do menu, das 7 h às 13 h, espaçamento de
    # gente) — contando como automática, escondia uma resposta da equipe.
    "oi! recebemos seu pedido e ja estamos preparando",
    "ficou alguma duvida sobre o produto? estou aqui pra te ajuda",
    "tudo bem? caso ainda esteja em duvida, posso te explicar",
    "oi! seu produto ainda esta no carrinho",
    "oi! tudo bem? 😊 confirmamos a entrega do seu pedido",
    "oi! 🧳✨ que alegria saber que sua mala ja chegou",
    "oi! so passando para saber se esta tudo certo com o seu prod",
    "oi! passando rapidinho pra saber se esta tudo certo",
    "oi! 👋 notamos que voce deixou alguns itens no carrinho",
    "oi! vi que voce fez o pedido mas o pagamento ainda nao foi",
)


def normalizar_inicio(texto: str | None) -> str:
    import unicodedata

    base = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(ch for ch in base if not unicodedata.combining(ch))
    return " ".join(sem_acento.lower().split())


def e_resposta_automatica(texto: str | None) -> bool:
    """A mensagem da loja é a resposta automática do Duoke (só o começo do texto).

    A régua ANTIGA (01/10/2026). Desde 05/10/2026 a fila "Falta responder"
    (`gravar.recalcular`), a métrica e a IA usam `e_mensagem_automatica`, que
    a contém inteira (o teste confere) e soma a campanha com o usuário, a
    senha da devolução, a figurinha da campanha e os cartões da Shopee. Ela
    só continua valendo no turno em que o comprador só mandou cartão
    (`e_cartao_do_comprador`): ali, o que fecha a vez é o que ela não pega.
    """
    inicio = normalizar_inicio(texto)
    return bool(inicio) and inicio.startswith(RESPOSTAS_AUTOMATICAS)


# ── Mensagens que o PRÓPRIO DaVinci manda fora do /atendimento ────────────
# Saem por outros módulos e voltam na caixa como resposta de FORA
# (`externo`): ninguém da equipe escreveu, e nenhuma responde o que o
# comprador perguntou. Medido em produção em 05/10/2026:
#   - a senha da devolução travada (`devolucao_mensagem_comprador.texto_para`):
#     Shopee pela API do app, TikTok pelo robô do AdsPower — 12 na caixa
#     (4 Shopee, 8 TikTok);
#   - os e-mails da logística ao comprador da Amazon
#     (`logistica_cliente_mensagens`, os modelos padrão: rastreio, ocorrência,
#     previsão vencida e entregue) — nenhum dos 43 voltou para a caixa (a
#     Amazon só copia o que sai pelo Seller Central); fica reconhecido para o
#     dia em que ela copiar;
#   - o robô do Direct do Instagram NÃO entra: as DMs ficam em `dm_mensagens`
#     e nunca viram `atendimento_mensagens`.
# Escritos sobre o texto como o `normalizar_inicio` o deixa (sem acento,
# minúsculas, espaço único) e começando por "^" + letra (o pré-filtro do SQL
# conta com isso); quem casa é `PADRAO_MENSAGEM_AUTOMATICA`.
MENSAGENS_DAVINCI_FORA: tuple[str, ...] = (
    # "Olá! Aqui é a loja X. Recebemos de volta a mala/o aparelho do pedido…"
    r"^ola! aqui e a loja .*recebemos de volta (a mala|o aparelho)",
    # "Olá, Maria. Seu pedido 701-… foi postado nos Correios em…" (e os outros três)
    r"^ola, .*(foi postado nos correios em"
    r"|a transportadora registrou (uma ocorrencia no transporte|a entrega) do seu pedido"
    r"|a previsao de entrega da transportadora para o seu pedido)",
    # O motor de automações (05/10/2026, `automacoes_catalogo`): os textos
    # padrão que MUDAM em relação ao Duoke — o "aguarde" em português do
    # Brasil e o nome do comprador DENTRO do entregue e do pós-conclusão
    # ("Oi, fulana! …"), e o convite sem o nome ("Já segue…"). A mensagem
    # que o motor manda já é reconhecida pela marca no payload
    # (`e_automatica_pelo_payload`); o texto é a rede para quando a leitura
    # não adota a nossa linha (a plataforma devolveu o texto diferente) e a
    # mensagem volta como `externo` sem a marca.
    r"^ola! recebemos sua mensagem\. estamos com muitos atendimentos",
    r"^oi, .*(confirmamos a entrega do seu pedido"
    r"|que alegria saber que sua mala ja chegou"
    r"|so passando para saber se esta tudo certo com o seu produto)",
    r"^ja segue nossa loja aqui",
    # A oferta do brinde do pedido não pago (05/11/2026, `TEXTO_NAO_PAGO_BRINDE`).
    r"^oi! vimos que seu pedido ainda esta aguardando pagamento",
    # O lembrete do não pago, sem brinde (09/11/2026).
    r"^oi! vimos que tem um pedido seu aguardando pagamento",
    # O agradecimento da 4–5★ e a pergunta da 1–3★ no chat (29/10/2026,
    # `automacoes_catalogo.TEXTO_AGRADECER_CHAT`/`TEXTO_ENTENDER_CHAT`), com e
    # sem o nome ("Oi, fulana! …" / "Oi! …").
    r"^oi(,|!) .*(muito obrigado pela sua avaliacao|passando para agradecer a sua avaliacao"
    r"|obrigado pela confianca e pela avaliacao"
    r"|vimos a sua avaliacao e queremos entender o que aconteceu"
    r"|sentimos que a sua experiencia nao foi a ideal"
    r"|recebemos a sua avaliacao\. o que aconteceu com o seu pedido)",
)
# O aviso em massa aos AFILIADOS, mandado por fora do DaVinci (o robô do OpenBot, pelo chat da
# Shopee no navegador: `source` "mini_webchat", origem `externo`). Medido em produção em
# 16/12/2026: em 15/12, das 16:57 às 21:47, saíram 185 iguais de 11 lojas ("Olá! A Air Fryer de
# Vidro Uranyx de 4 litros voltou ao estoque na nossa loja, em 110V e 220V, e já está disponível
# para você divulgar. Link do produto: … Boas vendas!"), nenhuma depois de uma fala do comprador
# — e a tela de Métricas contava as 185 como resposta "por fora" (32% de respostas da IA no
# período em vez de 74%). O produto e a voltagem mudam; o "voltou ao estoque na nossa loja" com o
# "disponível para você divulgar" não. Só o "voltou ao estoque" não basta: é o que a pessoa
# responde a quem perguntou do estoque. Escritos como os de cima.
AVISOS_A_AFILIADOS: tuple[str, ...] = (
    r"^ola! .*voltou ao estoque na nossa loja.*disponivel para voce divulgar",
)
# Campanhas do Duoke que começam pelo USUÁRIO do comprador, sem saudação
# ("fulana.123 já segue nossa loja aqui no TikTok? …"). No TikTok chegam como
# mensagem da LOJA (286 em 30 dias, 6 lojas; na Shopee, "…aqui na Shopee?",
# chegam como `sistema` e não contam), menos de 1 min depois da fala do
# comprador e a qualquer hora: fechavam 127 dos 133 turnos do TikTok
# respondidos em menos de 2 min, e a mediana do TikTok caía para 2,4 min
# (medido em produção em 05/10/2026). A frase fixa que vem DEPOIS do usuário
# — uma palavra só, sem espaço (as 2.720 dos 30 dias, TikTok e Shopee) —,
# escrita como as de cima. Pessoa que escrevesse "Você já segue nossa loja
# aqui?" também casaria; nenhuma das 2.720 é de pessoa. O usuário começa por
# qualquer caractere (número, "_", "."), então o pré-filtro da primeira letra
# não vale para elas: o SQL testa antes o `TRECHOS_CAMPANHA_COM_USUARIO`.
CAMPANHAS_COM_USUARIO: tuple[str, ...] = ("ja segue nossa loja aqui",)
# Só o começo do texto conta (o `.*` acima não passa daqui, e o SQL não lê o
# texto inteiro de cada mensagem): o mais longo, o e-mail de rastreio, cabe
# com folga.
INICIO_AUTOMATICA = 400
# Tabela fixa de acentos (minúscula e maiúscula → letra sem acento). Para
# estas letras dá o mesmo que o NFKD do `normalizar_inicio`.
_ACENTOS = {
    "a": "áàâãäå",
    "e": "éèêë",
    "i": "íìîï",
    "o": "óòôõö",
    "u": "úùûü",
    "c": "ç",
    "n": "ñ",
    "y": "ýÿ",
}
ACENTOS_DE = "".join(v + v.upper() for v in _ACENTOS.values())
ACENTOS_PARA = "".join(k * (2 * len(v)) for k, v in _ACENTOS.items())
# Os espaços que o `normalizar_inicio` junta num só: os do `split()` e os que
# o NFKD vira espaço (o inseparável). O `\s`/`[[:space:]]` do Python e o do
# Postgres não concordam — a lista vai escrita.
ESPACOS = "".join(
    ch
    for ch in map(chr, range(0x3001))
    if ch.isspace() or unicodedata.normalize("NFKD", ch).isspace()
)
# Só estes são especiais nos dois (Python e o ARE do Postgres); com a barra
# antes, os dois leem o caractere como ele é.
_ESPECIAIS_REGEX = frozenset("\\^$.|?*+()[]{}")


def _literal_regex(texto: str) -> str:
    return "".join(f"\\{ch}" if ch in _ESPECIAIS_REGEX else ch for ch in texto)


def _com_acento(letra: str) -> str:
    """A letra e as formas dela com acento (minúsculas e maiúsculas: o `lower`
    do Postgres pode não baixar acento, conforme o locale)."""
    acentos = _ACENTOS.get(letra, "")
    return letra + acentos + acentos.upper()


def _sobre_o_texto_cru(padrao: str) -> str:
    """O regex do texto normalizado → o mesmo regex sobre o texto CRU em minúsculas.

    Normalizar no banco (`translate` dos acentos em cada mensagem) custava
    mais que o próprio regex (medido em produção, 05/10/2026). A troca é
    mecânica: o começo aceita espaço antes, espaço vira "um ou mais espaços"
    e letra que tem acento vira a classe dela (á/Á contam como a). Os espaços
    vão em `\\uXXXX`, que o Python e o Postgres leem igual.
    """
    espaco = "[" + "".join(f"\\u{ord(ch):04x}" for ch in ESPACOS) + "]"
    saida: list[str] = []
    i = 0
    while i < len(padrao):
        ch = padrao[i]
        if ch == "\\":
            saida.append(padrao[i : i + 2])
            i += 2
            continue
        if ch == "^":
            saida.append(f"^{espaco}*")
        elif ch == " ":
            saida.append(f"{espaco}+")
        elif ch in _ACENTOS:
            saida.append(f"[{_com_acento(ch)}]")
        else:
            saida.append(ch)
        i += 1
    return "".join(saida)


# O regex que o Python (`e_mensagem_automatica`) e o SQL
# (`gravar.mensagem_automatica_sql`) usam, sobre o começo do texto em
# minúsculas — a MESMA string nos dois.
PADRAO_MENSAGEM_AUTOMATICA = _sobre_o_texto_cru(
    "|".join(
        (
            "^(" + "|".join(_literal_regex(p) for p in RESPOSTAS_AUTOMATICAS) + ")",
            *MENSAGENS_DAVINCI_FORA,
            *AVISOS_A_AFILIADOS,
            # O usuário: uma palavra (`\S`, igual nos dois) antes da frase.
            *(r"^\S+ " + _literal_regex(frase) for frase in CAMPANHAS_COM_USUARIO),
        )
    )
)
# DOTALL: no Postgres o `.` pega a quebra de linha (o e-mail da Amazon tem).
_RE_MENSAGEM_AUTOMATICA = re.compile(PADRAO_MENSAGEM_AUTOMATICA, re.DOTALL)
# A régua ANTIGA (`e_resposta_automatica`, só o robô e as campanhas do Duoke
# pelo começo do texto) no mesmo molde, para o SQL do turno só de cartão
# (`gravar.resposta_automatica_sql`; o teste compara com o Python).
PADRAO_RESPOSTA_AUTOMATICA = _sobre_o_texto_cru(
    "^(" + "|".join(_literal_regex(p) for p in RESPOSTAS_AUTOMATICAS) + ")"
)
# Pré-filtro do SQL, barato e exato: depois dos espaços, toda mensagem
# automática começa por uma destas letras (em qualquer caixa e acento). Só ~1/3
# das mensagens da loja passa e paga o regex (medido em produção, 05/10/2026).
PRIMEIRAS_LETRAS_AUTOMATICA = frozenset(
    "".join(
        _com_acento(p.lstrip("^")[0]) + p.lstrip("^")[0].upper()
        for p in (*RESPOSTAS_AUTOMATICAS, *MENSAGENS_DAVINCI_FORA, *AVISOS_A_AFILIADOS)
    )
)


def _trecho_like(frase: str) -> str:
    """A frase (texto normalizado) → o LIKE que o texto CRU em minúsculas casa
    sempre que o regex dela casa: letra que tem acento vira `_` (a classe do
    regex é um caractere só) e espaço vira `%` (o regex pede um ou mais)."""
    saida = []
    for ch in frase:
        if ch == " ":
            saida.append("%")
        elif ch in _ACENTOS:
            saida.append("_")
        else:
            saida.append(f"\\{ch}" if ch in "%_\\" else ch)
    return "%" + "".join(saida) + "%"


# O pré-filtro das campanhas que começam pelo usuário (a primeira letra não
# serve para elas): condição necessária do regex, então o resultado do SQL é
# o mesmo do Python.
TRECHOS_CAMPANHA_COM_USUARIO = tuple(_trecho_like(f) for f in CAMPANHAS_COM_USUARIO)

# ── Mensagens da Shopee que não são de pessoa, pelo PAYLOAD ───────────────
# O texto delas é só o rótulo ("[Figurinha]", "[Cupom]", "[Mensagem]"): o que
# separa a da campanha da que a pessoa mandou é o item cru da Shopee
# (`payload`). Medido em produção em 05/10/2026 (10 dias, mensagens da LOJA):
#   - a figurinha 0007 mandada pela API (`source` "openapi") é a campanha do
#     Duoke: 1.009 das 1.318 saíram entre 1555 e 1565 min depois da última
#     fala do comprador (26 h), e fechavam 393 turnos da Shopee com o p90
#     cravado em 1560 min. As outras figurinhas (0012, 0013, 0014) não
#     têm esse relógio e continuam contando (a 0028 virou campanha depois:
#     `FIGURINHAS_CAMPANHA_DUOKE`);
#   - o que a PRÓPRIA Shopee põe na conversa em nome da loja: `source`
#     "server" (cupom, cartão de logística, devolução) e "crm" (pedido de
#     avaliação, vitrine, disparo) — o "crm" sai 0,3 min depois do comprador.
# Só a Shopee grava `source` no payload (ML, TikTok, Amazon e AliExpress não).
FONTES_SHOPEE_DA_PLATAFORMA: tuple[str, ...] = ("server", "crm")
FONTE_SHOPEE_API = "openapi"
TIPO_SHOPEE_FIGURINHA = "sticker"
FIGURINHA_CAMPANHA_DUOKE = "0007"
# A figurinha 0028 virou campanha depois daquela medição (15/10/2026, 7 dias,
# loja, `source` "openapi"): 223 das 229 saíram no mesmo minuto do texto de
# campanha "Oi! Só passando para saber se está tudo certo com o seu
# produto…" (o "já segue"/usuário antes dele). Contando como pessoa, fechava
# a vez do comprador e zerava o número da Caixa da conversa — no Duoke ela
# não zera (58xmtuepq2, Jlas: 4 lá, 0 aqui).
FIGURINHAS_CAMPANHA_DUOKE: tuple[str, ...] = (FIGURINHA_CAMPANHA_DUOKE, "0028")
# O CARTÃO DO PEDIDO que a LOJA manda pela API (05/10/2026): é o "pedido
# recebido" e o "entregue" das campanhas do Duoke — o cartão vai 1 s antes do
# texto. Medido em produção (7 dias): na Shopee (`message_type` "order",
# `source` "openapi") 1.934 dos 1.935 vieram a até 15 s de um texto de
# campanha; no TikTok (`type` "ORDER_CARD", papel `CUSTOMER_SERVICE`), 157 de
# 157. Contando como resposta de pessoa, o cartão calava a IA por 24 h
# (`ia._humano_respondeu_recente`) e fechava a vez do comprador. O cartão
# que a PRÓPRIA TikTok põe (papel `ROBOT`) já é `sistema`.
TIPO_SHOPEE_CARTAO_PEDIDO = "order"
TIPO_TIKTOK_CARTAO_PEDIDO = "ORDER_CARD"
PAPEL_TIKTOK_ATENDIMENTO = "CUSTOMER_SERVICE"
# A marca do motor de automações do DaVinci no payload (`ORIGEM_AUTO`).
CHAVE_AUTOMACAO = "automacao"
# As partes da mensagem automática do DaVinci que FECHAM o turno em que o
# comprador só mandou cartão (`gravar._fechava_a_vez`) — as mesmas que, vindas
# do Duoke, a régua antiga contava como resposta: o "já segue" do TikTok
# (loja), a figurinha 0007 do "caso ainda esteja em dúvida" e o cartão do
# pedido das campanhas. O resto (menu, opções, "aguarde", os textos das
# campanhas) nunca fechou a vez, e continua não fechando: depois da troca, a
# fila fica IGUAL à de hoje. (codigo da automação, tipo da parte).
AUTOMACOES_QUE_FECHAM_A_VEZ: frozenset[tuple[str, str]] = frozenset(
    {
        ("tiktok_convite", "texto"),
        ("shopee_duvida_26h", "figurinha"),
        ("shopee_pedido_recebido", "cartao_pedido"),
        ("shopee_entregue", "cartao_pedido"),
    }
)


def marca_automacao(payload: object) -> dict | None:
    """A marca do motor de automações (`payload.automacao`), ou None. PURA."""
    if not isinstance(payload, dict):
        return None
    marca = payload.get(CHAVE_AUTOMACAO)
    return marca if isinstance(marca, dict) else None


def e_automatica_pelo_payload(payload: object) -> bool:
    """O item cru é automático: cartão da Shopee, figurinha ou cartão de pedido da
    campanha, ou a marca do motor de automações do DaVinci? PURA.

    O SQL é `gravar.mensagem_automatica_sql(texto, payload)`; o teste compara.
    Só vale para mensagem da LOJA (quem chama já filtra o autor): o cartão de
    pedido do COMPRADOR é outra coisa (`e_cartao_do_comprador`).
    """
    if not isinstance(payload, dict):
        return False
    if isinstance(payload.get(CHAVE_AUTOMACAO), dict):
        return True
    fonte = payload.get("source")
    if fonte in FONTES_SHOPEE_DA_PLATAFORMA:
        return True
    conteudo = payload.get("content")
    tipo = payload.get("message_type")
    if fonte == FONTE_SHOPEE_API and tipo == TIPO_SHOPEE_CARTAO_PEDIDO:
        return True
    remetente = payload.get("sender")
    if (
        payload.get("type") == TIPO_TIKTOK_CARTAO_PEDIDO
        and isinstance(remetente, dict)
        and remetente.get("role") == PAPEL_TIKTOK_ATENDIMENTO
    ):
        return True
    return (
        fonte == FONTE_SHOPEE_API
        and tipo == TIPO_SHOPEE_FIGURINHA
        and isinstance(conteudo, dict)
        and conteudo.get("sticker_id") in FIGURINHAS_CAMPANHA_DUOKE
    )


def e_mensagem_automatica(texto: str | None, payload: object = None) -> bool:
    """Mensagem da loja que ninguém da equipe escreveu (05/10/2026).

    A resposta automática do Duoke (`RESPOSTAS_AUTOMATICAS`), a campanha do
    Duoke que começa pelo usuário do comprador (`CAMPANHAS_COM_USUARIO`), a
    que o DaVinci manda sozinho fora do /atendimento (`MENSAGENS_DAVINCI_FORA`), o aviso em
    massa aos afiliados mandado por fora (`AVISOS_A_AFILIADOS`)
    e, com o `payload`, a figurinha da campanha e os cartões da Shopee
    (`e_automatica_pelo_payload`). Não é resposta ao comprador: não fecha a
    vez dele na FILA (`aguardando_resposta`, `gravar.recalcular` — menos no
    turno em que ele só mandou cartão, `e_cartao_do_comprador`; o número
    "Falta responder" da Caixa é o do Duoke desde 14/10/2026 e conta ela como
    resposta, `pendente.py`), não aposenta a
    sugestão da IA (`gravar._aposentar_rascunho`) e a métrica de tempo de
    resposta não conta. Nem exemplo de como a equipe responde (a IA não
    aprende com ela). O SQL é `gravar.mensagem_automatica_sql`.
    """
    inicio = (texto or "")[:INICIO_AUTOMATICA].lower()
    if _RE_MENSAGEM_AUTOMATICA.search(inicio) is not None:
        return True
    return e_automatica_pelo_payload(payload)


# ── O cartão que o COMPRADOR manda sem escrever nada ──────────────────────
# Quem abre o chat pela página do produto ou do pedido manda o cartão dele
# (o item cru, no `payload`): na Shopee `message_type` "item",
# "variation_card" ou "order"; no TikTok `type` "PRODUCT_CARD" ou
# "ORDER_CARD". Medido em produção em 05/10/2026 (turnos do comprador nos
# últimos 30 dias, Shopee): quando ele SÓ mandou cartão desde a última
# resposta de pessoa, a equipe respondeu 47 de 710 (7%) e em 590 quem fechou
# a vez foi a figurinha 0007 da campanha do Duoke, 26 h depois; quando ele
# escreveu, a equipe respondeu 3.327 de 3.511 (95%). Com a régua nova sem
# exceção, esses turnos só de cartão ficariam em "Falta responder" para
# sempre, já vencidos (~375 por semana). Então o turno SÓ DE CARTÃO segue a
# régua de antes de 05/10: a mensagem automática que ela já contava (tudo,
# menos o robô e as campanhas do Duoke de `e_resposta_automatica`) fecha a
# vez — `gravar.recalcular_conversa`. No TikTok foram 19 turnos assim.
CARTOES_DO_COMPRADOR_SHOPEE: tuple[str, ...] = ("item", "variation_card", "order")
CARTOES_DO_COMPRADOR_TIKTOK: tuple[str, ...] = ("PRODUCT_CARD", "ORDER_CARD")


def e_cartao_do_comprador(payload: object) -> bool:
    """A mensagem do comprador é só o cartão do produto/pedido? PURA.

    Pelo item cru (`payload`) — o `tipo` não basta: o cartão de variação da
    Shopee é gravado como `outro`. O SQL é `gravar.cartao_do_comprador_sql`;
    o teste compara.
    """
    if not isinstance(payload, dict):
        return False
    return (
        payload.get("message_type") in CARTOES_DO_COMPRADOR_SHOPEE
        or payload.get("type") in CARTOES_DO_COMPRADOR_TIKTOK
    )


def e_pergunta(texto: str | None) -> bool:
    """O comentário é PERGUNTA (RF7)? Tem "?" ou uma das `PALAVRAS_PERGUNTA`.

    Palavra inteira, sem acento e sem diferenciar maiúscula ("Preço?",
    "qual o valor", "TEM no azul"). Só ordena a fila — não decide pendência.
    """
    import re

    if "?" in (texto or ""):
        return True
    palavras = set(re.findall(r"[a-z0-9]+", normalizar_inicio(texto)))
    return not palavras.isdisjoint(PALAVRAS_PERGUNTA)


# ── O brinde do pedido não pago (o dono, 05/11/2026) ───────────────────────
# 3 h depois de um pedido criado e não pago, a oferta: um brinde pelo valor do pedido e
# pelo centro de custo da conta (M-881, 14/12/2026: `automacoes_catalogo.BRINDE_FAIXAS`;
# antes, AirTag para celular e chaveiro para mala). Quem finaliza ganha o item no MESMO
# pedido do Bling: desde 07/12/2026 o sistema põe sozinho (`services/atendimento/brinde_auto.py`);
# o botão do Comunicador (`services/atendimento/brinde.py`) fica de reserva.
AUTOMACOES_BRINDE = frozenset({"shopee_nao_pago_brinde", "tiktok_nao_pago_brinde"})
# De 09/11 a 07/12/2026 ia um lembrete (sem brinde) às 3 h e o brinde às 20 h; em 07/12 o
# dono acabou com o lembrete e a oferta voltou para as 3 h. Os códigos do lembrete ficam
# aqui: o filtro "Aguardando pagamento" ainda mostra quem recebeu um nos últimos 3 dias.
AUTOMACOES_NAO_PAGO_AVISO = AUTOMACOES_BRINDE | {
    "shopee_nao_pago_lembrete",
    "tiktok_nao_pago_lembrete",
}
# O SKU base de cada brinde. Fora o chaveiro, todos têm o armazém no código do cadastro
# (a019.cd/.ci/.pi/.ra/.sa/.sp; o a018 só .cd) e saem do lote do item vendido. `a019.us` e
# `a075.us` são capas de iPhone, outro produto: `.us` nunca é lote de brinde. "airtag" e
# "chaveiro" são as chaves de antes da M-881: a oferta antiga e `atendimento_brindes.tipo`
# seguem valendo.
BRINDE_SKU = {
    "airtag": "a019",
    "chaveiro": "a075",
    "case": "a018",
    "fone": "a003",
    "relogio": "a004",
}
# O nome de cada brinde na tela, em Pedidos e na promessa guardada (M-881).
BRINDE_ROTULOS = {
    "airtag": "Uranyx Tag",
    "chaveiro": "Chaveiro charlots",
    "case": "Uranyx Case",
    "fone": "Uranyx Fone bluetooth",
    "relogio": "Uranyx Relógio",
}
# O valor da linha do brinde no pedido do Bling (R$): falta o contador confirmar.
BRINDE_VALOR_NF = 0.01
# Quantas horas o pedido pago com brinde prometido fica fora da fila da NF,
# esperando o brinde entrar (o sistema põe em minutos; o que ele não conseguir espera o
# botão): a NF entra na fila em até 2 min depois do pagamento.
BRINDE_SEGURA_NF_H = 12
