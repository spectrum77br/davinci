# ruff: noqa: F811 (as fixtures `erp` e `cena` vêm de test_estoque_movimentacao)
"""11/12/2026 (dono, para o pessoal de vendas): a página do produto da aba Produtos de consulta —
GET e PUT /api/estoque/consulta/produto. A caixinha do grupo em "Estoque — aba Produtos" vale
inteira: Ver abre a página só para olhar (com o Custo só para ler), Editar altera só a lista
combinada, sempre dentro das tags de estoque da pessoa.

O ERP é o de verdade, como em test_estoque_consulta.py (as mesmas `erp` e `cena`).
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import UserRole
from app.models.produto_cadastro import CHAVE_COR, ProdutoCadastro, ProdutoCadastroTipo
from app.models.produto_regras import ProdutoRegra, ProdutoRegraCarga
from app.services import erp_acesso
from app.services import estoque_consulta_produto as svc
from app.services.produto_compras_vendas import CARGA_VENDAS_M525
from tests.test_estoque_movimentacao import cena, erp, variantes  # noqa: F401 (fixtures)

ROTA = "/api/estoque/consulta/produto"
VER = {"estoque_produtos": {"view": True}}
EDITAR = {"estoque_produtos": {"view": True, "edit": True}}
EXCLUIR = {"estoque_produtos": {"view": True, "edit": True, "delete": True}}
# A lista fechada da resposta de quem só vê (sem `opcoes`, que só vem com campo para alterar).
CHAVES = {
    "sku", "sku_base", "kit", "situacao", "nome", "versao", "categoria", "centro_custo",
    "categoria_venda", "composicao", "produto_modelo_fabricante", "custo", "medidas",
    "medidas_anuncio", "ean", "certificado", "certificado_numero", "certificado_validade",
    "modelo_certificado", "garantia_meses", "codigos", "pode_editar", "campos", "cor_id", "cor",
    "produto_modelo_id", "produto_modelo", "condicao", "total",
}  # fmt: skip
# Nada disto pode aparecer como chave, em nenhum nível da resposta.
PROIBIDAS = (
    "fornecedor", "supplier", "china", "margem", "piso", "duimp", "ncm", "origem", "history",
    "historico", "preco", "price", "prioridade", "condicoes", "condicao_resumo", "tax", "fiscal",
)  # fmt: skip
NAO_ENCONTRADO = {
    "detail": {"code": "produto_nao_encontrado", "message": "Produto não encontrado."}
}


async def _pessoa(db, make_user, tags, permissions=VER):
    u = await make_user(role=UserRole.USER, permissions=permissions)
    u.stock_tags = list(tags)
    await db.commit()
    return u


def _custo(erp, sku, valor):
    with erp.connection() as con:
        con.execute("INSERT OR REPLACE INTO product_pricing VALUES (?,NULL,?)", (sku, valor))
        con.commit()


def _saldo(erp, sku, n):
    with erp.connection() as con:
        con.execute("INSERT INTO balances VALUES (?,'geral',?,'0')", (sku, str(n)))
        con.commit()


def _tags(erp):
    """A lista Tag de envio que o robô do ERP lê do DaVinci (erp_local/tags_envio.atualizar): é com
    ela que o ERP acha os outros códigos do mesmo número."""
    from app.erp_local import tags_envio

    tags_envio.atualizar(erp, reader=lambda _sql: [".cd", ".ci", ".pi", ".ra", ".sa", ".sp"])


def _no_erp(erp, sku):
    """(nome, medidas e versão do cadastro, custo) como o ERP os guarda agora."""
    from app.erp_local import product_details

    with erp.connection() as con:
        nome = con.execute("SELECT name FROM products WHERE sku=?", (sku,)).fetchone()[0]
        ficha = product_details.details(con, sku)
        custo = con.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    return nome, ficha, (custo[0] if custo else None)


def _eventos(erp, tipo="product.update"):
    with erp.connection() as con:
        return [
            (r["actor"], json.loads(r["payload"]))
            for r in con.execute("SELECT actor,payload FROM events WHERE kind=?", (tipo,))
        ]


def _chaves(v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from _chaves(x)
    elif isinstance(v, list):
        for x in v:
            yield from _chaves(x)


async def _abrir(client, sku):
    return await client.get(ROTA, params={"sku": sku})


# ------------------------------------------------------------------ Ver


@pytest.mark.asyncio
async def test_ver_abre_a_pagina_so_das_tags_dela_com_o_custo_so_para_ler(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    _saldo(erp, "a001.ci", 40)
    _saldo(erp, "a001.pi", 7)
    _custo(erp, "a001.pi", "630.5")
    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await _abrir(client, "a001.pi")
    assert r.status_code == 200, r.text
    p = r.json()
    assert set(p) == CHAVES
    assert p | {"versao": 0} == {
        "sku": "a001.pi",
        "sku_base": "a001",
        "kit": False,
        "situacao": "Ativado",
        "nome": "Fone Bluetooth A001 - Preto",
        "versao": 0,
        "categoria": None,
        "centro_custo": None,
        "categoria_venda": None,
        "composicao": None,
        "produto_modelo_fabricante": None,
        "custo": "630.5",
        "medidas": {"comprimento": None, "largura": None, "altura": None, "peso": None},
        "medidas_anuncio": {"comprimento": None, "largura": None, "altura": None, "peso": None},
        "ean": None,
        "certificado": None,
        "certificado_numero": None,
        "certificado_validade": None,
        "modelo_certificado": None,
        "garantia_meses": None,
        # Só o código da tag dela, e o Total só dele: o a001.ci (40) é de outra tag.
        "codigos": [{"sku": "a001.pi", "tag_envio": ".pi", "disponivel": 7}],
        "total": 7,
        "pode_editar": False,
        "campos": [],
        "cor_id": p["cor_id"],
        "cor": "Preto",
        "produto_modelo_id": None,
        "produto_modelo": None,
        "condicao": None,
    }
    assert isinstance(p["versao"], int) and not isinstance(p["versao"], bool)
    assert "a001.ci" not in r.text and ":40" not in r.text and ":47" not in r.text
    achadas = {k.lower() for k in _chaves(p)}
    assert not [k for k in achadas if any(x in k for x in PROIBIDAS)]
    # Quem só vê não recebe as listas dos menus (cores, modelos).
    assert "opcoes" not in p


@pytest.mark.asyncio
async def test_fora_das_tags_inativo_e_inexistente_respondem_o_mesmo_404(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    auth_as(await _pessoa(db, make_user, ["pi"]))
    assert (await _abrir(client, "a001.pi")).status_code == 200
    for sku in ("a001.ci", "A001.CI", "a002.pi", "naoexiste.pi", "naoexiste.ci", "frete.ci", " "):
        r = await _abrir(client, sku)
        assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO), sku
    assert (await client.get(ROTA)).status_code == 404  # sem código
    # O kit com peça de outra tag é da tag que a regra dos pedidos lhe dá (classify_sku_tag): quem
    # não a tem recebe o mesmo 404.
    auth_as(await _pessoa(db, make_user, ["ra"]))
    r = await _abrir(client, "a001.pi")
    assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO)


@pytest.mark.asyncio
async def test_quem_abre_a_caixinha_ver_com_tag_ou_o_administrador_do_erp(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
    monkeypatch,
):
    async def abrir(u):
        auth_as(u)
        return (await _abrir(client, "a001.pi")).status_code

    _tags(erp)
    assert await abrir(await _pessoa(db, make_user, ["pi"])) == 200
    assert (
        await abrir(await _pessoa(db, make_user, ["pi"], {"controle_estoque": {"view": True}}))
        == 403
    )
    assert await abrir(await _pessoa(db, make_user, [])) == 403  # sem tag, nada abre
    assert (
        await abrir(await _pessoa(db, make_user, ["pi"], {"estoque_produtos": {"edit": True}}))
        == 403
    )
    # O administrador de fora da lista do ERP não entra por aqui; o da lista vê todas as tags.
    assert await abrir(cena.admin) == 403
    monkeypatch.setattr(get_settings(), "erp_usuarios", cena.admin.email)
    assert await abrir(cena.admin) == 200
    r = await _abrir(client, "a001.pi")
    assert [c["sku"] for c in r.json()["codigos"]] == ["a001.pi", "a001.ci"]


@pytest.mark.asyncio
async def test_erp_fora_avisa_e_nunca_vira_vazio(
    db,
    client,
    auth_as,
    make_user,
    cena,
    monkeypatch,
):
    from app.services import estoque_movimentacao as mov

    async def fora(rota, params):
        raise mov.ErpForaError

    monkeypatch.setattr(mov, "ler_erp", fora)
    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await _abrir(client, "a001.pi")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "consulta_indisponivel"
    # Fora da cerca nem pergunta ao ERP: o mesmo 404 de sempre.
    assert (await _abrir(client, "a001.ci")).status_code == 404


@pytest.mark.asyncio
async def test_coluna_fechada_pelo_grupo_nao_vem_do_servidor(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    _saldo(erp, "a001.pi", 7)
    u = await _pessoa(db, make_user, ["pi"], EDITAR)
    u.colunas_grupo = {"estoque_produtos": {"ocultas": ["estoque", "cor", "produto_modelo"]}}
    await db.commit()
    auth_as(u)
    p = (await _abrir(client, "a001.pi")).json()
    assert p["codigos"] == [{"sku": "a001.pi", "tag_envio": ".pi"}]
    assert not {"total", "cor", "cor_id", "produto_modelo", "produto_modelo_id"} & set(p)
    assert "cor_id" not in p["campos"] and "cores" not in p["opcoes"]
    # E não altera o que não vê.
    r = await client.put(ROTA, json={"sku": "a001.pi", "cor_id": None})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campo_nao_permitido"
    assert (await db.get(ProdutoRegra, "a001", populate_existing=True)).cor_id is not None


# ------------------------------------------------------------------ Editar


@pytest.mark.asyncio
async def test_editar_grava_so_a_lista_com_o_efeito_e_o_registro_do_administrador(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    _tags(erp)
    _custo(erp, "a001.pi", "630")
    tipo_cor = await db.scalar(
        select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_COR)
    )
    azul = ProdutoCadastro(tipo_id=tipo_cor, nome="Azul")
    db.add(azul)
    await db.commit()
    pessoa = await _pessoa(db, make_user, ["pi"], EDITAR)
    auth_as(pessoa)
    p = (await _abrir(client, "a001.pi")).json()
    # Sem a carga de Vendas a Garantia é a da linha; sem centro de custo não há Produto modelo.
    assert p["pode_editar"] is True
    assert p["campos"] == ["altura", "comprimento", "cor_id", "ean", "largura", "nome", "peso"]
    assert {c["nome"] for c in p["opcoes"]["cores"]} == {"Azul", "Preto"}

    r = await client.put(
        ROTA,
        json={
            "sku": "a001.pi",
            "versao": p["versao"],
            "nome": "  Fone Bluetooth A001 - Azul ",
            "comprimento": "16,5",
            "peso": 0.25,
            "cor_id": str(azul.id),
            "ean": "7891000315507",
        },
    )
    assert r.status_code == 200, r.text
    q = r.json()
    assert (q["nome"], q["cor"], q["ean"]) == (
        "Fone Bluetooth A001 - Azul",
        "Azul",
        "7891000315507",
    )
    assert q["medidas"] == {"comprimento": "16.5", "largura": None, "altura": None, "peso": "0.25"}
    assert q["versao"] == p["versao"] + 1 and q["avisos"] == [] and q["custo"] == "630"

    # No ERP: o mesmo product.update do Fechar da página do administrador, com o e-mail da pessoa,
    # só com os campos mudados e valendo para os outros códigos do número (todas_as_tags).
    ator, payload = _eventos(erp)[-1]
    assert ator == pessoa.email
    assert payload == {
        "sku": "a001.pi",
        "version": p["versao"],
        "data": {
            "name": "Fone Bluetooth A001 - Azul",
            "length_cm": "16.5",
            "gross_weight_kg": "0.25",
        },
        "todas_as_tags": ["gross_weight_kg", "length_cm", "name"],
    }
    for sku in ("a001.pi", "a001.ci"):
        nome, ficha, _ = _no_erp(erp, sku)
        assert (nome, ficha["length_cm"], ficha["gross_weight_kg"], ficha["status"]) == (
            "Fone Bluetooth A001 - Azul",
            "16.500",
            "0.250",
            "active",
        ), sku
    assert _no_erp(erp, "a001.pi")[2] == "630"  # o custo não muda por aqui
    # No DaVinci: a mesma linha de produto_regras do administrador, com o id de quem alterou.
    regra = await db.get(ProdutoRegra, "a001", populate_existing=True)
    assert (regra.cor_id, regra.ean, regra.atualizado_por) == (azul.id, "7891000315507", pessoa.id)
    # Só um comando do ERP saiu, e nenhum cria, copia ou reativa código (regra sem tag).
    with erp.connection() as con:
        tipos = {
            r[0] for r in con.execute("SELECT kind FROM events WHERE actor=?", (pessoa.email,))
        }
    assert tipos == {"product.update"}


@pytest.mark.asyncio
async def test_o_aviso_de_ean_repetido_nao_diz_o_produto_de_fora_das_tags(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
    monkeypatch,
):
    """O EAN que já está em outro produto grava assim mesmo e avisa (M-186). A frase do
    administrador diz o código e o nome do outro; a de quem tem cerca, não: o x001.ci (outra tag, e
    inativo) responde 404 para ela, e o aviso não pode contar que ele existe."""
    ean = "7891000315507"
    db.add(ProdutoRegra(sku_base="x001", ean=ean))
    await db.commit()
    auth_as(await _pessoa(db, make_user, ["pi"], EDITAR))
    assert (await _abrir(client, "x001.ci")).status_code == 404
    r = await client.put(ROTA, json={"sku": "a001.pi", "ean": ean})
    assert r.status_code == 200, r.text
    assert (r.json()["ean"], r.json()["avisos"]) == (
        ean,
        ["Atenção: este EAN já está em outro produto."],
    )
    assert "x001" not in r.text and "Inativo" not in r.text
    assert (await db.get(ProdutoRegra, "a001", populate_existing=True)).ean == ean
    # O administrador da lista do ERP (sem cerca) lê a frase inteira, a da página dele.
    monkeypatch.setattr(get_settings(), "erp_usuarios", cena.admin.email)
    auth_as(cena.admin)
    r = await client.put(ROTA, json={"sku": "a001.pi", "ean": ean})
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == ["Atenção: o mesmo EAN está em x001 (Inativo)."]


@pytest.mark.asyncio
async def test_garantia_e_produto_modelo_quando_o_produto_os_tem(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    db.add(ProdutoRegraCarga(nome=CARGA_VENDAS_M525, copia="produto_regras_backup_teste"))
    regra = await db.get(ProdutoRegra, "z2825")
    modelo = await db.get(ProdutoCadastro, regra.produto_modelo_id)
    regra.centro_custo_id = modelo.centro_custo_id
    outro = ProdutoCadastro(
        tipo_id=modelo.tipo_id, nome="A18", centro_custo_id=modelo.centro_custo_id
    )
    db.add(outro)
    await db.commit()
    pessoa = await _pessoa(db, make_user, ["us"], EDITAR)
    auth_as(pessoa)
    p = (await _abrir(client, "z2825")).json()
    assert {"garantia_meses", "produto_modelo_id"} <= set(p["campos"])
    assert [m["nome"] for m in p["opcoes"]["modelos"]] == ["A17", "A18"]
    r = await client.put(
        ROTA, json={"sku": "z2825", "garantia_meses": "12", "produto_modelo_id": str(outro.id)}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["garantia_meses"], r.json()["produto_modelo"]) == (12, "A18")
    regra = await db.get(ProdutoRegra, "z2825", populate_existing=True)
    assert (regra.garantia_meses, regra.produto_modelo_id, regra.atualizado_por) == (
        12,
        outro.id,
        pessoa.id,
    )
    assert _eventos(erp) == []  # nada do ERP mudou


@pytest.mark.asyncio
async def test_so_ver_nao_grava_e_fora_das_tags_e_o_mesmo_404(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    antes = _no_erp(erp, "a001.pi")
    so_ve = await _pessoa(db, make_user, ["pi"])
    auth_as(so_ve)
    versao = (await _abrir(client, "a001.pi")).json()["versao"]
    r = await client.put(ROTA, json={"sku": "a001.pi", "versao": versao, "nome": "Outro nome"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sem_editar"
    # Com Editar: produto de outra tag, inativo ou inexistente = o mesmo 404, antes de olhar o
    # corpo (até um corpo com campo proibido responde 404, sem dizer que o produto existe).
    auth_as(await _pessoa(db, make_user, ["pi"], EDITAR))
    for corpo in (
        {"sku": "a001.ci", "versao": 0, "nome": "Outro nome"},
        {"sku": "a001.ci", "cost_price": "1"},
        {"sku": "a002.pi", "versao": 1, "nome": "Outro nome"},
        {"sku": "naoexiste.pi", "versao": 0, "nome": "Outro nome"},
        {"versao": 0, "nome": "Outro nome"},
        {"sku": ["a001.pi"], "nome": "Outro nome"},
    ):
        r = await client.put(ROTA, json=corpo)
        assert (r.status_code, r.json()) == (404, NAO_ENCONTRADO), corpo
    # Sem tag de estoque, nem com Editar.
    auth_as(await _pessoa(db, make_user, [], EDITAR))
    r = await client.put(ROTA, json={"sku": "a001.pi", "versao": versao, "nome": "Outro nome"})
    assert r.status_code == 403
    assert _no_erp(erp, "a001.pi") == antes and _no_erp(erp, "a001.ci")[0] == antes[0]
    assert _eventos(erp) == []


@pytest.mark.asyncio
async def test_campo_fora_da_lista_e_recusado_e_nada_grava(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    _custo(erp, "a001.pi", "630")
    antes = _no_erp(erp, "a001.pi")
    cor_antes = (await db.get(ProdutoRegra, "a001")).cor_id
    auth_as(await _pessoa(db, make_user, ["pi"], EDITAR))
    versao = (await _abrir(client, "a001.pi")).json()["versao"]
    # Cada campo proibido, sozinho e junto de um campo permitido (que também não grava).
    for campo, valor in (
        ("custo", "1"), ("cost_price", "1"), ("price", "1"), ("status", "inactive"),
        ("situacao", "Inativo"), ("novo_sku", "a999.pi"), ("codigo", "a999.pi"), ("kind", "kit"),
        ("type", "service"), ("structure", {"version": 0, "components": []}), ("category", "x"),
        ("tag_envio", ".ci"), ("tags", [".ci"]), ("ncm", "85171300"), ("origem_fiscal", "1"),
        ("duimp_padrao", "x"), ("centro_custo_id", None), ("categoria_venda_id", None),
        ("condicao_ids", []), ("margem_min", 1), ("prioridade_estoque", "sp"), ("compras", True),
        ("vendas", False), ("certificado_id", None), ("modelo", "x"), ("composicao_id", None),
        ("produto_modelo_fabricante", "x"), ("data", {"cost_price": "1"}), ("todas_as_tags", []),
        ("suppliers", []), ("tax", {}), ("gtin", "7891000315507"),
    ):  # fmt: skip
        for corpo in (
            {"sku": "a001.pi", campo: valor},
            {"sku": "a001.pi", "versao": versao, "nome": "Mudou", "cor_id": None, campo: valor},
        ):
            r = await client.put(ROTA, json=corpo)
            assert r.status_code == 403, (campo, r.text)
            assert r.json()["detail"]["code"] == "campo_nao_permitido", campo
    # Campo da lista que NESTE produto não se altera (Garantia antes da carga; Produto modelo sem
    # centro de custo): 422, também sem gravar o resto.
    for campo in ("garantia_meses", "produto_modelo_id"):
        r = await client.put(
            ROTA, json={"sku": "a001.pi", "versao": versao, "nome": "Mudou", campo: None}
        )
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "campo_nao_permitido"), campo
    # Valor que o DaVinci recusa (EAN com dígito errado): nada grava, nem a descrição do envio.
    r = await client.put(
        ROTA, json={"sku": "a001.pi", "versao": versao, "nome": "Mudou", "ean": "7891000315500"}
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "ean_invalido", r.text
    assert "Nada foi gravado" in r.json()["detail"]["message"]
    # Página velha, descrição vazia, medida que não é número, nenhum campo, corpo que não é objeto.
    for corpo, status, code in (
        ({"sku": "a001.pi", "versao": versao + 1, "nome": "Mudou"}, 409, "product_conflict"),
        ({"sku": "a001.pi", "nome": "Mudou"}, 409, "product_conflict"),
        ({"sku": "a001.pi", "versao": True, "nome": "Mudou"}, 409, "product_conflict"),
        ({"sku": "a001.pi", "versao": versao, "nome": "  "}, 422, "invalid_field"),
        ({"sku": "a001.pi", "versao": versao, "nome": "x" * 121}, 422, "invalid_field"),
        ({"sku": "a001.pi", "versao": versao, "peso": "muito"}, 422, "medida_invalida"),
        ({"sku": "a001.pi", "versao": versao, "altura": -1}, 422, "medida_invalida"),
        ({"sku": "a001.pi", "versao": versao, "largura": True}, 422, "medida_invalida"),
        ({"sku": "a001.pi", "versao": versao}, 422, "sem_campo"),
    ):
        r = await client.put(ROTA, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (status, code), (corpo, r.text)
    assert (await client.put(ROTA, json=["a001.pi"])).status_code == 422
    assert _no_erp(erp, "a001.pi") == antes
    assert (await db.get(ProdutoRegra, "a001", populate_existing=True)).cor_id == cor_antes
    assert (await db.get(ProdutoRegra, "a001")).ean is None
    assert _eventos(erp) == []


@pytest.mark.asyncio
async def test_recusa_do_erp_volta_com_a_frase_dele_e_nada_grava(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    # O ERP ainda sem a lista de tags de envio recusa o "vale para todas as tags" (a mesma recusa
    # que o administrador recebe ao Fechar a página): a descrição fica como estava.
    antes = _no_erp(erp, "a001.pi")
    auth_as(await _pessoa(db, make_user, ["pi"], EDITAR))
    versao = (await _abrir(client, "a001.pi")).json()["versao"]
    r = await client.put(ROTA, json={"sku": "a001.pi", "versao": versao, "nome": "Mudou"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "tags_envio"), r.text
    assert _no_erp(erp, "a001.pi") == antes


@pytest.mark.asyncio
async def test_no_kit_as_medidas_nao_se_alteram_e_a_descricao_sim(
    db,
    client,
    auth_as,
    make_user,
    erp,
    cena,
):
    erp.command(
        "criar-kit",
        "product.create",
        {
            "sku": "a001.pi+a002.pi",
            "name": "Kit fones",
            "kind": "kit",
            "components": [{"sku": "a001.pi", "quantity": "1"}],
        },
    )
    _tags(erp)
    auth_as(await _pessoa(db, make_user, ["pi"], EDITAR))
    p = (await _abrir(client, "a001.pi+a002.pi")).json()
    assert p["kit"] is True and not set(svc.MEDIDAS) & set(p["campos"]) and "nome" in p["campos"]
    r = await client.put(ROTA, json={"sku": p["sku"], "versao": p["versao"], "altura": "3"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "campo_nao_permitido")
    r = await client.put(
        ROTA, json={"sku": p["sku"], "versao": p["versao"], "nome": "Kit de fones"}
    )
    assert r.status_code == 200 and r.json()["nome"] == "Kit de fones"
    # A estrutura do kit não é desta porta: continua a mesma.
    with erp.connection() as con:
        pecas = con.execute("SELECT components FROM products WHERE sku=?", (p["sku"],)).fetchone()
    assert [c["sku"] for c in json.loads(pecas[0])] == ["a001.pi"]


@pytest.mark.asyncio
async def test_excluir_nao_libera_nada_a_mais(db, client, auth_as, make_user, erp, cena):
    auth_as(await _pessoa(db, make_user, ["pi"], EXCLUIR))
    p = (await _abrir(client, "a001.pi")).json()
    assert p["campos"] == ["altura", "comprimento", "cor_id", "ean", "largura", "nome", "peso"]
    assert (await client.delete(ROTA, params={"sku": "a001.pi"})).status_code == 405
    r = await client.put(ROTA, json={"sku": "a001.pi", "status": "deleted"})
    assert r.status_code == 403
    assert _no_erp(erp, "a001.pi")[1]["status"] == "active"
    # As rotas do administrador continuam só dele: produto-regras e o portão do ERP.
    assert (await client.put("/api/produto-regras/a001.pi", json={"ean": ""})).status_code == 403
    assert (await client.get("/api/erp-gate/authorize")).status_code in (401, 403)


# ------------------------------------------------------------ a regra única e a tabela fechada


@pytest.mark.asyncio
async def test_a_regra_unica_e_os_sinais_do_me(db, client, auth_as, make_user, cena):
    async def sinais(u):
        auth_as(u)
        eu = (await client.get("/api/auth/me")).json()
        assert eu["erp_produtos"] is erp_acesso.ve_produtos(u)
        assert eu["erp_produtos_editar"] is erp_acesso.produtos_edita(u)
        return eu["erp_produtos"], eu["erp_produtos_editar"]

    assert await sinais(await _pessoa(db, make_user, ["pi"])) == (True, False)
    assert await sinais(await _pessoa(db, make_user, ["pi"], EDITAR)) == (True, True)
    assert await sinais(await _pessoa(db, make_user, ["pi"], EXCLUIR)) == (True, True)
    # Editar sem Ver, sem tag, formato torto e o administrador: nada.
    assert await sinais(
        await _pessoa(db, make_user, ["pi"], {"estoque_produtos": {"edit": True}})
    ) == (
        False,
        False,
    )
    assert await sinais(await _pessoa(db, make_user, [], EDITAR)) == (False, False)
    torto = {"estoque_produtos": {"view": True, "edit": "sim", "delete": 1}}
    assert await sinais(await _pessoa(db, make_user, ["pi"], torto)) == (True, False)
    assert await sinais(cena.admin) == (False, False)


def test_a_tabela_fechada_so_tem_o_product_update_e_a_lista_combinada():
    assert svc.COMANDOS_DO_ERP == {"product.update"}
    assert svc.CAMPOS == {
        "nome", "comprimento", "largura", "altura", "peso", "cor_id", "produto_modelo_id",
        "garantia_meses", "ean",
    }  # fmt: skip
    # O que vai ao ERP: só o nome e as quatro medidas Reais (nunca custo, situação ou estrutura).
    assert set(svc.CAMPOS_ERP.values()) == {
        "name", "length_cm", "width_cm", "height_cm", "gross_weight_kg",
    }  # fmt: skip


def test_a_recusa_de_outro_codigo_do_numero_nao_diz_o_codigo_de_fora_das_tags():
    # O ERP diz "a001.ci: frase" quando quem recusa é outro código do mesmo número.
    frase = "O produto mudou. Atualize antes de salvar."
    assert svc._sem_codigo_de_fora(f"a001.ci: {frase}", ["pi"], {}) == frase
    assert svc._sem_codigo_de_fora(f"a001.pi: {frase}", ["pi"], {}) == f"a001.pi: {frase}"
    assert svc._sem_codigo_de_fora(f"a001.ci: {frase}", None, None) == f"a001.ci: {frase}"
    assert svc._sem_codigo_de_fora("Preencha nome (até 120 caracteres).", ["pi"], {}) == (
        "Preencha nome (até 120 caracteres)."
    )
    assert svc._sem_codigo_de_fora("Medida inválida: use um número.", ["pi"], {}) == (
        "Medida inválida: use um número."
    )


@pytest.mark.asyncio
async def test_comando_fora_da_tabela_nem_sai(make_user):
    u = await make_user(role=UserRole.USER, permissions=EDITAR)
    for tipo in ("product.create", "product.clone", "product.rename", "product.restore", "x"):
        with pytest.raises(svc.RecusaError) as e:
            await svc._comando(u, tipo, {})
        assert e.value.status == 403
