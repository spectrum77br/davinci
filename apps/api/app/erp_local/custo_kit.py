"""O Custo do kit é a soma das peças (11/12/2026).

Marco, depois de ligar o Custo do Estoque › Produtos à Compras, à Vendas e ao custo carimbado nos
pedidos (Margem e Conciliação): "Faço o kit seguir a soma das peças no Estoque e na Vendas?" —
"Sim, faz".

O kit guardava um custo à parte (product_pricing), que não acompanhava as peças: mudado o custo
de uma mala, o conjunto continuava com o número de antes. Em 11/12, 529 dos 1.518 kits da base
tinham esse número diferente da soma das peças — e a soma é o custo que o Bling tem em 1.717 dos
1.718 kits que existem nos dois (o outro é o kit de um produto com o custo mudado aqui).

Agora quem lê o produto (a lista, o produto aberto, o CSV que a Vendas e a Compras leem, a API
compatível) recebe no kit a soma de Qtde × Custo de cada peça — a mesma conta da aba Estrutura e
do Excel da lista (M-460). Com peça sem custo guardado, ou kit sem peça: vale o custo guardado no
kit, como antes. Nada é regravado: o número guardado no kit fica onde está.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

_CASAS = Decimal("0.0001")


def _numero(valor) -> Decimal | None:
    texto = "" if valor is None else str(valor).strip()
    if not texto:
        return None
    try:
        numero = Decimal(texto)
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def pela_soma(components, custos) -> str | None:
    """A soma de Qtde × Custo das peças, com quatro casas como o custo é guardado. `custos`:
    {código: custo guardado}. None quando não há peça, ou alguma está sem custo guardado ou com
    quantidade que não é um número acima de zero: aí vale o custo guardado no próprio kit."""
    total = Decimal(0)
    alguma = False
    for peca in components or ():
        custo = _numero(custos.get(peca.get("sku")))
        quantidade = _numero(peca.get("quantity"))
        if custo is None or custo < 0 or quantidade is None or quantidade <= 0:
            return None
        total += custo * quantidade
        alguma = True
    return str(total.quantize(_CASAS)) if alguma else None
