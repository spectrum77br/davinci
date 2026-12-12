"""Gerentes (M-718, 10/12/2026): a área das tarefas e do Resumo e quem vê cada uma.

A aba "Gerente" (Tarefas e Resumo) nasceu na Vendas (a antiga Vendas › Tarefas, M-717) e vai para
outras telas, cada uma com a lista PRÓPRIA: a tarefa guarda a área (`pricing_tarefas.area`,
migration 0608) e as rotas de /api/pricing/tarefas e /api/pricing/resumo leem e gravam uma área
por vez (`?area=`, ausente = a Vendas, como antes). O disparo, a cobrança e o sino são os mesmos.

Quem vê (decisão do Eduardo, 10/12/2026: "quem já vê a tela"; nenhuma permissão nova): a lista de
tarefas e o Resumo de cada área seguem quem abre a tela dela. A Vendas fica como antes (a lista
com o ver de `tabela_precos_tarefas`, o Resumo com o ver de `tabela_precos`). O Estoque: o ERP
inteiro (o administrador liberado) e, desde 12/12/2026 (Eduardo: "Em estoque é pro pessoal ver só
movimentação"), quem abre o Estoque (a Movimentação ou a Produtos) E tem a caixinha "Estoque — aba
Gerente" do grupo (`estoque_gerente`; até 12/12 bastava abrir o Estoque). A Conciliação (M-723):
quem tem o ver de `conciliacao` (quem só tem a Margem abre a tela, mas não o Gerente). A Marketing
(M-722): quem abre os Criativos (`marketing_criativos`; quem só tem as Lives não vê o Gerente).
A Pedidos (M-724): quem abre a tela Pedidos do ERP (o ERP inteiro ou o Pedidos de consulta).
O Atendimento (M-730): quem vê o Atendimento (toda pessoa ativa, menos o operador de estoque).
A Contas (M-728, Financeiro › Contas › Gerente): só o administrador, como a própria Contas (ver e
mexer); quem não é leva o 403 {"code": "admin_only"} da Contas (`RegraDaArea.so_administrador`).
A Valuation (M-801, Financeiro › Valuation › Gerente): só o administrador, como a Contas (a tela é
só dele; os dados do Gerente não pedem a senha extra da Valuation). A Compras (M-801): quem tem o
ver de `importacao` (quem abre a Compras).
Incluir, editar e excluir continuam só do administrador, em todas. A regra é uma função (`Regra`),
não uma lista de permissões: cabe "só administrador" e telas sem permissão própria (o ERP).

`AREAS_COM_TELA`: as áreas que já têm a aba; as outras do CHECK (models/pricing_tarefa.AREAS) a
API recusa com 422 até a tela delas entrar.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status

from app.models import User, UserRole
from app.models.pricing_tarefa import (
    AREA_ATENDIMENTO,
    AREA_COMPRAS,
    AREA_CONCILIACAO,
    AREA_CONTAS,
    AREA_ESTOQUE,
    AREA_MARKETING,
    AREA_PEDIDOS,
    AREA_VALUATION,
    AREA_VENDAS,
)

Oque = Literal["tarefas", "resumo"]

FRASE_AREA_INVALIDA = "Área inválida."


Regra = Callable[[User], bool]


def com_permissao(*recursos: str) -> Regra:
    """Quem tem o ver de algum dos `recursos` (basta um)."""

    def ve(user: User) -> bool:
        perms = user.permissions or {}
        return any(bool((perms.get(r) or {}).get("view", False)) for r in recursos)

    return ve


def ninguem(_user: User) -> bool:
    """M-728: ninguém além do administrador (a área "só administrador", como a Contas)."""
    return False


# Eduardo 12/12/2026 (pelo celular, com vídeo do pessoal do estoque vendo a aba Gerente): "Em
# estoque é pro pessoal ver só movimentação ... É pra aparecer só movimentação em estoque pra eles."
# A caixinha do cadastro de grupos (Cadastros › Usuários grupos) que decide o Gerente do Estoque de
# quem não é administrador (schemas/permissions.py; o rótulo no useCan.ts). Nasce desligada.
GERENTE_DO_ESTOQUE = "estoque_gerente"


def tem_a_caixinha_do_gerente(user: User) -> bool:
    """A caixinha "Estoque — aba Gerente" com o Ver marcado (a soma dos grupos da pessoa, ou a
    permissão antiga por pessoa de quem nunca entrou em grupo). Formato torto (lista, texto, true:
    só por gravação direta no banco) não vale."""
    permissoes = user.permissions if isinstance(user.permissions, Mapping) else {}
    caixinha = permissoes.get(GERENTE_DO_ESTOQUE)
    return isinstance(caixinha, Mapping) and caixinha.get("view") is True


def ve_o_gerente_do_estoque(user: User) -> bool:
    """Quem vê o Gerente do Estoque (Estoque › Gerente: as Tarefas e o Resumo da área "estoque").

    O administrador liberado (o ERP inteiro, `erp_acesso.liberado`) vê sempre, como antes. Quem não
    é administrador (Eduardo 12/12/2026: "é pra aparecer só movimentação em estoque pra eles")
    precisa das DUAS coisas: abrir o Estoque (a Movimentação ou a Produtos, com tag:
    `so_movimentacao` ou `ve_produtos`) E a caixinha do grupo (`tem_a_caixinha_do_gerente`). Sem a
    caixinha, a aba some e estas rotas dão 403; marcada, a aba volta. Até 12/12 bastava abrir o
    Estoque (M-718).
    A mesma regra de lib/gerentes.ts (veOGerenteDoEstoque) e do gerente.js (gerentePodeDe)."""
    from app.services import erp_acesso

    if erp_acesso.liberado(user):
        return True
    abre_o_estoque = erp_acesso.so_movimentacao(user) or erp_acesso.ve_produtos(user)
    return abre_o_estoque and tem_a_caixinha_do_gerente(user)


def ve_os_pedidos(user: User) -> bool:
    """M-724: quem vê o Gerente da Pedidos do ERP (/erp-pedidos, a subaba Gerente): o ERP inteiro
    (o administrador liberado) ou o Pedidos de consulta (`erp_pedidos` dos grupos). O pessoal do
    estoque (`erp_acesso.ve_pedidos_estoque`: Controle de Estoque "ver" + tag), que desde 10/12 lê
    os pedidos nesta tela, NÃO vê o Gerente até o Eduardo decidir (coordenadora, 10/12) — a mesma
    regra de gerente.js (gerentePedidosDe) e de lib/gerentes.ts (veOsPedidos)."""
    from app.services import erp_acesso

    if erp_acesso.liberado(user):
        return True
    return erp_acesso.ve_pedidos(user) and not erp_acesso.ve_pedidos_estoque(user)


def ve_o_atendimento(user: User) -> bool:
    """M-730: quem vê o Atendimento (/atendimento; a chave `atendimento` do /me): toda pessoa
    ativa, menos o operador de estoque (services/atendimento/acesso.pode_ver, a mesma trava)."""
    from app.services.atendimento import acesso

    return acesso.pode_ver(user)


@dataclass(frozen=True)
class RegraDaArea:
    """Quem lê a lista de tarefas e o Resumo da área (`tarefas`, `resumo`), além do administrador,
    que lê sempre pela API. `recurso_*`: o "resource" do 403 (como o `require_permission` de antes).
    `aviso_so_quem_ve`: o aviso "Escreva a melhoria" vai só a quem abre a tela (também entre os
    administradores: o de fora do ERP leva 403 no link do Estoque), e não ao sino de todos eles.
    `so_administrador` (M-728): a área é só do administrador (a Contas): quem não é leva o 403
    {"code": "admin_only"} do `require_admin`, o mesmo da tela."""

    nome: str
    tarefas: Regra
    resumo: Regra
    recurso_tarefas: str
    recurso_resumo: str
    aviso_so_quem_ve: bool = False
    so_administrador: bool = False


REGRAS: Mapping[str, RegraDaArea] = {
    AREA_VENDAS: RegraDaArea(
        "Vendas",
        com_permissao("tabela_precos_tarefas"),
        com_permissao("tabela_precos"),
        "tabela_precos_tarefas",
        "tabela_precos",
    ),
    # Eduardo 12/12: o Estoque é da caixinha "Estoque — aba Gerente" do grupo
    # (ve_o_gerente_do_estoque).
    # O 403 nomeia a caixinha (como o `require_permission`); até 12/12 dizia "estoque".
    AREA_ESTOQUE: RegraDaArea(
        "Estoque",
        ve_o_gerente_do_estoque,
        ve_o_gerente_do_estoque,
        GERENTE_DO_ESTOQUE,
        GERENTE_DO_ESTOQUE,
        True,
    ),
    # M-724: como no Estoque, o aviso vai só a quem abre a tela (o administrador fora do ERP não
    # abre a Pedidos do ERP).
    AREA_PEDIDOS: RegraDaArea(
        "Pedidos", ve_os_pedidos, ve_os_pedidos, "erp_pedidos", "erp_pedidos", True
    ),
    # M-722: o administrador abre a Marketing, então o aviso vai ao sino de todos eles (como na
    # Vendas). A tarefa de lá não tem centro (models/pricing_tarefa.AREAS_SEM_CENTRO).
    AREA_MARKETING: RegraDaArea(
        "Marketing",
        com_permissao("marketing_criativos"),
        com_permissao("marketing_criativos"),
        "marketing_criativos",
        "marketing_criativos",
    ),
    # M-730: o administrador abre o Atendimento, então o aviso vai ao sino de todos eles (como
    # na Vendas) e a quem vê o Atendimento, da equipe da linha.
    AREA_ATENDIMENTO: RegraDaArea(
        "Atendimento",
        ve_o_atendimento,
        ve_o_atendimento,
        "atendimento",
        "atendimento",
    ),
    # M-723: o administrador abre a Conciliação, então o aviso vai ao sino de todos eles (como na
    # Vendas) e a quem tem o ver de `conciliacao`.
    AREA_CONCILIACAO: RegraDaArea(
        "Conciliação",
        com_permissao("conciliacao"),
        com_permissao("conciliacao"),
        "conciliacao",
        "conciliacao",
    ),
    # M-728 (10/12/2026): a Contas (Financeiro › Contas › Gerente) é só do administrador, como a
    # tela (ver e mexer); o aviso vai ao sino de todos os administradores (como na Vendas). A tarefa
    # de lá não tem o centro da Vendas: tem o centro do cadastro e o Agente.
    AREA_CONTAS: RegraDaArea(
        "Contas",
        ninguem,
        ninguem,
        "financeiro_contas",
        "financeiro_contas",
        so_administrador=True,
    ),
    # M-801 (11/12/2026): a Valuation (Financeiro › Valuation › Gerente) é só do administrador,
    # como a tela e como a Contas (quem não é leva o 403 {"code": "admin_only"}); o aviso vai ao
    # sino de todos os administradores. A tarefa de lá não tem centro (nem o do cadastro).
    AREA_VALUATION: RegraDaArea(
        "Valuation",
        ninguem,
        ninguem,
        "financeiro_valuation",
        "financeiro_valuation",
        so_administrador=True,
    ),
    # M-801: a Compras (Compras › Gerente) segue quem abre a Compras (o ver de `importacao`); o
    # administrador abre a Compras, então o aviso vai ao sino de todos eles (como na Vendas).
    AREA_COMPRAS: RegraDaArea(
        "Compras",
        com_permissao("importacao"),
        com_permissao("importacao"),
        "importacao",
        "importacao",
    ),
}
AREAS_COM_TELA: tuple[str, ...] = tuple(REGRAS)


def validar_area(area: str | None) -> str:
    """A área pedida (ausente = Vendas). Fora de `AREAS_COM_TELA`: 422 "Área inválida."."""
    valor = (area or AREA_VENDAS).strip()
    if valor not in REGRAS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=FRASE_AREA_INVALIDA)
    return valor


def pode_ver(user: User, area: str, oque: Oque) -> bool:
    """`user` lê a lista de tarefas (`oque="tarefas"`) ou o Resumo da `area`?"""
    regra = REGRAS.get(area)
    if regra is None:
        return False
    if user.role == UserRole.ADMIN:
        return True
    return bool((regra.tarefas if oque == "tarefas" else regra.resumo)(user))


def exigir(user: User, area: str, oque: Oque) -> None:
    """403 de quem não lê, no formato do `require_permission` de antes (na Vendas, o MESMO). M-728:
    a área só do administrador (a Contas), o 403 do `require_admin` ({"code": "admin_only"})."""
    if pode_ver(user, area, oque):
        return
    regra = REGRAS[area]
    if regra.so_administrador:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})
    recurso = regra.recurso_tarefas if oque == "tarefas" else regra.recurso_resumo
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "resource": recurso, "action": "view"},
    )


def areas_do_resumo(user: User) -> list[str]:
    """As áreas cujo Resumo `user` lê (a melhoria de uma linha segue a área dela)."""
    return [a for a in REGRAS if pode_ver(user, a, "resumo")]


# O Resumo do Gerente de cada área, para o link do sino ("Escreva a melhoria" e os avisos do
# disparo). A Vendas usa o `?dept=` do centro (precos_tarefas_disparo.link_do_resumo). O Estoque
# é a tela do ERP: a moldura (ErpTelas.vue) abre a aba Gerente › Resumo pelo `?gerente=resumo`.
# A Conciliação (M-723): `?visao=gerente&gerente=resumo` (o `?visao=resumo` é o Resumo da faixa).
LINKS_DO_RESUMO: Mapping[str, str] = {
    AREA_ESTOQUE: "/erp-produtos?gerente=resumo",
    AREA_PEDIDOS: "/erp-pedidos?gerente=resumo",
    AREA_ATENDIMENTO: "/atendimento?tab=gerente&gerente=resumo",
    AREA_CONCILIACAO: "/conciliacao?visao=gerente&gerente=resumo",
    # M-722: a aba Gerente da Marketing (?aba=gerente) e a sub-aba Resumo.
    AREA_MARKETING: "/marketing?aba=gerente&gerente=resumo",
    # M-728: a aba Gerente da Contas (/financeiro/contas/gerente) e a sub-aba Resumo.
    AREA_CONTAS: "/financeiro/contas/gerente?gerente=resumo",
    # M-801: a aba Gerente da Valuation (?tab=gerente) e a da Compras (?cat=gerente), no Resumo.
    AREA_VALUATION: "/financeiro/valuation?tab=gerente&gerente=resumo",
    AREA_COMPRAS: "/importacao?cat=gerente&gerente=resumo",
}


def link_do_resumo(area: str) -> str:
    return LINKS_DO_RESUMO.get(area, "/pricing/resumo")


def ve_o_resumo_da_linha(area: str) -> Regra:
    """Quem, sem contar o administrador, recebe o aviso "Escreva a melhoria" de uma linha da área
    (só quem abre a linha). Área sem regra: ninguém (fica o sino dos administradores)."""
    regra = REGRAS.get(area)
    return regra.resumo if regra else (lambda _u: False)


def no_aviso(area: str | None) -> str:
    """O começo da mensagem do aviso "Escreva a melhoria" fora da Vendas ("Estoque › Gerente · "):
    a linha só aparece no Gerente da área, e quem recebe precisa saber onde procurar. A Vendas fica
    como antes (sem nada)."""
    regra = REGRAS.get(area or AREA_VENDAS)
    if regra is None or area in (None, AREA_VENDAS):
        return ""
    return f"{regra.nome} › Gerente · "


def aviso_so_quem_ve(area: str) -> bool:
    regra = REGRAS.get(area)
    return bool(regra and regra.aviso_so_quem_ve)
