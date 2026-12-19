"""M-1115 (19/12/2026, Prévia 201 aprovada pelo dono): o Grupo e o Tipo da categoria de contas viram
cadastros próprios (saem do código).

Cobre o texto do pedido:
1. a migration 0711 (num schema rascunho: a 0699 cria a tabela e as 65 categorias de 19/12 entram
   como na produção, 7 com categorias dentro): igual ao model; os 3 tipos e os 7 grupos; as 65 com o
   MESMO grupo e o MESMO tipo de antes, nenhuma apagada nem renomeada; `parent_id` e `tipo`
   guardados; marcada "Sistema" no Histórico; o downgrade volta (com o que mudou depois) e sobe de
   novo;
2. as rotas /api/financeiro/categoria-grupos e /categoria-tipos: A–Z, incluir, editar, excluir e a
   lixeira com o "só conferir"; nome único; em uso não sai ("Em uso em 4 categorias.") e desativa;
   inativo não se escolhe, quem já tem continua; mudar o "Aparece em" recusa tirar o lado em uso;
3. a lista fixa saiu: conta a pagar recusa tipo que só aparece em Receber (a Regra de lançamento
   saiu na M-1121);
   tipo novo em "ambos" aparece nas duas; a recusa diz os tipos do cadastro; o GET da categoria e o
   /contas/opcoes com os campos novos e os de antes;
4. só administrador; Histórico por ação e pelo gatilho; a IA do Gerente lê e inclui com aviso, mas
   não altera nem exclui (BLOQUEADAS).

As tabelas novas não estão no `_wipe` do conftest: a fixture daqui limpa. Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import hashlib
import importlib.util
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local import bling_categories
from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, Company, GerenteAgente, HistoricoAlteracao, HistoricoEvento, UserRole
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import (
    TIPO_ANTIGO,
    FinanceiroAgente,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
    FinanceiroConta,
)
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.security.jwt import issue_session_token
from app.services import financeiro_categoria_cadastros as cadastros
from app.services import financeiro_categorias_carga as carga_mod
from app.services import gerente_api, gerente_regras, gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio

_RAIZ = Path(__file__).resolve().parent.parent
_VERSOES = _RAIZ / "alembic" / "versions"
_MIGRATION = _VERSOES / "0711_financeiro_categoria_grupos_tipos.py"
_MIGRATION_0699 = _VERSOES / "0699_financeiro_categorias.py"
GRUPOS = "/api/financeiro/categoria-grupos"
TIPOS = "/api/financeiro/categoria-tipos"
CATEGORIAS = "/api/financeiro/categorias"
PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
OPCOES = "/api/financeiro/contas/opcoes"
JUNCOES = "/api/financeiro/juncoes"
# Os 7 grupos de 19/12 (as categorias com categorias dentro, conferido na produção só leitura).
SETE = [
    "Compras",
    "Contas Consumo",
    "Folha",
    "Material",
    "Reembolso Cliente",
    "Taxa",
    "Transporte",
]


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(FinanceiroJuncao))
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroCategoria))
    await db.execute(delete(FinanceiroCategoriaGrupo))
    await db.execute(delete(FinanceiroCategoriaTipo))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    yield
    await db.rollback()
    await _limpar(db)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _tipos_da_carga(db: AsyncSession) -> dict[str, str]:
    """Os 3 tipos da carga: {'despesa': id, 'fora_resultado': id, 'receita': id}."""
    saida = {a: str(await cat_apoio.tipo_id(db, a)) for a in TIPO_ANTIGO.values()}
    await db.commit()
    return saida


# ============================================================== 1. a migration 0711


def test_0711_na_corrente_e_os_tipos_da_carga():
    mod = _carregar(_MIGRATION, "migration_0711_m1115")
    assert (mod.revision, mod.down_revision) == (
        "0711_financeiro_categoria_grupos_tipos",
        "0714_empresas_apelido_minusculas",
    )
    # Os tipos da carga: a cópia da migration = o serviço = o pedido do dono; o "Aparece em" de
    # cada um dá o tipo da lista fixa de antes.
    assert (
        [t[:3] for t in mod.TIPOS_CARGA]
        == list(cadastros.TIPOS_DA_CARGA)
        == [
            ("Despesa", "pagar", "diminui"),
            ("Fora do resultado", "ambos", "nao_entra"),
            ("Receita", "receber", "aumenta"),
        ]
    )
    assert [TIPO_ANTIGO[a] for _n, a, _e, _x in mod.TIPOS_CARGA] == [
        x for *_r, x in mod.TIPOS_CARGA
    ]
    # Ninguém mais aponta para a 0714, a que estava no ar antes (uma ponta só; 19/12: a 0714 da
    # M-1123 subiu antes desta fila e a 0711 passou a vir depois dela).
    apontam = [
        p.name
        for p in _VERSOES.glob("*.py")
        if '"0714_empresas_apelido_minusculas"' in p.read_text(encoding="utf-8")
        and "down_revision" in p.read_text(encoding="utf-8")
        and p.name != "0714_empresas_apelido_minusculas.py"
    ]
    assert apontam == [_MIGRATION.name]


async def _catalogo(db: AsyncSession, schema: str, tabela: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    gatilho = (
        await db.execute(
            text(
                "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = :s AND c.relname = :t AND t.tgname = 'historico_captura'"
            ),
            {"s": schema, "t": tabela},
        )
    ).scalar_one()
    return {
        "colunas": [(r[0], r[1], r[2], limpo(r[3])) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
        "gatilho": gatilho,
    }


def _rodar(mod, passo: str):
    def _fazer(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    return _fazer


async def _rascunho_de_antes(db: AsyncSession, modelo: str, r: str):
    """O banco de antes da 0711: a tabela da 0699 (pela própria migration) com as 65 categorias de
    19/12 (as 64 do Bling com o mesmo pai e o tipo da carga única, e Vendas em marketplace) e as
    tabelas do Histórico. Devolve {nome da categoria: (id, nome do pai, tipo)}."""
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in ("historico_alteracao", "historico_evento"):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    await db.commit()
    m0699 = _carregar(_MIGRATION_0699, "migration_0699_m1115")
    m0699.SCHEMA = r
    await (await db.connection()).run_sync(_rodar(m0699, "upgrade"))
    ids = {b: uuid4() for b in bling_categories.CATEGORIES}
    antes: dict[str, tuple] = {}
    for com_pai in (False, True):
        for b, (nome, pai) in bling_categories.CATEGORIES.items():
            if (pai is not None) != com_pai:
                continue
            tipo = carga_mod.tipo_do_bling(b)
            await db.execute(
                text(
                    f'INSERT INTO "{r}".financeiro_categorias (id, nome, parent_id, tipo, bling_id)'
                    " VALUES (:i, :n, :p, :t, :b)"
                ),
                {"i": ids[b], "n": nome, "p": ids[pai] if pai else None, "t": tipo, "b": b},
            )
            pai_nome = bling_categories.CATEGORIES[pai][0] if pai else None
            antes[(nome, pai_nome)] = (ids[b], pai_nome, tipo)
    nova = uuid4()
    await db.execute(
        text(
            f'INSERT INTO "{r}".financeiro_categorias (id, nome, tipo) '
            "VALUES (:i, 'Vendas em marketplace', 'receita')"
        ),
        {"i": nova},
    )
    antes[("Vendas em marketplace", None)] = (nova, None, "receita")
    await db.commit()
    return antes


async def _linhas(db: AsyncSession, r: str) -> list:
    return (
        await db.execute(
            text(
                "SELECT c.id, c.nome, c.parent_id, c.tipo, g.nome, t.nome, t.aparece_em, c.ativa "
                f'FROM "{r}".financeiro_categorias c '
                f'LEFT JOIN "{r}".financeiro_categoria_grupos g ON g.id = c.grupo_id '
                f'JOIN "{r}".financeiro_categoria_tipos t ON t.id = c.tipo_id'
            )
        )
    ).all()


async def test_0711_carrega_as_65_igual_ao_model_marca_sistema_e_desce(db: AsyncSession):
    mod = _carregar(_MIGRATION, "migration_0711_m1115")
    modelo = Base.metadata.schema
    r = f"{modelo}_m0711"
    t = f'"{r}".financeiro_categorias'
    try:
        antes = await _rascunho_de_antes(db, modelo, r)
        assert len(antes) == 65
        # Como na produção em 19/12: 30 sem grupo e 7 com categorias dentro.
        assert sum(1 for _i, p, _t in antes.values() if p is None) == 30
        assert sorted({p for _i, p, _t in antes.values() if p}) == SETE
        catalogo_antes = await _catalogo(db, r, "financeiro_categorias")
        guardado = {
            row[0]: tuple(row[1:])
            for row in (await db.execute(text(f"SELECT id, nome, parent_id, tipo FROM {t}"))).all()
        }

        mod.SCHEMA = r
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()

        # Igual ao model (as duas tabelas novas com o gatilho; a categoria com grupo_id e tipo_id).
        for tabela in (
            "financeiro_categoria_grupos",
            "financeiro_categoria_tipos",
            "financeiro_categorias",
        ):
            feito = await _catalogo(db, r, tabela)
            assert feito == await _catalogo(db, modelo, tabela), tabela
            assert feito["gatilho"] == 1, tabela

        # Os 3 tipos e os 7 grupos.
        tipos = (
            await db.execute(
                text(
                    f'SELECT nome, aparece_em, efeito, ativo FROM "{r}".financeiro_categoria_tipos '
                    "ORDER BY nome"
                )
            )
        ).all()
        assert [tuple(x) for x in tipos] == [
            ("Despesa", "pagar", "diminui", True),
            ("Fora do resultado", "ambos", "nao_entra", True),
            ("Receita", "receber", "aumenta", True),
        ]
        grupos = (
            await db.execute(
                text(f'SELECT nome, ativo FROM "{r}".financeiro_categoria_grupos ORDER BY nome')
            )
        ).all()
        assert [tuple(x) for x in grupos] == [(n, True) for n in SETE]

        # As 65: nenhuma apagada nem renomeada, o MESMO grupo e o MESMO tipo de antes; parent_id e
        # tipo guardados como estavam.
        depois = await _linhas(db, r)
        assert len(depois) == 65
        nome_do_tipo = {"despesa": "Despesa", "fora_resultado": "Fora do resultado"}
        nome_do_tipo["receita"] = "Receita"
        for i, nome, parent_id, tipo, grupo, tipo_nome, aparece_em, ativa in depois:
            id_antes, pai, tipo_antes = antes[(nome, grupo)]
            assert (i, grupo, tipo_nome, ativa) == (id_antes, pai, nome_do_tipo[tipo_antes], True)
            assert TIPO_ANTIGO[aparece_em] == tipo_antes, nome
            assert (nome, parent_id, tipo) == guardado[i], nome
        # As 7 que viraram grupo continuam categorias (sem grupo), com o mesmo nome.
        sem_grupo = {n for _i, n, _p, _t, g, *_x in depois if g is None}
        assert set(SETE) <= sem_grupo
        # "Frete" sem grupo e "FRETE" em Transporte, "Y" em Compras, IMOBILIZADO (fora do
        # resultado) em Material.
        por_nome = {(n, g): tn for _i, n, _p, _t, g, tn, *_x in depois}
        assert ("Frete", None) in por_nome and ("FRETE", "Transporte") in por_nome
        assert por_nome[("Y", "Compras")] == "Fora do resultado"
        assert por_nome[("IMOBILIZADO (ATIVO)", "Material")] == "Fora do resultado"

        # O Histórico: as linhas pelo gatilho e UM evento "Sistema".
        evento = (
            await db.execute(
                text(
                    "SELECT req_id, ator_id, ator_nome, via, tela, acao, n_alteracoes, itens_texto "
                    f'FROM "{r}".historico_evento'
                )
            )
        ).one()
        n = await db.scalar(
            text(f'SELECT count(*) FROM "{r}".historico_alteracao WHERE req_id = :q'),
            {"q": evento[0]},
        )
        assert evento[1:] == (
            None,
            "Sistema",
            "sistema",
            "Cadastros › Financeiro › Categoria",
            "separou o grupo e o tipo das categorias financeiras (migração 0711)",
            n,
            "3 tipos, 7 grupos e 65 categorias",
        )
        por_tabela = dict(
            (
                await db.execute(
                    text(
                        f'SELECT tabela, count(*) FROM "{r}".historico_alteracao '
                        "WHERE req_id = :q GROUP BY tabela"
                    ),
                    {"q": evento[0]},
                )
            ).all()
        )
        assert por_tabela == {
            "financeiro_categoria_tipos": 3,
            "financeiro_categoria_grupos": 7,
            # o tipo das 65 e o grupo das 35 de dentro
            "financeiro_categorias": 100,
        }
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # As regras do banco depois: tipo obrigatório; nome único no mesmo grupo; o grupo e o tipo
        # usados não saem; a categoria que era grupo sai (a FK do parent_id saiu).
        transporte = await db.scalar(
            text(f"SELECT id FROM \"{r}\".financeiro_categoria_grupos WHERE nome = 'Transporte'")
        )
        despesa = await db.scalar(
            text(f"SELECT id FROM \"{r}\".financeiro_categoria_tipos WHERE nome = 'Despesa'")
        )
        for sql in (
            f"INSERT INTO {t} (nome) VALUES ('Sem tipo')",
            f"INSERT INTO {t} (nome, tipo_id, grupo_id) VALUES ('frete', '{despesa}', "
            f"'{transporte}')",
            f"INSERT INTO {t} (nome, tipo_id) VALUES ('frete', '{despesa}')",
            f"DELETE FROM \"{r}\".financeiro_categoria_grupos WHERE id = '{transporte}'",
            f"DELETE FROM \"{r}\".financeiro_categoria_tipos WHERE id = '{despesa}'",
            f"INSERT INTO \"{r}\".financeiro_categoria_grupos (nome) VALUES ('TRANSPORTE')",
            f'INSERT INTO "{r}".financeiro_categoria_tipos (nome, aparece_em, efeito) '
            "VALUES ('X', 'os dois', 'diminui')",
            f'INSERT INTO "{r}".financeiro_categoria_tipos (nome, aparece_em, efeito) '
            "VALUES ('X', 'ambos', 'zera')",
        ):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(text(sql))
        async with db.begin_nested() as sp:
            await db.execute(text(f"DELETE FROM {t} WHERE nome = 'Transporte'"))
            await sp.rollback()
        await db.commit()

        # Depois da subida, mudanças pela tela nova: "Luz" no grupo Contas Consumo; o grupo novo
        # "Impostos" (sem categoria de mesmo nome) com "ISS"; o tipo novo "Investimento" (ambos) na
        # Retirada; "BRAS" sai de Compras.
        contas = await db.scalar(
            text(
                f"SELECT id FROM \"{r}\".financeiro_categoria_grupos WHERE nome = 'Contas Consumo'"
            )
        )
        impostos, investimento, luz, iss = uuid4(), uuid4(), uuid4(), uuid4()
        for sql, p in (
            (
                f'INSERT INTO "{r}".financeiro_categoria_grupos (id, nome, ativo) '
                "VALUES (:i, 'Impostos', false)",
                {"i": impostos},
            ),
            (
                f'INSERT INTO "{r}".financeiro_categoria_tipos (id, nome, aparece_em, efeito) '
                "VALUES (:i, 'Investimento', 'ambos', 'nao_entra')",
                {"i": investimento},
            ),
            (
                f"INSERT INTO {t} (id, nome, tipo_id, grupo_id) VALUES (:i, 'Luz', :d, :g)",
                {"i": luz, "d": despesa, "g": contas},
            ),
            (
                f"INSERT INTO {t} (id, nome, tipo_id, grupo_id) VALUES (:i, 'ISS', :d, :g)",
                {"i": iss, "d": despesa, "g": impostos},
            ),
            (f"UPDATE {t} SET tipo_id = :i WHERE nome = 'Retirada'", {"i": investimento}),
            (f"UPDATE {t} SET grupo_id = NULL WHERE nome = 'BRAS'", {}),
        ):
            await db.execute(text(sql), p)
        await db.commit()

        # Desce: o tipo pelo "Aparece em", o parent_id pela categoria de mesmo nome do grupo (o
        # grupo Impostos ganha a dele, inativa como ele) e a tabela volta a ser a de antes.
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        for tabela in ("financeiro_categoria_grupos", "financeiro_categoria_tipos"):
            existe = await db.scalar(text("SELECT to_regclass(:t)"), {"t": f'"{r}".{tabela}'})
            assert existe is None, tabela
        assert await _catalogo(db, r, "financeiro_categorias") == catalogo_antes
        linhas = {
            n: (p, tp, a)
            for n, p, tp, a in (
                await db.execute(text(f"SELECT nome, parent_id, tipo, ativa FROM {t}"))
            ).all()
        }
        assert len(linhas) == 65 + 3  # Luz, ISS e a categoria do grupo Impostos
        id_de = {
            n: i
            for i, n in (
                await db.execute(text(f"SELECT id, nome FROM {t} WHERE parent_id IS NULL"))
            ).all()
        }
        assert linhas["Luz"] == (id_de["Contas Consumo"], "despesa", True)
        assert linhas["Impostos"] == (None, "despesa", False)
        assert linhas["ISS"] == (id_de["Impostos"], "despesa", True)
        assert linhas["Retirada"] == (None, "fora_resultado", True)
        assert linhas["BRAS"] == (None, "fora_resultado", True)
        # O resto como era antes da subida.
        for i, (nome, parent_id, tipo) in guardado.items():
            if nome != "BRAS":
                assert (
                    await db.execute(
                        text(f"SELECT nome, parent_id, tipo FROM {t} WHERE id = :i"), {"i": i}
                    )
                ).one() == (nome, parent_id, tipo), nome

        # E sobe de novo (agora com 8 grupos: Impostos tem a ISS dentro).
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".financeiro_categoria_grupos')) == 8
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ============================================================== 2. as rotas do Grupo e do Tipo


async def test_grupo_incluir_listar_editar_repetido(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    assert (await client.get(GRUPOS)).json() == []
    r = await client.post(GRUPOS, json={"nome": "  Transporte "})
    assert r.status_code == 201, r.text
    transporte = r.json()
    assert (transporte["nome"], transporte["ativo"]) == ("Transporte", True)
    for nome in ("folha", "Água", "Compras"):
        assert (await client.post(GRUPOS, json={"nome": nome})).status_code == 201
    # A–Z sem acento e sem maiúscula.
    assert [g["nome"] for g in (await client.get(GRUPOS)).json()] == [
        "Água",
        "Compras",
        "folha",
        "Transporte",
    ]
    # Repetido sem diferenciar maiúscula (incluir e renomear); a caixa do próprio pode mudar.
    for metodo, url, corpo in (
        ("POST", GRUPOS, {"nome": "TRANSPORTE"}),
        ("PATCH", f"{GRUPOS}/{transporte['id']}", {"nome": "COMPRAS"}),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 409 and r.json()["detail"] == {
            "code": "grupo_repetido",
            "mensagem": "Já existe um grupo com este nome.",
        }
    r = await client.patch(f"{GRUPOS}/{transporte['id']}", json={"nome": "TRANSPORTE"})
    assert r.status_code == 200 and r.json()["nome"] == "TRANSPORTE"
    r = await client.patch(f"{GRUPOS}/{transporte['id']}", json={"ativo": False})
    assert r.status_code == 200 and (r.json()["nome"], r.json()["ativo"]) == ("TRANSPORTE", False)
    # Obrigatórios, tamanho, campo a mais e o que não existe.
    for metodo, url, corpo in (
        ("POST", GRUPOS, {}),
        ("POST", GRUPOS, {"nome": "  "}),
        ("POST", GRUPOS, {"nome": "x" * 101}),
        ("POST", GRUPOS, {"nome": "X", "aparece_em": "pagar"}),
        ("PATCH", f"{GRUPOS}/{transporte['id']}", {"nome": None}),
        ("PATCH", f"{GRUPOS}/{transporte['id']}", {"ativo": None}),
    ):
        assert (await client.request(metodo, url, json=corpo)).status_code == 422, corpo
    r = await client.patch(f"{GRUPOS}/{uuid4()}", json={"nome": "Z"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "grupo_nao_encontrado"


async def test_tipo_incluir_listar_editar_e_obrigatorios(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    r = await client.post(
        TIPOS, json={"nome": "Investimento", "aparece_em": "ambos", "efeito": "nao_entra"}
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert (inv["nome"], inv["aparece_em"], inv["efeito"], inv["ativo"]) == (
        "Investimento",
        "ambos",
        "nao_entra",
        True,
    )
    await client.post(TIPOS, json={"nome": "Despesa", "aparece_em": "pagar", "efeito": "diminui"})
    assert [t["nome"] for t in (await client.get(TIPOS)).json()] == ["Despesa", "Investimento"]
    # Tipo *, Aparece em * e Efeito no lucro * obrigatórios; só os valores da lista.
    for corpo in (
        {"nome": "X", "aparece_em": "pagar"},
        {"nome": "X", "efeito": "diminui"},
        {"aparece_em": "pagar", "efeito": "diminui"},
        {"nome": "X", "aparece_em": "os dois", "efeito": "diminui"},
        {"nome": "X", "aparece_em": "pagar", "efeito": "zera"},
    ):
        assert (await client.post(TIPOS, json=corpo)).status_code == 422, corpo
    r = await client.post(
        TIPOS, json={"nome": "DESPESA", "aparece_em": "pagar", "efeito": "diminui"}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "tipo_repetido"
    for corpo in ({"aparece_em": None}, {"efeito": None}, {"nome": ""}):
        r = await client.patch(f"{TIPOS}/{inv['id']}", json=corpo)
        assert r.status_code == 422, corpo
    # Sem categoria, o "Aparece em" e o efeito mudam à vontade.
    r = await client.patch(
        f"{TIPOS}/{inv['id']}", json={"aparece_em": "pagar", "efeito": "diminui"}
    )
    assert (r.status_code, r.json()["aparece_em"], r.json()["efeito"]) == (200, "pagar", "diminui")


async def test_em_uso_nao_sai_desativa_e_a_lixeira(client, db, make_user, auth_as):
    """Grupo em uso não sai ("Em uso em 4 categorias."), e o tipo também; desativar pode."""
    await _admin(make_user, auth_as)
    tipos = await _tipos_da_carga(db)
    folha = (await client.post(GRUPOS, json={"nome": "Folha"})).json()
    vazio = (await client.post(GRUPOS, json={"nome": "Vazio"})).json()
    for nome in ("ACORDO", "ENVIOS", "PGTO", "SALÁRIO"):
        r = await client.post(
            CATEGORIAS,
            json={"nome": nome, "grupo_id": folha["id"], "tipo_id": tipos["despesa"]},
        )
        assert r.status_code == 201, r.text
    r = await client.delete(f"{GRUPOS}/{folha['id']}")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {"code": "grupo_em_uso", "mensagem": "Em uso em 4 categorias."},
    )
    r = await client.delete(f"{TIPOS}/{tipos['despesa']}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (409, "Em uso em 4 categorias.")
    # A lixeira mostra antes o uso de cada um (só confere: nada sai).
    r = await client.post(
        f"{GRUPOS}/excluir-varios",
        json={"ids": [folha["id"], vazio["id"]], "so_conferir": True},
    )
    assert r.json()["detalhes"] == {folha["id"]: "em uso em 4 categorias", vazio["id"]: "sem uso"}
    r = await client.post(
        f"{TIPOS}/excluir-varios",
        json={"ids": [tipos["despesa"], tipos["receita"]], "so_conferir": True},
    )
    assert r.json()["detalhes"] == {
        tipos["despesa"]: "em uso em 4 categorias",
        tipos["receita"]: "sem uso",
    }
    # Sai o sem uso; o usado volta recusado com o motivo.
    r = await client.post(f"{GRUPOS}/excluir-varios", json={"ids": [folha["id"], vazio["id"]]})
    assert r.json()["excluidos"] == [vazio["id"]]
    assert r.json()["recusados"] == [
        {"id": folha["id"], "nome": "Folha", "motivo": "Em uso em 4 categorias."}
    ]
    r = await client.post(f"{TIPOS}/excluir-varios", json={"ids": [tipos["receita"]]})
    assert r.json()["excluidos"] == [tipos["receita"]]
    assert (await client.delete(f"{GRUPOS}/{vazio['id']}")).status_code == 404
    # Desativar pode; a categoria continua com ele.
    r = await client.patch(f"{GRUPOS}/{folha['id']}", json={"ativo": False})
    assert r.status_code == 200 and r.json()["ativo"] is False
    lista = (await client.get(CATEGORIAS)).json()
    assert {c["grupo"] for c in lista} == {"Folha"}


async def test_inativo_nao_se_escolhe_e_quem_ja_tem_continua(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    tipos = await _tipos_da_carga(db)
    grupo = (await client.post(GRUPOS, json={"nome": "Antigo"})).json()
    tipo = (
        await client.post(TIPOS, json={"nome": "Velho", "aparece_em": "pagar", "efeito": "diminui"})
    ).json()
    r = await client.post(
        CATEGORIAS, json={"nome": "Tarifa", "grupo_id": grupo["id"], "tipo_id": tipo["id"]}
    )
    assert r.status_code == 201, r.text
    tarifa = r.json()
    await client.patch(f"{GRUPOS}/{grupo['id']}", json={"ativo": False})
    await client.patch(f"{TIPOS}/{tipo['id']}", json={"ativo": False})
    # Escolher agora o inativo: recusa.
    for corpo, code, mensagem in (
        (
            {"nome": "Outra", "grupo_id": grupo["id"], "tipo_id": tipos["despesa"]},
            "grupo_inativo",
            "Este grupo está inativo: escolha outro.",
        ),
        (
            {"nome": "Outra", "tipo_id": tipo["id"]},
            "tipo_inativo",
            "Este tipo está inativo: escolha outro.",
        ),
    ):
        r = await client.post(CATEGORIAS, json=corpo)
        assert (r.status_code, r.json()["detail"]) == (
            422,
            {"code": code, "mensagem": mensagem},
        )
    # Quem já tem continua: editar outro campo (e mandar o mesmo grupo e tipo) passa.
    r = await client.patch(
        f"{CATEGORIAS}/{tarifa['id']}",
        json={"nome": "TARIFA", "grupo_id": grupo["id"], "tipo_id": tipo["id"]},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["grupo"], r.json()["tipo_nome"]) == ("Antigo", "Velho")
    # O que não existe.
    for corpo, code in (
        ({"grupo_id": str(uuid4())}, "grupo_nao_encontrado"),
        ({"tipo_id": str(uuid4())}, "tipo_nao_encontrado"),
    ):
        r = await client.patch(f"{CATEGORIAS}/{tarifa['id']}", json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (422, code)


async def _parceiro_e_empresa(db: AsyncSession) -> tuple[str, str, str]:
    """O parceiro, a empresa e o centro de custo (a Pagar pede o centro desde a M-1120)."""
    empresa = Company(razao_social="EMPRESA FALSA M1115 LTDA", apelido=f"m1115-{uuid4().hex[:4]}")
    parceiro = FinanceiroAgente(nome="parceiro m1115")
    centro = CentroCusto(nome="Centro m1115")
    db.add_all([empresa, parceiro, centro])
    await db.commit()
    return str(parceiro.id), str(empresa.id), str(centro.id)


def _conta(parceiro: str, empresa: str, categoria: str, centro: str) -> dict:
    return {
        "agente_id": parceiro,
        "company_id": empresa,
        "categoria_id": categoria,
        "centro_custo_id": centro,
        "vencimento": "2027-01-10",
        "valor": "100.00",
    }


async def test_aparece_em_decide_a_aba_e_a_recusa_diz_os_tipos(client, db, make_user, auth_as):
    """Conta a pagar recusa tipo que só aparece em Receber; tipo novo em "ambos" aparece nas
    duas; a recusa lista os tipos ativos do cadastro (os da aba antes, os das duas depois, A–Z)."""
    await _admin(make_user, auth_as)
    tipos = await _tipos_da_carga(db)
    parceiro, empresa, centro = await _parceiro_e_empresa(db)

    async def categoria(nome: str, tipo_id: str) -> str:
        r = await client.post(CATEGORIAS, json={"nome": nome, "tipo_id": tipo_id})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    vendas = await categoria("Vendas em marketplace", tipos["receita"])
    aluguel = await categoria("Aluguel", tipos["despesa"])
    # Com os três da carga, as frases de antes.
    r = await client.post(PAGAR, json=_conta(parceiro, empresa, vendas, centro))
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {
            "code": "categoria_outro_tipo",
            "mensagem": "Na conta a pagar, escolha uma categoria de despesa ou fora do resultado.",
        },
    )
    r = await client.post(RECEBER, json=_conta(parceiro, empresa, aluguel, centro))
    assert r.json()["detail"]["mensagem"] == (
        "Na conta a receber, escolha uma categoria de receita ou fora do resultado."
    )
    # O tipo novo em "ambos": a categoria dele entra nas duas abas e na recusa.
    inv = (
        await client.post(
            TIPOS, json={"nome": "Investimento", "aparece_em": "ambos", "efeito": "nao_entra"}
        )
    ).json()
    cdb = await categoria("CDB", inv["id"])
    for rota in (PAGAR, RECEBER):
        r = await client.post(rota, json=_conta(parceiro, empresa, cdb, centro))
        assert r.status_code == 201, (rota, r.text)
    r = await client.post(PAGAR, json=_conta(parceiro, empresa, vendas, centro))
    assert r.json()["detail"]["mensagem"] == (
        "Na conta a pagar, escolha uma categoria de despesa, fora do resultado ou investimento."
    )
    # O inativo sai da frase (a categoria dele continua valendo).
    await client.patch(f"{TIPOS}/{inv['id']}", json={"ativo": False})
    r = await client.post(PAGAR, json=_conta(parceiro, empresa, vendas, centro))
    assert r.json()["detail"]["mensagem"].endswith("de despesa ou fora do resultado.")
    r = await client.post(PAGAR, json=_conta(parceiro, empresa, cdb, centro))
    assert r.status_code == 201, r.text

    # O /contas/opcoes e o GET da categoria: os campos novos e os de antes.
    o = {c["nome"]: c for c in (await client.get(OPCOES)).json()["categorias"]}
    assert (o["CDB"]["tipo_nome"], o["CDB"]["aparece_em"], o["CDB"]["tipo"]) == (
        "Investimento",
        "ambos",
        "fora_resultado",
    )
    assert (o["Vendas em marketplace"]["aparece_em"], o["Vendas em marketplace"]["tipo"]) == (
        "receber",
        "receita",
    )
    assert o["Aluguel"]["tipo_id"] == tipos["despesa"] and o["Aluguel"]["grupo_id"] is None
    c = {x["nome"]: x for x in (await client.get(CATEGORIAS)).json()}
    assert (c["CDB"]["tipo_id"], c["CDB"]["efeito"], c["CDB"]["tipo"]) == (
        inv["id"],
        "nao_entra",
        "fora_resultado",
    )

    # M-1121 (19/12/2026): a Regra de lançamento saiu (não há mais onde escolher categoria nela).
    assert (await client.patch(f"{JUNCOES}/compras", json={"categoria_id": cdb})).status_code == 404


async def test_mudar_aparece_em_recusa_tirar_o_lado_em_uso(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    tipos = await _tipos_da_carga(db)
    inv = (
        await client.post(
            TIPOS, json={"nome": "Investimento", "aparece_em": "ambos", "efeito": "nao_entra"}
        )
    ).json()
    cat = FinanceiroCategoria(nome="CDB", tipo_id=inv["id"])
    outra = FinanceiroCategoria(nome="Tesouro", tipo_id=inv["id"])
    db.add_all([cat, outra])
    await db.flush()
    db.add_all(
        [
            FinanceiroConta(tipo="pagar", vencimento=date(2027, 1, 10), categoria_id=cat.id),
            FinanceiroConta(tipo="pagar", vencimento=date(2027, 2, 10), categoria_id=outra.id),
            FinanceiroConta(tipo="pagar", vencimento=date(2027, 3, 10), categoria_id=cat.id),
            FinanceiroConta(
                tipo="receber",
                vencimento=date(2027, 1, 10),
                valor=Decimal("5.00"),
                categoria_id=cat.id,
            ),
            # M-1121: a linha antiga da Regra de lançamento com a categoria não conta mais.
            FinanceiroJuncao(
                chave="compras",
                nome="Compras",
                regra={},
                empresa_origem="lote",
                categoria_id=cat.id,
            ),
        ]
    )
    await db.commit()
    # Tirar Pagar (ficar só Receber): há 3 contas a pagar.
    r = await client.patch(f"{TIPOS}/{inv['id']}", json={"aparece_em": "receber"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "tipo_em_uso_no_lado",
            "mensagem": "Não dá para tirar Pagar: 3 contas a pagar usam categoria deste tipo.",
        },
    )
    # Tirar Receber: 1 conta a receber.
    r = await client.patch(f"{TIPOS}/{inv['id']}", json={"aparece_em": "pagar"})
    assert r.json()["detail"]["mensagem"] == (
        "Não dá para tirar Receber: 1 conta a receber usa categoria deste tipo."
    )
    # Mudar o nome e o efeito, sim; e o tipo continua "ambos".
    r = await client.patch(f"{TIPOS}/{inv['id']}", json={"nome": "Aplicação", "efeito": "aumenta"})
    assert (r.status_code, r.json()["aparece_em"]) == (200, "ambos")
    # Sem a conta a receber, sair de Receber pode.
    await db.execute(delete(FinanceiroConta).where(FinanceiroConta.tipo == "receber"))
    await db.commit()
    r = await client.patch(f"{TIPOS}/{inv['id']}", json={"aparece_em": "pagar"})
    assert (r.status_code, r.json()["aparece_em"]) == (200, "pagar")
    # O lado que o tipo do cadastro da carga não tinha: Despesa (pagar) → ambos passa.
    r = await client.patch(f"{TIPOS}/{tipos['despesa']}", json={"aparece_em": "ambos"})
    assert r.status_code == 200


# ============================================================== 3. a tela de antes continua


async def test_tela_de_antes_parent_id_e_tipo_continuam(client, db, make_user, auth_as):
    """A tela de hoje (até a M-1116) manda `parent_id` (uma categoria) e `tipo` (a lista fixa): o
    grupo de mesmo nome (criado se faltar) e o tipo de mesmo "Aparece em"; a saída mantém os
    campos de antes."""
    await _admin(make_user, auth_as)
    tipos = await _tipos_da_carga(db)
    compras = (
        await client.post(CATEGORIAS, json={"nome": "Compras", "tipo": "fora_resultado"})
    ).json()
    assert (compras["tipo_id"], compras["tipo"]) == (tipos["fora_resultado"], "fora_resultado")
    y = (
        await client.post(
            CATEGORIAS, json={"nome": "Y", "tipo": "fora_resultado", "parent_id": compras["id"]}
        )
    ).json()
    grupos = (await client.get(GRUPOS)).json()
    assert [(g["id"], g["nome"]) for g in grupos] == [(y["grupo_id"], "Compras")]
    assert (y["parent_id"], y["grupo"]) == (compras["id"], "Compras")
    # Outra no mesmo grupo: o mesmo grupo (não cria outro).
    bras = (
        await client.post(
            CATEGORIAS, json={"nome": "BRAS", "tipo": "fora_resultado", "parent_id": compras["id"]}
        )
    ).json()
    assert bras["grupo_id"] == y["grupo_id"] and len((await client.get(GRUPOS)).json()) == 1
    # O `filhas` de antes: quantas estão no grupo de mesmo nome.
    lista = {c["nome"]: c for c in (await client.get(CATEGORIAS)).json()}
    assert (lista["Compras"]["filhas"], lista["Y"]["filhas"]) == (2, 0)
    # O tipo pela lista fixa: o que a categoria tem, se bater; senão o do mesmo "Aparece em".
    r = await client.patch(f"{CATEGORIAS}/{y['id']}", json={"tipo": "despesa"})
    assert (r.json()["tipo_id"], r.json()["tipo"]) == (tipos["despesa"], "despesa")
    outro = (
        await client.post(
            TIPOS, json={"nome": "Aplicação", "aparece_em": "ambos", "efeito": "nao_entra"}
        )
    ).json()
    await client.patch(f"{CATEGORIAS}/{y['id']}", json={"tipo_id": outro["id"]})
    r = await client.patch(f"{CATEGORIAS}/{y['id']}", json={"tipo": "fora_resultado"})
    assert r.json()["tipo_id"] == outro["id"]  # já é de "ambos": fica
    # Sem tipo nenhum daquele "Aparece em": recusa.
    await db.execute(
        delete(FinanceiroCategoriaTipo).where(FinanceiroCategoriaTipo.id == tipos["receita"])
    )
    await db.commit()
    r = await client.post(CATEGORIAS, json={"nome": "Venda", "tipo": "receita"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "tipo_nao_encontrado")


# ============================================================== 4. permissão, Histórico e Gerente


async def test_so_administrador(client, make_user, auth_as):
    tudo = {"view": True, "edit": True, "delete": True}
    reqs = []
    for rota in (GRUPOS, TIPOS):
        reqs += [
            ("GET", rota, None),
            ("POST", rota, {"nome": "Z", "aparece_em": "pagar", "efeito": "diminui"}),
            ("PATCH", f"{rota}/{uuid4()}", {"nome": "Z"}),
            ("DELETE", f"{rota}/{uuid4()}", None),
            ("POST", f"{rota}/excluir-varios", {"ids": [str(uuid4())]}),
        ]
    auth_as(
        await make_user(
            role=UserRole.USER,
            permissions={"cadastro": tudo, "financeiro_pagar": tudo, "financeiro_receber": tudo},
        )
    )
    for metodo, url, corpo in reqs:
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", (metodo, url)
    await _admin(make_user, auth_as)
    for rota in (GRUPOS, TIPOS):
        assert (await client.get(rota)).status_code == 200


async def test_historico_por_acao_e_pelo_gatilho(client, db, make_user):
    assert nomes.tela_da_api(GRUPOS) == "Cadastros › Financeiro › Contas › Grupo"
    assert nomes.tela_da_api(f"{TIPOS}/excluir-varios") == "Cadastros › Financeiro › Contas › Tipo"
    assert nomes.TABELAS["financeiro_categoria_grupos"] == (
        "Grupo da categoria financeira (Cadastros › Financeiro)"
    )
    assert nomes.TABELAS["financeiro_categoria_tipos"] == (
        "Tipo da categoria financeira (Cadastros › Financeiro)"
    )
    assert nomes.nome_campo("aparece_em", "financeiro_categoria_tipos") == "Aparece em"
    assert nomes.nome_campo("efeito", "financeiro_categoria_tipos") == "Efeito no lucro"
    for tabela in ("financeiro_categoria_grupos", "financeiro_categoria_tipos"):
        assert not historico_sql.EXCLUIDAS.search(tabela)
    for rota, par, um, varios in (
        (GRUPOS, "grupo_id", "um grupo", "grupos"),
        (TIPOS, "tipo_id", "um tipo", "tipos"),
    ):
        assert nomes.FRASES[("POST", rota)] == f"cadastrou {um} de categoria financeira"
        assert (
            nomes.FRASES[("PATCH", f"{rota}/{{{par}}}")] == f"alterou {um} de categoria financeira"
        )
        assert (
            nomes.FRASES[("DELETE", f"{rota}/{{{par}}}")] == f"excluiu {um} de categoria financeira"
        )
        assert nomes.FRASES[("POST", f"{rota}/excluir-varios")] == (
            f"excluiu {varios} de categoria financeira (vários de uma vez)"
        )

    # Com o login de verdade: cada ação vira um evento com a frase e o antes/depois do gatilho; o
    # "só conferir" da lixeira não fica.
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN)
    token, _exp, _jti = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    g = (await client.post(GRUPOS, json={"nome": "Taxa"})).json()["id"]
    assert (await client.patch(f"{GRUPOS}/{g}", json={"ativo": False})).status_code == 200
    t = (
        await client.post(TIPOS, json={"nome": "Custo", "aparece_em": "pagar", "efeito": "diminui"})
    ).json()["id"]
    assert (await client.patch(f"{TIPOS}/{t}", json={"aparece_em": "ambos"})).status_code == 200
    r = await client.post(f"{GRUPOS}/excluir-varios", json={"ids": [g], "so_conferir": True})
    assert r.status_code == 200
    assert (await client.delete(f"{GRUPOS}/{g}")).status_code == 204
    assert (await client.post(f"{TIPOS}/excluir-varios", json={"ids": [t]})).status_code == 200
    await db.commit()
    eventos = (
        await db.execute(
            select(HistoricoEvento.acao, HistoricoEvento.tela, HistoricoEvento.ator_id).order_by(
                HistoricoEvento.id
            )
        )
    ).all()
    grupo, tipo = (
        "Cadastros › Financeiro › Contas › Grupo",
        "Cadastros › Financeiro › Contas › Tipo",
    )
    assert [(e[0], e[1], str(e[2])) for e in eventos] == [
        ("cadastrou um grupo de categoria financeira", grupo, str(eu.id)),
        ("alterou um grupo de categoria financeira", grupo, str(eu.id)),
        ("cadastrou um tipo de categoria financeira", tipo, str(eu.id)),
        ("alterou um tipo de categoria financeira", tipo, str(eu.id)),
        ("excluiu um grupo de categoria financeira", grupo, str(eu.id)),
        ("excluiu tipos de categoria financeira (vários de uma vez)", tipo, str(eu.id)),
    ]
    gravadas = (
        await db.execute(
            select(
                HistoricoAlteracao.tabela,
                HistoricoAlteracao.operacao,
                HistoricoAlteracao.antes,
                HistoricoAlteracao.depois,
            )
            .where(
                HistoricoAlteracao.tabela.in_(
                    ["financeiro_categoria_grupos", "financeiro_categoria_tipos"]
                )
            )
            .order_by(HistoricoAlteracao.id)
        )
    ).all()
    assert [(x[0][21:], x[1]) for x in gravadas] == [
        ("grupos", "I"),
        ("grupos", "U"),
        ("tipos", "I"),
        ("tipos", "U"),
        ("grupos", "D"),
        ("tipos", "D"),
    ]
    assert (gravadas[3][2]["aparece_em"], gravadas[3][3]["aparece_em"]) == ("pagar", "ambos")


SENHA = "t" * 64


@pytest.fixture
def redis_falso(monkeypatch):
    import app.redis_client as rc

    class _Falso:
        def __init__(self):
            self.usados: set[str] = set()

        async def set(self, chave, _valor, ex=None, nx=False):
            if chave in self.usados:
                return None
            self.usados.add(chave)
            return True

    monkeypatch.setattr(rc, "redis", _Falso())


@pytest_asyncio.fixture
async def gerentao(db, redis_falso):
    g = GerenteAgente(
        id=uuid4(),
        nome="Gerentão",
        areas=["vendas"],
        token_hash=hashlib.sha256(SENHA.encode()).hexdigest(),
        api_toda=True,
        last_used_at=datetime.now(UTC),
    )
    u = gerente_api.usuario_do_gerente(g)
    db.add(u)
    await db.flush()
    g.user_id = u.id
    db.add(g)
    await db.commit()
    return g


async def test_ia_do_gerente_le_inclui_com_aviso_e_nao_altera_nem_exclui(client, db, gerentao):
    for rota, par in ((GRUPOS, "grupo_id"), (TIPOS, "tipo_id")):
        for chave in (
            f"PATCH {rota}/{{{par}}}",
            f"DELETE {rota}/{{{par}}}",
            f"POST {rota}/excluir-varios",
        ):
            assert gerente_rotas.BLOQUEADAS[chave] == "dinheiro", chave
            assert chave not in gerente_rotas.CUIDADOS
        assert gerente_rotas.CUIDADOS[f"POST {rota}"][0] == "financeiro"
        assert f"GET {rota}" not in gerente_rotas.BLOQUEADAS

    grupo = FinanceiroCategoriaGrupo(nome="Taxa")
    tipo = FinanceiroCategoriaTipo(nome="Despesa", aparece_em="pagar", efeito="diminui")
    db.add_all([grupo, tipo])
    await db.commit()
    h = {"X-Gerente-Token": SENHA}
    for rota, linha, corpo_novo in (
        (GRUPOS, grupo, {"nome": "Seguros"}),
        (TIPOS, tipo, {"nome": "Receita", "aparece_em": "receber", "efeito": "aumenta"}),
    ):
        # Lê.
        r = await client.get(rota, headers=h)
        assert r.status_code == 200 and [x["nome"] for x in r.json()] == [linha.nome], r.text
        # Não altera nem exclui (nem pela lixeira).
        for metodo, url, corpo in (
            ("PATCH", f"{rota}/{linha.id}", {"ativo": False}),
            ("DELETE", f"{rota}/{linha.id}", None),
            ("POST", f"{rota}/excluir-varios", {"ids": [str(linha.id)]}),
        ):
            r = await client.request(metodo, url, headers=h, json=corpo)
            assert r.status_code == 403 and r.json()["detail"]["code"] == "so_o_eduardo", url
        assert gerente_regras.bloqueio("DELETE", f"{rota}/{linha.id}")
        # Inclui só depois do aviso e do código daquela ação.
        aviso = await client.post(rota, headers=h, json=corpo_novo)
        assert aviso.status_code == 428, aviso.text
        r = await client.post(
            rota,
            headers={
                **h,
                "X-Gerente-Confirma": aviso.json()["detail"]["confirmacao"],
                "X-Gerente-Motivo": quote("O Eduardo pediu no chat de hoje"),
            },
            json=corpo_novo,
        )
        assert r.status_code == 201, r.text
    db.expire_all()
    assert sorted(g.nome for g in (await db.scalars(select(FinanceiroCategoriaGrupo))).all()) == [
        "Seguros",
        "Taxa",
    ]
    assert sorted(t.nome for t in (await db.scalars(select(FinanceiroCategoriaTipo))).all()) == [
        "Despesa",
        "Receita",
    ]
