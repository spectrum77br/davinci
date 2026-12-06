"""M-543 (06/12/2026): Lançar contas, Retornar reserva e Lançar reserva no quadro de transições.

- a migration 0585: uma ponta só, depois da 0581; sobe igual ao model (as três BOOLEAN NOT NULL
  DEFAULT false, as linhas que já existem ficam com as três vazias e o resto intacto) e desce (só
  as três saem);
- os nomes no Histórico;
- a carga (scripts/pedido_transicoes_reserva_carga_m543.py): a simulação não grava, lista linha a
  linha, conta (3 Lançar reserva, 13 Retornar reserva, 22 vazias) e mostra as linhas "sem saída"
  com as trocas dos últimos 45 dias (ou "desde DD/MM/AAAA", com aviso, enquanto o histórico de
  situação não cobre os 45 dias); roda antes da 0585; o --gravar marca certo os casos (a)–(e)
  do pedido, guarda a cópia, carimba o marco da carga (M-540) DEPOIS do commit, vai ao Histórico
  e para com a cópia já existente; o --desfazer simula, volta e deixa como está o que alguém
  mexeu depois.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import nomes as hnomes
from app.models import Base, HistoricoEvento, SituacaoBling, UserRole
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.security.jwt import issue_session_token
from scripts import pedido_transicoes_reserva_carga_m543 as carga
from tests.conftest import TEST_SCHEMA

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0585_pedido_transicoes_reserva.py"
NOVAS = ("lancar_contas", "retornar_reserva", "lancar_reserva")
TODAS = ("estornar_contas", *NOVAS[:1], "estornar_estoque", "lancar_estoque", *NOVAS[1:])


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0585", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest_asyncio.fixture
async def quadro(db: AsyncSession):
    """As 13 situações e as 38 transições da carga da M-172 (as três novas vazias)."""
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()


async def _caixinhas(db: AsyncSession) -> dict[tuple[int, int], tuple[bool, bool, bool]]:
    await db.commit()
    rows = await db.execute(
        select(
            PedidoTransicao.origem_situacao_id,
            PedidoTransicao.destino_situacao_id,
            PedidoTransicao.lancar_contas,
            PedidoTransicao.retornar_reserva,
            PedidoTransicao.lancar_reserva,
        )
    )
    out = {(int(r[0]), int(r[1])): (r[2], r[3], r[4]) for r in rows.all()}
    await db.commit()  # a simulação da carga abre a transação só de leitura
    return out


async def _tem_copia(db: AsyncSession) -> bool:
    await db.commit()
    tem = await db.scalar(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": carga.tabela(carga.COPIA)}
    )
    await db.commit()
    return bool(tem)


async def _apagar_copia(db: AsyncSession) -> None:
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{carga.COPIA}'))
    await db.commit()


async def _eventos(db: AsyncSession, acao: str) -> list[str]:
    await db.commit()
    rotas = list(
        (
            await db.execute(
                select(HistoricoEvento.rota)
                .where(HistoricoEvento.acao == acao)
                .order_by(HistoricoEvento.rota)
            )
        ).scalars()
    )
    await db.commit()
    return rotas


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


# ================================================================ a migration 0585


def test_0585_e_a_ponta_unica_depois_da_0581_e_as_constantes_batem():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0585_pedido_transicoes_reserva",
        "0581_origem_fiscal",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    # As cópias fixas (migration e carga) são as colunas do model, na ordem da tela.
    assert mod.COLUNAS == carga.COLUNAS == NOVAS
    colunas = PedidoTransicao.__table__.columns
    for c in NOVAS:
        assert colunas[c].nullable is False
        assert str(colunas[c].server_default.arg) == "false"
    assert carga.EM_ABERTO == next(k for k, v in SITUACOES_DA_CARGA.items() if v == "Em aberto")
    assert carga.ONDE_A_RESERVA_VIVE == tuple(
        next(k for k, v in SITUACOES_DA_CARGA.items() if v == nome)
        for nome in ("Em aberto", "Em digitação", "Verificar Cancelamento")
    )


async def _colunas(db: AsyncSession, schema: str) -> list[tuple]:
    rows = await db.execute(
        text(
            "SELECT column_name, udt_name, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'pedido_transicoes' ORDER BY column_name"
        ),
        {"s": schema},
    )
    return [tuple(r) for r in rows.all()]


async def test_0585_sobe_igual_ao_model_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0585"

    async def passo(nome: str) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    t = f'"{rascunho}".pedido_transicoes'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {t} (LIKE "{modelo}".pedido_transicoes INCLUDING ALL)'))
    await db.execute(
        text(
            f"ALTER TABLE {t} DROP COLUMN lancar_contas, DROP COLUMN retornar_reserva,"
            " DROP COLUMN lancar_reserva"
        )
    )
    # O quadro de antes: Em aberto → Atendido (LE, Inativa) e Atendido → Em aberto (EE).
    await db.execute(
        text(
            f"INSERT INTO {t} (origem_situacao_id, destino_situacao_id, estornar_estoque,"
            " lancar_estoque, ativa) VALUES (6, 9, false, true, false), (9, 6, true, false, true)"
        )
    )
    await db.commit()
    antes = await _colunas(db, rascunho)
    do_model = await _colunas(db, modelo)
    mod.SCHEMA = rascunho
    ler = (
        f"SELECT origem_situacao_id, destino_situacao_id, estornar_estoque, lancar_estoque, ativa"
        f" FROM {t} ORDER BY 1"
    )
    dados = [tuple(r) for r in (await db.execute(text(ler))).all()]
    try:
        await passo("upgrade")
        assert await _colunas(db, rascunho) == do_model != antes
        # As linhas que já existem: as três vazias, o resto intacto.
        assert [tuple(r) for r in (await db.execute(text(ler))).all()] == dados
        novas = (await db.execute(text(f"SELECT {', '.join(NOVAS)} FROM {t}"))).all()
        assert [tuple(r) for r in novas] == [(False, False, False)] * 2
        # Linha nova sem as três: vazias.
        await db.execute(
            text(f"INSERT INTO {t} (origem_situacao_id, destino_situacao_id) VALUES (6, 21)")
        )
        await db.commit()
        assert (await db.scalar(text(f"SELECT count(*) FROM {t} WHERE {' OR '.join(NOVAS)}"))) == 0
        # Desce: só as três saem.
        await db.execute(text(f"UPDATE {t} SET retornar_reserva = true"))
        await db.commit()
        await passo("downgrade")
        assert await _colunas(db, rascunho) == antes
        assert (await db.scalar(text(f"SELECT count(*) FROM {t}"))) == 3
        # E sobe de novo.
        await passo("upgrade")
        assert await _colunas(db, rascunho) == do_model
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


def test_nomes_das_tres_no_historico():
    assert [hnomes.nome_campo(c, "pedido_transicoes") for c in TODAS] == [
        "Estornar contas",
        "Lançar contas",
        "Estornar estoque",
        "Lançar estoque",
        "Retornar reserva",
        "Lançar reserva",
    ]


# ================================================================ a carga


def test_regra_e_a_da_coluna_reserva_da_m541():
    # (destino, Estornar estoque, Lançar estoque) → texto da coluna Reserva → caixinhas.
    assert carga.reserva_de(6, False, False) == carga.reserva_de(6, True, True) == "Ativa"
    assert carga.reserva_de(83955, True, False) == carga.reserva_de(9, False, True) == "Desativar"
    assert carga.reserva_de(21, False, False) == "Fica como está"
    assert carga.caixinhas_de("Ativa") == {
        "lancar_contas": False,
        "retornar_reserva": False,
        "lancar_reserva": True,
    }
    assert carga.caixinhas_de("Desativar") == {
        "lancar_contas": False,
        "retornar_reserva": True,
        "lancar_reserva": False,
    }
    assert carga.caixinhas_de("Fica como está") == dict.fromkeys(NOVAS, False)


async def _trocas(db: AsyncSession) -> None:
    """Em digitação → Entregue: 4 nos últimos 45 dias e 1 mais antiga; e outra troca qualquer."""
    agora = datetime.now(UTC)
    for dias, de, para in (
        (1, 21, 83953),
        (10, 21, 83953),
        (30, 21, 83953),
        (44, 21, 83953),
        (50, 21, 83953),
        (2, 6, 21),
    ):
        db.add(
            PedidoSituacaoHistorico(
                bling_id=1,
                numero="1",
                de_id=de,
                para_id=para,
                quando=agora - timedelta(days=dias),
                usuario_nome="Fora do DaVinci",
                origem="fora",
            )
        )
    await db.commit()


def _linha(saida: str, par: str, status: str, reserva: str, lc: str, rr: str, lr: str, muda: str):
    padrao = (
        rf"\n  {re.escape(par)}\s+{status}\s+{re.escape(reserva)}\s+{lc}\s+{rr}\s+{lr}\s+{muda}"
    )
    assert re.search(padrao, saida), (par, saida)


async def test_simulacao_nao_grava_lista_conta_e_mostra_as_sem_saida(db, quadro, capsys):
    await _trocas(db)
    antes = await _caixinhas(db)
    assert await carga.rodar(db) == 16
    saida = capsys.readouterr().out
    assert "SIMULAÇÃO (nada é gravado)" in saida
    assert "Quadro: 38 transições (36 Ativas, 2 Inativas)." in saida
    # Linha a linha: origem → destino, Status, Reserva da tela, as três que vai gravar, se muda.
    _linha(saida, "Atendido → Em aberto", "Ativa", "Ativa", "não", "não", "SIM", "sim")  # (a)
    _linha(
        saida,
        "Em aberto → Aguardando Cancelamento",
        "Ativa",
        "Desativar",
        "não",
        "SIM",
        "não",
        "sim",
    )  # (b)
    _linha(saida, "Em aberto → Em digitação", "Ativa", "Fica como está", "não", "não", "não", "não")
    _linha(saida, "Em aberto → Atendido", "Inativa", "Desativar", "não", "SIM", "não", "sim")  # (d)
    _linha(saida, "Em andamento → Em digitação", "Inativa", "Desativar", "não", "SIM", "não", "sim")
    # A ordem é a da tela (A–Z pela origem e depois pelo destino).
    assert saida.index("Aguardando Cancelamento → Atendido") < saida.index(
        "Verificar Cancelamento → Cancelado"
    )
    assert 'Lançar reserva marcada (Reserva "Ativa"): 3 — todas com destino Em aberto' in saida
    assert 'Retornar reserva marcada (Reserva "Desativar"): 13' in saida
    assert 'As duas vazias (Reserva "Fica como está"): 22' in saida
    assert "Lançar contas: vazia em todas (38)" in saida
    assert "Mudam: 16 linhas; já estão assim: 22." in saida
    # Sem saída: só Em digitação → Entregue (de Entregue só saem linhas sem Retornar reserva),
    # com as 4 trocas dos últimos 45 dias (a de 50 dias fica de fora).
    sem_saida = saida[saida.index("SEM SAÍDA") :]
    assert "  Em digitação → Entregue (Ativa): 4 trocas nos últimos 45 dias" in sem_saida
    assert "Total: 1 linhas, 4 trocas nos últimos 45 dias." in sem_saida
    assert "ATENÇÃO" not in sem_saida  # o histórico (falso) cobre os 45 dias
    assert "Para gravar: --gravar (depois da migration 0585)." in saida
    # Nada gravado.
    assert await _caixinhas(db) == antes
    assert not await _tem_copia(db)
    assert await _eventos(db, carga.ACAO) == []


def test_periodo_diz_desde_quando_conta_se_o_historico_nao_cobre_os_45_dias():
    """O histórico de situação começou em 30/11/2026 02:10 UTC (produção): uma semana depois, a
    contagem NÃO pode dizer "nos últimos 45 dias"."""
    agora = datetime(2026, 12, 6, 21, 0, tzinfo=UTC)
    p = carga.periodo_de(datetime(2026, 11, 30, 2, 10, tzinfo=UTC), agora)
    assert p.rotulo == "desde 29/11/2026"  # 23:10 em Brasília
    assert p.aviso == (
        "O histórico de situação só tem trocas desde 29/11/2026 23:10 (horário de Brasília),"
        " cerca de 7 dias: as contagens abaixo cobrem só esse período, não os 45 dias."
    )
    # Cobre os 45 dias: o texto de sempre, sem aviso.
    p = carga.periodo_de(agora - timedelta(days=45), agora)
    assert (p.rotulo, p.aviso) == ("nos últimos 45 dias", None)
    # Vazio: avisa que o 0 é falta de dado.
    p = carga.periodo_de(None, agora)
    assert p.rotulo == "nos últimos 45 dias" and "ainda não tem nenhuma troca" in p.aviso


async def test_simulacao_com_historico_curto_avisa_o_periodo_real(db, quadro, capsys):
    agora = datetime.now(UTC)
    inicio = agora - timedelta(days=6, hours=19)
    for quando in (inicio, agora - timedelta(days=1)):
        db.add(
            PedidoSituacaoHistorico(
                bling_id=1,
                numero="1",
                de_id=21,
                para_id=83953,
                quando=quando,
                usuario_nome="Fora do DaVinci",
                origem="fora",
            )
        )
    await db.commit()
    await carga.rodar(db)
    sem_saida = capsys.readouterr().out.split("SEM SAÍDA", 1)[1]
    desde = f"desde {inicio.astimezone(carga.BRASILIA):%d/%m/%Y}"
    assert "ATENÇÃO: O histórico de situação só tem trocas " + desde in sem_saida
    assert "cerca de 7 dias: as contagens abaixo cobrem só esse período, não os 45 dias." in (
        sem_saida
    )
    assert f"  Em digitação → Entregue (Ativa): 2 trocas {desde}\n" in sem_saida
    assert f"Total: 1 linhas, 2 trocas {desde}." in sem_saida
    assert "nos últimos 45 dias" not in sem_saida


async def test_simulacao_roda_antes_da_0585(db, quadro, monkeypatch, capsys):
    """Na produção, a simulação roda antes da migration: sem as colunas, lê tudo vazio; o
    --gravar recusa."""
    rascunho = f"{TEST_SCHEMA}_m543a"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for nome in ("situacao_bling", "pedido_transicoes", "pedido_situacao_historico"):
        await db.execute(
            text(f'CREATE TABLE "{rascunho}".{nome} (LIKE "{TEST_SCHEMA}".{nome} INCLUDING ALL)')
        )
        await db.execute(
            text(f'INSERT INTO "{rascunho}".{nome} SELECT * FROM "{TEST_SCHEMA}".{nome}')
        )
    await db.execute(
        text(
            f'ALTER TABLE "{rascunho}".pedido_transicoes DROP COLUMN lancar_contas,'
            " DROP COLUMN retornar_reserva, DROP COLUMN lancar_reserva"
        )
    )
    await db.commit()
    monkeypatch.setattr(carga, "schema", lambda: rascunho)
    try:
        assert await carga.rodar(db) == 16
        saida = capsys.readouterr().out
        assert "As caixinhas novas ainda não existem (migration 0585): lidas como vazias." in saida
        assert "Mudam: 16 linhas; já estão assim: 22." in saida
        assert "Em digitação → Entregue (Ativa): 0 trocas nos últimos 45 dias" in saida
        # Histórico de situação vazio: avisa que o 0 é falta de dado.
        assert "ATENÇÃO: O histórico de situação ainda não tem nenhuma troca" in saida
        with pytest.raises(SystemExit, match="rode antes a migration 0585"):
            await carga.rodar(db, gravar=True)
        assert not await _tem_copia(db)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def _marcos(db: AsyncSession):
    await db.commit()
    r = (
        await db.execute(
            text(
                "SELECT min(iniciado_em), min(gravado_em), max(gravado_em),"
                " count(*) FILTER (WHERE gravado_em IS NULL)"
                f' FROM "{TEST_SCHEMA}".{carga.COPIA}'
            )
        )
    ).one()
    await db.commit()
    return tuple(r)


async def test_gravar_marca_os_casos_do_pedido_e_desfazer_volta(
    client, db, quadro, make_user, capsys, monkeypatch
):
    admin = await make_user(role=UserRole.ADMIN)
    _logar(client, admin)  # antes da carga (o commit dela expira o objeto)
    antes = await _caixinhas(db)
    # A hora do banco no MEIO da transação da carga (depois de ler e travar o quadro, antes de
    # gravar): uma troca gravada aí lê o quadro de ANTES do commit.
    meio: dict = {}
    original = carga.mostrar_sem_saida

    async def espiando(session, linhas):
        meio["t"] = await session.scalar(text("SELECT clock_timestamp()"))
        return await original(session, linhas)

    monkeypatch.setattr(carga, "mostrar_sem_saida", espiando)
    try:
        # GRAVA.
        assert await carga.rodar(db, gravar=True) == 16
        saida = capsys.readouterr().out
        assert (
            "Gravadas: 16 linhas (3 com Lançar reserva, 13 com Retornar reserva, 0 esvaziadas)."
            in saida
        )
        # O MARCO (M-540): o mesmo em todas as linhas da cópia e DEPOIS do commit — depois de
        # qualquer hora do meio da transação (o now() da carga ficaria antes: marco cedo demais).
        iniciado, marco, marco_max, sem_marco = await _marcos(db)
        assert sem_marco == 0 and marco == marco_max
        assert iniciado < meio["t"] < marco
        assert (
            f"Marco da carga (M-540, gravado_em da cópia; --carga-m543-em): {carga._iso(marco)}."
            in saida
        )
        cx = await _caixinhas(db)
        # (lancar_contas, retornar_reserva, lancar_reserva)
        assert cx[(9, 6)] == (False, False, True)  # (a) Atendido → Em aberto
        assert cx[(6, 83955)] == (False, True, False)  # (b) Em aberto → Aguardando Cancelamento
        assert cx[(6, 21)] == (False, False, False)  # (c) Em aberto → Em digitação
        assert cx[(6, 9)] == (False, True, False)  # (d) Em aberto → Atendido (Inativa)
        assert not any(v[0] for v in cx.values())  # (e) Lançar contas vazia em todas
        assert sorted(k for k, v in cx.items() if v[2]) == [(9, 6), (21, 6), (83955, 6)]
        assert sum(v[1] for v in cx.values()) == 13
        assert not any(v[1] and v[2] for v in cx.values())
        # As outras caixinhas e o Status não mudaram.
        linhas = {
            (int(t.origem_situacao_id), int(t.destino_situacao_id)): (
                t.estornar_contas,
                t.estornar_estoque,
                t.lancar_estoque,
                t.ativa,
            )
            for t in (await db.execute(select(PedidoTransicao))).scalars()
        }
        assert linhas == {(o, d): (ec, ee, le, at) for o, d, ec, ee, le, at in TRANSICOES_INICIAIS}
        # A cópia: o id e as três de antes de TODAS as linhas.
        copia = (
            await db.execute(
                text(
                    "SELECT count(*), count(*) FILTER (WHERE lancar_contas OR retornar_reserva"
                    " OR lancar_reserva), count(*) FILTER (WHERE gravado_retornar_reserva)"
                    f' FROM "{TEST_SCHEMA}".{carga.COPIA}'
                )
            )
        ).one()
        assert tuple(copia) == (38, 0, 13)
        # Histórico: um evento do sistema por linha que mudou, com o motivo da carga.
        assert len(await _eventos(db, carga.ACAO)) == 16
        # Carga uma vez só: a cópia existe, para e avisa (o marco não muda).
        with pytest.raises(SystemExit, match="já existe") as erro:
            await carga.rodar(db, gravar=True)
        assert "carimbado" not in str(erro.value)
        assert (await _marcos(db))[1] == marco
        await carga.rodar(db)
        saida = capsys.readouterr().out
        assert "A carga JÁ foi gravada" in saida and "Mudam: 0 linhas" in saida
        assert f"Marco da carga (M-540): {carga._iso(marco)}." in saida
        # Se o carimbo do marco tivesse falhado (cópia sem marco), o --gravar de novo não grava
        # nada e só carimba (mais tarde = o lado seguro).
        await db.execute(text(f'UPDATE "{TEST_SCHEMA}".{carga.COPIA} SET gravado_em = NULL'))
        await db.commit()
        await carga.rodar(db)
        assert "Sem marco ainda (o --gravar carimba)." in capsys.readouterr().out
        with pytest.raises(SystemExit, match="faltava e foi carimbado agora"):
            await carga.rodar(db, gravar=True)
        _, novo, novo_max, sem_marco = await _marcos(db)
        assert sem_marco == 0 and novo == novo_max and novo > marco
        assert await _caixinhas(db) == cx

        # Depois da carga, alguém marca Retornar reserva em Em digitação → Entregue (o dono decidiu)
        # e tira e põe de volta o Lançar reserva de Atendido → Em aberto (ida e volta).
        url = "/api/pedido-transicoes"
        ids = {
            (int(t.origem_situacao_id), int(t.destino_situacao_id)): str(t.id)
            for t in (await db.execute(select(PedidoTransicao))).scalars()
        }
        r = await client.put(
            f"{url}/{ids[(21, 83953)]}",
            json={"origem_id": 21, "destino_id": 83953, "retornar_reserva": True},
        )
        assert r.status_code == 200, r.text
        for marcado in (False, True):
            r = await client.put(
                f"{url}/{ids[(9, 6)]}",
                json={
                    "origem_id": 9,
                    "destino_id": 6,
                    "estornar_estoque": True,
                    "lancar_reserva": marcado,
                },
            )
            assert r.status_code == 200, r.text

        # DESFAZER, simulado: mostra e não muda nada.
        depois = await _caixinhas(db)
        assert await carga.desfazer(db) == 15
        saida = capsys.readouterr().out
        assert "SIMULAÇÃO DO DESFAZER (nada é gravado)" in saida
        assert "Voltariam: 15 linhas." in saida
        assert (
            "Mexidas depois da carga (ficam como estão): Atendido → Em aberto;"
            " Em digitação → Entregue." in saida
        )
        assert await _caixinhas(db) == depois

        # DESFAZER de verdade.
        assert await carga.desfazer(db, gravar=True) == 15
        saida = capsys.readouterr().out
        assert "15 linhas voltaram ao que eram antes da carga." in saida
        cx = await _caixinhas(db)
        assert cx[(21, 83953)] == (False, True, False)  # a escolha de quem mexeu fica
        assert cx[(9, 6)] == (False, False, True)
        assert {k: v for k, v in cx.items() if k not in {(21, 83953), (9, 6)}} == {
            k: v for k, v in antes.items() if k not in {(21, 83953), (9, 6)}
        }
        assert len(await _eventos(db, carga.ACAO_DESFAZER)) == 15
        # De novo: nada a voltar.
        assert await carga.desfazer(db, gravar=True) == 0
        # E a carga não grava de novo (a cópia continua lá).
        with pytest.raises(SystemExit, match="já existe"):
            await carga.rodar(db, gravar=True)
    finally:
        await _apagar_copia(db)


async def test_desfazer_sem_copia_para(db, quadro):
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db)
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db, gravar=True)
