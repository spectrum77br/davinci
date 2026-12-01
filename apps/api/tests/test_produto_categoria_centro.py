"""M-203 (Harry 01/12/2026): cada Categoria de Cadastros › Produtos categoria pertence a um
centro de custo, como a Categoria de venda (`produto_cadastros.centro_custo_id`).

Cobre:
- GET "": `centro_custo` (nome) e `centro_custo_id` nas Categorias; vazios nos outros tipos;
- POST "" no tipo Categoria: centro obrigatório e que exista (qualquer centro, mesmo sem a caixinha
  "Tabela de Preços" e sem raiz — Insumos); nos outros tipos o centro é ignorado; o nome segue
  único no tipo (não por centro);
- PATCH (lápis): só o nome muda, o centro fica; entrar no tipo Categoria pelo lápis é recusado;
- GET /listas: `categorias` segue só os nomes e `categorias_centro` traz o centro de cada uma;
- Cadastros › Centro de custo: a categoria ligada conta no uso (o mesmo aviso) e o centro não sai;
- a herança do centro do produto: o centro gravado na categoria de mesmo nome vence a regra pelo
  nome; sem ele, a regra de antes.
O ERP é falso (monkeypatch): nenhuma rede.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from app.models import (
    CentroCusto,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.services import produto_cadastros as svc
from app.services import produto_regras as pr

pytestmark = pytest.mark.asyncio

CADS = "/api/produto-cadastros"
# A carga das 8 (item 1 do pedido).
CARGA = {
    "Acessórios": "Celular",
    "Celular": "Celular",
    "Celular Kit": "Celular",
    "Eletro": "Eletro",
    "Eletro Kit": "Eletro",
    "Insumos": "Insumos",
    "Mala": "Mala",
    "Mala Kit": "Mala",
}


@pytest.fixture
async def cena(db):
    """Os tipos Categoria, Tag de envio e Cor; os centros Celular, Eletro, Insumos e Mala (sem
    raiz: aqui não importa) e as 8 categorias com a carga do pedido."""
    cat = ProdutoCadastroTipo(nome="Categoria", chave="categoria")
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    cor = ProdutoCadastroTipo(nome="Cor", chave="cor")
    centros = {n: CentroCusto(nome=n) for n in ("Celular", "Eletro", "Insumos", "Mala")}
    db.add_all([cat, tag, cor, *centros.values()])
    await db.flush()
    categorias = {
        n: ProdutoCadastro(tipo_id=cat.id, nome=n, centro_custo_id=centros[c].id)
        for n, c in CARGA.items()
    }
    sp = ProdutoCadastro(tipo_id=tag.id, nome=".sp")
    azul = ProdutoCadastro(tipo_id=cor.id, nome="Azul")
    db.add_all([*categorias.values(), sp, azul])
    await db.commit()
    return {
        "cat": cat,
        "tag": tag,
        "cor": cor,
        "cc": centros,
        "categorias": categorias,
        "azul": azul,
    }


@pytest.fixture
def erp(monkeypatch):
    """ERP falso: nenhuma categoria com produto (renomear passa)."""

    async def falso(tags=None):
        return {"products": 0, "categories": {}, "without_category": 0, "tags": {}}

    monkeypatch.setattr(svc, "uso_no_erp", falso)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


# ================================================================ lista


async def test_lista_traz_o_centro_de_cada_categoria(client, make_user, auth_as, cena):
    await _admin(make_user, auth_as)
    r = await client.get(CADS)
    assert r.status_code == 200, r.text
    linhas = r.json()["cadastros"]
    cats = {c["nome"]: c for c in linhas if c["tipo_chave"] == "categoria"}
    assert {n: c["centro_custo"] for n, c in cats.items()} == CARGA
    assert cats["Insumos"]["centro_custo_id"] == str(cena["cc"]["Insumos"].id)
    # Os outros tipos não têm centro.
    outros = [c for c in linhas if c["tipo_chave"] in ("tag_envio", "cor")]
    assert outros and all(
        c["centro_custo"] is None and c["centro_custo_id"] is None for c in outros
    )


async def test_listas_dos_filtros_com_o_centro(client, make_user, auth_as, cena, db):
    # Uma categoria sem centro (antes da carga) aparece com o centro vazio.
    db.add(ProdutoCadastro(tipo_id=cena["cat"].id, nome="Brindes"))
    await db.commit()
    auth_as(await make_user(permissions={}))
    r = await client.get(f"{CADS}/listas")
    assert r.status_code == 200, r.text
    corpo = r.json()
    nomes = sorted([*CARGA, "Brindes"], key=svc.ordem)
    assert corpo["categorias"] == nomes, "o ERP segue lendo só os nomes"
    assert [c["nome"] for c in corpo["categorias_centro"]] == nomes
    por_nome = {c["nome"]: c for c in corpo["categorias_centro"]}
    assert por_nome["Brindes"] == {"nome": "Brindes", "centro_custo_id": None, "centro_custo": None}
    assert por_nome["Acessórios"] == {
        "nome": "Acessórios",
        "centro_custo_id": str(cena["cc"]["Celular"].id),
        "centro_custo": "Celular",
    }


# ================================================================ criar


async def test_categoria_nova_exige_um_centro_que_exista(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    cat = str(cena["cat"].id)
    r = await client.post(CADS, json={"tipo_id": cat, "nome": "Bolsas"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "centro_obrigatorio",
        "mensagem": "Escolha o centro de custo.",
    }
    r = await client.post(
        CADS,
        json={
            "tipo_id": cat,
            "nome": "Bolsas",
            "centro_custo_id": "00000000-0000-0000-0000-000000000000",
        },
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {
        "code": "centro_nao_encontrado",
        "mensagem": "Centro de custo não encontrado.",
    }
    # Insumos não tem raiz nem a caixinha "Tabela de Preços": aceita mesmo assim.
    insumos = cena["cc"]["Insumos"]
    r = await client.post(
        CADS, json={"tipo_id": cat, "nome": "Embalagens", "centro_custo_id": str(insumos.id)}
    )
    assert r.status_code == 201, r.text
    assert (r.json()["centro_custo"], r.json()["centro_custo_id"]) == ("Insumos", str(insumos.id))
    nova = await db.get(ProdutoCadastro, UUID(r.json()["id"]), populate_existing=True)
    assert nova.centro_custo_id == insumos.id
    # Nome segue único no tipo, não por centro.
    r = await client.post(
        CADS,
        json={
            "tipo_id": cat,
            "nome": "acessórios",
            "centro_custo_id": str(cena["cc"]["Mala"].id),
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"


async def test_outros_tipos_ignoram_o_centro(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    r = await client.post(
        CADS,
        json={
            "tipo_id": str(cena["tag"].id),
            "nome": ".us",
            "centro_custo_id": str(cena["cc"]["Celular"].id),
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["centro_custo"] is None and r.json()["centro_custo_id"] is None
    tag = await db.get(ProdutoCadastro, UUID(r.json()["id"]), populate_existing=True)
    assert tag.centro_custo_id is None


# ================================================================ lápis


async def test_lapis_so_troca_o_nome(client, make_user, auth_as, cena, erp, db):
    await _admin(make_user, auth_as)
    acess = cena["categorias"]["Acessórios"]
    r = await client.patch(f"{CADS}/{acess.id}", json={"nome": "Acessórios Celular"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["centro_custo"]) == ("Acessórios Celular", "Celular")
    linha = await db.get(ProdutoCadastro, acess.id, populate_existing=True)
    assert linha.centro_custo_id == cena["cc"]["Celular"].id
    # Sem mudança: devolve a linha com o centro.
    r = await client.patch(f"{CADS}/{acess.id}", json={"nome": "Acessórios Celular"})
    assert r.status_code == 200 and r.json()["centro_custo"] == "Celular"


async def test_lapis_nao_poe_na_categoria_sem_centro(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    azul = cena["azul"]
    r = await client.patch(f"{CADS}/{azul.id}", json={"tipo_id": str(cena["cat"].id)})
    # A mesma recusa do Novo cadastro sem centro (sem texto novo).
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "centro_obrigatorio",
        "mensagem": "Escolha o centro de custo.",
    }
    linha = await db.get(ProdutoCadastro, azul.id, populate_existing=True)
    assert linha.tipo_id == cena["cor"].id


async def test_lapis_para_categoria_mantem_a_trava_de_uso_da_cor_e_da_condicao(
    client, make_user, auth_as, cena, db, monkeypatch
):
    """NÃO MEXER (sub-abas Produtos cor, Produtos condições e Tag de envio): a Cor e a Condição em
    uso seguem com o 409 de antes (mesmo confirmando) ao ir para a Categoria; a recusa do centro só
    vem depois. Na Tag de envio em uso, a recusa do centro vem antes de pedir confirmação."""
    await _admin(make_user, auth_as)
    cond = ProdutoCadastroTipo(nome="Condição", chave="condicao")
    db.add(cond)
    await db.flush()
    vitrine = ProdutoCadastro(tipo_id=cond.id, nome="Vitrine")
    db.add(vitrine)
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(sku_base="dg115", cor_id=cena["azul"].id),
            ProdutoRegraCondicao(sku_base="dg115", condicao_id=vitrine.id),
        ]
    )
    await db.commit()
    cat = str(cena["cat"].id)
    for cad, code in ((cena["azul"], "cor_em_uso"), (vitrine, "condicao_em_uso")):
        for confirmar in (False, True):
            r = await client.patch(
                f"{CADS}/{cad.id}", json={"tipo_id": cat, "confirmar": confirmar}
            )
            assert r.status_code == 409, r.text
            assert r.json()["detail"]["code"] == code
            assert r.json()["detail"]["produtos"] == 1
    # Sem uso, a recusa do centro (a Cor e a Condição não viram Categoria pelo lápis).
    await db.execute(ProdutoRegraCondicao.__table__.delete())
    await db.execute(ProdutoRegra.__table__.delete())
    await db.commit()
    for cad in (cena["azul"], vitrine):
        r = await client.patch(f"{CADS}/{cad.id}", json={"tipo_id": cat})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "centro_obrigatorio"

    # Tag em uso: confirmar não adiantaria, então nem pergunta.
    async def em_uso(tags=None):
        return {"products": 3, "categories": {}, "without_category": 0, "tags": {".sp": 3}}

    monkeypatch.setattr(svc, "uso_no_erp", em_uso)
    sp = (
        await db.execute(ProdutoCadastro.__table__.select().where(ProdutoCadastro.nome == ".sp"))
    ).one()
    for confirmar in (False, True):
        r = await client.patch(f"{CADS}/{sp.id}", json={"tipo_id": cat, "confirmar": confirmar})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "centro_obrigatorio"
    # Sair da Tag para a Cor segue pedindo confirmação, como antes.
    r = await client.patch(f"{CADS}/{sp.id}", json={"tipo_id": str(cena["cor"].id)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "tag_em_uso"
    for cad_id, tipo in (
        (cena["azul"].id, cena["cor"].id),
        (vitrine.id, cond.id),
        (sp.id, cena["tag"].id),
    ):
        linha = await db.get(ProdutoCadastro, cad_id, populate_existing=True)
        assert linha.tipo_id == tipo


# ================================================================ Centro de custo


async def test_centro_com_categoria_nao_sai(client, make_user, auth_as, cena):
    await _admin(make_user, auth_as)
    insumos = cena["cc"]["Insumos"]
    esperado = (
        "“Insumos” está em uso: 1 categoria de produto. Só dá para excluir um centro de custo "
        "que ninguém usa."
    )
    uso = (await client.get(f"/api/centros-custo/{insumos.id}/uso")).json()
    assert (uso["bloqueia"], uso["mensagem"]) == (True, esperado)
    r = await client.delete(f"/api/centros-custo/{insumos.id}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "centro_em_uso"
    assert r.json()["detail"]["mensagem"] == esperado
    eletro = cena["cc"]["Eletro"]
    uso = (await client.get(f"/api/centros-custo/{eletro.id}/uso")).json()
    assert "2 categorias de produto" in uso["mensagem"]


# ================================================================ herança


async def test_heranca_usa_o_centro_gravado_na_categoria(db, cena):
    cc = cena["cc"]
    # Acessórios não tem centro com esse nome: antes ficava sem; agora herda o gravado (Celular).
    assert (await pr.centro_da_categoria(db, "Acessórios")).id == cc["Celular"].id
    assert (await pr.centro_da_categoria(db, "  acessórios ")).id == cc["Celular"].id
    assert (await pr.centro_da_categoria(db, "Insumos")).id == cc["Insumos"].id
    assert (await pr.centro_da_categoria(db, "Mala Kit")).id == cc["Mala"].id
    # O gravado vence a regra pelo nome.
    cena["categorias"]["Mala Kit"].centro_custo_id = cc["Eletro"].id
    await db.commit()
    assert (await pr.centro_da_categoria(db, "Mala Kit")).id == cc["Eletro"].id
    # Categoria sem centro gravado: a regra pelo nome de antes.
    cena["categorias"]["Celular Kit"].centro_custo_id = None
    cena["categorias"]["Acessórios"].centro_custo_id = None
    await db.commit()
    assert (await pr.centro_da_categoria(db, "Celular Kit")).id == cc["Celular"].id
    assert await pr.centro_da_categoria(db, "Acessórios") is None
    assert await pr.centro_da_categoria(db, None) is None
    # O centro herdado (produto sem linha na Tabela de Preços) segue a mesma regra.
    herdado = await pr.centro_herdado(db, None, "Insumos")
    assert herdado.centro is not None and herdado.centro.id == cc["Insumos"].id


async def test_centro_por_categoria_com_gravados_sem_banco():
    celular, mala = CentroCusto(nome="Celular"), CentroCusto(nome="Mala")
    centros = [celular, mala]
    # Sem gravados: a regra pelo nome (de antes).
    assert pr.centro_por_categoria(centros, "Celular Kit") is celular
    assert pr.centro_por_categoria(centros, "Acessórios") is None
    gravados = {"acessórios": celular, "celular kit": mala}
    assert pr.centro_por_categoria(centros, "Acessórios", gravados) is celular
    assert pr.centro_por_categoria(centros, "Celular  Kit", gravados) is mala
    assert pr.centro_por_categoria(centros, "Mala Kit", gravados) is mala
    assert pr.centro_por_categoria(centros, "", gravados) is None
