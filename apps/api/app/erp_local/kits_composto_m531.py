"""M-531 (06/12/2026) — Estoque › Produtos 2: os kits com "+" no código que estão como Simples viram
Composto. Continua e substitui a M-509 (parada no item 1 pelo formato S e pelas reservas).

PEDIDO DO DONO (06/12/2026): "Tudo que tem o sinal de + no código quer dizer que foi adicionado mais
produtos. Assim, quando também tem um código sequencial em mala, quer dizer que é mais de um
produto." A regra olha o CÓDIGO (nem o nome, nem o formato S de davinci.products). Os 10 do pedido:
6 malas (bNNN.20+a075+bp003+a076) e 4 celulares (dg1029/dg1030 .pi com a003.pi/a004.pi). Outro que
aparecer pela mesma regra (inclusive inativo) é listado; só entra no --gravar com --incluir-outros.

ONDE RODA E POR QUÊ: dentro do contêiner do ERP (davinci-erp_worker-1), como as limpezas M-488…M-491
(limpar_*_m48x.py). O cadastro, o saldo e o Reservado do Produtos 2 vivem no banco SQLite do ERP
(/var/lib/davinci-erp/erp.sqlite3), que só os contêineres do ERP montam, e as ações usadas são
comandos do próprio ERP chamados aqui dentro (LocalERP.execute_in), na mesma transação. O
contêiner da API não tem esse banco. Os pedidos (situação e itens) e o saldo de agora do Bling vêm
da cópia do Bling no DaVinci (davinci.bling_orders, davinci.products), SÓ LEITURA, pelo caminho que
o robô do ERP já usa (bling_mirror.read_local: SET TRANSACTION READ ONLY e rollback).

COMO O RESERVADO É GUARDADO NO ERP: um número por produto Simples e depósito (balances.reserved,
depósito "geral"), sempre junto de um lançamento no razão (movements.reserved_delta; o release
confere que a soma do razão bate com o saldo). Ele NÃO é guardado por pedido: até 03/12 o robô
copiava o Reservado do Bling (davinci.products.reserved_stock) com o comando stock.mirror
("Espelho do Bling"). Com ERP_ESTOQUE_PONTE=0 (03/12/2026) a cópia parou (stock.mirror é
recusado: "mirror_stopped") e nenhum pedido do Bling vira documento do ERP (native_orders não
reserva). Por isso o Reservado de todos os produtos ficou congelado na última cópia (03/12 13:08)
e nenhum comando do ERP o muda: os 2/1/1 de b110.20/b098.20/b055.20 (e dos kits) são essa cópia.
Kit (Composto) não tem Reservado próprio: a tela mostra 0 e o Disponível = menor (Estoque −
Reservado) das peças.

OS PASSOS, um código por vez (malas primeiro), cada código numa transação só (tudo ou nada):
  a) lista por pedido o kit e as peças (pedido, situação, data, tag, item, quantidade);
  b) tira o Reservado do kit ainda Simples          → lançamento só de reserva (ver ESCRITA DIRETA);
  c) Saída do saldo próprio até 0, com a observação da M-509 → comando stock.own.post (Estoque ›
     Saída: Movimentação com o número S, a observação e quem);
  d) Formato Composto com a Estrutura lida do código (1 de cada parte; tamanhos em sequência
     viram uma peça por tamanho) → comando product.to_kit (M-508, o da ficha; histórico da
     Estrutura v0→v1; a leitura do Bling não troca mais as peças);
  e) refaz, nas peças, a reserva de cada pedido EM ABERTO (Em aberto, Em digitação, Enviado
     Etiqueta) cujo item é o código do kit. Uma peça só recebe a parte que falta: o que os pedidos
     em aberto pedem dela menos o que ela já tem reservado (o Reservado congelado pode já cobrir o
     pedido; b110.20 continua 2 e não 3). Nunca a mesma peça duas vezes para o mesmo pedido (a cópia
     guarda cada pedido e peça feitos). Pedido faturado, cancelado ou aguardando cancelamento: não
     refaz, só lista. Pedido com a mala/aparelho sozinho: a reserva fica nele (não é mexida).

PARA O CÓDIGO (e avisa com os números), sem mexer nele, quando:
  * o saldo próprio parece real (kits montados): na última cópia do Bling o Disponível do kit não é
    o menor das peças, ou no Bling de agora (davinci.products) o kit passa do que as peças permitem;
  * houve lançamento feito no ERP no kit depois da cópia (o saldo não é mais a cópia);
  * peça que não existe, inativa, kit ou serviço; o kit é peça de outro kit; saldo não inteiro;
  * o código está excluído. Já Composto: pula (rodar de novo não refaz nada).

ESCRITA DIRETA (só onde o ERP não tem comando), sempre pelo LocalERP.move (o mesmo de todo
comando: saldo + lançamento no razão, com as travas de saldo) dentro de um evento gravado (events,
com quem e o resultado), nunca UPDATE solto no saldo:
  * passo b e passo e (só a reserva): não há comando de reserva sem pedido do ERP com a ponte
    cortada. Evento "m531.reserva". Não aparece na Movimentação (a tela só mostra o que mexe no
    Estoque, como sempre foi com o Reservado copiado); aparece no Reservado.
  * no --desfazer, a volta do Formato (Composto não volta a Simples por comando): products.kind e
    uma versão nova da Estrutura ("M-531 desfeito: volta a Simples"), sem apagar histórico.
Nada vai ao Bling, ao DaVinci, a loja ou a anúncio (a ponte está cortada; o aviso ao DaVinci está
desligado na produção; o preview de estoque dos anúncios só é anotado).

A CÓPIA (--gravar), na tabela kits_composto_copia_m531 do MESMO banco e na mesma transação de cada
código: o antes do produto, dos saldos do kit e das peças, da Estrutura e dos campos próprios; as
chaves de cada passo; o depois. O --desfazer usa só ela.

DESFAZER (--desfazer simula; --desfazer --gravar desfaz), do último código para o primeiro, cada um
numa transação: só desfaz o que está como a M-531 deixou (Composto com a Estrutura dela, sem saldo
próprio, as peças ainda com as reservas que ela pôs); o resto é listado e não é mexido. Tira as
reservas postas nas peças, volta a Simples, dá Entrada da Saída (observação "M-531 desfeito…") e
devolve a reserva do kit.
  DEPOIS DA M-540 (06/12/2026: o Reservado do ERP calculado pelos pedidos, reserva_pedidos_m540.py)
  o desfazer DEIXA DE VALER e é recusado em todos os códigos enquanto a gravação da M-540 não for
  desfeita: a M-540 substitui o Reservado de todos os Simples pela reserva de cada pedido nas peças,
  então devolver a reserva ao código do kit (e dar a Entrada no kit) contaria em dobro com as peças.
  Para desfazer a M-531, desfaça a M-540 antes (reserva_pedidos_m540 --desfazer --gravar): o
  Reservado volta ao de antes dela e o desfazer da M-531 volta a ser coerente. O --GRAVAR (uma
  rodada nova) também para com a M-540 gravada: ele tiraria do código a reserva que é dos pedidos
  (passo b) e poria nas peças por fora do livro da M-540 (passo e), e ela ficaria presa nas peças.

SIMULAR (o padrão): o banco do ERP é aberto SÓ PARA LEITURA (mode=ro e query_only: o próprio SQLite
recusa escrita) e o DaVinci numa transação READ ONLY. Nada é gravado.

Uso, no servidor (o módulo vai na imagem do ERP; antes de refazer o contêiner, mande o arquivo pela
entrada padrão, como abaixo):
    docker exec -i -w /app davinci-erp_worker-1 python3 - \\
        --database /var/lib/davinci-erp/erp.sqlite3 < apps/api/app/erp_local/kits_composto_m531.py
  (com o contêiner refeito: docker exec -w /app davinci-erp_worker-1 python3 -m \\
        app.erp_local.kits_composto_m531 --database /var/lib/davinci-erp/erp.sqlite3 …)
  --gravar               grava (um código por vez, com a cópia antes)
  --desfazer             mostra o que voltaria; com --gravar, desfaz
  --codigo SKU           só este código (repetível; na ordem do pedido)
  --incluir-outros       inclui no --gravar os outros achados pela regra (ainda com as travas)
  --quem NOME            quem aparece na Movimentação e no histórico (padrão "M-531 (equipe)")
  --pedidos-json ARQ     pedidos de um arquivo (lista de {numero,data,situacao,itens}) em vez
                         do DaVinci
  --sem-davinci          não lê o DaVinci: os pedidos da cópia do próprio ERP (30 dias, sem
                         data) e sem o Bling de agora
  --bling-agora-json ARQ saldo do Bling de agora de um arquivo ({sku,disponivel,reservado})
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só leva códigos do próprio cadastro
# do ERP, conferidos por regex e entre aspas, e nomes fixos de tabela.

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

DEPOT = "geral"
PEDIDO_MALAS = (
    "b071.20+a075+bp003+a076",
    "b113.20+a075+bp003+a076",
    "b049.20+a075+bp003+a076",
    "b110.20+a075+bp003+a076",
    "b098.20+a075+bp003+a076",
    "b055.20+a075+bp003+a076",
)
PEDIDO_CELULARES = (
    "dg1030.pi+a004.pi",
    "dg1030.pi+a003.pi",
    "dg1029.pi+a004.pi",
    "dg1029.pi+a003.pi+a004.pi",
)
PEDIDO = PEDIDO_MALAS + PEDIDO_CELULARES
# As situações do Bling (bling_compat): reserva enquanto está nestas; 15 em diante já saiu.
EM_ABERTO = frozenset({"6", "21", "83965"})
A_CANCELAR = frozenset({"83955", "83962"})
CANCELADO = frozenset({"12"})
OBS_SAIDA = "P-507: kit vira Composto; saldo era cópia do estoque das peças"
MOTIVO_TIRAR = "M-531: reserva tirada do kit Simples (vira Composto)"
MOTIVO_PEDIDO = "M-531: reserva do pedido {numero} (kit {sku}, agora Composto)"
MOTIVO_DESFAZER_PEDIDO = "M-531 desfeito: tirada a reserva do pedido {numero} (kit {sku})"
MOTIVO_DESFAZER_KIT = "M-531 desfeito: volta a reserva do kit"
MOTIVO_DESFAZER_FORMATO = "M-531 desfeito: volta a Simples"
OBS_DESFAZER_SAIDA = "M-531 desfeito: volta o saldo de antes ({numero})"
ATOR = "M-531 (equipe)"
EVENTO_RESERVA = "m531.reserva"
EVENTO_FORMATO = "m531.desfazer.formato"
COPIA = "kits_composto_copia_m531"
# M-540 (06/12/2026): a cópia da correção da reserva pelos pedidos (reserva_pedidos.SCHEMA).
COPIA_M540 = "reserva_pedidos_copia_m540"
MOTIVO_M540 = (
    "a reserva pelos pedidos (M-540) foi gravada depois: o desfazer da M-531 deixou de valer "
    "(devolveria a reserva ao código do kit e contaria em dobro com as peças); "
    "desfaça a M-540 antes"
)
MOTIVO_GRAVAR_M540 = (
    "a reserva pelos pedidos (M-540) está gravada: o Reservado de cada código é o dos pedidos, e "
    "a M-531 tiraria a reserva do código e a poria nas peças por fora dela (ficaria presa nas "
    "peças); desfaça a M-540 antes (reserva_pedidos_m540 --desfazer --gravar)"
)
COPIA_SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " rodada TEXT NOT NULL, sku TEXT NOT NULL, feito_em TEXT NOT NULL, quem TEXT NOT NULL,"
    " antes TEXT NOT NULL, passos TEXT NOT NULL, depois TEXT NOT NULL, desfeito_em TEXT,"
    " desfeito TEXT)"
)
# Os lançamentos que são a cópia do Bling (não contam como "lançamento feito no kit").
MOTIVOS_DA_COPIA = frozenset({"Espelho do Bling", "saldo e reserva de abertura"})
# Tamanhos em sequência no código (b020.12.20, b049.8.12.20.24): mais de um produto.
TAMANHOS = re.compile(r"\.\d+\.\d+")
_PARTE_TAMANHOS = re.compile(r"([a-z]+\d+)((?:\.\d+){2,})(\.[a-z]{2,3})?", re.IGNORECASE)
CODIGO_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,119}")
TAGS_PADRAO = (".cd", ".pi", ".ci", ".sp", ".ra", ".sa", ".us")
TAG_SEM = ".cd"  # código sem tag (mala, acessório): a padrão
JANELA_DIAS = 45


class M531Error(RuntimeError):
    """Parou antes de gravar (ou desfez a transação do código): a mensagem vai como veio."""


# --------------------------------------------------------------- números e textos


def _dec(value) -> Decimal:
    try:
        number = Decimal(str(value if value not in (None, "") else "0"))
    except (InvalidOperation, ValueError):
        return Decimal(0)
    return number if number.is_finite() else Decimal(0)


def n(value) -> str:
    """Como a tela: 134.000 → "134"; 2.5 → "2,5"."""
    value = _dec(value)
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f").replace(".", ",")


def _agora() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _data(value) -> str:
    text = str(value or "")
    return f"{text[8:10]}/{text[5:7]}/{text[:4]}" if len(text) >= 10 else "—"


def nome_situacao(situacao) -> str:
    from app.erp_local.bling_compat import SITUATIONS

    try:
        return SITUATIONS.get(int(situacao), str(situacao))
    except (TypeError, ValueError):
        return str(situacao or "—")


def classe(situacao) -> str:
    s = str(situacao)
    if s in EM_ABERTO:
        return "em aberto"
    if s in A_CANCELAR:
        return "a cancelar"
    if s in CANCELADO:
        return "cancelado"
    return "faturado/saiu"


def situacao_pt(situacao) -> str:
    return {"active": "ativo", "inactive": "inativo", "deleted": "excluído"}.get(
        situacao, str(situacao or "—")
    )


def tag_do_codigo(sku: str, tags: Iterable[str] = ()) -> str:
    """A tag do fim do código da 1ª parte ("dg1029.pi+…" → ".pi"); sem tag no código, ".cd"."""
    first = str(sku or "").split("+")[0].strip().lower()
    for tag in sorted(set(tags) | set(TAGS_PADRAO), key=len, reverse=True):
        if tag and len(first) > len(tag) and first.endswith(tag):
            return tag
    return TAG_SEM


def grupo(sku: str) -> str:
    first = str(sku or "").split("+")[0].strip().lower()
    if re.match(r"b\d", first):
        return "Mala"
    if first.startswith("dg"):
        return "Celular"
    return "Outro"


def pela_regra(sku: str) -> bool:
    """A regra do dono: "+" no código ou tamanhos em sequência."""
    return "+" in str(sku or "") or bool(TAMANHOS.search(str(sku or "")))


def pecas_do_codigo(sku: str) -> dict[str, int]:
    """As peças lidas do código: as partes do "+" (como o product.to_kit, M-508) e, numa parte com
    tamanhos em sequência, uma peça por tamanho ("b020.12.20" → b020.12 + b020.20). A repetida
    soma."""
    contadas: dict[str, int] = {}
    for parte in str(sku or "").split("+"):
        parte = parte.strip()
        if not parte:
            continue
        m = _PARTE_TAMANHOS.fullmatch(parte)
        nomes = (
            [f"{m.group(1)}.{t}{m.group(3) or ''}" for t in m.group(2).split(".")[1:]]
            if m
            else [parte]
        )
        for nome in nomes:
            contadas[nome] = contadas.get(nome, 0) + 1
    return contadas


# --------------------------------------------------------------- a leitura


def abrir_leitura(path) -> sqlite3.Connection:
    """O banco do ERP só para leitura: mode=ro (o arquivo é aberto sem escrita) e query_only."""
    from app.erp_local import release

    db = release.connect(path)
    db.execute("PRAGMA query_only=ON")
    if db.execute("PRAGMA query_only").fetchone()[0] != 1:
        db.close()
        raise M531Error("Não consegui abrir o banco só para leitura.")
    tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"erp_local_meta", "products", "balances", "movements"} <= tabelas:
        db.close()
        raise M531Error("Este arquivo não é o banco do ERP.")
    return db


def _tabelas(db) -> set[str]:
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


@dataclass
class Base:
    """O que o roteiro lê do ERP (o mesmo em simular e em gravar)."""

    produtos: dict[str, dict]
    recipes: dict[str, list]
    saldos: dict[str, tuple[Decimal, Decimal]]
    copia: dict[str, tuple[Decimal, Decimal, str]]
    versoes: dict[str, int]
    tags: tuple[str, ...]
    chave: dict[str, str]  # código minúsculo → como está gravado
    situacoes: dict[str, str] = field(default_factory=dict)

    def situacao(self, db, sku):
        if sku not in self.situacoes:
            from app.erp_local import product_details

            self.situacoes[sku] = product_details.details(db, sku)["status"]
        return self.situacoes[sku]

    def gravado(self, sku):
        return self.chave.get(str(sku or "").strip().lower())


def ler_base(db) -> Base:
    from app.erp_local import product_structures, tags_envio

    produtos_, recipes = product_structures.graph(db)
    produtos = {
        sku: {**p, "components": json.loads(p["components"] or "[]")}
        for sku, p in produtos_.items()
    }
    saldos = {
        r["sku"]: (_dec(r["physical"]), _dec(r["reserved"]))
        for r in db.execute("SELECT sku,physical,reserved FROM balances WHERE depot=?", (DEPOT,))
    }
    copia = {}
    if "bling_mirror_stock" in _tabelas(db):
        copia = {
            r["sku"]: (_dec(r["available"]), _dec(r["reserved"]), str(r["updated_at"] or ""))
            for r in db.execute("SELECT sku,available,reserved,updated_at FROM bling_mirror_stock")
        }
    versoes = {
        r["sku"]: int(r["version"])
        for r in db.execute("SELECT sku,version FROM product_structures")
    }
    chave = {}
    for sku in sorted(produtos):
        chave.setdefault(sku.strip().lower(), sku)
    return Base(produtos, recipes, saldos, copia, versoes, tags_envio.lidas(db), chave)


def lancamentos_do_kit(db, sku) -> list[tuple[str, int, Decimal, Decimal]]:
    """Os lançamentos do código no razão, por motivo (menos os da própria M-531)."""
    return [
        (r["reason"], int(r["vezes"]), _dec(r["fis"]), _dec(r["res"]))
        for r in db.execute(
            "SELECT reason,count(*) vezes,sum(CAST(physical_delta AS REAL)) fis,"
            "sum(CAST(reserved_delta AS REAL)) res FROM movements WHERE sku=? AND depot=? "
            "AND operation_key NOT LIKE 'm531:%' GROUP BY reason ORDER BY reason",
            (sku, DEPOT),
        )
    ]


def candidatos(db, base: Base) -> list[str]:
    """Todos os Simples do cadastro (ativos, inativos e excluídos) pela regra do dono."""
    return sorted(
        sku for sku, p in base.produtos.items() if p["kind"] == "simple" and pela_regra(sku)
    )


SQL_PEDIDOS = (
    "SELECT coalesce(json_agg(t ORDER BY t.numero),'[]') FROM (SELECT DISTINCT ON (o.numero)"
    " o.numero::text AS numero, o.data::text AS data, o.situacao::text AS situacao,"
    " o.loja::text AS loja, (SELECT coalesce(json_agg(json_build_object('sku', i->>'codigo',"
    " 'quantidade', i->>'quantidade')), '[]') FROM jsonb_array_elements(CASE WHEN"
    " jsonb_typeof(o.itens)='array' THEN o.itens ELSE '[]'::jsonb END) i) AS itens"
    " FROM davinci.bling_orders o WHERE o.numero IN (SELECT numero FROM davinci.bling_orders"
    " WHERE data >= current_date - {dias} OR situacao IN ('6','21','83965','83955','83962'))"
    " ORDER BY o.numero, o.updated_at DESC NULLS LAST) t"
)
SQL_AGORA = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT DISTINCT ON (lower(sku)) sku,"
    " stock::text AS disponivel, reserved_stock::text AS reservado, updated_at::text AS lido"
    " FROM davinci.products WHERE lower(sku) IN ({lista}) ORDER BY lower(sku),"
    " updated_at DESC NULLS LAST) t"
)


def pedidos_do_davinci(dias=JANELA_DIAS) -> list[dict]:
    """A cópia do Bling no DaVinci, só leitura: os pedidos dos últimos dias e os ainda em aberto
    ou a cancelar de qualquer data (a situação de hoje de cada um)."""
    from app.erp_local.bling_mirror import read_local

    return list(read_local(SQL_PEDIDOS.format(dias=int(dias))) or [])


def pedidos_do_erp(db) -> list[dict]:
    """A cópia de pedidos do próprio ERP (bling_mirror_orders/items: 30 dias, sem a data)."""
    if not {"bling_mirror_orders", "bling_mirror_items"} <= _tabelas(db):
        return []
    return [
        {
            "numero": r["number"],
            "data": None,
            "situacao": r["situation"],
            "loja": None,
            "itens": json.loads(r["items"] or "[]"),
        }
        for r in db.execute(
            "SELECT o.number,o.situation,i.items FROM bling_mirror_orders o "
            "JOIN bling_mirror_items i ON i.store_number=o.store_number"
        )
    ]


def bling_agora_do_davinci(skus: Iterable[str]) -> dict[str, tuple[Decimal, Decimal]]:
    from app.erp_local.bling_mirror import read_local

    codigos = sorted({s.strip().lower() for s in skus if CODIGO_OK.fullmatch(s.strip())})
    if not codigos:
        return {}
    lista = ",".join("'" + c.replace("'", "''") + "'" for c in codigos)
    rows = read_local(SQL_AGORA.format(lista=lista)) or []
    return {
        str(r["sku"]).strip().lower(): (_dec(r["disponivel"]), _dec(r["reservado"])) for r in rows
    }


def _normalizar_pedidos(rows) -> list[dict]:
    out = []
    for r in rows or []:
        itens = []
        for it in r.get("itens") or []:
            sku = str(it.get("sku") or it.get("codigo") or "").strip()
            if sku:
                itens.append(
                    {"sku": sku, "quantidade": _dec(it.get("quantidade", it.get("q"))) or 0}
                )
        out.append(
            {
                "numero": str(r.get("numero") or ""),
                "data": r.get("data"),
                "situacao": str(r.get("situacao") or ""),
                "itens": itens,
            }
        )
    return sorted(out, key=lambda o: (str(o["data"] or ""), len(o["numero"]), o["numero"]))


# --------------------------------------------------------------- o plano


@dataclass
class Peca:
    sku: str  # como gravado; sem cadastro, como no código
    quantidade: Decimal
    existe: bool
    tipo: str
    situacao: str
    fisico: Decimal
    reservado: Decimal
    copia: tuple | None
    agora: tuple | None


@dataclass
class Plano:
    sku: str
    nome: str
    grupo: str
    do_pedido: bool
    tipo: str
    situacao: str
    versao: int
    pecas: list[Peca]
    fisico: Decimal
    reservado: Decimal
    copia: tuple | None
    agora: tuple | None
    lancamentos: list
    parar: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    pular: str = ""
    pedidos_kit: list[dict] = field(default_factory=list)
    novas: list[tuple[str, str, Decimal]] = field(default_factory=list)
    cobertas: list[tuple[str, str, Decimal, str]] = field(default_factory=list)
    pecas_antes: dict[str, Decimal] = field(default_factory=dict)
    pecas_depois: dict[str, Decimal] = field(default_factory=dict)
    disponivel_depois: Decimal | None = None
    converte: bool = False

    @property
    def faz(self) -> bool:
        return not self.parar and not self.pular

    @property
    def estrutura(self) -> str:
        return " + ".join(f"{n(p.quantidade)} {p.sku}" for p in self.pecas) or "—"

    def chave(self) -> tuple:
        """O que tem de estar igual entre a simulação da rodada e a gravação do código: o kit, a
        Estrutura, o Estoque das peças, o Reservado delas antes do código (com o que os códigos
        anteriores da rodada puseram) e as reservas novas."""
        return (
            self.tipo,
            self.versao,
            self.fisico,
            self.reservado,
            tuple((p.sku, p.fisico, self.pecas_antes.get(p.sku)) for p in self.pecas),
            tuple(self.novas),
        )


def _expandir(base: Base, alvos: dict[str, list], sku: str, quantidade: Decimal) -> dict:
    """O item de um pedido como as peças que ele segura: o código convertido pelas peças do
    código; kit do ERP pela estrutura; Simples ele mesmo; código fora do cadastro, pelo "+"."""
    from app.erp_local import product_structures
    from app.erp_local.core import ERPError

    gravado = base.gravado(sku)
    if gravado in alvos:
        return {p: quantidade * q for p, q in alvos[gravado]}
    if gravado:
        produto = base.produtos[gravado]
        if produto["kind"] == "kit":
            try:
                partes = product_structures.expand(base.produtos, base.recipes, gravado)
            except ERPError:
                return {}
            return {p["sku"]: quantidade * _dec(p["quantity"]) for p in partes}
        return {gravado: quantidade} if produto["kind"] == "simple" else {}
    out: dict[str, Decimal] = defaultdict(Decimal)
    for parte, q in pecas_do_codigo(sku).items():
        out[base.gravado(parte) or parte] += quantidade * q
    return dict(out)


def _pecas_do_alvo(base: Base, sku: str) -> list[tuple[str, Decimal]]:
    return [(base.gravado(p) or p, Decimal(q)) for p, q in pecas_do_codigo(sku).items()]


def planejar(
    db,
    base: Base,
    pedidos: list[dict],
    agora: dict[str, tuple] | None,
    codigos: list[str],
    converter: Iterable[str] | None = None,
    feitos: Iterable[tuple[str, str, str]] = (),
) -> list[Plano]:
    """O plano de cada código, na ordem dada. Só os de `converter` (padrão: todos) que passam nas
    travas viram Composto e têm o passo e; as reservas novas de um código contam para o seguinte
    (as peças são as mesmas). `feitos` = (pedido, kit, peça) já refeitos por uma rodada que não foi
    desfeita. Só lê."""
    converter = set(codigos if converter is None else converter)
    feitos = set(feitos)
    planos = []
    for sku in codigos:
        produto = base.produtos[sku]
        fisico, reservado = base.saldos.get(sku, (Decimal(0), Decimal(0)))
        pecas = []
        for parte, q in _pecas_do_alvo(base, sku):
            gravado = base.gravado(parte)
            p = base.produtos.get(gravado) if gravado else None
            pf, pr = base.saldos.get(gravado, (Decimal(0), Decimal(0))) if gravado else (0, 0)
            pecas.append(
                Peca(
                    sku=parte,
                    quantidade=q,
                    existe=bool(p),
                    tipo=p["kind"] if p else "",
                    situacao=base.situacao(db, gravado) if p else "",
                    fisico=_dec(pf),
                    reservado=_dec(pr),
                    copia=base.copia.get(gravado) if gravado else None,
                    agora=agora.get(parte.lower()) if agora is not None else None,
                )
            )
        plano = Plano(
            sku=sku,
            nome=produto["name"],
            grupo=grupo(sku),
            do_pedido=sku in PEDIDO,
            tipo=produto["kind"],
            situacao=base.situacao(db, sku),
            versao=base.versoes.get(sku, 0),
            pecas=pecas,
            fisico=fisico,
            reservado=reservado,
            copia=base.copia.get(sku),
            agora=agora.get(sku.lower()) if agora is not None else None,
            lancamentos=lancamentos_do_kit(db, sku),
        )
        _travas(base, plano, agora is not None)
        plano.converte = plano.faz and sku in converter
        for o in pedidos:
            q = sum(
                (it["quantidade"] for it in o["itens"] if base.gravado(it["sku"]) == sku),
                Decimal(0),
            )
            if q:
                plano.pedidos_kit.append({**o, "quantidade": q})
        planos.append(plano)
    # O que os pedidos em aberto pedem de cada peça hoje, com os códigos desta rodada já como
    # Composto (os que já são kit, pela Estrutura; os que ficam Simples seguram o próprio kit).
    alvos = {p.sku: _pecas_do_alvo(base, p.sku) for p in planos if p.converte}
    precisa: dict[str, Decimal] = defaultdict(Decimal)
    for o in pedidos:
        if o["situacao"] in EM_ABERTO:
            for it in o["itens"]:
                for parte, q in _expandir(base, alvos, it["sku"], it["quantidade"]).items():
                    precisa[parte] += q
    reservado_atual: dict[str, Decimal] = {}
    for plano in planos:
        for p in plano.pecas:
            reservado_atual.setdefault(p.sku, p.reservado)
        plano.pecas_antes = {p.sku: reservado_atual[p.sku] for p in plano.pecas}
        if plano.converte:
            abertos = [o for o in plano.pedidos_kit if o["situacao"] in EM_ABERTO]
            for p in plano.pecas:
                falta = max(Decimal(0), precisa[p.sku] - reservado_atual[p.sku])
                for o in abertos:
                    unidades = o["quantidade"] * p.quantidade
                    if (o["numero"], plano.sku, p.sku) in feitos:
                        plano.cobertas.append((o["numero"], p.sku, unidades, "já refeita antes"))
                        continue
                    pega = min(unidades, falta)
                    if pega > 0:
                        plano.novas.append((o["numero"], p.sku, pega))
                        falta -= pega
                        reservado_atual[p.sku] += pega
                    if unidades - pega > 0:
                        plano.cobertas.append(
                            (o["numero"], p.sku, unidades - pega, "a peça já tem a reserva")
                        )
        plano.pecas_depois = {p.sku: reservado_atual[p.sku] for p in plano.pecas}
    for plano in planos:
        if plano.converte and all(p.existe for p in plano.pecas):
            plano.disponivel_depois = min(
                (p.fisico - reservado_atual[p.sku]) // p.quantidade for p in plano.pecas
            )
    return planos


def _travas(base: Base, plano: Plano, leu_agora: bool) -> None:
    """Por que o código não segue (plano.parar) ou é pulado (plano.pular)."""
    if plano.tipo == "kit":
        plano.pular = "já é Composto"
        return
    if plano.tipo != "simple":
        plano.parar.append("é serviço")
        return
    if plano.situacao == "deleted":
        plano.parar.append("o código está excluído")
    if not plano.pecas:
        plano.parar.append("o código não diz as peças")
    for p in plano.pecas:
        if not p.existe:
            plano.parar.append(f"a peça {p.sku} não existe no cadastro")
        elif p.tipo != "simple":
            plano.parar.append(f"a peça {p.sku} não é Simples ({p.tipo})")
        elif p.situacao != "active":
            plano.parar.append(
                f"a peça {p.sku} está {'inativa' if p.situacao == 'inactive' else 'excluída'}"
            )
    # O comando do ERP (product.to_kit) lê o código só pelo "+": parte com tamanhos em sequência
    # junto de "+" ele pede como peça inteira, exista ela ou não no cadastro (se não existe, recusa
    # "não existe"; se existe, recusa porque a Estrutura daqui a divide por tamanho). Fazer pela
    # ficha, peça por peça.
    from app.erp_local.product_actions import code_parts

    for parte in code_parts(plano.sku):
        if parte not in pecas_do_codigo(plano.sku):
            plano.parar.append(
                f"o comando do ERP pede a peça {parte} inteira (tamanhos junto de +): fazer pela "
                "ficha"
            )
    pais = sorted(
        s for s, parts in base.recipes.items() if any(c["sku"] == plano.sku for c in parts)
    )
    if pais:
        plano.parar.append(f"é peça do kit {pais[0]}")
    if plano.fisico != plano.fisico.to_integral_value():
        plano.parar.append(f"o saldo próprio não é inteiro ({n(plano.fisico)})")
    feitos_aqui = [x for x in plano.lancamentos if x[0] not in MOTIVOS_DA_COPIA]
    if feitos_aqui:
        texto = "; ".join(
            f"{m} ({v}×, Estoque {n(f)}, Reservado {n(r)})" for m, v, f, r in feitos_aqui
        )
        plano.parar.append(f"há lançamento feito no ERP no kit depois da cópia: {texto}")
    # Kits montados de verdade? (1) na última cópia do Bling, o Disponível do kit tem de ser o menor
    # das peças (kit virtual: o Bling calcula pelas peças); (2) no Bling de agora, o kit não pode
    # passar do que as peças têm.
    if plano.copia:
        disp, res, _ = plano.copia
        if plano.fisico != disp + res or plano.reservado != res:
            plano.parar.append(
                f"o saldo do kit no ERP (Estoque {n(plano.fisico)}, Reservado "
                f"{n(plano.reservado)}) não é mais a última cópia do Bling "
                f"({n(disp + res)}, {n(res)})"
            )
        if plano.pecas and all(p.copia for p in plano.pecas):
            menor = min(p.copia[0] // p.quantidade for p in plano.pecas)
            if disp != menor:
                plano.parar.append(
                    f"kits montados? na última cópia do Bling o Disponível do kit é {n(disp)} e o "
                    f"menor das peças é {n(menor)} ("
                    + ", ".join(f"{p.sku} {n(p.copia[0])}" for p in plano.pecas)
                    + ")"
                )
        else:
            plano.avisos.append(
                "sem a cópia do Bling de alguma peça: conferido só pelo Bling de agora"
            )
    else:
        plano.avisos.append("sem a cópia do Bling do kit: conferido só pelo Bling de agora")
    if leu_agora and plano.agora and plano.pecas and all(p.agora for p in plano.pecas):
        disp_k = plano.agora[0]
        cabe = min((p.agora[0] + p.agora[1]) // p.quantidade for p in plano.pecas)
        menor = min(p.agora[0] // p.quantidade for p in plano.pecas)
        if disp_k > cabe:
            plano.parar.append(
                f"kits montados? no Bling agora o kit tem {n(disp_k)} disponíveis e as peças só "
                f"dão {n(cabe)} ("
                + ", ".join(f"{p.sku} {n(p.agora[0])}+{n(p.agora[1])}" for p in plano.pecas)
                + ")"
            )
        elif disp_k != menor:
            plano.avisos.append(
                f"no Bling agora o kit mostra {n(disp_k)} e o menor das peças é {n(menor)} "
                "(dentro do que as peças permitem)"
            )
    elif not plano.copia or not all(p.copia for p in plano.pecas):
        plano.parar.append("sem a cópia do Bling nem o Bling de agora: não dá para conferir")
    elif leu_agora:
        plano.avisos.append("o kit ou uma peça não está no Bling de agora (davinci.products)")
    else:
        plano.avisos.append("o Bling de agora não foi lido (davinci.products)")


# --------------------------------------------------------------- a saída


def imprimir_pedidos(base: Base, planos: list[Plano], pedidos: list[dict], out=None) -> None:
    """Item a): por código, os pedidos do kit e da mala/aparelho sozinho (todos da janela); por
    peça, os pedidos em aberto ou a cancelar que a seguram (por qualquer item)."""
    alvos = {p.sku: [(x.sku, x.quantidade) for x in p.pecas] for p in planos if p.converte}
    print(
        "a) PEDIDOS — do kit e da mala/aparelho sozinho (todas as situações da leitura)", file=out
    )
    for plano in planos:
        principal = plano.pecas[0].sku if plano.pecas else ""
        linhas = []
        for o in pedidos:
            for it in o["itens"]:
                gravado = base.gravado(it["sku"]) or it["sku"]
                if gravado in (plano.sku, principal):
                    linhas.append((o, it))
        print(f"  {plano.sku}:", file=out)
        if not linhas:
            print("    nenhum pedido do kit nem da peça principal sozinha na leitura", file=out)
        for o, it in linhas:
            print("    " + _linha_pedido(o, it, plano.sku), file=out)
    print("", file=out)
    print(
        "a) PEDIDOS — peças: os em aberto (seguram reserva) e a cancelar, por qualquer item",
        file=out,
    )
    pecas = []
    for plano in planos:
        for p in plano.pecas:
            if p.sku not in pecas:
                pecas.append(p.sku)
    for peca in pecas:
        total, linhas, outros = Decimal(0), [], defaultdict(set)
        for o in pedidos:
            for it in o["itens"]:
                q = _expandir(base, alvos, it["sku"], it["quantidade"]).get(peca)
                if not q:
                    continue
                if o["situacao"] not in EM_ABERTO | A_CANCELAR:
                    outros[classe(o["situacao"])].add(o["numero"])
                    continue
                linhas.append((o, it, q))
                if o["situacao"] in EM_ABERTO:
                    total += q
        fis, res = base.saldos.get(base.gravado(peca) or peca, (Decimal(0), Decimal(0)))
        print(
            f"  {peca} ({tag_do_codigo(peca, base.tags)}): Reservado no ERP {n(res)} · pedidos em "
            f"aberto pedem {n(total)} · na leitura também "
            f"{len(outros['faturado/saiu'])} faturados/saíram e {len(outros['cancelado'])} "
            "cancelados (não seguram reserva; não listados)",
            file=out,
        )
        for o, it, q in linhas:
            print("    " + _linha_pedido(o, it, peca, q), file=out)
    print("", file=out)


def _linha_pedido(o, it, peca, q=None) -> str:
    return (
        f"pedido {o['numero']} · {_data(o.get('data'))} · {nome_situacao(o['situacao'])} "
        f"({classe(o['situacao'])}) · tag {tag_do_codigo(peca)} · item {it['sku']} "
        f"x{n(it['quantidade'])}" + (f" · {peca} {n(q)}" if q is not None else "")
    )


def imprimir_plano(plano: Plano, out=None) -> None:
    situacao = situacao_pt(plano.situacao)
    origem = "do pedido" if plano.do_pedido else "FORA do pedido (achado pela regra)"
    print(f"== {plano.sku} — {plano.grupo}, {situacao}, {origem}", file=out)
    print(f"   {plano.nome}", file=out)
    if plano.pular:
        print(f"   PULA: {plano.pular}.", file=out)
        return
    tag = tag_do_codigo(plano.sku)
    print(
        f"   Saldo próprio ({tag}): Estoque {n(plano.fisico)} · Reservado {n(plano.reservado)} · "
        f"Disponível {n(plano.fisico - plano.reservado)}",
        file=out,
    )
    if plano.copia:
        print(
            f"   Última cópia do Bling ({plano.copia[2][:16]}): Disponível {n(plano.copia[0])}, "
            f"Reservado {n(plano.copia[1])}; peças: "
            + ", ".join(
                f"{p.sku} {n(p.copia[0])}/{n(p.copia[1])}" if p.copia else f"{p.sku} —"
                for p in plano.pecas
            ),
            file=out,
        )
    if plano.agora:
        print(
            f"   Bling agora: kit {n(plano.agora[0])}/{n(plano.agora[1])}; peças: "
            + ", ".join(
                f"{p.sku} {n(p.agora[0])}/{n(p.agora[1])}" if p.agora else f"{p.sku} —"
                for p in plano.pecas
            ),
            file=out,
        )
    for aviso in plano.avisos:
        print(f"   aviso: {aviso}", file=out)
    if plano.parar:
        print("   PARA (nada é mexido neste código):", file=out)
        for motivo in plano.parar:
            print(f"     - {motivo}", file=out)
        return
    if not plano.converte:
        print(
            "   Passa nas travas, mas fica fora do --gravar (não está no pedido): use "
            "--incluir-outros ou --codigo.",
            file=out,
        )
        return
    print(
        f"   b) Reservado do kit: {n(plano.reservado)} → 0"
        + ("" if plano.reservado else " (nada a tirar)"),
        file=out,
    )
    if plano.fisico > 0:
        print(f'   c) Saída {n(plano.fisico)} (obs. "{OBS_SAIDA}") → Estoque 0', file=out)
    elif plano.fisico < 0:
        print(f"   c) Entrada {n(-plano.fisico)} (saldo negativo) → Estoque 0", file=out)
    else:
        print("   c) Estoque já 0 (nada a lançar)", file=out)
    versoes = f"v{plano.versao} → v{plano.versao + 1}"
    print(f"   d) Formato Composto, Estrutura {versoes}: {plano.estrutura}", file=out)
    abertos = [o for o in plano.pedidos_kit if o["situacao"] in EM_ABERTO]
    if not plano.pedidos_kit:
        print("   e) nenhum pedido com o kit na leitura: nada a refazer", file=out)
    else:
        print(
            f"   e) pedidos com o kit: {len(plano.pedidos_kit)} ({len(abertos)} em aberto)",
            file=out,
        )
        for o in plano.pedidos_kit:
            if o["situacao"] in EM_ABERTO:
                continue
            print(
                f"      pedido {o['numero']} · {_data(o.get('data'))} · "
                f"{nome_situacao(o['situacao'])} ({classe(o['situacao'])}) · x{n(o['quantidade'])}"
                " → não refaz",
                file=out,
            )
        for numero, peca, q in plano.novas:
            print(f"      pedido {numero}: reserva {n(q)} em {peca}", file=out)
        for numero, peca, q, porque in plano.cobertas:
            print(
                f"      pedido {numero}: {n(q)} de {peca} não reservado de novo ({porque})",
                file=out,
            )
    print(
        "   Reservado das peças: "
        + " · ".join(
            f"{p} {n(plano.pecas_antes[p])}→{n(plano.pecas_depois[p])}" for p in plano.pecas_antes
        ),
        file=out,
    )
    if plano.disponivel_depois is not None:
        print(
            f"   Depois: Composto, sem saldo próprio; Disponível {n(plano.disponivel_depois)} "
            "(menor das peças)",
            file=out,
        )


def imprimir_resumo(planos: list[Plano], out=None) -> None:
    print("", file=out)
    print(
        f"{'código':<30} {'situação':<9} {'Est/Res':>9} {'Saída':>6} {'reservas novas':>15} "
        f"{'Disp. depois':>12}  resultado",
        file=out,
    )
    for p in planos:
        resultado = "pula: " + p.pular if p.pular else "PARA" if p.parar else "converte"
        saida = n(p.fisico) if p.converte else "—"
        novas = n(sum((q for _, _, q in p.novas), Decimal(0)))
        depois = n(p.disponivel_depois) if p.disponivel_depois is not None else "—"
        saldo = n(p.fisico) + "/" + n(p.reservado)
        print(
            f"{p.sku:<30} {situacao_pt(p.situacao):<9} {saldo:>9} {saida:>6} {novas:>15} "
            f"{depois:>12}  {resultado}",
            file=out,
        )


# --------------------------------------------------------------- gravar


def _evento_reserva(erp, db, key, sku, delta: Decimal, motivo: str, quem: str, extra=None):
    """Só a reserva: um evento gravado (quem, o quê, resultado) e o LocalERP.move (saldo e razão,
    com as travas de saldo), como todo comando; o resto que execute_in faz depois de um comando
    (a anotação do preview dos anúncios e o aviso ao DaVinci, desligado na produção)."""
    from app.erp_local.bling_compat import capture_stock_events
    from app.erp_local.channels import capture_stock_changes

    payload = {"sku": sku, "reservado": str(delta), "motivo": motivo, **(extra or {})}
    fingerprint = hashlib.sha256(_dumps([EVENTO_RESERVA, payload, quem]).encode()).hexdigest()
    if db.execute("SELECT 1 FROM events WHERE operation_key=?", (key,)).fetchone():
        raise M531Error(f"A operação {key} já existe: nada foi gravado neste código.")
    db.execute(
        "INSERT INTO events(operation_key,fingerprint,kind,actor,payload,created_at) "
        "VALUES (?,?,?,?,?,?)",
        (key, fingerprint, EVENTO_RESERVA, quem, _dumps(payload), erp.now()),
    )
    erp.move(db, key, sku, DEPOT, Decimal(0), delta, motivo)
    capture_stock_changes(erp, db, key)
    capture_stock_events(erp, db, key)
    resultado = {"sku": sku, "reservado": str(delta), "external_writes": False}
    db.execute("UPDATE events SET result=? WHERE operation_key=?", (_dumps(resultado), key))
    return resultado


def _foto(db, sku, pecas) -> dict:
    """O antes (ou o depois) do que o código muda: produto, saldos do kit e das peças, Estrutura,
    histórico dela e os campos próprios."""
    row = db.execute("SELECT sku,name,kind,components FROM products WHERE sku=?", (sku,)).fetchone()
    estrutura = db.execute(
        "SELECT version,data FROM product_structures WHERE sku=?", (sku,)
    ).fetchone()
    saldos = {}
    for code in [sku, *pecas]:
        b = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (code, DEPOT)
        ).fetchone()
        saldos[code] = [b["physical"], b["reserved"]] if b else None
    try:
        proprios = [
            r[0] for r in db.execute("SELECT field FROM catalog_own_fields WHERE sku=?", (sku,))
        ]
    except sqlite3.OperationalError:
        proprios = []
    return {
        "produto": dict(row) if row else None,
        "estrutura": {"versao": estrutura["version"], "dados": json.loads(estrutura["data"])}
        if estrutura
        else None,
        "historico_estrutura": [
            r[0]
            for r in db.execute(
                "SELECT version FROM product_structure_history WHERE sku=? ORDER BY version", (sku,)
            )
        ],
        "saldos": saldos,
        "campos_proprios": proprios,
    }


def _feitos(db) -> set[tuple[str, str, str]]:
    """(pedido, kit, peça) já refeitos por uma rodada que não foi desfeita."""
    if COPIA not in _tabelas(db):
        return set()
    out = set()
    for sku, passos in db.execute(f"SELECT sku,passos FROM {COPIA} WHERE desfeito_em IS NULL"):
        for e in json.loads(passos).get("e") or []:
            out.add((e["pedido"], sku, e["peca"]))
    return out


def gravar_codigo(erp, plano_lido: Plano, pedidos, agora, todos, converter, rodada, quem) -> dict:
    """Um código, numa transação: confere que está como a simulação da rodada viu, guarda a
    cópia, faz b–e e confere o depois. Qualquer diferença desfaz tudo deste código."""
    from app.erp_local.bling_mirror import stock_lock

    sku = plano_lido.sku
    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if m540_gravada(db):  # gravada entre a simulação e este código: nada muda
                raise M531Error(MOTIVO_GRAVAR_M540)
            db.execute(COPIA_SCHEMA)
            base = ler_base(db)
            # O plano de novo, já com a trava e com a mesma lista da rodada: os códigos já gravados
            # nela agora são Composto (pulam) e as reservas que puseram nas peças já estão no saldo.
            planos = planejar(db, base, pedidos, agora, todos, converter, _feitos(db))
            plano = next(p for p in planos if p.sku == sku)
            if plano.pular or plano.parar or not plano.converte:
                db.rollback()
                return {"sku": sku, "estado": "pulado" if plano.pular else "parado", "plano": plano}
            if plano.chave() != plano_lido.chave():
                db.rollback()
                return {"sku": sku, "estado": "mudou durante a carga (não mexi)", "plano": plano}
            pecas = [p.sku for p in plano.pecas]
            antes = _foto(db, sku, pecas)
            passos: dict = {"b": None, "c": None, "d": None, "e": []}
            if plano.reservado:
                key = f"m531:{rodada}:{sku}:b"
                _evento_reserva(erp, db, key, sku, -plano.reservado, MOTIVO_TIRAR, quem)
                passos["b"] = {"chave": key, "quantidade": str(plano.reservado)}
            if plano.fisico:
                key = f"m531:{rodada}:{sku}:c"
                tipo = "S" if plano.fisico > 0 else "E"
                feito = erp.execute_in(
                    db,
                    key,
                    "stock.own.post",
                    {
                        "sku": sku,
                        "type": tipo,
                        "quantity": int(abs(plano.fisico)),
                        "note": OBS_SAIDA,
                    },
                    quem,
                )
                passos["c"] = {
                    "chave": key,
                    "tipo": tipo,
                    "quantidade": int(abs(plano.fisico)),
                    "numero": feito.get("numero"),
                }
            key = f"m531:{rodada}:{sku}:d"
            componentes = [{"sku": p.sku, "quantity": str(p.quantidade)} for p in plano.pecas]
            erp.execute_in(
                db,
                key,
                "product.to_kit",
                {"sku": sku, "version": plano.versao, "components": componentes},
                quem,
            )
            passos["d"] = {
                "chave": key,
                "versao_antes": plano.versao,
                "versao_depois": plano.versao + 1,
                "pecas": componentes,
            }
            for numero, peca, q in plano.novas:
                key = f"m531:{rodada}:{sku}:e:{numero}:{peca}"
                motivo = MOTIVO_PEDIDO.format(numero=numero, sku=sku)
                _evento_reserva(erp, db, key, peca, q, motivo, quem, {"pedido": numero})
                passos["e"].append(
                    {"chave": key, "pedido": numero, "peca": peca, "quantidade": str(q)}
                )
            depois = _foto(db, sku, pecas)
            _conferir_gravado(plano, antes, depois)
            db.execute(
                f"INSERT INTO {COPIA}(rodada,sku,feito_em,quem,antes,passos,depois) "
                "VALUES (?,?,?,?,?,?,?)",
                (rodada, sku, erp.now(), quem, _dumps(antes), _dumps(passos), _dumps(depois)),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"sku": sku, "estado": "gravado", "plano": plano, "passos": passos}


def _conferir_gravado(plano: Plano, antes: dict, depois: dict) -> None:
    sku = plano.sku
    if depois["produto"]["kind"] != "kit":
        raise M531Error(f"{sku}: não ficou Composto. Nada foi gravado neste código.")
    if not depois["estrutura"] or depois["estrutura"]["versao"] != plano.versao + 1:
        raise M531Error(f"{sku}: a Estrutura não ficou na versão nova. Nada foi gravado.")
    pecas = {c["sku"]: _dec(c["quantity"]) for c in depois["estrutura"]["dados"]["components"]}
    if pecas != {p.sku: p.quantidade for p in plano.pecas}:
        raise M531Error(f"{sku}: a Estrutura não ficou com as peças do código. Nada foi gravado.")
    saldo = depois["saldos"][sku]
    if saldo and (_dec(saldo[0]) or _dec(saldo[1])):
        raise M531Error(f"{sku}: sobrou saldo próprio no kit. Nada foi gravado.")
    somado: dict[str, Decimal] = defaultdict(Decimal)
    for _, peca, q in plano.novas:
        somado[peca] += q
    for p in plano.pecas:
        a = _dec((antes["saldos"][p.sku] or [0, 0])[1])
        d = _dec((depois["saldos"][p.sku] or [0, 0])[1])
        if d - a != somado[p.sku]:
            raise M531Error(
                f"{sku}: o Reservado de {p.sku} não ficou o planejado. Nada foi gravado."
            )
        fa = _dec((antes["saldos"][p.sku] or [0, 0])[0])
        fd = _dec((depois["saldos"][p.sku] or [0, 0])[0])
        if fa != fd:
            raise M531Error(f"{sku}: o Estoque de {p.sku} mudaria. Nada foi gravado.")


# --------------------------------------------------------------- desfazer


def copias_para_desfazer(db, codigos: list[str] | None = None) -> list[dict]:
    """As linhas da cópia ainda não desfeitas, da mais nova para a mais velha (uma por código)."""
    if COPIA not in _tabelas(db):
        return []
    vistos, out = set(), []
    for r in db.execute(f"SELECT * FROM {COPIA} WHERE desfeito_em IS NULL ORDER BY id DESC"):
        if r["sku"] in vistos or (codigos and r["sku"] not in codigos):
            continue
        vistos.add(r["sku"])
        out.append(
            {
                **dict(r),
                "antes": json.loads(r["antes"]),
                "passos": json.loads(r["passos"]),
                "depois": json.loads(r["depois"]),
            }
        )
    return out


def m540_gravada(db) -> bool:
    """Há gravação da M-540 (reserva pelos pedidos) não desfeita: gravada ou pela metade. Banco sem
    a tabela (ERP de antes da M-540, aberto em modo ro): não."""
    return COPIA_M540 in _tabelas(db) and bool(
        db.execute(f"SELECT 1 FROM {COPIA_M540} WHERE estado <> 'desfeita' LIMIT 1").fetchone()
    )


def conferir_desfazer(db, linha: dict) -> list[str]:
    """Por que não dá para desfazer este código (vazio = dá): só o que está como a M-531 deixou.
    Com a M-540 gravada (e não desfeita), nunca: o Reservado é dela (MOTIVO_M540)."""
    if m540_gravada(db):
        return [MOTIVO_M540]
    sku, passos = linha["sku"], linha["passos"]
    motivos = []
    row = db.execute("SELECT kind FROM products WHERE sku=?", (sku,)).fetchone()
    if not row:
        return [f"{sku} não existe mais (código trocado?)"]
    if row["kind"] != "kit":
        motivos.append("não está mais Composto")
    estrutura = db.execute(
        "SELECT version,data FROM product_structures WHERE sku=?", (sku,)
    ).fetchone()
    if not estrutura or estrutura["version"] != passos["d"]["versao_depois"]:
        motivos.append("a Estrutura mudou depois da M-531")
    b = db.execute(
        "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (sku, DEPOT)
    ).fetchone()
    if b and (_dec(b["physical"]) or _dec(b["reserved"])):
        motivos.append("o kit tem saldo próprio de novo")
    if passos["c"] and passos["c"]["tipo"] != "S":
        # A Saída do Estoque nunca deixa o saldo negativo: o de antes não volta por ela.
        motivos.append(
            f"o saldo de antes era negativo (-{passos['c']['quantidade']}) e a Saída do Estoque "
            "não deixa saldo negativo"
        )
    somado: dict[str, Decimal] = defaultdict(Decimal)
    for e in passos["e"]:
        somado[e["peca"]] += _dec(e["quantidade"])
    for peca, q in somado.items():
        r = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (peca, DEPOT)
        ).fetchone()
        if not r or _dec(r["reserved"]) < q:
            motivos.append(f"a peça {peca} não tem mais as {n(q)} reservadas pela M-531")
    return motivos


def desfazer_codigo(erp, linha: dict, rodada: str, quem: str) -> dict:
    from app.erp_local.bling_mirror import stock_lock
    from app.erp_local.channels import capture_stock_changes

    sku, passos, antes = linha["sku"], linha["passos"], linha["antes"]
    feito: dict = {"e": [], "d": None, "c": None, "b": None}
    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            motivos = conferir_desfazer(db, linha)
            if motivos:
                db.rollback()
                return {"sku": sku, "estado": "não desfeito", "motivos": motivos}
            pecas = sorted({e["peca"] for e in passos["e"]})
            reservado_inicio = {
                p: _dec(
                    (
                        db.execute(
                            "SELECT reserved FROM balances WHERE sku=? AND depot=?", (p, DEPOT)
                        ).fetchone()
                        or ["0"]
                    )[0]
                )
                for p in pecas
            }
            # e⁻ as reservas postas nas peças
            for e in passos["e"]:
                key = f"m531:{rodada}:{sku}:desfazer:e:{e['pedido']}:{e['peca']}"
                motivo = MOTIVO_DESFAZER_PEDIDO.format(numero=e["pedido"], sku=sku)
                _evento_reserva(
                    erp,
                    db,
                    key,
                    e["peca"],
                    -_dec(e["quantidade"]),
                    motivo,
                    quem,
                    {"pedido": e["pedido"]},
                )
                feito["e"].append(key)
            # d⁻ volta a Simples: o ERP não tem comando (Composto não volta a Simples). Escrita
            # direta: products e uma versão nova da Estrutura (o histórico fica inteiro).
            key = f"m531:{rodada}:{sku}:desfazer:d"
            momento = erp.now()
            payload = {"sku": sku, "motivo": MOTIVO_DESFAZER_FORMATO}
            db.execute(
                "INSERT INTO events(operation_key,fingerprint,kind,actor,payload,created_at,"
                "result) VALUES (?,?,?,?,?,?,?)",
                (
                    key,
                    hashlib.sha256(_dumps([EVENTO_FORMATO, payload, quem]).encode()).hexdigest(),
                    EVENTO_FORMATO,
                    quem,
                    _dumps(payload),
                    momento,
                    _dumps({"sku": sku, "kind": "simple", "external_writes": False}),
                ),
            )
            produto = antes["produto"]
            db.execute(
                "UPDATE products SET kind='simple',components=? WHERE sku=?",
                (produto["components"] or "[]", sku),
            )
            atual = db.execute(
                "SELECT version FROM product_structures WHERE sku=?", (sku,)
            ).fetchone()[0]
            versao = int(atual) + 1
            valor = {
                "mode": "physical",
                "components": [],
                "expanded": [],
                "reason": MOTIVO_DESFAZER_FORMATO,
                "actor": quem,
                "updated_at": momento,
                "cause_sku": sku,
            }
            db.execute(
                "UPDATE product_structures SET version=?,data=? WHERE sku=?",
                (versao, _dumps(valor), sku),
            )
            db.execute(
                "INSERT INTO product_structure_history VALUES (?,?,?,?,?)",
                (sku, versao, _dumps({"version": versao, **valor}), key, momento),
            )
            if "structure" not in (antes.get("campos_proprios") or []):
                try:
                    db.execute(
                        "DELETE FROM catalog_own_fields WHERE sku=? AND field='structure'", (sku,)
                    )
                except sqlite3.OperationalError:
                    pass
            capture_stock_changes(erp, db, key, changed_skus={sku})
            feito["d"] = key
            # c⁻ o saldo de antes, pelo comando do Estoque (Entrada da Saída)
            if passos["c"]:
                key = f"m531:{rodada}:{sku}:desfazer:c"
                c = passos["c"]
                erp.execute_in(
                    db,
                    key,
                    "stock.own.post",
                    {
                        "sku": sku,
                        "type": "E" if c["tipo"] == "S" else "S",
                        "quantity": int(c["quantidade"]),
                        "note": OBS_DESFAZER_SAIDA.format(numero=c.get("numero") or "M-531"),
                    },
                    quem,
                )
                feito["c"] = key
            # b⁻ a reserva do kit
            if passos["b"]:
                key = f"m531:{rodada}:{sku}:desfazer:b"
                _evento_reserva(
                    erp, db, key, sku, _dec(passos["b"]["quantidade"]), MOTIVO_DESFAZER_KIT, quem
                )
                feito["b"] = key
            # confere: o kit como antes, as peças sem as reservas da M-531
            kind = db.execute("SELECT kind FROM products WHERE sku=?", (sku,)).fetchone()[0]
            if kind != "simple":
                raise M531Error(f"{sku}: não voltou a Simples. Nada foi desfeito.")
            b = db.execute(
                "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?", (sku, DEPOT)
            ).fetchone()
            esperado = antes["saldos"][sku] or ["0", "0"]
            if (_dec(b["physical"]), _dec(b["reserved"])) != (
                _dec(esperado[0]),
                _dec(esperado[1]),
            ):
                raise M531Error(f"{sku}: o saldo não voltou ao de antes. Nada foi desfeito.")
            somado: dict[str, Decimal] = defaultdict(Decimal)
            for e in passos["e"]:
                somado[e["peca"]] += _dec(e["quantidade"])
            for p in pecas:
                agora_res = _dec(
                    db.execute(
                        "SELECT reserved FROM balances WHERE sku=? AND depot=?", (p, DEPOT)
                    ).fetchone()[0]
                )
                if agora_res != reservado_inicio[p] - somado[p]:
                    raise M531Error(f"{sku}: o Reservado de {p} não voltou. Nada foi desfeito.")
            db.execute(
                f"UPDATE {COPIA} SET desfeito_em=?,desfeito=? WHERE id=?",
                (erp.now(), _dumps({"rodada": rodada, "quem": quem, **feito}), linha["id"]),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"sku": sku, "estado": "desfeito", "chaves": feito}


# --------------------------------------------------------------- a rodada


def _codigos(base: Base, achados: list[str], pedidos_cli, incluir_outros: bool) -> list[str]:
    ordem = [s for s in PEDIDO if s in base.produtos] + [s for s in achados if s not in PEDIDO]
    if pedidos_cli:
        escolhidos = []
        for typed in pedidos_cli:
            gravado = base.gravado(typed)
            if not gravado or gravado not in ordem:
                raise M531Error(
                    f"{typed} não é um dos códigos da M-531 (Simples com + ou tamanhos)."
                )
            escolhidos.append(gravado)
        return [s for s in ordem if s in escolhidos]
    return ordem if incluir_outros else [s for s in ordem if s in PEDIDO]


def _ler_entrada(args, db, base, todos):
    from app.erp_local.core import ERPError

    if args.pedidos_json:
        pedidos = json.loads(Path(args.pedidos_json).read_text(encoding="utf-8"))
        fonte = f"arquivo {args.pedidos_json}"
    elif args.sem_davinci:
        pedidos, fonte = pedidos_do_erp(db), "cópia de pedidos do próprio ERP (30 dias, sem data)"
    else:
        try:
            pedidos = pedidos_do_davinci()
            fonte = f"DaVinci (davinci.bling_orders, só leitura: {JANELA_DIAS} dias + em aberto)"
        except ERPError:
            if args.gravar:
                raise M531Error(
                    "Não li os pedidos do DaVinci: nada foi gravado. Rode de novo (ou use "
                    "--sem-davinci para a cópia de pedidos do próprio ERP)."
                ) from None
            pedidos = pedidos_do_erp(db)
            fonte = "ATENÇÃO: o DaVinci não respondeu; cópia de pedidos do próprio ERP (30 dias)"
    if args.bling_agora_json:
        rows = json.loads(Path(args.bling_agora_json).read_text(encoding="utf-8"))
        agora = {
            str(r["sku"]).strip().lower(): (_dec(r["disponivel"]), _dec(r["reservado"]))
            for r in rows
        }
    elif args.sem_davinci:
        agora = None
    else:
        skus = set(todos)
        for sku in todos:
            skus |= {base.gravado(p) or p for p in pecas_do_codigo(sku)}
        try:
            agora = bling_agora_do_davinci(skus)
        except ERPError:
            if args.gravar:
                raise M531Error("Não li o saldo do Bling de agora: nada foi gravado.") from None
            agora = None
    return _normalizar_pedidos(pedidos), agora, fonte


def _argumentos(argv=None):
    p = argparse.ArgumentParser(
        description="M-531: kits com + no código que estão Simples viram Composto (simula)"
    )
    p.add_argument("--database", required=True, type=Path)
    p.add_argument("--gravar", action="store_true", help="grava (um código por vez, com a cópia)")
    p.add_argument("--desfazer", action="store_true", help="desfaz pela cópia (com --gravar)")
    p.add_argument("--codigo", action="append", default=[], help="só este código (repetível)")
    p.add_argument("--incluir-outros", action="store_true", help="inclui os achados fora do pedido")
    p.add_argument("--quem", default=ATOR, help="quem aparece na Movimentação e no histórico")
    p.add_argument("--pedidos-json", help="pedidos de um arquivo, em vez do DaVinci")
    p.add_argument("--bling-agora-json", help="saldo do Bling de agora de um arquivo")
    p.add_argument("--sem-davinci", action="store_true", help="não lê o DaVinci")
    return p.parse_args(argv)


def _imprimir_desfazer(db, linhas, gravar, out=None) -> None:
    print("M-531 — DESFAZER" + ("" if gravar else " (simulação)"), file=out)
    if not linhas:
        print("Nada a desfazer: nenhuma linha da cópia sem desfazer.", file=out)
    for linha in linhas:
        motivos = conferir_desfazer(db, linha)
        passos = linha["passos"]
        print(
            f"== {linha['sku']} (rodada {linha['rodada']}, {linha['feito_em'][:16]}): "
            + ("NÃO dá: " + "; ".join(motivos) if motivos else "volta"),
            file=out,
        )
        if motivos:
            continue
        for e in passos["e"]:
            print(
                f"   tira {n(e['quantidade'])} reservado de {e['peca']} (pedido {e['pedido']})",
                file=out,
            )
        print(f"   volta a Simples (Estrutura v{passos['d']['versao_depois'] + 1})", file=out)
        if passos["c"]:
            print(
                f"   Entrada {passos['c']['quantidade']} (desfaz {passos['c'].get('numero')})",
                file=out,
            )
        if passos["b"]:
            print(f"   reserva do kit volta: {n(passos['b']['quantidade'])}", file=out)


def rodar(args, out=None) -> int:
    from app.erp_local.core import text

    quem = text(args.quem, "quem", 120)
    db = abrir_leitura(args.database)
    try:
        db.execute("BEGIN")
        base = ler_base(db)
        achados = candidatos(db, base)
        m540 = m540_gravada(db)
        if args.desfazer:
            escolhidos = [base.gravado(c) or c for c in args.codigo]
            linhas = copias_para_desfazer(db, escolhidos or None)
            _imprimir_desfazer(db, linhas, args.gravar, out)
        else:
            todos = _codigos(base, achados, args.codigo, True)
            converter = set(_codigos(base, achados, args.codigo, args.incluir_outros))
            pedidos, agora, fonte = _ler_entrada(args, db, base, todos)
            planos = planejar(db, base, pedidos, agora, todos, converter, _feitos(db))
            print(
                f"M-531 — {len(achados)} Simples pela regra do dono (+ ou tamanhos em sequência), "
                "no cadastro inteiro (ativos, inativos e excluídos):",
                file=out,
            )
            for sku in achados:
                print(
                    f"  {sku} · {situacao_pt(base.situacao(db, sku))} · "
                    + ("do pedido" if sku in PEDIDO else "FORA do pedido")
                    + f" · {base.produtos[sku]['name']}",
                    file=out,
                )
            print(f"Pedidos lidos de: {fonte} ({len(pedidos)} pedidos)", file=out)
            print(
                "Bling de agora: "
                + ("não lido" if agora is None else f"{len(agora)} códigos lidos"),
                file=out,
            )
            print("", file=out)
            imprimir_pedidos(base, planos, pedidos, out)
            for plano in planos:
                imprimir_plano(plano, out)
            imprimir_resumo(planos, out)
            if m540:
                print("", file=out)
                print(f"AVISO: o --gravar para: {MOTIVO_GRAVAR_M540}.", file=out)
    finally:
        db.close()
    if args.gravar and not args.desfazer and m540:
        print("", file=out)
        print(f"Parei: {MOTIVO_GRAVAR_M540}. Nada foi gravado.", file=out)
        return 1
    if not args.gravar:
        print("", file=out)
        print("SIMULAÇÃO: nada foi gravado. Para gravar, rode de novo com --gravar.", file=out)
        return 0
    # ---- gravar (ou desfazer): só aqui o banco é aberto para escrita
    from app.erp_local.core import ERPError, LocalERP

    path = Path(args.database).resolve(strict=True)  # nunca cria um banco novo
    erp = LocalERP(path)
    # A rodada entra em todas as chaves: nunca repete (duas no mesmo segundo, ou gravar de novo
    # depois de um desfazer), senão o ERP devolveria o resultado antigo sem lançar.
    rodada = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:6]
    print("", file=out)
    if args.desfazer:
        print(f"DESFAZENDO (rodada {rodada}, quem: {quem})", file=out)
        for linha in linhas:
            try:
                r = desfazer_codigo(erp, linha, rodada, quem)
            except (M531Error, ERPError, sqlite3.Error) as error:
                _parou_no_codigo(linha["sku"], error, "DESFEITO", out)
                return 1
            print(
                f"{r['sku']}: {r['estado'].upper()}"
                + (" — " + "; ".join(r.get("motivos") or []) if r.get("motivos") else ""),
                file=out,
            )
        return 0
    print(f"GRAVANDO (rodada {rodada}, quem: {quem})", file=out)
    for plano in planos:
        if plano.sku not in converter:
            continue
        if not plano.converte:
            estado = "pulado — " + plano.pular if plano.pular else "PARADO"
            print(f"{plano.sku}: {estado}", file=out)
            for motivo in plano.parar:
                print(f"   - {motivo}", file=out)
            continue
        try:
            r = gravar_codigo(erp, plano, pedidos, agora, todos, converter, rodada, quem)
        except (M531Error, ERPError, sqlite3.Error) as error:
            _parou_no_codigo(plano.sku, error, "GRAVADO", out)
            print(
                f"A cópia dos códigos já gravados está na tabela {COPIA} do banco {path}.", file=out
            )
            return 1
        estado = r["estado"]
        print(f"{plano.sku}: {estado.upper()}", file=out)
        if estado == "gravado":
            passos = r["passos"]
            if passos["b"]:
                print(f"   reserva do kit tirada: {n(passos['b']['quantidade'])}", file=out)
            if passos["c"]:
                print(
                    f"   {'Saída' if passos['c']['tipo'] == 'S' else 'Entrada'} "
                    f"{passos['c']['numero']} de {passos['c']['quantidade']}",
                    file=out,
                )
            print(f"   Estrutura v{passos['d']['versao_depois']}: {r['plano'].estrutura}", file=out)
            for e in passos["e"]:
                print(
                    f"   reserva {n(e['quantidade'])} em {e['peca']} (pedido {e['pedido']})",
                    file=out,
                )
        else:
            for motivo in r["plano"].parar:
                print(f"   - {motivo}", file=out)
    print(f"A cópia está na tabela {COPIA} do banco {path}.", file=out)
    return 0


def _parou_no_codigo(sku, error, feito, out=None) -> None:
    """O ERP recusou (ou o banco falhou) no meio de um código: a transação dele voltou inteira; os
    códigos de antes ficam como ficaram e os de depois não são tentados."""
    print(f"{sku}: NÃO {feito} — {getattr(error, 'message', None) or error}", file=out)
    print(
        "   Nada deste código mudou (voltou inteiro). Os de antes ficam; parei aqui. Rode de novo "
        "depois de ver o motivo: o que já foi feito é pulado.",
        file=out,
    )


def main(argv=None) -> int:
    from app.erp_local.core import ERPError

    args = _argumentos(argv)
    try:
        return rodar(args)
    except (M531Error, ERPError, FileNotFoundError, sqlite3.Error) as error:
        print(f"Parei: {getattr(error, 'message', None) or error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
