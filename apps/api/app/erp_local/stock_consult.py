"""Estoque › Produtos for who only consults (05/12/2026): what DaVinci's /api/estoque/consulta
reads from the ERP, read only, over the internal network (the person's screen never calls this
route). Only what that tab shows: no cost, no price, no supplier (11/12/2026: the product page of
the tab, `produto`, shows the cost, read only, as the owner allowed).

M-549 (06/12/2026): with `todas` (GET ...?situacao=todas) the inactive products come too, each
with its "situacao" and the answer with "situacoes": "todas" (DaVinci tells this ERP from one of
before by it). It is the bulk read of DaVinci's rule that turns Vendas off for the stock clearance
(services/disponivel_erp): the available of a number adds up its codes, active or not. Deleted
products never come (the number panel, product-number.js numeroAgrupar, leaves them out too).
"""

import json
from collections import defaultdict

from app.erp_local import product_details
from app.erp_local.core import LocalERP, available_total, balance_total, sku_key
from app.erp_local.deposits import snapshot as deposits_snapshot

TODAS = "todas"


def products(erp, db, todas=False, *, skus=None, saldos=False):
    """Every active product and kit (services have no stock), with the Estoque column of the
    Produtos list: the available of the deposits that count in the total, None when unknown.
    `todas`: the inactive ones too (never the deleted), each with its situacao."""
    deposits = [d for d in deposits_snapshot(db) if not d["exclude_from_total"]]
    wanted = ("active", "inactive") if todas else ("active",)
    out = []
    sql = (
        "SELECT p.sku, p.name, p.kind, p.components, c.name AS category "
        "FROM r_products p LEFT JOIN r_own_product_categories pc ON pc.sku=p.sku "
        "LEFT JOIN own_categories c ON c.id=pc.category_id "
        "WHERE p.kind<>'service'"
    )
    params = ()
    if skus is not None:
        # SKU antigos podem ter grafia/acentos que o NOCASE do SQLite não normaliza.
        # Lemos apenas os códigos aqui; a projeção de saldos segue restrita aos pedidos.
        procurados = {sku_key(sku) for sku in skus}
        gravados = [
            sku for (sku,) in db.execute("SELECT sku FROM r_products") if sku_key(sku) in procurados
        ]
        sql += " AND p.sku IN (SELECT value FROM json_each(?))"
        params = (json.dumps(gravados),)
    for row in db.execute(sql + " ORDER BY p.sku", params):
        status = product_details.details(db, row["sku"])["status"]
        if status not in wanted:
            continue
        product = {
            "sku": row["sku"],
            "kind": row["kind"],
            "components": json.loads(row["components"] or "[]"),
        }
        balances = erp.balances(db, product, deposits)
        available = available_total(balances)
        item = {
            "sku": row["sku"],
            "nome": row["name"],
            "kit": row["kind"] == "kit",
            "categoria": row["category"] or None,
            "disponivel": str(available) if available is not None else None,
        }
        if saldos:
            for key, field in (("fisico", "physical"), ("reserva", "reserved")):
                total = balance_total(balances, field)
                item[key] = str(total) if total is not None else None
        if todas:
            item["situacao"] = status
        out.append(item)
    return {"produtos": out, "situacoes": TODAS} if todas else {"produtos": out}


def por_codigo(produtos, codigos):
    """O código exato ou, para grafias antigas, o único que difere só nas maiúsculas."""
    exatos = {p["sku"]: p for p in produtos}
    por_grafia = defaultdict(list)
    for p in produtos:
        por_grafia[sku_key(p["sku"])].append(p)
    achados = {}
    for codigo in codigos:
        if codigo in exatos:
            achados[codigo] = exatos[codigo]
        elif len(candidatos := por_grafia.get(sku_key(codigo), [])) == 1:
            achados[codigo] = candidatos[0]
    return achados


def registro_do_item(item):
    """SKU de estoque escolhido pela reserva para este item, ou o próprio código da venda."""
    return item.get("registro") or item["sku"]


def dos_pedidos(db, pedidos):
    """Calcula uma vez por SKU do resultado. Os saldos nunca ficam no cache das vendas."""
    skus = {registro for p in pedidos for i in p["itens"] if (registro := registro_do_item(i))}
    if not skus:
        return {}
    catalogo = products(LocalERP, db, todas=True, skus=skus)
    return por_codigo(catalogo["produtos"], skus)


# 16/12/2026 (Eduardo: "precisa ter todos corretamente"): a Categoria de venda, as Produtos
# condições e o Centro de custo também para quem só consulta o Pedidos. A tela inteira manda ao
# DaVinci (POST /api/produto-regras/lista), para cada produto do cadastro que não está excluído e
# tem código de até 120, o código, a `linha` (price_table.pricing_id, até 64) e o nome da categoria
# do ERP (até 120) — static/ product-list.js p2RulesItems — e acha cada item pelo código dele
# (static/pedidos2.js pvRuleOf(i.sku): o exato ou, sem ele, o mesmo em minúsculas). Com
# `regras_do_cadastro` no corpo da lista (só o DaVinci manda: services/pedidos_consulta), o ERP põe
# em cada item da página o MESMO par para o produto daquele código, com o código do cadastro; sem
# produto, None (a célula "—", como na tela inteira). Só lê.
REGRA_SKU_MAX, REGRA_LINHA_MAX, REGRA_CATEGORIA_MAX = 120, 64, 120


def regras_dos_codigos(db, vivos):
    """{código do cadastro: {codigo, linha, categoria}} — o que p2RulesItems manda de cada um.
    `vivos` = códigos do cadastro já sem o excluído e sem o longo (quem chama escolhe)."""
    from app.erp_local import price_table

    regras = {}
    if not vivos:
        return regras
    categorias = {
        r[0]: r[1]
        for r in db.execute(
            "SELECT pc.sku, c.name FROM r_own_product_categories pc "
            "JOIN own_categories c ON c.id=pc.category_id "
            "WHERE pc.sku IN (SELECT value FROM json_each(?))",
            (json.dumps(vivos),),
        )
    }
    # A mesma cópia que o state usa (core.py), só as linhas: o pricing_id não depende do resto.
    lines = price_table.index(db, so_linhas=True)
    for sku in vivos:
        linha = str((price_table.for_sku(lines, sku) or {}).get("pricing_id") or "")
        categoria = str(categorias.get(sku) or "")
        regras[sku] = {
            "codigo": sku,
            "linha": linha if 0 < len(linha) <= REGRA_LINHA_MAX else None,
            "categoria": categoria if 0 < len(categoria) <= REGRA_CATEGORIA_MAX else None,
        }
    return regras


def regras_dos_pedidos(db, pedidos):
    codigos = {
        i["sku"] for p in pedidos for i in p["itens"] if isinstance(i.get("sku"), str) and i["sku"]
    }
    if not codigos:
        return
    procurados = {c.lower() for c in codigos}
    # O cadastro como o state o lê (as faces por armazém e o produto sem armazém; também o serviço),
    # sem o excluído (productStatusOf) e sem o código longo.
    vivos = [
        sku
        for (sku,) in db.execute("SELECT sku FROM r_products")
        if sku
        and str(sku).lower() in procurados
        and len(sku) <= REGRA_SKU_MAX
        and product_details.details(db, sku)["status"] != "deleted"
    ]
    exatos = set(vivos)
    por_minuscula = {}
    # O Map da tela inteira (pvRuleOf): os produtos na ordem do state (por código, ORDER BY
    # sku) e, entre grafias antigas que só mudam em maiúsculas (antes da M-130), a ÚLTIMA vence.
    for sku in sorted(vivos):
        por_minuscula[sku.lower()] = sku
    regras = regras_dos_codigos(db, vivos)
    for p in pedidos:
        for i in p["itens"]:
            sku = i.get("sku")
            codigo = (
                (sku if sku in exatos else por_minuscula.get(sku.lower()))
                if isinstance(sku, str) and sku
                else None
            )
            i["regra"] = regras.get(codigo) if codigo else None


# 11/12/2026 (dono, para o pessoal de vendas: "abrir o painel ... para poder mudar a cor, o código
# do produto etc"; "pode liberar o custo também"): a página de UM produto da aba Produtos de
# consulta. Só o que essa página mostra, por lista fechada: o código, o nome, kit, categoria, o
# disponível, a versão do cadastro (a do product.update), as medidas Reais e o Custo (só para ler:
# o mesmo número do "Custo (R$)" da página do administrador, com a soma das peças no kit,
# custo_kit); e os códigos ativos do mesmo número (os outros armazéns), cada um com o Disponível.
# Nunca preço, fornecedor, fiscal ou histórico. Só produto ativo (o que a lista mostra); o resto
# vem como {"produto": None} (o DaVinci responde o mesmo 404 de "não existe"). Quem cerca por tag é
# o DaVinci (services/estoque_consulta_produto.py), que só chama isto depois da cerca.
MEDIDAS_DA_PAGINA = {
    "length_cm": "comprimento",
    "width_cm": "largura",
    "height_cm": "altura",
    "gross_weight_kg": "peso",
}


def _custo(db, codigo):
    """O Custo (R$) do produto como a página do administrador o mostra (LocalERP.snapshot): o
    guardado; no kit, a soma das peças (custo_kit.pela_soma), senão o guardado no kit."""
    from app.erp_local import armazem, custo_kit

    sku = armazem.numero(db, codigo)[0]
    custos = dict(db.execute("SELECT sku,cost_price FROM product_pricing").fetchall())
    linha = db.execute("SELECT kind,components FROM products WHERE sku=?", (sku,)).fetchone()
    soma = (
        custo_kit.pela_soma(json.loads(linha["components"] or "[]"), custos)
        if linha is not None and linha["kind"] == "kit"
        else None
    )
    return soma if soma is not None else custos.get(sku)


def produto(erp, db, sku):
    from app.erp_local import tags_envio
    from app.erp_local.core import ERPError

    lidos = products(erp, db, skus=[sku])["produtos"]
    achado = por_codigo(lidos, [sku]).get(sku)
    if achado is None:
        return {"produto": None, "codigos": []}
    codigo = achado["sku"]
    ficha = product_details.details(db, codigo)
    try:
        outros = tags_envio.outros_codigos(db, codigo)
    except ERPError:  # sem a lista de tags lida: só o próprio código
        outros = []
    irmaos = (
        [p for p in products(erp, db, skus=outros)["produtos"] if p["kit"] == achado["kit"]]
        if outros
        else []
    )
    return {
        "produto": {
            **achado,
            "versao": ficha["version"],
            "custo": _custo(db, codigo),
            **{nome: ficha.get(campo) for campo, nome in MEDIDAS_DA_PAGINA.items()},
        },
        "codigos": [achado, *sorted(irmaos, key=lambda p: p["sku"])],
    }
