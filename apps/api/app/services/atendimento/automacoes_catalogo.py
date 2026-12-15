"""O catálogo das mensagens automáticas do DaVinci — tudo PURO (05/10/2026).

Eduardo, 05/10/2026: recriar no DaVinci as mensagens automáticas que o Duoke
manda hoje, "daí tal dia manda tal mensagem", começando em MODO SECO (o
DaVinci registra o que mandaria, para quem e quando, e não envia nada) para
comparar com o Duoke antes de ligar. Desenho, medições e decisões em
`docs/atendimento-automacoes.md`; o motor (banco, cron, envio) é
`automacoes.py`, o comparador `automacoes_comparar.py`.

Aqui fica o que NÃO fala com banco nem rede, para o teste não precisar de
nenhum dos dois:

  • o CATÁLOGO: cada automação com plataforma, canal, gatilho, atraso,
    validade, horário, condições, os textos padrão (os do Duoke, em português
    do Brasil e com o nome DENTRO do texto, nunca numa bolha separada) e as
    lojas onde o Duoke manda hoje (a semente da migration 0366);
  • a ASSINATURA de cada modelo do Duoke (o começo do texto normalizado) —
    é por ela que o comparador acha "o que o Duoke mandou";
  • a CLASSIFICAÇÃO de uma mensagem já gravada (`classificar`): dígito de
    opção, cartão, mensagem automática pela régua, modelo do Duoke ou nossa.
    Sai daqui sem texto nenhum: só o que a decisão precisa;
  • os GATILHOS que nascem de uma conversa (`gatilhos_da_conversa`) e a
    DECISÃO de cada linha (`decidir`) sobre um dicionário de fatos;
  • a RENDERIZAÇÃO do texto (`{comprador}` e as lacunas próprias, como o
    `{valor_cupom}` do "carrinho") e o validador;
  • (05/10, noite) as automações que SÓ SIMULAM (`so_simular`: o pedido não
    pago com cupom, a resposta da avaliação, o "pedido recebido" do TikTok) e
    a tabela do cupom do Duoke (`CUPOM_FAIXAS`, `valor_cupom`).

Texto de comprador nunca sai daqui: a classificação lê o texto e devolve só
números e códigos.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.services.atendimento.constantes import (
    AUTOR_CLIENTE,
    AUTOR_LOJA,
    BRINDE_ROTULOS,
    BRINDE_SKU,
    CANAL_CHAT,
    CANAL_POS_VENDA,
    ETIQUETA_AG_CANCELAMENTO,
    ETIQUETA_DEVOLUCAO,
    ETIQUETA_RECLAMACAO,
    MSG_FALHOU,
    ORIGEM_AUTO,
    ORIGEM_EXTERNO,
    ORIGEM_HUMANO,
    ORIGEM_IA,
    ORIGEM_SISTEMA,
    e_cartao_do_comprador,
    e_mensagem_automatica,
    marca_automacao,
    normalizar_inicio,
)

SP = ZoneInfo("America/Sao_Paulo")

# ── Vocabulário ───────────────────────────────────────────────────────────

MODO_DESLIGADO = "desligado"
MODO_SIMULAR = "simular"
MODO_ENVIAR = "enviar"
MODOS = (MODO_DESLIGADO, MODO_SIMULAR, MODO_ENVIAR)

ESTADO_AGENDADO = "agendado"
ESTADO_SIMULADO = "simulado"
ESTADO_ENVIANDO = "enviando"
ESTADO_ENVIADO = "enviado"
ESTADO_PULADO = "pulado"
ESTADO_FALHOU = "falhou"
ESTADO_REVISAR = "revisar"
ESTADO_SO_DUOKE = "so_duoke"
ESTADOS = (
    ESTADO_AGENDADO,
    ESTADO_SIMULADO,
    ESTADO_ENVIANDO,
    ESTADO_ENVIADO,
    ESTADO_PULADO,
    ESTADO_FALHOU,
    ESTADO_REVISAR,
    ESTADO_SO_DUOKE,
)
# O que conta como "já mandado" (ou "vai sair") na própria conversa: o modo
# seco conta o simulado como se tivesse saído — é o que o comprador teria
# visto. `agendado` também: a decisão é daqui a pouco.
ESTADOS_QUE_SAEM = (
    ESTADO_AGENDADO,
    ESTADO_SIMULADO,
    ESTADO_ENVIANDO,
    ESTADO_ENVIADO,
    ESTADO_REVISAR,
)
# A oferta do brinde que PODE ter chegado ao comprador (05/11/2026). O envio ambíguo
# (timeout, worker morto: `aposentar_enviando_presos`) fica em `revisar` e nunca
# retenta, mas a pessoa pode ter lido e pago. Para quem honra a promessa (a trava da
# NF, o botão, a espera da IA) ele conta como enviado, igual a `_ja_recebeu_carrinho`.
ESTADOS_OFERTA_BRINDE = (ESTADO_ENVIANDO, ESTADO_ENVIADO, ESTADO_REVISAR)

DUOKE_PENDENTE = "pendente"
DUOKE_MANDOU = "mandou"
DUOKE_NAO_MANDOU = "nao_mandou"
DUOKE_NAO_SE_APLICA = "nao_se_aplica"

ALVO_CONVERSA = "conversa"
ALVO_COMPRADOR = "comprador"
ALVO_PEDIDO = "pedido"
ALVO_DUOKE = "duoke"
# A avaliação do comprador (a chave é `avaliacao:<comentario_id>`).
ALVO_AVALIACAO = "avaliacao"

FAMILIA_CONVERSA = "conversa"
FAMILIA_PEDIDO = "pedido"

# Os tipos de mensagem (o "o quê", igual no Duoke e no DaVinci).
TIPO_MENU = "menu"
TIPO_OPCAO = "opcao"
TIPO_AGUARDE = "aguarde"
TIPO_CONVITE = "convite"
TIPO_DUVIDA_1 = "duvida_1"
TIPO_DUVIDA_2 = "duvida_2"
TIPO_PEDIDO_RECEBIDO = "pedido_recebido"
TIPO_ENTREGUE = "entregue"
TIPO_POS = "pos"
# As que faltavam do Duoke (05/10/2026, à noite): o pedido não pago com cupom
# ("carrinho") e a resposta da avaliação (4–5★ e 1–3★).
TIPO_NAO_PAGO = "nao_pago"
# O brinde do pedido não pago (05/11/2026): nunca casa com modelo do Duoke (`automacao_do_modelo`).
TIPO_NAO_PAGO_BRINDE = "nao_pago_brinde"
# O lembrete do não pago (o dono, 09/11/2026): 3 h depois, sem brinde; o brinde ia às 20 h.
# 07/12/2026, o dono: o lembrete acabou e a oferta do brinde voltou a ser a ÚNICA mensagem, às
# 3 h. As duas automações de lembrete ficam no catálogo (o registro antigo, o filtro), desligadas
# pela migration 0589.
TIPO_NAO_PAGO_LEMBRETE = "nao_pago_lembrete"
# A Shopee e o TikTok cancelam o não pago com 24 h exatas (453 de 453 e 155 de 155
# medidos): a mensagem depois disso não acha mais o pedido. 1 h de folga.
ULTIMA_HORA_NAO_PAGO = timedelta(hours=23)
# Os do não pago que conferem na plataforma, na hora, que o pedido segue não pago.
TIPOS_NAO_PAGO_AO_VIVO = (TIPO_NAO_PAGO_BRINDE, TIPO_NAO_PAGO_LEMBRETE)
# As de EVENTO que FICAM na virada do agente (13/11/2026, o Eduardo: "fica só as que envia
# coisa como carrinho, mensagem chamando" + entregue, avaliação, convite e "ficou alguma
# dúvida?"): com `atendimento_automacoes_eventos_no_auto` (o fato `eventos_no_auto`), saem
# também na loja com o agente no automático. As de resposta (menu, opção, aguarde)
# continuam parando lá — é assim que acabam.
# 23/11/2026, o Eduardo ("libera auto em tds as lojas … essas msgs"): o PEDIDO RECEBIDO
# (cartão do pedido + "Recebemos seu pedido", como no Duoke) e a PÓS-CONCLUSÃO também
# ficam. Ligadas em Enviar desde 19/11 nas 15 lojas da Shopee, não saíam: 321 e 370
# puladas com `ia_no_automatico`, porque todas as lojas estão no automático.
TIPOS_SEGUEM_NO_AUTOMATICO = frozenset(
    {
        TIPO_NAO_PAGO,
        TIPO_ENTREGUE,
        TIPO_CONVITE,
        TIPO_DUVIDA_1,
        TIPO_DUVIDA_2,
        TIPO_PEDIDO_RECEBIDO,
        TIPO_POS,
    }
)
# O que volta para antes da noite (`devido_antes_da_noite`) sai este tanto antes de a
# janela fechar: o motor roda de 2 em 2 min e a última rodada aberta é a das 20h58 —
# a 20h59 de antes (09/11/2026) só era vista às 21h00, já fechada (10/11/2026).
ANTES_DE_FECHAR = timedelta(minutes=15)
# O não pago que venceu dentro da janela e a última rodada não alcançou ainda sai até
# este tanto depois de fechar (`vale_depois_de_fechar`).
TOLERANCIA_DEPOIS_DE_FECHAR = timedelta(minutes=15)
TIPO_AVALIACAO_BOA = "avaliacao_boa"
TIPO_AVALIACAO_RUIM = "avaliacao_ruim"

# Os gatilhos (o "quando").
GATILHO_MENSAGEM = "mensagem"
GATILHO_OPCAO = "opcao"
GATILHO_SEGUINTE = "seguinte"  # nasce da decisão da anterior (26 h / 24 h)
GATILHO_PEDIDO_PAGO = "pedido_pago"
GATILHO_ENTREGUE = "entregue"
GATILHO_CONCLUIDO = "concluido"
# O pedido criado e ainda não pago (o índice do cartão "Cliente", de hora em hora).
GATILHO_NAO_PAGO = "pedido_nao_pago"
# A avaliação do comprador (lida a cada 30 min, `atendimento_avaliacoes_loja`).
GATILHO_AVALIACAO = "avaliacao"
# O aviso de pedido da própria TikTok ("Agradecemos pelo seu pedido!", papel ROBOT).
GATILHO_PEDIDO_TIKTOK = "pedido_tiktok"

# Motivos estáveis (a tela traduz; o registro guarda o código).
MOTIVOS: dict[str, str] = {
    "regra_desligada": "Regra desligada",
    "envio_desligado": "Regra em enviar, mas a chave de envio está desligada",
    "atrasado": "Passou da validade (motor parado ou atrasado)",
    "pessoa_respondeu": "Alguém da equipe já respondeu",
    "loja_respondeu": 'A última fala é da loja (no TikTok, o "já segue" conta, como no Duoke)',
    "ja_mandado": "Já mandado dentro do intervalo",
    "ja_recebeu": "O comprador já recebeu antes",
    "nao_e_primeira": "Não é a 1ª mensagem do comprador na conversa",
    "ja_comprou": "O comprador já comprou na loja",
    "avaliou": "O comprador já avaliou o pedido",
    "reclamacao_aberta": "Reclamação ou mediação aberta",
    "devolucao": "Devolução ou reembolso no pedido",
    "pedido_cancelado": "Pedido cancelado",
    "ja_concluido": "O pedido já foi concluído",
    "status_mudou": "O pedido mudou de status",
    "opcao_ja_respondida": "A mesma opção já foi respondida nesta sessão",
    "sem_texto": "A regra não tem texto",
    "sem_cartao_produto": "O comprador não mandou o cartão de um produto",
    "fora_da_janela_shopee": "Fora da janela de mensagem da Shopee",
    "conversa_bloqueada": "A conversa está bloqueada",
    "via_agente": "Pack atendido pelo Agente do ML",
    "ia_no_automatico": "A loja está com a IA no automático",
    "loja_sem_acesso": "A leitura da loja está sem acesso ou com erro",
    "teto_dia": "Passou do teto do dia",
    "teto_comprador": "Passou do teto de mensagens para este comprador",
    "texto_invalido": "O texto não passa no validador",
    "sem_comprador": "Sem o comprador do pedido (o índice de pedidos ainda não o trouxe)",
    "sem_conversa": "Sem conversa com o comprador",
    "disputa_com_pessoa": "Reclamação ou devolução com pessoa atendendo",
    "duoke_mandou": "O Duoke já mandou (Duoke ainda ligado?)",
    "campanha_sem_auto_reply": "Campanha da Shopee sem a resposta automática confirmada",
    "envio_recusado": "O envio recusou",
    # A parte N não saiu: com as anteriores já saídas, `revisar` + disjuntor.
    "parte_2": "A 2ª parte não saiu (a 1ª já tinha saído: a mensagem ficou pela metade)",
    "parte_3": "A 3ª parte não saiu (as anteriores já tinham saído: ficou pela metade)",
    # Pedido não pago com cupom.
    "pedido_pago": "O pedido já foi pago",
    "abaixo_do_minimo": "Pedido abaixo do valor que ganha cupom (celular R$ 1.000; mala R$ 150)",
    "sem_valor": "Sem o valor do pedido (o índice ainda não o trouxe)",
    # Pedido não pago com brinde (05/11/2026; por faixa de valor desde a M-881).
    "sem_brinde": "Abaixo da 1ª faixa, sem valor ou sem centro",
    # Resposta da avaliação.
    "estrelas_mudaram": "O comprador mudou a nota da avaliação",
    # 29/10/2026: a 4–5★ com queixa escrita fica para pessoa; a conversa do
    # comprador com alguém da equipe; a avaliação que já teve a automática.
    "queixa_no_comentario": "A avaliação boa tem queixa no comentário: fica para pessoa",
    "conversa_com_pessoa": "A conversa do comprador está com uma pessoa (atribuída ou IA pausada)",
    "avaliacao_ja_atendida": "Esta avaliação já teve a mensagem automática (a nota mudou depois)",
    # Uma regra em ENVIAR numa automação que só simula (o PATCH recusa; é a rede).
    "so_simulacao": "Só simulação: esta automação não envia",
}

# Diferenças combinadas de propósito: ficam FORA da conta da %.
DIVERGENCIAS: dict[str, str] = {
    "horario_comercial": "Entregue: o DaVinci manda das 9h às 20h; o Duoke de madrugada",
    "concluiu_entre_horarios": (
        "Entregue: o pedido foi concluído entre o horário do DaVinci e o do Duoke"
    ),
    "menu_fim_de_sessao": "Menu do Duoke sem mensagem nova do comprador (fim de sessão)",
    "disputa_com_pessoa": "Menu pulado em reclamação/devolução com pessoa atendendo",
    "motor_atrasado": "O motor estava parado ou atrasado (passou da validade)",
    "teto_dia": "Passou do teto do dia (só no modo seco)",
    "teto_comprador": "Passou do teto por comprador (só no modo seco)",
    "sem_logistica": "Pedido fora da Logística: o DaVinci não vê o entregue nem o concluído",
    "regra_desligada": "A regra foi desligada depois do gatilho",
    "pessoa_respondeu": "Combinado: não vai quando a equipe já respondeu",
    "exclusao_disputa": (
        "Campanha não vai para quem está em reclamação ou devolução (o Duoke manda)"
    ),
    "opcao_repetida": (
        "O Duoke repete a resposta da opção a cada 12 h; o DaVinci responde uma vez"
    ),
    "visto_de_hora_em_hora": (
        "Não pago: o pedido foi pago ou cancelado entre os 30 min do Duoke e a hora em que "
        "o DaVinci o viu (o índice de pedidos é de hora em hora)"
    ),
    "queixa_no_comentario": (
        "Avaliação 4–5★ com queixa no comentário: o DaVinci deixa para pessoa (o Duoke agradece)"
    ),
}

# Automações que SÓ SIMULAM (05/10/2026, à noite: "deixe só pra mostrar que ele
# enviaria mesmo corretamente, mas não enviar"): o PATCH recusa `enviar` (409
# `so_simulacao`), o motor decide em `simular` mesmo com a regra em `enviar` e o
# `enviar.py` recusa a automação. O porquê de cada uma (a tela mostra).
SO_SIMULAR: dict[str, str] = {
    "cupom_nao_confirmado": (
        "o cupom (R$ 5 a R$ 30) é o da loja no painel do Duoke/Shopee: falta confirmar que "
        "ele existe em cada loja antes de o DaVinci prometê-lo no chat"
    ),
    # A resposta da avaliação saiu daqui em 29/10/2026 (a decisão do Eduardo,
    # §17 do doc): "de 5 estrelas manda uma agradecendo e tudo; e um 3 abaixo
    # tem que ter ali a questão perguntar e tentar entender melhor o porquê".
    "tiktok_abrir_conversa": (
        "o envio exigiria abrir a conversa pela API da TikTok (Create Conversation) e "
        "mandar o cartão do pedido (ORDER_CARD), que o DaVinci não tem"
    ),
}

# O que trava a troca (tolerância zero): só DaVinci para quem devolveu ou cancelou.
ALERTAS: dict[str, str] = {
    "devolucao": "Mandaria para quem devolveu ou pediu reembolso",
    "cancelado": "Mandaria para pedido cancelado",
    "reclamacao": "Mandaria com reclamação aberta",
}

# Bling: as situações do fluxo de DEVOLUÇÃO (`devolution_stock_return`,
# `routers.devolutions`) — Aguardando Devolução, Manutenção, Resolvido
# (devolução resolvida ou troca), Perdimento e Sucata. O entregue e o pós não
# vão para quem está nelas (como qualquer devolução, aberta ou encerrada), e o
# "só DaVinci" para elas é alerta.
SITUACOES_BLING_DEVOLUCAO = ("83957", "84677", "545902", "83956", "545901")

# O comprador escreveu SÓ o número da opção (o menu tem 1 a 6).
_DIGITO = re.compile(r"^\s*(?:op[cç][aã]o\s*)?([1-6])\s*[.)\-]?\s*$", re.IGNORECASE)

PLACEHOLDER_COMPRADOR = "{comprador}"
PLACEHOLDERS: dict[str, str] = {
    "comprador": "o usuário do comprador na plataforma (some se não houver)",
}
# As lacunas de UMA automação só (`Automacao.lacunas`): o motor preenche na hora.
PLACEHOLDERS_EXTRA: dict[str, str] = {
    "valor_cupom": (
        "o valor do cupom pela faixa do pedido, como o Duoke: celular R$ 20 (de R$ 1.000), "
        "25 (de R$ 1.500) e 30 (de R$ 2.000); mala R$ 5 (de R$ 150) e 10 (de R$ 500)"
    ),
    "brinde_oferta": (
        "o brinde pela faixa do total e pelo centro de custo da conta: mala, 1 chaveiro (de "
        "R$ 300) e 1 AirTag (de R$ 501); celular e eletro, 1 AirTag (de R$ 650), 1 Fone (de "
        "R$ 1.601) e 1 Relógio (de R$ 2.201). Abaixo da 1ª faixa, o pedido não recebe a "
        "mensagem"
    ),
}
# O valor de exemplo de cada lacuna extra (a prévia da regra e o teste do texto).
# O COMEÇO da oferta de cada brinde (as chaves de `BRINDE_SKU`). O resto da frase é de
# `texto_da_oferta`: " de presente, enviado junto com " e o item do pedido (M-881).
BRINDE_OFERTA: dict[str, str] = {
    "airtag": "1 AirTag Uranyx",
    "chaveiro": "1 chaveiro exclusivo",
    "case": "1 Uranyx Case",
    "fone": "1 Fone bluetooth Uranyx",
    "relogio": "1 Relógio Uranyx",
}
EXEMPLOS_EXTRA: dict[str, str] = {
    "valor_cupom": "20",
    "brinde_oferta": "1 AirTag Uranyx de presente, enviado junto com o seu celular.",
}

# ── Textos padrão (os do Duoke, em pt-BR, com o nome dentro) ──────────────

TEXTO_MENU = (
    "Olá, por favor selecione sua dúvida e logo um dos nossos consultores irá atendê-lo!\n\n"
    "1 - Previsão de entrega / envio\n"
    "2 - Nota fiscal\n"
    "3 - Encerramento da compra\n"
    "4 - Troca de endereço\n"
    "5 - Garantia\n"
    "6 - Falar com Atendente"
)
TEXTO_OPCAO_1_SHOPEE = (
    "A entrega é feita pela Shopee, não temos acesso ao transporte, pode seguir o prazo "
    "informado na hora da compra por favor!\n\n"
    "Todas informações de envio e transporte estão em > Informações do Envio dentro do pedido!"
)
TEXTO_OPCAO_1_ML = (
    "A entrega é feita pelo Mercado Livre, não temos acesso ao transporte, pode seguir o "
    "prazo informado na hora da compra por favor!\n\n"
    "Para rastrear, entre no app do Mercado Livre, na opção mais no canto inferior direito "
    "da tela --> minhas compras --> detalhes do envio\n\n"
    "Se precisar de uma palavra-chave, o Meli informa no app 1 dia antes da entrega."
)
TEXTO_OPCAO_2 = (
    "Todos nossos produtos são enviados com nota fiscal que vai anexada a caixa do produto, "
    "caso não chegue ou queira antecipadamente, podemos enviar por aqui.\n\n"
    "As vezes pode ocorrer da nota inserida no pedido contenha algum campo errado, pois ela "
    "é inserida pelo sistema automaticamente.\n\n"
    "Conforme sua solicitação, enviaremos a nota em ate 1 dia util.\n\n"
    "Atenciosamente."
)
# ML: até 350 caracteres. O do Duoke tem 364; sem o "Atenciosamente." do fim, 347.
TEXTO_OPCAO_2_ML = TEXTO_OPCAO_2.removesuffix("\n\nAtenciosamente.")
TEXTO_OPCAO_3 = (
    "O pedido pode ser encerrado a qualquer momento antes do envio pelo comprador.\n\n"
    "Caso o pedido esteja em trânsito, deve-se recusar o recebimento do produto no ato "
    "da entrega."
)
TEXTO_OPCAO_5 = (
    "Por favor, descreva qual é o defeito do produto e envie-nos uma foto.\n\n"
    "Assim que tivermos um atendente disponível, já responderemos com a solicitação.\n\n"
    "O prazo de garantia é de 90 dias; a garantia não cobre mau uso!\n\n"
    "Atenciosamente"
)
TEXTO_OPCAO_6 = (
    "Descreva sua dúvida que assim que um atendente estiver disponível ele irá te responder!"
)
# O do Duoke está em português de Portugal ("equipa"); este depende do OK do Eduardo.
TEXTO_AGUARDE = (
    "Olá! Recebemos sua mensagem. Estamos com muitos atendimentos neste momento, mas já "
    "vamos te responder por aqui. Obrigado por aguardar!"
)
TEXTO_CONVITE_SHOPEE = (
    "{comprador} já segue nossa loja aqui na Shopee? Seguindo você recebe ofertas "
    "exclusivas, cupons e novidades em primeira mão 🚀"
)
TEXTO_CONVITE_TIKTOK = (
    "{comprador} já segue nossa loja aqui no TikTok? Seguindo você recebe ofertas "
    "exclusivas, cupons e novidades em primeira mão 🚀"
)
TEXTO_DUVIDA_1 = "Ficou alguma dúvida sobre o produto? Estou aqui pra te ajudar!"
TEXTO_DUVIDA_2 = "Tudo bem? Caso ainda esteja em dúvida, posso te explicar melhor sobre o produto"
TEXTO_PEDIDO_RECEBIDO = (
    "Oi! Recebemos seu pedido e já estamos preparando pra envio. Em breve você receberá o "
    "código de rastreio. Obrigado pela compra!"
)
TEXTO_ENTREGUE_CELULAR = (
    "Oi, {comprador}! Tudo bem? 😊 Confirmamos a entrega do seu pedido! Por se tratar de um "
    "produto de valor, recomendo abrir a embalagem gravando um vídeo contínuo, mostrando a "
    "caixa lacrada até a retirada do produto. Para a segurança dos nossos clientes, todos os "
    "pedidos são filmados e pesados antes do envio, garantindo que tudo saia daqui em "
    "perfeito estado. Qualquer coisa, tô por aqui pra ajudar!"
)
TEXTO_ENTREGUE_MALA = (
    "Oi, {comprador}! 🧳✨ Que alegria saber que sua mala já chegou! Espero que tenha gostado "
    "e que ela te acompanhe em muitas viagens incríveis. Qualquer dúvida sobre o produto, é "
    "só me chamar por aqui 😊"
)
TEXTO_POS_CONCLUSAO = (
    "Oi, {comprador}! Só passando para saber se está tudo certo com o seu produto. Se sim e "
    "puder avaliar, agradeço muito! Se tiver qualquer problema, me avisa que eu resolvo."
)

# O "carrinho" do Duoke (na prática, o pedido criado e não pago), medido em
# produção (14 dias, 05/10/2026): 30 min depois da criação, sempre o mesmo texto,
# só muda o valor do cupom (`CUPOM_FAIXAS`). O nome do comprador não vai.
TEXTO_NAO_PAGO = (
    "Oi! 👋 Notamos que você deixou alguns itens no carrinho e queremos te dar uma ajudinha "
    "para finalizar sua compra 😄\n\n"
    "Preparamos cupons exclusivos para você economizar:\n\n"
    "💸 R${valor_cupom} OFF\n\n"
    "É só aplicar o cupom no checkout e garantir seu desconto! 🛒✨\n\n"
    "E fico a disposição para tirar qualquer duvida sobre o produto!"
)
# O lembrete do não pago (09/11/2026; desligado em 07/12/2026: a oferta do brinde é a única).
TEXTO_NAO_PAGO_LEMBRETE = (
    "Oi! Vimos que tem um pedido seu aguardando pagamento. Aconteceu algum problema ou "
    "ficou alguma dúvida? Se quiser, a gente te ajuda a finalizar 😊"
)
# O brinde do pedido não pago (o dono, 05/11/2026): 3 h depois da criação, sem
# cupom. A lacuna é o que muda de um pedido para o outro (`texto_da_oferta`).
TEXTO_NAO_PAGO_BRINDE = (
    "Oi! Vimos que seu pedido ainda está aguardando pagamento. Finalizando o pagamento, "
    "você ganha {brinde_oferta} 🎁"
)
# A resposta da avaliação do Duoke: a PÚBLICA (na avaliação) e a do chat.
TEXTO_AVALIACAO_BOA_PUBLICA = "Obrigado pela confiança! 🙏 Volte sempre que precisar!"
TEXTO_AVALIACAO_BOA_CHAT = "Obrigado pela confiança, {comprador}! 🙏 Volte sempre que precisar!"
TEXTO_AVALIACAO_RUIM_PUBLICA = (
    "Sentimos muito pela experiência 😔 Não foi o atendimento que buscamos oferecer. "
    "Estamos disponíveis pelo chat para entender o que aconteceu e melhorar. Agradecemos o "
    "feedback, ele nos ajuda a evoluir!"
)
# O chat do Duoke é o usuário, um espaço e o texto público ("fulana Sentimos
# muito…"; 22 de 22 iguais em 7 dias, 05/10/2026): o mesmo aqui (sem o nome,
# "Sentimos muito…").
TEXTO_AVALIACAO_RUIM_CHAT = "{comprador} " + TEXTO_AVALIACAO_RUIM_PUBLICA

# Os textos do DaVinci para a avaliação (29/10/2026, Eduardo: "de 5 estrelas
# manda uma agradecendo e tudo; e um 3 abaixo tem que ter ali a questão
# perguntar e tentar entender melhor o porquê dessa nota"). Curtos e VARIADOS
# (uma versão por bloco, `SEPARADOR_VARIANTES`; a avaliação escolhe uma, sempre
# a mesma — `escolher_variante`), sem contato, link nem promoção, sem pedir
# nada. Nenhum dos NOVOS leva as duas frases do modelo do Duoke
# (`ASSINATURAS_AVALIACAO`). A 1–3★ PERGUNTA no chat: nunca pede para mudar ou
# tirar a nota, não oferece nada em troca (a política da Shopee) e não promete.
# A resposta PÚBLICA da 1–3★ é o texto padrão de hoje, o MESMO do Duoke
# (`TEXTO_AVALIACAO_RUIM_PUBLICA`; 29/10/2026, Eduardo: "Automática, texto
# padrão"): quem a mandou se sabe pela marca na avaliação (`dados.automacao`,
# `MARCA_PUBLICA_EM_VOO`), nunca pelo texto (`publica_do_duoke`).
# Todas NEUTRAS (29/10/2026, a revisão): nenhuma diz que o comprador gostou — a
# 4–5★ com queixa que o detector não pegar não lê "que bom que você gostou".
SEPARADOR_VARIANTES = "||"
TEXTO_AGRADECER_PUBLICA = "\n||\n".join(
    (
        "Muito obrigado pela sua avaliação! 😊",
        "Obrigado pela confiança e pela avaliação! 🙏",
        "Obrigado por avaliar a sua compra! 😊",
        "Agradecemos de coração pela sua avaliação! 🙏",
    )
)
TEXTO_AGRADECER_CHAT = "\n||\n".join(
    (
        "Oi, {comprador}! Muito obrigado pela sua avaliação. 😊",
        "Oi, {comprador}! Passando para agradecer a sua avaliação. 🙏",
        "Oi, {comprador}! Obrigado pela confiança e pela avaliação. 😊",
    )
)
TEXTO_ENTENDER_CHAT = "\n||\n".join(
    (
        "Oi, {comprador}! Vimos a sua avaliação e queremos entender o que aconteceu. Pode nos "
        "contar o que não saiu como você esperava?",
        "Oi, {comprador}! Sentimos que a sua experiência não foi a ideal. Pode nos contar o que "
        "aconteceu? Queremos entender para ver como podemos ajudar.",
        "Oi, {comprador}! Recebemos a sua avaliação. O que aconteceu com o seu pedido? Queremos "
        "entender melhor para ver como podemos ajudar.",
    )
)

PARTE_CARTAO = {"tipo": "cartao_pedido"}
PARTE_FIGURINHA = {"tipo": "figurinha", "figurinha": "0007", "pacote": "br_shoppito"}
# A resposta PÚBLICA da avaliação (o `reply_comment` da Shopee), não o chat.
PARTE_RESPOSTA_PUBLICA = "resposta_publica"
TIPOS_PARTE = ("texto", "cartao_pedido", "figurinha", PARTE_RESPOSTA_PUBLICA)
# As partes que têm texto (o editor, o validador, a lacuna).
TIPOS_COM_TEXTO = ("texto", PARTE_RESPOSTA_PUBLICA)


def _texto(t: str) -> dict:
    return {"tipo": "texto", "texto": t}


def _publica(t: str) -> dict:
    return {"tipo": PARTE_RESPOSTA_PUBLICA, "texto": t}


# ── As lojas onde o Duoke manda hoje (levantamento de 05/10/2026) ─────────
# O nome da INTEGRAÇÃO (`integrations.name`, strip + lower), como a
# Logística casa a conta. Fora do alcance (sem acesso pelo DaVinci): TikTok
# Inova e Poofy, ML Poofy e ML lucas mei — ali continua no Duoke.
# Shopee renomeadas (23/09 na Shopee e no Bling; a integração em 05/11/2026):
# jlas → atlas, kia → fiore. As listas da Shopee têm os DOIS nomes — o antigo
# ainda vale onde a integração não foi renomeada.

SHOPEE_MENU = frozenset(
    {
        "atlas",
        "barbosa",
        "fiore",
        "inova",
        "jlas",
        "kfa",
        "kia",
        "mega",
        "minas",
        "mini",
        "poofy",
        "victor mei",
        "vita",
        "vortan",
    }
)
SHOPEE_CAMPANHAS = SHOPEE_MENU | {"atv"}
SHOPEE_MALA = frozenset({"inova", "kfa", "minas", "poofy"})
# O "carrinho" (pedido não pago com cupom): as 13 menos a Kia (0 de 22 não
# pagos dela, 14 dias). A Aguiar também não tem.
SHOPEE_NAO_PAGO = SHOPEE_CAMPANHAS - {"kia", "fiore"}
# O brinde do pedido não pago (05/11/2026): TODAS as lojas Shopee de produção (as
# 14: as campanhas e a Aguiar), com os nomes antigos e os novos. O Duoke NÃO manda
# esta mensagem: em `lojas_duoke`, esta lista só serve para o botão "simular nas
# lojas" ligar todas de uma vez (`Automacao.duoke_nao_manda`).
SHOPEE_BRINDE = SHOPEE_CAMPANHAS | {"aguiar"}
# A resposta da avaliação: as 13 (a Aguiar responde à mão).
SHOPEE_AVALIACAO = SHOPEE_CAMPANHAS
# O "pedido recebido" do TikTok: só ATV, Barbosa e Mini (0 em Injox, JLAS e Eron).
TIKTOK_PEDIDO = frozenset({"atv", "barbosa", "mini"})
TIKTOK_AGUARDE = frozenset({"mini", "barbosa", "atv", "eron"})
TIKTOK_CONVITE = frozenset({"atv", "barbosa", "mini", "injox", "jlas", "eron"})
TIKTOK_DUVIDA = frozenset({"atv", "barbosa", "mini", "eron"})
# O brinde do pedido não pago no TikTok (05/11/2026): as 6 lojas com o chat ok, conferidas
# na API (Poofy e Inova estão sem `seller.customer_service`). O Duoke NÃO manda: aqui é a
# lista de onde a regra nasce em simular (`Automacao.duoke_nao_manda`).
TIKTOK_BRINDE = frozenset({"atv", "barbosa", "mini", "injox", "jlas", "eron"})
ML_MENU = frozenset(
    {
        "aguiar",
        "barbosa",
        "counhago",
        "forpaper",
        "injox",
        "inova",
        "jlas2",
        "kfa",
        "kfa2",
        "kia",
        "marquezini",
        "mini",
        "velasco",
        "victor mei",
        "zorvex",
    }
)


def nome_normalizado(nome: str | None) -> str:
    """O nome da integração para casar com as listas acima."""
    return " ".join((nome or "").split()).lower()


# ── O cupom do "carrinho" (pedido não pago) ───────────────────────────────
# A tabela do Duoke, tirada dos textos que ele mandou (SELECT em produção, 14
# dias até 05/10/2026, o valor do cupom do texto × o total do pedido no índice
# pelo cartão que vai junto): celular R$ 20 de 1.001,22 a 1.495,84 (211),
# R$ 25 de 1.500,47 a 1.930 (45), R$ 30 a partir de 2.020,88 (97) e nenhum
# abaixo de R$ 1.000 (0 de 466 não pagos); mala R$ 5 de 157,23 a 499,53 (50) e
# R$ 10 de 507 a 804,60 (19), e nenhum abaixo de R$ 150 (0 de 4 não pagos de
# mala abaixo disso). (piso do total, valor), em ordem. Os pisos de R$ 1.000,
# R$ 1.500 e R$ 500 estão cercados nos dados (999,40 sem cupom e 1.001,22 com
# R$ 20; 1.495,84 → 20 e 1.500,66 → 25; 499,53 → 5 e 507 → 10). O de R$ 2.000
# só está entre 1.930 (R$ 25) e 2.020,88 (R$ 30), e o de R$ 150 da mala tem um
# caso só (152,48 sem cupom; o menor com cupom, 157,23): os dois são do painel
# do Duoke (doc §12).
CUPOM_FAIXAS: dict[str, tuple[tuple[float, int], ...]] = {
    "celular": ((1000.0, 20), (1500.0, 25), (2000.0, 30)),
    "mala": ((150.0, 5), (500.0, 10)),
}
# Um "carrinho" por comprador (e loja) a cada 24 h — o padrão da regra
# (`condicoes.um_por_comprador_h`). Medido (14 dias, 05/10/2026): com o
# carrinho anterior a menos de 24 h, o Duoke não mandou (0 de 16); a partir
# de 27,1 h, mandou de novo (26 vezes em 14 dias). O corte fica entre 24 e 27 h.
UM_POR_COMPRADOR_H = 24


def tipo_da_loja(nome_loja: str | None) -> str:
    """ "mala" (Inova, KFA, Minas, Poofy) ou "celular" (as outras). PURA."""
    return "mala" if nome_normalizado(nome_loja) in SHOPEE_MALA else "celular"


def valor_cupom(nome_loja: str | None, total: float | None) -> int | None:
    """O cupom do "carrinho" para o pedido desta loja (None = não ganha). PURA."""
    if total is None:
        return None
    valor = None
    for piso, cupom in CUPOM_FAIXAS[tipo_da_loja(nome_loja)]:
        if float(total) >= piso:
            valor = cupom
    return valor


# O brinde do pedido não pago por FAIXA de valor e centro de custo (o dono, 14/12/2026,
# M-881): "um brinde pelo valor do pedido e pelo centro de custo". (piso do total, brinde),
# em ordem, como o cupom: vale o maior piso ≤ total. Abaixo do primeiro, sem brinde
# (R$ 300 na mala, R$ 650 no celular e no eletro). A faixa vai até o piso seguinte − 1.
# De R$ 650 a R$ 1.000 era o Case ("trocar pelo Tag", o dono, 15/12/2026): o Case só existe no
# .cd, e os celulares saem do .pi, .ci, .sp e .ra, onde há Tag. O "case" segue em `BRINDE_SKU`:
# uma oferta que já o prometeu vale.
_BRINDE_FAIXAS_CELULAR: tuple[tuple[int, str], ...] = (
    (650, "airtag"),
    (1601, "fone"),
    (2201, "relogio"),
)
BRINDE_FAIXAS: dict[str, tuple[tuple[int, str], ...]] = {
    "mala": ((300, "chaveiro"), (501, "airtag")),
    "celular": _BRINDE_FAIXAS_CELULAR,
    "eletro": _BRINDE_FAIXAS_CELULAR,
}

# O TIPO do item do pedido (o dono, 05/11/2026): "airtag" = celular, "chaveiro" = mala (as
# chaves são do brinde de antes das faixas). Pelo texto dos itens no índice
# (`itens_resumo`), que é o que o DaVinci tem antes do pagamento (o SKU só existe depois, no
# Bling). Escolhe o centro da conta com mais de um e o fim da frase da oferta.
# Lido em produção (SELECT, 05/11/2026, 30 dias, Shopee, UNPAID e CANCELLED: 295
# textos, 4.606 pedidos): "2× Uranyx" (o × do índice, 47 pedidos) caía em nenhum; a
# roda de reposição "para Mala" (1) e a frasqueira/necessaire vendida SOZINHA (17:
# a mensagem diz "a sua mala") ganhavam chaveiro. O kit "Mala e Frasqueira" é mala.
_BRINDE_QTD = r"^(\d+\s*[x×]\s*)?"
_BRINDE_MALA = re.compile(r"\b(malas?|maletas?|frasqueiras?)\b")
# Títulos reais (`product_links`, 05/11/2026): 13 anúncios citam "mala" e não são mala
# (chaveiro de pelúcia, balança de bagagem, rodinhas). "Rodinhas 360", "Cadeado" e
# "Balança" também aparecem em título de mala: por isso a âncora no INÍCIO, não `_BRINDE_FORA`.
_BRINDE_SO_ACESSORIO_DE_MALA = re.compile(
    _BRINDE_QTD
    + r"(frasqueiras?|maletas?|necessaires?|chaveiros?|balancas?|par\s+de\s+rodinhas"
    + r"|kit\s+(\d+\s+)?(unidades?\s+)?(de\s+)?rodinhas)\b"
)
_BRINDE_CELULAR = re.compile(
    r"\b(smartphones?|celular(es)?|iphone)\b|" + _BRINDE_QTD + r"(kit\s+)?uranyx\b"
)
# O que tem "Uranyx" no nome e não é celular, o kit que já traz o AirTag e a peça.
# Os títulos reais do TikTok (`product_links`, 323 em 05/11/2026) trouxeram dois: o
# "Uranyx Tag Localizador…" (o próprio AirTag) e o "Uranyx Cesto… Para Air Fryers".
_BRINDE_FORA = re.compile(
    r"\b(airtag|air tag|localizador|rastreador|relogio|smartwatch|watch|fones?|earbuds?|oculos"
    r"|air ?fryers?|fritadeira|cesto|tablet|capas?|carregador|pelicula|reposicao|sobressalente)\b"
)


def _brinde_do_item(item: str) -> str | None:
    """Um item do resumo, já sem acento e em minúsculas. PURA."""
    if _BRINDE_FORA.search(item) or _BRINDE_SO_ACESSORIO_DE_MALA.search(item):
        return None
    if _BRINDE_MALA.search(item):
        return "chaveiro"
    return "airtag" if _BRINDE_CELULAR.search(item) else None


def brinde_do_resumo(itens_resumo: str | None) -> str | None:
    """ "airtag", "chaveiro" ou None (não ganha), pelo texto dos itens. PURA.

    Item a item (o resumo junta com "; "): a almofada junto da mala não tira o
    chaveiro. Nos dois (nunca visto), o chaveiro: a oferta fala de um item só.
    """
    texto = "".join(
        c
        for c in unicodedata.normalize("NFKD", str(itens_resumo or "").lower())
        if not unicodedata.combining(c)
    )
    brindes = {_brinde_do_item(item.strip()) for item in texto.split(";")}
    if "chaveiro" in brindes:
        return "chaveiro"
    return "airtag" if "airtag" in brindes else None


def centro_do_brinde(centros: Iterable[str], resumo: str | None) -> str | None:
    """ "mala", "celular", "eletro" ou None (sem brinde), para UM pedido. PURA.

    `centros` = os centros de custo da conta (`brinde_centro.centros_das_contas`); `resumo` =
    o `brinde_do_resumo` do pedido. A conta só de mala é mala, seja qual for o item; a de
    mala com outro centro, quando o item é mala. Nas outras, celular se o item é celular (ou
    se a conta não tem eletro), senão eletro. Sem conta ligada, só o item decide.
    """
    da_conta = frozenset(centros)
    if not da_conta:
        return {"chaveiro": "mala", "airtag": "celular"}.get(resumo or "")
    if da_conta == {"mala"} or ("mala" in da_conta and resumo == "chaveiro"):
        return "mala"
    return "celular" if resumo == "airtag" or "eletro" not in da_conta else "eletro"


def fim_da_oferta(resumo: str | None) -> str:
    """O fim da frase da oferta, pelo item do pedido (`brinde_do_resumo`). PURA."""
    return {"airtag": "o seu celular.", "chaveiro": "a sua mala."}.get(
        resumo or "", "o seu pedido."
    )


def conta_do_brinde(
    centros: Iterable[str], itens_resumo: str | None, total: float | None
) -> tuple[str | None, dict[str, Any] | None]:
    """(o brinde da faixa ou None, a conta inteira) de um pedido não pago (M-881). PURA.

    A conta é a PROMESSA que fica guardada na oferta enviada (`registros.brinde`): centro,
    total, piso e ate da faixa (em reais inteiros; ate None = "em diante"), codigo e nome do
    brinde e o fim da frase. Nada do comprador. Sem centro, None. Abaixo da 1ª faixa: piso,
    codigo e nome None, e ate = o 1º piso − 1; sem o total, piso e ate None.
    """
    resumo = brinde_do_resumo(itens_resumo)
    centro = centro_do_brinde(centros, resumo)
    if centro is None:
        return None, None
    tipo: str | None = None
    piso: int | None = None
    ate: int | None = None
    if total is not None:
        for inicio, brinde in BRINDE_FAIXAS[centro]:
            if float(total) < inicio:
                ate = inicio - 1
                break
            piso, tipo = inicio, brinde
    return tipo, {
        "centro": centro,
        "total": None if total is None else float(total),
        "piso": piso,
        "ate": ate,
        "codigo": BRINDE_SKU[tipo] if tipo else None,
        "nome": BRINDE_ROTULOS[tipo] if tipo else None,
        "fim": fim_da_oferta(resumo),
    }


def texto_da_oferta(tipo: str, fim: str) -> str:
    """A lacuna `{brinde_oferta}`: "1 AirTag Uranyx de presente, enviado junto com …". PURA."""
    return f"{BRINDE_OFERTA[tipo]} de presente, enviado junto com {fim}"


# ── O catálogo ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Automacao:
    """Uma automação do catálogo. Os padrões valem para a loja SEM regra."""

    codigo: str
    plataforma: str
    canal: str
    nome: str
    tipo: str
    gatilho: str
    alvo: str
    familia: str
    descricao: str
    partes: tuple[dict, ...]
    atraso_min: int
    validade: timedelta
    lojas_duoke: frozenset[str]
    janela: tuple[time, time] | None = None
    condicoes: dict = field(default_factory=dict)
    opcao: int | None = None
    # Campanha da Shopee: hoje sai como resposta automática (`auto_reply`).
    campanha: bool = False
    # Sem texto até o painel do Duoke dizer qual é (opção 4): não liga.
    travada: bool = False
    # A automação que nasce da decisão desta (2 h → 26 h / 24 h).
    seguinte: str | None = None
    # No modo enviar, NA TRANSIÇÃO (os primeiros dias depois de `enviar_desde`,
    # `automacoes.TRANSICAO`), quanto esperar depois do `devido_em` (e da
    # leitura da loja passar dele) para ver se o Duoke ainda mandou: a troca
    # não duplica. Passada a transição, não espera (só atrasaria o comprador).
    espera_duoke: timedelta = timedelta(0)
    # A janela de comparação com o Duoke: (base, de, até) — base é
    # "devido" ou "evento".
    comparar: tuple[str, timedelta, timedelta] = (
        "devido",
        timedelta(minutes=-5),
        timedelta(minutes=20),
    )
    # O maior atraso do Duoke depois do gatilho (o "só Duoke" só conta a
    # mensagem do Duoke depois de o motor estar ligado há tanto tempo).
    atraso_max_duoke: timedelta = timedelta(minutes=30)
    # Diferença combinada de propósito: a tela mostra o selo.
    diferenca_combinada: str | None = None
    # Quanto o "só Duoke" espera antes de dar a mensagem do Duoke como sem
    # par: a nossa linha pode ser decidida DEPOIS da mensagem do Duoke (o
    # entregue: o Duoke sai de madrugada e nós às 9h) — antes disso, a
    # mensagem ainda vai casar com ela.
    so_duoke_espera: timedelta = timedelta(hours=1)
    # SÓ SIMULA (o código do porquê em `SO_SIMULAR`): nunca vai para `enviar`.
    so_simular: str | None = None
    # As lacunas próprias desta automação (além do `{comprador}`).
    lacunas: tuple[str, ...] = ()
    # O Duoke NÃO manda esta mensagem (o brinde, 05/11/2026): `enviar` não depende
    # do acordo com ele (a caixinha "desliguei no Duoke", o critério de 95%, a espera
    # da transição, o "o Duoke já mandou") e a linha nem entra no comparador. As
    # chaves gerais e a regra em `enviar` continuam obrigatórias.
    duoke_nao_manda: bool = False
    # O que cairia fora da janela VOLTA para o fim da janela anterior em vez de esperar a
    # abertura (`devido_antes_da_noite`) quando a abertura passaria do cancelamento da
    # plataforma: o brinde do não pago com atraso longo (às 20 h, de 09/11 a 07/12/2026).
    antes_da_noite: bool = False
    # O que cairia DEPOIS de fechar sai antes de fechar (`devido_antes_da_noite`) se ainda
    # ficar este tanto depois do evento e se isso for mais perto do combinado do que a
    # abertura; senão espera a abertura. O lembrete do não pago (10/11/2026, o dono): o pedido
    # das 18h38 levava o lembrete às 9h e o brinde às 14h38. Desde 07/12/2026 vale para a
    # oferta do brinde, que voltou para as 3 h. As duas bandeiras convivem
    # (`automacoes._devido_do_nao_pago`).
    antes_da_noite_desde: timedelta | None = None
    # Do pedido, mas comparada com o Duoke NA CONVERSA (o TikTok: o aviso de
    # pedido da TikTok não traz o nº, e a conversa é a do comprador).
    compara_na_conversa: bool = False
    # A resposta da avaliação: a faixa de estrelas (inclusive).
    estrelas: tuple[int, int] | None = None

    @property
    def espera_padrao(self) -> timedelta:
        return timedelta(minutes=self.atraso_min)

    @property
    def na_conversa(self) -> bool:
        """O comparador procura o Duoke na conversa (e não pelo pedido)."""
        return self.alvo not in (ALVO_PEDIDO, ALVO_AVALIACAO) or self.compara_na_conversa


def placeholders_de(aut: Automacao) -> dict[str, str]:
    """As lacunas que valem no texto desta automação (a tela explica cada uma)."""
    return {**PLACEHOLDERS, **{k: PLACEHOLDERS_EXTRA[k] for k in aut.lacunas}}


def valores_de_exemplo(aut: Automacao) -> dict[str, str]:
    """O valor de exemplo das lacunas próprias (a prévia da regra e os testes)."""
    return {k: EXEMPLOS_EXTRA[k] for k in aut.lacunas}


def _min(n: float) -> timedelta:
    return timedelta(minutes=n)


def _h(n: float) -> timedelta:
    return timedelta(hours=n)


# A espera da TROCA na resposta da avaliação (29/10/2026, a revisão): com 0, a
# guarda "o Duoke já respondeu" só pegava a resposta dele que já estava lá — e
# a do Duoke sai quase sempre DEPOIS da nossa (1 h). Medido (SELECT em
# produção, 30 dias até 29/10/2026, a pública do Duoke menos os 59 min do
# `resposta_em`): 4–5★ p50 83 min, p90 223, p99 269 (2.225); 1–3★ p50 74, p90
# 211, máx 266 (87). Com 4 h depois do `devido_em` (1 h), a decisão da
# transição espera até 5 h depois da avaliação: passa do p99 das duas faixas
# (99,2% e 100% chegam antes).
ESPERA_DUOKE_AVALIACAO = timedelta(hours=4)


def _opcoes(plataforma: str, canal: str, lojas: frozenset[str]) -> list[Automacao]:
    textos = {
        1: TEXTO_OPCAO_1_ML if plataforma == "ml" else TEXTO_OPCAO_1_SHOPEE,
        2: TEXTO_OPCAO_2_ML if plataforma == "ml" else TEXTO_OPCAO_2,
        3: TEXTO_OPCAO_3,
        4: None,
        5: TEXTO_OPCAO_5,
        6: TEXTO_OPCAO_6,
    }
    nomes = {
        1: "previsão de entrega",
        2: "nota fiscal",
        3: "encerramento da compra",
        4: "troca de endereço",
        5: "garantia",
        6: "falar com atendente",
    }
    saida = []
    for n, texto in textos.items():
        saida.append(
            Automacao(
                codigo=f"{plataforma}_opcao_{n}",
                plataforma=plataforma,
                canal=canal,
                nome=f"Resposta da opção {n} ({nomes[n]})",
                tipo=TIPO_OPCAO,
                gatilho=GATILHO_OPCAO,
                alvo=ALVO_CONVERSA,
                familia=FAMILIA_CONVERSA,
                descricao=(
                    f"O comprador escreve só o {n} com o menu valendo (12 h): responde na "
                    "hora (o Duoke responde 12 h depois do menu)."
                ),
                partes=() if texto is None else (_texto(texto),),
                atraso_min=1,
                validade=_min(30),
                lojas_duoke=frozenset() if texto is None else lojas,
                condicoes={"sessao_h": 12, "opcao_sem_sessao": True},
                opcao=n,
                travada=texto is None,
                comparar=("evento", timedelta(0), _h(13)),
                atraso_max_duoke=_h(13),
                diferenca_combinada="na_hora",
            )
        )
    return saida


def _montar() -> dict[str, Automacao]:
    lista: list[Automacao] = [
        Automacao(
            codigo="shopee_menu",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='Menu "selecione sua dúvida"',
            tipo=TIPO_MENU,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao="Mensagem do comprador sem robô (menu ou opção) nas últimas 12 h → 1 min.",
            partes=(_texto(TEXTO_MENU),),
            atraso_min=1,
            validade=_min(30),
            lojas_duoke=SHOPEE_MENU,
            condicoes={"sessao_h": 12, "pular_em_disputa_com_pessoa": True},
            espera_duoke=_min(2),
            atraso_max_duoke=_min(20),
        ),
        *_opcoes("shopee", CANAL_CHAT, SHOPEE_MENU),
        Automacao(
            codigo="shopee_aguarde",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='"Recebemos sua mensagem, aguarde"',
            tipo=TIPO_AGUARDE,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "1ª mensagem do comprador sem resposta de pessoa → 10 min; no máximo um a cada 4 h."
            ),
            partes=(_texto(TEXTO_AGUARDE),),
            atraso_min=10,
            validade=_min(30),
            lojas_duoke=frozenset({"atv"}),
            condicoes={"intervalo_h": 4},
            espera_duoke=_min(2),
            atraso_max_duoke=_h(4),
        ),
        Automacao(
            codigo="shopee_convite",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Convite para seguir a loja",
            tipo=TIPO_CONVITE,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_COMPRADOR,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "Mensagem do comprador que nunca recebeu o convite → 1 min; uma vez por comprador."
            ),
            partes=(_texto(TEXTO_CONVITE_SHOPEE),),
            atraso_min=1,
            validade=_min(30),
            lojas_duoke=SHOPEE_CAMPANHAS,
            campanha=True,
            espera_duoke=_min(2),
            atraso_max_duoke=_min(20),
        ),
        Automacao(
            codigo="shopee_duvida_2h",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='"Ficou alguma dúvida?" (2 h)',
            tipo=TIPO_DUVIDA_1,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "2 h depois da 1ª mensagem do ciclo (7 dias; depois que a de 26 h sai, o "
                "próximo cartão de produto do comprador já abre outro), só para quem nunca "
                "comprou na loja; vai mesmo que a equipe já tenha respondido, como o Duoke."
            ),
            partes=(_texto(TEXTO_DUVIDA_1),),
            atraso_min=120,
            validade=_h(3),
            lojas_duoke=SHOPEE_CAMPANHAS,
            condicoes={
                "ciclo_dias": 7,
                # Medido no Duoke (06/10): o ciclo termina quando sai a de 26 h e o
                # cartão de produto seguinte abre outro (§4.5 do doc).
                "recomeca_no_cartao_depois_da_segunda": True,
                "so_quem_nunca_comprou": True,
                "nao_se_pessoa_respondeu": False,
            },
            campanha=True,
            seguinte="shopee_duvida_26h",
            espera_duoke=_min(5),
            comparar=("devido", _min(-30), _min(45)),
            atraso_max_duoke=_h(3),
        ),
        Automacao(
            codigo="shopee_duvida_26h",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='"Caso ainda esteja em dúvida" (26 h)',
            tipo=TIPO_DUVIDA_2,
            gatilho=GATILHO_SEGUINTE,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao='24 h depois do "ficou alguma dúvida", com a figurinha; as mesmas condições.',
            partes=(_texto(TEXTO_DUVIDA_2), dict(PARTE_FIGURINHA)),
            atraso_min=24 * 60,
            validade=_h(3),
            lojas_duoke=SHOPEE_CAMPANHAS,
            condicoes={"so_quem_nunca_comprou": True, "nao_se_pessoa_respondeu": False},
            campanha=True,
            espera_duoke=_min(5),
            comparar=("devido", _min(-30), _min(45)),
            atraso_max_duoke=_h(27),
        ),
        Automacao(
            codigo="shopee_pedido_recebido",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Pedido recebido",
            tipo=TIPO_PEDIDO_RECEBIDO,
            gatilho=GATILHO_PEDIDO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao="Pedido pago visto no Bling → 5 min (o Duoke sai 5 min depois do Bling).",
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_PEDIDO_RECEBIDO)),
            atraso_min=5,
            validade=_h(6),
            lojas_duoke=SHOPEE_CAMPANHAS,
            campanha=True,
            espera_duoke=_min(3),
            comparar=("evento", timedelta(0), _h(1)),
            atraso_max_duoke=_h(1),
        ),
        Automacao(
            codigo="shopee_entregue",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='Entregue (celular: filmar a abertura; mala: "sua mala chegou")',
            tipo=TIPO_ENTREGUE,
            gatilho=GATILHO_ENTREGUE,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Pedido entregue e ainda não concluído (varredura da Logística) → das 9h às "
                "20h (o Duoke manda de madrugada)."
            ),
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_ENTREGUE_CELULAR)),
            atraso_min=0,
            validade=_h(36),
            lojas_duoke=SHOPEE_CAMPANHAS,
            janela=(time(9, 0), time(20, 0)),
            campanha=True,
            comparar=("evento", timedelta(0), _h(36)),
            atraso_max_duoke=_h(36),
            diferenca_combinada="horario_comercial",
            so_duoke_espera=_h(14),
        ),
        Automacao(
            codigo="shopee_pos_conclusao",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='Pós-conclusão ("está tudo certo?")',
            tipo=TIPO_POS,
            gatilho=GATILHO_CONCLUIDO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao="4 h depois de o pedido ficar concluído, só sem avaliação e sem devolução.",
            partes=(_texto(TEXTO_POS_CONCLUSAO),),
            atraso_min=240,
            validade=_h(24),
            lojas_duoke=SHOPEE_CAMPANHAS,
            condicoes={"so_sem_avaliacao": True, "so_com_conversa": True},
            campanha=True,
            # O do Duoke sai perto das 4 h (mediana −17 s): na troca, espera 5 min.
            espera_duoke=_min(5),
            comparar=("evento", _h(3), _h(8)),
            atraso_max_duoke=_h(8),
        ),
        # ── As que faltavam (05/10/2026, à noite), SÓ EM SIMULAÇÃO ─────────
        Automacao(
            codigo="shopee_nao_pago",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome='Pedido não pago, com cupom ("carrinho")',
            tipo=TIPO_NAO_PAGO,
            gatilho=GATILHO_NAO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Pedido criado e ainda não pago → 30 min depois da criação, uma vez por pedido e "
                "uma por comprador em 24 h, com o cupom da faixa do valor (celular a partir de "
                "R$ 1.000). O DaVinci vê o não pago de hora em hora: sai mais tarde que o Duoke."
            ),
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_NAO_PAGO)),
            atraso_min=30,
            # O índice de pedidos roda no :22 com janela de 2 h: o não pago chega
            # de 0 a ~60 min depois da criação (mais o atraso da rodada).
            validade=_h(3),
            lojas_duoke=SHOPEE_NAO_PAGO,
            # Um por comprador em 24 h (`UM_POR_COMPRADOR_H`). Medido (14 dias,
            # 05/10/2026): com menos de 24 h do carrinho anterior da mesma loja,
            # o Duoke não mandou nenhum (0 de 16); de 27 h a 7 dias, mandou de
            # novo (26 vezes, o menor intervalo 27,1 h). Na simulação de 7 dias,
            # 168 h dava 14 "só Duoke" a mais.
            condicoes={"um_por_comprador_h": UM_POR_COMPRADOR_H},
            campanha=True,
            so_simular="cupom_nao_confirmado",
            lacunas=("valor_cupom",),
            comparar=("evento", timedelta(0), _h(3)),
            atraso_max_duoke=_h(1),
            diferenca_combinada="visto_de_hora_em_hora",
            so_duoke_espera=_h(3),
        ),
        # ── O brinde do pedido não pago (o dono, 05/11/2026) ───────────────
        Automacao(
            codigo="shopee_nao_pago_brinde",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Pedido não pago, com brinde por faixa",
            tipo=TIPO_NAO_PAGO_BRINDE,
            gatilho=GATILHO_NAO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Pedido criado e ainda não pago → 3 h depois da criação, das 9h às 21h (o que "
                "passaria das 21h sai às 20h45, se o pedido tiver 1 h; senão, às 9h), uma vez "
                "por pedido e uma por comprador em 7 dias, com um brinde pelo valor do pedido e "
                "pelo centro de custo da conta: mala a partir de R$ 300, celular e eletro a partir "
                "de R$ 650 (abaixo disso, não vai). É a única mensagem do não pago (o lembrete "
                "acabou em 07/12/2026). Em Enviar, confere na Shopee, na hora, que o pedido segue "
                "não pago. Se o comprador pagar esse pedido, o sistema põe nele, sozinho, o brinde "
                "prometido. O Duoke não manda esta mensagem. Depois dela, a resposta da IA que "
                "fala do brinde fica para pessoa por 7 dias."
            ),
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_NAO_PAGO_BRINDE)),
            # 07/12/2026, o dono: "voltamos só com 1 depois de 3 h do carrinho parado" — o
            # lembrete acabou e a oferta voltou para as 3 h (de 09/11 a 07/12 foi às 20 h, e
            # sobravam ~4 h para pagar antes de a Shopee cancelar, com 24 h).
            atraso_min=180,
            # A noite, como o lembrete tinha (10/11/2026): o que passaria das 21h sai às 20h45
            # com 1 h de pedido (`antes_da_noite_desde`); o resto espera as 9h. `antes_da_noite`
            # só age na regra com atraso longo (a que esperaria a manhã passando das 23 h de
            # pedido volta para a véspera). A conferência ao vivo segura o cancelado.
            validade=_h(14),
            antes_da_noite=True,
            antes_da_noite_desde=_h(1),
            lojas_duoke=SHOPEE_BRINDE,
            janela=(time(9, 0), time(21, 0)),
            # Em TODAS as lojas (o dono), a IA no automático também: em produção, 420
            # linhas do `shopee_nao_pago` pularam com `ia_no_automatico` nas lojas com
            # a IA ligada. A resposta do comprador vai para pessoa (`ia._talvez_enviar`).
            condicoes={"um_por_comprador_h": 168, "com_ia_no_automatico": True},
            campanha=True,
            lacunas=("brinde_oferta",),
            duoke_nao_manda=True,
        ),
        # ── O lembrete do não pago (o dono, 09/11/2026) ─────────────────────
        Automacao(
            codigo="shopee_nao_pago_lembrete",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Pedido não pago, lembrete (sem brinde) — desligada em 07/12/2026",
            tipo=TIPO_NAO_PAGO_LEMBRETE,
            gatilho=GATILHO_NAO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "DESLIGADA em 07/12/2026 (o dono): a oferta do brinde voltou a ser a única "
                "mensagem do não pago, às 3 h. Ligar esta de novo manda DUAS mensagens na mesma "
                "hora. O que ela fazia: 3 h depois da criação, das 9h às 21h, uma vez por pedido "
                "e uma por comprador em 7 dias, perguntava se aconteceu algum problema, sem "
                "brinde. O Duoke não manda esta mensagem."
            ),
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_NAO_PAGO_LEMBRETE)),
            atraso_min=180,
            # A noite (10/11/2026): o que passaria das 21h sai às 20h45 com 1 h de pedido
            # (`antes_da_noite_desde`), longe do brinde; o resto espera as 9h.
            antes_da_noite_desde=_h(1),
            validade=_h(14),
            lojas_duoke=SHOPEE_BRINDE,
            janela=(time(9, 0), time(21, 0)),
            condicoes={"um_por_comprador_h": 168, "com_ia_no_automatico": True},
            campanha=True,
            duoke_nao_manda=True,
        ),
        Automacao(
            codigo="shopee_avaliacao_boa",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Agradecimento da avaliação 4 e 5★ (pública + chat)",
            tipo=TIPO_AVALIACAO_BOA,
            gatilho=GATILHO_AVALIACAO,
            alvo=ALVO_AVALIACAO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Avaliação de 4 ou 5 estrelas lida pelo DaVinci (a cada 30 min) → 1 h depois: o "
                "agradecimento público e no chat (o Duoke: mediana de 1h20). Com queixa no "
                "comentário, fica para pessoa; sem como mandar o chat (ou com a IA no "
                "automático, sem a condição), só a pública."
            ),
            partes=(_publica(TEXTO_AGRADECER_PUBLICA), _texto(TEXTO_AGRADECER_CHAT)),
            atraso_min=60,
            validade=_h(24),
            lojas_duoke=SHOPEE_AVALIACAO,
            # Na loja com a IA no automático, o CHAT só com a condição ligada; a
            # pública sai sempre (29/10/2026, `chat_segurado_pela_ia`).
            condicoes={"com_ia_no_automatico": False},
            campanha=True,
            estrelas=(4, 5),
            # A resposta do Duoke chega até ~18 h depois (KFA, 1.079 min, 7 dias
            # até 05/10/2026): a janela é de 24 h para não dar "só DaVinci".
            comparar=("evento", timedelta(0), _h(24)),
            atraso_max_duoke=_h(24),
            so_duoke_espera=_h(3),
            # Na transição, espera o Duoke (o p99 dele) e a leitura da avaliação.
            espera_duoke=ESPERA_DUOKE_AVALIACAO,
        ),
        Automacao(
            codigo="shopee_avaliacao_ruim",
            plataforma="shopee",
            canal=CANAL_CHAT,
            nome="Resposta da avaliação 1 a 3★ (pública + pergunta no chat)",
            tipo=TIPO_AVALIACAO_RUIM,
            gatilho=GATILHO_AVALIACAO,
            alvo=ALVO_AVALIACAO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Avaliação de 1 a 3 estrelas lida pelo DaVinci (a cada 30 min) → 1 h depois: a "
                "resposta pública padrão (a mesma de hoje) e a pergunta no chat (o que "
                "aconteceu?); sem como mandar o chat (ou com a IA no automático, sem a "
                "condição), só a pública; já respondida por alguém da equipe, só a pergunta. "
                "A resposta do comprador vai para a equipe."
            ),
            # 29/10/2026, Eduardo ("Automática, texto padrão"): a pública volta,
            # com o texto que sai hoje (82 das 87 1–3★ respondidas em 30 dias;
            # as outras 5, de pessoa — SELECT em produção, 29/10/2026).
            partes=(_publica(TEXTO_AVALIACAO_RUIM_PUBLICA), _texto(TEXTO_ENTENDER_CHAT)),
            atraso_min=60,
            validade=_h(24),
            lojas_duoke=SHOPEE_AVALIACAO,
            condicoes={"com_ia_no_automatico": False},
            campanha=True,
            estrelas=(1, 3),
            # A resposta do Duoke chega até ~18 h depois (KFA, 1.079 min, 7 dias
            # até 05/10/2026): a janela é de 24 h para não dar "só DaVinci".
            comparar=("evento", timedelta(0), _h(24)),
            atraso_max_duoke=_h(24),
            so_duoke_espera=_h(3),
            # Na transição, espera o Duoke (o p99 dele) e a leitura da avaliação.
            espera_duoke=ESPERA_DUOKE_AVALIACAO,
        ),
        Automacao(
            codigo="tiktok_aguarde",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome='"Recebemos sua mensagem, aguarde"',
            tipo=TIPO_AGUARDE,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "1ª mensagem do comprador sem resposta de pessoa → 10 min; no máximo um a cada 8 h."
            ),
            partes=(_texto(TEXTO_AGUARDE),),
            atraso_min=10,
            validade=_min(30),
            lojas_duoke=TIKTOK_AGUARDE,
            condicoes={"intervalo_h": 8, "so_se_comprador_por_ultimo": True},
            espera_duoke=_min(2),
            atraso_max_duoke=_h(8),
        ),
        Automacao(
            codigo="tiktok_convite",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome="Convite para seguir a loja",
            tipo=TIPO_CONVITE,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao="1ª mensagem do comprador na conversa → 1 min; uma vez por conversa.",
            partes=(_texto(TEXTO_CONVITE_TIKTOK),),
            atraso_min=1,
            validade=_min(30),
            lojas_duoke=TIKTOK_CONVITE,
            espera_duoke=_min(2),
            atraso_max_duoke=_min(20),
        ),
        Automacao(
            codigo="tiktok_duvida_2h",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome='"Ficou alguma dúvida?" (2 h)',
            tipo=TIPO_DUVIDA_1,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "2 h depois da ÚLTIMA mensagem do comprador, em conversa em que ele mandou o "
                "cartão de um produto; ciclo de 7 dias."
            ),
            partes=(_texto(TEXTO_DUVIDA_1),),
            atraso_min=120,
            validade=_h(3),
            lojas_duoke=TIKTOK_DUVIDA,
            condicoes={
                "ciclo_dias": 7,
                "so_com_cartao_de_produto": True,
                "so_quem_nunca_comprou": True,
                "nao_se_pessoa_respondeu": False,
            },
            seguinte="tiktok_duvida_24h",
            espera_duoke=_min(5),
            comparar=("devido", _min(-30), _min(45)),
            atraso_max_duoke=_h(3),
        ),
        Automacao(
            codigo="tiktok_duvida_24h",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome='"Caso ainda esteja em dúvida" (24 h)',
            tipo=TIPO_DUVIDA_2,
            gatilho=GATILHO_SEGUINTE,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao='24 h depois do "ficou alguma dúvida"; as mesmas condições.',
            partes=(_texto(TEXTO_DUVIDA_2),),
            atraso_min=24 * 60,
            validade=_h(3),
            lojas_duoke=TIKTOK_DUVIDA,
            condicoes={"so_quem_nunca_comprou": True, "nao_se_pessoa_respondeu": False},
            espera_duoke=_min(5),
            comparar=("devido", _min(-30), _min(45)),
            atraso_max_duoke=_h(27),
        ),
        Automacao(
            codigo="tiktok_pedido_recebido",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome="Pedido recebido",
            tipo=TIPO_PEDIDO_RECEBIDO,
            gatilho=GATILHO_PEDIDO_TIKTOK,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                'O aviso de pedido da própria TikTok ("Agradecemos pelo seu pedido!") → 5 min: o '
                "cartão do pedido e o texto, uma vez por aviso. Só simulação: enviar exigiria "
                "abrir a conversa e o cartão do pedido pela API."
            ),
            partes=(dict(PARTE_CARTAO), _texto(TEXTO_PEDIDO_RECEBIDO)),
            atraso_min=5,
            validade=_h(6),
            lojas_duoke=TIKTOK_PEDIDO,
            so_simular="tiktok_abrir_conversa",
            compara_na_conversa=True,
            comparar=("evento", timedelta(0), _h(1)),
            atraso_max_duoke=_h(1),
        ),
        # O brinde do pedido não pago no TikTok (o dono, 05/11/2026): o mesmo texto, o
        # mesmo atraso e a mesma janela da Shopee, só o texto (sem cartão: `_conferir_parte`
        # é só da Shopee). Sem `campanha`: ela é o `auto_reply` da Shopee, que aqui não
        # existe. O pedido vem da rodada `indexar.indexar_tiktok_nao_pagos`.
        Automacao(
            codigo="tiktok_nao_pago_brinde",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome="Pedido não pago, com brinde por faixa",
            tipo=TIPO_NAO_PAGO_BRINDE,
            gatilho=GATILHO_NAO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "Pedido criado e ainda não pago → 3 h depois da criação, das 9h às 21h (o que "
                "passaria das 21h sai às 20h45, se o pedido tiver 1 h; senão, às 9h), uma vez "
                "por pedido e uma por comprador em 7 dias, com um brinde pelo valor do pedido e "
                "pelo centro de custo da conta: mala a partir de R$ 300, celular e eletro a partir "
                "de R$ 650 (abaixo disso, não vai). É a única mensagem do não pago (o lembrete "
                "acabou em 07/12/2026). Só para quem já tem conversa com a loja. Em Enviar, "
                "confere no TikTok, na hora, que o pedido segue não pago. Se o comprador pagar "
                "esse pedido, o sistema põe nele, sozinho, o brinde prometido. O Duoke não manda "
                "esta mensagem. Depois dela, a resposta da IA que fala do brinde fica para pessoa "
                "por 7 dias."
            ),
            partes=(_texto(TEXTO_NAO_PAGO_BRINDE),),
            # 07/12/2026, o dono: a oferta voltou para as 3 h e é a única mensagem (como na
            # Shopee). O TikTok cancela às 24 h da criação (155 de 155 medidos).
            atraso_min=180,
            # A noite como na Shopee: 20h45 com 1 h de pedido, senão as 9h; `antes_da_noite`
            # só age na regra com atraso longo.
            validade=_h(14),
            antes_da_noite=True,
            antes_da_noite_desde=_h(1),
            lojas_duoke=TIKTOK_BRINDE,
            janela=(time(9, 0), time(21, 0)),
            condicoes={"um_por_comprador_h": 168, "com_ia_no_automatico": True},
            lacunas=("brinde_oferta",),
            duoke_nao_manda=True,
        ),
        Automacao(
            codigo="tiktok_nao_pago_lembrete",
            plataforma="tiktok",
            canal=CANAL_CHAT,
            nome="Pedido não pago, lembrete (sem brinde) — desligada em 07/12/2026",
            tipo=TIPO_NAO_PAGO_LEMBRETE,
            gatilho=GATILHO_NAO_PAGO,
            alvo=ALVO_PEDIDO,
            familia=FAMILIA_PEDIDO,
            descricao=(
                "DESLIGADA em 07/12/2026 (o dono): a oferta do brinde voltou a ser a única "
                "mensagem do não pago, às 3 h. Ligar esta de novo manda DUAS mensagens na mesma "
                "hora. O que ela fazia: 3 h depois da criação, das 9h às 21h, uma vez por pedido "
                "e uma por comprador em 7 dias, perguntava se aconteceu algum problema, sem "
                "brinde, só para quem já tem conversa com a loja. O Duoke não manda esta mensagem."
            ),
            partes=(_texto(TEXTO_NAO_PAGO_LEMBRETE),),
            atraso_min=180,
            # A noite como na Shopee (10/11/2026): 20h45 com 1 h de pedido, senão as 9h.
            antes_da_noite_desde=_h(1),
            validade=_h(14),
            lojas_duoke=TIKTOK_BRINDE,
            janela=(time(9, 0), time(21, 0)),
            condicoes={"um_por_comprador_h": 168, "com_ia_no_automatico": True},
            duoke_nao_manda=True,
        ),
        Automacao(
            codigo="ml_menu",
            plataforma="ml",
            canal=CANAL_POS_VENDA,
            nome="Menu do pós-venda",
            tipo=TIPO_MENU,
            gatilho=GATILHO_MENSAGEM,
            alvo=ALVO_CONVERSA,
            familia=FAMILIA_CONVERSA,
            descricao=(
                "Mensagem do comprador no pack sem robô (menu ou opção) nas últimas 12 h → 1 min."
            ),
            partes=(_texto(TEXTO_MENU),),
            atraso_min=1,
            validade=_min(30),
            lojas_duoke=ML_MENU,
            condicoes={"sessao_h": 12, "pular_em_disputa_com_pessoa": True},
            espera_duoke=_min(2),
            atraso_max_duoke=_min(20),
        ),
        *_opcoes("ml", CANAL_POS_VENDA, ML_MENU),
    ]
    return {a.codigo: a for a in lista}


CATALOGO: dict[str, Automacao] = _montar()


def automacao(codigo: str) -> Automacao | None:
    return CATALOGO.get(codigo)


def por_plataforma(plataforma: str) -> list[Automacao]:
    return [a for a in CATALOGO.values() if a.plataforma == plataforma]


def partes_padrao(aut: Automacao, nome_loja: str | None = None) -> list[dict]:
    """O texto padrão da automação NESTA loja (o entregue muda de celular para mala)."""
    partes = [dict(p) for p in aut.partes]
    if aut.codigo == "shopee_entregue" and nome_normalizado(nome_loja) in SHOPEE_MALA:
        partes = [dict(PARTE_CARTAO), _texto(TEXTO_ENTREGUE_MALA)]
    return partes


# A semente ANTIGA da resposta da avaliação (a migration 0371: os textos do
# Duoke, iguais nas 14 lojas, versão 1 e ninguém mexeu — SELECT em produção,
# 29/10/2026, de novo à tarde: as 14 regras da 1–3★ com ela, versão 1). A regra
# que ainda tem exatamente ela vale pelo padrão novo (`partes_da_regra`): sem
# migration, e o texto que alguém editar fica.
PARTES_SEMENTE_ANTIGA: dict[str, list[dict]] = {
    "shopee_avaliacao_boa": [
        _publica(TEXTO_AVALIACAO_BOA_PUBLICA),
        _texto(TEXTO_AVALIACAO_BOA_CHAT),
    ],
    "shopee_avaliacao_ruim": [
        _publica(TEXTO_AVALIACAO_RUIM_PUBLICA),
        _texto(TEXTO_AVALIACAO_RUIM_CHAT),
    ],
}
# O padrão da 1–3★ que durou a tarde de 29/10/2026 (só a pergunta no chat, a
# pública com pessoa; não chegou a produção): a regra salva com ele exatamente
# (a semente do botão grava o padrão da hora) vale pelo padrão de agora, com a
# pública ("Automática, texto padrão"). Para mandar só o chat, tira-se a pública
# E muda-se o texto do chat — igual ao padrão anterior, volta a pública.
PARTES_PADRAO_ANTERIOR: dict[str, list[dict]] = {
    "shopee_avaliacao_ruim": [_texto(TEXTO_ENTENDER_CHAT)],
}


def partes_da_regra(
    aut: Automacao, partes: Iterable[dict] | None, nome_loja: str | None = None
) -> list[dict]:
    """As partes que VALEM para a regra (o motor, a prévia e a tela leem daqui). PURA.

    Sem partes, o padrão da loja; com a semente antiga da avaliação (ou o
    padrão anterior da 1–3★, só o chat), o padrão de agora (29/10/2026).
    """
    salvas = [dict(p) for p in (partes or []) if isinstance(p, dict)]
    if (
        not salvas
        or salvas == PARTES_SEMENTE_ANTIGA.get(aut.codigo)
        or salvas == PARTES_PADRAO_ANTERIOR.get(aut.codigo)
    ):
        salvas = partes_padrao(aut, nome_loja)
    return salvas


def tem_resposta_publica(partes: Iterable[dict]) -> bool:
    return any(isinstance(p, dict) and p.get("tipo") == PARTE_RESPOSTA_PUBLICA for p in partes)


def tem_chat(partes: Iterable[dict]) -> bool:
    """Alguma parte vai pelo CHAT (não é a resposta pública)?"""
    return any(isinstance(p, dict) and p.get("tipo") != PARTE_RESPOSTA_PUBLICA for p in partes)


def chat_segurado_pela_ia(aut: Automacao, f: dict, regra: Any = None) -> str | None:
    """A avaliação na loja com a IA no automático: o CHAT dela não sai. PURA.

    29/10/2026 (a revisão): antes a regra inteira pulava (`ia_no_automatico`)
    e, nas lojas com a IA do chat no automático (Barbosa, Kia, Vita), a
    pública padrão que o Duoke posta hoje parava de sair quando a regra fosse
    para Enviar. A pública não passa pela IA: sai sempre. O chat, só com a
    condição `com_ia_no_automatico` ligada — a resposta do comprador à
    pergunta vai para a Caixa Humano (`humano.triar`), não para a IA.
    """
    if (
        aut.alvo == ALVO_AVALIACAO
        and f.get("canal_auto")
        and not f.get("eventos_no_auto")
        and not _cond(regra, aut, "com_ia_no_automatico", False)
    ):
        return "ia_no_automatico"
    return None


# ── A queixa no comentário da avaliação boa (29/10/2026) ──────────────────
# A 4–5★ com problema escrito não recebe o agradecimento pronto: fica para
# pessoa (o registro mostra `queixa_no_comentario`). Larga de propósito —
# errar para o lado da pessoa custa um agradecimento escrito à mão; errar para
# o outro é agradecer quem reclamou. Sobre o texto sem acento e em minúsculas
# (`normalizar_inicio`). Medido em produção (30 dias até 29/10/2026, Shopee):
# das 2.244 avaliações 4–5★, 735 com texto e 177 com alguma destas pistas (8%
# de todas, ~5,9 por dia; 166 antes da revisão abaixo); nas 1–3★ com texto, 30 de 42.
# As negações que são ELOGIO ("sem nenhum problema", "nenhum defeito", "não
# demorou", "não trava", "não esquenta", "nada lento") saem antes.
# 29/10/2026, a revisão (as mesmas 735): o celular que trava, lento, a bateria
# fraca, esquenta, "dificuldade no touch", "não presta", "não conecta", "não é
# original", o "só é um pouco…" e o "mais" no lugar do "mas" ("lindo mais tá
# travando") passavam como elogio — e recebiam o agradecimento público.
_SEM_QUEIXA = re.compile(
    r"\b(sem|nenhum|nenhuma|zero|nao tive|nao teve|nao deu|livre de)( nenhum| nenhuma| qualquer)?"
    r" (problemas?|defeitos?|avarias?|danos?|riscos?|arranhao|arranhoes|atrasos?|demora"
    r"|dificuldades?|travamentos?|travadas?)\b"
    r"|\bnao demorou\b|\bnada de atraso\b"
    r"|\b(nao|nunca|nem|sem)( (esta|ta|fica|ficou|deu|e))? (trav|esquent)\w*"
    r"|\b(nao e|nada|nem um pouco) (lent[oa]|frac[oa]|fals[oa]|fake)\b"
)
_QUEIXA = re.compile(
    "|".join(
        (
            # O produto chegou com dano.
            r"defeit|quebr|estrag|danific|amassad|riscad|trincad|arranhad|rachad|manchad"
            r"|furad|rasgad|avariad",
            # Não funciona, veio errado ou faltando.
            r"nao (funciona|funcionou|liga|ligou|carrega|carregou|veio|chegou|recebi|serve"
            r"|serviu|encaixa|cabe|condiz|corresponde|presta|prestou|conecta|conectou|pareia"
            r"|pareou|emparelha|reconhece|dura|durou|segura|aguenta|vale)|parou de|\berrad"
            r"|faltand|veio sem|faltou|incomplet|diferente d",
            # O desempenho (29/10/2026): trava, lento, fraco, esquenta, dificuldade.
            r"\btrav(a|as|am|ando|ou|aram|ar|ado|ada|ados|adas|adinho|amento|amentos)\b"
            r"|\blent[oa]s?\b|\blentidao\b|\bfrac[oa]s?\b|\bfraquinh[oa]s?\b|esquent|dificuldade",
            # Devolução, troca, garantia, reembolso.
            r"devolv|devolu|reembols|estorn|garantia|troca",
            r"problema",
            # Atraso e extravio.
            r"demor|atras|nao entreg|extravi",
            # Insatisfação.
            r"pessim|horrivel|ruim|decepc|nao gostei|nao recomendo|insatisf|arrepend|golpe"
            r"|engan|falsific|replica|pirata|\busad|mentir|lixo|porcaria|vergonha|absurd"
            r"|descaso|desrespeit|nao e (o )?original|\bfals[oa]s?\b|\bfake\b",
            # A ressalva ("bom, mas…", "porém…", "só é um pouco…", e o "mais" no
            # lugar do "mas": "lindo mais tá travando").
            r"\bmas\b|porem|pena que|infelizmente|\bso que\b|\bso e\b|apesar|deixou a desejar"
            r"|esperava mais|poderia ser melhor|\bmais (ta|esta|e(?! mais)|veio|nao|so)\b",
        )
    )
)


def comentario_com_queixa(texto: str | None) -> bool:
    """O comentário da avaliação traz queixa ou problema (então: pessoa)? PURA."""
    t = normalizar_inicio(texto)
    if not t:
        return False
    return _QUEIXA.search(_SEM_QUEIXA.sub(" ", t)) is not None


def modo_semente(aut: Automacao, nome_loja: str | None) -> str:
    """`simular` onde o Duoke manda hoje; `desligado` no resto (e na opção 4)."""
    if aut.travada:
        return MODO_DESLIGADO
    return MODO_SIMULAR if nome_normalizado(nome_loja) in aut.lojas_duoke else MODO_DESLIGADO


def regra_semente(aut: Automacao, nome_loja: str | None) -> dict:
    """Os campos da regra que a semente (migration 0366 e o botão da tela) cria."""
    inicio, fim = aut.janela if aut.janela else (None, None)
    return {
        "automacao": aut.codigo,
        "plataforma": aut.plataforma,
        "modo": modo_semente(aut, nome_loja),
        "partes": partes_padrao(aut, nome_loja),
        "atraso_min": aut.atraso_min,
        "janela_inicio": inicio,
        "janela_fim": fim,
        "condicoes": dict(aut.condicoes),
    }


def plataforma_da_integracao(valor: Any) -> str:
    """O valor da plataforma de `integrations.platform` (enum ou texto)."""
    return str(getattr(valor, "value", valor) or "").lower()


# ── Assinaturas do Duoke (o começo do texto normalizado) ──────────────────
# (tipo, opção, como casa, trecho). Os textos do Duoke, medidos em produção
# (levantamento de 05/10/2026). "contem" para o que começa pelo usuário do
# comprador ou pela saudação com o nome.
ASSINATURAS_DUOKE: tuple[tuple[str, int | None, str, str], ...] = (
    (TIPO_MENU, None, "inicio", "ola, por favor selecione sua duvida"),
    (TIPO_OPCAO, 1, "inicio", "a entrega e feita pela shopee, nao temos acesso ao transporte"),
    (
        TIPO_OPCAO,
        1,
        "inicio",
        "a entrega e feita pelo mercado livre, nao temos acesso ao transporte",
    ),
    (TIPO_OPCAO, 2, "inicio", "todos nossos produtos sao enviados com nota fiscal"),
    (TIPO_OPCAO, 3, "inicio", "o pedido pode ser encerrado a qualquer momento antes do envio"),
    (TIPO_OPCAO, 5, "inicio", "por favor, descreva qual e o defeito do produto"),
    (TIPO_OPCAO, 6, "inicio", "descreva sua duvida que assim que um atendente"),
    (TIPO_AGUARDE, None, "inicio", "ola, a sua mensagem foi recebida"),
    (TIPO_CONVITE, None, "contem", "ja segue nossa loja aqui"),
    (TIPO_DUVIDA_1, None, "inicio", "ficou alguma duvida sobre o produto"),
    (TIPO_DUVIDA_2, None, "inicio", "tudo bem? caso ainda esteja em duvida"),
    (TIPO_PEDIDO_RECEBIDO, None, "inicio", "oi! recebemos seu pedido e ja estamos preparando"),
    (TIPO_ENTREGUE, None, "contem", "confirmamos a entrega do seu pedido"),
    (TIPO_ENTREGUE, None, "contem", "que alegria saber que sua mala ja chegou"),
    (TIPO_POS, None, "contem", "so passando para saber se esta tudo certo com o seu produto"),
    # O "carrinho" (pedido não pago): o cartão do pedido vai junto (a até 2 s).
    (TIPO_NAO_PAGO, None, "contem", "notamos que voce deixou alguns itens no carrinho"),
)

# A resposta da avaliação do Duoke: a PÚBLICA (`atendimento_avaliacoes_loja.
# resposta_loja`) e a do CHAT (que começa pelo usuário no 1–3★). Fora das
# `ASSINATURAS_DUOKE` de propósito: o comparador dela é pela avaliação, não
# pela mensagem (o "só Duoke" de mensagem não a conta duas vezes). As DUAS
# frases têm de estar (pessoa que escreve só "obrigado pela confiança" não casa).
ASSINATURAS_AVALIACAO: tuple[tuple[str, str, str], ...] = (
    (TIPO_AVALIACAO_BOA, "obrigado pela confianca", "volte sempre que precisar"),
    (TIPO_AVALIACAO_RUIM, "sentimos muito pela experiencia", "nao foi o atendimento que buscamos"),
)
# O `resposta_em` que a Shopee grava na avaliação fica 59 min DEPOIS do envio
# real (medido em produção: 3.540 s em todas, contra a mensagem do chat que sai
# junto). A hora da resposta do Duoke é ele menos isto.
ATRASO_RESPOSTA_EM_SHOPEE = timedelta(minutes=59)


def assinatura(texto: str | None) -> tuple[str, int | None] | None:
    """O modelo do Duoke (tipo, opção) que o texto é, ou None. PURA."""
    n = normalizar_inicio((texto or "")[:400])
    if not n:
        return None
    for tipo, opcao, como, trecho in ASSINATURAS_DUOKE:
        if n.startswith(trecho) if como == "inicio" else trecho in n:
            return tipo, opcao
    return None


def assinatura_avaliacao(texto: str | None) -> str | None:
    """A resposta de avaliação do Duoke (pública ou do chat): o tipo, ou None. PURA."""
    n = normalizar_inicio((texto or "")[:600])
    if not n:
        return None
    for tipo, frase, outra in ASSINATURAS_AVALIACAO:
        if frase in n and outra in n:
            return tipo
    return None


# A resposta pública da AUTOMAÇÃO foi à plataforma e o resultado ainda não
# voltou (29/10/2026): a marca na avaliação (`dados`), gravada ANTES do
# `reply_comment` (`avaliacoes.marcar_publica_em_voo`). Saiu → vira
# `dados.automacao`; a Shopee recusou → sai. Fica no ambíguo (timeout), no
# processo que morreu e no banco que falhou depois de a Shopee aceitar: a
# resposta que a leitura trouxer é NOSSA — com o texto padrão da 1–3★, igual ao
# do Duoke, só a marca diz quem mandou.
MARCA_PUBLICA_EM_VOO = "automacao_em_voo"


def publica_da_automacao(dados: dict | None) -> bool:
    """A resposta pública da avaliação saiu (ou pode ter saído) pela automação? PURA."""
    d = dados if isinstance(dados, dict) else {}
    return bool(d.get("automacao") or d.get(MARCA_PUBLICA_EM_VOO))


def publica_do_duoke(resposta: str | None, dados: dict | None) -> str | None:
    """A resposta PÚBLICA da avaliação conta como a do Duoke: o tipo, ou None. PURA.

    O modelo dele (`assinatura_avaliacao`), menos (29/10/2026) a que saiu pelo
    DaVinci — a da automação (`publica_da_automacao`: a marca, não o texto, que
    na 1–3★ é o mesmo dele) ou a de alguém na caixa "Responder em público"
    (`dados.respondida_pelo_davinci`). Com a regra em Enviar e o Duoke ainda
    ligado, a dele (sem marca) segue sendo dele: pula a nossa e dispara o
    disjuntor. A equipe não posta mais o texto fixo à mão (29/10/2026: a pública
    da 1–3★ é automática); quem postar assim na Shopee conta como o Duoke — o lado
    seguro. O motor, o comparador e o "só Duoke" leem daqui.
    """
    d = dados if isinstance(dados, dict) else {}
    if not (resposta or "").strip() or publica_da_automacao(d) or d.get("respondida_pelo_davinci"):
        return None
    return assinatura_avaliacao(resposta)


def estrelas_da_faixa(estrelas: int | None) -> str | None:
    """A automação de resposta de avaliação pela nota (None = fora). PURA."""
    if estrelas is None:
        return None
    for aut in CATALOGO.values():
        if aut.estrelas and aut.estrelas[0] <= int(estrelas) <= aut.estrelas[1]:
            return aut.codigo
    return None


def automacao_do_modelo(
    tipo: str | None, opcao: int | None, plataforma: str, canal: str
) -> str | None:
    """A nossa automação que faz o mesmo que este modelo do Duoke (None = fora). PURA."""
    if not tipo:
        return None
    if tipo == TIPO_OPCAO:
        codigo = f"{plataforma}_opcao_{opcao}"
    else:
        codigo = next(
            (
                a.codigo
                for a in CATALOGO.values()
                if a.plataforma == plataforma and a.canal == canal and a.tipo == tipo
            ),
            None,
        )
    return codigo if codigo in CATALOGO else None


def digito_opcao(texto: str | None) -> int | None:
    """O comprador escreveu só o número da opção (1 a 6)? PURA."""
    m = _DIGITO.match(texto or "")
    return int(m.group(1)) if m else None


# ── A mensagem classificada (sem texto) ───────────────────────────────────


@dataclass(frozen=True)
class Msg:
    """Uma mensagem da conversa, só com o que a decisão precisa — nunca o texto."""

    id: Any
    autor: str
    origem: str
    em: datetime
    visto_em: datetime
    status: str = ""
    digito: int | None = None
    # Comprador: o cartão que ele mandou ("produto" | "pedido").
    cartao: str | None = None
    # Loja/sistema: automática pela régua (texto + payload).
    automatica: bool = False
    # O modelo do Duoke (tipo, opção) — só de fora (`externo`/`sistema`).
    tipo_duoke: str | None = None
    opcao_duoke: int | None = None
    # A nossa (motor de automações): o código da automação.
    nossa: str | None = None
    # O cartão de pedido (da loja ou do comprador): o número do pedido.
    pedido: str | None = None
    # Shopee: o comprador mexeu no chat sem escrever (a pergunta pronta que o
    # robô da Shopee respondeu, `bundle_message` do `server`, gravada como
    # `sistema`). O convite do Duoke conta isso como a 1ª mensagem (medido: 31
    # dos 43 convites sem mensagem do comprador nos 10 min antes, em 7 dias).
    interacao: bool = False

    @property
    def do_comprador(self) -> bool:
        return self.autor == AUTOR_CLIENTE

    @property
    def pessoa_da_loja(self) -> bool:
        """Resposta de PESSOA da loja: a régua da fila "Falta responder"."""
        return (
            self.autor == AUTOR_LOJA
            and self.status != MSG_FALHOU
            and self.origem in (ORIGEM_EXTERNO, ORIGEM_HUMANO, ORIGEM_IA)
            and not self.automatica
        )

    @property
    def tipo_auto(self) -> str | None:
        """O tipo da mensagem automática (do Duoke ou nossa)."""
        if self.nossa:
            aut = CATALOGO.get(self.nossa)
            return aut.tipo if aut else None
        return self.tipo_duoke

    @property
    def opcao_auto(self) -> int | None:
        if self.nossa:
            aut = CATALOGO.get(self.nossa)
            return aut.opcao if aut else None
        return self.opcao_duoke


def classificar(
    *,
    id: Any,  # noqa: A002 — o id da mensagem
    autor: str,
    origem: str,
    status: str | None,
    texto: str | None,
    payload: object,
    em: datetime,
    visto_em: datetime | None = None,
) -> Msg:
    """Lê a mensagem e devolve só os sinais (sem texto). PURA."""
    payload = payload if isinstance(payload, dict) else {}
    em = _utc(em)
    visto = _utc(visto_em) if visto_em is not None else em
    conteudo = payload.get("content") if isinstance(payload.get("content"), dict) else {}
    pedido = None
    if payload.get("message_type") == "order" or payload.get("type") == "ORDER_CARD":
        pedido = str(conteudo.get("order_sn") or conteudo.get("order_id") or "").strip() or None
    if autor == AUTOR_CLIENTE:
        cartao = None
        if e_cartao_do_comprador(payload):
            produto = payload.get("message_type") in ("item", "variation_card") or (
                payload.get("type") == "PRODUCT_CARD"
            )
            cartao = "produto" if produto else "pedido"
        return Msg(
            id=id,
            autor=autor,
            origem=origem,
            em=em,
            visto_em=visto,
            status=status or "",
            digito=digito_opcao(texto) if cartao is None else None,
            cartao=cartao,
            pedido=pedido,
        )
    marca = marca_automacao(payload)
    nossa = None
    if origem == ORIGEM_AUTO or marca is not None:
        codigo = str((marca or {}).get("codigo") or "")
        nossa = codigo if codigo in CATALOGO else (codigo or "desconhecida")
    tipo_duoke = opcao_duoke = None
    if nossa is None and origem in (ORIGEM_EXTERNO, ORIGEM_SISTEMA):
        achado = assinatura(texto)
        if achado:
            tipo_duoke, opcao_duoke = achado
    return Msg(
        id=id,
        autor=autor,
        origem=origem,
        em=em,
        visto_em=visto,
        status=status or "",
        interacao=payload.get("message_type") == "bundle_message"
        and payload.get("source") == "server",
        automatica=e_mensagem_automatica(texto, payload),
        tipo_duoke=tipo_duoke,
        opcao_duoke=opcao_duoke,
        nossa=nossa,
        pedido=pedido,
    )


# ── Relógio e horário ─────────────────────────────────────────────────────


def _utc(quando: datetime) -> datetime:
    if quando.tzinfo is None:
        return quando.replace(tzinfo=UTC)
    return quando.astimezone(UTC)


def ajustar_janela(devido: datetime, inicio: time | None, fim: time | None) -> datetime:
    """O `devido` que cai fora da janela de horário (São Paulo) anda para a próxima abertura."""
    devido = _utc(devido)
    if inicio is None or fim is None:
        return devido
    local = devido.astimezone(SP)
    abre = local.replace(hour=inicio.hour, minute=inicio.minute, second=0, microsecond=0)
    fecha = local.replace(hour=fim.hour, minute=fim.minute, second=0, microsecond=0)
    if abre <= local < fecha:
        return devido
    if local < abre:
        return abre.astimezone(UTC)
    return (abre + timedelta(days=1)).astimezone(UTC)


def devido_antes_da_noite(devido: datetime, janela: tuple[time, time] | None) -> datetime:
    """O `devido` que cai fora da janela VOLTA para `ANTES_DE_FECHAR` antes de ela fechar
    (São Paulo). PURA.

    O brinde do não pago às 20 h (o dono, 09/11/2026): a Shopee e o TikTok cancelam o
    não pago com 24 h exatas, e esperar a abertura da manhã passaria do cancelamento.
    """
    devido = _utc(devido)
    if not janela:
        return devido
    inicio, fim = janela
    local = devido.astimezone(SP)
    abre = local.replace(hour=inicio.hour, minute=inicio.minute, second=0, microsecond=0)
    fecha = local.replace(hour=fim.hour, minute=fim.minute, second=0, microsecond=0)
    if abre <= local < fecha:
        return devido
    ultimo = fecha - ANTES_DE_FECHAR
    if local < abre:
        ultimo -= timedelta(days=1)
    return ultimo.astimezone(UTC)


def vale_depois_de_fechar(
    aut: Automacao, devido: datetime, agora: datetime, janela: tuple[time, time] | None
) -> bool:
    """O não pago que venceu DENTRO da janela ainda sai até `TOLERANCIA_DEPOIS_DE_FECHAR`
    depois de ela fechar. PURA.

    10/11/2026: o motor roda nos minutos pares — o que vence às 20h59 só é visto às 21h00,
    com a janela fechada, e esperar as 9h passa do cancelamento da plataforma (24 h).
    """
    if aut.tipo not in TIPOS_NAO_PAGO_AO_VIVO or not janela:
        return False
    devido = _utc(devido)
    if ajustar_janela(devido, *janela) != devido:
        return False
    # Contado do FECHAMENTO do dia em que venceu (não do `devido`): a de 20h45 que as
    # rodadas até 20h58 não alcançaram também sai até 21h15.
    fim = janela[1]
    fecha = devido.astimezone(SP).replace(hour=fim.hour, minute=fim.minute, second=0, microsecond=0)
    return _utc(agora) <= fecha + TOLERANCIA_DEPOIS_DE_FECHAR


def validade_ate(aut: Automacao, devido: datetime, janela: tuple[time, time] | None) -> datetime:
    """Até quando a linha ainda vale. O entregue vale até o fim da janela do dia seguinte."""
    devido = _utc(devido)
    if aut.tipo == TIPO_ENTREGUE and janela:
        local = devido.astimezone(SP) + timedelta(days=1)
        fim = local.replace(hour=janela[1].hour, minute=janela[1].minute, second=0, microsecond=0)
        return fim.astimezone(UTC)
    return devido + aut.validade


def janela_comparacao(
    aut: Automacao, evento_em: datetime | None, devido_em: datetime
) -> tuple[datetime, datetime]:
    """Onde procurar a mensagem do Duoke desta linha."""
    base, de, ate = aut.comparar
    ref = _utc(evento_em) if base == "evento" and evento_em is not None else _utc(devido_em)
    return ref + de, ref + ate


# ── Renderização e validação ──────────────────────────────────────────────


def _sem_nome(texto: str) -> str:
    """Tira o `{comprador}` sem deixar a frase quebrada.

    "Oi, {comprador}! …" → "Oi! …"; "{comprador} já segue…" → "Já segue…".
    """
    t = re.sub(r",\s*\{comprador\}\s*(?=[!?.,])", "", texto)
    t = re.sub(
        r"^\s*\{comprador\}\s*,?\s*(\w)",
        lambda m: m.group(1).upper(),
        t,
    )
    t = t.replace(PLACEHOLDER_COMPRADOR, "")
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def renderizar_texto(texto: str, comprador: str | None) -> str:
    nome = " ".join((comprador or "").split())
    if not nome:
        return _sem_nome(texto)
    return texto.replace(PLACEHOLDER_COMPRADOR, nome)


def _preencher(texto: str, valores: dict[str, str] | None) -> str:
    """As lacunas próprias da automação (`{valor_cupom}`); a que ficar, o validador barra."""
    for chave, valor in (valores or {}).items():
        if valor is not None:
            texto = texto.replace("{" + chave + "}", str(valor))
    return texto


def variantes(texto: str | None) -> list[str]:
    """As versões do texto: os blocos separados por uma linha só com `||`. PURA."""
    blocos: list[list[str]] = [[]]
    for linha in str(texto or "").split("\n"):
        if linha.strip() == SEPARADOR_VARIANTES:
            blocos.append([])
        else:
            blocos[-1].append(linha)
    return ["\n".join(b).strip() for b in blocos] if len(blocos) > 1 else [str(texto or "")]


def escolher_variante(n: int, semente: str | None, indice: int = 0) -> int:
    """Qual das `n` versões sai: sempre a mesma para a mesma `semente` (a chave
    da linha) — a decisão, a reconferência e a prévia concordam. Sem semente, a
    primeira. PURA."""
    if n <= 1 or not semente:
        return 0
    return int(hashlib.sha256(f"{semente}:{indice}".encode()).hexdigest()[:8], 16) % n


def renderizar(
    partes: Iterable[dict],
    *,
    comprador: str | None,
    plataforma: str,
    canal: str,
    valores: dict[str, str] | None = None,
    semente: str | None = None,
) -> tuple[list[dict], list[str]]:
    """As partes prontas para sair + os motivos do validador (vazio = pode).

    Com o nome, o texto que não passa no validador (o usuário do comprador
    parece telefone ou perfil) tenta de novo SEM o nome — o Duoke manda de
    qualquer jeito, e a mensagem sem o nome continua a mesma. `valores`
    preenche as lacunas próprias da automação (o cupom do "carrinho"). A
    resposta PÚBLICA da avaliação passa pelo validador do canal dela
    (`avaliacao`: 500 caracteres na Shopee). O texto com VERSÕES (`variantes`,
    29/10/2026) valida todas e sai a de `escolher_variante(semente)`.
    """
    from app.services.atendimento import validador
    from app.services.atendimento.constantes import CANAL_AVALIACAO

    saida: list[dict] = []
    motivos: list[str] = []
    for indice, parte in enumerate(partes):
        if not isinstance(parte, dict):
            motivos.append("parte inválida")
            continue
        tipo = parte.get("tipo")
        if tipo not in TIPOS_COM_TEXTO:
            if tipo not in TIPOS_PARTE:
                motivos.append(f"parte desconhecida ({tipo})")
            saida.append(dict(parte))
            continue
        canal_parte = CANAL_AVALIACAO if tipo == PARTE_RESPOSTA_PUBLICA else canal
        versoes = variantes(parte.get("texto"))
        prontos: list[str | None] = []
        for versao in versoes:
            bruto = _preencher(versao, valores)
            tentativas = [renderizar_texto(bruto, comprador)]
            if comprador and PLACEHOLDER_COMPRADOR in bruto:
                tentativas.append(renderizar_texto(bruto, None))
            ultimo: list[str] = []
            pronto = None
            for t in tentativas:
                normalizado = validador.normalizar(t, plataforma=plataforma, canal=canal_parte)
                ultimo = list(
                    validador.validar(
                        normalizado, plataforma=plataforma, canal=canal_parte, origem=ORIGEM_AUTO
                    )
                )
                if not ultimo:
                    pronto = normalizado
                    break
            if pronto is None:
                motivos.extend(ultimo or ["texto vazio"])
            prontos.append(pronto)
        if any(p is None for p in prontos):
            continue
        saida.append(
            {"tipo": tipo, "texto": prontos[escolher_variante(len(prontos), semente, indice)]}
        )
    if not any(p.get("tipo") == "texto" for p in saida) and not motivos:
        motivos.append("sem texto")
    return saida, list(dict.fromkeys(motivos))


# ── Gatilhos que nascem de uma conversa (PURO) ────────────────────────────


@dataclass(frozen=True)
class Linha:
    """Uma linha do registro da conversa, como a descoberta e a decisão a veem."""

    automacao: str
    estado: str
    chave: str
    evento_em: datetime | None
    devido_em: datetime
    gatilho_mensagem_id: Any = None


@dataclass(frozen=True)
class Candidato:
    automacao: str
    chave: str
    alvo: str
    gatilho_mensagem_id: Any
    evento_em: datetime
    devido_em: datetime
    # TikTok "ficou alguma dúvida": a linha agendada anda com a ÚLTIMA mensagem.
    atualizar_agendado: bool = False


@dataclass
class Conversa:
    """O que a descoberta sabe da conversa."""

    id: Any
    plataforma: str
    canal: str
    comprador_id: str | None
    msgs: list[Msg]
    registro: list[Linha]
    ativas: dict[str, Any]  # codigo → regra (com `condicoes`, `atraso_min`, `janela_*`)
    desde: datetime


def _cond(regra: Any, aut: Automacao, chave: str, padrao: Any = None) -> Any:
    condicoes = getattr(regra, "condicoes", None) if regra is not None else None
    if isinstance(condicoes, dict) and chave in condicoes:
        return condicoes[chave]
    return aut.condicoes.get(chave, padrao)


def _atraso(regra: Any, aut: Automacao) -> timedelta:
    valor = getattr(regra, "atraso_min", None) if regra is not None else None
    return timedelta(minutes=int(valor if valor is not None else aut.atraso_min))


def _janela(regra: Any, aut: Automacao) -> tuple[time, time] | None:
    if regra is not None:
        ini, fim = getattr(regra, "janela_inicio", None), getattr(regra, "janela_fim", None)
        if ini is not None and fim is not None:
            return ini, fim
        if hasattr(regra, "janela_inicio"):
            return None
    return aut.janela


def janela_da_regra(regra: Any, aut: Automacao) -> tuple[time, time] | None:
    return _janela(regra, aut)


# ── O modo seco mede o DaVinci SOZINHO ────────────────────────────────────
# A crítica de 05/10 (a contraprova da simulação de 7 dias): o estado do robô —
# a sessão de 12 h do menu, o intervalo do "aguarde", o ciclo do "ficou alguma
# dúvida" — contava as mensagens que o Duoke mandou DE VERDADE. Depois da troca
# esse estado vem só do DaVinci, e os dois não andam juntos: a resposta da opção
# do Duoke sai 12 h depois do menu (a do DaVinci, 1 min depois do dígito), e a
# sessão que ela abre segurava o menu do DaVinci no modo seco — o comparador
# nunca via a diferença (o menu da Shopee caía de 99,1% para 93,3% de precisão
# sem ela). Agora, numa regra em SIMULAR, a mensagem do Duoke daquela automação
# depois do corte (a regra ligada e o motor rodando) sai do estado e vale a
# linha simulada do DaVinci (o registro); antes do corte, o histórico do Duoke
# (o DaVinci ainda não tinha linha). O comparador continua comparando com o
# Duoke. Em `enviar` e em `desligado` a mensagem do Duoke fica: é a que o
# comprador recebeu de verdade. O convite e as campanhas do pedido não entram:
# o convite é uma vez por comprador (a chave) e sai no mesmo minuto nos dois.
TIPOS_DO_ROBO = frozenset({TIPO_MENU, TIPO_OPCAO, TIPO_AGUARDE, TIPO_DUVIDA_1, TIPO_DUVIDA_2})


def cortes_do_modo_seco(
    regras: Iterable[Any], motor_desde: datetime | None = None
) -> dict[str, datetime]:
    """Automação em `simular` → desde quando o DaVinci responde pelo estado dela. PURA.

    O corte é o mais tarde entre `ligada_desde` e o começo do motor: antes
    disso o DaVinci não tinha linha, e o histórico do Duoke é o que vale.
    """
    saida: dict[str, datetime] = {}
    for regra in regras:
        if getattr(regra, "modo", None) != MODO_SIMULAR:
            continue
        marcos = [
            _utc(x) for x in (getattr(regra, "ligada_desde", None), motor_desde) if x is not None
        ]
        if marcos:
            saida[regra.automacao] = max(marcos)
    return saida


def sem_o_duoke_substituido(
    msgs: Iterable[Msg], *, plataforma: str, canal: str, cortes: dict[str, datetime] | None
) -> list[Msg]:
    """As mensagens que valem para o ESTADO do robô (veja `TIPOS_DO_ROBO`). PURA.

    Sai a mensagem do Duoke de uma automação que o DaVinci está simulando, a
    partir do corte dela (`cortes_do_modo_seco`): no lugar dela vale a linha
    simulada do DaVinci, que já está no registro da conversa.
    """
    if not cortes:
        return list(msgs)
    saida = []
    for m in msgs:
        if m.tipo_duoke in TIPOS_DO_ROBO and not m.nossa:
            codigo = automacao_do_modelo(m.tipo_duoke, m.opcao_duoke, plataforma, canal)
            corte = cortes.get(codigo) if codigo else None
            if corte is not None and m.em >= corte:
                continue
        saida.append(m)
    return saida


def _envios(
    conv: Conversa, tipos: set[str], plataforma: str, *, do_duoke: bool = True
) -> list[datetime]:
    """Quando saiu (ou vai sair) uma mensagem destes tipos na conversa.

    O Duoke e o DaVinci (a mensagem nossa que voltou) pelas mensagens; o modo
    seco pelas linhas do registro que contam como saída. `do_duoke=False`:
    só as nossas (mensagem e registro) — o modo seco não se cala pelo que o
    Duoke mandou DEPOIS do gatilho.
    """
    saida = [
        m.em
        for m in conv.msgs
        if not m.do_comprador and m.tipo_auto in tipos and (do_duoke or m.nossa)
    ]
    for linha in conv.registro:
        aut = CATALOGO.get(linha.automacao)
        if (
            aut
            and aut.plataforma == plataforma
            and aut.tipo in tipos
            and linha.estado in ESTADOS_QUE_SAEM
        ):
            saida.append(linha.devido_em)
    return sorted(saida)


def _cand(
    aut: Automacao,
    conv: Conversa,
    b: Msg,
    devido: datetime,
    *,
    chave: str | None = None,
    atualizar: bool = False,
) -> Candidato:
    return Candidato(
        automacao=aut.codigo,
        chave=chave or f"conversa:{conv.id}:msg:{b.id}",
        alvo=aut.alvo,
        gatilho_mensagem_id=b.id,
        evento_em=b.em,
        devido_em=devido,
        atualizar_agendado=atualizar,
    )


def _sessao_do_robo(
    conv: Conversa,
    plataforma: str,
    em: datetime,
    sessao: timedelta,
    *,
    chave: str | None = None,
    pendentes: Iterable[tuple[datetime, datetime]] = (),
) -> bool:
    """Há robô (menu ou opção) valendo para a mensagem do comprador em `em`?

    Vale o que o comprador VIU (mensagem do Duoke ou nossa, nas `sessao`
    horas ANTES dela) e o que o motor já agendou ou mandou por um gatilho
    ANTERIOR — mesmo que saia depois dela: a 2ª mensagem do mesmo minuto não
    ganha outro menu (o Duoke também manda um só). A mensagem do Duoke DEPOIS
    dela não conta: no modo seco é o Duoke respondendo a ela mesma.
    """
    tipos = {TIPO_MENU, TIPO_OPCAO}
    if any(
        not m.do_comprador and m.tipo_auto in tipos and em - sessao <= m.em < em for m in conv.msgs
    ):
        return True
    for linha in conv.registro:
        aut = CATALOGO.get(linha.automacao)
        if (
            aut is not None
            and aut.plataforma == plataforma
            and aut.tipo in tipos
            and linha.estado in ESTADOS_QUE_SAEM
            and linha.chave != chave
            and linha.evento_em is not None
            and linha.evento_em <= em
            and linha.devido_em >= em - sessao
        ):
            return True
    # `<=`: duas mensagens no mesmo segundo (o cartão e o texto) abrem UMA sessão.
    return any(evento <= em and devido >= em - sessao for evento, devido in pendentes)


def _menu_antes(conv: Conversa, plataforma: str, em: datetime) -> datetime | None:
    """O último menu (do Duoke, nosso, ou linha nossa) ANTES de `em`, de qualquer idade."""
    tempos = [
        m.em for m in conv.msgs if not m.do_comprador and m.tipo_auto == TIPO_MENU and m.em < em
    ]
    for linha in conv.registro:
        aut = CATALOGO.get(linha.automacao)
        if (
            aut is not None
            and aut.plataforma == plataforma
            and aut.tipo == TIPO_MENU
            and linha.estado in ESTADOS_QUE_SAEM
            and linha.devido_em < em
        ):
            tempos.append(linha.devido_em)
    return max(tempos) if tempos else None


def _opcao_vale(conv: Conversa, plataforma: str, b: Msg) -> bool:
    """O dígito do comprador é uma OPÇÃO? Com o menu valendo (12 h) — ou, como o
    Duoke, com qualquer menu antes na conversa (o "robô liberado": medido, o Duoke
    responde a opção na hora quem já conhece o menu, sem mandar outro)."""
    codigo = f"{plataforma}_opcao_{b.digito}"
    if not b.digito or codigo not in conv.ativas:
        return False
    aut = CATALOGO[codigo]
    regra = conv.ativas[codigo]
    ultimo = _menu_antes(conv, plataforma, b.em)
    if ultimo is None:
        return False
    sessao = timedelta(hours=float(_cond(regra, aut, "sessao_h", 12)))
    return b.em - ultimo <= sessao or bool(_cond(regra, aut, "opcao_sem_sessao", True))


def _menu(conv: Conversa, aut: Automacao, regra: Any) -> list[Candidato]:
    sessao = timedelta(hours=float(_cond(regra, aut, "sessao_h", 12)))
    saida = []
    novos: list[tuple[datetime, datetime]] = []
    for b in (m for m in conv.msgs if m.do_comprador):
        chave = f"conversa:{conv.id}:msg:{b.id}"
        if _sessao_do_robo(conv, aut.plataforma, b.em, sessao, chave=chave, pendentes=novos):
            continue
        if _opcao_vale(conv, aut.plataforma, b):
            # O dígito de quem já conhece o menu é respondido pela opção (sem menu
            # novo), e a resposta da opção abre a sessão do robô.
            novos.append((b.em, b.em + timedelta(minutes=1)))
            continue
        if b.visto_em < conv.desde:
            continue
        devido = ajustar_janela(b.em + _atraso(regra, aut), *(_janela(regra, aut) or (None, None)))
        saida.append(_cand(aut, conv, b, devido))
        novos.append((b.em, devido))
    return saida


def _opcao(conv: Conversa, plataforma: str) -> list[Candidato]:
    saida = []
    menus = _envios(conv, {TIPO_MENU}, plataforma)
    for b in (m for m in conv.msgs if m.do_comprador and m.digito):
        codigo = f"{plataforma}_opcao_{b.digito}"
        if codigo not in conv.ativas or b.visto_em < conv.desde:
            continue
        # Um "2" solto pode ser "quero 2": sem menu nenhum antes, nada.
        if not _opcao_vale(conv, plataforma, b):
            continue
        aut = CATALOGO[codigo]
        regra = conv.ativas[codigo]
        saida.append(_cand(aut, conv, b, b.em + _atraso(regra, aut)))
    del menus
    return saida


def _loja_falou_por_ultimo(msgs: Iterable[Msg], ate: datetime) -> bool:
    """A última fala (comprador ou loja; o sistema não conta) até `ate` é da loja?

    O "aguarde" do TikTok (`so_se_comprador_por_ultimo`), medido: o Duoke manda
    10 min depois da 1ª mensagem do turno só se a ÚLTIMA fala ainda é do
    comprador — o "já segue" (que sai pela conta de atendimento 1 min depois da
    1ª mensagem) conta como fala da loja; se o comprador escreve depois dele, o
    "aguarde" sai do mesmo jeito, no mesmo horário.
    """
    falas = [
        m
        for m in msgs
        if m.em <= ate
        and (m.do_comprador or (m.autor == AUTOR_LOJA and m.status != MSG_FALHOU))
        and m.tipo_auto != TIPO_AGUARDE
    ]
    return bool(falas) and not max(falas, key=lambda m: m.em).do_comprador


def _aguarde(conv: Conversa, aut: Automacao, regra: Any) -> list[Candidato]:
    """M = 1ª mensagem do comprador depois de max(última pessoa, último "aguarde")."""
    intervalo = timedelta(hours=float(_cond(regra, aut, "intervalo_h", 4)))
    envios = _envios(conv, {TIPO_AGUARDE}, aut.plataforma)
    pessoas = [m.em for m in conv.msgs if m.pessoa_da_loja]
    compradores = [m for m in conv.msgs if m.do_comprador]
    saida = []
    for b in compradores:
        refs = [t for t in pessoas if t < b.em] + [t for t in envios if t < b.em]
        ref = max(refs) if refs else None
        primeira = next((m for m in compradores if ref is None or m.em > ref), None)
        if primeira is not b or b.visto_em < conv.desde:
            continue
        devido = b.em + _atraso(regra, aut)
        ultimos = [t for t in envios if t < b.em]
        if ultimos:
            devido = max(devido, ultimos[-1] + intervalo)
        saida.append(_cand(aut, conv, b, devido))
        envios = sorted([*envios, devido])
    return saida


def _convite(conv: Conversa, aut: Automacao, regra: Any) -> list[Candidato]:
    envios = _envios(conv, {TIPO_CONVITE}, aut.plataforma)
    compradores = [m for m in conv.msgs if m.do_comprador]
    if aut.plataforma == "tiktok":
        # Uma vez por conversa, na 1ª mensagem do comprador.
        if not compradores or envios and envios[0] < compradores[0].em:
            return []
        b = compradores[0]
        if b.visto_em < conv.desde:
            return []
        return [_cand(aut, conv, b, b.em + _atraso(regra, aut), chave=f"conversa:{conv.id}")]
    # Shopee: a pergunta pronta do chat (sem texto) também abre o convite.
    compradores = sorted(
        [m for m in conv.msgs if m.do_comprador or m.interacao], key=lambda m: (m.em, str(m.id))
    )
    for b in compradores:
        if any(t < b.em for t in envios):
            return []
        if b.visto_em < conv.desde:
            continue
        chave = f"comprador:{conv.comprador_id}" if conv.comprador_id else f"conversa:{conv.id}"
        return [_cand(aut, conv, b, b.em + _atraso(regra, aut), chave=chave)]
    return []


# A 1ª do Duoke sai 2 h depois do gatilho (medido: 119,8 a 120,0 min); a folga
# cobre a mensagem que ele respondeu.
_FOLGA_DA_1A = timedelta(minutes=5)


# A 2ª nossa que fecha o ciclo é a que JÁ saiu (revisão de 06/10, §16.1):
# - a agendada não: a decisão dela ainda pode pular (teto, atrasado, regra
#   desligada, canal com erro) e o cartão que chegou nesse meio-tempo abriria
#   uma 1ª sem a 2ª no meio. Não se perde o cartão: a descoberta relê os
#   últimos 40 min (`LOOKBACK_MENSAGENS`), e a rodada seguinte, com a 2ª já
#   decidida, vê o cartão de novo;
# - a simulada só fecha o ciclo de uma 1ª também simulada (o modo seco: é o
#   que o comprador teria visto). Com a 2 h em `enviar` e a 26 h em `simular`,
#   o comprador recebeu a 1ª e não recebeu a 2ª: o ciclo segue nos 7 dias.
_SAIU_DE_VERDADE = (ESTADO_ENVIANDO, ESTADO_ENVIADO, ESTADO_REVISAR)


def _fim_do_ciclo_nosso(primeira: Linha, seguinte: Linha | None) -> datetime | None:
    """Quando saiu a 2ª da nossa linha da 1ª (None = ainda não saiu, ou não vai sair)."""
    if seguinte is None:
        return None
    if seguinte.estado in _SAIU_DE_VERDADE:
        return seguinte.devido_em
    if seguinte.estado == ESTADO_SIMULADO and primeira.estado == ESTADO_SIMULADO:
        return seguinte.devido_em
    return None


def _ciclos_da_duvida(
    conv: Conversa, aut: Automacao, ciclo: timedelta, *, antes_da_1a: timedelta = timedelta(0)
) -> list[tuple[datetime, datetime | None]]:
    """Os ciclos do "ficou alguma dúvida" já abertos na conversa: (começo, fim).

    O começo: a 1ª do Duoke (a hora dela, menos `antes_da_1a` — com o fim do
    ciclo na 26 h, o gatilho que o Duoke respondeu 2 h depois também é dele,
    senão abriria um ciclo de 7 dias por conta própria) e as nossas linhas da
    1ª em qualquer estado (até a pulada: o ciclo conta da 1ª mensagem). O fim:
    quando saiu a 2ª (26 h / 24 h) DAQUELE ciclo — a do Duoke (a primeira
    depois da 1ª dele, dentro do ciclo) ou, nas nossas, a linha seguinte com a
    mesma chave que JÁ saiu (`_fim_do_ciclo_nosso`). Sem a 2ª (a 1ª pulada, a
    2ª pulada, a 2ª ainda agendada), o fim é None: vale o ciclo inteiro. No
    modo seco a mensagem do Duoke sai do estado (o corte) e fica a linha "só
    Duoke" que o comparador grava no lugar dela (`evento_em` = a hora da
    mensagem): ela conta como a do Duoke, a 1ª e a 2ª.
    """
    loja = [m for m in conv.msgs if not m.do_comprador]
    so_duoke = [
        linha
        for linha in conv.registro
        if linha.estado == ESTADO_SO_DUOKE and linha.evento_em is not None
    ]
    primeiras = [m.em for m in loja if m.tipo_auto == aut.tipo]
    primeiras += [x.evento_em for x in so_duoke if x.automacao == aut.codigo]
    segundas = sorted(
        [m.em for m in loja if m.tipo_auto == TIPO_DUVIDA_2]
        + [x.evento_em for x in so_duoke if aut.seguinte and x.automacao == aut.seguinte]
    )
    saida: list[tuple[datetime, datetime | None]] = [
        (t - antes_da_1a, next((x for x in segundas if t < x <= t + ciclo), None))
        for t in primeiras
    ]
    seguintes = {
        linha.chave: linha
        for linha in conv.registro
        if aut.seguinte and linha.automacao == aut.seguinte
    }
    saida += [
        (linha.evento_em, _fim_do_ciclo_nosso(linha, seguintes.get(linha.chave)))
        for linha in conv.registro
        if linha.automacao == aut.codigo
        and linha.evento_em is not None
        and linha.estado != ESTADO_SO_DUOKE
    ]
    return sorted(saida, key=lambda c: c[0])


def _no_ciclo(
    b: Msg,
    inicio: datetime,
    fim: datetime | None,
    ciclo: timedelta,
    *,
    recomeca_no_cartao: bool,
) -> bool:
    """A mensagem do comprador `b` cai no ciclo aberto em `inicio`?

    Medido no Duoke (Shopee, 30 dias até 06/10): depois que a 2ª (26 h) sai, o
    próximo CARTÃO de produto do comprador abre outro ciclo — 43 de 43 com o
    cartão (de 22 min a ~6 dias depois), 0 de 85 só com texto. Texto solto
    continua no ciclo de `ciclo_dias`.
    """
    if not b.em - ciclo <= inicio <= b.em:
        return False
    fechou = fim is not None and fim <= b.em
    return not (recomeca_no_cartao and fechou and b.cartao == "produto")


def _duvida(conv: Conversa, aut: Automacao, regra: Any) -> list[Candidato]:
    ciclo = timedelta(days=float(_cond(regra, aut, "ciclo_dias", 7)))
    recomeca = bool(_cond(regra, aut, "recomeca_no_cartao_depois_da_segunda", False))
    antes = _atraso(regra, aut) + _FOLGA_DA_1A if recomeca else timedelta(0)
    ciclos = _ciclos_da_duvida(conv, aut, ciclo, antes_da_1a=antes)
    compradores = [m for m in conv.msgs if m.do_comprador]
    saida: list[Candidato] = []
    for i, b in enumerate(compradores):
        if any(
            _no_ciclo(b, inicio, fim, ciclo, recomeca_no_cartao=recomeca) for inicio, fim in ciclos
        ):
            continue
        ciclos.append((b.em, None))
        if aut.plataforma == "tiktok":
            # Conta da ÚLTIMA mensagem do ciclo: a linha agendada anda junto.
            fim_ciclo = b.em + ciclo
            ultima = [m for m in compradores[i:] if m.em < fim_ciclo][-1]
            if ultima.visto_em < conv.desde:
                continue
            saida.append(
                _cand(
                    aut,
                    conv,
                    ultima,
                    ultima.em + _atraso(regra, aut),
                    chave=f"conversa:{conv.id}:ciclo:{b.id}",
                    atualizar=True,
                )
            )
            continue
        if b.visto_em < conv.desde:
            continue
        saida.append(_cand(aut, conv, b, b.em + _atraso(regra, aut)))
    return saida


def gatilhos_da_conversa(conv: Conversa) -> list[Candidato]:
    """Os candidatos que as mensagens novas da conversa disparam. PURA.

    Idempotente: rodar de novo com a mesma conversa dá as mesmas chaves (o
    `ON CONFLICT DO NOTHING` descarta). Só nascem candidatos de mensagens
    vistas a partir de `conv.desde` (a regra ligada e o motor rodando).
    """
    conv.msgs.sort(key=lambda m: (m.em, str(m.id)))
    saida: list[Candidato] = []
    for codigo, regra in conv.ativas.items():
        aut = CATALOGO.get(codigo)
        if aut is None or aut.plataforma != conv.plataforma or aut.canal != conv.canal:
            continue
        if aut.tipo == TIPO_MENU:
            saida += _menu(conv, aut, regra)
        elif aut.tipo == TIPO_AGUARDE:
            saida += _aguarde(conv, aut, regra)
        elif aut.tipo == TIPO_CONVITE:
            saida += _convite(conv, aut, regra)
        elif aut.tipo == TIPO_DUVIDA_1:
            saida += _duvida(conv, aut, regra)
    if any(CATALOGO[c].tipo == TIPO_OPCAO for c in conv.ativas if c in CATALOGO):
        saida += _opcao(conv, conv.plataforma)
    return saida


# ── Fatos da conversa para a decisão (PURO) ───────────────────────────────


def fatos_da_conversa(
    aut: Automacao,
    *,
    msgs: list[Msg],
    registro: list[Linha],
    chave: str,
    evento_em: datetime,
    agora: datetime,
    regra: Any,
    gatilho_id: Any = None,
    cortes: dict[str, datetime] | None = None,
) -> dict:
    """O que a linha de conversa precisa saber da própria conversa. PURA.

    `cortes` (`cortes_do_modo_seco`): o estado do robô (sessão, intervalo,
    opção já respondida) é medido sem as mensagens do Duoke que o DaVinci
    está simulando — o `duoke_depois` (o "Duoke ainda ligado?" do modo
    enviar) continua vendo todas.
    """
    evento_em = _utc(evento_em)
    agora = _utc(agora)
    estado = sem_o_duoke_substituido(
        msgs, plataforma=aut.plataforma, canal=aut.canal, cortes=cortes
    )
    pessoas = [m.em for m in msgs if m.pessoa_da_loja]
    outras = [linha for linha in registro if linha.chave != chave]
    fatos: dict = {
        "pessoa_respondeu": any(t >= evento_em for t in pessoas),
        "loja_respondeu": False,
        "pessoa_respondeu_24h": any(t >= agora - timedelta(hours=24) for t in pessoas),
        "tem_cartao_produto": any(m.do_comprador and m.cartao == "produto" for m in msgs),
        # Cartão de pedido na conversa (do comprador ou o da campanha do pedido).
        "tem_cartao_pedido": any(
            m.cartao == "pedido" or (not m.do_comprador and m.pedido) for m in msgs
        ),
        "ja_mandado": False,
        "opcao_ja_respondida": False,
        "duoke_depois": [],
    }
    conv = Conversa(
        id=None,
        plataforma=aut.plataforma,
        canal=aut.canal,
        comprador_id=None,
        msgs=estado,
        registro=outras,
        ativas={},
        desde=evento_em,
    )
    if aut.tipo == TIPO_MENU:
        sessao = timedelta(hours=float(_cond(regra, aut, "sessao_h", 12)))
        fatos["ja_mandado"] = _sessao_do_robo(conv, aut.plataforma, evento_em, sessao, chave=chave)
    elif aut.tipo == TIPO_AGUARDE:
        intervalo = timedelta(hours=float(_cond(regra, aut, "intervalo_h", 4)))
        envios = _envios(conv, {TIPO_AGUARDE}, aut.plataforma)
        nossos = _envios(conv, {TIPO_AGUARDE}, aut.plataforma, do_duoke=False)
        fatos["ja_mandado"] = any(evento_em <= t < agora for t in nossos) or any(
            agora - intervalo < t < evento_em for t in envios
        )
        if _cond(regra, aut, "so_se_comprador_por_ultimo", False):
            # A fala da loja é a que o comprador viu (o "já segue" do Duoke conta).
            fatos["loja_respondeu"] = _loja_falou_por_ultimo(msgs, agora)
    elif aut.tipo == TIPO_OPCAO:
        menu_em = _menu_antes(conv, aut.plataforma, evento_em)
        if menu_em is not None:
            respondidas = [
                m.em
                for m in estado
                if not m.do_comprador
                and m.tipo_auto == TIPO_OPCAO
                and m.opcao_auto == aut.opcao
                and menu_em <= m.em < evento_em
            ]
            respondidas += [
                linha.devido_em
                for linha in outras
                if linha.automacao == aut.codigo
                and linha.estado in ESTADOS_QUE_SAEM
                and menu_em <= linha.devido_em < evento_em + timedelta(minutes=1)
            ]
            fatos["opcao_ja_respondida"] = bool(respondidas)
    elif aut.tipo == TIPO_CONVITE:
        fatos["ja_mandado"] = any(
            not m.do_comprador and m.tipo_auto == TIPO_CONVITE and m.em < evento_em for m in msgs
        )
    # O Duoke mandou o mesmo DEPOIS do gatilho (só conta no modo enviar).
    fatos["duoke_depois"] = [
        m.em
        for m in msgs
        if m.tipo_duoke == aut.tipo
        and (aut.opcao is None or m.opcao_duoke == aut.opcao)
        and m.em >= evento_em
    ]
    return fatos


# ── A decisão (PURA) ──────────────────────────────────────────────────────

_ETIQUETAS_RECLAMACAO = (ETIQUETA_RECLAMACAO, ETIQUETA_DEVOLUCAO, ETIQUETA_AG_CANCELAMENTO)
_ETIQUETAS_DISPUTA = (ETIQUETA_RECLAMACAO, ETIQUETA_DEVOLUCAO)


def decidir(aut: Automacao, f: dict, regra: Any = None) -> str | None:
    """O motivo para NÃO mandar (código de `MOTIVOS`), ou None = manda. PURA.

    `f` é o dicionário de fatos que o motor lê do banco (chaves ausentes =
    falso). A ordem é a da explicação na tela: primeiro o que é da loja e da
    conversa, depois as exclusões das campanhas, por fim o que é desta
    automação.
    """
    if aut.travada or not (getattr(regra, "partes", None) or aut.partes):
        return "sem_texto"
    if f.get("canal_sem_acesso"):
        return "loja_sem_acesso"
    if (
        f.get("canal_auto")
        and aut.alvo != ALVO_AVALIACAO
        and not (aut.tipo in TIPOS_NAO_PAGO_AO_VIVO and _cond(regra, aut, "com_ia_no_automatico"))
        # A virada do agente (13/11/2026): as de evento que ficam saem no automático.
        and not (f.get("eventos_no_auto") and aut.tipo in TIPOS_SEGUEM_NO_AUTOMATICO)
    ):
        # A avaliação na loja com a IA no automático é só o CHAT dela
        # (`chat_segurado_pela_ia`, abaixo): a pública não passa pela IA. O brinde
        # (05/11/2026) tem a condição ligada: sai também nessas lojas.
        return "ia_no_automatico"
    if f.get("conversa_bloqueada"):
        return "conversa_bloqueada"
    if aut.plataforma == "ml":
        if f.get("via_agente"):
            return "via_agente"
        if f.get("reclamacao_ml"):
            return "reclamacao_aberta"
    campanha = aut.tipo in _TIPOS_CAMPANHA
    if campanha:
        if f.get("pedido_cancelado"):
            return "pedido_cancelado"
        # Entregue e pós-conclusão: QUALQUER devolução/reembolso do pedido,
        # aberta ou encerrada (medido: o Duoke não manda para quem devolveu).
        if f.get("devolucao_qualquer") and aut.tipo in (TIPO_ENTREGUE, TIPO_POS):
            return "devolucao"
        if f.get("devolucao_aberta"):
            return "devolucao"
        if f.get("reclamacao_aberta"):
            return "reclamacao_aberta"
        if f.get("etiqueta") in _ETIQUETAS_RECLAMACAO:
            return "devolucao" if f.get("etiqueta") == ETIQUETA_DEVOLUCAO else "reclamacao_aberta"
    if aut.tipo == TIPO_MENU:
        if f.get("ja_mandado"):
            return "ja_mandado"
        if (
            _cond(regra, aut, "pular_em_disputa_com_pessoa", True)
            and f.get("etiqueta") in _ETIQUETAS_DISPUTA
            and f.get("pessoa_respondeu_24h")
        ):
            return "disputa_com_pessoa"
    elif aut.tipo == TIPO_OPCAO:
        if f.get("pessoa_respondeu"):
            return "pessoa_respondeu"
        if f.get("opcao_ja_respondida"):
            return "opcao_ja_respondida"
    elif aut.tipo == TIPO_AGUARDE:
        if f.get("pessoa_respondeu"):
            return "pessoa_respondeu"
        if f.get("loja_respondeu"):
            return "loja_respondeu"
        if f.get("ja_mandado"):
            return "ja_mandado"
    elif aut.tipo == TIPO_CONVITE:
        if f.get("ja_recebeu") or f.get("ja_mandado"):
            return "ja_recebeu"
        if aut.plataforma == "tiktok" and f.get("nao_e_primeira"):
            return "nao_e_primeira"
    elif aut.tipo in (TIPO_DUVIDA_1, TIPO_DUVIDA_2):
        if _cond(regra, aut, "so_quem_nunca_comprou", True) and (
            f.get("ja_comprou") or f.get("tem_cartao_pedido")
        ):
            return "ja_comprou"
        if _cond(regra, aut, "nao_se_pessoa_respondeu", False) and f.get("pessoa_respondeu"):
            return "pessoa_respondeu"
        if (
            aut.tipo == TIPO_DUVIDA_1
            and _cond(regra, aut, "so_com_cartao_de_produto", False)
            and not f.get("tem_cartao_produto")
        ):
            return "sem_cartao_produto"
    elif aut.tipo == TIPO_ENTREGUE:
        status = f.get("status_pedido")
        if status == "COMPLETED":
            return "ja_concluido"
        if status != "TO_CONFIRM_RECEIVE":
            return "status_mudou"
    elif aut.tipo == TIPO_POS:
        if _cond(regra, aut, "so_sem_avaliacao", True) and f.get("avaliou"):
            return "avaliou"
        # Medido (simulação de 05/10): sem conversa com o comprador, o Duoke não
        # manda o pós (5 de 5). A amostra é pequena: conferir no painel (§10).
        if _cond(regra, aut, "so_com_conversa", False) and not f.get("tem_conversa"):
            return "sem_conversa"
        if f.get("status_pedido") != "COMPLETED":
            return "status_mudou"
    elif aut.tipo == TIPO_NAO_PAGO:
        # O Duoke manda 30 min depois da criação se o pedido AINDA não foi pago;
        # o DaVinci vê o não pago de hora em hora, e na hora de decidir confere
        # de novo (o Bling só recebe pedido pago).
        if f.get("pedido_pago"):
            return "pedido_pago"
        if f.get("status_pedido") not in (None, "UNPAID"):
            return "status_mudou"
        if f.get("total_pedido") is None:
            return "sem_valor"
        if f.get("valor_cupom") is None:
            return "abaixo_do_minimo"
        # Um por comprador em 24 h (`UM_POR_COMPRADOR_H`, medido no Duoke).
        if f.get("ja_recebeu"):
            return "ja_recebeu"
    elif aut.tipo in TIPOS_NAO_PAGO_AO_VIVO:
        # 05/11/2026: o status precisa ser UNPAID (o índice que sumiu não é "não
        # pago"). O índice pode estar velho às 3 h: no modo enviar, o motor ainda
        # confere na plataforma (`automacoes._status_ao_vivo`). O cancelado já saiu acima.
        if f.get("pedido_pago"):
            return "pedido_pago"
        if f.get("status_pedido") != "UNPAID":
            return "status_mudou"
        if aut.tipo == TIPO_NAO_PAGO_BRINDE and f.get("brinde") not in BRINDE_SKU:
            return "sem_brinde"
        if f.get("ja_recebeu"):
            return "ja_recebeu"
    elif aut.tipo in (TIPO_AVALIACAO_BOA, TIPO_AVALIACAO_RUIM):
        if f.get("estrelas_mudaram"):
            return "estrelas_mudaram"
        # A avaliação já respondida por PESSOA (a resposta não é a do Duoke).
        if f.get("pessoa_respondeu"):
            return "pessoa_respondeu"
        # Nunca duas vezes para a mesma avaliação (29/10/2026): a outra faixa
        # já saiu (ou sairia) para ela e o comprador mudou a nota depois.
        if f.get("avaliacao_ja_atendida"):
            return "avaliacao_ja_atendida"
        if aut.tipo == TIPO_AVALIACAO_BOA and f.get("queixa_no_comentario"):
            return "queixa_no_comentario"
        valem = partes_da_regra(aut, getattr(regra, "partes", None))
        # O chat que não pode sair (sem conversa, fora da janela, com pessoa, a
        # IA no automático): ainda manda a pública (a 4–5★ e, desde 29/10/2026,
        # a 1–3★); a regra sem pública não manda nada.
        sem_chat = f.get("sem_chat") or chat_segurado_pela_ia(aut, f, regra)
        # A pública que uma PESSOA já deu (1–3★ em enviar, `publica_de_pessoa`)
        # segura só a nossa pública: a pergunta ainda vai, se puder sair.
        if f.get("publica_de_pessoa") and (sem_chat or not tem_chat(valem)):
            return "pessoa_respondeu"
        if sem_chat and not tem_resposta_publica(valem):
            return sem_chat
    if aut.plataforma == "shopee" and f.get("janela_shopee_ok") is False:
        return "fora_da_janela_shopee"
    return None


_TIPOS_CAMPANHA = (
    TIPO_CONVITE,
    TIPO_DUVIDA_1,
    TIPO_DUVIDA_2,
    TIPO_PEDIDO_RECEBIDO,
    TIPO_ENTREGUE,
    TIPO_POS,
    TIPO_NAO_PAGO,
    TIPO_NAO_PAGO_BRINDE,
    TIPO_NAO_PAGO_LEMBRETE,
)


def divergencia_do_motivo(motivo: str | None, aut: Automacao | None = None) -> str | None:
    """O `pulado` que é diferença combinada (fora da %), não decisão da regra.

    A campanha que o DaVinci NÃO manda para quem está em reclamação ou devolução
    (`exclusao_disputa`) é de propósito: o Duoke manda (a simulação de 05/10
    mostrou o convite, a dúvida e o pedido recebido indo para essas conversas).
    """
    if (
        aut is not None
        and aut.tipo in _TIPOS_CAMPANHA
        and motivo in ("reclamacao_aberta", "devolucao")
    ):
        return "exclusao_disputa"
    return {
        "queixa_no_comentario": "queixa_no_comentario",
        "atrasado": "motor_atrasado",
        "teto_dia": "teto_dia",
        "teto_comprador": "teto_comprador",
        "disputa_com_pessoa": "disputa_com_pessoa",
        "regra_desligada": "regra_desligada",
    }.get(motivo or "")
