"""Os lotes abertos da Compras, guardados no ERP (M-624, 07/12/2026).

Pedido do dono (Prévia 114, aprovada em 07/12/2026): "Um produto que está num lote aberto da Compras
(mercadoria a caminho) pode ser excluído? ... b) Não pode. O sistema recusa a exclusão até o lote
fechar."

Quem tem os lotes é o DaVinci (import_lotes/import_lote_items da tela Compras). O serviço do ERP
não lê o banco do DaVinci; só o robô (erp_worker, ERP_READ_TRANSPORT=local) lê. Como as tags de
envio (tags_envio.py, M-355), o robô lê os lotes no começo de cada volta e, na volta completa, de
novo logo depois da leitura das lojas (service_loop.main), só leitura, e guarda aqui a última
leitura, com a hora (`lida_em`). Leitura que falha não apaga a anterior e nunca para a rodada.

O product.delete (product_actions._remove) e a rota POST /api/erp-local/produtos/recusas usam a
MESMA função (`recusas`). Sem cópia (o robô nunca leu) ou com cópia mais velha que `VALIDADE`, as
duas recusam tudo com `AVISO`: nada é excluído.

Regras do pedido: código exato, com a tag e sem diferenciar maiúscula (dg115.ci é outro produto
que dg115.sp; DG115.CI = dg115.ci); quantidade maior que 0 em lote aberto (sem data de fechamento);
lotes em ordem alfabética; números como 1.535; nunca citar o Bling. Kit não tem lote: o código do
kit (dg115.ci+a001.ci) não está em lote nenhum e passa.
"""

import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from app.erp_local.core import ERPError, dumps, sku_key

log = logging.getLogger("erp.lotes_abertos")

TABLE = (
    "CREATE TABLE IF NOT EXISTS compras_lotes_abertos (id INTEGER PRIMARY KEY CHECK(id=1),"
    " linhas TEXT NOT NULL, lida_em TEXT NOT NULL)"
)
# 07/12/2026 (M-624): a mesma leitura da tela Compras (routers/importacao.list_products e
# list_lotes): lote aberto = import_lotes.fechamento vazio; a quantidade do código no lote = a do
# import_lote_items da linha (import_products.sku), somada por código e lote; só a maior que 0.
# Um valor JSON (bling_mirror.read_local): [[código, lote, quantidade], ...]. O teste
# tests/test_lotes_abertos_m624.py confere, num banco de teste, que dá o mesmo que a tela mostra.
# 07/12/2026 (M-624): lote sem nome (a API aceita nome em branco) vira "(sem nome)": o produto
# continua recusado e a leitura não é descartada inteira (o que travaria toda exclusão).
LOTES_SQL = (
    "SELECT coalesce(json_agg(json_build_array(x.codigo, x.lote, x.quantidade)"
    " ORDER BY x.codigo, x.lote),'[]') FROM ("
    "SELECT lower(btrim(p.sku)) AS codigo, coalesce(nullif(btrim(l.nome),''),'(sem nome)') AS lote,"
    " sum(i.quantidade) AS quantidade"
    " FROM davinci.import_lote_items i"
    " JOIN davinci.import_lotes l ON l.id=i.lote_id"
    " JOIN davinci.import_products p ON p.id=i.product_id"
    " WHERE l.fechamento IS NULL AND btrim(p.sku)<>''"
    " GROUP BY 1,2 HAVING sum(i.quantidade)>0) x"
)
# 07/12/2026 (M-624): por quanto tempo a cópia vale. Medido no histórico de leituras das lojas do
# robô (ingest_runs do ERP, 06/11 a 07/12/2026, só leitura; o começo de cada volta): a volta rápida
# (pedidos de ML, Shopee e TikTok) vem a cada ~2 min (3,4 min em 95% das vezes) e a completa a cada
# ~3 min (5,1 min em 95%). Mas uma vez por dia, perto do meio-dia de Brasília (14:20 a 15:10 UTC),
# a releitura diária da Shopee deixa a volta completa bem mais lenta: entre o começo de uma volta e
# o da seguinte, 18 min em 11/11 (só a leitura das lojas levou 16,8 min), 14,5 min em 13/11, 13,4
# em 12/11, 11,7 em 30/11 e 14,2 em 07/12. Por isso o robô lê os lotes no começo de cada volta e,
# na completa, de novo logo depois das lojas (service_loop.main), mas a leitura das lojas sozinha
# já passa de 15 min num dia como 11/11. 30 min = quase o dobro da volta mais lenta vista: passou
# disso, o robô parou, travou ou está sendo publicado (24/11, ~34 min sem volta durante uma
# publicação), e a cópia não serve para liberar exclusão.
VALIDADE = timedelta(minutes=30)
AVISO = "Não deu para conferir os lotes da Compras agora. Tente de novo."
ESTOQUE = "{n} no estoque"
NO_LOTE = "{n} no lote {lote}"


def _linhas_validas(valor):
    """A leitura do DaVinci, conferida: [[código, lote, quantidade > 0], ...]. Formato estranho =
    leitura que falhou (a cópia anterior fica)."""
    if not isinstance(valor, list):
        raise ValueError("lotes: resposta não é lista")
    linhas = []
    for item in valor:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError("lotes: linha fora do formato")
        codigo, lote, quantidade = item
        if not isinstance(codigo, str) or not codigo.strip():
            raise ValueError("lotes: código vazio")
        if not isinstance(lote, str) or not lote.strip():
            raise ValueError("lotes: lote vazio")
        if isinstance(quantidade, bool) or not isinstance(quantidade, int) or quantidade <= 0:
            raise ValueError("lotes: quantidade inválida")
        linhas.append([sku_key(codigo), lote.strip(), quantidade])
    return linhas


def guardar(erp, linhas):
    """Grava a leitura (já conferida) com a hora de agora: a cópia que o ERP consulta."""
    with erp.connection() as db:
        db.execute(TABLE)
        db.execute(
            "INSERT OR REPLACE INTO compras_lotes_abertos VALUES (1,?,?)",
            (dumps(linhas), erp.now()),
        )


def atualizar(erp, reader=None):
    """Lê os lotes abertos no DaVinci (só leitura) e guarda, com a hora, a cada volta do robô (e,
    na completa, de novo depois das lojas), mesmo sem mudança (a hora diz que a cópia está em
    dia). Sem resposta ou com resposta estranha, fica a última leitura; nunca para a rodada do
    robô."""
    try:
        if reader is None:
            from app.erp_local.bling_mirror import read_local as reader
        guardar(erp, _linhas_validas(reader(LOTES_SQL)))
    except Exception as error:  # noqa: BLE001 - a rodada segue, com a última cópia lida
        log.warning("lotes abertos da Compras não lidos: %s", type(error).__name__)


def copia(db, agora=None):
    """{código (sem diferenciar maiúscula): {lote: quantidade}} da última leitura do robô. Sem
    cópia, ilegível ou mais velha que VALIDADE: ERPError com AVISO (quem chama recusa tudo)."""
    try:
        row = db.execute("SELECT linhas,lida_em FROM compras_lotes_abertos WHERE id=1").fetchone()
    except sqlite3.OperationalError:  # o robô nunca leu
        row = None
    try:
        lida = datetime.fromisoformat(row[1])
        if lida.tzinfo is None:
            raise ValueError("lida_em sem fuso")
        idade = (agora or datetime.now(UTC)) - lida
        if abs(idade) > VALIDADE:
            raise ValueError("cópia velha")
        por_codigo = {}
        for codigo, lote, quantidade in _linhas_validas(json.loads(row[0])):
            lotes = por_codigo.setdefault(codigo, {})
            lotes[lote] = lotes.get(lote, 0) + quantidade
        return por_codigo
    except (TypeError, ValueError):  # sem linha, JSON quebrado ou velha
        raise ERPError("compras_lotes", AVISO, 409) from None


def numero(valor):
    """Como o pedido escreve: 1535 → "1.535"; 2,5 → "2,5"; -3 → "-3"."""
    valor = Decimal(valor)
    sinal = "-" if valor < 0 else ""
    inteiro, _, fracao = format(abs(valor).normalize(), "f").partition(".")
    texto = f"{int(inteiro):,}".replace(",", ".")
    return sinal + texto + ("," + fracao if fracao else "")


def _juntar(partes):
    if len(partes) == 1:
        return partes[0]
    return ", ".join(partes[:-1]) + " e " + partes[-1]


def motivo(estoque, lotes):
    """A frase do pedido. `estoque` = número do cadastro (None = sem estoque); `lotes` = {lote:
    quantidade} dos lotes abertos, em ordem alfabética na frase."""
    partes = [ESTOQUE.format(n=numero(estoque))] if estoque is not None else []
    ordem = sorted(lotes, key=lambda lote: (lote.casefold(), lote))
    partes += [NO_LOTE.format(n=numero(lotes[lote]), lote=lote) for lote in ordem]
    texto = "Tem " + _juntar(partes)
    if not ordem:
        return texto + "."
    if len(ordem) == 1:
        return texto + " da Compras, que ainda está aberto."
    return texto + " da Compras, que ainda estão abertos."


def _quantidade(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def estoque(db, sku):
    """O estoque do código no cadastro, com a MESMA trava do product.delete
    (product_actions._require_no_stock: físico ou reservado diferente de 0 em algum depósito).
    None = sem estoque. O número é o físico somado nos depósitos; sem físico, o reservado."""
    linhas = db.execute("SELECT physical,reserved FROM r_balances WHERE sku=?", (sku,)).fetchall()
    fisico = [_quantidade(r[0]) for r in linhas]
    reservado = [_quantidade(r[1]) for r in linhas]
    if not any(fisico) and not any(reservado):
        return None
    return sum(fisico, Decimal(0)) or sum(reservado, Decimal(0))


def _cadastro(db):
    """{código sem diferenciar maiúscula: [códigos como estão gravados, em ordem]}."""
    gravados = {}
    for sku, nome in db.execute("SELECT sku,name FROM r_products ORDER BY sku"):
        gravados.setdefault(sku_key(sku), []).append((sku, nome))
    return gravados


def recusas(db, skus, *, com_estoque=True, agora=None):
    """[{sku, nome, motivo}] dos códigos (com a tag) que a exclusão recusa: quantidade em lote
    aberto da Compras e, com `com_estoque`, estoque no cadastro. Uma vez cada, na ordem pedida, com
    o código como está gravado. Código que não está no cadastro não dá erro (fica de fora). Só lê.
    Sem a cópia dos lotes em dia: ERPError com AVISO, para tudo."""
    lotes = copia(db, agora)
    cadastro = _cadastro(db)
    saida, vistos = [], set()
    for pedido in skus:
        digitado = str(pedido or "").strip()
        achados = cadastro.get(sku_key(digitado), [])
        if not achados:
            continue
        # O idêntico primeiro; entre parecidos, o menor (como core.sku_taken).
        sku, nome = next((a for a in achados if a[0] == digitado), achados[0])
        if sku in vistos:
            continue
        vistos.add(sku)
        no_estoque = estoque(db, sku) if com_estoque else None
        em_lote = lotes.get(sku_key(sku), {})
        if no_estoque is None and not em_lote:
            continue
        saida.append({"sku": sku, "nome": nome, "motivo": motivo(no_estoque, em_lote)})
    return saida


def recusar_exclusao(db, skus):
    """07/12/2026 (M-624): a parte do lote do product.delete (tudo ou nada). Um recusado: a frase
    do pedido; mais de um: cada frase com o código na frente."""
    achadas = recusas(db, skus, com_estoque=False)
    if not achadas:
        return
    if len(achadas) == 1:
        texto = achadas[0]["motivo"]
    else:
        texto = " ".join(f"{r['sku']}: {r['motivo']}" for r in achadas)
    raise ERPError("product_in_open_lot", texto, 409)


def rota(erp, body):
    """POST /api/erp-local/produtos/recusas {skus} → {recusas: [{sku, nome, motivo}]}. Só lê."""
    from app.erp_local.product_actions import BATCH_LIMIT

    skus = body.get("skus") if isinstance(body, dict) else None
    if (
        not isinstance(skus, list)
        or len(skus) > BATCH_LIMIT
        or not all(isinstance(s, str) and len(s) <= 120 for s in skus)
    ):
        raise ERPError("invalid_skus", f"Informe de 0 a {BATCH_LIMIT} códigos.")
    with erp.connection() as db:
        db.execute("BEGIN")
        return {"recusas": recusas(db, skus)}
