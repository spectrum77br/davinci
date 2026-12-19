"""M-1105 (Financeiro fase 3, 18/12/2026): a Regra de lançamento (`financeiro_juncoes`) e a Empresa
pagadora (Equipe, Tag de envio) e compradora (lote de Compras).

Cobre:
1. a migration 0703 num schema rascunho (carregada do arquivo): igual ao model (a tabela nova e o
   `company_id` das três), a carga (a regra de `configuracoes_seguras` campo a campo, as categorias
   pelo nome, a que não achou fica vazia sem erro), marcada "Sistema" no Histórico, não desce com
   dado novo, desce sem ele e sobe de novo; os CHECKs no banco;
2. GET /api/financeiro/juncoes: as 7, em A–Z; ler não grava;
3. PATCH /api/financeiro/juncoes/{chave}: grava só o que mudou; cada campo só onde a junção tem; a
   empresa, a categoria (inativa também; pagar despesa/fora, receber receita/fora), o centro e o
   parceiro (inativo também) precisam existir; a recusa não grava nada;
4. as rotas de regra de antes respondem igual e gravam na junção; sem a tabela, como antes;
5. só administrador (403 admin_only) e a IA do Gerente (lê; altera só com o aviso, nível
   "financeiro");
6. o Histórico (frase, tela, nomes, gatilho);
7. "em uso": a categoria, o centro, o parceiro e a empresa de uma regra não saem;
8. a Empresa pagadora da Equipe e da Tag de envio e a Empresa compradora do lote (travada com a
   conta lançada, como o Fornecedor; a lista GET /api/importacao/empresas com a permissão da
   Compras).
Só dados FALSOS; nada sai do DaVinci.
"""

# ruff: noqa: S608
from __future__ import annotations

import hashlib
import importlib.util
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import (
    Base,
    Company,
    ConfiguracaoSegura,
    Equipe,
    GerenteAgente,
    HistoricoAlteracao,
    HistoricoEvento,
    ImportLote,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoTagFornecedor,
    UserRole,
)
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import (
    FinanceiroAgente,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroConta,
)
from app.models.financeiro_juncoes import JUNCOES, FinanceiroJuncao
from app.routers import companies as companies_router
from app.security.jwt import issue_session_token
from app.services import financeiro_juncoes as svc
from app.services import gerente_api, gerente_regras, gerente_rotas
from app.services import produto_cadastros as cadastros_svc
from app.services.quem_fez import nome_do_usuario
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0703_financeiro_juncoes.py"
ROTA = "/api/financeiro/juncoes"
PREFIXO = "m1105 "
EM_AZ = ["Comissão", "Compras", "Conferência", "Devolução", "DUIMP", "Manutenção", "Reembolsos"]
CHAVES_REGRA = ("financeiro_regras:devolucao", "financeiro_regras:manutencao")
CHAVE_CONF = "financeiro_regras:conferencia"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0703_m1105", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    # A regra aponta (RESTRICT) para a categoria, o centro, o parceiro e a empresa: sai antes.
    await db.execute(delete(FinanceiroJuncao))
    await db.execute(delete(FinanceiroConta))
    await db.execute(
        delete(ConfiguracaoSegura).where(ConfiguracaoSegura.chave.like("financeiro_regras:%"))
    )
    teste = FinanceiroCategoria.nome.startswith(PREFIXO)
    await db.execute(
        delete(FinanceiroCategoria).where(teste, FinanceiroCategoria.grupo_id.is_not(None))
    )
    await db.execute(delete(FinanceiroCategoria).where(teste))
    await db.execute(
        delete(FinanceiroCategoriaGrupo).where(FinanceiroCategoriaGrupo.nome.startswith(PREFIXO))
    )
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


async def _cat(db: AsyncSession, nome: str, tipo: str = "despesa", **mais) -> FinanceiroCategoria:
    # M-1115: o tipo é o do cadastro (o da carga para o tipo da lista fixa de antes).
    return FinanceiroCategoria(
        nome=f"{PREFIXO}{nome}", tipo_id=await cat_apoio.tipo_id(db, tipo), **mais
    )


@pytest_asyncio.fixture
async def cena(db: AsyncSession) -> dict:
    """Duas empresas, categorias (grupo, despesa, receita, fora, inativa), um centro e parceiros."""
    um = Company(razao_social="EMPRESA FALSA UM LTDA", apelido=f"falsa-um-{uuid4().hex[:4]}")
    dois = Company(razao_social="EMPRESA FALSA DOIS LTDA", apelido=f"Alfa-{uuid4().hex[:4]}")
    db.add_all([um, dois])
    grupo = await _cat(db, "Compras")
    receita = await _cat(db, "Vendas", "receita")
    fora = await _cat(db, "Fora", "fora_resultado")
    inativa = await _cat(db, "Antiga", ativa=False)
    db.add_all([grupo, receita, fora, inativa])
    await db.flush()
    # M-1115: o grupo é o cadastro do Grupo, com o nome da categoria que era o grupo.
    importado = await _cat(db, "IMPORTADO", grupo_id=await cat_apoio.grupo_id(db, grupo.nome))
    centro = CentroCusto(nome=f"Centro M1105 {uuid4().hex[:4]}")
    alfa = FinanceiroAgente(nome="Parceiro Alfa")
    gama = FinanceiroAgente(nome="Parceiro Gama", ativo=False)
    db.add_all([importado, centro, alfa, gama])
    await db.commit()
    # Só os ids e os nomes (a instância expira no rollback de quem testa a recusa do banco).
    objetos = {
        "um": um,
        "dois": dois,
        "grupo": grupo,
        "importado": importado,
        "receita": receita,
        "fora": fora,
        "inativa": inativa,
        "centro": centro,
        "alfa": alfa,
        "gama": gama,
    }
    return {
        **{k: o.id for k, o in objetos.items()},
        "apelido_um": um.apelido,
        "apelido_dois": dois.apelido,
        "centro_nome": centro.nome,
    }


async def _lista(client) -> dict[str, dict]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return {j["chave"]: j for j in r.json()}


async def _patch(client, chave: str, corpo: dict, status: int = 200):
    r = await client.patch(f"{ROTA}/{chave}", json=corpo)
    assert r.status_code == status, r.text
    return r.json()


async def _linha(db: AsyncSession, chave: str) -> FinanceiroJuncao | None:
    return await db.get(FinanceiroJuncao, chave, populate_existing=True)


async def _versao(db: AsyncSession, chave: str) -> str | None:
    """Muda a cada UPDATE da linha: igual = nada foi gravado."""
    return await db.scalar(
        text("SELECT xmin::text FROM financeiro_juncoes WHERE chave = :c"), {"c": chave}
    )


# ============================================================== 1. a migration 0703


def test_0703_na_corrente_e_as_juncoes_iguais_ao_model():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0703_financeiro_juncoes",
        "0702_financeiro_contas_campos",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma corrente só: depois desta vem só a 0704 (origem_id das contas, M-1107).
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert sorted(script.get_revision("0703_financeiro_juncoes").nextrev) == [
        "0704_financeiro_contas_origem_id"
    ]
    assert mod.JUNCOES == JUNCOES
    assert list(JUNCOES) == sorted(JUNCOES)
    # A regra da carga: campo a campo; o torto fica no padrão; a Conferência como está.
    assert mod.regra_da_carga("devolucao", None) == {"valor_pedido": "12.00"}
    assert mod.regra_da_carga("devolucao", {"valor_pedido": 13.5, "outro": 1}) == {
        "valor_pedido": "13.50"
    }
    assert mod.regra_da_carga(
        "manutencao", {"prazo_dias": 15.0, "no_prazo": "abc", "fora_prazo": True}
    ) == {"prazo_dias": 15, "no_prazo": "10.00", "fora_prazo": "10.00"}
    assert mod.regra_da_carga("manutencao", {"prazo_dias": 0, "no_prazo": "0"}) == {
        "prazo_dias": 30,
        "no_prazo": "0.00",
        "fora_prazo": "10.00",
    }
    assert mod.regra_da_carga("conferencia", {".pi": 4.5}) == {".pi": 4.5}
    assert mod.regra_da_carga("conferencia", None) == {}
    for chave in ("comissao", "compras", "duimp", "reembolsos"):
        assert mod.regra_da_carga(chave, {"x": 1}) == {}


async def _catalogo(db: AsyncSession, schema: str, tabela: str, coluna: str | None = None) -> dict:
    """Colunas, chaves/CHECKs e índices da tabela (só os da `coluna`, se dada)."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": tabela}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            p,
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
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            p,
        )
    ).all()
    saida = {
        "colunas": [(r[0], r[1], r[2], limpo(r[3])) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }
    if coluna is None:
        return saida
    return {
        "colunas": [c for c in saida["colunas"] if c[0] == coluna],
        "constraints": [c for c in saida["constraints"] if coluna in c[0]],
        "indices": [c for c in saida["indices"] if coluna in c[0]],
    }


COM_EMPRESA = ("equipes", "produto_tag_fornecedores", "import_lotes")


async def _rascunho(db: AsyncSession, modelo: str, r: str) -> dict[str, UUID]:
    """O banco de antes da 0703: as tabelas que ela lê ou para onde aponta (cópias das do model) e
    as três que ganham a empresa (só a chave). Devolve os ids das categorias."""
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in (
        "historico_alteracao",
        "historico_evento",
        "companies",
        "centros_custo",
        "financeiro_agentes",
        "financeiro_categorias",
        "configuracoes_seguras",
    ):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    # M-1115: a categoria como era antes da 0711 (o grupo = outra categoria, o tipo da lista fixa).
    await cat_apoio.categorias_de_antes_da_0711(db, r)
    for comando in (
        f'CREATE TABLE "{r}".equipes (id int PRIMARY KEY)',
        f'CREATE TABLE "{r}".produto_tag_fornecedores (produto_cadastro_id uuid PRIMARY KEY)',
        f'CREATE TABLE "{r}".import_lotes (id uuid PRIMARY KEY)',
        f'INSERT INTO "{r}".equipes VALUES (101)',
        f"INSERT INTO \"{r}\".produto_tag_fornecedores VALUES ('{uuid4()}')",
        f"INSERT INTO \"{r}\".import_lotes VALUES ('{uuid4()}')",
    ):
        await db.execute(text(comando))
    # As regras guardadas de hoje (a torta fica no padrão) e uma chave que não é de regra.
    for chave, detalhe in (
        ("financeiro_regras:devolucao", {"valor_pedido": "13.50"}),
        ("financeiro_regras:manutencao", {"prazo_dias": 15, "no_prazo": "abc", "fora_prazo": 7}),
        ("financeiro_regras:conferencia", {".pi": 4.5, ".cd": 3}),
        ("consorcio_imposto", {"pct": 6}),
    ):
        await db.execute(
            text(
                f'INSERT INTO "{r}".configuracoes_seguras (chave, valor, detalhe) '
                "VALUES (:c, '', CAST(:d AS jsonb))"
            ),
            {"c": chave, "d": json.dumps(detalhe)},
        )
    # As categorias (sem maiúscula no nome do grupo): falta PGTO (Devolução) e Vendas em
    # marketplace (Reembolsos, receber); "Conserto" de dentro de um grupo não vale, e o IMPORTADO
    # sem grupo também não.
    ids = {
        n: uuid4()
        for n in (
            "bon",
            "compras",
            "imp",
            "imp_solto",
            "folha",
            "envios",
            "conserto",
            "conserto_folha",
            "reemb",
        )
    }
    for chave, nome, pai, tipo in (
        ("bon", "Bonificação", None, "despesa"),
        ("compras", "compras", None, "despesa"),
        ("imp", "Importado", "compras", "despesa"),
        ("imp_solto", "IMPORTADO", None, "despesa"),
        ("folha", "Folha", None, "despesa"),
        ("envios", "ENVIOS", "folha", "despesa"),
        ("conserto", "Conserto", None, "despesa"),
        ("conserto_folha", "Conserto", "folha", "despesa"),
        ("reemb", "Reembolso Cliente", None, "despesa"),
    ):
        await db.execute(
            text(
                f'INSERT INTO "{r}".financeiro_categorias (id, nome, tipo, parent_id) '
                "VALUES (:i, :n, :t, :p)"
            ),
            {"i": ids[chave], "n": nome, "t": tipo, "p": ids[pai] if pai else None},
        )
    await db.commit()
    return ids


def _rodar(mod, passo: str):
    def _fazer(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    return _fazer


async def test_0703_sobe_igual_ao_model_carrega_marca_sistema_e_desce(db: AsyncSession, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0703"
    ids = await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    try:
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert (
            "[0703] 7 regras de lançamento criadas; categoria não achada em: devolucao, reembolsos"
            in capsys.readouterr().out
        )

        # A estrutura: igual à do model.
        feito = await _catalogo(db, r, "financeiro_juncoes")
        assert feito["colunas"], "a migration não criou a tabela"
        assert feito == await _catalogo(db, modelo, "financeiro_juncoes")
        fks = {c[0]: c[2] for c in feito["constraints"] if c[1] == "f"}
        assert fks == {
            "fk_financeiro_juncoes_categoria_id_financeiro_categorias": (
                "FOREIGN KEY (categoria_id) REFERENCES financeiro_categorias(id) ON DELETE RESTRICT"
            ),
            # O nome passa de 63 letras: o Postgres guarda cortado (igual no model e aqui).
            "fk_financeiro_juncoes_categoria_receber_id_financeiro_c_70ae": (
                "FOREIGN KEY (categoria_receber_id) REFERENCES financeiro_categorias(id) "
                "ON DELETE RESTRICT"
            ),
            "fk_financeiro_juncoes_centro_custo_id_centros_custo": (
                "FOREIGN KEY (centro_custo_id) REFERENCES centros_custo(id) ON DELETE RESTRICT"
            ),
            "fk_financeiro_juncoes_empresa_padrao_id_companies": (
                "FOREIGN KEY (empresa_padrao_id) REFERENCES companies(id) ON DELETE RESTRICT"
            ),
            "fk_financeiro_juncoes_parceiro_id_financeiro_agentes": (
                "FOREIGN KEY (parceiro_id) REFERENCES financeiro_agentes(id) ON DELETE RESTRICT"
            ),
        }
        for tabela in COM_EMPRESA:
            nova = await _catalogo(db, r, tabela, "company_id")
            assert nova == await _catalogo(db, modelo, tabela, "company_id"), tabela
            assert nova["colunas"] == [("company_id", "uuid", "YES", None)]
            assert [c[2] for c in nova["constraints"]] == [
                "FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE RESTRICT"
            ]
            assert len(nova["indices"]) == 1
            # Nenhum UPDATE: ficam vazias.
            assert (
                await db.scalar(
                    text(f'SELECT count(*) FROM "{r}".{tabela} WHERE company_id IS NOT NULL')
                )
                == 0
            )
        gatilho = await db.scalar(
            text(
                "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s "
                "AND c.relname = 'financeiro_juncoes' AND t.tgname = 'historico_captura'"
            ),
            {"s": r},
        )
        assert gatilho == 1

        # A carga.
        linhas = {
            x[0]: x[1:]
            for x in (
                await db.execute(
                    text(
                        "SELECT chave, nome, regra, empresa_origem, categoria_id, "
                        "categoria_receber_id, empresa_padrao_id, centro_custo_id, parceiro_id, "
                        f'atualizado_por FROM "{r}".financeiro_juncoes'
                    )
                )
            ).all()
        }
        assert linhas == {
            "comissao": ("Comissão", {}, "equipe", ids["bon"], None, None, None, None, None),
            "compras": ("Compras", {}, "lote", ids["imp"], None, None, None, None, None),
            "conferencia": (
                "Conferência",
                {".pi": 4.5, ".cd": 3},
                "tag",
                ids["envios"],
                None,
                None,
                None,
                None,
                None,
            ),
            "devolucao": (
                "Devolução",
                {"valor_pedido": "13.50"},
                "escolher",
                None,
                None,
                None,
                None,
                None,
                None,
            ),
            "duimp": ("DUIMP", {}, "lote", ids["imp"], None, None, None, None, None),
            "manutencao": (
                "Manutenção",
                {"prazo_dias": 15, "no_prazo": "10.00", "fora_prazo": "7.00"},
                "escolher",
                ids["conserto"],
                None,
                None,
                None,
                None,
                None,
            ),
            "reembolsos": (
                "Reembolsos",
                {},
                "loja_do_pedido",
                ids["reemb"],
                None,
                None,
                None,
                None,
                None,
            ),
        }
        # configuracoes_seguras fica como está.
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".configuracoes_seguras')) == 4

        # O Histórico: as 7 linhas pelo gatilho e UM evento "Sistema" com elas.
        evento = (
            await db.execute(
                text(
                    "SELECT req_id, ator_id, ator_nome, via, rota, tela, acao, n_alteracoes, "
                    f'itens_texto FROM "{r}".historico_evento'
                )
            )
        ).one()
        assert evento[1:] == (
            None,
            "Sistema",
            "sistema",
            "/api/financeiro/juncoes",
            "Cadastros › Financeiro › Regra de lançamento",
            "criou as 7 regras de lançamento (migração 0703)",
            7,
            "7 regras de lançamento",
        )
        alteracoes = (
            await db.execute(
                text(
                    f'SELECT tabela, operacao, rotulo FROM "{r}".historico_alteracao '
                    "WHERE req_id = :req ORDER BY rotulo"
                ),
                {"req": evento[0]},
            )
        ).all()
        assert sorted(tuple(a) for a in alteracoes) == sorted(
            ("financeiro_juncoes", "I", n) for n, _o in JUNCOES.values()
        )
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # Não desce com dado gravado depois da carga (nada muda).
        empresa = Company(razao_social="EMPRESA FALSA LTDA", apelido=f"falsa-{uuid4().hex[:4]}")
        db.add(empresa)
        await db.commit()
        empresa_id = empresa.id
        await db.execute(
            text(f'INSERT INTO "{r}".companies SELECT * FROM "{modelo}".companies WHERE id = :i'),
            {"i": empresa_id},
        )
        for comando, desfazer, motivo in (
            (
                f"UPDATE \"{r}\".financeiro_juncoes SET atualizado_por = 'x' "
                "WHERE chave = 'compras'",
                f'UPDATE "{r}".financeiro_juncoes SET atualizado_por = NULL',
                "1 regra(s) de lançamento gravada(s) depois da carga",
            ),
            (
                f'UPDATE "{r}".equipes SET company_id = :e',
                f'UPDATE "{r}".equipes SET company_id = NULL',
                "1 linha(s) de equipes com empresa",
            ),
            (
                f'UPDATE "{r}".import_lotes SET company_id = :e',
                f'UPDATE "{r}".import_lotes SET company_id = NULL',
                "1 linha(s) de import_lotes com empresa",
            ),
            (
                f'UPDATE "{r}".produto_tag_fornecedores SET company_id = :e',
                f'UPDATE "{r}".produto_tag_fornecedores SET company_id = NULL',
                "1 linha(s) de produto_tag_fornecedores com empresa",
            ),
        ):
            await db.execute(text(comando), {"e": empresa_id} if ":e" in comando else {})
            await db.commit()
            with pytest.raises(RuntimeError, match=r"\[0703\] não desce") as erro:
                await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
            assert motivo in str(erro.value)
            await db.rollback()
            assert (await _catalogo(db, r, "financeiro_juncoes"))["colunas"]
            await db.execute(text(desfazer))
            await db.commit()

        # Sem dado novo, desce: a tabela e as três colunas saem; e sobe de novo.
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        assert (await _catalogo(db, r, "financeiro_juncoes"))["colunas"] == []
        for tabela in COM_EMPRESA:
            assert (await _catalogo(db, r, tabela, "company_id"))["colunas"] == []
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".financeiro_juncoes')) == 7
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.execute(delete(Company).where(Company.razao_social == "EMPRESA FALSA LTDA"))
        await db.commit()


async def test_os_checks_no_banco(db: AsyncSession, cena):
    """O par chave × empresa_origem é fixo; a empresa só na Devolução e na Manutenção, a categoria
    de receber só nos Reembolsos, o parceiro só na DUIMP; a regra é um objeto."""
    ruins = (
        {"chave": "outra", "nome": "Outra", "empresa_origem": "lote"},
        {"chave": "compras", "nome": "Compras", "empresa_origem": "equipe"},
        {"chave": "compras", "nome": "Compras", "empresa_origem": "lote", "parceiro_id": "alfa"},
        {
            "chave": "comissao",
            "nome": "Comissão",
            "empresa_origem": "equipe",
            "empresa_padrao_id": "um",
        },
        {
            "chave": "duimp",
            "nome": "DUIMP",
            "empresa_origem": "lote",
            "categoria_receber_id": "receita",
        },
        {"chave": "devolucao", "nome": "Devolução", "empresa_origem": "escolher", "regra": [1]},
    )
    for ruim in ruins:
        dados = {k: (cena[v] if k.endswith("_id") else v) for k, v in ruim.items()}
        db.add(FinanceiroJuncao(**dados))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()
    bons = (
        FinanceiroJuncao(
            chave="devolucao",
            nome="Devolução",
            empresa_origem="escolher",
            empresa_padrao_id=cena["um"],
        ),
        FinanceiroJuncao(
            chave="reembolsos",
            nome="Reembolsos",
            empresa_origem="loja_do_pedido",
            categoria_receber_id=cena["receita"],
        ),
        FinanceiroJuncao(
            chave="duimp", nome="DUIMP", empresa_origem="lote", parceiro_id=cena["alfa"]
        ),
    )
    db.add_all(bons)
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 3


# ============================================================== 2 e 3. as rotas


async def test_lista_as_7_em_az_e_ler_nao_grava(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert [j["nome"] for j in corpo] == EM_AZ
    por = {j["chave"]: j for j in corpo}
    assert {c: j["empresa_origem"] for c, j in por.items()} == {
        c: o for c, (_n, o) in JUNCOES.items()
    }
    # Sem nada gravado: a regra que vale hoje (os padrões; o dinheiro como número).
    assert por["devolucao"]["regra"] == {"valor_pedido": 12.0}
    assert por["manutencao"]["regra"] == {"prazo_dias": 30, "no_prazo": 10.0, "fora_prazo": 10.0}
    assert por["conferencia"]["regra"] == {}
    for chave in ("comissao", "compras", "duimp", "reembolsos"):
        assert por[chave]["regra"] == {}
    campos = (
        "empresa_padrao_id",
        "empresa_padrao",
        "categoria_id",
        "categoria",
        "categoria_receber_id",
        "categoria_receber",
        "centro_custo_id",
        "centro_custo",
        "parceiro_id",
        "parceiro",
        "atualizado_por",
    )
    assert all(j[c] is None for j in corpo for c in campos)
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 0


async def test_editar_grava_so_o_que_mudou_e_cada_campo_onde_vale(
    client, db, make_user, auth_as, cena
):
    admin = await _admin(make_user, auth_as)
    # A regra do valor (inteira) e a empresa para escolher, na Devolução.
    j = await _patch(
        client, "devolucao", {"regra": {"valor_pedido": 13.5}, "empresa_padrao_id": str(cena["um"])}
    )
    assert (j["chave"], j["nome"], j["regra"]) == ("devolucao", "Devolução", {"valor_pedido": 13.5})
    assert (j["empresa_padrao_id"], j["empresa_padrao"]) == (str(cena["um"]), cena["apelido_um"])
    assert j["atualizado_por"] == nome_do_usuario(admin)
    linha = await _linha(db, "devolucao")
    assert (linha.regra, linha.empresa_padrao_id) == ({"valor_pedido": "13.50"}, cena["um"])
    # A mesma coisa de novo não grava; ausente não mexe.
    antes = await _versao(db, "devolucao")
    for corpo in ({}, {"regra": {"valor_pedido": "13.50"}}, {"empresa_padrao_id": str(cena["um"])}):
        await _patch(client, "devolucao", corpo)
    assert await _versao(db, "devolucao") == antes
    # null tira.
    j = await _patch(client, "devolucao", {"empresa_padrao_id": None})
    assert (j["empresa_padrao_id"], j["regra"]) == (None, {"valor_pedido": 13.5})

    # A Manutenção: os três campos; R$ 0 vale (limites de hoje).
    j = await _patch(
        client, "manutencao", {"regra": {"prazo_dias": 15, "no_prazo": 0, "fora_prazo": "7.25"}}
    )
    assert j["regra"] == {"prazo_dias": 15, "no_prazo": 0.0, "fora_prazo": 7.25}

    # A Conferência: o valor por armazém, inteiro (vazio tira o armazém).
    j = await _patch(client, "conferencia", {"regra": {".pi": "4,50", ".cd": 3, ".sp": None}})
    assert j["regra"] == {".cd": 3.0, ".pi": 4.5}
    j = await _patch(
        client, "conferencia", {"regra": {".cd": 3}, "centro_custo_id": str(cena["centro"])}
    )
    assert (j["regra"], j["centro_custo"]) == ({".cd": 3.0}, cena["centro_nome"])

    # A categoria (de grupo, "Grupo › Nome"; a inativa também vale) e o centro.
    j = await _patch(client, "compras", {"categoria_id": str(cena["importado"])})
    assert j["categoria"] == f"{PREFIXO}Compras › {PREFIXO}IMPORTADO"
    j = await _patch(client, "comissao", {"categoria_id": str(cena["inativa"])})
    assert j["categoria"] == f"{PREFIXO}Antiga"
    j = await _patch(client, "comissao", {"categoria_id": str(cena["fora"])})
    assert j["categoria_id"] == str(cena["fora"])
    # Reembolsos: a de pagar e a de receber.
    j = await _patch(
        client,
        "reembolsos",
        {"categoria_id": str(cena["grupo"]), "categoria_receber_id": str(cena["receita"])},
    )
    assert (j["categoria"], j["categoria_receber"]) == (f"{PREFIXO}Compras", f"{PREFIXO}Vendas")
    # DUIMP: o parceiro (o inativo também vale; só o nome sai).
    j = await _patch(client, "duimp", {"parceiro_id": str(cena["gama"])})
    assert (j["parceiro_id"], j["parceiro"]) == (str(cena["gama"]), "Parceiro Gama")
    assert set(j) == set(svc.JuncaoOut.model_fields)

    lista = await _lista(client)
    assert list(lista) == [
        "comissao",
        "compras",
        "conferencia",
        "devolucao",
        "duimp",
        "manutencao",
        "reembolsos",
    ]
    assert lista["duimp"]["parceiro"] == "Parceiro Gama"
    assert lista["compras"]["atualizado_por"] == nome_do_usuario(admin)


@pytest.mark.parametrize(
    ("chave", "corpo", "codigo", "mensagem"),
    [
        (
            "comissao",
            {"regra": {}},
            "campo_fora_da_juncao",
            "A junção Comissão não tem regra do valor.",
        ),
        (
            "reembolsos",
            {"empresa_padrao_id": None},
            "campo_fora_da_juncao",
            "A junção Reembolsos não tem empresa para escolher.",
        ),
        (
            "compras",
            {"categoria_receber_id": None},
            "campo_fora_da_juncao",
            "A junção Compras não tem categoria de receber.",
        ),
        (
            "compras",
            {"parceiro_id": None},
            "campo_fora_da_juncao",
            "A junção Compras não tem parceiro.",
        ),
        (
            "manutencao",
            {"regra": {"prazo_dias": 0, "no_prazo": 1, "fora_prazo": 1}},
            "regra_invalida",
            "Prazo (dias): digite um número inteiro de 1 a 3650.",
        ),
        (
            "manutencao",
            {"regra": {"prazo_dias": 5}},
            "regra_invalida",
            "Preencha: No prazo, Fora do prazo.",
        ),
        (
            "devolucao",
            {"regra": {"valor_pedido": -1}},
            "regra_invalida",
            "Valor por pedido: digite um valor em R$, zero ou mais.",
        ),
        (
            "devolucao",
            {"regra": {"valor_pedido": 1, "x": 2}},
            "regra_invalida",
            "Campo que não é desta regra: x.",
        ),
        (
            "conferencia",
            {"regra": {".pi": 0}},
            "regra_invalida",
            "Valor de envio inválido: use um valor maior que zero, com até 2 casas.",
        ),
        ("conferencia", {"regra": [1]}, "regra_invalida", "Mande os valores de envio por armazém."),
        (
            "devolucao",
            {"empresa_padrao_id": "NOVO"},
            "empresa_invalida",
            "Empresa não encontrada. Atualize e escolha de novo.",
        ),
        (
            "compras",
            {"categoria_id": "NOVO"},
            "categoria_invalida",
            "Categoria não encontrada. Atualize e escolha de novo.",
        ),
        (
            "compras",
            {"categoria_id": "receita"},
            "categoria_outro_tipo",
            "Na conta a pagar, escolha uma categoria de despesa ou fora do resultado.",
        ),
        (
            "reembolsos",
            {"categoria_receber_id": "grupo"},
            "categoria_outro_tipo",
            "Na conta a receber, escolha uma categoria de receita ou fora do resultado.",
        ),
        (
            "comissao",
            {"centro_custo_id": "NOVO"},
            "centro_invalido",
            "Centro de custo não encontrado. Atualize e escolha de novo.",
        ),
        ("duimp", {"parceiro_id": "NOVO"}, "agente_invalido", None),
    ],
)
async def test_recusas_nao_gravam_nada(
    client, db, make_user, auth_as, cena, chave, corpo, codigo, mensagem
):
    await _admin(make_user, auth_as)
    ids = {**{k: str(v) for k, v in cena.items()}, "NOVO": str(uuid4())}
    corpo = {k: ids.get(v, v) if isinstance(v, str) else v for k, v in corpo.items()}
    # Junto vai um campo bom (o centro, que vale em todas): também não grava.
    r = await client.patch(
        f"{ROTA}/{chave}", json={"centro_custo_id": str(cena["centro"]), **corpo}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == codigo
    if mensagem:
        assert r.json()["detail"]["mensagem"] == mensagem
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 0


async def test_juncao_que_nao_existe_e_campo_a_mais(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    r = await client.patch(f"{ROTA}/frete", json={})
    assert (r.status_code, r.json()["detail"]) == (
        404,
        {"code": "juncao_nao_encontrada", "mensagem": "Regra de lançamento não encontrada."},
    )
    for corpo in ({"nome": "Outro"}, {"empresa_origem": "escolher"}, {"atualizado_por": "x"}):
        assert (await client.patch(f"{ROTA}/compras", json=corpo)).status_code == 422


# ============================================================== 4. as rotas de antes


async def test_as_rotas_de_regra_de_antes_gravam_na_juncao(client, db, make_user, auth_as):
    admin = await _admin(make_user, auth_as)
    r = await client.get("/api/financeiro/regras/devolucao")
    assert r.json() == {"tabela": "devolucao", "regra": {"valor_pedido": 12.0}}
    r = await client.put("/api/financeiro/regras/devolucao", json={"valor_pedido": 11})
    assert r.status_code == 200 and r.json() == {
        "tabela": "devolucao",
        "regra": {"valor_pedido": 11.0},
    }
    linha = await _linha(db, "devolucao")
    assert (linha.regra, linha.atualizado_por) == (
        {"valor_pedido": "11.00"},
        nome_do_usuario(admin),
    )
    assert await db.get(ConfiguracaoSegura, "financeiro_regras:devolucao") is None
    assert (await _lista(client))["devolucao"]["regra"] == {"valor_pedido": 11.0}
    # E o contrário: o que a Regra de lançamento grava, a janela de antes lê.
    await _patch(
        client, "manutencao", {"regra": {"prazo_dias": 20, "no_prazo": 5, "fora_prazo": 2}}
    )
    r = await client.get("/api/financeiro/regras/manutencao")
    assert r.json()["regra"] == {"prazo_dias": 20, "no_prazo": 5.0, "fora_prazo": 2.0}

    # A Conferência (a janela dela grava por cima, por armazém).
    url = "/api/estoque/conferencia/financeiro/regra"
    r = await client.put(url, json={"valores_envio": {".pi": "4,50"}})
    assert r.status_code == 200 and r.json() == {"valores_envio": {".pi": 4.5}}
    r = await client.put(url, json={"valores_envio": {".cd": 3}})
    assert r.json() == {"valores_envio": {".cd": 3.0, ".pi": 4.5}}
    assert (await _linha(db, "conferencia")).regra == {".cd": 3.0, ".pi": 4.5}
    assert (await _lista(client))["conferencia"]["regra"] == {".cd": 3.0, ".pi": 4.5}
    await _patch(client, "conferencia", {"regra": {".sp": 2}})
    assert (await client.get(url)).json() == {"valores_envio": {".sp": 2.0}}
    assert await db.get(ConfiguracaoSegura, CHAVE_CONF) is None


@pytest_asyncio.fixture
async def sem_tabela(db):
    """O banco antes da migration 0703: a tabela sai do caminho e volta no fim."""
    tabela = f'"{Base.metadata.schema}".financeiro_juncoes'
    await db.execute(text(f"ALTER TABLE {tabela} RENAME TO financeiro_juncoes_fora"))
    await db.commit()
    yield
    await db.rollback()
    await db.execute(text(f"ALTER TABLE {tabela}_fora RENAME TO financeiro_juncoes"))
    await db.commit()


async def test_sem_a_tabela_as_rotas_de_antes_como_antes(
    client, db, make_user, auth_as, sem_tabela
):
    admin = await _admin(make_user, auth_as)
    r = await client.put("/api/financeiro/regras/devolucao", json={"valor_pedido": 11})
    assert r.status_code == 200, r.text
    row = await db.get(ConfiguracaoSegura, "financeiro_regras:devolucao", populate_existing=True)
    assert (row.detalhe, row.atualizado_por) == ({"valor_pedido": "11.00"}, nome_do_usuario(admin))
    assert (await client.get("/api/financeiro/regras/devolucao")).json()["regra"] == {
        "valor_pedido": 11.0
    }
    url = "/api/estoque/conferencia/financeiro/regra"
    assert (await client.put(url, json={"valores_envio": {".pi": 4.5}})).status_code == 200
    assert (await client.get(url)).json() == {"valores_envio": {".pi": 4.5}}
    row = await db.get(ConfiguracaoSegura, CHAVE_CONF, populate_existing=True)
    assert row.detalhe == {".pi": 4.5}
    # Nada mais conta a regra como "em uso" sem a tabela.
    from app.services import financeiro_agentes, financeiro_categorias

    assert await financeiro_categorias.juncoes_de(db, uuid4()) == 0
    assert await financeiro_agentes.juncoes_do_agente(db, uuid4()) == 0


# ============================================================== 5. quem pode


async def test_so_administrador(client, make_user, auth_as):
    tudo = {"view": True, "edit": True, "delete": True}
    for permissoes in (
        {"cadastro": tudo, "cadastro_produtos": tudo, "empresa": tudo},
        {"financeiro_pagar": tudo, "financeiro_receber": tudo, "importacao": tudo},
    ):
        auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
        for metodo, url, corpo in (
            ("GET", ROTA, None),
            ("PATCH", f"{ROTA}/devolucao", {"regra": {"valor_pedido": 1}}),
        ):
            r = await client.request(metodo, url, json=corpo)
            assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", (
                permissoes,
                metodo,
            )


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


async def test_ia_do_gerente_le_e_altera_so_com_o_aviso(client, db, gerentao):
    patch = "PATCH /api/financeiro/juncoes/{chave}"
    nivel, aviso_texto = gerente_rotas.CUIDADOS[patch]
    assert nivel == "financeiro"
    assert "GET /api/financeiro/juncoes" in aviso_texto and "anote como estava" in aviso_texto
    assert patch not in gerente_rotas.BLOQUEADAS
    assert "GET /api/financeiro/juncoes" not in gerente_rotas.BLOQUEADAS
    assert not gerente_regras.bloqueio("PATCH", f"{ROTA}/devolucao")
    h = {"X-Gerente-Token": SENHA}
    # Lê.
    r = await client.get(ROTA, headers=h)
    assert r.status_code == 200 and [j["nome"] for j in r.json()] == EM_AZ
    # Altera só depois do aviso e do código daquela ação.
    corpo = {"regra": {"valor_pedido": 14}}
    aviso = await client.patch(f"{ROTA}/devolucao", headers=h, json=corpo)
    assert aviso.status_code == 428, aviso.text
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 0
    codigo = aviso.json()["detail"]["confirmacao"]
    r = await client.patch(
        f"{ROTA}/devolucao",
        headers={
            **h,
            "X-Gerente-Confirma": codigo,
            "X-Gerente-Motivo": quote("O Eduardo pediu no chat de hoje"),
        },
        json=corpo,
    )
    assert r.status_code == 200, r.text
    assert r.json()["regra"] == {"valor_pedido": 14.0}


# ============================================================== 6. o Histórico


async def test_historico(client, db, make_user, cena):
    assert nomes.tela_da_api(ROTA) == "Cadastros › Financeiro › Regra de lançamento"
    assert nomes.tela_da_api(f"{ROTA}/devolucao") == "Cadastros › Financeiro › Regra de lançamento"
    assert nomes.tela_da_pagina("/cadastros/financeiro-regra-lancamento") == (
        "Cadastros › Financeiro › Regra de lançamento"
    )
    assert nomes.FRASES[("PATCH", f"{ROTA}/{{chave}}")] == (
        "alterou uma regra de lançamento (Cadastros › Financeiro)"
    )
    assert nomes.nome_tabela("financeiro_juncoes") == "Regra de lançamento (Cadastros › Financeiro)"
    for campo, nome in (
        ("nome", "Junção"),
        ("regra", "Regra do valor"),
        ("empresa_padrao_id", "Empresa"),
        ("categoria_id", "Categoria"),
        ("categoria_receber_id", "Categoria (receber)"),
        ("parceiro_id", "Parceiro"),
    ):
        assert nomes.nome_campo(campo, "financeiro_juncoes") == nome
    assert nomes.nome_campo("company_id", "equipes") == "Empresa pagadora"
    assert nomes.nome_campo("company_id", "produto_tag_fornecedores") == "Empresa pagadora"
    assert nomes.nome_campo("company_id", "import_lotes") == "Empresa compradora"
    assert not historico_sql.EXCLUIDAS.search("financeiro_juncoes")

    # Com o login de verdade: a ação vira um evento com a frase e o antes/depois do gatilho; ler
    # não fica.
    await db.execute(delete(HistoricoEvento))
    await db.execute(
        delete(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "financeiro_juncoes")
    )
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN)
    token, _exp, _jti = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await client.get(ROTA)).status_code == 200
    await _patch(client, "compras", {"categoria_id": str(cena["importado"])})
    await _patch(client, "compras", {"categoria_id": str(cena["grupo"])})
    await db.commit()
    eventos = (
        await db.execute(
            select(HistoricoEvento.acao, HistoricoEvento.tela, HistoricoEvento.ator_id).order_by(
                HistoricoEvento.id
            )
        )
    ).all()
    assert [(e[0], e[1], str(e[2])) for e in eventos] == [
        (
            "alterou uma regra de lançamento (Cadastros › Financeiro)",
            "Cadastros › Financeiro › Regra de lançamento",
            str(eu.id),
        )
    ] * 2
    gravadas = (
        await db.execute(
            select(HistoricoAlteracao.operacao, HistoricoAlteracao.antes, HistoricoAlteracao.depois)
            .where(HistoricoAlteracao.tabela == "financeiro_juncoes")
            .order_by(HistoricoAlteracao.id)
        )
    ).all()
    # A 1ª vez (o banco de teste começa vazio) cria a linha; depois, só o que mudou.
    assert [g[0] for g in gravadas] == ["I", "U", "U"]
    assert gravadas[1][2]["categoria_id"] == str(cena["importado"])
    assert gravadas[2][1]["categoria_id"] == str(cena["importado"])
    assert gravadas[2][2]["categoria_id"] == str(cena["grupo"])


# ============================================================== 7. em uso


async def test_o_que_a_regra_usa_nao_sai(client, db, make_user, auth_as, cena):
    admin = await _admin(make_user, auth_as)
    await _patch(client, "compras", {"categoria_id": str(cena["importado"])})
    await _patch(client, "reembolsos", {"categoria_receber_id": str(cena["receita"])})
    await _patch(client, "comissao", {"centro_custo_id": str(cena["centro"])})
    await _patch(client, "duimp", {"parceiro_id": str(cena["alfa"])})
    await _patch(client, "devolucao", {"empresa_padrao_id": str(cena["dois"])})

    # A categoria: só desativa (a de pagar e a de receber).
    for chave in ("importado", "receita"):
        r = await client.delete(f"/api/financeiro/categorias/{cena[chave]}")
        assert (r.status_code, r.json()["detail"]) == (
            409,
            {
                "code": "categoria_em_uso",
                "mensagem": "Está em 1 regra de lançamento; desative em vez de excluir.",
            },
        )
    r = await client.post(
        "/api/financeiro/categorias/excluir-varios",
        json={"ids": [str(cena["importado"])], "so_conferir": True},
    )
    assert r.json()["detalhes"] == {str(cena["importado"]): "em 1 regra de lançamento"}
    # Desativar pode (a regra continua com ela: a inativa vale).
    r = await client.patch(f"/api/financeiro/categorias/{cena['importado']}", json={"ativa": False})
    assert r.status_code == 200, r.text

    # O centro de custo.
    r = await client.delete(f"/api/centros-custo/{cena['centro']}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "centro_em_uso"
    assert "1 regra de lançamento do Financeiro" in r.json()["detail"]["mensagem"]

    # O parceiro.
    r = await client.delete(f"/api/financeiro/parceiros/{cena['alfa']}")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "em_uso")
    assert "1 regra de lançamento (Cadastros › Financeiro)" in r.json()["detail"]["mensagem"]

    # A empresa: a trava da chave dá o motivo.
    with pytest.raises(IntegrityError) as erro:
        await db.execute(
            delete(Company)
            .where(Company.id == cena["dois"])
            .execution_options(synchronize_session=False)
        )
    await db.rollback()
    assert companies_router._motivo_presa(erro.value) == "É a empresa de uma regra de lançamento."
    await db.refresh(admin)  # o rollback do teste expira a pessoa que o login de teste usa

    # Tirados da regra, saem.
    await _patch(client, "duimp", {"parceiro_id": None})
    assert (await client.delete(f"/api/financeiro/parceiros/{cena['alfa']}")).status_code == 204


# ============================================================== 8. a Empresa pagadora e compradora


async def _equipe(client, codigo: int) -> dict:
    r = await client.get("/api/equipes/cadastro")
    assert r.status_code == 200, r.text
    return next(e for e in r.json() if e["id"] == codigo)


async def test_empresa_pagadora_da_equipe(client, db, make_user, auth_as, cena):
    await _admin(make_user, auth_as)
    um, dois = str(cena["um"]), str(cena["dois"])
    assert (await _equipe(client, 101))["empresa"] is None
    r = await client.post("/api/equipes", json={"nome": "Norte", "company_id": um})
    assert r.status_code == 201 and r.json() == {"id": 104, "numero": 4, "nome": "Norte"}
    assert (await _equipe(client, 104))["empresa"] == {"id": um, "nome": cena["apelido_um"]}
    rota = "/api/equipes/104"
    assert (await client.patch(rota, json={"company_id": dois})).status_code == 200
    assert (await _equipe(client, 104))["empresa"]["nome"] == cena["apelido_dois"]
    # Ausente não mexe; o mesmo valor não grava.
    antes = await db.scalar(text("SELECT xmin::text FROM equipes WHERE id = 104"))
    for corpo in ({}, {"company_id": dois}, {"nome": "Norte", "company_id": dois}):
        assert (await client.patch(rota, json=corpo)).status_code == 200
    assert await db.scalar(text("SELECT xmin::text FROM equipes WHERE id = 104")) == antes
    # A que não existe é recusada e nada grava (nem o nome que veio junto).
    r = await client.patch(rota, json={"nome": "Sul", "company_id": str(uuid4())})
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {
            "code": "empresa_invalida",
            "mensagem": "Empresa não encontrada. Atualize e escolha de novo.",
        },
    )
    linha = await _equipe(client, 104)
    assert (linha["nome"], linha["empresa"]["id"]) == ("Norte", dois)
    # A empresa usada não sai.
    with pytest.raises(IntegrityError) as erro:
        await db.execute(
            delete(Company)
            .where(Company.id == cena["dois"])
            .execution_options(synchronize_session=False)
        )
    await db.rollback()
    assert companies_router._motivo_presa(erro.value) == "É a Empresa pagadora de uma equipe."
    # null tira.
    assert (await client.patch(rota, json={"company_id": None})).status_code == 200
    assert (await _equipe(client, 104))["empresa"] is None
    assert (await db.get(Equipe, 104, populate_existing=True)).company_id is None


@pytest.fixture
def erp(monkeypatch):
    async def falso(tags=None, kits=False):
        return {"products": 0, "categories": {}, "without_category": 0, "tags": {}}

    monkeypatch.setattr(cadastros_svc, "uso_no_erp", falso)


async def test_empresa_pagadora_da_tag_de_envio(client, db, make_user, auth_as, cena, erp):
    await _admin(make_user, auth_as)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add(tag)
    await db.flush()
    pi = ProdutoCadastro(tipo_id=tag.id, nome=".pi")
    db.add(pi)
    await db.commit()
    tag_id, pi_id = str(tag.id), pi.id
    um, dois = str(cena["um"]), str(cena["dois"])
    cads = "/api/produto-cadastros"

    async def linha(nome: str) -> dict:
        r = await client.get(cads)
        assert r.status_code == 200, r.text
        return next(c for c in r.json()["cadastros"] if c["nome"] == nome)

    assert ((await linha(".pi"))["company_id"], (await linha(".pi"))["empresa_nome"]) == (
        None,
        None,
    )
    # Só a empresa, sem parceiro: a linha fica.
    r = await client.patch(f"{cads}/{pi_id}", json={"company_id": um})
    assert r.status_code == 200, r.text
    assert (r.json()["company_id"], r.json()["empresa_nome"]) == (um, cena["apelido_um"])
    assert r.json()["fornecedor_id"] is None
    assert (await linha(".pi"))["empresa_nome"] == cena["apelido_um"]
    # Com o parceiro também; tirar a empresa deixa o parceiro (e a linha).
    r = await client.patch(f"{cads}/{pi_id}", json={"fornecedor_id": str(cena["alfa"])})
    assert (r.json()["fornecedor_nome"], r.json()["empresa_nome"]) == (
        "Parceiro Alfa",
        cena["apelido_um"],
    )
    r = await client.patch(f"{cads}/{pi_id}", json={"company_id": None})
    assert (r.json()["fornecedor_nome"], r.json()["company_id"]) == ("Parceiro Alfa", None)
    assert (await db.get(ProdutoTagFornecedor, pi_id, populate_existing=True)) is not None
    # Os dois vazios: a linha sai.
    r = await client.patch(f"{cads}/{pi_id}", json={"fornecedor_id": None})
    assert r.status_code == 200
    assert (await db.get(ProdutoTagFornecedor, pi_id, populate_existing=True)) is None
    # Incluir com a empresa; a que não existe é recusada; nos outros tipos é ignorada.
    r = await client.post(cads, json={"tipo_id": tag_id, "nome": ".sa", "company_id": dois})
    assert r.status_code == 201 and r.json()["empresa_nome"] == cena["apelido_dois"]
    r = await client.post(cads, json={"tipo_id": tag_id, "nome": ".zz", "company_id": str(uuid4())})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "empresa_invalida")
    r = await client.post(cads + "/tipos", json={"nome": "Outro"})
    assert r.status_code == 201, r.text
    outro = r.json()["id"]
    r = await client.post(cads, json={"tipo_id": outro, "nome": "Mala", "company_id": um})
    assert r.status_code == 201 and r.json()["company_id"] is None
    sa = (await linha(".sa"))["id"]
    r = await client.patch(f"{cads}/{sa}", json={"company_id": str(uuid4())})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "empresa_invalida")
    assert (await linha(".sa"))["empresa_nome"] == cena["apelido_dois"]
    # A empresa usada não sai.
    with pytest.raises(IntegrityError) as erro:
        await db.execute(
            delete(Company)
            .where(Company.id == cena["dois"])
            .execution_options(synchronize_session=False)
        )
    await db.rollback()
    assert companies_router._motivo_presa(erro.value) == "É a Empresa pagadora de uma tag de envio."
    # Sair do tipo Tag de envio tira a empresa (e a linha).
    r = await client.patch(f"{cads}/{sa}", json={"tipo_id": outro, "confirmar": True})
    assert r.status_code == 200, r.text
    assert r.json()["company_id"] is None
    assert (await db.get(ProdutoTagFornecedor, UUID(sa), populate_existing=True)) is None


async def test_empresa_compradora_do_lote(client, db, make_user, auth_as, cena):
    compras = await make_user(
        role=UserRole.USER,
        permissions={"importacao": {"view": True, "edit": True, "delete": False}},
    )
    so_ve = await make_user(role=UserRole.USER, permissions={"importacao": {"view": True}})
    sem = await make_user(role=UserRole.USER, permissions={"empresa": {"view": True}})
    lote = ImportLote(nome="AG901", categoria="celular", abertura=date(2026, 12, 1))
    db.add(lote)
    await db.commit()
    lote_id = lote.id
    um, dois = str(cena["um"]), str(cena["dois"])
    url = f"/api/importacao/lotes/{lote_id}"

    # A lista do campo: com a permissão da Compras (ver basta), id e apelido em A–Z.
    auth_as(so_ve)
    r = await client.get("/api/importacao/empresas")
    assert r.status_code == 200, r.text
    assert r.json() == sorted(
        [{"id": um, "apelido": cena["apelido_um"]}, {"id": dois, "apelido": cena["apelido_dois"]}],
        key=lambda e: e["apelido"].lower(),
    )
    # Quem só vê não grava.
    assert (await client.patch(url, json={"company_id": um})).status_code == 403
    auth_as(sem)
    assert (await client.get("/api/importacao/empresas")).status_code == 403

    auth_as(compras)
    r = await client.patch(url, json={"company_id": um})
    assert r.status_code == 200, r.text
    assert (r.json()["company_id"], r.json()["empresa"]) == (um, cena["apelido_um"])
    # A lista dos lotes da categoria.
    r = await client.get("/api/importacao/lotes", params={"categoria": "celular"})
    assert r.status_code == 200, r.text
    lista = {x["id"]: x for x in r.json()}
    assert (lista[str(lote_id)]["company_id"], lista[str(lote_id)]["empresa"]) == (
        um,
        cena["apelido_um"],
    )
    r = await client.patch(url, json={"company_id": str(uuid4())})
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {"code": "empresa", "message": "Empresa não encontrada. Atualize e escolha de novo."},
    )
    # A empresa usada não sai.
    with pytest.raises(IntegrityError) as erro:
        await db.execute(
            delete(Company)
            .where(Company.id == cena["um"])
            .execution_options(synchronize_session=False)
        )
    await db.rollback()
    assert companies_router._motivo_presa(erro.value) == "É a Empresa compradora de um lote."
    await db.refresh(compras)  # o rollback do teste expira a pessoa que o login de teste usa

    # Com a conta do lote lançada, não muda mais (como o Fornecedor); o mesmo valor passa.
    db.add(
        FinanceiroConta(
            tipo="pagar",
            agente_id=cena["alfa"],
            vencimento=date(2026, 12, 20),
            valor=Decimal("10.00"),
            origem=f"importacao_lote:{lote_id}",
        )
    )
    await db.commit()
    for novo in (dois, None):
        r = await client.patch(url, json={"company_id": novo})
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {
                "code": "empresa_lancada",
                "message": "As contas deste lote já foram lançadas na Contas › Pagar: a Empresa "
                "compradora não muda mais.",
            },
        )
    r = await client.patch(url, json={"company_id": um, "obs": "ok"})
    assert r.status_code == 200, r.text
    assert (await db.get(ImportLote, lote_id, populate_existing=True)).company_id == cena["um"]
