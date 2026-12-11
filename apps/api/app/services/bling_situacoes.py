"""Situações de pedido do Bling usadas pelas regras do DaVinci — fonte única.

Regra (Eduardo, 03/09/2026): o estado "etiqueta emitida/enviada, esperando a
agência confirmar" DEIXA de ser a situação customizada 83965 ("Enviado
Etiqueta") e passa a ser a situação NATIVA do Bling **21 ("Em digitação")**.
Tudo que o sistema fazia com 83965 (mover o pedido quando a etiqueta sobe,
badge vermelho provisório no Controle de Estoque, triagem de margem, sweeps
83965→15 quando o marketplace confirma o envio, etc.) passa a valer pra 21.

O 83965 continua RECONHECIDO como legado: pedidos que já estavam nele antes
da troca precisam continuar contando como "etiqueta enviada". Por isso as
checagens usam `SITUACOES_ENVIADO_ETIQUETA` (as duas), e só quem MOVE o
pedido usa `SITUACAO_ENVIADO_ETIQUETA` (a nova, 21).

Os módulos antigos declaravam essas constantes localmente (estoque.py,
margens.py, nf.py, bling_orders.py…) ora como str, ora como int — as duas
formas estão aqui pra não espalhar `str()`/`int()` pelas regras.
"""

from __future__ import annotations

# --- nativas do Bling ------------------------------------------------------
SITUACAO_EM_ABERTO = 6
SITUACAO_ATENDIDO = 9
SITUACAO_CANCELADO = 12
SITUACAO_EM_ANDAMENTO = 15
SITUACAO_EM_DIGITACAO = 21

# --- "etiqueta enviada" ------------------------------------------------------
# Nova canônica (nativa "Em digitação"): é pra ONDE o pedido vai quando a
# etiqueta sobe pro DaVinci.
SITUACAO_ENVIADO_ETIQUETA = SITUACAO_EM_DIGITACAO
# Legado (customizada "Enviado Etiqueta"): pedidos antigos ficam nela.
SITUACAO_ENVIADO_ETIQUETA_LEGADO = 83965
# Tudo que significa "etiqueta enviada" — usar nas CHECAGENS.
SITUACOES_ENVIADO_ETIQUETA: tuple[int, ...] = (
    SITUACAO_ENVIADO_ETIQUETA,
    SITUACAO_ENVIADO_ETIQUETA_LEGADO,
)

# Versões em texto (bling_orders.situacao é TEXT no banco).
SITUACAO_ENVIADO_ETIQUETA_STR = str(SITUACAO_ENVIADO_ETIQUETA)
SITUACAO_ENVIADO_ETIQUETA_LEGADO_STR = str(SITUACAO_ENVIADO_ETIQUETA_LEGADO)
SITUACOES_ENVIADO_ETIQUETA_STR: tuple[str, ...] = tuple(
    str(s) for s in SITUACOES_ENVIADO_ETIQUETA
)
# Pronto pra interpolar em SQL: ('21', '83965')
SITUACOES_ENVIADO_ETIQUETA_SQL = (
    "(" + ", ".join(f"'{s}'" for s in SITUACOES_ENVIADO_ETIQUETA_STR) + ")"
)

# Nome exibido pro estado (o que o operador vê no Bling hoje).
NOME_ENVIADO_ETIQUETA = "Em digitação"
NOME_ENVIADO_ETIQUETA_LEGADO = "Enviado Etiqueta"


def eh_enviado_etiqueta(situacao: int | str | None) -> bool:
    """True se `situacao` (int ou str) é um dos estados "etiqueta enviada"."""
    if situacao is None:
        return False
    return str(situacao).strip() in SITUACOES_ENVIADO_ETIQUETA_STR

# --- pós-venda (customizadas do Bling) ---------------------------------------
# Atendimento (01/10/2026, etiqueta = status): o pedido em "Aguardando
# Cancelamento" vira a etiqueta Ag. cancelamento (MENOS a trava do robô da
# Margem — `services/atendimento/etiqueta_fatos.ag_cancelamento_visivel`), e
# o em "Aguardando Devolução", a etiqueta Devolução. Os módulos antigos que
# ainda declaram 83955/83957 localmente (nf, margens, margem_auto_hold,
# aprovar_margem, estoque, devolutions, bling_orders, devolucao_rastreio_sync)
# continuam como estão; código NOVO usa estas.
SITUACAO_AGUARDANDO_CANCELAMENTO = 83955
SITUACAO_AGUARDANDO_DEVOLUCAO = 83957
# Versões em texto (bling_orders.situacao é TEXT no banco).
SITUACAO_AGUARDANDO_CANCELAMENTO_STR = str(SITUACAO_AGUARDANDO_CANCELAMENTO)
SITUACAO_AGUARDANDO_DEVOLUCAO_STR = str(SITUACAO_AGUARDANDO_DEVOLUCAO)
NOME_AGUARDANDO_CANCELAMENTO = "Aguardando Cancelamento"
NOME_AGUARDANDO_DEVOLUCAO = "Aguardando Devolução"

# --- depois do envio (customizadas do Bling) ----------------------------------
# Situações que o pedido só alcança DEPOIS que a peça saiu do estoque: a
# entrega e o caminho da devolução (Aguardando Devolução → Devolvido Estoque /
# Manutenção / Sucata / Resolvido; Perdimento). Flex, 23/11/2026: o pedido
# 309723 foi entregue (83953) e o aviso "sem peça em São Bernardo" voltou,
# porque a régua do Flex só conhecia Em andamento/Atendido como "já saiu".
SITUACAO_ENTREGUE = 83953
SITUACAO_PERDIMENTO = 83956
SITUACAO_DEVOLVIDO_ESTOQUE = 83963
SITUACAO_MANUTENCAO = 84677
SITUACAO_SUCATA = 545901
SITUACAO_RESOLVIDO = 545902
SITUACOES_DEPOIS_DO_ENVIO: tuple[int, ...] = (
    SITUACAO_ENTREGUE,
    SITUACAO_PERDIMENTO,
    SITUACAO_AGUARDANDO_DEVOLUCAO,
    SITUACAO_DEVOLVIDO_ESTOQUE,
    SITUACAO_MANUTENCAO,
    SITUACAO_SUCATA,
    SITUACAO_RESOLVIDO,
)
SITUACOES_DEPOIS_DO_ENVIO_STR: tuple[str, ...] = tuple(str(s) for s in SITUACOES_DEPOIS_DO_ENVIO)

# --- etiqueta que não imprime ------------------------------------------------
# Eduardo, 11/12/2026: "quando o pedido estiver em aguardando cancelamento, não
# pode aparecer para imprimir etiqueta". Vale também para o já Cancelado. As
# rotas de impressão (routers/estoque.py) recusam com 409 e a tela Pedidos
# (routers/pedido_expedicao.py, `nao_imprime`) troca o Imprimir pelo nome da
# situação. {situação em texto: (código da recusa, nome curto na tela)}.
SITUACOES_SEM_IMPRESSAO: dict[str, tuple[str, str]] = {
    SITUACAO_AGUARDANDO_CANCELAMENTO_STR: (
        "pedido_aguardando_cancelamento",
        "Aguardando cancelamento",
    ),
    str(SITUACAO_CANCELADO): ("pedido_cancelado", "Cancelado"),
}
