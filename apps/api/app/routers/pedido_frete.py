"""Pedidos 2 › resumo do pedido: o Frete da plataforma (M-179 item 8).

O frete é o `venda_frete` da Conciliação (`conciliacao_pedidos`, pelo `pedido_bling`), que mora
no banco do DaVinci: a tela do ERP o lê aqui com o login da pessoa, como o Produtos 2 lê o
/api/produto-regras/lista, e junta ao resumo que o ERP monta (detalhe da venda + composições dos
kits). Só leitura; a Conciliação e o cálculo do frete não mudam.

Arquivo da frente P2SRV (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §P2SRV-4 — GET /{numero}/frete, para
quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`).
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])
