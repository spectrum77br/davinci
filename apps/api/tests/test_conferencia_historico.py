"""O histórico por dia da Conferência e o grupo da conta sem lista fixa (M-433, 04/12/2026).

- gravar e ler por plataforma, contas, de e até; regravar o dia (também os centros 0 e -1) não
  duplica; None fica None e 0 fica 0;
- `so_lidas`: reler só o gasto não apaga as vendas já gravadas;
- centro de custo com a caixinha "Tabela de Preços" vale sem migration (no histórico e no grupo da
  conta); sem ela, recusado; "mala" e "celular" como sempre;
- o banco aceita o TikTok; a rota continua recusando.
Só dados FALSOS.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    CentroCusto,
    ConferenciaDia,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    MarketingAccount,
    Segment,
    UserRole,
)
from app.routers import marketing_conferencia as mc
from app.services.conferencia_shopee import centros, historico

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
DIA = date(2026, 12, 2)
LIDO = datetime(2026, 12, 3, 16, 30, tzinfo=UTC)


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    """Como em test_conferencia_shopee_api: o ambiente de teste não liga `enable_marketing`."""
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture
async def raizes(db) -> dict[str, Segment]:
    """Celular, Eletro e Mala (fixos), um centro novo marcado, um desmarcado, um marcado com a raiz
    desativada e uma categoria de venda (filha)."""
    nomes = ("celular", "eletro", "mala", "brinquedos", "papelaria", "antigo")
    raizes = {n: Segment(name=n.title(), slug=n, active=n != "antigo") for n in nomes}
    db.add_all(raizes.values())
    await db.flush()
    filha = Segment(name="Mala G", slug="mala-g", parent_id=raizes["mala"].id)
    db.add(filha)
    db.add_all(
        CentroCusto(
            nome=n.title(),
            segment_id=raiz.id,
            fixo=n in ("celular", "eletro", "mala"),
            tabela_precos=n != "papelaria",
        )
        for n, raiz in raizes.items()
    )
    await db.commit()
    return {**raizes, "filha": filha}


@pytest.fixture
async def contas(db) -> dict[str, ConferenciaShopeeConta]:
    contas = {
        "Mini": ConferenciaShopeeConta(plataforma="tiktok", nome="Mini", grupo="celular"),
        "Poofy": ConferenciaShopeeConta(plataforma="tiktok", nome="Poofy", grupo="mala"),
        "Caio": ConferenciaShopeeConta(plataforma="shopee", nome="Caio", grupo="celular"),
    }
    db.add_all(contas.values())
    await db.commit()
    return contas


def _linha(conta: ConferenciaShopeeConta, centro, **campos) -> historico.Linha:
    return historico.Linha(
        **{
            "plataforma": conta.plataforma,
            "conta_id": conta.id,
            "dia": DIA,
            "centro": centro,
            "canal": historico.AFILIADOS,
            "lido_em": LIDO,
            "fonte": "teste",
            **campos,
        }
    )


async def _total(db) -> int:
    return (await db.execute(select(func.count()).select_from(ConferenciaDia))).scalar_one()


async def test_gravar_ler_e_regravar_nao_duplica(db, raizes, contas):
    mini, poofy = contas["Mini"], contas["Poofy"]
    linhas = [
        _linha(mini, raizes["celular"].id, vendas=19427.96, investimento=Decimal("888.53")),
        _linha(mini, raizes["eletro"].id, vendas=0, investimento=0),
        _linha(mini, historico.CENTRO_SO_CONTA, impressoes=167855, cliques=14766.0, pedidos=25),
        _linha(mini, historico.CENTRO_FORA, vendas=10),
        _linha(poofy, raizes["mala"].id, vendas=0, impressoes=1266, cliques=40),
    ]
    assert await historico.gravar(db, linhas) == 5
    await db.commit()

    lidas = await historico.ler(db, "tiktok", [mini.id, poofy.id], DIA, DIA)
    por_chave = {(x.conta_id, x.centro): x for x in lidas}
    assert len(lidas) == 5
    celular = por_chave[mini.id, str(raizes["celular"].id)]
    assert celular == _linha(
        mini, str(raizes["celular"].id), vendas=Decimal("19427.96"), investimento=Decimal("888.53")
    )
    # None fica None e 0 fica 0: nunca troca.
    assert (celular.impressoes, celular.cliques, celular.pedidos, celular.unidades) == (None,) * 4
    eletro = por_chave[mini.id, str(raizes["eletro"].id)]
    assert (eletro.vendas, eletro.investimento, eletro.impressoes) == (0, 0, None)
    so_conta = por_chave[mini.id, "0"]
    assert (so_conta.impressoes, so_conta.cliques, so_conta.pedidos) == (167855, 14766, 25)
    assert so_conta.vendas is None

    # Reler o dia inteiro (centros 0 e -1 também) substitui: nem duplica nem soma.
    depois = LIDO + timedelta(days=1)
    relidas = [replace(x, vendas=5, impressoes=None, lido_em=depois) for x in linhas]
    await historico.gravar(db, relidas)
    await db.commit()
    assert await _total(db) == 5
    for x in await historico.ler(db, "tiktok", [mini.id, poofy.id], DIA, DIA):
        assert (x.vendas, x.impressoes, x.lido_em) == (5, None, depois)


async def test_ler_filtra_plataforma_contas_e_periodo(db, raizes, contas):
    mini, poofy, caio = contas.values()
    mala = raizes["mala"].id
    dias = [DIA + timedelta(days=d) for d in range(4)]
    await historico.gravar(
        db, [_linha(c, mala, dia=d, vendas=1) for c in (mini, poofy, caio) for d in dias]
    )
    lidas = await historico.ler(db, "tiktok", [mini.id, caio.id], dias[1], dias[2])
    assert [(x.conta_id, x.dia) for x in lidas] == [(mini.id, dias[1]), (mini.id, dias[2])]
    assert await historico.ler(db, "tiktok", [], dias[0], dias[3]) == []


async def test_so_lidas_nao_apaga_o_que_ja_esta_gravado(db, raizes, contas):
    caio, celular = contas["Caio"], raizes["celular"].id
    ads = _linha(caio, celular, canal=historico.ADS, vendas=100, cliques=9, investimento=10)
    await historico.gravar(db, [ads])

    so_gasto = replace(ads, vendas=None, cliques=None, investimento=0, fonte="releitura")
    nada = _linha(caio, raizes["eletro"].id, canal=historico.ADS)
    assert await historico.gravar(db, [so_gasto, nada], so_lidas=True) == 1
    (x,) = await historico.ler(db, "shopee", [caio.id], DIA, DIA)
    assert (x.vendas, x.cliques, x.pedidos) == (100, 9, None)
    assert (x.investimento, x.fonte) == (0, "releitura")

    # Sem o parâmetro, o que não veio volta a "não lido".
    await historico.gravar(db, [so_gasto])
    (x,) = await historico.ler(db, "shopee", [caio.id], DIA, DIA)
    assert (x.vendas, x.cliques, x.investimento) == (None, None, 0)


async def test_lote_grande(db, raizes, contas):
    """Mais linhas do que cabe num INSERT (a carga desde agosto)."""
    n = historico._LOTE + 1
    linhas = [_linha(contas["Caio"], "0", dia=DIA - timedelta(days=d), vendas=d) for d in range(n)]
    assert await historico.gravar(db, linhas) == n
    assert await _total(db) == n


async def test_centro_que_nao_vale_nao_grava_nada(db, raizes, contas):
    caio = contas["Caio"]
    boa = _linha(caio, raizes["mala"].id, vendas=1)
    for ruim in (raizes["papelaria"].id, raizes["antigo"].id, raizes["filha"].id, uuid4(), "mala"):
        with pytest.raises(ValueError, match="centro de custo não aceito"):
            await historico.gravar(db, [boa, replace(boa, centro=ruim)])
    with pytest.raises(ValueError, match="linha repetida"):
        await historico.gravar(db, [boa, replace(boa, vendas=2)])
    assert await _total(db) == 0
    # O centro novo com a caixinha vale sem migration.
    assert await historico.gravar(db, [replace(boa, centro=raizes["brinquedos"].id)]) == 1


async def test_apagar_a_conta_nao_leva_o_historico(db, raizes, contas):
    await historico.gravar(db, [_linha(contas["Caio"], "0", vendas=1)])
    await db.commit()
    await db.delete(contas["Caio"])
    with pytest.raises(IntegrityError, match="fk_conferencia_dia_conta"):
        await db.commit()
    await db.rollback()


async def test_conferir_grupo(db, raizes):
    async def grupo(valor) -> str | None:
        return await centros.conferir_grupo(db, str(valor))

    assert (await grupo("mala"), await grupo("celular")) == ("mala", "celular")
    # O id de Mala e de Celular é o grupo de sempre (o relatório lê o nome).
    assert await grupo(raizes["mala"].id) == "mala"
    assert await grupo(raizes["celular"].id) == "celular"
    novo = str(raizes["brinquedos"].id)
    assert await grupo(novo) == novo and await grupo(novo.upper()) == novo
    recusados = ("eletro", "", "0", "-1", uuid4(), *(
        raizes[n].id for n in ("papelaria", "antigo", "filha")
    ))
    for valor in recusados:
        assert await grupo(valor) is None, valor


async def test_put_da_conta_aceita_o_centro_novo(client, db, make_user, auth_as, raizes, contas):
    auth_as(await make_user(role=UserRole.ADMIN))
    url = f"{API}/contas/{contas['Caio'].id}"
    novo = str(raizes["brinquedos"].id)
    r = await client.put(url, json={"grupo": novo})
    assert (r.status_code, r.json()["grupo"]) == (200, novo), r.text
    r = await client.put(url, json={"grupo": str(raizes["papelaria"].id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "grupo_invalido")
    r = await client.put(url, json={"grupo": "mala"})
    assert (r.status_code, r.json()["grupo"]) == (200, "mala")
    # Sem o grupo (ou nulo), fica como está.
    r = await client.put(url, json={"grupo": None, "ordem": 3})
    assert (r.json()["grupo"], r.json()["ordem"]) == ("mala", 3)


async def test_tiktok_grava_no_banco_e_a_rota_recusa(client, db, make_user, auth_as, contas):
    db.add_all(
        [
            ConferenciaShopeeExecucao(
                plataforma="tiktok", tipo="semanal", origem="manual", semanas=[],
                afiliados_ate=DIA, esperar_afiliados_ate=LIDO, corte=LIDO, prazo=LIDO,
            ),
            MarketingAccount(name="Mini", platform="tiktok", department="celular"),
        ]
    )
    await db.commit()
    auth_as(await make_user(role=UserRole.ADMIN))
    for rota in ("contas", "execucoes"):
        r = await client.get(f"{API}/{rota}", params={"plataforma": "tiktok"})
        assert r.status_code == 422, rota
