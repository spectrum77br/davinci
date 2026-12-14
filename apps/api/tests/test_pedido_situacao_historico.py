"""M-173 — histórico de situação de cada pedido, em paralelo ao Bling (contrato §4.3).

O BlingClient é o DE VERDADE com o `_request` dublado (nenhuma chamada sai daqui): é ele que grava
a linha do DaVinci depois do PATCH aceito. O que estes testes seguram:

- troca aceita = 1 linha (`de` = último `para`; sem histórico, o espelho `bling_orders`); a volta
  83955 → 9 → 6 = 2 linhas em cadeia; "mesma situação" e recusa não gravam;
- quem fez: a pessoa do clique (login), a pessoa dita por quem chama (Chamados/Devoluções), o
  robô (`quem_fez`) e, sem nada, "DaVinci"; a observação;
- a conferência no quadro: ações previstas copiadas (nada executado), com as seis caixinhas e
  `linha_ativa` (M-543: também da linha Inativa, que continua fora da tabela e com alerta); fora
  da tabela marca e avisa os administradores uma vez por par por dia; sem situação de antes não
  confere;
- a releitura (`upsert_order`): troca de fora vira "Fora do DaVinci", a do DaVinci não duplica
  (nem quando a releitura chega antes da gravação, nem antes do commit do ingest, nem ao mesmo
  tempo, nem com o GET que saiu antes do passo seguinte do DaVinci), pedido novo não gera linha;
- REGRA DE OURO: com a tabela do histórico quebrada (ou lenta), a troca no Bling segue igual —
  uma chamada, sem erro, sem demora — e a releitura grava o pedido do mesmo jeito;
- a rota GET do Pedidos 2 pelo Número (mais nova primeiro, Brasília, quem vê o Pedidos 2).
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text, update
from structlog.testing import capture_logs

from app.historico.contexto import Ator, abrir, fechar
from app.models import Alert, BlingOrder, SituacaoBling, UserRole
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.services import erp_acesso
from app.services import pedido_situacao_historico as psh
from app.services.bling_orders import upsert_order
from app.services.marketplaces.bling import BlingClient

pytestmark = pytest.mark.asyncio

BID = 27548676666
NUMERO = "311214"


# ─────────────── o cenário ───────────────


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
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id.in_([BID, BID + 1, BID + 2])))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("pedido_transicao_fora:%")))
    await db.commit()


@pytest_asyncio.fixture
async def quadro(db):
    """As 13 situações e as 38 transições da carga (o conftest não tem a carga)."""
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


async def _pedido(db, *, situacao: str = "6", bling_id: int = BID, numero: str = NUMERO) -> None:
    db.add(
        BlingOrder(
            id=uuid4(),
            bling_id=bling_id,
            item_index=0,
            numero=numero,
            situacao=situacao,
            item_codigo="b051.24",
            item_quantidade=1,
        )
    )
    await db.commit()


def _raw(situacao: int, *, bling_id: int = BID, numero: str = NUMERO) -> dict:
    return {
        "id": bling_id,
        "numero": numero,
        "situacao": {"id": situacao},
        "itens": [
            {
                "id": 1,
                "codigo": "b051.24",
                "quantidade": 1,
                "valor": "304.00",
                "produto": {"id": 10},
            }
        ],
    }


class BlingDublado:
    """O `_request` do BlingClient de verdade, dublado: PATCH de situação responde 204, 400
    "mesma situação" (código 50) ou 400 de recusa; guarda cada chamada."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str]] = []
        self.situacao: dict[int, int] = {}
        self.recusar: set[int] = set()

    async def request(self, client, method, path, **kw):  # noqa: ANN001
        self.chamadas.append((method, path))
        req = httpx.Request(method, f"https://bling.test{path}")
        partes = path.strip("/").split("/")
        bid, alvo = int(partes[2]), int(partes[4])
        if alvo in self.recusar:
            return httpx.Response(
                400,
                request=req,
                json={"error": {"type": "VALIDATION_ERROR", "description": "Não há transições"}},
            )
        if self.situacao.get(bid) == alvo:
            return httpx.Response(
                400,
                request=req,
                json={
                    "error": {
                        "type": "VALIDATION_ERROR",
                        "fields": [{"code": 50, "msg": "A venda possui a mesma situação"}],
                    }
                },
            )
        self.situacao[bid] = alvo
        return httpx.Response(204, request=req)


@pytest.fixture
def bling(monkeypatch):
    dub = BlingDublado()

    async def _req(self, method, path, **kw):  # noqa: ANN001
        return await dub.request(self, method, path, **kw)

    monkeypatch.setattr(BlingClient, "_request", _req)
    dub.client = BlingClient({"access_token": "teste", "expires_at": 4_000_000_000})
    return dub


async def _linhas(db, bling_id: int = BID) -> list[PedidoSituacaoHistorico]:
    q = (
        select(PedidoSituacaoHistorico)
        .where(PedidoSituacaoHistorico.bling_id == bling_id)
        .order_by(PedidoSituacaoHistorico.quando, PedidoSituacaoHistorico.id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


async def _alertas(db) -> list[Alert]:
    q = (
        select(Alert)
        .where(Alert.dedupe_key.like("pedido_transicao_fora:%"))
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(q)).scalars().all())


# ─────────────── a troca do DaVinci ───────────────


async def test_troca_aceita_grava_uma_linha_com_o_de_do_espelho(db, bling, quadro):
    await _pedido(db, situacao="6")
    assert await bling.client.update_order_situacao(BID, 83955) is True
    [h] = await _linhas(db)
    assert (h.numero, h.de_id, h.para_id, h.origem) == (NUMERO, 6, 83955, "davinci")
    assert (h.usuario_id, h.usuario_nome, h.observacao) == (None, "DaVinci", None)
    assert h.fora_da_tabela is False
    transicao = await db.scalar(
        select(PedidoTransicao.id).where(
            PedidoTransicao.origem_situacao_id == 6, PedidoTransicao.destino_situacao_id == 83955
        )
    )
    assert h.acoes_previstas == {
        "transicao_id": str(transicao),
        "estornar_contas": False,
        "lancar_contas": False,
        "estornar_estoque": True,
        "lancar_estoque": False,
        "retornar_reserva": False,
        "lancar_reserva": False,
        "linha_ativa": True,
        "estado": "nao_executada",
        "motivo": "o Bling comanda o estoque",
    }
    assert await _alertas(db) == []


async def test_volta_por_atendido_vira_duas_linhas_em_cadeia(db, bling, quadro):
    await _pedido(db, situacao="83955")
    with psh.quem_fez(psh.ROBO_MARGEM):
        await bling.client.update_order_situacao(BID, 9)
        await bling.client.update_order_situacao(BID, 6)
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.usuario_nome) for h in hs] == [
        (83955, 9, "Robô da Margem"),
        (9, 6, "Robô da Margem"),
    ]
    assert hs[0].acoes_previstas["lancar_estoque"] is True  # 83955 → 9 lança (LE)
    assert hs[1].acoes_previstas["estornar_estoque"] is True  # 9 → 6 estorna (EE)
    assert not any(h.fora_da_tabela for h in hs)


async def test_mesma_situacao_e_recusa_nao_gravam(db, bling, quadro):
    await _pedido(db, situacao="6")
    bling.situacao[BID] = 6
    assert await bling.client.update_order_situacao(BID, 6) is False
    bling.recusar = {12}
    with pytest.raises(httpx.HTTPStatusError):
        await bling.client.update_order_situacao(BID, 12)
    assert await _linhas(db) == []


async def test_o_robo_por_parametro_e_a_observacao(db, bling, quadro):
    await _pedido(db, situacao="6")
    await bling.client.update_order_situacao(
        BID, 83955, robo="Robô da Logística", observacao="vamos fazer um teste"
    )
    [h] = await _linhas(db)
    assert (h.usuario_nome, h.observacao) == ("Robô da Logística", "vamos fazer um teste")


async def test_a_pessoa_do_clique_vence_o_robo(db, bling, quadro, make_user):
    eu = await make_user(role=UserRole.ADMIN)
    await _pedido(db, situacao="6")
    token = abrir(
        Ator(
            metodo="POST",
            caminho="/api/x",
            grava=True,
            escrita=True,
            user_id=eu.id,
            nome="harry potter",
        )
    )
    try:
        with psh.quem_fez(psh.ROBO_MARGEM):
            await bling.client.update_order_situacao(BID, 83955)
    finally:
        fechar(token)
    # Robô disfarçado de pedido (leitura / rota de robô): não é da pessoa.
    token = abrir(Ator(metodo="GET", caminho="/api/x", user_id=eu.id, nome="harry potter"))
    try:
        with psh.quem_fez(psh.ROBO_MARGEM):
            await bling.client.update_order_situacao(BID, 6)
    finally:
        fechar(token)
    a, b = await _linhas(db)
    assert (a.usuario_id, a.usuario_nome) == (eu.id, "harry potter")
    assert (b.usuario_id, b.usuario_nome) == (None, "Robô da Margem")


async def test_a_pessoa_dita_por_quem_chama(db, bling, quadro, make_user):
    """Os Chamados e as Devoluções sabem quem é (`actor_id`) sem o contexto do clique."""
    eu = await make_user(role=UserRole.USER, email="vinicius@davinci-test.com")
    await _pedido(db, situacao="6")
    with psh.quem_fez(psh.ROBO_CHAMADOS, usuario_id=eu.id):
        await bling.client.update_order_situacao(BID, 83955)
    # Id de quem já não existe: fica o robô (o histórico nunca falha por isso).
    with psh.quem_fez(psh.ROBO_CHAMADOS, usuario_id=uuid4()):
        await bling.client.update_order_situacao(BID, 6)
    a, b = await _linhas(db)
    assert (a.usuario_id, a.usuario_nome) == (eu.id, "vinicius@davinci-test.com")
    assert (b.usuario_id, b.usuario_nome) == (None, "Robô dos Chamados")


async def test_rodar_agora_da_ouvidoria_fica_no_nome_do_robo(
    db, bling, quadro, make_user, robo_margem, monkeypatch
):
    """Ouvidoria › Robô da Margem › "Rodar agora": a varredura roda num BackgroundTask DEPOIS da
    resposta. É trabalho do robô (o Sistema › Histórico já para de marcar a pessoa: `grava` vira
    False, `escrita` não) — a troca fica com "Robô da Margem", não com quem clicou. Pela rota de
    verdade, com o cookie de sessão (o `auth_as` não passa pelo contexto do clique)."""
    from app.config import get_settings
    from app.main import app
    from app.routers import ouvidoria
    from app.security.jwt import issue_session_token

    await robo_margem()
    eu = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    eu.name = "harry potter"
    await db.commit()
    await _pedido(db, situacao="6")

    async def _varredura():  # o que margem_auto_hold._hold_one faz no Bling
        with psh.quem_fez(psh.ROBO_MARGEM):
            await bling.client.update_order_situacao(BID, 83955)
        return {"held": 1}

    monkeypatch.setitem(ouvidoria.RUNNERS, "vigia_margem", lambda: _varredura)
    token, _, _ = issue_session_token(sub=eu.open_id, role="admin")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        c.cookies.set(get_settings().cookie_name, token)
        r = await c.post("/api/ouvidoria/robos/vigia_margem/rodar")
    assert r.status_code == 200, r.text
    [h] = await _linhas(db)
    assert (h.de_id, h.para_id) == (6, 83955)
    assert (h.usuario_id, h.usuario_nome) == (None, "Robô da Margem")


async def test_fora_da_tabela_marca_e_avisa_uma_vez_por_dia(db, bling, quadro):
    await _pedido(db, situacao="15")
    # 15 → 6 não está no quadro; 6 → 9 está, mas Inativa.
    await bling.client.update_order_situacao(BID, 6)
    await bling.client.update_order_situacao(BID, 9)
    await bling.client.update_order_situacao(BID, 6)  # 9 → 6: no quadro
    await bling.client.update_order_situacao(BID, 9)  # 6 → 9 de novo: o mesmo aviso
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.fora_da_tabela) for h in hs] == [
        (15, 6, True),
        (6, 9, True),
        (9, 6, False),
        (6, 9, True),
    ]
    # Sem linha (15 → 6): sem cópia. Linha Inativa (6 → 9, M-543): fora da tabela e com alerta
    # como sempre, mas COM a cópia das caixinhas e `linha_ativa` false.
    assert hs[0].acoes_previstas is None
    for h in (hs[1], hs[3]):
        assert h.acoes_previstas["linha_ativa"] is False
        assert h.acoes_previstas["lancar_estoque"] is True  # 6 → 9: LE
        assert h.acoes_previstas["estado"] == "nao_executada"
    assert hs[2].acoes_previstas["linha_ativa"] is True
    alertas = sorted(await _alertas(db), key=lambda a: a.title)
    assert [a.title for a in alertas] == [
        "Troca de situação fora do quadro: Em aberto → Atendido",
        "Troca de situação fora do quadro: Em andamento → Em aberto",
    ]
    a = alertas[1]
    assert a.escopo == "adm" and a.user_id is None
    assert a.payload == {"origem": "pedido_transicoes", "de": 15, "para": 6, "numero": NUMERO}
    assert a.dedupe_key.startswith("pedido_transicao_fora:15:6:")
    # Outro processo (memória vazia): o dedupe do banco segura.
    psh.limpar_memoria()
    await bling.client.update_order_situacao(BID, 6)
    await bling.client.update_order_situacao(BID, 9)
    assert len(await _alertas(db)) == 2


async def test_m543_acoes_previstas_levam_as_caixinhas_de_reserva_tambem_na_inativa(
    db, bling, quadro
):
    """M-544(e) lê daqui as caixinhas de reserva do momento da troca: Ativa e Inativa, pela troca
    do DaVinci e pela de fora; mudar a caixinha depois não mexe na troca já gravada."""
    t = PedidoTransicao
    # Em aberto → Atendido (Inativa): Retornar reserva marcada; Atendido → Em aberto (Ativa):
    # Lançar reserva e Lançar contas marcadas.
    await db.execute(
        update(t)
        .where(t.origem_situacao_id == 6, t.destino_situacao_id == 9)
        .values(retornar_reserva=True)
    )
    await db.execute(
        update(t)
        .where(t.origem_situacao_id == 9, t.destino_situacao_id == 6)
        .values(lancar_reserva=True, lancar_contas=True)
    )
    await db.commit()
    await _pedido(db, situacao="6")
    await bling.client.update_order_situacao(BID, 9)  # pela linha Inativa
    await bling.client.update_order_situacao(BID, 6)  # pela Ativa
    hs = await _linhas(db)
    caixinhas = (
        "estornar_contas",
        "lancar_contas",
        "estornar_estoque",
        "lancar_estoque",
        "retornar_reserva",
        "lancar_reserva",
        "linha_ativa",
    )
    assert [(h.de_id, h.para_id, h.fora_da_tabela) for h in hs] == [(6, 9, True), (9, 6, False)]
    assert [tuple(h.acoes_previstas[c] for c in caixinhas) for h in hs] == [
        (False, False, False, True, True, False, False),
        (False, True, True, False, False, True, True),
    ]
    # O alerta da Inativa continua (como hoje).
    assert [a.title for a in await _alertas(db)] == [
        "Troca de situação fora do quadro: Em aberto → Atendido"
    ]
    # A troca de fora (releitura) também leva a cópia da Inativa.
    await upsert_order(db, _raw(9))
    await db.commit()
    hs = await _linhas(db)
    assert (hs[-1].de_id, hs[-1].para_id, hs[-1].origem) == (6, 9, "fora")
    assert hs[-1].fora_da_tabela is True
    assert hs[-1].acoes_previstas["retornar_reserva"] is True
    assert hs[-1].acoes_previstas["linha_ativa"] is False
    # Mudar a caixinha depois não mexe na troca já gravada.
    await db.execute(
        update(t)
        .where(t.origem_situacao_id == 6, t.destino_situacao_id == 9)
        .values(retornar_reserva=False)
    )
    await db.commit()
    hs = await _linhas(db)
    assert hs[0].acoes_previstas["retornar_reserva"] is True


async def test_m543_o_quando_e_tomado_antes_de_ler_o_quadro(db, bling, quadro, monkeypatch):
    """O marco da carga da M-543 (`gravado_em`, carimbado depois do commit) só serve à M-540 se
    toda troca com `quando` igual ou depois dele leu o quadro já gravado: nas duas gravações (a do
    DaVinci e a de fora), o `quando` é tomado ANTES de ler a linha do quadro."""
    leituras: list[datetime] = []
    original = psh._conferir

    async def lendo(session, de, para):  # noqa: ANN001
        leituras.append(datetime.now(UTC))
        return await original(session, de, para)

    monkeypatch.setattr(psh, "_conferir", lendo)
    await _pedido(db, situacao="6")
    await bling.client.update_order_situacao(BID, 9)  # a do DaVinci
    await upsert_order(db, _raw(6))  # a de fora (releitura)
    await db.commit()
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem) for h in hs] == [(6, 9, "davinci"), (9, 6, "fora")]
    assert len(leituras) == 2
    for h, leu in zip(hs, leituras, strict=True):
        assert h.quando <= leu, (h.origem, h.quando, leu)


async def test_sem_situacao_de_antes_nao_confere(db, bling, quadro):
    await _pedido(db, situacao="excluido")
    await bling.client.update_order_situacao(BID, 6)
    # Pedido que nem está no espelho.
    await bling.client.update_order_situacao(BID + 1, 6)
    [h] = await _linhas(db)
    [h2] = await _linhas(db, BID + 1)
    assert (h.de_id, h.fora_da_tabela, h.acoes_previstas) == (None, False, None)
    assert (h2.de_id, h2.numero) == (None, None)
    assert await _alertas(db) == []


# ─────────────── a releitura (upsert_order) ───────────────


async def test_troca_de_fora_vira_fora_do_davinci(db, quadro):
    assert await upsert_order(db, _raw(6)) == 1  # pedido novo: sem linha
    await db.commit()
    assert await _linhas(db) == []
    await upsert_order(db, _raw(9))  # alguém pôs em Atendido na tela do Bling
    await db.commit()
    [h] = await _linhas(db)
    assert (h.de_id, h.para_id, h.origem, h.usuario_nome, h.usuario_id, h.observacao) == (
        6,
        9,
        "fora",
        "Fora do DaVinci",
        None,
        None,
    )
    assert h.numero == NUMERO and h.fora_da_tabela is True  # 6 → 9 está Inativa
    await upsert_order(db, _raw(9))  # releitura sem mudança: nada
    await db.commit()
    assert len(await _linhas(db)) == 1
    assert (await db.scalar(select(BlingOrder.situacao).where(BlingOrder.bling_id == BID))) == "9"


async def test_a_troca_do_davinci_nao_duplica_na_releitura(db, bling, quadro):
    await upsert_order(db, _raw(6))
    await db.commit()
    await bling.client.update_order_situacao(BID, 83955)
    await upsert_order(db, _raw(83955))  # o aviso do Bling chega depois
    await db.commit()
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem) for h in hs] == [(6, 83955, "davinci")]
    # Alguém volta para Em aberto por fora: agora sim, uma linha de fora.
    await upsert_order(db, _raw(6))
    await db.commit()
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem) for h in hs] == [
        (6, 83955, "davinci"),
        (83955, 6, "fora"),
    ]


async def test_releitura_antes_da_gravacao_nao_duplica(db, quadro):
    """O aviso do Bling chegou antes de a troca do DaVinci ser gravada: a linha "de fora" é a
    mesma troca e fica com quem fez."""
    await upsert_order(db, _raw(6))
    await db.commit()
    await upsert_order(db, _raw(83955))
    await db.commit()
    assert await psh.registrar_troca_davinci(BID, 83955, robo=psh.ROBO_MARGEM) is True
    [h] = await _linhas(db)
    assert (h.de_id, h.para_id, h.origem, h.usuario_nome) == (6, 83955, "davinci", "Robô da Margem")


async def test_releitura_ainda_sem_commit_nao_duplica(db, bling, quadro):
    """O ingest de um aviso relê o pedido logo depois de o Bling aplicar o PATCH e só faz o commit
    no fim (depois do custo e dos jobs de estoque); a gravação do DaVinci, numa sessão própria,
    chega nesse meio-tempo. A linha "de fora" vai numa sessão própria, com commit curto: a do
    DaVinci a enxerga e a assume — uma linha só, com quem fez."""
    await upsert_order(db, _raw(6))
    await db.commit()
    bling.situacao[BID] = 6
    await upsert_order(db, _raw(83955))  # o ingest ainda não fez o commit
    assert await bling.client.update_order_situacao(BID, 83955) is True
    await db.commit()
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem, h.usuario_nome) for h in hs] == [
        (6, 83955, "davinci", "DaVinci")
    ]


async def test_releitura_e_troca_do_davinci_ao_mesmo_tempo_uma_linha(
    db, bling, quadro, monkeypatch
):
    """As duas gravações do mesmo pedido disputam a última linha do histórico: a trava por pedido
    põe uma depois da outra (sem ela, cada sessão não vê a linha da outra e a mesma troca sai
    duas vezes, uma "Fora do DaVinci" e outra no nome de quem fez)."""
    from app import db as _db

    await upsert_order(db, _raw(6))
    await db.commit()
    bling.situacao[BID] = 6
    conferir = psh._conferir

    async def _devagar(session, de, para):  # as duas no meio da gravação ao mesmo tempo
        await asyncio.sleep(0.3)
        return await conferir(session, de, para)

    monkeypatch.setattr(psh, "_conferir", _devagar)

    async def _ingest() -> None:
        async with _db.session_scope() as s:
            await upsert_order(s, _raw(83955))

    with psh.quem_fez(psh.ROBO_MARGEM):
        await asyncio.gather(_ingest(), bling.client.update_order_situacao(BID, 83955))
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem, h.usuario_nome) for h in hs] == [
        (6, 83955, "davinci", "Robô da Margem")
    ]


async def test_releitura_atrasada_do_degrau_nao_vira_troca_de_fora(db, bling, quadro, monkeypatch):
    """A volta 83955 → 9 → 6: o ingest do aviso do 9 relê o pedido — o GET sai, o Bling ainda tem
    9, e a resposta chega depois de o DaVinci dar o passo seguinte e gravar o 6. A situação lida é
    uma por onde o DaVinci passou DEPOIS que o GET saiu: leitura velha, não troca — sem linha
    "Fora do DaVinci" (6 → 9 nem está ativa) e sem alerta. Pelo ingest de verdade (GET dublado)."""
    from app.services import bling_orders

    await upsert_order(db, _raw(83955))
    await db.commit()
    bling.situacao[BID] = 83955
    antes_do_9 = datetime.now(UTC)  # uma leitura mais velha ainda, que saiu antes do 9

    class _ClienteDoAviso:
        async def get_order(self, bling_id):  # noqa: ANN001
            lido = _raw(9)  # o Bling respondeu 9 ...
            with psh.quem_fez(psh.ROBO_MARGEM):  # ... e o DaVinci deu o passo seguinte
                await bling.client.update_order_situacao(BID, 6)
            return lido

    async def _cliente(session, user_id):  # noqa: ANN001
        return _ClienteDoAviso()

    async def _sem_fila():
        raise RuntimeError("sem fila nos testes")

    monkeypatch.setattr(bling_orders, "_bling_client_for_user", _cliente)
    monkeypatch.setattr(bling_orders, "get_arq_financials_pool", _sem_fila)
    with psh.quem_fez(psh.ROBO_MARGEM):
        await bling.client.update_order_situacao(BID, 9)
    await bling_orders.run_ingest_bling_order(
        db, bling_order_id=BID, user_id=uuid4(), event="order.updated"
    )
    await upsert_order(db, _raw(83955), lido_em=antes_do_9)
    await db.commit()
    await upsert_order(db, _raw(6), lido_em=datetime.now(UTC))  # o aviso do 6
    await db.commit()
    hs = await _linhas(db)
    assert [(h.de_id, h.para_id, h.origem, h.usuario_nome) for h in hs] == [
        (83955, 9, "davinci", "Robô da Margem"),
        (9, 6, "davinci", "Robô da Margem"),
    ]
    assert await _alertas(db) == []
    # O GET que sai depois das linhas do DaVinci e traz 9 é troca de verdade (alguém voltou para
    # Atendido por fora) — também sem saber quando leu.
    await upsert_order(db, _raw(9), lido_em=datetime.now(UTC))
    await db.commit()
    assert [(h.de_id, h.para_id, h.origem) for h in await _linhas(db)][-1] == (6, 9, "fora")
    await upsert_order(db, _raw(6))
    await db.commit()
    assert [(h.de_id, h.para_id, h.origem) for h in await _linhas(db)][-1] == (9, 6, "fora")


# ─────────────── a regra de ouro ───────────────


async def test_com_a_tabela_quebrada_a_troca_segue_igual(db, bling, quadro):
    await _pedido(db, situacao="6")
    await db.execute(
        text("ALTER TABLE pedido_situacao_historico RENAME TO pedido_situacao_historico_q")
    )
    await db.commit()
    try:
        with capture_logs() as logs:
            t0 = time.monotonic()
            mudou = await bling.client.update_order_situacao(BID, 83955)
            gasto = time.monotonic() - t0
        assert mudou is True
        assert bling.chamadas == [("PATCH", f"/pedidos/vendas/{BID}/situacoes/83955")]  # uma só
        assert gasto < 1.5
        assert any(e["event"] == "pedido_situacao_historico_falhou" for e in logs)
        # Disjuntor aberto: a próxima nem tenta (e a troca segue).
        t0 = time.monotonic()
        assert await bling.client.update_order_situacao(BID, 6) is True
        assert time.monotonic() - t0 < 0.5
        # A releitura grava o pedido do mesmo jeito (o savepoint segura o erro).
        psh.limpar_memoria()
        await upsert_order(db, _raw(9))
        await db.commit()
        assert (
            await db.scalar(select(BlingOrder.situacao).where(BlingOrder.bling_id == BID))
        ) == "9"
        assert len(bling.chamadas) == 2
    finally:
        await db.rollback()
        await db.execute(
            text("ALTER TABLE pedido_situacao_historico_q RENAME TO pedido_situacao_historico")
        )
        await db.commit()
    assert await _linhas(db) == []


async def test_historico_lento_nao_atrasa_a_troca(db, bling, quadro, monkeypatch):
    await _pedido(db, situacao="6")
    monkeypatch.setattr(psh, "_TIMEOUT_S", 0.2)

    async def _lento(*a, **k):  # noqa: ANN002, ANN003
        await asyncio.sleep(5)

    monkeypatch.setattr(psh, "_gravar_davinci", _lento)
    t0 = time.monotonic()
    assert await bling.client.update_order_situacao(BID, 83955) is True
    assert time.monotonic() - t0 < 1.0
    assert len(bling.chamadas) == 1


async def test_alerta_que_falha_nao_derruba(db, bling, quadro, monkeypatch):
    await _pedido(db, situacao="15")

    async def _quebra(*a, **k):  # noqa: ANN002, ANN003
        raise RuntimeError("alerts fora")

    monkeypatch.setattr("app.services.alerts.emit_alert", _quebra)
    assert await bling.client.update_order_situacao(BID, 6) is True
    [h] = await _linhas(db)
    assert h.fora_da_tabela is True


# ─────────────── a rota do Pedidos 2 ───────────────


@pytest.fixture
def liberado(monkeypatch):
    def _liberar(email: str) -> None:
        monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({email}))

    return _liberar


async def test_rota_pelo_numero_mais_nova_primeiro(
    client, db, make_user, auth_as, liberado, bling, quadro
):
    eu = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    liberado("harry@davinci-test.com")
    auth_as(eu)
    await _pedido(db, situacao="6")
    await bling.client.update_order_situacao(BID, 83955)
    with psh.quem_fez(psh.ROBO_MARGEM):
        await bling.client.update_order_situacao(BID, 9)
        await bling.client.update_order_situacao(BID, 6)
    # Situação que o catálogo não tem.
    await bling.client.update_order_situacao(BID, 424242, observacao="teste")
    r = await client.get(f"/api/pedidos-venda/{NUMERO}/situacoes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["numero"] == NUMERO
    trocas = body["trocas"]
    assert [(t["de"]["id"], t["para"]["id"]) for t in trocas] == [
        (6, 424242),
        (9, 6),
        (83955, 9),
        (6, 83955),
    ]
    novo = trocas[0]
    assert set(novo) == {
        "id",
        "quando",
        "data",
        "hora",
        "de",
        "para",
        "usuario",
        "observacao",
        "fora_da_tabela",
    }
    assert novo["para"] == {"id": 424242, "nome": "Situação 424242"}
    assert (novo["usuario"], novo["observacao"], novo["fora_da_tabela"]) == (
        "DaVinci",
        "teste",
        True,
    )
    assert novo["quando"].endswith("-03:00")
    assert len(novo["data"]) == 10 and novo["data"][2] == "/" and len(novo["hora"]) == 5
    assert trocas[1]["de"] == {"id": 9, "nome": "Atendido"}
    assert trocas[1]["usuario"] == "Robô da Margem"
    assert trocas[3]["usuario"] == "DaVinci" and trocas[3]["observacao"] is None


async def test_rota_sem_trocas_numero_invalido_e_quem_nao_ve(
    client, db, make_user, auth_as, liberado
):
    eu = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    liberado("harry@davinci-test.com")
    auth_as(eu)
    r = await client.get("/api/pedidos-venda/999999/situacoes")
    # 30/11/2026: o GET também diz para onde o pedido pode ir (aqui, pedido que não existe).
    assert r.status_code == 200 and r.json() == {
        "numero": "999999",
        "trocas": [],
        "situacao": None,
        "destinos": [],
        "pode_mudar": False,
        "motivo": "Pedido não encontrado.",
        # M-837: as peças da devolução por peça (nenhuma aqui) e se a janela D serve (não está
        # em Aguardando Devolução).
        "pecas": [],
        "pela_janela": False,
    }
    r = await client.get("/api/pedidos-venda/31a214/situacoes")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "numero_invalido"
    outro = await make_user(role=UserRole.ADMIN, email="outro@davinci-test.com")
    auth_as(outro)
    r = await client.get(f"/api/pedidos-venda/{NUMERO}/situacoes")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


async def test_rota_com_de_nulo(client, db, make_user, auth_as, liberado, bling, quadro):
    eu = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    liberado("harry@davinci-test.com")
    auth_as(eu)
    await _pedido(db, situacao="excluido")
    await bling.client.update_order_situacao(BID, 6)
    [t] = (await client.get(f"/api/pedidos-venda/{NUMERO}/situacoes")).json()["trocas"]
    assert t["de"] is None and t["para"] == {"id": 6, "nome": "Em aberto"}
