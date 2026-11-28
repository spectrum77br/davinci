"""Quadros "Fotos medidas" e "Fotos salvado" POR PRODUTO (M-126, migration 0524).

Pedido M-126 do Harry (28/11/2026): no cadastro do produto (Produtos 2), "Fotos medidas" (as fotos
que comprovam as dimensões, para servir de referência nos chamados) e "Fotos salvado". Os dois são
do PRODUTO, pelo código sem a tag de envio (`sku_base`, a chave da Cor e da Margem mín: dg115.ci e
dg115.sp dividem as mesmas fotos), e não da linha da Tabela de Preços como Fotos e Embalagem —
funcionam também em produto sem linha.

ONDE FICAM NO MEGA: cada quadro tem a sua pasta, dentro da pasta do produto:

    {raiz da conta}/Produtos 2/Fotos por produto/<sku_base>/Fotos medidas
    {raiz da conta}/Produtos 2/Fotos por produto/<sku_base>/Fotos salvado

(com a raiz "/" de produção: "/Produtos 2/Fotos por produto/dg115/Fotos medidas"). A pasta nasce no
primeiro envio e fica gravada em `produto_midias.pasta_mega` (com o link e a contagem), para achar
as fotos pelo código depois. Fora de /Celular, /Malas e /uranyx de propósito: o seletor "Trocar
pasta" da Tabela de Preços só oferece pastas dessas três raízes, o portal das agências só lê a pasta
da linha, e a listagem de 2 níveis da sincronização/recontagem da madrugada só enxerga
"/Produtos 2/Fotos por produto" (uma pasta; nenhum produto da Tabela tem esse nome, e a contagem
dela não é gravada em linha nenhuma). Nada existente no MEGA é movido, renomeado ou apagado.

O envio é o mesmo do quadro Fotos (o /upload, o /export e o /media_counts do sidecar MEGAcmd),
com os mesmos tipos de arquivo (imagens e vídeos, mega_midias.EXT_POR_TIPO["fotos"]), o mesmo
limite (60 arquivos por envio) e a mesma permissão (editar a Tabela de Preços › Produtos).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import structlog

from app.models import ProdutoMidia
from app.models.produto_regras import QUADROS_FOTOS
from app.services.mega_fotos import MegaError, sidecar_request
from app.services.mega_midias import raiz_da_conta

logger = structlog.get_logger()

PASTA_PRODUTOS2 = "Produtos 2"
PASTA_POR_PRODUTO = "Fotos por produto"
# A pasta do produto é o próprio sku_base. Só o que é seguro como NOME de pasta no MEGA: começa
# com letra ou número e segue com letras, números, ".", "+", "-", "_" e espaço (sem "/", "\",
# curinga "*"/"?" nem caractere de controle). Código fora disso não ganha os quadros (400).
_NOME_DE_PASTA = re.compile(r"[^\W_][\w.+\- ]*")


def serve_de_pasta(base: str) -> bool:
    return bool(_NOME_DE_PASTA.fullmatch(base))


def pasta_padrao(base: str, quadro: str) -> str:
    """Onde o primeiro envio de um quadro cria a pasta."""
    raiz = raiz_da_conta().rstrip("/")
    return f"{raiz}/{PASTA_PRODUTOS2}/{PASTA_POR_PRODUTO}/{base}/{QUADROS_FOTOS[quadro]}"


def quadro_out(base: str, quadro: str, row: ProdutoMidia | None) -> dict[str, Any]:
    """O que a tela precisa de UM quadro. As chaves de pasta/link/contagem têm os mesmos nomes da
    rota da linha (/api/pricing/mega/products/{id}), para o selo e a janela (MidiasProdutoDrawer)
    usarem a mesma conta: sem pasta = "+ Adicionar"; contagem None = "Ver pasta"; 0 e 0 = "Pasta
    vazia"; senão "2 fotos" (e "1 vídeo" embaixo)."""
    pasta = row.pasta_mega if row is not None else None
    return {
        "quadro": quadro,
        "titulo": QUADROS_FOTOS[quadro],
        "sku_base": base,
        "fotos_path": pasta,
        "fotos_url": row.link_mega if row is not None else None,
        "fotos_count": row.fotos_count if row is not None else None,
        "videos_count": row.videos_count if row is not None else None,
        "midias_contadas_em": row.midias_contadas_em if row is not None else None,
        # Onde o próximo envio grava (a gravada; sem ela, a padrão).
        "pasta_destino": pasta or pasta_padrao(base, quadro),
    }


def _int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


async def recontar(row: ProdutoMidia) -> None:
    """Conta as fotos e os vídeos da pasta do quadro e grava na linha (sem commit). Erro do
    sidecar sobe como MegaError. Resposta sem `fotos` (sidecar que não contou) não mexe em nada."""
    if not row.pasta_mega:
        return
    cnt = await sidecar_request(
        "GET", "/media_counts", params={"path": row.pasta_mega}, timeout=300.0
    )
    fotos = _int(cnt.get("fotos"))
    if fotos is None:
        return
    row.fotos_count = fotos
    row.videos_count = _int(cnt.get("videos")) or 0
    row.midias_contadas_em = datetime.now(UTC)


async def recontar_sem_falhar(row: ProdutoMidia, **log: Any) -> None:
    """Depois do envio a contagem é o de menos: o arquivo já está no MEGA e o link já foi gravado.
    Se a contagem falhar, o "Recontar" da janela acerta depois."""
    try:
        await recontar(row)
    except (MegaError, KeyError, TypeError, ValueError) as exc:
        logger.warning(
            "produto_midias_recontagem_falhou", pasta=row.pasta_mega, erro=str(exc), **log
        )
