"""M-624 (07/12/2026): produto com quantidade em lote aberto da Compras não é excluído.

Pedido do dono (Prévia 114): o product.delete (POST /api/erp-local/commands, Estoque › Produtos)
recusa o produto com quantidade maior que 0 em lote aberto da Compras, com a mesma leitura da tela
Compras, código exato com a tag e sem diferenciar maiúscula; tudo ou nada; sem a leitura dos lotes,
recusa tudo. Rota nova, só leitura: POST /api/erp-local/produtos/recusas {skus} → {recusas}.

O ERP não lê o banco do DaVinci: o robô (erp_worker) lê os lotes a cada rodada e guarda a cópia
no ERP (erp_local/lotes_abertos.py). Aqui a SQL do robô roda no banco de teste e a cópia vai para
um ERP de teste (SQLite), como na produção. Só dados FALSOS (nunca o AG299 de verdade); nenhuma
rede.
"""

# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import access as erp_access
from app.erp_local import consulta, homolog, product_details
from app.erp_local import lotes_abertos as la
from app.erp_local.api import create_app
from app.erp_local.core import ERPError, LocalERP
from app.models import ImportLote, ImportLoteItem, ImportProduct
from app.services import importacao_estoque as est
from tests.conftest import TEST_SCHEMA
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    API,
    _logar,
    cena,
)

AVISO = "Não deu para conferir os lotes da Compras agora. Tente de novo."
ROTA = "/api/erp-local/produtos/recusas"
LOCAL = {"X-ERP-Local": "1"}
TRES_LOTES = (
    "Tem 143 no lote AG299, 20 no lote AG300 e 5 no lote i30 da Compras, que ainda estão abertos."
)


@pytest.fixture(autouse=True)
def _cadastro_do_erp_fora(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tela Compras, depois da M-615, lê também o cadastro do ERP pela rede interna; aqui não há
    ERP (como em tests/test_importacao_estoque_m270). Sem a M-615, não muda nada."""

    async def _fora() -> None:
        return None

    monkeypatch.setattr(est, "situacoes_do_erp", _fora, raising=False)


# ─── o DaVinci (Compras) e o ERP de teste ──────────────────────────────────


class Compras:
    """Lotes e linhas da tela Compras no banco de teste."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.linhas: dict[tuple[str, str], ImportProduct] = {}

    async def lote(self, nome, itens, *, categoria="celular", fechado=False) -> ImportLote:
        lote = ImportLote(
            nome=nome,
            categoria=categoria,
            abertura=date(2026, 11, 26),
            fechamento=date(2026, 12, 5) if fechado else None,
        )
        self.db.add(lote)
        await self.db.flush()
        for sku, quantidade in itens.items():
            linha = self.linhas.get((categoria, sku))
            if linha is None:
                linha = ImportProduct(categoria=categoria, sku=sku, modelo_bling=f"Modelo {sku}")
                self.db.add(linha)
                await self.db.flush()
                self.linhas[(categoria, sku)] = linha
            self.db.add(ImportLoteItem(lote_id=lote.id, product_id=linha.id, quantidade=quantidade))
        await self.db.commit()
        return lote

    async def fechar(self, lote: ImportLote) -> None:
        await self.db.execute(
            update(ImportLote).where(ImportLote.id == lote.id).values(fechamento=date(2026, 12, 7))
        )
        await self.db.commit()


async def _ler(db: AsyncSession):
    """A SQL do robô no banco de teste, com a resposta como bling_mirror.read_local a devolve."""
    sql = la.LOTES_SQL.replace("davinci.", f'"{TEST_SCHEMA}".')
    connection = await db.connection()
    valor = (await connection.exec_driver_sql(sql)).scalar_one()
    return json.loads(valor) if isinstance(valor, str) else valor


async def _robo(db: AsyncSession, erp: LocalERP) -> None:
    """Uma volta do robô: lê os lotes no DaVinci (banco de teste) e guarda a cópia no ERP."""
    await db.commit()
    valor = await _ler(db)
    pedidas = []
    la.atualizar(erp, lambda sql: pedidas.append(sql) or valor)
    assert pedidas == [la.LOTES_SQL]


class ERP:
    """O ERP de teste (SQLite) com as rotas de verdade."""

    def __init__(self, tmp_path):
        self.app = create_app(tmp_path / f"m624-{uuid4().hex[:8]}.sqlite3")
        self.erp: LocalERP = self.app.state.erp
        self.http = TestClient(self.app, base_url="http://127.0.0.1:8765")

    def criar(self, *skus, kit=None):
        for sku in skus:
            pedido = {"sku": sku, "name": f"Produto {sku}"}
            if kit:
                pedido |= {"kind": "kit", "components": [{"sku": p, "quantity": "1"} for p in kit]}
            self.erp.command(f"cria-{sku}", "product.create", pedido)

    def estoque(self, sku, quantidade):
        with self.erp.connection() as con:
            tem = con.execute("SELECT 1 FROM deposits WHERE id='geral'").fetchone()
        if not tem:
            self.erp.command("deposito", "depot.create", {"id": "geral", "name": "Geral"})
        self.erp.command(
            f"entra-{sku}",
            "stock.post",
            {
                "sku": sku,
                "depot": "geral",
                "type": "E",
                "quantity": str(quantidade),
                "reason": "teste M-624",
            },
        )

    def situacao(self, sku):
        with self.erp.connection() as con:
            return product_details.details(con, sku)["status"]

    def itens(self, *skus):
        with self.erp.connection() as con:
            return [{"sku": s, "version": product_details.details(con, s)["version"]} for s in skus]

    def excluir(self, *skus, headers=None):
        return self.http.post(
            "/api/erp-local/commands",
            json={
                "operation_key": f"m624-{uuid4()}",
                "kind": "product.delete",
                "payload": {"items": self.itens(*skus)},
            },
            headers={**LOCAL, **(headers or {})},
        )

    def recusas(self, *skus, headers=None):
        return self.http.post(ROTA, json={"skus": list(skus)}, headers={**LOCAL, **(headers or {})})

    def lida_em(self, quando: datetime) -> None:
        with self.erp.connection() as con:
            con.execute("UPDATE compras_lotes_abertos SET lida_em=?", (quando.isoformat(),))

    def copia_gravada(self):
        with self.erp.connection() as con:
            return tuple(con.execute("SELECT linhas,lida_em FROM compras_lotes_abertos").fetchone())

    def exclusoes_gravadas(self):
        with self.erp.connection() as con:
            return con.execute(
                "SELECT count(*) FROM events WHERE kind='product.delete'"
            ).fetchone()[0]


def _recusado(resposta, texto):
    assert resposta.status_code == 409, resposta.text
    assert resposta.json()["message"] == texto


def _aceito(resposta):
    assert resposta.status_code == 200, resposta.text


# ─── item 7 do pedido ──────────────────────────────────────────────────────


async def test_cinco_num_lote_aberto_e_recusado_com_o_texto_e_nada_e_excluido(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT1", {"t1.ci": 5})
    erp.criar("t1.ci")
    await _robo(db, erp.erp)

    texto = "Tem 5 no lote LT1 da Compras, que ainda está aberto."
    resposta = erp.excluir("t1.ci")
    _recusado(resposta, texto)
    assert resposta.json()["code"] == "product_in_open_lot"
    assert erp.situacao("t1.ci") == "active" and erp.exclusoes_gravadas() == 0
    # Pelo comando direto (quem chama o ERP por dentro), a mesma recusa.
    with pytest.raises(ERPError) as recusa:
        erp.erp.command("direto", "product.delete", {"items": erp.itens("t1.ci")})
    assert recusa.value.message == texto and recusa.value.status == 409
    assert erp.situacao("t1.ci") == "active"


async def test_lote_com_nome_em_branco_nao_trava_a_copia(db, tmp_path):
    # 07/12/2026 (M-624): a API da Compras aceita nome em branco. O produto desse lote continua
    # recusado (como "(sem nome)") e o resto da cópia segue em dia.
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("   ", {"t9.ci": 2})
    erp.criar("t9.ci", "t8.ci")
    await _robo(db, erp.erp)
    _recusado(erp.excluir("t9.ci"), "Tem 2 no lote (sem nome) da Compras, que ainda está aberto.")
    _aceito(erp.excluir("t8.ci"))
    assert erp.situacao("t8.ci") == "deleted"


async def test_lote_fechado_e_aceito_e_ao_fechar_a_exclusao_volta(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT0", {"t1.ci": 5}, fechado=True)
    aberto = await compras.lote("LT2", {"t2.ci": 9})
    erp.criar("t1.ci", "t2.ci")
    await _robo(db, erp.erp)

    _aceito(erp.excluir("t1.ci"))
    assert erp.situacao("t1.ci") == "deleted"
    _recusado(erp.excluir("t2.ci"), "Tem 9 no lote LT2 da Compras, que ainda está aberto.")
    await compras.fechar(aberto)
    await _robo(db, erp.erp)
    _aceito(erp.excluir("t2.ci"))
    assert erp.situacao("t2.ci") == "deleted"


async def test_quantidade_zero_e_aceita(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT1", {"t3.ci": 0})
    erp.criar("t3.ci")
    await _robo(db, erp.erp)
    assert erp.recusas("t3.ci").json() == {"recusas": []}
    _aceito(erp.excluir("t3.ci"))
    assert erp.situacao("t3.ci") == "deleted"


async def test_um_recusado_e_um_livre_na_mesma_selecao_nada_e_excluido(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT1", {"t1.ci": 5, "t5.ci": 2})
    erp.criar("t1.ci", "t4.ci", "t5.ci")
    await _robo(db, erp.erp)

    _recusado(erp.excluir("t4.ci", "t1.ci"), "Tem 5 no lote LT1 da Compras, que ainda está aberto.")
    assert erp.situacao("t1.ci") == erp.situacao("t4.ci") == "active"
    # Dois recusados: cada frase com o código na frente.
    _recusado(
        erp.excluir("t1.ci", "t4.ci", "t5.ci"),
        "t1.ci: Tem 5 no lote LT1 da Compras, que ainda está aberto. "
        "t5.ci: Tem 2 no lote LT1 da Compras, que ainda está aberto.",
    )
    assert {erp.situacao(s) for s in ("t1.ci", "t4.ci", "t5.ci")} == {"active"}
    assert erp.exclusoes_gravadas() == 0


async def test_codigo_em_maiusculas_e_recusado_igual_e_a_tag_conta(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    # Na Compras em maiúsculas; no cadastro em minúsculas — e o contrário.
    await compras.lote("LT1", {"T6.CI": 7, "t7.ci": 8})
    erp.criar("t6.ci", "T7.CI", "t6.sp")
    await _robo(db, erp.erp)

    _recusado(erp.excluir("t6.ci"), "Tem 7 no lote LT1 da Compras, que ainda está aberto.")
    _recusado(erp.excluir("T7.CI"), "Tem 8 no lote LT1 da Compras, que ainda está aberto.")
    assert erp.recusas("T6.CI", "t7.ci").json() == {
        "recusas": [
            {
                "sku": "t6.ci",
                "nome": "Produto t6.ci",
                "motivo": "Tem 7 no lote LT1 da Compras, que ainda está aberto.",
            },
            {
                "sku": "T7.CI",
                "nome": "Produto T7.CI",
                "motivo": "Tem 8 no lote LT1 da Compras, que ainda está aberto.",
            },
        ]
    }
    # dg115.ci é outro produto que dg115.sp: a outra tag do mesmo número sai.
    assert erp.recusas("t6.sp").json() == {"recusas": []}
    _aceito(erp.excluir("t6.sp"))
    assert erp.situacao("t6.sp") == "deleted" and erp.situacao("t6.ci") == "active"


async def test_leitura_dos_lotes_falhando_recusa_tudo(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT1", {"t1.ci": 5})
    erp.criar("t1.ci", "livre.ci")
    # O robô nunca leu: nem o produto livre sai, e a rota dá o aviso.
    for selecao in (("livre.ci",), ("t1.ci",), ("livre.ci", "t1.ci")):
        _recusado(erp.excluir(*selecao), AVISO)
        _recusado(erp.recusas(*selecao), AVISO)
    assert erp.situacao("livre.ci") == "active" and erp.exclusoes_gravadas() == 0

    await _robo(db, erp.erp)
    assert erp.recusas("livre.ci").json() == {"recusas": []}
    # Cópia mais velha que o limite: de novo, tudo recusado.
    erp.lida_em(datetime.now(UTC) - la.VALIDADE - timedelta(minutes=1))
    _recusado(erp.excluir("livre.ci"), AVISO)
    _recusado(erp.recusas("livre.ci"), AVISO)
    assert erp.situacao("livre.ci") == "active"
    # Cópia ilegível: o mesmo.
    with erp.erp.connection() as con:
        con.execute(
            "UPDATE compras_lotes_abertos SET linhas='{quebrado',lida_em=?", (erp.erp.now(),)
        )
    _recusado(erp.excluir("livre.ci"), AVISO)
    # Lida de novo: volta.
    await _robo(db, erp.erp)
    _aceito(erp.excluir("livre.ci"))


def test_o_limite_da_copia(tmp_path):
    erp = LocalERP(tmp_path / "limite.sqlite3")
    la.guardar(erp, [["x1.ci", "LT1", 3]])
    with erp.connection() as con:
        lida = datetime.fromisoformat(
            con.execute("SELECT lida_em FROM compras_lotes_abertos").fetchone()[0]
        )
        # 07/12/2026 (M-624): a volta mais lenta vista na produção (11/11/2026, perto do meio-dia:
        # 18 min entre duas voltas, 16,8 só na leitura das lojas) não pode recusar exclusão.
        assert la.copia(con, lida + timedelta(minutes=18)) == {"x1.ci": {"LT1": 3}}
        assert la.copia(con, lida + la.VALIDADE) == {"x1.ci": {"LT1": 3}}
        with pytest.raises(ERPError, match=AVISO):
            la.copia(con, lida + la.VALIDADE + timedelta(seconds=1))
    assert la.VALIDADE == timedelta(minutes=30)


class _FimDoTesteError(Exception):
    pass


def test_o_robo_le_os_lotes_no_comeco_de_cada_volta_e_de_novo_depois_das_lojas(
    tmp_path, monkeypatch
):
    """07/12/2026 (M-624): perto do meio-dia a leitura das lojas da volta completa chega a ~17 min
    (a Shopee, 11/11/2026). O robô lê os lotes no começo de cada volta, rápida ou completa, e, na
    completa, de novo logo depois das lojas e antes do espelho: a leitura lenta das lojas não
    envelhece a cópia. Aqui o laço de verdade (service_loop.main), com o resto trocado por nada."""
    from argparse import Namespace

    from app.erp_local import (
        bling_mirror,
        bling_objects,
        bling_old_orders,
        bling_payables,
        pii,
        recipient_capture,
        reference,
        service_loop,
        tags_envio,
    )

    passos: list[str] = []

    def nada(*_a, **_k):
        return None

    def recusa_referencia(*_a, **_k):
        raise ERPError("teste", "sem referência no teste")

    def lojas(_erp, *, channels=None, **_k):
        passos.append("lojas rápidas" if channels else "lojas todas")
        return {}

    def pausa(_segundos):
        passos.append("pausa")
        if passos.count("pausa") == 2:
            raise _FimDoTesteError

    monkeypatch.setenv("ERP_READ_TRANSPORT", "local")
    monkeypatch.delenv(recipient_capture.CAPTURE_ENV, raising=False)
    monkeypatch.setattr(
        service_loop,
        "arguments",
        lambda: Namespace(
            database=tmp_path / "robo.sqlite3",
            every=300,
            orders_every=60,
            stock_every=0,
            reserva_every=0,
            baixa_every=0,
        ),
    )
    monkeypatch.setattr(service_loop.native_ingest, "release_leases", lambda _erp: {})
    for nome in ("start_stock_loop", "start_reserva_loop", "start_baixa_loop", "daily_check"):
        monkeypatch.setattr(service_loop, nome, nada)
    monkeypatch.setattr(service_loop, "estoque_bridge", lambda: False)
    for nome in ("adopt_new_stores", "adopt_bling_copy_stores", "link_reviewed_stores"):
        monkeypatch.setattr(service_loop, nome, lambda _erp: [])
    monkeypatch.setattr(service_loop, "revive_renewed", lambda _erp: [])
    monkeypatch.setattr(service_loop, "deliver_notices", lambda _erp: {})
    monkeypatch.setattr(service_loop, "reference_reread", lambda _erp, _state: {})
    monkeypatch.setattr(service_loop, "copy_follow", lambda _erp, _state: {})
    monkeypatch.setattr(service_loop, "once", lojas)
    monkeypatch.setattr(reference, "LocalReference", nada)
    monkeypatch.setattr(reference, "ReferenceStore", recusa_referencia)
    monkeypatch.setattr(bling_payables, "run", lambda _erp: {"state": "recent"})
    monkeypatch.setattr(bling_objects, "run", lambda _erp: {"state": "read_ok"})
    monkeypatch.setattr(pii, "purge", lambda _erp: {})
    monkeypatch.setattr(bling_mirror, "run", lambda _erp: passos.append("espelho") or {})
    monkeypatch.setattr(bling_old_orders, "run", nada)
    monkeypatch.setattr(tags_envio, "atualizar", lambda _erp: passos.append("tags"))
    monkeypatch.setattr(la, "atualizar", lambda _erp: passos.append("lotes"))
    monkeypatch.setattr(service_loop.time, "sleep", pausa)

    with pytest.raises(_FimDoTesteError):
        service_loop.main()

    assert passos == [
        # Volta completa (a primeira): no começo e de novo logo depois das lojas, antes do espelho.
        "tags",
        "lotes",
        "lojas todas",
        "lotes",
        "espelho",
        "pausa",
        # Volta rápida: só no começo.
        "tags",
        "lotes",
        "lojas rápidas",
        "pausa",
    ]


def test_leitura_do_robo_falhando_mantem_a_copia_anterior(tmp_path, caplog):
    erp = LocalERP(tmp_path / "robo.sqlite3")
    la.atualizar(erp, lambda _sql: [["X1.CI", "LT1", 3]])
    with erp.connection() as con:
        antes = tuple(con.execute("SELECT linhas,lida_em FROM compras_lotes_abertos").fetchone())
        assert la.copia(con) == {"x1.ci": {"LT1": 3}}

    def caiu(_sql):
        raise ERPError("source_unavailable", "Não foi possível ler o espelho do Bling.", 502)

    caplog.set_level(logging.WARNING, logger="erp.lotes_abertos")
    for leitura in (
        caiu,
        lambda _sql: {"x": 1},  # resposta estranha
        lambda _sql: [["x1.ci", "LT1", 0]],  # quantidade que a SQL nunca manda
        lambda _sql: [["x1.ci", "", 3]],
    ):
        la.atualizar(erp, leitura)  # nunca para a rodada do robô
        with erp.connection() as con:
            depois = tuple(
                con.execute("SELECT linhas,lida_em FROM compras_lotes_abertos").fetchone()
            )
        assert depois == antes
    assert caplog.text.count("lotes abertos da Compras não lidos") == 4
    # Sem lote aberto nenhum também é leitura (a cópia fica em dia, vazia).
    la.atualizar(erp, lambda _sql: [])
    with erp.connection() as con:
        assert la.copia(con) == {}


async def test_a_rota_e_o_product_delete_dao_o_mesmo_resultado(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("AG9", {"tp1.ci": 143, "tp3.ci": 143})
    erp.criar("tp1.ci", "tp2.ci", "tp3.ci", "tp4.ci", "tp5.ci", "tp6.ci")
    erp.criar("tp5.ci+tp6.ci", kit=["tp5.ci", "tp6.ci"])
    erp.estoque("tp2.ci", 3)
    erp.estoque("tp3.ci", 3)
    await _robo(db, erp.erp)

    lote = "Tem 143 no lote AG9 da Compras, que ainda está aberto."
    casos = {
        "tp1.ci": lote,  # só lote
        "tp2.ci": "Tem 3 no estoque.",  # só estoque
        "tp3.ci": "Tem 3 no estoque e 143 no lote AG9 da Compras, que ainda está aberto.",
        "tp4.ci": None,  # livre
        "tp5.ci+tp6.ci": None,  # kit
    }
    for sku, motivo in casos.items():
        rota = erp.recusas(sku)
        assert rota.status_code == 200, rota.text
        esperado = (
            [] if motivo is None else [{"sku": sku, "nome": f"Produto {sku}", "motivo": motivo}]
        )
        assert rota.json() == {"recusas": esperado}
        exclusao = erp.excluir(sku)
        # Recusado na rota ⇔ recusado no product.delete; a parte do lote com a mesma frase.
        assert (exclusao.status_code == 409) == bool(esperado), (sku, exclusao.text)
        if sku in ("tp1.ci", "tp3.ci"):
            assert exclusao.json()["message"] == lote
        if sku == "tp2.ci":  # a mensagem de estoque de hoje do product.delete fica
            assert exclusao.json()["message"] == "Para excluir, tp2.ci ainda tem estoque."
    # Todos juntos: a rota lista cada recusado uma vez; o product.delete não exclui nada.
    juntos = erp.recusas("tp1.ci", "TP1.CI", "tp2.ci", "tp3.ci", "nao.existe")
    assert [r["sku"] for r in juntos.json()["recusas"]] == ["tp1.ci", "tp2.ci", "tp3.ci"]
    assert erp.excluir("tp1.ci", "tp2.ci", "tp3.ci").status_code == 409
    assert erp.situacao("tp1.ci") == "active"
    # Sem a cópia em dia, as duas dão o aviso.
    erp.lida_em(datetime.now(UTC) - timedelta(hours=1))
    _recusado(erp.recusas("tp1.ci"), AVISO)
    _recusado(erp.excluir("tp1.ci"), AVISO)


async def test_kit_sozinho_e_aceito_e_produto_com_os_kits_e_recusado_inteiro(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("AG9", {"pk.ci": 143})
    erp.criar("pk.ci", "a1.ci", "a2.ci")
    erp.criar("pk.ci+a1.ci", kit=["pk.ci", "a1.ci"])
    erp.criar("pk.ci+a2.ci", kit=["pk.ci", "a2.ci"])
    await _robo(db, erp.erp)

    texto = "Tem 143 no lote AG9 da Compras, que ainda está aberto."
    _recusado(erp.excluir("pk.ci+a1.ci", "pk.ci", "pk.ci+a2.ci"), texto)
    assert {erp.situacao(s) for s in ("pk.ci", "pk.ci+a1.ci", "pk.ci+a2.ci")} == {"active"}
    assert [
        r["sku"] for r in erp.recusas("pk.ci+a1.ci", "pk.ci", "pk.ci+a2.ci").json()["recusas"]
    ] == ["pk.ci"]
    # Kit não tem lote: sozinho, sai.
    _aceito(erp.excluir("pk.ci+a1.ci"))
    assert erp.situacao("pk.ci+a1.ci") == "deleted" and erp.situacao("pk.ci") == "active"


# ─── textos do pedido ──────────────────────────────────────────────────────


def test_textos_do_pedido():
    assert (
        la.motivo(None, {"AG299": 143})
        == "Tem 143 no lote AG299 da Compras, que ainda está aberto."
    )
    assert la.motivo(None, {"AG300": 20, "AG299": 143}) == (
        "Tem 143 no lote AG299 e 20 no lote AG300 da Compras, que ainda estão abertos."
    )
    assert la.motivo(None, {"i30": 5, "AG300": 20, "AG299": 143}) == TRES_LOTES
    assert la.motivo(3, {}) == "Tem 3 no estoque."
    assert la.motivo(3, {"AG299": 143}) == (
        "Tem 3 no estoque e 143 no lote AG299 da Compras, que ainda está aberto."
    )
    assert (
        la.motivo(None, {"EL06": 1535})
        == "Tem 1.535 no lote EL06 da Compras, que ainda está aberto."
    )
    assert [la.numero(n) for n in (0, 3, 1535, 1234567, "2.500", "-3.000")] == [
        "0",
        "3",
        "1.535",
        "1.234.567",
        "2,5",
        "-3",
    ]
    assert "Bling" not in la.AVISO + la.motivo(3, {"a": 1, "b": 2})


async def test_tres_lotes_em_ordem_alfabetica_pela_rota(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("i30", {"t9.ci": 5})
    await compras.lote("AG300", {"t9.ci": 20})
    await compras.lote("AG299", {"t9.ci": 143})
    await compras.lote("EL06", {"t8.110": 1535}, categoria="eletro")
    erp.criar("t9.ci", "t8.110")
    await _robo(db, erp.erp)
    motivos = [r["motivo"] for r in erp.recusas("t9.ci", "t8.110").json()["recusas"]]
    assert motivos == [
        TRES_LOTES,
        "Tem 1.535 no lote EL06 da Compras, que ainda está aberto.",
    ]


async def test_codigo_fora_do_cadastro_nao_da_erro(db, tmp_path):
    compras, erp = Compras(db), ERP(tmp_path)
    await compras.lote("LT1", {"fora.ci": 4})
    await _robo(db, erp.erp)
    assert erp.recusas("fora.ci", "", "nada").json() == {"recusas": []}
    assert erp.recusas().json() == {"recusas": []}
    ruim = erp.http.post(ROTA, json={"skus": "fora.ci"}, headers=LOCAL)
    assert ruim.status_code == 422 and ruim.json()["code"] == "invalid_skus"


# ─── a SQL do robô = a leitura da tela Compras ─────────────────────────────


async def test_a_sql_do_robo_da_o_mesmo_que_a_tela_compras(client, cena):
    db = cena.db
    compras = Compras(db)
    await compras.lote("AG299", {"dg115.ci": 143, "dg056.ci": 150, "DG053.CI": 93, "dg057.ci": 0})
    await compras.lote("AG300", {"dg115.ci": 20, "dg008.pi": 13})
    await compras.lote("AG100", {"dg115.ci": 50, "dg003.pi": 60}, fechado=True)
    await compras.lote("i30", {"dg115.ci": 5})
    await compras.lote("EL06", {"uaf001m1.110": 1535, "uaf001m1.220": 510}, categoria="eletro")
    await compras.lote("EL05", {"ucm001m1.110": 400}, categoria="eletro", fechado=True)
    await compras.lote("ML1", {}, categoria="mala")
    await compras.lote("ML2", {"b777.20": 12}, categoria="mala")
    _logar(client, cena.dono)

    tela: dict[tuple[str, str], int] = {}
    for categoria in ("celular", "eletro", "mala"):
        r = await client.get(f"{API}/lotes", params={"categoria": categoria})
        assert r.status_code == 200, r.text
        lotes = {lote["id"]: lote for lote in r.json()}
        r = await client.get(f"{API}/products", params={"categoria": categoria})
        assert r.status_code == 200, r.text
        for linha in r.json():
            for lote_id, quantidade in linha["lote_quantidades"].items():
                if lotes[lote_id]["is_aberto"]:
                    chave = (linha["sku"].strip().lower(), lotes[lote_id]["nome"])
                    tela[chave] = tela.get(chave, 0) + quantidade
    tela = {chave: q for chave, q in tela.items() if q > 0}

    robo = {(codigo, lote): quantidade for codigo, lote, quantidade in await _ler(db)}
    assert robo == tela
    assert robo == {
        ("dg115.ci", "AG299"): 143,
        ("dg056.ci", "AG299"): 150,
        ("dg053.ci", "AG299"): 93,
        ("dg115.ci", "AG300"): 20,
        ("dg008.pi", "AG300"): 13,
        ("dg115.ci", "i30"): 5,
        ("uaf001m1.110", "EL06"): 1535,
        ("uaf001m1.220", "EL06"): 510,
        ("b777.20", "ML2"): 12,
    }


# ─── permissão: a mesma de excluir produto ─────────────────────────────────


async def test_a_rota_tem_a_permissao_de_excluir_produto(tmp_path, monkeypatch):
    erp = ERP(tmp_path)
    erp.criar("livre1.ci", "livre2.ci", "livre3.ci")
    la.guardar(erp.erp, [])
    with erp.erp.connection() as con:
        for actor, perfil in (("fin@x", "financeiro"), ("est@x", "estoque")):
            con.execute("INSERT INTO access_users VALUES (?,?,1,?)", (actor, perfil, erp.erp.now()))
    assert erp_access.route_area(ROTA) == "cadastros"
    assert ROTA in consulta.READ_POSTS and not consulta.refuses("POST", ROTA)
    assert ROTA not in erp_access.FOLLOW_POSTS and ROTA not in erp_access.ADMIN_ROUTES

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_CONSULTA", "1")  # com o modo consulta ligado, as duas passam
    pessoas = {
        "sem perfil": {"X-ERP-Actor": "ninguem@x"},
        "só acompanha": {"X-ERP-Actor": "segue@x", "X-ERP-Role": "user"},
        "sem Cadastros": {"X-ERP-Actor": "fin@x", "X-ERP-Role": "user"},
    }
    for quem, cabecalho in pessoas.items():
        rota, exclusao = (
            erp.recusas("livre1.ci", headers=cabecalho),
            erp.excluir("livre1.ci", headers=cabecalho),
        )
        assert rota.status_code == exclusao.status_code == 403, (quem, rota.text, exclusao.text)
    assert erp.situacao("livre1.ci") == "active"
    for n, cabecalho in enumerate(
        (
            {"X-ERP-Actor": "est@x", "X-ERP-Role": "user"},
            {"X-ERP-Actor": "adm@x", "X-ERP-Role": "admin"},
        ),
        start=1,
    ):
        assert erp.recusas(f"livre{n}.ci", headers=cabecalho).json() == {"recusas": []}
        _aceito(erp.excluir(f"livre{n}.ci", headers=cabecalho))


# ─── a homologação acompanha a cópia da base real ──────────────────────────


def test_a_homologacao_acompanha_a_copia_dos_lotes(tmp_path):
    real = LocalERP(tmp_path / "real.sqlite3")
    la.guardar(real, [["x1.ci", "LT1", 3]])
    assert homolog.seed(real.database, tmp_path / "homolog.sqlite3")
    copia = LocalERP(tmp_path / "homolog.sqlite3")
    la.guardar(real, [["x1.ci", "LT2", 4]])
    homolog.follow(copia, real.database)
    with real.connection() as a, copia.connection() as b:
        linha = "SELECT linhas,lida_em FROM compras_lotes_abertos"
        assert tuple(a.execute(linha).fetchone()) == tuple(b.execute(linha).fetchone())
        assert la.copia(b) == {"x1.ci": {"LT2": 4}}
