"""Quem vê o Pedidos 2 (e o Produtos 2): a mesma régua do portão do DaVinci ERP.

As rotas do DaVinci que a tela do ERP chama com o login da pessoa (M-173 situações do pedido,
M-179 frete, M-180 alterações) valem para quem abre o Pedidos 2 — e o Pedidos 2 só abre para quem
passa em `services/erp_acesso.liberado` (o Caddy pergunta em /api/erp-gate/authorize e o menu lê a
chave `erp` do /api/auth/me pela MESMA função). Assim as três nunca discordam: quem não entra no
ERP também não lê estas rotas por fora.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import User
from app.services import erp_acesso
from app.services.equipes import equipes_do_cadastro


async def require_erp_pedidos(user: Annotated[User, Depends(require_active_user)]) -> User:
    if not erp_acesso.liberado(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedido_produtos(
    user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    """11/12/2026 (Marco): quem mexe nos produtos do pedido (Alterar, Incluir e Tirar): o
    administrador com o Pedidos inteiro e as três equipes de venda
    (`erp_acesso.altera_produtos_do_pedido`). A rota ainda confere a cerca da pessoa.
    14/12/2026 (Marco: "tem que deixar as equipes mudar a situação"): a mesma régua abre o painel
    das Situações e o Mudar situação (routers/pedido_situacoes.py).
    15/12/2026 (M-925): "de equipe" é quem tem o código de uma equipe do cadastro, lido aqui."""
    await equipes_do_cadastro(session)
    if not erp_acesso.altera_produtos_do_pedido(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedidos_ler(user: Annotated[User, Depends(require_active_user)]) -> User:
    """Quem LÊ os pedidos: o Pedidos inteiro (`liberado`) ou o de consulta (09/12/2026, a
    permissão `erp_pedidos` dos grupos, `erp_acesso.ve_pedidos`). Só para rotas de leitura que
    passam a resposta pela cerca da pessoa (services/pedidos_consulta); as que mudam o pedido
    seguem em `require_erp_pedidos`."""
    if not (erp_acesso.liberado(user) or erp_acesso.ve_pedidos(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedidos_do_estoque(user: Annotated[User, Depends(require_active_user)]) -> User:
    """10/12/2026 (migração do Controle de Estoque para a tela Pedidos): as colunas que eram do
    Controle de Estoque (Status na plataforma, Envio e Chamado) só para o Pedidos inteiro
    (`liberado`) e para quem lê os pedidos de consulta COM o Controle de Estoque "ver" (o pessoal do
    estoque, o mesmo `imprime` da tela, static/nivel.js). Quem tem só a permissão `erp_pedidos` dos
    grupos segue como em 09/12, sem elas. A resposta passa pela cerca da pessoa.
    17/12/2026: o Chamado saiu daqui (POST /api/pedidos-venda/chamados é `require_pedidos_ler`; a
    caixinha Chamado do grupo decide)."""
    if erp_acesso.liberado(user):
        return user
    ver_estoque = ((user.permissions or {}).get("controle_estoque") or {}).get("view") is True
    if not (ver_estoque and erp_acesso.ve_pedidos(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedidos_do_envio(user: Annotated[User, Depends(require_active_user)]) -> User:
    """14/12/2026: a coluna Envio da lista de Pedidos também para quem tem a linha "Pedidos — Envios
    Melhor Envio" dos grupos (`erp_acesso.ve_melhor_envio`) sem o Controle de Estoque: a etiqueta do
    envio próprio se faz no painel que abre nela. A rota só entrega a essa pessoa o Envio; o Status
    na plataforma segue de `require_pedidos_do_estoque`."""
    if erp_acesso.ve_melhor_envio(user):
        return user
    return await require_pedidos_do_estoque(user)


async def require_pedidos_ler_dos_grupos(
    user: Annotated[User, Depends(require_active_user)],
) -> User:
    """10/12/2026 (revisão da migração do estoque): leitura que é do Pedidos dos grupos (09/12) e
    não do trabalho do estoque — a subaba Manutenção (custo do produto e valor do serviço). Entra o
    Pedidos inteiro (`liberado`) e quem tem a permissão `erp_pedidos` "ver"; o operador de estoque
    que só tem o Controle de Estoque não entra (antes de 10/12 ele também não entrava)."""
    if erp_acesso.liberado(user):
        return user
    ver = ((user.permissions or {}).get("erp_pedidos") or {}).get("view") is True
    if not (ver and erp_acesso.ve_pedidos(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedidos_devolucao(
    user: Annotated[User, Depends(require_active_user)],
) -> User:
    """M-959 (16/12/2026): a subaba Pedidos › Devolução: o Pedidos inteiro (`liberado`) e quem tem a
    linha Devoluções dos grupos (`erp_acesso.ve_devolucao`), com ou sem o Pedidos dos grupos. A
    resposta passa pela cerca da pessoa."""
    if not (erp_acesso.liberado(user) or erp_acesso.ve_devolucao(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user
