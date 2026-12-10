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
  * só administradores (conferido em claude_tarefas);
  * só as pastas e extensões de código da lista abaixo — nada de .env, chave,
    pasta escondida, node_modules, .nuxt, .output;
  * o caminho é conferido depois de resolver links: nada sai da raiz, e link
    no meio do caminho é recusado;
  * segredo com cara conhecida sai como [oculto] (a lista do robô das
    perguntas, apps/mudancas-robo/rodada.py; a regra do "nome = valor" só pega
    valor com cara de segredo, para não esconder texto de tela);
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
        ".py",
        ".vue",
        ".ts",
        ".js",
        ".mjs",
        ".cjs",
        ".sql",
        ".md",
        ".json",
        ".html",
        ".css",
        ".txt",
        ".csv",
    }
)
# Pasta que nunca entra (gerada, dependência ou cache), em qualquer nível.
PASTAS_PULADAS = frozenset(
    {
        "node_modules",
        ".nuxt",
        ".output",
        "__pycache__",
        ".venv",
        "venv",
        "dist",
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".cache",
    }
)
# O que pode ser lido em cada raiz: o primeiro pedaço do caminho dentro dela.
PERMITIDO: dict[str, dict[str, tuple[str, ...]]] = {
    "apps/api": {
        "pastas": ("app", "alembic", "tests", "erp_local_tests"),
        "arquivos": (),
    },
    "apps/web": {
        "pastas": (
            "pages",
            "components",
            "composables",
            "stores",
            "lib",
            "utils",
            "layouts",
            "middleware",
            "plugins",
            "assets",
            "tests",
            "e2e",
        ),
        "arquivos": ("app.vue", "nuxt.config.ts", "package.json"),
    },
}
# Pastas de teste: fora da busca, a não ser que peçam (são metade do código).
PASTAS_DE_TESTE: dict[str, tuple[str, ...]] = {
    "apps/api": ("tests", "erp_local_tests"),
    "apps/web": ("tests", "e2e"),
}
DESCRICAO_PASTAS: dict[str, str] = {
    "apps/web/pages": "as telas; o arquivo é a rota (pages/pedidos.vue = /pedidos)",
    "apps/web/components": "pedaços de tela usados pelas páginas",
    "apps/web/composables": "funções da tela que chamam o servidor",
    "apps/web/stores": "estado da tela (login, filtros)",
    "apps/web/lib": "regras e textos usados pela tela",
    "apps/web/layouts": "moldura das telas (menu lateral)",
    "apps/web/tests": "testes da tela",
    "apps/api/app/routers": "rotas do servidor (o que cada tela chama, /api/...)",
    "apps/api/app/services": "regras do sistema (robôs, cálculos, integrações)",
    "apps/api/app/models": "tabelas do banco",
    "apps/api/app/erp_local": "o ERP próprio (Produtos 2, estoque)",
    "apps/api/alembic": "mudanças no banco (versions/)",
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
MAX_LINHA_LEITURA = 400
MAX_RESPOSTA = 48 * 1024
MAX_ITENS_PASTA = 300
TEMPO_BUSCA_S = 12.0

# Duas leituras pesadas por vez, no máximo (a busca roda numa thread).
LIMITE = threading.BoundedSemaphore(2)


class CodigoInvalidoError(Exception):
    """Mensagem para o Claude repassar (caminho fora da lista, arquivo que não existe…)."""


# ---------------------------------------------------------------- segredos

# Segredo com cara conhecida → [oculto]. Mesma lista do robô das perguntas
# (apps/mudancas-robo/rodada.py, `ocultar_segredos`): lá é a segunda trava da
# resposta; aqui é a única, porque o texto sai direto do arquivo.
_SEGREDOS = [
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),  # token de bot do Telegram
    # endereço com usuário:senha@
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
]
# Nome de segredo recebendo um valor com cara de segredo: sem espaço, 12+ letras,
# com letra e número. Texto de tela ("Token expirado", senha_trocada: 'Senha
# trocada') NÃO é escondido — o chefe muda justamente esses textos.
_ATRIBUICAO_SECRETA = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:password|passwd|senha|secret|token|api[_-]?key|apikey|"
    r"private[_-]?key|client[_-]?secret|chave)[A-Za-z0-9_]*['\"]?\s*[:=]\s*)(['\"])([^'\"\s]{12,})\2"
)
_CHAVE_PRIVADA = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
)


def _cara_de_segredo(v: str) -> bool:
    if v.startswith(("http://", "https://", "/")) or "{" in v:  # endereço ou modelo
        return False
    return any(c.isdigit() for c in v) and any(c.isalpha() for c in v)


def ocultar_segredos(linha: str) -> str:
    """Uma linha (ou um trecho sem chave privada de várias linhas)."""
    for rx in _SEGREDOS:
        linha = rx.sub("[oculto]", linha)
    return _ATRIBUICAO_SECRETA.sub(
        lambda m: (
            f"{m.group(1)}{m.group(2)}[oculto]{m.group(2)}"
            if _cara_de_segredo(m.group(3))
            else m.group(0)
        ),
        linha,
    )


def _ocultar_chaves_privadas(texto: str) -> str:
    """Chave privada inteira vira [oculto], mantendo o número de linhas."""
    return _CHAVE_PRIVADA.sub(lambda m: "[oculto]" + "\n" * m.group(0).count("\n"), texto)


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
    candidatos = [os.environ.get("CODIGO_WEB_DIR"), "/codigo/web", str(_raiz_api().parent / "web")]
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


_SUFIXO_LINHA = re.compile(r"^(.*?):(\d+)(?:[-–:](\d+))?$")


def separar_linha(bruto: object) -> tuple[str, int | None, int | None]:
    """'apps/web/pages/x.vue:120' ou ':120-180' → (caminho, 120, 180)."""
    c = str(bruto or "").strip().strip("`'\"").strip()
    m = _SUFIXO_LINHA.match(c)
    if not m:
        return c, None, None
    return m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None


def _ajuda_caminho() -> str:
    return (
        "Use um caminho a partir de apps/api ou apps/web (ex.: apps/web/pages/pedidos.vue "
        "ou apps/api/app/services/margem.py). `ver_pastas_do_codigo` mostra o que existe."
    )


def _resolver(bruto: object, *, pasta: bool) -> tuple[str, str, Path, list[str]]:
    """→ (caminho limpo, raiz 'apps/api'|'apps/web', caminho real, pedaços dentro da raiz).

    Recusa o que não estiver na lista, pasta escondida, link no caminho e o que
    sair da raiz."""
    c = _limpar_caminho(bruto)
    if not c:
        raise CodigoInvalidoError("Faltou o caminho. " + _ajuda_caminho())
    if len(c) > 300 or not CAMINHO_OK.match(c):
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
    mesmos = [x for x in todos if x.rsplit("/", 1)[-1].lower() == nome][:8]
    if not mesmos:
        mesmos = difflib.get_close_matches(c, todos, n=5, cutoff=0.6)
    return (" Parecidos: " + ", ".join(mesmos) + ".") if mesmos else ""


# ---------------------------------------------------------------- texto


def dobrar(s: str) -> str:
    """Minúscula e sem acento ('Situação' → 'situacao'); não cria nem tira linha."""
    s = s.casefold()
    if s.isascii():
        return s
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


def _ler_texto(p: Path) -> str:
    with open(p, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


# arquivo real → (mtime_ns, tamanho, texto dobrado). ~40 MB no máximo (só o código).
_CACHE: dict[str, tuple[int, int, str]] = {}
_CACHE_TRAVA = threading.Lock()
_CACHE_MAX_ITENS = 8000


def _dobrado(p: Path) -> str:
    st = p.stat()
    chave = str(p)
    with _CACHE_TRAVA:
        v = _CACHE.get(chave)
    if v is not None and v[0] == st.st_mtime_ns and v[1] == st.st_size:
        return v[2]
    d = dobrar(_ler_texto(p))
    with _CACHE_TRAVA:
        if len(_CACHE) >= _CACHE_MAX_ITENS:
            _CACHE.clear()
        _CACHE[chave] = (st.st_mtime_ns, st.st_size, d)
    return d


def _trecho(linha: str, linha_dobrada: str, q: str) -> str:
    linha = linha.rstrip("\r").strip()
    if len(linha) <= MAX_LINHA:
        return linha
    i = linha_dobrada.strip().find(q)
    ini = max(0, i - 80) if i >= 0 else 0
    pedaco = linha[ini : ini + MAX_LINHA]
    return ("…" if ini else "") + pedaco + ("…" if ini + MAX_LINHA < len(linha) else "")


# ---------------------------------------------------------------- ferramentas


def buscar(texto: object, *, pasta: object = None, incluir_testes: bool = False) -> str:
    """Procura um texto (sem diferenciar maiúscula nem acento) no código."""
    bruto = str(texto or "").strip()
    if len(bruto) > MAX_TEXTO_BUSCA:
        raise CodigoInvalidoError(f"Texto de busca longo demais (até {MAX_TEXTO_BUSCA} letras).")
    q = dobrar(bruto).strip()
    if len(q) < 2:
        raise CodigoInvalidoError("Diga o que procurar (pelo menos 2 letras).")
    with LIMITE:
        return _buscar(bruto, q, pasta, incluir_testes)


def _buscar(bruto: str, q: str, pasta: object, incluir_testes: bool) -> str:
    avisos: list[str] = []
    escopos: list[tuple[str, Path, list[str]]] = []
    if pasta:
        c, chave, real, resto = _resolver(pasta, pasta=True)
        if not real.is_dir():
            raise CodigoInvalidoError(f"Não achei a pasta {c}." + _parecidos(c))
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
    for chave, raiz, resto in escopos:
        for caminho, p, tamanho in _arquivos(chave, raiz, resto, incluir_testes=incluir_testes):
            if time.monotonic() - inicio > TEMPO_BUSCA_S:
                cortou_tempo = True
                break
            if tamanho > MAX_ARQUIVO_BUSCA:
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
            if not numeros:  # o texto cruza linhas (ex.: tem "\n" na busca)
                continue
            try:
                original = _ocultar_chaves_privadas(_ler_texto(p)).split("\n")
            except OSError:
                continue
            if len(original) != len(linhas_d):  # não deveria: dobrar não cria linha
                original = linhas_d
            mostrar = [
                (i + 1, ocultar_segredos(_trecho(original[i], linhas_d[i], q)))
                for i in numeros[:MAX_POR_ARQUIVO]
            ]
            achados.append((caminho, mostrar, len(numeros)))
        if cortou_tempo:
            break

    achados.sort(key=lambda a: (_ordem(a[0]), a[0]))
    total = sum(n for _c, _l, n in achados)
    cab = f'Busca por "{bruto}" (sem diferenciar maiúscula nem acento) em {onde}'
    if not incluir_testes:
        cab += ", sem os testes"
    linhas_saida: list[str] = []
    if not achados:
        linhas_saida.append(f"{cab}: nada encontrado em {arquivos_vistos} arquivos.")
        if not incluir_testes:
            linhas_saida.append("Dá para procurar também nos testes com incluir_testes=true.")
    else:
        linhas_saida.append(f"{cab}: {total} ocorrência(s) em {len(achados)} arquivo(s).")
        mostradas = 0
        resto_arquivos: list[tuple[str, int]] = []
        for caminho, mostrar, n in achados:
            if mostradas >= MAX_LINHAS_BUSCA:
                resto_arquivos.append((caminho, n))
                continue
            linhas_saida.append(f"\n{caminho} ({n})")
            for num, trecho in mostrar:
                if mostradas >= MAX_LINHAS_BUSCA:
                    break
                linhas_saida.append(f"  {num}: {trecho}")
                mostradas += 1
            if n > len(mostrar):
                linhas_saida.append(f"  … mais {n - len(mostrar)} neste arquivo")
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


# O que costuma interessar primeiro: a tela, depois a regra, por último o banco e os testes.
_ORDEM = (
    "apps/web/pages/",
    "apps/web/components/",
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


def ler(caminho: object, *, de: object = None, ate: object = None) -> str:
    """Mostra um arquivo, com número de linha, até MAX_LINHAS_LEITURA por vez."""
    bruto, de_sufixo, ate_sufixo = separar_linha(caminho)
    c, _chave, real, _resto = _resolver(bruto, pasta=False)
    if not real.is_file():
        raise CodigoInvalidoError(f"Não achei o arquivo {c}." + _parecidos(c))
    if real.stat().st_size > MAX_ARQUIVO_LEITURA:
        raise CodigoInvalidoError(
            f"{c} é grande demais para ler; use `buscar_no_codigo` com pasta={c.rsplit('/', 1)[0]}."
        )
    inicio = _inteiro(de, "de") or de_sufixo or 1
    fim_pedido = _inteiro(ate, "ate") or ate_sufixo
    with LIMITE:
        texto = _ocultar_chaves_privadas(_ler_texto(real))
    linhas = texto.split("\n")
    if linhas and linhas[-1] == "":
        linhas.pop()
    total = len(linhas)
    if total == 0:
        return f"{c} está vazio."
    if inicio > total:
        raise CodigoInvalidoError(f"{c} tem só {total} linhas.")
    fim = min(total, fim_pedido or inicio + MAX_LINHAS_LEITURA - 1)
    fim = min(fim, inicio + MAX_LINHAS_LEITURA - 1)
    if fim < inicio:
        fim = inicio
    saida: list[str] = []
    tamanho = 0
    ultimo = inicio - 1
    for n in range(inicio, fim + 1):
        linha = linhas[n - 1].rstrip("\r")
        if len(linha) > MAX_LINHA_LEITURA:
            linha = linha[:MAX_LINHA_LEITURA] + f" …(+{len(linha) - MAX_LINHA_LEITURA} letras)"
        s = f"{n:>5}| {ocultar_segredos(linha)}"
        tamanho += len(s.encode("utf-8")) + 1
        if tamanho > MAX_RESPOSTA - 1024 and saida:
            break
        saida.append(s)
        ultimo = n
    cab = f"{c} — linhas {inicio}–{ultimo} de {total}."
    if ultimo < total:
        cab += f" Para continuar: de={ultimo + 1}."
    return cab + "\n" + "\n".join(saida)


def _inteiro(v: object, nome: str) -> int | None:
    if v is None or v == "":
        return None
    try:
        n = int(str(v).strip())
    except ValueError:
        raise CodigoInvalidoError(f"`{nome}` precisa ser um número de linha.") from None
    if n < 1:
        raise CodigoInvalidoError(f"`{nome}` começa em 1.")
    return n


def ver_pastas(pasta: object = None) -> str:
    """Sem pasta: o mapa do código. Com pasta: o que tem dentro dela."""
    if not str(pasta or "").strip():
        return _mapa()
    c, chave, real, resto = _resolver(pasta, pasta=True)
    if not real.is_dir():
        raise CodigoInvalidoError(f"Não achei a pasta {c}." + _parecidos(c))
    with LIMITE:
        return _conteudo_da_pasta(c, chave, real, resto)


def _conteudo_da_pasta(c: str, chave: str, real: Path, resto: list[str]) -> str:
    raiz = raizes()[chave]
    assert raiz is not None
    pastas: list[str] = []
    arquivos: list[str] = []
    try:
        itens = sorted(os.scandir(real), key=lambda e: e.name)
    except OSError:
        raise CodigoInvalidoError(f"Não consegui abrir a pasta {c}.") from None
    for e in itens:
        if e.name.startswith(".") or e.is_symlink():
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
    linhas = [f"{c}: {len(pastas)} pasta(s), {len(arquivos)} arquivo(s)."]
    itens_saida = pastas + arquivos
    linhas.extend(itens_saida[:MAX_ITENS_PASTA])
    if len(itens_saida) > MAX_ITENS_PASTA:
        linhas.append(f"  … e mais {len(itens_saida) - MAX_ITENS_PASTA}")
    return _cortar("\n".join(linhas))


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
        "\nDicas: o nome que aparece na tela costuma estar no .vue da página "
        "(`buscar_no_codigo` com o texto do botão ou da coluna); a regra costuma estar em "
        "apps/api/app/services; os robôs agendados estão em apps/api/app/worker.py."
    )
    return "\n".join(linhas)


def _cortar(texto: str) -> str:
    b = texto.encode("utf-8")
    if len(b) <= MAX_RESPOSTA:
        return texto
    return b[:MAX_RESPOSTA].decode("utf-8", "ignore") + "\n… (resposta cortada; refine a busca)"
