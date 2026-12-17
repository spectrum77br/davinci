"""Estoque › Incluir › Novo produto, e o armazém que abre no lançamento (M-741, 10/12/2026).

Pedido do dono (09/12): "Deixa uma opção apenas para incluir um produto. Os kits são criados de
forma automática depois que o produto é criado. Ao criar um produto, o sistema deve obrigar a
preencher os campos obrigatórios." Em 10/12, com a base sem o armazém no código (armazem.py), ele
escolheu "b) Na 1ª Entrada": o produto nasce sem armazém e a Entrada (ou o Transferir) num armazém
é que o abre, também nos produtos antigos, no lugar do Copiar produto.

Aqui fica a parte do Estoque; os campos que moram no DaVinci (Cor, Centro de custo, Categoria de
venda, Condição, NCM, DUIMP) e a lista dos kits (Cadastros › Estoque composição) quem confere e
manda é a rota dele (services/produto_incluir.py), que chama as duas rotas daqui:

  POST /api/erp-local/estoque/incluir/previa  {sku, kind?}  só lê o código e o Formato: as peças
                                              e o Custo somado; nada é pedido além disso
  POST /api/erp-local/estoque/incluir         comando product.include (Idempotency-Key): o
                                              produto e os kits numa gravação só, ou nada

O produto novo é UMA linha em `products`, sem linha em `produto_armazens` e sem saldo: o código
vem sem o armazém no fim ("Sem o armazém no fim: escreva dg200."). Os kits do celular são uma linha
cada (dg200+a001), também sem armazém.

O armazém abre no lançamento (`a_abrir` / `abrir`, chamados pelo estoque_proprio): a Entrada em
dg200.ci, ou o destino dg200.ci de um Transferir, de um produto que ainda não está no .ci (ou está
excluído lá) abre o .ci como Ativo e lança, na mesma gravação; abrem junto no .ci os kits ativos
desse produto com todas as peças abertas lá. Saída, origem de Transferir e baixa de pedido nunca
abrem. Mala, eletro e o código z da Devolução moram no "geral" (o código sem tag); desde 17/12/2026
(M-1023) também abrem outro armazém pelo Transferir (z2845 → z2845.sp; a Entrada não abre), e o
geral continua sendo o código sem tag, na tag em que a tela o mostra (`tag_do_geral`: a do campo
Tag de envio, senão .cd), que nunca vira linha de `produto_armazens`.

O código excluído volta pelo Novo produto com o cadastro novo, ativo e sem armazém (os armazéns
excluídos dele saem e vão no resultado do comando, `armazens_antigos`), se não sobrou saldo.
"""

import json
import re
from decimal import Decimal

from app.erp_local import armazem, product_details
from app.erp_local.core import ERPError, number, sku_taken, text

COMMAND = "product.include"
CODIGO = re.compile(r"[a-z0-9][a-z0-9._+\-]{0,99}")
_FIM_DE_LETRAS = re.compile(r"\.[a-z]{2,3}\Z")
# Mala e eletro não têm armazém (o saldo fica no "geral"; a Tag de envio deles é a .cd).
_SEM_ARMAZEM = re.compile(r"(?:mala|eletro)", re.IGNORECASE)
# O código z da Devolução também não (M-463: a tag dele é um campo do cadastro).
_Z = re.compile(r"z\d{4,}", re.IGNORECASE)
CAMPOS = frozenset(
    {"sku", "kind", "name", "cost_price", "category", "details", "kits", "categoria_kit"}
)
DETALHES = frozenset(product_details.DETAIL_FIELDS) - {"status"}
MAX_KITS = 20
NOME_MAX = 120

ESCOLHA_O_ARMAZEM = "Escolha o armazém: lance no 0 dele."
SO_NO_CD = "Mala e eletro ficam no .cd."
KIT_SEM_ESTOQUE = "Kit não tem estoque próprio."
SO_COMPOSTO = "Com + ou tamanhos em sequência, só Composto."
SEM_PECAS = "Composto sem peças no código."
CUSTO = "Custo maior que 0."


def _recusa(code, message, status=422):
    return ERPError(code, message, status)


def _produto(db, sku):
    return db.execute(
        "SELECT sku,name,kind,components FROM products WHERE sku=?", (sku,)
    ).fetchone()


def situacao(db, sku):
    """A Situação do número: com armazéns, ativo se algum está ativo (senão inativo, senão
    excluído); sem armazém, a da ficha."""
    return armazem.situacao(db, sku) or product_details.details(db, sku)["status"]


def categoria(db, sku):
    row = db.execute(
        "SELECT c.name FROM own_product_categories p JOIN own_categories c ON c.id=p.category_id"
        " WHERE p.sku=?",
        (sku,),
    ).fetchone()
    return str(row[0] or "").strip() if row else ""


def fica_no_geral(db, sku):
    """Mala, eletro e o código z da Devolução: o código sem tag mora no "geral". Desde 17/12/2026
    (M-1023) podem ter outros armazéns também (z2845.sp), abertos pelo Transferir."""
    return bool(_SEM_ARMAZEM.match(categoria(db, sku)) or _Z.fullmatch(str(sku)))


def tag_do_geral(db, sku):
    """A tag em que a tela mostra o código sem tag de quem fica no geral (M-1023): a do campo Tag
    de envio do cadastro (M-463: z0218 → .dv; store_sales_filtros.tag_do_codigo), se está em
    Cadastros › Tag de envio; senão a .cd. É a "tag do geral": o Transferir não abre armazém nela
    e a reserva conta o geral nela (reserva_pedidos.armazens_do_item)."""
    from app.erp_local import store_sales_filtros

    codigo = str(sku or "").strip().lower()
    campo = "" if "+" in codigo else store_sales_filtros._tags_produto(db).get(codigo, "")
    return campo if campo and campo in armazem.armazens(db) else store_sales_filtros.TAG_PADRAO


def custo(db, sku):
    row = db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    try:
        valor = Decimal(str(row[0])) if row and row[0] not in (None, "") else Decimal(0)
    except ArithmeticError:
        return Decimal(0)
    return valor if valor.is_finite() else Decimal(0)


def _texto(valor):
    return format(valor.normalize(), "f") if valor else "0"


# ---- o armazém que abre no lançamento


def _aberto(db, sku, tag):
    info = armazem.do_produto(db, sku).get(tag)
    return info is not None and info["status"] != "deleted"


def a_abrir(db, codigo, *, transferir=False):
    """O (produto, armazém) que a Entrada ou o destino do Transferir (`transferir`) vai abrir, None
    quando não há o que abrir (o código já é um produto daqui, ou não existe: quem chama responde
    como sempre), ou a recusa. Só lê."""
    if not armazem.nova(db):
        return None
    code = str(codigo or "").strip()
    if not code:
        return None
    numero, tag = armazem.ler(code, armazem.armazens(db))
    stored = sku_taken(db, numero)
    if stored is None:
        return None
    kit = _produto(db, stored)["kind"] != "simple"
    if not tag:
        # O número sozinho: só quem mora no geral recebe assim (M-1023: também depois de abrir
        # outro armazém, z2845 com o z2845.sp; Devolução, Manutenção e Compras lançam nele).
        if kit or fica_no_geral(db, stored):
            return None
        raise _recusa("armazem", ESCOLHA_O_ARMAZEM)
    if _aberto(db, stored, tag):
        return None
    if kit:
        raise _recusa("kit", KIT_SEM_ESTOQUE)
    if fica_no_geral(db, stored):
        lance = f"Mala e eletro não levam o armazém: lance no {stored}."
        # M-1023 (17/12/2026), o dono: "O produto pode ser transferido para qualquer estoque,
        # independente de sua condição, centro de custo." Pelo Transferir, mala, eletro e z abrem
        # os outros armazéns; a tag do geral (.cd, ou a do campo) é o próprio código sem tag, nunca
        # um armazém. A Entrada (a tela e o lote da Compras) segue como era: só no código sem tag
        # ou num armazém que o Transferir já abriu.
        if not transferir:
            raise _recusa("armazem", SO_NO_CD if tag != ".cd" else lance)
        if tag == tag_do_geral(db, stored):
            raise _recusa("armazem", lance)
    estado = situacao(db, stored)
    if estado == "inactive":
        raise _recusa("inativo", f"O {stored} está inativo: ative no cadastro.", 409)
    if estado == "deleted":
        raise _recusa(
            "excluido", f"O {stored} está excluído: inclua de novo pelo Novo produto.", 409
        )
    return stored, tag


def _abrir_um(db, sku, tag):
    if tag in armazem.do_produto(db, sku):  # estava excluído lá: volta ativo
        db.execute(
            f"UPDATE {armazem.TABELA} SET status=? WHERE sku=? AND depot=?",  # noqa: S608
            (armazem.ATIVO, sku, tag),
        )
    else:
        armazem.abrir(db, sku, tag)


def abrir(db, sku, tag):
    """Abre o produto no armazém (ativo, saldo zero) e, junto, os kits ativos dele que passam a
    ter todas as peças abertas lá. Devolve os códigos abertos, como as telas os leem."""
    _abrir_um(db, sku, tag)
    abertos = [armazem.codigo_de(sku, tag)]
    do_geral = fica_no_geral(db, sku)
    for row in db.execute("SELECT sku,components FROM products WHERE kind='kit'").fetchall():
        pecas = [p for p in json.loads(row["components"] or "[]") if isinstance(p, dict)]
        if not any(p.get("sku") == sku and not p.get("depot") for p in pecas):
            continue
        kit = row["sku"]
        if tag in armazem.do_produto(db, kit) or situacao(db, kit) != "active":
            continue
        # M-1023: o kit com peça de mala, eletro ou z que não mora no geral (a categoria não é Mala
        # nem Eletro) não abre: senão o código sem tag dele sumiria das listas e o geral dele junto.
        # Segue como hoje, sem armazém, lendo a peça no geral.
        if do_geral and not fica_no_geral(db, kit):
            continue
        if all(p.get("depot") or _aberto(db, p.get("sku"), tag) for p in pecas):
            armazem.abrir(db, kit, tag)
            abertos.append(armazem.codigo_de(kit, tag))
    return abertos


# ---- o código e o Formato do produto novo


def _sem_tag(parte, tags):
    baixa = parte.lower()
    tag = next((t for t in tags if t and len(baixa) > len(t) and baixa.endswith(t)), "")
    return parte[: len(parte) - len(tag)] if tag else parte


def _peca(db, codigo):
    stored = sku_taken(db, codigo)
    if stored is None:
        raise _recusa("peca", f"A peça {codigo} não existe.")
    row = _produto(db, stored)
    if row["kind"] != "simple":
        raise _recusa("peca", f"A peça {stored} não é um produto simples.")
    if situacao(db, stored) != "active":
        raise _recusa("peca", f"A peça {stored} não está ativa.")
    return row


def _plano(db, sku, kind):
    """O que o código e o Formato dizem: o código, o Formato, as peças (do Composto), o Custo
    somado delas e se é um excluído que volta. Só lê; recusa com a frase da tela."""
    from app.erp_local.kits_composto_m531 import pecas_do_codigo, pela_regra

    code = str(sku or "").strip().lower()
    partes = code.split("+")
    if not CODIGO.fullmatch(code) or not all(p.strip() for p in partes):
        raise _recusa("codigo", "Código inválido: use letras, números, ponto, traço e +.")
    tags = armazem.armazens(db)
    sem = "+".join(_sem_tag(p, tags) for p in partes)
    if sem != code:
        raise _recusa("codigo", f"Sem o armazém no fim: escreva {sem}.")
    for parte in partes:
        fim = _FIM_DE_LETRAS.search(parte)
        if fim:
            raise _recusa("codigo", f"O fim {fim.group(0)} não é armazém: tire do código.")
    composto = pela_regra(code)
    kind = kind if kind not in (None, "") else ("kit" if composto else "simple")
    if kind not in {"simple", "kit"}:
        raise _recusa("formato", "Escolha o Formato: Simples ou Composto.")
    if kind == "simple" and composto:
        raise _recusa("formato", SO_COMPOSTO)
    if kind == "kit" and not composto:
        raise _recusa("formato", SEM_PECAS)
    existente, volta = sku_taken(db, code), False
    if existente is not None:
        estado = situacao(db, existente)
        if estado == "inactive":
            raise _recusa("existe", f"O {existente} já existe, inativo: ative no cadastro.", 409)
        if estado != "deleted":
            raise _recusa("existe", f"Já existe o {existente}.", 409)
        if _produto(db, existente)["kind"] != kind:
            raise _recusa("existe", f"O {existente} excluído tem outro Formato.", 409)
        for row in db.execute("SELECT physical,reserved FROM balances WHERE sku=?", (existente,)):
            if Decimal(row["physical"]) or Decimal(row["reserved"]):
                raise _recusa("existe", f"O {existente} excluído ainda tem saldo.", 409)
        code, volta = existente, True
    pecas, soma = [], Decimal(0)
    for codigo, quantidade in (pecas_do_codigo(code) if kind == "kit" else {}).items():
        row = _peca(db, codigo)
        valor = custo(db, row["sku"])
        soma += valor * quantidade
        pecas.append(
            {
                "sku": row["sku"],
                "nome": row["name"],
                "quantidade": quantidade,
                "custo": _texto(valor),
            }
        )
    return {"sku": code, "kind": kind, "pecas": pecas, "custo": soma, "volta": volta}


def previa(erp, body):
    """POST .../estoque/incluir/previa. Não grava. Com {sku, kind?}: só o código e o Formato (as
    peças do Composto e o Custo somado), nada mais é pedido. Com "completo": o corpo inteiro do
    comando é conferido como na gravação (a rota do DaVinci confere assim antes de gravar o que
    mora lá), e vêm também os kits que seriam criados."""
    if not isinstance(body, dict):
        raise _recusa("codigo", "Informe o código.")
    with erp.connection() as db:
        db.execute("BEGIN")
        if body.get("completo"):
            conferido = _conferir(db, {k: v for k, v in body.items() if k != "completo"})
            plano, kits = conferido["plano"], [k for k, *_ in conferido["kits"]]
        else:
            plano, kits = _plano(db, body.get("sku"), body.get("kind")), None
    kit = plano["kind"] == "kit"
    out = {
        "sku": plano["sku"],
        "kind": plano["kind"],
        "pecas": plano["pecas"],
        "custo": _texto(plano["custo"]) if kit else None,
        "volta": plano["volta"],
    }
    if kits is not None:
        out["kits"] = kits
    return out


# ---- o comando


def _categoria_id(db, nome):
    from app.erp_local import categories

    if nome in (None, ""):
        return None
    identifier = categories.by_name(db, nome)
    if any(r["status"] != "active" for r in categories.hierarchy(db, identifier)):
        raise _recusa("categoria", f"A categoria {str(nome).strip()} está inativa.", 409)
    return identifier


def _por_na_categoria(erp, db, key, sku, identifier):
    from app.erp_local import categories

    if identifier is None:
        return
    versao = categories.document_snapshot(db, sku)["version"]
    categories.apply(
        erp,
        db,
        "category.assign",
        {"items": [{"sku": sku, "version": versao, "category_id": identifier}]},
        key,
    )


def _gravar(erp, db, key, plano, nome, valor, detalhes, identifier):
    """Uma linha em `products`, sem armazém; ou o excluído que volta com o cadastro novo."""
    sku, antigos = plano["sku"], []
    if plano["volta"]:
        for depot, info in armazem.do_produto(db, sku).items():
            antigos.append({"armazem": depot, "origem": info["origem"]})
        db.execute(f"DELETE FROM {armazem.TABELA} WHERE sku=?", (sku,))  # noqa: S608
        ficha = product_details.details(db, sku)
        if ficha["status"] == "deleted":
            # Como o Restaurar: sai de excluído antes de receber o cadastro novo.
            dados = {k: v for k, v in ficha.items() if k != "version"}
            product_details.store(erp, db, key, sku, ficha, {**dados, "status": "inactive"})
            ficha = product_details.details(db, sku)
        product_details.apply(
            erp,
            db,
            key,
            {
                "sku": sku,
                "version": ficha["version"],
                "data": {**detalhes, "name": nome, "cost_price": _texto(valor), "status": "active"},
            },
        )
    else:
        erp.apply(
            db,
            key,
            "product.create",
            {
                "sku": sku,
                "name": nome,
                "kind": plano["kind"],
                "cost_price": _texto(valor),
                **(
                    {
                        "components": [
                            {"sku": p["sku"], "quantity": str(p["quantidade"])}
                            for p in plano["pecas"]
                        ]
                    }
                    if plano["kind"] == "kit"
                    else {}
                ),
                # Com a Situação o produto já nasce com a ficha gravada (versão 1).
                "status": "active",
                **detalhes,
            },
        )
    _por_na_categoria(erp, db, key, sku, identifier)
    return antigos


def _kits(raw):
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or len(raw) > MAX_KITS:
        raise _recusa("kits", "Lista de kits inválida.")
    out = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"nome", "estrutura", "texto"}:
            raise _recusa("kits", "Lista de kits inválida.")
        pecas = [p.strip().lower() for p in str(item["estrutura"] or "").split("+") if p.strip()]
        if not pecas:
            continue  # composição sem estrutura não vira kit
        out.append(
            {
                "nome": str(item["nome"] or "").strip(),
                "resto": "+" + "+".join(pecas),
                "texto": str(item["texto"] or "").strip(),
            }
        )
    return out


def _conferir(db, p):
    """Tudo o que o comando recusa, antes de gravar: um problema, nada criado. Devolve o plano do
    produto, o nome, o Custo, os detalhes, as categorias e, de cada kit, ({nome, sku}, o que criar
    — as peças e o Custo somado — ou None para o que já existe e fica como está)."""
    if not isinstance(p, dict) or set(p) - CAMPOS or not {"sku", "kind", "name"} <= set(p):
        raise _recusa("campos", "Informe código, Formato e nome do produto.")
    plano = _plano(db, p["sku"], p["kind"])
    nome = text(p["name"], "nome", NOME_MAX)
    detalhes = p.get("details") or {}
    if not isinstance(detalhes, dict) or set(detalhes) - DETALHES:
        raise _recusa("campos", "Dados do produto não reconhecidos.")
    kits = _kits(p.get("kits"))
    simples = plano["kind"] == "simple"
    if kits and not simples:
        raise _recusa("kits", "Composto não ganha kits.")
    valor = plano["custo"]
    if simples:
        try:
            valor = number(p.get("cost_price"), unit=True, zero=True)
        except ERPError:
            valor = Decimal(0)
    if valor <= 0:
        raise _recusa("custo", CUSTO)
    identifier = _categoria_id(db, p.get("category"))
    do_kit = _categoria_id(db, p.get("categoria_kit")) if kits else None
    planos = []
    for kit in kits:
        codigo = plano["sku"] + kit["resto"]
        existente = sku_taken(db, codigo)
        if existente is not None and situacao(db, existente) != "deleted":
            planos.append(({"nome": kit["nome"], "sku": existente}, None, ""))
            continue
        pecas, soma = [], valor
        for parte in kit["resto"].split("+")[1:]:
            row = _peca(db, parte)
            soma += custo(db, row["sku"])
            pecas.append(row["sku"])
        if len(set(pecas)) != len(pecas) or plano["sku"] in pecas:
            raise _recusa("kits", f"O {kit['nome']} repete uma peça.")
        planos.append(
            ({"nome": kit["nome"], "sku": existente or codigo}, (pecas, soma), kit["texto"])
        )
    return {
        "plano": plano,
        "nome": nome,
        "custo": valor,
        "detalhes": detalhes,
        "categoria": identifier,
        "categoria_kit": do_kit,
        "kits": planos,
    }


def incluir(erp, db, key, p):
    """product.include: o produto e os kits dele, tudo ou nada."""
    c = _conferir(db, p)
    plano, nome = c["plano"], c["nome"]
    antigos = _gravar(erp, db, key, plano, nome, c["custo"], c["detalhes"], c["categoria"])
    feitos = []
    for feito, novo, texto_do_kit in c["kits"]:
        feitos.append(feito)
        if novo is None:
            continue
        pecas, soma = novo
        um = [{"sku": s, "nome": "", "quantidade": 1, "custo": ""} for s in (plano["sku"], *pecas)]
        _gravar(
            erp,
            db,
            key,
            {
                "sku": feito["sku"],
                "kind": "kit",
                "pecas": um,
                "volta": sku_taken(db, feito["sku"]) is not None,
            },
            f"{nome} {texto_do_kit}".strip()[:NOME_MAX],
            soma,
            {},
            c["categoria_kit"],
        )
    out = {
        "sku": plano["sku"],
        "sku_abrir": plano["sku"],
        "kits": feitos,
        "voltou": plano["volta"],
        "external_writes": False,
    }
    if antigos:
        out["armazens_antigos"] = antigos
    return out
