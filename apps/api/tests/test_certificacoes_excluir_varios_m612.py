"""M-612 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Compras › Certificações exclui
as linhas MARCADAS de uma vez — POST /api/financeiro/suprimentos/excluir-varios (contrato em
app/services/excluir_varios.py). A lixeira de cada linha saiu da tela; o DELETE de hoje continua.

Cada marcada passa pela MESMA exclusão do DELETE de hoje (`_excluir_certificacao`), sem regra nova:
- a mesma permissão (Certificações › excluir, ou administrador): quem só vê ou só edita recebe
  403 "forbidden" e nada sai; quem tem "excluir" sem ser administrador exclui, como hoje;
- a ligada à Anatel ou ao Inmetro volta recusada (o 409 certificacao_automatica de hoje, com a
  frase) e não para as outras;
- os códigos ligados (financeiro_suprimento_skus, CASCADE) e o PDF (na própria linha) saem com
  ela; os produtos da Tabela de Preços que a tinham gravada ficam sem ela (SET NULL); o produto
  que passa a outro certificado pega a garantia dele (vigência + recálculo das vendas) — o mesmo
  resultado do DELETE, conferido lado a lado;
- a que não existe mais volta recusada ("Certificação não encontrada (já tinha saído).");
- até 1.000 de uma vez: 1.001 recusa todas sem apagar nenhuma; lista vazia não faz nada;
- o "só conferir" (a mesma URL): a tela não pede detalhe ao servidor, então a rota recusa;
- o Histórico registra cada uma como hoje registra a exclusão de uma (os gatilhos), da pessoa.

A tabela financeiro_suprimentos não é limpa entre os testes (conftest): cada teste usa códigos
de modelo próprios e apaga o que criou. Nenhuma certificação real é tocada.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, date, datetime, time

import fitz
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico.instalar import instalar
from app.models import (
    BlingOrder,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    Garantia,
    HistoricoAlteracao,
    PricingGarantiaPrazo,
    UserRole,
)
from app.models.pricing import PricingProduct
from app.models.segment import Segment
from app.routers import financeiro as rota
from app.security.jwt import issue_session_token
from app.services import garantia as svc
from app.services import garantia_resumo as resumo
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_NAO_ENCONTRADO,
    MOTIVO_SEM_CONFERENCIA,
)
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

BASE = "/api/financeiro/suprimentos"
URL = f"{BASE}/excluir-varios"
SUMIU = "Certificação não encontrada (já tinha saído)."
PELA_ANATEL = "Atualizada automaticamente pela Anatel: não pode ser excluída."
PELO_INMETRO = "Atualizada automaticamente pelo Inmetro: não pode ser excluída."


@pytest.fixture(autouse=True)
def _mapa_novo():
    resumo.limpar_cache()
    yield
    resumo.limpar_cache()


def _cod() -> str:
    """Código de modelo só deste teste (letra + número, como USM003)."""
    return f"T{uuid.uuid4().hex[:6].upper()}9"


def _sku() -> str:
    """Uma família só deste teste ("t3f9a1c")."""
    return f"t{uuid.uuid4().hex[:7]}"


@pytest_asyncio.fixture
async def certificados(db: AsyncSession):
    """Cria linhas da Certificações (TESTE-CERT) e apaga no fim as que sobraram."""
    criados: list[uuid.UUID] = []

    async def _novo(skus: list[str] | None = None, **campos) -> FinanceiroSuprimentos:
        campos.setdefault("produto", "TESTE-CERT")
        campos.setdefault("modelo", _cod())
        campos.setdefault("certificado", "")
        row = FinanceiroSuprimentos(**campos)
        db.add(row)
        await db.flush()
        for s in skus or []:
            db.add(FinanceiroSuprimentoSku(sku=s, suprimento_id=row.id))
        await db.commit()
        await db.refresh(row)
        criados.append(row.id)
        return row

    yield _novo
    await db.rollback()
    await db.execute(
        PricingProduct.__table__.update()
        .where(PricingProduct.__table__.c.certificacao_id.in_(criados))
        .values(certificacao_id=None)
    )
    await db.execute(delete(FinanceiroSuprimentos).where(FinanceiroSuprimentos.id.in_(criados)))
    await db.commit()


async def _segmento(db: AsyncSession) -> Segment:
    seg = (
        await db.execute(
            select(Segment).where(Segment.slug == "celular", Segment.parent_id.is_(None))
        )
    ).scalar_one_or_none()
    if seg is None:
        seg = Segment(name="Celular", slug="celular")
        db.add(seg)
        await db.commit()
    return seg


async def _produto(db, dono, sku, nome, *, cert=None, meses=None) -> PricingProduct:
    seg = await _segmento(db)
    p = PricingProduct(
        user_id=dono.id,
        sku=sku,
        name=nome,
        segment_id=seg.id,
        certificacao_id=cert.id if cert is not None else None,
        garantia_meses=meses,
    )
    db.add(p)
    await db.commit()
    return p


async def _venda(db, numero: str, sku: str, entrega: date) -> Garantia:
    compra = datetime(2026, 10, 1, 12, tzinfo=svc.SAO_PAULO)
    db.add(
        BlingOrder(
            numero=numero,
            numeroloja=f"MKT{numero}",
            loja="L1",
            data=compra,
            total=1000,
            situacao="15",
            item_index=0,
            item_codigo=f"{sku}.sp",
            item_descricao="Celular Uranyx",
            item_quantidade=1,
        )
    )
    g = Garantia(
        origem="robo",
        pedido_bling=numero,
        pedido_marketplace=f"MKT{numero}",
        loja="L1",
        nf_numero="9" + numero[-4:],
        cliente_nome="Cliente",
        cpf="52998224725",
        itens=[
            {"sku": f"{sku}.sp", "descricao": "Celular Uranyx", "quantidade": 1, "uranyx": True}
        ],
    )
    svc.aplicar_entrega(g, svc.Entrega(datetime.combine(entrega, time(12), UTC), "shopee"))
    db.add(g)
    await db.commit()
    return g


async def _vigencias(db, produto: PricingProduct) -> list[tuple]:
    rows = (
        await db.execute(
            select(
                PricingGarantiaPrazo.meses,
                PricingGarantiaPrazo.meses_anterior,
                PricingGarantiaPrazo.user_id,
            )
            .where(PricingGarantiaPrazo.pricing_product_id == produto.id)
            .order_by(PricingGarantiaPrazo.id)
        )
    ).all()
    return [tuple(r) for r in rows]


def _pdf() -> bytes:
    with fitz.open() as documento:
        documento.new_page().insert_text((40, 40), "TESTE-CERT")
        return documento.tobytes()


async def _existem(db: AsyncSession, *certs: FinanceiroSuprimentos) -> set[uuid.UUID]:
    stmt = (
        select(FinanceiroSuprimentos.id)
        .where(FinanceiroSuprimentos.id.in_([c.id for c in certs]))
        .execution_options(populate_existing=True)
    )
    return set((await db.execute(stmt)).scalars().all())


async def _skus_ligados(db: AsyncSession, *skus: str) -> set[str]:
    stmt = select(FinanceiroSuprimentoSku.sku).where(FinanceiroSuprimentoSku.sku.in_(skus))
    return set((await db.execute(stmt)).scalars().all())


# ─────────────────────────────────────────── a mesma exclusão do DELETE


@pytest.mark.parametrize("como", ["delete", "lote"])
async def test_exclui_a_manual_com_codigos_pdf_garantia_e_tabela_como_o_delete(
    como, client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    """O mesmo cenário excluído pelo DELETE de hoje (uma por vez) e pelo lote: o resultado é o
    mesmo. E (manual, com código ligado e PDF) e F (manual, gravada num produto) saem; o código
    da E sai junto; o PDF some; o produto Q fica sem certificado (SET NULL); o produto T, que
    estava na E pela coluna SKU, volta para a A (gravada nele) e pega a garantia dela, com a
    vigência da pessoa e a venda recalculada. Quem não foi marcado fica como estava."""
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    s_e, s_q, s_fica = _sku(), _sku(), _sku()
    a = await certificados(garantia_meses=12)
    e = await certificados(skus=[s_e])
    f = await certificados()
    fica = await certificados(skus=[s_fica], garantia_meses=24)
    t = await _produto(db, admin, s_e, "uranyx T", cert=a, meses=2)
    q = await _produto(db, admin, s_q, "uranyx Q", cert=f, meses=6)
    venda = await _venda(db, "612001", s_e, date(2026, 10, 5))
    r = await client.post(
        f"{BASE}/{e.id}/pdf", files={"file": ("TESTE-CERT.pdf", _pdf(), "application/pdf")}
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"{BASE}/{e.id}/pdf")).status_code == 200

    if como == "delete":
        for c in (e, f):
            r = await client.delete(f"{BASE}/{c.id}")
            assert r.status_code == 204, r.text
    else:
        r = await client.post(URL, json={"ids": [str(e.id), str(f.id)]})
        assert r.status_code == 200, r.text
        assert r.json() == {"excluidos": [str(e.id), str(f.id)], "recusados": [], "notas": []}

    assert await _existem(db, a, e, f, fica) == {a.id, fica.id}, "só as marcadas saem"
    assert await _skus_ligados(db, s_e, s_fica) == {s_fica}, "o código ligado sai junto (CASCADE)"
    assert (await client.get(f"{BASE}/{e.id}/pdf")).status_code == 404, "o PDF some"
    lista = {x["id"] for x in (await client.get(BASE)).json()}
    assert str(e.id) not in lista and str(f.id) not in lista
    assert {str(a.id), str(fica.id)} <= lista
    await db.refresh(q)
    await db.refresh(t)
    assert q.certificacao_id is None, "Tabela de Preços: o produto fica sem o certificado"
    assert q.garantia_meses == 6, "sem certificado novo, fica com o prazo que tem"
    assert (t.certificacao_id, t.garantia_meses) == (a.id, 12), "volta para a A e pega a dela"
    assert await _vigencias(db, t) == [(12, 2, admin.id)]
    assert await _vigencias(db, q) == []
    await db.refresh(venda)
    assert (venda.prazo_meses, venda.fim_garantia) == (12, date(2027, 10, 5))


# ─────────────────────────────────────────── a ligada à Anatel/Inmetro: recusa por item


async def test_ligada_a_anatel_ou_inmetro_e_recusada_e_as_outras_seguem(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    auth_as(await make_user(role=UserRole.ADMIN))
    s_ana = _sku()
    ana = await certificados(
        produto="smartphone 4G",
        modelo="TUSM612",
        certificado="anatel",
        anatel_numero=f"TESTE-{uuid.uuid4().hex[:10]}",
        skus=[s_ana],
    )
    inm = await certificados(
        produto="airfryer",
        modelo="TUAF612",
        certificado="inmetro",
        inmetro_chave=f"TESTE-{uuid.uuid4().hex[:10]}",
    )
    m1 = await certificados()
    m2 = await certificados()

    r = await client.post(URL, json={"ids": [str(ana.id), str(m1.id), str(inm.id), str(m2.id)]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "excluidos": [str(m1.id), str(m2.id)],
        "recusados": [
            {"id": str(ana.id), "nome": "smartphone 4G (TUSM612)", "motivo": PELA_ANATEL},
            {"id": str(inm.id), "nome": "airfryer (TUAF612)", "motivo": PELO_INMETRO},
        ],
        "notas": [],
    }
    assert await _existem(db, ana, inm, m1, m2) == {ana.id, inm.id}, "as ligadas continuam"
    assert await _skus_ligados(db, s_ana) == {s_ana}, "e com os códigos delas"
    # O DELETE de hoje continua com a resposta de hoje.
    for c in (ana, inm):
        r = await client.delete(f"{BASE}/{c.id}")
        assert (r.status_code, r.json()) == (409, {"detail": {"code": "certificacao_automatica"}})
    assert await _existem(db, ana, inm) == {ana.id, inm.id}


# ─────────────────────────────────────────── a que já saiu / não é id


async def test_a_que_ja_saiu_e_recusada_e_as_outras_seguem(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await certificados()
    b = await certificados(produto="TESTE-CERT-2", modelo="TM612")
    c = await certificados()
    # Outra pessoa já excluiu a A (o DELETE de hoje).
    assert (await client.delete(f"{BASE}/{a.id}")).status_code == 204
    nunca = str(uuid.uuid4())

    r = await client.post(URL, json={"ids": [str(a.id), "nao-e-id", nunca, str(b.id), str(c.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(b.id), str(c.id)]
    assert r.json()["recusados"] == [
        {"id": str(a.id), "nome": str(a.id), "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": MOTIVO_NAO_ENCONTRADO},
        {"id": nunca, "nome": nunca, "motivo": SUMIU},
    ]
    assert await _existem(db, a, b, c) == set()
    # O DELETE de hoje continua com o código de hoje.
    r = await client.delete(f"{BASE}/{b.id}")
    assert (r.status_code, r.json()) == (404, {"detail": {"code": "suprimentos_not_found"}})


async def test_linha_com_erro_no_meio_volta_inteira(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados, monkeypatch
):
    """A B sai e então quebra (erro inesperado): ela volta inteira (rollback, com o código
    ligado) e sai com a frase simples e o nome "Produto (Modelo)"; A e C saem."""
    auth_as(await make_user(role=UserRole.ADMIN))
    s_b = _sku()
    a = await certificados()
    b = await certificados(produto="TESTE-CERT-B", modelo="TB612", skus=[s_b])
    c = await certificados()
    original = rota._excluir_certificacao

    async def quebra_na_b(session, row_id, user):
        await original(session, row_id, user)
        if row_id == b.id:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota, "_excluir_certificacao", quebra_na_b)
    r = await client.post(URL, json={"ids": [str(a.id), str(b.id), str(c.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(a.id), str(c.id)]
    assert r.json()["recusados"] == [
        {"id": str(b.id), "nome": "TESTE-CERT-B (TB612)", "motivo": MOTIVO_FALHA}
    ]
    assert await _existem(db, a, b, c) == {b.id}
    assert await _skus_ligados(db, s_b) == {s_b}


# ─────────────────────────────────────────── permissão


async def test_sem_a_permissao_de_excluir_nada_sai(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    """A mesma permissão do DELETE de hoje: Certificações › excluir. Quem só vê ou vê e edita é
    recusado (403) e nada sai; quem tem excluir (sem ser administrador) exclui, como hoje."""
    a = await certificados()
    b = await certificados()
    for perm in ({"view": True}, {"view": True, "edit": True}):
        auth_as(await make_user(permissions={"financeiro_suprimentos": perm}))
        assert (await client.get(BASE)).status_code == 200, "vê a lista"
        r = await client.post(URL, json={"ids": [str(a.id), str(b.id)]})
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "forbidden"
        assert r.json()["detail"]["action"] == "delete"
        r = await client.delete(f"{BASE}/{a.id}")
        assert r.status_code == 403, "o DELETE de hoje recusa do mesmo jeito"
        assert await _existem(db, a, b) == {a.id, b.id}

    auth_as(await make_user(permissions={"financeiro_suprimentos": {"view": True, "delete": True}}))
    r = await client.post(URL, json={"ids": [str(a.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(a.id)]
    assert await _existem(db, a, b) == {b.id}


# ─────────────────────────────────────────── limite, lista vazia, só conferir


async def test_mil_e_uma_recusa_todas_sem_apagar(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await certificados()
    ids = [str(a.id), *(str(uuid.uuid4()) for _ in range(LIMITE))]

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _existem(db, a) == {a.id}

    # Mil cabem: a primeira sai, as que não existem voltam recusadas.
    r = await client.post(URL, json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [str(a.id)]
    assert len(r.json()["recusados"]) == LIMITE - 1
    assert {x["motivo"] for x in r.json()["recusados"]} == {SUMIU}
    assert await _existem(db, a) == set()


async def test_lista_vazia_nao_faz_nada(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await certificados()
    for corpo in ({}, {"ids": []}, {"ids": ["", "  "]}):
        r = await client.post(URL, json=corpo)
        assert r.status_code == 200, r.text
        assert r.json() == {"excluidos": [], "recusados": [], "notas": []}
    assert await _existem(db, a) == {a.id}


async def test_so_conferir_nao_apaga(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, certificados
):
    """A janela usa o que a tela já tem (ligada a N produtos / será recusada): o "só conferir" é
    recusado sem apagar nada."""
    auth_as(await make_user(role=UserRole.ADMIN))
    a = await certificados()
    r = await client.post(URL, json={"ids": [str(a.id)], "so_conferir": True})
    assert (r.status_code, r.json()) == (400, {"detail": MOTIVO_SEM_CONFERENCIA})
    assert await _existem(db, a) == {a.id}


async def test_nome_da_certificacao():
    """O nome nos recusados: "Produto (Modelo)"; sem Modelo, só o Produto; sem Produto,
    "(sem nome)" (o mesmo da tela)."""
    nome = rota.nome_certificacao
    assert nome(FinanceiroSuprimentos(produto=" smartphone 4G ", modelo="USM001")) == (
        "smartphone 4G (USM001)"
    )
    assert nome(FinanceiroSuprimentos(produto="cooktop", modelo="  ")) == "cooktop"
    assert nome(FinanceiroSuprimentos(produto="  ", modelo=None)) == "(sem nome)"
    assert nome(FinanceiroSuprimentos(modelo="S41")) == "(sem nome) (S41)"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client: AsyncClient, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db: AsyncSession, depois_de: int) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.operacao == "D", HistoricoAlteracao.id > depois_de)
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def _ultimo_id(db: AsyncSession) -> int:
    q = select(func.coalesce(func.max(HistoricoAlteracao.id), 0))
    return (await db.execute(q)).scalar_one()


async def test_historico_registra_cada_uma_como_a_exclusao_de_uma(
    client: AsyncClient, db: AsyncSession, make_user, certificados
):
    """Hoje a exclusão de uma certificação deixa no Histórico o que os gatilhos registram (a
    linha e cada código ligado, da pessoa). No lote, o MESMO registro por certificação (pelo
    login de verdade), também a que passa depois de uma recusada. Nada a mais."""
    await db.commit()
    _, faltando = await instalar(_db.engine, TEST_SCHEMA)
    assert "financeiro_suprimento_skus" not in faltando
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    uma = await certificados(skus=[_sku()])
    ana = await certificados(anatel_numero=f"TESTE-{uuid.uuid4().hex[:10]}", skus=[_sku()])
    b = await certificados(skus=[_sku()])
    c = await certificados(skus=[_sku()])

    # Hoje (uma): o DELETE.
    marco = await _ultimo_id(db)
    assert (await client.delete(f"{BASE}/{uma.id}")).status_code == 204
    de_uma = await _exclusoes(db, marco)
    por_uma = Counter(x.tabela for x in de_uma)
    assert por_uma["financeiro_suprimento_skus"] == 1, "o código ligado aparece no Histórico"
    assert {x.ator_id for x in de_uma} == {eu.id}

    # As marcadas: a ligada é recusada (rollback, nada no Histórico); as duas seguintes passam.
    marco = await _ultimo_id(db)
    r = await client.post(URL, json={"ids": [str(ana.id), str(b.id), str(c.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(b.id), str(c.id)]
    assert [x["id"] for x in r.json()["recusados"]] == [str(ana.id)]
    novas = await _exclusoes(db, marco)
    assert Counter(x.tabela for x in novas) == Counter({k: 2 * v for k, v in por_uma.items()}), (
        "o mesmo registro da exclusão de uma, uma vez por certificação"
    )
    assert {x.ator_id for x in novas} == {eu.id}
