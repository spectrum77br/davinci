"""M-953 (15/12/2026): "quem fez" sai com o NOME do usuário, nunca o e-mail.

O dono: "as alterações do sistema, que aparecia o e-mail do usuário, agora aparece o nome do
usuário". Sem nome no cadastro = "—". O e-mail continua guardado e nas listas de acesso.
"""

from __future__ import annotations

import ast
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    Chamado,
    ChamadoMensagem,
    HistoricoAcesso,
    HistoricoEvento,
    MargemAudit,
    Tarefa,
    User,
    UserRole,
)
from app.models.logistica import Logistica
from app.security.jwt import issue_session_token
from app.services import logistica_meli
from app.services.quem_fez import (
    SEM_NOME,
    chave_de_pessoa,
    nome_do_usuario,
    nome_ou_traco,
    nomes_por_chave,
    traduzir,
)
from tests.test_estoque_abrir_chamado import _pedido

EDITA_LOGISTICA = {"logistica": {"view": True, "edit": True}}


async def _pessoa(db, make_user, nome: str | None, **kw) -> User:
    u = await make_user(**kw)
    u.name = nome
    await db.commit()
    return u


# ── A função ──────────────────────────────────────────────────────────────


def test_o_nome_aparado_ou_o_traco():
    com = SimpleNamespace(name="  Ana Inventada ", email="ana@teste.invalid")
    assert nome_do_usuario(com) == "Ana Inventada"
    for vazio in (None, "", "   "):
        assert nome_do_usuario(SimpleNamespace(name=vazio, email="ana@teste.invalid")) == SEM_NOME
        assert nome_ou_traco(vazio) == SEM_NOME
    assert nome_do_usuario(None) == SEM_NOME == "—"


def test_so_a_chave_de_pessoa_e_traduzida():
    """O nome pronto e o rótulo de robô passam como vieram; traduzir duas vezes dá o mesmo."""
    prontos = ("Ana Inventada", "Base anterior", "robô de pedidos", "Loja @ Centro", "—", "", None)
    for pronto in prontos:
        assert chave_de_pessoa(pronto) is None
        assert traduzir(pronto, {}) == pronto
    nomes = {"ana@teste.invalid": "Ana Inventada"}
    uma = traduzir(" ANA@teste.invalid ", nomes)
    assert uma == "Ana Inventada" == traduzir(uma, nomes)
    assert traduzir("saiu@teste.invalid", nomes) == SEM_NOME
    assert traduzir(f"usuario:{uuid.uuid4()}", nomes) == SEM_NOME
    assert traduzir(str(uuid.uuid4()), nomes) == SEM_NOME


@pytest.mark.asyncio
async def test_a_chave_do_erp_acha_a_pessoa_pelo_email_open_id_ou_id(db, make_user):
    ana = await _pessoa(db, make_user, "Ana Inventada")
    bia = await _pessoa(db, make_user, "Bia Inventada")
    bia.open_id = f"usuario:{uuid.uuid4()}"
    sem = await _pessoa(db, make_user, None)
    await db.commit()
    quem = [f" {ana.email.upper()} ", bia.open_id, str(bia.id), sem.email, "x@y.invalid", "robô"]
    nomes = await nomes_por_chave(db, [*quem, None])
    assert [traduzir(q, nomes) for q in quem] == [
        "Ana Inventada",
        "Bia Inventada",
        "Bia Inventada",
        "—",
        "—",
        "robô",
    ]
    assert await nomes_por_chave(db, ["robô", None, ""]) == {}


# ── Nenhum lugar volta a mostrar "nome ou e-mail" ─────────────────────────

# Quem COMPARA pelo e-mail para achar a pessoa ou conferir o acesso continua com ele.
COMPARA_PELO_EMAIL = {"services/claude_tarefas.py", "services/flex_config.py"}


def _cita(no: ast.AST, palavra: str) -> bool:
    return any(
        (isinstance(x, ast.Attribute) and x.attr == palavra)
        or (isinstance(x, ast.Name) and x.id == palavra)
        or (isinstance(x, ast.Constant) and x.value == palavra)
        for x in ast.walk(no)
    )


def test_nenhum_nome_ou_email_no_servidor():
    """`user.name or user.email` (e parecidos) em qualquer arquivo do servidor, fora quem compara.
    O `erp_local` é da M-957, que traduz na leitura dele."""
    app = Path(__file__).parents[1] / "app"
    achados = []
    for arquivo in sorted(app.rglob("*.py")):
        rel = arquivo.relative_to(app).as_posix()
        if rel.startswith("erp_local/") or rel in COMPARA_PELO_EMAIL:
            continue
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            if (
                isinstance(no, ast.BoolOp)
                and isinstance(no.op, ast.Or)
                and _cita(no, "email")
                and (_cita(no, "name") or _cita(no, "nome"))
            ):
                achados.append(f"{rel}:{no.lineno}")
    assert achados == []


# ── Os 2 chamados que gravavam só o e-mail ────────────────────────────────


async def _autores(db, pedido: str) -> set[str]:
    linhas = await db.execute(
        select(ChamadoMensagem.autor_nome)
        .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
        .where(Chamado.pedido_bling == pedido, ChamadoMensagem.tipo == "abertura")
    )
    return set(linhas.scalars())


@pytest.mark.asyncio
@pytest.mark.parametrize(("nome", "sai"), [("Ana Inventada", "Ana Inventada"), (None, "—")])
async def test_chamado_do_pedido_parado(client, db, make_user, auth_as, nome, sai):
    auth_as(await _pessoa(db, make_user, nome, role=UserRole.ADMIN))
    numero = "930951" if nome else "930952"
    await _pedido(db, numero)
    r = await client.post(f"/api/estoque/pedidos/{numero}/abrir-chamado")
    assert r.status_code == 200, r.text
    assert await _autores(db, numero) == {sai}


@pytest.mark.asyncio
async def test_chamado_da_logistica(client, db, make_user, auth_as, monkeypatch):
    from app.routers import logistica as rota

    async def mensagem(_session, _c):
        return "Pedido parado."

    async def abre(_session, _c, _mensagem):
        return "5001"

    monkeypatch.setattr(rota, "_mensagem_chamado_para", mensagem)
    monkeypatch.setattr(logistica_meli, "enviar_chamado_for_row", abre)
    auth_as(await _pessoa(db, make_user, "Ana Inventada", role=UserRole.ADMIN))
    linha = Logistica(
        pedido_bling="930953", pedido_marketplace="2000000953", plataforma="Mercado Livre"
    )
    db.add(linha)
    await db.commit()
    r = await client.post(f"/api/logistica/{linha.id}/enviar-chamado")
    assert r.status_code == 200, r.text
    assert await _autores(db, "930953") == {"Ana Inventada"}


# ── Integrações › Histórico › Alterações ──────────────────────────────────


def _evento(ator: User | None, gravado: str | None, **kw) -> HistoricoEvento:
    return HistoricoEvento(
        req_id=uuid.uuid4(),
        ator_id=ator.id if ator else None,
        ator_nome=gravado,
        via="tela",
        metodo="POST",
        rota="/api/x",
        caminho="/api/x",
        status=200,
        criado_em=datetime.now(UTC) - timedelta(minutes=5),
        **kw,
    )


@pytest.mark.asyncio
async def test_historico_le_o_nome_pelo_id_tambem_nos_eventos_antigos(client, db, make_user):
    eu = await _pessoa(db, make_user, "Zeca Inventado", role=UserRole.ADMIN)
    ana = await _pessoa(db, make_user, "Ana Inventada")
    sem = await _pessoa(db, make_user, None)
    db.add(HistoricoAcesso(user_id=eu.id, pode_gerenciar=False, liberado_por=eu.id))
    antigo = _evento(ana, ana.email, itens_texto="antigo")
    db.add_all(
        [
            antigo,
            _evento(sem, sem.email, itens_texto="sem nome"),
            _evento(None, "DaVinci (automático)", itens_texto="robô"),
            _evento(None, "Quem Saiu", itens_texto="saiu"),
        ]
    )
    await db.commit()
    token, _, _ = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)

    corpo = (await client.get("/api/historico")).json()
    assert {x["itens"]: x["ator"] for x in corpo["items"]} == {
        "antigo": "Ana Inventada",
        "sem nome": "—",
        "robô": "DaVinci (automático)",
        "saiu": "Quem Saiu",
    }
    # O filtro "Quem": o nome, uma vez por pessoa, e o id para filtrar.
    assert {p["id"]: p["nome"] for p in corpo["pessoas"]} == {
        str(ana.id): "Ana Inventada",
        str(sem.id): "—",
    }
    r = await client.get("/api/historico", params={"ator": str(ana.id)})
    assert [x["itens"] for x in r.json()["items"]] == ["antigo"]

    async def busca(texto: str) -> set[str]:
        r = await client.get("/api/historico", params={"busca": texto})
        return {x["itens"] for x in r.json()["items"]}

    assert await busca("ana invent") == {"antigo"}  # gravado com o e-mail, acha pelo nome
    assert await busca("quem saiu") == {"saiu"}
    assert await busca(ana.email) == set()
    # A gaveta.
    assert (await client.get(f"/api/historico/{antigo.id}")).json()["ator"] == "Ana Inventada"
    assert ana.email not in json.dumps(corpo) and sem.email not in json.dumps(corpo)


@pytest.mark.asyncio
async def test_o_evento_novo_ja_grava_o_nome(client, db, make_user):
    eu = await _pessoa(db, make_user, "Ana Inventada", role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    r = await client.post(
        "/api/pricing/store-info", json={"platform": "shopee", "account_name": "loja inventada"}
    )
    assert r.status_code in (200, 201), r.text
    gravados = set((await db.execute(select(HistoricoEvento.ator_nome))).scalars())
    assert gravados == {"Ana Inventada"}


# ── As respostas que traziam o e-mail ─────────────────────────────────────


@pytest.mark.asyncio
async def test_margem_audit_sem_email(client, db, make_user, auth_as):
    from app.deps.auth import require_owner
    from app.main import app

    ana = await _pessoa(db, make_user, "Ana Inventada")
    sem = await _pessoa(db, make_user, None)
    for pedido, quem in (("1", ana.id), ("2", sem.id), ("3", None)):
        db.add(MargemAudit(acao="situacao", pedido_bling=pedido, origem="teste", mudado_por=quem))
    await db.commit()
    app.dependency_overrides[require_owner] = lambda: ana
    try:
        r = await client.get("/api/margem-audit")
    finally:
        app.dependency_overrides.pop(require_owner, None)
    assert r.status_code == 200, r.text
    itens = {x["pedido_bling"]: x for x in r.json()["items"]}
    assert {n: x["mudado_por_nome"] for n, x in itens.items()} == {
        "1": "Ana Inventada",
        "2": "—",
        "3": None,
    }
    assert all("mudado_por_email" not in x for x in itens.values())
    assert "@" not in r.text


@pytest.mark.asyncio
async def test_tarefas_sem_email(client, db, make_user, auth_as):
    adm = await _pessoa(db, make_user, "Zeca Inventado", role=UserRole.ADMIN)
    sem = await _pessoa(db, make_user, None)
    for quem, texto in ((adm, "com nome"), (sem, "sem nome")):
        db.add(
            Tarefa(
                responsavel_id=quem.id,
                data_inicio=datetime.now(UTC).date(),
                tarefa=texto,
                created_by=adm.id,
            )
        )
    await db.commit()
    auth_as(adm)
    r = await client.get("/api/tarefas")
    assert r.status_code == 200, r.text
    assert {x["tarefa"]: x["responsavel_name"] for x in r.json()} == {
        "com nome": "Zeca Inventado",
        "sem nome": "—",
    }
    assert all("responsavel_email" not in x for x in r.json()) and "@" not in r.text
