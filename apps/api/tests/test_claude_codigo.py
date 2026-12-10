"""Conector do Claude — ler o código do DaVinci (SÓ LEITURA).

Eduardo, 10/12/2026: "ele não está conseguindo ler o código do nosso sistema
… as mudanças que ele está fazendo quase sempre têm problema porque não
consulta o código e algumas coisas já têm". O Claude do chefe passa a
procurar, ler e listar o código (`buscar_no_codigo`, `ler_arquivo_do_codigo`,
`ver_pastas_do_codigo`) — e só o código: nada de .env, chave, node_modules,
pasta escondida, link que sai da pasta.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserRole
from app.routers import claude_conector as roteador
from app.services import claude_codigo as cc
from app.services import claude_tarefas

# --------------------------------------------------------------- repositório de mentira


def _escrever(raiz: Path, rel: str, texto: str) -> Path:
    p = raiz / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")
    return p


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """apps/api e apps/web de mentira + o que NUNCA pode sair (fora, .env, node_modules)."""
    api = tmp_path / "apps" / "api"
    web = tmp_path / "apps" / "web"
    _escrever(api, "app/main.py", "app = 'DaVinci'\n")
    _escrever(
        api,
        "app/services/margem.py",
        "# Regra da Margem\ndef segurar(pedido):\n    return 'Aguardando Cancelamento'\n",
    )
    _escrever(api, "app/routers/pedidos.py", "SITUACAO = 'Situação do pedido'\n")
    _escrever(api, "alembic/versions/0001_x.py", "# aguardando cancelamento no banco\n")
    _escrever(api, "tests/test_margem.py", "assert segurar(1) == 'Aguardando Cancelamento'\n")
    _escrever(api, "pyproject.toml", "[project]\nname='api'\n")
    _escrever(api, ".env", "DATABASE_URL=postgres://u:senhaforte@db/x\nAGUARDANDO=1\n")
    _escrever(api, "app/.segredo.py", "AGUARDANDO = 'escondido'\n")
    _escrever(api, "app/services/chave.pem", "Aguardando Cancelamento\n")
    _escrever(
        web,
        "pages/pedidos.vue",
        "<template>\n"
        + "".join(f"  <p>linha {i}</p>\n" for i in range(2, 1000))
        + "  <th>Aguardando Cancelamento</th>\n</template>\n",
    )
    _escrever(web, "components/Tabela.vue", "<div>aguardando  cancelamento</div>\n")
    _escrever(web, "node_modules/lib/index.js", "Aguardando Cancelamento\n")
    _escrever(web, ".nuxt/x.js", "Aguardando Cancelamento\n")
    _escrever(web, "tests/pedidos.cjs", "Aguardando Cancelamento\n")
    _escrever(web, "nuxt.config.ts", "export default {}\n")
    fora = _escrever(tmp_path, "fora/segredo.txt", "Aguardando Cancelamento: senha do banco\n")
    raizes = {"apps/api": api.resolve(), "apps/web": web.resolve()}
    monkeypatch.setattr(cc, "raizes", lambda: dict(raizes))
    return {"api": api, "web": web, "fora": fora, "raizes": raizes}


# --------------------------------------------------------------- buscar


def test_busca_sem_maiuscula_nem_acento_e_a_tela_primeiro(repo):
    r = cc.buscar("AGUARDANDO cancelamento")
    assert "3 ocorrência(s) em 3 arquivo(s)" in r
    # A tela vem antes da regra, e o banco por último.
    assert r.index("apps/web/pages/pedidos.vue") < r.index("apps/api/app/services/margem.py")
    assert r.index("apps/api/app/services/margem.py") < r.index("apps/api/alembic/versions")
    assert "1000: <th>Aguardando Cancelamento</th>" in r
    assert "    return 'Aguardando Cancelamento'" not in r  # trecho sem o recuo
    assert "3: return 'Aguardando Cancelamento'" in r
    # "situacao" acha "Situação".
    assert "apps/api/app/routers/pedidos.py" in cc.buscar("situacao do pedido")


def test_busca_nunca_entra_no_que_nao_e_codigo(repo):
    r = cc.buscar("Aguardando")
    for proibido in ("node_modules", ".nuxt", ".env", ".segredo", "chave.pem", "fora/", "senha"):
        assert proibido not in r
    # Testes ficam de fora por padrão…
    assert "tests/" not in r and "incluir_testes" not in r.split("\n")[0]
    # …e entram quando pede, ou quando a pasta é de teste.
    r = cc.buscar("Aguardando", incluir_testes=True)
    assert "apps/api/tests/test_margem.py" in r and "apps/web/tests/pedidos.cjs" in r
    assert "apps/web/tests/pedidos.cjs" in cc.buscar("aguardando", pasta="apps/web/tests")


def test_busca_numa_pasta_e_texto_curto(repo):
    r = cc.buscar("aguardando", pasta="web/pages")
    assert "em apps/web/pages" in r and "margem.py" not in r
    with pytest.raises(cc.CodigoInvalidoError, match="2 letras"):
        cc.buscar(" a ")
    with pytest.raises(cc.CodigoInvalidoError, match="longo demais"):
        cc.buscar("x" * 201)
    with pytest.raises(cc.CodigoInvalidoError):
        cc.buscar("aguardando", pasta="apps/web/node_modules")
    assert "nada encontrado" in cc.buscar("não existe em lugar nenhum")


def test_busca_com_muitos_resultados_corta_e_avisa(repo, monkeypatch):
    for i in range(40):
        _escrever(repo["api"], f"app/services/s{i:02d}.py", "x = 'repetido'\n" * 10)
    r = cc.buscar("repetido")
    assert "400 ocorrência(s) em 40 arquivo(s)" in r
    assert r.count("\n  ") <= cc.MAX_LINHAS_BUSCA + cc.MAX_ARQUIVOS_RESTO + 40
    assert "Mais " in r and "use `pasta`" in r


# --------------------------------------------------------------- ler


def test_le_com_numero_de_linha_e_por_partes(repo):
    r = cc.ler("apps/web/pages/pedidos.vue")
    assert r.startswith(
        "apps/web/pages/pedidos.vue — linhas 1–400 de 1001. Para continuar: de=401."
    )
    assert "\n    1| <template>" in r and "\n  400|   <p>linha 400</p>" in r
    assert "linha 401" not in r
    r = cc.ler("apps/web/pages/pedidos.vue", de=990)
    assert "linhas 990–1001 de 1001." in r and "Para continuar" not in r
    assert " 1000|   <th>Aguardando Cancelamento</th>" in r
    # caminho:linha (como a busca mostra) e caminho:de-ate.
    assert "linhas 1000–1001" in cc.ler("apps/web/pages/pedidos.vue:1000")
    assert "linhas 5–7 de" in cc.ler("`apps/web/pages/pedidos.vue:5-7`")
    # Nunca mais de 400 por vez.
    assert "linhas 1–400" in cc.ler("apps/web/pages/pedidos.vue", de=1, ate=999)
    with pytest.raises(cc.CodigoInvalidoError, match="só 1001 linhas"):
        cc.ler("apps/web/pages/pedidos.vue", de=5000)
    with pytest.raises(cc.CodigoInvalidoError, match="número de linha"):
        cc.ler("apps/web/pages/pedidos.vue", de="abc")


@pytest.mark.parametrize(
    "caminho",
    [
        "apps/api/.env",
        ".env",
        "apps/api/app/../.env",
        "apps/api/../../fora/segredo.txt",
        "/etc/passwd",
        "apps/api/app/.segredo.py",
        "apps/api/app/services/chave.pem",
        "apps/api/pyproject.toml",
        "apps/web/node_modules/lib/index.js",
        "apps/web/.nuxt/x.js",
        "apps/outro/x.py",
        "apps/api/app/services/margem.py\x00.vue",
        "",
    ],
)
def test_le_recusa_o_que_nao_e_codigo(repo, caminho):
    with pytest.raises(cc.CodigoInvalidoError):
        cc.ler(caminho)


def test_le_recusa_link_que_sai_da_pasta(repo):
    os.symlink(repo["fora"], repo["web"] / "pages" / "atalho.vue")
    with pytest.raises(cc.CodigoInvalidoError, match="não pode ser lido"):
        cc.ler("apps/web/pages/atalho.vue")
    # Pasta-link no meio do caminho também não vale (e a busca não entra).
    os.symlink(repo["fora"].parent, repo["web"] / "components" / "pasta_link")
    with pytest.raises(cc.CodigoInvalidoError, match="não pode ser lido"):
        cc.ler("apps/web/components/pasta_link/segredo.txt")
    r = cc.buscar("senha do banco", incluir_testes=True)
    assert "nada encontrado" in r and "atalho" not in r


def test_arquivo_que_nao_existe_sugere_parecido(repo):
    with pytest.raises(cc.CodigoInvalidoError, match=r"Parecidos: apps/web/pages/pedidos\.vue"):
        cc.ler("apps/web/components/pedidos.vue")


def test_sem_o_codigo_da_tela_diz_isso(repo, monkeypatch):
    monkeypatch.setattr(cc, "raizes", lambda: {**repo["raizes"], "apps/web": None})
    with pytest.raises(cc.CodigoInvalidoError, match="tela .apps/web. ainda não está"):
        cc.ler("apps/web/pages/pedidos.vue")
    r = cc.buscar("aguardando")
    assert "margem.py" in r and "ainda não está disponível" in r
    assert "apps/web: indisponível" in cc.ver_pastas()


# --------------------------------------------------------------- segredos


def test_segredo_sai_como_oculto_mas_texto_de_tela_fica(repo):
    _escrever(
        repo["api"],
        "app/services/integra.py",
        'API = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123"\n'
        'GH = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"\n'
        'URL = "postgresql://davinci:SenhaForte123@pg18/davinci"\n'
        'client_secret = "a1b2c3d4e5f6g7h8i9j0"\n'
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEAsegredosegredosegredo\n"
        "-----END RSA PRIVATE KEY-----\n"
        "token_expirado: 'Token expirado, conecte de novo'\n"
        'TOKEN_URL = "https://api.bling.com.br/Api/v3/oauth/token"\n'
        "depois = 1\n",
    )
    r = cc.ler("apps/api/app/services/integra.py")
    for segredo in ("sk-ant-api03", "ghp_abc", "SenhaForte123", "a1b2c3d4", "MIIEow", "segredo"):
        assert segredo not in r
    assert r.count("[oculto]") >= 5
    assert "Token expirado, conecte de novo" in r
    assert "https://api.bling.com.br/Api/v3/oauth/token" in r
    # A chave de várias linhas some sem bagunçar a numeração.
    assert "   10| depois = 1" in r
    # A busca compara com o texto mascarado: o segredo não é achado, a linha sim.
    assert "nada encontrado" in cc.buscar("sk-ant", pasta="apps/api/app")
    b = cc.buscar("API =", pasta="apps/api/app")
    assert "integra.py" in b and 'API = "[oculto]"' in b and "sk-ant-api03" not in b


# --------------------------------------------------------------- pastas


def test_ver_pastas_mapa_e_conteudo(repo):
    m = cc.ver_pastas()
    assert "apps/web:" in m and "pages/ — as telas" in m and "services/ — regras" in m
    assert "node_modules" not in m and ".nuxt" not in m
    r = cc.ver_pastas("apps/web")
    assert "pages/ (1 arquivos)" in r and "nuxt.config.ts" in r
    assert "node_modules" not in r and ".nuxt" not in r and "tests/ (1 arquivos)" in r
    r = cc.ver_pastas("apps/api/app/services")
    assert "margem.py" in r and "chave.pem" not in r
    with pytest.raises(cc.CodigoInvalidoError, match="Não achei a pasta"):
        cc.ver_pastas("apps/web/pages/telas")
    with pytest.raises(cc.CodigoInvalidoError, match="Pastas de apps/web: pages"):
        cc.ver_pastas("apps/web/telas")


def test_codigo_de_verdade_do_davinci_sem_mentira():
    """Sem trocar as raízes: acha este próprio recurso no código do repositório."""
    r = cc.buscar("def buscar(", pasta="apps/api/app/services")
    assert "apps/api/app/services/claude_codigo.py" in r
    assert "Conector do Claude" in cc.ler("apps/api/app/services/claude_codigo.py", ate=3)


# --------------------------------------------------------------- pelo conector (MCP)


@pytest.fixture
def limite(monkeypatch):
    chamadas: list[dict] = []

    async def _ok(**kw):
        chamadas.append(kw)
        return 1

    monkeypatch.setattr(roteador, "sliding_window_check", _ok)
    return chamadas


async def _token(client, db, make_user, auth_as, *, role=UserRole.ADMIN, email="chefe@x.com"):
    admin = await make_user(role=UserRole.ADMIN, email=f"adm-{email}")
    dono = await make_user(role=role, email=email)
    await db.commit()
    auth_as(admin)
    r = await client.post("/api/claude-conector", json={"user_id": str(dono.id), "nome": "Chefe"})
    assert r.status_code == 201, r.text
    auth_as(None)
    return r.json()["url"].split("/api/claude-mcp/")[1].split("/")[0]


def _chamar(nome, **args):
    return {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": nome, "arguments": args},
    }


@pytest.mark.asyncio
async def test_pelo_conector_admin_procura_e_le(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, repo, limite
):
    token = await _token(client, db, make_user, auth_as)
    url = f"/api/claude-mcp/{token}/mcp"
    r = await client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = {t["name"]: t for t in r.json()["result"]["tools"]}
    for nome in ("ver_pastas_do_codigo", "buscar_no_codigo", "ler_arquivo_do_codigo"):
        assert tools[nome]["annotations"]["readOnlyHint"] is True
    assert "buscar_no_codigo" in tools["pedir_mudanca"]["description"]

    r = await client.post(url, json=_chamar("buscar_no_codigo", texto="aguardando cancelamento"))
    res = r.json()["result"]
    assert res["isError"] is False and "apps/web/pages/pedidos.vue" in res["content"][0]["text"]
    # Ler o código tem o limite por minuto próprio (60), separado das tarefas (30).
    assert limite[-1]["key"].startswith("claude_mcp:rl:codigo:")
    assert limite[-1]["limit"] == roteador.LIMITE_CODIGO_MIN == 60

    r = await client.post(
        url, json=_chamar("ler_arquivo_do_codigo", caminho="apps/web/pages/pedidos.vue", de=999)
    )
    assert "  999|   <p>linha 999</p>" in r.json()["result"]["content"][0]["text"]

    r = await client.post(url, json=_chamar("ler_arquivo_do_codigo", caminho="apps/api/.env"))
    res = r.json()["result"]
    assert res["isError"] is True and "senhaforte" not in res["content"][0]["text"]

    r = await client.post(url, json=_chamar("ver_pastas_do_codigo"))
    assert "apps/web:" in r.json()["result"]["content"][0]["text"]

    # As outras ferramentas continuam no limite de sempre.
    await client.post(url, json=_chamar("listar_tarefas"))
    assert limite[-1]["key"] == f"claude_mcp:rl:{limite[-1]['key'].rsplit(':', 1)[1]}"
    assert limite[-1]["limit"] == roteador.LIMITE_CHAMADAS_MIN


@pytest.mark.asyncio
async def test_pelo_conector_quem_nao_e_admin_nao_le(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, repo, limite
):
    token = await _token(client, db, make_user, auth_as, role=UserRole.USER, email="vend@x.com")
    url = f"/api/claude-mcp/{token}/mcp"
    for nome, args in (
        ("buscar_no_codigo", {"texto": "aguardando"}),
        ("ler_arquivo_do_codigo", {"caminho": "apps/web/pages/pedidos.vue"}),
        ("ver_pastas_do_codigo", {}),
    ):
        r = await client.post(url, json=_chamar(nome, **args))
        res = r.json()["result"]
        assert res["isError"] is True
        assert res["content"][0]["text"] == "Ler o código do sistema é só para administradores."


def test_ferramentas_de_codigo_registradas():
    assert claude_tarefas.FERRAMENTAS_CODIGO == {
        "ver_pastas_do_codigo",
        "buscar_no_codigo",
        "ler_arquivo_do_codigo",
    }
    assert claude_tarefas.FERRAMENTAS_CODIGO <= set(claude_tarefas.FERRAMENTAS)


# --------------------------------------------------------------- revisão de 10/12/2026


def test_busca_nao_denuncia_segredo_pela_contagem(repo):
    """A busca compara com o texto JÁ mascarado: procurar o começo do segredo não acha."""
    _escrever(
        repo["api"],
        "app/services/cred.py",
        'client_secret = "Ab12Cd34Ef56Gh78Ij90"\n'
        "-----BEGIN PRIVATE KEY-----\nMIIEowSEGREDO\n-----END PRIVATE KEY-----\n",
    )
    for tentativa in ('client_secret = "ab1', "ab12cd34", "MIIEow"):
        assert "nada encontrado" in cc.buscar(tentativa, pasta="apps/api/app/services")
    r = cc.buscar("client_secret", pasta="apps/api/app/services")
    assert 'client_secret = "[oculto]"' in r and "Ab12" not in r


def test_linha_comprida_mascara_antes_de_cortar(repo):
    segredo = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdef"
    _escrever(
        repo["api"],
        "app/services/longa.py",
        f'k = "{segredo}"; ' + "a" * 40 + " alvo_x " + "b" * 300 + "\n"
        + "x = 1; " + "c" * 395 + f' api_key = "Zz9{segredo[3:]}"\n',
    )  # fmt: skip
    b = cc.buscar("alvo_x", pasta="apps/api/app/services")
    assert "alvo_x" in b and "GHIJKLMNOP" not in b
    r = cc.ler("apps/api/app/services/longa.py")
    assert "GHIJKLMNOP" not in r and "[oculto]" in r
    # A linha comprida sai em pedaços: '    2| …' e '   2+| …'.
    assert "\n    2| x = 1; " in r and "\n   2+| " in r and "\n   1+| " not in r


def test_nao_esconde_o_que_nao_e_segredo(repo):
    _escrever(
        repo["api"],
        "app/services/normal.py",
        'CHAVE_SEM_QUOTA = "17track:sem_quota"\n'
        'proxy = f"socks5://{usuario}:{senha}@{host}"\n'
        '# formato "http://usuario:senha@host:porta"\n'
        'URL = "postgresql://davinci:SenhaForte123@pg18/davinci"\n'
        "BLING_CLIENT_SECRET=a1b2c3d4e5f6g7h8\n",
    )
    r = cc.ler("apps/api/app/services/normal.py")
    assert '"17track:sem_quota"' in r
    assert "socks5://{usuario}:{senha}@{host}" in r
    assert "http://usuario:senha@host:porta" in r
    assert "SenhaForte123" not in r and "a1b2c3d4" not in r


def test_mensagens_de_pasta_e_arquivo(repo):
    with pytest.raises(cc.CodigoInvalidoError, match="é um arquivo, não uma pasta"):
        cc.ver_pastas("apps/web/nuxt.config.ts")
    with pytest.raises(cc.CodigoInvalidoError, match="é um arquivo, não uma pasta"):
        cc.ver_pastas("apps/web/pages/pedidos.vue")
    for pasta in ("apps/web/pages", "apps/web", "apps/api/app"):
        with pytest.raises(cc.CodigoInvalidoError, match="é uma pasta, não um arquivo"):
            cc.ler(pasta)


def test_tailwind_filtro_e_migration_mais_nova_primeiro(repo):
    _escrever(repo["web"], "tailwind.config.ts", "export default { theme: { cor: 'azul' } }\n")
    assert "cor: 'azul'" in cc.ler("apps/web/tailwind.config.ts")
    assert "apps/web/tailwind.config.ts" in cc.buscar("cor: 'azul'")
    for n in (2, 3, 10):
        _escrever(repo["api"], f"alembic/versions/{n:04d}_x.py", "# x\n")
    r = cc.ver_pastas("apps/api/alembic/versions")
    assert r.index("0010_x.py") < r.index("0003_x.py") < r.index("0001_x.py")
    r = cc.ver_pastas("apps/api/alembic/versions", filtro="0003")
    assert "0003_x.py" in r and "0010_x.py" not in r and 'com "0003" no nome' in r


def test_busca_com_cara_de_regex_explica(repo):
    r = cc.buscar("Aguardando Cancelamento|xyz")
    assert "nada encontrado" in r and "não regex" in r


def test_limite_de_linhas_avisa_o_que_faltou_no_arquivo(repo, monkeypatch):
    monkeypatch.setattr(cc, "MAX_LINHAS_BUSCA", 2)
    _escrever(repo["api"], "app/services/zz.py", "marca\n" * 6)
    r = cc.buscar("marca", pasta="apps/api/app/services")
    assert "zz.py (6)" in r and "… mais 4 neste arquivo" in r


@pytest.mark.asyncio
async def test_leitura_ocupada_espera_com_prazo_e_solta_o_banco(monkeypatch):
    commits: list[int] = []

    class _Sessao:
        async def commit(self):
            commits.append(1)

    class _Dono:
        role = UserRole.ADMIN

    monkeypatch.setattr(claude_tarefas, "ESPERA_CODIGO_S", 0.05)
    sem = claude_tarefas._semaforo_codigo()
    for _ in range(claude_tarefas.MAX_LEITURAS_CODIGO):
        await sem.acquire()
    try:
        with pytest.raises(claude_tarefas.TarefaInvalidaError, match="ocupada"):
            await claude_tarefas._ler_codigo(_Sessao(), _Dono(), "t", lambda: "x")
    finally:
        for _ in range(claude_tarefas.MAX_LEITURAS_CODIGO):
            sem.release()
    assert commits == [1]
    assert await claude_tarefas._ler_codigo(_Sessao(), _Dono(), "t", lambda: "ok") == "ok"


# --------------------------------------------------------------- verificação na produção (10/12)

FALSOS_QUE_ESCONDE = [
    "CREDENTIALS_KEY=Zq81fakeAbcdefGhijklmnopqrstuvwxyz0123456789=",
    "FERNET_KEY = 'Zq81fakeAbcdefGhijklmnopqrstuvwxyz012345678='",
    '    secret_key: str = "abc123fakeValorDeTeste"',
    '    ml_token: Optional[str] = "abc123fakeValorDeTeste"',
    'x = os.getenv("ML_TOKEN", "abc123fakeValorDeTeste")',
    "const t = process.env.APP_TOKEN || 'abc123fakeValorDeTeste'",
    "REDIS_URL=redis://:Zq81fakeSenha77xx@redis:6379/0",
    'DB = "postgresql://davinci:Ab*12fakexx@db/davinci"',
    'senha = "Ab12cd34ef"',
    'headers = {"Authorization": "Bearer abc123fakeTokenDeTesteXYZ"}',
    'headers = {"Authorization": "Basic YWJjMTIzOmZha2VTZW5oYTEyMw=="}',
    'STRIPE = "sk_' + 'live_abc123fakeValorDeTesteXYZ"',
    'x = "APP_' + 'USR-1234567890123456-121012-abc123fakevalor-123456789"',
    'r = "T' + 'G-0123456789abcdef01234567-123456789"',
    'g = "AI' + 'zaSyA1234567890fakeValorDeTesteXYZabc"',
    'a = "At' + 'zr|IwEBIabc123fakeValorDeTesteXYZ"',
    'c = "amzn1.' + 'oa2-cs.v1.0123456789abcdef0123456789abcdef"',
    'm = "EA' + 'Aabc123fakeValorDeTesteXYZabc123fakeValor"',
    'url = "https://api.x.com/v1?access_token=abc123fakeValorDeTeste&page=2"',
    "client_secret=abc123fakeValorDeTeste",
    "DB_PASS=abc123fakeValorDeTeste",
    "PRIVATE_KEY=abc123fakeValorDeTeste",
    'WEBHOOK_SEGREDO = "abc123fakeValorDeTeste"',
    'CHAVE = "Zq81fakeAbcdefGhijklmnopqrstuvwxyz01234567"',
    '"app_key": "0123456789abcdef0123456789abcdef"',
    "https://mega.nz/file/AbCd1234#Zq81fakeAbcdefGhijklmnopqrstuvwxyz0123456",
]
NAO_E_SEGREDO = [
    'CHAVE_SEM_QUOTA = "17track:sem_quota"',
    'KEY = "claude_mcp:rl:codigo:123"',
    'token_expires_at="2026-12-10T10:00:00Z"  # date, not a token',
    "mala-sk-premium-preta-grande-20kg",
    'proxy = f"socks5://{usuario}:{senha}@{host}"',
    "socks://base64(usuario:senha)@host:porta",
    'senha_trocada = "Senha trocada com sucesso"',
    "token = obter_token(conta_123)",
    "senha = nova_senha_123",
    'headers["Authorization"] = f"Bearer {token}"',
    "chave_nfe = '35241212345678000190550010000012341000012345'",
    'url = f"https://x.com/v1?access_token={token}"',
    "Token expirado, conecte de novo",
    "{ chave: 'imposto7', rotulo: 'Imposto 7%', largura: 84 },",
    'CHAVE_DONO_ANTES = "_a12_abcd_ef"',
    "const CHAVE_OCULTAR_COLUNA_7D = 'precos.ocultarColuna7d'",
    "// Cadastros › Envios Threema manda ?chave=<chave>&dias=7).",
    '(r"://[^/\\s:@]+:[^/\\s@]+@", "://[oculto]@",',
    "# usuário pode ser vazio: redis://:senha@",
    '(r"://[^/\\s:@]+:[^/\\s@]+@", "://***:***@",',
    'HERMES_TOKEN_SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"',
    'r"(?i)(?<=://)(?!(?:usuario|user|u):(?:senha|pass|password)@)[^/\\s:@]+:[^/\\s@]+(?=@)"',
]


@pytest.mark.parametrize("linha", FALSOS_QUE_ESCONDE)
def test_mascara_pega_formatos_que_escapavam(linha):
    r = cc.ocultar_segredos(linha)
    assert "[oculto]" in r
    for pedaco in ("abc123fake", "Zq81fake", "0123456789abcdef0123", "YWJjMTIz", "Ab*12fake"):
        assert pedaco not in r


@pytest.mark.parametrize("linha", NAO_E_SEGREDO)
def test_mascara_nao_esconde_o_que_nao_e_segredo(linha):
    assert cc.ocultar_segredos(linha) == linha


def test_busca_dentro_de_um_arquivo(repo):
    _escrever(repo["api"], "app/services/grande.py", "".join(f"cpf {i}\n" for i in range(100)))
    _escrever(repo["api"], "app/services/outro.py", "cpf\n")
    r = cc.buscar("cpf", pasta="apps/api/app/services/grande.py")
    assert "em apps/api/app/services/grande.py" in r and "outro.py" not in r
    assert "  80: cpf 79" in r and "… mais 20 neste arquivo" in r
    assert "nada encontrado" in cc.buscar("zzqq", pasta="apps/web/nuxt.config.ts")


def test_arquivo_fora_da_lista_parece_que_nao_existe(repo):
    _escrever(repo["api"], "app/routers/x.py.bak-2026", "segredo\n")
    for chamada in (
        lambda: cc.ver_pastas("apps/api/app/routers/x.py.bak-2026"),
        lambda: cc.buscar("segredo", pasta="apps/api/app/routers/x.py.bak-2026"),
    ):
        with pytest.raises(cc.CodigoInvalidoError, match="Não achei a pasta"):
            chamada()


@pytest.mark.parametrize(
    ("caminho", "kw", "erro"),
    [
        ("apps/api/app/main.py:" + "9" * 5000, {}, "número de linha"),
        ("apps/api/app/main.py:1-" + "9" * 5000, {}, "número de linha"),
        ("apps/api/app/main.py:1:2:3", {}, "início-fim"),
        ("apps/api/app/main.py:0", {}, "começa em 1"),
        ("apps/api/app/main.py:5-2", {}, "vem antes do início"),
        ("apps/api/app/main.py", {"de": 5, "ate": 2}, "vem antes do início"),
        ("apps/api/app/main.py\n/", {}, "Caminho inválido"),
    ],
)
def test_numero_de_linha_e_caminho_estranhos(repo, caminho, kw, erro):
    with pytest.raises(cc.CodigoInvalidoError, match=erro):
        cc.ler(caminho, **kw)


def test_mapa_fala_estoque_e_menu(repo):
    r = cc.ver_pastas()
    assert "Estoque" in r and "AppSidebar.vue" in r and "controle-estoque.vue" in r
