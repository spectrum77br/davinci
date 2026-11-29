"""Estoque virtual por vínculo (M-159, 29/11/2026).

Pedido do Harry (aprovado na Prévia 58): "se tem 100 itens no estoque do produto e o estoque virtual
marcar 1, o sistema envia pro anúncio o número 1 … se tem 0 itens no estoque do produto e o estoque
virtual marcar 1, o sistema envia pro anúncio o número 0." Ligado, o anúncio recebe o MENOR entre o
que receberia (`estoque_familia.saldo_publicavel`: soma por família, piso, kit, excluído = 0,
inativo = saldo próprio — nada disso muda) e o número escolhido. Desligado — e todos nascem
desligados (migration 0531) — o número é exatamente o de hoje.

PONTO ÚNICO. Todo caminho que decide o número de UM anúncio passa por aqui:
  - envio normal (`sync_orchestrator._process_link`: noturna, Sincronizar Todos, aviso do Bling,
    pedido, refresh do Bling, sincronizar individual, sincronizar anúncio, recarregar vínculos);
  - SKU trocado (`sync_orchestrator._tratar_sku_trocado`);
  - Carrefour (`carrefour_stock_source.refresh_carrefour_stock_target`, o recálculo do cron);
  - conferências ML/Shopee (`limitar(product.stock, link)`: a base delas não muda; com virtual,
    comparam com o limitado e a correção nunca manda mais);
  - vigia da soma por família (compara `link.stock` com o limitado).
`tests/test_estoque_virtual.py` falha se aparecer chamada de `saldo_publicavel(` fora daqui e do
`estoque_familia`. O Flex e a trava de zero (B1) do ML/Magalu leem `product_links.stock` / o número
pedido, que passam a ser o limitado sem mexer neles.

O virtual é da LINHA do vínculo: trocar o produto (repoint, mesmo id — Vincular, SKU trocado,
vínculo manual) o mantém; apagar o vínculo o leva junto; desfazer o manual voltando ao automático
de produto excluído o apaga (`vinculo_manual.desfazer`).

A rota (`routers/products.py`, `/api/product-links/{id}/estoque-virtual`) usa `consultar` e
`definir` daqui: valida em português, grava quem/quando e envia na hora pelo envio do sincronizar
individual (`vinculo_manual.enviar_estoque`).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Integration, IntegrationPlatform, Product, ProductLink, User
from app.services import estoque_familia

logger = structlog.get_logger()

# Teto da coluna (integer).
MAXIMO = 2_147_483_647

_PLATAFORMAS_FLEX = {IntegrationPlatform.ML, IntegrationPlatform.SHOPEE}


# --------------------------------------------------------------------------- ponto único


def ligado(link: Any) -> bool:
    """O virtual deste vínculo está valendo? (ligado e com número). Vínculo ainda não gravado
    (atributo None) ou objeto sem os campos = desligado."""
    if link is None or not getattr(link, "estoque_virtual_ligado", False):
        return False
    return getattr(link, "estoque_virtual", None) is not None


def limitar(qty: Any, link: Any) -> Any:
    """O número que o anúncio recebe. Desligado: `qty`, intacto (o mesmo objeto, inclusive None ou
    negativo — o envio de hoje não muda em nada). Ligado: `min(qty, virtual)`, nunca negativo."""
    if qty is None or not ligado(link):
        return qty
    return max(0, min(int(qty), int(link.estoque_virtual)))


async def numero_para_o_anuncio(
    session: AsyncSession,
    product: Product,
    link: Any,
    *,
    cache: dict[str, int] | None = None,
) -> tuple[int, int]:
    """(o que o anúncio recebe, o que receberia sem o virtual = `saldo_publicavel`)."""
    sem_virtual = await estoque_familia.saldo_publicavel(session, product, cache=cache)
    return limitar(sem_virtual, link), sem_virtual


def marca_no_payload(link: Any, sem_virtual: int | None) -> dict[str, int]:
    """O que o SyncLog do envio ganha quando o virtual está ligado (o número escolhido e o que o
    anúncio receberia sem ele). Desligado: nada — o payload fica igual ao de hoje."""
    if not ligado(link):
        return {}
    marca = {"estoque_virtual": int(link.estoque_virtual)}
    if sem_virtual is not None:
        marca["sem_virtual"] = int(sem_virtual)
    return marca


# --------------------------------------------------------------------------- rota


class EstoqueVirtualError(Exception):
    """Recusa com o motivo em português (a rota vira HTTPException com `code` e `message`)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _invalido(message: str) -> EstoqueVirtualError:
    return EstoqueVirtualError(422, "estoque_virtual_invalido", message)


_INTEIRO = re.compile(r"^\s*([+-]?)\s*(\d+)\s*$")
_COM_SEPARADOR = re.compile(r"^\s*([+-]?)\s*\d+(?:[.,]\d+)+\s*$")


def _numero(valor: Any) -> int | None:
    """O número escolhido, ou None (não informado). Recusa negativo, fracionado e não-número."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if isinstance(valor, bool):
        raise _invalido("O estoque virtual tem de ser um número inteiro de peças (0 ou mais).")
    if isinstance(valor, int):
        n = valor
    elif isinstance(valor, float):
        if valor != valor or valor in (float("inf"), float("-inf")):
            raise _invalido("O estoque virtual tem de ser um número inteiro de peças (0 ou mais).")
        if valor < 0:
            raise _invalido("O estoque virtual não pode ser negativo: informe 0 ou mais.")
        if not valor.is_integer():
            raise _invalido(
                f"O estoque virtual é um número inteiro de peças: {str(valor).replace('.', ',')} "
                "não vale."
            )
        n = int(valor)
    elif isinstance(valor, str):
        m = _INTEIRO.match(valor)
        if m:
            n = int(m.group(1) + m.group(2))
        elif _COM_SEPARADOR.match(valor):
            if valor.strip().startswith("-"):
                raise _invalido("O estoque virtual não pode ser negativo: informe 0 ou mais.")
            raise _invalido(
                f"O estoque virtual é um número inteiro de peças: {valor.strip()} não vale "
                "(sem vírgula nem ponto; ex.: 1000)."
            )
        else:
            raise _invalido("O estoque virtual tem de ser um número inteiro de peças (0 ou mais).")
    else:
        raise _invalido("O estoque virtual tem de ser um número inteiro de peças (0 ou mais).")
    if n < 0:
        raise _invalido("O estoque virtual não pode ser negativo: informe 0 ou mais.")
    if n > MAXIMO:
        raise _invalido("O estoque virtual é grande demais.")
    return n


def validar(ligado_pedido: Any, numero: Any) -> tuple[bool, int | None]:
    """(ligado, número) do corpo da rota, ou `EstoqueVirtualError` 422 com o motivo."""
    if not isinstance(ligado_pedido, bool):
        raise _invalido("Diga se o estoque virtual fica ligado ou desligado (ligado: sim ou não).")
    n = _numero(numero)
    if ligado_pedido and n is None:
        raise _invalido("Para ligar o estoque virtual, informe o número (0 ou mais).")
    return ligado_pedido, n


async def _vinculo(
    session: AsyncSession, user: User, link_id: UUID
) -> tuple[ProductLink, Integration, Product]:
    """O vínculo, a conta e o produto — com a cerca da equipe (fora dela responde 404, como se não
    existisse)."""
    from app.deps.team_scope import resolve_team_scope

    link = await session.get(ProductLink, link_id)
    integ = await session.get(Integration, link.integration_id) if link is not None else None
    if integ is not None:
        scope = await resolve_team_scope(session, user)
        if not scope.unrestricted and integ.id not in scope.integration_ids:
            integ = None
    if link is None or integ is None:
        raise EstoqueVirtualError(404, "vinculo_nao_encontrado", "Vínculo não encontrado.")
    if link.platform == IntegrationPlatform.BLING:
        raise EstoqueVirtualError(
            409,
            "vinculo_bling",
            "O vínculo do Bling guarda o saldo do produto: estoque virtual é só de anúncio.",
        )
    product = await session.get(Product, link.product_id)
    if product is None:
        raise EstoqueVirtualError(404, "vinculo_nao_encontrado", "Vínculo não encontrado.")
    return link, integ, product


async def _resposta(
    session: AsyncSession,
    link: ProductLink,
    product: Product,
    *,
    envio: dict[str, Any] | None,
    avisos: list[str],
) -> dict[str, Any]:
    from app.services.vinculo_manual import vinculo_out

    vinculo = await vinculo_out(session, link)  # recarrega o vínculo
    if link.product_id != product.id:
        # O envio pode ter movido o vínculo (ML com SKU trocado): o X é do produto de agora.
        product = await session.get(Product, link.product_id) or product
    await session.refresh(product)
    com_virtual, sem_virtual = await numero_para_o_anuncio(session, product, link)
    return {
        "vinculo": vinculo,
        "ligado": bool(link.estoque_virtual_ligado),
        "numero": link.estoque_virtual,
        "sem_virtual": sem_virtual,
        "com_virtual": com_virtual,
        "envio": envio,
        "aviso": " ".join(avisos) if avisos else None,
        "avisos": avisos,
    }


async def consultar(session: AsyncSession, user: User, link_id: UUID) -> dict[str, Any]:
    """O estado do virtual e o X ("sem o virtual o anúncio recebe X") com o saldo guardado agora,
    sem enviar nada nem ler o Bling."""
    link, _integ, product = await _vinculo(session, user, link_id)
    return await _resposta(session, link, product, envio=None, avisos=[])


def _avisos_do_envio(envio: dict[str, Any] | None) -> list[str]:
    if not envio:
        return []
    status = envio.get("status")
    codigo = envio.get("error_code")
    if status == "ok":
        return []
    if codigo == "vacation_mode":
        return [
            "A conta está em modo férias: o envio está pausado; o número fica guardado e vale "
            "quando sair do modo férias."
        ]
    if codigo == "archived":
        return ["A conta está arquivada: o DaVinci não envia estoque para ela."]
    motivo = codigo or envio.get("detalhe") or status
    return [f"O envio de agora não passou ({motivo}): o número escolhido vale no próximo envio."]


async def definir(
    session: AsyncSession,
    user: User,
    link_id: UUID,
    *,
    ligado: Any,
    numero: Any,
) -> dict[str, Any]:
    """Liga, desliga ou muda o número do virtual de UM vínculo, grava quem/quando e envia na hora
    o estoque desse vínculo como o sincronizar individual. Desligar mantém o último número guardado
    (não vale enquanto desligado). O envio pulado (modo férias, anúncio pausado…) ou com erro não
    desfaz nada: o número vale no próximo envio."""
    from app.services.vinculo_manual import enviar_estoque

    novo_ligado, novo_numero = validar(ligado, numero)
    link, integ, product = await _vinculo(session, user, link_id)
    if novo_ligado and integ.archived_at is not None:
        raise EstoqueVirtualError(
            409,
            "conta_arquivada",
            f"A conta {integ.name} está arquivada: o DaVinci não envia estoque para ela.",
        )
    antes = (bool(link.estoque_virtual_ligado), link.estoque_virtual)
    if novo_numero is None:
        novo_numero = link.estoque_virtual  # desligar sem número: guarda o último
    if antes != (novo_ligado, novo_numero):
        link.estoque_virtual_ligado = novo_ligado
        link.estoque_virtual = novo_numero
        link.estoque_virtual_por = user.id
        link.estoque_virtual_em = datetime.now(UTC)
    await session.commit()
    logger.info(
        "estoque_virtual_gravado",
        link_id=str(link.id),
        integration_id=str(link.integration_id),
        platform=link.platform.value,
        antes_ligado=antes[0],
        antes_numero=antes[1],
        ligado=novo_ligado,
        numero=novo_numero,
        actor_user_id=str(user.id),
    )

    envio = await enviar_estoque(session, user, product, link, trigger="estoque_virtual")
    avisos = _avisos_do_envio(envio)
    if novo_ligado and novo_numero == 0 and link.platform in _PLATAFORMAS_FLEX:
        avisos.append(
            "Com o virtual 0 o anúncio recebe 0, e o Flex trata esta variação como parada."
        )
    return await _resposta(session, link, product, envio=envio, avisos=avisos)


def apagar_da_linha(link: ProductLink, user: User | None) -> None:
    """Desfazer o vínculo apaga o virtual dele (M-159 item 5) — usado quando o registro volta ao
    automático de produto excluído em vez de ser apagado (`vinculo_manual.desfazer`)."""
    if link.estoque_virtual_ligado or link.estoque_virtual is not None:
        link.estoque_virtual_ligado = False
        link.estoque_virtual = None
        link.estoque_virtual_por = user.id if user is not None else None
        link.estoque_virtual_em = datetime.now(UTC)
