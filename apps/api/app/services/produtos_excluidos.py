"""O que o DaVinci faz logo depois que um produto é excluído no cadastro do ERP (a lixeira do
Estoque › Produtos ou a API, product.delete) — Prévia 113, 07/12/2026.

O ERP só marca o produto "deleted" no cadastro dele e não avisa ninguém (e não ganha acesso novo:
compose, .env e a fila ficam como estão). Quem percebe é o VIGIA daqui (`vigiar`, cron de 1 min
no worker default): lê o CSV de produtos do ERP — a mesma leitura do acerto da Vendas e da
Compras (M-615) —, compara os códigos "deleted" com os que já viu (no Redis) e, para os novos, põe
na fila da tela o job `produtos_excluidos_no_erp`, que chama `depois_da_exclusao`, mesmo se a tela
fechou. Cada parte no seu try, nesta ordem:

1. M-618: o "E" na cópia products (services/produto_excluido_copia.marcar_na_copia);
2. M-617: a tela Vendas (services/pricing/linhas_do_cadastro_acerto.acertar_excluidos);
3. M-616: o vínculo anúncio → produto desfeito, com 0 antes no anúncio que tem estoque
   (services/vinculo_manual.desfazer_por_produtos).

Uma parte que falhar não segura as outras; o que ficar, a rede de segurança de cada uma pega. A
parte que levantar erro, devolver "erro" ou uma situação de TENTA_DE_NOVO — e o job cortado no
meio (prazo do job, deploy) — devolve os códigos ao vigia, que manda o lote de novo na volta
seguinte (todas as partes de novo: cada parte tem de ser idempotente), até REENVIOS_MAX vezes."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime

import structlog

logger = structlog.get_logger()

JOB = "produtos_excluidos_no_erp"
# Os códigos "deleted" que o vigia já viu (minúsculos, um conjunto do Redis: SADD/SREM, sem ler e
# regravar o todo, para a volta do vigia não desfazer o `esquecer` do job). A MARCA mora no próprio
# conjunto (ele nunca fica vazio): sem o conjunto (a 1ª volta, ou o Redis perdeu a chave), o vigia
# só guarda o que vê e nada do que já estava excluído é tratado como novo (o Kit N de um kit
# excluído há tempos não esvazia; a linha, a rede de segurança tira).
CHAVE_VISTOS = "produtos_excluidos:vistos"
MARCA = "__comecou__"
# Quantas vezes um código volta ao vigia (a parte que não deu); depois, desiste e registra (a
# rede de segurança de cada parte pega o que ficar). A contagem vale 1 dia.
CHAVE_REENVIOS = "produtos_excluidos:reenvios"
REENVIOS_MAX = 30
VALIDADE_REENVIOS_S = 24 * 3600
# A situação de uma parte que pede a volta dos códigos ao vigia (além das do acerto que tentam de
# novo: OCUPADO, MUDOU, ERP_FORA).
ERRO = "erro"


def _codigos(codigos: Sequence[str]) -> list[str]:
    """Os códigos como vieram (com a tag), sem vazio e sem repetir (sem diferenciar maiúscula)."""
    out: dict[str, str] = {}
    for c in codigos or ():
        t = str(c or "").strip()
        if t:
            out.setdefault(t.lower(), t)
    return list(out.values())


async def copia_products(codigos: Sequence[str]) -> dict:
    """M-618: os mesmos códigos ficam "E" na cópia products (services/produto_excluido_copia; com
    a chave copia_marca_excluido_do_erp desligada, só simula e registra). ERP fora → "erp_fora"
    (TENTA_DE_NOVO): o lote volta ao vigia."""
    from app.services import produto_excluido_copia

    return await produto_excluido_copia.marcar_na_copia(list(codigos))


async def vendas(codigos: Sequence[str]) -> dict:
    """M-617: as linhas da tela Vendas que saem por estes códigos e as colunas Kit N vazias. Não
    deu (a trava, as linhas mudando, o ERP fora depois das tentativas, ou erro): o lote volta ao
    vigia (`depois_da_exclusao`); a linha, a rede de segurança do acerto também tira e o Kit N, o
    acerto esvazia quando puder (os códigos ficam pendentes nele desde o começo da ação)."""
    from app.services.pricing import linhas_do_cadastro_acerto as acerto

    return (await acerto.acertar_excluidos_com_espera(codigos)).como_dict()


async def vinculos(codigos: Sequence[str]) -> dict:
    """M-616: o vínculo anúncio → produto desfeito (services/vinculo_manual.desfazer_por_produtos):
    o anúncio com estoque recebe 0 antes e a chave fica marcada, para o automático não religar.
    O cadastro do ERP não respondeu → "erp_fora" (TENTA_DE_NOVO): o lote volta ao vigia. A loja
    que recusa o 0 deixa o vínculo ("parcial"): não volta ao vigia — a rede de segurança da
    varredura das 10h tenta de novo."""
    from app.db import session_scope
    from app.services import vinculo_manual

    async with session_scope() as session:
        r = await vinculo_manual.desfazer_por_produtos(session, list(codigos), simular=False)
    return {k: v for k, v in r.items() if k != "anuncios"} | {
        "falhas": [
            {k: a.get(k) for k in ("plataforma", "conta", "anuncio", "variacao", "motivo")}
            for a in r.get("anuncios", [])
            if a.get("resultado") == vinculo_manual.RESULTADO_FALHOU
        ][:20]
    }


PARTES = (("copia_products", copia_products), ("vendas", vendas), ("vinculos", vinculos))


def _de_novo(situacao: object) -> bool:
    from app.services import produto_excluido_copia
    from app.services.pricing import linhas_do_cadastro_acerto as acerto

    return (
        situacao == ERRO
        or situacao in acerto.TENTA_DE_NOVO
        or situacao in produto_excluido_copia.TENTA_DE_NOVO
    )


async def depois_da_exclusao(codigos: Sequence[str]) -> dict:
    """As partes, na ordem (M-618 → M-617 → M-616), cada uma no seu try. Alguma não deu (erro,
    "erro" ou TENTA_DE_NOVO) ou o job foi cortado no meio: o lote volta ao vigia (`esquecer`)."""
    lista = _codigos(codigos)
    out: dict[str, dict] = {}
    if not lista:
        return out
    try:
        for nome, parte in PARTES:
            try:
                out[nome] = await parte(lista)
            except Exception:  # noqa: BLE001 — uma parte não segura as outras
                logger.exception("produtos_excluidos_parte_falhou", parte=nome, codigos=lista[:20])
                out[nome] = {"situacao": ERRO}
    except BaseException:
        # Cortado (o prazo do job ou o deploy: CancelledError): o lote volta ao vigia.
        await esquecer(lista)
        raise
    if any(_de_novo((r or {}).get("situacao")) for r in out.values()):
        await esquecer(lista)
    return out


async def agora(codigos: Sequence[str]) -> dict:
    """M-619: a janela da lixeira do Estoque › Produtos acabou de excluir estes códigos e não
    espera o vigia: as mesmas partes, na hora, só para os que já estão "deleted" no cadastro do
    ERP (lido agora). Eles entram nos vistos ANTES, para o vigia não mandar o mesmo lote de novo;
    se uma parte pedir nova tentativa, `depois_da_exclusao` os tira dos vistos e o vigia refaz.
    O cadastro não respondeu: "erp_fora", nada foi feito aqui (o vigia faz quando responder)."""
    from app.redis_client import redis
    from app.services import produto_excluido_copia

    pedidos = _codigos(codigos)
    excluidos = await produto_excluido_copia.excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None:
        return {"situacao": "erp_fora", "codigos": [], "partes": {}}
    lista = [c for c in pedidos if c.lower() in excluidos]
    if not lista:
        return {"situacao": "nada", "codigos": [], "partes": {}}
    try:
        if _texto(await redis.type(CHAVE_VISTOS)) == "set":
            await redis.sadd(CHAVE_VISTOS, *sorted(c.lower() for c in lista))
    except Exception as e:  # noqa: BLE001 — sem os vistos, o vigia só repete (não acha o que fazer)
        logger.warning("produtos_excluidos_agora_sem_vistos", erro=type(e).__name__)
    partes = await depois_da_exclusao(lista)
    logger.info(
        "produtos_excluidos_agora",
        codigos=lista[:20],
        **{nome: (r or {}).get("situacao") for nome, r in partes.items()},
    )
    return {"situacao": "feito", "codigos": lista, "partes": partes}


# --------------------------------------------------------------- o vigia (cron de 1 min)


async def esquecer(codigos: Sequence[str]) -> None:
    """Tira os códigos dos vistos: a próxima volta do vigia os manda de novo. O código que já
    voltou REENVIOS_MAX vezes fica visto (desiste e registra)."""
    from app.redis_client import redis

    tirar: list[str] = []
    try:
        for c in sorted({c.strip().lower() for c in codigos if c and c.strip()}):
            n = int(await redis.hincrby(CHAVE_REENVIOS, c, 1))
            if n <= REENVIOS_MAX:
                tirar.append(c)
            else:
                logger.warning("produtos_excluidos_desistiu", codigo=c, reenvios=n - 1)
        await redis.expire(CHAVE_REENVIOS, VALIDADE_REENVIOS_S)
        if tirar:
            await redis.srem(CHAVE_VISTOS, *tirar)
    except Exception as e:  # noqa: BLE001 — a rede de segurança tira a linha de qualquer jeito
        logger.warning("produtos_excluidos_esquecer_falhou", erro=type(e).__name__)


def _texto(b: object) -> str:
    return b.decode() if isinstance(b, bytes) else str(b)


async def vigiar(produtos=None) -> dict:
    """Uma volta do vigia. `produtos` = o cadastro do ERP (sem ele, lê o CSV). Novos "deleted" →
    o job na fila da tela (um por lote: o id é o dos códigos) e só então ficam como vistos (fila
    fora do ar: a próxima volta tenta de novo). Código que some do CSV continua visto (CSV
    cortado não faz um excluído antigo parecer novo); o que volta a ativo/inativo sai dos
    vistos (excluído de novo, conta de novo)."""
    from app.redis_client import redis
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    if produtos is None:
        try:
            produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
        except leitura.CadastroErpError as e:
            return {"situacao": "erp_fora", "erro": str(e)[:200]}
    excluidos = _codigos([p.sku for p in produtos if p.excluido])
    voltaram = {p.sku.strip().lower() for p in produtos if not p.excluido}
    agora = {c.lower() for c in excluidos}
    tipo = _texto(await redis.type(CHAVE_VISTOS))
    if tipo != "set":
        if tipo != "none":
            await redis.delete(CHAVE_VISTOS)  # outro formato (não devia): começa de novo
        await redis.sadd(CHAVE_VISTOS, MARCA, *sorted(agora))
        return {"situacao": "comecou", "excluidos": len(agora)}
    vistos = {_texto(c) for c in await redis.smembers(CHAVE_VISTOS)} - {MARCA}
    novos = [c for c in excluidos if c.lower() not in vistos]
    # Só o que muda nesta volta: os novos entram (depois de irem para a fila) e o que voltou a
    # ativo/inativo sai (excluído de novo, conta de novo). Código que some do CSV continua visto.
    if vistos & voltaram:
        await redis.srem(CHAVE_VISTOS, *sorted(vistos & voltaram))
    if novos:
        from app.worker_pool import get_arq_ui_pool

        lote = hashlib.sha256(",".join(sorted(c.lower() for c in novos)).encode()).hexdigest()[:16]
        # O minuto no id: o mesmo lote excluído de novo depois (restaurado no meio) é outro job
        # (o resultado do anterior fica guardado 1 h e seguraria o id).
        minuto = datetime.now(UTC).strftime("%Y%m%d%H%M")
        try:
            pool = await get_arq_ui_pool()
            job = await pool.enqueue_job(JOB, novos, _job_id=f"{JOB}:{lote}:{minuto}")
        except Exception as e:  # noqa: BLE001 — a próxima volta tenta de novo
            logger.warning("produtos_excluidos_vigia_fila_fora", erro=type(e).__name__)
            return {"situacao": "fila_fora", "novos": novos[:20]}
        if job is None:
            # O mesmo id já está na fila ou com resultado guardado (outra volta no mesmo minuto):
            # não conta como enviado; a volta do minuto seguinte (outro id) manda.
            return {"situacao": "fila_repetida", "novos": novos[:20]}
        await redis.sadd(CHAVE_VISTOS, *sorted(c.lower() for c in novos))
    return {"situacao": "avisou" if novos else "nada", "novos": novos[:20]}
