"""M-302 (02/12/2026): o pedido sem DUIMP ou sem NCM no produto é SEGURADO no robô da NF, no
Enfileirar, no Gerar planilha e no recuperador, com o que falta no Painel e o aviso no sino. A
regra, as chaves e os textos são da M-301 (services/nf_falta_duimp_ncm); aqui, quem segura
(services/nf_segurar_duimp_ncm e os pontos de chamada).

TESTES do pedido: desligadas = como hoje e sem consulta a mais; robô segura sem marca, solta e não
gasta vaga; falha deixa passar; Enfileirar com um, todos e nenhum; planilha (e o cabeçalho com
muitos); órfão; Painel (e o tempo); observar; sino; ML.
Só dados FALSOS; nenhuma rede, nenhuma nota, nada no Bling (sem cliente: o estoque é o local).
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, event, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    Alert,
    BlingKitComponent,
    BlingOrder,
    Integration,
    NfCommand,
    NfFaturador,
    NfFaturamento,
    NfNota,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.enums import AlertSeverity, AlertType, IntegrationPlatform
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.routers import nf as nf_router
from app.security.cipher import encrypt, encrypt_json
from app.services import alertas_cerca, nf_auto_enfileirar, nf_emissao_gerar, nf_recuperar
from app.services import nf_falta_duimp_ncm as regra
from app.services import nf_segurar_duimp_ncm as seg
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from app.services.nf_recuperar import run_recuperar_nf
from app.services.plataformas import nome_da_plataforma, plataformas_do_cadastro
from tests.conftest import _test_engine


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


NCM_OK = "85171300"
_KIT_BID = (9302001, 9302002)  # a composição não pode estar vazia (M-301, item 9)
TIKTOK = "S302"  # loja do robô (TikTok: contínua, sem a espera do CEP)
ML = "M302"  # loja do ML "fiore" (fora do robô: só entra na fila à mão)

# sku, condição, (DUIMP padrão, NCM) da chave
_PRODUTOS = {
    "dg1021.pi": ("Avulso", None),  # sem NCM
    "ok1.pi": ("Novo", ("DUIMP OK1", NCM_OK)),  # completo
    "ucm001m1.110": ("Novo", (None, NCM_OK)),  # sem DUIMP
    "uco001m1.220": ("Novo", None),  # sem DUIMP e sem NCM
}
_PAINEL = "/api/nf-cadastro/faturamento"


# ── o cenário ───────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
def chaves(monkeypatch):
    """As duas chaves só neste teste (começam como nascem: desligadas)."""

    def _ligar(duimp: str = "desligado", ncm: str = "desligado") -> None:
        monkeypatch.setattr(get_settings(), "nf_exigir_duimp", duimp)
        monkeypatch.setattr(get_settings(), "nf_exigir_ncm", ncm)

    _ligar()
    return _ligar


@pytest.fixture(autouse=True)
def _sem_espera_do_tipo_de_envio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Como em test_nf_auto_enfileirar: o pedido recém-chegado do ML não espera o tipo de envio."""
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 0)


class _FakeRedis:
    """As marcas do robô (adiados, avisos) em memória, um Redis novo por teste."""

    def __init__(self) -> None:
        self.chaves: dict[str, str] = {}

    async def set(self, chave, valor, nx=False, ex=None):
        if nx and chave in self.chaves:
            return None
        self.chaves[chave] = valor
        return True

    async def get(self, chave):
        return self.chaves.get(chave)

    async def mget(self, chaves):
        return [self.chaves.get(c) for c in chaves]

    async def delete(self, *chaves):
        for c in chaves:
            self.chaves.pop(c, None)
        return len(chaves)

    async def incr(self, chave):
        n = int(self.chaves.get(chave, "0")) + 1
        self.chaves[chave] = str(n)
        return n

    async def ttl(self, chave):
        return -1 if chave in self.chaves else -2

    async def expire(self, chave, segundos):
        return chave in self.chaves


@pytest.fixture(autouse=True)
def _redis_falso(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nf_auto_enfileirar, "redis", _FakeRedis())


async def _encher_ncm(db: AsyncSession, total: int) -> None:
    """Deixa `total` produtos com NCM no banco (o mínimo da M-301 é 300)."""
    tem = await db.scalar(
        select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.ncm.is_not(None))
    )
    falta = total - int(tem or 0)
    if falta > 0:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzncm{i:04d}", "ncm": NCM_OK} for i in range(falta)],
        )
    await db.commit()


async def _encher_duimp(db: AsyncSession, total: int) -> None:
    """M-308: deixa `total` códigos com DUIMP no produto (o mínimo da chave da DUIMP é 300)."""
    tem = await db.scalar(
        select(func.count())
        .select_from(ProdutoRegra)
        .where(func.btrim(func.coalesce(ProdutoRegra.duimp_padrao, "")) != "")
    )
    falta = total - int(tem or 0)
    if falta > 0:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzduimp{i:04d}", "duimp_padrao": "DUIMP ZZ"} for i in range(falta)],
        )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, admin: User):
    from app.services.produto_regras import sku_base

    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".ci", ".pi", ".sp"))
    fixas = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(fixas.values())
    await db.flush()
    tags = [".ci", ".pi", ".sp"]
    for sku, (condicao, regra_) in _PRODUTOS.items():
        db.add(Product(user_id=admin.id, sku=sku, name=f"Produto {sku}", stock=1000))
        base = sku_base(sku, tags)
        db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=fixas[condicao].id))
        if regra_:
            db.add(ProdutoRegra(sku_base=base, duimp_padrao=regra_[0], ncm=regra_[1]))
    db.add(
        BlingKitComponent(kit_bling_product_id=_KIT_BID[0], component_bling_product_id=_KIT_BID[1])
    )
    # As lojas: TikTok (o robô) e ML "fiore" (equipe 1, com a integração: o aviso é da equipe).
    fat = NfFaturador(
        nome="faturador m302", modo="bling", nf_cheia=True, sku_fonte="principal",
        nome_fonte="produto", ncm="4202.12.10", ads_power="perfil-A", usuario="user-a",
        senha_enc=encrypt("segredoA"),
    )  # fmt: skip
    integ = Integration(
        user_id=admin.id,
        platform=IntegrationPlatform.ML,
        name="fiore",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add_all([fat, integ])
    await db.flush()
    db.add_all(
        [
            StoreInfo(
                user_id=admin.id, platform="tiktok", account_name="loja tiktok",
                bling_store_id=TIKTOK, nf_faturador_id=fat.id,
            ),
            StoreInfo(
                user_id=admin.id, platform="ml", account_name="fiore", bling_store_id=ML,
                nf_faturador_id=fat.id, integration_id=integ.id, sales_team=101,
            ),
        ]
    )  # fmt: skip
    await db.commit()
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)  # M-308: com menos de 300, a chave da DUIMP vale "desligado"
    yield fat
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id.in_(_KIT_BID))
    )
    await db.commit()


def _pedido(
    numero: str,
    skus: list[str],
    *,
    loja: str = TIKTOK,
    situacao: str = "6",
    data: datetime | None = None,
) -> list[BlingOrder]:
    return [
        BlingOrder(
            bling_id=int(numero) * 10,
            numero=numero,
            numeroloja=f"MKT-{numero}",
            data=data or datetime.now(UTC) - timedelta(hours=3),
            loja=loja,
            situacao=situacao,
            item_index=i,
            item_codigo=sku,
            item_descricao=f"Produto {sku}",
            item_quantidade=1,
            itemvalor=100,
            nome_destinatario="Cleso Menezes",
            cep_destino="30570050",
            endereco_destino="Rua Emídio Beruto",
            numero_destino="30",
            bairro_destino="Cinquentenário",
            cidade_destino="Belo Horizonte",
            uf_destino="MG",
        )
        for i, sku in enumerate(skus)
    ]


async def _na_fila(db: AsyncSession) -> list[str]:
    cmds = (await db.execute(select(NfCommand).execution_options(populate_existing=True))).scalars()
    return sorted(n for c in cmds for n in c.numeros)


async def _faturamento(db: AsyncSession) -> dict[str, tuple[str | None, str | None]]:
    rows = (
        await db.execute(select(NfFaturamento).execution_options(populate_existing=True))
    ).scalars()
    return {f.pedido_bling: (f.status_faturamento, f.erro_faturamento) for f in rows}


async def _avisos(db: AsyncSession) -> list[Alert]:
    rows = (
        await db.execute(
            select(Alert).order_by(Alert.dedupe_key).execution_options(populate_existing=True)
        )
    ).scalars()
    return [a for a in rows if (a.payload or {}).get("origem") == seg.ORIGEM]


async def _situacoes(db: AsyncSession) -> dict[str, str]:
    return dict((await db.execute(select(BlingOrder.numero, BlingOrder.situacao))).all())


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


# ── textos (puros) ──────────────────────────────────────────────────────────────


D, N = regra.TIPO_DUIMP, regra.TIPO_NCM


def test_textos_do_sino_e_do_pulado():
    assert seg.titulo_aviso("dg1021.pi", {N}) == "Nota parada: falta o NCM do dg1021.pi"
    assert seg.mensagem_aviso("311870", {N}) == (
        "Pedido 311870: cadastre o NCM no produto (Estoque) para faturar e mudar a situação. "
        "Ele volta sozinho."
    )
    assert seg.titulo_aviso("ucm001m1.110", {D}) == "Nota parada: falta a DUIMP do ucm001m1.110"
    assert seg.mensagem_aviso("1", {D}).startswith("Pedido 1: cadastre a DUIMP no produto")
    assert seg.titulo_aviso("uco001m1.220", {N, D}) == (
        "Nota parada: faltam a DUIMP e o NCM do uco001m1.220"
    )
    assert seg.mensagem_aviso("1", {D, N}).startswith(
        "Pedido 1: cadastre a DUIMP e o NCM no produto (Estoque)"
    )
    assert seg.chave_aviso("1", "x.pi", {N, D}) == "nf_parada:1:x.pi:duimp+ncm"
    assert alertas_cerca.tipo_do_alerta("generic", "nf_parada:1:x.pi:ncm") == "NF"
    b = regra.Bloqueio(regra.ATIVO, (regra.Falta(N, "dg1021.pi"),))
    assert seg.pulado("311870", b) == {
        "numero": "311870",
        "motivo": "falta o NCM do produto dg1021.pi",
        "bloqueado": True,
    }
    todos = seg.titulo_aviso("a", {D, N}) + seg.mensagem_aviso("1", {D, N})
    assert "bling" not in todos.lower()
    # M-1072: com o nº da plataforma, o pedido vai pelo nome da plataforma + o nº de lá
    shopee = nome_da_plataforma("shopee")
    assert seg.mensagem_aviso("314711", {N}, "2612162AWPSD54", "shopee") == (
        f"Pedido {shopee} 2612162AWPSD54: cadastre o NCM no produto (Estoque) para faturar e "
        "mudar a situação. Ele volta sozinho."
    )
    # com o nº da plataforma e sem a plataforma: só o nº (sem espaço duplo)
    assert seg.mensagem_aviso("314711", {N}, "2612162AWPSD54", None).startswith(
        "Pedido 2612162AWPSD54: cadastre o NCM"
    )
    # sem o nº da plataforma (balcão): o nº de hoje, mesmo com a plataforma
    assert seg.mensagem_aviso("314711", {N}, None, "shopee").startswith("Pedido 314711: cadastre")
    assert seg.mensagem_aviso("314711", {N}, "  ", "shopee").startswith("Pedido 314711: cadastre")
    # o resto não muda: título e chave continuam pelo nº de hoje
    assert seg.chave_aviso("314711", "x.pi", {N}) == "nf_parada:314711:x.pi:ncm"


def test_cabecalho_dos_pulados_igual_ate_o_teto_e_cabe_com_muitos():
    poucos = [{"numero": "1", "motivo": "sem estoque (á)"}, {"numero": "2", "motivo": "x"}]
    # até o teto: os mesmos bytes de antes
    assert nf_router._pulados_no_cabecalho(poucos) == base64.b64encode(
        json.dumps(poucos).encode("utf-8")
    ).decode("ascii")
    muitos = [
        {"numero": str(400000 + i), "motivo": "falta o NCM do produto dg1021.pi", "bloqueado": True}
        for i in range(500)
    ]
    b64 = nf_router._pulados_no_cabecalho(muitos)
    assert len(b64) <= nf_router._PULADOS_CABECALHO_MAX
    lista = json.loads(base64.b64decode(b64))
    assert lista[:-1] == muitos[: len(lista) - 1]
    assert lista[-1] == {"numero": "…", "motivo": f"e mais {500 - (len(lista) - 1)}"}
    assert len(lista) > 10
    # sem bloqueado (`cortar=False`): a lista inteira, por maior que seja — os bytes de hoje
    hoje = base64.b64encode(json.dumps(muitos).encode("utf-8")).decode("ascii")
    assert len(hoje) > nf_router._PULADOS_CABECALHO_MAX
    assert nf_router._pulados_no_cabecalho(muitos, cortar=False) == hoje


@pytest.mark.parametrize("valores", [("desligado", "desligado"), ("desligado", "ativo")])
async def test_gerar_planilha_muitos_pulados_de_hoje_sem_bloqueado_cabecalho_inteiro(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, valores
):
    """Mais de 70 pulados comuns ("pedido não encontrado no davinci") e um completo: sem nenhum
    bloqueado pela regra — chaves desligadas, ou ligadas sem falta —, o X-Pedidos-Pulados-Detalhe
    é byte a byte o de hoje (a lista inteira, além do teto)."""
    chaves(*valores)
    db.add_all(_pedido("311871", ["ok1.pi"], loja=ML))
    await db.commit()
    numeros = [str(600000 + i) for i in range(100)] + ["311871"]
    # o código de hoje: o gerador direto e o base64 do JSON inteiro dos pulados
    res = await nf_emissao_gerar.gerar_planilha(db, numeros)
    assert len(res.pulados) == 100 and res.pedidos_ok == ["311871"]
    hoje = base64.b64encode(
        json.dumps([{"numero": p.numero, "motivo": p.motivo} for p in res.pulados]).encode("utf-8")
    ).decode("ascii")
    assert len(hoje) > nf_router._PULADOS_CABECALHO_MAX

    auth_as(admin)
    r = await client.post("/api/nf-cadastro/faturamento/gerar-planilha", json={"numeros": numeros})
    assert r.status_code == 200, r.text
    assert (r.headers["X-Pedidos-Ok"], r.headers["X-Pedidos-Pulados"]) == ("1", "100")
    assert r.headers["X-Pedidos-Pulados-Detalhe"] == hoje
    assert await _avisos(db) == []


# ── desligadas: como hoje, sem consulta a mais ──────────────────────────────────


@pytest.mark.parametrize("valores", [("desligado", "desligado"), ("ligado", "")])
async def test_desligadas_tudo_como_hoje_e_nenhuma_consulta_da_regra(
    db: AsyncSession,
    cena,
    chaves,
    client: AsyncClient,
    auth_as,
    admin: User,
    monkeypatch,
    valores,
):
    """Desligadas (ou com valor errado): nenhuma função da regra roda — o robô, o Enfileirar, o
    Gerar planilha, o recuperador e o Painel seguem como hoje, e a linha do Painel não traz o
    campo `bloqueio`."""
    chaves(*valores)

    async def _proibida(*_a, **_k):
        raise AssertionError("a regra consultou o banco com as chaves desligadas")

    for mod, nome in (
        (regra, "avaliar"),
        (regra, "ler"),
        (regra, "elegiveis"),
        (regra, "fontes"),
        (seg, "numeros_do_painel"),
        (seg, "avisar"),
        (nf_recuperar, "_segurados_fora_da_janela"),
        (nf_recuperar, "_tirar_segurados"),
    ):
        monkeypatch.setattr(mod, nome, _proibida)
    # o pedido sem NCM (que seria segurado em "ativo") e um órfão sem rastro, também sem NCM
    db.add_all(_pedido("311870", ["dg1021.pi"]))
    db.add_all(_pedido("311890", ["dg1021.pi"]))
    db.add(NfFaturamento(pedido_bling="311890", status_faturamento="processando"))
    db.add_all(_pedido("311891", ["dg1021.pi"], loja=ML))
    db.add_all(_pedido("311892", ["dg1021.pi"], loja=ML))
    await db.commit()

    s = await run_auto_enfileirar_nf()
    assert s["enfileirados"] == 1
    assert not {k for k in s if "duimp" in k}
    s = await run_recuperar_nf()
    assert s["orfaos_faturamento"] == 1 and "segurados_duimp_ncm" not in s
    assert await _na_fila(db) == ["311870", "311890"]

    auth_as(admin)
    r = await client.post(
        "/api/nf-cadastro/faturamento/gerar-planilha", json={"numeros": ["311891"]}
    )
    assert r.status_code == 200 and r.headers["X-Pedidos-Pulados"] == "0"
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["311891"]})
    assert r.status_code == 200 and r.json()["pulados"] == []
    r = await client.get(_PAINEL, params={"limit": 2000})
    assert r.status_code == 200
    linhas = r.json()
    assert {x["pedido_bling"] for x in linhas} >= {"311870", "311891", "311892"}
    assert all("bloqueio" not in x for x in linhas)
    assert await _avisos(db) == []


async def test_desligadas_o_mesmo_numero_de_consultas_de_hoje(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch
):
    """A prova de "nenhuma consulta a mais": cada caminho roda duas vezes com os mesmos dados —
    uma com os pontos da M-302 trocados pelo "como hoje" (o robô sem o passo novo; o Enfileirar e
    o Gerar planilha sem a separação) e outra com o código de verdade e as chaves desligadas — e
    manda o MESMO número de comandos ao banco. O Painel desligado faz só a consulta dele."""
    auth_as(admin)
    db.add_all(_pedido("311870", ["dg1021.pi"]) + _pedido("311871", ["ok1.pi"]))
    db.add_all(_pedido("311891", ["dg1021.pi"], loja=ML))
    await db.commit()
    reais = {"robo": seg.conferir_no_robo, "separar": seg.separar}

    async def _robo_de_hoje(_session, numeros, _summary):
        return numeros

    async def _separar_de_hoje(_session, numeros, **_k):
        return seg.Separacao(livres=list(numeros))

    async def _volta() -> dict[str, int]:
        contas: dict[str, int] = {}
        with _Contador() as c:
            s = await run_auto_enfileirar_nf()
        assert s["enfileirados"] == 2
        contas["robo"] = c.n
        for rota in ("gerar-planilha", "enfileirar"):
            with _Contador() as c:
                r = await client.post(
                    f"/api/nf-cadastro/faturamento/{rota}", json={"numeros": ["311891"]}
                )
            assert r.status_code == 200, r.text
            contas[rota] = c.n
        await db.execute(delete(NfCommand))
        await db.execute(delete(NfFaturamento))
        await db.commit()
        return contas

    monkeypatch.setattr(seg, "conferir_no_robo", _robo_de_hoje)
    monkeypatch.setattr(seg, "separar", _separar_de_hoje)
    hoje = await _volta()
    monkeypatch.setattr(seg, "conferir_no_robo", reais["robo"])
    monkeypatch.setattr(seg, "separar", reais["separar"])
    chaves("desligado", "valor errado")
    assert await _volta() == hoje
    # M-772 (Prévia 144): o Painel lê também o cadastro de Plataformas (o nome de cada linha); a
    # leitura dele é medida à parte. Da M-302, desligada, nenhuma consulta a mais.
    with _Contador() as c:
        await plataformas_do_cadastro(db)
    leitura_do_cadastro = c.n
    with _Contador() as c:
        r = await client.get(_PAINEL)
    assert r.status_code == 200 and c.n == 1 + leitura_do_cadastro


# ── robô da NF ──────────────────────────────────────────────────────────────────


async def test_robo_segura_sem_marca_e_solta_depois_do_cadastro(db: AsyncSession, cena, chaves):
    chaves(ncm="ativo")
    db.add_all(_pedido("311870", ["dg1021.pi"]) + _pedido("311871", ["ok1.pi"]))
    await db.commit()

    s = await run_auto_enfileirar_nf()
    # sai ANTES do corte das vagas: não conta como candidato
    assert s["segurados_duimp_ncm"] == 1 and s["candidatos"] == 1
    assert s["enfileirados"] == 1
    assert await _na_fila(db) == ["311871"]
    # sem marca: nada em nf_faturamento nem no pedido
    assert await _faturamento(db) == {"311871": ("processando", None)}
    assert (await _situacoes(db))["311870"] == "6"
    # M-1072: o pedido no aviso vai pelo nome da plataforma + o nº de lá (MKT-<nº> no _pedido)
    tiktok = nome_da_plataforma("tiktok")
    assert [(a.title, a.message) for a in await _avisos(db)] == [
        (
            "Nota parada: falta o NCM do dg1021.pi",
            f"Pedido {tiktok} MKT-311870: cadastre o NCM no produto (Estoque) para faturar e "
            "mudar a situação. Ele volta sozinho.",
        )
    ]

    # a passada seguinte: continua segurado, o aviso não repete
    s = await run_auto_enfileirar_nf()
    assert s["segurados_duimp_ncm"] == 1 and "avisos_duimp_ncm" not in s
    assert len(await _avisos(db)) == 1
    assert await _na_fila(db) == ["311871"]

    # cadastraram o NCM do dg1021: a passada seguinte enfileira sozinha
    db.add(ProdutoRegra(sku_base="dg1021", ncm=NCM_OK))
    await db.commit()
    s = await run_auto_enfileirar_nf()
    # (o 311871 ainda pendente na fila é fundido no mesmo arquivo, como sempre)
    assert "segurados_duimp_ncm" not in s and s["candidatos"] == 1
    assert await _na_fila(db) == ["311870", "311871"]
    assert (await _faturamento(db))["311870"] == ("processando", None)


async def test_robo_bloqueados_nao_tomam_as_vagas_do_tick(db: AsyncSession, cena, chaves):
    assert nf_auto_enfileirar._MAX_POR_TICK == 30
    chaves(ncm="ativo")
    for i in range(30):
        db.add_all(_pedido(f"4000{i:02d}", ["dg1021.pi"]))
    db.add_all(_pedido("400099", ["ok1.pi"]))  # o novo, depois dos 30 (números maiores)
    await db.commit()

    s = await run_auto_enfileirar_nf()
    assert s["segurados_duimp_ncm"] == 30
    assert s["candidatos"] == 1 and s["enfileirados"] == 1
    assert await _na_fila(db) == ["400099"]
    assert set(await _faturamento(db)) == {"400099"}
    assert s["avisos_duimp_ncm"] == 30


async def test_robo_falha_na_regra_deixa_passar(db: AsyncSession, cena, chaves, monkeypatch):
    chaves(ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(regra, "ler", _quebra)
    db.add_all(_pedido("311870", ["dg1021.pi"]))
    await db.commit()
    s = await run_auto_enfileirar_nf()
    assert s["duimp_ncm_falhou"] is True and "segurados_duimp_ncm" not in s
    assert s["enfileirados"] == 1
    assert await _na_fila(db) == ["311870"]
    titulos = (await db.execute(select(Alert.title))).scalars().all()
    assert titulos == ["Conferência da DUIMP e do NCM falhou"]


async def test_robo_observar_nao_segura_nem_avisa(db: AsyncSession, cena, chaves):
    chaves(duimp="observar", ncm="observar")
    db.add_all(_pedido("311870", ["dg1021.pi"]) + _pedido("311872", ["uco001m1.220"]))
    await db.commit()
    s = await run_auto_enfileirar_nf()
    assert s["enfileirados"] == 2 and "segurados_duimp_ncm" not in s
    assert await _na_fila(db) == ["311870", "311872"]
    assert await _avisos(db) == []


async def test_robo_sino_um_por_pedido_produto_e_falta_de_todo_o_painel_ml_tambem(
    db: AsyncSession, cena, chaves
):
    chaves(duimp="ativo", ncm="ativo")
    db.add_all(_pedido("311870", ["dg1021.pi"]))  # TikTok: só o NCM
    db.add_all(_pedido("311872", ["uco001m1.220", "ucm001m1.110", "uco001m1.220"]))
    # ML (fora do robô): o Painel mostra bloqueado, então avisa
    db.add_all(_pedido("311880", ["dg1021.pi"], loja=ML))
    # fora do Painel bloqueado: mais de 7 dias, "erro" (não pendente), Em andamento
    db.add_all(
        _pedido("311881", ["dg1021.pi"], loja=ML, data=datetime.now(UTC) - timedelta(days=9))
    )
    db.add_all(_pedido("311882", ["dg1021.pi"], loja=ML))
    db.add(NfFaturamento(pedido_bling="311882", status_faturamento="erro", erro_faturamento="x"))
    db.add_all(_pedido("311883", ["dg1021.pi"], loja=ML, situacao="15"))
    await db.commit()

    s = await run_auto_enfileirar_nf()
    assert s["segurados_duimp_ncm"] == 2 and s["bloqueados_duimp_ncm"] == 3
    assert s["avisos_duimp_ncm"] == 4
    assert await _na_fila(db) == []
    avisos = await _avisos(db)
    # M-1072: o pedido vai pelo nome da plataforma + o nº de lá; título e chave pelo nº de hoje
    tiktok, ml_nome = nome_da_plataforma("tiktok"), nome_da_plataforma("ml")
    assert [(a.dedupe_key, a.title, a.message) for a in avisos] == [
        (
            "nf_parada:311870:dg1021.pi:ncm",
            "Nota parada: falta o NCM do dg1021.pi",
            f"Pedido {tiktok} MKT-311870: cadastre o NCM no produto (Estoque) para faturar e "
            "mudar a situação. Ele volta sozinho.",
        ),
        (
            "nf_parada:311872:ucm001m1.110:duimp",
            "Nota parada: falta a DUIMP do ucm001m1.110",
            f"Pedido {tiktok} MKT-311872: cadastre a DUIMP no produto (Estoque) para faturar e "
            "mudar a situação. Ele volta sozinho.",
        ),
        (
            "nf_parada:311872:uco001m1.220:duimp+ncm",
            "Nota parada: faltam a DUIMP e o NCM do uco001m1.220",
            f"Pedido {tiktok} MKT-311872: cadastre a DUIMP e o NCM no produto (Estoque) para "
            "faturar e mudar a situação. Ele volta sozinho.",
        ),
        (
            "nf_parada:311880:dg1021.pi:ncm",
            "Nota parada: falta o NCM do dg1021.pi",
            f"Pedido {ml_nome} MKT-311880: cadastre o NCM no produto (Estoque) para faturar e "
            "mudar a situação. Ele volta sozinho.",
        ),
    ]
    ml = avisos[-1]
    assert (ml.severity.value, ml.escopo, ml.equipe, ml.plataforma, ml.conta) == (
        "warning",
        "equipe",
        101,
        "ml",
        "fiore",
    )
    assert ml.integration_id is not None
    assert ml.payload == {
        "origem": "nf_parada_duimp_ncm",
        "pedido_bling": "311880",
        "numeroloja": "MKT-311880",
        "sku": "dg1021.pi",
        "faltas": ["ncm"],
    }
    assert {alertas_cerca.tipo_do_alerta(a.type, a.dedupe_key) for a in avisos} == {"NF"}
    # nada foi marcado em ninguém
    assert set(await _faturamento(db)) == {"311882"}

    # a passada seguinte não repete
    s = await run_auto_enfileirar_nf()
    assert "avisos_duimp_ncm" not in s and len(await _avisos(db)) == 4

    # cadastraram a DUIMP do uco001m1.220: a falta dele mudou (só o NCM) → um aviso novo
    db.add(ProdutoRegra(sku_base="uco001m1.220", duimp_padrao="DUIMP UCO"))
    await db.commit()
    s = await run_auto_enfileirar_nf()
    assert s["avisos_duimp_ncm"] == 1
    novo = [a for a in await _avisos(db) if a.dedupe_key == "nf_parada:311872:uco001m1.220:ncm"]
    assert [a.title for a in novo] == ["Nota parada: falta o NCM do uco001m1.220"]


# ── Enfileirar e Gerar planilha ─────────────────────────────────────────────────


async def test_enfileirar_com_um_todos_e_nenhum_bloqueado_ml(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch
):
    chaves(ncm="ativo")
    prioridade: list[list[str]] = []

    async def _prioridade(_session, numeros):
        prioridade.append(list(numeros))
        return {"adiados": []}

    monkeypatch.setattr(nf_router, "aplicar_prioridade_estoque", _prioridade)
    # 311870 do exemplo: ML fiore, dg1021.pi sem NCM; 311884 Em aberto com "erro"
    db.add_all(_pedido("311870", ["dg1021.pi"], loja=ML) + _pedido("311871", ["ok1.pi"], loja=ML))
    db.add_all(_pedido("311884", ["dg1021.pi"], loja=ML))
    db.add(NfFaturamento(pedido_bling="311884", status_faturamento="erro", erro_faturamento="x"))
    await db.commit()
    auth_as(admin)
    rota = "/api/nf-cadastro/faturamento/enfileirar"

    # com um: só o completo entra; o bloqueado nem passa pela prioridade (que escreve no pedido)
    r = await client.post(rota, json={"numeros": ["311870", "311871"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["pedidos_ok"] == 1
    assert j["pulados"] == [
        {"numero": "311870", "motivo": "falta o NCM do produto dg1021.pi", "bloqueado": True}
    ]
    assert prioridade == [["311871"]]
    assert await _na_fila(db) == ["311871"]
    assert "311870" not in await _faturamento(db)

    # todos: o 422 de hoje, com a lista (o Em aberto com "erro" também é segurado)
    r = await client.post(rota, json={"numeros": ["311870", "311884"]})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "nf_nenhum_pedido_gerado",
        "pulados": [
            {"numero": "311870", "motivo": "falta o NCM do produto dg1021.pi", "bloqueado": True},
            {"numero": "311884", "motivo": "falta o NCM do produto dg1021.pi", "bloqueado": True},
        ],
    }
    assert (await _faturamento(db))["311884"] == ("erro", "x")  # sem marca nova
    assert await _situacoes(db) == dict.fromkeys(["311870", "311871", "311884"], "6")

    # cadastrado o NCM: solta sozinho — nenhum bloqueado, segue como hoje
    db.add(ProdutoRegra(sku_base="dg1021", ncm=NCM_OK))
    await db.commit()
    r = await client.post(rota, json={"numeros": ["311870"]})
    assert r.status_code == 200, r.text
    assert r.json()["pulados"] == [] and r.json()["pedidos_ok"] == 1
    assert await _na_fila(db) == ["311870", "311871"]
    assert await _avisos(db) == []  # o Enfileirar não avisa no sino (a tela mostra os pulados)


async def test_enfileirar_e_planilha_conferem_o_erro_com_falho_que_o_recuperador_devolveria(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    """O Em aberto com "erro" depois de uma importação que falhou (comando falho com tentativa
    sobrando, das últimas 24 h): o clique à mão monta planilha NOVA, então a regra confere —
    segura, sem marca e sem mexer no comando falho (item 3). O robô, o recuperador e o Painel
    seguem contando o falho como vivo: a nova tentativa dele é a mesma planilha, "como hoje"."""
    chaves(ncm="ativo")
    db.add_all(_pedido("311886", ["dg1021.pi"], loja=ML))
    db.add(NfFaturamento(pedido_bling="311886", status_faturamento="erro", erro_faturamento="x"))
    db.add(
        NfCommand(
            faturador_id=cena.id, action="import_avulsa", numeros=["311886"], planilha=b"x",
            nome_arquivo="a.csv", status="failed", attempts=1, source="auto",
            completed_at=datetime.now(UTC) - timedelta(minutes=10),
        )
    )  # fmt: skip
    await db.commit()
    bloqueado = {
        "numero": "311886",
        "motivo": "falta o NCM do produto dg1021.pi",
        "bloqueado": True,
    }
    auth_as(admin)
    for rota in ("enfileirar", "gerar-planilha"):
        r = await client.post(f"/api/nf-cadastro/faturamento/{rota}", json={"numeros": ["311886"]})
        assert r.status_code == 422, (rota, r.text)
        assert r.json()["detail"] == {"code": "nf_nenhum_pedido_gerado", "pulados": [bloqueado]}
    cmds = (
        (await db.execute(select(NfCommand).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    assert [(c.status, c.attempts, c.numeros) for c in cmds] == [("failed", 1, ["311886"])]
    assert (await _faturamento(db))["311886"] == ("erro", "x")
    assert (await _situacoes(db))["311886"] == "6"
    # os caminhos automáticos: o falho com tentativa sobrando ainda é comando vivo
    assert (await regra.avaliar(db, ["311886"], avisar=False)).bloqueados == set()
    assert (await seg.separar(db, ["311886"], avisar=False)).livres == []


async def test_gerar_planilha_pula_o_bloqueado_e_o_cabecalho_cabe_com_muitos(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    chaves(ncm="ativo")
    db.add_all(_pedido("311870", ["dg1021.pi"], loja=ML) + _pedido("311871", ["ok1.pi"], loja=ML))
    await db.commit()
    auth_as(admin)
    rota = "/api/nf-cadastro/faturamento/gerar-planilha"
    bloqueado = {
        "numero": "311870",
        "motivo": "falta o NCM do produto dg1021.pi",
        "bloqueado": True,
    }

    r = await client.post(rota, json={"numeros": ["311870", "311871"]})
    assert r.status_code == 200, r.text
    assert (r.headers["X-Pedidos-Ok"], r.headers["X-Pedidos-Pulados"]) == ("1", "1")
    assert json.loads(base64.b64decode(r.headers["X-Pedidos-Pulados-Detalhe"])) == [bloqueado]
    assert "311870" not in r.content.decode("utf-8", "replace")

    r = await client.post(rota, json={"numeros": ["311870"]})
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "nf_nenhum_pedido_gerado", "pulados": [bloqueado]}

    # muitos: 300 bloqueados e um completo — o cabeçalho cabe e o total segue certo
    await db.execute(
        insert(BlingOrder),
        [
            {
                "bling_id": 5_000_000 + i,
                "numero": str(500000 + i),
                "data": datetime.now(UTC) - timedelta(hours=1),
                "loja": ML,
                "situacao": "6",
                "item_index": 0,
                "item_codigo": "dg1021.pi",
                "item_quantidade": 1,
            }
            for i in range(300)
        ],
    )
    await db.commit()
    r = await client.post(
        rota, json={"numeros": [str(500000 + i) for i in range(300)] + ["311871"]}
    )
    assert r.status_code == 200, r.text
    assert r.headers["X-Pedidos-Pulados"] == "300"
    detalhe = r.headers["X-Pedidos-Pulados-Detalhe"]
    assert len(detalhe) <= nf_router._PULADOS_CABECALHO_MAX
    lista = json.loads(base64.b64decode(detalhe))
    assert lista[0] == {
        "numero": "500000",
        "motivo": "falta o NCM do produto dg1021.pi",
        "bloqueado": True,
    }
    assert lista[-1] == {"numero": "…", "motivo": f"e mais {300 - (len(lista) - 1)}"}
    assert await _faturamento(db) == {} and await _na_fila(db) == []


async def test_falha_na_regra_ninguem_segurado_no_enfileirar_planilha_e_recuperador(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch
):
    auth_as(admin)
    chaves(ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(regra, "ler", _quebra)
    db.add_all(
        _pedido("311870", ["dg1021.pi"], loja=ML) + _pedido("311885", ["dg1021.pi"], loja=ML)
    )
    db.add_all(_pedido("410000", ["dg1021.pi"]))
    db.add(NfFaturamento(pedido_bling="410000", status_faturamento="processando"))
    await db.commit()
    r = await client.post(
        "/api/nf-cadastro/faturamento/gerar-planilha", json={"numeros": ["311870"]}
    )
    assert r.status_code == 200 and r.headers["X-Pedidos-Pulados"] == "0"
    # o aviso por hora ficou gravado (a rota não grava mais nada)
    titulos = (await db.execute(select(Alert.title))).scalars().all()
    assert titulos == ["Conferência da DUIMP e do NCM falhou"]
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["311885"]})
    assert r.status_code == 200 and r.json()["pulados"] == []
    s = await run_recuperar_nf()
    assert s["orfaos_faturamento"] == 1 and "segurados_duimp_ncm" not in s
    assert await _na_fila(db) == ["311885", "410000"]
    assert len((await db.execute(select(Alert.id))).all()) == 1  # até um por hora


# ── recuperador ─────────────────────────────────────────────────────────────────


async def test_orfao_bloqueado_espera_sem_erro_e_sem_tomar_vaga(
    db: AsyncSession, cena, chaves, monkeypatch
):
    chaves(ncm="ativo")
    for i in range(30):
        numero = f"4100{i:02d}"
        db.add_all(_pedido(numero, ["dg1021.pi"]))
        db.add(NfFaturamento(pedido_bling=numero, status_faturamento="processando"))
    db.add_all(_pedido("410099", ["ok1.pi"]))
    db.add(NfFaturamento(pedido_bling="410099", status_faturamento="processando"))
    await db.commit()
    gerados: list[list[str]] = []

    async def _gerar(_session, numeros):
        gerados.append(sorted(numeros))
        return nf_emissao_gerar.ResultadoPorFaturador(blocos=[], pulados=[])

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _gerar)
    s = await run_recuperar_nf()
    # só o completo vai ao gerador; os 30 esperam como estão, sem tomar as vagas
    assert gerados == [["410099"]]
    assert s["segurados_duimp_ncm"] == 30 and s["avisos_duimp_ncm"] == 30
    fats = await _faturamento(db)
    assert {n: v for n, v in fats.items() if n != "410099"} == {
        f"4100{i:02d}": ("processando", None) for i in range(30)
    }
    assert await _na_fila(db) == []
    assert len(await _avisos(db)) == 30
    # a passada seguinte: os mesmos, sem aviso repetido
    s = await run_recuperar_nf()
    assert s["segurados_duimp_ncm"] == 30 and "avisos_duimp_ncm" not in s


async def test_orfao_com_a_importacao_feita_segue_como_hoje(db: AsyncSession, cena, chaves):
    """Comando com planilha pronta (a importação já fechou): a emissão é encadeada como hoje,
    mesmo com a falta — o pedido já estava na fila quando a regra ligou."""
    chaves(ncm="ativo")
    up = NfFaturador(
        nome="upseller m302", modo="upseller", nf_cheia=True, sku_fonte="principal",
        nome_fonte="produto", ncm="4202.12.10", ads_power="perfil-58", usuario="u",
        senha_enc=encrypt("s"),
    )  # fmt: skip
    db.add(up)
    await db.flush()
    db.add_all(_pedido("311890", ["dg1021.pi"]))
    db.add(NfFaturamento(pedido_bling="311890", status_faturamento="processando"))
    db.add(
        NfCommand(
            faturador_id=up.id, action="import_avulsa", numeros=["311890"], planilha=b"x",
            nome_arquivo="a.xlsx", status="done", attempts=1, source="auto",
            completed_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )  # fmt: skip
    await db.commit()
    s = await run_recuperar_nf()
    assert s["orfaos_faturamento"] == 1 and "segurados_duimp_ncm" not in s
    acoes = (
        (await db.execute(select(NfCommand.action).where(NfCommand.status == "pending")))
        .scalars()
        .all()
    )
    assert acoes == ["emitir_nf_upseller"]


async def _envelhecer(db: AsyncSession, numero: str, dias: int) -> None:
    """A marca 'processando' do pedido ficou há `dias` dias (o `updated_at` não anda enquanto o
    órfão espera sem marca)."""
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == numero)
        .values(updated_at=datetime.now(UTC) - timedelta(days=dias))
    )
    await db.commit()


async def test_orfao_segurado_continua_conferido_depois_dos_7_dias_e_volta_sozinho(
    db: AsyncSession, cena, chaves, monkeypatch
):
    """O órfão que o recuperador segurou não sai da conferência quando passa da janela de 7 dias
    dos órfãos: continua esperando como está (sem erro, sem aviso repetido, sem vaga) e, cadastrado
    o NCM, volta sozinho ao gerador — "Ele volta sozinho". O órfão antigo que ele nunca segurou
    (sem o aviso, ou com um aviso de ANTES da marca 'processando') continua de fora, como hoje; o
    segurado que saiu do Em aberto não volta ao gerador."""
    chaves(ncm="ativo")
    gerados: list[list[str]] = []

    async def _gerar(_session, numeros):
        gerados.append(sorted(numeros))
        return nf_emissao_gerar.ResultadoPorFaturador(blocos=[], pulados=[])

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _gerar)
    # 412001: sem NCM, órfão há 6 dias (dentro da janela); 412002: idem, depois sai do Em aberto
    for numero in ("412001", "412002"):
        db.add_all(_pedido(numero, ["dg1021.pi"]))
        db.add(NfFaturamento(pedido_bling=numero, status_faturamento="processando"))
    # 412003: completo, órfão antigo (8 dias) que o recuperador nunca segurou — fora, como hoje
    db.add_all(_pedido("412003", ["ok1.pi"]))
    db.add(NfFaturamento(pedido_bling="412003", status_faturamento="processando"))
    # 412004: completo, 8 dias, com um aviso do robô de ANTES da marca 'processando' — fora
    db.add_all(_pedido("412004", ["ok1.pi"]))
    db.add(NfFaturamento(pedido_bling="412004", status_faturamento="processando"))
    db.add(
        Alert(
            type=AlertType.GENERIC,
            severity=AlertSeverity.WARNING,
            title="Nota parada: falta o NCM do ok1.pi",
            message="x",
            payload={"origem": seg.ORIGEM},
            dedupe_key="nf_parada:412004:ok1.pi:ncm",
            created_at=datetime.now(UTC) - timedelta(days=10),
        )
    )
    await db.commit()
    for numero in ("412001", "412002"):
        await _envelhecer(db, numero, 6)
    for numero in ("412003", "412004"):
        await _envelhecer(db, numero, 8)

    s = await run_recuperar_nf()
    assert gerados == [] and s["segurados_duimp_ncm"] == 2 and s["avisos_duimp_ncm"] == 2

    # passaram da janela de 7 dias: seguem conferidos e esperando, sem aviso repetido
    for numero in ("412001", "412002"):
        await _envelhecer(db, numero, 8)
    s = await run_recuperar_nf()
    assert gerados == [] and s["segurados_duimp_ncm"] == 2 and "avisos_duimp_ncm" not in s
    assert len(await _avisos(db)) == 3  # os 2 do recuperador e o antigo do 412004
    fats = await _faturamento(db)
    assert {n: fats[n] for n in ("412001", "412002")} == {
        "412001": ("processando", None),
        "412002": ("processando", None),
    }

    # o 412002 saiu do Em aberto (cancelado): não volta ao gerador; cadastrado o NCM, o 412001 volta
    await db.execute(update(BlingOrder).where(BlingOrder.numero == "412002").values(situacao="12"))
    db.add(ProdutoRegra(sku_base="dg1021", ncm=NCM_OK))
    await db.commit()
    s = await run_recuperar_nf()
    assert gerados == [["412001"]]
    assert "segurados_duimp_ncm" not in s and s["soltos_fora_da_janela_duimp_ncm"] == 1
    assert (await _faturamento(db))["412002"] == ("processando", None)
    assert (await _situacoes(db))["412002"] == "12"


async def test_orfao_antigo_segurado_falha_na_regra_nao_volta_ao_gerador(
    db: AsyncSession, cena, chaves, monkeypatch
):
    """Falha ao ler a regra: ninguém é segurado — e o órfão que já tinha passado da janela fica
    como os órfãos antigos de hoje (não é solto às cegas)."""
    chaves(ncm="ativo")
    gerados: list[list[str]] = []

    async def _gerar(_session, numeros):
        gerados.append(sorted(numeros))
        return nf_emissao_gerar.ResultadoPorFaturador(blocos=[], pulados=[])

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _gerar)
    db.add_all(_pedido("412011", ["dg1021.pi"]))
    db.add(NfFaturamento(pedido_bling="412011", status_faturamento="processando"))
    await db.commit()
    s = await run_recuperar_nf()
    assert gerados == [] and s["segurados_duimp_ncm"] == 1
    await _envelhecer(db, "412011", 8)

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(regra, "ler", _quebra)
    s = await run_recuperar_nf()
    assert gerados == [] and "segurados_duimp_ncm" not in s
    assert (await _faturamento(db))["412011"] == ("processando", None)


# ── Painel ──────────────────────────────────────────────────────────────────────


async def test_painel_bloqueio_calculado_na_leitura(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch
):
    chaves(duimp="observar", ncm="ativo")
    db.add_all(_pedido("311870", ["dg1021.pi"], loja=ML))  # NCM em ativo
    db.add_all(_pedido("311873", ["ucm001m1.110"], loja=ML))  # DUIMP em observar
    db.add_all(_pedido("311871", ["ok1.pi"], loja=ML))  # completo
    db.add_all(_pedido("311874", ["dg1021.pi"], loja=ML))  # "erro": não é pendente
    db.add(NfFaturamento(pedido_bling="311874", status_faturamento="erro", erro_faturamento="x"))
    db.add_all(_pedido("311875", ["dg1021.pi"], loja=ML, situacao="15"))  # não é Em aberto
    db.add_all(_pedido("311876", ["dg1021.pi"], loja=ML))  # com nota
    db.add(NfNota(chave="3" * 44, numero="76", pedido_bling="311876", xml=b"<x/>"))
    await db.commit()
    auth_as(admin)

    r = await client.get(_PAINEL, params={"limit": 2000})
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert {n: x["bloqueio"] for n, x in linhas.items()} == {
        "311870": {"modo": "ativo", "texto": "Falta o NCM: dg1021.pi", "skus": ["dg1021.pi"]},
        "311873": {
            "modo": "observar",
            "texto": "Falta a DUIMP: ucm001m1.110",
            "skus": ["ucm001m1.110"],
        },
        "311871": None,
        "311874": None,
        "311875": None,
        "311876": None,
    }
    # sem gravar: nem sino, nem marca
    assert await _avisos(db) == []
    assert set(await _faturamento(db)) == {"311874"}

    # falha ao ler: bloqueio null em todas e nada no sino (o GET não grava)
    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(regra, "ler", _quebra)
    r = await client.get(_PAINEL, params={"limit": 2000})
    assert r.status_code == 200
    assert {x["bloqueio"] for x in r.json()} == {None}
    assert (await db.execute(select(func.count()).select_from(Alert))).scalar() == 0


async def test_painel_o_tempo_consultas_fixas_com_muitos_pedidos(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    chaves(duimp="ativo", ncm="ativo")
    mistura = ["dg1021.pi", "ok1.pi", "ucm001m1.110", "uco001m1.220"]

    async def _semear(de: int, ate: int) -> None:
        await db.execute(
            insert(BlingOrder),
            [
                {
                    "bling_id": 6_000_000 + i,
                    "numero": str(600000 + i),
                    "data": datetime.now(UTC) - timedelta(hours=1),
                    "loja": ML,
                    "situacao": "6",
                    "item_index": 0,
                    "item_codigo": mistura[i % len(mistura)],
                    "item_quantidade": 1,
                }
                for i in range(de, ate)
            ],
        )
        await db.commit()

    auth_as(admin)
    await _semear(0, 4)
    with _Contador() as c_poucos:
        r = await client.get(_PAINEL, params={"limit": 2000})
    assert sum(1 for x in r.json() if x["bloqueio"]) == 3
    await _semear(4, 1600)
    t0 = time.perf_counter()
    with _Contador() as c_muitos:
        r = await client.get(_PAINEL, params={"limit": 2000})
    tempo = time.perf_counter() - t0
    assert r.status_code == 200 and len(r.json()) == 1600
    assert sum(1 for x in r.json() if x["bloqueio"]) == 1200
    # o mesmo número de consultas com 4 ou 1.600 pedidos (nenhuma por linha) e rápido
    assert c_poucos.n == c_muitos.n, (c_poucos.n, c_muitos.n)
    assert tempo < 5, tempo


# ── observar em todos os caminhos ───────────────────────────────────────────────


async def test_observar_so_aparece_no_painel(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    chaves(duimp="observar", ncm="observar")
    db.add_all(
        _pedido("311870", ["dg1021.pi"], loja=ML) + _pedido("311877", ["dg1021.pi"], loja=ML)
    )
    await db.commit()
    auth_as(admin)
    r = await client.post(
        "/api/nf-cadastro/faturamento/gerar-planilha", json={"numeros": ["311870"]}
    )
    assert r.status_code == 200 and r.headers["X-Pedidos-Pulados"] == "0"
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["311877"]})
    assert r.status_code == 200 and r.json()["pulados"] == []
    db.add_all(_pedido("311878", ["dg1021.pi"], loja=ML))
    await db.commit()
    linhas = {x["pedido_bling"]: x for x in (await client.get(_PAINEL)).json()}
    assert linhas["311878"]["bloqueio"] == {
        "modo": "observar",
        "texto": "Falta o NCM: dg1021.pi",
        "skus": ["dg1021.pi"],
    }
    assert linhas["311877"]["bloqueio"] is None  # já na fila (processando)
    assert await _avisos(db) == []


async def test_nada_muda_situacao_nem_status_dos_segurados(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    """Uma volta inteira em "ativo" (robô, recuperador, Enfileirar, planilha e Painel): o
    segurado não muda de situação nem ganha status — só o aviso no sino."""
    chaves(duimp="ativo", ncm="ativo")
    db.add_all(_pedido("311870", ["dg1021.pi"]) + _pedido("311880", ["uco001m1.220"], loja=ML))
    await db.commit()
    antes = await _situacoes(db)
    await run_auto_enfileirar_nf()
    await run_recuperar_nf()
    auth_as(admin)
    for rota in ("enfileirar", "gerar-planilha"):
        r = await client.post(
            f"/api/nf-cadastro/faturamento/{rota}", json={"numeros": ["311870", "311880"]}
        )
        assert r.status_code == 422
    assert (await client.get(_PAINEL)).status_code == 200
    assert await _situacoes(db) == antes == {"311870": "6", "311880": "6"}
    assert await _faturamento(db) == {} and await _na_fila(db) == []
    assert len(await _avisos(db)) == 2
