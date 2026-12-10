"""Quem fica com a peça quando o saldo do Bling fica negativo — FIFO.

O `saldoVirtualTotal` do Bling é o físico menos a reserva de TODOS os pedidos
que seguram peça (Em aberto / Em digitação). Saldo negativo diz que FALTA
peça, mas não diz pra quem: o pedido mais antigo já está com a dele reservada
— quem estourou o saldo foram os mais novos.

O check antigo mandava pra Aguardando Cancelamento TODO pedido do lote com o
SKU negativo. O mais antigo, conferido primeiro, ia embora, soltava a reserva
(a 83955 não reserva) e o novo passava com a peça dele (Eduardo 30/10: "ao
invés de mudar os que estão negativos, ele muda os que já estão RESERVADOS, e
os negativos deixa").

Regra: déficit D da peça; anda do pedido MAIS NOVO pro mais antigo (ordem de
entrada no Bling — o `bling_id` —, que é a ordem em que a reserva foi feita;
a data da venda não serve: pedido vendido ontem que o marketplace só soltou
hoje reservou depois) marcando como negativo até cobrir D. Pedido
marcado solta TODAS as peças dele (vai inteiro pra 83955), então desconta de
todas. Quem já está com a peça garantida (Em digitação, ou Em aberto já na
fila da NF) nunca é o negativo. Pedido que NÃO segura peça no Bling (ex.: já
em Aguardando Cancelamento) não tem reserva pra defender: saldo negativo
basta, como antes.

O déficit é −saldo virtual. Com o saldo FÍSICO em mãos, é o que os pedidos que
o espelho conhece pedem além do físico — reserva de pedido que o espelho ainda
não viu (ingest atrasado: em 30/10 os pedidos de 29/10 entraram de uma vez e
o mais antigo era conferido contra o saldo já comido pelos 9) fica com os mais
novos, que é o que ele é. Nunca passa do déficit que o próprio Bling mostra.

Na dúvida, adia (`conferir_fifo`): o físico só sabe que a reserva que o
espelho não vê é de ALGUÉM — se for de um pedido mais antigo que ainda não
entrou no espelho (30/10: o 306580 chegou depois do 306581), o físico deixa
passar o novo e manda o antigo pra 83955 quando ele chega. Quando a conta com
o físico e a conta só com o virtual discordam sobre um pedido, ele é DÚVIDA:
quem chama adia por um prazo (o espelho alcança o Bling em minutos pelo
webhook, ou na varredura de hora em hora quando o webhook se perde) e só
depois decide pela regra do prazo. O físico nunca marca quem o virtual poupa
(o déficit dele é menor e a ordem é a mesma), então a dúvida é sempre "o
virtual manda pra 83955, o físico deixa".

"Peça" é o que o Bling reserva: o produto simples ou, no kit, cada componente
(b026.12.18 e b026.18.24 disputam a mesma b026.18; o kit "+" dg075.pi+a004.pi
disputa a dg075.pi com o simples). Kit com composição conhecida conta SEMPRE
pelos componentes — o saldo do próprio kit não decide nada. Cálculo PURO —
quem chama busca os saldos e os pedidos e decide o que fazer com o resultado.

M-708 (10/12/2026): com o Estoque de venda em Ligado (services/saldo_lojas_erp), a trava da NF
usa a mesma conta (`negativos_fifo`) com o Disponível do Estoque (Físico − Reservado) no lugar do
saldo virtual e a estrutura do kit do Estoque; sem o físico (a dúvida físico × virtual não roda) e
com `pecas_incertas` deixando para a volta seguinte a peça de uma troca recente.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

# Folga de ponto flutuante (quantidade de componente vem de Numeric).
_EPS = 1e-9


@dataclass(frozen=True)
class PedidoPecas:
    """Um pedido na disputa pela peça.

    `ordem`: ordem de entrada no Bling (o `bling_id` do pedido; None = o mais
    novo de todos, fim da fila). `pecas`: peça → unidades que o pedido leva
    (kit já aberto nos componentes).
    `reserva`: está numa situação que segura peça no Bling (o saldo virtual
    já desconta). `garantido`: já está com a peça (etiqueta subida / já na
    fila da NF) — nunca é escolhido como negativo.
    """

    numero: str
    ordem: int | None
    pecas: Mapping[str, float] = field(default_factory=dict)
    reserva: bool = True
    garantido: bool = False


def _antiguidade(p: PedidoPecas) -> tuple:
    """Chave FIFO: ordem de entrada no Bling (`bling_id`). Sem ela o pedido é
    o MAIS NOVO (fim da fila): número do pedido e `bling_id` são escalas
    diferentes (306580 × 27258985905) — o número no lugar do id faria dele o
    mais antigo de todos. Entre os sem id, o número como inteiro desempata
    (o que não é inteiro, ex. "306539.1", fica por último)."""
    inf = float("inf")
    n = (p.numero or "").strip()
    numero = int(n) if n.isdigit() else inf
    if p.ordem is None:
        return (1, 0, numero, n)
    return (0, int(p.ordem), numero, n)


def negativos_fifo(
    saldos: Mapping[str, float],
    pedidos: Iterable[PedidoPecas],
    fisicos: Mapping[str, float] | None = None,
) -> dict[str, set[str]]:
    """numero → peças em que o pedido é o "negativo" (o que estourou o saldo).

    `saldos`: peça → saldo virtual AO VIVO; peça fora do mapa é desconhecida
    e nunca bloqueia. Saldo >= 0 não marca ninguém (0 ainda é atendível: o
    virtual já desconta a reserva do próprio pedido). `fisicos` (opcional):
    peça → saldo físico, pra não pôr nos pedidos conhecidos a reserva de quem
    o espelho ainda não viu.
    """
    pedidos = list(pedidos)
    deficit = {p: -float(v) for p, v in saldos.items() if v is not None and float(v) < 0}
    if fisicos:
        conhecida: dict[str, float] = {}
        for ped in pedidos:
            if ped.reserva:
                for p, q in ped.pecas.items():
                    if p in deficit and q > _EPS:
                        conhecida[p] = conhecida.get(p, 0.0) + float(q)
        for p in deficit:
            if fisicos.get(p) is not None:
                deficit[p] = min(deficit[p], conhecida.get(p, 0.0) - float(fisicos[p]))
    if not deficit:
        return {}
    negativos: dict[str, set[str]] = {}
    fila: list[PedidoPecas] = []
    for ped in pedidos:
        curtas = {p for p, q in ped.pecas.items() if p in deficit and q > _EPS}
        if not curtas or ped.garantido:
            continue
        if not ped.reserva:
            negativos.setdefault(ped.numero, set()).update(curtas)
            continue
        fila.append(ped)
    # Do mais novo pro mais antigo: o novo é que estourou o saldo.
    for ped in sorted(fila, key=_antiguidade, reverse=True):
        if all(d <= _EPS for d in deficit.values()):
            break
        faltam = {
            p for p, q in ped.pecas.items() if q > _EPS and deficit.get(p, 0.0) > _EPS
        }
        if not faltam:
            continue
        negativos.setdefault(ped.numero, set()).update(faltam)
        for p, q in ped.pecas.items():
            if p in deficit and q > _EPS:
                deficit[p] -= float(q)
    return negativos


@dataclass(frozen=True)
class ConferenciaFifo:
    """As duas contas do FIFO sobre os MESMOS pedidos e saldos.

    `pelo_fisico`: com o saldo físico (a reserva que o espelho não vê fica com
    quem ainda não entrou nele). `pelo_virtual`: só o virtual (D = −virtual,
    o lado conservador). Sem físico em mãos as duas são a mesma conta.
    """

    pelo_fisico: dict[str, set[str]]
    pelo_virtual: dict[str, set[str]]

    @property
    def certos(self) -> dict[str, set[str]]:
        """As duas contas mandam pra 83955 — é certo."""
        return {
            n: self.pelo_fisico[n] | self.pelo_virtual[n]
            for n in self.pelo_fisico
            if n in self.pelo_virtual
        }

    @property
    def duvidas(self) -> dict[str, set[str]]:
        """Uma conta manda pra 83955 e a outra deixa (peças de quem manda)."""
        return {
            n: self.pelo_fisico.get(n) or self.pelo_virtual.get(n) or set()
            for n in set(self.pelo_fisico) ^ set(self.pelo_virtual)
        }


def conferir_fifo(
    saldos: Mapping[str, float],
    pedidos: Iterable[PedidoPecas],
    fisicos: Mapping[str, float] | None = None,
) -> ConferenciaFifo:
    """`negativos_fifo` com e sem o físico. Quem chama decide o que fazer com
    a dúvida (o sem estoque adia até o prazo e, vencido, segue a
    regra do físico)."""
    pedidos = list(pedidos)
    virtual = negativos_fifo(saldos, pedidos)
    fisico = negativos_fifo(saldos, pedidos, fisicos) if fisicos else virtual
    return ConferenciaFifo(pelo_fisico=fisico, pelo_virtual=virtual)


def pecas_incertas(
    saldos: Mapping[str, float],
    entradas: Mapping[str, float],
    saidas: Mapping[str, float],
) -> set[str]:
    """M-708 item 4 (Estoque de venda em Ligado): as peças em que uma troca de código recente
    (Prioridade, Alterar, troca do Atendimento) pode mudar a decisão da conferência.

    Logo depois da troca, o pedido trocado ainda segura a peça no código antigo até o Estoque
    refazer a reserva; sem saber se já refez, o Disponível lido pode estar contando o pedido duas
    vezes (no antigo) ou ainda não contar (no novo). `saldos`: peça → Disponível lido; `entradas` /
    `saidas`: peça → unidades que as trocas recentes puseram / tiraram dela. A peça fica para a
    volta seguinte quando a decisão não é a mesma nos dois casos (refeita ou não):
      * saiu do código antigo e o Disponível está negativo (pode ser só o pedido contado duas
        vezes: ninguém vai para Aguardando Cancelamento por ela agora);
      * entrou no código novo e o Disponível não cobre a reserva que ainda pode chegar
        (Disponível − entradas < 0: pode estar faltando sem o Disponível mostrar).
    Saiu e o Disponível é 0 ou mais, ou entrou e cobre: a decisão é a mesma, a peça vale. Peça fora
    de `saldos` (sem registro no Estoque) já é "não sei" e não entra aqui. PURA."""
    out: set[str] = set()
    for p in set(entradas) | set(saidas):
        if p not in saldos or saldos[p] is None:
            continue
        if float(saldos[p]) - float(entradas.get(p, 0.0)) < -_EPS:
            out.add(p)
    return out
