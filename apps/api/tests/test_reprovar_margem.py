"""Link "Reprovar pelo celular" (02/12/2026) — token por ação + página pública.

Decisão do dono: "precisamos remover essas regra de reprovar automaticamente"
+ "segura para analise, mas manda mensagem no threema perguntando se é para
reprovar ou aprovar igual já faz". O robô só segura; o aviso traz o link de
aprovar de sempre e este. O POST tem de fazer EXATAMENTE o Reprovar da aba
Margem (routers/margens._apply_bling_decision_by_pedido), atribuído ao
usuário-sistema "Reprovação via Threema", e só enquanto o pedido continua
segurado pelo robô sem decisão — qualquer outra coisa só informa.
"""

from __future__ import annotations

import asyncio
import time
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.routers import margens as margens_router
from app.routers import reprovar_margem as reprovar_router
from app.services import aprovar_link
from tests.test_margem_auto_hold import _seed_pedido

PEDIDO = "309100"
BLING_ID = 9100

# ---- token por ação (puro) ----


def test_token_de_reprovar_roundtrip():
    t = aprovar_link.gerar_token(PEDIDO, acao="reprovar")
    assert aprovar_link.validar_token(t, acao="reprovar") == PEDIDO


def test_token_de_uma_acao_nao_serve_na_outra():
    """O de aprovar não reprova e o de reprovar não aprova (a ação entra no
    texto assinado)."""
    aprovar = aprovar_link.gerar_token(PEDIDO)
    reprovar = aprovar_link.gerar_token(PEDIDO, acao="reprovar")
    assert aprovar_link.validar_token(aprovar, acao="reprovar") is None
    assert aprovar_link.validar_token(reprovar) is None
    assert aprovar_link.validar_token(reprovar, acao="aprovar") is None


def test_token_de_aprovar_de_antes_continua_valendo():
    """Os links de aprovar já enviados seguem valendo: o texto assinado do
    aprovar não mudou ("aprovar-margem:{pedido}:{exp}")."""
    import base64
    import hashlib
    import hmac

    from app.config import get_settings

    exp = int(time.time()) + 3600
    payload = f"{PEDIDO}:{exp}"
    sig = hmac.new(
        get_settings().jwt_secret.encode(),
        f"aprovar-margem:{payload}".encode(),
        hashlib.sha256,
    ).digest()[:16]

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    antigo = f"{b64(payload.encode())}.{b64(sig)}"
    assert aprovar_link.validar_token(antigo) == PEDIDO
    assert aprovar_link.validar_token(antigo, acao="reprovar") is None


def test_token_de_reprovar_vencido_ou_adulterado_nao_valida():
    velho = int(time.time()) - aprovar_link.VALIDADE_S - 10
    vencido = aprovar_link.gerar_token(PEDIDO, agora=velho, acao="reprovar")
    assert aprovar_link.validar_token(vencido, acao="reprovar") is None
    t = aprovar_link.gerar_token(PEDIDO, acao="reprovar")
    payload, sig = t.split(".", 1)
    outro = aprovar_link.gerar_token("999999", acao="reprovar").split(".", 1)[0]
    assert aprovar_link.validar_token(f"{outro}.{sig}", acao="reprovar") is None
    sig_trocada = ("A" if sig[0] != "A" else "B") + sig[1:]
    assert aprovar_link.validar_token(f"{payload}.{sig_trocada}", acao="reprovar") is None
    assert aprovar_link.validar_token("lixo", acao="reprovar") is None


def test_url_reprovar_usa_app_url():
    url = aprovar_link.url_reprovar(PEDIDO)
    assert url.startswith("http://localhost:3000/api/reprovar/")
    token = url.rsplit("/", 1)[1]
    assert aprovar_link.validar_token(token, acao="reprovar") == PEDIDO


# ---- página pública ----

pytestmark = pytest.mark.asyncio


class _FakeBling:
    """Bling que só grava chamadas: o Reprovar de um 83955 não pode chamar nada."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    async def get_order(self, bling_id: int) -> dict:
        self.calls.append((bling_id, -1))
        return {"id": bling_id, "situacao": {"id": 83955}}

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.calls.append((bling_id, situacao_id))


def _mock_bling(monkeypatch: pytest.MonkeyPatch) -> _FakeBling:
    fake = _FakeBling()

    async def _fake_global(session):  # noqa: ANN001, ANN202
        return fake

    monkeypatch.setattr(margens_router, "_global_bling_client", _fake_global)
    return fake


def _espiar_identificar(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Guarda quem o Histórico identificou (nome do usuário, via)."""
    vistos: list[tuple[str, str]] = []

    async def _fake(session, user, via: str = "tela") -> None:  # noqa: ANN001
        vistos.append((user.name, via))

    monkeypatch.setattr(reprovar_router, "identificar", _fake)
    return vistos


async def _segurado(db: AsyncSession, **kw) -> None:
    """Como o robô deixa o pedido desde 02/12/2026: 83955 + 'Pendente', sem autor."""
    base = {
        "pedido": PEDIDO,
        "bling_id": BLING_ID,
        "situacao": "83955",
        "status": "Pendente",
        "plataforma": "ml",
        "loja": "Loja ML",
    }
    base.update(kw)
    await _seed_pedido(db, **base)


async def _pedido(db: AsyncSession) -> tuple:
    """(situação, pino, autor, verificado) lidos direto do banco."""
    row = (
        await db.execute(
            text(
                "SELECT situacao, status, aprovado_por, verificado FROM bling_orders"
                " WHERE bling_id = :b"
            ),
            {"b": BLING_ID},
        )
    ).one()
    return tuple(row)


async def _snapshot_status(db: AsyncSession) -> str | None:
    return (
        await db.execute(
            text("SELECT bling_status_margem FROM verificar_margem WHERE pedido_bling = :p"),
            {"p": PEDIDO},
        )
    ).scalar_one()


async def _pessoa(db: AsyncSession, nome: str) -> User:
    u = User(
        open_id=f"t-{uuid.uuid4().hex[:8]}",
        email=f"t-{uuid.uuid4().hex[:6]}@hadken.com",
        name=nome,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    return u


def _url(acao: str = "reprovar", pedido: str = PEDIDO) -> str:
    if acao == "reprovar":
        return f"/api/reprovar/{aprovar_link.gerar_token(pedido, acao='reprovar')}"
    return f"/api/aprovar/{aprovar_link.gerar_token(pedido)}"


async def test_get_mostra_confirmacao_do_segurado(client: AsyncClient, db: AsyncSession):
    await _segurado(db)
    r = await client.get(_url())
    assert r.status_code == 200
    assert f"Pedido {PEDIDO}" in r.text
    assert "ml Loja ML" in r.text
    assert "Reprovar pedido" in r.text  # botão do form
    assert "Segurado para análise por margem abaixo da mínima" in r.text
    assert await _pedido(db) == ("83955", "Pendente", None, False)


async def test_get_token_invalido_ou_inexistente(client: AsyncClient, db: AsyncSession):
    r = await client.get("/api/reprovar/qualquer-coisa")
    assert r.status_code == 404 and "Link inválido" in r.text
    r = await client.get(_url(pedido="404404"))
    assert r.status_code == 404 and "Não achei o pedido 404404" in r.text


async def test_post_reprova_como_o_reprovar_da_aba(
    client: AsyncClient,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    make_user,
    auth_as,
):
    """O mesmo fluxo do Reprovar da aba num pedido segurado: o Bling não é
    tocado (já está em Aguardando Cancelamento), pino 'Reprovado' + autor
    (o usuário-sistema) + verificado em bling_orders e no snapshot — e a
    linha sai da aba Pendentes. O Histórico identifica o ator."""
    await _segurado(db)
    fake = _mock_bling(monkeypatch)
    vistos = _espiar_identificar(monkeypatch)

    r = await client.post(_url())

    assert r.status_code == 200, r.text
    assert "reprovado ✓" in r.text
    assert fake.calls == []  # 83955: nada vai ao Bling, como no clique
    sistema = (
        await db.execute(select(User).where(User.open_id == "system:reprovacao-threema"))
    ).scalar_one()
    assert sistema.name == "Reprovação via Threema"
    assert sistema.email == "reprovacao-threema@hadken.com"
    assert sistema.password_hash is None
    assert await _pedido(db) == ("83955", "Reprovado", sistema.id, True)
    assert await _snapshot_status(db) == "Reprovado"
    assert vistos == [("Reprovação via Threema", "threema")]

    # Saiu da aba Pendentes (como o Reprovar no clique) e aparece no filtro Reprovado.
    auth_as(await make_user(permissions={"margem": {"view": True, "edit": True}}))
    pend = await client.get("/api/margens/marketplace?status=Pendente")
    assert pend.status_code == 200
    assert PEDIDO not in {i["pedido_bling"] for i in pend.json()["items"]}
    repr_ = await client.get("/api/margens/marketplace?status=Reprovado")
    assert PEDIDO in {i["pedido_bling"] for i in repr_.json()["items"]}


async def test_post_repetido_so_informa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Idempotente: o 2º toque (ou o mesmo link de outra pessoa) diz quem já
    reprovou e não muda nada."""
    await _segurado(db)
    _mock_bling(monkeypatch)
    url = _url()
    assert (await client.post(url)).status_code == 200
    antes = await _pedido(db)

    r = await client.post(url)

    assert r.status_code == 200
    assert "já está reprovado por Reprovação via Threema" in r.text
    assert await _pedido(db) == antes
    usuarios = (
        (await db.execute(select(User).where(User.open_id == "system:reprovacao-threema")))
        .scalars()
        .all()
    )
    assert len(usuarios) == 1


async def test_token_de_aprovar_nao_reprova_e_o_de_reprovar_nao_aprova(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    await _segurado(db)
    fake = _mock_bling(monkeypatch)
    token_aprovar = aprovar_link.gerar_token(PEDIDO)
    token_reprovar = aprovar_link.gerar_token(PEDIDO, acao="reprovar")

    r1 = await client.post(f"/api/reprovar/{token_aprovar}")
    r2 = await client.post(f"/api/aprovar/{token_reprovar}")
    r3 = await client.get(f"/api/reprovar/{token_aprovar}")

    assert (r1.status_code, r2.status_code, r3.status_code) == (404, 404, 404)
    assert "Link inválido" in r1.text and "Link inválido" in r2.text
    assert fake.calls == []
    assert await _pedido(db) == ("83955", "Pendente", None, False)


async def test_token_vencido_ou_forjado_e_recusado(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    await _segurado(db)
    _mock_bling(monkeypatch)
    velho = int(time.time()) - aprovar_link.VALIDADE_S - 10
    vencido = aprovar_link.gerar_token(PEDIDO, agora=velho, acao="reprovar")
    payload, sig = aprovar_link.gerar_token(PEDIDO, acao="reprovar").split(".", 1)
    forjado = f"{payload}.{('A' if sig[0] != 'A' else 'B') + sig[1:]}"

    for token in (vencido, forjado):
        r = await client.post(f"/api/reprovar/{token}")
        assert r.status_code == 404 and "Link inválido ou vencido" in r.text
    assert await _pedido(db) == ("83955", "Pendente", None, False)


async def test_aprovado_por_pessoa_so_informa_quem(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Alguém já aprovou (aba ou link): a página diz quem e nada muda."""
    fulana = await _pessoa(db, "Fulana")
    await _segurado(db, situacao="6", status="Aprovado")
    await db.execute(
        text("UPDATE bling_orders SET aprovado_por = :u, verificado = true WHERE bling_id = :b"),
        {"u": str(fulana.id), "b": BLING_ID},
    )
    await db.commit()
    fake = _mock_bling(monkeypatch)

    g = await client.get(_url())
    r = await client.post(_url())

    for resp in (g, r):
        assert resp.status_code == 200
        assert "já foi aprovado por Fulana" in resp.text
        assert "Nada foi alterado" in resp.text
    assert fake.calls == []
    assert await _pedido(db) == ("6", "Aprovado", fulana.id, True)


async def test_reprovado_por_pessoa_na_aba_so_informa_quem(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    beltrano = await _pessoa(db, "Beltrano")
    await _segurado(db, status="Reprovado")
    await db.execute(
        text("UPDATE bling_orders SET aprovado_por = :u, verificado = true WHERE bling_id = :b"),
        {"u": str(beltrano.id), "b": BLING_ID},
    )
    await db.commit()
    _mock_bling(monkeypatch)

    r = await client.post(_url())

    assert r.status_code == 200
    assert "já está reprovado por Beltrano" in r.text
    assert await _pedido(db) == ("83955", "Reprovado", beltrano.id, True)


async def test_reprovado_pelo_robo_na_regra_antiga_so_informa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    await _segurado(db, status="Reprovado")
    _mock_bling(monkeypatch)

    r = await client.post(_url())

    assert r.status_code == 200
    assert "já está reprovado pelo robô da Margem" in r.text
    assert await _pedido(db) == ("83955", "Reprovado", None, False)


async def test_pedido_que_andou_so_informa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """O pedido saiu de Aguardando Cancelamento (alguém mexeu no Bling) — o
    link não reprova mais: diz a situação e não muda nada."""
    await _segurado(db, situacao="6")
    fake = _mock_bling(monkeypatch)

    r = await client.post(_url())

    assert r.status_code == 200
    assert "não está mais segurado" in r.text
    assert "situação: Em aberto" in r.text
    assert fake.calls == []
    assert await _pedido(db) == ("6", "Pendente", None, False)


async def test_aprovar_depois_de_reprovado_pelo_link_so_informa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """A mesma mensagem vai pra várias pessoas: se uma reprovou, o link de
    aprovar de outra não desfaz a decisão — só informa (desfazer é pela aba)."""
    await _segurado(db)
    fake = _mock_bling(monkeypatch)
    assert (await client.post(_url())).status_code == 200
    antes = await _pedido(db)

    g = await client.get(_url("aprovar"))
    r = await client.post(_url("aprovar"))

    for resp in (g, r):
        assert resp.status_code == 200
        assert "já foi reprovado por Reprovação via Threema" in resp.text
    assert fake.calls == []
    assert await _pedido(db) == antes


async def test_reprovar_depois_de_aprovado_pelo_link_so_informa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """E o contrário: aprovado pelo link (sai de 83955), o de reprovar só informa."""
    await _segurado(db)
    fake = _mock_bling(monkeypatch)
    assert (await client.post(_url("aprovar"))).status_code == 200
    antes = await _pedido(db)
    assert antes[:2] == ("6", "Aprovado")
    chamadas = list(fake.calls)

    r = await client.post(_url())

    assert r.status_code == 200
    assert "já foi aprovado por Aprovação via Threema" in r.text
    assert fake.calls == chamadas
    assert await _pedido(db) == antes


# ─────────── 02/12/2026: correções da revisão ───────────


class _BlingQueEspera(_FakeBling):
    """Para a aprovação no PATCH da situação até o teste mandar seguir — a
    janela de Bling em que o link de aprovar já leu o pedido e ainda não
    gravou."""

    def __init__(self) -> None:
        super().__init__()
        self.entrou = asyncio.Event()
        self.seguir = asyncio.Event()

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.entrou.set()
        await self.seguir.wait()
        await super().update_order_situacao(bling_id, situacao_id)


async def test_reprovar_espera_a_aprovacao_em_curso_e_le_aprovado(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Os dois links vão na mesma mensagem pra várias pessoas: A toca em
    Aprovar (Bling em curso) e B toca em Reprovar logo depois. O reprovar
    ESPERA a trava do aprovar e lê 'Aprovado' — só informa. Antes, o aprovar
    lia sem trava: B gravava 'Reprovado' ("reprovado ✓") e o UPDATE de A
    gravava 'Aprovado' por cima, com a venda seguindo o fluxo."""
    await _segurado(db)
    fake = _BlingQueEspera()

    async def _global(session):  # noqa: ANN001, ANN202
        return fake

    monkeypatch.setattr(margens_router, "_global_bling_client", _global)
    aprovar = asyncio.create_task(client.post(_url("aprovar")))
    await asyncio.wait_for(fake.entrou.wait(), 5)
    reprovar = asyncio.create_task(client.post(_url()))

    await asyncio.sleep(0.5)
    # Lê antes de soltar e só confere no fim: se falhar, as duas requisições
    # terminam antes (senão o teste travaria na limpeza do banco).
    parado = not reprovar.done()  # parado na trava do aprovar
    fake.seguir.set()
    ra = await asyncio.wait_for(aprovar, 10)
    rr = await asyncio.wait_for(reprovar, 10)

    assert parado
    assert ra.status_code == 200 and "aprovado ✓" in ra.text
    assert rr.status_code == 200
    assert "já foi aprovado por Aprovação via Threema" in rr.text
    assert (await _pedido(db))[:2] == ("6", "Aprovado")


async def test_link_de_aprovar_ainda_aprova_o_reprovado_na_aba(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Fora a resposta do MESMO aviso (o reprovado pelo link), o link de
    aprovar segue como sempre foi: aprova também o reprovado na aba — mudar
    isso é regra que o dono não pediu."""
    beltrano = await _pessoa(db, "Beltrano")
    await _segurado(db, status="Reprovado")
    await db.execute(
        text("UPDATE bling_orders SET aprovado_por = :u, verificado = true WHERE bling_id = :b"),
        {"u": str(beltrano.id), "b": BLING_ID},
    )
    await db.commit()
    fake = _mock_bling(monkeypatch)

    g = await client.get(_url("aprovar"))
    r = await client.post(_url("aprovar"))

    assert g.status_code == 200 and "Aprovar pedido" in g.text
    assert r.status_code == 200 and "aprovado ✓" in r.text
    assert (BLING_ID, 6) in fake.calls
    situacao, status, autor, _ = await _pedido(db)
    assert (situacao, status) == ("6", "Aprovado")
    assert autor != beltrano.id  # agora é o "Aprovação via Threema"


async def test_pendente_com_autor_em_83955_diz_que_voltou_para_analise(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Segurado com autor = uma pessoa devolveu pra análise na aba (ex.:
    Reprovou e depois escolheu 'Pendente'). A página não diz "não está mais
    segurado" (estaria errado) — diz o que houve, e nada muda."""
    beltrano = await _pessoa(db, "Beltrano")
    await _segurado(db)
    await db.execute(
        text("UPDATE bling_orders SET aprovado_por = :u WHERE bling_id = :b"),
        {"u": str(beltrano.id), "b": BLING_ID},
    )
    await db.commit()
    fake = _mock_bling(monkeypatch)

    r = await client.post(_url())

    assert r.status_code == 200
    assert "foi devolvido para análise por Beltrano" in r.text
    assert "continua em Aguardando Cancelamento" in r.text
    assert "não está mais segurado" not in r.text
    assert fake.calls == []
    assert (await _pedido(db))[:3] == ("83955", "Pendente", beltrano.id)


async def test_aprovado_devolvido_a_pendente_e_segurado_de_novo_o_link_reprova(
    client: AsyncClient,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    make_user,
    auth_as,
):
    """Robô segurou → Fulana aprovou na aba (Em aberto, autor) → voltou o
    seletor pra 'Pendente' (o seletor não limpa o autor) → o robô segura de
    novo e manda a pergunta com os dois links. O hold zera o autor (segurar =
    sem decisão), então o Reprovar do aviso novo funciona."""
    from app.services import margem_auto_hold
    from tests.test_margem_auto_hold import FakeBling

    await _segurado(db)
    _mock_bling(monkeypatch)
    fulana = await make_user(permissions={"margem": {"view": True, "edit": True}})
    auth_as(fulana)
    url = f"/api/margens/marketplace/status/{PEDIDO}"
    assert (await client.patch(url, json={"status": "Aprovado"})).status_code == 200
    assert (await client.patch(url, json={"status": "Pendente"})).status_code == 200
    assert (await _pedido(db))[:3] == ("6", "Pendente", fulana.id)

    res = await margem_auto_hold.run(db, client=FakeBling())

    assert res["held"] == 1
    assert await _pedido(db) == ("83955", "Pendente", None, False)
    snap = (
        await db.execute(
            text(
                "SELECT bling_status_margem, aprovado_por, verificado FROM verificar_margem"
                " WHERE pedido_bling = :p"
            ),
            {"p": PEDIDO},
        )
    ).one()
    assert tuple(snap) == ("Pendente", None, False)

    r = await client.post(_url())

    assert r.status_code == 200 and "reprovado ✓" in r.text
    assert (await _pedido(db))[:2] == ("83955", "Reprovado")
