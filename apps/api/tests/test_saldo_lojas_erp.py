"""Saldo das lojas pelo ERP (07/12/2026): o número das lojas sai do Disponível do ERP quando a
chave vale; sem a chave (ou sem o ERP) tudo segue com o número do Bling, como sempre foi.

O ERP destes testes é o app de verdade (erp_local) num SQLite temporário, ligado no lugar da rede;
o Redis é o de teste, em chaves só deste teste; a fila do arq é falsa.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import get_settings
from app.erp_local import saldo_lojas
from app.erp_local.api import create_app
from app.models import (
    BackgroundJob,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
    User,
    UserRole,
    UserStatus,
)
from app.redis_client import redis
from app.routers import webhooks
from app.security.cipher import encrypt_json
from app.services import saldo_lojas_erp as svc
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.bling import BlingClient
from app.services.sync_orchestrator import SyncOrchestrator

# --------------------------------------------------------------------------- cenário


@pytest_asyncio.fixture(autouse=True)
async def _chaves_do_teste(monkeypatch):
    marca = uuid.uuid4().hex[:8]
    monkeypatch.setattr(svc, "POR_SKU", f"teste:{marca}:saldo_lojas:sku")
    monkeypatch.setattr(svc, "POR_BLING", f"teste:{marca}:saldo_lojas:bling")
    monkeypatch.setattr(svc, "POR_NUMERO", f"teste:{marca}:saldo_lojas:numero")
    monkeypatch.setattr(svc, "TAGS", f"teste:{marca}:saldo_lojas:tags")
    novas = ("ESTADO", "CONTAGEM", "ENVIADO", "REENVIO", "MANDARIA", "MANDARIA_LIDA", "NOVO")
    for nome in novas:
        monkeypatch.setattr(svc, nome, f"teste:{marca}:{getattr(svc, nome)}")
    yield
    await redis.delete(
        svc.POR_SKU, svc.POR_BLING, svc.POR_NUMERO, svc.TAGS, *(getattr(svc, n) for n in novas)
    )


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP com o cenário de demonstração: demo.aparelho 8, demo.fone 5, demo.kit = 5."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _motores(base, reserva="ligada", fisico="ligada"):
    from app.erp_local import tags_envio

    with base.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado=? WHERE id=1", (reserva,))
        db.execute("UPDATE baixa_pedidos_meta SET estado=? WHERE id=1", (fisico,))
        # A lista de Tag de envio que o robô guarda (M-355): sem ela não há número do produto.
        db.execute(tags_envio.TABLE)
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)",
            (json.dumps([".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]), base.now()),
        )


def _ligar(base, reserva="ligada", fisico="ligada"):
    _motores(base, reserva, fisico)
    if reserva == fisico == "ligada":
        saldo_lojas.ligar(base, "teste")


def _observar(base):
    _motores(base)
    saldo_lojas.observar(base, "teste")


def _codigo(base, sku, fisico=0, reservado=0, *, ativo=True):
    """Um código simples no Estoque (depósito geral)."""
    with base.connection() as db:
        db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, sku, "simple", "[]"))
        db.execute(
            "INSERT INTO balances VALUES (?,?,?,?)", (sku, "geral", str(fisico), str(reservado))
        )
        if not ativo:
            db.execute(
                "INSERT INTO catalog_origin VALUES (?,?)", (sku, json.dumps({"sellable": False}))
            )


@pytest.fixture
def sino():
    """O sino dos administradores (alerts.avisar_administradores), sem gravar."""
    with patch("app.services.alerts.avisar_administradores", AsyncMock(return_value=True)) as s:
        yield s


def _reservar(base, sku, quantidade):
    with base.connection() as db:
        db.execute(
            "UPDATE balances SET reserved=? WHERE sku=? AND depot='geral'", (str(quantidade), sku)
        )


@pytest.fixture
def fila():
    falsa = AsyncMock()
    falsa.enqueue_job = AsyncMock(return_value=type("J", (), {"job_id": "arq-1"}))
    with (
        patch("app.worker_pool.get_arq_sync_pool", AsyncMock(return_value=falsa)),
        patch("app.routers.webhooks.get_arq_sync_pool", AsyncMock(return_value=falsa)),
    ):
        yield falsa


@pytest_asyncio.fixture
async def user(db) -> User:
    u = User(
        open_id=f"email:sl-{uuid.uuid4().hex[:8]}@davinci-test.com",
        email=f"sl-{uuid.uuid4().hex[:8]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _conta(db, user, platform) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=platform,
        name=f"conta-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json(
            {"access_token": "x", "shop_id": 1, "user_id": 1, "expires_at": 9999999999}
        ),
        status="active",
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _produto(db, user, sku, *, stock, bling_id=None, situacao="A", loja=None, bling=None):
    """Um produto do DaVinci com o espelho em `stock`; `loja`/`bling` = contas para os vínculos."""
    p = Product(
        user_id=user.id,
        sku=sku,
        name=f"nome {sku}",
        situacao=situacao,
        stock=stock,
        bling_product_id=bling_id,
    )
    db.add(p)
    await db.flush()
    for integ in (bling, loja):
        if integ is None:
            continue
        db.add(
            ProductLink(
                user_id=user.id,
                product_id=p.id,
                integration_id=integ.id,
                platform=integ.platform,
                external_id=str(bling_id or uuid.uuid4().int % 10**9),
                external_sku=sku,
                stock=stock,
                last_sync_status=LinkSyncStatus.OK,
            )
        )
    await db.commit()
    await db.refresh(p)
    return p


async def _reler(db, produto) -> Product:
    return (
        await db.execute(
            select(Product)
            .where(Product.id == produto.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _jobs(db, produto) -> list[BackgroundJob]:
    todos = (await db.execute(select(BackgroundJob))).scalars().all()
    return [j for j in todos if (j.payload or {}).get("product_id") == str(produto.id)]


# --------------------------------------------------------------------------- regras puras


def test_o_limite_da_venda_e_o_mesmo_do_aviso_do_bling():
    assert svc.LIMITE_VENDA == webhooks.WEBHOOK_LOW_STOCK_LIMIT


@pytest.mark.parametrize(
    ("anterior", "novo", "vai"),
    [
        (10, 10, False),  # igual
        (0, 0, False),
        (10, 0, True),  # zerou: sempre
        (3, 9, True),  # subiu: sempre
        (0, 1, True),
        (20, 12, False),  # desceu com saldo alto: fica para a sincronização do dia
        (20, 6, False),
        (20, 5, True),  # desceu com saldo baixo: vai
        (4, 1, True),
    ],
)
def test_propaga_como_o_aviso_do_bling(anterior, novo, vai):
    assert svc.propaga(anterior, novo) is vai


def test_numero_vai_e_volta_do_redis_e_nunca_publica_negativo():
    assert svc.Numero.de_texto(svc.Numero(3, 5, 2).texto()) == svc.Numero(3, 5, 2)
    assert svc.Numero.de_texto(svc.Numero(4).texto()) == svc.Numero(4, None, None)
    assert svc.Numero.de_texto(None) is None and svc.Numero.de_texto("x|y|z") is None
    # O cadastro vai junto: ativo ou não no ERP.
    inativo = svc.Numero(0, 5, 0, ativo=False)
    assert svc.Numero.de_texto(inativo.texto()) == inativo and inativo.texto() == "0|5|0|0"
    assert svc.Numero(3, 5, 2).texto() == "3|5|2|1"
    # Guardado pela versão anterior (sem o quarto campo): conta como ativo. Lixo: não lê.
    assert svc.Numero.de_texto("3|5|2") == svc.Numero(3, 5, 2, ativo=True)
    assert svc.Numero.de_texto("3|5|2|x") is None and svc.Numero.de_texto("3|5|2|1|1|1") is None
    # M-705: o quinto campo é o Estoque de venda do número (sem ele, None).
    assert svc.Numero.de_texto("3|5|2|1|-1") == svc.Numero(3, 5, 2, venda=-1)
    assert svc.Numero(3, 5, 2, venda=-1).alvo == 0 and svc.Numero(3, 5, 2).alvo is None
    # Regra nova (10/12): o código com tag inativo/excluído não zera o anúncio: vale a soma.
    assert svc.Numero(0, 5, 0, ativo=False, venda=9).alvo == 9
    negativo = svc.Numero(-2, 3, 5)
    assert (negativo.publicar, negativo.reserva_do_espelho) == (0, 3)
    assert svc.Numero(4).reserva_do_espelho is None  # kit: não mexe na reserva do espelho


def test_casa_pelo_id_do_bling_antes_do_codigo():
    saldos = svc.saldos_da_leitura(
        {
            "saldos": {
                "a1": {"disponivel": 3, "fisico": 4, "reservado": 1, "bling_id": "77"},
                "b2": {"disponivel": 9, "fisico": None, "reservado": None, "bling_id": None},
                "c3": {"disponivel": 0, "fisico": 4, "reservado": 0, "ativo": False},
                "ruim": {"disponivel": None},
                "": {"disponivel": 1},
            }
        }
    )
    assert len(saldos) == 3
    assert saldos.de("B2").disponivel == 9
    # Sem "ativo" na leitura (ERP da versão anterior) o produto conta como ativo.
    assert saldos.de("b2").ativo is True and saldos.de("a1").ativo is True
    assert saldos.de("c3").ativo is False and saldos.de("c3").publicar == 0
    assert saldos.de("outro-codigo", 77).disponivel == 3  # renomeado no DaVinci: vale o id
    assert saldos.de("b2", 999).disponivel == 9  # id desconhecido: cai no código
    assert saldos.de("nao-tem", 999) is None and saldos.de(None) is None


# --------------------------------------------------------------------------- a rodada


@pytest.mark.asyncio
async def test_chave_desligada_nao_mexe_em_nada(db, user, erp, fila):
    p = await _produto(db, user, "demo.fone", stock=9)
    resumo = await svc.rodada(db)
    assert resumo == {"valendo": False, "chave": "desligada"}
    assert (await _reler(db, p)).stock == 9
    assert await svc.numero("demo.fone") is None and not await svc.todos()
    assert await svc.estado() == svc.DESLIGADO
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_motor_pausado_tira_os_numeros_do_ar(db, user, erp, fila, sino):
    _ligar(erp)
    await svc.rodada(db)
    assert (await svc.numero("demo.fone")).disponivel == 5
    _ligar(erp, reserva="pausada")
    assert (await svc.rodada(db))["valendo"] is False
    assert await svc.numero("demo.fone") is None
    # Tudo o que lê a chave age como Desligado, e o sino avisa.
    assert await svc.estado() == svc.DESLIGADO
    assert any("parado" in c.args[0] for c in sino.await_args_list)


# --------------------------------------------------------------------------- Estoque de venda


@pytest.mark.asyncio
async def test_ligado_acerta_o_espelho_e_manda_toda_diferenca(db, user, erp, fila):
    """M-705, Ligado: o espelho é o Disponível do código (como a chave de 07/12); a loja recebe o
    Estoque de venda e TODA diferença vai — também a que desceu e ficou acima de 5."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    bling = await _conta(db, user, IntegrationPlatform.BLING)
    _reservar(erp, "demo.fone", 2)  # Disponível 3 (Físico 5 − Reservado 2)
    _ligar(erp)
    venda_baixa = await _produto(db, user, "demo.fone", stock=5, loja=ml, bling=bling)
    venda_alta = await _produto(db, user, "demo.aparelho", stock=12, loja=ml)  # ERP 8
    reposicao = await _produto(db, user, "DEMO.KIT", stock=1, loja=ml)  # ERP 3, caixa diferente
    sem_anuncio = await _produto(db, user, "demo.fone", stock=9, bling=bling)
    excluido = await _produto(db, user, "demo.aparelho", stock=4, situacao="E", loja=ml)
    fora_do_erp = await _produto(db, user, "nao.existe.no.erp", stock=7, loja=ml)

    resumo = await svc.rodada(db)

    assert resumo["estado"] == svc.LIGADO and resumo["mudaram"] == 4
    assert (resumo["enviados"], resumo["sem_anuncio"], resumo["para_a_proxima"]) == (3, 1, 0)
    lido = await _reler(db, venda_baixa)
    assert (lido.stock, lido.reserved_stock) == (3, 2)  # espelho + reserva = Físico 5
    assert (await _reler(db, venda_alta)).stock == 8
    kit = await _reler(db, reposicao)
    assert (kit.stock, kit.reserved_stock) == (3, 0)  # kit: a reserva do espelho fica como está
    assert (await _reler(db, sem_anuncio)).stock == 3
    assert (await _reler(db, excluido)).stock == 4  # excluído já publica 0: não mexe
    assert (await _reler(db, fora_do_erp)).stock == 7  # sem registro no Estoque: fica

    (job,) = await _jobs(db, venda_baixa)
    assert job.payload["trigger"] == "estoque_venda"
    assert (job.payload["anterior"], job.payload["stock"], job.total) == (None, 3, 2)
    assert job.arq_job_id == "arq-1"
    assert len(await _jobs(db, venda_alta)) == 1 and len(await _jobs(db, reposicao)) == 1
    assert not await _jobs(db, sem_anuncio) and not await _jobs(db, fora_do_erp)
    chamadas = [c.args for c in fila.enqueue_job.await_args_list]
    assert {c[0] for c in chamadas} == {"sync_product_run"}

    # Rodada seguinte sem mudança no Estoque: nada de novo.
    fila.enqueue_job.reset_mock()
    de_novo = await svc.rodada(db)
    assert (de_novo["mudaram"], de_novo["espelho"]) == (0, 0)
    fila.enqueue_job.assert_not_awaited()

    # Desceu de 8 para 7 (acima de 5): hoje só acertaria o espelho; em Ligado vai à loja.
    _reservar(erp, "demo.aparelho", 1)
    terceira = await svc.rodada(db)
    assert terceira["enviados"] == 1
    ultimo = (await _jobs(db, venda_alta))[-1]
    assert (ultimo.payload["anterior"], ultimo.payload["stock"]) == (8, 7)


@pytest.mark.asyncio
async def test_primeira_rodada_em_ligado_so_manda_o_que_difere_da_loja(db, user, erp, fila):
    """Sem marca do último envio (entrou agora em Ligado): a régua é o último número que o anúncio
    recebeu; quem já está certo na loja só é marcado (nada de reenviar milhares de iguais)."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    certo = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)  # loja 8, Estoque 8
    errado = await _produto(db, user, "demo.fone", stock=2, loja=ml)  # loja 2, Estoque 5
    resumo = await svc.rodada(db)
    assert (resumo["mudaram"], resumo["ja_na_loja"], resumo["enviados"]) == (1, 1, 1)
    assert not await _jobs(db, certo) and len(await _jobs(db, errado)) == 1
    assert (await redis.hgetall(svc.ENVIADO))[str(certo.id)] == "8"


@pytest.mark.asyncio
async def test_ligado_todo_anuncio_do_numero_recebe_a_soma_dos_armazens(db, user, erp, fila):
    """dg054.ci −1 + dg054.sp 5: os dois anúncios recebem 5, como hoje (Marco, 11/12: cada
    armazém entra com piso 0; a soma do número segue 4); mudou um armazém sem anúncio: vai a
    todos os anúncios do número."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    _codigo(erp, "dg054.ra", 0)
    _ligar(erp)
    ci = await _produto(db, user, "dg054.ci", stock=0)  # sem anúncio
    sp = await _produto(db, user, "dg054.sp", stock=5, loja=ml)
    await svc.rodada(db)
    assert await svc.venda_do_anuncio(sp) == 5 and await svc.venda_do_anuncio(ci) == 5
    from app.services import estoque_familia

    assert await estoque_familia.saldo_publicavel(db, sp) == 5
    # O anúncio já está com 5, o número de hoje: a primeira rodada só marca, não reenvia.
    assert list(await _jobs(db, sp)) == []

    with erp.connection() as banco:
        banco.execute("UPDATE balances SET physical='3' WHERE sku='dg054.ra'")
    await svc.rodada(db)
    assert sorted(j.payload["stock"] for j in await _jobs(db, sp)) == [8]


@pytest.mark.asyncio
async def test_ligado_codigo_com_tag_excluido_no_estoque_nao_zera_o_anuncio(db, user, erp, fila):
    """Regra nova (10/12): o anúncio de dg055.ci (inativo no Estoque) recebe a soma do número."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg055.ci", 4, ativo=False)
    _codigo(erp, "dg055.sp", 5)
    _ligar(erp)
    ci = await _produto(db, user, "dg055.ci", stock=4, loja=ml)
    sp = await _produto(db, user, "dg055.sp", stock=5, loja=ml)
    await svc.rodada(db)
    assert (await svc.venda_do_anuncio(ci), await svc.venda_do_anuncio(sp)) == (5, 5)
    assert [j.payload["stock"] for j in await _jobs(db, ci)] == [5]
    assert await _jobs(db, sp) == []  # já estava com 5


@pytest.mark.asyncio
async def test_ligado_numero_todo_excluido_recebe_zero(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg058.ci", 4, ativo=False)
    _ligar(erp)
    ci = await _produto(db, user, "dg058.ci", stock=4, loja=ml)
    await svc.rodada(db)
    assert await svc.venda_do_anuncio(ci) == 0


@pytest.mark.asyncio
async def test_ligado_produto_sem_tag_acha_o_numero_tirando_a_tag(db, user, erp, fila):
    """Regra nova (10/12): o produto dg054 (sem tag, sem código igual no Estoque) recebe a soma de
    dg054.ci e dg054.sp; o espelho dele não muda (não há o Disponível do próprio código)."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    _ligar(erp)
    sem_tag = await _produto(db, user, "DG054", stock=9, loja=ml)
    await svc.rodada(db)
    assert await svc.venda_do_anuncio(sem_tag) == 4
    from app.services import estoque_familia

    assert await estoque_familia.saldo_publicavel(db, sem_tag) == 4
    assert [j.payload["stock"] for j in await _jobs(db, sem_tag)] == [4]
    assert (await _reler(db, sem_tag)).stock == 9


@pytest.mark.asyncio
async def test_ligado_produto_sem_tag_puro_e_mala(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg060", 3)
    _codigo(erp, "b030.18", 4)  # ".18" é tamanho, não Tag de envio
    _ligar(erp)
    puro = await _produto(db, user, "dg060", stock=0, loja=ml)
    mala = await _produto(db, user, "b030.18", stock=0, loja=ml)
    await svc.rodada(db)
    assert (await svc.venda_do_anuncio(puro), await svc.venda_do_anuncio(mala)) == (3, 4)
    assert ((await _reler(db, puro)).stock, (await _reler(db, mala)).stock) == (3, 4)


@pytest.mark.asyncio
async def test_ligado_sem_a_lista_de_tags_o_produto_sem_tag_funciona(db, user, erp, fila, sino):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg060", 3)
    _ligar(erp)
    with erp.connection() as banco:
        banco.execute("DELETE FROM envio_tags")
    puro = await _produto(db, user, "dg060", stock=0, loja=ml)
    resumo = await svc.rodada(db)
    assert "incompleta" not in resumo and resumo["estado"] == svc.LIGADO
    assert await svc.venda_do_anuncio(puro) == 3
    sino.assert_not_awaited()


@pytest.mark.asyncio
async def test_ligado_estoque_virtual_fica_com_o_menor_dos_dois(db, user, erp, fila):
    from app.services import estoque_virtual

    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    _ligar(erp)
    sp = await _produto(db, user, "dg054.sp", stock=5, loja=ml)
    await svc.rodada(db)
    link = (
        await db.execute(select(ProductLink).where(ProductLink.product_id == sp.id))
    ).scalar_one()
    link.estoque_virtual_ligado, link.estoque_virtual = True, 2
    assert await estoque_virtual.numero_para_o_anuncio(db, sp, link) == (2, 5)
    link.estoque_virtual = 9
    assert await estoque_virtual.numero_para_o_anuncio(db, sp, link) == (5, 5)


@pytest.mark.asyncio
async def test_ligado_sem_registro_no_estoque_nao_envia(db, user, erp, fila, monkeypatch):
    """Código de anúncio sem registro no Estoque: não envia e fica o último número (hoje segue o
    Bling)."""
    _ligar(erp)
    await svc.rodada(db)
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(db, user, monkeypatch, bling=bling)
    with pytest.raises(svc.SemRegistroNoEstoqueError):
        await svc.venda_do_anuncio(p)
    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])
    assert loja.envios == []
    link = (
        await db.execute(
            select(ProductLink).where(
                ProductLink.product_id == p.id,
                ProductLink.platform != IntegrationPlatform.BLING,
            )
        )
    ).scalar_one()
    assert link.stock == 10  # o último número fica


@pytest.mark.asyncio
async def test_desligado_e_observar_o_anuncio_recebe_o_numero_de_hoje(db, user, erp, fila):
    """Desligado e Observar: venda_do_anuncio não decide nada (None) e o saldo_publicavel é o de
    sempre, letra por letra."""
    from app.services import estoque_familia

    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    p = await _produto(db, user, "dg054.sp", stock=5)
    hoje = await estoque_familia.saldo_publicavel(db, p)
    await svc.rodada(db)
    assert await svc.venda_do_anuncio(p) is None
    assert await estoque_familia.saldo_publicavel(db, p) == hoje
    _observar(erp)
    await svc.rodada(db)
    assert await svc.estado() == svc.OBSERVAR
    assert await svc.venda_do_anuncio(p) is None
    assert await estoque_familia.saldo_publicavel(db, p) == hoje


@pytest.mark.asyncio
async def test_desligado_o_erp_nem_calcula_o_estoque_de_venda(db, user, erp, fila, monkeypatch):
    """Desligado (com os dois motores ligados e a lista de tags guardada: só a chave desliga): o ERP
    devolve a posição sem calcular nada (erp_local/saldo_lojas.leitura) e o anúncio recebe o número
    de hoje. Prova de que as regras do Estoque de venda (.cd/.dv fora, kit pela soma) não
    chegam às lojas em Desligado: com o .cd e um kit em dois armazéns, a conta nova nem roda."""
    from app.erp_local import estoque_venda
    from app.services import estoque_familia

    def _nunca(*_a, **_k):
        raise AssertionError("Desligado não calcula o Estoque de venda")

    _motores(erp)
    _codigo(erp, "dg054.cd", 40)
    _codigo(erp, "dg054.sp", 5)
    p = await _produto(db, user, "dg054.sp", stock=5)
    hoje = await estoque_familia.saldo_publicavel(db, p)
    monkeypatch.setattr(estoque_venda, "calcular", _nunca)
    resumo = await svc.rodada(db)
    assert resumo == {"valendo": False, "chave": "desligada"}
    assert await svc.venda_do_anuncio(p) is None
    assert await estoque_familia.saldo_publicavel(db, p) == hoje
    assert await svc.numero("dg054.sp") is None and not await svc.todos()
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_observar_guarda_o_que_mandaria_e_nao_envia(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    _observar(erp)
    sp = await _produto(db, user, "dg054.sp", stock=5, loja=ml)
    fora = await _produto(db, user, "nao.existe", stock=3, loja=ml)

    resumo = await svc.rodada(db)

    assert (resumo["estado"], resumo["anuncios"], resumo["sem_registro"]) == (svc.OBSERVAR, 2, 1)
    fila.enqueue_job.assert_not_awaited()
    assert (await _reler(db, sp)).stock == 5  # o espelho não muda
    assert await svc.numero("dg054.sp") is None  # o envio segue com o número de hoje
    links = {
        pid: lid
        for lid, pid in (
            await db.execute(select(ProductLink.id, ProductLink.product_id))
        ).all()
    }
    mandaria = await redis.hgetall(svc.MANDARIA)
    # 11/12: o anúncio do código recebe a soma com cada armazém no piso 0 (.ci −1 → 0): 5.
    assert mandaria[str(links[sp.id])].split("|")[0] == "5"
    assert mandaria[str(links[fora.id])].split("|")[0] == "sem registro"
    hora = mandaria[str(links[sp.id])].split("|")[1]
    # Regra nova (10/12): o produto sem tag (dg054) mandaria a soma do número (sem piso por
    # armazém: 4 — ele não é código no Estoque e vai pelo `numeros` da leitura).
    sem_tag = await _produto(db, user, "dg054", stock=0, loja=ml)
    await svc.rodada(db)
    link_sem_tag = (
        await db.execute(select(ProductLink.id).where(ProductLink.product_id == sem_tag.id))
    ).scalar_one()
    assert (await redis.hgetall(svc.MANDARIA))[str(link_sem_tag)].split("|")[0] == "4"

    # Mesma leitura: a hora fica a de quando passou a ser esse número.
    await svc.rodada(db)
    assert (await redis.hgetall(svc.MANDARIA))[str(links[sp.id])].split("|")[1] == hora


@pytest.mark.asyncio
async def test_leitura_incompleta_nao_envia_e_avisa(db, user, erp, fila, sino):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    for n in range(10):
        _codigo(erp, f"x{n:03d}.ci", 5)
    _ligar(erp)
    p = await _produto(db, user, "x000.ci", stock=5, loja=ml)
    primeira = await svc.rodada(db)
    contagem = int(await redis.get(svc.CONTAGEM))
    assert primeira["estado"] == svc.LIGADO and contagem >= 10
    fila.enqueue_job.reset_mock()

    # Some 2 de 13 códigos (mais de 1%): nada é enviado, fica o último número, o sino avisa.
    with erp.connection() as banco:
        for sku in ("x008.ci", "x009.ci"):
            banco.execute("DELETE FROM balances WHERE sku=?", (sku,))
            banco.execute("DELETE FROM products WHERE sku=?", (sku,))
        banco.execute("UPDATE balances SET physical='0' WHERE sku='x000.ci'")
    resumo = await svc.rodada(db)
    assert resumo == {"estado": svc.LIGADO, "incompleta": "menos produtos"}
    fila.enqueue_job.assert_not_awaited()
    assert (await svc.numero("x000.ci")).venda == 5 and await svc.venda_do_anuncio(p) == 5
    (aviso,) = sino.await_args_list
    assert aviso.args[0] == (
        f"Estoque de venda: leitura incompleta, {contagem - 2} de {contagem} produtos. "
        "Nada foi enviado."
    )
    assert aviso.kwargs["dedupe_key"].startswith("estoque_venda_incompleta:")  # um por hora


@pytest.mark.asyncio
async def test_voltar_para_desligado_reenvia_a_todos_comecando_pelos_zeros(
    db, user, erp, fila, monkeypatch
):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    with erp.connection() as banco:
        banco.execute("UPDATE balances SET physical='0' WHERE sku='demo.fone'")
    _ligar(erp)
    zerado = await _produto(db, user, "demo.fone", stock=3, loja=ml)  # Ligado: 0
    cheio = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)  # Ligado: 8
    await svc.rodada(db)
    fila.enqueue_job.reset_mock()

    monkeypatch.setattr(svc, "REENVIO_POR_RODADA", 1)
    saldo_lojas.desligar(erp, "teste")
    primeira = await svc.rodada(db)
    assert primeira["valendo"] is False and primeira["reenviados"] == 1
    (chamada,) = fila.enqueue_job.await_args_list
    assert chamada.args[3] == str(zerado.id)  # o que estava com 0 primeiro
    gatilhos = sorted(j.payload["trigger"] for j in await _jobs(db, zerado))
    assert gatilhos == ["estoque_venda", "estoque_venda_desligado"]
    segunda = await svc.rodada(db)
    assert segunda["reenviados"] == 1
    assert fila.enqueue_job.await_args_list[-1].args[3] == str(cheio.id)
    terceira = await svc.rodada(db)
    assert terceira == {"valendo": False, "chave": "desligada"}
    assert await svc.numero("demo.fone") is None  # o envio volta ao número de hoje


@pytest.mark.asyncio
async def test_ligado_casa_o_produto_pelo_id_do_bling(db, user, erp, fila):
    with erp.connection() as banco:
        banco.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            ("demo.fone", json.dumps({"bling_product_id": "55", "stock_state": "known"})),
        )
    _ligar(erp)
    renomeado = await _produto(db, user, "codigo.antigo", stock=0, bling_id=55)
    await svc.rodada(db)
    assert (await _reler(db, renomeado)).stock == 5
    assert (await svc.numero("qualquer", 55)).disponivel == 5
    assert await svc.venda_do_anuncio(renomeado) == 5


@pytest.mark.asyncio
async def test_ligado_so_a_reserva_mudou_acerta_o_espelho_sem_mandar(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    p = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)
    await svc.rodada(db)
    fila.enqueue_job.reset_mock()
    p.reserved_stock = 4
    await db.commit()
    resumo = await svc.rodada(db)
    assert (resumo["mudaram"], resumo["espelho"]) == (0, 1)
    assert (await _reler(db, p)).reserved_stock == 0
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_teto_da_rodada_deixa_o_resto_para_a_seguinte(db, user, erp, fila, monkeypatch):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    monkeypatch.setattr(svc, "MAX_POR_RODADA", 1)
    with erp.connection() as banco:
        banco.execute("UPDATE balances SET physical='0' WHERE sku='demo.fone'")
    zerou = await _produto(db, user, "demo.fone", stock=4, loja=ml)  # Estoque 0
    subiu = await _produto(db, user, "demo.aparelho", stock=2, loja=ml)  # Estoque 8

    primeira = await svc.rodada(db)
    assert (primeira["enviados"], primeira["para_a_proxima"]) == (1, 1)
    assert [j.payload["stock"] for j in await _jobs(db, zerou)] == [0]  # o zerado vai primeiro
    assert not await _jobs(db, subiu)

    segunda = await svc.rodada(db)
    assert (segunda["enviados"], segunda["para_a_proxima"]) == (1, 0)
    assert [j.payload["stock"] for j in await _jobs(db, subiu)] == [8]


@pytest.mark.asyncio
async def test_erp_fora_do_ar_em_ligado_fica_o_ultimo_numero(
    db, user, erp, fila, monkeypatch, sino
):
    _ligar(erp)
    await svc.rodada(db)
    p = await _produto(db, user, "demo.fone", stock=9)

    def _fora(_request):
        raise httpx.ConnectError("erp fora")

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(_fora))
    assert await svc.rodada(db) == {"erp": "sem resposta"}
    assert (await _reler(db, p)).stock == 9
    # Em Ligado nunca volta ao Bling: o número guardado não vence (hoje vencia em 5 min).
    assert (await svc.numero("demo.fone")).disponivel == 5
    assert await redis.ttl(svc.POR_SKU) == -1
    assert await svc.estado() == svc.LIGADO
    assert sino.await_count == 1

    monkeypatch.setattr(
        svc, "_TRANSPORTE_ERP", httpx.MockTransport(lambda _r: httpx.Response(200, json={"x": 1}))
    )
    assert await svc.rodada(db) == {"erp": "sem resposta"}  # resposta que não dá para ler


@pytest.mark.asyncio
async def test_ler_saldos_traz_o_disponivel_por_codigo_e_nao_grava(db, user, erp, fila):
    _codigo(erp, "dg054.ci", 0, 1)
    _codigo(erp, "dg054.sp", 5)
    _ligar(erp)
    await svc.rodada(db)
    antes = await redis.get(svc.CONTAGEM)
    leitura = await svc.ler_saldos()
    assert leitura.completa and leitura.ligado
    # Regra nova (10/12): o Disponível do NÚMERO (−1 + 5), com tag, sem tag ou em maiúsculas.
    assert leitura.disponivel("dg054.ci") == 4 and leitura.disponivel("DG054.SP") == 4
    assert leitura.disponivel("dg054") == 4 and leitura.numero_de("DG054.CI") == "dg054"
    assert leitura.codigo("dg054.ci").disponivel == -1  # o do próprio código continua lá
    assert leitura.disponivel("nao.existe") is None
    assert leitura.no_armazem("dg054", ".sp").sku == "dg054.sp"
    assert [c.sku for c in leitura.do_numero("dg054")] == ["dg054.ci", "dg054.sp"]
    assert await redis.get(svc.CONTAGEM) == antes


def test_trava_da_leitura_pura():
    corpo = {
        "chave": "ligada",
        "efetivo": "ligada",
        "produtos": 99,
        "saldos": {
            f"c{n}": {"disponivel": 1, "venda": 1, "numero": f"c{n}", "ativo": True}
            for n in range(99)
        },
    }
    assert svc.montar_leitura(corpo, 100).completa  # queda de 1%: passa
    corpo["produtos"] = 98
    corpo["saldos"].pop("c0")
    assert svc.montar_leitura(corpo, 100).motivo == "menos produtos"
    assert svc.montar_leitura(None, 100, svc.LIGADO).motivo == "sem resposta"
    vazio = {"chave": "ligada", "efetivo": "ligada", "saldos": {}}
    assert svc.montar_leitura(vazio, 10).motivo == "nenhum produto"
    sem_tags = {"chave": "ligada", "efetivo": "ligada", "saldos": {}, "erro": "tags"}
    assert svc.montar_leitura(sem_tags, None).motivo == "erro tags"
    # ERP de antes da M-705 (sem "efetivo"): vale pelo "valendo".
    assert svc.montar_leitura({"chave": "desligada", "valendo": False, "saldos": {}}, None).completa


# --------------------------------------------------------------------------- quem ainda lê o Bling


def _aviso(sku, bling_id, stock) -> bytes:
    return json.dumps(
        {
            "evento": "produto.estoque.alterado",
            "dados": {"id": bling_id, "codigo": sku, "estoque": {"saldoVirtualTotal": stock}},
        }
    ).encode()


async def _mandar_aviso(client, corpo: bytes):
    segredo = get_settings().bling_webhook_secret or "x"
    assinatura = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return await client.post(
        "/api/webhooks/bling",
        content=corpo,
        headers={
            "X-Bling-Signature": assinatura,
            "X-Bling-Event": "produto.estoque.alterado",
            "X-Bling-Delivery": uuid.uuid4().hex,
            "Content-Type": "application/json",
        },
    )


@pytest.mark.asyncio
async def test_aviso_do_bling_usa_o_numero_do_erp_quando_a_chave_vale(db, client, user, fila):
    bling_id = uuid.uuid4().int % 10**9
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(db, user, sku, stock=3, bling_id=bling_id)
    await svc._guardar(svc.Saldos({sku: svc.Numero(3, 5, 2)}, {str(bling_id): svc.Numero(3, 5, 2)}))

    # O Bling diz 42; o ERP diz 3, igual ao espelho: nada vai às lojas e o espelho não vira 42.
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("ignored") == "stock_unchanged"
    lido = await _reler(db, p)
    assert (lido.stock, lido.reserved_stock) == (3, 2)
    fila.enqueue_job.assert_not_awaited()

    # O ERP passou a dizer 0: o aviso seguinte zera o espelho e manda, com o número do ERP.
    await svc._guardar(svc.Saldos({sku: svc.Numero(0, 5, 5)}, {}))
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("job_id")
    assert (await _reler(db, p)).stock == 0
    (job,) = await _jobs(db, p)
    assert (job.payload["stock"], job.payload["saldo"], job.payload["stock_bling"]) == (
        0,
        "erp",
        42,
    )


@pytest.mark.asyncio
async def test_aviso_do_bling_sem_a_chave_segue_o_bling(db, client, user, fila):
    bling_id = uuid.uuid4().int % 10**9
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(db, user, sku, stock=3, bling_id=bling_id)
    r = await _mandar_aviso(client, _aviso(sku, bling_id, 42))
    assert r.status_code == 200 and r.json().get("job_id")
    assert (await _reler(db, p)).stock == 42
    (job,) = await _jobs(db, p)
    assert job.payload["stock"] == 42 and "saldo" not in job.payload


class _Bling(BlingClient):
    """Bling falso: o produto está vivo e o saldo virtual de lá é `saldo`. Conta as consultas;
    `calado` = não responde (fora do ar, limite de chamadas)."""

    def __init__(self, saldo: int, *, calado: bool = False):
        super().__init__({"access_token": "t", "refresh_token": "r", "expires_at": 9999999999})
        self.saldo = saldo
        self.calado = calado
        self.consultas = 0

    async def get_product_stock_smart(self, bling_product_id, sku=None):  # noqa: ANN001
        self.consultas += 1
        if self.calado:
            raise httpx.ConnectError("bling fora do ar")
        return {"stock": self.saldo, "raw": {"id": bling_product_id, "situacao": "A"}}


class _Loja:
    def __init__(self) -> None:
        self.envios: list[int] = []
        self.forcados: list[bool] = []

    async def update_stock(self, link, qty, *, bling_store_id=None, force=False, **kw):
        self.envios.append(qty)
        self.forcados.append(force)
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


async def _cenario_do_envio(
    db, user, monkeypatch, *, bling, numero=None, situacao="A", loja_em=IntegrationPlatform.SHOPEE
):
    """Um produto com vínculo do Bling e um anúncio; `numero` = o que o ERP guardou (None = a
    chave não vale). Devolve (produto, loja falsa)."""
    loja = _Loja()
    monkeypatch.setattr(
        "app.services.sync_orchestrator.client_for",
        lambda platform, *a, **k: bling if platform == IntegrationPlatform.BLING else loja,
    )
    conta_loja = await _conta(db, user, loja_em)
    conta_bling = await _conta(db, user, IntegrationPlatform.BLING)
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    p = await _produto(
        db,
        user,
        sku,
        stock=10,
        bling_id=uuid.uuid4().int % 10**9,
        situacao=situacao,
        loja=conta_loja,
        bling=conta_bling,
    )
    if numero is not None:
        await svc._guardar(svc.Saldos({sku: numero}, {}))
    return p, loja


async def _job_do_aviso(db, user, produto, evento) -> BackgroundJob:
    from app.models import BackgroundJobStatus, BackgroundJobType

    job = BackgroundJob(
        type=BackgroundJobType.SYNC_PRODUCT,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        total=1,
        payload={"trigger": "webhook_bling", "event": evento, "product_id": str(produto.id)},
    )
    db.add(job)
    await db.commit()
    return job


async def _registro_do_bling(db, produto):
    """O último registro da leitura da origem (o vínculo do Bling) deste produto."""
    from app.models import SyncLog
    from app.models.enums import SyncLogAction

    return (
        (
            await db.execute(
                select(SyncLog)
                .where(
                    SyncLog.product_id == produto.id,
                    SyncLog.action == SyncLogAction.REFRESH_BLING,
                )
                .order_by(SyncLog.created_at.desc())
            )
        )
        .scalars()
        .first()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("chave_vale", "esperado", "consultas"), [(True, 3, 0), (False, 42, 1)])
async def test_envio_com_a_chave_manda_o_do_erp_sem_consultar_o_bling(
    db, user, monkeypatch, chave_vale, esperado, consultas
):
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2) if chave_vale else None
    )

    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])

    assert (await _reler(db, p)).stock == esperado
    assert loja.envios == [esperado]
    assert bling.consultas == consultas
    registro = await _registro_do_bling(db, p)
    assert registro.status == LinkSyncStatus.OK and registro.qty_after == esperado
    assert (registro.payload or {}).get("lido") == ("erp" if chave_vale else None)


@pytest.mark.asyncio
async def test_bling_fora_do_ar_nao_segura_o_envio_com_a_chave(db, user, monkeypatch):
    """O que parava o envio (Bling sem responder) não é nem tentado com a chave valendo; sem a
    chave continua como sempre: nada vai à loja com o saldo sem confirmar."""
    bling = _Bling(42, calado=True)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2)
    )
    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])
    assert loja.envios == [3] and bling.consultas == 0

    sem_chave = _Bling(42, calado=True)
    q, loja2 = await _cenario_do_envio(db, user, monkeypatch, bling=sem_chave)
    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([q])
    assert loja2.envios == [] and sem_chave.consultas == 1
    assert (await _reler(db, q)).stock == 10


@pytest.mark.asyncio
async def test_inativo_no_erp_zera_o_anuncio_sem_o_bling(db, user, monkeypatch):
    """Inativo no ERP: 0 nas lojas, e vale como zero confirmado na origem (o ML e a Magalu só
    aceitam zerar um anúncio com saldo quando a origem confirmou nesta passada)."""
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(
        db,
        user,
        monkeypatch,
        bling=bling,
        numero=svc.Numero(0, 5, 0, ativo=False),
        loja_em=IntegrationPlatform.ML,
    )

    await SyncOrchestrator(db, user_id=user.id, force_bling_refresh=True).run([p])

    assert loja.envios == [0] and loja.forcados == [True] and bling.consultas == 0
    relido = await _reler(db, p)
    assert relido.stock == 0 and relido.situacao == "A"  # o cadastro do DaVinci não é mexido
    assert (await _registro_do_bling(db, p)).payload["inativo_no_erp"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("evento", "consultas"),
    [
        ("product.updated", 1),  # o cadastro mudou no Bling: confere lá
        ("produto.alteracao", 1),
        ("virtual_stock.updated", 0),  # aviso de saldo: o número é o do ERP, sem consulta
        ("stock.created", 0),
    ],
)
async def test_so_o_aviso_de_cadastro_do_bling_ainda_consulta_o_bling(
    db, user, monkeypatch, evento, consultas
):
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2)
    )
    job = await _job_do_aviso(db, user, p, evento)

    await SyncOrchestrator(db, user_id=user.id, job=job, force=True, force_bling_refresh=True).run(
        [p]
    )

    assert bling.consultas == consultas
    assert loja.envios == [3]  # consultando ou não, o número é o do ERP
    assert (await _reler(db, p)).stock == 3


@pytest.mark.asyncio
async def test_aviso_de_cadastro_com_o_bling_calado_segue_pelo_erp(db, user, monkeypatch):
    bling = _Bling(42, calado=True)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2)
    )
    job = await _job_do_aviso(db, user, p, "product.updated")

    await SyncOrchestrator(db, user_id=user.id, job=job, force=True, force_bling_refresh=True).run(
        [p]
    )

    assert bling.consultas == 1 and loja.envios == [3]
    registro = await _registro_do_bling(db, p)
    assert registro.status == LinkSyncStatus.OK
    assert registro.payload["bling_calado"] is True and registro.payload["lido"] == "erp"


@pytest.mark.asyncio
async def test_excluido_no_davinci_segue_a_reconferencia_no_bling(db, user, monkeypatch):
    """O ERP não revive produto excluído: 'E' continua conferido no Bling, como sempre (e o
    Bling falso diz que ele voltou a ficar ativo)."""
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2), situacao="E"
    )

    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])

    assert bling.consultas == 1
    assert (await _reler(db, p)).situacao == "A" and loja.envios == [3]


@pytest.mark.asyncio
async def test_com_o_bling_apontado_para_o_erp_a_consulta_segue_pelo_cliente(db, user, monkeypatch):
    """Dia da troca: BLING_API_BASE aponta para a API compatível do ERP, então a consulta "ao
    Bling" já é ao ERP (com nome, custo e situação de lá) e não é pulada."""
    monkeypatch.setattr(get_settings(), "bling_api_base", "http://erp:8765/api/erp-local/bling/v3")
    bling = _Bling(42)
    p, loja = await _cenario_do_envio(
        db, user, monkeypatch, bling=bling, numero=svc.Numero(3, 5, 2)
    )

    await SyncOrchestrator(db, user_id=user.id, force=True, force_bling_refresh=True).run([p])

    assert bling.consultas == 1 and loja.envios == [3]


# --------------------------------------------------------------------------- Carrefour


async def _cenario_carrefour(db, user, monkeypatch, *, no_bling=14):
    sku = f"sl-{uuid.uuid4().hex[:6]}"
    bling_id = uuid.uuid4().int % 10**9
    conta_bling = await _conta(db, user, IntegrationPlatform.BLING)
    conta_loja = await _conta(db, user, IntegrationPlatform.CARREFOUR)
    p = await _produto(db, user, sku, stock=999, bling_id=bling_id, bling=conta_bling)
    alvo = ProductLink(
        user_id=user.id,
        product_id=p.id,
        integration_id=conta_loja.id,
        platform=IntegrationPlatform.CARREFOUR,
        external_id="123",
        external_sku=sku,
    )
    db.add(alvo)
    await db.commit()
    consultas: list[int] = []

    async def _produto_no_bling(self, ident):
        consultas.append(ident)
        return {
            "id": bling_id,
            "codigo": sku,
            "situacao": "A",
            "estoque": {"saldoVirtualTotal": no_bling},
        }

    async def _cliente(self, integration):
        return BlingClient({})

    monkeypatch.setattr(BlingClient, "get_product", _produto_no_bling)
    monkeypatch.setattr(SyncOrchestrator, "_client", _cliente)
    return p, alvo, sku, consultas


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chave_vale", "esperado", "consultas_ao_bling"), [(True, 3, 0), (False, 14, 1)]
)
async def test_carrefour_com_a_chave_usa_o_erp_sem_consultar_o_bling(
    db, user, monkeypatch, chave_vale, esperado, consultas_ao_bling
):
    from app.services.carrefour_stock_source import refresh_carrefour_stock_target

    p, alvo, sku, consultas = await _cenario_carrefour(db, user, monkeypatch)
    if chave_vale:
        await svc._guardar(svc.Saldos({sku: svc.Numero(3, 5, 2)}, {}))

    assert await refresh_carrefour_stock_target(alvo.id) == esperado
    assert (await _reler(db, p)).stock == esperado
    assert len(consultas) == consultas_ao_bling


@pytest.mark.asyncio
async def test_carrefour_inativo_no_erp_confirma_no_bling_e_manda_zero(db, user, monkeypatch):
    """Inativo no ERP não é dado por certo sem conferir: o Bling confirma o produto e o número
    que vai é o do ERP (0)."""
    from app.services.carrefour_stock_source import refresh_carrefour_stock_target

    p, alvo, sku, consultas = await _cenario_carrefour(db, user, monkeypatch)
    await svc._guardar(svc.Saldos({sku: svc.Numero(0, 5, 0, ativo=False)}, {}))

    assert await refresh_carrefour_stock_target(alvo.id) == 0
    assert len(consultas) == 1 and (await _reler(db, p)).stock == 0


# --------------------------------------------------------------------------- dia da troca


@pytest_asyncio.fixture
async def bling_no_erp(erp, monkeypatch):
    """O dia da troca: o cliente do Bling DE VERDADE com BLING_API_BASE apontado para a API
    compatível do ERP (o mesmo interruptor de produção), sem rede."""
    from app.erp_local.bling_compat import TOKEN_ENV
    from app.services.marketplaces import bling as modulo

    segredo = "token-de-teste-da-troca"  # noqa: S105 - sintético
    monkeypatch.setenv(TOKEN_ENV, segredo)
    s = get_settings()
    monkeypatch.setattr(s, "bling_api_base", f"{s.erp_interno_url}/api/erp-local/bling/v3")
    monkeypatch.setattr(s, "bling_api_token", segredo)
    app = svc._TRANSPORTE_ERP.app
    original = httpx.AsyncClient

    def pelo_erp(**kwargs):
        kwargs.setdefault("transport", httpx.ASGITransport(app=app))
        return original(**kwargs)

    async def sem_fila(*_a, **_k):
        return None

    monkeypatch.setattr(modulo.httpx, "AsyncClient", pelo_erp)
    monkeypatch.setattr(modulo, "_acquire_bling_rate_slot", sem_fila)
    # Login vencido do Bling não importa mais: o ERP usa o token fixo.
    return BlingClient({"access_token": "velho", "expires_at": 1})


def _inativar_no_erp(base, sku):
    from app.erp_local import product_details

    with base.connection() as db:
        atual = product_details.details(db, sku)
        dados = {k: v for k, v in atual.items() if k != "version"}
        product_details.store(
            base, db, "teste-inativar", sku, atual, {**dados, "status": "inactive"}
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("chave_vale", [False, True])
async def test_no_dia_da_troca_o_envio_le_tudo_do_erp_e_nada_do_bling(
    db, user, erp, bling_no_erp, monkeypatch, chave_vale
):
    """Com BLING_API_BASE no ERP o envio às lojas inteiro (consulta do produto, número, situação)
    sai do ERP pela API compatível, com a chave do saldo valendo ou não. demo.aparelho: 8."""
    from decimal import Decimal

    loja = _Loja()
    monkeypatch.setattr(
        "app.services.sync_orchestrator.client_for",
        lambda platform, *a, **k: bling_no_erp if platform == IntegrationPlatform.BLING else loja,
    )
    achado = await bling_no_erp.find_active_product_by_sku("demo.aparelho", estrito=True)
    conta_loja = await _conta(db, user, IntegrationPlatform.ML)
    conta_bling = await _conta(db, user, IntegrationPlatform.BLING)
    p = await _produto(
        db,
        user,
        "demo.aparelho",
        stock=99,
        bling_id=int(achado["id"]),
        loja=conta_loja,
        bling=conta_bling,
    )
    p.price = Decimal("199.90")
    await db.commit()
    if chave_vale:
        _ligar(erp)
        assert (await svc.rodada(db))["valendo"] is True

    async def enviar():
        await SyncOrchestrator(db, user_id=user.id, force_bling_refresh=True).run([p])
        return await _reler(db, p)

    relido = await enviar()
    assert loja.envios == [8] and relido.stock == 8 and relido.situacao == "A"
    assert relido.name == achado["name"]  # o nome é o do cadastro do ERP
    assert (await _registro_do_bling(db, p)).payload.get("lido") is None  # leu pelo cliente

    # Chega um pedido: o Reservado do ERP sobe e o número cai.
    _reservar(erp, "demo.aparelho", 2)
    if chave_vale:
        await svc.rodada(db)
    relido = await enviar()
    assert loja.envios[-1] == 6 and relido.stock == 6

    # Inativado no ERP: 0 nas lojas, e o ML aceita o zero (origem confirmada nesta passada).
    _inativar_no_erp(erp, "demo.aparelho")
    if chave_vale:
        await svc.rodada(db)
    relido = await enviar()
    assert loja.envios[-1] == 0 and loja.forcados[-1] is True and relido.stock == 0
    # O ERP não tem preço no produto (responde 0.0): o espelho guarda o último preço.
    assert relido.price == Decimal("199.90")


def _saldo_no_erp(base, sku="demo.aparelho"):
    with base.connection() as db:
        linha = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot='geral'", (sku,)
        ).fetchone()
    return int(float(linha["physical"])), int(float(linha["reserved"]))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("direta", "caminho", "trocas"),
    [(True, "direto", [6]), (False, "dois passos", [9, 6])],
)
async def test_no_dia_da_troca_a_margem_aprovada_volta_a_reservar(
    erp, bling_no_erp, monkeypatch, direta, caminho, trocas
):
    """A espera da margem com o ERP no lugar do Bling, pela função DE VERDADE que libera o pedido
    (liberacao_em_aberto: Robô da Margem, Aprovar da aba e do celular, troca do Atendimento).
    Segurado em Aguardando Cancelamento a reserva fica; aprovado, direto ou por Atendido → Em
    aberto, o pedido termina reservado, sem saída no Físico, e ainda pode ser cancelado."""
    from app.services import liberacao_em_aberto as lib

    monkeypatch.setattr(get_settings(), "pedido_liberacao_direta", direta)
    criado = erp.command(
        str(uuid.uuid4()),
        "order.import",
        {
            "channel": "local",
            "store": "demo",
            "external_id": "LOJA-MARGEM",
            "depot": "geral",
            "items": [{"sku": "demo.aparelho", "quantity": "2", "unit_price": "10.00"}],
        },
    )
    antes = _saldo_no_erp(erp)
    assert antes == (8, 2)
    pedido = (await bling_no_erp.list_pedidos_vendas(numeros_lojas=["LOJA-MARGEM"]))[0]["id"]

    # A margem segura o pedido: é um rótulo, a reserva continua.
    assert await bling_no_erp.update_order_situacao(pedido, lib.SITUACAO_AGUARDANDO_CANCELAMENTO)
    assert _saldo_no_erp(erp) == antes

    andamento = lib.Andamento()
    feito = await lib.liberar_para_em_aberto(
        bling_no_erp, pedido, pedido="LOJA-MARGEM", origem="teste", andamento=andamento
    )

    assert feito.ok and feito.caminho == caminho and feito.resultado == lib.RESULTADO_LIBERADO
    assert andamento.feitos == trocas
    assert (await bling_no_erp.get_order(pedido))["situacao"]["id"] == 6
    assert _saldo_no_erp(erp) == antes  # reservado de novo, nada saiu do Físico
    situacao = next(o for o in erp.snapshot()["orders"] if o["id"] == criado["id"])["status"]
    assert situacao == "reserved"

    # Reprovado depois: o cancelamento é aceito e solta a reserva.
    assert await bling_no_erp.update_order_situacao(pedido, 12)
    assert _saldo_no_erp(erp) == (8, 0)


# --------------------------------------------------------------------------- vínculo novo
# 11/12/2026 (Marco: "fazer o anúncio receber saldo"): o vínculo criado agora (Vincular, Atualizar
# por conta, a varredura das 10h) recebe o número do produto na rodada seguinte, sem esperar o
# número mudar nem a sincronização das 03:00.


async def _vinculo(db, user, produto, conta, *, stock, dias=0, **campos) -> ProductLink:
    from datetime import UTC, datetime, timedelta

    link = ProductLink(
        user_id=user.id,
        product_id=produto.id,
        integration_id=conta.id,
        platform=conta.platform,
        external_id=str(uuid.uuid4().int % 10**9),
        external_sku=produto.sku,
        stock=stock,
        last_sync_status=LinkSyncStatus.OK,
        **campos,
    )
    if dias:
        link.created_at = datetime.now(UTC) - timedelta(days=dias)
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


@pytest.mark.asyncio
async def test_ligado_vinculo_novo_recebe_o_numero_sem_esperar_mudar(db, user, erp, fila):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    shopee = await _conta(db, user, IntegrationPlatform.SHOPEE)
    bling = await _conta(db, user, IntegrationPlatform.BLING)
    _ligar(erp)
    # Loja 8, Estoque 8: a primeira rodada só marca (nada a mandar).
    produto = await _produto(db, user, "demo.aparelho", stock=8, loja=ml, bling=bling)
    primeira = await svc.rodada(db)
    assert (primeira["enviados"], primeira["novos"]) == (0, 0)
    fila.enqueue_job.assert_not_awaited()

    # O vendedor criou o anúncio na Shopee (lá mostra 3) e o Vincular achou: vínculo novo.
    novo = await _vinculo(db, user, produto, shopee, stock=3)
    antigo = await _vinculo(db, user, produto, shopee, stock=1, dias=2)  # não é mais "novo"
    certo = await _vinculo(db, user, produto, shopee, stock=8)  # a loja já mostra o número
    virtual = await _vinculo(  # estoque virtual 2: receberia 2 e já mostra 2
        db, user, produto, shopee, stock=2, estoque_virtual_ligado=True, estoque_virtual=2
    )
    segunda = await svc.rodada(db)
    assert (segunda["mudaram"], segunda["enviados"], segunda["novos"]) == (0, 0, 1)
    (job,) = await _jobs(db, produto)
    assert job.payload["trigger"] == "vinculo_novo"
    assert (job.payload["anterior"], job.payload["stock"]) == (None, 8)
    do_bling = (
        await db.execute(
            select(ProductLink.id).where(
                ProductLink.product_id == produto.id,
                ProductLink.platform == IntegrationPlatform.BLING,
            )
        )
    ).scalar_one()
    # Só o vínculo novo e o do Bling do produto (como o vínculo manual): os outros não entram.
    assert set(job.payload["link_ids"]) == {str(novo.id), str(do_bling)}
    assert not {str(antigo.id), str(certo.id), str(virtual.id)} & set(job.payload["link_ids"])

    # Uma vez só: a rodada seguinte não pede de novo (o envio na fila ainda nem gravou).
    fila.enqueue_job.reset_mock()
    terceira = await svc.rodada(db)
    assert terceira["novos"] == 0
    fila.enqueue_job.assert_not_awaited()
    assert len(await _jobs(db, produto)) == 1


@pytest.mark.asyncio
async def test_ligado_vinculo_novo_de_produto_que_mudou_vai_no_envio_do_produto(
    db, user, erp, fila
):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    shopee = await _conta(db, user, IntegrationPlatform.SHOPEE)
    _ligar(erp)
    produto = await _produto(db, user, "demo.fone", stock=2, loja=ml)  # loja 2, Estoque 5
    novo = await _vinculo(db, user, produto, shopee, stock=0)
    resumo = await svc.rodada(db)
    # O número do produto mudou: um envio só, com todos os anúncios (o novo dentro).
    assert (resumo["enviados"], resumo["novos"]) == (1, 0)
    (job,) = await _jobs(db, produto)
    assert job.payload["trigger"] == "estoque_venda" and str(novo.id) in job.payload["link_ids"]
    fila.enqueue_job.reset_mock()
    assert (await svc.rodada(db))["novos"] == 0  # e não é pedido de novo
    fila.enqueue_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_ligado_vinculo_novo_sem_registro_no_estoque_ou_fatal_nao_envia(
    db, user, erp, fila, monkeypatch
):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    shopee = await _conta(db, user, IntegrationPlatform.SHOPEE)
    _ligar(erp)
    fora = await _produto(db, user, "nao.existe.no.erp", stock=7, loja=ml)
    produto = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)
    await svc.rodada(db)
    await _vinculo(db, user, fora, shopee, stock=1)  # o Estoque não conhece o número
    fatal = await _vinculo(db, user, produto, shopee, stock=1)
    fatal.last_sync_status = LinkSyncStatus.FATAL
    await db.commit()
    assert (await svc.rodada(db))["novos"] == 0
    fila.enqueue_job.assert_not_awaited()

    # O teto da rodada: o que não coube fica para a seguinte, sem marca.
    monkeypatch.setattr(svc, "NOVO_POR_RODADA", 1)
    outro = await _produto(db, user, "demo.fone", stock=5, loja=ml)
    await svc.rodada(db)
    await _vinculo(db, user, produto, shopee, stock=1)
    await _vinculo(db, user, outro, shopee, stock=1)
    fila.enqueue_job.reset_mock()
    assert (await svc.rodada(db))["novos"] == 1
    assert (await svc.rodada(db))["novos"] == 1
    assert (await svc.rodada(db))["novos"] == 0
    assert fila.enqueue_job.await_count == 2


# --------------------------------------------------------------------------- perda de envios (11/12)


def _fila_que_confere_o_banco(fila, *, falhar: set[str] = frozenset()):
    """A fila falsa confere, numa sessão À PARTE (como o worker_sync), que o job já está no banco
    na hora em que entra na fila. `falhar` = produtos cujo envio não entra na fila (exceção)."""
    from app.db import session_scope

    vistos: list[tuple[str, bool]] = []

    async def entrar(nome, job_id, user_id, product_id, link_ids):
        async with session_scope() as outra:
            existe = await outra.get(BackgroundJob, uuid.UUID(job_id)) is not None
        vistos.append((product_id, existe))
        if product_id in falhar:
            raise ConnectionError("redis fora")
        return type("J", (), {"job_id": f"arq-{product_id[:4]}"})

    fila.enqueue_job = AsyncMock(side_effect=entrar)
    return vistos


@pytest.mark.asyncio
async def test_o_envio_so_entra_na_fila_depois_de_gravado(db, user, erp, fila):
    """11/12: o job ia para a fila do arq antes do commit e o worker_sync às vezes o pegava antes
    de ele existir (sync_product_run_missing): 115 de 1435 envios perdidos. Agora o worker sempre
    acha o job no banco."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    fone = await _produto(db, user, "demo.fone", stock=2, loja=ml)  # loja 2, Estoque 5
    aparelho = await _produto(db, user, "demo.aparelho", stock=1, loja=ml)  # loja 1, Estoque 8
    vistos = _fila_que_confere_o_banco(fila)

    resumo = await svc.rodada(db)

    assert resumo["enviados"] == 2 and resumo["fora_da_fila"] == 0
    assert sorted(vistos) == sorted([(str(fone.id), True), (str(aparelho.id), True)])
    (job,) = await _jobs(db, fone)
    assert job.arq_job_id == f"arq-{str(fone.id)[:4]}" and job.status.value == "pending"
    enviado = await redis.hgetall(svc.ENVIADO)
    assert enviado == {str(fone.id): "5", str(aparelho.id): "8"}


@pytest.mark.asyncio
async def test_envio_que_nao_entrou_na_fila_nao_e_marcado_e_vai_de_novo(db, user, erp, fila, sino):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    fone = await _produto(db, user, "demo.fone", stock=2, loja=ml)
    aparelho = await _produto(db, user, "demo.aparelho", stock=1, loja=ml)
    vistos = _fila_que_confere_o_banco(fila, falhar={str(fone.id)})

    resumo = await svc.rodada(db)

    assert resumo["fora_da_fila"] == 1
    assert all(existe for _p, existe in vistos)
    # O que entrou é marcado; o que não entrou não (vai de novo).
    assert await redis.hgetall(svc.ENVIADO) == {str(aparelho.id): "8"}
    (perdido,) = await _jobs(db, fone)
    assert perdido.status.value == "failed" and perdido.error == svc.ERRO_FILA
    assert perdido.arq_job_id is None
    (aviso,) = sino.await_args_list
    assert aviso.args[0] == (
        "Estoque de venda: 1 de 2 envios às lojas não entraram na fila. "
        "Eles vão de novo na próxima rodada."
    )
    assert aviso.kwargs["dedupe_key"].startswith("estoque_venda_envios_perdidos:")

    # A fila voltou: a rodada seguinte manda o que se perdeu, e só ele.
    vistos = _fila_que_confere_o_banco(fila)
    segunda = await svc.rodada(db)
    assert (segunda["enviados"], segunda["fora_da_fila"]) == (1, 0)
    assert vistos == [(str(fone.id), True)]
    assert (await redis.hgetall(svc.ENVIADO))[str(fone.id)] == "5"
    jobs = await _jobs(db, fone)
    assert sorted(j.status.value for j in jobs) == ["failed", "pending"]


@pytest.mark.asyncio
async def test_sem_a_fila_nenhum_envio_e_marcado(db, user, erp, fila, sino, monkeypatch):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    fone = await _produto(db, user, "demo.fone", stock=2, loja=ml)
    monkeypatch.setattr(
        "app.worker_pool.get_arq_sync_pool", AsyncMock(side_effect=ConnectionError("fora"))
    )
    resumo = await svc.rodada(db)
    assert resumo["fora_da_fila"] == 1
    assert await redis.hgetall(svc.ENVIADO) == {}
    (job,) = await _jobs(db, fone)
    assert job.status.value == "failed"
    assert sino.await_count == 1


@pytest.mark.asyncio
async def test_reenvio_ao_sair_de_ligado_so_sai_da_fila_quando_entrou(
    db, user, erp, fila, sino
):
    """O mesmo padrão no `_reenviar` (saindo de Ligado): o job entra depois do commit e o produto
    cujo envio não entrou fica no REENVIO para a rodada seguinte."""
    ml = await _conta(db, user, IntegrationPlatform.ML)
    _ligar(erp)
    fone = await _produto(db, user, "demo.fone", stock=2, loja=ml)
    aparelho = await _produto(db, user, "demo.aparelho", stock=1, loja=ml)
    await svc.rodada(db)

    saldo_lojas.desligar(erp, "teste")
    vistos = _fila_que_confere_o_banco(fila, falhar={str(fone.id)})
    primeira = await svc.rodada(db)
    assert primeira["reenviados"] == 1
    assert all(existe for _p, existe in vistos) and len(vistos) == 2
    assert await redis.zrange(svc.REENVIO, 0, -1) == [str(fone.id)]

    vistos = _fila_que_confere_o_banco(fila)
    segunda = await svc.rodada(db)
    assert segunda["reenviados"] == 1 and vistos == [(str(fone.id), True)]
    assert await redis.zrange(svc.REENVIO, 0, -1) == []
    gatilhos = sorted(j.payload["trigger"] for j in await _jobs(db, aparelho))
    assert gatilhos == ["estoque_venda", "estoque_venda_desligado"]


@pytest.mark.asyncio
async def test_vinculo_novo_que_nao_entrou_na_fila_e_pedido_de_novo(db, user, erp, fila, sino):
    ml = await _conta(db, user, IntegrationPlatform.ML)
    shopee = await _conta(db, user, IntegrationPlatform.SHOPEE)
    _ligar(erp)
    produto = await _produto(db, user, "demo.aparelho", stock=8, loja=ml)
    await svc.rodada(db)  # loja 8, Estoque 8: só marca
    novo = await _vinculo(db, user, produto, shopee, stock=3)

    _fila_que_confere_o_banco(fila, falhar={str(produto.id)})
    assert (await svc.rodada(db))["fora_da_fila"] == 1
    assert str(novo.id) not in set(await redis.zrange(svc.NOVO, 0, -1))

    vistos = _fila_que_confere_o_banco(fila)
    segunda = await svc.rodada(db)
    assert segunda["novos"] == 1 and vistos == [(str(produto.id), True)]
    assert str(novo.id) in set(await redis.zrange(svc.NOVO, 0, -1))
