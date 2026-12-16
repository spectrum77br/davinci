"""A aba Garantia do Atendimento (M-737) e o Custo no Reembolso (M-738), Prévia 140, 10/12/2026.

- GET /api/garantias/sac/formularios: uma linha por formulário do SAC, com a venda achada (NF,
  produto, centro de custo) ou "não reconhecida"; só para quem lê o Atendimento; CPF mascarado
  sem `garantias_cpf`; abertas, fechadas ou todas (`situacao`) e a conversa de cada caso (M-898);
- PUT /api/garantias/sac/{id}/custo: o Custo vira o Prejuízo da linha Manutenção do Reembolso
  (Motivo "Garantia <protocolo>"), só a própria linha; apagar zera sem apagar; sem venda não cria,
  cria ao vincular;
- GET /api/garantias/site/nf/{numero}: só reconhecida / não reconhecida (a NF do produto).
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.deps.team_scope import TeamScope
from app.models import Refund, UserRole
from app.models.garantia import GarantiaSac
from app.services import garantia as svc
from app.services import garantia_sac as sac
from tests.test_garantia_auto import HOJE, _garantias, _nf, _pedido, _rodar
from tests.test_garantia_sac import _formulario, _protocolo

# M-959: a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}


@pytest.fixture(autouse=True)
def _hoje(monkeypatch):
    # O mesmo "hoje" dos testes do SAC (a venda de 01/10 ainda na garantia).
    monkeypatch.setattr(svc, "hoje", lambda: HOJE)


# ── Puras ────────────────────────────────────────────────────────────────────


def test_data_do_defeito():
    assert sac.data_do_defeito("18/10/2026") == date(2026, 10, 18)
    assert sac.data_do_defeito("5/12/26") == date(2026, 12, 5)
    assert sac.data_do_defeito("2026-12-05") == date(2026, 12, 5)
    assert sac.data_do_defeito("31/02/2026") is None
    assert sac.data_do_defeito(None) is None and sac.data_do_defeito("ontem") is None


def test_queda_e_conexao():
    assert sac.queda("Não") is False and sac.queda("Sim — caiu da mesa") is True
    assert sac.queda("nao") is False and sac.queda(None) is None and sac.queda("talvez") is None
    assert sac.conexao("Tomada direta") == "Tomada"
    assert sac.conexao("extensão") == "Extensão"
    assert sac.conexao("Adaptador") == "Adaptador"
    assert sac.conexao("Não se aplica") == "Não se aplica"
    assert sac.conexao(None) is None and sac.conexao("USB do carro") == "USB do carro"


def test_motivo_e_custo_valido():
    assert sac.motivo_do_reembolso("US-26-0006") == "Garantia US-26-0006"
    assert len(sac.motivo_do_reembolso("US-26-1234567890")) <= 24
    assert sac.custo_valido(None) and sac.custo_valido(Decimal("0"))
    assert sac.custo_valido(Decimal("150.5")) and sac.custo_valido(Decimal("150.55"))
    assert not sac.custo_valido(Decimal("-1")) and not sac.custo_valido(Decimal("1.555"))
    assert not sac.custo_valido(Decimal("NaN"))


# ── A lista da aba ───────────────────────────────────────────────────────────


async def _dois_casos(db):
    """US-26-0009 ligado à venda (pelo pedido) e US-26-0012 sem venda (CPF sem compra)."""
    await _pedido(db)
    await _nf(db)
    await _rodar(db)
    await _protocolo(db, _formulario())
    await _protocolo(
        db,
        _formulario(
            cpf="111.444.777-35",
            pedido="—",
            nf="4321",
            protocolo="US-26-0012",
            modelo="Airfryer 4L",
        ),
        numero="US-26-0012",
    )
    await _rodar(db)
    casos = {c.protocolo: c for c in (await db.execute(select(GarantiaSac))).scalars()}
    return casos["US-26-0009"], casos["US-26-0012"]


async def test_lista_da_aba(client, db, make_user, auth_as):
    ligado, solto = await _dois_casos(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get("/api/garantias/sac/formularios")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["total"] == 2 and corpo["prazo_dias"] == 30
    linhas = {i["protocolo"]: i for i in corpo["itens"]}
    a = linhas["US-26-0009"]
    assert (a["reconhecida"], a["nota_fiscal"]) == (True, "2611")
    assert a["garantia_id"] == ligado.garantia_id
    assert a["nome"].startswith("Maria da Nota") and a["email"] == "maria@example.com"
    assert a["telefone"] == "(19) 98888-7777" and a["cep"] == "13400-000"
    assert a["endereco"].startswith("Rua das Flores")
    assert a["data_defeito"] == "2026-10-18" and a["defeito"].startswith("O celular não liga")
    assert a["queda"] is False and a["conexao"] is None
    assert a["centro_custo"] == "Celular" and a["produto_descricao"]
    assert (a["custo"], a["finalizado"], a["confirmado"]) == (None, False, False)
    # O admin vê o CPF inteiro (admin tem todas as permissões).
    assert a["cpf"] == "529.982.247-25"
    b = linhas["US-26-0012"]
    assert (b["reconhecida"], b["nota_fiscal"], b["nf_cliente"]) == (False, None, "4321")
    assert (b["produto_descricao"], b["produto_cliente"]) == (None, "Airfryer 4L")
    assert b["garantia_id"] is None and solto.garantia_id is None


async def test_lista_cpf_mascarado_e_escopo(client, db, make_user, auth_as):
    """Quem lê o Atendimento sem escopo irrestrito e sem a loja da venda: nenhuma linha (o caso
    sem venda é só do escopo irrestrito); o CPF nunca sai inteiro sem `garantias_cpf`."""
    await _dois_casos(db)
    auth_as(await make_user(permissions={"atendimento": {"view": True}, **CAIXA}))
    r = await client.get("/api/garantias/sac/formularios")
    assert r.status_code == 200, r.text
    for i in r.json()["itens"]:
        assert i["cpf"] is None or "*" in i["cpf"]


# ── Abertas e fechadas, e a conversa do caso (M-898) ─────────────────────────

ROTA = "/api/garantias/sac/formularios"


async def _tres_casos(db):
    """US-26-0012 sem venda, US-26-0010 com a venda e encerrado, US-26-0009 com a venda e aberto
    — nesta ordem, do mais novo ao mais antigo."""
    ligado, solto = await _dois_casos(db)
    encerrado = await _mais_um(db, ligado, "US-26-0010", encerrado=True)
    ligado.recebido_em = datetime(2026, 10, 10, 9, tzinfo=UTC)
    encerrado.recebido_em = datetime(2026, 10, 11, 9, tzinfo=UTC)
    solto.recebido_em = datetime(2026, 10, 12, 9, tzinfo=UTC)
    await db.commit()
    return ligado, encerrado, solto


async def _mais_um(db, ligado, protocolo, *, encerrado=False, recebido_em=None):
    """Outro caso da mesma venda, com a conversa dele."""
    caso = GarantiaSac(
        conversa_id=await _protocolo(db, _formulario(protocolo=protocolo), numero=protocolo),
        protocolo=protocolo,
        recebido_em=recebido_em or ligado.recebido_em,
        campos={"nome": "Cliente Inventado"},
        garantia_id=ligado.garantia_id,
        vinculo="pedido",
    )
    if encerrado:
        caso.confirmado_em = caso.encerrado_em = datetime(2026, 10, 15, tzinfo=UTC)
        caso.encerrado_motivo = "pessoa"
    db.add(caso)
    await db.commit()
    return caso


async def _protocolos(client, situacao=None) -> list[str]:
    r = await client.get(ROTA, params={"situacao": situacao} if situacao else None)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["total"] == len(corpo["itens"]) and corpo["prazo_dias"] == 30
    return [i["protocolo"] for i in corpo["itens"]]


async def test_lista_por_situacao(client, db, make_user, auth_as):
    await _tres_casos(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    # Sem o parâmetro, a lista de antes: todos, do mais novo ao mais antigo.
    todos = ["US-26-0012", "US-26-0010", "US-26-0009"]
    assert await _protocolos(client) == todos
    assert await _protocolos(client, "todas") == todos
    # A sem venda nunca fecha: está nas abertas.
    assert await _protocolos(client, "abertas") == ["US-26-0012", "US-26-0009"]
    assert await _protocolos(client, "fechadas") == ["US-26-0010"]


async def test_confirmada_e_nao_encerrada_e_aberta(client, db, make_user, auth_as):
    """Encerrar põe nas fechadas; reabrir devolve às abertas (a confirmação não conta)."""
    ligado, _solto = await _dois_casos(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    for acao, aba in (("confirmar", "abertas"), ("encerrar", "fechadas"), ("reabrir", "abertas")):
        r = await client.post(f"/api/garantias/sac/{ligado.id}/{acao}", json={})
        assert r.status_code == 200, (acao, r.text)
        onde = {s for s in ("abertas", "fechadas") if "US-26-0009" in await _protocolos(client, s)}
        assert onde == {aba}, acao


async def test_o_limite_conta_depois_da_situacao(client, db, make_user, auth_as, monkeypatch):
    """2 encerrados antigos e 3 abertos novos com o limite em 2: as fechadas trazem os dois
    encerrados; sem o parâmetro, nenhum deles."""
    ligado, encerrado, _solto = await _tres_casos(db)
    antigo = datetime(2026, 9, 1, tzinfo=UTC)
    encerrado.recebido_em = antigo
    await db.commit()
    await _mais_um(db, ligado, "US-26-0008", encerrado=True, recebido_em=antigo)
    await _mais_um(db, ligado, "US-26-0013", recebido_em=datetime(2026, 10, 13, tzinfo=UTC))
    monkeypatch.setattr("app.routers.garantias.FORMULARIOS_MAX", 2)
    auth_as(await make_user(role=UserRole.ADMIN))
    # Recebidos no mesmo instante: o gravado por último primeiro (id), como antes.
    assert await _protocolos(client, "fechadas") == ["US-26-0008", "US-26-0010"]
    assert await _protocolos(client) == ["US-26-0013", "US-26-0012"]
    assert await _protocolos(client, "abertas") == ["US-26-0013", "US-26-0012"]


async def test_situacao_desconhecida_422(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    for valor in ("xyz", "", "Abertas"):
        assert (await client.get(ROTA, params={"situacao": valor})).status_code == 422, valor


async def test_sem_escopo_irrestrito_nao_ve_a_sem_venda(
    client, db, make_user, auth_as, monkeypatch
):
    """Quem só tem a loja da venda vê a aberta e a encerrada dela; a sem venda, em nenhuma."""

    async def _so_a_loja(_s, _u):
        return TeamScope(unrestricted=False, bling_store_ids={"L1"})

    monkeypatch.setattr("app.routers.garantias.escopo_do_atendimento", _so_a_loja)
    await _tres_casos(db)
    auth_as(await make_user(permissions={"atendimento": {"view": True}, **CAIXA}))
    assert await _protocolos(client, "abertas") == ["US-26-0009"]
    assert await _protocolos(client, "todas") == ["US-26-0010", "US-26-0009"]
    assert await _protocolos(client, "fechadas") == ["US-26-0010"]


async def test_cada_item_traz_a_conversa_do_caso(client, db, make_user, auth_as):
    casos = {c.protocolo: str(c.conversa_id) for c in await _tres_casos(db)}
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get(ROTA)
    assert {i["protocolo"]: i["conversa_id"] for i in r.json()["itens"]} == casos
    assert len(set(casos.values())) == 3


async def test_lista_so_para_quem_ve_a_garantia(client, db, make_user, auth_as):
    """M-959 (16/12/2026): a subaba Garantia pelo grupo (Garantia ou Caixa); sem nenhuma, 403."""
    await _dois_casos(db)
    for permissoes, status in (
        ({}, 403),
        ({"atendimento_metricas": {"view": True}}, 403),
        ({"garantias": {"view": True}}, 200),
        (CAIXA, 200),
    ):
        auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
        r = await client.get("/api/garantias/sac/formularios")
        assert r.status_code == status, permissoes


# ── O Custo → Reembolso ──────────────────────────────────────────────────────


async def _linhas_do_reembolso(db, pedido="310001"):
    return list(
        (
            await db.execute(
                select(Refund).where(Refund.pedido_bling == pedido).order_by(Refund.created_at)
            )
        ).scalars()
    )


async def test_custo_cria_e_atualiza_a_linha_do_reembolso(client, db, make_user, auth_as):
    ligado, _solto = await _dois_casos(db)
    sac_id = ligado.id  # guardado: o expire_all abaixo apaga o que está carregado
    # Uma linha que já existe no mesmo pedido: nunca muda.
    db.add(Refund(pedido_bling="310001", conta="Loja X", tipo="Logistica", prejuizo=12.0))
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.put(f"/api/garantias/sac/{sac_id}/custo", json={"custo": "150.50"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": sac_id, "custo": 150.5, "no_reembolso": True}
    db.expire_all()
    await db.refresh(admin)  # o usuário do auth_as volta carregado (senão MissingGreenlet)
    linhas = await _linhas_do_reembolso(db)
    achado = await db.execute(select(GarantiaSac).where(GarantiaSac.id == sac_id))
    garantia = achado.scalar_one()
    assert garantia.custo == Decimal("150.50")
    nossa = [x for x in linhas if x.motivo == "Garantia US-26-0009"]
    outra = [x for x in linhas if x.tipo == "Logistica"]
    assert len(nossa) == 1 and (nossa[0].tipo, nossa[0].prejuizo) == ("Manutenção", 150.5)
    assert outra[0].prejuizo == 12.0
    # Salvar de novo só muda o Prejuízo da MESMA linha.
    r = await client.put(f"/api/garantias/sac/{sac_id}/custo", json={"custo": 90})
    assert r.status_code == 200
    db.expire_all()
    await db.refresh(admin)  # o usuário do auth_as volta carregado (senão MissingGreenlet)
    linhas = await _linhas_do_reembolso(db)
    nossa = [x for x in linhas if x.motivo == "Garantia US-26-0009"]
    assert len(nossa) == 1 and nossa[0].prejuizo == 90.0 and len(linhas) == 2
    # Apagar o custo zera o Prejuízo sem apagar a linha.
    r = await client.put(f"/api/garantias/sac/{sac_id}/custo", json={"custo": None})
    assert r.status_code == 200 and r.json()["custo"] is None
    db.expire_all()
    await db.refresh(admin)  # o usuário do auth_as volta carregado (senão MissingGreenlet)
    linhas = await _linhas_do_reembolso(db)
    nossa = [x for x in linhas if x.motivo == "Garantia US-26-0009"]
    assert len(nossa) == 1 and nossa[0].prejuizo == 0.0 and len(linhas) == 2
    assert [x.prejuizo for x in linhas if x.tipo == "Logistica"] == [12.0]


async def test_custo_sem_venda_so_vai_ao_reembolso_ao_vincular(client, db, make_user, auth_as):
    _ligado, solto = await _dois_casos(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.put(f"/api/garantias/sac/{solto.id}/custo", json={"custo": 80})
    assert r.status_code == 200 and r.json()["no_reembolso"] is False
    assert (await db.execute(select(Refund))).scalars().all() == []
    [g] = await _garantias(db)
    r = await client.post(f"/api/garantias/sac/{solto.id}/vincular", json={"garantia_id": g.id})
    assert r.status_code == 200, r.text
    db.expire_all()
    [linha] = (await db.execute(select(Refund))).scalars().all()
    assert (linha.pedido_bling, linha.tipo, linha.motivo, linha.prejuizo) == (
        "310001",
        "Manutenção",
        "Garantia US-26-0012",
        80.0,
    )


async def test_custo_invalido(client, db, make_user, auth_as):
    ligado, _ = await _dois_casos(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    for valor in (-5, "1.555"):
        r = await client.put(f"/api/garantias/sac/{ligado.id}/custo", json={"custo": valor})
        assert r.status_code == 422, r.text
    r = await client.put("/api/garantias/sac/999999/custo", json={"custo": 10})
    assert r.status_code == 404


# ── A rota do site ───────────────────────────────────────────────────────────


async def test_rota_do_site_so_diz_reconhecida(client, db, auth_as):
    await _pedido(db)
    await _nf(db)  # produto 2611
    await _nf(db, numero="1946", valor=17)  # embalagem
    await _rodar(db)
    auth_as(None)
    r = await client.get("/api/garantias/site/nf/2611")
    assert r.status_code == 200 and r.json() == {"reconhecida": True}
    assert (await client.get("/api/garantias/site/nf/000.002.611")).json() == {"reconhecida": True}
    assert (await client.get("/api/garantias/site/nf/1946")).json() == {"reconhecida": False}
    assert (await client.get("/api/garantias/site/nf/abc")).json() == {"reconhecida": False}
