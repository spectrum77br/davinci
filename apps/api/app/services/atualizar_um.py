# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do listings_import.
"""Atualizar › "Um anúncio" (M-815, Harry 12/12/2026).

Pedido: "Número do anúncio (MLB, ASIN ou ID). Lê só esse anúncio, em todas as contas onde ele
existe, e já vincula, em segundos. Roda mesmo com outra leitura em andamento. Se não achar, avisa:
'Anúncio não encontrado em nenhuma conta'."

COMO:
  * O número diz a loja: MLB… = Mercado Livre; só dígitos = Shopee (até 14) ou TikTok (15 ou mais;
    anuncio_lookup.plataforma_do_id); 10 letras/dígitos com alguma letra (B0…) = ASIN da Amazon.
  * As contas: as do botão (`produtos_botoes.contas_do_botao`: não arquivadas, sem o Bling, só as da
    equipe de quem pede) daquela loja. Cada conta é perguntada só por esse anúncio (ML /items/{id}
    com o dono conferido; Shopee get_item_base_info + modelos; TikTok o produto da loja). Na Amazon
    a oferta é pelo seller-SKU: os SKUs do ASIN vêm do que o DaVinci já leu (variações e vínculos
    da conta) e cada um é lido agora (Listings Items, só leitura). ASIN que o DaVinci nunca leu
    numa conta não é achado nela (a Amazon não dá a oferta pelo ASIN): fica para o Por conta.
  * O que achou: as variações vão para a aba (`listing_variations`, sem abrir leitura da conta: a
    "hora da última leitura" não muda e nada vira "sumiu da loja"; só ML, Shopee e Amazon) e o
    vínculo segue a regra que vale (services/vincular_lidos: código exato; com a chave
    ANUNCIOS_VINCULO_SEM_TAG ligada, também o código sem a tag, só no anúncio ativo).

O QUE NÃO FAZ: não grava a lista (`listings`) — o robô do Flex lê a lista; sem ela, ele não vê
este anúncio sem vínculo no meio da leitura, então não pega a trava do Flex —, não move nem
apaga vínculo, não envia estoque nem preço (o vínculo novo recebe o Estoque de venda na rodada do
DaVinci, como qualquer vínculo; NÃO é o Sincronizar anúncio, que manda estoque na hora) e não
entra na trava de massa (roda com outra leitura em andamento: uma chamada por conta).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Integration, IntegrationPlatform, User
from app.services import anuncios_variacoes as av
from app.services.anuncio_lookup import _busca_no_marketplace, _normaliza_id, plataforma_do_id

logger = structlog.get_logger()

P = IntegrationPlatform
_ASIN_RE = re.compile(r"^(?=.*[A-Z])[A-Z0-9]{10}$")
MSG_NAO_ACHOU = "Anúncio não encontrado em nenhuma conta."
MSG_NUMERO = "Digite o número do anúncio (MLB, ASIN ou ID)."
MSG_FORMATO = "Não reconheci esse número. Use o MLB do Mercado Livre, o ASIN da Amazon ou o ID."


class NumeroInvalido(ValueError):  # noqa: N818 — nome em português, como o resto
    pass


def _schema() -> str:
    return get_settings().database_schema


def plataforma_do_numero(numero: str) -> IntegrationPlatform | None:
    texto = (numero or "").strip()
    achada = plataforma_do_id(texto)
    if achada is not None:
        return achada
    if _ASIN_RE.match(texto.upper()):
        return P.AMAZON
    return None


async def _skus_do_asin(session: AsyncSession, integ: Integration, asin: str) -> list[str]:
    sc = _schema()
    rows = await session.execute(
        text(
            f'SELECT external_id FROM "{sc}".listing_variations'
            " WHERE integration_id = :i AND (upper(asin) = :a OR upper(variation_id) = :a)"
            f' UNION SELECT external_id FROM "{sc}".product_links'
            " WHERE integration_id = :i AND upper(variation_id) = :a"
        ),
        {"i": integ.id, "a": asin.upper()},
    )
    return sorted({(r[0] or "").strip() for r in rows.all() if (r[0] or "").strip()})


async def _linhas_amazon(
    session: AsyncSession, integ: Integration, asin: str, skus: list[str]
) -> list[dict]:
    from app.services.auto_link import _amazon_client_for

    if not skus:
        return []
    client = _amazon_client_for(integ, session)
    linhas: list[dict] = []
    for sku in skus:
        item = await client.get_listing_item(sku)
        if item is None:
            continue
        if not item.get("variation_id"):
            item["variation_id"] = asin.upper()
            item["asin"] = asin.upper()
        linhas.append(item)
    return linhas


def _nao_achou(erros: list[dict[str, Any]]) -> str:
    """O aviso de "não achou": a conta que deu erro aparece (erro não é não ter o anúncio)."""
    if not erros:
        return MSG_NAO_ACHOU
    contas = "; ".join(f"{e['conta']} ({e['motivo']})" for e in erros[:5])
    return f"{MSG_NAO_ACHOU} Não deu para ler {len(erros)} conta(s): {contas}"[:400]


def _linha_da_aba(platform: IntegrationPlatform, norm: dict) -> dict | None:
    """A linha da `listing_variations` de um item lido (a régua do coletor)."""
    return av.linha_do_item(platform, norm)


async def atualizar_um(session: AsyncSession, user: User, numero: str) -> dict[str, Any]:
    """Lê UM anúncio em todas as contas (da pessoa) onde ele existe e vincula pela regra que
    vale. Devolve o resumo para a tela. Levanta `NumeroInvalido` (400)."""
    from app.services.produtos_botoes import contas_do_botao
    from app.services.vincular_lidos import montar_regra, vincular_linhas

    texto = (numero or "").strip()
    if not texto:
        raise NumeroInvalido(MSG_NUMERO)
    plataforma = plataforma_do_numero(texto)
    if plataforma is None:
        raise NumeroInvalido(MSG_FORMATO)
    alvo = texto.upper() if plataforma == P.AMAZON else _normaliza_id(texto)
    contas = await contas_do_botao(session, user, [plataforma])
    procuradas = len(contas)
    skus_amazon: dict[Any, list[str]] = {}
    if plataforma == P.AMAZON:
        # Conta sem SKU conhecido para o ASIN nem é chamada.
        for c in contas:
            skus_amazon[c.id] = await _skus_do_asin(session, c, alvo)
        contas = [c for c in contas if skus_amazon[c.id]]

    erros: list[dict[str, Any]] = []
    achadas: list[tuple[Integration, list[dict]]] = []
    # Uma conta por vez: o cliente de cada loja usa ESTA sessão (e, ao renovar o token, grava e
    # faz commit nela) — duas contas ao mesmo tempo na mesma sessão quebram a sessão.
    for integ in contas:
        try:
            if plataforma == P.AMAZON:
                linhas = await _linhas_amazon(session, integ, alvo, skus_amazon[integ.id])
            else:
                linhas = await _busca_no_marketplace(session, integ, alvo)
        except Exception as e:  # noqa: BLE001 — uma conta não derruba as outras
            await session.rollback()
            erros.append({"conta": integ.name, "motivo": f"{type(e).__name__}: {e}"[:200]})
            continue
        if linhas:
            achadas.append((integ, linhas))
    resumo: dict[str, Any] = {
        "numero": alvo,
        "plataforma": plataforma.value,
        "contas_procuradas": procuradas,
        "encontrado": bool(achadas),
        "lidos": 0,
        "vinculados": 0,
        "criados_sem_tag": 0,
        "ja_vinculados": 0,
        "sem_vinculo": 0,
        "contas": [],
        "erros": erros,
        "message": None if achadas else _nao_achou(erros),
        "lido_em": None,
    }
    if not achadas:
        logger.info("atualizar_um_nao_achou", numero=alvo, contas=procuradas)
        return resumo

    regra = await montar_regra(session)
    for integ, linhas in achadas:
        gravadas = 0
        if plataforma in av.PLATAFORMAS_COLETA:
            gravadas = await av.gravar_linhas_avulsas(
                integ.id,
                plataforma,
                [ln for ln in (_linha_da_aba(plataforma, n) for n in linhas) if ln],
            )
        r = await vincular_linhas(session, integ, regra, linhas)
        sem_vinculo = r["vistos"] - r["already_present"] - r["created"]
        resumo["lidos"] += r["vistos"]
        resumo["vinculados"] += r["created"]
        resumo["criados_sem_tag"] += r["criados_sem_tag"]
        resumo["ja_vinculados"] += r["already_present"]
        resumo["sem_vinculo"] += max(0, sem_vinculo)
        resumo["contas"].append(
            {
                "integration_id": str(integ.id),
                "conta": integ.name,
                "plataforma": plataforma.value,
                "variacoes": r["vistos"],
                "guardadas": gravadas,
                "vinculados": r["created"],
                "ja_vinculados": r["already_present"],
                "sem_vinculo": max(0, sem_vinculo),
                "mudancas": r["mudancas"],
            }
        )
    resumo["lido_em"] = datetime.now(UTC)
    logger.info(
        "atualizar_um",
        numero=alvo,
        plataforma=plataforma.value,
        contas=len(achadas),
        vinculados=resumo["vinculados"],
    )
    return resumo
