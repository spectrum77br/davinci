"""MEGA › pasta "dimensões" (M-453): vídeos e fotos de medidas com o link público de cada ARQUIVO.

Pedido do dono (04/12/2026). A pasta é uma só, na raiz da conta, e serve a vários produtos; gravar
o link no produto é a M-452. Nada é apagado nem movido no MEGA por aqui.

O sidecar (infra/megacmd) não diz o tamanho dos arquivos: ele vem do `ls -l` do /debug/ls.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import structlog
from starlette.datastructures import UploadFile

from app.services.mega_fotos import MegaError, sidecar_request
from app.services.mega_midias import extensao_aceita, raiz_da_conta

logger = structlog.get_logger()

# "dimensões" com o õ numa letra só (NFC). Com o código da letra, nenhum editor troca por "o" + "~".
PASTA = "dimens\u00f5es"
# O /upload do sidecar desiste em 1 h: a espera daqui é maior, para o erro dele chegar.
PRAZO_ENVIO = 4000.0
PRAZO_COMANDO = 320.0
# Comandos ao mesmo tempo na leitura: o MEGAcmd é um só para todas as telas.
COMANDOS_JUNTOS = 4
# Um arquivo subindo por vez, também entre pedidos diferentes: juntos, os dois primeiros envios
# criariam duas pastas, e dois de mesmo nome trocariam os links.
_um_por_vez = asyncio.Lock()

# "*" e "?" são curinga no MEGAcmd e aspas quebram o comando; U+FFFD é letra que não deu para ler.
_PROIBIDOS = re.compile(r'[/\\*?"\x00-\x1f\x7f-\x9f\ufffd]')
_PERCENTUAL = re.compile(r"%([0-7][0-9a-fA-F])")
_CABECALHO_LS = re.compile(r"^FLAGS\s+VERS\s+SIZE\s+DATE\s+NAME\s*$", re.MULTILINE)
# ----    2     14851226 21Sep2026 16:00:57 0915_f112.mp4
_LINHA_LS = re.compile(r"([a-z-])([a-z-])[a-z-]{2}\s+(\S+)\s+(\d+|-)\s+(\S+ \d\d:\d\d:\d\d) (.+)")
_RC_NAO_EXISTE = 53


@dataclass(frozen=True)
class Arquivo:
    nome: str
    tamanho: int
    com_link: bool
    versao: str  # versões + data: muda quando o arquivo é substituído


def nome_limpo(original: str | None) -> str | None:
    """O nome com que o arquivo fica no MEGA, ou None se não serve."""
    nome = original or ""
    # O MEGA desfaz os %xx do nome ao gravar ("a%20b" vira "a b") e o navegador manda aspas como
    # %22: o nome sai daqui já desfeito, para ser conferido e devolvido como fica lá. Só até %7f,
    # como o MEGA: "100%ABS" fica como veio.
    while (desfeito := _PERCENTUAL.sub(lambda m: chr(int(m[1], 16)), nome)) != nome:
        nome = desfeito
    nome = unicodedata.normalize("NFC", nome)
    if _PROIBIDOS.search(nome):
        return None
    nome = nome.strip()
    # Mais de 255 bytes não cabe no disco do sidecar.
    if not nome or nome.startswith(".") or len(nome.encode()) > 255:
        return None
    return nome


def _chave(nome: str) -> str:
    """Sem acento, sem maiúsculas e sem espaço nas pontas."""
    letras = unicodedata.normalize("NFKD", nome)
    return "".join(c for c in letras if not unicodedata.combining(c)).casefold().strip()


async def _itens(pasta: str) -> list[dict[str, Any]]:
    resp = await sidecar_request(
        "GET", "/folders", params={"root": pasta}, timeout=2 * PRAZO_COMANDO
    )
    return resp["items"]


async def _achar_pasta() -> str | None:
    """A pasta no MEGA. Uma parecida (dimensoes, Dimensões) vale como ela: não nasce outra."""
    parecidas = [
        i
        for i in await _itens(raiz_da_conta())
        if i["is_folder"] and _chave(i["name"]) == _chave(PASTA)
    ]
    parecidas.sort(key=lambda i: i["name"] != PASTA)
    return parecidas[0]["path"] if parecidas else None


async def _ls(caminho: str) -> str:
    resp = await sidecar_request(
        "GET", "/debug/ls", params={"path": caminho, "long": "true"}, timeout=PRAZO_COMANDO
    )
    if resp["rc"] == _RC_NAO_EXISTE:
        return ""
    if resp["rc"] != 0:
        raise MegaError(f"o MEGA não abriu {caminho}: {str(resp['out'])[-300:]}")
    return resp["out"]


def _arquivos(saida: str) -> list[Arquivo]:
    return [
        Arquivo(nome=m[6], tamanho=int(m[4]), com_link=m[2] == "e", versao=f"{m[3]} {m[5]}")
        for linha in saida.split("\n")
        if (m := _LINHA_LS.fullmatch(linha)) and m[1] == "-"
    ]


async def _ver(pasta: str, nome: str) -> Arquivo | None:
    return next((a for a in _arquivos(await _ls(f"{pasta}/{nome}")) if a.nome == nome), None)


async def _link(pasta: str, nome: str) -> str:
    if _PROIBIDOS.search(nome):  # posto direto no MEGA: com curinga viria o link de outro arquivo
        raise MegaError("Nome com * ? \\ ou aspas: renomeie no MEGA")
    resp = await sidecar_request(
        "POST", "/export", json={"path": f"{pasta}/{nome}"}, timeout=PRAZO_COMANDO
    )
    return str(resp["url"])


async def _aos_poucos(fazer: Callable[[Any], Awaitable[Any]], itens: Iterable[Any]) -> list[Any]:
    vagas = asyncio.Semaphore(COMANDOS_JUNTOS)

    async def um(item: Any) -> Any:
        async with vagas:
            return await fazer(item)

    return await asyncio.gather(*(um(i) for i in itens))


async def listar() -> list[dict[str, Any]]:
    """As fotos e os vídeos da pasta, A–Z, com o link de cada um (criado se faltar)."""
    pasta = await _achar_pasta()
    if pasta is None:
        return []
    saida = await _ls(pasta)
    achados = {a.nome: a for a in _arquivos(saida) if extensao_aceita("fotos", a.nome)}
    if saida and not _CABECALHO_LS.search(saida):
        # Pasta grande: o sidecar corta o começo da lista. Os que faltam são vistos um a um.
        faltam = [
            i["name"]
            for i in await _itens(pasta)
            if i["name"] not in achados and extensao_aceita("fotos", i["name"])
        ]

        async def ver(nome: str) -> Arquivo | None:
            # O sidecar tira o espaço do começo da lista, que pode ser do nome do primeiro.
            return await _ver(pasta, nome) or await _ver(pasta, f" {nome}")

        achados |= {a.nome: a for a in await _aos_poucos(ver, faltam) if a}

    async def com_link(a: Arquivo) -> dict[str, Any]:
        item: dict[str, Any] = {"nome": a.nome, "tamanho": a.tamanho, "link": None}
        try:
            item["link"] = await _link(pasta, a.nome)
        except MegaError as exc:
            item["erro"] = exc.message
        return item

    em_ordem = sorted(achados.values(), key=lambda a: (_chave(a.nome), a.nome))
    return await _aos_poucos(com_link, em_ordem)


async def _nome_no_mega(
    pasta: str, nome: str, tamanho: int | None, antes: Arquivo | None, conhecidos: set[str]
) -> str:
    """O nome com que o arquivo ficou. Nome repetido vira versão nova do mesmo arquivo; se o MEGA
    guardar os dois, é o arquivo novo do mesmo tamanho."""
    depois = await _ver(pasta, nome)
    if depois and depois != antes:
        return nome
    for item in await _itens(pasta):
        if item["name"] not in conhecidos | {nome}:
            novo = await _ver(pasta, item["name"])
            if novo and novo.tamanho == tamanho:
                return novo.nome
    return nome


async def enviar(arquivos: list[tuple[str, UploadFile]]) -> list[dict[str, Any]]:
    """Sobe um por vez, na ordem, e devolve {nome, tamanho, link} (com `link_antigo` se substituiu
    um que já tinha link) ou {nome, erro}. A falha de um não para os outros."""
    try:
        pasta = await _achar_pasta()
        conhecidos = {i["name"] for i in await _itens(pasta)} if pasta else set()
    except MegaError as exc:
        return [{"nome": nome, "erro": exc.message} for nome, _ in arquivos]
    # O /upload cria a pasta (`mega-mkdir -p`) no primeiro envio.
    pasta = pasta or f"{raiz_da_conta().rstrip('/')}/{PASTA}"

    saida = []
    for nome, arquivo in arquivos:
        item: dict[str, Any] = {"nome": nome}
        try:
            async with _um_por_vez:
                antes = await _ver(pasta, nome)
                link_antigo = await _link(pasta, nome) if antes and antes.com_link else None
                tipo = arquivo.content_type or "application/octet-stream"
                await sidecar_request(
                    "POST",
                    "/upload",
                    data={"dest": pasta},
                    files=[("files", (nome, arquivo.file, tipo))],
                    timeout=PRAZO_ENVIO,
                )
                if link_antigo:
                    item["link_antigo"] = link_antigo
                with suppress(MegaError):  # já subiu: sem essa conferência, vale o próprio nome
                    item["nome"] = await _nome_no_mega(pasta, nome, arquivo.size, antes, conhecidos)
                conhecidos.add(item["nome"])
                item |= {"tamanho": arquivo.size, "link": await _link(pasta, item["nome"])}
        except Exception as exc:  # noqa: BLE001 — os links dos que já subiram não se perdem
            item["erro"] = str(exc) or type(exc).__name__
            logger.warning("midias_dimensoes_falhou", nome=nome, erro=item["erro"][:300])
        saida.append(item)
    return saida
