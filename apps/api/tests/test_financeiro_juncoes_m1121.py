"""M-1121 (Prévia 204, 19/12/2026): sai a aba Cadastros › Financeiro › Regra de lançamento.

Pedido do dono: "Vamos excluir essa tabela de regras. Vai ficar muito genérico." Cobre:
1. as rotas GET e PATCH /api/financeiro/juncoes saíram (404), e a linha da IA do Gerente também;
2. a tabela `financeiro_juncoes` FICA como a fonte da regra do valor: a Devolução (R$ por pedido),
   a Manutenção (prazo e R$ por peça) e a Conferência (envio por armazém) leem e gravam pelas
   janelas delas (o "Salvar regra"), os mesmos valores antes e depois da migration 0713;
3. a migration 0713 num schema rascunho (carregada do arquivo): a simulação conta o que muda,
   esvazia a empresa, as categorias, o centro e o parceiro das 7 linhas sem tocar na `regra`, no
   nome nem no `atualizado_por`, marcada "Sistema" no Histórico; sem nada preenchido não grava
   nada; o downgrade devolve o que ela tirou (só onde continua vazio e o cadastro existe);
4. a categoria, o centro, o parceiro e a empresa que só estavam na regra saem depois da 0713 (e o
   "em uso" não fala mais de regra de lançamento).
O lançamento pelas 7 origens (sem categoria; a empresa e o centro de cada uma) está nos testes de
cada origem: test_comissao_m955, test_compras_pagamento_lote_m753, test_conferencia_financeiro_m870,
test_devolucao_financeiro_m867, test_duimp_m1108_m1109, test_manutencao_financeiro_m865 e
test_reembolsos_m748_m751.
Só dados FALSOS; nada sai do DaVinci.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.routing import APIRoute
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as historico_sql
from app.main import app
from app.models import Base, Company, UserRole
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria
from app.models.financeiro_juncoes import JUNCOES, FinanceiroJuncao
from app.routers import companies as companies_router
from app.services import financeiro_agentes, financeiro_categorias, gerente_rotas
from app.services import financeiro_juncoes as svc
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0713_financeiro_juncoes_esvaziar.py"
ROTA = "/api/financeiro/juncoes"
PREFIXO = "m1121 "
COLUNAS = (
    "empresa_padrao_id",
    "categoria_id",
    "categoria_receber_id",
    "centro_custo_id",
    "parceiro_id",
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0713_m1121", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rodar(mod, passo: str):
    def _fazer(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    return _fazer


def _simular(mod):
    def _fazer(conn):
        return mod.simular(conn)

    return _fazer


def _todas(rotas):
    """As rotas do app, também as dos roteadores incluídos (o FastAPI novo as guarda dentro)."""
    for r in rotas:
        if isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "original_router"):
            yield from _todas(r.original_router.routes)


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(FinanceiroJuncao))
    teste = FinanceiroCategoria.nome.startswith(PREFIXO)
    await db.execute(delete(FinanceiroCategoria).where(teste))
    await db.execute(delete(FinanceiroAgente).where(FinanceiroAgente.nome.startswith(PREFIXO)))
    await db.execute(delete(CentroCusto).where(CentroCusto.nome.startswith(PREFIXO)))
    await db.execute(delete(Company).where(Company.apelido.startswith("m1121-")))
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


# ============================================================== 1. as rotas saíram


async def test_as_rotas_da_regra_de_lancamento_sairam(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    assert (await client.get(ROTA)).status_code == 404
    r = await client.patch(f"{ROTA}/devolucao", json={"regra": {"valor_pedido": 1}})
    assert r.status_code == 404
    caminhos = {r.path for r in _todas(app.routes)}
    assert not any(c.startswith(ROTA) for c in caminhos)
    # A IA do Gerente não tem mais a linha (nem a de ler: a rota não existe).
    assert not any("/api/financeiro/juncoes" in k for k in gerente_rotas.CUIDADOS)
    assert not any("/api/financeiro/juncoes" in k for k in gerente_rotas.BLOQUEADAS)
    # O que lia daqui para lançar saiu.
    for nome in ("da_juncao", "Regra", "listar", "editar", "JuncaoOut", "JuncaoPatch"):
        assert not hasattr(svc, nome), nome
    # As rotas da regra do valor ficam.
    assert "/api/financeiro/regras/{tabela}" in caminhos
    assert "/api/estoque/conferencia/financeiro/regra" in caminhos


# ============================================================== 2. a regra do valor fica


async def test_a_regra_do_valor_fica_igual_e_o_salvar_regra_funciona(
    client, db, make_user, auth_as
):
    await _admin(make_user, auth_as)
    conf = "/api/estoque/conferencia/financeiro/regra"
    dev, manut = "/api/financeiro/regras/devolucao", "/api/financeiro/regras/manutencao"
    # O "Salvar regra" das três janelas grava na tabela.
    r = await client.put(dev, json={"valor_pedido": 12})
    assert r.status_code == 200, r.text
    r = await client.put(manut, json={"prazo_dias": 30, "no_prazo": 10, "fora_prazo": 10})
    assert r.status_code == 200, r.text
    r = await client.put(conf, json={"valores_envio": {".pi": "4,50", ".cd": 3}})
    assert r.status_code == 200, r.text

    async def valores() -> tuple:
        return (
            (await client.get(dev)).json()["regra"],
            (await client.get(manut)).json()["regra"],
            (await client.get(conf)).json()["valores_envio"],
        )

    antes = await valores()
    assert antes == (
        {"valor_pedido": 12.0},
        {"prazo_dias": 30, "no_prazo": 10.0, "fora_prazo": 10.0},
        {".cd": 3.0, ".pi": 4.5},
    )
    guardadas = {
        j.chave: dict(j.regra)
        for j in (
            await db.scalars(select(FinanceiroJuncao).execution_options(populate_existing=True))
        )
    }
    assert guardadas == {
        "devolucao": {"valor_pedido": "12.00"},
        "manutencao": {"prazo_dias": 30, "no_prazo": "10.00", "fora_prazo": "10.00"},
        "conferencia": {".cd": 3.0, ".pi": 4.5},
    }
    # Com a categoria antiga numa linha (como na produção), a 0713 roda neste banco.
    cat = FinanceiroCategoria(nome=f"{PREFIXO}PGTO", tipo_id=await cat_apoio.tipo_id(db, "despesa"))
    db.add(cat)
    await db.flush()
    await db.execute(
        text("UPDATE financeiro_juncoes SET categoria_id = :c WHERE chave = 'devolucao'"),
        {"c": cat.id},
    )
    await db.commit()
    mod = _carregar()
    mod.SCHEMA = Base.metadata.schema
    await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
    await db.commit()
    # Os valores são os mesmos depois; a categoria saiu.
    assert await valores() == antes
    linha = await db.get(FinanceiroJuncao, "devolucao", populate_existing=True)
    assert (linha.categoria_id, linha.regra) == (None, {"valor_pedido": "12.00"})
    # E o "Salvar regra" segue funcionando depois.
    r = await client.put(dev, json={"valor_pedido": 13.5})
    assert r.json() == {"tabela": "devolucao", "regra": {"valor_pedido": 13.5}}
    r = await client.put(manut, json={"prazo_dias": 15, "no_prazo": 0, "fora_prazo": "7.25"})
    assert r.json()["regra"] == {"prazo_dias": 15, "no_prazo": 0.0, "fora_prazo": 7.25}
    r = await client.put(conf, json={"valores_envio": {".cd": None, ".sp": 2}})
    assert r.json() == {"valores_envio": {".pi": 4.5, ".sp": 2.0}}
    assert (await client.get(dev)).json()["regra"] == {"valor_pedido": 13.5}


# ============================================================== 3. a migration 0713


def test_0713_na_corrente_uma_cabeca_so():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0713_financeiro_juncoes_esvaziar",
        "0712_financeiro_conta_categorias_bancos",
    )
    assert tuple(c for c, _alvo in mod.COLUNAS) == COLUNAS
    # As colunas e a tabela continuam no model (a migration não tira nada da estrutura).
    tabela = FinanceiroJuncao.__table__
    assert {*COLUNAS, "regra", "nome", "empresa_origem"} <= set(tabela.c.keys())
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0713_financeiro_juncoes_esvaziar"]


async def _rascunho(db: AsyncSession, modelo: str, r: str) -> None:
    """O banco de antes da 0713: financeiro_juncoes (cópia sem as chaves, com o gatilho do
    Histórico), as tabelas do Histórico e as quatro de cadastro (só o id) para onde as colunas
    apontam."""
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in ("historico_alteracao", "historico_evento"):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    await db.execute(
        text(
            f'CREATE TABLE "{r}".financeiro_juncoes (LIKE "{modelo}".financeiro_juncoes '
            "INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
        )
    )
    for alvo in ("companies", "financeiro_categorias", "centros_custo", "financeiro_agentes"):
        await db.execute(text(f'CREATE TABLE "{r}".{alvo} (id uuid PRIMARY KEY)'))
    await db.execute(text(historico_sql.criar_gatilho(r, "financeiro_juncoes")))
    await db.commit()


async def _linhas(db: AsyncSession, r: str) -> dict[str, tuple]:
    q = (
        f"SELECT chave, {', '.join(COLUNAS)}, regra::text, nome, empresa_origem, atualizado_por"
        f' FROM "{r}".financeiro_juncoes ORDER BY chave'
    )
    return {x[0]: tuple(x[1:]) for x in (await db.execute(text(q))).all()}


async def test_0713_esvazia_as_7_marca_sistema_e_desce_devolvendo(db, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0713"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    ids = {nome: uuid4() for nome in ("emp", "comissao", "bonus", "receber", "centro", "parceiro")}
    try:
        for alvo, chaves in (
            ("companies", ("emp",)),
            ("financeiro_categorias", ("comissao", "bonus", "receber")),
            ("centros_custo", ("centro",)),
            ("financeiro_agentes", ("parceiro",)),
        ):
            for k in chaves:
                await db.execute(text(f'INSERT INTO "{r}".{alvo} (id) VALUES (:i)'), {"i": ids[k]})
        # As 7 como a produção em 19/12 (todas com a categoria; o Reembolsos com a de receber) e
        # mais o que a M-1105 deixava: a empresa (Devolução), o centro e o parceiro (DUIMP).
        regras = {
            "devolucao": '{"valor_pedido": "12.00"}',
            "manutencao": '{"no_prazo": "10.00", "prazo_dias": 30, "fora_prazo": "10.00"}',
            "conferencia": '{".pi": 4.5}',
        }
        for chave, (nome, origem) in JUNCOES.items():
            campos = {"categoria_id": ids["comissao"] if chave == "comissao" else ids["bonus"]}
            if chave == "reembolsos":
                campos["categoria_receber_id"] = ids["receber"]
            if chave == "devolucao":
                campos["empresa_padrao_id"] = ids["emp"]
            if chave == "duimp":
                campos |= {"centro_custo_id": ids["centro"], "parceiro_id": ids["parceiro"]}
            cols = ", ".join(campos)
            vals = ", ".join(f":{k}" for k in campos)
            await db.execute(
                text(
                    f'INSERT INTO "{r}".financeiro_juncoes'
                    f" (chave, nome, empresa_origem, regra, atualizado_por, {cols})"
                    f" VALUES (:chave, :nome, :origem, CAST(:regra AS jsonb), 'Fulano', {vals})"
                ),
                {"chave": chave, "nome": nome, "origem": origem, **campos}
                | {"regra": regras.get(chave, "{}")},
            )
        await db.commit()
        antes = await _linhas(db, r)

        # A simulação (os mesmos SELECTs que rodam na produção, só leitura).
        assert await (await db.connection()).run_sync(_simular(mod)) == {
            "tabela": True,
            "linhas": 7,
            "por_coluna": {
                "empresa_padrao_id": 1,
                "categoria_id": 7,
                "categoria_receber_id": 1,
                "centro_custo_id": 1,
                "parceiro_id": 1,
            },
        }
        await db.commit()

        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert "[0713 junções] linhas esvaziadas: 7" in capsys.readouterr().out
        depois = await _linhas(db, r)
        assert set(depois) == set(JUNCOES)
        for chave, linha in depois.items():
            assert linha[:5] == (None,) * 5, chave
            # A regra, o nome, a empresa_origem e o atualizado_por ficam.
            assert linha[5:] == antes[chave][5:], chave
        # O Histórico: as 7 pelo gatilho e UM evento "Sistema" com elas.
        evento = (
            await db.execute(
                text(
                    "SELECT req_id, ator_id, ator_nome, via, rota, tela, acao, n_alteracoes"
                    f' FROM "{r}".historico_evento'
                )
            )
        ).one()
        assert evento[1:] == (
            None,
            "Sistema",
            "sistema",
            "/api/financeiro/juncoes",
            "Cadastros › Financeiro › Regra de lançamento",
            mod.ACAO,
            7,
        )
        mudadas = (
            await db.execute(
                text(f'SELECT tabela, operacao FROM "{r}".historico_alteracao WHERE req_id = :q'),
                {"q": evento[0]},
            )
        ).all()
        assert sorted(tuple(m) for m in mudadas) == [("financeiro_juncoes", "U")] * 7
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # De novo: nada a esvaziar, nada grava (nem evento).
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".historico_evento')) == 1

        # Desce: o que ela tirou volta, só onde continua vazio e o cadastro existe (o parceiro
        # excluído depois fica vazio; a categoria posta à mão depois fica a de agora).
        await db.execute(
            text(f'DELETE FROM "{r}".financeiro_agentes WHERE id = :i'), {"i": ids["parceiro"]}
        )
        await db.execute(
            text(f'UPDATE "{r}".financeiro_juncoes SET categoria_id = :c WHERE chave = :k'),
            {"c": ids["comissao"], "k": "compras"},
        )
        await db.commit()
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        voltou = await _linhas(db, r)
        for chave, linha in voltou.items():
            esperado = list(antes[chave])
            if chave == "duimp":
                esperado[COLUNAS.index("parceiro_id")] = None
            if chave == "compras":
                esperado[COLUNAS.index("categoria_id")] = ids["comissao"]
            assert linha == tuple(esperado), chave
        # 11 tirados: 7 categorias, a de receber, a empresa, o centro e o parceiro; voltam 9.
        assert "[0713 junções] downgrade: 9 valor(es) devolvido(s)." in capsys.readouterr().out
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


async def test_0713_sem_nada_preenchido_nao_grava_e_desce_sem_evento(db, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0713b"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    try:
        await db.execute(
            text(
                f'INSERT INTO "{r}".financeiro_juncoes (chave, nome, empresa_origem, regra)'
                """ VALUES ('devolucao', 'Devolução', 'escolher', '{"valor_pedido": "9.00"}')"""
            )
        )
        await db.commit()
        antes = await _linhas(db, r)
        assert (await (await db.connection()).run_sync(_simular(mod)))["linhas"] == 0
        await db.commit()
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert "linhas esvaziadas: 0 (preenchidas antes: nenhuma)" in capsys.readouterr().out
        assert await _linhas(db, r) == antes
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".historico_evento')) == 0
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        assert "sem o evento da 0713" in capsys.readouterr().out
        assert await _linhas(db, r) == antes
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ============================================================== 4. o que estava só na regra sai


async def test_o_que_so_estava_na_regra_sai_depois_da_0713(client, db, make_user, auth_as):
    admin = await _admin(make_user, auth_as)
    pagar = FinanceiroCategoria(
        nome=f"{PREFIXO}Bonificação", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    receber = FinanceiroCategoria(
        nome=f"{PREFIXO}Vendas", tipo_id=await cat_apoio.tipo_id(db, "receita")
    )
    centro = CentroCusto(nome=f"{PREFIXO}Centro")
    parceiro = FinanceiroAgente(nome=f"{PREFIXO}parceiro")
    empresa = Company(razao_social="EMPRESA FALSA M1121 LTDA", apelido=f"m1121-{uuid4().hex[:4]}")
    db.add_all([pagar, receber, centro, parceiro, empresa])
    await db.flush()
    ids = {
        "pagar": pagar.id,
        "receber": receber.id,
        "centro": centro.id,
        "parceiro": parceiro.id,
        "empresa": empresa.id,
    }
    db.add_all(
        [
            FinanceiroJuncao(
                chave="reembolsos",
                nome="Reembolsos",
                empresa_origem="loja_do_pedido",
                categoria_id=ids["pagar"],
                categoria_receber_id=ids["receber"],
            ),
            FinanceiroJuncao(
                chave="duimp",
                nome="DUIMP",
                empresa_origem="lote",
                centro_custo_id=ids["centro"],
                parceiro_id=ids["parceiro"],
            ),
            FinanceiroJuncao(
                chave="devolucao",
                nome="Devolução",
                empresa_origem="escolher",
                empresa_padrao_id=ids["empresa"],
            ),
        ]
    )
    await db.commit()
    # O "em uso" não conta mais a regra (nem fala dela).
    u = await financeiro_categorias.uso(db, ids["pagar"])
    assert not u and financeiro_categorias.texto_de_uso(u) == "sem uso"
    assert await financeiro_agentes.usos_por_tipo(db, ids["parceiro"]) == (0, 0, 0)
    assert financeiro_agentes.texto_dos_usos(0) == "sem uso"
    assert not any("juncoes" in k for k in companies_router._PRESA_POR)
    r = await client.post(
        "/api/financeiro/categorias/excluir-varios",
        json={"ids": [str(ids["pagar"])], "so_conferir": True},
    )
    assert r.status_code == 200, r.text
    assert "regra" not in str(r.json())

    # A 0713 (como no deploy) esvazia as 7; aí tudo sai.
    mod = _carregar()
    mod.SCHEMA = Base.metadata.schema
    await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
    await db.commit()
    await db.refresh(admin)
    for url in (
        f"/api/financeiro/categorias/{ids['pagar']}",
        f"/api/financeiro/categorias/{ids['receber']}",
        f"/api/centros-custo/{ids['centro']}",
        f"/api/financeiro/parceiros/{ids['parceiro']}",
    ):
        r = await client.delete(url)
        assert r.status_code == 204, (url, r.text)
    await db.execute(delete(Company).where(Company.id == ids["empresa"]))
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(FinanceiroJuncao)) == 3
    assert await db.get(Company, ids["empresa"]) is None
