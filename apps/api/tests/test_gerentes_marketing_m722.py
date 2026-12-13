"""M-722 (10/12/2026, Prévia 134): o Gerente da Marketing (Tarefas e Resumo) com a lista PRÓPRIA.

Pedido do dono: "fazer gerente semelhante a tabela de vendas, colunas marcas, redes sociais,
tarefas, frequência, observação (informativo)". A tarefa da Marketing não tem centro de custo,
plataforma, conta nem cobrança: tem as marcas (Cadastros › Marcas), as redes sociais (as 6 de hoje)
e só o Informativo. "A permissão é a mesma de quem vê a Marketing": o ver de `marketing_criativos`
(a decisão P6 (a); quem só abre as Lives não vê o Gerente). Incluir, editar e excluir, só o
administrador, como na Vendas.

Aqui: a 0609 (sem centro só na Marketing e na Contas; as colunas novas nascem vazias; desce
tirando as tarefas sem centro e sobe de novo); as regras do Incluir e da edição (as frases do 422);
a lista, as opções e o Resumo da Marketing (sem centro) não se misturam com as outras áreas; quem
lê e quem leva 403; e o Informativo do disparo (uma mensagem ao usuário, com as marcas e as redes,
sem linha no Resumo), que não derruba as tarefas da Vendas na mesma passada.
"""

# ruff: noqa: S608, F811
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base, Marca, PricingTarefa
from app.models.pricing_tarefa import AREA_MARKETING, AREAS_SEM_CENTRO
from app.services import gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401
from tests.test_precos_tarefas_disparo import (  # noqa: F401 — fixtures (o falso é autouse)
    _alertas,
    _linhas,
    _tarefa,
    _Threema,
    c,
    sp,
    threema_falso,
)

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0609_pricing_tarefas_marketing.py"
REVISAO = "0609_pricing_tarefas_marketing"
INFO = "Informativo, sem cobrança"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0609", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0609


def test_0605_depois_da_0604_numa_ponta_so():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == "0608_pricing_tarefas_area"
    # A 0609 tem a lista dela (fixa); M-801 (0625): a Valuation e a Compras vêm depois.
    assert mod.AREAS_SEM_CENTRO == AREAS_SEM_CENTRO[:2] == ("marketing", "contas")
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    assert REVISAO in {r.revision for r in roteiro.walk_revisions("base", pontas[0])}


@pytest.mark.asyncio
async def test_0605_sem_centro_so_na_marketing_desce_e_sobe(db: AsyncSession):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0609"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".pricing_tarefas (id uuid PRIMARY KEY, tarefa text, '
            "segment_id uuid NOT NULL, area text NOT NULL DEFAULT 'vendas')"
        )
    )
    centro = uuid.uuid4()
    for i in range(9):
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas (id, tarefa, segment_id) '
                "VALUES (:i, :t, :s)"
            ),
            {"i": uuid.uuid4(), "t": f"tarefa {i}", "s": centro},
        )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _sem_centro(area: str) -> None:
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas (id, tarefa, segment_id, area) '
                "VALUES (:i, 'x', NULL, :a)"
            ),
            {"i": uuid.uuid4(), "a": area},
        )

    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        linhas = (
            await db.execute(
                text(f'SELECT marca_ids, redes, segment_id FROM "{rascunho}".pricing_tarefas')
            )
        ).all()
        assert len(linhas) == 9
        assert {(tuple(m), tuple(r), s) for m, r, s in linhas} == {((), (), centro)}
        # Sem centro: a Marketing e a Contas, sim; a Vendas e as outras, não.
        await _sem_centro("marketing")
        await _sem_centro("contas")
        await db.commit()
        for area in ("vendas", "estoque", "conciliacao"):
            with pytest.raises(IntegrityError):
                await _sem_centro(area)
            await db.rollback()
        await _passo("downgrade")
        total = (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".pricing_tarefas'))
        ).scalar_one()
        assert total == 9
        colunas = (
            await db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = :s AND column_name IN ('marca_ids', 'redes')"
                ),
                {"s": rascunho},
            )
        ).all()
        assert colunas == []
        with pytest.raises(IntegrityError):
            await _sem_centro("marketing")
        await db.rollback()
        await _passo("upgrade")
        await _sem_centro("marketing")
        await db.commit()
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ------------------------------------------------------------------ a regra da área


def test_a_marketing_tem_tela_e_regra():
    assert AREA_MARKETING == "marketing"
    assert "marketing" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("marketing") == "marketing"
    regra = gerentes.REGRAS["marketing"]
    assert (regra.nome, regra.recurso_tarefas, regra.recurso_resumo) == (
        "Marketing",
        "marketing_criativos",
        "marketing_criativos",
    )
    assert not gerentes.aviso_so_quem_ve("marketing")
    assert gerentes.no_aviso("marketing") == "Marketing › Gerente · "
    assert gerentes.link_do_resumo("marketing") == "/marketing?aba=gerente&gerente=resumo"
    assert disparo.link_do_resumo(None, "marketing") == "/marketing?aba=gerente&gerente=resumo"
    ve = regra.tarefas
    assert ve(_pessoa("criativos", permissions={"marketing_criativos": VER}))
    assert not ve(_pessoa("so lives", permissions={"marketing_lives": VER}))
    assert not ve(
        _pessoa("vendas", permissions={"tabela_precos": VER, "tabela_precos_tarefas": VER})
    )


# ------------------------------------------------------------------ as rotas


@pytest.fixture
async def marcas(db: AsyncSession) -> dict[str, Marca]:
    """3 marcas ativas e 1 desativada (a desativada não entra no menu)."""
    m = {
        n: Marca(nome=n, slug=f"{n.lower()}-{uuid.uuid4().hex[:6]}", ativo=n != "Velha")
        for n in ("Poofy", "inova", "Charlots", "Velha")
    }
    db.add_all(m.values())
    await db.commit()
    return m


def _mkt(m: dict[str, Marca], **kw: Any) -> dict[str, Any]:
    """O corpo do Incluir da Marketing (o da tela)."""
    corpo: dict[str, Any] = {
        "area": "marketing",
        "marca_ids": [str(m["Poofy"].id), str(m["inova"].id)],
        "redes": ["tiktok", "instagram"],
        "tarefa": "Postar 1 vídeo 1.reels 2.stories",
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "informativo_tipo": "nenhum",
    }
    corpo.update(kw)
    return corpo


@pytest.mark.asyncio
async def test_incluir_e_editar_na_marketing(client: AsyncClient, auth_as, cenario, marcas):
    c, m = cenario, marcas
    auth_as(c["admin"])
    r = await client.post("/api/pricing/tarefas", json=_mkt(m))
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["area"] == "marketing"
    assert (t["segment_id"], t["segment_ids"], t["plataformas"], t["contas"]) == (None, [], [], [])
    assert t["cobranca_tipo"] == "nenhuma"
    # As marcas A–Z pelo nome; as redes na ordem das colunas.
    assert [x["nome"] for x in t["marcas"]] == ["inova", "Poofy"]
    assert t["redes"] == ["instagram", "tiktok"]

    # A edição troca só o que veio (a marca e a rede repetidas contam uma vez).
    r = await client.patch(
        f"/api/pricing/tarefas/{t['id']}",
        json={"marca_ids": [str(m["Charlots"].id)] * 2, "redes": ["shopee", "SHOPEE", "youtube"]},
    )
    assert r.status_code == 200, r.text
    assert [x["nome"] for x in r.json()["marcas"]] == ["Charlots"]
    assert r.json()["redes"] == ["youtube", "shopee"]
    # O Informativo a um usuário; a cobrança "nenhuma" (a tela manda) passa.
    r = await client.patch(
        f"/api/pricing/tarefas/{t['id']}",
        json={
            "informativo_tipo": "usuario",
            "informativo_usuario_id": str(c["londres"].id),
            "cobranca_tipo": "nenhuma",
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["informativo_tipo"], r.json()["cobranca_tipo"]) == ("usuario", "nenhuma")

    # As recusas (o Incluir e a edição).
    recusas = [
        (_mkt(m, marca_ids=[]), svc.FRASE_SEM_MARCA),
        (_mkt(m, marca_ids=[str(uuid.uuid4())]), svc.FRASE_MARCA_INVALIDA),
        (_mkt(m, redes=[]), svc.FRASE_SEM_REDE),
        (_mkt(m, redes=["orkut"]), svc.FRASE_REDE_INVALIDA),
        (_mkt(m, segment_id=str(c["celular"].id)), svc.FRASE_SEM_CENTRO_NA_AREA),
        (_mkt(m, plataformas=["amazon"]), svc.FRASE_SEM_CENTRO_NA_AREA),
        (_mkt(m, cobranca_tipo="equipe"), svc.FRASE_SEM_COBRANCA_NA_AREA),
        (_mkt(m, informativo_tipo="equipe"), svc.FRASE_INFORMATIVO_DA_AREA),
    ]
    for corpo, frase in recusas:
        r = await client.post("/api/pricing/tarefas", json=corpo)
        assert (r.status_code, r.json()["detail"]) == (422, frase), corpo
    for corpo, frase in [
        ({"conta_ids": [str(uuid.uuid4())]}, svc.FRASE_SEM_CENTRO_NA_AREA),
        ({"segment_ids": [str(c["celular"].id)]}, svc.FRASE_SEM_CENTRO_NA_AREA),
        (
            {"cobranca_tipo": "usuario", "cobranca_usuario_id": str(c["londres"].id)},
            svc.FRASE_SEM_COBRANCA_NA_AREA,
        ),
        ({"marca_ids": []}, svc.FRASE_SEM_MARCA),
        ({"redes": ["orkut"]}, svc.FRASE_REDE_INVALIDA),
        ({"informativo_tipo": "equipe"}, svc.FRASE_INFORMATIVO_DA_AREA),
    ]:
        r = await client.patch(f"/api/pricing/tarefas/{t['id']}", json=corpo)
        assert (r.status_code, r.json()["detail"]) == (422, frase), corpo
    # Marcas e redes não entram nas outras áreas.
    for area in ("vendas", "estoque"):
        r = await client.post(
            "/api/pricing/tarefas", json=_corpo(c, area=area, marca_ids=[str(m["Poofy"].id)])
        )
        assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SO_NA_MARKETING)
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, redes=["tiktok"]))
        assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SO_NA_MARKETING)


@pytest.mark.asyncio
async def test_a_lista_da_marketing_e_propria(
    client: AsyncClient, auth_as, cenario, marcas, db: AsyncSession
):
    c, m = cenario, marcas
    auth_as(c["admin"])
    assert (await client.post("/api/pricing/tarefas", json=_corpo(c))).status_code == 201
    assert (
        await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque", tarefa="Estoque"))
    ).status_code == 201
    mkt = (await client.post("/api/pricing/tarefas", json=_mkt(m))).json()

    async def _tarefas(**params) -> list[str]:
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        return [t["tarefa"] for t in r.json()]

    assert await _tarefas() == [TAREFA]
    assert await _tarefas(area="estoque") == ["Estoque"]
    assert await _tarefas(area="marketing") == [mkt["tarefa"]]
    # O centro pedido é ignorado na Marketing (as tarefas dela não têm).
    assert await _tarefas(area="marketing", dept="celular") == [mkt["tarefa"]]
    assert await _tarefas(area="marketing", segment_id=str(c["celular"].id)) == [mkt["tarefa"]]

    # As opções: as marcas ativas A–Z e as 6 redes; sem plataformas, contas e equipes.
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "marketing"})
    assert r.status_code == 200, r.text
    o = r.json()
    assert [x["nome"] for x in o["marcas"]] == ["Charlots", "inova", "Poofy"]
    assert [(x["valor"], x["rotulo"]) for x in o["redes"]] == [
        ("instagram", "Instagram"),
        ("facebook", "Facebook"),
        ("twitter", "X (Twitter)"),
        ("tiktok", "TikTok"),
        ("youtube", "YouTube"),
        ("shopee", "Shopee Vídeo"),
    ]
    assert (o["plataformas"], o["contas"], o["equipes"]) == ([], [], [])
    assert "heisenberg" in {u["nome"] for u in o["usuarios"]}
    # As da Vendas, como antes (sem marcas nem redes).
    r = await client.get("/api/pricing/tarefas/opcoes", params={"dept": "celular"})
    assert r.status_code == 200
    assert (r.json()["marcas"], r.json()["redes"]) == ([], [])
    assert r.json()["plataformas"]

    # O Resumo da Marketing lê sem centro (nasce vazio: nada grava nele ainda).
    r = await client.get("/api/pricing/resumo", params={"area": "marketing"})
    assert r.status_code == 200, r.text
    assert r.json() == {"linhas": [], "cortado": False}

    # A marca desativada não entra numa tarefa (o menu não a oferece; nem pela API)...
    url = f"/api/pricing/tarefas/{mkt['id']}"
    r = await client.patch(url, json={"marca_ids": [str(m["Poofy"].id), str(m["Velha"].id)]})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_MARCA_INVALIDA)
    # ...mas a que já estava na tarefa e foi desativada depois fica (some só do menu).
    m["Poofy"].ativo = False
    await db.commit()
    r = await client.patch(url, json={"marca_ids": [str(m["Poofy"].id)]})
    assert r.status_code == 200, r.text
    assert [x["nome"] for x in r.json()["marcas"]] == ["Poofy"]

    # Excluir: a de cada linha e a das marcadas (sem centro, sem erro).
    r = await client.post(
        "/api/pricing/tarefas/excluir-varios", json={"ids": [mkt["id"]], "confirmar": True}
    )
    assert r.status_code == 200, r.text
    assert await _tarefas(area="marketing") == []


@pytest.mark.asyncio
async def test_quem_ve_o_gerente_da_marketing(client: AsyncClient, auth_as, cenario, marcas, db):
    c, m = cenario, marcas
    auth_as(c["admin"])
    mkt = (await client.post("/api/pricing/tarefas", json=_mkt(m))).json()
    criativos = _pessoa("criativos", permissions={"marketing_criativos": VER})
    lives = _pessoa("so lives", permissions={"marketing_lives": VER})
    db.add_all([criativos, lives])
    await db.commit()

    # O administrador lê a lista, as opções (com as 3 marcas e os usuários do menu) e o Resumo.
    r = await client.get("/api/pricing/tarefas", params={"area": "marketing"})
    assert [t["tarefa"] for t in r.json()] == [mkt["tarefa"]]
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "marketing"})
    assert r.status_code == 200
    assert r.json()["usuarios"] != []
    assert len(r.json()["marcas"]) == 3
    assert (
        await client.get("/api/pricing/resumo", params={"area": "marketing"})
    ).status_code == 200

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem abre os Criativos (até
    # 12/12 lia a lista, as opções sem os usuários e o Resumo), quem só abre as Lives e quem vê a
    # Vendas: 403 {"code": "admin_only"} (até 12/12, com o recurso `marketing_criativos`).
    proibido = {"code": "admin_only"}
    for quem in (criativos, lives, c["londres"], c["so_tabela"]):
        auth_as(quem)
        for caminho in (
            "/api/pricing/tarefas",
            "/api/pricing/tarefas/opcoes",
            "/api/pricing/resumo",
        ):
            r = await client.get(caminho, params={"area": "marketing"})
            assert (r.status_code, r.json()["detail"]) == (403, proibido), (quem.name, caminho)
    # Quem abre os Criativos não grava (só o administrador) e não lê as outras áreas.
    auth_as(criativos)
    assert (await client.post("/api/pricing/tarefas", json=_mkt(m))).status_code == 403
    assert (
        await client.patch(f"/api/pricing/tarefas/{mkt['id']}", json={"tarefa": "x"})
    ).status_code == 403
    assert (await client.delete(f"/api/pricing/tarefas/{mkt['id']}")).status_code == 403
    assert (await client.get("/api/pricing/tarefas")).status_code == 403
    assert (await client.get("/api/pricing/tarefas", params={"area": "estoque"})).status_code == 403


# ------------------------------------------------------------------ o disparo


async def _tarefa_mkt(db: AsyncSession, marcas: list[Marca], **kw: Any) -> PricingTarefa:
    t = PricingTarefa(
        area="marketing",
        segment_id=None,
        plataformas=[],
        conta_ids=[],
        marca_ids=[x.id for x in marcas],
        redes=kw.pop("redes", ["tiktok", "instagram"]),
        tarefa=kw.pop("texto", "Postar 1 vídeo 1.reels 2.stories"),
        vezes_por_dia=1,
        fim_de_semana=False,
        cobranca_tipo="nenhuma",
        criado_em=sp(30, 8, mes=11),
        **kw,
    )
    db.add(t)
    await db.commit()
    return t


@pytest.mark.asyncio
async def test_o_informativo_da_marketing_vai_ao_usuario_com_marcas_e_redes(db: AsyncSession, c):
    poofy = Marca(nome="Poofy", slug=f"poofy-{uuid.uuid4().hex[:6]}")
    inova = Marca(nome="inova", slug=f"inova-{uuid.uuid4().hex[:6]}")
    db.add_all([poofy, inova])
    await db.commit()
    await _tarefa_mkt(
        db, [poofy, inova], informativo_tipo="usuario", informativo_usuario_id=c["londres"].id
    )
    # Uma tarefa da Vendas na mesma passada: a tarefa sem centro não derruba a dela.
    await _tarefa(db, c)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["informativos"], out["cobradas"], out["falhas"]) == (2, 1, 1, 0)
    mkt = [(d, t) for _, t, ds in _Threema.envios for d in ds if t.startswith(INFO)]
    assert mkt == [
        (
            "LONDRE01",
            # (a tarefa numerada como na cobrança; as redes na ordem das colunas, não na gravada)
            f"{INFO}\nTarefa: Postar 1 vídeo\n1. reels\n2. stories\n\nMarcas: inova, Poofy"
            "\nRedes sociais: Instagram, TikTok",
        )
    ]
    # O Resumo da Marketing não recebe linha (só a cobrança da Vendas grava).
    assert {r.area for r in (await _linhas(db)).values()} == {"vendas"}
    # Mesmo horário de novo: nada.
    assert (await disparo.disparar(sp(1, 9, 6)))["disparadas"] == 0


@pytest.mark.asyncio
async def test_o_informativo_da_marketing_sem_usuario_vai_ao_sino(db: AsyncSession, c):
    poofy = Marca(nome="Poofy", slug=f"poofy-{uuid.uuid4().hex[:6]}")
    db.add(poofy)
    await db.commit()
    # O usuário do Informativo apagado (a FK põe NULL): ninguém recebe; o sino dos administradores
    # leva ao Resumo do Gerente da Marketing.
    t = await _tarefa_mkt(db, [poofy], informativo_tipo="usuario", informativo_usuario_id=None)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["informativos"], out["falhas"]) == (1, 0)
    assert _Threema.envios == []
    sinos = [a for a in await _alertas(db) if a.dedupe_key.startswith("precos_tarefa_informativo:")]
    assert len(sinos) == 1
    assert sinos[0].payload["tarefa_id"] == str(t.id)
    assert sinos[0].payload["link"] == "/marketing?aba=gerente&gerente=resumo"
    assert "sem usuário do informativo" in sinos[0].message
    assert await _linhas(db) == {}
