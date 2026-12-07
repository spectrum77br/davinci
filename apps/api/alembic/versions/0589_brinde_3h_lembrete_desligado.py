"""Pedido não pago: a oferta do brinde volta para 3 h e o lembrete sai (o dono, 07/12/2026)

O dono, 07/12/2026: "a parte de aguardando pagamento que envia o brinde, lá temos problemas
com a janela, porque está sendo pouco tempo. Tiramos a 1ª mensagem de confirmação e voltamos
só com 1, depois de 3 horas do carrinho parado." Com a oferta às 20 h, sobravam umas 4 h até a
plataforma cancelar o pedido não pago (24 h).

SÓ DADOS, três passos (nenhuma coluna muda):

1. `atendimento_automacao_regras`: a oferta do brinde (`shopee_nao_pago_brinde`,
   `tiktok_nao_pago_brinde`) passa de 1200 para 180 minutos. Só a regra que está em 1200 (a
   que alguém ajustou à mão fica como está). O modo, o `ligada_desde` e o `enviar_desde` não
   mudam: a loja que envia continua enviando, sem recomeçar a fila.

2. `atendimento_automacao_registros`: a oferta que JÁ ESTÁ na fila (`agendado`) dessas regras
   foi marcada para 20 h depois do pedido e o motor não recalcula a hora de quem já está na
   fila. Passa para `pedido + 3 h`, nunca antes de agora (o `GREATEST(..., now())`: a validade
   da linha conta da hora marcada, e uma hora no passado mataria a oferta do pedido antigo).
   Só adianta: a linha que já venceria antes disso fica como está. Fora da janela (9h–21h) o
   motor empurra para a abertura seguinte, como sempre. Na hora do deploy saem de uma vez as
   ofertas dos pedidos não pagos com mais de 3 h (em 07/12/2026, 13h17: 81 das 101 na fila),
   no ritmo do motor (até 50 por regra por rodada).

3. `atendimento_automacao_regras`: o lembrete sem brinde (`shopee_nao_pago_lembrete`,
   `tiktok_nao_pago_lembrete`) vai para `desligado`, como o Desligar da tela (`ligada_desde` e
   `enviar_desde` vazios). O lembrete que está na fila sai como `pulado: regra_desligada` na
   hora dele (o motor lê o modo da regra ao decidir); o que já foi enviado fica no histórico.
   A automação continua no catálogo (o filtro "Aguardando pagamento" lê o histórico dela).

Esperado na produção (07/12/2026): 20 regras da oferta em 180 (14 Shopee, 6 TikTok) e 20 do
lembrete em `desligado`. Conferir depois do upgrade:
    SELECT automacao, modo, atraso_min, count(*) FROM davinci.atendimento_automacao_regras
     WHERE automacao LIKE '%nao_pago_%' GROUP BY 1, 2, 3 ORDER BY 1;

O código de antes com estes dados: a oferta sairia às 3 h pela regra (o atraso vem da linha da
regra, não do catálogo) e ninguém poria o brinde sozinho (o botão continua). O código novo sem
esta migration: a oferta seguiria às 20 h e o lembrete continuaria saindo.

`SET LOCAL lock_timeout = '5s'`: o motor das mensagens lê e escreve as duas tabelas a cada 2
minutos; se algo as segurar por mais de 5 s, a migration desiste sem mudar nada e é só rodar de
novo.

DOWNGRADE: não desfaz. Não dá para saber quais regras estavam em 1200 nem quais lembretes
estavam ligados sem guardar o estado de antes, e voltar a fila para as 20 h atrasaria ofertas
já adiantadas. Para voltar: a tela de Automações (o atraso e o Ligar de cada loja).

ENCADEAMENTO: vem depois da 0588_flex_pedido_anuncios (a ponta do main em 07/12/2026, 14h).
Quem publicar outra 0589 por último reencadeia a sua e confere `alembic heads` com UMA ponta
só antes do deploy.

Revision ID: 0589_brinde_3h_lembrete_desligado
Revises: 0588_flex_pedido_anuncios
Create Date: 2026-12-07
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

from alembic import op

revision: str = "0589_brinde_3h_lembrete_desligado"
down_revision: str | None = "0588_flex_pedido_anuncios"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

REGRAS = "atendimento_automacao_regras"
FILA = "atendimento_automacao_registros"
OFERTAS = ("shopee_nao_pago_brinde", "tiktok_nao_pago_brinde")
LEMBRETES = ("shopee_nao_pago_lembrete", "tiktok_nao_pago_lembrete")
ATRASO_ANTES = 1200
ATRASO_NOVO = 180


def _lista(nomes: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in nomes)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    novo = f"GREATEST(f.evento_em + interval '{ATRASO_NOVO} minutes', now())"
    # 1 e 2 juntos: a fila só anda nas regras que mudaram.
    op.execute(
        "WITH mudadas AS ("
        f'  UPDATE "{SCHEMA}".{REGRAS}'
        f"     SET atraso_min = {ATRASO_NOVO}, updated_at = now()"
        f"   WHERE automacao IN ({_lista(OFERTAS)}) AND atraso_min = {ATRASO_ANTES}"
        "  RETURNING automacao, integration_id"
        ") "
        f'UPDATE "{SCHEMA}".{FILA} AS f'
        f"   SET devido_em = {novo}, updated_at = now()"
        "  FROM mudadas AS m"
        " WHERE f.automacao = m.automacao AND f.integration_id = m.integration_id"
        "   AND f.estado = 'agendado' AND f.evento_em IS NOT NULL"
        f"   AND {novo} < f.devido_em"
    )
    # 3. O lembrete sai.
    op.execute(
        f'UPDATE "{SCHEMA}".{REGRAS}'
        "   SET modo = 'desligado', ligada_desde = NULL, enviar_desde = NULL, updated_at = now()"
        f" WHERE automacao IN ({_lista(LEMBRETES)}) AND modo <> 'desligado'"
    )


def downgrade() -> None:
    # De propósito vazio: ver o DOWNGRADE no cabeçalho.
    pass
