"""chaves estrangeiras de contas, usuários e respostas prontas para o cadastro de equipes

M-921 (Prévia 165 E2, 15/12/2026). Até aqui o número da equipe era solto, e o CHECK (1, 2, 3)
impedia a Equipe 4. Agora quem diz que equipe existe é a tabela `equipes` (0658).

ESTRUTURA (nenhum dado muda), nesta ordem:
- users.commercial_team → equipes.numero (RESTRICT), e sai o CHECK (1, 2, 3);
- store_info.commercial_team → equipes.numero (RESTRICT), e sai o CHECK (1, 2, 3);
- store_info.sales_team → equipes.id (RESTRICT);
- atendimento_modelos.equipe → equipes.id (RESTRICT);
- atendimento_modelos_desativados.equipe → equipes.id (CASCADE: some com a equipe).
Com o RESTRICT, apagar equipe em uso dá erro: quem exclui passa tudo para outra equipe antes
(routers/equipes.py).

FICAM SEM CHAVE: `alerts.equipe` e `pricing_tarefas_resumo.equipes` (retratos do dia) e
`users.sales_teams` (lista em JSON, com os códigos soltos 201 e 10001).

ANTES de mexer, confere: com valor que não é de equipe nenhuma, PARA com a lista e nada muda.

TRAVAS: users antes de store_info, como a 0445 (a API lê users no login e depois store_info na
mesma transação; na ordem contrária pode dar deadlock), e a trava mais forte primeiro, para não
pedir mais no meio com alguém esperando. Enquanto espera a trava, toda leitura de `users` fica na
fila atrás dela, e toda rota com login lê `users`: por isso o `lock_timeout` é curto (5 s). Os
robôs seguram essas tabelas por até 2 min (medido em produção em 16/12): aí ela desiste, nada muda
e é só rodar de novo.

DEPLOY: só com a M-920 no ar. A API de antes dela recusa número maior que 3 na RESPOSTA: com uma
equipe 4 gravada, Contas e Usuários dariam 500.

DOWNGRADE: com `commercial_team` fora de 1/2/3 (conta ou usuário), PARA com a lista e nada muda;
senão tira as 5 chaves e volta os dois CHECKs.

Revision ID: 0659_equipes_chaves
Revises: 0658_equipes
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration, sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0659_equipes_chaves"
down_revision: str | None = "0658_equipes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# (tabela, coluna, coluna de `equipes`, ON DELETE), na ordem em que entram.
CHAVES: tuple[tuple[str, str, str, str], ...] = (
    ("users", "commercial_team", "numero", "RESTRICT"),
    ("store_info", "commercial_team", "numero", "RESTRICT"),
    ("store_info", "sales_team", "id", "RESTRICT"),
    ("atendimento_modelos", "equipe", "id", "RESTRICT"),
    ("atendimento_modelos_desativados", "equipe", "id", "CASCADE"),
)
COM_CHECK = ("users", "store_info")


def _nome(tabela: str, coluna: str) -> str:
    return f"fk_{tabela}_{coluna}_equipes"


def _parar_se(condicao: str, chaves, aviso: str) -> None:
    achados = [
        f"{tabela}.{coluna} = {valor}: {n} linha(s)"
        for tabela, coluna, alvo, _regra in chaves
        for valor, n in op.get_bind().execute(
            sa.text(
                f'SELECT t.{coluna}, count(*) FROM "{SCHEMA}".{tabela} t'
                f" WHERE t.{coluna} IS NOT NULL AND {condicao.format(coluna=coluna, alvo=alvo)}"
                " GROUP BY 1 ORDER BY 1"
            )
        )
    ]
    if achados:
        raise RuntimeError(f"0659_equipes_chaves: {aviso}. Nada feito. " + "; ".join(achados))


def _travar() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for tabela in COM_CHECK:
        op.execute(f'LOCK TABLE "{SCHEMA}".{tabela} IN ACCESS EXCLUSIVE MODE')


def upgrade() -> None:
    _parar_se(
        f'NOT EXISTS (SELECT 1 FROM "{SCHEMA}".equipes e WHERE e.{{alvo}} = t.{{coluna}})',
        CHAVES,
        "há equipe que não está no cadastro",
    )
    _travar()
    for tabela, coluna, alvo, regra in CHAVES:
        nome = _nome(tabela, coluna)
        op.execute(
            f'ALTER TABLE "{SCHEMA}".{tabela} ADD CONSTRAINT {nome} FOREIGN KEY ({coluna})'
            f' REFERENCES "{SCHEMA}".equipes ({alvo}) ON DELETE {regra} NOT VALID'
        )
        op.execute(f'ALTER TABLE "{SCHEMA}".{tabela} VALIDATE CONSTRAINT {nome}')
        if coluna == "commercial_team":
            op.execute(
                f'ALTER TABLE "{SCHEMA}".{tabela} DROP CONSTRAINT ck_{tabela}_commercial_team_valid'
            )


def downgrade() -> None:
    _parar_se(
        "t.{coluna} NOT IN (1, 2, 3)",
        [c for c in CHAVES if c[1] == "commercial_team"],
        "há conta ou usuário em equipe além das três de antes",
    )
    _travar()
    for tabela, coluna, _alvo, _regra in CHAVES:
        op.execute(f'ALTER TABLE "{SCHEMA}".{tabela} DROP CONSTRAINT {_nome(tabela, coluna)}')
        if coluna == "commercial_team":
            op.execute(
                f'ALTER TABLE "{SCHEMA}".{tabela} ADD CONSTRAINT'
                f" ck_{tabela}_commercial_team_valid CHECK (commercial_team IN (1, 2, 3))"
            )
