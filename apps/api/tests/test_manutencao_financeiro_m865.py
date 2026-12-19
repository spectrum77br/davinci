"""M-865 (Prévia 153, parte D, 14/12/2026): o Financeiro da Pedidos › Manutenção.

- a regra por tabela (GET/PUT /api/financeiro/regras/{tabela}): padrão sem gravar, validação, só
  administrador, duas pessoas ao mesmo tempo, o Histórico;
- o cálculo de cada peça (puro) e o exemplo do pedido: 1 dia e 6 dias no prazo, 66 fora, total 10;
- a prévia não grava; o lançar cria UMA conta a pagar e liga as peças;
- é dinheiro: peça nunca em duas contas (2 vezes, 2 abas ao mesmo tempo, 2 cliques com a mesma
  chave); recusa = nada gravado; o total que a pessoa não viu não é lançado;
- excluir a devolução de uma peça já paga é recusado em todas as lixeiras;
- excluir a conta (uma ou várias) solta as peças e limpa a data; mudar o Valor não quebra nada;
- a lista (M-866): o que pode, o que foi lançado, e nada disso para quem não é administrador;
- a migration 0649 sobe igual ao modelo e desce (e para se houver peça lançada).

Só dados FALSOS.
"""

# ruff: noqa: S608

from __future__ import annotations

import asyncio
import importlib.util
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text, update

from app.config import get_settings
from app.models import (
    Base,
    BlingOrder,
    CentroCusto,
    Chamado,
    Company,
    ConfiguracaoSegura,
    Devolution,
    HistoricoAlteracao,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.routers.devolutions import _trava_do_remover
from app.security.jwt import issue_session_token
from app.services import erp_acesso, financeiro_lancar, financeiro_regras
from app.services import manutencao_financeiro as svc
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests import financeiro_categoria_apoio as cat_apoio

REGRAS = "/api/financeiro/regras"
LISTA = "/api/pedidos-venda/manutencao"
ROTA = f"{LISTA}/financeiro"
CONTAS = "/api/financeiro/contas/pagar"
BRT = financeiro_lancar.BRASILIA
PADRAO = {"prazo_dias": 30, "no_prazo": 10, "fora_prazo": 10}
CSV = "Código;Descrição;Tipo;Situação;Custo inicial\ndg009;Uranyx S7 32.256;simple;active;860,00"


def _brt(dia: int, mes: int, hora: int = 0, minuto: int = 0) -> datetime:
    return datetime(2026, mes, dia, hora, minuto, tzinfo=BRT)


FIM = _brt(14, 12, 15)


@pytest.fixture(autouse=True)
def _estoque(monkeypatch):
    async def _buscar(transport=None):
        return CSV

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _buscar)


@pytest.fixture(autouse=True)
async def _limpar(db):
    async def limpar():
        await db.rollback()
        for modelo in (
            Chamado,
            Devolution,
            BlingOrder,
            FinanceiroConta,
            FinanceiroAgente,
            CentroCusto,
        ):
            await db.execute(delete(modelo))
        await db.execute(
            delete(ConfiguracaoSegura).where(ConfiguracaoSegura.chave.like("financeiro_regras:%"))
        )
        await db.commit()

    await limpar()
    yield
    await limpar()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN, email="dona@davinci-test.com")
    auth_as(u)
    return SimpleNamespace(id=u.id, nome="—", email=u.email)


@pytest.fixture
async def fornecedor(db) -> SimpleNamespace:
    a = FinanceiroAgente(papel="fornecedor", nome="fornecedor teste")
    db.add_all([a, CentroCusto(nome="Celular"), CentroCusto(nome="Eletro")])
    await db.commit()
    return SimpleNamespace(id=a.id)


def _peca(pedido: str, entrada: datetime, fim: datetime | None = FIM, **kw) -> Devolution:
    base = {
        "conta": "Shopee ATV",
        "condicao_produto": "Manutenção",
        "quantidade": 1,
        "sku": "dg009",
        "produtos": "texto da devolução",
        "pedido_bling": f"9{pedido[-5:]}",
        "pedido_marketplace": pedido,
        "created_at": entrada,
        # M-862: quando a peça entrou em Manutenção (sem isto, o modelo grava a hora de agora).
        "manutencao_entrou_em": entrada,
    }
    if fim is not None:
        base |= {
            "manutencao_destino": "Usado",
            "estoque_status": "ok",
            "data_devolvido_estoque": fim,
            "manutencao_finalizada_em": fim,
        }
    return Devolution(**{**base, **kw})


async def _gravar(db, *pecas: Devolution) -> list[str]:
    db.add_all(pecas)
    await db.commit()
    return [str(p.id) for p in pecas]


async def _exemplo(db) -> list[str]:
    """As 3 peças do texto da M-865, finalizadas em 14/12."""
    return await _gravar(
        db,
        _peca("261202TN8HRFUS", _brt(12, 12, 19, 16)),
        _peca("587417757030843409", _brt(7, 12, 15, 28), produtos="Uranyx WP60", sku="dg011"),
        _peca(
            "2000018509205724", _brt(9, 10, 14, 40), produtos="airfryer vidro", sku="dg012",
            tecnico="Ozarias",
        ),
    )


def _corpo(ids, agente, **kw) -> dict:
    return {"ids": ids, "agente_id": str(agente.id), "vencimento": "2026-12-20", **kw}


def _chave(c: str | None = None) -> dict[str, str]:
    return {"Idempotency-Key": c or f"tela-{uuid4()}"}


def _recusa(r, status: int, code: str) -> str:
    assert r.status_code == status, r.text
    d = r.json()["detail"]
    assert d["code"] == code, r.text
    assert d["message"], "a tela do ERP lê `message`"
    return d["message"]


async def _contas(db) -> list[FinanceiroConta]:
    q = select(FinanceiroConta).execution_options(populate_existing=True)
    return list((await db.scalars(q)).all())


async def _ligadas(db) -> dict[str, UUID | None]:
    linhas = (await db.execute(select(Devolution.id, Devolution.financeiro_conta_id))).all()
    return {str(i): c for i, c in linhas}


async def _datas(db) -> set[datetime | None]:
    return set((await db.scalars(select(Devolution.financeiro_lancado_em))).all())


# ================================================================ a regra por tabela


async def test_regra_padrao_sem_gravar(client, admin, db):
    r = await client.get(f"{REGRAS}/manutencao")
    assert (r.status_code, r.json()) == (200, {"tabela": "manutencao", "regra": PADRAO})
    r = await client.get(f"{REGRAS}/devolucao")
    assert r.json() == {"tabela": "devolucao", "regra": {"valor_pedido": 12}}
    n = await db.scalar(
        select(func.count()).where(ConfiguracaoSegura.chave.like("financeiro_regras:%"))
    )
    assert n == 0, "ler não grava o padrão"
    # M-1105: nem cria a linha da Regra de lançamento.
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 0
    assert await financeiro_regras.ler(db, "manutencao") == {
        "prazo_dias": 30, "no_prazo": Decimal("10.00"), "fora_prazo": Decimal("10.00"),
    }


async def test_regra_grava_o_numero_exato_e_cada_tabela_tem_a_sua(client, admin, db):
    nova = {"prazo_dias": 15, "no_prazo": 12.5, "fora_prazo": 0}
    r = await client.put(f"{REGRAS}/manutencao", json=nova)
    assert (r.status_code, r.json()) == (200, {"tabela": "manutencao", "regra": nova})
    assert (await client.get(f"{REGRAS}/manutencao")).json()["regra"] == nova
    assert (await client.get(f"{REGRAS}/devolucao")).json()["regra"] == {"valor_pedido": 12}
    # M-1105: a regra mora na Regra de lançamento (a junção "manutencao").
    row = await db.get(FinanceiroJuncao, "manutencao", populate_existing=True)
    assert row.regra == {"prazo_dias": 15, "no_prazo": "12.50", "fora_prazo": "0.00"}
    assert (row.atualizado_por, row.nome, row.empresa_origem) == (
        admin.nome,
        "Manutenção",
        "escolher",
    )
    assert await db.get(ConfiguracaoSegura, "financeiro_regras:manutencao") is None
    # A 2ª gravação escreve por cima (uma linha só).
    r = await client.put(f"{REGRAS}/manutencao", json=PADRAO)
    assert r.json()["regra"] == PADRAO
    r = await client.put(f"{REGRAS}/devolucao", json={"valor_pedido": "12.34"})
    assert r.json()["regra"] == {"valor_pedido": 12.34}


@pytest.mark.parametrize(
    "corpo",
    [
        None, [], "x", {}, {"prazo_dias": 30}, {**PADRAO, "outro": 1}, {**PADRAO, "no_prazo": None},
        *({**PADRAO, "prazo_dias": v} for v in (0, -1, 1.5, "30", True, 3651)),
        *(
            {**PADRAO, "no_prazo": v}
            for v in (-0.01, 10.005, "abc", "", True, "NaN", "Infinity", 1e12, [10], "1e-9")
        ),
    ],
)
async def test_regra_recusa_e_nao_grava(client, admin, db, corpo):
    r = await client.put(f"{REGRAS}/manutencao", json=corpo)
    _recusa(r, 422, "regra_invalida")
    assert await db.get(ConfiguracaoSegura, "financeiro_regras:manutencao") is None
    assert await db.get(FinanceiroJuncao, "manutencao") is None


async def test_regra_de_tabela_desconhecida(client, admin):
    _recusa(await client.get(f"{REGRAS}/outra"), 404, "tabela_desconhecida")
    _recusa(await client.put(f"{REGRAS}/outra", json={}), 404, "tabela_desconhecida")


async def test_regra_duas_pessoas_ao_mesmo_tempo_na_primeira_vez(client, admin, db):
    rs = await asyncio.gather(
        *(client.put(f"{REGRAS}/devolucao", json={"valor_pedido": v}) for v in (11, 12, 13, 14))
    )
    assert [r.status_code for r in rs] == [200] * 4
    n = await db.scalar(
        select(func.count()).where(FinanceiroJuncao.chave == "devolucao")
    )
    assert n == 1
    assert (await db.get(FinanceiroJuncao, "devolucao")).regra["valor_pedido"] in {
        "11.00", "12.00", "13.00", "14.00"
    }


async def test_so_administrador(client, db, make_user, auth_as, fornecedor):
    ids = await _exemplo(db)
    tudo = {"view": True, "edit": True, "delete": True}
    auth_as(
        await make_user(
            role=UserRole.USER,
            permissions=dict.fromkeys(
                ("erp_pedidos", "pedidos_manutencao", "faturas", "financeiro_consorcio"), tudo
            ),
        )
    )
    for r in (
        await client.get(f"{REGRAS}/manutencao"),
        await client.put(f"{REGRAS}/manutencao", json=PADRAO),
        await client.post(f"{ROTA}/previa", json={"ids": ids}),
        await client.post(ROTA, json=_corpo(ids, fornecedor), headers=_chave()),
    ):
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "admin_only"
    assert await _contas(db) == []
    assert set((await _ligadas(db)).values()) == {None}


# ================================================================ o cálculo


@pytest.mark.parametrize(
    ("entrada", "dias", "situacao", "valor"),
    [
        (_brt(12, 12, 19, 16), 1, "No prazo", 10),
        (_brt(7, 12, 15, 28), 6, "No prazo", 10),
        (_brt(9, 10, 14, 40), 66, "Fora do prazo", -10),
        (FIM - timedelta(days=30), 30, "No prazo", 10),  # no limite ainda é no prazo
        (FIM - timedelta(days=31) + timedelta(seconds=1), 30, "No prazo", 10),
        (FIM - timedelta(days=31), 31, "Fora do prazo", -10),
        (FIM, 0, "No prazo", 10),
        (FIM + timedelta(hours=5), 0, "No prazo", 10),  # nunca dias negativos
        (_brt(12, 12, 19, 16).astimezone(UTC), 1, "No prazo", 10),
    ],
)
def test_calculo_da_peca(entrada, dias, situacao, valor):
    regra = financeiro_regras.padrao("manutencao")
    assert svc.calcular(entrada, FIM, regra) == svc.Calculo(dias, situacao, Decimal(valor))


def test_observacao_cabe_na_janela_de_contas():
    f = financeiro_lancar.observacao
    assert f("Manutenção · 1 peça", ["A"]) == "Manutenção · 1 peça · pedido A"
    assert f("Manutenção · 3 peças", ["A", "B", "A"]) == "Manutenção · 3 peças · pedidos A, B"
    assert f("Manutenção · 2 peças", ["", " "]) == "Manutenção · 2 peças"
    grande = f("Manutenção · 500 peças", [f"2000018509{i:06d}" for i in range(500)])
    assert len(grande) <= 2000
    assert grande.endswith(" e mais 392"), grande[-40:]


# ================================================================ a prévia


async def test_previa_do_exemplo_do_pedido(client, admin, db, fornecedor):
    ids = await _exemplo(db)
    r = await client.post(f"{ROTA}/previa", json={"ids": ids})
    assert r.status_code == 200, r.text
    c = r.json()
    assert (c["total"], c["centro_custo"], c["regra"]) == (10, "Celular", PADRAO)
    assert [x["id"] for x in c["linhas"]] == ids, "na ordem em que foram marcadas"
    assert [
        (x["pedido"], x["descricao"], x["tecnico"], x["dias"], x["situacao"], x["valor"])
        for x in c["linhas"]
    ] == [
        ("261202TN8HRFUS", "Uranyx S7 32.256", None, 1, "No prazo", 10),
        ("587417757030843409", "Uranyx WP60", None, 6, "No prazo", 10),
        ("2000018509205724", "airfryer vidro", "Ozarias", 66, "Fora do prazo", -10),
    ]
    assert datetime.fromisoformat(c["linhas"][0]["entrada"]) == _brt(12, 12, 19, 16)
    assert datetime.fromisoformat(c["linhas"][0]["finalizado"]) == FIM
    assert await _contas(db) == []
    assert await _datas(db) == {None}
    # A regra nova vale na hora.
    await client.put(
        f"{REGRAS}/manutencao", json={"prazo_dias": 5, "no_prazo": 12, "fora_prazo": 7.5}
    )
    c = (await client.post(f"{ROTA}/previa", json={"ids": ids})).json()
    assert ([x["valor"] for x in c["linhas"]], c["total"]) == ([12, -7.5, -7.5], -3)


async def test_linha_antiga_finalizada_na_devolucao_usa_a_data_da_lista(client, admin, db):
    """Finalizada antes do botão Finalizar: sem manutencao_finalizada_em, vale a data da coluna
    Finalizado (a entrada no estoque)."""
    (id_,) = await _gravar(
        db, _peca("P1", _brt(1, 12, 10), _brt(5, 12, 9), manutencao_finalizada_em=None)
    )
    c = (await client.post(f"{ROTA}/previa", json={"ids": [id_]})).json()
    assert c["linhas"][0]["dias"] == 3
    assert datetime.fromisoformat(c["linhas"][0]["finalizado"]) == _brt(5, 12, 9)


async def test_dias_contam_da_entrada_em_manutencao(client, admin, db):
    """A coluna Data da tela (M-862) é a que vale; a linha sem ela (gravada pela versão anterior
    entre a migração e a troca do programa), o created_at."""
    (id_,) = await _gravar(
        db, _peca("P1", _brt(1, 10), _brt(5, 12, 9), manutencao_entrou_em=_brt(1, 12, 10))
    )

    async def dias():
        (linha,) = (await client.post(f"{ROTA}/previa", json={"ids": [id_]})).json()["linhas"]
        return linha["dias"], datetime.fromisoformat(linha["entrada"])

    assert await dias() == (3, _brt(1, 12, 10))
    await db.execute(
        update(Devolution).where(Devolution.id == UUID(id_)).values(manutencao_entrou_em=None)
    )
    await db.commit()
    assert await dias() == (65, _brt(1, 10))


async def test_centro_de_custo_so_quando_e_um_so(client, admin, db, fornecedor):
    a, b, c = await _gravar(
        db,
        _peca("P1", _brt(12, 12)),
        _peca("P2", _brt(12, 12), sku="uaf001m1.110"),
        _peca("P3", _brt(12, 12), sku="semcentro"),
    )

    async def centro(*ids):
        return (await client.post(f"{ROTA}/previa", json={"ids": ids})).json()["centro_custo"]

    assert (await centro(a), await centro(b)) == ("Celular", "Eletro")
    assert await centro(a, b) is None
    assert await centro(a, c) is None, "uma sem centro: não adivinha"


# ================================================================ lançar


async def test_lanca_uma_conta_e_liga_as_pecas(client, admin, db, fornecedor):
    ids = await _exemplo(db)
    r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=10), headers=_chave())
    assert r.status_code == 201, r.text
    saida = r.json()
    (conta,) = await _contas(db)
    assert saida == {
        "conta_id": str(conta.id),
        "lancado_em": saida["lancado_em"],
        "total": 10,
        "linhas": 3,
    }
    assert (conta.tipo, conta.valor, conta.origem) == ("pagar", Decimal("10.00"), "manutencao")
    assert (conta.agente_id, conta.vencimento) == (fornecedor.id, date(2026, 12, 20))
    assert conta.emissao == datetime.now(BRT).date()
    assert (conta.parcela_tipo, conta.grupo_id, conta.created_by) == ("so_conta", None, admin.id)
    centro = await db.get(CentroCusto, conta.centro_custo_id)
    assert centro.nome == "Celular"
    assert conta.observacao == (
        "Manutenção · 3 peças · pedidos 261202TN8HRFUS, 587417757030843409, 2000018509205724"
    )
    assert set((await _ligadas(db)).values()) == {conta.id}
    assert await _datas(db) == {datetime.fromisoformat(saida["lancado_em"])}
    # A conta aparece na Financeiro › Contas › Pagar, com a Parcela "—".
    (na_tela,) = (await client.get(CONTAS)).json()
    assert (na_tela["agente"], na_tela["valor"], na_tela["parcela"]) == (
        "fornecedor teste", "10.00", "—",
    )


async def test_m1107_pela_porta_com_o_centro_das_pecas(client, admin, db, fornecedor):
    """M-1107: a conta sai pela porta única — o centro o das peças (não o da regra), a emissão de
    hoje e o Mês de referência dela; sem origem_id (segue pela devolutions). M-1121 (19/12/2026):
    SEM empresa e SEM categoria, mesmo com a linha antiga da Regra de lançamento ainda
    preenchida."""
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido="m1107-manut")
    categoria = FinanceiroCategoria(
        nome="m1107 manutenção", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    outro = CentroCusto(nome="Centro M1107 da regra")
    db.add_all([empresa, categoria, outro])
    await db.flush()
    emp, cat = empresa.id, categoria.id
    db.add(
        FinanceiroJuncao(
            chave="manutencao",
            nome="Manutenção",
            regra={},
            empresa_origem="escolher",
            empresa_padrao_id=emp,
            categoria_id=cat,
            centro_custo_id=outro.id,
        )
    )
    await db.commit()
    try:
        ids = await _exemplo(db)
        r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=10), headers=_chave())
        assert r.status_code == 201, r.text
        (conta,) = await _contas(db)
        hoje = datetime.now(BRT).date()
        centro = await db.get(CentroCusto, conta.centro_custo_id)
        assert (conta.company_id, conta.categoria_id, centro.nome) == (None, None, "Celular")
        assert (conta.emissao, conta.competencia, conta.origem, conta.origem_id) == (
            hoje,
            hoje.replace(day=1),
            "manutencao",
            None,
        )
    finally:
        await db.rollback()
        await db.execute(delete(FinanceiroJuncao))
        await db.execute(update(Devolution).values(financeiro_conta_id=None))
        await db.execute(delete(FinanceiroConta))
        await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.id == cat))
        await db.commit()


async def test_lancar_de_novo_e_recusado(client, admin, db, fornecedor):
    ids = await _exemplo(db)
    assert (
        await client.post(ROTA, json=_corpo(ids[:1], fornecedor), headers=_chave())
    ).status_code == 201
    r = await client.post(ROTA, json=_corpo(ids, fornecedor), headers=_chave())
    frase = _recusa(r, 409, "ja_lancada")
    assert frase == "Peça já lançada no Financeiro. Pedido 261202TN8HRFUS."
    _recusa(await client.post(f"{ROTA}/previa", json={"ids": ids}), 409, "ja_lancada")
    ligadas = await _ligadas(db)
    assert len(await _contas(db)) == 1
    assert [ligadas[i] is not None for i in ids] == [True, False, False], "nada pela metade"


async def test_mesma_chave_uma_conta_so(client, admin, db, fornecedor):
    ids = await _exemplo(db)
    chave = _chave()
    um = await client.post(ROTA, json=_corpo(ids, fornecedor, total=10), headers=chave)
    dois = await client.post(ROTA, json=_corpo(ids, fornecedor, total=10), headers=chave)
    assert (um.status_code, dois.status_code) == (201, 201)
    assert um.json() == dois.json()
    (conta,) = await _contas(db)
    # A mesma chave com outro corpo: recusa.
    r = await client.post(ROTA, json=_corpo(ids[:1], fornecedor), headers=chave)
    _recusa(r, 409, "idempotency_conflito")
    # Alguém mudou o Valor em Contas: a repetição ainda devolve a mesma conta, sem criar outra.
    r = await client.patch(f"{CONTAS}/{conta.id}", json={"valor": "55.00", "observacao": "x"})
    assert r.status_code == 200, r.text
    r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=10), headers=chave)
    assert (r.status_code, r.json()["conta_id"], r.json()["total"]) == (201, str(conta.id), 55)
    assert len(await _contas(db)) == 1
    assert set((await _ligadas(db)).values()) == {conta.id}
    for h in ({}, {"Idempotency-Key": "curta"}, {"Idempotency-Key": "x" * 101}):
        _recusa(
            await client.post(ROTA, json=_corpo(ids, fornecedor), headers=h), 422, "idempotency_key"
        )


async def _esperando(db, quantos: int) -> None:
    async with asyncio.timeout(8):
        while True:
            await db.execute(text("SELECT pg_stat_clear_snapshot()"))
            n = await db.scalar(
                text("SELECT count(*) FROM pg_locks WHERE NOT granted AND locktype <> 'relation'")
            )
            if n >= quantos:
                return
            await asyncio.sleep(0.02)


async def test_dois_lancamentos_ao_mesmo_tempo(client, admin, db, fornecedor):
    """Duas abas, chaves diferentes, com uma peça em comum: uma conta sai, a outra é recusada
    inteira (nem as peças que eram só dela entram)."""
    ids = await _exemplo(db)
    trava = text("SELECT pg_advisory_xact_lock(hashtext(:k))")
    # O teste segura o pedido em comum até as duas chegarem nele: as duas leram a peça livre.
    await db.execute(trava, {"k": f"devolucao_pecas:9{'587417757030843409'[-5:]}"})
    tarefas = [
        asyncio.create_task(client.post(ROTA, json=_corpo(x, fornecedor), headers=_chave()))
        for x in (ids[:2], list(reversed(ids[1:])))
    ]
    try:
        await _esperando(db, 2)
    finally:
        await db.rollback()
    rs = await asyncio.gather(*tarefas)
    assert sorted(r.status_code for r in rs) == [201, 409], [r.text for r in rs]
    ganhou = next(r for r in rs if r.status_code == 201).json()
    _recusa(next(r for r in rs if r.status_code == 409), 409, "ja_lancada")
    (conta,) = await _contas(db)
    assert str(conta.id) == ganhou["conta_id"]
    ligadas = await _ligadas(db)
    assert ligadas[ids[1]] == conta.id
    assert sum(c is not None for c in ligadas.values()) == 2


async def test_dois_lancamentos_da_peca_sem_numero_do_sistema(client, admin, db, fornecedor):
    """Sem o número do pedido não há a trava do pedido: quem segura é a da linha."""
    (id_,) = await _gravar(db, _peca("P1", _brt(10, 12), pedido_bling=None))
    await db.execute(select(Devolution.id).where(Devolution.id == UUID(id_)).with_for_update())
    tarefas = [
        asyncio.create_task(client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave()))
        for _ in range(2)
    ]
    try:
        await _esperando(db, 2)
    finally:
        await db.rollback()
    rs = await asyncio.gather(*tarefas)
    assert sorted(r.status_code for r in rs) == [201, 409], [r.text for r in rs]
    assert len(await _contas(db)) == 1


async def test_muitos_lancamentos_juntos_sem_trava_cruzada(client, admin, db, fornecedor):
    """Oito envios das mesmas peças em ordens diferentes: uma conta, nenhum erro 500."""
    ids = await _exemplo(db)
    ordens = [ids, ids[::-1], ids[1:] + ids[:1], ids[2:] + ids[:2]] * 2
    rs = await asyncio.gather(
        *(client.post(ROTA, json=_corpo(x, fornecedor), headers=_chave()) for x in ordens)
    )
    assert sorted(r.status_code for r in rs) == [201] + [409] * 7, [r.text for r in rs]
    assert len(await _contas(db)) == 1


async def test_dois_cliques_com_a_mesma_chave_ao_mesmo_tempo(client, admin, db, fornecedor):
    ids = await _exemplo(db)
    chave = _chave()
    rs = await asyncio.gather(
        *(client.post(ROTA, json=_corpo(ids, fornecedor), headers=chave) for _ in range(5))
    )
    assert [r.status_code for r in rs] == [201] * 5, [r.text for r in rs]
    assert len({r.json()["conta_id"] for r in rs}) == 1
    assert len(await _contas(db)) == 1


async def test_recusas_sem_gravar_nada(client, admin, db, fornecedor):
    boa, aberta, resolvida = await _gravar(
        db,
        _peca("P1", _brt(12, 12)),
        _peca("P2", _brt(12, 12), None),
        _peca("P3", _brt(12, 12), condicao_produto="Novo"),
    )
    # M-1099 (18/12/2026): o Cliente virou Parceiro e vale aqui mesmo INATIVO (basta existir).
    cliente = FinanceiroAgente(papel="cliente", nome="cliente teste", ativo=False)
    db.add(cliente)
    await db.commit()

    async def lancar(ids, agente=fornecedor, **kw):
        return await client.post(ROTA, json=_corpo(ids, agente, **kw), headers=_chave())

    frase = _recusa(await lancar([boa, aberta]), 409, "nao_finalizada")
    assert frase == (
        "Só peça finalizada entra na conta: o serviço ainda não foi feito. Pedido P2."
    )
    _recusa(await lancar([boa, resolvida]), 409, "fora_da_manutencao")
    _recusa(await lancar([boa, str(uuid4())]), 404, "peca_nao_encontrada")
    _recusa(await lancar([]), 422, "sem_peca")
    assert _recusa(await lancar([boa], SimpleNamespace(id=uuid4())), 422, "agente_invalido") == (
        "Escolha um parceiro de Cadastros › Financeiro › Parceiro."
    )
    _recusa(await lancar([boa], vencimento="0026-12-20"), 422, "vencimento")
    _recusa(await lancar([boa], total=20), 409, "total_mudou")
    assert (await lancar([boa], vencimento="")).status_code == 422
    assert (await client.post(ROTA, json={"ids": ["x"]}, headers=_chave())).status_code == 422
    assert await _contas(db) == []
    assert set((await _ligadas(db)).values()) == {None}
    assert await _datas(db) == {None}
    assert (await lancar([boa], cliente)).status_code == 201


async def test_regra_mudou_com_a_janela_aberta_nao_lanca_o_que_ninguem_viu(
    client, admin, db, fornecedor
):
    ids = await _exemplo(db)
    visto = (await client.post(f"{ROTA}/previa", json={"ids": ids})).json()["total"]
    await client.put(f"{REGRAS}/manutencao", json={**PADRAO, "no_prazo": 12.34})
    chave = _chave()
    r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=visto), headers=chave)
    _recusa(r, 409, "total_mudou")
    assert await _contas(db) == []
    # O mesmo envio com o total novo (a chave não foi gasta: nada foi gravado).
    r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=14.68), headers=chave)
    assert (r.status_code, r.json()["total"]) == (201, 14.68)


@pytest.mark.parametrize(("no_prazo", "total"), [(0, -10), (10, 0)])
async def test_total_negativo_ou_zero(client, admin, db, fornecedor, no_prazo, total):
    ids = await _gravar(db, _peca("P1", _brt(12, 12)), _peca("P2", _brt(1, 10)))
    await client.put(f"{REGRAS}/manutencao", json={**PADRAO, "no_prazo": no_prazo})
    r = await client.post(ROTA, json=_corpo(ids, fornecedor, total=total), headers=_chave())
    assert (r.status_code, r.json()["total"]) == (201, total), r.text
    (conta,) = await _contas(db)
    assert conta.valor == Decimal(total)


async def test_peca_repetida_no_envio_conta_uma_vez(client, admin, db, fornecedor):
    (id_,) = await _gravar(db, _peca("P1", _brt(12, 12)))
    r = await client.post(ROTA, json=_corpo([id_, id_], fornecedor), headers=_chave())
    assert (r.json()["total"], r.json()["linhas"]) == (10, 1)


# ================================================================ a conta excluída


@pytest.mark.parametrize("varias", [False, True])
async def test_excluir_a_conta_solta_as_pecas(client, admin, db, fornecedor, varias):
    ids = await _exemplo(db)
    await client.post(ROTA, json=_corpo(ids[:2], fornecedor), headers=_chave())
    (conta,) = await _contas(db)
    outra = (await client.post(ROTA, json=_corpo(ids[2:], fornecedor), headers=_chave())).json()
    if varias:
        r = await client.post(f"{CONTAS}/excluir-varios", json={"ids": [str(conta.id)]})
        assert r.json()["excluidos"] == [str(conta.id)], r.text
    else:
        assert (await client.delete(f"{CONTAS}/{conta.id}")).status_code == 204
    ligadas = await _ligadas(db)
    assert [ligadas[i] for i in ids] == [None, None, UUID(outra["conta_id"])]
    datas = dict(
        (await db.execute(select(Devolution.pedido_marketplace, Devolution.financeiro_lancado_em)))
        .tuples()
        .all()
    )
    assert datas["261202TN8HRFUS"] is None
    assert datas["587417757030843409"] is None
    assert datas["2000018509205724"] is not None, "as peças das outras contas não mudam"
    # Soltas, as peças podem ser lançadas de novo.
    r = await client.post(ROTA, json=_corpo(ids[:2], fornecedor), headers=_chave())
    assert r.status_code == 201, r.text
    assert len(await _contas(db)) == 2


async def test_excluir_e_lancar_ao_mesmo_tempo(client, admin, db, fornecedor):
    """Excluir a conta enquanto outra aba tenta lançar as mesmas peças: ou o lançar vê a conta
    (409) ou já as vê soltas (201). Nunca duas contas com a mesma peça, nunca erro 500."""
    ids = await _exemplo(db)
    for _ in range(5):
        r = await client.post(ROTA, json=_corpo(ids, fornecedor), headers=_chave())
        conta = r.json()["conta_id"]
        fora, novo = await asyncio.gather(
            client.delete(f"{CONTAS}/{conta}"),
            client.post(ROTA, json=_corpo(ids[::-1], fornecedor), headers=_chave()),
        )
        assert fora.status_code == 204, fora.text
        assert novo.status_code in (201, 409), novo.text
        contas = await _contas(db)
        ligadas = set((await _ligadas(db)).values())
        if novo.status_code == 201:
            assert ligadas == {contas[0].id}
            assert len(contas) == 1
            await client.delete(f"{CONTAS}/{contas[0].id}")
        else:
            assert (contas, ligadas) == ([], {None})


async def test_conta_apagada_por_fora_tambem_solta(client, admin, db, fornecedor):
    """Apagada direto no banco (SET NULL): a data que sobra não conta como lançada."""
    (id_,) = await _gravar(db, _peca("P1", _brt(12, 12)))
    await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())
    await db.execute(delete(FinanceiroConta))
    await db.commit()
    d = await db.get(Devolution, UUID(id_), populate_existing=True)
    assert (d.financeiro_conta_id, svc.lancado_em(d), svc.pode_lancar(d)) == (None, None, True)
    assert (
        await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())
    ).status_code == 201


# ================================================================ excluir a devolução já paga


FRASE_PAGA = (
    "A peça do pedido P1 já está numa conta a pagar. O lançamento NÃO foi excluído: exclua antes a "
    "conta em Financeiro › Contas."
)


async def test_lixeiras_nao_excluem_a_peca_ja_paga(client, admin, db, fornecedor):
    """Excluída, a mesma devolução seria lançada de novo e entraria em outra conta. Vale para a
    lixeira da Devolução, a da lista e a do chamado, antes de mexer na situação do pedido."""
    (id_,) = await _gravar(db, _peca("P1", _brt(12, 12), pedido_bling="913401"))
    chamado = Chamado(
        pedido_bling="913401", conta="x", plataforma="ml", origem="devolucao", canal="manual"
    )
    db.add(chamado)
    await db.commit()
    conta = (await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())).json()
    corpo = {"devolucoes": [id_], "situacao": "Resolvido"}
    for r in (
        await client.delete(f"/api/devolutions/{id_}"),
        await client.post(f"/api/chamados/{chamado.id}/excluir", json=corpo),
    ):
        assert _recusa(r, 409, "lancada_no_financeiro") == FRASE_PAGA
    d = await db.get(Devolution, UUID(id_), populate_existing=True)
    assert _trava_do_remover(d) == FRASE_PAGA, "a janela da lista já diz o motivo"
    assert await db.get(Chamado, chamado.id, populate_existing=True) is not None
    assert d.financeiro_conta_id == UUID(conta["conta_id"])
    # Sem a conta, a lixeira volta a excluir.
    assert (await client.delete(f"{CONTAS}/{conta['conta_id']}")).status_code == 204
    assert (await client.delete(f"/api/devolutions/{id_}")).status_code == 200
    assert await _ligadas(db) == {}


async def test_excluir_a_devolucao_e_lancar_ao_mesmo_tempo(client, admin, db, fornecedor):
    """Ou a peça é lançada e a lixeira recusa, ou ela sai e o lançar não a acha. Nunca uma conta
    sem a peça."""
    for n in range(6):
        (id_,) = await _gravar(db, _peca(f"P{n}", _brt(12, 12), pedido_bling=f"91350{n}"))
        tarefas = [
            client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave()),
            client.delete(f"/api/devolutions/{id_}"),
        ]
        if n % 2:
            tarefas.reverse()
        rs = await asyncio.gather(*tarefas)
        lancar, excluir = rs[::-1] if n % 2 else rs
        assert (lancar.status_code, excluir.status_code) in {(201, 409), (404, 200)}, (
            lancar.text,
            excluir.text,
        )
        contas, ligadas = await _contas(db), await _ligadas(db)
        assert {c.id for c in contas} == {c for c in ligadas.values() if c}
        assert len(contas) == len([c for c in ligadas.values() if c])


async def test_peca_que_voltou_para_o_tecnico_nao_entra_na_conta(client, admin, db, fornecedor):
    """Finalizada e de volta à situação Manutenção: a data da primeira vez não vale."""
    (id_,) = await _gravar(
        db,
        _peca(
            "P1",
            _brt(12, 12),
            condicao_produto=None,
            peca_situacao_id=84677,
            estoque_conferir_action="manutencao_davinci",
        ),
    )
    d = await db.get(Devolution, UUID(id_), populate_existing=True)
    assert (svc.finalizado_em(d), svc.pode_lancar(d)) == (None, False)
    r = await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())
    _recusa(r, 409, "nao_finalizada")
    assert await _contas(db) == []
    d.peca_situacao_id = 545902  # Resolvido
    await db.commit()
    r = await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())
    assert r.status_code == 201, r.text


# ================================================================ a lista (M-866)


async def test_a_lista_diz_o_que_pode_o_que_foi_lancado_e_volta_ao_excluir(
    client, admin, db, fornecedor, monkeypatch
):
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({admin.email}))
    pronta, outra, aberta, com_data = await _gravar(
        db,
        _peca("P1", _brt(12, 12)),
        _peca("P2", _brt(12, 12)),
        _peca("P3", _brt(12, 12), None),
        # A data sem a conta (a conta apagada direto no banco) não é peça lançada.
        _peca("P4", _brt(12, 12), financeiro_lancado_em=FIM),
    )

    async def lista():
        corpo = (await client.get(LISTA)).json()
        assert corpo["pode_financeiro"] is True
        return {i["id"]: (i["financeiro_lancado_em"], i["pode_financeiro"]) for i in corpo["itens"]}

    livre, espera = (None, True), (None, False)
    antes = {pronta: livre, outra: livre, aberta: espera, com_data: livre}
    assert await lista() == antes
    r = (await client.post(ROTA, json=_corpo([pronta], fornecedor), headers=_chave())).json()
    depois = await lista()
    data, pode = depois.pop(pronta)
    assert datetime.fromisoformat(data) == datetime.fromisoformat(r["lancado_em"])
    assert pode is False
    assert depois == {outra: livre, aberta: espera, com_data: livre}
    assert (await client.delete(f"{CONTAS}/{r['conta_id']}")).status_code == 204
    assert await lista() == antes


async def test_a_lista_de_quem_nao_e_administrador_nao_leva_nada_do_financeiro(
    client, admin, db, make_user, auth_as, fornecedor
):
    """Quem só consulta o Pedidos vê a peça da tag dele, mas não que ela foi (ou pode ser) paga."""
    lancada, pronta = await _gravar(
        db,
        _peca("P1", _brt(12, 12), pedido_bling="913401", sku="dg009.pi"),
        _peca("P2", _brt(12, 12), pedido_bling="913402", sku="dg009.pi"),
    )
    db.add_all(
        BlingOrder(bling_id=n, numero=str(n), item_codigo="dg009.pi", item_index=0)
        for n in (913401, 913402)
    )
    await client.post(ROTA, json=_corpo([lancada], fornecedor), headers=_chave())
    # M-1015: quem lê a lista é a linha Pedidos › Manutenção dos grupos.
    pessoa = await make_user(
        role=UserRole.USER,
        permissions={"erp_pedidos": {"view": True}, "pedidos_manutencao": {"view": True}},
    )
    pessoa.stock_tags = ["pi"]
    await db.commit()
    auth_as(pessoa)
    r = await client.get(LISTA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pode_financeiro"] is False
    assert {i["id"] for i in corpo["itens"]} == {lancada, pronta}
    assert not [k for i in corpo["itens"] for k in i if "financeiro" in k]


async def test_historico_da_conta_das_pecas_e_da_regra(client, db, make_user, fornecedor):
    u = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=u.open_id, role=u.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    (id_,) = await _gravar(db, _peca("P1", _brt(12, 12)))
    await client.put(f"{REGRAS}/manutencao", json={**PADRAO, "prazo_dias": 20})
    r = await client.post(ROTA, json=_corpo([id_], fornecedor), headers=_chave())
    assert r.status_code == 201, r.text
    await client.delete(f"{CONTAS}/{r.json()['conta_id']}")
    linhas = (
        await db.execute(
            select(HistoricoAlteracao.tabela, func.count())
            .where(
                HistoricoAlteracao.tabela.in_(
                    ("devolutions", "financeiro_contas", "financeiro_juncoes")
                )
            )
            .group_by(HistoricoAlteracao.tabela)
        )
    ).all()
    achadas = dict(linhas)
    # M-1105: a regra mora na Regra de lançamento.
    assert achadas["financeiro_juncoes"] == 1
    assert achadas["financeiro_contas"] == 2, "criou e excluiu"
    assert achadas["devolutions"] >= 2, "ligou e soltou"


# ================================================================ migration 0649

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
ANTERIOR = "0648_manutencao_entrada"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0649", _VERSOES / "0649_manutencao_financeiro.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _estrutura(db, schema: str) -> tuple[list, list, list]:
    colunas = (
        await db.execute(
            text(
                "SELECT table_name, column_name, data_type, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = :s AND column_name IN"
                " ('financeiro_conta_id','financeiro_lancado_em','lancar_chave',"
                "  'lancar_assinatura') AND table_name IN ('devolutions','financeiro_contas')"
                " ORDER BY 1, 2"
            ),
            {"s": schema},
        )
    ).all()
    fks = (
        await db.execute(
            text(
                "SELECT c.conname, c.confdeltype::text FROM pg_constraint c"
                " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :s"
                " AND c.conname = 'fk_devolutions_financeiro_conta_id_financeiro_contas'"
            ),
            {"s": schema},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, replace(indexdef, :p, '') FROM pg_indexes WHERE schemaname = :s"
                " AND indexname IN ('ix_devolutions_financeiro_conta_id',"
                " 'uq_financeiro_contas_lancar_chave') ORDER BY 1"
            ),
            {"s": schema, "p": f"{schema}."},
        )
    ).all()
    return [tuple(x) for x in colunas], [tuple(x) for x in fks], [tuple(x) for x in indices]


async def test_migration_0649_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0649_manutencao_financeiro", ANTERIOR)
    modelo = Base.metadata.schema
    r = f"{modelo}_m0649"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".financeiro_contas (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{r}".devolutions (id int PRIMARY KEY)'))
    await db.execute(text(f'INSERT INTO "{r}".devolutions VALUES (1)'))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        nova, do_modelo = await _estrutura(db, r), await _estrutura(db, modelo)
        assert nova == do_modelo
        assert [len(x) for x in nova] == [4, 1, 2]
        assert nova[1][0][1] == "n", "SET NULL"
        # Com uma peça numa conta, o downgrade para e nada muda.
        conta = str(uuid4())
        await db.execute(text(f"INSERT INTO \"{r}\".financeiro_contas VALUES ('{conta}')"))
        await db.execute(text(f"UPDATE \"{r}\".devolutions SET financeiro_conta_id = '{conta}'"))
        await db.commit()
        with pytest.raises(RuntimeError, match="1 peça"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        assert await _estrutura(db, r) == nova
        await db.execute(text(f'DELETE FROM "{r}".financeiro_contas'))
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == ([], [], [])
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".devolutions')) == 1
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
