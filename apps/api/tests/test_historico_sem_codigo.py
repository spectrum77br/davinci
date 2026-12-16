"""O Histórico não mostra o código dos links que abrem algo sem login (M-966, 16/12/2026).

"Aprovar pelo celular" é uma página aberta só com o código do endereço, e o clique nela fica no
Histórico com a página inteira. Com a caixinha do grupo mais gente vê o Histórico: a gaveta, a lista
e o Excel trocam o código por ***, também nos registros antigos. O banco fica como está.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
import uuid
from datetime import UTC, datetime
from io import BytesIO

import openpyxl
import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from app.config import get_settings
from app.historico import leitura
from app.models import HistoricoAlteracao, HistoricoEvento, UserRole
from app.security.jwt import issue_session_token

CODIGO = "MzExMjE0OjE3NjU4.abc-DEF_99"


def _rotas_sem_login():
    """Toda rota que responde sem login e sem a senha de um robô, com as do Marketing."""
    from app import routers
    from app.main import app

    marketing = [
        modulo.router
        for m in pkgutil.iter_modules(routers.__path__)
        if m.name.startswith("marketing")
        and hasattr(modulo := importlib.import_module(f"app.routers.{m.name}"), "router")
    ]

    def todas(rotas):
        for r in rotas:
            if isinstance(r, APIRoute):
                yield r
            elif hasattr(r, "original_router"):  # o FastAPI novo guarda o roteador incluído
                yield from todas(r.original_router.routes)

    def portas(dep) -> set[str]:
        return {
            nome
            for d in dep.dependencies
            for nome in (getattr(d.call, "__name__", "?"), *portas(d))
            if nome != "get_session"
        }

    for r in todas([*app.routes, *(r for m in marketing for r in m.routes)]):
        if not portas(r.dependant):
            yield r


def test_todo_link_com_codigo_sai_sem_ele():
    """Falhou aqui? Rota nova que abre sem login pelo código: ponha em nomes.LINK_SEM_LOGIN."""
    e_codigo = re.compile(r"\{(token|secret|segredo|state|codigo|code|chave|key|hash)(:path)?\}")
    links = set()
    for r in _rotas_sem_login():
        if e_codigo.search(r.path):
            links.add(re.sub(r"\{\w+\}", "x1", e_codigo.sub(CODIGO, r.path)))
        if "t" in {q.name for q in r.dependant.query_params}:
            links.add(re.sub(r"\{\w+\}", "x1", r.path) + f"?t={CODIGO}")
    assert f"/api/aprovar/{CODIGO}" in links
    assert f"/api/reprovar/{CODIGO}" in links
    assert f"/api/chamados/juridico/dossie/{CODIGO}" in links
    assert f"/api/denuncia/relatorios/x1/excel/link?t={CODIGO}" in links
    assert len(links) > 9
    assert sorted(x for x in links if CODIGO in leitura.sem_codigo(x)) == []


def test_so_o_codigo_sai():
    def ler(texto: str) -> str:
        return leitura.sem_codigo(texto)

    assert ler(f"/api/aprovar/{CODIGO}") == "/api/aprovar/***"
    assert ler(ler(f"/api/aprovar/{CODIGO}")) == "/api/aprovar/***"
    assert ler(f'veja "https://davinci.x/api/reprovar/{CODIGO}" hoje') == (
        'veja "https://davinci.x/api/reprovar/***" hoje'
    )
    assert ler(f"/api/claude-mcp/{CODIGO}/mcp") == "/api/claude-mcp/***/mcp"
    assert ler(f"/api/denuncia/relatorios/2026-12-16/excel/link?a=1&t={CODIGO}&b=2") == (
        "/api/denuncia/relatorios/2026-12-16/excel/link?a=1&t=***&b=2"
    )
    for igual in (
        "/margem",
        "/users/7d1f0c7e-0000-4000-8000-000000000001",
        "/api/chamados/7d1f0c7e-0000-4000-8000-000000000001/mensagens",
        "/api/sistema/mudancas/966/aprovar",
        "/api/marketing/creatives/12/aprovar",
        "https://mega.nz/file/abc#chave",
    ):
        assert ler(igual) == igual
    assert leitura.sem_codigo({"a": [1, None, {"b": f"/api/ipcel/{CODIGO}"}]}) == {
        "a": [1, None, {"b": "/api/ipcel/***"}]
    }


@pytest.mark.asyncio
async def test_gaveta_lista_e_excel_sem_o_codigo(client, db, make_user):
    eu = await make_user(
        role=UserRole.USER, permissions={"usuarios_historico": {"view": True, "edit": False}}
    )
    link = f"https://davinci.x/api/aprovar/{CODIGO}"
    req = uuid.uuid4()
    evento = HistoricoEvento(
        req_id=req,
        criado_em=datetime.now(UTC),
        ator_id=eu.id,
        ator_nome="Ana",
        metodo="POST",
        rota="/api/aprovar/{token}",
        caminho="/api/aprovar/***",
        pagina=f"/api/aprovar/{CODIGO}",
        tela="Conciliação › Margem",
        acao="aprovou o pedido pelo celular (Threema)",
        status=200,
        n_alteracoes=1,
        itens_texto=link,
        corpo={"aviso": {"links": [link]}},
    )
    db.add(evento)
    db.add(
        HistoricoAlteracao(
            req_id=req,
            tabela="bancos",
            registro_id=str(uuid.uuid4()),
            operacao="U",
            antes={"nome": link},
            depois={"nome": "Itaú"},
            item=link,
        )
    )
    await db.commit()
    token, _, _ = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)

    r = await client.get("/api/historico")
    assert r.status_code == 200, r.text
    [linha] = r.json()["items"]
    assert CODIGO not in r.text
    assert "/api/aprovar/***" in linha["acao_texto"]

    r = await client.get(f"/api/historico/{linha['id']}")
    assert r.status_code == 200, r.text
    assert CODIGO not in r.text
    assert r.json()["pagina"] == "/api/aprovar/***"
    assert r.json()["alteracoes"][0]["campos"][0]["antes"].endswith("/api/aprovar/***")

    hoje = datetime.now(leitura.BRT).date().isoformat()
    r = await client.get("/api/historico/excel", params={"de": hoje, "ate": hoje})
    assert r.status_code == 200, r.text
    folha = openpyxl.load_workbook(BytesIO(r.content)).active
    linhas = [[str(v) for v in x] for x in folha.iter_rows(values_only=True)]
    assert linhas[1][2] == linha["acao_texto"]
    assert CODIGO not in str(linhas)

    # o que foi gravado não muda
    gravada = await db.scalar(select(HistoricoEvento.pagina).where(HistoricoEvento.req_id == req))
    assert gravada == f"/api/aprovar/{CODIGO}"
