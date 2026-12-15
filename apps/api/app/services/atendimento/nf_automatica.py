"""A NF pelo agente, SOZINHA, nas lojas no automático (28/10/2026).

O Eduardo, ao ver o anexo da NF pela tela: "liga sim fechou so para lojas
automaticas ele consegue enviar por ele mesmo a nf na conversa". As condições
aprovadas, TODAS juntas (qualquer uma que falte → fica com a pessoa, com o
"Anexar a NF" do cartão da sugestão, como antes):

1. Qualquer canal em modo `auto` com o agente ligado — sem lista de lojas
   (complemento do Eduardo: "se eu ativar outra loja ela já deve poder enviar
   a nf automaticamente também") —, nas caixas que recebem o anexo (`CAIXAS`:
   chat da Shopee e do TikTok como imagem, pós-venda do ML como PDF; Magalu fora
   até ter envio de anexo, e a Amazon — que tem, pela pessoa — fora: desde 15/12/2026 o
   texto do agente sai sozinho nela, mas o arquivo da NF continua com a pessoa, porque ela
   não está nas `CAIXAS`) e com o assunto `nota_fiscal` MARCADO
   na loja, como todo assunto do automático (`auto_categorias` e
   `auto_agente` do canal — é o que marcar ao ligar uma loja nova).
2. O cliente pediu a NF de forma CLARA (`pedido_claro`): verbo de pedido ou
   "não veio a nota", sem CNPJ/XML/correção/reemissão, sem outro assunto no
   turno (o rascunho do agente só com a NF: `elegivel`). Ambíguo → pessoa.
3. A nota CERTA (`conferir_nf`): a cheia, autorizada, de saída normal, do
   pedido DESTA conversa (o `numeroloja` do Bling É o pedido da conversa), o
   pedido é DESTE comprador — conferido AO VIVO na plataforma na hora do envio
   (`pedido_na_plataforma`: Shopee `buyer_user_id`, TikTok `user_id` = o
   comprador do chat; no ML a conversa pós-venda É a do pacote do pedido) e,
   na Shopee, também no índice de pedidos —, o destinatário da NF é o do
   pedido (CPF/CNPJ) e a chave bate com o número, o emitente e o XML. LGPD: a
   DANFE tem nome, endereço e CPF — nunca a nota de outro cliente.
4. Pedido cancelado, carrinho com vários pedidos, só a NF de embalagem (a
   cheia sai no lote da noite) e comprador com MAIS DE UM pedido (na loja, pelo
   índice da Shopee, ou nos cartões de pedido da conversa: qual NF ele quer?)
   → pessoa, a não ser que o turno defina o pedido (a revisão de 04/11, abaixo).
5. As travas do envio sozinho: o automático ligado, o modo `auto`, o agente
   ligado no canal, a conversa aguardando (não pausada, atribuída, fechada,
   bloqueada, sem reclamação), a pausa humana de 30 min, a triagem da Caixa
   Humano (só a ação "Enviar o arquivo da NF" é liberada — qualquer outro
   motivo segura) e, no envio, a trava da conversa e o gatilho ainda sem
   resposta (`enviar.enviar_nf_automatica`). O verificador semântico NÃO
   roda aqui: ele confere o TEXTO que o modelo escreveu, e o que sai é a frase
   fixa `LEGENDA` com o documento que o CÓDIGO escolheu — as conferências
   acima fazem o papel dele, todas determinísticas.
6. Na Shopee e no TikTok a NF vai como IMAGEM da DANFE (o chat não aceita
   arquivo) e, depois, a frase `LEGENDA`; no pós-venda do ML, o PDF junto da
   frase (o ML manda o anexo dentro de uma mensagem com texto).

NUNCA DUAS VEZES na mesma conversa: a mensagem leva `payload.nf.chave`; antes
de sair (e de novo sob a trava da conversa) qualquer mensagem da conversa com
a mesma chave ou a mesma imagem (a DANFE é determinística: o mesmo XML dá os
mesmos bytes, inclusive a mandada pela pessoa no botão "NF") segura.

Chave geral: `ATENDIMENTO_NF_AUTOMATICA` (padrão ligado; desligada, tudo fica
com a pessoa). Só ids e códigos no log, nunca dado do cliente.

REVISÃO DE 29/10/2026 (os casos reais de 28/10 nas lojas no automático):

- O pedido claro (item 2) aceita o DOCUMENTO que faltou na caixa — "Não veio
  nota fiscal..nem recibo nada documento" (Barbosa e5fe56d4, `nf:pedido_nao_
  claro`): o "mas" de "o pedido chegou mas não veio a nota fiscal" passa, e
  "nem", "nada", "nenhum", "ou" e "também" só GRUDADOS no papel ("nem recibo",
  "nada documento", "nota fiscal nenhuma", "ou recibo", "também a nota":
  `_GRUDADO_NO_PAPEL`). O PRODUTO que não veio continua com a pessoa: o
  conectivo solto sobra na lista ("nem chegou", "nada do produto", "o produto
  também não", "a nota ou o produto"), a regra explícita do `_NAO_E_SO_A_NF`
  ("não veio nada", "não chegou o pedido", "o pacote não chegou" — antes "não
  recebi o pedido, cadê a nota" passava pela lista) e o trecho com "não" sem
  o documento nele ("ainda não chegou, preciso da nota", "não veio a nota, o
  produto não", `_NAO_VEIO`).
- Segunda revisão de segurança de 29/10 (frases escritas à mão que a lista
  deixava passar): o recibo/documento/comprovante SÓ grudado no "nem/nada/
  ou" ("vou mandar o documento pra nota" é a NF com outro documento → pessoa);
  o "mas" só antes do "não" ou do "na caixa" ("chegou mas não veio a nota";
  "mas e o pedido?", "mas a nota não é minha", "mas do pedido certo"
  sobram); cada FALA é um trecho ("Não veio a nota || O produto não"), e o
  pedido sem vírgula também ("ainda não chegou preciso da nota"); e no
  `_NAO_E_SO_A_NF` o produto depois do "e" ("não veio a nota e o produto"),
  o produto pedido ("quero meu produto e a nota", "cadê o pedido"), o
  produto com "não" ("o produto não estava na caixa" — "a caixa não tinha a
  nota" continua pedido da NF), a nota que "não é" a dele, o "pedido/nota
  certo", o "não quero" e outra nota ("a segunda nota", "a nota de um
  produto", "e também a nota do pedido"). Medido nos turnos reais de 60 dias
  (até 29/10, 708 turnos e 424 parciais que citam a nota): passam 26 turnos e
  10 parciais (antes 27 e 10) — o que deixou de passar é "eu queria a nota
  fiscal || não veio".
- O "2" do menu (`pedido_pelo_menu`) olha também o que o cliente escreveu
  ANTES do menu na mesma rajada (o menu sai logo depois da primeira fala:
  "recebi a nota de outra pessoa" → menu → "2" passava): só cortesia, o "2"
  de um menu anterior ou o próprio pedido claro da NF. É a régua do pedido
  claro, e custa: nos 60 dias, dos 155 "2" do menu passam 24 (nas lojas no
  automático, 46 → 13). A régua frouxa (a nota nomeada e sem as travas do
  `_NAO_E_SO_A_NF`) ficaria com 93, mas deixava passar pergunta de pré-venda
  e outro assunto antes do menu ("faz envio para … e faz a nota?", "é
  original? não veio a nota", "conversar com vendedor") — fica com a pessoa.
- A CHAVE DE ACESSO da nota é pedido da NF (Barbosa 75fd5e5d, 17:03: "pode
  mandar a chave de acesso para eu emitir a nota fiscal"): a DANFE traz a
  chave impressa e no código de barras. Só a expressão inteira, sem
  complemento ou "da nota", e com a nota nomeada no turno — a "chave"
  sozinha (a que não veio na caixa) e a "chave de acesso do produto/do
  aplicativo" sobram; "para eu emitir/imprimir/baixar/consultar" é o que o
  cliente faz com ela e não sobra. Medido nos turnos reais de 30 dias (até
  29/10, 371 turnos e 743 falas parciais que citam a nota): passam 11 turnos
  e 26 parciais (antes 9 e 23), os 5 a mais são pedidos simples da NF e
  nenhum que passava deixou de passar.
- A NF que ainda não está no sistema (`nf_nao_chegou`, `nf_so_embalagem`)
  continua com a pessoa: o texto padrão da equipe promete "enviaremos a nota
  em até 1 dia útil" (o validador barra prazo vindo da IA) e cumprir a
  promessa pede um caminho novo — mandar a NF na conversa já respondida e
  devolver à Caixa Humano depois do prazo. Medido em produção (30 dias até
  29/10): dos 67 pedidos claros da NF (56 pelo "2" do menu), 28 já tinham a
  cheia no DaVinci, 23 nunca a receberam no `nf_nota` (só a de embalagem, ou
  pedido de antes do coletor — entregues) e só 3, em lojas fora do automático,
  eram o "ainda não emitida" normal; depois do texto padrão a equipe manda
  anexo em 60% (39% em 1 dia). Prometer seria atrasar a pessoa em 1 dia útil
  sem cumprir: fica com a pessoa. O caso Vita 95704e8d
  (`nf:checagens`) é outro: o agente deu confiança baixa porque o pedido é de
  07/08 (Entregue) e não tem NF nenhuma no `nf_nota` (o coletor sobe desde
  19/08) — entregue e sem NF é anormal: pessoa.

REVISÃO DE 30/10/2026 (o Eduardo: "faça esse ajuste para termos mais entregas de
NF automaticamente quando é requisitado"; em 29/10 ficaram sem resposta, como
`nf:pedido_nao_claro`, o Barbosa e12c7799 "a notafiscal?" e o Vita 95704e8d "O
meu celular não veio com nota fiscal"):

- O pedido claro lê a GRAFIA do documento ("notafiscal", "nota fical", "danfe",
  "cupom fiscal", "nf-e": `_grafia`), o documento SOZINHO no turno ("nota
  fiscal", "a nf do pedido?"), a AUSÊNCIA dita de outro jeito ("não veio com a
  nota", "veio/chegou sem nota", "faltou a nota"), o APARELHO como o produto
  (com as mesmas travas: "não veio o celular", "o celular não chegou, manda a
  nota" e o acessório — "não veio o carregador nem a nota" — ficam com a
  pessoa), o "como faço para receber a nota", a cortesia que segurava ("por
  gentileza", "muito obrigado", "fico no aguardo") e o "que/só/mesmo".
- O "2" que escolheu "Nota fiscal" no menu sai das falas do turno
  (`textos_do_turno`): o pedido escrito junto passa; o resto do turno, inclusive
  o que veio antes do menu, continua na mesma régua.
- Revisão da revisão (comparado com o código no ar, a régua de 29/10 do que vem
  antes do "2" fazia sair MENOS NF: "veio tudo certinho, muito obrigada! || 2",
  "[Figurinha] || 2", "Conversar com vendedor || 2 || o meu celular não veio com
  nota fiscal" — o próprio Vita 95704e8d): a figurinha e o botão "Conversar com
  vendedor" do FAQ da Shopee não contam como fala (`_sem_fala`); o elogio do que
  chegou, sem "não" nem problema, vale como a cortesia antes do menu e entra na
  lista (`_so_elogio`); o cumprimento escrito de outro jeito ("oie", "opa, tudo
  joia?"), "enviar ela", "se puder", "junto com o produto/o mesmo" e "não
  acompanhou a nota". E o "que" que entrou na lista não abre o produto que não
  veio: o "que (ainda) não" só vale logo depois do documento ou com ele logo
  depois do verbo ("a nota do pedido que não chegou", "da compra que não
  recebi", "mesmo que ainda não chegou", "que o meu ainda não chegou" → pessoa)
  e o "só que" corta o trecho como o "mas".
- Medido nos turnos reais de 60 dias (até 30/10, todas as lojas; 378 turnos e
  759 parciais que citam o documento): passam 48 turnos e 107 parciais (a
  revisão de 29/10 sozinha: 18 e 34; o código no ar: 62 e 95, mas 53 e 71 deles
  só pelo "2" do menu sem olhar o que veio antes). Conversas em que a NF certa
  sairia (a cheia única, o CPF do pedido, o comprador conferido): 51, 21 nas
  lojas no automático (29/10: 21 e 10; no ar: 57 e 22). Das 54 conversas novas,
  34 têm a NF certa (16 no automático); lidas todas, nenhuma é outro assunto
  (1 pergunta de pré-venda sem pedido: não sai). As 17 conversas (5 no
  automático) em que o código no ar mandava e esta régua não são o "2" com texto
  antes que não é pedido claro: pré-venda ("vocês enviam a nota?", "acompanha
  nota?"), "é original?", e-mail, "aguardo a emissão", descrição na nota, várias
  compras, garantia da Apple e alguns pedidos com palavra fora da lista.
- Terceira revisão de 30/10 (três conferências independentes, cada furo reproduzido ponta a
  ponta): antes do "2", a pergunta de como receber a NF ("a nota fiscal vocês envia por
  aqui?", "onde está a nota fiscal?", `_pergunta_da_nf`) vale como o pedido; o "2" que responde
  a loja (o cliente escreveu entre o menu e a resposta, ou ela pediu número/escolha) e o
  "sim" à pergunta da loja antes do menu ficam com a pessoa; a foto, o vídeo ou o arquivo no
  turno também; "veio só a caixa", o "comprei" solto, "e o meu?", o trecho que é só o produto,
  "e do/desse/ainda do produto" e a chegada sozinha como elogio, idem.
- Medido nos 60 dias (até 30/10), só no ponto em que o rascunho sai de verdade (90 s de
  silêncio do cliente, o cron de 1 min) e pela hora da plataforma, lido mascarado envio por
  envio: o código no ar manda a NF em 45 conversas (16 nas lojas no automático) — 42 certas
  (15), 1 errada (o cabo que não veio, engolido) e 2 repetidas (a loja já tinha mandado a
  NF); esta régua manda em 45 (21) — 45 certas (21), nenhuma errada, nenhuma repetida.

REVISÃO DE 03/11/2026 (a análise de 31/10–02/11 nas lojas no automático; o Eduardo: "aplique
as correções"). Três pedidos reais da NF ficaram como `nf:pedido_nao_claro` e a pessoa mandou
a NF de 20 min a 26 h depois — Kia d800b008 ("não foi enviada a nota fiscal junto com o
produto … caso eu precise da assistência técnica da Apple. Nem que seja por aqui em PDF"),
Vita 0f89c1ea ("tô querendo vcs dêem pra mim a nota … vcs não enviaram ela nem na caixa nem
por chat") e Kia eec94b87 (a NF com o relógio que "chegou descarregado" e o "6" do menu — esse
continua com a pessoa: o comentário do produto e o pedido de atendente). O pedido claro lê:

- a ausência dita pelo ENVIO (`_NAO_ENVIARAM`): "não foi enviada/mandada a nota", "a nota não
  foi enviada", "não (me) enviaram/mandaram a nota" viram o "não veio" — com as MESMAS travas
  ("não foi enviado o produto", "não enviaram o pedido, manda a nota" → pessoa);
- o pedido no gerúndio ("tô/estou querendo a nota", "tô precisando da nf") e o "dêem";
- a "ela" que é a nota nomeada antes no turno, sem o produto no meio (`_ela_e_a_nota`: "vcs
  não enviaram ela" depois de "a nota"; "a nota e a caixa … não veio ela" fica);
- o MOTIVO e o FORMATO do pedido (`_MOTIVO_E_FORMATO`): "caso eu precise", "para a assistência
  (técnica) da Apple/autorizada", "porque/pois", "nem que seja por aqui", "pode ser em pdf",
  "nem na caixa nem por chat". A garantia continua segurando ("preciso da nota para acionar a
  garantia" → pessoa), como o defeito e a troca. Revisão da revisão: o lugar só COM a preposição
  ("nem a caixa", "nem caixa", "nem o pacote" é a caixa que também não veio → pessoa) e o
  "porque/pois" corta o trecho como a vírgula ("quero a nota porque não veio junto o produto",
  "preciso da nota pois não veio tudo" → pessoa);
- a cortesia de quem recebeu ("chegou", "já ligou", "assim que carregar vou avaliar").

Repassado nos turnos reais de 30 dias (até 03/11, todas as lojas, só leitura e mascarado), as
frases que ainda seguravam pedido simples também entram, com as mesmas travas: a escolha do menu
escrita com o zero ou o nome da opção ("Nota fiscal 02", "2 - nota fiscal"; o "2" na frente do
pedido escrito sai — `_so_o_2`, só depois do menu), "estou precisando dela", "me fornecer uma
NF", "caso eu precise da Apple em algum momento", "não deixe de mandar a nota", o "mais" no
lugar do "mas", o "depois", o "agradecido", a "encomenda" e o MacBook/iPad/iPhone/notebook/
tablet/mercadoria como o produto.

- Medido nos turnos reais de 30 dias (até 03/11; Shopee/TikTok chat e ML pós-venda; 401
  conversas que citam o documento ou mandaram "2"; o portão de texto no ponto em que o rascunho
  sai, 150 s depois da última fala): o código de 30/10 passa 92 turnos em 58 conversas; esta
  régua passa 111 turnos em 70 conversas (+12) e nenhum que passava deixou de passar (o mesmo
  depois da revisão da revisão). Lidas uma a uma, as 12 são pedido só da NF (nenhuma é outro
  assunto). Com as pistas reais do turno (`acao_pessoa.pistas_do_turno`), 10 das 12 passam
  também — 4 nas lojas no automático: Kia d800b008, Vita 0f89c1ea, Barbosa 991c233d e vortan
  b7f249ea; o vortan d5bab3f3 ("agradecido") e o Jlas 8963e116 ("muito obrigada!") ficam como
  `nf:outro_assunto` pela pista "agradecimento", antes do texto. A NF sai só onde a
  `conferir_nf` acha a cheia única do comprador: no Vita 0f89c1ea e no vortan b7f249ea a NF não
  está no `nf_nota` (continuam com a pessoa por isso, não pelo texto).

REVISÃO DE 04/11/2026 (as decisões D1 e D2 do Eduardo):

- D1, a cheia que não está no `nf_nota` é lida do Bling, só leitura (`nf_bling.py`): ela entra no
  `nf_nota` e passa pelas mesmas conferências da `conferir_nf`. A parcial não entra e não sai;
  falhou, fica com a pessoa como `nf:nf_nao_chegou`/`nf:nf_so_embalagem`. O pedido antes de
  08/2026, sem CPF no espelho, confere o destinatário com o CPF do pedido no Bling.
- D2, comprador com mais de um pedido recebe a NF "do pedido recém-feito ou do cartão enviado no
  turno" (`_pedido_definido_no_turno`, Mini 974d4398 e Vita 9be5a62b). O cartão: os de pedido do
  turno do cliente são todos do pedido da conversa, e a nota não é de depois de outro pedido mais
  novo do comprador (`_nota_depois_de_outro_pedido`: o coletor liga a NF pelo CPF, e ela pode ser
  a desse outro). O recém-feito (só a Shopee, que tem o índice): sem cartão de pedido nem de
  produto no turno, o pedido da conversa é o mais novo do comprador, feito há até
  `JANELA_RECEM_FEITO`, o anterior tem mais de `FOLGA_DO_ANTERIOR` e nem o turno nem o que o cliente
  disse desde esse pedido fala de pacote recebido (o que chegou é outro pedido). O resto segue com
  a pessoa como `nf:varios_pedidos_do_comprador`: cartão de outro pedido ou de produto no turno,
  dois pedidos próximos, data desconhecida. O dono do pedido continua conferido antes (o índice)
  e depois (ao vivo na plataforma). O carrinho (`nf:nf_varios_pedidos`) também: é UMA compra com
  várias NFs, e aqui não há o que escolher.
- O pedido claro lê o "prefiro/preferia a nota por aqui" (Vita 9be5a62b, depois de a loja dizer que
  a nota vai na caixa), o "queria pedir a nota", o "mas" antes do verbo do pedido ("entendi, mas
  prefiro a nota", "mas eu gostaria da nota fiscal") e o "entendi", com as mesmas travas ("prefiro
  não receber a nota", "prefiro o produto e a nota", "ainda não chegou prefiro a nota" → pessoa).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AtendimentoCanal,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoPedidoComprador,
    AtendimentoRascunho,
    BlingOrder,
    NfNota,
)
from app.services.atendimento import constantes, danfe, foco_devolucao, nf_bling, validador

logger = structlog.get_logger()

LEGENDA = "Segue a nota fiscal do seu pedido."
CATEGORIA = "nota_fiscal"
# As caixas que recebem o anexo (`foto.CAIXAS_COM_FOTO`, sem o Zap) e onde o
# comprador do pedido é conferido (`pedido_na_plataforma`).
CAIXAS = frozenset(
    {
        ("shopee", constantes.CANAL_CHAT),
        ("tiktok", constantes.CANAL_CHAT),
        ("ml", constantes.CANAL_POS_VENDA),
    }
)
# Pedidos do mesmo comprador na loja nesta janela: mais de um = qual NF? → pessoa.
JANELA_PEDIDOS = timedelta(days=60)
# D2 (04/11/2026): o pedido recém-feito define a NF só feito há até isto e com o anterior a mais
# que a folga (dois pedidos próximos: qual NF? → pessoa).
JANELA_RECEM_FEITO = timedelta(days=3)
FOLGA_DO_ANTERIOR = timedelta(days=7)
# O motivo que o agente grava no `sem_auto` para a ação da NF (o único aceito).
MOTIVO_SEM_AUTO_NF = (
    f"ação de pessoa: {constantes.rotulo_acao_pessoa(constantes.ACAO_ENVIAR_ARQUIVO_NF)}"
)


class NaoSai(Exception):  # noqa: N818 — nome do domínio
    """A NF não sai sozinha; `code` vai para o registro do automático (`nf:<code>`)."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


# ── O pedido claro (PURA) ─────────────────────────────────────────────────

# Revisão de 29/10 (Barbosa 75fd5e5d, "pode mandar a chave de acesso para eu emitir a nota
# fiscal"): a chave de acesso está na DANFE (impressa e no código de barras) — pedir a chave
# DA NOTA é pedir a NF. Só com a nota nomeada no turno (`_NOMEIA_A_NF`): "a chave de
# acesso" sozinha pode ser a do aplicativo/produto.
_DOC = r"(?:nota(?:\s+fiscal)?|nf-?e?|nfe|chave\s+de\s+acesso)"
_NOMEIA_A_NF = re.compile(r"\b(?:nota|notas|nf|nfe)\b")
# O que o cliente faz com a NF ("para eu emitir/imprimir/baixar/consultar"): não sobra. O
# "emitir" só com o "eu" ("manda a nota pra emitir" pode ser a loja emitir outra nota).
_O_CLIENTE_FAZ = re.compile(
    r"\b(?:para|pra)\s+(?:eu\s+emitir|(?:eu\s+)?(?:imprimir|baixar|consultar))\b"
    # Revisão de 30/10: "(e) preciso dela", "vou precisar dela" — a dela é a nota do turno ("a
    # nota dela", de outra pessoa, continua fora da lista).
    r"|\b(?:preciso|precisava|precisaria|vou\s+precisar)\s+dela\b"
    # Revisão de 03/11 (vortan b7f249ea, "Tem como você me enviar a nota fiscal desse produto ||
    # Eu estou precisando dela"): o gerúndio também.
    r"|\b(?:(?:to|tou|estou|estava)\s+)?precisando\s+dela\b"
    # Revisão da revisão de 30/10: "(favor me) enviar/mandar ela" — a "ela" é a nota do turno, só
    # logo depois do verbo do pedido — e o "se puder/se possível" da cortesia.
    r"|\b(?:manda|mande|mandar|mandem|envia|envie|enviar|enviem|passa|passe|passar|"
    r"encaminha|encaminhe|encaminhar|encaminhem)\s+ela\b"
    r"|\bse\s+(?:(?:vc|voce|vcs|voces)\s+)?(?:puder|puderem|possivel|for\s+possivel)\b"
    # Terceira revisão de 30/10: "(aguardo) o envio da nota fiscal" — o "envio" só grudado no
    # documento (o "envio do pedido" é a entrega).
    r"|\b(?:o\s+)?envio\s+da\s+(?=" + _DOC + r"\b)"
)
# Revisão de 30/10: "como faço para receber/ter acesso à nota fiscal?", "como consigo a nf?" —
# o que se responde é a NF. O "como" só nesta forma, grudado no documento ("como faço para
# trocar", "como consigo a nota no cnpj" seguem com a pessoa pelas outras réguas).
_COMO_RECEBO = re.compile(
    r"\bcomo\s+(?:eu\s+)?(?:faco|consigo|posso)\s+(?:(?:pra|para)\s+(?:eu\s+)?)?"
    r"(?:(?:ter\s+acesso|acessar|receber|pegar|conseguir|obter)\s+)?"
    r"(?=(?:(?:a|da|minha)\s+)?(?:nota|nf|nfe)\b)"
)
# O papel que faltou na caixa.
_PAPEL = r"(?:nota|notas|nf|nfe|recibo|recibos|documento|documentos|comprovante|comprovantes)"
# Revisão de segurança de 29/10: o que SÓ vale grudado no papel — o "nem/nada/nenhum/ou/
# também" ("nem recibo", "nada documento", "nenhuma nota", "nota fiscal nenhuma", "ou
# recibo", "também a nota") e a "chave de acesso" sem complemento ou "da nota" (a "chave"
# sozinha e a "chave de acesso do produto" sobram). Solto, o conectivo é o PRODUTO que não
# veio: "nem chegou", "nada do produto", "o produto também não", "a nota ou o produto".
_GRUDADO_NO_PAPEL = re.compile(
    r"\b(?:nem|nada|nenhum|nenhuma|ou|tambem)\s+(?:d[aeo]s?\s+)?(?:(?:o|a|os|as|um|uma)\s+)?"
    + _PAPEL
    + r"\b|\b"
    + _PAPEL
    + r"(?:\s+fiscal)?\s+nenhuma?\b"
    r"|\bchave\s+de\s+acesso\b(?:\s+d[aeo]\s+(?:nota|nf|nfe)\b)?(?!\s+(?:d[aeo]s?|nem)\b)"
)
# O que veio (ou não) na entrega — o produto, não o documento.
_O_PRODUTO = r"(?:nada|produto|produtos|pedido|compra|caixa|pacote|encomenda|embalagem)"
# "(a caixa não) tinha/tem/estava a nota": o que faltou no produto é o documento. Revisão de
# 30/10: "(o pedido não) veio a nota" também — é o "não veio COM a nota" / "veio SEM a nota"
# depois do `_grafia` (sem o "nem": "o produto não veio nem a nota" é o produto → pessoa).
_FALTOU_O_PAPEL = (
    r"(?:\s+(?:tinha|tem|estava)\s+(?:(?:a|as|o|os|nem)\s+)?" + _PAPEL + r"\b"
    r"|\s+(?:veio|vieram)\s+(?:(?:a|as|o|os)\s+)?(?:nota|nf|nfe)\b)"
)
# Revisão da revisão de 30/10: depois do "não" do "que" e do pronome, o documento logo depois
# do verbo é quem não veio ("é que não veio a nota", "o meu não veio a nota"); sem o "nem" ("o
# meu não veio nem a nota" é o produto).
_O_DOC_LOGO_DEPOIS = (
    r"(?!\s+(?:veio|vieram|chegou|chegaram|recebi|tinha|tem|estava|foi)\s+"
    r"(?:(?:a|as|o|os|minha)\s+){0,2}(?:nota|nf|nfe)\b)"
)
# Revisão de 04/11 (Vita 9be5a62b, "Prefiro a nota fiscal por aqui").
_PREFIRO = r"prefiro|preferia|preferiria"
_PEDE = re.compile(
    # "me manda a nota", "pode enviar a nf?", "passa a nota fiscal", "encaminha a nota" (30/10)
    r"\b(?:manda|mande|mandar|mandem|envia|envie|enviar|enviem|passa|passe|passar|"
    r"encaminha|encaminhe|encaminhar|encaminhem|"
    # Revisão de 03/11 (Jlas 8963e116): "você poderia me fornecer uma NF?".
    r"fornecer|forneca|fornece)\b"
    r"(?:\s+\w+){0,3}?\s+(?:a\s+|minha\s+|sua\s+)?" + _DOC + r"\b"
    # "preciso da nota fiscal", "queria a nf do pedido"
    r"|\b(?:preciso|precisava|precisaria|quero|queria|gostaria|necessito|" + _PREFIRO + r")\b"
    r"(?:\s+\w+){0,3}?\s+(?:a\s+|da\s+|de\s+|uma\s+)?" + _DOC + r"\b"
    # Revisão de 03/11 (Vita 0f89c1ea): o gerúndio — "tô querendo a nota", "estou precisando da
    # nf", "tô querendo vcs dêem pra mim a nota".
    r"|\b(?:querendo|precisando)\b(?:\s+\w+){0,4}?\s+(?:a\s+|da\s+|de\s+|uma\s+)?" + _DOC + r"\b"
    # "não veio a nota", "a nota fiscal não chegou", "cadê a nf"
    r"|\bnao\s+(?:veio|vieram|recebi|chegou|encontrei|achei|tinha|tem|estava)\b(?:\s+\w+){0,4}?\s+"
    r"(?:a\s+)?" + _DOC + r"\b"
    r"|\b" + _DOC + r"\b(?:\s+\w+){0,3}?\s+nao\s+(?:veio|chegou|estava|tinha|foi)\b"
    r"|\bcade\s+(?:a\s+)?(?:minha\s+)?" + _DOC + r"\b"
    # "vou querer a nota", "quero receber a nf", "solicito a nota fiscal"
    r"|\b(?:querer|receber|solicit\w*|pedir)\b(?:\s+\w+){0,3}?\s+(?:a\s+|da\s+|de\s+)?"
    + _DOC
    + r"\b"
)
# Pedido que NÃO é "mande a NF do pedido": CNPJ, XML, correção, reemissão,
# série/IMEI, nota de outro, ou outro assunto colado (dinheiro, devolução).
# Revisão de 30/10: a "danfe" saiu daqui — ela é a NF que sai (o `_grafia` a lê como "nota
# fiscal"); com o XML, o CNPJ ou a correção, continua com a pessoa por eles.
_NAO_E_SO_A_NF = re.compile(
    r"\b(?:cnpj|inscricao\s+estadual|razao\s+social|empresa|xml|"
    r"corrig\w*|correc\w*|reemit\w*|reemiss\w*|errad\w*|incorret\w*|alter\w*|troc\w*|"
    r"outro\s+nome|outro\s+cpf|outra\s+pessoa|serie|imei|"
    r"cancel\w*|devol\w*|reembols\w*|estorn\w*|defeito|quebrad\w*|reclam\w*|procon|"
    r"garantia|mandam|enviam|emitem|emite|acompanha\w*|vem\s+com)\b"
    r"|\bja\s+(?:recebi|tenho|veio|chegou)\s+(?:a\s+)?" + _DOC + r"\b"
    r"|\bnao\s+precis\w*\b"
    # Terceira revisão de 30/10: "veio só a caixa", "só chegou a embalagem" — o produto não veio.
    r"|\b(?:so\s+(?:(?:veio|vieram|chegou|chegaram|recebi)\s+)?|"
    r"(?:veio|vieram|chegou|chegaram|recebi)\s+so\s+)(?:(?:a|o|as|os)\s+)?"
    r"(?:caixa|caixinha|embalagem|pacote)\b"
    r"|\b(?:caixa|caixinha|embalagem|pacote)\b(?:\s+\w+){0,2}?\s+so\b|\bso\s+tinha\b"
    r"|\bso\s+(?:um|uma)\s+(?:caixa|caixinha|pacote|embalagem)\b"
    # "e a joia?", "e o top" — a palavra da cortesia/do elogio que é o produto.
    r"|\be\s+(?:d?[ao]s?\s+)?(?:joia|top)\b"
    # Revisão de 29/10: o PRODUTO que não veio ("não veio nada", "não chegou o pedido",
    # "o pacote não chegou") é reclamação, não pedido da NF — mesmo com as palavras da
    # lista ("nem o produto" e "nenhum produto" sobram: o "nem/nenhum" só vale grudado no
    # papel, `_GRUDADO_NO_PAPEL`). "A nota DO pedido não veio" e "NA caixa não veio"
    # continuam pedido da NF (o produto ali é complemento).
    r"|\bnao\s+(?:veio|vieram|chegou|chegaram|recebi|tinha|tem|estava|foi)\s+"
    r"(?:(?:o|a|os|as|meu|minha|nem|ainda)\s+){0,2}" + _O_PRODUTO + r"\b"
    # Segunda revisão de 29/10: o produto com "não" ("o produto não estava na caixa", "não
    # veio a nota o produto não") — só "a caixa não tinha/tem/estava a nota" é o documento.
    r"|(?<![dn][aoe] )(?<![dn][ao]s )\b" + _O_PRODUTO + r"\s+(?:ainda\s+|tambem\s+)?nao\b"
    r"(?!"
    + _FALTOU_O_PAPEL
    + r")"
    # Revisão da revisão de 30/10 (o "que" entrou na lista): o "que (ainda) não" só fala do
    # documento logo depois dele ("a nota fiscal que não veio") ou com ele logo depois do verbo
    # ("é que não veio a nota", "por que não veio a nota fiscal", "só que não veio a nota"); fora
    # disso é a oração do produto ("a nota do pedido que não chegou", "do celular que não veio",
    # "da compra que não recebi", "mesmo que ainda não chegou") → pessoa. O pronome no lugar do
    # produto também ("que o meu ainda não chegou", "o mesmo não veio") — só "o meu não veio a
    # nota" / "o mesmo não tinha a nota" é o documento.
    + r"|(?<!\bnota )(?<!\bfiscal )(?<!\bnf )(?<!\bnfe )\b(?:que|q)\s+(?:ainda\s+|tambem\s+)?nao\b"
    + _O_DOC_LOGO_DEPOIS
    + r"|\b(?:meu|minha|mesmo|mesma)\s+(?:ainda\s+|tambem\s+)?nao\b"
    + _O_DOC_LOGO_DEPOIS
    # O produto depois do "e" ("não veio a nota e o produto", "manda a nota e o pedido",
    # "chegou mas não veio a nota e um produto", "cadê a nota e cadê o pedido").
    + r"|\be\s+(?:cade\s+|ainda\s+|tambem\s+)?"
    r"(?:(?:o|a|os|as|do|da|dos|das|desse|deste|dessa|desta|meu|minha|um|uma)\s+){0,2}"
    + _O_PRODUTO
    + r"\b(?!\s+nao"
    + _FALTOU_O_PAPEL
    + r")"
    # O produto pedido ("quero meu produto e a nota", "me envia o pedido e a nota", "cadê o
    # pedido e a nota").
    + r"|\b(?:manda|mande|mandar|mandem|envia|envie|enviar|enviem|passa|passe|passar|encaminh\w*|"
    r"preciso|precisava|precisaria|quero|queria|gostaria|necessito|querer|receber|solicit\w*|pedir|"
    + _PREFIRO
    + r")\s+"
    r"(?:(?:o|a|os|as|meu|minha|do|da|dos|das|de|um|uma)\s+){0,2}" + _O_PRODUTO + r"\b"
    r"|\bcade\s+(?:(?:o|a|os|as|meu|minha)\s+){0,2}" + _O_PRODUTO + r"\b"
    # A nota que não é a dele, o pedido/nota "certo" e o "não quero" ("essa nota não é
    # minha", "manda a nota do pedido certo", "não quero a nota").
    r"|\bnao\s+e\b|\b(?:pedido|nota)\s+cert[oa]\b"
    r"|\bnao\s+(?:quero|queria|gostaria|vou\s+querer|" + _PREFIRO + r")\b"
    r"|\b(?:" + _PREFIRO + r")\s+nao\b"
    # Outra nota além da deste pedido ("e também a nota do pedido", "a segunda nota", "a
    # nota de um produto") — a "segunda via" é a mesma nota.
    r"|\btambem\s+(?:a\s+|as\s+)?(?:nota|notas|nf|nfe)(?:\s+fiscal)?\s+d[aeo]s?\b"
    r"|\bsegunda\s+(?!via\b)\w"
    r"|\bd[aeo]\s+(?:um|uma)\s+(?:dos\s+|das\s+)?" + _O_PRODUTO + r"\b"
)


# Revisão de 28/10: a régua é a LISTA DO QUE PODE — tirando o pedido da NF e a
# cortesia, nada pode sobrar ("no meu cpf", "no nome da minha esposa", "do
# outro pedido", "faltando o cabo" vão para a pessoa). Número (CPF, pedido)
# também não: a palavra com dígito não está na lista. Revisão de 29/10 (Barbosa,
# "Não veio nota fiscal..nem recibo nada documento"): o documento que faltou na
# caixa entra SÓ grudado no papel — recibo, documento, comprovante, "nem", "nada",
# "nenhum", "ou", "também" e a "chave de acesso" (`_GRUDADO_NO_PAPEL`; solto, "vou
# mandar o documento pra nota" é a NF com outro documento) —, e o "mas" só antes do
# "não" (`_MAS_NAO`); o produto que não veio fica com a pessoa pelo `_NAO_E_SO_A_NF`
# e pelo trecho (`_NAO_VEIO`). Revisão de 30/10: a cortesia que segurava pedido simples nos
# 60 dias ("por gentileza", "muito obrigado", "fico no aguardo") e o "que/q",
# o "só", o "mesmo" e o pedido no subjuntivo ("gostaria que me enviasse a nota fiscal", "só não
# veio a nota", "pode enviar por aqui mesmo") — o "dela" não ("a nota dela" é de outra pessoa).
# Revisão da revisão de 30/10: o cumprimento escrito de outro jeito ("oie, não recebi a nota
# fiscal" no Barbosa a7d23156, "opa, tudo joia? preciso da nf"), como no `ia._CORTESIA`.
_CORTESIA = frozenset(
    """
    oi ola ei bom boa dia tarde noite tudo bem ok certo sim por favor pf pfv porfavor
    obrigado obrigada obg grato grata agradeco desde ja gentileza muito aguardo fico
    agradecido agradecida
    oii oiii oie oiee olaa opa joia blz beleza valeu tranquilo
    """.split()
)
# Revisão da revisão de 30/10 (comparado com o código no ar, o "2" com o elogio antes deixava
# de sair: "veio tudo certinho, muito obrigada! || 2", "chegou tudo certinho, o aparelho muito
# bom || 2"): o ELOGIO do que chegou, sem "não" e sem problema, entra na lista do que pode e,
# sozinho, vale como a cortesia antes do menu (`_so_elogio`).
_ELOGIO = frozenset(
    """
    certinho certinha direitinho perfeito perfeita perfeitamente otimo otima excelente
    lindo linda amei adorei gostei top show parabens satisfeito satisfeita
    """.split()
)
_PALAVRAS_DO_PEDIDO = (
    _CORTESIA
    | _ELOGIO
    | frozenset(
        """
        pode poderia podem poderiam consegue conseguem conseguiria tem como teria seria possivel
        voce voces vc vcs me mim pra para pro por aqui ai la
        manda mande mandar mandem envia envie enviar enviem passa passe passar
        encaminha encaminhe encaminhar encaminhem
        preciso precisava precisaria quero queria gostaria necessito eu vou querer receber
        solicito solicitar solicitacao que q so mesmo enviasse enviassem mandasse mandassem
        vao conseguir
        to tou estou querendo precisando dem deem porque pois fornecer forneca fornece depois
        prefiro preferia preferiria pedir entendi
        nao veio vieram recebi chegou encontrei achei tinha estava foi cade ainda
        nota notas fiscal nf nfe copia arquivo pdf digital via segunda de novo
        a o as os um uma da do de na no em e minha meu sua seu desse deste dessa desta
        esse este essa esta junto caixa pacote embalagem pedido compra produto encomenda
        """.split()
    )
)
_E_VOCE = frozenset("e vc voce vcs voces".split())
# "show, e o pedido", "ótimo, aguardo o meu pedido" é a pergunta da entrega sem o "?".
_ELOGIO_QUE_PERGUNTA = re.compile(
    r"\be\s+(?:(?:o|a|os|as|meu|minha)\s+){0,2}" + _O_PRODUTO + r"\b|\baguardo\b"
    r"|\be\s+(?:o|a)\s+(?:meu|minha|seu|sua)\b|\b(?:pedido|produto|meu|minha)\s+(?:foi|hoje)\b"
)
_PALAVRAS_DO_ELOGIO = (
    _CORTESIA
    | _ELOGIO
    | frozenset(
        """
        chegou chegaram veio vieram recebi foi e vc voce vcs voces aqui hoje
        a o as os meu minha produto pedido compra
        """.split()
    )
)
# O que o cliente "fala" sem escrever: a figurinha (o rótulo `constantes.rotulo_tipo_plataforma`
# — Shopee `sticker`, TikTok `emoticons`) e o botão "Conversar com vendedor" do FAQ da Shopee
# (`faq_liveagent`: é por ele que o comprador chega ao chat da loja, antes do menu). Nos 60 dias
# seguravam o "2" e o pedido escrito ("[Figurinha] || 2 || nota fiscal", "Conversar com vendedor
# || 2 || o meu celular não veio com nota fiscal" — o Vita 95704e8d de 29/10): não contam como
# fala, como a foto sem texto. O "Falar com atendente" (o 6 do menu) continua contando.
_FIGURINHA = constantes.rotulo_tipo_plataforma("sticker")
_O_NUMERO_2 = re.compile(r"\b(?:2|dois|duas|segund[oa])\b")
# A resposta da loja que pede um número ou uma escolha ("Quantas unidades vieram com defeito?",
# "Qual o problema?", "uma ou duas?"): o "2" depois responde a ela.
_PEDE_NUMERO = re.compile(
    r"\b(?:quant[oa]s?|quantidade|qtd\w*|qt[sd]e?|qnt\w*|qual|quais|numero|opcao|opcoes|uma\s+ou"
    r"|que\s+(?:dia|horas)|mais\s+de\s+uma?|digito|ii)\b"
)
_TIPOS_DE_MIDIA = frozenset(("imagem", "video", "arquivo", "audio"))
# A foto/vídeo com legenda da Shopee chega como "outro" com o texto da legenda.
_MIDIA_COM_TEXTO = frozenset(("image_with_text", "video_with_text"))
# "chegou muito tarde", "veio de noite" — o "tarde/noite" fora do "boa tarde/noite" é queixa.
_TARDE_SOLTO = re.compile(r"(?<!\bboa )\b(?:tarde|noite)\b")
_CONVERSAR_COM_VENDEDOR = "conversar com vendedor"


# O menu do robô da loja (o do Duoke, 28/10/2026): "Escolha uma opção: 1 - Rastreio
# 2 - Nota fiscal …" — a resposta "2" é o pedido da NF.
_MENU_NF = re.compile(r"\b2\s*[-–.)]\s*nota\s+fiscal\b")
# Revisão de 03/11 (Barbosa 991c233d, "Nota fiscal 02"; vortan 28abba47 e Barbosa 0a20b168, "2
# nota fiscal"): a escolha escrita com o zero ou com o nome da opção ("02", "2 - nota fiscal",
# "nota fiscal 2") é o mesmo "2"; e o "2" na frente do pedido escrito ("2 nota fiscal em PDF,
# manda pra mim") sai, o resto passa pela régua. Só depois do menu, como o "2" sozinho.
_ESCOLHA_DO_2 = re.compile(
    r"0?2(?:\s*[-–.):]*\s*(?:nota\s+fiscal|nf|nfe))?|(?:nota\s+fiscal|nf|nfe)\s*[-–(:]*\s*0?2\s*\)?"
)
_O_2_NA_FRENTE = re.compile(r"^\s*0?2\s*[-–.):]*\s*(?=(?:nota|nf|nfe|danfe)\b)", re.IGNORECASE)


def _so_o_2(texto: str | None) -> bool:
    """A fala é só a escolha do "2" (com o zero ou o nome da opção)? PURA."""
    plano = " ".join(_grafia(validador.plano_de(texto or "")).split()).strip(" .!\n")
    return bool(_ESCOLHA_DO_2.fullmatch(plano))


def pedido_pelo_menu(recentes: Sequence[Any], gatilho: Any) -> bool:
    """O cliente respondeu SÓ "2" depois do menu da loja em que o 2 é "Nota fiscal"? PURA.

    O que vale é o que o cliente escreveu DEPOIS do último menu (o menu do robô
    não conta como resposta da loja, então a rajada pega o "oi" de antes), e o
    gatilho do rascunho está entre essas falas. Segunda revisão de 29/10: o menu
    sai logo depois da PRIMEIRA fala do cliente, então o que ele escreveu ANTES do
    menu na mesma rajada ("recebi a nota de outra pessoa" → menu → "2") também
    conta: só cortesia, o "2" de um menu anterior ou o próprio pedido claro da NF
    (a foto sem texto não conta). Revisão da revisão de 30/10: o elogio do que chegou
    (`_so_elogio`) também, e a figurinha e o "Conversar com vendedor" não contam
    (`_sem_fala`), nem antes nem depois do menu.
    """
    from app.services.atendimento import ia

    ultimo = max(
        (
            i
            for i, m in enumerate(recentes)
            if m.autor == constantes.AUTOR_LOJA
            and _MENU_NF.search(validador.plano_de(m.texto or ""))
        ),
        default=None,
    )
    if ultimo is None:
        return False
    # Terceira revisão de 30/10: o "2" que a loja já respondeu não vale de novo — a figurinha ou
    # o "Conversar com vendedor" dias depois ("menu || 2 || a NF da equipe || [Figurinha]") é
    # outro turno.
    resposta = max((i for i, m in enumerate(recentes) if ia.resposta_da_loja(m)), default=-1)
    if resposta > ultimo and _o_2_responde_a_loja(recentes, ultimo, resposta):
        return False
    depois = [
        m for m in recentes[max(ultimo, resposta) + 1 :] if m.autor == constantes.AUTOR_CLIENTE
    ]
    if not depois or gatilho is None or all(m.id != gatilho.id for m in depois):
        return False
    # A foto ou o vídeo junto do "2" (o defeito, o item errado) é fala que não lemos: pessoa.
    if any(_midia(m) for m in depois):
        return False
    # O cartão do pedido/produto sem texto não é fala (como no "2" juntado de antes).
    falas = [m.texto for m in depois if not _sem_fala(m) and (m.texto or "").strip()]
    if not falas or not all(_so_o_2(t) for t in falas):
        return False
    rajada = ia.rajada_do_cliente(recentes[:ultimo], None)
    if any(_midia(m) for m in rajada) or _responde_a_pergunta_da_loja(recentes, rajada):
        return False
    antes = [
        m.texto
        for m in rajada
        if m.texto and not _sem_fala(m) and not _2_de_outro_menu(recentes, m)
    ]
    # A pergunta da NF é julgada na rajada inteira ("e o meu pedido? || e a nota fiscal?" é outra
    # pergunta junto), tirando só as mensagens de cortesia e de elogio.
    falas = [t for t in antes if not (_so_cortesia(t) or _so_elogio(t))]
    return not falas or _pergunta_da_nf(" . ".join(falas)) or pedido_claro(antes)


# "sim", "ok", "pode" depois da pergunta da loja ("Deseja cancelar?") é a resposta a ela.
_RESPOSTA_CURTA = frozenset("sim s ss nao ok pode quero isso claro aham uhum certo".split())


def _responde_a_pergunta_da_loja(recentes: Sequence[Any], rajada: Sequence[Any]) -> bool:
    """A rajada antes do menu começa respondendo "sim/ok" a uma pergunta da loja? PURA."""
    from app.services.atendimento import ia

    if not rajada:
        return False
    i = next((j for j, x in enumerate(recentes) if x.id == rajada[0].id), 0)
    loja = next((x for x in reversed(recentes[:i]) if x.autor == constantes.AUTOR_LOJA), None)
    if loja is None or not ia.resposta_da_loja(loja) or "?" not in (loja.texto or ""):
        return False
    for m in rajada:
        palavras = set(re.findall(r"[a-z0-9]+", validador.plano_de(m.texto or "")))
        if palavras & _RESPOSTA_CURTA and palavras <= _RESPOSTA_CURTA | _CORTESIA:
            return True
    return False


def _midia(m: Any) -> bool:
    """A foto, o vídeo ou o arquivo do cliente (o defeito, o item errado): fala que não lemos.

    O cartão do produto/pedido não entra (é o pedido de que se fala). PURA.
    """
    if m.autor != constantes.AUTOR_CLIENTE:
        return False
    payload = getattr(m, "payload", None)
    tipo = payload.get("message_type") if isinstance(payload, dict) else None
    return getattr(m, "tipo", None) in _TIPOS_DE_MIDIA or tipo in _MIDIA_COM_TEXTO


def _2_de_outro_menu(recentes: Sequence[Any], m: Any) -> bool:
    """O "2" antes do menu atual escolheu a NF num menu anterior (e não respondeu a loja)? PURA."""
    if not _so_o_2(m.texto):
        return False
    i = next((j for j, x in enumerate(recentes) if x.id == m.id), 0)
    loja = next((x for x in reversed(recentes[:i]) if x.autor == constantes.AUTOR_LOJA), None)
    return loja is None or bool(_MENU_NF.search(validador.plano_de(loja.texto or "")))


def _o_2_responde_a_loja(recentes: Sequence[Any], menu: int, resposta: int) -> bool:
    """O "2" depois de uma resposta real da loja (que veio depois do menu) responde a ELA? PURA.

    Terceira revisão de 30/10: "menu || veio faltando um item || 'Quantos chegaram?' || 2", "menu
    || 'Prefere 1 - aguardar ou 2 - cancelar?' || 2", "menu || quero cancelar || 'Digite 2 para
    confirmar' || 2": o cliente escreveu entre o menu e a resposta (só a cortesia, a figurinha
    e o botão do FAQ não contam), ou a resposta da loja tem o próprio número.
    """
    for m in recentes[menu + 1 : resposta]:
        if m.autor != constantes.AUTOR_CLIENTE or _sem_fala(m):
            continue
        if _midia(m) or not _so_cortesia(m.texto or ""):
            return True
    from app.services.atendimento import ia

    return any(
        ia.resposta_da_loja(m)
        and (
            _O_NUMERO_2.search(validador.plano_de(m.texto or ""))
            or _PEDE_NUMERO.search(validador.plano_de(m.texto or ""))
        )
        for m in recentes[menu + 1 : resposta + 1]
    )


def textos_do_turno(recentes: Sequence[Any], rajada: Sequence[Any]) -> list[str | None]:
    """As falas do turno para o `pedido_claro`, sem o "2" que escolheu "Nota fiscal". PURA.

    Revisão de 30/10/2026: o "2" depois do menu da loja (o mesmo de `pedido_pelo_menu`) É o
    pedido da NF, mas contado como palavra ele segurava o pedido escrito no mesmo turno ("me
    envie a nota fiscal || 2 || me envie a nota fiscal por aqui"; em 60 dias, 16 decisões, 12
    em lojas no automático). Só sai o "2" que vem depois do menu e antes de uma resposta real
    da loja; o resto do turno passa pela MESMA régua — o que veio antes do menu também ("vem
    com nota fiscal? || 2" continua com a pessoa) — e os outros números do menu (3
    cancelamento, 5 garantia, 6 atendente) seguram. Revisão da revisão de 30/10: a figurinha e
    o botão "Conversar com vendedor" da Shopee também saem (`_sem_fala`). Revisão de 03/11: o
    "02" e o "2"/"nota fiscal" com o nome da opção saem (`_so_o_2`), e o "2" na frente do pedido
    escrito também ("2 nota fiscal em PDF, manda pra mim" → "nota fiscal em PDF, manda pra mim").
    """
    from app.services.atendimento import ia

    posicao = {m.id: i for i, m in enumerate(recentes)}
    menus = [
        i
        for i, m in enumerate(recentes)
        if m.autor == constantes.AUTOR_LOJA and _MENU_NF.search(validador.plano_de(m.texto or ""))
    ]
    respostas = [i for i, m in enumerate(recentes) if ia.resposta_da_loja(m)]

    def depois_do_menu(m: Any) -> bool:
        i = posicao.get(m.id)
        if i is None:
            return False
        resposta = max((j for j in respostas if j < i), default=-1)
        return any(resposta < j < i for j in menus)

    textos: list[str | None] = []
    for m in rajada:
        if _sem_fala(m):
            continue
        if not depois_do_menu(m):
            textos.append(m.texto)
        elif not _so_o_2(m.texto):
            # Revisão de 03/11: o "2" na frente do pedido escrito ("2 nota fiscal em PDF").
            textos.append(_O_2_NA_FRENTE.sub("", m.texto) if m.texto else m.texto)
    return textos


def _sem_fala(m: Any) -> bool:
    """A figurinha ou o botão "Conversar com vendedor" do FAQ da Shopee (`_FIGURINHA`)? PURA."""
    texto = (m.texto or "").strip()
    if texto == _FIGURINHA:
        return True
    payload = getattr(m, "payload", None)
    tipo = payload.get("message_type") if isinstance(payload, dict) else None
    plano = " ".join(validador.plano_de(texto).split()).strip(" .!")
    return tipo == "faq_liveagent" and plano == _CONVERSAR_COM_VENDEDOR


def _so_elogio(texto: str) -> bool:
    """Só o elogio do que chegou ("veio tudo certinho, muito obrigada!", "tudo bem e vc?")? PURA.

    Sem "não", sem número e sem nenhuma palavra fora da lista (`_PALAVRAS_DO_ELOGIO`): "chegou
    tudo certo mas…", "veio quebrado", "chegou só 1" e o "6" do menu continuam contando.
    """
    plano = _grafia(validador.plano_de(texto))
    palavras = re.findall(r"[a-z0-9]+", plano)
    if not palavras or not all(p in _PALAVRAS_DO_ELOGIO for p in palavras):
        return False
    # Terceira revisão de 30/10: "o meu pedido chegou?", "veio o relógio?", "o celular?" não são
    # elogio — só o cumprimento ("tudo bem e vc?") ou com a palavra do elogio, sem pergunta.
    if all(p in _CORTESIA or p in _E_VOCE for p in palavras):
        return True
    if "?" in plano or _TARDE_SOLTO.search(plano) or _ELOGIO_QUE_PERGUNTA.search(plano):
        return False
    return any(p in _ELOGIO for p in palavras)


# Terceira revisão de 30/10 (comparado com o código no ar, o "2" com a PERGUNTA de como receber
# a NF antes deixava de sair: "a nota fiscal vocês envia por aqui? || 2" no Kia bac84b0c,
# "queria saber se vocês enviam a nota fiscal || 2", "onde ela está disponível? || 2"): antes
# do "2" do menu ela vale como o pedido — o "2" logo depois é a escolha da NF. A pergunta da
# compra ("vem com nota?", "acompanha nf?", "tem nota fiscal?") continua segurando, e as
# outras travas também (o "não", o número, o produto, a garantia, o CPF).
_ENVIAM = re.compile(r"\b(?:enviam|mandam)\b")
_TEM_NOTA = re.compile(r"\b(?:tem|teria|tera|possui)\s+(?:(?:a|uma)\s+)?" + _DOC + r"\b")
# O produto só como complemento LOGO depois da nota ("a nota fiscal do pedido"); solto ("onde
# está o meu pedido? e a nota fiscal?", "queria saber do meu pedido e da nota") é outra pergunta.
_COMPLEMENTO = re.compile(
    r"\b(nota(?:\s+fiscal)?|nf|nfe)\s+d[aoe]s?\s+(?:(?:meu|minha|seu|sua|este|esse|esta|essa)\s+)?"
    + _O_PRODUTO
    + r"\b"
)
_O_PRODUTO_SOLTO = re.compile(r"\b" + _O_PRODUTO + r"\b")
# O "disponível" só da nota: com ela de sujeito ("a nota fiscal já está disponível?"), logo antes
# dela ("está disponível a nota fiscal?") ou o "ela" DEPOIS de a nota ser nomeada ("preciso da
# nota fiscal, onde ela está disponível?"); "está disponível? vocês enviam a nota?" e "ela está
# disponível?" sem a nota antes são a pergunta do estoque. E "a nota já foi emitida?".
_ESTA = r"(?:ja\s+)?(?:esta|ta|fica|estara|sera)\s+(?:ja\s+)?disponivel\b"
_DISPONIVEL_DA_NOTA = re.compile(r"\b(nota(?:\s+fiscal)?|nf|nfe)\s+" + _ESTA)
_DISPONIVEL_A_NOTA = re.compile(
    r"\bfoi\s+(?=emitida\b)"
    # "onde está a nota fiscal?", "onde consigo ver a nf?" — o "onde" só grudado na nota.
    r"|\bonde\s+(?:eu\s+)?(?:esta|fica|ta|vejo|encontro|acho|baixo|pego|consigo\s+(?:ver|baixar|pegar))"
    r"\s+(?=(?:(?:a|minha|a\s+minha)\s+)?(?:nota|nf|nfe)\b)"
)
_ELA_DISPONIVEL = re.compile(r"\b(?:onde\s+)?ela\s+" + _ESTA)
_COMO_TENHO_ACESSO = re.compile(r"\bcomo\s+(?:eu\s+)?(?:tenho|terei|posso\s+ter)\s+acesso\b")
# "o meu?", "a minha?" sem o nome do que é: outra pergunta.
_MEU_SOLTO = re.compile(
    r"\b(?:meu|minha)\b(?!\s+(?:nota|nf|nfe|pedido|compra|produto|encomenda|caixa|pacote)\b)"
)
# A pergunta tem o seu vocabulário: sem a chegada e a posse ("veio só a nota fiscal", "recebi a
# nota fiscal", "ainda tem? vocês enviam nota?" ficam com a pessoa).
_PALAVRAS_DA_PERGUNTA = (
    _PALAVRAS_DO_PEDIDO
    - frozenset(
        """
        so veio vieram chegou recebi foi ainda cade tem encontrei achei tinha estava
        """.split()
    )
) | frozenset("saber se como acesso consigo ver baixar emitida sera".split())


def _pergunta_da_nf(texto: str) -> bool:
    """A pergunta de como receber a NF ("vocês enviam a nota fiscal por aqui?")? PURA.

    Só vale antes do "2" do menu (`pedido_pelo_menu`); sem o "2", fica com a pessoa.
    """
    # A quebra de linha é frase ("está disponível\na nota fiscal vocês enviam?" são duas).
    texto = re.sub(r"\s*\n+\s*", " . ", texto or "")
    plano = " ".join(_grafia(validador.plano_de(texto)).split())
    if not plano or len(plano) > 200 or not _NOMEIA_A_NF.search(plano):
        return False
    if _NAO_VEIO.search(plano) or _TEM_NOTA.search(plano):
        return False
    resto = _DISPONIVEL_A_NOTA.sub(" ", _DISPONIVEL_DA_NOTA.sub(r"\1", _ENVIAM.sub(" ", plano)))
    resto = _COMO_TENHO_ACESSO.sub(" como acesso ", resto)
    ela = _ELA_DISPONIVEL.search(resto)
    if ela and _NOMEIA_A_NF.search(re.split(r"[?.!]", resto[: ela.start()])[-1]):
        resto = resto[: ela.start()] + " " + resto[ela.end() :]
    if _NAO_E_SO_A_NF.search(resto) or _MEU_SOLTO.search(resto):
        return False
    if _O_PRODUTO_SOLTO.search(_COMPLEMENTO.sub(r"\1", resto)):
        return False
    return all(p in _PALAVRAS_DA_PERGUNTA for p in re.findall(r"[a-z0-9]+", resto))


def _so_cortesia(texto: str) -> bool:
    """Só cumprimento/agradecimento ("oi", "boa tarde, tudo bem?", "por favor")? PURA.

    O "6" do menu ("Falar com Atendente") não é cortesia aqui: ele pediu a pessoa.
    """
    from app.services.atendimento import ia

    palavras = re.findall(r"[a-z0-9]+", validador.plano_de(texto))
    if "6" in palavras or "seis" in palavras:
        return False
    return all(p in _CORTESIA for p in palavras) or ia.mensagem_de_continuidade(texto)


# Revisão de 29/10: o "não" de cada trecho fala do DOCUMENTO; sem ele no trecho ("ainda não
# chegou, preciso da nota", "manda a nota mas ainda não chegou", e o verbo subentendido de
# "não veio a nota, o produto também não") quem não veio é o produto → pessoa. O trecho
# acaba na pontuação, no "mas", "porém" e "e"; a "chave" sozinha não é o documento.
# Segunda revisão de 29/10: cada FALA também é um trecho ("Não veio a nota || O produto
# não", "Ainda não chegou || Manda a nota") — o "eu queria a nota || não veio" fica com a
# pessoa (1 dos 27 turnos reais de 60 dias que passavam) — e o pedido que começa outra
# frase sem a vírgula também ("ainda não chegou preciso da nota"). Revisão da revisão de 30/10:
# o "só que" é o mesmo "mas" ("me manda a nota fiscal só que ainda não chegou" → pessoa; "o
# pedido chegou só que não veio a nota" passa). Revisão de 03/11 (Jlas bbadab8c, "Minha
# encomenda chegou certo, mais não veio a nota fiscal"): o "mais" escrito no lugar do "mas" corta
# o trecho e vale antes do "não" (cortar mais é sempre mais conservador: "não veio mais a nota"
# vira "não veio" sem o documento → pessoa). Revisão de 03/11: o "porque/pois" (que entrou na
# lista do que pode pelo Vita 0f89c1ea) corta também, como a vírgula — "quero a nota fiscal
# porque não veio junto o produto", "preciso da nota fiscal pois não veio tudo" → pessoa.
_NAO_VEIO = re.compile(r"\bnao\b")
_TRECHOS = re.compile(
    r"[,.;:!?]+|\b(?:mas|mais|porem|e|so\s+q(?:ue)?|porque|pois)\b"
    r"|(?=\b(?:preciso|precisava|quero|queria|gostaria|cade|manda|mande|envia|envie|"
    + _PREFIRO
    + r")\b)"
)
_NOME_DO_DOC = re.compile(r"\b" + _PAPEL + r"\b")
# O "mas" só vale antes do "não" e do lugar ("o pedido chegou mas não veio a nota", "mas na
# caixa não tinha a nota"); "mas e o pedido?", "mas a nota não é minha" sobram. Revisão de
# 30/10: o "porém" é o mesmo "mas" ("o aparelho chegou, porém não veio a nota fiscal"). Revisão de
# 04/11: antes do verbo do pedido também ("mas eu gostaria da nota fiscal", "mas prefiro a nota").
_MAS_NAO = re.compile(
    r"\b(?:mas|mais|porem)\s+(?=nao\b|n[ao]s?\s+(?:caixa|embalagem|pacote)\b"
    r"|(?:eu\s+)?(?:preciso|quero|queria|gostaria|" + _PREFIRO + r")\b)"
)

# Revisão de 30/10/2026 (o Eduardo: "faça esse ajuste para termos mais entregas de NF
# automaticamente quando é requisitado"; nas lojas no automático, em 29/10, ficaram sem
# resposta como `nf:pedido_nao_claro` o Barbosa e12c7799 "a notafiscal?" e o Vita 95704e8d
# "O meu celular não veio com nota fiscal"). Antes das réguas, o `_grafia` reescreve:
# - a GRAFIA do documento: grudada ou com o "fiscal" errado ("notafiscal", "nota fical",
#   "notafical", "nota fiscall", "nota física"), a "danfe" e o "cupom fiscal" viram "nota
#   fiscal"; "nf-e" vira "nfe". O "cupom" sozinho (o de desconto), o "nfc" (o do celular) e as
#   "notas fiscais" (mais de uma: qual?) ficam como estão;
_GRAFIAS = (
    (re.compile(r"\bnota\s*(?:fiscal|fiscall|fical|fisca|fisical|fisica)\b"), "nota fiscal"),
    (re.compile(r"\b(?:danfe|cupom\s+fiscal)\b"), "nota fiscal"),
    (re.compile(r"\bnf\s*-\s*e\b"), "nfe"),
)
# - o APARELHO é o produto ("o meu celular não veio com nota" = "o produto não veio com a
#   nota"): vira "produto" e passa pelas MESMAS travas do produto — "não veio o celular",
#   "o celular não chegou, manda a nota", "quero o celular e a nota" continuam com a pessoa. O
#   acessório (carregador, cabo, fone, capinha) não entra: fica fora da lista do que pode e
#   "não veio o carregador nem a nota" vai para a pessoa. Revisão de 03/11 (Jlas cc87409d, "O
#   macbook chegou mas não encontrei a NF"; Mini d7337f84, "preciso da nota fiscal da
#   mercadoria"): o MacBook, o iPad, o iPhone, o notebook, o tablet e a mercadoria também são o
#   produto, com as mesmas travas;
_O_APARELHO = re.compile(
    r"\b(?:celular|aparelho|telefone|smartphone|relogio|smartwatch"
    r"|macbook|ipad|iphone|notebook|tablet|mercadoria)\b"
)
_AS_MERCADORIAS = re.compile(r"\bmercadorias\b")
# - a AUSÊNCIA dita de outro jeito vira o "não veio a nota" que as réguas já leem: "não veio
#   COM a nota" (o "com" só depois do "não": "veio com a nota?" e "vem com nota?" ficam) e
#   "veio/chegou/recebi SEM a nota" (o "sem" só entre o verbo e a nota: "pode mandar sem nota",
#   "veio sem caixa e sem nota" e "veio sem nota e sem carregador" sobram na lista) e "faltou /
#   ficou faltando a nota" (só com a nota logo depois: "faltou o carregador e a nota" sobra).
#   Negado ("não veio sem nota", "não está faltando a nota") não é a ausência: fica como está.
_ANTES_DA_NOTA = r"(?=(?:(?:a|as|o|os|uma)\s+)?(?:nota|nf|nfe)\b)"
_NAO_ANTES = r"(?<!nao )(?<!nao veio )(?<!nao esta )(?<!nao estava )(?<!nao ficou )"
_SEM_A_NOTA = (
    (re.compile(r"\bnao\s+(?:veio|vieram|chegou|chegaram)\s+com\s+" + _ANTES_DA_NOTA), "nao veio "),
    # Revisão da revisão de 30/10: "o relógio não acompanhou a nota fiscal" — o "acompanha" da
    # pergunta da compra ("acompanha nota?") continua no `_NAO_E_SO_A_NF`; negado e no passado é
    # a ausência.
    (
        re.compile(r"\bnao\s+(?:acompanhou|acompanharam|acompanhava)\s+" + _ANTES_DA_NOTA),
        "nao veio ",
    ),
    (
        re.compile(_NAO_ANTES + r"\b(?:veio|vieram|chegou|chegaram)\s+sem\s+" + _ANTES_DA_NOTA),
        "nao veio ",
    ),
    (re.compile(_NAO_ANTES + r"\brecebi\s+sem\s+" + _ANTES_DA_NOTA), "nao recebi "),
    (
        re.compile(
            _NAO_ANTES
            + r"\b(?:(?:veio|ficou|esta|estava)\s+)?"
            + _NAO_ANTES
            + r"(?:faltando|faltou|falta)\s+"
            + _ANTES_DA_NOTA
        ),
        "nao veio ",
    ),
)
# - Revisão da revisão de 30/10 ("a nota fiscal do produto não chegou junto com o mesmo, favor
#   me enviar ela", "não veio a nota fiscal junto com o produto. se puder enviar por aqui"): o
#   "com" de "junto com" e de "não veio/chegou com" sai quando o PRODUTO (ou "o mesmo") vem logo
#   depois — o documento é quem não veio; o produto que não veio continua nas travas ("o produto
#   não veio junto com a caixa", "não veio com o produto" sem a nota no trecho) e "veio com o
#   produto errado" sobra.
_O_PRODUTO_LOGO = (
    r"(?=(?:o|a|os|as)\s+(?:mesmo|mesma|produto|produtos|pedido|compra|caixa|pacote|encomenda|"
    r"embalagem)\b)"
)
_JUNTO_COM = (
    (
        re.compile(
            r"\b(nao\s+(?:veio|vieram|chegou|chegaram)(?:\s+\w+){0,4}?)\s+junto\s+com\s+"
            + _O_PRODUTO_LOGO
        ),
        r"\1 junto ",
    ),
    (
        re.compile(r"\b(nao\s+(?:veio|vieram|chegou|chegaram))\s+com\s+" + _O_PRODUTO_LOGO),
        r"\1 junto ",
    ),
)
# O documento SOZINHO no turno ("a notafiscal?", "Nota fiscal por favor", "boa tarde, nota
# fiscal", "a nf do pedido?") é o pedido da NF — é o que o cliente escreve no lugar do "2" do
# menu. Só com a nota nomeada por inteiro: a "nota" sozinha pode ser a da avaliação ("a nota?")
# e "tem/vem com/sem nota fiscal?" (a pergunta da compra) não é o documento sozinho.
_SO_O_DOCUMENTO = re.compile(
    r"(?:e\s+)?(?:(?:a|minha|a\s+minha)\s+)?(?:nota\s+fiscal|nf|nfe)"
    r"(?:\s+(?:do|da|deste|desse|desta|dessa)\s+(?:meu\s+|minha\s+)?(?:pedido|compra|produto))?"
)


# - Terceira revisão de 30/10: o "comprei" só some quando o que vem depois é a NOTA que não veio
#   ("comprei o celular, e não veio com nota", "comprei e não veio a nota fiscal", "comprei o
#   produto mas não veio a nota") — o produto fica nas MESMAS travas; "<produto> que comprei" é
#   o produto e "a nota do que comprei" é a nota do produto. Solto ele seria o produto sem trava
#   ("não veio o que comprei, só a nota fiscal", "comprei um relógio e veio um celular, manda a
#   nota", "comprei o celular de novo") e fica fora da lista.
_COMPREI = (
    (re.compile(r"\b(produtos?)\s+(?:que|q)\s+(?:eu\s+)?comprei\b"), r"\1"),
    (
        re.compile(r"\b(nota\s+fiscal|nota|nf|nfe)\s+do\s+que\s+(?:eu\s+)?comprei\b"),
        r"\1 do produto",
    ),
    (
        re.compile(
            r"(?<!\bque )(?<!\bque eu )(?<!\bq )(?<!\bq eu )\bcomprei(?:\s+aqui)?\s*"
            r"(?=(?:(?:(?:o|a|os|as|um|uma|meu|minha|esse|este|essa|esta)\s+)?produtos?\s*)?,?\s*"
            r"(?:e|mas|porem|so\s+que)\s+(?:a\s+(?:nota|nf|nfe)|nao\s+(?:veio|vieram|chegou|recebi)"
            r"\s+(?:com\s+)?(?:(?:a|as|o|uma)\s+)?(?:nota|nf|nfe))\b)"
        ),
        # Fica o "recebi": o trecho não vira só o produto ("o produto, e não veio nota").
        "recebi ",
    ),
)
# O "&" e o "+" são o "e" ("a nota fiscal & o produto").
_E_COMERCIAL = re.compile(r"\s*[&+]\s*")
# - Revisão de 03/11 (Kia d800b008, "não foi enviada a nota fiscal junto com o produto"): a
#   ausência dita pelo ENVIO vira o "não veio" — "não foi enviada/mandada a nota", "a nota não
#   foi enviada", "não (me) enviaram/mandaram a nota". O que vem depois passa pelas MESMAS travas
#   do "não veio": "não foi enviado o produto", "o pedido não foi enviado", "não enviaram o
#   pedido, manda a nota" e "não mandaram o carregador nem a nota" ficam com a pessoa.
_NAO_ENVIARAM = (
    (
        re.compile(
            r"\bnao\s+(?:me\s+|nos\s+)?(?:foi|foram)\s+(?:enviad|mandad|encaminhad)[oa]s?\b"
        ),
        "nao veio",
    ),
    (
        re.compile(
            r"\bnao\s+(?:me\s+|nos\s+)?"
            r"(?:enviaram|mandaram|enviou|mandou|encaminharam|encaminhou)\b"
        ),
        "nao veio",
    ),
)


def _grafia(plano: str) -> str:
    """A grafia do documento, o aparelho e a ausência na forma que as réguas leem. PURA."""
    plano = " ".join(plano.split())
    for regra, troca in (
        (_E_COMERCIAL, " e "),
        *_GRAFIAS,
        (_AS_MERCADORIAS, "produtos"),
        (_O_APARELHO, "produto"),
        *_NAO_ENVIARAM,
        *_COMPREI,
        *_SEM_A_NOTA,
        *_JUNTO_COM,
    ):
        plano = regra.sub(troca, plano)
    return plano


# Revisão de 03/11 (Vita 0f89c1ea, "tô querendo vcs dêem pra mim a nota || porque tô precisando e
# vcs não enviaram ela nem na caixa nem por chat"): a "ela" logo depois do "não veio" (o
# "enviaram" já reescrito) é a nota quando ela foi nomeada ANTES no turno e nada do produto
# (caixa, compra, encomenda, embalagem…) veio no meio — com o produto no meio, a "ela" pode ser
# ele e o trecho fica sem o documento (pessoa).
_NAO_VEIO_ELA = re.compile(r"\bnao\s+(?:veio|vieram|chegou|recebi)\s+ela\b")
_O_DOC_NOMEADO = re.compile(r"\b(?:nota|nf|nfe)\b")
_O_PRODUTO_NO_MEIO = re.compile(r"\b" + _O_PRODUTO + r"\b")


def _ela_e_a_nota(falas: Sequence[str]) -> list[str]:
    """Troca a "ela" do "não veio ela" por "a nota" quando é a nota nomeada antes. PURA."""
    saida: list[str] = []
    for fala in falas:
        anteriores = " ".join(saida)

        def troca(m: re.Match, fala: str = fala, anteriores: str = anteriores) -> str:
            antes = f"{anteriores} {fala[: m.start()]}"
            docs = list(_O_DOC_NOMEADO.finditer(antes))
            if not docs or _O_PRODUTO_NO_MEIO.search(antes[docs[-1].end() :]):
                return m.group(0)
            return m.group(0)[: -len("ela")] + "a nota"

        saida.append(_NAO_VEIO_ELA.sub(troca, fala))
    return saida


# Revisão de 03/11 (Kia d800b008, "por favor preciso que me enviem caso eu precise da assistência
# técnica da Apple. Nem que seja por aqui em PDF"): o MOTIVO e o FORMATO do pedido não sobram —
# o "caso/se eu precise (dela)", "para (uma eventual) assistência (técnica) (da Apple/autorizada)",
# o "nem/mesmo que seja", o "pode ser" antes do formato ou do canal ("pode ser em pdf/por aqui")
# e o lugar em que a nota não veio ("nem na caixa", "nem por chat", "pelo chat"). A garantia, o
# defeito e a troca continuam no `_NAO_E_SO_A_NF` ("caso eu precise acionar a garantia" e
# "preciso da nota para trocar" → pessoa). E a cortesia de quem recebeu: "já ligou", "assim que
# carregar (eu) vou avaliar (também)", "depois eu avalio", "não deixe de mandar a nota".
_MARCA = r"(?:apple|samsung|xiaomi|motorola|marca|fabricante)"
_ASSISTENCIA = (
    r"(?:a\s+|uma\s+)?(?:eventual\s+)?assistencia(?:\s+tecnica)?"
    r"(?:\s+(?:autorizada|oficial|d[ae]\s+" + _MARCA + r"))?"
)
_MOTIVO_E_FORMATO = re.compile(
    # "caso eu precise (dela / da assistência / da Apple) (em algum momento)" (Jlas 8963e116).
    r"\b(?:caso|se|quando|se\s+(?:um|algum)\s+dia)\s+(?:eu\s+)?(?:precise|precisar|for\s+precisar)"
    r"(?:\s+(?:dela|d[ae]\s+" + _ASSISTENCIA + r"|d[ae]\s+" + _MARCA + r"))?"
    r"(?:\s+(?:em\s+algum\s+momento|futuramente|um\s+dia|mais\s+tarde))?\b"
    r"|\b(?:para|pra)\s+(?:levar\s+(?:n[ao]\s+|a\s+)?)?" + _ASSISTENCIA + r"\b"
    # "não deixe/esqueça de mandar a nota" é o pedido (vortan d5bab3f3).
    r"|\bnao\s+(?:deixe|deixem|esqueca|esquecam|esquece)\s+de\s+(?=(?:me\s+)?(?:manda|mande|mandar"
    r"|envia|envie|enviar|passa|passar|encaminha|encaminhar)\b)"
    r"|\b(?:nem|mesmo)\s+que\s+seja\b"
    r"|\bpode\s+ser\s+(?=(?:por|em|pelo|aqui|pdf|digital)\b)"
    # O lugar com a preposição OBRIGATÓRIA (revisão de 03/11): "nem a caixa", "nem caixa", "nem
    # o pacote" é a CAIXA que não veio também (o aparelho sem a caixa pode ser usado ou trocado)
    # e sobra na lista → pessoa; "nem na caixa", "ni em a caixa", "nem por chat" é o lugar.
    r"|\b(?:nem|ni)\s+(?:em\s+(?:a|o)\s+|na\s+|no\s+|em\s+|pel[ao]\s+|por\s+)"
    r"(?:caixa|embalagem|pacote|chat|aqui)\b"
    r"|\b(?:por|pelo|no|via)\s+(?:o\s+)?chat\b"
    r"|\bja\s+(?:ligou|liguei|funcionou)\b"
    r"|\b(?:(?:assim\s+que|quando|depois\s+que|logo\s+que)\s+(?:eu\s+)?"
    r"(?:carregar|testar|usar|ligar|receber|abrir|conferir)(?:\s+(?:ele|ela|o\s+produto))?\s*,?\s*)?"
    r"(?:eu\s+)?(?:ja\s+)?(?:vou|irei|depois\s+(?:eu\s+)?vou)\s+avaliar"
    r"(?:\s+(?:tambem|a\s+loja|voces|vcs|o\s+produto|a\s+compra))?\b"
    r"|\bdepois\s+(?:eu\s+)?avalio(?:\s+tambem)?\b"
)


def _so_o_documento(plano: str) -> bool:
    """O turno é só o documento (e a cortesia)? PURA."""
    palavras = [p for p in re.findall(r"[a-z0-9]+", plano) if p not in _CORTESIA]
    return bool(_SO_O_DOCUMENTO.fullmatch(" ".join(palavras)))


# O aviso da Shopee no lugar da fala que o cliente apagou (30/10: segurava 6 turnos em 60 dias,
# "bom dia || This message was deleted || o pedido chegou || mas não veio a nota fiscal").
_APAGADA = "this message was deleted"
# A fala que é só o produto ("manda a nota fiscal || o pedido?") pede o produto também.
_SO_O_PRODUTO = re.compile(
    r"(?:e\s+)?(?:(?:o|a|os|as|meu|minha|desse|deste|dessa|desta)\s+){0,2}"
    + _O_PRODUTO
    + r"(?:\s+(?:tambem|ainda|ja|foi|hoje|junto|de\s+novo))?"
)
# "e o meu? manda a nota fiscal": o "meu/minha" sem o nome do que é (o "o meu não veio a nota"
# fica nas travas do pronome).
_MEU_SOLTO_NO_PEDIDO = re.compile(
    r"\b(?:meu|minha)\b(?!\s+(?:nota|notas|nf|nfe|pedido|compra|produto|encomenda|caixa|pacote"
    r"|nao|(?:ainda|tambem)\s+nao)\b)"
)


def _so_o_produto(fala: str) -> bool:
    """Algum trecho da fala é só o produto ("o pedido?", "o produto ainda", "e o pedido também")?"""
    for trecho in re.split(r"[^a-z0-9\s]+", fala):
        palavras = [p for p in re.findall(r"[a-z0-9]+", trecho) if p not in _CORTESIA]
        if palavras and _SO_O_PRODUTO.fullmatch(" ".join(palavras)):
            return True
    return False


def pedido_claro(textos: Sequence[str | None]) -> bool:
    """O turno do cliente PEDE a NF do pedido, e só isso? PURA."""
    falas = [_grafia(validador.plano_de(t)) for t in textos if t]
    falas = _ela_e_a_nota([f for f in falas if " ".join(f.split()).strip(" .") != _APAGADA])
    if any(_so_o_produto(f) for f in falas) or any(_MEU_SOLTO_NO_PEDIDO.search(f) for f in falas):
        return False
    plano = " ".join(" ".join(falas).split())
    if not plano or len(plano) > 400:
        return False
    if not (_PEDE.search(plano) or _COMO_RECEBO.search(plano) or _so_o_documento(plano)):
        return False
    if _NAO_E_SO_A_NF.search(plano) or not _NOMEIA_A_NF.search(plano):
        return False
    trechos = _TRECHOS.split(" . ".join(falas))
    if any(_NAO_VEIO.search(t) and not _NOME_DO_DOC.search(t) for t in trechos):
        return False
    resto = _O_CLIENTE_FAZ.sub(" ", _COMO_RECEBO.sub(" ", plano))
    resto = _MAS_NAO.sub(" ", _GRUDADO_NO_PAPEL.sub(" ", resto))
    resto = _MOTIVO_E_FORMATO.sub(" ", resto)
    return all(p in _PALAVRAS_DO_PEDIDO for p in re.findall(r"[a-z0-9]+", resto))


# ── O rascunho do agente só com a NF (PURA) ───────────────────────────────


def _agente(rascunho: Any) -> dict:
    fatos = getattr(rascunho, "fatos", None)
    agente = fatos.get("agente") if isinstance(fatos, dict) else None
    return agente if isinstance(agente, dict) else {}


def candidato(rascunho: Any) -> bool:
    """O rascunho do agente pede pessoa SÓ pela ação "Enviar o arquivo da NF"? PURA.

    É o que leva o `ia._talvez_enviar` a este caminho (os outros seguem o de
    sempre); a decisão de verdade é a `motivo_do_rascunho` + as travas.
    """
    from app.services.atendimento import ia

    return ia.rascunho_do_agente(rascunho) and ia.acoes_pessoa_do_rascunho(rascunho) == [
        constantes.ACAO_ENVIAR_ARQUIVO_NF
    ]


# 16/11/2026 (o Eduardo: "corrige agora e deploya junto"; ezequielsilva784: "Segue o arquivo da
# nota fiscal do pedido … Sobre a capinha: …"): os motivos do `motivo_do_rascunho` que são do
# TEXTO — a resposta trata também de outra coisa. O verificador confere esse texto
# (`verificador.nf_com_outra_resposta`); aprovado (`verificador.trava`), eles não seguram e a NF sai
# com o texto do rascunho no lugar da frase fixa (`talvez_enviar`). As travas da NF (a nota certa,
# do comprador certo) e as da conversa continuam as mesmas.
MOTIVOS_DO_TEXTO = frozenset(
    {"assunto", "avisos_auto", "pistas_alem", "pistas_orientacao", "checagens", "outro_assunto"}
)


def motivo_do_rascunho(rascunho: Any, *, texto_aprovado: bool = False) -> str | None:
    """Por que o rascunho não serve para a NF sozinha (None = serve). PURA.

    Só a NF no turno: o assunto `nota_fiscal`, gerado no automático, sem
    aviso, sem pista de outro assunto, sem checagem pendente, e o `sem_auto`
    só com a ação da NF. Com `texto_aprovado` (o verificador aprovou ESTE
    texto), os motivos do texto (`MOTIVOS_DO_TEXTO`) não seguram.
    """
    from app.services.atendimento import ia

    if not candidato(rascunho):
        return "outra_acao"
    if getattr(rascunho, "categoria", None) != CATEGORIA and not texto_aprovado:
        return "assunto"
    agente = _agente(rascunho)
    if agente.get("modo") not in (None, constantes.MODO_AUTO):
        return "gerado_no_copiloto"
    if not texto_aprovado:
        for chave in ("avisos_auto", "pistas_alem", "pistas_orientacao", "checagens"):
            if agente.get(chave):
                return chave
        # A pista que não é assunto (o agradecimento, a saudação) não pede liberação em lugar
        # nenhum (`ia.pistas_alem_do_assunto`), nem aqui: "mandem a NF, agradecido" é só a NF.
        pistas = agente.get("pistas_turno") or []
        if any(p != CATEGORIA and p not in ia._PISTAS_SEM_ASSUNTO for p in pistas):
            return "outro_assunto"
    if list(agente.get("sem_auto") or []) != [MOTIVO_SEM_AUTO_NF]:
        return "sem_auto"
    return None


def aprovado_pelo_verificador(rascunho: Any, *, agora: datetime | None = None) -> bool:
    """O verificador aprovou o texto DESTE rascunho (`verificador.trava` sem motivo)? PURA."""
    from app.services.atendimento.agente import verificador

    return (
        verificador.trava(
            rascunho, ligado=get_settings().atendimento_agente_verificador, agora=agora
        )
        is None
    )


def legenda_do_envio(rascunho: Any) -> str:
    """A frase que acompanha a NF: a fixa na NF sozinha; o texto do rascunho quando ele trata
    também de outra coisa (só chega aqui aprovado pelo verificador, `_travas_da_conversa`). PURA."""
    if (
        motivo_do_rascunho(rascunho) in MOTIVOS_DO_TEXTO
        and (getattr(rascunho, "texto", "") or "").strip()
    ):
        return str(rascunho.texto)
    return LEGENDA


# ── A nota certa, do comprador certo ──────────────────────────────────────


def _cpf_da_nf(xml: bytes) -> str:
    nota = danfe.ler_nota(xml)
    return "".join(c for c in nota.dest["doc"] if c.isdigit())


def conferir_xml(xml: bytes, nota: Any) -> str | None:
    """A chave da linha = a do XML, e a chave bate com o número e o emitente. PURA.

    A chave de acesso: cUF(2) AAMM(4) CNPJ(14) mod(2) série(3) nNF(9) …
    """
    try:
        lida = danfe.ler_nota(xml)
    except danfe.DanfeInvalida:
        return "xml_invalido"
    chave = str(nota.chave or "")
    if lida.chave != chave or len(chave) != 44:
        return "chave_do_xml"
    if int(chave[25:34]) != int("".join(c for c in str(nota.numero) if c.isdigit()) or -1):
        return "chave_numero"
    cnpj = "".join(c for c in str(nota.emitente_cnpj or "") if c.isdigit())
    if cnpj and chave[6:20] != cnpj.rjust(14, "0"):
        return "chave_emitente"
    if lida.tp_amb != "1" or not lida.protocolo:
        return "nao_autorizada"
    return None


async def pedidos_recentes_do_comprador(
    session: AsyncSession, conversa: AtendimentoConversa, agora: datetime
) -> dict[str, datetime | None]:
    """Os pedidos deste comprador nesta loja na janela, com a data (o índice da Shopee)."""
    linhas = await session.execute(
        select(AtendimentoPedidoComprador.pedido, AtendimentoPedidoComprador.criado_em).where(
            AtendimentoPedidoComprador.integration_id == conversa.integration_id,
            AtendimentoPedidoComprador.comprador_id == str(conversa.comprador_id or ""),
            or_(
                AtendimentoPedidoComprador.criado_em.is_(None),
                AtendimentoPedidoComprador.criado_em >= agora - JANELA_PEDIDOS,
            ),
        )
    )
    return dict(linhas.tuples().all())


def _recem_feito(pedido: str, pedidos: dict[str, datetime | None], agora: datetime) -> bool:
    """O pedido é o recém-feito do comprador, sem outro perto dele? Data desconhecida não. PURA."""
    feito = pedidos.get(pedido)
    if feito is None or feito < agora - JANELA_RECEM_FEITO:
        return False
    return all(
        outro is not None and outro <= feito - FOLGA_DO_ANTERIOR
        for numero, outro in pedidos.items()
        if numero != pedido
    )


# O pacote recebido ("não veio a nota", "chegou", "na caixa"): com um pedido recém-feito, o que
# chegou é um pedido anterior. Só o pedido simples da NF fica no recém-feito.
_FALA_DO_PACOTE = re.compile(
    r"\b(?:nao|chegou|chegaram|veio|vieram|recebi|recebid[ao]s?|caixa|embalagem|pacote"
    r"|entreg\w*|comigo)\b"
)


async def _pedido_definido_no_turno(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    rascunho: AtendimentoRascunho | None,
    pedidos: dict[str, datetime | None],
    agora: datetime,
) -> str | None:
    """D2: como o turno define a NF do comprador com vários pedidos (None = não define).

    "cartao": os cartões de pedido do turno do cliente são todos do pedido da conversa.
    "recem_feito": sem cartão de pedido nem de produto no turno (o de produto pode ser de outra
    compra), o pedido da conversa é o recém-feito (`_recem_feito`, só com o índice) e nem o turno
    nem o que o cliente disse desde esse pedido falam do pacote recebido. A fala de antes do pedido
    novo não diz nada dele (o Mini 974d4398 falou do pacote antes de comprar de novo).
    """
    from app.services.atendimento import ia

    if rascunho is None or rascunho.mensagem_gatilho_id is None:
        return None
    gatilho = await session.get(AtendimentoMensagem, rascunho.mensagem_gatilho_id)
    recentes = await ia._mensagens_recentes(session, conversa)
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    cartoes = {p for m in rajada if m.tipo == "pedido" for p in _pedidos_do_cartao(m.anexos)}
    if cartoes:
        return "cartao" if cartoes <= _ids_do_pedido(conversa) else None
    if any(m.tipo == "produto" for m in rajada):
        return None
    pedido = str(conversa.pedido_marketplace or "").strip()
    if not _recem_feito(pedido, pedidos, agora):
        return None
    do_turno = {m.id for m in rajada}
    # O cartão mandado depois do pedido novo, em turno anterior: "manda a nota desse" fala dele.
    for m in recentes:
        if m.autor != constantes.AUTOR_CLIENTE or ia._momento(m) < pedidos[pedido]:
            continue
        if m.tipo == "produto" or (
            m.tipo == "pedido" and not _pedidos_do_cartao(m.anexos) <= _ids_do_pedido(conversa)
        ):
            return None
    falas = [
        *textos_do_turno(recentes, rajada),
        *(
            m.texto
            for m in recentes
            if m.autor == constantes.AUTOR_CLIENTE
            and m.id not in do_turno
            and ia._momento(m) >= pedidos[pedido]
        ),
    ]
    planas = [_grafia(validador.plano_de(t)) for t in falas if t]
    return None if any(_FALA_DO_PACOTE.search(f) for f in planas) else "recem_feito"


async def _nota_depois_de_outro_pedido(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    nf: danfe.NfDoPedido,
    pedidos: dict[str, datetime | None],
    agora: datetime,
) -> bool:
    """D2, o cartão: a nota saiu no dia ou depois de OUTRO pedido do comprador, mais novo que o da
    conversa? O coletor liga a NF pelo CPF (`routers/nf._casar_pedido_da_nota`), e ela pode ser a
    desse outro. Sem a data de algum deles (o TikTok não tem o índice e o cartão não a traz), o
    `BlingOrder`; sem ela também, fica com a pessoa (True). Só depois da `_nota_unica`."""
    cartoes = await pedidos_nos_cartoes(session, conversa, agora)
    outros = (set(pedidos) | cartoes) - _ids_do_pedido(conversa)
    datas = {p: pedidos.get(p) for p in outros}
    if faltam := [p for p, d in datas.items() if d is None]:
        linhas = await session.execute(
            select(BlingOrder.numeroloja, func.min(BlingOrder.data))
            .where(BlingOrder.numeroloja.in_(faltam))
            .group_by(BlingOrder.numeroloja)
        )
        datas.update(linhas.tuples().all())
    if any(d is None for d in datas.values()):
        return True
    data_pedido = await session.scalar(
        select(func.min(BlingOrder.data)).where(BlingOrder.numero == nf.pedido_bling)
    )
    if data_pedido is None or nf.emitida_em is None:
        return True
    return any(_dia(data_pedido) <= _dia(d) <= _dia(nf.emitida_em) for d in datas.values())


async def _a_cheia_do_bling(
    session: AsyncSession, conversa: AtendimentoConversa, code: str
) -> danfe.NfDoPedido:
    """D1: a cheia que falta no `nf_nota`, trazida do Bling (`nf_bling`). Levanta `NaoSai(code)`."""
    try:
        pedido = await danfe._pedido_bling_da_conversa(session, conversa)
        if pedido and await nf_bling.trazer_a_cheia(session, pedido):
            return await danfe.nf_da_conversa(session, conversa)
    except danfe.NfIndisponivel as e:
        raise NaoSai(e.code) from e
    raise NaoSai(code)


async def conferir_nf(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    agora: datetime | None = None,
    *,
    rascunho: AtendimentoRascunho | None = None,
) -> tuple[danfe.NfDoPedido, bytes]:
    """A nota cheia do pedido DESTA conversa e DESTE comprador, com o XML. Levanta `NaoSai`."""
    agora = agora or datetime.now(UTC)
    pedido_mkt = str(conversa.pedido_marketplace or "").strip()
    comprador = str(conversa.comprador_id or "").strip()
    if not pedido_mkt or not comprador or conversa.integration_id is None:
        raise NaoSai("sem_pedido_ou_comprador")
    if conversa.plataforma == "shopee":
        # O índice da Shopee (`buyer_user_id` = o `to_id` do chat): o pedido de
        # outro comprador, ou mais de um pedido dele na loja, seguram já aqui.
        dono = set(
            (
                await session.execute(
                    select(AtendimentoPedidoComprador.comprador_id).where(
                        AtendimentoPedidoComprador.integration_id == conversa.integration_id,
                        AtendimentoPedidoComprador.pedido == pedido_mkt,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not dono:
            raise NaoSai("comprador_nao_conferido")
        if dono != {comprador}:
            raise NaoSai("pedido_de_outro_comprador")
        pedidos = await pedidos_recentes_do_comprador(session, conversa, agora)
    else:
        pedidos = {}
    como = None
    if len(pedidos) > 1 or await pedidos_nos_cartoes(session, conversa, agora) - _ids_do_pedido(
        conversa
    ):
        como = await _pedido_definido_no_turno(session, conversa, rascunho, pedidos, agora)
        if como is None:
            raise NaoSai("varios_pedidos_do_comprador")
        logger.info("atendimento_nf_auto_pedido_definido", conversa_id=str(conversa.id), como=como)
    try:
        nf = await danfe.nf_da_conversa(session, conversa)
    except danfe.NfIndisponivel as e:
        if e.code not in ("nf_nao_chegou", "nf_so_embalagem"):
            raise NaoSai(e.code) from e
        nf = await _a_cheia_do_bling(session, conversa, e.code)
    if motivo := await _nota_unica(session, nf):
        raise NaoSai(motivo)
    if como == "cartao" and await _nota_depois_de_outro_pedido(
        session, conversa, nf, pedidos, agora
    ):
        raise NaoSai("varios_pedidos_do_comprador")
    # O pedido do Bling achado É o da conversa (nada de chave reserva).
    linhas = (
        await session.execute(
            select(BlingOrder.numeroloja, BlingOrder.documento_destinatario).where(
                BlingOrder.numero == nf.pedido_bling
            )
        )
    ).all()
    if not linhas or not {str(n or "").strip() for n, _ in linhas} <= _ids_do_pedido(conversa):
        raise NaoSai("pedido_do_bling_diferente")
    docs = {"".join(c for c in str(d or "") if c.isdigit()) for _, d in linhas}
    if docs == {""}:
        # Antes de 08/2026 o espelho não guardava o documento: vale o do pedido no Bling.
        docs = {await nf_bling.documento_no_bling(session, nf.pedido_bling)}
    if len(docs) != 1 or not next(iter(docs)):
        raise NaoSai("pedido_sem_documento")
    nota = await session.get(NfNota, nf.id)
    if nota is None or nota.pedido_bling != nf.pedido_bling:
        raise NaoSai("nf_sumiu")
    xml = bytes(nota.xml or b"")
    if motivo := conferir_xml(xml, nota):
        raise NaoSai(motivo)
    if _cpf_da_nf(xml) != next(iter(docs)):
        raise NaoSai("destinatario_diferente")
    # Por último (é ida à plataforma): o pedido é deste comprador e não foi
    # cancelado, ao vivo.
    dono, status = await pedido_na_plataforma(session, conversa)
    if dono != comprador:
        raise NaoSai("comprador_diferente_na_plataforma")
    if str(status or "").upper() in STATUS_CANCELADOS.get(conversa.plataforma, frozenset()):
        raise NaoSai("pedido_cancelado_na_plataforma")
    return nf, xml


# O pedido cancelado (ou voltando) na plataforma, que o Bling ainda não viu.
STATUS_CANCELADOS: dict[str, frozenset[str]] = {
    "shopee": frozenset({"CANCELLED", "IN_CANCEL", "TO_RETURN"}),
    "tiktok": frozenset({"CANCELLED"}),
}
# A nota cheia não passa disto do total do pedido (frete/arredondamento).
TETO_DO_TOTAL = Decimal("1.05")


async def _nota_unica(session: AsyncSession, nf: danfe.NfDoPedido) -> str | None:
    """Revisão de 28/10 (A1): a NF escolhida é a ÚNICA cheia do pedido, não passa do
    total e não é de antes do pedido — a NF de outro pedido do mesmo CPF (ligada
    antes de o pedido dele chegar ao espelho) ou a reemitida (o `nf_nota` não sabe
    do cancelamento) ficam com a pessoa."""
    pedido = (
        await session.execute(
            select(func.max(BlingOrder.total), func.min(BlingOrder.data)).where(
                BlingOrder.numero == nf.pedido_bling
            )
        )
    ).one()
    total, data_pedido = pedido
    notas = (
        await session.execute(
            select(NfNota.valor, NfNota.data_emissao, NfNota.xml).where(
                NfNota.pedido_bling == nf.pedido_bling,
                NfNota.situacao == danfe.SITUACAO_AUTORIZADA,
            )
        )
    ).all()
    cheias = [
        n
        for n in notas
        if danfe._eh_cheia(n.valor, total)
        and danfe._saida_normal(n.xml)
        and danfe._do_produto(n.xml)
    ]
    if len(cheias) != 1:
        return "mais_de_uma_nf_cheia"
    valor = Decimal(str(cheias[0].valor or 0))
    if total is None or valor > Decimal(str(total)) * TETO_DO_TOTAL:
        return "nf_acima_do_pedido"
    emitida = cheias[0].data_emissao
    if data_pedido is None or emitida is None or _dia(emitida) < _dia(data_pedido):
        return "nf_antes_do_pedido"
    return None


def _dia(quando: datetime):
    from zoneinfo import ZoneInfo

    return quando.astimezone(ZoneInfo("America/Sao_Paulo")).date()


def _ids_do_pedido(conversa: AtendimentoConversa) -> set[str]:
    """Os números com que o pedido DESTA conversa pode estar no `numeroloja` do Bling.

    Shopee/TikTok: o pedido da conversa. ML pós-venda: a conversa É o pacote
    (`externo_id`); o Bling guarda o pack ou o order (`dados.pack_id`/`order_id`).
    """
    ids = {str(conversa.pedido_marketplace or "").strip()}
    if conversa.plataforma == "ml" and conversa.canal == constantes.CANAL_POS_VENDA:
        dados = conversa.dados if isinstance(conversa.dados, dict) else {}
        ids |= {
            str(v).strip()
            for v in (conversa.externo_id, dados.get("pack_id"), dados.get("order_id"))
            if v
        }
    return {i for i in ids if i}


async def pedidos_nos_cartoes(
    session: AsyncSession, conversa: AtendimentoConversa, agora: datetime
) -> set[str]:
    """Os pedidos dos cartões de pedido da conversa na janela (de quais o comprador falou)."""
    linhas = (
        (
            await session.execute(
                select(AtendimentoMensagem.anexos).where(
                    AtendimentoMensagem.conversa_id == conversa.id,
                    AtendimentoMensagem.tipo == "pedido",
                    AtendimentoMensagem.created_at >= agora - JANELA_PEDIDOS,
                )
            )
        )
        .scalars()
        .all()
    )
    return {p for anexos in linhas for p in _pedidos_do_cartao(anexos)}


def _pedidos_do_cartao(anexos: Any) -> set[str]:
    """Os pedidos nos anexos de uma mensagem de cartão. PURA."""
    return {
        str(a["pedido"]).strip()
        for a in anexos or []
        if isinstance(a, dict) and a.get("tipo") == "pedido" and a.get("pedido")
    }


async def pedido_na_plataforma(
    session: AsyncSession, conversa: AtendimentoConversa
) -> tuple[str | None, str | None]:
    """(comprador, status) do pedido da conversa NA PLATAFORMA, agora (None = não deu).

    Shopee: `get_order_detail` com `buyer_user_id` (o `to_id` do chat) e o
    `order_status`. TikTok: o `user_id` do pedido (o mesmo do participante
    BUYER do chat) e o `status`. ML pós-venda: a conversa é a do pacote do
    pedido — o comprador é o dela (o ML bloqueia a mensagem do cancelado).
    """
    from app.models import Integration
    from app.services.atendimento import clientes

    if conversa.plataforma == "ml" and conversa.canal == constantes.CANAL_POS_VENDA:
        return str(conversa.comprador_id or "").strip() or None, None
    integration = await session.get(Integration, conversa.integration_id)
    if integration is None:
        return None, None
    pedido = str(conversa.pedido_marketplace or "").strip()
    try:
        cliente = await clientes.cliente_da_integracao(integration)
        if conversa.plataforma == "shopee":
            o = await cliente.get_order_buyer(pedido) or {}
            return str(o.get("buyer_user_id") or "").strip() or None, o.get("order_status")
        if conversa.plataforma == "tiktok":
            o = await cliente.get_order_detail(pedido) or {}
            return str(o.get("user_id") or "").strip() or None, o.get("status")
    except Exception as e:  # noqa: BLE001 — sem saber, não sai
        logger.info(
            "atendimento_nf_auto_comprador_indisponivel",
            conversa_id=str(conversa.id),
            erro=type(e).__name__,
        )
    return None, None


async def ja_enviada(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    *,
    chave: str,
    sha256: str,
    numero: str | None = None,
) -> bool:
    """Esta NF já saiu ou está saindo nesta conversa? Pela chave, pela mesma imagem/PDF
    ou (revisão de 28/10, B1: o desenho pode mudar num deploy) pelo NOME do anexo que
    o botão "NF" dá (`NF_<número>.pdf`, `.jpg` na conversa que não aceita PDF)."""
    achada = await session.scalar(
        select(AtendimentoMensagem.id)
        .where(
            AtendimentoMensagem.conversa_id == conversa.id,
            AtendimentoMensagem.status != constantes.MSG_FALHOU,
            or_(
                AtendimentoMensagem.payload["nf"]["chave"].astext == chave,
                AtendimentoMensagem.payload["foto"]["sha256"].astext == sha256,
                *(
                    AtendimentoMensagem.anexos.contains([{"nome": f"NF_{numero}.{ext}"}])
                    for ext in ("jpg", "pdf")
                    if numero
                ),
            ),
        )
        .limit(1)
    )
    return achada is not None


# ── O caminho (chamado pelo `ia._talvez_enviar`) ──────────────────────────


async def _travas_da_conversa(
    session: AsyncSession, conversa: AtendimentoConversa, rascunho: AtendimentoRascunho
) -> str | None:
    """As travas do envio sozinho que não dependem da NF (as do `ia._talvez_enviar`)."""
    from app.services.atendimento import agente_config, ia

    s = get_settings()
    if not s.atendimento_auto_ativo:
        return "auto_desligado"
    if not s.atendimento_nf_automatica:
        return "nf_automatica_desligada"
    if rascunho.status != constantes.RASCUNHO_PENDENTE:
        return "rascunho_nao_pendente"
    if (rascunho.fatos or {}).get(ia.FATO_PEDIDA_PELA_TELA):
        return "pedida_pela_tela"
    if motivo := motivo_do_rascunho(
        rascunho, texto_aprovado=aprovado_pelo_verificador(rascunho, agora=datetime.now(UTC))
    ):
        return motivo
    if not s.atendimento_agente_verificador:
        # Revisão de 28/10: com o verificador desligado, NENHUM rascunho do agente sai
        # sozinho — a NF também não.
        return "verificador_desligado"
    if (rascunho.confianca or 0.0) < ia.confianca_minima(True):
        return "confianca_baixa"
    await session.refresh(conversa)
    if (conversa.plataforma, conversa.canal) not in CAIXAS:
        return "caixa_sem_nf_automatica"
    if not conversa.aguardando_resposta:
        return "ja_respondida"
    if conversa.ia_pausada:
        return "ia_pausada"
    if conversa.atribuido_a is not None:
        return "atribuida"
    if conversa.sem_resposta_necessaria:
        return "sem_resposta_necessaria"
    if conversa.situacao in (constantes.CONVERSA_FECHADA, constantes.CONVERSA_BLOQUEADA):
        return "conversa_fechada_ou_bloqueada"
    if constantes.reclamacao_aberta(conversa.dados):
        return "reclamacao_aberta"
    # O chat preso no pedido da devolução (04/11/2026): a NF pedida pode ser da outra compra.
    if foco_devolucao.citou_outro_pedido(conversa):
        return "pedido_citado_outro"
    if conversa.plataforma in constantes.PLATAFORMAS_SEM_AUTO:
        return "plataforma_sem_auto"
    if constantes.motivo_canal_sem_envio(conversa.canal, conversa.plataforma, conversa.dados):
        return "canal_sem_envio"
    canal = (
        await session.get(AtendimentoCanal, conversa.canal_id, populate_existing=True)
        if conversa.canal_id is not None
        else None
    )
    if canal is None or canal.modo != constantes.MODO_AUTO:
        return "canal_fora_do_auto"
    if not agente_config.agente_ligado(s, canal):
        return "agente_desligado"
    # A régua dos assuntos do automático: o `nota_fiscal` marcado na loja.
    if CATEGORIA not in (canal.auto_categorias or []):
        return "assunto_nao_liberado"
    if CATEGORIA not in (canal.auto_agente or []):
        return "assunto_nao_liberado_agente"
    from app.services.atendimento import manual as manual_svc

    if CATEGORIA in manual_svc.ids_so_humano(await manual_svc.categorias_ativas(session)):
        return "assunto_so_humano"
    if ia.andamento_no_rascunho(rascunho, ia._etiquetas_da_conversa(conversa)):
        return "em_andamento"
    # O pedido claro, pelo turno do cliente que o rascunho responde.
    recentes = await ia._mensagens_recentes(session, conversa)
    gatilho = (
        await session.get(AtendimentoMensagem, rascunho.mensagem_gatilho_id)
        if rascunho.mensagem_gatilho_id is not None
        else None
    )
    if gatilho is None:
        return "sem_gatilho"
    ultima = await ia._ultima_do_cliente(session, conversa)
    if ultima is None or not ia._cobre(rascunho, ultima):
        # O cliente escreveu de novo depois do turno que este rascunho responde.
        return "turno_mudou"
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    # A foto, o vídeo ou o arquivo no turno (o defeito, o item errado) fica com a pessoa.
    if any(_midia(m) for m in rajada):
        return "pedido_nao_claro"
    textos = textos_do_turno(recentes, rajada)
    if not pedido_claro(textos) and not pedido_pelo_menu(recentes, gatilho):
        return "pedido_nao_claro"
    if await ia._motivos_humano_para_auto(session, conversa, rascunho, nf_automatica=True):
        return "caixa_humano"
    if await ia._pausa_humana_ate(session, conversa) is not None:
        return "pausa_humana"
    return None


async def talvez_enviar(
    session: AsyncSession, conversa: AtendimentoConversa, rascunho: AtendimentoRascunho
) -> bool:
    """Confere tudo e manda a NF + a frase. True = tentou o envio. Nunca levanta.

    Não sai → registra `nf:<motivo>` (o rascunho fica para a pessoa, com o
    "Anexar a NF" no cartão da sugestão).
    """
    from app.services.atendimento import enviar, foto, ia

    tentou = False
    try:
        try:
            motivo = await _travas_da_conversa(session, conversa, rascunho)
            if motivo is not None:
                raise NaoSai(motivo)
            nf, xml = await conferir_nf(session, conversa, rascunho=rascunho)
            pdf = await asyncio.to_thread(danfe.gerar_pdf, xml)
            anexo = await asyncio.to_thread(
                foto.validar_para_a_caixa, conversa, pdf, nf.nome_arquivo, foto.PDF
            )
            chave = danfe.ler_nota(xml).chave
            if await ja_enviada(
                session, conversa, chave=chave, sha256=anexo.sha256, numero=nf.numero
            ):
                raise NaoSai("nf_ja_enviada")
        except NaoSai as e:
            await ia._registrar_auto_envio(session, conversa, rascunho, f"nf:{e.code}")
            logger.info(
                "atendimento_nf_auto_segurada",
                conversa_id=str(conversa.id),
                rascunho_id=str(rascunho.id),
                motivo=e.code,
            )
            return False
        tentou = True
        try:
            imagem, texto = await enviar.enviar_nf_automatica(
                session,
                conversa,
                anexo,
                rascunho=rascunho,
                chave=chave,
                numero=nf.numero,
                legenda=legenda_do_envio(rascunho),
            )
        except enviar.EnvioRecusado as e:
            await ia._registrar_auto_envio(session, conversa, rascunho, f"nf:recusado:{e.code}")
            logger.info(
                "atendimento_nf_auto_recusada",
                conversa_id=str(conversa.id),
                rascunho_id=str(rascunho.id),
                code=e.code,
            )
            return True
        status = "enviado_nf" if imagem.status == constantes.MSG_ENVIADA else f"nf:{imagem.status}"
        await ia._registrar_auto_envio(session, conversa, rascunho, status)
        logger.info(
            "atendimento_nf_auto_enviada",
            conversa_id=str(conversa.id),
            rascunho_id=str(rascunho.id),
            nf_id=nf.id,
            imagem=imagem.status,
            texto=texto.status if texto is not None else None,
        )
        return True
    except Exception as e:  # noqa: BLE001 — a sugestão está salva; fica com a pessoa
        logger.warning(
            "atendimento_nf_auto_falhou",
            conversa_id=str(conversa.id),
            rascunho_id=str(rascunho.id),
            err=type(e).__name__,
        )
        await ia._desfazer(session, conversa, rascunho)
        try:
            await ia._registrar_auto_envio(session, conversa, rascunho, "nf:falha_interna")
        except Exception:  # noqa: BLE001
            await ia._desfazer(session, conversa, rascunho)
        return tentou
