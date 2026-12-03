"""M-305 (02/12/2026): a escolha "NCM do produto" (M-278) com o bloqueio do NCM (M-301/M-302).

Pedido do dono: "Se estiver sem um NCM, bloqueie o faturamento e a troca de situação e avise ao
emissor que está faltando o número do NCM para cadastrar o produto." Aqui NÃO há trava nova: quem
segura é a da M-302 (services/nf_segurar_duimp_ncm) e o NCM da linha segue o da M-278
(services/nf_ncm). Estes testes provam que as duas, juntas, fazem o que o pedido diz:

- bloqueio ligado = nf_exigir_ncm em "ativo" com 300+ produtos com NCM. "desligado", "observar",
  "ativo" com 299 e falha ao ler = desligado: a nota sai como na M-278, letra por letra (NCM de cada
  linha, os avisos "[código] sem NCM no produto: saiu com o NCM padrão.") e ninguém é pulado;
- ligado: o simples sem NCM não chega à emissão (pulado {numero, motivo, bloqueado: true}, o motivo
  que a faixa do Painel completa: "1 pedido não entrou na fila. 311870: falta o NCM do produto
  dg1021.pi. Cadastre no produto (Estoque) para faturar.") e o aviso da M-278 dele NÃO sai — nem no
  Enfileirar, nem no Gerar planilha, nem no robô; no lugar, o sino da M-302;
- kit: a nota leva o NCM do próprio kit; em branco, o padrão com o aviso; nunca o da peça. Só segura
  kit sem NCM próprio com peça sem NCM (sem composição e sem "+" = simples). Cadastrar a peça libera
  o pedido e não muda o NCM da nota do kit;
- pedido que a regra não segura (já na fila, com etiqueta, fora de Em aberto, item sem código,
  código fora do Estoque): como a M-278;
- as outras opções da "NCM da nota": o bloqueio não olha a escolha, a nota delas não muda; a
  conferência em Excel ("NCM que sairia") não olha o bloqueio.
Só dados FALSOS; nenhuma rede, nenhuma nota de verdade, nada no Bling.
"""

from __future__ import annotations

import base64
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import delete, event, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    Alert,
    BlingKitComponent,
    BlingOrder,
    NfCommand,
    NfFaturador,
    NfFaturamento,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import nf_auto_enfileirar, nf_emissao_gerar, nf_ncm
from app.services import nf_falta_duimp_ncm as regra
from app.services import nf_segurar_duimp_ncm as seg
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from tests.conftest import _test_engine

PADRAO = "4202.12.10"
NCM_OK = "85171300"
_ENFILEIRAR = "/api/nf-cadastro/faturamento/enfileirar"
_PLANILHA = "/api/nf-cadastro/faturamento/gerar-planilha"
_BID = {"b002.12.18": 930501, "b002.12": 930502, "b002.18": 930503}

# sku → formato ('E' = kit); o NCM vem de _NCM (pela chave sem a tag)
_PRODUTOS = {
    "dg054.ci": None,  # com NCM (o exemplo: 8517.13.00)
    "dg1021.pi": None,  # Avulso sem NCM (o exemplo: 311870)
    "uaf001m1.110": None,  # sem NCM (dois produtos)
    "dg115.sp": None,
    "a003.sp": None,
    "a004.sp": None,
    "dg115.sp+a003.sp+a004.sp": "E",  # peças completas, sem NCM próprio
    "dg120.sp": None,
    "a005.sp": None,  # peça sem NCM
    "dg120.sp+a005.sp": "E",  # NCM próprio (e uma peça sem)
    "dg130.sp": None,
    "dg130.sp+a005.sp": "E",  # sem NCM próprio, com peça sem NCM
    "b002.12.18": "E",  # sem "+": abre pela composição
    "b002.12": None,
    "b002.18": None,  # peça sem NCM
    "b006.12.18": "E",  # sem "+" e sem composição: conta como simples
}
_NCM = {
    "dg054": NCM_OK,
    "dg115": "85171231",  # a peça: nunca vale no kit
    "a003": "85176299",
    "a004": "85176299",
    "dg120": "85171231",
    "dg120+a005": "85176210",  # o NCM do próprio kit
    "dg130": "85171231",
    "b002.12": "42021210",
}

# Os pedidos do cenário (todos Em aberto, loja do faturador "NCM do produto").
_PEDIDOS = {
    "311801": ["dg054.ci"],
    "311870": ["dg1021.pi"],
    "311802": ["dg115.sp+a003.sp+a004.sp"],
    "311803": ["dg120.sp+a005.sp"],
    "311804": ["dg130.sp+a005.sp"],
    "311805": ["b002.12.18"],
    "311806": ["b006.12.18"],
    "311807": ["dg1021.pi", "uaf001m1.110"],
}
_TODOS = list(_PEDIDOS)


def _aviso(codigo: str) -> str:
    """O aviso da M-278 (item 6 de lá), letra por letra."""
    return f"{codigo} sem NCM no produto: saiu com o NCM padrão."


# Bloqueio desligado: a M-278 letra por letra — o NCM de cada linha e os avisos.
_NCM_DESLIGADO = {
    "311801": ["8517.13.00"],
    "311870": [PADRAO],
    "311802": [PADRAO],
    "311803": ["8517.62.10"],  # o do kit, nunca o da peça
    "311804": [PADRAO],
    "311805": [PADRAO],
    "311806": [PADRAO],
    "311807": [PADRAO, PADRAO],
}
_AVISOS_DESLIGADO = [
    {"numero": "311870", "motivo": _aviso("dg1021.pi")},
    {"numero": "311802", "motivo": _aviso("dg115.sp+a003.sp+a004.sp")},
    {"numero": "311804", "motivo": _aviso("dg130.sp+a005.sp")},
    {"numero": "311805", "motivo": _aviso("b002.12.18")},
    {"numero": "311806", "motivo": _aviso("b006.12.18")},
    {"numero": "311807", "motivo": _aviso("dg1021.pi")},
    {"numero": "311807", "motivo": _aviso("uaf001m1.110")},
]

# Bloqueio ligado: os pulados (o motivo = o texto longo da M-301) e só os avisos de quem passou.
_PULADOS_ATIVO = [
    {"numero": "311870", "motivo": "falta o NCM do produto dg1021.pi", "bloqueado": True},
    {"numero": "311804", "motivo": "falta o NCM do produto a005.sp", "bloqueado": True},
    {"numero": "311805", "motivo": "falta o NCM do produto b002.18", "bloqueado": True},
    {"numero": "311806", "motivo": "falta o NCM do produto b006.12.18", "bloqueado": True},
    {
        "numero": "311807",
        "motivo": "falta o NCM dos produtos dg1021.pi e uaf001m1.110",
        "bloqueado": True,
    },
]
_BLOQUEADOS = {p["numero"] for p in _PULADOS_ATIVO}
_NCM_ATIVO = {n: v for n, v in _NCM_DESLIGADO.items() if n not in _BLOQUEADOS}
_AVISOS_ATIVO = [{"numero": "311802", "motivo": _aviso("dg115.sp+a003.sp+a004.sp")}]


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


class _FakeRedis:
    """As marcas do robô em memória (um Redis novo por teste)."""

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
    assert falta >= 0
    if falta:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzncm{i:04d}", "ncm": NCM_OK} for i in range(falta)],
        )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, admin: User):
    """Tags, produtos, NCM das chaves, a composição do b002.12.18 e uma loja (TikTok) por escolha
    da "NCM da nota" — todas com o NCM padrão 4202.12.10."""
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".ci", ".pi", ".sp"))
    for sku, formato in _PRODUTOS.items():
        db.add(
            Product(
                user_id=admin.id, sku=sku, name=f"Produto {sku}", stock=1000, formato=formato,
                situacao="A", bling_product_id=_BID.get(sku),
            )
        )  # fmt: skip
    db.add_all(ProdutoRegra(sku_base=b, ncm=n) for b, n in _NCM.items())
    kit = _BID["b002.12.18"]
    db.add_all(
        BlingKitComponent(kit_bling_product_id=kit, component_bling_product_id=_BID[p])
        for p in ("b002.12", "b002.18")
    )
    fats = {
        fonte: NfFaturador(
            nome=f"faturador {fonte or 'padrao'}", modo="bling", nf_cheia=True,
            sku_fonte="principal", nome_fonte="produto", ncm=PADRAO, ncm_fonte=fonte or None,
        )
        for fonte in ("produto", "importacao", "")
    }  # fmt: skip
    db.add_all(fats.values())
    await db.flush()
    lojas = {}
    for i, (fonte, f) in enumerate(fats.items()):
        lojas[fonte] = f"T305{i}"
        db.add(
            StoreInfo(
                user_id=admin.id, platform="tiktok", account_name=f"loja {fonte or 'padrao'}",
                bling_store_id=lojas[fonte], nf_faturador_id=f.id,
            )
        )  # fmt: skip
    await db.commit()
    yield {"fats": fats, "lojas": lojas}
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id.in_(_BID.values()))
    )
    await db.commit()


def _pedido(numero: str, skus: list[str | None], loja: str, *, situacao: str = "6") -> list:
    return [
        BlingOrder(
            bling_id=int(numero) * 10,
            numero=numero,
            numeroloja=f"MKT-{numero}",
            data=datetime.now(UTC) - timedelta(hours=3),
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


async def _pedidos(db: AsyncSession, loja: str, pedidos: dict[str, list[str | None]]) -> None:
    for numero, skus in pedidos.items():
        db.add_all(_pedido(numero, skus, loja))
    await db.commit()


@pytest.fixture
def ncm_das_linhas(monkeypatch) -> dict[str, list[str | None]]:
    """O NCM de cada linha da nota (`NfLinha.ncm`), por pedido, de toda montagem (o gerador de
    verdade, só espiado)."""
    vistos: dict[str, list[str | None]] = {}
    original = nf_emissao_gerar._montar_pedidos

    async def _espiao(session, numeros):
        montados, pulados, fats = await original(session, numeros)
        for m in montados:
            vistos[m.numero] = [ln.ncm for ln in m.linhas]
        return montados, pulados, fats

    monkeypatch.setattr(nf_emissao_gerar, "_montar_pedidos", _espiao)
    return vistos


def _b64(valor: str) -> list:
    return json.loads(base64.b64decode(valor))


async def _alertas(db: AsyncSession) -> list[str]:
    rows = await db.execute(
        select(Alert.title).order_by(Alert.title).execution_options(populate_existing=True)
    )
    return list(rows.scalars().all())


async def _situacoes(db: AsyncSession) -> dict[str, str]:
    return dict((await db.execute(select(BlingOrder.numero, BlingOrder.situacao))).all())


async def _na_fila(db: AsyncSession) -> list[str]:
    cmds = (await db.execute(select(NfCommand).execution_options(populate_existing=True))).scalars()
    return sorted(n for c in cmds for n in c.numeros)


# ── 1. os modos: só "ativo" com 300+ liga o bloqueio ──────────────────────────────


@pytest.mark.parametrize(
    ("modo", "com_ncm", "ligado"),
    [
        ("desligado", 300, False),
        ("observar", 300, False),
        ("valor errado", 300, False),
        ("ativo", 299, False),
        ("falha", 300, False),
        ("ativo", 300, True),
    ],
)
async def test_modos_simples_kits_e_dois_sem_ncm(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch,
    ncm_das_linhas, modo, com_ncm, ligado,
):  # fmt: skip
    """Desligado, observar, valor errado, ativo com 299 e falha ao ler: a nota da M-278 letra por
    letra (Gerar planilha e Enfileirar). Ativo com 300: os sem NCM saem nos pulados, sem o aviso
    da M-278; o resto sai igual."""
    await _encher_ncm(db, com_ncm)
    await _pedidos(db, cena["lojas"]["produto"], _PEDIDOS)
    if modo == "falha":
        chaves(ncm="ativo")

        async def _quebra(*_a, **_k):
            raise RuntimeError("banco fora")

        monkeypatch.setattr(regra, "ler", _quebra)
    else:
        chaves(ncm=modo)
    auth_as(admin)
    pulados = _PULADOS_ATIVO if ligado else []
    avisos = _AVISOS_ATIVO if ligado else _AVISOS_DESLIGADO
    ncm = _NCM_ATIVO if ligado else _NCM_DESLIGADO

    # Gerar planilha: só lê (o aviso por hora da regra é a única gravação)
    r = await client.post(_PLANILHA, json={"numeros": _TODOS})
    assert r.status_code == 200, r.text
    assert r.headers["X-Pedidos-Ok"] == str(len(_TODOS) - len(pulados))
    assert _b64(r.headers["X-Pedidos-Pulados-Detalhe"]) == pulados
    assert _b64(r.headers["X-Pedidos-Avisos-Detalhe"]) == avisos
    assert ncm_das_linhas == ncm
    planilha = r.content.decode("utf-8-sig")
    for n in _TODOS:
        assert (n in planilha) is (n not in _BLOQUEADOS or not ligado), n

    # Enfileirar: os mesmos pulados e avisos; os bloqueados nem entram na fila nem ganham marca
    ncm_das_linhas.clear()
    r = await client.post(_ENFILEIRAR, json={"numeros": _TODOS})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["pulados"] == pulados
    assert j["avisos"] == avisos
    assert j["pedidos_ok"] == len(_TODOS) - len(pulados)
    assert ncm_das_linhas == ncm
    na_fila = await _na_fila(db)
    assert na_fila == sorted(n for n in _TODOS if not (ligado and n in _BLOQUEADOS))
    fat = {f.pedido_bling for f in (await db.execute(select(NfFaturamento))).scalars()}
    assert fat == set(na_fila)
    # nenhum pedido muda de situação
    assert await _situacoes(db) == dict.fromkeys(_TODOS, "6")
    # o sino: o mínimo (299, em "ativo") e a falha avisam, até um por hora
    esperado = {
        ("ativo", 299): ["Só 299 produtos com NCM (mínimo 300)."],
        ("falha", 300): ["Conferência da DUIMP e do NCM falhou"],
    }.get((modo, com_ncm), [])
    assert await _alertas(db) == esperado


async def test_faixa_do_enfileirar_bate_letra_por_letra_com_o_item_5(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User
):
    """Item 5: "1 pedido não entrou na fila. 311870: falta o NCM do produto dg1021.pi. Cadastre no
    produto (Estoque) para faturar." O servidor devolve o pulado; a faixa do Painel
    (pages/nf-faturamento.vue: faixaTitulo + "número: motivo" + faixaFim, M-303) monta a frase.
    Aqui a frase é montada como a faixa monta, a partir da resposta de verdade."""
    await _encher_ncm(db, 300)
    await _pedidos(db, cena["lojas"]["produto"], {"311870": ["dg1021.pi"], "311801": ["dg054.ci"]})
    chaves(ncm="ativo")
    auth_as(admin)
    r = await client.post(_ENFILEIRAR, json={"numeros": ["311870", "311801"]})
    assert r.status_code == 200, r.text
    (p,) = [x for x in r.json()["pulados"] if x.get("bloqueado")]
    frase = (
        f"1 pedido não entrou na fila. {p['numero']}: {p['motivo'].rstrip('.')}. "
        "Cadastre no produto (Estoque) para faturar."
    )
    assert frase == (
        "1 pedido não entrou na fila. 311870: falta o NCM do produto dg1021.pi. Cadastre no "
        "produto (Estoque) para faturar."
    )
    assert r.json()["avisos"] == []  # o aviso da M-278 do bloqueado não sai


# ── 2. desligado: nenhuma consulta a mais ─────────────────────────────────────────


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


async def test_desligado_sem_consulta_a_mais_e_a_regra_nem_roda(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch,
    ncm_das_linhas,
):  # fmt: skip
    """Chaves desligadas (como nascem), com o faturador em "NCM do produto": o Enfileirar e o
    Gerar planilha mandam ao banco o MESMO número de comandos que sem a separação da M-302 (o
    "como hoje"), e a saída é a da M-278."""
    await _encher_ncm(db, 300)
    await _pedidos(db, cena["lojas"]["produto"], _PEDIDOS)
    auth_as(admin)
    real = seg.separar

    async def _hoje(_session, numeros, **_k):
        return seg.Separacao(livres=list(numeros))

    async def _volta() -> tuple[dict[str, int], list]:
        contas: dict[str, int] = {}
        saidas = []
        for rota in (_PLANILHA, _ENFILEIRAR):
            with _Contador() as c:
                r = await client.post(rota, json={"numeros": _TODOS})
            assert r.status_code == 200, r.text
            contas[rota] = c.n
            saidas.append(
                r.json()["avisos"] if rota == _ENFILEIRAR
                else _b64(r.headers["X-Pedidos-Avisos-Detalhe"])
            )  # fmt: skip
        await db.execute(delete(NfCommand))
        await db.execute(delete(NfFaturamento))
        await db.commit()
        return contas, saidas

    monkeypatch.setattr(seg, "separar", _hoje)
    hoje = await _volta()
    monkeypatch.setattr(seg, "separar", real)

    async def _proibida(*_a, **_k):
        raise AssertionError("a regra consultou o banco com o bloqueio desligado")

    for nome in ("avaliar", "ler", "elegiveis", "fontes"):
        monkeypatch.setattr(regra, nome, _proibida)
    assert await _volta() == hoje
    assert hoje[1] == [_AVISOS_DESLIGADO, _AVISOS_DESLIGADO]
    assert ncm_das_linhas == _NCM_DESLIGADO


# ── 3. kit: cadastrar a peça libera, o NCM da nota do kit não muda ────────────────


async def test_cadastrar_a_peca_libera_o_kit_e_a_nota_segue_com_o_padrao(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, ncm_das_linhas
):
    await _encher_ncm(db, 300)
    await _pedidos(db, cena["lojas"]["produto"], {"311804": ["dg130.sp+a005.sp"]})
    chaves(ncm="ativo")
    auth_as(admin)
    r = await client.post(_ENFILEIRAR, json={"numeros": ["311804"]})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "nf_nenhum_pedido_gerado",
        "pulados": [
            {"numero": "311804", "motivo": "falta o NCM do produto a005.sp", "bloqueado": True}
        ],
    }
    assert ncm_das_linhas == {}  # não chegou à emissão

    db.add(ProdutoRegra(sku_base="a005", ncm="85176299"))  # cadastraram a peça
    await db.commit()
    r = await client.post(_ENFILEIRAR, json={"numeros": ["311804"]})
    assert r.status_code == 200, r.text
    assert r.json()["pulados"] == []
    # o NCM da nota do kit não muda: o padrão com o aviso (nunca o da peça)
    assert r.json()["avisos"] == [{"numero": "311804", "motivo": _aviso("dg130.sp+a005.sp")}]
    assert ncm_das_linhas == {"311804": [PADRAO]}


# ── 4. o que a regra não segura: como na M-278 ───────────────────────────────────


async def test_pedido_que_a_regra_nao_segura_sai_como_na_m278(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, ncm_das_linhas
):
    """Item 7, com o bloqueio ligado: já na fila, com etiqueta, fora de Em aberto, item sem código
    e código fora do Estoque — entram, com o NCM padrão e o aviso da M-278."""
    await _encher_ncm(db, 300)
    loja = cena["lojas"]["produto"]
    db.add_all(_pedido("311820", ["dg1021.pi"], loja))  # já na fila
    db.add(
        NfCommand(
            faturador_id=cena["fats"]["produto"].id, action="import_avulsa", numeros=["311820"],
            planilha=b"x", nome_arquivo="a.csv", status="pending", source="auto",
        )
    )  # fmt: skip
    db.add_all(_pedido("311821", ["dg1021.pi"], loja))  # com etiqueta
    db.add(NfFaturamento(pedido_bling="311821", status_etiqueta="ok"))
    db.add_all(_pedido("311822", ["dg1021.pi"], loja, situacao="15"))  # fora de Em aberto
    db.add_all(_pedido("311823", ["dg054.ci", ""], loja))  # item sem código
    db.add_all(_pedido("311824", ["zz999.ci"], loja))  # código fora do Estoque
    await db.commit()
    chaves(ncm="ativo")
    auth_as(admin)
    numeros = ["311820", "311821", "311822", "311823", "311824"]
    r = await client.post(_ENFILEIRAR, json={"numeros": numeros})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["pulados"] == [] and j["pedidos_ok"] == 5
    assert j["avisos"] == [
        {"numero": "311820", "motivo": _aviso("dg1021.pi")},
        {"numero": "311821", "motivo": _aviso("dg1021.pi")},
        {"numero": "311822", "motivo": _aviso("dg1021.pi")},
        {"numero": "311823", "motivo": nf_ncm.aviso("", PADRAO)},  # o "—" da M-278
        {"numero": "311824", "motivo": _aviso("zz999.ci")},
    ]
    assert ncm_das_linhas == {
        "311820": [PADRAO],
        "311821": [PADRAO],
        "311822": [PADRAO],
        "311823": ["8517.13.00", PADRAO],
        "311824": [PADRAO],
    }


# ── 5. as outras opções e a conferência em Excel ─────────────────────────────────


@pytest.mark.parametrize("fonte", ["", "importacao"])
async def test_outras_opcoes_o_bloqueio_nao_olha_a_escolha_e_a_nota_nao_muda(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, ncm_das_linhas,
    fonte,
):  # fmt: skip
    """ "NCM padrão (fixo)" e "NCM do produto de importação": desligado, a nota de hoje (o padrão,
    nenhum aviso); ligado, o mesmo pulado (o bloqueio não olha a "NCM da nota") e o resto igual."""
    await _encher_ncm(db, 300)
    await _pedidos(db, cena["lojas"][fonte], {"311870": ["dg1021.pi"], "311801": ["dg054.ci"]})
    auth_as(admin)
    for modo in ("desligado", "ativo"):
        chaves(ncm=modo)
        ncm_das_linhas.clear()
        r = await client.post(_PLANILHA, json={"numeros": ["311870", "311801"]})
        assert r.status_code == 200, r.text
        assert "X-Pedidos-Avisos" not in r.headers
        pulados = _b64(r.headers["X-Pedidos-Pulados-Detalhe"])
        if modo == "ativo":
            assert pulados == [_PULADOS_ATIVO[0]]
            assert ncm_das_linhas == {"311801": [PADRAO]}
        else:
            assert pulados == []
            assert ncm_das_linhas == {"311870": [PADRAO], "311801": [PADRAO]}


async def test_conferencia_excel_nao_olha_o_bloqueio(
    db: AsyncSession, cena, chaves, client: AsyncClient, auth_as, admin: User, monkeypatch
):
    """A conferência do contador ("NCM que sairia") é a mesma com o bloqueio desligado e ligado, e
    não lê a regra."""
    await _encher_ncm(db, 300)
    auth_as(admin)
    rota = f"/api/nf-cadastro/faturadores/{cena['fats']['produto'].id}/conferencia-ncm"

    def _celulas(conteudo: bytes) -> list[tuple]:
        ws = load_workbook(io.BytesIO(conteudo)).active
        return [tuple(c.value for c in linha) for linha in ws.iter_rows()]

    r = await client.get(rota)
    assert r.status_code == 200, r.text
    hoje = _celulas(r.content)
    linhas = {ln[0]: ln for ln in hoje}
    assert linhas["dg1021.pi"][4:] == (PADRAO, "Sem NCM no produto")
    assert linhas["dg130.sp+a005.sp"][4:] == (PADRAO, "Sem NCM no produto")

    async def _proibida(*_a, **_k):
        raise AssertionError("a conferência leu a regra do bloqueio")

    monkeypatch.setattr(regra, "avaliar", _proibida)
    monkeypatch.setattr(regra, "ler", _proibida)
    chaves(ncm="ativo")
    r = await client.get(rota)
    assert r.status_code == 200, r.text
    assert _celulas(r.content) == hoje


# ── 6. o robô: o bloqueado sem o aviso da M-278, só o do bloqueio ────────────────


async def test_robo_bloqueado_sem_o_aviso_da_m278_so_o_sino(db: AsyncSession, cena, chaves):
    await _encher_ncm(db, 300)
    pedidos = {"311870": ["dg1021.pi"], "311802": ["dg115.sp+a003.sp+a004.sp"]}
    await _pedidos(db, cena["lojas"]["produto"], pedidos)
    chaves(ncm="ativo")
    with capture_logs() as logs:
        s = await run_auto_enfileirar_nf()
    assert s["enfileirados"] == 1 and s["segurados_duimp_ncm"] == 1
    assert await _na_fila(db) == ["311802"]
    avisos = [a for e in logs if e["event"] == "nf_auto_enfileirar_avisos" for a in e["avisos"]]
    assert avisos == [{"numero": "311802", "motivo": _aviso("dg115.sp+a003.sp+a004.sp")}]
    assert await _alertas(db) == ["Nota parada: falta o NCM do dg1021.pi"]
    assert (await _situacoes(db))["311870"] == "6"

    # desligado: como a M-278 (o aviso vai ao log), sem sino novo
    chaves(ncm="desligado")
    await db.execute(delete(NfCommand))
    await db.execute(delete(NfFaturamento))
    await db.execute(delete(Alert))
    await db.commit()
    with capture_logs() as logs:
        s = await run_auto_enfileirar_nf()
    assert s["enfileirados"] == 2 and "segurados_duimp_ncm" not in s
    avisos = [a for e in logs if e["event"] == "nf_auto_enfileirar_avisos" for a in e["avisos"]]
    assert sorted(a["numero"] for a in avisos) == ["311802", "311870"]
    assert {"numero": "311870", "motivo": _aviso("dg1021.pi")} in avisos
    assert await _alertas(db) == []
