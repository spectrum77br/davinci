"""Tira o armazém do código do produto na base do Estoque (Marco, 10/12/2026).

Antes: um produto por armazém, com o armazém no fim de cada peça do código (dg019.sp, kit
dg019.sp+a001.sp) e todo o saldo no depósito "geral". Depois (armazem.py): um produto por número
(dg019, kit dg019+a001 com as peças dg019 e a001), um depósito por armazém (".sp") e o saldo, o
razão e o custo de cada armazém nesse depósito. O que é de cada armazém (o produto do Bling, que
continua um por armazém, e se aquele armazém está ativo) vai para `produto_armazens`.

O que cada tabela vira:
- products, e o cadastro de uma linha por produto (ficha, custo, fiscal, categoria, estrutura,
  fornecedores, imagens, origem): fica a linha do registro PRINCIPAL do número (o ativo; entre
  ativos, o de maior Físico; empate, a tag em ordem alfabética), agora no número. Se o principal
  não tem a linha de uma tabela (ou tem a lista de fornecedores vazia) e outro registro tem, fica
  a do próximo na mesma ordem. As linhas dos outros registros, e o histórico deles, vão inteiras
  para a cópia `sem_armazem_copia`, no mesmo banco, e saem. Nada é somado nem misturado.
- balances, movements, inventory_values, inventory_cost_entries, stock_routes: (código, "geral")
  vira (número, armazém). Nenhuma linha some: é a mesma linha, com outro endereço.
- catálogo de campos próprios: a união dos registros. Trilhas com número próprio (categoria,
  custo, mudanças de saldo): todas as linhas, no número.
- composição dos kits: cada peça sem o armazém. O kit sem armazém que usa peça de um armazém
  (bp001+a019+a020 usa a019.pi) guarda o armazém da peça em "depot".
- livro da reserva e da baixa: a peça vira "número@armazém" (dg019@.sp); o código do item do
  pedido fica como o pedido trouxe.
- ficam como estão, com o código que o Bling usa: o espelho do Bling (bling_mirror_*), os números
  que o DaVinci conhece (compat_ids), as cópias de outras limpezas (*_copia_m*), os pedidos, notas
  e o histórico de comandos (o que foi vendido fica com o código da venda).

SIMULA POR PADRÃO: abre o banco só para leitura e imprime o plano. `--ensaiar ARQUIVO` copia o
banco para ARQUIVO, migra a CÓPIA e confere (o banco de verdade não é tocado). `--gravar` migra o
banco de verdade numa transação só e confere; qualquer diferença desfaz tudo. Só com o Estoque
parado (erp e erp_worker), depois de publicados os motores que entendem a forma nova, e com a
cópia do arquivo feita antes.
"""

# ruff: noqa: T201, S608

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from app.erp_local import armazem

COPIA = "sem_armazem_copia"
COPIA_SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} ("
    " tabela TEXT NOT NULL, sku TEXT NOT NULL, linha TEXT NOT NULL, copied_at TEXT NOT NULL)"
)
GERAL = armazem.GERAL
# (código, depósito) → (número, armazém): a linha é a mesma, muda o endereço.
POR_DEPOSITO = (
    "balances",
    "movements",
    "inventory_values",
    "inventory_cost_entries",
    "stock_routes",
)
# Uma linha por produto: fica a do registro principal.
CADASTRO = (
    "product_details",
    "product_pricing",
    "product_tax",
    "own_product_categories",
    "product_structures",
    "product_suppliers",
    "product_images",
    "product_title_metadata",
    "catalog_origin",
)
# (produto, versão): fica o histórico do mesmo registro de que ficou a linha do cadastro.
HISTORICO_DE = {
    "product_details_history": "product_details",
    "product_structure_history": "product_structures",
    "product_tax_history": "product_tax",
    "product_supplier_history": "product_suppliers",
    "product_image_history": "product_images",
}
HISTORICO = tuple(HISTORICO_DE)
# Linha que existe mas não diz nada (a lista vazia): vale a de outro registro que diga.
LISTA_VAZIA = ("product_suppliers", "product_images")
# Número próprio em cada linha: todas as linhas passam para o número.
LIVRES = ("own_product_category_history", "cost_changes", "stock_changes", "product_price_history")
UNIAO = ("catalog_own_fields",)
# Guardam o código como o Bling o tem (ou são cópias de outras limpezas): não mudam.
COMO_O_BLING = ("bling_mirror_stock", "bling_mirror_reads", "compat_ids")
# Sem uso hoje (vazias em 10/12/2026): com linha de produto com armazém, a migração para e avisa.
VAZIAS = ("inbound_links", "inventory_lines", "inventory_reads", "logistics_scans")
LIVROS = ("reserva_pedidos", "reserva_pedidos_pecas", "baixa_pedidos")
JSON_DE_PECAS = {"product_structures": "data", "product_structure_history": "data"}


class MigracaoError(RuntimeError):
    pass


def _copia_de_outra(nome) -> bool:
    return "_copia_m" in nome or "_backup_m" in nome or nome == COPIA


def _tabelas(db) -> dict[str, list[str]]:
    nomes = [
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {n: [c[1] for c in db.execute(f'PRAGMA table_info("{n}")')] for n in nomes}


def _status(db, sku) -> str:
    row = db.execute("SELECT data FROM product_details WHERE sku=?", (sku,)).fetchone()
    if row and row[0]:
        return json.loads(row[0]).get("status") or armazem.ATIVO
    row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    if row and row[0] and not json.loads(row[0]).get("sellable", True):
        return "inactive"
    return armazem.ATIVO


def plano(db) -> dict:
    """O que a migração faria, só lendo. `recusas` não vazio = não migra."""
    if armazem.nova(db):
        raise MigracaoError("A base já está na forma nova (produto_armazens existe).")
    tags = armazem.armazens(db)
    if not tags:
        raise MigracaoError("Sem a lista de Cadastros › Tag de envio guardada no Estoque.")
    tabelas = _tabelas(db)
    produtos = {r[0]: {"kind": r[1]} for r in db.execute("SELECT sku,kind FROM products")}
    fisico = defaultdict(Decimal)
    for sku, depot, physical in db.execute("SELECT sku,depot,physical FROM balances"):
        if depot == GERAL:
            fisico[sku] += Decimal(physical)
    lidos = {sku: armazem.ler(sku, tags) for sku in produtos}
    grupos: dict[str, dict[str, str]] = defaultdict(dict)
    recusas = []
    for sku, (numero, tag) in sorted(lidos.items()):
        if not tag:
            continue
        if tag in grupos[numero]:
            recusas.append(f"dois códigos no mesmo número e armazém: {grupos[numero][tag]}, {sku}")
        grupos[numero][tag] = sku
    sem_tag = {sku for sku, (_n, tag) in lidos.items() if not tag}
    baixas = Counter(n.lower() for n in list(grupos) + sorted(sem_tag))
    for chave, vezes in sorted(baixas.items()):
        if vezes > 1:
            recusas.append(f"o número {chave} ficaria repetido (outro código só muda as letras)")
    for numero in grupos:
        if numero in sem_tag:
            recusas.append(f"o número {numero} já existe como produto sem armazém")
    status = {sku: _status(db, sku) for sku, (_n, tag) in lidos.items() if tag}
    principal, novo_de, ordem_de = {}, {}, {}
    for numero, por_tag in grupos.items():
        ordem = sorted(
            por_tag,
            key=lambda t, p=por_tag: (status[p[t]] != armazem.ATIVO, -fisico[p[t]], t),
        )
        principal[numero] = por_tag[ordem[0]]
        ordem_de[numero] = [por_tag[t] for t in ordem]
        for tag, sku in por_tag.items():
            novo_de[sku] = (numero, tag)
        tipos = {produtos[sku]["kind"] for sku in por_tag.values()}
        if len(tipos) > 1:
            recusas.append(f"o número {numero} é kit num armazém e simples em outro")
    # Saldo de produto com armazém fora do "geral" não tem para onde ir.
    for nome in POR_DEPOSITO:
        if nome not in tabelas:
            continue
        for sku, depot in db.execute(f"SELECT DISTINCT sku,depot FROM {nome}"):
            if sku in novo_de and depot != GERAL:
                recusas.append(f"{nome}: {sku} tem linha no depósito {depot}")
    for nome in VAZIAS:
        if nome in tabelas and "sku" in tabelas[nome]:
            for (sku,) in db.execute(f"SELECT DISTINCT sku FROM {nome}"):
                if sku in novo_de:
                    recusas.append(f"{nome}: tem linha de {sku} (tabela não prevista)")
    conhecidas = {
        "products",
        *POR_DEPOSITO,
        *CADASTRO,
        *HISTORICO,
        *LIVRES,
        *UNIAO,
        *COMO_O_BLING,
        *VAZIAS,
        *LIVROS,
    }
    for nome, colunas in sorted(tabelas.items()):
        if "sku" in colunas and nome not in conhecidas and not _copia_de_outra(nome):
            usados = [s for (s,) in db.execute(f"SELECT DISTINCT sku FROM {nome}") if s in novo_de]
            if usados:
                recusas.append(f"{nome}: tabela com produto com armazém que a migração não conhece")
    # Peças dos kits: no kit com armazém, todas no armazém dele.
    for sku, pecas in _receitas(db).items():
        dono = novo_de.get(sku)
        for peca in pecas:
            destino = novo_de.get(peca)
            if dono and (not destino or destino[1] != dono[1]):
                recusas.append(f"o kit {sku} usa a peça {peca}, de outro armazém ou sem armazém")
    for depot in tags:
        if db.execute("SELECT 1 FROM deposits WHERE id=?", (depot,)).fetchone():
            recusas.append(f"já existe um depósito com o nome {depot}")
    return {
        "tags": tags,
        "tabelas": tabelas,
        "produtos": len(produtos),
        "novo_de": novo_de,
        "principal": principal,
        "ordem": ordem_de,
        "grupos": {n: dict(g) for n, g in grupos.items()},
        "status": status,
        "sem_tag": len(sem_tag),
        "recusas": recusas,
    }


def _receitas(db) -> dict[str, list[str]]:
    out = {}
    for sku, kind, components in db.execute("SELECT sku,kind,components FROM products"):
        if kind == "kit":
            out[sku] = [c["sku"] for c in json.loads(components or "[]")]
    try:
        linhas = db.execute("SELECT sku,data FROM product_structures").fetchall()
    except sqlite3.OperationalError:
        linhas = []
    for sku, data in linhas:
        out[sku] = [c["sku"] for c in json.loads(data).get("components") or []]
    return out


def retrato(db, p=None) -> dict:
    """O que tem de ficar igual, lido antes (pelo código de hoje) e depois (pelo número e
    armazém): saldo, razão e custo de cada (número, armazém), o livro da reserva e as contagens."""
    nova = armazem.nova(db)

    def onde(sku, depot):
        if not nova and depot == GERAL and sku in p["novo_de"]:
            return p["novo_de"][sku]
        return sku, depot

    saldos, razao = {}, defaultdict(lambda: [0, Decimal(0), Decimal(0)])
    for sku, depot, physical, reserved in db.execute("SELECT * FROM balances"):
        saldos[onde(sku, depot)] = (str(Decimal(physical)), str(Decimal(reserved)))
    for sku, depot, fis, res in db.execute(
        "SELECT sku,depot,physical_delta,reserved_delta FROM movements"
    ):
        linha = razao[onde(sku, depot)]
        linha[0] += 1
        linha[1] += Decimal(fis)
        linha[2] += Decimal(res)
    livro = defaultdict(Decimal)
    if "reserva_pedidos_pecas" in _tabelas(db):
        for chave, estado, quantidade in db.execute(
            "SELECT p.sku,r.estado,p.quantidade FROM reserva_pedidos_pecas p"
            " JOIN reserva_pedidos r ON r.bling_id=p.bling_id"
        ):
            sku, depot = armazem.de_chave(chave) if nova else onde(chave, GERAL)
            livro[(sku, depot, estado)] += Decimal(quantidade)
    return {
        # Chave solta que já havia antes não é da migração: só conta a que aparecer depois.
        "soltas": {tuple(r) for r in db.execute("PRAGMA foreign_key_check")},
        "saldos": saldos,
        "razao": {k: (v[0], str(v[1]), str(v[2])) for k, v in razao.items()},
        "livro": {k: str(v) for k, v in livro.items()},
        "fisico": str(sum((Decimal(v[0]) for v in saldos.values()), Decimal(0))),
        "reservado": str(sum((Decimal(v[1]) for v in saldos.values()), Decimal(0))),
    }


def _json_novo(valor, novo_de, dono_depot):
    """O mesmo JSON com cada produto com armazém ("sku", "cause_sku") trocado pelo número. A peça
    de um armazém que não é o do dono guarda o armazém em "depot"."""
    if isinstance(valor, list):
        return [_json_novo(v, novo_de, dono_depot) for v in valor]
    if isinstance(valor, dict):
        out = {k: _json_novo(v, novo_de, dono_depot) for k, v in valor.items()}
        if isinstance(valor.get("cause_sku"), str) and valor["cause_sku"] in novo_de:
            out["cause_sku"] = novo_de[valor["cause_sku"]][0]
        if isinstance(valor.get("sku"), str) and valor["sku"] in novo_de:
            numero, tag = novo_de[valor["sku"]]
            out["sku"] = numero
            if tag != dono_depot:
                out["depot"] = tag
        return out
    return valor


def _chave_nova(sku, novo_de) -> str:
    return armazem.chave(*novo_de[sku]) if sku in novo_de else sku


def aplicar(db, p, agora=None) -> dict:
    """A migração, dentro da transação de quem chamou. Devolve as contagens."""
    if p["recusas"]:
        raise MigracaoError("Há o que resolver antes: " + "; ".join(p["recusas"][:5]))
    agora = agora or datetime.now(UTC).isoformat()
    novo_de, principal, tabelas = p["novo_de"], p["principal"], p["tabelas"]
    principais = set(principal.values())
    outros = sorted(sku for sku in novo_de if sku not in principais)
    feito = Counter()

    def com_linha(nome):
        if nome not in LISTA_VAZIA:
            return {r[0] for r in db.execute(f"SELECT sku FROM {nome}")}
        return {
            r[0]
            for r in db.execute(f"SELECT sku,data FROM {nome}")
            if json.loads(r[1] or "[]") not in ([], {}, None)
        }

    # De que registro fica a linha de cada tabela do cadastro: o primeiro, na ordem do número,
    # que tem a linha (com conteúdo); sem nenhum, o principal (nada a levar).
    dono = {}
    for nome in CADASTRO:
        if nome in tabelas:
            tem = com_linha(nome)
            dono[nome] = {
                numero: next((sku for sku in ordem if sku in tem), ordem[0])
                for numero, ordem in p["ordem"].items()
            }
            feito[nome + ": de outro registro"] = sum(
                1 for numero, sku in dono[nome].items() if sku != principal[numero]
            )
    for nome, cadastro in HISTORICO_DE.items():
        if nome in tabelas and cadastro in dono:
            dono[nome] = dono[cadastro]
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute(COPIA_SCHEMA)
    db.execute(armazem.SCHEMA)
    for tag in p["tags"]:
        db.execute("INSERT INTO deposits VALUES (?,?)", (tag, "Armazém " + tag))
    origem = dict(db.execute("SELECT sku,data FROM catalog_origin"))

    def guardar(nome, sku):
        cur = db.execute(f"SELECT * FROM {nome} WHERE sku=?", (sku,))
        colunas = [c[0] for c in cur.description]
        for linha in cur.fetchall():
            db.execute(
                f"INSERT INTO {COPIA} VALUES (?,?,?,?)",
                (nome, sku, json.dumps(dict(zip(colunas, linha, strict=True))), agora),
            )
            feito["cópia: " + nome] += 1

    # 1. O que é de cada armazém, antes de as linhas saírem.
    armazens_do = []
    for sku, (numero, tag) in sorted(novo_de.items()):
        armazens_do.append((numero, tag, p["status"][sku], origem.get(sku)))
    # 2. Cadastro e histórico: fica o do registro escolhido; o dos outros vai para a cópia e sai.
    for sku in outros:
        guardar("products", sku)
    for nome in (*CADASTRO, *HISTORICO):
        if nome not in dono:
            continue
        fica = set(dono[nome].values())
        for sku in sorted(novo_de):
            if sku not in fica:
                guardar(nome, sku)
                feito[nome + ": saem"] += db.execute(
                    f"DELETE FROM {nome} WHERE sku=?", (sku,)
                ).rowcount
        # As peças (estrutura do kit) perdem o armazém enquanto a linha ainda diz de que armazém é.
        coluna = JSON_DE_PECAS.get(nome)
        for rowid, sku, data in (
            db.execute(f"SELECT rowid,sku,{coluna} FROM {nome}").fetchall() if coluna else []
        ):
            novo = _json_novo(json.loads(data), novo_de, novo_de.get(sku, (None, GERAL))[1])
            if novo != json.loads(data):
                texto = json.dumps(novo, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
                db.execute(f"UPDATE {nome} SET {coluna}=? WHERE rowid=?", (texto, rowid))
                feito[nome + ": peças no número"] += 1
        for numero, sku in dono[nome].items():
            feito[nome + ": no número"] += db.execute(
                f"UPDATE {nome} SET sku=? WHERE sku=?", (numero, sku)
            ).rowcount
    # 3. A união dos campos próprios e as trilhas com número próprio.
    for nome in UNIAO:
        if nome in tabelas:
            for sku, (numero, _tag) in novo_de.items():
                db.execute(f"UPDATE OR IGNORE {nome} SET sku=? WHERE sku=?", (numero, sku))
                db.execute(f"DELETE FROM {nome} WHERE sku=?", (sku,))
    for nome in LIVRES:
        if nome in tabelas:
            for sku, (numero, _tag) in novo_de.items():
                feito[nome] += db.execute(
                    f"UPDATE {nome} SET sku=? WHERE sku=?", (numero, sku)
                ).rowcount
    # 4. Saldo, razão, custo e vínculos de anúncio: o mesmo, no número e no armazém.
    for nome in POR_DEPOSITO:
        if nome in tabelas:
            for sku, (numero, tag) in novo_de.items():
                feito[nome] += db.execute(
                    f"UPDATE {nome} SET sku=?,depot=? WHERE sku=? AND depot=?",
                    (numero, tag, sku, GERAL),
                ).rowcount
    # 5. Os produtos: o principal vira o número; os outros saem. O número fica na posição do
    # registro mais novo dele (a lista de Produtos ordena pelo mais novo, e a linha do número
    # aparecia na posição desse registro).
    posicao = dict(db.execute("SELECT sku,rowid FROM products"))
    mais_novo = {numero: max(posicao[sku] for sku in ordem) for numero, ordem in p["ordem"].items()}
    for numero, sku in principal.items():
        db.execute("UPDATE products SET sku=? WHERE sku=?", (numero, sku))
    for sku in outros:
        db.execute("DELETE FROM products WHERE sku=?", (sku,))
    for numero, rowid in mais_novo.items():
        db.execute("UPDATE products SET rowid=? WHERE sku=? AND rowid<>?", (rowid, numero, rowid))
    feito["produtos que saem"] = len(outros)
    for linha in armazens_do:
        db.execute(f"INSERT INTO {armazem.TABELA} VALUES (?,?,?,?)", linha)
    feito[armazem.TABELA] = len(armazens_do)
    # 6. As peças dos kits, na linha do produto (as da estrutura já foram, no passo 2).
    # O armazém de onde veio a linha que ficou no número: as peças dela são todas desse armazém.
    veio_de = {numero: novo_de[sku][1] for numero, sku in principal.items()}
    for sku, components in db.execute(
        "SELECT sku,components FROM products WHERE kind='kit'"
    ).fetchall():
        novo = json.dumps(
            _json_novo(json.loads(components or "[]"), novo_de, veio_de.get(sku, GERAL)),
            separators=(",", ":"),
        )
        if novo != components:
            db.execute("UPDATE products SET components=? WHERE sku=?", (novo, sku))
            feito["kits com as peças no número"] += 1
    # 7. Os fornecedores que ficaram, numerados pelo código ("código:contato").
    if "compat_ids" in tabelas:
        ficam = dono.get("product_suppliers", principal)
        for numero, sku in ficam.items():
            db.execute(
                "UPDATE OR IGNORE compat_ids SET local_id=?||substr(local_id,?) "
                "WHERE kind='supplier_link' AND local_id LIKE ?",
                (numero, len(sku) + 1, sku + ":%"),
            )
        for sku in sorted(set(novo_de) - set(ficam.values())):
            db.execute(
                "DELETE FROM compat_ids WHERE kind='supplier_link' AND local_id LIKE ?",
                (sku + ":%",),
            )
    # 8. Os livros da reserva e da baixa: a peça vira "número@armazém".
    if "reserva_pedidos_pecas" in tabelas:
        for sku in novo_de:
            feito["reserva: peças"] += db.execute(
                "UPDATE reserva_pedidos_pecas SET sku=? WHERE sku=?",
                (_chave_nova(sku, novo_de), sku),
            ).rowcount
        for bling_id, itens in db.execute("SELECT bling_id,itens FROM reserva_pedidos").fetchall():
            lidos = json.loads(itens)
            mudou = False
            for item in lidos if isinstance(lidos, list) else []:
                for peca in item.get("pecas") or []:
                    if peca.get("sku") in novo_de:
                        peca["sku"] = _chave_nova(peca["sku"], novo_de)
                        mudou = True
                pendentes = item.get("pendentes")
                if pendentes and any(s in novo_de for s in pendentes):
                    item["pendentes"] = sorted(_chave_nova(s, novo_de) for s in pendentes)
                    mudou = True
            if mudou:
                db.execute(
                    "UPDATE reserva_pedidos SET itens=? WHERE bling_id=?",
                    (json.dumps(lidos, separators=(",", ":"), sort_keys=True), bling_id),
                )
                feito["reserva: pedidos"] += 1
    if "baixa_pedidos" in tabelas:
        for bling_id, pecas in db.execute("SELECT bling_id,pecas FROM baixa_pedidos").fetchall():
            lidas = json.loads(pecas)
            if isinstance(lidas, dict) and any(s in novo_de for s in lidas):
                novas = {_chave_nova(s, novo_de): q for s, q in lidas.items()}
                db.execute(
                    "UPDATE baixa_pedidos SET pecas=? WHERE bling_id=?",
                    (json.dumps(novas, separators=(",", ":"), sort_keys=True), bling_id),
                )
                feito["baixa: pedidos"] += 1
    # 8. As vistas de registro passam a compor o código de (número, armazém).
    armazem.preparar(db)
    return dict(feito)


def conferir(db, p, antes) -> list[str]:
    """As diferenças entre o que havia e o que ficou; [] = tudo igual."""
    erros = []
    depois = retrato(db)
    for nome in ("saldos", "razao", "livro"):
        if antes[nome] != depois[nome]:
            so_antes = {k: v for k, v in antes[nome].items() if depois[nome].get(k) != v}
            erros.append(f"{nome}: {len(so_antes)} diferente(s), ex.: {sorted(so_antes)[:3]}")
    for nome in ("fisico", "reservado"):
        if antes[nome] != depois[nome]:
            erros.append(f"{nome}: era {antes[nome]}, ficou {depois[nome]}")
    tags = p["tags"]
    produtos = {r[0]: r[1] for r in db.execute("SELECT sku,kind FROM products")}
    esperados = p["sem_tag"] + len(p["principal"])
    if len(produtos) != esperados:
        erros.append(f"produtos: esperados {esperados}, há {len(produtos)}")
    com_armazem = [s for s in produtos if armazem.ler(s, tags)[1]]
    if com_armazem:
        erros.append(f"produtos ainda com armazém no código: {com_armazem[:5]}")
    do = {(r[0], r[1]) for r in db.execute(f"SELECT sku,depot FROM {armazem.TABELA}")}
    if len(do) != len(p["novo_de"]):
        erros.append(f"{armazem.TABELA}: esperados {len(p['novo_de'])}, há {len(do)}")
    for sku, pecas in _receitas(db).items():
        for peca in pecas:
            if peca not in produtos:
                erros.append(f"o kit {sku} ficou com a peça {peca}, que não existe")
            elif armazem.ler(peca, tags)[1]:
                erros.append(f"o kit {sku} ficou com a peça {peca}, com armazém")
    for (sku, depot), (fis, res) in depois["saldos"].items():
        if armazem.e_armazem(depot) and (sku, depot) not in do and (Decimal(fis) or Decimal(res)):
            erros.append(f"saldo em ({sku}, {depot}) sem a linha do armazém")
    soltas = sorted(depois["soltas"] - antes["soltas"], key=str)
    if soltas:
        erros.append(f"chaves soltas novas: {len(soltas)}, ex.: {soltas[:3]}")
    return erros


def imprimir(p, out=None):
    out = out or sys.stdout
    por_status = Counter(p["status"].values())
    so_inativos = sum(
        1
        for por_tag in p["grupos"].values()
        if all(p["status"][sku] != armazem.ATIVO for sku in por_tag.values())
    )
    print(f"Armazéns (Cadastros › Tag de envio): {' '.join(p['tags'])}", file=out)
    print(
        f"Produtos hoje: {p['produtos']} ({len(p['novo_de'])} com armazém no código,"
        f" {p['sem_tag']} sem).",
        file=out,
    )
    print(
        f"Viram {len(p['principal'])} números; ficam {p['sem_tag'] + len(p['principal'])}"
        f" produtos e {len(p['novo_de'])} linhas de armazém"
        f" ({', '.join(f'{n} {s}' for s, n in sorted(por_status.items()))}).",
        file=out,
    )
    print(f"Números só com armazéns inativos ou excluídos: {so_inativos}.", file=out)
    if p["recusas"]:
        print(f"NÃO MIGRA: {len(p['recusas'])} ponto(s) a resolver antes:", file=out)
        for linha in p["recusas"][:40]:
            print("  - " + linha, file=out)


def _migrar(db, p, out):
    antes = retrato(db, p)
    feito = aplicar(db, p)
    erros = conferir(db, p, antes)
    for nome, n in sorted(feito.items()):
        print(f"  {nome}: {n}", file=out)
    print(f"Físico {antes['fisico']} e Reservado {antes['reservado']} conferidos.", file=out)
    return erros


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--database", required=True)
    parser.add_argument("--ensaiar", help="migra uma CÓPIA do banco neste arquivo")
    parser.add_argument("--gravar", action="store_true")
    args = parser.parse_args(argv)
    path = Path(args.database)
    if not path.is_file():
        print(f"Banco não encontrado: {path}", file=sys.stderr)
        return 2
    leitura = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        p = plano(leitura)
        imprimir(p)
        if p["recusas"]:
            return 1
        if not args.ensaiar and not args.gravar:
            print("Simulação: nada foi gravado.")
            return 0
        if args.ensaiar:
            alvo = Path(args.ensaiar)
            if alvo.exists():
                print(f"O arquivo do ensaio já existe: {alvo}", file=sys.stderr)
                return 2
            copia = sqlite3.connect(alvo)
            leitura.backup(copia)
            copia.close()
            path = alvo
    except MigracaoError as erro:
        print(str(erro), file=sys.stderr)
        return 1
    finally:
        leitura.close()
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        erros = _migrar(db, plano(db), sys.stdout)
        if erros:
            db.execute("ROLLBACK")
            print("DESFEITO, nada mudou:", file=sys.stderr)
            for linha in erros[:40]:
                print("  - " + linha, file=sys.stderr)
            return 1
        db.execute("COMMIT")
    finally:
        db.close()
    print(("Ensaio na cópia: " if args.ensaiar else "Gravado: ") + str(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
