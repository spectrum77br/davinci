"""WhatsApp: o erro velho do bloqueio sai e o número de conta bloqueada fica pausado (08/12/2026)

O dono, 08/12/2026, vendo a tela "Números do WhatsApp": Dream 2 e Locafacil com o "Último
erro" em vermelho ("A Meta restringiu a conta do WhatsApp") 13 dias depois de a Meta ter
devolvido a conta (25/11), e Salloja e site uranyx com o envio "ligado" numa conta bloqueada
desde 01/12. O código novo deste mesmo commit conserta os dois daqui para a frente
(`zap_entrada._conta_ou_erro`: a devolução limpa o erro; o bloqueio pausa o número e a
devolução NÃO religa sozinha). Esta migration acerta as linhas que já estavam assim.

SÓ DADOS, dois passos na tabela `atendimento_zap_numeros` (nenhuma coluna muda):

1. O número que NÃO está mais restrito (`saude_status <> 'restrito'`) e ainda mostra a frase
   do bloqueio no "Último erro": `ultimo_erro`, `ultimo_erro_code` e `ultimo_erro_em` ficam
   vazios. Só a frase que o aviso de bloqueio gravou (começa com "A Meta restringiu a conta
   do WhatsApp"); erro de outra coisa fica. Na produção em 08/12/2026: 2 linhas (Dream 2 e
   Locafacil). O envio delas NÃO muda (continua ligado).

2. O número de conta bloqueada AGORA (`saude_status = 'restrito'` com a `restricao` gravada
   pelo aviso de bloqueio) que segue com o envio ligado: `envio_ligado = false` e a marca
   `saude.pausado_pela_meta = {code: null, em: <a hora do bloqueio>, origem: account_update}`
   (a mesma que o código novo grava). Com a marca, quando a Meta devolver a conta o envio
   fica esperando o administrador religar na tela, em vez de voltar sozinho. Na produção em
   08/12/2026: 2 linhas (Salloja e site uranyx, conta bloqueada em 01/12; a Meta já recusa
   o que sair por elas, então pausar aqui não tira nada que funcionava).

Conferir depois do upgrade:
    SELECT nome_na_barra, envio_ligado, saude_status, ultimo_erro IS NOT NULL,
           saude ? 'pausado_pela_meta'
      FROM davinci.atendimento_zap_numeros ORDER BY 1;

O código de antes com estes dados: o número pausado continua pausado (a trava do envio lê
`envio_ligado`) e a frase da recusa sairia com o texto genérico da Meta. O código novo sem
esta migration: os 4 números ficariam como estavam até o próximo aviso da Meta.

`SET LOCAL lock_timeout = '5s'`: o webhook e o envio leem e escrevem esta tabela a toda
hora; se algo a segurar por mais de 5 s, a migration desiste sem mudar nada e é só rodar de
novo.

DOWNGRADE: não desfaz. O erro apagado era de um bloqueio que já acabou, e religar o envio
de um número de conta bloqueada não é coisa de voltar sozinha. Para religar: a coluna Envio
da tela "Números do WhatsApp".

ENCADEAMENTO: vem depois da 0590_devolucao_novo_campos (a ponta única do main em 08/12/2026,
origin/main 8eb49682). Quem publicar outra 0591 por último reencadeia a sua e confere
`alembic heads` com UMA ponta só antes do deploy.

Revision ID: 0591_zap_bloqueio_pausa
Revises: 0590_devolucao_novo_campos
Create Date: 2026-12-08
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

from alembic import op

revision: str = "0591_zap_bloqueio_pausa"
down_revision: str | None = "0590_devolucao_novo_campos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

NUMEROS = "atendimento_zap_numeros"
# O começo da frase que o aviso de bloqueio grava (`zap_entrada._FRASE_RESTRICAO_PADRAO`;
# migration não importa o código: o teste confere que os dois batem). Sem % nem _ no
# texto, então serve direto no LIKE. O SQL daqui não tem ":" nem "?" de propósito: o
# `op.execute` passa o texto pelo `text()` do SQLAlchemy, que leria ":nome" como parâmetro
# (por isso `jsonb_exists` no lugar do operador `?` e `to_jsonb(now())` no lugar de to_char).
FRASE = "A Meta restringiu a conta do WhatsApp"
# As chaves da marca (`zap_erros.CHAVE_PAUSADO_PELA_META` e `zap_erros.ORIGEM_CONTA`).
MARCA = "pausado_pela_meta"
ORIGEM = "account_update"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # 1. O erro velho do bloqueio, no número que a Meta já devolveu.
    op.execute(
        f'UPDATE "{SCHEMA}".{NUMEROS}'
        "   SET ultimo_erro = NULL, ultimo_erro_code = NULL, ultimo_erro_em = NULL,"
        "       updated_at = now()"
        f" WHERE saude_status <> 'restrito' AND ultimo_erro LIKE '{FRASE}%'"
    )
    # 2. O número de conta bloqueada agora para de mandar, com a marca do bloqueio.
    op.execute(
        f'UPDATE "{SCHEMA}".{NUMEROS}'
        "   SET envio_ligado = false,"
        f"       saude = saude || jsonb_build_object('{MARCA}', jsonb_build_object("
        "           'code', NULL,"
        "           'em', COALESCE(to_jsonb(saude->>'restricao_em'), to_jsonb(now())),"
        f"           'origem', '{ORIGEM}')),"
        "       updated_at = now()"
        " WHERE saude_status = 'restrito' AND envio_ligado"
        f"   AND saude->>'restricao' LIKE '{FRASE}%'"
        f"   AND NOT jsonb_exists(saude, '{MARCA}')"
    )


def downgrade() -> None:
    # De propósito vazio: ver o DOWNGRADE no cabeçalho.
    pass
