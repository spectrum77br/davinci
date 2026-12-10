"""Família de estoque: quais SKUs são o MESMO produto em lotes diferentes.

Eduardo (22/09/2026): "o anúncio do .ci tem que mostrar o total, se somarmos
dá 2 mil" — para o anúncio nunca zerar enquanto houver peça em outro lote.

A regra que ele definiu: tira o lote de cada pedaço e compara o resto.
    dg053.ci+a001.ci  →  dg053+a001
    dg053.sp+a001.sp  →  dg053+a001   → mesma família, soma
    dg053.ci+a003.ci  →  dg053+a003   → OUTRA família, não soma

POR QUE O KIT NÃO SOMA COM O SIMPLES: o Bling dá ao kit o saldo do menor
componente, então `dg053.ci` (210 aparelhos) aparece também em `dg053.ci+a001.ci`
(210), `dg053.ci+a003.ci` (210)... São as MESMAS 210 peças mostradas cinco
vezes. Somar tudo daria 3.252 aparelhos quando existem 1.183 — dois mil
celulares que não existem. Por isso a chave inclui TODOS os componentes.

Lotes de venda (Eduardo, 22/09): ci, ra, sa, pi, sp. Ficam de fora `cd`
(Centro de Distribuição — é o que ainda não foi distribuído), `us` (usado) e
qualquer sufixo desconhecido, que simplesmente não forma família.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Product
from app.services.sku_tags import SUFFIX_TAGS

# Só estes lotes entram na conta do que é publicado.
LOTES_DE_VENDA = frozenset({"ci", "ra", "sa", "pi", "sp"})
# M-463: para onde a prioridade pode levar o item do pedido. O .dv só vale quando a pessoa o escolhe
# no produto e fica FORA da conta dos anúncios.
LOTES_DE_PRIORIDADE = LOTES_DE_VENDA | {"dv"}


def lote_de(pedaco: str) -> str | None:
    """Sufixo de lote de UM pedaço do SKU (`dg053.ci` → `ci`), ou None.

    Mesma regra do resto do sistema (`SUFFIX_TAGS`): número não é lote, senão
    `b009.8.12.20.24` (tamanhos) e `uaf001m1.110` (voltagem) virariam família.
    """
    if "." not in pedaco:
        return None
    tail = pedaco.rsplit(".", 1)[1].strip().lower()
    return tail if tail in SUFFIX_TAGS else None


def lote_do_pedido(pedaco: str) -> str | None:
    """`lote_de` do código que está num PEDIDO, que a prioridade pode ter levado ao .dv (M-463)."""
    return lote_de(pedaco) or ("dv" if pedaco.strip().lower().endswith(".dv") else None)


def familia_do_pedido(sku: str | None) -> str | None:
    """`chave_familia` do código que está num PEDIDO: no .dv, a mesma de qualquer outro lote."""
    return chave_familia(sku) or chave_familia((sku or "").lower().replace(".dv", ".sp"))


def familia_ligada(sku: str | None) -> bool:
    """A soma por família está valendo para ESTA linha de produto?

    Usada tanto para decidir o número publicado quanto para decidir se o robô de
    prioridade pode redirecionar a venda para um lote irmão — as duas coisas têm
    que andar juntas: prometer no anúncio o estoque que está em outro lote só é
    seguro se a venda souber sair de lá.
    """
    s = get_settings()
    if not getattr(s, "estoque_familia_ativo", False):
        return False
    base = chave_familia(sku)
    if base is None:
        return False
    prefixos = tuple(
        p.strip().lower()
        for p in (getattr(s, "estoque_familia_prefixos", "") or "").split(",")
        if p.strip()
    )
    return not prefixos or base.split("+")[0].startswith(prefixos)


def chave_familia(sku: str | None) -> str | None:
    """Chave da família: o SKU inteiro sem os lotes, ou None se não formar.

    Devolve None quando: não há pedaço com lote; os pedaços têm lotes
    DIFERENTES (kit misturado — conservador, não dá para saber de que lote é a
    peça); ou algum lote está fora dos lotes de venda (`cd`, `us`).
    """
    low = (sku or "").strip().lower()
    if not low or low.startswith("fake."):
        return None
    pedacos = [p.strip() for p in low.split("+") if p.strip()]
    if not pedacos:
        return None
    lotes = {lote_de(p) for p in pedacos}
    lotes.discard(None)
    if len(lotes) != 1:
        return None  # sem lote nenhum, ou kit com lotes misturados
    lote = next(iter(lotes))
    if lote not in LOTES_DE_VENDA:
        return None
    sem_lote = [p[: -(len(lote) + 1)] if lote_de(p) == lote else p for p in pedacos]
    return "+".join(sem_lote)


def irmaos(sku: str) -> list[str]:
    """Os SKUs da mesma família, um por lote de venda, em ordem fixa.

    `dg053.ci+a001.ci` → dg053.ci+a001.ci, dg053.pi+a001.pi, dg053.ra+a001.ra,
    dg053.sa+a001.sa, dg053.sp+a001.sp. Quem não existe no catálogo some na
    consulta — aqui só se monta o nome.
    """
    base = chave_familia(sku)
    if base is None:
        return []
    pedacos = base.split("+")
    return ["+".join(f"{p}.{lote}" for p in pedacos) for lote in sorted(LOTES_DE_VENDA)]


async def saldo_publicavel(
    session: AsyncSession,
    product: Product,
    *,
    cache: dict[str, int] | None = None,
) -> int:
    """Quanto este produto deve MOSTRAR no anúncio.

    Sem a soma ligada, é o saldo dele mesmo — exatamente como sempre foi. Com a
    soma ligada, é o total da família, para o anúncio de um lote não zerar
    enquanto houver peça em outro. O que sai do estoque na venda continua sendo
    decidido pelo lote do anúncio ou pela prioridade; isto aqui só muda o NÚMERO
    publicado.

    Três freios, todos ajustáveis sem mexer em código:

    `estoque_familia_ativo`     desligado por padrão.
    `estoque_familia_prefixos`  limita a soma a certas linhas (começamos no A17);
                                vazio = todas as famílias.
    `estoque_familia_minimo`    piso de segurança. Somar faz TODOS os anúncios da
                                família mostrarem o mesmo número, então uma
                                família de 1 peça em 14 anúncios passa a oferecer
                                a mesma peça 14 vezes. Abaixo do piso a família
                                não soma e cada anúncio volta a mostrar o dele.

    O dono (`user_id`) é ignorado de propósito (Eduardo, 22/09/2026: "pode
    juntar"): dg053.ci e dg053.sp são o mesmo celular no mesmo galpão, ainda que
    registrados em nomes diferentes.

    M-705 (Estoque de venda): com a chave em Ligado, o número é o do Estoque — a soma
    do Disponível de todos os armazéns do número (services/saldo_lojas_erp
    .venda_do_anuncio), sem a soma por família nem os freios acima; código sem
    registro no Estoque levanta SemRegistroNoEstoqueError (quem envia não envia).
    Desligado ou Observar: daqui para baixo, letra por letra como sempre.
    """
    from app.services import saldo_lojas_erp

    if product.situacao == "E":
        # SKU excluído não vende: o anúncio vai a zero mesmo que o espelho
        # guarde saldo (09/11/2026, "se tá excluído, zera o estoque"). Quem
        # tem vínculo com o Bling é reconferido no envio (`_refresh_bling`
        # volta para 'A' se o Bling disser que está ativo). M-705: 0 também
        # em Ligado — nem precisa ler a chave.
        return 0
    venda = await saldo_lojas_erp.venda_do_anuncio(product)
    if venda is not None:
        return venda
    proprio = max(0, int(product.stock or 0))
    s = get_settings()
    if not getattr(s, "estoque_familia_ativo", False):
        return proprio
    if (product.situacao or "A") != "A":
        # Produto inativo/excluído não promete o estoque dos irmãos (29/09:
        # 2.343 vínculos vivos apontam para produto excluído).
        return proprio

    if not familia_ligada(product.sku):
        return proprio
    base = chave_familia(product.sku)

    if cache is not None and base in cache:
        total = cache[base]
    else:
        nomes = irmaos(product.sku or "")
        linhas = (
            await session.execute(
                select(Product.stock).where(
                    func.lower(Product.sku).in_(nomes), Product.situacao == "A"
                )
            )
        ).all()
        total = sum(max(0, int(stock or 0)) for (stock,) in linhas)
        if cache is not None:
            cache[base] = total

    minimo = int(getattr(s, "estoque_familia_minimo", 0) or 0)
    if total < minimo:
        return proprio
    return max(total, proprio)
