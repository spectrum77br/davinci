"""A chave SSH de cada celular e o authorized_keys do túnel.

O preparo gera a chave NO celular e imprime a parte pública; a pessoa cola na
tela Celulares. Aqui ela é conferida com rigor (o texto vira uma linha do
authorized_keys do servidor): só "ssh-ed25519 <base64>", nada antes (opções
como command=/permitlisten= colocadas pela pessoa), sem quebra de linha nem
caractere de controle, e o base64 tem de ser exatamente uma chave ed25519. O
comentário colado é jogado fora; a linha é remontada do zero.

Linha gravada para o celular 7 (portas 15907 e 16907):

    restrict,port-forwarding,permitlisten="0.0.0.0:15907",permitlisten="0.0.0.0:16907"
        ssh-ed25519 AAAA… davinci-celular-7      (tudo numa linha só)

- `restrict` tira tudo (pty, agente, X11, rc…) e `port-forwarding` devolve só o
  encaminhamento; o sshd_config do túnel ainda limita a só o reverso (-R).
- `permitlisten` = a chave só abre AS DUAS portas DESTE celular. O celular pede
  exatamente `-R 0.0.0.0:<porta>:127.0.0.1:<5900|5901>`.

O arquivo é reescrito inteiro a partir do banco (ativos com chave), num
arquivo temporário + rename (o sshd lê a cada conexão, sem recarregar). A
pasta é um volume dividido com o contêiner do túnel, que monta só leitura.

O túnel de São Paulo (app/celulares/sp.py) recebe o mesmo arquivo, montado
aqui com `so_tela=True`: só a porta da TELA (lá não há controle), e a ponte
da SP o busca em GET /api/celulares-sp/chaves.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import os
import struct
import tempfile
from collections.abc import Iterable
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.celulares.controle import porta_ctl, porta_vnc
from app.config import get_settings
from app.models.celular import Celular

logger = structlog.get_logger()

TIPO = "ssh-ed25519"
ARQUIVO = "authorized_keys"
# Só ASCII: o arquivo é gravado em ASCII (o sshd não precisa de mais nada).
CABECALHO = (
    "# Gerado pelo DaVinci (Admin > Celulares). Nao editar a mao: a api reescreve o arquivo\n"
    "# inteiro a cada cadastro/edicao. Uma linha por celular ativo com chave.\n"
)
_BLOB_LEN = 4 + len(TIPO) + 4 + 32
_MAX_TEXTO = 1000


class ChaveInvalidaError(ValueError):
    pass


def normalizar(texto: str | None) -> str:
    """ "ssh-ed25519 <base64>" ou ChaveInvalidaError. Aceita o comentário do fim
    (descartado) e espaços sobrando nas pontas."""
    if not isinstance(texto, str):
        raise ChaveInvalidaError("vazia")
    if len(texto) > _MAX_TEXTO:
        raise ChaveInvalidaError("longa")
    texto = texto.strip()
    if not texto:
        raise ChaveInvalidaError("vazia")
    # Só ASCII visível e espaço: quebra de linha, tab, NUL e afins viram outra
    # linha (ou outra opção) no authorized_keys.
    if any(not (0x20 <= ord(c) <= 0x7E) for c in texto):
        raise ChaveInvalidaError("caractere")
    partes = texto.split(" ")
    partes = [p for p in partes if p]
    if len(partes) < 2 or partes[0] != TIPO:
        # Inclui o caso de opções antes do tipo (command="…" ssh-ed25519 …).
        raise ChaveInvalidaError("tipo")
    b64 = partes[1]
    try:
        blob = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ChaveInvalidaError("base64") from e
    if len(blob) != _BLOB_LEN:
        raise ChaveInvalidaError("tamanho")
    (n1,) = struct.unpack(">I", blob[:4])
    if n1 != len(TIPO) or blob[4 : 4 + n1] != TIPO.encode():
        raise ChaveInvalidaError("tipo_interno")
    (n2,) = struct.unpack(">I", blob[4 + n1 : 8 + n1])
    if n2 != 32:
        raise ChaveInvalidaError("tamanho")
    # Remonta o base64 (canônico): o mesmo texto para a mesma chave, o que
    # deixa o "chave repetida" do banco valer de verdade.
    return f"{TIPO} {base64.b64encode(blob).decode()}"


def impressao(chave: str | None) -> str | None:
    """A impressão digital como o `ssh-keygen -l` mostra (SHA256:…)."""
    if not chave:
        return None
    try:
        blob = base64.b64decode(chave.split(" ")[1], validate=True)
    except (IndexError, binascii.Error, ValueError):
        return None
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def linha(celular_id: int, chave: str, *, so_tela: bool = False) -> str:
    """A linha do celular. `so_tela` = só a porta da tela (o túnel de São Paulo)."""
    chave = normalizar(chave)
    cid = int(celular_id)
    portas = [porta_vnc(cid)] if so_tela else [porta_vnc(cid), porta_ctl(cid)]
    opcoes = ",".join(f'permitlisten="0.0.0.0:{p}"' for p in portas)
    return f"restrict,port-forwarding,{opcoes} {chave} davinci-celular-{cid}"


def conteudo(celulares: Iterable[Celular], *, so_tela: bool = False) -> str:
    linhas = []
    for c in sorted(celulares, key=lambda x: x.id):
        if not c.ativo or not c.chave_publica:
            continue
        try:
            linhas.append(linha(c.id, c.chave_publica, so_tela=so_tela))
        except ChaveInvalidaError:
            # Não deve acontecer (a api confere antes de gravar); sem a linha,
            # o celular só não conecta.
            logger.error("celulares_chave_invalida_no_banco", celular_id=c.id)
    return CABECALHO + "".join(f"{x}\n" for x in linhas)


def gravar(texto: str, pasta: Path) -> Path:
    """Escreve `pasta/authorized_keys` de uma vez (temporário + rename), 0644."""
    pasta.mkdir(mode=0o755, parents=True, exist_ok=True)
    destino = pasta / ARQUIVO
    fd, tmp = tempfile.mkstemp(prefix=".authorized_keys.", dir=pasta)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, destino)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):
        dfd = os.open(pasta, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    return destino


def pasta_configurada() -> Path | None:
    bruto = (get_settings().celulares_chaves_dir or "").strip()
    return Path(bruto) if bruto else None


_trava = asyncio.Lock()


async def sincronizar(session: AsyncSession) -> bool:
    """Reescreve o authorized_keys com o que está no banco AGORA. Devolve se
    gravou (False = sem pasta configurada ou erro, já registrado no log).
    A leitura fica dentro da trava: duas edições juntas nunca deixam o arquivo
    com a foto mais velha."""
    pasta = pasta_configurada()
    if pasta is None:
        logger.info("celulares_chaves_sem_pasta")
        return False
    async with _trava:
        try:
            celulares = (await session.execute(select(Celular))).scalars().all()
            texto = conteudo(celulares)
            await asyncio.to_thread(gravar, texto, pasta)
        except Exception as e:  # noqa: BLE001 - a edição já foi salva; só o arquivo falhou
            logger.error("celulares_chaves_falhou", erro=type(e).__name__)
            return False
    logger.info("celulares_chaves_gravadas", linhas=texto.count("\n") - 2)
    return True


def bate(texto: str, celular: Celular, *, so_tela: bool = False) -> bool:
    """As linhas DESTE celular em `texto` (um authorized_keys) são exatamente a
    do cadastro (nenhuma, se desativado ou sem chave)? `so_tela` = o arquivo
    do túnel de São Paulo."""
    sufixo = f" davinci-celular-{int(celular.id)}"
    achadas = [x for x in texto.splitlines() if x.endswith(sufixo) and not x.startswith("#")]
    try:
        esperado = (
            [linha(celular.id, celular.chave_publica, so_tela=so_tela)]
            if celular.ativo and celular.chave_publica
            else []
        )
    except ChaveInvalidaError:
        esperado = []
    return achadas == esperado


def linha_em_dia(celular: Celular) -> bool | None:
    """A linha DESTE celular no authorized_keys bate com o cadastro? None = sem
    pasta configurada (máquina local). False também quando o arquivo não existe
    ou não se lê: o Abrir tenta regravar e, se não der, recusa (uma chave velha
    poderia continuar valendo)."""
    pasta = pasta_configurada()
    if pasta is None:
        return None
    try:
        atual = (pasta / ARQUIVO).read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError):
        return False
    return bate(atual, celular)


def situacao_arquivo(esperado: str | None = None) -> str:
    """ "sem_pasta" | "sem_arquivo" | "ok" | "diferente" | "erro" (para a tela)."""
    pasta = pasta_configurada()
    if pasta is None:
        return "sem_pasta"
    try:
        atual = (pasta / ARQUIVO).read_text(encoding="ascii")
    except FileNotFoundError:
        return "sem_arquivo"
    except OSError:
        return "erro"
    if esperado is not None and atual != esperado:
        return "diferente"
    return "ok"
