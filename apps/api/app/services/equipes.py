"""Códigos de equipe compartilhados pelo DaVinci e pelo ERP."""

# A "Equipe" da tela de Lojas (`store_info.commercial_team`: 1, 2, 3) e a
# equipe de vendas da loja (`sales_team`: 101, 102, 103) são a MESMA coisa
# desde 03/11/2026 (Eduardo: "a equipe 1 é o londres... equipe 2 é israel,
# equipe 3 é marrocos"; trocar a equipe da loja troca quem a vê).
EQUIPE_DE_VENDAS_DO_NUMERO: dict[int, int] = {1: 101, 2: 102, 3: 103}
NUMERO_DA_EQUIPE_DE_VENDAS: dict[int, int] = {v: k for k, v in EQUIPE_DE_VENDAS_DO_NUMERO.items()}


def equipe_de_vendas(numero: int | None) -> int | None:
    """Equipe 1/2/3 da loja → 101/102/103 (None = sem equipe)."""
    return EQUIPE_DE_VENDAS_DO_NUMERO.get(numero) if numero is not None else None


def numero_da_equipe(sales_team: int | None) -> int | None:
    """101/102/103 → Equipe 1/2/3; código fora das três (ou None) → None."""
    return NUMERO_DA_EQUIPE_DE_VENDAS.get(sales_team) if sales_team is not None else None
