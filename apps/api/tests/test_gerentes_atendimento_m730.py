"""M-730 (10/12/2026, Prévia 138, 2 de 3): o Gerente do Atendimento (Tarefas e Resumo) com a lista
PRÓPRIA.

"LISTA PRÓPRIA do Atendimento: o mesmo campo de área da M-718, com area = 'atendimento'. Não se
mistura com Vendas, Estoque, Marketing, Conciliação, Pedidos e Contas. Plataforma/Contas usam as
mesmas plataformas e contas da Vendas." "Permissão: a mesma de quem vê o Atendimento": a chave
`atendimento` do /me (services/atendimento/acesso.pode_ver: toda pessoa ativa, menos o operador de
estoque). Incluir, editar e excluir, só o administrador, como na Vendas.

Aqui: a área entra nas que têm tela; a lista e o Resumo não se misturam; o link do sino abre o
Gerente do Atendimento (/atendimento?tab=gerente&gerente=resumo) e o aviso começa com
"Atendimento › Gerente · ". M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem vê
o Atendimento e o operador de estoque levam o 403 {"code": "admin_only"} (até 12/12 quem via o
Atendimento lia, e o operador levava o 403 com o recurso `atendimento`).
"""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.models import UserStatus
from app.models.pricing_tarefa import AREA_ATENDIMENTO, AREAS_SEM_CENTRO
from app.services import gerentes
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401


def _operador_de_estoque(nome: str) -> object:
    """O "operador puro": a tag de estoque e só as permissões do estoque (não vê o Atendimento)."""
    u = _pessoa(nome, permissions={"controle_estoque": VER, "estoque_produtos": VER})
    u.stock_tags = ["mala"]
    return u


def test_o_atendimento_tem_tela_e_regra():
    assert AREA_ATENDIMENTO == "atendimento"
    assert gerentes.AREAS_COM_TELA[:2] == ("vendas", "estoque")
    assert "atendimento" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("atendimento") == "atendimento"
    regra = gerentes.REGRAS["atendimento"]
    assert (regra.nome, regra.recurso_tarefas, regra.recurso_resumo) == (
        "Atendimento",
        "atendimento",
        "atendimento",
    )
    assert regra.tarefas is gerentes.ve_o_atendimento and regra.resumo is gerentes.ve_o_atendimento
    # O administrador abre o Atendimento: o aviso vai ao sino de todos eles, como na Vendas.
    assert not gerentes.aviso_so_quem_ve("atendimento")
    assert gerentes.no_aviso("atendimento") == "Atendimento › Gerente · "
    assert gerentes.link_do_resumo("atendimento") == "/atendimento?tab=gerente&gerente=resumo"
    assert (
        disparo.link_do_resumo("celular", "atendimento")
        == "/atendimento?tab=gerente&gerente=resumo"
    )
    # As outras, como antes.
    assert disparo.link_do_resumo("celular", "vendas") == "/pricing/resumo?dept=celular"
    assert disparo.link_do_resumo("celular", "estoque") == "/erp-produtos?gerente=resumo"
    # Centro de custo, Plataforma e Conta como na Vendas: não é área sem centro.
    assert "atendimento" not in AREAS_SEM_CENTRO


def test_quem_ve_o_gerente_do_atendimento():
    ve = gerentes.ve_o_atendimento
    # M-959 (16/12/2026): entra quem tem uma das subabas do Atendimento no grupo.
    assert not ve(_pessoa("qualquer"))
    assert not ve(_pessoa("vendas", permissions={"tabela_precos": VER}))
    assert ve(_pessoa("vendas", permissions={"atendimento_caixa": VER}))
    estoque_e_mais = _operador_de_estoque("estoque e mais")
    estoque_e_mais.permissions = {
        **estoque_e_mais.permissions,
        "margem": VER,
        "atendimento_caixa": VER,
    }
    assert ve(estoque_e_mais), "com outra permissão, não é o operador puro"
    assert not ve(_operador_de_estoque("operador"))
    assert not ve(_pessoa("pendente", status=UserStatus.PENDING))


@pytest.mark.asyncio
async def test_a_lista_do_atendimento_e_propria_e_so_o_admin_grava(
    client: AsyncClient, auth_as, cenario, db
):
    c = cenario
    operador = _operador_de_estoque("operador")
    db.add(operador)
    await db.commit()

    auth_as(c["admin"])
    textos = (
        ("vendas", TAREFA),
        ("estoque", "Conferir o estoque"),
        ("atendimento", "Responder as perguntas"),
    )
    for area, texto in textos:
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, tarefa=texto))
        assert r.status_code == 201, r.text
        assert r.json()["area"] == area
        if area == "atendimento":
            do_atendimento = r.json()["id"]
            # As mesmas plataformas e contas da Vendas.
            assert r.json()["plataformas"] and r.json()["contas"]

    async def _lista(area: str | None) -> list[str]:
        params = {"area": area} if area else {}
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        return [t["tarefa"] for t in r.json()]

    # Cada área com a sua.
    assert await _lista(None) == [TAREFA]
    assert await _lista("estoque") == ["Conferir o estoque"]
    assert await _lista("atendimento") == ["Responder as perguntas"]
    r = await client.get("/api/pricing/resumo", params={"area": "atendimento", "dept": "celular"})
    assert r.status_code == 200
    assert r.json()["linhas"] == []

    # O administrador também lê as opções do Atendimento.
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params={"area": "atendimento", "dept": "celular"}
    )
    assert r.status_code == 200, r.text

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem vê o Atendimento (londres,
    # que vê a Vendas; e quem só tem a Margem) e o operador de estoque (que não vê o Atendimento):
    # 403 {"code": "admin_only"} na lista, no Resumo e nas opções (até 12/12 os dois primeiros
    # liam, e o operador levava o 403 com o recurso `atendimento`); e não gravam.
    proibido = {"code": "admin_only"}
    so_margem = _pessoa("so margem", permissions={"margem": VER})
    db.add(so_margem)
    await db.commit()
    for quem in (c["londres"], so_margem, operador):
        auth_as(quem)
        for caminho in (
            "/api/pricing/tarefas",
            "/api/pricing/resumo",
            "/api/pricing/tarefas/opcoes",
        ):
            r = await client.get(caminho, params={"area": "atendimento", "dept": "celular"})
            assert r.status_code == 403, (quem.name, caminho)
            assert r.json()["detail"] == proibido, (quem.name, caminho)
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="atendimento"))
        assert r.status_code == 403
        r = await client.patch(f"/api/pricing/tarefas/{do_atendimento}", json={"tarefa": "Outra"})
        assert r.status_code == 403
        r = await client.delete(f"/api/pricing/tarefas/{do_atendimento}")
        assert r.status_code == 403
    # Nem a Vendas nem o Estoque.
    auth_as(so_margem)
    assert (await client.get("/api/pricing/tarefas")).status_code == 403
    assert (await client.get("/api/pricing/tarefas", params={"area": "estoque"})).status_code == 403

    # A tarefa do Atendimento continua lá, igual (nada gravou).
    auth_as(c["admin"])
    assert await _lista("atendimento") == ["Responder as perguntas"]
