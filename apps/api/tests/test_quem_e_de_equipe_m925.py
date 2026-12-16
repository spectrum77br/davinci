"""M-925 (Prévia 165, S4, 15/12/2026): quem é "de equipe" lê o cadastro.

Aqui a prova do "NÃO MUDA": com as três equipes de hoje no cadastro, a régua nova responde o mesmo
que a antiga (a lista fixa 101/102/103) para cada papel, cada conjunto de códigos e cada permissão.
A equipe nova (104) só entra quando está no cadastro, e sai quando sai dele.
"""

from __future__ import annotations

from itertools import product

import pytest
from sqlalchemy import text

from app.config import get_settings
from app.models import User, UserRole, UserStatus
from app.routers import atendimento as rota
from app.services import equipes as svc
from app.services import erp_acesso
from app.services.atendimento import acesso, respostas_prontas

pytestmark = pytest.mark.asyncio

# A lista fixa de antes da M-925 (deps/team_scope.NOMES_EQUIPES), copiada de propósito.
ANTES = {101, 102, 103}

CODIGOS = (
    None,
    [],
    [101],
    [102],
    [103],
    [101, 103],
    [102, 201],
    [201, 10001],
    [104],
    [1],
    [True],
    ["101"],
    [101.0],
    [None],
)
PERMISSOES = {
    "sem nada": {},
    "venda": {"erp_pedidos": {"view": True, "edit": False, "delete": False}},
    "armazém": {"controle_estoque": {"view": True, "edit": True, "delete": False}},
}


def _vale_antes(n: object) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and n in ANTES


def _pessoas():
    papeis = (UserRole.ADMIN, UserRole.USER)
    situacoes = (UserStatus.ACTIVE, UserStatus.PENDING)
    for papel, situacao, codigos, (nome, permissoes), tags in product(
        papeis, situacoes, CODIGOS, PERMISSOES.items(), (None, ["mala"])
    ):
        u = User(
            open_id="email:pessoa@davinci-test.com",
            email="pessoa@davinci-test.com",
            role=papel,
            status=situacao,
            permissions=permissoes,
            sales_teams=codigos,
            stock_tags=tags,
        )
        yield f"{papel.value}/{situacao.value}/{nome}/{codigos}/{tags}", u


async def test_com_as_tres_de_hoje_ninguem_ganha_nem_perde(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "dono@davinci-test.com")
    assert [e["id"] for e in await svc.equipes_do_cadastro(db)] == [101, 102, 103]
    mexem = {True: 0, False: 0}
    for quem, u in _pessoas():
        antes = [n for n in (u.sales_teams or []) if _vale_antes(n)]
        assert erp_acesso.das_equipes_de_venda(u) is bool(antes), quem
        admin = u.role == UserRole.ADMIN
        if u.status != UserStatus.ACTIVE:
            altera = False
        elif admin:
            altera = erp_acesso.liberado(u)
        else:
            altera = bool(antes) and erp_acesso.ve_pedidos(u)
        assert erp_acesso.altera_produtos_do_pedido(u) is altera, quem
        mexem[altera] += 1
        do_atendimento = frozenset() if admin else frozenset(antes)
        assert respostas_prontas.equipes_do_usuario(u) == do_atendimento, quem
        assert rota._de_equipe(u) is (acesso.pode_responder(u) and bool(do_atendimento)), quem
    assert mexem[True] and mexem[False]  # a tabela cobre os dois lados


async def test_a_lista_e_a_do_cadastro_entra_e_sai(db, equipe_4):
    """Sem leitura, a 104 não vale (a reserva são as três de hoje); lida, vale; apagada, não."""
    assert not svc.e_codigo_de_equipe(104)
    await svc.equipes_do_cadastro(db)
    assert svc.codigos_das_equipes() == [101, 102, 103, 104]
    for n, vale in ((101, True), (104, True), (105, False), (201, False), (10001, False)):
        assert svc.e_codigo_de_equipe(n) is vale, n
    for n in (None, True, "101", 101.5, 4, 1):
        assert not svc.e_codigo_de_equipe(n), n
    assert svc.codigos_das_equipes([{"id": 102, "numero": 2, "nome": "x"}]) == [102]
    await db.execute(text("DELETE FROM equipes WHERE id = 104"))
    await db.commit()
    await svc.equipes_do_cadastro(db)
    assert not svc.e_codigo_de_equipe(104)


async def test_a_leitura_que_falha_fica_com_a_ultima_lista(db, equipe_4, monkeypatch):
    """Ninguém perde nem ganha acesso por uma falha de leitura: vale a última lista lida."""
    await svc.equipes_do_cadastro(db)

    async def _quebra(_session):
        raise RuntimeError("sem cadastro")

    monkeypatch.setattr(svc, "_ler", _quebra)
    await svc.equipes_do_cadastro(db)
    assert svc.codigos_das_equipes() == [101, 102, 103, 104]
