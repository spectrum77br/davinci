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
        "# Regra da Margem\n"
        "def segurar(pedido):\n"
        "    return 'Aguardando Cancelamento'\n",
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
    b = cc.buscar("sk-ant", pasta="apps/api/app")
    assert "integra.py" in b and "sk-ant-api03" not in b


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
