"""A Caixa Humano (09/10/2026): ao lado da Caixa, só o que a IA não pode responder.

O dono: "criaremos ao lado da Caixa uma Caixa Humano, que virá quando a IA não
puder responder a questão — não consegue e tem que encaminhar para um humano —
e então vai aparecer ali na Caixa Humano só as que falta responder por um
humano que a IA não conseguiu".

A RÉGUA é a do `ia._gerar` (o que ela marca `precisa_humano`), SEM chamar o
modelo: o Groq tem 1.000 pedidos por dia e a triagem passa por toda conversa
esperando resposta. Então a Caixa Humano mostra o que a IA mandaria para
pessoa, com as mesmas peças (`ia.sinais_com_codigo`, `ia.pistas_de_categoria`,
`ia.em_aguardando_cancelamento`, `contexto.contexto_da_conversa`...). Se a
régua da IA mudar, muda aqui junto.

QUEM ENTRA (`no_escopo` / `escopo_sql`, os dois iguais): conversa esperando
resposta ("Falta responder"), não fechada, num canal que TEM resposta — as
plataformas da caixa (`PLATAFORMAS_CAIXA`) fora do Zap e do e-mail do Tuta
(`motivo_canal_sem_envio`). Ficam de fora: Zap, carrinho do site, comentário
das redes e — desde 13/10/2026 — TODO e-mail da ponte (`separa_email`: o
e-mail mora na aba E-mail, nunca na Caixa nem na Caixa Humano; o motivo
`e_mail` de `triar` não tem mais quem o alcance pela rodada).
A BLOQUEADA (a plataforma não deixa responder pelo DaVinci: a reclamação só
leitura, a avaliação que o ML não deixa responder, a janela do TikTok, o
pós-venda bloqueado do ML) é triada também, mas só entra com um motivo de
ESTADO (`HUMANO_DE_ESTADO`: reclamação, Ag. cancelamento, devolução, chamado,
avaliação ruim) — e leva junto o `bloqueada` ("responder na plataforma"):
quem resolve é uma pessoa, lá. Sem motivo de estado ela fica só na Caixa (a
IA também não responde bloqueada, mas não há o que responder por aqui).
SEM MENSAGEM DO CLIENTE também entra no escopo: a reclamação/devolução da
plataforma que só tem mensagem do sistema ou do mediador (09/10/2026: 16 da
Shopee, 8 do TikTok e 1 do ML esperando a loja) — o turno dela é a criação
da conversa (`turno_sql`), e ela entra pelo estado como qualquer outra.

OS MOTIVOS (`triar`, PURA — só códigos, `constantes.ORDEM_HUMANO`):
  estado do pedido/conversa —
    reclamacao       canal/etiqueta (ou secundária) Reclamação, reclamação
                     aberta da plataforma no contexto ou `claim_ids` do ML;
    ag_cancelamento  etiqueta (ou secundária) Ag. cancelamento ou o pedido
                     em 83955 (item 4: nunca sai sem pessoa — inclusive a
                     trava da Margem);
    devolucao        etiqueta (ou secundária) Devolução ou devolução no
                     contexto ("pedido com chamado ou devolução" do ia.py);
    chamado          chamado NÃO resolvido do pedido;
    avaliacao        o canal avaliação com nota 1–3 (`dados.estrelas`; sem a
                     nota, na dúvida, entra) ou avaliação pendente de nota
                     1–3 do pedido. A de 4–5 só entra por outro motivo (o
                     texto dela, o pedido não achado): o "obrigado pela
                     confiança" é das respostas prontas;
    e_mail           e-mail da ponte (`MOTIVO_EMAIL_SO_PESSOA`: a IA nunca
                     responde e-mail);
    pedido_nao_achado  fora da pergunta pré-venda, com nº de pedido que o
                     Bling não acha;
  texto do cliente (turno atual entre até 40 trocas, como no `_gerar`) —
    alerta / xingamento / atendente / instrucao  (`ia.sinais_com_codigo`);
    assunto          pista de assunto só de pessoa (troca, cancelamento,
                     defeito, reembolso, garantia, endereço, desconto — e os
                     do manual marcados `so_humano`); os códigos vão em
                     `assuntos`;
    sem_dado         o que ele escreveu desde a última resposta de PESSOA
                     pergunta rastreio/prazo de envio/NF e falta o dado (sem
                     pedido, sem código de rastreio, sem NF) — "lacuna sem
                     dado vira pessoa"; início do turno fora da leitura ou
                     demandas que não cabem no prompt de 6.000 caracteres
                     também exigem pessoa;
    so_anexo         esse trecho (a mesma rajada do `ia._gerar`, desde a
                     última resposta real da loja) não tem texto e traz
                     foto/vídeo/arquivo/áudio de verdade; menu e campanha
                     automáticos não separam foto + texto (16/10/2026);
  a IA —
    ia               a sugestão do turno atual (gatilho na última mensagem
                     do cliente ou depois), pendente ou bloqueada, marcou
                     precisa de pessoa, o validador reprovou ou veio sem
                     texto. Hoje a IA quase não gera sugestão: a régua NÃO
                     depende dela.
  E a IA PAUSADA na conversa: não é gravada — entra na hora, pela consulta
  (`caixa_humano_sql`), com o motivo `ia_pausada` (menos a bloqueada: ela só
  entra pelo estado).
  E A IA NÃO RESPONDEU (14/10/2026, o dono no piloto da Kia: "a caixa tem
  que responder mesmo; se não puder, manda pra Caixa Humano"): na loja da
  Caixa Humano em que a IA RESPONDE (o Automático — `LojasDaCaixa.da_ia`;
  com "todos" ou outro modo junto, a loja em Observar ou no Copiloto não
  leva: lá quem responde é pessoa), a conversa esperando resposta cujo
  turno (`turno_em_sql`: a última mensagem do cliente, ou a criação)
  passou de `ESPERA_IA_MIN` minutos entra com o motivo `ia_sem_resposta`
  ("A IA não respondeu"). Cobre o que nenhuma regra acima pega: a mensagem
  fora da janela de 7 dias da IA, o limite ou o erro do provedor, a
  sugestão barrada ou pendente que não saiu, a conversa que a IA nem
  pegou. Também não é gravado: é uma comparação de coluna na própria
  consulta (`ia_sem_resposta_sql`, a gêmea pura `ia_sem_resposta`), sem
  esperar rodada e sem consulta por linha — e acompanha a troca de modo da
  loja na hora. "Esperando" é o `aguardando_resposta` de sempre: a
  mensagem automática (o menu do Duoke, o cartão da Shopee) depois do
  cliente não é resposta; a da IA ou de pessoa é, e a conversa sai na
  hora. A bloqueada não (só pelo estado). O chip escreve "A IA não
  respondeu" só quando é o ÚNICO motivo (os outros já dizem por que ela
  não respondeu; a IA pausada também).
  E a FALHA: a triagem da conversa deu erro — grava o motivo `falha` ("não
  deu para triar: confira"). Na dúvida, mostra; e, com o `em` de agora, a
  rodada só tenta de novo na revisão de 30 min (quem falha sempre não fica
  na frente da fila em toda rodada).

O QUE NÃO É MOTIVO (fica só na Caixa): o turno só com o cartão do produto ou
do pedido (o cliente ainda não perguntou nada), a figurinha, o MODO da loja
(observar/humano é configuração da loja, não da pergunta — senão a Caixa
Humano viraria cópia do "Falta responder"; o modo escolhe as LOJAS que a
Caixa Humano mostra — "SÓ AS LOJAS NO AUTOMÁTICO", abaixo —, não os
motivos), ser Amazon, ou ter tido resposta de pessoa nos últimos 30 min (essas
são travas do envio automático — na loja no Automático, o que elas seguram
entra pela espera: `ia_sem_resposta`).
DE PROPÓSITO FORA (a diferença para o `ia._gerar`): os sinais do cartão
"Cliente" (`cliente.cartao_cliente` — avaliou mal, reclamação aberta em
OUTRA conversa do mesmo comprador). Ele consulta o ML ao vivo, e a régua de
desatualizada não acompanha as outras conversas do comprador; a reclamação
DESTA conversa e a avaliação ruim DESTE pedido já entram pelo estado.
Também não entra o assunto que só o MODELO escolheria: as pistas de texto
(`ia.pistas_de_categoria`) são a régua — e são largas de propósito.

NO CANAL COM O AGENTE (Claude, 20/10/2026, spec 6.6): o envio automático
consulta esta triagem (`ia._motivos_humano_para_auto`), então ela decide IGUAL ao
rascunho do agente — senão a pista de assunto continuaria mandando para
pessoa o que o agente orienta. `triar(..., agente=True)`
(`_triar_do_agente`): o estado e os sinais ficam; o assunto (pista ou
opção do menu) não é motivo; os gatilhos de código da régua "ação de
pessoa" (`agente.acao_pessoa.gatilhos`, a mesma função pura do rascunho)
viram o motivo `acao_pessoa`, com os códigos em `assuntos`; `sem_dado` e
`so_anexo` seguem a 6.2 (o agente pergunta o pedido, orienta o recebimento;
o anexo só vira pessoa depois de a loja pedir foto/vídeo); `ia` vem do
rascunho do agente. `triar_conversa` lê o canal (`ia._agente_no_canal`) e,
com o agente, o estado de postagem, as recusas aprovadas e a UF restrita.
Sem o agente, a régua é EXATAMENTE a de antes. VERSAO 6 retria tudo; a 7
(21/10/2026) também: no canal com o agente, o pedido de atendente segue a
régua dele (`agente.acao_pessoa.pedido_de_pessoa`, decisão do dono: o agente
é o atendente — pessoa só com insistência sem nada novo, irritação, recusa do
virtual ou a pessoa oferecida aceita).

SÓ AS LOJAS NO AUTOMÁTICO (14/10/2026, decisão do dono: "a Caixa Humano só
para as lojas que estão automáticas"): a Caixa Humano — a lista
`?caixa=humano`, o número da aba e os do /resumo (total, por plataforma, por
loja) — só conta a conversa de loja num modo de `modos_da_caixa()` (padrão
`auto`; a chave `atendimento_humano_modos` muda, "todos" = como antes). As
lojas em `observar` o Duoke responde: a Caixa Humano delas era cópia do
trabalho de lá (115 conversas, a aba em 99+). QUAL LOJA (`LojasDaCaixa.tem`
e `loja_no_modo_sql`): a conversa com canal vale pelo modo DELE; a sem canal
(reclamação, avaliação — a plataforma não tem caixa para elas) vale se ALGUM
canal da mesma integração está no modo; sem canal e sem integração (Amazon
sem conta, loja apagada), não entra. Os canais e as integrações no modo são
lidos UMA vez por pedido (`lojas_da_caixa`, ~85 canais) e vão como lista na
consulta — não como subconsulta: o /resumo já passava do custo em que o
Postgres liga o JIT, e os dois `IN (SELECT …)` mais que triplicavam as
funções que o JIT compila (+180 ms ou mais em produção, a cada 30 s em cada
aba aberta). O /resumo também roda sem JIT (`SET LOCAL jit = off`, no router).
A TRIAGEM não muda (o cron tria todas as lojas): pôr a loja no Automático
faz as conversas dela aparecerem na hora, sem esperar rodada. E o CHIP do
motivo na Caixa (`triagem_da_linha_sql`) e a faixa na conversa continuam em
TODA loja: dizem a quem responde pelo Duoke por que a IA não responderia ali
— informação, não fila; só a Caixa Humano filtra. O `humano.na_caixa` da
linha diz se ela está na Caixa Humano: fora (loja fora dos modos), a tela
escreve "Precisa de pessoa", não "Caixa Humano".

A ORDEM DA LISTA (14/10/2026, o dono: "tem que estar com a mais recente lá
em cima e não embaixo"): a lista `?caixa=humano` vem pelo TURNO, o mais
novo primeiro (`turno_em_sql` desc, o id desempata), com qualquer filtro —
o cursor do "carregar mais" é `turno:<ISO>|<id>` (routers/atendimento). A
Caixa e os filtros dela continuam como eram.

ONDE FICA: `atendimento_conversas.dados.humano` =
    {"v": VERSAO, "turno": <epoch de ultima_do_cliente_em (ou da criação)>,
     "em": <epoch do cálculo>, "motivos": [...], "assuntos": [...]}
Só códigos — nenhum texto de comprador nem o motivo escrito pelo modelo. O
`turno` é escrito e comparado pelo MESMO SQL (`turno_sql`: to_jsonb(extract
(epoch from coalesce(ultima_do_cliente_em, created_at)))): igualdade exata,
sem formatar data em Python e sem conversão de tipo que possa derrubar a
lista. Cliente escreveu de novo = turno diferente = a conversa sai da Caixa
Humano até ser triada de novo (na dúvida, não mostra; ela nunca sai da Caixa).

O CRON (`atendimento_humano`, a cada minuto; `worker.atendimento_humano`):
uma rodada por vez (trava no Redis), até `MAX_POR_RODADA` conversas
DESATUALIZADAS (`desatualizada_sql`: sem cálculo, versão velha, turno
diferente, etiqueta mais nova que o cálculo, sugestão da IA mexida depois
dele, ou cálculo com mais de 30 min — a rede de segurança para chamado,
Bling e devolução, que mudam fora do sync), as de turno novo primeiro,
depois pelo prazo. Grava com UM UPDATE protegido (`gravar_triagem`):
jsonb_set (não apaga as outras chaves de `dados`), na linha travada com
FOR NO KEY UPDATE SKIP LOCKED (a que o sync ou a tela estão mexendo fica
para a próxima rodada) e só se `ultima_do_cliente_em` ainda é a que foi lida
(mensagem nova no meio = resultado descartado). Commit por conversa: a trava
da linha dura só o UPDATE. O log leva só contagens.

ESCRITA PERDIDA (aceita): o `gravar.upsert_conversa` junta `dados` a partir
da cópia carregada antes; se o nosso UPDATE cair entre essa leitura e o
flush do sync, a chave some (ou volta a antiga). Conserta sozinho: a régua
de desatualizada recalcula na rodada seguinte (no pior caso, em 30 min).

Nunca chama o modelo nem a rede: só lê o banco do DaVinci e grava o cache.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter, defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import (
    DateTime,
    Text,
    and_,
    case,
    cast,
    exists,
    extract,
    false,
    func,
    literal,
    literal_column,
    null,
    or_,
    select,
    text,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

import app.db as _db
from app.config import get_settings
from app.models import (
    AtendimentoCanal,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoRascunho,
)
from app.redis_client import redis
from app.services.atendimento import contexto as contexto_svc
from app.services.atendimento import foco_devolucao, ia, separa_email
from app.services.atendimento import manual as manual_svc
from app.services.atendimento.constantes import (
    ACAO_AG_CANCELAMENTO,
    ACAO_ANALISAR_EVIDENCIA,
    ACOES_PESSOA,
    CANAL_AVALIACAO,
    CANAL_PERGUNTA,
    CANAL_RECLAMACAO,
    CATEGORIAS_INFO,
    CONVERSA_BLOQUEADA,
    CONVERSA_FECHADA,
    ETIQUETA_AG_CANCELAMENTO,
    ETIQUETA_DEVOLUCAO,
    ETIQUETA_RECLAMACAO,
    HUMANO_ACAO_PESSOA,
    HUMANO_AG_CANCELAMENTO,
    HUMANO_ASSUNTO,
    HUMANO_ATENDENTE,
    HUMANO_AVALIACAO,
    HUMANO_BLOQUEADA,
    HUMANO_CHAMADO,
    HUMANO_DE_ESTADO,
    HUMANO_DEVOLUCAO,
    HUMANO_EMAIL,
    HUMANO_FALHA,
    HUMANO_IA,
    HUMANO_IA_PAUSADA,
    HUMANO_IA_SEM_RESPOSTA,
    HUMANO_OFERTA_BRINDE,
    HUMANO_PEDIDO_NAO_ACHADO,
    HUMANO_RECLAMACAO,
    HUMANO_SEM_DADO,
    HUMANO_SO_ANEXO,
    MODO_AUTO,
    MODOS,
    MOTIVO_EMAIL_SO_PESSOA,
    NOTA_BAIXA_AVALIACAO,
    ORDEM_HUMANO,
    PLATAFORMAS_CAIXA,
    RASCUNHO_BLOQUEADO,
    RASCUNHO_PENDENTE,
    e_cartao_do_comprador,
    motivo_canal_sem_envio,
    reclamacao_aberta,
    rotulo_acao_pessoa,
    rotulo_humano,
)

logger = structlog.get_logger()

# Muda quando a RÉGUA muda: a rodada recalcula tudo o que foi gravado com outra.
# 2 (09/10/2026, revisão): pistas de assunto mais largas, a avaliação de nota
# alta fora, a bloqueada pelo estado, a foto depois do robô, o motivo `falha`.
# 3 (16/10/2026): menu não corta texto/foto; IA atendente segue a régua da geração.
# 6 (20/10/2026): no canal com o AGENTE, a régua "ação de pessoa" (spec 6.6).
# 7 (21/10/2026): no canal com o AGENTE, pedir atendente não é motivo por si (a
# régua do pedido de pessoa do agente, `acao_pessoa.pedido_de_pessoa`).
# 8 (23/10/2026): no canal com o agente, as decisões D1–D3 do dono — o "responde e marca"
# (a conversa respondida com a ação pendente continua aqui: `pos_envio_vale`), o chamado
# da entrega na Shopee só com a condição dele e o "6" do menu que não é insistência.
# 9 (03/11/2026, itens 2, 7, 9 e 10 da análise de 31/10–02/11): a contestação da decisão da
# loja e a ameaça de escalar (pessoa), o D1 na disputa e no defeito da devolução aberta, as
# etiquetas (Abrir chamado da entrega, Ag. cancelamento, evidência com o recibo) e a
# prioridade da evidência recebida.
# 10 (03/11/2026, revisão cruzada do an0311): a etiqueta continua até a PESSOA agir — o Abrir
# chamado (entrega) da marca no turno seguinte e o turno depois do recibo da evidência
# (`acao_pessoa.etiquetas_que_continuam`, `acao_pessoa.depois_do_recibo`).
VERSAO = 10
# A chave em `atendimento_conversas.dados`.
CHAVE = "humano"
# Conversas por rodada do cron (o recálculo inicial, ~500, leva umas 3).
MAX_POR_RODADA = 200
# A rede de segurança: o que muda fora do sync (chamado, Bling, devolução).
REVISAO = timedelta(minutes=30)
# A rodada para antes do `timeout` do cron (120 s): o que sobrar fica para a próxima.
ORCAMENTO_S = 90.0
# Trava da rodada (por schema). Folga sobre o `timeout` do cron.
RODADA_TTL_S = 150
_CHAVE_RODADA = "atendimento:humano:rodada:{}"
# Os modos de loja que a Caixa Humano mostra quando a chave
# `atendimento_humano_modos` está vazia (14/10/2026, decisão do dono: só as
# lojas no Automático). "todos" na chave = toda loja (como antes).
MODOS_PADRAO: tuple[str, ...] = (MODO_AUTO,)
MODOS_TODOS = "todos"
# "Ou responde ou vai para pessoa" (14/10/2026): quanto a IA tem, depois da
# última mensagem do cliente, para responder na loja nos modos da Caixa
# Humano. A rajada espera 90 s de silêncio, o modelo leva segundos e o cron
# roda a cada minuto: com folga, ela respondeu antes disso.
ESPERA_IA_MIN = 10
ESPERA_IA = timedelta(minutes=ESPERA_IA_MIN)
# A Caixa Humano só mostra o turno dos últimos 7 dias (26/10/2026, o Eduardo:
# "por que ainda marca 25 na barbosa?" — 21 eram conversas paradas desde
# 22/09): a mesma janela do número do Duoke (`pendente.JANELA_DO_NUMERO`). A
# mais velha continua no "Falta responder" da Caixa; o cliente escrevendo de
# novo, ela volta.
JANELA_CAIXA = timedelta(days=7)
# Os motivos que a CONSULTA põe (não são gravados): a tela os junta no fim.
_MOTIVOS_DA_CONSULTA = frozenset({HUMANO_IA_SEM_RESPOSTA, HUMANO_IA_PAUSADA})

# O anexo "de verdade" (não o cartão do produto/pedido, não a figurinha — que
# a leitura grava com o rótulo como texto).
TIPOS_ANEXO = ("imagem", "video", "arquivo", "audio")
# Os assuntos em que "sem pedido/sem dado" quer dizer "não dá para responder".
_CATEGORIAS_DE_PEDIDO = ("rastreio", "prazo_envio", "nota_fiscal")

_JSON_LISTA_VAZIA = literal_column("'[]'::jsonb", type_=JSONB)
_JSON_OBJETO_VAZIO = literal_column("'{}'::jsonb", type_=JSONB)

# O canal com o AGENTE (Claude, 20/10/2026, spec 6.6): a Caixa Humano decide
# IGUAL ao rascunho dele — o assunto não manda para pessoa, a régua "ação de
# pessoa" manda (`agente.acao_pessoa.gatilhos`, a MESMA função pura). Os
# gatilhos de código entram com `HUMANO_ACAO_PESSOA`; os códigos deles
# (`segurar_envio`, `enviar_arquivo_nf`...) vão em `assuntos`.


@dataclass(frozen=True)
class Triagem:
    """O que a triagem decidiu: os motivos (na ordem de `ORDEM_HUMANO`) e os assuntos."""

    motivos: tuple[str, ...] = ()
    assuntos: tuple[str, ...] = ()
    # D1 (23/10/2026, "responde e marca"): os motivos que a resposta informativa do agente
    # pode deixar para DEPOIS do envio (a devolução/reclamação aberta e a ação dela) — só
    # o envio sozinho os lê (`ia._motivos_humano_para_auto`); nunca gravado.
    marca: tuple[str, ...] = ()
    # D1: a conversa já respondida pelo agente com a ação pendente (`pos_envio_vale`) —
    # gravado no cálculo ("pos_envio": true) para a tela dizer "respondida pela IA".
    pos_envio: bool = False
    # Item 9 da análise de 31/10–02/11 (o dono, 03/11/2026): a evidência que a loja pediu
    # chegou ("Analisar foto ou vídeo") — a conversa vai para o TOPO da Caixa Humano
    # (gravado no cálculo, "prioridade": true; a lista ordena por ele antes do turno).
    prioridade: bool = False

    @property
    def para_pessoa(self) -> bool:
        return bool(self.motivos)


# ── A régua (pura) ────────────────────────────────────────────────────────


# ── D1: o "responde e marca" (decisão do dono, 23/10/2026 ~12:40) ───────────
#
# A resposta informativa do agente com a devolução/reclamação aberta na plataforma sai
# sozinha (`agente.acao_pessoa.responde_e_marca_do_turno`) e a conversa CONTINUA na Caixa
# Humano com a etiqueta da ação (aprovar/recusar na Central do Vendedor). Sem isto, a
# resposta tirava a conversa da fila ("esperando resposta" = o cliente falou por último) e
# a ação se perdia. O envio grava `dados.humano_pos_envio` = {"turno": <o epoch do turno
# respondido, como `turno_sql`>, "ate": <epoch do envio + `FOLGA_POS_ENVIO`>, "acoes":
# [...], "rascunho": "<id>"} (`marcar_pos_envio`); a conversa entra no escopo enquanto
# (`pos_envio_vale` / `pos_envio_sql`): o turno é o mesmo (o cliente não escreveu de novo
# — se escrever, ela volta pela fila de sempre), ninguém da loja respondeu depois (a
# `ultima_da_loja_em` até o "ate": a resposta de pessoa tira) e não foi marcada "não
# precisa responder". Fechar a conversa também tira (o escopo). Ela só aparece com motivo
# do cálculo do turno (a devolução/reclamação ainda aberta): a espera da IA e a IA pausada
# só valem para quem espera resposta.
CHAVE_POS_ENVIO = "humano_pos_envio"
# A folga do "ate" sobre a hora do envio: a sincronização pode regravar a hora da mensagem
# do agente com o relógio da plataforma, segundos depois.
FOLGA_POS_ENVIO = timedelta(minutes=2)


def _epoch_de(valor: datetime | None) -> float | None:
    valor = _utc(valor)
    return None if valor is None else valor.timestamp()


def pos_envio_vale(conversa: Any) -> bool:
    """A marca do "responde e marca" vale agora (ver acima)? PURA — a gêmea de `pos_envio_sql`."""
    dados = conversa.dados if isinstance(getattr(conversa, "dados", None), dict) else {}
    marca = dados.get(CHAVE_POS_ENVIO)
    if not isinstance(marca, dict) or getattr(conversa, "sem_resposta_necessaria", False):
        return False
    turno = _epoch_de(
        getattr(conversa, "ultima_do_cliente_em", None) or getattr(conversa, "created_at", None)
    )
    ate = marca.get("ate")
    if turno is None or not isinstance(marca.get("turno"), (int, float)):
        return False
    if abs(float(marca["turno"]) - turno) > 1e-6:
        return False
    loja = _epoch_de(getattr(conversa, "ultima_da_loja_em", None))
    return loja is None or (isinstance(ate, (int, float)) and loja <= float(ate))


def no_escopo(conversa: Any) -> bool:
    """A conversa pode estar na Caixa Humano? PURA — a gêmea de `escopo_sql`."""
    if not conversa.aguardando_resposta and not pos_envio_vale(conversa):
        return False
    # A bloqueada entra no escopo: a régua decide (só pelo estado — `triar`).
    if conversa.situacao == CONVERSA_FECHADA:
        return False
    # O e-mail da ponte mora na aba E-mail (13/10/2026): nunca na Caixa Humano.
    if separa_email.e_conversa_de_email(conversa):
        return False
    sem_envio = motivo_canal_sem_envio(conversa.canal, conversa.plataforma, conversa.dados)
    return conversa.plataforma in PLATAFORMAS_CAIXA and sem_envio is None


def _etiquetas(conversa: Any) -> set[str]:
    """A etiqueta e as secundárias (indicador pequeno) da conversa."""
    saida = {e for e in (conversa.etiquetas_secundarias or []) if isinstance(e, str)}
    if conversa.etiqueta:
        saida.add(conversa.etiqueta)
    return saida


def _rajada(recentes: Sequence[Any], gatilho: Any | None) -> list[Any]:
    """O mesmo turno de resposta real da IA, ignorando menu e campanhas."""
    return ia.rajada_do_cliente(recentes, gatilho)


def _depois_da_loja(recentes: Sequence[Any], gatilho: Any | None) -> list[Any]:
    """O mesmo turno que a IA usa para identificar só anexo (16/10/2026)."""
    return ia.rajada_do_cliente(recentes, gatilho)


def _avaliacao_ruim(conversa: Any) -> bool:
    """O canal avaliação com nota baixa (1–3). Sem a nota (não devia faltar): na dúvida, entra."""
    if conversa.canal != CANAL_AVALIACAO:
        return False
    dados = conversa.dados if isinstance(conversa.dados, dict) else {}
    estrelas = dados.get("estrelas")
    if isinstance(estrelas, bool) or not isinstance(estrelas, int):
        return True
    return estrelas <= NOTA_BAIXA_AVALIACAO


# A pergunta da 1–3★ que a automação mandou no chat (29/10/2026, Eduardo: "um 3
# abaixo tem que ter ali a questão perguntar e tentar entender melhor o porquê
# dessa nota"): a resposta do comprador é para a EQUIPE — o motivo `avaliacao`
# (a Caixa Humano na loja no Automático; a IA não responde sozinha, `ia.
# _motivos_humano_para_auto`). Só pela marca do motor (`payload.automacao`).
# Vale por 7 dias (a janela de mensagem da Shopee). Sem subir o VERSAO:
# nenhuma conversa tem essa marca antes desta versão.
CODIGO_PERGUNTA_AVALIACAO = "shopee_avaliacao_ruim"
JANELA_PERGUNTA_AVALIACAO = timedelta(days=7)


def pergunta_da_avaliacao_ruim(recentes: Sequence[Any], agora: datetime | None = None) -> bool:
    """A loja mandou, nas últimas trocas e nos últimos 7 dias, a pergunta automática
    da avaliação 1–3★? PURA (com `agora`; sem ele, o relógio)."""
    agora = _utc(agora) or datetime.now(UTC)
    for m in recentes or ():
        payload = getattr(m, "payload", None)
        marca = payload.get("automacao") if isinstance(payload, dict) else None
        if not (isinstance(marca, dict) and marca.get("codigo") == CODIGO_PERGUNTA_AVALIACAO):
            continue
        em = _utc(getattr(m, "enviada_em", None) or getattr(m, "created_at", None))
        if em is None or agora - em <= JANELA_PERGUNTA_AVALIACAO:
            return True
    return False


def _falta_dado(pistas: Sequence[str], ctx: dict, pedido_nao_achado: bool) -> bool:
    """Pergunta de rastreio/prazo/NF sem o dado para responder ("lacuna sem dado")."""
    pede = [p for p in pistas if p in _CATEGORIAS_DE_PEDIDO]
    if not pede:
        return False
    if ctx.get("pedido") is None:
        # Com nº de pedido que o Bling não acha, o "pedido não achado" já diz.
        return not pedido_nao_achado
    if "rastreio" in pede and not (ctx.get("logistica") or {}).get("rastreio"):
        return True
    return "nota_fiscal" in pede and not (ctx.get("nota_fiscal") or {}).get("numero")


def _so_anexo(rajada: Sequence[Any]) -> bool:
    """O trecho do cliente não tem texto e traz foto/vídeo/arquivo/áudio de verdade."""
    if not rajada or any((m.texto or "").strip() for m in rajada):
        return False
    return any(
        (m.tipo or "") in TIPOS_ANEXO and not e_cartao_do_comprador(getattr(m, "payload", None))
        for m in rajada
    )


def _utc(valor: datetime | None) -> datetime | None:
    if valor is None:
        return None
    return valor if valor.tzinfo else valor.replace(tzinfo=UTC)


def ia_sem_resposta(conversa: Any, agora: datetime) -> bool:
    """A IA passou da espera (`ESPERA_IA`) nesta conversa? PURA — a gêmea de `ia_sem_resposta_sql`.

    Só o tempo e a bloqueada (que só entra pelo estado): o escopo (esperando
    resposta, canal com resposta) e a loja nos modos ficam com quem chama,
    como na consulta (`caixa_humano_sql`, `para_tela`).
    """
    if conversa.situacao == CONVERSA_BLOQUEADA:
        return False
    # D1 (23/10/2026): a conversa respondida pelo agente com a ação pendente
    # (`pos_envio_vale`) não espera a IA.
    if not getattr(conversa, "aguardando_resposta", True):
        return False
    turno = _utc(conversa.ultima_do_cliente_em or getattr(conversa, "created_at", None))
    return turno is not None and turno <= agora - ESPERA_IA


def na_janela(conversa: Any, agora: datetime) -> bool:
    """O turno está na janela da Caixa Humano (`JANELA_CAIXA`)? PURA — a gêmea do
    corte em `caixa_humano_sql` (o mesmo turno: `turno_em_sql`)."""
    turno = _utc(conversa.ultima_do_cliente_em or getattr(conversa, "created_at", None))
    return turno is not None and turno > agora - JANELA_CAIXA


def sugestao_do_turno(momento: datetime | None, ultima_do_cliente_em: datetime | None) -> bool:
    """A sugestão responde o turno ATUAL? PURA — a régua de `_sugestao_do_turno` (o motivo `ia`).

    `momento` = a hora do gatilho (a mensagem do cliente que ela responde;
    sem ele, a hora em que ela nasceu — `momento_da_sugestao_sql`). Sem
    mensagem do cliente na conversa, não há turno para responder.
    """
    momento, ultima = _utc(momento), _utc(ultima_do_cliente_em)
    return momento is not None and ultima is not None and momento >= ultima


def sugestao_pede_pessoa(sugestao: Any | None) -> bool:
    """A sugestão da IA (do turno) mandou para pessoa? PURA."""
    if sugestao is None or sugestao.status not in (RASCUNHO_PENDENTE, RASCUNHO_BLOQUEADO):
        return False
    return (
        bool(sugestao.precisa_humano)
        or not sugestao.validador_ok
        or not (sugestao.texto or "").strip()
    )


def triar(
    conversa: Any,
    recentes: Sequence[Any],
    ctx: dict,
    *,
    so_humano: Collection[str],
    sugestao: Any | None = None,
    gatilho: Any | None = None,
    ia_e_o_atendente: bool = False,
    agente: bool = False,
    postado: str | None = None,
    chaves_ativas: Collection[str] = (),
    uf_restrita: bool = False,
    agora: datetime | None = None,
) -> Triagem:
    """Os motivos para PESSOA desta conversa (ver o topo). PURA: sem banco, sem modelo, sem rede.

    `recentes` = as últimas trocas, da mais antiga para a mais nova (sem as
    que falharam e sem nota interna — `ia._mensagens_recentes`); `ctx` =
    `contexto.contexto_da_conversa`; `so_humano` = os assuntos só de pessoa
    (`manual.ids_so_humano`); `sugestao` = a sugestão da IA do turno atual
    (ou None); `gatilho` = a última mensagem do cliente.

    `agente` = o canal está com o AGENTE (`ia._agente_no_canal`): a régua
    dele (`_triar_do_agente`), com `postado`, `chaves_ativas` e
    `uf_restrita` lidos por `triar_conversa`. Sem o agente, EXATAMENTE a
    régua de antes (esses três nem são lidos). `agora` (item 22 da auditoria ao
    vivo, 22/10/2026) = o relógio da entrega atrasada da régua do agente; None =
    agora (o legado não o lê).
    """
    if agente:
        return _triar_do_agente(
            conversa,
            recentes,
            ctx,
            sugestao=sugestao,
            gatilho=gatilho,
            ia_e_o_atendente=ia_e_o_atendente,
            postado=postado,
            chaves_ativas=chaves_ativas,
            uf_restrita=uf_restrita,
            agora=agora,
        )
    motivos: set[str] = set()
    etiquetas = _etiquetas(conversa)
    pedido = ctx.get("pedido")

    # ── Estado do pedido e da conversa ──
    if (
        conversa.canal == CANAL_RECLAMACAO
        or ETIQUETA_RECLAMACAO in etiquetas
        or ia._reclamacoes_abertas(ctx)
        or reclamacao_aberta(conversa.dados)
    ):
        motivos.add(HUMANO_RECLAMACAO)
    if ETIQUETA_AG_CANCELAMENTO in etiquetas or ia.em_aguardando_cancelamento(pedido):
        motivos.add(HUMANO_AG_CANCELAMENTO)
    if ETIQUETA_DEVOLUCAO in etiquetas or ctx.get("devolucoes"):
        motivos.add(HUMANO_DEVOLUCAO)
    if ctx.get("chamados"):
        motivos.add(HUMANO_CHAMADO)
    if (
        _avaliacao_ruim(conversa)
        or any(n <= NOTA_BAIXA_AVALIACAO for n in ia._avaliacoes_pendentes(ctx))
        or pergunta_da_avaliacao_ruim(recentes, agora)
    ):
        motivos.add(HUMANO_AVALIACAO)
    if motivo_canal_sem_envio(conversa.canal, conversa.plataforma, conversa.dados) == (
        MOTIVO_EMAIL_SO_PESSOA
    ):
        motivos.add(HUMANO_EMAIL)
    nao_achado = bool(
        conversa.canal != CANAL_PERGUNTA
        and (conversa.pedido_marketplace or "").strip()
        and pedido is None
    )
    if nao_achado:
        motivos.add(HUMANO_PEDIDO_NAO_ACHADO)

    # ── O que o cliente escreveu ──
    rajada = _rajada(recentes, gatilho)
    textos_cliente = [m.texto for m in rajada if m.texto]
    sinais = {codigo for codigo, _frase in ia.sinais_com_codigo(textos_cliente)}
    if ia_e_o_atendente:
        sinais.discard(HUMANO_ATENDENTE)
        if ia.insistiu_em_pessoa(recentes):
            sinais.add(HUMANO_ATENDENTE)
    motivos.update(sinais)
    assuntos = list(
        dict.fromkeys(
            p for t in textos_cliente for p in ia.pistas_de_categoria(t) if p in so_humano
        )
    )
    assuntos = list(dict.fromkeys([*assuntos, *ia.assuntos_sensiveis_do_menu(recentes, gatilho)]))
    if assuntos:
        motivos.add(HUMANO_ASSUNTO)
    if ia.turno_incompleto(recentes, gatilho):
        motivos.add(HUMANO_SEM_DADO)
    pistas = ia.pistas_de_categoria(" ".join(m.texto or "" for m in rajada))
    if ia.nf_antes_da_compra(
        [m.texto or "" for m in rajada],
        pedido=pedido,
        pedido_informado=bool(conversa.pedido_marketplace),
    ):
        pistas = [p for p in pistas if p != "nota_fiscal"]
    if _falta_dado(pistas, ctx, nao_achado):
        motivos.add(HUMANO_SEM_DADO)
    if ia.nf_exige_pessoa([m.texto or "" for m in rajada]):
        motivos.add(HUMANO_SEM_DADO)
    if any(
        ia.instrucao_de_recebimento(m.texto or "") or ia.duvida_de_remetente(m.texto or "")
        for m in rajada
    ):
        motivos.add(HUMANO_SEM_DADO)
    if _so_anexo(rajada) or _so_anexo(_depois_da_loja(recentes, gatilho)):
        motivos.add(HUMANO_SO_ANEXO)

    # ── A sugestão da IA ──
    if sugestao_pede_pessoa(sugestao):
        motivos.add(HUMANO_IA)

    # ── A bloqueada: só pelo estado, e "responder na plataforma" junto ──
    if conversa.situacao == CONVERSA_BLOQUEADA:
        if not motivos & HUMANO_DE_ESTADO:
            return Triagem()
        motivos.add(HUMANO_BLOQUEADA)

    return Triagem(motivos=tuple(m for m in ORDEM_HUMANO if m in motivos), assuntos=tuple(assuntos))


def _triar_do_agente(
    conversa: Any,
    recentes: Sequence[Any],
    ctx: dict,
    *,
    sugestao: Any | None,
    gatilho: Any | None,
    ia_e_o_atendente: bool,
    postado: str | None,
    chaves_ativas: Collection[str],
    uf_restrita: bool,
    agora: datetime | None = None,
) -> Triagem:
    """A régua da Caixa Humano no canal com o AGENTE (spec 6.6, 20/10/2026). PURA.

    Decide igual ao rascunho do agente (`ia.conferir_saida(agente=True)` +
    `acao_pessoa`), no que o CÓDIGO decide sem o modelo:
      • o ESTADO fica (reclamação, Ag. cancelamento, devolução, chamado,
        avaliação ruim, e-mail) e os SINAIS do texto também (alerta,
        xingamento, atendente — pela régua do pedido de pessoa do agente,
        `acao_pessoa.sinais_do_agente` (21/10/2026; `ia_e_o_atendente` não
        muda mais nada aqui) —, instrução);
      • o assunto não manda: nem a pista de assunto só de pessoa nem a opção
        sensível do menu viram `assunto` (no agente elas viram a orientação
        do assunto, spec 6.2);
      • os gatilhos de código da régua 6.3 (`acao_pessoa.gatilhos`, a MESMA
        função do rascunho) viram `acao_pessoa`, com os códigos em `assuntos`;
      • `sem_dado` só pelo turno maior que o contexto seguro: rastreio/NF sem
        o dado, o pedido não achado no Bling, a instrução de recebimento e o
        remetente o agente pergunta ou orienta — ou vira ação de pessoa
        (`enviar_arquivo_nf`, `dado_indisponivel`);
      • `so_anexo` só depois de a loja pedir foto/vídeo (a ação
        `analisar_evidencia`); sem o pedido, o agente pergunta como ajudar;
      • `ia` = o rascunho do turno (o do agente) mandou para pessoa.
    Os sinais do cartão Cliente ficam de fora, como na régua de sempre.
    """
    from app.services.atendimento.agente import acao_pessoa

    motivos: set[str] = set()
    etiquetas = _etiquetas(conversa)
    pedido = ctx.get("pedido")

    # ── Estado do pedido e da conversa (o mesmo da régua de sempre) ──
    # Item 32 da auditoria ao vivo (22/10/2026, 3c): a devolução já aberta na
    # plataforma sem nada para a loja decidir e o turno que só pergunta o andamento
    # (`acao_pessoa.devolucao_de_rotina`, com a chave) não é estado de pessoa — igual
    # ao rascunho do agente (o gatilho 3 e o andamento).
    rotina = acao_pessoa.devolucao_de_rotina(conversa, ctx, recentes, gatilho)
    if not rotina and (
        conversa.canal == CANAL_RECLAMACAO
        or ETIQUETA_RECLAMACAO in etiquetas
        or ia._reclamacoes_abertas(ctx)
        or reclamacao_aberta(conversa.dados)
    ):
        motivos.add(HUMANO_RECLAMACAO)
    if ETIQUETA_AG_CANCELAMENTO in etiquetas or ia.em_aguardando_cancelamento(pedido):
        motivos.add(HUMANO_AG_CANCELAMENTO)
    if not rotina and (ETIQUETA_DEVOLUCAO in etiquetas or ctx.get("devolucoes")):
        motivos.add(HUMANO_DEVOLUCAO)
    if ctx.get("chamados"):
        motivos.add(HUMANO_CHAMADO)
    if (
        _avaliacao_ruim(conversa)
        or any(n <= NOTA_BAIXA_AVALIACAO for n in ia._avaliacoes_pendentes(ctx))
        or pergunta_da_avaliacao_ruim(recentes, agora)
    ):
        motivos.add(HUMANO_AVALIACAO)
    if motivo_canal_sem_envio(conversa.canal, conversa.plataforma, conversa.dados) == (
        MOTIVO_EMAIL_SO_PESSOA
    ):
        motivos.add(HUMANO_EMAIL)

    # ── O que o cliente escreveu: os sinais e o turno incompleto ──
    rajada = _rajada(recentes, gatilho)
    textos_cliente = [m.texto for m in rajada if m.texto]
    # O pedido de pessoa pela régua do agente (21/10/2026, decisão do dono: o
    # agente é o atendente — `acao_pessoa.sinais_do_agente`, a MESMA do
    # rascunho; não depende mais do `pede_atendente` liberado).
    sinais = {
        codigo
        for codigo, _frase in acao_pessoa.sinais_do_agente(
            ia.sinais_com_codigo(textos_cliente, agente=True), recentes, gatilho
        )
    }
    motivos.update(sinais)
    if ia.turno_incompleto(recentes, gatilho):
        motivos.add(HUMANO_SEM_DADO)

    # ── A régua "ação de pessoa" (os mesmos gatilhos do rascunho) ──
    gatilhos = acao_pessoa.gatilhos(
        conversa,
        recentes,
        ctx,
        gatilho=gatilho,
        postado=postado,
        chaves_ativas=chaves_ativas,
        ia_e_o_atendente=ia_e_o_atendente,
        uf_restrita=uf_restrita,
        agora=agora,
    )
    acoes = [g.codigo for g in gatilhos]
    if acoes:
        motivos.add(HUMANO_ACAO_PESSOA)

    # ── A sugestão do turno (a do agente) ──
    if sugestao_pede_pessoa(sugestao):
        motivos.add(HUMANO_IA)

    # ── A bloqueada: só pelo estado, e "responder na plataforma" junto ──
    if conversa.situacao == CONVERSA_BLOQUEADA:
        if not motivos & HUMANO_DE_ESTADO:
            return Triagem()
        motivos.add(HUMANO_BLOQUEADA)

    # ── D1 (23/10/2026): o "responde e marca" ──
    # A conversa que o agente já respondeu (a ação pendente, `pos_envio_vale`) sai daqui
    # quando a pessoa agiu na plataforma: a devolução/reclamação ficou só em espera, sem
    # ação pendente da loja (`acao_pessoa.devolucao_sem_acao_da_loja`).
    pos_envio = not getattr(conversa, "aguardando_resposta", True) and pos_envio_vale(conversa)
    if pos_envio and acao_pessoa.devolucao_sem_acao_da_loja(conversa, ctx):
        motivos -= {HUMANO_RECLAMACAO, HUMANO_DEVOLUCAO}
        acoes = [a for a in acoes if a not in acao_pessoa.ACOES_POS_ENVIO]
        if not acoes:
            motivos.discard(HUMANO_ACAO_PESSOA)
    # Com a devolução/reclamação aberta e o turno só informativo (a MESMA régua do
    # rascunho, `acao_pessoa.responde_e_marca_do_turno`, aqui sem o cartão Cliente — que
    # o rascunho confere), o envio sozinho pode deixar a reclamação, a devolução e a ação
    # dela para DEPOIS: a conversa continua aqui (`pos_envio_vale`).
    marca: set[str] = set()
    if acao_pessoa.responde_e_marca_do_turno(
        conversa, ctx, recentes, gatilho, acoes=acoes, agora=agora
    ):
        marca = {HUMANO_RECLAMACAO, HUMANO_DEVOLUCAO, HUMANO_ACAO_PESSOA} & motivos
    # Itens 9 e 10 (03/11/2026): as etiquetas do turno (a MESMA régua do rascunho,
    # `acao_pessoa.etiquetas_do_turno` e `recibo_da_evidencia`): o Abrir chamado da entrega,
    # o Ag. cancelamento e a evidência recebida não seguram o envio sozinho — a conversa
    # continua aqui com o rótulo (`pos_envio_vale`). Só quando TODA ação do código é uma
    # delas (ou a reclamação do D1, acima).
    etiquetas = set(acao_pessoa.etiquetas_do_turno(conversa, ctx, recentes, gatilho, gatilhos))
    if acao_pessoa.recibo_da_evidencia(conversa, ctx, recentes, gatilho, agora=agora):
        etiquetas.add(ACAO_ANALISAR_EVIDENCIA)
    if acoes and set(acoes) <= etiquetas | (acao_pessoa.ACOES_POS_ENVIO if marca else frozenset()):
        marca.add(HUMANO_ACAO_PESSOA)
        if ACAO_AG_CANCELAMENTO in etiquetas:
            marca.add(HUMANO_AG_CANCELAMENTO)
    marca &= motivos
    # A etiqueta que o agente deixou depois do envio (o "abrir_chamado" que só o modelo
    # escolheu, por exemplo) continua na Caixa Humano enquanto a marca vale.
    if pos_envio:
        dados = conversa.dados if isinstance(getattr(conversa, "dados", None), dict) else {}
        marca_gravada = dados.get(CHAVE_POS_ENVIO) or {}
        da_marca = marca_gravada.get("acoes") or []
        # A liberação (15/12/2026): a resposta saiu com a ação de pessoa para depois — TODA ação
        # da marca continua aqui (antes, só as etiquetas).
        da_liberacao = marca_gravada.get("solto") is True
        deixadas = [
            a
            for a in da_marca
            if isinstance(a, str)
            and (a in acao_pessoa.ACOES_ETIQUETA or (da_liberacao and a in ACOES_PESSOA))
            and a not in acoes
        ]
        if deixadas:
            acoes = [a for a in ACOES_PESSOA if a in {*acoes, *deixadas}]
            motivos.add(HUMANO_ACAO_PESSOA)
    return Triagem(
        motivos=tuple(m for m in ORDEM_HUMANO if m in motivos),
        assuntos=tuple(acoes),
        marca=tuple(m for m in ORDEM_HUMANO if m in marca),
        pos_envio=pos_envio and bool(motivos),
        prioridade=ACAO_ANALISAR_EVIDENCIA in acoes,
    )


def para_tela(
    cache: Any, *, ia_pausada: bool, na_caixa: bool = True, ia_sem_resposta: bool = False
) -> dict[str, Any] | None:
    """O `humano` da linha da lista/detalhe a partir do que a consulta trouxe. PURA.

    `cache` = `triagem_da_linha_sql()`: None = não precisa de pessoa; `{}` =
    precisa só pelo que a consulta põe — a IA pausada ou a espera da IA (o
    cálculo gravado é de outro turno, ou não há); senão o `dados.humano` do
    turno atual. `na_caixa` = a loja da conversa está nos modos da Caixa
    Humano (`LojasDaCaixa.tem`): False = o chip informa, mas a conversa não
    está na Caixa Humano (a loja em Observar, que o Duoke responde).
    `ia_sem_resposta` = a loja da espera (`na_espera_da_ia`) E
    `ia_sem_resposta(conversa, agora)` com o MESMO `agora` da consulta: "A
    IA não respondeu" entra só como motivo único (com outro motivo, ou a IA
    pausada, eles já dizem por quê).
    """
    if cache is None:
        return None
    dados = cache if isinstance(cache, dict) else {}
    motivos = [m for m in _lista(dados.get("motivos")) if m not in _MOTIVOS_DA_CONSULTA]
    if ia_sem_resposta and not motivos and not ia_pausada:
        motivos.append(HUMANO_IA_SEM_RESPOSTA)
    if ia_pausada:
        motivos.append(HUMANO_IA_PAUSADA)
    assuntos = _lista(dados.get("assuntos"))
    saida = {
        "motivos": motivos,
        "rotulos": [rotulo_humano(m) for m in motivos],
        "assuntos": assuntos,
        "assuntos_rotulos": [_rotulo_do_assunto(a) for a in assuntos],
        "na_caixa": bool(na_caixa),
    }
    if dados.get("pos_envio") is True:
        # D1 (23/10/2026): a IA já respondeu o cliente; a ação continua com a pessoa (só
        # quando há: a linha de antes não muda).
        saida["pos_envio"] = True
    if dados.get("prioridade") is True and motivos:
        # Item 9 (03/11/2026): a evidência recebida — o topo da Caixa Humano (só quando há).
        saida["prioridade"] = True
    return saida


def _rotulo_do_assunto(assunto: str) -> str:
    """O nome do assunto; no canal com o agente, o código da ação ("Segurar o envio...")."""
    if assunto in CATEGORIAS_INFO:
        return CATEGORIAS_INFO[assunto][0]
    if assunto in ACOES_PESSOA:
        return rotulo_acao_pessoa(assunto)
    return assunto


def _lista(valor: Any) -> list[str]:
    if not isinstance(valor, list):
        return []
    return list(dict.fromkeys(v for v in valor if isinstance(v, str) and v))


def modos_da_caixa(valor: str | None = None) -> tuple[str, ...] | None:
    """Os modos de loja que a Caixa Humano mostra; None = toda loja ("todos"). PURA.

    `valor` = a chave `atendimento_humano_modos` (None = lê a de agora): códigos
    de `constantes.MODOS` separados por vírgula, sem diferença de maiúscula.
    Vazia, ou só com código que não existe (erro de digitação), = o padrão
    (`MODOS_PADRAO`, a decisão do dono) — nunca uma Caixa Humano vazia por
    engano. "todos" em qualquer posição = sem filtro.
    """
    if valor is None:
        valor = get_settings().atendimento_humano_modos
    partes = [p.strip().lower() for p in (valor or "").split(",") if p.strip()]
    if MODOS_TODOS in partes:
        return None
    validos = tuple(dict.fromkeys(p for p in partes if p in MODOS))
    return validos or MODOS_PADRAO


# ── SQL (lista, /resumo, detalhe e o cron) ────────────────────────────────


def _campo(nome: str):
    """`dados #> '{humano,<nome>}'` (JSONB; NULL quando falta)."""
    return AtendimentoConversa.dados[(CHAVE, nome)]


def _epoch(expr):
    """to_jsonb(extract(epoch from <expr>)): o número que o cache grava e compara."""
    return func.to_jsonb(extract("epoch", expr), type_=JSONB)


def turno_em_sql():
    """A HORA do turno da conversa: a última mensagem do cliente, ou a criação.

    Sem mensagem do cliente (a reclamação/devolução só com mensagem do sistema
    ou do mediador): a criação da conversa — o turno muda quando o cliente
    escrever; o estado (etiqueta, devolução) é revisto pela régua de
    desatualizada. É também a ORDEM da Caixa Humano (a mais nova em cima) e
    o relógio da espera da IA (`ia_sem_resposta_sql`).
    """
    c = AtendimentoConversa
    return func.coalesce(c.ultima_do_cliente_em, c.created_at)


def turno_sql():
    """O turno da conversa como o cache guarda (o epoch de `turno_em_sql`)."""
    return _epoch(turno_em_sql())


def ia_sem_resposta_sql(agora: datetime):
    """A IA passou da espera? Nunca NULL — a gêmea de `ia_sem_resposta` (sem escopo nem loja).

    O limite vai como VALOR (o `agora` de quem chama): a lista e o `para_tela`
    da linha usam o mesmo, e o chip não discorda da consulta.
    """
    c = AtendimentoConversa
    limite = cast(literal(agora - ESPERA_IA), DateTime(timezone=True))
    return and_(
        c.situacao != CONVERSA_BLOQUEADA,
        # D1 (23/10/2026): só quem espera resposta (a do "responde e marca" não).
        c.aguardando_resposta.is_(True),
        func.coalesce(turno_em_sql() <= limite, false()),
    )


def momento_da_sugestao_sql(rascunho: Any, gatilho: Any):
    """A hora que a sugestão responde: o gatilho (a mensagem do cliente) ou, sem ele, a criação.

    `rascunho` = `AtendimentoRascunho` (ou um alias); `gatilho` = o alias de
    `AtendimentoMensagem` ligado por `mensagem_gatilho_id` (outer join). A
    régua do turno (`sugestao_do_turno`): ≥ a última mensagem do cliente.
    """
    return func.coalesce(gatilho.enviada_em, gatilho.created_at, rascunho.created_at)


def pos_envio_sql():
    """A marca do "responde e marca" vale agora? Nunca NULL — a gêmea de `pos_envio_vale`.

    Comparações de JSONB com JSONB (o número do epoch), sem conversão de tipo que possa
    dar erro: chave ausente vira NULL = não.
    """
    c = AtendimentoConversa
    return and_(
        c.aguardando_resposta.is_(False),
        func.coalesce(c.sem_resposta_necessaria.is_(False), true()),
        func.coalesce(c.dados[(CHAVE_POS_ENVIO, "turno")] == turno_sql(), false()),
        or_(
            c.ultima_da_loja_em.is_(None),
            func.coalesce(
                _epoch(c.ultima_da_loja_em) <= c.dados[(CHAVE_POS_ENVIO, "ate")], false()
            ),
        ),
    )


def escopo_sql():
    """WHERE de quem pode estar na Caixa Humano — a gêmea de `no_escopo`. Nunca NULL."""
    c = AtendimentoConversa
    return and_(
        # D1 (23/10/2026): ou a conversa que o agente respondeu com a ação pendente.
        or_(c.aguardando_resposta.is_(True), pos_envio_sql()),
        c.situacao != CONVERSA_FECHADA,
        # O e-mail da ponte mora na aba E-mail (13/10/2026, `separa_email`).
        separa_email.na_caixa_sql(c),
        c.plataforma.in_(PLATAFORMAS_CAIXA),
        ~ia._sql_canal_sem_envio(),
    )


def triada_sql():
    """O cálculo gravado é do turno atual? Nunca NULL (sem cálculo = não)."""
    return func.coalesce(_campo("turno") == turno_sql(), false())


def _com_motivo_sql():
    """O cálculo gravado é do turno atual e tem motivo. Nunca NULL."""
    return and_(triada_sql(), func.coalesce(_campo("motivos") != _JSON_LISTA_VAZIA, false()))


def prioridade_sql():
    """Item 9 (03/11/2026): o cálculo do turno atual marcou a prioridade (a evidência que a
    loja pediu chegou) — o topo da Caixa Humano. Nunca NULL; a gêmea de `para_tela`."""
    return and_(
        _com_motivo_sql(),
        func.coalesce(_campo("prioridade") == cast(literal("true"), JSONB), false()),
    )


def _pausada_sql():
    """A IA pausada na conversa (menos a bloqueada, que só entra pelo estado). D1
    (23/10/2026): só em quem espera resposta (a do "responde e marca" entra pelo motivo)."""
    c = AtendimentoConversa
    return and_(
        c.ia_pausada.is_(True),
        c.situacao != CONVERSA_BLOQUEADA,
        c.aguardando_resposta.is_(True),
    )


def para_pessoa_sql(lojas: LojasDaCaixa | None, agora: datetime | None = None):
    """A conversa precisa de PESSOA agora, em qualquer loja? Nunca NULL — o chip e a faixa.

    No escopo E (o cálculo do turno atual tem motivo OU a IA está pausada —
    menos na bloqueada, que só entra pelo estado — OU, na loja nos modos da
    Caixa Humano, a IA passou da espera: `ia_sem_resposta_sql`). Sem
    conversão de tipo que possa dar erro: chave ausente vira NULL = não. É a
    Caixa Humano SEM o filtro das lojas para os motivos gravados
    (`caixa_humano_sql`): a espera da IA só vale nas lojas da Caixa em que a
    IA responde (`LojasDaCaixa.da_ia`, o Automático — a do Observar, o Duoke
    responde; a do Copiloto, pessoa).
    """
    agora = agora or datetime.now(UTC)
    return and_(
        escopo_sql(),
        or_(
            _com_motivo_sql(),
            _pausada_sql(),
            and_(ia_sem_resposta_sql(agora), loja_da_ia_sql(lojas)),
        ),
    )


@dataclass(frozen=True)
class LojasDaCaixa:
    """As lojas nos modos da Caixa Humano, lidas UMA vez por pedido (`lojas_da_caixa`).

    `canais` = os canais num dos modos; `integracoes` = as integrações com
    ALGUM canal num dos modos (a conversa sem canal vale por elas). Ver "SÓ
    AS LOJAS NO AUTOMÁTICO" no topo. `todas` = "todos" (toda loja; `canais`
    e `integracoes` não contam).

    `ia` = as lojas da Caixa em que a IA RESPONDE (o Automático): só nelas
    vale a espera da IA ("A IA não respondeu" — na loja em Observar ou no
    Copiloto quem responde é pessoa, e o chip mentiria). None = as mesmas
    lojas (os modos são só o Automático, o padrão) — ou nenhuma, com
    `todas`. Ver `da_ia`.
    """

    canais: frozenset[UUID] = frozenset()
    integracoes: frozenset[UUID] = frozenset()
    todas: bool = False
    ia: LojasDaCaixa | None = None

    def tem(self, canal_id: UUID | None, integration_id: UUID | None) -> bool:
        """A loja desta conversa está num dos modos? PURA — a gêmea de `loja_no_modo_sql`.

        Com canal: o modo DELE (o ML tem dois canais por conta, cada um no seu
        modo). Sem canal (a reclamação e a avaliação não têm caixa na
        plataforma): algum canal da MESMA integração no modo. Sem os dois, não.
        """
        if self.todas:
            return True
        if canal_id is not None:
            return canal_id in self.canais
        return integration_id is not None and integration_id in self.integracoes

    @property
    def da_ia(self) -> LojasDaCaixa:
        """As lojas da espera da IA (`ia`; None = estas mesmas, ou nenhuma com `todas`)."""
        if self.ia is not None:
            return self.ia
        return LojasDaCaixa() if self.todas else self


def _lojas(linhas: Sequence[Any]) -> LojasDaCaixa:
    return LojasDaCaixa(
        canais=frozenset(linha[0] for linha in linhas),
        # O canal do robô (Temu/AliExpress) não tem integração: nada a juntar.
        integracoes=frozenset(linha[1] for linha in linhas if linha[1] is not None),
    )


async def lojas_da_caixa(session: AsyncSession, modos: Collection[str] | None) -> LojasDaCaixa:
    """Os canais e as integrações nos `modos` (`modos_da_caixa()`; None = "todos": toda loja).

    Uma consulta pequena (os ~85 canais, pelo `modo`) antes da consulta
    grande: a lista vai como valores para `loja_no_modo_sql` — com
    subconsulta, o /resumo pagava o JIT a mais (ver o topo). Com o
    Automático junto de outro modo (ou "todos"), o `ia` leva só os canais
    dele: a espera da IA não vale onde ela não responde.
    """
    k = AtendimentoCanal
    consulta = select(k.id, k.integration_id, k.modo)
    if modos is None:
        consulta = consulta.where(k.modo == MODO_AUTO)
    else:
        consulta = consulta.where(k.modo.in_(tuple(modos)))
    linhas = (await session.execute(consulta)).all()
    auto = _lojas([linha for linha in linhas if linha[2] == MODO_AUTO])
    if modos is None:
        return LojasDaCaixa(todas=True, ia=auto)
    caixa = _lojas(linhas)
    if set(modos) == {MODO_AUTO}:
        return caixa  # `ia` None: as mesmas (o padrão; o SQL não repete a lista)
    return LojasDaCaixa(canais=caixa.canais, integracoes=caixa.integracoes, ia=auto)


def na_caixa_da_loja(
    lojas: LojasDaCaixa | None, canal_id: UUID | None, integration_id: UUID | None
) -> bool:
    """`LojasDaCaixa.tem`, com None ("todos") = sempre. PURA — o `humano.na_caixa` da linha."""
    return True if lojas is None else lojas.tem(canal_id, integration_id)


def na_espera_da_ia(
    lojas: LojasDaCaixa | None, canal_id: UUID | None, integration_id: UUID | None
) -> bool:
    """A loja da conversa é uma da espera da IA (`LojasDaCaixa.da_ia`)? PURA — a gêmea de
    `loja_da_ia_sql`. None (sem as lojas lidas): não — na dúvida, a espera não acusa a IA."""
    return lojas is not None and lojas.da_ia.tem(canal_id, integration_id)


def loja_da_ia_sql(lojas: LojasDaCaixa | None):
    """`na_espera_da_ia` em SQL (`loja_no_modo_sql` das lojas da IA). Nunca NULL."""
    return false() if lojas is None else loja_no_modo_sql(lojas.da_ia)


def loja_no_modo_sql(lojas: LojasDaCaixa | None):
    """A LOJA da conversa está nos modos (`LojasDaCaixa.tem`, em SQL)? Nunca NULL.

    `lojas=None` ou `todas` ("todos") = sempre. Os ids vão como VALORES (`IN ($1, …)`),
    lidos antes por `lojas_da_caixa` — nada de subconsulta aqui: o /resumo
    já passa do custo em que o Postgres liga o JIT, e cada `IN (SELECT …)`
    era um SubPlan a mais para compilar (+180 ms medidos em produção). Fica
    no FIM do AND de `caixa_humano_sql`: só a conversa que já passou pelo
    escopo e pelos motivos chega aqui.
    """
    if lojas is None or lojas.todas:
        return true()
    c = AtendimentoConversa
    partes = []
    # Ordenados: o mesmo texto de SQL a cada pedido (o cache de comandos).
    if lojas.canais:
        partes.append(c.canal_id.in_(sorted(lojas.canais)))
    if lojas.integracoes:
        partes.append(and_(c.canal_id.is_(None), c.integration_id.in_(sorted(lojas.integracoes))))
    if not partes:
        # Nenhuma loja no modo: a Caixa Humano fica vazia (a tela explica).
        return false()
    # `NULL IN (…)` é NULL: o coalesce garante o "nunca NULL" (o `count FILTER`).
    return func.coalesce(or_(*partes), false())


def caixa_humano_sql(lojas: LojasDaCaixa | None, agora: datetime | None = None):
    """A conversa está na Caixa Humano AGORA? Nunca NULL — lista, /resumo e `contar`.

    Precisa de pessoa (`para_pessoa_sql`) E a loja está num modo da Caixa
    Humano (`loja_no_modo_sql`) — no padrão (só o Automático), escrito sem
    repetir a lista das lojas na espera da IA (as lojas dela são as mesmas);
    com outro modo junto, ou "todos", a espera leva as do Automático
    (`loja_da_ia_sql`). `lojas` = `await lojas_da_caixa(session,
    modos_da_caixa())` — obrigatório de propósito: esquecer não pode virar
    "toda loja" sem ninguém ver. `agora` = o relógio da espera da IA (o da
    lista, para o chip dizer o mesmo).
    """
    agora = agora or datetime.now(UTC)
    espera = ia_sem_resposta_sql(agora)
    if lojas is None or lojas.da_ia is not lojas:
        espera = and_(espera, loja_da_ia_sql(lojas))
    return and_(
        escopo_sql(),
        or_(_com_motivo_sql(), _pausada_sql(), espera),
        loja_no_modo_sql(lojas),
        turno_em_sql() > cast(literal(agora - JANELA_CAIXA), DateTime(timezone=True)),
    )


def triagem_da_linha_sql(lojas: LojasDaCaixa | None, agora: datetime | None = None):
    """O que a linha leva para `para_tela`: NULL fora; `{}` só pela consulta; o cache.

    Pela régua SEM o filtro das lojas para os motivos gravados
    (`para_pessoa_sql`): o chip na Caixa e a faixa na conversa valem em TODA
    loja — na loja em Observar, quem responde pelo Duoke vê por que a IA não
    responderia. `{}` = só a IA pausada ou a espera da IA (essa, só nas
    lojas da Caixa em que a IA responde). Na lista `?caixa=humano` toda linha já passou por
    `caixa_humano_sql`.
    """
    return case(
        (
            para_pessoa_sql(lojas, agora),
            case((triada_sql(), AtendimentoConversa.dados[CHAVE]), else_=_JSON_OBJETO_VAZIO),
        ),
        else_=null(),
    )


def desatualizada_sql(agora: datetime):
    """O cálculo gravado precisa ser refeito? Nunca NULL (ver "O CRON" no topo)."""
    c = AtendimentoConversa
    rascunho = aliased(AtendimentoRascunho)
    em = _campo("em")
    mexida_depois = (
        exists().where(rascunho.conversa_id == c.id, _epoch(rascunho.updated_at) > em).correlate(c)
    )
    limite = cast(literal(agora - REVISAO), DateTime(timezone=True))
    fresca = and_(
        _campo("v") == literal_column(f"'{int(VERSAO)}'::jsonb", type_=JSONB),
        triada_sql(),
        or_(c.etiqueta_desde.is_(None), em >= _epoch(c.etiqueta_desde)),
        ~mexida_depois,
        em >= _epoch(limite),
    )
    return ~func.coalesce(fresca, false())


async def desatualizadas(
    session: AsyncSession, *, limite: int = MAX_POR_RODADA, agora: datetime | None = None
) -> list[tuple[UUID, datetime | None]]:
    """(id, `ultima_do_cliente_em` lida) das que triar: turno novo primeiro, depois o prazo."""
    c = AtendimentoConversa
    agora = agora or datetime.now(UTC)
    linhas = (
        await session.execute(
            select(c.id, c.ultima_do_cliente_em)
            .where(escopo_sql(), desatualizada_sql(agora))
            .order_by(
                case((triada_sql(), 1), else_=0),
                c.prazo_resposta_em.asc().nulls_last(),
                c.id,
            )
            .limit(max(1, limite))
        )
    ).all()
    return [(i, u) for i, u in linhas]


async def gravar_triagem(
    session: AsyncSession, conversa_id: UUID, lido: datetime | None, triagem: Triagem
) -> bool:
    """Grava `dados.humano` com UM UPDATE protegido. Não commita. True = gravou.

    Só a chave `humano` (jsonb_set: as outras ficam), na linha travada com
    FOR NO KEY UPDATE SKIP LOCKED (ocupada = não grava, fica para a próxima)
    e só se a última mensagem do cliente ainda é a lida (`lido`). O `turno`
    sai da própria coluna; o `em` é o começo da transação (`now()`), ANTES
    das leituras da triagem — o que mudar depois delas cai na régua de
    desatualizada. O `updated_at` fica como estava: é cache, não mudança.
    """
    c = AtendimentoConversa
    alvo_c = aliased(AtendimentoConversa)
    alvo = (
        select(alvo_c.id)
        .where(
            alvo_c.id == conversa_id,
            # Sem mensagem do cliente (None): continua sem.
            alvo_c.ultima_do_cliente_em.is_not_distinct_from(lido),
        )
        .with_for_update(skip_locked=True, key_share=True)
        .scalar_subquery()
    )
    base = {"v": VERSAO, "motivos": list(triagem.motivos), "assuntos": list(triagem.assuntos)}
    if triagem.pos_envio:
        # D1 (23/10/2026): a conversa já respondida pelo agente, com a ação pendente.
        base["pos_envio"] = True
    if triagem.prioridade and triagem.motivos:
        # Item 9 (03/11/2026): a evidência recebida vai para o topo (só quando há).
        base["prioridade"] = True
    valor = cast(literal(json.dumps(base), Text), JSONB).op("||", return_type=JSONB)(
        func.jsonb_build_object(
            literal_column("'turno'"),
            turno_sql(),
            literal_column("'em'"),
            _epoch(func.now()),
        )
    )
    resultado = await session.execute(
        update(c)
        .where(c.id == alvo)
        .values(
            dados=func.jsonb_set(
                func.coalesce(c.dados, _JSON_OBJETO_VAZIO),
                literal_column("ARRAY['humano']::text[]"),
                valor,
            ),
            updated_at=c.updated_at,
        )
        .execution_options(synchronize_session=False)
    )
    return (resultado.rowcount or 0) == 1


async def marcar_pos_envio(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    rascunho: Any,
    acoes: Sequence[str],
    *,
    solto: bool = False,
) -> None:
    """D1 (23/10/2026): grava a marca do "responde e marca" depois do envio sozinho (ver
    `CHAVE_POS_ENVIO`). Um UPDATE (jsonb_set: as outras chaves de `dados` ficam), com o
    `turno` pelo MESMO SQL da régua (`turno_sql`) e o "ate" = agora + `FOLGA_POS_ENVIO`.
    Não commita (quem chama, sim). O cálculo da triagem refaz sozinho: o rascunho mexido
    depois dele (`desatualizada_sql`)."""
    c = AtendimentoConversa
    base: dict[str, Any] = {
        "acoes": [a for a in acoes if isinstance(a, str)],
        "rascunho": str(rascunho.id),
    }
    if solto:
        # A liberação (15/12/2026): toda ação da marca continua na Caixa Humano, não só as
        # etiquetas (`_triar_do_agente`).
        base["solto"] = True
    valor = cast(literal(json.dumps(base), Text), JSONB).op("||", return_type=JSONB)(
        func.jsonb_build_object(
            literal_column("'turno'"),
            turno_sql(),
            literal_column("'ate'"),
            _epoch(func.now() + literal(FOLGA_POS_ENVIO)),
        )
    )
    await session.execute(
        update(c)
        .where(c.id == conversa.id)
        .values(
            dados=func.jsonb_set(
                func.coalesce(c.dados, _JSON_OBJETO_VAZIO),
                literal_column(f"ARRAY['{CHAVE_POS_ENVIO}']::text[]"),
                valor,
            ),
            updated_at=c.updated_at,
        )
        .execution_options(synchronize_session=False)
    )


# ── A leitura de uma conversa ─────────────────────────────────────────────


async def assuntos_so_humano(session: AsyncSession) -> set[str]:
    """Os assuntos só de pessoa (manual base ou constantes). Nunca levanta."""
    categorias = await contexto_svc._seguro(
        session,
        "categorias",
        lambda: manual_svc.categorias_ativas(session),
        manual_svc.categorias_padrao(),
        None,
    )
    return manual_svc.ids_so_humano(categorias)


async def _sugestao_do_turno(
    session: AsyncSession, conversa: AtendimentoConversa
) -> AtendimentoRascunho | None:
    """A sugestão da IA (pendente ou bloqueada) que responde o turno atual, ou None.

    Pelo GATILHO (a mensagem do cliente que ela responde) na última mensagem
    do cliente ou depois; sem gatilho, pela hora em que ela nasceu
    (`sugestao_do_turno`: a mesma régua do selo da sugestão na tela).
    """
    if conversa.ultima_do_cliente_em is None:
        return None
    gatilho = aliased(AtendimentoMensagem)
    momento = momento_da_sugestao_sql(AtendimentoRascunho, gatilho)
    return (
        await session.execute(
            select(AtendimentoRascunho)
            .outerjoin(gatilho, gatilho.id == AtendimentoRascunho.mensagem_gatilho_id)
            .where(
                AtendimentoRascunho.conversa_id == conversa.id,
                AtendimentoRascunho.status.in_((RASCUNHO_PENDENTE, RASCUNHO_BLOQUEADO)),
                momento >= conversa.ultima_do_cliente_em,
            )
            .order_by(AtendimentoRascunho.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def triar_conversa(
    session: AsyncSession, conversa: AtendimentoConversa, *, so_humano: Collection[str]
) -> Triagem:
    """Lê o que a régua precisa (as mesmas leituras do `ia._gerar`) e tria. Só leitura."""
    gatilho = await ia._ultima_do_cliente(session, conversa)
    recentes = await ia._mensagens_recentes(session, conversa)
    if gatilho is not None and gatilho.id not in {m.id for m in recentes}:
        # A loja falou além do limite de leitura: a pergunta entra
        # na frente, como no `_gerar`.
        recentes = ia.HistoricoMensagens(
            [gatilho, *recentes],
            turno_incompleto=getattr(recentes, "turno_incompleto", False),
            pedido_marketplace=conversa.pedido_marketplace,
        )
    ctx = await contexto_svc.contexto_da_conversa(session, conversa)
    sugestao = await _sugestao_do_turno(session, conversa)
    if await ia._agente_no_canal(session, conversa):
        # O canal com o AGENTE (spec 6.6): o que a régua dele lê do banco.
        triagem = triar(
            conversa,
            recentes,
            ctx,
            so_humano=so_humano,
            sugestao=sugestao,
            gatilho=gatilho,
            ia_e_o_atendente=await ia._ia_e_o_atendente(session, conversa),
            agente=True,
            **await _leituras_do_agente(session, conversa, ctx),
        )
    else:
        triagem = triar(
            conversa,
            recentes,
            ctx,
            so_humano=so_humano,
            sugestao=sugestao,
            gatilho=gatilho,
            ia_e_o_atendente=await ia._ia_e_o_atendente(session, conversa),
        )
    if await ia._oferta_de_brinde_recente(session, conversa):
        # 05/11/2026: pelo registro do motor; o chip diz por que a IA não respondeu.
        motivos = {*triagem.motivos, HUMANO_OFERTA_BRINDE}
        triagem = replace(triagem, motivos=tuple(m for m in ORDEM_HUMANO if m in motivos))
    return triagem


async def _leituras_do_agente(
    session: AsyncSession, conversa: AtendimentoConversa, ctx: dict
) -> dict[str, Any]:
    """`postado`, `chaves_ativas` e `uf_restrita` — as MESMAS leituras do rascunho do agente.

    O estado de postagem pelo id cru do Bling (`acao_pessoa.estado_de_postagem`,
    o do pacote), as recusas padrão/remetente aprovados (`fatos_loja`) e a UF
    com restrição de envio. Só leitura. Falha de uma leitura não derruba a
    triagem: sem as chaves, nenhuma recusa padrão vale; sem a UF, segue sem
    ela — o lado seguro, como no `acao_pessoa.gatilhos_de_codigo`.
    """
    from app.services.atendimento.agente import acao_pessoa, fatos_loja

    pedido = ctx.get("pedido") if isinstance(ctx.get("pedido"), dict) else {}
    postado = await acao_pessoa.estado_de_postagem(
        session, numero_bling=pedido.get("numero"), logistica=ctx.get("logistica")
    )
    chaves: frozenset[str] = frozenset()
    try:
        async with session.begin_nested():
            chaves = await fatos_loja.chaves_ativas(
                session,
                acao_pessoa.CHAVES_QUE_TROCAM_GATILHO,
                plataforma=conversa.plataforma,
                integration_id=conversa.integration_id,
                agora=datetime.now(UTC),
            )
    except Exception as e:  # noqa: BLE001 — sem as chaves: o lado seguro
        logger.warning(
            "atendimento_humano_chaves_falhou", conversa_id=str(conversa.id), err=type(e).__name__
        )
    uf_restrita = False
    try:
        async with session.begin_nested():
            uf_restrita = await acao_pessoa.uf_restrita(session, conversa, ctx)
    except Exception as e:  # noqa: BLE001 — a restrição é a mais; nunca derruba
        logger.warning(
            "atendimento_humano_uf_falhou", conversa_id=str(conversa.id), err=type(e).__name__
        )
    return {"postado": postado, "chaves_ativas": chaves, "uf_restrita": uf_restrita}


# ── A rodada ──────────────────────────────────────────────────────────────


async def recalcular(
    *,
    limite: int = MAX_POR_RODADA,
    agora: datetime | None = None,
    orcamento_s: float | None = ORCAMENTO_S,
) -> dict[str, int]:
    """Uma rodada: tria as desatualizadas e grava (sessão própria). Nunca levanta por conversa.

    `puladas` = mudou entre a escolha e a gravação (mensagem nova, saiu do
    escopo) ou a linha estava travada — ficam para a próxima rodada;
    `adiadas` = o orçamento de tempo acabou antes delas.
    """
    resumo = {
        "candidatas": 0,
        "gravadas": 0,
        "na_caixa": 0,
        "puladas": 0,
        "falhas": 0,
        "adiadas": 0,
    }
    inicio = time.monotonic()
    # `_db.SessionLocal` lido na hora da chamada (os testes trocam o engine).
    async with _db.SessionLocal() as session:
        so_humano = await assuntos_so_humano(session)
        alvos = await desatualizadas(session, limite=limite, agora=agora)
        await session.rollback()
        resumo["candidatas"] = len(alvos)
        for n, (conversa_id, lido) in enumerate(alvos):
            if orcamento_s is not None and time.monotonic() - inicio > orcamento_s:
                resumo["adiadas"] = len(alvos) - n
                break
            try:
                conversa = await session.get(
                    AtendimentoConversa, conversa_id, populate_existing=True
                )
                if (
                    conversa is None
                    or not no_escopo(conversa)
                    or conversa.ultima_do_cliente_em != lido
                ):
                    resumo["puladas"] += 1
                    await session.rollback()
                    continue
                triagem = await triar_conversa(session, conversa, so_humano=so_humano)
                if await gravar_triagem(session, conversa_id, lido, triagem):
                    resumo["gravadas"] += 1
                    resumo["na_caixa"] += triagem.para_pessoa
                else:
                    resumo["puladas"] += 1
                await session.commit()
            except Exception as e:  # noqa: BLE001 — uma conversa ruim não para a rodada
                resumo["falhas"] += 1
                logger.warning(
                    "atendimento_humano_conversa_falhou",
                    conversa_id=str(conversa_id),
                    err=type(e).__name__,
                )
                await session.rollback()
                await _marcar_falha(session, conversa_id, lido)
            finally:
                session.expunge_all()
    return resumo


async def _marcar_falha(session: AsyncSession, conversa_id: UUID, lido: datetime | None) -> None:
    """A triagem deu erro: grava o motivo `falha` (na dúvida, mostra). Nunca levanta.

    Com o `em` de agora, a régua de desatualizada só tenta de novo na revisão
    (30 min) ou quando algo mudar (mensagem nova, etiqueta, sugestão da IA):
    a conversa que falha sempre não fica na frente da fila em toda rodada.
    Mesmo UPDATE protegido da triagem (turno conferido, linha travada pulada).
    """
    try:
        await gravar_triagem(session, conversa_id, lido, Triagem(motivos=(HUMANO_FALHA,)))
        await session.commit()
    except Exception as e:  # noqa: BLE001 — o banco fora do ar: a próxima rodada tenta
        logger.warning(
            "atendimento_humano_falha_nao_marcada",
            conversa_id=str(conversa_id),
            err=type(e).__name__,
        )
        await session.rollback()


async def _trava_da_rodada() -> tuple[bool, str | None]:
    """SET NX da rodada (por schema) → (pegou, token). Redis fora do ar = roda sem trava.

    Sem a trava o pior caso é triar duas vezes: a gravação é protegida (linha
    travada, turno conferido) e o resultado é o mesmo.
    """
    chave = _CHAVE_RODADA.format(get_settings().database_schema)
    token = uuid4().hex
    try:
        pegou = await redis.set(chave, token, nx=True, ex=RODADA_TTL_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_humano_trava_indisponivel", err=type(e).__name__)
        return True, None
    return bool(pegou), token


async def _soltar_rodada(token: str | None) -> None:
    if token is None:
        return
    chave = _CHAVE_RODADA.format(get_settings().database_schema)
    try:
        await redis.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end",
            1,
            chave,
            token,
        )
    except Exception:  # noqa: BLE001 — o TTL solta sozinho
        logger.warning("atendimento_humano_trava_soltar_falhou")


async def atendimento_humano(ctx: dict) -> dict[str, int] | None:
    """A cada minuto: tria para a Caixa Humano o que mudou. Nunca levanta.

    Só lê o banco do DaVinci e grava `dados.humano` — nada sai para a
    plataforma, o modelo não é chamado. Interruptor próprio
    (`atendimento_humano_ativa`, que nasce LIGADO: é só cache) junto com a
    leitura (`atendimento_leitura_ativa`). Uma rodada por vez (trava no Redis).
    """
    s = get_settings()
    if not (s.atendimento_leitura_ativa and s.atendimento_humano_ativa):
        return None
    pegou, token = await _trava_da_rodada()
    if not pegou:
        logger.info("atendimento_humano_rodada_ocupada")
        return None
    try:
        resumo = await recalcular()
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_humano_falhou", err=type(e).__name__)
        return None
    finally:
        await _soltar_rodada(token)
    if resumo["candidatas"]:
        logger.info("atendimento_humano_tick", **resumo)
    return resumo


# ── O recálculo inicial e a simulação (o script) ──────────────────────────


async def simular(*, limite: int | None = None) -> dict[str, Any]:
    """Tria TODAS as conversas do escopo numa transação SÓ LEITURA e desfaz. Só contagens.

    É o "seco" do `scripts/atendimento_humano_recalcular.py`: mostra quantas
    entrariam na Caixa Humano, por plataforma e por motivo, antes de gravar.
    Nada de comprador (nem nome, nem nº de pedido, nem texto).
    `na_caixa` = as que a Caixa Humano mostraria (só as lojas dos `modos`);
    `para_pessoa` = as que a régua manda para pessoa em TODA loja (a triagem
    vale para todas). Os motivos e assuntos são da régua: todas as lojas — a
    espera da IA (`ia_sem_resposta`), como na consulta, só nas lojas em que a IA
    responde (`na_espera_da_ia`).
    """
    c = AtendimentoConversa
    agora = datetime.now(UTC)
    modos = modos_da_caixa()
    contagem: dict[str, Counter[str]] = defaultdict(Counter)
    principal: dict[str, Counter[str]] = defaultdict(Counter)
    assuntos: dict[str, Counter[str]] = defaultdict(Counter)
    quantos: Counter[int] = Counter()
    resumo: dict[str, Any] = {
        "seco": True,
        "modos": list(modos) if modos is not None else MODOS_TODOS,
        "no_escopo": 0,
        "para_pessoa": 0,
        "na_caixa": 0,
        "falhas": 0,
    }
    async with _db.SessionLocal() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        so_humano = await assuntos_so_humano(session)
        lojas = await lojas_da_caixa(session, modos)
        consulta = (
            select(c).where(escopo_sql()).order_by(c.prazo_resposta_em.asc().nulls_last(), c.id)
        )
        if limite is not None:
            consulta = consulta.limit(max(1, limite))
        conversas = list((await session.execute(consulta)).scalars().all())
        for conversa in conversas:
            p = conversa.plataforma
            resumo["no_escopo"] += 1
            contagem[p]["no_escopo"] += 1
            try:
                async with session.begin_nested():
                    triagem = await triar_conversa(session, conversa, so_humano=so_humano)
            except Exception as e:  # noqa: BLE001
                resumo["falhas"] += 1
                logger.warning(
                    "atendimento_humano_simular_falhou",
                    conversa_id=str(conversa.id),
                    err=type(e).__name__,
                )
                continue
            motivos = list(triagem.motivos)
            na_loja = na_caixa_da_loja(lojas, conversa.canal_id, conversa.integration_id)
            if conversa.ia_pausada and (motivos or conversa.situacao != CONVERSA_BLOQUEADA):
                motivos.append(HUMANO_IA_PAUSADA)
            elif (
                not motivos
                and na_espera_da_ia(lojas, conversa.canal_id, conversa.integration_id)
                and ia_sem_resposta(conversa, agora)
            ):
                motivos.append(HUMANO_IA_SEM_RESPOSTA)
            quantos[len(motivos)] += 1
            if not motivos or not na_janela(conversa, agora):
                continue
            resumo["para_pessoa"] += 1
            contagem[p]["para_pessoa"] += 1
            if na_loja:
                resumo["na_caixa"] += 1
                contagem[p]["na_caixa"] += 1
            principal[p][motivos[0]] += 1
            for m in motivos:
                contagem[p][f"motivo:{m}"] += 1
            for a in triagem.assuntos:
                assuntos[p][a] += 1
        await session.rollback()
    resumo["por_plataforma"] = {p: dict(v) for p, v in sorted(contagem.items())}
    resumo["motivo_principal"] = {p: dict(v) for p, v in sorted(principal.items())}
    resumo["assuntos"] = {p: dict(v) for p, v in sorted(assuntos.items())}
    resumo["quantos_motivos"] = {str(k): v for k, v in sorted(quantos.items())}
    return resumo


async def preencher(*, lote: int = MAX_POR_RODADA, max_rodadas: int = 50) -> dict[str, Any]:
    """Grava o cálculo das desatualizadas até não sobrar nenhuma (o recálculo inicial).

    Rodadas de `recalcular` sem orçamento de tempo; para quando não há mais
    candidatas ou uma rodada não grava nada (o que sobrou está travado ou
    falhando — o cron pega depois). Usa a MESMA trava do cron: com uma
    rodada do cron no meio, espera ela acabar (até ~2,5 min).
    """
    total: Counter[str] = Counter()
    rodadas = 0
    for _ in range(max(1, max_rodadas)):
        pegou, token = await _trava_da_rodada()
        espera = 0
        while not pegou and espera < RODADA_TTL_S:
            await asyncio.sleep(1.0)
            espera += 1
            pegou, token = await _trava_da_rodada()
        try:
            parcial = await recalcular(limite=lote, orcamento_s=None)
        finally:
            await _soltar_rodada(token)
        rodadas += 1
        total.update(parcial)
        if not parcial["candidatas"] or not parcial["gravadas"]:
            break
    async with _db.SessionLocal() as session:
        agora = await contar(session)
    return {"seco": False, "rodadas": rodadas, **dict(total), "agora": agora}


async def contar(session: AsyncSession) -> dict[str, Any]:
    """Quantas estão na Caixa Humano agora, por plataforma e pelo motivo principal. Só contagens.

    `na_caixa` (e os detalhes) = o número da tela: só as lojas dos `modos`;
    `para_pessoa` = a régua em TODA loja (o que a Caixa Humano mostraria com
    "todos"; a espera da IA, só nas lojas em que a IA responde).
    """
    c = AtendimentoConversa
    agora = datetime.now(UTC)
    modos = modos_da_caixa()
    lojas = await lojas_da_caixa(session, modos)
    # Rótulo: o GROUP BY vai pelo nome (a expressão repetida teria outros
    # parâmetros e o Postgres não a reconheceria como a mesma). Sem motivo
    # gravado do turno: a IA pausada ou, senão, a espera da IA (a consulta).
    primeiro = c.dados[(CHAVE, "motivos", "0")].astext
    motivo = case(
        (and_(triada_sql(), primeiro.is_not(None)), primeiro),
        (_pausada_sql(), literal(HUMANO_IA_PAUSADA)),
        else_=literal(HUMANO_IA_SEM_RESPOSTA),
    ).label("motivo_principal")
    # A régua da lista (04/11/2026, `foco_devolucao`): a conversa da devolução da
    # Shopee cujo comprador tem chat aberto não conta, como não aparece na tela.
    fora_da_lista = foco_devolucao.fora_da_lista_sql(
        await foco_devolucao.conversas_da_devolucao_com_chat(session)
    )
    linhas = (
        await session.execute(
            select(c.plataforma, motivo, func.count())
            .where(caixa_humano_sql(lojas, agora), fora_da_lista)
            .group_by(c.plataforma, motivo)
        )
    ).all()
    por_plataforma: Counter[str] = Counter()
    principal: dict[str, Counter[str]] = defaultdict(Counter)
    for plataforma, motivo, n in linhas:
        por_plataforma[plataforma] += int(n)
        principal[plataforma][motivo] += int(n)
    no_escopo, para_pessoa = (
        await session.execute(
            select(func.count(), func.count().filter(para_pessoa_sql(lojas, agora)))
            .select_from(c)
            .where(escopo_sql(), fora_da_lista)
        )
    ).one()
    return {
        "modos": list(modos) if modos is not None else MODOS_TODOS,
        "no_escopo": int(no_escopo or 0),
        "para_pessoa": int(para_pessoa or 0),
        "na_caixa": sum(por_plataforma.values()),
        "por_plataforma": dict(sorted(por_plataforma.items())),
        "motivo_principal": {p: dict(v) for p, v in sorted(principal.items())},
    }
