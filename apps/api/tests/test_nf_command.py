"""Outbox da importação avulsa (Fase 3a-4) + superfície M2M do executor.

`POST /api/nf-cadastro/faturamento/enfileirar` gera a planilha POR FATURADOR e
cria um NfCommand (CSV congelado) por faturador, marcando cada pedido como
'processando' em nf_faturamento. O executor local faz poll de
`/agent/lease` (X-Agent-Token), pega o login do faturador + a planilha em
base64, e reporta em `/agent/commands/{id}/result` (done → 'ok', failed →
'erro').
"""

from __future__ import annotations

import base64
import io
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    NfCommand,
    NfEtiqueta,
    NfFaturador,
    NfFaturamento,
    Product,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt
from app.services import nf_emissao_gerar, nf_relatorio

_TOKEN = "nf-agent-test-token"
# Testes que não são sobre a divisão de trabalho pedem TODAS as plataformas —
# sem isso o lease trata a chamada como o consumidor padrão (só Shopee/TikTok/Temu).
_TODAS = ["shopee", "tiktok", "temu", "ml", "amazon"]


async def _async_return(value: object) -> object:
    """`_bling_client_opt` é async — o monkeypatch devolve a coroutine pronta."""
    return value


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _seed_pedido(
    db: AsyncSession, *, numero: str, loja: str, sku: str, nome: str, unit: float,
    bling_id: int = 700001, numeroloja: str | None = None,
) -> None:
    db.add(
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            numeroloja=numeroloja,
            data=datetime(2026, 6, 23, tzinfo=UTC),
            loja=loja,
            situacao="15",
            item_index=0,
            item_codigo=sku,
            item_descricao=nome,
            item_quantidade=1,
            itemvalor=unit,
            nome_destinatario="Cleso Menezes",
            cep_destino="30570050",
            endereco_destino="Rua Emídio Beruto",
            numero_destino="30",
            bairro_destino="Cinquentenário",
            cidade_destino="Belo Horizonte",
            uf_destino="MG",
        )
    )


async def _seed_dois_faturadores(db: AsyncSession, admin: User) -> None:
    """Duas lojas com faturadores distintos + um pedido cada → 2 comandos."""
    f1 = NfFaturador(
        nome="bling avulso", modo="bling", nf_cheia=True,
        sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10",
        ads_power="perfil-A", usuario="user-a", senha_enc=encrypt("segredoA"),
    )
    f2 = NfFaturador(
        nome="bling exclusivo", modo="bling", nf_cheia=False,
        percentual="0.1", sku_fonte="a001", nome_fonte="embalagem",
        ads_power="perfil-B", usuario="user-b", senha_enc=encrypt("segredoB"),
    )
    db.add_all([f1, f2])
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="amazon", account_name="l1",
                     bling_store_id="930001", nf_faturador_id=f1.id))
    db.add(StoreInfo(user_id=admin.id, platform="shopee", account_name="l2",
                     bling_store_id="930002", nf_faturador_id=f2.id))
    await db.flush()
    await _seed_pedido(db, numero="830001", loja="930001", sku="dg053.ci", nome="Capa", unit=500)
    # bling_id próprio: com o mesmo 700001 do 830001, o índice único
    # (bling_id, item_index) — que tests/test_bling_orders_em_andamento_upsert.py
    # cria no schema de teste — derrubava todo teste que roda depois dele.
    await _seed_pedido(db, numero="830002", loja="930002", sku="x1", nome="Produto X",
                       unit=1000, bling_id=700002)
    await db.commit()


@pytest.mark.asyncio
async def test_enfileirar_cria_comando_por_faturador(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["830001", "830002"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["comandos"] == 2
    assert body["pedidos_ok"] == 2
    assert body["pulados"] == []

    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 2
    assert {c.status for c in cmds} == {"pending"}
    # modo 'bling' congela o CSV do relatório de vendas (tela Importar vendas
    # aceita CSV); o arquivo começa com o BOM UTF-8
    assert all(c.planilha and c.nome_arquivo.endswith(".csv") for c in cmds)
    assert all(c.planilha.startswith(b"\xef\xbb\xbf") for c in cmds)
    # cada comando cobre exatamente o pedido da sua loja/faturador
    cobertos = sorted(n for c in cmds for n in c.numeros)
    assert cobertos == ["830001", "830002"]

    # cada pedido virou 'processando' em nf_faturamento
    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert fats["830001"].status_faturamento == "processando"
    assert fats["830002"].status_faturamento == "processando"


@pytest.mark.asyncio
async def test_enfileirar_sem_faturador_422(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    # loja SEM faturador → nenhum bloco gerado
    db.add(StoreInfo(user_id=admin.id, platform="shopee", account_name="l2",
                     bling_store_id="940002"))
    await db.flush()
    await _seed_pedido(db, numero="840002", loja="940002", sku="b", nome="B", unit=100)
    await db.commit()

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["840002"]},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "nf_nenhum_pedido_gerado"


class _FakeBlingSituacao:
    """Captura os PATCH de situação que o motor manda pro Bling e o PUT das
    Observações (recado do sem estoque)."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[int, int]] = []
        self.puts: list[tuple[int, dict]] = []
        self.eventos: list[tuple[str, int]] = []

    async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
        self.chamadas.append((bling_order_id, situacao_id))
        self.eventos.append(("situacao", bling_order_id))

    async def get_order(self, bling_order_id: int) -> dict:
        return {"id": bling_order_id, "observacoes": "obs antiga"}

    async def update_order(self, bling_order_id: int, body: dict) -> dict:
        self.puts.append((bling_order_id, body))
        self.eventos.append(("put", bling_order_id))
        return body


@pytest.mark.asyncio
async def test_enfileirar_pula_pedido_sem_estoque(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Item com saldo virtual negativo não vira NF/etiqueta: o pedido sai da fila
    e vai pra Aguardando Cancelamento (83955) no Bling."""
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=-3))
    db.add(Product(user_id=admin.id, sku="dg053.ci", name="Capa", stock=5))
    await db.commit()
    fake = _FakeBlingSituacao()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["830001", "830002"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["comandos"] == 1
    assert body["pedidos_ok"] == 1
    assert [p["numero"] for p in body["pulados"]] == ["830002"]
    assert "sem estoque" in body["pulados"][0]["motivo"]

    # só o pedido COM estoque foi enfileirado
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830001"]

    # o sem estoque foi pra Aguardando Cancelamento no Bling e localmente,
    # com o recado nas Observações ANTES da situação (o PUT leva o body todo)
    assert fake.chamadas == [(700002, 83955)]
    assert fake.eventos == [("put", 700002), ("situacao", 700002)]
    [(_bid, put)] = fake.puts
    assert put["observacoes"].splitlines()[0].endswith(" - Sem estoque — saldo negativo: x1")
    assert put["observacoes"].endswith("obs antiga")
    situacoes = {
        r.numero: r.situacao
        for r in (
            await db.execute(select(BlingOrder.numero, BlingOrder.situacao))
        ).all()
    }
    assert situacoes["830002"] == "83955"
    assert situacoes["830001"] == "15"

    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert fats["830002"].status_faturamento == "sem_estoque"
    assert fats["830001"].status_faturamento == "processando"
    # M-1009: o mesmo recado das Observações gravado no DaVinci; o que foi para a fila, sem recado.
    assert fats["830002"].recado == "Sem estoque — saldo negativo: x1"
    assert fats["830001"].recado is None


@pytest.mark.asyncio
async def test_enfileirar_bling_recusou_83955_nao_marca_sem_estoque(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """O Bling recusou a Aguardando Cancelamento: o pedido sem estoque fica fora
    da fila, mas SEM a marca 'sem_estoque' no painel (o próximo Enfileirar/
    sweep tenta de novo) — e o motivo diz que o Bling não aceitou."""
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=-3))
    db.add(Product(user_id=admin.id, sku="dg053.ci", name="Capa", stock=5))
    await db.commit()

    class _Recusa(_FakeBlingSituacao):
        async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
            raise RuntimeError("400 situação inválida")

    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(_Recusa())
    )

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["830001", "830002"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pedidos_ok"] == 1
    assert [p["numero"] for p in body["pulados"]] == ["830002"]
    assert "não aceitou" in body["pulados"][0]["motivo"]

    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830001"]
    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert "830002" not in fats or fats["830002"].status_faturamento is None
    situacao = (
        await db.execute(select(BlingOrder.situacao).where(BlingOrder.numero == "830002"))
    ).scalar()
    assert situacao == "15"


@pytest.mark.asyncio
async def test_enfileirar_bling_nao_respondeu_o_saldo_adia_sem_marca(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """A consulta de saldo no Bling falhou para o produto do 830002: ele NÃO
    entra na fila sem conferir o estoque (nem vai pra Aguardando
    Cancelamento) — sai como pulado, sem marca, pra tentar de novo."""
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    pedido = (
        await db.execute(select(BlingOrder).where(BlingOrder.numero == "830002"))
    ).scalar_one()
    pedido.item_produto_id = 555
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=5))
    db.add(Product(user_id=admin.id, sku="dg053.ci", name="Capa", stock=5))
    await db.commit()

    class _SaldoFora(_FakeBlingSituacao):
        async def _request(self, method: str, path: str, params=None):
            raise RuntimeError("429")

    fake = _SaldoFora()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["830001", "830002"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pedidos_ok"] == 1
    assert [p["numero"] for p in body["pulados"]] == ["830002"]
    assert "não respondeu o saldo de x1" in body["pulados"][0]["motivo"]
    assert fake.chamadas == []
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830001"]
    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert "830002" not in fats or fats["830002"].status_faturamento is None


@pytest.mark.asyncio
async def test_enfileirar_pedido_adiado_pela_prioridade_nao_vai_para_aguardando_cancelamento(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """O robô de prioridade não conseguiu consultar o Bling sobre o 830002
    (429): ele fica de fora desta vez, com aviso — sem passar pelo check que o
    mandaria para Aguardando Cancelamento sem o lote ter sido decidido."""
    from app.routers import nf as nf_router

    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=-3))
    db.add(Product(user_id=admin.id, sku="dg053.ci", name="Capa", stock=5))
    await db.commit()
    fake = _FakeBlingSituacao()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    async def _prio(session, numeros=None):
        return {"trocados": 0, "adiados": ["830002"]}

    monkeypatch.setattr(nf_router, "aplicar_prioridade_estoque", _prio)

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["830001", "830002"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pedidos_ok"] == 1
    assert [p["numero"] for p in body["pulados"]] == ["830002"]
    assert "não respondeu" in body["pulados"][0]["motivo"]
    assert fake.chamadas == []  # nada de Aguardando Cancelamento

@pytest.mark.asyncio
async def test_enfileirar_todos_sem_estoque_422(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Nenhum pedido sobra pra fila → 422, mas os pulados por estoque aparecem
    na resposta (o front lista o motivo)."""
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=-1))
    await db.commit()
    monkeypatch.setattr(
        nf_emissao_gerar,
        "_bling_client_opt",
        lambda _s: _async_return(_FakeBlingSituacao()),
    )

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830002"]}
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "nf_nenhum_pedido_gerado"
    assert [p["numero"] for p in detail["pulados"]] == ["830002"]


@pytest.mark.asyncio
async def test_enfileirar_saldo_zero_tem_estoque(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None],
):
    """Saldo virtual 0 já desconta a reserva do próprio pedido — ainda é
    atendível. Só o NEGATIVO bloqueia."""
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    db.add(Product(user_id=admin.id, sku="x1", name="Produto X", stock=0))
    await db.commit()

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830002"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["pedidos_ok"] == 1


@pytest.mark.asyncio
async def test_agent_lease_entrega_login_e_planilha(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await client.post("/api/nf-cadastro/faturamento/enfileirar",
                      json={"numeros": ["830001", "830002"]})

    r = await client.post(
        "/api/nf-cadastro/agent/lease",
        json={"limit": 5, "plataformas": _TODAS},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    cmds = r.json()["commands"]
    assert len(cmds) == 2
    por_user = {c["usuario"]: c for c in cmds}
    a = por_user["user-a"]
    assert a["ads_power"] == "perfil-A"
    assert a["senha"] == "segredoA"  # descriptografada no lease
    assert a["numeros"] == ["830001"]
    assert a["ncm"] == "4202.12.10"  # NCM do faturador entregue pro agente
    assert por_user["user-b"]["ncm"] is None  # faturador sem NCM
    # planilha em base64 decodifica pro CSV congelado (BOM UTF-8 + cabeçalho)
    csv_bytes = base64.b64decode(a["planilha_b64"])
    assert csv_bytes.startswith(b"\xef\xbb\xbf")
    assert b"N\xc3\xbamero pedido" in csv_bytes

    # os comandos viraram 'claimed' com attempts=1
    rows = (await db.execute(select(NfCommand))).scalars().all()
    assert {c.status for c in rows} == {"claimed"}
    assert all(c.attempts == 1 and c.claimed_at is not None for c in rows)


@pytest.mark.asyncio
async def test_agent_lease_filtra_por_action(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """`actions` reivindica só as actions pedidas; `exclude_actions` pula as
    excluídas (loop contínuo vs passe horário de etiquetas)."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    # Comando sem loja cadastrada é do consumidor PADRÃO (chamada sem
    # `plataformas`). Fixo o relógio fora das 12h pra a etiqueta não cair na
    # janela de pausa — este teste é sobre `actions`, não sobre horário.
    monkeypatch.setattr(
        nf_router, "_agora_brt",
        lambda: datetime(2026, 8, 27, 9, 0, tzinfo=nf_router._TZ_BRT),
    )
    db.add_all([
        NfCommand(action="import_avulsa", numeros=["910001"], planilha=b"x",
                  nome_arquivo="a.csv", status="pending", source="manual"),
        NfCommand(action="imprimir_etiqueta", numeros=["910002"], planilha=b"",
                  nome_arquivo="", status="pending", source="auto"),
    ])
    await db.commit()

    # passe horário: só etiquetas
    r = await client.post(
        "/api/nf-cadastro/agent/lease",
        json={"limit": 5, "actions": ["imprimir_etiqueta"]},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    cmds = r.json()["commands"]
    assert [c["action"] for c in cmds] == ["imprimir_etiqueta"]

    # loop contínuo: tudo MENOS etiquetas (o import segue pending)
    r = await client.post(
        "/api/nf-cadastro/agent/lease",
        json={"limit": 5, "exclude_actions": ["imprimir_etiqueta"]},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    cmds = r.json()["commands"]
    assert [c["action"] for c in cmds] == ["import_avulsa"]

    # sem filtro segue funcionando (compat) — nada pending sobrou
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert r.json()["commands"] == []


async def _seed_loja_e_comando(
    db: AsyncSession, admin: User, *, plataforma: str, numero: str, loja: str,
    action: str = "import_avulsa",
) -> None:
    """Uma loja de `plataforma` + um pedido dela + um comando pendente. A
    plataforma do comando é derivada daí no lease (pedido → loja → store_info)."""
    db.add(StoreInfo(user_id=admin.id, platform=plataforma,
                     account_name=f"conta-{plataforma}", bling_store_id=loja))
    await _seed_pedido(db, numero=numero, loja=loja, sku="x1", nome="Produto X",
                       unit=10, bling_id=int(numero))
    db.add(NfCommand(action=action, numeros=[numero], planilha=b"x",
                     nome_arquivo="a.csv", status="pending", source="auto"))
    await db.commit()


@pytest.mark.asyncio
async def test_lease_divide_trabalho_por_plataforma(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O robô da nuvem chama o lease SEM plataforma (o código dele não muda) e
    por isso recebe só Shopee/TikTok/Temu; o Mac pede ML/Amazon e recebe só o
    dele. Sem isso os dois disputariam a mesma fila FIFO."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    await _seed_loja_e_comando(db, admin, plataforma="shopee", numero="940001", loja="940901")
    await _seed_loja_e_comando(db, admin, plataforma="ml", numero="940002", loja="940902")

    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["940001"]]

    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={"limit": 5, "plataformas": ["ml", "amazon"]},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["940002"]]


@pytest.mark.asyncio
async def test_lease_temu_vai_pro_robo_da_nuvem(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Temu (18/11) usa o MESMO faturador Upseller/perfil 58 da Shopee: a cadeia
    inteira (import → emitir_nf_upseller → imprimir_etiqueta) é do robô da
    nuvem, que chama o lease SEM plataforma. O Mac (ml/amazon) nunca a pega —
    e sem isto o comando Temu ficaria 'pending' pra sempre."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    # fora do meio-dia (às 12h o padrão não pega etiqueta — teste próprio)
    monkeypatch.setattr(
        nf_router, "_agora_brt",
        lambda: datetime(2026, 11, 18, 15, 0, tzinfo=nf_router._TZ_BRT),
    )
    await _seed_loja_e_comando(db, admin, plataforma="temu", numero="940061", loja="940961")
    db.add_all([
        NfCommand(action=action, numeros=["940061"], planilha=b"", nome_arquivo="",
                  status="pending", source="auto")
        for action in ("emitir_nf_upseller", "imprimir_etiqueta")
    ])
    await db.commit()

    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={"limit": 5, "plataformas": ["ml", "amazon"]},
                          headers={"X-Agent-Token": _TOKEN})
    assert r.json()["commands"] == []

    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    cmds = r.json()["commands"]
    assert sorted(c["action"] for c in cmds) == [
        "emitir_nf_upseller", "import_avulsa", "imprimir_etiqueta",
    ]
    assert {tuple(c["numeros"]) for c in cmds} == {("940061",)}


@pytest.mark.asyncio
async def test_lease_plataforma_desconhecida_vai_pro_padrao(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Comando sem plataforma resolvível (pedido avulso, loja não cadastrada) não
    pode ficar órfão: cai no consumidor padrão."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    db.add(NfCommand(action="import_avulsa", numeros=["940003"], planilha=b"x",
                     nome_arquivo="a.csv", status="pending", source="manual"))
    await db.commit()

    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={"limit": 5, "plataformas": ["ml", "amazon"]},
                          headers={"X-Agent-Token": _TOKEN})
    assert r.json()["commands"] == []

    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["940003"]]


@pytest.mark.asyncio
async def test_lease_padrao_nao_imprime_etiqueta_ao_meio_dia(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Às 12h o Mac imprime o lote do ML no perfil AdsPower 58 — o mesmo que a
    nuvem usa. Nessa janela o consumidor padrão não pega etiqueta (importação
    segue normal); fora dela pega."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    await _seed_loja_e_comando(db, admin, plataforma="shopee", numero="940004",
                               loja="940904", action="imprimir_etiqueta")
    await _seed_loja_e_comando(db, admin, plataforma="shopee", numero="940005",
                               loja="940905", action="import_avulsa")

    meio_dia = datetime(2026, 8, 27, 12, 30, tzinfo=nf_router._TZ_BRT)
    monkeypatch.setattr(nf_router, "_agora_brt", lambda: meio_dia)
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["940005"]]

    monkeypatch.setattr(nf_router, "_agora_brt",
                        lambda: meio_dia.replace(hour=13))
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["940004"]]


@pytest.mark.asyncio
async def test_lease_urgente_passa_na_frente_e_etiqueta_sai_no_loop(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Pedido enfileirado na mão (urgente) sai antes dos automáticos, e a
    etiqueta dele vem no loop contínuo (que exclui `imprimir_etiqueta`) em vez
    de esperar o passe horário. Etiqueta comum continua fora do loop."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    monkeypatch.setattr(
        nf_router, "_agora_brt",
        lambda: datetime(2026, 10, 1, 14, 30, tzinfo=nf_router._TZ_BRT),
    )
    db.add_all([
        NfCommand(action="import_avulsa", numeros=["960001"], planilha=b"x",
                  nome_arquivo="a.csv", status="pending", source="auto"),
        NfCommand(action="imprimir_etiqueta", numeros=["960002"], planilha=b"",
                  nome_arquivo="", status="pending", source="auto"),
        NfCommand(action="imprimir_etiqueta", numeros=["960003"], planilha=b"",
                  nome_arquivo="", status="pending", source="auto", urgente=True),
    ])
    await db.commit()

    loop = {"limit": 1, "exclude_actions": ["imprimir_etiqueta"]}
    r = await client.post("/api/nf-cadastro/agent/lease", json=loop,
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["960003"]]

    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={**loop, "limit": 5},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["960001"]]

    # a etiqueta comum segue esperando o passe horário
    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={"limit": 5, "actions": ["imprimir_etiqueta"]},
                          headers={"X-Agent-Token": _TOKEN})
    assert [c["numeros"] for c in r.json()["commands"]] == [["960002"]]


@pytest.mark.asyncio
async def test_lease_etiqueta_urgente_respeita_meio_dia(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Urgente não fura a pausa das 12h: o perfil AdsPower é o mesmo do lote do
    ML e dois robôs no mesmo Firefox corrompem a sessão."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    monkeypatch.setattr(
        nf_router, "_agora_brt",
        lambda: datetime(2026, 10, 1, 12, 15, tzinfo=nf_router._TZ_BRT),
    )
    db.add(NfCommand(action="imprimir_etiqueta", numeros=["960004"], planilha=b"",
                     nome_arquivo="", status="pending", source="auto", urgente=True))
    await db.commit()

    r = await client.post("/api/nf-cadastro/agent/lease",
                          json={"limit": 5, "exclude_actions": ["imprimir_etiqueta"]},
                          headers={"X-Agent-Token": _TOKEN})
    assert r.json()["commands"] == []


@pytest.mark.asyncio
async def test_agent_lease_sem_token_401(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    # sem header
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5})
    assert r.status_code == 401
    # token errado
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                          headers={"X-Agent-Token": "errado"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_agent_lease_token_vazio_fecha(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    # token não configurado no servidor → endpoint fechado mesmo com header
    monkeypatch.setattr(get_settings(), "nf_agent_token", "")
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                          headers={"X-Agent-Token": "qualquer"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_agent_result_done_encadeia_emissao_bling(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Import avulsa 'done' de faturador Bling NÃO fecha o faturamento: importar
    a venda não emite a NF — o motor encadeia `emitir_nf_bling` (marionete emite
    na tela de Vendas) e o pedido segue 'processando' até a emissão fechar."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await client.post("/api/nf-cadastro/faturamento/enfileirar",
                      json={"numeros": ["830001", "830002"]})
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    cmd = lease.json()["commands"][0]

    r = await client.post(
        f"/api/nf-cadastro/agent/commands/{cmd['id']}/result",
        json={"status": "done"},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done"

    row = await db.get(NfCommand, uuid.UUID(cmd["id"]))
    await db.refresh(row)
    assert row.status == "done"
    assert row.completed_at is not None

    numero = cmd["numeros"][0]
    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == numero)
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "processando"
    assert fat.erro_faturamento is None

    emi = (await db.execute(
        select(NfCommand).where(NfCommand.action == "emitir_nf_bling")
    )).scalars().all()
    assert len(emi) == 1
    assert emi[0].numeros == [numero]
    assert emi[0].status == "pending"
    assert emi[0].source == "auto"
    assert emi[0].planilha == b""
    assert emi[0].ads_power == cmd["ads_power"]


@pytest.mark.asyncio
async def test_agent_result_failed_marca_erro(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await client.post("/api/nf-cadastro/faturamento/enfileirar",
                      json={"numeros": ["830001", "830002"]})
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    cmd = lease.json()["commands"][0]

    r = await client.post(
        f"/api/nf-cadastro/agent/commands/{cmd['id']}/result",
        json={"status": "failed", "result": "AdsPower não abriu"},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "failed"

    numero = cmd["numeros"][0]
    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == numero)
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "erro"
    assert fat.erro_faturamento == "AdsPower não abriu"


@pytest.mark.asyncio
async def test_agent_result_comando_inexistente_404(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        f"/api/nf-cadastro/agent/commands/{uuid.uuid4()}/result",
        json={"status": "done"},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "nf_command_not_found"


@pytest.mark.asyncio
async def test_enfileirar_upseller_gera_xlsx(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    """Faturador modo 'upseller' congela a planilha no template .xlsx do Upseller
    (não o CSV do Bling), servida com o media type de planilha."""
    auth_as(admin)
    f = NfFaturador(
        nome="upseller 100%", modo="upseller", nf_cheia=True,
        sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10",
        ads_power="perfil-U", usuario="user-u", senha_enc=encrypt("segredoU"),
    )
    db.add(f)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="amazon", account_name="lU",
                     bling_store_id="950001", nf_faturador_id=f.id))
    await db.flush()
    await _seed_pedido(db, numero="850001", loja="950001", sku="dg053.ci", nome="Capa", unit=500)
    await db.commit()

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar",
        json={"numeros": ["850001"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["comandos"] == 1

    cmd = (await db.execute(select(NfCommand))).scalars().one()
    assert cmd.nome_arquivo.endswith(".xlsx")
    # .xlsx é um zip (assinatura PK\x03\x04), não o BOM do CSV
    assert cmd.planilha.startswith(b"PK\x03\x04")

    # "Nome da Loja*" = a CONTA de marketplace do pedido (cada conta é uma Loja
    # registrada no Upseller), não a genérica "Loja Padrão".
    from app.services.nf_upseller import _HEADERS
    ws = load_workbook(io.BytesIO(cmd.planilha)).active
    col_loja = _HEADERS.index("Nome da Loja*") + 1
    assert ws.cell(row=4, column=col_loja).value == "lU"


@pytest.mark.asyncio
async def test_agent_planilha_serve_zip(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await client.post("/api/nf-cadastro/faturamento/enfileirar",
                      json={"numeros": ["830001", "830002"]})
    cmd = (await db.execute(select(NfCommand))).scalars().first()

    r = await client.get(
        f"/api/nf-cadastro/agent/commands/{cmd.id}/planilha",
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    # modo 'bling' serve o CSV (BOM UTF-8) na tela Importar vendas
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert r.headers["content-type"].startswith(nf_relatorio.CSV_MEDIA)


def _etiqueta_pdf() -> bytes:
    """Etiqueta sintética com REMETENTE/DESTINATÁRIO + bloco NF pra transformar."""
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((20, 20), "DESTINATÁRIO", fontsize=7, fontname="helv")
    page.insert_text((20, 32), "Fulano De Tal", fontsize=8, fontname="helv")
    page.insert_text((20, 280), "REMETENTE", fontsize=7, fontname="helv")
    page.insert_text((20, 294), "Loja Origem XYZ", fontsize=8, fontname="helv")
    page.insert_text((20, 340), "DANFE SIMPLIFICADO", fontsize=6, fontname="helv")
    page.insert_text(
        (20, 350), "35260730734713000140550040000029931203736630",
        fontsize=5, fontname="helv",
    )
    return doc.tobytes()


@pytest.mark.asyncio
async def test_agent_etiqueta_upsert_transformada(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """A marionete sobe o PDF cru; o endpoint transforma (remetente=destinatário,
    sem bloco NF) e faz upsert em nf_etiqueta_arquivo; a 2ª subida regrava."""
    import fitz

    from app.models import NfEtiquetaArquivo

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870001"},
        files={"file": ("etq.pdf", _etiqueta_pdf(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["pedido_bling"] == "870001"

    row = (
        await db.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == "870001"
            )
        )
    ).scalar_one()
    txt = fitz.open(stream=row.blob, filetype="pdf")[0].get_text()
    assert "Loja Origem" not in txt  # remetente virou destinatário
    assert "DANFE" not in txt  # bloco NF removido
    assert txt.count("Fulano") == 2
    # M-1072: sem o pedido no espelho (sem nº da plataforma), o nome leva o nº de hoje
    assert row.filename == "etiqueta_870001.pdf"

    # 2ª subida (upsert) não duplica e regrava
    r2 = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870001", "destinatario_nome": "Beltrano Oficial"},
        files={"file": ("etq.pdf", _etiqueta_pdf(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r2.status_code == 200, r2.text
    db.expire_all()  # o request comitou em outra sessão; recarrega do banco
    rows = (
        await db.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == "870001"
            )
        )
    ).scalars().all()
    assert len(rows) == 1
    txt2 = fitz.open(stream=rows[0].blob, filetype="pdf")[0].get_text()
    assert "Beltrano Oficial" in txt2


@pytest.mark.asyncio
async def test_agent_nf_grava_danfe_em_linha_existente(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """A etiqueta já chegou; a marionete sobe o DANFE do Bling → grava nf_pdf
    sem tocar o blob da etiqueta transformada."""
    from app.models import NfEtiquetaArquivo

    db.add(NfEtiquetaArquivo(
        pedido_bling="880001",
        filename="etiqueta_880001.pdf",
        content_type="application/pdf",
        size_bytes=3,
        blob=b"ETQ",
    ))
    await db.commit()

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/nf",
        data={"pedido_bling": "880001"},
        files={"file": ("danfe.pdf", b"%PDF-DANFE-BYTES", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["nf_size_bytes"] == len(b"%PDF-DANFE-BYTES")

    db.expire_all()
    row = (
        await db.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == "880001"
            )
        )
    ).scalar_one()
    assert row.blob == b"ETQ"  # etiqueta intacta
    assert row.nf_pdf == b"%PDF-DANFE-BYTES"
    assert row.nf_size_bytes == len(b"%PDF-DANFE-BYTES")


@pytest.mark.asyncio
async def test_agent_nf_cria_linha_quando_etiqueta_nao_chegou(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """A NF pode chegar antes da etiqueta: cria a linha só com a NF (blob vazio)."""
    from app.models import NfEtiquetaArquivo

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/nf",
        data={"pedido_bling": "880002"},
        files={"file": ("danfe.pdf", b"%PDF-DANFE", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text

    db.expire_all()
    row = (
        await db.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == "880002"
            )
        )
    ).scalar_one()
    assert row.blob == b""  # sem etiqueta ainda
    assert row.nf_pdf == b"%PDF-DANFE"
    assert row.filename == "etiqueta_880002.pdf"  # M-1072: sem nº da plataforma, o de hoje


@pytest.mark.asyncio
async def test_m1072_etiqueta_com_o_numero_da_plataforma_no_nome(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """M-1072: o arquivo da etiqueta leva o nº do pedido na plataforma (bling_orders.numeroloja),
    com o que não cabe num nome de arquivo trocado por "-". A chave continua o nº de hoje. Vale
    também para a linha criada pela NF que chega antes da etiqueta."""
    from app.models import NfEtiquetaArquivo

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    await _seed_pedido(
        db, numero="870101", loja="930001", sku="dg053.ci", nome="Capa", unit=10,
        bling_id=870101, numeroloja="2612162AWPSD54",
    )
    await _seed_pedido(
        db, numero="870102", loja="930001", sku="dg053.ci", nome="Capa", unit=10,
        bling_id=870102, numeroloja='AB/12 3"x\\y',
    )
    await _seed_pedido(
        db, numero="870103", loja="930001", sku="dg053.ci", nome="Capa", unit=10,
        bling_id=870103, numeroloja="702-1234567-7654321",
    )
    await db.commit()
    for numero in ("870101", "870102"):
        r = await client.post(
            "/api/nf-cadastro/agent/etiqueta",
            data={"pedido_bling": numero},
            files={"file": ("etq.pdf", _etiqueta_pdf(), "application/pdf")},
            headers={"X-Agent-Token": _TOKEN},
        )
        assert r.status_code == 200, r.text
        assert r.json()["pedido_bling"] == numero
    # a NF que chega antes da etiqueta cria a linha já com o nome novo
    r = await client.post(
        "/api/nf-cadastro/agent/nf",
        data={"pedido_bling": "870103"},
        files={"file": ("danfe.pdf", b"%PDF-DANFE", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    nomes = dict(
        (
            await db.execute(
                select(NfEtiquetaArquivo.pedido_bling, NfEtiquetaArquivo.filename).where(
                    NfEtiquetaArquivo.pedido_bling.in_(["870101", "870102", "870103"])
                )
            )
        ).all()
    )
    assert nomes == {
        "870101": "etiqueta_2612162AWPSD54.pdf",
        "870102": "etiqueta_AB-12-3-x-y.pdf",
        "870103": "etiqueta_702-1234567-7654321.pdf",
    }


@pytest.mark.asyncio
async def test_agent_nf_vazia_400(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/nf",
        data={"pedido_bling": "880003"},
        files={"file": ("danfe.pdf", b"", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["code"] == "nf_pdf_vazia"


@pytest.mark.asyncio
async def test_agent_nf_sem_token_401(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/nf",
        data={"pedido_bling": "880004"},
        files={"file": ("danfe.pdf", b"%PDF", "application/pdf")},
    )
    assert r.status_code == 401, r.text


async def _seed_upseller(db: AsyncSession, admin: User, *, numero: str = "850001") -> None:
    """Faturador Upseller + 1 pedido → 1 comando .xlsx (fluxo com etiqueta)."""
    f = NfFaturador(
        nome="upseller 100%", modo="upseller", nf_cheia=True,
        sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10",
        ads_power="perfil-U", usuario="user-u", senha_enc=encrypt("segredoU"),
    )
    db.add(f)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="amazon", account_name="lU",
                     bling_store_id="950001", nf_faturador_id=f.id))
    await db.flush()
    await _seed_pedido(db, numero=numero, loja="950001", sku="dg053.ci", nome="Capa",
                       unit=500, numeroloja=f"PLAT-{numero}")
    await db.commit()


async def _import_done(client: AsyncClient, numeros: list[str]) -> None:
    """Enfileira o faturamento, reivindica e reporta 'done' (dispara o motor)."""
    await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": numeros})
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    imp = next(c for c in lease.json()["commands"] if c["action"] == "import_avulsa")
    await client.post(f"/api/nf-cadastro/agent/commands/{imp['id']}/result",
                      json={"status": "done"}, headers={"X-Agent-Token": _TOKEN})


async def _emissao_done(client: AsyncClient, *, status: str = "done") -> None:
    """Reivindica os comandos da cadeia NF do Upseller e reporta o resultado.

    Importar o avulso só põe o pedido na fila "Para Emitir": a etiqueta só fica
    imprimível depois que a NF é emitida, o XML exportado e subido no pedido
    original — por isso a etiqueta nasce daqui, não do import."""
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 20, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    for cmd in lease.json()["commands"]:
        if cmd["action"] != "emitir_nf_upseller":
            continue
        await client.post(f"/api/nf-cadastro/agent/commands/{cmd['id']}/result",
                          json={"status": status}, headers={"X-Agent-Token": _TOKEN})


async def _ciclo_upseller(client: AsyncClient, numeros: list[str]) -> None:
    """Fluxo Upseller completo até a etiqueta ser enfileirada: importa o avulso e
    fecha a cadeia NF (emitir → exportar XML → subir no original)."""
    await _import_done(client, numeros)
    await _emissao_done(client)


@pytest.mark.asyncio
async def test_import_upseller_auto_enfileira_emissao(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Faturador Upseller: importar o avulso NÃO emite a nota — o motor encadeia
    UM comando `emitir_nf_upseller` por pedido e o faturamento segue
    'processando' (a etiqueta só nasce quando a emissão fechar)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _import_done(client, ["850001"])

    emi = (await db.execute(
        select(NfCommand).where(NfCommand.action == "emitir_nf_upseller")
    )).scalars().all()
    assert len(emi) == 1
    assert emi[0].numeros == ["850001"]
    assert emi[0].status == "pending"
    assert emi[0].source == "auto"
    assert emi[0].planilha == b""
    assert emi[0].ads_power == "perfil-U"

    etq = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert etq == []

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "850001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "processando"


@pytest.mark.asyncio
async def test_faturamento_ok_auto_enfileira_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Cadeia NF fechada 'ok' → o faturamento fecha e o motor auto-enfileira UM
    comando `imprimir_etiqueta` por pedido (planilha vazia) + marca
    status_etiqueta='processando'."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])

    etq = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert len(etq) == 1
    assert etq[0].numeros == ["850001"]
    assert etq[0].status == "pending"
    assert etq[0].source == "auto"
    assert etq[0].planilha == b""
    assert etq[0].faturador_id is not None

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "850001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "ok"
    assert fat.status_etiqueta == "processando"


@pytest.mark.asyncio
async def test_enfileirar_manual_e_urgente_em_toda_a_cadeia(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """O "Enfileirar" do painel marca o import como urgente e cada elo que nasce
    dele (emissão, etiqueta) herda a marca — senão o pedido furava a fila só no
    primeiro passo e a etiqueta voltava a esperar o passe horário."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])

    cmds = (await db.execute(select(NfCommand))).scalars().all()
    por_action = {c.action: c for c in cmds}
    assert set(por_action) == {
        "import_avulsa", "emitir_nf_upseller", "imprimir_etiqueta",
    }
    assert all(c.urgente for c in cmds)


@pytest.mark.asyncio
async def test_emissao_falhou_marca_faturamento_erro(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Cadeia NF que falha na tela deixa o faturamento em 'erro' e NÃO encadeia a
    etiqueta (sem NF no pedido original não há o que imprimir)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _import_done(client, ["850001"])
    await _emissao_done(client, status="failed")

    etq = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert etq == []

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "850001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "erro"


@pytest.mark.asyncio
async def test_faturamento_bling_nao_enfileira_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Faturador Bling (correios/agência) NÃO tem fluxo de etiqueta construído →
    o motor não cria comando de etiqueta ao fechar o faturamento."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await _import_done(client, ["830001", "830002"])

    etq = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert etq == []


async def _emissao_bling_done(client: AsyncClient, *, status: str = "done") -> None:
    """Reivindica os comandos `emitir_nf_bling` e reporta o resultado."""
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 20, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    for cmd in lease.json()["commands"]:
        if cmd["action"] != "emitir_nf_bling":
            continue
        await client.post(f"/api/nf-cadastro/agent/commands/{cmd['id']}/result",
                          json={"status": status}, headers={"X-Agent-Token": _TOKEN})


@pytest.mark.asyncio
async def test_emissao_bling_done_fecha_faturamento_e_captura_nf(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """`emitir_nf_bling` 'done' fecha o faturamento 'ok' e encadeia UM
    `capturar_nf` por pedido (best-effort, mesmo perfil AdsPower) que alimenta a
    junção etiqueta+DANFE do fluxo correios/ML."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await _import_done(client, ["830001"])
    await _emissao_bling_done(client)

    cap = (await db.execute(
        select(NfCommand).where(NfCommand.action == "capturar_nf")
    )).scalars().all()
    assert len(cap) == 1
    assert cap[0].numeros == ["830001"]
    assert cap[0].status == "pending"
    assert cap[0].source == "auto"
    assert cap[0].planilha == b""
    assert cap[0].ads_power == "perfil-A"
    assert cap[0].faturador_id is not None

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "ok"
    assert fat.erro_faturamento is None


@pytest.mark.asyncio
async def test_emissao_bling_failed_marca_erro(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Emissão que falha na tela deixa o faturamento em 'erro' e NÃO encadeia a
    captura da DANFE (sem NF não há o que capturar)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await _import_done(client, ["830001"])
    await _emissao_bling_done(client, status="failed")

    cap = (await db.execute(
        select(NfCommand).where(NfCommand.action == "capturar_nf")
    )).scalars().all()
    assert cap == []

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "erro"


@pytest.mark.asyncio
async def test_capturar_nf_failed_nao_derruba_faturamento(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """`capturar_nf` é best-effort: a NF já foi emitida, então a falha da captura
    NÃO desfaz o 'ok' do faturamento (vira só log)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)
    await _import_done(client, ["830001"])
    await _emissao_bling_done(client)

    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 20, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    cap = next(c for c in lease.json()["commands"] if c["action"] == "capturar_nf")
    r = await client.post(
        f"/api/nf-cadastro/agent/commands/{cap['id']}/result",
        json={"status": "failed", "result": "DANFE não baixou"},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "ok"
    assert fat.erro_faturamento is None


@pytest.mark.asyncio
async def test_lease_entrega_comando_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """O comando de etiqueta é entregue no lease com o login do faturador Upseller
    e planilha vazia (a marionete captura o PDF, não sobe arquivo)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])

    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    etq = next(c for c in lease.json()["commands"] if c["action"] == "imprimir_etiqueta")
    assert etq["numeros"] == ["850001"]
    assert etq["ads_power"] == "perfil-U"
    assert etq["usuario"] == "user-u"
    assert etq["senha"] == "segredoU"
    assert etq["planilha_b64"] == ""  # comando de etiqueta não carrega planilha
    # A fila do Upseller lista pelo nº da PLATAFORMA — sem ele a marionete
    # procurava pelo nº do Bling e não achava a linha.
    assert etq["numeros_plataforma"] == ["PLAT-850001"]


@pytest.mark.asyncio
async def test_cadeia_temu_inteira_so_com_o_robo_da_nuvem(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Temu é "o mesmo processo da Shopee" (Eduardo, 18/11): com o faturador
    Upseller, o robô da nuvem — lease SEM plataforma, o código dele não muda —
    recebe cada elo do pedido Temu, do import até a etiqueta. Nenhum elo
    (lease, /result, encadeamento) filtra a plataforma, e o nº de busca na fila
    do Upseller é o do pedido Temu (PO-0xx-…), onde a emissão sobe o XML.

    Prova SÓ o lado do servidor: quem manda 'done' em cada elo é o teste, não
    o executor. A etiqueta Temu (Anjun) só fecha de verdade com o casamento no
    passe em lote (CEP+nome/chave) e a página de declaração — sem isso o lote
    a imprime, ela vira `nao_casadas` e o `imprimir_etiqueta` termina 'erro'."""
    from app.routers import nf as nf_router

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    monkeypatch.setattr(
        nf_router, "_agora_brt",
        lambda: datetime(2026, 11, 18, 15, 0, tzinfo=nf_router._TZ_BRT),
    )
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    auth_as(admin)
    f = NfFaturador(
        nome="upseller 2%", modo="upseller", nf_cheia=False, percentual="2",
        sku_fonte="e3", nome_fonte="produto", ads_power="58",
        usuario="user-u", senha_enc=encrypt("segredoU"),
    )
    db.add(f)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="temu", account_name="barbosa",
                     bling_store_id="950061", nf_faturador_id=f.id))
    await db.flush()
    await _seed_pedido(db, numero="850061", loja="950061", sku="a076", nome="Mala",
                       unit=36.60, bling_id=700061, numeroloja="PO-029-16788700723833706")
    await db.commit()
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar",
                          json={"numeros": ["850061"]})
    assert r.status_code == 200, r.text

    for action in ("import_avulsa", "emitir_nf_upseller", "imprimir_etiqueta"):
        # o Mac (ml/amazon) nunca pega elo nenhum da Temu
        mac = await client.post("/api/nf-cadastro/agent/lease",
                                json={"limit": 5, "plataformas": ["ml", "amazon"]},
                                headers={"X-Agent-Token": _TOKEN})
        assert mac.json()["commands"] == []
        lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5},
                                  headers={"X-Agent-Token": _TOKEN})
        cmds = lease.json()["commands"]
        assert [c["action"] for c in cmds] == [action]
        assert cmds[0]["numeros"] == ["850061"]
        assert cmds[0]["numeros_plataforma"] == ["PO-029-16788700723833706"]
        assert cmds[0]["ads_power"] == "58"
        r = await client.post(f"/api/nf-cadastro/agent/commands/{cmds[0]['id']}/result",
                              json={"status": "done"}, headers={"X-Agent-Token": _TOKEN})
        assert r.status_code == 200, r.text

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "850061")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "ok"
    assert fat.status_etiqueta == "ok"
    assert fake.chamadas == [(700061, 21)]  # foi pra "Em digitação" como a Shopee


@pytest.mark.asyncio
async def test_lease_numero_plataforma_cai_no_proprio_numero(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Pedido sem numeroloja (avulso digitado à mão) → o nº de busca é o próprio
    número do Bling, mantendo o comportamento antigo."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_dois_faturadores(db, admin)  # _seed_pedido sem numeroloja
    await client.post("/api/nf-cadastro/faturamento/enfileirar",
                      json={"numeros": ["830001"]})

    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    cmd = lease.json()["commands"][0]
    assert cmd["numeros"] == ["830001"]
    assert cmd["numeros_plataforma"] == ["830001"]


@pytest.mark.asyncio
async def test_result_etiqueta_marca_status_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """result 'done' num comando de etiqueta marca status_etiqueta='ok' (não toca
    o status_faturamento, que já estava 'ok')."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    etq = next(c for c in lease.json()["commands"] if c["action"] == "imprimir_etiqueta")

    r = await client.post(f"/api/nf-cadastro/agent/commands/{etq['id']}/result",
                          json={"status": "done"}, headers={"X-Agent-Token": _TOKEN})
    assert r.status_code == 200, r.text

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "850001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_etiqueta == "ok"
    assert fat.erro_etiqueta is None
    assert fat.status_faturamento == "ok"


@pytest.mark.asyncio
async def test_result_etiqueta_move_pedido_pra_enviado_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Etiqueta capturada → o pedido vai pra "Em digitação" (21, canônico desde
    03/09/2026; 83965 = Enviado Etiqueta, legado) no Bling e a situação local
    espelha, que é o que faz ele aparecer no Controle de Estoque pra ser
    impresso."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    etq = next(c for c in lease.json()["commands"] if c["action"] == "imprimir_etiqueta")

    r = await client.post(f"/api/nf-cadastro/agent/commands/{etq['id']}/result",
                          json={"status": "done"}, headers={"X-Agent-Token": _TOKEN})
    assert r.status_code == 200, r.text

    assert fake.chamadas == [(700001, 21)]
    sit = (await db.execute(
        select(BlingOrder.situacao).where(BlingOrder.numero == "850001")
    )).scalars().all()
    assert set(sit) == {"21"}


@pytest.mark.asyncio
async def test_result_etiqueta_falhou_nao_move_situacao(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Sem etiqueta na mão não há o que imprimir → a situação do Bling fica onde
    está (o pedido não entra na fila do Controle de Estoque)."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])
    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    etq = next(c for c in lease.json()["commands"] if c["action"] == "imprimir_etiqueta")

    r = await client.post(f"/api/nf-cadastro/agent/commands/{etq['id']}/result",
                          json={"status": "failed", "result": "sem etiqueta"},
                          headers={"X-Agent-Token": _TOKEN})
    assert r.status_code == 200, r.text

    assert fake.chamadas == []
    sit = (await db.execute(
        select(BlingOrder.situacao).where(BlingOrder.numero == "850001")
    )).scalars().all()
    assert set(sit) == {"15"}


@pytest.mark.asyncio
async def test_dedupe_nao_reenfileira_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Um 2º faturamento 'ok' do mesmo pedido NÃO cria um 2º comando de etiqueta
    enquanto já existe um ativo (pending/claimed) na fila."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_upseller(db, admin)
    await _ciclo_upseller(client, ["850001"])
    await _ciclo_upseller(client, ["850001"])  # segunda passada

    etq = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert len(etq) == 1


@pytest.mark.asyncio
async def test_agent_etiqueta_sem_token_401(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870002"},
        files={"file": ("etq.pdf", _etiqueta_pdf(), "application/pdf")},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_agent_etiqueta_pdf_invalido_422(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870003"},
        files={"file": ("x.pdf", b"nao sou pdf", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "nf_etiqueta_invalida"


async def _seed_ml_etiqueta(db: AsyncSession, admin: User, *, numero: str = "860001") -> None:
    """Loja ML: faturador Bling (NF sai do Bling no faturamento) + cadastro de
    Etiqueta 'upseller' (a etiqueta é puxada pelo Upseller, perfil AdsPower 58)."""
    fat = NfFaturador(
        nome="bling avulso ml", modo="bling", nf_cheia=True,
        sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10",
        ads_power="perfil-A", usuario="user-a", senha_enc=encrypt("segredoA"),
    )
    etq = NfEtiqueta(plataforma="ml", modo="upseller", ads_power="58")
    db.add_all([fat, etq])
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="ml", account_name="lML",
                     bling_store_id="960001", nf_faturador_id=fat.id, nf_etiqueta_id=etq.id))
    await db.flush()
    await _seed_pedido(db, numero=numero, loja="960001", sku="dg053.ci", nome="Capa", unit=500)
    await db.commit()


@pytest.mark.asyncio
async def test_import_avulsa_ml_enfileira_import_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """Loja ML (faturador Bling + etiqueta Upseller): quando o IMPORT fecha, o
    motor auto-enfileira UM comando `import_etiqueta` (.xlsx NF-e=NÃO, no perfil
    AdsPower do cadastro de Etiqueta = 58, sem faturador_id), NÃO um
    `imprimir_etiqueta` ainda (esse vem depois que a importação fecha). A etiqueta
    anda em paralelo à emissão: o faturamento segue 'processando' até o
    `emitir_nf_bling` fechar."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_ml_etiqueta(db, admin)
    await _import_done(client, ["860001"])

    imp = (await db.execute(
        select(NfCommand).where(NfCommand.action == "import_etiqueta")
    )).scalars().all()
    assert len(imp) == 1
    cmd = imp[0]
    assert cmd.numeros == ["860001"]
    assert cmd.status == "pending"
    assert cmd.source == "auto"
    assert cmd.ads_power == "58"
    assert cmd.faturador_id is None
    assert cmd.nome_arquivo.endswith(".xlsx")
    assert cmd.planilha[:4] == b"PK\x03\x04"

    # NF-e=Não (a NF já saiu do Bling; o Upseller entra só pra puxar a etiqueta).
    # A loja é a CONTA de marketplace (store_info.account_name), registrada como
    # Loja no Upseller — não a genérica "Loja Padrão".
    ws = load_workbook(io.BytesIO(cmd.planilha)).active
    from app.services.nf_upseller import _HEADERS
    col = _HEADERS.index("Necessita Emitir NF-e*") + 1
    assert ws.cell(row=4, column=col).value == "Não"
    col_loja = _HEADERS.index("Nome da Loja*") + 1
    assert ws.cell(row=4, column=col_loja).value == "lML"

    # ainda NÃO existe imprimir_etiqueta (só nasce quando o import_etiqueta fecha).
    pri = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert pri == []

    # emissão da NF no Bling destino encadeada em paralelo à etiqueta.
    emi = (await db.execute(
        select(NfCommand).where(NfCommand.action == "emitir_nf_bling")
    )).scalars().all()
    assert len(emi) == 1
    assert emi[0].numeros == ["860001"]

    fat = (await db.execute(
        select(NfFaturamento).where(NfFaturamento.pedido_bling == "860001")
    )).scalar_one()
    await db.refresh(fat)
    assert fat.status_faturamento == "processando"
    assert fat.status_etiqueta == "processando"


@pytest.mark.asyncio
async def test_import_etiqueta_done_encadeia_imprimir_etiqueta(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """`import_etiqueta` 'done' encadeia o `imprimir_etiqueta` no MESMO perfil
    AdsPower (58) do cadastro de Etiqueta — a marionete captura o PDF depois."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    auth_as(admin)
    await _seed_ml_etiqueta(db, admin)
    await _import_done(client, ["860001"])

    lease = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                              headers={"X-Agent-Token": _TOKEN})
    imp = next(c for c in lease.json()["commands"] if c["action"] == "import_etiqueta")
    assert imp["ads_power"] == "58"

    r = await client.post(f"/api/nf-cadastro/agent/commands/{imp['id']}/result",
                          json={"status": "done"}, headers={"X-Agent-Token": _TOKEN})
    assert r.status_code == 200, r.text

    pri = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    assert len(pri) == 1
    assert pri[0].numeros == ["860001"]
    assert pri[0].ads_power == "58"
    assert pri[0].status == "pending"
    assert pri[0].source == "auto"


def _lote_pdf(paginas: list[list[str]]) -> bytes:
    """PDF do LOTE sintético: cada item é uma página com as linhas dadas."""
    import fitz

    doc = fitz.open()
    for linhas in paginas:
        page = doc.new_page(width=300, height=442)
        y = 20
        for linha in linhas:
            page.insert_text((20, y), linha, fontsize=8, fontname="helv")
            y += 14
    return doc.tobytes()


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_casa_grava_e_processa(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """PDF único do lote → fatia por pedido, casa (numeroloja na Shopee; nome+SKU
    na TikTok), transforma+grava, marca status_etiqueta='ok', fecha o comando
    `imprimir_etiqueta` coberto e move os pedidos pra 21 (Em digitação;
    ex-83965) no Bling. A fatia sem dono volta em `nao_casadas` (nunca chuta)."""
    import fitz

    from app.models import NfEtiquetaArquivo

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)

    # Shopee: casa pelo nº da plataforma impresso na etiqueta (numeroloja).
    await _seed_pedido(
        db, numero="890001", loja="930001", sku="dg053.ci", nome="Capa",
        unit=500, bling_id=920001, numeroloja="260808LOTE01",
    )
    # TikTok: sem nº na etiqueta → casa pelo destinatário + SKU da declaração
    # (precisa estar na janela recente do casamento reserva).
    db.add(BlingOrder(
        bling_id=920002, numero="890002", data=datetime.now(UTC),
        loja="930002", situacao="15", item_index=0, item_codigo="b011.20",
        item_descricao="Mala Lisa", item_quantidade=1, itemvalor=161,
        nome_destinatario="Maria Aparecida Silva",
    ))
    # Comando de etiqueta individual coberto pelo lote → fecha 'done'.
    db.add(NfCommand(
        action="imprimir_etiqueta", numeros=["890001", "890002"],
        planilha=b"", nome_arquivo="", status="pending", source="auto",
    ))
    # Coberto só EM PARTE (999999 não veio no lote) → segue pending.
    db.add(NfCommand(
        action="imprimir_etiqueta", numeros=["890001", "999999"],
        planilha=b"", nome_arquivo="", status="pending", source="auto",
    ))
    # Já FALHOU no robô (etiqueta saiu da fila do Upseller) → o lote fecha
    # também, senão o recuperador devolve failed→pending pra sempre.
    db.add(NfCommand(
        action="imprimir_etiqueta", numeros=["890002"],
        planilha=b"", nome_arquivo="", status="failed", source="auto",
        result="NoSuchElementException",
    ))
    await db.commit()

    pdf = _lote_pdf([
        [
            "DESTINATÁRIO", "Cleso Menezes", "Pedido: 260808LOTE01",
            "", "", "", "", "", "", "", "", "", "", "", "", "", "", "",
            "REMETENTE", "Loja Origem XYZ",
        ],
        ["DECLARAÇÃO DE CONTEÚDO", "SKU", "dg053.ci"],
        ["DESTINATÁRIO", "Maria Aparecida Silva"],
        ["DECLARAÇÃO DE CONTEÚDO", "SKU", "b011.20"],
        ["DESTINATÁRIO", "Cliente Desconhecido"],  # órfã → nao_casadas
    ])
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", pdf, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_fatias"] == 3
    assert body["casadas"] == ["890001", "890002"]
    assert body["falhas"] == []
    assert len(body["nao_casadas"]) == 1
    assert body["nao_casadas"][0]["fatia"] == 2
    assert body["comandos_resolvidos"] == 2

    db.expire_all()
    # etiquetas gravadas TRANSFORMADAS (remetente=destinatário, fatia inteira)
    etq1 = (await db.execute(
        select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == "890001")
    )).scalar_one()
    doc1 = fitz.open(stream=etq1.blob, filetype="pdf")
    assert doc1.page_count == 2  # etiqueta + declaração juntas
    assert "Loja Origem" not in doc1[0].get_text()
    etq2 = (await db.execute(
        select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == "890002")
    )).scalar_one()
    assert etq2.size_bytes == len(etq2.blob)
    # M-1072: o nome leva o nº da plataforma (Shopee); sem ele (TikTok aqui), o nº de hoje
    assert etq1.filename == "etiqueta_260808LOTE01.pdf"
    assert etq2.filename == "etiqueta_890002.pdf"

    # status_etiqueta='ok' nos casados
    fats = (await db.execute(
        select(NfFaturamento).where(
            NfFaturamento.pedido_bling.in_(["890001", "890002"])
        )
    )).scalars().all()
    assert {f.pedido_bling: f.status_etiqueta for f in fats} == {
        "890001": "ok", "890002": "ok",
    }

    # comando coberto fechou; o parcialmente coberto segue na fila
    cmds = (await db.execute(
        select(NfCommand).where(NfCommand.action == "imprimir_etiqueta")
    )).scalars().all()
    por_numeros = {tuple(c.numeros): c for c in cmds}
    fechado = por_numeros[("890001", "890002")]
    assert fechado.status == "done"
    assert fechado.result == "etiqueta capturada pelo lote"
    assert por_numeros[("890001", "999999")].status == "pending"
    assert por_numeros[("890002",)].status == "done"

    # pedidos movidos pra "Em digitação" (21) no Bling + espelho local
    assert set(fake.chamadas) == {(920001, 21), (920002, 21)}
    sit = (await db.execute(
        select(BlingOrder.situacao).where(
            BlingOrder.numero.in_(["890001", "890002"])
        )
    )).scalars().all()
    assert set(sit) == {"21"}


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_danfe_numeroloja_solto(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Layout DANFE SIMPLIFICADO (Shopee): o "Pedido:" da etiqueta traz o
    código de triagem (SOCSP7) e o numeroloja real aparece SOLTO no corpo —
    casa mesmo assim, porque TODOS os candidatos são validados no banco."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    await _seed_pedido(
        db, numero="890010", loja="930010", sku="uaf001m1.110", nome="AirFryer",
        unit=500, bling_id=920010, numeroloja="260808STCA6RQ5",
    )
    await db.commit()

    pdf = _lote_pdf([
        [
            "Pedido:", "SOCSP7", "DESTINATÁRIO", "Julia Vieira",
            "260808STCA6RQ5", "DANFE SIMPLIFICADO - ETIQUETA",
        ],
        ["DECLARAÇÃO DE CONTEÚDO", "uaf001m1.110"],
    ])
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", pdf, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["casadas"] == ["890010"]
    assert body["nao_casadas"] == []
    assert body["falhas"] == []


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_pdf_invalido_422(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", b"nao sou pdf", "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "nf_etiqueta_lote_invalido"


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_sem_token_401(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", _lote_pdf([["x"]]), "application/pdf")},
    )
    assert r.status_code == 401


# --- Declaração de conteúdo com os itens do pedido no Bling (06/11/2026) ----


def _etiqueta_com_declaracao(*, pedido_loja: str | None = None) -> bytes:
    """Etiqueta (1ª página) + declaração do ANÚNCIO no layout Upseller."""
    import fitz

    from tests.declaracao_sintetica import pagina_upseller

    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    linhas = ["DESTINATÁRIO", "Fulano De Tal"]
    if pedido_loja:
        linhas.append(f"Pedido: {pedido_loja}")
    for k, txt in enumerate(linhas):
        page.insert_text((20, 20 + 12 * k), txt, fontsize=7, fontname="helv")
    page.insert_text((20, 280), "REMETENTE", fontsize=7, fontname="helv")
    page.insert_text((20, 294), "Loja Origem XYZ", fontsize=8, fontname="helv")
    pagina_upseller(doc, [("b036.24", ["Mala De Viagem Despacho", "Antiga Roxo"], ["M3 Roxo"], 1)])
    return doc.tobytes()


async def _blob_etiqueta(db: AsyncSession, pedido: str) -> bytes:
    from app.models import NfEtiquetaArquivo

    db.expire_all()
    return (
        await db.execute(
            select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.pedido_bling == pedido)
        )
    ).scalar_one()


@pytest.mark.asyncio
async def test_agent_etiqueta_grava_declaracao_com_o_item_do_bling(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """A declaração do anúncio (SKU/título do marketplace) sai com o item do
    pedido no Bling: SKU, descrição sem o código do fornecedor, variação depois
    do último ' - ', Total somado. O blob guardado já vem certo e marcado."""
    import fitz

    from app.services.nf_etiqueta_declaracao import (
        ItemDeclaracao,
        assinatura_itens,
        ler_declaracao,
        total_declaracao,
    )

    await _seed_pedido(
        db, numero="870101", loja="930101", sku="b027.24",
        nome="Mala Chanfrada M3 tamanho 24 - Branca (DT - PPDT802 - DT01) AVULSO",
        unit=413, bling_id=970101,
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870101"},
        files={"file": ("etq.pdf", _etiqueta_com_declaracao(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    blob = await _blob_etiqueta(db, "870101")
    esperado = [ItemDeclaracao("b027.24", "Mala Chanfrada M3 tamanho 24", "Branca", 1)]
    assert ler_declaracao(blob) == esperado
    assert total_declaracao(blob) == 1
    doc = fitz.open(stream=blob, filetype="pdf")
    assert f"davinci-decl:{assinatura_itens(esperado)}" in doc.metadata["keywords"]
    txt = doc[1].get_text()
    assert "b036.24" not in txt and "PPDT802" not in txt
    assert "Loja Origem" not in doc[0].get_text()  # o transform continua valendo
    assert r.json()["size_bytes"] == len(blob)


@pytest.mark.asyncio
async def test_agent_etiqueta_sem_espelho_mantem_a_declaracao(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Pedido ainda sem linha em bling_orders: a declaração fica como veio."""
    from app.services.nf_etiqueta_declaracao import ler_declaracao

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870102"},
        files={"file": ("etq.pdf", _etiqueta_com_declaracao(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert [i.sku for i in ler_declaracao(await _blob_etiqueta(db, "870102"))] == ["b036.24"]


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_grava_declaracao_com_o_item_do_bling(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """No lote, cada fatia casada sai com a declaração dos itens do Bling (uma
    consulta só pra todos os pedidos do lote)."""
    from app.services.nf_etiqueta_declaracao import ItemDeclaracao, ler_declaracao

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    await _seed_pedido(
        db, numero="890101", loja="930101", sku="b026.18",
        nome="Mala Chanfrada M3 tamanho 18 - Prata", unit=350,
        bling_id=920101, numeroloja="260808LOTE77",
    )
    db.add(BlingOrder(
        bling_id=920101, numero="890101", numeroloja="260808LOTE77",
        data=datetime(2026, 6, 23, tzinfo=UTC), loja="930101", situacao="15",
        item_index=1, item_codigo="b027.24",
        item_descricao="Mala Chanfrada M3 tamanho 24 - Branca", item_quantidade=1,
        itemvalor=350,
    ))
    await db.commit()

    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", _etiqueta_com_declaracao(pedido_loja="260808LOTE77"),
                        "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["casadas"] == ["890101"]
    assert ler_declaracao(await _blob_etiqueta(db, "890101")) == [
        ItemDeclaracao("b026.18", "Mala Chanfrada M3 tamanho 18", "Prata", 1),
        ItemDeclaracao("b027.24", "Mala Chanfrada M3 tamanho 24", "Branca", 1),
    ]


async def _consulta_que_aborta(session: AsyncSession, numeros) -> dict:
    """Erro de BANCO de verdade (aborta a transação): sem o savepoint, o
    upsert da etiqueta depois daria InFailedSQLTransaction."""
    from sqlalchemy import text

    await session.execute(text("SELECT 1/0"))
    return {}


async def _consulta_que_levanta(session: AsyncSession, numeros) -> dict:
    raise RuntimeError("consulta dos itens falhou")


@pytest.mark.asyncio
@pytest.mark.parametrize("falha", [_consulta_que_aborta, _consulta_que_levanta])
async def test_agent_etiqueta_sobe_quando_a_busca_dos_itens_falha(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, falha
):
    """A consulta dos itens nunca trava a subida: falhou = grava a etiqueta com
    a declaração como veio do transform."""
    from app.services import nf_etiqueta_itens
    from app.services.nf_etiqueta_declaracao import ler_declaracao

    await _seed_pedido(
        db, numero="870111", loja="930101", sku="b027.24",
        nome="Mala Chanfrada M3 tamanho 24 - Branca", unit=413, bling_id=970111,
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    monkeypatch.setattr(nf_etiqueta_itens, "itens_dos_pedidos", falha)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870111"},
        files={"file": ("etq.pdf", _etiqueta_com_declaracao(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert [i.sku for i in ler_declaracao(await _blob_etiqueta(db, "870111"))] == ["b036.24"]


@pytest.mark.asyncio
@pytest.mark.parametrize("falha", [_consulta_que_aborta, _consulta_que_levanta])
async def test_agent_etiqueta_lote_sobe_quando_a_busca_dos_itens_falha(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch, falha
):
    from app.services import nf_etiqueta_itens
    from app.services.nf_etiqueta_declaracao import ler_declaracao

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    monkeypatch.setattr(nf_etiqueta_itens, "itens_dos_pedidos", falha)
    await _seed_pedido(
        db, numero="890111", loja="930101", sku="b026.18",
        nome="Mala Chanfrada M3 tamanho 18 - Prata", unit=350,
        bling_id=920111, numeroloja="260808LOTE78",
    )
    await db.commit()
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", _etiqueta_com_declaracao(pedido_loja="260808LOTE78"),
                        "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["casadas"] == ["890111"]
    assert [i.sku for i in ler_declaracao(await _blob_etiqueta(db, "890111"))] == ["b036.24"]


def test_declaracao_com_erro_na_subida_loga_warning():
    """'erro' na subida (layout que não deu pra ler, exceção) é warning, como
    na impressão — o blob fica com a declaração do anúncio e tem que aparecer
    no filtro de warning. Os outros status continuam info."""
    import structlog

    from app.routers import nf as nf_router
    from app.services.nf_etiqueta_declaracao import formatar_item

    item = [formatar_item("b027.24", "Mala Chanfrada M3 tamanho 24 - Branca", 1)]
    with structlog.testing.capture_logs() as logs:
        assert nf_router._declaracao_do_bling(b"nao sou pdf", "870199", item, "upload") == (
            b"nao sou pdf",
            "erro",
        )
        nf_router._declaracao_do_bling(_etiqueta_com_declaracao(), "870199", [], "upload")
    niveis = {
        e["status"]: e["log_level"] for e in logs if e.get("event") == "nf_etiqueta_declaracao"
    }
    assert niveis == {"erro": "warning", "sem_itens": "info"}


# --- Rodapé de picking da Shopee com os itens do Bling (09/11/2026) ---------


@pytest.mark.asyncio
async def test_agent_etiqueta_shopee_rodape_com_o_sku_do_bling(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """O transform apaga o rodapé de picking do Upseller (SKU do anúncio) e a
    subida redesenha no mesmo lugar com o SKU do pedido no Bling, mantendo o
    #ref e o Deadline. A declaração também sai com o item do Bling."""
    from app.services.nf_etiqueta_declaracao import ler_declaracao
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    await _seed_pedido(
        db, numero="870301", loja="930301", sku="dg054.sp+a001.sp",
        nome="Uranyx A17 Pro Max 12.128 - Branco + Fone", unit=900, bling_id=970301,
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    raw = etiqueta_shopee([("dg054.ci+a001.ci", 1)], ref="UP2NYY000301")
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870301"},
        files={"file": ("etq.pdf", raw, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    blob = await _blob_etiqueta(db, "870301")
    rodape = ler_picking(blob)
    assert rodape is not None
    assert rodape.itens == (("dg054.sp+a001.sp", 1),)
    assert rodape.ref == "UP2NYY000301" and rodape.deadline == "09/11/2026"
    assert rodape.cabecalho == "SKU: 1; Total Items: 1; #UP2NYY000301; Deadline:09/11/2026"
    import fitz

    txt = fitz.open(stream=blob, filetype="pdf")[0].get_text()
    assert "dg054.ci" not in txt
    assert [i.sku for i in ler_declaracao(blob)] == ["dg054.sp+a001.sp"]


@pytest.mark.asyncio
async def test_agent_etiqueta_shopee_sem_espelho_rodape_como_o_upseller(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Sem itens no Bling (pedido ainda sem espelho, fake, consulta falhou) o
    rodapé volta exatamente como o Upseller imprimiu."""
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    raw = etiqueta_shopee([("b020.12", 8)], ref="UP2NYY000302")
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870302"},
        files={"file": ("etq.pdf", raw, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    rodape = ler_picking(await _blob_etiqueta(db, "870302"))
    cru = ler_picking(raw)
    assert rodape is not None and cru is not None
    assert rodape.cabecalho == cru.cabecalho
    assert rodape.linhas == cru.linhas == (("1. b020.12", "( *8 )"),)


@pytest.mark.asyncio
async def test_agent_etiqueta_sem_rodape_no_cru_continua_sem(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """TikTok/ML/Amazon (sem rodapé no cru): a subida não inventa rodapé."""
    from app.services.nf_etiqueta_picking import ler_picking

    await _seed_pedido(
        db, numero="870303", loja="930303", sku="b027.24",
        nome="Mala Chanfrada M3 tamanho 24 - Branca", unit=413, bling_id=970303,
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870303"},
        files={"file": ("etq.pdf", _etiqueta_com_declaracao(), "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    blob = await _blob_etiqueta(db, "870303")
    assert ler_picking(blob) is None
    import fitz

    assert "Total Items" not in fitz.open(stream=blob, filetype="pdf")[0].get_text()


@pytest.mark.asyncio
async def test_agent_etiqueta_lote_shopee_rodape_com_o_sku_do_bling(
    db: AsyncSession, client: AsyncClient, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """No lote, o rodapé é lido em cada fatia CRUA e redesenhado com os itens
    do Bling do pedido casado."""
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    fake = _FakeBlingSituacao()

    async def _fake_client(_session):
        return fake

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _fake_client)
    await _seed_pedido(
        db, numero="890301", loja="930301", sku="b026.18",
        nome="Mala Chanfrada M3 tamanho 18 - Prata", unit=350,
        bling_id=920301, numeroloja="260808LOTE91",
    )
    db.add(BlingOrder(
        bling_id=920301, numero="890301", numeroloja="260808LOTE91",
        data=datetime(2026, 6, 23, tzinfo=UTC), loja="930301", situacao="15",
        item_index=1, item_codigo="b027.24",
        item_descricao="Mala Chanfrada M3 tamanho 24 - Branca", item_quantidade=2,
        itemvalor=350,
    ))
    await db.commit()
    raw = etiqueta_shopee(
        [("b036.24", 1)], ref="UP2NYY000391", pedido_loja="260808LOTE91"
    )
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta-lote",
        files={"file": ("lote.pdf", raw, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    assert r.json()["casadas"] == ["890301"]
    rodape = ler_picking(await _blob_etiqueta(db, "890301"))
    assert rodape is not None
    assert rodape.itens == (("b026.18", 1), ("b027.24", 2))
    assert rodape.cabecalho == "SKU: 2; Total Items: 3; #UP2NYY000391; Deadline:09/11/2026"


def test_picking_na_subida_loga_e_nunca_trava():
    """'erro' é warning (como a declaração); sem rodapé no cru não loga nem
    mexe; os outros status são info."""
    import structlog

    from app.routers import nf as nf_router
    from app.services.nf_etiqueta_declaracao import formatar_item
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    raw = etiqueta_shopee()
    rodape = ler_picking(raw)
    item = [formatar_item("dg054.sp+a001.sp", "Uranyx A17 - Branco", 1)]
    with structlog.testing.capture_logs() as logs:
        assert nf_router._picking_do_bling(b"nao sou pdf", "870399", item, rodape, "upload") == (
            b"nao sou pdf"
        )
        assert nf_router._picking_do_bling(raw, "870399", item, None, "upload") is raw
        nf_router._picking_do_bling(raw, "870399", item, rodape, "upload")
    niveis = {e["status"]: e["log_level"] for e in logs if e.get("event") == "nf_etiqueta_picking"}
    assert niveis == {"erro": "warning", "ok": "info"}


@pytest.mark.asyncio
async def test_agent_etiqueta_pedido_fake_rodape_e_declaracao_como_o_upseller(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """Pedido fake ('fake.*' no Bling) é de propósito: a declaração fica como o
    marketplace mandou e o rodapé volta com o SKU que o Upseller imprimiu."""
    from app.services.nf_etiqueta_declaracao import ler_declaracao
    from app.services.nf_etiqueta_picking import ler_picking
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import etiqueta_shopee

    await _seed_pedido(
        db, numero="870304", loja="930304", sku="fake.pi",
        nome="Pedido fake", unit=1, bling_id=970304,
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    raw = etiqueta_shopee([("dg054.ci+a001.ci", 1)], ref="UP2NYY000304")
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870304"},
        files={"file": ("etq.pdf", raw, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    blob = await _blob_etiqueta(db, "870304")
    rodape, cru = ler_picking(blob), ler_picking(raw)
    assert rodape is not None
    assert rodape.cabecalho == cru.cabecalho
    assert rodape.linhas == cru.linhas == (("1. dg054.ci+a001.ci", "*1"),)
    assert ler_declaracao(blob) == ler_declaracao(transformar_etiqueta(raw))
    assert "fake" not in " ".join(i.sku for i in ler_declaracao(blob))


@pytest.mark.asyncio
async def test_agent_etiqueta_shopee_deadline_vazio_volta_como_o_upseller(
    db: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """'Deadline: -' (o Upseller sem data) não some do cabeçalho."""
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    raw = etiqueta_shopee([("b020.12", 8)], ref="UP2NYY000305", deadline=None)
    r = await client.post(
        "/api/nf-cadastro/agent/etiqueta",
        data={"pedido_bling": "870305"},
        files={"file": ("etq.pdf", raw, "application/pdf")},
        headers={"X-Agent-Token": _TOKEN},
    )
    assert r.status_code == 200, r.text
    rodape = ler_picking(await _blob_etiqueta(db, "870305"))
    assert rodape.cabecalho == ler_picking(raw).cabecalho
    assert rodape.cabecalho.endswith("; Deadline: -")
