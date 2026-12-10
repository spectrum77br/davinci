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
    # O saldo do armazém entra no lugar do "geral", na mesma posição da lista.
    out["balances"] = [
        {**saldo, "depot": GERAL, "in_total": b["in_total"], "sellable": b["sellable"]}
        if b["depot"] == GERAL
        else b
        for b in product["balances"]
    ]
    return out


def sem_face(product) -> dict:
    """O produto sem armazém (mala, eletro) na base nova, como as telas o leem: só a peça presa
    a um armazém aparece com a tag (bp001+a019+a020 usa a019.pi), como antes da migração."""
    out = dict(product)
    out["components"] = _na_face(product["components"], GERAL)
    out["structure"] = _na_face(product["structure"], GERAL)
    return out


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
        return exato[0], (None if do_produto(db, exato[0]) else GERAL)
    numero, tag = ler(codigo, armazens(db))
    if not tag:
        return None
    row = db.execute(
        f"SELECT sku FROM {TABELA} WHERE sku=? AND depot=?",  # noqa: S608
        (numero, tag),
    ).fetchone()
    return (row[0], tag) if row else None
