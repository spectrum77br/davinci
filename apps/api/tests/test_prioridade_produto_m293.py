# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""M-293 (02/12/2026): o robô da prioridade lê a prioridade DO PRODUTO (Estoque).

Pedido do dono: "deve enviar primeiro o produto da tag prioridade", "toda vez que for acionado essa
prioridade, o sistema vai em pedido e troca o produto pela tag que deseja priorizar". Cobre:
- o mapa (`_mapa_prioridades`, mesmo nome e assinatura): lê `produto_regras.prioridade_estoque` pelo
  número sem a tag, só as preenchidas e sem kit; a coluna antiga da Tabela de Preços não vale nem
  de reserva (desmarcado = sem prioridade);
- o EXEMPLO do pedido, de ponta a ponta com o mapa de verdade: dg054.ci vira dg054.sp (tem 155);
  dg053.ci fica (.sp tem 0); dg010.pi fica e, marcado .sp no dg010 (tem 16), vira dg010.sp na rodada
  seguinte; desmarcou, para de trocar e o já trocado fica;
- .us e .cd nunca: item e kit nesses lotes não são trocados por ela (o .ci do mesmo pedido é);
- kit inteiro, pelo número da 1ª peça;
- as sugestões de troca do Atendimento: o mesmo mapa; o original .us não fica no nível 0;
- o PATCH da Tabela de Preços com prioridade_estoque: 400 para todos, com o texto, nada gravado
  (nem o outro campo do mesmo PATCH); outro campo grava e a coluna antiga fica parada; o produto
  novo não a grava;
- o ERP: a lista "priorities" de reference.sql lida no banco de teste — chaves de sempre, o
  map_from_rows igual ao mapa do robô e o sync_rules sem mudança nenhuma na troca de fonte.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.erp_local import reference as erp_reference
from app.erp_local import stock_priority as erp_prioridade
from app.erp_local.core import LocalERP
from app.models import (
    BlingOrder,
    MargemAudit,
    PricingProduct,
    ProdutoRegra,
    Segment,
    User,
    UserRole,
    UserStatus,
)
from app.services import nf_emissao_gerar
from app.services import prioridade_estoque as prio
from app.services import produto_prioridade as pprio
from app.services.atendimento import troca_sugestoes as ts
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

MSG_PATCH = "A prioridade agora é escolhida no Estoque, dentro do produto. Nada foi gravado."

# Saldo virtual de mentira do Bling (o EXEMPLO de 02/12: dg054.sp 155, dg053.sp 0, dg010.sp 16).
SALDOS = {
    "dg054.ci": 117,
    "dg054.sp": 155,
    "dg053.ci": 30,
    "dg053.sp": 0,
    "dg010.pi": 26,
    "dg010.sp": 16,
    "dg052.ci": 20,
    "dg052.sp": 40,
    "dg054.us": 3,
    "dg054.cd": 50,
    "a001.ci": 90,
    "a001.sp": 90,
    "a001.us": 5,
    "dg054.ci+a001.ci": 90,
    "dg054.sp+a001.sp": 90,
    "dg054.us+a001.us": 3,
    "a001.ci+dg054.ci": 90,
    "a001.sp+dg054.sp": 90,
}
IDS = {sku: 1000 + i for i, sku in enumerate(SALDOS)}


class FakeBling:
    """O Bling de mentira: produtos com saldo e os pedidos que o teste põe."""

    def __init__(self) -> None:
        self.pedidos: dict[int, list[tuple[str, int]]] = {}
        self.puts: list[tuple[int, dict]] = []
        self.movs: list[tuple[str, int, int]] = []

    async def find_active_product_by_sku(self, sku, estrito=False):
        low = sku.strip().lower()
        if low not in IDS:
            return None
        return {"id": IDS[low], "sku": sku, "name": f"Produto {sku}", "stock": SALDOS[low]}

    async def get_order(self, bling_id):
        itens = self.pedidos[int(bling_id)]
        return {
            "id": bling_id,
            "numero": str(bling_id),
            "situacao": {"id": 6},
            "contato": {"id": 1},
            "loja": {"id": 2},
            "observacoes": "",
            "itens": [
                {
                    "id": 70 + i,
                    "codigo": c,
                    "quantidade": q,
                    "valor": 100.0,
                    "produto": {"id": IDS[c.lower()]},
                }
                for i, (c, q) in enumerate(itens)
            ],
        }

    async def update_order(self, bling_id, body):
        self.puts.append((int(bling_id), body))
        self.pedidos[int(bling_id)] = [(i["codigo"], i["quantidade"]) for i in body["itens"]]
        return body

    async def update_stock_by_id(self, pid, qty, *, operation, observacao=None, **kw):
        self.movs.append((operation, pid, qty))
        return {"id": 1}


@pytest_asyncio.fixture
async def bling(monkeypatch) -> FakeBling:
    client = FakeBling()

    async def _client(session):
        return client

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _client)
    return client


async def _pedido(db: AsyncSession, bling: FakeBling, numero: str, itens: list[tuple[str, int]]):
    for i, (codigo, qtd) in enumerate(itens):
        db.add(
            BlingOrder(
                numero=numero,
                bling_id=int(numero),
                loja="5001",
                item_index=i,
                item_codigo=codigo,
                item_quantidade=qtd,
                situacao="6",
                data=datetime.now(UTC),
            )
        )
    await db.commit()
    bling.pedidos[int(numero)] = list(itens)


async def _itens(db: AsyncSession, numero: str) -> list[str]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(BlingOrder.item_codigo)
                .where(BlingOrder.numero == numero)
                .order_by(BlingOrder.item_index)
            )
        ).scalars()
    )


async def _marcar(db: AsyncSession, base: str, tag: str | None) -> None:
    """A prioridade no produto (o que o PUT do Estoque grava): cria o registro ou troca."""
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    if regra is None:
        db.add(ProdutoRegra(sku_base=base, prioridade_estoque=tag))
    else:
        regra.prioridade_estoque = tag
    await db.commit()


async def _segmento(db: AsyncSession) -> Segment:
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="Cel + Fone", slug="cel-fone", parent_id=raiz.id, sort_order=1)
    db.add(folha)
    await db.commit()
    return folha


async def _linha_da_tabela(db: AsyncSession, dono: User, sku: str, prioridade: str | None):
    folha = await _segmento(db)
    linha = PricingProduct(
        user_id=dono.id,
        sku=sku,
        name="uranyx A17 pro max 12.128",
        segment_id=folha.id,
        prioridade_estoque=prioridade,
    )
    db.add(linha)
    await db.commit()
    await db.refresh(linha)
    return linha


# ================================================================ o mapa


async def test_o_mapa_le_a_prioridade_do_produto_e_nao_a_da_tabela(db: AsyncSession, make_user):
    dono = await make_user()
    # A Tabela de Preços diz .ci no dg054 e .sp no dg099: não vale mais, nem de reserva.
    await _linha_da_tabela(db, dono, "dg054,dg099", "ci")
    db.add_all(
        [
            ProdutoRegra(sku_base="dg052", prioridade_estoque="sp"),
            ProdutoRegra(sku_base="dg053", prioridade_estoque="sp"),
            ProdutoRegra(sku_base="dg054", prioridade_estoque="sp"),
            ProdutoRegra(sku_base="dg115", prioridade_estoque="sp"),
            ProdutoRegra(sku_base="a019", prioridade_estoque="pi"),
            ProdutoRegra(sku_base="dg010", prioridade_estoque=None, margem_min=0.1),  # desmarcado
            # Kit nunca entra (a rota não deixa gravar; aqui, direto no banco).
            ProdutoRegra(sku_base="dg010+a020", prioridade_estoque="sp"),
        ]
    )
    await db.commit()
    assert await prio._mapa_prioridades(db) == {
        "dg052": "sp",
        "dg053": "sp",
        "dg054": "sp",
        "dg115": "sp",
        "a019": "pi",
    }


async def test_o_mapa_vazio_sem_prioridade_no_produto(db: AsyncSession, make_user):
    dono = await make_user()
    await _linha_da_tabela(db, dono, "dg052,dg053,dg054,dg115", "sp")
    assert await prio._mapa_prioridades(db) == {}


# ================================================================ o robô, com o mapa de verdade


async def test_exemplo_do_pedido_marcar_e_desmarcar(db: AsyncSession, bling: FakeBling):
    await _marcar(db, "dg054", "sp")
    await _marcar(db, "dg053", "sp")
    await _pedido(db, bling, "311950", [("dg054.ci", 1)])
    await _pedido(db, bling, "311951", [("dg053.ci", 1)])
    await _pedido(db, bling, "311954", [("dg010.pi", 1)])  # o ML fiore 2000019945470912

    resumo = await prio.aplicar_prioridade_estoque(db)  # a varredura (últimos 7 dias)
    await db.commit()
    assert resumo["trocados"] == 1
    assert await _itens(db, "311950") == ["dg054.sp"]  # tem 155
    assert await _itens(db, "311951") == ["dg053.ci"]  # o .sp tem 0: fica
    assert await _itens(db, "311954") == ["dg010.pi"]  # sem prioridade: fica
    assert [b for b, _ in bling.puts] == [311950]
    assert "dg054.ci -> dg054.sp" in bling.puts[0][1]["observacoes"]
    audit = (
        await db.execute(
            select(MargemAudit.valor_antigo, MargemAudit.valor_novo, MargemAudit.origem)
        )
    ).all()
    assert [tuple(a) for a in audit] == [("dg054.ci", "dg054.sp", "prioridade_estoque")]

    # Marcou .sp no dg010 (tem 16): a rodada seguinte já troca.
    await _marcar(db, "dg010", "sp")
    resumo = await prio.aplicar_prioridade_estoque(db)
    await db.commit()
    assert resumo["trocados"] == 1
    assert await _itens(db, "311954") == ["dg010.sp"]

    # Desmarcou o dg054: para de trocar; o já trocado fica.
    await _marcar(db, "dg054", None)
    await _pedido(db, bling, "311960", [("dg054.ci", 1)])
    resumo = await prio.aplicar_prioridade_estoque(db)
    await db.commit()
    assert resumo["trocados"] == 0
    assert await _itens(db, "311960") == ["dg054.ci"]
    assert await _itens(db, "311950") == ["dg054.sp"]


async def test_a_coluna_antiga_da_tabela_nao_troca_nada(
    db: AsyncSession, bling: FakeBling, make_user
):
    dono = await make_user()
    await _linha_da_tabela(db, dono, "dg052,dg053,dg054,dg115", "sp")
    await _pedido(db, bling, "312000", [("dg054.ci", 1)])
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["312000"])
    await db.commit()
    assert resumo["trocados"] == 0 and bling.puts == []
    assert await _itens(db, "312000") == ["dg054.ci"]


async def test_us_e_cd_nunca_sao_trocados_pela_prioridade(db: AsyncSession, bling: FakeBling):
    await _marcar(db, "dg054", "sp")
    await _marcar(db, "a001", "sp")
    await _pedido(db, bling, "312100", [("dg054.us", 1)])
    await _pedido(db, bling, "312101", [("dg054.us+a001.us", 1)])
    await _pedido(db, bling, "312102", [("dg054.cd", 1)])
    # Pedido com o .us e um .ci: só o .ci vai para a prioridade (o pedido num estoque só não
    # decide: só um item está em lote de venda).
    await _pedido(db, bling, "312103", [("dg054.us", 1), ("a001.ci", 1)])
    resumo = await prio.aplicar_prioridade_estoque(
        db, numeros=["312100", "312101", "312102", "312103"]
    )
    await db.commit()
    assert await _itens(db, "312100") == ["dg054.us"]
    assert await _itens(db, "312101") == ["dg054.us+a001.us"]
    assert await _itens(db, "312102") == ["dg054.cd"]
    assert await _itens(db, "312103") == ["dg054.us", "a001.sp"]
    assert resumo["trocados"] == 1 and [b for b, _ in bling.puts] == [312103]


async def test_kit_inteiro_pelo_numero_da_primeira_peca(db: AsyncSession, bling: FakeBling):
    await _marcar(db, "dg054", "sp")
    await _pedido(db, bling, "312200", [("dg054.ci+a001.ci", 1)])
    # A 1ª peça é o a001 (sem prioridade): o kit fica, mesmo com o dg054 marcado.
    await _pedido(db, bling, "312201", [("a001.ci+dg054.ci", 1)])
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["312200", "312201"])
    await db.commit()
    assert await _itens(db, "312200") == ["dg054.sp+a001.sp"]
    assert await _itens(db, "312201") == ["a001.ci+dg054.ci"]
    assert resumo["trocados"] == 1


async def test_o_mapa_e_lido_a_cada_rodada(db: AsyncSession, bling: FakeBling, monkeypatch):
    """Sem memória entre rodadas: uma consulta por rodada (marcou, a próxima já vê)."""
    lidas: list[dict] = []
    original = prio._mapa_prioridades

    async def _conta(session):
        mapa = await original(session)
        lidas.append(mapa)
        return mapa

    monkeypatch.setattr(prio, "_mapa_prioridades", _conta)
    await _pedido(db, bling, "312300", [("dg052.ci", 1)])
    await prio.aplicar_prioridade_estoque(db, numeros=["312300"])
    await _marcar(db, "dg052", "sp")
    await prio.aplicar_prioridade_estoque(db, numeros=["312300"])
    await db.commit()
    assert lidas == [{}, {"dg052": "sp"}]
    assert await _itens(db, "312300") == ["dg052.sp"]


async def test_sem_a_coluna_o_mapa_sai_vazio_e_o_enfileirar_segue(
    db: AsyncSession, bling: FakeBling
):
    """Revisão da M-293 (02/12/2026): sem a coluna da 0551 (migração que falhou calada no deploy),
    a leitura do mapa falhava e abortava a transação de quem chamou — no gancho do enfileirar, o
    check de estoque e a planilha logo depois caíam junto e a NF parava. Agora volta só o
    savepoint: o mapa sai vazio (nenhuma troca pela prioridade), o erro fica no log e a consulta
    seguinte roda."""
    await _marcar(db, "dg054", "sp")
    await _pedido(db, bling, "312900", [("dg054.ci", 1)])
    try:
        await db.execute(
            text("ALTER TABLE produto_regras RENAME COLUMN prioridade_estoque TO prio_sem_0551")
        )
        with capture_logs() as logs:
            assert await prio._mapa_prioridades(db) == {}
            # O gancho do enfileirar: o robô não levanta e não troca nada…
            resumo = await prio.aplicar_prioridade_estoque(db, numeros=["312900"])
        assert resumo["trocados"] == 0 and bling.puts == []
        # …e a transação segue viva para o check de estoque logo depois.
        assert await _itens(db, "312900") == ["dg054.ci"]
        assert [x["event"] for x in logs].count("prioridade_estoque_mapa_falhou") == 2
    finally:
        await db.rollback()  # desfaz o RENAME (DDL do Postgres vai na transação)
    # Com a coluna no lugar, o mapa volta a valer.
    assert await prio._mapa_prioridades(db) == {"dg054": "sp"}


# ================================================================ as sugestões do Atendimento


async def test_sugestoes_leem_o_mesmo_mapa_do_produto(db: AsyncSession, make_user):
    dono = await make_user()
    await _linha_da_tabela(db, dono, "dg057", "ci")  # a coluna antiga: não vale
    await _marcar(db, "dg057", "sp")
    ts.limpar_memoria()
    try:
        cat = await ts.catalogo(db, forcar=True)
    finally:
        ts.limpar_memoria()
    assert dict(cat.prioridades) == {"dg057": "sp"}


async def test_sugestao_do_original_us_nao_vira_nivel_zero_pela_prioridade():
    upd = "2026-12-02T12:00:00+00:00"
    nome = "Uranyx A17 Pro Max 12.64 - Branco"
    produtos = [
        {
            "sku": s,
            "name": nome,
            "formato": "S",
            "situacao": "A",
            "stock": 10,
            "custo": 500.0,
            "bid": None,
            "upd": upd,
        }
        for s in ("dg057.ci", "dg057.sp", "dg057.us")
    ]
    cat = ts.montar_catalogo(produtos, [], [], prioridades={"dg057": "sp"})
    do_ci = {s.sku: s.nivel for s in ts.candidatos(cat, "dg057.ci", 1)}
    do_us = {s.sku: s.nivel for s in ts.candidatos(cat, "dg057.us", 1)}
    assert do_ci["dg057.sp"] == ts.NIVEL_LOTE  # o robô mandaria sozinho
    assert do_us["dg057.sp"] == ts.NIVEL_MODELO  # o .us não: pede o aceite, como sem prioridade


# ================================================================ o PATCH da Tabela de Preços

PERM = {
    "tabela_precos": {"view": True, "edit": True, "delete": False},
    "tabela_precos_produtos": {"view": True, "edit": True, "delete": False},
}


@pytest_asyncio.fixture
async def editor(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:m293-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"m293-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=PERM,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _coluna(db: AsyncSession, pid) -> tuple[str | None, str]:
    db.expire_all()
    row = (
        await db.execute(
            select(PricingProduct.prioridade_estoque, PricingProduct.name).where(
                PricingProduct.id == pid
            )
        )
    ).one()
    return row[0], row[1]


@pytest.mark.parametrize("valor", ["sp", ".ci", None, "", "xx", "us"])
async def test_patch_com_prioridade_recusa_para_todos_e_nada_grava(
    db: AsyncSession, client: AsyncClient, auth_as, make_user, editor: User, valor
):
    admin = await make_user(role=UserRole.ADMIN)
    linha = await _linha_da_tabela(db, editor, "dg052,dg053,dg054,dg115", "sp")
    pid = linha.id
    for quem in (admin, editor):
        await db.refresh(quem)
        auth_as(quem)
        r = await client.patch(
            f"/api/pricing/products/{pid}",
            json={"prioridade_estoque": valor, "name": "nome novo"},
        )
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == {"code": "prioridade_pelo_estoque", "message": MSG_PATCH}
        # Nada gravado: nem a prioridade, nem o outro campo do mesmo PATCH.
        assert await _coluna(db, pid) == ("sp", "uranyx A17 pro max 12.128")
    assert pprio.MSG_PELO_ESTOQUE == MSG_PATCH


async def test_patch_de_outro_campo_grava_e_a_coluna_fica_parada(
    db: AsyncSession, client: AsyncClient, auth_as, editor: User
):
    linha = await _linha_da_tabela(db, editor, "dg052,dg053,dg054,dg115", "sp")
    auth_as(editor)
    r = await client.patch(f"/api/pricing/products/{linha.id}", json={"name": "A17 novo nome"})
    assert r.status_code == 200, r.text
    # A resposta continua trazendo a chave (só leitura) e a coluna não é apagada.
    assert r.json()["prioridade_estoque"] == "sp"
    assert await _coluna(db, linha.id) == ("sp", "A17 novo nome")


async def test_produto_novo_nao_grava_a_prioridade(
    db: AsyncSession, client: AsyncClient, auth_as, editor: User
):
    await _segmento(db)
    auth_as(editor)
    r = await client.post(
        "/api/pricing/products",
        json={"sku": "dg900", "name": "novo", "cost_kit1": "100", "prioridade_estoque": "sp"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["prioridade_estoque"] is None
    assert (await _coluna(db, uuid.UUID(r.json()["id"])))[0] is None


# ================================================================ o ERP (reference.sql)


def _consulta_priorities() -> str:
    """A lista "priorities" de reference.sql, no schema do teste."""
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    m = re.search(r"'priorities',(\(SELECT .*?\) t\)),\n 'pricing'", sql, re.S)
    assert m, "a lista priorities sumiu de reference.sql"
    return "SELECT " + m.group(1).replace("davinci.", f'"{TEST_SCHEMA}".')


async def test_erp_le_a_prioridade_do_produto_com_as_chaves_de_sempre(
    db: AsyncSession, make_user, tmp_path
):
    dono = await make_user()
    # O que a cópia trazia antes (uma linha da Tabela) e o que traz agora (um número por linha).
    antes = [{"id": "l1", "sku": "dg052,dg053,dg054,dg115", "priority": "sp"}]
    await _linha_da_tabela(db, dono, "dg052,dg053,dg054,dg115", "sp")
    db.add_all(
        [
            ProdutoRegra(sku_base=b, prioridade_estoque="sp")
            for b in ("dg052", "dg053", "dg054", "dg115")
        ]
        + [
            ProdutoRegra(sku_base="dg010", margem_min=0.1),  # sem prioridade: fora
            ProdutoRegra(sku_base="dg010+a020", prioridade_estoque="sp"),  # kit: fora
        ]
    )
    await db.commit()
    valor = (await db.execute(text(_consulta_priorities()))).scalar_one()
    linhas = json.loads(valor) if isinstance(valor, str) else valor
    assert linhas == [
        {"id": b, "sku": b, "priority": "sp"} for b in ("dg052", "dg053", "dg054", "dg115")
    ]
    assert all(set(r) == erp_reference.FIELDS["priorities"] for r in linhas)
    # O mapa do ERP é o mesmo do robô, e igual ao de antes da troca de fonte.
    mapa = erp_prioridade.map_from_rows(linhas)
    assert mapa == await prio._mapa_prioridades(db) == erp_prioridade.map_from_rows(antes)
    # sync_rules: as regras do ERP feitas com a cópia antiga não mudam com a nova.
    erp = LocalERP(tmp_path / "m293.sqlite3")
    erp.command("seed", "demo.seed", {})
    assert erp_prioridade.sync_rules(erp, antes) == {"rules": 4, "changed": 4}
    assert erp_prioridade.sync_rules(erp, linhas) == {"rules": 4, "changed": 0}
    # A linha da Tabela não traz mais a prioridade (a coluna antiga não vale).
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    assert "NULL::text AS priority" in sql and "p.prioridade_estoque" not in sql


async def test_a_carga_de_um_numero_vale_no_mapa_do_robo(db: AsyncSession):
    """A chave que a carga e o PUT do Estoque gravam (o número sem a tag) é a que o robô procura
    (`analisa_codigo` → base)."""
    await _marcar(db, "dg054", "sp")
    mapa = await prio._mapa_prioridades(db)
    for codigo in ("dg054.ci", "DG054.CI", "dg054.ci+a001.ci"):
        base, _tag = prio.analisa_codigo(codigo)
        assert mapa.get(base) == "sp"
    # Desmarcou todos: o mapa fica vazio (o registro continua, sem prioridade).
    await db.execute(update(ProdutoRegra).values(prioridade_estoque=None))
    await db.commit()
    assert await prio._mapa_prioridades(db) == {}
