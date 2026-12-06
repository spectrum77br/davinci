"""M-516 (06/12/2026): a carga da DUIMP dos 36 celulares sem DUIMP no cadastro.

scripts/produto_duimp_carga_m516.py grava em `produto_regras.duimp_padrao` dos 36 números FIXOS o
texto FIXO do segmento, só onde a DUIMP está vazia (NULL ou só espaços). Os testes: a simulação não
grava; gravar preenche só os vazios dos 36, com o texto exato, com cópia, marca e Histórico; quem
já tinha texto fica; o desfazer (simulado e gravado) volta exatamente o que a carga mudou e deixa o
que alguém mexeu depois; gravar duas vezes recusa; a chave nf_duimp_so_produto não muda nada.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import ast
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura
from app.models import (
    BlingKitComponent,
    HistoricoAlteracao,
    HistoricoEvento,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_regras import DUIMP_PADRAO_MAX
from app.schemas.segments import _limpar_duimp_padrao
from app.security.jwt import issue_session_token
from app.services.produto_regras import base_valida
from scripts import produto_duimp_carga_m516 as carga
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
REGRAS = "/api/produto-regras"
DIA = date(2026, 12, 6)
TEXTO = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
OUTRA = "produto importado duimp 26BR0009999999-9"
COPIA = "produto_regras_backup_m516_20261206"
_BID_DG080, _BID_KIT = 5_160_001, 5_160_002  # bling_product_id do dg080.ci e do kit kc80.ci
# A lista do pedido, escrita aqui de novo (o teste confere a constante do roteiro).
PEDIDO = (
    "dg078, dg080, dg093, dg1000, dg1002, dg1003, dg1005, dg1010, dg1011, dg1012, dg1016, dg1018,"
    " dg1019, dg1020, dg1021, dg1022, dg1023, dg1029, dg1030, dg1031, dg1032, dg1033, dg1034,"
    " dg1036, dg1037, dg1038, dg1039, dg1044, dg1045, dg1046, dg1047, dg1048, dg1049, dg1052,"
    " dg1053, dg1056"
)
NUMEROS = [n.strip() for n in PEDIDO.split(",")]
# Na cena: dg078 (linha sem DUIMP), dg080 (só espaços), dg093 (outra DUIMP: fica), dg1000 (já com
# o texto: fica) e dg999 (fora da lista: não é tocado). Os outros 32 não têm linha.
JA_TEM = {"dg093": OUTRA, "dg1000": TEXTO}
SEM_LINHA = [n for n in NUMEROS if n not in ("dg078", "dg080", "dg093", "dg1000")]
RECEBEM = [n for n in NUMEROS if n not in JA_TEM]


def _produto(dono, sku: str, formato: str = "S", situacao: str = "A", **campos) -> Product:
    return Product(
        user_id=dono.id,
        sku=sku,
        name=f"P {sku.split('.')[0]}",
        stock=1,
        min_stock=0,
        formato=formato,
        situacao=situacao,
        **campos,
    )


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """As tags de envio; os códigos (ativos e inativos, um kit com "+" e um Composto pelo Bling);
    as linhas de produto_regras de antes da carga."""
    admin = await make_user(role=UserRole.ADMIN)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".ci", ".ra", ".sp"))
    db.add_all(
        [
            _produto(admin, "dg078.ci"),
            _produto(admin, "dg078.ra"),
            _produto(admin, "dg078.sp", situacao="I"),  # inativo: não conta
            _produto(admin, "dg078.ci+a020.ci", formato="E"),
            _produto(admin, "dg078.sp+a020.sp", formato="E", situacao="E"),  # excluído
            _produto(admin, "a020.ci"),
            _produto(admin, "dg080.ci", bling_product_id=_BID_DG080),
            _produto(admin, "kc80.ci", formato="E", bling_product_id=_BID_KIT),  # Composto sem "+"
            _produto(admin, "dg1003.ci"),
        ]
    )
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == _BID_KIT)
    )
    db.add(BlingKitComponent(kit_bling_product_id=_BID_KIT, component_bling_product_id=_BID_DG080))
    db.add_all(
        [
            ProdutoRegra(sku_base="dg078", margem_min=0.1),
            ProdutoRegra(sku_base="dg080", duimp_padrao="   "),
            ProdutoRegra(sku_base="dg093", duimp_padrao=OUTRA),
            ProdutoRegra(sku_base="dg1000", duimp_padrao=TEXTO),
            ProdutoRegra(sku_base="dg999", margem_min=0.2),
        ]
    )
    await db.commit()
    yield SimpleNamespace(admin=admin)
    await db.rollback()
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == _BID_KIT)
    )
    for nome in await _copias(db):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.commit()


def _logar(client: AsyncClient, user) -> None:
    """Login de verdade (cookie), para o gatilho do Histórico gravar quem mudou."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _duimps(db: AsyncSession) -> dict[str, str | None]:
    await db.commit()
    return dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.duimp_padrao))).tuples().all()
    )


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m516%'"
                ),
                {"s": TEST_SCHEMA},
            )
        ).scalars()
    )


async def _marca(db: AsyncSession) -> str | None:
    await db.commit()
    return await db.scalar(
        select(ProdutoRegraCarga.copia).where(ProdutoRegraCarga.nome == carga.CARGA)
    )


async def _eventos(db: AsyncSession, acao: str) -> list[str]:
    await db.commit()
    return list(
        (
            await db.execute(
                select(HistoricoEvento.rota)
                .where(HistoricoEvento.acao == acao)
                .order_by(HistoricoEvento.rota)
            )
        ).scalars()
    )


async def _historico_duimp(db: AsyncSession, acao: str) -> dict[str, tuple]:
    """Por número, o (campo, antes, depois) da DUIMP que o Histórico mostra nos eventos `acao`."""
    await db.commit()
    alts = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .join(HistoricoEvento, HistoricoEvento.req_id == HistoricoAlteracao.req_id)
                .where(HistoricoAlteracao.tabela == "produto_regras", HistoricoEvento.acao == acao)
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    fk = await leitura.nomes_de_fk(db, alts)
    saida: dict[str, tuple] = {}
    for a in alts:
        campos = [
            (c["nome"], c["antes"], c["depois"])
            for c in leitura.campos(a, fk)
            if c["campo"] == "duimp_padrao"
        ]
        assert len(campos) == 1, (a.ident, campos)
        saida[a.ident["sku"]] = campos[0]
    return saida


# ================================================================ as constantes


async def test_lista_e_texto_fixos_do_pedido():
    assert list(carga.NUMEROS) == NUMEROS
    assert len(set(carga.NUMEROS)) == 36
    assert carga.TEXTO == TEXTO
    # O texto passa como está pela limpeza do cadastro (o PUT gravaria igual) e cabe no campo.
    assert _limpar_duimp_padrao(TEXTO) == TEXTO
    assert len(TEXTO) <= DUIMP_PADRAO_MAX
    # Cada número já é a chave (sem tag de envio no fim).
    assert all(base_valida(n, [".ci", ".ra", ".sp", ".pi", ".cd", ".dv"]) == n for n in NUMEROS)
    assert carga.CARGA == "duimp_celulares_m516"
    assert carga.ACAO == "Carga DUIMP dos celulares (M-516)"
    assert carga.ACAO_DESFAZER == "Desfazer carga DUIMP dos celulares (M-516)"


async def test_nao_depende_da_chave_nf_duimp_so_produto(cena, db, monkeypatch, capsys):
    # O código (fora dos textos) não lê a chave nem as settings.
    fonte = (_RAIZ / "scripts" / "produto_duimp_carga_m516.py").read_text(encoding="utf-8")
    nomes = {
        n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name) else n.name
        for n in ast.walk(ast.parse(fonte))
        if isinstance(n, ast.Attribute | ast.Name | ast.alias)
    }
    assert {"TEXTO", "NUMEROS", "rodar"} <= nomes  # o ast leu o roteiro
    assert not {"nf_duimp_so_produto", "get_settings", "regra_duimp_em_vigor"} & nomes
    saidas = []
    for ligada in (True, False):
        monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", ligada)
        assert await carga.rodar(db, dia=DIA) == 34
        saidas.append(capsys.readouterr().out)
    assert saidas[0] == saidas[1]
    assert await _copias(db) == [] and await _marca(db) is None


# ================================================================ simula, grava, desfaz


async def test_simula_grava_nao_repete_e_desfaz(client, cena, db, capsys):
    _logar(client, cena.admin)  # antes da carga (o commit dela expira o objeto)
    antes = await _duimps(db)
    assert antes == {"dg078": None, "dg080": "   ", "dg093": OUTRA, "dg1000": TEXTO, "dg999": None}

    # SIMULA: mostra número a número e não grava nada.
    assert await carga.rodar(db, dia=DIA) == 34
    saida = capsys.readouterr().out
    assert "SIMULAÇÃO (nada é gravado)" in saida
    assert f'Texto: "{TEXTO}" (59 letras). Números da lista: 36.' in saida
    # Número | linha | DUIMP hoje | vai gravar | códigos ativos | kits ativos
    assert re.search(r"dg078\s+sim\s+vazia\s+o texto\s+2\s+1\n", saida)
    assert re.search(r"dg080\s+sim\s+vazia \(só espaços\)\s+o texto\s+1\s+1\n", saida)
    assert re.search(r"dg093\s+sim\s+tem texto\s+— \(fica\)\s+0\s+0\n", saida)
    assert re.search(r"dg1000\s+sim\s+tem texto\s+— \(fica\)\s+0\s+0\n", saida)
    assert re.search(r"dg1003\s+não\s+vazia\s+o texto\s+1\s+0\n", saida)
    assert "Com linha em produto_regras: 4 de 36 (32 sem linha: a carga cria)." in saida
    assert (
        "DUIMP vazia no cadastro (recebem o texto): 34. Já têm texto (ficam como estão): 2."
        in saida
    )
    assert f'  dg093: "{OUTRA}"\n' in saida
    assert f'  dg1000: "{TEXTO}" (já é o texto da carga)\n' in saida
    assert "Códigos ativos desses números: 4; kits ativos com eles como peça: 2" in saida
    assert "dg999" not in saida
    assert await _duimps(db) == antes
    assert await _copias(db) == [] and await _marca(db) is None
    assert await _eventos(db, carga.ACAO) == []

    # GRAVA: só os vazios dos 36, com o texto exato; cópia, Histórico por produto e a marca.
    assert await carga.rodar(db, gravar=True, dia=DIA) == 34
    saida = capsys.readouterr().out
    assert "GRAVANDO" in saida
    assert (
        f"Gravados: 34 números com a DUIMP do texto (32 linhas novas em produto_regras)."
        f" Cópia em {TEST_SCHEMA}.{COPIA}." in saida
    )
    depois = await _duimps(db)
    assert depois == {**dict.fromkeys(RECEBEM, TEXTO), **JA_TEM, "dg999": None}
    assert await db.scalar(
        select(ProdutoRegra.margem_min).where(ProdutoRegra.sku_base == "dg078")
    ) == Decimal("0.1")
    assert await _copias(db) == [COPIA]
    copia = (
        await db.execute(
            text(
                f'SELECT sku_base, duimp_padrao, existia, desfeito_em FROM "{TEST_SCHEMA}".{COPIA}'
                " ORDER BY 1"
            )
        )
    ).all()
    assert {b: (d, e, f) for b, d, e, f in copia} == {
        "dg078": (None, True, None),
        "dg080": ("   ", True, None),
        **dict.fromkeys(SEM_LINHA, (None, False, None)),
    }
    assert await _marca(db) == COPIA
    assert await _eventos(db, carga.ACAO) == sorted(f"{REGRAS}/{b}" for b in RECEBEM)
    hist = await _historico_duimp(db, carga.ACAO)
    assert set(hist) == set(RECEBEM)
    assert hist["dg078"] == ("DUIMP padrão", "—", TEXTO)
    assert hist["dg1056"] == ("DUIMP padrão", "—", TEXTO)
    assert all(h[0] == "DUIMP padrão" and h[2] == TEXTO for h in hist.values())
    # A API do cadastro devolve o texto para qualquer tag do número.
    for sku in ("dg078.ci", "dg078.sp", "dg1056.ci"):
        r = await client.get(f"{REGRAS}/{sku}")
        assert r.status_code == 200 and r.json()["duimp_padrao"] == TEXTO, sku
    assert (await client.get(f"{REGRAS}/dg093.ci")).json()["duimp_padrao"] == OUTRA

    # Gravar duas vezes: recusa, nada muda.
    with pytest.raises(SystemExit, match="a carga já está gravada"):
        await carga.rodar(db, gravar=True, dia=DIA)
    assert await _duimps(db) == depois and await _copias(db) == [COPIA]
    await carga.rodar(db, dia=DIA)
    assert f"A carga JÁ está gravada (cópia {COPIA}): o --gravar recusa." in (
        capsys.readouterr().out
    )

    # Depois da carga: o dg1002 ganha outro texto (fica); o dg1003 vai a outro e volta ao da
    # carga pelo cadastro (a escolha é da pessoa, o desfazer não mexe).
    await db.execute(
        text(f'UPDATE "{TEST_SCHEMA}".produto_regras SET duimp_padrao = :d WHERE sku_base = :b'),
        {"d": "duimp da pessoa", "b": "dg1002"},
    )
    await db.commit()
    for valor in (OUTRA, TEXTO):
        r = await client.put(f"{REGRAS}/dg1003.ci", json={"duimp_padrao": valor})
        assert r.status_code == 200, r.text
    capsys.readouterr()

    # DESFAZER simulado: mostra e não grava.
    assert await carga.desfazer(db) == 32
    saida = capsys.readouterr().out
    assert "SIMULAÇÃO DO DESFAZER (nada é gravado)" in saida
    assert (
        f"Pela cópia {COPIA}: 32 números voltam à DUIMP de antes (30 linhas que a carga criou"
        " podem sair)." in saida
    )
    assert '  mexido depois da carga (fica como está): dg1002 = "duimp da pessoa"' in saida
    assert f'  mexido depois da carga (fica como está): dg1003 = "{TEXTO}"' in saida
    agora = await _duimps(db)
    assert agora == {**depois, "dg1002": "duimp da pessoa"}
    assert await _marca(db) == COPIA
    assert await _eventos(db, carga.ACAO_DESFAZER) == []

    # Cópia que não existe: nada.
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db, gravar=True, copia="produto_regras_backup_m516_19990101")

    # DESFAZER gravado: volta exatamente o de antes; as linhas que a carga criou saem.
    assert await carga.desfazer(db, gravar=True) == 32
    saida = capsys.readouterr().out
    assert f"Desfeito pela cópia {COPIA}: 32 números voltaram à DUIMP de antes (30 linhas" in saida
    assert (
        f'Mexidos depois da carga (ficaram como estão): dg1002 = "duimp da pessoa",'
        f' dg1003 = "{TEXTO}"' in saida
    )
    assert await _duimps(db) == {
        "dg078": None,
        "dg080": "   ",
        "dg093": OUTRA,
        "dg1000": TEXTO,
        "dg999": None,
        "dg1002": "duimp da pessoa",
        "dg1003": TEXTO,
    }
    assert await _marca(db) is None
    voltaram = sorted(f"{REGRAS}/{b}" for b in RECEBEM if b not in ("dg1002", "dg1003"))
    assert await _eventos(db, carga.ACAO_DESFAZER) == voltaram
    assert (await _historico_duimp(db, carga.ACAO_DESFAZER))["dg078"] == (
        "DUIMP padrão",
        TEXTO,
        "—",
    )
    assert (
        await db.scalar(
            text(f'SELECT count(*) FROM "{TEST_SCHEMA}".{COPIA} WHERE desfeito_em IS NULL')
        )
        == 0
    )

    # Desfeita, pode gravar de novo (outra cópia no mesmo dia): agora 32 vazios.
    assert await carga.rodar(db, gravar=True, dia=DIA) == 32
    assert await _copias(db) == [COPIA, f"{COPIA}_2"]
    assert await _marca(db) == f"{COPIA}_2"
    # Com a carga de agora gravada, desfazer a cópia antiga é recusado.
    with pytest.raises(SystemExit, match="a carga gravada agora é a da cópia"):
        await carga.desfazer(db, gravar=True, copia=COPIA)
    assert await carga.desfazer(db, gravar=True) == 32
    assert await _marca(db) is None


async def test_desfazer_sem_carga_nao_faz_nada(cena, db):
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db)
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db, gravar=True)
    assert await _copias(db) == []


async def test_copia_so_com_desfazer():
    with pytest.raises(SystemExit) as e:
        carga.main(["--copia", COPIA])
    assert e.value.code == 2
