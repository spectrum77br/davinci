"""M-823 (Eduardo 12/12/2026): o Gerente (Tarefas e Resumo) é SÓ do administrador, em todas as
telas.

"O Gerente INTEIRO (Tarefas, Resumo e Chamados) é SÓ do administrador, em todas as telas. Os demais
veem os chamados pela tela Chamados." Até 12/12 cada área seguia quem abria a tela dela (M-718,
M-722, M-723, M-724, M-728, M-730, M-801): a Vendas com `tabela_precos`/`tabela_precos_tarefas`, o
Estoque com a caixinha `estoque_gerente` (e tag), a Pedidos com `erp_pedidos`, a Marketing com
`marketing_criativos`, a Conciliação com `conciliacao`, a Compras com `importacao`, o Atendimento
com quem vê o Atendimento; a Contas e a Valuation já eram só do administrador.

Aqui:
- `gerentes.pode_ver`: o administrador lê toda área com tela; quem não é, nenhuma (mesmo com TODAS
  as permissões que antes abriam cada área); área desconhecida, nem o administrador;
- as rotas (GET /api/pricing/tarefas, /tarefas/opcoes, /resumo e PATCH /resumo/{id}/melhoria), em
  todas as áreas de `gerentes.AREAS_COM_TELA` e na Vendas sem `?area=`: quem não é administrador
  leva o 403 {"code": "admin_only"}; o administrador lê (200) e grava a melhoria;
- o aviso "Escreva a melhoria" (`precos_tarefas_disparo.avisar_melhoria`) vai só a administrador:
  o sino de todos eles (escopo "adm"), ou, no Estoque e na Pedidos, um aviso pessoal para cada
  administrador do ERP (`erp_acesso.liberado`); nenhum ao administrador de fora do ERP nessas duas,
  e nenhum a quem não é administrador (nem da equipe da linha, nem com a caixinha e tag).
"""

# ruff: noqa: F811 - o fixture `cenario` importado de tests/test_precos_tarefas
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertType, PricingTarefaResumo, User, UserRole
from app.services import alertas_cerca, gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import VER, _linha, _pessoa, cenario  # noqa: F401

ADMIN_ONLY = {"code": "admin_only"}
TUDO = {"view": True, "edit": True, "delete": True}
# As permissões que, até 12/12, abriam o Gerente de cada área (e as das telas vizinhas).
PERMISSOES_DE_ANTES = (
    "tabela_precos",  # Vendas › Resumo
    "tabela_precos_tarefas",  # Vendas › Tarefas
    "tabela_precos_todas_contas",  # a cerca de equipe do Resumo solta
    "estoque_produtos",  # abre o Estoque (com tag)
    "estoque_gerente",  # a caixinha "Estoque — aba Gerente" (Eduardo 12/12)
    "erp_pedidos",  # a Pedidos do ERP (com tag, sem o Controle de Estoque)
    "marketing_criativos",  # Marketing
    "marketing_lives",
    "conciliacao",  # Conciliação
    "margem",
    "importacao",  # Compras
    "financeiro_contas",  # a tela da Contas (o Gerente dela já era só do administrador)
    "financeiro_valuation",  # a tela da Valuation (idem)
    "valuation",
    "faturas",
    "denuncia",  # Ouvidoria › Jurídico
)
# A Vendas sem `?area=` (como antes) e cada área com tela.
AREAS_DAS_ROTAS: tuple[str | None, ...] = (None, *gerentes.AREAS_COM_TELA)


def _com_tudo(nome: str = "tem tudo", *, vendas: list[int] | None = None) -> User:
    """Quem não é administrador e, até 12/12, abria o Gerente de TODAS as áreas que não eram só
    do administrador: as permissões de cada uma, a tag de estoque e as três equipes. Abre o
    Estoque pela aba Produtos (com a caixinha) e não pelo Controle de Estoque, que tiraria a
    Pedidos (`gerentes.ve_os_pedidos`: o pessoal do Controle não vê o Gerente da Pedidos)."""
    u = _pessoa(
        nome,
        vendas=vendas or [101, 102, 103],
        permissions=dict.fromkeys(PERMISSOES_DE_ANTES, TUDO),
    )
    u.stock_tags = ["mala"]
    return u


def _movimentacao(nome: str = "movimentacao", *, vendas: list[int] | None = None) -> User:
    """O pessoal do estoque com a caixinha: Controle de Estoque "ver", a caixinha e a tag."""
    u = _pessoa(nome, vendas=vendas, permissions={"controle_estoque": VER, "estoque_gerente": VER})
    u.stock_tags = ["mala"]
    return u


def _abria_antes(user: User, area: str) -> bool:
    """A regra da tela da área (a de antes da M-823) deixava `user` ler o Gerente dela?"""
    regra = gerentes.REGRAS[area]
    return bool(regra.tarefas(user) and regra.resumo(user))


def _params(area: str | None) -> dict[str, str]:
    return {"dept": "celular", **({"area": area} if area else {})}


# ------------------------------------------------------------------ a regra (pode_ver/exigir)


def test_pode_ver_e_so_do_administrador_em_todas_as_areas():
    admin = _pessoa("admin", role=UserRole.ADMIN)
    tudo = _com_tudo()
    movimentacao = _movimentacao()
    nada = _pessoa("nada")
    assert gerentes.AREAS_COM_TELA, "nenhuma área com tela?"
    # Sanidade: até 12/12 o `tudo` abria o Gerente de toda área que não era só do administrador
    # (e o `movimentacao`, o do Estoque).
    for area in gerentes.AREAS_COM_TELA:
        regra = gerentes.REGRAS[area]
        assert regra.so_administrador or _abria_antes(tudo, area), area
    assert _abria_antes(movimentacao, "estoque")

    for area in gerentes.AREAS_COM_TELA:
        for oque in ("tarefas", "resumo"):
            assert gerentes.pode_ver(admin, area, oque), (area, oque)
            gerentes.exigir(admin, area, oque)  # não levanta
            for quem in (tudo, movimentacao, nada):
                assert not gerentes.pode_ver(quem, area, oque), (quem.name, area, oque)
                with pytest.raises(HTTPException) as e:
                    gerentes.exigir(quem, area, oque)
                assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY), (
                    quem.name,
                    area,
                    oque,
                )
    assert gerentes.areas_do_resumo(admin) == list(gerentes.AREAS_COM_TELA)
    for quem in (tudo, movimentacao, nada):
        assert gerentes.areas_do_resumo(quem) == [], quem.name

    # Área desconhecida (ou escrita diferente): ninguém, nem o administrador.
    for area in ("xyz", "financeiro", "", "ESTOQUE", "Vendas", " vendas"):
        for quem in (admin, tudo, nada):
            for oque in ("tarefas", "resumo"):
                assert not gerentes.pode_ver(quem, area, oque), (quem.name, area, oque)


# ------------------------------------------------------------------ as rotas


@pytest.mark.asyncio
@pytest.mark.parametrize("area", AREAS_DAS_ROTAS, ids=lambda a: a or "vendas-sem-area")
async def test_quem_nao_e_administrador_leva_403_e_o_administrador_le(
    client: AsyncClient, auth_as, cenario, db: AsyncSession, area: str | None
):
    c = cenario
    tudo = _com_tudo()
    movimentacao = _movimentacao()
    nada = _pessoa("nada")
    db.add_all([tudo, movimentacao, nada])
    # Uma linha com erro da área (equipe 2), para a melhoria.
    linha = _linha(
        c,
        "atlas",
        [2],
        datetime(2026, 12, 12, 12, tzinfo=UTC),
        erro=True,
        area=area or "vendas",
    )
    db.add(linha)
    await db.commit()
    linha_id = linha.id
    leituras = ("/api/pricing/tarefas", "/api/pricing/tarefas/opcoes", "/api/pricing/resumo")
    melhoria = f"/api/pricing/resumo/{linha_id}/melhoria"

    # Quem não é administrador (com tudo o que abria o Gerente até 12/12, o pessoal do estoque com a
    # caixinha, quem vê a Vendas e quem não tem nada): 403 admin_only nas três leituras e na
    # melhoria (também com o corpo que daria 422: o 403 vem antes).
    for quem in (tudo, movimentacao, c["londres"], c["israel"], c["so_tabela"], nada):
        auth_as(quem)
        for caminho in leituras:
            r = await client.get(caminho, params=_params(area))
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), (quem.name, caminho)
        for corpo in ({"melhoria": "conferir antes"}, {"melhoria": "   "}):
            r = await client.patch(melhoria, json=corpo)
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), quem.name
    guardada = await db.get(PricingTarefaResumo, linha_id, populate_existing=True)
    assert guardada.melhoria is None and guardada.melhoria_por is None

    # O administrador lê as três (200) e grava a melhoria na linha da área.
    auth_as(c["admin"])
    for caminho in leituras:
        r = await client.get(caminho, params=_params(area))
        assert r.status_code == 200, (caminho, r.text)
    r = await client.patch(melhoria, json={"melhoria": "conferir antes"})
    assert r.status_code == 200, r.text
    assert (r.json()["area"], r.json()["melhoria"]) == (area or "vendas", "conferir antes")


# ------------------------------------------------------------------ o aviso "Escreva a melhoria"


@pytest.mark.asyncio
@pytest.mark.parametrize("area", gerentes.AREAS_COM_TELA)
async def test_o_aviso_da_melhoria_vai_so_a_administrador(
    db: AsyncSession, cenario, monkeypatch, area: str
):
    from app.config import get_settings

    c = cenario
    # Dois administradores do ERP (o heisenberg do cenário e mais um) e um de fora.
    do_erp = _pessoa("outro do erp", role=UserRole.ADMIN)
    fora_do_erp = _pessoa("admin de fora", role=UserRole.ADMIN)
    # Quem não é administrador, da equipe 2 da linha: o israel (do cenário, com `tabela_precos`),
    # quem tem tudo, o pessoal do estoque com a caixinha e a tag, e quem consulta a Pedidos.
    tudo = _com_tudo(vendas=[102])
    movimentacao = _movimentacao(vendas=[102])
    consulta = _pessoa("consulta", vendas=[102], permissions={"erp_pedidos": VER})
    consulta.stock_tags = ["mala"]
    db.add_all([do_erp, fora_do_erp, tudo, movimentacao, consulta])
    await db.commit()
    monkeypatch.setattr(get_settings(), "erp_usuarios", f"{c['admin'].email},{do_erp.email}")
    nao_admins = (c["israel"], c["londres"], tudo, movimentacao, consulta)
    # Sanidade: até 12/12 os não administradores abriam a tela da área (e recebiam o aviso
    # pessoal, por serem da equipe da linha); o caso só prova algo se for verdade.
    if not gerentes.REGRAS[area].so_administrador:
        assert any(_abria_antes(u, area) for u in nao_admins), area

    linha = _linha(c, "atlas", [2], datetime(2026, 12, 12, 12, tzinfo=UTC), erro=True, area=area)
    db.add(linha)
    await db.commit()
    assert await disparo.avisar_melhoria(db, linha, departamento="celular") >= 1
    await db.commit()
    avisos = (
        (
            await db.execute(
                select(Alert)
                .where(
                    Alert.type == AlertType.TABELA_PRECOS_MELHORIA,
                    Alert.dedupe_key == svc.chave_aviso_melhoria(linha.id),
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    alvos = sorted((a.escopo, str(a.user_id) if a.user_id else None) for a in avisos)
    if gerentes.aviso_so_quem_ve(area):
        # O Estoque e a Pedidos: um pessoal para cada administrador do ERP; nem o sino de todos
        # eles, nem o de fora do ERP.
        assert area in ("estoque", "pedidos")
        assert alvos == sorted(("pessoal", str(u.id)) for u in (c["admin"], do_erp))
    else:
        # As outras: só o sino dos administradores (escopo "adm").
        assert alvos == [("adm", None)]
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — nenhum aviso pessoal a quem
    # não é (até 12/12 o da equipe gravada na linha recebia).
    ids_nao_admins = {str(u.id) for u in nao_admins}
    assert not any(str(a.user_id) in ids_nao_admins for a in avisos)

    async def ve(u: User) -> bool:
        u = await db.get(User, u.id)
        clausula = await alertas_cerca.clausula_visivel(db, u)
        rows = await db.execute(
            select(Alert.id).where(clausula, Alert.dedupe_key == svc.chave_aviso_melhoria(linha.id))
        )
        return rows.first() is not None

    for u in nao_admins:
        assert not await ve(u), (u.name, area)
    assert await ve(c["admin"]) and await ve(do_erp)
    assert await ve(fora_do_erp) is not gerentes.aviso_so_quem_ve(area)

    # Uma vez por erro: avisar de novo não duplica.
    assert await disparo.avisar_melhoria(db, linha, departamento="celular") == 0


def test_as_areas_do_aviso_pessoal_sao_o_estoque_e_a_pedidos():
    """As áreas de tela restrita (o aviso pessoal aos administradores que abrem a tela) são só as
    do ERP; a regra delas não deixa passar administrador de fora do ERP nem quem não é
    administrador entre os que recebem (`precos_tarefas.administradores_que_veem` só lê
    administradores)."""
    restritas = [a for a in gerentes.AREAS_COM_TELA if gerentes.aviso_so_quem_ve(a)]
    assert restritas == ["estoque", "pedidos"]
    fora_do_erp = _pessoa("admin de fora", role=UserRole.ADMIN)
    for area in restritas:
        assert not gerentes.ve_o_resumo_da_linha(area)(fora_do_erp), area
