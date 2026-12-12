"""M-570 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Integrações exclui as
integrações MARCADAS de uma vez — POST /api/integrations/excluir-varios (contrato em
app/services/excluir_varios.py).

Cada integração passa pela MESMA exclusão da lixeira de hoje (DELETE /api/integrations/{id}):
- a permissão de hoje: `integracoes:delete` (administrador passa). Sem ela: 403 nos dois modos e
  nada sai; quem não é administrador mas tem a permissão exclui como hoje;
- os mesmos efeitos: a loja ligada fica sem a integração e a integração sai;
- a que não existe (ou o id que nem é id) volta recusada, com o motivo; a que deu erro no meio
  volta recusada e INTEIRA (a loja continua ligada a ela) e as outras seguem;
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma;
- o "só conferir" (a mesma URL, `so_conferir`): sem detalhe por item, só confere que cada uma
  existe e nunca apaga;
- o Histórico registra cada uma como o DELETE de hoje (o gatilho da tabela `integrations`).
Hoje nada no banco segura a exclusão de uma integração (todas as ligações apagam junto ou ficam
vazias), então não há "em uso": a recusa por item é a que não existe ou a que deu erro.
Só integrações criadas pelo próprio teste (TESTE-PADRAO-1, -2, -3), no banco de teste.

M-778 (11/12/2026): o nome da plataforma na recusa é o Nome do cadastro de Plataforma (Cadastros ›
Contas, `app.services.plataformas`): "ML · TESTE-PADRAO-1"; o Bling (ERP) fica fixo e o código fora
do cadastro aparece cru. O cadastro aqui é de mentira (monkeypatch de `plataformas_do_cadastro`
onde a rota o importa): as 11 de hoje, ou o que o teste pedir.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import (
    Company,
    HistoricoAlteracao,
    Integration,
    IntegrationPlatform,
    Marketplace,
    Store,
    StoreStatus,
    UserRole,
)
from app.routers import integrations as rota_integracoes
from app.security.cipher import encrypt_json
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

BASE = "/api/integrations"
LOTE = f"{BASE}/excluir-varios"
SUMIU = "Integração não encontrada."


def _perms(*, edit: bool = False, delete: bool = False) -> dict:
    return {"integracoes": {"view": True, "edit": edit, "delete": delete}}


# M-778: as 11 de hoje, na ordem do cadastro (o formato de `plataformas_do_cadastro`).
ONZE = [
    ("ml", "ML"),
    ("shopee", "Shopee"),
    ("amazon", "Amazon"),
    ("aliexpress", "AliExpress"),
    ("temu", "Temu"),
    ("tiktok", "TikTok"),
    ("shein", "Shein"),
    ("magalu", "Magalu"),
    ("carrefour", "Carrefour"),
    ("netshoes", "Netshoes"),
    ("site", "Site"),
]


def _cadastro(pares) -> list[dict]:
    return [
        {"codigo": c, "nome": n, "ordem": k, "simbolo": ""} for k, (c, n) in enumerate(pares, 1)
    ]


@pytest.fixture(autouse=True)
def _cadastro_de_plataformas(monkeypatch):
    """O cadastro de Plataforma de mentira (as 11 de hoje): o banco de teste nasce do create_all,
    sem as linhas do cadastro. Devolve as leituras feitas (uma por chamada da rota)."""
    leituras: list = []

    async def ler(session=None):
        leituras.append(session)
        return _cadastro(ONZE)

    monkeypatch.setattr(rota_integracoes, "plataformas_do_cadastro", ler)
    return leituras


async def _admin(make_user, auth_as):
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    return eu


async def _integracoes(db, dono) -> dict[str, Integration]:
    """TESTE-PADRAO-1 (Mercado Livre, ligada a uma loja de teste), TESTE-PADRAO-2 (Shopee, sem
    loja) e TESTE-PADRAO-3 (Magalu: nunca marcada, fica). Credenciais falsas."""
    empresa = Company(razao_social="Teste Padrão LTDA", apelido="teste-padrao")
    db.add(empresa)
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace=Marketplace.ML, status=StoreStatus.ACTIVE)
    db.add(loja)
    await db.flush()
    criar = lambda plataforma, nome, loja_id=None: Integration(  # noqa: E731
        user_id=dono.id,
        store_id=loja_id,
        platform=plataforma,
        name=nome,
        credentials=encrypt_json({"access_token": "falso"}),
    )
    t1 = criar(IntegrationPlatform.ML, "TESTE-PADRAO-1", loja.id)
    t2 = criar(IntegrationPlatform.SHOPEE, "TESTE-PADRAO-2")
    t3 = criar(IntegrationPlatform.MAGALU, "TESTE-PADRAO-3")
    db.add_all([t1, t2, t3])
    await db.flush()
    loja.integration_id = t1.id
    await db.commit()
    return {"t1": t1, "t2": t2, "t3": t3, "loja": loja}


async def _nomes(db) -> list[str]:
    q = select(Integration.name).order_by(Integration.name)
    q = q.execution_options(populate_existing=True)
    return list((await db.execute(q)).scalars().all())


async def _loja_ligada(db, loja_id) -> uuid.UUID | None:
    q = (
        select(Store.integration_id)
        .where(Store.id == loja_id)
        .execution_options(populate_existing=True)
    )
    return await db.scalar(q)


async def _lote(client, ids, **extra) -> dict:
    r = await client.post(LOTE, json={"ids": [str(i) for i in ids], **extra})
    assert r.status_code == 200, r.text
    return r.json()


# ─────────────────────────────────────────── (e)/(h) do pedido


async def test_conferir_nao_apaga_e_excluir_tira_as_marcadas_como_a_lixeira_de_hoje(
    db, client, make_user, auth_as
):
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    t1, t2 = str(m["t1"].id), str(m["t2"].id)
    antes = await _nomes(db)
    assert antes == ["TESTE-PADRAO-1", "TESTE-PADRAO-2", "TESTE-PADRAO-3"]

    # (e) a janela: o "só conferir" não apaga nada (sem detalhe por item).
    conf = await _lote(client, [t1, t2], so_conferir=True)
    assert conf == {"detalhes": {t1: "", t2: ""}, "recusados": []}
    assert await _nomes(db) == antes, "conferir nunca apaga"
    assert await _loja_ligada(db, m["loja"].id) == m["t1"].id, "nem desliga a loja"

    # (h) Excluir as 2: saem; a loja fica sem a integração (como o DELETE de hoje); a 3 fica.
    r = await _lote(client, [t1, t2])
    assert r == {"excluidos": [t1, t2], "recusados": [], "notas": []}
    assert await _nomes(db) == ["TESTE-PADRAO-3"]
    assert await _loja_ligada(db, m["loja"].id) is None
    lista = await client.get(BASE)
    assert [x["name"] for x in lista.json()] == ["TESTE-PADRAO-3"]


async def test_delete_de_hoje_continua_igual(db, client, make_user, auth_as):
    """A lixeira de uma (o DELETE) segue com a mesma resposta: 204, a loja desligada; a que não
    existe, 404 com o código de antes."""
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    r = await client.delete(f"{BASE}/{m['t1'].id}")
    assert r.status_code == 204
    assert await _loja_ligada(db, m["loja"].id) is None
    r = await client.delete(f"{BASE}/{m['t1'].id}")
    assert (r.status_code, r.json()) == (404, {"detail": {"code": "integration_not_found"}})


# ─────────────────────────────────────────── travas por item


async def test_travas_por_item_num_lote_so(db, client, make_user, auth_as):
    """Num lote só: a que existe, a que não existe e o que nem é id — cada uma pela conferência do
    DELETE; a recusa da 1ª não para as seguintes."""
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    livre = str(m["t2"].id)
    sumido = str(uuid.uuid4())
    ids = [sumido, "nao-e-id", livre]
    recusados = [
        {"id": sumido, "nome": sumido, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": "Não encontrado."},
    ]

    conf = await _lote(client, ids, so_conferir=True)
    assert conf == {"detalhes": {livre: ""}, "recusados": recusados}
    assert len(await _nomes(db)) == 3

    r = await _lote(client, ids)
    assert r == {"excluidos": [livre], "recusados": recusados, "notas": []}
    assert await _nomes(db) == ["TESTE-PADRAO-1", "TESTE-PADRAO-3"]


async def test_recusada_no_meio_volta_inteira_e_as_outras_seguem(
    db, client, make_user, auth_as, monkeypatch
):
    """A que cai no meio da exclusão (a loja já desligada e a integração já apagada, antes do
    commit) volta recusada e inteira — ela e a ligação com a loja; a seguinte sai. O nome da
    recusada vem como no cartão: "ML · TESTE-PADRAO-1" (M-778: o Nome do cadastro)."""
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    t1, t2 = str(m["t1"].id), str(m["t2"].id)
    original = rota_integracoes._excluir_integracao

    async def cai_na_1(session, integration_id):
        if str(integration_id) != t1:
            return await original(session, integration_id)
        i = await session.get(Integration, integration_id)
        loja = await session.get(Store, i.store_id)
        loja.integration_id = None
        await session.delete(i)
        await session.flush()  # já apagou…
        raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_integracoes, "_excluir_integracao", cai_na_1)
    r = await _lote(client, [t1, t2])
    assert r == {
        "excluidos": [t2],
        "recusados": [{"id": t1, "nome": "ML · TESTE-PADRAO-1", "motivo": MOTIVO_FALHA}],
        "notas": [],
    }
    assert await _nomes(db) == ["TESTE-PADRAO-1", "TESTE-PADRAO-3"], "a recusada ficou"
    assert await _loja_ligada(db, m["loja"].id) == m["t1"].id, "e a loja segue ligada a ela"


async def test_m778_recusa_com_o_nome_do_cadastro_bling_fixo_e_codigo_fora_cru(
    db, client, make_user, auth_as, monkeypatch
):
    """M-778: a recusa diz "<Nome do cadastro> · <integração>". Com o ml renomeado para "Mercado
    Livre" e a Shopee fora do cadastro: "Mercado Livre · …", "shopee · …" (o código cru) e o Bling
    (ERP), que não é marketplace, fixo. O cadastro é lido uma vez por chamada; nada sai."""
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    erp = Integration(
        user_id=eu.id,
        platform=IntegrationPlatform.BLING,
        name="TESTE-PADRAO-BLING",
        credentials=encrypt_json({"access_token": "falso"}),
    )
    db.add(erp)
    await db.commit()
    t1, t2, tb = str(m["t1"].id), str(m["t2"].id), str(erp.id)

    leituras: list = []

    async def cadastro_renomeado(session=None):
        leituras.append(session)
        return _cadastro([("ml", "Mercado Livre"), ("amazon", "Amazon"), ("magalu", "Magalu")])

    async def cai_sempre(session, integration_id):
        raise RuntimeError("caiu")

    monkeypatch.setattr(rota_integracoes, "plataformas_do_cadastro", cadastro_renomeado)
    monkeypatch.setattr(rota_integracoes, "_excluir_integracao", cai_sempre)
    r = await _lote(client, [t1, t2, tb])
    assert r == {
        "excluidos": [],
        "recusados": [
            {"id": t1, "nome": "Mercado Livre · TESTE-PADRAO-1", "motivo": MOTIVO_FALHA},
            {"id": t2, "nome": "shopee · TESTE-PADRAO-2", "motivo": MOTIVO_FALHA},
            {"id": tb, "nome": "Bling (ERP) · TESTE-PADRAO-BLING", "motivo": MOTIVO_FALHA},
        ],
        "notas": [],
    }
    assert len(leituras) == 1, "o cadastro é lido uma vez por chamada"
    assert len(await _nomes(db)) == 4, "nada saiu"
    assert not hasattr(rota_integracoes, "ROTULO_PLATAFORMA"), "saiu o dicionário fixo"


async def test_m778_sem_id_valido_nem_le_o_cadastro(
    db, client, make_user, auth_as, _cadastro_de_plataformas
):
    """Só ids que nem são id: a recusa mostra o próprio id e o cadastro nem é lido."""
    await _admin(make_user, auth_as)
    r = await _lote(client, ["nao-e-id"])
    assert r["recusados"] == [{"id": "nao-e-id", "nome": "nao-e-id", "motivo": "Não encontrado."}]
    assert _cadastro_de_plataformas == []


# ─────────────────────────────────────────── (g) permissão


@pytest.mark.parametrize("so_conferir", [False, True])
async def test_sem_integracoes_delete_recusa_e_nada_sai(
    db, client, make_user, auth_as, so_conferir
):
    """(g) Sem integracoes/delete (mesmo com ver e editar): a rota recusa as 2 como o DELETE de
    hoje (403), nos dois modos, e nada sai."""
    dono = await make_user(role=UserRole.ADMIN)
    m = await _integracoes(db, dono)
    auth_as(await make_user(role=UserRole.USER, permissions=_perms(edit=True)))
    ids = [str(m["t1"].id), str(m["t2"].id)]
    r = await client.post(LOTE, json={"ids": ids, "so_conferir": so_conferir})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "forbidden"
    d = await client.delete(f"{BASE}/{ids[0]}")
    assert d.status_code == 403, "a lixeira de hoje recusa igual"
    assert len(await _nomes(db)) == 3
    assert await _loja_ligada(db, m["loja"].id) == m["t1"].id


async def test_quem_tem_integracoes_delete_exclui_sem_ser_administrador(
    db, client, make_user, auth_as
):
    dono = await make_user(role=UserRole.ADMIN)
    m = await _integracoes(db, dono)
    auth_as(await make_user(role=UserRole.USER, permissions=_perms(delete=True)))
    t1, t2 = str(m["t1"].id), str(m["t2"].id)
    assert (await _lote(client, [t1, t2]))["excluidos"] == [t1, t2]
    assert await _nomes(db) == ["TESTE-PADRAO-3"]


# ─────────────────────────────────────────── 1.001


@pytest.mark.parametrize("so_conferir", [False, True])
async def test_mil_e_uma_recusa_todas_sem_apagar(db, client, make_user, auth_as, so_conferir):
    eu = await _admin(make_user, auth_as)
    m = await _integracoes(db, eu)
    ids = [str(m["t1"].id)] + [str(uuid.uuid4()) for _ in range(LIMITE)]
    assert len(ids) == LIMITE + 1
    r = await _lote(client, ids, so_conferir=so_conferir)
    assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
    assert [x["id"] for x in r["recusados"]] == ids
    if so_conferir:
        assert r["detalhes"] == {}
    else:
        assert r["excluidos"] == []
    assert len(await _nomes(db)) == 3, "nenhuma saiu"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _apagadas(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "integrations", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def test_historico_de_cada_uma_como_a_lixeira_de_hoje(db, client, make_user):
    """Pelo login de verdade: o DELETE de hoje registra a integração que saiu (o gatilho da
    tabela); o lote registra cada uma que saiu, da pessoa; o "só conferir" não registra nada."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    m = await _integracoes(db, eu)
    t1, t2, t3 = (str(m[k].id) for k in ("t1", "t2", "t3"))

    assert (await client.delete(f"{BASE}/{t3}")).status_code == 204
    hoje = await _apagadas(db)
    assert [x.registro_id for x in hoje] == [t3]
    assert hoje[0].ator_id == eu.id

    total = await db.scalar(select(func.count()).select_from(HistoricoAlteracao))
    r = await client.post(LOTE, json={"ids": [t1, t2], "so_conferir": True})
    assert r.status_code == 200, r.text
    assert await db.scalar(select(func.count()).select_from(HistoricoAlteracao)) == total
    assert len(await _nomes(db)) == 2

    r = await client.post(LOTE, json={"ids": [t1, t2]})
    assert r.json()["excluidos"] == [t1, t2]
    apagadas = await _apagadas(db)
    assert sorted(x.registro_id for x in apagadas) == sorted([t1, t2, t3])
    assert {x.ator_id for x in apagadas} == {eu.id}
