"""M-867 (14/12/2026) — Pedidos › Devolução, o servidor: a lista das peças dos pedidos em Resolvido,
Manutenção e Problemas, o estado do Financeiro de cada pedido, a prévia e o lançar de UMA conta a
pagar, e a migration 0650 (a tabela e os finalizados até 30/11/2026).

Só dados FALSOS. O Estoque (o CSV do ERP) é de mentira.
"""

# ruff: noqa: S608

from __future__ import annotations

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from sqlalchemy import delete, event, func, select, text
from sqlalchemy.exc import IntegrityError

import app.db as app_db
from app.config import get_settings
from app.historico.nomes import nome_campo
from app.models import (
    BlingOrder,
    CentroCusto,
    Chamado,
    Company,
    ConfiguracaoSegura,
    Devolution,
    HistoricoAlteracao,
    HistoricoEvento,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    StoreInfo,
    UserRole,
)
from app.models.devolucao_financeiro import MOTIVO_ATE_30_11, DevolucaoPedidoFinanceiro
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import chamados_cobranca, erp_acesso, financeiro_lancar, financeiro_regras
from app.services import devolucao_financeiro as regras
from app.services.manutencao_finalizar import MARCA_DAVINCI
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests import financeiro_categoria_apoio as cat_apoio

ROTA = "/api/pedidos-venda/devolucoes"
PREVIA = f"{ROTA}/financeiro/previa"
LANCAR = f"{ROTA}/financeiro"
RESOLVIDO, MANUTENCAO, PROBLEMAS = "545902", "84677", "83960"
DEZ = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic/versions/0650_devolucao_pedido_financeiro.py"
CSV = "\n".join(
    [
        "Código;Descrição;Tipo;Situação;Custo inicial",
        "dg053;Celular Falso 8.256;simple;active;860,00",
        "b030.18;Mala Falsa P;simple;active;80,00",
        "b030.24;Mala Falsa M;simple;active;120,00",
    ]
)


@pytest.fixture(autouse=True)
def estoque(monkeypatch):
    estado = {"texto": CSV}

    async def _buscar(transport=None):
        if estado["texto"] is None:
            raise RuntimeError("fora do ar")
        return estado["texto"]

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _buscar)
    return estado


@pytest.fixture(autouse=True)
async def regra_padrao(db):
    """R$ 12,00 por pedido em todo teste (a configuração não é limpa entre eles)."""
    await db.execute(
        delete(ConfiguracaoSegura).where(ConfiguracaoSegura.chave == "financeiro_regras:devolucao")
    )
    await db.commit()


@pytest.fixture
async def admin(db, make_user, auth_as, monkeypatch):
    u = await make_user(role=UserRole.ADMIN, email=f"adm-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


@pytest.fixture
async def fornecedor(db) -> FinanceiroAgente:
    a = FinanceiroAgente(papel="fornecedor", nome=f"Fornecedor {uuid4().hex[:6]}")
    db.add(a)
    await db.commit()
    return a


def _bid(numero: str) -> int:
    return 25_000_000_000 + int(numero)


def _pedido(numero: str, situacao: str = RESOLVIDO, **kw) -> BlingOrder:
    base = {
        "bling_id": _bid(numero),
        "numero": numero,
        "numeroloja": f"2612{numero}",
        "data": datetime(2026, 12, 1, 3, 0, tzinfo=UTC),
        "situacao": situacao,
        "item_index": 0,
    }
    return BlingOrder(**{**base, **kw})


def _peca(numero: str, **kw) -> Devolution:
    base = {
        "conta": "Shopee Falsa",
        "condicao_produto": "Novo",
        "quantidade": 1,
        "sku": "dg053.sp",
        "pedido_bling": numero,
        "pedido_marketplace": f"2612{numero}",
        "created_at": DEZ,
    }
    return Devolution(**{**base, **kw})


async def _gravar(db, *linhas) -> None:
    db.add_all(linhas)
    await db.commit()


def _ref(numero: str, bling_id: int | None = None) -> dict:
    return {"numero": numero, "bling_id": bling_id or _bid(numero)}


async def _estados(client) -> dict[tuple[str, int], str]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    out: dict = {}
    for i in r.json()["itens"]:
        chave = (i["pedido_bling"], i["bling_id"])
        assert out.setdefault(chave, i["financeiro"]) == i["financeiro"]  # igual em todas as peças
    return out


async def _estado(client, numero: str) -> str | None:
    return (await _estados(client)).get((numero, _bid(numero)))


def _corpo(agente, *numeros: str, **kw) -> dict:
    return {
        "pedidos": [_ref(n) for n in numeros],
        "agente_id": str(agente.id),
        "vencimento": "2026-12-20",
        **kw,
    }


async def _lancar(client, corpo, chave: str | None = None):
    cab = {"Idempotency-Key": chave or uuid4().hex}
    return await client.post(LANCAR, json=corpo, headers=cab)


async def _contas(db) -> list[FinanceiroConta]:
    q = select(FinanceiroConta).execution_options(populate_existing=True)
    return list((await db.scalars(q)).all())


async def _nada_gravado(db) -> bool:
    n = await db.scalar(
        select(func.count())
        .select_from(DevolucaoPedidoFinanceiro)
        .where(DevolucaoPedidoFinanceiro.financeiro_conta_id.is_not(None))
    )
    return await _contas(db) == [] and n == 0


# ================================================================ a lista


async def test_lista_uma_linha_por_peca_com_os_campos_do_contrato(client, db, admin):
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add(ProdutoCadastro(tipo_id=tipo.id, nome=".sp"))
    noite = datetime(2026, 12, 13, 1, 16, 10, tzinfo=UTC)  # 22:16 do dia 12 em Brasília
    celular, mala = (
        _peca("300101", created_at=noite, custo_produto=1.0),
        _peca(
            "300101",
            sku="b999",
            produtos="Mala sem cadastro",
            custo_produto=55.5,
            pedido_marketplace=None,
        ),
    )
    await _gravar(db, _pedido("300101", nome_destinatario="Cliente Falsa Ágata"), celular, mala)

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["pode_financeiro"], corpo["estoque_lido"]) == (True, True)
    primeira, segunda = corpo["itens"]  # da mais nova para a mais velha
    assert primeira == {
        "id": str(celular.id),
        "pedido_bling": "300101",
        "bling_id": _bid("300101"),
        "pedido_marketplace": "2612300101",
        "cliente": "Cliente Falsa Ágata",  # 17/12/2026: só para a busca da tela
        "plataforma": "Shopee",
        "plataforma_codigo": "shopee",
        "conta": "Shopee Falsa",
        "equipe": None,  # M-1003: a loja do pedido sem equipe
        "centro_custo": None,  # M-1003: o produto sem centro
        "descricao": "Celular Falso 8.256",  # a do Estoque
        "codigo": "dg053",  # sem a tag do armazém
        "custo": 860.0,  # o do Estoque, não o gravado
        "custo_dica": "Custo do produto no Estoque",
        "data_devolucao": "2026-12-12T22:16:10-03:00",
        "dia_devolucao": "2026-12-12",
        "data_pedido": "2026-12-01",
        "situacao": "Resolvido",
        "situacao_id": 545902,
        "financeiro": "pode",
        "financeiro_lancado_em": None,
        "pode_financeiro": True,
    }
    # Sem o nº do marketplace na peça: o do pedido; sem cadastro no Estoque: o que foi escrito.
    assert (segunda["id"], segunda["pedido_marketplace"]) == (str(mala.id), "2612300101")
    assert (segunda["descricao"], segunda["custo"]) == ("Mala sem cadastro", 55.5)
    # Nenhum texto da resposta cita o sistema de fora (só o nome dos campos, que a tela não mostra).
    assert "bling" not in str([list(i.values()) for i in corpo["itens"]]).lower()


async def test_so_resolvido_manutencao_e_problemas_desde_junho(client, db, admin):
    """Entregue, Perdimento, Aguardando e excluído ficam fora; peça de maio também; peça com o
    número que o espelho não tem, ou sem número, fica fora."""
    fora = {"300201": "83953", "300202": "83956", "300203": "83957", "300204": "excluido"}
    dentro = {"300211": RESOLVIDO, "300212": MANUTENCAO, "300213": PROBLEMAS}
    for numero, situacao in {**fora, **dentro}.items():
        db.add_all([_pedido(numero, situacao), _peca(numero)])
    maio = datetime(2026, 6, 1, 2, 59, 59, tzinfo=UTC)  # 31/05 23:59:59 em Brasília
    janeiro = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
    db.add_all([_pedido("300221", data=janeiro), _peca("300221", created_at=maio)])
    db.add_all(
        [
            _pedido("300222", data=janeiro),
            _peca("300222", created_at=maio + timedelta(seconds=1)),
        ]
    )
    db.add_all([_peca("300299"), _peca("", pedido_bling=None), _peca("", pedido_bling="  ")])
    await db.commit()

    assert set(await _estados(client)) == {(n, _bid(n)) for n in [*dentro, "300222"]}


async def test_numero_repetido_entre_anos_cada_peca_no_seu_pedido(client, db, admin):
    """O número se repete: a linha antiga é do pedido mais novo que não passa do lançamento; a peça
    da janela tem o pedido gravado. O de 2026 não herda o Finalizado do de antes."""
    velho, novo = 111, 222
    await _gravar(
        db,
        _pedido("300301", bling_id=velho, data=datetime(2026, 5, 2, tzinfo=UTC), numeroloja="A"),
        _pedido("300301", bling_id=novo, data=datetime(2026, 12, 1, tzinfo=UTC), numeroloja="B"),
        _peca("300301", created_at=datetime(2026, 6, 9, tzinfo=UTC), pedido_marketplace=None),
        _peca("300301", pedido_marketplace=None),
        # A peça nova com o pedido gravado vence a data (a mesma data da linha antiga de cima).
        _peca("300301", pedido_marketplace=None, peca_bling_id=velho, peca_situacao_id=545902),
        DevolucaoPedidoFinanceiro(
            pedido_bling="300301",
            bling_id=velho,
            finalizado_sem_conta_em=DEZ,
            finalizado_motivo=MOTIVO_ATE_30_11,
        ),
    )

    r = (await client.get(ROTA)).json()["itens"]

    assert sorted((i["bling_id"], i["financeiro"], i["pedido_marketplace"]) for i in r) == [
        (velho, "finalizado", "A"),
        (velho, "finalizado", "A"),
        (novo, "pode", "B"),
    ]


async def test_pedido_de_varios_itens_conta_cada_peca_uma_vez(client, db, admin):
    """O espelho tem uma linha por item: a peça não aparece repetida."""
    await _gravar(
        db,
        *[_pedido("300401", item_index=i) for i in range(3)],
        _peca("300401"),
        _peca("300401", sku="b030.18"),
    )
    assert len((await client.get(ROTA)).json()["itens"]) == 2


async def test_o_mesmo_tanto_de_consultas_com_1_ou_com_40_pedidos(client, db, admin):
    contador = {"n": 0}

    def _conta(*_a, **_k):
        contador["n"] += 1

    async def _quantas() -> int:
        contador["n"] = 0
        event.listen(app_db.engine.sync_engine, "before_cursor_execute", _conta)
        try:
            assert (await client.get(ROTA)).status_code == 200
        finally:
            event.remove(app_db.engine.sync_engine, "before_cursor_execute", _conta)
        return contador["n"]

    await _gravar(db, _pedido("301000", PROBLEMAS), _peca("301000"))
    com_um = await _quantas()
    for i in range(1, 41):
        n = str(301000 + i)
        db.add_all([_pedido(n, [RESOLVIDO, MANUTENCAO, PROBLEMAS][i % 3]), _peca(n), _peca(n)])
    await db.commit()

    assert await _quantas() == com_um


async def test_estoque_fora_do_ar_nao_derruba_a_lista(client, db, admin, estoque):
    estoque["texto"] = None
    await _gravar(db, _pedido("300501"), _peca("300501", produtos="Celular escrito"))
    corpo = (await client.get(ROTA)).json()
    assert corpo["estoque_lido"] is False
    assert (corpo["itens"][0]["descricao"], corpo["itens"][0]["custo"]) == ("Celular escrito", None)


async def test_quem_so_consulta_le_sem_o_financeiro(client, db, make_user, auth_as):
    """A tag de estoque não corta a lista (17/12/2026): quem tem a linha Devoluções e nenhuma equipe
    lê todas as peças, como na tela Devoluções. O Financeiro continua só do administrador."""
    ver = {"devolucoes": {"view": True, "edit": False, "delete": False}}
    await _gravar(
        db,
        _pedido("300601", item_codigo="dg053.pi"),
        _peca("300601", sku="dg053.pi"),
        _pedido("300602", item_codigo="b030.18"),
        _peca("300602", sku="b030.18"),
    )
    pi = await make_user(role=UserRole.USER, permissions=ver)
    pi.stock_tags = ["pi"]
    await db.commit()
    auth_as(pi)

    corpo = (await client.get(ROTA)).json()

    assert corpo["pode_financeiro"] is False
    assert sorted(i["pedido_bling"] for i in corpo["itens"]) == ["300601", "300602"]
    for item in corpo["itens"]:
        assert (item["financeiro"], item["financeiro_lancado_em"], item["pode_financeiro"]) == (
            None,
            None,
            False,
        )
    # As rotas do Financeiro são só do administrador.
    corpo = {
        "pedidos": [_ref("300601")],
        "agente_id": str(uuid4()),
        "vencimento": "2026-12-20",
    }
    assert (await client.post(PREVIA, json={"pedidos": [_ref("300601")]})).status_code == 403
    assert (await _lancar(client, corpo)).status_code == 403
    # Sem a linha Devoluções, nem a lista (M-959: o Pedidos dos grupos sozinho não abre a subaba).
    so_pedidos = await make_user(
        role=UserRole.USER, permissions={"erp_pedidos": {"view": True, "edit": True}}
    )
    so_pedidos.stock_tags = ["pi"]
    await db.commit()
    for quem in (await make_user(role=UserRole.USER, permissions={}), so_pedidos):
        auth_as(quem)
        assert (await client.get(ROTA)).status_code == 403


async def test_a_tag_do_estoque_nao_corta_so_a_equipe(client, db, make_user, auth_as):
    """17/12/2026 (Eduardo: "tem que ser igual de antigamente. ela precisa ver todos para fazer as
    devoluções corretamente"). A thatcher tem só a tag `dv` (a do estoque dela) e as equipes dela:
    ela lê as peças de QUALQUER produto das lojas das equipes dela (a mala, o celular .sp), e não as
    de loja de outra equipe, nem com o produto da tag dela. Sem equipe (o churchill), lê todas. O
    pedido de um ano não abre o de outro: a loja que vale é a do pedido da peça (o de 2026)."""
    ver = {"devolucoes": {"view": True, "edit": False, "delete": False}}
    sufixo = uuid4().hex[:8]
    loja_101, loja_102 = f"91{sufixo}", f"92{sufixo}"
    dono = await make_user(role=UserRole.USER, permissions={})
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-a-{sufixo}",
                sales_team=101,
                bling_store_id=loja_101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-b-{sufixo}",
                sales_team=102,
                bling_store_id=loja_102,
            ),
        ]
    )
    ano_passado = datetime(2025, 5, 1, tzinfo=UTC)
    await _gravar(
        db,
        _pedido("300611", loja=loja_101, item_codigo="b030.18"),
        _peca("300611", sku="b030.18"),
        _pedido("300612", loja=loja_101, item_codigo="dg053.sp"),
        _peca("300612", sku="dg053.sp"),
        _pedido("300613", loja=loja_102, item_codigo="dg053.dv"),
        _peca("300613", sku="dg053.dv"),
        _pedido("300614", bling_id=65, data=ano_passado, loja=loja_101, item_codigo="dg053.dv"),
        _pedido("300614", bling_id=66, loja=loja_102, item_codigo="dg053.dv"),
        _peca("300614", sku="dg053.dv"),
    )
    thatcher = await make_user(role=UserRole.USER, permissions=ver)
    thatcher.stock_tags = ["dv"]
    thatcher.sales_teams = [101]
    await db.commit()
    auth_as(thatcher)

    async def _ve() -> list[tuple[str, int]]:
        r = await client.get(ROTA)
        assert r.status_code == 200, r.text
        return sorted({(i["pedido_bling"], i["bling_id"]) for i in r.json()["itens"]})

    assert await _ve() == [("300611", _bid("300611")), ("300612", _bid("300612"))]

    thatcher.sales_teams = None  # sem equipe: todas, a tag não tira nenhuma
    await db.commit()
    assert await _ve() == [
        ("300611", _bid("300611")),
        ("300612", _bid("300612")),
        ("300613", _bid("300613")),
        ("300614", 66),
    ]


async def test_a_cerca_da_equipe_e_a_loja_do_pedido(client, db, make_user, auth_as, monkeypatch):
    from app.routers import estoque as estoque_router

    ver = {"devolucoes": {"view": True, "edit": False, "delete": False}}
    ano_passado = datetime(2025, 5, 1, tzinfo=UTC)
    await _gravar(
        db,
        _pedido("300621", bling_id=63, data=ano_passado, loja="L1"),
        _pedido("300621", bling_id=64, loja="L2"),
        _peca("300621"),
        _pedido("300622", loja="L1"),
        _peca("300622"),
    )
    u = await make_user(role=UserRole.USER, permissions=ver)
    u.stock_tags = ["pi"]  # entra na tela; a cerca do teste é a da equipe
    await db.commit()
    auth_as(u)
    lojas = {"valor": {"L1"}}

    async def _lojas(_session, _user):
        return lojas["valor"]

    monkeypatch.setattr(estoque_router, "_lojas_da_equipe", _lojas)

    async def _ve() -> list[str]:
        return [i["pedido_bling"] for i in (await client.get(ROTA)).json()["itens"]]

    assert await _ve() == ["300622"]
    lojas["valor"] = set()  # equipe sem loja cadastrada: nada (nunca "tudo")
    assert await _ve() == []
    lojas["valor"] = None  # sem cerca
    assert sorted(await _ve()) == ["300621", "300622"]


# ================================================================ quem pode ser lançado


def _na_manutencao(numero: str, **kw) -> Devolution:
    return _peca(numero, condicao_produto="Manutenção", **kw)


async def test_manutencao_espera_a_peca_que_esta_no_tecnico(client, db, admin):
    """A linha antiga finalizada (a condição continua Manutenção) não trava; a que está com o
    técnico, sim; a finalizada cuja entrada no estoque não terminou também espera."""
    finalizada = {"manutencao_destino": "Novo", "data_devolvido_estoque": DEZ}
    pela_janela = {
        "condicao_produto": None,
        "peca_situacao_id": 545902,
        "manutencao_finalizada_em": DEZ,
        "estoque_conferir_action": MARCA_DAVINCI,
    }
    casos = {
        # número: (peças, estado)
        "300701": ([_na_manutencao("300701")], "espera_manutencao"),
        "300702": ([_na_manutencao("300702", **finalizada)], "pode"),
        "300703": (
            [_na_manutencao("300703", **finalizada), _na_manutencao("300703")],
            "espera_manutencao",
        ),
        "300704": (
            [
                _peca("300704", condicao_produto=None, peca_situacao_id=84677),
                _peca("300704", condicao_produto=None, peca_situacao_id=545902),
            ],
            "espera_manutencao",
        ),
        "300705": ([_peca("300705", **pela_janela, estoque_status="ok")], "pode"),
        "300706": (
            [_peca("300706", **pela_janela, estoque_status="falhou")],
            "espera_manutencao",
        ),
        # Finalizada uma vez e de volta ao técnico (a data da 1ª vez fica na linha): espera.
        "300708": (
            [_peca("300708", **{**pela_janela, "peca_situacao_id": 84677}, estoque_status="ok")],
            "espera_manutencao",
        ),
        # A situação foi posta à mão e nenhuma peça passou pela Manutenção: espera (o lado seguro).
        "300707": ([_peca("300707")], "espera_manutencao"),
    }
    for numero, (pecas, _e) in casos.items():
        db.add_all([_pedido(numero, MANUTENCAO), *pecas])
    await db.commit()

    estados = await _estados(client)

    esperado = {(n, _bid(n)): e for n, (_p, e) in casos.items()}
    assert estados == esperado


def _chamado(numero: str, **kw) -> Chamado:
    base = {
        "origem": "devolucao",
        "pedido_bling": numero,
        "pedido_marketplace": f"2612{numero}",
        "canal": "manual",
        "resolvido": False,
    }
    return Chamado(**{**base, **kw})


async def test_problemas_so_com_o_chamado_concluido(client, db, admin):
    """Sem chamado, aberto, ou só Encerrado pela plataforma (resolvido False): espera. A escolha do
    chamado é a mesma do chamados_cobranca.chamado_do_pedido."""
    casos: dict[str, tuple[list[Chamado], str]] = {
        "300801": ([], "espera_chamado"),
        "300802": ([_chamado("300802")], "espera_chamado"),
        "300803": ([_chamado("300803", status_plataforma="encerrado")], "espera_chamado"),
        "300804": ([_chamado("300804", resolvido=True)], "pode"),
        # Um concluído e outro aberto: o aberto vence.
        "300805": ([_chamado("300805", resolvido=True), _chamado("300805")], "espera_chamado"),
        # Achado só pelo número, sem o nº do marketplace: vale.
        "300806": ([_chamado("300806", resolvido=True, pedido_marketplace=None)], "pode"),
        # O mesmo número, mas de outro nº do marketplace (outro ano): não vale.
        "300807": (
            [_chamado("300807", resolvido=True, pedido_marketplace="OUTRO-ANO")],
            "espera_chamado",
        ),
        # De outra área (Logística): não é o da devolução.
        "300808": ([_chamado("300808", resolvido=True, origem="logistica")], "espera_chamado"),
        # Pelo nº do marketplace, aberto sem o número do sistema.
        "300809": ([_chamado("300809", resolvido=True, pedido_bling=None)], "pode"),
    }
    for numero, (chamados, _e) in casos.items():
        db.add_all([_pedido(numero, PROBLEMAS), _peca(numero), *chamados])
    await db.commit()

    estados = await _estados(client)

    assert estados == {(n, _bid(n)): e for n, (_c, e) in casos.items()}
    for numero in casos:
        ch = await chamados_cobranca.chamado_do_pedido(db, f"2612{numero}", {numero})
        pela_regra_de_la = "pode" if ch is not None and ch.resolvido else "espera_chamado"
        assert estados[(numero, _bid(numero))] == pela_regra_de_la, numero


async def test_finalizado_sem_conta_vence_a_situacao(client, db, admin, fornecedor):
    for numero, situacao in (("300901", RESOLVIDO), ("300902", MANUTENCAO), ("300903", PROBLEMAS)):
        db.add_all(
            [
                _pedido(numero, situacao),
                _peca(numero),
                DevolucaoPedidoFinanceiro(
                    pedido_bling=numero,
                    bling_id=_bid(numero),
                    finalizado_sem_conta_em=DEZ,
                    finalizado_motivo=MOTIVO_ATE_30_11,
                ),
            ]
        )
    await db.commit()

    assert set((await _estados(client)).values()) == {"finalizado"}
    r = await _lancar(client, _corpo(fornecedor, "300902", "300901"))
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "finalizado_sem_conta",
        "message": "Pedido finalizado sem conta. Pedido 2612300902 e mais 1.",
        "pedidos": [_ref("300902"), _ref("300901")],
    }
    assert await _nada_gravado(db)


async def test_devolucao_de_novembro_fora_da_carga_tambem_e_finalizada(
    client, db, admin, fornecedor
):
    """Sem a linha da migration (o pedido entrou no espelho depois dela), vale a data da 1ª peça."""
    virada = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)  # 01/12 00:00 em Brasília
    nov = {"data": datetime(2026, 11, 1, tzinfo=UTC)}
    await _gravar(
        db,
        _pedido("300911", **nov),
        _peca("300911", created_at=virada - timedelta(seconds=1)),
        _peca("300911", created_at=DEZ),  # a 2ª peça em dezembro não muda o pedido
        _pedido("300912", **nov),
        _peca("300912", created_at=virada),
    )

    assert await _estados(client) == {
        ("300911", _bid("300911")): "finalizado",
        ("300912", _bid("300912")): "pode",
    }
    r = await _lancar(client, _corpo(fornecedor, "300911", "300912"))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "finalizado_sem_conta")
    assert await _nada_gravado(db)


# ================================================================ a prévia


async def test_previa_uma_linha_por_pedido_e_nao_grava(client, db, admin):
    await _gravar(
        db,
        _pedido("301101"),
        _peca("301101", sku="dg053"),
        _pedido("301102"),
        _peca("301102", sku="b030.24", created_at=DEZ + timedelta(hours=1)),
        *[_peca("301102", sku="b030.18", created_at=DEZ + timedelta(hours=2)) for _ in range(5)],
    )
    pedidos = [_ref("301102"), _ref("301101"), _ref("301102")]  # repetido conta uma vez

    r = await client.post(PREVIA, json={"pedidos": pedidos})

    assert r.status_code == 200, r.text
    assert r.json() == {
        "linhas": [
            {
                "numero": "301102",
                "bling_id": _bid("301102"),
                "pedido": "2612301102",
                "pecas": 6,
                "descricao": "Mala Falsa M · 5x Mala Falsa P",
                "data": "2026-12-05T13:00:00-03:00",  # a 1ª peça lançada
                "valor": 12.0,
            },
            {
                "numero": "301101",
                "bling_id": _bid("301101"),
                "pedido": "2612301101",
                "pecas": 1,
                "descricao": "Celular Falso 8.256",
                "data": "2026-12-05T12:00:00-03:00",
                "valor": 12.0,
            },
        ],
        "total": 24.0,
        "centro_custo": None,
        "regra": {"valor_pedido": 12.0},
    }
    assert await _nada_gravado(db)


async def test_previa_usa_a_regra_gravada_e_recusa_quem_nao_pode(client, db, admin):
    await financeiro_regras.gravar(db, "devolucao", {"valor_pedido": "7.35"}, admin)
    await _gravar(
        db,
        *[x for i in range(3) for x in (_pedido(f"30120{i}"), _peca(f"30120{i}"))],
        _pedido("301209", MANUTENCAO),
        _na_manutencao("301209"),
    )
    r = await client.post(PREVIA, json={"pedidos": [_ref(f"30120{i}") for i in range(3)]})
    assert (r.json()["total"], r.json()["regra"]) == (22.05, {"valor_pedido": 7.35})

    r = await client.post(PREVIA, json={"pedidos": [_ref("301200"), _ref("301209")]})
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "espera_manutencao",
        "message": "Paga depois de finalizar a manutenção. Pedido 2612301209.",
        "pedidos": [_ref("301209")],
    }
    r = await client.post(PREVIA, json={"pedidos": []})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_pedidos")


# ================================================================ o lançar


async def test_lanca_uma_conta_com_os_pedidos(client, db, admin, fornecedor, auth_as):
    """O exemplo do texto: 1 peça + 6 peças = 2 pedidos = R$ 24,00."""
    auth_as(None)  # o login de verdade, pelo cookie: o Histórico fica com a pessoa
    token, _, _ = issue_session_token(sub=admin.open_id, role=admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    await _gravar(
        db,
        _pedido("301301"),
        _peca("301301"),
        _pedido("301302"),
        *[_peca("301302") for _ in range(6)],
        _pedido("301303"),
        _peca("301303"),
    )

    r = await _lancar(client, _corpo(fornecedor, "301302", "301301", total=24.0))

    assert r.status_code == 201, r.text
    corpo = r.json()
    [conta] = await _contas(db)
    assert corpo == {
        "conta_id": str(conta.id),
        "lancado_em": corpo["lancado_em"],
        "total": 24.0,
        "linhas": 2,
    }
    assert corpo["lancado_em"].endswith("-03:00")
    assert (conta.tipo, conta.valor, conta.agente_id) == ("pagar", Decimal("24.00"), fornecedor.id)
    assert (conta.origem, conta.centro_custo_id, conta.created_by) == ("devolucao", None, admin.id)
    assert (conta.emissao, str(conta.vencimento)) == (financeiro_lancar.hoje(), "2026-12-20")
    assert conta.observacao == "Devolução · 2 pedidos · 2612301302, 2612301301"
    linhas = (
        await db.scalars(
            select(DevolucaoPedidoFinanceiro).order_by(DevolucaoPedidoFinanceiro.pedido_bling)
        )
    ).all()
    assert [(x.pedido_bling, x.bling_id, x.valor, x.pecas, x.lancado_por) for x in linhas] == [
        ("301301", _bid("301301"), Decimal("12.00"), 1, admin.id),
        ("301302", _bid("301302"), Decimal("12.00"), 6, admin.id),
    ]
    # A lista: as 7 peças dos dois pedidos lançadas, com a data; o outro segue podendo.
    itens = (await client.get(ROTA)).json()["itens"]
    lancados = [i for i in itens if i["financeiro"] == "lancado"]
    assert len(lancados) == 7
    assert {i["financeiro_lancado_em"] for i in lancados} == {corpo["lancado_em"]}
    assert {i["pode_financeiro"] for i in lancados} == {False}
    assert await _estado(client, "301303") == "pode"
    # O Histórico: a ação com a pessoa, a conta e os pedidos.
    altera = (
        await db.scalars(
            select(HistoricoAlteracao).where(
                HistoricoAlteracao.tabela == "devolucao_pedido_financeiro"
            )
        )
    ).all()
    assert {(a.operacao, a.ator_id) for a in altera} == {("I", admin.id)} and len(altera) == 2
    ev = await db.scalar(select(HistoricoEvento).where(HistoricoEvento.req_id == altera[0].req_id))
    assert ev.acao == "lançou uma conta a pagar com pedidos da Devolução (Pedidos)"


async def test_m1107_pela_porta_sem_empresa_categoria_nem_centro(client, db, admin, fornecedor):
    """M-1107: a conta sai pela porta única — a emissão de hoje e o Mês de referência dela; sem
    origem_id (segue pela devolucao_pedido_financeiro). M-1121 (19/12/2026): SEM empresa, categoria
    e centro de custo, mesmo com a linha antiga da Regra de lançamento ainda preenchida; o valor por
    pedido é o da janela."""
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido="m1107-dev")
    categoria = FinanceiroCategoria(
        nome="m1107 devolução", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    centro = CentroCusto(nome="Centro M1107 dev")
    db.add_all([empresa, categoria, centro])
    await db.flush()
    emp, cat, cc = empresa.id, categoria.id, centro.id
    db.add(
        FinanceiroJuncao(
            chave="devolucao",
            nome="Devolução",
            regra={},  # o valor por pedido fica o padrão (R$ 12,00)
            empresa_origem="escolher",
            empresa_padrao_id=emp,
            categoria_id=cat,
            centro_custo_id=cc,
        )
    )
    await db.commit()
    try:
        await _gravar(db, _pedido("301401"), _peca("301401"))
        r = await _lancar(client, _corpo(fornecedor, "301401", total=12.0))
        assert r.status_code == 201, r.text
        [conta] = await _contas(db)
        hoje = financeiro_lancar.hoje()
        assert (conta.company_id, conta.categoria_id, conta.centro_custo_id) == (None, None, None)
        assert conta.valor == Decimal("12.00")
        assert (conta.emissao, conta.competencia, conta.origem, conta.origem_id) == (
            hoje,
            hoje.replace(day=1),
            "devolucao",
            None,
        )
    finally:
        await db.rollback()
        await db.execute(delete(FinanceiroJuncao))
        await db.execute(delete(DevolucaoPedidoFinanceiro))
        await db.execute(delete(FinanceiroConta))
        await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.id == cat))
        await db.commit()


async def test_lancar_de_novo_recusa_e_um_recusado_recusa_tudo(client, db, admin, fornecedor):
    for n in ("301401", "301402"):
        db.add_all([_pedido(n), _peca(n)])
    await db.commit()
    assert (await _lancar(client, _corpo(fornecedor, "301401"))).status_code == 201

    r = await _lancar(client, _corpo(fornecedor, "301402", "301401"))

    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "ja_lancado",
        "message": "Pedido já lançado no Financeiro. Pedido 2612301401.",
        "pedidos": [_ref("301401")],
    }
    assert len(await _contas(db)) == 1
    assert await _estado(client, "301402") == "pode"  # o outro não foi junto


async def test_a_mesma_chave_devolve_a_mesma_conta(client, db, admin, fornecedor):
    await _gravar(db, _pedido("301501"), _peca("301501"), _pedido("301502"), _peca("301502"))
    chave = uuid4().hex
    corpo = _corpo(fornecedor, "301501", "301502", total=24)

    primeiro = await _lancar(client, corpo, chave)
    # O valor editado depois em Financeiro › Contas não muda a resposta do reenvio.
    conta = await db.get(FinanceiroConta, UUID(primeiro.json()["conta_id"]))
    conta.valor = Decimal("1.00")
    await db.commit()
    segundo = await _lancar(client, corpo, chave)

    assert (primeiro.status_code, segundo.status_code) == (201, 201)
    assert segundo.json() == primeiro.json()
    assert len(await _contas(db)) == 1
    outro = await _lancar(client, _corpo(fornecedor, "301501"), chave)
    assert (outro.status_code, outro.json()["detail"]["code"]) == (409, "idempotency_conflito")
    sem = await client.post(LANCAR, json=corpo)
    assert (sem.status_code, sem.json()["detail"]["code"]) == (422, "idempotency_key")


async def test_reenvio_com_a_conta_sendo_excluida_nao_diz_que_lancou(db, admin, fornecedor):
    """A conta da chave sem nenhum pedido (solta no mesmo instante): recusa, não um 201 de R$ 0."""
    conta = FinanceiroConta(id=uuid4())
    with pytest.raises(HTTPException) as e:
        await regras._resposta(db, conta)
    assert (e.value.status_code, e.value.detail["code"]) == (409, "conta_excluida")


async def test_pedidos_demais_com_a_frase_da_tela(client, db, admin, fornecedor):
    r = await client.post(PREVIA, json={"pedidos": [_ref(str(n)) for n in range(1, 1002)]})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "pedidos_demais",
        "message": "Marque até 1000 pedidos por vez.",
    }


def test_o_historico_chama_os_campos_pelo_nome_da_tela():
    campos = [c.name for c in DevolucaoPedidoFinanceiro.__table__.columns]
    assert not [
        c for c in campos if "bling" in nome_campo(c, "devolucao_pedido_financeiro").lower()
    ]


async def test_chamado_reaberto_antes_de_lancar_recusa(client, db, admin, fornecedor):
    ch = _chamado("301601", resolvido=True)
    await _gravar(db, _pedido("301601", PROBLEMAS), _peca("301601"), ch)
    ok = await client.post(PREVIA, json={"pedidos": [_ref("301601")]})
    assert (ok.status_code, ok.json()["total"]) == (200, 12.0)
    ch.resolvido = False  # reaberto com a janela aberta
    await db.commit()

    r = await _lancar(client, _corpo(fornecedor, "301601", total=12))

    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "espera_chamado"
    assert r.json()["detail"]["message"] == (
        "Paga depois que o chamado for encerrado. Pedido 2612301601."
    )
    assert await _nada_gravado(db)


async def test_situacao_mudou_com_a_janela_aberta_recusa(client, db, admin, fornecedor):
    pedido = _pedido("301701")
    await _gravar(db, pedido, _peca("301701"))
    assert (await client.post(PREVIA, json={"pedidos": [_ref("301701")]})).status_code == 200
    pedido.situacao = "83956"  # Perdimento
    await db.commit()

    r = await _lancar(client, _corpo(fornecedor, "301701"))
    inventado = await _lancar(
        client, {**_corpo(fornecedor), "pedidos": [_ref("301701", 999), _ref("777777")]}
    )

    for resposta in (r, inventado):
        assert resposta.status_code == 409
        assert resposta.json()["detail"]["code"] == "fora_da_lista"
    assert r.json()["detail"]["message"] == (
        "Este pedido não está mais na Devolução: atualize a lista. Pedido 301701."
    )
    assert await _nada_gravado(db)


async def test_o_total_que_mudou_e_o_fornecedor_errado_nao_gravam(client, db, admin, fornecedor):
    # M-1099 (18/12/2026): o Cliente virou Parceiro, e o parceiro INATIVO vale na junção (basta
    # existir); o errado é o que não existe.
    cliente = FinanceiroAgente(papel="cliente", nome=f"Cliente {uuid4().hex[:6]}", ativo=False)
    await _gravar(db, cliente, _pedido("301801"), _peca("301801"))
    await financeiro_regras.gravar(db, "devolucao", {"valor_pedido": 15}, admin)
    await db.commit()

    mudou = await _lancar(client, _corpo(fornecedor, "301801", total=12))
    errado = await _lancar(client, _corpo(SimpleNamespace(id=uuid4()), "301801", total=15))

    assert (mudou.status_code, mudou.json()["detail"]["code"]) == (409, "total_mudou")
    assert (errado.status_code, errado.json()["detail"]["code"]) == (422, "agente_invalido")
    # a frase que a janela mostra
    assert errado.json()["detail"]["message"] == (
        "Escolha um parceiro de Cadastros › Financeiro › Parceiro."
    )
    assert await _nada_gravado(db)
    assert (await _lancar(client, _corpo(cliente, "301801", total=15))).status_code == 201


async def test_excluir_a_conta_solta_os_pedidos(client, db, admin, fornecedor):
    await _gravar(db, _pedido("301901"), _peca("301901"), _pedido("301902"), _peca("301902"))
    conta = (await _lancar(client, _corpo(fornecedor, "301901", "301902"))).json()["conta_id"]
    assert await _estado(client, "301901") == "lancado"

    assert (await client.delete(f"/api/financeiro/contas/pagar/{conta}")).status_code == 204

    assert set((await _estados(client)).values()) == {"pode"}
    assert await _nada_gravado(db)
    assert (await _lancar(client, _corpo(fornecedor, "301901"))).status_code == 201


async def test_devolucao_excluida_e_lancada_de_novo_nao_e_paga_outra_vez(
    client, db, admin, fornecedor
):
    """A lixeira tira as peças, não a marca do pedido: a mesma devolução refeita continua paga."""
    await _gravar(db, _pedido("301801"), _peca("301801"))
    assert (await _lancar(client, _corpo(fornecedor, "301801"))).status_code == 201
    peca = (await client.get(ROTA)).json()["itens"][0]["id"]
    r = await client.delete(f"/api/devolutions/{peca}")
    assert r.status_code in (200, 204), r.text
    assert await _estado(client, "301801") is None

    await _gravar(db, _peca("301801"))

    assert await _estado(client, "301801") == "lancado"
    r = await _lancar(client, _corpo(fornecedor, "301801"))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_lancado")
    assert len(await _contas(db)) == 1


async def test_erro_no_meio_nao_deixa_conta_sozinha(client, db, admin, fornecedor, monkeypatch):
    """A conta nasce antes das linhas: se a ligação falha, a conta volta junto."""
    await _gravar(db, _pedido("302001"), _peca("302001"))

    async def _quebra(*_a, **_k):
        raise RuntimeError("caiu")

    monkeypatch.setattr(regras, "_resposta", _quebra)
    with pytest.raises(RuntimeError):
        await _lancar(client, _corpo(fornecedor, "302001"))
    assert await _nada_gravado(db)


# ================================================================ dois ao mesmo tempo


async def test_dois_lancamentos_ao_mesmo_tempo_uma_conta_so(client, db, admin, fornecedor):
    """Duas pessoas, chaves diferentes, os mesmos pedidos em ordem trocada: uma lança, a outra
    recebe 409; nenhuma trava a outra para sempre."""
    numeros = [f"30210{i}" for i in range(6)]
    for n in numeros:
        db.add_all([_pedido(n), _peca(n)])
    await db.commit()

    respostas = await asyncio.wait_for(
        asyncio.gather(
            _lancar(client, _corpo(fornecedor, *numeros)),
            _lancar(client, _corpo(fornecedor, *reversed(numeros))),
            _lancar(client, _corpo(fornecedor, numeros[3])),
        ),
        30,
    )

    ok = [r for r in respostas if r.status_code == 201]
    nao = [r for r in respostas if r.status_code == 409]
    assert len(ok) + len(nao) == 3 and ok
    assert {r.json()["detail"]["code"] for r in nao} == {"ja_lancado"}
    contas = await _contas(db)
    linhas = (await db.scalars(select(DevolucaoPedidoFinanceiro))).all()
    # Cada pedido uma vez só, e a soma das contas é a das linhas.
    assert len({(x.pedido_bling, x.bling_id) for x in linhas}) == len(linhas)
    assert sum(c.valor for c in contas) == sum(x.valor for x in linhas)
    assert len(contas) == len(ok)


async def test_o_segundo_espera_a_trava_do_pedido_e_ve_o_primeiro(client, db, admin, fornecedor):
    """A prova da trava: com o pedido preso por outra gravação (a mesma trava do Salvar da janela
    da devolução), o lançar espera; quando ela termina, confere a situação NOVA."""
    from app.services import devolucao_pecas

    await _gravar(db, _pedido("302201"), _peca("302201"))
    async with app_db.SessionLocal() as outra:
        await devolucao_pecas._lock(outra, "302201")
        lancando = asyncio.create_task(_lancar(client, _corpo(fornecedor, "302201")))
        await asyncio.sleep(0.5)
        assert not lancando.done()
        await outra.execute(
            text(
                f'UPDATE "{get_settings().database_schema}".bling_orders SET situacao = :s'
                " WHERE numero = '302201'"
            ),
            {"s": MANUTENCAO},
        )
        await outra.commit()
    r = await asyncio.wait_for(lancando, 15)

    assert (r.status_code, r.json()["detail"]["code"]) == (409, "espera_manutencao")
    assert await _nada_gravado(db)


async def test_o_mesmo_clique_duas_vezes_ao_mesmo_tempo(client, db, admin, fornecedor):
    await _gravar(db, _pedido("302301"), _peca("302301"))
    chave, corpo = uuid4().hex, _corpo(fornecedor, "302301")

    a, b = await asyncio.wait_for(
        asyncio.gather(_lancar(client, corpo, chave), _lancar(client, corpo, chave)), 30
    )

    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json() == b.json()
    assert len(await _contas(db)) == 1


async def test_a_chave_unica_da_tabela_e_a_ultima_defesa(
    client, db, admin, fornecedor, monkeypatch
):
    """Mesmo sem a leitura ver a linha, o banco não aceita o pedido em duas contas: 409."""
    await _gravar(db, _pedido("302401"), _peca("302401"))
    assert (await _lancar(client, _corpo(fornecedor, "302401"))).status_code == 201

    async def _nao_ve(_s, _p):
        return None

    monkeypatch.setattr(regras, "_por_o_financeiro", _nao_ve)
    r = await _lancar(client, _corpo(fornecedor, "302401"))

    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_lancado")
    assert len(await _contas(db)) == 1


# ================================================================ as peças puras


def test_descricao_do_pedido():
    assert regras.descricao_do_pedido(["A", "B", " B ", None, ""]) == "A · 2x B"
    assert regras.descricao_do_pedido([None, "  "]) is None


def test_observacao_cabe_na_conta():
    def pedido(i: int) -> regras.Pedido:
        return regras.Pedido(numero=str(i), bling_id=i, situacao=545902, numeroloja=f"{i:018d}")

    um = regras.observacao_da_conta([pedido(7)])
    assert um == f"Devolução · 1 pedido · {7:018d}"
    muitos = regras.observacao_da_conta([pedido(i) for i in range(1000)])
    assert len(muitos) <= financeiro_lancar.OBSERVACAO_MAX
    citados = muitos.count(",") + 1
    assert muitos.endswith(f" e mais {1000 - citados}") and citados > 90


# ================================================================ a migration 0650


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0650", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = get_settings().database_schema
    return mod


async def _passo(db, funcao):
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            return funcao()

    conn = await db.connection()
    r = await conn.run_sync(_rodar)
    await db.commit()
    return r


def test_0650_uma_ponta_so():
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    scripts = ScriptDirectory.from_config(cfg)
    pontas = scripts.get_heads()
    assert len(pontas) == 1, pontas
    na_corrente = {r.revision for r in scripts.walk_revisions("base", pontas[0])}
    assert "0650_devolucao_pedido_financeiro" in na_corrente


async def _estrutura(db) -> dict[str, list]:
    schema, tabela = get_settings().database_schema, "devolucao_pedido_financeiro"
    consultas = {
        "colunas": "SELECT column_name, data_type, is_nullable, column_default,"
        " numeric_precision, numeric_scale FROM information_schema.columns"
        " WHERE table_schema = :s AND table_name = :t ORDER BY column_name",
        "regras": "SELECT conname, pg_get_constraintdef(c.oid) FROM pg_constraint c"
        " JOIN pg_class r ON r.oid = c.conrelid JOIN pg_namespace n ON n.oid = r.relnamespace"
        " WHERE n.nspname = :s AND r.relname = :t AND c.contype <> 'n' ORDER BY conname",
        "indices": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
        " AND tablename = :t ORDER BY indexname",
        "gatilhos": "SELECT tgname, pg_get_triggerdef(g.oid) FROM pg_trigger g"
        " JOIN pg_class r ON r.oid = g.tgrelid JOIN pg_namespace n ON n.oid = r.relnamespace"
        " WHERE n.nspname = :s AND r.relname = :t AND NOT g.tgisinternal ORDER BY tgname",
    }
    out = {}
    for nome, sql in consultas.items():
        linhas = (await db.execute(text(sql), {"s": schema, "t": tabela})).all()
        out[nome] = [tuple(x) for x in linhas]
    await db.commit()
    return out


async def test_0650_igual_ao_modelo_com_a_carga_e_desce(db, capsys):
    """A tabela da migration é a do modelo; a carga marca os de antes de 01/12 (de qualquer
    situação), não marca os de dezembro nem o número sem pedido, e rodar de novo não muda nada."""
    mod = _carregar()
    do_modelo = await _estrutura(db)
    fim_de_novembro = datetime(2026, 12, 1, 2, 59, 59, tzinfo=UTC)  # 30/11 23:59:59 em Brasília
    virada = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)  # 01/12 00:00 em Brasília
    nov = {"data": datetime(2026, 5, 1, tzinfo=UTC)}
    maio = datetime(2026, 5, 29, tzinfo=UTC)
    await _gravar(
        db,
        _pedido("303001", RESOLVIDO, **nov),
        _peca("303001", created_at=fim_de_novembro),
        _peca("303001", created_at=virada),  # a 2ª peça em dezembro: vale o 1º lançamento
        _pedido("303002", "83957", **nov),  # ainda em Aguardando Devolução: também
        _peca("303002", created_at=fim_de_novembro),
        _pedido("303003", MANUTENCAO, **nov),
        _peca("303003", created_at=maio),  # só antes de junho: marcado, mas fora da lista
        _pedido("303004", PROBLEMAS, **nov),
        _peca("303004", created_at=fim_de_novembro),
        _pedido("303005", RESOLVIDO, **nov),
        _peca("303005", created_at=virada),  # dezembro: não
        _peca("303006", created_at=fim_de_novembro),  # número que o espelho não tem
        _peca("", pedido_bling=None, created_at=fim_de_novembro),  # sem número
        # O mesmo número em dois anos: cada um pelo seu 1º lançamento.
        _pedido("303007", bling_id=71, data=datetime(2026, 5, 1, tzinfo=UTC)),
        _pedido("303007", bling_id=72, data=datetime(2026, 12, 2, tzinfo=UTC)),
        _peca("303007", created_at=fim_de_novembro),
        _peca("303007", created_at=DEZ),
    )
    await _passo(db, mod.downgrade)
    capsys.readouterr()

    await _passo(db, mod.upgrade)

    assert await _estrutura(db) == do_modelo
    linhas = (
        await db.scalars(
            select(DevolucaoPedidoFinanceiro).order_by(DevolucaoPedidoFinanceiro.pedido_bling)
        )
    ).all()
    assert [(x.pedido_bling, x.bling_id, x.pecas) for x in linhas] == [
        ("303001", _bid("303001"), 2),
        ("303002", _bid("303002"), 1),
        ("303003", _bid("303003"), 1),
        ("303004", _bid("303004"), 1),
        ("303007", 71, 1),
    ]
    assert {x.finalizado_motivo for x in linhas} == {MOTIVO_ATE_30_11}
    assert all(x.financeiro_conta_id is None and x.finalizado_sem_conta_em for x in linhas)
    assert capsys.readouterr().out.strip() == (
        "[0650 devolucao] finalizados sem conta: 5 pedido(s) agora, 5 no total; na lista da aba"
        " (desde 01/06/2026): 3 pedido(s) e 4 peça(s) (Resolvido 2, Manutenção 0, Problemas 1);"
        " número sem pedido no espelho (não marcado): 1; peça sem número até 30/11 (não marcada): 1"
    )

    antes = {(x.id, x.updated_at) for x in linhas}
    conn = await db.connection()
    assert await conn.run_sync(mod.carregar) == 0  # rodar de novo não muda nada
    await db.commit()
    depois = (
        await db.scalars(
            select(DevolucaoPedidoFinanceiro).execution_options(populate_existing=True)
        )
    ).all()
    assert {(x.id, x.updated_at) for x in depois} == antes


async def test_0650_nao_desce_com_conta_lancada(client, db, admin, fornecedor):
    mod = _carregar()
    await _gravar(db, _pedido("303101"), _peca("303101"))
    assert (await _lancar(client, _corpo(fornecedor, "303101"))).status_code == 201

    with pytest.raises(RuntimeError, match="conta a pagar"):
        await _passo(db, mod.downgrade)
    await db.rollback()
    await db.refresh(admin)

    assert await _estado(client, "303101") == "lancado"


async def test_conta_ou_finalizado_nunca_os_dois(db, fornecedor):
    conta = FinanceiroConta(tipo="pagar", agente_id=fornecedor.id, vencimento=DEZ.date(), valor=12)
    await _gravar(db, conta)
    base = {"pedido_bling": "303201", "bling_id": 1}
    finalizado = {"finalizado_sem_conta_em": DEZ, "finalizado_motivo": "x"}
    lancado = {"financeiro_conta_id": conta.id, "lancado_em": DEZ, "valor": 12}
    for errado in (
        {},  # nenhum dos dois
        {**finalizado, **lancado},
        {"financeiro_conta_id": conta.id},  # conta sem data nem valor
        {"finalizado_sem_conta_em": DEZ},  # finalizado sem motivo
    ):
        db.add(DevolucaoPedidoFinanceiro(**base, **errado))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()
