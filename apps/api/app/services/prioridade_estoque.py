"""Robô de prioridade de estoque — troca o SKU do pedido pra tag prioritária.

Eduardo (2026-08-27), Tabela de Preços → Produtos, coluna Prioridade:
"antes de validar margem, sistema verifica na tabela prioridades estoque do
produto em outro tag, por exemplo dg53.ci, e dg053.sp, a venda saiu para .ci
[...] mas a prioridade para aquele produto esta .sp ja troca para esse
estoque" / "a tag que eu colocar la, o sku com a tag, ja deve trocar, porque
a prioridade e ele".

Regra ABSOLUTA: se o produto (base do SKU, ex. dg053) tem prioridade_estoque
na Tabela de Preços e o item do pedido saiu com OUTRA tag, troca — kit
inteiro (dg053.ci+a001.ci → dg053.sp+a001.sp). GUARDA: só troca se o SKU
alvo EXISTE ativo no Bling e o saldo VIRTUAL cobre a quantidade do item;
senão não mexe em NADA (o fluxo sem_estoque existente segue decidindo).
M-293 (02/12/2026, pedido do dono: "deve enviar primeiro o produto da tag
prioridade"): a prioridade passa a ser a DO PRODUTO, escolhida no Estoque
(`produto_regras.prioridade_estoque`, pelo número sem a tag — services/
produto_prioridade). A coluna da Tabela de Preços
(`pricing_products.prioridade_estoque`) não vale mais, nem de reserva: fica
parada no banco. `.us` (usado) e `.cd` (CD) nunca: não são prioridade e o
item ou kit nesses lotes não é trocado por ela (`_decidir_pedido`; o Flex tem
regra própria). Desmarcou no produto: a rodada seguinte já não troca; o que
já foi trocado fica.

Onde roda (sempre ANTES do check de estoque / emissão de NF):
  - sweep próprio (cron do worker, ~10min) — pega o pedido logo que cai;
  - nf_auto_enfileirar (sweep automático de NF);
  - botão manual "Enfileirar" do Painel Faturamento (routers/nf.py).

Só pedidos "Em aberto" (situacao 6) são tocados — quem já anda pela esteira
de NF nunca é alterado. O PUT do Bling revalida a venda inteira (caso
291676: erro 67); QUALQUER falha no PUT = loga e pula, sem efeito local.
KITS (Eduardo, 14/09: "continua tirando estoque do saldo de ra ao invés
de tirar do f105 de sp"): o Bling aceita a troca do item, mas na baixa da NF
continua descontando a composição ANTIGA do kit — comprovado no extrato de
estoque (dia 13: 18 trocas de kit dg053 → 30 baixas em dg053.ci e 6 em .sp);
produto simples ele baixa certo. Então, pra kit, o robô compensa na hora da
troca com POST /estoques (mesmo mecanismo da correção de estoque das
Devoluções): ENTRADA em cada componente antigo e SAÍDA em cada componente
novo — ver services/prioridade_estoque_movimentos.py (registro em
transação própria, retry, estorno em cancelamento, aviso Threema). Produto
simples: nenhum movimento.
DESDE 17/09 existe o modo `prioridade_substitui_item` (config): em vez de
EDITAR o item, o PUT SUBSTITUI (item novo, sem `id`) — aí o Bling refaz a
composição, baixa o kit certo e a compensação é desligada; quem confere é
services/prioridade_estoque_conferencia.py, que lê o extrato depois da
etiqueta e só compensa se o Bling tiver baixado o kit velho.
PEDIDO NUM ESTOQUE SÓ (Vinicius, 23/09/2026 — pedido 298787 caiu com
dg054.ci+a001.ci e dg052.sp+a001.sp): antes de decidir item por item, o robô
olha o pedido inteiro e põe TODOS os itens no mesmo estoque, desde que esse
estoque tenha tudo. "Quando sp ou ci tem tudo ganha quem tiver na prioridade,
se nenhum item tem prioridade cadastrada ganha quem tem mais estoque";
"quando nenhum estoque tem tudo deixa como está" (= a regra de sempre, item a
item). Ver `_plano_estoque_unico`. Liga/desliga por
PRIORIDADE_PEDIDO_ESTOQUE_UNICO (ligado por padrão).
PEDIDO FLEX (projeto Flex, 02/10/2026 — procedimento-flex.md e
relatorios/Flex_analise_02-10-2026.md, críticas C1 e "problema 2"): o pedido
que sai pelo Flex (ML Envios Flex / Shopee Entrega Direta, registrado em
`flex_pedido` pelo shipment check ou marcado `envio_flex` na Logística) sai
FISICAMENTE de São Bernardo. Por isso a regra dele é OBRIGATÓRIA e vem antes
de todas: cada item vai para o lote .sp da mesma base (`sku_alvo(..., "sp")`),
sem olhar o mapa de prioridades, a trava anti-volta nem o pedido num estoque
só. Se o .sp não cobre (saldo virtual do Bling na hora, mesma régua de
`_lote_com_saldo`), o robô NÃO leva o pedido para outro lote: grava o
`flex_pedido.alerta`, a trilha em `flex_log` e um aviso no sino dos admins —
a decisão (separar em SP, transferir peça, cancelar) é de uma pessoa. Ver
`_decidir_flex`. Liga/desliga por FLEX_PEDIDO_NO_SP (ligado por padrão).
SÓ O PEDIDO FLEX QUE SAI DO LOCAL (Vinicius, 12/11/2026): as contas do ML
com Flex saem de Piracicaba — o pedido Flex delas não vai para o .sp. Só o de
conta liberada cuja saída do Flex é na cidade do local
(`flex_local.contas_do_local`); o de outra cidade, ou de conta que não se
sabe (só a Logística marcou), segue como pedido normal.
Revisão de 02/10/2026: (1) os pedidos Flex da rodada vêm ANTES de todos os
normais — um normal mais antigo com prioridade .sp não leva a última peça de
São Bernardo; (2) o .sp que um pedido Flex sem peça precisa fica segurado
para os normais (`_reserva_flex`); (3) pedido ML/Shopee recém-chegado sem o
tipo de envio lido espera (`_esperando_tipo_envio`, até
`flex_espera_envio_min`) — sem isso a NF automática o pegava como normal;
(4) pedido Flex reconhecido depois de entrar na fila da NF não é trocado
(aviso para uma pessoa).
Toda troca vira linha no margem_audit (acao='sku',
origem='prioridade_estoque', mudado_por=None = robô) E linha datada nas
Observações do pedido no Bling ("dd/mm - SKU trocado pela prioridade de
estoque: antigo -> novo", via compose_observacoes — pedido do Eduardo
28/08), no MESMO PUT da troca de item. Idempotente: item já
na tag prioritária é ignorado; espelho local perdido num crash pós-PUT se
auto-corrige no próximo sync do Bling. Commit fica com o caller (mesmo
contrato do record_margem_audit) — o sweep próprio comita via session_scope.
M-295 (02/12/2026): a troca feita PELA PRIORIDADE do número (não a do Flex,
nem a do pedido num estoque só para outro estoque, nem a do lote irmão com
saldo) também vira linha em `pedido_alteracoes`, a lista ALTERAÇÕES do painel
do pedido ("Prioridade .sp: dg010.pi → dg010.sp · Trocado pelo sistema",
usuário "Sistema"), uma por item trocado e só depois do PUT que deu certo —
ver `tag_da_prioridade` e `_registrar_alteracao`.
M-360 (03/12/2026): as regras por dia e horário do produto. Com
PRIORIDADE_REGRAS_MODO em "observar", nada é trocado por elas: a rodada de 2 minutos
anota o que viu (`_anotar`) e, depois das trocas gravadas,
services/prioridade_regras_robo registra onde as regras deixariam cada item.
M-367 (03/12/2026): em "ativo", o pedido que entrou a partir de
PRIORIDADE_REGRAS_DESDE e tem produto com 2º ou específica troca pela conta das
regras (`prioridade_regras_robo.da_volta`) no lugar da `_decidir_pedido`; o Flex, a
trava de vai e vem, o PUT e o que se grava depois dele são os mesmos. Nasce desligado.
M-706 (10/12/2026, pedido do dono: "A Prioridade, o Flex, os anúncios e a trava da nota passam a
usar o Estoque do DaVinci, todos juntos"), pela chave "Estoque de venda" (services/saldo_lojas_erp,
M-705; a mesma do Flex do anúncio e da trava da NF, que viram no mesmo instante):
  * Desligado: tudo como antes, letra por letra (nenhuma leitura do Estoque);
  * Ligado: o ponto único de leitura (`_buscar`) lê o Disponível do Estoque (Físico − Reservado; kit
    = a peça mais curta), UMA leitura por volta (`ler_saldos`), e não o Bling. O Reservado já
    conta o próprio pedido (a régua de sempre: o código atual cobre com 0 ou mais; o destino com a
    quantidade). A peça dada a um pedido fica descontada até o fim da volta e nada é relido depois
    do PUT (o Estoque refaz a reserva em 60 s). Como o anúncio vende a soma dos armazéns, o item
    sem peça procura os outros armazéns do número mesmo com "redirecionar" desligado (prioridade,
    próprio, depois os outros, na ordem dos irmãos); .cd e .dv como antes. Destino = Disponível
    que cobre, código ativo no Estoque E com produto ativo no Bling (`products.bling_product_id`,
    situação A; o PUT precisa dele) — sem os GETs no Bling. O que não troca e por quê vai para
    ALTERAÇÕES (`_avisar_no_pedido`): "o armazém .sp tem peça, mas ainda não recebe pedidos", "a
    peça está só no .cd, que não recebe este pedido" e, com o PUT recusado por saldo (erro 67),
    "recusado: saldo insuficiente em dg054.sp" (o pedido não é tentado de novo). O pedido Flex vai
    inteiro para o armazém Flex da conta (coluna Flex de Cadastros › Contas, M-373) ou não vai.
    Leitura incompleta (a trava do M-705) ou código do item sem registro no Estoque = "não sei":
    não troca (o pedido fica adiado, como a consulta que falha) e não fura a trava de 60 min;
  * Observar: tudo como em Desligado e, antes, a mesma volta pela regra nova só anota em
    ALTERAÇÕES ("Observar · Prioridade .sp: trocaria dg054.ci → dg054.sp · nada foi trocado"): nada
    vai ao Bling e nada mais se grava (`_observar_pelo_estoque`).
As trocas aceitas da volta saem no resumo (`trocas_estoque`; `descontos_das_trocas` dá o que cada
código ganha e perde) para a conferência de estoque da NF descontar antes de o Estoque refazer a
reserva (M-708).
"""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import structlog
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AlertSeverity,
    AlertType,
    BlingOrder,
    FlexLog,
    FlexPedido,
    Logistica,
    MargemAudit,
    NfFaturamento,
    Product,
    ProdutoRegra,
    StoreInfo,
)
from app.models.alert import ESCOPO_ADM
from app.models.pedido_situacao import TIPO_PRODUTO_TROCADO, PedidoAlteracao
from app.services import (
    estoque_familia,
    flex_config,
    flex_envio,
    flex_local,
    flex_pedido_tag,
    nf_emissao_gerar,
    saldo_lojas_erp,
    store_info_flex,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.alerts import emit_alert
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.margem_audit import record_margem_audit
from app.services.marketplaces.bling import BlingCloudflareError
from app.services.prioridade_estoque_movimentos import compensar_estoque_kits, pecas_que_mudam
from app.services.sku_tags import SUFFIX_TAGS

logger = structlog.get_logger()

# Advisory lock do sweep próprio (namespace SYNC compartilhado).
_SWEEP_LOCK_KEY = 0x7072696F  # ascii "prio"

# Só o "Em aberto" nativo do Bling — é onde o pedido cai ao ser importado.
_SITUACAO_EM_ABERTO = "6"
# Janela do sweep: pedido sai daqui quando muda de situação; 7 dias cobre
# qualquer atraso de fila sem varrer histórico infinito.
_JANELA_DIAS = 7


# Vai-e-volta (auditoria de 28/09/2026: 2.517 trocas em 7 dias, ~92% desfeitas
# minutos depois; o 298543 trocou 486 vezes num dia). Três travas:
#   1. o lote ATUAL do item cobre com saldo virtual >= 0 — o Bling já desconta a
#      reserva do próprio pedido, então 0 é "só tem a peça deste pedido", não
#      "vazio" (mesma regra do `_cobertura`);
#   2. consulta ao Bling que FALHA (429 da madrugada, timeout) é "não sei", não
#      "sem peça": o pedido fica como está nesta rodada;
#   3. o robô não desfaz, dentro de `_JANELA_ANTI_VOLTA`, uma troca que ele
#      mesmo fez — rede de segurança para qualquer causa que sobrar.
_JANELA_ANTI_VOLTA = timedelta(minutes=60)
# Marca, no cache da rodada, a consulta que falhou (não repete o GET nesta
# rodada — em 429 isso só pioraria). Comparado por identidade.
_FALHOU: dict = {"__consulta_falhou__": True}


# O mapa vazio de quando a leitura falhou, para o modo "ativo" não o tomar por "ninguém preencheu".
# Comparado por identidade.
_MAPA_NAO_LIDO: dict[str, str] = {}


class _ConsultaFalhouError(Exception):
    """O Bling não respondeu sobre um SKU — decisão fica para a próxima rodada."""


# M-360: o que a rodada de 2 minutos viu, na ordem, para a conta das regras por dia e horário.
# None = ninguém observando (a chave desligada, a NF automática e o Enfileirar).
_RODADA: ContextVar[list[tuple] | None] = ContextVar("prioridade_estoque_rodada", default=None)
# Quanto a conta das regras pode levar depois das trocas gravadas.
_OBSERVAR_S = 20

# M-706: a leitura do Estoque de venda da volta (`_Estoque`). None = Desligado: tudo lê o Bling,
# como antes. Fixada por `_lendo_do_estoque`.
_ESTOQUE: ContextVar[_Estoque | None] = ContextVar("prioridade_estoque_estoque", default=None)
# M-706, Observar: a volta pela regra nova que só anota em ALTERAÇÕES (sem PUT nem gravação).
_SIMULANDO: ContextVar[bool] = ContextVar("prioridade_estoque_simulando", default=False)


def _anotar(tipo: str, *dados: object) -> None:
    """Só guarda numa lista (o dict em cópia: o saldo do cache é descontado depois). Quem faz conta
    é services/prioridade_regras_robo, com as trocas já gravadas."""
    rodada = _RODADA.get()
    if rodada is not None:
        rodada.append((tipo, *(dict(d) if isinstance(d, dict) else d for d in dados)))


def _chave(sku: str) -> str:
    """Chave do cache da rodada: sem caixa e sem espaço nas pontas — 'DG057.ci'
    e 'dg057.ci' são o mesmo produto e não podem ter dois saldos."""
    return (sku or "").strip().lower()


async def _buscar(client, cache: dict, sku: str) -> dict | None:
    """Produto do Bling pelo SKU, com cache da rodada. None = não existe;
    `_ConsultaFalhouError` = não deu para saber.

    M-706: com o Estoque de venda em Ligado (ou na volta que só anota, em Observar), o produto sai
    da leitura do Estoque da volta (`_Estoque.produto`), sem consulta ao Bling."""
    chave = _chave(sku)
    if chave not in cache:
        estoque = _ESTOQUE.get()
        try:
            if estoque is not None:
                cache[chave] = estoque.produto(sku)
            else:
                cache[chave] = await client.find_active_product_by_sku(sku, estrito=True)
        except Exception as exc:  # noqa: BLE001 — 429/timeout/5xx
            cache[chave] = _FALHOU
            if estoque is not None:
                if estoque.completa:  # a leitura incompleta já foi para o log uma vez
                    logger.info("prioridade_estoque_sem_registro_no_estoque", sku=sku)
            else:
                logger.info("prioridade_estoque_consulta_falhou", sku=sku, erro=str(exc)[:200])
        else:
            if estoque is not None:
                _anotar("saldo", chave, estoque.para_o_registro(chave, cache[chave]))
            else:
                _anotar("saldo", chave, cache[chave])
    prod = cache[chave]
    if prod is _FALHOU:
        raise _ConsultaFalhouError(sku)
    return prod


def _esquecer(cache: dict, skus: list[str]) -> None:
    """Depois de uma troca feita no Bling: tira do cache os SKUs envolvidos e
    todo kit que usa alguma das mesmas peças. O Bling já moveu a reserva, então
    o próximo pedido da rodada consulta o saldo REAL — em vez de um número que
    não sabe que o pedido saiu de um lote (os outros pedidos daquele lote
    fugiriam juntos) ou que a peça (o fone a001) foi usada por outro kit.

    M-706: com o Estoque, nada é relido (o Estoque só refaz a reserva em 60 s): os mesmos
    códigos são refeitos pelo que a volta já deu (`_Estoque.atualizar`)."""
    estoque = _ESTOQUE.get()
    if estoque is not None:
        estoque.atualizar(cache, skus)
        return
    chaves = {_chave(s) for s in skus}
    pecas = {p.strip() for c in chaves for p in c.split("+") if p.strip()}
    for chave in list(cache):
        if not isinstance(chave, str) or chave.startswith("prod:"):
            continue  # ids da compensação (prioridade_estoque_movimentos)
        if chave in chaves or pecas & {p.strip() for p in chave.split("+")}:
            del cache[chave]


def _tag_de(pedaco: str) -> str | None:
    """Sufixo de estoque de UM pedaço do SKU (dg053.ci → ci), ou None.

    Mesma regra do classify_sku_tag: último segmento após '.' precisa estar
    em SUFFIX_TAGS — números (b009.8.12.20.24 = tamanhos, uaf001m1.110 =
    voltagem) não casam e ficam de fora.
    """
    if "." in pedaco:
        tail = pedaco.rsplit(".", 1)[1].strip().lower()
        if tail in SUFFIX_TAGS:
            return tail
    return None


def _base_de(pedaco: str) -> str:
    """Pedaço sem o sufixo de tag, lowercase (dg053.CI → dg053)."""
    p = pedaco.strip().lower()
    tag = estoque_familia.lote_do_pedido(p)
    return p[: -(len(tag) + 1)] if tag else p


def analisa_codigo(codigo: str | None, lote=_tag_de) -> tuple[str, str] | None:
    """(base_para_lookup, tag_atual) do SKU do item, ou None se não dá pra
    trocar: sem sufixo de tag, kit com tags misturadas (conservador) ou
    SKU fake."""
    low = (codigo or "").strip().lower()
    if not low or low.startswith("fake."):
        return None
    pedacos = [p.strip() for p in low.split("+") if p.strip()]
    tags = {t for t in (lote(p) for p in pedacos) if t}
    if len(tags) != 1:
        return None
    tag = next(iter(tags))
    base = next(_base_de(p) for p in pedacos if lote(p))
    return base, tag


def onde_ficou(codigo: str | None) -> tuple[str, str] | None:
    """`analisa_codigo` que também lê o .dv, para onde a prioridade pode ter levado o item (M-463).
    Só para dizer onde ele está: o que já está no .dv o robô não tira de lá."""
    return analisa_codigo(codigo) or analisa_codigo(codigo, estoque_familia.lote_do_pedido)


def sku_alvo(codigo: str, tag_atual: str, prioridade: str) -> str:
    """Troca `.{tag_atual}` por `.{prioridade}` em TODOS os pedaços que têm a
    tag, preservando o resto do texto (dg053.ci+a001.ci → dg053.sp+a001.sp;
    pedaço sem tag fica como está)."""
    out: list[str] = []
    for p in codigo.split("+"):
        raw = p.strip()
        if _tag_de(raw) == tag_atual:
            out.append(raw[: -len(tag_atual)] + prioridade)
        else:
            out.append(raw)
    return "+".join(out)


async def _lote_com_saldo(
    client,
    cache: dict,
    *,
    codigo: str,
    tag_atual: str,
    prioridade: str | None,
    qtd: int,
    redirecionar: bool,
    existentes: set[str] | None = None,
    reserva: dict[str, int] | None = None,
) -> tuple[str | None, dict | None]:
    """De qual lote a peça vai sair, de verdade.

    Ordem de preferência, e é a regra que o Eduardo descreveu: primeiro o lote da
    prioridade; se lá não tiver peça, o próprio lote do anúncio; e só então os
    lotes irmãos. Devolve o SKU escolhido e o produto do Bling, ou (None, None)
    se nenhum lote cobre a quantidade.

    O terceiro passo só existe quando a soma por família está ligada para esta
    linha: o anúncio promete o total de todos os lotes, então a venda precisa
    saber sair de qualquer um deles. Sem isso, um anúncio que mostra 36 peças com
    o lote dele em zero derruba o saldo para negativo — foi o que aconteceu com o
    dg057.ci.

    O lote ATUAL cobre com saldo >= 0 (o virtual já desconta a reserva deste
    pedido); lote para onde o item MUDA precisa de saldo >= quantidade. Se a
    consulta de um lote que vem antes na ordem falhar, levanta
    `_ConsultaFalhouError` — sem saber se a prioridade tem peça, não troca nada.

    `reserva`: peças do .sp seguradas para pedidos Flex sem peça (ver
    `_reserva_flex`) — o lote para onde o item MUDA precisa cobrir a
    quantidade E o que está segurado. O lote atual não muda de régua.
    """
    atual = (codigo or "").strip().lower()

    def _existe(sku: str) -> bool:
        # Irmão sem produto ativo no DaVinci não vale a consulta ao Bling (com a
        # soma para todas as linhas, eram até 4 consultas por item a lotes que
        # não existem). O lote ATUAL e o da PRIORIDADE são sempre consultados.
        return existentes is None or _chave(sku) in existentes

    candidatos: list[str] = []
    if prioridade and prioridade != tag_atual:
        candidatos.append(sku_alvo(codigo, tag_atual, prioridade))
    candidatos.append(atual)
    if redirecionar:
        for irmao in estoque_familia.irmaos(codigo):
            if irmao not in candidatos and _existe(irmao):
                candidatos.append(irmao)

    for alvo in candidatos:
        prod = await _buscar(client, cache, alvo)
        if not prod or not prod.get("id"):
            continue
        if (prod.get("sku") or "").strip().lower() != alvo.strip().lower():
            continue
        saldo = prod.get("stock")
        minimo = 0 if alvo.strip().lower() == atual else qtd + _reservado(alvo, reserva)
        if saldo is None or float(saldo) < minimo:
            continue
        return alvo, prod
    return None, None


async def _produto_exato(client, cache: dict, sku: str) -> dict | None:
    """Produto ativo do Bling com EXATAMENTE este SKU (sem ligar pra caixa),
    usando o cache do tick. None se não existe ou se a busca devolveu outro;
    `_ConsultaFalhouError` se o Bling não respondeu."""
    prod = await _buscar(client, cache, sku)
    if not prod or not prod.get("id"):
        return None
    if (prod.get("sku") or "").strip().lower() != sku.strip().lower():
        return None
    return prod


def _saldo(prod: dict | None) -> float | None:
    if not prod or prod.get("stock") is None:
        return None
    return float(prod["stock"])


async def _cobertura(
    client, cache: dict, itens: list[tuple], estoque: str, reserva: dict[str, int] | None = None
) -> dict | None:
    """O estoque `estoque` consegue atender o pedido INTEIRO? Devolve o plano
    (trocas, quanto estoque tem, o que consome) ou None se falta alguma coisa.

    O saldo virtual do Bling já desconta a reserva dos pedidos em aberto —
    inclusive a DESTE pedido (routers/nf.py::_pedidos_sem_estoque: "0 ainda é
    atendível"). Então:
      * item que já está nesse estoque precisa de saldo >= 0;
      * item que muda pra esse estoque precisa de saldo >= quantidade.
    Dois kits que mudam juntos e usam a mesma peça (o fone a001.sp) somam:
    o Bling mostra o kit pelo componente mais escasso, então 1 fone aparece
    como 1 em cada kit — a peça é conferida pela soma.
    `reserva`: peças do .sp seguradas para pedidos Flex sem peça (só para o
    item que MUDA de estoque — ver `_reserva_flex`).
    """
    total = 0.0
    demanda: dict[str, int] = {}
    alvos: dict[str, str] = {}
    for cod, _base, tag, qtd in itens:
        if tag == estoque:
            saldo = _saldo(await _produto_exato(client, cache, cod))
            if saldo is None or saldo < 0:
                return None
            total += saldo + qtd
            continue
        alvo = sku_alvo(cod, tag, estoque)
        alvos[cod] = alvo
        demanda[alvo] = demanda.get(alvo, 0) + qtd

    trocas: list[dict] = []
    consumo: dict[str, float] = {}
    produtos: dict[str, dict] = {}
    for alvo, qtd in demanda.items():
        prod = await _produto_exato(client, cache, alvo)
        saldo = _saldo(prod)
        if saldo is None or saldo < qtd + _reservado(alvo, reserva):
            return None
        total += saldo
        produtos[alvo] = prod
        consumo[alvo] = qtd

    pecas: Counter = Counter()
    fontes: dict[str, set[str]] = {}
    qtd_de = {cod: qtd for cod, _b, _t, qtd in itens}
    for cod, alvo in alvos.items():
        _saem, entram = pecas_que_mudam(cod, alvo)
        for peca, mult in entram.items():
            pecas[peca] += qtd_de[cod] * mult
            fontes.setdefault(peca, set()).add(alvo.strip().lower())
    for peca, qtd in pecas.items():
        if len(fontes[peca]) < 2:
            continue  # peça de um kit só: o saldo do kit já cobre
        saldo = _saldo(await _produto_exato(client, cache, peca))
        if saldo is None or saldo < qtd + _reservado(peca, reserva):
            return None
        consumo[peca] = qtd

    for cod, alvo in alvos.items():
        prod = produtos[alvo]
        trocas.append(
            {
                "antigo": cod,
                "alvo": alvo,
                "alvo_id": int(prod["id"]),
                "alvo_nome": prod.get("name"),
                "qtd": qtd_de[cod],
                "estoque_unico": estoque,
            }
        )
    return {"estoque": estoque, "total": total, "trocas": trocas, "consumo": consumo}


async def _plano_estoque_unico(
    client,
    cache: dict,
    *,
    qtd_por_codigo: dict[str, int],
    mapa: dict[str, str],
    redireciona,
    existentes: set[str] | None = None,
    reserva: dict[str, int] | None = None,
) -> dict | None:
    """Põe o pedido INTEIRO num estoque só (Vinicius, 23/09/2026).

    Vale para pedido com 2 ou mais itens em estoque de venda (ci/pi/ra/sa/sp).
    Usado (.us), CD (.cd), item sem estoque no SKU e kit misturado ficam de fora
    e seguem a regra item a item. Escolha, entre os estoques que têm TUDO:
      1. o da prioridade cadastrada (o que mais itens do pedido apontam);
      2. se o pedido já está todo num estoque que tem tudo, fica nele — sem
         isso, duas prioridades diferentes dividiriam um pedido inteiro;
      3. o que tem mais estoque dos produtos do pedido;
      4. o que pede menos trocas; por fim a ordem alfabética (só pra ser fixo).
    Estoques considerados: os que já estão no pedido + os das prioridades (+ os
    irmãos, quando a soma por família redireciona todos os itens).

    Devolve None quando não há o que decidir (a regra item a item segue);
    {"estoque": X, ...} com o plano (lista de trocas, que pode ser vazia =
    "já está certo"); ou {"sem_estoque": True, ...} quando nenhum estoque tem
    tudo — o caller cai na regra item a item, que é "deixa como está".
    """
    itens: list[tuple[str, str, str, int]] = []
    for cod, qtd in qtd_por_codigo.items():
        info = analisa_codigo(cod)
        if not info:
            continue
        base, tag = info
        if tag not in estoque_familia.LOTES_DE_VENDA:
            continue
        itens.append((cod, base, tag, int(qtd)))
    if len(itens) < 2:
        return None

    prios = {cod: mapa.get(base) for cod, base, _t, _q in itens}
    # M-463: o item com peça no .dv vai para lá sozinho (a regra item a item) e o resto fica num
    # estoque só; sem peça no .dv, é como se o produto não tivesse prioridade.
    for item in [i for i in itens if prios[i[0]] == "dv"]:
        if await _cobertura(client, cache, [item], "dv", reserva):
            itens.remove(item)
        prios[item[0]] = None
    if len(itens) < 2:
        return None
    if any(p and p not in estoque_familia.LOTES_DE_VENDA for p in prios.values()):
        # Prioridade em CD/usado: fora do que esta regra sabe decidir.
        return None
    presentes = {tag for _c, _b, tag, _q in itens}
    votos = Counter(p for p in prios.values() if p)
    irmaos: set[str] = set()
    if all(redireciona(cod) for cod, _b, _t, _q in itens):
        # Só os lotes em que TODOS os itens existem como produto ativo — os
        # outros nunca cobririam o pedido e custariam consultas ao Bling.
        irmaos = {
            lote
            for lote in estoque_familia.LOTES_DE_VENDA
            if existentes is None
            or all(
                tag == lote or _chave(sku_alvo(cod, tag, lote)) in existentes
                for cod, _b, tag, _q in itens
            )
        }
    candidatos = presentes | set(votos) | irmaos
    if len(candidatos) < 2:
        return None  # tudo num estoque, sem prioridade apontando pra outro
    atual = next(iter(presentes)) if len(presentes) == 1 else None

    avaliado: dict[str, dict | None] = {}

    async def cobre(estoque: str) -> dict | None:
        if estoque not in avaliado:
            avaliado[estoque] = await _cobertura(client, cache, itens, estoque, reserva)
        return avaliado[estoque]

    def melhor(opcoes: list[dict]) -> dict:
        for o in opcoes:
            if o["estoque"] == atual:
                return o
        # `opcoes` vem em ordem alfabética; max devolve o primeiro empate.
        return max(opcoes, key=lambda o: (o["total"], -len(o["trocas"])))

    escolha: dict | None = None
    motivo = ""
    for n in sorted(set(votos.values()), reverse=True):
        grupo = sorted(e for e, v in votos.items() if v == n)
        viaveis = [c for e in grupo if (c := await cobre(e))]
        if viaveis:
            escolha, motivo = melhor(viaveis), "prioridade"
            break
    if escolha is None and atual is not None and (c := await cobre(atual)):
        escolha, motivo = c, "ja_estava"
    if escolha is None:
        resto = sorted(candidatos - set(votos) - ({atual} if atual else set()))
        viaveis = [c for e in resto if (c := await cobre(e))]
        if viaveis:
            escolha, motivo = melhor(viaveis), "mais_estoque"
    if escolha is None:
        return {
            "sem_estoque": True,
            "misturado": len(presentes) > 1,
            "estoques": sorted(candidatos),
        }
    # Necessária = o lote em que O ITEM está não atende (sair é obrigação);
    # opcional = atende e a troca é só preferência. Item por item, como na regra
    # item a item — pedido misturado não tem "estoque atual" único. Só troca
    # opcional pode ser segurada pela trava anti-volta.
    for t in escolha["trocas"]:
        t["necessaria"] = await _lote_atual_nao_cobre(client, cache, t["antigo"])
    return {
        **escolha,
        "motivo": motivo,
        "itens": {cod for cod, _b, _t, _q in itens},
        "misturado": len(presentes) > 1,
    }


async def _mapa_prioridades(session: AsyncSession) -> dict[str, str]:
    """base do SKU (o número sem a tag, minúsculo: dg053) → tag prioritária ("sp").

    M-293 (02/12/2026): lida da prioridade DO PRODUTO, escolhida no Estoque
    (`produto_regras.prioridade_estoque`, pela chave `sku_base`; só as
    preenchidas e sem kit — chave com "+" nunca entra). Uma consulta por
    rodada: marcou no produto, a rodada seguinte (a cada 2 min) já troca;
    desmarcou (NULL), não troca mais. A coluna antiga da Tabela de Preços
    (`pricing_products.prioridade_estoque`) NÃO é lida, nem de reserva.
    Conflito não existe mais (uma linha por número). `.us` e `.cd` nunca são
    prioridade: o banco só aceita ci/dv/pi/ra/sa/sp (CHECK da 0569; o .dv é da
    M-463) e o filtro por LOTES_DE_PRIORIDADE abaixo segura qualquer outra coisa.

    Revisão da M-293 (02/12/2026): a leitura vai num SAVEPOINT. Se o banco
    recusar (a coluna da 0551 ainda não existe — migração que falhou calada
    no deploy), volta só o savepoint, fica o erro no log e o mapa sai vazio
    (nenhuma troca pela prioridade, como sem nada marcado). Sem isso, a falha
    abortava a transação de quem chamou: nos ganchos do enfileirar (NF
    automática e botão Enfileirar) o check de estoque e a planilha logo
    depois também caíam, parando a NF.
    """
    consulta = select(ProdutoRegra.sku_base, ProdutoRegra.prioridade_estoque).where(
        ProdutoRegra.prioridade_estoque.is_not(None),
        func.strpos(ProdutoRegra.sku_base, "+") == 0,
    )
    # O que o chamador deixou pendente vai ao banco FORA do savepoint: erro
    # dessa gravação segue para ele como antes (não vira "mapa vazio").
    await session.flush()
    try:
        async with session.begin_nested():
            rows = (await session.execute(consulta)).all()
    except DBAPIError as exc:
        logger.error("prioridade_estoque_mapa_falhou", erro=str(exc)[:300])
        return _MAPA_NAO_LIDO
    mapa: dict[str, str] = {}
    for base, prio in rows:
        chave = (base or "").strip().lower()
        tag = (prio or "").strip().lower()
        if chave and "+" not in chave and tag in estoque_familia.LOTES_DE_PRIORIDADE:
            mapa[chave] = tag
    return mapa


async def _desfaz_troca_recente(session: AsyncSession, numero: str, trocas: list[dict]) -> bool:
    """Alguma destas trocas desfaz uma que o próprio robô fez neste pedido há
    menos de `_JANELA_ANTI_VOLTA`? (ci→sp agora depois de sp→ci há 10 min).
    M-367: a troca pelas regras, que têm mais de duas tags, também não volta
    passando por outra (sp→ci, ci→ra e agora ra→sp)."""
    desde = datetime.now(UTC) - _JANELA_ANTI_VOLTA
    feitas = (
        await session.execute(
            select(MargemAudit.valor_antigo, MargemAudit.valor_novo).where(
                MargemAudit.pedido_bling == str(numero),
                MargemAudit.origem == "prioridade_estoque",
                MargemAudit.acao == "sku",
                MargemAudit.created_at >= desde,
            )
        )
    ).all()
    recentes = {
        ((antigo or "").strip().lower(), (novo or "").strip().lower()) for antigo, novo in feitas
    }
    deixados = {antigo for antigo, _novo in recentes}
    return any(
        (t["alvo"].strip().lower(), t["antigo"].strip().lower()) in recentes
        or ("regra" in t and t["alvo"].strip().lower() in deixados)
        for t in trocas
    )


def aplicar_trocas_nos_itens(
    itens: list[dict], trocas: list[dict], *, substituir: bool
) -> tuple[list[dict], list[dict]]:
    """Monta a lista de `itens` do PUT e diz quais trocas casaram.

    `substituir=False` (jeito antigo): EDITA o item no lugar, mantendo o `id`.
    O Bling trata isso como "mesmo item" e continua com a composição que
    fotografou quando o pedido entrou — por isso baixa o kit VELHO e o robô
    precisa compensar por fora (e sobra reserva órfã no componente novo).

    `substituir=True`: tira o item antigo e põe um item NOVO, sem `id` — o
    Bling refaz a composição, reserva e baixa o kit certo sozinho. É a
    correção de raiz; a compensação fica desligada e o conferente vigia.

    Copia rasa por item: nunca muda o dict que veio do Bling.
    """
    por_codigo = {t["antigo"].strip().lower(): t for t in trocas}
    novos: list[dict] = []
    aplicadas: list[dict] = []
    for bi in itens:
        t = por_codigo.get((bi.get("codigo") or "").strip().lower())
        if t is None:
            novos.append(bi)
            continue
        item = {k: v for k, v in bi.items() if not (substituir and k == "id")}
        item["codigo"] = t["alvo"]
        item["produto"] = {"id": t["alvo_id"]}
        if t.get("alvo_nome"):
            item["descricao"] = t["alvo_nome"]
        novos.append(item)
        if t not in aplicadas:
            aplicadas.append(t)
    return novos, aplicadas


def _redireciona(cod: str) -> bool:
    """Com a soma por família ligada nesta linha, o robô também pode
    redirecionar a venda para um lote irmão — inclusive quando o item JÁ está
    no lote da prioridade, mas esse lote não tem a peça.

    M-706 item 2: com o Estoque de venda (o anúncio vende a soma dos armazéns), todo item num
    lote de venda procura os outros armazéns do número, mesmo com "redirecionar" desligado."""
    if _ESTOQUE.get() is not None:
        info = analisa_codigo(cod)
        return info is not None and info[1] in estoque_familia.LOTES_DE_VENDA
    return bool(get_settings().estoque_familia_redireciona) and estoque_familia.familia_ligada(cod)


async def _lote_atual_nao_cobre(client, cache: dict, cod: str) -> bool:
    """O lote em que o item ESTÁ não atende (saldo virtual < 0 ou produto
    sumido)? Então sair dele é necessário, não preferência. Sem resposta do
    Bling levanta `_ConsultaFalhouError` — o pedido fica para a próxima rodada."""
    prod = await _buscar(client, cache, cod)
    if not prod or not prod.get("id") or _chave(prod.get("sku") or "") != _chave(cod):
        return True
    saldo = _saldo(prod)
    return saldo is None or saldo < 0


def _falha_passageira(exc: Exception) -> bool:
    """429, 5xx, timeout, rede: pode dar certo daqui a pouco. (A recusa de
    validação do Bling — erro 67 — é definitiva e não entra aqui.)"""
    if isinstance(exc, (BlingCloudflareError, httpx.TransportError, httpx.TimeoutException)):
        return True
    return isinstance(exc, httpx.HTTPStatusError) and (
        exc.response.status_code == 429 or exc.response.status_code >= 500
    )


class _Descontos:
    """Saldo descontado do cache da rodada por troca PLANEJADA de um pedido;
    volta se o pedido acabar não sendo trocado (consulta falhou, anti-volta)."""

    def __init__(self) -> None:
        self._feitos: list[tuple[dict, float]] = []

    def descontar(self, prod: dict, qtd: float) -> None:
        prod["stock"] = float(prod["stock"]) - qtd
        self._feitos.append((prod, qtd))

    def devolver(self) -> None:
        for prod, qtd in self._feitos:
            prod["stock"] = float(prod["stock"]) + qtd
        self._feitos.clear()


async def _decidir_pedido(
    client,
    cache: dict,
    *,
    numero: str,
    qtd_por_codigo: dict[str, int],
    mapa: dict[str, str],
    estoque_unico: bool,
    summary: dict,
    descontos: _Descontos,
    existentes: set[str] | None = None,
    reserva: dict[str, int] | None = None,
) -> list[dict]:
    """Planeja as trocas de UM pedido (sem PUT). Pode levantar
    `_ConsultaFalhouError` — aí o caller devolve os descontos e adia o pedido.
    `reserva`: o .sp segurado para pedidos Flex sem peça (`_reserva_flex`).

    Pedido num estoque só: decide o pedido INTEIRO antes do item a item. Os
    itens que o plano cobre não passam pela regra item a item (senão duas
    prioridades diferentes voltariam a dividir o pedido)."""
    trocas: list[dict] = []
    decididos: set[str] = set()
    if estoque_unico:
        plano = await _plano_estoque_unico(
            client,
            cache,
            qtd_por_codigo=qtd_por_codigo,
            mapa=mapa,
            redireciona=_redireciona,
            existentes=existentes,
            reserva=reserva,
        )
        if plano and plano.get("estoque"):
            decididos = set(plano["itens"])
            summary["avaliados"] += len(decididos)
            for chave, qtd in plano["consumo"].items():
                prod = cache.get(_chave(chave))
                if prod and prod.get("stock") is not None:
                    descontos.descontar(prod, qtd)
            trocas.extend(plano["trocas"])
            if plano["trocas"]:
                summary["pedidos_estoque_unico"] = (
                    summary.get("pedidos_estoque_unico", 0) + 1
                )
                logger.info(
                    "prioridade_estoque_pedido_estoque_unico",
                    pedido=numero,
                    estoque=plano["estoque"],
                    motivo=plano["motivo"],
                    misturado=plano["misturado"],
                    trocas=[f"{t['antigo']} -> {t['alvo']}" for t in plano["trocas"]],
                )
            else:
                summary["ja_no_lote_certo"] = (
                    summary.get("ja_no_lote_certo", 0) + len(decididos)
                )
        elif plano and plano.get("sem_estoque") and plano.get("misturado"):
            summary["pedidos_sem_estoque_unico"] = (
                summary.get("pedidos_sem_estoque_unico", 0) + 1
            )
            logger.info(
                "prioridade_estoque_pedido_sem_estoque_unico",
                pedido=numero,
                estoques=plano["estoques"],
            )

    for cod, qtd in qtd_por_codigo.items():
        if cod in decididos:
            continue
        info = analisa_codigo(cod)
        if not info:
            continue
        base, tag_atual = info
        # M-293 (02/12/2026): item ou kit .us (usado) ou .cd (CD) não é trocado
        # pela prioridade — a002.us viraria o a002.sp NOVO. A trava fica aqui,
        # fora do `analisa_codigo` (o Flex usa ele para dizer "o lote .us não
        # tem .sp equivalente"). Com o .us, o redirecionamento também não vale
        # (`estoque_familia.familia_ligada` já recusa us/cd).
        prio = mapa.get(base) if tag_atual in estoque_familia.LOTES_DE_VENDA else None
        redirecionar = _redireciona(cod)
        if not redirecionar and (not prio or prio == tag_atual):
            continue
        summary["avaliados"] += 1
        alvo, prod = await _lote_com_saldo(
            client,
            cache,
            codigo=cod,
            tag_atual=tag_atual,
            prioridade=prio,
            qtd=qtd,
            redirecionar=redirecionar,
            existentes=existentes,
            reserva=reserva,
        )
        if alvo is None:
            summary["sem_saldo_alvo"] += 1
            logger.info(
                "prioridade_estoque_sem_saldo_alvo",
                pedido=numero,
                de=cod,
                prioridade=prio,
                qtd=qtd,
                redirecionar=redirecionar,
            )
            continue
        if alvo.strip().lower() == (cod or "").strip().lower():
            # Já está no lote que tem a peça: nada a fazer.
            summary["ja_no_lote_certo"] = summary.get("ja_no_lote_certo", 0) + 1
            continue
        if prio and alvo.strip().lower() != sku_alvo(
            cod, tag_atual, prio
        ).strip().lower():
            summary["redirecionados"] = summary.get("redirecionados", 0) + 1
            logger.info(
                "prioridade_estoque_redirecionado",
                pedido=numero,
                de=cod,
                para=alvo,
                prioridade=prio,
                motivo="lote da prioridade sem saldo",
            )
        descontos.descontar(prod, qtd)
        trocas.append(
            {
                "antigo": cod,
                "alvo": alvo,
                "alvo_id": int(prod["id"]),
                "alvo_nome": prod.get("name"),
                "qtd": qtd,
                "necessaria": await _lote_atual_nao_cobre(client, cache, cod),
            }
        )
    return trocas


# ---- Pedido Flex: sai SEMPRE do .sp ------------------------------------------

# O lote do Flex (era "sp" fixo) vem do local de saída editável na aba Flex
# (services/flex_local, Eduardo 08/10/2026) — lido no começo da rodada.
def _lote_flex() -> str:
    return flex_local.lote()


def _falta_na_fila_da_nf() -> str:
    return (
        "a planilha da NF já saiu com o lote antigo — troque o item para o "
        f".{_lote_flex()} à mão e refaça a NF"
    )


# Começo do aviso (`flex_pedido.alerta`) do pedido que virou Flex DEPOIS de
# entrar na fila da NF: a peça pode ter saído de São Bernardo com o lote
# antigo — quando ele sai, o acerto do estoque continua valendo. O outro aviso
# ("o .sp não cobre") quer dizer que a peça foi de outro estoque: nada a
# acertar (flex_motor.acerto_pendente, 23/11/2026).
ALERTA_FLEX_NA_FILA_DA_NF = "Pedido Flex reconhecido depois de entrar na fila da NF"


_ROTULO_PLATAFORMA = {
    flex_envio.PLATAFORMA_ML: "Mercado Livre",
    flex_envio.PLATAFORMA_SHOPEE: "Shopee",
}


def _reservado(sku: str, reserva: dict[str, int] | None) -> int:
    """Quanto do `sku` (lote de DESTINO) está segurado para pedidos Flex sem
    peça. Kit: a peça mais segurada (o saldo do kit já é o da mais escassa)."""
    if not reserva:
        return 0
    pecas = [p.strip() for p in (sku or "").lower().split("+") if p.strip()]
    return max((int(reserva.get(p, 0)) for p in pecas), default=0)


def _reserva_flex(qtd_por_codigo: dict[str, int], lote: str | None = None) -> Counter:
    """As peças do .sp que um pedido Flex SEM peça suficiente precisa (cada
    pedaço com lote de venda que ainda não está no .sp, pela quantidade).

    Ficam seguradas na rodada: o pedido normal não vai para o .sp com elas.
    A decisão do pedido Flex sem peça é de uma pessoa ("separar em SP,
    transferir a peça para o .sp ou cancelar") — se a última peça de São
    Bernardo for para um pedido que podia sair do CI, separar em SP deixa de
    ser opção."""
    reserva: Counter = Counter()
    lote = lote or _lote_flex()
    for cod, qtd in qtd_por_codigo.items():
        for pedaco in (cod or "").lower().split("+"):
            p = pedaco.strip()
            tag = _tag_de(p) if p else None
            if tag in estoque_familia.LOTES_DE_VENDA and tag != lote:
                reserva[f"{p[: -(len(tag) + 1)]}.{lote}"] += int(qtd or 1)
    return reserva


async def _reserva_flex_fora_da_rodada(
    session: AsyncSession, numeros: set[str], do_local: Collection[UUID]
) -> Counter:
    """O .sp segurado pelos pedidos Flex sem peça que NÃO estão nesta rodada
    (o gancho do enfileirar só traz os seus pedidos): os que estão em aberto
    com o aviso gravado (`flex_pedido.alerta`) e ainda fora do .sp — só das
    contas cujo Flex sai do local (`flex_local.contas_do_local`)."""
    por_conta = flex_local.pedido_por_conta()
    if not do_local and not por_conta:
        return Counter()
    vai = FlexPedido.integration_id.in_(list(do_local))
    colunas = [BlingOrder.numero, BlingOrder.item_codigo, BlingOrder.item_quantidade]
    if por_conta:  # M-373: cada pedido segura a peça na tag gravada nele
        da_lista = FlexPedido.integration_id.in_(flex_config.contas())
        vai = and_(func.coalesce(FlexPedido.tag_da_conta, vai), da_lista)
        colunas.append(FlexPedido.lote)
    rows = await session.execute(
        select(*colunas)
        .join(FlexPedido, FlexPedido.bling_id == BlingOrder.bling_id)
        .where(
            FlexPedido.alerta.is_not(None),
            FlexPedido.no_sp.is_(False),
            vai,
            BlingOrder.situacao == _SITUACAO_EM_ABERTO,
            BlingOrder.item_codigo.is_not(None),
        )
    )
    por_pedido: dict[tuple[str, ...], dict[str, int]] = {}
    for numero, cod, qtd, *lote in rows.all():
        if numero in numeros:
            continue
        itens = por_pedido.setdefault((numero, *lote), {})
        itens[cod] = itens.get(cod, 0) + int(qtd or 1)
    reserva: Counter = Counter()
    for (_numero, *lote), itens in por_pedido.items():
        reserva.update(_reserva_flex(itens, *lote))
    return reserva


async def _na_fila_da_nf(session: AsyncSession, numeros: list[str]) -> set[str]:
    """Pedidos já na fila da NF (planilha gerada, importação pendente:
    `nf_faturamento.status_faturamento = 'processando'`). Trocar o item agora
    deixaria a NF com o SKU antigo e o pedido com o novo."""
    if not numeros:
        return set()
    rows = await session.execute(
        select(NfFaturamento.pedido_bling).where(
            NfFaturamento.pedido_bling.in_(numeros),
            NfFaturamento.status_faturamento == "processando",
        )
    )
    return {str(n) for (n,) in rows.all()}


# Plataformas em que existe pedido Flex (código de `store_info.platform`).
_PLATAFORMAS_COM_FLEX = ("ml", "shopee")


async def _esperando_tipo_envio(
    session: AsyncSession, numeros: list[str], agora: datetime
) -> set[str]:
    """Pedidos ML/Shopee que acabaram de cair e cujo tipo de envio (Flex ou
    não) ainda ninguém leu — ficam para a próxima rodada.

    Quem reconhece o Flex é o shipment check (de minuto em minuto, ver
    services/flex_envio). Sem esta espera, a NF automática (minutos pares)
    pega o pedido Flex antes dele: o trata como normal, pode tirá-lo do .sp
    e gera a planilha com o lote errado. Lido = tem o prazo de despacho
    gravado (o shipment check grava o prazo e o `flex_pedido` na MESMA
    transação, a partir da mesma leitura) ou a Logística já tem o tipo.
    A espera tem teto (`flex_espera_envio_min`, contado de quando o pedido
    entrou no espelho): conta sem acesso à API não segura pedido para sempre."""
    minutos = flex_config.espera_envio_min()
    if minutos <= 0 or not numeros:
        return set()
    corte = agora - timedelta(minutes=minutos)
    rows = await session.execute(
        select(BlingOrder.numero)
        .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
        .where(
            BlingOrder.numero.in_(numeros),
            func.lower(StoreInfo.platform).in_(_PLATAFORMAS_COM_FLEX),
        )
        .group_by(BlingOrder.numero)
        .having(
            func.min(BlingOrder.created_at) >= corte,
            func.bool_and(BlingOrder.marketplace_ship_deadline.is_(None)),
        )
    )
    novos = {str(n) for (n,) in rows.all()}
    if not novos:
        return set()
    lidos = {
        str(n)
        for (n,) in (
            await session.execute(
                select(Logistica.pedido_bling).where(
                    Logistica.pedido_bling.in_(list(novos)), Logistica.envio_flex.is_not(None)
                )
            )
        ).all()
    }
    return novos - lidos


@dataclass
class _PedidoFlex:
    """O que o robô sabe do pedido Flex: a linha de `flex_pedido` ou, quando ela
    ainda não existe, o que a Logística marcou."""

    bling_id: int
    plataforma: str  # 'ml' | 'shopee'
    integration_id: UUID | None = None
    numeroloja: str | None = None
    envio_tipo: str | None = None
    existe: bool = False  # já tem linha em flex_pedido
    no_sp: bool = False
    alerta: str | None = None
    lote: str | None = None  # o lote gravado no pedido (flex_pedido.lote)


async def _pedidos_flex(
    session: AsyncSession, por_pedido: dict[str, list]
) -> dict[str, _PedidoFlex]:
    """numero → pedido Flex, entre os pedidos desta rodada.

    Duas fontes, basta uma dizer Flex: `flex_pedido` (o shipment check registra
    de minuto em minuto, com o envio que já lê) e a Logística com `envio_flex`
    (o enriquecimento de hora em hora pode ter visto o envio antes)."""
    bling_de = {numero: int(itens[0].bling_id) for numero, itens in por_pedido.items()}
    if not bling_de:
        return {}
    numero_de = {b: n for n, b in bling_de.items()}
    out: dict[str, _PedidoFlex] = {}
    rows = await session.execute(
        select(
            FlexPedido.bling_id,
            FlexPedido.plataforma,
            FlexPedido.integration_id,
            FlexPedido.numeroloja,
            FlexPedido.envio_tipo,
            FlexPedido.no_sp,
            FlexPedido.alerta,
            FlexPedido.lote,
        ).where(FlexPedido.bling_id.in_(list(numero_de)))
    )
    for r in rows.all():
        out[numero_de[int(r.bling_id)]] = _PedidoFlex(
            bling_id=int(r.bling_id),
            plataforma=r.plataforma,
            integration_id=r.integration_id,
            numeroloja=r.numeroloja,
            envio_tipo=r.envio_tipo,
            existe=True,
            no_sp=bool(r.no_sp),
            alerta=r.alerta,
            lote=r.lote,
        )
    faltam = [n for n in bling_de if n not in out]
    if faltam:
        rows = await session.execute(
            select(
                Logistica.pedido_bling,
                Logistica.plataforma,
                Logistica.pedido_marketplace,
                Logistica.envio_tipo,
            ).where(Logistica.envio_flex.is_(True), Logistica.pedido_bling.in_(faltam))
        )
        for r in rows.all():
            numero = str(r.pedido_bling)
            plataforma = flex_envio.plataforma_flex(r.plataforma)
            if plataforma is None or numero in out or numero not in bling_de:
                continue
            out[numero] = _PedidoFlex(
                bling_id=bling_de[numero],
                plataforma=plataforma,
                numeroloja=r.pedido_marketplace,
                envio_tipo=r.envio_tipo,
            )
    return out


def _n(valor: float | None) -> str:
    """Saldo para o texto do aviso: 3 e não 3.0."""
    if valor is None:
        return "?"
    return str(int(valor)) if float(valor).is_integer() else f"{valor:g}"


async def _decidir_flex(
    client, cache: dict, *, qtd_por_codigo: dict[str, int], mapa: dict[str, str] | None = None
) -> dict:
    """Planeja o pedido Flex (sem PUT): TODOS os itens com lote vão para o .sp,
    ou nenhum vai.

    Devolve {"trocas", "consumo", "faltas"}. Com `faltas` vazia, `trocas` leva
    o pedido inteiro para o .sp (lista vazia = já está todo lá, com peça). Com
    `faltas`, nada é trocado e o caller avisa. Tudo ou nada pelo mesmo motivo
    do pedido num estoque só: pedido partido aparece para duas equipes — e o
    pedido Flex sem peça em SP é decisão de uma pessoa (D2 da análise), trocar
    metade só atrapalharia quem vai decidir.

    Cada item:
      * sem lote no SKU (malas `b…`, eletro `u…`) ou `fake.`: não existe .sp
        para ele — fica como está e não decide (M-463: levado ao .dv pela
        prioridade do número, no `mapa`, é falta);
      * lote fora dos de venda (`.us` usado, `.cd`) ou kit com lotes
        misturados: falta. `sku_alvo` viraria o usado em novo (a017.us →
        a017.sp) — é o filtro por LOTES_DE_VENDA que a análise pede;
      * já no .sp: saldo >= 0 (o virtual já desconta a reserva deste pedido);
        indo para o .sp: saldo >= quantidade, com a peça que dois kits do
        pedido dividem (o fone a001.sp) conferida pela soma — a régua de
        `_lote_com_saldo`/`_cobertura`, que é quem calcula.
    Consulta ao Bling que falha levanta `_ConsultaFalhouError`: o pedido fica
    para a próxima rodada, como qualquer outro. O ".sp" acima é o do local de
    saída ou a tag da conta gravada no pedido (M-373)."""
    itens: list[tuple[str, str, str, int]] = []
    faltas: list[str] = []
    tag_flex = flex_local.atual()
    for cod, qtd in qtd_por_codigo.items():
        low = (cod or "").strip().lower()
        pedacos = [p.strip() for p in low.split("+") if p.strip()]
        if tag_flex.lote not in estoque_familia.LOTES_DE_VENDA and not low.startswith("fake."):
            # M-373: só o pedido Flex gravado com a tag da conta vai para a .cd ou a .dv.
            achado = flex_pedido_tag.na_tag(cod, tag_flex)
            if isinstance(achado, str):
                faltas.append(f"{achado} — trocar à mão")
            elif achado:
                itens.append((cod, low, achado[0], int(qtd)))
            continue
        if low.startswith("fake.") or not any(_tag_de(p) for p in pedacos):
            if (info := onde_ficou(low)) and (mapa or {}).get(info[0]) == info[1]:
                faltas.append(
                    f"{cod}: o lote .{info[1]} não tem .{_lote_flex()} equivalente — trocar à mão"
                )
            continue
        info = analisa_codigo(cod)
        if info is None:
            faltas.append(f"{cod}: kit com lotes misturados — trocar à mão")
            continue
        base, tag = info
        if tag not in estoque_familia.LOTES_DE_VENDA:
            faltas.append(
                f"{cod}: o lote .{tag} não tem .{_lote_flex()} equivalente — trocar à mão"
            )
            continue
        itens.append((cod, base, tag, int(qtd)))
    if faltas or not itens:
        return {"trocas": [], "consumo": {}, "faltas": faltas}

    plano = await _cobertura(client, cache, itens, _lote_flex())
    if plano is not None:
        trocas: list[dict] = []
        for t in plano["trocas"]:
            t = {k: v for k, v in t.items() if k != "estoque_unico"}
            # Obrigatória: para a trava anti-volta e para o "adia se o PUT
            # falhar de passagem", vale como a saída de um lote negativo.
            t["necessaria"] = True
            t["flex"] = True
            trocas.append(t)
        return {"trocas": trocas, "consumo": plano["consumo"], "faltas": []}

    # Não cobre: diz o quê, item a item, para quem vai decidir.
    estoque = _ESTOQUE.get()  # M-706: o porquê pelo Estoque
    demanda: Counter = Counter()
    for cod, _b, tag, qtd in itens:
        if tag != _lote_flex():
            demanda[sku_alvo(cod, tag, _lote_flex())] += qtd
    for cod, _b, tag, _qtd in itens:
        if tag == _lote_flex():
            prod = await _produto_exato(client, cache, cod)
            saldo = _saldo(prod)
            if prod is None and estoque is not None:
                faltas.append(f"{cod}: {estoque.motivo(cod)}")
            elif prod is None:
                faltas.append(f"{cod}: não existe ativo no Bling")
            elif saldo is None or saldo < 0:
                faltas.append(
                    f"{cod}: o .{_lote_flex()} está com saldo {_n(saldo)} (já contando este pedido)"
                )
            continue
        alvo = sku_alvo(cod, tag, _lote_flex())
        prod = await _produto_exato(client, cache, alvo)
        saldo = _saldo(prod)
        if prod is None and estoque is not None:
            faltas.append(f"{cod}: {estoque.motivo(alvo)}")
        elif prod is None:
            faltas.append(f"{cod}: o {alvo} não existe ativo no Bling")
        elif saldo is None or saldo < demanda[alvo]:
            faltas.append(
                f"{cod}: o {alvo} tem {_n(saldo)} livre e o pedido precisa de {demanda[alvo]}"
            )
    if not faltas:
        faltas.append(
            f"a peça que os kits do pedido dividem não cobre todos juntos no .{_lote_flex()}"
        )
    return {"trocas": [], "consumo": {}, "faltas": faltas}


async def _flex_gravar_estado(
    session: AsyncSession,
    pf: _PedidoFlex,
    *,
    no_sp: bool,
    alerta: str | None,
    sp_em: datetime | None = None,
) -> None:
    """`flex_pedido.no_sp`/`alerta`, só quando mudou: o sweep passa pelo mesmo
    pedido a cada rodada. Pedido marcado só pela Logística ganha a linha aqui
    (o shipment check completa conta/prazo quando ler o envio). `sp_em`: o
    robô ACABOU de levar o pedido ao .sp — o motor do Flex segue descontando
    o pedido até o produto .sp ser atualizado depois disso (o webhook do
    Bling que traz a reserva às vezes não vem)."""
    # O pedido em aberto sai do local de AGORA: o lote dele acompanha a troca.
    lote = _lote_flex()
    if (
        pf.existe
        and pf.no_sp == no_sp
        and pf.alerta == alerta
        and sp_em is None
        and pf.lote == lote
    ):
        return
    if not pf.existe and not no_sp and alerta is None:
        return  # nada a registrar
    valores = {
        "bling_id": pf.bling_id,
        "plataforma": pf.plataforma,
        "integration_id": pf.integration_id,
        "numeroloja": pf.numeroloja,
        "envio_tipo": pf.envio_tipo,
        "no_sp": no_sp,
        "alerta": alerta,
        "lote": lote,
    }
    if sp_em is not None:
        valores["sp_em"] = sp_em
    stmt = pg_insert(FlexPedido).values(**valores)
    mudar = {
        "no_sp": stmt.excluded.no_sp,
        "alerta": stmt.excluded.alerta,
        "lote": stmt.excluded.lote,
        "atualizado_em": func.now(),
    }
    if sp_em is not None:
        mudar["sp_em"] = stmt.excluded.sp_em
    stmt = stmt.on_conflict_do_update(index_elements=[FlexPedido.bling_id], set_=mudar)
    await session.execute(stmt)


async def _flex_avisar_pessoas(
    session: AsyncSession,
    pf: _PedidoFlex,
    *,
    numero: str,
    faltas: list[str],
    na_fila_da_nf: bool = False,
) -> int:
    """Sino dos admins (o mesmo dos outros robôs; sem Threema).
    Um aviso por pedido: o dedupe segura a repetição a cada rodada. M-19
    (23/11/2026): UM alerta ADM, que todo administrador vê (antes, uma cópia
    por administrador). Devolve 1 se avisou agora, 0 se já tinha avisado."""
    rotulo = _ROTULO_PLATAFORMA.get(pf.plataforma, pf.plataforma)
    loja = f"{rotulo} {pf.numeroloja}" if pf.numeroloja else rotulo
    local = flex_local.atual()
    if na_fila_da_nf:
        mensagem = (
            f"O pedido {numero} ({loja}) sai pelo Flex, de {local.cidade}, mas só foi "
            "reconhecido como Flex DEPOIS de entrar na fila da NF — a planilha saiu com o lote "
            f"antigo. O robô NÃO trocou o lote. Troque o item para o .{local.lote} à mão e refaça "
            f"a NF (ou separe em {local.cidade} e acerte o estoque no Bling depois)."
        )
    else:
        mensagem = (
            f"O pedido {numero} ({loja}) sai pelo Flex, de {local.cidade}, mas o estoque "
            f".{local.lote} não cobre: {'; '.join(faltas)}. O robô NÃO trocou o lote. Decida: "
            f"separar em {local.cidade}, transferir a peça para o .{local.lote} ou cancelar o "
            "pedido."
        )
    criado = await emit_alert(
        session,
        type=AlertType.GENERIC,
        severity=AlertSeverity.ERROR,
        title=f"Pedido Flex {numero} sem peça no .{_lote_flex()}",
        message=mensagem,
        payload={
            "pedido_bling": numero,
            "bling_id": pf.bling_id,
            "plataforma": pf.plataforma,
            "numeroloja": pf.numeroloja,
            "faltas": faltas,
        },
        dedupe_key=f"flex_sem_sp:{pf.bling_id}",
        escopo=ESCOPO_ADM,
    )
    return int(criado is not None)


def _na_fila_do_aviso(alerta: str) -> bool:
    """O aviso do pedido Flex é o da fila da NF (não o "o .sp não cobre")?"""
    return alerta.startswith(ALERTA_FLEX_NA_FILA_DA_NF)


async def _flex_registrar(
    session: AsyncSession,
    pf: _PedidoFlex,
    *,
    numero: str,
    no_sp: bool,
    alerta: str | None = None,
    faltas: list[str] | None = None,
    acao: str | None = None,
    resultado: str = "ok",
    sku: str | None = None,
    erro: str | None = None,
    sp_em: datetime | None = None,
    na_fila_da_nf: bool = False,
) -> None:
    """Estado do pedido Flex + trilha (`flex_log`) + aviso, quando o alerta é
    NOVO. Num SAVEPOINT: o registro nunca desfaz o que já foi feito no Bling
    nem o espelho e a auditoria da mesma transação (commit é do caller).

    M-706: a volta de Observar pela regra nova não grava nada aqui."""
    if _SIMULANDO.get():
        return
    alerta_novo = alerta is not None and alerta != pf.alerta
    # 07/12/2026: a trilha `pedido_sem_sp` só ganha linha quando o TIPO do
    # aviso muda ("o .sp não cobre" × "na fila da NF") — o texto das faltas
    # pode mudar de uma rodada para a outra (saldo lido no Bling) sem ser
    # notícia; o estado do pedido guarda sempre o texto de agora.
    trilha_nova = alerta is not None and (
        pf.alerta is None or _na_fila_do_aviso(alerta) != _na_fila_do_aviso(pf.alerta)
    )
    try:
        async with session.begin_nested():
            await _flex_gravar_estado(session, pf, no_sp=no_sp, alerta=alerta, sp_em=sp_em)
            # O aviso repetido a cada rodada não vira linha nova na trilha.
            if acao and (acao != "pedido_sem_sp" or trilha_nova):
                session.add(
                    FlexLog(
                        integration_id=pf.integration_id,
                        plataforma=pf.plataforma,
                        bling_id=pf.bling_id,
                        sku=sku,
                        acao=acao,
                        modo=flex_config.modo(),
                        resultado=resultado,
                        erro=erro if erro is not None else alerta,
                    )
                )
            if alerta_novo:
                await _flex_avisar_pessoas(
                    session, pf, numero=numero, faltas=faltas or [], na_fila_da_nf=na_fila_da_nf
                )
    except Exception as exc:  # noqa: BLE001 — registro é best-effort
        logger.warning(
            "prioridade_estoque_flex_registro_falhou", pedido=numero, erro=str(exc)[:200]
        )
        return
    pf.existe = pf.existe or no_sp or alerta is not None
    pf.no_sp, pf.alerta = no_sp, alerta


# ---- M-295: a troca pela prioridade em ALTERAÇÕES do painel do pedido --------

# M-295 (02/12/2026): quem aparece na coluna Usuário e a origem gravada em `dados` da linha de
# `pedido_alteracoes`. É pela origem que o Incluir e a lixeira do painel
# (services/pedido_alteracoes._ja_registrada) reconhecem a linha do robô.
USUARIO_NA_ALTERACAO = "Sistema"
ORIGEM_NA_ALTERACAO = "prioridade_estoque"


def tag_da_prioridade(troca: dict, mapa: dict[str, str], *, flex: bool) -> str | None:
    """M-295 item 5 (02/12/2026): a tag nova (sem o ponto) quando a troca foi feita PELA
    PRIORIDADE do número — a tag do código novo é a prioridade do número (no kit, a do número da
    1ª peça, a mesma base com que o robô decide) e o pedido não é Flex. None nas outras trocas do
    robô (Flex, pedido num estoque só levado a outro estoque, lote irmão com saldo): essas seguem
    sem linha, como antes. M-367: na troca pela conta das regras (`regra` na troca), vale a tag de
    qualquer regra do número, a específica ou as da geral. PURA."""
    if flex or troca.get("flex"):
        return None
    antes, depois = analisa_codigo(troca.get("antigo")), onde_ficou(troca.get("alvo"))
    if antes is None or depois is None:
        return None
    if "regra" in troca:
        return depois[1] if troca["regra"] else None
    prioridade = mapa.get(antes[0])
    return depois[1] if prioridade and depois[1] == prioridade else None


def texto_da_alteracao(tag: str, antes: str, depois: str) -> str:
    """M-295 item 4: a coluna Alteração ("Prioridade .sp: dg010.pi → dg010.sp · Trocado pelo
    sistema"; o kit inteiro numa linha só, com os códigos inteiros). PURA."""
    return f"Prioridade .{tag}: {antes} → {depois} · Trocado pelo sistema"


def _quantidade(valor) -> int | float | None:
    """A quantidade do item lido no pedido, para o JSON (1 e não 1.0)."""
    try:
        q = float(valor)
    except (TypeError, ValueError):
        return None
    return int(q) if q.is_integer() else q


async def _registrar_alteracao(
    session: AsyncSession,
    *,
    numero: str,
    bling_id: int,
    troca: dict,
    tag: str,
    quando: datetime,
    order: dict,
) -> None:
    """M-295 (02/12/2026): a troca pela prioridade em `pedido_alteracoes`, uma linha por item
    trocado (o mesmo código em dois itens do pedido = duas linhas, cada uma com a sua quantidade;
    o kit inteiro = uma), só depois do PUT que deu certo. Os itens são os do pedido lido antes do
    PUT (`order`) com o código de antes — os mesmos que o PUT trocou (`aplicar_trocas_nos_itens`).

    sku e nome como na troca à mão (services/pedido_alteracoes.trocar_produto): o nome do
    cadastro; sem ele, o do item no pedido (antes) ou o do produto lido ao vivo (depois). Usuário
    "Sistema", sem pessoa nem chave da tela.

    Num SAVEPOINT, com o texto montado dentro, no molde de `_flex_registrar`: se falhar, vai para
    o log e o resto (cópia do pedido, margem_audit, Observações) fica. O commit é de quem chamou."""
    antes, depois = troca["antigo"], troca["alvo"]
    try:
        async with session.begin_nested():
            # Import tardio: pedido_alteracoes importa este módulo.
            from app.services.pedido_alteracoes import _nome_no_cadastro

            itens = [
                it for it in (order.get("itens") or []) if _chave(it.get("codigo")) == _chave(antes)
            ] or [{"quantidade": troca.get("qtd")}]
            nome_antes = await _nome_no_cadastro(session, antes)
            nome_depois = await _nome_no_cadastro(session, depois) or (
                str(troca.get("alvo_nome") or "").strip() or None
            )
            texto = texto_da_alteracao(tag, antes, depois)
            for it in itens:
                session.add(
                    PedidoAlteracao(
                        numero=str(numero),
                        bling_id=int(bling_id),
                        quando=quando,
                        usuario_id=None,
                        usuario_nome=USUARIO_NA_ALTERACAO,
                        tipo=TIPO_PRODUTO_TROCADO,
                        texto=texto,
                        sku_antes=antes,
                        nome_antes=nome_antes or (str(it.get("descricao") or "").strip() or None),
                        sku_depois=depois,
                        nome_depois=nome_depois,
                        dados={
                            "origem": ORIGEM_NA_ALTERACAO,
                            "quantidade": _quantidade(it.get("quantidade")),
                        },
                        idem_key=None,
                    )
                )
    except Exception as exc:  # noqa: BLE001 — registro é best-effort
        logger.warning(
            "prioridade_estoque_alteracao_falhou",
            pedido=numero,
            de=antes,
            para=depois,
            erro=str(exc)[:200],
        )


# ---- M-706: o Estoque de venda (M-705) no lugar do Bling ------------------------------------

# A linha de ALTERAÇÕES do que a regra nova não trocou e por quê, e do que ela trocaria em Observar
# (`tipo` novo, sem migration: o CHECK é só do formato). Sem `sku_antes`/`sku_depois`: não entra na
# conta do Incluir e do Tirar do painel (pedido_alteracoes._ultima_do_codigo) nem refaz os itens
# do resumo; a tela mostra o texto.
TIPO_AVISO_DO_ESTOQUE = "prioridade_aviso"
# `dados.aviso` de cada uma (o da recusa segura o pedido: não é tentado de novo).
AVISO_OBSERVAR = "observar"
AVISO_SO_NO_ESTOQUE = "so_no_estoque"
AVISO_SO_NO_CD = "so_no_cd"
AVISO_RECUSADO = "recusado_saldo"
# Fora destes, o armazém não recebe o pedido de venda pela regra nova (item 4: .cd e .dv como
# antes; o .dv só pela prioridade do número, M-463).
_ARMAZENS_FORA = (".cd", ".dv")


def _numero_do_codigo(chave: str) -> str:
    """O número do produto (dg054.sp → dg054; dg054.sp+a001.sp → dg054+a001), como o do Estoque
    para os códigos que a prioridade monta (as tags de venda, o .cd e o .dv)."""
    return "+".join(_base_de(p) for p in chave.split("+") if p.strip())


class _Estoque:
    """A leitura do Estoque de venda de UMA volta (M-706): `ler_saldos` uma vez, e os códigos que
    recebem pedidos (produto ativo no DaVinci com o id do Bling, que o PUT precisa — sem os GETs
    no Bling, como o flex_motor). Guarda também o que a volta já deu (nada é relido depois do PUT)
    e as linhas de ALTERAÇÕES já gravadas dos pedidos da volta."""

    def __init__(
        self, leitura: saldo_lojas_erp.Leitura, no_bling: Mapping[str, tuple[int, str | None]]
    ) -> None:
        self.leitura = leitura
        self.no_bling = dict(no_bling)
        # Os códigos dos itens dos pedidos da volta: sem registro no Estoque = "não sei".
        self.atuais: set[str] = set()
        self.numeros = {c.numero for c in leitura.codigos.values()}
        # Peças dadas a pedidos nesta volta (PUT aceito, ou que pode ter valido).
        self.tomado: Counter = Counter()
        # Entram − saem das trocas aceitas, como o registro das regras (prioridade_regras_robo)
        # conta: com ele, o registro volta aos saldos de antes das trocas.
        self.trocado: Counter = Counter()
        self.trocas: list[dict] = []
        self.gravados: set[tuple[str, str]] = set()
        self.recusados: set[str] = set()
        self.anotados = 0

    @property
    def completa(self) -> bool:
        return self.leitura.completa

    @property
    def nos_armazens(self) -> set[str]:
        """Os códigos num armazém da lista de Cadastros › Tag de envio (o Estoque só dá o armazém
        quando a tag do fim está lá): os outros armazéns do número que o item procura (item 2)."""
        return {k for k, c in self.leitura.codigos.items() if c.armazem}

    @property
    def ligado(self) -> bool:
        return self.leitura.estado == saldo_lojas_erp.LIGADO

    def _codigo(self, sku: str | None) -> saldo_lojas_erp.CodigoVenda | None:
        return self.leitura.codigos.get(_chave(sku or ""))

    def disponivel(self, sku: str | None) -> int | None:
        """O Disponível do código agora: o lido menos o que a volta já deu e mais o que ela tirou
        dele (no kit, pela peça mais curta). None = sem registro no Estoque."""
        c = self._codigo(sku)
        if c is None:
            return None
        if not c.kit:
            return c.disponivel - self.tomado[c.sku]
        pecas = Counter(p.strip() for p in c.sku.split("+") if p.strip())
        if not any(self.tomado[p] for p in pecas):
            return c.disponivel  # o kit como o Estoque leu
        lidas = {p: self.leitura.codigos.get(p) for p in pecas}
        if all(pc is not None and not pc.kit for pc in lidas.values()):
            return min((lidas[p].disponivel - self.tomado[p]) // n for p, n in pecas.items())
        # Peça sem registro: só o que a volta deu dela desconta (o que voltou não soma).
        return c.disponivel - max(-(-max(self.tomado[p], 0) // n) for p, n in pecas.items())

    def recebe_pedidos(self, sku: str | None) -> bool:
        """Ativo no Estoque e com produto ativo no Bling (o PUT precisa)."""
        c = self._codigo(sku)
        return c is not None and c.ativo and c.sku in self.no_bling

    def tem_peca(self, sku: str | None, minimo: int) -> bool:
        """Ativo no Estoque e com o Disponível >= `minimo` (recebendo pedidos ou não)."""
        c = self._codigo(sku)
        d = self.disponivel(sku)
        return c is not None and c.ativo and d is not None and d >= minimo

    def produto(self, sku: str) -> dict | None:
        """O que `_buscar` devolve com o Estoque: o produto como o Bling o devolveria (o id do
        produto no Bling, o código, o Disponível de agora e o nome). None = não recebe pedidos
        neste armazém (o número não tem este código, inativo no Estoque ou sem produto ativo no
        Bling). `_ConsultaFalhouError` = não sei: leitura incompleta, ou código de item do pedido
        (ou número) sem registro no Estoque."""
        if not self.completa:
            raise _ConsultaFalhouError(sku)
        chave = _chave(sku)
        c = self.leitura.codigos.get(chave)
        if c is None:
            if chave in self.atuais or _numero_do_codigo(chave) not in self.numeros:
                raise _ConsultaFalhouError(sku)
            return None
        bling = self.no_bling.get(chave)
        if not c.ativo or bling is None:
            return None
        return {
            "id": bling[0],
            "sku": chave,
            "stock": float(self.disponivel(chave) or 0),
            "name": bling[1],
        }

    def motivo(self, sku: str) -> str:
        """Por que o código não recebe o pedido (o texto do aviso do pedido Flex)."""
        c = self._codigo(sku)
        if c is None:
            return f"o {sku} não existe no Estoque"
        if not c.ativo:
            return f"o {sku} está inativo no Estoque"
        if self.tem_peca(sku, 1):
            return f"o armazém {c.armazem or '?'} tem peça, mas ainda não recebe pedidos"
        return f"o {sku} ainda não recebe pedidos"

    def para_o_registro(self, chave: str, prod: dict | None) -> dict | None:
        """O produto lido como o registro das regras (M-360) o quer: com o saldo de antes das trocas
        aceitas da volta menos o que ele mesmo vai somar de volta (`_antes`)."""
        c = self.leitura.codigos.get(chave)
        if prod is None or c is None:
            return prod
        return {**prod, "stock": float(c.disponivel - self.trocado[chave])}

    def saldo_do_registro(self, sku: str) -> float | None:
        """Para o registro das regras: o código que a volta não leu (o `_consultar` do Bling)."""
        chave = _chave(sku)
        c = self.leitura.codigos.get(chave)
        if c is None or not c.ativo:
            return None
        return float(c.disponivel - self.trocado[chave])

    def tomar(self, trocas: Iterable[dict], *, devolver: bool = True) -> None:
        """Até o fim da volta (o Estoque só refaz a reserva em 60 s): as peças que entram no
        pedido trocado ficam dadas e as que saem voltam ao código antigo — senão, de um armazém a
        −1 sairiam todos os pedidos, quando basta um. `devolver` False (o PUT que pode ou não ter
        valido): só dá as que entram."""
        for t in trocas:
            saem, entram = pecas_que_mudam(t["antigo"], t["alvo"])
            qtd = int(t["qtd"])
            for peca, n in entram.items():
                self.tomado[peca] += n * qtd
            if devolver:
                for peca, n in saem.items():
                    self.tomado[peca] -= n * qtd

    def registrar(self, numero: str, trocas: Iterable[dict]) -> None:
        """A troca aceita (ou, em Observar, a que seria feita): para a conferência da NF e o
        registro das regras."""
        for t in trocas:
            saem, entram = pecas_que_mudam(t["antigo"], t["alvo"])
            qtd = int(t["qtd"])
            self.trocado.update({p: n * qtd for p, n in entram.items()})
            self.trocado.subtract({p: n * qtd for p, n in saem.items()})
            self.trocas.append(
                {"numero": str(numero), "antigo": t["antigo"], "alvo": t["alvo"], "qtd": qtd}
            )

    def atualizar(self, cache: dict, skus: Iterable[str]) -> None:
        """No lugar de esquecer: refaz no cache da volta os códigos que dividem alguma peça com
        `skus`, pelo lido menos o que a volta já deu (nunca relê)."""
        chaves = {_chave(s) for s in skus}
        pecas = {p.strip() for c in chaves for p in c.split("+") if p.strip()}
        for chave, prod in cache.items():
            if not isinstance(chave, str) or chave.startswith("prod:"):
                continue
            if not isinstance(prod, dict) or prod is _FALHOU or prod.get("stock") is None:
                continue
            if chave in chaves or pecas & {p.strip() for p in chave.split("+")}:
                agora = self.disponivel(chave)
                if agora is not None:
                    prod["stock"] = float(agora)


def descontos_das_trocas(trocas: Iterable[Mapping]) -> dict[str, int]:
    """M-706 → M-708: o que somar ao Disponível lido de cada código depois das trocas aceitas da
    volta (`trocas_estoque` do resumo), até o Estoque refazer a reserva (60 s): o código antigo
    ganha a quantidade (o pedido saiu dele), o novo perde; no kit, o código do kit e cada peça
    que muda. PURA."""
    out: Counter = Counter()
    for t in trocas:
        antigo, alvo, qtd = _chave(t["antigo"]), _chave(t["alvo"]), int(t["qtd"])
        out[antigo] += qtd
        out[alvo] -= qtd
        if "+" in antigo or "+" in alvo:
            saem, entram = pecas_que_mudam(antigo, alvo)
            for peca, n in saem.items():
                if peca != antigo:
                    out[peca] += n * qtd
            for peca, n in entram.items():
                if peca != alvo:
                    out[peca] -= n * qtd
    return {k: v for k, v in out.items() if v}


@contextmanager
def _lendo_do_estoque(estoque: _Estoque | None) -> Iterator[None]:
    """Enquanto durar, `_buscar` lê o Estoque (None: o Bling, como antes)."""
    token = _ESTOQUE.set(estoque)
    try:
        yield
    finally:
        _ESTOQUE.reset(token)


async def _montar_estoque(
    session: AsyncSession,
    leitura: saldo_lojas_erp.Leitura,
    codigos: Collection[str] | None = None,
) -> _Estoque:
    """A leitura com os códigos que recebem pedidos: produto ativo (A) no DaVinci com o id do
    Bling, pelo código sem caixa (`codigos`: só estes). Num SAVEPOINT: se o banco recusar, a
    leitura vale como incompleta (não troca) e a transação de quem chamou segue."""
    no_bling: dict[str, tuple[int, str | None]] = {}
    if leitura.completa and leitura.codigos:
        chave = func.lower(func.btrim(Product.sku))
        consulta = (
            select(chave, func.max(Product.bling_product_id), func.max(Product.name))
            .where(Product.situacao == "A", Product.bling_product_id.is_not(None))
            .group_by(chave)
        )
        if codigos is not None:
            consulta = consulta.where(chave.in_(sorted({_chave(c) for c in codigos if c})))
        await session.flush()
        try:
            async with session.begin_nested():
                linhas = (await session.execute(consulta)).all()
        except DBAPIError as exc:
            logger.error("prioridade_estoque_produtos_nao_lidos", erro=str(exc)[:300])
            return _Estoque(
                saldo_lojas_erp.Leitura(estado=leitura.estado, motivo="produtos não lidos"), {}
            )
        no_bling = {sku: (int(bid), nome) for sku, bid, nome in linhas if sku}
    return _Estoque(leitura, no_bling)


async def _estoque_da_volta(session: AsyncSession) -> tuple[_Estoque | None, _Estoque | None]:
    """(a leitura de Ligado, a de Observar), uma por volta. Desligado (ou um motor parado): as
    duas None, sem ler o Estoque — tudo como antes. Observar com a leitura incompleta: nada a
    anotar."""
    if await saldo_lojas_erp.estado_regras() == saldo_lojas_erp.DESLIGADO:
        return None, None
    try:
        leitura = await saldo_lojas_erp.ler_saldos_regras()
    except Exception as exc:  # noqa: BLE001 — sem a leitura, ninguém decide por ela
        logger.warning("prioridade_estoque_leitura_falhou", erro=repr(exc)[:200])
        leitura = saldo_lojas_erp.Leitura(estado=await saldo_lojas_erp.estado_regras(), motivo="erro")
    if leitura.estado == saldo_lojas_erp.DESLIGADO:
        return None, None
    if not leitura.completa:
        logger.warning(
            "prioridade_estoque_leitura_incompleta",
            estado=leitura.estado,
            motivo=leitura.motivo,
            produtos=leitura.produtos,
            anterior=leitura.anterior,
        )
    if leitura.estado == saldo_lojas_erp.OBSERVAR:
        return None, (await _montar_estoque(session, leitura) if leitura.completa else None)
    return await _montar_estoque(session, leitura), None


async def estoque_de_venda(
    session: AsyncSession, codigos: Collection[str] | None = None
) -> _Estoque | None:
    """M-706 item 8, para quem lê o saldo fora da volta (o brinde e a Troca do Atendimento): a
    leitura do Estoque com a chave em Ligado; None = Desligado ou Observar (o Bling, como antes).
    Leitura incompleta: a leitura vem, e toda consulta a ela é "não sei". `codigos`: os que vão
    ser lidos (os outros ficam sem produto no Bling)."""
    if await saldo_lojas_erp.estado_regras() == saldo_lojas_erp.DESLIGADO:
        return None
    try:
        leitura = await saldo_lojas_erp.ler_saldos_regras()
    except Exception as exc:  # noqa: BLE001
        logger.warning("prioridade_estoque_leitura_falhou", erro=repr(exc)[:200])
        leitura = saldo_lojas_erp.Leitura(estado=await saldo_lojas_erp.estado_regras(), motivo="erro")
    if leitura.estado != saldo_lojas_erp.LIGADO:
        return None
    return await _montar_estoque(session, leitura, codigos)


async def _armazem_flex_das_contas(
    session: AsyncSession, integracoes: Collection[UUID]
) -> dict[UUID, str]:
    """{integração: o armazém da coluna Flex de Cadastros › Contas, sem o ponto ("sp")}, das
    contas que têm um (M-357/M-373; services/store_info_flex). Integração com duas contas de
    armazéns diferentes fica de fora. Só lê."""
    if not integracoes:
        return {}
    # Import tardio: flex_tag_conta importa o robô do Flex, que importa este módulo.
    from app.services.flex_tag_conta import integracao_das_contas

    lojas = (
        await session.execute(
            select(StoreInfo.id, StoreInfo.platform).where(StoreInfo.archived_at.is_(None))
        )
    ).all()
    ids = [s.id for s in lojas if store_info_flex.plataforma_flex(s.platform)]
    tags = await store_info_flex.tags_das_contas(session, ids) or {}
    tags = {sid: t.strip().lower() for sid, t in tags.items() if t and t.strip().startswith(".")}
    if not tags:
        return {}
    por_integracao: dict[UUID, set[str]] = defaultdict(set)
    for loja, iid in (await integracao_das_contas(session, list(tags))).items():
        if iid in integracoes:
            por_integracao[iid].add(tags[loja].lstrip("."))
    return {iid: ts.pop() for iid, ts in por_integracao.items() if len(ts) == 1}


async def _flex_pelo_estoque(
    session: AsyncSession,
    flex: dict[str, _PedidoFlex],
    tag_do_pedido: dict[str, flex_local.TagDaConta | None],
    da_conta: Mapping[int, bool],
    summary: dict,
) -> tuple[dict[str, _PedidoFlex], dict[str, flex_local.TagDaConta | None]]:
    """M-706 item 5: o pedido Flex vai inteiro para o armazém Flex da conta (coluna Flex de
    Cadastros › Contas; o pedido gravado com a tag da conta, M-373, segue a gravada) ou não vai.
    Conta sem armazém na coluna ("—"): a regra de sempre, como no M-373 (o local de saída do
    Flex); o resumo diz quais (`flex_sem_armazem`)."""
    if not flex:
        return flex, tag_do_pedido
    da_coluna = await _armazem_flex_das_contas(
        session, {pf.integration_id for pf in flex.values() if pf.integration_id is not None}
    )
    lotes: dict[str, str] = {}
    for numero, pf in flex.items():
        gravado = pf.lote if da_conta.get(pf.bling_id) else None
        lote = gravado or da_coluna.get(pf.integration_id)
        if lote:
            lotes[numero] = lote
    fora = sorted(flex.keys() - lotes.keys())
    if fora:
        summary["flex_sem_armazem"] = fora
        logger.info("prioridade_estoque_flex_sem_armazem", pedidos=fora)
    tags = await flex_pedido_tag.tags(session, set(lotes.values()))
    return flex, {n: tags.get(lote) for n, lote in lotes.items()}


async def _avisos_gravados(session: AsyncSession, estoque: _Estoque, numeros: list[str]) -> None:
    """As linhas de ALTERAÇÕES da regra nova que os pedidos da volta já têm (não se repetem) e
    os pedidos com o PUT recusado por saldo (não são tentados de novo). Num SAVEPOINT."""
    if not numeros:
        return
    a = PedidoAlteracao
    try:
        async with session.begin_nested():
            linhas = (
                await session.execute(
                    select(a.numero, a.texto, a.dados["aviso"].astext).where(
                        a.tipo == TIPO_AVISO_DO_ESTOQUE, a.numero.in_(numeros)
                    )
                )
            ).all()
    except DBAPIError as exc:
        logger.warning("prioridade_estoque_avisos_nao_lidos", erro=str(exc)[:200])
        return
    for numero, texto, aviso in linhas:
        estoque.gravados.add((str(numero), texto))
        if aviso == AVISO_RECUSADO:
            estoque.recusados.add(str(numero))


async def _avisar_no_pedido(
    session: AsyncSession,
    estoque: _Estoque,
    *,
    numero: str,
    bling_id: int,
    texto: str,
    aviso: str,
    dados: Mapping | None = None,
) -> None:
    """Uma linha em ALTERAÇÕES do pedido (usuário "Sistema"), uma vez só por texto. Num
    SAVEPOINT, como `_registrar_alteracao`: se falhar, vai para o log."""
    if (str(numero), texto) in estoque.gravados:
        return
    estoque.gravados.add((str(numero), texto))
    try:
        async with session.begin_nested():
            session.add(
                PedidoAlteracao(
                    numero=str(numero),
                    bling_id=int(bling_id),
                    quando=datetime.now(UTC),
                    usuario_id=None,
                    usuario_nome=USUARIO_NA_ALTERACAO,
                    tipo=TIPO_AVISO_DO_ESTOQUE,
                    texto=texto,
                    sku_antes=None,
                    nome_antes=None,
                    sku_depois=None,
                    nome_depois=None,
                    dados={"origem": ORIGEM_NA_ALTERACAO, "aviso": aviso, **(dados or {})},
                    idem_key=None,
                )
            )
        estoque.anotados += 1
    except Exception as exc:  # noqa: BLE001 — registro é best-effort
        logger.warning("prioridade_estoque_aviso_falhou", pedido=numero, erro=str(exc)[:200])


def _avisos_dos_itens(
    estoque: _Estoque,
    *,
    qtd_por_codigo: Mapping[str, int],
    trocas: list[dict],
    mapa: Mapping[str, str],
    flex: bool,
) -> list[tuple[str, str, dict]]:
    """(texto, aviso, dados) do que a regra nova não trocou e por quê (itens 3 e 4). PURA.

    * O 1º armazém do número com peça, na ordem da troca (prioridade, próprio, os outros; no
      Flex, o da conta), é um código só do Estoque e o item não foi para ele: "o armazém .sp tem
      peça, mas ainda não recebe pedidos" (Prévia 127).
    * Nenhum armazém de venda com peça e ela só no .cd ou no .dv: "a peça está só no .cd, que não
      recebe este pedido"."""
    ficou = {_chave(t["antigo"]): _chave(t["alvo"]) for t in trocas}
    out: list[tuple[str, str, dict]] = []
    for cod, qtd in qtd_por_codigo.items():
        info = analisa_codigo(cod)
        if info is None or info[1] not in estoque_familia.LOTES_DE_VENDA:
            continue
        base, tag = info
        atual = _chave(cod)
        lido = estoque.leitura.codigos.get(atual)
        if lido is None:
            continue  # sem registro no Estoque: não sei
        final = ficou.get(atual, atual)
        if flex:
            ordem = [_chave(sku_alvo(cod, tag, _lote_flex()))]
        else:
            ordem = []
            prio = mapa.get(base)
            if prio and prio != tag:
                ordem.append(_chave(sku_alvo(cod, tag, prio)))
            ordem.append(atual)
            ordem += [i for i in estoque_familia.irmaos(cod) if i not in ordem]
        primeiro = next(
            (x for x in ordem if estoque.tem_peca(x, 0 if x == atual else int(qtd))), None
        )
        dados = {"codigo": cod, "quantidade": int(qtd)}
        if primeiro is not None:
            if primeiro != final and not estoque.recebe_pedidos(primeiro):
                armazem = (
                    estoque.leitura.codigos[primeiro].armazem
                    or f".{(onde_ficou(primeiro) or ('', '?'))[1]}"
                )
                out.append(
                    (
                        f"o armazém {armazem} tem peça, mas ainda não recebe pedidos",
                        AVISO_SO_NO_ESTOQUE,
                        {**dados, "armazem": armazem, "com_peca": primeiro},
                    )
                )
            continue
        if flex or final != atual:
            continue
        fora = sorted(
            {
                c.armazem
                for c in estoque.leitura.do_numero(lido.numero)
                if c.armazem in _ARMAZENS_FORA and estoque.tem_peca(c.sku, int(qtd))
            }
        )
        if fora:
            onde = " e no ".join(fora)
            verbo = "recebe" if len(fora) == 1 else "recebem"
            out.append(
                (
                    f"a peça está só no {onde}, que não {verbo} este pedido",
                    AVISO_SO_NO_CD,
                    {**dados, "armazens": fora},
                )
            )
    return out


def texto_do_observar(troca: dict, *, flex: bool) -> str:
    """M-706 item 6: "Observar · Prioridade .sp: trocaria dg054.ci → dg054.sp · nada foi trocado"
    (o pedido Flex: "Observar · Flex .sp: ..."). PURA."""
    if flex:
        tag = _lote_flex()
    else:
        tag = (onde_ficou(troca["alvo"]) or ("", "?"))[1]
    regra = "Flex" if flex else "Prioridade"
    troca_txt = f"{troca['antigo']} → {troca['alvo']}"
    return f"Observar · {regra} .{tag}: trocaria {troca_txt} · nada foi trocado"


def texto_da_recusa(trocas: Iterable[dict]) -> str:
    """M-706 item 3: "recusado: saldo insuficiente em dg054.sp". PURA."""
    alvos = ", ".join(dict.fromkeys(t["alvo"] for t in trocas))
    return f"recusado: saldo insuficiente em {alvos}"


def _recusa_por_saldo(exc: Exception) -> bool:
    """O Bling recusou o PUT por saldo insuficiente (erro 67)? É como a recusa chega: o
    `update_order` levanta `httpx.HTTPStatusError` (4xx) com o corpo do Bling,
    {"error": {"type", "message", "fields": [{"code": 67, "msg": ...}]}}."""
    if not isinstance(exc, httpx.HTTPStatusError) or _falha_passageira(exc):
        return False
    try:
        corpo = exc.response.json()
    except ValueError:
        return False
    erro = corpo.get("error") if isinstance(corpo, dict) else None
    if not isinstance(erro, dict):
        return False
    codigos = [erro.get("code")] + [
        f.get("code") for f in (erro.get("fields") or []) if isinstance(f, dict)
    ]
    return any(str(c).strip() == "67" for c in codigos if c is not None)


async def _avisar_do_estoque(
    session: AsyncSession,
    estoque: _Estoque,
    *,
    numero: str,
    bling_id: int,
    qtd_por_codigo: Mapping[str, int],
    trocas: list[dict],
    mapa: Mapping[str, str],
    flex: bool,
) -> None:
    """Os avisos dos itens 3 e 4 em ALTERAÇÕES (em Observar, com "Observar · " na frente)."""
    prefixo = "" if estoque.ligado else "Observar · "
    for texto, aviso, dados in _avisos_dos_itens(
        estoque, qtd_por_codigo=qtd_por_codigo, trocas=trocas, mapa=mapa, flex=flex
    ):
        await _avisar_no_pedido(
            session,
            estoque,
            numero=numero,
            bling_id=bling_id,
            texto=prefixo + texto,
            aviso=aviso,
            dados=dados,
        )


def _resumo_do_estoque(estoque: _Estoque) -> dict:
    return {
        "estoque_venda": "ligado" if estoque.completa else "incompleta",
        "trocas_estoque": list(estoque.trocas),
        "avisos_estoque": estoque.anotados,
    }


async def _observar_pelo_estoque(
    session: AsyncSession,
    numeros: list[str] | None,
    sombra: _Estoque,
    local: flex_local.LocalFlex,
) -> dict:
    """M-706 item 6 (Observar): antes da volta de sempre, a mesma volta pela regra nova, que só
    anota em ALTERAÇÕES o que trocaria (e os avisos dos itens 3 e 4). Nada vai ao Bling e nada
    mais se grava (`_SIMULANDO`); o registro das regras (M-360) não a vê. Num SAVEPOINT, e nunca
    levanta: a volta de sempre já está feita."""
    rodada = _RODADA.set(None)
    simulando = _SIMULANDO.set(True)
    try:
        async with session.begin_nested():
            # Cada linha de log desta volta sai marcada: ela não troca nada.
            with (
                structlog.contextvars.bound_contextvars(estoque_venda="observar"),
                flex_local.fixar(local),
                _lendo_do_estoque(sombra),
            ):
                resumo = await _aplicar_prioridade_estoque(session, numeros)
    except Exception as exc:  # noqa: BLE001
        logger.warning("prioridade_estoque_observar_falhou", erro=repr(exc)[:300])
        return {"erro": type(exc).__name__}
    finally:
        _SIMULANDO.reset(simulando)
        _RODADA.reset(rodada)
    return {
        "trocaria": resumo.get("trocaria", 0),
        "anotados": sombra.anotados,
        "adiados": resumo.get("adiados", []),
        "trocas_estoque": list(sombra.trocas),
    }


async def aplicar_prioridade_estoque(
    session: AsyncSession, numeros: list[str] | None = None
) -> dict:
    """`_aplicar_prioridade_estoque` com o local de saída do Flex (o lote para
    onde o pedido Flex vai) relido e FIXADO na rodada inteira.

    M-706: e com a leitura do Estoque de venda da volta (`_estoque_da_volta`). Desligado: tudo
    como antes, letra por letra. Ligado: a volta lê o Estoque (o resumo ganha `estoque_venda` e
    `trocas_estoque`). Observar: a volta que só anota (`observar` no resumo) e a de sempre."""
    local = await flex_local.carregar(forcar=True)
    with flex_local.fixar(local):
        estoque, sombra = await _estoque_da_volta(session)
    observar = None
    if sombra is not None:
        # Antes da volta de sempre: a regra nova decide sobre os mesmos pedidos que o Estoque leu
        # (depois, o pedido já trocado pela de sempre não bateria com a reserva lida).
        observar = await _observar_pelo_estoque(session, numeros, sombra, local)
    with flex_local.fixar(local):
        if estoque is None:
            summary = await _aplicar_prioridade_estoque(session, numeros)
        else:
            with _lendo_do_estoque(estoque):
                summary = await _aplicar_prioridade_estoque(session, numeros)
            summary.update(_resumo_do_estoque(estoque))
    if observar is not None:
        summary["observar"] = observar
    return summary


async def _aplicar_prioridade_estoque(
    session: AsyncSession, numeros: list[str] | None = None
) -> dict:
    """Aplica a troca de prioridade nos pedidos Em aberto.

    `numeros=None` = varre a janela dos últimos dias (sweep); lista = só
    esses pedidos (ganchos do enfileirar — o espelho bling_orders é
    atualizado NA MESMA sessão, então o `_pedidos_sem_estoque` logo depois
    já confere o SKU novo). Nunca levanta; commit é do caller.
    """
    summary = {
        "avaliados": 0,
        "trocados": 0,
        "sem_produto_alvo": 0,
        "sem_saldo_alvo": 0,
        "falhas": 0,
        "estoque_movimentos": 0,
        "estoque_falhas": 0,
        "sem_compensacao": 0,
    }
    if numeros is not None and not numeros:
        return summary
    # M-706: a leitura do Estoque de venda da volta (None = Desligado: tudo como antes) e a volta
    # de Observar que só anota.
    estoque = _ESTOQUE.get()
    simulando = estoque is not None and _SIMULANDO.get()
    substituir_item = bool(get_settings().prioridade_substitui_item)
    estoque_unico = bool(getattr(get_settings(), "prioridade_pedido_estoque_unico", True))
    flex_ligado = flex_config.pedido_no_sp()
    regras_ativas = get_settings().prioridade_regras == "ativo"
    mapa = await _mapa_prioridades(session)
    if not mapa and not estoque_unico and not flex_ligado and not regras_ativas and estoque is None:
        return summary  # ninguém preencheu Prioridade — no-op barato

    q = select(
        BlingOrder.numero,
        BlingOrder.bling_id,
        BlingOrder.item_codigo,
        BlingOrder.item_quantidade,
    ).where(
        BlingOrder.situacao == _SITUACAO_EM_ABERTO,
        BlingOrder.item_codigo.is_not(None),
        BlingOrder.bling_id.is_not(None),
    )
    # Sempre na mesma ordem (do pedido mais antigo para o mais novo): quem
    # chegou antes pega a peça do lote da prioridade primeiro, e o resultado da
    # rodada não depende da ordem em que o banco devolve as linhas.
    q = q.order_by(BlingOrder.numero, BlingOrder.item_index)
    if numeros is not None:
        q = q.where(BlingOrder.numero.in_(numeros))
    else:
        corte = datetime.now(UTC) - timedelta(days=_JANELA_DIAS)
        q = q.where(BlingOrder.data >= corte)
    rows = (await session.execute(q)).all()

    por_pedido: dict[str, list] = {}
    for r in rows:
        por_pedido.setdefault(r.numero, []).append(r)
    if not por_pedido:
        return summary
    if estoque is not None:
        # M-706 item 7: o código de um item sem registro no Estoque é "não sei".
        estoque.atuais = {_chave(r.item_codigo) for r in rows}
        _anotar("estoque", estoque)

    # Pedido Flex: regra própria, obrigatória (ver `_decidir_flex`). Sem
    # prioridade cadastrada e sem o pedido num estoque só, só ele tem o que
    # decidir — os outros nem consultam o Bling.
    flex: dict[str, _PedidoFlex] = {}
    do_local: frozenset = frozenset()
    tag_do_pedido: dict[str, flex_local.TagDaConta | None] = {}
    if flex_ligado:
        flex = await _pedidos_flex(session, por_pedido)
        flex_pedido_tag.anotar_previstas({n: pf.integration_id for n, pf in flex.items()})
        # Só o pedido Flex de conta cuja saída do Flex é no local vai para o
        # lote dele (Vinicius, 12/11/2026: as contas do ML com Flex saem de
        # Piracicaba). O de outra cidade — ou de conta que não se sabe — segue
        # como pedido normal: a peça não sai de São Bernardo.
        do_local = await flex_local.contas_do_local(session)
        # M-373: o gravado com a tag da conta vai para ela.
        da_conta = await flex_pedido_tag.gravadas(
            session, {pf.bling_id: pf.lote for pf in flex.values() if pf.existe}
        )
        liberadas = flex_config.contas()
        vai = {
            n
            for n, pf in flex.items()
            if da_conta.get(pf.bling_id, pf.integration_id in do_local)
            and pf.integration_id in liberadas
        }
        fora = sorted(flex.keys() - vai)
        if fora:
            summary["flex_outro_local"] = fora
            logger.info("prioridade_estoque_flex_outro_local", pedidos=fora)
            flex = {n: pf for n, pf in flex.items() if n in vai}
        com_tag = {n: pf.lote for n, pf in flex.items() if da_conta.get(pf.bling_id)}
        tags = await flex_pedido_tag.tags(session, {*com_tag.values()})
        tag_do_pedido = {n: tags[lote] for n, lote in com_tag.items()}
        if estoque is not None:
            # M-706 item 5: o armazém Flex da conta (coluna Flex de Cadastros › Contas).
            flex, tag_do_pedido = await _flex_pelo_estoque(
                session, flex, tag_do_pedido, da_conta, summary
            )
        # Pedido ML/Shopee recém-chegado sem o tipo de envio lido: pode ser
        # Flex — fica para a próxima rodada (o enfileirar também o segura).
        esperando = await _esperando_tipo_envio(
            session, [n for n in por_pedido if n not in flex], datetime.now(UTC)
        )
        if esperando:
            for n in sorted(esperando):
                summary.setdefault("adiados", []).append(n)
                summary.setdefault("adiados_envio", []).append(n)
                por_pedido.pop(n, None)
            logger.info("prioridade_estoque_esperando_tipo_envio", pedidos=sorted(esperando))
    # M-367: em "ativo", os pedidos que as regras por dia e horário decidem nesta volta.
    regras = None
    if regras_ativas:
        # Import tardio: prioridade_regras_robo importa este módulo.
        from app.services.prioridade_regras_robo import da_volta

        normais = {n: itens for n, itens in por_pedido.items() if n not in flex}
        regras = await da_volta(session, normais, mapa)
    if not mapa and not estoque_unico and estoque is None:
        por_pedido = {
            n: itens
            for n, itens in por_pedido.items()
            if n in flex or (regras is not None and n in regras.entradas)
        }
    if not por_pedido:
        return summary
    # Pedido Flex PRIMEIRO, todos, antes de qualquer pedido normal (a ordem
    # do número vale dentro de cada grupo): a regra dele é obrigatória, e um
    # pedido normal mais antigo com prioridade .sp pegaria a última peça de
    # São Bernardo que o Flex precisa — o normal pode sair do CI, o Flex não.
    por_pedido = dict(sorted(por_pedido.items(), key=lambda kv: kv[0] not in flex))
    # O .sp que os pedidos Flex sem peça precisam fica segurado para os
    # pedidos normais (ver `_reserva_flex`): os desta rodada entram no laço;
    # os de fora (o gancho do enfileirar só traz os seus) vêm do banco.
    reserva: Counter = Counter()
    if flex_ligado:
        reserva.update(await _reserva_flex_fora_da_rodada(session, set(por_pedido), do_local))
    # Pedido Flex reconhecido DEPOIS de entrar na fila da NF (o tipo de envio
    # chegou além da espera — ver `_esperando_tipo_envio`): não troca, avisa.
    flex_na_fila = await _na_fila_da_nf(session, [n for n in por_pedido if n in flex])

    client = await nf_emissao_gerar._bling_client_opt(session)
    if client is None:
        logger.warning("prioridade_estoque_sem_bling")
        return summary

    # SKUs de produto ativo no DaVinci (1 consulta ao banco por rodada): lote
    # irmão que não existe aqui não é consultado no Bling.
    if estoque is not None:
        # M-706: os armazéns do número são os códigos do Estoque (o `_buscar` diz quais recebem
        # pedidos); e as linhas de ALTERAÇÕES que os pedidos já têm.
        existentes = estoque.nos_armazens
        await _avisos_gravados(session, estoque, list(por_pedido))
    else:
        existentes = {
            _chave(sku)
            for (sku,) in (
                await session.execute(
                    select(Product.sku).where(Product.situacao == "A", Product.sku.is_not(None))
                )
            ).all()
        }

    # Cache alvo → resultado do Bling; o saldo em cache é DECREMENTADO a cada
    # troca planejada pra dois pedidos do mesmo tick não contarem a mesma peça.
    alvo_cache: dict[str, dict | None] = {}

    da_rodada = flex_local.atual()
    for numero, itens in por_pedido.items():
        if tag_do_pedido:  # M-373: no pedido gravado com a tag da conta, ela é o local
            flex_local.trocar(tag_do_pedido.get(numero) or da_rodada)
        bling_id = itens[0].bling_id
        # Mesmo SKU em mais de uma linha do pedido = soma as quantidades.
        qtd_por_codigo: dict[str, int] = {}
        for it in itens:
            cod = it.item_codigo
            qtd_por_codigo[cod] = qtd_por_codigo.get(cod, 0) + int(
                it.item_quantidade or 1
            )
        if estoque is not None and not simulando and numero in estoque.recusados:
            # M-706 item 3: o Bling já recusou o PUT deste pedido por saldo — não tenta de novo;
            # fica o código antigo (a conferência da NF decide).
            summary["recusado_antes"] = summary.get("recusado_antes", 0) + 1
            continue

        pf = flex.get(numero)
        descontos = _Descontos()
        faltas_flex: list[str] = []
        try:
            if tag_do_pedido.get(numero, da_rodada) is None:
                raise _ConsultaFalhouError("códigos sem tag no Flex")
            if pf is not None:
                # Pedido Flex: o mapa, o estoque único e os irmãos não entram.
                summary["flex_pedidos"] = summary.get("flex_pedidos", 0) + 1
                plano_flex = await _decidir_flex(
                    client, alvo_cache, qtd_por_codigo=qtd_por_codigo, mapa=mapa
                )
                faltas_flex = plano_flex["faltas"]
                trocas = plano_flex["trocas"]
                if (
                    not faltas_flex
                    and numero in flex_na_fila
                    and not all(flex_envio.item_no_sp(c) for c in qtd_por_codigo)
                ):
                    # A planilha da NF já saiu com o lote antigo: trocar agora
                    # deixaria a NF e o pedido com SKUs diferentes. Uma pessoa
                    # decide (troca à mão e refaz a NF, ou acerta o estoque).
                    # 07/12/2026: só quando o .sp COBRE — sem peça, vale o aviso
                    # "o .sp não cobre" (antes os dois se revezavam a cada
                    # rodada: 15 linhas na trilha do pedido 312990).
                    faltas_flex = [_falta_na_fila_da_nf()]
                    trocas = []
                else:
                    for chave, qtd in plano_flex["consumo"].items():
                        prod = alvo_cache.get(_chave(chave))
                        if prod and prod.get("stock") is not None:
                            descontos.descontar(prod, qtd)
            elif regras is not None and numero in regras.entradas:
                trocas = await regras.trocas(
                    client,
                    alvo_cache,
                    numero=numero,
                    bling_id=int(bling_id),
                    qtd_por_codigo=qtd_por_codigo,
                    estoque_unico=estoque_unico,
                    summary=summary,
                    descontos=descontos,
                    existentes=existentes,
                    reserva=dict(reserva),
                )
            else:
                trocas = await _decidir_pedido(
                    client,
                    alvo_cache,
                    numero=numero,
                    qtd_por_codigo=qtd_por_codigo,
                    mapa=mapa,
                    estoque_unico=estoque_unico,
                    summary=summary,
                    descontos=descontos,
                    existentes=existentes,
                    reserva=dict(reserva),
                )
        except _ConsultaFalhouError as exc:
            descontos.devolver()
            summary["consulta_falhou"] = summary.get("consulta_falhou", 0) + 1
            summary.setdefault("adiados", []).append(numero)
            logger.info("prioridade_estoque_pedido_adiado", pedido=numero, sku=str(exc))
            continue
        _anotar("pedido", numero, bling_id, qtd_por_codigo, trocas, pf is not None, reserva)
        if estoque is not None:
            # M-706 itens 3 e 4: o que a regra nova não trocou e por quê, em ALTERAÇÕES.
            await _avisar_do_estoque(
                session,
                estoque,
                numero=numero,
                bling_id=int(bling_id),
                qtd_por_codigo=qtd_por_codigo,
                trocas=trocas,
                mapa=mapa,
                flex=pf is not None,
            )

        if pf is not None and (faltas_flex or not trocas):
            # Nada a trocar no Bling: ou o .sp não cobre (aviso, e o pedido fica
            # no lote em que está — nunca vai para outro), ou já está todo no
            # .sp com peça (apaga o aviso de uma rodada anterior, se houver).
            no_sp = all(flex_envio.item_no_sp(c) for c in qtd_por_codigo)
            if faltas_flex:
                na_fila = faltas_flex == [_falta_na_fila_da_nf()]
                summary["flex_sem_sp"] = summary.get("flex_sem_sp", 0) + 1
                if na_fila:
                    summary["flex_na_fila_da_nf"] = summary.get("flex_na_fila_da_nf", 0) + 1
                reserva.update(_reserva_flex(qtd_por_codigo))
                logger.warning("prioridade_estoque_flex_sem_sp", pedido=numero, faltas=faltas_flex)
                await _flex_registrar(
                    session,
                    pf,
                    numero=numero,
                    no_sp=no_sp,
                    alerta=(
                        f"{ALERTA_FLEX_NA_FILA_DA_NF} e ele NÃO foi "
                        "trocado de lote: " + _falta_na_fila_da_nf()
                        if na_fila
                        else f"O .{_lote_flex()} não cobre este pedido Flex e ele NÃO foi trocado "
                        "de lote: "
                        + "; ".join(faltas_flex)
                    ),
                    faltas=faltas_flex,
                    acao="pedido_sem_sp",
                    resultado="pendente",
                    sku=", ".join(qtd_por_codigo),
                    na_fila_da_nf=na_fila,
                )
            else:
                await _flex_registrar(session, pf, numero=numero, no_sp=no_sp)
            continue

        # A trava só segura troca OPCIONAL (o lote atual atende): sair de lote
        # negativo nunca espera — senão o check de estoque do enfileirar mandaria
        # o pedido para Aguardando Cancelamento com peça no irmão. Pedido Flex
        # nunca espera: ir para o .sp é obrigação.
        if (
            trocas
            and pf is None
            and not any(t.get("necessaria") for t in trocas)
            and await _desfaz_troca_recente(session, numero, trocas)
        ):
            descontos.devolver()
            summary["anti_vai_e_volta"] = summary.get("anti_vai_e_volta", 0) + 1
            logger.info(
                "prioridade_estoque_anti_vai_e_volta",
                pedido=numero,
                trocas=[f"{t['antigo']} -> {t['alvo']}" for t in trocas],
            )
            continue

        if not trocas:
            continue
        necessaria = any(t.get("necessaria") for t in trocas)

        if simulando:
            # M-706 item 6 (Observar): a regra nova só anota; a peça fica dada até o fim da volta.
            for t in trocas:
                await _avisar_no_pedido(
                    session,
                    estoque,
                    numero=numero,
                    bling_id=int(bling_id),
                    texto=texto_do_observar(t, flex=pf is not None),
                    aviso=AVISO_OBSERVAR,
                    dados={"antes": t["antigo"], "depois": t["alvo"], "quantidade": t["qtd"]},
                )
            estoque.tomar(trocas)
            estoque.registrar(numero, trocas)
            _esquecer(alvo_cache, [t["antigo"] for t in trocas] + [t["alvo"] for t in trocas])
            summary["trocaria"] = summary.get("trocaria", 0) + len(trocas)
            continue

        try:
            order = await client.get_order(int(bling_id))
            body = build_observacoes_put_body(order, order.get("observacoes") or "")
            body["itens"], aplicadas = aplicar_trocas_nos_itens(
                body.get("itens") or [], trocas, substituir=substituir_item
            )
            if len(aplicadas) < len(trocas):
                # Espelho local não bate com o Bling (item trocado à mão?) — não
                # arrisca o PUT, nem pela metade (dividiria o pedido). Se sair do
                # lote era obrigação, o check de estoque do gancho leria o SKU
                # velho do espelho: fica para depois do próximo sync.
                descontos.devolver()
                if necessaria:
                    summary.setdefault("adiados", []).append(numero)
                logger.info(
                    "prioridade_estoque_espelho_divergente",
                    pedido=numero,
                    planejadas=len(trocas),
                    casaram=len(aplicadas),
                )
                continue
            # Registro humano da troca nas Observações do pedido — pedido do
            # Eduardo (28/08): "quando alterar, você tem que adicionar no
            # campo observação". compose_observacoes põe "dd/mm - " na frente
            # e não duplica a mesma linha no mesmo dia.
            nota = "; ".join(f"{t['antigo']} -> {t['alvo']}" for t in aplicadas)
            if pf is not None:
                linha = (
                    f"SKU trocado para o estoque {_lote_flex().upper()} (pedido Flex): {nota}"
                )
            else:
                unico = next(
                    (t["estoque_unico"] for t in aplicadas if t.get("estoque_unico")), None
                )
                onde = f" (pedido todo no estoque {unico.upper()})" if unico else ""
                linha = f"SKU trocado pela prioridade de estoque{onde}: {nota}"
            body["observacoes"] = compose_observacoes(order.get("observacoes"), linha)
            await client.update_order(int(bling_id), body)
            # Depois do PUT: o que o produto .sp receber do Bling a partir
            # daqui já traz a reserva deste pedido (ver flex_motor).
            trocado_em = datetime.now(UTC)
        except Exception as exc:  # noqa: BLE001 — PUT revalida a venda inteira
            descontos.devolver()
            if estoque is not None and _falha_passageira(exc):
                # M-706: sem reler, a peça do PUT que pode ter valido fica dada nesta volta.
                estoque.tomar(trocas, devolver=False)
            # Timeout/504 pode ter sido processado pelo Bling: o próximo pedido
            # da rodada relê o saldo em vez de confiar no desconto devolvido.
            _esquecer(alvo_cache, [t["antigo"] for t in trocas] + [t["alvo"] for t in trocas])
            if necessaria and _falha_passageira(exc):
                summary.setdefault("adiados", []).append(numero)
            summary["falhas"] += 1
            logger.warning(
                "prioridade_estoque_put_falhou",
                pedido=numero,
                erro=str(exc),
            )
            if estoque is not None and _recusa_por_saldo(exc):
                # M-706 item 3: recusado por saldo (erro 67) — fica o código antigo, a linha em
                # ALTERAÇÕES e o pedido não é tentado de novo.
                estoque.recusados.add(numero)
                summary["recusados_saldo"] = summary.get("recusados_saldo", 0) + 1
                logger.warning(
                    "prioridade_estoque_put_recusado_saldo",
                    pedido=numero,
                    bling=exc.response.text[:300],
                )
                await _avisar_no_pedido(
                    session,
                    estoque,
                    numero=numero,
                    bling_id=int(bling_id),
                    texto=texto_da_recusa(trocas),
                    aviso=AVISO_RECUSADO,
                    dados={"trocas": [f"{t['antigo']} -> {t['alvo']}" for t in trocas]},
                )
            if pf is not None:
                # A trilha guarda a tentativa: o pedido Flex ainda está fora do
                # .sp e a próxima rodada tenta de novo.
                await _flex_registrar(
                    session,
                    pf,
                    numero=numero,
                    no_sp=pf.no_sp,
                    alerta=pf.alerta,
                    acao="pedido_sp",
                    resultado="erro",
                    sku="; ".join(f"{t['antigo']} -> {t['alvo']}" for t in trocas),
                    erro=str(exc)[:500],
                )
            continue

        if estoque is not None:
            # M-706: a peça fica dada até o fim da volta; a troca vai no resumo (M-708).
            estoque.tomar(aplicadas)
            estoque.registrar(numero, aplicadas)
        _esquecer(alvo_cache, [t["antigo"] for t in aplicadas] + [t["alvo"] for t in aplicadas])
        _anotar("trocas", aplicadas)

        kits = [(t["antigo"], t["alvo"], int(t["qtd"])) for t in aplicadas if "+" in t["antigo"]]
        if kits and substituir_item:
            # Item novo = composição nova: o próprio Bling baixa o kit certo.
            # Compensar aqui baixaria DUAS vezes. O conferente
            # (prioridade_estoque_conferencia) olha o extrato depois da
            # etiqueta e compensa só se o Bling tiver baixado o kit velho.
            summary["sem_compensacao"] += 1
            kits = []
        if kits:
            # Um plano por pedido: kits que compartilham componente somam.
            mov = await compensar_estoque_kits(
                client, numero=numero, bling_id=int(bling_id), trocas=kits, cache=alvo_cache,
            )
            summary["estoque_movimentos"] += mov["ok"]
            summary["estoque_falhas"] += mov["falhas"]

        for t in aplicadas:
            valores: dict = {
                "item_codigo": t["alvo"],
                "item_produto_id": t["alvo_id"],
            }
            if t.get("alvo_nome"):
                valores["item_descricao"] = t["alvo_nome"]
            await session.execute(
                update(BlingOrder)
                .where(
                    BlingOrder.numero == numero,
                    BlingOrder.bling_id == int(bling_id),
                    BlingOrder.item_codigo == t["antigo"],
                )
                .values(**valores)
            )
            await record_margem_audit(
                session,
                acao="sku",
                pedido_bling=numero,
                bling_id=bling_id,
                sku=t["antigo"],
                valor_antigo=t["antigo"],
                valor_novo=t["alvo"],
                origem="prioridade_estoque",
                mudado_por=None,
            )
            # M-295 (02/12/2026): a troca feita pela prioridade do número aparece no painel do
            # pedido, em ALTERAÇÕES. As outras trocas deste robô seguem sem linha.
            tag = tag_da_prioridade(t, mapa, flex=pf is not None)
            if tag:
                await _registrar_alteracao(
                    session,
                    numero=numero,
                    bling_id=int(bling_id),
                    troca=t,
                    tag=tag,
                    quando=trocado_em,
                    order=order,
                )
            summary["trocados"] += 1
            logger.info(
                "prioridade_estoque_trocado",
                pedido=numero,
                de=t["antigo"],
                para=t["alvo"],
                flex=pf is not None,
            )

        if pf is not None:
            # O pedido Flex agora reserva no .sp: `no_sp` sai do saldo Flex da
            # família e o aviso de uma rodada anterior, se houver, apaga. Mesma
            # régua do shipment check (flex_envio.item_no_sp), que recalcula do
            # espelho a cada minuto — os dois concordam.
            novo_de = {t["antigo"]: t["alvo"] for t in aplicadas}
            finais = [novo_de.get(c, c) for c in qtd_por_codigo]
            summary["flex_trocados"] = summary.get("flex_trocados", 0) + 1
            no_sp_final = all(flex_envio.item_no_sp(c) for c in finais)
            await _flex_registrar(
                session,
                pf,
                numero=numero,
                no_sp=no_sp_final,
                alerta=None,
                acao="pedido_sp",
                resultado="ok",
                sku=nota,
                sp_em=trocado_em if no_sp_final else None,
            )

    return summary


async def prioridade_estoque_sweep() -> dict:
    """Sweep próprio (cron do worker): sessão e commit próprios, serializado
    por advisory lock transacional — dois workers nunca varrem juntos."""
    vistos: list[tuple] | None = None if get_settings().prioridade_regras == "desligado" else []
    marca = _RODADA.set(vistos)
    try:
        async with session_scope() as session:
            got = (
                await session.execute(
                    text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                    {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
                )
            ).scalar()
            if not got:
                return {"skipped": "lock_busy"}
            summary = await aplicar_prioridade_estoque(session)
    finally:
        _RODADA.reset(marca)
    if vistos:
        await _observar_regras(vistos)
    return summary


async def _observar_regras(vistos: list[tuple]) -> None:
    """M-360: com as trocas gravadas e a trava da rodada solta. Nunca levanta."""
    try:
        # Import tardio: prioridade_regras_robo importa este módulo.
        from app.services.prioridade_regras_robo import observar

        async with asyncio.timeout(_OBSERVAR_S):
            await observar(vistos)
    except Exception as exc:  # noqa: BLE001 — o registro não pode derrubar a rodada
        logger.warning("prioridade_regras_observar_falhou", erro=repr(exc)[:300])
