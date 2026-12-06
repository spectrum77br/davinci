"""M-534 (06/12/2026) — Estoque › Produtos 2: o Uranyx C17 dividido em 6.9 e 6.52 polegadas.

PEDIDO DO DONO (06/12/2026, Prévia 105): "O produto foi dividido em 2 modelos. Um modelo com 6,9
polegadas [...] e outro modelo com 6,52 polegadas. O restante continua exatamente igual. [...] O
preço de custo do mesmo é igual para os dois." Pares por cor (6.9 → 6.52): dg106 Azul → dg118,
dg107 Laranja → dg116, dg108 Prata → dg117. Cada número tem dois códigos no Produtos 2 (.ci e .sp)
e 8 kits por cor (Kit 1 a 8: +a001, +a003, +a004, +a003+a004, +a004+a019, +a003+a019, +a020,
+a003+a019+a020): 3 aparelhos + 24 kits de cada lado = 54 códigos de cada lado.

O QUE FAZ, nesta ordem (os passos do pedido):
  1) CONFERE e PARA com os números se não bater: os 54 códigos do 6.9 existem ativos no Produtos 2,
     com o nome de hoje ("Uranyx C17 16.128 - Cor…") e as peças do código; os 54 do 6.52 ainda não
     existem; o dg108.ci tem 199 ou mais disponíveis e a reserva dele cabe no que sobra depois da
     Saída; no Bling (a cópia que o DaVinci já tem, davinci.products — SÓ LEITURA, nenhuma chamada
     ao Bling) os dg116/dg117/dg118 existem com o nome 6.52, e o número do Bling de cada código
     novo não está em outro produto do Produtos 2. O saldo de hoje comparado com o do pedido
     (146/181/291, 3/5/5, reservado 0) e o dg117.ci com 199 no Bling são AVISOS com os números.
  2) RENOMEIA os 54 códigos do 6.9: só o começo do nome ("Uranyx C17 16.128" → "Uranyx C17 6.9\"
     16.128"); comando product.update (o Salvar da ficha: versão nova da ficha, histórico).
  3/4) CRIA os 54 códigos do 6.52 copiando o 6.9 equivalente: product_actions.clone, a mesma cópia
     que o Incluir › Copiar produto do Estoque usa (nome, Simples/Composto, custo, unidade, medidas,
     Descrição curta, Categoria, ficha fiscal com o NCM, fornecedores; SEM EAN/GTIN; ativo). O kit
     nasce com a Estrutura do kit 6.9 trocando só o aparelho (dg118.ci+a003.ci = 1 dg118.ci + 1
     a003.ci). O NÚMERO DO BLING é o do produto de mesmo código na cópia do Bling (catalog_origin,
     como a carga do Bling gravava; o aparelho com o saldo "conhecido", o kit "derivado" das peças:
     nenhuma marca trava a Entrada nem a venda). Kit sem produto no Bling fica sem número (listado).
  5) ESTOQUE, com a observação "C17 dividido 6.9/6.52 (dono 06/12)": Saída de 199 do dg108.ci e
     Entrada de 199 no dg117.ci (comando stock.own.post: o mesmo da Entrada/Saída do Estoque, com o
     número E/S na Movimentação e quem fez). dg116 e dg118 ficam com 0.
  6) IMPRIME a lista antes/depois: código, nome, saldo por tag (.ci e .sp) e custo dos 6 aparelhos
     e dos 48 kits.
  E no DaVinci (regras do produto por número, sku_base): copia do número 6.9 para o 6.52 a linha
  de produto_regras inteira MENOS o EAN (Compras, Vendas, Garantia, NCM, DUIMP padrão, Cor,
  Categoria de venda, Centro de custo, Composição, Produto modelo, medidas do anúncio, prioridade…),
  a Condição (produto_regra_condicoes) e, nos 3 aparelhos, o Certificado (a coluna SKU da
  Certificações, financeiro_suprimento_skus: o mesmo certificado, com modelo, número e validade; o
  kit herda o do aparelho) ou a escolha "sem certificado". Cada número vai ao Histórico como
  "Sistema" com o motivo da M-534.

TELA COMPRAS (a Importação) MUDA, por consequência do Compras copiado (o pedido manda copiar):
services/importacao_estoque.sincronizar_linhas (M-270/M-519, ligado na produção) cria SOZINHA,
na próxima vez que alguém abre a tela Compras, a linha de todo número com Compras = Sim, Simples,
ativo e do centro do departamento. Os 6.52 já estão na cópia do Bling (dg116/dg117/dg118, Celular);
com o Compras = Sim do 6.9, cada aparelho 6.52 ganha a linha dele (nome e custo da cópia do Bling).
A simulação lista essas linhas (`prever_compras`: a mesma regra, `importacao_estoque.planejar`,
com o Compras e o Centro de custo que o 6.52 terá depois do --gravar). As linhas do 6.9 não mudam.

NÃO MUDA: Bling (nada é chamado), vínculo com o Bling, anúncios e vínculos de anúncio, as linhas da
tela Vendas (pricing_products; nenhuma linha nova nasce: os números 6.52 ficam sem linha e isso é
informado), as linhas que já existem na tela Compras, outros produtos. O EAN do 6.9 (digitado no
DaVinci e o da linha) não muda.

ONDE RODA: dentro do contêiner do ERP (davinci-erp_worker-1), como a M-531: o cadastro e o saldo do
Produtos 2 vivem no SQLite do ERP, que só os contêineres do ERP montam; os comandos são os do
próprio ERP (LocalERP.execute_in), numa transação só. O DaVinci é lido e gravado pela mesma
conexão que o robô do ERP já usa (app.db, o banco davinci).

GRAVAR (--gravar): primeiro o ERP, numa transação (tudo ou nada), com a CÓPIA na tabela
c17_copia_m534 do mesmo banco (o antes e o depois dos 108 códigos e as chaves de cada passo);
depois o DaVinci, numa transação, com a cópia na tabela produto_regras_backup_m534_<AAAAMMDD> (cada
linha criada) e a marca `c17_m534` em produto_regras_cargas. Cada parte já gravada é pulada: rodar
--gravar de novo só completa o que faltou.

DESFAZER (--desfazer simula; --desfazer --gravar desfaz), pelas cópias: no ERP, Saída de 199 do
dg117.ci e Entrada de 199 no dg108.ci (observação "M-534 desfeito…"), os 54 códigos 6.52 vão para
Excluído (product.delete, o Excluir da tela: o histórico fica) e os nomes do 6.9 voltam (o que
alguém mudou depois fica e é listado); PARA se o dg117.ci já não tem os 199 ou se houve lançamento
nos códigos novos. PARA TAMBÉM, com o motivo, se o dg117.ci, o dg108.ci ou um código criado pela
M-534 tem reserva de pedido aberto pela M-540 (06/12/2026, o Reservado calculado pelos pedidos:
reserva_pedidos_m540.py): a Saída é recusada acima do Disponível e o Excluir recusa produto com
reservado; desfaça a M-540 antes ou espere esses pedidos saírem. No DaVinci, apaga as linhas que a
M-534 criou se ainda estão como ela deixou
(as mexidas depois ficam e são listadas) e tira a marca. As linhas da tela Compras que nasceram
do Compras copiado NÃO são apagadas (regra da M-519: nada sai de import_products): com o Compras
do 6.52 de volta a Não (sem regra), elas saem da tela e da contagem — com quantidade em lote
aberto, ficam até o lote fechar. A simulação do --desfazer lista as que existem.

SIMULAR (o padrão): o ERP é aberto SÓ PARA LEITURA (mode=ro e query_only) e o DaVinci numa
transação READ ONLY. Nada é gravado.

Uso, do Mac, na pasta do repositório (o arquivo não precisa estar na imagem: vai pela entrada
padrão; o contêiner do ERP já tem todo o resto):
    ssh -i ~/.ssh/coolify root@46.225.188.20 'docker exec -i -w /app davinci-erp_worker-1 \\
        python3 - --database /var/lib/davinci-erp/erp.sqlite3' \\
        < apps/api/app/erp_local/c17_dividido_m534.py
  (os argumentos abaixo vão depois do --database, dentro das aspas)
  --gravar            grava (ERP e DaVinci; a parte já gravada é pulada)
  --desfazer          mostra o que voltaria; com --gravar, desfaz
  --so-erp            só o ERP (com --gravar)
  --so-davinci        só o DaVinci (com --gravar)
  --quem NOME         quem aparece na Movimentação e no histórico (padrão "M-534 (equipe)")
  --davinci-json ARQ  o que o DaVinci tem, de um arquivo (testes); o DaVinci não é gravado
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só leva nomes fixos de tabela e de
# coluna (lidos do information_schema), nunca dado de pessoa.

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

DEPOT = "geral"
# (6.9, 6.52, cor) — a ordem da resposta.
PARES = (("dg106", "dg118", "Azul"), ("dg107", "dg116", "Laranja"), ("dg108", "dg117", "Prata"))
TAGS = (".ci", ".sp")
# Kit 1 a 8, na ordem do pedido; as peças na ordem do código de hoje.
KITS = ("a001", "a003", "a004", "a003+a004", "a004+a019", "a003+a019", "a020", "a003+a019+a020")
NOME_ANTES = "Uranyx C17 16.128"
NOME_69 = 'Uranyx C17 6.9" 16.128'
NOME_652 = 'Uranyx C17 6.52" 16.128'
# O Excel do Produtos 2 de 05/12 16:50 (o "HOJE" do pedido): Estoque de cada código; reservado 0.
HOJE = {
    "dg106.ci": 146,
    "dg107.ci": 181,
    "dg108.ci": 291,
    "dg106.sp": 3,
    "dg107.sp": 5,
    "dg108.sp": 5,
}
CUSTO = Decimal("635")
SAIDA_DE, ENTRADA_EM, QUANTIDADE = "dg108.ci", "dg117.ci", 199
BLING_ENTRADA = 199  # o que o dono viu no Bling no dg117.ci
OBS = "C17 dividido 6.9/6.52 (dono 06/12)"
OBS_DESFAZER = "M-534 desfeito: o C17 6.52 Prata volta para o dg108.ci"
ATOR = "M-534 (equipe)"
EVENTO_COPIAR = "m534.copiar"
COPIA = "c17_copia_m534"
# Os departamentos da tela Compras (import_products.categoria), como a tela os mostra.
DEPTO = {"celular": "Celular", "eletro": "Eletro", "mala": "Mala"}
COPIA_SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {COPIA} (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " rodada TEXT NOT NULL, feito_em TEXT NOT NULL, quem TEXT NOT NULL, antes TEXT NOT NULL,"
    " passos TEXT NOT NULL, depois TEXT NOT NULL, desfeito_em TEXT, desfeito TEXT)"
)
# DaVinci: a marca da carga gravada (produto_regras_cargas) e a cópia das linhas criadas.
CARGA = "c17_m534"
PREFIXO = "produto_regras_backup_m534_"
ACAO = "M-534: C17 6.52 copiado do 6.9"
ACAO_DESFAZER = "M-534 desfeito: C17 6.52"
# As colunas de produto_regras que não são copiadas (a chave, o EAN e quem/quando).
NAO_COPIA = ("sku_base", "ean", "atualizado_por", "atualizado_em")


class M534Error(RuntimeError):
    """Parou sem gravar (ou desfez a transação): a mensagem vai como veio."""


# --------------------------------------------------------------- números e textos


def _dec(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def n(value) -> str:
    """3.000 → "3"; 639.5000 → "639,5"; None → "—"."""
    number = _dec(value)
    if number is None:
        return "—"
    if number == number.to_integral_value():
        return str(int(number))
    return format(number.normalize(), "f").replace(".", ",")


def reais(value) -> str:
    number = _dec(value)
    if number is None:
        return "—"
    inteiro, _, cents = f"{number.quantize(Decimal('0.01')):,.2f}".partition(".")
    return inteiro.replace(",", ".") + "," + cents


def _num(value) -> str | None:
    """Decimal("291.000") → "291" (o saldo guardado vem com as casas da unidade)."""
    number = _dec(value)
    return None if number is None else format(number.normalize(), "f")


def _dumps(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


@dataclass(frozen=True)
class Par:
    """Um número do 6.9 (sku_base: dg106, dg106+a003) e o do 6.52 que nasce dele."""

    aparelho_velho: str
    aparelho_novo: str
    cor: str
    acessorios: tuple[str, ...] = ()
    kit_n: int = 0  # 0 = o aparelho; 1..8 = Kit 1..8

    @property
    def kit(self) -> bool:
        return bool(self.acessorios)

    @property
    def velho(self) -> str:
        return "+".join([self.aparelho_velho, *self.acessorios])

    @property
    def novo(self) -> str:
        return "+".join([self.aparelho_novo, *self.acessorios])

    def codigo(self, tag: str, *, novo: bool = False) -> str:
        aparelho = (self.aparelho_novo if novo else self.aparelho_velho) + tag
        return "+".join([aparelho, *(a + tag for a in self.acessorios)])

    def pecas(self, tag: str, *, novo: bool = False) -> dict[str, Decimal]:
        aparelho = (self.aparelho_novo if novo else self.aparelho_velho) + tag
        return {p: Decimal(1) for p in [aparelho, *(a + tag for a in self.acessorios)]}

    @property
    def rotulo(self) -> str:
        return "aparelho" if not self.kit else f"Kit {self.kit_n}"


def pares() -> list[Par]:
    out = []
    for velho, novo, cor in PARES:
        out.append(Par(velho, novo, cor))
        for i, k in enumerate(KITS, 1):
            out.append(Par(velho, novo, cor, tuple(k.split("+")), i))
    return out


def codigos_velhos() -> list[str]:
    return [p.codigo(t) for p in pares() for t in TAGS]


def codigos_novos() -> list[str]:
    return [p.codigo(t, novo=True) for p in pares() for t in TAGS]


def nome_69(nome: str, cor: str) -> str | None:
    """O nome de hoje com o começo trocado: "Uranyx C17 16.128 - Azul + Fone U9" → "Uranyx C17
    6.9" 16.128 - Azul + Fone U9". Já no 6.9: ele mesmo. Outro começo: None (para)."""
    for comeco in (NOME_ANTES, NOME_69):
        if nome == f"{comeco} - {cor}" or nome.startswith(f"{comeco} - {cor} + "):
            return NOME_69 + nome[len(comeco) :]
    return None


def nome_652(nome69: str) -> str:
    return NOME_652 + nome69[len(NOME_69) :]


# --------------------------------------------------------------- leitura do ERP


@dataclass
class Foto:
    """Um código do Produtos 2 como o roteiro o lê (o mesmo em simular e em gravar)."""

    sku: str
    existe: bool = False
    nome: str = ""
    tipo: str = ""
    situacao: str = ""
    versao: int = 0
    gtin: str = ""
    custo: str | None = None
    fisico: str | None = None  # depósito geral (Simples)
    reservado: str | None = None
    estoque: str | None = None  # como a lista mostra (kit: o menor das peças)
    disponivel: str | None = None
    pecas: list = field(default_factory=list)
    origem: dict | None = None
    categoria: str | None = None
    fiscal: dict | None = None
    medidas: dict | None = None

    def para_json(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def abrir_leitura(path) -> sqlite3.Connection:
    """O banco do ERP só para leitura: mode=ro (o arquivo é aberto sem escrita) e query_only."""
    from app.erp_local import release

    db = release.connect(path)
    db.execute("PRAGMA query_only=ON")
    if db.execute("PRAGMA query_only").fetchone()[0] != 1:
        db.close()
        raise M534Error("Não consegui abrir o banco só para leitura.")
    tabelas = _tabelas(db)
    if not {"erp_local_meta", "products", "balances", "movements"} <= tabelas:
        db.close()
        raise M534Error("Este arquivo não é o banco do ERP.")
    return db


def _tabelas(db) -> set[str]:
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _saldos(db, sku) -> dict[str, tuple[Decimal, Decimal]]:
    return {
        r["depot"]: (Decimal(r["physical"]), Decimal(r["reserved"]))
        for r in db.execute("SELECT depot,physical,reserved FROM balances WHERE sku=?", (sku,))
    }


def _origem(db, sku) -> dict | None:
    row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    return json.loads(row[0]) if row else None


def _estoque_tela(db, sku, tipo, pecas, depositos) -> tuple[Decimal | None, Decimal | None]:
    """(Estoque, Disponível) como a lista do Produtos 2: a soma dos depósitos que contam no total
    (core.balances e available_total); o kit é o menor das peças em cada depósito."""
    contam = [d["id"] for d in depositos if not d["exclude_from_total"]]
    if not contam:
        return None, None
    if tipo == "kit":
        if not pecas:
            return None, None
        estoque = disponivel = Decimal(0)
        saldos = {p["sku"]: _saldos(db, p["sku"]) for p in pecas}
        for p in pecas:
            if (_origem(db, p["sku"]) or {}).get("stock_state", "known") != "known":
                return None, None
        for depot in contam:
            valores = [
                (saldos[p["sku"]].get(depot, (Decimal(0), Decimal(0))), Decimal(p["quantity"]))
                for p in pecas
            ]
            estoque += min(v[0][0] // v[1] for v in valores)
            disponivel += min((v[0][0] - v[0][1]) // v[1] for v in valores)
        return estoque, disponivel
    origem = _origem(db, sku)
    if origem and origem.get("stock_state") != "known":
        return None, None
    saldos = _saldos(db, sku)
    fis = sum((saldos.get(d, (Decimal(0), Decimal(0)))[0] for d in contam), Decimal(0))
    res = sum((saldos.get(d, (Decimal(0), Decimal(0)))[1] for d in contam), Decimal(0))
    return fis, fis - res


def ler_foto(db, sku, depositos) -> Foto:
    from app.erp_local import categories, product_details, product_structures, product_tax
    from app.erp_local.core import sku_taken

    row = db.execute("SELECT * FROM products WHERE sku=?", (sku,)).fetchone()
    if not row:
        outro = sku_taken(db, sku)
        if outro:  # o mesmo código com outra caixa de letra também ocupa o código
            row = db.execute("SELECT * FROM products WHERE sku=?", (outro,)).fetchone()
    if not row:
        return Foto(sku=sku)
    produto = dict(row)
    detalhes = product_details.details(db, produto["sku"])
    custo = db.execute(
        "SELECT cost_price FROM product_pricing WHERE sku=?", (produto["sku"],)
    ).fetchone()
    estrutura = product_structures.details(db, produto)
    pecas = [
        {"sku": p["sku"], "quantity": str(p["quantity"])}
        for p in (estrutura["components"] if produto["kind"] == "kit" else [])
    ]
    fisico, reservado = _saldos(db, produto["sku"]).get(DEPOT, (Decimal(0), Decimal(0)))
    estoque, disponivel = _estoque_tela(db, produto["sku"], produto["kind"], pecas, depositos)
    fiscal = product_tax.details(db, produto["sku"])
    return Foto(
        sku=produto["sku"],
        existe=True,
        nome=produto["name"],
        tipo=produto["kind"],
        situacao=detalhes["status"],
        versao=detalhes["version"],
        gtin=detalhes.get("gtin") or "",
        custo=custo[0] if custo else None,
        fisico=_num(fisico) if produto["kind"] == "simple" else None,
        reservado=_num(reservado) if produto["kind"] == "simple" else None,
        estoque=_num(estoque),
        disponivel=_num(disponivel),
        pecas=pecas,
        origem=_origem(db, produto["sku"]),
        categoria=categories.document_snapshot(db, produto["sku"])["id"],
        fiscal={"versao": fiscal["version"], "ncm": (fiscal["data"] or {}).get("ncm") or ""},
        medidas={
            k: detalhes.get(k)
            for k in ("unit", "length_cm", "width_cm", "height_cm", "gross_weight_kg")
        },
    )


def ler_erp(db) -> dict[str, Foto]:
    from app.erp_local.deposits import snapshot

    depositos = snapshot(db)
    return {sku: ler_foto(db, sku, depositos) for sku in [*codigos_velhos(), *codigos_novos()]}


def ultima_copia(db) -> dict | None:
    """A linha da cópia ainda não desfeita (a gravação de agora), ou None."""
    if COPIA not in _tabelas(db):
        return None
    row = db.execute(
        f"SELECT * FROM {COPIA} WHERE desfeito_em IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


def reservas_de_pedido(db, codigos) -> list[tuple[str, str, Decimal]]:
    """M-540 (06/12/2026): as reservas VIVAS de pedido (o Reservado calculado pelos pedidos) nestes
    códigos: [(código, pedido, quantidade)]. Banco sem as tabelas da M-540 (ERP de antes dela, em
    modo ro): nenhuma."""
    codigos = sorted(set(codigos))
    if not codigos or not {"reserva_pedidos", "reserva_pedidos_pecas"} <= _tabelas(db):
        return []
    marcas = ",".join("?" * len(codigos))
    return [
        (r[0], str(r[1]), Decimal(r[2]))
        for r in db.execute(
            "SELECT p.sku,r.numero,p.quantidade FROM reserva_pedidos_pecas p "
            "JOIN reserva_pedidos r ON r.bling_id=p.bling_id "
            f"WHERE r.estado='viva' AND p.sku IN ({marcas}) ORDER BY p.sku,r.numero",
            tuple(codigos),
        )
    ]


def motivo_reserva_m540(reservas) -> str:
    """O motivo claro do desfazer parado por reserva de pedido da M-540."""
    codigos = sorted({c for c, _, _ in reservas})
    pedidos = sorted({p for _, p, _ in reservas})
    lista = ", ".join(pedidos[:20]) + (f" e mais {len(pedidos) - 20}" if len(pedidos) > 20 else "")
    return (
        f"{', '.join(codigos)} {'tem' if len(codigos) == 1 else 'têm'} reserva de pedido aberto "
        f"(M-540: {lista}); desfaça a M-540 antes ou espere esses pedidos saírem"
    )


def _movimentos_fora(db, codigos, chaves) -> list[str]:
    """Os lançamentos nos códigos que não são os da M-534 (código: quantidade, motivo)."""
    marcas = ",".join("?" * len(codigos))
    out = []
    for r in db.execute(
        f"SELECT sku,physical_delta,reserved_delta,reason,operation_key FROM movements "
        f"WHERE sku IN ({marcas}) ORDER BY id",
        tuple(codigos),
    ):
        if r["operation_key"] not in chaves:
            out.append(
                f"{r['sku']} {n(r['physical_delta'])}/{n(r['reserved_delta'])} {r['reason']}"
            )
    return out


# --------------------------------------------------------------- leitura do DaVinci


def _schema() -> str:
    from app.config import get_settings

    return get_settings().database_schema


def _t(nome: str) -> str:
    return f'"{_schema()}".{nome}'


def _bases() -> list[str]:
    return sorted({b for p in pares() for b in (p.velho, p.novo)})


def _familias() -> list[str]:
    return sorted({f for v, novo, _ in PARES for f in (v, novo)})


async def ler_davinci(session) -> dict:
    """O que o DaVinci tem dos 108 códigos e dos 54 números (só SELECT; quem chama decide se a
    transação é READ ONLY)."""
    from sqlalchemy import text

    codigos = [c.lower() for c in [*codigos_velhos(), *codigos_novos()]]
    bases, familias = _bases(), _familias()
    sql = f"""
SELECT json_build_object(
 'produtos', (SELECT coalesce(json_agg(t ORDER BY t.sku, t.situacao), '[]') FROM (
   SELECT id::text AS id, sku, name, formato, situacao, bling_product_id::text AS bling_product_id,
          stock, reserved_stock, cost_price::text AS cost_price,
          bling_cost_price::text AS bling_cost_price, updated_at::text AS updated_at
   FROM {_t("products")} WHERE lower(sku) = ANY(CAST(:codigos AS text[]))) t),
 'regras', (SELECT coalesce(json_object_agg(r.sku_base, to_jsonb(r)), '{{}}')
   FROM {_t("produto_regras")} r WHERE r.sku_base = ANY(CAST(:bases AS text[]))),
 'condicoes', (SELECT coalesce(json_agg(json_build_object('sku_base', c.sku_base,
     'condicao_id', c.condicao_id::text, 'nome', pc.nome) ORDER BY c.sku_base, pc.nome), '[]')
   FROM {_t("produto_regra_condicoes")} c
   LEFT JOIN {_t("produto_cadastros")} pc ON pc.id = c.condicao_id
   WHERE c.sku_base = ANY(CAST(:bases AS text[]))),
 'certificados', (SELECT coalesce(json_agg(json_build_object('sku', k.sku,
     'suprimento_id', k.suprimento_id::text, 'produto', f.produto, 'modelo', f.modelo,
     'certificado', f.certificado, 'numero', f.numero, 'fim', f.fim::text) ORDER BY k.sku), '[]')
   FROM {_t("financeiro_suprimento_skus")} k
   JOIN {_t("financeiro_suprimentos")} f ON f.id = k.suprimento_id
   WHERE k.sku = ANY(CAST(:familias AS text[]))),
 'sem_certificado', (SELECT coalesce(json_agg(sku ORDER BY sku), '[]')
   FROM {_t("produto_sem_certificado")} WHERE sku = ANY(CAST(:familias AS text[]))),
 'condicoes_especiais', (SELECT coalesce(json_agg(DISTINCT sku_base), '[]')
   FROM {_t("produto_condicoes_especiais")} WHERE sku_base = ANY(CAST(:bases AS text[]))),
 'midias', (SELECT coalesce(json_agg(DISTINCT sku_base), '[]')
   FROM {_t("produto_midias")} WHERE sku_base = ANY(CAST(:bases AS text[]))),
 'prioridade_regras', (SELECT coalesce(json_agg(DISTINCT sku_base), '[]')
   FROM {_t("produto_prioridade_regras")} WHERE sku_base = ANY(CAST(:bases AS text[]))),
 'linhas', (SELECT coalesce(json_agg(json_build_object('id', id::text, 'name', name,
     'sku', sku, 'ativa', is_active) ORDER BY name), '[]')
   FROM {_t("pricing_products")} WHERE sku ~* :familias_re),
 'nomes', (SELECT coalesce(json_object_agg(id, nome), '{{}}') FROM (
     SELECT id::text AS id, nome::text AS nome FROM {_t("produto_cadastros")}
     UNION ALL SELECT id::text, name::text FROM {_t("segments")}
     UNION ALL SELECT id::text, nome::text FROM {_t("centros_custo")}) x),
 'carga', (SELECT copia FROM {_t("produto_regras_cargas")} WHERE nome = :carga),
 'pedidos', (SELECT coalesce(json_agg(json_build_object('numero', o.numero, 'data', o.data,
     'situacao', o.situacao, 'sku', i->>'codigo', 'quantidade', i->>'quantidade')
     ORDER BY o.numero), '[]')
   FROM (SELECT DISTINCT ON (numero) numero::text AS numero, data::text AS data,
       situacao::text AS situacao, itens FROM {_t("bling_orders")}
     WHERE numero IN (SELECT numero FROM {_t("bling_orders")}
       WHERE situacao::text IN ('6', '21', '83965'))
     ORDER BY numero, updated_at DESC NULLS LAST) o,
   jsonb_array_elements(CASE WHEN jsonb_typeof(o.itens) = 'array' THEN o.itens
     ELSE '[]'::jsonb END) i
   WHERE o.situacao IN ('6', '21', '83965') AND lower(i->>'codigo') = ANY(CAST(:novos AS text[])))
)"""
    familias_re = "(^|[^0-9a-z])(" + "|".join(familias) + ")([^0-9]|$)"
    valor = (
        await session.execute(
            text(sql),
            {
                "codigos": codigos,
                "novos": [c.lower() for c in codigos_novos()],
                "bases": bases,
                "familias": familias,
                "familias_re": familias_re,
                "carga": CARGA,
            },
        )
    ).scalar_one()
    return json.loads(valor) if isinstance(valor, str) else valor


def ler_davinci_so_leitura() -> dict:
    """ler_davinci numa transação READ ONLY do DaVinci (o caminho do robô do ERP: app.db), com a
    previsão da tela Compras (`prever_compras`; erro nela não para a simulação: vai na saída)."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                conexao = await session.connection()
                await conexao.exec_driver_sql("SET TRANSACTION READ ONLY")
                await conexao.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
                valor = await ler_davinci(session)
                valor["compras"] = await _prever_compras_seguro(session, valor)
                await session.rollback()
                return valor
        finally:
            await engine.dispose()

    return asyncio.run(run())


# --------------------------------------------------------------- tela Compras (a Importação)


async def prever_compras(session, davinci: dict) -> dict:
    """A tela Compras depois do --gravar (só leitura). A linha da tela Compras NASCE SOZINHA
    quando alguém abre a tela (services/importacao_estoque.sincronizar_linhas, M-270/M-519): todo
    número com Compras = Sim, Simples, ativo (na cópia do Bling, `products`) e do centro do
    departamento. A M-534 copia o Compras do 6.9 para o 6.52 (o pedido manda), então o aparelho
    6.52 com o Compras ligado ganha a linha dele. Aqui, com a MESMA regra
    (`importacao_estoque.planejar`): o Estoque de hoje com o Compras e o Centro de custo escolhido
    que o número 6.52 terá depois da cópia (os do 6.9; o centro herdado é o do próprio código, que
    a cópia não muda). Número 6.52 que já tem regras (DaVinci já gravado) fica como está.

    Devolve {"linhas": [[departamento, código]] as que já existem nos números do C17 (6.9 e 6.52),
    "nascem": [{"categoria", "sku", "nome", "custo"}] as do 6.52 que vão nascer} ou {"erro": …}."""
    from dataclasses import replace

    from app.services import importacao_estoque as ie

    vista = await ie.vista_do_estoque(session)
    if vista is None:
        return {"erro": "a leitura do Estoque da tela Compras falhou"}
    if not vista.lida:
        return {"erro": "a leitura do Centro de custo dos produtos falhou"}
    regras = davinci.get("regras") or {}
    nomes = davinci.get("nomes") or {}
    bases = dict(vista.bases)
    ligar: set[str] = set()
    for par in pares():
        regra = regras.get(par.velho)
        atual = bases.get(par.novo)
        if par.kit or par.novo in regras or not regra or not regra.get("compras") or not atual:
            continue
        centro = regra.get("centro_custo_id")
        escolhido = nomes.get(str(centro)) if centro else None
        bases[par.novo] = replace(
            atual,
            compras=True,
            simples=[
                replace(
                    p, dados=None if p.dados is None else {**p.dados, "centro_custo": escolhido}
                )
                for p in atual.simples
            ],
        )
        ligar.add(par.novo)
    depois = replace(vista, bases=bases, compras=vista.compras | ligar)
    linhas = await ie._linhas_gravadas(session)
    plano = ie.planejar(depois, linhas, list(ie.DEPARTAMENTOS))
    c17, novos = set(_bases()), {p.novo for p in pares()}
    return {
        "linhas": sorted(
            [linha.categoria, linha.sku] for linha in linhas if vista.base_de(linha.sku) in c17
        ),
        "nascem": [
            {
                "categoria": c["categoria"],
                "sku": c["sku"],
                "nome": c["modelo_bling"],
                "custo": str(c["custo_bling"]),
            }
            for c in plano.criar
            if vista.base_de(c["sku"]) in novos
        ],
    }


async def _prever_compras_seguro(session, davinci: dict) -> dict:
    """`prever_compras` num savepoint: erro vira {"erro": …} e a simulação segue."""
    try:
        async with session.begin_nested():
            return await prever_compras(session, davinci)
    except Exception as error:  # noqa: BLE001 — só a previsão; a mensagem vai na saída
        return {"erro": f"{type(error).__name__}: {error}"[:300]}


# --------------------------------------------------------------- o plano


@dataclass
class Criar:
    codigo: str
    origem: str
    nome: str
    tipo: str
    pecas: list  # [{"sku", "quantity"}] (kit)
    custo: str | None
    bling: dict | None  # catalog_origin do código novo (None = sem número do Bling)
    nome_bling: str | None = None


@dataclass
class Plano:
    fotos: dict
    renomear: list = field(default_factory=list)  # (código, nome de hoje, nome novo)
    criar: list = field(default_factory=list)
    paradas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    sem_numero: list = field(default_factory=list)
    gravada: dict | None = None

    def chave(self) -> str:
        """O que o --gravar vai fazer, para conferir que nada mudou entre a leitura e a trava."""
        return hashlib.sha256(
            _dumps(
                {
                    "renomear": self.renomear,
                    "criar": [c.__dict__ for c in self.criar],
                    "saldos": {
                        s: (f.fisico, f.reservado, f.versao, f.custo) for s, f in self.fotos.items()
                    },
                }
            ).encode()
        ).hexdigest()


def _iso(valor) -> str | None:
    """A hora do Postgres ("2026-11-05 14:17:14.43+00") como a carga do catálogo grava
    ("2026-11-05T14:17:14.43+00:00")."""
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor)).isoformat()
    except ValueError:
        return str(valor)


def _bling_por_codigo(davinci: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for p in davinci.get("produtos") or []:
        out.setdefault(str(p["sku"]).strip().lower(), []).append(p)
    return out


def _bling_ativo(linhas: list[dict]) -> list[dict]:
    """O produto que existe no Bling: ativo ou inativo (o excluído não conta)."""
    return [p for p in linhas if p.get("situacao") in ("A", "I")]


def planejar(
    fotos: dict[str, Foto],
    davinci: dict,
    *,
    gravada: dict | None,
    ids_usados,
    ponte_cortada: bool = True,
) -> Plano:
    """O que o roteiro faria, com as paradas e os avisos do passo 1. Não grava nada.
    `ids_usados`: número do Bling → código do Produtos 2 que já o tem (catalog_origin)."""
    plano = Plano(fotos=fotos, gravada=gravada)
    if not ponte_cortada and not gravada:
        plano.paradas.append(
            "O saldo do Produtos 2 ainda é copiado de fora (ERP_ESTOQUE_PONTE não é 0): a Entrada"
            " e a Saída seriam trocadas pela cópia."
        )
    bling = _bling_por_codigo(davinci)
    for par in pares():
        for tag in TAGS:
            velho, novo = par.codigo(tag), par.codigo(tag, novo=True)
            fv, fn = fotos[velho], fotos[novo]
            # --- o 6.9
            if not fv.existe:
                if not gravada:
                    plano.paradas.append(f"{velho} não existe no Produtos 2.")
                continue
            if fv.situacao != "active":
                plano.paradas.append(f"{velho} não está ativo ({fv.situacao}).")
            esperado_tipo = "kit" if par.kit else "simple"
            if fv.tipo != esperado_tipo:
                plano.paradas.append(f"{velho} é {fv.tipo}, esperado {esperado_tipo}.")
            if par.kit:
                pecas = {p["sku"]: _dec(p["quantity"]) for p in fv.pecas}
                if pecas != par.pecas(tag):
                    plano.paradas.append(
                        f"{velho}: a Estrutura não é a do código ("
                        + ", ".join(f"{s} {n(q)}" for s, q in sorted(pecas.items()))
                        + ")."
                    )
            novo69 = nome_69(fv.nome, par.cor)
            if novo69 is None:
                plano.paradas.append(f"{velho}: nome fora do esperado: {fv.nome!r}.")
                continue
            if novo69 != fv.nome:
                plano.renomear.append((velho, fv.nome, novo69))
            # --- o 6.52
            if fn.existe:
                if not gravada:
                    plano.paradas.append(
                        f"{novo} já existe no Produtos 2 ({fn.situacao}): {fn.nome!r}."
                    )
                continue
            nome_novo = nome_652(novo69)
            linhas = _bling_ativo(bling.get(novo.lower(), []))
            origem_bling = None
            nome_bling = None
            if len(linhas) > 1:
                plano.paradas.append(
                    f"{novo}: {len(linhas)} produtos com este código no Bling ("
                    + ", ".join(str(p.get("bling_product_id")) for p in linhas)
                    + ")."
                )
            elif linhas:
                b = linhas[0]
                nome_bling = b.get("name")
                bid = str(b.get("bling_product_id") or "")
                if not bid.isdigit():
                    plano.sem_numero.append(novo)
                else:
                    outro = ids_usados.get(bid)
                    if outro and outro.lower() != novo.lower():
                        plano.paradas.append(
                            f"{novo}: o número do Bling {bid} já é do {outro} no Produtos 2."
                        )
                    origem_bling = {
                        "bling_product_id": bid,
                        "catalog_state": "ready",
                        "sellable": True,
                        "source_id": b.get("id"),
                        "source_status": b.get("situacao"),
                        "source_updated_at": _iso(b.get("updated_at")),
                        "stock_basis": "derived" if par.kit else "m534_copia",
                        "stock_state": "derived" if par.kit else "known",
                    }
                if nome_bling and " ".join(nome_bling.split()) != nome_novo:
                    plano.avisos.append(
                        f"{novo}: nome no Bling {nome_bling!r}; fica o copiado do 6.9 "
                        f"{nome_novo!r}."
                    )
            else:
                plano.sem_numero.append(novo)
                if not par.kit:
                    plano.paradas.append(f"{novo} não existe no Bling (cópia do DaVinci).")
            if not par.kit and nome_bling is not None:
                if not str(nome_bling).startswith(f"{NOME_652} - {par.cor}"):
                    plano.paradas.append(f"{novo}: no Bling o nome não é o 6.52: {nome_bling!r}.")
            pecas_novas = (
                [
                    {
                        "sku": par.codigo(tag, novo=True).split("+")[0]
                        if p["sku"] == velho.split("+")[0]
                        else p["sku"],
                        "quantity": p["quantity"],
                    }
                    for p in fv.pecas
                ]
                if par.kit
                else []
            )
            plano.criar.append(
                Criar(
                    codigo=novo,
                    origem=velho,
                    nome=nome_novo,
                    tipo=fv.tipo,
                    pecas=pecas_novas,
                    custo=fv.custo,
                    bling=origem_bling,
                    nome_bling=nome_bling,
                )
            )
            if not par.kit and _dec(fv.custo) != CUSTO:
                plano.avisos.append(f"{velho}: custo {reais(fv.custo)} (o pedido diz 635,00).")
    # Simples primeiro (o kit novo usa o aparelho novo).
    plano.criar.sort(key=lambda c: (c.tipo == "kit", codigos_novos().index(c.codigo)))
    _conferir_saldos(plano, fotos, davinci, gravada)
    return plano


def _conferir_saldos(plano: Plano, fotos, davinci, gravada) -> None:
    for sku, hoje in HOJE.items():
        f = fotos[sku]
        if not f.existe:
            continue
        if gravada:
            continue
        if _dec(f.fisico) != Decimal(hoje) or _dec(f.reservado):
            plano.avisos.append(
                f"{sku}: Estoque {n(f.fisico)} e reservado {n(f.reservado)} (o pedido viu {hoje}"
                " e 0)."
            )
    if gravada:
        return
    f = fotos[SAIDA_DE]
    if f.existe:
        fisico, reservado = _dec(f.fisico) or Decimal(0), _dec(f.reservado) or Decimal(0)
        livre = fisico - reservado
        if livre < QUANTIDADE or reservado > fisico - QUANTIDADE:
            plano.paradas.append(
                f"{SAIDA_DE}: Estoque {n(fisico)}, reservado {n(reservado)}, disponível {n(livre)}"
                f" — a Saída de {QUANTIDADE} não cabe (precisa de {QUANTIDADE} disponíveis e a"
                f" reserva caber nos {n(fisico - QUANTIDADE)} que sobram)."
            )
    bling = _bling_por_codigo(davinci)
    entrada = _bling_ativo(bling.get(ENTRADA_EM, []))
    if entrada:
        b = entrada[0]
        if _dec(b.get("stock")) != Decimal(BLING_ENTRADA):
            plano.avisos.append(
                f"{ENTRADA_EM} no Bling: {n(b.get('stock'))} disponíveis e"
                f" {n(b.get('reserved_stock'))} reservado (o dono viu {BLING_ENTRADA})."
                f" A Entrada continua de {QUANTIDADE}."
            )
        if _dec(b.get("reserved_stock")):
            pedidos = [
                f"{p['numero']} ({p['sku']} x{n(p['quantidade'])})"
                for p in davinci.get("pedidos") or []
            ]
            plano.avisos.append(
                f"{ENTRADA_EM} no Bling: {n(b.get('reserved_stock'))} reservado (pedidos em aberto"
                f" com código 6.52: {', '.join(pedidos) or 'nenhum na cópia'}). O Produtos 2 não"
                " copia reserva desde 03/12: depois da Entrada o dg117.ci fica com"
                f" {QUANTIDADE} no Estoque e {QUANTIDADE} disponíveis."
            )


def ids_usados(db) -> dict[str, str]:
    out = {}
    for row in db.execute("SELECT sku,data FROM catalog_origin"):
        bid = json.loads(row["data"]).get("bling_product_id")
        if bid:
            out[str(bid)] = row["sku"]
    return out


# --------------------------------------------------------------- o plano do DaVinci


@dataclass
class PlanoDavinci:
    numeros: list = field(default_factory=list)  # (Par, regra, condicoes, certificado, sem_cert)
    paradas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    gravada: str | None = None


def planejar_davinci(davinci: dict) -> PlanoDavinci:
    plano = PlanoDavinci(gravada=davinci.get("carga"))
    regras = davinci.get("regras") or {}
    condicoes: dict[str, list] = {}
    for c in davinci.get("condicoes") or []:
        condicoes.setdefault(c["sku_base"], []).append(c)
    certificados = {c["sku"]: c for c in davinci.get("certificados") or []}
    sem_cert = set(davinci.get("sem_certificado") or [])
    for par in pares():
        cert = certificados.get(par.aparelho_velho) if not par.kit else None
        sem = (par.aparelho_velho in sem_cert) if not par.kit else False
        plano.numeros.append((par, regras.get(par.velho), condicoes.get(par.velho, []), cert, sem))
        if plano.gravada:
            continue
        ja = []
        if par.novo in regras:
            ja.append("regras do produto")
        if condicoes.get(par.novo):
            ja.append("Condição")
        if not par.kit and par.aparelho_novo in certificados:
            ja.append("certificado")
        if not par.kit and par.aparelho_novo in sem_cert:
            ja.append('"sem certificado"')
        if ja:
            plano.paradas.append(f"DaVinci: {par.novo} já tem {', '.join(ja)}.")
        if regras.get(par.velho) is None:
            plano.avisos.append(f"DaVinci: {par.velho} não tem regras do produto (nada a copiar).")
    for chave, nome in (
        ("condicoes_especiais", "Condição de venda"),
        ("midias", "Fotos medidas/salvado"),
        ("prioridade_regras", "Regras de prioridade"),
    ):
        velhos = sorted(set(davinci.get(chave) or []) & {p.velho for p in pares()})
        novos = sorted(set(davinci.get(chave) or []) & {p.novo for p in pares()})
        if velhos:
            plano.avisos.append(f"DaVinci: {nome} do 6.9 NÃO é copiada ({', '.join(velhos)}).")
        if novos:
            plano.avisos.append(f"DaVinci: o 6.52 já tem {nome} ({', '.join(novos)}).")
    return plano


# --------------------------------------------------------------- impressão


def _nome_id(davinci, valor) -> str:
    if not valor:
        return "—"
    return (davinci.get("nomes") or {}).get(str(valor), str(valor))


def _resumo_regra(davinci, regra, condicoes, cert, sem) -> str:
    if regra is None:
        partes = ["sem regras gravadas (padrões: Compras Não, Vendas Sim)"]
    else:
        partes = [
            f"Compras {'Sim' if regra.get('compras') else 'Não'}",
            f"Vendas {'Sim' if regra.get('vendas', True) else 'Não'}",
            f"Garantia {n(regra.get('garantia_meses'))}",
            f"NCM {regra.get('ncm') or '—'}",
            f"Cor {_nome_id(davinci, regra.get('cor_id'))}",
            f"Categoria de venda {_nome_id(davinci, regra.get('categoria_venda_id'))}",
            f"Centro de custo {_nome_id(davinci, regra.get('centro_custo_id'))}",
        ]
        if regra.get("duimp_padrao"):
            partes.append(f"DUIMP padrão {regra['duimp_padrao']!r}")
        outras = {
            k: v
            for k, v in regra.items()
            if v not in (None, "")
            and k
            not in {
                *NAO_COPIA,
                "sku",
                "compras",
                "vendas",
                "garantia_meses",
                "ncm",
                "cor_id",
                "categoria_venda_id",
                "centro_custo_id",
                "duimp_padrao",
            }
        }
        for k, v in sorted(outras.items()):
            partes.append(f"{k} {_nome_id(davinci, v) if k.endswith('_id') else v}")
    partes.append("Condição " + (", ".join(c.get("nome") or "?" for c in condicoes) or "—"))
    if cert:
        partes.append(
            f"Certificado {cert.get('produto') or '?'} — {cert.get('modelo') or 'sem modelo'} — "
            f"{(cert.get('certificado') or '').capitalize()} {cert.get('numero') or '(sem número)'}"
            f" (validade {cert.get('fim') or '—'})"
        )
    elif sem:
        partes.append('Certificado: "sem certificado" escolhido')
    return "; ".join(partes)


def _linha_saldo(f: Foto) -> str:
    if not f.existe:
        return "não existe"
    if f.tipo == "kit":
        return f"{n(f.estoque)} (disp. {n(f.disponivel)}, das peças)"
    return f"{n(f.estoque)} (res. {n(f.reservado)}, disp. {n(f.disponivel)})"


def imprimir_lista(titulo: str, fotos: dict[str, Foto], out) -> None:
    """Código, nome, saldo por tag e custo dos 6 aparelhos e dos 48 kits (por número)."""
    print(titulo, file=out)
    for lado in ("6.9", "6.52"):
        print(f"  — {lado}", file=out)
        for par in pares():
            for tag in TAGS:
                cod = par.codigo(tag, novo=lado == "6.52")
                f = fotos[cod]
                print(
                    f"    {cod:<34} {par.rotulo:<9} {f.nome or '—':<54} {tag}"
                    f" {_linha_saldo(f):<34} custo {reais(f.custo)}",
                    file=out,
                )


def imprimir(plano: Plano, pdv: PlanoDavinci, davinci: dict, out=None) -> None:
    fotos = plano.fotos
    print("1) CONFERÊNCIAS", file=out)
    if plano.gravada:
        print(
            f"   O ERP JÁ ESTÁ GRAVADO pela M-534 (rodada {plano.gravada['rodada']},"
            f" {plano.gravada['feito_em'][:16]}): a parte do ERP é pulada.",
            file=out,
        )
    print("   Produtos 2 (ERP) agora x o que o pedido viu (Excel de 05/12 16:50):", file=out)
    for sku, hoje in HOJE.items():
        f = fotos[sku]
        print(
            f"     {sku:<10} Estoque {n(f.fisico):>4} (pedido {hoje:>3})"
            f"  reservado {n(f.reservado)}  disponível {n(f.disponivel)}  custo {reais(f.custo)}",
            file=out,
        )
    f = fotos[SAIDA_DE]
    if f.existe and not plano.gravada:
        fisico, reservado = _dec(f.fisico) or Decimal(0), _dec(f.reservado) or Decimal(0)
        print(
            f"   {SAIDA_DE}: {n(fisico)} no Estoque, {n(reservado)} reservado,"
            f" {n(fisico - reservado)} disponíveis; depois da Saída de {QUANTIDADE} sobram"
            f" {n(fisico - QUANTIDADE)} (a reserva {n(reservado)} "
            + ("cabe)." if reservado <= fisico - QUANTIDADE else "NÃO cabe)."),
            file=out,
        )
    print("   Bling (a cópia que o DaVinci já tem; só leitura):", file=out)
    bling = _bling_por_codigo(davinci)
    for par in pares():
        if par.kit:
            continue
        for tag in TAGS:
            cod = par.codigo(tag, novo=True)
            linhas = bling.get(cod, [])
            if not linhas:
                print(f"     {cod:<10} NÃO EXISTE", file=out)
            for b in linhas:
                print(
                    f"     {cod:<10} {b.get('name')!r} situação {b.get('situacao')} número"
                    f" {b.get('bling_product_id')} disponível {b.get('stock')} reservado"
                    f" {b.get('reserved_stock')}",
                    file=out,
                )
    kits = [c for c in codigos_novos() if "+" in c]
    com_numero = sum(1 for c in kits if _bling_ativo(bling.get(c, [])))
    print(f"     kits 6.52 no Bling: {com_numero} de {len(kits)} com número", file=out)
    pedidos = davinci.get("pedidos") or []
    print(
        "     pedidos em aberto com código 6.52: "
        + (
            ", ".join(
                f"{p['numero']} de {str(p.get('data') or '')[:10]} ({p['sku']} x"
                f"{n(p['quantidade'])})"
                for p in pedidos
            )
            or "nenhum"
        ),
        file=out,
    )
    if plano.paradas or pdv.paradas:
        print("   PAROU (nada será gravado):", file=out)
        for p in [*plano.paradas, *pdv.paradas]:
            print(f"     - {p}", file=out)
    else:
        print("   Conferências OK: pode seguir.", file=out)
    if plano.avisos or pdv.avisos:
        print("   Avisos (não param):", file=out)
        for a in [*plano.avisos, *pdv.avisos]:
            print(f"     - {a}", file=out)

    print(f"\n2) RENOMEAR para 6.9 ({len(plano.renomear)} códigos do Produtos 2):", file=out)
    for cod, antes, depois in plano.renomear:
        print(f"   {cod:<34} {antes}  →  {depois}", file=out)

    simples = [c for c in plano.criar if c.tipo != "kit"]
    kits_c = [c for c in plano.criar if c.tipo == "kit"]
    print(
        f"\n3) CRIAR {len(simples)} códigos Simples do 6.52 (3 aparelhos em .ci e .sp) e"
        f"\n4) CRIAR {len(kits_c)} códigos Composto (24 kits em .ci e .sp), copiando do 6.9"
        " (sem EAN):",
        file=out,
    )
    for c in plano.criar:
        fv = fotos[c.origem]
        pecas = " + ".join(f"{n(p['quantity'])} {p['sku']}" for p in c.pecas)
        numero = c.bling["bling_product_id"] if c.bling else "SEM NÚMERO"
        print(
            f"   {c.codigo:<34} ← {c.origem:<34} {c.nome!r}"
            f" {'Composto: ' + pecas if c.tipo == 'kit' else 'Simples'}; custo {reais(c.custo)};"
            f" número do Bling {numero}; EAN vazio; categoria {fv.categoria or '—'};"
            f" NCM da ficha fiscal {(fv.fiscal or {}).get('ncm') or '—'}",
            file=out,
        )
    print(
        "   Kits sem produto no Bling (ficam sem número): "
        + (", ".join(plano.sem_numero) if plano.sem_numero else "nenhum"),
        file=out,
    )
    print("\n   DaVinci (regras do produto por número; tudo do 6.9 menos o EAN):", file=out)
    if pdv.gravada:
        print(f"   O DAVINCI JÁ ESTÁ GRAVADO pela M-534 (cópia {pdv.gravada}): pulado.", file=out)
    for par, regra, condicoes, cert, sem in pdv.numeros:
        print(
            f"   {par.novo:<22} ← {par.velho:<22} "
            + _resumo_regra(davinci, regra, condicoes, cert, sem),
            file=out,
        )
    linhas = davinci.get("linhas") or []
    novas = [
        linha for linha in linhas if any(f in _familias_da_linha(linha["sku"]) for _, f, _ in PARES)
    ]
    print("\n   Tela Vendas (não muda):", file=out)
    for linha in linhas:
        print(
            f"     linha {linha['name']!r} ({linha['sku']})"
            f" {'ativa' if linha['ativa'] else 'inativa'}",
            file=out,
        )
    print(
        "     Nenhuma linha nova nasce: os 27 números 6.52 ficam SEM linha na tela Vendas"
        " (Vendas = Sim como o 6.9)."
        if not novas
        else "     Já existe linha com o 6.52: "
        + ", ".join(f"{x['name']!r} ({x['sku']})" for x in novas),
        file=out,
    )
    imprimir_compras(davinci.get("compras"), out)

    print("\n5) ESTOQUE, observação " + repr(OBS) + ":", file=out)
    fs, fe = fotos[SAIDA_DE], fotos[ENTRADA_EM]
    print(
        f"   Saída de {QUANTIDADE} do {SAIDA_DE}: {n(fs.fisico)} → "
        f"{n((_dec(fs.fisico) or Decimal(0)) - QUANTIDADE)}",
        file=out,
    )
    print(
        f"   Entrada de {QUANTIDADE} no {ENTRADA_EM}: {n(fe.fisico) if fe.existe else 0} → "
        f"{n((_dec(fe.fisico) or Decimal(0)) + QUANTIDADE)}",
        file=out,
    )
    print("   dg116 e dg118 ficam com 0.", file=out)


def imprimir_compras(compras: dict | None, out=None) -> None:
    """A tela Compras (a Importação): as linhas de hoje nos números do C17 e as que nascem
    sozinhas depois do --gravar (`prever_compras`)."""
    print(
        "\n   Tela Compras (MUDA: com o Compras = Sim copiado do 6.9, a linha do 6.52 nasce"
        " sozinha na próxima vez que alguém abrir a tela Compras):",
        file=out,
    )
    if not compras:
        print("     não lida (DaVinci de arquivo): não dá para listar as linhas.", file=out)
        return
    if compras.get("erro"):
        print(f"     NÃO CONSEGUI PREVER: {compras['erro']}.", file=out)
        return
    hoje = compras.get("linhas") or []
    print(
        "     hoje: "
        + (", ".join(f"{DEPTO.get(c, c)} {sku}" for c, sku in hoje) or "nenhuma linha do C17"),
        file=out,
    )
    nascem = compras.get("nascem") or []
    if not nascem:
        print("     Nenhuma linha nova nasce.", file=out)
        return
    print(f"     Nascem {len(nascem)} linhas (as do 6.9 não mudam):", file=out)
    for c in nascem:
        print(
            f"       {DEPTO.get(c['categoria'], c['categoria']):<8} {c['sku']:<10}"
            f" {c['nome']!r} custo {reais(c['custo'])}",
            file=out,
        )


def _familias_da_linha(sku: str | None) -> list[str]:
    return [
        str(c or "").split("+")[0].split(".")[0].strip().lower()
        for c in str(sku or "").split(",")
        if str(c or "").strip()
    ]


def previsto(plano: Plano, pecas: dict[str, Foto] | None = None) -> dict[str, Foto]:
    """O depois que o --gravar deixaria (para a lista da simulação). `pecas`: os acessórios
    (a001.ci…), para o kit novo mostrar o menor das peças."""
    from copy import deepcopy

    fotos = {k: deepcopy(v) for k, v in {**(pecas or {}), **plano.fotos}.items()}
    for cod, _, depois in plano.renomear:
        fotos[cod].nome = depois
    for c in plano.criar:
        fv = plano.fotos[c.origem]
        fotos[c.codigo] = Foto(
            sku=c.codigo,
            existe=True,
            nome=c.nome,
            tipo=c.tipo,
            situacao="active",
            versao=1,
            custo=c.custo,
            fisico="0" if c.tipo != "kit" else None,
            reservado="0" if c.tipo != "kit" else None,
            estoque="0" if c.tipo != "kit" else None,
            disponivel="0" if c.tipo != "kit" else None,
            pecas=c.pecas,
            origem=c.bling,
            categoria=fv.categoria,
            fiscal=fv.fiscal,
            medidas=fv.medidas,
        )
    if not plano.gravada:
        for sku, delta in ((SAIDA_DE, -QUANTIDADE), (ENTRADA_EM, QUANTIDADE)):
            f = fotos[sku]
            f.fisico = _num((_dec(f.fisico) or Decimal(0)) + delta)
            f.estoque = _num((_dec(f.estoque) or Decimal(0)) + delta)
            f.disponivel = _num((_dec(f.disponivel) or Decimal(0)) + delta)
        # Os kits: o menor das peças (com o saldo previsto dos aparelhos).
        for f in fotos.values():
            if f.tipo != "kit" or not f.existe:
                continue
            valores = []
            for p in f.pecas:
                peca = fotos.get(p["sku"])
                if peca is None:
                    valores = []
                    break
                valores.append((peca, Decimal(p["quantity"])))
            if valores and all(v[0].estoque is not None for v in valores):
                f.estoque = _num(min(Decimal(v[0].estoque) // v[1] for v in valores))
                f.disponivel = _num(min(Decimal(v[0].disponivel) // v[1] for v in valores))
    return fotos


def ler_pecas(db) -> dict[str, Foto]:
    """Os acessórios dos kits (a001.ci…a020.sp), para o previsto dos kits novos."""
    from app.erp_local.deposits import snapshot

    depositos = snapshot(db)
    codigos = sorted({a + tag for par in pares() for tag in TAGS for a in par.acessorios})
    return {cod: ler_foto(db, cod, depositos) for cod in codigos}


# --------------------------------------------------------------- gravar (ERP)


def _evento_copiar(erp, db, key, c: Criar, quem: str) -> dict:
    """Um código novo: um evento gravado (events: quem, o quê, o resultado), a cópia do 6.9 pela
    mesma função do Copiar produto do Estoque (product_actions.clone, com as peças trocadas no
    kit) e o número do Bling (catalog_origin, escrita direta: o ERP não tem comando para ele;
    é o que a carga do Bling gravava). O resto que execute_in faz depois de um comando (a
    anotação do preview dos anúncios e o aviso ao DaVinci, desligado na produção)."""
    from app.erp_local import product_actions
    from app.erp_local.bling_compat import capture_stock_events
    from app.erp_local.channels import capture_stock_changes

    payload = {
        "sku": c.origem,
        "new_sku": c.codigo,
        "name": c.nome,
        "components": c.pecas or None,
        "origin": c.bling,
    }
    fingerprint = hashlib.sha256(_dumps([EVENTO_COPIAR, payload, quem]).encode()).hexdigest()
    if db.execute("SELECT 1 FROM events WHERE operation_key=?", (key,)).fetchone():
        raise M534Error(f"A operação {key} já existe: nada foi gravado.")
    db.execute(
        "INSERT INTO events(operation_key,fingerprint,kind,actor,payload,created_at) "
        "VALUES (?,?,?,?,?,?)",
        (key, fingerprint, EVENTO_COPIAR, quem, _dumps(payload), erp.now()),
    )
    feito = product_actions.clone(
        erp,
        db,
        key,
        {"sku": c.origem, "new_sku": c.codigo, "name": c.nome},
        components=c.pecas or None,
    )
    if c.bling:
        db.execute("INSERT INTO catalog_origin VALUES (?,?)", (c.codigo, _dumps(c.bling)))
    capture_stock_changes(erp, db, key)
    capture_stock_events(erp, db, key)
    resultado = {**feito, "bling_product_id": (c.bling or {}).get("bling_product_id")}
    db.execute("UPDATE events SET result=? WHERE operation_key=?", (_dumps(resultado), key))
    return resultado


def gravar_erp(erp, plano_lido: Plano, davinci: dict, rodada: str, quem: str) -> dict:
    """O ERP numa transação: confere de novo com a trava, guarda a cópia, renomeia, cria, lança o
    estoque e confere o depois. Qualquer diferença desfaz tudo."""
    from app.erp_local import product_details
    from app.erp_local.bling_mirror import stock_lock, stock_stopped

    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(COPIA_SCHEMA)
            gravada = ultima_copia(db)
            if gravada:
                db.rollback()
                return {"estado": "já gravado", "copia": gravada}
            fotos = ler_erp(db)
            plano = planejar(
                fotos,
                davinci,
                gravada=None,
                ids_usados=ids_usados(db),
                ponte_cortada=stock_stopped(db),
            )
            if plano.paradas:
                raise M534Error("Parou na conferência: " + " | ".join(plano.paradas))
            if plano.chave() != plano_lido.chave():
                raise M534Error(
                    "O Produtos 2 mudou desde a leitura. Nada foi gravado; rode de novo."
                )
            antes = {s: f.para_json() for s, f in fotos.items()}
            passos: dict = {"renomear": [], "criar": [], "estoque": []}
            for cod, nome_antes, nome_depois in plano.renomear:
                key = f"m534:{rodada}:nome:{cod}"
                versao = product_details.details(db, cod)["version"]
                erp.execute_in(
                    db,
                    key,
                    "product.update",
                    {"sku": cod, "version": versao, "data": {"name": nome_depois}},
                    quem,
                )
                passos["renomear"].append(
                    {"chave": key, "sku": cod, "antes": nome_antes, "depois": nome_depois}
                )
            for c in plano.criar:
                key = f"m534:{rodada}:criar:{c.codigo}"
                _evento_copiar(erp, db, key, c, quem)
                passos["criar"].append({"chave": key, "sku": c.codigo, "origem": c.origem})
            for sku, tipo in ((SAIDA_DE, "S"), (ENTRADA_EM, "E")):
                key = f"m534:{rodada}:estoque:{tipo}:{sku}"
                feito = erp.execute_in(
                    db,
                    key,
                    "stock.own.post",
                    {"sku": sku, "type": tipo, "quantity": QUANTIDADE, "note": OBS},
                    quem,
                )
                passos["estoque"].append(
                    {"chave": key, "sku": sku, "tipo": tipo, "numero": feito.get("numero")}
                )
            depois_fotos = ler_erp(db)
            _conferir_gravado(plano, fotos, depois_fotos)
            depois = {s: f.para_json() for s, f in depois_fotos.items()}
            db.execute(
                f"INSERT INTO {COPIA}(rodada,feito_em,quem,antes,passos,depois) "
                "VALUES (?,?,?,?,?,?)",
                (rodada, erp.now(), quem, _dumps(antes), _dumps(passos), _dumps(depois)),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"estado": "gravado", "passos": passos, "depois": depois_fotos}


def _conferir_gravado(plano: Plano, antes: dict[str, Foto], depois: dict[str, Foto]) -> None:
    novos = {c.codigo: c for c in plano.criar}
    renomes = {cod: d for cod, _, d in plano.renomear}
    for cod in codigos_velhos():
        a, d = antes[cod], depois[cod]
        if d.nome != renomes.get(cod, a.nome):
            raise M534Error(f"{cod}: o nome não ficou o planejado. Nada foi gravado.")
        if (a.tipo, a.pecas, a.custo, a.gtin, a.situacao) != (
            d.tipo,
            d.pecas,
            d.custo,
            d.gtin,
            d.situacao,
        ):
            raise M534Error(f"{cod}: mudaria além do nome. Nada foi gravado.")
        if cod != SAIDA_DE and (a.fisico, a.reservado) != (d.fisico, d.reservado):
            raise M534Error(f"{cod}: o saldo mudaria. Nada foi gravado.")
    for cod, c in novos.items():
        d = depois[cod]
        fv = antes[c.origem]
        if not d.existe or d.nome != c.nome or d.tipo != c.tipo or d.situacao != "active":
            raise M534Error(f"{cod}: não ficou criado como planejado. Nada foi gravado.")
        if _dec(d.custo) != _dec(fv.custo) or d.gtin:
            raise M534Error(f"{cod}: custo ou EAN diferente do planejado. Nada foi gravado.")
        if {p["sku"]: _dec(p["quantity"]) for p in d.pecas} != {
            p["sku"]: _dec(p["quantity"]) for p in c.pecas
        }:
            raise M534Error(f"{cod}: a Estrutura não ficou a planejada. Nada foi gravado.")
        if (d.origem or None) != (c.bling or None):
            raise M534Error(f"{cod}: o número do Bling não ficou o planejado. Nada foi gravado.")
        if d.categoria != fv.categoria or d.medidas != fv.medidas:
            raise M534Error(f"{cod}: categoria ou medidas diferentes do 6.9. Nada foi gravado.")
        if (d.fiscal or {}).get("ncm") != (fv.fiscal or {}).get("ncm"):
            raise M534Error(f"{cod}: o NCM da ficha fiscal não veio do 6.9. Nada foi gravado.")
        if c.tipo != "kit" and cod != ENTRADA_EM and _dec(d.fisico):
            raise M534Error(f"{cod}: nasceria com saldo. Nada foi gravado.")
    s_a, s_d = antes[SAIDA_DE], depois[SAIDA_DE]
    if _dec(s_d.fisico) != _dec(s_a.fisico) - QUANTIDADE or _dec(s_d.reservado) != _dec(
        s_a.reservado
    ):
        raise M534Error(f"{SAIDA_DE}: a Saída não ficou a planejada. Nada foi gravado.")
    e_d = depois[ENTRADA_EM]
    if _dec(e_d.fisico) != QUANTIDADE or _dec(e_d.reservado):
        raise M534Error(f"{ENTRADA_EM}: a Entrada não ficou a planejada. Nada foi gravado.")


# --------------------------------------------------------------- desfazer (ERP)


def planejar_desfazer(db, copia: dict | None) -> dict:
    """O que o --desfazer faria no ERP (motivos que param e nomes mexidos depois). Para também
    quando os códigos da M-534 têm reserva de pedido aberto pela M-540 (motivo_reserva_m540)."""
    if not copia:
        return {"copia": None, "parar": [], "nomes": [], "mexidos": [], "excluir": []}
    from app.erp_local.deposits import snapshot

    passos = json.loads(copia["passos"])
    depositos = snapshot(db)
    parar, nomes, mexidos = [], [], []
    chaves = {p["chave"] for p in passos["estoque"]}
    criados = [p["sku"] for p in passos["criar"]]
    for p in passos["renomear"]:
        atual = ler_foto(db, p["sku"], depositos)
        if atual.nome == p["depois"]:
            nomes.append((p["sku"], p["depois"], p["antes"]))
        else:
            mexidos.append(f"{p['sku']}: nome agora {atual.nome!r}")
    reservas = reservas_de_pedido(db, {ENTRADA_EM, SAIDA_DE, *criados})
    if reservas:
        # M-540: o porquê primeiro (a Saída e o Excluir abaixo esbarram nessa reserva).
        parar.append(motivo_reserva_m540(reservas))
    entrada = ler_foto(db, ENTRADA_EM, depositos)
    if entrada.existe and (_dec(entrada.disponivel) or Decimal(0)) < QUANTIDADE:
        parar.append(
            f"{ENTRADA_EM} tem {n(entrada.disponivel)} disponíveis (Estoque {n(entrada.fisico)},"
            f" reservado {n(entrada.reservado)}): não dá para tirar os {QUANTIDADE}."
        )
    fora = _movimentos_fora(db, criados, chaves) if criados else []
    if fora:
        parar.append("Houve lançamento nos códigos 6.52 depois da M-534: " + "; ".join(fora))
    excluir = []
    for sku in criados:
        f = ler_foto(db, sku, depositos)
        if not f.existe:
            continue
        if f.situacao == "deleted":
            continue
        excluir.append((sku, f.versao))
    return {
        "copia": copia,
        "parar": parar,
        "nomes": nomes,
        "mexidos": mexidos,
        "excluir": excluir,
    }


def desfazer_erp(erp, rodada: str, quem: str) -> dict:
    from app.erp_local.bling_mirror import stock_lock

    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(COPIA_SCHEMA)
            copia = ultima_copia(db)
            plano = planejar_desfazer(db, copia)
            if not copia:
                db.rollback()
                return {"estado": "nada a desfazer"}
            if plano["parar"]:
                raise M534Error("Não desfiz: " + " | ".join(plano["parar"]))
            feito: dict = {"estoque": [], "excluidos": [], "nomes": [], "mexidos": plano["mexidos"]}
            for sku, tipo in ((ENTRADA_EM, "S"), (SAIDA_DE, "E")):
                key = f"m534:{rodada}:desfazer:estoque:{tipo}:{sku}"
                r = erp.execute_in(
                    db,
                    key,
                    "stock.own.post",
                    {"sku": sku, "type": tipo, "quantity": QUANTIDADE, "note": OBS_DESFAZER},
                    quem,
                )
                feito["estoque"].append({"chave": key, "sku": sku, "numero": r.get("numero")})
            if plano["excluir"]:
                key = f"m534:{rodada}:desfazer:excluir"
                erp.execute_in(
                    db,
                    key,
                    "product.delete",
                    {"items": [{"sku": s, "version": v} for s, v in plano["excluir"]]},
                    quem,
                )
                feito["excluidos"] = [s for s, _ in plano["excluir"]]
            from app.erp_local import product_details

            for sku, _, nome_antes in plano["nomes"]:
                key = f"m534:{rodada}:desfazer:nome:{sku}"
                versao = product_details.details(db, sku)["version"]
                erp.execute_in(
                    db,
                    key,
                    "product.update",
                    {"sku": sku, "version": versao, "data": {"name": nome_antes}},
                    quem,
                )
                feito["nomes"].append(sku)
            db.execute(
                f"UPDATE {COPIA} SET desfeito_em=?, desfeito=? WHERE id=?",
                (erp.now(), _dumps(feito), copia["id"]),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"estado": "desfeito", **feito}


# --------------------------------------------------------------- gravar e desfazer (DaVinci)


async def _colunas_regras(session) -> list[str]:
    from sqlalchemy import text

    rows = await session.execute(
        text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'produto_regras' AND is_generated = 'NEVER'"
            " ORDER BY ordinal_position"
        ),
        {"s": _schema()},
    )
    return [r[0] for r in rows if r[0] not in NAO_COPIA]


async def _nome_copia(session, dia: date) -> str:
    from sqlalchemy import text

    existentes = {
        r[0]
        for r in await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                " AND table_name LIKE :p"
            ),
            {"s": _schema(), "p": f"{PREFIXO}%"},
        )
    }
    nome, i = f"{PREFIXO}{dia:%Y%m%d}", 1
    while nome in existentes:
        i += 1
        nome = f"{PREFIXO}{dia:%Y%m%d}_{i}"
    return nome


async def gravar_davinci(session, *, dia: date | None = None) -> dict:
    """No DaVinci, numa transação: a trava, a marca, o plano de novo, a cópia e as linhas novas
    (com o Histórico como "Sistema"). Faz o commit; qualquer erro desfaz tudo."""
    from sqlalchemy import text

    from app.historico import sistema as historico_sistema

    try:
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('m534_c17'))"))
        dados = await ler_davinci(session)
        if dados.get("carga"):
            await session.rollback()
            return {"estado": "já gravado", "copia": dados["carga"]}
        plano = planejar_davinci(dados)
        if plano.paradas:
            raise M534Error("Parou no DaVinci: " + " | ".join(plano.paradas))
        copia = await _nome_copia(session, dia or date.today())
        await session.execute(
            text(
                f"CREATE TABLE {_t(copia)} (tabela text NOT NULL, chave text NOT NULL,"
                " origem text NOT NULL, linha jsonb NOT NULL,"
                " gravado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz,"
                " mexido boolean, PRIMARY KEY (tabela, chave))"
            )
        )
        colunas = await _colunas_regras(session)
        lista = ", ".join(f'"{c}"' for c in colunas)
        regras, condicoes, certificados = (
            _t("produto_regras"),
            _t("produto_regra_condicoes"),
            _t("financeiro_suprimento_skus"),
        )
        sem_cert = _t("produto_sem_certificado")
        contagem = {"regras": 0, "condicoes": 0, "certificados": 0, "sem_certificado": 0}
        for par, regra, conds, cert, sem in plano.numeros:
            req = uuid4()
            await historico_sistema.marcar(session, req)
            criadas: list[tuple[str, str, str]] = []  # (tabela, chave, sql do to_jsonb)
            if regra is not None:
                await session.execute(
                    text(
                        f"INSERT INTO {regras} (sku_base, {lista}, ean, atualizado_por,"
                        f" atualizado_em) SELECT :novo, {lista}, NULL, NULL, now()"
                        f" FROM {regras} WHERE sku_base = :velho"
                    ),
                    {"novo": par.novo, "velho": par.velho},
                )
                criadas.append(
                    (
                        "produto_regras",
                        par.novo,
                        f"SELECT to_jsonb(r) FROM {regras} r WHERE sku_base = :chave",
                    )
                )
                contagem["regras"] += 1
            for c in conds:
                await session.execute(
                    text(
                        f"INSERT INTO {condicoes} (sku_base, condicao_id, criado_por, criado_em)"
                        " VALUES (:novo, CAST(:cond AS uuid), NULL, now())"
                    ),
                    {"novo": par.novo, "cond": c["condicao_id"]},
                )
                criadas.append(
                    (
                        "produto_regra_condicoes",
                        f"{par.novo}|{c['condicao_id']}",
                        f"SELECT to_jsonb(r) FROM {condicoes} r WHERE sku_base ="
                        " split_part(:chave, '|', 1) AND condicao_id ="
                        " CAST(split_part(:chave, '|', 2) AS uuid)",
                    )
                )
                contagem["condicoes"] += 1
            if cert:
                await session.execute(
                    text(
                        f"INSERT INTO {certificados} (sku, suprimento_id)"
                        " VALUES (:nova, CAST(:sup AS uuid))"
                    ),
                    {"nova": par.aparelho_novo, "sup": cert["suprimento_id"]},
                )
                criadas.append(
                    (
                        "financeiro_suprimento_skus",
                        par.aparelho_novo,
                        f"SELECT to_jsonb(r) FROM {certificados} r WHERE sku = :chave",
                    )
                )
                contagem["certificados"] += 1
            if sem:
                await session.execute(
                    text(f"INSERT INTO {sem_cert} (sku) VALUES (:nova)"),
                    {"nova": par.aparelho_novo},
                )
                criadas.append(
                    (
                        "produto_sem_certificado",
                        par.aparelho_novo,
                        f"SELECT to_jsonb(r) FROM {sem_cert} r WHERE sku = :chave",
                    )
                )
                contagem["sem_certificado"] += 1
            await historico_sistema.registrar(
                session, req, metodo="PUT", rota=f"/api/produto-regras/{par.novo}", acao=ACAO
            )
            await historico_sistema.desmarcar(session)
            for tabela, chave, sql in criadas:
                await session.execute(
                    text(
                        f"INSERT INTO {_t(copia)} (tabela, chave, origem, linha)"
                        f" VALUES (:tabela, :chave, :origem, ({sql}))"
                    ),
                    {"tabela": tabela, "chave": chave, "origem": par.velho},
                )
        await session.execute(
            text(f"INSERT INTO {_t('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
            {"n": CARGA, "c": copia},
        )
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    return {"estado": "gravado", "copia": copia, **contagem}


_TABELAS_DESFAZER = {
    # tabela → (onde a linha está, o DELETE)
    "produto_regras": ("sku_base = :chave", "produto_regras"),
    "produto_regra_condicoes": (
        "sku_base = split_part(:chave, '|', 1) AND condicao_id ="
        " CAST(split_part(:chave, '|', 2) AS uuid)",
        "produto_regra_condicoes",
    ),
    "financeiro_suprimento_skus": ("sku = :chave", "financeiro_suprimento_skus"),
    "produto_sem_certificado": ("sku = :chave", "produto_sem_certificado"),
}


def _json(valor):
    return json.loads(valor) if isinstance(valor, str) else valor


async def planejar_desfazer_davinci(session) -> dict:
    """O que o --desfazer faria no DaVinci: as linhas que voltam e as mexidas depois."""
    from sqlalchemy import text

    copia = await session.scalar(
        text(f"SELECT copia FROM {_t('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
    )
    # As linhas da tela Compras nos códigos 6.52 (nascidas do Compras copiado): não são apagadas.
    compras = [
        list(r)
        for r in await session.execute(
            text(
                f"SELECT categoria, sku FROM {_t('import_products')}"
                " WHERE lower(btrim(sku)) = ANY(CAST(:novos AS text[])) ORDER BY sku, categoria"
            ),
            {"novos": [c.lower() for c in codigos_novos()]},
        )
    ]
    if not copia:
        return {"copia": None, "voltam": [], "mexidas": [], "compras": compras}
    voltam, mexidas = [], []
    linhas = await session.execute(
        text(
            f"SELECT tabela, chave, origem, linha FROM {_t(copia)} WHERE desfeito_em IS NULL"
            " ORDER BY tabela, chave"
        )
    )
    for tabela, chave, origem, linha in linhas.all():
        onde, nome = _TABELAS_DESFAZER[tabela]
        agora = await session.scalar(
            text(f"SELECT to_jsonb(r) FROM {_t(nome)} r WHERE {onde}"), {"chave": chave}
        )
        if agora is None:
            mexidas.append((tabela, chave, "não existe mais"))
        elif _json(agora) != _json(linha):
            mexidas.append((tabela, chave, "mudada depois da M-534"))
        else:
            voltam.append((tabela, chave, origem))
    return {"copia": copia, "voltam": voltam, "mexidas": mexidas, "compras": compras}


async def desfazer_davinci(session) -> dict:
    """Apaga as linhas que a M-534 criou e que estão como ela deixou (com o Histórico como
    "Sistema"); as mexidas depois ficam e são listadas. Tira a marca. Faz o commit."""
    from sqlalchemy import text

    from app.historico import sistema as historico_sistema

    try:
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('m534_c17'))"))
        plano = await planejar_desfazer_davinci(session)
        copia = plano["copia"]
        if not copia:
            await session.rollback()
            return {"estado": "nada a desfazer"}
        por_numero: dict[str, list] = {}
        for tabela, chave, _origem in plano["voltam"]:
            base = chave.split("|")[0]
            por_numero.setdefault(base, []).append((tabela, chave))
        for base, linhas in sorted(por_numero.items()):
            req = uuid4()
            await historico_sistema.marcar(session, req)
            for tabela, chave in linhas:
                onde, nome = _TABELAS_DESFAZER[tabela]
                await session.execute(
                    text(f"DELETE FROM {_t(nome)} WHERE {onde}"), {"chave": chave}
                )
            await historico_sistema.registrar(
                session, req, metodo="PUT", rota=f"/api/produto-regras/{base}", acao=ACAO_DESFAZER
            )
            await historico_sistema.desmarcar(session)
        await session.execute(
            text(
                f"UPDATE {_t(copia)} SET desfeito_em = now()"
                " WHERE desfeito_em IS NULL"
                " AND (tabela || '/' || chave) = ANY(CAST(:voltam AS text[]))"
            ),
            {"voltam": [f"{t}/{c}" for t, c, _ in plano["voltam"]]},
        )
        await session.execute(
            text(
                f"UPDATE {_t(copia)} SET mexido = true"
                " WHERE desfeito_em IS NULL"
                " AND (tabela || '/' || chave) = ANY(CAST(:mexidas AS text[]))"
            ),
            {"mexidas": [f"{t}/{c}" for t, c, _ in plano["mexidas"]]},
        )
        await session.execute(
            text(f"DELETE FROM {_t('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
        )
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    return {
        "estado": "desfeito",
        "copia": copia,
        "voltaram": len(plano["voltam"]),
        "mexidas": plano["mexidas"],
    }


def _no_davinci(funcao, *, ler_so=False):
    """Roda `funcao(session)` numa sessão do DaVinci (app.db), fechando a conexão no fim."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                if ler_so:
                    conexao = await session.connection()
                    await conexao.exec_driver_sql("SET TRANSACTION READ ONLY")
                try:
                    return await funcao(session)
                finally:
                    if ler_so:
                        await session.rollback()
        finally:
            await engine.dispose()

    return asyncio.run(run())


# --------------------------------------------------------------- a linha de comando


def _argumentos(argv=None):
    p = argparse.ArgumentParser(description="M-534: Uranyx C17 dividido em 6.9 e 6.52 (simula)")
    p.add_argument("--database", required=True, type=Path)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    p.add_argument("--desfazer", action="store_true", help="desfaz pela cópia (com --gravar)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--so-erp", action="store_true", help="só o ERP")
    g.add_argument("--so-davinci", action="store_true", help="só o DaVinci")
    p.add_argument("--quem", default=ATOR, help="quem aparece na Movimentação e no histórico")
    p.add_argument("--davinci-json", help="o DaVinci de um arquivo (não grava no DaVinci)")
    return p.parse_args(argv)


def _ler_davinci(args) -> dict:
    if args.davinci_json:
        return json.loads(Path(args.davinci_json).read_text(encoding="utf-8"))
    return ler_davinci_so_leitura()


def rodar(args, out=None) -> int:
    from app.erp_local.bling_mirror import stock_stopped
    from app.erp_local.core import ERPError, text

    quem = text(args.quem, "quem", 120)
    davinci = _ler_davinci(args)
    db = abrir_leitura(args.database)
    try:
        db.execute("BEGIN")
        if args.desfazer:
            copia = ultima_copia(db)
            erp_plano = planejar_desfazer(db, copia)
        else:
            gravada = ultima_copia(db)
            fotos = ler_erp(db)
            plano = planejar(
                fotos,
                davinci,
                gravada=gravada,
                ids_usados=ids_usados(db),
                ponte_cortada=stock_stopped(db),
            )
            pdv = planejar_davinci(davinci)
            pecas = ler_pecas(db)
            antes = dict(fotos)
    finally:
        db.close()

    titulo = "M-534 — Uranyx C17 dividido em 6.9 e 6.52"
    if args.desfazer:
        print(f"{titulo} — DESFAZER" + ("" if args.gravar else " (SIMULAÇÃO)"), file=out)
        _imprimir_desfazer(args, erp_plano, out)
        if not args.gravar:
            print("\nSIMULAÇÃO: nada foi desfeito. Para desfazer: --desfazer --gravar.", file=out)
            return 0
        return _executar_desfazer(args, quem, erp_plano, out)

    print(f"{titulo} — " + ("GRAVAR" if args.gravar else "SIMULAÇÃO (nada é gravado)"), file=out)
    print(
        f"Lido em {datetime.now(UTC):%Y-%m-%d %H:%M} UTC; DaVinci: "
        + (f"arquivo {args.davinci_json}" if args.davinci_json else "banco (só leitura)"),
        file=out,
    )
    imprimir(plano, pdv, davinci, out)
    print("", file=out)
    imprimir_lista("6) ANTES (agora):", antes, out)
    if not args.gravar:
        depois = previsto(plano, pecas)
        print("", file=out)
        imprimir_lista("6) DEPOIS (previsto):", depois, out)
        print(
            "\nSIMULAÇÃO: nada foi gravado. Para gravar: --gravar"
            + (" (vai PARAR: veja as conferências)." if plano.paradas or pdv.paradas else "."),
            file=out,
        )
        return 0
    if plano.paradas or pdv.paradas:
        print("\nPAROU: nada foi gravado (veja as conferências).", file=out)
        return 1

    from app.erp_local.core import LocalERP

    rodada = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:6]
    print(f"\nGRAVANDO (rodada {rodada}, quem: {quem})", file=out)
    if not args.so_davinci:
        path = Path(args.database).resolve(strict=True)  # nunca cria um banco novo
        erp = LocalERP(path)
        try:
            r = gravar_erp(erp, plano, davinci, rodada, quem)
        except (M534Error, ERPError, sqlite3.Error) as error:
            print(f"ERP: PAROU, nada foi gravado no ERP — {error}", file=out)
            return 1
        if r["estado"] == "já gravado":
            print(f"ERP: já estava gravado (rodada {r['copia']['rodada']}); pulado.", file=out)
        else:
            for p in r["passos"]["estoque"]:
                print(
                    f"ERP: {'Saída' if p['tipo'] == 'S' else 'Entrada'} {p['numero']} de"
                    f" {QUANTIDADE} em {p['sku']}",
                    file=out,
                )
            print(
                f"ERP: GRAVADO — {len(r['passos']['renomear'])} nomes, "
                f"{len(r['passos']['criar'])} códigos novos. Cópia na tabela {COPIA} de {path}.",
                file=out,
            )
    if not args.so_erp:
        if args.davinci_json:
            print("DaVinci: não gravado (lido de arquivo).", file=out)
        else:
            try:
                r = _no_davinci(gravar_davinci)
            except Exception as error:  # noqa: BLE001 - a mensagem vai para quem roda
                print(
                    "DaVinci: PAROU, nada foi gravado no DaVinci — "
                    f"{type(error).__name__}: {error}. O ERP fica como está; rode de novo"
                    " --gravar (a parte já gravada é pulada).",
                    file=out,
                )
                return 1
            if r["estado"] == "já gravado":
                print(f"DaVinci: já estava gravado (cópia {r['copia']}); pulado.", file=out)
            else:
                print(
                    f"DaVinci: GRAVADO — {r['regras']} regras, {r['condicoes']} condições,"
                    f" {r['certificados']} certificados, {r['sem_certificado']} 'sem"
                    f" certificado'. Cópia em {_schema()}.{r['copia']}.",
                    file=out,
                )
    db = abrir_leitura(args.database)
    try:
        db.execute("BEGIN")
        depois = ler_erp(db)
    finally:
        db.close()
    print("", file=out)
    imprimir_lista("6) DEPOIS (gravado):", depois, out)
    return 0


def _imprimir_desfazer(args, erp_plano, out) -> None:
    copia = erp_plano["copia"]
    if args.so_davinci:
        pass
    elif not copia:
        print("ERP: nada a desfazer (nenhuma gravação da M-534 sem desfazer).", file=out)
    else:
        print(f"ERP: a gravação da rodada {copia['rodada']} ({copia['feito_em'][:16]}):", file=out)
        if erp_plano["parar"]:
            print("   NÃO DÁ PARA DESFAZER:", file=out)
            for m in erp_plano["parar"]:
                print(f"     - {m}", file=out)
        print(
            f"   Saída de {QUANTIDADE} do {ENTRADA_EM} e Entrada de {QUANTIDADE} no {SAIDA_DE}"
            f" (observação {OBS_DESFAZER!r})",
            file=out,
        )
        print(
            f"   Excluir {len(erp_plano['excluir'])} códigos 6.52: "
            + ", ".join(s for s, _ in erp_plano["excluir"]),
            file=out,
        )
        print(f"   Nomes do 6.9 que voltam: {len(erp_plano['nomes'])}", file=out)
        for m in erp_plano["mexidos"]:
            print(f"   fica (mexido depois): {m}", file=out)
    if args.so_erp or args.davinci_json:
        return
    try:
        plano = _no_davinci(planejar_desfazer_davinci, ler_so=True)
    except Exception as error:  # noqa: BLE001
        print(f"DaVinci: não consegui ler — {type(error).__name__}: {error}", file=out)
        return
    if not plano["copia"]:
        print("DaVinci: nada a desfazer (a marca c17_m534 não está gravada).", file=out)
        return
    print(
        f"DaVinci: cópia {plano['copia']}: {len(plano['voltam'])} linhas saem;"
        f" {len(plano['mexidas'])} ficam (mexidas depois).",
        file=out,
    )
    for tabela, chave, motivo in plano["mexidas"]:
        print(f"   fica: {tabela} {chave} ({motivo})", file=out)
    if plano["compras"]:
        print(
            "   Tela Compras: "
            + ", ".join(f"{DEPTO.get(c, c)} {sku}" for c, sku in plano["compras"])
            + " NÃO são apagadas (regra da M-519): com o Compras do 6.52 de volta a Não, saem da"
            " tela e da contagem; com quantidade em lote aberto, ficam até o lote fechar.",
            file=out,
        )


def _executar_desfazer(args, quem, erp_plano, out) -> int:
    from app.erp_local.core import ERPError, LocalERP

    rodada = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:6]
    print(f"\nDESFAZENDO (rodada {rodada}, quem: {quem})", file=out)
    if not args.so_davinci and erp_plano["copia"]:
        erp = LocalERP(Path(args.database).resolve(strict=True))
        try:
            r = desfazer_erp(erp, rodada, quem)
        except (M534Error, ERPError, sqlite3.Error) as error:
            print(f"ERP: PAROU, nada foi desfeito no ERP — {error}", file=out)
            return 1
        print(
            f"ERP: {r['estado'].upper()} — estoque {[e['numero'] for e in r.get('estoque', [])]},"
            f" {len(r.get('excluidos', []))} códigos excluídos, {len(r.get('nomes', []))} nomes"
            " de volta.",
            file=out,
        )
    if not args.so_erp and not args.davinci_json:
        try:
            r = _no_davinci(desfazer_davinci)
        except Exception as error:  # noqa: BLE001
            print(f"DaVinci: PAROU — {type(error).__name__}: {error}", file=out)
            return 1
        print(
            f"DaVinci: {r['estado'].upper()}"
            + (f" — {r['voltaram']} linhas saíram" if r["estado"] == "desfeito" else ""),
            file=out,
        )
    return 0


def main(argv=None) -> int:
    from app.erp_local.core import ERPError

    try:
        return rodar(_argumentos(argv))
    except (M534Error, ERPError, sqlite3.Error, FileNotFoundError) as error:
        print(f"Parei: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
