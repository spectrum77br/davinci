"""M-568 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Contas arquiva,
desarquiva e exclui as contas MARCADAS de uma vez — POST /api/pricing/store-info/arquivar-varios,
/desarquivar-varios e /excluir-varios (contrato em app/services/excluir_varios.py).

Cada conta passa pela MESMA função do /archive, do /unarchive e do DELETE de hoje:
- só administrador (quem não é: 403 "admin_only" e nada muda, nem com as permissões antigas);
- os mesmos efeitos: a integração vinculada arquiva/desarquiva junto; excluir solta a conta de
  Vendas como hoje (o vínculo vira vazio);
- a recusa por conta: a que não existe mais ("Conta não encontrada") não para as outras; a conta
  com erro no meio volta inteira (nada dela fica gravado) e as outras seguem;
- até 1.000 de uma vez: 1.001 recusa todas sem mexer em nenhuma;
- o "só conferir" (a mesma URL, `so_conferir`): a tela não tem detalhe por conta, então a rota recusa
  sem ler nem gravar nada (nunca arquiva, desarquiva ou exclui ao abrir a janela);
- o Histórico registra cada conta como hoje registra a ação de uma (o gatilho da tabela), também a
  que passa depois de uma recusada (a pessoa é relida depois de cada rollback).
Só contas criadas pelo próprio teste (banco de teste).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.deps.auth import require_admin
from app.main import app
from app.models import (
    HistoricoAlteracao,
    Integration,
    IntegrationPlatform,
    PricingAccount,
    PricingPlatform,
    Segment,
    StoreInfo,
    UserRole,
)
from app.routers import pricing as rota_pricing
from app.security.jwt import issue_session_token
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_SEM_CONFERENCIA,
)

BASE = "/api/pricing/store-info"
NAO_ENCONTRADA = "Conta não encontrada (já foi excluída?)."
PERMISSOES_ANTIGAS = {
    nome: {"view": True, "edit": True, "delete": True}
    for nome in ("lojas_info", "empresa", "cadastro", "tabela_precos_contas")
}


async def _contas(db, dono, *, arquivadas: bool = False) -> dict[str, StoreInfo]:
    """TESTE-A (com integração vinculada e conta de Vendas) e TESTE-B (sem integração)."""
    agora = datetime.now(UTC) if arquivadas else None
    seg = Segment(name="Celular", slug=f"celular-{uuid.uuid4().hex[:6]}")
    integ = Integration(
        user_id=dono.id, platform=IntegrationPlatform.SHOPEE, name="TESTE-A",
        credentials=b"x", archived_at=agora,
    )
    db.add_all([seg, integ])
    await db.flush()
    a = StoreInfo(
        user_id=dono.id, platform="shopee", account_name="TESTE-A",
        integration_id=integ.id, archived_at=agora,
    )
    b = StoreInfo(user_id=dono.id, platform="amazon", account_name="TESTE-B", archived_at=agora)
    db.add_all([a, b])
    await db.flush()
    db.add(PricingAccount(
        user_id=dono.id, name="TESTE-A", platform=PricingPlatform.SHOPEE,
        segment_id=seg.id, store_info_id=a.id,
    ))
    await db.commit()
    return {"a": a, "b": b, "integ": integ}


async def _relidas(db, *ids):
    linhas = (
        await db.execute(
            select(StoreInfo).where(StoreInfo.id.in_(ids)).execution_options(populate_existing=True)
        )
    ).scalars().all()
    return {str(x.id): x for x in linhas}


async def _foto(db):
    """Tudo o que as três ações mexem: nada pode mudar quando a rota recusa."""
    return {
        m.__name__: (await db.execute(
            select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
        )).all()
        for m in (StoreInfo, Integration, PricingAccount)
    }


async def _admin(make_user, auth_as):
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade
    return eu


# ─────────────────────────────────────────── arquivar, desarquivar, excluir


@pytest.mark.asyncio
async def test_arquivar_as_marcadas_como_o_archive_de_hoje(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu)
    a, b = str(c["a"].id), str(c["b"].id)

    r = await client.post(f"{BASE}/arquivar-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"arquivados": [a, b], "recusados": [], "notas": []}

    contas = await _relidas(db, c["a"].id, c["b"].id)
    assert contas[a].archived_at is not None and contas[b].archived_at is not None
    integ = await db.get(Integration, c["integ"].id, populate_existing=True)
    assert integ.archived_at is not None, "a integração vinculada arquiva junto, como hoje"
    # Saem da lista e vão para Arquivadas.
    ativas = {x["id"] for x in (await client.get(BASE)).json()}
    arquivadas = {x["id"] for x in (await client.get(f"{BASE}?archived=true")).json()}
    assert not {a, b} & ativas
    assert {a, b} <= arquivadas


@pytest.mark.asyncio
async def test_desarquivar_as_marcadas_como_o_unarchive_de_hoje(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu, arquivadas=True)
    a, b = str(c["a"].id), str(c["b"].id)

    r = await client.post(f"{BASE}/desarquivar-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"desarquivados": [a, b], "recusados": [], "notas": []}

    contas = await _relidas(db, c["a"].id, c["b"].id)
    assert contas[a].archived_at is None and contas[b].archived_at is None
    integ = await db.get(Integration, c["integ"].id, populate_existing=True)
    assert integ.archived_at is None, "a integração vinculada volta junto, como hoje"


@pytest.mark.asyncio
async def test_excluir_as_marcadas_como_o_delete_de_hoje(db, client, make_user, auth_as):
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu, arquivadas=True)
    a, b = str(c["a"].id), str(c["b"].id)

    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a], "recusados": [], "notas": []}

    assert set(await _relidas(db, c["a"].id, c["b"].id)) == {b}, "só a marcada sai"
    # Como o DELETE de hoje: a conta de Vendas fica, sem o vínculo.
    conta_vendas = (
        await db.execute(
            select(PricingAccount).where(PricingAccount.name == "TESTE-A")
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert conta_vendas.store_info_id is None

    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [b]})
    assert r.json()["excluidos"] == [b]
    assert await _relidas(db, c["a"].id, c["b"].id) == {}, "não sobra conta de teste"


# ─────────────────────────────────────────── as travas por conta


@pytest.mark.asyncio
async def test_conta_que_ja_saiu_e_recusada_e_as_outras_seguem(db, client, make_user, auth_as):
    """(g) TESTE-B excluída em outra aba: TESTE-A arquiva; TESTE-B recusada com o motivo. O id
    estragado e o desconhecido também são recusados, sem parar o lote."""
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu)
    a, b = str(c["a"].id), str(c["b"].id)
    assert (await client.delete(f"{BASE}/{b}")).status_code == 204  # a "outra aba"
    sumida = str(uuid.uuid4())

    r = await client.post(f"{BASE}/arquivar-varios", json={"ids": [b, a, sumida, "abc"]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["arquivados"] == [a]
    assert corpo["recusados"] == [
        {"id": b, "nome": b, "motivo": NAO_ENCONTRADA},
        {"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA},
        {"id": "abc", "nome": "abc", "motivo": NAO_ENCONTRADA},
    ]
    assert (await _relidas(db, c["a"].id))[a].archived_at is not None

    # Desarquivar e excluir recusam do mesmo jeito.
    for acao in ("desarquivar-varios", "excluir-varios"):
        r = await client.post(f"{BASE}/{acao}", json={"ids": [b]})
        assert r.json()["recusados"] == [{"id": b, "nome": b, "motivo": NAO_ENCONTRADA}], acao


@pytest.mark.asyncio
async def test_conta_com_erro_no_meio_volta_inteira(db, client, make_user, auth_as, monkeypatch):
    """A conta que falha depois de começar a arquivar não fica pela metade (nem ela nem a
    integração); a outra arquiva. A recusada tem o nome para a tela."""
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu)
    a, b = str(c["a"].id), str(c["b"].id)
    original = rota_pricing._resolve_linked_integration

    async def falha_na_a(session, user, row):
        integ = await original(session, user, row)
        if str(row.id) == a:
            integ.archived_at = datetime.now(UTC)  # já mexeu na integração…
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit
        return integ

    monkeypatch.setattr(rota_pricing, "_resolve_linked_integration", falha_na_a)
    r = await client.post(f"{BASE}/arquivar-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json()["arquivados"] == [b]
    assert r.json()["recusados"] == [{"id": a, "nome": "shopee · TESTE-A", "motivo": MOTIVO_FALHA}]

    contas = await _relidas(db, c["a"].id, c["b"].id)
    assert contas[a].archived_at is None, "a recusada não arquivou"
    assert contas[b].archived_at is not None
    integ = await db.get(Integration, c["integ"].id, populate_existing=True)
    assert integ.archived_at is None, "nem a integração dela"


@pytest.mark.asyncio
@pytest.mark.parametrize("acao", ["arquivar-varios", "desarquivar-varios", "excluir-varios"])
@pytest.mark.parametrize("permissoes_antigas", [False, True])
async def test_quem_nao_e_administrador_e_recusado(
    db, client, make_user, auth_as, acao, permissoes_antigas
):
    dono = await make_user(role=UserRole.ADMIN)
    c = await _contas(db, dono, arquivadas=acao == "desarquivar-varios")
    vendedor = await make_user(
        permissions=PERMISSOES_ANTIGAS if permissoes_antigas else {"lojas_info": {"view": True}}
    )
    auth_as(vendedor)
    assert require_admin not in app.dependency_overrides
    antes = await _foto(db)

    r = await client.post(f"{BASE}/{acao}", json={"ids": [str(c["a"].id), str(c["b"].id)]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "admin_only"
    assert await _foto(db) == antes


@pytest.mark.asyncio
@pytest.mark.parametrize("acao", ["arquivar-varios", "desarquivar-varios", "excluir-varios"])
async def test_mil_e_uma_contas_recusa_todas_sem_mexer(db, client, make_user, auth_as, acao):
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu, arquivadas=acao == "desarquivar-varios")
    ids = [str(c["a"].id), *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    r = await client.post(f"{BASE}/{acao}", json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    chave = {"arquivar-varios": "arquivados", "desarquivar-varios": "desarquivados"}.get(
        acao, "excluidos"
    )
    assert corpo[chave] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


# ─────────────────────────────────────────── o "só conferir" nunca mexe em nada


@pytest.mark.asyncio
@pytest.mark.parametrize("acao", ["arquivar-varios", "desarquivar-varios", "excluir-varios"])
async def test_so_conferir_nao_arquiva_nao_desarquiva_nao_exclui(
    db, client, make_user, auth_as, acao
):
    """A consulta "só conferir" usa a MESMA URL da ação. A tela de Contas não tem detalhe por
    conta: a rota recusa a consulta (a frase da peça) e nenhuma conta muda — nem a ativa, nem a
    arquivada, nem a integração vinculada, nem a conta de Vendas."""
    eu = await _admin(make_user, auth_as)
    c = await _contas(db, eu, arquivadas=acao == "desarquivar-varios")
    ids = [str(c["a"].id), str(c["b"].id)]
    antes = await _foto(db)

    r = await client.post(
        f"{BASE}/{acao}", json={"ids": ids, "so_conferir": True, "confirmados": ids}
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _foto(db) == antes
    assert set(await _relidas(db, c["a"].id, c["b"].id)) == set(ids), "nenhuma saiu"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _alteracoes(db, operacao: str) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "store_info", HistoricoAlteracao.operacao == operacao)
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_historico_registra_cada_conta_como_a_acao_de_uma(db, client, make_user):
    """O Histórico de cada conta do lote é o mesmo da ação de uma conta de hoje: uma alteração
    por conta, da pessoa (pelo login de verdade, não pelo `auth_as`)."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    c = await _contas(db, eu)
    a, b = str(c["a"].id), str(c["b"].id)

    # Hoje (uma conta): arquivar TESTE-A e desarquivar.
    assert (await client.post(f"{BASE}/{a}/archive")).status_code == 200
    assert (await client.post(f"{BASE}/{a}/unarchive")).status_code == 200
    de_uma = len(await _alteracoes(db, "U"))
    assert de_uma == 2

    # As marcadas: as duas.
    r = await client.post(f"{BASE}/arquivar-varios", json={"ids": [a, b]})
    assert r.json()["arquivados"] == [a, b]
    novas = (await _alteracoes(db, "U"))[de_uma:]
    assert sorted(x.registro_id for x in novas) == sorted([a, b])
    assert all(x.depois["archived_at"] for x in novas)
    assert {x.ator_id for x in novas} == {eu.id}

    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b]})
    assert r.json()["excluidos"] == [a, b]
    assert sorted(x.registro_id for x in await _alteracoes(db, "D")) == sorted([a, b])


@pytest.mark.asyncio
@pytest.mark.parametrize("acao", ["arquivar-varios", "excluir-varios"])
async def test_recusada_no_comeco_nao_atrapalha_as_seguintes(db, client, make_user, acao):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): a 1ª marcada já tinha
    saído (recusada, rollback); as duas seguintes passam e o Histórico de cada uma é da pessoa."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    c = await _contas(db, eu)
    a, b = str(c["a"].id), str(c["b"].id)
    sumida = str(uuid.uuid4())
    operacao = "U" if acao == "arquivar-varios" else "D"
    antes = len(await _alteracoes(db, operacao))

    r = await client.post(f"{BASE}/{acao}", json={"ids": [sumida, a, b]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    chave = "arquivados" if acao == "arquivar-varios" else "excluidos"
    assert corpo[chave] == [a, b]
    assert corpo["recusados"] == [{"id": sumida, "nome": sumida, "motivo": NAO_ENCONTRADA}]

    novas = [x for x in (await _alteracoes(db, operacao))[antes:] if x.registro_id in (a, b)]
    assert sorted(x.registro_id for x in novas) == sorted([a, b])
    assert {x.ator_id for x in novas} == {eu.id}
