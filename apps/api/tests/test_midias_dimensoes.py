"""M-453 (04/12/2026): as rotas da pasta "dimensões" do MEGA.

O MEGA é falso (pastas e arquivos em memória), mas o sidecar é o de verdade: as rotas de
infra/megacmd/app.py rodam com o `run` trocado, e o DaVinci fala com ele por HTTP como em produção
(multipart, X-Sidecar-Token, arquivo em disco). A saída do `mega-ls -l` segue a de produção.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import time
import types
import unicodedata
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import User, UserRole, UserStatus
from app.services import mega_fotos

URL = "/api/midias-dimensoes"
PASTA = "/dimensões"  # o õ numa letra só

_SIDECAR_PATH = Path(__file__).resolve().parents[3] / "infra" / "megacmd" / "app.py"
_spec = importlib.util.spec_from_file_location("megacmd_sidecar_m453", _SIDECAR_PATH)
SIDECAR = importlib.util.module_from_spec(_spec)
sys.modules["megacmd_sidecar_m453"] = SIDECAR
_spec.loader.exec_module(SIDECAR)


class MegaFalso:
    def __init__(self) -> None:
        self.pastas: list[str] = ["/Celular", "/Malas", "/Produtos 2"]
        self.arquivos: dict[str, dict[str, Any]] = {}
        self.exportados: list[str] = []
        self.chamadas: list[tuple[str, float]] = []  # (rota do sidecar, espera máxima)
        self.enviados: list[Any] = []  # os arquivos que o DaVinci mandou (para ver se fechou)
        self.tokens: set[str] = set()
        self.falha_no_put: set[str] = set()
        self.falha_no_link: set[str] = set()
        self.guarda_os_dois = False
        self.fora_do_ar = False
        self.antes_da_lista = ""
        self.depois_da_lista = ""
        self._hora = 0

    def arquivo(self, caminho: str, tamanho: int = 10, link: str | None = None) -> None:
        self._hora += 1
        vers = self.arquivos.get(caminho, {}).get("vers", 0) + 1
        self.arquivos[caminho] = {
            "vers": vers,
            "tamanho": tamanho,
            "data": f"04Dec2026 20:{self._hora // 60:02d}:{self._hora % 60:02d}",
            "link": link,
        }

    def _linha(self, caminho: str) -> str:
        nome = caminho.rsplit("/", 1)[-1]
        a = self.arquivos.get(caminho)
        if a is None:
            return f"d---    -            - 07Sep2026 20:25:49 {nome}"
        flags = "-ep-" if a["link"] else "----"
        return f"{flags} {a['vers']:4} {a['tamanho']:12} {a['data']} {nome}"

    def run(self, cmd: list[str], *, timeout: int = 0, input_text: str | None = None):
        prog, alvo = cmd[0], cmd[-1]
        tudo = [*self.pastas, *self.arquivos]
        if prog == "mega-ls":
            if alvo != "/" and alvo not in tudo:
                return 53, f'[err: 20:00:00] Couldn\'t find "{alvo}"'
            prefixo = alvo.rstrip("/") + "/"
            filhos = [c for c in tudo if c.startswith(prefixo) and "/" not in c[len(prefixo) :]]
            if alvo in self.arquivos:
                filhos = [alvo]
            if "-l" not in cmd:
                return 0, "\n".join(c.rsplit("/", 1)[-1] for c in filhos).strip()
            if not filhos:
                return 0, ""
            cabecalho = "FLAGS VERS      SIZE            DATE       NAME"
            linhas = [cabecalho, *(self._linha(c) for c in filhos)]
            return 0, (self.antes_da_lista + "\n".join(linhas) + self.depois_da_lista).strip()
        if prog == "mega-export":
            if alvo not in tudo or alvo.rsplit("/", 1)[-1] in self.falha_no_link:
                return 53, "export falhou"
            assert alvo in self.arquivos, "o link é do arquivo, nunca da pasta"
            if "-a" not in cmd:
                self.exportados.append(alvo)
            elif not self.arquivos[alvo]["link"]:
                self.arquivos[alvo]["link"] = f"https://mega.nz/file/{uuid.uuid4().hex[:8]}#chave"
            link = self.arquivos[alvo]["link"]
            return (0, f"Exported {alvo}: {link}") if link else (0, f"{alvo} is not exported")
        if prog == "mega-mkdir":
            if alvo not in self.pastas:
                self.pastas.append(alvo)
            return 0, ""
        if prog == "mega-put":
            for local in cmd[2:-1]:
                nome = Path(local).name
                if nome in self.falha_no_put:
                    return 1, "sem espaço na conta"
                destino = alvo + nome
                if self.guarda_os_dois and destino in self.arquivos:
                    destino = alvo + nome.replace(".", " (1).")
                self.arquivo(destino, Path(local).stat().st_size)
            return 0, ""
        raise AssertionError(f"comando inesperado: {cmd}")


@pytest.fixture
def mega(monkeypatch: pytest.MonkeyPatch) -> MegaFalso:
    falso = MegaFalso()
    monkeypatch.setattr(SIDECAR, "run", falso.run)
    monkeypatch.setattr(get_settings(), "mega_sidecar_token", "token-de-teste")
    monkeypatch.setattr(get_settings(), "mega_fotos_root", "/")

    class Cliente(AsyncClient):
        def __init__(self, **kw: Any) -> None:
            transporte = httpx.ASGITransport(app=SIDECAR.app, raise_app_exceptions=False)
            super().__init__(transport=transporte, **kw)

        async def request(self, method: str, url: str, **kw: Any) -> httpx.Response:
            falso.chamadas.append((url, self.timeout.read))
            falso.tokens.add(self.headers.get("X-Sidecar-Token", ""))
            falso.enviados += [f for _campo, (_nome, f, _tipo) in kw.get("files") or []]
            if falso.fora_do_ar:
                raise httpx.ConnectError("fora do ar")
            return await super().request(method, url, **kw)

    monkeypatch.setattr(
        mega_fotos,
        "httpx",
        types.SimpleNamespace(
            AsyncClient=Cliente, Timeout=httpx.Timeout, HTTPError=httpx.HTTPError
        ),
    )
    return falso


async def _usuario(db: AsyncSession, role: UserRole) -> User:
    email = f"m453-{uuid.uuid4().hex[:8]}@davinci-test.com"
    tudo = {"tabela_precos_produtos": {"view": True, "edit": True, "delete": True}}
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=role,
        status=UserStatus.ACTIVE,
        permissions=tudo,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def admin(db: AsyncSession, auth_as: Callable[[User | None], None]) -> User:
    u = await _usuario(db, UserRole.ADMIN)
    auth_as(u)
    return u


def _f(nome: str, conteudo: bytes = b"0123456789") -> tuple[str, tuple[str, bytes]]:
    return ("files", (nome, conteudo))


# ─────────────── quem pode ───────────────


async def test_so_o_administrador(
    client: AsyncClient,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    mega: MegaFalso,
):
    auth_as(await _usuario(db, UserRole.USER))
    assert (await client.post(f"{URL}/upload", files=[_f("a.mp4")])).status_code == 403
    assert (await client.get(URL)).status_code == 403
    assert mega.chamadas == []


# ─────────────── envio ───────────────


async def test_envia_na_ordem_com_o_link_de_cada_arquivo(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    r = await client.post(
        f"{URL}/upload", files=[_f("caixa-24.mp4", b"x" * 24), _f("Medição 20.JPG", b"x" * 20)]
    )
    assert r.status_code == 200, r.text
    a, b = r.json()
    assert a == {
        "nome": "caixa-24.mp4",
        "tamanho": 24,
        "link": mega.arquivos[f"{PASTA}/caixa-24.mp4"]["link"],
    }
    assert b == {
        "nome": "Medição 20.JPG",
        "tamanho": 20,
        "link": mega.arquivos[f"{PASTA}/Medição 20.JPG"]["link"],
    }
    # O link pedido é o do arquivo, nunca o da pasta.
    assert mega.exportados == [f"{PASTA}/caixa-24.mp4", f"{PASTA}/Medição 20.JPG"]
    assert mega.tokens == {"token-de-teste"}

    # Um por vez, esperando mais que a 1 h do sidecar; o temporário é fechado (e apagado) no fim.
    envios = [espera for rota, espera in mega.chamadas if rota == "/upload"]
    assert len(envios) == 2 and min(envios) > 3600
    assert len(mega.enviados) == 2 and all(f.closed for f in mega.enviados)


async def test_a_pasta_nasce_uma_vez_com_o_acento_certo(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    antes = list(mega.pastas)
    for nome in ("a.mp4", "b.mp4"):
        assert (await client.post(f"{URL}/upload", files=[_f(nome)])).status_code == 200
    assert [p for p in mega.pastas if p not in antes] == [PASTA]
    assert unicodedata.is_normalized("NFC", mega.pastas[-1])


@pytest.mark.parametrize("parecida", ["dimensoes", "Dimensões", "dimensões", "DIMENSÕES"])
async def test_pasta_parecida_e_usada_em_vez_de_criar_outra(
    client: AsyncClient, admin: User, mega: MegaFalso, parecida: str
):
    mega.pastas.append(f"/{parecida}")
    antes = list(mega.pastas)
    assert (await client.post(f"{URL}/upload", files=[_f("a.mp4")])).status_code == 200
    assert mega.pastas == antes and list(mega.arquivos) == [f"/{parecida}/a.mp4"]
    assert [i["nome"] for i in (await client.get(URL)).json()] == ["a.mp4"]


async def test_com_duas_pastas_vale_a_de_nome_certo(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas += ["/Dimensoes", PASTA]
    assert (await client.post(f"{URL}/upload", files=[_f("a.mp4")])).status_code == 200
    assert list(mega.arquivos) == [f"{PASTA}/a.mp4"]


async def test_nome_com_acento_separado_vira_nfc(client: AsyncClient, admin: User, mega: MegaFalso):
    r = await client.post(f"{URL}/upload", files=[_f("medição.mp4")])
    assert r.json()[0]["nome"] == "medição.mp4"
    assert list(mega.arquivos) == [f"{PASTA}/medição.mp4"]


async def test_nome_com_percentual_sai_como_fica_no_mega(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    r = await client.post(f"{URL}/upload", files=[_f("caixa%20azul 100%.mp4")])
    assert r.json()[0]["nome"] == "caixa azul 100%.mp4"
    assert list(mega.arquivos) == [f"{PASTA}/caixa azul 100%.mp4"]


# O MEGA só desfaz %xx de letra sem acento: estes ficam lá como vieram.
@pytest.mark.parametrize(
    "nome", ["mala 100%ABS.jpg", "30%de desconto.mp4", "20%cashback.jpg", "medi%C3%A7%C3%A3o.mp4"]
)
async def test_percentual_que_nao_e_codigo_fica_no_nome(
    client: AsyncClient, admin: User, mega: MegaFalso, nome: str
):
    r = await client.post(f"{URL}/upload", files=[_f(nome)])
    assert r.status_code == 200 and r.json()[0]["nome"] == nome
    de_novo = await client.post(f"{URL}/upload", files=[_f(nome)])
    assert de_novo.json()[0]["link_antigo"] == r.json()[0]["link"]
    assert list(mega.arquivos) == [f"{PASTA}/{nome}"]


# ─────────────── recusas: nada sobe ───────────────


async def test_quantidade(client: AsyncClient, admin: User, mega: MegaFalso):
    recusa = {"code": "quantidade_invalida", "message": "Mande de 1 a 60 arquivos"}
    for pedido in (
        {},
        {"data": {"files": ""}},
        {"json": {}},
        {"files": [("outro", ("a.mp4", b"x"))]},
        {"files": [_f(f"{i}.jpg") for i in range(61)]},
    ):
        r = await client.post(f"{URL}/upload", **pedido)
        assert r.status_code == 400 and r.json()["detail"] == recusa
    assert mega.chamadas == []

    r = await client.post(f"{URL}/upload", files=[_f(f"{i}.jpg") for i in range(60)])
    assert r.status_code == 200
    assert [i["nome"] for i in r.json()] == [f"{i}.jpg" for i in range(60)]


@pytest.mark.parametrize("nome", ["planilha.xlsx", "video.mp4.exe", "sem extensao", "arte.pdf"])
async def test_extensao_recusa_o_lote_inteiro(
    client: AsyncClient, admin: User, mega: MegaFalso, nome: str
):
    r = await client.post(f"{URL}/upload", files=[_f("boa.mp4"), _f(nome)])
    assert r.status_code == 400
    assert r.json()["detail"] == {
        "code": "tipo_nao_aceito",
        "message": f"Tipo de arquivo não aceito: {nome}",
    }
    assert mega.chamadas == []


@pytest.mark.parametrize(
    "nome",
    [
        "../Produtos 2/x.mp4",
        "/x.mp4",
        "pasta/x.mp4",
        "\\x.mp4",
        "pasta\\x.mp4",
        "..%2fx.mp4",
        ".x.mp4",
        ".mp4",
        "  ",
        "x*.mp4",
        "x?.mp4",
        "é" * 126 + ".mp4",  # 256 bytes: não cabe no disco do sidecar
    ],
)
async def test_nome_invalido_recusa_o_lote_inteiro(
    client: AsyncClient, admin: User, mega: MegaFalso, nome: str
):
    r = await client.post(f"{URL}/upload", files=[_f("boa.mp4"), _f(nome)])
    assert r.status_code == 400
    assert r.json()["detail"] == {
        "code": "nome_invalido",
        "message": f"Nome de arquivo inválido: {nome}",
    }
    assert mega.chamadas == []


# Como chegam no pedido: o navegador e o httpx escapam aspas e controle, o curl antigo manda \".
@pytest.mark.parametrize(
    "cru", ["", 'a\\"b.mp4', "a%22b.mp4", "a%0Ab.mp4", "a%00b.mp4", "a\x1bb.mp4"]
)
async def test_nome_vazio_com_aspas_ou_controle(
    client: AsyncClient, admin: User, mega: MegaFalso, cru: str
):
    corpo = (
        f'--lim\r\nContent-Disposition: form-data; name="files"; filename="{cru}"\r\n'
        "Content-Type: video/mp4\r\n\r\nx\r\n--lim--\r\n"
    )
    r = await client.post(
        f"{URL}/upload",
        content=corpo.encode(),
        headers={"Content-Type": "multipart/form-data; boundary=lim"},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["message"].startswith("Nome de arquivo inválido: ")
    assert mega.chamadas == []


# ─────────────── falhas ───────────────


async def test_falha_em_um_nao_para_os_outros(client: AsyncClient, admin: User, mega: MegaFalso):
    mega.falha_no_put = {"b.mp4"}
    mega.falha_no_link = {"c.mp4"}
    r = await client.post(f"{URL}/upload", files=[_f(f"{n}.mp4") for n in "abcd"])
    assert r.status_code == 200
    a, b, c, d = r.json()
    assert a["link"] and d["link"]
    assert b == {"nome": "b.mp4", "erro": "sem espaço na conta"}
    assert c == {"nome": "c.mp4", "erro": "export falhou"}
    assert len(mega.enviados) == 4 and all(f.closed for f in mega.enviados)


async def test_todos_falharam(client: AsyncClient, admin: User, mega: MegaFalso):
    mega.falha_no_put = {"a.mp4", "b.mp4"}
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4"), _f("b.mp4")])
    assert r.status_code == 502
    assert r.json()["detail"]["arquivos"] == [
        {"nome": "a.mp4", "erro": "sem espaço na conta"},
        {"nome": "b.mp4", "erro": "sem espaço na conta"},
    ]
    assert len(mega.enviados) == 2 and all(f.closed for f in mega.enviados)


async def test_subiu_e_so_a_conferencia_do_nome_falhou(
    client: AsyncClient, admin: User, mega: MegaFalso, monkeypatch: pytest.MonkeyPatch
):
    subiu = []

    def put_e_depois_sem_lista(cmd: list[str], **kw: Any):
        if subiu and cmd[0] == "mega-ls":
            return 124, "timeout after 300s"
        if cmd[0] == "mega-put":
            subiu.append(cmd)
        return mega.run(cmd, **kw)

    monkeypatch.setattr(SIDECAR, "run", put_e_depois_sem_lista)
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4")])
    assert r.status_code == 200
    link = mega.arquivos[f"{PASTA}/a.mp4"]["link"]
    assert link and r.json() == [{"nome": "a.mp4", "tamanho": 10, "link": link}]


async def test_sidecar_fora_do_ar(client: AsyncClient, admin: User, mega: MegaFalso):
    mega.fora_do_ar = True
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4")])
    assert r.status_code == 502
    assert "inacessível" in r.json()["detail"]["arquivos"][0]["erro"]
    assert (await client.get(URL)).status_code == 503


# ─────────────── nome repetido ───────────────


async def test_repetido_substitui_e_traz_o_link_antigo(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    primeiro = (await client.post(f"{URL}/upload", files=[_f("caixa-20.mp4")])).json()[0]
    assert "link_antigo" not in primeiro

    r = await client.post(f"{URL}/upload", files=[_f("caixa-20.mp4", b"novo")])
    segundo = r.json()[0]
    assert segundo["link_antigo"] == primeiro["link"] != segundo["link"]
    assert segundo["tamanho"] == 4
    assert (await client.get(URL)).json() == [
        {"nome": "caixa-20.mp4", "tamanho": 4, "link": segundo["link"]}
    ]


async def test_dois_envios_juntos(
    client: AsyncClient, admin: User, mega: MegaFalso, monkeypatch: pytest.MonkeyPatch
):
    def mkdir_devagar(cmd: list[str], **kw: Any):
        # Como o MEGAcmd: confere se a pasta existe e só depois cria.
        if cmd[0] == "mega-mkdir" and cmd[-1] not in mega.pastas:
            time.sleep(0.2)
            mega.pastas.append(cmd[-1])
        return mega.run(cmd, **kw)

    monkeypatch.setattr(SIDECAR, "run", mkdir_devagar)
    respostas = await asyncio.gather(
        *(client.post(f"{URL}/upload", files=[_f("a.mp4", b"x" * n)]) for n in (11, 22))
    )
    assert mega.pastas.count(PASTA) == 1
    primeiro, segundo = sorted((r.json()[0] for r in respostas), key=lambda i: "link_antigo" in i)
    assert segundo["link_antigo"] == primeiro["link"] != segundo["link"]
    assert segundo["tamanho"] == mega.arquivos[f"{PASTA}/a.mp4"]["tamanho"]


async def test_repetido_sem_link_nao_cria_link_a_toa(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    mega.arquivo(f"{PASTA}/a.mp4")
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4")])
    assert set(r.json()[0]) == {"nome", "tamanho", "link"}
    assert mega.exportados == [f"{PASTA}/a.mp4"]  # só depois de subir


async def test_link_novo_falhou_o_antigo_nao_se_perde(
    client: AsyncClient, admin: User, mega: MegaFalso, monkeypatch: pytest.MonkeyPatch
):
    mega.pastas.append(PASTA)
    mega.arquivo(f"{PASTA}/a.mp4", link="https://mega.nz/file/velho#chave")

    def put_e_depois_sem_link(cmd: list[str], **kw: Any):
        if cmd[0] == "mega-put":
            mega.falha_no_link = {"a.mp4"}
        return mega.run(cmd, **kw)

    monkeypatch.setattr(SIDECAR, "run", put_e_depois_sem_link)
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4"), _f("b.mp4")])
    assert r.json()[0] == {
        "nome": "a.mp4",
        "link_antigo": "https://mega.nz/file/velho#chave",
        "erro": "export falhou",
    }


async def test_se_o_mega_guardar_os_dois_volta_o_nome_final(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    mega.arquivo(f"{PASTA}/a.mp4", 99, link="https://mega.nz/file/velho#chave")
    mega.arquivo(f"{PASTA}/outro.mp4", 10)
    mega.guarda_os_dois = True
    r = await client.post(f"{URL}/upload", files=[_f("a.mp4")])
    assert r.json() == [
        {
            "nome": "a (1).mp4",
            "tamanho": 10,
            "link": mega.arquivos[f"{PASTA}/a (1).mp4"]["link"],
            "link_antigo": "https://mega.nz/file/velho#chave",
        }
    ]


# ─────────────── lista ───────────────


async def test_lista_sem_pasta_e_com_pasta_vazia(client: AsyncClient, admin: User, mega: MegaFalso):
    antes = list(mega.pastas)
    r = await client.get(URL)
    assert r.status_code == 200 and r.json() == [] and mega.pastas == antes
    mega.pastas.append(PASTA)
    assert (await client.get(URL)).json() == []


async def test_lista_em_ordem_e_cria_o_link_que_falta(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas += [PASTA, f"{PASTA}/antigos"]
    mega.arquivo(f"{PASTA}/caixa-24.mp4", 24)
    mega.arquivo(f"{PASTA}/água.jpg", 1)
    mega.arquivo(f"{PASTA}/Caixa-20.mp4", 20, link="https://mega.nz/file/pronto#chave")
    mega.arquivo(f"{PASTA}/b  dois espaços.mp4", 2)
    mega.arquivo(f"{PASTA}/Thumbs.db", 3)
    mega.arquivo(f"{PASTA}/antigos/velho.mp4", 4)
    mega.antes_da_lista = f"{PASTA}: \n"
    mega.depois_da_lista = "\n[warn: 20:00:00] aviso do MEGAcmd"
    r = await client.get(URL)
    assert [(i["nome"], i["tamanho"]) for i in r.json()] == [
        ("água.jpg", 1),
        ("b  dois espaços.mp4", 2),
        ("Caixa-20.mp4", 20),
        ("caixa-24.mp4", 24),
    ]
    assert r.json()[2]["link"] == "https://mega.nz/file/pronto#chave"
    assert all(i["link"] == mega.arquivos[f"{PASTA}/{i['nome']}"]["link"] for i in r.json())
    # Nada de link público para o que não é foto nem vídeo da pasta.
    assert not mega.arquivos[f"{PASTA}/Thumbs.db"]["link"]
    assert not mega.arquivos[f"{PASTA}/antigos/velho.mp4"]["link"]


async def test_pasta_grande_nao_perde_ninguem(client: AsyncClient, admin: User, mega: MegaFalso):
    # O /debug/ls devolve só os últimos 8000 caracteres.
    mega.pastas.append(PASTA)
    for i in range(200):
        mega.arquivo(f"{PASTA}/caixa-{i:03d}.mp4", i)
    r = await client.get(URL)
    assert [(i["nome"], i["tamanho"]) for i in r.json()] == [
        (f"caixa-{i:03d}.mp4", i) for i in range(200)
    ]


async def test_pasta_grande_com_espaco_no_comeco_do_nome(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    for nome in (" foto.mp4", *(f"caixa-{i:03d}.mp4" for i in range(200))):
        mega.arquivo(f"{PASTA}/{nome}")
    itens = (await client.get(URL)).json()
    assert len(itens) == 201 and all(i["link"] for i in itens)
    assert " foto.mp4" in [i["nome"] for i in itens]


async def test_lista_cortada_no_meio_de_um_nome_com_flags(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    for i in range(200):
        mega.arquivo(f"{PASTA}/caixa-{i:03d}{' xFLAGS y' if i == 100 else ''}.mp4")
    _rc, saida = mega.run(["mega-ls", "-l", PASTA])
    # O aviso no fim empurra o corte dos 8000 para bem antes de "FLAGS y".
    sobra = 8000 - len(saida[saida.index("FLAGS y") :])
    mega.depois_da_lista = "\n" + "x" * (sobra - 1)
    assert len((await client.get(URL)).json()) == 200


async def test_curinga_no_nome_nao_traz_o_link_de_outro(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    mega.arquivo(f"{PASTA}/medida1.jpg", link="https://mega.nz/file/medida1#chave")
    mega.arquivo(f"{PASTA}/medida?.jpg")
    errado, certo = (await client.get(URL)).json()[::-1]
    assert certo["link"] == "https://mega.nz/file/medida1#chave"
    assert errado["nome"] == "medida?.jpg" and errado["link"] is None
    assert errado["erro"].endswith("renomeie no MEGA")
    assert mega.exportados == [f"{PASTA}/medida1.jpg"]


async def test_link_que_falhou_nao_derruba_a_lista(
    client: AsyncClient, admin: User, mega: MegaFalso
):
    mega.pastas.append(PASTA)
    mega.arquivo(f"{PASTA}/a.mp4")
    mega.arquivo(f"{PASTA}/b.mp4")
    mega.falha_no_link = {"a.mp4"}
    a, b = (await client.get(URL)).json()
    assert a == {"nome": "a.mp4", "tamanho": 10, "link": None, "erro": "export falhou"}
    assert b["link"]
