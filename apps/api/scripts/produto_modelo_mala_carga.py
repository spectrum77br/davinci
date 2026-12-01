"""APOSENTADO em 01/12/2026 (M-210 item 6): a carga do Modelo NOSSO das malas no Modelo DIGITADO.

Este roteiro (30/11/2026) gravava o modelo nosso da mala (Lisa M2…), lido do nome do produto, no
Modelo DIGITADO (`produto_regras.modelo`). Desde a M-210 o modelo nosso da mala é o PRODUTO MODELO
(`produto_regras.produto_modelo_id`, um nome de Cadastros › Produtos modelo do centro Mala: "M2
Lisa") e o Modelo da tela é o "Modelo do certificado" (vazio sem certificado). O pedido manda que
este roteiro não volte a preencher o modelo: ele não grava mais nada e só avisa.

A carga de agora é scripts/produto_modelo_carga_m210.py (o digitado dos 16 nomes vira o Produto
modelo; simula por padrão, `--gravar` grava com a cópia antes).

Uso (só avisa e sai com código 2, sem abrir o banco):
    docker compose ... exec -T api python -m scripts.produto_modelo_mala_carga
"""

# ruff: noqa: T201

from __future__ import annotations

import sys

AVISO = (
    "scripts.produto_modelo_mala_carga foi APOSENTADO em 01/12/2026 (M-210): o modelo da mala é o "
    "Produto modelo (Cadastros › Produtos modelo), não o Modelo digitado. Nada foi lido nem "
    "gravado. A carga de agora: python -m scripts.produto_modelo_carga_m210 (simula; --gravar "
    "grava)."
)


def main(argv: list[str] | None = None) -> int:
    """Não grava nada: avisa que o roteiro foi aposentado e aponta o novo."""
    print(AVISO, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
