"""M-1107 (Financeiro passo 3, 18/12/2026): as junções passam pela porta única
(`financeiro_lancar.criar_conta`) e a conta guarda origem + `origem_id`.

Cobre:
1. a porta: parcelas prontas (uma = só conta; mais = parcelamento com número/total, o mesmo grupo e
   o Nº do documento "<base>/<i>"), a emissão de quem chama (vazia = hoje em Brasília), o Mês de
   referência (vazio = o da emissão), empresa/categoria/centro vazios gravados vazios, o parceiro e
   a categoria inativos aceitos, as recusas (parceiro, centro, empresa, categoria do outro tipo,
   vencimento, parcelas) sem gravar nada e o flush sem commit;
2. não duplica: o 2º lançamento do mesmo origem + origem_id é recusado (as parcelas contam como um);
   sem origem_id não há trava; o índice único parcial do banco segura o que passar por fora;
3. `financeiro_juncoes.da_juncao` (vazia sem a linha) e `tag_fornecedor.empresas_por_tag`;
4. a migration 0704 num schema rascunho (carregada do arquivo): Compras antiga → 'compras' + o id
   do lote, reembolso → origem_id = reembolso_id, a torta fica, o índice igual ao do model, marcada
   "Sistema" no Histórico, PARA com chave repetida (nada muda) e desce devolvendo como era;
5. excluir a conta em aberto solta a origem (o reembolso volta a gerar; a do lote, parcela por
   parcela) e a paga não sai.
Só dados FALSOS; nada sai do DaVinci.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as historico_sql
from app.models import Base, Company, ProdutoCadastro, ProdutoCadastroTipo, ProdutoTagFornecedor
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.services import financeiro_juncoes, financeiro_lancar, tag_fornecedor
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0704_financeiro_contas_origem_id.py"
PREFIXO = "m1107 "
HOJE = date(2026, 12, 18)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0704_m1107", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(FinanceiroJuncao))
    await db.execute(delete(FinanceiroConta))
    teste = FinanceiroCategoria.nome.startswith(PREFIXO)
    await db.execute(
        delete(FinanceiroCategoria).where(teste, FinanceiroCategoria.grupo_id.is_not(None))
    )
    await db.execute(delete(FinanceiroCategoria).where(teste))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession, monkeypatch):
    monkeypatch.setattr(financeiro_lancar, "hoje", lambda: HOJE)
    await _limpar(db)
    yield
    await db.rollback()
    await _limpar(db)


@pytest_asyncio.fixture
async def cena(db: AsyncSession) -> dict:
    """Uma empresa, categorias (despesa, receita, inativa), um centro e parceiros (um inativo)."""
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido=f"m1107-{uuid4().hex[:4]}")
    t_despesa = await cat_apoio.tipo_id(db, "despesa")
    despesa = FinanceiroCategoria(nome=f"{PREFIXO}Despesa", tipo_id=t_despesa)
    receita = FinanceiroCategoria(
        nome=f"{PREFIXO}Receita", tipo_id=await cat_apoio.tipo_id(db, "receita")
    )
    inativa = FinanceiroCategoria(nome=f"{PREFIXO}Antiga", tipo_id=t_despesa, ativa=False)
    centro = CentroCusto(nome=f"Centro M1107 {uuid4().hex[:4]}")
    alfa = FinanceiroAgente(nome="parceiro alfa")
    gama = FinanceiroAgente(nome="parceiro gama", ativo=False)
    db.add_all([empresa, despesa, receita, inativa, centro, alfa, gama])
    await db.commit()
    return {
        "empresa": empresa.id,
        "despesa": despesa.id,
        "receita": receita.id,
        "inativa": inativa.id,
        "centro": centro.id,
        "alfa": alfa.id,
        "gama": gama.id,
    }


async def _contas(db: AsyncSession) -> list[FinanceiroConta]:
    return list(
        (
            await db.execute(
                select(FinanceiroConta).order_by(
                    FinanceiroConta.vencimento, FinanceiroConta.parcela_numero
                )
            )
        )
        .scalars()
        .all()
    )


# ============================================================== 1. a porta


async def test_parcelas_prontas_viram_um_parcelamento(db, cena):
    lote = uuid4()
    contas = await financeiro_lancar.criar_conta(
        db,
        tipo="pagar",
        agente_id=cena["alfa"],
        parcelas=[
            (date(2027, 1, 10), Decimal("10000.004")),
            (date(2027, 2, 10), Decimal("10000")),
            (date(2027, 3, 10), Decimal("10000")),
        ],
        observacao="DUIMP 26/0000001-0 · lote mala04",
        origem="duimp",
        origem_id=lote,
        user_id=None,
        company_id=cena["empresa"],
        categoria_id=cena["despesa"],
        centro_custo_id=cena["centro"],
        numero_documento="mala04",
    )
    await db.commit()
    gravadas = await _contas(db)
    assert [c.id for c in gravadas] == [c.id for c in contas]
    assert [
        (
            c.numero_documento,
            c.valor,
            c.parcela_tipo,
            c.parcela_numero,
            c.parcela_total,
            c.emissao,
            c.competencia,
            c.origem,
            c.origem_id,
            c.company_id,
            c.categoria_id,
            c.centro_custo_id,
        )
        for c in gravadas
    ] == [
        (
            f"mala04/{i}",
            Decimal("10000.00"),
            "parcelamento",
            i,
            3,
            HOJE,
            date(2026, 12, 1),
            "duimp",
            lote,
            cena["empresa"],
            cena["despesa"],
            cena["centro"],
        )
        for i in (1, 2, 3)
    ]
    assert len({c.grupo_id for c in gravadas}) == 1 and gravadas[0].grupo_id is not None


async def test_uma_parcela_so_conta_e_os_vazios_ficam_vazios(db, cena):
    (conta,) = await financeiro_lancar.criar_conta(
        db,
        tipo="pagar",
        agente_id=cena["gama"],  # inativo: aceito (só precisa existir)
        parcelas=[(date(2027, 1, 10), Decimal("50"))],
        observacao="x",
        origem="devolucao",
        user_id=None,
        emissao=date(2026, 11, 30),
        categoria_id=cena["inativa"],  # inativa: aceita
        numero_documento="  ",
    )
    await db.commit()
    assert (conta.parcela_tipo, conta.parcela_numero, conta.parcela_total, conta.grupo_id) == (
        "so_conta",
        None,
        None,
        None,
    )
    assert (conta.emissao, conta.competencia) == (date(2026, 11, 30), date(2026, 11, 1))
    assert (conta.company_id, conta.centro_custo_id, conta.numero_documento, conta.origem_id) == (
        None,
        None,
        None,
        None,
    )
    # O Mês de referência dado (Comissão: o mês dela) vence o da emissão; vira o dia 1.
    (outra,) = await financeiro_lancar.criar_conta(
        db,
        tipo="pagar",
        agente_id=cena["alfa"],
        parcelas=[(date(2027, 1, 10), Decimal("1"))],
        observacao="x",
        origem="comissao",
        user_id=None,
        competencia=date(2026, 9, 15),
    )
    assert (outra.emissao, outra.competencia) == (HOJE, date(2026, 9, 1))


async def test_o_numero_do_documento_cabe_no_campo(db, cena):
    contas = await financeiro_lancar.criar_conta(
        db,
        tipo="pagar",
        agente_id=cena["alfa"],
        parcelas=[(date(2027, m, 1), Decimal("1")) for m in range(1, 11)],
        observacao="x",
        origem="duimp",
        user_id=None,
        numero_documento="L" * 80,
    )
    assert contas[9].numero_documento == "L" * 57 + "/10"
    assert all(len(c.numero_documento) <= 60 for c in contas)


@pytest.mark.parametrize(
    ("campo", "valor", "code", "status"),
    [
        ("agente_id", "nada", "agente_invalido", 422),
        ("centro_custo_id", "nada", "centro_invalido", 422),
        ("company_id", "nada", "empresa_invalida", 422),
        ("categoria_id", "receita", "categoria_outro_tipo", 422),
        ("parcelas", [], "sem_parcela", 422),
        ("parcelas", [(date(1999, 1, 1), Decimal("1"))], "vencimento", 422),
        ("parcela_tipo", "so_conta", "parcelas_invalidas", 422),
        ("frequencia", "mensal", "parcelas_invalidas", 422),
    ],
)
async def test_recusas_nao_gravam_nada(db, cena, campo, valor, code, status):
    corpo = {
        "tipo": "pagar",
        "agente_id": cena["alfa"],
        "parcelas": [(date(2027, 1, 10), Decimal("1")), (date(2027, 2, 10), Decimal("1"))],
        "observacao": "x",
        "origem": "duimp",
        "origem_id": uuid4(),
        "user_id": None,
    }
    if valor == "nada":
        valor = uuid4()
    elif valor == "receita":
        valor = cena["receita"]
    corpo[campo] = valor
    with pytest.raises(HTTPException) as erro:
        await financeiro_lancar.criar_conta(db, **corpo)
    assert erro.value.status_code == status
    assert erro.value.detail["code"] == code
    assert erro.value.detail["message"]
    await db.rollback()
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0


async def test_flush_sem_commit(db, cena):
    await financeiro_lancar.criar_conta(
        db,
        tipo="receber",
        agente_id=cena["alfa"],
        parcelas=[(date(2027, 1, 10), Decimal("1"))],
        observacao="x",
        origem="reembolso",
        user_id=None,
        categoria_id=cena["receita"],
    )
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 1
    await db.rollback()
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0


# ============================================================== 2. não duplica


async def test_o_mesmo_origem_id_nao_lanca_duas_vezes(db, cena):
    lote = uuid4()

    async def lancar(origem="compras", origem_id=lote, n=2):
        return await financeiro_lancar.criar_conta(
            db,
            tipo="pagar",
            agente_id=cena["alfa"],
            parcelas=[(date(2027, m, 10), Decimal("1")) for m in range(1, n + 1)],
            observacao="x",
            origem=origem,
            origem_id=origem_id,
            user_id=None,
        )

    await lancar()
    await db.commit()
    assert await financeiro_lancar.ja_lancado(db, "compras", lote)
    assert not await financeiro_lancar.ja_lancado(db, "duimp", lote)
    for n in (1, 2):
        with pytest.raises(HTTPException) as erro:
            await lancar(n=n)
        assert (erro.value.status_code, erro.value.detail) == (
            409,
            {"code": "ja_lancado", "message": financeiro_lancar.MSG_JA_LANCADO},
        )
        await db.rollback()
    # Outra origem com o mesmo id e outro id da mesma origem passam; sem origem_id não há trava.
    await lancar(origem="duimp")
    await lancar(origem_id=uuid4())
    await lancar(origem_id=None)
    await lancar(origem_id=None)
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 10


async def test_o_indice_do_banco_segura_o_que_passa_por_fora(db, cena):
    reembolso = uuid4()

    def conta(**mais):
        return FinanceiroConta(
            tipo="pagar",
            agente_id=cena["alfa"],
            vencimento=date(2027, 1, 10),
            valor=Decimal("1"),
            origem="reembolso",
            origem_id=reembolso,
            **mais,
        )

    db.add(conta())
    await db.commit()
    db.add(conta())
    with pytest.raises(IntegrityError, match="uq_financeiro_contas_origem_id"):
        await db.commit()
    await db.rollback()
    # Outro tipo (receber) e outra parcela passam: a chave é origem, id, tipo e parcela.
    db.add(
        FinanceiroConta(
            tipo="receber",
            agente_id=cena["alfa"],
            vencimento=date(2027, 1, 10),
            valor=Decimal("1"),
            origem="reembolso",
            origem_id=reembolso,
        )
    )
    db.add(conta(parcela_tipo="parcelamento", parcela_numero=2, parcela_total=2))
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 3


# ============================================================== 3. a regra e a empresa da tag


async def test_da_juncao_e_empresas_por_tag(db, cena):
    assert await financeiro_juncoes.da_juncao(db, "comissao") == financeiro_juncoes.Regra()
    db.add(
        FinanceiroJuncao(
            chave="devolucao",
            nome="Devolução",
            regra={},
            empresa_origem="escolher",
            empresa_padrao_id=cena["empresa"],
            categoria_id=cena["despesa"],
            centro_custo_id=cena["centro"],
        )
    )
    await db.commit()
    assert await financeiro_juncoes.da_juncao(db, "devolucao") == financeiro_juncoes.Regra(
        empresa_padrao_id=cena["empresa"],
        categoria_id=cena["despesa"],
        centro_custo_id=cena["centro"],
    )

    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    outro_tipo = ProdutoCadastroTipo(nome="Marca M1107", chave="marca_m1107")
    db.add_all([tipo, outro_tipo])
    await db.flush()
    for nome, tipo_id, empresa in (
        (".CD", tipo.id, cena["empresa"]),
        (".pi", tipo.id, None),
        (".xx", outro_tipo.id, cena["empresa"]),
    ):
        tag = ProdutoCadastro(tipo_id=tipo_id, nome=nome)
        db.add(tag)
        await db.flush()
        db.add(ProdutoTagFornecedor(produto_cadastro_id=tag.id, company_id=empresa))
    await db.commit()
    # Só as Tags de envio com empresa; o nome em minúsculas (como a Conferência procura).
    assert await tag_fornecedor.empresas_por_tag(db) == {".cd": cena["empresa"]}


# ============================================================== 4. a migration 0704


def test_0704_na_corrente():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0704_financeiro_contas_origem_id",
        "0703_financeiro_juncoes",
    )
    assert mod.INDICE == "uq_financeiro_contas_origem_id"


def _rodar(mod, passo: str):
    def _fazer(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    return _fazer


def _simular(mod):
    def _fazer(conn):
        return mod.simular(conn)

    return _fazer


async def _rascunho(db: AsyncSession, modelo: str, r: str) -> None:
    """O banco de antes da 0704: financeiro_contas (cópia sem índices, com o gatilho do
    Histórico) e as tabelas do Histórico."""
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
            f'CREATE TABLE "{r}".financeiro_contas (LIKE "{modelo}".financeiro_contas '
            "INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
        )
    )
    await db.execute(text(historico_sql.criar_gatilho(r, "financeiro_contas")))
    await db.commit()


async def _inserir(db: AsyncSession, r: str, **campos) -> UUID:
    id_ = uuid4()
    linha = {
        "id": id_,
        "tipo": "pagar",
        "vencimento": date(2027, 1, 10),
        "valor": Decimal("1"),
        "parcela_tipo": "so_conta",
        **campos,
    }
    colunas = ", ".join(linha)
    valores = ", ".join(f":{k}" for k in linha)
    await db.execute(
        text(f'INSERT INTO "{r}".financeiro_contas ({colunas}) VALUES ({valores})'), linha
    )
    return id_


async def _origens(db: AsyncSession, r: str) -> dict[UUID, tuple]:
    linhas = await db.execute(text(f'SELECT id, origem, origem_id FROM "{r}".financeiro_contas'))
    return {x[0]: (x[1], x[2]) for x in linhas.all()}


async def _indice(db: AsyncSession, schema: str) -> list[str]:
    linhas = await db.execute(
        text(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = :s AND tablename = "
            "'financeiro_contas' AND indexname = 'uq_financeiro_contas_origem_id'"
        ),
        {"s": schema},
    )
    return [x[0].replace(f'"{schema}".', "").replace(f"{schema}.", "") for x in linhas.all()]


async def test_0704_liga_as_antigas_cria_o_indice_marca_sistema_e_desce(db, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0704"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    lote, reembolso, outro = uuid4(), uuid4(), uuid4()
    try:
        parcelas = [
            await _inserir(
                db,
                r,
                origem=f"importacao_lote:{lote}",
                parcela_tipo="parcelamento",
                parcela_numero=i,
                parcela_total=3,
            )
            for i in (1, 2, 3)
        ]
        torta = await _inserir(db, r, origem="importacao_lote:abc")
        do_reembolso = await _inserir(db, r, origem="reembolso", reembolso_id=reembolso)
        ja_ligado = await _inserir(db, r, origem="reembolso", reembolso_id=outro, origem_id=outro)
        manual = await _inserir(db, r, origem=None)
        manutencao = await _inserir(db, r, origem="manutencao")
        await db.commit()

        # A simulação (os mesmos SELECTs que rodam na produção, só leitura).
        assert await (await db.connection()).run_sync(_simular(mod)) == {
            "compras": 3,
            "compras_tortas": 1,
            "reembolsos": 1,
            "repetidas": [],
        }
        await db.commit()

        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert (
            "[0704] contas de Compras ligadas ao lote: 3; de reembolso: 1; antigas de Compras "
            "sem id de lote (ficam): 1" in capsys.readouterr().out
        )
        assert await _origens(db, r) == {
            **dict.fromkeys(parcelas, ("compras", lote)),
            torta: ("importacao_lote:abc", None),
            do_reembolso: ("reembolso", reembolso),
            ja_ligado: ("reembolso", outro),
            manual: (None, None),
            manutencao: ("manutencao", None),
        }
        assert await _indice(db, r) == await _indice(db, modelo)
        assert len(await _indice(db, r)) == 1

        # O Histórico: as 4 contas pelo gatilho e UM evento "Sistema" com elas.
        evento = (
            await db.execute(
                text(
                    "SELECT req_id, ator_id, ator_nome, via, tela, n_alteracoes "
                    f'FROM "{r}".historico_evento'
                )
            )
        ).one()
        assert evento[1:] == (None, "Sistema", "sistema", "Financeiro › Contas", 4)
        mudadas = (
            await db.execute(
                text(f'SELECT tabela, operacao FROM "{r}".historico_alteracao WHERE req_id = :q'),
                {"q": evento[0]},
            )
        ).all()
        assert sorted(tuple(m) for m in mudadas) == [("financeiro_contas", "U")] * 4
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # O índice segura o 2º lançamento do mesmo lote.
        with pytest.raises(IntegrityError, match="uq_financeiro_contas_origem_id"):
            await _inserir(
                db,
                r,
                origem="compras",
                origem_id=lote,
                parcela_tipo="parcelamento",
                parcela_numero=1,
                parcela_total=3,
            )
        await db.rollback()

        # Desce: o índice sai e a origem volta como era.
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        assert await _indice(db, r) == []
        assert await _origens(db, r) == {
            **dict.fromkeys(parcelas, (f"importacao_lote:{lote}", None)),
            torta: ("importacao_lote:abc", None),
            do_reembolso: ("reembolso", None),
            ja_ligado: ("reembolso", None),
            manual: (None, None),
            manutencao: ("manutencao", None),
        }
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


async def test_0704_para_com_chave_repetida_e_nada_muda(db):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0704b"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    reembolso, lote = uuid4(), uuid4()
    try:
        await _inserir(db, r, origem="reembolso", reembolso_id=reembolso)
        await _inserir(db, r, origem="reembolso", reembolso_id=reembolso)
        await _inserir(db, r, origem=f"importacao_lote:{lote}")
        await db.commit()
        antes = await _origens(db, r)
        with pytest.raises(RuntimeError, match=r"\[0704\] PAROU: 1 chave") as erro:
            await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        assert str(reembolso) in str(erro.value)
        await db.rollback()
        assert await _origens(db, r) == antes
        assert await _indice(db, r) == []
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".historico_evento')) == 0
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
