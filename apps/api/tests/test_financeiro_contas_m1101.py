"""M-1101 e M-1102 (Financeiro passo 3, 18/12/2026, prévias 189/190): a conta a pagar/receber
completa no servidor.

Cobre o texto dos pedidos:
1. a migration 0702 (num schema rascunho, carregada do arquivo): as seis colunas opcionais, as três
   chaves RESTRICT com índice, os CHECKs do dia 1 e do tamanho do Nº do documento, igual ao model;
   o downgrade recusa com coluna preenchida e tira tudo sem;
2. incluir com Empresa, Categoria, Nº do documento, Mês de referência e Conta financeira; os nomes
   na saída; o Mês de referência padrão (emissão, senão vencimento; Parcelamento = o mesmo;
   Frequência = o mês de cada vencimento); a prévia leva os mesmos;
3. as recusas: empresa que não existe; categoria que não existe, do outro tipo, inativa (só no
   incluir e na prévia); conta financeira que não existe, caixa, inativa, de outra empresa; no
   editar, o par empresa × conta financeira que fica;
4. M-1102 (6): o incluir à mão pede Empresa e Categoria; a prévia e o editar não; a conta antiga
   (sem elas) edita, paga e desfaz;
5. a Situação (dia de Brasília) e a bolinha com o mesmo dia;
6. o rótulo da origem (Compras e DUIMP com o nome do lote, a antiga 'importacao_lote:<id>' = Compras
   com o id do lote);
7. os filtros da lista (Empresa, Categoria, Centro de custo com "sem", Situação, estado), também na
   Receber;
8. GET /opcoes: listas A–Z só de ativos, contas financeiras do tipo banco com a empresa, parceiros
   sem PIX com a Categoria sugerida; quem vê a Pagar OU a Receber; a IA lê;
9. o Histórico (nomes e o antes/depois com o nome da empresa, da categoria e da conta financeira);
10. o uso: a categoria e a conta financeira usadas não saem (motivo com "conta a pagar/receber"),
    a conta financeira usada não muda de empresa nem de tipo, a empresa usada não sai.

Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import hashlib
import importlib.util
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Banco,
    Base,
    Company,
    GerenteAgente,
    HistoricoAlteracao,
    HistoricoEvento,
    ImportLote,
    UserRole,
)
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import (
    FinanceiroAgente,
    FinanceiroAgenteModelo,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroConta,
)
from app.routers import companies as companies_router
from app.security.jwt import issue_session_token
from app.services import financeiro_contas as regras
from app.services import gerente_api, gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio
from tests.cadastro_conta_financeira import ligacoes

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0702_financeiro_contas_campos.py"
PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
OPCOES = "/api/financeiro/contas/opcoes"
VER = {"view": True}
TUDO = {"view": True, "edit": True, "delete": True}
PREFIXO = "M1101 "  # o nome das categorias de teste (a tabela não é limpa entre os testes)
HOJE = date(2026, 12, 18)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0702_m1101", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.execute(delete(FinanceiroAgenteModelo))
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


@pytest.fixture
def hoje_fixo(monkeypatch):
    """O dia de Brasília da Situação e da bolinha, parado em 18/12/2026."""
    monkeypatch.setattr(regras, "hoje", lambda: HOJE)
    return HOJE


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _cat(db: AsyncSession, nome: str, tipo: str = "despesa", **mais) -> FinanceiroCategoria:
    # M-1115: o tipo é o do cadastro (o da carga para o tipo da lista fixa de antes).
    return FinanceiroCategoria(
        nome=f"{PREFIXO}{nome}", tipo_id=await cat_apoio.tipo_id(db, tipo), **mais
    )


async def _cena(db: AsyncSession) -> dict:
    um = Company(razao_social="EMPRESA FALSA UM LTDA", apelido=f"falsa-um-{uuid4().hex[:4]}")
    dois = Company(razao_social="EMPRESA FALSA DOIS LTDA", apelido=f"falsa-dois-{uuid4().hex[:4]}")
    db.add_all([um, dois])
    grupo = await _cat(db, "Grupo")
    receita = await _cat(db, "Receita", "receita")
    fora = await _cat(db, "Fora", "fora_resultado")
    inativa = await _cat(db, "Inativa", ativa=False)
    db.add_all([grupo, receita, fora, inativa])
    await db.flush()
    # M-1115: o grupo é o cadastro do Grupo, com o nome da categoria que era o grupo.
    grupo_cad = await cat_apoio.grupo_id(db, grupo.nome)
    aluguel = await _cat(db, "Aluguel", grupo_id=grupo_cad)
    db.add(aluguel)
    centro = CentroCusto(nome=f"Centro M1101 {uuid4().hex[:4]}")
    db.add(centro)
    await db.flush()  # o id da Aluguel (do modelo abaixo) nasce no flush

    ligado = await ligacoes(db, "001")  # M-1118: a categoria e o banco do cadastro
    sem_banco = await ligacoes(db, tipo="caixa")

    def banco(empresa, nome, **mais):
        return Banco(
            company_id=empresa.id,
            tipo=mais.pop("tipo", "banco"),
            banco=mais.pop("banco", "001"),
            agencia=mais.pop("agencia", "0001"),
            conta=mais.pop("conta", nome),
            nome=nome,
            **ligado,
            **mais,
        )

    b_um = banco(um, "conta falsa um")
    b_dois = banco(dois, "conta falsa dois")
    b_inativa = banco(um, "conta falsa inativa", ativa=False)
    caixa = Banco(company_id=um.id, tipo="caixa", nome="caixa falso", **sem_banco)
    db.add_all([b_um, b_dois, b_inativa, caixa])
    modelo = FinanceiroAgenteModelo(nome=f"modelo m1101 {uuid4().hex[:4]}", categoria_id=aluguel.id)
    db.add(modelo)
    await db.flush()
    alfa = FinanceiroAgente(
        nome="Parceiro Alfa", forma_pagamento="pix", chave_pix="pix-falso", modelo_id=modelo.id
    )
    beta = FinanceiroAgente(nome="parceiro beta")
    gama = FinanceiroAgente(nome="Parceiro Gama", ativo=False)
    db.add_all([alfa, beta, gama])
    await db.commit()
    return {
        "um": um,
        "dois": dois,
        "grupo": grupo,
        "grupo_cad": grupo_cad,
        "aluguel": aluguel,
        "receita": receita,
        "fora": fora,
        "inativa": inativa,
        "centro": centro,
        "b_um": b_um,
        "b_dois": b_dois,
        "b_inativa": b_inativa,
        "caixa": caixa,
        "modelo": modelo,
        "alfa": alfa,
        "beta": beta,
        "gama": gama,
    }


def _corpo(c: dict, **mais) -> dict:
    # M-1120 (6): a conta a pagar incluída à mão também pede o Centro de custo.
    return {
        "agente_id": str(c["alfa"].id),
        "company_id": str(c["um"].id),
        "categoria_id": str(c["aluguel"].id),
        "centro_custo_id": str(c["centro"].id),
        "vencimento": "2027-01-10",
        "valor": "100.00",
        **mais,
    }


# ============================================================== 1. a migration 0702


def test_0702_na_corrente_e_so_aditiva():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0702_financeiro_contas_campos",
        "0701_financeiro_parceiro_modelos",
    )
    texto = _MIGRATION.read_text(encoding="utf-8")
    # Só aditiva: o único SQL solto é a trava de 5 s (e, na descida, a contagem que recusa).
    soltos = re.findall(r"op\.execute\((.*)\)", texto)
    assert soltos == ["\"SET LOCAL lock_timeout = '5s'\""] * 2
    assert "UPDATE" not in texto.split('"""', 2)[2]
    # Uma corrente só: depois desta vem só a 0703 (a Regra de lançamento, M-1105).
    apontam = [
        p.name
        for p in _MIGRATION.parent.glob("*.py")
        if '"0702_financeiro_contas_campos"' in p.read_text(encoding="utf-8")
        and "down_revision" in p.read_text(encoding="utf-8")
        and p != _MIGRATION
    ]
    assert apontam == ["0703_financeiro_juncoes.py"]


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
                "SELECT co.conname, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    return {
        "colunas": [(r[0], r[1], r[2], limpo(r[3])) for r in colunas],
        "constraints": {r[0]: limpo(r[1]) for r in constraints},
        "indices": {r[0]: limpo(r[1]) for r in indices},
    }


NOVAS = ("company_id", "categoria_id", "numero_documento", "competencia", "banco_id", "origem_id")
CONSTRAINTS_NOVAS = (
    "fk_financeiro_contas_company_id_companies",
    "fk_financeiro_contas_categoria_id_financeiro_categorias",
    "fk_financeiro_contas_banco_id_bancos",
    "ck_financeiro_contas_competencia_dia_1",
    "ck_financeiro_contas_numero_documento_tamanho",
)
INDICES_NOVOS = (
    "ix_financeiro_contas_company_id",
    "ix_financeiro_contas_categoria_id",
    "ix_financeiro_contas_banco_id",
)


async def test_0702_cria_igual_ao_model_e_o_downgrade_so_desce_vazio(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0702"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for tabela in ("companies", "bancos", "financeiro_categorias", "financeiro_contas"):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    # A conta como está na produção antes da 0702 (conferida por SELECT só leitura em 18/12).
    for coluna in NOVAS:
        await db.execute(text(f'ALTER TABLE "{r}".financeiro_contas DROP COLUMN {coluna}'))
    conta_id = uuid4()
    await db.execute(
        text(
            f'INSERT INTO "{r}".financeiro_contas (id, tipo, vencimento, origem) '
            "VALUES (:id, 'pagar', '2026-12-20', 'fatura')"
        ),
        {"id": conta_id},
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = r
    try:
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _catalogo(db, r, "financeiro_contas")
        do_model = await _catalogo(db, modelo, "financeiro_contas")
        assert feito["colunas"] == do_model["colunas"]
        for nome in CONSTRAINTS_NOVAS:
            assert feito["constraints"][nome] == do_model["constraints"][nome], nome
        assert "ON DELETE RESTRICT" in feito["constraints"][CONSTRAINTS_NOVAS[0]]
        for nome in INDICES_NOVOS:
            assert feito["indices"][nome] == do_model["indices"][nome], nome
        # A conta de antes fica como estava, com as seis vazias.
        linha = (
            await db.execute(
                text(f'SELECT {", ".join(NOVAS)} FROM "{r}".financeiro_contas WHERE id = :id'),
                {"id": conta_id},
            )
        ).one()
        assert tuple(linha) == (None,) * 6
        # O Mês de referência é sempre o dia 1; o Nº do documento, até 60.
        for sql in (
            f"UPDATE \"{r}\".financeiro_contas SET competencia = '2026-12-02'",
            f"UPDATE \"{r}\".financeiro_contas SET numero_documento = repeat('9', 61)",
        ):
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    await db.execute(text(sql))
        await db.execute(text(f"UPDATE \"{r}\".financeiro_contas SET competencia = '2026-12-01'"))
        await db.commit()
        # Desce só sem nada gravado nas seis.
        with pytest.raises(RuntimeError, match=r"\[0702\] não desce: 1 conta"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
        await db.execute(text(f'UPDATE "{r}".financeiro_contas SET competencia = NULL'))
        await db.commit()
        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        sobra = await _catalogo(db, r, "financeiro_contas")
        assert not set(NOVAS) & {c[0] for c in sobra["colunas"]}
        assert not set(CONSTRAINTS_NOVAS) & set(sobra["constraints"])
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ============================================================== 2. incluir e a saída


async def test_incluir_com_os_campos_novos_e_os_nomes(client, db, make_user, auth_as, hoje_fixo):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    r = await client.post(
        PAGAR,
        json=_corpo(
            c,
            emissao="2026-11-30",
            numero_documento="  NF 123  ",
            competencia="2026-10-17",
            banco_id=str(c["b_um"].id),
            centro_custo_id=str(c["centro"].id),
        ),
    )
    assert r.status_code == 201, r.text
    (conta,) = r.json()
    assert (conta["company_id"], conta["empresa"]) == (str(c["um"].id), c["um"].apelido)
    assert (conta["categoria_id"], conta["categoria"]) == (
        str(c["aluguel"].id),
        "M1101 Grupo › M1101 Aluguel",
    )
    assert (conta["banco_id"], conta["conta_financeira"]) == (str(c["b_um"].id), "conta falsa um")
    # O Nº do documento sem espaço nas pontas; o Mês de referência sempre no dia 1.
    assert (conta["numero_documento"], conta["competencia"]) == ("NF 123", "2026-10-01")
    assert (conta["origem"], conta["origem_id"], conta["origem_rotulo"]) == (None, None, None)
    assert conta["situacao"] == "em_aberto"
    # Vazio = o mês da emissão; sem emissão, o do vencimento.
    r = await client.post(PAGAR, json=_corpo(c, emissao="2026-11-30"))
    assert r.json()[0]["competencia"] == "2026-11-01"
    r = await client.post(PAGAR, json=_corpo(c, competencia=None))
    assert r.json()[0]["competencia"] == "2027-01-01"
    # Parcelamento: o mesmo em todas; Frequência: o mês de cada vencimento.
    parc = {"parcelamento": {"parcelas": 3, "valor_e": "total"}}
    r = await client.post(PAGAR, json=_corpo(c, emissao="2026-12-05", repeticao=parc))
    assert [x["competencia"] for x in r.json()] == ["2026-12-01"] * 3
    assert {x["company_id"] for x in r.json()} == {str(c["um"].id)}
    r = await client.post(PAGAR, json=_corpo(c, repeticao={"frequencia": "mensal"}))
    assert [x["competencia"] for x in r.json()][:3] == ["2027-01-01", "2027-02-01", "2027-03-01"]
    # A prévia confere e calcula igual (sem gravar).
    antes = await db.scalar(select(text("count(*)")).select_from(FinanceiroConta))
    r = await client.post(f"{PAGAR}/previa", json=_corpo(c, repeticao=parc))
    assert r.status_code == 200 and len(r.json()) == 3
    assert await db.scalar(select(text("count(*)")).select_from(FinanceiroConta)) == antes
    # Campo de texto longo demais: recusado.
    r = await client.post(PAGAR, json=_corpo(c, numero_documento="9" * 61))
    assert r.status_code == 422


# ============================================================== 3. as recusas


async def test_recusas_de_empresa_categoria_e_conta_financeira(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)

    async def recusa(rota, corpo, code, mensagem=None):
        r = await client.post(rota, json=corpo)
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"]["code"] == code, r.text
        if mensagem:
            assert r.json()["detail"]["mensagem"] == mensagem
        return r

    for rota in (PAGAR, f"{PAGAR}/previa"):
        await recusa(
            rota,
            _corpo(c, company_id=str(uuid4())),
            "empresa_invalida",
            "Empresa não encontrada. Atualize e escolha de novo.",
        )
        await recusa(rota, _corpo(c, categoria_id=str(uuid4())), "categoria_invalida")
        await recusa(
            rota,
            _corpo(c, categoria_id=str(c["receita"].id)),
            "categoria_outro_tipo",
            "Na conta a pagar, escolha uma categoria de despesa ou fora do resultado.",
        )
        await recusa(
            rota,
            _corpo(c, categoria_id=str(c["inativa"].id)),
            "categoria_inativa",
            "Esta categoria está inativa: escolha outra.",
        )
        for banco, code in (
            (uuid4(), "banco_invalido"),
            (c["caixa"].id, "banco_invalido"),
            (c["b_inativa"].id, "banco_inativo"),
            (c["b_dois"].id, "banco_outra_empresa"),
        ):
            await recusa(rota, _corpo(c, banco_id=str(banco)), code)
    # Receber: receita ou fora do resultado.
    await recusa(
        RECEBER,
        _corpo(c, categoria_id=str(c["aluguel"].id)),
        "categoria_outro_tipo",
        "Na conta a receber, escolha uma categoria de receita ou fora do resultado.",
    )
    for categoria in ("receita", "fora"):
        r = await client.post(RECEBER, json=_corpo(c, categoria_id=str(c[categoria].id)))
        assert r.status_code == 201, r.text
    assert (
        await client.post(PAGAR, json=_corpo(c, categoria_id=str(c["fora"].id)))
    ).status_code == 201
    # O grupo de categorias (categoria sem grupo) também vale.
    assert (
        await client.post(PAGAR, json=_corpo(c, categoria_id=str(c["grupo"].id)))
    ).status_code == 201

    # Editar: a categoria inativa é aceita (só o incluir recusa); a do outro tipo, não.
    (conta,) = (await client.post(PAGAR, json=_corpo(c, banco_id=str(c["b_um"].id)))).json()
    url = f"{PAGAR}/{conta['id']}"
    r = await client.patch(url, json={"categoria_id": str(c["inativa"].id)})
    assert r.status_code == 200 and r.json()["categoria"] == "M1101 Inativa", r.text
    r = await client.patch(url, json={"categoria_id": str(c["receita"].id)})
    assert r.json()["detail"]["code"] == "categoria_outro_tipo"
    # Trocar a empresa e deixar a conta financeira da outra: recusa; as duas juntas, sim.
    r = await client.patch(url, json={"company_id": str(c["dois"].id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "banco_outra_empresa")
    r = await client.patch(
        url, json={"company_id": str(c["dois"].id), "banco_id": str(c["b_dois"].id)}
    )
    assert r.status_code == 200 and r.json()["empresa"] == c["dois"].apelido, r.text
    # Apagar a empresa com a conta financeira lá: recusa; tirar as duas, sim.
    r = await client.patch(url, json={"company_id": None})
    assert r.json()["detail"]["code"] == "banco_outra_empresa"
    r = await client.patch(url, json={"company_id": None, "banco_id": None})
    assert r.status_code == 200 and (r.json()["empresa"], r.json()["banco_id"]) == (None, None)
    # A conta financeira que ficou inativa depois de escolhida segue na conta (só a troca confere).
    r = await client.patch(url, json={"company_id": str(c["um"].id), "banco_id": str(c["b_um"].id)})
    assert r.status_code == 200
    c["b_um"].ativa = False
    await db.commit()
    r = await client.patch(url, json={"numero_documento": "X-1"})
    assert r.status_code == 200 and r.json()["conta_financeira"] == "conta falsa um"
    r = await client.patch(url, json={"banco_id": str(c["b_inativa"].id)})
    assert r.json()["detail"]["code"] == "banco_inativo"
    # Mês de referência apagado volta ao padrão (emissão, senão vencimento).
    r = await client.patch(url, json={"competencia": "2026-05-20"})
    assert r.json()["competencia"] == "2026-05-01"
    r = await client.patch(url, json={"competencia": None, "emissao": "2026-08-09"})
    assert r.json()["competencia"] == "2026-08-01"


# ======================================================= 4. M-1102: obrigatórios só no incluir


async def test_incluir_pede_empresa_e_categoria_e_o_resto_nao(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    sem_empresa = {k: v for k, v in _corpo(c).items() if k != "company_id"}
    sem_categoria = {k: v for k, v in _corpo(c).items() if k != "categoria_id"}
    for tipo in ("pagar", "receber"):
        r = await client.post(f"/api/financeiro/contas/{tipo}", json=sem_empresa)
        assert (r.status_code, r.json()["detail"]) == (
            422,
            {"code": "empresa_obrigatoria", "mensagem": "Escolha a empresa."},
        )
        r = await client.post(f"/api/financeiro/contas/{tipo}", json=sem_categoria)
        assert (r.status_code, r.json()["detail"]) == (
            422,
            {"code": "categoria_obrigatoria", "mensagem": "Escolha a categoria."},
        )
    assert await db.scalar(select(text("count(*)")).select_from(FinanceiroConta)) == 0
    # A prévia não pede.
    r = await client.post(
        f"{PAGAR}/previa", json={"agente_id": str(c["alfa"].id), "vencimento": "2027-01-10"}
    )
    assert r.status_code == 200, r.text
    # A conta antiga (sem Empresa nem Categoria) edita; M-1120: só paga depois de preenchidos
    # Empresa, Categoria e Centro de custo (test_financeiro_contas_m1120.py), e desfaz.
    antiga = FinanceiroConta(
        tipo="pagar", agente_id=c["alfa"].id, vencimento=date(2026, 12, 1), valor=Decimal("5")
    )
    db.add(antiga)
    await db.commit()
    url = f"{PAGAR}/{antiga.id}"
    r = await client.patch(url, json={"observacao": "editada", "numero_documento": "7"})
    assert r.status_code == 200 and r.json()["empresa"] is None, r.text
    r = await client.post(f"{url}/pago", json={"pago_em": "2026-12-10"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "falta_obrigatorio"), r.text
    completa = {k: v for k, v in _corpo(c).items() if k.endswith("_id") and k != "agente_id"}
    assert (await client.patch(url, json=completa)).status_code == 200
    r = await client.post(f"{url}/pago", json={"pago_em": "2026-12-10"})
    assert r.status_code == 200 and r.json()["situacao"] == "paga", r.text
    assert (await client.delete(f"{url}/pago")).status_code == 200


# ============================================================== 5. Situação e a bolinha


async def test_situacao_e_bolinha_pelo_dia_de_brasilia(client, db, make_user, auth_as, hoje_fixo):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    dias = {
        "vencida": HOJE - timedelta(days=1),
        "hoje": HOJE,
        "amanha": HOJE + timedelta(days=1),
        "depois": HOJE + timedelta(days=2),
    }
    for obs, dia in dias.items():
        db.add(
            FinanceiroConta(tipo="pagar", agente_id=c["alfa"].id, vencimento=dia, observacao=obs)
        )
    db.add(
        FinanceiroConta(
            tipo="pagar",
            agente_id=c["alfa"].id,
            vencimento=HOJE - timedelta(days=9),
            observacao="paga",
            pago_em=HOJE,
        )
    )
    db.add(
        FinanceiroConta(
            tipo="receber",
            agente_id=c["beta"].id,
            vencimento=HOJE - timedelta(days=3),
            valor=Decimal("1"),
            observacao="receber vencida",
        )
    )
    await db.commit()
    por = {x["observacao"]: x["situacao"] for x in (await client.get(PAGAR)).json()}
    assert por == {
        "vencida": "vencida",
        "hoje": "vencendo_hoje",
        "amanha": "em_aberto",
        "depois": "em_aberto",
        "paga": "paga",
    }
    (rec,) = (await client.get(RECEBER)).json()
    assert rec["situacao"] == "vencida"
    # A bolinha: vencida, hoje e amanhã (sem a paga), com o mesmo dia.
    assert (await client.get("/api/financeiro/contas/vencendo-count")).json() == {"count": 3}
    assert regras.situacao(FinanceiroConta(vencimento=HOJE, pago_em=None), HOJE) == "vencendo_hoje"


# ============================================================== 6. a origem


async def test_rotulo_da_origem(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    lote = ImportLote(nome="EL06", abertura=date(2026, 12, 1))
    db.add(lote)
    await db.flush()
    casos = {
        "manual": (None, None),
        "fatura": ("fatura", None),
        "conta_a_receber": ("conta_a_receber", None),
        "reembolso": ("reembolso", uuid4()),
        "comissao": ("comissao", None),
        "conferencia": ("conferencia", None),
        "devolucao": ("devolucao", None),
        "manutencao": ("manutencao", None),
        "compras": ("compras", lote.id),
        "duimp": ("duimp", lote.id),
        "antiga": (f"importacao_lote:{lote.id}", None),
        "lote sumido": ("compras", uuid4()),
        "outra": ("qualquer_outra", None),
    }
    for obs, (origem, origem_id) in casos.items():
        db.add(
            FinanceiroConta(
                tipo="pagar",
                agente_id=c["alfa"].id,
                vencimento=HOJE,
                observacao=obs,
                origem=origem,
                origem_id=origem_id,
            )
        )
    await db.commit()
    por = {x["observacao"]: x for x in (await client.get(PAGAR)).json()}
    assert {k: v["origem_rotulo"] for k, v in por.items()} == {
        "manual": None,
        "fatura": None,
        "conta_a_receber": None,
        "reembolso": "Reembolso",
        "comissao": "Comissão",
        "conferencia": "Conferência",
        "devolucao": "Devolução",
        "manutencao": "Manutenção",
        "compras": "Compras · EL06",
        "duimp": "DUIMP · EL06",
        "antiga": "Compras · EL06",
        "lote sumido": "Compras",
        "outra": None,
    }
    # A antiga devolve o id do lote (o link abre o lote); a origem gravada fica como está.
    assert (por["antiga"]["origem_id"], por["antiga"]["origem"]) == (
        str(lote.id),
        f"importacao_lote:{lote.id}",
    )
    assert por["reembolso"]["origem_id"] == str(casos["reembolso"][1])


# ============================================================== 7. os filtros


async def test_filtros_da_lista(client, db, make_user, auth_as, hoje_fixo):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    contas = {
        "a": {
            "company_id": c["um"].id,
            "categoria_id": c["aluguel"].id,
            "centro_custo_id": c["centro"].id,
        },
        "b": {"company_id": c["dois"].id, "categoria_id": c["fora"].id, "vencimento": HOJE},
        "c": {"pago_em": HOJE, "vencimento": HOJE - timedelta(days=5)},
        "d": {"vencimento": HOJE - timedelta(days=1), "company_id": c["um"].id},
    }
    for obs, campos in contas.items():
        campos.setdefault("vencimento", HOJE + timedelta(days=3))
        db.add(FinanceiroConta(tipo="pagar", agente_id=c["alfa"].id, observacao=obs, **campos))
    db.add(
        FinanceiroConta(
            tipo="receber",
            agente_id=c["beta"].id,
            vencimento=HOJE,
            valor=Decimal("1"),
            observacao="r",
            company_id=c["um"].id,
        )
    )
    await db.commit()

    async def lista(rota=PAGAR, **params):
        r = await client.get(rota, params=params)
        assert r.status_code == 200, r.text
        return sorted(x["observacao"] for x in r.json())

    um, dois = str(c["um"].id), str(c["dois"].id)
    assert await lista() == ["a", "b", "c", "d"]
    assert await lista(company_id=um) == ["a", "d"]
    assert await lista(company_id=[um, dois]) == ["a", "b", "d"]
    assert await lista(company_id=f"{dois},sem") == ["b", "c"]
    assert await lista(categoria_id="sem") == ["c", "d"]
    assert await lista(categoria_id=str(c["fora"].id)) == ["b"]
    assert await lista(centro_custo_id=str(c["centro"].id)) == ["a"]
    assert await lista(centro_custo_id="sem") == ["b", "c", "d"]
    assert await lista(situacao="vencida") == ["d"]
    assert await lista(situacao=["vencendo_hoje", "paga"]) == ["b", "c"]
    assert await lista(situacao="em_aberto") == ["a"]
    assert await lista(estado="abertas") == ["a", "b", "d"]
    assert await lista(estado="pagas") == ["c"]
    assert await lista(estado="todas", company_id=um, situacao="vencida") == ["d"]
    # Também na Receber (lá "pagas" fica vazio até o passo 4).
    assert await lista(RECEBER, company_id=um, estado="abertas") == ["r"]
    assert await lista(RECEBER, estado="pagas") == []
    assert await lista(RECEBER, situacao="vencendo_hoje") == ["r"]
    # Valor torto: 422 com a frase.
    for params in ({"company_id": "x"}, {"situacao": "atrasada"}, {"estado": "algumas"}):
        r = await client.get(PAGAR, params=params)
        assert r.status_code == 422, params


# ============================================================== 8. GET /opcoes


async def test_opcoes_listas_az_so_ativos_sem_pix(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    r = await client.get(OPCOES)
    assert r.status_code == 200, r.text
    o = r.json()
    assert set(o) == {"empresas", "categorias", "contas_financeiras", "parceiros"}
    assert [e["nome"] for e in o["empresas"]] == sorted(
        [c["um"].apelido, c["dois"].apelido], key=lambda x: x.lower()
    )
    minhas = [x for x in o["categorias"] if x["nome"].startswith(PREFIXO)]
    assert [(x["nome"], x["tipo"]) for x in minhas] == [
        ("M1101 Fora", "fora_resultado"),
        ("M1101 Grupo", "despesa"),
        ("M1101 Grupo › M1101 Aluguel", "despesa"),
        ("M1101 Receita", "receita"),
    ]
    aluguel = next(x for x in minhas if x["id"] == str(c["aluguel"].id))
    # M-1115: o grupo e o tipo dos cadastros, com o "Aparece em".
    assert aluguel["grupo_id"] == str(c["grupo_cad"])
    assert (aluguel["grupo"], aluguel["tipo_nome"], aluguel["aparece_em"]) == (
        "M1101 Grupo",
        "Despesa",
        "pagar",
    )
    assert aluguel["tipo_id"] == str(c["aluguel"].tipo_id)
    # Só as ativas do tipo banco (nem o caixa nem a inativa), com a empresa.
    assert {(x["nome"], x["empresa"], x["company_id"]) for x in o["contas_financeiras"]} == {
        ("conta falsa um", c["um"].apelido, str(c["um"].id)),
        ("conta falsa dois", c["dois"].apelido, str(c["dois"].id)),
    }
    # Parceiros ativos A–Z, sem PIX, com a Categoria sugerida do modelo.
    assert o["parceiros"] == [
        {
            "id": str(c["alfa"].id),
            "nome": "Parceiro Alfa",
            "modelo_categoria_id": str(c["aluguel"].id),
        },
        {"id": str(c["beta"].id), "nome": "parceiro beta", "modelo_categoria_id": None},
    ]
    assert "pix" not in r.text.lower() and "pix-falso" not in r.text


async def test_permissoes_das_rotas_novas(client, db, make_user, auth_as):
    c = await _cena(db)
    for permissoes in ({"financeiro_pagar": VER}, {"financeiro_receber": VER}):
        auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
        assert (await client.get(OPCOES)).status_code == 200, permissoes
    auth_as(
        await make_user(
            role=UserRole.USER,
            permissions={"financeiro_consorcio": TUDO, "empresa": TUDO, "cadastro": TUDO},
        )
    )
    r = await client.get(OPCOES)
    assert (r.status_code, r.json()["detail"]) == (
        403,
        {"code": "forbidden", "resource": "financeiro_pagar", "action": "view"},
    )
    # Os filtros são da lista: quem vê só a Receber não filtra a Pagar.
    auth_as(await make_user(role=UserRole.USER, permissions={"financeiro_receber": VER}))
    assert (await client.get(PAGAR, params={"estado": "abertas"})).status_code == 403
    assert (await client.get(RECEBER, params={"estado": "abertas"})).status_code == 200
    # Com Editar da aba: inclui com os campos novos.
    auth_as(await make_user(role=UserRole.USER, permissions={"financeiro_pagar": TUDO}))
    assert (await client.post(PAGAR, json=_corpo(c))).status_code == 201


# ============================================================== IA do Gerente

SENHA = "q" * 64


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


async def test_ia_le_as_opcoes_e_a_lista_sem_pix_e_grava_com_aviso(client, db, gerentao):
    c = await _cena(db)
    db.add(
        FinanceiroConta(
            tipo="pagar",
            agente_id=c["alfa"].id,
            vencimento=HOJE,
            company_id=c["um"].id,
            categoria_id=c["aluguel"].id,
        )
    )
    await db.commit()
    h = {"X-Gerente-Token": SENHA}
    r = await client.get(OPCOES, headers=h)
    assert r.status_code == 200 and "pix-falso" not in r.text, r.text
    r = await client.get(PAGAR, headers=h, params={"company_id": str(c["um"].id)})
    assert r.status_code == 200, r.text
    (linha,) = r.json()
    assert (linha["empresa"], linha["pagamento"]) == (c["um"].apelido, None)
    # Incluir pela IA continua pedindo o aviso (cuidado "financeiro") antes de gravar.
    r = await client.post(PAGAR, headers=h, json=_corpo(c))
    assert r.status_code == 428, r.text
    # A rota nova é só leitura: fica fora das listas de bloqueio e de cuidado.
    rota = "GET /api/financeiro/contas/opcoes"
    assert rota not in gerente_rotas.BLOQUEADAS and rota not in gerente_rotas.CUIDADOS
    assert gerente_rotas.CUIDADOS["POST /api/financeiro/contas/{tipo}"][0] == "financeiro"


# ============================================================== 9. o Histórico


async def test_historico_nomes_e_antes_depois(client, db, make_user):
    for campo, nome in (
        ("company_id", "Empresa"),
        ("categoria_id", "Categoria"),
        ("numero_documento", "Nº do documento"),
        ("competencia", "Mês de referência"),
        ("banco_id", "Conta financeira prevista"),
        ("origem_id", "Id da origem"),
    ):
        assert nomes.nome_campo(campo, "financeiro_contas") == nome, campo
    # As outras tabelas seguem com o nome de sempre.
    assert nomes.nome_campo("banco_id", "store_info") == "Banco"

    c = await _cena(db)
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN)
    token, _exp, _jti = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    try:
        r = await client.post(PAGAR, json=_corpo(c, emissao="2026-12-02"))
        assert r.status_code == 201, r.text
        url = f"{PAGAR}/{r.json()[0]['id']}"
        r = await client.patch(
            url,
            json={
                "company_id": str(c["dois"].id),
                "banco_id": str(c["b_dois"].id),
                "categoria_id": str(c["fora"].id),
                "numero_documento": "NF 9",
                "competencia": "2026-11-15",
            },
        )
        assert r.status_code == 200, r.text
        await db.commit()
    finally:
        client.cookies.clear()
    (alteracao,) = (
        await db.scalars(
            select(HistoricoAlteracao).where(
                HistoricoAlteracao.tabela == "financeiro_contas", HistoricoAlteracao.operacao == "U"
            )
        )
    ).all()
    fk_nomes = await leitura.nomes_de_fk(db, [alteracao])
    por = {x["nome"]: (x["antes"], x["depois"]) for x in leitura.campos(alteracao, fk_nomes)}
    assert por["Empresa"] == (c["um"].apelido, c["dois"].apelido)
    assert por["Categoria"] == ("M1101 Aluguel", "M1101 Fora")
    assert por["Conta financeira prevista"][1] == "conta falsa dois"
    assert por["Nº do documento"][1] == "NF 9"
    assert por["Mês de referência"] == ("01/12/2026", "01/11/2026")


# ============================================================== 10. o uso


async def test_categoria_conta_financeira_e_empresa_usadas_nao_saem(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    r = await client.post(PAGAR, json=_corpo(c, banco_id=str(c["b_um"].id)))
    assert r.status_code == 201, r.text
    r = await client.post(PAGAR, json=_corpo(c, banco_id=str(c["b_um"].id)))
    assert r.status_code == 201, r.text
    assert await regras.contas_da_categoria(db, c["aluguel"].id) == 2

    # Categoria: o excluir recusa com o motivo; a lixeira mostra o uso.
    cats = "/api/financeiro/categorias"
    r = await client.delete(f"{cats}/{c['aluguel'].id}")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "categoria_em_uso",
            # M-1117: o Parceiro modelo virou a "categoria de parceiro".
            "mensagem": "É a Categoria de contas sugerida de 1 categoria de parceiro e está em 2"
            " contas a pagar/receber; desative em vez de excluir.",
        },
    )
    r = await client.post(
        f"{cats}/excluir-varios", json={"ids": [str(c["aluguel"].id)], "so_conferir": True}
    )
    assert r.json()["detalhes"] == {
        str(
            c["aluguel"].id
        ): "categoria de contas sugerida de 1 categoria de parceiro · em 2 contas a pagar/receber"
    }
    # Só em conta: a frase curta.
    r = await client.post(PAGAR, json=_corpo(c, categoria_id=str(c["fora"].id)))
    assert r.status_code == 201
    r = await client.delete(f"{cats}/{c['fora'].id}")
    assert r.json()["detail"]["mensagem"] == (
        "Está em 1 conta a pagar/receber; desative em vez de excluir."
    )

    # Conta financeira: não sai, não muda de empresa nem deixa de ser banco.
    banco = f"/api/bancos/{c['b_um'].id}"
    r = await client.delete(banco)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Banco em uso em 2 contas a pagar/receber; troque antes de excluir",
    )
    r = await client.patch(banco, json={"company_id": str(c["dois"].id)})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Banco em uso em 2 contas a pagar/receber; a empresa não pode mudar",
    )
    r = await client.patch(banco, json={"tipo": "caixa"})
    assert r.status_code == 409 and "2 contas a pagar/receber" in r.json()["detail"]
    r = await client.post(
        "/api/bancos/excluir-varios", json={"ids": [str(c["b_um"].id)], "so_conferir": True}
    )
    assert r.json()["detalhes"] == {str(c["b_um"].id): "em uso em 2 contas a pagar/receber"}

    # Empresa (só com a conta, sem banco): a trava da chave dá o motivo.
    tres = Company(razao_social="EMPRESA FALSA TRES LTDA", apelido=f"falsa-tres-{uuid4().hex[:4]}")
    db.add(tres)
    await db.commit()
    db.add(
        FinanceiroConta(tipo="pagar", agente_id=c["beta"].id, vencimento=HOJE, company_id=tres.id)
    )
    await db.commit()
    with pytest.raises(IntegrityError) as erro:
        await db.execute(delete(Company).where(Company.id == tres.id))
    await db.rollback()
    assert companies_router._motivo_presa(erro.value) == "Tem conta a pagar ou a receber."
