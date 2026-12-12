"""Mercado Livre: ler vários anúncios — o bloco e, com o bloco recusado, um a um.

11/12/2026: o ML passou a recusar a leitura em bloco (`GET /items?ids=`) com
403 {"error": "ResourceDeprecated"}, de forma intermitente; o `GET /items/{id}`
responde. `MercadoLivreClient.ler_lote_de_itens` é o caminho único (Conferência
de preços, `list_listings` e `itens`): tenta o bloco e, recusado como
desativado, lê os mesmos anúncios um a um e devolve no formato do bloco.

O ML é SIMULADO: o `_request` falso ou, para o que é do `_request` de verdade
(401, 429, 5xx), o transporte do httpx falso. Nenhuma chamada de verdade.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest

from app.services.marketplaces.ml import (
    RECUSAS_ATE_LARGAR_O_BLOCO,
    UM_A_UM_AO_MESMO_TEMPO,
    UM_A_UM_PAUSA_S,
    LoteDeItens,
    MercadoLivreClient,
    _bloco_desativado,
)

# O corpo do 403 medido em produção em 11/12/2026.
DESATIVADO = {
    "error": "ResourceDeprecated",
    "message": "Resource deprecated - client no longer allowed to consume this resource",
    "status": 403,
}
RECUSADO = {"message": "forbidden", "error": "forbidden", "status": 403}
NAO_ACHADO = {"message": "Item not found", "error": "not_found", "status": 404}
CAMPOS = {"attributes": "id,price,status"}

_dormir_de_verdade = asyncio.sleep
_AsyncClientReal = httpx.AsyncClient


def _anuncio(mlb: str, **campos: Any) -> dict[str, Any]:
    return {"id": mlb, "title": f"Anúncio {mlb}", "status": "active", "price": 100, **campos}


class MLRoteiro(MercadoLivreClient):
    """O cliente de VERDADE com o `_request` falso.

    `bloco`: o roteiro das idas ao `GET /items?ids=` ("ok", "desativado" ou
    (status, corpo)); acabou o roteiro, vale `bloco_depois`. Um a um
    (`GET /items/{id}`): `status_do_anuncio`, ou 200 se cadastrado e 404 se não.
    """

    def __init__(self, *, expira_em: int | None = 3600, bloco_depois: Any = "ok") -> None:
        creds: dict[str, Any] = {"access_token": "tok", "refresh_token": "ref", "user_id": 1234}
        if expira_em is not None:
            creds["expires_at"] = int(time.time()) + expira_em
        super().__init__(creds)
        self.anuncios: dict[str, dict] = {}
        self.bloco: list[Any] = []
        self.bloco_depois = bloco_depois
        self.status_do_anuncio: dict[str, int] = {}
        self.sem_rede: set[str] = set()
        self.busca: list[list[str]] = []
        self.chamadas: list[tuple[str, str, dict]] = []
        # Quantas chamadas estavam em curso quando cada uma começou (1 = sozinha).
        self.em_curso = 0
        self.em_curso_ao_entrar: list[int] = []

    def cadastrar(self, *mlbs: str) -> list[str]:
        for mlb in mlbs:
            self.anuncios[mlb] = _anuncio(mlb)
        return list(mlbs)

    def do_bloco(self) -> list[str]:
        return [p["ids"] for _, caminho, p in self.chamadas if caminho == "/items"]

    def do_um_a_um(self) -> list[str]:
        return [
            caminho.removeprefix("/items/")
            for _, caminho, _p in self.chamadas
            if caminho.startswith("/items/")
        ]

    async def _request(self, method: str, path: str, *, params=None, json=None):
        self.chamadas.append((method, path, dict(params or {})))
        self.em_curso += 1
        self.em_curso_ao_entrar.append(self.em_curso)
        try:
            await _dormir_de_verdade(0)  # deixa as outras da rajada começarem
            return self._responder(method, path, dict(params or {}))
        finally:
            self.em_curso -= 1

    def _responder(self, method: str, path: str, params: dict) -> httpx.Response:
        req = httpx.Request(method, f"https://ml.falso{path}")
        if path.endswith("/items/search"):
            ids = self.busca.pop(0) if self.busca else []
            return httpx.Response(200, json={"results": ids, "scroll_id": "s1"}, request=req)
        if path == "/items":
            passo = self.bloco.pop(0) if self.bloco else self.bloco_depois
            if passo == "desativado":
                return httpx.Response(403, json=DESATIVADO, request=req)
            if passo != "ok":
                status, corpo = passo
                return httpx.Response(status, json=corpo, request=req)
            entradas = [
                {"code": 200, "body": self.anuncios[mlb]}
                if mlb in self.anuncios
                else {"code": 404, "body": NAO_ACHADO}
                for mlb in params["ids"].split(",")
            ]
            return httpx.Response(200, json=entradas, request=req)
        mlb = path.removeprefix("/items/")
        if mlb in self.sem_rede:
            raise httpx.ConnectError("sem rede", request=req)
        status = self.status_do_anuncio.get(mlb) or (200 if mlb in self.anuncios else 404)
        if status == 200:
            return httpx.Response(200, json=self.anuncios[mlb], request=req)
        return httpx.Response(status, json=NAO_ACHADO if status == 404 else RECUSADO, request=req)


@pytest.fixture
def pausas(monkeypatch) -> list[float]:
    """Nenhuma espera de verdade; devolve as pausas pedidas, na ordem."""
    pedidas: list[float] = []

    async def _sem_espera(segundos, *a, **k):
        pedidas.append(segundos)
        await _dormir_de_verdade(0)

    monkeypatch.setattr(asyncio, "sleep", _sem_espera)
    return pedidas


@pytest.fixture(autouse=True)
def _sem_rede_de_verdade(monkeypatch):
    """Nenhum teste daqui sai para a rede — nem para renovar token: o
    `httpx.AsyncClient` sem transporte falso falha na hora. Quem precisa do
    `_request` de verdade troca o transporte (`_ml_de_verdade`)."""

    def recusar(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"chamada de verdade num teste: {request.method} {request.url}")

    def fabrica(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(recusar)
        return _AsyncClientReal(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fabrica)


# ─────────────────────────── o que é "bloco desativado" ───────────────────────────


@pytest.mark.parametrize(
    "corpo",
    [
        DESATIVADO,
        {"error": "ResourceDeprecated"},
        {"error": "resourcedeprecated", "message": ""},
        {"error": "RESOURCE_DEPRECATED"},
        {"error": "resource deprecated"},
        {"message": "Resource deprecated - client no longer allowed to consume this resource"},
        {"error": "forbidden", "message": "RESOURCE DEPRECATED"},
        # Corpo que não é objeto JSON: vale o texto.
        "Resource deprecated - client no longer allowed to consume this resource",
        ["ResourceDeprecated"],
    ],
)
def test_bloco_desativado_sem_depender_de_maiuscula(corpo: Any):
    if isinstance(corpo, str):
        resposta = httpx.Response(403, text=corpo)
    else:
        resposta = httpx.Response(403, json=corpo)
    assert _bloco_desativado(resposta) is True


@pytest.mark.parametrize(
    ("status", "corpo"),
    [
        (403, b'{"message":"forbidden","error":"forbidden","status":403}'),
        (403, b'{"message":"invalid access token","error":"not_found","status":401}'),
        (403, b'{"message":"At least one policy returned UNAUTHORIZED.","code":"PA_X"}'),
        (403, b"<html><body>403 ERROR - Request blocked (CloudFront)</body></html>"),
        (403, b""),
        (403, b"null"),
        (403, b'["forbidden"]'),
        (403, b'{"error":{"a":1},"message":["x"]}'),
        # O texto certo com outro status não é a recusa do bloco.
        (401, b'{"error":"ResourceDeprecated","message":"Resource deprecated"}'),
        (400, b'{"error":"ResourceDeprecated"}'),
        (200, b'{"error":"ResourceDeprecated"}'),
        (500, b'{"error":"ResourceDeprecated"}'),
    ],
)
def test_qualquer_outra_recusa_nao_e_bloco_desativado(status: int, corpo: bytes):
    assert _bloco_desativado(httpx.Response(status, content=corpo)) is False


# ─────────────────────────────── o caminho único ───────────────────────────────


async def test_bloco_200_devolve_a_resposta_do_bloco_e_nenhuma_chamada_a_mais(pausas):
    ml = MLRoteiro()
    ml.cadastrar("MLB1")
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2"], CAMPOS)
    assert isinstance(lote, LoteDeItens) and lote.sem_ler == frozenset()
    assert lote.resposta.status_code == 200
    assert lote.resposta.json() == [
        {"code": 200, "body": _anuncio("MLB1")},
        {"code": 404, "body": NAO_ACHADO},
    ]
    assert ml.chamadas == [("GET", "/items", {"ids": "MLB1,MLB2", **CAMPOS})]
    assert pausas == []
    assert lote.um_a_um is False  # veio do bloco


async def test_bloco_desativado_le_um_a_um_e_devolve_no_formato_do_bloco(pausas):
    """200, 404 e a recusa num anúncio só, na ordem pedida; o recusado é "sem
    ler" (não é "não encontrado")."""
    ml = MLRoteiro(bloco_depois="desativado")
    ml.cadastrar("MLB1", "MLB3")
    ml.status_do_anuncio["MLB3"] = 403
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2", "MLB3"], CAMPOS)
    assert lote.resposta.status_code == 200
    assert lote.resposta.json() == [
        {"code": 200, "body": _anuncio("MLB1")},
        {"code": 404, "body": NAO_ACHADO},
        {"code": 403, "body": RECUSADO},
    ]
    assert lote.sem_ler == frozenset({"MLB3"})
    assert lote.um_a_um is True  # montada pela leitura um a um
    # O bloco (recusado) e depois cada anúncio com os MESMOS parâmetros. Só GET.
    assert ml.chamadas == [
        ("GET", "/items", {"ids": "MLB1,MLB2,MLB3", **CAMPOS}),
        ("GET", "/items/MLB1", CAMPOS),
        ("GET", "/items/MLB2", CAMPOS),
        ("GET", "/items/MLB3", CAMPOS),
    ]


@pytest.mark.parametrize(
    "recusa",
    [
        (403, RECUSADO),
        (401, {"message": "invalid access token", "error": "not_found", "status": 401}),
        (403, {"message": "At least one policy returned UNAUTHORIZED.", "blocked_by": "PA"}),
    ],
)
async def test_403_de_outro_tipo_volta_como_veio_sem_um_a_um(recusa, pausas):
    """Token ou permissão: a recusa do bloco volta para quem chamou (a conta
    sem acesso), sem gastar chamada um a um — e não conta como "desativado"."""
    ml = MLRoteiro(bloco_depois=recusa)
    ml.cadastrar("MLB1")
    for _ in range(RECUSAS_ATE_LARGAR_O_BLOCO + 2):
        lote = await ml.ler_lote_de_itens(["MLB1"], CAMPOS)
        assert lote.resposta.status_code == recusa[0]
        assert lote.resposta.json() == recusa[1]
        assert lote.um_a_um is False  # a recusa é do bloco: a conta
    assert len(ml.do_bloco()) == RECUSAS_ATE_LARGAR_O_BLOCO + 2
    assert ml.do_um_a_um() == []


@pytest.mark.parametrize("status", [401, 403])
async def test_todos_recusados_no_um_a_um_e_a_conta_volta_a_recusa(status: int, pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar("MLB1", "MLB2", "MLB3")
    ml.status_do_anuncio = dict.fromkeys(ids, status)
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert lote.resposta.status_code == status
    assert lote.resposta.json() == RECUSADO
    assert lote.um_a_um is True  # a recusa veio do um a um, não do bloco
    assert ml.do_um_a_um() == ids


async def test_recusa_e_nao_encontrado_juntos_nao_e_a_conta(pausas):
    """Bastou UM anúncio responder (aqui, 404) para a recusa ser só dos outros."""
    ml = MLRoteiro(bloco_depois="desativado")
    ml.cadastrar("MLB1", "MLB2")
    ml.status_do_anuncio = {"MLB1": 403, "MLB2": 401}
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2", "MLB9"], CAMPOS)
    assert lote.resposta.status_code == 200
    assert [e["code"] for e in lote.resposta.json()] == [403, 401, 404]
    assert lote.sem_ler == frozenset({"MLB1", "MLB2"})


# ───────────────────── largar o bloco depois de N recusas ─────────────────────


async def test_depois_de_tres_recusas_seguidas_nao_tenta_mais_o_bloco(pausas):
    assert RECUSAS_ATE_LARGAR_O_BLOCO == 3
    ml = MLRoteiro(bloco_depois="desativado")
    lotes = [ml.cadastrar(f"MLB{n}A", f"MLB{n}B") for n in range(6)]
    for lote in lotes:
        lido = await ml.ler_lote_de_itens(lote, CAMPOS)
        assert [e["body"]["id"] for e in lido.resposta.json()] == lote
    # 3 idas ao bloco (as recusadas) e depois direto no um a um: 3 + 12 chamadas.
    assert ml.do_bloco() == [",".join(lote) for lote in lotes[:3]]
    assert ml.do_um_a_um() == [mlb for lote in lotes for mlb in lote]
    assert len(ml.chamadas) == 3 + 12


async def test_bloco_200_zera_a_conta_das_recusas(pausas):
    """A recusa é intermitente: duas seguidas e um 200 não largam o bloco."""
    ml = MLRoteiro(bloco_depois="desativado")
    ml.bloco = ["desativado", "desativado", "ok", "desativado", "desativado"]
    ids = ml.cadastrar("MLB1", "MLB2")
    for _ in range(8):
        lido = await ml.ler_lote_de_itens(ids, CAMPOS)
        assert [e["code"] for e in lido.resposta.json()] == [200, 200]
    # Idas ao bloco: 2 recusas, o 200 (zera), mais 3 recusas (larga) = 6; os
    # lotes 7 e 8 vão direto. Sem zerar, o bloco teria parado na 4ª ida.
    assert len(ml.do_bloco()) == 6
    assert len(ml.do_um_a_um()) == 2 * 7  # todos os lotes menos o do 200
    assert len(ml.chamadas) == 6 + 14


async def test_falha_que_nao_e_recusa_nao_conta_nem_zera(pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ml.bloco = ["desativado", (500, {"message": "x"}), "desativado"]
    ids = ml.cadastrar("MLB1")
    status = [(await ml.ler_lote_de_itens(ids, CAMPOS)).resposta.status_code for _ in range(6)]
    assert status == [200, 500, 200, 200, 200, 200]
    assert len(ml.do_bloco()) == 4  # recusa, 500, recusa, recusa (a 3ª) — e larga


async def test_a_conta_das_recusas_e_de_cada_instancia(pausas):
    largou = MLRoteiro(bloco_depois="desativado")
    ids = largou.cadastrar("MLB1")
    for _ in range(4):
        await largou.ler_lote_de_itens(ids, CAMPOS)
    assert len(largou.do_bloco()) == 3
    novo = MLRoteiro()
    novo.cadastrar("MLB1")
    await novo.ler_lote_de_itens(ids, CAMPOS)
    assert novo.do_bloco() == ["MLB1"] and novo.do_um_a_um() == []
    assert MercadoLivreClient._recusas_do_bloco == 0


# ─────────────────────────────────── o ritmo ───────────────────────────────────


async def test_ritmo_poucas_ao_mesmo_tempo_e_pausa_depois_de_cada_rajada(pausas):
    assert (UM_A_UM_AO_MESMO_TEMPO, UM_A_UM_PAUSA_S) == (4, 0.2)
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(20)])
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    # Na ordem pedida, mesmo lendo em rajadas.
    assert [e["body"]["id"] for e in lote.resposta.json()] == ids
    # O bloco sozinho; depois 5 rajadas de 4, nunca mais que 4 ao mesmo tempo.
    assert ml.em_curso_ao_entrar == [1, *([1, 2, 3, 4] * 5)]
    assert pausas == [UM_A_UM_PAUSA_S] * 5
    assert len(ml.chamadas) == 1 + 20


@pytest.mark.parametrize("expira_em", [None, 120])
async def test_token_sem_validade_ou_perto_de_vencer_vai_em_serie(expira_em, pausas):
    """Em série o `_request` renova o token numa chamada só (o refresh token do
    ML é de uso único)."""
    ml = MLRoteiro(expira_em=expira_em, bloco_depois="desativado")
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(6)])
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200] * 6
    assert ml.em_curso_ao_entrar == [1] * 7
    assert pausas == [UM_A_UM_PAUSA_S] * 6


async def test_token_que_ainda_nao_respondeu_abre_em_serie(pausas):
    """Largado o bloco, nenhuma chamada confirma o token antes do um a um: a
    primeira vai sozinha; respondeu sem 401, as seguintes vão em rajada."""
    ml = MLRoteiro()
    ml._recusas_do_bloco = RECUSAS_ATE_LARGAR_O_BLOCO
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(9)])
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200] * 9
    assert ml.do_bloco() == []
    assert ml.em_curso_ao_entrar == [1, 1, 2, 3, 4, 1, 2, 3, 4]
    # Token trocado (renovado por fora): volta a abrir em série.
    ml.creds = {**ml.creds, "access_token": "tok2"}
    ml.em_curso_ao_entrar.clear()
    await ml.ler_lote_de_itens(ids[:6], CAMPOS)
    assert ml.em_curso_ao_entrar == [1, 1, 2, 3, 4, 1]


# ───────────────────────────── falhas no um a um ─────────────────────────────


async def test_sem_rede_num_anuncio_so_e_sem_ler_so_nele(pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar("MLB1", "MLB2", "MLB3")
    ml.sem_rede = {"MLB2"}
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200, 0, 200]
    assert lote.sem_ler == frozenset({"MLB2"})


async def test_sem_rede_em_todos_levanta_como_o_bloco(pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar("MLB1", "MLB2")
    ml.sem_rede = set(ids)
    with pytest.raises(httpx.ConnectError):
        await ml.ler_lote_de_itens(ids, CAMPOS)


async def test_corpo_que_nao_e_anuncio_e_sem_ler(pausas):
    """200 com corpo que não é objeto (HTML de proxy, lista): não é anúncio."""

    class CorpoTorto(MLRoteiro):
        def _responder(self, method, path, params):
            req = httpx.Request(method, f"https://ml.falso{path}")
            if path == "/items/MLB2":
                return httpx.Response(200, content=b"<html>", request=req)
            if path == "/items/MLB3":
                return httpx.Response(200, json=["x"], request=req)
            return super()._responder(method, path, params)

    ml = CorpoTorto(bloco_depois="desativado")
    ids = ml.cadastrar("MLB1", "MLB2", "MLB3")
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200, 0, 0]
    assert lote.sem_ler == frozenset({"MLB2", "MLB3"})


async def test_erro_que_nao_e_de_rede_sobe(pausas):
    """Falha ao renovar o token (RuntimeError do `refresh`): sobe, como subia
    na chamada do bloco."""

    class SemRenovar(MLRoteiro):
        def _responder(self, method, path, params):
            if path == "/items/MLB2":
                raise RuntimeError("ml_refresh_failed status=400")
            return super()._responder(method, path, params)

    ml = SemRenovar(bloco_depois="desativado")
    ids = ml.cadastrar("MLB1", "MLB2")
    with pytest.raises(RuntimeError, match="ml_refresh_failed"):
        await ml.ler_lote_de_itens(ids, CAMPOS)


# ─────────────── 401, 429 e 5xx no um a um: o `_request` de verdade ───────────────


def _ml_de_verdade(monkeypatch, responder) -> tuple[MercadoLivreClient, list[str]]:
    """O cliente e o `_request` de VERDADE sobre um transporte falso do httpx."""
    feitos: list[str] = []

    def registrar(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET", request.method
        assert request.url.host == "api.mercadolibre.com"
        assert request.headers["Authorization"].startswith("Bearer ")
        feitos.append(request.url.path)
        if request.url.path == "/items":
            assert request.url.params["ids"]
            return httpx.Response(403, json=DESATIVADO)
        return responder(request, feitos.count(request.url.path))

    def fabrica(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(registrar)
        return _AsyncClientReal(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fabrica)
    cliente = MercadoLivreClient(
        {"access_token": "tok", "refresh_token": "ref", "expires_at": int(time.time()) + 3600}
    )
    return cliente, feitos


async def test_429_e_5xx_no_um_a_um_seguem_o_request(monkeypatch, pausas):
    """O `_request` insiste (3 tentativas, esperando 1, 2 e 4 s): o que passa
    na repetição é lido; o que não passa é "sem ler" só naquele anúncio."""

    def responder(request: httpx.Request, vez: int) -> httpx.Response:
        mlb = request.url.path.removeprefix("/items/")
        assert dict(request.url.params) == CAMPOS
        if mlb == "MLB1" and vez == 1:
            return httpx.Response(429, json={"message": "too many requests"})
        if mlb == "MLB2" and vez <= 2:
            return httpx.Response(502, text="Bad Gateway")
        if mlb == "MLB3":
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, json=_anuncio(mlb))

    ml, feitos = _ml_de_verdade(monkeypatch, responder)
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2", "MLB3", "MLB4"], CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200, 200, 503, 200]
    assert lote.sem_ler == frozenset({"MLB3"})
    por_anuncio = {mlb: feitos.count(f"/items/{mlb}") for mlb in ("MLB1", "MLB2", "MLB3", "MLB4")}
    assert por_anuncio == {"MLB1": 2, "MLB2": 3, "MLB3": 3, "MLB4": 1}
    assert feitos.count("/items") == 1
    # As esperas do `_request` (1 s; 1 e 2 s; 1, 2 e 4 s) e a pausa da rajada.
    assert sorted(pausas) == sorted([1.0, 1.0, 2.0, 1.0, 2.0, 4.0, UM_A_UM_PAUSA_S])


async def test_429_que_nao_passa_encerra_o_lote_sem_insistir(monkeypatch, pausas):
    """O ML pediu para esperar e as 3 tentativas não bastaram: os anúncios que
    faltam voltam sem ler, sem mais chamada."""

    def responder(request: httpx.Request, vez: int) -> httpx.Response:
        mlb = request.url.path.removeprefix("/items/")
        if mlb == "MLB2":
            return httpx.Response(429, json={"message": "too many requests"})
        return httpx.Response(200, json=_anuncio(mlb))

    ml, feitos = _ml_de_verdade(monkeypatch, responder)
    ids = [f"MLB{i}" for i in range(1, 11)]
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    # A 1ª rajada (MLB1..MLB4) foi inteira; o 429 do MLB2 encerra o lote.
    assert [e["code"] for e in lote.resposta.json()] == [200, 429, 200, 200, *([429] * 6)]
    assert lote.sem_ler == frozenset(ids) - {"MLB1", "MLB3", "MLB4"}
    assert feitos.count("/items/MLB2") == 3
    assert not any(feitos.count(f"/items/{mlb}") for mlb in ids[4:])
    assert len(feitos) == 1 + 3 + 3


async def test_429_em_todos_e_o_lote_inteiro_que_falhou(monkeypatch, pausas):
    def responder(request: httpx.Request, vez: int) -> httpx.Response:
        return httpx.Response(429, json={"message": "too many requests"})

    ml, _feitos = _ml_de_verdade(monkeypatch, responder)
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2"], CAMPOS)
    assert lote.resposta.status_code == 429  # não é a conta sem acesso


async def test_429_que_nao_passa_freia_o_lote_seguinte_ate_um_lote_passar(pausas):
    """O lote que parou num 429 (o `_request` já tinha insistido) faz o
    seguinte ir em série, uma chamada por vez; um lote lido sem 429 solta o
    freio e a rajada de 4 volta."""
    ml = MLRoteiro(bloco_depois="desativado")
    ml._recusas_do_bloco = RECUSAS_ATE_LARGAR_O_BLOCO
    ml._token_que_respondeu = "tok"  # noqa: S105 — token de mentira, já respondeu
    primeiro = ml.cadastrar(*[f"MLA{i}" for i in range(8)])
    ml.status_do_anuncio["MLA1"] = 429
    lote = await ml.ler_lote_de_itens(primeiro, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200, 429, 200, 200, *([429] * 4)]
    assert ml.em_curso_ao_entrar == [1, 2, 3, 4]

    ml.em_curso_ao_entrar.clear()
    segundo = ml.cadastrar(*[f"MLB{i}" for i in range(6)])
    lote = await ml.ler_lote_de_itens(segundo, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200] * 6
    assert ml.em_curso_ao_entrar == [1] * 6  # freado: em série

    ml.em_curso_ao_entrar.clear()
    terceiro = ml.cadastrar(*[f"MLC{i}" for i in range(8)])
    await ml.ler_lote_de_itens(terceiro, CAMPOS)
    assert ml.em_curso_ao_entrar == [1, 2, 3, 4] * 2  # o lote passou: solto


async def test_429_sem_parar_custa_uma_chamada_por_lote_e_nao_quatro(monkeypatch, pausas):
    """Com o ML devolvendo 429 em tudo, só o 1º lote leva a rajada de 4 (cada
    uma com as 3 tentativas do `_request`); os seguintes, UMA chamada (com as
    3 tentativas) — o mesmo que o bloco custava — e nenhuma renovação de token."""

    def responder(request: httpx.Request, vez: int) -> httpx.Response:
        return httpx.Response(429, json={"message": "too many requests"})

    ml, feitos = _ml_de_verdade(monkeypatch, responder)
    for n in range(4):
        ids = [f"MLB{n}{i:02d}" for i in range(20)]
        lote = await ml.ler_lote_de_itens(ids, CAMPOS)
        assert lote.resposta.status_code == 429
    um_a_um = [f for f in feitos if f.startswith("/items/")]
    assert len(um_a_um) == 4 * 3 + 3 * 3
    assert feitos.count("/items") == RECUSAS_ATE_LARGAR_O_BLOCO
    assert "/oauth/token" not in feitos


async def test_401_no_um_a_um_renova_o_token_uma_vez_e_le(monkeypatch, pausas):
    renovou: list[str] = []

    async def _refresh(self):
        renovou.append(self.access_token)
        self.creds = {**self.creds, "access_token": "tok-novo"}

    monkeypatch.setattr(MercadoLivreClient, "refresh", _refresh)

    def responder(request: httpx.Request, vez: int) -> httpx.Response:
        if request.headers["Authorization"] == "Bearer tok" and request.url.path == "/items/MLB1":
            return httpx.Response(401, json={"message": "invalid access token"})
        return httpx.Response(200, json=_anuncio(request.url.path.removeprefix("/items/")))

    ml, feitos = _ml_de_verdade(monkeypatch, responder)
    lote = await ml.ler_lote_de_itens(["MLB1", "MLB2"], CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200, 200]
    assert renovou == ["tok"]
    assert feitos.count("/items/MLB1") == 2


class MLComToken:
    """O ML de mentira no TRANSPORTE, com a rota do token (`/oauth/token`)
    que aceita cada refresh token UMA vez (uso único, como o ML): o `_request`
    e o `refresh` de VERDADE rodam; nenhuma chamada sai da máquina."""

    def __init__(self, monkeypatch, *, expira_em: int = 3600) -> None:
        self.vivo = "tok"  # o access token que o ML aceita agora
        self.refresh_valido: str | None = "ref"
        self.renovacoes: list[tuple[str, int]] = []
        self.feitos: list[str] = []
        self.token_morre_depois_do_bloco = False
        # A conta perdeu o acesso: nenhum token serve (nem o renovado).
        self.conta_sem_acesso = False

        async def responder(request: httpx.Request) -> httpx.Response:
            caminho = request.url.path
            self.feitos.append(caminho)
            if caminho == "/oauth/token":
                assert request.method == "POST"
                corpo = dict(par.split("=") for par in request.content.decode().split("&"))
                usado = corpo["refresh_token"]
                valido = usado == self.refresh_valido
                if valido:  # o ML aceita e mata o refresh token na chegada
                    self.refresh_valido = None
                await _dormir_de_verdade(0)  # a ida demora: as outras chegam
                if not valido:
                    self.renovacoes.append((usado, 400))
                    return httpx.Response(400, json={"error": "invalid_grant"})
                n = len([r for r in self.renovacoes if r[1] == 200]) + 1
                self.vivo, self.refresh_valido = f"tok{n}", f"ref{n}"
                self.renovacoes.append((usado, 200))
                return httpx.Response(
                    200,
                    json={
                        "access_token": self.vivo,
                        "refresh_token": f"ref{n}",
                        "expires_in": 21600,
                    },
                )
            assert request.method == "GET"
            token = request.headers["Authorization"].removeprefix("Bearer ")
            if caminho == "/items":
                # O bloco responde (desativado) com o token vivo... e ele morre
                # logo depois (outro processo renovou, por exemplo).
                if self.token_morre_depois_do_bloco:
                    self.vivo = "tok-de-outro-processo"
                return httpx.Response(403, json=DESATIVADO)
            await _dormir_de_verdade(0)
            if token != self.vivo or self.conta_sem_acesso:
                return httpx.Response(401, json={"message": "invalid access token"})
            return httpx.Response(200, json=_anuncio(caminho.removeprefix("/items/")))

        def fabrica(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(responder)
            return _AsyncClientReal(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", fabrica)
        self.persistidas: list[dict] = []

        async def persistir(creds: dict) -> None:
            self.persistidas.append(dict(creds))

        self.cliente = MercadoLivreClient(
            {
                "access_token": "tok",
                "refresh_token": "ref",
                "client_id": "app-falso",
                "client_secret": "segredo-falso",
                "expires_at": int(time.time()) + expira_em,
            },
            on_token_refresh=persistir,
        )


async def test_401_em_paralelo_renova_uma_vez_so(monkeypatch, pausas):
    """O token que já respondeu morre no meio do um a um (4 em paralelo): as 4
    chamadas recebem o 401 juntas. Antes, cada uma renovava com o MESMO
    refresh token (de uso único): 1 passava, 3 voltavam "invalid_grant" e a
    leitura estourava. Agora uma renova e as outras usam o token novo."""
    ml = MLComToken(monkeypatch)
    ml.token_morre_depois_do_bloco = True
    ids = [f"MLB{i}" for i in range(1, 9)]
    lote = await ml.cliente.ler_lote_de_itens(ids, CAMPOS)
    assert [e["code"] for e in lote.resposta.json()] == [200] * 8
    assert lote.sem_ler == frozenset()
    assert ml.renovacoes == [("ref", 200)]
    assert ml.feitos.count("/oauth/token") == 1
    assert len(ml.persistidas) == 1
    assert ml.cliente.access_token == ml.vivo == "tok1"  # noqa: S105 — token de mentira
    # 1 bloco + 4 recusadas com o token morto + 4 de novo + as 4 da 2ª rajada.
    assert len(ml.feitos) == 1 + 1 + 4 + 4 + 4


async def test_token_vencido_em_chamadas_ao_mesmo_tempo_renova_uma_vez(monkeypatch, pausas):
    ml = MLComToken(monkeypatch, expira_em=-60)
    respostas = await asyncio.gather(
        *(ml.cliente._request("GET", f"/items/MLB{i}") for i in range(4))
    )
    assert [r.status_code for r in respostas] == [200] * 4
    assert ml.renovacoes == [("ref", 200)]


async def test_em_serie_cada_401_ainda_renova(monkeypatch, pausas):
    """A fila da renovação não segura a de quem chama em série: o token novo
    que morre de novo é renovado de novo (com o refresh token novo)."""
    ml = MLComToken(monkeypatch)
    ml.vivo = "outro"
    assert (await ml.cliente._request("GET", "/items/MLB1")).status_code == 200
    ml.vivo = "outro-de-novo"
    assert (await ml.cliente._request("GET", "/items/MLB2")).status_code == 200
    assert ml.renovacoes == [("ref", 200), ("ref1", 200)]


# ───────────────────────── a caminhada dos anúncios ─────────────────────────


async def _caminhar(ml: MLRoteiro) -> tuple[list[dict], list[dict]]:
    corpos: list[dict] = []

    async def _coletor(corpo: dict) -> None:
        corpos.append(corpo)

    saidos = [n async for n in ml.list_listings(ao_ler_corpo=_coletor)]
    return saidos, corpos


async def test_caminhada_preenche_o_buraco_pelo_um_a_um(pausas):
    """O lote recusado deixava buraco (`ml_multiget_failed`) e a leitura
    incompleta: agora os anúncios dele são lidos um a um, `listagem_completa`
    continua True e o coletor recebe o corpo inteiro de cada um."""
    ml = MLRoteiro()
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(25)])
    ml.anuncios["MLB3"]["variations"] = [
        {"id": 1, "attributes": [{"id": "SELLER_SKU", "value_name": "a.ci"}]},
        {"id": 2, "attributes": []},
    ]
    ml.busca = [list(ids)]
    ml.bloco = ["desativado"]  # o 1º lote (20) recusado; o 2º (5) responde
    saidos, corpos = await _caminhar(ml)
    assert ml.listagem_completa is True
    assert [c["id"] for c in corpos] == ids
    assert corpos[3] == ml.anuncios["MLB3"]  # inteiro, com a variação sem SKU
    assert sorted({s["external_id"] for s in saidos}) == sorted(ids)
    # O um a um pede o anúncio com as variações completas, como o bloco.
    assert ml.do_um_a_um() == ids[:20]
    assert all(
        p == {"include_attributes": "all"} for _, c, p in ml.chamadas if c.startswith("/items/")
    )
    assert [(c, p) for _, c, p in ml.chamadas if c == "/items"] == [
        ("/items", {"ids": ",".join(ids[:20]), "include_attributes": "all"}),
        ("/items", {"ids": ",".join(ids[20:]), "include_attributes": "all"}),
    ]


async def test_caminhada_com_o_bloco_funcionando_nao_muda(pausas):
    ml = MLRoteiro()
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(25)])
    ml.busca = [list(ids)]
    saidos, corpos = await _caminhar(ml)
    assert ml.listagem_completa is True and len(saidos) == len(corpos) == 25
    # Busca, 2 blocos, busca vazia: nenhuma chamada a mais.
    assert [c for _, c, _p in ml.chamadas] == [
        "/users/1234/items/search",
        "/items",
        "/items",
        "/users/1234/items/search",
    ]
    assert pausas == [1.0, 0.3]


async def test_caminhada_recusa_de_verdade_e_anuncio_sem_ler_sao_buraco(pausas):
    """403 que não é "desativado" no bloco: buraco, como sempre (sem um a um).
    No um a um, o anúncio que não respondeu 200 também é buraco."""
    ml = MLRoteiro(bloco_depois=(403, RECUSADO))
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(3)])
    ml.busca = [list(ids)]
    saidos, _ = await _caminhar(ml)
    assert (saidos, ml.listagem_completa, ml.do_um_a_um()) == ([], False, [])

    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(3)])
    ml.status_do_anuncio["MLB1"] = 403
    ml.busca = [list(ids)]
    saidos, corpos = await _caminhar(ml)
    assert [c["id"] for c in corpos] == ["MLB0", "MLB2"]
    assert ml.listagem_completa is False


# ─────────────────────────────── itens() ───────────────────────────────


async def test_itens_cai_no_um_a_um(pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ml.cadastrar("MLB1", "MLB3", "MLB4")
    ml.status_do_anuncio["MLB3"] = 403
    corpos = await ml.itens(["MLB1", "MLB2", " MLB3 ", "MLB1", "", "MLB4"])
    # Só os que o ML achou, como com o bloco; o 404 e o recusado ficam de fora.
    assert corpos == [_anuncio("MLB1"), _anuncio("MLB4")]
    campos = {"attributes": MercadoLivreClient._CAMPOS_ITEM_ATENDIMENTO}
    assert ml.chamadas == [
        ("GET", "/items", {"ids": "MLB1,MLB2,MLB3,MLB4", **campos}),
        *[("GET", f"/items/MLB{n}", campos) for n in (1, 2, 3, 4)],
    ]


async def test_itens_com_o_bloco_funcionando_nao_muda(pausas):
    ml = MLRoteiro()
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(25)])
    assert await ml.itens([*ids, "MLB99"]) == [_anuncio(mlb) for mlb in ids]
    assert [len(lote.split(",")) for lote in ml.do_bloco()] == [20, 6]
    assert len(ml.chamadas) == 2 and pausas == []
    assert await ml.itens([]) == [] and len(ml.chamadas) == 2


@pytest.mark.parametrize("bloco", ["desativado", (403, RECUSADO)])
async def test_itens_levanta_com_a_conta_sem_acesso(bloco, pausas):
    """A recusa de verdade (no bloco, ou em todos os anúncios no um a um)
    levanta, como o `raise_for_status` do bloco sempre levantou."""
    ml = MLRoteiro(bloco_depois=bloco)
    ids = ml.cadastrar("MLB1", "MLB2")
    ml.status_do_anuncio = dict.fromkeys(ids, 403)
    with pytest.raises(httpx.HTTPStatusError) as erro:
        await ml.itens(ids)
    assert erro.value.response.status_code == 403


# ───────────────── 12/12/2026: o 401 que volta depois de renovar ─────────────────


async def test_401_que_sobrevive_a_renovacao_para_o_lote(monkeypatch, pausas):
    """A conta perdeu o acesso (nenhum token serve): antes, cada anúncio do
    lote renovava o token de novo (uma renovação por anúncio, girando o refresh
    token e gravando no banco). Agora a 1ª rajada renova UMA vez, o 401 volta
    de novo e o lote para: a recusa volta como a do bloco."""
    ml = MLComToken(monkeypatch)
    ml.conta_sem_acesso = True
    ids = [f"MLB{i}" for i in range(20)]
    lote = await ml.cliente.ler_lote_de_itens(ids, CAMPOS)
    assert lote.resposta.status_code == 401 and lote.um_a_um is True
    assert ml.renovacoes == [("ref", 200)]
    # 1 bloco + 4 com o token velho + 1 renovação + as mesmas 4 com o novo; nada dos outros 16.
    assert ml.feitos.count("/oauth/token") == 1
    assert len([f for f in ml.feitos if f.startswith("/items/")]) == 8


async def test_401_no_meio_do_lote_para_e_o_resto_fica_sem_ler(pausas):
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(20)])
    ml.status_do_anuncio.update({"MLB2": 401, "MLB3": 401})
    lote = await ml.ler_lote_de_itens(ids, CAMPOS)
    assert ml.do_um_a_um() == ["MLB0", "MLB1", "MLB2", "MLB3"]  # a 1ª rajada e para
    assert lote.resposta.status_code == 200 and lote.um_a_um is True
    assert [e["code"] for e in lote.resposta.json()] == [200, 200] + [401] * 18
    assert lote.sem_ler == frozenset(ids[2:])


async def test_caminhada_um_a_um_sem_o_segundo_entre_os_lotes(pausas):
    """Com o bloco recusado, o lote lido um a um já foi no ritmo dele: sem o
    1 s entre os lotes (a conta maior cabe nos 15 min do Vincular)."""
    ml = MLRoteiro(bloco_depois="desativado")
    ids = ml.cadastrar(*[f"MLB{i}" for i in range(25)])
    ml.busca = [list(ids)]
    saidos, corpos = await _caminhar(ml)
    assert ml.listagem_completa is True and len(saidos) == len(corpos) == 25
    assert 1.0 not in pausas
    assert pausas.count(UM_A_UM_PAUSA_S) == 5 + 2  # 20 em 5 rajadas de 4, 5 em 2
