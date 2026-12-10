"""Estoque de venda (M-705, 10/12/2026): o número que todo anúncio do produto recebe.

Pedido do dono (09/12): "O estoque de vendas deve ser a soma de todos os estoques." O número do
produto (dg054) é a soma do Disponível (Físico − Reservado) de todos os registros dele:

  * regra nova (10/12, tarde): o produto NÃO tem armazém no código — dg054, não dg054.ci. O
    número é o código sem a Tag de envio de cada peça (numero.numero, M-359): dg054, dg054.ci e
    dg054.sp são o número dg054; dg054+a001 e dg054.ci+a001.ci, o número dg054+a001. Enquanto
    houver códigos com tag, eles somam no número; produto sem tag (dg054, a mala b030.18) é o
    próprio número e funciona sozinho, com ou sem a lista de Tag de envio (lista vazia: nenhum fim
    é tag, cada código é o seu número). Não é a família de lotes (stock_families);
  * o armazém de um registro sai de UMA função só (`armazem_do_registro`): hoje a tag do fim do
    código, enquanto ela existir. É ela que troca quando o saldo por armazém morar no produto;
  * Disponível de cada registro = o do código no ERP (core.available_total sobre os depósitos
    que contam no total, o mesmo da coluna Estoque, da prévia e do saldoVirtualTotal da API
    compatível: stock_publish_preview.erp_available). Kit: o que a peça mais curta dele monta;
  * sem piso por registro: .ci −1 + .sp 5 = 4. O piso 0 é de quem manda à loja, no total;
  * decisões do dono (10/12, 13:40): (1) o .cd e o .dv NÃO entram no número, de nenhum produto
    (nem acessório) — o registro com essa tag no código fica fora da soma (`FORA_DA_VENDA`, o
    mesmo par de reserva_pedidos.FORA_DO_CELULAR, aqui para todo produto); o código sem tag (a
    mala, b061.20) entra como hoje; (2) o kit conta só o MELHOR armazém, o que monta o kit
    inteiro sozinho — o maior, entre os registros de kit de um armazém, de "quantos kits inteiros
    saem daquele armazém" (o Disponível do registro: a menor peça, a mesma conta da reserva do
    Marco, reserva_pedidos._folga). Nunca a soma de vários armazéns, e o kit com peças de
    armazéns diferentes (dg054.ci+a003.sp) não conta. O registro Simples do número (o "+" ainda
    Simples) soma como sempre, e o melhor kit entra por cima dele;
  * registro inativo ou excluído no ERP não soma; e NÃO zera o anúncio: o anúncio de um código
    excluído (dg054.ci) recebe a soma do número (os outros registros ativos). Número sem nenhum
    registro ativo: 0;
  * algum registro ativo com saldo que o ERP ainda não sabe: o número inteiro fica desconhecido
    (None) — nada é decidido com meia soma.

PURO sobre o banco do ERP (só lê). Quem usa: saldo_lojas.saldos (a leitura de cada minuto do
DaVinci) e a tela Estoque › Anúncios (listings, M-709).
"""

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from app.erp_local import product_details, stock_publish_preview
from app.erp_local.numero import numero as numero_de

# Decisão do dono (10/12, 13:40): o .cd e o .dv não entram no número dos anúncios, de nenhum
# produto. É o par de reserva_pedidos.FORA_DO_CELULAR (lá só para celular, na escolha da baixa).
FORA_DA_VENDA = frozenset({".cd", ".dv"})


@dataclass(frozen=True)
class Codigo:
    """Um código do ERP no Estoque de venda. `disponivel` é o do próprio código (None =
    desconhecido); `venda` é o número do produto que o anúncio deste código recebe: a soma do
    número, também com o código inativo ou excluído (None = desconhecido)."""

    sku: str
    numero: str
    armazem: str | None
    kit: bool
    ativo: bool
    disponivel: Decimal | None
    venda: int | None
    total: int | None  # a soma do número (igual a `venda`; fica pelo nome antigo)


def inteiro(valor: Decimal) -> int:
    return int(Decimal(valor).to_integral_value(rounding=ROUND_FLOOR))


def armazem_do_registro(
    sku: str, tags, *, tag_do_cadastro: Any = None, partes: Any = None
) -> str | None:
    """O armazém de um registro do ERP — O ÚNICO lugar que sabe disso (regra nova, 10/12: o
    armazém só conta na baixa; quando o saldo por armazém morar no produto sem tag, é só esta
    função que troca).

    Hoje, enquanto houver códigos com tag: a tag do fim de cada peça, se todas as peças têm a
    mesma (dg054.ci+a001.ci → .ci). Código sem tag: a Tag de envio do cadastro dele
    (`tag_do_cadastro`, M-463: b061.20 → .cd), se estiver na lista; kit sem tag no código: a das
    `partes` (cada uma pela mesma regra), quando todas têm a mesma (b002.12.18 → .cd). Tags
    misturadas, nada achado ou lista vazia: None. `tags` como numero.tags_da_lista (a mais longa
    primeiro). `tag_do_cadastro`: um texto, ou uma função código → texto (para as partes)."""

    def do_cadastro(codigo: str) -> str | None:
        achada = tag_do_cadastro(codigo) if callable(tag_do_cadastro) else tag_do_cadastro
        achada = str(achada or "").strip().lower()
        return achada if achada in tags else None

    def pelo_fim(codigo: str) -> str | None:
        achadas = set()
        for peca in str(codigo or "").split("+"):
            s = peca.strip().lower()
            tag = next((t for t in tags if t and len(s) > len(t) and s.endswith(t)), None)
            if tag is None:
                return None
            achadas.add(tag)
        return achadas.pop() if len(achadas) == 1 else None

    codigo = str(sku or "").strip().lower()
    achada = pelo_fim(codigo)
    if achada or (tag_do_cadastro is None and partes is None):
        return achada
    if "+" not in codigo and not partes:
        return do_cadastro(codigo)
    pecas = partes or codigo.split("+")
    achadas = {
        pelo_fim(p) or (None if "+" in str(p) else do_cadastro(str(p).strip().lower()))
        for p in pecas
    }
    return achadas.pop() if len(achadas) == 1 else None


def varios_armazens(sku: str, tags) -> bool:
    """O kit tem peças de armazéns diferentes (dg054.ci+a003.sp) ou só parte delas com tag
    (dg054.ci+a003)? Esse registro não é "um armazém que monta o kit sozinho". Kit sem tag
    nenhuma (b002.12.18, a mala) não é: é o próprio número."""
    achadas = set()
    for peca in str(sku or "").split("+"):
        s = peca.strip().lower()
        achadas.add(next((t for t in tags if t and len(s) > len(t) and s.endswith(t)), ""))
    return len(achadas) > 1


def conta_na_venda(sku: str, tags, *, ativo: bool, kit: bool) -> bool:
    """O registro entra no número? Ativo, fora do .cd e do .dv e, se kit, de um armazém só."""
    if not ativo or armazem_do_registro(sku, tags) in FORA_DA_VENDA:
        return False
    return not (kit and varios_armazens(sku, tags))


def calcular(db, tags, *, lidos=None, ativo=None) -> dict[str, Codigo]:
    """{código (como está no ERP): Codigo} de todo produto e kit do ERP (serviço fica de fora).
    `tags`: a lista de Tag de envio (numero.tags_da_lista / tags_envio.lidas; vazia vale: cada
    código é o seu número). `lidos` (o par de stock_publish_preview.erp_available) e `ativo`
    ({código: ativo}): quem já leu passa, para não ler duas vezes."""
    disponivel, tipos = lidos if lidos is not None else stock_publish_preview.erp_available(db)
    if ativo is None:
        ativo = {sku: product_details.details(db, sku)["status"] == "active" for sku in disponivel}
    tags = tuple(tags or ())
    numeros: dict[str, str] = {sku: numero_de(sku, tags) for sku in disponivel}
    # Por número: a soma dos Simples e o melhor kit (o maior, nunca a soma); desconhecido = None.
    simples: dict[str, Decimal | None] = {}
    melhor_kit: dict[str, Decimal | None] = {}
    for sku, valor in disponivel.items():
        n = numeros[sku]
        kit = tipos.get(sku) == "kit"
        simples.setdefault(n, Decimal(0))
        if not conta_na_venda(sku, tags, ativo=ativo[sku], kit=kit):
            continue
        if kit:
            if valor is None or (n in melhor_kit and melhor_kit[n] is None):
                melhor_kit[n] = None
            else:
                melhor_kit[n] = max(melhor_kit.get(n, Decimal(valor)), Decimal(valor))
        elif valor is None or simples[n] is None:
            simples[n] = None
        else:
            simples[n] += Decimal(valor)
    somas: dict[str, Decimal | None] = {}
    for n, soma in simples.items():
        kit = melhor_kit.get(n, Decimal(0))
        somas[n] = None if soma is None or kit is None else soma + kit
    resultado = {}
    for sku, valor in disponivel.items():
        soma = somas.get(numeros[sku])
        total = None if soma is None else inteiro(soma)
        resultado[sku] = Codigo(
            sku=sku,
            numero=numeros[sku],
            armazem=armazem_do_registro(sku, tags),
            kit=tipos.get(sku) == "kit",
            ativo=ativo[sku],
            disponivel=None if valor is None else Decimal(valor),
            venda=total,
            total=total,
        )
    return resultado


def por_numero(codigos: dict[str, Codigo]) -> dict[str, int]:
    """{número: Estoque de venda} (a soma, sem piso) de cada número de soma conhecida."""
    return {c.numero: c.total for c in codigos.values() if c.total is not None}
