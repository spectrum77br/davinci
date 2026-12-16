"""Senha de letras e números: todos trocam no próximo acesso (M-978)

16/12/2026, Prévia 172 (6 de 6), pedido do dono: "obrigar usuário a ter senha alfanumérica, mínimo
de 2 letras e 2 números", e TODOS trocam no próximo acesso. A regra nova é de services/senha_trava.

DADO: marca `pedir_senha_nova` em quem tem senha, como a 0671, menos o usuário do Gerentão e os de
sistema, que não entram pela tela. Nenhuma senha muda e nenhuma sessão cai: a pessoa entra com a
senha de hoje e o site abre a janela da senha nova, sem "Agora não" (administrador também).

Na produção (16/12/2026): 18 pessoas com senha fora as do sistema; 4 já estavam marcadas.

ORDEM: o código novo antes, como a 0676 já pede. Com o código de antes no ar, a janela que abre é a
dos 4 números: quem trocasse nesse meio tempo ficaria com 4 números e desmarcado.

DOWNGRADE: não desmarca ninguém (não dá para saber quem já estava marcado antes).

Revision ID: 0677_senha_letras_e_numeros
Revises: 0676_usuario_sem_equipe_unica_e_duoke
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0677_senha_letras_e_numeros"
down_revision: str | None = "0676_usuario_sem_equipe_unica_e_duoke"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        UPDATE "{SCHEMA}".users SET pedir_senha_nova = true
         WHERE password_hash IS NOT NULL
           AND open_id NOT LIKE 'system:%' AND open_id NOT LIKE 'gerente:%'
           AND NOT pedir_senha_nova
        """
    )


def downgrade() -> None:
    pass
