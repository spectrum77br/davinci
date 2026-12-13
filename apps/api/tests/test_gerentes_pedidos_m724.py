"""M-724 (10/12/2026, Prévia 136): o Gerente da Pedidos (Tarefas e Resumo) com a lista PRÓPRIA.

"Lista PRÓPRIA da Pedidos: o mesmo campo de área da M-718 (area = 'pedidos'). Não se mistura com
Vendas, Estoque, Marketing e Conciliação." "A permissão é a mesma de quem vê a Pedidos": quem abre
a tela Pedidos do ERP — o ERP inteiro (o administrador liberado) ou o Pedidos de consulta
(`erp_pedidos`). Incluir, editar e excluir, só o administrador, como na Vendas. A tela é a subaba
Gerente do ERP (apps/api/erp_local_tests/gerente-m724.cjs); a página /gerente?area=pedidos, a do
DaVinci (apps/web/tests/erp-pedidos-gerente-m724.cjs).

Aqui: a área entra nas que têm tela; a lista e o Resumo não se misturam; o link do sino abre o
Gerente da Pedidos (/erp-pedidos?gerente=resumo) e o aviso "Escreva a melhoria" vai só aos
administradores que abrem a tela (como no Estoque), começando com "Pedidos › Gerente · ".
M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem consulta a Pedidos e os outros
levam o 403 {"code": "admin_only"} (até 12/12 quem consultava a Pedidos lia, e os outros levavam o
403 com o recurso `erp_pedidos`); a regra da tela (`ve_os_pedidos`) só escolhe os administradores
que recebem o aviso.
"""

# ruff: noqa: F811
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select

from app.models import Alert, AlertType, PricingTarefa, PricingTarefaResumo
from app.models.pricing_tarefa import AREA_PEDIDOS
from app.services import gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401


def _consulta(nome: str, *, vendas: list[int] | None = None, **permissions) -> object:
    """Quem só consulta a Pedidos: a tag de estoque e o ver de `erp_pedidos` (sem o Controle)."""
    u = _pessoa(nome, vendas=vendas, permissions={"erp_pedidos": VER, **permissions})
    u.stock_tags = ["mala"]
    return u


def test_a_pedidos_tem_tela_e_regra():
    assert AREA_PEDIDOS == "pedidos"
    assert gerentes.AREAS_COM_TELA[:2] == ("vendas", "estoque")
    assert "pedidos" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("pedidos") == "pedidos"
    regra = gerentes.REGRAS["pedidos"]
    assert (regra.nome, regra.recurso_tarefas, regra.recurso_resumo) == (
        "Pedidos",
        "erp_pedidos",
        "erp_pedidos",
    )
    assert regra.tarefas is gerentes.ve_os_pedidos and regra.resumo is gerentes.ve_os_pedidos
    # Como no Estoque: o administrador fora do ERP não abre a tela, então o aviso vai só a quem vê.
    assert gerentes.aviso_so_quem_ve("pedidos")
    assert gerentes.no_aviso("pedidos") == "Pedidos › Gerente · "
    assert gerentes.link_do_resumo("pedidos") == "/erp-pedidos?gerente=resumo"
    assert disparo.link_do_resumo("celular", "pedidos") == "/erp-pedidos?gerente=resumo"
    # As outras, como antes.
    assert disparo.link_do_resumo("celular", "vendas") == "/pricing/resumo?dept=celular"
    assert disparo.link_do_resumo("celular", "estoque") == "/erp-produtos?gerente=resumo"
    # A Pedidos tem centro, plataforma e conta (como a Vendas e o Estoque): não é área sem centro.
    from app.models.pricing_tarefa import AREAS_SEM_CENTRO

    assert "pedidos" not in AREAS_SEM_CENTRO


def test_quem_ve_o_gerente_da_pedidos(monkeypatch):
    from app.config import get_settings
    from app.models import UserRole

    ve = gerentes.ve_os_pedidos
    liberado = _pessoa("liberado", role=UserRole.ADMIN)
    fora_do_erp = _pessoa("outro admin", role=UserRole.ADMIN)
    monkeypatch.setattr(get_settings(), "erp_usuarios", liberado.email)
    assert ve(liberado)
    assert not ve(fora_do_erp)
    assert ve(_consulta("consulta"))
    assert ve(_consulta("todas", controle_estoque_pedidos_todas_tags=True))
    # Sem tag não há o que consultar (erp_acesso.ve_pedidos); o pessoal do Controle de Estoque abre
    # o Controle, não esta tela; o operador do Estoque e quem só vê a Vendas, também não.
    sem_tag = _pessoa("sem tag", permissions={"erp_pedidos": VER})
    assert not ve(sem_tag)
    assert not ve(_consulta("do controle", controle_estoque=VER))
    operador = _pessoa("operador", permissions={"controle_estoque": VER, "estoque_produtos": VER})
    operador.stock_tags = ["mala"]
    assert not ve(operador)
    assert not ve(
        _pessoa("vendas", permissions={"tabela_precos": VER, "tabela_precos_tarefas": VER})
    )
    # E quem consulta a Pedidos não vê o Gerente do Estoque por isso.
    assert not gerentes.ve_o_gerente_do_estoque(_consulta("consulta"))


def test_o_pessoal_do_estoque_nao_ve_o_gerente_da_pedidos():
    """Coordenadora (10/12): o pessoal do estoque — Controle de Estoque "ver" e tag, sem a
    permissão `erp_pedidos` — trabalha na tela Pedidos do ERP desde a migração do estoque
    (erp_acesso.ve_pedidos o inclui: o /me traz erp_pedidos e erp_pedidos_estoque), mas o Gerente
    da Pedidos não é dele (decisão do Eduardo; até lá, não). A tela (gerente.js, gerentePedidosDe)
    e a web (lib/gerentes.ts, veOsPedidos) dizem o mesmo."""
    from app.services import erp_acesso

    estoque = _pessoa("estoque pi", permissions={"controle_estoque": VER})
    estoque.stock_tags = ["pi"]
    assert erp_acesso.ve_pedidos_estoque(estoque), "o erp_pedidos_estoque do /me"
    assert erp_acesso.ve_pedidos(estoque), "o erp_pedidos do /me: trabalha na tela Pedidos"
    for oque in ("tarefas", "resumo"):
        assert not gerentes.pode_ver(estoque, AREA_PEDIDOS, oque)
    assert not gerentes.ve_os_pedidos(estoque)
    with pytest.raises(HTTPException) as erro:
        gerentes.exigir(estoque, AREA_PEDIDOS, "tarefas")
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador; o 403 é o da Contas (até 12/12,
    # com o recurso `erp_pedidos`).
    assert (erro.value.status_code, erro.value.detail) == (403, {"code": "admin_only"})
    # Nem se um grupo lhe der também o ver de `erp_pedidos` (ele ganha a Manutenção, não o Gerente).
    com_grupo = _pessoa(
        "estoque pi + grupo", permissions={"controle_estoque": VER, "erp_pedidos": VER}
    )
    com_grupo.stock_tags = ["pi"]
    assert erp_acesso.ve_pedidos(com_grupo)
    assert not gerentes.ve_os_pedidos(com_grupo)
    assert not gerentes.pode_ver(com_grupo, AREA_PEDIDOS, "resumo")
    # O "só Pedidos" (erp_pedidos dos grupos, sem o Controle) continua abrindo a tela
    # (`ve_os_pedidos`), mas M-823: não lê mais o Gerente (até 12/12 lia).
    so_pedidos = _consulta("so pedidos")
    assert gerentes.ve_os_pedidos(so_pedidos)
    assert not gerentes.pode_ver(so_pedidos, AREA_PEDIDOS, "tarefas")
    # O do Estoque: desde 12/12 (Eduardo: "Em estoque é pro pessoal ver só movimentação"), a regra
    # da tela pede a caixinha "Estoque — aba Gerente" do grupo; até 12/12 bastava abrir o Estoque
    # (M-718). M-823: nem com a caixinha ele lê o Gerente do Estoque (até 12/12 lia).
    assert not gerentes.ve_o_gerente_do_estoque(estoque)
    assert not gerentes.pode_ver(estoque, "estoque", "tarefas")
    estoque.permissions = {**estoque.permissions, "estoque_gerente": VER}
    assert gerentes.ve_o_gerente_do_estoque(estoque)
    assert not gerentes.pode_ver(estoque, "estoque", "tarefas")
    assert not gerentes.pode_ver(estoque, AREA_PEDIDOS, "tarefas"), "a da Pedidos, também não"


@pytest.mark.asyncio
async def test_a_lista_da_pedidos_e_propria_e_so_o_admin_grava(
    client: AsyncClient, auth_as, cenario, db
):
    c = cenario
    consulta = _consulta("consulta")
    operador = _pessoa("operador", permissions={"controle_estoque": VER})
    operador.stock_tags = ["mala"]
    db.add_all([consulta, operador])
    await db.commit()

    auth_as(c["admin"])
    textos = (
        ("vendas", TAREFA),
        ("estoque", "Conferir o estoque"),
        ("pedidos", "Conferir os pedidos"),
    )
    for area, texto in textos:
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, tarefa=texto))
        assert r.status_code == 201, r.text
        assert r.json()["area"] == area
        if area == "pedidos":
            da_pedidos = r.json()["id"]

    async def _lista(area: str | None) -> list[str]:
        params = {"area": area} if area else {}
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        return [t["tarefa"] for t in r.json()]

    # Cada área com a sua: a da Pedidos não aparece na Vendas nem no Estoque.
    assert await _lista(None) == [TAREFA]
    assert await _lista("estoque") == ["Conferir o estoque"]
    assert await _lista("pedidos") == ["Conferir os pedidos"]
    r = await client.get("/api/pricing/resumo", params={"area": "pedidos", "dept": "celular"})
    assert r.status_code == 200
    assert r.json()["linhas"] == []

    # O administrador lê as opções, com os usuários do Informativo (só dele).
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params={"area": "pedidos", "dept": "celular"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["usuarios"] != [], "os usuários do Informativo são só do administrador"

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem consulta a Pedidos (até
    # 12/12 lia a lista, o Resumo e as opções), o operador do Controle de Estoque e quem só vê a
    # Vendas (londres): 403 {"code": "admin_only"} (até 12/12, com o recurso `erp_pedidos`), na
    # lista, no Resumo e nas opções.
    proibido = {"code": "admin_only"}
    for quem in (consulta, operador, c["londres"]):
        auth_as(quem)
        for caminho in (
            "/api/pricing/tarefas",
            "/api/pricing/resumo",
            "/api/pricing/tarefas/opcoes",
        ):
            r = await client.get(caminho, params={"area": "pedidos", "dept": "celular"})
            assert r.status_code == 403, (quem.name, caminho)
            assert r.json()["detail"] == proibido, (quem.name, caminho)
    # Quem consulta a Pedidos não grava e não vê a Vendas nem o Estoque.
    auth_as(consulta)
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="pedidos"))
    assert r.status_code == 403
    r = await client.patch(f"/api/pricing/tarefas/{da_pedidos}", json={"tarefa": "Outra"})
    assert r.status_code == 403
    r = await client.delete(f"/api/pricing/tarefas/{da_pedidos}")
    assert r.status_code == 403
    assert (await client.get("/api/pricing/tarefas")).status_code == 403
    assert (await client.get("/api/pricing/tarefas", params={"area": "estoque"})).status_code == 403

    # A tarefa da Pedidos continua lá, igual (nada gravou).
    auth_as(c["admin"])
    assert await _lista("pedidos") == ["Conferir os pedidos"]


@pytest.mark.asyncio
async def test_o_sino_e_a_melhoria_da_pedidos(
    client: AsyncClient, auth_as, cenario, db, monkeypatch
):
    from app.config import get_settings

    c = cenario
    # heisenberg abre o ERP (liberado); outro administrador, não. consulta: equipe 2, abre a
    # Pedidos.
    monkeypatch.setattr(get_settings(), "erp_usuarios", c["admin"].email)
    fora_do_erp = _pessoa("outro admin", role=c["admin"].role)
    consulta = _consulta("consulta", vendas=[102])
    db.add_all([fora_do_erp, consulta])
    await db.commit()
    auth_as(c["admin"])
    r = await client.post(
        "/api/pricing/tarefas", json=_corpo(c, area="pedidos", tarefa="t pedidos")
    )
    assert r.status_code == 201, r.text
    t = await db.get(PricingTarefa, uuid.UUID(r.json()["id"]))
    contas = {x.nome: x for x in await svc.contas_do_departamento(db, c["celular"].id)}
    await disparo.gravar_resultados(
        disparo.TarefaDoDisparo.de(t),
        executada_em=datetime(2026, 12, 10, 12, tzinfo=UTC),
        resultados=[disparo.ResultadoDaConta(contas["atlas"], False, "Não cobrada", "x")],
    )
    await db.commit()
    linha = (
        (
            await db.execute(
                select(PricingTarefaResumo).where(PricingTarefaResumo.tarefa == "t pedidos")
            )
        )
        .scalars()
        .one()
    )
    assert linha.area == "pedidos"
    # O Resumo da Pedidos tem a linha; o da Vendas e o do Estoque, não.
    for area, esperado in (("pedidos", ["t pedidos"]), ("estoque", []), (None, [])):
        params = {"dept": "celular", **({"area": area} if area else {})}
        r = await client.get("/api/pricing/resumo", params=params)
        assert [x["tarefa"] for x in r.json()["linhas"]] == esperado, area

    # O sino: o Gerente da Pedidos; só para os administradores que abrem a tela (o liberado) —
    # nem o sino de todos os administradores, nem o de fora do ERP. M-823 (Eduardo 12/12/2026): o
    # Gerente é só do administrador; quem consulta a Pedidos, da equipe da linha, não recebe mais
    # (até 12/12 recebia).
    avisos = [
        a
        for a in (
            await db.execute(
                select(Alert)
                .where(Alert.type == AlertType.TABELA_PRECOS_MELHORIA)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
        if (a.payload or {}).get("resumo_id") == str(linha.id)
    ]
    assert {(a.payload or {}).get("link") for a in avisos} == {"/erp-pedidos?gerente=resumo"}
    assert {str(a.user_id) if a.user_id else a.escopo for a in avisos} == {str(c["admin"].id)}
    assert all(a.message.startswith("Pedidos › Gerente · ") for a in avisos)

    # A melhoria: M-823, quem consulta a Pedidos não grava mais na linha (até 12/12 gravava); o
    # administrador grava.
    auth_as(consulta)
    r = await client.patch(
        f"/api/pricing/resumo/{linha.id}/melhoria", json={"melhoria": "conferir antes"}
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
    auth_as(c["admin"])
    r = await client.patch(
        f"/api/pricing/resumo/{linha.id}/melhoria", json={"melhoria": "conferir antes"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["area"] == "pedidos"
