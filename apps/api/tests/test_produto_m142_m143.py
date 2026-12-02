"""M-142 e M-143 (28/11/2026): o servidor do cadastro e da lista do Produtos 2.

- M-142: Modelo digitável (`produto_regras.modelo`, migration 0525) e Certificado escolhido no
  menu do cadastro. A escolha grava na coluna SKU de Importação › Certificações
  (`financeiro_suprimento_skus`) pela família do código: marcar outro MOVE o código, sem erro;
  desmarcar deixa o código "nenhum" (`produto_sem_certificado`): sem certificado, mesmo com um
  gravado na linha da Tabela de Preços (vale também para a Tabela de Preços e para a cópia do ERP).
  Sem escolha, vale o da linha. Kit não escolhe. O modelo vem do certificado (e trava) só quando ele
  tem número e modelo; senão o digitado; senão o da linha. O certificado novo com Garantia (meses)
  passa a garantia ao produto da Tabela de Preços.
- M-143: Categoria de venda. Sem linha: guardada no produto (`produto_regras.categoria_venda_id`,
  migration 0526), da tabela de contas do centro que vale, sem mexer em preço; trocar o centro
  apaga a guardada de outra tabela com aviso. Com linha: a da linha, como antes (o PUT recusa).
- As migrations sobem igual ao modelo, descem e sobem de novo.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import sql as historico_sql
from app.models import (
    Base,
    CentroCusto,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoSemCertificado,
    Segment,
    UserRole,
)
from app.models.pricing import PricingGarantiaPrazo
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import categorias_venda
from app.services.certificacao_produto import carregar_ligacoes, certificado_efetivo
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")


def _fam() -> str:
    """Uma família só deste teste (a coluna SKU da Certificações não é limpa pelo conftest)."""
    return f"t{uuid.uuid4().hex[:7]}"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """As tags de envio; Celular (Robusto, Acessórios, Regular, Apple inativa — fora da ordem A–Z
    de propósito) e Mala (mala despacho, Acessórios, frasqueira, mala bordo) com os centros; o
    centro Brinquedos sem tabela de contas; uma linha da Tabela de Preços do Celular/Regular com
    modelo; a tabela das variantes (margem herdada) vazia."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    raiz_cel = Segment(name="Celular", slug="celular", sort_order=0)
    raiz_mala = Segment(name="Mala", slug="mala", sort_order=1)
    db.add_all([raiz_cel, raiz_mala])
    await db.flush()
    cel = {
        nome: Segment(
            parent_id=raiz_cel.id, name=nome, slug=f"c{i}", sort_order=i, active=nome != "Apple"
        )
        for i, nome in enumerate(("Robusto", "Acessórios", "Regular", "Apple"))
    }
    mala = {
        nome: Segment(parent_id=raiz_mala.id, name=nome, slug=f"m{i}", sort_order=i)
        for i, nome in enumerate(("mala despacho", "Acessórios", "frasqueira", "mala bordo"))
    }
    db.add_all([*cel.values(), *mala.values()])
    await db.flush()
    cc = {
        "Celular": CentroCusto(nome="Celular", segment_id=raiz_cel.id, fixo=True),
        "Mala": CentroCusto(nome="Mala", segment_id=raiz_mala.id, fixo=True),
        "Brinquedos": CentroCusto(nome="Brinquedos", fixo=False),
    }
    db.add_all(cc.values())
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
    return SimpleNamespace(
        admin=admin,
        leitor=leitor,
        raiz_cel=raiz_cel,
        raiz_mala=raiz_mala,
        cel=cel,
        mala=mala,
        cc=cc,
    )


@pytest_asyncio.fixture
async def certs(db: AsyncSession):
    """Cria certificações (com a coluna SKU) e apaga no fim (a coluna sai junto, em cascata)."""
    criados: list[uuid.UUID] = []

    async def _novo(
        produto: str, modelo: str | None, skus: list[str] | None = None, **campos
    ) -> FinanceiroSuprimentos:
        campos.setdefault("certificado", "anatel")
        row = FinanceiroSuprimentos(produto=produto, modelo=modelo, **campos)
        db.add(row)
        await db.flush()
        for s in skus or []:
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


async def _linha(db, cena, sku: str, *, cert=None, model="modelo da linha", meses=None, seg=None):
    p = PricingProduct(
        user_id=cena.admin.id,
        sku=sku,
        name=f"linha {sku}",
        segment_id=(seg or cena.cel["Regular"]).id,
        model=model,
        certificacao_id=cert.id if cert is not None else None,
        garantia_meses=meses,
    )
    db.add(p)
    await db.commit()
    return p


async def _get(client: AsyncClient, sku: str, **q):
    r = await client.get(f"{ROTA}/{sku}", params={k: v for k, v in q.items() if v is not None})
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict, **q):
    return await client.put(
        f"{ROTA}/{sku}", json=corpo, params={k: v for k, v in q.items() if v is not None}
    )


async def _ligada(db: AsyncSession, fam: str):
    return (
        await db.execute(
            select(FinanceiroSuprimentoSku.suprimento_id).where(FinanceiroSuprimentoSku.sku == fam)
        )
    ).scalar_one_or_none()


async def _nenhum(db: AsyncSession, fam: str) -> bool:
    return (await db.get(ProdutoSemCertificado, fam, populate_existing=True)) is not None


# ================================================================ M-142: certificado


async def test_sem_escolha_vale_o_da_linha_e_o_modelo_so_trava_com_numero_e_modelo(
    client, auth_as, cena, db, certs
):
    auth_as(cena.admin)
    fam = _fam()
    a17 = await certs("bateria a17", None)  # sem modelo nem número
    usm = await certs("smartphone 4G", "USM003", numero="07197-26-18234", fim=date(2028, 7, 30))
    linha = await _linha(db, cena, f"{fam}, {fam}x", cert=a17)
    d = await _get(client, f"{fam}.ci", linha=str(linha.id))
    c = d["certificado"]
    assert (c["origem"], c["id"], c["tipo"], c["numero"], c["validade"]) == (
        "linha",
        str(a17.id),
        "Anatel",
        None,
        None,
    )
    assert c["rotulo"] == "bateria a17 — sem modelo — Anatel (sem número)"
    assert c["familia"] == fam and c["kit"] is False and c["dica_kit"] is None
    assert c["nota"] == (
        "Escolha uma das certificações de Importação › Certificações. Vale para todos os "
        f"produtos cujo código começa por {fam} (todas as tags e os kits)."
    )
    # Sem número: o modelo é o da linha, liberado.
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_travado"]) == (
        None,
        "modelo da linha",
        "linha",
        False,
    )
    # Gravado na linha com número e modelo: o modelo vem dele e trava.
    linha.certificacao_id = usm.id
    await db.commit()
    d = await _get(client, f"{fam}.sp", linha=str(linha.id))
    assert (d["certificado"]["id"], d["certificado"]["validade"]) == (str(usm.id), "30/07/2028")
    assert (d["modelo_efetivo"], d["modelo_origem"], d["modelo_travado"]) == (
        "USM003",
        "certificado",
        True,
    )
    assert d["certificado"]["rotulo"] == "smartphone 4G — USM003 — Anatel 07197-26-18234"


async def test_escolher_move_o_codigo_e_desmarcar_vira_nenhum_ate_ganhar_outro(
    client, auth_as, cena, db, certs
):
    auth_as(cena.admin)
    fam = _fam()
    a = await certs("smartphone 4G", "USM001", skus=[fam], numero="08215-25-18234")
    b = await certs("smartphone 4G", "USM003", numero="07197-26-18234")
    gravado = await certs("tag", "UAT001", numero="06879-26-18234")
    linha = await _linha(db, cena, fam, cert=gravado)
    q = {"linha": str(linha.id)}
    assert (await _get(client, f"{fam}.ci", **q))["certificado"]["id"] == str(a.id)
    # Marcar outro MOVE o código (sem o 409 "já está na certificação…").
    r = await _put(client, f"{fam}.ci", {"certificado_id": str(b.id)}, **q)
    assert r.status_code == 200, r.text
    c = r.json()["certificado"]
    assert (c["origem"], c["id"], c["numero"]) == ("coluna_sku", str(b.id), "07197-26-18234")
    assert await _ligada(db, fam) == b.id
    # A Tabela de Preços acompanha (o mesmo certificado efetivo).
    lig = await carregar_ligacoes(db)
    assert certificado_efetivo(gravado.id, fam, lig)[0].id == b.id
    # Desmarcar: sem certificado, mesmo com o gravado na linha; a coluna SKU perde o código.
    r = await _put(client, f"{fam}.sp", {"certificado_id": None}, **q)
    assert r.status_code == 200, r.text
    c = r.json()["certificado"]
    assert (c["origem"], c["id"], c["tipo"]) == ("nenhum", None, None)
    assert await _ligada(db, fam) is None and await _nenhum(db, fam)
    lig = await carregar_ligacoes(db)
    assert certificado_efetivo(gravado.id, fam, lig) == (None, [])
    # Linha com outro código sem escolha: o gravado continua valendo para a linha.
    assert certificado_efetivo(gravado.id, f"{fam},{fam}z", lig)[0].id == gravado.id
    # Desmarcar de novo não muda nada.
    assert (await _put(client, f"{fam}.sp", {"certificado_id": ""}, **q)).status_code == 200
    assert await _nenhum(db, fam)
    # O código ganha outra ligação pela Certificações: o "nenhum" sai.
    r = await client.patch(f"/api/financeiro/suprimentos/{a.id}", json={"skus": [fam]})
    assert r.status_code == 200, r.text
    assert await _ligada(db, fam) == a.id and not await _nenhum(db, fam)
    # E pelo cadastro também.
    await _put(client, f"{fam}.sp", {"certificado_id": None}, **q)
    assert await _nenhum(db, fam)
    r = await _put(client, f"{fam}.sp", {"certificado_id": str(a.id)}, **q)
    assert r.status_code == 200 and not await _nenhum(db, fam)
    assert r.json()["certificado"]["id"] == str(a.id)


async def test_kit_nao_escolhe_e_as_recusas_nao_gravam(client, auth_as, cena, db, certs):
    fam = _fam()
    a = await certs("smartphone 4G", "USM001", skus=[fam], numero="08215-25-18234")
    auth_as(cena.admin)
    kit = f"{fam}.ra+a020.ra"
    d = await _get(client, kit)
    assert (d["certificado"]["id"], d["certificado"]["kit"]) == (str(a.id), True)
    assert d["certificado"]["dica_kit"] == f"herdado do {fam}; mude no produto"
    r = await _put(client, kit, {"certificado_id": None})
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "certificado_do_kit",
        "message": f"Certificado herdado do {fam}; mude no produto.",
    }
    for ruim in ("nao-e-uuid", str(uuid.uuid4()), 12):
        r = await _put(client, f"{fam}.ci", {"certificado_id": ruim})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "certificado_invalido", ruim
    assert await _ligada(db, fam) == a.id and not await _nenhum(db, fam)
    # Só administrador.
    auth_as(cena.leitor)
    assert (await _put(client, f"{fam}.ci", {"certificado_id": None})).status_code == 403
    assert (await _put(client, f"{fam}.ci", {"modelo": "X"})).status_code == 403
    assert await _ligada(db, fam) == a.id


async def test_modelo_digitado_fica_guardado_e_volta_quando_o_certificado_sai(
    client, auth_as, cena, db, certs
):
    auth_as(cena.admin)
    fam = _fam()
    sku = f"{fam}.mala"  # sem linha na Tabela de Preços
    usm = await certs("smartphone 4G", "USM003", numero="07197-26-18234")
    sem_numero = await certs("smartphone 4G", "USM005")
    r = await _put(client, sku, {"modelo": "  M3-24 "})
    assert r.status_code == 200, r.text
    d = r.json()
    # M-210 item 5: sem certificado, o Modelo (do certificado) fica vazio; o digitado fica guardado.
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_travado"]) == (
        "M3-24",
        None,
        None,
        False,
    )
    assert (await db.get(ProdutoRegra, fam + ".mala", populate_existing=True)).modelo == "M3-24"
    # Certificado sem número: continua o digitado, liberado.
    d = (await _put(client, sku, {"certificado_id": str(sem_numero.id)})).json()
    assert (d["certificado"]["id"], d["modelo_efetivo"], d["modelo_travado"]) == (
        str(sem_numero.id),
        "M3-24",
        False,
    )
    # Com número e modelo: o do certificado, travado; o digitado continua guardado.
    d = (await _put(client, sku, {"certificado_id": str(usm.id)})).json()
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_travado"]) == ("M3-24", "USM003", True)
    r = await _put(client, sku, {"modelo": "outro"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "modelo_do_certificado"
    assert "smartphone 4G — USM003 — Anatel 07197-26-18234" in r.json()["detail"]["message"]
    # Mandar o mesmo guardado não é mudança (passa).
    assert (await _put(client, sku, {"modelo": "M3-24"})).status_code == 200
    # O certificado sai: sem certificado, vazio de novo (M-210 item 5); o digitado segue guardado
    # e volta com um certificado sem número.
    d = (await _put(client, sku, {"certificado_id": None})).json()
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_travado"]) == (
        "M3-24",
        None,
        None,
        False,
    )
    d = (await _put(client, sku, {"certificado_id": str(sem_numero.id)})).json()
    assert (d["modelo_efetivo"], d["modelo_origem"]) == ("M3-24", "digitado")
    # Recusas e apagar.
    for ruim in ("x" * 121, "a\nb", 5):
        r = await _put(client, sku, {"modelo": ruim})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "modelo_invalido", ruim
    d = (await _put(client, sku, {"modelo": ""})).json()
    assert (d["modelo"], d["modelo_efetivo"]) == (None, None)


async def test_opcoes_do_menu_em_ordem_com_a_marcada(client, auth_as, cena, db, certs):
    fam = _fam()
    a = await certs("smartphone 4G", "USM003", skus=[fam], numero="07197-26-18234")
    b = await certs("bateria a17", None)
    c = await certs("fone com fio", "UFF001", certificado="isento")
    d = await certs("Airfryer", "UAF001", certificado="inmetro", numero="MODERNA-0069/25")
    auth_as(cena.leitor)
    r = await client.get(f"{ROTA}/{fam}.ci/certificacoes")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["familia"], corpo["marcado"], corpo["origem"]) == (fam, str(a.id), "coluna_sku")
    assert corpo["pode_editar"] is False and corpo["kit"] is False
    meus = {str(x.id) for x in (a, b, c, d)}
    rotulos = [o["rotulo"] for o in corpo["opcoes"] if o["id"] in meus]
    assert rotulos == [
        "Airfryer — UAF001 — Inmetro MODERNA-0069/25",
        "bateria a17 — sem modelo — Anatel (sem número)",
        "fone com fio — UFF001 — Isento",
        "smartphone 4G — USM003 — Anatel 07197-26-18234",
    ]
    um = next(o for o in corpo["opcoes"] if o["id"] == str(a.id))
    assert (um["tipo"], um["numero"], um["modelo"], um["produto"]) == (
        "Anatel",
        "07197-26-18234",
        "USM003",
        "smartphone 4G",
    )
    auth_as(cena.admin)
    assert (await client.get(f"{ROTA}/{fam}.ci/certificacoes")).json()["pode_editar"] is True
    kit = (await client.get(f"{ROTA}/{fam}.ci+a020.ci/certificacoes")).json()
    assert (kit["kit"], kit["pode_editar"], kit["marcado"]) == (True, False, str(a.id))


async def test_certificado_com_garantia_passa_a_garantia_ao_produto(
    client, auth_as, cena, db, certs
):
    auth_as(cena.admin)
    fam = _fam()
    com_garantia = await certs("smartwatch", "W69", numero="06763-25-18234", garantia_meses=18)
    linha = await _linha(db, cena, fam, meses=6)
    r = await _put(client, f"{fam}.ci", {"certificado_id": str(com_garantia.id)})
    assert r.status_code == 200, r.text
    await db.refresh(linha)
    assert linha.garantia_meses == 18
    vig = (
        await db.execute(
            select(PricingGarantiaPrazo.meses, PricingGarantiaPrazo.meses_anterior).where(
                PricingGarantiaPrazo.pricing_product_id == linha.id
            )
        )
    ).all()
    assert [tuple(v) for v in vig] == [(18, 6)]


async def test_lista_traz_modelo_e_certificado_como_o_cadastro(client, auth_as, cena, db, certs):
    auth_as(cena.admin)
    f1, f2 = _fam(), _fam()
    usm = await certs(
        "smartphone 4G", "USM003", skus=[f1], numero="07197-26-18234", fim=date(2028, 7, 30)
    )
    linha = await _linha(db, cena, f"{f1}, {f2}")
    await _put(client, f"{f2}.ci", {"modelo": "digitado"}, linha=str(linha.id))
    itens = [
        {"sku": f"{f1}.ci", "linha": str(linha.id)},
        {"sku": f"{f2}.ci", "linha": str(linha.id)},
        {"sku": f"{f1}.mala"},
    ]
    r = await client.post(f"{ROTA}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {
        k: p[f"{f1}.ci"][k]
        for k in (
            "modelo",
            "modelo_origem",
            "certificado",
            "certificado_numero",
            "certificado_validade",
        )
    } == {
        "modelo": "USM003",
        "modelo_origem": "certificado",
        "certificado": "Anatel",
        "certificado_numero": "07197-26-18234",
        "certificado_validade": "30/07/2028",
    }
    # M-210 item 5: sem certificado, o Modelo (do certificado) fica vazio, mesmo com o digitado.
    assert (p[f"{f2}.ci"]["modelo"], p[f"{f2}.ci"]["certificado"]) == (None, None)
    # Sem linha também mostra o certificado da família.
    assert p[f"{f1}.mala"]["certificado_numero"] == "07197-26-18234"
    assert usm.id
    for item in itens:
        um = await _get(client, item["sku"], linha=item.get("linha"))
        assert p[item["sku"]]["modelo"] == um["modelo_efetivo"], item
        assert p[item["sku"]]["certificado_numero"] == um["certificado"]["numero"], item


# ================================================================ M-143: categoria de venda


async def test_sem_linha_escolhe_na_tabela_do_centro_que_vale(client, auth_as, cena, db):
    auth_as(cena.admin)
    sku = "z2813.mala"
    d = await _get(client, sku, categoria="Celular")
    cv = d["categoria_venda"]
    assert (cv["caso"], cv["editavel"], cv["nome"], cv["centro_custo"], cv["tabela"]) == (
        "produto",
        True,
        None,
        "Celular",
        "Contas Celular",
    )
    assert cv["nota"] == "Categorias de Contas Celular (pelo centro de custo Celular)."
    # A–Z, só as ativas; a posição (product_type) de cada uma continua a mesma.
    assert [(o["nome"], o["product_type"]) for o in cv["opcoes"]] == [
        ("Acessórios", 2),
        ("Regular", 3),
        ("Robusto", 1),
    ]
    # Categoria de outra tabela, inativa ou que não existe: recusada, nada grava.
    for ruim in (cena.mala["mala despacho"].id, cena.cel["Apple"].id, uuid.uuid4(), "x"):
        r = await _put(client, sku, {"categoria_venda_id": str(ruim)}, categoria="Celular")
        assert r.status_code == 400, ruim
        assert r.json()["detail"]["code"] == "categoria_venda_invalida", ruim
    assert await db.get(ProdutoRegra, "z2813.mala") is None
    # Centro Mala e "mala despacho" no mesmo PUT: vale a tabela do centro novo.
    r = await _put(
        client,
        sku,
        {
            "centro_custo_id": str(cena.cc["Mala"].id),
            "categoria_venda_id": str(cena.mala["mala despacho"].id),
        },
        categoria="Celular",
    )
    assert r.status_code == 200, r.text
    cv = r.json()["categoria_venda"]
    assert (cv["nome"], cv["origem"], cv["ativa"], cv["tabela"]) == (
        "mala despacho",
        "produto",
        True,
        "Contas Mala",
    )
    assert [o["nome"] for o in cv["opcoes"]] == [
        "Acessórios",
        "frasqueira",
        "mala bordo",
        "mala despacho",
    ]
    assert r.json()["avisos"] == []
    regra = await db.get(ProdutoRegra, "z2813.mala", populate_existing=True)
    assert regra.categoria_venda_id == cena.mala["mala despacho"].id
    # Não mexe em preço: nenhuma linha da Tabela de Preços foi criada ou tocada.
    assert (await db.execute(select(PricingProduct.id))).all() == []
    # Desmarcar deixa vazia.
    r = await _put(client, sku, {"categoria_venda_id": None}, categoria="Celular")
    assert r.json()["categoria_venda"]["nome"] is None
    # Leitor não grava.
    auth_as(cena.leitor)
    r = await _put(
        client, sku, {"categoria_venda_id": str(cena.mala["frasqueira"].id)}, categoria="Celular"
    )
    assert r.status_code == 403


async def test_trocar_o_centro_apaga_a_categoria_de_outra_tabela_com_aviso(
    client, auth_as, cena, db
):
    auth_as(cena.admin)
    sku = "z2813.mala"
    mala, cel = cena.cc["Mala"], cena.cc["Celular"]
    await _put(
        client,
        sku,
        {"centro_custo_id": str(mala.id), "categoria_venda_id": str(cena.mala["mala despacho"].id)},
        categoria="Celular",
    )
    # Volta ao herdado (Celular): a guardada era de Contas Mala e sai, com o aviso.
    r = await _put(client, sku, {"centro_custo_id": None}, categoria="Celular")
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == [
        'A categoria de venda "mala despacho" era de Contas Mala e foi apagada. Escolha a nova.'
    ]
    assert r.json()["categoria_venda"]["nome"] is None
    regra = await db.get(ProdutoRegra, "z2813.mala", populate_existing=True)
    assert regra.categoria_venda_id is None
    # Mesmo com o nome igual ("Acessórios" é um registro em cada tabela).
    await _put(
        client,
        sku,
        {"centro_custo_id": str(mala.id), "categoria_venda_id": str(cena.mala["Acessórios"].id)},
        categoria="Celular",
    )
    r = await _put(client, sku, {"centro_custo_id": str(cel.id)}, categoria="Celular")
    assert r.json()["avisos"] == [
        'A categoria de venda "Acessórios" era de Contas Mala e foi apagada. Escolha a nova.'
    ]
    # O centro que vale não mudou (escolher o mesmo que o herdado): nada é apagado.
    await _put(
        client, sku, {"categoria_venda_id": str(cena.cel["Regular"].id)}, categoria="Celular"
    )
    r = await _put(client, sku, {"centro_custo_id": None}, categoria="Celular")
    assert r.json()["avisos"] == [] and r.json()["categoria_venda"]["nome"] == "Regular"


async def test_centro_herdado_mudado_por_fora_conta_como_vazia_sem_apagar(
    client, auth_as, cena, db
):
    auth_as(cena.admin)
    sku = "z2813.mala"
    r = await _put(
        client, sku, {"categoria_venda_id": str(cena.mala["mala despacho"].id)}, categoria="Mala"
    )
    assert r.status_code == 200 and r.json()["categoria_venda"]["nome"] == "mala despacho"
    # A Categoria do ERP mudou (o herdado agora é Celular): conta como vazia, mas fica guardada.
    cv = (await _get(client, sku, categoria="Celular"))["categoria_venda"]
    assert (cv["nome"], cv["tabela"]) == (None, "Contas Celular")
    assert cv["guardada_outra_tabela"] == {
        "segment_id": str(cena.mala["mala despacho"].id),
        "nome": "mala despacho",
        "tabela": "Contas Mala",
    }
    regra = await db.get(ProdutoRegra, "z2813.mala", populate_existing=True)
    assert regra.categoria_venda_id == cena.mala["mala despacho"].id
    p = (
        await client.post(
            f"{ROTA}/lista", json={"produtos": [{"sku": sku, "categoria": "Celular"}]}
        )
    ).json()["produtos"][sku]
    assert (p["categoria_venda"], p["categoria_venda_origem"]) == (None, None)
    p = (
        await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": sku, "categoria": "Mala"}]})
    ).json()["produtos"][sku]
    assert (p["categoria_venda"], p["categoria_venda_ativa"], p["categoria_venda_origem"]) == (
        "mala despacho",
        True,
        "produto",
    )


async def test_sem_centro_ou_centro_sem_tabela_trava(client, auth_as, cena, db):
    auth_as(cena.admin)
    sku = "z2900"
    cv = (await _get(client, sku, categoria="Acessórios"))["categoria_venda"]
    assert (cv["caso"], cv["editavel"], cv["nota"], cv["opcoes"]) == (
        "sem_centro",
        False,
        "Escolha primeiro o centro de custo.",
        [],
    )
    r = await _put(
        client, sku, {"categoria_venda_id": str(cena.cel["Regular"].id)}, categoria="Acessórios"
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "categoria_venda_sem_centro"
    await _put(client, sku, {"centro_custo_id": str(cena.cc["Brinquedos"].id)})
    cv = (await _get(client, sku))["categoria_venda"]
    assert (cv["caso"], cv["nota"]) == (
        "sem_tabela",
        "O centro de custo Brinquedos não tem tabela de contas: sem categorias de venda para "
        "escolher.",
    )
    r = await _put(client, sku, {"categoria_venda_id": str(cena.cel["Regular"].id)})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "categoria_venda_sem_tabela"


async def test_com_linha_vale_a_da_linha_e_o_put_recusa(client, auth_as, cena, db):
    auth_as(cena.admin)
    linha = await _linha(db, cena, "dg115, dg116")
    q = {"linha": str(linha.id), "categoria": "Celular"}
    # Uma categoria guardada antes de o produto ter linha deixa de ser lida.
    db.add(ProdutoRegra(sku_base="dg115", categoria_venda_id=cena.cel["Robusto"].id))
    await db.commit()
    cv = (await _get(client, "dg115.ci", **q))["categoria_venda"]
    assert (cv["caso"], cv["editavel"], cv["nome"], cv["origem"], cv["product_type"]) == (
        "linha",
        True,
        "Regular",
        "linha",
        3,
    )
    assert cv["nota"] == (
        "Categorias de Contas Celular. Vale para a linha inteira da Tabela de Preços e muda o "
        "preço (pede confirmação)."
    )
    assert [o["nome"] for o in cv["opcoes"]] == ["Acessórios", "Regular", "Robusto"]
    r = await _put(client, "dg115.ci", {"categoria_venda_id": str(cena.cel["Robusto"].id)}, **q)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "categoria_venda_da_linha"
    # Centro de outro departamento: travada com a da linha; trocar o centro não apaga a guardada.
    r = await _put(client, "dg115.ci", {"centro_custo_id": str(cena.cc["Mala"].id)}, **q)
    assert r.status_code == 200 and r.json()["avisos"] == []
    cv = r.json()["categoria_venda"]
    assert (cv["caso"], cv["editavel"], cv["nome"], cv["opcoes"]) == (
        "linha_outro_centro",
        False,
        "Regular",
        [],
    )
    assert cv["nota"] == (
        "A linha da Tabela de Preços é do Celular: a categoria de venda é a da linha. Para "
        "mudar, volte o centro de custo para Celular."
    )
    r = await _put(client, "dg115.ci", {"categoria_venda_id": None}, **q)
    assert r.status_code == 409 and r.json()["detail"]["message"] == cv["nota"]
    regra = await db.get(ProdutoRegra, "dg115", populate_existing=True)
    assert regra.categoria_venda_id == cena.cel["Robusto"].id
    p = (
        await client.post(
            f"{ROTA}/lista", json={"produtos": [{"sku": "dg115.ci", "linha": str(linha.id)}]}
        )
    ).json()["produtos"]["dg115.ci"]
    assert (p["categoria_venda"], p["categoria_venda_origem"]) == ("Regular", "linha")


async def test_excluir_a_categoria_leva_a_guardada_para_o_destino(client, auth_as, cena, db):
    db.add_all(
        [
            ProdutoRegra(sku_base="z1", categoria_venda_id=cena.mala["mala bordo"].id),
            ProdutoRegra(sku_base="z2", categoria_venda_id=cena.mala["frasqueira"].id),
        ]
    )
    await db.commit()
    await categorias_venda.excluir(
        db, cena.mala["mala bordo"], cena.raiz_mala, cena.mala["frasqueira"].id
    )
    await db.commit()
    rows = dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.categoria_venda_id))).all()
    )
    assert rows == {"z1": cena.mala["frasqueira"].id, "z2": cena.mala["frasqueira"].id}
    # Excluída por fora (sem destino): a FK deixa vazia.
    await db.execute(Segment.__table__.delete().where(Segment.id == cena.mala["frasqueira"].id))
    await db.commit()
    rows = dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.categoria_venda_id))).all()
    )
    assert rows == {"z1": None, "z2": None}


# ================================================================ migrations 0525 e 0526

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar(arquivo: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, _VERSOES / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _estrutura(db: AsyncSession, schema: str, tabela: str, filtro: str = "") -> dict:
    """Colunas, restrições e índices da tabela (só os que têm `filtro` no nome), sem o schema."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": tabela, "f": f"%{filtro}%"}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, character_maximum_length, is_nullable,"
                " column_default FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = :t AND column_name LIKE :f ORDER BY ordinal_position"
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
                "WHERE n.nspname = :s AND cl.relname = :t AND co.conname LIKE :f "
                "ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t AND indexname LIKE :f ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "restricoes": [(r[0], limpo(r[1])) for r in restricoes],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0525_sobe_igual_ao_modelo_vazia_e_desce(db: AsyncSession):
    mod = _carregar("0525_produto_modelo_certificado.py", "migration_0525")
    assert (mod.revision, mod.down_revision) == (
        "0525_produto_modelo_certificado",
        "0524_produto_midias",
    )
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0525"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN modelo'))
    # As colunas da 0539 (M-210: composicao_id, produto_modelo_id) e a da 0546 (M-250, 02/12/2026:
    # produto_modelo_fabricante, que também tem "modelo" no nome) vêm depois desta migration.
    for coluna in ("composicao_id", "produto_modelo_id", "produto_modelo_fabricante"):
        await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN {coluna}'))
    await db.execute(
        text(
            f"INSERT INTO \"{rascunho}\".produto_regras (sku_base, duimp_padrao) VALUES ('z1', 'x')"
        )
    )
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")

        def sem_0539(e: dict) -> dict:
            """O `produto_modelo_id` da 0539 (M-210) também tem "modelo" no nome: fica de fora."""
            return {k: [x for x in v if "produto_modelo" not in str(x)] for k, v in e.items()}

        assert await _estrutura(db, rascunho, "produto_regras", "modelo") == sem_0539(
            await _estrutura(db, modelo, "produto_regras", "modelo")
        )
        feito = await _estrutura(db, rascunho, "produto_sem_certificado")
        assert feito["colunas"] and feito == await _estrutura(db, modelo, "produto_sem_certificado")
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' AND "
                    f"tgrelid = '\"{rascunho}\".produto_sem_certificado'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        assert (
            await db.execute(text(f'SELECT modelo, duimp_padrao FROM "{rascunho}".produto_regras'))
        ).all() == [(None, "x")]
        tabela = f'"{rascunho}".produto_sem_certificado'
        await db.execute(text(f"INSERT INTO {tabela} (sku) VALUES ('z2813')"))
        await db.commit()
        for ruim, restricao in (
            ("'Z2813'", "ck_produto_sem_certificado_sku"),
            ("'z2813.ra'", "ck_produto_sem_certificado_sku"),
            ("'dg019+a020'", "ck_produto_sem_certificado_sku"),
            ("''", "ck_produto_sem_certificado_sku"),
            ("'z2813'", "pk_produto_sem_certificado"),
        ):
            with pytest.raises(Exception, match=restricao):
                await db.execute(text(f"INSERT INTO {tabela} (sku) VALUES ({ruim})"))
            await db.rollback()
        await _passo(db, mod, "downgrade")
        assert (await _estrutura(db, rascunho, "produto_sem_certificado"))["colunas"] == []
        assert (await _estrutura(db, rascunho, "produto_regras", "modelo"))["colunas"] == []
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho, "produto_sem_certificado") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def test_migration_0526_sobe_igual_ao_modelo_vazia_e_desce(db: AsyncSession):
    mod = _carregar("0526_produto_categoria_venda.py", "migration_0526")
    assert (mod.revision, mod.down_revision) == (
        "0526_produto_categoria_venda",
        "0525_produto_modelo_certificado",
    )
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0526"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for t in ("segments", "produto_regras"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    await db.execute(
        text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN categoria_venda_id')
    )
    await db.execute(text(f"INSERT INTO \"{rascunho}\".produto_regras (sku_base) VALUES ('z1')"))
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho, "produto_regras", "categoria_venda")
        assert len(feito["colunas"]) == 1 and len(feito["restricoes"]) == 1
        assert len(feito["indices"]) == 1
        assert feito == await _estrutura(db, modelo, "produto_regras", "categoria_venda")
        assert (
            await db.execute(text(f'SELECT categoria_venda_id FROM "{rascunho}".produto_regras'))
        ).all() == [(None,)]
        await _passo(db, mod, "downgrade")
        assert (await _estrutura(db, rascunho, "produto_regras", "categoria_venda")) == {
            "colunas": [],
            "restricoes": [],
            "indices": [],
        }
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho, "produto_regras", "categoria_venda") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
