"""O microfone da conversa (M-891, 14/12/2026): `POST /api/atendimento/transcrever`.

A Groq é de mentira (httpx.MockTransport) e o Redis do teto também. Confere:
- o `disponivel`: modelo, chave e endereço; a chave da Anthropic nunca vai à Groq;
- a ida ao Whisper (endereço, arquivo, modelo, idioma, temperatura) e o texto de volta;
- cada recusa com o seu código e status, e o que não chega a gastar a ida;
- o teto por pessoa por minuto;
- nem o áudio nem o texto no log;
- a trava (quem responde passa, quem não vê a caixa não) e a flag no /resumo.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import UserRole
from app.routers import atendimento as rota
from app.services.atendimento import transcricao

URL = "/api/atendimento/transcrever"
CHAVE = "chave-de-teste-groq"
WEBM = b"\x1a\x45\xdf\xa3" + b"opus" * 50
OGG = b"OggS" + b"opus" * 50
MP4 = b"\x00\x00\x00\x20ftypisom" + b"aac" * 50
FALA = "Oi, Marina! Seu pedido sai amanhã cedo."


class _Redis:
    """Só o que o contador usa (INCR, TTL, EXPIRE)."""

    def __init__(self) -> None:
        self.n: dict[str, int] = {}

    async def incr(self, chave):
        self.n[chave] = self.n.get(chave, 0) + 1
        return self.n[chave]

    async def ttl(self, chave):
        return 60

    async def expire(self, chave, s):
        return True


@pytest.fixture
def groq(monkeypatch):
    """A Groq de mentira: o que chegou nela e o que ela responde."""
    s = get_settings()
    monkeypatch.setattr(s, "llm_api_key", CHAVE)
    monkeypatch.setattr(s, "llm_base_url", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(s, "atendimento_transcricao_modelo", "whisper-large-v3")
    falsa = SimpleNamespace(pedidos=[], status=200, corpo={"text": f" {FALA} "}, erro=None)

    async def atender(req: httpx.Request) -> httpx.Response:
        await req.aread()
        falsa.pedidos.append(req)
        if falsa.erro:
            raise falsa.erro
        if isinstance(falsa.corpo, str):
            return httpx.Response(falsa.status, text=falsa.corpo)
        return httpx.Response(falsa.status, json=falsa.corpo)

    cliente_de_verdade = httpx.AsyncClient
    monkeypatch.setattr(
        transcricao.httpx,
        "AsyncClient",
        lambda **kw: cliente_de_verdade(**kw, transport=httpx.MockTransport(atender)),
    )
    falsa.redis = _Redis()
    monkeypatch.setattr(rota, "redis", falsa.redis)
    return falsa


@pytest.fixture
async def pessoa(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _mandar(client, dados: bytes, nome: str = "gravacao.bin", tipo="audio/webm"):
    return await client.post(URL, files={"audio": (nome, dados, tipo)})


# ─────────────── o disponível ───────────────


def test_disponivel_precisa_de_modelo_chave_e_endereco(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "llm_api_key", CHAVE)
    monkeypatch.setattr(s, "llm_base_url", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(s, "atendimento_transcricao_modelo", "whisper-large-v3")
    assert transcricao.disponivel() is True
    for nome, valor in (
        ("llm_api_key", ""),
        ("llm_api_key", "  "),
        ("atendimento_transcricao_modelo", ""),
        ("llm_base_url", ""),
        # A chave da Anthropic, em qualquer ponto (a digitada torta), nunca vai à Groq.
        ("llm_api_key", "sk-ant-api03-x"),
        ("llm_api_key", "x sk-ant-api03"),
        ("llm_base_url", "https://api.anthropic.com/v1"),
    ):
        with monkeypatch.context() as m:
            m.setattr(s, nome, valor)
            assert transcricao.disponivel() is False, (nome, valor)


def test_o_modelo_vem_de_fabrica_e_vazio_desliga():
    assert type(get_settings()).model_fields["atendimento_transcricao_modelo"].default == (
        "whisper-large-v3"
    )


# ─────────────── a ida ao Whisper ───────────────


@pytest.mark.parametrize(
    ("dados", "arquivo", "mime"),
    [
        (WEBM, "ditado.webm", "audio/webm"),
        (OGG, "ditado.ogg", "audio/ogg"),
        (MP4, "ditado.mp4", "audio/mp4"),
    ],
)
async def test_transcreve_e_devolve_o_texto(client, pessoa, groq, dados, arquivo, mime):
    r = await _mandar(client, dados, nome="qualquer.exe", tipo="application/octet-stream")
    assert r.status_code == 200, r.text
    assert r.json() == {"texto": FALA}
    (req,) = groq.pedidos
    assert str(req.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert req.headers["authorization"] == f"Bearer {CHAVE}"
    corpo = req.content
    # O formato vem dos bytes, não do nome que chegou.
    assert f'filename="{arquivo}"'.encode() in corpo
    assert f"Content-Type: {mime}".encode() in corpo
    assert dados in corpo
    for campo, valor in (("model", "whisper-large-v3"), ("language", "pt"), ("temperature", "0")):
        assert f'name="{campo}"\r\n\r\n{valor}\r\n'.encode() in corpo, campo


async def test_o_audio_e_o_texto_nao_vao_para_o_log(client, pessoa, groq, caplog):
    with capture_logs() as logs:
        assert (await _mandar(client, WEBM)).status_code == 200
        groq.status, groq.corpo = 500, {"error": FALA}
        assert (await _mandar(client, WEBM)).status_code == 502
    tudo = f"{logs} {caplog.text}"
    assert [x["event"] for x in logs if x["event"].startswith("atendimento_transcricao")] == [
        "atendimento_transcricao_ok",
        "atendimento_transcricao_erro_http",
    ]
    assert FALA not in tudo
    assert "opus" not in tudo


# ─────────────── as recusas ───────────────


def _recusa(r, status: int, code: str) -> None:
    assert (r.status_code, r.json()["detail"]["code"]) == (status, code), r.text
    assert r.json()["detail"]["detail"] == transcricao.RECUSAS[code][1]


async def test_sem_chave_e_409_e_nao_sai_nada(client, pessoa, groq, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    _recusa(await _mandar(client, WEBM), 409, "transcricao_desligada")
    assert groq.pedidos == []


async def test_audio_grande_ou_de_outro_formato_nao_vai_a_groq(client, pessoa, groq):
    teto = transcricao.MAX_BYTES_AUDIO
    _recusa(await _mandar(client, WEBM + b"x" * (teto + 1 - len(WEBM))), 422, "audio_grande")
    for invalido in (b"", b"RIFF\x00\x00\x00\x00WAVE", b"ID3\x04", b"%PDF-1.7", b"<script>"):
        _recusa(await _mandar(client, invalido), 422, "audio_invalido")
    assert groq.pedidos == []
    assert groq.redis.n == {}, "a recusada antes não gasta o teto da pessoa"
    # No teto exato, vai.
    assert (await _mandar(client, WEBM + b"x" * (teto - len(WEBM)))).status_code == 200


async def test_sem_fala(client, pessoa, groq):
    for silencio in (
        "",
        "  \n",
        "Legendas pela comunidade Amara.org",
        " legendas pela comunidade Amara.org. ",
        "Legendas pela comunidade Amara.org Legendas pela comunidade Amara.org",
    ):
        groq.corpo = {"text": silencio}
        _recusa(await _mandar(client, WEBM), 422, "audio_sem_fala")
    # A frase dentro de uma fala de verdade não some.
    groq.redis.n.clear()
    groq.corpo = {"text": "Legendas pela comunidade Amara.org, foi o que apareceu na tela."}
    r = await _mandar(client, WEBM)
    assert r.json() == {"texto": "Legendas pela comunidade Amara.org, foi o que apareceu na tela."}


async def test_o_provedor_fora_vira_502_e_o_limite_dele_429(client, pessoa, groq):
    for status in (400, 401, 500, 503):
        groq.status, groq.corpo = status, {"error": {"message": "x"}}
        groq.redis.n.clear()
        _recusa(await _mandar(client, WEBM), 502, "transcricao_falhou")
    groq.status = 429
    groq.redis.n.clear()
    _recusa(await _mandar(client, WEBM), 429, "transcricao_limite")
    groq.status = 200
    for torto in ("<html>", {"outra": 1}, ["x"], {"text": None}):
        groq.corpo = torto
        groq.redis.n.clear()
        code = "audio_sem_fala" if torto == {"text": None} else "transcricao_falhou"
        _recusa(await _mandar(client, WEBM), 422 if torto == {"text": None} else 502, code)
    groq.erro = httpx.ConnectError("sem rede")
    groq.redis.n.clear()
    _recusa(await _mandar(client, WEBM), 502, "transcricao_falhou")


async def test_teto_por_pessoa_por_minuto(client, pessoa, groq, make_user, auth_as):
    for _ in range(transcricao.LIMITE_POR_MINUTO):
        assert (await _mandar(client, WEBM)).status_code == 200
    _recusa(await _mandar(client, WEBM), 429, "transcricao_limite")
    assert len(groq.pedidos) == transcricao.LIMITE_POR_MINUTO
    # O teto é de cada pessoa.
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await _mandar(client, WEBM)).status_code == 200


async def test_sem_redis_nao_vai_a_groq(client, pessoa, groq, monkeypatch):
    class _Fora:
        async def incr(self, chave):
            raise ConnectionError("redis fora")

    monkeypatch.setattr(rota, "redis", _Fora())
    _recusa(await _mandar(client, WEBM), 502, "transcricao_falhou")
    assert groq.pedidos == []


# ─────────────── quem pode e a flag ───────────────


async def test_quem_responde_passa_e_quem_nao_ve_a_caixa_nao(
    client, db, groq, make_user, auth_as, monkeypatch
):
    monkeypatch.setattr(rota, "SO_ADMIN", True)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "dono@davinci-test.com")
    # A pessoa comum que vê a caixa (a fase de observação) responde — e dita.
    auth_as(await make_user(permissions={"atendimento_caixa": {"view": True}}))
    assert (await _mandar(client, WEBM)).status_code == 200
    r = await client.post(URL)
    assert r.status_code == 422, "sem o áudio: 422, nunca 403"
    # O operador de estoque não vê a caixa.
    operador = await make_user(
        permissions={"controle_estoque": {"view": True}, "atendimento_caixa": {"view": True}}
    )
    operador.stock_tags = ["ci"]
    await db.commit()
    auth_as(operador)
    r = await _mandar(client, WEBM)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "atendimento_restrito")
    assert len(groq.pedidos) == 1


async def test_a_flag_no_resumo(client, pessoa, groq, monkeypatch):
    flags = (await client.get("/api/atendimento/resumo")).json()["flags"]
    assert flags["transcricao_disponivel"] is True
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    flags = (await client.get("/api/atendimento/resumo")).json()["flags"]
    assert flags["transcricao_disponivel"] is False
