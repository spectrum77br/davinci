"""Vigia da soma por família — anúncio preso no número antigo.

Eduardo (22/09/2026): com a soma ligada, o anúncio mostra o total de todos os
lotes de venda. Só que o número publicado passou a depender do estoque do
IRMÃO, e nada no Bling avisa o irmão quando o outro lote vende. Isso já foi
corrigido nos dois caminhos que republicam (webhook de produto e varredura
diária), mas o desenho ficou com uma dependência nova e silenciosa: se um
desses caminhos falhar, o anúncio segue vendendo com um número que não é mais
verdade e ninguém percebe.

O vigia olha pelo lado do resultado, não do mecanismo: para cada anúncio das
linhas com a soma ligada, compara o que ESTÁ publicado (`product_links.stock`,
o espelho do que foi empurrado) com o que DEVERIA estar (`saldo_publicavel`, limitado
pelo estoque virtual do vínculo quando ligado — M-159).
Anúncio parado fora da tolerância vira aviso no Threema.

POR QUE A TOLERÂNCIA EM HORAS: logo depois de ligar a soma, ou depois de uma
venda, é normal um anúncio ficar alguns minutos com o número velho até a fila
de sync alcançá-lo. Acusar isso seria só barulho. O que interessa é o anúncio
que está errado há horas — esse não vai se resolver sozinho.

QUEM RECEBE vem de Cadastros › Envios Threema (tarefa 16, F1). A semente
copiou a lista do `.env` antigo deste vigia, que nasceu vazia de propósito
(medir por alguns dias antes de começar a acordar alguém): com a lista vazia
o envio nasce DESLIGADO no Cadastro (`threema_envios._lista_vazia_desliga`),
e o vigia roda, mede e loga, mas não manda mensagem nem acende sino — como
antes. Para começar a avisar, escolha quem recebe e ligue o envio na tela.
Ligado com ninguém válido na lista (ex.: a única pessoa foi suspensa), também
não manda — o núcleo grava o registro e acende o sino dos admins, e a tela
fica vermelha até alguém ser escolhido ou o envio ser desligado.

ANTI-SPAM: o cron roda 2x por dia. Não há tabela de estado — o aviso repete
enquanto o problema existir, o que é o comportamento certo para uma coisa que
alguém precisa ir consertar. Some sozinho quando os anúncios voltam a bater.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import IntegrationPlatform, Product, ProductLink
from app.services import estoque_virtual, saldo_lojas_erp, threema_envios
from app.services.estoque_familia import chave_familia, familia_ligada
from app.services.threema_catalogo import K

logger = structlog.get_logger()

# Status de link que representam anúncio vivo — os mesmos que o orquestrador
# considera ao empurrar estoque.
_STATUS_VIVOS = ("ok", "pending", "requires_review")

# Quanto tempo um anúncio pode ficar com o número velho antes de virar aviso.
# A fila de sync leva minutos; horas significa que alguma coisa não rodou.
_TOLERANCIA_HORAS = 6

# Acima disto o aviso vira "a soma parou", não "um anúncio atrasou".
_LIMITE_ALARME = 20


def _texto_aviso(atrasados: list[dict], total: int) -> str:
    linhas = [
        f"⚠️ Estoque somado: {len(atrasados)} de {total} anúncios estão com o "
        f"número antigo há mais de {_TOLERANCIA_HORAS}h.",
        "",
        "O anúncio mostra o total de todos os lotes. Estes ficaram parados no "
        "número de antes, então estão vendendo com estoque desatualizado:",
        "",
    ]
    for item in atrasados[:15]:
        linhas.append(
            f"• {item['sku']} ({item['plataforma']}): mostra {item['publicado']}, "
            f"deveria mostrar {item['esperado']} — parado desde {item['desde']}"
        )
    if len(atrasados) > 15:
        linhas.append(f"• ... e mais {len(atrasados) - 15}")
    linhas += [
        "",
        "Para resolver: Sincronizar Todos, ou aguardar a varredura diária de "
        "quem é dono desses produtos.",
    ]
    return "\n".join(linhas)


async def _medir(session: AsyncSession) -> dict:
    """Compara publicado × esperado em todos os anúncios das linhas somadas."""
    produtos = {
        p.id: p
        for p in (
            await session.execute(
                select(Product).where(Product.situacao == "A", Product.sku.is_not(None))
            )
        )
        .scalars()
        .all()
    }
    links = (
        (
            await session.execute(
                select(ProductLink).where(
                    ProductLink.last_sync_status.in_(_STATUS_VIVOS),
                    # O vínculo do Bling guarda o saldo PRÓPRIO do lote (é a
                    # origem do estoque, não um anúncio): nunca mostra o total
                    # da família e virava "atrasado" falso. Morto não recebe envio.
                    ProductLink.platform != IntegrationPlatform.BLING,
                    ProductLink.morto_desde.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    # Só famílias com 2+ lotes ativos: nas de um lote só a soma é o próprio
    # saldo e não há o que vigiar (com a soma para todas as linhas, seriam
    # milhares de anúncios e qualquer divergência antiga viraria alarme).
    membros: dict[str, int] = {}
    for prod in produtos.values():
        chave = chave_familia(prod.sku)
        if chave is not None:
            membros[chave] = membros.get(chave, 0) + 1

    corte = datetime.now(UTC) - timedelta(hours=_TOLERANCIA_HORAS)
    cache: dict[str, int] = {}
    total = certos = 0
    atrasados: list[dict] = []
    recentes = 0

    for link in links:
        produto = produtos.get(link.product_id)
        if produto is None or not familia_ligada(produto.sku):
            continue
        if membros.get(chave_familia(produto.sku) or "", 0) < 2:
            continue
        total += 1
        # M-159: o que o anúncio DEVE mostrar é o que o envio manda — com o estoque virtual do
        # vínculo ligado, o limitado (sem isto o vigia acusaria atraso em todo virtual).
        try:
            esperado, _sem_virtual = await estoque_virtual.numero_para_o_anuncio(
                session, produto, link, cache=cache
            )
        except saldo_lojas_erp.SemRegistroNoEstoqueError:
            total -= 1  # M-705, Ligado: sem registro no Estoque, nada é enviado — nada a vigiar
            continue
        publicado = int(link.stock) if link.stock is not None else None
        if publicado == esperado:
            certos += 1
            continue
        quando = link.last_sync_at
        if quando is not None and quando.tzinfo is None:
            quando = quando.replace(tzinfo=UTC)
        if quando is not None and quando > corte:
            # Ainda dentro da janela normal da fila de sync.
            recentes += 1
            continue
        atrasados.append(
            {
                "sku": produto.sku,
                "plataforma": getattr(link.platform, "value", str(link.platform)),
                "publicado": publicado,
                "esperado": esperado,
                "desde": quando.strftime("%d/%m %H:%M") if quando else "nunca sincronizado",
            }
        )

    atrasados.sort(key=lambda x: (x["sku"], x["plataforma"]))
    return {
        "total": total,
        "certos": certos,
        "aguardando_fila": recentes,
        "atrasados": atrasados,
    }


async def vigia_estoque_familia_sweep() -> dict:
    """Mede e, se houver anúncio parado fora da tolerância, avisa no Threema."""
    settings = get_settings()
    if not getattr(settings, "estoque_familia_ativo", False):
        return {"skipped": "soma_desligada"}

    async with session_scope() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        medida = await _medir(session)

    atrasados = medida["atrasados"]
    resumo = {
        "anuncios": medida["total"],
        "certos": medida["certos"],
        "aguardando_fila": medida["aguardando_fila"],
        "atrasados": len(atrasados),
        "alarme": len(atrasados) >= _LIMITE_ALARME,
    }
    if not atrasados:
        return resumo

    # Sem carimbo: o aviso repete a cada rodada enquanto o problema existir.
    # Desligado ou ninguém válido = a rodada não avisa e nada fica guardado (o
    # `descarta` do catálogo): ao religar, a rodada seguinte avisa o que
    # continuar atrasado.
    try:
        envio = await threema_envios.enviar(
            K.PRODUTOS_VIGIA_SOMA_FAMILIA, _texto_aviso(atrasados, medida["total"])
        )
    except Exception as exc:  # noqa: BLE001
        # Best-effort: falhar o aviso não pode derrubar o tick; o próximo
        # avisa de novo, porque o problema continua lá.
        logger.warning("vigia_estoque_familia_threema_falhou", error=str(exc)[:300])
        resumo["aviso"] = "threema_falhou"
        return resumo
    if envio.get("motivo") == "desligado":
        resumo["aviso"] = "envio_desligado"
    elif envio.get("motivo") == "sem_destinatarios":
        resumo["aviso"] = "recipients_vazio"
    else:
        resumo["avisados"] = len(envio.get("sent", []))
        resumo["falharam"] = len(envio.get("failed", []))
    return resumo
