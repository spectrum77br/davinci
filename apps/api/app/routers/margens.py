"""Margens — per-order margin rows with approval status."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin, require_permission
from app.models import (
    BlingOrder,
    Integration,
    IntegrationPlatform,
    MargemAudit,
    MargemSaldoManual,
    Margens,
    User,
    UserRole,
)
from app.schemas.margens import (
    ALLOWED_STATUS,
    MargensMarketplaceOut,
    MargensMarketplacePage,
    MargensOut,
    MargensPatch,
    SaldoRaioXItem,
    SaldoRaioXOut,
)
from app.security.cipher import decrypt_json
from app.services import custo_do_estoque
from app.services.bling_situacoes import (
    SITUACAO_CANCELADO,
    SITUACOES_ENVIADO_ETIQUETA_STR,
)
from app.services.liberacao_em_aberto import Andamento, liberar_para_em_aberto
from app.services.margem_audit import record_margem_audit
from app.services.margem_xlsx import build_margem_xlsx
from app.services.marketplaces.bling import BlingClient
from app.services.pedido_situacao_historico import ROBO_MARGEM, quem_fez
from app.services.produto_regras import sku_base_sql
from app.services.rentabilidade_xlsx import build_rentabilidade_xlsx
from app.services.verificar_margem import (
    SNAPSHOT_TABLE as _VERIFICAR_MARGEM_TABLE,
)
from app.services.verificar_margem import (
    espelhar_decisao_silent as _espelhar_decisao_silent,
)
from app.services.verificar_margem import (
    patch_financials_for_item_silent as _patch_verificar_margem_financials_silent,
)
from app.services.verificar_margem import (
    patch_status_for_pedido_silent as _patch_verificar_margem_status_silent,
)
from app.services.verificar_margem import (
    qualified_table as _qualified_table,
)
from app.services.verificar_margem import (
    rebuild_all as _rebuild_verificar_margem,
)
from app.services.verificar_margem import (
    refresh_for_pedido as _refresh_verificar_margem_for_pedido,
)
from app.services.verificar_margem import (
    travar_pedido as _travar_pedido,
)
from app.worker_pool import get_arq_financials_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/margens", tags=["margens"])
_BLING_ORDERS_TABLE = _qualified_table("bling_orders")
_STORES_TABLE = _qualified_table("stores")
_SITUACAO_BLING_TABLE = _qualified_table("situacao_bling")
_PRICING_ACCOUNTS_TABLE = _qualified_table("pricing_accounts")
_SEGMENTS_TABLE = _qualified_table("segments")

# Situações que compõem a rentabilidade (Em aberto / Em andamento / Entregue),
# mesmas da rotina diária `rentabilidade_valuation.py`.
_RENT_SITUACOES_SQL = "('6', '15', '83953')"

SITUACAO_APROVADO = 6
SITUACAO_ATENDIDO = 9
SITUACAO_REPROVADO = 83955
SITUACAO_AGUARDANDO_DEVOLUCAO = 83957

# Situações em que uma divergência de saldo é triada (vira "saldo divergente").
# 6 = "Em aberto" (pré-faturamento) + as de etiqueta gerada: 21 = "Em digitação"
# (canônica desde 03/09/2026) e 83965 = "Enviado Etiqueta" (legado) — fonte
# única em services/bling_situacoes. Tupla de strings porque
# bling_orders.situacao é text.
_SITUACOES_SALDO_DIVERGENTE = (str(SITUACAO_APROVADO), *SITUACOES_ENVIADO_ETIQUETA_STR)
_SITUACOES_SALDO_DIVERGENTE_IN = ", ".join(f"'{s}'" for s in _SITUACOES_SALDO_DIVERGENTE)

# Situações "em triagem" — o que a aba Margem MOSTRA por padrão (Eduardo,
# 03/09: "em margem é para aparecer somente os com situação em aberto e
# enviado etiqueta" — hoje situação 21 Em digitação, ou 83965 legado).
# Entregue/Resolvido/Problemas etc. saem da lista: a venda já andou, margem
# ali não é mais decisão. Exceção: pedido segurado pelo robô
# (83955 com 'Pendente' gravado) continua visível — senão ninguém consegue
# aprová-lo/reprová-lo. Usado pela listagem (situacao=triagem, o default) e
# pelo Informar; "Buscar pedido" ignora (acha qualquer situação).
#
# Recorte de idade (Eduardo 03/09 à tarde: "aparece somente os em aberto e
# os em digitação que virou recente, os antigos não precisam"): com 21 na
# triagem, rascunhos "Em digitação" de MAIO (quantidade -1, sem conta) voltaram
# à aba. Pedido em triagem com mais de _TRIAGEM_DIAS de data fica de fora —
# ninguém vai decidir margem dele. O segurado pelo robô não tem recorte.
_TRIAGEM_DIAS = 30
# Sem data (não deveria acontecer) conta como recente — nunca esconder por
# falta de informação.
_RECENTE_SQL = (
    f"COALESCE((v.data AT TIME ZONE 'America/Sao_Paulo')::date, CURRENT_DATE)"
    f" >= CURRENT_DATE - {_TRIAGEM_DIAS}"
)
_SITUACAO_TRIAGEM_SQL = (
    f"((v.situacao IN ({_SITUACOES_SALDO_DIVERGENTE_IN})"
    f"  AND {_RECENTE_SQL})"
    f" OR (v.situacao = '{SITUACAO_REPROVADO}' AND v.bling_status_margem = 'Pendente'))"
)
_SITUACAO_FILTERS = ("triagem", "all")
_SP_TZ = ZoneInfo("America/Sao_Paulo")

# "Needs attention" flag — rows the user must triage. Three independent triggers:
#   1) margin below the configured minimum
#   2) seller paid more shipping than the listing/ad freight value
#   3) Bling-computed net diverges from marketplace net by more than R$0,01
# Rows that don't trigger any of these are treated as auto-approved in the UI
# (status filter "Pendente" hides them; "Aprovado" includes them).
# Frete Plataforma (per-item) — mirrors what the UI displays in that column.
# Used both in the SELECT (as `frete_plataforma`) and in the Frete Resultado
# computation, so the filter and the displayed values stay in sync.
# For Shopee, evento_freight can be negative (final_shipping_fee < 0 when the
# buyer pays for shipping — Shopee credits the seller). We floor at 0 because
# a credit is not a "frete plataforma" cost. NULL is preserved (= no financial
# synced yet), so the cell stays blank instead of showing 0.
_FRETE_PLATAFORMA_SQL = (
    "CASE "
    "WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'shopee' "
    "THEN CASE WHEN v.evento_freight IS NULL THEN NULL "
    "          ELSE GREATEST(v.evento_freight * v.item_proportion, 0::numeric) END "
    # Amazon MFN: evento_freight vem do breakdown MFNPostageFee (negativo =
    # débito da etiqueta), gravado em _fetch_amazon. Invertemos o sinal para
    # exibir como custo; GREATEST corta créditos eventuais, como na Shopee.
    "WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'amazon' "
    # 'pending' = pedido ainda sem transação na Amazon (não enviado) — célula
    # em branco, não R$0,00; o retry preenche quando a etiqueta for cobrada.
    "THEN CASE WHEN v.evento_freight IS NULL OR v.financeiro_status = 'pending' THEN NULL "
    "          ELSE GREATEST(-v.evento_freight * v.item_proportion, 0::numeric) END "
    # TikTok: evento_freight = shipping_cost_amount do settlement (negativo =
    # frete líquido pago pelo seller; 0 = TikTok subsidiou tudo — R$0,00 é
    # informação real, não célula vazia). Settlement só sai dias após a
    # entrega, então 'pending' fica em branco até o TikTok postar o statement.
    "WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'tiktok' "
    "THEN CASE WHEN v.evento_freight IS NULL OR v.financeiro_status = 'pending' THEN NULL "
    "          ELSE GREATEST(-v.evento_freight * v.item_proportion, 0::numeric) END "
    "ELSE v.marketplace_frete_real_cobrado_item "
    "END"
)
# Frete Anuncio is intentionally not prorated: the listing/ad freight quote is
# attached to each product row at full value, even when the order has multiple
# items.
_FRETE_ANUNCIO_SQL = "v.evento_frete_anuncio"

# Frete Resultado (per-item) = Frete Plataforma − Frete Anuncio.
# Positive means the marketplace charged more than the listing/ad quote.
_FRETE_RESULTADO_SQL = f"(({_FRETE_PLATAFORMA_SQL}) - ({_FRETE_ANUNCIO_SQL}))"

# Versões de EXIBIÇÃO (2026-08-31): pedido do Eduardo — as células de Frete
# precisam estar SEMPRE populadas, nunca "—". COALESCE(…, 0) só na camada de
# exibição: R$0,00 = "nada cobrado até agora" e a célula atualiza sozinha
# quando o financeiro chegar (Amazon: no envio; TikTok: no settlement).
# As regras internas continuam nas versões estritas com NULL — pedido sem
# financeiro NÃO dispara motivo de divergência de frete (_ATTENTION_FRETE_SQL)
# nem grava 0 de custofrete no Bling (apply_saldo, linha ~857).
_FRETE_PLATAFORMA_DISPLAY_SQL = f"COALESCE({_FRETE_PLATAFORMA_SQL}, 0::numeric)"
_FRETE_ANUNCIO_DISPLAY_SQL = f"COALESCE({_FRETE_ANUNCIO_SQL}, 0::numeric)"
_FRETE_RESULTADO_DISPLAY_SQL = (
    f"(({_FRETE_PLATAFORMA_DISPLAY_SQL}) - ({_FRETE_ANUNCIO_DISPLAY_SQL}))"
)

# Saldo "Bling" = líquido gravado no Bling (valor_base − frete − taxa). É a base
# do Saldo Efetivo. Como a edição inline grava valorbase/zera taxa/frete no
# snapshot (patch_financials_for_item), esta expressão recalcula sozinha após
# editar — por isso o Efetivo é ancorado no Bling e não no líquido do
# marketplace (que o patch não toca, ficando stale).
_SALDO_BLING_SQL = (
    "(v.bling_valorbase_item"
    " - COALESCE(v.bling_custofrete_item, 0)"
    " - COALESCE(v.bling_taxacomissao_item, 0))"
)

# Ajuste por item: SÓ o reembolso entra no Saldo Efetivo. O `prejuizo` da tabela
# refunds é referência visual (base pra abrir o chamado de reembolso) e NUNCA
# desconta do saldo/margem — inclusive porque o frete que o prejuizo de Logística
# representa já está embutido no líquido do Bling (valor_base − frete − taxa), e
# descontá-lo de novo contaria duas vezes. `v.ajustes` já é a soma dos reembolsos que
# contam (os da tabela antiga e os lançados por Pedidos › Reembolsos, sem repetir: a view
# vw_reembolsos_que_contam, migration 0657) * item_proportion, e pode ser + ou −.
# (NÃO usar v.saldo_final − saldo_plataforma: esse delta embute −prejuizo.)
_REEMBOLSO_DELTA_SQL = "v.ajustes"

# Saldo Final ancorado no Bling = Saldo Efetivo (Bling) + reembolso.
# Recalcula após edição (o snapshot mantém ajustes, então o delta é estável, e
# _SALDO_BLING_SQL reflete o valor recém-gravado).
_SALDO_FINAL_BLING_SQL = (
    f"({_SALDO_BLING_SQL} + COALESCE({_REEMBOLSO_DELTA_SQL}, 0))"
)

# Margem OFICIAL dos gatilhos (margem baixa / Condição Especial) = margem
# sobre o líquido REAL da plataforma (v.marketplace_margem, view 0045).
# EXCEÇÃO AMAZON (Vinicius, 15/09): a Amazon só publica as taxas do pedido
# 3-4 dias DEPOIS do envio (marketplace_financials.AMAZON_AGUARDANDO_POSTAGEM),
# então em triagem (Em aberto) o líquido real de um pedido Amazon NUNCA
# existe. Resultado: todo pedido Amazon caía em "aguardando saldo da
# plataforma", o robô o segurava no Bling e alguém aprovava na mão (13
# pedidos em 8 dias, todos liberados a mão; caso 297371). Sem repasse, a
# margem da Amazon é a do Saldo Efetivo — que na Amazon é a âncora Bling
# (valor_base − frete − taxa + reembolso, sobre o custo): o mesmo número da
# coluna Margem da aba e o mesmo critério da edição do Saldo Efetivo
# (clears_minimum). Quando o real chega (pós-envio, já fora da triagem) ele
# vence pelo COALESCE.
# MAGALU (30/09): mesma regra, por outro motivo — o DaVinci NÃO tem adaptador
# financeiro da Magalu (marketplace_financials.SUPPORTED_PLATFORMS só tem
# Shopee/ML/Amazon/TikTok; o snapshot grava "financial adapter not implemented
# for magalu"), então o líquido real NUNCA chega e todo pedido Magalu era
# segurado por "aguardando saldo da plataforma" (3 de 3 em setembro; caso
# 299836, margem Bling 193%). Sem repasse, decide pela âncora Bling como a
# Amazon. AliExpress/etc. continuam aguardando o repasse (_ATTENTION_SALDO_SQL,
# ramo a). Se um dia existir adaptador da Magalu, o real vence pelo COALESCE.
# TEMU (04/11): mesmo caso da Magalu, sem adaptador financeiro. O saldo nunca
# chega e o pedido ficava segurado até alguém aprovar na mão (305821, 305980).
_PLATAFORMAS_MARGEM_SEM_REPASSE_IN = "('amazon', 'magalu', 'temu')"
_MARGEM_SEM_REPASSE_SQL = (
    "COALESCE(v.plataforma_bling, v.plataforma_financeiro, '') "
    f"IN {_PLATAFORMAS_MARGEM_SEM_REPASSE_IN}"
)
_MARGEM_EFETIVA_BLING_SQL = (
    "(CASE WHEN COALESCE(v.bling_custo_produtos, 0) > 0"
    f"       AND {_SALDO_FINAL_BLING_SQL} IS NOT NULL"
    f"      THEN ({_SALDO_FINAL_BLING_SQL} - v.bling_custo_produtos)"
    "           / v.bling_custo_produtos"
    "      ELSE NULL::numeric END)"
)
_MARGEM_OFICIAL_SQL = (
    "COALESCE(v.marketplace_margem,"
    f" CASE WHEN {_MARGEM_SEM_REPASSE_SQL} THEN {_MARGEM_EFETIVA_BLING_SQL} END)"
)
# Lucro na mesma âncora — só pras mensagens Threema (auto-hold e Informar).
_LUCRO_OFICIAL_SQL = (
    "COALESCE(v.marketplace_lucro,"
    f" CASE WHEN {_MARGEM_SEM_REPASSE_SQL}"
    f"      THEN ({_SALDO_FINAL_BLING_SQL} - v.bling_custo_produtos) END)"
)

# Condição especial do PRODUTO (M-74, 26/11/2026; Produtos 2, migration 0516): período pela data
# do pedido (fuso SP, inclusivo) e piso, pela numeração sem a tag de envio do SKU vendido (v.sku →
# sku_base, com a lista "Tag de envio" lida uma vez por consulta: dg019.ra → dg019; kit
# dg019.ra+a020.ra → dg019+a020; b001.12.sp → b001.12). Se o produto tem condição no dia do
# pedido, decide ela, com o piso dela (sem piso, aprova qualquer margem). Vale também para a coluna
# `data_especial` (selo "especial"), o recálculo do Saldo Efetivo (clears_minimum) e, por import,
# o robô que segura.
# M-499 (05/12/2026): a Condição Especial do SEGMENTO (segment_special_dates, cadastrada só na aba
# Segmentos) deixou de existir; antes ela valia quando o produto não tinha condição no dia. Agora o
# produto sem Condição de venda (o nome na tela) no dia do pedido não tem condição nenhuma.
_PRODUTO_CONDICOES_TABLE = _qualified_table("produto_condicoes_especiais")
_PRODUTO_CONDICAO_NO_DIA_SQL = (
    f" SELECT 1 FROM {_PRODUTO_CONDICOES_TABLE} pc"  # noqa: S608 — sem input do usuário
    f" WHERE pc.sku_base = {sku_base_sql('v.sku')}"
    "   AND (v.data AT TIME ZONE 'America/Sao_Paulo')::date"
    "       BETWEEN pc.pedido_de AND pc.pedido_ate"
)
_MARGEM_DATA_ESPECIAL_SQL = (
    f"EXISTS ({_PRODUTO_CONDICAO_NO_DIA_SQL}"
    f" AND (pc.piso IS NULL OR {_MARGEM_OFICIAL_SQL} >= pc.piso))"
)

# Mínima do item (M-497, 05/12/2026 — o dono: "a margem mínima deverá ser calculada com base
# nos preços que estão na tabela de preços contas. O sistema acha o centro de custo do produto e
# compara com a margem que a conta tem estabelecida"). Calculada NA LEITURA, em FRAÇÃO
# (0,25 = 25%), com a categoria de venda (pricing_leaf_segment_id) e a conta
# (pricing_account_id) da cópia:
#   a) categoria com "Obedece a margem mínima" DESMARCADA → 0 (com ou sem conta): aprova até 0%;
#      abaixo disso fica Pendente;
#   b) categoria marcada → Margem mínima (%) da conta ÷ 100 (25,00 → 0,25; 0,00 → 0, não vazio);
#   c) o resto — sem categoria de venda; em (b), sem conta ou com a Margem mínima da conta vazia;
#      categoria ou conta apagada (a linha some da tabela, a subconsulta volta vazia) — VAZIA.
#      M-506 (05/12/2026): até aqui (c) usava a mínima de antes (v.margem_minima: produto,
#      categoria, Queima de estoque do código z, 9%) como reserva. O dono: "Não liberar e informar
#      o porquê não está liberando" e "todos os produtos deverão estar com categoria de venda,
#      centro de custo correto". A reserva saiu: a mínima antiga não decide mais nada (a coluna da
#      view e da cópia ficam como estão) e o item de (c) ganha um motivo (_MOTIVO_SEM_MINIMA_SQL),
#      que o deixa em margem baixa com qualquer margem (_ATTENTION_MARGEM_SQL).
# Mínima vazia ⇔ item com motivo (os mesmos três casos).
# Subconsultas escalares pela chave primária, só com o alias `v` — vale em qualquer consulta da
# cópia (lista, Excel, robô, reavaliação, Informar, Vigia, painel do Atendimento).
_MARGEM_MINIMA_SQL = (
    "(SELECT CASE WHEN mm_seg.obedece_margem_minima IS FALSE THEN 0::numeric"  # noqa: S608
    "             ELSE (SELECT mm_pa.margem_minima_pct / 100"
    f"                  FROM {_PRICING_ACCOUNTS_TABLE} mm_pa"
    "                   WHERE mm_pa.id = v.pricing_account_id) END"
    f"  FROM {_SEGMENTS_TABLE} mm_seg"
    "  WHERE mm_seg.id = v.pricing_leaf_segment_id)"
)

# Motivo do item sem mínima (M-506, 05/12/2026): o primeiro que valer, com a categoria de venda
# (pricing_leaf_segment_id) e a conta (pricing_account_id) da cópia —
#   sem_categoria: sem categoria de venda, ou a categoria foi apagada;
#   sem_conta:     categoria com "Obedece a margem mínima" marcada e sem conta (ou conta apagada);
#   sem_minima:    categoria marcada, conta achada e a Margem mínima (%) da conta vazia.
# Categoria desmarcada nunca tem motivo (a mínima é 0); conta com 0,00 também não (0 é número).
# Vazio (NULL) = o item tem mínima. A frase (_MOTIVO_SEM_MINIMA_FRASE_SQL) é a que vai para a API
# (motivo_sem_minima), o recado das Observações, o Threema, o Informar, o Vigia e o painel do
# Atendimento — escrita aqui, uma vez, para todos dizerem o mesmo.
_MOTIVO_SEM_MINIMA_DE = (
    " FROM (SELECT 1) ms_um"
    f" LEFT JOIN {_SEGMENTS_TABLE} ms_seg ON ms_seg.id = v.pricing_leaf_segment_id"
    f" LEFT JOIN {_PRICING_ACCOUNTS_TABLE} ms_pa ON ms_pa.id = v.pricing_account_id"
)
_MOTIVO_SEM_MINIMA_SQL = (
    "(SELECT CASE WHEN ms_seg.id IS NULL THEN 'sem_categoria'"  # noqa: S608
    "             WHEN ms_seg.obedece_margem_minima IS FALSE THEN NULL"
    "             WHEN ms_pa.id IS NULL THEN 'sem_conta'"
    "             WHEN ms_pa.margem_minima_pct IS NULL THEN 'sem_minima' END"
    f"{_MOTIVO_SEM_MINIMA_DE})"
)
# "Conta da tela Margem": a mesma da coluna Conta da tela e do Excel (margem_xlsx._conta) — a
# conta da Tabela de Preços com o tipo do anúncio, ou a loja quando a linha não tem conta.
_CONTA_DA_TELA_SQL = (
    "(CASE WHEN COALESCE(v.pricing_account_name, '') = ''"
    "      THEN COALESCE(NULLIF(btrim(v.loja_nome), ''), '—')"
    "      WHEN v.pricing_account_listing_type ~* 'premium'"
    "      THEN v.pricing_account_name || ' premium'"
    "      WHEN v.pricing_account_listing_type ~* 'cl[aá]ss?ico'"
    "      THEN v.pricing_account_name || ' clássico'"
    "      WHEN COALESCE(v.pricing_account_listing_type, '') <> ''"
    "      THEN v.pricing_account_name || ' ' || v.pricing_account_listing_type"
    "      ELSE v.pricing_account_name END)"
)
# Centro de custo = a raiz da árvore de segmentos da categoria de venda (Celular, Eletro, Mala).
_CENTRO_DE_CUSTO_SQL = (
    "(WITH RECURSIVE ms_sobe(id, parent_id, name, nivel) AS ("  # noqa: S608
    f"   SELECT s.id, s.parent_id, s.name, 0 FROM {_SEGMENTS_TABLE} s WHERE s.id = ms_seg.id"
    "   UNION ALL"
    "   SELECT p.id, p.parent_id, p.name, ms_sobe.nivel + 1"
    f"  FROM {_SEGMENTS_TABLE} p JOIN ms_sobe ON p.id = ms_sobe.parent_id"
    "   WHERE ms_sobe.nivel < 20)"
    " SELECT ms_sobe.name FROM ms_sobe WHERE ms_sobe.parent_id IS NULL LIMIT 1)"
)
_MOTIVO_SEM_MINIMA_FRASE_SQL = (
    "(SELECT CASE"  # noqa: S608
    "   WHEN ms_seg.id IS NULL"
    "   THEN 'produto ' || COALESCE(NULLIF(btrim(v.sku), ''), '—')"
    "        || ' sem categoria de venda na tela Vendas'"
    "   WHEN ms_seg.obedece_margem_minima IS FALSE THEN NULL"
    "   WHEN ms_pa.id IS NULL"
    f"  THEN 'loja ' || {_CONTA_DA_TELA_SQL}"
    "        || ' sem conta ligada em Vendas › Contas para a categoria '"
    f"       || COALESCE({_CENTRO_DE_CUSTO_SQL}, '—') || ' › ' || ms_seg.name"
    "   WHEN ms_pa.margem_minima_pct IS NULL"
    f"  THEN 'conta ' || {_CONTA_DA_TELA_SQL}"
    f"       || ' (' || COALESCE({_CENTRO_DE_CUSTO_SQL}, '—') || ')'"
    "        || ' sem Margem mínima em Vendas › Contas' END"
    f"{_MOTIVO_SEM_MINIMA_DE})"
)


def motivo_sem_minima(row: object) -> dict | None:
    """{codigo, frase} do item sem mínima (M-506), lido das colunas `motivo_codigo` e
    `motivo_frase` de uma linha; None quando o item tem mínima."""
    codigo = getattr(row, "motivo_codigo", None) if row is not None else None
    if not codigo:
        return None
    return {"codigo": str(codigo), "frase": str(getattr(row, "motivo_frase", None) or "")}

# Margem baixa = margem abaixo da mínima configurada. Pedidos em "Aguardando
# Devolução" (situação 83957) são excluídos: a venda está em processo de
# devolução, então margem baixa ali não é algo a triar. IS DISTINCT FROM
# preserva linhas com situacao NULL (continuam contando como margem baixa).
# A Condição de venda do produto (bloco acima) suspende o gatilho no período.
# Margem = _MARGEM_OFICIAL_SQL: real da plataforma; Amazon sem repasse →
# âncora Bling (bloco acima). Mínima = _MARGEM_MINIMA_SQL (M-497), sem arredondar.
# M-506 (05/12/2026): o item com motivo (_MOTIVO_SEM_MINIMA_SQL: sem categoria, sem conta ou sem
# Margem mínima na conta) é margem baixa com QUALQUER margem oficial, inclusive vazia — a linha
# fica Pendente, o robô segura, a reavaliação não solta e o Saldo Efetivo não aprova. A Condição
# de venda do produto suspende este ramo como suspende o outro (sem piso libera; com piso, margem
# vazia ou abaixo do piso segura — o EXISTS volta falso, nunca vazio). Toda a expressão é
# verdadeiro/falso, nunca NULL (o NOT dos filtros "Aprovado" depende disso).
_ATTENTION_MARGEM_SQL = (
    f"(v.situacao IS DISTINCT FROM '{SITUACAO_AGUARDANDO_DEVOLUCAO}' "
    f" AND (({_MARGEM_OFICIAL_SQL} IS NOT NULL AND ({_MARGEM_MINIMA_SQL}) IS NOT NULL "
    f"       AND {_MARGEM_OFICIAL_SQL} < ({_MARGEM_MINIMA_SQL})) "
    f"      OR ({_MOTIVO_SEM_MINIMA_SQL}) IS NOT NULL) "
    f" AND NOT {_MARGEM_DATA_ESPECIAL_SQL})"
)
_ATTENTION_FRETE_SQL = (
    f"(({_FRETE_ANUNCIO_SQL}) IS NOT NULL AND {_FRETE_RESULTADO_SQL} > 0)"
)
# ML, Shopee e TikTok: o saldo da PLATAFORMA é a fonte da verdade — pedido do
# Eduardo em três tempos (01/09): manhã, "o saldo efetivo do ML e da Shopee
# podem ser SEMPRE da plataforma... e daí esses pedidos já somem daqui";
# tarde, "o TikTok disponibiliza já o saldo da plataforma e o frete, mesma
# coisa" e "você aprovou usando o saldo do Bling, [não] o da plataforma";
# noite, "está aprovando tudo até com margem negativa — o saldo efetivo deixe
# sempre em branco, retirar a projeção, sempre pegar a da plataforma, e o
# frete tbm". A projeção ≈ (que preenchia o Efetivo enquanto o líquido real
# não sincronizava) aprovava às cegas: a margem oficial (v.marketplace_margem,
# view 0045) só existe com líquido REAL — sem real, nenhum gatilho disparava
# e a linha caía no default "Aprovado" mesmo com a margem projetada exibida
# negativa (01/09: 5 TikTok + 1 Shopee "Em aberto" nesse limbo, 2 abaixo da
# mínima). Regra atual: o Efetivo é o líquido REAL da plataforma ou fica EM
# BRANCO (nunca projeção, nunca o Bling), e enquanto estiver em branco a
# linha fica Pendente por "aguardando saldo da plataforma"
# (_ATTENTION_SALDO_AGUARDANDO_SQL) — SÓ na aba: o robô auto-hold NÃO segura
# por esse motivo (o ruído dos 13 pedidos saudáveis segurados em 01/09 era
# isso). Quando o real sincroniza (ML/Shopee: minutos-horas; TikTok:
# settlement dias após a entrega), a linha aprova sozinha ou cai para "margem
# baixa". "Divergente" segue não existindo aqui (vale a plataforma). Amazon
# fica FORA desta lista (âncora no Bling); desde 15/09 líquido NULL não a
# segura — ver _MARGEM_OFICIAL_SQL. COALESCE(…,'')
# preserva os gatilhos para linhas com plataforma NULL.
_PLATAFORMAS_SALDO_CONFIAVEL_IN = "('ml', 'shopee', 'tiktok')"
_SALDO_PLATAFORMA_CONFIAVEL_SQL = (
    "COALESCE(v.plataforma_bling, v.plataforma_financeiro, '') "
    f"IN {_PLATAFORMAS_SALDO_CONFIAVEL_IN}"
)

# Saldo MANUAL (Eduardo, 03/09: "coloque a opção de preencher manualmente tbm,
# esta automatico mas e bom dar pra preencher na mao tbm"). Vale SÓ para
# ML/Shopee/TikTok enquanto o líquido REAL da plataforma não sincroniza (a
# célula "—" do print). O valor digitado preenche o vazio; quando o real chega,
# ele VENCE o manual (COALESCE(real, manual) no _SALDO_EFETIVO_SQL) — a regra
# de 01/09 ("sempre pegar a da plataforma", sem projeção e sem Bling) continua:
# manual não é projeção nem Bling, é GENTE digitando de propósito. Subquery
# escalar (grão de item, PK) em vez de JOIN para funcionar em qualquer query
# que tenha o alias `v` (listagem, count, triagem, informar, auto-hold).
_SALDO_MANUAL_TABLE = _qualified_table("margem_saldo_manual")
_SALDO_MANUAL_SQL = (
    # tabela de _qualified_table, sem input do usuário
    f"(SELECT msm.valor FROM {_SALDO_MANUAL_TABLE} msm "  # noqa: S608
    "WHERE msm.bling_order_item_id = v.bling_order_item_id)"
)
# "Saldo divergente" — restrito a pedidos em situação 6, 21 ou 83965 (legado)
# (só esses contam para triagem), com saldo_base do Bling presente, FORA de
# ML/Shopee/TikTok (isentas — ver bloco acima), e que satisfaçam UMA das
# condições:
#   a) Plataforma AINDA NULA (financeiro não reconciliado) → não auto-aprovar
#      antes de bater o repasse real do marketplace. Marketplaces como Amazon
#      liquidam ~1-2 semanas após a entrega, então o pedido fica "divergente"
#      (não resolvido) até o settlement chegar — aí vira mismatch (b) ou some.
#      EXCEÇÃO Amazon (15/09): lá o repasse só existe DEPOIS do envio, então
#      líquido NULL nunca resolveria em triagem — não é pendência; a margem
#      decide pela âncora Bling (_MARGEM_OFICIAL_SQL). A divergência (b)
#      continua valendo quando o real existir. O ramo (b) exige líquido
#      presente de forma explícita: ABS(NULL) > 0,01 é NULL em SQL, e um
#      NULL aqui tirava a linha das DUAS abas (NOT NULL também é NULL).
#   b) Divergência real: |saldo_bling − saldo_plataforma| > R$0,01.
# O alerta visual da UI continua exigindo Plataforma != null (não há o que
# comparar quando nula): margem.vue saldoDivergente() = saldo_bling != null &&
# saldo_plataforma != null && !ancorado na plataforma &&
# Math.abs(saldo_bling - saldo_plataforma) > 0.01 (sem olhar situação — quem
# restringe às situações de triagem é este SQL). Ou seja, linhas (a) entram na
# lista "saldo divergente" mas sem o alerta (a ação é aguardar o settlement ou
# editar o Saldo Efetivo manualmente). Limiar absoluto de R$0,01
# (um relativo de 1% escondia gaps em itens caros, ex.: R$60 num Macbook de
# R$7.000 = 0,85%, mas ainda é divergência a corrigir).
_ATTENTION_SALDO_SQL = (
    f"(v.situacao IN ({_SITUACOES_SALDO_DIVERGENTE_IN}) "
    " AND v.bling_valorbase_item IS NOT NULL "
    f" AND NOT ({_SALDO_PLATAFORMA_CONFIAVEL_SQL}) "
    " AND ("
    "       (v.marketplace_liquido_base_margem_item IS NULL"
    f"        AND NOT {_MARGEM_SEM_REPASSE_SQL}) "
    "       OR (v.marketplace_liquido_base_margem_item IS NOT NULL"
    "           AND ABS("
    "            (v.bling_valorbase_item"
    "             - COALESCE(v.bling_custofrete_item, 0)"
    "             - COALESCE(v.bling_taxacomissao_item, 0))"
    "            - v.marketplace_liquido_base_margem_item"
    "         ) > 0.01)"
    " ))"
)

# "Aguardando saldo da plataforma" — ML/Shopee/TikTok em situação de triagem
# (6/21/83965) cujo líquido REAL ainda não sincronizou. Sem real não existe
# margem oficial (view 0045: marketplace_margem NULL) e nenhum outro gatilho
# dispara — sem este, a linha caía em "Aprovado" às cegas (reclamação do
# Eduardo, 01/09 à noite: "está aprovando tudo até com margem negativa").
# Segura SÓ na aba (linha Pendente, Efetivo em branco); o robô auto-hold
# exclui este motivo explicitamente (margem_auto_hold._candidatos_sql) para
# não repetir os 13 holds à toa de 01/09. bling_valorbase_item presente =
# linha financeiramente formada (mesma guarda do gatilho de divergência).
_ATTENTION_SALDO_AGUARDANDO_SQL = (
    f"(v.situacao IN ({_SITUACOES_SALDO_DIVERGENTE_IN}) "
    " AND v.bling_valorbase_item IS NOT NULL "
    f" AND {_SALDO_PLATAFORMA_CONFIAVEL_SQL} "
    " AND v.marketplace_liquido_base_margem_item IS NULL "
    # Saldo digitado na mão preenche o vazio → não está mais "aguardando"
    # (o endpoint saldo-manual já decidiu o status na hora do save).
    f" AND ({_SALDO_MANUAL_SQL}) IS NULL)"
)

# "Needs attention" flag — rows the user must triage. Four independent triggers:
#   1) margin below the configured minimum
#   2) seller paid more shipping than the listing/ad freight value
#   3) Bling-computed net diverges from marketplace net by more than R$0,01
#   4) trusted platform (ML/Shopee/TikTok) still waiting for the real payout
# Rows that don't trigger any of these are treated as auto-approved in the UI
# (status filter "Pendente" hides them; "Aprovado" includes them).
NEEDS_ATTENTION_SQL = (
    f"({_ATTENTION_MARGEM_SQL} OR {_ATTENTION_FRETE_SQL} OR {_ATTENTION_SALDO_SQL}"
    f" OR {_ATTENTION_SALDO_AGUARDANDO_SQL})"
)

_ATTENTION_TYPE_MAP = {
    "margem": _ATTENTION_MARGEM_SQL,
    "frete":  _ATTENTION_FRETE_SQL,
    # O filtro de motivo "saldo" cobre divergência (não-confiáveis) E
    # aguardando saldo (confiáveis) — mesma coluna attention_saldo abaixo.
    "saldo":  f"({_ATTENTION_SALDO_SQL} OR {_ATTENTION_SALDO_AGUARDANDO_SQL})",
    "all":    NEEDS_ATTENTION_SQL,
}

# Saldo Plataforma = líquido reconciliado do marketplace, SEM projeção.
# A projeção ≈ (valor da venda − frete projetado − comissão da conta,
# adicionada em 31/08 e estendida em 01/09) foi RETIRADA em 01/09 à noite a
# pedido do Eduardo ("retirar a projeção, sempre pegar a da plataforma"):
# ela preenchia o Efetivo das plataformas confiáveis e aprovava às cegas —
# ver o bloco do _PLATAFORMAS_SALDO_CONFIAVEL_IN. Enquanto o líquido real
# não sincroniza (Amazon: após o envio; TikTok: settlement dias após a
# entrega; Shopee/ML: minutos-horas), a célula fica EM BRANCO. O Raio-X
# ("Ver saldo") continua mostrando a matemática projetada como diagnóstico,
# mas ela não entra em coluna nem em gatilho.
_SALDO_PLATAFORMA_SQL = "v.marketplace_liquido_base_margem_item"

# Projeção retirada (01/09 à noite) — flag mantida no payload como FALSE para
# não quebrar consumidores do shape; o frontend não exibe mais o "≈".
_SALDO_PROJETADO_SQL = "FALSE"

# Saldo Efetivo EXIBIDO/derivado. Regra geral: âncora no Bling (editável — a
# edição inline grava valorbase e o valor digitado aparece na hora). EXCEÇÃO
# ML/Shopee/TikTok (pedido do Eduardo 01/09, ver bloco do
# _PLATAFORMAS_SALDO_CONFIAVEL_IN): o Saldo Efetivo é SEMPRE o da plataforma
# — o líquido REAL quando já sincronizou, senão EM BRANCO. Nunca cai no
# Bling (tarde: "você aprovou usando o saldo do Bling") e nunca projeta
# (noite: "o saldo efetivo deixe sempre em branco... retirar a projeção").
# Com o Efetivo NULL, saldo_final e margem_pos_reembolso ficam NULL — as
# colunas Lucro/Final da UI ficam em branco até o repasse real chegar. O
# Nessas plataformas o lápis grava o saldo MANUAL (03/09) — e o manual VALE
# POR CIMA do automático (03/09 à tarde, Eduardo: "quando o valor é preenchido
# automaticamente e tem o valor ali, não deixa usar o lápis… deixar editar a
# hora que eu quiser sem essa trava" — o repasse sincronizado às vezes vem
# R$ 0,00/negativo e precisa de correção humana). Apagar o manual devolve o
# automático. O sync do real continua rodando; ele só não sobrescreve o que
# um humano digitou de propósito.
_SALDO_EFETIVO_SQL = (
    f"(CASE WHEN {_SALDO_PLATAFORMA_CONFIAVEL_SQL} "
    f"      THEN COALESCE({_SALDO_MANUAL_SQL}, {_SALDO_PLATAFORMA_SQL}) "
    f"     ELSE {_SALDO_BLING_SQL} END)"
)
# Saldo Final coerente com o Efetivo exibido (mesma âncora) + reembolso.
_SALDO_FINAL_EFETIVO_SQL = (
    f"({_SALDO_EFETIVO_SQL} + COALESCE({_REEMBOLSO_DELTA_SQL}, 0))"
)


def _build_marketplace_items_sql(source_table: str, where_sql: str, *, paginate: bool) -> str:
    """Builds the per-item SELECT against either the snapshot table or the
    full view (`vw_conciliacao_margens_marketplace_all`). Columns are
    identical between sources, so the same shape is returned to the client.
    """
    limit_clause = "LIMIT :limit OFFSET :offset" if paginate else ""
    sql = f"""
        SELECT
            v.bling_order_item_id,
            v.bling_id,
            v.data,
            ent.entrou_em                                        AS pedido_entrou_em,
            v.pedido_bling,
            v.pedido_marketplace,
            COALESCE(v.plataforma_bling, v.plataforma_financeiro) AS plataforma,
            v.loja_nome                                          AS conta,
            v.sku,
            v.produto,
            v.quantidade,
            v.bling_custo_produtos                               AS custo_produto,
            {_FRETE_PLATAFORMA_DISPLAY_SQL}                      AS frete_plataforma,
            {_FRETE_ANUNCIO_DISPLAY_SQL}                         AS frete_anuncio,
            v.frete_projetado_item                               AS frete_projetado,
            CASE
                WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'shopee'
                THEN 0::numeric
                ELSE (v.marketplace_frete_item - v.marketplace_frete_real_cobrado_item)
            END                                                  AS reembolso,
            {_FRETE_RESULTADO_DISPLAY_SQL}                       AS resultado_frete,
            {_SALDO_PLATAFORMA_SQL}                              AS saldo_plataforma,
            {_SALDO_PROJETADO_SQL}                               AS saldo_projetado,
            {_SALDO_BLING_SQL}                                   AS saldo_bling,
            -- Saldo digitado na mão (03/09): o front usa pra saber que o valor
            -- exibido veio de gente (marcador "manual") e pra pré-preencher a
            -- edição. Quando o real chega, ele vence — mas o manual continua
            -- aqui pro operador ver o que tinha digitado.
            {_SALDO_MANUAL_SQL}                                  AS saldo_manual,
            -- Saldo Efetivo = saldo realizado do item. Âncora no Bling
            -- (valor_base − frete − taxa) — é lá que a edição inline grava
            -- (POST /sync-saldo-final → bling_orders.valorbase, zerando
            -- taxa/frete) e onde o snapshot é patcheado, então o valor digitado
            -- aparece na hora. EXCEÇÃO ML/Shopee com líquido real presente:
            -- âncora na plataforma (_SALDO_EFETIVO_SQL). O líquido do
            -- marketplace continua na coluna Saldo Plataforma.
            {_SALDO_EFETIVO_SQL}                                 AS saldo_efetivo,
            v.marketplace_margem                                 AS margem,
            -- margem_bling já vem perdimento-aware da view/snapshot
            -- (migration 0142): Perdimento (83956) não desconta o custo de
            -- novo, então a coluna armazenada já reflete a regra correta.
            v.bling_margem_calculado                             AS margem_bling,
            -- Mínima do item pela conta/categoria de venda (M-497). Vazia
            -- quando o item tem motivo (M-506): sem categoria, sem conta ou
            -- sem Margem mínima na conta — o schema junta código e frase em
            -- `motivo_sem_minima`.
            {_MARGEM_MINIMA_SQL}                                 AS margem_minima,
            {_MOTIVO_SEM_MINIMA_SQL}                             AS motivo_sem_minima_codigo,
            {_MOTIVO_SEM_MINIMA_FRASE_SQL}                       AS motivo_sem_minima_frase,
            -- Margem Pós Reembolso = margem recalculada já com o reembolso da
            -- tabela refunds aplicado, sobre o Saldo Final coerente com o
            -- Efetivo exibido (_SALDO_FINAL_EFETIVO_SQL = efetivo + reembolso;
            -- o prejuizo NÃO desconta): âncora Bling em geral, plataforma para
            -- ML/Shopee com líquido real. Fora de ML/Shopee usa o saldo do
            -- Bling, então recalcula após a edição inline. Quando há reembolso
            -- negativo (manutenção/devolução) fica abaixo da "Margem" (que
            -- ignora o reembolso).
            CASE
                WHEN COALESCE(v.bling_custo_produtos, 0) > 0
                     AND {_SALDO_FINAL_EFETIVO_SQL} IS NOT NULL
                THEN ({_SALDO_FINAL_EFETIVO_SQL} - v.bling_custo_produtos)
                     / v.bling_custo_produtos
                ELSE NULL::numeric
            END                                                  AS margem_pos_reembolso,
            v.situacao                                           AS situacao_id,
            v.situacao_nome                                      AS situacao,
            v.ajustes,
            {_SALDO_FINAL_EFETIVO_SQL}                           AS saldo_final,
            CASE
                -- 'Pendente' gravado = hold manual (edição de Saldo Efetivo com
                -- margem recalculada abaixo da mínima); fixa o pedido como
                -- Pendente mesmo sem gatilho de atenção ativo.
                WHEN v.bling_status_margem IN ('Aprovado', 'Reprovado', 'Pendente')
                    THEN v.bling_status_margem
                WHEN {NEEDS_ATTENTION_SQL} THEN 'Pendente'
                ELSE 'Aprovado'
            END                                                  AS status,
            v.pricing_account_id,
            v.pricing_account_name,
            v.pricing_account_listing_type,
            v.pricing_leaf_segment_name,
            v.bling_listing_type,
            bo.observacao,
            {_ATTENTION_MARGEM_SQL}                              AS attention_margem,
            {_ATTENTION_FRETE_SQL}                               AS attention_frete,
            -- Motivo "saldo" no payload = divergência (não-confiáveis) OU
            -- aguardando saldo da plataforma (ML/Shopee/TikTok sem líquido
            -- real) — espelha o filtro attention_type=saldo.
            ({_ATTENTION_SALDO_SQL}
             OR {_ATTENTION_SALDO_AGUARDANDO_SQL})               AS attention_saldo,
            -- Condição de venda do produto ativa (badge na UI): período casa
            -- E a margem passa no piso dela. É a mesma expressão que suspende
            -- o gatilho de margem baixa.
            {_MARGEM_DATA_ESPECIAL_SQL}                          AS data_especial
        FROM {source_table} v
        LEFT JOIN LATERAL (
            SELECT bo.observacao
            FROM {_BLING_ORDERS_TABLE} bo
            WHERE bo.numero = v.pedido_bling
              AND bo.observacao IS NOT NULL
            LIMIT 1
        ) bo ON TRUE
        -- Hora em que o pedido CAIU (Eduardo, 04/09). `v.data` vem do Bling e
        -- é só a data (sempre 00:00), então a hora sai do momento em que a
        -- primeira linha do pedido entrou no espelho — o webhook do Bling
        -- chega segundos depois da venda. Índice ix_bling_orders_numero.
        LEFT JOIN LATERAL (
            SELECT MIN(bo2.created_at) AS entrou_em
            FROM {_BLING_ORDERS_TABLE} bo2
            WHERE bo2.numero = v.pedido_bling
        ) ent ON TRUE
        WHERE {where_sql}
        ORDER BY v.data DESC NULLS LAST, v.pedido_bling DESC, v.bling_order_item_id
        {limit_clause}
    """  # noqa: S608
    return sql


@router.get("", response_model=list[MargensOut])
async def list_margens(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "view"))],
    status: str | None = Query(None),
    limit: int = Query(500, ge=1, le=5000),
) -> list[MargensOut]:
    stmt = select(Margens)
    if status:
        if status not in ALLOWED_STATUS:
            raise HTTPException(400, detail={"code": "invalid_status"})
        stmt = stmt.where(Margens.status == status)
    stmt = stmt.order_by(Margens.data.desc().nullslast(), Margens.created_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [MargensOut.model_validate(r) for r in rows]


def _marketplace_list_where(
    *,
    search: str | None,
    platform: str | None,
    conta: str | None,
    status: str | None,
    attention_type: str | None,
    situacao: str | None,
) -> tuple[list[str], dict]:
    """WHERE da aba Margem (lista e Excel usam o mesmo recorte).

    `situacao`: "triagem" (default) = só Em aberto + etiqueta enviada (21 Em
    digitação; 83965 Enviado Etiqueta legado) (+ os segurados pelo robô) —
    pedido do Eduardo (03/09); "all" = todas as
    situações. O lookup ("Buscar pedido") não usa este filtro.

    `status=Reprovado` é a única saída desse recorte: reprovar move o pedido
    pra "Aguardando Cancelamento"/"Cancelado", então filtrar situação em cima
    dele devolvia sempre 0 (Eduardo, 09/09). Nesse filtro a situação não conta:
    "triagem" = reprovados dos últimos 30 dias, "all" = todos.

    A Situação do Bling escolhida pelo nome (`situacao_bling`) não entra aqui:
    quem chama soma por cima, porque a lista de opções do filtro é contada
    sem ela.
    """
    if situacao is not None and situacao not in _SITUACAO_FILTERS:
        raise HTTPException(400, detail={"code": "invalid_situacao"})
    # "Cancelado" (12) e "Aguardando Cancelamento" (83955) ficam fora do fluxo de
    # triagem da margem: são pedidos cancelados / em processo de cancelamento e
    # não devem ser aprovados/reprovados. 83955 é justamente o destino de um
    # pedido reprovado no Bling (SITUACAO_REPROVADO) — o estado é transitório até
    # virar "Cancelado". Filtrado por código (situacao) porque situacao_nome vem
    # de um JOIN e pode ser NULL; IS DISTINCT FROM preserva linhas com situacao NULL.
    #
    # EXCEÇÃO (auto-hold, 21/08): pedido segurado pelo robô da Margem também
    # está em 83955, mas com bling_status_margem='Pendente' GRAVADO — esse
    # PRECISA continuar visível, senão ninguém consegue analisá-lo (Aprovar/
    # Reprovar). Os 83955 dos outros fluxos seguem fora: reprovado no clique
    # (status='Reprovado') e falta de estoque (status NULL).
    # EXCEÇÃO 2 (Eduardo, 09/09: "filtro pelo status para ver os reprovados não
    # aparece nada"): TODO o recorte por situação acima existe pro fluxo de
    # TRIAGEM — decidir margem de pedido que ainda está de pé. Quem pediu
    # status=Reprovado quer justamente o que já foi decidido, e reprovar é o que
    # move o pedido pra 83955 → 12; ou seja, as cláusulas de situação escondiam
    # 100% do que esse filtro procura (medido em 09/09: 401 reprovados no banco,
    # 0 visíveis no padrão da tela, 90 só quem soubesse trocar pra "todas
    # situações"). Com status=Reprovado a situação deixa de filtrar; o recorte
    # vira só a idade do pedido, os mesmos 30 dias que a aba promete no título
    # ("todas situações" tira também o recorte de data e mostra o histórico).
    so_reprovados = status == "Reprovado"
    where = []
    if not so_reprovados:
        # Frete só se conhece depois do envio: linha com frete divergente sai da
        # triagem pra não decidir margem com número provisório. Numa linha JÁ
        # reprovada não há o que decidir, e esconder aqui repetiria o mesmo bug.
        where.append(f"NOT {_ATTENTION_FRETE_SQL}")
        where.append("v.situacao_nome != 'Cancelado'")
        where.append(
            f"(v.situacao IS DISTINCT FROM '{SITUACAO_REPROVADO}'"
            " OR v.bling_status_margem = 'Pendente')"
        )
    if (situacao or "triagem") == "triagem":
        if so_reprovados:
            where.append(_RECENTE_SQL)
        else:
            # Só o que ainda está em triagem (Em aberto / Em digitação=etiqueta
            # enviada, 83965 legado / segurado pelo robô) — _SITUACAO_TRIAGEM_SQL.
            where.append(_SITUACAO_TRIAGEM_SQL)
    params: dict = {}
    if platform:
        where.append("COALESCE(v.plataforma_bling, v.plataforma_financeiro) = :platform")
        params["platform"] = platform
    if conta:
        where.append("v.loja_nome = :conta")
        params["conta"] = conta
    # attention_type narrows which "needs attention" trigger qualifies a row
    # (frete/margem/saldo). It is ANDed with the status filter, so e.g.
    # status=Pendente + attention_type=saldo returns only pending rows that are
    # saldo-divergent — matching the "Pendentes (30d)" workflow. When
    # attention_type='all' (default), status alone drives the filter.
    attention_sql = _ATTENTION_TYPE_MAP.get(attention_type or "all", NEEDS_ATTENTION_SQL)
    attention_active = attention_type and attention_type != "all"
    if attention_active:
        where.append(attention_sql)
    if status:
        # Effective status:
        #   Aprovado/Reprovado/Pendente in DB → respected as-is
        #   NULL in DB                        → derived from NEEDS_ATTENTION_SQL
        #                                        (true → Pendente, false → Aprovado)
        # 'Pendente' gravado = hold manual (edição de Saldo Efetivo com margem
        # recalculada abaixo da mínima): fixa o pedido na aba Pendente mesmo que
        # ele não dispare mais nenhum gatilho de atenção (ex.: divergência de
        # saldo resolvida pela própria edição).
        if status == "Pendente":
            where.append(
                f"(v.bling_status_margem = 'Pendente' "
                f" OR (v.bling_status_margem IS NULL AND {NEEDS_ATTENTION_SQL}))"
            )
        elif status == "Aprovado":
            where.append(
                "(v.bling_status_margem = 'Aprovado' "
                f" OR (v.bling_status_margem IS NULL AND NOT {NEEDS_ATTENTION_SQL}))"
            )
        elif status == "Reprovado":
            where.append("v.bling_status_margem = 'Reprovado'")
    if search:
        where.append(
            "(v.pedido_bling ILIKE :q OR v.pedido_marketplace ILIKE :q "
            "OR v.loja_nome ILIKE :q OR v.sku ILIKE :q OR v.produto ILIKE :q "
            "OR v.pricing_account_name ILIKE :q)"
        )
        params["q"] = f"%{search}%"
    return where, params


async def _com_nome_do_estoque(
    session: AsyncSession, items: list[MargensMarketplaceOut]
) -> list[MargensMarketplaceOut]:
    """11/12/2026 (Marco: "até os nomes do produto aqui deveria usar os de estoque"): a coluna
    Produto mostra o nome que o produto tem no Estoque (pelo código do item; senão pelo número).
    O que o Estoque não tem, ou com ele fora do ar, fica com o nome que o pedido trouxe."""
    nomes = await custo_do_estoque.nomes_dos_codigos(session, {i.sku for i in items if i.sku})
    for item in items:
        nome = nomes.get(item.sku) if item.sku else None
        if nome:
            item.produto = nome
    return items


@router.get("/marketplace", response_model=MargensMarketplacePage)
async def list_margens_marketplace(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "view"))],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    platform: str | None = Query(None),
    conta: str | None = Query(None),
    status: str | None = Query(None),
    attention_type: str | None = Query(None),
    situacao: str | None = Query(None),
    situacao_bling: str | None = Query(None),
) -> MargensMarketplacePage:
    """Per-item marketplace conciliation rows (paginated, 20d window).

    Reads from davinci.verificar_margem (snapshot of the view).
    The snapshot is repopulated every 30min by the worker cron, fully
    rebuilt by the 'atualizar' UI button. User-facing PATCHes update the
    affected snapshot columns directly so edits appear immediately.

    Filtros: ver `_marketplace_list_where`. `situacao_bling` (Cairo, 02/11)
    = nome da situação no Bling ("Aguardando Cancelamento", "Cancelado"…);
    `situacoes` devolve as que existem no recorte dos OUTROS filtros, pra o
    dropdown só oferecer o que tem linha.
    """
    where, params = _marketplace_list_where(
        search=search,
        platform=platform,
        conta=conta,
        status=status,
        attention_type=attention_type,
        situacao=situacao,
    )
    base_where_sql = " AND ".join(where)
    if situacao_bling:
        where.append("v.situacao_nome = :situacao_bling")
        params["situacao_bling"] = situacao_bling
    where_sql = " AND ".join(where)

    count_sql = text(
        f"SELECT count(*) FROM {_VERIFICAR_MARGEM_TABLE} v WHERE {where_sql}"  # noqa: S608
    )
    situacoes_sql = text(
        "SELECT DISTINCT v.situacao_nome "  # noqa: S608
        f"FROM {_VERIFICAR_MARGEM_TABLE} v "
        f"WHERE {base_where_sql} AND v.situacao_nome IS NOT NULL "
        "ORDER BY 1"
    )
    platforms_sql = text(
        "SELECT DISTINCT COALESCE(plataforma_bling, plataforma_financeiro) AS p "  # noqa: S608
        f"FROM {_VERIFICAR_MARGEM_TABLE} "
        "WHERE COALESCE(plataforma_bling, plataforma_financeiro) IS NOT NULL "
        "ORDER BY 1"
    )
    contas_sql = text(
        "SELECT DISTINCT loja_nome "  # noqa: S608
        f"FROM {_VERIFICAR_MARGEM_TABLE} "
        "WHERE loja_nome IS NOT NULL "
        "ORDER BY 1"
    )
    items_sql = text(
        _build_marketplace_items_sql(_VERIFICAR_MARGEM_TABLE, where_sql, paginate=True)
    )

    total = (await session.execute(count_sql, params)).scalar_one()
    rows = (
        await session.execute(items_sql, {**params, "limit": limit, "offset": offset})
    ).mappings().all()
    platforms = [r[0] for r in (await session.execute(platforms_sql)).all()]
    contas = [r[0] for r in (await session.execute(contas_sql)).all()]
    situacao_params = {k: v for k, v in params.items() if k != "situacao_bling"}
    situacoes = [r[0] for r in (await session.execute(situacoes_sql, situacao_params)).all()]

    return MargensMarketplacePage(
        items=await _com_nome_do_estoque(
            session, [MargensMarketplaceOut.model_validate(dict(r)) for r in rows]
        ),
        total=int(total or 0),
        limit=limit,
        offset=offset,
        platforms=platforms,
        contas=contas,
        situacoes=situacoes,
    )


# Quem vê a coluna "Frete Resultado" na tela — espelha FRETE_RESULTADO_USERS
# do MargemPainel.vue (mudou lá, muda aqui).
_FRETE_RESULTADO_EMAILS = frozenset({"spectrum77@tuta.com", "maconer06@tuta.com"})


@router.get("/marketplace/export.xlsx")
async def export_margens_marketplace(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "view"))],
    search: str | None = Query(None),
    platform: str | None = Query(None),
    conta: str | None = Query(None),
    status: str | None = Query(None),
    attention_type: str | None = Query(None),
    situacao: str | None = Query(None),
    situacao_bling: str | None = Query(None),
) -> StreamingResponse:
    """Excel da aba Margem (Cairo, 02/11): todas as linhas do filtro da tela,
    sem paginar. Lucro só pra admin e Frete Resultado só pra quem já vê a
    coluna — as mesmas travas da tabela."""
    where, params = _marketplace_list_where(
        search=search,
        platform=platform,
        conta=conta,
        status=status,
        attention_type=attention_type,
        situacao=situacao,
    )
    if situacao_bling:
        where.append("v.situacao_nome = :situacao_bling")
        params["situacao_bling"] = situacao_bling
    items_sql = text(
        _build_marketplace_items_sql(_VERIFICAR_MARGEM_TABLE, " AND ".join(where), paginate=False)
    )
    rows = (await session.execute(items_sql, params)).mappings().all()

    buf = build_margem_xlsx(
        rows,
        com_lucro=user.role == UserRole.ADMIN,
        com_frete_resultado=(user.email or "").lower() in _FRETE_RESULTADO_EMAILS,
    )
    agora = datetime.now(UTC).astimezone(_SP_TZ).strftime("%Y-%m-%d_%H%M")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="margem_{agora}.xlsx"'},
    )


@router.get("/rentabilidade/export.xlsx")
async def export_rentabilidade(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
    inicio: date = Query(..., description="data inicial (YYYY-MM-DD, fuso SP)"),
    fim: date = Query(..., description="data final (YYYY-MM-DD, fuso SP)"),
) -> StreamingResponse:
    """Planilha de rentabilidade por pedido no período (abas Pedidos + Resumo).

    Agrega `bling_orders` (situações 6/15/83953) por pedido com a fórmula da
    rentabilidade diária — base/comissão/frete = MAX, custo = SUM(preco_custo×
    quantidade) — recortada pela data de realização (fuso SP). Sem coluna de
    categoria. Admin-only porque expõe custo e lucro por pedido (a coluna
    "Lucro" da própria página também é restrita a admin).
    """
    if fim < inicio:
        raise HTTPException(status_code=400, detail="data final anterior à inicial")
    if (fim - inicio).days > 366:
        raise HTTPException(status_code=400, detail="período máximo de 1 ano")

    rows_sql = text(  # noqa: S608 — tabelas vêm de _qualified_table, sem input do usuário
        f"""
        WITH ped AS (
            SELECT numero,
                   MIN((data AT TIME ZONE 'America/Sao_Paulo')::date) AS data_sp,
                   MAX(COALESCE(numeroloja, '')) AS numeroloja,
                   MAX(COALESCE(loja, ''))       AS loja,
                   MAX(situacao::text)           AS situacao,
                   MAX(COALESCE(valorbase, 0))    AS base,
                   MAX(COALESCE(taxacomissao, 0)) AS com,
                   MAX(COALESCE(custofrete, 0))   AS frete,
                   SUM(COALESCE(preco_custo, 0) * COALESCE(item_quantidade, 0)) AS custo
            FROM {_BLING_ORDERS_TABLE}
            WHERE situacao IN {_RENT_SITUACOES_SQL}
              AND (data AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :inicio AND :fim
            GROUP BY numero
        )
        SELECT p.data_sp, p.numero, p.numeroloja, p.loja, p.situacao,
               COALESCE(s.nome, p.situacao) AS situacao_nome,
               p.base, p.com, p.frete, p.custo
        FROM ped p
        LEFT JOIN {_SITUACAO_BLING_TABLE} s ON s.id::text = p.situacao
        ORDER BY p.data_sp, p.numero
        """
    )
    rows = (
        await session.execute(rows_sql, {"inicio": inicio, "fim": fim})
    ).mappings().all()

    stores_sql = text(  # noqa: S608
        f"SELECT bling_store_id, marketplace, apelido_override "
        f"FROM {_STORES_TABLE} WHERE bling_store_id IS NOT NULL"
    )
    store_map: dict[str, str] = {}
    for bid, mk, ap in (await session.execute(stores_sql)).all():
        ap = (ap or "").strip()
        mk = (mk or "").strip()
        if mk and ap and mk.lower() not in ap.lower():
            label = f"{mk} · {ap}"
        else:
            label = ap or mk or str(bid)
        store_map[str(bid)] = label

    buf = build_rentabilidade_xlsx(rows, store_map, inicio, fim)
    fname = f"rentabilidade_{inicio.isoformat()}_{fim.isoformat()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/marketplace/lookup", response_model=MargensMarketplacePage)
async def lookup_marketplace(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "view"))],
    pedido: Annotated[str, Query(min_length=1)],
    force_refresh: bool = Query(False),
) -> MargensMarketplacePage:
    """Busca pontual por um numero de pedido (Bling ou marketplace).

    Fluxo em duas etapas:
      1. Default (force_refresh=False): le apenas do snapshot
         `verificar_margem` (fast path, milissegundos). Se vazio mas o
         pedido existe em `bling_orders`, retorna
         `historico_disponivel=True` para o frontend exibir um CTA.
      2. Com force_refresh=True (clique no CTA): dispara
         `refresh_for_pedido`, que le da view completa
         `vw_conciliacao_margens_marketplace_all`. A view nao permite
         pushdown do filtro por causa dos CTEs agregados, entao essa
         etapa pode levar ~3 minutos.

    Sem o filtro `situacao_nome != 'Cancelado'` — em lookup pontual o
    usuario quer ver o pedido independente da situacao (inclusive
    cancelado).
    """
    pedido_clean = pedido.strip()
    if not pedido_clean:
        raise HTTPException(400, detail={"code": "pedido_required"})

    where_sql = "(v.pedido_bling = :pedido OR v.pedido_marketplace = :pedido)"
    params = {"pedido": pedido_clean}
    items_sql = text(
        _build_marketplace_items_sql(_VERIFICAR_MARGEM_TABLE, where_sql, paginate=False)
    )

    async def _read_snapshot() -> list:
        return list((await session.execute(items_sql, params)).mappings().all())

    rows = await _read_snapshot()

    # `pedido_bling` alvo de um eventual refresh: derivado do snapshot quando já
    # há linha (cobre busca por numero de marketplace, cujo pedido_bling vem na
    # linha) ou resolvido em bling_orders quando o snapshot está vazio.
    refresh_key: str | None = (
        str(rows[0]["pedido_bling"]) if rows and rows[0].get("pedido_bling") else None
    )
    if refresh_key is None:
        bling_numero_row = (await session.execute(
            text(
                "SELECT numero FROM davinci.bling_orders "
                "WHERE numero = :p OR numeroloja = :p LIMIT 1"
            ),
            {"p": pedido_clean},
        )).first()
        refresh_key = (
            str(bling_numero_row[0]) if bling_numero_row and bling_numero_row[0] else None
        )

    if force_refresh and refresh_key:
        # Slow path — opt-in via CTA. Re-lê da view completa (sem janela de 20d)
        # para o snapshot e re-consulta. Roda MESMO quando já existe linha no
        # snapshot, para atualizar pedidos antigos cujo cache ficou velho (ex.:
        # reembolso lançado depois, fora da janela de 30 dias).
        await _refresh_verificar_margem_for_pedido(session, refresh_key, forcar=True)
        rows = await _read_snapshot()

    # "Dá pra forçar refresh deste pedido" — true sempre que o pedido existe no
    # Bling, inclusive com linha presente, para o frontend oferecer o refresh
    # mesmo de pedidos fora da janela (snapshot possivelmente defasado).
    historico_disponivel = bool(refresh_key)

    items = await _com_nome_do_estoque(
        session, [MargensMarketplaceOut.model_validate(dict(r)) for r in rows]
    )
    return MargensMarketplacePage(
        items=items,
        total=len(items),
        limit=len(items),
        offset=0,
        platforms=[],
        contas=[],
        historico_disponivel=historico_disponivel,
    )


class MarketplaceObsPatch(BaseModel):
    observacao: str | None = None


class SaldoFinalPatch(BaseModel):
    valor_base: float | None = None


@router.get("/marketplace/saldo-detalhe/{pedido_bling}", response_model=SaldoRaioXOut)
async def saldo_detalhe_marketplace(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "view"))],
    pedido_bling: str,
) -> SaldoRaioXOut:
    """Raio-X do saldo do pedido: a "foto" que explica os dois números da tela.

    Lado Bling = o pedido de venda como está gravado lá (valor base − frete −
    taxa de comissão). Lado plataforma = o repasse que o marketplace informou
    (bruto − taxas − frete ± desconto/reembolso/imposto/ajuste = líquido). Lê
    SÓ o snapshot (mesma fonte da listagem), então bate com a tela e abre na
    hora — sem chamada externa. Por item (packs rateiam via item_proportion) e
    totais do pedido; inclui os componentes da projeção Amazon quando o número
    exibido é projetado (líquido real ainda não veio)."""
    sql = f"""
        SELECT
            v.pedido_bling,
            v.pedido_marketplace,
            COALESCE(v.plataforma_bling, v.plataforma_financeiro) AS plataforma,
            v.loja_nome AS conta,
            v.data,
            v.situacao_nome AS situacao,
            v.sku, v.produto, v.quantidade, v.item_proportion,
            v.bling_valorbase_item, v.bling_custofrete_item,
            v.bling_taxacomissao_item,
            {_SALDO_BLING_SQL}      AS saldo_bling_item,
            {_SALDO_PLATAFORMA_SQL} AS saldo_plataforma_item,
            v.bling_valorbase_pedido, v.bling_custofrete_pedido,
            v.bling_taxacomissao_pedido,
            v.marketplace_valor_bruto_pedido, v.marketplace_taxas_pedido,
            v.marketplace_frete_pedido, v.marketplace_rebate_pedido,
            v.marketplace_desconto_pedido, v.marketplace_reembolso_pedido,
            v.marketplace_imposto_pedido, v.marketplace_ajuste_pedido,
            v.marketplace_liquido_base_margem_pedido,
            v.financeiro_atualizado_em,
            v.frete_projetado_item,
            pa_comm.commission AS pa_commission,
            v.ajustes
        FROM {_VERIFICAR_MARGEM_TABLE} v
        LEFT JOIN {_PRICING_ACCOUNTS_TABLE} pa_comm
            ON pa_comm.id = v.pricing_account_id
        WHERE v.pedido_bling = :pedido
        ORDER BY v.sku NULLS LAST
    """  # noqa: S608
    rows = (await session.execute(text(sql), {"pedido": pedido_bling})).mappings().all()
    if not rows:
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})

    def _f(v: object) -> float | None:
        return float(v) if v is not None else None  # type: ignore[arg-type]

    head = rows[0]
    itens = [
        SaldoRaioXItem(
            sku=r["sku"],
            produto=r["produto"],
            quantidade=r["quantidade"],
            proporcao=_f(r["item_proportion"]),
            bling_valorbase=_f(r["bling_valorbase_item"]),
            bling_custofrete=_f(r["bling_custofrete_item"]),
            bling_taxacomissao=_f(r["bling_taxacomissao_item"]),
            saldo_bling=_f(r["saldo_bling_item"]),
            saldo_plataforma=_f(r["saldo_plataforma_item"]),
        )
        for r in rows
    ]

    # Totais do pedido. Saldo Bling = a mesma conta da tela, no agregado.
    valorbase = _f(head["bling_valorbase_pedido"])
    custofrete = _f(head["bling_custofrete_pedido"])
    taxacomissao = _f(head["bling_taxacomissao_pedido"])
    saldo_bling = (
        valorbase - (custofrete or 0) - (taxacomissao or 0)
        if valorbase is not None
        else None
    )
    # Saldo plataforma do pedido: líquido real quando existe; senão a soma das
    # projeções por item (pré-liquidação — Amazon/TikTok/Shopee/ML); senão None.
    mp_liquido = _f(head["marketplace_liquido_base_margem_pedido"])
    saldo_plataforma = mp_liquido
    if saldo_plataforma is None:
        proj = [i.saldo_plataforma for i in itens if i.saldo_plataforma is not None]
        saldo_plataforma = sum(proj) if proj else None
    # Nome mantido por compatibilidade de API; desde 2026-08-31 vale para
    # qualquer marketplace pré-liquidação, não só Amazon.
    projecao_amazon = mp_liquido is None and saldo_plataforma is not None
    proj_frete_vals = [
        _f(r["frete_projetado_item"])
        for r in rows
        if r["frete_projetado_item"] is not None
    ]
    ajustes_vals = [_f(r["ajustes"]) for r in rows if r["ajustes"] is not None]
    return SaldoRaioXOut(
        pedido_bling=str(head["pedido_bling"]),
        pedido_marketplace=head["pedido_marketplace"],
        plataforma=head["plataforma"],
        conta=head["conta"],
        data=head["data"],
        situacao=head["situacao"],
        bling_valorbase=valorbase,
        bling_custofrete=custofrete,
        bling_taxacomissao=taxacomissao,
        saldo_bling=saldo_bling,
        mp_valor_bruto=_f(head["marketplace_valor_bruto_pedido"]),
        mp_taxas=_f(head["marketplace_taxas_pedido"]),
        mp_frete=_f(head["marketplace_frete_pedido"]),
        mp_rebate=_f(head["marketplace_rebate_pedido"]),
        mp_desconto=_f(head["marketplace_desconto_pedido"]),
        mp_reembolso=_f(head["marketplace_reembolso_pedido"]),
        mp_imposto=_f(head["marketplace_imposto_pedido"]),
        mp_ajuste=_f(head["marketplace_ajuste_pedido"]),
        mp_liquido=mp_liquido,
        mp_atualizado_em=head["financeiro_atualizado_em"],
        saldo_plataforma=saldo_plataforma,
        projecao_amazon=bool(projecao_amazon),
        proj_frete_projetado=(
            sum(proj_frete_vals) if projecao_amazon and proj_frete_vals else None
        ),
        proj_comissao_frac=_f(head["pa_commission"]) if projecao_amazon else None,
        reembolso_ajustes=sum(ajustes_vals) if ajustes_vals else None,
        diferenca=(
            saldo_bling - saldo_plataforma
            if saldo_bling is not None and saldo_plataforma is not None
            else None
        ),
        itens=itens,
    )


@router.patch("/marketplace/observacao/{pedido_bling}")
async def patch_marketplace_observacao(
    pedido_bling: str,
    body: MarketplaceObsPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
) -> dict:
    """Salva observacao em todas as linhas (itens) do pedido em bling_orders."""
    next_value = (body.observacao or "").strip() or None
    prev_value = (
        await session.execute(
            select(BlingOrder.observacao).where(BlingOrder.numero == pedido_bling).limit(1)
        )
    ).scalar_one_or_none()
    result = await session.execute(
        update(BlingOrder)
        .where(BlingOrder.numero == pedido_bling)
        .values(observacao=next_value)
    )
    if result.rowcount == 0:
        raise HTTPException(404, detail={"code": "bling_order_not_found"})
    await record_margem_audit(
        session,
        acao="observacao",
        pedido_bling=pedido_bling,
        valor_antigo=prev_value,
        valor_novo=next_value,
        origem="margens",
        mudado_por=user.id,
    )
    await session.commit()
    logger.info(
        "marketplace_observacao_patched",
        pedido_bling=pedido_bling,
        rows=result.rowcount,
    )
    return {"pedido_bling": pedido_bling, "observacao": next_value, "rows": result.rowcount}


async def _update_bling_item_resilient(
    session: AsyncSession,
    *,
    bling_order_item_id: UUID,
    pedido_bling: str | None,
    sku: str | None,
    values: dict,
) -> bool:
    """UPDATE de bling_orders para um item da página de margens, curando um
    PK de snapshot defasado.

    O snapshot `verificar_margem` guarda `bling_orders.id` (um uuid4 que
    troca a cada re-ingest, porque `upsert_order` faz DELETE+INSERT). Se o
    pedido foi re-ingerido depois que a página/snapshot foi montada, o `id`
    cacheado não casa mais e o UPDATE tocaria 0 linhas → o usuário via
    `bling_order_not_found` numa ação que deveria funcionar. Quando isso
    acontece, re-resolve pela identidade estável do pedido (numero +
    item_codigo; no snapshot `sku` == `bling_orders.item_codigo`) e repete.
    Retorna True se alguma linha foi atualizada.
    """
    result = await session.execute(
        update(BlingOrder).where(BlingOrder.id == bling_order_item_id).values(**values)
    )
    if result.rowcount:
        return True
    if pedido_bling is None:
        return False
    target = await _find_bling_order_by_pedido(session, str(pedido_bling), sku)
    if target is None:
        return False
    result = await session.execute(
        update(BlingOrder).where(BlingOrder.id == target.id).values(**values)
    )
    return bool(result.rowcount)


@router.post("/marketplace/{bling_order_item_id}/sync-from-marketplace")
async def sync_bling_from_marketplace(
    bling_order_item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "edit"))],
) -> dict:
    """One-shot apply: copia bruto/taxas/frete do marketplace para bling_orders.

    Faz o Saldo Bling do item ficar igual ao Saldo Plataforma sem persistir
    nenhuma escolha — o próprio UPDATE é a ação. O `custofrete` usa o
    mesmo CASE da coluna Frete Plataforma (com GREATEST(.,0) para Shopee).
    """
    # Shopee: o escrow_amount ja embute commission rebates, vouchers, cashback
    # etc — entao gravamos o liquido direto em valor_base e zeramos
    # taxacomissao/custofrete pra que (valor_base − taxa − frete) = liquido.
    # Outras plataformas seguem o split por componentes (bruto / taxas / frete).
    row = (await session.execute(
        text(
            f"""
            SELECT
              CASE
                WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'shopee'
                THEN v.marketplace_liquido_base_margem_item
                ELSE v.marketplace_valor_bruto_item
              END AS valorbase,
              CASE
                WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'shopee'
                THEN 0::numeric
                ELSE v.marketplace_taxas_item
              END AS taxacomissao,
              CASE
                WHEN COALESCE(v.plataforma_bling, v.plataforma_financeiro) = 'shopee'
                THEN 0::numeric
                ELSE {_FRETE_PLATAFORMA_SQL}
              END AS custofrete,
              v.pedido_bling,
              v.sku
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.bling_order_item_id = :id
            LIMIT 1
            """  # noqa: S608
        ),
        {"id": str(bling_order_item_id)},
    )).first()
    if row is None:
        raise HTTPException(404, detail={"code": "row_not_found"})
    if row.valorbase is None and row.taxacomissao is None and row.custofrete is None:
        raise HTTPException(400, detail={"code": "no_marketplace_data"})

    updated = await _update_bling_item_resilient(
        session,
        bling_order_item_id=bling_order_item_id,
        pedido_bling=row.pedido_bling,
        sku=row.sku,
        values={
            "valorbase": row.valorbase,
            "taxacomissao": row.taxacomissao,
            "custofrete": row.custofrete,
        },
    )
    if not updated:
        raise HTTPException(404, detail={"code": "bling_order_not_found"})
    await _patch_verificar_margem_financials_silent(
        session,
        bling_order_item_id=str(bling_order_item_id),
        valorbase=row.valorbase,
        taxacomissao=row.taxacomissao,
        custofrete=row.custofrete,
    )
    await session.commit()

    logger.info(
        "marketplace_synced_to_bling",
        bling_order_item_id=str(bling_order_item_id),
        pedido_bling=row.pedido_bling,
        valorbase=str(row.valorbase),
        taxacomissao=str(row.taxacomissao),
        custofrete=str(row.custofrete),
    )
    return {
        "ok": True,
        "valorbase": float(row.valorbase) if row.valorbase is not None else None,
        "taxacomissao": float(row.taxacomissao) if row.taxacomissao is not None else None,
        "custofrete": float(row.custofrete) if row.custofrete is not None else None,
    }


@router.post("/marketplace/{bling_order_item_id}/sync-saldo-final")
async def sync_bling_from_saldo_final(
    bling_order_item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
    body: Annotated[SaldoFinalPatch | None, Body()] = None,
) -> dict:
    """One-shot apply: grava o Saldo Final como `valor_base` no Bling.

    Sem body, usa o `saldo_final` calculado (saldo efetivo do marketplace
    ajustado por prejuizo/reembolso da tabela refunds). Com `valor_base` no
    body, usa o valor editado manualmente pelo usuario. Em ambos os casos
    zera custofrete e taxacomissao para que (valor_base − taxa − frete) seja
    a renda final.
    """
    override = body.valor_base if body is not None else None

    row = (await session.execute(
        text(
            f"""
            SELECT v.saldo_final, v.pedido_bling, v.sku, v.bling_valorbase_item
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.bling_order_item_id = :id
            LIMIT 1
            """  # noqa: S608
        ),
        {"id": str(bling_order_item_id)},
    )).first()
    if row is None:
        raise HTTPException(404, detail={"code": "row_not_found"})

    valorbase = override if override is not None else row.saldo_final
    if valorbase is None:
        raise HTTPException(400, detail={"code": "no_saldo_final"})

    updated = await _update_bling_item_resilient(
        session,
        bling_order_item_id=bling_order_item_id,
        pedido_bling=row.pedido_bling,
        sku=row.sku,
        values={
            "valorbase": valorbase,
            "taxacomissao": 0,
            "custofrete": 0,
        },
    )
    if not updated:
        raise HTTPException(404, detail={"code": "bling_order_not_found"})
    await _patch_verificar_margem_financials_silent(
        session,
        bling_order_item_id=str(bling_order_item_id),
        valorbase=valorbase,
        taxacomissao=0,
        custofrete=0,
    )
    _old_vb = row.bling_valorbase_item
    await record_margem_audit(
        session,
        acao="saldo_final",
        pedido_bling=str(row.pedido_bling),
        sku=row.sku,
        valor_antigo=None if _old_vb is None else f"{float(_old_vb):.2f}",
        valor_novo=f"{float(valorbase):.2f}",
        origem="margens",
        mudado_por=user.id,
    )
    # A edição do Saldo Efetivo só aprova automaticamente quando a margem
    # recalculada (a partir do novo saldo, já patcheado acima) atinge a mínima.
    # `margem_final` espelha a coluna "Margem" da UI (margemFinal): pós-reembolso
    # quando há ajuste, senão a margem do Bling. Lê do snapshot DEPOIS do patch
    # financeiro, então reflete exatamente o valor recém-gravado.
    margin_row = (await session.execute(
        text(
            f"""
            SELECT
                {_MARGEM_MINIMA_SQL} AS margem_minima,
                {_MOTIVO_SEM_MINIMA_SQL} AS motivo_codigo,
                {_MOTIVO_SEM_MINIMA_FRASE_SQL} AS motivo_frase,
                {_MARGEM_DATA_ESPECIAL_SQL} AS data_especial,
                COALESCE(
                    NULLIF(
                        CASE
                            WHEN COALESCE(v.bling_custo_produtos, 0) > 0
                                 AND {_SALDO_FINAL_BLING_SQL} IS NOT NULL
                            THEN ({_SALDO_FINAL_BLING_SQL} - v.bling_custo_produtos)
                                 / v.bling_custo_produtos
                            ELSE NULL::numeric
                        END, 0),
                    v.bling_margem_calculado
                ) AS margem_final
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.bling_order_item_id = :id
            LIMIT 1
            """  # noqa: S608
        ),
        {"id": str(bling_order_item_id)},
    )).first()
    margem_final = margin_row.margem_final if margin_row is not None else None
    margem_minima = margin_row.margem_minima if margin_row is not None else None
    data_especial = bool(margin_row.data_especial) if margin_row is not None else False
    motivo = motivo_sem_minima(margin_row)
    # Margem incalculável (sem custo) → não há critério para barrar: mantém o
    # comportamento antigo (aprova). A Condição de venda do produto (mesma
    # expressão da triagem) também libera: se o gatilho não seguraria o pedido,
    # a edição do Saldo Efetivo não segura.
    # M-506 (05/12/2026): o item com motivo (sem categoria, sem conta ou sem
    # Margem mínima na conta) não aprova sozinho com margem nenhuma — inclusive
    # vazia —, como na triagem; só a Condição de venda o libera. A decisão vale
    # para o PEDIDO inteiro, então um OUTRO item dele sem mínima também segura,
    # e a decisão já gravada por uma pessoa não é desfeita por esse motivo
    # (_status_do_saldo_efetivo).
    result_status, frases_sem_minima = await _status_do_saldo_efetivo(
        session,
        user.id,
        bling_order_item_id=bling_order_item_id,
        pedido_bling=row.pedido_bling,
        sku=row.sku,
        margem_final=margem_final,
        margem_minima=margem_minima,
        data_especial=data_especial,
        motivo=motivo,
    )
    await session.commit()

    logger.info(
        "saldo_final_synced_to_bling",
        bling_order_item_id=str(bling_order_item_id),
        pedido_bling=row.pedido_bling,
        valorbase=str(valorbase),
        manual=override is not None,
        status=result_status,
        margem=None if margem_final is None else float(margem_final),
        margem_minima=None if margem_minima is None else float(margem_minima),
    )
    return {
        "ok": True,
        "valorbase": float(valorbase),
        "taxacomissao": 0.0,
        "custofrete": 0.0,
        "status": result_status,
        "margem": None if margem_final is None else float(margem_final),
        "margem_minima": None if margem_minima is None else float(margem_minima),
        # M-506: por que o item ficou sem mínima ({codigo, frase}); None com mínima.
        "motivo_sem_minima": motivo,
        # M-506: as frases dos itens do pedido (este e os outros) que seguram
        # por falta de mínima — o aviso da tela diz o porquê com elas.
        "frases_sem_minima": frases_sem_minima,
    }


class SaldoManualPatch(BaseModel):
    """Body do PUT /saldo-manual. `valor` None = apagar (volta ao automático)."""

    valor: float | None = None


@router.put("/marketplace/{bling_order_item_id}/saldo-manual")
async def put_saldo_manual(
    bling_order_item_id: UUID,
    body: SaldoManualPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
) -> dict:
    """Saldo Efetivo digitado NA MÃO (Eduardo, 03/09) — só ML/Shopee/TikTok,
    a qualquer momento: com o líquido REAL ainda em branco ("—") OU já
    sincronizado (corrigir um repasse que veio R$ 0,00/errado).

    NÃO grava nada no Bling (diferente do sync-saldo-final): o valor vai para
    a tabela `margem_saldo_manual` e entra no Efetivo/Lucro/Margem via
    COALESCE(manual, real) — o manual VALE POR CIMA do automático (03/09 à
    tarde: "deixar editar a hora que eu quiser sem essa trava"). Igual à
    edição de Saldo Efetivo das outras plataformas, o save decide o status na
    hora: margem recalculada ≥ mínima (ou sem critério / Data Especial) →
    Aprovado; abaixo → fica Pendente para decisão manual.
    `valor` None apaga o manual e devolve a linha ao automático: Efetivo volta
    ao real (ou a "—" + "aguardando saldo" se o real ainda não chegou) e o
    status gravado é limpo para os gatilhos decidirem de novo.
    """
    row = (await session.execute(
        text(
            f"""
            SELECT v.pedido_bling, v.sku,
                   COALESCE(v.plataforma_bling, v.plataforma_financeiro) AS plataforma,
                   v.marketplace_liquido_base_margem_item AS saldo_real,
                   ({_SALDO_MANUAL_SQL}) AS saldo_manual
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.bling_order_item_id = :id
            LIMIT 1
            """  # noqa: S608
        ),
        {"id": str(bling_order_item_id)},
    )).first()
    if row is None:
        raise HTTPException(404, detail={"code": "row_not_found"})

    manual_antigo = row.saldo_manual

    if body.valor is None:
        # Apagar: some o manual e a linha VOLTA ao automático — status gravado
        # é limpo (senão um Aprovado-por-manual continuaria aprovado com a
        # célula de novo em branco) e o gatilho "aguardando saldo" volta a
        # segurar a linha como Pendente até o repasse real chegar.
        if manual_antigo is None:
            return {"ok": True, "valor": None, "status": None}
        await session.execute(
            text(
                f"DELETE FROM {_SALDO_MANUAL_TABLE} "  # noqa: S608
                "WHERE bling_order_item_id = :id"
            ),
            {"id": str(bling_order_item_id)},
        )
        if row.pedido_bling is not None:
            await session.execute(
                update(BlingOrder)
                .where(BlingOrder.numero == str(row.pedido_bling))
                .values(status=None, verificado=False, aprovado_por=None)
            )
            # Snapshot best-effort (igual _mark_pedido_pendente_by_pedido):
            # bling_orders é a fonte que sobrevive ao rebuild.
            try:
                await session.execute(
                    text(
                        f"""
                        UPDATE {_VERIFICAR_MARGEM_TABLE}
                        SET bling_status_margem = NULL,
                            verificado = false,
                            aprovado_por = NULL
                        WHERE pedido_bling = :pedido_bling
                        """  # noqa: S608
                    ),
                    {"pedido_bling": str(row.pedido_bling)},
                )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "saldo_manual_clear_snapshot_failed",
                    pedido_bling=str(row.pedido_bling),
                    error=str(e)[:200],
                )
        await record_margem_audit(
            session,
            acao="saldo_manual",
            pedido_bling=str(row.pedido_bling),
            sku=row.sku,
            valor_antigo=f"{float(manual_antigo):.2f}",
            valor_novo=None,
            origem="margens",
            mudado_por=user.id,
        )
        await session.commit()
        logger.info(
            "saldo_manual_cleared",
            bling_order_item_id=str(bling_order_item_id),
            pedido_bling=str(row.pedido_bling),
        )
        return {"ok": True, "valor": None, "status": None}

    if (row.plataforma or "") not in ("ml", "shopee", "tiktok"):
        # Fora das plataformas ancoradas o caminho é o lápis normal
        # (sync-saldo-final, grava no Bling) — aqui não se aplica.
        raise HTTPException(400, detail={"code": "saldo_manual_nao_aplicavel"})
    # Repasse real já sincronizado NÃO bloqueia (03/09 à tarde): o manual
    # passa por cima dele — é justamente o caso do R$ 0,00 que precisa de
    # correção. `row.saldo_real` fica só no audit/log abaixo.

    await session.merge(MargemSaldoManual(
        bling_order_item_id=bling_order_item_id,
        pedido_bling=str(row.pedido_bling) if row.pedido_bling is not None else None,
        sku=row.sku,
        valor=body.valor,
        updated_by=user.id,
    ))
    await session.flush()  # o SELECT de margem abaixo precisa ver o valor novo
    await record_margem_audit(
        session,
        acao="saldo_manual",
        pedido_bling=str(row.pedido_bling),
        sku=row.sku,
        valor_antigo=None if manual_antigo is None else f"{float(manual_antigo):.2f}",
        valor_novo=f"{float(body.valor):.2f}",
        origem="margens",
        mudado_por=user.id,
    )

    # Mesma régua do sync-saldo-final, mas sobre o Efetivo EXIBIDO
    # (_SALDO_FINAL_EFETIVO_SQL — que agora pega o manual via COALESCE), sem
    # fallback pra margem do Bling (contradiria a âncora na plataforma).
    margin_row = (await session.execute(
        text(
            f"""
            SELECT
                {_MARGEM_MINIMA_SQL} AS margem_minima,
                {_MOTIVO_SEM_MINIMA_SQL} AS motivo_codigo,
                {_MOTIVO_SEM_MINIMA_FRASE_SQL} AS motivo_frase,
                {_MARGEM_DATA_ESPECIAL_SQL} AS data_especial,
                CASE
                    WHEN COALESCE(v.bling_custo_produtos, 0) > 0
                         AND {_SALDO_FINAL_EFETIVO_SQL} IS NOT NULL
                    THEN ({_SALDO_FINAL_EFETIVO_SQL} - v.bling_custo_produtos)
                         / v.bling_custo_produtos
                    ELSE NULL::numeric
                END AS margem_final
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.bling_order_item_id = :id
            LIMIT 1
            """  # noqa: S608
        ),
        {"id": str(bling_order_item_id)},
    )).first()
    margem_final = margin_row.margem_final if margin_row is not None else None
    margem_minima = margin_row.margem_minima if margin_row is not None else None
    data_especial = bool(margin_row.data_especial) if margin_row is not None else False
    motivo = motivo_sem_minima(margin_row)
    # M-506 (05/12/2026): item com motivo — este ou outro do mesmo pedido — não
    # aprova sozinho, e a decisão gravada por uma pessoa não é desfeita por esse
    # motivo (ver sync-saldo-final e _status_do_saldo_efetivo).
    result_status, frases_sem_minima = await _status_do_saldo_efetivo(
        session,
        user.id,
        bling_order_item_id=bling_order_item_id,
        pedido_bling=row.pedido_bling,
        sku=row.sku,
        margem_final=margem_final,
        margem_minima=margem_minima,
        data_especial=data_especial,
        motivo=motivo,
    )
    await session.commit()

    logger.info(
        "saldo_manual_saved",
        bling_order_item_id=str(bling_order_item_id),
        pedido_bling=str(row.pedido_bling),
        valor=str(body.valor),
        # real sincronizado que o manual está cobrindo (None = ainda em branco)
        saldo_real=None if row.saldo_real is None else float(row.saldo_real),
        status=result_status,
        margem=None if margem_final is None else float(margem_final),
        margem_minima=None if margem_minima is None else float(margem_minima),
    )
    return {
        "ok": True,
        "valor": float(body.valor),
        "status": result_status,
        "margem": None if margem_final is None else float(margem_final),
        "margem_minima": None if margem_minima is None else float(margem_minima),
        # M-506: por que o item ficou sem mínima ({codigo, frase}); None com mínima.
        "motivo_sem_minima": motivo,
        # M-506: as frases dos itens do pedido que seguram por falta de mínima.
        "frases_sem_minima": frases_sem_minima,
    }


# Rebuild da view de conciliação é caro (~minutos em prod). Coordenamos via
# Redis para (a) pular se o snapshot foi reconstruído há pouco (freshness) e
# (b) garantir single-flight — um rebuild por vez, em vez de cada page-load
# dos usuários empilhar um rebuild de minutos.
_REFRESH_LOCK_KEY = "margem:snapshot:refresh:lock"
_REFRESH_FRESH_KEY = "margem:snapshot:refresh:fresh"
_REFRESH_LOCK_TTL_S = 600  # safety: libera o lock se o rebuild morrer no meio


@router.post("/marketplace/refresh")
async def refresh_marketplace_mv(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("margem", "view"))],
    max_age_s: int = Query(
        0,
        ge=0,
        le=3600,
        description=(
            "Pula o rebuild se o snapshot foi reconstruído há menos de N "
            "segundos. 0 (default, botão manual) sempre reconstrói."
        ),
    ),
) -> dict:
    """Rebuild davinci.verificar_margem on-demand.

    Botão manual ('atualizar') chama sem `max_age_s` → sempre reconstrói.
    O auto-refresh da página passa `max_age_s=60` (cadência de 1 em 1 min,
    pedido do Eduardo 2026-08-31) → o servidor pula se já estiver fresco
    (throttle autoritativo, cross-usuário) e nunca roda dois rebuilds
    simultâneos (single-flight via lock Redis).
    """
    from app.redis_client import redis

    # Freshness: alguém reconstruiu dentro da janela → não refaz.
    if max_age_s > 0 and await redis.get(_REFRESH_FRESH_KEY):
        return {"refreshed": False, "skipped": "fresh", "rows": 0}

    # Single-flight: só um rebuild por vez. Demais retornam de imediato e o
    # cliente segue com o snapshot atual (que o rebuild em curso vai atualizar).
    got_lock = await redis.set(_REFRESH_LOCK_KEY, "1", nx=True, ex=_REFRESH_LOCK_TTL_S)
    if not got_lock:
        return {"refreshed": False, "skipped": "in_progress", "rows": 0}

    try:
        inserted = await _rebuild_verificar_margem(session)
    finally:
        await redis.delete(_REFRESH_LOCK_KEY)

    # Marca o snapshot como fresco pela janela do chamador. Default 60s (era
    # 300): o clique no botão manual não pode travar a cadência de 1 min do
    # auto-refresh da página por 5 minutos — mas ainda coalesce rajadas.
    await redis.set(_REFRESH_FRESH_KEY, "1", ex=max_age_s if max_age_s > 0 else 60)

    # Snapshot fresco → auto-hold dos pendentes "Em aberto" (Aguardando
    # Cancelamento + Observações no Bling). Import tardio: o serviço lê os
    # gatilhos de atenção DESTE módulo (fonte única) — em cima criaria ciclo.
    # Best-effort: falha do hold não pode derrubar o refresh do botão. O
    # `run` obedece o modo do Robô da Margem (Ouvidoria): desligado = nada.
    auto_hold: dict | None = None
    try:
        from app.services.margem_auto_hold import run as _margem_auto_hold

        auto_hold = await _margem_auto_hold(session)
    except Exception as e:  # noqa: BLE001
        logger.warning("margem_auto_hold_refresh_failed", error=str(e)[:200])
    return {"refreshed": True, "rows": inserted, "auto_hold": auto_hold}


# Botão "buscar saldo" (Vinicius, 28/09): a chave da Shopee Barbosa venceu em
# 25/09 e ~40 pedidos ficaram "aguardando saldo da plataforma". Trocada a
# chave, o financeiro só voltava sozinho na esteira lenta (12 h depois de cada
# recusa) ou quando o pedido mudava no Bling — e não havia como pedir de novo.
# O botão põe na fila de financeiro, na hora, os pedidos em triagem que estão
# aguardando o saldo (mesmo gatilho da aba), respeitando plataforma e conta
# escolhidas na tela.
#
# Trigger próprio, NÃO "manual": o "manual" refresca o snapshot pedido a pedido
# sob advisory lock (~6/min) e prenderia a fila inteira num lote de dezenas; a
# tela reconstrói o snapshot uma vez só, depois que a fila drena.
_BUSCAR_SALDO_TRIGGER = "botao_margem"
# Teto por clique — a triagem inteira tem poucas dezenas de "aguardando" num dia
# normal; o teto só segura um clique num dia de pane de não afogar a fila.
_BUSCAR_SALDO_MAX_PEDIDOS = 300
# Dois cliques seguidos não dobram a fila: o job_id do arq repete dentro da
# mesma janela de 5 min e o arq recusa o duplicado.
_BUSCAR_SALDO_JANELA_S = 300


@router.post("/marketplace/buscar-saldo")
async def buscar_saldo_plataforma(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
    platform: str | None = Query(None),
    conta: str | None = Query(None),
) -> dict:
    """Busca de novo, na plataforma, o saldo dos pedidos "aguardando saldo".

    Devolve quantos pedidos entraram na fila (`enfileirados`), quantos já
    estavam na fila de um clique recente (`ja_na_fila`) e quantas falhas de
    enfileiramento houve. O resultado chega pela fila de financeiro; a tela
    reconstrói o snapshot depois.
    """
    where = [
        _SITUACAO_TRIAGEM_SQL,
        _ATTENTION_SALDO_AGUARDANDO_SQL,
        "v.bling_id IS NOT NULL",
    ]
    params: dict = {"limite": _BUSCAR_SALDO_MAX_PEDIDOS}
    if platform:
        where.append("COALESCE(v.plataforma_bling, v.plataforma_financeiro) = :platform")
        params["platform"] = platform
    if conta:
        where.append("v.loja_nome = :conta")
        params["conta"] = conta
    where_sql = " AND ".join(where)
    bling_ids = (
        await session.execute(
            text(
                f"SELECT v.bling_id FROM {_VERIFICAR_MARGEM_TABLE} v "  # noqa: S608
                f"WHERE {where_sql} "
                "GROUP BY v.bling_id "
                # Mais antigo primeiro: é quem está parado há mais tempo.
                "ORDER BY MIN(v.data) ASC NULLS LAST, v.bling_id "
                "LIMIT :limite"
            ),
            params,
        )
    ).scalars().all()

    janela = int(datetime.now(UTC).timestamp()) // _BUSCAR_SALDO_JANELA_S
    enfileirados = ja_na_fila = falhas = 0
    if bling_ids:
        pool = await get_arq_financials_pool()
        for bling_id in bling_ids:
            try:
                job = await pool.enqueue_job(
                    "sync_marketplace_financials_for_order_run",
                    int(bling_id),
                    _BUSCAR_SALDO_TRIGGER,
                    _job_id=f"buscar-saldo:{int(bling_id)}:{janela}",
                )
            except Exception as e:  # noqa: BLE001
                falhas += 1
                logger.warning(
                    "margem_buscar_saldo_enqueue_failed",
                    bling_id=int(bling_id),
                    error=str(e)[:300],
                )
                continue
            if job is None:
                ja_na_fila += 1
            else:
                enfileirados += 1

    logger.info(
        "margem_buscar_saldo",
        user_id=str(user.id),
        platform=platform,
        conta=conta,
        pedidos=len(bling_ids),
        enfileirados=enfileirados,
        ja_na_fila=ja_na_fila,
        falhas=falhas,
    )
    return {
        "pedidos": len(bling_ids),
        "enfileirados": enfileirados,
        "ja_na_fila": ja_na_fila,
        "falhas": falhas,
    }


class MarketplaceStatusPatch(BaseModel):
    status: str
    sku: str | None = None
    local_only: bool = False


@router.patch("/marketplace/status/{pedido_bling}")
async def patch_marketplace_status(
    pedido_bling: str,
    body: MarketplaceStatusPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
) -> dict:
    """Aprova/Reprova/Pendente pelo numero do pedido Bling — atualiza
    situacao via API Bling e bling_orders.status (todos os itens do pedido).
    Mirror do PATCH /api/margens/{id} mas operando por pedido.
    """
    new_status = body.status
    if new_status not in ALLOWED_STATUS:
        raise HTTPException(400, detail={"code": "invalid_status"})

    # Trava as linhas do pedido ANTES de ler o estado e segura até o commit
    # (02/12/2026): o pedido segurado por margem baixa fica 'Pendente' e pode
    # ser decidido ao mesmo tempo pelos links do Threema e solto pela revisão
    # de hora em hora do robô — todos travam aqui (verificar_margem.
    # travar_pedido). Sem isso, um Reprovar da aba no meio da liberação do
    # robô gravava 'Reprovado' por cima de um pedido que o Bling já tinha
    # devolvido pra Em aberto (venda seguindo pra NF com a aba dizendo
    # reprovado). Com a trava, o clique espera o robô e decide sobre o estado
    # novo (ex.: reprovar um Em aberto move pra Aguardando Cancelamento).
    await _travar_pedido(session, pedido_bling=pedido_bling)

    if new_status in ("Aprovado", "Reprovado"):
        await _apply_bling_decision_by_pedido(
            session,
            user.id,
            pedido_bling=pedido_bling,
            sku=body.sku,
            new_status=new_status,
            update_bling=not body.local_only,
        )
    else:
        # Pendente: reverter o status local, sem mexer no Bling
        await session.execute(
            update(BlingOrder)
            .where(BlingOrder.numero == pedido_bling)
            .values(status=new_status)
        )
        await _patch_verificar_margem_status_silent(
            session,
            pedido_bling=pedido_bling,
            status=new_status,
        )

    await session.commit()
    if new_status in ("Aprovado", "Reprovado"):
        await _espelhar_decisao_silent(session, pedido_bling=pedido_bling)
    logger.info(
        "marketplace_status_patched",
        pedido_bling=pedido_bling,
        status=new_status,
        local_only=body.local_only,
    )
    return {"pedido_bling": pedido_bling, "status": new_status}


@router.patch("/{margem_id}", response_model=MargensOut)
async def patch_margens(
    margem_id: UUID,
    body: MargensPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("margem", "edit"))],
) -> MargensOut:
    row = (
        await session.execute(select(Margens).where(Margens.id == margem_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "margem_not_found"})

    data = body.model_dump(exclude_unset=True)
    local_only = bool(data.pop("local_only", False))
    new_status = data.get("status")
    if "status" in data and new_status is not None and new_status not in ALLOWED_STATUS:
        raise HTTPException(400, detail={"code": "invalid_status"})

    if new_status in ("Aprovado", "Reprovado"):
        await _apply_bling_decision(
            session,
            user.id,
            row,
            new_status,
            update_bling=not local_only,
        )

    for k, v in data.items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    logger.info(
        "margens_patched",
        margem_id=str(row.id),
        pedido_bling=row.pedido_bling,
        status=row.status,
    )
    return MargensOut.model_validate(row)


async def _apply_bling_decision(
    session: AsyncSession,
    actor_id: UUID,
    margem: Margens,
    new_status: str,
    *,
    update_bling: bool = True,
) -> None:
    await _apply_bling_decision_by_pedido(
        session,
        actor_id,
        pedido_bling=margem.pedido_bling,
        sku=margem.sku,
        new_status=new_status,
        update_bling=update_bling,
    )


async def _parado_no_degrau_atendido(session: AsyncSession, order: BlingOrder) -> bool:
    """O espelho está em Atendido por um Aprovar que não terminou?

    Atendido também é situação de pedido que JÁ SAIU, então 9 sozinho não diz
    nada: devolver um despachado para Em aberto refaria nota e etiqueta. A
    prova é a trilha: a última mudança de situação registrada ainda é a ida
    para Aguardando Cancelamento, porque a volta só grava depois do último
    passo. E sem `em_andamento_data`, carimbada quando sai a etiqueta."""
    if str(order.situacao or "") != str(SITUACAO_ATENDIDO) or order.em_andamento_data is not None:
        return False
    ultima = await session.scalar(
        select(MargemAudit.valor_novo)
        .where(
            MargemAudit.bling_id == str(order.bling_id),
            MargemAudit.acao == "situacao",
        )
        .order_by(MargemAudit.created_at.desc())
        .limit(1)
    )
    return ultima == str(SITUACAO_REPROVADO)


async def _degrau_confirmado_no_bling(client: BlingClient, bling_id: int) -> bool:
    """O Bling ainda diz Atendido e sem nota? O espelho pode estar atrasado.

    False = alguém já mexeu no pedido: o Aprovar fica só no DaVinci e a
    situação do Bling não é tocada. Bling fora do ar vira erro na tela, nunca
    aprovação silenciosa."""
    try:
        vivo = await client.get_order(bling_id)
    except httpx.HTTPError as e:
        logger.warning("margem_degrau_leitura_falhou", bling_id=bling_id, erro=str(e)[:200])
        raise HTTPException(
            502,
            detail={
                "code": "bling_patch_failed",
                "http": 0,
                "message": "Não consegui ler o pedido no Bling. Aprove de novo em instantes.",
            },
        ) from e
    situacao = str((vivo.get("situacao") or {}).get("id") or "")
    nf_id = (vivo.get("notaFiscal") or {}).get("id")
    confirmado = situacao == str(SITUACAO_ATENDIDO) and not nf_id
    if not confirmado:
        logger.info(
            "margem_degrau_nao_confirmado", bling_id=bling_id, situacao=situacao, nf_id=nf_id
        )
    return confirmado


async def _liberar_direto(client: BlingClient, order: BlingOrder, *, pedido_bling) -> None:
    """O Aprovar do pedido em Aguardando Cancelamento (M-174): a função única da
    liberação, com as mensagens da aba conforme o caminho usado. Recusa ou falha
    do Bling = 502 `bling_patch_failed` (nada local muda; a tela tenta só no
    DaVinci, como antes); a releitura achou outra situação = 409
    `situacao_mudou` (a situação não é mexida)."""
    andamento = Andamento()
    try:
        with quem_fez(ROBO_MARGEM):
            liberacao = await liberar_para_em_aberto(
                client,
                int(order.bling_id),
                pedido=str(pedido_bling),
                origem="margem_aprovar",
                andamento=andamento,
            )
    except httpx.HTTPStatusError as e:
        code = e.response.status_code if e.response is not None else 0
        body = e.response.text[:500] if e.response is not None else ""
        message = _bling_error_message(e.response) if e.response is not None else None
        logger.warning(
            "bling_situacao_patch_failed",
            bling_id=order.bling_id,
            situacao_id=andamento.passo,
            http=code,
            body=body,
        )
        if andamento.passou_por_atendido:
            message = (
                "O pedido ficou em Atendido no Bling e não voltou para Em aberto. "
                f"Aprove de novo. Bling: {message or f'erro {code}'}"
            )
        else:
            message = (
                "O pedido continua em Aguardando Cancelamento no Bling e não voltou "
                f"para Em aberto. Aprove de novo. Bling: {message or f'erro {code}'}"
            )
        raise HTTPException(
            502,
            detail={"code": "bling_patch_failed", "http": code, "message": message},
        ) from e
    if not liberacao.ok:
        sit = liberacao.situacao_lida or "?"
        raise HTTPException(
            409,
            detail={
                "code": "situacao_mudou",
                "message": (
                    f"O pedido não está mais em Aguardando Cancelamento no Bling "
                    f"(situação {sit}): a situação não foi mexida. Confira o pedido "
                    "antes de aprovar."
                ),
            },
        )


async def _apply_bling_decision_by_pedido(
    session: AsyncSession,
    actor_id: UUID,
    *,
    pedido_bling: int | str | None,
    sku: str | None,
    new_status: str,
    update_bling: bool = True,
) -> None:
    if pedido_bling is None:
        raise HTTPException(400, detail={"code": "pedido_bling_missing"})

    order = await _find_bling_order_by_pedido(session, str(pedido_bling), sku)
    if order is None or order.bling_id is None:
        raise HTTPException(404, detail={"code": "bling_order_not_found"})

    situacao_id = SITUACAO_APROVADO if new_status == "Aprovado" else SITUACAO_REPROVADO
    current_situacao_id = order.situacao

    # Reprovar so patcheia o Bling quando o pedido esta em "Em aberto" (situacao 6).
    # Em qualquer outra situacao o pedido ja saiu do fluxo onde a reprovacao
    # faz sentido no Bling — entao atualizamos somente o status local.
    patch_bling = update_bling
    if new_status == "Reprovado" and str(current_situacao_id or "") != str(SITUACAO_APROVADO):
        patch_bling = False
    # Pedido em 83955 com decisão da Margem gravada — pino 'Pendente' do
    # auto-hold OU 'Reprovado' (auto-reprovo por margem negativa / clique):
    # Aprovar TEM de soltar no Bling mesmo quando o chamador pediu local-only.
    # A UI manda local_only para pendências de saldo/frete e o sync-saldo-final
    # auto-aprova com update_bling=False — sem esta exceção, a venda ficaria
    # presa em Aguardando Cancelamento no Bling com status Aprovado (e fora de
    # todas as abas). Vale igual pro 'Reprovado': quem aprova um reprovado
    # quer a venda DE VOLTA no fluxo, nunca aprovada-mas-presa. O hold de
    # estoque (status NULL) segue fora.
    if (
        new_status == "Aprovado"
        and str(current_situacao_id or "") == str(SITUACAO_REPROVADO)
        and (order.status or "") in ("Pendente", "Reprovado")
    ):
        patch_bling = True
    # A mesma exceção para o pedido que parou NO DEGRAU: o Atendido passou e o
    # Em aberto não (04/11: 306636, 305980, 305821). Sem ela o espelho em 9
    # caía no local-only — pino Aprovado e venda parada no Bling, sem aviso.
    degrau_atendido = new_status == "Aprovado" and await _parado_no_degrau_atendido(
        session, order
    )
    if degrau_atendido:
        patch_bling = True

    # Pedido CANCELADO (12) no Bling é ponto final: aprovar aqui tentaria
    # ressuscitar a venda (12 → 9 Atendido → 6 Em aberto), mexendo em estoque e
    # nota de um pedido que não existe mais. A decisão fica só no DaVinci.
    # Vale desde que a aba passou a listar reprovados (Eduardo, 09/09) — eles
    # estão quase todos em 12 — e também protege a aba "Buscar pedido", que
    # nunca teve recorte de situação.
    if str(current_situacao_id or "") == str(SITUACAO_CANCELADO):
        patch_bling = False

    client = None
    if patch_bling and str(current_situacao_id or "") != str(situacao_id):
        client = await _global_bling_client(session)
        if client is None:
            raise HTTPException(400, detail={"code": "bling_integration_missing"})
        if degrau_atendido:
            patch_bling = await _degrau_confirmado_no_bling(client, int(order.bling_id))

    if client is not None and patch_bling:
        # M-174 (29/11/2026): o Aprovar de um pedido em Aguardando Cancelamento
        # tenta 83955 → Em aberto DIRETO (services/liberacao_em_aberto: recusada,
        # relê; ainda em 83955 → Atendido → Em aberto; noutra situação, não
        # mexe). Fora de 83955 o caminho é o de antes: Atendido → Em aberto (o
        # Atendido sai se já estiver nele).
        liberar_direto = new_status == "Aprovado" and str(current_situacao_id or "") == str(
            SITUACAO_REPROVADO
        )
        steps: list[int] = []
        if liberar_direto:
            await _liberar_direto(client, order, pedido_bling=pedido_bling)
        elif new_status == "Aprovado":
            if str(current_situacao_id or "") != str(SITUACAO_ATENDIDO):
                steps.append(SITUACAO_ATENDIDO)
            steps.append(SITUACAO_APROVADO)
        else:
            steps = [SITUACAO_REPROVADO]

        for step_id in steps:
            try:
                with quem_fez(ROBO_MARGEM):
                    await client.update_order_situacao(int(order.bling_id), step_id)
            except httpx.HTTPStatusError as e:
                code = e.response.status_code if e.response is not None else 0
                body = e.response.text[:500] if e.response is not None else ""
                message = _bling_error_message(e.response) if e.response is not None else None
                logger.warning(
                    "bling_situacao_patch_failed",
                    bling_id=order.bling_id,
                    situacao_id=step_id,
                    http=code,
                    body=body,
                )
                if new_status == "Aprovado" and step_id == SITUACAO_APROVADO:
                    message = (
                        "O pedido ficou em Atendido no Bling e não voltou para Em aberto. "
                        f"Aprove de novo. Bling: {message or f'erro {code}'}"
                    )
                raise HTTPException(
                    502,
                    detail={
                        "code": "bling_patch_failed",
                        "http": code,
                        "message": message or "Falha ao atualizar situacao no Bling",
                    },
                ) from e
        await record_margem_audit(
            session,
            acao="situacao",
            pedido_bling=str(pedido_bling),
            bling_id=order.bling_id,
            sku=sku,
            valor_antigo=current_situacao_id,
            valor_novo=situacao_id,
            origem="margens",
            mudado_por=actor_id,
        )
    else:
        logger.info(
            "bling_situacao_skipped",
            bling_id=order.bling_id,
            situacao_id=situacao_id,
            current_situacao=str(current_situacao_id or ""),
            new_status=new_status,
        )

    await session.execute(
        update(BlingOrder)
        .where(BlingOrder.bling_id == order.bling_id)
        .values(
            aprovado_por=actor_id,
            status=new_status,
            verificado=True,
            **({"situacao": str(situacao_id)} if patch_bling else {}),
        )
    )
    await _patch_verificar_margem_status_silent(
        session,
        pedido_bling=str(pedido_bling),
        status=new_status,
        aprovado_por=str(actor_id),
        verificado=True,
        # Espelha a situação no snapshot na hora (simétrico ao UPDATE de
        # bling_orders acima). Sem isso, Aprovar um pedido auto-segurado
        # (83955) deixaria o snapshot defasado e a linha sumiria de todas as
        # abas até o próximo rebuild.
        situacao=str(situacao_id) if patch_bling else None,
    )


async def _mark_pedido_pendente_by_pedido(
    session: AsyncSession,
    *,
    pedido_bling: int | str | None,
    sku: str | None,
) -> None:
    """Marca o pedido como Pendente no DaVinci, sem tocar na situação do Bling.

    Usado quando a edição do Saldo Efetivo NÃO aprova automaticamente porque a
    margem recalculada ficou abaixo da mínima: o pedido fica/permanece na aba
    Pendente para decisão manual. Ao contrário de `_apply_bling_decision_by_pedido`
    (que força Aprovado/Reprovado, atualiza a situação no Bling e marca
    verificado=True), aqui só gravamos status='Pendente', verificado=False e
    limpamos aprovado_por — em bling_orders e no snapshot.

    `bling_status_margem='Pendente'` é respeitado pela derivação de status e pelo
    filtro do endpoint de listagem, fixando o pedido na aba Pendente mesmo que
    ele não dispare mais nenhum gatilho de atenção (ex.: divergência de saldo
    resolvida pela própria edição).
    """
    if pedido_bling is None:
        raise HTTPException(400, detail={"code": "pedido_bling_missing"})

    order = await _find_bling_order_by_pedido(session, str(pedido_bling), sku)
    if order is None or order.bling_id is None:
        raise HTTPException(404, detail={"code": "bling_order_not_found"})

    await session.execute(
        update(BlingOrder)
        .where(BlingOrder.bling_id == order.bling_id)
        .values(status="Pendente", verificado=False, aprovado_por=None)
    )
    # Snapshot é best-effort (igual ao patch de status na aprovação): bling_orders
    # é a fonte que sobrevive ao rebuild do snapshot.
    try:
        await session.execute(
            text(
                f"""
                UPDATE {_VERIFICAR_MARGEM_TABLE}
                SET bling_status_margem = 'Pendente',
                    verificado = false,
                    aprovado_por = NULL
                WHERE pedido_bling = :pedido_bling
                """  # noqa: S608
            ),
            {"pedido_bling": str(pedido_bling)},
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "verificar_margem_pendente_patch_failed",
            pedido_bling=str(pedido_bling),
            error=str(e)[:200],
        )


async def _frases_sem_minima_dos_outros_itens(
    session: AsyncSession,
    *,
    bling_order_item_id: UUID,
    pedido_bling: int | str | None,
) -> list[str]:
    """As frases dos OUTROS itens do pedido em margem baixa por falta de mínima
    (M-506, 05/12/2026: sem categoria de venda, sem conta ou sem Margem mínima
    na conta), sem repetir. Mesma régua do robô (_ATTENTION_MARGEM_SQL com
    motivo): a Condição de venda do produto e o Aguardando Devolução suspendem."""
    if pedido_bling is None:
        return []
    frases = (await session.execute(
        text(
            f"""
            SELECT array_agg(DISTINCT {_MOTIVO_SEM_MINIMA_FRASE_SQL})
                       FILTER (WHERE {_ATTENTION_MARGEM_SQL}
                                 AND ({_MOTIVO_SEM_MINIMA_SQL}) IS NOT NULL)
            FROM {_VERIFICAR_MARGEM_TABLE} v
            WHERE v.pedido_bling = :pedido_bling
              AND v.bling_order_item_id <> :id
            """  # noqa: S608
        ),
        {"pedido_bling": str(pedido_bling), "id": str(bling_order_item_id)},
    )).scalar()
    return [str(f) for f in (frases or ()) if f]


async def _status_do_saldo_efetivo(
    session: AsyncSession,
    actor_id: UUID,
    *,
    bling_order_item_id: UUID,
    pedido_bling: int | str | None,
    sku: str | None,
    margem_final: Decimal | float | None,
    margem_minima: Decimal | float | None,
    data_especial: bool,
    motivo: dict | None,
) -> tuple[str, list[str]]:
    """O status do pedido depois da edição do Saldo Efetivo (lápis que grava no
    Bling e saldo manual de ML/Shopee/TikTok). Devolve (status, frases).

    - Item editado com a margem recalculada ≥ mínima (ou sem critério, ou com a
      Condição de venda) e nenhum OUTRO item do pedido sem mínima → Aprovado.
    - Item editado abaixo da mínima (número) → Pendente, como sempre foi (a
      edição mexeu na margem, a decisão volta para a pessoa).
    - Só falta de mínima (M-506, 05/12/2026) — no item editado ou em outro item
      do mesmo pedido: não aprova sozinho. A decisão vale para o pedido inteiro,
      então aprovar pelo item saudável liberaria junto o item sem conta. Se uma
      pessoa já decidiu (Aprovado ou Reprovado gravado), a decisão fica: o
      motivo não mudou com o saldo, e desfazer faria o robô segurar de novo o
      que ela aprovou ("Linha com decisão gravada não muda nem é segurada de
      novo"). Sem decisão gravada → Pendente.
    `frases`: as dos itens que seguram por falta de mínima (este e os outros),
    sem repetir — o aviso da tela diz o porquê com elas."""
    outros = await _frases_sem_minima_dos_outros_itens(
        session, bling_order_item_id=bling_order_item_id, pedido_bling=pedido_bling
    )
    frases: list[str] = []
    for f in ([motivo["frase"]] if motivo and not data_especial else []) + outros:
        if f and f not in frases:
            frases.append(f)
    item_ok = data_especial or (
        motivo is None
        and (margem_minima is None or margem_final is None or margem_final >= margem_minima)
    )

    if item_ok and not outros:
        # Margem ok → aprova o pedido no DaVinci (status='Aprovado',
        # verificado=True). update_bling=False: o pedido já foi patcheado
        # financeiramente, não mexemos na situação do Bling aqui.
        await _apply_bling_decision_by_pedido(
            session,
            actor_id,
            pedido_bling=pedido_bling,
            sku=sku,
            new_status="Aprovado",
            update_bling=False,
        )
        return "Aprovado", frases

    abaixo_por_numero = not item_ok and motivo is None
    if not abaixo_por_numero and pedido_bling is not None:
        order = await _find_bling_order_by_pedido(session, str(pedido_bling), sku)
        if order is not None and (order.status or "") in ("Aprovado", "Reprovado"):
            logger.info(
                "saldo_efetivo_decisao_gravada_mantida",
                pedido_bling=str(pedido_bling),
                status=order.status,
                frases_sem_minima=frases,
            )
            return str(order.status), frases

    # Margem abaixo da mínima ou item sem mínima → NÃO aprova automaticamente;
    # o pedido fica/permanece Pendente para decisão manual (sem tocar no Bling).
    await _mark_pedido_pendente_by_pedido(session, pedido_bling=pedido_bling, sku=sku)
    return "Pendente", frases


async def _find_bling_order_by_pedido(
    session: AsyncSession,
    pedido_bling: str,
    sku: str | None,
) -> BlingOrder | None:
    stmt = (
        select(BlingOrder)
        .where(BlingOrder.numero == pedido_bling)
        .where(BlingOrder.bling_id.is_not(None))
    )
    if sku:
        stmt = stmt.where(BlingOrder.item_codigo == sku)
    return (
        await session.execute(stmt.order_by(BlingOrder.item_index.asc()).limit(1))
    ).scalar_one_or_none()


async def _global_bling_client(session: AsyncSession) -> BlingClient | None:
    integ = (
        await session.execute(
            select(Integration)
            .where(Integration.platform == IntegrationPlatform.BLING)
            .where(Integration.status == "active")
            .where(Integration.store_id.is_(None))
            .order_by(Integration.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if integ is None:
        return None
    return BlingClient(decrypt_json(integ.credentials), integration_id=integ.id)


def _bling_error_message(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        fields = error.get("fields")
        if isinstance(fields, list) and fields:
            first = fields[0]
            if isinstance(first, dict) and first.get("msg"):
                return str(first["msg"])
        for key in ("description", "message"):
            if error.get(key):
                return str(error[key])
    return None
