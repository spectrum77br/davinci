"""M-186 e M-187 (30/11/2026): o servidor do cadastro do Produtos 2.

- M-186: EAN digitado no cadastro (`produto_regras.ean`, migration 0533), no molde do Modelo da
  M-142: pelo código sem a tag (dg054.sp → dg054; z2813.mala → z2813.mala); o GET devolve `ean`,
  `ean_efetivo` (o digitado, senão o da linha da Tabela de Preços pela regra do ERP) e `ean_origem`;
  o PUT grava só os algarismos (tira espaços e hífens; 8, 12, 13 ou 14; dígito verificador GS1;
  tudo zero recusado), com as mensagens exatas; null ou vazio apaga; só administrador; EAN que vale
  em OUTRO código grava e avisa (até 3, A–Z, " e mais N"); entra no Histórico como "EAN".
- M-187: a Garantia (meses) do cadastro é a da linha (`linha.garantia_meses`, `linha.nome`) e
  `garantia_origem` ("certificado" quando o certificado DA LINHA tem garantia — o de
  pricing._garantia_e_validade_pelo_certificado, pelos códigos da linha —, "linha", None sem
  linha), com o rótulo dele em `garantia_certificado`, também na resposta da escolha do
  Certificado.
- A migration 0533 sobe igual ao modelo, desce e sobe de novo; uma ponta só.
Os exemplos do pedido: z2813.mala digitando 7908855904746 avisa b026.24; 7908855904745 recusado
pelo dígito verificador; dg054.sp mostra 7908855913168 da linha; dg107.sp garantia 12; z2813.mala
vazia. Só dados FALSOS (os números do pedido, sem rede).
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    HistoricoAlteracao,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import produto_ean as pe
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
FORMATO = "EAN inválido: use só números, com 8, 12, 13 ou 14 dígitos. Nada foi gravado."
DIGITO = "EAN inválido: o último número (dígito verificador) não confere. Nada foi gravado."
EAN_B026 = "7908855904746"
EAN_DG054 = "7908855913168"


def _dv(corpo: str) -> str:
    """O código com o dígito verificador GS1 certo no fim (pesos 3 e 1 a partir da direita)."""
    soma = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(corpo)))
    return corpo + str((10 - soma % 10) % 10)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (a chave sku_base), Celular/Regular e Mala/mala despacho para as
    linhas, um administrador e quem só vê. As linhas do pedido (com os EANs de 30/11/2026): A17 Pro
    Max (dg052,dg053,dg054), C17 (dg106,dg107,dg108; garantia 12) e ABS 24 (b005.24, b026.24…;
    garantia 3). Os produtos do Bling: b026.24 excluído/inativo, dg054.sp, dg107.sp, z2813.mala."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    raiz_cel = Segment(name="Celular", slug="celular", sort_order=0)
    raiz_mala = Segment(name="Mala", slug="mala", sort_order=1)
    db.add_all([tag, raiz_cel, raiz_mala])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    regular = Segment(name="Regular", slug="regular", parent_id=raiz_cel.id, sort_order=0)
    despacho = Segment(name="mala despacho", slug="despacho", parent_id=raiz_mala.id, sort_order=0)
    db.add_all([regular, despacho])
    await db.flush()

    def linha(sku: str, nome: str, ean: str | None, meses: int | None, seg: Segment):
        return PricingProduct(
            user_id=admin.id, sku=sku, name=nome, ean=ean, garantia_meses=meses, segment_id=seg.id
        )

    a17 = linha(
        "dg052,dg053,dg054",
        "uranyx A17 pro max 12.128",
        "dg052: 7908855913182, dg053: 7908855913175, dg054: 7908855913168",
        12,
        regular,
    )
    c17 = linha(
        "dg106,dg107,dg108",
        "uranyx C17 16.128",
        "dg106: 7908855929152, dg107: 7908855929169, dg108: 7908855929176",
        12,
        regular,
    )
    abs24 = linha(
        "b005.24,b026.24",
        "ABS 24",
        "b005.24: 7908855904579, b026.24: 7908855904746",
        3,
        despacho,
    )
    db.add_all([a17, c17, abs24])
    db.add_all(
        Product(user_id=admin.id, sku=s, name=n, situacao=sit, formato="S")
        for s, n, sit in (
            ("b026.24", "Mala Chanfrada M3 tamanho 24 - Prata", "E"),
            ("b005.24", "Mala ABS tamanho 24 - Preta", "A"),
            ("dg054.sp", "Uranyx A17 Pro Max 12.128 - Branco", "A"),
            ("dg054.ra", "Uranyx A17 Pro Max 12.128 - Branco", "A"),
            ("dg107.sp", "Uranyx C17 16.128 - Laranja", "A"),
            ("z2813.mala", "Mala Chanfrada M3 tamanho 24 - Prata AVULSO SALVADO", "A"),
        )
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
    return SimpleNamespace(admin=admin, leitor=leitor, a17=a17, c17=c17, abs24=abs24)


@pytest_asyncio.fixture
async def certs(db: AsyncSession):
    """Cria certificações (com a coluna SKU) e apaga no fim (a coluna SKU sai em cascata)."""
    criados = []

    async def _novo(produto: str, modelo: str | None, skus=(), **campos) -> FinanceiroSuprimentos:
        campos.setdefault("certificado", "anatel")
        row = FinanceiroSuprimentos(produto=produto, modelo=modelo, **campos)
        db.add(row)
        await db.flush()
        for s in skus:
            db.add(FinanceiroSuprimentoSku(sku=s, suprimento_id=row.id))
        await db.commit()
        await db.refresh(row)
        criados.append(row.id)
        return row

    yield _novo
    await db.rollback()
    await db.execute(
        PricingProduct.__table__.update()
        .where(PricingProduct.__table__.c.certificacao_id.in_(criados))
        .values(certificacao_id=None)
    )
    await db.execute(delete(FinanceiroSuprimentos).where(FinanceiroSuprimentos.id.in_(criados)))
    await db.commit()


async def _get(client: AsyncClient, sku: str, linha=None) -> dict:
    r = await client.get(f"{ROTA}/{sku}", params={"linha": str(linha.id)} if linha else {})
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict, linha=None):
    return await client.put(
        f"{ROTA}/{sku}", json=corpo, params={"linha": str(linha.id)} if linha else {}
    )


def _ean(d: dict) -> tuple:
    return d["ean"], d["ean_efetivo"], d["ean_origem"]


async def _digitado(db: AsyncSession, base: str) -> str | None:
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    return regra.ean if regra is not None else None


# ================================================================ M-186: o EAN


def test_validacao_e_as_mensagens_exatas():
    assert (pe.MSG_FORMATO, pe.MSG_DIGITO) == (FORMATO, DIGITO)
    assert pe.limpar(EAN_B026) == EAN_B026
    # Tira espaços e hífens (também os de fora) e grava só os algarismos.
    assert pe.limpar(" 7908855-904746 ") == EAN_B026
    assert pe.limpar("7908 8559 0474 6") == EAN_B026
    assert pe.limpar(int(EAN_B026)) == EAN_B026
    # 8, 12, 13 e 14 dígitos com o verificador certo.
    for corpo in ("9638507", "03600029145", "790885590474", "1001234567890"):
        assert pe.limpar(_dv(corpo)) == _dv(corpo), corpo
    # Vazio apaga.
    for vazio in (None, "", "   "):
        assert pe.limpar(vazio) is None
    for ruim, msg in (
        ("7908855904745", DIGITO),  # o exemplo do pedido
        ("0000000000000", DIGITO),  # tudo zero: a segunda
        ("00000000", DIGITO),
        ("123", FORMATO),
        ("79088559O4746", FORMATO),  # letra O no lugar do zero
        ("790885590475", DIGITO),  # 12 dígitos, verificador errado
        ("79088559047461", DIGITO),  # 14 dígitos, verificador errado
        ("79088559047", FORMATO),  # 11 dígitos
        ("790885590474612", FORMATO),  # 15 dígitos
        ("７９０８８５５９０４７４６", FORMATO),  # algarismos de largura cheia não são 0-9
        ("-", FORMATO),
        ("7908855904746.0", FORMATO),
        (True, FORMATO),
        (7908855904746.0, FORMATO),
        (["7908855904746"], FORMATO),
    ):
        with pytest.raises(pe.EanInvalidoError) as e:
            pe.limpar(ruim)
        assert str(e.value) == msg, ruim


def test_o_ean_da_linha_pela_regra_do_erp():
    """price_table._line_code/_ean_for: o SKU inteiro, antes do "+", a família; um EAN só vale
    para todos os códigos da linha."""
    linha = SimpleNamespace(
        sku="dg052,dg053, DG054", ean="dg052: 1, dg053: 2, dg054: 7908855913168"
    )
    assert pe.ean_da_linha(linha, "dg054.sp") == EAN_DG054
    assert pe.ean_da_linha(linha, "DG054.RA") == EAN_DG054
    assert pe.ean_da_linha(linha, "dg055.sp") == ""
    assert pe.ean_da_linha(None, "dg054.sp") == ""
    mala = SimpleNamespace(sku="b005,b005.20", ean="b005: 111, b005.20: 222")
    assert pe.ean_da_linha(mala, "b005.20") == "222"
    assert pe.ean_da_linha(mala, "b005.24") == "111"
    kit = SimpleNamespace(sku="b057.20+a075+bp003+a076", ean="b057.20+a075+bp003+a076: 333")
    assert pe.ean_da_linha(kit, "b057.20+a075+bp003+a076") == "333"
    um_so = SimpleNamespace(sku="i238,i239", ean=" 7908855900007 ")
    assert pe.ean_da_linha(um_so, "i239.sp") == "7908855900007"
    assert pe.efetivo(None, "") == pe.Efetivo(None, None)
    assert pe.efetivo("1", "2") == pe.Efetivo("1", "digitado")
    assert pe.efetivo(None, "2") == pe.Efetivo("2", "linha")


async def test_dg054_mostra_o_da_linha_e_z2813_nada(client, auth_as, cena):
    auth_as(cena.admin)
    d = await _get(client, "dg054.sp", cena.a17)
    assert d["sku_base"] == "dg054"
    assert _ean(d) == (None, EAN_DG054, "linha")
    assert d["ean_aviso"] is None and d["pode_editar"] is True
    d = await _get(client, "z2813.mala")
    assert (d["sku_base"], *_ean(d)) == ("z2813.mala", None, None, None)


async def test_digitado_grava_so_os_algarismos_por_codigo_e_volta_o_da_linha_ao_apagar(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    outro = _dv("789000000001")
    r = await _put(client, "dg054.sp", {"ean": f" {outro[:4]}-{outro[4:8]} {outro[8:]} "}, cena.a17)
    assert r.status_code == 200, r.text
    d = r.json()
    assert _ean(d) == (outro, outro, "digitado") and d["avisos"] == [] and d["ean_aviso"] is None
    assert await _digitado(db, "dg054") == outro
    # Vale em todas as tags do mesmo código.
    assert _ean(await _get(client, "dg054.ra", cena.a17)) == (outro, outro, "digitado")
    # Só muda o EAN: nada mais da linha de regras.
    regra = await db.get(ProdutoRegra, "dg054", populate_existing=True)
    assert (regra.modelo, regra.duimp_padrao, regra.margem_min, regra.cor_id) == (None,) * 4
    # Em branco (null ou "") apaga: volta o da linha.
    for vazio in ("", None):
        r = await _put(client, "dg054.sp", {"ean": vazio}, cena.a17)
        assert r.status_code == 200, r.text
        assert _ean(r.json()) == (None, EAN_DG054, "linha")
        assert await _digitado(db, "dg054") is None
    # Apagar o que não existe não cria nada.
    r = await _put(client, "z2813.mala", {"ean": ""})
    assert r.status_code == 200 and _ean(r.json()) == (None, None, None)
    assert await db.get(ProdutoRegra, "z2813.mala") is None
    # O kit tem o seu.
    kit = _dv("789000000002")
    r = await _put(client, "dg054.sp+a020.sp", {"ean": kit})
    assert r.status_code == 200 and r.json()["sku_base"] == "dg054+a020"
    assert await _digitado(db, "dg054+a020") == kit and await _digitado(db, "dg054") is None


async def test_recusas_nao_gravam_e_so_o_administrador_grava(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "z2813.mala", {"ean": EAN_B026})).status_code == 200
    for ruim, msg in (
        ("7908855904745", DIGITO),
        ("0000000000000", DIGITO),
        ("123", FORMATO),
        ("7908855904746a", FORMATO),
        (12.5, FORMATO),
    ):
        r = await _put(client, "z2813.mala", {"ean": ruim})
        assert r.status_code == 400, ruim
        assert r.json()["detail"] == {"code": "ean_invalido", "message": msg}, ruim
        assert await _digitado(db, "z2813.mala") == EAN_B026, ruim
    auth_as(cena.leitor)
    d = await _get(client, "z2813.mala")
    assert d["pode_editar"] is False and _ean(d) == (EAN_B026, EAN_B026, "digitado")
    assert (await _put(client, "z2813.mala", {"ean": ""})).status_code == 403
    assert (await _put(client, "dg107.sp", {"ean": _dv("789000000003")})).status_code == 403
    assert await _digitado(db, "z2813.mala") == EAN_B026
    assert await db.get(ProdutoRegra, "dg107") is None


async def test_z2813_digitando_o_ean_da_b026_grava_e_avisa(client, auth_as, cena, db):
    """O exemplo do pedido: b026.24 está EXCLUÍDA no Bling (inativa no ERP) e conta."""
    auth_as(cena.admin)
    r = await _put(client, "z2813.mala", {"ean": EAN_B026})
    assert r.status_code == 200, r.text
    d = r.json()
    aviso = "Atenção: o mesmo EAN está em b026.24 (Mala Chanfrada M3 tamanho 24 - Prata)."
    assert _ean(d) == (EAN_B026, EAN_B026, "digitado")
    assert d["ean_aviso"] == aviso and d["avisos"] == [aviso]
    assert await _digitado(db, "z2813.mala") == EAN_B026
    # O GET não repete o aviso.
    assert (await _get(client, "z2813.mala"))["ean_aviso"] is None
    # O próprio código (outra tag) não conta: dg054 digitando o EAN da linha dele não avisa.
    r = await _put(client, "dg054.ra", {"ean": EAN_DG054}, cena.a17)
    assert r.status_code == 200 and r.json()["ean_aviso"] is None
    # O EAN de dg054 digitado conta para os outros (o digitado vence o da linha deles).
    r = await _put(client, "dg107.sp", {"ean": EAN_DG054}, cena.c17)
    assert r.json()["ean_aviso"] == (
        "Atenção: o mesmo EAN está em dg054 (Uranyx A17 Pro Max 12.128 - Branco)."
    )
    # b026.24 com outro EAN digitado: o da linha dela deixa de valer e não avisa mais.
    r = await _put(client, "b026.24", {"ean": _dv("789000000004")}, cena.abs24)
    assert r.status_code == 200, r.text
    r = await _put(client, "z2813.mala", {"ean": EAN_B026})
    assert r.json()["ean_aviso"] is None and r.json()["avisos"] == []


async def test_repetido_cita_ate_tres_em_ordem_e_mais_n(client, auth_as, cena, db):
    auth_as(cena.admin)
    novo = _dv("789000000005")
    # Dois códigos com o mesmo EAN digitado: "x e y".
    for sku in ("dg107.sp", "b005.24"):
        assert (await _put(client, sku, {"ean": novo})).status_code == 200
    r = await _put(client, "z2813.mala", {"ean": novo})
    assert r.json()["ean_aviso"] == (
        "Atenção: o mesmo EAN está em b005.24 (Mala ABS tamanho 24 - Preta) e "
        "dg107 (Uranyx C17 16.128 - Laranja)."
    )
    # Mais três (um sem produto no Bling: só o código): até 3 em A–Z e " e mais N".
    for sku in ("a001.sp", "dg054.sp", "zz9"):
        assert (await _put(client, sku, {"ean": novo})).status_code == 200
    r = await _put(client, "z2813.mala", {"ean": f"{novo[:6]}-{novo[6:]}"})
    assert r.json()["ean_aviso"] == (
        "Atenção: o mesmo EAN está em a001, b005.24 (Mala ABS tamanho 24 - Preta), "
        "dg054 (Uranyx A17 Pro Max 12.128 - Branco) e mais 2."
    )
    # Sem repetido: nada.
    assert pe.aviso_repetido([]) is None


async def test_historico_mostra_ean(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await _put(client, "dg054.sp", {"ean": EAN_DG054}, cena.a17)).status_code == 200
    assert (await _put(client, "dg054.ra", {"ean": ""}, cena.a17)).status_code == 200
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_regras")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["I", "U"]
    fk = await leitura.nomes_de_fk(db, alteracoes)
    mudou = next(c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == "ean")
    assert mudou == {"campo": "ean", "nome": "EAN", "antes": EAN_DG054, "depois": "—"}
    assert alteracoes[1].rotulo == "dg054" and nomes.nome_campo("ean") == "EAN"


# ================================================================ M-187: Garantia (meses)


async def test_garantia_da_linha_com_nome_e_origem(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    d = await _get(client, "dg107.sp", cena.c17)
    assert (d["linha"]["garantia_meses"], d["linha"]["nome"], d["garantia_origem"]) == (
        12,
        "uranyx C17 16.128",
        "linha",
    )
    # Sem linha: vazia, sem origem.
    d = await _get(client, "z2813.mala")
    assert (d["linha"], d["garantia_origem"]) == (None, None)
    # 0 = sem garantia; vazio = não cadastrada (com linha, a origem continua "linha").
    for meses in (0, None):
        cena.c17.garantia_meses = meses
        await db.commit()
        d = await _get(client, "dg107.sp", cena.c17)
        assert (d["linha"]["garantia_meses"], d["garantia_origem"]) == (meses, "linha")


async def test_garantia_do_certificado_tambem_na_resposta_da_escolha(
    client, auth_as, cena, db: AsyncSession, certs
):
    auth_as(cena.admin)
    sem = await certs("smartphone 4G", "USM010", numero="07197-26-00001")
    com = await certs("smartphone 4G", "USM011", numero="07197-26-00002", garantia_meses=6)
    # Certificado sem garantia: a da linha.
    r = await _put(client, "dg107.sp", {"certificado_id": str(sem.id)}, cena.c17)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["linha"]["garantia_meses"], d["garantia_origem"], d["garantia_certificado"]) == (
        12,
        "linha",
        None,
    )
    # Com garantia: passa às linhas dele e a origem é o certificado — já na resposta do PUT.
    r = await _put(client, "dg107.sp", {"certificado_id": str(com.id)}, cena.c17)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["linha"]["garantia_meses"], d["garantia_origem"]) == (6, "certificado")
    assert d["certificado"]["garantia_meses"] == 6
    assert d["certificado"]["rotulo"] == "smartphone 4G — USM011 — Anatel 07197-26-00002"
    assert d["garantia_certificado"] == "smartphone 4G — USM011 — Anatel 07197-26-00002"
    assert (await _get(client, "dg107.ra", cena.c17))["garantia_origem"] == "certificado"
    # Sem linha, mesmo com o certificado com garantia: vazia (o módulo Garantias lê a linha).
    await certs("mala", "MB1", skus=["z2813"], numero="012345/2026", garantia_meses=12)
    d = await _get(client, "z2813.mala")
    assert (
        d["certificado"]["garantia_meses"],
        d["linha"],
        d["garantia_origem"],
        d["garantia_certificado"],
    ) == (12, None, None, None)


async def test_garantia_pelo_certificado_da_linha_nao_o_da_familia(
    client, auth_as, cena, db: AsyncSession, certs
):
    """Revisão de 30/11/2026: a origem da garantia segue o certificado DA LINHA
    (certificacao_produto.certificado_efetivo pelos códigos dela) — o que passa a garantia às linhas
    (pricing._garantia_e_validade_pelo_certificado, produtos_do_certificado) — e não o do produto
    pela família (o do menu). As cores da mesma linha, com o mesmo número, têm a mesma origem."""
    auth_as(cena.admin)
    a = await certs("smartphone 4G", "USM020", numero="07197-26-00020", skus=["dg106"])
    b = await certs("smartphone 4G", "USM021", numero="07197-26-00021", garantia_meses=6)
    rotulo_b = "smartphone 4G — USM021 — Anatel 07197-26-00021"

    def garantia(d: dict) -> tuple:
        return d["linha"]["garantia_meses"], d["garantia_origem"], d["garantia_certificado"]

    # 1) dg107 no B (com garantia) e dg106 no A (sem): os códigos da linha C17 em certificados
    # diferentes na coluna SKU → o da linha é o gravado nela (nenhum) e o B não passa a dele. O
    # menu de dg107.sp mostra o B, mas a garantia (12) é a da linha.
    r = await _put(client, "dg107.sp", {"certificado_id": str(b.id)}, cena.c17)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["certificado"]["id"], d["certificado"]["garantia_meses"]) == (str(b.id), 6)
    assert garantia(d) == (12, "linha", None)
    await db.refresh(cena.c17)
    assert cena.c17.garantia_meses == 12
    for sku, menu in (("dg107.sp", str(b.id)), ("dg106.sp", str(a.id))):
        g = await _get(client, sku, cena.c17)
        assert (g["certificado"]["id"], *garantia(g)) == (menu, 12, "linha", None), sku
    # 2) dg106 desmarcado: o B é o único da coluna SKU na linha → o da linha é o B, que passa a
    # garantia dele (6). dg106.sp fica sem certificado no menu, mas a garantia é a do B.
    r = await _put(client, "dg106.sp", {"certificado_id": None}, cena.c17)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["certificado"]["id"], d["certificado"]["origem"]) == (None, "nenhum")
    assert garantia(d) == (6, "certificado", rotulo_b)
    await db.refresh(cena.c17)
    assert cena.c17.garantia_meses == 6
    for sku in ("dg106.sp", "dg107.sp", "dg108.sp"):
        assert garantia(await _get(client, sku, cena.c17)) == (6, "certificado", rotulo_b), sku


# ================================================================ migration 0533

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0533", _VERSOES / "0533_produto_ean.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _estrutura(db: AsyncSession, schema: str) -> dict:
    """A coluna e o CHECK do EAN em produto_regras (sem o schema)."""
    p = {"s": schema}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, character_maximum_length, is_nullable,"
                " column_default FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'produto_regras' AND column_name = 'ean'"
            ),
            p,
        )
    ).all()
    restricoes = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = 'produto_regras' "
                "AND co.conname LIKE '%ean%' ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    return {"colunas": [tuple(r) for r in colunas], "restricoes": [tuple(r) for r in restricoes]}


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


def test_0533_depois_da_0532_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0533_produto_ean", "0532_pedidos_situacoes")
    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    from app.models import produto_regras as modelo

    assert (mod.EAN_MAX, mod.CHECK_EAN) == (modelo.EAN_MAX, modelo.CHECK_EAN)


async def test_migration_0533_sobe_igual_ao_modelo_vazia_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0533"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN ean'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_regras (sku_base, duimp_padrao, modelo)'
            " VALUES ('z2813.mala', 'x', 'M3-24')"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    tabela = f'"{rascunho}".produto_regras'
    try:
        assert (await _estrutura(db, rascunho)) == {"colunas": [], "restricoes": []}
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho)
        assert len(feito["colunas"]) == 1 and len(feito["restricoes"]) == 1
        assert feito == await _estrutura(db, modelo)
        # Nada existente muda: a linha de antes fica com o EAN vazio.
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo, ean FROM {tabela}"))
        ).all() == [("z2813.mala", "x", "M3-24", None)]
        await db.execute(text(f"UPDATE {tabela} SET ean = '{EAN_B026}'"))
        await db.commit()
        for ruim in ("'7908855'", "'7908855904'", "'79088559O4746'", "' 7908855904746'"):
            with pytest.raises(Exception, match="ck_produto_regras_ean"):
                await db.execute(text(f"UPDATE {tabela} SET ean = {ruim}"))
            await db.rollback()
        await _passo(db, mod, "downgrade")
        assert (await _estrutura(db, rascunho)) == {"colunas": [], "restricoes": []}
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo FROM {tabela}"))
        ).all() == [("z2813.mala", "x", "M3-24")]
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho) == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
