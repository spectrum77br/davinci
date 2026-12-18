"""Quem vê e mexe em Financeiro › Contas › Pagar e Receber (M-973, Prévia 172, 16/12/2026).

Até a M-973 as duas abas eram só do administrador. O dono liberou para os GRUPOS, com uma caixinha
por aba (`financeiro_pagar` e `financeiro_receber`, schemas/permissions.py), e a decisão dele foi
"Tudo liberado": quem tem a caixinha faz na aba o que o administrador faz.

- `view`: a lista (com o PIX e a conta do fornecedor, na Pagar), a prévia do Incluir e, para montar
  a janela, a lista do cadastro (Fornecedor na Pagar, Cliente na Receber) e os centros de custo;
- `edit`: incluir, editar, marcar e desfazer o Pago (só na Pagar);
- `delete`: excluir (uma ou várias).

O administrador passa como sempre. A IA do Gerentão (administrador) continua sem ler PIX e conta de
banco (routers/financeiro_contas._ve_pix) e com o Pago e o desfazer BLOQUEADOS
(services/gerente_rotas.BLOQUEADAS, "dinheiro"): nada disso muda aqui.

Lidas em routers/financeiro_contas.py (a guarda de cada rota), routers/financeiro_parceiros.py e
financeiro_agentes.py (só o GET da lista, M-1099: Pagar OU Receber), routers/centros_custo.py (só o
GET da lista) e no aviso de vencimento do worker
(`faturas_vencimento_scan`, que avisa também quem tem a Pagar). Mesmos nomes no useCan.ts da tela.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import and_
from sqlalchemy.sql.elements import ColumnElement

from app.models import User, UserRole
from app.models.enums import UserStatus
from app.models.user import LOGIN_DE_GERENTE

Acao = Literal["view", "edit", "delete"]

PAGAR = "financeiro_pagar"
RECEBER = "financeiro_receber"
CHAVES: tuple[str, ...] = (PAGAR, RECEBER)
# A aba da rota (/api/financeiro/contas/{tipo}) e o cadastro que a janela dela lê
# (/api/financeiro/agentes/{papel}: a Pagar lança para Fornecedor; a Receber, para Cliente).
# M-1099 (18/12/2026): o Fornecedor e o Cliente viraram o Parceiro (/api/financeiro/parceiros): lê
# quem vê a Pagar OU a Receber (`exigir_alguma`); o PIX e a conta do banco, só quem vê a Pagar
# (`ve_dados_bancarios`). CHAVE_DO_PAPEL fica para quem ainda importa.
CHAVE_DO_TIPO: dict[str, str] = {"pagar": PAGAR, "receber": RECEBER}
CHAVE_DO_PAPEL: dict[str, str] = {"fornecedor": PAGAR, "cliente": RECEBER}


def tem(user: User, chave: str, acao: Acao) -> bool:
    """A caixinha (já com a cascata, como o grupo grava). Administrador: sempre. Permissão em
    formato torto (só por gravação direta no banco) não libera nada."""
    if user.role == UserRole.ADMIN:
        return True
    permissoes = user.permissions if isinstance(user.permissions, Mapping) else {}
    p = permissoes.get(chave)
    return isinstance(p, Mapping) and p.get(acao) is True


def exigir(user: User, chave: str, acao: Acao) -> User:
    """403 com o mesmo corpo do require_permission (a tela lê `resource` e `action`)."""
    if not tem(user, chave, acao):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "resource": chave, "action": acao},
        )
    return user


def exigir_alguma(user: User, chaves: tuple[str, ...], acao: Acao) -> User:
    """M-1099: basta UMA das caixinhas (ler o Parceiro: quem vê a Pagar OU a Receber). 403 com o
    corpo de sempre, citando a primeira."""
    if any(tem(user, c, acao) for c in chaves):
        return user
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "resource": chaves[0], "action": acao},
    )


def ve_dados_bancarios(user: User) -> bool:
    """M-1099: a Chave PIX, o Banco, a Agência e a Conta do parceiro: o administrador e quem vê a
    Pagar (quem paga), nunca a IA do Gerentão (o usuário dela é administrador). Os demais recebem
    esses campos vazios."""
    return tem(user, PAGAR, "view") and not user.e_gerente_openbot


def pessoas_com_a_pagar() -> ColumnElement[bool]:
    """O WHERE das PESSOAS (não administradoras, ativas, nunca o usuário de um gerente do OpenBot)
    com a caixinha Pagar `view`: quem recebe também o aviso de vencimento das contas a pagar
    (worker.faturas_vencimento_scan). O administrador já recebe o aviso ADM."""
    return and_(
        User.role != UserRole.ADMIN,
        User.status == UserStatus.ACTIVE,
        User.disabled_at.is_(None),
        ~User.open_id.startswith(LOGIN_DE_GERENTE, autoescape=True),
        User.permissions[PAGAR]["view"].astext == "true",
    )
