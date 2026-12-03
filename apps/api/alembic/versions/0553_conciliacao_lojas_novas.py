"""Conciliação — liga as contas ML, Shopee e TikTok conectadas depois da 0408 (03/12/2026).

O Eduardo: "na conciliação está faltando lojas/contas mercado livre". A 0408 ligou "todas as
lojas ML, Shopee e TikTok ativas" em 15/10; a conta conectada depois nunca entrou: atlas, fiore
e Poofy no ML (vendem: 171, 69 e 26 pedidos no Bling desde 24/10), Injox, Lucas MEI, Luno,
Oliveira e VR na Shopee, VR na TikTok. Daqui em diante entram sozinhas antes das rodadas
(`services/conciliacao_jobs.ligar_lojas_novas`, a mesma regra); esta migration só liga as de
hoje já no deploy, sem esperar a rodada da manhã.

A regra é a da 0408: o nome da conta com o sufixo " (plataforma)" quando o nome existe em outra
plataforma ou já é uma conta (atlas (ml), fiore (ml), Poofy (ml), Injox (shopee), Lucas MEI
(shopee), VR (shopee), VR (tiktok)); o início de todas (24/10/2026, a 0437). A arquivada não
entra e a desligada (`ativa = false`) não volta. Amazon e Temu continuam pela mão. Mesmo nome na
mesma plataforma de uma loja que já está é a mesma conta reconectada: não entra de novo (contaria
duas vezes).

DOWNGRADE: nada — a loja ligada fica (desligar é `ativa = false`); os dados que a rodada
gravou não são apagados. Voltar atrás sem downgrade: `UPDATE davinci.conciliacao_lojas SET
ativa = false WHERE conta IN (…)` com a lista que o upgrade imprime.

Revision ID: 0553_conciliacao_lojas_novas
Revises: 0552_segments_obedece_margem_minima
"""

from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa

from alembic import op

revision: str = "0553_conciliacao_lojas_novas"
down_revision: str | None = "0552_segments_obedece_margem_minima"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
PLATAFORMAS = ["ml", "shopee", "tiktok"]
INICIO = date(2026, 10, 24)

# A mesma consulta de `conciliacao_jobs._LIGAR_NOVAS` em 03/12/2026 (congelada aqui).
_LIGAR = """
WITH novas AS (
    SELECT i.id, i.platform, i.created_at,
           translate(trim(i.name), '/"' || chr(92), '---') AS nome, lower(trim(i.name)) AS chave
      FROM {s}integrations i
     WHERE i.archived_at IS NULL AND i.status = 'active'
       AND i.platform::text = ANY(CAST(:plataformas AS text[]))
       AND trim(coalesce(i.name, '')) <> ''
       AND NOT EXISTS (SELECT 1 FROM {s}conciliacao_lojas c WHERE c.integration_id = i.id)
       AND NOT EXISTS (
           SELECT 1 FROM {s}conciliacao_lojas c JOIN {s}integrations o ON o.id = c.integration_id
            WHERE c.platform = i.platform
              AND (lower(trim(o.name)) = lower(trim(i.name))
                   OR lower(trim(regexp_replace(c.conta, ' *[(][a-z]+[)] *$', '')))
                      = lower(trim(i.name))))
), propostas AS (
    SELECT n.id, n.platform, n.created_at,
           left(CASE WHEN n.chave = 'todas'
                       OR EXISTS (
                        SELECT 1 FROM {s}integrations o
                         WHERE lower(trim(o.name)) = n.chave AND o.platform <> n.platform)
                       OR EXISTS (
                        SELECT 1 FROM {s}conciliacao_lojas c WHERE lower(trim(c.conta)) = n.chave)
                     THEN n.nome || ' (' || n.platform::text || ')'
                     ELSE n.nome END, 128) AS conta
      FROM novas n
), unicas AS (
    SELECT p.*, row_number() OVER (PARTITION BY lower(p.conta) ORDER BY p.created_at, p.id) AS ordem
      FROM propostas p
)
INSERT INTO {s}conciliacao_lojas (id, integration_id, platform, conta, ativa, inicio)
SELECT gen_random_uuid(), u.id, u.platform, u.conta, true, :inicio
  FROM unicas u
 WHERE u.ordem = 1
   AND NOT EXISTS (
       SELECT 1 FROM {s}conciliacao_lojas c WHERE lower(trim(c.conta)) = lower(u.conta))
RETURNING conta, platform::text AS plataforma
"""


def upgrade() -> None:
    ligadas = (
        op.get_bind()
        .execute(
            sa.text(_LIGAR.format(s=f'"{SCHEMA}".')),
            {"plataformas": PLATAFORMAS, "inicio": INICIO},
        )
        .fetchall()
    )
    print(f"[0553] conciliacao_lojas ligadas={[f'{r[0]}/{r[1]}' for r in ligadas]}")


def downgrade() -> None:
    pass
