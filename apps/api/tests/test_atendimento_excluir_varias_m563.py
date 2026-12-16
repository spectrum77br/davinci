"""M-563 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Atendimento › Respostas
prontas e Manual do agente excluem as MARCADAS de uma vez. Sem rota nova: a tela chama o DELETE de
hoje (/api/atendimento/modelos/{id} e /api/atendimento/regras/{id}) uma por uma (o `umPorUm` da
peça, composables/useSelecaoLote.ts) — o limite de 1.000, a janela e "a recusada segue marcada"
são da tela (apps/web/tests/atendimento-lote-m563.cjs).

Aqui, o servidor que a tela usa, item por item, exatamente como a exclusão de uma de hoje:
- a que passa sai; a recusada fica no banco e não para as seguintes;
- respostas prontas: a própria equipe apaga as dela; a "para todos" só o admin (403
  `resposta_de_todos_so_admin`); a de outra equipe nem existe para ela (404); quem só lê leva 403
  `atendimento_so_leitura` em todas;
- regras: o `delete` de sempre; a ATIVA que vale para loja no automático só admin apaga (403
  `so_admin`), a desativada passa;
- o Histórico registra cada uma como hoje registra a exclusão de uma (o gatilho das tabelas
  `atendimento_modelos` e `atendimento_regras`, com a pessoa) — nem mais, nem menos.
Só respostas e regras criadas pelo próprio teste (banco de teste), com "TESTE padrão".
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    AtendimentoCanal,
    AtendimentoModelo,
    AtendimentoRegra,
    HistoricoAlteracao,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
)
from app.routers import atendimento as rota
from app.security.cipher import encrypt_json
from app.security.jwt import issue_session_token

URL = "/api/atendimento"
DONO = "dono-m563@davinci-test.com"
PRONTAS = f"{URL}/modelos"
REGRAS = f"{URL}/regras"


@pytest.fixture(autouse=True)
def _fase_de_observacao(monkeypatch):
    """Como em produção: a caixa com a trava (`SO_ADMIN`) e o dono na lista de quem mexe."""
    monkeypatch.setattr(rota, "SO_ADMIN", True)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", DONO)


async def _pessoa(db, make_user, equipes: list[int] | None, **kw) -> User:
    # M-959: a Caixa do Atendimento pelo grupo.
    u = await make_user(**{"permissions": {"atendimento_caixa": {"view": True}}, **kw})
    u.sales_teams = equipes
    await db.commit()
    return u


@pytest.fixture
async def gente(db, make_user):
    return {
        "dono": await make_user(email=DONO, role=UserRole.ADMIN),
        "admin_fora": await make_user(role=UserRole.ADMIN),
        "londres": await _pessoa(db, make_user, [101]),
        "israel": await _pessoa(db, make_user, [102]),
        "sem_equipe": await _pessoa(db, make_user, None),
    }


async def _excluir_marcadas(client, base: str, ids: list[str]) -> tuple[list[str], list[tuple]]:
    """O que a tela faz com as marcadas: o DELETE de hoje de cada uma, em ordem; a recusa de uma
    não para as seguintes. Devolve (as que saíram, [(id, status, code)] das recusadas)."""
    feitos: list[str] = []
    recusados: list[tuple] = []
    for i in ids:
        r = await client.delete(f"{base}/{i}")
        if r.status_code == 204:
            feitos.append(i)
        else:
            recusados.append((i, r.status_code, r.json()["detail"].get("code")))
    return feitos, recusados


async def _titulos(db) -> set[str]:
    q = select(AtendimentoModelo.titulo).execution_options(populate_existing=True)
    return set((await db.execute(q)).scalars().all())


async def _quandos(db) -> list[str]:
    q = select(AtendimentoRegra.quando).execution_options(populate_existing=True)
    return sorted((await db.execute(q)).scalars().all())


# ─────────────────────────────────────────── respostas prontas


async def test_respostas_marcadas_saem_uma_por_uma_como_o_delete_de_hoje(
    client, db, auth_as, gente
):
    """(a) do pedido: o "+ Incluir" cria "TESTE padrão 1" e "2" desativadas (o POST de hoje); as
    duas marcadas saem; a resposta que já existia fica. De novo: as duas recusadas (404)."""
    real = AtendimentoModelo(titulo="Obrigado", texto="Obrigado pela compra!")
    db.add(real)
    await db.commit()
    auth_as(gente["dono"])
    ids = []
    for n in (1, 2):
        r = await client.post(
            PRONTAS, json={"titulo": f"TESTE padrão {n}", "texto": "Nunca usar.", "ativo": False}
        )
        assert (r.status_code, r.json()["ativo"]) == (201, False), r.text
        ids.append(r.json()["id"])
    assert await _titulos(db) == {"Obrigado", "TESTE padrão 1", "TESTE padrão 2"}

    feitos, recusados = await _excluir_marcadas(client, PRONTAS, ids)
    assert (feitos, recusados) == (ids, [])
    assert await _titulos(db) == {"Obrigado"}, "só as marcadas saem"

    # A que já saiu volta recusada (a mesma frase de hoje), sem quebrar nada.
    feitos, recusados = await _excluir_marcadas(client, PRONTAS, ids)
    assert feitos == []
    assert recusados == [(i, 404, "modelo_nao_encontrado") for i in ids]
    assert await _titulos(db) == {"Obrigado"}


async def test_respostas_da_equipe_so_as_dela_e_a_recusada_nao_para_as_outras(
    client, db, auth_as, gente
):
    """Quem é de equipe marca a "para todos" (o servidor recusa, como a lixeira de hoje nem
    aparecia), a de outra equipe (nem existe para ela) e as dela: só as dela saem."""
    todos = AtendimentoModelo(titulo="TESTE padrão para todos", texto="x")
    israel = AtendimentoModelo(titulo="TESTE padrão Israel", texto="x", equipe=102)
    db.add_all([todos, israel])
    await db.commit()
    auth_as(gente["londres"])
    minhas = [
        (await client.post(PRONTAS, json={"titulo": f"TESTE padrão L{n}", "texto": "x"})).json()[
            "id"
        ]
        for n in (1, 2)
    ]
    marcadas = [str(todos.id), minhas[0], str(israel.id), minhas[1]]

    feitos, recusados = await _excluir_marcadas(client, PRONTAS, marcadas)
    assert feitos == minhas, "as dela saem, também a que vem depois de uma recusada"
    assert recusados == [
        (str(todos.id), 403, "resposta_de_todos_so_admin"),
        (str(israel.id), 404, "modelo_nao_encontrado"),
    ]
    assert await _titulos(db) == {"TESTE padrão para todos", "TESTE padrão Israel"}


async def test_respostas_sem_permissao_nenhuma_sai(client, db, auth_as, gente):
    """Quem só lê (não é de equipe; o admin fora da lista de quem mexe): todas recusadas."""
    ms = [AtendimentoModelo(titulo=f"TESTE padrão {n}", texto="x") for n in (1, 2)]
    db.add_all(ms)
    await db.commit()
    ids = [str(m.id) for m in ms]
    for quem in ("sem_equipe", "admin_fora"):
        auth_as(gente[quem])
        feitos, recusados = await _excluir_marcadas(client, PRONTAS, ids)
        assert feitos == [], quem
        assert recusados == [(i, 403, "atendimento_so_leitura") for i in ids], quem
    assert await _titulos(db) == {"TESTE padrão 1", "TESTE padrão 2"}


# ─────────────────────────────────────────── regras do manual


async def test_regras_marcadas_saem_uma_por_uma_como_o_delete_de_hoje(client, db, auth_as, gente):
    """(b) do pedido: as 2 criadas pelo servidor já desativadas ("TESTE padrão — nunca usar");
    as duas marcadas saem; a regra que já existia fica. De novo: recusadas (404)."""
    real = AtendimentoRegra(quando="Pergunta do rastreio", faca="Mande o {rastreio}.", ativa=True)
    db.add(real)
    await db.commit()
    auth_as(gente["dono"])
    ids = []
    for categoria in ("rastreio", "nota_fiscal"):
        r = await client.post(
            REGRAS,
            json={
                "quando": "TESTE padrão — nunca usar",
                "faca": "Nada.",
                "ativa": False,
                "categoria": categoria,
            },
        )
        assert (r.status_code, r.json()["ativa"]) == (201, False), r.text
        ids.append(r.json()["id"])

    feitos, recusados = await _excluir_marcadas(client, REGRAS, ids)
    assert (feitos, recusados) == (ids, [])
    assert await _quandos(db) == ["Pergunta do rastreio"], "só as marcadas saem"

    feitos, recusados = await _excluir_marcadas(client, REGRAS, ids)
    assert feitos == []
    assert recusados == [(i, 404, "regra_nao_encontrada") for i in ids]


async def test_regras_a_ativa_do_automatico_so_admin_e_sem_delete_nada_sai(
    client, db, make_user, auth_as, monkeypatch
):
    """Fora da fase de observação (a permissão fina `atendimento.delete`): quem não é admin marca
    a ATIVA que vale para a loja no automático (recusada, como hoje) e a desativada (sai). Sem o
    `delete`, nenhuma sai."""
    monkeypatch.setattr(rota, "SO_ADMIN", False)
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.SHOPEE,
        name="kfa",
        credentials=encrypt_json({"access_token": "t"}),
    )
    db.add(integ)
    await db.flush()
    db.add(
        AtendimentoCanal(
            integration_id=integ.id, plataforma="shopee", canal="chat", modo="auto", status="ok"
        )
    )
    ativa = AtendimentoRegra(quando="TESTE padrão ativa", faca="x", ativa=True)
    inativa = AtendimentoRegra(quando="TESTE padrão inativa", faca="x", ativa=False)
    db.add_all([ativa, inativa])
    await db.commit()
    marcadas = [str(ativa.id), str(inativa.id)]

    auth_as(await make_user(permissions={"atendimento": {"view": True, "edit": True}}))
    feitos, recusados = await _excluir_marcadas(client, REGRAS, marcadas)
    assert feitos == []
    assert [(i, st) for i, st, _ in recusados] == [(i, 403) for i in marcadas], "sem o delete"

    auth_as(await make_user(permissions={"atendimento": {"view": True, "delete": True}}))
    feitos, recusados = await _excluir_marcadas(client, REGRAS, marcadas)
    assert feitos == [str(inativa.id)]
    assert recusados == [(str(ativa.id), 403, "so_admin")]
    assert await _quandos(db) == ["TESTE padrão ativa"]

    auth_as(await make_user(role=UserRole.ADMIN))
    feitos, _ = await _excluir_marcadas(client, REGRAS, [str(ativa.id)])
    assert feitos == [str(ativa.id)], "o admin apaga"


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _exclusoes(db, tabela: str) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == tabela, HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.parametrize(
    ("base", "tabela", "criar", "campo"),
    [
        (
            PRONTAS,
            "atendimento_modelos",
            lambda n: AtendimentoModelo(titulo=f"TESTE padrão {n}", texto="x", ativo=False),
            "titulo",
        ),
        (
            REGRAS,
            "atendimento_regras",
            lambda n: AtendimentoRegra(quando=f"TESTE padrão {n}", faca="x", ativa=False),
            "quando",
        ),
    ],
)
async def test_historico_registra_cada_uma_como_a_exclusao_de_uma(
    client, db, gente, base, tabela, criar, campo
):
    """(h) do pedido: hoje a exclusão de uma (a lixeira da linha) fica no Histórico — o gatilho da
    tabela, com a pessoa. As marcadas: uma exclusão por item, da pessoa, igual; também a que passa
    depois de uma recusada (a que já tinha saído)."""
    _logar(client, gente["dono"])
    itens = [criar(n) for n in (1, 2, 3)]
    db.add_all(itens)
    await db.commit()
    a, b, c = (str(x.id) for x in itens)

    # Hoje (uma): a lixeira da linha.
    assert (await client.delete(f"{base}/{a}")).status_code == 204
    de_uma = await _exclusoes(db, tabela)
    assert [x.registro_id for x in de_uma] == [a]
    assert de_uma[0].ator_id == gente["dono"].id
    assert de_uma[0].antes[campo] == "TESTE padrão 1"

    # As marcadas (a 1ª já saiu: recusada, sem registro): uma exclusão por item, da pessoa.
    feitos, recusados = await _excluir_marcadas(client, base, [a, b, c])
    assert feitos == [b, c]
    assert [(i, st) for i, st, _ in recusados] == [(a, 404)]
    novas = (await _exclusoes(db, tabela))[1:]
    assert sorted(x.registro_id for x in novas) == sorted([b, c])
    assert {x.ator_id for x in novas} == {gente["dono"].id}
    assert {x.antes[campo] for x in novas} == {"TESTE padrão 2", "TESTE padrão 3"}


async def test_nenhuma_rota_nova_de_lote(client, auth_as, gente):
    """Sem rota nova: só os DELETE de hoje (a tela chama um por um)."""
    auth_as(gente["dono"])
    caminhos = {getattr(r, "path", "") for r in rota.router.routes}
    assert not any("excluir" in p for p in caminhos if "/modelos" in p or "/regras" in p)
    for base in (PRONTAS, REGRAS):
        r = await client.post(f"{base}/excluir-varios", json={"ids": [str(uuid4())]})
        assert r.status_code in (404, 405), base
