"""M-723 (10/12/2026, Prévia 135): o Gerente da Conciliação (Tarefas e Resumo) com a lista PRÓPRIA.

"Lista PRÓPRIA da Conciliação: o mesmo campo de área da M-718 (area = 'conciliacao'). As listas não
se misturam com Vendas, Estoque e Marketing." "A permissão é a mesma de quem vê a Conciliação": o
ver de `conciliacao` (quem só tem a Margem entra na tela pela Margem, mas não vê o Gerente).
Incluir, editar e excluir, só o administrador, como na Vendas.

Aqui: a área entra nas que têm tela; a lista, o Resumo e as opções de cada área não se misturam;
o link do sino abre o Gerente da Conciliação (?visao=gerente&gerente=resumo) e o aviso começa com
"Conciliação › Gerente · ". M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem tem
o ver de `conciliacao` e os outros levam o 403 {"code": "admin_only"} (até 12/12 quem tinha o ver
de `conciliacao` lia, e os outros levavam o 403 com o recurso `conciliacao`).
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.models.pricing_tarefa import AREA_CONCILIACAO
from app.services import gerentes
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401


def test_a_conciliacao_tem_tela_e_regra():
    assert AREA_CONCILIACAO == "conciliacao"
    # As outras telas do Gerente entram depois (a Marketing, M-722…): a Conciliação está entre elas.
    assert gerentes.AREAS_COM_TELA[:2] == ("vendas", "estoque")
    assert "conciliacao" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("conciliacao") == "conciliacao"
    regra = gerentes.REGRAS["conciliacao"]
    assert (regra.nome, regra.recurso_tarefas, regra.recurso_resumo) == (
        "Conciliação",
        "conciliacao",
        "conciliacao",
    )
    # O administrador abre a Conciliação: o aviso vai ao sino de todos eles, como na Vendas.
    assert not gerentes.aviso_so_quem_ve("conciliacao")
    assert gerentes.no_aviso("conciliacao") == "Conciliação › Gerente · "
    assert gerentes.link_do_resumo("conciliacao") == "/conciliacao?visao=gerente&gerente=resumo"
    assert disparo.link_do_resumo("celular", "conciliacao") == "/conciliacao?visao=gerente&gerente=resumo"
    # A Vendas e o Estoque, como antes.
    assert disparo.link_do_resumo("celular", "vendas") == "/pricing/resumo?dept=celular"
    assert disparo.link_do_resumo("celular", "estoque") == "/erp-produtos?gerente=resumo"


def test_quem_ve_o_gerente_da_conciliacao():
    ve = gerentes.REGRAS["conciliacao"].tarefas
    assert ve(_pessoa("jinshi", permissions={"conciliacao": VER}))
    assert ve(_pessoa("edita", permissions={"conciliacao": {"view": True, "edit": True}}))
    assert not ve(_pessoa("churchill", permissions={"margem": VER}))
    assert not ve(_pessoa("so edit", permissions={"conciliacao": {"view": False, "edit": True}}))
    assert not ve(_pessoa("vendas", permissions={"tabela_precos": VER, "tabela_precos_tarefas": VER}))


@pytest.mark.asyncio
async def test_a_lista_da_conciliacao_e_propria_e_so_o_admin_grava(
    client: AsyncClient, auth_as, cenario, db
):
    c = cenario
    jinshi = _pessoa("jinshi", permissions={"conciliacao": VER})
    churchill = _pessoa("churchill", permissions={"margem": VER})
    db.add_all([jinshi, churchill])
    await db.commit()

    auth_as(c["admin"])
    for area, texto in (("vendas", TAREFA), ("estoque", "Conferir o estoque"), ("conciliacao", "Conferir o extrato")):
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, tarefa=texto))
        assert r.status_code == 201, r.text
        assert r.json()["area"] == area
        if area == "conciliacao":
            da_conciliacao = r.json()["id"]

    async def _lista(area: str | None) -> list[str]:
        params = {"area": area} if area else {}
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        return [t["tarefa"] for t in r.json()]

    # Cada área com a sua: a da Conciliação não aparece na Vendas nem no Estoque.
    assert await _lista(None) == [TAREFA]
    assert await _lista("estoque") == ["Conferir o estoque"]
    assert await _lista("conciliacao") == ["Conferir o extrato"]
    r = await client.get("/api/pricing/resumo", params={"area": "conciliacao", "dept": "celular"})
    assert r.status_code == 200
    assert r.json()["linhas"] == []

    r = await client.get(
        "/api/pricing/tarefas/opcoes", params={"area": "conciliacao", "dept": "celular"}
    )
    assert r.status_code == 200, r.text

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem tem o ver de `conciliacao`
    # (o jinshi; até 12/12 lia a lista, o Resumo e as opções), quem só tem a Margem (o churchill) e
    # quem só vê a Vendas (londres): 403 {"code": "admin_only"} (até 12/12, com o recurso
    # `conciliacao`), na lista, no Resumo e nas opções; e não gravam.
    proibido = {"code": "admin_only"}
    for quem in (jinshi, churchill, c["londres"]):
        auth_as(quem)
        for caminho in (
            "/api/pricing/tarefas",
            "/api/pricing/resumo",
            "/api/pricing/tarefas/opcoes",
        ):
            r = await client.get(caminho, params={"area": "conciliacao", "dept": "celular"})
            assert r.status_code == 403, (quem.name, caminho)
            assert r.json()["detail"] == proibido, (quem.name, caminho)
    auth_as(jinshi)
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="conciliacao"))
    assert r.status_code == 403
    r = await client.patch(f"/api/pricing/tarefas/{da_conciliacao}", json={"tarefa": "Outra"})
    assert r.status_code == 403
    r = await client.delete(f"/api/pricing/tarefas/{da_conciliacao}")
    assert r.status_code == 403
    # Ele não vê a Vendas nem o Estoque.
    assert (await client.get("/api/pricing/tarefas")).status_code == 403
    assert (await client.get("/api/pricing/tarefas", params={"area": "estoque"})).status_code == 403

    # A tarefa da Conciliação continua lá, igual (nada gravou).
    auth_as(c["admin"])
    assert await _lista("conciliacao") == ["Conferir o extrato"]
