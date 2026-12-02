"""Estoque (antigo Produtos 2) › painel de estoque › "Saída" (M-252, dono 02/12/2026): saída manual.

Só administrador e até o disponível (físico menos reserva, lido ao vivo; reserva negativa vale o
físico); quem lançou vem do login; a mesma Idempotency-Key nunca lança duas vezes; grava
"pendente", pega a MESMA trava da saída da transferência, relê o disponível e só então faz UM
envio (S, sem custo). Em dúvida: sem_confirmacao na hora e sino — nunca relançada nem confirmada
pelo extrato. O robô de 2 min da entrada termina as pendentes. O estoque é sempre falso aqui."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    BlingKitComponent,
    EstoqueEntrada,
    EstoqueSaida,
    EstoqueTransferenciaLinha,
    Product,
    UserRole,
)
from app.models.alert import Alert
from app.models.stock_movement import StockMovement
from app.services import devolution_stock_return as dsr
from app.services import estoque_saida as svc
from app.services import estoque_transferencia as transf
from app.services.marketplaces.bling import BlingCloudflareError

pytestmark = pytest.mark.asyncio

URL = "/api/estoque/saidas"
KIT = "Kit não tem estoque próprio: dê saída nas peças"
OK_TXT = "Saída lançada. O saldo atualiza em alguns minutos."
ANDAMENTO = "Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém."
FALHOU_TXT = "A saída não foi lançada."
DUVIDA = "Não deu para confirmar a saída. Confira o estoque antes de lançar de novo."

Z2825, A001_CI, DG019, RES_NEG, NEG, A004_CD, A004_PI = (
    861101,
    861102,
    861103,
    861104,
    861105,
    861201,
    861202,
)


def _erro_post(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.bling.com.br/Api/v3/estoques")
    return httpx.HTTPStatusError(
        str(status), request=req, response=httpx.Response(status, request=req)
    )


class FakeEstoque:
    """Estoque de mentira com saldo que muda: S tira, E põe. `saldos` = id → (físico, virtual);
    `saldos_seguintes` = as próximas leituras, uma por GET; `falhas` = uma exceção por envio
    (None = deu certo); `leitura_falha` = exceção na leitura do saldo; `bloqueio` = o envio
    espera este evento (para testar duas ao mesmo tempo)."""

    def __init__(self, saldos: dict[int, tuple[int, int]]):
        self.saldos = dict(saldos)
        self.saldos_seguintes: list[dict[int, tuple[int, int]]] = []
        self.falhas: list[Exception | None] = []
        self.leitura_falha: Exception | None = None
        self.leituras = 0
        self.tentativas = 0
        self.lancamentos: list[dict] = []
        self.bloqueio: asyncio.Event | None = None
        self.enviando = asyncio.Event()

    async def _request(self, method, path, *, params=None, json=None):
        assert (method, path) == ("GET", "/estoques/saldos")
        self.leituras += 1
        if self.leitura_falha is not None:
            raise self.leitura_falha
        ids = [int(v) for k, v in params if k == "idsProdutos[]"]
        saldos = self.saldos_seguintes.pop(0) if self.saldos_seguintes else self.saldos
        data = [
            {
                "produto": {"id": i},
                "saldoFisicoTotal": saldos[i][0],
                "saldoVirtualTotal": saldos[i][1],
            }
            for i in ids
            if i in saldos
        ]
        return httpx.Response(200, json={"data": data}, request=httpx.Request(method, "http://x"))

    async def update_stock_by_id(self, pid, qty, *, operation, observacao=None, custo=None, **kw):
        self.tentativas += 1
        self.enviando.set()
        if self.bloqueio is not None:
            await asyncio.wait_for(self.bloqueio.wait(), timeout=30)
        falha = self.falhas.pop(0) if self.falhas else None
        if falha is not None:
            raise falha
        pid, qty = int(pid), int(qty)
        self.lancamentos.append(
            {"pid": pid, "qtd": qty, "op": operation, "obs": observacao, "custo": custo, **kw}
        )
        f, v = self.saldos.get(pid, (0, 0))
        d = -qty if operation == "S" else qty
        self.saldos[pid] = (f + d, v + d)
        return {"id": 7_770_000 + len(self.lancamentos)}

    async def preco_custo_do_produto(self, pid):  # a entrada (Incluir) lê o custo
        return None

    def saidas(self) -> list[dict]:
        return [x for x in self.lancamentos if x["op"] == "S"]


@pytest.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    """estoque_saidas não está na limpeza do conftest; stock_movements e
    bling_kit_components não são limpos entre testes: ids 861xxx são daqui."""

    async def limpar():
        await db.execute(delete(EstoqueSaida))
        await db.execute(
            delete(StockMovement).where(StockMovement.bling_product_id.between(861000, 861999))
        )
        await db.execute(
            delete(BlingKitComponent).where(
                BlingKitComponent.kit_bling_product_id.between(861000, 861999)
            )
        )
        await db.commit()

    await limpar()
    yield
    await limpar()


@pytest.fixture
async def produtos(db: AsyncSession, make_user):
    dono = await make_user()

    def p(sku, bid, **kw):
        base = {"situacao": "A", "formato": "S", "name": f"Produto {sku}"}
        base.update(kw)
        return Product(user_id=dono.id, sku=sku, bling_product_id=bid, **base)

    db.add_all(
        [
            p("z2825", Z2825, name="Uranyx A17 Pro Max"),
            p("a001.ci", A001_CI),
            p("dg019.ra", DG019, bling_cost_price=Decimal("812.5")),
            p("res.neg", RES_NEG),
            p("neg001", NEG),
            p("a004.cd", A004_CD, bling_cost_price=Decimal("65")),
            p("a004.pi", A004_PI, bling_cost_price=Decimal("65")),
            p("dg020.ra", 861301, situacao="I"),
            p("dg022.ra", 861302, situacao="E"),
            p("dg023.ra", 861303, formato="V"),
            p("dg021.ra", None),
            p("dg019.ra+a001.ra", 861304, formato="E"),
            p("b011", 861305, formato="E"),
            p("kitestrutura", 861306),
        ]
    )
    db.add(BlingKitComponent(kit_bling_product_id=861306, component_bling_product_id=DG019))
    await db.commit()


@pytest.fixture
def bling(monkeypatch):
    fake = FakeEstoque(
        {
            Z2825: (1, 1),
            A001_CI: (423, 422),  # reserva 1
            DG019: (2000, 2000),
            RES_NEG: (5, 8),  # reserva negativa (pedido de entrada em aberto)
            NEG: (-3, -3),
            A004_CD: (10, 10),
            A004_PI: (0, 0),
        }
    )

    async def _client(_session):
        return fake

    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    return fake


@pytest.fixture
async def admin(db: AsyncSession, make_user, auth_as: Callable):
    u = await make_user(role=UserRole.ADMIN)
    u.name = "harry potter"
    await db.commit()
    auth_as(u)
    return u


async def _saidas(db: AsyncSession) -> list[EstoqueSaida]:
    return list(
        (
            await db.execute(
                select(EstoqueSaida)
                .order_by(EstoqueSaida.created_at, EstoqueSaida.numero)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _avisos(db: AsyncSession, saida: EstoqueSaida | None = None) -> list[Alert]:
    filtro = f"estoque_saida:{saida.id}:%" if saida is not None else "estoque_saida:%"
    return list(
        (await db.execute(select(Alert).where(Alert.dedupe_key.like(filtro)))).scalars().all()
    )


def _post(client: AsyncClient, sku, qtd, chave: str | None, obs=None, **extra):
    headers = {"Idempotency-Key": chave} if chave is not None else {}
    return client.post(
        URL, json={"sku": sku, "quantidade": qtd, "observacao": obs, **extra}, headers=headers
    )


async def _pendente(db: AsyncSession, admin, sku: str, qtd: int, chave: str, idade_min: float):
    """Uma saída gravada "pendente" e nunca lançada (o processo caiu), com `idade_min`."""
    s = EstoqueSaida(
        idem_key=chave,
        sku=sku,
        bling_product_id={"z2825": Z2825, "dg019.ra": DG019, "a004.cd": A004_CD}[sku],
        quantidade=qtd,
        criado_por=admin.id,
        criado_por_nome="harry potter",
        status="pendente",
    )
    db.add(s)
    await db.commit()
    await db.execute(
        EstoqueSaida.__table__.update()
        .where(EstoqueSaida.id == s.id)
        .values(created_at=datetime.now(UTC) - timedelta(minutes=idade_min))
    )
    await db.commit()
    return s


@asynccontextmanager
async def _trava_curta(pid: int):
    """A trava da transferência (mesma chave) com espera de 1 s em vez de 90 s."""
    chave = {"k": f"estoque_transferencia:{int(pid)}"}
    async with session_scope() as s:
        await s.execute(text("SET LOCAL lock_timeout = '1s'"))
        await s.execute(text("SELECT pg_advisory_lock(hashtext(:k))"), chave)
        try:
            yield
        finally:
            await s.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), chave)


# A trava de verdade da transferência (antes de qualquer monkeypatch dos testes).
_TRAVA_DA_TRANSFERENCIA = transf._trava_origem


@asynccontextmanager
async def _segurando_a_trava(pid: int):
    """Outro processo segura a trava ORIGINAL da transferência enquanto o bloco roda."""
    pegou, soltar = asyncio.Event(), asyncio.Event()
    original = _TRAVA_DA_TRANSFERENCIA

    async def segura():
        async with original(pid):
            pegou.set()
            await soltar.wait()

    tarefa = asyncio.create_task(segura())
    await asyncio.wait_for(pegou.wait(), timeout=10)
    try:
        yield
    finally:
        soltar.set()
        await tarefa


# ── Lançar ────────────────────────────────────────────────────────────────


async def test_saida_com_e_sem_observacao_guarda_quem_lancou(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    # O exemplo do pedido: z2825 (saldo 1, disponível 1), saída de 1, "avaria".
    r = await _post(
        client, "Z2825", 1, "chave-sai-0001", "avaria", criado_por="outro", criado_por_nome="x"
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert {k: body[k] for k in ("sku", "quantidade", "estado", "texto")} == {
        "sku": "z2825",
        "quantidade": 1,
        "estado": "ok",
        "texto": OK_TXT,
    }
    (lanc,) = bling.lancamentos
    (s,) = await _saidas(db)
    assert (lanc["pid"], lanc["qtd"], lanc["op"], lanc["custo"]) == (Z2825, 1, "S", None)
    assert lanc["repetir_503"] is False  # 503 do envio é dúvida: não repete
    assert "deposit_id" not in lanc  # o depósito padrão, como a entrada
    assert lanc["obs"] == f"avaria · Saída DaVinci #{s.numero} · harry potter"
    # Quem lançou vem do login (o corpo é ignorado), com data e hora.
    assert (s.status, s.criado_por, s.criado_por_nome) == ("ok", admin.id, "harry potter")
    assert (s.observacao, s.custo, s.bling_lancamento_id) == ("avaria", None, 7_770_001)
    assert s.created_at and s.tentativa_at and s.lancada_at and s.mov_ref is None
    assert bling.saldos[Z2825] == (0, 0)

    # Sem observação: sem o começo.
    r = await _post(client, "dg019.ra", 3, "chave-sai-0002", "   ")
    assert r.json()["estado"] == "ok"
    s2 = (await _saidas(db))[1]
    assert bling.lancamentos[1]["obs"] == f"Saída DaVinci #{s2.numero} · harry potter"
    assert s2.observacao is None and s2.numero == s.numero + 1

    lista = (await client.get(f"{URL}?sku=Z2825")).json()
    assert len(lista) == 1
    assert {k: lista[0][k] for k in ("id", "sku", "quantidade", "observacao", "estado")} == {
        "id": body["id"],
        "sku": "z2825",
        "quantidade": 1,
        "observacao": "avaria",
        "estado": "ok",
    }
    assert lista[0]["criado_por"] == "harry potter" and lista[0]["criado_em"]
    assert lista[0]["texto"] == OK_TXT
    tudo = (await client.get(URL)).json()
    assert [x["sku"] for x in tudo] == ["dg019.ra", "z2825"]  # mais nova primeiro
    assert (await client.get(f"{URL}?sku=a001.ci")).json() == []


async def test_acima_do_disponivel_recusa_sem_gravar(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    casos = [
        ("z2825", 2, "Só há 1 disponível."),
        # a001.ci: saldo 423, reserva 1.
        ("a001.ci", 423, "Só há 422 disponíveis."),
        ("dg019.ra", 2001, "Só há 2.000 disponíveis."),
        ("neg001", 1, "Só há 0 disponíveis."),  # negativo conta 0
    ]
    for i, (sku, qtd, msg) in enumerate(casos):
        r = await _post(client, sku, qtd, f"chave-disp-{i:04d}")
        assert r.status_code == 422, (sku, r.text)
        assert r.json()["detail"] == {"code": "sem_disponivel", "message": msg}
    assert bling.tentativas == 0 and await _saidas(db) == []
    # No limite passa: a001.ci 422.
    r = await _post(client, "a001.ci", 422, "chave-disp-0100")
    assert r.json()["estado"] == "ok"


async def test_reserva_negativa_vale_o_fisico(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    """Físico 5, virtual 8 (pedido de entrada em aberto): o disponível é 5."""
    r = await _post(client, "res.neg", 6, "chave-resneg-01")
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "sem_disponivel", "message": "Só há 5 disponíveis."}
    r = await _post(client, "res.neg", 5, "chave-resneg-02")
    assert r.json()["estado"] == "ok"
    assert [x["qtd"] for x in bling.saidas()] == [5]


async def test_saldo_que_cai_antes_do_envio_falha_sem_enviar(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    """Passou na conferência; uma venda entra antes da trava: a releitura barra."""
    bling.saldos_seguintes = [{Z2825: (1, 1)}, {Z2825: (1, 0)}]
    r = await _post(client, "z2825", 1, "chave-cai-00001", "avaria")
    assert r.status_code == 200
    assert r.json()["estado"] == "falhou"
    assert r.json()["texto"] == "Só há 0 disponíveis."
    assert bling.tentativas == 0 and bling.leituras == 2
    (s,) = await _saidas(db)
    assert (s.status, s.erro, s.tentativa_at) == ("falhou", "Só há 0 disponíveis.", None)
    assert await _avisos(db) == []  # a pessoa viu na hora
    # O robô não relança a que falhou.
    await svc.processar_pendentes(bling, agora=datetime.now(UTC) + timedelta(hours=1))
    assert bling.tentativas == 0


async def test_mesma_chave_velha_outro_sku_e_sem_chave(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    r1 = await _post(client, "z2825", 1, "chave-rep-00001")
    assert r1.json()["estado"] == "ok"
    leituras = bling.leituras
    # Repetida (o saldo agora é 0): a mesma saída, sem relançar nem reler o saldo.
    r2 = await _post(client, "z2825", 1, "chave-rep-00001")
    assert r2.status_code == 200 and r2.json() == r1.json()
    assert bling.tentativas == 1 and bling.leituras == leituras
    # A mesma chave com outro produto ou outra quantidade: 409, nada lançado.
    for sku, qtd in (("dg019.ra", 1), ("z2825", 2), ("z2825", 1.5)):
        r = await _post(client, sku, qtd, "chave-rep-00001")
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "idempotency_conflito"
        assert "Bling" not in r.json()["detail"]["message"]
    # Sem chave, curta ou longa demais: 422, vista antes do resto.
    for chave in (None, "", "1234567", "x" * 101):
        r = await _post(client, "nada999", 1.5, chave)
        assert r.status_code == 422
        assert r.json()["detail"] == {
            "code": "idempotency_key",
            "message": "Chave da tela ausente.",
        }
    # Velha (mais de 15 min): 409, nada lançado.
    await db.execute(
        EstoqueSaida.__table__.update()
        .where(EstoqueSaida.idem_key == "chave-rep-00001")
        .values(created_at=datetime.now(UTC) - timedelta(minutes=16))
    )
    await db.commit()
    (s,) = await _saidas(db)
    for qtd in (1, 2):
        r = await _post(client, "z2825", qtd, "chave-rep-00001")
        assert r.status_code == 409
        d = r.json()["detail"]
        assert d["code"] == "idempotency_velha"
        assert d["message"].startswith("Esse envio é antigo: abra a Saída de novo.")
        assert f"Saída DaVinci #{s.numero}" in d["message"] and OK_TXT in d["message"]
        assert "Bling" not in d["message"]
    assert bling.tentativas == 1 and len(await _saidas(db)) == 1


async def test_cada_recusa_sem_gravar_nem_ler(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    casos = [
        ("dg019.ra+a001.ra", "kit", KIT),
        ("b011", "kit", KIT),
        ("kitestrutura", "kit", KIT),
        ("dg023.ra", "nao_simples", "dg023.ra não pode ter saída de estoque."),
        ("dg020.ra", "inativo", "dg020.ra não pode ter saída de estoque."),
        ("DG022.RA", "inativo", "dg022.ra não pode ter saída de estoque."),
        ("dg021.ra", "sem_bling", "dg021.ra não pode ter saída de estoque."),
        ("nada999", "nao_encontrado", "Produto não encontrado."),
        ("", "nao_encontrado", "Produto não encontrado."),
        (None, "nao_encontrado", "Produto não encontrado."),
    ]
    for i, (sku, code, msg) in enumerate(casos):
        r = await _post(client, sku, 1, f"chave-rec-{i:04d}")
        assert r.status_code == 422, (sku, r.text)
        assert r.json()["detail"] == {"code": code, "message": msg}
    r = await _post(client, "z2825", 1, "chave-rec-obs1", "x" * 501)
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "observacao",
        "message": "A observação pode ter até 500 letras.",
    }
    r = await _post(client, "z2825", 1, "chave-rec-obs2", "x" * 500)
    assert r.json()["estado"] == "ok"
    assert bling.tentativas == 1 and bling.leituras == 2
    assert [s.idem_key for s in await _saidas(db)] == ["chave-rec-obs2"]


@pytest.mark.parametrize("qtd", [0, 1.5, "1,5", 100_001, -1, None, True, "abc"])
async def test_quantidade_invalida(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, qtd
):
    r = await _post(client, "dg019.ra", qtd, "chave-qtd-00001")
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "quantidade",
        "message": "Quantidade precisa ser um número inteiro de 1 a 100.000.",
    }
    assert bling.tentativas == 0 and bling.leituras == 0 and await _saidas(db) == []


async def test_sem_conexao_e_saldo_que_nao_deu_para_ler(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, monkeypatch
):
    bling.leitura_falha = BlingCloudflareError("status=429")
    r = await _post(client, "z2825", 1, "chave-saldo-001")
    assert r.status_code == 503
    assert r.json()["detail"] == {
        "code": "saldo_indisponivel",
        "message": "Não consegui conferir o saldo agora. Tente de novo.",
    }
    # O produto não veio na leitura: também não deu para conferir.
    bling.leitura_falha = None
    del bling.saldos[Z2825]
    r = await _post(client, "z2825", 1, "chave-saldo-002")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "saldo_indisponivel"
    assert bling.tentativas == 0 and await _saidas(db) == []

    async def _sem(_session):
        return None

    monkeypatch.setattr(dsr, "_get_bling_client", _sem)
    r = await _post(client, "dg019.ra", 1, "chave-saldo-003")
    assert r.status_code == 503
    assert r.json()["detail"] == {
        "code": "bling_not_connected",
        "message": "Não consegui lançar agora. Tente de novo.",
    }
    assert await _saidas(db) == []


async def test_nao_admin_403(client: AsyncClient, make_user, auth_as: Callable, produtos, bling):
    auth_as(
        await make_user(
            role=UserRole.USER,
            permissions={"controle_estoque": {"view": True, "edit": True}},
        )
    )
    r = await _post(client, "z2825", 1, "chave-nadmin-01")
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "admin_only"
    assert (await client.get(URL)).status_code == 403
    assert bling.tentativas == 0 and bling.leituras == 0


# ── Recusa certa × dúvida ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "falha",
    [BlingCloudflareError("status=429"), _erro_post(400), httpx.ConnectError("recusou")],
    ids=["429", "400", "conexao"],
)
async def test_recusa_certa_falhou_e_nao_repete(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, falha
):
    bling.falhas = [falha]
    r = await _post(client, "dg019.ra", 4, "chave-recusa-01")
    assert r.json()["estado"] == "falhou" and r.json()["texto"] == FALHOU_TXT
    (s,) = await _saidas(db)
    assert (s.status, s.erro) == ("falhou", FALHOU_TXT)
    assert await _avisos(db) == []
    await svc.processar_pendentes(bling, agora=datetime.now(UTC) + timedelta(hours=1))
    assert bling.tentativas == 1


@pytest.mark.parametrize(
    "falha",
    [httpx.ReadTimeout("timeout"), _erro_post(504), _erro_post(500), RuntimeError("estranho")],
    ids=["timeout", "504", "500", "outro"],
)
async def test_sem_resposta_sem_confirmacao_na_hora_e_sino(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, falha
):
    bling.falhas = [falha]
    r = await _post(client, "dg019.ra", 7, "chave-duvida-01", "uso interno")
    assert r.status_code == 200
    assert r.json()["estado"] == "sem_confirmacao" and r.json()["texto"] == DUVIDA
    (s,) = await _saidas(db)
    assert (s.status, s.erro) == ("sem_confirmacao", DUVIDA)
    (aviso,) = await _avisos(db, s)
    assert aviso.user_id == admin.id and aviso.escopo == "pessoal"
    assert aviso.title == f"Saída DaVinci #{s.numero} · dg019.ra · 7"
    assert aviso.message == DUVIDA
    assert aviso.payload == {
        "saida": s.numero,
        "saida_id": str(s.id),
        "sku": "dg019.ra",
        "quantidade": 7,
    }
    # Nunca confirmada pelo extrato (uma venda passaria por ela) nem relançada.
    db.add(
        StockMovement(
            id=uuid4(),
            bling_product_id=DG019,
            sku="dg019.ra",
            date=s.tentativa_at + timedelta(seconds=5),
            tipo="S",
            quantidade=7,
        )
    )
    await db.commit()
    for minutos in (2, 11, 60):
        await svc.processar_pendentes(bling, agora=s.tentativa_at + timedelta(minutes=minutos))
    (s,) = await _saidas(db)
    assert s.status == "sem_confirmacao" and s.mov_ref is None
    assert bling.tentativas == 1 and len(await _avisos(db)) == 1
    # A mesma chave devolve a mesma resposta, sem relançar.
    r = await _post(client, "dg019.ra", 7, "chave-duvida-01", "uso interno")
    assert r.json()["estado"] == "sem_confirmacao" and bling.tentativas == 1
    assert (await client.get(f"{URL}?sku=dg019.ra")).json()[0]["texto"] == DUVIDA


# ── Trava ────────────────────────────────────────────────────────────────


async def test_duas_saidas_juntas_uma_so_passa(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    """z2825 com 1: duas janelas mandam 1 ao mesmo tempo. As duas passam na
    conferência e gravam; a trava deixa uma enviar por vez e a releitura barra
    a segunda."""
    bling.bloqueio = asyncio.Event()
    t1 = asyncio.create_task(_post(client, "z2825", 1, "chave-junta-0001", "a"))
    t2 = asyncio.create_task(_post(client, "z2825", 1, "chave-junta-0002", "b"))
    for _ in range(500):
        rows = await _saidas(db)
        if len(rows) == 2 and bling.enviando.is_set():
            break
        await asyncio.sleep(0.02)
    else:  # pragma: no cover
        raise AssertionError("as duas saídas não chegaram juntas")
    assert bling.leituras >= 3  # as duas conferências + a releitura da primeira
    bling.bloqueio.set()
    r1, r2 = await asyncio.gather(t1, t2)
    estados = sorted([r1.json()["estado"], r2.json()["estado"]])
    assert estados == ["falhou", "ok"]
    textos = {r1.json()["texto"], r2.json()["texto"]}
    assert textos == {OK_TXT, "Só há 0 disponíveis."}
    assert len(bling.saidas()) == 1 and bling.saldos[Z2825] == (0, 0)


async def test_saida_com_transferencia_nunca_as_duas_juntas(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, monkeypatch
):
    """A transferência de a004.cd está lançando a saída dela (com a trava do
    produto): a saída manual do mesmo produto não envia junto — fica pendente
    e o robô termina depois, com o saldo relido."""
    bling.bloqueio = asyncio.Event()
    corpo = {
        "observacao": "distribuição",
        "linhas": [{"origem": "a004.cd", "destino": "a004.pi", "quantidade": 8}],
    }
    tarefa = asyncio.create_task(
        client.post(
            "/api/estoque/transferencias", json=corpo, headers={"Idempotency-Key": "transf-0001"}
        )
    )
    await asyncio.wait_for(bling.enviando.wait(), timeout=10)
    # Daqui em diante a trava espera 1 s (a mesma chave da transferência).
    monkeypatch.setattr(transf, "_trava_origem", _trava_curta)
    r = await _post(client, "a004.cd", 2, "chave-comtr-001", "avaria")
    assert r.status_code == 200, r.text
    assert (r.json()["estado"], r.json()["texto"]) == ("pendente", ANDAMENTO)
    assert bling.saidas() == []  # nada enviado pela saída
    bling.bloqueio.set()
    rt = await tarefa
    assert rt.status_code == 200, rt.text
    assert [(x["pid"], x["op"], x["qtd"]) for x in bling.lancamentos] == [
        (A004_CD, "S", 8),
        (A004_PI, "E", 8),
    ]
    (s,) = await _saidas(db)
    assert s.status == "pendente"
    # O robô relê: sobraram 2 em a004.cd — sai.
    out = await svc.processar_pendentes(bling, agora=datetime.now(UTC) + timedelta(minutes=2))
    assert out["lancadas"] == 1
    assert [(x["pid"], x["op"], x["qtd"]) for x in bling.lancamentos][-1] == (A004_CD, "S", 2)
    (s,) = await _saidas(db)
    assert s.status == "ok" and bling.saldos[A004_CD] == (0, 0)
    (linha,) = (await db.execute(select(EstoqueTransferenciaLinha))).scalars().all()
    assert (linha.saida_status, linha.entrada_status) == ("ok", "ok")


async def test_a_trava_e_a_mesma_da_transferencia(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin, monkeypatch
):
    """Com a trava ORIGINAL da transferência segura por outro processo, a
    saída (que espera 1 s aqui) não envia: segue pendente."""
    monkeypatch.setattr(transf, "_trava_origem", _trava_curta)
    async with _segurando_a_trava(Z2825):
        r = await _post(client, "z2825", 1, "chave-mesma-001")
    assert (r.json()["estado"], r.json()["texto"]) == ("pendente", ANDAMENTO)
    assert bling.tentativas == 0
    (s,) = await _saidas(db)
    assert s.status == "pendente" and s.tentativa_at is None


# ── Robô (2 min, junto com o da entrada) ─────────────────────────────────


async def test_robo_lanca_a_pendente_uma_vez(db: AsyncSession, produtos, bling, admin):
    s = await _pendente(db, admin, "dg019.ra", 3, "chave-robo-0001", idade_min=0)
    # Antes de 1 min: ninguém mexe (o clique ainda pode estar lançando).
    out = await svc.processar_pendentes(bling)
    assert bling.tentativas == 0 and out["lancadas"] == 0
    agora = datetime.now(UTC) + timedelta(minutes=2)
    out = await svc.processar_pendentes(bling, agora=agora)
    assert out["lancadas"] == 1
    (s,) = await _saidas(db)
    assert s.status == "ok" and s.lancada_at is not None
    assert bling.lancamentos[0]["obs"] == f"Saída DaVinci #{s.numero} · harry potter"
    for _ in range(3):
        await svc.processar_pendentes(bling, agora=agora + timedelta(minutes=5))
    assert bling.tentativas == 1 and await _avisos(db) == []


async def test_robo_sem_saldo_falha_e_avisa(db: AsyncSession, produtos, bling, admin):
    await _pendente(db, admin, "z2825", 1, "chave-robo-0002", idade_min=2)
    bling.saldos[Z2825] = (1, 0)  # vendido enquanto esperava (reserva 1)
    out = await svc.processar_pendentes(bling)
    assert out["lancadas"] == 1 and bling.tentativas == 0
    (s,) = await _saidas(db)
    assert (s.status, s.erro) == ("falhou", "Só há 0 disponíveis.")
    (aviso,) = await _avisos(db, s)
    assert aviso.user_id == admin.id
    assert aviso.title == f"Saída DaVinci #{s.numero} · z2825 · 1"
    assert aviso.message == "Só há 0 disponíveis."


async def test_robo_trava_ocupada_ou_releitura_sem_resposta_segue_pendente(
    db: AsyncSession, produtos, bling, admin, monkeypatch
):
    await _pendente(db, admin, "z2825", 1, "chave-robo-0003", idade_min=2)
    monkeypatch.setattr(transf, "_trava_origem", _trava_curta)
    async with _segurando_a_trava(Z2825):
        out = await svc.processar_pendentes(bling)
    assert out["adiadas"] == 1 and bling.tentativas == 0
    bling.leitura_falha = httpx.ReadTimeout("timeout")
    out = await svc.processar_pendentes(bling)
    assert out["adiadas"] == 1 and bling.tentativas == 0
    (s,) = await _saidas(db)
    assert s.status == "pendente" and await _avisos(db) == []
    bling.leitura_falha = None
    out = await svc.processar_pendentes(bling)
    assert out["lancadas"] == 1
    (s,) = await _saidas(db)
    assert s.status == "ok" and bling.tentativas == 1


async def test_robo_velha_duas_iguais_enviando_parada_e_recusa(
    db: AsyncSession, produtos, bling, admin
):
    velha = await _pendente(db, admin, "z2825", 1, "chave-robo-0004", idade_min=40)
    # Duas saídas iguais do mesmo produto (avaria e uso interno, de propósito): as duas saem.
    primeira = await _pendente(db, admin, "dg019.ra", 9, "chave-robo-0005", idade_min=3)
    segunda = await _pendente(db, admin, "dg019.ra", 9, "chave-robo-0006", idade_min=2)
    recusada = await _pendente(db, admin, "a004.cd", 1, "chave-robo-0007", idade_min=1.5)
    parada = await _pendente(db, admin, "dg019.ra", 1, "chave-robo-0008", idade_min=10)
    await svc._marcar_enviando(parada.id, (svc.PENDENTE,))
    await db.execute(
        EstoqueSaida.__table__.update()
        .where(EstoqueSaida.id == parada.id)
        .values(tentativa_at=datetime.now(UTC) - timedelta(minutes=6))
    )
    await db.commit()
    bling.falhas = [None, None, _erro_post(400)]  # as duas iguais passam, a de a004.cd não
    out = await svc.processar_pendentes(bling)
    assert out == {"lancadas": 3, "sem_confirmacao": 1, "paradas": 1, "adiadas": 0}
    estados = {s.idem_key: (s.status, s.erro) for s in await _saidas(db)}
    assert estados == {
        "chave-robo-0004": ("falhou", FALHOU_TXT),  # 30 min sem lançar: nada saiu
        "chave-robo-0005": ("ok", None),  # a igual mais nova não a encerra
        "chave-robo-0006": ("ok", None),
        "chave-robo-0007": ("falhou", FALHOU_TXT),
        "chave-robo-0008": ("sem_confirmacao", DUVIDA),  # nunca relançada
    }
    assert [(x["pid"], x["qtd"]) for x in bling.saidas()] == [(DG019, 9), (DG019, 9)]
    avisados = {a.payload["saida_id"] for a in await _avisos(db)}
    assert avisados == {str(x.id) for x in (velha, recusada, parada)}
    assert str(primeira.id) not in avisados and str(segunda.id) not in avisados


async def test_worker_da_entrada_termina_as_saidas(db: AsyncSession, produtos, bling, admin):
    from app.worker import estoque_entrada_tick

    await _pendente(db, admin, "dg019.ra", 2, "chave-worker-001", idade_min=2)
    await estoque_entrada_tick({})
    (s,) = await _saidas(db)
    assert s.status == "ok"
    assert [(x["pid"], x["op"], x["qtd"]) for x in bling.lancamentos] == [(DG019, "S", 2)]
    # Sem pendência: só os SELECTs, nenhuma leitura de saldo.
    leituras = bling.leituras
    await estoque_entrada_tick({})
    assert bling.leituras == leituras and bling.tentativas == 1


async def test_worker_sem_a_tabela_da_saida_as_entradas_rodam(
    db: AsyncSession, produtos, bling, admin
):
    """A migration da saída não rodou: a tabela não existe. O robô ainda termina as entradas
    (elas vêm antes, em sessão e try próprios) e só a parte da saída falha, no log."""
    from app.worker import estoque_entrada_tick

    e = EstoqueEntrada(
        idem_key="chave-worker-ent-01",
        sku="z2825",
        bling_product_id=Z2825,
        quantidade=3,
        criado_por=admin.id,
        criado_por_nome="harry potter",
        status="pendente",
    )
    db.add(e)
    await db.commit()
    await db.execute(
        EstoqueEntrada.__table__.update()
        .where(EstoqueEntrada.id == e.id)
        .values(created_at=datetime.now(UTC) - timedelta(minutes=2))
    )
    await db.commit()
    schema = EstoqueSaida.__table__.schema
    await db.execute(text(f'ALTER TABLE "{schema}".estoque_saidas RENAME TO estoque_saidas_fora'))
    await db.commit()
    try:
        await estoque_entrada_tick({})
    finally:
        await db.execute(
            text(f'ALTER TABLE "{schema}".estoque_saidas_fora RENAME TO estoque_saidas')
        )
        await db.commit()
    try:
        (status,) = (
            await db.execute(
                select(EstoqueEntrada.status)
                .where(EstoqueEntrada.id == e.id)
                .execution_options(populate_existing=True)
            )
        ).one()
        assert status == "ok"
        assert [(x["pid"], x["op"], x["qtd"]) for x in bling.lancamentos] == [(Z2825, "E", 3)]
    finally:
        await db.execute(delete(EstoqueEntrada).where(EstoqueEntrada.id == e.id))
        await db.commit()


# ── Entrada e transferência continuam iguais ─────────────────────────────


async def test_entrada_e_transferencia_iguais_ao_lado_da_saida(
    client: AsyncClient, db: AsyncSession, produtos, bling, admin
):
    r = await client.post(
        "/api/estoque/entradas",
        json={"sku": "z2825", "quantidade": 5, "observacao": "compra"},
        headers={"Idempotency-Key": "chave-ent-lado-1"},
    )
    assert r.json()["estado"] == "ok"
    r = await _post(client, "z2825", 6, "chave-sai-lado-1", "avaria")
    assert r.json()["estado"] == "ok"
    corpo = {"linhas": [{"origem": "a004.cd", "destino": "a004.pi", "quantidade": 3}]}
    r = await client.post(
        "/api/estoque/transferencias", json=corpo, headers={"Idempotency-Key": "transf-lado-1"}
    )
    assert r.status_code == 200, r.text
    (e,) = (await db.execute(select(EstoqueEntrada))).scalars().all()
    (s,) = await _saidas(db)
    assert [(x["pid"], x["op"], x["qtd"], x["obs"]) for x in bling.lancamentos[:2]] == [
        (Z2825, "E", 5, f"compra · Entrada DaVinci #{e.numero} · harry potter"),
        (Z2825, "S", 6, f"avaria · Saída DaVinci #{s.numero} · harry potter"),
    ]
    assert [(x["pid"], x["op"], x["qtd"]) for x in bling.lancamentos[2:]] == [
        (A004_CD, "S", 3),
        (A004_PI, "E", 3),
    ]
    assert bling.saldos[Z2825] == (0, 0) and bling.saldos[A004_CD] == (7, 7)
