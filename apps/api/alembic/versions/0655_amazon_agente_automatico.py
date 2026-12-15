"""atendimento: a Amazon no automático do agente — só dado

Marco, 15/12/2026: "temos que liberar a Amazon pro agente do atendimento também responder
automaticamente". Até aqui a Amazon nunca saía sozinha: a plataforma estava em
`constantes.PLATAFORMAS_SEM_AUTO` (saiu no mesmo commit) e os canais dela ficavam em `humano`
(a equipe responde pelo DaVinci; o agente só sugeria).

Põe em `auto` os canais de e-mail da Amazon que JÁ estão em `humano` com o agente ligado
(`agente = true`) e têm integração — em produção, no dia: kfa, kia, nexus e poofy. É o mesmo que
trocar o modo em Atendimento › Lojas e modo; vai por migration porque a decisão é do dono e
ninguém daqui tem o banco de produção na mão (mesmo caminho da 0456).

Ficam como estão: a Amazon em `observar` (o DaVinci só lê: ninguém responde por aqui), a Amazon
só de e-mail sem integração e qualquer canal com o agente desligado — ligar o automático nesses
é decisão de pessoa, na tela.

As listas de assunto do canal não mudam: com a liberação de 15/12/2026
(`atendimento_agente_solto`) o assunto fora das listas não segura o rascunho do agente; com ela
desligada, o canal em `auto` de listas vazias não manda nada sozinho.

Só imprime quantos mudou (o deploy grava a saída do alembic em /var/log/davinci-deploy.log).

DOWNGRADE: volta para `humano` os canais de e-mail da Amazon em `auto` (antes desta migration
nenhum podia estar: a plataforma não saía sozinha).

Revision ID: 0655_amazon_agente_automatico
Revises: 0654_garantia_sac_laudo
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0655_amazon_agente_automatico"
down_revision: str | None = "0654_garantia_sac_laudo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    conn = op.get_bind()
    mudou = conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".atendimento_canais '  # noqa: S608 — nome fixo daqui
            "SET modo = 'auto' "
            "WHERE plataforma = 'amazon' AND canal = 'email' AND modo = 'humano' "
            "AND agente IS TRUE AND integration_id IS NOT NULL"
        )
    ).rowcount
    print(f"0655: {mudou} canal(is) da Amazon de humano para auto (o agente responde sozinho)")


def downgrade() -> None:
    conn = op.get_bind()
    voltou = conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".atendimento_canais '  # noqa: S608 — nome fixo daqui
            "SET modo = 'humano' "
            "WHERE plataforma = 'amazon' AND canal = 'email' AND modo = 'auto'"
        )
    ).rowcount
    print(f"0655 (downgrade): {voltou} canal(is) da Amazon de auto para humano")
