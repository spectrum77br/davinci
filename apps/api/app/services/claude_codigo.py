"""Conector do Claude — ler o código do DaVinci (SÓ LEITURA).

Eduardo, 10/12/2026: o Claude do chefe (conector "harry potter") pedia mudanças
sem ver o código — "as mudanças que ele está fazendo quase sempre têm problema
porque não consulta o código e algumas coisas já têm". Agora ele procura, lê e
lista o código antes de pedir (`ver_pastas_do_codigo`, `buscar_no_codigo`,
`ler_arquivo_do_codigo`, em services/claude_tarefas.py).

Onde está o código no servidor:
  * apps/api → o código da própria api, dentro da imagem (/app);
  * apps/web → a pasta da tela do /opt/davinci, montada SÓ LEITURA em
    /codigo/web (docker-compose.yml). Sem a montagem, a tela fica de fora e a
    resposta diz isso.

Travas:
  * só administradores, duas leituras por vez e sem segurar o banco
    (claude_tarefas + o roteador do MCP);
  * só as pastas e extensões de código da lista abaixo — nada de .env, chave,
    pasta escondida, node_modules, .nuxt, .output;
  * o caminho é conferido depois de resolver links: nada sai da raiz, e link
    no meio do caminho é recusado;
  * segredo com cara conhecida sai como [oculto] ANTES de tudo: a busca compara
    com o texto já mascarado (não dá para adivinhar o segredo pela contagem) e
    o corte de linha comprida vem depois da máscara;
  * tamanho: a busca mostra até 80 linhas, a leitura até 400 linhas por vez, e
    a resposta fica abaixo de ~48 KB.
"""

from __future__ import annotations

import difflib
import os
import re
import threading
import time
import unicodedata
from collections.abc import Iterator
from pathlib import Path

CAMINHO_OK = re.compile(r"^[A-Za-z0-9_./@+\[\]-]+$")
EXTENSOES = frozenset(
    {
        ".py", ".vue", ".ts", ".js", ".mjs", ".cjs", ".sql", ".md", ".json", ".html", ".css",
        ".txt", ".csv",
    }
)  # fmt: skip
# Pasta que nunca entra (gerada, dependência ou cache), em qualquer nível.
PASTAS_PULADAS = frozenset(
    {
        "node_modules", ".nuxt", ".output", "__pycache__", ".venv", "venv", "dist", ".git",
        ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache",
    }
)  # fmt: skip
# O que pode ser lido em cada raiz: o primeiro pedaço do caminho dentro dela.
PERMITIDO: dict[str, dict[str, tuple[str, ...]]] = {
    "apps/api": {
        "pastas": ("app", "alembic", "tests", "erp_local_tests"),
        "arquivos": (),
    },
    "apps/web": {
        "pastas": (
            "pages", "components", "composables", "stores", "lib", "utils", "layouts",
            "middleware", "plugins", "assets", "tests", "e2e",
        ),
        "arquivos": ("app.vue", "nuxt.config.ts", "package.json", "tailwind.config.ts"),
    },
}  # fmt: skip
# Pastas de teste: fora da busca, a não ser que peçam (são metade do código).
PASTAS_DE_TESTE: dict[str, tuple[str, ...]] = {
    "apps/api": ("tests", "erp_local_tests"),
    "apps/web": ("tests", "e2e"),
}
DESCRICAO_PASTAS: dict[str, str] = {
    "apps/web/pages": "as telas; o arquivo é a rota (pages/logistica.vue = /logistica)",
    "apps/web/components": "pedaços de tela usados pelas páginas",
    "apps/web/composables": "funções da tela que chamam o servidor",
    "apps/web/stores": "estado da tela (login, filtros)",
    "apps/web/lib": "regras e textos usados pela tela",
    "apps/web/layouts": "moldura das telas (menu lateral)",
    "apps/web/tests": "testes da tela",
    "apps/api/app/routers": "rotas do servidor (o que cada tela chama, /api/...)",
    "apps/api/app/services": "regras do sistema (robôs, cálculos, integrações)",
    "apps/api/app/models": "tabelas do banco",
    "apps/api/app/erp_local": (
        'o ERP próprio: as telas Estoque (/erp-produtos; antes "Produtos 2") e Pedidos '
        "(/erp-pedidos) abrem num quadro (components/ErpTelas.vue → /erp); a tela está em "
        "erp_local/static/*.js (Estoque: product-list.js e product-*.js; Pedidos: pedidos2*.js) "
        "e a regra em erp_local/*.py. Não confundir com o Controle de Estoque "
        "(apps/web/pages/controle-estoque.vue)"
    ),
    "apps/api/alembic": "mudanças no banco (versions/, a mais nova tem o maior número)",
    "apps/api/tests": "testes do servidor",
}

MAX_TEXTO_BUSCA = 200
MAX_LINHAS_BUSCA = 80
MAX_POR_ARQUIVO = 6
MAX_ARQUIVOS_RESTO = 30
MAX_LINHA = 240
MAX_ARQUIVO_BUSCA = 2 * 1024 * 1024
MAX_ARQUIVO_LEITURA = 6 * 1024 * 1024
MAX_LINHAS_LEITURA = 400
MAX_LINHA_LEITURA = 400  # tamanho de cada pedaço de uma linha comprida
MAX_LINHA_LEITURA_TOTAL = 16000  # depois disso a linha é cortada (arquivo de dados)
MAX_RESPOSTA = 48 * 1024
MAX_ITENS_PASTA = 2000
TEMPO_BUSCA_S = 12.0


class CodigoInvalidoError(Exception):
    """Mensagem para o Claude repassar (caminho fora da lista, arquivo que não existe…)."""


# ---------------------------------------------------------------- segredos

# Segredo com cara conhecida → [oculto]. Começou da lista do robô das perguntas
# (apps/mudancas-robo/rodada.py, `ocultar_segredos`): lá é a segunda trava da
# resposta; aqui é a única, porque o texto sai direto do arquivo. Revista em
# 10/12/2026 com a verificação na produção (formatos que escapavam e texto
# que era escondido sem ser segredo).
# Cada regra: (gatilho barato — texto que o segredo tem de conter, ou None —,
# regex, troca). A regra só roda no arquivo que tem o gatilho (a busca mascara
# ~40 MB de código de uma vez).
_SEGREDOS: list[tuple[tuple[str, ...] | None, re.Pattern[str], str]] = [
    (("sk-",), re.compile(r"(?<![\w-])sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"), "[oculto]"),
    (
        ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
        "[oculto]",
    ),
    (("github_pat_",), re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[oculto]"),
    (("AKIA",), re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[oculto]"),
    (("xox",), re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[oculto]"),
    (
        ("eyJ",),
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
        "[oculto]",
    ),
    (None, re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"), "[oculto]"),  # bot do Telegram
    # Marketplaces e nuvens: Mercado Livre/Pago, Stripe, Google, Amazon (LWA), Meta.
    (("APP_USR-",), re.compile(r"\bAPP_USR-\d{6,}-[\w-]{6,}"), "[oculto]"),
    (("TG-",), re.compile(r"\bTG-[0-9a-f]{20,}[\w-]*"), "[oculto]"),
    (("_live_",), re.compile(r"\b(?:sk|rk|pk)_live_[A-Za-z0-9]{16,}"), "[oculto]"),
    (("AIza",), re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "[oculto]"),
    (("Atz",), re.compile(r"\bAtz[ra]\|[A-Za-z0-9_|-]{20,}"), "[oculto]"),
    (("amzn1.oa2-cs",), re.compile(r"\bamzn1\.oa2-cs\.v1\.[0-9a-f]{20,}"), "[oculto]"),
    (("EAA",), re.compile(r"\bEAA[A-Za-z0-9]{30,}"), "[oculto]"),
    # Bearer/Basic seguido de credencial (com algum dígito; "Bearer {token}" fica).
    (
        ("Bearer", "bearer", "BEARER"),
        re.compile(r"(?i)(?<=\bbearer )(?=[\w.~+/=-]*\d)[\w.~+/=-]{16,}"),
        "[oculto]",
    ),
    (
        ("Basic", "basic", "BASIC"),
        re.compile(r"(?i)(?<=\bbasic )(?=[A-Za-z0-9+/=]*\d)[A-Za-z0-9+/=]{16,}"),
        "[oculto]",
    ),
    # Endereço com usuário:senha@ (usuário pode ser vazio: redis://:senha@) — fora
    # modelo ({x}, base64(…)) e o exemplo usuario:senha.
    (
        ("://",),
        re.compile(
            r"(?i)(?<=://)(?!(?:usuario|user|u)?:(?:senha|pass|password|\*+)@)"
            r"[^/\s:@{}()|'\"`<>\[\]\\*]*:[^/\s@{}'\"`<>\[\]\\]+(?=@)"
        ),
        "[oculto]",
    ),
    # Segredo na URL: ?access_token=…&key=…
    (
        None,
        re.compile(
            r"(?i)([?&](?:access_token|refresh_token|token|api_?key|key|secret|client_secret|"
            r"password|senha)=)(?=[^&\s'\"`#]*\d)[^&\s'\"`#{}$<>]{8,}"
        ),
        r"\1[oculto]",
    ),
    # Chave de decifrar de link do MEGA (o trecho depois do # ou do !).
    (
        ("mega.nz", "mega.co.nz"),
        re.compile(
            r"(mega(?:\.co)?\.nz/(?:(?:file|folder|embed)/[\w-]{6,}#|#F?![\w-]{6,}!))[\w-]{20,}"
        ),
        r"\1[oculto]",
    ),
]
# Nome de segredo recebendo um valor com cara de segredo: sem espaço, 8+ letras,
# com letra e número, que não seja data, chave do Redis (tem ':'), modelo ({x},
# $X) nem nome de variável (minúsculas com _ ou .). Texto de tela ("Token
# expirado", senha_trocada: 'Senha trocada') NÃO é escondido — o chefe muda
# justamente esses textos.
_NOMES_SECRETOS = (
    r"password|passwd|pwd|_pass(?![a-z])|senha|segredo|secret|token|credential|credencial|fernet|"
    r"api[_-]?key|app[_-]?key|access[_-]?key|partner[_-]?key|private[_-]?key|chave"
)
_NOME = rf"[A-Za-z0-9_]*(?:{_NOMES_SECRETOS})[A-Za-z0-9_]*"
# nome = "valor", nome: "valor", "nome": "valor" e nome: tipo = "valor" (Settings)
_ATRIBUICAO_SECRETA = re.compile(
    rf"(?i)\b({_NOME}['\"]?(?:\s*:\s*[A-Za-z_][\w\[\]|., ]{{0,40}}?)?\s*[:=]\s*)(['\"])"
    r"([^'\"\s]{8,})\2"
)
# getenv("NOME_DO_SEGREDO", "valor") e process.env.NOME || "valor"
_PADRAO_DO_SEGREDO = re.compile(
    rf"(?i)((['\"]){_NOME}\2\s*,\s*|\b{_NOME}\s*(?:\|\||\?\?|\bor\b)\s*)(['\"])([^'\"\s]{{8,}})\3"
)
# O mesmo, sem aspas, no jeito de .env/YAML/documentação (NOME=valor, nome: valor).
_ATRIBUICAO_SEM_ASPAS = re.compile(rf"(?i)\b({_NOME}\s*[:=]\s*)([^\s'\"`,;(){{}}\[\]<>&]{{12,}})")
_CHAVE_PRIVADA = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
)
_DATA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
# nome_de_variavel, _chave_interna e nome.com.ponto (chave do navegador/coluna)
_NOME_DE_VARIAVEL = re.compile(r"[a-z_][a-z0-9_]*_[a-z0-9_]*|[A-Za-z_$][\w$-]*(?:\.[\w$-]+)+")
_NOME_DE_SENHA = re.compile(r"(?i)pass|pwd|senha")
_NOME_DE_HASH = re.compile(r"(?i)(?:sha\d*|hash|md5)\b")


def _cara_de_segredo(v: str, nome: str = "", minimo: int = 0) -> bool:
    """Senha a partir de 8 letras; token, chave e segredo a partir de 16 (abaixo
    disso costuma ser nome de coluna ou de chave da tela: chave: 'imposto7')."""
    if _NOME_DE_HASH.search(nome):
        return False  # hash do token (sha256), não o token
    minimo = max(minimo, 8 if _NOME_DE_SENHA.search(nome) else 16)
    if len(v) < minimo:
        return False
    if v.startswith(("http://", "https://", "/", "$", "[oculto]")) or any(c in v for c in "{(:<"):
        return False  # endereço, modelo, chamada de função, chave do Redis, já escondido
    if _DATA_ISO.match(v) or _NOME_DE_VARIAVEL.fullmatch(v):
        return False
    return any(c.isdigit() for c in v) and any(c.isalpha() for c in v)


# As regras "nome = valor" só rodam nas linhas que têm um desses nomes (procura
# simples no texto em minúsculas: regex sem diferenciar maiúscula levava 3 s).
_PALAVRAS_SECRETAS = (
    "password", "passwd", "pwd", "senha", "segredo", "secret", "token", "credential",
    "credencial", "fernet", "chave", "_pass",
    "api_key", "api-key", "apikey", "app_key", "app-key", "appkey", "access_key",
    "access-key", "accesskey", "partner_key", "partner-key", "partnerkey", "private_key",
    "private-key", "privatekey",
)  # fmt: skip
_RX_NOMES = re.compile(rf"(?i){_NOMES_SECRETOS}")


def _posicoes_dos_nomes(texto: str) -> list[int]:
    baixo = texto.lower()
    if len(baixo) != len(texto):  # letra que muda de tamanho: vai pelo regex
        return [m.start() for m in _RX_NOMES.finditer(texto)]
    pos: list[int] = []
    for w in _PALAVRAS_SECRETAS:
        i = baixo.find(w)
        while i >= 0:
            pos.append(i)
            i = baixo.find(w, i + 1)
    pos.sort()
    return pos


def _ocultar_atribuicao(linha: str) -> str:
    linha = _ATRIBUICAO_SECRETA.sub(
        lambda m: (
            f"{m.group(1)}{m.group(2)}[oculto]{m.group(2)}"
            if _cara_de_segredo(m.group(3), m.group(1))
            else m.group(0)
        ),
        linha,
    )
    linha = _PADRAO_DO_SEGREDO.sub(
        lambda m: (
            f"{m.group(1)}{m.group(3)}[oculto]{m.group(3)}"
            if _cara_de_segredo(m.group(4), m.group(1))
            else m.group(0)
        ),
        linha,
    )
    return _ATRIBUICAO_SEM_ASPAS.sub(
        lambda m: (
            f"{m.group(1)}[oculto]" if _cara_de_segredo(m.group(2), m.group(1), 12) else m.group(0)
        ),
        linha,
    )


def ocultar_segredos(texto: str) -> str:
    """Esconde segredo com cara conhecida. Nenhuma regra cruza linha: o número
    de linhas não muda."""
    for gatilho, rx, troca in _SEGREDOS:
        if gatilho is None or any(g in texto for g in gatilho):
            texto = rx.sub(troca, texto)
    partes: list[str] = []
    ultimo = 0
    for pos in _posicoes_dos_nomes(texto):
        if pos < ultimo:  # linha já tratada
            continue
        ini = texto.rfind("\n", 0, pos) + 1
        fim = texto.find("\n", pos)
        fim = len(texto) if fim < 0 else fim
        partes.append(texto[ultimo:ini])
        partes.append(_ocultar_atribuicao(texto[ini:fim]))
        ultimo = fim
    if not partes:
        return texto
    partes.append(texto[ultimo:])
    return "".join(partes)


def _ocultar_chaves_privadas(texto: str) -> str:
    """Chave privada inteira vira [oculto], mantendo o número de linhas."""
    return _CHAVE_PRIVADA.sub(lambda m: "[oculto]" + "\n" * m.group(0).count("\n"), texto)


def _ler_texto(p: Path) -> str:
    with open(p, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def _ler_mascarado(p: Path) -> str:
    """O arquivo como o Claude pode ver: segredos já trocados por [oculto]."""
    return ocultar_segredos(_ocultar_chaves_privadas(_ler_texto(p)))


# ---------------------------------------------------------------- raízes


def _raiz_api() -> Path:
    """A pasta apps/api: no servidor, /app (dentro da imagem)."""
    candidatos = [
        os.environ.get("CODIGO_API_DIR"),
        str(Path(__file__).resolve().parents[2]),
        "/app",
    ]
    for c in candidatos:
        if c and (Path(c) / "app" / "main.py").is_file() and (Path(c) / "alembic").is_dir():
            return Path(c).resolve()
    raise CodigoInvalidoError("O código do servidor não está disponível agora.")


def _raiz_web() -> Path | None:
    """A pasta apps/web: no servidor, /codigo/web (montada só leitura)."""
    candidatos = [
        os.environ.get("CODIGO_WEB_DIR"),
        "/codigo/web",
        str(_raiz_api().parent / "web"),
    ]
    for c in candidatos:
        if c and (Path(c) / "pages").is_dir():
            return Path(c).resolve()
    return None


def raizes() -> dict[str, Path | None]:
    return {"apps/api": _raiz_api(), "apps/web": _raiz_web()}


_SEM_TELA = (
    "O código da tela (apps/web) ainda não está disponível neste servidor; só o do "
    "servidor (apps/api). Avise a equipe."
)


# ---------------------------------------------------------------- caminhos


def _limpar_caminho(bruto: object) -> str:
    c = str(bruto or "").strip().strip("`'\"").strip()
    c = c.replace("\\", "/")
    while c.startswith("./"):
        c = c[2:]
    c = c.lstrip("/")
    for curto, longo in (("api/", "apps/api/"), ("web/", "apps/web/")):
        if c.startswith(curto):
            c = longo + c[len(curto) :]
    if c in ("api", "web"):
        c = "apps/" + c
    return c.rstrip("/")


_SUFIXO_LINHA = re.compile(r"(.*?):([0-9]+)(?:[-–:]([0-9]+))?")
_SUFIXO_DEMAIS = re.compile(r".*?:[0-9]+(?:[-–:][0-9]+){2,}")


def separar_linha(bruto: object) -> tuple[str, int | None, int | None]:
    """'apps/web/pages/x.vue:120' ou ':120-180' → (caminho, 120, 180)."""
    c = str(bruto or "").strip().strip("`'\"").strip()
    if _SUFIXO_DEMAIS.fullmatch(c):
        raise CodigoInvalidoError(
            "Use caminho:início-fim (ex.: apps/web/pages/logistica.vue:120-180)."
        )
    m = _SUFIXO_LINHA.fullmatch(c)
    if not m:
        return c, None, None
    de = _inteiro(m.group(2), "linha")
    ate = _inteiro(m.group(3), "fim") if m.group(3) else None
    return m.group(1), de, ate


def _ajuda_caminho() -> str:
    return (
        "Use um caminho a partir de apps/api ou apps/web (ex.: apps/web/pages/logistica.vue "
        "ou apps/api/app/services/margem_auto_hold.py). `ver_pastas_do_codigo` mostra o que "
        "existe."
    )


def _resolver(bruto: object, *, pasta: bool) -> tuple[str, str, Path, list[str]]:
    """→ (caminho limpo, raiz 'apps/api'|'apps/web', caminho real, pedaços dentro da raiz).

    Recusa o que não estiver na lista, pasta escondida, link no caminho e o que
    sair da raiz."""
    c = _limpar_caminho(bruto)
    if not c:
        raise CodigoInvalidoError("Faltou o caminho. " + _ajuda_caminho())
    if len(c) > 300 or not CAMINHO_OK.fullmatch(c):
        raise CodigoInvalidoError(f"Caminho inválido: {c[:120]}. " + _ajuda_caminho())
    partes = c.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") or p in PASTAS_PULADAS for p in partes):
        raise CodigoInvalidoError(f"Esse caminho não pode ser lido: {c}. " + _ajuda_caminho())
    chave = "/".join(partes[:2])
    if chave not in PERMITIDO:
        raise CodigoInvalidoError(f"Fora do código do DaVinci: {c}. " + _ajuda_caminho())
    resto = partes[2:]
    raiz = raizes()[chave]
    if raiz is None:
        raise CodigoInvalidoError(_SEM_TELA)
    regras = PERMITIDO[chave]
    if resto:
        primeiro = resto[0]
        if len(resto) == 1 and pasta and primeiro in regras["arquivos"]:
            raise CodigoInvalidoError(
                f"{c} é um arquivo, não uma pasta: leia com `ler_arquivo_do_codigo`, ou "
                f"procure dentro dele com `buscar_no_codigo` e pasta={c}."
            )
        if len(resto) == 1 and not pasta:
            ok = primeiro in regras["arquivos"]
        else:
            ok = primeiro in regras["pastas"]
        if not ok:
            raise CodigoInvalidoError(
                f"{c} não está na parte do código que dá para ler. Pastas de {chave}: "
                + ", ".join(regras["pastas"])
                + (f"; arquivos: {', '.join(regras['arquivos'])}" if regras["arquivos"] else "")
                + "."
            )
        if not pasta and Path(resto[-1]).suffix.lower() not in EXTENSOES:
            raise CodigoInvalidoError(
                f"{c}: só arquivos de código ({', '.join(sorted(EXTENSOES))})."
            )
    alvo = raiz.joinpath(*resto) if resto else raiz
    real = Path(os.path.realpath(alvo))
    try:
        rel = real.relative_to(raiz)
    except ValueError:
        raise CodigoInvalidoError(f"Esse caminho não pode ser lido: {c}.") from None
    # Link em qualquer ponto do caminho: o real tem de ser o mesmo caminho pedido.
    if list(rel.parts) != resto:
        raise CodigoInvalidoError(f"Esse caminho não pode ser lido: {c}.")
    return c, chave, real, resto


def _pasta_existente(bruto: object) -> tuple[str, str, Path, list[str]]:
    """Como _resolver(pasta=True), com mensagem certa quando é um arquivo."""
    c, chave, real, resto = _resolver(bruto, pasta=True)
    if real.is_file() and real.suffix.lower() in EXTENSOES:
        raise CodigoInvalidoError(
            f"{c} é um arquivo, não uma pasta: leia com `ler_arquivo_do_codigo`, ou procure "
            f"dentro dele com `buscar_no_codigo` e pasta={c}."
        )
    if not real.is_dir():
        raise CodigoInvalidoError(f"Não achei a pasta {c}." + _parecidos(c))
    return c, chave, real, resto


def _pasta_permitida(chave: str, resto: list[str], incluir_testes: bool) -> bool:
    if not resto:
        return True
    if resto[0] not in PERMITIDO[chave]["pastas"]:
        return False
    if not incluir_testes and resto[0] in PASTAS_DE_TESTE[chave]:
        return False
    return all(not p.startswith(".") and p not in PASTAS_PULADAS for p in resto)


def _arquivos(
    chave: str, raiz: Path, inicio: list[str], *, incluir_testes: bool
) -> Iterator[tuple[str, Path, int]]:
    """(caminho no repositório, caminho real, tamanho) de cada arquivo de código
    em `inicio` (pedaços dentro da raiz), em ordem alfabética. Não segue link."""
    base = raiz.joinpath(*inicio) if inicio else raiz
    for atual, pastas, nomes in os.walk(base, followlinks=False):
        rel = list(Path(atual).relative_to(raiz).parts)
        pastas[:] = sorted(
            p
            for p in pastas
            if not os.path.islink(os.path.join(atual, p))
            and _pasta_permitida(chave, [*rel, p], incluir_testes)
        )
        for nome in sorted(nomes):
            if nome.startswith(".") or Path(nome).suffix.lower() not in EXTENSOES:
                continue
            if not rel and nome not in PERMITIDO[chave]["arquivos"]:
                continue
            p = os.path.join(atual, nome)
            if os.path.islink(p):
                continue
            try:
                tamanho = os.path.getsize(p)
            except OSError:
                continue
            yield "/".join([chave, *rel, nome]), Path(p), tamanho


def _todos_os_arquivos(incluir_testes: bool = True) -> list[str]:
    nomes: list[str] = []
    for chave, raiz in raizes().items():
        if raiz is not None:
            nomes.extend(
                c for c, _p, _t in _arquivos(chave, raiz, [], incluir_testes=incluir_testes)
            )
    return nomes


def _parecidos(c: str) -> str:
    todos = _todos_os_arquivos()
    nome = c.rsplit("/", 1)[-1].lower()
    mesmos = [x for x in todos if x.rsplit("/", 1)[-1].lower() == nome and x != c][:8]
    if not mesmos:
        mesmos = [x for x in difflib.get_close_matches(c, todos, n=5, cutoff=0.6) if x != c]
    return (" Parecidos: " + ", ".join(mesmos) + ".") if mesmos else ""


# ---------------------------------------------------------------- texto


def dobrar(s: str) -> str:
    """Minúscula e sem acento ('Situação' → 'situacao'); não cria nem tira linha."""
    s = s.casefold()
    if s.isascii():
        return s
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


# arquivo real → (mtime_ns, tamanho, texto mascarado e dobrado). ~40 MB no máximo.
_CACHE: dict[str, tuple[int, int, str]] = {}
_CACHE_TRAVA = threading.Lock()
_CACHE_MAX_ITENS = 8000


def _dobrado(p: Path) -> str:
    """O texto em que a busca compara: JÁ mascarado (a contagem não denuncia segredo)."""
    st = p.stat()
    chave = str(p)
    with _CACHE_TRAVA:
        v = _CACHE.get(chave)
    if v is not None and v[0] == st.st_mtime_ns and v[1] == st.st_size:
        return v[2]
    d = dobrar(_ler_mascarado(p))
    with _CACHE_TRAVA:
        if len(_CACHE) >= _CACHE_MAX_ITENS:
            _CACHE.clear()
        _CACHE[chave] = (st.st_mtime_ns, st.st_size, d)
    return d


def _trecho(linha: str, q: str) -> str:
    """Até MAX_LINHA letras em volta do achado. `linha` já vem mascarada."""
    linha = linha.rstrip("\r").strip()
    if len(linha) <= MAX_LINHA:
        return linha
    d = dobrar(linha)
    i = d.find(q) if len(d) == len(linha) else -1  # acento que muda o tamanho: sem alinhar
    ini = max(0, i - 80) if i >= 0 else 0
    pedaco = linha[ini : ini + MAX_LINHA]
    return ("…" if ini else "") + pedaco + ("…" if ini + MAX_LINHA < len(linha) else "")


# O que costuma interessar primeiro: a tela, depois a regra, por último o banco e os testes.
_ORDEM = (
    "apps/web/pages/",
    "apps/web/components/",
    "apps/api/app/erp_local/static/",
    "apps/web/",
    "apps/api/app/routers/",
    "apps/api/app/services/",
    "apps/api/app/models/",
    "apps/api/app/",
    "apps/api/alembic/",
)


def _ordem(caminho: str) -> int:
    partes = caminho.split("/")
    if len(partes) > 2 and partes[2] in PASTAS_DE_TESTE.get("/".join(partes[:2]), ()):
        return len(_ORDEM) + 1
    return next((i for i, p in enumerate(_ORDEM) if caminho.startswith(p)), len(_ORDEM))


# ---------------------------------------------------------------- ferramentas

_CARA_DE_REGEX = ("|", ".*", ".+", "\\", "^", "$")


def buscar(texto: object, *, pasta: object = None, incluir_testes: bool = False) -> str:
    """Procura um texto exato (sem diferenciar maiúscula nem acento) no código."""
    bruto = str(texto or "").strip()
    if len(bruto) > MAX_TEXTO_BUSCA:
        raise CodigoInvalidoError(f"Texto de busca longo demais (até {MAX_TEXTO_BUSCA} letras).")
    q = dobrar(bruto).strip()
    if len(q) < 2:
        raise CodigoInvalidoError("Diga o que procurar (pelo menos 2 letras).")
    avisos: list[str] = []
    escopos: list[tuple[str, Path, list[str]]] = []
    um_arquivo: tuple[str, Path, int] | None = None
    if pasta:
        try:  # `pasta` pode ser um arquivo de código: procura só nele
            c, _chave, real, _resto = _resolver(pasta, pasta=False)
            if real.is_file():
                um_arquivo = (c, real, real.stat().st_size)
        except CodigoInvalidoError:
            pass
    if um_arquivo is not None:
        incluir_testes = True
        onde = um_arquivo[0]
    elif pasta:
        c, chave, _real, resto = _pasta_existente(pasta)
        if resto and resto[0] in PASTAS_DE_TESTE[chave]:
            incluir_testes = True
        raiz = raizes()[chave]
        assert raiz is not None  # _resolver já recusou raiz indisponível
        escopos.append((chave, raiz, resto))
        onde = c
    else:
        for chave, raiz in raizes().items():
            if raiz is None:
                avisos.append(_SEM_TELA)
                continue
            escopos.append((chave, raiz, []))
        onde = "todo o código"

    inicio = time.monotonic()
    achados: list[tuple[str, list[tuple[int, str]], int]] = []  # caminho, linhas, total
    arquivos_vistos = 0
    cortou_tempo = False
    grandes: list[str] = []
    por_arquivo = MAX_LINHAS_BUSCA if um_arquivo is not None else MAX_POR_ARQUIVO
    fontes: list[Iterator[tuple[str, Path, int]]] = (
        [iter([um_arquivo])]
        if um_arquivo is not None
        else [_arquivos(ch, rz, rs, incluir_testes=incluir_testes) for ch, rz, rs in escopos]
    )
    for fonte in fontes:
        for caminho, p, tamanho in fonte:
            if time.monotonic() - inicio > TEMPO_BUSCA_S:
                cortou_tempo = True
                break
            if tamanho > (MAX_ARQUIVO_LEITURA if um_arquivo is not None else MAX_ARQUIVO_BUSCA):
                grandes.append(caminho)
                continue
            arquivos_vistos += 1
            try:
                dobrado = _dobrado(p)
            except OSError:
                continue
            if q not in dobrado:
                continue
            linhas_d = dobrado.split("\n")
            numeros = [i for i, ld in enumerate(linhas_d) if q in ld]
            if not numeros:  # o texto cruza linhas
                continue
            try:
                original = _ler_mascarado(p).split("\n")
            except OSError:
                continue
            if len(original) != len(linhas_d):  # o arquivo mudou entre as leituras
                original = linhas_d
            mostrar = [(i + 1, _trecho(original[i], q)) for i in numeros[:por_arquivo]]
            achados.append((caminho, mostrar, len(numeros)))
        if cortou_tempo:
            break

    achados.sort(key=lambda a: (_ordem(a[0]), a[0]))
    total = sum(n for _c, _l, n in achados)
    cab = f'Busca pelo texto exato "{bruto}" (sem diferenciar maiúscula nem acento) em {onde}'
    if not incluir_testes:
        cab += ", sem os testes"
    linhas_saida: list[str] = []
    if not achados:
        linhas_saida.append(f"{cab}: nada encontrado em {arquivos_vistos} arquivos.")
        if any(m in bruto for m in _CARA_DE_REGEX):
            linhas_saida.append(
                "A busca é por texto exato, não regex ('|', '.*', '\\' não funcionam): "
                "procure um termo por vez."
            )
        elif not incluir_testes:
            linhas_saida.append(
                "Tente um pedaço menor do texto, outra palavra, ou procure também nos testes "
                "com incluir_testes=true."
            )
    else:
        linhas_saida.append(f"{cab}: {total} ocorrência(s) em {len(achados)} arquivo(s).")
        mostradas = 0
        resto_arquivos: list[tuple[str, int]] = []
        for caminho, mostrar, n in achados:
            if mostradas >= MAX_LINHAS_BUSCA:
                resto_arquivos.append((caminho, n))
                continue
            linhas_saida.append(f"\n{caminho} ({n})")
            k = 0
            for num, trecho in mostrar:
                if mostradas >= MAX_LINHAS_BUSCA:
                    break
                linhas_saida.append(f"  {num}: {trecho}")
                mostradas += 1
                k += 1
            if n > k:
                linhas_saida.append(f"  … mais {n - k} neste arquivo (leia o arquivo para ver)")
        if resto_arquivos:
            linhas_saida.append(
                f"\nMais {len(resto_arquivos)} arquivo(s) com ocorrência (não mostrados):"
            )
            for caminho, n in resto_arquivos[:MAX_ARQUIVOS_RESTO]:
                linhas_saida.append(f"  {caminho} ({n})")
            if len(resto_arquivos) > MAX_ARQUIVOS_RESTO:
                linhas_saida.append(f"  … e mais {len(resto_arquivos) - MAX_ARQUIVOS_RESTO}")
            linhas_saida.append("Para ver menos, use `pasta` ou um texto mais específico.")
        linhas_saida.append(
            "\nPara ler em volta de uma linha: `ler_arquivo_do_codigo` com o caminho e "
            "`de` (ex.: de = linha − 30)."
        )
    if cortou_tempo:
        linhas_saida.append(
            "Atenção: a busca parou no meio por tempo; use `pasta` para procurar num pedaço."
        )
    if grandes:
        linhas_saida.append(
            "Arquivos grandes fora da busca (leia por partes): " + ", ".join(grandes[:10])
        )
    linhas_saida.extend(avisos)
    return _cortar("\n".join(linhas_saida))


def ler(caminho: object, *, de: object = None, ate: object = None) -> str:
    """Mostra um arquivo, com número de linha, até MAX_LINHAS_LEITURA por vez."""
    bruto, de_sufixo, ate_sufixo = separar_linha(caminho)
    # Pasta pedida como arquivo: diz que é pasta (as travas do caminho valem igual).
    try:
        cp, _k, rp, _r = _resolver(bruto, pasta=True)
    except CodigoInvalidoError:
        rp = None
    if rp is not None and rp.is_dir():
        raise CodigoInvalidoError(
            f"{cp} é uma pasta, não um arquivo: use `ver_pastas_do_codigo` com pasta={cp} "
            f"para ver os arquivos, ou `buscar_no_codigo` com pasta={cp}."
        )
    c, _chave, real, _resto = _resolver(bruto, pasta=False)
    if not real.is_file():
        raise CodigoInvalidoError(f"Não achei o arquivo {c}." + _parecidos(c))
    if real.stat().st_size > MAX_ARQUIVO_LEITURA:
        raise CodigoInvalidoError(
            f"{c} é grande demais para ler; use `buscar_no_codigo` com pasta={c.rsplit('/', 1)[0]}."
        )
    inicio = _inteiro(de, "de") or de_sufixo or 1
    fim_pedido = _inteiro(ate, "ate") or ate_sufixo
    if fim_pedido is not None and fim_pedido < inicio:
        raise CodigoInvalidoError(
            f"O fim ({fim_pedido}) vem antes do início ({inicio}): peça de={inicio} e um ate maior."
        )
    linhas = _ler_mascarado(real).split("\n")
    if linhas and linhas[-1] == "":
        linhas.pop()
    total = len(linhas)
    if total == 0:
        return f"{c} está vazio."
    if inicio > total:
        raise CodigoInvalidoError(f"{c} tem só {total} linhas.")
    fim = min(total, fim_pedido or inicio + MAX_LINHAS_LEITURA - 1)
    fim = max(inicio, min(fim, inicio + MAX_LINHAS_LEITURA - 1))
    saida: list[str] = []
    tamanho = 0
    ultimo = inicio - 1
    for n in range(inicio, fim + 1):
        bloco = _blocos_da_linha(n, linhas[n - 1].rstrip("\r"))
        custo = sum(len(s.encode("utf-8")) + 1 for s in bloco)
        if tamanho + custo > MAX_RESPOSTA - 1024 and saida:
            break
        saida.extend(bloco)
        tamanho += custo
        ultimo = n
    cab = f"{c} — linhas {inicio}–{ultimo} de {total}."
    if ultimo < total:
        cab += f" Para continuar: de={ultimo + 1}."
    return _cortar(cab + "\n" + "\n".join(saida))


def _blocos_da_linha(n: int, linha: str) -> list[str]:
    """Linha comprida (as telas do ERP montam o HTML numa linha só) sai em pedaços
    de MAX_LINHA_LEITURA letras: '  26| …' e depois '  26+| …'. A linha já vem
    mascarada, então o corte não traz segredo de volta."""
    sobra = ""
    if len(linha) > MAX_LINHA_LEITURA_TOTAL:
        sobra = f" …(+{len(linha) - MAX_LINHA_LEITURA_TOTAL} letras)"
        linha = linha[:MAX_LINHA_LEITURA_TOTAL]
    pedacos = [linha[i : i + MAX_LINHA_LEITURA] for i in range(0, len(linha), MAX_LINHA_LEITURA)]
    pedacos = pedacos or [""]
    pedacos[-1] += sobra
    return [f"{n:>5}| {pedacos[0]}"] + [f"{n:>4}+| {p}" for p in pedacos[1:]]


def _inteiro(v: object, nome: str) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise CodigoInvalidoError(f"`{nome}` precisa ser um número de linha.")
    try:
        n = int(str(v).strip())
    except ValueError:
        raise CodigoInvalidoError(f"`{nome}` precisa ser um número de linha.") from None
    if n < 1:
        raise CodigoInvalidoError(
            f"A {'linha' if nome in ('linha', 'fim') else f'`{nome}`'} começa em 1."
        )
    return n


def ver_pastas(pasta: object = None, filtro: object = None) -> str:
    """Sem pasta: o mapa do código. Com pasta: o que tem dentro dela (`filtro` =
    pedaço do nome)."""
    if not str(pasta or "").strip():
        return _mapa()
    c, chave, real, resto = _pasta_existente(pasta)
    f = dobrar(str(filtro or "").strip())
    raiz = raizes()[chave]
    assert raiz is not None
    pastas: list[str] = []
    arquivos: list[str] = []
    try:
        itens = sorted(os.scandir(real), key=lambda e: e.name)
    except OSError:
        raise CodigoInvalidoError(f"Não consegui abrir a pasta {c}.") from None
    for e in itens:
        if e.name.startswith(".") or e.is_symlink() or (f and f not in dobrar(e.name)):
            continue
        if e.is_dir():
            if not _pasta_permitida(chave, [*resto, e.name], incluir_testes=True):
                continue
            n = sum(1 for _ in _arquivos(chave, raiz, [*resto, e.name], incluir_testes=True))
            if n:
                desc = DESCRICAO_PASTAS.get(f"{c}/{e.name}")
                pastas.append(f"  {e.name}/ ({n} arquivos)" + (f" — {desc}" if desc else ""))
        elif e.is_file() and Path(e.name).suffix.lower() in EXTENSOES:
            if not resto and e.name not in PERMITIDO[chave]["arquivos"]:
                continue
            kb = max(1, round(e.stat().st_size / 1024))
            arquivos.append(f"  {e.name} ({kb} KB)")
    if resto == ["alembic", "versions"]:
        arquivos.reverse()  # a mudança mais nova primeiro
    filtro_txt = f' com "{filtro}" no nome' if f else ""
    linhas = [f"{c}{filtro_txt}: {len(pastas)} pasta(s), {len(arquivos)} arquivo(s)."]
    if resto == ["alembic", "versions"]:
        linhas[0] += " A mais nova primeiro."
    itens_saida = pastas + arquivos
    linhas.extend(itens_saida[:MAX_ITENS_PASTA])
    if len(itens_saida) > MAX_ITENS_PASTA:
        linhas.append(
            f"  … e mais {len(itens_saida) - MAX_ITENS_PASTA}; use `filtro` com um pedaço do "
            "nome ou `buscar_no_codigo`."
        )
    return _cortar("\n".join(linhas), dica="use `filtro` com um pedaço do nome")


def _mapa() -> str:
    r = raizes()
    linhas = [
        "Código do DaVinci que está no ar (só leitura). Caminhos a partir de apps/api "
        "(servidor) e apps/web (tela).",
    ]
    for chave, raiz in r.items():
        if raiz is None:
            linhas.append(f"\n{chave}: indisponível — {_SEM_TELA}")
            continue
        linhas.append(f"\n{chave}:")
        for nome in PERMITIDO[chave]["pastas"]:
            if not (raiz / nome).is_dir():
                continue
            caminho = f"{chave}/{nome}"
            desc = DESCRICAO_PASTAS.get(caminho)
            linhas.append(f"  {nome}/" + (f" — {desc}" if desc else ""))
            if caminho == "apps/api/app":
                for sub in ("routers", "services", "models", "erp_local"):
                    d = DESCRICAO_PASTAS.get(f"{caminho}/{sub}")
                    if (raiz / nome / sub).is_dir() and d:
                        linhas.append(f"    {sub}/ — {d}")
        for nome in PERMITIDO[chave]["arquivos"]:
            if (raiz / nome).is_file():
                linhas.append(f"  {nome}")
    linhas.append(
        "\nDicas:\n"
        "- O texto que aparece na tela (botão, coluna, menu) costuma estar no .vue da página "
        'ou, nas telas Estoque (antes "Produtos 2") e Pedidos, em '
        "apps/api/app/erp_local/static — procure com `buscar_no_codigo` (dá para usar "
        "pasta=apps/api/app/erp_local/static). Essa tela Estoque não é o Controle de Estoque "
        "(apps/web/pages/controle-estoque.vue).\n"
        "- Menu lateral (nome no menu → endereço): apps/web/components/AppSidebar.vue; abas "
        "de Cadastros e Configurações: apps/web/lib/navGroups.ts. O endereço /x é "
        "apps/web/pages/x.vue (ex.: Vendas = /pricing/tabela = apps/web/pages/pricing/[tab].vue, "
        "com as abas Vendas, Contas, Conferência, Tarefas/Resumo e Faturamento). Se o nome que "
        "o usuário usa não aparecer, procure pelo menu ou por uma palavra vizinha na tela.\n"
        "- A regra costuma estar em apps/api/app/services; os robôs agendados estão em "
        "apps/api/app/worker.py.\n"
        "- A busca é por texto exato (não regex); `pasta` pode ser uma pasta ou um arquivo."
    )
    return "\n".join(linhas)


def _cortar(texto: str, *, dica: str = "refine a busca") -> str:
    b = texto.encode("utf-8")
    if len(b) <= MAX_RESPOSTA:
        return texto
    return b[:MAX_RESPOSTA].decode("utf-8", "ignore") + f"\n… (resposta cortada; {dica})"
