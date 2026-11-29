"""Cadastros › Pedidos transições (M-172): o quadro de transições de situação dos pedidos.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE, para as frentes
não mexerem juntas no main.py). Contrato: ~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md
§SIT-1 — rotas, permissões (ver: `cadastro_produtos` view; criar, editar e excluir: só
administrador) e o JSON exato. Tabela: models/pedido_situacao.PedidoTransicao (migration 0532).
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/pedido-transicoes", tags=["cadastros"])
