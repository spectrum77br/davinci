"""Estoque de venda (M-705, 10/12/2026): o número que todo anúncio do produto recebe.

Pedido do dono (09/12): "O estoque de vendas deve ser a soma de todos os estoques." O número do
produto (dg054) é a soma do Disponível (Físico − Reservado) de todos os armazéns dele:

  * armazém = a Tag de envio de Cadastros no fim do código (hoje .cd .ci .dv .pi .ra .sp), pela
    lista guardada aqui (tags_envio.lidas, M-355) e pela regra do número do produto
    (numero.numero, M-359): dg054.ci e dg054.sp são o número dg054; dg054.ci+a001.ci e
    dg054.sp+a001.sp são o número dg054+a001. Não é a família de lotes (stock_families), que deixa
    .cd e .dv de fora;
  * Disponível de cada armazém = o do código no ERP (core.available_total sobre os depósitos que
    contam no total, o mesmo da coluna Estoque, da prévia e do saldoVirtualTotal da API
    compatível: stock_publish_preview.erp_available). Kit: o kit daquele armazém, que é o que a
    peça mais curta dele monta ("em cada armazém, a menor peça dele; depois soma"). Kit que não
    existe num armazém não soma nada ali (a peça solta não monta um kit que não está cadastrado);
  * sem piso por armazém: .ci −1 + .sp 5 = 4. O piso 0 é de quem manda à loja, no total;
  * armazém inativo ou excluído no ERP não soma; e o anúncio cujo código está inativo ou
    excluído aqui recebe 0 (`venda` 0), qualquer que seja o total dos outros;
  * algum armazém ativo com saldo que o ERP ainda não sabe: o número inteiro fica desconhecido
    (None) — nada é decidido com meia soma.

PURO sobre o banco do ERP (só lê). Quem usa: saldo_lojas.saldos (a leitura de cada minuto do
DaVinci) e a tela Estoque › Anúncios (listings, M-709).
"""

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

from app.erp_local import product_details, stock_publish_preview
from app.erp_local.numero import numero as numero_de


@dataclass(frozen=True)
class Codigo:
    """Um código do ERP no Estoque de venda. `disponivel` é o do próprio código (None =
    desconhecido); `venda` é o número do produto que o anúncio deste código recebe (None =
    desconhecido; 0 com o código inativo ou excluído)."""

    sku: str
    numero: str
    armazem: str | None
    kit: bool
    ativo: bool
    disponivel: Decimal | None
    venda: int | None
    total: int | None  # a soma do número, sem olhar se este código está ativo


def inteiro(valor: Decimal) -> int:
    return int(Decimal(valor).to_integral_value(rounding=ROUND_FLOOR))


def armazem_de(sku: str, tags) -> str | None:
    """A tag do fim de cada peça, se todas as peças têm a mesma (dg054.ci+a001.ci → .ci); peça sem
    tag ou tags misturadas: None. `tags` como numero.tags_da_lista (a mais longa primeiro)."""
    achadas = set()
    for peca in str(sku or "").split("+"):
        s = peca.strip().lower()
        tag = next((t for t in tags if t and len(s) > len(t) and s.endswith(t)), None)
        if tag is None:
            return None
        achadas.add(tag)
    return achadas.pop() if len(achadas) == 1 else None


def calcular(db, tags, *, lidos=None, ativo=None) -> dict[str, Codigo]:
    """{código (como está no ERP): Codigo} de todo produto e kit do ERP (serviço fica de fora).
    `tags`: a lista de Tag de envio (numero.tags_da_lista / tags_envio.lidas). `lidos` (o par de
    stock_publish_preview.erp_available) e `ativo` ({código: ativo}): quem já leu passa, para não
    ler duas vezes."""
    disponivel, tipos = lidos if lidos is not None else stock_publish_preview.erp_available(db)
    if ativo is None:
        ativo = {sku: product_details.details(db, sku)["status"] == "active" for sku in disponivel}
    numeros: dict[str, str] = {sku: numero_de(sku, tags) for sku in disponivel}
    somas: dict[str, Decimal | None] = {}
    for sku, valor in disponivel.items():
        n = numeros[sku]
        if not ativo[sku]:
            somas.setdefault(n, Decimal(0))
            continue
        if valor is None or somas.get(n, Decimal(0)) is None:
            somas[n] = None
            continue
        somas[n] = somas.get(n, Decimal(0)) + Decimal(valor)
    resultado = {}
    for sku, valor in disponivel.items():
        soma = somas.get(numeros[sku])
        total = None if soma is None else inteiro(soma)
        resultado[sku] = Codigo(
            sku=sku,
            numero=numeros[sku],
            armazem=armazem_de(sku, tags),
            kit=tipos.get(sku) == "kit",
            ativo=ativo[sku],
            disponivel=None if valor is None else Decimal(valor),
            venda=(total if ativo[sku] else 0),
            total=total,
        )
    return resultado
