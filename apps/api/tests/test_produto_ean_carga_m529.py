"""M-529 (06/12/2026), item 4: a carga do EAN da linha de Vendas para o produto e o Produtos 2 sem
o EAN da linha como reserva.

- O roteiro scripts/produto_ean_carga_m529.py: as regras a–e (pela função pura `planejar`), o
  repetido, as entradas que não são código e quem deixa de ver o EAN da linha; no banco, simula sem
  escrever nada, grava com a cópia, a marca e o Histórico, a segunda vez não refaz nada, para se as
  linhas mudaram, deixa de fora quem ganhou EAN no meio, o --desfazer volta (e deixa quem mexeu
  depois) e o CSV leva toda decisão.
- A etapa 2, antes e depois da marca `ean_m529` em `produto_regras_cargas`: o GET de um produto e a
  lista do Produtos 2 (`ean_efetivo`), o aviso de EAN repetido e a cópia da Tabela no ERP local
  (erp_local/reference.sql).
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local import reference as erp_reference
from app.models import (
    HistoricoEvento,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import produto_ean as pe
from scripts import produto_ean_carga_m529 as carga
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

REGRAS = "/api/produto-regras"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
DIA = date(2026, 12, 6)
COPIA_DO_DIA = "produto_regras_backup_m529_20261206"


def _dv(corpo: str) -> str:
    """O código com o dígito verificador GS1 certo no fim (pesos 3 e 1 a partir da direita)."""
    soma = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(corpo)))
    return corpo + str((10 - soma % 10) % 10)


def _e(n: int) -> str:
    """Um EAN-13 válido e falso por número (7908855 + 5 algarismos + o verificador)."""
    return _dv(f"7908855{n:05d}")


E = {n: _e(n) for n in (3, 52, 53, 54, 540, 60, 600, 61, 70, 71, 80, 81, 90, 99, 107, 1070)}
SEM_DIGITO = "7908855904578"  # o verificador certo é 9

# (nome, códigos, EAN da linha, ativa) — as linhas de Vendas do teste.
LINHAS = (
    # a) formato por código: dg052 copia; dg053 já tem o mesmo; dg054 já tem outro (d).
    ("A17", "dg052,dg053,dg054", f"dg052: {E[52]}, dg053: {E[53]}, dg054: {E[54]}", True),
    # a) o mesmo código com EANs diferentes em duas linhas: dg060 não copia; dg061 copia (a linha
    #    do produto já existe sem EAN).
    ("Linha um", "dg060,dg061", f"dg060: {E[60]}, dg061: {E[61]}", True),
    ("Linha dois", "dg060", f"dg060: {E[600]}", True),
    # a) a entrada do código vale venha da linha que vier: dg071 é código da linha sem EAN e tem
    #    a entrada na linha Kit; dg099 não é código de nenhuma linha ativa (não copia).
    ("Kit", "dg070", f"dg070: {E[70]}, dg071: {E[71]}, dg099: {E[99]}", True),
    ("Sem EAN 71", "dg071", None, True),
    # b) um EAN só, numa linha com UM número (dois códigos com a tag de envio): copia.
    ("C17 laranja", "dg107.sp,dg107.ci", E[107], True),
    # c) um EAN só, numa linha com mais de um número: não copia, lista.
    ("Fone", "a003,a004", E[3], True),
    # e) EAN inválido (dígito verificador e formato): não copia, lista.
    ("Mala 24", "b005.24,b006.24", f"b005.24: {SEM_DIGITO}, b006.24: 12A", True),
    # repetido: o EAN já é o próprio de outro número (zz9) / iria para dois números.
    ("R1", "dg080", f"dg080: {E[80]}", True),
    ("R2", "dg081", f"dg081: {E[81]}", True),
    ("R3", "dg082", f"dg082: {E[81]}", True),
    # inativa: fora da carga (o dg090.sp deixa de ver o EAN dela).
    ("Velha", "dg090", E[90], False),
    ("Sem EAN", "dg095", None, True),
)
# O EAN de cada produto antes da carga (None = a linha de produto_regras existe sem EAN).
PROPRIOS = {"dg053": E[53], "dg054": E[540], "zz9": E[80], "dg061": None}
# Os produtos do cadastro (código, situação): o kit e o da linha inativa deixam de ver o EAN da
# linha; o dg107.sp está na carga; o x1 não tem linha; o dg052.ci+a002.ci é excluído.
PRODUTOS = (
    ("dg052.ci+a001.ci", "A"),
    ("dg052.ci+a002.ci", "E"),
    ("dg090.sp", "A"),
    ("dg107.sp", "A"),
    ("x1.sp", "A"),
)
COPIAM = {"dg052": E[52], "dg061": E[61], "dg070": E[70], "dg071": E[71], "dg107": E[107]}
CONTAGENS = {
    carga.COPIA: 5,
    carga.JA_IGUAL: 1,
    carga.JA_OUTRO: 1,
    carga.DIFERENTES: 1,
    carga.VARIOS: 2,
    carga.INVALIDO: 2,
    carga.REPETIDO: 3,
    carga.SEM_EAN: 1,
}


def _linhas_puras() -> list[carga.Linha]:
    return [carga.Linha(str(i), s, n, e, a) for i, (n, s, e, a) in enumerate(LINHAS, 1)]


# ================================================================ as regras (sem banco)


def test_regras_a_e_pelo_plano():
    plano = carga.planejar(_linhas_puras(), PROPRIOS, TAGS)
    por = {n.base: n for n in plano.numeros}
    assert [n.base for n in plano.numeros] == [
        "a003",
        "a004",
        "b005.24",
        "b006.24",
        "dg052",
        "dg053",
        "dg054",
        "dg060",
        "dg061",
        "dg070",
        "dg071",
        "dg080",
        "dg081",
        "dg082",
        "dg095",
        "dg107",
    ]
    assert plano.contagens() == CONTAGENS
    assert (plano.linhas_ativas, plano.linhas_com_ean) == (12, 10)
    # Copiam: o que a carga grava (só os algarismos).
    assert {n.base: n.ean for n in plano.gravam} == COPIAM
    # a) a entrada do código, venha da linha que vier (dg071: a da linha Kit).
    assert por["dg071"].linhas == ["Sem EAN 71"]
    assert [(f.valor, f.linha, f.tipo) for f in por["dg071"].fontes] == [
        (E[71], "Kit", carga.ENTRADA)
    ]
    # a) EANs diferentes nas linhas: não copia, lista as duas.
    assert por["dg060"].situacao == carga.DIFERENTES and por["dg060"].ean is None
    assert por["dg060"].detalhe == f"{E[60]} (linha “Linha um”); {E[600]} (linha “Linha dois”)"
    # b) um EAN só, um número (dois códigos com a tag): copia.
    assert (por["dg107"].codigos, por["dg107"].ean) == (["dg107.sp", "dg107.ci"], E[107])
    assert por["dg107"].fontes[0].tipo == carga.UNICO
    # c) um EAN só, dois números: não copia, lista.
    for b in ("a003", "a004"):
        assert (por[b].situacao, por[b].ean) == (carga.VARIOS, None)
        assert por[b].detalhe == f"{E[3]} (linha “Fone”, EAN único de vários códigos)"
    # d) já tem EAN próprio: não mexe; o diferente vai para a lista.
    assert (por["dg053"].situacao, por["dg053"].ean) == (carga.JA_IGUAL, None)
    assert (por["dg054"].situacao, por["dg054"].ean) == (carga.JA_OUTRO, None)
    assert por["dg054"].detalhe == f"produto {E[540]}; linha {E[54]} (linha “A17”)"
    # e) inválido: não copia, lista com o motivo (a mensagem do cadastro).
    assert por["b005.24"].situacao == carga.INVALIDO
    assert por["b005.24"].detalhe == (
        f"“{SEM_DIGITO}” (EAN inválido: o último número (dígito verificador) não confere.;"
        " linha “Mala 24”)"
    )
    assert por["b006.24"].detalhe == (
        "“12A” (EAN inválido: use só números, com 8, 12, 13 ou 14 dígitos.; linha “Mala 24”)"
    )
    # Repetido: já é o EAN de outro produto, ou iria para dois números.
    assert por["dg080"].situacao == carga.REPETIDO
    assert por["dg080"].detalhe.endswith("o mesmo EAN iria também para zz9 (já é o EAN dele)")
    assert por["dg081"].detalhe.endswith("o mesmo EAN iria também para dg082")
    assert por["dg082"].detalhe.endswith("o mesmo EAN iria também para dg081")
    # Linha sem EAN para o código; a linha inativa não entra.
    assert por["dg095"].situacao == carga.SEM_EAN and "dg090" not in por
    # A linha de produto_regras: existe (dg061, sem EAN) ou não (dg052).
    assert (por["dg061"].existe, por["dg052"].existe) == (True, False)
    # A entrada que não é código de nenhuma linha ativa.
    assert [(o.nome, o.valor, o.linhas) for o in plano.orfas] == [("dg099", E[99], ["Kit"])]


def test_formato_por_codigo_com_o_mesmo_ean_e_o_unico_de_varios_que_bate():
    """O mesmo código em duas linhas com o MESMO EAN copia; o único de vários códigos que bate com a
    entrada do código não atrapalha; o que não bate vira "diferentes"."""
    linhas = [
        carga.Linha("1", "dg200", "Um", f"dg200: {E[52]}", True),
        carga.Linha("2", "dg200,dg201", "Dois", f"dg200: {E[52]}, dg201: {E[53]}", True),
        carga.Linha("3", "dg201,dg202", "Três", E[53], True),
        carga.Linha("4", "dg202,dg203", "Quatro", f"dg202: {E[54]}", True),
    ]
    por = {n.base: n for n in carga.planejar(linhas, {}, TAGS).numeros}
    assert (por["dg200"].situacao, por["dg200"].ean) == (carga.COPIA, E[52])
    assert (por["dg201"].situacao, por["dg201"].ean) == (carga.COPIA, E[53])
    assert por["dg202"].situacao == carga.DIFERENTES
    assert por["dg203"].situacao == carga.SEM_EAN


def test_quem_deixa_de_ver_o_ean_da_linha():
    linhas = _linhas_puras()
    plano = carga.planejar(linhas, PROPRIOS, TAGS)
    perdem = carga.perdem_a_reserva(
        linhas, PROPRIOS, list(PRODUTOS), TAGS, {n.base for n in plano.numeros}
    )
    assert perdem == [
        carga.Perde("dg052+a001", "dg052.ci+a001.ci", E[52], "A17"),
        carga.Perde("dg090", "dg090.sp", E[90], "Velha"),
    ]
    # Com EAN próprio, não perde nada.
    assert (
        carga.perdem_a_reserva(
            linhas, {**PROPRIOS, "dg090": E[90]}, [("dg090.sp", "A")], TAGS, set()
        )
        == []
    )


def test_csv_leva_toda_decisao(tmp_path: Path):
    linhas = _linhas_puras()
    plano = carga.planejar(linhas, PROPRIOS, TAGS)
    plano.perdem = carga.perdem_a_reserva(
        linhas, PROPRIOS, list(PRODUTOS), TAGS, {n.base for n in plano.numeros}
    )
    caminho = tmp_path / "m529.csv"
    carga.escrever_csv(plano, str(caminho))
    assert caminho.read_bytes().startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(caminho.read_text(encoding="utf-8-sig")), delimiter=";"))
    assert rows[0] == [
        "Número",
        "Códigos nas linhas",
        "Linhas",
        "Situação",
        "EAN da linha",
        "EAN do produto (antes)",
        "EAN copiado",
        "Detalhe",
    ]
    por = {r[0]: r for r in rows[1:]}
    assert len(rows) == 1 + 16 + 1 + 2  # números, a entrada órfã e os que deixam de ver
    assert por["dg107"] == [
        "dg107",
        "dg107.sp, dg107.ci",
        "C17 laranja",
        carga.COPIA,
        f"{E[107]} (linha “C17 laranja”)",
        "",
        E[107],
        "",
    ]
    assert por["dg054"][3:7] == [carga.JA_OUTRO, f"{E[54]} (linha “A17”)", E[540], ""]
    assert por["dg099"][3:5] == ["entrada que não é código de linha ativa (não copia)", E[99]]
    assert por["dg052+a001"][1:5] == [
        "dg052.ci+a001.ci",
        "A17",
        "fora da carga: deixa de mostrar o EAN da linha",
        E[52],
    ]


def test_constantes_batem_com_o_servico_e_o_erp():
    assert carga.CARGA == pe.CARGA_EAN_M529 == "ean_m529"
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    assert f"nome='{pe.CARGA_EAN_M529}'" in sql
    assert "ean" in erp_reference.FIELDS["pricing"]


# ================================================================ no banco


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio", Celular/Regular para as linhas, as LINHAS, os PROPRIOS (com uma
    margem no dg061, para a linha não ficar só com os padrões) e os PRODUTOS."""
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add_all([tag, raiz])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    regular = Segment(name="Regular", slug="regular", parent_id=raiz.id, sort_order=0)
    db.add(regular)
    await db.flush()
    linha = {}
    for nome, skus, ean, ativa in LINHAS:
        linha[nome] = PricingProduct(
            user_id=admin.id, sku=skus, name=nome, ean=ean, segment_id=regular.id, is_active=ativa
        )
    db.add_all(linha.values())
    for base, ean in PROPRIOS.items():
        extra = {"margem_min": 0.1} if base == "dg061" else {}
        db.add(ProdutoRegra(sku_base=base, ean=ean, **extra))
    db.add_all(
        Product(user_id=admin.id, sku=s, name=f"Produto {s}", situacao=sit, formato="S")
        for s, sit in PRODUTOS
    )
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    return SimpleNamespace(admin=admin, linha={k: v.id for k, v in linha.items()})


def _logar(client: AsyncClient, user) -> None:
    """Login de verdade (cookie), para o gatilho do Histórico gravar quem mudou."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _eans(db: AsyncSession) -> dict[str, str | None]:
    await db.commit()
    return dict((await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.ean))).tuples().all())


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m529%'"
                ),
                {"s": TEST_SCHEMA},
            )
        ).scalars()
    )


async def _apagar_copias(db: AsyncSession) -> None:
    await db.rollback()
    for nome in await _copias(db):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.commit()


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


async def _marcada(db: AsyncSession) -> bool:
    await db.commit()
    gravada = await pe.carga_gravada(db)
    await db.commit()
    return gravada


async def test_carga_simula_grava_nao_repete_e_desfaz(client, cena, db, capsys):
    _logar(client, cena.admin)  # antes da carga (o commit dela expira o objeto)
    antes = await _eans(db)
    assert antes == PROPRIOS
    try:
        # SIMULA: conta, lista e não grava nada (nem cópia, nem marca).
        plano = await carga.rodar(db, dia=DIA)
        saida = capsys.readouterr().out
        assert plano.contagens() == CONTAGENS
        assert "SIMULAÇÃO, nada é gravado" in saida
        assert "Linhas ativas de Vendas: 12 (10 com EAN). Números" in saida
        assert f"  {carga.COPIA}: 5\n" in saida and f"  {carga.REPETIDO}: 3\n" in saida
        assert f"  dg107 (códigos dg107.sp, dg107.ci) | {E[107]} | C17 laranja\n" in saida
        assert f"  dg054: produto {E[540]}; linha {E[54]} (linha “A17”)\n" in saida
        assert f"  “dg099”: {E[99]} (linha “Kit”)\n" in saida
        assert "(fora da carga, sem EAN próprio; 2 números, 1 kits):" in saida
        assert f"  dg052+a001 (dg052.ci+a001.ci): hoje mostra {E[52]}, da linha “A17”\n" in saida
        assert f"  dg090 (dg090.sp): hoje mostra {E[90]}, da linha “Velha”\n" in saida
        assert "SIMULAÇÃO — nada foi gravado. Para gravar: --gravar" in saida
        assert await _eans(db) == antes and await _copias(db) == []
        assert not await _marcada(db)

        # GRAVA: os 5, a cópia (com quem já tinha a linha), um evento do Histórico por número e
        # a marca.
        await db.commit()
        plano = await carga.rodar(db, gravar=True, dia=DIA)
        saida = capsys.readouterr().out
        assert "GRAVANDO (com a cópia antes)" in saida
        assert f"Gravado: 5 números receberam o EAN da linha. Cópia em {TEST_SCHEMA}." in saida
        assert plano.mudaram == []
        assert await _eans(db) == {**PROPRIOS, **COPIAM}
        assert await _copias(db) == [COPIA_DO_DIA]
        copia = await db.execute(
            text(
                f'SELECT sku_base, existia, ean, codigos, linhas, desfeito_em FROM "{TEST_SCHEMA}"'
                f".{COPIA_DO_DIA} ORDER BY 1"
            )
        )
        assert [tuple(x) for x in copia] == [
            ("dg052", False, E[52], "dg052", "A17", None),
            ("dg061", True, E[61], "dg061", "Linha um", None),
            ("dg070", False, E[70], "dg070", "Kit", None),
            ("dg071", False, E[71], "dg071", "Sem EAN 71", None),
            ("dg107", False, E[107], "dg107.sp, dg107.ci", "C17 laranja", None),
        ]
        assert await _eventos(db, carga.ACAO) == [f"{REGRAS}/{b}" for b in sorted(COPIAM)]
        assert await _marcada(db)
        assert (
            await db.scalar(
                select(ProdutoRegraCarga.copia).where(ProdutoRegraCarga.nome == carga.CARGA)
            )
            == COPIA_DO_DIA
        )
        # O Produtos 2 mostra o copiado como digitado.
        r = await client.get(f"{REGRAS}/dg107.sp")
        assert (r.json()["ean"], r.json()["ean_origem"]) == (E[107], "digitado")

        # A SEGUNDA VEZ não refaz nada: o --gravar recusa; a simulação diz que está gravada e não
        # acha nada para copiar.
        await db.commit()
        with pytest.raises(SystemExit, match="a carga já está gravada"):
            await carga.rodar(db, gravar=True, dia=DIA)
        await db.commit()
        plano = await carga.rodar(db, dia=DIA)
        saida = capsys.readouterr().out
        assert f"A carga JÁ está gravada (cópia {COPIA_DO_DIA}): o --gravar recusa." in saida
        assert plano.contagens()[carga.COPIA] == 0
        assert plano.contagens()[carga.JA_IGUAL] == 6
        assert await _eans(db) == {**PROPRIOS, **COPIAM}
        assert await _copias(db) == [COPIA_DO_DIA]

        # Alguém troca o dg107 e volta ao mesmo (A → B → A): a escolha é da pessoa, fica.
        for valor in (E[1070], E[107]):
            r = await client.put(f"{REGRAS}/dg107.ci", json={"ean": valor})
            assert r.status_code == 200, r.text

        # DESFAZER: a simulação mostra e não muda nada; a cópia errada é recusada.
        await db.commit()
        with pytest.raises(SystemExit, match="não achei a cópia"):
            await carga.desfazer(db, copia="produto_regras_backup_m529_19990101")
        await db.commit()
        assert await carga.desfazer(db) == 4
        saida = capsys.readouterr().out
        assert (
            f"SIMULAÇÃO do desfazer (nada muda) pela cópia {COPIA_DO_DIA}: 4 números voltam a"
            " ficar sem EAN próprio." in saida
        )
        assert f"  dg107: o EAN mudou depois da carga (agora {E[107]})\n" in saida
        assert await _eans(db) == {**PROPRIOS, **COPIAM} and await _marcada(db)

        # --desfazer --gravar: volta o EAN, tira as linhas que a carga criou, tira a marca.
        await db.commit()
        assert await carga.desfazer(db, gravar=True) == 4
        saida = capsys.readouterr().out
        assert "Desfeito: 4 números sem o EAN da carga (3 linhas que a carga criou saíram)." in (
            saida
        )
        assert await _eans(db) == {**PROPRIOS, "dg107": E[107]}
        assert await _eventos(db, carga.ACAO_DESFAZER) == [
            f"{REGRAS}/{b}" for b in ("dg052", "dg061", "dg070", "dg071")
        ]
        assert not await _marcada(db)
        assert (
            await db.scalar(
                text(
                    f'SELECT count(*) FROM "{TEST_SCHEMA}".{COPIA_DO_DIA} WHERE desfeito_em IS NULL'
                )
            )
            == 0
        )
        r = await client.get(f"{REGRAS}/dg052.sp", params={"linha": str(cena.linha["A17"])})
        assert (r.json()["ean_efetivo"], r.json()["ean_origem"]) == (E[52], "linha")

        # Desfeita, grava de novo (outra cópia no mesmo dia); a cópia antiga não se desfaz mais.
        await db.commit()
        plano = await carga.rodar(db, gravar=True, dia=DIA)
        assert len(plano.gravam) == 4
        assert await _copias(db) == [COPIA_DO_DIA, f"{COPIA_DO_DIA}_2"]
        await db.commit()
        with pytest.raises(SystemExit, match="a carga gravada agora é a da cópia"):
            await carga.desfazer(db, copia=COPIA_DO_DIA, gravar=True)
        await db.commit()
        assert await carga.desfazer(db, gravar=True) == 4
        assert await _eans(db) == {**PROPRIOS, "dg107": E[107]}
    finally:
        await _apagar_copias(db)


async def test_gravar_para_se_as_linhas_mudaram_e_deixa_quem_ganhou_ean(cena, db):
    try:
        # As linhas mudam entre a leitura e a trava: nada é gravado.
        await db.commit()
        plano, linhas = await carga.carregar_plano(db)
        await db.commit()
        await db.execute(
            text(f"UPDATE \"{TEST_SCHEMA}\".pricing_products SET ean = :e WHERE name = 'R1'"),
            {"e": f"dg080: {E[81]}"},
        )
        await db.commit()
        with pytest.raises(SystemExit, match="as linhas de Vendas mudaram"):
            await carga.aplicar(db, plano, linhas, DIA)
        await db.rollback()
        assert await _eans(db) == PROPRIOS and await _copias(db) == []

        # O dg052 ganha EAN no meio: fica de fora (vai para "mudaram"); os outros gravam.
        await db.commit()
        plano, linhas = await carga.carregar_plano(db)
        await db.commit()
        db.add(ProdutoRegra(sku_base="dg052", ean=E[54]))
        await db.commit()
        await carga.aplicar(db, plano, linhas, DIA)
        assert [(n.base, agora) for n, agora in plano.mudaram] == [("dg052", E[54])]
        assert {n.base for n in plano.gravam} == set(COPIAM) - {"dg052"}
        await db.rollback()
        assert await _eans(db) == {**PROPRIOS, "dg052": E[54]} and await _copias(db) == []
    finally:
        await _apagar_copias(db)


# ================================================================ etapa 2: antes e depois da marca


def _consulta_pricing() -> str:
    """A lista "pricing" de reference.sql (a cópia da Tabela no ERP local), no schema do teste."""
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    m = re.search(r"'pricing',(\(SELECT .*?\) t\)),\n 'certificate_skus'", sql, re.S)
    assert m, "a lista pricing sumiu de reference.sql"
    return "SELECT " + m.group(1).replace("davinci.", f'"{TEST_SCHEMA}".')


async def _do_erp(db: AsyncSession) -> dict[str, str | None]:
    valor = (await db.execute(text(_consulta_pricing()))).scalar_one()
    linhas = json.loads(valor) if isinstance(valor, str) else valor
    assert all(set(r) == erp_reference.FIELDS["pricing"] for r in linhas)
    return {r["name"]: r["ean"] for r in linhas}


async def _estado(client: AsyncClient, db: AsyncSession, cena) -> dict:
    c17, a17 = str(cena.linha["C17 laranja"]), str(cena.linha["A17"])
    um = (await client.get(f"{REGRAS}/dg107.sp", params={"linha": c17})).json()
    kit = (await client.get(f"{REGRAS}/dg052.ci+a001.ci", params={"linha": a17})).json()
    digitado = (await client.get(f"{REGRAS}/dg053.sp", params={"linha": a17})).json()
    r = await client.post(
        f"{REGRAS}/lista",
        json={
            "produtos": [
                {"sku": "dg107.sp", "linha": c17},
                {"sku": "dg052.ci+a001.ci", "linha": a17},
                {"sku": "dg053.sp", "linha": a17},
            ]
        },
    )
    assert r.status_code == 200, r.text
    lista = {s: v["ean_efetivo"] for s, v in r.json()["produtos"].items()}
    await db.commit()
    do_linha = await pe.repetidos(db, "zz1", E[107], TAGS)
    do_produto = await pe.repetidos(db, "zz1", E[80], TAGS)
    erp = await _do_erp(db)
    await db.commit()
    return {
        "get": [(x["ean"], x["ean_efetivo"], x["ean_origem"]) for x in (um, kit, digitado)],
        "lista": lista,
        "repetido_da_linha": [x.sku_base for x in do_linha],
        "repetido_do_produto": [x.sku_base for x in do_produto],
        "erp": {k: erp[k] for k in ("C17 laranja", "A17", "Velha")},
    }


async def test_etapa_2_antes_e_depois_da_marca(client, auth_as, cena, db):
    auth_as(cena.admin)
    antes = await _estado(client, db, cena)
    # Antes da carga: como hoje — o EAN da linha é a reserva e conta no aviso de repetido.
    assert antes == {
        "get": [
            (None, E[107], "linha"),
            (None, E[52], "linha"),
            (E[53], E[53], "digitado"),
        ],
        "lista": {"dg107.sp": E[107], "dg052.ci+a001.ci": E[52], "dg053.sp": E[53]},
        "repetido_da_linha": ["dg107"],
        "repetido_do_produto": ["zz9"],
        "erp": {
            "C17 laranja": E[107],
            "A17": f"dg052: {E[52]}, dg053: {E[53]}, dg054: {E[54]}",
            "Velha": E[90],
        },
    }
    # Com a marca: só o EAN do produto (o digitado) vale, no GET, na lista, no repetido e no ERP.
    db.add(ProdutoRegraCarga(nome=pe.CARGA_EAN_M529, copia=f"{COPIA_DO_DIA}_t"))
    await db.commit()
    depois = await _estado(client, db, cena)
    assert depois == {
        "get": [(None, None, None), (None, None, None), (E[53], E[53], "digitado")],
        "lista": {"dg107.sp": None, "dg052.ci+a001.ci": None, "dg053.sp": E[53]},
        "repetido_da_linha": [],
        "repetido_do_produto": ["zz9"],
        "erp": {"C17 laranja": None, "A17": None, "Velha": None},
    }


async def _linha(db: AsyncSession, pid) -> tuple[str | None, str | None]:
    await db.commit()
    row = (
        await db.execute(
            select(PricingProduct.ean, PricingProduct.description).where(PricingProduct.id == pid)
        )
    ).one()
    return row.ean, row.description


async def test_patch_da_linha_recusa_mudar_o_ean_depois_da_marca(client, auth_as, cena, db):
    """Fechamento da M-529: com a marca `ean_m529`, o PATCH da linha de Vendas recusa MUDAR o EAN
    da linha (409, frase curta, nada gravado — nem o outro campo do mesmo PATCH); o mesmo valor
    passa (vazio = null). Antes da marca, como hoje."""
    auth_as(cena.admin)
    c17, sem = cena.linha["C17 laranja"], cena.linha["Sem EAN"]
    url = "/api/pricing/products/{}".format
    # Antes da marca: muda, apaga e volta, como hoje.
    r = await client.patch(url(c17), json={"ean": E[3]})
    assert r.status_code == 200, r.text
    assert r.json()["ean"] == E[3]
    assert await _linha(db, c17) == (E[3], None)
    r = await client.patch(url(c17), json={"ean": None})
    assert r.status_code == 200, r.text
    assert await _linha(db, c17) == (None, None)
    r = await client.patch(url(c17), json={"ean": E[107]})
    assert r.status_code == 200, r.text
    assert await _linha(db, c17) == (E[107], None)

    db.add(ProdutoRegraCarga(nome=pe.CARGA_EAN_M529, copia=f"{COPIA_DO_DIA}_t"))
    await db.commit()
    recusa = {
        "code": "ean_do_produto",
        "message": "O EAN agora é do produto (Estoque › Produtos).",
    }
    # Com a marca: outro EAN, apagar e pôr EAN na linha que não tinha são recusados; nada gravado,
    # nem a descrição que foi junto.
    for pid, corpo in (
        (c17, {"ean": E[3], "description": "nova"}),
        (c17, {"ean": None}),
        (c17, {"ean": "   "}),
        (sem, {"ean": E[3]}),
    ):
        r = await client.patch(url(pid), json=corpo)
        assert r.status_code == 409, (corpo, r.text)
        assert r.json()["detail"] == recusa
    assert await _linha(db, c17) == (E[107], None)
    assert await _linha(db, sem) == (None, None)
    # O mesmo valor passa (com o outro campo), e o PATCH sem EAN segue livre.
    r = await client.patch(url(c17), json={"ean": E[107], "description": "nova"})
    assert r.status_code == 200, r.text
    assert await _linha(db, c17) == (E[107], "nova")
    # Só espaços em volta, ou vazio no lugar de null: o mesmo valor, e a linha fica como está.
    r = await client.patch(url(c17), json={"ean": f" {E[107]} "})
    assert r.status_code == 200, r.text
    r = await client.patch(url(sem), json={"ean": ""})
    assert r.status_code == 200, r.text
    assert await _linha(db, c17) == (E[107], "nova")
    assert await _linha(db, sem) == (None, None)
    r = await client.patch(url(sem), json={"ean": None, "description": "sem ean"})
    assert r.status_code == 200, r.text
    assert await _linha(db, sem) == (None, "sem ean")
    r = await client.patch(url(c17), json={"description": "outra"})
    assert r.status_code == 200, r.text
    assert await _linha(db, c17) == (E[107], "outra")
