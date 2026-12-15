"""Atendimento › o microfone da conversa: o áudio da pessoa vira texto (M-891, 14/12/2026).

O Eduardo: "Coloque uma opção do sistema, pegar o áudio e transformar ele em
escrita, com um botão de microfone." Quem responde grava no navegador; a rota
`POST /api/atendimento/transcrever` manda o áudio ao Whisper da Groq (a mesma
conta e o mesmo endereço do cérebro da DM: `llm_api_key`/`llm_base_url`, com a
interface da OpenAI) e devolve só o texto, que a tela põe onde está o cursor.
Nada é enviado ao comprador por aqui.

O áudio NÃO é guardado: nem no banco, nem em arquivo, nem no log — e o texto
também não vai para o log (só o tamanho). O upload do Starlette só cai em
arquivo temporário acima de 1 MB, e acima de 1 MB a rota recusa.
"""

from __future__ import annotations

import re

import httpx
import structlog

from app.config import Settings, get_settings
from app.services.atendimento.ia import _PREFIXO_CHAVE_CLAUDE, _endereco_da_anthropic

logger = structlog.get_logger()

# A tela grava a 32 kbps e para aos 2 minutos (~480 KB): 1 MB é folga.
MAX_BYTES_AUDIO = 1024 * 1024
# Quantas transcrições por pessoa por minuto (cada uma é uma ida paga à Groq).
LIMITE_POR_MINUTO = 6
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
_MIME = {"webm": "audio/webm", "ogg": "audio/ogg", "mp4": "audio/mp4"}

TRANSCRICAO_DESLIGADA = "transcricao_desligada"
AUDIO_GRANDE = "audio_grande"
AUDIO_INVALIDO = "audio_invalido"
AUDIO_SEM_FALA = "audio_sem_fala"
TRANSCRICAO_LIMITE = "transcricao_limite"
TRANSCRICAO_FALHOU = "transcricao_falhou"

# Cada recusa com o seu status e a frase que a tela mostra.
RECUSAS: dict[str, tuple[int, str]] = {
    TRANSCRICAO_DESLIGADA: (409, "A transcrição de áudio está desligada neste servidor."),
    AUDIO_GRANDE: (422, "O áudio ficou grande demais (o limite é 1 MB). Grave em partes."),
    AUDIO_INVALIDO: (422, "Não reconheci o formato deste áudio."),
    AUDIO_SEM_FALA: (422, "Não ouvi fala no áudio."),
    TRANSCRICAO_LIMITE: (429, "Muitos áudios em pouco tempo. Espere um minuto e tente de novo."),
    TRANSCRICAO_FALHOU: (502, "Não consegui transcrever o áudio agora. Tente de novo."),
}

# No silêncio o Whisper inventa esta legenda: sozinha, não é fala.
_LEGENDA_FANTASMA = re.compile(
    r"(?:legendas pela comunidade (?:de )?amara\.org[\s.!]*)+", re.IGNORECASE
)


class TranscricaoRecusada(Exception):  # noqa: N818 — recusa com frase para a pessoa, não bug nosso
    def __init__(self, code: str) -> None:
        self.code = code
        self.status, self.detail = RECUSAS[code]
        super().__init__(code)


def _chave(s: Settings) -> str:
    """A chave que pode ir à Groq; "" quando não há, ou quando ela é da Anthropic.

    A mesma trava da resposta por IA (`ia.escolher_provedor`): uma chave sk-ant- colada
    no lugar errado nunca sai no Authorization de outro provedor.
    """
    chave = (s.llm_api_key or "").strip()
    if _PREFIXO_CHAVE_CLAUDE in chave or _endereco_da_anthropic(s.llm_base_url):
        return ""
    return chave


def disponivel(s: Settings | None = None) -> bool:
    """O servidor transcreve? Precisa da chave, do endereço e do modelo (vazio desliga)."""
    s = s or get_settings()
    modelo = (s.atendimento_transcricao_modelo or "").strip()
    return bool(modelo and (s.llm_base_url or "").strip() and _chave(s))


def formato(dados: bytes) -> str | None:
    """O formato pelos primeiros bytes (o nome e o tipo que o navegador manda não valem)."""
    if dados.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    if dados.startswith(b"OggS"):
        return "ogg"
    if dados[4:8] == b"ftyp":
        return "mp4"
    return None


def conferir(dados: bytes) -> str:
    """O formato do áudio, ou a recusa — antes de gastar a ida ao provedor."""
    if len(dados) > MAX_BYTES_AUDIO:
        raise TranscricaoRecusada(AUDIO_GRANDE)
    fmt = formato(dados)
    if fmt is None:
        raise TranscricaoRecusada(AUDIO_INVALIDO)
    return fmt


def limpar(texto: str | None) -> str:
    """O que se ouviu, sem as pontas; "" no silêncio (vazio ou a legenda que o Whisper inventa)."""
    t = (texto or "").strip()
    return "" if _LEGENDA_FANTASMA.fullmatch(t) else t


async def transcrever(dados: bytes) -> str:
    """Manda o áudio ao Whisper e devolve o texto. `TranscricaoRecusada` em qualquer recusa.

    O áudio já conferido (`conferir`). Sem repetição: a pessoa está esperando com o texto
    na tela; na falha, ela clica de novo.
    """
    s = get_settings()
    if not disponivel(s):
        raise TranscricaoRecusada(TRANSCRICAO_DESLIGADA)
    fmt = conferir(dados)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.post(
                f"{s.llm_base_url.strip().rstrip('/')}/audio/transcriptions",
                headers={"Authorization": f"Bearer {_chave(s)}"},
                files={"file": (f"ditado.{fmt}", dados, _MIME[fmt])},
                data={
                    "model": s.atendimento_transcricao_modelo.strip(),
                    "language": "pt",
                    "temperature": "0",
                },
            )
    except Exception as e:  # noqa: BLE001 — rede, prazo ou endereço torto: a mesma frase
        logger.warning("atendimento_transcricao_falhou", err=type(e).__name__)
        raise TranscricaoRecusada(TRANSCRICAO_FALHOU) from None
    if resp.status_code == 429:
        logger.warning("atendimento_transcricao_limite_do_provedor")
        raise TranscricaoRecusada(TRANSCRICAO_LIMITE)
    if resp.status_code != 200:
        # Só o status: o corpo do provedor pode repetir pedaço do que foi dito.
        logger.warning("atendimento_transcricao_erro_http", status=resp.status_code)
        raise TranscricaoRecusada(TRANSCRICAO_FALHOU)
    try:
        bruto = resp.json()["text"]
    except (ValueError, KeyError, TypeError):
        logger.warning("atendimento_transcricao_resposta_torta")
        raise TranscricaoRecusada(TRANSCRICAO_FALHOU) from None
    texto = limpar(bruto if isinstance(bruto, str) else "")
    if not texto:
        raise TranscricaoRecusada(AUDIO_SEM_FALA)
    logger.info("atendimento_transcricao_ok", formato=fmt, bytes=len(dados), tamanho=len(texto))
    return texto
