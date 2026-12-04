"""A tag do pedido Flex: com a tag por conta em "ativo", a da conta dele (M-373, 03/12/2026).

Quem diz é `dos_novos`, quando o shipment check grava o pedido Flex. Dali em diante vale o que ficou
gravado (`flex_pedido.lote`, com `tag_da_conta` verdadeira), até ele sair de Em aberto: trocar a tag
da conta, pô-la em "—" ou voltar a chave não mexe nele. Com `tag_da_conta` falsa, a conta ainda não
sai da cidade da tag dela: é um pedido normal, conferido de novo a cada leitura do envio. Vazia, a
regra de sempre: o local de saída.

Limites com a chave de volta, porque pediriam consulta a mais com ela desligada: o pedido gravado
com a tag do próprio local segue a regra de sempre; no de outra tag, a peça que ele espera só fica
segurada na rodada de 2 minutos, não no Enfileirar, e o selo dele diz o local de saída.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import UUID

import structlog
from sqlalchemy import Boolean, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, FlexPedido, ProdutoCadastro
from app.models.produto_cadastro import ProdutoTagCidade
from app.services import flex_config, flex_local
from app.services.estoque_familia import LOTES_DE_VENDA
from app.services.flex_local import TagDaConta
from app.services.sku_tag_envio import tags_de_envio

if TYPE_CHECKING:
    from app.services.flex_envio import EnvioLido
    from app.services.flex_tag_conta import ContaTag

logger = structlog.get_logger()

# Em "observar": a tag que o pedido Flex de cada conta usaria, da última rodada de hora em hora
# (`flex_tag_conta.observar`, no mesmo worker do robô de prioridade). Só para o log dele, que começa
# na 1ª rodada depois de o worker subir.
previstas: dict[UUID, str] = {}


def prever(contas: Iterable[ContaTag]) -> None:
    """Guarda a tag das contas em que o robô do Flex mexeria (em "ativo" o log não precisa)."""
    previstas.clear()
    if not flex_local.pedido_por_conta():
        previstas.update({c.integration_id: c.tag for c in contas if c.motivo is None})


def anotar_previstas(pedidos: Mapping[str, UUID | None]) -> None:
    """Em "observar", o log diz a tag que cada pedido Flex da rodada usaria. Nada mais."""
    com_tag = {n: previstas[iid] for n, iid in pedidos.items() if iid in previstas}
    if com_tag:
        logger.info("prioridade_estoque_flex_tag_prevista", pedidos=com_tag)


async def dos_novos(
    session: AsyncSession, novos: Collection[EnvioLido]
) -> dict[int, str | None]:
    """{pedido: a tag em uso da conta dele, sem o ponto}, dos que ainda não a têm gravada. None = a
    conta não sai da cidade da tag (ML), ou a tag saiu do cadastro: segue como um pedido normal.
    Fora da resposta, a regra de sempre: conta sem tag em uso, ou pedido que chegou antes de ela
    entrar em uso."""
    em_uso = flex_local.atual().contas
    if not novos or em_uso is None or em_uso.resto_no_local:
        return {}
    if em_uso is flex_local.NAO_LIDAS:
        # Gravar agora prenderia o pedido ao local de saída: fica para o minuto seguinte.
        raise RuntimeError("as tags em uso do Flex ainda não foram lidas")
    tags = {e.bling_id: t for e in novos if (t := em_uso.contas.get(e.integration_id))}
    if not tags:
        return {}
    chegou = await session.execute(
        select(BlingOrder.bling_id, func.min(BlingOrder.created_at))
        .where(BlingOrder.bling_id.in_(tags))
        .group_by(BlingOrder.bling_id)
    )
    chegada = dict(chegou.tuples().all())
    no_cadastro = await tags_de_envio(session)
    saem = {
        t: await flex_local.contas_do_local(session, t)
        for t in set(tags.values())
        if f".{t.lote}" in no_cadastro
    }
    out: dict[int, str | None] = {}
    for e in novos:
        tag = tags.get(e.bling_id)
        if tag is None:
            continue
        entrou, quando = em_uso.entrou.get(e.integration_id), chegada.get(e.bling_id)
        if entrou and quando and quando < entrou:
            continue
        out[e.bling_id] = tag.lote if e.integration_id in saem.get(tag, ()) else None
    return out


async def gravadas(session: AsyncSession, lotes: Mapping[int, str | None]) -> dict[int, bool]:
    """{pedido gravado: `tag_da_conta`}, dos que a têm. `lotes`: {pedido: flex_pedido.lote}. Fora de
    "ativo" só o pedido cujo lote não é o do local pode ser de conta (a chave voltou com ele em
    aberto): sem nenhum, não há consulta."""
    vale = flex_local.pedido_por_conta()
    ids = [b for b, lote in lotes.items() if vale or (lote and lote != flex_local.lote())]
    if not ids:
        return {}
    # Pela linha em JSON: sem a 0560 a coluna não existe, e pedi-la abortaria a transação.
    marca = literal_column("CAST(to_jsonb(flex_pedido) ->> 'tag_da_conta' AS boolean)", Boolean)
    linhas = await session.execute(
        select(FlexPedido.bling_id, marca).where(FlexPedido.bling_id.in_(ids), marca.is_not(None))
    )
    return {int(b): m for b, m in linhas.all() if m or vale}


async def cidades(session: AsyncSession) -> dict[str, str]:
    """{tag sem o ponto: a Cidade dela em Cadastros › Tag de envio}."""
    linhas = await session.execute(
        select(func.lower(func.btrim(ProdutoCadastro.nome)), ProdutoTagCidade.cidade).join(
            ProdutoTagCidade, ProdutoTagCidade.produto_cadastro_id == ProdutoCadastro.id
        )
    )
    return {nome.lstrip("."): cidade for nome, cidade in linhas.all()}


async def saidas(
    session: AsyncSession, numeros: Collection[str | None]
) -> dict[str | None, dict[str, str]]:
    """De onde sai cada pedido Flex, para o selo dele. Só com a tag por conta valendo: fora disso,
    nada, e a tela diz o local de saída."""
    if not numeros or flex_config.tag_por_conta() != flex_config.TAG_ATIVO:
        return {}
    local = await flex_local.carregar()
    if not flex_local.pedido_por_conta():
        return {}
    linhas = await session.execute(
        select(BlingOrder.numero, FlexPedido.lote)
        .join(FlexPedido, FlexPedido.bling_id == BlingOrder.bling_id)
        .where(BlingOrder.numero.in_(numeros), FlexPedido.tag_da_conta)
    )
    onde = await cidades(session)
    do_local = {"cidade": local.cidade, "lote": local.lote}
    return dict.fromkeys(numeros, do_local) | {
        n: {"cidade": onde.get(lote, f".{lote}"), "lote": lote} for n, lote in linhas.all()
    }


async def tags(session: AsyncSession, lotes: Collection[str]) -> dict[str, TagDaConta | None]:
    """Cada tag gravada, no lugar do local de saída (`flex_local`): a cidade para os textos e, na
    .cd e na .dv, os códigos sem tag que já são o produto dela. None = não deu para ler esses
    códigos."""
    if not lotes:
        return {}
    from app.services import flex_tag_em_uso  # importa o robô do Flex, que importa quem chama

    onde = await cidades(session)
    em_uso = flex_local.atual().contas
    out: dict[str, TagDaConta | None] = {
        lote: TagDaConta(onde.get(lote) or f".{lote}", lote, contas=em_uso) for lote in lotes
    }
    for lote, tag in out.items():
        if tag and lote not in LOTES_DE_VENDA:
            (sem_tag, _), leu = await flex_tag_em_uso._ler_codigos_sem_tag(lote, kits=True)
            out[lote] = replace(tag, sem_tag=sem_tag) if leu or sem_tag else None
    return out


def na_tag(codigo: str | None, tag: TagDaConta) -> tuple[str, str] | str | None:
    """O item na tag que não é lote de venda (.cd, .dv): (lote de agora, código nela); o porquê de
    não ter produto nela; None = código sem tag que já é o produto."""
    from app.services import flex_motor

    low = (codigo or "").strip().lower()
    pecas = [p.strip() for p in low.split("+") if p.strip()]
    if pecas and all(p in tag.sem_tag for p in pecas):
        return None
    achado = flex_motor._na_tag(low, kits=True, tag=tag)
    if isinstance(achado, str):
        return f"{codigo}: não tem produto no .{tag.lote}"
    return (tag.lote if achado[1] == "+".join(pecas) else pecas[0].rsplit(".", 1)[1], achado[1])
