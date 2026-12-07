"""M-572 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Vendas › Contas exclui as contas
MARCADAS de uma vez — POST /api/pricing/accounts/excluir-varios (contrato em
app/services/excluir_varios.py).

Cada conta passa pela MESMA exclusão do DELETE de hoje (`_excluir_uma_conta`):
- a mesma permissão (tabela_precos_contas:delete): quem só vê ou só edita Contas é recusado por
  inteiro e nada muda; quem exclui sem ser administrador exclui, como hoje (não é "só
  administrador");
- a mesma cerca de equipe: a conta de outra equipe é recusada como se não existisse (sem dizer o
  nome dela), a da equipe da pessoa sai;
- a tela manda 1 id por linha (na ML, o do Clássico): saem o Clássico, o Premium e os catálogos
  dos dois, como hoje;
- a conta que já saiu, o id que não existe e o id estragado são recusados com o motivo, sem parar
  as outras; cada conta sai inteira (o par) ou não sai: a que cai no meio volta inteira;
- a conta "em uso" (com Ads gravado) sai como hoje: a exclusão de hoje NÃO confere uso (nenhuma
  trava nova);
- até 1.000 de uma vez: 1.001 recusa todas sem mexer em nenhuma;
- o "só conferir" (a mesma URL): sem detalhe por conta, a rota recusa sem ler nem apagar nada;
- o Histórico registra cada conta como registra a exclusão de uma hoje (o gatilho da tabela),
  também a que passa depois de uma recusada.
Só contas criadas pelo próprio teste ("teste-…", banco de teste).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    PricingAccount,
    PricingAdsConta,
    PricingPlatform,
    Segment,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.routers import pricing as rota_pricing
from app.security.jwt import issue_session_token
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_SEM_CONFERENCIA,
)

pytestmark = pytest.mark.asyncio

URL = "/api/pricing/accounts/excluir-varios"
NAO_ENCONTRADA = "Conta não encontrada (já foi excluída?)."
EXCLUI = {
    "tabela_precos": {"view": True},
    "tabela_precos_contas": {"view": True, "edit": True, "delete": True},
}
SO_EDITA = {
    "tabela_precos": {"view": True},
    "tabela_precos_contas": {"view": True, "edit": True, "delete": False},
}
SO_VE = {"tabela_precos": {"view": True}, "tabela_precos_contas": {"view": True}}


@pytest.fixture
async def celular(db) -> Segment:
    """A raiz Celular com dois tipos (o que o POST /accounts precisa para criar a conta)."""
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    for n in range(2):
        db.add(Segment(name=f"cel-{n + 1}", slug=f"cel-{n + 1}", sort_order=n, parent_id=raiz.id))
    await db.commit()
    return raiz


async def _criar(client, nome: str, plataforma: str) -> dict:
    r = await client.post(
        "/api/pricing/accounts",
        json={"name": nome, "platform": plataforma, "department": "celular"},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _criar_ml_com_catalogo(client, nome: str = "teste-ml") -> dict:
    """A conta ML (Clássico + Premium) com o Catálogo ML ligado (as duas colunas de catálogo)."""
    ml = await _criar(client, nome, "mercadolivre")
    r = await client.post(f"/api/pricing/accounts/{ml['id']}/catalogo", json={"ativo": True})
    assert r.status_code == 200, r.text
    return ml


async def _contas(db) -> list[PricingAccount]:
    q = select(PricingAccount).execution_options(populate_existing=True)
    return list((await db.execute(q)).scalars().all())


async def _nomes_que_ficaram(db) -> list[tuple[str, str, str | None]]:
    """(nome, canal, tipo) de cada linha que ficou, em ordem."""
    return sorted((c.name, c.canal, c.listing_type or "") for c in await _contas(db))


async def _foto(db):
    """Tudo o que a exclusão mexe: nada pode mudar quando a rota recusa."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (PricingAccount, PricingAdsConta)
    }


# ─────────────────────────────────────────── excluir as marcadas


async def test_exclui_as_marcadas_como_o_delete_de_hoje(db, client, make_user, auth_as, celular):
    """A Shopee e a ML (pelo id do Clássico, o da linha): saem a Shopee, o Clássico, o Premium e
    os dois catálogos; a Amazon (não marcada) fica."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    b = await _criar(client, "teste-b", "amazon")
    ml = await _criar_ml_com_catalogo(client)
    assert len(await _contas(db)) == 6, "Shopee, Amazon, Clássico, Premium e os 2 catálogos"

    resp = await client.post(URL, json={"ids": [a["id"], ml["id"]]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"excluidos": [a["id"], ml["id"]], "recusados": [], "notas": []}
    assert await _nomes_que_ficaram(db) == [("teste-b", "kit", "")]
    lista = [c["id"] for c in (await client.get("/api/pricing/accounts")).json()]
    assert lista == [b["id"]]


async def test_quem_exclui_contas_sem_ser_administrador_exclui_como_hoje(
    db, client, make_user, auth_as, celular
):
    """A permissão de hoje é excluir Contas, não "só administrador"."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    ml = await _criar(client, "teste-ml", "mercadolivre")
    auth_as(await make_user(permissions=EXCLUI))

    resp = await client.post(URL, json={"ids": [a["id"], ml["id"]]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [a["id"], ml["id"]]
    assert await _contas(db) == []


@pytest.mark.parametrize("permissoes", [SO_EDITA, SO_VE, {}])
async def test_sem_a_permissao_de_excluir_e_recusado(
    db, client, make_user, auth_as, celular, permissoes
):
    """Quem só edita (ou só vê, ou nem isso) e não é administrador é recusado como no DELETE de
    hoje (403) e nenhuma conta muda."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    ml = await _criar_ml_com_catalogo(client)
    auth_as(await make_user(permissions=permissoes))
    antes = await _foto(db)

    resp = await client.post(URL, json={"ids": [a["id"], ml["id"]]})
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "forbidden"
    assert await _foto(db) == antes
    # O DELETE de hoje recusa do mesmo jeito.
    assert (await client.delete(f"/api/pricing/accounts/{a['id']}")).status_code == 403
    assert await _foto(db) == antes


# ─────────────────────────────────────────── as travas por conta


async def test_conta_de_outra_equipe_e_recusada_como_se_nao_existisse(
    db, client, make_user, auth_as, celular
):
    """A cerca de equipe de hoje, em CADA conta: o vendedor da Equipe 1 (com excluir Contas)
    marca a conta da equipe dele e (por um id forjado) a de outra equipe. A dele sai; a outra é
    recusada com "não encontrada", sem o nome, e fica — como no DELETE de uma, que dá 404."""
    dono = await make_user(role=UserRole.ADMIN)
    loja_1, loja_3 = (
        StoreInfo(user_id=dono.id, platform="shopee", account_name=f"teste-loja-{n}", sales_team=t)
        for n, t in ((1, 101), (3, 103))
    )
    db.add_all([loja_1, loja_3])
    await db.flush()

    def conta(nome: str, loja: StoreInfo) -> PricingAccount:
        return PricingAccount(
            user_id=dono.id,
            name=nome,
            platform=PricingPlatform.SHOPEE,
            segment_id=celular.id,
            commission=Decimal("0.14"),
            store_info_id=loja.id,
        )

    minha, outra = conta("teste-minha", loja_1), conta("teste-outra", loja_3)
    db.add_all([minha, outra])
    vendedor = User(
        open_id=f"email:eq-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"eq-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=EXCLUI,
        sales_teams=[101],
    )
    db.add(vendedor)
    await db.commit()
    auth_as(vendedor)
    visiveis = [c["id"] for c in (await client.get("/api/pricing/accounts")).json()]
    assert visiveis == [str(minha.id)], "a tela dele só tem a conta da equipe dele"

    resp = await client.post(URL, json={"ids": [str(outra.id), str(minha.id)]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [str(minha.id)]
    assert corpo["recusados"] == [
        {"id": str(outra.id), "nome": str(outra.id), "motivo": NAO_ENCONTRADA}
    ]
    assert await _nomes_que_ficaram(db) == [("teste-outra", "kit", "")]
    assert (await client.delete(f"/api/pricing/accounts/{outra.id}")).status_code == 404


async def test_conta_que_ja_saiu_e_recusada_e_as_outras_seguem(
    db, client, make_user, auth_as, celular
):
    """A conta excluída "em outra aba", um id que não existe e um id estragado são recusados com
    o motivo; a outra marcada sai."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    b = await _criar(client, "teste-b", "amazon")
    assert (await client.delete(f"/api/pricing/accounts/{b['id']}")).status_code == 204
    sumida = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [b["id"], a["id"], sumida, "abc"]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [a["id"]]
    assert corpo["recusados"] == [
        {"id": b["id"], "nome": b["id"], "motivo": NAO_ENCONTRADA},
        {"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA},
        {"id": "abc", "nome": "abc", "motivo": NAO_ENCONTRADA},
    ]
    assert await _contas(db) == []


async def test_conta_com_erro_no_meio_volta_inteira(
    db, client, make_user, auth_as, celular, monkeypatch
):
    """A ML que cai depois de começar a sair não fica pela metade (nem o Clássico, nem o Premium,
    nem os catálogos); a Shopee sai. A recusada tem o nome "ML teste-ml" para a tela."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    ml = await _criar_ml_com_catalogo(client)
    original = rota_pricing._excluir_uma_conta

    async def cai_na_ml(session, user, account_id):
        await original(session, user, account_id)
        await session.flush()  # o par e os catálogos já saíram na transação…
        if str(account_id) == ml["id"]:
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_pricing, "_excluir_uma_conta", cai_na_ml)
    resp = await client.post(URL, json={"ids": [ml["id"], a["id"]]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["excluidos"] == [a["id"]]
    assert resp.json()["recusados"] == [
        {"id": ml["id"], "nome": "ML teste-ml", "motivo": MOTIVO_FALHA}
    ]
    assert await _nomes_que_ficaram(db) == [
        ("teste-ml", "catalogo", "ml classico"),
        ("teste-ml", "catalogo", "ml premium"),
        ("teste-ml", "kit", "ml classico"),
        ("teste-ml", "kit", "ml premium"),
    ], "a ML continua inteira"


async def test_conta_em_uso_sai_como_hoje(db, client, make_user, auth_as, celular):
    """A exclusão de hoje não confere uso: a conta com Ads gravado sai do mesmo jeito que pelo
    DELETE de uma (o Ads dela sai junto, pela chave do banco). A M-572 não cria trava de uso."""
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    a = await _criar(client, "teste-a", "shopee")
    db.add(
        PricingAdsConta(
            pricing_account_id=uuid.UUID(a["id"]), ads_geral_ligada=True, pode_gastar_pct=5
        )
    )
    await db.commit()

    resp = await client.post(URL, json={"ids": [a["id"]]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"excluidos": [a["id"]], "recusados": [], "notas": []}
    assert (await _foto(db)) == {"PricingAccount": [], "PricingAdsConta": []}


async def test_mil_e_uma_contas_recusa_todas_sem_mexer(db, client, make_user, auth_as, celular):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    ids = [a["id"], *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    resp = await client.post(URL, json={"ids": ids})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


# ─────────────────────────────────────────── o "só conferir" nunca apaga nada


async def test_so_conferir_nao_apaga_nada(db, client, make_user, auth_as, celular):
    """A consulta "só conferir" usa a MESMA URL da exclusão. A aba Contas não tem detalhe por
    conta (a exclusão de hoje não confere uso; a janela diz sozinha o que sai): a rota recusa a
    consulta (a frase da peça) e nenhuma conta sai — nem com tudo "confirmado"."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await _criar(client, "teste-a", "shopee")
    ml = await _criar_ml_com_catalogo(client)
    ids = [a["id"], ml["id"]]
    antes = await _foto(db)

    resp = await client.post(
        URL,
        json={
            "ids": ids,
            "so_conferir": True,
            "confirmados": ids,
            "vistos": dict.fromkeys(ids, "sem uso"),
        },
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _foto(db) == antes
    assert len(await _contas(db)) == 5, "nenhuma saiu"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "pricing_accounts", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def test_historico_registra_cada_conta_como_a_exclusao_de_uma(db, client, make_user, celular):
    """O Histórico de cada conta do lote é o mesmo da exclusão de uma hoje: uma exclusão por linha
    que sai (na ML, o Clássico, o Premium e os catálogos), da pessoa (pelo login de verdade, não
    pelo `auth_as`)."""
    eu = await make_user(permissions=EXCLUI)
    _logar(client, eu)
    hoje = await _criar(client, "teste-hoje", "shopee")
    a = await _criar(client, "teste-a", "shopee")
    ml = await _criar(client, "teste-ml", "mercadolivre")
    linhas_ml = {str(c.id) for c in await _contas(db) if c.name == "teste-ml"}
    assert len(linhas_ml) == 2

    # Hoje (uma conta): a lixeira da linha.
    assert (await client.delete(f"/api/pricing/accounts/{hoje['id']}")).status_code == 204
    de_uma = await _exclusoes(db)
    assert [x.registro_id for x in de_uma] == [hoje["id"]]
    assert de_uma[0].ator_id == eu.id

    # As marcadas: a Shopee e a ML (as duas linhas do par).
    resp = await client.post(URL, json={"ids": [a["id"], ml["id"]]})
    assert resp.json()["excluidos"] == [a["id"], ml["id"]]
    novas = (await _exclusoes(db))[len(de_uma) :]
    assert sorted(x.registro_id for x in novas) == sorted([a["id"], *linhas_ml])
    assert {x.ator_id for x in novas} == {eu.id}
    assert {x.antes["name"] for x in novas} == {"teste-a", "teste-ml"}


async def test_recusada_no_comeco_nao_atrapalha_as_seguintes(db, client, make_user, celular):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): a 1ª marcada já tinha saído
    (recusada, rollback); as duas seguintes saem e o Histórico de cada uma é da pessoa."""
    eu = await make_user(permissions=EXCLUI)
    _logar(client, eu)
    a = await _criar(client, "teste-a", "shopee")
    b = await _criar(client, "teste-b", "amazon")
    sumida = str(uuid.uuid4())

    resp = await client.post(URL, json={"ids": [sumida, a["id"], b["id"]]})
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert corpo["excluidos"] == [a["id"], b["id"]]
    assert corpo["recusados"] == [{"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA}]
    novas = [x for x in await _exclusoes(db) if x.registro_id in (a["id"], b["id"])]
    assert sorted(x.registro_id for x in novas) == sorted([a["id"], b["id"]])
    assert {x.ator_id for x in novas} == {eu.id}
