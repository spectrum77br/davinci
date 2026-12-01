# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-210 item 6 (01/12/2026): a carga das malas — o Modelo digitado (16 nomes) vira o Produto
modelo (scripts/produto_modelo_carga_m210).

- O de-para é o do pedido (classificação na frente: Listrada M1 → M1 Listrada) e o destino é o
  Modelo do centro Mala.
- O PLANO é função pura: grava onde o digitado é um dos 16 (sem olhar maiúsculas nem espaços) e o
  Produto modelo está vazio; só esvazia o digitado quando o Produto modelo já é o do cadastro; não
  mexe no Produto modelo já escolhido (outro), no digitado fora dos 16 nem sem o cadastro (listas);
  conta códigos e produtos (todas as situações) por modelo.
- SIMULAR (o padrão) só lê, por uma conexão que o banco não deixa gravar.
- GRAVAR: trava e confere (o que mudou entre o plano e a trava não é mexido), a cópia antes, um
  commit só, esvazia o digitado só se ainda é o nome antigo; sem Histórico; IDEMPOTENTE; desfaz
  pela cópia.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import (
    CentroCusto,
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_MODELO, CHAVE_TAG_ENVIO
from scripts import produto_modelo_carga_m210 as carga

TAGS = (".ci", ".pi", ".sp")
DIA = date(2026, 12, 1)
COPIA = "produto_regras_backup_m210_20261201"
SCHEMA = get_settings().database_schema

# O de-para do pedido (item 6), na ordem dele.
DE_PARA = {
    "Listrada M1": "M1 Listrada",
    "Lisa M2": "M2 Lisa",
    "Chanfrada M3": "M3 Chanfrada",
    "Losangulo M4": "M4 Losangulo",
    "Mista M5": "M5 Mista",
    "Sorriso M6": "M6 Sorriso",
    "Executivo ME1": "ME1 Executivo",
    "Executivo ME2": "ME2 Executivo",
    "Brilho Listrada P1": "P1 Brilho Listrada",
    "Arco P2": "P2 Arco",
    "Fashion P3": "P3 Fashion",
    "Escudo P4": "P4 Escudo",
    "Seta P5": "P5 Seta",
    "Minecraft P6": "P6 Minecraft",
    "Onda P7": "P7 Onda",
    "Sinal P8": "P8 Sinal",
}


class _Comandos:
    """Guarda os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement.lstrip().split(None, 1)[0].upper())


# ================================================================ o plano (sem banco)


async def test_de_para_e_o_do_pedido():
    assert dict(carga.DE_PARA) == DE_PARA
    assert carga.CENTRO == "Mala"


async def test_plano_as_regras_e_as_contas_por_modelo():
    ids = {para: uuid.uuid4() for para in DE_PARA.values()}
    nova = carga.Regra
    regras = [
        nova("b019.12.24", "Listrada M1", None),
        nova("b005.12.24", "listrada  m1 ", None),  # sem olhar maiúsculas nem espaços
        nova("b020.18", "Lisa M2", ids["M2 Lisa"]),  # o resto de uma carga de antes: só esvazia
        nova("b021.18", "Lisa M2", ids["M1 Listrada"]),  # alguém escolheu outro: não mexe
        nova("b022.18", "Lisa especial", None),  # fora dos 16: não mexe
        nova("b023.18", "Sinal P8", None),  # sem o cadastro (tirado abaixo): não mexe
        nova("b024.18", "Mista M5", None),  # sem produto: muda (o digitado é do código)
        nova("b025.18", "  ", None),  # sem digitado: não é olhado
        nova("b026.18", None, None),
    ]
    produtos = [
        ("b019.12.24", "Kit Malas Listrada M1 tamanho 12.24", "A"),
        ("b019.12.24.sp", "Kit Malas Listrada M1 tamanho 12.24", "I"),
        ("b005.12.24", "Kit Malas Listrada M1 tamanho 12.24", "E"),
        ("b020.18", "Mala Lisa M2", "A"),
        ("b021.18", "Mala Lisa M2", "A"),
        ("b022.18", "Mala Lisa", "A"),
        ("b023.18", "Mala Sinal P8", "A"),
        ("dg115.ci", "Uranyx", "A"),
    ]
    destinos = {n: i for n, i in ids.items() if n != "P8 Sinal"}
    plano = carga.planejar(regras, produtos, destinos, TAGS)
    mudam = {c.base: (c.destino_nome, c.destino_id, c.so_limpa) for c in plano.mudam}
    assert mudam == {
        "b019.12.24": ("M1 Listrada", ids["M1 Listrada"], False),
        "b005.12.24": ("M1 Listrada", ids["M1 Listrada"], False),
        "b020.18": ("M2 Lisa", ids["M2 Lisa"], True),
        "b024.18": ("M5 Mista", ids["M5 Mista"], False),
    }
    assert [c.base for c in plano.com_motivo(carga.MOTIVO_OUTRO)] == ["b021.18"]
    assert [c.base for c in plano.com_motivo(carga.MOTIVO_FORA)] == ["b022.18"]
    assert [c.base for c in plano.com_motivo(carga.MOTIVO_SEM_CADASTRO)] == ["b023.18"]
    assert {c.base for c in plano.codigos} == {
        "b019.12.24",
        "b005.12.24",
        "b020.18",
        "b021.18",
        "b022.18",
        "b023.18",
        "b024.18",
    }
    por = plano.por_modelo()
    assert list(por) == list(DE_PARA.values()), "na ordem do pedido"
    assert por["M1 Listrada"] == (2, Counter({"A": 1, "I": 1, "E": 1}))
    assert por["M2 Lisa"] == (1, Counter({"A": 1}))
    assert por["M5 Mista"] == (1, Counter({"-": 1}))
    assert por["P8 Sinal"] == (0, Counter())
    t = plano.totais
    assert t["códigos com modelo digitado"] == 7
    assert t["códigos que mudam"] == 4
    assert t["produtos que mudam (total)"] == 4  # 3 do b019/b005 + 1 do b020 (b024 sem produto)
    assert (t["produtos que mudam — ativo"], t["produtos que mudam — inativo"]) == (2, 1)
    assert t["produtos que mudam — excluído no Bling"] == 1
    saida: list[str] = []
    carga.imprimir(plano, gravar=False, saida=saida.append)
    assert (
        "  Listrada M1 → M1 Listrada: 2 código(s); produtos: 1 ativo, 1 inativo, "
        "1 excluído no Bling"
    ) in saida
    assert "  Mista M5 → M5 Mista: 1 código(s); produtos: 1 sem produto" in saida
    assert "  Sinal P8 → P8 Sinal: 0 código(s); produtos: 0" in saida
    assert "\nFora dos 16 — para o dono (não mexo) (1):" in saida
    assert "  b022.18: “Lisa especial” — b022.18 — Mala Lisa" in saida


# ================================================================ com banco

# (código, digitado, produtos (sku, situação))
NO_BANCO = [
    ("b019.12.24", "Listrada M1", [("b019.12.24", "A"), ("b019.12.24.sp", "I")]),
    ("b020.18", "Lisa M2", [("b020.18", "A")]),
    ("z0362.mala", "Chanfrada M3", [("z0362.mala", "I")]),
    ("b022.18", "Lisa especial", [("b022.18", "A")]),  # fora dos 16
    ("b030.18", "Lisa M2", [("b030.18", "A")]),  # Produto modelo já escolhido (outro)
]


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    dono = await make_user(role=UserRole.ADMIN)
    pessoa = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    modelo = ProdutoCadastroTipo(nome="Modelo", chave=CHAVE_MODELO)
    mala, celular = CentroCusto(nome="Mala"), CentroCusto(nome="Celular")
    db.add_all([tag, modelo, mala, celular])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    modelos = {
        n: ProdutoCadastro(tipo_id=modelo.id, nome=n, centro_custo_id=mala.id)
        for n in DE_PARA.values()
    }
    # O mesmo nome em outro centro não é destino.
    outro_centro = ProdutoCadastro(tipo_id=modelo.id, nome="M2 Lisa", centro_custo_id=celular.id)
    db.add_all([*modelos.values(), outro_centro])
    await db.flush()
    for base, digitado, prods in NO_BANCO:
        db.add(
            ProdutoRegra(
                sku_base=base,
                modelo=digitado,
                margem_min=0.1 if base == "b019.12.24" else None,
                atualizado_por=pessoa.id,
                produto_modelo_id=modelos["M1 Listrada"].id if base == "b030.18" else None,
            )
        )
        db.add_all(
            Product(user_id=dono.id, sku=sku, name=f"Mala {base}", situacao=sit)
            for sku, sit in prods
        )
    await db.commit()
    yield SimpleNamespace(dono=dono, pessoa=pessoa, modelos=modelos, outro=outro_centro)
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def _regras(db: AsyncSession) -> dict[str, tuple]:
    rows = (
        await db.execute(
            select(ProdutoRegra.sku_base, ProdutoRegra.modelo, ProdutoRegra.produto_modelo_id)
        )
    ).all()
    return {b: (m, pm) for b, m, pm in rows}


async def test_simular_nao_grava_nada(db: AsyncSession, cena):
    # Os ids antes: a simulação desfaz a transação da sessão (os objetos do cenário expiram).
    m2_mala = cena.modelos["M2 Lisa"].id
    antes = await _regras(db)
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, gravar=False, saida=saida.append)
    assert comandos.sql and set(comandos.sql) <= {"SELECT"}, Counter(comandos.sql)
    assert feito == Counter() and await _regras(db) == antes
    assert {c.base: c.destino_nome for c in plano.mudam} == {
        "b019.12.24": "M1 Listrada",
        "b020.18": "M2 Lisa",
        "z0362.mala": "M3 Chanfrada",
    }
    # O destino é o do centro Mala (não o "M2 Lisa" de Celular).
    b020 = next(c for c in plano.mudam if c.base == "b020.18")
    assert b020.destino_id == m2_mala
    assert [c.base for c in plano.com_motivo(carga.MOTIVO_FORA)] == ["b022.18"]
    assert [c.base for c in plano.com_motivo(carga.MOTIVO_OUTRO)] == ["b030.18"]
    assert saida[0].startswith("M-210 — Produto modelo das malas: SIMULAÇÃO, nada é gravado")
    assert saida[-1] == "\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar"


async def test_a_conexao_da_simulacao_e_so_leitura(db: AsyncSession, cena, capsys):
    antes = await _regras(db)
    await carga._rodar(carga._argumentos([]))
    fora = capsys.readouterr().out
    assert "SIMULAÇÃO, nada é gravado" in fora
    assert "Listrada M1 → M1 Listrada: 1 código(s); produtos: 1 ativo, 1 inativo" in fora
    assert await _regras(db) == antes
    engine = carga._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(text(f'UPDATE "{SCHEMA}".produto_regras SET modelo = NULL'))
    finally:
        await engine.dispose()
    with pytest.raises(SystemExit):
        carga._argumentos(["--simular", "--gravar"])


async def test_gravar_guarda_a_copia_grava_num_commit_e_e_idempotente(db: AsyncSession, cena):
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    m = cena.modelos
    assert await _regras(db) == {
        "b019.12.24": (None, m["M1 Listrada"].id),
        "b020.18": (None, m["M2 Lisa"].id),
        "z0362.mala": (None, m["M3 Chanfrada"].id),
        "b022.18": ("Lisa especial", None),
        "b030.18": ("Lisa M2", m["M1 Listrada"].id),
    }
    assert feito["códigos gravados"] == 3
    assert feito["produtos (todas as tags) desses códigos"] == 4
    assert feito["códigos gravados — M1 Listrada"] == 1
    assert feito["linhas na cópia"] == 3
    # O resto da linha não muda; sem pessoa (a carga não é um pedido de pessoa).
    regra = await db.get(ProdutoRegra, "b019.12.24", populate_existing=True)
    assert (float(regra.margem_min), regra.atualizado_por) == (0.1, None)
    copia = (
        await db.execute(
            text(
                f"SELECT sku_base, modelo, produto_modelo_id, produto_modelo_novo_id, "
                f'atualizado_por FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'
            )
        )
    ).all()
    assert [tuple(r) for r in copia] == [
        ("b019.12.24", "Listrada M1", None, m["M1 Listrada"].id, cena.pessoa.id),
        ("b020.18", "Lisa M2", None, m["M2 Lisa"].id, cena.pessoa.id),
        ("z0362.mala", "Chanfrada M3", None, m["M3 Chanfrada"].id, cena.pessoa.id),
    ]
    assert f"\nGravado. Cópia das linhas em {COPIA} (3 linhas)." in saida
    # Sem Histórico: a carga não tem pessoa.
    assert (
        await db.execute(
            select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "produto_regras")
        )
    ).first() is None
    # De novo: nada muda e nenhuma cópia nova.
    saida2: list[str] = []
    plano2, feito2 = await carga.rodar(db, gravar=True, saida=saida2.append, dia=DIA)
    assert plano2.mudam == [] and feito2 == Counter()
    assert saida2[-1] == "\nNada a gravar (nenhum código muda): nenhuma cópia criada."
    n = (await db.execute(text(f'SELECT count(*) FROM "{SCHEMA}"."{COPIA}"'))).scalar_one()
    assert n == 3
    # Desfazer pela cópia (o comando da docstring) volta ao que era.
    await db.execute(
        text(
            f'UPDATE "{SCHEMA}".produto_regras r SET modelo = b.modelo, '
            "produto_modelo_id = b.produto_modelo_id, atualizado_por = b.atualizado_por, "
            f'atualizado_em = b.atualizado_em FROM "{SCHEMA}"."{COPIA}" b '
            "WHERE b.sku_base = r.sku_base"
        )
    )
    await db.commit()
    assert (await _regras(db))["b019.12.24"] == ("Listrada M1", None)


async def test_gravar_nao_mexe_no_codigo_que_mudou_entre_o_plano_e_a_trava(
    db: AsyncSession, cena, monkeypatch
):
    carregar = carga.carregar_plano

    async def carregar_e_alguem_grava(session: AsyncSession) -> carga.Plano:
        plano = await carregar(session)
        async with _db.SessionLocal() as outra:
            regra = await outra.get(ProdutoRegra, "b020.18")
            regra.produto_modelo_id = cena.modelos["M6 Sorriso"].id
            await outra.commit()
        return plano

    monkeypatch.setattr(carga, "carregar_plano", carregar_e_alguem_grava)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    regras = await _regras(db)
    assert regras["b020.18"] == ("Lisa M2", cena.modelos["M6 Sorriso"].id), "a escolha fica"
    assert regras["b019.12.24"] == (None, cena.modelos["M1 Listrada"].id)
    assert feito["códigos gravados"] == 2 and feito[carga.ROTULO_MUDARAM] == 1
    assert [c.base for c in plano.mudaram] == ["b020.18"]
    assert any(t.startswith("\nMudaram durante a carga — NÃO mexi") for t in saida)
    copia = (
        await db.execute(text(f'SELECT sku_base FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'))
    ).scalars()
    assert list(copia) == ["b019.12.24", "z0362.mala"]
