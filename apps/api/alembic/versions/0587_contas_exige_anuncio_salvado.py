"""Vendas › Contas: caixinha "Salvado" por conta (M-586)

Pedido M-586 do dono (07/12/2026, Prévia 108 aprovada, fatos da P-583): "Existem duas condições
de produto, novo e salvado. Preciso que coloque uma flag salvado. Nas contas que tiverem essa flag
ativa, vai exigir anúncio, seja feito na conta, e caso não seja feito, ele vai ficar como uma
pendência."

ESTRUTURA (só aditiva, molde da 0552): a coluna `pricing_accounts.exige_anuncio_salvado` BOOLEAN
NOT NULL DEFAULT false. Uma por linha de `pricing_accounts`, ou seja, por conta+departamento. No
ML o Clássico e o Premium gravam juntos (o par, routers/pricing._CAMPOS_DO_PAR); a coluna de
catálogo (filha) não usa a dela: segue a da conta base, como a integração. O ADD COLUMN com
DEFAULT constante é só metadado no Postgres (nada é reescrito). Não tem relação com a categoria
de venda "salvado" (margem/frete): a regra olha só a Condição do produto.

CARGA INICIAL (aprovada pelo dono; anúncio pausado conta como anúncio): marcadas as contas de
Kit da Shopee abaixo, pelo nome exato (`lower(btrim(name))`) e pelo departamento (a raiz do
segmento da conta). As outras ficam desmarcadas (Eletro: nenhuma).
    Mala:    inova, kfa, minas, poofy
    Celular: aguiar, atlas, atv, barbosa, lucas mei, luno, mega, oliveira, victor mei, vita, vr
Esperado na produção (07/12/2026): 15 linhas marcadas (4 na Mala, 11 no Celular). Conferir
depois do upgrade:
    SELECT s.slug, a.platform, a.name FROM davinci.pricing_accounts a
      JOIN davinci.segments s ON s.id = a.segment_id
     WHERE a.exige_anuncio_salvado ORDER BY 1, 3;

Com a coluna e o código de antes, nada muda (o código de antes não lê a coluna). O Histórico já
cobre `pricing_accounts` (o gatilho grava a linha inteira, só quando há uma pessoa: a carga
daqui não aparece); a coluna entra nele com o nome "Salvado (exige anúncio)"
(historico/nomes.py).

`SET LOCAL lock_timeout = '5s'` como na 0552: `pricing_accounts` é lida a toda hora (grade,
envio, Conferência); se algo segurar a tabela por mais de 5 s, a migration desiste sem mudar
nada e é só rodar de novo.

DOWNGRADE: apaga a coluna (as marcações se perdem).

ENCADEAMENTO: vem depois da 0584_segmento_sem_condicao_especial (a ponta do main e da produção em
07/12/2026). Já se sabe de outra 0587 depois da 0584: a 0587_camera_video do ramo
feat/video-camera-mega (fora do main em 07/12). Quem publicar por último reencadeia a sua (vira
0588, depois da 0587 do outro), ajusta a tupla do teste da ponta e confere `alembic heads` com UMA
ponta só antes do deploy.

Revision ID: 0587_contas_exige_anuncio_salvado
Revises: 0584_segmento_sem_condicao_especial
Create Date: 2026-12-07
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0587_contas_exige_anuncio_salvado"
down_revision: str | None = "0584_segmento_sem_condicao_especial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pricing_accounts"
COLUNA = "exige_anuncio_salvado"
# Só na carga: departamento (slug da raiz) → as contas de Kit da Shopee marcadas, em minúsculas.
CARGA: dict[str, tuple[str, ...]] = {
    "mala": ("inova", "kfa", "minas", "poofy"),
    "celular": (
        "aguiar",
        "atlas",
        "atv",
        "barbosa",
        "lucas mei",
        "luno",
        "mega",
        "oliveira",
        "victor mei",
        "vita",
        "vr",
    ),
}


def _lista(nomes: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in nomes)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=SCHEMA,
    )
    for dept, nomes in CARGA.items():
        op.execute(
            f'UPDATE "{SCHEMA}".{TABELA} AS a SET {COLUNA} = true'
            f' FROM "{SCHEMA}".segments AS r'
            " WHERE r.id = a.segment_id AND r.parent_id IS NULL"
            f" AND r.slug = '{dept}'"
            " AND a.platform = 'shopee' AND a.canal = 'kit'"
            f" AND lower(btrim(a.name)) IN ({_lista(nomes)})"
        )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
