"""M-1019 (Prévia 178, 17/12/2026): a plataforma e o número do pedido NA PLATAFORMA dos pedidos que
o quadro do produto mostra (GET /api/erp-local/stock-movements, campo `pedidos`).

    dos_pedidos(db, {"314893", "314711"})
    → {"314893": {"canal": "temu", "plataforma": "Temu", "numero_loja": "PO-029-…"}, …}

Uma leitura leve por abertura do quadro, só dos números que vão na resposta, em pedaços de no
máximo 500, NUNCA store_sales_filtros.rows (que lê e calcula o hash das tabelas inteiras):

  * o número na plataforma: bling_mirror_orders.store_number (o numeroloja do Bling,
    bling_mirror.ORDERS_SQL), o mesmo número que a coluna Número da Pedidos mostra e que as Saídas
    da Movimentação usam (services/estoque_movimentacao.py, M-1017);
  * o canal: o da cópia dos Objetos de postagem (bling_object_orders.channel, a loja do pedido no
    DaVinci, a mesma regra da M-1017). Medido na produção em 17/12/2026: cobre 5.559 dos 5.585
    pedidos do espelho e concorda em todos com a leitura das contas; 200 números em ~10 ms. Para o
    que faltar, a leitura das contas (native_order_observations pelo external_id: o índice começa
    pelo canal, então a busca varre o índice, ~130 ms para 200 números com 135 mil linhas; por isso
    só para o resto). Sem nenhum dos dois, store_sales._copy_channel ("PO-…" é Temu);
  * o nome: o do cadastro Plataforma (plataformas.nome_da_plataforma).

Fica fora do mapa (a tela mantém o "V" + nº do Bling): o número que não está no espelho (pedido de
mais de 30 dias, venda presencial), o número na plataforma vazio ou igual ao do Bling e o canal que
não se sabe. Erro de leitura: {} — o histórico nunca cai por isso.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from app.erp_local import plataformas

PEDACO = 500


def _ler(db, sql, valores):
    """As linhas de `sql` (com um IN (%s)) para os valores, em pedaços de PEDACO."""
    out = []
    for i in range(0, len(valores), PEDACO):
        parte = valores[i : i + PEDACO]
        out.extend(db.execute(sql % ",".join("?" * len(parte)), parte).fetchall())
    return out


def _canais_dos_objetos(db, numeros):
    """{nº do Bling: (canal, loja no Bling)} da cópia dos Objetos de postagem; sem ela, {}."""
    try:
        linhas = _ler(
            db,
            "SELECT number, channel, store FROM bling_object_orders WHERE number IN (%s)"
            " ORDER BY number, order_id",
            numeros,
        )
    except sqlite3.Error:
        return {}
    out = {}
    for numero, canal, loja in linhas:
        antes = out.get(numero)
        if antes is None or (not antes[0] and canal):
            out[numero] = (str(canal or "").strip(), str(loja or "").strip())
    return out


def _canais_das_contas(db, numeros_loja):
    """{número na plataforma: canal} da leitura das contas; sem ela, {}."""
    if not numeros_loja:
        return {}
    try:
        linhas = _ler(
            db,
            "SELECT external_id, channel FROM native_order_observations WHERE external_id IN (%s)",
            numeros_loja,
        )
    except sqlite3.Error:
        return {}
    out = {}
    for externo, canal in linhas:
        if canal and externo not in out:
            out[externo] = str(canal).strip()
    return out


def dos_pedidos(db, numeros: Iterable) -> dict[str, dict[str, str]]:
    """{nº do Bling: {canal, plataforma, numero_loja}} dos números pedidos (ver o topo)."""
    from app.erp_local.store_sales import _copy_channel

    pedidos = sorted({str(n).strip() for n in numeros if n is not None and str(n).strip()})
    if not pedidos:
        return {}
    try:
        loja = {}
        for numero_loja, numero in _ler(
            db,
            "SELECT store_number, number FROM bling_mirror_orders WHERE number IN (%s)"
            " ORDER BY store_number",
            pedidos,
        ):
            numero_loja = str(numero_loja or "").strip()
            if numero_loja and numero_loja != numero:
                loja.setdefault(numero, numero_loja)
        if not loja:
            return {}
        objetos = _canais_dos_objetos(db, sorted(loja))
        # Só o que os Objetos não deram vai às contas (a busca por external_id varre o índice);
        # "PO-" é Temu de qualquer jeito (_copy_channel), sem ler nada.
        faltam = sorted(
            {
                loja[n]
                for n in loja
                if not (objetos.get(n) or ("", ""))[0] and not loja[n].startswith("PO-")
            }
        )
        contas = _canais_das_contas(db, faltam)
        lista = plataformas.plataformas_do_cadastro(db)
    except sqlite3.Error:
        return {}
    out = {}
    for numero, numero_loja in loja.items():
        canal, conta = objetos.get(numero) or ("", "")
        canal = canal or contas.get(numero_loja) or _copy_channel(conta, numero_loja) or ""
        codigo = plataformas.codigo_da_plataforma(canal)
        if not codigo:
            continue
        out[numero] = {
            "canal": codigo,
            "plataforma": plataformas.nome_da_plataforma(codigo, lista),
            "numero_loja": numero_loja,
        }
    return out
