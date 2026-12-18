"""Flex por anúncio: o motor que decide e aplica (projeto Flex, etapa 3).

Procedimento: Downloads/procedimento-flex.md; fatos das APIs e críticas em
relatorios/Flex_analise_02-10-2026.md. As DECISÕES de 02/10/2026 mandam onde a
especificação diverge:

UNIDADE: o ANÚNCIO (integration_id, external_id), não a variação — o Flex do
ML (`/flex/sites/MLB/items/{id}/v2`) e o da Shopee (`logistic_info` do item)
valem para o anúncio inteiro.

REGRA (função pura `decidir`, testada em tabela):
  • liga só se TODAS as variações vendáveis do anúncio são de famílias com
    produto .sp ATIVO e, para cada família, saldo Flex >= flex_n_liga;
  • TODAS as variações do anúncio entram, não só as de vínculo vivo: a que
    só tem vínculo morto, ou que o anúncio tem na plataforma e nenhum
    vínculo cobre, deixa o anúncio inelegível (o Flex vale para o anúncio
    inteiro — ela também sairia de São Bernardo); a variação parada
    (estoque publicado 0) só fica fora da conta se tiver .sp ativo — sem
    .sp, volta a vender pelo Flex quando o estoque for republicado;
  • desliga quando qualquer família fica < flex_n_desliga; entre os dois,
    mantém o que está (histerese, pelo estado OBSERVADO na plataforma, ou a
    decisão anterior quando ainda não foi lido) — sem isso o Flex pisca a
    cada venda, e o ML pede para não ligar/desligar em sequência;
  • kit (SKU com '+') fica fora enquanto "Kits entram" = NÃO (a chave da
    tela; sem ela, flex_kits do .env). Com SIM, o .sp do kit é o kit .sp do
    Bling (dg053.ci+a003.ci → dg053.sp+a003.sp), cujo estoque é o da peça
    mais escassa; sem kit .sp cadastrado, nunca liga;
  • estoque desconhecido (família sem .sp ativo) NUNCA liga;
  • no máximo flex_max_anuncios_por_familia anúncios com Flex por família
    (`decidir_lote`) — o mesmo .sp aparece em N anúncios (clássico, premium,
    várias contas) e cada um pode vender tudo. 0 = sem limite, o padrão
    desde 11/11/2026 (Vinicius: "esse vamos tirar por enquanto"; era 2).
  • negação por padrão: nas contas permitidas, o que não é elegível deve
    ficar DESLIGADO — inclusive anúncio sem vínculo vivo (vem da tabela de
    anúncios importados ou de um estado antigo).

SALDO FLEX (por SKU .sp): `products.stock` do .sp (saldo virtual do Bling,
ativo, gêmeos de SKU contados uma vez) MENOS os pedidos Flex ainda em aberto
que não foram baixados no .sp (`flex_pedido.no_sp = false`) — a venda Flex
reserva no lote do anúncio (.ci/.ra/.pi) até o robô de prioridade levá-la ao
.sp (etapa 2), mas a peça sai de São Bernardo —, MENOS os que já saíram sem
passar pelo .sp e esperam o acerto do estoque (`acertado_em`), MENOS os que
o robô levou ao .sp e o `products.stock` ainda não mostra (`sp_em`; ver
`calcular_saldos`). Antes de LIGAR, o saldo é conferido no Bling
(`_conferir_no_bling`): sem confirmação, não liga. O .sp é montado com
`prioridade_estoque.sku_alvo` e filtrado por LOTES_DE_VENDA (NÃO com
`estoque_familia.irmaos`: para `dg053.ci+x1` ele monta `dg053.sp+x1.sp`, que
não existe).

MODOS (`flex_modo`):
  desligado  não faz nada;
  observar   calcula, LÊ o estado real e grava estado + log, mas NUNCA
             escreve na plataforma (as escritas viram `simulado` no log);
  piloto / ativo  escrevem só nas contas de `flex_contas`. DESLIGAR é
             automático e sem teto por rodada (07/12/2026); LIGAR (até
             `flex_teto_escritas_por_rodada` por rodada) fica
             `aguardando_aprovacao` até uma pessoa aprovar na tela (o ML
             pede: "evitar processos automáticos de ativação… decisão
             deliberada do vendedor"). A aprovação vale para UMA ligação:
             usada (ou a regra deixou de querer ligar), some.
  Shopee: só LÊ, a menos que `flex_shopee_escrita=True` (a escrita por
  anúncio saiu da lista de parâmetros da doc atual do update_item).

ESCRITA: uma de cada vez por anúncio — `pg_try_advisory_xact_lock` no
namespace SYNC do projeto, com o estado relido DENTRO da trava; só escreve com
o estado observado fresco (lido há pouco); falha passageira espera
(`proxima_tentativa`, com espera crescente — menos o DESLIGAR de anúncio
ativo, desde 07/12/2026: 3 min na falha passageira, 5/10/20 min na Shopee
"confirmando", até 30 min no resto — `espera_desligar_ativo`); recusa da plataforma ao
LIGAR (403 "item down", 404) não se repete sozinha (`recusa`); ao DESLIGAR
tenta de novo em 1 h (anúncio pausado que volta a ficar ativo não pode ficar
vendendo Flex por um dia). Toda decisão que MUDA e toda escrita viram linha em
`flex_log` com o antes e o depois.

FATOS DAS CONTAS (revisão de 02/10/2026) — o que o motor confere antes:
  • a CONTA pode ter Flex? (`flex_conta`, relido de hora em hora) — ML: só a
    assinatura "in" de subscriptions/v1 (há contas "out", "pending", 404 e
    403); Shopee: a Entrega Direta (90022) ligada NA LOJA (está desligada nas
    14). Conta que não pode não tem leitura nem escrita por anúncio, e os
    anúncios dela ficam "não pode ter Flex" com o motivo da conta, sem pedir
    aprovação;
  • aprovação só se pede para anúncio LIDO desligado (o Flex já está ligado
    na maioria dos anúncios das contas "in"); a aprovação é para UMA
    ligação: lido já ligado, ela some — o motor nunca religa sozinho com uma
    aprovação velha;
  • o anúncio que não está ativo (pausado, em revisão, inativo, encerrado)
    não ocupa vaga da família, nunca pede aprovação e, com Flex ligado, é
    desligado — o status vem do mais novo entre a descoberta da conta, a
    leitura da Shopee e a importação (sem chamada extra por anúncio);
  • o anúncio que o DaVinci não conhece: uma vez por dia o motor lista TODOS
    os ids da conta do ML (ativos e pausados) e o que não tem vínculo nem
    importação entra no estado como "fora do DaVinci" — desligado;
  • a fila de leituras anda em rodízio entre as contas e pela última
    tentativa: leitura que falha espera (crescente) e uma conta com 403 não
    toma as vagas das outras.

QUEM CHAMA: o cron do worker (`flex_motor_tick`, de flex_intervalo_min em
flex_intervalo_min), o botão "Sincronizar" da tela (job), a aprovação (só o
anúncio aprovado; com a rodada ocupada, um job que tenta de novo), o gancho do
pedido Flex (`flex_reavaliar_run`: passe barato, sem leitura, que só DESLIGA
— ver worker) e a emergência (job `flex_emergencia_run`).

M-707 (10/12/2026) — o Flex pela chave "Estoque de venda" (services/saldo_lojas_erp).
11/12/2026: TUDO o que segue só vale com a chave das regras novas ligada
(ESTOQUE_VENDA_PRIORIDADE_FLEX, nasce "desligado"; services/saldo_lojas_erp.com_regras e
flex_config.sem_aprovacao). Desligada = o robô de antes, letra por letra (a aprovação, o
desligado à mão, products.stock e o Bling), em qualquer posição do Estoque de venda; em
"observar", a regra nova só é registrada (flex_tag_conta).
M-1110 (18/12/2026): o Flex tem chave própria (FLEX_PELO_ESTOQUE, nasce LIGADA —
saldo_lojas_erp.flex_pelo_estoque). Ligada, vale a posição do Estoque de venda como o ERP diz
(`estado_flex`, `ler_saldos_flex`) e o "sem aprovação", com a chave das regras novas em qualquer
posição (ela segue só para a Prioridade, o brinde e a Troca). Desligada, o parágrafo acima.
  • Sem aprovação em NENHUMA posição: o LIGAR não espera pessoa, "Esperando
    aprovação" e "Desligado à mão" saem (a marca velha é limpa na rodada) e o
    desligado por uma pessoa volta pela regra da posição. A recusa da
    plataforma continua só saindo com "tentar de novo" (POST …/aprovar).
  • Desligado e Observar: a regra de sempre (products.stock, liga com
    `n_liga`, Bling antes de ligar); em Observar a regra nova só é registrada
    (services/flex_tag_conta, de hora em hora).
  • Ligado: a tag por conta em "ativo" (as contas do local entram juntas —
    `_entrar_do_local`) e o Estoque Flex = o Disponível do Estoque (a leitura
    `ler_saldos`, uma por rodada) do código no armazém da conta (kit sem código
    nesse armazém: a menor peça; sem produto lá: 0). Liga com 1 ou mais em
    todas as variações, desliga com alguma em 0 (o Flex do ML e da Shopee é do
    anúncio inteiro). Os 3 pontos de `calcular_saldos` (products.stock, pedidos
    Flex fora do .sp, levados ao .sp) e o `_conferir_no_bling` passam juntos ao
    Estoque (`EstoqueFlex`). Leitura falhou/incompleta: a rodada não liga nem
    desliga nada.
  • Na hora: a cada minuto a rodada do Estoque de venda passa a MESMA leitura
    a `estoque_no_minuto`, que guarda o Disponível no Redis e, em Ligado, põe na
    fila o passe dos códigos que passaram de 0 para 1 ou de 1 para 0
    (`flex_reavaliar_run` → `rodar_motor(origem="evento")`): lê só os anúncios
    deles e escreve (desligar antes de ligar, com o teto de sempre).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, delete, func, or_, select, text, true, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import (
    BlingOrder,
    FlexAnuncioEstado,
    FlexConta,
    FlexEmergencia,
    FlexLog,
    FlexPedido,
    FlexRoboNaoMexe,
    FlexTagDesligou,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    Product,
    ProductLink,
    ProdutoCadastro,
)
from app.models.flex import FLEX_STATUS_ANUNCIO
from app.services import flex_config, flex_envio, flex_gtin, flex_local, flex_tags, flex_textos
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.bling_situacoes import (
    SITUACAO_ATENDIDO,
    SITUACAO_CANCELADO,
    SITUACAO_EM_ANDAMENTO,
    SITUACOES_DEPOIS_DO_ENVIO_STR,
)
from app.services.estoque_familia import LOTES_DE_VENDA, chave_familia, lote_de
from app.services.marketplaces import flex_api
from app.services.prioridade_estoque import ALERTA_FLEX_NA_FILA_DA_NF, analisa_codigo, sku_alvo
from app.services.sku_tags import SUFFIX_TAGS
from app.services.vinculo_saude import eh_duplicado

logger = structlog.get_logger()

LIGADO = "ligado"
DESLIGADO = "desligado"
INELEGIVEL = "inelegivel"
# O lote do Flex (era "sp" fixo) vem do local de saída editável na aba Flex
# (services/flex_local, Eduardo 08/10/2026) — lido no começo de cada rodada.
# M-365: com a tag da conta (`flex_local.TagDaConta`), ela vale no lugar dele.
def _lote_flex(tag: flex_local.LocalFlex | None = None) -> str:
    return (tag or flex_local.atual()).lote

# Trava da RODADA (uma de cada vez: cron, botão, aprovação, gancho). ASCII
# "flex"; o namespace é o SYNC compartilhado do projeto (advisory_lock.py).
_MOTOR_LOCK_KEY = 0x666C6578

# Leituras por rodada. ML: 1 GET por anúncio (o limite do Flex é 1000/min por
# aplicação, somando ligar/desligar e o Turbo) — 400 a cada 15 min fica longe
# dele; com mais anúncios, a fila anda pelos mais velhos/mais urgentes
# primeiro, em rodízio entre as contas. Shopee: 50 por chamada.
_TETO_LEITURAS_ML = 400
# Revisão de 05/10/2026: leitura mais velha que isto volta para a frente da
# fila mesmo com o Flex "batendo" com a regra — senão, com centenas de
# anúncios esperando desligar (em observar nunca desligam), o anúncio já certo
# nunca era relido e uma mudança feita no painel do ML não aparecia nunca.
_RELER_NO_MAXIMO = timedelta(hours=6)
# As leituras param aqui (contado do começo da rodada) para o `_gravar` rodar
# dentro do timeout do job (900 s): com o ML lento, 400 leituras passavam de
# 15 min, o arq cancelava e a rodada inteira se perdia (nada gravado).
_PRAZO_LEITURAS_S = 540
# 5xx/rede seguidos na mesma conta: o endpoint está ruim, para a conta nesta
# rodada (como o 429) em vez de gastar o prazo com ela.
_REPETIR_SEGUIDOS = 5
_TETO_LEITURAS_SHOPEE = 2000
# Leitura do ML com 403 sem "item down" (SEM_PERMISSAO): um anúncio isolado
# (de outro vendedor, vínculo trocado de conta) não interrompe a conta; só
# 401/refresh recusado ou esta quantidade seguida.
_SEM_PERMISSAO_SEGUIDOS = 3
# Emergência (job do worker): escritas por job — o resto fica em `restantes`
# e apertar de novo continua. Com `_EMERGENCIA_PARALELO` chamadas ao mesmo
# tempo (cada uma num anúncio diferente) fica perto de 200–250/min, abaixo
# dos 1000/min do ML: a maior conta (≈2.000 anúncios) sai num job só.
_TETO_EMERGENCIA = 3000
_EMERGENCIA_PARALELO = 4
# M-1112: o botão Flex desliga a tag inteira num job só (a .cd tinha 6.756 ligados e 2.969 nunca
# lidos em 18/12/2026; no ritmo da emergência, perto de 40 min — o job tem 1 h). O que sobrar a
# rodada desliga (a conta da tag desligada é relida de hora em hora).
_TETO_BOTAO_FLEX = 15000
# Andamento da emergência gravado no banco (a tela consulta) de tanto em tanto.
_EMERGENCIA_PROGRESSO_S = 2.0
# Emergência: quanto espera (s) a trava de um anúncio que a rodada está
# lendo ou escrevendo — uma chamada à plataforma leva poucos segundos.
_ESPERA_TRAVA_EMERGENCIA = 10.0
# Uma pessoa desliga o Flex de um anúncio na tela ("Desligar selecionados",
# 12/11/2026 — Vinicius trocou o "Desligar tudo" por ele: "dai selecionamos
# antes"). A escrita é a da emergência, só que de um anúncio e só em conta
# pronta (ver `desligar`); na trilha vira `desligar` com o `por`.
_DESLIGAR_PESSOA = "desligar_pessoa"
# M-1112: ligar de novo, no botão Flex, o anúncio que o botão desligou na conta que o robô ainda
# não controla pelo saldo (sem a regra, sem o Bling: volta como estava). Na trilha é "ligar".
_LIGAR_TAG = "ligar_tag"
MOTIVO_DESLIGADO_POR_PESSOA = "desligado por uma pessoa na tela"
# Começo do motivo na trilha quando o próprio sistema aprova LIGAR ("Aprovar
# sozinho", 13/11/2026) — a tela mostra "aprovado pelo sistema".
MOTIVO_APROVADO_SOZINHO = "aprovado sozinho pelo sistema (tudo certo)"
# Anúncio da lista `flex_robo_nao_mexe` (0595, pedido do dono em 09/12/2026):
# o robô só lê — a regra "quer" o que a plataforma mostra, e nada é escrito
# (rodada, passe rápido, venda sem peça). Começo do motivo na tela/trilha.
MOTIVO_ROBO_NAO_MEXE = "o robô não mexe neste anúncio (pedido do dono)"
# A conta pode ter Flex? (assinatura do ML / canal da loja Shopee): vale por
# 1 h — a assinatura muda raramente e é uma chamada por conta.
_VALIDADE_CONTA = timedelta(hours=1)
# Descoberta dos anúncios da conta (ML): uma vez por dia (e no primeiro uso);
# a que falhou tenta de novo em 1 h. Até 100 páginas de 100 ids por status e
# no máximo 3 contas por rodada (a rodada não pode ficar presa nisso).
_DESCOBERTA_A_CADA = timedelta(hours=24)
# A conta do ML que o robô controla (a saída do Flex na cidade do local, como a
# atlas e a fiore): o anúncio NOVO nasce com Flex e vende sem peça no .sp até
# ser descoberto (07/12/2026). Ela é descoberta de 30 em 30 min e antes das
# outras; a folga absorve o atraso do cron (senão "30 min" virava 45).
_DESCOBERTA_PRONTA_A_CADA = timedelta(minutes=30)
_DESCOBERTA_FOLGA = timedelta(minutes=2)
_DESCOBERTA_FALHOU_ESPERA = timedelta(hours=1)
_DESCOBERTA_MAX_PAGINAS = 100
_DESCOBERTA_CONTAS_POR_RODADA = 3
# A emergência redescobre a conta se a última descoberta tiver mais que isto:
# "desligar tudo" tem de ver o anúncio novo que o DaVinci não conhece.
_DESCOBERTA_EMERGENCIA = timedelta(hours=1)
MOTIVO_FORA_DO_DAVINCI = "anúncio fora do DaVinci — sem vínculo"
# Pedido Flex que ainda desconta do saldo: aberto no Bling e detectado há no
# máximo isso (a mesma janela do shipment check que o registra).
_JANELA_PEDIDOS = timedelta(days=30)
_SITUACOES_FECHADAS = (
    str(SITUACAO_ATENDIDO),
    str(SITUACAO_CANCELADO),
    str(SITUACAO_EM_ANDAMENTO),
    # Entregue e o caminho da devolução (23/11/2026): antes o pedido entregue
    # voltava a contar como em aberto — aviso de novo na tela e no saldo.
    *SITUACOES_DEPOIS_DO_ENVIO_STR,
    "excluido",
)
# A tela usa a mesma régua na lista "Pedidos Flex sem peça em SP"
# (routers/flex.py, `abertos=true`): pedido que já saiu, foi atendido,
# cancelado ou excluído não espera mais ninguém — menos o que SAIU sem ter
# ido ao .sp (abaixo), que espera o acerto do estoque.
SITUACOES_FECHADAS = _SITUACOES_FECHADAS
# Pedido que saiu (o Bling baixou o estoque dele). Se saiu pelo Flex SEM ter
# ido ao .sp, o Bling baixou o outro lote (.ci/.ra/.pi) mas a peça saiu de
# São Bernardo: o .sp do Bling fica com peça a mais até alguém transferir.
# O desconto continua até a pessoa marcar `flex_pedido.acertado_em`.
SITUACOES_SAIU = (
    str(SITUACAO_EM_ANDAMENTO),
    str(SITUACAO_ATENDIDO),
    *SITUACOES_DEPOIS_DO_ENVIO_STR,
)
# Recusa da plataforma ao DESLIGAR (403 "item down"/404 — o anúncio pausado
# pode responder assim): tenta de novo em 1 h. Antes eram 24 h, e o anúncio
# que o DaVinci reativava (estoque republicado) voltava a vender pelo Flex sem
# .sp até o dia seguinte.
_ESPERA_RECUSA_DESLIGAR = timedelta(hours=1)
# A Shopee aceitou a escrita e a releitura logo depois ainda mostra o anúncio
# como antes: espera (REPETIR), não erro — a tela mostra em cinza
# (components/LogisticaFlexAnuncios.vue procura "esperando ela mostrar").
SHOPEE_CONFIRMANDO = "a Shopee aceitou — esperando ela mostrar a mudança"
_ESPERA_MAXIMA = timedelta(hours=6)
# DESLIGAR que falhou num anúncio ATIVO (07/12/2026 — pedido 26120798GXWGPP da
# Victor Mei: a Shopee mostrou a Entrega Direta ligada umas 3 h depois do nosso
# desligar, e a espera crescente — 15, 30, 60 min… — deixou o anúncio vendendo
# pelo Flex sem peça em SP). A espera é curta (`espera_desligar_ativo`). Recusa
# (403 "item down", promoção) continua com 1 h e o anúncio pausado com a espera
# crescente.
_ESPERA_DESLIGAR_ATIVO = timedelta(minutes=3)
# Revisão de 07/12/2026 — o retorno em 3 min vale só para a falha passageira
# (rede, 5xx, 409). A Shopee "confirmando" espera 5, 10 e depois 20 min (de
# madrugada ela levou ~105 min, mediana, para mostrar; reescrever a cada 5 min
# dava ~20 update_item por anúncio sem efeito). Token quebrado, limite (429) e
# os outros erros voltam à espera crescente, com teto de 30 min (não as 6 h de
# antes: o anúncio está vendendo).
_ESPERA_CONFIRMANDO = timedelta(minutes=5)
_ESPERA_CONFIRMANDO_MAX = timedelta(minutes=20)
_FOLGA_CONFIRMANDO = timedelta(minutes=1)
_ESPERA_DESLIGAR_ATIVO_MAX = timedelta(minutes=30)
# As escritas da rodada param aqui (contado do começo dela). DESLIGAR não tem
# mais teto de quantidade por rodada (07/12/2026): o que não couber no tempo do
# job fica para a próxima (`adiados_prazo`). A rodada inteira (cron e
# Sincronizar) tem 900 s de job; os passes curtos (pedido Flex, aprovação),
# 300 s; o passe rápido da Shopee, 200 s (worker `_FLEX_RAPIDA_TIMEOUT_S`).
_PRAZO_ESCRITAS_S = 780
_PRAZO_ESCRITAS_CURTO_S = 240
_PRAZO_ESCRITAS_RAPIDA_S = 150
# Teto ALTO de DESLIGAR por conta e por rodada (revisão de 07/12/2026): sem ele,
# uma conta de outra cidade (~8 mil anúncios lidos ligados) que passasse a sair
# do local mandaria DELETE em todos de uma vez, gastando o limite do app que
# também serve pedidos e mensagens. O mais perigoso vai antes (`_perigo`); o
# resto fica para a rodada seguinte (`adiados_teto_desligar`).
_TETO_DESLIGAR_CONTA = 500
# DESLIGAR em paralelo, cada chamada num anúncio diferente (o mesmo da emergência).
_DESLIGAR_PARALELO = 4
# A rodada do cron espera a trava do motor até isso (revisão de 07/12/2026): o
# passe rápido (até 200 s) ou o gancho do pedido podem estar nela. O prazo das
# leituras e escritas da rodada conta desde o começo da espera.
ESPERA_TRAVA_RODADA_S = 120.0
# Passe rápido da Shopee (07/12/2026): entre uma rodada e outra, relê só os
# anúncios da Shopee que a regra NÃO quer ligados (lojas com a Entrega Direta
# ligada) e desliga o que estiver ligado — a "onda" de Entrega Direta ligada por
# fora aparece em minutos, não na rodada seguinte. Leitura de 50 em 50: 1.000
# anúncios = 20 chamadas por passe. Só ESCREVE nos anúncios lidos no próprio
# passe (revisão de 07/12/2026).
_TETO_LEITURAS_RAPIDA = 1000
_PRAZO_LEITURAS_RAPIDA_S = 90
# Pedido Flex sem peça no local (07/12/2026): o Flex do anúncio que vendeu é
# desligado na hora (`desligar_pela_venda`), sem esperar a rodada nem o teto.
_DESLIGAR_VENDA = "desligar_venda"
# Variações da Shopee (16/11/2026 — o vaivém dos anúncios com "xx1"): a lista
# INTEIRA do `get_model_list` guardada no estado vale para a regra; os
# anúncios que a regra quer ligados são relidos depois de `_MODELOS_VALIDADE`.
# LIGAR só com uma lista lida há menos de `_MODELOS_FRESCO_LIGAR` (senão lê na
# hora). Teto de leituras por rodada, folga entre uma e outra (a importação
# dorme 0,5 s) e a conta que falha N seguidas para nesta rodada.
_MODELOS_VALIDADE = timedelta(hours=3)
_MODELOS_FRESCO_LIGAR = timedelta(minutes=15)
_TETO_MODELOS_SHOPEE = 150
_FOLGA_MODELOS_S = 0.2
_MODELOS_FALHAS_SEGUIDAS = 5
MOTIVO_SEM_MODELOS = "não deu para ler as variações do anúncio na Shopee"
# Trilha do LIGAR barrado antes de chamar a plataforma (Bling sem confirmar,
# variações não lidas): não é escrita — `_nosso_pela_trilha` não conta.
_BARRADO_ANTES = "ignorado"

# M-1111 (18/12/2026) — "Preciso que o sistema faça uma varredura a cada 1 hora e, se tiver
# desligado o flex, ele ligue automaticamente", de forma persistente. Só com a chave do Flex pelo
# Estoque ligada (M-1110, `_varredura`); desligada, o robô de antes, letra por letra.
#   • Varredura de 1 hora: o anúncio que a regra quer LIGADO, em conta que o robô controla, é
#     relido pelo menos uma vez por hora (os outros seguem com `_RELER_NO_MAXIMO`); na fila ele vem
#     antes dos que só precisam de releitura. O teto de leituras do ML sobe o necessário, com
#     leitura em paralelo (`_LER_ML_PARALELO`), dentro do limite por minuto e do prazo.
#   • LIGAR com teto próprio por conta (`_TETO_LIGAR_CONTA`, como o do desligar), em paralelo,
#     parando no prazo e no 429 da conta — no lugar do teto geral `flex_teto_escritas_por_rodada`.
#   • Chamadas ao Flex do ML abaixo de `_ML_POR_MINUTO` por minuto, somando leituras e escritas
#     (o limite do ML é 1.000 por aplicação).
#   • Religar é persistente: a religada do anúncio desligado fora do DaVinci vai para o flex_log
#     com `MOTIVO_RELIGADO` (para contar quantas em 30 dias — GET /api/flex/tags).
#   • "Não autorizado" (o nome que o dono deu ao "Plataforma recusa"): a loja recusa LIGAR com um
#     erro que não é passageiro (fora 429, 5xx e rede) `_NAO_AUTORIZADO_SEGUIDAS` vezes seguidas e
#     há `_NAO_AUTORIZADO_DEPOIS` desde a 1ª — ou já é recusa definitiva (TIPOS_RECUSA). Aí tenta
#     1 vez por dia (`_NAO_AUTORIZADO_A_CADA`) por `_NAO_AUTORIZADO_POR` e para; sai sozinho com
#     o Flex lido ligado ou o anúncio voltando a ativo na loja. DESLIGAR não muda.
_RELER_QUER_LIGADO = timedelta(hours=1)
_TETO_LIGAR_CONTA = 500
_LIGAR_PARALELO = 4
_LER_ML_PARALELO = 4
_ML_POR_MINUTO = 540
# A espera do LIGAR que falhou (passageira, ou recusa que ainda não é Não autorizado) não passa
# de 1 hora com a varredura: a promessa é religar em até 1 hora.
_ESPERA_LIGAR_VARREDURA = timedelta(hours=1)
_NAO_AUTORIZADO_SEGUIDAS = 3
_NAO_AUTORIZADO_DEPOIS = timedelta(hours=24)
_NAO_AUTORIZADO_A_CADA = timedelta(days=1)
_NAO_AUTORIZADO_POR = timedelta(days=7)
NAO_AUTORIZADO = "Não autorizado"
MOTIVO_RELIGADO = "religado: desligado fora do DaVinci"
# O LIGAR barrado antes de chamar a loja pelo Bling (até a M-1110): com o Flex pelo Estoque o Bling
# não é mais conferido — a espera que ficou dele (até 6 h) é solta na 1ª rodada.
_BARRADO_PELO_BLING = ("ligar: o Bling ", "ligar: não deu para conferir o saldo")


def _varredura() -> bool:
    """M-1111 vale? Só com a chave do Flex pelo Estoque (M-1110) ligada."""
    from app.services import saldo_lojas_erp

    return saldo_lojas_erp.flex_pelo_estoque()


class _LimiteML:
    """No máximo `_ML_POR_MINUTO` chamadas ao Flex do ML em qualquer janela de 60 s, somando as
    leituras e as escritas do processo (a rodada, o passe na hora, a emergência e o botão Flex).
    Só com a varredura (M-1111): sem ela o ML é lido e escrito em série, como antes."""

    def __init__(self) -> None:
        self._marcas: list[float] = []
        self._trava: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _trava_do_loop(self) -> asyncio.Lock:
        # Uma trava por event loop (o worker tem um; os testes, um por teste).
        loop = asyncio.get_running_loop()
        if self._trava is None or self._loop is not loop:
            self._trava, self._loop = asyncio.Lock(), loop
        return self._trava

    async def vaga(self) -> None:
        if not _varredura():
            return
        async with self._trava_do_loop():
            while True:
                agora = time.monotonic()
                self._marcas = [t for t in self._marcas if t > agora - 60.0]
                if len(self._marcas) < _ML_POR_MINUTO:
                    self._marcas.append(agora)
                    return
                await asyncio.sleep(max(0.05, self._marcas[0] + 60.0 - agora))


_limite_ml = _LimiteML()


def recusa_da_loja(res: flex_api.ResultadoFlex) -> bool:
    """M-1111: a loja recusou LIGAR com um erro que não é passageiro? Passageiros: 429 (e o "rate
    limit" da Shopee), 5xx e rede (sem código HTTP). O token recusado (401/403 sem "item down") é da
    conta, não do anúncio: também não conta. A recusa definitiva (TIPOS_RECUSA) conta."""
    if res.ok:
        return False
    if res.tipo in flex_api.TIPOS_RECUSA:
        return True
    if res.tipo == flex_api.SEM_PERMISSAO or limite_da_conta(res):
        return False
    st = res.status_http
    return st is not None and 400 <= st < 500 and st != 429


def _sem_recusa(est: FlexAnuncioEstado) -> bool:
    """Tira a recusa e o Não autorizado do estado (lido ligado, ligou, voltou a ativo na loja).
    Devolve se havia alguma coisa."""
    havia = bool(est.recusa or est.recusas or est.recusa_desde is not None or est.nao_autorizado_em)
    est.recusa = None
    est.recusas = 0
    est.recusa_desde = None
    est.nao_autorizado_em = None
    return havia


def _virar_nao_autorizado(est: FlexAnuncioEstado, texto: str, agora: datetime) -> None:
    """M-1111 item 6: o anúncio fica Não autorizado, com o texto da recusa e o número de
    tentativas; a próxima é daqui a 1 dia (item 7)."""
    est.nao_autorizado_em = est.nao_autorizado_em or agora
    tentativas = max(int(est.tentativas or 0), int(est.recusas or 0), 1)
    texto = texto.split(" — ", 1)[0] if " tentativa" in texto else texto
    est.recusa = f"{texto} — {tentativas} tentativa{'s' if tentativas != 1 else ''}"[:500]
    est.desejado = INELEGIVEL
    est.motivo = f"{NAO_AUTORIZADO}: {est.recusa}"[:500]
    est.aguardando_aprovacao = False
    est.aprovado_em = None
    est.aprovado_por = None
    est.proxima_tentativa = agora + _NAO_AUTORIZADO_A_CADA


def nao_autorizado_tenta_hoje(
    nao_autorizado_em: datetime | None, proxima_tentativa: datetime | None, agora: datetime
) -> bool:
    """M-1111 item 7: o Não autorizado ainda tenta (dentro dos 7 dias) e a tentativa do dia chegou?
    Pura."""
    if nao_autorizado_em is None or agora - nao_autorizado_em >= _NAO_AUTORIZADO_POR:
        return False
    return proxima_tentativa is None or proxima_tentativa <= agora


def _agora() -> datetime:
    return datetime.now(UTC)


# =============================================================================
# Regra pura
# =============================================================================


@dataclass(frozen=True)
class ConfigFlex:
    """Os números da regra (flex_* do .env)."""

    n_liga: int = 3
    n_desliga: int = 1
    kits: bool = False
    # 0 = sem limite (de fábrica desde 11/11/2026; antes 2).
    max_anuncios_por_familia: int = 0

    def __post_init__(self) -> None:
        # Ligar com saldo 0 nunca; e o piso de desligar não passa o de ligar
        # (configuração trocada viraria "liga e desliga na mesma rodada").
        object.__setattr__(self, "n_liga", max(1, int(self.n_liga)))
        object.__setattr__(self, "n_desliga", min(max(0, int(self.n_desliga)), self.n_liga))
        object.__setattr__(
            self, "max_anuncios_por_familia", max(0, int(self.max_anuncios_por_familia))
        )

    @classmethod
    def das_configuracoes(cls, *, estoque: bool | None = None) -> ConfigFlex:
        """Os números da regra. `estoque` (M-707): a regra do Estoque de venda — liga com 1 ou
        mais, desliga com 0 ou menos; None = a da posição da chave (Ligado: ela; senão, o .env)."""
        s = get_settings()
        if estoque is None:
            estoque = flex_config.estoque_venda() == flex_config.ESTOQUE_LIGADO
        return cls(
            n_liga=ESTOQUE_LIGA_COM if estoque else s.flex_n_liga,
            n_desliga=ESTOQUE_LIGA_COM if estoque else s.flex_n_desliga,
            # A tela vence o .env (0475, 12/11/2026 — "Kits entram").
            kits=flex_config.kits(),
            max_anuncios_por_familia=s.flex_max_anuncios_por_familia,
        )


# M-707 item 4: com o Estoque de venda, liga com 1 ou mais e desliga com 0 ou menos.
ESTOQUE_LIGA_COM = 1


# De onde veio a variação (ver `montar_anuncios`).
VINCULO_VIVO = "vivo"  # vínculo vivo: o DaVinci manda o estoque dela
VINCULO_MORTO = "morto"  # só vínculo morto: o DaVinci parou de mandar estoque
VINCULO_SEM = "sem"  # a plataforma tem a variação e o DaVinci nunca a vinculou


@dataclass(frozen=True)
class Variacao:
    """Uma variação do anúncio: a de um vínculo vivo — ou, para a regra NEGAR
    o Flex, a que o DaVinci não controla (vínculo morto, ou a variação que o
    anúncio tem na plataforma e nenhum vínculo cobre)."""

    sku: str | None  # products.sku do vínculo (None = produto não achado)
    ativo: bool = True  # products.situacao == 'A'
    # product_links.stock: o último número enviado ao anúncio. 0 = a variação
    # não está à venda agora; None = nunca enviado (não se sabe: conta).
    estoque_publicado: int | None = None
    vinculo: str = VINCULO_VIVO
    # Id da variação na plataforma (ML variation id, Shopee model_id) — só
    # para o motivo dizer QUAL variação, quando ela não tem SKU.
    ref: str | None = None


@dataclass(frozen=True)
class Anuncio:
    integration_id: UUID
    external_id: str
    plataforma: str  # 'ml' | 'shopee'
    variacoes: tuple[Variacao, ...] = ()
    observado: str | None = None  # 'ligado' | 'desligado' | None (não lido)
    desejado_anterior: str | None = None
    recusa: str | None = None
    # Uma pessoa aprovou ligar (e a aprovação ainda vale): passa na frente no
    # limite por família — a escolha explícita vale mais que a ordem.
    aprovado: bool = False
    # Vínculo mais antigo do anúncio: desempate do limite por família.
    desde: datetime | None = None
    # A CONTA não pode ter Flex (ML sem assinatura "in", Shopee com a Entrega
    # Direta desligada na loja) — o porquê; None = a conta pode.
    bloqueio: str | None = None
    # O DaVinci conhece o anúncio (vínculo ou importação)? False = só existe
    # no estado — achado pela descoberta da conta, ou o vínculo morreu e saiu
    # da importação.
    conhecido: bool = True
    # Status na plataforma (active, paused, under_review, inactive, closed) e
    # quando foi visto; None = não se sabe (vale como ativo).
    status: str | None = None
    status_em: datetime | None = None
    # O motor consegue LIGAR o Flex aqui? Shopee com `flex_shopee_escrita`
    # desligado: não — pedir aprovação seria um botão que não faz nada.
    pode_ligar: bool = True
    # O Flex ligado agora foi o DaVinci que ligou (13/11/2026)? Só ele ganha a
    # histerese: o ligado POR FORA (app da loja, Seller Center, padrão da
    # conta) precisa do saldo de ligar (`n_liga`) para continuar ligado. Ver
    # `_ligados_pelo_davinci`.
    ligado_pelo_davinci: bool = False
    # Variações (16/11/2026): os ids que um vínculo VIVO cobre ("" = o
    # anúncio sem variação) e os que só têm vínculo morto — para refazer as
    # variações sem vínculo quando chega a lista inteira da Shopee
    # (`_com_modelos`). `importado_em`: a importação mais nova do anúncio;
    # `modelos_em`: quando a lista inteira foi lida (None = nunca).
    cobertas: frozenset[str] = frozenset()
    refs_mortas: frozenset[str] = frozenset()
    importado_em: datetime | None = None
    modelos_em: datetime | None = None
    # A importação, mais nova que a lista guardada, trouxe uma variação sem
    # vínculo que a lista não tem: a lista está velha — relê na rodada.
    modelos_atrasados: bool = False
    # Leituras da lista que falharam seguidas e a última tentativa: espera
    # crescente e fim da fila (revisão de 16/11/2026).
    modelos_falhas: int = 0
    modelos_tentativa_em: datetime | None = None
    # A tag em uso da conta (M-370); None = o local de saída.
    tag: flex_local.TagDaConta | None = None
    # Na lista `flex_robo_nao_mexe` (0595): o porquê; None = o robô segue a
    # regra. Ver `MOTIVO_ROBO_NAO_MEXE`.
    nao_mexe: str | None = None

    @property
    def chave(self) -> tuple[UUID, str]:
        return (self.integration_id, self.external_id)


@dataclass(frozen=True)
class SaldoSp:
    """Saldo Flex de UM SKU .sp."""

    sku_sp: str
    estoque: int | None  # products.stock do .sp ativo; None = não existe ativo
    # Pedidos Flex fora do .sp: os em aberto e os que já SAÍRAM sem passar pelo
    # .sp e ainda esperam o acerto do estoque (ver `calcular_saldos`).
    pendentes: int = 0
    # Pedidos Flex que o robô levou ao .sp, mas cuja reserva ainda não chegou
    # ao `products.stock` (o produto não foi atualizado depois da troca).
    movidos: int = 0

    @property
    def saldo(self) -> int | None:
        if self.estoque is None:
            return None
        return self.estoque - self.pendentes - self.movidos


@dataclass(frozen=True)
class Decisao:
    desejado: str  # ligado | desligado | inelegivel
    motivo: str
    familias: tuple[str, ...] = ()
    saldo: int | None = None  # menor saldo Flex entre as famílias
    skus_sp: tuple[str, ...] = field(default=(), compare=False)


def _no_lote(peca: str, lote: str) -> bool:
    """A peça do código é deste lote? A tag que SUFFIX_TAGS não conhece (.dv),
    pelo fim do código."""
    return lote_de(peca) == lote or (lote not in SUFFIX_TAGS and peca.endswith(f".{lote}"))


def _na_tag(low: str, *, kits: bool, tag: flex_local.TagDaConta) -> tuple[str, str] | str:
    """`analisar_sku` na tag que não é lote de venda (.cd, .dv — M-365), peça a
    peça: com um lote de venda ou a própria tag; sem tag, só o código de
    `tag.sem_tag`, que já é o produto. Tags misturadas: não tem produto."""
    pecas = [p.strip() for p in low.split("+") if p.strip()]
    lotes = {tag.lote if p in tag.sem_tag or _no_lote(p, tag.lote) else lote_de(p) for p in pecas}
    lote = lotes.pop() if len(lotes) == 1 else None
    if lote is None or lote not in (tag.lote, *LOTES_DE_VENDA):
        return f"{low}: sem lote de venda (ou kit com lotes misturados)"
    if "+" in low and not kits:
        return f"{low}: kit — kits fora do Flex nesta fase (flex_kits)"
    return (
        "+".join(p if p in tag.sem_tag else p[: -len(lote) - 1] for p in pecas),
        "+".join(p if p in tag.sem_tag else p[: -len(lote)] + tag.lote for p in pecas),
    )


def analisar_sku(
    sku: str | None, *, kits: bool, tag: flex_local.TagDaConta | None = None
) -> tuple[str, str] | str:
    """(família, SKU .sp) da variação, ou o motivo de não ter Flex.

    Família = `chave_familia` (sem lote; kit misturado, `cd`/`us` e SKU sem
    lote não formam). O .sp é `sku_alvo` só nos pedaços que têm lote
    (`dg053.ci+x1` → `dg053.sp+x1`). `tag`: a da conta no lugar do .sp."""
    low = (sku or "").strip().lower()
    if not low:
        return "variação sem produto no DaVinci"
    if tag is not None and tag.lote not in LOTES_DE_VENDA:
        return _na_tag(low, kits=kits, tag=tag)
    familia = chave_familia(low)
    info = analisa_codigo(low)
    if familia is None or info is None:
        return f"{low}: sem lote de venda (ou kit com lotes misturados)"
    _base, lote = info
    if lote not in LOTES_DE_VENDA:  # defesa: chave_familia já filtra
        return f"{low}: lote .{lote} fora dos lotes de venda"
    if "+" in low and not kits:
        return f"{low}: kit — kits fora do Flex nesta fase (flex_kits)"
    return familia, sku_alvo(low, lote, _lote_flex(tag))


def _estado_atual(anuncio: Anuncio) -> str:
    """Para a histerese: o que a plataforma mostrou; sem leitura, a decisão
    anterior."""
    if anuncio.observado in (LIGADO, DESLIGADO):
        return anuncio.observado
    return LIGADO if anuncio.desejado_anterior == LIGADO else DESLIGADO


def _nome_variacao(v: Variacao) -> str:
    sku = (v.sku or "").strip().lower()
    if sku:
        return sku
    return f"id {v.ref}" if v.ref else "sem SKU"


_STATUS_TEXTO = {
    "paused": "pausado",
    "under_review": "em revisão",
    "inactive": "inativo",
    "closed": "encerrado",
}
# Shopee sem `flex_shopee_escrita`: o motor só confere; ligar é à mão.
_SHOPEE_SO_LEITURA = "Shopee só leitura (flex_shopee_escrita)"


def ativo_na_plataforma(status: str | None) -> bool:
    """Status desconhecido vale como ativo (o anúncio do vínculo vivo que
    nunca foi importado nem descoberto) — a leitura e a regra seguem."""
    return status in (None, "", flex_api.STATUS_ATIVO)


def decidir(
    anuncio: Anuncio,
    saldos: Mapping[str, SaldoSp],
    cfg: ConfigFlex,
    tag: flex_local.TagDaConta | None = None,
) -> Decisao:
    """O que a regra quer para UM anúncio (sem o limite por família — ver
    `decidir_lote`). Pura: nada de banco, nada de API. `tag`: a da conta
    (M-365) ou a em uso (M-370); sem ela, o local de saída."""
    tag = tag or anuncio.tag
    if anuncio.nao_mexe:
        # O dono pediu para o robô não mexer (0595): a regra "quer" o que a
        # plataforma mostra — nada a ligar nem a desligar, nada a aprovar, e a
        # tela não acusa "deveria desligar". O que a regra diria fica no motivo.
        base = decidir(replace(anuncio, nao_mexe=None), saldos, cfg, tag)
        return Decisao(
            _estado_atual(anuncio),
            f"{MOTIVO_ROBO_NAO_MEXE} — {anuncio.nao_mexe}; pela regra: {base.motivo}",
            base.familias,
            base.saldo,
            base.skus_sp,
        )
    if anuncio.bloqueio:
        # A conta não pode ter Flex: nada por anúncio adianta (nem pedir
        # aprovação — a aprovação não ligaria nada). A decisão e o motivo são
        # os da CONTA, mas as famílias e as peças em São Bernardo vêm da regra
        # de sempre (11/11/2026): sem isso a tela mostrava "—" em 22 mil linhas
        # e não dava para ver quais anúncios teriam Flex quando a conta ficar
        # pronta (saída do Flex trocada, Entrega Direta ligada na loja).
        base = decidir(replace(anuncio, bloqueio=None), saldos, cfg, tag)
        return Decisao(INELEGIVEL, anuncio.bloqueio, base.familias, base.saldo, base.skus_sp)
    if not anuncio.variacoes:
        if not anuncio.conhecido:
            return Decisao(DESLIGADO, MOTIVO_FORA_DO_DAVINCI)
        return Decisao(INELEGIVEL, "anúncio sem vínculo vivo com produto do DaVinci")
    if not ativo_na_plataforma(anuncio.status):
        # Pausado/em revisão/inativo: não vende agora — não ocupa vaga da
        # família e não pede aprovação. Com Flex ligado, desliga: quando for
        # reativado (o DaVinci republica o estoque e o ML reativa sozinho), não
        # pode voltar vendendo pelo Flex sem a regra ter olhado o saldo.
        rotulo = _STATUS_TEXTO.get(anuncio.status or "", anuncio.status or "")
        return Decisao(
            DESLIGADO, f"anúncio {rotulo} na plataforma — o Flex fica desligado até reativar"
        )
    # Variação que o DaVinci não controla: o Flex vale para o anúncio INTEIRO,
    # então ela também sairia de São Bernardo — e o DaVinci não sabe se há
    # peça. Vale mesmo com estoque 0 (o estoque dela não é mandado por aqui).
    for v in anuncio.variacoes:
        if v.vinculo == VINCULO_MORTO:
            return Decisao(
                INELEGIVEL, f"variação {_nome_variacao(v)} com vínculo morto no DaVinci"
            )
        if v.vinculo == VINCULO_SEM:
            return Decisao(
                INELEGIVEL, f"variação {_nome_variacao(v)} sem vínculo com produto do DaVinci"
            )
    # Variação parada (estoque publicado 0) só fica fora da conta quando o
    # .sp dela existe: quando o estoque voltar a ser publicado, ela volta a
    # vender pelo Flex sem passar pelo motor — sem .sp não há peça em SP.
    vendaveis: list[Variacao] = []
    for v in anuncio.variacoes:
        if v.estoque_publicado is not None and v.estoque_publicado <= 0:
            r = analisar_sku(v.sku, kits=cfg.kits, tag=tag)
            sp = None if isinstance(r, str) else saldos.get(r[1])
            if sp is not None and sp.estoque is not None:
                continue
            falta = r if isinstance(r, str) else f"{r[1]} não existe ativo"
            return Decisao(
                INELEGIVEL,
                f"variação {_nome_variacao(v)} parada sem .{_lote_flex(tag)} ({falta}) — volta a "
                "vender quando o estoque for publicado",
            )
        vendaveis.append(v)
    if not vendaveis:
        return Decisao(DESLIGADO, "nenhuma variação com estoque publicado")

    pares: list[tuple[str, str]] = []
    for v in vendaveis:
        if not v.ativo:
            return Decisao(INELEGIVEL, f"{(v.sku or '?').lower()}: produto inativo ou excluído")
        r = analisar_sku(v.sku, kits=cfg.kits, tag=tag)
        if isinstance(r, str):
            return Decisao(INELEGIVEL, r)
        pares.append(r)
    familias = tuple(sorted({f for f, _ in pares}))
    skus_sp = tuple(sorted({s for _, s in pares}))

    saldos_sp: list[tuple[str, int]] = []
    for sku_sp in skus_sp:
        sp = saldos.get(sku_sp)
        if sp is None or sp.saldo is None:
            return Decisao(
                INELEGIVEL,
                f"{sku_sp} não existe ativo — sem estoque .{_lote_flex(tag)} conhecido, nunca liga",
                familias,
                None,
                skus_sp,
            )
        saldos_sp.append((sku_sp, sp.saldo))
    sku_menor, menor = min(saldos_sp, key=lambda par: (par[1], par[0]))

    if menor < cfg.n_desliga:
        d = Decisao(
            DESLIGADO,
            f"saldo Flex {menor} em {sku_menor} abaixo de {cfg.n_desliga}",
            familias,
            menor,
            skus_sp,
        )
    elif menor >= cfg.n_liga:
        d = Decisao(
            LIGADO,
            f"saldo Flex {menor} em {sku_menor} (liga com {cfg.n_liga})",
            familias,
            menor,
            skus_sp,
        )
    elif _estado_atual(anuncio) == LIGADO and (
        anuncio.ligado_pelo_davinci or not anuncio.pode_ligar
    ):
        # Shopee só leitura (`pode_ligar` False): todo Flex é ligado à mão no
        # Seller Center e o motor não desliga — segue a histerese de antes.
        d = Decisao(
            LIGADO,
            f"saldo Flex {menor} em {sku_menor}: entre {cfg.n_desliga} e {cfg.n_liga}, "
            "continua ligado (histerese)",
            familias,
            menor,
            skus_sp,
        )
    elif anuncio.observado == LIGADO:
        # Ligado POR FORA do DaVinci, com a leitura dizendo ligado (sem leitura
        # ninguém sabe: cai no "precisa de N para ligar"). 13/11/2026: um app
        # da loja ligou a Entrega Direta em massa na Shopee e a histerese
        # segurou 45 anúncios com 1–2 peças em São Bernardo, cada peça em até
        # 8 anúncios. Quem não foi ligado aqui precisa do saldo de LIGAR.
        d = Decisao(
            DESLIGADO,
            f"saldo Flex {menor} em {sku_menor}: ligado fora do DaVinci — precisa de "
            f"{cfg.n_liga} para continuar ligado",
            familias,
            menor,
            skus_sp,
        )
    else:
        d = Decisao(
            DESLIGADO,
            f"saldo Flex {menor} em {sku_menor}: precisa de {cfg.n_liga} para ligar",
            familias,
            menor,
            skus_sp,
        )
    sem_composicao = tag.sem_composicao.intersection("+".join(skus_sp).split("+")) if tag else ()
    if d.desejado == LIGADO and sem_composicao and anuncio.observado != LIGADO:
        # Kit de que não se sabe as peças (M-370): alguma pode não ser da tag.
        return replace(
            d, desejado=INELEGIVEL, motivo=f"{min(sem_composicao)}: kit sem a composição"
        )
    if d.desejado == LIGADO and anuncio.recusa:
        # M-1111: com a varredura, a recusa se chama "Não autorizado" (o nome do dono).
        quem = NAO_AUTORIZADO if _varredura() else "a plataforma recusou ligar"
        return replace(d, desejado=INELEGIVEL, motivo=f"{quem}: {anuncio.recusa}")
    if d.desejado == LIGADO and not anuncio.pode_ligar and anuncio.observado != LIGADO:
        # O motor não liga aqui (Shopee só leitura): não pede aprovação nem
        # toma a vaga da família de um anúncio que ele consegue ligar. Ligado
        # à mão (observado ligado) continua contando — ele vende pelo Flex.
        return replace(d, desejado=DESLIGADO, motivo=f"{_SHOPEE_SO_LEITURA} — {d.motivo}")
    return d


def _ordem_limite(anuncio: Anuncio) -> tuple:
    """Quem fica com o Flex quando a família passa do limite — determinística:
    1º quem JÁ está ligado na plataforma (não troca o Flex de anúncio à toa);
    2º quem uma pessoa aprovou;
    3º quem a regra já queria ligado (aprovação pedida);
    4º o anúncio mais antigo no DaVinci (vínculo mais velho);
    5º o id (conta, anúncio). O DaVinci não guarda vendas por anúncio, por
    isso "mais vendas" não entra."""
    return (
        0 if anuncio.observado == LIGADO else 1,
        0 if anuncio.aprovado else 1,
        0 if anuncio.desejado_anterior == LIGADO else 1,
        anuncio.desde or datetime.max.replace(tzinfo=UTC),
        str(anuncio.integration_id),
        anuncio.external_id,
    )


def decidir_lote(
    anuncios: Iterable[Anuncio],
    saldos: Mapping[str, SaldoSp],
    cfg: ConfigFlex,
    tag: flex_local.TagDaConta | None = None,
) -> dict[tuple[UUID, str], Decisao]:
    """`decidir` de cada anúncio + o limite de anúncios ligados por família
    (0 = sem limite)."""
    lista = list(anuncios)
    decisoes = {a.chave: decidir(a, saldos, cfg, tag) for a in lista}
    if cfg.max_anuncios_por_familia <= 0:
        return decisoes
    contagem: Counter[tuple[str, str]] = Counter()
    for a in sorted((a for a in lista if decisoes[a.chave].desejado == LIGADO), key=_ordem_limite):
        d = decisoes[a.chave]
        lote = _lote_flex(tag or a.tag)
        cheia = next(
            (f for f in d.familias if contagem[lote, f] >= cfg.max_anuncios_por_familia), None
        )
        if cheia is None:
            contagem.update((lote, f) for f in d.familias)
            continue
        decisoes[a.chave] = replace(
            d,
            desejado=DESLIGADO,
            motivo=(
                f"limite de {cfg.max_anuncios_por_familia} anúncio(s) com Flex na família "
                f"{cheia} — {d.motivo}"
            ),
        )
    return decisoes


def com_tags_desligadas(
    decisoes: Mapping[tuple[UUID, str], Decisao],
    anuncios: Iterable[Anuncio],
    desligadas: Mapping[UUID, tuple[UUID, str]],
) -> dict[tuple[UUID, str], Decisao]:
    """M-1112, pura: na conta cuja tag (coluna Flex de Cadastros › Contas) está desligada no botão
    Flex, a regra quer DESLIGADO com o motivo "Desligado no botão Flex por FULANO em dd/mm" — nada
    é ligado e o que alguém ligar na conta é desligado. O saldo da decisão fica (a tela conta os
    "com saldo" que voltam ao ligar a tag)."""
    out = dict(decisoes)
    if not desligadas:
        return out
    for a in anuncios:
        tag = desligadas.get(a.integration_id)
        if tag is not None and a.chave in out:
            out[a.chave] = replace(out[a.chave], desejado=DESLIGADO, motivo=tag[1])
    return out


# =============================================================================
# Banco: anúncios, saldos, estados
# =============================================================================


_SHOPEE_ITEM_MODELO = re.compile(r"^([0-9]+)_[0-9]+$")


def _id_anuncio(plataforma: str, external_id: Any) -> str:
    """Id do anúncio como a plataforma o quer. A importação da Shopee às vezes
    grava `item_model` no anúncio importado — o anúncio é a primeira parte."""
    ext = str(external_id or "").strip()
    if plataforma == flex_envio.PLATAFORMA_SHOPEE:
        m = _SHOPEE_ITEM_MODELO.match(ext)
        if m:
            return m.group(1)
    return ext


async def integracoes_permitidas(
    session: AsyncSession, contas: Collection[UUID]
) -> dict[UUID, Integration]:
    """As contas de `flex_contas` que existem, são ML/Shopee e não estão
    arquivadas. Lista vazia = nenhuma (negação por padrão)."""
    if not contas:
        return {}
    rows = await session.execute(
        select(Integration).where(
            Integration.id.in_(list(contas)),
            Integration.platform.in_([IntegrationPlatform.ML, IntegrationPlatform.SHOPEE]),
            Integration.archived_at.is_(None),
        )
    )
    return {i.id: i for i in rows.scalars().all()}


def _plataforma_de(integ: Integration) -> str | None:
    return flex_envio.plataforma_flex(integ.platform)


def _chave_variacao(variation_id: Any) -> str:
    """Id da variação para casar vínculo × variação da plataforma. Anúncio sem
    variação: ML grava NULL, Shopee "0" — os dois viram ""."""
    v = str(variation_id if variation_id is not None else "").strip()
    return "" if v in ("", "0", "None") else v


def _sku_ml_variacao(variacao: Mapping[str, Any]) -> str | None:
    """SKU da variação do ML no `listings.raw_data` — a mesma ordem da
    importação (ml._iter_ml_variants): SELLER_SKU, seller_custom_field, sku."""
    for attr in variacao.get("attributes") or []:
        if isinstance(attr, Mapping) and str(attr.get("id") or "").upper() == "SELLER_SKU":
            sku = str(attr.get("value_name") or attr.get("value") or "").strip()
            if sku:
                return sku
    for campo in ("seller_custom_field", "sku"):
        sku = str(variacao.get(campo) or "").strip()
        if sku:
            return sku
    return None


def _int_ou_none(v: Any) -> int | None:
    try:
        return None if v is None else int(v)
    except (TypeError, ValueError):
        return None


def variacoes_da_plataforma(plataforma: str, raw: Any) -> list[tuple[str, str | None, int | None]]:
    """As variações que o anúncio tinha na plataforma na última importação
    (`listings.raw_data`): [(id da variação, SKU, estoque)].

    ML: o item inteiro, com `variations[]` (cada uma com SELLER_SKU e
    `available_quantity`); item sem variação não entra (o vínculo do anúncio
    o cobre). Shopee: a importação guarda UM modelo por linha (`{"item",
    "model"}`) — a lista completa só existe somando as linhas de `item_model`;
    o que a linha tiver entra."""
    if not isinstance(raw, Mapping):
        return []
    out: list[tuple[str, str | None, int | None]] = []
    if plataforma == flex_envio.PLATAFORMA_ML:
        for v in raw.get("variations") or []:
            if not isinstance(v, Mapping):
                continue
            ref = _chave_variacao(v.get("id"))
            if ref:
                out.append((ref, _sku_ml_variacao(v), _int_ou_none(v.get("available_quantity"))))
        return out
    if plataforma == flex_envio.PLATAFORMA_SHOPEE:
        modelo = raw.get("model")
        if isinstance(modelo, Mapping):
            ref = _chave_variacao(modelo.get("model_id"))
            if ref:
                estoque = ((modelo.get("stock_info_v2") or {}).get("summary_info") or {}).get(
                    "total_available_stock"
                )
                sku = str(modelo.get("model_sku") or "").strip() or None
                out.append((ref, sku, _int_ou_none(estoque)))
    return out


def _mais_novo(a: datetime | None, b: datetime | None) -> bool:
    """`a` é pelo menos tão novo quanto `b`? (sem data nunca ganha de data)."""
    return a is not None and (b is None or a >= b)


async def montar_anuncios(
    session: AsyncSession, integracoes: Mapping[UUID, Integration]
) -> list[Anuncio]:
    """Os anúncios das contas, agrupados por (conta, anúncio).

    Fonte principal: os vínculos VIVOS (`morto_desde IS NULL`) — cada um é uma
    variação com o produto (SKU, situação) e o último estoque enviado. A
    ligação anúncio → família é refeita a cada rodada (o SKU pode ter sido
    trocado no marketplace — crítica C4).

    O Flex vale para o anúncio INTEIRO, então a regra precisa ver TODAS as
    variações dele, não só as que o DaVinci controla. Entram também, para a
    regra NEGAR o Flex (revisão de 02/10/2026):
      • a variação que só tem vínculo MORTO (o DaVinci parou de mandar o
        estoque dela; o duplicado da 0333 não conta — outro vínculo vivo
        cobre a mesma variação);
      • a variação que o anúncio tem na plataforma (`listings.raw_data`, a
        foto da última importação) e nenhum vínculo vivo cobre — a cor que
        nunca foi vinculada continua vendendo.

    Negação por padrão: anúncio importado (`listings`, não encerrado) da conta
    que não tem vínculo vivo entra SEM variações vivas — a regra o dá como
    inelegível e, se o Flex estiver ligado nele, desliga.

    Status (revisão de 02/10/2026): o `listings.status` da última importação
    (com `imported_at`) vai para o anúncio — inclusive o encerrado que ainda
    tem vínculo vivo. `_com_estado` troca pelo do estado quando o do estado
    for mais novo (descoberta da conta, leitura da Shopee)."""
    if not integracoes:
        return []
    ids = list(integracoes)
    plataforma = {iid: _plataforma_de(i) for iid, i in integracoes.items()}
    variacoes: dict[tuple[UUID, str], list[Variacao]] = defaultdict(list)
    cobertas: dict[tuple[UUID, str], set[str]] = defaultdict(set)
    mortas: dict[tuple[UUID, str], dict[str, Variacao]] = defaultdict(dict)
    desde: dict[tuple[UUID, str], datetime] = {}
    rows = await session.execute(
        select(
            ProductLink.integration_id,
            ProductLink.external_id,
            ProductLink.variation_id,
            ProductLink.stock,
            ProductLink.created_at,
            ProductLink.morto_desde,
            ProductLink.morto_motivo,
            Product.sku,
            Product.situacao,
        )
        .join(Product, Product.id == ProductLink.product_id)
        .where(
            ProductLink.integration_id.in_(ids),
            ProductLink.platform.in_([IntegrationPlatform.ML, IntegrationPlatform.SHOPEE]),
        )
    )
    for r in rows.all():
        p = plataforma.get(r.integration_id)
        ext = _id_anuncio(p or "", r.external_id)
        if p is None or not ext:
            continue
        chave = (r.integration_id, ext)
        ref = _chave_variacao(r.variation_id)
        if r.morto_desde is not None:
            if not eh_duplicado(r.morto_motivo):
                mortas[chave].setdefault(
                    ref,
                    Variacao(
                        sku=r.sku,
                        ativo=(r.situacao or "") == "A",
                        estoque_publicado=r.stock,
                        vinculo=VINCULO_MORTO,
                        ref=ref or None,
                    ),
                )
            continue
        cobertas[chave].add(ref)
        variacoes[chave].append(
            Variacao(
                sku=r.sku,
                ativo=(r.situacao or "") == "A",
                estoque_publicado=r.stock,
                ref=ref or None,
            )
        )
        if r.created_at is not None and (chave not in desde or r.created_at < desde[chave]):
            desde[chave] = r.created_at

    # Vínculo morto de uma variação que outro vínculo vivo cobre (o vínculo foi
    # refeito) não pesa; o resto entra como variação sem controle. Só nos
    # anúncios que ainda têm vínculo vivo: o anúncio todo morto (excluído ou
    # encerrado na plataforma) não gasta leitura — se estiver na importação
    # ou já tiver estado gravado, a regra já o nega por não ter vínculo vivo.
    for chave, por_ref in mortas.items():
        if chave not in cobertas:
            continue
        for ref, v in por_ref.items():
            if ref not in cobertas[chave]:
                variacoes[chave].append(v)

    # Só os pedaços do `raw_data` que importam (as variações do ML, o modelo
    # da Shopee) — o item inteiro tem fotos, atributos e descrição, e a
    # rodada lê todos os anúncios das contas a cada 15 min.
    importados = await session.execute(
        select(
            Listing.integration_id,
            Listing.external_id,
            Listing.status,
            Listing.imported_at,
            Listing.raw_data["variations"].label("variations"),
            Listing.raw_data["model"].label("model"),
        ).where(Listing.integration_id.in_(ids))
    )
    vistas: dict[tuple[UUID, str], set[str]] = defaultdict(set)
    status: dict[tuple[UUID, str], tuple[str, datetime | None]] = {}
    importado: dict[tuple[UUID, str], datetime] = {}
    for iid, ext_bruto, st, quando, ml_variacoes, shopee_modelo in importados.all():
        p = plataforma.get(iid)
        ext = _id_anuncio(p or "", ext_bruto)
        if p is None or not ext:
            continue
        chave = (iid, ext)
        valor = getattr(st, "value", st)
        # Shopee: uma linha por modelo — vale a importação mais nova.
        anterior = status.get(chave)
        if valor and (anterior is None or _mais_novo(quando, anterior[1])):
            status[chave] = (str(valor), quando)
        if st == ListingStatus.CLOSED:
            continue  # encerrado não entra pela importação (só o status, acima)
        variacoes.setdefault(chave, [])
        if quando is not None and (chave not in importado or quando > importado[chave]):
            importado[chave] = quando
        raw = {"variations": ml_variacoes, "model": shopee_modelo}
        for ref, sku, estoque in variacoes_da_plataforma(p, raw):
            if ref in cobertas.get(chave, set()) or ref in vistas[chave]:
                continue
            if ref in mortas.get(chave, {}):
                continue  # já entrou como vínculo morto
            vistas[chave].add(ref)
            variacoes[chave].append(
                Variacao(sku=sku, estoque_publicado=estoque, vinculo=VINCULO_SEM, ref=ref)
            )

    return [
        Anuncio(
            integration_id=iid,
            external_id=ext,
            plataforma=plataforma[iid] or "",
            variacoes=tuple(vs),
            desde=desde.get((iid, ext)),
            status=status[(iid, ext)][0] if (iid, ext) in status else None,
            status_em=status[(iid, ext)][1] if (iid, ext) in status else None,
            cobertas=frozenset(cobertas.get((iid, ext), ())),
            refs_mortas=frozenset(
                ref
                for ref in mortas.get((iid, ext), {})
                if (iid, ext) in cobertas and ref not in cobertas[(iid, ext)]
            ),
            importado_em=importado.get((iid, ext)),
        )
        for (iid, ext), vs in variacoes.items()
    ]


# ---- Variações da Shopee: a lista INTEIRA (16/11/2026) ----------------------------
#
# A importação da Shopee grava cada modelo na MESMA linha do anúncio (`listings`
# é única por conta + anúncio): sobra o último. A regra via a variação sem
# vínculo ("xx1") só quando ela era a última gravada — e o robô desligava e
# religava o anúncio a cada importação. A lista inteira vem do `get_model_list`,
# guardada em `flex_anuncio_estado.modelos`.

# (id da variação, SKU, estoque) — o formato de `variacoes_da_plataforma`.
ModeloShopee = tuple[str, str | None, int | None]


def modelos_da_resposta(resp: Any) -> tuple[ModeloShopee, ...] | None:
    """As variações da resposta do `get_model_list` (`{"model": [...]}`); None
    quando a resposta não traz a lista (formato estranho = não se sabe)."""
    if not isinstance(resp, Mapping):
        return None
    modelos = resp.get("model")
    if not isinstance(modelos, list):
        return None
    out: list[ModeloShopee] = []
    vistos: set[str] = set()
    for m in modelos:
        if not isinstance(m, Mapping):
            continue
        pedaco = {"model": m}
        for ref, sku, estoque in variacoes_da_plataforma(flex_envio.PLATAFORMA_SHOPEE, pedaco):
            if ref not in vistos:
                vistos.add(ref)
                out.append((ref, sku, estoque))
    return tuple(out)


def lista_confiavel(modelos: Collection[ModeloShopee], cobertas: Collection[str]) -> bool:
    """Lista VAZIA num anúncio com vínculo de variação (id ≠ "") é a Shopee sem
    mandar as variações, não um anúncio sem variação: não vale."""
    return bool(modelos) or not any(cobertas)


def _modelos_do_json(valor: Any) -> tuple[ModeloShopee, ...] | None:
    """`flex_anuncio_estado.modelos` → lista; None = nunca lida."""
    if not isinstance(valor, list):
        return None
    out: list[ModeloShopee] = []
    for m in valor:
        if not isinstance(m, Mapping):
            continue
        ref = _chave_variacao(m.get("id"))
        if ref:
            sku = str(m.get("sku") or "").strip() or None
            out.append((ref, sku, _int_ou_none(m.get("estoque"))))
    return tuple(out)


def _modelos_para_json(modelos: Iterable[ModeloShopee]) -> list[dict[str, Any]]:
    return [{"id": ref, "sku": sku, "estoque": estoque} for ref, sku, estoque in modelos]


def _com_modelos(a: Anuncio, modelos: Iterable[ModeloShopee], em: datetime | None) -> Anuncio:
    """As variações sem vínculo do anúncio da Shopee pela lista INTEIRA lida em
    `em`. Lida depois da importação, ela vale sozinha (a variação apagada na
    Shopee some); lida antes, soma-se ao modelo da importação (a variação
    criada depois da leitura também conta). Vínculo vivo cobre; o que só tem
    vínculo morto já entrou como morto. Anúncio sem vínculo vivo não muda (a
    regra já o nega)."""
    if a.plataforma != flex_envio.PLATAFORMA_SHOPEE or not a.cobertas:
        return replace(a, modelos_em=em)
    modelos = tuple(modelos)
    substituir = em is not None and (a.importado_em is None or em >= a.importado_em)
    guardadas = {ref for ref, _sku, _estoque in modelos if ref}
    atrasados = not substituir and any(
        v.vinculo == VINCULO_SEM and v.ref and v.ref not in guardadas for v in a.variacoes
    )
    base = [v for v in a.variacoes if not (substituir and v.vinculo == VINCULO_SEM)]
    pular = set(a.cobertas) | set(a.refs_mortas)
    pular |= {v.ref for v in base if v.vinculo == VINCULO_SEM and v.ref}
    novas: list[Variacao] = []
    for ref, sku, estoque in modelos:
        if not ref or ref in pular:
            continue
        pular.add(ref)
        novas.append(Variacao(sku=sku, estoque_publicado=estoque, vinculo=VINCULO_SEM, ref=ref))
    return replace(
        a, variacoes=tuple(base + novas), modelos_em=em, modelos_atrasados=atrasados
    )


def _escolher_modelos(
    anuncios: Iterable[Anuncio],
    decisoes: Mapping[tuple[UUID, str], Decisao],
    saldos: Mapping[str, SaldoSp],
    cfg: ConfigFlex,
    alvo: set[tuple[UUID, str]] | None,
    agora: datetime,
    *,
    fresco: bool = False,
) -> list[Anuncio]:
    """Os anúncios da Shopee cuja lista de variações a rodada relê: em conta
    pronta, ativos, com vínculo vivo, e que a regra quer LIGADOS (para ligar,
    pedir aprovação ou continuar ligados) — ou que só uma variação sem vínculo
    impede (apagada na Shopee, o anúncio volta a poder ter Flex). Lista nunca
    lida, mais velha que `_MODELOS_VALIDADE` (na aprovação,
    `_MODELOS_FRESCO_LIGAR`) ou atrasada em relação à importação. O resto não
    gasta chamada.

    `fresco` ("Sincronizar agora"): a validade é a de antes de ligar — quem
    apagou a variação na Shopee vê o anúncio liberado na hora; os que só a
    variação sem vínculo barra são lidos primeiro.

    Leitura que falhou espera mais a cada falha (`_espera`) e vai para o fim
    da fila — a não ser na aprovação e no "Sincronizar agora". Nunca lidos
    primeiro, depois os atrasados e os mais velhos; as contas intercaladas
    (`_rodizio`): uma loja com problema não toma a vez das outras."""
    pedido = alvo is not None or fresco
    validade = _MODELOS_FRESCO_LIGAR if pedido else _MODELOS_VALIDADE
    out: list[Anuncio] = []
    # Os barrados SÓ por variação sem vínculo: os únicos que a releitura pode
    # LIBERAR. No "Sincronizar agora" vão na frente (os outros o portão
    # confere de qualquer jeito antes de ligar).
    liberaveis: set[tuple[UUID, str]] = set()
    for a in anuncios:
        if a.plataforma != flex_envio.PLATAFORMA_SHOPEE or a.bloqueio or not a.cobertas:
            continue
        if alvo is not None and a.chave not in alvo:
            continue
        if not ativo_na_plataforma(a.status):
            continue
        velha = a.modelos_em is None or a.modelos_em < agora - validade
        if not (velha or a.modelos_atrasados):
            continue
        if (
            not pedido
            and a.modelos_falhas > 0
            and a.modelos_tentativa_em is not None
            and a.modelos_tentativa_em > agora - _espera(a.modelos_falhas)
        ):
            continue
        d = decisoes.get(a.chave)
        quer = d is not None and d.desejado == LIGADO
        if not quer and any(v.vinculo == VINCULO_SEM for v in a.variacoes):
            so_vinculos = replace(
                a, variacoes=tuple(v for v in a.variacoes if v.vinculo != VINCULO_SEM)
            )
            quer = decidir(so_vinculos, saldos, cfg).desejado == LIGADO
            if quer:
                liberaveis.add(a.chave)
        if quer:
            out.append(a)
    out.sort(
        key=lambda a: (
            fresco and a.chave not in liberaveis,
            a.modelos_falhas > 0,
            a.modelos_em is not None,
            not a.modelos_atrasados,
            a.modelos_em or agora,
            str(a.integration_id),
            a.external_id,
        )
    )
    return _rodizio(out)


async def _pedir_modelos(
    cliente: Any, external_id: str, cobertas: Collection[str]
) -> tuple[ModeloShopee, ...] | None:
    """Uma chamada `get_model_list`; None = não deu (erro, resposta sem a
    lista, lista vazia num anúncio com variação vinculada)."""
    pedir = getattr(cliente, "get_model_list", None)
    if pedir is None:
        return None
    try:
        resp = await pedir(int(external_id))
    except Exception as exc:  # noqa: BLE001 — rede/API: fica para a próxima
        logger.warning("flex_modelos_falhou", external_id=external_id, erro=str(exc)[:200])
        return None
    lista = modelos_da_resposta(resp)
    if lista is None or not lista_confiavel(lista, cobertas):
        logger.warning("flex_modelos_sem_lista", external_id=external_id)
        return None
    return lista


def _demanda_por_peca(
    itens: Iterable[tuple[str | None, Any]], lote_flex: str | None = None
) -> Counter[str]:
    """Peças (base sem lote) que pedidos Flex fora do .sp vão tirar de São
    Bernardo. Pedaço já no .sp não conta (o saldo virtual do .sp já desconta a
    reserva dele); kit conta cada peça com lote — o fone a001 de um kit sai do
    mesmo .sp que o a001 avulso."""
    demanda: Counter[str] = Counter()
    for codigo, qtd in itens:
        try:
            q = int(qtd or 1)
        except (TypeError, ValueError):
            q = 1
        for pedaco in (codigo or "").lower().split("+"):
            p = pedaco.strip()
            lote = lote_de(p) if p else None
            if lote in LOTES_DE_VENDA and lote != (lote_flex or _lote_flex()):
                demanda[p[: -(len(lote) + 1)]] += q
    return demanda


def acerto_pendente(
    situacao: str | None,
    no_sp: bool,
    acertado_em: datetime | None,
    skus: Iterable[str | None],
    lote: str | None = None,
    *,
    do_local: bool = True,
    alerta: str | None = None,
) -> bool:
    """O pedido Flex SAIU (em andamento/atendido/entregue…) sem ter ido ao .sp
    e ainda espera alguém acertar o estoque no Bling? Só conta quem tem peça
    com lote de venda fora do .sp (é o que o saldo Flex desconta).
    `do_local=False`: a conta tem a saída do Flex em outra cidade (12/11/2026)
    — a peça saiu de lá, não há o que acertar no .sp. `alerta` (o
    `flex_pedido.alerta`): com o aviso "o .sp não cobre", a peça foi de outro
    estoque (23/11/2026, 309723: "enviamos de Piracicaba mesmo") e o Bling já
    baixou o lote certo — nada a acertar."""
    if not do_local or sp_nao_cobria(alerta):
        return False
    if no_sp or acertado_em is not None or str(situacao or "") not in SITUACOES_SAIU:
        return False
    # `lote`: o do PEDIDO (flex_pedido.lote) — trocar o local depois que ele
    # saiu não muda o que falta acertar.
    return bool(_demanda_por_peca(((s, 1) for s in skus), lote))


def sp_nao_cobria(alerta: str | None) -> bool:
    """O pedido ficou com o aviso "o .sp não cobre" (o robô de prioridade não
    o trocou de lote porque o .sp não tinha a peça): quando sai, sai de outro
    estoque. O aviso de "virou Flex depois da fila da NF" não conta — aí a
    peça pode ter saído de São Bernardo."""
    return bool(alerta) and not str(alerta).startswith(ALERTA_FLEX_NA_FILA_DA_NF)


def sql_espera_acerto():
    """`sp_nao_cobria` ao contrário, no banco: o pedido que saiu sem o .sp só
    espera o acerto sem aviso ou com o aviso da fila da NF."""
    return or_(
        FlexPedido.alerta.is_(None),
        FlexPedido.alerta.startswith(ALERTA_FLEX_NA_FILA_DA_NF, autoescape=True),
    )


def _pendentes(
    sku_sp: str, demanda: Mapping[str, int], tag: flex_local.TagDaConta | None = None
) -> int:
    """Quanto o .sp deve aos pedidos Flex: no kit, a peça mais pedida (o
    estoque do kit .sp já é o da peça mais escassa — conservador)."""
    lote = _lote_flex(tag)
    pecas = [
        p.strip()[: -(len(lote) + 1)] for p in sku_sp.split("+") if _no_lote(p.strip(), lote)
    ]
    return max((int(demanda.get(p, 0)) for p in pecas), default=0)


def _demanda_no_sp(
    itens: Iterable[tuple[str | None, Any]], tag: flex_local.TagDaConta | None = None
) -> Counter[str]:
    """Peças (SKU .sp, minúsculo) que os pedidos Flex JÁ levados ao .sp
    reservam: cada pedaço do item que está no lote .sp."""
    demanda: Counter[str] = Counter()
    for codigo, qtd in itens:
        try:
            q = int(qtd or 1)
        except (TypeError, ValueError):
            q = 1
        for pedaco in (codigo or "").lower().split("+"):
            p = pedaco.strip()
            if p and _no_lote(p, _lote_flex(tag)):
                demanda[p] += q
    return demanda


async def calcular_saldos(
    session: AsyncSession, skus_sp: Collection[str], tag: flex_local.TagDaConta | None = None
) -> dict[str, SaldoSp]:
    """Saldo Flex de cada SKU .sp pedido (ou da `tag` da conta, M-365).

    Estoque: `products.stock` (saldo VIRTUAL do Bling — já desconta as
    reservas) do produto ATIVO com aquele SKU. SKU não é único em `products`:
    gêmeos do mesmo produto do Bling (`bling_product_id`) contam uma vez; dois
    produtos do Bling diferentes com o mesmo SKU valem o MENOR (nunca soma).
    Sem produto ativo: estoque None — desconhecido nunca liga.

    Descontos (revisão de 02/10/2026):
      • pedido Flex FORA do .sp (`no_sp = false`) ainda em aberto — reserva no
        outro lote, mas a peça sai de São Bernardo;
      • pedido Flex que SAIU (em andamento/atendido) sem ter ido ao .sp e
        ainda sem `acertado_em`: o Bling baixou o outro lote e o .sp ficou
        com peça a mais — sem janela de dias: vale até alguém acertar;
      • pedido Flex que o robô LEVOU ao .sp (`sp_em`), em aberto, enquanto o
        produto .sp não foi atualizado depois da troca: a reserva só chega
        ao `products.stock` pelo webhook do Bling, que às vezes não vem.

    Pedido Flex de conta com a saída do Flex em OUTRA cidade (12/11/2026: as
    contas do ML que saem de Piracicaba) não tira peça daqui; conta que não
    se sabe de onde sai desconta (lado seguro)."""
    alvos = sorted({s.strip().lower() for s in skus_sp if s and s.strip()})
    if not alvos:
        return {}
    lote = _lote_flex(tag)
    # Tag sem Cidade (só na Shopee): vale a cidade do local.
    fora = await flex_local.contas_fora_do_local(session, tag if tag and tag.cidade else None)
    por_sku: dict[str, dict[Any, int]] = defaultdict(dict)
    rows = await session.execute(
        select(
            func.lower(Product.sku).label("sku"),
            Product.stock,
            Product.bling_product_id,
            Product.id,
        ).where(func.lower(Product.sku).in_(alvos), Product.situacao == "A")
    )
    for r in rows.all():
        chave = r.bling_product_id if r.bling_product_id is not None else r.id
        por_sku[r.sku][chave] = int(r.stock or 0)

    sai_daqui = (
        or_(FlexPedido.integration_id.is_(None), FlexPedido.integration_id.notin_(list(fora)))
        if fora
        else true()
    )
    if flex_local.pedido_por_conta():  # M-373: o gravado com a tag da conta sai dela
        sai_daqui = func.coalesce(FlexPedido.tag_da_conta, sai_daqui)
    corte = _agora() - _JANELA_PEDIDOS
    situacao = func.coalesce(BlingOrder.situacao, "")
    itens = await session.execute(
        select(BlingOrder.item_codigo, BlingOrder.item_quantidade)
        .join(FlexPedido, FlexPedido.bling_id == BlingOrder.bling_id)
        .where(
            FlexPedido.no_sp.is_(False),
            # Só os pedidos do lote do local de agora: o que saiu de outro
            # local (antes de uma troca) não tira peça deste estoque.
            FlexPedido.lote == lote,
            sai_daqui,
            or_(
                and_(FlexPedido.detectado_em >= corte, situacao.notin_(_SITUACOES_FECHADAS)),
                and_(
                    situacao.in_(SITUACOES_SAIU),
                    FlexPedido.acertado_em.is_(None),
                    sql_espera_acerto(),
                ),
            ),
        )
    )
    demanda = _demanda_por_peca(itens.all(), lote)

    # Levados ao .sp pelo robô e ainda não vistos no `products.stock`.
    movidos_rows = (
        await session.execute(
            select(BlingOrder.item_codigo, BlingOrder.item_quantidade, FlexPedido.sp_em)
            .join(FlexPedido, FlexPedido.bling_id == BlingOrder.bling_id)
            .where(
                FlexPedido.no_sp.is_(True),
                FlexPedido.lote == lote,
                FlexPedido.sp_em.is_not(None),
                FlexPedido.detectado_em >= corte,
                situacao.notin_(_SITUACOES_FECHADAS),
            )
        )
    ).all()
    movidos: Counter[str] = Counter()
    if movidos_rows:
        pecas = set()
        for codigo, _q, _em in movidos_rows:
            pecas.update(_demanda_no_sp([(codigo, 1)], tag))
        # O produto foi atualizado DEPOIS da troca (webhook/sincronização do
        # Bling): o estoque dele já traz a reserva. Gêmeos: vale o mais velho.
        atualizado: dict[str, datetime] = {}
        for sku, quando in (
            await session.execute(
                select(func.lower(Product.sku), func.min(Product.updated_at))
                .where(func.lower(Product.sku).in_(sorted(pecas)), Product.situacao == "A")
                .group_by(func.lower(Product.sku))
            )
        ).all():
            atualizado[sku] = quando
        for codigo, qtd, sp_em in movidos_rows:
            for peca, q in _demanda_no_sp([(codigo, qtd)], tag).items():
                visto = atualizado.get(peca)
                if visto is None or visto <= sp_em:
                    movidos[peca[: -(len(lote) + 1)]] += q

    out: dict[str, SaldoSp] = {}
    for sku in alvos:
        estoques = por_sku.get(sku)
        estoque = min(estoques.values()) if estoques else None
        if estoques and len(estoques) > 1:
            logger.info("flex_sku_sp_duplicado", sku=sku, produtos=len(estoques))
        out[sku] = SaldoSp(
            sku_sp=sku,
            estoque=estoque,
            pendentes=_pendentes(sku, demanda, tag),
            movidos=_pendentes(sku, movidos, tag),
        )
    return out


# =============================================================================
# M-707: o Estoque Flex pelo Estoque de venda (services/saldo_lojas_erp)
# =============================================================================

# O Disponível da última leitura completa do minuto (`estoque_no_minuto`, em Observar ou Ligado) e
# os códigos que passaram de 0 para 1 ou de 1 para 0 desde o último passe na hora.
ESTOQUE_GUARDADO = "flex:estoque_venda:disponivel"
ESTOQUE_MUDOU = "flex:estoque_venda:mudou"
# A leitura do minuto vale para o passe na hora e para a conferência antes de ligar até…
ESTOQUE_GUARDADO_VALE_S = 300
_ESTOQUE_GUARDADO_TTL_S = 3600
# O passe na hora: a mesma função do gancho do pedido Flex (worker `flex_reavaliar_run`).
ORIGEM_EVENTO = "evento"


@dataclass(frozen=True)
class EstoqueFlex:
    """O Disponível do Estoque (M-705) de uma leitura completa, por código em minúsculas (código
    inativo no Estoque: 0). `lido_em`: time.time() da leitura; `estado`: a posição dela."""

    disponivel: Mapping[str, int]
    lido_em: float = 0.0
    estado: str = flex_config.ESTOQUE_LIGADO

    def de(self, alvo: str | None) -> int:
        """O Estoque Flex do código no armazém da conta (item 3): o Disponível dele; kit sem
        código no Estoque, a menor peça; sem produto: 0."""
        codigo = (alvo or "").strip().lower()
        if codigo in self.disponivel:
            return int(self.disponivel[codigo])
        pecas = [p.strip() for p in codigo.split("+") if p.strip()]
        if len(pecas) > 1:
            return min(self.de(p) for p in pecas)
        return 0

    def positivos(self) -> set[str]:
        return {k for k, v in self.disponivel.items() if v >= ESTOQUE_LIGA_COM}

    @classmethod
    def da_leitura(cls, leitura: Any) -> EstoqueFlex:
        """De uma `saldo_lojas_erp.Leitura`."""
        return cls(
            {sku: (c.disponivel if c.ativo else 0) for sku, c in leitura.codigos.items()},
            time.time(),
            leitura.estado,
        )


# O Estoque da rodada em andamento (None = a regra de sempre, por products.stock).
_estoque_da_rodada: ContextVar[EstoqueFlex | None] = ContextVar(
    "flex_estoque_da_rodada", default=None
)


def saldos_do_estoque(estoque: EstoqueFlex, skus: Iterable[str]) -> dict[str, SaldoSp]:
    """O saldo Flex de cada código no armazém da conta (`_skus_sp`) pelo Estoque: nada a
    descontar — os pedidos (Flex ou não) já estão no Disponível."""
    out: dict[str, SaldoSp] = {}
    for sku in skus:
        s = (sku or "").strip().lower()
        if s:
            out[s] = SaldoSp(sku_sp=s, estoque=estoque.de(s))
    return out


async def _ler_estoque() -> tuple[EstoqueFlex | None, str | None]:
    """A leitura do Estoque de venda desta rodada (`ler_saldos`, uma por rodada) ou o porquê de ela
    não valer (item 7: falhou, incompleta, ou a chave mudou de posição no meio)."""
    from app.services import saldo_lojas_erp

    try:
        leitura = await saldo_lojas_erp.ler_saldos_flex()  # M-1110: a chave do Flex
    except Exception as exc:  # noqa: BLE001 — sem leitura, a rodada não mexe em nada
        logger.warning("flex_estoque_nao_leu", erro=str(exc)[:200])
        return None, "a leitura do Estoque falhou"
    if leitura.estado != flex_config.estoque_venda():
        return None, f"a chave do Estoque de venda está mudando ({leitura.estado})"
    if not leitura.completa:
        return None, f"leitura do Estoque incompleta ({leitura.motivo or 'sem motivo'})"
    return EstoqueFlex.da_leitura(leitura), None


async def estoque_guardado() -> EstoqueFlex | None:
    """A leitura do minuto guardada no Redis (None: nenhuma, ou não deu para ler)."""
    from app.redis_client import redis

    try:
        bruto = await redis.get(ESTOQUE_GUARDADO)
    except Exception as exc:  # noqa: BLE001 — sem Redis, sem leitura guardada
        logger.warning("flex_estoque_guardado_nao_leu", erro=str(exc)[:200])
        return None
    if not bruto:
        return None
    try:
        corpo = json.loads(bruto)
        return EstoqueFlex(
            {str(k): int(v) for k, v in (corpo.get("d") or {}).items()},
            float(corpo.get("t") or 0),
            str(corpo.get("estado") or ""),
        )
    except (ValueError, TypeError, AttributeError):
        return None


async def estoque_para_registrar() -> EstoqueFlex | None:
    """Item 11: o Estoque de quem só registra o que a regra nova faria (Observar) ou mostra o que
    ela faz (Ligado — services/flex_tag_conta): a leitura do minuto, se ainda vale; senão, uma
    nova. Desligado, ou sem leitura que valha: None (a regra de sempre)."""
    posicao = flex_config.estoque_venda()
    if posicao == flex_config.ESTOQUE_DESLIGADO:
        return None
    guardado = await estoque_guardado()
    if (
        guardado is not None
        and guardado.estado == posicao
        and time.time() - guardado.lido_em <= ESTOQUE_GUARDADO_VALE_S
    ):
        return guardado
    estoque, porque = await _ler_estoque()
    if estoque is None:
        logger.warning("flex_estoque_registro_sem_leitura", motivo=porque)
    return estoque


def _vale_agora(estoque: EstoqueFlex | None) -> bool:
    """A leitura do minuto ainda vale para decidir em Ligado?"""
    return (
        estoque is not None
        and estoque.estado == flex_config.ESTOQUE_LIGADO
        and time.time() - estoque.lido_em <= ESTOQUE_GUARDADO_VALE_S
    )


async def _conferir_no_estoque(skus: Collection[str], estoque: EstoqueFlex) -> str | None:
    """O `_conferir_no_bling` em Ligado: o Estoque Flex de cada código pela leitura mais nova (a do
    minuto, se veio depois da desta rodada). None = confirma."""
    guardado = await estoque_guardado()
    if _vale_agora(guardado) and guardado is not None and guardado.lido_em > estoque.lido_em:
        estoque = guardado
    n_liga = ConfigFlex.das_configuracoes(estoque=True).n_liga
    for sku in sorted(skus):
        livre = estoque.de(sku)
        if livre < n_liga:
            return (
                f"o Estoque mostra só {max(livre, 0)} peça(s) livre(s) em {sku} — "
                f"precisa de {n_liga} para ligar"
            )
    return None


async def estoque_no_minuto(leitura: Any) -> dict[str, Any]:
    """Item 5 — o gancho da rodada do Estoque de venda (`saldo_lojas_erp.rodada`, a cada minuto,
    com a leitura completa em Observar ou Ligado), com a MESMA leitura: guarda o Disponível dela e,
    em Ligado, põe na fila o passe na hora dos códigos que passaram de 0 para 1 ou de 1 para 0 (e a
    rodada inteira quando a chave entra em Ligado ou sai dele). Rápido (só Redis) e nunca falha: o
    que der errado fica para a rodada de 15 min."""
    try:
        return await _estoque_no_minuto(leitura)
    except Exception as exc:  # noqa: BLE001 — a rodada do minuto segue
        logger.warning("flex_estoque_minuto_falhou", erro=str(exc)[:200])
        return {}


async def _estoque_no_minuto(leitura: Any) -> dict[str, Any]:
    from app.redis_client import redis

    estados = (flex_config.ESTOQUE_OBSERVAR, flex_config.ESTOQUE_LIGADO)
    if not getattr(leitura, "completa", False) or leitura.estado not in estados:
        return {}
    agora = EstoqueFlex.da_leitura(leitura)
    antes = await estoque_guardado()
    corpo = {"t": agora.lido_em, "estado": agora.estado, "em": leitura.em, "d": agora.disponivel}
    await redis.set(
        ESTOQUE_GUARDADO, json.dumps(corpo, separators=(",", ":")), ex=_ESTOQUE_GUARDADO_TTL_S
    )
    resumo: dict[str, Any] = {"codigos": len(agora.disponivel)}
    ligado = agora.estado == flex_config.ESTOQUE_LIGADO
    if (antes is None and ligado) or (
        antes is not None
        and antes.estado != agora.estado
        and flex_config.ESTOQUE_LIGADO in (antes.estado, agora.estado)
    ):
        # Entrou em Ligado (ou saiu dele para Observar): a regra muda para todos — a rodada
        # inteira agora, no mesmo instante da Prioridade e da trava da NF (item 12).
        resumo["rodada"] = await _por_na_fila("flex_motor_run", "flex_estoque_chave")
        return resumo
    if antes is None or not ligado:
        return resumo
    mudaram = antes.positivos() ^ agora.positivos()
    resumo["mudaram"] = len(mudaram)
    if not mudaram:
        return resumo
    await redis.hset(ESTOQUE_MUDOU, mapping={k: agora.de(k) for k in sorted(mudaram)})
    await redis.expire(ESTOQUE_MUDOU, _ESTOQUE_GUARDADO_TTL_S)
    resumo["na_fila"] = await _por_na_fila("flex_reavaliar_run", "flex_estoque")
    logger.info("flex_estoque_minuto", **resumo)
    return resumo


async def _por_na_fila(job: str, prefixo: str) -> bool:
    """Um job do Flex no worker de sempre, no máximo um por minuto (o id pelo minuto). Com o Modo
    do Flex desligado, nada."""
    await flex_config.carregar()
    if flex_config.modo() == flex_config.MODO_DESLIGADO:
        return False
    from app.worker_pool import get_arq_pool

    pool = await get_arq_pool()
    minuto = datetime.now(UTC).strftime("%Y%m%d%H%M")
    # Uns segundos depois: a posição nova da chave já está gravada (`_mudou_de_posicao`).
    feito = await pool.enqueue_job(job, _job_id=f"{prefixo}:{minuto}", _defer_by=5)
    return feito is not None


async def _tirar_mudaram() -> set[str]:
    """Os códigos que mudaram desde o último passe na hora (e esvazia a lista)."""
    from app.redis_client import redis

    async with redis.pipeline(transaction=True) as pipe:
        pipe.hgetall(ESTOQUE_MUDOU)
        pipe.delete(ESTOQUE_MUDOU)
        lidos, _ = await pipe.execute()
    return {str(k).strip().lower() for k in (lidos or {}) if k}


def _toca(a: Anuncio, mudaram: Collection[str], cfg: ConfigFlex) -> bool:
    """O anúncio tem variação cujo código no armazém da conta (ou uma peça dele) mudou?"""
    tag = a.tag or flex_local.da_conta(a.integration_id)
    for v in a.variacoes:
        r = analisar_sku(v.sku, kits=cfg.kits, tag=tag)
        if isinstance(r, str):
            continue
        alvo = r[1]
        if alvo in mudaram or any(p.strip() in mudaram for p in alvo.split("+")):
            return True
    return False


async def _entrar_do_local(local: flex_local.LocalFlex) -> int:
    """Item 1/12: em Ligado, com a tag por conta em "ativo" e nenhuma conta ainda em uso (o comando
    de entrada da M-370 nunca rodou), as contas na tag e na Cidade do local de saída entram juntas —
    como no comando, mas sem recusar: a conta em "—", em outra tag (as de mala: `liberar`, item 8)
    ou que o robô não moveria fica sem tag em uso, e o robô não mexe nela. Devolve quantas
    entraram."""
    from app.models import StoreInfoFlex
    from app.services import flex_tag_conta, flex_tag_em_uso, store_info_flex

    novas = 0
    async with session_scope() as s:
        if not await store_info_flex.tabela_no_ar(s):
            return 0
        integracoes = await integracoes_permitidas(s, flex_config.contas())
        linhas = {f.store_info_id: f for f in (await s.execute(select(StoreInfoFlex))).scalars()}
        if any(f.tag_em_uso for f in linhas.values()):
            return 0
        for c in await flex_tag_conta._contas(s):
            linha = linhas.get(c.store_id)
            if (
                linha is None
                or c.motivo is not None
                or c.integration_id not in integracoes
                or not flex_tag_em_uso.do_local(c, local)
            ):
                continue
            await flex_tag_em_uso.por_em_uso(s, linha, c, local.cidade, refazer=False)
            novas += 1
    if novas:
        logger.info("flex_contas_do_local_entraram", contas=novas)
    return novas


@dataclass
class _Estado:
    """Foto do `flex_anuncio_estado` no começo da rodada."""

    plataforma: str
    desejado: str
    observado: str | None
    observado_em: datetime | None
    recusa: str | None
    aprovado: bool = False
    # Fila de leitura (ver `_escolher_leituras`).
    leitura_em: datetime | None = None
    proxima_leitura: datetime | None = None
    status_anuncio: str | None = None
    status_em: datetime | None = None
    ligado_pelo_davinci: bool = False
    # A lista inteira de variações da Shopee (16/11/2026); None = nunca lida.
    modelos: tuple[ModeloShopee, ...] | None = None
    modelos_em: datetime | None = None
    modelos_falhas: int = 0
    modelos_tentativa_em: datetime | None = None
    # M-1111: o Não autorizado e a próxima tentativa (a do dia, dentro dos 7 dias).
    nao_autorizado_em: datetime | None = None
    proxima_tentativa: datetime | None = None


async def _fotos_dos_estados(
    session: AsyncSession, ids: Collection[UUID]
) -> dict[tuple[UUID, str], _Estado]:
    if not ids:
        return {}
    rows = await session.execute(
        select(FlexAnuncioEstado).where(FlexAnuncioEstado.integration_id.in_(list(ids)))
    )
    linhas = rows.scalars().all()
    nossos = await _ligados_pelo_davinci(
        session,
        [
            (e.integration_id, e.external_id)
            for e in linhas
            if e.observado == LIGADO or (e.observado is None and e.desejado == LIGADO)
        ],
    )
    return {
        (e.integration_id, e.external_id): _Estado(
            plataforma=e.plataforma,
            desejado=e.desejado,
            observado=e.observado,
            observado_em=e.observado_em,
            recusa=e.recusa,
            aprovado=e.aprovado_em is not None,
            leitura_em=e.leitura_em,
            proxima_leitura=e.proxima_leitura,
            status_anuncio=e.status_anuncio,
            status_em=e.status_em,
            ligado_pelo_davinci=(e.integration_id, e.external_id) in nossos,
            modelos=_modelos_do_json(e.modelos),
            modelos_em=e.modelos_em,
            modelos_falhas=int(e.modelos_falhas or 0),
            modelos_tentativa_em=e.modelos_tentativa_em,
            nao_autorizado_em=e.nao_autorizado_em,
            proxima_tentativa=e.proxima_tentativa,
        )
        for e in linhas
    }


async def robo_nao_mexe(
    session: AsyncSession, ids: Collection[UUID]
) -> dict[tuple[UUID, str], str]:
    """Os anúncios das contas `ids` em que o robô não mexe (0595) → o porquê."""
    if not ids:
        return {}
    rows = await session.execute(
        select(
            FlexRoboNaoMexe.integration_id, FlexRoboNaoMexe.external_id, FlexRoboNaoMexe.motivo
        ).where(FlexRoboNaoMexe.integration_id.in_(list(ids)))
    )
    return {(iid, str(ext)): (motivo or "").strip() or "sem motivo" for iid, ext, motivo in rows}


def _com_nao_mexe(
    anuncios: Iterable[Anuncio], nao_mexe: Mapping[tuple[UUID, str], str]
) -> list[Anuncio]:
    return [
        replace(a, nao_mexe=nao_mexe[a.chave]) if a.chave in nao_mexe else a for a in anuncios
    ]


# Escrita aceita e ainda sem confirmação (Shopee "confirmando", ou erro de rede
# depois de a plataforma aplicar): vale como do DaVinci se a leitura mostrar
# ligado até este tempo depois (12/11/2026: a Shopee levou ~4 min).
_JANELA_CONFIRMA_LIGAR = timedelta(minutes=30)
# Conta liberada por um administrador (M-370): a 1ª leitura até este tempo depois
# diz o que já estava ligado, que conta como ligado pelo DaVinci.
_JANELA_LIBERADA = timedelta(days=1)


def _nosso_pela_trilha(eventos: Iterable[tuple[str, str | None, str | None, datetime]]) -> bool:
    """Pura: o Flex ligado agora foi o DaVinci que ligou? `eventos` = (acao,
    resultado, estado_depois, criado_em) do `flex_log` do anúncio, em ordem.

    Liga a marca: 'ligar' ok; ou 'ligar' pendente/erro (escrita aceita, sem
    confirmação) seguido de leitura LIGADO em até `_JANELA_CONFIRMA_LIGAR`.
    Apaga a marca: 'desligar'/'emergencia' ok ou pendente, e leitura
    DESLIGADO (o Flex que volta depois disso foi ligado por fora). `simulado`
    (modo observar) não é escrita."""
    nosso = False
    tentativa: datetime | None = None
    for acao, resultado, depois, em in eventos:
        if acao == "ligar":
            if resultado == "ok":
                nosso, tentativa = True, None
            elif resultado in ("pendente", "erro"):
                tentativa = em
        elif acao in ("desligar", "emergencia"):
            if resultado in ("ok", "pendente"):
                nosso, tentativa = False, None
        elif acao == "ler":
            if depois == DESLIGADO:
                nosso, tentativa = False, None
            elif depois == LIGADO and tentativa is not None:
                if em - tentativa <= _JANELA_CONFIRMA_LIGAR:
                    nosso = True
                tentativa = None
    return nosso


async def _ligados_pelo_davinci(
    session: AsyncSession, chaves: Collection[tuple[UUID, str]]
) -> set[tuple[UUID, str]]:
    """Dos anúncios `chaves` (os que estão ou estariam ligados), os que o
    DaVinci ligou (13/11/2026) — `_nosso_pela_trilha` sobre o `flex_log`. O
    ligado por fora (app da loja que liga a Entrega Direta em massa, Seller
    Center, padrão da conta do ML, "primeira leitura" já ligado) não entra:
    não ganha a histerese.

    Só a trilha dos anúncios pedidos (índice ix_flex_log_anuncio), em lotes —
    nunca o histórico inteiro.

    Conta liberada por um administrador (M-370): vale a trilha dali em diante, e o
    já ligado na 1ª leitura (`_JANELA_LIBERADA`) conta como ligado pelo DaVinci."""
    out: set[tuple[UUID, str]] = set()
    liberadas = flex_local.liberadas()
    lista = sorted({(c[0], str(c[1])) for c in chaves if c[0] is not None and c[1]})
    for inicio in range(0, len(lista), 2000):
        lote = lista[inicio : inicio + 2000]
        rows = await session.execute(
            select(
                FlexLog.integration_id,
                FlexLog.external_id,
                FlexLog.acao,
                FlexLog.resultado,
                FlexLog.estado_depois,
                FlexLog.criado_em,
            )
            .where(
                tuple_(FlexLog.integration_id, FlexLog.external_id).in_(lote),
                FlexLog.acao.in_(("ligar", "desligar", "emergencia", "ler")),
            )
            .order_by(FlexLog.integration_id, FlexLog.external_id, FlexLog.criado_em, FlexLog.id)
        )
        eventos: dict[tuple[UUID, str], list] = defaultdict(list)
        for iid, ext, acao, resultado, depois, em in rows.all():
            evs, liberada = eventos[(iid, str(ext))], liberadas.get(iid)
            if liberada is not None:
                if em < liberada:
                    continue
                if not evs and (acao, depois) == ("ler", LIGADO):
                    acao = "ligar" if em - liberada <= _JANELA_LIBERADA else acao
            evs.append((acao, resultado, depois, em))
        out.update(chave for chave, evs in eventos.items() if _nosso_pela_trilha(evs))
    return out


def _recusa_que_vale(e: _Estado, agora: datetime | None) -> str | None:
    """A recusa gravada que segura o LIGAR nesta rodada. M-1111 item 7: o Não autorizado tenta
    1 vez por dia por 7 dias — no dia da tentativa a recusa não vale (a regra pode ligar)."""
    if (
        e.recusa
        and agora is not None
        and _varredura()
        and nao_autorizado_tenta_hoje(e.nao_autorizado_em, e.proxima_tentativa, agora)
    ):
        return None
    return e.recusa


def _com_estado(
    anuncios: Iterable[Anuncio],
    estados: Mapping[tuple[UUID, str], _Estado],
    agora: datetime | None = None,
) -> list[Anuncio]:
    """Junta o estado gravado em cada anúncio — e põe na lista o anúncio que
    só existe no estado (achado pela descoberta da conta, ou o vínculo morreu
    e saiu da importação): o DaVinci não o conhece, a regra o desliga
    (negação por padrão). O status do anúncio é o mais novo entre o da
    importação e o do estado. `agora`: para a tentativa do dia do Não
    autorizado (M-1111)."""
    out: list[Anuncio] = []
    vistos: set[tuple[UUID, str]] = set()
    for a in anuncios:
        e = estados.get(a.chave)
        vistos.add(a.chave)
        if e is not None:
            a = replace(
                a,
                observado=e.observado,
                desejado_anterior=e.desejado,
                recusa=_recusa_que_vale(e, agora),
                aprovado=e.aprovado,
                ligado_pelo_davinci=e.ligado_pelo_davinci,
            )
            if e.status_anuncio and _mais_novo(e.status_em, a.status_em):
                a = replace(a, status=e.status_anuncio, status_em=e.status_em)
            if e.modelos is not None:
                # A lista inteira de variações da Shopee (16/11/2026): sem ela
                # a regra só via o último modelo que a importação gravou.
                a = _com_modelos(a, e.modelos, e.modelos_em)
            a = replace(
                a,
                modelos_falhas=e.modelos_falhas,
                modelos_tentativa_em=e.modelos_tentativa_em,
            )
        out.append(a)
    for chave, e in estados.items():
        if chave in vistos:
            continue
        out.append(
            Anuncio(
                integration_id=chave[0],
                external_id=chave[1],
                plataforma=e.plataforma,
                observado=e.observado,
                desejado_anterior=e.desejado,
                recusa=_recusa_que_vale(e, agora),
                aprovado=e.aprovado,
                ligado_pelo_davinci=e.ligado_pelo_davinci,
                conhecido=False,
                status=e.status_anuncio,
                status_em=e.status_em,
            )
        )
    return out


def _skus_sp(
    anuncios: Iterable[Anuncio], cfg: ConfigFlex, tag: flex_local.TagDaConta | None = None
) -> set[str]:
    out: set[str] = set()
    for a in anuncios:
        for v in a.variacoes:
            r = analisar_sku(v.sku, kits=cfg.kits, tag=tag)
            if not isinstance(r, str):
                out.add(r[1])
    return out


async def _saldos(
    session: AsyncSession, anuncios: Iterable[Anuncio], cfg: ConfigFlex
) -> dict[str, SaldoSp]:
    """O saldo Flex das peças dos anúncios: no local de saída e em cada tag em uso (M-370). Com o
    Estoque de venda em Ligado (M-707), o Estoque Flex da leitura desta rodada."""
    estoque = _estoque_da_rodada.get()
    por_tag: dict[flex_local.TagDaConta | None, list[Anuncio]] = {None: []}
    for a in anuncios:
        por_tag.setdefault(a.tag, []).append(a)
    out: dict[str, SaldoSp] = {}
    for tag, lista in por_tag.items():
        skus = _skus_sp(lista, cfg, tag)
        if estoque is not None:
            out.update(saldos_do_estoque(estoque, skus))
        else:
            out.update(await calcular_saldos(session, skus, tag))
    return out


# =============================================================================
# Clientes e travas
# =============================================================================


async def montar_cliente(integ: Integration) -> Any:
    """Cliente da conta com a renovação de token segura (trava por integração,
    token novo gravado na hora — o mesmo do atendimento). Os testes trocam
    esta função por clientes falsos."""
    from app.services.atendimento.clientes import cliente_da_integracao

    return await cliente_da_integracao(integ)


async def _cliente(integ: Integration, cache: dict[UUID, Any]) -> Any:
    if integ.id in cache:
        return cache[integ.id]
    try:
        cli = await montar_cliente(integ)
    except Exception as exc:  # noqa: BLE001 — credencial quebrada: sem cliente
        logger.warning("flex_cliente_falhou", integration_id=str(integ.id), erro=str(exc)[:200])
        cli = None
    cache[integ.id] = cli
    return cli


def _chave_trava(integration_id: UUID, external_id: str) -> int:
    """int4 estável por anúncio para o advisory lock (namespace SYNC)."""
    h = hashlib.blake2b(f"flex:{integration_id}:{external_id}".encode(), digest_size=4).digest()
    v = int.from_bytes(h, "big", signed=False)
    return v - 2**32 if v >= 2**31 else v


async def _travar_conta(session: AsyncSession, iid: UUID) -> None:
    """Trava (esperando) a linha da conta em `flex_conta` até o commit."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:ns, :k)"),
        {"ns": SYNC_NAMESPACE, "k": _chave_trava(iid, "conta")},
    )


async def _travar(session: AsyncSession, chave: int) -> bool:
    r = await session.execute(
        text("SELECT pg_try_advisory_xact_lock(:ns, :k)"), {"ns": SYNC_NAMESPACE, "k": chave}
    )
    return bool(r.scalar())


def _canais_shopee() -> frozenset[str]:
    return flex_envio.canais_shopee_flex()


def _fresco(observado_em: datetime | None, agora: datetime) -> bool:
    """O estado lido ainda vale para decidir uma escrita?"""
    if observado_em is None:
        return False
    intervalo = max(1, int(get_settings().flex_intervalo_min or 15))
    return observado_em >= agora - max(timedelta(minutes=30), timedelta(minutes=2 * intervalo))


def _espera(tentativas: int) -> timedelta:
    """Espera crescente depois de uma falha passageira: o intervalo da
    varredura, dobrando, até 6 h. O expoente tem teto (revisão de 16/11/2026):
    com 38 falhas seguidas o `timedelta` estourava (OverflowError) e derrubava
    toda rodada do Flex."""
    intervalo = max(1, int(get_settings().flex_intervalo_min or 15))
    expoente = min(max(0, int(tentativas or 0) - 1), 10)
    espera = timedelta(minutes=intervalo) * (2**expoente)
    return min(espera, _ESPERA_MAXIMA)


# =============================================================================
# Conta: pode ter Flex? E a descoberta dos anúncios dela
# =============================================================================


@dataclass(frozen=True)
class ContaFlex:
    """O que se sabe da conta (`flex_conta`). `ativo`: True = pode ter Flex;
    False = não pode; None = ainda não deu para saber."""

    plataforma: str
    ativo: bool | None = None
    status: str | None = None
    detalhe: str | None = None
    lido_em: datetime | None = None
    erro: str | None = None
    # De onde o motoboy do Flex sai (ML): CEP(s) só com dígitos e cidade(s).
    origem_cep: str | None = None
    origem_cidade: str | None = None
    origem_lida_em: datetime | None = None


def conta_flex_da_linha(c: FlexConta) -> ContaFlex:
    """O que o motor guardou da conta (`flex_conta`), no formato da regra."""
    return ContaFlex(
        plataforma=c.plataforma,
        ativo=c.flex_ativo,
        status=c.status,
        detalhe=c.detalhe,
        lido_em=c.lido_em,
        erro=c.erro,
        origem_cep=c.origem_cep,
        origem_cidade=c.origem_cidade,
        origem_lida_em=c.origem_lida_em,
    )


MOTIVO_SEM_ORIGEM = "não deu para ler de onde sai o Flex da conta no ML"
# Quanto tempo a origem lida vale sem uma leitura nova que a confirme (a
# plataforma fora do ar, a resposta sem `origin`): passou disso, a conta para
# até ler de novo. Um 5xx isolado na releitura de hora em hora não para nada.
_VALIDADE_ORIGEM = timedelta(hours=6)
_PREFIXO_FORA_DA_ORIGEM = "saída do Flex da conta fora de"


def _cep_txt(cep: str) -> str:
    """CEP de 8 dígitos com hífen: 13400123 → 13400-123."""
    return f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else cep


def bloqueio_da_origem(
    conta: ContaFlex, tag: flex_local.TagDaConta | None = None
) -> str | None:
    """A saída do Flex da conta (ML) é na cidade do local de saída (aba Flex,
    `flex_local` — São Bernardo do Campo de fábrica)? None = é.

    Eduardo, 08/10/2026: "o motoboy vai sair de São Bernardo" — e o local
    pode mudar. Com a saída em outra cidade, o Flex ligado pela peça do lote
    do local venderia para quem mora perto de lá, longe da peça. Conta "in"
    sem a cidade da origem lida: negação por padrão (o motor pergunta de novo
    na rodada seguinte). `tag` (M-365): a cidade da tag da conta no lugar dela."""
    local = tag or flex_local.atual()
    cidades = flex_local.cidades_da_origem(conta.origem_cidade)
    if not cidades:
        return MOTIVO_SEM_ORIGEM
    if conta.origem_lida_em is not None and conta.origem_lida_em < _agora() - _VALIDADE_ORIGEM:
        return MOTIVO_SEM_ORIGEM
    if flex_local.origem_ok(conta.origem_cidade, local):
        return None
    ceps = [c.strip() for c in (conta.origem_cep or "").split(",") if c.strip()]
    cep = f" (CEP {', '.join(_cep_txt(c) for c in ceps)})" if ceps else ""
    return f"{_PREFIXO_FORA_DA_ORIGEM} {local.cidade}: {', '.join(cidades)}{cep}"


def bloqueio_da_conta(
    plataforma: str, conta: ContaFlex | None, tag: flex_local.TagDaConta | None = None
) -> str | None:
    """O porquê de a conta não ter leitura nem escrita por anúncio (vira o
    motivo de cada anúncio dela); None = a conta pode ter Flex.

    Sem resposta da plataforma (nunca conferida, ou só erro de rede) também
    bloqueia: negação por padrão — sem saber se a conta tem Flex, o motor não
    pede aprovação nem escreve. O erro fica em `flex_conta.erro` (a tela).

    ML com Flex ativo mas a SAÍDA do Flex fora da cidade do local de saída
    (ou não lida) também bloqueia — `bloqueio_da_origem`. A emergência não passa por aqui:
    ela desliga tudo das contas com Flex, de onde quer que saiam."""
    ml = plataforma == flex_envio.PLATAFORMA_ML
    if conta is None or conta.ativo is None:
        if ml:
            return "não deu para conferir a assinatura do Flex da conta no ML"
        return "não deu para conferir a Entrega Direta da loja na Shopee"
    if conta.ativo:
        return bloqueio_da_origem(conta, tag) if ml else None
    if ml:
        return f"conta sem Flex ativo no ML (status {conta.status or '?'})"
    if conta.status == "sem_canal":
        return "a loja não tem o canal Entrega Direta na Shopee"
    return "Entrega Direta desligada na loja — ligue no Seller Center primeiro"


MOTIVO_SEM_TAG_EM_USO = "conta sem tag de envio em uso no Flex"


def por_que_nao_mexe(plataforma: str, conta: ContaFlex | None, iid: UUID) -> str | None:
    """Por que o robô não mexe na conta: `bloqueio_da_conta` pela tag em uso dela ou, com a chave da
    tag por conta em "ativo", a conta sem tag em uso (M-370)."""
    bloqueio = bloqueio_da_conta(plataforma, conta, flex_local.da_conta(iid))
    if bloqueio is None and flex_local.sem_tag_em_uso(iid):
        return MOTIVO_SEM_TAG_EM_USO
    return bloqueio


async def _perguntar_conta(cli: Any, plataforma: str) -> flex_api.AssinaturaFlex:
    """Uma chamada: a assinatura do Flex (ML) ou o canal da loja (Shopee)."""
    if cli is None:
        return flex_api.AssinaturaFlex(None, None, "sem acesso à conta (credencial)")
    nome = (
        "ler_assinatura_flex" if plataforma == flex_envio.PLATAFORMA_ML else "ler_canal_loja_flex"
    )
    metodo = getattr(cli, nome, None)
    if metodo is None:
        return flex_api.AssinaturaFlex(None, None, "o cliente não confere a conta")
    try:
        if plataforma == flex_envio.PLATAFORMA_ML:
            return await metodo()
        return await metodo(_canais_shopee())
    except Exception as exc:  # noqa: BLE001 — os clientes classificam; isto é defesa
        return flex_api.assinatura_erro(exc)


async def _conferir_contas(
    integracoes: Mapping[UUID, Integration],
    clientes: dict[UUID, Any],
    agora: datetime,
    resumo: dict,
    *,
    perguntar: bool,
    forcar: Collection[UUID] = (),
    relidas: set[UUID] | None = None,
) -> dict[UUID, ContaFlex]:
    """A conta pode ter Flex? Vale o que está em `flex_conta` por até
    `_VALIDADE_CONTA`; depois disso (ou nunca conferida) pergunta à
    plataforma — uma chamada por conta. `perguntar=False` (o passe barato do
    pedido Flex): só o banco, qualquer idade.

    Resposta "não sei" (rede, 5xx) não apaga a anterior: fica o erro e a
    próxima rodada pergunta de novo. A ORIGEM (de onde o motoboy sai) só vale
    `_VALIDADE_ORIGEM` sem uma leitura que a confirme (`origem_lida_em`).

    `forcar`: contas perguntadas agora mesmo, sem cache — antes de LIGAR um
    anúncio aprovado e no "Sincronizar agora" (quem acabou de trocar o
    endereço do Flex no painel não espera 1 h). `relidas` recebe as contas
    que RESPONDERAM nesta rodada (o LIGAR só sai nelas)."""
    if not integracoes:
        return {}
    async with session_scope() as s:
        linhas = {
            c.integration_id: c
            for c in (
                await s.execute(
                    select(FlexConta).where(FlexConta.integration_id.in_(list(integracoes)))
                )
            )
            .scalars()
            .all()
        }
        out: dict[UUID, ContaFlex] = {}
        for iid, integ in integracoes.items():
            plat = _plataforma_de(integ) or ""
            c = linhas.get(iid)
            out[iid] = replace(conta_flex_da_linha(c), plataforma=plat) if c else ContaFlex(plat)
    if perguntar:
        respostas: dict[UUID, flex_api.AssinaturaFlex] = {}
        for iid, integ in integracoes.items():
            atual = out[iid]
            # Conta do ML com Flex e SEM a origem (lida antes da 0385, ou a
            # resposta não trouxe): pergunta já — sem a origem ela fica
            # bloqueada (bloqueio_da_origem), não espera a validade de 1 h.
            sem_origem = (
                atual.plataforma == flex_envio.PLATAFORMA_ML
                and atual.ativo is True
                and (not atual.origem_cidade or atual.origem_lida_em is None)
            )
            if (
                atual.ativo is not None
                and atual.lido_em is not None
                and atual.lido_em >= agora - _VALIDADE_CONTA
                and not sem_origem
                and iid not in forcar
            ):
                continue
            cli = await _cliente(integ, clientes)
            respostas[iid] = await _perguntar_conta(cli, atual.plataforma)
            resumo["contas_conferidas"] = resumo.get("contas_conferidas", 0) + 1
        if respostas:
            async with session_scope() as s:
                for iid, r in sorted(respostas.items(), key=lambda kv: str(kv[0])):
                    # A rodada e a emergência conferem/descobrem a mesma conta:
                    # uma de cada vez (a 2ª enxerga a linha que a 1ª gravou).
                    await _travar_conta(s, iid)
                    c = await s.get(FlexConta, iid)
                    if c is None:
                        c = FlexConta(integration_id=iid, plataforma=out[iid].plataforma)
                        s.add(c)
                    origem_antes = (c.origem_cep, c.origem_cidade)
                    if r.ativo is None:
                        # Não deu para saber: vale a resposta anterior.
                        c.erro = (r.detalhe or "sem resposta")[:500]
                    else:
                        c.flex_ativo = r.ativo
                        c.status = r.status
                        c.detalhe = (r.detalhe or None) and r.detalhe[:500]
                        if r.origem_ausente:
                            # "in" sem `origin` em NENHUMA assinatura: o formato
                            # da resposta mudou — fica a origem que já se sabia.
                            logger.warning("flex_conta_sem_origin", integration_id=str(iid))
                        else:
                            c.origem_cep = (r.origem_cep or None) and r.origem_cep[:1000]
                            c.origem_cidade = (r.origem_cidade or None) and r.origem_cidade[:1000]
                            c.origem_lida_em = agora if r.origem_cidade else None
                        c.lido_em = agora
                        c.erro = None
                        # "in" sem `origin`: a assinatura respondeu, mas a
                        # origem não foi confirmada — não libera o LIGAR.
                        if relidas is not None and not r.origem_ausente:
                            relidas.add(iid)
                    c.atualizado_em = agora
                    out[iid] = replace(conta_flex_da_linha(c), plataforma=out[iid].plataforma)
                    if (c.origem_cep, c.origem_cidade) != origem_antes:
                        logger.info(
                            "flex_conta_origem_mudou",
                            integration_id=str(iid),
                            origem_cep=c.origem_cep,
                            origem_cidade=c.origem_cidade,
                            antes=origem_antes[0],
                        )
                    if r.ativo is not None and r.ativo != (
                        linhas[iid].flex_ativo if iid in linhas else None
                    ):
                        logger.info(
                            "flex_conta_mudou",
                            integration_id=str(iid),
                            ativo=r.ativo,
                            status=r.status,
                        )
    resumo["contas_sem_flex"] = sum(1 for c in out.values() if not c.ativo)
    resumo["contas_fora_da_origem"] = sum(
        1
        for iid, c in out.items()
        if c.ativo
        and c.plataforma == flex_envio.PLATAFORMA_ML
        and bloqueio_da_origem(c, flex_local.da_conta(iid))
    )
    return out


def _com_contas(
    anuncios: Iterable[Anuncio],
    contas: Mapping[UUID, ContaFlex],
    *,
    shopee_escreve: bool,
    desligadas: Collection[UUID] = (),
) -> list[Anuncio]:
    """Põe em cada anúncio a tag em uso e o bloqueio da conta e se o motor consegue ligar.

    `desligadas` (M-1112): as contas da tag desligada no botão Flex. Com Flex na loja, elas não têm
    bloqueio — nem a que o robô ainda não controla pelo saldo (a .cd esperando liberação), nem a da
    saída em outra cidade: a regra só quer DESLIGADO nelas (`com_tags_desligadas`), e o que alguém
    ligar na conta é desligado. Nada é ligado nelas."""
    out: list[Anuncio] = []
    na_1a_leitura = {
        iid for iid, em in flex_local.liberadas().items() if _agora() - em <= _JANELA_LIBERADA
    }
    for a in anuncios:
        conta = contas.get(a.integration_id)
        out.append(
            replace(
                a,
                tag=flex_local.da_conta(a.integration_id),
                bloqueio=(
                    None
                    if a.integration_id in desligadas and conta is not None and conta.ativo
                    else por_que_nao_mexe(a.plataforma, conta, a.integration_id)
                ),
                pode_ligar=shopee_escreve or a.plataforma != flex_envio.PLATAFORMA_SHOPEE,
                # Conta liberada (M-370): o que a 1ª leitura achar ligado é como do DaVinci.
                ligado_pelo_davinci=a.ligado_pelo_davinci
                or (a.observado is None and a.integration_id in na_1a_leitura),
            )
        )
    return out


async def _chaves_conhecidas(session: AsyncSession, iid: UUID, plataforma: str) -> set[str]:
    """Anúncios da conta que o DaVinci já conhece: vínculo vivo, importação
    não encerrada ou estado do Flex (ids normalizados)."""
    conhecidos: set[str] = set()
    for (ext,) in (
        await session.execute(
            select(ProductLink.external_id).where(
                ProductLink.integration_id == iid, ProductLink.morto_desde.is_(None)
            )
        )
    ).all():
        conhecidos.add(_id_anuncio(plataforma, ext))
    for (ext,) in (
        await session.execute(
            select(Listing.external_id).where(
                Listing.integration_id == iid, Listing.status != ListingStatus.CLOSED
            )
        )
    ).all():
        conhecidos.add(_id_anuncio(plataforma, ext))
    for (ext,) in (
        await session.execute(
            select(FlexAnuncioEstado.external_id).where(FlexAnuncioEstado.integration_id == iid)
        )
    ).all():
        conhecidos.add(ext)
    conhecidos.discard("")
    return conhecidos


async def _descobrir(
    integracoes: Mapping[UUID, Integration],
    contas: Mapping[UUID, ContaFlex],
    clientes: dict[UUID, Any],
    agora: datetime,
    resumo: dict,
    *,
    modo: str,
    idade: timedelta = _DESCOBERTA_A_CADA,
    maximo_contas: int | None = _DESCOBERTA_CONTAS_POR_RODADA,
) -> dict[tuple[UUID, str], str]:
    """Descoberta (ML): TODOS os ids da conta, ativos e pausados
    (`ids_da_conta`, busca por scroll), uma vez por `idade` — e no primeiro
    uso. O anúncio que o DaVinci não conhece (criado depois da última
    importação, SKU que não casa, vínculo morto) entra em `flex_anuncio_estado`
    como "fora do DaVinci — sem vínculo", desejado DESLIGADO: nas contas "in"
    quase todo anúncio nasce com Flex, e sem isto ele nunca seria lido nem
    desligado (nem pela emergência).

    Só contas do ML que podem ter Flex. Devolve o status visto de cada
    anúncio da conta — o motor usa como o status mais novo."""
    candidatas = [
        iid
        for iid, integ in integracoes.items()
        if _plataforma_de(integ) == flex_envio.PLATAFORMA_ML
        and (contas.get(iid) or ContaFlex("")).ativo
    ]
    if not candidatas:
        return {}
    async with session_scope() as s:
        linhas = {
            c.integration_id: c
            for c in (
                await s.execute(select(FlexConta).where(FlexConta.integration_id.in_(candidatas)))
            )
            .scalars()
            .all()
        }
    minimo = datetime.min.replace(tzinfo=UTC)
    vencidas: list[tuple[bool, datetime, UUID]] = []
    for iid in candidatas:
        c = linhas.get(iid)
        quando = c.descoberta_em if c else None
        # 07/12/2026: a conta que sai da cidade do local (o robô mexe nela) é
        # descoberta de 30 em 30 min e passa na frente das outras.
        pronta = bloqueio_da_origem(contas[iid], flex_local.da_conta(iid)) is None
        idade_conta = min(idade, _DESCOBERTA_PRONTA_A_CADA) if pronta else idade
        if quando is None:
            vencidas.append((not pronta, minimo, iid))
        elif c is not None and c.descoberta_ok is False:
            if quando <= agora - min(idade_conta, _DESCOBERTA_FALHOU_ESPERA) + _DESCOBERTA_FOLGA:
                vencidas.append((not pronta, quando, iid))
        elif quando <= agora - idade_conta + _DESCOBERTA_FOLGA:
            vencidas.append((not pronta, quando, iid))
    vencidas.sort(key=lambda par: (par[0], par[1], str(par[2])))
    if maximo_contas is not None:
        vencidas = vencidas[:maximo_contas]

    vistos: dict[tuple[UUID, str], str] = {}
    for _outra, _quando, iid in vencidas:
        cli = await _cliente(integracoes[iid], clientes)
        listar = getattr(cli, "ids_da_conta", None) if cli is not None else None
        if listar is None:
            continue
        por_id: dict[str, str] = {}
        erros: list[str] = []
        for status in ("active", "paused"):
            try:
                res = await listar(status, max_paginas=_DESCOBERTA_MAX_PAGINAS)
            except Exception as exc:  # noqa: BLE001 — o cliente não levanta; defesa
                res = flex_api.ListagemConta(erro=str(exc)[:300])
            for ext in res.ids:
                por_id.setdefault(str(ext).strip(), status)
            if not res.completo:
                erros.append(f"{status}: {res.erro or 'incompleta'}")
        por_id.pop("", None)
        novos = 0
        async with session_scope() as s:
            # A rodada e a emergência podem descobrir a mesma conta ao mesmo
            # tempo: uma de cada vez por conta (a 2ª vê o que a 1ª gravou).
            await s.execute(
                text("SELECT pg_advisory_xact_lock(:ns, :k)"),
                {"ns": SYNC_NAMESPACE, "k": _chave_trava(iid, "descoberta")},
            )
            conhecidos = await _chaves_conhecidas(s, iid, flex_envio.PLATAFORMA_ML)
            for ext, status in por_id.items():
                vistos[(iid, ext)] = status
                if ext in conhecidos:
                    continue
                novos += 1
                s.add(
                    FlexAnuncioEstado(
                        integration_id=iid,
                        external_id=ext,
                        plataforma=flex_envio.PLATAFORMA_ML,
                        desejado=DESLIGADO,
                        motivo=MOTIVO_FORA_DO_DAVINCI,
                        aguardando_aprovacao=False,
                        tentativas=0,
                        leitura_falhas=0,
                        status_anuncio=status,
                        status_em=agora,
                        atualizado_em=agora,
                    )
                )
                s.add(
                    _log(
                        acao="decidir",
                        modo=modo,
                        resultado="ok",
                        integration_id=iid,
                        external_id=ext,
                        plataforma=flex_envio.PLATAFORMA_ML,
                        estado_depois=DESLIGADO,
                        motivo=f"{MOTIVO_FORA_DO_DAVINCI} (achado na conta do ML)",
                    )
                )
            await _travar_conta(s, iid)
            c = await s.get(FlexConta, iid)
            if c is None:
                c = FlexConta(integration_id=iid, plataforma=flex_envio.PLATAFORMA_ML)
                s.add(c)
            c.descoberta_em = agora
            c.descoberta_ok = not erros
            c.descoberta_total = len(por_id)
            c.descoberta_novos = novos
            c.descoberta_erro = "; ".join(erros)[:500] or None
            c.atualizado_em = agora
        resumo["contas_descobertas"] = resumo.get("contas_descobertas", 0) + 1
        resumo["descobertos"] = resumo.get("descobertos", 0) + len(por_id)
        if novos:
            resumo["fora_do_davinci_novos"] = resumo.get("fora_do_davinci_novos", 0) + novos
            logger.info("flex_descoberta_novos", integration_id=str(iid), novos=novos)
    return vistos


def _com_status(
    anuncios: Iterable[Anuncio], vistos: Mapping[tuple[UUID, str], str], agora: datetime
) -> list[Anuncio]:
    """O status que a descoberta acabou de ver (o mais novo de todos)."""
    if not vistos:
        return list(anuncios)
    return [
        replace(a, status=vistos[a.chave], status_em=agora) if a.chave in vistos else a
        for a in anuncios
    ]


# =============================================================================
# Leitura do estado real
# =============================================================================


def _rodizio(lista: list[Anuncio]) -> list[Anuncio]:
    """Intercala as contas: o 1º de cada conta, depois o 2º de cada uma…
    (a ordem dentro da conta e a das contas — pela melhor posição — ficam)."""
    filas: dict[UUID, list[Anuncio]] = {}
    for a in lista:
        filas.setdefault(a.integration_id, []).append(a)
    out: list[Anuncio] = []
    posicao = 0
    while len(out) < len(lista):
        for fila in filas.values():
            if posicao < len(fila):
                out.append(fila[posicao])
        posicao += 1
    return out


def _rodizio_acoes(lista: list[_Acao]) -> list[_Acao]:
    """`_rodizio` para as escritas: o 1º de cada conta, depois o 2º de cada uma…"""
    filas: dict[UUID, list[_Acao]] = {}
    for a in lista:
        filas.setdefault(a.integration_id, []).append(a)
    out: list[_Acao] = []
    posicao = 0
    while len(out) < len(lista):
        for fila in filas.values():
            if posicao < len(fila):
                out.append(fila[posicao])
        posicao += 1
    return out


def _escolher_leituras(
    anuncios: list[Anuncio],
    decisoes: Mapping[tuple[UUID, str], Decisao],
    estados: Mapping[tuple[UUID, str], _Estado],
    alvo: set[tuple[UUID, str]] | None,
    agora: datetime,
    *,
    varredura: bool = False,
    vigiar: Collection[UUID] = (),
) -> list[Anuncio]:
    """A ordem de leitura desta rodada (o teto é aplicado em `_ler`).

    `varredura` (M-1111 item 2): depois dos que podem precisar de escrita vêm
    os que a regra quer LIGADOS e estão há mais de 1 hora sem leitura
    (`_RELER_QUER_LIGADO`), e só então os que só precisam de releitura.
    `vigiar` (M-1112): as contas da tag desligada no botão Flex também são
    relidas de hora em hora — o que alguém ligar nelas é desligado.

    Fila justa (revisão de 02/10/2026): antes a ordem era (precisa,
    observado_em) e a leitura que falhava não gravava data nenhuma — o
    anúncio que nunca era lido (404, conta com 403, token quebrado) ficava em
    1º lugar em TODA rodada e tomava as 400 vagas; as outras contas nunca eram
    relidas e nada desligava. Agora:
      • conta que não pode ter Flex não é lida (`bloqueio`);
      • leitura que falhou espera `proxima_leitura` (crescente);
      • ordem: aprovados por uma pessoa (o LIGAR espera a leitura fresca),
        depois quem pode precisar de escrita, depois pela última TENTATIVA
        de leitura (deu certo ou não) — e as contas em rodízio."""
    if alvo is not None:
        return [a for a in anuncios if a.chave in alvo and not a.bloqueio]
    minimo = datetime.min.replace(tzinfo=UTC)

    def prioridade(a: Anuncio) -> tuple:
        e = estados.get(a.chave)
        obs = e.observado if e else None
        quando = (e.leitura_em or e.observado_em) if e else None
        quer = decisoes[a.chave].desejado == LIGADO
        if varredura:
            return (
                0 if (e is not None and e.aprovado) else 1,
                _classe_varredura(obs, quando, quer, agora, _vigiar(a, vigiar)),
                quando or minimo,
                str(a.integration_id),
                a.external_id,
            )
        precisa = (
            obs is None
            or quer != (obs == LIGADO)
            or quando is None
            or quando < agora - _RELER_NO_MAXIMO
        )
        return (
            0 if (e is not None and e.aprovado) else 1,
            0 if precisa else 1,
            quando or minimo,
            str(a.integration_id),
            a.external_id,
        )

    candidatos = []
    for a in anuncios:
        if a.bloqueio:
            continue
        e = estados.get(a.chave)
        if e is not None and e.proxima_leitura is not None and e.proxima_leitura > agora:
            continue
        candidatos.append(a)
    ml = _rodizio(
        sorted((a for a in candidatos if a.plataforma == flex_envio.PLATAFORMA_ML), key=prioridade)
    )
    sh = _rodizio(
        sorted(
            (a for a in candidatos if a.plataforma == flex_envio.PLATAFORMA_SHOPEE),
            key=prioridade,
        )
    )
    return ml + sh


def _classe_varredura(
    obs: str | None, quando: datetime | None, quer: bool, agora: datetime, vigiar: bool = False
) -> int:
    """A fila da varredura (M-1111), pura: 0 = nunca lido ou o Flex diferente do que a regra
    quer (pode precisar de escrita); 1 = a regra quer ligado (ou é anúncio ativo de conta da tag
    desligada no botão Flex, `vigiar` — M-1112) e a última leitura passou de 1 hora; 2 = leitura
    mais velha que `_RELER_NO_MAXIMO`; 3 = o resto."""
    if obs is None or quando is None or quer != (obs == LIGADO):
        return 0
    if (quer or vigiar) and quando < agora - _RELER_QUER_LIGADO:
        return 1
    if quando < agora - _RELER_NO_MAXIMO:
        return 2
    return 3


def _vigiar(a: Anuncio, contas: Collection[UUID]) -> bool:
    """M-1112: o anúncio ativo na loja, em conta da tag desligada no botão Flex, é relido de hora
    em hora (o que alguém ligar nela é desligado)."""
    return a.integration_id in contas and ativo_na_plataforma(a.status)


def varredura_atrasados(
    anuncios: Iterable[Anuncio],
    decisoes: Mapping[tuple[UUID, str], Decisao],
    estados: Mapping[tuple[UUID, str], _Estado],
    lidos: Collection[tuple[UUID, str]],
    agora: datetime,
) -> tuple[int, int]:
    """M-1111 item 4, pura: (quantos a regra quer LIGADOS em conta que o robô controla, quantos
    deles passaram de 1 hora sem leitura e não foram lidos nesta rodada). O esperado é 0."""
    quer = atrasados = 0
    for a in anuncios:
        if a.bloqueio or a.nao_mexe or decisoes[a.chave].desejado != LIGADO:
            continue
        quer += 1
        if a.chave in lidos:
            continue
        e = estados.get(a.chave)
        quando = (e.leitura_em or e.observado_em) if e else None
        if quando is None or quando < agora - _RELER_QUER_LIGADO:
            atrasados += 1
    return quer, atrasados


def _leituras_da_varredura(
    escolhidos: Iterable[Anuncio],
    decisoes: Mapping[tuple[UUID, str], Decisao],
    estados: Mapping[tuple[UUID, str], _Estado],
    agora: datetime,
    vigiar: Collection[UUID] = (),
) -> int:
    """Quantas leituras do ML a varredura de 1 hora pede nesta rodada (classes 0 e 1 da fila)."""
    n = 0
    for a in escolhidos:
        if a.plataforma != flex_envio.PLATAFORMA_ML:
            continue
        e = estados.get(a.chave)
        obs = e.observado if e else None
        quando = (e.leitura_em or e.observado_em) if e else None
        quer = decisoes[a.chave].desejado == LIGADO
        if _classe_varredura(obs, quando, quer, agora, _vigiar(a, vigiar)) <= 1:
            n += 1
    return n


def da_passada_rapida(
    escolhidos: list[Anuncio], decisoes: Mapping[tuple[UUID, str], Decisao]
) -> list[Anuncio]:
    """As leituras do passe rápido (07/12/2026): só os anúncios da Shopee que
    a regra NÃO quer ligados, na ordem da fila (`_escolher_leituras`: o que
    precisa — lido ligado, nunca lido, leitura velha — antes), até
    `_TETO_LEITURAS_RAPIDA`. Pura."""
    return [
        a
        for a in escolhidos
        if a.plataforma == flex_envio.PLATAFORMA_SHOPEE and decisoes[a.chave].desejado != LIGADO
    ][:_TETO_LEITURAS_RAPIDA]


async def _ler(
    escolhidos: list[Anuncio],
    integracoes: Mapping[UUID, Integration],
    clientes: dict[UUID, Any],
    resumo: dict,
    *,
    prazo: float | None = None,
    parar: Callable[[], Awaitable[bool]] | None = None,
    teto_ml: int | None = None,
    paralelo_ml: int = 1,
) -> dict[tuple[UUID, str], flex_api.ResultadoFlex]:
    """Lê o Flex dos anúncios escolhidos, na ordem dada, até o teto de cada
    plataforma ou o `prazo` (time.monotonic) — o que vier primeiro; o resto
    fica para a próxima rodada (`leituras_adiadas`). Só LEITURA. `parar`
    (M-365): perguntado antes de cada leitura; True = não lê mais.

    `teto_ml` e `paralelo_ml` (M-1111 item 4): com a varredura de 1 hora, o
    teto do ML sobe o necessário e as leituras vão `paralelo_ml` de cada vez,
    cada uma pedindo vaga ao limite por minuto (`_limite_ml`). Sem ela, 400 em
    série, como antes.

    A leitura também passa pela trava do anúncio: nenhuma chamada ao mesmo
    anúncio ao mesmo tempo (a emergência e a aprovação escrevem fora da
    rodada). Anúncio travado fica para a próxima rodada. Com `parar` (a
    rodada de observar, que nada escreve), sem a trava: a emergência espera
    pouco por ela e deixaria o anúncio ligado.

    Conta interrompida (429, token recusado, `_SEM_PERMISSAO_SEGUIDOS` 403
    seguidos, sem cliente) sai da fila desta rodada SEM gastar vaga: as
    vagas dela vão para as outras contas."""
    out: dict[tuple[UUID, str], flex_api.ResultadoFlex] = {}

    def _contar(r: flex_api.ResultadoFlex) -> None:
        resumo["lidos"] = resumo.get("lidos", 0) + 1
        if not r.ok:
            resumo["leituras_falhas"] = resumo.get("leituras_falhas", 0) + 1

    interrompidas: set[UUID] = set()

    def _interromper(iid: UUID) -> None:
        if iid not in interrompidas:
            interrompidas.add(iid)
            resumo["contas_interrompidas"] = resumo.get("contas_interrompidas", 0) + 1

    async def _cli(iid: UUID) -> Any:
        integ = integracoes.get(iid)
        if integ is None:
            interrompidas.add(iid)
            return None
        cli = await _cliente(integ, clientes)
        if cli is None:
            interrompidas.add(iid)
            resumo["contas_sem_cliente"] = resumo.get("contas_sem_cliente", 0) + 1
        return cli

    # ---- ML: um GET por anúncio, em rodízio, até o teto -------------------
    def _estourou() -> bool:
        return prazo is not None and time.monotonic() >= prazo

    lidas = 0
    seguidos: Counter[UUID] = Counter()
    repetir: Counter[UUID] = Counter()
    if teto_ml is None:
        teto_ml = _TETO_LEITURAS_ML

    async def _um_ml(a: Anuncio) -> None:
        nonlocal lidas
        if lidas >= teto_ml or _estourou():
            resumo["leituras_adiadas"] = resumo.get("leituras_adiadas", 0) + 1
            return
        iid = a.integration_id
        if iid in interrompidas:
            return
        cli = await _cli(iid)
        if cli is None:
            return
        if parar is not None and await parar():
            return
        lidas += 1  # a vaga é tomada antes de chamar (as outras tarefas olham o teto)
        async with session_scope() as s:
            if parar is None and not await _travar(s, _chave_trava(iid, a.external_id)):
                lidas -= 1
                resumo["leituras_ocupadas"] = resumo.get("leituras_ocupadas", 0) + 1
                return
            await _limite_ml.vaga()
            r = await cli.ler_flex(a.external_id)
        out[a.chave] = r
        _contar(r)
        if r.tipo == flex_api.REPETIR and r.status_http == 429:
            # Limite estourado: as próximas leituras da conta só bateriam no
            # mesmo muro. Fica para a próxima rodada.
            _interromper(iid)
        elif r.tipo == flex_api.REPETIR:
            # 5xx / rede: um anúncio pode falhar sozinho; vários seguidos é o
            # endpoint ruim — a conta para nesta rodada.
            repetir[iid] += 1
            if repetir[iid] >= _REPETIR_SEGUIDOS:
                _interromper(iid)
        elif r.tipo == flex_api.SEM_PERMISSAO:
            # 401 / refresh recusado: é o token da conta. 403 sem "item
            # down" pode ser UM anúncio (de outro vendedor) — só interrompe
            # quando se repete.
            seguidos[iid] += 1
            if r.status_http in (None, 401) or seguidos[iid] >= _SEM_PERMISSAO_SEGUIDOS:
                _interromper(iid)
        if r.tipo != flex_api.REPETIR:
            repetir[iid] = 0
        if r.tipo != flex_api.SEM_PERMISSAO:
            seguidos[iid] = 0

    fila_ml = [x for x in escolhidos if x.plataforma == flex_envio.PLATAFORMA_ML]
    if paralelo_ml <= 1:
        for a in fila_ml:
            await _um_ml(a)
    elif fila_ml:
        # Os clientes antes, um por conta (o refresh do token do ML é de uso único: duas
        # tarefas não podem criar o cliente da mesma conta ao mesmo tempo).
        for iid in sorted({a.integration_id for a in fila_ml}, key=str):
            await _cli(iid)
        vagas = asyncio.Semaphore(paralelo_ml)

        async def _com_vaga(a: Anuncio) -> None:
            async with vagas:
                await _um_ml(a)

        await asyncio.gather(*(_com_vaga(a) for a in fila_ml))

    # ---- Shopee: 50 anúncios por chamada, cada um com a sua trava ---------
    shopee = [x for x in escolhidos if x.plataforma == flex_envio.PLATAFORMA_SHOPEE]
    if len(shopee) > _TETO_LEITURAS_SHOPEE:
        resumo["leituras_adiadas"] = (
            resumo.get("leituras_adiadas", 0) + len(shopee) - _TETO_LEITURAS_SHOPEE
        )
        shopee = shopee[:_TETO_LEITURAS_SHOPEE]
    por_conta: dict[UUID, list[Anuncio]] = defaultdict(list)
    for a in shopee:
        por_conta[a.integration_id].append(a)
    for iid, lista in por_conta.items():
        cli = await _cli(iid)
        if cli is None:
            continue
        for inicio in range(0, len(lista), 50):
            if _estourou():
                resumo["leituras_adiadas"] = (
                    resumo.get("leituras_adiadas", 0) + len(lista) - inicio
                )
                break
            lote = lista[inicio : inicio + 50]
            if parar is not None and await parar():
                break
            async with session_scope() as s:
                livres = [
                    a
                    for a in lote
                    if parar is not None
                    or await _travar(s, _chave_trava(a.integration_id, a.external_id))
                ]
                ocupados = len(lote) - len(livres)
                if ocupados:
                    resumo["leituras_ocupadas"] = resumo.get("leituras_ocupadas", 0) + ocupados
                if not livres:
                    continue
                res = await cli.ler_canais_flex([a.external_id for a in livres], _canais_shopee())
            for a in livres:
                r = res.get(a.external_id)
                if r is not None:
                    out[a.chave] = r
                    _contar(r)
    return out


def _com_leituras(
    anuncios: list[Anuncio],
    leituras: Mapping[tuple[UUID, str], flex_api.ResultadoFlex],
    agora: datetime,
) -> list[Anuncio]:
    out: list[Anuncio] = []
    for a in anuncios:
        r = leituras.get(a.chave)
        if r is not None and r.status_anuncio:
            # O status que veio na mesma leitura (Shopee) é o mais novo.
            a = replace(a, status=r.status_anuncio, status_em=agora)
        if r is not None and r.ok and r.has_flex is not None:
            obs = LIGADO if r.has_flex else DESLIGADO
            # A plataforma mostra o Flex ligado: o anúncio pode ter Flex, a
            # recusa antiga não vale mais.
            a = replace(a, observado=obs, recusa=None if r.has_flex else a.recusa)
        out.append(a)
    return out


async def _ler_modelos(
    escolhidos: list[Anuncio],
    integracoes: Mapping[UUID, Integration],
    clientes: dict[UUID, Any],
    resumo: dict,
    *,
    prazo: float | None = None,
) -> tuple[dict[tuple[UUID, str], tuple[ModeloShopee, ...]], set[tuple[UUID, str]]]:
    """A lista inteira de variações (`get_model_list`) dos anúncios da Shopee
    escolhidos (`_escolher_modelos`), até `_TETO_MODELOS_SHOPEE` CHAMADAS ou o
    `prazo`; o resto fica para a próxima rodada. Só LEITURA. Devolve (as
    listas lidas, os anúncios cuja leitura falhou — vão para a espera).

    A conta que falha `_MODELOS_FALHAS_SEGUIDAS` vezes seguidas (ou sem
    cliente) para nesta rodada SEM gastar vaga: as vagas vão para as outras."""
    out: dict[tuple[UUID, str], tuple[ModeloShopee, ...]] = {}
    falhou: set[tuple[UUID, str]] = set()
    seguidas: Counter[UUID] = Counter()
    paradas: set[UUID] = set()
    chamadas = 0
    for i, a in enumerate(escolhidos):
        iid = a.integration_id
        if iid in paradas:
            continue
        if chamadas >= _TETO_MODELOS_SHOPEE or (
            prazo is not None and time.monotonic() >= prazo
        ):
            resto = sum(1 for x in escolhidos[i:] if x.integration_id not in paradas)
            resumo["modelos_adiados"] = resumo.get("modelos_adiados", 0) + resto
            break
        integ = integracoes.get(iid)
        cli = await _cliente(integ, clientes) if integ is not None else None
        if cli is None:
            paradas.add(iid)
            continue
        chamadas += 1
        lista = await _pedir_modelos(cli, a.external_id, a.cobertas)
        if lista is None:
            falhou.add(a.chave)
            seguidas[iid] += 1
            resumo["modelos_falhas"] = resumo.get("modelos_falhas", 0) + 1
            if seguidas[iid] >= _MODELOS_FALHAS_SEGUIDAS:
                paradas.add(iid)
                resumo["modelos_contas_paradas"] = resumo.get("modelos_contas_paradas", 0) + 1
            continue
        seguidas[iid] = 0
        out[a.chave] = lista
        resumo["modelos_lidos"] = resumo.get("modelos_lidos", 0) + 1
        if _FOLGA_MODELOS_S > 0:
            await asyncio.sleep(_FOLGA_MODELOS_S)
    return out, falhou


# =============================================================================
# Gravação do estado (+ trilha) e escolha das escritas
# =============================================================================


@dataclass(frozen=True)
class _Acao:
    integration_id: UUID
    external_id: str
    plataforma: str
    acao: str  # ligar | desligar
    mudou: bool  # o estado mudou nesta rodada (o simulado só vira log aí)
    antes: str | None
    # Os .sp do anúncio: o LIGAR confere o saldo deles no Bling antes.
    skus_sp: tuple[str, ...] = ()
    tentativas: int = 0  # as que falharam seguidas
    # Para a ordem do DESLIGAR (07/12/2026 — o mais perigoso primeiro): o
    # anúncio está ativo na plataforma e o saldo Flex do .sp dele (None = não
    # se sabe).
    ativo: bool = True
    saldo: int | None = None


def _log(
    *,
    acao: str,
    modo: str,
    resultado: str,
    integration_id: UUID | None = None,
    external_id: str | None = None,
    plataforma: str | None = None,
    estado_antes: str | None = None,
    estado_depois: str | None = None,
    saldo_sp: int | None = None,
    sku: str | None = None,
    motivo: str | None = None,
    erro: str | None = None,
    por: UUID | None = None,
    bling_id: int | None = None,
) -> FlexLog:
    return FlexLog(
        integration_id=integration_id,
        external_id=external_id,
        plataforma=plataforma,
        bling_id=bling_id,
        acao=acao,
        modo=modo,
        resultado=resultado,
        estado_antes=estado_antes,
        estado_depois=estado_depois,
        saldo_sp=saldo_sp,
        sku=(sku or None) and sku[:500],
        motivo=(motivo or None) and motivo[:500],
        erro=(erro or None) and erro[:500],
        por=por,
    )


async def _gravar(
    anuncios: list[Anuncio],
    decisoes: Mapping[tuple[UUID, str], Decisao],
    leituras: Mapping[tuple[UUID, str], flex_api.ResultadoFlex],
    *,
    alvo: set[tuple[UUID, str]] | None,
    agora: datetime,
    modo: str,
    por: UUID | None,
    so_desligar: bool,
    resumo: dict,
    modelos_lidos: Mapping[tuple[UUID, str], tuple[ModeloShopee, ...]] | None = None,
    modelos_falhou: Collection[tuple[UUID, str]] = (),
    pelo_ultimo_lido: bool | None = None,
) -> list[_Acao]:
    """Grava desejado/observado/aprovação de cada anúncio avaliado e devolve
    as escritas que a rodada pode fazer. Só a MUDANÇA vira linha no log
    (decidir, ler, pedir_aprovacao) — a rodada de 15 em 15 min não enche a
    trilha com a mesma decisão. `modelos_lidos`: as listas inteiras de
    variações da Shopee lidas nesta rodada (vão para o estado);
    `modelos_falhou`: as leituras que falharam (espera crescente).

    `pelo_ultimo_lido` (padrão: `so_desligar`): DESLIGA pelo último estado
    lido, mesmo velho (o gancho do pedido Flex, que não lê). O passe rápido
    da Shopee só desliga, mas com a leitura fresca."""
    if pelo_ultimo_lido is None:
        pelo_ultimo_lido = so_desligar
    lista = [a for a in anuncios if alvo is None or a.chave in alvo]
    if not lista:
        return []
    acoes: list[_Acao] = []
    # M-707 item 6 só com a chave das regras novas em "ligado" (flex_config.sem_aprovacao);
    # sem ela, a aprovação de sempre, letra por letra.
    sem_aprovacao = flex_config.sem_aprovacao()
    varredura = _varredura()  # M-1111
    # "Aprovar sozinho" (13/11/2026): só onde a aprovação liga de verdade —
    # modo que escreve, rodada que pode ligar e, na Shopee, com a escrita
    # ligada (senão a aprovação ficaria pendurada e dispararia depois).
    aprova_sozinho = (
        flex_config.aprovar_sozinho() and flex_config.pode_escrever(modo) and not so_desligar
    )
    shopee_escreve = flex_config.shopee_escrita()
    async with session_scope() as s:
        ids = {a.integration_id for a in lista}
        rows = await s.execute(
            select(FlexAnuncioEstado).where(FlexAnuncioEstado.integration_id.in_(list(ids)))
        )
        existentes = {(e.integration_id, e.external_id): e for e in rows.scalars().all()}
        for a in lista:
            d = decisoes[a.chave]
            est = existentes.get(a.chave)
            novo = est is None
            if est is None:
                est = FlexAnuncioEstado(
                    integration_id=a.integration_id,
                    external_id=a.external_id,
                    plataforma=a.plataforma,
                    desejado=d.desejado,
                    aguardando_aprovacao=False,
                    tentativas=0,
                    leitura_falhas=0,
                )
                s.add(est)
            desejado_antes = None if novo else est.desejado
            observado_antes = None if novo else est.observado
            mudou_algo = novo
            modelos = (modelos_lidos or {}).get(a.chave)
            if modelos is not None:
                _guardar_modelos(est, modelos, agora)
                mudou_algo = True
            elif a.chave in modelos_falhou:
                _falha_modelos(est, agora)
                mudou_algo = True

            lido = leituras.get(a.chave)
            mudou_obs = False
            if lido is not None:
                # A tentativa conta para o rodízio da fila, dando certo ou não.
                est.leitura_em = agora
                if lido.ok and lido.has_flex is not None:
                    est.observado = LIGADO if lido.has_flex else DESLIGADO
                    est.observado_em = agora
                    mudou_obs = est.observado != observado_antes
                    if lido.has_flex:
                        est.recusa = None
                        if varredura:
                            # M-1111 item 7: lido ligado, o Não autorizado sai sozinho.
                            _sem_recusa(est)
                    if (est.ultimo_erro or "").startswith("leitura:"):
                        est.ultimo_erro = None
                    if (est.observado == LIGADO) == (d.desejado == LIGADO) and (
                        est.ultimo_erro or est.proxima_tentativa or est.tentativas
                    ):
                        # A plataforma já está como o sistema quer (12/11/2026: a
                        # Shopee mostrou a Entrega Direta ligada minutos depois de
                        # "aceitou, mas não mudou"): a escrita valeu — some o erro
                        # e a nova tentativa ("✓ certo" com "Último erro" embaixo).
                        est.ultimo_erro = None
                        est.tentativas = 0
                        est.proxima_tentativa = None
                    est.leitura_falhas = 0
                    est.proxima_leitura = None
                    mudou_algo = True
                else:
                    # Falhou: espera crescente antes de ler de novo — não volta
                    # ao topo da fila tomando a vaga dos outros.
                    est.ultimo_erro = f"leitura: {lido.texto()}"[:500]
                    est.leitura_falhas = int(est.leitura_falhas or 0) + 1
                    est.proxima_leitura = agora + _espera(est.leitura_falhas)
                    mudou_algo = True
            if (
                a.status
                and a.status_em is not None
                and (a.status, a.status_em) != (est.status_anuncio, est.status_em)
                and _mais_novo(a.status_em, est.status_em)
            ):
                status_antes = est.status_anuncio
                est.status_anuncio = a.status if a.status in FLEX_STATUS_ANUNCIO else None
                est.status_em = a.status_em
                mudou_algo = True
                if (
                    varredura
                    and status_antes is not None
                    and status_antes != "active"
                    and est.status_anuncio == "active"
                    and _sem_recusa(est)
                ):
                    # M-1111 item 7: o anúncio voltou a ativo na loja (pausado → ativo): o Não
                    # autorizado sai; a rodada seguinte tenta ligar de novo pela regra.
                    est.proxima_tentativa = None
                    est.tentativas = 0

            familias = ",".join(d.familias) or None
            if (est.desejado, est.motivo, est.saldo_sp, est.familias) != (
                d.desejado,
                d.motivo,
                d.saldo,
                familias,
            ):
                mudou_algo = True
            est.desejado, est.motivo, est.saldo_sp, est.familias = (
                d.desejado,
                d.motivo,
                d.saldo,
                familias,
            )
            if d.desejado != LIGADO and (est.aprovado_em is not None or est.aprovado_por):
                # A regra deixou de querer ligar: a aprovação era para AQUELA
                # ligação — para voltar a ligar, uma pessoa aprova de novo.
                est.aprovado_em = None
                est.aprovado_por = None
                mudou_algo = True
            if est.observado == LIGADO and (est.aprovado_em is not None or est.aprovado_por):
                # Lido JÁ ligado: a aprovação foi usada (ou nem era preciso —
                # alguém ligou no painel). Se ficasse, quando o vendedor
                # desligasse no painel a rodada seguinte RELIGARIA sozinha com
                # uma aprovação velha (cenário do cético: aprovar um anúncio não
                # lido → lido ligado → vendedor desliga → religava).
                est.aprovado_em = None
                est.aprovado_por = None
                mudou_algo = True
            pediu_agora = False
            if sem_aprovacao:
                # M-707 item 6 (10/12/2026): sem aprovação em nenhuma posição da
                # chave — nem "Esperando aprovação", nem "Desligado à mão só volta
                # com Aprovar". A marca que ficou de antes some na rodada; o
                # desligado por uma pessoa (no painel ou aqui) volta pela regra.
                if est.desligado_mao_em is not None or est.desligado_mao_por is not None:
                    est.desligado_mao_em = None
                    est.desligado_mao_por = None
                    mudou_algo = True
                if est.aguardando_aprovacao:
                    est.aguardando_aprovacao = False
                    mudou_algo = True
                if varredura:
                    # M-1111 item 5: lido DESLIGADO quando estava ligado e a regra quer
                    # ligado = desligado fora do DaVinci (no painel da loja). O robô liga de
                    # novo (sem limite de vezes) e a religada vai para a trilha com
                    # MOTIVO_RELIGADO; a marca some ao religar, ao ler ligado ou se a regra
                    # deixar de querer ligado.
                    if (
                        mudou_obs
                        and observado_antes == LIGADO
                        and est.observado == DESLIGADO
                        and d.desejado == LIGADO
                        and not a.nao_mexe
                    ):
                        est.desligado_fora_em = agora
                        mudou_algo = True
                    elif est.desligado_fora_em is not None and (
                        est.observado == LIGADO or d.desejado != LIGADO
                    ):
                        est.desligado_fora_em = None
                        mudou_algo = True
            else:
                # Desligado à mão (13/11/2026): lido ligado, a marca some (alguém
                # religou, ou a ligação aprovada valeu). Lido DESLIGADO quando
                # estava ligado e a regra quer ligado = alguém desligou no painel
                # da plataforma — o sistema não religa sozinho.
                if est.observado == LIGADO and est.desligado_mao_em is not None:
                    est.desligado_mao_em = None
                    est.desligado_mao_por = None
                    mudou_algo = True
                elif (
                    mudou_obs
                    and observado_antes == LIGADO
                    and est.observado == DESLIGADO
                    and d.desejado == LIGADO
                    and est.desligado_mao_em is None
                    and not a.nao_mexe
                ):
                    est.desligado_mao_em = agora
                    est.desligado_mao_por = None
                    mudou_algo = True
                # Aprovar sozinho: o anúncio que pediria aprovação — a regra quer
                # ligado (peça no local, anúncio ativo, conta pronta) e ele foi
                # LIDO desligado — é aprovado pelo sistema, menos o que uma pessoa
                # desligou. A ligação segue as mesmas conferências de sempre
                # (leitura fresca, conta relida — por ter aprovação, a rodada
                # seguinte relê —, saldo no Bling na hora de escrever).
                if (
                    aprova_sozinho
                    and not a.bloqueio
                    and not a.nao_mexe
                    and (a.plataforma != flex_envio.PLATAFORMA_SHOPEE or shopee_escreve)
                    and d.desejado == LIGADO
                    and est.observado == DESLIGADO
                    and est.aprovado_em is None
                    and est.desligado_mao_em is None
                ):
                    est.aprovado_em = agora
                    est.aprovado_por = None
                    mudou_algo = True
                    resumo["aprovado_sozinho"] = resumo.get("aprovado_sozinho", 0) + 1
                    s.add(
                        _log(
                            acao="aprovar",
                            modo=modo,
                            resultado="ok",
                            integration_id=a.integration_id,
                            external_id=a.external_id,
                            plataforma=a.plataforma,
                            estado_antes=est.observado,
                            estado_depois=LIGADO,
                            saldo_sp=d.saldo,
                            sku=",".join(d.skus_sp) or None,
                            motivo=(
                                f"{MOTIVO_APROVADO_SOZINHO}: {d.motivo}"
                                if d.motivo
                                else MOTIVO_APROVADO_SOZINHO
                            ),
                            por=None,
                        )
                    )
                # Pede aprovação só de quem foi LIDO desligado: sem leitura não se
                # sabe (nas contas "in" o Flex já está ligado na maioria) — pedir
                # ali era um aviso falso, e aprovar deixava a aprovação pendurada.
                precisa = (
                    d.desejado == LIGADO
                    and est.observado == DESLIGADO
                    and est.aprovado_em is None
                    and not a.nao_mexe
                )
                pediu_agora = precisa and not est.aguardando_aprovacao
                if est.aguardando_aprovacao != precisa:
                    est.aguardando_aprovacao = precisa
                    mudou_algo = True
            if mudou_algo:
                est.atualizado_em = agora

            mudou_decisao = novo or desejado_antes != d.desejado
            sku_txt = ",".join(d.skus_sp) or None
            if mudou_decisao:
                resumo["decisoes_mudaram"] = resumo.get("decisoes_mudaram", 0) + 1
                s.add(
                    _log(
                        acao="decidir",
                        modo=modo,
                        resultado="ok",
                        integration_id=a.integration_id,
                        external_id=a.external_id,
                        plataforma=a.plataforma,
                        estado_antes=desejado_antes,
                        estado_depois=d.desejado,
                        saldo_sp=d.saldo,
                        sku=sku_txt,
                        motivo=d.motivo,
                        por=por,
                    )
                )
            if mudou_obs:
                s.add(
                    _log(
                        acao="ler",
                        modo=modo,
                        resultado="ok",
                        integration_id=a.integration_id,
                        external_id=a.external_id,
                        plataforma=a.plataforma,
                        estado_antes=observado_antes,
                        estado_depois=est.observado,
                        motivo=(
                            "primeira leitura"
                            if observado_antes is None
                            else "mudou fora do DaVinci"
                        ),
                        por=por,
                    )
                )
            if pediu_agora:
                resumo["pedir_aprovacao"] = resumo.get("pedir_aprovacao", 0) + 1
                s.add(
                    _log(
                        acao="pedir_aprovacao",
                        modo=modo,
                        resultado="pendente",
                        integration_id=a.integration_id,
                        external_id=a.external_id,
                        plataforma=a.plataforma,
                        estado_antes=est.observado,
                        estado_depois=LIGADO,
                        saldo_sp=d.saldo,
                        sku=sku_txt,
                        motivo=d.motivo,
                        por=por,
                    )
                )

            # Escrita possível nesta rodada? Conta que não pode ter Flex: nada
            # por anúncio (nem desligar — não há Flex na conta para tirar).
            if a.bloqueio:
                continue
            # O dono pediu para o robô não mexer (0595): só lê.
            if a.nao_mexe:
                resumo["robo_nao_mexe"] = resumo.get("robo_nao_mexe", 0) + 1
                continue
            if est.proxima_tentativa is not None and est.proxima_tentativa > agora:
                if (est.observado == LIGADO and d.desejado != LIGADO) or (
                    d.desejado == LIGADO and est.observado == DESLIGADO
                ):
                    resumo["esperando_nova_tentativa"] = (
                        resumo.get("esperando_nova_tentativa", 0) + 1
                    )
                continue
            fresco = _fresco(est.observado_em, agora)
            mudou = mudou_decisao or mudou_obs
            if d.desejado != LIGADO and est.observado == LIGADO and (fresco or pelo_ultimo_lido):
                acoes.append(
                    _Acao(
                        a.integration_id,
                        a.external_id,
                        a.plataforma,
                        "desligar",
                        mudou,
                        LIGADO,
                        tentativas=int(est.tentativas or 0),
                        ativo=ativo_na_plataforma(est.status_anuncio),
                        saldo=d.saldo,
                    )
                )
            elif (
                not so_desligar
                and d.desejado == LIGADO
                and est.observado == DESLIGADO
                and fresco
                and (sem_aprovacao or est.aprovado_em is not None)
            ):
                acoes.append(
                    _Acao(
                        a.integration_id,
                        a.external_id,
                        a.plataforma,
                        "ligar",
                        mudou,
                        DESLIGADO,
                        d.skus_sp,
                    )
                )
    resumo["avaliados"] = resumo.get("avaliados", 0) + len(lista)
    for d in (decisoes[a.chave] for a in lista):
        resumo[f"quer_{d.desejado}"] = resumo.get(f"quer_{d.desejado}", 0) + 1
    return acoes


# =============================================================================
# Escrita
# =============================================================================


async def _chamar(
    cliente: Any,
    plataforma: str,
    external_id: str,
    *,
    ligar: bool,
    gtin: Callable[[], Awaitable[flex_gtin.Preenchimento]] | None = None,
) -> flex_api.ResultadoFlex:
    """UMA mudança de Flex na plataforma (já dentro da trava do anúncio).

    Shopee recusou por código de barras vazio (16/11/2026) e veio `gtin`: o
    sistema preenche as variações vazias (services/flex_gtin) e tenta UMA vez
    de novo. O que ficou sem código vai no detalhe do erro (a tela mostra)."""
    if plataforma == flex_envio.PLATAFORMA_ML:
        if ligar:
            return await cliente.ligar_flex(external_id)
        return await cliente.desligar_flex(external_id)
    canais = _canais_shopee()
    # Shopee: lê a lista COMPLETA de canais agora (nunca lista parcial nem
    # velha), escreve, e confere lendo de novo.
    lidos = await cliente.ler_canais_flex([external_id], canais)
    antes = lidos.get(external_id)
    if antes is None:
        return flex_api.ResultadoFlex(
            flex_api.INDISPONIVEL, detalhe="a Shopee não devolveu o anúncio"
        )
    if not antes.ok:
        return antes
    if antes.has_flex is ligar:
        return flex_api.ResultadoFlex(flex_api.OK, has_flex=ligar, detalhe="já estava assim")
    res = await cliente.atualizar_canal_flex(
        external_id, list(antes.canais or ()), ligar=ligar, canais_flex=canais
    )
    nota = ""
    if not res.ok and gtin is not None and flex_gtin.recusa_por_gtin(res.detalhe):
        feito = await gtin()
        nota = feito.nota()
        if feito.gravados:
            res = await cliente.atualizar_canal_flex(
                external_id, list(antes.canais or ()), ligar=ligar, canais_flex=canais
            )
        if not res.ok and flex_gtin.recusa_por_gtin(res.detalhe):
            extra = "; ".join(t for t in (nota, feito.faltou()) if t)
            if extra:
                res = replace(res, detalhe=f"{res.detalhe} — {extra}"[:500])
    if not res.ok:
        return replace(await _qual_promocao(cliente, external_id, res), nota=nota)
    depois = (await cliente.ler_canais_flex([external_id], canais)).get(external_id)
    if depois is None or not depois.ok:
        return flex_api.ResultadoFlex(
            flex_api.ERRO,
            detalhe="a Shopee aceitou, mas a conferência não leu o anúncio",
            nota=nota,
        )
    if depois.has_flex is not ligar:
        # A Shopee às vezes leva minutos para MOSTRAR a mudança (12/11/2026:
        # 58202772455 apareceu ligado ~4 min depois). Não é erro: espera — a
        # próxima rodada lê antes de mandar de novo (e, lido como se quer, o
        # aviso some).
        return flex_api.ResultadoFlex(flex_api.REPETIR, detalhe=SHOPEE_CONFIRMANDO, nota=nota)
    return flex_api.ResultadoFlex(
        flex_api.OK, has_flex=ligar, status_http=res.status_http, nota=nota
    )


def _confirmando(res: flex_api.ResultadoFlex) -> bool:
    """A Shopee aceitou a escrita e ainda não mostra a mudança."""
    return res.tipo == flex_api.REPETIR and res.detalhe == SHOPEE_CONFIRMANDO


async def _qual_promocao(
    cliente: Any, external_id: str, res: flex_api.ResultadoFlex
) -> flex_api.ResultadoFlex:
    """A Shopee recusou porque o anúncio está em promoção ("Cannot update
    logistic info because the product has promotion" — 12/11/2026, 1º teste,
    58202772455): lê QUAL promoção (`get_item_promotion`, só leitura) e põe o
    nome em português no detalhe — a tela diz se é Desconto da loja, Oferta
    Relâmpago ou campanha. Outra recusa, ou a leitura falhou: como veio (a
    leitura que falha diz "não deu para ler qual")."""
    if flex_textos.SHOPEE_RECUSA_PROMOCAO not in (res.detalhe or "").lower():
        return res
    nomes: list[str] = []
    ler = getattr(cliente, "promocoes_dos_anuncios", None)
    if ler is not None:
        try:
            promocoes, _ = await ler([external_id])
            nomes = flex_textos.promocoes_shopee(promocoes.get(int(external_id)) or [])
        except Exception as exc:  # noqa: BLE001 — sem o nome, fica o aviso genérico
            logger.info("flex_promocao_nao_lida", item=external_id, erro=str(exc)[:200])
    qual = "; ".join(nomes) if nomes else "não deu para ler qual"
    return replace(res, detalhe=f"{flex_textos.PREFIXO_PROMOCAO} {qual}")


def _aplicar_resultado(
    est: FlexAnuncioEstado, res: flex_api.ResultadoFlex, acao: str, agora: datetime
) -> None:
    if res.ok:
        est.observado = LIGADO if res.has_flex else DESLIGADO
        est.observado_em = agora
        est.aplicado_em = agora
        est.tentativas = 0
        est.proxima_tentativa = None
        est.ultimo_erro = None
        if res.has_flex:
            est.recusa = None
            est.aguardando_aprovacao = False
            if _varredura():
                _sem_recusa(est)  # M-1111: ligou — o Não autorizado sai
        if acao == "ligar":
            # A aprovação foi usada: se a plataforma (ou alguém no painel)
            # desligar depois, LIGAR de novo pede outra aprovação.
            est.aprovado_em = None
            est.aprovado_por = None
        est.atualizado_em = agora
        return
    est.tentativas = int(est.tentativas or 0) + 1
    est.ultimo_erro = f"{acao}: {res.texto()}"[:500]
    # A escrita falhou: o estado gravado não vale até ser lido de novo (a
    # rodada seguinte lê antes de tentar outra vez).
    est.observado_em = None
    if acao == "ligar" and _varredura():
        _ligar_falhou(est, res, agora)
    elif res.tipo in flex_api.TIPOS_RECUSA:
        if acao == "ligar":
            est.recusa = res.texto()
            est.desejado = INELEGIVEL
            est.motivo = f"a plataforma recusou ligar: {res.texto()}"
            est.aguardando_aprovacao = False
            est.aprovado_em = None
            est.aprovado_por = None
            est.proxima_tentativa = None
        else:
            # Desligar recusado (pausado responde "item down"?): tenta de novo
            # em 1 h — com o anúncio reativado, ele não pode ficar o dia
            # inteiro vendendo pelo Flex sem .sp.
            est.proxima_tentativa = agora + _ESPERA_RECUSA_DESLIGAR
    elif acao != "ligar" and ativo_na_plataforma(est.status_anuncio):
        # 07/12/2026: anúncio ativo que continua ligado vende pelo Flex — a
        # espera é curta (`espera_desligar_ativo`).
        est.proxima_tentativa = agora + espera_desligar_ativo(res, est.tentativas)
    else:
        est.proxima_tentativa = agora + _espera(est.tentativas)
    est.atualizado_em = agora


def _ligar_falhou(est: FlexAnuncioEstado, res: flex_api.ResultadoFlex, agora: datetime) -> None:
    """M-1111: o LIGAR que falhou, com a varredura. Recusa que não é passageira conta em
    `recusas` (seguidas); na `_NAO_AUTORIZADO_SEGUIDAS`ª com `_NAO_AUTORIZADO_DEPOIS` desde a 1ª,
    a recusa definitiva (TIPOS_RECUSA) ou a tentativa do dia de quem já é Não autorizado: Não
    autorizado (1 tentativa por dia por 7 dias). O resto espera como sempre, até 1 hora."""
    if recusa_da_loja(res):
        est.recusas = int(est.recusas or 0) + 1
        est.recusa_desde = est.recusa_desde or agora
        if (
            res.tipo in flex_api.TIPOS_RECUSA
            or est.nao_autorizado_em is not None
            or (
                est.recusas >= _NAO_AUTORIZADO_SEGUIDAS
                and agora - est.recusa_desde >= _NAO_AUTORIZADO_DEPOIS
            )
        ):
            _virar_nao_autorizado(est, res.texto(), agora)
            return
    est.proxima_tentativa = agora + min(_espera(est.tentativas), _ESPERA_LIGAR_VARREDURA)


def limite_da_conta(res: flex_api.ResultadoFlex) -> bool:
    """A plataforma disse que a CONTA passou do limite de chamadas (429, ou o
    "rate limit" da Shopee)? As próximas chamadas da conta só bateriam no
    mesmo muro."""
    if res.tipo != flex_api.REPETIR:
        return False
    detalhe = (res.detalhe or "").lower()
    return res.status_http == 429 or any(
        t in detalhe for t in ("too_many", "too many", "rate_limit", "rate limit")
    )


def para_a_conta(res: flex_api.ResultadoFlex) -> bool:
    """Depois desta resposta, as outras escritas da conta nesta rodada ficam
    para a próxima (revisão de 07/12/2026, como as leituras em `_ler`): o
    limite da conta (429) ou o token recusado (401 / refresh que falhou)."""
    if limite_da_conta(res):
        return True
    return res.tipo == flex_api.SEM_PERMISSAO and res.status_http in (None, 401)


def espera_desligar_ativo(res: flex_api.ResultadoFlex, tentativas: int) -> timedelta:
    """Quanto o DESLIGAR que falhou num anúncio ATIVO espera (revisão de
    07/12/2026). Pura.

      • Shopee "confirmando" (aceitou e ainda mostra ligado): 5, 10 e depois
        20 min — a leitura continua a cada passe; lida desligada, some;
      • passageira (rede, 5xx, 409): 3 min;
      • limite da conta (429), token, recusa estranha: a espera crescente de
        sempre, com teto de 30 min."""
    n = max(1, int(tentativas or 0))
    if _confirmando(res):
        # 1 min a menos: os passes são de 5 em 5 min e a escrita sai segundos
        # depois do começo deles — sem a folga, "5 min" virava 10.
        espera = min(_ESPERA_CONFIRMANDO * (2 ** min(n - 1, 4)), _ESPERA_CONFIRMANDO_MAX)
        return espera - _FOLGA_CONFIRMANDO
    if res.tipo == flex_api.REPETIR and not limite_da_conta(res):
        return _ESPERA_DESLIGAR_ATIVO
    return min(_espera(n), _ESPERA_DESLIGAR_ATIVO_MAX)


async def montar_bling(session: AsyncSession) -> Any:
    """Cliente do Bling — o mesmo do robô de prioridade. Os testes trocam esta
    função (nenhuma chamada real ao Bling)."""
    from app.services import nf_emissao_gerar

    return await nf_emissao_gerar._bling_client_opt(session)


def _virtual_do_saldo(linha: Mapping[str, Any]) -> int | None:
    """Saldo VIRTUAL de uma linha do /estoques/saldos (a mesma leitura do botão
    "Atualizar do Bling", routers/estoque.py): a soma dos depósitos, ou o
    total quando a linha não traz depósitos."""
    depositos = linha.get("depositos") or []
    if depositos:
        return sum(int(float(d.get("saldoVirtual") or 0)) for d in depositos)
    total = linha.get("saldoVirtualTotal")
    return None if total is None else int(float(total))


async def saldos_bling(skus_sp: Collection[str]) -> dict[str, int] | None:
    """Saldo VIRTUAL de cada .sp lido AGORA no Bling (`GET /estoques/saldos`,
    pelo id do produto no Bling). None = não deu para confirmar (Bling fora,
    SKU sem produto ativo com id do Bling, produto que o Bling não devolveu):
    quem chama trata como desconhecido — e desconhecido não liga."""
    alvos = sorted({x.strip().lower() for x in skus_sp if x and x.strip()})
    if not alvos:
        return None
    ids: dict[str, set[int]] = defaultdict(set)
    async with session_scope() as s:
        for sku, bid in (
            await s.execute(
                select(func.lower(Product.sku), Product.bling_product_id).where(
                    func.lower(Product.sku).in_(alvos),
                    Product.situacao == "A",
                    Product.bling_product_id.is_not(None),
                )
            )
        ).all():
            ids[sku].add(int(bid))
        if any(not ids.get(sku) for sku in alvos):
            return None
        try:
            cliente = await montar_bling(s)
        except Exception as exc:  # noqa: BLE001 — sem Bling: não confirma
            logger.warning("flex_bling_cliente_falhou", erro=str(exc)[:200])
            return None
    if cliente is None:
        return None
    todos = sorted({b for v in ids.values() for b in v})
    virtual: dict[int, int] = {}
    try:
        for inicio in range(0, len(todos), 50):
            r = await cliente._request(
                "GET",
                "/estoques/saldos",
                params=[("idsProdutos[]", str(b)) for b in todos[inicio : inicio + 50]],
            )
            r.raise_for_status()
            for linha in (r.json() or {}).get("data") or []:
                try:
                    pid = int((linha.get("produto") or {}).get("id") or 0)
                except (TypeError, ValueError):
                    continue
                v = _virtual_do_saldo(linha)
                if pid and v is not None:
                    virtual[pid] = v
    except Exception as exc:  # noqa: BLE001 — 429/timeout/5xx: não confirma
        logger.warning("flex_bling_saldos_falhou", skus=alvos, erro=str(exc)[:200])
        return None
    out: dict[str, int] = {}
    for sku in alvos:
        if any(b not in virtual for b in ids[sku]):
            return None
        out[sku] = min(virtual[b] for b in ids[sku])  # gêmeos: o menor, como no banco
    return out


async def _conferir_no_bling(
    session: AsyncSession, skus_sp: Collection[str], tag: flex_local.TagDaConta | None = None
) -> str | None:
    """Antes de LIGAR: o saldo Flex de cada .sp com o saldo virtual lido AGORA
    no Bling, e não o `products.stock` (que só muda quando o webhook do Bling
    chega — e o da reserva às vezes não vem). Devolve None quando o Bling
    confirma; senão, o porquê de não ligar agora.

    O Bling já traz a reserva dos pedidos que o robô levou ao .sp; os pedidos
    Flex FORA do .sp continuam descontados (a reserva deles está no outro
    lote, mas a peça sai de São Bernardo)."""
    skus = sorted({x.strip().lower() for x in skus_sp if x and x.strip()})
    if not skus:
        return f"o anúncio não tem .{_lote_flex(tag)} para conferir no Bling"
    estoque = _estoque_da_rodada.get()
    if estoque is not None:
        # M-707 item 3: com o Estoque de venda em Ligado, a conferência é no Estoque (a leitura
        # mais nova: a do minuto, se veio depois da desta rodada), não no Bling.
        return await _conferir_no_estoque(skus, estoque)
    bling = await saldos_bling(skus)
    if bling is None:
        return f"não deu para conferir o saldo do .{_lote_flex(tag)} no Bling agora"
    banco = await calcular_saldos(session, skus, tag)
    cfg = ConfigFlex.das_configuracoes()
    for sku in skus:
        pendentes = banco[sku].pendentes if sku in banco else 0
        livre = bling[sku] - pendentes
        if livre < cfg.n_liga:
            return (
                f"o Bling mostra só {max(livre, 0)} peça(s) livre(s) em {sku} — "
                f"precisa de {cfg.n_liga} para ligar"
            )
    return None


def _guardar_modelos(
    est: FlexAnuncioEstado, modelos: Iterable[ModeloShopee], agora: datetime
) -> None:
    est.modelos = _modelos_para_json(modelos)
    est.modelos_em = agora
    est.modelos_tentativa_em = agora
    est.modelos_falhas = 0


def _falha_modelos(est: FlexAnuncioEstado, agora: datetime) -> None:
    est.modelos_tentativa_em = agora
    est.modelos_falhas = int(est.modelos_falhas or 0) + 1


async def _refs_dos_vinculos(
    session: AsyncSession, integration_id: UUID, external_id: str
) -> tuple[set[str], set[str]]:
    """(variações que um vínculo VIVO cobre, variações só com vínculo morto) de
    UM anúncio da Shopee — a mesma leitura de `montar_anuncios` (o duplicado
    da 0333 não conta como morto)."""
    rows = await session.execute(
        select(
            ProductLink.external_id,
            ProductLink.variation_id,
            ProductLink.morto_desde,
            ProductLink.morto_motivo,
        ).where(
            ProductLink.integration_id == integration_id,
            ProductLink.platform == IntegrationPlatform.SHOPEE,
            or_(
                ProductLink.external_id == external_id,
                ProductLink.external_id.like(f"{external_id}\\_%"),
            ),
        )
    )
    vivas: set[str] = set()
    mortas: set[str] = set()
    for ext, variacao, morto_desde, morto_motivo in rows.all():
        if _id_anuncio(flex_envio.PLATAFORMA_SHOPEE, ext) != external_id:
            continue
        ref = _chave_variacao(variacao)
        if morto_desde is None:
            vivas.add(ref)
        elif not eh_duplicado(morto_motivo):
            mortas.add(ref)
    return vivas, mortas - vivas


async def _conferir_modelos(
    session: AsyncSession, cliente: Any, est: FlexAnuncioEstado, agora: datetime
) -> tuple[str, str] | None:
    """Antes de LIGAR na Shopee (16/11/2026): a lista INTEIRA de variações do
    anúncio — a guardada, se lida há menos de `_MODELOS_FRESCO_LIGAR`; senão
    lida agora (e guardada) — contra os vínculos dele.

    None = pode ligar; (INELEGIVEL, motivo) = tem variação que o DaVinci não
    controla (a regra de sempre: o Flex vale para o anúncio inteiro);
    (REPETIR, porquê) = não deu para ler — não liga, a aprovação continua."""
    vivas, mortas = await _refs_dos_vinculos(session, est.integration_id, est.external_id)
    lista = None
    if est.modelos_em is not None and est.modelos_em >= agora - _MODELOS_FRESCO_LIGAR:
        lista = _modelos_do_json(est.modelos)
        if lista is not None and not lista_confiavel(lista, vivas):
            lista = None
    if lista is None:
        falhou_agora = (
            int(est.modelos_falhas or 0) > 0
            and est.modelos_tentativa_em is not None
            and est.modelos_tentativa_em >= agora - _MODELOS_FRESCO_LIGAR
        )
        if falhou_agora:
            # A rodada acabou de tentar e falhar: não chama a Shopee de novo
            # nem conta a mesma falha duas vezes (a espera cresceria em dobro).
            return flex_api.REPETIR, MOTIVO_SEM_MODELOS
        lista = await _pedir_modelos(cliente, est.external_id, vivas)
        if lista is None:
            _falha_modelos(est, agora)
            return flex_api.REPETIR, MOTIVO_SEM_MODELOS
        _guardar_modelos(est, lista, agora)
    for ref, sku, _estoque in lista:
        if ref in vivas:
            continue
        nome = _nome_variacao(Variacao(sku=sku, ref=ref))
        if ref in mortas:
            return INELEGIVEL, f"variação {nome} com vínculo morto no DaVinci"
        return INELEGIVEL, f"variação {nome} sem vínculo com produto do DaVinci"
    return None


async def _travar_esperando(
    session: AsyncSession, chave: int, espera: float, *, passo: float = 0.2
) -> bool:
    """A trava do anúncio (ou da rodada), esperando até `espera` segundos que
    o outro processo (a rodada lendo ou escrevendo nele) termine."""
    fim = time.monotonic() + max(0.0, espera)
    while True:
        if await _travar(session, chave):
            return True
        if time.monotonic() >= fim:
            return False
        await asyncio.sleep(passo)


async def _escrever(
    cliente: Any,
    *,
    integration_id: UUID,
    external_id: str,
    plataforma: str,
    acao: str,
    modo: str,
    por: UUID | None,
    skus_sp: Collection[str] = (),
    esperar_trava: float = 0.0,
    bling_id: int | None = None,
    motivo: str | None = None,
    ao_chamar: Callable[[flex_api.ResultadoFlex], None] | None = None,
) -> str:
    """Uma escrita, serializada por anúncio: trava → relê o estado → confere
    se ainda é preciso → chama → grava estado + trilha (commit solta a trava).

    `ao_chamar` recebe a resposta da plataforma (só quando ela foi chamada):
    é por ela que `_aplicar` para a conta no 1º 429 / token recusado.

    LIGAR confere antes o saldo do .sp no Bling (`_conferir_no_bling`): sem
    confirmação, não liga — fica a falha com espera, e a aprovação continua.

    `_DESLIGAR_VENDA` (07/12/2026, `desligar_pela_venda`): o pedido Flex
    `bling_id` vendeu sem peça no local — desliga SEMPRE, sem olhar o estado
    gravado (a Shopee que ainda confirma mostra o anúncio desligado no banco e
    ligado para o cliente): a plataforma é lida antes de escrever (`_chamar`).
    `motivo` vai para o estado e para a trilha.

    Devolve o tipo do resultado, "ocupado" (outro processo está no anúncio),
    "mudou" (o estado relido já não pede a escrita) ou, na emergência e no
    desligar de uma pessoa (`desligar`), "ja_desligado" (relido dentro da
    trava: nada a desligar)."""
    agora = _agora()
    async with session_scope() as s:
        chave = _chave_trava(integration_id, external_id)
        travou = (
            await _travar_esperando(s, chave, esperar_trava)
            if esperar_trava > 0
            else await _travar(s, chave)
        )
        if not travou:
            return "ocupado"
        est = await s.get(FlexAnuncioEstado, (integration_id, external_id))
        if acao == _DESLIGAR_VENDA:
            if est is None:
                est = FlexAnuncioEstado(
                    integration_id=integration_id,
                    external_id=external_id,
                    plataforma=plataforma,
                    desejado=DESLIGADO,
                    tentativas=0,
                    leitura_falhas=0,
                    aguardando_aprovacao=False,
                )
                s.add(est)
            # A rodada seguinte refaz o desejado pela regra; até lá a tela
            # mostra o porquê. A aprovação para ligar (se havia) não vale mais.
            # NÃO marca "desligado à mão": se o Bling confirmar peça no local,
            # a regra volta a poder ligar (com a conferência de sempre).
            est.desejado = DESLIGADO
            est.motivo = motivo or est.motivo
            est.aguardando_aprovacao = False
            est.aprovado_em = None
            est.aprovado_por = None
        elif acao in ("emergencia", _DESLIGAR_PESSOA):
            if est is None:
                if acao == _DESLIGAR_PESSOA:
                    return "mudou"
                est = FlexAnuncioEstado(
                    integration_id=integration_id,
                    external_id=external_id,
                    plataforma=plataforma,
                    desejado=DESLIGADO,
                    tentativas=0,
                    aguardando_aprovacao=False,
                )
                s.add(est)
            est.desejado = DESLIGADO
            if acao == "emergencia":
                # M-1112: no botão Flex (e na emergência das tags), o motivo da tag desligada.
                est.motivo = motivo or "emergência: desligado por uma pessoa"
            else:
                est.motivo = MOTIVO_DESLIGADO_POR_PESSOA
            est.aguardando_aprovacao = False
            est.aprovado_em = None
            est.aprovado_por = None
            # M-707 item 6 (só com a chave das regras novas em "ligado"): não
            # marca mais "desligado à mão" — a rodada seguinte religa pela
            # regra da posição (a parada de verdade é o Modo do Flex em
            # desligado). Sem ela, como sempre: uma pessoa desligou, com
            # "Aprovar sozinho" o sistema não religa este anúncio — espera
            # alguém aprovar (13/11/2026).
            if not flex_config.sem_aprovacao():
                est.desligado_mao_em = agora
                est.desligado_mao_por = por
            if est.observado == DESLIGADO:
                # Relido DENTRO da trava: a plataforma está desligada (a
                # rodada que segurava a trava não chegou a ligar). Nada a
                # chamar — a aprovação já saiu, nada volta a ligar sozinho.
                est.atualizado_em = agora
                return "ja_desligado"
        elif est is None:
            return "mudou"
        elif acao == _LIGAR_TAG:
            if est.observado == LIGADO:
                return "ja_ligado"
            est.motivo = motivo or est.motivo
        elif acao == "ligar" and not (
            est.desejado == LIGADO
            and (flex_config.sem_aprovacao() or est.aprovado_em is not None)
            and est.observado == DESLIGADO
        ):
            return "mudou"
        elif acao == "desligar" and not (est.desejado != LIGADO and est.observado == LIGADO):
            return "mudou"
        antes = est.observado
        if acao == "ligar" and plataforma == flex_envio.PLATAFORMA_SHOPEE:
            # Toda a lista de variações, fresca, antes de LIGAR (16/11/2026):
            # a variação que o DaVinci não controla também sairia pelo Flex.
            barrou = await _conferir_modelos(s, cliente, est, agora)
            if barrou is not None:
                tipo_barrou, texto = barrou
                if tipo_barrou == INELEGIVEL:
                    est.desejado = INELEGIVEL
                    est.motivo = texto
                    est.aguardando_aprovacao = False
                    est.aprovado_em = None
                    est.aprovado_por = None
                    est.atualizado_em = agora
                    s.add(
                        _log(
                            acao="decidir",
                            modo=modo,
                            resultado="ok",
                            integration_id=integration_id,
                            external_id=external_id,
                            plataforma=plataforma,
                            estado_antes=LIGADO,
                            estado_depois=INELEGIVEL,
                            saldo_sp=est.saldo_sp,
                            motivo=texto,
                            por=por,
                        )
                    )
                    return "mudou"
                res = flex_api.ResultadoFlex(flex_api.REPETIR, detalhe=texto)
                _aplicar_resultado(est, res, acao, agora)
                s.add(
                    _log(
                        acao=acao,
                        modo=modo,
                        # Barrado ANTES de chamar a Shopee: "ignorado", não
                        # "erro" — o "ligar/erro" conta como escrita que pode
                        # ter valido (`_nosso_pela_trilha`) e daria a histerese
                        # ao Flex que alguém ligar por fora logo depois.
                        resultado=_BARRADO_ANTES,
                        integration_id=integration_id,
                        external_id=external_id,
                        plataforma=plataforma,
                        estado_antes=antes,
                        estado_depois=antes,
                        saldo_sp=est.saldo_sp,
                        sku=",".join(sorted(skus_sp)) or None,
                        motivo=est.motivo,
                        erro=texto,
                        por=por,
                    )
                )
                return res.tipo
        if acao == "ligar":
            porque = await _conferir_no_bling(s, skus_sp, flex_local.da_conta(integration_id))
            if porque is not None:
                res = flex_api.ResultadoFlex(flex_api.REPETIR, detalhe=porque)
                _aplicar_resultado(est, res, acao, agora)
                s.add(
                    _log(
                        acao=acao,
                        modo=modo,
                        resultado=_BARRADO_ANTES,  # não chamou a plataforma
                        integration_id=integration_id,
                        external_id=external_id,
                        plataforma=plataforma,
                        estado_antes=antes,
                        estado_depois=antes,
                        saldo_sp=est.saldo_sp,
                        sku=",".join(sorted(skus_sp)) or None,
                        motivo=est.motivo,
                        erro=porque,
                        por=por,
                    )
                )
                return res.tipo
        gtin = None
        if plataforma == flex_envio.PLATAFORMA_SHOPEE:
            gtin = _preencher_gtin(s, cliente, integration_id, external_id)
        # M-1111 item 5: o LIGAR do anúncio desligado fora do DaVinci (a marca da leitura).
        religar = acao == "ligar" and est.desligado_fora_em is not None
        if plataforma == flex_envio.PLATAFORMA_ML:
            await _limite_ml.vaga()  # M-1111 item 3: abaixo de 600 por minuto no ML
        try:
            res = await _chamar(
                cliente, plataforma, external_id, ligar=acao in ("ligar", _LIGAR_TAG), gtin=gtin
            )
        except Exception as exc:  # noqa: BLE001 — os clientes classificam; isto é defesa
            # Um anúncio com resposta inesperada não derruba as outras
            # escritas da rodada: vira erro com espera, como qualquer outro.
            logger.warning(
                "flex_escrita_inesperada", external_id=external_id, erro=str(exc)[:200]
            )
            res = flex_api.ResultadoFlex(flex_api.ERRO, detalhe=f"inesperado: {str(exc)[:200]}")
        if ao_chamar is not None:
            ao_chamar(res)
        desligar = acao in ("emergencia", _DESLIGAR_PESSOA, _DESLIGAR_VENDA)
        na_trilha = "desligar" if desligar else ("ligar" if acao == _LIGAR_TAG else acao)
        _aplicar_resultado(est, res, na_trilha, agora)
        religado = religar and res.ok and est.observado == LIGADO
        if religado:
            est.desligado_fora_em = None
        s.add(
            _log(
                acao="emergencia" if acao == "emergencia" else na_trilha,
                modo=modo,
                resultado="ok" if res.ok else ("pendente" if _confirmando(res) else "erro"),
                integration_id=integration_id,
                external_id=external_id,
                plataforma=plataforma,
                estado_antes=antes,
                estado_depois=est.observado if res.ok else antes,
                saldo_sp=est.saldo_sp,
                motivo="; ".join(
                    t for t in (MOTIVO_RELIGADO if religado else None, est.motivo, res.nota) if t
                )
                or None,
                erro=None if res.ok else res.texto(),
                por=por,
                bling_id=bling_id,
            )
        )
        return res.tipo


def _preencher_gtin(
    session: AsyncSession, cliente: Any, integration_id: UUID, external_id: str
) -> Callable[[], Awaitable[flex_gtin.Preenchimento]]:
    """O preenchimento do código de barras deste anúncio, para o `_chamar`
    usar só se a Shopee recusar por GTIN. Os anúncios das outras lojas são
    lidos com o cliente de cada loja (um por loja)."""
    clientes: dict[UUID, Any] = {}

    async def _cliente_de(iid: UUID) -> Any:
        if iid == integration_id:
            return cliente
        integ = await session.get(Integration, iid)
        if integ is None or integ.archived_at is not None:
            return None
        return await _cliente(integ, clientes)

    async def _fazer() -> flex_gtin.Preenchimento:
        return await flex_gtin.preencher(
            session,
            cliente,
            integration_id=integration_id,
            item_id=external_id,
            cliente_de=_cliente_de,
        )

    return _fazer


async def _saiu_de_uso(iid: UUID) -> bool:
    """A conta passou a "—" em Cadastros › Contas no meio da rodada (M-370)?"""
    if flex_local.da_conta(iid) is None:
        return False
    from app.services import flex_tag_em_uso

    agora = await flex_tag_em_uso.ler(flex_local.atual())
    return agora is None or iid not in agora.contas


async def _aplicar(
    acoes: list[_Acao],
    integracoes: Mapping[UUID, Integration],
    clientes: dict[UUID, Any],
    *,
    modo: str,
    por: UUID | None,
    resumo: dict,
    prazo: float | None = None,
) -> None:
    """Faz (ou simula) as escritas da rodada: primeiro TODO desligar, depois os
    ligar aprovados.

    DESLIGAR não tem teto por rodada (07/12/2026 — antes eram 50, e com a fila
    cheia o anúncio que vendia sem peça em SP esperava rodadas): vão todos,
    `_DESLIGAR_PARALELO` de cada vez, o mais perigoso primeiro (`_perigo`:
    anúncio ativo, sem peça no .sp, o que menos falhou, contas do local de
    saída antes das de outra tag — M-370). O que não couber no
    `prazo` (time.monotonic) fica para a próxima rodada (`adiados_prazo`).
    LIGAR continua com o teto (`flex_teto_escritas_por_rodada`) e só depois
    dos desligar.

    Freios por conta (revisão de 07/12/2026): no máximo `_TETO_DESLIGAR_CONTA`
    desligar por conta nesta rodada (`adiados_teto_desligar`), e a conta que
    responde 429 ou recusa o token (`para_a_conta`) não recebe mais nenhuma
    escrita nesta rodada (`adiados_limite`) — como as leituras em `_ler`."""
    if not acoes:
        return
    em_outra = flex_local.em_outra_tag()
    acoes = sorted(
        acoes,
        key=lambda a: (
            0 if a.acao == "desligar" else 1,
            a.integration_id in em_outra,
            str(a.integration_id),
        ),
    )
    if not flex_config.pode_escrever(modo):
        # observar: NENHUMA chamada de escrita. Fica a trilha do que faria —
        # uma vez, quando o estado muda (não a cada rodada).
        resumo["simulados"] = resumo.get("simulados", 0) + len(acoes)
        novas = [a for a in acoes if a.mudou]
        if novas:
            async with session_scope() as s:
                for a in novas:
                    s.add(
                        _log(
                            acao=a.acao,
                            modo=modo,
                            resultado="simulado",
                            integration_id=a.integration_id,
                            external_id=a.external_id,
                            plataforma=a.plataforma,
                            estado_antes=a.antes,
                            estado_depois=LIGADO if a.acao == "ligar" else DESLIGADO,
                            motivo=f"modo {modo}: não escreve na plataforma",
                            por=por,
                        )
                    )
        return

    shopee_escreve = flex_config.shopee_escrita()
    teto = max(0, int(get_settings().flex_teto_escritas_por_rodada or 0))
    escritas = 0
    ligados = 0
    ignoradas: list[_Acao] = []
    paradas: set[UUID] = set()
    desligar_por_conta: Counter[UUID] = Counter()
    ligar_por_conta: Counter[UUID] = Counter()
    varredura = _varredura()  # M-1111 item 3

    def _vigiar(iid: UUID) -> Callable[[flex_api.ResultadoFlex], None]:
        def _ver(res: flex_api.ResultadoFlex) -> None:
            if iid not in paradas and para_a_conta(res):
                paradas.add(iid)
                resumo["contas_paradas_escrita"] = resumo.get("contas_paradas_escrita", 0) + 1
                logger.warning(
                    "flex_escritas_conta_parada", integration_id=str(iid), resposta=res.texto()
                )

        return _ver

    def _so_leitura(a: _Acao) -> bool:
        return a.plataforma == flex_envio.PLATAFORMA_SHOPEE and not shopee_escreve

    def _estourou() -> bool:
        return prazo is not None and time.monotonic() >= prazo

    def _perigo(a: _Acao) -> tuple:
        # Ativo e sem peça no .sp primeiro; com conta em outra tag (M-370), o
        # que já falhou 2 vezes depois dos outros (senão uma conta cheia de
        # recusados tomaria o tempo de todas); menos falhas antes; as contas
        # do local de saída antes das de outra tag.
        return (
            0 if a.ativo else 1,
            0 if a.saldo is None or a.saldo <= 0 else 1,
            bool(em_outra) and a.tentativas > 1,
            a.tentativas,
            a.integration_id in em_outra,
            str(a.integration_id),
            a.external_id,
        )

    async def _uma(a: _Acao) -> None:
        nonlocal escritas, ligados
        if _so_leitura(a):
            resumo["shopee_so_leitura"] = resumo.get("shopee_so_leitura", 0) + 1
            if a.mudou:
                ignoradas.append(a)
            return
        if _estourou():
            resumo["adiados_prazo"] = resumo.get("adiados_prazo", 0) + 1
            return
        integ = integracoes.get(a.integration_id)
        cli = await _cliente(integ, clientes) if integ is not None else None
        if cli is None:
            resumo["sem_cliente"] = resumo.get("sem_cliente", 0) + 1
            return
        if await _saiu_de_uso(a.integration_id):
            resumo["sem_tag_em_uso"] = resumo.get("sem_tag_em_uso", 0) + 1
            return
        # Os freios por conta, conferidos logo antes de chamar (as outras
        # tarefas em paralelo podem ter parado a conta enquanto esta esperava).
        if a.integration_id in paradas:
            resumo["adiados_limite"] = resumo.get("adiados_limite", 0) + 1
            return
        if a.acao == "desligar":
            if desligar_por_conta[a.integration_id] >= _TETO_DESLIGAR_CONTA:
                resumo["adiados_teto_desligar"] = resumo.get("adiados_teto_desligar", 0) + 1
                return
            desligar_por_conta[a.integration_id] += 1
        elif varredura:
            # M-1111 item 3: teto de LIGAR por conta (o resto vai na rodada seguinte).
            if ligar_por_conta[a.integration_id] >= _TETO_LIGAR_CONTA:
                resumo["adiados_teto_ligar"] = resumo.get("adiados_teto_ligar", 0) + 1
                return
            ligar_por_conta[a.integration_id] += 1
        tipo = await _escrever(
            cli,
            integration_id=a.integration_id,
            external_id=a.external_id,
            plataforma=a.plataforma,
            acao=a.acao,
            modo=modo,
            por=por,
            skus_sp=a.skus_sp,
            ao_chamar=_vigiar(a.integration_id),
        )
        if tipo in ("ocupado", "mudou"):
            resumo[tipo] = resumo.get(tipo, 0) + 1
            if a.acao == "desligar":
                desligar_por_conta[a.integration_id] -= 1  # não chamou a plataforma
            elif varredura:
                ligar_por_conta[a.integration_id] -= 1
            return
        escritas += 1
        if a.acao == "ligar":
            ligados += 1
        chave = f"{a.acao}_{'ok' if tipo == flex_api.OK else 'falhou'}"
        resumo[chave] = resumo.get(chave, 0) + 1

    desligar = sorted((a for a in acoes if a.acao == "desligar"), key=_perigo)
    if desligar:
        # Os clientes antes (um por conta, sem corrida entre as tarefas — o
        # refresh do token do ML é de uso único).
        for iid in sorted({a.integration_id for a in desligar}, key=str):
            if (integ := integracoes.get(iid)) is not None:
                await _cliente(integ, clientes)
        paralelo = asyncio.Semaphore(_DESLIGAR_PARALELO)

        async def _com_vaga(a: _Acao) -> None:
            async with paralelo:
                await _uma(a)

        await asyncio.gather(*(_com_vaga(a) for a in desligar))
        if len(desligar) > teto > 0:
            # Sem teto, de propósito; mas muitos de uma vez é sinal para olhar.
            logger.warning("flex_muitos_desligar", desligar=len(desligar), teto=teto)
    ligar = [x for x in acoes if x.acao == "ligar"]
    if varredura and ligar:
        # M-1111 item 3: LIGAR sem o teto geral — até `_TETO_LIGAR_CONTA` por conta, em
        # paralelo como o desligar, parando no prazo e no 429 da conta (`_uma`). O que falhou
        # menos vai antes, com as contas em rodízio.
        for iid in sorted({a.integration_id for a in ligar}, key=str):
            if (integ := integracoes.get(iid)) is not None:
                await _cliente(integ, clientes)
        vagas_ligar = asyncio.Semaphore(_LIGAR_PARALELO)

        async def _ligar_com_vaga(a: _Acao) -> None:
            async with vagas_ligar:
                await _uma(a)

        fila = sorted(ligar, key=lambda a: (a.tentativas, str(a.integration_id), a.external_id))
        await asyncio.gather(*(_ligar_com_vaga(a) for a in _rodizio_acoes(fila)))
    else:
        for a in ligar:
            if not _so_leitura(a) and ligados >= teto:
                resumo["adiados_teto"] = resumo.get("adiados_teto", 0) + 1
                continue
            await _uma(a)
    resumo["escritas"] = resumo.get("escritas", 0) + escritas
    if ignoradas:
        async with session_scope() as s:
            for a in ignoradas:
                s.add(
                    _log(
                        acao=a.acao,
                        modo=modo,
                        resultado="ignorado",
                        integration_id=a.integration_id,
                        external_id=a.external_id,
                        plataforma=a.plataforma,
                        estado_antes=a.antes,
                        motivo="escrita da Shopee desligada (flex_shopee_escrita)",
                        por=por,
                    )
                )


# =============================================================================
# Entradas
# =============================================================================


class FlexRegraError(Exception):
    """Pedido que a regra não deixa fazer (a tela mostra o `codigo`)."""

    def __init__(self, codigo: str, detalhe: str = "") -> None:
        super().__init__(detalhe or codigo)
        self.codigo = codigo
        self.detalhe = detalhe


async def rodar_motor(
    *,
    modo: str | None = None,
    ler: bool = True,
    so_desligar: bool = False,
    somente: Collection[tuple[UUID, str]] | None = None,
    por: UUID | None = None,
    origem: str = "cron",
    reler_contas: bool = False,
    rapida: bool = False,
    esperar_trava: float = 0.0,
) -> dict:
    """Uma rodada do motor. Respeita o modo; uma rodada de cada vez.

    `rapida` (07/12/2026): o passe rápido da Shopee — só desliga, e só com
    modo e escrita da Shopee que escrevem (em observar não roda: a rodada
    inteira já registra o que faria). Ver `_rodada`.

    `esperar_trava` (revisão de 07/12/2026, a rodada do cron): espera até
    esses segundos a trava do motor (o passe rápido ou o gancho do pedido
    podem estar nela) em vez de pular a rodada. Os prazos da rodada contam
    desde o começo da espera — o job não passa do tempo dele.

    `reler_contas`: pergunta a assinatura (e a origem) de todas as contas sem
    o cache de 1 h — o "Sincronizar agora" (quem trocou o endereço do Flex
    no painel do ML vê na hora).

    `ler=False, so_desligar=True`: o passe barato do gancho do pedido Flex —
    só banco + os DESLIGAR que o novo saldo pede (pelo último estado lido).
    `somente`: grava/lê/escreve só esses anúncios (a aprovação) — a regra e o
    limite por família continuam olhando todos.

    M-707: com o Estoque de venda em Ligado, a rodada decide pelo Estoque
    (`_ler_estoque`, uma leitura; o passe rápido e o `origem="evento"` usam a
    do minuto, `estoque_guardado`). Sem leitura que valha: nada é ligado nem
    desligado. `origem="evento"` com códigos que mudaram (`estoque_no_minuto`):
    lê e escreve só os anúncios deles, ligando também."""
    inicio = time.monotonic()
    m = flex_config.modo(modo)
    resumo: dict[str, Any] = {"modo": m, "origem": origem, "rodou": False}
    if m == flex_config.MODO_DESLIGADO:
        return resumo
    if rapida and not (flex_config.pode_escrever(m) and flex_config.shopee_escrita()):
        resumo["motivo"] = "passe rápido só com a escrita da Shopee ligada"
        return resumo
    contas = flex_config.contas()
    if not contas:
        resumo["motivo"] = "nenhuma conta em flex_contas"
        return resumo
    # O local de saída (cidade + lote), relido do banco e FIXADO: vale a rodada
    # inteira, mesmo que alguém troque no meio dela. Relê junto a posição do
    # Estoque de venda (M-707), de que a regra depende.
    local = await flex_local.carregar(forcar=True)
    cfg = ConfigFlex.das_configuracoes()
    resumo["local"] = f"{local.cidade} (.{local.lote})"
    async with session_scope() as trava:
        travou = (
            await _travar_esperando(trava, _MOTOR_LOCK_KEY, esperar_trava, passo=1.0)
            if esperar_trava > 0
            else await _travar(trava, _MOTOR_LOCK_KEY)
        )
        if not travou:
            resumo["ocupado"] = True
            return resumo
        esperou = time.monotonic() - inicio
        if esperou >= 1.0:
            resumo["esperou_trava_s"] = round(esperou)
        resumo["rodou"] = True
        estoque: EstoqueFlex | None = None
        mudaram: set[str] | None = None
        if flex_config.estoque_venda() == flex_config.ESTOQUE_LIGADO:
            resumo["estoque_venda"] = flex_config.ESTOQUE_LIGADO
            if origem == ORIGEM_EVENTO or rapida:
                # A leitura do minuto (item 5: a mesma, não uma segunda).
                guardado = await estoque_guardado()
                estoque = guardado if _vale_agora(guardado) else None
                porque = None if estoque is not None else "sem a leitura do minuto"
                if origem == ORIGEM_EVENTO:
                    mudaram = await _tirar_mudaram()
            else:
                estoque, porque = await _ler_estoque()
            if estoque is None:
                # Item 7: leitura falhou ou incompleta — a rodada não liga nem desliga nada.
                resumo["motivo"] = f"Estoque de venda: {porque} — nada ligado nem desligado"
                logger.warning("flex_motor_sem_estoque", motivo=porque, origem=origem)
                return resumo
            if mudaram:
                resumo["codigos_mudaram"] = len(mudaram)
                ler, so_desligar = True, False
            if flex_config.tag_por_conta() == flex_config.TAG_ATIVO and local.contas is None:
                # Item 1/12: as contas do local entram juntas na tag por conta.
                if await _entrar_do_local(local):
                    local = await flex_local.carregar(forcar=True)
        if flex_config.tag_por_conta() == flex_config.TAG_ATIVO:
            from app.services import flex_tag_em_uso

            local, contas = await flex_tag_em_uso.da_rodada(local, contas)
        token = _estoque_da_rodada.set(estoque)
        try:
            with flex_local.fixar(local):
                await _rodada(
                    cfg,
                    contas,
                    modo=m,
                    ler=ler,
                    so_desligar=so_desligar,
                    alvo=set(somente) if somente is not None else None,
                    por=por,
                    resumo=resumo,
                    reler_contas=reler_contas,
                    rapida=rapida,
                    inicio=inicio,
                    mudaram=mudaram or None,
                )
        finally:
            _estoque_da_rodada.reset(token)
    logger.info("flex_motor_rodada", **{k: v for k, v in resumo.items() if v not in (0, None)})
    return resumo


async def _contas_para_ligar(
    contas: Collection[UUID], *, regra: bool = True, varredura: bool = False
) -> set[UUID]:
    """Contas com um "tentar de novo" ainda não usado ou — `regra`, no modo que escreve — com
    algum anúncio que a regra queria LIGAR na rodada anterior (lido desligado): a rodada relê a
    assinatura delas antes de ligar. M-707 item 6: era só o aprovado (sem aprovação, a regra
    basta); em observar nada liga, então a regra não força a releitura (cache de 1 h).

    `varredura` (M-1111 item 1, com `regra`): toda conta com anúncio que a regra quer LIGADO (ou
    Não autorizado, que tenta 1 vez por dia) — o lido desligado na varredura de 1 hora é ligado
    na MESMA rodada, e o LIGAR só sai em conta relida nela."""
    if not contas:
        return set()
    est = FlexAnuncioEstado
    quer: Any = est.aprovado_em.is_not(None)
    if regra and varredura:
        quer = or_(quer, est.desejado == LIGADO, est.nao_autorizado_em.is_not(None))
    elif regra:
        quer = or_(quer, and_(est.desejado == LIGADO, est.observado == DESLIGADO))
    async with session_scope() as s:
        rows = await s.execute(
            select(est.integration_id)
            .where(est.integration_id.in_(list(contas)), quer)
            .distinct()
        )
        return {r[0] for r in rows.all()}


_ERRO_LIGAR_COM_CODIGO = re.compile(r"^ligar: (?P<codigo>\d{3})\b")


def _recusa_guardada(ultimo_erro: str | None) -> str | None:
    """O texto da recusa que não é passageira no `ultimo_erro` gravado ("ligar: 409 …"), ou None
    (sem código, 429 ou 5xx). Pura."""
    m = _ERRO_LIGAR_COM_CODIGO.match(ultimo_erro or "")
    if m is None:
        return None
    codigo = int(m["codigo"])
    if codigo == 429 or codigo >= 500 or codigo < 400:
        return None
    return (ultimo_erro or "")[len("ligar: ") :].strip() or None


async def _recusas_guardadas(contas: Collection[UUID], agora: datetime) -> dict[str, int]:
    """M-1111, o que já estava gravado antes da varredura (roda em toda rodada; só acha alguma
    coisa na 1ª):
      • item 6: o LIGAR recusado com código que não é passageiro ("ligar: 409 …", as tentativas
        em `tentativas`) passa a contar em `recusas`, desde o 1º erro de ligar na trilha depois
        do último que deu certo — com 3 ou mais e 24 h, vira Não autorizado já nesta rodada;
      • a recusa definitiva de antes (`recusa`, TIPOS_RECUSA) também se chama Não autorizado;
      • a espera do LIGAR barrado pelo Bling (até a M-1110) é solta: o Bling não é mais
        conferido; e nenhuma espera de LIGAR passa de 1 hora."""
    out: dict[str, int] = {}
    if not contas:
        return out
    est = FlexAnuncioEstado
    async with session_scope() as s:
        linhas = (
            (
                await s.execute(
                    select(est).where(
                        est.integration_id.in_(list(contas)),
                        est.nao_autorizado_em.is_(None),
                        or_(
                            est.recusa.is_not(None),
                            and_(est.recusas == 0, est.ultimo_erro.like("ligar: %")),
                            and_(
                                est.ultimo_erro.like("ligar: %"),
                                est.proxima_tentativa > agora + _ESPERA_LIGAR_VARREDURA,
                            ),
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        herdar = [
            e
            for e in linhas
            if not e.recusa and not e.recusas and _recusa_guardada(e.ultimo_erro) is not None
        ]
        desde: dict[tuple[UUID, str], datetime] = {}
        if herdar:
            trilha = await s.execute(
                select(
                    FlexLog.integration_id,
                    FlexLog.external_id,
                    FlexLog.resultado,
                    FlexLog.criado_em,
                )
                .where(
                    FlexLog.acao == "ligar",
                    FlexLog.resultado.in_(("ok", "erro")),
                    tuple_(FlexLog.integration_id, FlexLog.external_id).in_(
                        [(e.integration_id, e.external_id) for e in herdar]
                    ),
                )
                .order_by(FlexLog.criado_em)
            )
            for iid, ext, resultado, quando in trilha.all():
                chave = (iid, ext)
                if resultado == "ok":
                    desde.pop(chave, None)  # a recusa recomeça depois do que deu certo
                else:
                    desde.setdefault(chave, quando)
        herdar_ids = {(e.integration_id, e.external_id) for e in herdar}
        for e in linhas:
            chave = (e.integration_id, e.external_id)
            mudou = False
            if e.recusa:
                _virar_nao_autorizado(e, e.recusa, agora)
                out["nao_autorizado_herdados"] = out.get("nao_autorizado_herdados", 0) + 1
                e.atualizado_em = agora
                continue
            texto = _recusa_guardada(e.ultimo_erro)
            if chave in herdar_ids and texto is not None:
                e.recusas = max(1, int(e.tentativas or 0))
                e.recusa_desde = desde.get(chave) or agora
                mudou = True
                if (
                    e.recusas >= _NAO_AUTORIZADO_SEGUIDAS
                    and agora - e.recusa_desde >= _NAO_AUTORIZADO_DEPOIS
                ):
                    _virar_nao_autorizado(e, texto, agora)
                    out["nao_autorizado_herdados"] = out.get("nao_autorizado_herdados", 0) + 1
                else:
                    out["recusas_herdadas"] = out.get("recusas_herdadas", 0) + 1
            if e.proxima_tentativa is not None and e.nao_autorizado_em is None:
                if (e.ultimo_erro or "").startswith(_BARRADO_PELO_BLING):
                    e.proxima_tentativa = None
                    out["esperas_do_bling_soltas"] = out.get("esperas_do_bling_soltas", 0) + 1
                    mudou = True
                elif e.proxima_tentativa > agora + _ESPERA_LIGAR_VARREDURA:
                    e.proxima_tentativa = agora + _ESPERA_LIGAR_VARREDURA
                    mudou = True
            if mudou:
                e.atualizado_em = agora
    return out


async def _rodada(
    cfg: ConfigFlex,
    contas: Collection[UUID],
    *,
    modo: str,
    ler: bool,
    so_desligar: bool,
    alvo: set[tuple[UUID, str]] | None,
    por: UUID | None,
    resumo: dict,
    reler_contas: bool = False,
    rapida: bool = False,
    inicio: float | None = None,
    mudaram: Collection[str] | None = None,
) -> None:
    """Uma rodada. `rapida` (passe rápido da Shopee, 07/12/2026): a regra
    olha todas as contas (o limite por família é de todas), mas só LÊ os
    anúncios da Shopee que ela não quer ligados — até `_TETO_LEITURAS_RAPIDA`
    —, sem perguntar das contas à plataforma (vale o banco), sem descoberta
    nem variações, e só DESLIGA o que a leitura DESTE passe mostrou ligado
    (revisão de 07/12/2026: antes desligava também pelo último estado lido, e
    o ML ligado pelo estado antigo levava DELETE a cada 5 min).

    `inicio` (time.monotonic): de quando os prazos contam — o começo do job,
    com a espera pela trava (`rodar_motor`)."""
    agora = _agora()
    # Conta desde o começo: a espera pela trava, a conferência das contas e a
    # descoberta também gastam o tempo do job.
    inicio = time.monotonic() if inicio is None else inicio
    prazo = inicio + (_PRAZO_LEITURAS_RAPIDA_S if rapida else _PRAZO_LEITURAS_S)
    rodada_inteira = ler and alvo is None and not rapida
    if rapida:
        prazo_escritas = inicio + _PRAZO_ESCRITAS_RAPIDA_S
    else:
        prazo_escritas = inicio + (
            _PRAZO_ESCRITAS_S if rodada_inteira else _PRAZO_ESCRITAS_CURTO_S
        )
    if rapida:
        so_desligar = True
    async with session_scope() as s:
        integracoes = await integracoes_permitidas(s, contas)
        # M-1112: as contas cuja tag foi desligada no botão Flex (a regra quer desligado nelas).
        desligadas = await flex_tags.integracoes_desligadas(s) if integracoes else {}
        if integracoes and mudaram:
            # M-707 item 5: o passe na hora — só os anúncios dos códigos que mudaram.
            todos = await montar_anuncios(s, integracoes)
            alvo = {a.chave for a in todos if _toca(a, mudaram, cfg)} | (alvo or set())
            resumo["anuncios_na_hora"] = len(alvo)
    if not integracoes:
        resumo["motivo"] = "nenhuma conta permitida ativa (ML/Shopee)"
        return
    if mudaram and not alvo:
        return
    # M-1111: a varredura de 1 hora (só com a chave do Flex pelo Estoque, M-1110), na rodada
    # que lê e pode ligar.
    varredura = (
        _varredura() and ler and not rapida and not so_desligar and flex_config.pode_escrever(modo)
    )
    if varredura:
        herdou = await _recusas_guardadas(integracoes.keys(), agora)
        for k, v in herdou.items():
            resumo[k] = resumo.get(k, 0) + v
    clientes: dict[UUID, Any] = {}
    # A conta pode ter Flex? (cache de 1 h; o passe barato só lê o banco.)
    # Antes de LIGAR (anúncio aprovado — o desta aprovação ou um que ficou
    # esperando), a assinatura e a origem são lidas de novo, sem o cache de
    # 1 h: o endereço do Flex pode ter saído da cidade do local há pouco.
    forcar: set[UUID] = set()
    if ler and not rapida:
        if reler_contas:
            forcar = set(integracoes)
        else:
            if alvo:
                forcar |= {iid for iid, _ext in alvo}
            forcar |= await _contas_para_ligar(
                integracoes.keys(),
                regra=flex_config.pode_escrever(modo) and flex_config.sem_aprovacao(),
                varredura=varredura,
            )
    relidas: set[UUID] = set()
    contas_flex = await _conferir_contas(
        integracoes,
        clientes,
        agora,
        resumo,
        perguntar=ler and not rapida,
        forcar=forcar,
        relidas=relidas,
    )
    vistos: dict[tuple[UUID, str], str] = {}
    if rodada_inteira:
        vistos = await _descobrir(integracoes, contas_flex, clientes, agora, resumo, modo=modo)
    async with session_scope() as s:
        estados = await _fotos_dos_estados(s, integracoes.keys())
        anuncios = _com_estado(await montar_anuncios(s, integracoes), estados, agora)
        anuncios = [a for a in anuncios if a.integration_id in integracoes]
        anuncios = _com_nao_mexe(anuncios, await robo_nao_mexe(s, integracoes.keys()))
        anuncios = _com_status(anuncios, vistos, agora)
        anuncios = _com_contas(
            anuncios,
            contas_flex,
            shopee_escreve=flex_config.shopee_escrita(),
            desligadas=desligadas,
        )
        saldos = await _saldos(s, anuncios, cfg)
    resumo["contas"] = len(integracoes)
    resumo["anuncios"] = len(anuncios)

    decisoes = com_tags_desligadas(decidir_lote(anuncios, saldos, cfg), anuncios, desligadas)
    leituras: dict[tuple[UUID, str], flex_api.ResultadoFlex] = {}
    if ler:
        escolhidos = _escolher_leituras(
            anuncios, decisoes, estados, alvo, agora, varredura=varredura, vigiar=desligadas
        )
        if rapida:
            escolhidos = da_passada_rapida(escolhidos, decisoes)
        teto_ml, paralelo_ml = _TETO_LEITURAS_ML, 1
        if varredura:
            # M-1111 item 4: o teto do ML sobe o necessário para a 1 hora (os que podem precisar
            # de escrita e os que a regra quer ligados há mais de 1 hora sem leitura), com
            # leitura em paralelo, dentro do limite por minuto e do prazo.
            teto_ml = max(
                teto_ml, _leituras_da_varredura(escolhidos, decisoes, estados, agora, desligadas)
            )
            paralelo_ml = _LER_ML_PARALELO
        leituras = await _ler(
            escolhidos,
            integracoes,
            clientes,
            resumo,
            prazo=prazo,
            teto_ml=teto_ml,
            paralelo_ml=paralelo_ml,
        )
        if leituras:
            anuncios = _com_leituras(anuncios, leituras, agora)
            decisoes = com_tags_desligadas(
                decidir_lote(anuncios, saldos, cfg), anuncios, desligadas
            )
        if varredura and alvo is None:
            controla = [a for a in anuncios if not flex_local.so_desliga(a.integration_id)]
            quer, atrasados = varredura_atrasados(controla, decisoes, estados, leituras, agora)
            resumo["varredura_quer_ligado"] = quer
            resumo["varredura_atrasados"] = atrasados
            # Item 4: no log da rodada, sempre (o esperado é 0).
            logger.info("flex_varredura_1h", quer_ligado=quer, passaram_de_1h=atrasados)
    if rapida:
        # Grava e escreve SÓ os anúncios da Shopee lidos neste passe (a
        # leitura que falhou ganha a espera dela; a escrita pede o estado
        # fresco, como na rodada).
        alvo = set(leituras)

    # As variações INTEIRAS dos anúncios da Shopee que a regra quer ligados
    # (16/11/2026): a importação guarda um modelo só, e a variação sem vínculo
    # aparecia e sumia — o robô desligava e religava o mesmo anúncio.
    modelos_lidos: dict[tuple[UUID, str], tuple[ModeloShopee, ...]] = {}
    modelos_falhou: set[tuple[UUID, str]] = set()
    if ler and not rapida:
        para_modelos = _escolher_modelos(
            anuncios, decisoes, saldos, cfg, alvo, agora, fresco=reler_contas
        )
        if para_modelos:
            modelos_lidos, modelos_falhou = await _ler_modelos(
                para_modelos, integracoes, clientes, resumo, prazo=prazo
            )
            if modelos_lidos:
                anuncios = [
                    _com_modelos(a, modelos_lidos[a.chave], agora)
                    if a.chave in modelos_lidos
                    else a
                    for a in anuncios
                ]
                decisoes = com_tags_desligadas(
                    decidir_lote(anuncios, saldos, cfg), anuncios, desligadas
                )

    acoes = await _gravar(
        anuncios,
        decisoes,
        leituras,
        alvo=alvo,
        agora=agora,
        modo=modo,
        por=por,
        so_desligar=so_desligar,
        resumo=resumo,
        modelos_lidos=modelos_lidos,
        modelos_falhou=modelos_falhou,
        pelo_ultimo_lido=so_desligar and not rapida,
    )
    # LIGAR só na conta cuja assinatura (e origem) foi relida AGORA: a
    # aprovação que chegou no meio da rodada, ou a releitura que falhou,
    # espera a próxima — a aprovação continua valendo (revisão de 08/10/2026).
    sem_releitura = [a for a in acoes if a.acao == "ligar" and a.integration_id not in relidas]
    if sem_releitura:
        resumo["ligar_esperando_releitura"] = len(sem_releitura)
        acoes = [a for a in acoes if not (a.acao == "ligar" and a.integration_id not in relidas)]
    # Tag da conta não lida (M-370): nada é ligado.
    acoes = [a for a in acoes if a.acao != "ligar" or not flex_local.so_desliga(a.integration_id)]
    await _aplicar(
        acoes, integracoes, clientes, modo=modo, por=por, resumo=resumo, prazo=prazo_escritas
    )


async def aprovar(integration_id: UUID, external_id: str, *, por: UUID | None) -> dict:
    """Uma pessoa aprova LIGAR o Flex no anúncio. Em piloto/ativo o motor roda
    na hora só para ele (relê o estado, recalcula com o saldo de agora e
    liga se ainda for o caso); em observar fica só a aprovação.

    Também é o "tente de novo" depois de uma recusa da plataforma — e depois
    de uma aprovação que ainda não ligou (Bling sem confirmar, rodada
    ocupada). Com a rodada ocupada, `ocupado=True`: quem chama (a tela)
    põe na fila um job que tenta de novo em seguida (worker
    `flex_aprovado_run`) — a aprovação continua valendo."""
    m = flex_config.modo()
    if m == flex_config.MODO_DESLIGADO:
        raise FlexRegraError("flex_desligado", "o Flex está com flex_modo=desligado")
    await flex_local.carregar()
    if integration_id not in flex_config.contas():
        raise FlexRegraError("conta_nao_permitida", "a conta não está em flex_contas")
    agora = _agora()
    async with session_scope() as s:
        est = await s.get(FlexAnuncioEstado, (integration_id, external_id))
        if est is None:
            raise FlexRegraError("nao_avaliado", "o motor ainda não avaliou este anúncio")
        shopee = est.plataforma == flex_envio.PLATAFORMA_SHOPEE
        if shopee and not flex_config.shopee_escrita():
            # Aprovar não ligaria nada (e a aprovação ficaria pendurada até
            # alguém ligar a escrita da Shopee — aí dispararia sozinha).
            raise FlexRegraError(
                "shopee_so_leitura",
                "na Shopee o DaVinci só confere: ligue a Entrega Direta à mão no Seller Center",
            )
        conta = await s.get(FlexConta, integration_id)
        if conta is not None and conta.flex_ativo is False:
            raise FlexRegraError(
                "conta_sem_flex",
                bloqueio_da_conta(est.plataforma, conta_flex_da_linha(conta))
                or "a conta não pode ter Flex",
            )
        if conta is not None and conta.flex_ativo is True:
            # Saída do Flex fora da cidade do local: aprovar não pode ficar
            # pendurado até alguém trocar o endereço (aí ligaria sozinho).
            fora = por_que_nao_mexe(est.plataforma, conta_flex_da_linha(conta), integration_id)
            if fora:
                raise FlexRegraError("conta_fora_da_origem", fora)
        if est.desejado != LIGADO and not est.recusa:
            raise FlexRegraError("nao_elegivel", est.motivo or "a regra não quer o Flex ligado")
        recusa_antes = est.recusa
        est.aprovado_por = por
        est.aprovado_em = agora
        est.aguardando_aprovacao = False
        est.recusa = None
        # Uma pessoa aprovou: o "desligado à mão" deixa de valer.
        est.desligado_mao_em = None
        est.desligado_mao_por = None
        est.atualizado_em = agora
        s.add(
            _log(
                acao="aprovar",
                modo=m,
                resultado="ok",
                integration_id=integration_id,
                external_id=external_id,
                plataforma=est.plataforma,
                estado_antes=est.observado,
                estado_depois=LIGADO,
                saldo_sp=est.saldo_sp,
                motivo=(
                    f"tentar de novo depois da recusa: {recusa_antes}"
                    if recusa_antes
                    else est.motivo
                ),
                por=por,
            )
        )
    out: dict[str, Any] = {"aprovado": True, "modo": m, "aplicado": False, "ocupado": False}
    if flex_config.pode_escrever(m):
        out.update(await aplicar_aprovado(integration_id, external_id, por=por, modo=m))
    return out


async def aplicar_aprovado(
    integration_id: UUID, external_id: str, *, por: UUID | None, modo: str | None = None
) -> dict:
    """Roda o motor só para o anúncio aprovado (a aprovação e o job que tenta
    de novo quando a rodada estava ocupada)."""
    resumo = await rodar_motor(
        modo=modo, somente={(integration_id, external_id)}, por=por, origem="aprovacao"
    )
    return {
        "motor": resumo,
        "aplicado": bool(resumo.get("ligar_ok")),
        "ocupado": bool(resumo.get("ocupado")),
    }


async def desligar(integration_id: UUID, external_id: str, *, por: UUID | None) -> dict:
    """Uma pessoa desliga o Flex de UM anúncio (tela: "Desligar selecionados",
    12/11/2026 — no lugar do "Desligar tudo", que desligava também o Flex das
    contas do ML que saem de Piracicaba).

    Só em piloto/ativo e só em conta PRONTA — a que o robô controla: loja da
    Shopee com a Entrega Direta ligada, conta do ML com a saída do Flex no
    local de saída. O Flex de outra cidade não é desta tela (desliga-se no
    painel da plataforma).

    Tira a aprovação: com peça no local, a rodada seguinte pede aprovação de
    novo — o motor nunca religa sozinho. M-707 item 6 (só com a chave das
    regras novas em "ligado"): sem "desligado à mão" — com peça no local, a
    regra religa na rodada que relê a conta; a parada de verdade é o Modo do
    Flex desligado. Devolve `resultado` = o tipo da escrita (`_escrever`: ok,
    ja_desligado, ocupado, repetir, erro…)."""
    m = flex_config.modo()
    if not flex_config.pode_escrever(m):
        raise FlexRegraError(
            "nao_escreve", f"o Flex está em {m}: o sistema não mexe nas plataformas"
        )
    await flex_local.carregar()
    if integration_id not in flex_config.contas():
        raise FlexRegraError("conta_nao_permitida", "a conta não está em flex_contas")
    async with session_scope() as s:
        est = await s.get(FlexAnuncioEstado, (integration_id, external_id))
        if est is None:
            raise FlexRegraError("nao_avaliado", "o motor ainda não avaliou este anúncio")
        plataforma = est.plataforma
        if plataforma == flex_envio.PLATAFORMA_SHOPEE and not flex_config.shopee_escrita():
            raise FlexRegraError(
                "shopee_so_leitura",
                "na Shopee o DaVinci só confere: desligue a Entrega Direta à mão no Seller Center",
            )
        conta = await s.get(FlexConta, integration_id)
        bloqueio = bloqueio_da_conta(
            plataforma,
            conta_flex_da_linha(conta) if conta is not None else None,
            flex_local.da_conta(integration_id),
        )
        if bloqueio:
            raise FlexRegraError("conta_nao_pronta", bloqueio)
        integ = (await integracoes_permitidas(s, {integration_id})).get(integration_id)
    if integ is None:
        raise FlexRegraError("conta_nao_permitida", "a conta não existe mais no DaVinci")
    cli = await _cliente(integ, {})
    if cli is None:
        raise FlexRegraError("sem_acesso", "não deu para acessar a conta na plataforma")
    tipo = await _escrever(
        cli,
        integration_id=integration_id,
        external_id=external_id,
        plataforma=plataforma,
        acao=_DESLIGAR_PESSOA,
        modo=m,
        por=por,
        esperar_trava=_ESPERA_TRAVA_EMERGENCIA,
    )
    return {"modo": m, "resultado": tipo}


# =============================================================================
# Venda Flex sem peça no local (07/12/2026)
# =============================================================================

# Resultado de `desligar_pela_venda` quando não houve chamada à plataforma.
VENDA_SEM_CONTA = "sem_conta"
VENDA_CONTA_NAO_PRONTA = "conta_nao_pronta"
VENDA_SEM_ANUNCIO = "sem_anuncio"
VENDA_SHOPEE_SO_LEITURA = "shopee_so_leitura"
VENDA_SIMULADO = "simulado"
VENDA_DESLIGADO = "flex_desligado"
# Todos os anúncios do pedido já foram tratados numa passada anterior (`pular`).
VENDA_NADA = "nada_a_fazer"


def motivo_da_venda(numero: str | None, lote: str) -> str:
    """O porquê no estado e na trilha do anúncio desligado pela venda."""
    pedido = f"pedido {numero}" if numero else "um pedido Flex"
    return f"vendeu pelo Flex sem peça no .{lote} ({pedido}) — desligado na hora pelo sistema"


async def anuncios_do_pedido(
    session: AsyncSession, integration_id: UUID, plataforma: str, codigos: Collection[str]
) -> list[str]:
    """Os anúncios da conta que vendem os SKUs do pedido: os vínculos VIVOS
    pelo SKU do produto ou pelo SKU do marketplace (o pedido chega com o SKU do
    anúncio). Sem repetir, no formato da plataforma (`_id_anuncio`)."""
    skus = sorted({c.strip().lower() for c in codigos if c and c.strip()})
    if not skus:
        return []
    rows = await session.execute(
        select(ProductLink.external_id)
        .join(Product, Product.id == ProductLink.product_id)
        .where(
            ProductLink.integration_id == integration_id,
            ProductLink.morto_desde.is_(None),
            or_(
                func.lower(Product.sku).in_(skus),
                func.lower(ProductLink.external_sku).in_(skus),
            ),
        )
    )
    return sorted({_id_anuncio(plataforma, ext) for (ext,) in rows.all()} - {""})


async def desligar_pela_venda(
    *,
    bling_id: int,
    numero: str | None,
    integration_id: UUID | None,
    plataforma: str | None,
    codigos: Collection[str],
    anuncios: Collection[str] = (),
    pular: Collection[str | None] = (),
) -> dict:
    """Pedido Flex que vendeu sem peça no local (o robô de prioridade não
    conseguiu levá-lo ao .sp — `flex_pedido.alerta`): desliga NA HORA o Flex /
    a Entrega Direta dos anúncios do pedido, sem esperar a rodada, o teto nem
    a espera de uma falha anterior. Nunca liga.

    Os anúncios (revisão de 07/12/2026): os que VENDERAM o pedido, como a
    plataforma disse (`anuncios`, `flex_pedido.anuncios` — mesmo o anúncio
    novo sem vínculo, a variação com vínculo morto, o SKU trocado à mão) e,
    de reserva, os da conta que vendem os SKUs do pedido por vínculo vivo.
    `pular`: os já tratados numa passada anterior (None = o "nenhum anúncio"
    já registrado); sobrando nada, devolve `VENDA_NADA` sem trilha nova.

    Segue o modo do Flex: em observar não escreve — fica a trilha `simulado`;
    na Shopee, só com a escrita da Shopee ligada. Só em conta PRONTA (a que o
    robô controla — `bloqueio_da_conta`, como o desligar de uma pessoa). Toda
    saída deixa trilha `desligar` com o `bling_id` do pedido (menos o anúncio
    "ocupado", que fica para a próxima passada): é por ela que quem chama
    (services/flex_venda) sabe que o pedido já foi tratado.

    Devolve {"modo", "resultado", "anuncios": [(id, tipo da escrita)]}:
    `resultado` = um dos VENDA_* quando nada foi chamado; senão "escreveu"."""
    m = flex_config.modo()
    out: dict[str, Any] = {"modo": m, "resultado": None, "anuncios": []}
    local = await flex_local.carregar()
    motivo = motivo_da_venda(numero, local.lote)
    plataforma_ok = plataforma in (flex_envio.PLATAFORMA_ML, flex_envio.PLATAFORMA_SHOPEE)
    integ = None
    conta = None
    externos: list[str] = []
    if integration_id is not None and plataforma_ok:
        async with session_scope() as s:
            if integration_id in flex_config.contas():
                integ = (await integracoes_permitidas(s, {integration_id})).get(integration_id)
                conta = await s.get(FlexConta, integration_id)
            pelo_sku = await anuncios_do_pedido(s, integration_id, plataforma, codigos)
            nao_mexe = await robo_nao_mexe(s, {integration_id})
        do_pedido = {_id_anuncio(plataforma, a) for a in anuncios} - {""}
        externos = sorted(do_pedido | set(pelo_sku))
    else:
        nao_mexe = {}
    feitos = set(pular)
    if (externos and feitos.issuperset(externos)) or (not externos and None in feitos):
        out["resultado"] = VENDA_NADA
        return out
    externos = [e for e in externos if e not in feitos]
    # O dono pediu para o robô não mexer (0595): nem a venda desliga. Fica a
    # trilha `ignorado` com o pedido (é por ela que o pedido conta como tratado).
    poupados = [e for e in externos if (integration_id, e) in nao_mexe]
    if poupados:
        async with session_scope() as s:
            for ext in poupados:
                s.add(
                    _log(
                        acao="desligar",
                        modo=m,
                        resultado="ignorado",
                        integration_id=integration_id,
                        external_id=ext,
                        plataforma=plataforma,
                        estado_depois=DESLIGADO,
                        sku=", ".join(sorted(codigos)) or None,
                        motivo=f"{motivo}: {MOTIVO_ROBO_NAO_MEXE}",
                        bling_id=bling_id,
                    )
                )
        out["anuncios"] = [(ext, "ignorado") for ext in poupados]
        externos = [e for e in externos if e not in poupados]
        if not externos:
            out["resultado"] = VENDA_NADA
            return out
    # Por que não chama a plataforma (None = chama).
    parar: tuple[str, str, str] | None = None
    if m == flex_config.MODO_DESLIGADO:
        parar = (VENDA_DESLIGADO, "ignorado", "o Flex do DaVinci está desligado")
    elif integration_id is None or not plataforma_ok:
        parar = (VENDA_SEM_CONTA, "ignorado", "pedido sem conta do ML/Shopee")
    elif integ is None:
        parar = (VENDA_CONTA_NAO_PRONTA, "ignorado", "a conta não está em flex_contas")
    elif bloqueio := bloqueio_da_conta(
        plataforma,
        conta_flex_da_linha(conta) if conta is not None else None,
        flex_local.da_conta(integration_id),
    ):
        parar = (VENDA_CONTA_NAO_PRONTA, "ignorado", bloqueio)
    elif not externos:
        parar = (
            VENDA_SEM_ANUNCIO,
            "ignorado",
            "nenhum anúncio no pedido nem vínculo vivo da conta com os SKUs",
        )
    elif not flex_config.pode_escrever(m):
        parar = (VENDA_SIMULADO, "simulado", f"modo {m}: não escreve na plataforma")
    elif plataforma == flex_envio.PLATAFORMA_SHOPEE and not flex_config.shopee_escrita():
        parar = (
            VENDA_SHOPEE_SO_LEITURA,
            "ignorado",
            "escrita da Shopee desligada (flex_shopee_escrita)",
        )
    if parar is not None:
        out["resultado"], resultado, porque = parar
        async with session_scope() as s:
            for ext in externos or [None]:
                s.add(
                    _log(
                        acao="desligar",
                        modo=m,
                        resultado=resultado,
                        integration_id=integration_id,
                        external_id=ext,
                        plataforma=plataforma if plataforma_ok else None,
                        estado_depois=DESLIGADO,
                        sku=", ".join(sorted(codigos)) or None,
                        motivo=f"{motivo}: {porque}",
                        bling_id=bling_id,
                    )
                )
        out["anuncios"] += [(ext, resultado) for ext in externos]
        return out
    cli = await _cliente(integ, {})
    out["resultado"] = "escreveu"
    for ext in externos:
        if cli is None:
            tipo = flex_api.SEM_PERMISSAO
            async with session_scope() as s:
                s.add(
                    _log(
                        acao="desligar",
                        modo=m,
                        resultado="erro",
                        integration_id=integration_id,
                        external_id=ext,
                        plataforma=plataforma,
                        motivo=motivo,
                        erro="sem acesso à conta (credencial)",
                        bling_id=bling_id,
                    )
                )
        else:
            tipo = await _escrever(
                cli,
                integration_id=integration_id,
                external_id=ext,
                plataforma=plataforma,
                acao=_DESLIGAR_VENDA,
                modo=m,
                por=None,
                esperar_trava=_ESPERA_TRAVA_EMERGENCIA,
                bling_id=bling_id,
                motivo=motivo,
            )
        out["anuncios"].append((ext, tipo))
    logger.info(
        "flex_venda_sem_peca_desligar",
        bling_id=bling_id,
        anuncios=[f"{e}:{t}" for e, t in out["anuncios"]],
    )
    return out


# =============================================================================
# Emergência (job do worker)
# =============================================================================


def _resumo_emergencia(modo: str, escreve: bool) -> dict[str, Any]:
    return {
        "modo": modo,
        "escreve": escreve,
        "alvos": 0,
        "ligados_conhecidos": 0,
        "processados": 0,
        "desligados": 0,
        "ja_desligados": 0,
        "falhas": 0,
        "ocupados": 0,
        "simulados": 0,
        "restantes": 0,
        "aprovacoes": 0,
        "contas_sem_flex": 0,
    }


async def preparar_emergencia(
    *, por: UUID | None, contas_escopo: Collection[UUID] | None = None
) -> dict:
    """O que o botão faz DENTRO do pedido HTTP (rápido, só banco): tira toda
    aprovação das contas (em piloto/ativo — nada volta a ligar sem uma pessoa
    aprovar de novo) e cria a linha da `flex_emergencia` que o job
    (`executar_emergencia`, worker `flex_emergencia_run`) vai cumprir. M-707
    item 6 (só com a chave das regras novas em "ligado"): sem aprovação, a
    regra religa na rodada seguinte que relê a conta — a parada que segura é o
    Modo do Flex desligado.

    Em observar/desligado não tira nada (a tela promete uma simulação):
    `aprovacoes` diz quantas sairiam. Sem conta: devolve `motivo` e nenhuma
    linha (`id` None).

    `contas_escopo`: só estas contas (usuário com equipe — routers/flex)."""
    m = flex_config.modo()
    escreve = flex_config.pode_escrever(m)
    resumo = _resumo_emergencia(m, escreve)
    contas = flex_config.contas()
    if contas_escopo is not None:
        contas = frozenset(contas) & frozenset(contas_escopo)
    if not contas:
        resumo["motivo"] = "nenhuma conta em flex_contas"
        return {"id": None, **resumo}
    agora = _agora()
    async with session_scope() as s:
        integracoes = await integracoes_permitidas(s, contas)
        if not integracoes:
            resumo["motivo"] = "nenhuma conta permitida ativa (ML/Shopee)"
            return {"id": None, **resumo}
        com_aprovacao = (
            FlexAnuncioEstado.integration_id.in_(list(integracoes)),
            FlexAnuncioEstado.aprovado_em.is_not(None),
        )
        if escreve:
            r = await s.execute(
                update(FlexAnuncioEstado)
                .where(*com_aprovacao)
                .values(aprovado_em=None, aprovado_por=None, atualizado_em=agora)
                .returning(FlexAnuncioEstado.integration_id, FlexAnuncioEstado.external_id)
            )
        else:
            r = await s.execute(
                select(FlexAnuncioEstado.integration_id, FlexAnuncioEstado.external_id).where(
                    *com_aprovacao
                )
            )
        aprovados = sorted({(str(iid), ext) for iid, ext in r.all()})
        resumo["aprovacoes"] = len(aprovados)
        linha = FlexEmergencia(
            por=por,
            escopo=None if contas_escopo is None else sorted(str(c) for c in contas),
            modo=m,
            status="na_fila",
            aprovados=[list(par) for par in aprovados],
            resumo=resumo,
            atualizado_em=agora,
        )
        s.add(linha)
        await s.flush()
        emergencia_id = int(linha.id)
    logger.warning(
        "flex_emergencia_pedida_job", id=emergencia_id, por=str(por) if por else None,
        aprovacoes=resumo["aprovacoes"], modo=m,
    )
    return {"id": emergencia_id, **resumo}


async def _gravar_andamento(
    emergencia_id: int, resumo: dict, *, status: str | None = None, erro: str | None = None
) -> None:
    agora = _agora()
    async with session_scope() as s:
        linha = await s.get(FlexEmergencia, emergencia_id)
        if linha is None:
            return
        linha.resumo = dict(resumo)
        linha.atualizado_em = agora
        if status is not None:
            linha.status = status
            if status == "rodando" and linha.iniciado_em is None:
                linha.iniciado_em = agora
            if status in ("concluida", "falhou"):
                linha.terminado_em = agora
        if erro is not None:
            linha.erro = erro[:500]


async def executar_emergencia(emergencia_id: int) -> dict:
    """O job da emergência: desliga o Flex de tudo nas contas da linha.

    Alvos: o que está ligado — ou que nunca foi lido — e o que tinha
    aprovação quando o botão foi apertado (a rodada pode estar no meio de
    ligá-lo), até `_TETO_EMERGENCIA` (`restantes` diz quanto falta: os que o
    teto cortou e os que outro processo segurava; apertar de novo continua).
    Primeiro os ligados conhecidos, os ativos antes dos pausados. Conta que
    a plataforma diz que não tem Flex (assinatura out/pending/404/403, canal
    desligado na loja) fica de fora — não há Flex lá para tirar, e eram
    centenas de DELETE inúteis. Conta que não deu para conferir entra (na
    dúvida, a emergência tenta). A descoberta da conta roda antes se tiver
    mais de 1 h: o anúncio que o DaVinci não conhece também desliga.

    Shopee sem `flex_shopee_escrita`: não escreve (fica em
    `shopee_so_leitura`). Em observar/desligado só SIMULA, sem efeito nenhum.

    Corrida com a rodada (revisão de 02/10/2026): (1) as aprovações saíram
    ANTES, no pedido HTTP — o `_escrever(ligar)` relê o estado dentro da trava
    do anúncio e não liga mais; (2) o anúncio que tinha aprovação também é
    alvo, mesmo lido desligado; (3) a emergência ESPERA a trava do anúncio
    (até `_ESPERA_TRAVA_EMERGENCIA` s) e relê o estado dentro dela — o que a
    rodada acabou de ligar é desligado em seguida.

    Andamento: `flex_emergencia.resumo`, regravado a cada
    `_EMERGENCIA_PROGRESSO_S` s (a tela consulta)."""
    local = await flex_local.carregar(forcar=True)
    async with session_scope() as s:
        linha = await s.get(FlexEmergencia, emergencia_id)
        if linha is None:
            return {"motivo": "emergência não encontrada"}
        if linha.status in ("concluida", "falhou"):
            return dict(linha.resumo or {})
        m = linha.modo
        por = linha.por
        escopo = None if linha.escopo is None else {UUID(str(x)) for x in linha.escopo}
        aprovados = {(UUID(str(iid)), str(ext)) for iid, ext in (linha.aprovados or [])}
        resumo: dict[str, Any] = {**_resumo_emergencia(m, False), **(linha.resumo or {})}
        # M-1112: o trabalho do botão Flex (uma tag, ou todas na emergência da M-1114).
        tag_id, acao_job = linha.tag_id, linha.acao
    # Escreve só se o modo do pedido E o de agora deixam (o modo pode ter
    # mudado entre o clique e o job — vale o lado seguro).
    escreve = flex_config.pode_escrever(m) and flex_config.pode_escrever()
    resumo["escreve"] = escreve
    try:
        await _gravar_andamento(emergencia_id, resumo, status="rodando")
        with flex_local.fixar(local):
            if acao_job == "ligar" and tag_id is not None:
                await _religar_tag(
                    emergencia_id, resumo, modo=m, escreve=escreve, por=por, tag_id=tag_id
                )
            else:
                await _executar_emergencia(
                    emergencia_id, resumo, modo=m, escreve=escreve, por=por, escopo=escopo,
                    aprovados=aprovados,
                )
    except Exception as exc:  # noqa: BLE001 — a tela tem de ver que parou
        logger.exception("flex_emergencia_falhou", id=emergencia_id)
        await _gravar_andamento(emergencia_id, resumo, status="falhou", erro=str(exc))
        raise
    await _gravar_andamento(emergencia_id, resumo, status="concluida")
    logger.warning("flex_emergencia", id=emergencia_id, por=str(por) if por else None, **resumo)
    return resumo


async def _executar_emergencia(
    emergencia_id: int,
    resumo: dict,
    *,
    modo: str,
    escreve: bool,
    por: UUID | None,
    escopo: set[UUID] | None,
    aprovados: set[tuple[UUID, str]],
) -> None:
    m = modo
    contas = flex_config.contas()
    # M-1112: o botão Flex alcança TODAS as contas da tag (a .cd que espera liberação também),
    # estejam ou não na lista do Flex — o escopo é exatamente o do trabalho.
    botao = bool(resumo.get("botao_flex"))
    if botao:
        contas = frozenset(escopo or ())
    elif escopo is not None:
        contas = frozenset(contas) & frozenset(escopo)
    agora = _agora()
    async with session_scope() as s:
        integracoes = await integracoes_permitidas(s, contas)
        # {integração: (tag, motivo)} das tags desligadas; e a tag de cada conta (para guardar os
        # anúncios que o botão desligou e ligar de novo os mesmos).
        marcas = await flex_tags.integracoes_desligadas(s) if botao else {}
        tag_da_conta = (
            {
                c.integration_id: c.tag_id
                for c in await flex_tags.contas_das_tags(s)
                if c.integration_id
            }
            if botao
            else {}
        )
    if not integracoes:
        resumo["motivo"] = "nenhuma conta permitida ativa (ML/Shopee)"
        return
    clientes: dict[UUID, Any] = {}
    contas_flex = await _conferir_contas(integracoes, clientes, agora, {}, perguntar=True)
    sem_flex = {iid for iid, c in contas_flex.items() if c.ativo is False}
    resumo["contas_sem_flex"] = len(sem_flex)
    vistos = await _descobrir(
        integracoes,
        contas_flex,
        clientes,
        agora,
        {},
        modo=m,
        idade=_DESCOBERTA_EMERGENCIA,
        maximo_contas=None,
    )
    async with session_scope() as s:
        estados = await _fotos_dos_estados(s, integracoes.keys())
        anuncios = _com_status(
            _com_estado(await montar_anuncios(s, integracoes), estados), vistos, agora
        )
    alvos = [
        a
        for a in anuncios
        if a.integration_id in integracoes
        and a.integration_id not in sem_flex
        and (a.observado in (LIGADO, None) or (escreve and a.chave in aprovados))
    ]
    alvos.sort(
        key=lambda a: (
            0 if a.observado == LIGADO else 1,
            0 if ativo_na_plataforma(a.status) else 1,
            str(a.integration_id),
            a.external_id,
        )
    )
    resumo["alvos"] = len(alvos)
    resumo["ligados_conhecidos"] = sum(1 for a in alvos if a.observado == LIGADO)
    resumo["restantes"] = len(alvos)
    resumo["total"] = min(len(alvos), _TETO_BOTAO_FLEX if botao else _TETO_EMERGENCIA)
    lote = alvos[: _TETO_BOTAO_FLEX if botao else _TETO_EMERGENCIA]
    desligou: list[tuple[UUID, str, str]] = []
    # A conferência das contas e a descoberta podem levar um tempo: a tela já
    # vê quantos alvos há (e que o job está vivo) antes da primeira escrita.
    await _gravar_andamento(emergencia_id, resumo)

    shopee_escreve = flex_config.shopee_escrita()
    logs: list[FlexLog] = []
    trava_andamento = asyncio.Lock()
    ultimo = [time.monotonic()]

    async def _andamento(forcar: bool = False) -> None:
        if not forcar and time.monotonic() - ultimo[0] < _EMERGENCIA_PROGRESSO_S:
            return
        async with trava_andamento:
            ultimo[0] = time.monotonic()
            resumo["restantes"] = (len(alvos) - resumo["processados"]) + resumo["ocupados"]
            await _gravar_andamento(emergencia_id, resumo)

    # Os clientes antes (um por conta, sem corrida entre as tarefas).
    if escreve:
        for iid in sorted({a.integration_id for a in lote}, key=str):
            await _cliente(integracoes[iid], clientes)

    paralelo = asyncio.Semaphore(_EMERGENCIA_PARALELO)

    async def _um(a: Anuncio) -> None:
        async with paralelo:
            resumo["processados"] += 1
            if not escreve:
                resumo["simulados"] += 1
                if a.observado == LIGADO:
                    logs.append(
                        _log(
                            acao="emergencia",
                            modo=m,
                            resultado="simulado",
                            integration_id=a.integration_id,
                            external_id=a.external_id,
                            plataforma=a.plataforma,
                            estado_antes=LIGADO,
                            estado_depois=DESLIGADO,
                            motivo=f"modo {m}: não escreve na plataforma",
                            por=por,
                        )
                    )
                return
            if a.plataforma == flex_envio.PLATAFORMA_SHOPEE and not shopee_escreve:
                resumo["shopee_so_leitura"] = resumo.get("shopee_so_leitura", 0) + 1
                return
            cli = clientes.get(a.integration_id)
            if cli is None:
                resumo["sem_cliente"] = resumo.get("sem_cliente", 0) + 1
                return
            marca = marcas.get(a.integration_id)
            # M-1112: o botão guarda só o que estava LIGADO (para ligar de novo os mesmos). O
            # anúncio do ML nunca lido é lido antes: desligado, não há o que desligar.
            estava = True if a.observado == LIGADO else None
            if botao and a.observado is None and a.plataforma == flex_envio.PLATAFORMA_ML:
                estava = await _ligado_agora(cli, a.external_id)
                resumo["lidos_antes"] = resumo.get("lidos_antes", 0) + 1
                if estava is False:
                    resumo["ja_desligados"] += 1
                    return
            chamada: list[flex_api.ResultadoFlex] = []
            tipo = await _escrever(
                cli,
                integration_id=a.integration_id,
                external_id=a.external_id,
                plataforma=a.plataforma,
                acao="emergencia",
                modo=m,
                por=por,
                esperar_trava=_ESPERA_TRAVA_EMERGENCIA,
                motivo=marca[1] if marca else None,
                ao_chamar=chamada.append,
            )
            if tipo == flex_api.OK and botao:
                # A Shopee lê antes de escrever: "já estava assim" = estava desligado.
                ja = bool(chamada) and chamada[0].detalhe == "já estava assim"
                if estava or (a.plataforma == flex_envio.PLATAFORMA_SHOPEE and not ja):
                    desligou.append((a.integration_id, a.external_id, a.plataforma))
            if tipo == "ocupado":
                # Outro processo segurou o anúncio além da espera: NÃO foi
                # desligado — conta em `restantes` (apertar de novo continua).
                resumo["ocupados"] += 1
            elif tipo == "ja_desligado":
                resumo["ja_desligados"] += 1
            elif tipo == flex_api.OK:
                resumo["desligados"] += 1
            else:
                resumo["falhas"] += 1
        await _andamento()

    await asyncio.gather(*(_um(a) for a in lote))
    resumo["restantes"] = (len(alvos) - resumo["processados"]) + resumo["ocupados"]
    async with session_scope() as s:
        if desligou:
            await flex_tags.guardar_desligados(s, tag_da_conta, desligou)
        s.add_all(logs)
        s.add(
            _log(
                acao="emergencia",
                modo=m,
                resultado="ok" if escreve else "simulado",
                motivo=(
                    f"emergência: {resumo['alvos']} alvo(s), {resumo['desligados']} desligado(s), "
                    f"{resumo['falhas']} falha(s), {resumo['ocupados']} ocupado(s), "
                    f"{resumo['simulados']} simulado(s), {resumo['restantes']} restante(s), "
                    f"{resumo['contas_sem_flex']} conta(s) sem Flex, "
                    f"{resumo['aprovacoes']} aprovação(ões) "
                    + ("retirada(s)" if escreve else "que sairia(m)")
                ),
                por=por,
            )
        )


async def _ligado_agora(cli: Any, external_id: str) -> bool | None:
    """M-1112: o Flex do anúncio do ML que o DaVinci nunca leu, lido agora (None = não deu)."""
    await _limite_ml.vaga()
    try:
        res = await cli.ler_flex(external_id)
    except Exception:  # noqa: BLE001 — na dúvida, a emergência desliga (e não guarda)
        return None
    return res.has_flex if res.ok else None


async def _religar_tag(
    emergencia_id: int,
    resumo: dict,
    *,
    modo: str,
    escreve: bool,
    por: UUID | None,
    tag_id: UUID,
) -> None:
    """M-1112, o job de LIGAR a tag no botão Flex: nas contas que o robô ainda não controla pelo
    saldo, liga de novo exatamente os anúncios que o botão desligou (`flex_tag_desligou`); nas
    outras, tudo volta pela regra do saldo na rodada que a rota enfileirou. Sai da lista o que
    ligou (ou já estava ligado); a falha fica (o próximo Ligar tenta de novo). Em observar só
    simula. A tag desligada de novo antes do job: não liga nada."""
    m = modo
    async with session_scope() as s:
        if await flex_tags.tag_desligada(s, tag_id):
            resumo["motivo"] = "a tag foi desligada de novo antes de ligar"
            return
        linhas = await flex_tags.para_religar(s, tag_id)
        tag = (await s.get(ProdutoCadastro, tag_id)).nome if linhas else ""
        integracoes = await integracoes_permitidas(s, {x.integration_id for x in linhas})
    alvos = [x for x in linhas if x.integration_id in integracoes]
    resumo.update(alvos=len(alvos), total=len(alvos), restantes=len(alvos), ligados=0, ja_ligados=0)
    await _gravar_andamento(emergencia_id, resumo)
    clientes: dict[UUID, Any] = {}
    if escreve:
        for iid in sorted({x.integration_id for x in alvos}, key=str):
            await _cliente(integracoes[iid], clientes)
    shopee_escreve = flex_config.shopee_escrita()
    motivo = f"Ligado de novo no botão Flex (tag {tag})"
    feitos: list[tuple[UUID, str]] = []
    paralelo = asyncio.Semaphore(_EMERGENCIA_PARALELO)
    trava_andamento = asyncio.Lock()
    ultimo = [time.monotonic()]

    async def _um(x: FlexTagDesligou) -> None:
        async with paralelo:
            resumo["processados"] += 1
            if not escreve:
                resumo["simulados"] += 1
            elif x.plataforma == flex_envio.PLATAFORMA_SHOPEE and not shopee_escreve:
                resumo["shopee_so_leitura"] = resumo.get("shopee_so_leitura", 0) + 1
            elif (cli := clientes.get(x.integration_id)) is None:
                resumo["sem_cliente"] = resumo.get("sem_cliente", 0) + 1
            else:
                tipo = await _escrever(
                    cli,
                    integration_id=x.integration_id,
                    external_id=x.external_id,
                    plataforma=x.plataforma,
                    acao=_LIGAR_TAG,
                    modo=m,
                    por=por,
                    esperar_trava=_ESPERA_TRAVA_EMERGENCIA,
                    motivo=motivo,
                )
                if tipo == flex_api.OK:
                    resumo["ligados"] += 1
                    feitos.append((x.integration_id, x.external_id))
                elif tipo in ("ja_ligado", "mudou"):
                    resumo["ja_ligados"] += 1
                    feitos.append((x.integration_id, x.external_id))
                elif tipo == "ocupado":
                    resumo["ocupados"] += 1
                else:
                    resumo["falhas"] += 1
        if time.monotonic() - ultimo[0] >= _EMERGENCIA_PROGRESSO_S:
            async with trava_andamento:
                ultimo[0] = time.monotonic()
                resumo["restantes"] = len(alvos) - resumo["processados"] + resumo["ocupados"]
                await _gravar_andamento(emergencia_id, resumo)

    await asyncio.gather(*(_um(x) for x in alvos))
    resumo["restantes"] = len(alvos) - resumo["processados"] + resumo["ocupados"]
    async with session_scope() as s:
        for iid, ext in feitos:
            await s.execute(
                delete(FlexTagDesligou).where(
                    FlexTagDesligou.tag_id == tag_id,
                    FlexTagDesligou.integration_id == iid,
                    FlexTagDesligou.external_id == ext,
                )
            )
        s.add(
            _log(
                acao="tag_flex",
                modo=m,
                resultado="ok" if escreve else "simulado",
                motivo=(
                    f"botão Flex: tag {tag} ligada — {resumo['alvos']} anúncio(s) para ligar de "
                    f"novo, {resumo['ligados']} ligado(s), {resumo['ja_ligados']} já ligado(s), "
                    f"{resumo['falhas']} falha(s), {resumo['ocupados']} ocupado(s), "
                    f"{resumo['simulados']} simulado(s)"
                ),
                por=por,
            )
        )


async def emergencia(
    *, por: UUID | None, contas_escopo: Collection[UUID] | None = None
) -> dict:
    """A emergência inteira de uma vez (preparar + executar) — o que o job
    faz, sem a fila. A tela usa `preparar_emergencia` + o job."""
    prep = await preparar_emergencia(por=por, contas_escopo=contas_escopo)
    if prep.get("id") is None:
        return prep
    resumo = await executar_emergencia(int(prep["id"]))
    return {"id": prep["id"], **resumo}
