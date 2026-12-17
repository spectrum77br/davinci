"""O armazém fora do código do produto (Marco, 10/12/2026).

Até aqui o Estoque tinha um produto por armazém, com o armazém no fim de cada peça do código
(dg019.sp, kit dg019.sp+a001.sp) e todo o saldo no depósito "geral". A forma nova da base tem um
produto por número (dg019, kit dg019+a001 com as peças dg019 e a001) e o saldo de cada armazém num
depósito com o nome da tag (".sp"): o armazém é só onde o saldo está.

O que continua por armazém (o produto do Bling, que segue um por armazém, e se aquele armazém está
ativo) fica na tabela `produto_armazens`, uma linha por (produto, armazém). Ela só existe na forma
nova: é a migração (migrar_sem_armazem) que a cria, e é por ela que este módulo sabe a forma.

Quem recebe um código de fora (item de pedido, produto do Bling) pergunta aqui onde ele mora:
`local(db, código) → (sku, depósito)`. Vale nas duas formas da base, então cada motor pode passar
a usar isto antes da migração sem mudar o que faz hoje:
  forma de hoje:  dg019.sp → ("dg019.sp", "geral");   dg019 (sem produto) → None
  forma nova:     dg019.sp → ("dg019", ".sp");        dg019 → ("dg019", None)  (armazém a escolher)
                  z0218 (mala, sem armazém) → ("z0218", "geral")
O caminho de volta, para falar com o Bling e com a cópia de produtos do DaVinci, é `codigo_de`:
("dg019+a001", ".sp") → "dg019.sp+a001.sp". A tag só entra aí.
"""

import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar

from app.erp_local import tags_envio

GERAL = "geral"
TABELA = "produto_armazens"
SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {TABELA} ("
    " sku TEXT NOT NULL REFERENCES products(sku), depot TEXT NOT NULL REFERENCES deposits(id),"
    " status TEXT NOT NULL, origem TEXT, PRIMARY KEY (sku, depot))"
)
ATIVO = "active"


def armazens(db) -> tuple[str, ...]:
    """As tags de Cadastros › Tag de envio que são armazém (começam com ponto), a mais longa
    primeiro; () enquanto o robô não leu a lista."""
    return tags_envio.lidas(db)


def e_armazem(depot) -> bool:
    """O depósito é um armazém (".sp")? "geral" e "retornos" não são."""
    return str(depot or "").startswith(".")


def ler(codigo, tags) -> tuple[str, str]:
    """(número, armazém) que o código diz, peça a peça ("+" separa) e com as letras como vieram:
    dg019.sp+a001.sp → ("dg019+a001", ".sp"). O armazém só vale quando TODAS as peças terminam na
    mesma tag da lista e sobra numeração em cada uma; senão ("código como veio", ""): sem armazém
    (dg019), com armazéns diferentes ou só em parte das peças, ou com um fim fora da lista (.us)."""
    codigo = str(codigo or "").strip()
    pecas, achadas = [], set()
    for peca in codigo.split("+"):
        s = peca.strip()
        baixa = s.lower()
        tag = next((t for t in tags if t and len(baixa) > len(t) and baixa.endswith(t)), "")
        achadas.add(tag)
        pecas.append(s[: len(s) - len(tag)] if tag else s)
    if len(achadas) != 1 or "" in achadas:
        return codigo, ""
    return "+".join(pecas), achadas.pop()


def codigo_de(sku, depot) -> str:
    """O código do produto naquele armazém, como o Bling o tem: cada peça + a tag
    (("dg019+a001", ".sp") → "dg019.sp+a001.sp"). Fora de armazém ("geral"), o próprio código."""
    sku = str(sku or "")
    if not e_armazem(depot):
        return sku
    return "+".join(p.strip() + depot for p in sku.split("+"))


def chave(sku, depot) -> str:
    """A peça como os livros a guardam (reserva, baixa): o produto e onde ele está. No "geral" é
    o próprio código, como sempre foi; num armazém, "número@armazém" (dg019@.sp). O "@" não entra
    em código de produto."""
    return str(sku) if not depot or depot == GERAL else f"{sku}@{depot}"


def de_chave(chave) -> tuple[str, str]:
    """(sku, depósito) de uma peça dos livros."""
    sku, arroba, depot = str(chave or "").partition("@")
    return (sku, depot) if arroba else (sku, GERAL)


def onde(db, peca) -> tuple[str, str]:
    """(sku, depósito) de uma peça dos livros ou de um comando. Na base nova entende também a
    peça escrita antes da migração, com o armazém no código (dg019.sp → ("dg019", ".sp"))."""
    sku, depot = de_chave(peca)
    if depot != GERAL or not nova(db):
        return sku, depot
    if db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone():
        return sku, GERAL
    achado = local(db, sku)
    return achado if achado and achado[1] else (sku, GERAL)


def origem(db, sku, depot) -> dict | None:
    """A origem (o produto do Bling e os estados de conferência) do produto naquele depósito:
    num armazém, a do armazém; fora, a do produto. None = cadastro próprio, sem origem."""
    if e_armazem(depot):
        info = do_produto(db, sku).get(depot)
        if info is not None:
            return info["origem"]
    row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    return json.loads(row[0]) if row else None


def parecido(db, codigo) -> str | None:
    """Na base nova, o código com armazém que só difere nas maiúsculas do número
    (DG019.sp → dg019.sp), como o Bling o tem; None se não há."""
    from app.erp_local.core import sku_taken

    if not nova(db):
        return None
    numero, tag = ler(codigo, armazens(db))
    achado = sku_taken(db, numero) if tag else None
    return codigo_de(achado, tag) if achado and tag in do_produto(db, achado) else None


def _na_face(valor, depot):
    """O mesmo JSON com cada produto ("sku", "cause_sku") no código que o Bling tem naquele
    armazém. A peça presa a outro armazém ("depot") sai no dela, e o "depot" não aparece."""
    if isinstance(valor, list):
        return [_na_face(v, depot) for v in valor]
    if isinstance(valor, dict):
        out = {k: _na_face(v, depot) for k, v in valor.items() if k != "depot"}
        if isinstance(valor.get("sku"), str):
            out["sku"] = codigo_de(valor["sku"], valor.get("depot") or depot)
        if isinstance(valor.get("cause_sku"), str):
            out["cause_sku"] = codigo_de(valor["cause_sku"], depot)
        return out
    return valor


def face(product, depot, info, saldo, price_table) -> dict:
    """O produto como as telas e a API compatível o leem naquele armazém: o mesmo retrato de
    antes da migração (código com a tag, peças com a tag, a origem e a situação daquele armazém e
    o saldo dele no lugar do "geral"). A tag só entra aqui, na conversa com quem está de fora.
    `product`: o produto pronto do snapshot; `saldo`: a linha de saldo do depósito do armazém."""
    out = dict(product)
    out["sku"] = codigo_de(product["sku"], depot)
    out["components"] = _na_face(product["components"], depot)
    out["structure"] = _na_face(product["structure"], depot)
    out["origin"] = info["origem"]
    out["details"] = {**product["details"], "status": info["status"]}
    out["price_table"] = price_table
    out["balances"] = saldos_na_face(product["balances"], saldo)
    return out


def saldos_na_face(balances, saldo) -> list:
    """Os saldos do produto como as telas os leem num armazém: o saldo do armazém entra no lugar
    do "geral", na mesma posição da lista."""
    return [
        {**saldo, "depot": GERAL, "in_total": b["in_total"], "sellable": b["sellable"]}
        if b["depot"] == GERAL
        else b
        for b in balances
    ]


def sem_face(product) -> dict:
    """O produto sem armazém (mala, eletro) na base nova, como as telas o leem: só a peça presa
    a um armazém aparece com a tag (bp001+a019+a020 usa a019.pi), como antes da migração."""
    out = dict(product)
    out["components"] = _na_face(product["components"], GERAL)
    out["structure"] = _na_face(product["structure"], GERAL)
    return out


# ---- As vistas de registro (r_*): a mesma tabela, com um produto por armazém e a tag no código,
# para quem lista os produtos como o Bling e as telas os conhecem. Antes da migração são a própria
# tabela; depois, o código sai de (número, armazém) na hora de ler. Só para LER listas: quem grava
# e quem lê um produto só usa a tabela, com armazem.numero().
_CODIGO = "replace(a.sku,'+',a.depot||'+')||a.depot"
# O código sem tag também aparece quando mora no geral (M-1023, 17/12/2026): a mala, o eletro e o
# código z (produto_novo.fica_no_geral) continuam no z2845 depois de abrir o z2845.sp.
_NO_GERAL = (
    "(EXISTS (SELECT 1 FROM own_product_categories pc JOIN own_categories oc"
    " ON oc.id=pc.category_id WHERE pc.sku={t}.sku"
    " AND (trim(oc.name) LIKE 'mala%' OR trim(oc.name) LIKE 'eletro%'))"
    " OR (lower(substr({t}.sku,1,1))='z' AND length({t}.sku)>=5"
    " AND substr({t}.sku,2) NOT GLOB '*[^0-9]*'))"
)
_SEM = "(NOT EXISTS (SELECT 1 FROM produto_armazens a WHERE a.sku={t}.sku) OR {no_geral})".replace(
    "{no_geral}", _NO_GERAL
)


def _pecas_sql(depot):
    """As peças (JSON) com a tag: a do armazém da peça ("depot") ou a de quem a usa."""
    tag = f"coalesce(json_extract(e.value,'$.depot'),{depot})"
    return (
        "(SELECT json_group_array(json(json_set(json_remove(e.value,'$.depot'),'$.sku',"  # noqa: S608
        f"replace(json_extract(e.value,'$.sku'),'+',{tag}||'+')||{tag})) ORDER BY e.key) "
        "FROM json_each(coalesce(p.components,'[]')) e)"
    )


VISTAS = {
    "r_products": (
        "products",
        f"SELECT {_CODIGO} AS sku, p.name AS name, p.kind AS kind, "  # noqa: S608
        f"{_pecas_sql('a.depot')} AS components "
        "FROM produto_armazens a JOIN products p ON p.sku=a.sku "
        "UNION ALL SELECT p.sku, p.name, p.kind, "
        "CASE WHEN instr(coalesce(p.components,''),'\"depot\"')>0 "
        f"THEN {_pecas_sql(chr(39) * 2)} ELSE p.components END "
        f"FROM products p WHERE {_SEM.format(t='p')}",
    ),
    "r_product_details": (
        "product_details",
        f"SELECT {_CODIGO} AS sku, coalesce(d.version,0) AS version, "  # noqa: S608
        "json_set(coalesce(d.data,'{}'),'$.status',a.status) AS data, d.updated_at AS updated_at "
        "FROM produto_armazens a LEFT JOIN product_details d ON d.sku=a.sku "
        "UNION ALL SELECT d.sku, d.version, d.data, d.updated_at "
        f"FROM product_details d WHERE {_SEM.format(t='d')}",
    ),
    "r_own_product_categories": (
        "own_product_categories",
        f"SELECT {_CODIGO} AS sku, c.category_id AS category_id, c.version AS version, "  # noqa: S608
        "c.updated_at AS updated_at "
        "FROM produto_armazens a JOIN own_product_categories c ON c.sku=a.sku "
        "UNION ALL SELECT c.sku, c.category_id, c.version, c.updated_at "
        f"FROM own_product_categories c WHERE {_SEM.format(t='c')}",
    ),
    "r_catalog_origin": (
        "catalog_origin",
        f"SELECT {_CODIGO} AS sku, a.origem AS data FROM produto_armazens a "  # noqa: S608
        "WHERE a.origem IS NOT NULL "
        f"UNION ALL SELECT o.sku, o.data FROM catalog_origin o WHERE {_SEM.format(t='o')}",
    ),
    "r_balances": (
        "balances",
        f"SELECT {_CODIGO} AS sku, 'geral' AS depot, b.physical AS physical, "  # noqa: S608
        "b.reserved AS reserved "
        "FROM produto_armazens a JOIN balances b ON b.sku=a.sku AND b.depot=a.depot "
        "UNION ALL SELECT b.sku, b.depot, b.physical, b.reserved FROM balances b "
        "WHERE substr(b.depot,1,1)<>'.'",
    ),
    "r_movements": (
        "movements",
        "SELECT m.id AS id, m.operation_key AS operation_key, "
        "CASE WHEN substr(m.depot,1,1)='.' THEN replace(m.sku,'+',m.depot||'+')||m.depot "
        "ELSE m.sku END AS sku, "
        "CASE WHEN substr(m.depot,1,1)='.' THEN 'geral' ELSE m.depot END AS depot, "
        "m.physical_delta AS physical_delta, m.reserved_delta AS reserved_delta, "
        "m.reason AS reason, m.unit_cost AS unit_cost, m.created_at AS created_at "
        "FROM movements m",
    ),
}


def preparar(db) -> None:
    """Cria (ou refaz, se o desenho mudou) as vistas de registro da forma em que a base está.
    Chamada ao abrir a base e pela migração; sem nada a fazer, só lê."""
    registros = nova(db)
    if registros:
        # Achar um produto pelo código com a tag (WHERE sku=? nas vistas) sem varrer a tabela.
        db.execute(
            f"CREATE INDEX IF NOT EXISTS produto_armazens_codigo ON {TABELA} "
            "(replace(sku,'+',depot||'+')||depot)"
        )
    tem = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('table','view')"))
    for vista, (tabela, sql) in VISTAS.items():
        if tabela not in tem:
            continue
        quero = f"CREATE VIEW {vista} AS " + (sql if registros else f"SELECT * FROM {tabela}")  # noqa: S608
        if tem.get(vista) != quero:
            db.execute(f"DROP VIEW IF EXISTS {vista}")
            db.execute(quero)


# ---- O armazém em foco num comando de produto. A tela manda dg019.sp; o cadastro é do produto
# dg019 (um só), mas a Situação, o saldo e a origem que o comando olha são os daquele armazém.
# LocalERP.product() marca o foco ao resolver o código; vale até o fim do comando.
FOCO: ContextVar[dict | None] = ContextVar("armazem_em_foco", default=None)
SITUACOES = ("active", "inactive", "deleted")


@contextmanager
def comando():
    token = FOCO.set({})
    try:
        yield
    finally:
        FOCO.reset(token)


def focar(sku, depot) -> None:
    em_foco = FOCO.get()
    if em_foco is not None:
        em_foco.setdefault(sku, set()).add(depot)


def foco(sku) -> tuple[str, ...]:
    """Os armazéns do produto que o comando em curso endereçou (A–Z); () fora de comando."""
    em_foco = FOCO.get()
    return tuple(sorted(em_foco.get(sku, ()))) if em_foco else ()


def codigos_em_foco(sku) -> list[str]:
    return [codigo_de(sku, depot) for depot in foco(sku)] or [sku]


def fica_no_geral(db, sku) -> bool:
    """Mala, eletro e o código z: o código sem tag mora no "geral" (produto_novo.fica_no_geral)."""
    from app.erp_local.produto_novo import fica_no_geral as no_geral

    return no_geral(db, sku)


def situacao(db, sku) -> str | None:
    """A Situação do produto que tem armazéns: a dos armazéns em foco ou, sem foco, a de todos —
    ativo se algum está ativo, senão inativo, senão excluído. None = o produto não tem armazém
    (vale a da ficha) e, sem foco, o que mora no geral (M-1023: o z2845 é o geral, com a Situação
    da ficha; a do z2845.sp é a do armazém)."""
    do = do_produto(db, sku)
    if not do:
        return None
    focados = [do[d]["status"] for d in foco(sku) if d in do]
    if not focados and fica_no_geral(db, sku):
        return None
    vistas = focados or [v["status"] for v in do.values()]
    return next((s for s in SITUACOES if s in vistas), vistas[0])


def exigir_foco(db, sku) -> None:
    """A Situação de um produto com armazéns só muda dizendo de qual armazém (dg019.sp). O que
    mora no geral (M-1023) muda a do código sem tag, a da ficha, sem dizer."""
    from app.erp_local.core import ERPError

    if not foco(sku) and do_produto(db, sku) and not fica_no_geral(db, sku):
        raise ERPError(
            "produto_armazem", f"Diga de qual armazém: {sku} tem a Situação por armazém.", 409
        )


def situacao_em(db, sku, depot) -> str | None:
    info = do_produto(db, sku).get(depot)
    return info["status"] if info else None


def gravar_situacao(db, sku, status) -> None:
    """A Situação que o comando gravou vale para os armazéns em foco."""
    for depot in foco(sku):
        db.execute(
            f"UPDATE {TABELA} SET status=? WHERE sku=? AND depot=?",  # noqa: S608
            (status, sku, depot),
        )


# O que ainda não foi refeito para a base sem o armazém no código recusa com esta frase.
NAO_ADAPTADO = "Esta ação ainda não vale para produto com armazém: peça ao administrador."


def abrir(db, sku, depot) -> None:
    """O produto passa a existir naquele armazém: ativo, saldo zero, sem produto no Bling. É o
    "Copiar produto para outra tag" da base sem o armazém no código."""
    if not db.execute("SELECT 1 FROM deposits WHERE id=?", (depot,)).fetchone():
        db.execute("INSERT INTO deposits VALUES (?,?)", (depot, "Armazém " + depot))
    db.execute(f"INSERT INTO {TABELA} VALUES (?,?,?,NULL)", (sku, depot, ATIVO))  # noqa: S608


def abrir_em(db, sku, depot, pedido) -> dict:
    """product.create de um código com a tag de um produto que já existe (dg019.dv, e dg019 já
    está em .sp): o produto é o mesmo, só passa a existir naquele armazém. O cadastro mandado não
    é gravado (é o do produto). O kit só entra onde as peças dele já estão."""
    from app.erp_local.core import ERPError, duplicate_sku

    if depot in do_produto(db, sku):
        raise duplicate_sku(pedido.get("sku"), codigo_de(sku, depot))
    kind, components = db.execute(
        "SELECT kind,components FROM products WHERE sku=?", (sku,)
    ).fetchone()
    if pedido.get("kind", "simple") != kind:
        raise ERPError("invalid_kind", f"{sku} já existe com outro formato.", 409)
    for peca in json.loads(components or "[]") if kind == "kit" else []:
        if not peca.get("depot") and depot not in do_produto(db, peca["sku"]):
            falta = codigo_de(peca["sku"], depot)
            raise ERPError("product_part", f"A peça {falta} não existe: crie a peça primeiro.", 409)
    abrir(db, sku, depot)
    return {"sku": str(pedido.get("sku") or "").strip()}


def para_fora(sku, depot) -> tuple[str, str]:
    """(código, depósito) como as telas conhecem: o saldo de um armazém é o do código com a tag,
    no "geral"."""
    return (codigo_de(sku, depot), GERAL) if e_armazem(depot) else (sku, depot)


def numero(db, codigo) -> tuple[str, str | None]:
    """(sku, armazém) para ler o cadastro de um código que pode ter vindo de fora com a tag: na
    base nova, dg019.sp → ("dg019", ".sp"). O código que é um produto da base, e qualquer um
    antes da migração, volta como veio, sem armazém."""
    if not nova(db) or db.execute("SELECT 1 FROM products WHERE sku=?", (codigo,)).fetchone():
        return codigo, None
    achado = local(db, codigo)
    return achado if achado and e_armazem(achado[1]) else (codigo, None)


def nova(db) -> bool:
    """A base já está na forma nova (um produto por número)? Só a migração cria a tabela."""
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABELA,)
        ).fetchone()
    )


def do_produto(db, sku) -> dict[str, dict]:
    """{armazém: {"status", "origem"}} do produto na forma nova, A–Z; {} na forma de hoje, no
    produto sem armazém (mala, eletro) e no código que não existe."""
    try:
        rows = db.execute(
            f"SELECT depot,status,origem FROM {TABELA} WHERE sku=? ORDER BY depot",  # noqa: S608
            (sku,),
        ).fetchall()
    except sqlite3.OperationalError:  # forma de hoje: a tabela não existe
        return {}
    return {r[0]: {"status": r[1], "origem": json.loads(r[2]) if r[2] else None} for r in rows}


def local(db, codigo) -> tuple[str, str | None] | None:
    """Onde mora o produto que o código de fora diz: (sku, depósito), ou None quando o Estoque
    não o tem. Depósito None = o produto tem armazéns e o código não disse qual (a escolher)."""
    codigo = str(codigo or "").strip()
    if not codigo:
        return None
    exato = db.execute("SELECT sku FROM products WHERE sku=?", (codigo,)).fetchone()
    if not nova(db):
        return (exato[0], GERAL) if exato else None
    if exato:
        # M-1023: o código exato de quem mora no geral (mala, eletro, z) é o geral mesmo com
        # armazéns (z2845 → geral; z2845.sp → .sp). Entre o geral e os armazéns, no pedido, quem
        # escolhe é a reserva (M-1025).
        if not do_produto(db, exato[0]) or fica_no_geral(db, exato[0]):
            return exato[0], GERAL
        return exato[0], None
    numero, tag = ler(codigo, armazens(db))
    if not tag:
        return None
    row = db.execute(
        f"SELECT sku FROM {TABELA} WHERE sku=? AND depot=?",  # noqa: S608
        (numero, tag),
    ).fetchone()
    return (row[0], tag) if row else None
