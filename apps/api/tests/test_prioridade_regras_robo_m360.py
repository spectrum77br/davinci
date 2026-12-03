"""M-360 (03/12/2026): o robô da prioridade e as regras por dia e horário, parte 1 (só registra).

- as 3 chaves (e o valor errado): a troca, os PUTs, as consultas ao Bling e ao banco são as mesmas;
  em desligado nada das regras é lido; nos ganchos da NF e do Enfileirar, nada é observado;
- o registro vem depois das trocas gravadas, sem a trava da rodada, com limite de tempo, e qualquer
  falha (sem as tabelas, erro, demora) não muda nada;
- a conta: a hora em que o pedido entrou (bordas, fuso, linha recriada), a ordem das tentativas, o
  saldo do próprio pedido, kit, 2 itens, Flex, .cd e .us, saldo sem resposta;
- o EXEMPLO do dg054 e o GET com o modo.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import delete, event, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

import app.db as app_db
from app.config import Settings, get_settings
from app.models import (
    BlingOrder,
    FlexPedido,
    MargemAudit,
    PrioridadeRegraRegistro,
    Product,
    ProdutoPrioridadeRegra,
    ProdutoRegra,
    UserRole,
)
from app.services import nf_emissao_gerar
from app.services import prioridade_estoque as prio
from app.services import prioridade_regras_robo as robo
from app.services.produto_prioridade_regras import Especifica, Regras
from tests.conftest import TEST_SCHEMA
from tests.test_prioridade_flex import _contas_flex

pytestmark = pytest.mark.asyncio

SP = ZoneInfo("America/Sao_Paulo")
QUI, SAB, DOM = datetime(2026, 12, 3), datetime(2026, 12, 5), datetime(2026, 12, 6)
SEMANA = (0, 1, 2, 3, 4)
MANHA, TARDE = "Seg a Sex 00:00–11:59", "Seg a Sex 12:00–23:59"


def em(dia: datetime, hora: str) -> datetime:
    h = time.fromisoformat(hora)
    return dia.replace(hour=h.hour, minute=h.minute, second=h.second, tzinfo=SP)


# ================================================================ a conta, sozinha

DG054 = Regras(
    (".sp", ".ci"),
    (
        Especifica(SEMANA, time(0), time(11, 59), ".sp"),
        Especifica(SEMANA, time(12), time(23, 59), ".ci"),
    ),
)


def _cache(**saldos: int | None) -> dict:
    """O cache da rodada já cheio ("dg054_sp" → dg054.sp): a conta não consulta nada."""
    return {
        (c := k.replace("__", "+").replace("_", ".")): {"id": i, "sku": c, "stock": v}
        for i, (k, v) in enumerate(saldos.items(), 1)
    }


async def _decidir(
    itens: dict[str, int],
    cache: dict,
    *,
    entrada: datetime | None = None,
    regras: dict[str, Regras] | None = None,
    **extra,
) -> dict[str, tuple[str, str]]:
    regras = regras or {"dg054": DG054}
    destinos = await robo.decidir(
        None,
        cache,
        qtd_por_codigo=itens,
        entrada=entrada or em(QUI, "14:20"),
        regras=regras,
        **{
            "ativas": {b + t for b, r in regras.items() for t in r.tags},
            "estoque_unico": True,
            "existentes": set(cache),
            "reserva": {},
            **extra,
        },
    )
    return {c: (d.codigo, d.regra) for c, d in destinos.items()}


@pytest.mark.parametrize(
    ("entrada", "tag", "regra"),
    [
        (em(QUI, "00:00"), "sp", MANHA),
        (em(QUI, "11:59:59"), "sp", MANHA),
        (em(QUI, "12:00"), "ci", TARDE),
        (em(QUI, "23:59:59"), "ci", TARDE),
        # Domingo 22:00 em São Paulo já é segunda em UTC: vale o domingo (sem específica).
        (em(DOM, "22:00").astimezone(UTC), "sp", "Geral 1º"),
        (em(SAB, "10:00"), "sp", "Geral 1º"),
    ],
)
async def test_a_hora_em_que_o_pedido_entrou(entrada, tag, regra):
    cache = _cache(dg054_ci=117, dg054_sp=155)
    assert await _decidir({"dg054.ci": 1}, cache, entrada=entrada) == {
        "dg054.ci": (f"dg054.{tag}", regra)
    }


async def test_a_ordem_das_tentativas():
    """A específica, as da geral em ordem, a atual e as irmãs; a primeira que cobre a quantidade
    inteira."""
    regras = {"a019": Regras((".sp", ".ra"), (Especifica(SEMANA, time(0), time(23, 59), ".pi"),))}

    async def fica(qtd=2, cod="a019.ci", **saldos):
        destinos = await _decidir({cod: qtd}, _cache(**saldos), regras=regras)
        return destinos[cod]

    tudo = {"a019_pi": 9, "a019_sp": 9, "a019_ra": 9, "a019_ci": 0}
    assert await fica(**tudo) == ("a019.pi", "Seg a Sex 00:00–23:59")
    assert await fica(**{**tudo, "a019_pi": 1}) == ("a019.sp", "Geral 1º")
    assert await fica(**{**tudo, "a019_pi": 1, "a019_sp": 1}) == ("a019.ra", "Geral 2º")
    # Nenhuma das regras: a atual, com o saldo do próprio pedido somado de volta.
    nada = {"a019_pi": 1, "a019_sp": 0, "a019_ra": 1}
    assert await fica(**nada, a019_ci=0) == ("a019.ci", "—")
    assert await fica(**nada, a019_ci=-1) == ("a019.ci", "—")  # nem ela: fica onde está
    # Na 1ª com saldo 0 o item fica: é a peça dele.
    assert await fica(cod="a019.pi", **{**tudo, "a019_pi": 0}) == (
        "a019.pi",
        "Seg a Sex 00:00–23:59",
    )
    # Sem saldo lido (produto sem o número do Bling) não é 0 nem cobre; tag sem produto, também.
    assert await fica(**{**tudo, "a019_pi": None}) == ("a019.sp", "Geral 1º")


async def test_as_irmas_so_com_a_soma_ligada(monkeypatch):
    regras = {"dg054": Regras((".sp",), (Especifica(SEMANA, time(0), time(23, 59), ".ci"),))}
    cache = _cache(dg054_ci=-1, dg054_sp=0, dg054_ra=5)
    ficou = {"dg054.ci": ("dg054.ci", "—")}
    assert await _decidir({"dg054.ci": 1}, cache, regras=regras) == ficou
    monkeypatch.setattr(prio, "_redireciona", lambda cod: True)
    assert await _decidir({"dg054.ci": 1}, cache, regras=regras) == {"dg054.ci": ("dg054.ra", "—")}


async def test_tag_sem_produto_simples_ativo_e_pulada():
    cache = _cache(dg054_ci=5, dg054_sp=5)
    assert await _decidir({"dg054.ci": 1}, cache, ativas={"dg054.sp"}) == {
        "dg054.ci": ("dg054.sp", "Geral 1º")
    }


async def test_cd_us_kit_misturado_e_sem_tag():
    cache = _cache(dg054_ci=5, dg054_sp=5)
    itens = {"dg054.cd": 1, "dg054.us": 1, "dg054.ci+a001.sp": 1, "b025.12": 1, "fake.dg054.ci": 1}
    assert await _decidir(itens, cache) == {
        "dg054.cd": ("dg054.cd", "—"),
        "dg054.us": ("dg054.us", "—"),
    }


async def test_kit_inteiro_pelas_regras_da_1a_peca():
    cache = _cache(dg054_ci__a001_ci=3, dg054_sp__a001_sp=3, a001_ci__dg054_ci=3)
    assert await _decidir({"dg054.sp+a001.sp": 1}, cache) == {
        "dg054.sp+a001.sp": ("dg054.ci+a001.ci", TARDE)
    }
    # A 1ª peça é o a001, sem regras.
    assert await _decidir({"a001.ci+dg054.ci": 1}, cache) == {
        "a001.ci+dg054.ci": ("a001.ci+dg054.ci", "—")
    }


async def test_dois_itens_num_estoque_so():
    """A mais votada entre as 1ªs; se não cobre tudo, entre as 2ªs; depois, como hoje."""
    regras = {"dg054": DG054, "dg053": Regras((".ci", ".sp"))}
    itens = {"dg054.sp": 1, "dg053.sp": 1}
    cheio = {"dg054_ci": 5, "dg053_ci": 5, "dg054_sp": 5, "dg053_sp": 5}

    async def fica(**saldos):
        return await _decidir(itens, _cache(**{**cheio, **saldos}), regras=regras)

    assert await fica() == {"dg054.sp": ("dg054.ci", TARDE), "dg053.sp": ("dg053.ci", "Geral 1º")}
    assert await fica(dg053_ci=0) == {
        "dg054.sp": ("dg054.sp", "Geral 1º"),
        "dg053.sp": ("dg053.sp", "Geral 2º"),
    }
    # Nenhuma tag cobre tudo: item a item, e o .ci do dg054 não falta para o outro.
    assert await fica(dg053_ci=0, dg054_sp=-1) == {
        "dg054.sp": ("dg054.ci", TARDE),
        "dg053.sp": ("dg053.sp", "Geral 2º"),
    }
    # Todo no .ci, que tem tudo, e sem tag das regras que tenha: não se divide, como hoje.
    so_sp = {"dg054": Regras((".sp",)), "dg053": Regras((".sp",))}
    cache = _cache(**{**cheio, "dg053_sp": 0})
    assert await _decidir({"dg054.ci": 1, "dg053.ci": 1}, cache, regras=so_sp) == {
        "dg054.ci": ("dg054.ci", "—"),
        "dg053.ci": ("dg053.ci", "—"),
    }
    # Com a chave do estoque único desligada, cada item vai para a sua.
    cache = _cache(**{**cheio, "dg053_ci": 0})
    assert await _decidir(itens, cache, regras=regras, estoque_unico=False) == {
        "dg054.sp": ("dg054.ci", TARDE),
        "dg053.sp": ("dg053.sp", "Geral 2º"),
    }


async def test_item_a_item_dois_kits_dividem_o_fone():
    """O fone que o 1º kit leva só falta para o 2º quando não há para os dois (como no estoque
    único de hoje, `_cobertura`)."""
    regras = {b: Regras((".sp", ".ci")) for b in ("dg054", "dg053", "dg052", "dg051")}
    itens = {"dg054.ci+a001.ci": 1, "dg053.ci+a001.ci": 1, "dg052.ci": 1, "dg051.sp": 1}
    kits = {f"dg05{n}_{t}__a001_{t}": 1 for n in (3, 4) for t in ("ci", "sp")}
    # Nenhum estoque cobre o pedido inteiro.
    resto = {"dg052_ci": 1, "dg052_sp": 0, "dg051_ci": 0, "dg051_sp": 1, "a001_ci": 500}

    async def fica(fones):
        destinos = await _decidir(itens, _cache(**kits, **resto, a001_sp=fones), regras=regras)
        return [destinos[c] for c in list(itens)[:2]]

    assert await fica(500) == [
        ("dg054.sp+a001.sp", "Geral 1º"),
        ("dg053.sp+a001.sp", "Geral 1º"),
    ]
    assert await fica(1) == [("dg054.sp+a001.sp", "Geral 1º"), ("dg053.ci+a001.ci", "Geral 2º")]


async def test_empate_fica_na_tag_em_que_o_pedido_chegou():
    """No registro, o pedido pode já ter sido levado a outra tag pela conta de hoje."""
    regras = {"dg054": DG054, "dg053": Regras((".sp", ".ci"))}
    cache = _cache(dg054_ci=9, dg053_ci=9, dg054_sp=9, dg053_sp=9)

    async def fica(tag, **extra):
        destinos = await _decidir(
            {f"dg054.{tag}": 1, f"dg053.{tag}": 1}, cache, regras=regras, **extra
        )
        return {codigo[-2:] for codigo, _regra in destinos.values()}

    assert await fica("ci") == {"ci"} and await fica("sp") == {"sp"}
    assert await fica("sp", chegada={"ci"}) == {"ci"}


async def test_o_mesmo_pedido_nao_conta_a_peca_duas_vezes():
    cache = _cache(dg054_ci=1, dg054_sp=0, dg054_ra=0)
    itens = {"dg054.sp": 1, "dg054.ra": 1}
    assert await _decidir(itens, cache, estoque_unico=False) == {
        "dg054.sp": ("dg054.ci", TARDE),
        "dg054.ra": ("dg054.ra", "—"),
    }
    # O que um pedido Flex sem peça segura também não é contado.
    assert await _decidir({"dg054.sp": 1}, cache, reserva={"dg054.ci": 1}) == {
        "dg054.sp": ("dg054.sp", "Geral 1º")
    }


# ================================================================ a rodada


class Bling:
    """Virtual = físico − o que os pedidos em aberto seguram; kit = a peça mais escassa. Anota cada
    chamada; a de saldos em lote é a única que só o registro faz."""

    def __init__(self) -> None:
        self.fisico: dict[str, int] = {}
        self.pedidos: dict[int, list[tuple[str, int]]] = {}
        self.chamadas: list[tuple] = []
        self.extras: list[list[str]] = []
        self.creds = {"refresh_token": "rt"}
        self.saldos_fora = False

    def id_de(self, sku: str) -> int:
        return 1000 + sorted(self.fisico).index(sku)

    def virtual(self, sku: str) -> int:
        pecas = sku.split("+")
        if len(pecas) > 1:
            return min(map(self.virtual, pecas))
        preso = sum(q for itens in self.pedidos.values() for c, q in itens if sku in c.split("+"))
        return self.fisico[sku] - preso

    async def find_active_product_by_sku(self, sku, estrito=False):
        self.chamadas.append(("produto", sku))
        low = sku.lower()
        if low not in self.fisico:
            return None
        return {"id": self.id_de(low), "sku": low, "name": sku, "stock": self.virtual(low)}

    async def get_order(self, bling_id):
        self.chamadas.append(("pedido", bling_id))
        return {
            "id": bling_id,
            "numero": str(bling_id),
            "situacao": {"id": 6},
            "contato": {"id": 1},
            "loja": {"id": 2},
            "observacoes": "",
            "itens": [
                {"id": i, "codigo": c, "quantidade": q, "valor": 10.0, "produto": {"id": 1}}
                for i, (c, q) in enumerate(self.pedidos[bling_id])
            ],
        }

    async def update_order(self, bling_id, body):
        itens = [(i["codigo"], i["quantidade"]) for i in body["itens"]]
        self.chamadas.append(("PUT", bling_id, itens))
        self.pedidos[bling_id] = itens

    async def _request(self, metodo, caminho, *, params):
        assert (metodo, caminho) == ("GET", "/estoques/saldos")
        assert "refresh_token" not in self.creds  # nunca renova o token daqui
        por_id = {str(self.id_de(c)): c for c in self.fisico}
        self.extras.append([por_id[v] for _k, v in params])
        if self.saldos_fora:
            raise TimeoutError
        dados = [
            {
                "produto": {"id": int(v)},
                "saldoVirtualTotal": self.virtual(por_id[v]),
                "saldoFisicoTotal": 0,
            }
            for _k, v in params
        ]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"data": dados})


async def _esvaziar(db: AsyncSession, *modelos) -> None:
    for m in modelos:
        await db.execute(delete(m), execution_options={"synchronize_session": False})
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch) -> AsyncIterator[SimpleNamespace]:
    """A configuração de produção, menos a soma por família; o dg054 com as regras do exemplo."""
    cfg = get_settings()
    monkeypatch.setattr(cfg, "prioridade_substitui_item", True)
    monkeypatch.setattr(cfg, "prioridade_pedido_estoque_unico", True)
    monkeypatch.setattr(cfg, "estoque_familia_redireciona", False)
    monkeypatch.setattr(cfg, "flex_pedido_no_sp", False)
    monkeypatch.setattr(cfg, "prioridade_regras_modo", "observar")
    dono = (await make_user(role=UserRole.ADMIN)).id
    bling = Bling()

    async def _client(_session):
        return bling

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _client)

    async def produtos(**fisico: int) -> None:
        for chave, n in fisico.items():
            sku = chave.replace("__", "+").replace("_", ".")
            bling.fisico[sku] = n
        await _esvaziar(db, Product)
        db.add_all(
            Product(
                user_id=dono,
                sku=s,
                name=s,
                situacao="A",
                formato="E" if "+" in s else "S",
                bling_product_id=bling.id_de(s),
            )
            for s in bling.fisico
        )
        await db.commit()

    async def pedido(numero: int, itens: list[tuple[str, int]], entrou: datetime) -> None:
        bling.pedidos[numero] = list(itens)
        db.add_all(
            BlingOrder(
                numero=str(numero),
                bling_id=numero,
                loja="5001",
                item_index=i,
                item_codigo=c,
                item_quantidade=q,
                situacao="6",
                data=datetime.now(UTC),
                created_at=entrou,
            )
            for i, (c, q) in enumerate(itens)
        )
        await db.commit()

    async def regras(base: str, r: Regras) -> None:
        db.add(ProdutoRegra(sku_base=base, prioridade_estoque=r.geral[0][1:] if r.geral else None))
        if r.geral[1:]:
            db.add(
                ProdutoPrioridadeRegra(
                    sku_base=base, tipo="geral", tags=[t[1:] for t in r.geral[1:]]
                )
            )
        db.add_all(
            ProdutoPrioridadeRegra(
                sku_base=base,
                tipo="especifica",
                dias=list(e.dias),
                hora_inicio=e.de,
                hora_fim=e.ate,
                tags=[e.tag[1:]],
            )
            for e in r.especificas
        )
        await db.commit()

    async def registro() -> dict[tuple[int, str], SimpleNamespace]:
        db.expire_all()
        linhas = (await db.execute(select(PrioridadeRegraRegistro))).scalars().all()
        return {
            (r.bling_id, r.sku_base): SimpleNamespace(
                **{c.key: getattr(r, c.key) for c in PrioridadeRegraRegistro.__table__.columns}
            )
            for r in linhas
        }

    async def ficou() -> dict[int, tuple]:
        """numero → (tag_hoje, tag_regras, regra)"""
        return {n: (r.tag_hoje, r.tag_regras, r.regra) for (n, _b), r in (await registro()).items()}

    await produtos(dg054_ci=117, dg054_sp=155)
    await regras("dg054", DG054)
    yield SimpleNamespace(
        dono=dono,
        bling=bling,
        produtos=produtos,
        pedido=pedido,
        regras=regras,
        registro=registro,
        ficou=ficou,
    )


async def test_exemplo_do_dg054(db, cena):
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "10:15"))
    await cena.pedido(312002, [("dg054.ci", 2)], em(QUI, "14:20"))
    await cena.pedido(312003, [("dg054.ci", 1)], em(QUI, "11:59:40"))  # visto às 12:01
    await cena.pedido(312004, [("dg054.ci", 1)], em(SAB, "10:00"))
    antes = datetime.now(UTC)
    resumo = await prio.prioridade_estoque_sweep()
    assert resumo["trocados"] == 4  # a troca é a de hoje
    esperado = {
        312001: ("sp", "sp", MANHA),
        312002: ("sp", "ci", TARDE),
        312003: ("sp", "sp", MANHA),
        312004: ("sp", "sp", "Geral 1º"),
    }
    assert await cena.ficou() == esperado
    linha = (await cena.registro())[312002, "dg054"]
    assert (linha.numero, linha.sku, linha.quantidade) == ("312002", "dg054.ci", 2)
    assert linha.entrada_em == em(QUI, "14:20") and linha.visto_em >= antes

    # Na volta seguinte (os itens já no .sp) a conta é a mesma e só o que é de cada volta muda.
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == esperado
    depois = (await cena.registro())[312002, "dg054"]
    assert (depois.sku, depois.entrada_em) == ("dg054.ci", linha.entrada_em)
    assert depois.visto_em > linha.visto_em
    assert (await db.execute(select(BlingOrder.item_codigo))).scalars().all() == ["dg054.sp"] * 4


async def test_exemplo_com_o_sp_em_zero(cena):
    await cena.produtos(dg054_sp=0)
    await cena.pedido(312004, [("dg054.ci", 1)], em(SAB, "10:00"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312004: ("ci", "ci", "Geral 2º")}


# ---------------------------------------------------------------- a troca não muda


async def _foto(db: AsyncSession, cena, monkeypatch, chave: str) -> tuple:
    """Uma rodada com a chave: o resumo, as chamadas ao Bling, as trocas gravadas e o que foi ao
    banco."""
    monkeypatch.setattr(get_settings(), "prioridade_regras_modo", chave)
    sqls: list[str] = []

    def anotar(_conn, _cursor, sql, *_):
        sqls.append(sql)

    motor = app_db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", anotar)
    try:
        resumo = await prio.prioridade_estoque_sweep()
    finally:
        event.remove(motor, "before_cursor_execute", anotar)
    db.expire_all()
    itens = (
        await db.execute(
            select(BlingOrder.numero, BlingOrder.item_codigo).order_by(
                BlingOrder.numero, BlingOrder.item_index
            )
        )
    ).all()
    audit = (
        await db.execute(
            select(MargemAudit.pedido_bling, MargemAudit.valor_novo).order_by(MargemAudit.id)
        )
    ).all()
    return resumo, list(cena.bling.chamadas), list(map(tuple, itens)), sorted(audit), sqls


async def _pedidos_variados(db: AsyncSession, cena) -> None:
    cena.bling.chamadas.clear()
    cena.bling.pedidos.clear()
    await _esvaziar(db, BlingOrder, MargemAudit, PrioridadeRegraRegistro)
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg054.ci", 1)], em(QUI, "14:20"))  # o .sp só tem uma peça
    await cena.pedido(312003, [("dg054.sp", 1), ("dg053.ci", 1)], em(QUI, "10:00"))
    await cena.pedido(312004, [("dg053.ci", 1)], em(QUI, "10:00"))
    await cena.pedido(312005, [("dg054.ci+a001.ci", 1)], em(SAB, "10:00"))
    await cena.pedido(312006, [("dg054.us", 1), ("b025.12", 1)], em(SAB, "10:00"))


async def test_a_troca_e_a_mesma_nas_tres_chaves(db, cena, monkeypatch):
    await cena.produtos(
        dg054_sp=2,
        dg053_ci=5,
        dg053_sp=3,
        a001_ci=9,
        a001_sp=9,
        dg054_ci__a001_ci=0,
        dg054_sp__a001_sp=0,
    )
    await cena.regras("dg053", Regras((".sp",)))
    fotos = {}
    for chave in ("desligado", "observar", "ativo", "Observar ", "obsevar", ""):
        await _pedidos_variados(db, cena)
        fotos[chave] = await _foto(db, cena, monkeypatch, chave)
    base = fotos["desligado"]
    assert base[0]["trocados"] >= 3 and any(c[0] == "PUT" for c in base[1])
    tabelas = ("produto_prioridade_regras", "prioridade_regras_registro")
    for chave, foto in fotos.items():
        assert foto[:4] == base[:4], chave
        # As idas ao banco da rodada são as mesmas; com a chave ligada, as das regras vêm depois.
        assert foto[4][: len(base[4])] == base[4], chave
        ligada = chave in ("observar", "ativo", "Observar ")
        assert (len(foto[4]) > len(base[4])) is ligada, chave
        assert any(t in sql for t in tabelas for sql in foto[4]) is ligada, chave


async def test_nf_automatica_e_enfileirar_nao_observam(db, cena):
    """Os ganchos chamam `aplicar_prioridade_estoque` direto, na transação deles."""
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    resumo = await prio.aplicar_prioridade_estoque(db, ["312001"])
    await db.commit()
    assert resumo["trocados"] == 1 and await cena.registro() == {}


async def test_o_registro_vem_depois_das_trocas_gravadas_e_sem_a_trava(db, cena, monkeypatch):
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    visto = {}

    async def observar(_vistos):
        async with app_db.session_scope() as outra:
            visto["item"] = (await outra.execute(select(BlingOrder.item_codigo))).scalar_one()
            visto["trava"] = (
                await outra.execute(
                    text("SELECT pg_try_advisory_xact_lock(:a, :b)"),
                    {"a": prio.SYNC_NAMESPACE, "b": prio._SWEEP_LOCK_KEY},
                )
            ).scalar_one()

    monkeypatch.setattr(robo, "observar", observar)
    await prio.prioridade_estoque_sweep()
    assert visto == {"item": "dg054.sp", "trava": True}


async def _quebra(_vistos):
    raise RuntimeError("regras fora do ar")


async def _demora(_vistos):
    await asyncio.sleep(30)


@pytest.mark.parametrize("falha", [_quebra, _demora])
async def test_falha_ou_demora_so_vai_para_o_log(db, cena, monkeypatch, falha):
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    monkeypatch.setattr(robo, "observar", falha)
    monkeypatch.setattr(prio, "_OBSERVAR_S", 0.05)
    with capture_logs() as logs:
        resumo = await prio.prioridade_estoque_sweep()
    assert resumo["trocados"] == 1
    assert "prioridade_regras_observar_falhou" in [e["event"] for e in logs]
    assert (await db.execute(select(BlingOrder.item_codigo))).scalar_one() == "dg054.sp"


@pytest.mark.parametrize("tabela", ["produto_prioridade_regras", "prioridade_regras_registro"])
async def test_sem_as_tabelas_no_banco_e_como_desligado(db, cena, tabela):
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    await db.execute(text(f'ALTER TABLE "{TEST_SCHEMA}".{tabela} RENAME TO fora'))
    await db.commit()
    try:
        with capture_logs() as logs:
            resumo = await prio.prioridade_estoque_sweep()
    finally:
        await db.execute(text(f'ALTER TABLE "{TEST_SCHEMA}".fora RENAME TO {tabela}'))
        await db.commit()
    assert resumo["trocados"] == 1 and await cena.registro() == {}
    assert not [e for e in logs if e["log_level"] in ("warning", "error")]


# ---------------------------------------------------------------- o registro


async def test_linha_recriada_mantem_a_hora_guardada(db, cena):
    """O Tirar do painel apaga a linha do item: a que fica pode ter entrado depois."""
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "10:15"))
    await prio.prioridade_estoque_sweep()
    await _esvaziar(db, BlingOrder)
    await cena.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    linha = (await cena.registro())[312001, "dg054"]
    assert (linha.entrada_em, linha.regra) == (em(QUI, "10:15"), MANHA)
    # O item que entrou depois no mesmo pedido usa a mesma hora.
    await cena.produtos(dg053_ci=5, dg053_sp=5)
    await cena.regras("dg053", Regras((".ci", ".sp")))
    await _esvaziar(db, BlingOrder)
    await cena.pedido(312001, [("dg053.sp", 1)], em(QUI, "18:00"))
    await prio.prioridade_estoque_sweep()
    assert (await cena.registro())[312001, "dg053"].entrada_em == em(QUI, "10:15")


async def test_a_hora_e_a_da_linha_mais_antiga(db, cena):
    await cena.produtos(b025_12=3)
    await cena.pedido(312001, [("dg054.ci", 1), ("b025.12", 1)], em(QUI, "14:20"))
    await db.execute(
        text("UPDATE bling_orders SET created_at = :q WHERE item_index = 1"),
        {"q": em(QUI, "10:15")},
    )
    await db.commit()
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: ("sp", "sp", MANHA)}


async def test_produto_sem_2o_nem_especifica_fica_fora(cena):
    await cena.produtos(dg053_ci=5, dg053_sp=5)
    await cena.regras("dg053", Regras((".sp",)))
    await cena.pedido(312001, [("dg053.ci", 1)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg053.ci", 1), ("dg054.ci", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert list(await cena.registro()) == [(312002, "dg054")]
    assert cena.bling.extras == []  # a rodada já tinha lido tudo


async def test_kit_o_mesmo_numero_duas_vezes_e_a_tag_cd(cena):
    await cena.produtos(a001_ci=9, a001_sp=9, dg054_ci__a001_ci=0, dg054_sp__a001_sp=0)
    await cena.pedido(312001, [("DG054.ci+a001.ci", 3)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg054.ci", 1), ("dg054.sp", 2)], em(QUI, "14:20"))
    await cena.pedido(312003, [("dg054.cd", 1)], em(QUI, "14:20"))
    await cena.pedido(312004, [("dg054.ci+a001.sp", 1)], em(QUI, "14:20"))  # misturado
    await prio.prioridade_estoque_sweep()
    registro = await cena.registro()
    assert {k: (r.quantidade, r.tag_hoje, r.tag_regras, r.regra) for k, r in registro.items()} == {
        (312001, "dg054+a001"): (3, "sp", "ci", TARDE),
        (312002, "dg054"): (3, "sp", "ci", TARDE),
        (312003, "dg054"): (1, "cd", "cd", "—"),
    }


async def test_flex_vem_antes_e_fica_fora_do_registro(db, cena, monkeypatch):
    """O pedido Flex leva a última peça do .sp: as regras não contam com ela."""
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    contas = await _contas_flex(db, cena.dono, monkeypatch)
    await cena.produtos(dg054_sp=1)
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "10:15"))
    await cena.pedido(312009, [("dg054.ci", 1)], em(QUI, "10:15"))
    db.add(FlexPedido(bling_id=312009, plataforma="ml", integration_id=contas["sbc"]))
    await db.commit()
    await prio.prioridade_estoque_sweep()
    assert cena.bling.pedidos[312009] == [("dg054.sp", 1)]
    assert await cena.ficou() == {312001: ("ci", "ci", "Geral 2º")}


async def test_pedido_reconhecido_como_flex_depois_sai_do_registro(db, cena, monkeypatch):
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    contas = await _contas_flex(db, cena.dono, monkeypatch)
    await cena.pedido(312009, [("dg054.ci", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312009: ("sp", "ci", TARDE)}
    db.add(FlexPedido(bling_id=312009, plataforma="ml", integration_id=contas["sbc"]))
    await db.commit()
    await prio.prioridade_estoque_sweep()
    assert await cena.registro() == {}


async def test_desconta_o_que_a_conta_ja_deu(cena):
    """Uma peça no .ci para dois pedidos da tarde: o mais antigo leva."""
    await cena.produtos(dg054_ci=1, dg054_sp=9)
    await cena.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: ("sp", "ci", TARDE), 312002: ("sp", "sp", "Geral 1º")}


async def test_os_saldos_sao_os_de_antes_das_trocas(cena):
    """O 312001 (sem regras para a hora dele, a de hoje o leva ao .sp) tira a última peça de lá
    antes de o kit do 312002 ser lido: para as regras ele vai ao .ci e a peça sobra para o kit."""
    await cena.produtos(
        dg054_ci=9, dg054_sp=1, a001_ci=9, a001_sp=9, dg054_ci__a001_ci=0, dg054_sp__a001_sp=0
    )
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg054.ci+a001.ci", 1)], em(QUI, "10:15"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: ("sp", "ci", TARDE), 312002: ("ci", "sp", MANHA)}


async def test_kits_que_dividem_o_fone(cena):
    """Dez modelos e 500 fones em cada tag: o kit que sai de um modelo não tira o saldo dos outros,
    nem na volta em que todos já estão no .sp."""
    modelos = [f"dg2{n:02}" for n in range(10)]
    produtos = {"a001_ci": 500, "a001_sp": 500}
    for m in modelos:
        produtos |= {f"{m}_ci": 8, f"{m}_sp": 50, f"{m}_ci__a001_ci": 0, f"{m}_sp__a001_sp": 0}
        await cena.regras(m, DG054)
    await cena.produtos(**produtos)
    numeros = range(312001, 312031)
    for i, n in enumerate(numeros):
        m = modelos[i % 10]
        await cena.pedido(n, [(f"{m}.ci+a001.ci", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert await cena.ficou() == dict.fromkeys(numeros, ("sp", "ci", TARDE))


@pytest.mark.parametrize(
    ("outro", "ficou", "item", "certo"),
    [
        # Só as regras levam o outro kit ao .sp: o dg053 de lá (com a peça dele) não perde a vez.
        (Regras((".ci",), (DG054.especificas[0],)), ("ci", "sp", MANHA), "sp", "Geral 1º"),
        # Só a conta de hoje leva: o fone que ele tirou não vira um dg053 a mais no .sp.
        (
            Regras((".sp",), (Especifica(SEMANA, time(0), time(23, 59), ".ci"),)),
            None,
            "ci",
            "Geral 2º",
        ),
    ],
)
async def test_o_saldo_do_kit_e_o_da_peca_dele_que_falta(cena, outro, ficou, item, certo):
    await cena.produtos(
        **{f"dg05{n}_{t}__a001_{t}": 0 for n in (3, 5) for t in ("ci", "sp")},
        **{"dg053_ci": 9, "dg053_sp": int(item == "sp"), "dg055_ci": 9, "dg055_sp": 9},
        **{"a001_ci": 500, "a001_sp": 500},
    )
    await cena.regras("dg055", outro)
    await cena.regras("dg053", Regras((".sp", ".ci")))
    await cena.pedido(312001, [("dg055.ci+a001.ci", 1)], em(QUI, "10:15"))
    await cena.pedido(312002, [(f"dg053.{item}+a001.{item}", 1)], em(QUI, "10:15"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {
        312001: ficou or ("sp", "ci", "Seg a Sex 00:00–23:59"),
        312002: (item, item, certo),
    }


async def test_saldo_sem_resposta_fica_para_a_proxima(cena):
    """No .sp (o 1º) a rodada não lê saldo nenhum: o do .ci vem da consulta a mais."""
    await cena.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    cena.bling.saldos_fora = True
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: (None, None, None)}  # visto, ainda sem a conta
    cena.bling.saldos_fora = False
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: ("sp", "ci", TARDE)}
    # Uma volta sem saldo não apaga a conta já feita.
    cena.bling.saldos_fora = True
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: ("sp", "ci", TARDE)}


async def test_o_que_e_da_1a_vez_fica_guardado_mesmo_sem_a_conta(db, cena):
    """A troca de hoje acontece na 1ª volta, com o saldo a mais fora do ar, e a linha do pedido é
    recriada depois: valem o código e a hora da 1ª vez."""
    await cena.produtos(dg053_ci=5, dg053_sp=5, dg053_ra=5)
    manha = Especifica(SEMANA, time(0), time(11, 59), ".ra")
    await cena.regras("dg053", Regras((".sp",), (manha,)))
    await cena.pedido(312001, [("dg053.ci", 2)], em(QUI, "10:15"))
    cena.bling.saldos_fora = True
    await prio.prioridade_estoque_sweep()
    assert cena.bling.pedidos[312001] == [("dg053.sp", 2)]
    await _esvaziar(db, BlingOrder)
    await cena.pedido(312001, [("dg053.sp", 2)], em(QUI, "14:20"))
    cena.bling.saldos_fora = False
    await prio.prioridade_estoque_sweep()
    linha = (await cena.registro())[312001, "dg053"]
    assert (linha.sku, linha.quantidade, linha.entrada_em) == ("dg053.ci", 2, em(QUI, "10:15"))
    assert (linha.tag_hoje, linha.tag_regras, linha.regra) == ("sp", "ra", MANHA)


@pytest.mark.parametrize("chegou", ["ci", "sp"])
async def test_produto_com_a_situacao_vazia_e_ativo(db, cena, chegou):
    """O recém-chegado do Bling: a tela deixa pôr a tag dele na regra."""
    await db.execute(text("UPDATE products SET situacao = NULL WHERE sku = 'dg054.ci'"))
    await db.commit()
    await cena.pedido(312001, [(f"dg054.{chegou}", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert await cena.ficou() == {312001: ("sp", "ci", TARDE)}


async def test_produto_ativo_sem_o_numero_do_bling_fica_sem_saldo_lido(db, cena):
    await db.execute(text("UPDATE products SET bling_product_id = NULL WHERE sku = 'dg054.ci'"))
    await db.commit()
    await cena.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {312001: (None, None, None)}


async def test_empate_na_volta_seguinte(cena):
    """A conta de hoje levou o pedido do .ci ao .sp; pelas regras ele não sairia do .ci."""
    await cena.produtos(dg053_ci=155, dg053_sp=155, dg054_ci=155)
    await cena.regras("dg053", Regras((".sp", ".ci")))
    await cena.pedido(312001, [("dg054.ci", 1), ("dg053.ci", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert {
            b: (r.tag_hoje, r.tag_regras) for (_n, b), r in (await cena.registro()).items()
        } == {
            "dg054": ("sp", "ci"),
            "dg053": ("sp", "ci"),
        }


async def test_cem_codigos_por_rodada_e_ninguem_fica_para_tras(cena, monkeypatch):
    monkeypatch.setattr(robo, "_CODIGOS_MAX", 2)
    await cena.produtos(dg053_ci=5, dg053_sp=5)
    await cena.regras("dg053", DG054)
    await cena.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await cena.pedido(312002, [("dg053.sp", 1)], em(QUI, "14:20"))
    for feitos in ({312001}, {312001, 312002}, {312001, 312002}):
        await prio.prioridade_estoque_sweep()
        assert {n for n, (_hoje, tag, _regra) in (await cena.ficou()).items() if tag} == feitos
    # Na 3ª, o visto há mais tempo.
    assert cena.bling.extras == [
        ["dg054.ci", "dg054.sp"],
        ["dg053.ci", "dg053.sp"],
        ["dg054.ci", "dg054.sp"],
    ]


async def test_a_rodada_atrasada_nao_apaga_a_nova(cena):
    linha = {
        "bling_id": 312001,
        "sku_base": "dg054",
        "numero": "312001",
        "sku": "dg054.ci",
        "quantidade": 1,
        "entrada_em": em(QUI, "10:15"),
        "tag_hoje": "sp",
        "tag_regras": "ci",
        "regra": TARDE,
        "visto_em": datetime.now(UTC),
    }
    await robo._gravar([linha])
    velha = {**linha, "tag_regras": "ra", "visto_em": linha["visto_em"] - timedelta(minutes=1)}
    await asyncio.gather(robo._gravar([velha]), robo._gravar([velha]))
    assert await cena.ficou() == {312001: ("sp", "ci", TARDE)}


# ---------------------------------------------------------------- a chave e o GET


async def test_a_chave_e_o_modo_do_get(client, auth_as, cena, make_user, monkeypatch):
    assert Settings.model_fields["prioridade_regras_modo"].default == "desligado"
    auth_as(await make_user(role=UserRole.ADMIN))
    for chave, modo in (
        ("desligado", "desligado"),
        ("observar", "observar"),
        ("ativo", "observar"),
        (" ATIVO ", "observar"),
        ("ligado", "desligado"),
    ):
        monkeypatch.setattr(get_settings(), "prioridade_regras_modo", chave)
        r = await client.get("/api/produto-regras/dg054.ci/prioridade-regras")
        assert (r.status_code, r.json()["modo"]) == (200, modo), chave
