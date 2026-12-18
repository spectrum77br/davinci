"""O valor do Estoque de cada número, num dia (M-1062, Prévia 156, 17/12/2026). Só lê.

Para o Financeiro › Valuation do DaVinci (aba Dashboard e a tabela por categoria do Resumo): o
"estoque que sobrou" no fim de um período, para o "% vendido do estoque" e os "Meses para vender o
estoque". A rota é GET /api/erp-local/inventory/values?ate=AAAA-MM-DD (api.py).

A conta de cada (produto, depósito) é a de procurement.pool: o valor gravado em `inventory_values`
(o custo médio da Compras); sem linha, o físico × o Custo do produto (`product_pricing`); custo
desconhecido (gravado vazio, físico negativo ou sem Custo) é desconhecido. Somam-se os depósitos
que entram no total (os de Cadastros › Depósitos marcados para ficar fora do total, não; hoje,
nenhum). Um número com uma parte desconhecida fica desconhecido (como core.balance_total).

O dia: `ate` de hoje em diante (São Paulo), o valor de agora. Dia passado: o de agora menos os
`value_delta` de `inventory_cost_entries` (procurement.track_cost) gravados depois do fim daquele
dia em São Paulo (created_at em UTC); uma entrada sem valor deixa o par desconhecido.

A chave é o número (numero.numero: o código sem a tag de envio de cada peça, com a lista de
Cadastros › Tag de envio guardada aqui), em minúsculas, como o DaVinci pede.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.erp_local import access, deposits, tags_envio
from app.erp_local.numero import numero

ZONA = ZoneInfo("America/Sao_Paulo")
# Quem lê (revisão da M-1062): o valor gravado é o custo médio da Compras, que o /state só mostra
# a administradores e a quem tem a área Compras (access.STATE_AREAS["procurement"]). A rota dá o
# mesmo a eles e ao próprio DaVinci, que chama pela rede interna com o ator de
# services/pedidos_consulta (ATOR_ERP; o Caddy apaga o X-ERP-Actor do navegador e a Valuation de lá
# já exige admin e a senha). Quem só acompanha ou não tem a área, não.
ATOR_DAVINCI = "davinci-api/pedidos-consulta"


def pode_ler(db, actor, role) -> bool:
    if actor == ATOR_DAVINCI:
        return True
    pessoa = access.who(db, actor, role)
    return bool(pessoa) and (
        pessoa["admin"] or access.STATE_AREAS["procurement"] in pessoa["areas"]
    )


def hoje() -> date:
    return datetime.now(ZONA).date()


def corte(ate: date) -> str:
    """O fim do dia `ate` em São Paulo, em UTC, no formato de erp.now() (isoformat)."""
    fim = datetime.combine(ate + timedelta(days=1), time(0), tzinfo=ZONA)
    return fim.astimezone(UTC).isoformat()


def _decimal(valor) -> Decimal | None:
    if valor is None:
        return None
    try:
        numero_ = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return numero_ if numero_.is_finite() else None


def _de_agora(gravado, tem_linha: bool, fisico: Decimal, custo) -> Decimal | None:
    """procurement.pool, com o que já foi lido: a linha de inventory_values; sem ela, o físico ×
    o Custo (0 com o físico zerado; físico negativo ou sem Custo, desconhecido)."""
    if tem_linha:
        return _decimal(gravado)
    preco = _decimal(custo)
    if preco is not None and fisico >= 0:
        return fisico * preco
    if fisico == 0:
        return Decimal(0)
    return None


def valores(db, ate: date | None = None, dia_de_hoje: date | None = None) -> dict[str, str | None]:
    """{número: valor (texto com ponto) ou None (custo desconhecido)} do Estoque no fim de `ate`
    (None ou de hoje em diante: agora)."""
    tags = tags_envio.lidas(db)
    fora = {d["id"] for d in deposits.snapshot(db) if d["exclude_from_total"]}
    custos = {r[0]: r[1] for r in db.execute("SELECT sku,cost_price FROM product_pricing")}
    gravados = {
        (r[0], r[1]): r[2] for r in db.execute("SELECT sku,depot,value FROM inventory_values")
    }
    fisicos: dict[tuple[str, str], Decimal] = {}
    for sku, depot, fisico in db.execute("SELECT sku,depot,physical FROM balances"):
        fisicos[(sku, depot)] = _decimal(fisico) or Decimal(0)
    # O que mudou depois do fim do dia pedido: volta-se de agora até lá.
    volta: dict[tuple[str, str], Decimal | None] = {}
    if ate is not None and ate < (dia_de_hoje or hoje()):
        for sku, depot, delta in db.execute(
            "SELECT sku,depot,value_delta FROM inventory_cost_entries WHERE created_at > ?",
            (corte(ate),),
        ):
            chave = (sku, depot)
            antes = volta.get(chave, Decimal(0))
            mudou = _decimal(delta)
            volta[chave] = None if antes is None or mudou is None else antes + mudou
    saida: dict[str, Decimal | None] = {}
    for chave in sorted(set(gravados) | set(fisicos) | set(volta)):
        sku, depot = chave
        if depot in fora:
            continue
        valor = _de_agora(
            gravados.get(chave), chave in gravados, fisicos.get(chave, Decimal(0)), custos.get(sku)
        )
        if chave in volta:
            mudou = volta[chave]
            valor = None if valor is None or mudou is None else valor - mudou
        n = numero(sku, tags)
        if n in saida and saida[n] is None:
            continue
        saida[n] = None if valor is None else saida.get(n, Decimal(0)) + valor
    return {n: (None if v is None else str(v.quantize(Decimal("0.01")))) for n, v in saida.items()}
