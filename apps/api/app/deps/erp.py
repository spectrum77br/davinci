"""Quem vê o Pedidos 2 (e o Produtos 2): a mesma régua do portão do DaVinci ERP.

As rotas do DaVinci que a tela do ERP chama com o login da pessoa (M-173 situações do pedido,
M-179 frete, M-180 alterações) valem para quem abre o Pedidos 2 — e o Pedidos 2 só abre para quem
passa em `services/erp_acesso.liberado` (o Caddy pergunta em /api/erp-gate/authorize e o menu lê a
chave `erp` do /api/auth/me pela MESMA função). Assim as três nunca discordam: quem não entra no
ERP também não lê estas rotas por fora.

As subabas que abrem pelos grupos têm a régua delas aqui (a caixinha do cadastro dos grupos
vale: "se marcar que é para ver é para ver"). 18/12/2026: a gravação da Manutenção
(`require_manutencao_grava`) passou a valer pela caixinha Editar da linha Pedidos › Manutenção,
além do Pedidos inteiro.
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
    seguem em `require_erp_pedidos`.
    17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o Status
    na plataforma, a Localização, o Envio (POST /api/pedidos-venda/logistica) e o Chamado (POST
    /api/pedidos-venda/chamados) também são daqui; a régua do Controle de Estoque "ver"
    (`require_pedidos_do_estoque`, de 10/12) saiu, e cada coluna só vem aberta na caixinha do
    grupo."""
    if not (erp_acesso.liberado(user) or erp_acesso.ve_pedidos(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_pedidos_manutencao(
    user: Annotated[User, Depends(require_active_user)],
) -> User:
    """10/12/2026 (revisão da migração do estoque): leitura que é dos grupos e não do trabalho do
    estoque — a subaba Manutenção (custo do produto e valor do serviço). O operador de estoque que
    só tem o Controle de Estoque não entra (antes de 10/12 ele também não entrava).
    M-1015 (17/12/2026): entra o Pedidos inteiro (`liberado`) e quem tem a linha Pedidos ›
    Manutenção dos grupos (`pedidos_manutencao` "ver", `erp_acesso.ve_manutencao`), com ou sem a
    linha Pedidos (`erp_pedidos`); antes era a `erp_pedidos` "ver". A cerca é a mesma de antes."""
    if not (erp_acesso.liberado(user) or erp_acesso.ve_manutencao(user)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    return user


async def require_manutencao_grava(
    user: Annotated[User, Depends(require_active_user)],
) -> User:
    """18/12/2026 (Eduardo, o dono: "O usuário thatcher não tem acesso para poder finalizar o
    produto"; "isso tem que se basear na configuração de grupo", "não pode ter uma trava", "se
    marcar que é para ver é para ver"): quem GRAVA na subaba Pedidos › Manutenção (o PATCH de
    Técnico, Serviço e Valor; a prévia e o POST do Finalizar, com o Tentar de novo): o Pedidos
    inteiro (`liberado`) e quem tem a linha Pedidos › Manutenção dos grupos com Ver e Editar
    (`erp_acesso.edita_manutencao`; Excluir liga os dois). Antes era `require_erp_pedidos`. A rota
    ainda confere que o lançamento é uma das linhas que a pessoa vê na lista (a cerca da leitura).
    O Financeiro (M-866) segue só do administrador (routers/manutencao_financeiro)."""
    if not erp_acesso.edita_manutencao(user):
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
