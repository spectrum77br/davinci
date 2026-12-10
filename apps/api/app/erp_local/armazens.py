"""Armazéns do produto (M-686, servidor; M-688 e M-689, carga; 10/12/2026).

Pedido do dono (09/12): ".cd, .dv, .ra, .pi, .sp, .ci são armazéns, e recebem o nome tag de envio
no DaVinci. O produto pode utilizar qualquer um desses armazéns para estocar"; "Ao criar um produto
novo, o sistema já deve ter parametrizado que ele pode entrar em todos os estoques"; "Os kits já
estão criados. Você deve criar apenas os armazéns"; "Pode criar eles no armazém, porém o estoque
fica zerado".

Cada armazém de um produto continua um registro do ERP (dg117.ci, dg117.sp; kit dg117.ci+a020.ci).
Os armazéns são os de Cadastros › Tag de envio, na lista que o robô do ERP lê do DaVinci e guarda
(tags_envio.lidas); nunca uma lista mandada pela tela. Sem a lista, nada é criado.

A coluna de cada código é a da tela (product-number.js numeroLer / numeroAgrupar), aqui no servidor
(`ler`, `Catalogo`): a tag que todas as peças têm no fim; sem ela, o campo Tag de envio do cadastro
(produto_regras.tag_envio_id, que o robô também lê e guarda, `campos`); sem os dois, mala e eletro
(a categoria começa por Mala ou Eletro) contam no .cd. Por isso bp003 É o .cd: nunca bp003.cd.

A FUNÇÃO ÚNICA (`gravar_item`, M-686 item 1) cria o registro de um armazém: número + armazém (as
letras do código, bp003.ci, zABS-01.ci), ativo, sem anúncio e sem EAN próprio; Descrição (o nome),
Categoria, Custo, medidas e peso do principal da linha; saldo 0 em cada depósito do total, sem
lançamento; a position (o rowid que a lista usa para ordenar, product-list.js sortCatalog) abaixo
de todos os códigos — nunca vira o principal nem muda a ordem das linhas. O kit vai peça por peça
com o mesmo armazém (bp003+a019+a020 → bp003.ci+a019.ci+a020.ci), cada peça trocada pelo registro
que ocupa aquele armazém no número dela; peça que falta ou está inativa: não cria peça nem kit, e
diz qual. Excluído com o mesmo nome (item 6): volta (Ativo + a ficha do principal, histórico
guardado), menos com Físico ou Reservado (no kit, só o próprio): diz o motivo. Nome de um código
ativo ou inativo: pula e diz qual. Nada vai ao Bling, a loja, anúncio, Compras ou Vendas.

Quem chama: as portas que criam ou ativam um Simples (core product.create, product_details.apply
ao ativar, a cópia), o robô quando aparece armazém novo em Cadastros (`armazem_novo`), a rota do
rota POST /api/erp-local/estoque/armazem (era para o fechar lote da M-679, que saiu em 10/12; fica
para quem precisar do código de um armazém) e a carga da equipe (armazens_carga).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.erp_local.core import ERPError, dumps, sku_key

log = logging.getLogger("erp.armazens")

COMMANDS = {"product.armazens"}
PADRAO = ".cd"  # product-number.js NUMERO_TAG_PADRAO: mala e eletro sem tag no código
_FIM_FORA = re.compile(r".(\.[a-z]{2})$")  # fim fora do cadastro (.us, .sa)
_CATEGORIA_PADRAO = re.compile(r"(mala|eletro)", re.IGNORECASE)
# O que a carga da equipe grava no Histórico (M-688 item 4).
ATOR_CARGA = "Sistema: Prévia 127, todos os armazéns"
ATOR_ROBO = "Sistema: armazém novo em Cadastros"
PRECISA_EQUIPE = "Precisa da equipe"
SEM_LISTA = "Não deu para ler as tags de envio."

CAMPOS_TABLE = (
    "CREATE TABLE IF NOT EXISTS envio_tags_campos (id INTEGER PRIMARY KEY CHECK(id=1),"
    " mapa TEXT NOT NULL, lida_em TEXT NOT NULL)"
)
# O campo Tag de envio dos produtos sem tag no código (services/produto_tag_envio.tags_gravadas),
# em um valor JSON (read_local).
CAMPOS_SQL = (
    "SELECT coalesce(json_object_agg(r.sku_base, lower(btrim(c.nome)) ORDER BY r.sku_base),'{}')"
    " FROM davinci.produto_regras r JOIN davinci.produto_cadastros c ON c.id=r.tag_envio_id"
)
HISTORICO_TABLE = (
    "CREATE TABLE IF NOT EXISTS armazens_historico (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " quando TEXT NOT NULL, quem TEXT NOT NULL, armazens TEXT NOT NULL, criados INTEGER NOT NULL,"
    " reaproveitados INTEGER NOT NULL, pulados TEXT NOT NULL)"
)

# Dentro de uma gravação desta função: as portas não completam de novo o que ela mesma cria.
_COMPLETANDO = contextvars.ContextVar("armazens_completando", default=False)


@contextlib.contextmanager
def sem_completar():
    token = _COMPLETANDO.set(True)
    try:
        yield
    finally:
        _COMPLETANDO.reset(token)


def completando():
    return _COMPLETANDO.get()


# As portas (M-686 item 2): os códigos que o comando criou ou ativou.
_TOCADOS = contextvars.ContextVar("armazens_tocados", default=None)


@contextlib.contextmanager
def portas():
    token = _TOCADOS.set([])
    try:
        yield _TOCADOS.get()
    finally:
        _TOCADOS.reset(token)


def tocar(*skus):
    """Uma porta criou ou ativou estes códigos: no fim do comando, o número de cada um (e os kits
    dele) fica em todos os armazéns."""
    tocados = _TOCADOS.get()
    if tocados is not None and not completando():
        tocados.extend(s for s in skus if s)


def completar_portas(erp, db, key, tocados):
    """O fim do comando: completa os números dos códigos tocados que estão ativos (Simples ou
    kit). Sem a lista de armazéns lida: como antes (nada). Devolve o que fez, ou None."""
    if not tocados:
        return None
    from app.erp_local import product_details, tags_envio

    if not tags_envio.lidas(db):
        return None
    vivos = []
    for sku in dict.fromkeys(tocados):
        row = db.execute("SELECT kind FROM products WHERE sku=?", (sku,)).fetchone()
        if row and row[0] != "service" and product_details.details(db, sku)["status"] == "active":
            vivos.append(sku)
    if not vivos:
        return None
    _categoria_em_branco(erp, db, key, vivos)
    feitos = completar(erp, db, key, vivos)
    return feitos if feitos["criados"] or feitos["reaproveitados"] else None


def _categoria_em_branco(erp, db, key, skus):
    """A porta que cria o produto e depois dá a Categoria (API compatível, Devolução): os
    registros que esta função criou no número (position ≤ 0) SEM Categoria recebem a dele. Os
    outros códigos ficam como estão."""
    cat = Catalogo(db)
    for sku in skus:
        g = cat.grupo_de(sku)
        dono = cat.todos.get(sku_key(sku))
        if g is None or dono is None or not dono.category_id:
            continue
        for c in g.codigos:
            if c.sku != sku and not c.category_id and c.kind != "service" and c.rowid <= 0:
                _categoria(erp, db, key, c.sku, dono.category_id)
                c.category_id = dono.category_id


# --------------------------------------------------------------- a lista e o campo


def lista(db):
    """Os armazéns: as tags de Cadastros › Tag de envio guardadas, A–Z. Sem elas: 409."""
    from app.erp_local import tags_envio

    tags = tags_envio.lidas(db)
    if not tags:
        raise ERPError("tags_envio", SEM_LISTA, 409)
    return tuple(sorted(tags))


def campos(db):
    """{número: tag} do campo Tag de envio (M-463), como o robô leu por último; {} sem leitura."""
    try:
        row = db.execute("SELECT mapa FROM envio_tags_campos").fetchone()
    except sqlite3.OperationalError:
        return {}
    try:
        mapa = json.loads(row[0]) if row else {}
    except ValueError:
        return {}
    return {str(k).strip().lower(): str(v).strip().lower() for k, v in dict(mapa).items()}


def atualizar_campos(erp, reader):
    """O robô: lê o campo Tag de envio no DaVinci e guarda quando mudou. Sem resposta, fica o
    último lido."""
    mapa = reader(CAMPOS_SQL)
    if not isinstance(mapa, dict):
        return
    with erp.connection() as db:
        db.execute(CAMPOS_TABLE)
        antes = db.execute("SELECT mapa FROM envio_tags_campos").fetchone()
        if not antes or antes[0] != dumps(mapa):
            db.execute(
                "INSERT OR REPLACE INTO envio_tags_campos VALUES (1,?,?)", (dumps(mapa), erp.now())
            )


# --------------------------------------------------------------- a leitura da tela


@dataclass(frozen=True)
class Lido:
    numero: str
    tag: str  # "" = sem coluna (só no Total)
    escrita: bool
    misto: bool
    fim: str


def _tag_da_peca(peca, tags_longas):
    for t in tags_longas:
        if t and len(peca) > len(t) and peca.endswith(t):
            return t
    return ""


def ler(sku, categoria, tags, campos_=None):
    """product-number.js numeroLer, no servidor (os casos de erp_local_tests/tag_envio_casos.json
    valem nos dois)."""
    longas = sorted(tags, key=lambda t: (-len(t), t))
    pecas = []
    for parte in str(sku or "").lower().split("+"):
        peca = parte.strip()
        tag = _tag_da_peca(peca, longas)
        fim = "" if tag else ((m := _FIM_FORA.search(peca)) and m.group(1)) or ""
        pecas.append((peca[: len(peca) - len(tag)], tag, fim))

    def comum(i):
        return pecas[0][i] if all(p[i] == pecas[0][i] for p in pecas) else ""

    tag = comum(1)
    misto = not tag and any(p[1] for p in pecas)
    campo = ""
    if not tag and len(pecas) == 1:
        gravada = (campos_ or {}).get(pecas[0][0])
        campo = gravada if gravada in tags else ""
    padrao = (
        not tag
        and not misto
        and not any(p[2] for p in pecas)
        and _CATEGORIA_PADRAO.match(str(categoria or "").strip()) is not None
        and PADRAO in tags
    )
    return Lido(
        numero="+".join(p[0] for p in pecas),
        tag=tag or campo or (PADRAO if padrao else ""),
        escrita=bool(tag),
        misto=misto,
        fim="" if misto or campo else comum(2),
    )


def escrito(sku, tags):
    """product-number.js numeroEscrito: o número com as letras como o código escreve, peça a peça
    (zABS-01.sp → zABS-01; z2817.mala.ci → z2817.mala)."""
    longas = sorted(tags, key=lambda t: (-len(t), t))
    out = []
    for parte in str(sku or "").split("+"):
        peca = parte.strip()
        tag = _tag_da_peca(peca.lower(), longas)
        out.append(peca[: len(peca) - len(tag)])
    return "+".join(out)


def nome_no_armazem(sku, armazem, tags):
    """O código no armazém: peça por peça, na mesma ordem, sem a tag que tiver e com a do armazém
    (dg117.sp+a020.sp → dg117.cd+a020.cd; bp003+a019+a020 → bp003.ci+a019.ci+a020.ci)."""
    return "+".join(p + armazem for p in escrito(sku, tags).split("+"))


def departamento(categoria):
    nome = str(categoria or "").strip()
    return re.sub(r"\s+kit$", "", nome, flags=re.IGNORECASE) or "(sem categoria)"


def sem_tag_escrita(db, sku):
    """O código Simples não termina numa tag da lista (bp003, b061.20)."""
    from app.erp_local import tags_envio

    tags = tags_envio.lidas(db)
    return bool(tags) and "+" not in str(sku) and not ler(sku, "", tags).escrita


def ocupado(db, sku):
    """M-686 itens 4 e 5: o texto da recusa quando o código Simples novo cairia num armazém que
    outro código do número já ocupa (bp003.cd com o bp003 de mala no .cd); None quando livre ou
    sem a lista de armazéns."""
    from app.erp_local import tags_envio

    tags = tags_envio.lidas(db)
    if not tags or "+" in str(sku or ""):
        return None
    lido = ler(sku, "", tags, campos(db))
    if not lido.escrita:
        return None
    grupo = Catalogo(db, tags).grupo_simples(lido.numero)
    dono = grupo.tags.get(lido.tag) if grupo else None
    if dono is None or sku_key(dono.sku) == sku_key(sku):
        return None
    return f"O armazém {lido.tag} do {escrito(sku, tags)} já existe."


# --------------------------------------------------------------- os produtos, por número


@dataclass
class Codigo:
    sku: str
    rowid: int
    kind: str
    status: str
    categoria: str
    category_id: str | None
    components: list
    lido: Lido
    kit: bool
    planejado: bool = False  # a carga vai criar (a simulação conta como existente)

    @property
    def ativo(self):
        return self.status == "active"


@dataclass
class Grupo:
    numero: str
    kit: bool
    codigos: list = field(default_factory=list)  # na ordem da lista (position maior primeiro)
    tags: dict = field(default_factory=dict)  # armazém → o código que aparece nele

    def principal(self):
        """O 1º ativo da linha (o que a lista mostra) ou o 1º; serviço nunca é o principal."""
        vivos = [c for c in self.codigos if c.kind != "service"]
        return next((c for c in vivos if c.ativo), None) or (vivos[0] if vivos else None)

    def ativo(self):
        return any(c.ativo and c.kind != "service" for c in self.codigos)


def _peso(c):
    return c.lido.escrita * 2 + c.ativo


class Catalogo:
    """Os produtos agrupados como a lista os mostra (product-number.js numeroAgrupar): excluído
    fora; o kit nunca no grupo do Simples. Uma leitura só."""

    def __init__(self, db, tags=None, campos_=None):
        self.db = db
        self.tags = tuple(tags) if tags is not None else lista(db)
        self.campos = campos(db) if campos_ is None else campos_
        nomes = {r[0]: r[1] for r in db.execute("SELECT id,name FROM own_categories")}
        receitas = {}
        for sku, data in db.execute("SELECT sku,data FROM product_structures"):
            with contextlib.suppress(ValueError, TypeError):
                receitas[sku] = json.loads(data).get("components") or []
        self.todos = {}  # sku_key → Codigo (também os excluídos)
        vivos = []
        for row in db.execute(
            "SELECT p.rowid,p.sku,p.kind,p.components,d.data,o.data,c.category_id FROM products p"
            " LEFT JOIN product_details d ON d.sku=p.sku LEFT JOIN catalog_origin o ON o.sku=p.sku"
            " LEFT JOIN own_product_categories c ON c.sku=p.sku ORDER BY p.rowid DESC"
        ):
            rowid, sku, kind, comps, det, orig, cat_id = tuple(row)
            if det:
                status = json.loads(det).get("status") or "active"
            else:
                sellable = json.loads(orig).get("sellable", True) if orig else True
                status = "active" if sellable else "inactive"
            categoria = nomes.get(cat_id, "") if cat_id else ""
            components = json.loads(comps or "[]") if kind == "kit" else receitas.get(sku, [])
            codigo = Codigo(
                sku=sku,
                rowid=rowid,
                kind=kind,
                status=status,
                categoria=categoria,
                category_id=cat_id,
                components=components,
                lido=ler(sku, categoria, self.tags, self.campos),
                kit=kind == "kit" or bool(receitas.get(sku)),
            )
            self.todos[sku_key(sku)] = codigo
            if status != "deleted":
                vivos.append(codigo)
        self.grupos = {}
        self.do_codigo = {}
        for c in vivos:
            chave = (c.kit, c.lido.numero)
            g = self.grupos.get(chave)
            if g is None:
                g = self.grupos[chave] = Grupo(numero=c.lido.numero, kit=c.kit)
            g.codigos.append(c)
            self.do_codigo[sku_key(c.sku)] = g
            if c.lido.tag and (c.lido.tag not in g.tags or _peso(c) > _peso(g.tags[c.lido.tag])):
                g.tags[c.lido.tag] = c
        self.posicao = min(
            [c.rowid for c in self.todos.values()] + [1]
        )  # a próxima position fica abaixo desta

    def grupo_de(self, sku):
        return self.do_codigo.get(sku_key(sku))

    def grupo_simples(self, numero):
        return self.grupos.get((False, numero))

    def kits_com_peca(self, numeros):
        """Os grupos de kit que têm alguma peça destes números (os kits "dele")."""
        out = []
        for (kit, _), g in sorted(self.grupos.items(), key=lambda kv: kv[0][1]):
            if not kit:
                continue
            if any(
                ler(p.get("sku"), "", self.tags, self.campos).numero in numeros
                for c in g.codigos
                for p in c.components
                if isinstance(p, dict)
            ):
                out.append(g)
        return out

    def planejar(self, codigo):
        """A carga conta como existente o que ela vai criar (M-689 conferência)."""
        g = self.grupos.get((codigo.kit, codigo.lido.numero))
        if g is None:
            g = self.grupos[(codigo.kit, codigo.lido.numero)] = Grupo(
                numero=codigo.lido.numero, kit=codigo.kit
            )
        g.codigos.append(codigo)
        self.do_codigo[sku_key(codigo.sku)] = g
        g.tags.setdefault(codigo.lido.tag, codigo)


# --------------------------------------------------------------- o plano


@dataclass
class Item:
    numero: str
    departamento: str
    tipo: str  # "simples" | "kit"
    origem: str  # o principal da linha
    registro: str  # o código no armazém ("" quando o número inteiro é pulado)
    armazem: str
    resultado: str  # "criar" | "reaproveitar" | "pular"
    motivo: str = ""
    composicao: list | None = None
    excluido: str | None = None  # o código excluído que volta (reaproveitar)
    copia_excluida: bool = False  # a linha da cópia do DaVinci com este nome está "E"
    vinculos: list = field(default_factory=list)

    def linha(self):
        return {
            "numero": self.numero,
            "departamento": self.departamento,
            "tipo": self.tipo,
            "origem": self.origem,
            "registro": self.registro,
            "armazem": self.armazem,
            "resultado": self.resultado,
            "motivo": self.motivo,
        }


def _z_da_devolucao(principal):
    """Celular z da Devolução (avulso ou salvado, z2829): fora. A mala z (z2817.mala) entra."""
    return principal.sku.strip().lower().startswith("z") and departamento(
        principal.categoria
    ).lower().startswith("celular")


def _motivo_sem_coluna(principal):
    if principal.lido.misto:
        return "tags diferentes entre as peças (só no Total)"
    if principal.lido.fim:
        return f"fim fora da lista ({principal.lido.fim})"
    return "código sem tag e sem campo Tag de envio"


def _saldo_proprio(db, sku):
    fis = res = Decimal(0)
    for physical, reserved in db.execute(
        "SELECT physical,reserved FROM balances WHERE sku=?", (sku,)
    ):
        fis += Decimal(physical)
        res += Decimal(reserved)
    return fis, res


def _quantidade(valor):
    q = Decimal(str(valor))
    return str(int(q)) if q == q.to_integral_value() else format(q.normalize(), "f")


def _copia_excluida(db):
    """Os nomes (sku_key) que estão excluídos ("E") na cópia do DaVinci (Operação › Produtos)."""
    try:
        return {
            sku_key(s)
            for (s,) in db.execute(
                "SELECT json_extract(data,'$.sku') FROM reference_rows WHERE kind='products'"
                " AND upper(json_extract(data,'$.situacao'))='E'"
            )
            if s
        }
    except sqlite3.OperationalError:
        return set()


def _vinculos(db, skus):
    """Vínculos de anúncio da cópia do DaVinci com estes códigos (os que sobraram)."""
    if not skus:
        return {}
    out = defaultdict(list)
    try:
        for sku, ident in db.execute(
            "SELECT lower(json_extract(data,'$.sku')),"
            " coalesce(json_extract(data,'$.external_id'),json_extract(data,'$.id'))"
            " FROM reference_rows WHERE kind='links' AND lower(json_extract(data,'$.sku'))"
            " IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted({sku_key(s) for s in skus})),),
        ):
            out[sku].append(str(ident))
    except sqlite3.OperationalError:
        return {}
    return out


def _nome_livre(cat, nome, item, *, kit, copia_e):
    """Confere o nome no armazém: livre → criar; excluído → reaproveitar (menos com saldo próprio);
    ativo ou inativo → pular, dizendo qual."""
    existente = cat.todos.get(sku_key(nome))
    if existente is None:
        item.copia_excluida = sku_key(nome) in copia_e
        return item
    if existente.status != "deleted":
        situacao = "ativo" if existente.ativo else "inativo"
        item.resultado, item.motivo = "pular", f"{existente.sku} já existe ({situacao})"
        return item
    if existente.kit != kit:
        item.resultado = "pular"
        item.motivo = (
            f"{existente.sku} existe excluído como {'kit' if existente.kit else 'Simples'}"
        )
        return item
    fis, res = _saldo_proprio(cat.db, existente.sku)
    if fis or res:
        item.resultado = "pular"
        item.motivo = (
            f"{existente.sku} excluído com saldo (Físico {_quantidade(fis)},"
            f" Reservado {_quantidade(res)}): não volta"
        )
        return item
    item.resultado, item.excluido, item.registro = "reaproveitar", existente.sku, existente.sku
    item.motivo = "excluído com o mesmo nome volta"
    item.copia_excluida = sku_key(nome) in copia_e
    return item


def plano_simples(cat, grupo, armazens=None, *, copia_e=frozenset()):
    """Os armazéns que faltam a um número Simples (M-688 itens 2 a 5), A–Z."""
    principal = grupo.principal()
    base = {
        "numero": grupo.numero,
        "departamento": departamento(principal.categoria if principal else ""),
        "tipo": "simples",
        "origem": principal.sku if principal else "",
    }
    if principal is None:
        return [Item(**base, registro="", armazem="", resultado="pular", motivo="serviço")]
    if not grupo.ativo():
        motivo = "número sem código ativo"
        return [Item(**base, registro="", armazem="", resultado="pular", motivo=motivo)]
    if principal.kind == "service":
        return [Item(**base, registro="", armazem="", resultado="pular", motivo="serviço")]
    if _z_da_devolucao(principal):
        motivo = "celular z da Devolução (avulso ou salvado)"
        return [Item(**base, registro="", armazem="", resultado="pular", motivo=motivo)]
    if not principal.lido.tag:
        motivo = _motivo_sem_coluna(principal)
        return [Item(**base, registro="", armazem="", resultado="pular", motivo=motivo)]
    out = []
    for armazem in armazens or cat.tags:
        if armazem in grupo.tags:
            continue
        nome = escrito(principal.sku, cat.tags) + armazem
        item = Item(**base, registro=nome, armazem=armazem, resultado="criar")
        out.append(_nome_livre(cat, nome, item, kit=False, copia_e=copia_e))
    return out


def plano_kit(cat, grupo, armazens=None, *, copia_e=frozenset()):
    """Os armazéns que faltam a um kit que já existe (M-689), A–Z, com as peças do mesmo
    armazém."""
    principal = grupo.principal()
    base = {
        "numero": grupo.numero,
        "departamento": departamento(principal.categoria if principal else ""),
        "tipo": "kit",
        "origem": principal.sku if principal else "",
    }
    if principal is None or not grupo.ativo():
        motivo = "kit sem código ativo"
        return [Item(**base, registro="", armazem="", resultado="pular", motivo=motivo)]
    if not principal.lido.tag:
        motivo = _motivo_sem_coluna(principal)
        return [Item(**base, registro="", armazem="", resultado="pular", motivo=motivo)]
    out = []
    for armazem in armazens or cat.tags:
        if armazem in grupo.tags:
            continue
        nome = nome_no_armazem(principal.sku, armazem, cat.tags)
        item = Item(**base, registro=nome, armazem=armazem, resultado="criar")
        composicao, falta = [], None
        for parte in principal.components:
            peca = str(parte.get("sku") or "") if isinstance(parte, dict) else ""
            dono = cat.grupo_de(peca)
            numero = dono.numero if dono else ler(peca, "", cat.tags, cat.campos).numero
            g = cat.grupo_simples(numero)
            ocupa = g.tags.get(armazem) if g else None
            if ocupa is None:
                falta = f"peça {escrito(peca, cat.tags) or peca} não existe no {armazem}"
                break
            if not ocupa.ativo:
                falta = f"peça {ocupa.sku} inativa"
                break
            composicao.append({"sku": ocupa.sku, "quantity": _quantidade(parte["quantity"])})
        if falta or not composicao:
            item.resultado, item.motivo = "pular", falta or "kit sem peças"
            out.append(item)
            continue
        item.composicao = composicao
        out.append(_nome_livre(cat, nome, item, kit=True, copia_e=copia_e))
    return out


def plano_completo(cat, *, numeros=None, kits=True, armazens=None):
    """Tudo o que falta (a carga): os Simples A–Z, depois os kits A–Z, contando como existentes as
    peças que os Simples vão criar. `numeros`: só esses números (e os kits deles)."""
    copia_e = _copia_excluida(cat.db)
    simples, kits_out = [], []
    for (kit, numero), grupo in sorted(cat.grupos.items(), key=lambda kv: kv[0][1]):
        if kit or (numeros is not None and numero not in numeros):
            continue
        for item in plano_simples(cat, grupo, armazens, copia_e=copia_e):
            simples.append(item)
            if item.resultado in {"criar", "reaproveitar"}:
                cat.planejar(_virtual(cat, item, grupo, kit=False))
    if kits:
        grupos = (
            [g for (k, _), g in cat.grupos.items() if k]
            if numeros is None
            else cat.kits_com_peca(numeros)
        )
        for grupo in sorted(grupos, key=lambda g: g.numero):
            for item in plano_kit(cat, grupo, armazens, copia_e=copia_e):
                kits_out.append(item)
                if item.resultado in {"criar", "reaproveitar"}:
                    cat.planejar(_virtual(cat, item, grupo, kit=True))
    return simples, kits_out


def _virtual(cat, item, grupo, *, kit):
    principal = grupo.principal()
    return Codigo(
        sku=item.registro,
        rowid=0,
        kind="kit" if kit else "simple",
        status="active",
        categoria=principal.categoria,
        category_id=principal.category_id,
        components=item.composicao or [],
        lido=Lido(grupo.numero, item.armazem, True, False, ""),
        kit=kit,
        planejado=True,
    )


def contagens(itens):
    """{resultado: n, por_armazem: {armazem: {resultado: n}}, motivos: {motivo: n}}."""
    out = {"criar": 0, "reaproveitar": 0, "pular": 0}
    por_armazem = defaultdict(lambda: {"criar": 0, "reaproveitar": 0, "pular": 0})
    por_departamento = defaultdict(lambda: {"criar": 0, "reaproveitar": 0, "pular": 0})
    motivos = defaultdict(int)
    for i in itens:
        out[i.resultado] += 1
        por_armazem[i.armazem or "(número inteiro)"][i.resultado] += 1
        por_departamento[i.departamento][i.resultado] += 1
        if i.resultado == "pular":
            motivos[re.sub(r"^\S+ (já existe|excluído com saldo)", r"(código) \1", i.motivo)] += 1
    return {
        **out,
        "por_armazem": dict(sorted(por_armazem.items())),
        "por_departamento": dict(sorted(por_departamento.items())),
        "motivos": dict(sorted(motivos.items(), key=lambda kv: -kv[1])),
    }


# --------------------------------------------------------------- a gravação (a função única)


def _depositos_do_total(db):
    from app.erp_local.deposits import snapshot

    return [d["id"] for d in snapshot(db) if not d["exclude_from_total"]]


def _custo(db, sku):
    row = db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    return row[0] if row and row[0] not in (None, "") else None


def _custo_do_kit(db, composicao):
    """M-460: o custo do kit é a soma das peças (a conta que a lista mostra)."""
    total = Decimal(0)
    for parte in composicao:
        custo = _custo(db, parte["sku"])
        total += Decimal(str(custo or "0")) * Decimal(str(parte["quantity"]))
    return str(total.quantize(Decimal("0.0001")).normalize())


def _ficha(db, principal_sku, *, kit):
    """A ficha do registro novo: a do principal (medidas e peso; Unidade), ativa, sem EAN."""
    from app.erp_local import product_details

    origem = product_details.details(db, principal_sku)
    data = product_details.empty("active")
    data["unit"] = origem.get("unit") or ""
    if not kit:  # M-660: as medidas do kit vêm das peças
        for campo in product_details.MEDIDAS:
            data[campo] = origem.get(campo)
    return data


def _categoria(erp, db, key, sku, category_id):
    """A Categoria do principal, como o category.assign grava (vínculo e histórico), mesmo que ela
    esteja inativa hoje: o principal já a tem."""
    from app.erp_local import categories

    atual = categories.document_snapshot(db, sku)
    if atual["id"] == category_id:
        return
    db.execute(
        "INSERT INTO own_product_categories VALUES (?,?,?,?) ON CONFLICT(sku) "
        "DO UPDATE SET category_id=excluded.category_id,version=excluded.version,"
        "updated_at=excluded.updated_at",
        (sku, category_id, atual["version"] + 1, erp.now()),
    )
    db.execute(
        "INSERT INTO own_product_category_history(sku,category_from,category_to,"
        "operation_key,actor,created_at) VALUES (?,?,?,?,?,?)",
        (sku, atual["id"], category_id, key, categories._actor(db, key), erp.now()),
    )


def _saldo_zero(db, sku, depositos):
    if not depositos:
        raise ERPError("armazem_saldo", f"{PRECISA_EQUIPE}: sem depósito do total.", 409)
    for depot in depositos:
        db.execute(
            "INSERT INTO balances VALUES (?,?,'0','0') ON CONFLICT(sku,depot) DO NOTHING",
            (sku, depot),
        )


def _criar(erp, db, key, cat, item, principal):
    """Um registro novo, com a position abaixo de todos."""
    from app.erp_local import product_details, product_structures
    from app.erp_local.core import sku_taken

    if sku_taken(db, item.registro) is not None:  # M-686 item 5: nunca dois com o mesmo código
        raise ERPError(
            "armazem_existe",
            f"O armazém {item.armazem} do {escrito(item.origem, cat.tags)} já existe.",
            409,
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", item.registro):
        raise ERPError("armazem_codigo", f"O código {item.registro} teria letras não aceitas.")
    kit = item.tipo == "kit"
    cat.posicao -= 1
    posicao = cat.posicao
    if db.execute("SELECT 1 FROM products WHERE rowid=?", (posicao,)).fetchone():
        raise ERPError("armazem_posicao", f"{PRECISA_EQUIPE}: sem position livre.", 409)
    nome = db.execute("SELECT name FROM products WHERE sku=?", (principal.sku,)).fetchone()[0]
    db.execute(
        "INSERT INTO products(rowid,sku,name,kind,components) VALUES (?,?,?,?,?)",
        (posicao, item.registro, nome, "kit" if kit else "simple", dumps(item.composicao or [])),
    )
    custo = _custo_do_kit(db, item.composicao) if kit else (_custo(db, principal.sku) or "0")
    db.execute("INSERT INTO product_pricing VALUES (?,NULL,?)", (item.registro, custo))
    vazio = {"version": 0, **product_details.empty("active")}
    product_details.store(erp, db, key, item.registro, vazio, _ficha(db, principal.sku, kit=kit))
    if kit:
        product_structures.apply(
            erp,
            db,
            key,
            {
                "sku": item.registro,
                "version": 0,
                "components": item.composicao,
                "reason": "Todos os armazéns: " + item.armazem,
            },
        )
    else:
        _saldo_zero(db, item.registro, _depositos_do_total(db))
    _categoria(erp, db, key, item.registro, principal.category_id)


def _reaproveitar(erp, db, key, cat, item, principal):
    """O excluído com o mesmo nome volta: Ativo + a ficha do principal (o histórico fica)."""
    from app.erp_local import catalog_follow, product_details, product_structures

    sku = item.excluido
    kit = item.tipo == "kit"
    fis, res = _saldo_proprio(db, sku)
    if fis or res:
        raise ERPError("armazem_saldo", f"{sku} excluído com saldo: não volta.", 409)
    atual = product_details.details(db, sku)
    if atual["status"] != "deleted":
        raise ERPError("armazem_existe", f"{sku} não está excluído.", 409)
    data = {k: v for k, v in atual.items() if k != "version"}
    data.update(_ficha(db, principal.sku, kit=kit))  # Ativo, sem EAN próprio
    product_details.store(erp, db, key, sku, atual, data)
    catalog_follow.keep(erp, db, sku, "status")
    nome = db.execute("SELECT name FROM products WHERE sku=?", (principal.sku,)).fetchone()[0]
    db.execute("UPDATE products SET name=? WHERE sku=?", (nome, sku))
    if kit:
        estrutura = product_structures.details(db, erp.product(db, sku))
        if estrutura["components"] != item.composicao:
            product_structures.apply(
                erp,
                db,
                key,
                {
                    "sku": sku,
                    "version": estrutura["version"],
                    "components": item.composicao,
                    "reason": "Todos os armazéns: " + item.armazem,
                },
            )
        db.execute(
            "UPDATE product_pricing SET cost_price=? WHERE sku=?",
            (_custo_do_kit(db, item.composicao), sku),
        )
        product_details.recalcular_kit(erp, db, key, sku)  # M-660: medidas pelas peças
    else:
        custo = _custo(db, principal.sku) or "0"
        db.execute(
            "INSERT INTO product_pricing(sku,price,cost_price) VALUES (?,NULL,?) ON CONFLICT(sku)"
            " DO UPDATE SET cost_price=excluded.cost_price",
            (sku, custo),
        )
        _saldo_zero(db, sku, _depositos_do_total(db))
    _categoria(erp, db, key, sku, principal.category_id)


def gravar_item(erp, db, key, cat, item, grupo):
    """A função única (M-686 item 1). `item` saiu de plano_simples/plano_kit nesta transação."""
    principal = grupo.principal()
    with sem_completar():
        if item.resultado == "criar":
            _criar(erp, db, key, cat, item, principal)
        elif item.resultado == "reaproveitar":
            _reaproveitar(erp, db, key, cat, item, principal)
        else:
            return
    novo = Codigo(
        sku=item.registro,
        rowid=cat.posicao,
        kind="kit" if item.tipo == "kit" else "simple",
        status="active",
        categoria=principal.categoria,
        category_id=principal.category_id,
        components=item.composicao or [],
        lido=Lido(grupo.numero, item.armazem, True, False, ""),
        kit=item.tipo == "kit",
    )
    cat.todos[sku_key(novo.sku)] = novo
    cat.planejar(novo)


def completar(erp, db, key, skus, *, armazens=None, kits=True):
    """M-686 item 2: na mesma gravação, o número de cada código (e os kits dele) fica em todos os
    armazéns. Pulado (exceção, peça que falta) não é erro; o que não dá para gravar recusa tudo.
    Devolve {criados, reaproveitados, pulados}."""
    cat = Catalogo(db)
    numeros, kit_grupos = set(), []
    for sku in skus:
        g = cat.grupo_de(sku)
        if g is None:
            continue
        if g.kit:
            kit_grupos.append(g)
        else:
            numeros.add(g.numero)
    feitos = {"criados": [], "reaproveitados": [], "pulados": []}
    if numeros:
        for numero in sorted(numeros):
            grupo = cat.grupo_simples(numero)
            for item in plano_simples(cat, grupo, armazens):
                _anota(erp, db, key, cat, item, grupo, feitos)
        if kits:
            kit_grupos += [g for g in cat.kits_com_peca(numeros) if g not in kit_grupos]
    for grupo in sorted(kit_grupos, key=lambda g: g.numero):
        for item in plano_kit(cat, grupo, armazens):
            _anota(erp, db, key, cat, item, grupo, feitos)
    return feitos


def _anota(erp, db, key, cat, item, grupo, feitos):
    if item.resultado == "pular":
        feitos["pulados"].append({"registro": item.registro or item.numero, "motivo": item.motivo})
        return
    gravar_item(erp, db, key, cat, item, grupo)
    feitos["criados" if item.resultado == "criar" else "reaproveitados"].append(item.registro)


# --------------------------------------------------------------- o comando e a rota


def _armazem_pedido(raw, tags):
    pedido = str(raw or "").strip().lower()
    pedido = pedido if pedido.startswith(".") else "." + pedido
    if pedido not in tags:
        raise ERPError("armazem_tag", "Escolha um armazém de Cadastros › Tag de envio.")
    return pedido


def apply(erp, db, key, kind, p):
    """product.armazens {"sku": código, "tag"?: armazém, "tags"?: [armazéns], "kits"?: bool}: o
    número do código (e os kits dele) em todos os armazéns que faltam (M-686 item 2), ou só nos
    de `tags` (o armazém novo). `tag`: o armazém cujo código volta em `codigo` (pulado, recusa
    com o motivo). É também o passo de cada número da carga e do armazém novo."""
    if (
        not isinstance(p, dict)
        or "sku" not in p
        or set(p) - {"sku", "tag", "tags", "kits", "carga"}
    ):
        raise ERPError("armazem_campos", "Informe o produto e, se quiser, o armazém.")
    sku = str(p.get("sku") or "").strip()
    if not sku:
        raise ERPError("armazem_campos", "Informe o produto.")
    tags = lista(db)
    pedido = _armazem_pedido(p["tag"], tags) if p.get("tag") not in (None, "") else None
    armazens = None
    if p.get("tags") not in (None, []):
        if not isinstance(p["tags"], list):
            raise ERPError("armazem_tag", "Escolha um armazém de Cadastros › Tag de envio.")
        armazens = sorted({_armazem_pedido(t, tags) for t in p["tags"]} | ({pedido} - {None}))
    from app.erp_local.core import sku_taken

    stored = sku if db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone() else None
    stored = stored or sku_taken(db, sku)
    if not stored:
        raise ERPError("produto", f"Produto não encontrado: {sku}.", 404)
    feitos = completar(
        erp, db, key, [stored], armazens=armazens, kits=p.get("kits", True) is not False
    )
    destino = None
    if pedido:
        g = Catalogo(db).grupo_de(stored)
        dono = g.tags.get(pedido) if g else None
        destino = dono.sku if dono else None
        if destino is None:
            motivo = next(
                (x["motivo"] for x in feitos["pulados"] if x["registro"].lower().endswith(pedido)),
                None,
            ) or next((x["motivo"] for x in feitos["pulados"]), None)
            raise ERPError(
                "armazem_pulado",
                f"O armazém {pedido} do {escrito(stored, tags)} não foi criado"
                + (f": {motivo}." if motivo else "."),
                409,
            )
    if p.get("carga"):
        _guardar_carga(db, erp, feitos)
    return {"sku": stored, "codigo": destino, **feitos, "external_writes": False}


CARGA_TABLE = (
    "CREATE TABLE IF NOT EXISTS armazens_carga (sku TEXT PRIMARY KEY, tipo TEXT NOT NULL,"
    " resultado TEXT NOT NULL, quando TEXT NOT NULL, desfeito TEXT)"
)


def _guardar_carga(db, erp, feitos):
    """O que a carga gravou (o --desfazer lê daqui), na mesma transação do número."""
    db.execute(CARGA_TABLE)
    for campo, resultado in (("criados", "criado"), ("reaproveitados", "reaproveitado")):
        for sku in feitos[campo]:
            tipo = (
                "kit"
                if "+" in sku
                or db.execute(
                    "SELECT 1 FROM products WHERE sku=? AND kind='kit'", (sku,)
                ).fetchone()
                else "simples"
            )
            db.execute(
                "INSERT OR REPLACE INTO armazens_carga VALUES (?,?,?,?,NULL)",
                (sku, tipo, resultado, erp.now()),
            )


# --------------------------------------------------------------- armazém novo e recarregar


def pedir_recarregar(db):
    """O stock-changes responde recarregar:true uma vez a cada tela (M-686 item 3, M-688 item 7):
    a marca mínima sobe para depois desta gravação."""
    try:
        db.execute(
            "INSERT INTO stock_changes(sku,kind,at) VALUES ('*','armazens',?)",
            (__import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),),
        )
        topo = db.execute("SELECT seq FROM sqlite_sequence WHERE name='stock_changes'").fetchone()
        db.execute("UPDATE stock_changes_floor SET seq=max(seq,?) WHERE id=1", (topo[0],))
    except sqlite3.OperationalError:  # sem o registro de mudanças, as telas já leem tudo
        pass


def registrar(db, erp, quem, armazens, feitos):
    db.execute(HISTORICO_TABLE)
    db.execute(
        "INSERT INTO armazens_historico(quando,quem,armazens,criados,reaproveitados,pulados)"
        " VALUES (?,?,?,?,?,?)",
        (
            erp.now(),
            quem,
            dumps(list(armazens)),
            len(feitos["criados"]),
            len(feitos["reaproveitados"]),
            dumps(feitos["pulados"]),
        ),
    )


def historico(db, limite=50):
    try:
        rows = db.execute(
            "SELECT * FROM armazens_historico ORDER BY id DESC LIMIT ?", (limite,)
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [{**dict(r), "pulados": json.loads(r["pulados"])} for r in rows]


def armazem_novo(erp, novos, *, quem=ATOR_ROBO, prefixo="armazens", carga=False, aviso=None):
    """M-686 item 3: armazém novo em Cadastros › Tag de envio → o registro dele em todo Simples
    ativo e depois em todo kit ativo (exceções do item 2), um número (ou kit) por gravação; no fim,
    o Histórico (quantos e os pulados com motivo) e recarregar:true. Apagar ou renomear: nada."""
    novos = sorted(novos)
    total = {"criados": [], "reaproveitados": [], "pulados": []}
    for fase in ("simples", "kit"):
        with erp.connection() as db:
            cat = Catalogo(db)
            numeros = sorted(g.numero for (k, _), g in cat.grupos.items() if k == (fase == "kit"))
        for numero in numeros:
            chave = f"{prefixo}:{','.join(novos)}:{fase}:{numero}"[:200]
            try:
                with erp.connection() as db:
                    cat = Catalogo(db)
                    grupo = cat.grupos.get((fase == "kit", numero))
                    if grupo is None:
                        continue
                    plano = (plano_kit if fase == "kit" else plano_simples)(cat, grupo, novos)
                    sku = grupo.principal().sku if grupo.principal() else None
                if not sku or not any(i.resultado != "pular" for i in plano):
                    total["pulados"] += [
                        {"registro": i.registro or i.numero, "motivo": i.motivo} for i in plano
                    ]
                    continue
                pedido = {"sku": sku, "tags": novos, "kits": False}
                if carga:
                    pedido["carga"] = True
                r = erp.command(chave, "product.armazens", pedido, quem)
                if aviso:
                    aviso(fase, numero, r)
                for campo in total:
                    total[campo] += r.get(campo, [])
            except ERPError as erro:
                total["pulados"].append({"registro": numero, "motivo": erro.message})
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        registrar(db, erp, quem, novos, total)
        pedir_recarregar(db)
        db.commit()
    log.info(
        "armazém novo %s: %s criados, %s reaproveitados, %s pulados",
        novos,
        len(total["criados"]),
        len(total["reaproveitados"]),
        len(total["pulados"]),
    )
    return total
