"""M-833 (parte G de 8 de "Devolução vai para Pedidos"): o "Tipo do reembolso" vira "Situação".

O que este arquivo prova (o resto da rota está em test_reembolsos_m748_m751.py):
- a migration 0634 (carregada do arquivo, num schema rascunho com as tabelas iguais às de verdade):
  cria `situacao_id` vazia; o nome do tipo vai para o começo da Observação ("<tipo>" ou
  "<tipo> · <texto>"); a que já começa pelo tipo e a sem tipo ficam iguais; a lixeira também;
  rodar de novo não repete; linhas e soma do Valor iguais antes e depois (o log mostra); a cópia
  guarda a Observação de antes; o downgrade devolve e recusa se já houver Situação gravada;
- as funções puras: nome_da_situacao, situacao_do_reembolso, observacao_com_tipo,
  observacao_da_conta.
"""

from __future__ import annotations

import importlib.util
import inspect
import re
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import leitura, nomes
from app.models.base import Base
from app.services import reembolsos as regras

_RAIZ = Path(__file__).resolve().parents[1]
_MIGRATION = _RAIZ / "alembic" / "versions" / "0634_reembolsos_situacao.py"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0634_m833", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ============================================================== a migration 0634


def test_0634_na_corrente_e_so_acrescenta():
    mod = _carregar()
    assert mod.revision == "0634_reembolsos_situacao"
    assert mod.down_revision == "0633_pedido_servicos"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    scripts = ScriptDirectory.from_config(cfg)
    pontas = scripts.get_heads()
    # Uma ponta só, e a 0634 na corrente dela (as migrations seguintes vêm por cima).
    assert len(pontas) == 1, pontas
    assert "0634_reembolsos_situacao" in {
        r.revision for r in scripts.walk_revisions("base", pontas[0])
    }
    # A subida não apaga nada: sem DELETE, DROP ou TRUNCATE; e não mexe no tipo_id.
    subida = inspect.getsource(mod.upgrade) + inspect.getsource(mod.acertar)
    assert not re.search(r"\b(DELETE|DROP|TRUNCATE)\b", subida, re.IGNORECASE)
    assert not re.search(r"SET\s+tipo_id", subida, re.IGNORECASE)
    assert "situacao_id =" not in subida
    assert mod.COPIA == "reembolsos_bkp_1412"


TIPOS = ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata")
# (pedido, tipo, valor, Observação de antes, na lixeira?, Observação esperada depois)
LINHAS = [
    # Os dois exemplos reais do pedido.
    ("2000020043185482", "Logística", "-42.90", None, False, "Logística"),
    (
        "2612066F5846CQ",
        "Cliente",
        "30.00",
        "fone chegou com defeito",
        False,
        "Cliente · fone chegou com defeito",
    ),
    # Já começa pelo tipo (como está escrito): fica como está.
    ("P3", "Manutenção", "-50.00", "Manutenção antiga", False, "Manutenção antiga"),
    ("P4", "Manutenção", "-80.00", "Manutenção", False, "Manutenção"),
    # Com outra maiúscula não "começa pelo tipo": ganha o nome (nada se perde).
    (
        "P5",
        "Cliente",
        "-10.00",
        "cliente devolvendo não reembolsar",
        False,
        "Cliente · cliente devolvendo não reembolsar",
    ),
    # Sem tipo: só "—", Observação igual.
    ("P6", None, "-41.00", "frete", False, "frete"),
    ("P7", None, None, None, False, None),
    # Na lixeira também; Observação só de espaço conta como vazia; espaço nas pontas sai.
    ("P8", "Sucata", "-1180.00", "   ", True, "Sucata"),
    ("P9", "Extraviado", "1281.35", "  com espaço  ", False, "Extraviado · com espaço"),
    # Tab e quebra de linha nas pontas também saem (como o .strip() do Python).
    ("P10", "Cliente", "-1.00", "\tpix\n", False, "Cliente · pix"),
]


async def _tabelas_iguais(db: AsyncSession, modelo: str, rascunho: str) -> None:
    """As duas tabelas do acerto, iguais às de verdade (sem a coluna nova, que a 0634 cria)."""
    for tabela in ("reembolso_tipos", "reembolsos"):
        await db.execute(
            text(
                f'CREATE TABLE "{rascunho}".{tabela} '
                f'(LIKE "{modelo}".{tabela} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)'
            )
        )
    await db.execute(text(f'ALTER TABLE "{rascunho}".reembolsos DROP COLUMN situacao_id'))


async def _foto(db: AsyncSession, rascunho: str) -> dict[str, tuple]:
    linhas = await db.execute(
        text(
            f"SELECT pedido, observacoes, valor, excluido_em IS NOT NULL, tipo_id IS NOT NULL "  # noqa: S608
            f'FROM "{rascunho}".reembolsos'
        )
    )
    return {p: (o, v, lixo, tem_tipo) for p, o, v, lixo, tem_tipo in linhas}


async def test_0634_acerta_as_linhas_antigas_uma_vez_e_desce(db: AsyncSession, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0634"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await _tabelas_iguais(db, modelo, rascunho)
    ids = {}
    for nome in TIPOS:
        ids[nome] = (
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".reembolso_tipos (id, nome) '  # noqa: S608
                    "VALUES (gen_random_uuid(), :n) RETURNING id"
                ),
                {"n": nome},
            )
        ).scalar_one()
    for pedido, tipo, valor, obs, lixo, _ in LINHAS:
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".reembolsos '  # noqa: S608
                "(id, pedido, tipo_id, valor, observacoes, origem, excluido_em) VALUES "
                "(gen_random_uuid(), :p, :t, CAST(:v AS numeric), :o, 'migrado', "
                "CASE WHEN :lixo THEN now() END)"
            ),
            {"p": pedido, "t": ids.get(tipo), "v": valor, "o": obs, "lixo": lixo},
        )
    await db.commit()
    antes = await _foto(db, rascunho)

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    def _acertar_de_novo(conn) -> int:
        return mod.acertar(conn)

    mod.SCHEMA = rascunho
    tabela = f'"{rascunho}".reembolsos'
    try:
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        depois = await _foto(db, rascunho)
        for pedido, _tipo, _valor, _obs, _lixo, esperada in LINHAS:
            assert depois[pedido][0] == esperada, pedido
            # Valor, lixeira e tipo_id iguais.
            assert depois[pedido][1:] == antes[pedido][1:], pedido
        # A coluna nova: todas "—".
        vazias = await db.execute(text(f"SELECT count(*) FROM {tabela} WHERE situacao_id IS NULL"))  # noqa: S608
        assert vazias.scalar_one() == len(LINHAS)
        # A cópia: as 6 que mudaram, com a Observação de antes, o tipo e o Valor.
        copia = {
            p: (o, t, v)
            for p, o, t, v in await db.execute(
                text(
                    f"SELECT r.pedido, c.observacoes_antes, c.tipo, c.valor "  # noqa: S608
                    f'FROM "{rascunho}".reembolsos_bkp_1412 c JOIN {tabela} r ON r.id = c.id'
                )
            )
        }
        assert copia == {
            "2000020043185482": (None, "Logística", Decimal("-42.90")),
            "2612066F5846CQ": ("fone chegou com defeito", "Cliente", Decimal("30.00")),
            "P5": ("cliente devolvendo não reembolsar", "Cliente", Decimal("-10.00")),
            "P8": ("   ", "Sucata", Decimal("-1180.00")),
            "P9": ("  com espaço  ", "Extraviado", Decimal("1281.35")),
            "P10": ("\tpix\n", "Cliente", Decimal("-1.00")),
        }
        # O log: linhas e soma iguais antes e depois.
        log = capsys.readouterr().out
        assert "[0634 reembolsos] ANTES: 10 linhas (lixeira 1), soma do Valor -93.55" in log
        assert "com tipo 8, sem tipo 2" in log
        assert "DEPOIS: 10 linhas (lixeira 1), soma do Valor -93.55" in log
        assert "Observação com o tipo no começo agora: 6" in log
        # Rodar de novo não repete o nome.
        assert await (await db.connection()).run_sync(_acertar_de_novo) == 0
        await db.commit()
        assert await _foto(db, rascunho) == depois

        # Com Situação gravada, o downgrade recusa (apagaria dado) e nada muda.
        await db.execute(text(f"UPDATE {tabela} SET situacao_id = 84677 WHERE pedido = 'P4'"))  # noqa: S608
        await db.commit()
        with pytest.raises(RuntimeError, match="apagaria dado"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
        assert await _foto(db, rascunho) == depois
        await db.execute(text(f"UPDATE {tabela} SET situacao_id = NULL"))  # noqa: S608
        await db.commit()
        # Sem Situação, desce: a Observação de antes volta e a cópia e a coluna saem.
        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _foto(db, rascunho) == antes
        copia_existe = await db.execute(
            text("SELECT to_regclass(:t)"), {"t": f'"{rascunho}".reembolsos_bkp_1412'}
        )
        assert copia_existe.scalar_one() is None
        coluna = await db.execute(
            text(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s "
                "AND table_name = 'reembolsos' AND column_name = 'situacao_id'"
            ),
            {"s": rascunho},
        )
        assert coluna.scalar_one() == 0
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== as funções puras


def test_a_situacao_do_reembolso():
    assert list(regras.SITUACOES_DO_REEMBOLSO.items()) == [
        (83953, "Entregue"),
        (84677, "Manutenção"),
        (83956, "Perdimento"),
        (83960, "Problemas"),
        (545902, "Resolvido"),
    ]
    assert regras.nome_da_situacao(84677) == "Manutenção"
    assert regras.nome_da_situacao(None) is None
    assert regras.nome_da_situacao(6) is None
    assert regras.situacao_do_reembolso(None) is None
    assert regras.situacao_do_reembolso(83956) == 83956
    assert regras.situacao_do_reembolso(" 545902 ") == 545902
    for ruim in (
        6,
        12,
        83957,
        0,
        -1,
        "abc",
        "",
        True,
        False,
        84677.5,
        float("inf"),
        float("nan"),
        [84677],
        {"id": 84677},
    ):
        with pytest.raises(HTTPException) as e:
            regras.situacao_do_reembolso(ruim)
        assert (e.value.status_code, e.value.detail["code"]) == (422, "situacao_invalida"), ruim


def test_a_observacao_com_o_tipo_e_a_da_conta():
    assert regras.observacao_com_tipo("Logística", None) == "Logística"
    assert regras.observacao_com_tipo("Logística", "  ") == "Logística"
    assert regras.observacao_com_tipo("Cliente", "fone") == "Cliente · fone"
    assert regras.observacao_com_tipo("Manutenção", "Manutenção antiga") == "Manutenção antiga"
    assert regras.observacao_com_tipo(None, "frete") == "frete"
    assert regras.observacao_com_tipo(None, None) is None
    # Igual à migration: só o tipo, ou "<tipo> · <texto>".
    assert regras.observacao_da_conta("Perdimento", "2612041TSXF7J8", "55") == (
        "Reembolso Perdimento · pedido 2612041TSXF7J8 · Chamado 55"
    )
    assert regras.observacao_da_conta(None, None, None) == "Reembolso — · pedido interno"


def test_o_nome_da_coluna_no_historico():
    assert nomes.nome_campo("situacao_id", "reembolsos") == "Situação"
    # O valor também sai com o nome (situacao_bling), não o número, embora a coluna não tenha FK.
    assert leitura.fks("reembolsos")["situacao_id"].name == "situacao_bling"
