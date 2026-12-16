"""M-804 (11/12/2026, pedido do dono): o "% do imposto" do Consórcio, um só para todas as cotas.

"Junte as colunas imposto numa só e coloque um campo em filtro para preencher o valor do imposto.
Ele muda de acordo com o campo." — GET e PUT /api/financeiro/consorcio/imposto. O valor fica na
tabela de configurações que já existe (configuracoes_seguras), sem coluna nova em
financeiro_consorcio e sem migration. Sem valor gravado vale 7 (o Imposto 7% de antes).
A conta continua na tela; o servidor não devolve Imposto nem Crédito líquido por cota.

Nada aqui grava em produção: é o Postgres de teste.
"""

# ruff: noqa: S105  (nada real)

import asyncio
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.config import get_settings
from app.models import (
    ConfiguracaoSegura,
    FinanceiroConsorcio,
    HistoricoAlteracao,
    HistoricoEvento,
    UserRole,
)
from app.routers.financeiro import CHAVE_CONSORCIO_IMPOSTO
from app.routers.financeiro import router as financeiro_router
from app.security.jwt import issue_session_token

BASE = "/api/financeiro/consorcio"
IMPOSTO = f"{BASE}/imposto"


@pytest_asyncio.fixture(autouse=True)
async def _limpar(db):
    async def limpar():
        await db.execute(delete(FinanceiroConsorcio))
        await db.execute(
            delete(ConfiguracaoSegura).where(ConfiguracaoSegura.chave == CHAVE_CONSORCIO_IMPOSTO)
        )
        await db.commit()

    await limpar()
    yield
    await limpar()


async def _guardado(db):
    return (
        await db.execute(
            select(ConfiguracaoSegura)
            .where(ConfiguracaoSegura.chave == CHAVE_CONSORCIO_IMPOSTO)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _logar(client, user) -> None:
    """Login de verdade (cookie): é por ele que o Histórico sabe quem foi."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def test_sem_valor_gravado_o_get_devolve_7_sem_gravar(client, make_user, auth_as, db):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get(IMPOSTO)
    assert r.status_code == 200, r.text
    assert r.json() == {"percentual": 7}
    assert await _guardado(db) is None, "o GET não grava o 7"


async def test_quem_pode_ler_e_gravar(client, make_user, auth_as, db):
    """GET com a checagem do GET /consorcio de hoje (ver); PUT com a do PATCH (editar)."""
    sem = await make_user(role=UserRole.USER, permissions={"faturas": {"view": True}})
    ve = await make_user(role=UserRole.USER, permissions={"financeiro_consorcio": {"view": True}})
    so_exclui = await make_user(
        role=UserRole.USER,
        permissions={"financeiro_consorcio": {"view": True, "delete": True}},
    )
    edita = await make_user(
        role=UserRole.USER,
        permissions={"financeiro_consorcio": {"view": True, "edit": True}},
    )
    admin = await make_user(role=UserRole.ADMIN)

    auth_as(sem)
    assert (await client.get(IMPOSTO)).status_code == 403
    assert (await client.get(BASE)).status_code == 403  # a mesma régua do GET de hoje
    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 403

    auth_as(ve)
    assert (await client.get(IMPOSTO)).json() == {"percentual": 7}
    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 403
    auth_as(so_exclui)  # o PATCH de hoje também recusa quem só exclui
    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 403
    assert await _guardado(db) is None, "403 não grava nada"

    auth_as(edita)
    r = await client.put(IMPOSTO, json={"percentual": 8})
    assert r.status_code == 200, r.text
    assert r.json() == {"percentual": 8}
    auth_as(admin)
    assert (await client.get(IMPOSTO)).json() == {"percentual": 8}
    r = await client.put(IMPOSTO, json={"percentual": 7.5})
    assert (r.status_code, r.json()) == (200, {"percentual": 7.5})
    auth_as(ve)
    assert (await client.get(IMPOSTO)).json() == {"percentual": 7.5}


@pytest.mark.parametrize("valor", [7, 7.5, 0, 100, 0.01, 99.99, 12.3])
async def test_put_aceita_de_0_a_100_com_ate_2_casas(client, make_user, auth_as, db, valor):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.put(IMPOSTO, json={"percentual": valor})
    assert r.status_code == 200, r.text
    assert r.json() == {"percentual": valor}
    assert (await client.get(IMPOSTO)).json() == {"percentual": valor}
    assert Decimal((await _guardado(db)).detalhe["percentual"]) == Decimal(str(valor))


@pytest.mark.parametrize(
    "corpo",
    [
        {"percentual": 101},
        {"percentual": 100.01},
        {"percentual": -1},
        {"percentual": -0.01},
        {"percentual": 7.555},
        {"percentual": 0.001},
        {"percentual": None},
        {"percentual": ""},
        {"percentual": "abc"},
        {"percentual": "7.5"},  # texto, mesmo que pareça número
        {"percentual": "7,5"},
        {"percentual": True},
        {"percentual": [7]},
        {},
    ],
)
async def test_put_recusa_e_nada_muda(client, make_user, auth_as, db, corpo):
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 200
    r = await client.put(IMPOSTO, json=corpo)
    assert r.status_code == 422, (corpo, r.text)
    assert (await client.get(IMPOSTO)).json() == {"percentual": 8}
    assert (await _guardado(db)).detalhe == {"percentual": "8.00"}


async def test_put_menos_zero_grava_zero(client, make_user, auth_as, db):
    """-0 é 0: nada de "-0.00" gravado (e no Histórico)."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.put(IMPOSTO, json={"percentual": -0.0})
    assert (r.status_code, r.json()) == (200, {"percentual": 0})
    assert (await _guardado(db)).detalhe == {"percentual": "0.00"}


async def test_dois_primeiros_puts_juntos_sem_erro_500(client, make_user, auth_as, db, monkeypatch):
    """O outro PUT criou a linha entre a leitura e a gravação deste: grava por cima, sem 500."""
    from sqlalchemy.ext.asyncio import AsyncSession

    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 200
    original = AsyncSession.get
    vezes = []

    async def get_sem_ver_a_linha(self, entidade, chave, *a, **k):
        if entidade is ConfiguracaoSegura and not vezes:
            vezes.append(1)
            return None  # como se a linha ainda não existisse quando este PUT leu
        return await original(self, entidade, chave, *a, **k)

    monkeypatch.setattr(AsyncSession, "get", get_sem_ver_a_linha)
    r = await client.put(IMPOSTO, json={"percentual": 7.5})
    assert (r.status_code, r.json()) == (200, {"percentual": 7.5}), r.text
    assert vezes == [1], "passou pelo caminho da linha repetida"
    monkeypatch.setattr(AsyncSession, "get", original)
    assert (await _guardado(db)).detalhe == {"percentual": "7.50"}
    assert (await client.get(IMPOSTO)).json() == {"percentual": 7.5}


async def test_imposto_nao_cai_na_rota_com_id(client, make_user, auth_as):
    """As rotas do % vêm antes de todas as /consorcio/{row_id}; o GET responde o %, não um 404/422
    de cota."""
    rotas = financeiro_router.routes
    caminhos = [r.path for r in rotas]
    com_id = [i for i, c in enumerate(caminhos) if c.startswith(f"{BASE}/{{")]
    assert len(com_id) >= 2  # PATCH e DELETE /consorcio/{row_id}
    assert caminhos.index(IMPOSTO) < min(com_id)
    assert {m for r in rotas if r.path == IMPOSTO for m in r.methods} == {"GET", "PUT"}
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.get(IMPOSTO)).json() == {"percentual": 7}


async def test_troca_entra_no_historico_como_consorcio(client, make_user, db):
    """Tela "Financeiro › Contas › Consórcio", antes e depois, quem e quando — pela rota e pela página nova da aba."""
    eu = await make_user(role=UserRole.ADMIN, email="quem-trocou@davinci-test.com")
    eu_id = eu.id
    _logar(client, eu)
    pagina = {"referer": "https://app.hadken.com/financeiro/contas/consorcio"}
    assert (await client.put(IMPOSTO, json={"percentual": 8}, headers=pagina)).status_code == 200
    assert (await client.put(IMPOSTO, json={"percentual": 7.5})).status_code == 200

    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "configuracoes_seguras")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    criou, trocou = (await db.execute(q)).scalars().all()
    assert criou.operacao == "I" and criou.depois["detalhe"] == {"percentual": "8.00"}
    assert trocou.operacao == "U"
    assert trocou.antes["detalhe"] == {"percentual": "8.00"}
    assert trocou.depois["detalhe"] == {"percentual": "7.50"}
    assert str(trocou.ator_id) == str(eu_id) and trocou.criado_em is not None

    # O evento é gravado logo depois da resposta: espera um pouco.
    for _ in range(100):
        eventos = (
            (
                await db.execute(
                    select(HistoricoEvento)
                    .where(HistoricoEvento.rota == IMPOSTO)
                    .order_by(HistoricoEvento.id)
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        if len(eventos) == 2:
            break
        await asyncio.sleep(0.05)
    assert [(e.tela, e.pagina, e.metodo) for e in eventos] == [
        ("Financeiro › Contas › Consórcio", "/financeiro/contas/consorcio", "PUT"),
        ("Financeiro › Contas › Consórcio", None, "PUT"),
    ]
    assert all(str(e.ator_id) == str(eu_id) for e in eventos)


async def test_cotas_e_imposto1_manual_iguais_a_hoje(client, make_user, auth_as, db):
    """Trocar o % não mexe em nenhuma cota; o GET e o PATCH de hoje continuam com o
    imposto1_manual (só a tela nova deixa de usá-lo)."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(BASE, json={"emp": "KIA", "grupo": 1524, "cota": 4926})
    row_id = r.json()["id"]
    r = await client.patch(
        f"{BASE}/{row_id}",
        json={"credito": 114180, "lance": 63982.59, "imposto1_manual": 1141.80},
    )
    assert r.status_code == 200, r.text
    antes = (await client.get(BASE)).json()

    assert (await client.put(IMPOSTO, json={"percentual": 8})).status_code == 200
    assert (await client.get(BASE)).json() == antes, "nenhuma cota muda"
    [linha] = antes
    assert Decimal(linha["imposto1_manual"]) == Decimal("1141.80")
    assert "imposto" not in linha and "credito_liquido" not in linha

    r = await client.patch(f"{BASE}/{row_id}", json={"imposto1_manual": 0})
    assert Decimal(r.json()["imposto1_manual"]) == 0
    r = await client.patch(f"{BASE}/{row_id}", json={"imposto1_manual": None})
    assert r.json()["imposto1_manual"] is None
    assert (await client.get(IMPOSTO)).json() == {"percentual": 8}
