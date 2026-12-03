"""M-306 (02/12/2026): a rota de leitura do robô da nota do Mercado Livre.

POST /api/nf-bloqueio-robo/consultar (routers/nf_bloqueio_robo; services/nf_bloqueio_robo): até 50
números (51: 422), pelo número do pedido ou pelo do marketplace; por número {numero, achado,
bloqueado, texto}. `bloqueado` só quando a regra única da M-301 (`avaliar`, sem sino) segura AGORA
numa chave em "ativo". Token próprio (NF_BLOQUEIO_ROBO_TOKEN, nasce vazio = 503).

TESTES da M-306 (parte Rota): 3 modos; 299; DUIMP, NCM e os dois; kit; com nota; na fila; fora de
Em aberto; não achado; os dois números; 50 e 51; sem acesso; nada gravado. E: desligado/observar
sem consultar a regra; falha ao ler = false; corpo; resposta sem dado de cliente.
Só dados FALSOS; nenhuma rede, nenhuma nota.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from sqlalchemy import delete, event, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import Settings, get_settings
from app.main import app
from app.models import (
    Alert,
    BlingKitComponent,
    BlingOrder,
    NfCommand,
    NfFaturamento,
    NfNota,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.routers import nf_bloqueio_robo as rota
from app.services import nf_bloqueio_robo as consulta
from app.services import nf_falta_duimp_ncm as regra
from tests.conftest import _test_engine

URL = "/api/nf-bloqueio-robo/consultar"
TOKEN = "token-do-robo-de-teste-" + "a" * 40
NCM_OK = "85171300"
ML_311870 = "2000019939025126"
ML_PAR = "2000000000000777"  # dois pedidos no mesmo número do marketplace

_BID = {"b002.12.18": 930601, "b002.12": 930602, "b002.18": 930603}

# (sku, condição)
_PRODUTOS = [
    ("dg1021.ci", "Avulso"),  # sem NCM; o pedido vem com dg1021.pi (outra tag)
    ("dg054.ci", "Avulso"),  # com NCM
    ("ucm001m1.110", "Novo"),  # com NCM, sem DUIMP
    ("uco001m1.220", "Novo"),  # sem os dois
    ("x100.ci", "Novo"),  # completo
    ("b002.12.18", None),  # kit sem "+" (composição)
    ("b002.12", "Novo"),  # peça completa
    ("b002.18", "Novo"),  # peça sem NCM
]
# chave (código sem a tag) → (DUIMP no produto, NCM)
_REGRAS = {
    "dg054": (None, NCM_OK),
    "ucm001m1.110": (None, NCM_OK),
    "x100": ("DUIMP 26BR0000000100-1", NCM_OK),
    "b002.12": ("DUIMP B002.12", NCM_OK),
    "b002.18": ("DUIMP B002.18", None),
}

# Os pedidos (todos Em aberto, sem nota, sem etiqueta e fora da fila, salvo o que o teste muda).
_PEDIDOS: dict[str, tuple[str, list[str]]] = {
    "311870": (ML_311870, ["dg1021.pi"]),  # falta o NCM
    "311871": ("2000019939025127", ["dg054.ci"]),  # completo
    "311872": ("2000019939025128", ["ucm001m1.110"]),  # falta a DUIMP
    "311873": ("2000019939025129", ["uco001m1.220", "x100.ci"]),  # faltam os dois
    "311874": ("2000019939025130", ["b002.12.18"]),  # kit: falta o NCM de uma peça
    "311878": (ML_PAR, ["dg1021.pi"]),  # mesmo número do marketplace: este falta
    "311879": (ML_PAR, ["dg054.ci"]),  # e este, não
}


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


def _pedido(numero: str, numeroloja: str, skus: list[str], *, situacao: str = "6"):
    return [
        BlingOrder(
            numero=numero,
            numeroloja=numeroloja,
            data=datetime.now(UTC) - timedelta(hours=2),
            loja="L306",
            situacao=situacao,
            item_index=i,
            item_codigo=sku,
            item_descricao=f"Item {sku}",
            item_quantidade=1,
        )
        for i, sku in enumerate(skus)
    ]


async def _encher(db: AsyncSession, *, ncm: int = 300, duimp: int = 300) -> None:
    """Deixa `ncm` produtos com NCM e `duimp` com DUIMP no produto (os mínimos da M-301 e da
    M-308), completando com chaves de enchimento."""
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base.like("zz%")))
    for campo, total, prefixo, valor in (
        (ProdutoRegra.ncm, ncm, "zzncm", {"ncm": NCM_OK}),
        (ProdutoRegra.duimp_padrao, duimp, "zzdui", {"duimp_padrao": "DUIMP ENCHIMENTO"}),
    ):
        tem = await db.scalar(
            select(func.count()).select_from(ProdutoRegra).where(campo.is_not(None))
        )
        falta = total - int(tem or 0)
        assert falta >= 0
        if falta:
            await db.execute(
                insert(ProdutoRegra),
                [{"sku_base": f"{prefixo}{i:04d}", **valor} for i in range(falta)],
            )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, admin: User):
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".ci", ".pi", ".sp"))
    fixas = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(fixas.values())
    await db.flush()
    from app.services.produto_regras import sku_base

    for sku, condicao in _PRODUTOS:
        db.add(
            Product(
                user_id=admin.id,
                sku=sku,
                name=f"Produto {sku}",
                formato="E" if sku == "b002.12.18" else None,
                situacao="A",
                bling_product_id=_BID.get(sku),
            )
        )
        if condicao:
            base = sku_base(sku, [".ci", ".pi", ".sp"])
            db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=fixas[condicao].id))
    db.add_all(ProdutoRegra(sku_base=b, duimp_padrao=d, ncm=n) for b, (d, n) in _REGRAS.items())
    db.add_all(
        BlingKitComponent(
            kit_bling_product_id=_BID["b002.12.18"], component_bling_product_id=_BID[p]
        )
        for p in ("b002.12", "b002.18")
    )
    for numero, (numeroloja, skus) in _PEDIDOS.items():
        db.add_all(_pedido(numero, numeroloja, skus))
    await db.commit()
    await _encher(db)
    yield
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id.in_(list(_BID.values()))
        )
    )
    await db.commit()


@pytest.fixture
def chaves(monkeypatch):
    """As duas chaves da M-301 e o token do robô só neste teste (chaves como nascem)."""

    def _ligar(duimp: str = "desligado", ncm: str = "desligado") -> None:
        monkeypatch.setattr(get_settings(), "nf_exigir_duimp", duimp)
        monkeypatch.setattr(get_settings(), "nf_exigir_ncm", ncm)

    monkeypatch.setattr(get_settings(), "nf_bloqueio_robo_token", TOKEN)
    _ligar()
    return _ligar


async def _consultar(client, pedidos, *, token: str | bytes | None = TOKEN):
    headers = {rota.HEADER_TOKEN: token} if token is not None else {}
    return await client.post(URL, json={"pedidos": pedidos}, headers=headers)


async def _por_numero(client, pedidos) -> dict[str, dict]:
    resp = await _consultar(client, pedidos)
    assert resp.status_code == 200, resp.text
    return {x["numero"]: x for x in resp.json()["pedidos"]}


class _Contador:
    """Conta os comandos SQL mandados ao banco de teste."""

    def __init__(self) -> None:
        self.sqls: list[str] = []

    def _conta(self, _conn, _cursor, statement, *_a, **_k) -> None:
        self.sqls.append(statement)

    def __enter__(self):
        event.listen(_test_engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", self._conta)


def _sim(texto: str | None) -> dict:
    return {"achado": True, "bloqueado": True, "texto": texto}


_NAO = {"achado": True, "bloqueado": False, "texto": None}


def _sem_numero(x: dict) -> dict:
    return {k: v for k, v in x.items() if k != "numero"}


# ── a rota e o acesso ───────────────────────────────────────────────────────────


def test_token_nasce_vazio_e_a_rota_tem_a_trava():
    assert Settings.model_fields["nf_bloqueio_robo_token"].default == ""
    assert rota.ENDERECO == URL
    rotas = [
        r for r in app.routes if isinstance(r, APIRoute) and r.endpoint.__module__ == rota.__name__
    ]
    assert [(r.path, sorted(r.methods)) for r in rotas] == [(URL, ["POST"])]
    assert rota._robo_autorizado in [d.call for d in rotas[0].dependant.dependencies]


async def test_sem_token_no_env_a_rota_recusa(db: AsyncSession, client, monkeypatch):
    """Vazio (como nasce) = 503, com ou sem cabeçalho — e nenhuma consulta ao banco."""
    for vazio in ("", "   "):
        monkeypatch.setattr(get_settings(), "nf_bloqueio_robo_token", vazio)
        with _Contador() as c:
            for token in (None, "", "qualquer", vazio):
                resp = await _consultar(client, ["311870"], token=token)
                assert resp.status_code == 503
                assert resp.json()["detail"] == {"code": "nf_bloqueio_robo_desligado"}
                assert resp.headers["cache-control"] == "no-store"
        assert c.sqls == []


async def test_sem_acesso_403_antes_de_ler_o_corpo(db: AsyncSession, client, chaves):
    with _Contador() as c:
        for token in (None, "", "errado", TOKEN[:-1], TOKEN + "x", "çãõ-não-ascii".encode()):
            resp = await _consultar(client, ["311870"], token=token)
            assert resp.status_code == 403, token
            assert resp.json()["detail"] == {"code": "nf_bloqueio_robo_sem_acesso"}
        # o corpo errado sem token: 403 (o corpo nem é lido), não 422
        resp = await client.post(
            URL, content=b"{nada", headers={"content-type": "application/json"}
        )
        assert resp.status_code == 403
        # outro token do sistema não serve aqui
        resp = await client.post(URL, json={"pedidos": ["1"]}, headers={"X-Agent-Token": TOKEN})
        assert resp.status_code == 403
    assert c.sqls == []


async def test_corpo_invalido_grande_e_numero_comprido(db: AsyncSession, client, chaves):
    h = {rota.HEADER_TOKEN: TOKEN, "content-type": "application/json"}
    resp = await client.post(URL, content=b'{"pedidos": "311870-segredo"}', headers=h)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "corpo_invalido"
    assert "segredo" not in resp.text  # o erro diz o campo e o tipo, nunca o valor
    resp = await client.post(URL, content=b"{nada", headers=h)
    assert resp.status_code == 422
    resp = await _consultar(client, ["9" * 65])
    assert resp.status_code == 422
    assert resp.json()["detail"]["erros"][0]["campo"] == "pedidos.0"
    resp = await client.post(URL, content=b" " * (rota.CORPO_MAX_BYTES + 1), headers=h)
    assert resp.status_code == 413
    # sem a lista: nada a responder
    resp = await client.post(URL, json={}, headers=h)
    assert resp.status_code == 200 and resp.json() == {"pedidos": []}


# ── desligado e observar: false, sem consultar a regra ─────────────────────────


@pytest.mark.parametrize(
    ("duimp", "ncm"),
    [
        ("desligado", "desligado"),
        ("observar", "observar"),
        ("observar", "desligado"),
        ("desligado", "observar"),
        ("errado", "ATIVADO"),
    ],
)
async def test_desligado_e_observar_false_sem_consultar_a_regra(
    db: AsyncSession, cena, client, chaves, monkeypatch, duimp, ncm
):
    chaves(duimp=duimp, ncm=ncm)

    async def _nao_pode(*_a, **_k):
        raise AssertionError("consultou a regra com as chaves fora de 'ativo'")

    monkeypatch.setattr(regra, "avaliar", _nao_pode)
    pedidos = [*_PEDIDOS, ML_311870, "999999"]
    with _Contador() as c:
        res = await _por_numero(client, pedidos)
    for n in _PEDIDOS:
        assert _sem_numero(res[n]) == _NAO
    assert _sem_numero(res[ML_311870]) == _NAO
    assert res["999999"] == {"numero": "999999", "achado": False, "bloqueado": False, "texto": None}
    # só a busca dos números (e os dois SET da transação somente-leitura)
    consultas = [s for s in c.sqls if not s.lstrip().upper().startswith("SET ")]
    assert len(consultas) == 1 and "bling_orders" in consultas[0]
    for tabela in ("produto_regras", "products", "nf_command", "nf_nota", "alerts"):
        assert tabela not in consultas[0]


# ── ativo: DUIMP, NCM e os dois; kit; observar ao lado ─────────────────────────


async def test_os_tres_modos_duimp_ncm_e_os_dois(db: AsyncSession, cena, client, chaves):
    pedidos = list(_PEDIDOS)
    # só o NCM em ativo
    chaves(duimp="desligado", ncm="ativo")
    res = await _por_numero(client, pedidos)
    assert _sem_numero(res["311870"]) == _sim("Falta o NCM: dg1021.pi")
    assert _sem_numero(res["311871"]) == _NAO
    assert _sem_numero(res["311872"]) == _NAO  # só a DUIMP falta: chave desligada
    assert _sem_numero(res["311873"]) == _sim("Falta o NCM: uco001m1.220")
    assert _sem_numero(res["311874"]) == _sim("Falta o NCM: b002.18")  # kit pelas peças
    # só a DUIMP em ativo
    chaves(duimp="ativo", ncm="desligado")
    res = await _por_numero(client, pedidos)
    assert _sem_numero(res["311870"]) == _NAO  # Avulso: a DUIMP não conta
    assert _sem_numero(res["311872"]) == _sim("Falta a DUIMP: ucm001m1.110")
    assert _sem_numero(res["311873"]) == _sim("Falta a DUIMP: uco001m1.220")
    assert _sem_numero(res["311874"]) == _NAO  # as peças têm DUIMP
    # as duas em ativo
    chaves(duimp="ativo", ncm="ativo")
    res = await _por_numero(client, pedidos)
    assert _sem_numero(res["311873"]) == _sim("Faltam a DUIMP e o NCM: uco001m1.220")
    assert _sem_numero(res["311870"]) == _sim("Falta o NCM: dg1021.pi")
    assert _sem_numero(res["311872"]) == _sim("Falta a DUIMP: ucm001m1.110")
    assert _sem_numero(res["311871"]) == _NAO
    # DUIMP em ativo e NCM em observar: o NCM não segura nem entra no texto
    chaves(duimp="ativo", ncm="observar")
    res = await _por_numero(client, pedidos)
    assert _sem_numero(res["311870"]) == _NAO
    assert _sem_numero(res["311873"]) == _sim("Falta a DUIMP: uco001m1.220")


async def test_ncm_com_299_produtos_false_e_com_300_true(db: AsyncSession, cena, client, chaves):
    chaves(duimp="desligado", ncm="ativo")
    await _encher(db, ncm=299)
    res = await _por_numero(client, ["311870"])
    assert _sem_numero(res["311870"]) == _NAO
    await _encher(db, ncm=300)
    res = await _por_numero(client, ["311870"])
    assert _sem_numero(res["311870"]) == _sim("Falta o NCM: dg1021.pi")
    # nada foi ao sino (nem o "Só N produtos com NCM", que a passada do robô da NF manda)
    assert (await db.execute(select(func.count()).select_from(Alert))).scalar() == 0


async def test_duimp_com_299_produtos_false_quando_a_m308_estiver_no_codigo(
    db: AsyncSession, cena, client, chaves
):
    """M-308, item 3: o mínimo da DUIMP "entra também na M-306" — pela própria `avaliar`."""
    if not hasattr(regra, "MINIMO_PRODUTOS_COM_DUIMP"):
        pytest.skip("o mínimo da DUIMP (M-308) ainda não está na regra")
    chaves(duimp="ativo", ncm="desligado")
    await _encher(db, duimp=299)
    res = await _por_numero(client, ["311872"])
    assert _sem_numero(res["311872"]) == _NAO
    await _encher(db, duimp=300)
    res = await _por_numero(client, ["311872"])
    assert _sem_numero(res["311872"]) == _sim("Falta a DUIMP: ucm001m1.110")


# ── só o que a regra segura AGORA: com nota, na fila, etiqueta, fora de Em aberto ─


async def test_com_nota_na_fila_com_etiqueta_e_fora_de_em_aberto_false(
    db: AsyncSession, cena, client, chaves
):
    chaves(duimp="ativo", ncm="ativo")
    extras = {
        "311880": "com nota",
        "311881": "na fila (pendente)",
        "311882": "na fila (falho que o recuperador ainda devolve)",
        "311883": "com etiqueta",
        "311884": "nota ok no faturamento",
        "311885": "Em andamento",
        "311886": "erro no faturamento (a regra confere)",
    }
    for n in extras:
        db.add_all(
            _pedido(n, f"20000199390{n}", ["dg1021.pi"], situacao="15" if n == "311885" else "6")
        )
    agora = datetime.now(UTC)
    db.add(NfNota(chave="3" * 44, numero="1", pedido_bling="311880", xml=b"<x/>"))
    db.add_all(
        [
            NfCommand(numeros=["311881"], planilha=b"x", nome_arquivo="p.csv", status="pending"),
            NfCommand(
                numeros=["311882"],
                planilha=b"x",
                nome_arquivo="p.csv",
                status="failed",
                attempts=1,
                completed_at=agora,
            ),
            NfFaturamento(pedido_bling="311883", status_etiqueta="processando"),
            NfFaturamento(pedido_bling="311884", status_faturamento="ok"),
            NfFaturamento(pedido_bling="311886", status_faturamento="erro"),
        ]
    )
    await db.commit()
    res = await _por_numero(client, list(extras))
    for n in ("311880", "311881", "311882", "311883", "311884", "311885"):
        assert _sem_numero(res[n]) == _NAO, extras[n]
    assert _sem_numero(res["311886"]) == _sim("Falta o NCM: dg1021.pi")


# ── os números: o do pedido, o do marketplace, o par, o não achado ──────────────


async def test_os_dois_numeros_o_par_e_o_nao_achado(db: AsyncSession, cena, client, chaves):
    chaves(duimp="desligado", ncm="ativo")
    db.add_all(_pedido("311890", "2000019939025190", ["dg1021.pi"], situacao="excluido"))
    await db.commit()
    resp = await _consultar(
        client,
        [ML_311870, "311870", " 311870 ", ML_PAR, "311879", "311878", "999999", "", "311890"],
    )
    assert resp.status_code == 200
    lista = resp.json()["pedidos"]
    # um item por número recebido, na ordem e como veio
    assert [x["numero"] for x in lista] == [
        ML_311870,
        "311870",
        " 311870 ",
        ML_PAR,
        "311879",
        "311878",
        "999999",
        "",
        "311890",
    ]
    bloqueio = _sim("Falta o NCM: dg1021.pi")
    assert [_sem_numero(x) for x in lista] == [
        bloqueio,  # pelo número do marketplace
        bloqueio,  # pelo número do pedido
        bloqueio,  # com espaço em volta
        bloqueio,  # dois pedidos no mesmo número: um deles está
        _NAO,  # o outro do par, sozinho
        bloqueio,
        {"achado": False, "bloqueado": False, "texto": None},
        {"achado": False, "bloqueado": False, "texto": None},
        {"achado": False, "bloqueado": False, "texto": None},  # excluído não conta
    ]
    # o número em JSON (sem aspas) vale o mesmo
    resp = await client.post(
        URL, json={"pedidos": [311870, int(ML_311870)]}, headers={rota.HEADER_TOKEN: TOKEN}
    )
    assert [(x["numero"], x["bloqueado"]) for x in resp.json()["pedidos"]] == [
        ("311870", True),
        (ML_311870, True),
    ]


async def test_par_com_os_dois_bloqueados_junta_o_texto(db: AsyncSession, cena, client, chaves):
    chaves(duimp="ativo", ncm="ativo")
    db.add_all(_pedido("311891", ML_PAR, ["ucm001m1.110"]))
    await db.commit()
    res = await _por_numero(client, [ML_PAR])
    assert _sem_numero(res[ML_PAR]) == _sim("Falta a DUIMP: ucm001m1.110, falta o NCM: dg1021.pi")


# ── 50 e 51 ─────────────────────────────────────────────────────────────────────


async def test_50_numa_consulta_e_51_e_422(db: AsyncSession, cena, client, chaves):
    chaves(duimp="ativo", ncm="ativo")
    cinquenta = [*_PEDIDOS, ML_311870] + [f"88{i:04d}" for i in range(50 - len(_PEDIDOS) - 1)]
    assert len(cinquenta) == 50
    with _Contador() as c50:
        resp = await _consultar(client, cinquenta)
    assert resp.status_code == 200
    lista = resp.json()["pedidos"]
    assert len(lista) == 50 and [x["numero"] for x in lista] == cinquenta
    assert sum(x["bloqueado"] for x in lista) == 6  # 311870 (2×), 311872, 311873, 311874, 311878
    with _Contador() as c7:
        await _consultar(client, list(_PEDIDOS))
    assert len(c50.sqls) == len(c7.sqls)  # em lote: as mesmas consultas para 7 ou 50
    with _Contador() as c51:
        resp = await _consultar(client, [*cinquenta, "1"])
    assert resp.status_code == 422
    assert resp.json()["detail"] == {
        "code": "nf_bloqueio_robo_pedidos_demais",
        "maximo": 50,
        "recebidos": 51,
    }
    assert c51.sqls == []


# ── falha: ninguém é segurado ───────────────────────────────────────────────────


async def test_falha_ao_ler_a_regra_e_false_sem_sino(
    db: AsyncSession, cena, client, chaves, monkeypatch
):
    chaves(duimp="ativo", ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(regra, "ler", _quebra)
    res = await _por_numero(client, list(_PEDIDOS))
    for n in _PEDIDOS:
        assert _sem_numero(res[n]) == _NAO
    assert (await db.execute(select(func.count()).select_from(Alert))).scalar() == 0


async def test_fonte_vazia_e_false(db: AsyncSession, cena, client, chaves):
    chaves(duimp="desligado", ncm="ativo")
    await db.execute(delete(BlingKitComponent))  # a composição toda vazia (M-301, item 9)
    await db.commit()
    res = await _por_numero(client, ["311870"])
    assert _sem_numero(res["311870"]) == _NAO


async def test_erro_na_busca_dos_numeros_503(db: AsyncSession, cena, client, chaves, monkeypatch):
    chaves(duimp="ativo", ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora com dado 311870")

    monkeypatch.setattr(consulta, "numeros_do_davinci", _quebra)
    with capture_logs() as logs:
        resp = await _consultar(client, ["311870"])
    assert resp.status_code == 503
    assert resp.json()["detail"] == {"code": "nf_bloqueio_robo_falhou"}
    assert "311870" not in resp.text
    assert any(
        e["event"] == "nf_bloqueio_robo_falhou" and e["erro"] == "RuntimeError" for e in logs
    )


# ── nada gravado, só leitura, sem dado de cliente ───────────────────────────────


async def _fotografia(db: AsyncSession) -> list:
    out = []
    for sql in (
        "SELECT count(*) FROM alerts",
        "SELECT count(*), max(updated_at) FROM nf_faturamento",
        "SELECT count(*) FROM nf_command",
        "SELECT count(*), max(updated_at) FROM nf_nota",
        "SELECT count(*), max(updated_at), string_agg(situacao, ',' ORDER BY numero, item_index)"
        " FROM bling_orders",
        "SELECT count(*), md5(string_agg(sku_base || '|' || coalesce(ncm, '') || '|'"
        " || coalesce(duimp_padrao, ''), ',' ORDER BY sku_base)) FROM produto_regras",
        "SELECT count(*) FROM historico_evento",
        "SELECT count(*) FROM historico_alteracao",
    ):
        out.append((await db.execute(text(sql))).all())
    return out


async def test_nada_gravado(db: AsyncSession, cena, client, chaves):
    db.add(NfFaturamento(pedido_bling="311871", status_faturamento="pendente"))
    await db.commit()
    await _encher(db, ncm=299)  # abaixo do mínimo e em ativo: nem assim vai ao sino
    chaves(duimp="ativo", ncm="ativo")
    antes = await _fotografia(db)
    for _ in range(2):
        assert (await _consultar(client, [*_PEDIDOS, ML_311870, "999999"])).status_code == 200
    assert await _fotografia(db) == antes
    # com o mínimo: bloqueados de verdade, e nada gravado também
    await _encher(db, ncm=300)
    antes = await _fotografia(db)
    resp = await _consultar(client, [*_PEDIDOS, ML_311870])
    assert resp.status_code == 200 and any(x["bloqueado"] for x in resp.json()["pedidos"])
    assert await _fotografia(db) == antes


async def test_transacao_somente_leitura_com_prazo(
    db: AsyncSession, cena, client, chaves, monkeypatch
):
    chaves(duimp="ativo", ncm="ativo")
    vistos: dict[str, str] = {}

    async def _olha(session, recebidos):
        vistos["ro"] = (await session.execute(text("SHOW transaction_read_only"))).scalar()
        vistos["prazo"] = (await session.execute(text("SHOW statement_timeout"))).scalar()
        return []

    monkeypatch.setattr(consulta, "consultar", _olha)
    assert (await _consultar(client, ["311870"])).status_code == 200
    assert vistos == {"ro": "on", "prazo": "8s"}

    # uma escrita no meio seria recusada pelo banco (e a rota responde o erro, sem gravar)
    async def _tenta_gravar(session, recebidos):
        await session.execute(
            text("UPDATE bling_orders SET situacao = '15' WHERE numero = '311870'")
        )
        return []

    monkeypatch.setattr(consulta, "consultar", _tenta_gravar)
    with capture_logs() as logs:
        resp = await _consultar(client, ["311870"])
    assert resp.status_code == 503
    assert any(e.get("event") == "nf_bloqueio_robo_falhou" for e in logs)
    situacoes = (
        (
            await db.execute(
                select(BlingOrder.situacao)
                .where(BlingOrder.numero == "311870")
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert situacoes == ["6"]


async def test_resposta_so_com_os_quatro_campos(db: AsyncSession, cena, client, chaves):
    chaves(duimp="ativo", ncm="ativo")
    resp = await _consultar(client, ["311870", "999999"])
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    corpo = resp.json()
    assert list(corpo) == ["pedidos"]
    for x in corpo["pedidos"]:
        assert set(x) == {"numero", "achado", "bloqueado", "texto"}
    # nada do pedido além do código do produto no texto (sem loja, cliente, valor, item)
    bruto = json.dumps(corpo)
    for proibido in ("L306", "Item ", ML_311870):
        assert proibido not in bruto
