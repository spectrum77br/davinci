"""A nota do pedido no DaVinci (M-1012, Prévia 177; services/pedido_nota, migration 0685).

- `adicionar` grava "dd/mm - texto" no topo (a mais nova em cima) e não repete a mesma linha do
  mesmo dia quando ela já é a mais nova (a regra de `logistica_bling.compose_observacoes`); em
  outro dia, repete. Na sessão de quem chama, sem commit.
- A leitura é pelo número da plataforma; a conta só filtra quando os dois lados têm conta.
- Nunca cria número de pedido; número, texto e origem inválidos dão ValueError.
- A migração 0685 sobe, desce e sobe.

Nada de rede; só números de pedido inventados.
"""

from __future__ import annotations

import importlib.util
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import BlingOrder, PedidoNotaLinha
from app.models.base import Base
from app.services import pedido_nota

pytestmark = pytest.mark.asyncio

NUMERO = "2000099100012345"
OUTRO = "2000099100054321"
ONTEM, HOJE = date(2026, 12, 16), date(2026, 12, 17)


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db):
    yield
    await db.rollback()
    await db.execute(delete(PedidoNotaLinha))
    await db.commit()


async def _gravadas(db, numero: str = NUMERO) -> list[tuple]:
    m = PedidoNotaLinha
    return (
        await db.execute(
            select(m.data, m.texto, m.origem, m.integration_id, m.criado_por)
            .where(m.numeroloja == numero)
            .order_by(m.id)
        )
    ).all()


async def test_linha_de_e_o_formato_das_observacoes():
    assert pedido_nota.linha_de(date(2026, 1, 5), "Trocado o b115") == "05/01 - Trocado o b115"


async def test_adicionar_poe_no_topo_e_nao_repete_a_mais_nova_do_mesmo_dia(db, make_user):
    user = await make_user()
    assert await pedido_nota.linhas(db, NUMERO) == []
    assert await pedido_nota.texto(db, NUMERO) is None, "nasce vazia"

    assert await pedido_nota.adicionar(db, NUMERO, "Cliente pediu a nota", "nf", hoje=ONTEM)
    assert await pedido_nota.adicionar(
        db, NUMERO, "  Trocado o b115 pelo b112  ", "troca", user=user, hoje=HOJE
    )
    # A mesma linha do mesmo dia, já a mais nova: não entra (nem com espaços em volta).
    assert not await pedido_nota.adicionar(
        db, NUMERO, "Trocado o b115 pelo b112 ", "troca", hoje=HOJE
    )
    # A de ontem, que não é a mais nova: entra de novo, hoje.
    assert await pedido_nota.adicionar(db, NUMERO, "Cliente pediu a nota", "nf", hoje=HOJE)
    # A mesma do dia seguinte: entra.
    assert await pedido_nota.adicionar(
        db, NUMERO, "Cliente pediu a nota", "equipe", hoje=date(2026, 12, 18)
    )

    assert await pedido_nota.linhas(db, NUMERO) == [
        "18/12 - Cliente pediu a nota",
        "17/12 - Cliente pediu a nota",
        "17/12 - Trocado o b115 pelo b112",
        "16/12 - Cliente pediu a nota",
    ]
    assert await pedido_nota.texto(db, NUMERO) == "\n".join(await pedido_nota.linhas(db, NUMERO))
    gravadas = await _gravadas(db)
    assert [(g.texto, g.origem) for g in gravadas] == [
        ("Cliente pediu a nota", "nf"),
        ("Trocado o b115 pelo b112", "troca"),
        ("Cliente pediu a nota", "nf"),
        ("Cliente pediu a nota", "equipe"),
    ]
    assert [g.criado_por for g in gravadas] == [None, user.id, None, None], "nulo = robô"
    # Outro pedido não vê a nota deste.
    assert await pedido_nota.linhas(db, OUTRO) == []


async def test_adicionar_nao_faz_commit_e_o_dia_e_o_de_brasilia(db):
    assert await pedido_nota.adicionar(db, NUMERO, "Recado da equipe", "equipe")
    [gravada] = await _gravadas(db)
    assert gravada.data == datetime.now(pedido_nota.BRASILIA).date()
    await db.rollback()
    assert await _gravadas(db) == [], "quem chama decide o commit"


async def test_conta_so_filtra_quando_os_dois_lados_tem_conta(db, make_user):
    a, b = uuid4(), uuid4()
    await pedido_nota.adicionar(db, NUMERO, "sem conta", "equipe", hoje=ONTEM)
    await pedido_nota.adicionar(db, NUMERO, "da conta A", "troca", integration_id=a, hoje=HOJE)
    await pedido_nota.adicionar(db, NUMERO, "da conta B", "troca", integration_id=str(b), hoje=HOJE)
    todas = ["17/12 - da conta B", "17/12 - da conta A", "16/12 - sem conta"]
    assert await pedido_nota.linhas(db, NUMERO) == todas
    assert await pedido_nota.linhas(db, NUMERO, a) == ["17/12 - da conta A", "16/12 - sem conta"]
    assert await pedido_nota.linhas(db, NUMERO, str(b)) == [
        "17/12 - da conta B",
        "16/12 - sem conta",
    ]
    # A conta que não é uuid (o número da loja no Bling) vale como sem conta: vê todas.
    assert await pedido_nota.linhas(db, NUMERO, "206368117") == todas
    # "Não repete a mais nova" olha a nota daquela conta.
    assert await pedido_nota.adicionar(
        db, NUMERO, "da conta A", "troca", integration_id=b, hoje=HOJE
    )
    assert not await pedido_nota.adicionar(
        db, NUMERO, "da conta A", "troca", integration_id=b, hoje=HOJE
    )


@pytest.mark.parametrize(
    ("numero", "mensagem", "origem"),
    [
        ("", "x", "troca"),
        ("   ", "x", "troca"),
        (None, "x", "troca"),
        ("9" * 65, "x", "troca"),
        (NUMERO, "", "troca"),
        (NUMERO, "   ", "troca"),
        (NUMERO, None, "troca"),
        (NUMERO, "x" * 2001, "troca"),
        (NUMERO, "x", "outra"),
        (NUMERO, "x", ""),
    ],
)
async def test_adicionar_invalido_da_value_error_e_nao_grava(db, numero, mensagem, origem):
    with pytest.raises(ValueError):
        await pedido_nota.adicionar(db, numero, mensagem, origem)
    assert await db.scalar(select(func.count()).select_from(PedidoNotaLinha)) == 0


async def test_nunca_cria_numero_de_pedido(db):
    antes = await db.scalar(select(func.count()).select_from(BlingOrder))
    assert await pedido_nota.adicionar(db, NUMERO, "x" * 2000, "margem", hoje=HOJE)
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(BlingOrder)) == antes
    # Número inválido na leitura: nota vazia, sem erro.
    for numero in ("", "  ", None, "9" * 65):
        assert await pedido_nota.linhas(db, numero) == []
        assert await pedido_nota.texto(db, numero) is None


async def test_o_banco_segura_o_que_o_servico_segura(db):
    for campos in (
        {"texto": "   "},
        {"texto": "x" * 2001},
        {"origem": "outra"},
        {"numeroloja": " "},
        {"numeroloja": "9" * 65},
    ):
        linha = {
            "numeroloja": NUMERO,
            "data": HOJE,
            "texto": "ok",
            "origem": "troca",
            **campos,
        }
        db.add(PedidoNotaLinha(**linha))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


# ─────────────── a migração 0685 ───────────────

ARQUIVO_0685 = Path(__file__).parents[1] / "alembic/versions/0685_pedido_nota_linha.py"


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def _estrutura(db) -> tuple[list[tuple], list[tuple]]:
    s = Base.metadata.schema
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, data_type, is_nullable, column_default, is_identity"
                " FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'pedido_nota_linha' ORDER BY ordinal_position"
            ),
            {"s": s},
        )
    ).all()
    regras = (
        await db.execute(
            text(
                "SELECT conname, contype, pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conrelid = to_regclass(:t) ORDER BY conname"
            ),
            {"t": f'"{s}".pedido_nota_linha'},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
                " AND tablename = 'pedido_nota_linha' ORDER BY indexname"
            ),
            {"s": s},
        )
    ).all()
    return [tuple(c) for c in colunas], [tuple(r) for r in regras] + [tuple(i) for i in indices]


async def test_migration_0685_sobe_desce_e_sobe(db):
    mod = _carregar(ARQUIVO_0685, "m0685")
    assert (mod.revision, mod.down_revision) == (
        "0685_pedido_nota_linha",
        "0684_pedido_situacao_local",
    )
    assert mod.ORIGENS == pedido_nota.ORIGENS_NOTA
    mod.SCHEMA = Base.metadata.schema
    do_model = await _estrutura(db)
    assert [c[0] for c in do_model[0]] == [
        "id",
        "numeroloja",
        "integration_id",
        "data",
        "texto",
        "origem",
        "criado_por",
        "criado_em",
    ]
    await _rodar(db, mod, "downgrade")
    try:
        assert await _estrutura(db) == ([], [])
        await _rodar(db, mod, "upgrade")  # sobe
        assert await _estrutura(db) == do_model, "igual ao model"
        await _rodar(db, mod, "downgrade")  # desce
        assert await _estrutura(db) == ([], [])
    finally:
        await _rodar(db, mod, "upgrade")  # e sobe de novo
    assert await _estrutura(db) == do_model
    assert await db.scalar(text("SELECT count(*) FROM pedido_nota_linha")) == 0, "nasce vazia"
    # Depois de subir de novo, grava e lê como antes.
    assert await pedido_nota.adicionar(db, NUMERO, "depois da migração", "equipe", hoje=HOJE)
    assert await pedido_nota.linhas(db, NUMERO) == ["17/12 - depois da migração"]
