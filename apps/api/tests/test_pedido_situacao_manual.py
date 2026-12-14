"""30/11/2026 — Pedidos 2: MUDAR A SITUAÇÃO pela tela (servidor).

`services/pedido_situacao_manual.py` e a rota `POST /api/pedidos-venda/{numero}/situacao` (com o GET
de `routers/pedido_situacoes.py`). O Bling é FALSO (o mesmo do "Alterar",
`tests/test_pedido_alteracoes.py`): nada sai daqui. O pedido é o 310854 (Em aberto, 2 kits).

O que estes testes seguram: só os destinos ATIVOS do quadro, sem Aguardando Cancelamento; a situação
lida na hora; UM PATCH; a linha do histórico com o login e a observação; o espelho acompanha; a nota
em emissão (só a recente) segura.

(O Incluir e o Tirar de 30/11/2026 ficaram com a versão da equipe, M-188/M-189:
`tests/test_pedido_alteracoes_incluir_tirar.py`.)
"""

# ruff: noqa: F811 — `harry` é fixture importada do teste do "Alterar"
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, event, func, insert, select, text, update

from app.config import get_settings
from app.models import (
    Alert,
    BlingKitComponent,
    BlingOrder,
    NfCommand,
    NfFaturamento,
    NfNota,
    Product,
    ProdutoRegra,
    SituacaoBling,
    StoreInfo,
    UserRole,
)
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.services import nf_falta_duimp_ncm
from app.services import pedido_situacao_historico as psh
from app.services import pedido_situacao_manual as manual
from tests.conftest import _test_engine
from tests.test_pedido_alteracoes import (  # noqa: F401 — `harry` é fixture
    BLING_ID,
    ESPELHO_ANTES,
    NUMERO,
    URL,
    BlingFalso,
    _espelho,
    _http,
    _ligar,
    _pedido,
    _produtos,
    _sem_bling_no_texto,
    harry,
)


class Bling(BlingFalso):
    """O falso do "Alterar" mais a troca de situação: `falha_patch` None | "4xx" | "timeout"
    (não aplicou) | "timeout_aplica". A troca aceita grava o histórico, como o cliente real."""

    falha_patch: str | None = None

    async def update_order_situacao(self, bling_id, situacao_id, *, robo=None, observacao=None):
        self.chamadas.append(("PATCH", situacao_id))
        if self.falha_patch == "4xx":
            raise _http(
                400,
                '{"error":{"type":"VALIDATION_ERROR","fields":[{"code":3,'
                '"msg":"Estoque insuficiente para lançar"}]}}',
            )
        if self.falha_patch == "timeout":
            raise httpx.ReadTimeout("sem resposta")
        self.order["situacao"] = {**self.order["situacao"], "id": int(situacao_id)}
        await psh.registrar_troca_davinci(
            int(bling_id), int(situacao_id), robo=robo, observacao=observacao
        )
        if self.falha_patch == "timeout_aplica":
            raise httpx.ReadTimeout("sem resposta")
        return True


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db):
    psh.limpar_memoria()
    await db.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_bling_orders_bling_id_item_index "
            "ON bling_orders (bling_id, item_index)"
        )
    )
    await db.commit()
    yield
    psh.limpar_memoria()
    await db.rollback()
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id == BLING_ID))
    await db.commit()


@pytest_asyncio.fixture
async def quadro(db):
    """As situações e as transições da carga (o conftest não tem a carga)."""
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()


async def _cenario(db, monkeypatch, dono, *, situacao="6", bling_situacao=6, nota=0) -> Bling:
    await _pedido(db, situacao=situacao)
    await _produtos(db, dono)
    return _ligar(monkeypatch, Bling(situacao=bling_situacao, nota=nota))


async def _mudar(client, *, de=6, para=15, observacao=None):
    return await client.post(
        f"{URL}/situacao", json={"de": de, "para": para, "observacao": observacao}
    )


# ─────────────── mudar a situação ───────────────


async def test_o_get_diz_para_onde_o_pedido_pode_ir(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    g = (await client.get(f"{URL}/situacoes")).json()

    assert g["situacao"] == {"id": 6, "nome": "Em aberto"}
    assert g["pode_mudar"] is True and g["motivo"] is None
    ids = [d["id"] for d in g["destinos"]]
    # Do quadro: só as ATIVAS a partir de Em aberto (6 → 9 está desligada), sem Aguardando
    # Cancelamento (só o dono), A–Z.
    assert set(ids) == {12, 15, 21, 83953, 83962}
    assert [d["nome"] for d in g["destinos"]] == sorted(d["nome"] for d in g["destinos"])
    assert bling.chamadas == []  # só banco


async def test_mudar_ok_um_patch_o_historico_e_o_espelho(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    r = await _mudar(client, para=83962, observacao="  cliente pediu para esperar  ")

    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] != "GET"] == [("PATCH", 83962)]
    corpo = r.json()
    assert corpo["situacao"] == {"id": 83962, "nome": "Verificar Cancelamento"}
    assert [d["id"] for d in corpo["destinos"]] == [12]  # 83962 → Cancelado
    (t,) = corpo["trocas"]
    assert (t["de"]["id"], t["para"]["id"]) == (6, 83962)
    assert t["usuario"] == "harry potter"
    assert t["observacao"] == "cliente pediu para esperar"
    assert {x[1] for x in await _espelho(db)} == {"83962"}
    (h,) = (await db.execute(select(PedidoSituacaoHistorico))).scalars().all()
    assert h.usuario_id == harry.id and h.origem == "davinci" and h.fora_da_tabela is False


@pytest.mark.parametrize("para", [9, 83955, 6, 545902])
async def test_destino_fora_do_quadro_recusa_sem_patch(
    client, db, harry, monkeypatch, quadro, para
):
    """6 → 9 está desligada; 83955 é só do dono; 6 → 6 não é troca; 6 → 545902 não existe."""
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=para)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "destino_invalido",
        "message": manual.TEXTOS["destino_invalido"],
    }
    assert bling.chamadas == []
    assert await _espelho(db) == ESPELHO_ANTES


async def test_situacao_que_mudou_desde_que_a_tela_abriu_recusa(
    client, db, harry, monkeypatch, quadro
):
    """A tela mostrava Em aberto; o pedido já está em Em digitação: recusa e o espelho acompanha."""
    bling = await _cenario(db, monkeypatch, harry, bling_situacao=21)
    r = await _mudar(client, de=6, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_mudou"
    assert [c[0] for c in bling.chamadas] == ["GET"]
    assert {x[1] for x in await _espelho(db)} == {"21"}


async def test_recusa_do_patch_diz_o_motivo_e_nada_muda(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "4xx"
    r = await _mudar(client, para=15)
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "recusada" and "Estoque insuficiente para lançar" in d["message"]
    _sem_bling_no_texto(r)
    assert await _espelho(db) == ESPELHO_ANTES
    assert (await db.execute(select(PedidoSituacaoHistorico))).scalars().all() == []


async def test_patch_sem_resposta_um_get_decide(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "timeout"
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "indisponivel"
    assert await _espelho(db) == ESPELHO_ANTES

    bling.falha_patch = "timeout_aplica"
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15), ("PATCH", 15)]
    assert {x[1] for x in await _espelho(db)} == {"15"}


async def test_nota_em_emissao_nao_muda_a_situacao(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["nota_em_emissao"]
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nota_em_emissao"
    assert bling.chamadas == []


async def test_nota_parada_em_processando_ha_horas_nao_segura_a_situacao(
    client, db, harry, monkeypatch, quadro
):
    """Linha esquecida em "processando" (5 em produção em 30/11/2026, de pedidos entregues há mais
    de 40 dias) não é emissão: depois de 30 min parada, a troca passa."""
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == NUMERO)
        .values(updated_at=datetime.now(UTC) - timedelta(minutes=31))
    )
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is True and g["motivo"] is None
    r = await _mudar(client, para=83962)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 83962)]


async def test_sem_destino_no_quadro_a_tela_nao_oferece(client, db, harry, monkeypatch):
    """Sem o quadro (nenhuma transição): nada a oferecer, com a frase."""
    await _cenario(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["sem_destino"]


async def test_observacao_longa_da_422(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=15, observacao="x" * 501)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "observacao_longa"
    assert bling.chamadas == []


# ─────────────── M-304: o pedido sem DUIMP ou sem NCM não segue em frente ───────────────
# A regra é a única da M-301 (services/nf_falta_duimp_ncm.avaliar). O cenário: o 310854 (Em aberto)
# com o kit b112.16.20.24 (Rosa), que abre pela composição em b112.16, b112.20 e b112.24 — o b112.24
# sem NCM —, e o b115.16.20.24 (Sinal), que não abre e tem NCM. 300 produtos com NCM (o mínimo).

NCM_OK = "85171300"
PECAS = {"b112.16": 991216, "b112.20": 991220, "b112.24": 991224}
FRASE = "Falta o NCM do produto b112.24. Cadastre no Estoque para faturar e mudar a situação."
PRESO = {"bloqueado": True, "motivo_bloqueio": FRASE, "produto_bloqueio": "b112.24"}


class _Contador:
    """Conta os comandos SQL mandados ao banco de teste."""

    def __init__(self) -> None:
        self.n = 0

    def _conta(self, *_a, **_k) -> None:
        self.n += 1

    def __enter__(self):
        event.listen(_test_engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", self._conta)


async def _encher_ncm(db, total: int = 300) -> None:
    """Deixa `total` produtos com NCM no banco (completa com chaves de enchimento)."""
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base.like("zzncm%")))
    tem = int(
        await db.scalar(
            select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.ncm.is_not(None))
        )
        or 0
    )
    if total > tem:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzncm{i:04d}", "ncm": NCM_OK} for i in range(total - tem)],
        )
    await db.commit()


@pytest.fixture
def chaves(monkeypatch):
    """As duas chaves da regra só neste teste (começam como nascem: desligadas)."""

    def _por(duimp: str = "desligado", ncm: str = "desligado") -> None:
        monkeypatch.setattr(get_settings(), "nf_exigir_duimp", duimp)
        monkeypatch.setattr(get_settings(), "nf_exigir_ncm", ncm)

    _por()
    return _por


@pytest_asyncio.fixture
async def sem_ncm(db, harry):
    """As peças do kit, a composição e os NCM (o b112.24 sem), com 300 produtos com NCM."""
    for sku, bid in PECAS.items():
        db.add(
            Product(
                user_id=harry.id, sku=sku, name=f"Mala {sku}", situacao="A", bling_product_id=bid
            )
        )
    db.add_all(
        BlingKitComponent(kit_bling_product_id=9112, component_bling_product_id=bid)
        for bid in PECAS.values()
    )
    db.add_all(
        ProdutoRegra(sku_base=b, ncm=NCM_OK) for b in ("b115.16.20.24", "b112.16", "b112.20")
    )
    await db.commit()
    await _encher_ncm(db)
    yield
    await db.rollback()
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == 9112)
    )
    await db.commit()


def _nao_chama_a_regra(monkeypatch):
    async def _nunca(*_a, **_k):
        raise AssertionError("a regra não pode ser lida com as chaves desligadas ou em observar")

    monkeypatch.setattr(nf_falta_duimp_ncm, "avaliar", _nunca)


def _destinos(g) -> dict[int, dict]:
    return {d["id"]: d for d in g["destinos"]}


async def _nada_gravado(db) -> None:
    assert await _espelho(db) == ESPELHO_ANTES
    assert (await db.execute(select(PedidoSituacaoHistorico))).scalars().all() == []
    assert (await db.execute(select(Alert))).scalars().all() == []


def test_m304_a_frase_e_o_texto_longo_da_regra_com_maiuscula():
    falta, bloqueio = nf_falta_duimp_ncm.Falta, nf_falta_duimp_ncm.Bloqueio
    assert manual.frase_do_bloqueio(bloqueio("ativo", (falta("ncm", "dg1021.pi"),))) == (
        "Falta o NCM do produto dg1021.pi. Cadastre no Estoque para faturar e mudar a situação."
    )
    assert manual.frase_do_bloqueio(
        bloqueio("ativo", (falta("duimp", "uco001m1.220"), falta("ncm", "uco001m1.220")))
    ) == (
        "Faltam a DUIMP e o NCM do produto uco001m1.220. Cadastre no Estoque para faturar e mudar "
        "a situação."
    )
    frase = manual.frase_do_bloqueio(bloqueio("ativo", (falta("duimp", "a"),)))
    assert "bling" not in frase.lower()


def test_m304_a_lista_unica_dos_destinos_de_seguir_em_frente():
    assert manual.SEGUIR_EM_FRENTE == {15, 21, 83965, 9, 83953}
    for sid, nome in ((24, "Verificado"), (18, "Venda Agenciada"), (77, " VENDA AGENCIADA ")):
        assert manual.segue_em_frente(sid, nome) is True, nome
    assert manual.segue_em_frente(24, None) is False, "sem o nome na tabela, não"
    for sid in (12, 83962, 83957, 83960, 83955, 6):
        assert manual.segue_em_frente(sid, SITUACOES_DA_CARGA.get(sid)) is False


@pytest.mark.parametrize("modo", ["desligado", "observar"])
async def test_m304_desligado_e_observar_o_get_e_o_mudar_letra_por_letra_como_hoje(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves, modo
):
    """A falta existe, mas a chave não está em "ativo": o GET é o mesmo (nenhum campo novo, as
    mesmas consultas) e o "Salvar" muda, sem a regra ser lida."""
    bling = await _cenario(db, monkeypatch, harry)
    await client.get(f"{URL}/situacoes")  # aquece o que a rota guarda em memória
    with _Contador() as antes:
        hoje = (await client.get(f"{URL}/situacoes")).json()
    chaves(duimp=modo, ncm=modo)
    _nao_chama_a_regra(monkeypatch)
    with _Contador() as agora:
        g = (await client.get(f"{URL}/situacoes")).json()
    assert g == hoje
    assert agora.n == antes.n, "nenhuma consulta a mais"
    assert all(set(d) == {"id", "nome"} for d in g["destinos"])
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]


async def test_m304_ativo_o_get_marca_so_os_destinos_de_seguir_em_frente(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")
    g = (await client.get(f"{URL}/situacoes")).json()
    d = _destinos(g)
    assert set(d) == {12, 15, 21, 83953, 83962}, "a lista continua inteira"
    for sid in (15, 21, 83953):
        assert {k: d[sid][k] for k in PRESO} == PRESO
    for sid in (12, 83962):
        assert set(d[sid]) == {"id", "nome"}, "Cancelado e Verificar Cancelamento ficam livres"
    assert g["pode_mudar"] is True and g["motivo"] is None
    assert bling.chamadas == []  # só banco
    assert (await db.execute(select(Alert))).scalars().all() == [], "o GET não grava"


@pytest.mark.parametrize("para", [15, 21, 83953])
async def test_m304_ativo_mudar_para_frente_409_sem_chamar_fora_e_nada_gravado(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves, para
):
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")
    r = await _mudar(client, para=para, observacao="tentando")
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "falta_duimp_ncm", "message": FRASE}
    _sem_bling_no_texto(r)
    assert bling.chamadas == [], "nada sai daqui (nem a leitura ao vivo)"
    await _nada_gravado(db)


@pytest.mark.parametrize("para", [12, 83962])
async def test_m304_ativo_cancelar_e_verificar_cancelamento_ficam_livres(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves, para
):
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")
    r = await _mudar(client, para=para)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", para)]


async def test_m304_cada_destino_da_lista_e_verificado_e_venda_agenciada_pelo_nome(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    """9 Atendido, 83965 Enviado Etiqueta e, pelo nome da tabela, Verificado e Venda Agenciada."""
    for sid, nome in ((83965, "Enviado Etiqueta"), (24, "Verificado"), (18, "Venda Agenciada")):
        db.add(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    await db.execute(
        update(PedidoTransicao)
        .where(PedidoTransicao.origem_situacao_id == 6, PedidoTransicao.destino_situacao_id == 9)
        .values(ativa=True)
    )
    for d in (83965, 24, 18):
        db.add(
            PedidoTransicao(
                origem_situacao_id=6,
                destino_situacao_id=d,
                estornar_contas=False,
                estornar_estoque=False,
                lancar_estoque=False,
                ativa=True,
            )
        )
    await db.commit()
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")
    d = _destinos((await client.get(f"{URL}/situacoes")).json())
    presos = {sid for sid, x in d.items() if x.get("bloqueado") is True}
    assert presos == {9, 15, 18, 21, 24, 83953, 83965}
    assert set(d) - presos == {12, 83962}
    for para in (9, 24, 18, 83965):
        r = await _mudar(client, para=para)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "falta_duimp_ncm", para
    assert bling.chamadas == []
    await _nada_gravado(db)


async def _nf_nota(db):
    db.add(NfNota(chave="3".zfill(44), pedido_bling=NUMERO, numero="4270", xml=b"<nfe/>"))
    await db.commit()


async def _faturado(db):
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="ok"))
    await db.commit()


async def _na_fila(db):
    db.add(
        NfCommand(
            action="import_avulsa",
            numeros=[NUMERO],
            planilha=b"x",
            nome_arquivo="a.xlsx",
            status="pending",
            attempts=0,
            source="auto",
        )
    )
    await db.commit()


async def _etiqueta(db):
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="pendente", status_etiqueta="ok"))
    await db.commit()


@pytest.mark.parametrize(
    "montar",
    [_nf_nota, _faturado, _na_fila, _etiqueta],
    ids=["nota", "faturado", "fila", "etiqueta"],
)
async def test_m304_com_nota_etiqueta_ou_na_fila_nao_prende(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves, montar
):
    bling = await _cenario(db, monkeypatch, harry)
    await montar(db)
    chaves(ncm="ativo")
    g = (await client.get(f"{URL}/situacoes")).json()
    assert not any("bloqueado" in d for d in g["destinos"])
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]


async def test_m304_fora_de_em_aberto_nao_prende_e_nem_le_a_regra(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    bling = await _cenario(db, monkeypatch, harry, situacao="21", bling_situacao=21)
    chaves(ncm="ativo")
    _nao_chama_a_regra(monkeypatch)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert {15, 83953} <= set(_destinos(g)) and not any("bloqueado" in d for d in g["destinos"])
    r = await _mudar(client, de=21, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]


async def test_m304_kit_pelas_pecas_e_cadastrou_libera(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    """O kit abre nas peças (o b112.24 sem NCM prende); o NCM digitado no próprio kit vale;
    cadastrou a peça: reabrir libera."""
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")
    d = _destinos((await client.get(f"{URL}/situacoes")).json())
    assert d[15]["produto_bloqueio"] == "b112.24"
    db.add(ProdutoRegra(sku_base="b112.16.20.24", ncm=NCM_OK))
    await db.commit()
    assert "bloqueado" not in _destinos((await client.get(f"{URL}/situacoes")).json())[15]
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base == "b112.16.20.24"))
    db.add(ProdutoRegra(sku_base="b112.24", ncm=NCM_OK))
    await db.commit()
    assert "bloqueado" not in _destinos((await client.get(f"{URL}/situacoes")).json())[15]
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]


async def test_m304_menos_de_300_produtos_com_ncm_nao_prende(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    bling = await _cenario(db, monkeypatch, harry)
    await _encher_ncm(db, 299)
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base == "zzncm0000"))
    await db.commit()
    chaves(ncm="ativo")
    g = (await client.get(f"{URL}/situacoes")).json()
    assert not any("bloqueado" in d for d in g["destinos"])
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]


async def test_m304_falha_ao_ler_a_regra_ninguem_preso_e_o_mudar_avisa(
    client, db, harry, monkeypatch, quadro, sem_ncm, chaves
):
    """A leitura falha (no savepoint): o GET não prende nem grava; o "Salvar" muda e deixa o aviso
    por hora da regra no sino."""
    bling = await _cenario(db, monkeypatch, harry)
    chaves(ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(nf_falta_duimp_ncm, "itens_dos_pedidos", _quebra)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert not any("bloqueado" in d for d in g["destinos"])
    assert (await db.execute(select(Alert))).scalars().all() == []
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15)]
    (a,) = (await db.execute(select(Alert))).scalars().all()
    assert a.title == nf_falta_duimp_ncm.TITULO_FALHOU
    assert a.message == nf_falta_duimp_ncm.MENSAGEM_FALHOU


# ─────── 14/12/2026 — de Aguardando Cancelamento para Em aberto: o caminho de sempre ───────
#
# O 313791 (o Marco tentou e a tela só devolveu a recusa do sistema de pedidos). O padrão medido no
# histórico: quem sai do cancelamento passa por Atendido e vai logo para Em aberto. A tela usa a
# função única da liberação (services/liberacao_em_aberto, M-174).

RECUSA_DIRETA = (
    '{"error":{"type":"VALIDATION_ERROR","message":"Erro","fields":[{"code":51,"msg":'
    '"Pedido 310854: Aguardando Cancelamento - Em aberto: Não há transições definidas para '
    'esta entidade"}]}}'
)


class BlingNoCancelamento(Bling):
    """O sistema de pedidos com o pedido em Aguardando Cancelamento: `recusa_direta` recusa
    83955 → 6 (como quase sempre); `falha_no[(de, para)]` = o que aquela troca faz ("4xx",
    "timeout" ou "timeout_aplica")."""

    recusa_direta = True

    def __init__(self, **kw):
        super().__init__(**kw)
        self.falha_no: dict[tuple[int, int], str] = {}

    async def update_order_situacao(self, bling_id, situacao_id, *, robo=None, observacao=None):
        atual = int(self.order["situacao"]["id"])
        if self.recusa_direta and (atual, int(situacao_id)) == (83955, 6):
            self.chamadas.append(("PATCH", situacao_id))
            raise _http(400, RECUSA_DIRETA)
        self.falha_patch = self.falha_no.get((atual, int(situacao_id)))
        return await super().update_order_situacao(
            bling_id, situacao_id, robo=robo, observacao=observacao
        )


async def _no_cancelamento(db, monkeypatch, dono, *, recusa_direta=True) -> BlingNoCancelamento:
    await _pedido(db, situacao="83955")
    await _produtos(db, dono)
    bling = BlingNoCancelamento(situacao=83955)
    bling.recusa_direta = recusa_direta
    return _ligar(monkeypatch, bling)


def _patches(bling) -> list[int]:
    return [c[1] for c in bling.chamadas if c[0] == "PATCH"]


async def _historico(db) -> list[tuple]:
    linhas = (
        (await db.execute(select(PedidoSituacaoHistorico).order_by(PedidoSituacaoHistorico.id)))
        .scalars()
        .all()
    )
    return [(h.de_id, h.para_id, h.usuario_nome, h.observacao, h.origem) for h in linhas]


async def test_do_cancelamento_o_get_oferece_em_aberto(client, db, harry, monkeypatch, quadro):
    bling = await _no_cancelamento(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["situacao"] == {"id": 83955, "nome": "Aguardando Cancelamento"}
    assert {d["id"] for d in g["destinos"]} == {6, 9, 12}
    assert bling.chamadas == []


async def test_do_cancelamento_para_em_aberto_recusada_a_direta_vai_por_atendido(
    client, db, harry, monkeypatch, quadro
):
    """O caso do 313791: a direta é recusada e o pedido segue Atendido e logo Em aberto, com as
    duas trocas no histórico no nome de quem clicou e com a observação dele."""
    bling = await _no_cancelamento(db, monkeypatch, harry)

    r = await _mudar(client, de=83955, para=6, observacao="ATT")

    assert r.status_code == 200, r.text
    assert _patches(bling) == [6, 9, 6]  # a direta (recusada), Atendido, Em aberto
    assert r.json()["situacao"] == {"id": 6, "nome": "Em aberto"}
    assert await _historico(db) == [
        (83955, 9, "harry potter", "ATT", "davinci"),
        (9, 6, "harry potter", "ATT", "davinci"),
    ]
    assert {x[1] for x in await _espelho(db)} == {"6"}
    _sem_bling_no_texto(r)


async def test_do_cancelamento_a_direta_que_passa_e_uma_troca_so(
    client, db, harry, monkeypatch, quadro
):
    bling = await _no_cancelamento(db, monkeypatch, harry, recusa_direta=False)
    r = await _mudar(client, de=83955, para=6)
    assert r.status_code == 200, r.text
    assert _patches(bling) == [6]
    assert [(h[0], h[1]) for h in await _historico(db)] == [(83955, 6)]
    assert {x[1] for x in await _espelho(db)} == {"6"}


async def test_do_cancelamento_recusado_tambem_o_atendido_nada_muda(
    client, db, harry, monkeypatch, quadro
):
    """A direta e o Atendido recusados: o pedido segue no cancelamento e a frase diz o motivo."""
    bling = await _no_cancelamento(db, monkeypatch, harry)
    bling.falha_no[(83955, 9)] = "4xx"

    r = await _mudar(client, de=83955, para=6)

    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "recusada" and "Estoque insuficiente para lançar" in d["message"]
    assert d["message"].endswith("Nada mudou no pedido.")
    assert _patches(bling) == [6, 9]
    assert await _historico(db) == []
    assert {x[1] for x in await _espelho(db)} == {"83955"}
    _sem_bling_no_texto(r)


async def test_do_cancelamento_parou_em_atendido_o_espelho_acompanha_e_a_pessoa_termina(
    client, db, harry, monkeypatch, quadro
):
    """O Atendido passou e a volta para Em aberto não: a tela diz onde parou, o espelho fica em
    Atendido e o clique seguinte (Atendido → Em aberto, uma troca comum) termina."""
    bling = await _no_cancelamento(db, monkeypatch, harry)
    bling.falha_no[(9, 6)] = "timeout"

    r = await _mudar(client, de=83955, para=6)

    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "parou_em_atendido",
        "message": manual.TEXTOS["parou_em_atendido"],
    }
    assert _patches(bling) == [6, 9, 6]
    assert [(h[0], h[1]) for h in await _historico(db)] == [(83955, 9)]
    assert {x[1] for x in await _espelho(db)} == {"9"}
    _sem_bling_no_texto(r)

    bling.falha_no.clear()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["situacao"]["id"] == 9 and 6 in {d["id"] for d in g["destinos"]}
    r = await _mudar(client, de=9, para=6)
    assert r.status_code == 200, r.text
    assert _patches(bling) == [6, 9, 6, 6]
    assert [(h[0], h[1]) for h in await _historico(db)] == [(83955, 9), (9, 6)]
    assert {x[1] for x in await _espelho(db)} == {"6"}


async def test_do_cancelamento_a_volta_sem_resposta_que_aplicou_conta_como_feita(
    client, db, harry, monkeypatch, quadro
):
    bling = await _no_cancelamento(db, monkeypatch, harry)
    bling.falha_no[(9, 6)] = "timeout_aplica"
    r = await _mudar(client, de=83955, para=6)
    assert r.status_code == 200, r.text
    assert _patches(bling) == [6, 9, 6]
    assert {x[1] for x in await _espelho(db)} == {"6"}


async def test_do_cancelamento_sem_leitura_depois_do_erro_e_incerto(
    client, db, harry, monkeypatch, quadro
):
    """O Atendido sem resposta e o GET de conferência também: nada é gravado e a tela avisa."""
    bling = await _no_cancelamento(db, monkeypatch, harry)
    bling.falha_no[(83955, 9)] = "timeout"
    antes_do_get = bling.get_order
    leituras = {"n": 0}

    async def _get(bling_id):
        leituras["n"] += 1
        if leituras["n"] > 2:  # o GET do clique e a releitura da direta passam; a conferência não
            raise httpx.ReadTimeout("sem resposta")
        return await antes_do_get(bling_id)

    monkeypatch.setattr(bling, "get_order", _get)
    r = await _mudar(client, de=83955, para=6)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "incerto"
    assert await _historico(db) == []
    assert {x[1] for x in await _espelho(db)} == {"83955"}


async def test_do_cancelamento_os_outros_destinos_seguem_com_uma_troca_so(
    client, db, harry, monkeypatch, quadro
):
    """Cancelado e Atendido a partir do cancelamento: como sempre, UM PATCH."""
    bling = await _no_cancelamento(db, monkeypatch, harry)
    r = await _mudar(client, de=83955, para=12)
    assert r.status_code == 200, r.text
    assert _patches(bling) == [12]
    assert [(h[0], h[1]) for h in await _historico(db)] == [(83955, 12)]


# ─────── 14/12/2026 — as três equipes de venda também mudam a situação (na cerca delas) ───────
#
# O Marco: "tem que deixar as equipes mudar a situação" / "as 3 equipes vão poder fazer isso". A
# mesma régua do Alterar (11/12/2026): o administrador liberado e as três equipes de venda; quem
# não é administrador só alcança os pedidos das lojas da equipe e das tags de estoque dela.

VER_PEDIDOS = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
LOJA_DO_PEDIDO = "203"  # a loja do pedido do cenário (tests.test_pedido_alteracoes._pedido)


async def _da_equipe(db, make_user, dono, *, nome="israel", equipes=(102,), tags=("mala",)):
    """Uma pessoa de equipe de venda que lê os pedidos, e a loja do pedido na equipe 102."""
    ja_tem = await db.scalar(
        select(func.count())
        .select_from(StoreInfo)
        .where(StoreInfo.bling_store_id == LOJA_DO_PEDIDO)
    )
    if not ja_tem:
        db.add(
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name="loja-israel",
                bling_store_id=LOJA_DO_PEDIDO,
                sales_team=102,
            )
        )
    u = await make_user(
        role=UserRole.USER, email=f"{nome}@davinci-test.com", permissions=VER_PEDIDOS
    )
    u.name, u.sales_teams, u.stock_tags = nome, list(equipes), list(tags)
    await db.commit()
    await db.refresh(u)
    return u


async def test_a_equipe_de_venda_muda_a_situacao_do_pedido_da_loja_dela(
    client, db, harry, make_user, auth_as, monkeypatch, quadro
):
    bling = await _no_cancelamento(db, monkeypatch, harry)
    israel = await _da_equipe(db, make_user, harry)
    auth_as(israel)

    g = await client.get(f"{URL}/situacoes")
    assert g.status_code == 200, g.text
    g = g.json()
    assert (g["pode_mudar"], g["motivo"]) == (True, None)
    assert {d["id"] for d in g["destinos"]} == {6, 9, 12}
    assert not any(d.get("bloqueado") for d in g["destinos"])
    assert (g["pecas"], g["pela_janela"]) == ([], False)

    r = await _mudar(client, de=83955, para=6, observacao="cliente confirmou")
    assert r.status_code == 200, r.text
    assert _patches(bling) == [6, 9, 6]
    assert r.json()["situacao"] == {"id": 6, "nome": "Em aberto"}
    assert await _historico(db) == [
        (83955, 9, "israel", "cliente confirmou", "davinci"),
        (9, 6, "israel", "cliente confirmou", "davinci"),
    ]
    assert {x[1] for x in await _espelho(db)} == {"6"}
    _sem_bling_no_texto(r)

    # Uma troca comum (Em aberto → Em andamento) também é dela.
    r = await _mudar(client, de=6, para=15)
    assert r.status_code == 200, r.text
    assert _patches(bling) == [6, 9, 6, 15]


async def test_a_equipe_nao_alcanca_a_situacao_do_pedido_de_outra_loja_nem_de_outra_tag(
    client, db, harry, make_user, auth_as, monkeypatch, quadro
):
    bling = await _no_cancelamento(db, monkeypatch, harry)
    await _da_equipe(db, make_user, harry)
    fora = {"code": "pedido_nao_encontrado", "message": manual.TEXTOS["pedido_nao_encontrado"]}
    # Londres (101): a loja do pedido é da equipe 102. Israel sem a tag dos produtos: também não.
    londres = await _da_equipe(db, make_user, harry, nome="londres", equipes=(101,))
    sem_tag = await _da_equipe(db, make_user, harry, nome="israel2", tags=("pi",))
    for pessoa in (londres, sem_tag):
        auth_as(pessoa)
        for r in (
            await client.get(f"{URL}/situacoes"),
            await _mudar(client, de=83955, para=6),
        ):
            assert r.status_code == 404, r.text
            assert r.json()["detail"] == fora
    assert bling.chamadas == []
    assert await _historico(db) == []
    assert {x[1] for x in await _espelho(db)} == {"83955"}


async def test_quem_nao_e_administrador_nem_de_equipe_de_venda_nao_abre_as_situacoes(
    client, db, harry, make_user, auth_as, monkeypatch, quadro
):
    bling = await _no_cancelamento(db, monkeypatch, harry)
    await _da_equipe(db, make_user, harry)
    # O pessoal do estoque (lê os pedidos, sem equipe) e a equipe sem o Pedidos.
    do_estoque = await make_user(
        role=UserRole.USER, email="azeroth@davinci-test.com", permissions=VER_PEDIDOS
    )
    do_estoque.stock_tags = ["mala"]
    sem_pedidos = await _da_equipe(db, make_user, harry, nome="semtela")
    sem_pedidos.permissions = {}
    await db.commit()
    for pessoa in (do_estoque, sem_pedidos):
        await db.refresh(pessoa)
        auth_as(pessoa)
        for r in (
            await client.get(f"{URL}/situacoes"),
            await _mudar(client, de=83955, para=6),
        ):
            assert r.status_code == 403, r.text
            assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert bling.chamadas == []


async def test_a_devolucao_por_peca_continua_so_do_administrador(
    client, db, harry, make_user, auth_as, monkeypatch, quadro
):
    """A equipe muda a situação do pedido; gravar peça (`peca`/`pecas`) é do administrador."""
    bling = await _no_cancelamento(db, monkeypatch, harry)
    israel = await _da_equipe(db, make_user, harry)
    auth_as(israel)
    for corpo in (
        {"de": 83955, "para": 6, "peca": "a003"},
        {"de": 83955, "para": 6, "pecas": [{"peca": "a003"}]},
    ):
        r = await client.post(f"{URL}/situacao", json=corpo)
        assert r.status_code == 403, r.text
        d = r.json()["detail"]
        assert d["code"] == "sem_permissao" and d["message"].endswith("Nada mudou.")
        _sem_bling_no_texto(r)
    assert bling.chamadas == []
    assert await _historico(db) == []
