"""Estoque para os sites Charlots e Uranyx — o que a porta deixa passar e o que não.

Mesma ordem dos testes do portal das agências: primeiro o que trava a
porta (**sem configuração, fechada**), depois o recorte de cada site — o
token diz o site, o site diz os SKUs, e nada do request alarga isso —, e por
fim a lista branca da resposta.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

import pytest
import structlog
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.enums import IntegrationPlatform, LinkSyncStatus, SyncLogAction
from app.models.product import Product
from app.models.sync_log import SyncLog
from app.routers import sites_estoque as rota
from app.services import estoque_movimentacao, pedidos_estoque_catalogo, saldo_lojas_erp
from app.services.rate_limit import RateLimitError

URL = "/api/sites/estoque"
TOK_CH = "tok-site-charlots-0123456789"
TOK_UR = "tok-site-uranyx-9876543210"
TOK_SEM_RECORTE = "tok-site-poofy-5555555555"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


CH = _auth(TOK_CH)
UR = _auth(TOK_UR)


@pytest.fixture(autouse=True)
def _tokens(monkeypatch):
    monkeypatch.setattr(
        get_settings(),
        "sites_estoque_tokens",
        f"{TOK_CH}:charlots, {TOK_UR}:uranyx,{TOK_SEM_RECORTE}:poofy",
    )


@pytest.fixture(autouse=True)
def chamadas_do_limite(monkeypatch) -> list[str]:
    """Sem Redis nos testes: o limite vira um contador das chaves pedidas."""
    chaves: list[str] = []

    async def _ok(*, key: str, limit: int, window_seconds: int) -> int:
        chaves.append(key)
        return limit

    monkeypatch.setattr(rota, "sliding_window_check", _ok)
    return chaves


@pytest.fixture(autouse=True)
def erp_sem_resposta(monkeypatch) -> list[list[str]]:
    """Por padrão o ERP não responde (a leitura vem incompleta): a lista de sempre, só a cópia.
    Devolve as perguntas ao cadastro do ERP — sem leitura completa, nenhuma."""
    perguntas: list[list[str]] = []

    async def _sem_resposta() -> saldo_lojas_erp.Leitura:
        return saldo_lojas_erp.Leitura(
            estado=saldo_lojas_erp.LIGADO, chave=saldo_lojas_erp.LIGADO, motivo="sem resposta"
        )

    async def _cadastro(skus) -> dict[str, dict]:
        perguntas.append(sorted(skus))
        raise estoque_movimentacao.ErpForaError

    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _sem_resposta)
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", _cadastro)
    return perguntas


async def _dono(make_user) -> UUID:
    return (await make_user()).id


async def _produto(
    db: AsyncSession,
    user_id: UUID,
    sku: str,
    *,
    stock: int = 5,
    situacao: str | None = "A",
    formato: str | None = "S",
    name: str | None = None,
) -> Product:
    p = Product(
        user_id=user_id,
        sku=sku,
        name=name or f"Produto {sku}",
        stock=stock,
        situacao=situacao,
        formato=formato,
        price=199,
        cost_price=87,
    )
    db.add(p)
    await db.commit()
    return p


async def _catalogo(db: AsyncSession, user_id: UUID) -> None:
    """Um pouco de cada família — o que cada site pode e não pode ver."""
    for sku, formato in (
        ("b009.24", "S"),  # mala avulsa
        ("b049", "E"),  # kit completo
        ("b005.20+a075+bp003", "S"),  # mala com acessório: kit pelo `+`
        ("bp001", "S"),  # mochila
        ("a003.pi", "S"),  # acessório: dos dois sites
        ("dg053.ci", "S"),  # celular
        ("dg053.pi+a003.pi", "E"),  # kit de celular
        ("uaf001m1.110", "S"),  # eletro
        ("z005.20.mala", "S"),  # salvado de devolução: de ninguém
        ("zb009.24", "S"),
        ("i15.128", "S"),  # Apple: revenda, de ninguém
        ("bx01", "S"),  # `b` sem dígito: não é mala
        ("a100", "S"),  # não é a0NN
    ):
        await _produto(db, user_id, sku, formato=formato)


def _skus(r) -> list[str]:
    return [i["sku"] for i in r.json()["itens"]]


# ─────────────── fecha por padrão ───────────────


async def test_sem_configuracao_a_rota_fica_fechada(client: AsyncClient, monkeypatch):
    """Segredo vazio = 401, NUNCA aberto."""
    monkeypatch.setattr(get_settings(), "sites_estoque_tokens", "")
    r = await client.get(URL, headers=CH)
    assert r.status_code == 401
    assert r.json()["detail"] == {"code": "sites_nao_autorizado"}


async def test_so_espacos_e_virgulas_tambem_fecha(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "sites_estoque_tokens", " , :charlots, tok: ,")
    assert (await client.get(URL, headers=_auth("tok"))).status_code == 401


async def test_sem_header_401(client: AsyncClient):
    r = await client.get(URL)
    assert r.status_code == 401
    assert r.json()["detail"] == {"code": "sites_nao_autorizado"}


@pytest.mark.parametrize(
    "valor",
    [
        TOK_CH,  # sem esquema
        f"Basic {TOK_CH}",
        f"Token {TOK_CH}",
        "Bearer",
        "Bearer ",
        f"Bearer{TOK_CH}",
    ],
)
async def test_esquema_errado_401(client: AsyncClient, valor: str):
    r = await client.get(URL, headers={"Authorization": valor})
    assert r.status_code == 401


async def test_token_errado_401(client: AsyncClient):
    assert (await client.get(URL, headers=_auth("chute"))).status_code == 401
    # Prefixo de um token de verdade também não passa.
    assert (await client.get(URL, headers=_auth(TOK_CH[:-1]))).status_code == 401


async def test_token_com_acento_da_401_e_nao_500(client: AsyncClient):
    """`compare_digest` com str fora do ASCII levanta TypeError. Aqui é em bytes."""
    r = await client.get(URL, headers={"Authorization": "Bearer tok-ção".encode()})
    assert r.status_code == 401


async def test_site_sem_recorte_401(client: AsyncClient, db: AsyncSession, make_user):
    """Token válido de um site que não está em ESCOPOS = porta sem parede."""
    await _catalogo(db, await _dono(make_user))
    r = await client.get(URL, headers=_auth(TOK_SEM_RECORTE))
    assert r.status_code == 401
    assert r.json()["detail"] == {"code": "sites_nao_autorizado"}


async def test_nao_autorizado_nem_chega_no_limite(
    client: AsyncClient, chamadas_do_limite: list[str]
):
    """Quem sonda sem token não gasta a cota do site verdadeiro."""
    await client.get(URL)
    await client.get(URL, headers=_auth("chute"))
    assert chamadas_do_limite == []


async def test_esquema_bearer_em_minusculas_passa(client: AsyncClient):
    """RFC 7235: o esquema não diferencia maiúsculas."""
    r = await client.get(URL, headers={"Authorization": f"bearer {TOK_CH}"})
    assert r.status_code == 200


# ─────────────── cada site vê o seu recorte ───────────────


async def test_charlots_ve_so_malas_mochilas_e_acessorios(
    client: AsyncClient, db: AsyncSession, make_user
):
    await _catalogo(db, await _dono(make_user))
    r = await client.get(URL, headers=CH)
    assert r.status_code == 200, r.text
    assert r.json()["site"] == "charlots"
    assert _skus(r) == ["a003.pi", "b005.20+a075+bp003", "b009.24", "b049", "bp001"]
    for sku in _skus(r):
        assert not sku.lower().startswith(("dg", "u", "z", "i"))


async def test_uranyx_ve_so_celular_eletro_e_acessorios(
    client: AsyncClient, db: AsyncSession, make_user
):
    await _catalogo(db, await _dono(make_user))
    r = await client.get(URL, headers=UR)
    assert r.status_code == 200, r.text
    assert r.json()["site"] == "uranyx"
    assert _skus(r) == ["a003.pi", "dg053.ci", "dg053.pi+a003.pi", "uaf001m1.110"]
    for sku in _skus(r):
        assert not sku.lower().startswith(("b", "z", "i"))


async def test_sku_maiusculo_casa_o_recorte(client: AsyncClient, db: AsyncSession, make_user):
    dono = await _dono(make_user)
    await _produto(db, dono, "B010.20")
    await _produto(db, dono, "DG088.CI")
    assert _skus(await client.get(URL, headers=CH)) == ["B010.20"]
    assert _skus(await client.get(URL, headers=UR)) == ["DG088.CI"]


@pytest.mark.parametrize("situacao", ["E", "I", None])
async def test_excluido_inativo_ou_desconhecido_nao_sai(
    client: AsyncClient, db: AsyncSession, make_user, situacao
):
    """Excluído no Bling ainda carrega estoque velho (não recebe mais webhook)."""
    dono = await _dono(make_user)
    await _produto(db, dono, "b035.28", situacao=situacao, stock=40)
    await _produto(db, dono, "b035.20", stock=3)
    r = await client.get(URL, headers=CH)
    assert _skus(r) == ["b035.20"]
    assert r.json()["total"] == 1


async def test_mesmo_sku_em_dois_donos_sai_uma_vez(
    client: AsyncClient, db: AsyncSession, make_user
):
    """Sem filtro de user_id (kits dg0xx são de um admin); o dedupe é por lower(sku)."""
    a, b = await _dono(make_user), await _dono(make_user)
    await _produto(db, a, "dg061.pi+a003.pi", formato="E", stock=7)
    await _produto(db, b, "DG061.PI+A003.PI", formato="E", stock=7)
    await _produto(db, b, "dg062.ci", stock=2)
    r = await client.get(URL, headers=UR)
    assert [s.lower() for s in _skus(r)] == ["dg061.pi+a003.pi", "dg062.ci"]
    assert r.json()["total"] == 2


async def test_ordenado_por_sku_sem_diferenciar_maiusculas(
    client: AsyncClient, db: AsyncSession, make_user
):
    dono = await _dono(make_user)
    for sku in ("b020.24", "B009.24", "b001.10", "A006"):
        await _produto(db, dono, sku)
    assert _skus(await client.get(URL, headers=CH)) == ["A006", "b001.10", "B009.24", "b020.24"]


# ─────────────── os números ───────────────


async def test_estoque_negativo_vira_zero(client: AsyncClient, db: AsyncSession, make_user):
    """O webhook grava o valor cru; o Bling às vezes manda -1."""
    dono = await _dono(make_user)
    await _produto(db, dono, "b020.24", stock=-1)
    await _produto(db, dono, "b049", stock=11, formato="E")
    itens = {i["sku"]: i for i in (await client.get(URL, headers=CH)).json()["itens"]}
    assert itens["b020.24"]["estoque"] == 0
    assert itens["b049"]["estoque"] == 11


async def test_marca_de_kit(client: AsyncClient, db: AsyncSession, make_user):
    dono = await _dono(make_user)
    await _produto(db, dono, "b049", formato="E")
    await _produto(db, dono, "b005.20+a075", formato="S")
    await _produto(db, dono, "b005.20", formato="S")
    await _produto(db, dono, "b006.20", formato=None)
    kit = {i["sku"]: i["kit"] for i in (await client.get(URL, headers=CH)).json()["itens"]}
    assert kit == {"b005.20": False, "b005.20+a075": True, "b006.20": False, "b049": True}
    assert all(type(v) is bool for v in kit.values())


async def test_ultima_releitura_do_bling(client: AsyncClient, db: AsyncSession, make_user):
    dono = await _dono(make_user)
    agora = datetime.now(UTC).replace(microsecond=0)
    recente = agora - timedelta(hours=2)

    def _log(
        quando,
        *,
        status=LinkSyncStatus.OK,
        action=SyncLogAction.REFRESH_BLING,
        platform=IntegrationPlatform.BLING,
    ):
        db.add(
            SyncLog(
                user_id=dono, created_at=quando, platform=platform, action=action, status=status
            )
        )

    _log(recente)
    _log(agora - timedelta(hours=60))  # fora da janela de 48 h
    _log(agora - timedelta(minutes=5), status=LinkSyncStatus.FATAL)  # falhou: não conta
    _log(agora - timedelta(minutes=4), action=SyncLogAction.UPDATE_STOCK)  # outra ação
    _log(agora - timedelta(minutes=3), platform=IntegrationPlatform.ML)  # outro canal
    await db.commit()

    corpo = (await client.get(URL, headers=CH)).json()
    assert datetime.fromisoformat(corpo["ultima_releitura_bling_em"]) == recente
    assert corpo["ultima_releitura_bling_em"].endswith("+00:00")
    gerado = datetime.fromisoformat(corpo["gerado_em"])
    assert gerado.utcoffset() == timedelta(0)
    assert abs((gerado - datetime.now(UTC)).total_seconds()) < 60


async def test_sem_releitura_recente_e_null(client: AsyncClient, db: AsyncSession, make_user):
    dono = await _dono(make_user)
    db.add(
        SyncLog(
            user_id=dono,
            created_at=datetime.now(UTC) - timedelta(hours=49),
            platform=IntegrationPlatform.BLING,
            action=SyncLogAction.REFRESH_BLING,
            status=LinkSyncStatus.OK,
        )
    )
    await db.commit()
    assert (await client.get(URL, headers=CH)).json()["ultima_releitura_bling_em"] is None


# ─────────────── o filtro `sku` ───────────────


async def test_filtro_sku_exato_sem_diferenciar_maiusculas(
    client: AsyncClient, db: AsyncSession, make_user
):
    await _catalogo(db, await _dono(make_user))
    r = await client.get(URL, headers=CH, params=[("sku", "B049"), ("sku", "b009.24")])
    assert r.status_code == 200
    assert _skus(r) == ["b009.24", "b049"]
    assert r.json()["total"] == 2
    # Exato: prefixo não traz a família inteira.
    assert _skus(await client.get(URL, headers=CH, params={"sku": "b00"})) == []


async def test_filtro_sku_nunca_sai_do_recorte(client: AsyncClient, db: AsyncSession, make_user):
    """Pedir um celular com o token da Charlots devolve nada — não 'o celular'."""
    await _catalogo(db, await _dono(make_user))
    r = await client.get(
        URL,
        headers=CH,
        params=[
            ("sku", "dg053.ci"),
            ("sku", "uaf001m1.110"),
            ("sku", "z005.20.mala"),
            ("sku", "i15.128"),
        ],
    )
    assert r.status_code == 200
    assert r.json()["itens"] == [] and r.json()["total"] == 0
    r = await client.get(URL, headers=UR, params=[("sku", "b049"), ("sku", "a003.pi")])
    assert _skus(r) == ["a003.pi"]


@pytest.mark.parametrize(
    "ruim",
    [
        "",
        " ",
        "b049 ",
        "b0 49",
        "b049\n",
        "-b049",
        ".b049",
        "b049;drop",
        "b%",
        "b_*",
        "b049/1",
        "ção",
        "a" * 101,
    ],
)
async def test_sku_invalido_422(client: AsyncClient, ruim: str):
    r = await client.get(URL, headers=CH, params=[("sku", "b049"), ("sku", ruim)])
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "sites_sku_invalido"


async def test_sku_no_limite_passa_e_acima_422(client: AsyncClient):
    no_limite = [("sku", f"b{i:03d}.20") for i in range(rota.MAX_SKUS_POR_CONSULTA)]
    assert (await client.get(URL, headers=CH, params=no_limite)).status_code == 200
    demais = [*no_limite, ("sku", "b999.20")]
    r = await client.get(URL, headers=CH, params=demais)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "sites_skus_demais"


async def test_sku_valido_com_mais_e_underscore(client: AsyncClient, db: AsyncSession, make_user):
    dono = await _dono(make_user)
    await _produto(db, dono, "b005.20+a075+bp003+a076")
    await _produto(db, dono, "b005_teste-1")
    r = await client.get(
        URL,
        headers=CH,
        params=[("sku", "B005.20+A075+BP003+A076"), ("sku", "b005_teste-1")],
    )
    assert r.status_code == 200
    assert _skus(r) == ["b005.20+a075+bp003+a076", "b005_teste-1"]


# ─────────────── limite por minuto ───────────────


async def test_limite_por_site(client: AsyncClient, chamadas_do_limite: list[str]):
    await client.get(URL, headers=CH)
    await client.get(URL, headers=UR)
    assert chamadas_do_limite == ["sites_estoque:rl:charlots", "sites_estoque:rl:uranyx"]


async def test_limite_estourado_429(client: AsyncClient, monkeypatch):
    async def _estourou(**kw):
        assert kw["limit"] == 30 and kw["window_seconds"] == 60
        raise RateLimitError(retry_after=42)

    monkeypatch.setattr(rota, "sliding_window_check", _estourou)
    r = await client.get(URL, headers=CH)
    assert r.status_code == 429
    assert r.json()["detail"] == {"code": "sites_limite"}
    assert r.headers["Retry-After"] == "42"


async def test_redis_fora_do_ar_nao_vira_500(
    client: AsyncClient, db: AsyncSession, make_user, monkeypatch
):
    """O limite falha aberto: o site continua recebendo o estoque."""
    await _produto(db, await _dono(make_user), "b049", formato="E")

    async def _caiu(**kw):
        raise ConnectionError("redis caiu")

    monkeypatch.setattr(rota, "sliding_window_check", _caiu)
    with structlog.testing.capture_logs() as logs:
        r = await client.get(URL, headers=CH)
    assert r.status_code == 200
    assert _skus(r) == ["b049"]
    assert any(e["event"] == "sites_estoque_rate_limit_indisponivel" for e in logs)


# ─────────────── a lista branca ───────────────


async def test_resposta_so_com_os_campos_do_contrato(
    client: AsyncClient, db: AsyncSession, make_user
):
    dono = await _dono(make_user)
    p = await _produto(db, dono, "b049", formato="E", stock=11, name="Kit 6 Malas M5")
    r = await client.get(URL, headers=CH)
    corpo = r.json()
    assert set(corpo) == {"site", "gerado_em", "ultima_releitura_bling_em", "total", "itens"}
    assert corpo["itens"] == [{"sku": "b049", "nome": "Kit 6 Malas M5", "estoque": 11, "kit": True}]
    assert corpo["total"] == 1
    # id interno, dono, preço e custo ficam em casa.
    for proibido in (str(p.id), str(dono), "199", "87", "price", "cost", "user_id"):
        assert proibido not in r.text, f"vazou {proibido!r}"


async def test_cabecalhos_de_cache(client: AsyncClient):
    r = await client.get(URL, headers=CH)
    assert r.headers["Cache-Control"] == "private, max-age=60"
    assert r.headers["Vary"] == "Authorization"


async def test_fora_do_openapi(client: AsyncClient):
    """O /api/openapi.json é público: não anuncia esta porta."""
    caminhos = (await client.get("/api/openapi.json")).json()["paths"]
    assert not any(c.startswith("/api/sites") for c in caminhos)


async def test_log_sem_token(client: AsyncClient, db: AsyncSession, make_user):
    await _produto(db, await _dono(make_user), "b049")
    with structlog.testing.capture_logs() as logs:
        r = await client.get(URL, headers={**CH, "X-Forwarded-For": "203.0.113.9, 10.0.0.1"})
    assert r.status_code == 200
    evento = next(e for e in logs if e["event"] == "sites_estoque")
    assert evento["site"] == "charlots"
    assert evento["ip"] == "203.0.113.9"
    assert evento["total"] == 1
    assert isinstance(evento["ms"], int)
    assert TOK_CH not in repr(logs)


# ─────────────── os códigos que só o ERP tem (17/12/2026) ───────────────
#
# O ERP abre um armazém novo para um produto (dg053.pi, kits dg0xx.pi+a00x.pi) e a cópia não
# ganha linha. A lista de sempre fica igual e os códigos ativos do ERP no recorte, sem linha na
# cópia, entram somados.

_LER_SALDOS_DE_VERDADE = saldo_lojas_erp.ler_saldos
_POR_SKU_DE_VERDADE = pedidos_estoque_catalogo.por_sku


class _EstoqueFalso:
    """A leitura do Estoque (`ler_saldos`) e o cadastro do ERP (`por_sku`) de um teste."""

    def __init__(self, perguntas: list[list[str]]) -> None:
        self.estado = saldo_lojas_erp.LIGADO
        self.completa = True
        self.codigos: dict[str, saldo_lojas_erp.CodigoVenda] = {}
        self.cadastro: dict[str, dict] = {}
        self.perguntas = perguntas

    def codigo(
        self,
        sku: str,
        disponivel: int,
        *,
        kit: bool = False,
        ativo: bool = True,
        nome: str | None = "",
        grafia: str | None = None,
    ) -> None:
        """Um código no Estoque (inativo: Disponível 0, como o ERP manda) e, com `nome`, no
        cadastro (`nome` None = o cadastro não acha o código)."""
        k = sku.lower()
        self.codigos[k] = saldo_lojas_erp.CodigoVenda(
            sku=k,
            numero=k.split(".", 1)[0],
            armazem=None,
            kit=kit,
            ativo=ativo,
            disponivel=disponivel if ativo else 0,
            venda=disponivel,
        )
        if nome is not None:
            # O cadastro traz mais do que o site pode ver: nada disso sai.
            self.cadastro[k] = {
                "sku": grafia or sku,
                "nome": nome or f"Cadastro {sku}",
                "disponivel": 4242,
                "custo": 31337,
            }

    async def ler(self) -> saldo_lojas_erp.Leitura:
        return saldo_lojas_erp.Leitura(
            estado=self.estado,
            chave=self.estado,
            completa=self.completa,
            produtos=len(self.codigos),
            codigos=dict(self.codigos),
        )

    async def por_sku(self, skus) -> dict[str, dict]:
        pedidos = sorted(skus)
        self.perguntas.append(pedidos)
        return {k: dict(self.cadastro[k]) for k in pedidos if k in self.cadastro}


@pytest.fixture
def estoque(monkeypatch, erp_sem_resposta) -> _EstoqueFalso:
    e = _EstoqueFalso(erp_sem_resposta)
    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", e.ler)
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", e.por_sku)
    return e


def _por_sku(r) -> dict[str, dict]:
    return {i["sku"]: i for i in r.json()["itens"]}


async def test_codigo_so_no_erp_entra_na_uranyx(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    """dg053.pi e o kit dg054.pi+a003.pi não têm linha na cópia: entram com o Disponível do ERP."""
    await _catalogo(db, await _dono(make_user))
    estoque.codigo("dg053.ci", 9)  # está na cópia: fica o número da cópia (5)
    estoque.codigo("dg053.pi", 3, nome="Celular devolvido")
    estoque.codigo("dg054.pi+a003.pi", 2, kit=True)
    estoque.codigo("dg087.pi", -1)  # reservado passou do físico: 0, nunca negativo
    estoque.codigo("dg055.pi", 4, kit=True)  # kit no ERP mesmo sem `+`
    r = await client.get(URL, headers=UR)
    assert r.status_code == 200, r.text
    assert _skus(r) == [
        "a003.pi",
        "dg053.ci",
        "dg053.pi",
        "dg053.pi+a003.pi",
        "dg054.pi+a003.pi",
        "dg055.pi",
        "dg087.pi",
        "uaf001m1.110",
    ]
    assert r.json()["total"] == 8
    itens = _por_sku(r)
    assert itens["dg053.ci"]["estoque"] == 5
    assert itens["dg053.pi"] == {
        "sku": "dg053.pi",
        "nome": "Celular devolvido",
        "estoque": 3,
        "kit": False,
    }
    assert itens["dg054.pi+a003.pi"] == {
        "sku": "dg054.pi+a003.pi",
        "nome": "Cadastro dg054.pi+a003.pi",
        "estoque": 2,
        "kit": True,
    }
    assert itens["dg087.pi"]["estoque"] == 0
    assert itens["dg055.pi"]["kit"] is True
    # O cadastro do ERP só é perguntado pelos que faltam na cópia.
    assert estoque.perguntas == [["dg053.pi", "dg054.pi+a003.pi", "dg055.pi", "dg087.pi"]]
    # A Charlots não vê celular, nem do ERP.
    assert _skus(await client.get(URL, headers=CH)) == [
        "a003.pi",
        "b005.20+a075+bp003",
        "b009.24",
        "b049",
        "bp001",
    ]
    assert len(estoque.perguntas) == 1


async def test_codigo_do_erp_com_a_grafia_do_cadastro(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    await _produto(db, await _dono(make_user), "B009.24")
    estoque.codigo("B050.20", 6, grafia="B050.20")
    r = await client.get(URL, headers=CH)
    assert _skus(r) == ["B009.24", "B050.20"]
    assert estoque.perguntas == [["b050.20"]]


async def test_fora_do_recorte_z_e_inativo_ficam_fora(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    await _produto(db, await _dono(make_user), "a003.pi")
    estoque.codigo("b050.20", 4)  # mala: só a Charlots
    estoque.codigo("dg091.pi", 2)  # celular: só a Uranyx
    estoque.codigo("z0010.pi", 1)  # salvado: de ninguém
    estoque.codigo("zb009.24", 1)
    estoque.codigo("dg053.pi+z0001", 1, kit=True)  # kit com peça salvada: de ninguém
    estoque.codigo("b050.20+z0002.mala", 1, kit=True)
    estoque.codigo("i15.128", 3)  # Apple: de ninguém
    estoque.codigo("a100", 3)  # não é a0NN
    estoque.codigo("bx01", 3)  # `b` sem dígito
    estoque.codigo("dg090.pi", 5, ativo=False)  # inativo no ERP
    estoque.codigo("b051.20", 5, ativo=False)
    assert _skus(await client.get(URL, headers=UR)) == ["a003.pi", "dg091.pi"]
    assert _skus(await client.get(URL, headers=CH)) == ["a003.pi", "b050.20"]
    # Nem o salvado, nem o inativo, nem o de fora chegam a ser perguntados ao cadastro.
    assert estoque.perguntas == [["dg091.pi"], ["b050.20"]]


async def test_filtro_sku_vale_para_os_codigos_do_erp(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    await _catalogo(db, await _dono(make_user))
    estoque.codigo("dg053.pi", 3)
    estoque.codigo("dg087.pi", 1)
    r = await client.get(URL, headers=UR, params=[("sku", "DG053.PI"), ("sku", "dg053.ci")])
    assert _skus(r) == ["dg053.ci", "dg053.pi"]
    assert r.json()["total"] == 2
    assert estoque.perguntas == [["dg053.pi"]]
    # Pedir o celular do ERP com o token da Charlots devolve nada.
    r = await client.get(URL, headers=CH, params={"sku": "dg053.pi"})
    assert r.json()["itens"] == [] and r.json()["total"] == 0
    assert len(estoque.perguntas) == 1


async def test_sem_nome_no_cadastro_nao_entra(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    """O cadastro não acha o código (ou acha outro): não entra, nunca com nome inventado."""
    await _produto(db, await _dono(make_user), "dg053.ci")
    estoque.codigo("dg093.pi", 2, nome=None)
    estoque.codigo("dg094.pi", 1, grafia="dg094.ci")
    estoque.codigo("dg095.pi", 3)
    assert _skus(await client.get(URL, headers=UR)) == ["dg053.ci", "dg095.pi"]


async def test_lista_branca_nos_codigos_do_erp(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    await _produto(db, await _dono(make_user), "dg053.ci")
    estoque.codigo("dg053.pi", 3, nome="Celular")
    r = await client.get(URL, headers=UR)
    corpo = r.json()
    assert set(corpo) == {"site", "gerado_em", "ultima_releitura_bling_em", "total", "itens"}
    assert all(set(i) == {"sku", "nome", "estoque", "kit"} for i in corpo["itens"])
    for proibido in ("4242", "31337", "custo", "disponivel", "numero", "armazem", "venda"):
        assert proibido not in r.text, f"vazou {proibido!r}"


async def test_codigos_da_copia_ficam_iguais(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    """As linhas da cópia saem iguais, na mesma ordem, com o ERP dizendo outra coisa; código com
    linha na cópia (outra caixa, inativa ou excluída) não entra de novo pelo ERP."""
    dono = await _dono(make_user)
    await _catalogo(db, dono)
    await _produto(db, dono, "DG088.PI", stock=4)
    await _produto(db, dono, "dg089.pi", stock=7, situacao="I")
    await _produto(db, dono, "dg096.pi", stock=7, situacao="E")
    await _produto(db, dono, "dg061.pi+a003.pi", stock=-2, formato="E")
    estoque.completa = False
    antes = {s: (await client.get(URL, headers=h)).json() for s, h in (("ch", CH), ("ur", UR))}

    estoque.completa = True
    estoque.codigo("dg053.ci", 50)
    estoque.codigo("dg088.pi", 9)
    estoque.codigo("dg089.pi", 3)
    estoque.codigo("dg096.pi", 3)
    estoque.codigo("dg061.pi+a003.pi", 8, kit=True)
    estoque.codigo("a003.pi", 11)
    estoque.codigo("b009.24", 0)
    estoque.codigo("dg092.pi", 1)
    estoque.codigo("b052.24", 2)
    for site, headers, novo in (("ch", CH, "b052.24"), ("ur", UR, "dg092.pi")):
        depois = (await client.get(URL, headers=headers)).json()
        assert [i for i in depois["itens"] if i["sku"] != novo] == antes[site]["itens"]
        assert [i["sku"] for i in depois["itens"]].count(novo) == 1
        assert depois["total"] == antes[site]["total"] + 1
    assert estoque.perguntas == [["b052.24"], ["dg092.pi"]]
    assert "dg089.pi" not in _skus(await client.get(URL, headers=UR))


async def test_ordem_da_lista_e_a_do_banco(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    """Os do ERP entram no lugar deles pela MESMA ordenação do banco que ordena a cópia."""
    dono = await _dono(make_user)
    for sku in ("dg053.ci", "dg0531", "DG053.PI+A003.PI", "a003.pi", "u01"):
        await _produto(db, dono, sku)
    for sku in ("dg053.pi", "dg0530.pi", "dg053.pi+a004", "a004", "uaf001m1.110", "dg05"):
        estoque.codigo(sku, 1)
    skus = _skus(await client.get(URL, headers=UR))
    assert len(skus) == 11
    ordem = (
        await db.scalars(
            text("SELECT k FROM unnest(CAST(:k AS text[])) AS t(k) ORDER BY k"),
            {"k": [s.lower() for s in skus]},
        )
    ).all()
    assert [s.lower() for s in skus] == list(ordem)


def test_lotes_cabem_na_url_e_guardam_a_ordem():
    codigos = [f"dg{n:03d}.pi+a003.pi" for n in range(400)] + ["u" * 99, "a001"]
    lotes = rota._lotes(codigos)
    assert len(lotes) > 1
    assert [c for lote in lotes for c in lote] == codigos
    assert all(len(urlencode({"sku": lote}, doseq=True)) <= rota.URL_DO_LOTE for lote in lotes)
    # Cada lote vai cheio: o primeiro do lote seguinte não caberia nele.
    for lote, seguinte in zip(lotes, lotes[1:], strict=False):
        assert len(urlencode({"sku": [*lote, seguinte[0]]}, doseq=True)) > rota.URL_DO_LOTE
    assert rota._lotes([]) == []
    assert rota._lotes(["dg053.pi"]) == [["dg053.pi"]]


async def test_nomes_em_lotes_que_cabem_na_url(
    client: AsyncClient, db: AsyncSession, make_user, estoque: _EstoqueFalso
):
    """Muitos códigos: o cadastro é perguntado em lotes que cabem na URL (passou do limite, o ERP
    leria o cadastro inteiro) e todos entram."""
    await _produto(db, await _dono(make_user), "dg053.ci")
    kits = [f"dg{n}.pi+a003.pi+a019.pi+a020.pi" for n in range(100, 250)]
    for k in kits:
        estoque.codigo(k, 1, kit=True)
    r = await client.get(URL, headers=UR)
    assert r.json()["total"] == 1 + len(kits)
    assert len(estoque.perguntas) == 2
    assert [c for lote in estoque.perguntas for c in lote] == sorted(kits)
    for lote in estoque.perguntas:
        assert len(urlencode({"sku": lote}, doseq=True)) <= 3500


@pytest.mark.parametrize(
    "falha",
    [
        "incompleta",
        "desligado",
        "leitura_quebra",
        "leitura_lenta",
        "cadastro_fora",
        "cadastro_lento",
    ],
)
async def test_erp_fora_igual_a_hoje(
    client: AsyncClient,
    db: AsyncSession,
    make_user,
    estoque: _EstoqueFalso,
    monkeypatch,
    falha: str,
):
    """Leitura incompleta, Desligado, ERP quebrado ou lento, cadastro fora: a lista de sempre,
    letra por letra, 200 e sem erro novo."""
    await _catalogo(db, await _dono(make_user))
    estoque.completa = False
    antes = (await client.get(URL, headers=UR)).json()

    estoque.completa = True
    estoque.codigo("dg053.pi", 3)
    estoque.codigo("dg054.pi+a003.pi", 2, kit=True)
    monkeypatch.setattr(rota, "PRAZO_ERP_S", 0.2)

    async def _quebra(*_a, **_k):
        raise RuntimeError("ERP caiu")

    async def _lenta_leitura():
        await asyncio.sleep(2)
        return await estoque.ler()

    async def _lento_cadastro(skus):
        await asyncio.sleep(2)
        return await estoque.por_sku(skus)

    if falha == "incompleta":
        estoque.completa = False
    elif falha == "desligado":
        estoque.estado = saldo_lojas_erp.DESLIGADO
    elif falha == "leitura_quebra":
        monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _quebra)
    elif falha == "leitura_lenta":
        monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _lenta_leitura)
    elif falha == "cadastro_fora":

        async def _fora(skus):
            raise estoque_movimentacao.ErpForaError

        monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", _fora)
    else:
        monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", _lento_cadastro)

    with structlog.testing.capture_logs() as logs:
        r = await client.get(URL, headers=UR)
    assert r.status_code == 200, r.text
    assert r.json()["itens"] == antes["itens"]
    assert r.json()["total"] == antes["total"]
    avisos = [e for e in logs if e["event"] == "sites_estoque_erp_fora"]
    if falha in ("incompleta", "desligado"):
        assert avisos == []
    else:
        assert len(avisos) == 1
    assert next(e for e in logs if e["event"] == "sites_estoque")["so_no_erp"] == 0


async def test_com_o_erp_de_verdade(
    client: AsyncClient, db: AsyncSession, make_user, monkeypatch, tmp_path
):
    """A leitura do Estoque e o cadastro do ERP de verdade (o app do erp_local num SQLite), sem
    fingimento no meio: o código do armazém novo entra, o inativo e o salvado não."""
    import json
    from urllib.parse import urlsplit

    import httpx

    from app.erp_local import saldo_lojas, tags_envio
    from app.erp_local.api import create_app

    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _LER_SALDOS_DE_VERDADE)
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", _POR_SKU_DE_VERDADE)
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    monkeypatch.setattr(saldo_lojas_erp, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    monkeypatch.setattr(estoque_movimentacao, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))

    def _codigo(sku, nome, fisico, *, ativo=True):
        with base.connection() as con:
            con.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, nome, "simple", "[]"))
            con.execute("INSERT INTO balances VALUES (?,?,?,?)", (sku, "geral", str(fisico), "0"))
            if not ativo:
                con.execute(
                    "INSERT INTO catalog_origin VALUES (?,?)",
                    (sku, json.dumps({"sellable": False})),
                )

    _codigo("dg053.ci", "Celular CI", 9)
    _codigo("dg053.pi", "Celular PI devolvido", 3)
    _codigo("dg087.pi", "Outro celular", 0)
    _codigo("dg090.pi", "Celular inativo", 5, ativo=False)
    _codigo("z0010.pi", "Salvado", 1)
    _codigo("b050.20", "Mala nova", 2)
    await _catalogo(db, await _dono(make_user))

    # Desligado (a de fábrica): o ERP não manda saldo nenhum — a lista de sempre.
    antes = {s: (await client.get(URL, headers=h)).json() for s, h in (("ch", CH), ("ur", UR))}
    assert [i["sku"] for i in antes["ur"]["itens"]] == [
        "a003.pi",
        "dg053.ci",
        "dg053.pi+a003.pi",
        "uaf001m1.110",
    ]

    with base.connection() as con:
        con.execute("UPDATE reserva_pedidos_meta SET estado='ligada' WHERE id=1")
        con.execute("UPDATE baixa_pedidos_meta SET estado='ligada' WHERE id=1")
        con.execute(tags_envio.TABLE)
        con.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)",
            (json.dumps([".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]), base.now()),
        )
    saldo_lojas.ligar(base, "teste")

    ur = (await client.get(URL, headers=UR)).json()
    assert [i["sku"] for i in ur["itens"]] == [
        "a003.pi",
        "dg053.ci",
        "dg053.pi",
        "dg053.pi+a003.pi",
        "dg087.pi",
        "uaf001m1.110",
    ]
    itens = {i["sku"]: i for i in ur["itens"]}
    assert itens["dg053.pi"] == {
        "sku": "dg053.pi",
        "nome": "Celular PI devolvido",
        "estoque": 3,
        "kit": False,
    }
    assert itens["dg087.pi"]["estoque"] == 0
    # Os da cópia: iguais (dg053.ci segue com o 5 da cópia, não o 9 do ERP).
    assert [i for i in ur["itens"] if i["sku"] not in ("dg053.pi", "dg087.pi")] == antes["ur"][
        "itens"
    ]
    ch = (await client.get(URL, headers=CH)).json()
    assert [i for i in ch["itens"] if i["sku"] != "b050.20"] == antes["ch"]["itens"]
    assert {i["sku"]: i for i in ch["itens"]}["b050.20"] == {
        "sku": "b050.20",
        "nome": "Mala nova",
        "estoque": 2,
        "kit": False,
    }
