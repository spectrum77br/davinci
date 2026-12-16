"""Devolução → chamado AUTOMÁTICO na plataforma, com fotos (ML, TikTok, Shopee).

Eduardo, 04/09: "Todos esses motivos aí (Bloqueado, Golpe, Item faltando,
Não recebido, Danificado), se for adicionado lá, vai abrir o chamado
automático … vai ter foto sim e vídeo" / "precisamos fazer isso com todos os
marketplaces". O "chamado" de devolução que o vendedor abre é a contestação
da devolução recebida com problema:

- **Mercado Livre**: revisão da devolução com problema
  (`POST /post-purchase/v1/returns/{return_id}/return-review`, SRF2–SRF7);
  só quando o ML liberou `return_review_fail` pro vendedor.
- **TikTok Shop**: recusa do pacote recebido
  (`POST /return_refund/202309/returns/{return_id}/reject`,
  decision REJECT_RECEIVED_PACKAGE + reverse_reject_return_parcel_reason_1..5);
  só com return_status=BUYER_SHIPPED_ITEM, dentro do prazo do vendedor.
  Caso de SÓ REEMBOLSO (`return_type=REFUND`, o que o vigia
  `chamados_tiktok_reembolso` acompanha — Vinicius 18/09, caso 296936): o
  lançamento responde ESSE caso (decision REJECT_REFUND) com os fatos da
  entrega, as fotos e o link do vídeo — o texto é montado sozinho, o motivo do
  lançamento não muda a resposta (`_recusar_reembolso`).
- **Shopee**: disputa (`POST /api/v2/returns/dispute` com motivo de
  `get_return_dispute_reason` + fotos por módulo de evidência); a partir do
  pacote entregue/aceito (status ACCEPTED, compensação pendente).
  Motivo "Não recebido" com pacote de VOLTA NUNCA vai pela disputa (Vinicius
  22/09; medido: 4 disputas "não recebi" pela API, 0 ganhas, R$ 406,10 pro
  comprador — e a disputa é tiro único por devolução, então a errada queima a
  certa, como no 293460): a abertura vira tarefa do robô no Assistente do
  Vendedor, entregue ou não pela SPX, com o texto FACTUAL
  (`_texto_nao_recebido`: data da entrega, rastreio, pedido; sem cartão do
  vídeo, sem "comprovante da expedição"). Só reembolso (pelo DETALHE do caso,
  não pela linha do Acompanhamento) não tem pacote de volta — ali "não recebi"
  é a alegação do COMPRADOR sobre a ida e a disputa segue pela API, com o
  cartão do vídeo como prova.
- **Amazon** (e demais): NÃO tem API — SAFE-T só no Seller Central. Fica
  registrado na aba com aviso de abrir na mão.

Fluxo:
1. tela Devoluções marca um motivo da lista → `garantir_chamado` registra o
   chamado na aba (services/chamados.abrir_chamado_devolucao) e, se a
   plataforma tem API, deixa uma mensagem `abertura` PENDENTE e troca o canal
   pra `api`;
2. o router enfileira `agendar_disparo` (worker) → `disparar`: resolve o caso
   na plataforma, sobe as fotos da linha (uma vez cada — `ml_file_name` guarda
   a referência), manda a contestação. O que não dá pra fazer AINDA (sem
   foto, plataforma ainda não liberou) fica `pendente` com o código em `erro`
   — a tela mostra e o cron de hora em hora (`processar_pendentes`) tenta de
   novo, até 45 dias;
3. deu certo → `enviada`, chamado ganha a referência (claim/return) e canal
   `api` (no ML o cron fecha sozinho quando o claim encerrar).

Vídeo: nenhuma das APIs aceita vídeo do vendedor; o link do vídeo entra no
texto e o arquivo fica guardado na linha. Sem NENHUMA foto e com o link do
vídeo (coluna Vídeo do Acompanhamento ou "Link envio"), o disparo gera o
CARTÃO DO VÍDEO — imagem com QR code + link (`devolucao_cartao_video`) — e
manda como foto, porque Shopee/TikTok/ML exigem imagem no módulo de evidência
(Vinicius 18/09, 289545: "faz um PDF escrito 'segue vídeo da expedição, clique
para ver o vídeo' e manda o link"). O cartão fica anexado na linha (sem
`created_by`) e é trocado quando o link muda.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Chamado,
    ChamadoAnexo,
    ChamadoMensagem,
    DevolucaoAnexo,
    DevolucaoRastreio,
    Devolution,
    NfEtiquetaArquivo,
    StoreInfo,
    User,
    UserRole,
)
from app.services import chamados as chamados_svc
from app.services import (
    chamados_cobranca,
    logistica_meli,
    logistica_rules,
    logistica_shopee,
    logistica_tiktok,
)
from app.services import chamados_tiktok_reembolso as tiktok_reembolso
from app.services import devolucao_cartao_video as cartao_video
from app.services import devolucao_conferencia as conferencia
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.tiktok import TikTokClient
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

TIPO_ABERTURA = "abertura"
ACAO_REVISAO = "return_review_fail"
# Marcas na mensagem de abertura quando o chamado é encerrado pelo motivo
# (Eduardo 15/09): a tela Devoluções mostra o que ainda falta fazer na mão.
ERRO_RETIRAR_CONTESTACAO = "retirar_contestacao"  # enviada → retirar no painel
ERRO_CONTESTACAO_CANCELADA = "contestacao_cancelada"  # pendente → saiu da fila

PLAT_ML = "ml"
PLAT_TIKTOK = "tiktok"
PLAT_SHOPEE = "shopee"
PLAT_AMAZON = "amazon"
# Plataformas em que a contestação sai pela API.
COM_API = frozenset({PLAT_ML, PLAT_TIKTOK, PLAT_SHOPEE})

# Motivo da tela (minúsculo) → motivo do ML. "Golpe" era "pacote vazio" (Eduardo
# 04/09) até 28/10: no 301650 voltou uma esmerilhadeira no lugar do celular, a
# disputa saiu como "vazio" e perdeu, e a 2ª virou "Não recebi" (culpa da
# transportadora). Vinicius 28/10: Golpe = o comprador TROCOU o produto → "produto
# diferente do enviado" nas três plataformas. O ML só aceita esse motivo com anexo:
# sem foto nenhuma sai "pacote vazio", como antes (`_reason_ml`).
# "Item incorreto" NÃO abre chamado em plataforma nenhuma
# (Eduardo 07/09: "para item incorreto, não deve abrir chamado") — é produto
# errado enviado por nós, não há o que contestar.
MOTIVO_ML: dict[str, str] = {
    "item faltando": "SRF3",  # devolução incompleta
    "danificado (outros)": "SRF2",  # produto chegou danificado (exige foto)
    "golpe": "SRF4",  # produto devolvido diferente do enviado (exige anexo)
    "não recebido": "SRF7",  # pacote não chegou (motivo do pacote, sem anexo)
    # "Bloqueado" = mala voltou travada por senha (Eduardo 04/09: "produto veio,
    # mas bloqueado por senha abre chamado tbm") → outro problema com o produto.
    "bloqueado": "SRF6",
    "mudou de ideia": "SRF6",  # nome antigo de "Bloqueado" (migration 0239)
}
# TikTok — reject reasons do pacote recebido (REJECT_RECEIVED_PACKAGE):
# _1 produto devolvido não é o enviado | _2 não elegível (usado/quebrado) |
# _3 faltam produtos/partes | _4 não recebi o pacote | _5 danificado ou usado.
_TT = "reverse_reject_return_parcel_reason_"
MOTIVO_TIKTOK: dict[str, str] = {
    "item faltando": _TT + "3",
    "danificado (outros)": _TT + "5",
    "golpe": _TT + "1",  # produto devolvido não é o enviado
    "não recebido": _TT + "4",
    "bloqueado": _TT + "5",  # mala com senha = usada, não revendável
    "mudou de ideia": _TT + "5",
}
# Shopee — o id do motivo muda por devolução/região: casa pelo TEXTO (inglês)
# devolvido em get_return_dispute_reason, na ordem de preferência.
MOTIVO_SHOPEE: dict[str, tuple[str, ...]] = {
    "item faltando": ("incomplete return", "missing"),
    "danificado (outros)": ("physical damage", "damage"),
    "golpe": ("wrong return product", "incomplete return", "missing"),
    "não recebido": ("did not receive", "not receive"),
    "bloqueado": ("item is used", "used"),  # 28/09: ver _SHOPEE_PREF_PACOTE
    "mudou de ideia": ("item is used", "used"),
}
REASONS_EXIGEM_FOTO = frozenset({"SRF2", "SRF4"})
REASONS_DO_PACOTE = frozenset({"SRF7"})
# Motivo da tela "o pacote de VOLTA não chegou" (minúsculo, como `_motivo`).
MOTIVO_NAO_RECEBIDO = "não recebido"
# Motivos que abrem chamado mas NÃO exigem o Link de envio em mala/eletro
# (Vinicius 21/09): "Não recebido" — o pacote de volta não chegou, o vídeo da
# ida não prova nada; "Bloqueado" (nome antigo "Mudou de ideia") — o aparelho
# voltou com a senha do cliente, a contestação é "item usado", não expedição
# (caso 294554: a operadora digitava "nao ha, senha" pra passar na trava).
MOTIVOS_SEM_LINK_ENVIO = frozenset({MOTIVO_NAO_RECEBIDO, "bloqueado", "mudou de ideia"})
REASON_NOME: dict[str, str] = {
    "SRF2": "produto chegou danificado",
    "SRF3": "devolução incompleta",
    "SRF4": "produto diferente do enviado",
    "SRF5": "produto não estava no pacote",
    "SRF6": "outro problema com o produto",
    "SRF7": "pacote da devolução não chegou",
    _TT + "1": "produto devolvido não é o enviado",
    _TT + "2": "não elegível (usado/quebrado)",
    _TT + "3": "faltam produtos ou partes",
    _TT + "4": "não recebi o pacote",
    _TT + "5": "produto danificado ou usado",
}
# Motivos da tela em que a foto é obrigatória (ML exige em SRF2; TikTok e
# Shopee pedem evidência em tudo que é "recebi com problema").
MOTIVOS_EXIGEM_FOTO = frozenset({"danificado (outros)"})

# O que as APIs aceitam como evidência (e o teto por arquivo — ML 5 MB, TikTok
# e Shopee 10 MB; 5 MB serve pra todos).
ML_FOTO_TIPOS = frozenset({"image/jpeg", "image/png", "application/pdf"})
FOTO_TIPOS_IMAGEM = frozenset({"image/jpeg", "image/png"})
ML_FOTO_MAX_BYTES = 5 * 1024 * 1024
# Shopee: a doc fala em 10 MB, mas o nginx do `convert_image` responde 413
# (HTML → "Expecting value") já com 1,7 MB; 575 KB passou (medido 07/09).
SHOPEE_FOTO_MAX_BYTES = 900_000
TIKTOK_MAX_FOTOS = 6
SHOPEE_MAX_FOTOS_MODULO = 3
# Quanto tempo uma abertura fica pendente esperando a plataforma liberar /
# o operador anexar foto antes de virar `falhou`.
PRAZO_PENDENTE = timedelta(days=45)
# Namespace pro idempotency_key do reject da TikTok (mesmo chamado+return →
# mesma chave → a TikTok não duplica a decisão num retry).
_NS_TIKTOK = UUID("6f2a9c1e-5b3d-4c8e-9a1f-2d7e8b4c3a10")
# Namespace do id do cartão do vídeo (pedido + link → mesmo id em todo disparo).
_NS_CARTAO_VIDEO = UUID("b7c1d5a2-3e4f-4a6b-8c9d-0e1f2a3b4c5d")
LINK_SAFET_AMAZON = "https://sellercentral.amazon.com.br/safet-claims"

# Em teste o disparo roda inline na mesma sessão (sem Redis).
ENFILEIRAR = True
# Disparo reagendado quando já existe um pro mesmo chamado (foto chegando logo
# depois do create): espera as fotos terminarem de subir.
DISPARO_ADIADO = timedelta(seconds=45)
# 18/09 (293839, TikTok Mini, Golpe): a tela salva a devolução e SÓ DEPOIS sobe as
# fotos, uma por uma (13:30:51 → 13:30:55–13:31:01). O disparo saía no mesmo segundo
# do create, com 0 foto, e a TikTok só aceita imagem uma vez na recusa. O PRIMEIRO
# disparo agora espera esta janela, pra as fotos do mesmo cadastro irem junto.
JANELA_FOTOS = timedelta(seconds=60)


class _PendenteError(Exception):
    """Ainda não dá pra abrir — fica `pendente` com o código; o cron repete."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class _RoboError(Exception):
    """A API da plataforma não tem mais o que fazer neste caso — a abertura vira
    tarefa do ROBÔ do Seller Center (canal robo, `pendente`): `texto` é o que o
    robô escreve lá, `nota` o que fica no histórico."""

    def __init__(self, texto: str, nota: str):
        self.texto = texto
        self.nota = nota
        super().__init__(nota)


# ---------------------------------------------------------------- plataforma


def plataforma_de(valor: str | None) -> str | None:
    """Normaliza `chamado.plataforma` / `store_info.platform` → ml | tiktok |
    shopee | amazon | (outro, minúsculo) | None."""
    v = (valor or "").strip().lower()
    if not v:
        return None
    if v in logistica_meli._ML_PLATAFORMAS:
        return PLAT_ML
    if v in logistica_rules._TIKTOK_PLATAFORMAS:
        return PLAT_TIKTOK
    if v in logistica_rules._SHOPEE_PLATAFORMAS:
        return PLAT_SHOPEE
    if v in logistica_rules._AMAZON_PLATAFORMAS:
        return PLAT_AMAZON
    return v


def _motivo(dev: Devolution) -> str:
    return (dev.motivo_devolucao or "").strip().lower()


def reason_para(dev: Devolution) -> str | None:
    """Motivo do ML pro motivo da tela (None = não abre chamado)."""
    return MOTIVO_ML.get(_motivo(dev))


def _reason_ml(dev: Devolution, fotos: list) -> str | None:
    """`reason_para` com o anexo que vai junto: Golpe sem foto nenhuma (nem o cartão
    do vídeo) sai "pacote vazio" (SRF5) — o "produto diferente" (SRF4) o ML recusa
    sem anexo, e o chamado ficava "aguardando foto"."""
    reason = reason_para(dev)
    if reason == "SRF4" and _motivo(dev) == "golpe" and not fotos:
        return "SRF5"
    return reason


def reason_tiktok(dev: Devolution) -> str | None:
    return MOTIVO_TIKTOK.get(_motivo(dev))


def exige_foto(dev: Devolution) -> bool:
    return _motivo(dev) in MOTIVOS_EXIGEM_FOTO


def _sem_devolucao(dev: Devolution) -> bool:
    """Caso SEM devolução ("Não devolvido"): o produto ficou com o comprador — não
    existe foto do dano; a prova é o vídeo da embalagem (16/11/2026, Fraude
    automática respondendo dano/defeito)."""
    return (dev.condicao_produto or "").strip() == "Não devolvido"


def _so_reembolso(plat: str | None, dev: Devolution, rast: DevolucaoRastreio | None) -> bool:
    """Só reembolso da Shopee/TikTok (o tipo do caso na plataforma, o mesmo sinal do
    painel Fraude) lançado como "Não devolvido": nada voltou. Golpe COM pacote
    (voltou outra coisa na caixa) também é "Não devolvido", mas o tipo é devolução."""
    return (
        plat in (PLAT_TIKTOK, PLAT_SHOPEE)
        and _sem_devolucao(dev)
        and rast is not None
        and (rast.devolucao_tipo_auto or "").strip().upper() == "REFUND"
    )


def _base_sku(sku: str | None) -> str:
    """Primeiro SKU da linha (kit vem "dg048.ra+a003.ra"), sem sufixo regional."""
    s = (sku or "").strip().lower()
    if not s:
        return ""
    primeiro = s.replace(",", "+").split("+")[0].strip()
    return primeiro.split(".")[0]


def produto_mala_ou_eletro(sku: str | None) -> bool:
    """Mala (tag mala do sku_tags: b<dígito>, bp*, acessórios a006…) ou eletro
    (celulares dg*, airfryer/eletro u*). É o que exige o Link de envio."""
    from app.services.sku_tags import classify_sku_tag

    s = (sku or "").strip().lower()
    if not s:
        return False
    for parte in s.replace(",", "+").split("+"):
        parte = parte.strip()
        if not parte:
            continue
        if classify_sku_tag(parte) in ("mala", "eletro"):
            return True
        if _base_sku(parte).startswith(("dg", "u")):
            return True
    return False


def link_envio_obrigatorio(dev: Devolution) -> bool:
    """Trava do Eduardo (04/09): "mala e eletro é obrigatória, desde que esteja
    nos motivos que abrem chamado". Vinicius 21/09: "Não recebido" e "Bloqueado"
    ficam de fora (`MOTIVOS_SEM_LINK_ENVIO`) — o vídeo da expedição não prova
    nada nesses dois; a operadora digitava "nao ha, …" só pra passar na trava e
    o texto ia parar no QR do cartão da disputa (a tela espelha em
    linkEnvioRequired)."""
    return (
        chamados_svc.motivo_pede_chamado(dev)
        and _motivo(dev) not in MOTIVOS_SEM_LINK_ENVIO
        and (dev.tag in ("mala", "eletro") or produto_mala_ou_eletro(dev.sku))
    )


# ---------------------------------------------------------------- texto


_INTRO: dict[str, str] = {
    "SRF2": "Recebemos a devolução e o produto chegou danificado.",
    "SRF3": "Recebemos a devolução incompleta: faltam itens que foram enviados ao comprador.",
    "SRF4": "Recebemos a devolução e o produto devolvido é diferente do que enviamos.",
    "SRF5": "Recebemos o pacote da devolução sem o produto dentro.",
    "SRF6": "Recebemos a devolução com problema no produto.",
    "SRF7": "O pacote da devolução ainda não chegou até nós.",
}
# 17/11/2026 (308618, print do Vinicius: "começa a mensagem com recebemos a
# devolução"): no SÓ REEMBOLSO da Shopee/TikTok nada voltou, mas o rascunho do
# chamado — o que a tela mostra no minuto antes do disparo trocar pelo texto do só
# reembolso — saía com "Recebemos a devolução…". Só no rascunho (`garantir_chamado`):
# "Não devolvido" também é o golpe COM pacote (voltou outra coisa na caixa), e aí o
# "Recebemos a devolução e o produto devolvido é diferente" é o certo.
_SEM_DEVOLUCAO = "O comprador pediu reembolso sem devolver o produto"
_INTRO_SEM_DEVOLUCAO: dict[str, str] = {
    "SRF2": f"{_SEM_DEVOLUCAO}, alegando que ele chegou danificado.",
    "SRF3": f"{_SEM_DEVOLUCAO}, alegando que faltaram itens no pacote.",
    "SRF4": f"{_SEM_DEVOLUCAO}, alegando que recebeu outro produto ou a caixa vazia.",
    "SRF5": f"{_SEM_DEVOLUCAO}, alegando que o pacote chegou sem o produto.",
    "SRF6": f"{_SEM_DEVOLUCAO}, alegando problema no produto.",
    "SRF7": f"{_SEM_DEVOLUCAO}, alegando que não recebeu o pedido.",
}


def linhas_com_problema(
    dev: Devolution, linhas: list[Devolution] | None = None
) -> list[Devolution]:
    """Linhas do pedido que o chamado cita: as de motivo que abre chamado. Vinicius
    24/09 (296012, pedido com 2 produtos e o texto só com 1): a tela grava uma linha
    por produto e o texto saía só com a linha que abriu o chamado; "se apenas 1
    produto tá com problema, coloca apenas 1". A linha do disparo vem sempre e
    primeiro; as outras na ordem do SKU."""
    outras = [
        d
        for d in (linhas or [])
        if d is not dev
        and not (d.id is not None and d.id == dev.id)
        and chamados_svc.motivo_pede_chamado(d)
    ]
    outras.sort(key=lambda d: ((d.sku or "").strip().lower(), (d.produtos or "").strip().lower()))
    return [dev, *outras]


def _identificacao(dev: Devolution, linhas: list[Devolution] | None = None) -> str:
    """"Pedido X · SKU a · Produto." — com mais de um produto com problema no
    pedido, "Pedido X · Produtos: SKU a (Produto A); 2x SKU b (Produto B)." (mesmo
    SKU em várias linhas = uma linha por unidade → soma). "" sem nada."""
    itens: dict[tuple[str, str], list] = {}
    for d in linhas_com_problema(dev, linhas):
        sku = (d.sku or "").strip()
        nome = (d.produtos or "").strip()
        if not sku and not nome:
            continue
        item = itens.setdefault((sku.lower(), nome.lower()), [sku, nome, 0])
        item[2] += max(1, d.quantidade or 1)
    ident = []
    if (dev.pedido_marketplace or "").strip():
        ident.append(f"Pedido {dev.pedido_marketplace.strip()}")
    if len(itens) == 1:
        sku, nome, qtd = next(iter(itens.values()))
        if sku:
            ident.append(f"{qtd}x SKU {sku}" if qtd > 1 else f"SKU {sku}")
        elif qtd > 1:
            nome = f"{qtd}x {nome}"
        if nome:
            ident.append(nome)
    elif itens:
        partes = []
        for sku, nome, qtd in itens.values():
            p = f"SKU {sku} ({nome})" if sku and nome else (f"SKU {sku}" if sku else nome)
            partes.append(f"{qtd}x {p}" if qtd > 1 else p)
        ident.append("Produtos: " + "; ".join(partes))
    return " · ".join(ident) + "." if ident else ""


def _observacao(
    dev: Devolution, linhas: list[Devolution] | None = None, extra: str | None = None
) -> str:
    """O que o operador digitou (`extra`, réplica manual) + a observação de cada
    linha com problema do pedido, sem repetir."""
    textos: list[str] = []
    for t in (extra, *(d.observacao for d in linhas_com_problema(dev, linhas))):
        t = (t or "").strip()
        if t and t not in textos:
            textos.append(t)
    return " ".join(textos)


def texto_padrao(
    dev: Devolution,
    reason: str | None,
    *,
    fotos: int = 0,
    link_envio: str | None = None,
    cartao_video: bool = False,
    linhas: list[Devolution] | None = None,
    observacao_extra: str | None = None,
    link_abertura: str | None = None,
    so_reembolso: bool = False,
) -> str:
    """Mensagem que vai pra plataforma (o operador não digita nada — é
    automático). `reason` é o motivo do ML (SRF*) — nas outras plataformas o
    texto é o mesmo, só muda o código enviado. `cartao_video` = a imagem em
    anexo é o cartão com QR code + link do vídeo (não há foto da linha).
    `linhas` = as linhas do pedido (`_linhas_do_pedido`): o texto cita todos os
    produtos com problema, não só o de `dev`."""
    motivo = (dev.motivo_devolucao or "").strip()
    if motivo.lower() in ("bloqueado", "mudou de ideia"):
        intro = (
            "Recebemos a devolução, mas o produto voltou bloqueado por senha "
            "(trava/cadeado com senha definida pelo comprador), o que impede a revenda."
        )
    elif so_reembolso:
        intro = _INTRO_SEM_DEVOLUCAO.get(reason or "", f"{_SEM_DEVOLUCAO}.")
    else:
        intro = _INTRO.get(reason or "", f"Recebemos a devolução com problema ({motivo}).")
    linhas_txt = [intro]
    ident = _identificacao(dev, linhas)
    if ident:
        linhas_txt.append(ident)
    # 16/11/2026 (Vinicius): o vídeo da abertura do pacote vai junto. Antes da
    # observação: a TikTok corta o texto em 500 bytes a partir do fim.
    abertura = (link_abertura or "").strip()
    if abertura:
        linhas_txt.append(f"Vídeo da abertura do pacote: {abertura}")
    obs = _observacao(dev, linhas, observacao_extra)
    if obs:
        linhas_txt.append(f"Observação: {obs}")
    if fotos:
        linhas_txt.append(f"Seguem {fotos} foto(s) em anexo como evidência.")
    if cartao_video:
        linhas_txt.append(
            "Em anexo, imagem com o QR code e o link do vídeo da expedição "
            "(a evidência é o vídeo, gravado no momento do envio)."
        )
    envio = (link_envio or dev.link_envio or "").strip()
    if envio:
        linhas_txt.append(f"Comprovante da expedição (fotos/vídeo do envio): {envio}")
    linhas_txt.append("Solicitamos a análise do caso.")
    return "\n".join(linhas_txt)


# ---------------------------------------------------------------- consultas


async def _plataforma_da_conta(session: AsyncSession, conta: str | None) -> str | None:
    key = (conta or "").strip().lower()
    if not key:
        return None
    rows = (await session.execute(select(StoreInfo.platform, StoreInfo.account_name))).all()
    for plat, nome in rows:
        if (nome or "").strip().lower() == key and plat:
            return str(plat)
    return None


async def mensagem_abertura(session: AsyncSession, ch: Chamado) -> ChamadoMensagem | None:
    return (
        await session.execute(
            select(ChamadoMensagem)
            .where(ChamadoMensagem.chamado_id == ch.id, ChamadoMensagem.tipo == TIPO_ABERTURA)
            .order_by(ChamadoMensagem.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _linhas_do_pedido(session: AsyncSession, dev: Devolution) -> list[Devolution]:
    """Todas as linhas da devolução do MESMO pedido (kit = várias linhas, um
    chamado): as fotos e o link do vídeo valem pra qualquer uma."""
    if not (dev.pedido_bling or "").strip():
        return [dev]
    rows = (
        await session.execute(
            select(Devolution).where(
                Devolution.pedido_bling == dev.pedido_bling.strip(),
                Devolution.conta == dev.conta,
            )
        )
    ).scalars().all()
    return list(rows) or [dev]


async def anexos_de(session: AsyncSession, devolution_ids: list[UUID]) -> list[DevolucaoAnexo]:
    if not devolution_ids:
        return []
    return list(
        (
            await session.execute(
                select(DevolucaoAnexo)
                .where(DevolucaoAnexo.devolution_id.in_(devolution_ids))
                .order_by(DevolucaoAnexo.created_at)
            )
        ).scalars().all()
    )


async def _rastreio_devolucao(
    session: AsyncSession, dev: Devolution, fonte: str
) -> DevolucaoRastreio | None:
    """Linha do Acompanhamento de Devoluções do pedido (o sync de 30 min já
    guarda o id da devolução na plataforma em `devolucao_id_auto`)."""
    pb = (dev.pedido_bling or "").strip()
    if not pb:
        return None
    row = (
        await session.execute(
            select(DevolucaoRastreio).where(DevolucaoRastreio.pedido_bling == pb).limit(1)
        )
    ).scalar_one_or_none()
    if row is None or (row.fonte_auto or "").strip().lower() != fonte:
        return None
    return row


async def _email_operador(session: AsyncSession) -> str:
    """E-mail que a Shopee exige no dispute: variável DEVOLUCAO_DISPUTE_EMAIL,
    senão o primeiro admin do DaVinci, senão qualquer usuário."""
    env = (os.environ.get("DEVOLUCAO_DISPUTE_EMAIL") or "").strip()
    if env:
        return env
    for cond in (User.role == UserRole.ADMIN, None):
        # Quem entra só pelo nome não tem e-mail (M-950): procura o próximo.
        q = select(User.email).where(User.email.is_not(None)).order_by(User.created_at).limit(1)
        if cond is not None:
            q = q.where(cond)
        email = (await session.execute(q)).scalar_one_or_none()
        if email:
            return str(email)
    return ""


def _seller_actions(claim: dict) -> set[str]:
    """Ações liberadas pro VENDEDOR no claim (doc de devoluções: player
    `type=seller`; nos claims de mediação vem como `role=respondent`)."""
    out: set[str] = set()
    for p in claim.get("players") or []:
        if not isinstance(p, dict):
            continue
        tipo = (p.get("type") or "").lower()
        papel = (p.get("role") or "").lower()
        if tipo == "seller" or papel == "respondent":
            out |= {
                a.get("action")
                for a in (p.get("available_actions") or [])
                if isinstance(a, dict) and a.get("action")
            }
    return out


def _return_id_de(rets: object) -> str | None:
    """id do return (vivo mais recente; senão o mais recente) do payload v2."""
    lista = logistica_meli._returns_as_list(rets)
    if not lista:
        return None
    vivos = [
        r for r in lista
        if str(r.get("status") or "").strip().lower() not in logistica_meli._RETURN_DEAD
    ]
    escolhido = (vivos or lista)[-1]
    rid = escolhido.get("id") or escolhido.get("return_id")
    return str(rid) if rid else None


# ---------------------------------------------------------------- clientes


async def _contas_candidatas(
    session: AsyncSession, ch: Chamado | None, dev: Devolution
) -> list[str]:
    """A `conta` da devolução vem da busca do pedido = NOME DA LOJA no Bling
    ("Shopee Marquezini", "Loja 206081922"), que nem sempre é o nome da
    integração ("mega", "injox"). Tenta, nesta ordem: conta do chamado, conta
    da linha e a conta do store_info do pedido (espelho bling_orders)."""
    out: list[str] = []
    for c in ((ch.conta if ch else None), dev.conta):
        c = (c or "").strip()
        if c and c not in out:
            out.append(c)
    info = await chamados_svc.lookup_pedido(
        session, dev.pedido_bling or (ch.pedido_bling if ch else None) or ""
    )
    c = ((info or {}).get("conta") or "").strip()
    if c and c not in out:
        out.append(c)
    return out


async def _ml_client_para(
    session: AsyncSession, ch: Chamado | None, dev: Devolution
) -> MercadoLivreClient:
    for conta in await _contas_candidatas(session, ch, dev):
        try:
            return await chamados_svc._ml_client_para(session, conta)
        except chamados_svc.ChamadoError:
            continue
    raise chamados_svc.ChamadoError("chamado_sem_integracao_ml")


async def _tiktok_client_para(
    session: AsyncSession, ch: Chamado | None, dev: Devolution
) -> TikTokClient:
    for conta in await _contas_candidatas(session, ch, dev):
        integ = await logistica_tiktok._tiktok_integration_for_conta(session, conta)
        if integ is not None:
            return logistica_tiktok._build_tiktok_client(session, integ)
    raise chamados_svc.ChamadoError("chamado_sem_integracao_tiktok")


async def _shopee_client_para(
    session: AsyncSession, ch: Chamado | None, dev: Devolution
) -> ShopeeClient:
    for conta in await _contas_candidatas(session, ch, dev):
        integ = await logistica_shopee._shopee_integration_for_conta(session, conta)
        if integ is not None:
            return logistica_shopee._build_shopee_client(session, integ)
    raise chamados_svc.ChamadoError("chamado_sem_integracao_shopee")


# ---------------------------------------------------------------- fotos


def _extensao_para(ctype: str) -> str:
    return {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}[ctype]


def _nome_com_extensao(filename: str, ctype: str) -> str:
    ext = _extensao_para(ctype)
    base = (filename or "").strip() or "evidencia"
    low = base.lower()
    if ctype == "image/jpeg" and low.endswith((".jpg", ".jpeg")):
        return base
    if low.endswith(ext):
        return base
    raiz = base.rsplit(".", 1)[0] if "." in base else base
    return f"{raiz}{ext}"


def preparar_foto(
    anexo: DevolucaoAnexo, *, max_bytes: int = ML_FOTO_MAX_BYTES
) -> tuple[str, bytes, str]:
    """(nome, bytes, content-type) prontos pra plataforma. Imagem acima de
    `max_bytes` (5 MB no ML; 900 KB na Shopee) é reduzida (PyMuPDF, já
    dependência) até caber; PDF grande não tem redução."""
    ctype = (anexo.content_type or "").lower()
    if ctype not in ML_FOTO_TIPOS:
        raise RuntimeError(f"tipo de anexo não aceito: {ctype}")
    dados = anexo.blob
    if len(dados) <= max_bytes:
        return _nome_com_extensao(anexo.filename, ctype), dados, ctype
    if ctype == "application/pdf":
        raise RuntimeError(f"PDF acima de {max_bytes // 1000} KB — a plataforma não aceita")
    import fitz  # PyMuPDF

    pix = fitz.Pixmap(dados)
    if pix.n - pix.alpha >= 4:  # CMYK → RGB
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if pix.alpha:
        pix = fitz.Pixmap(pix, 0)
    # 1º passo: só recomprimir (JPEG 85) sem encolher; depois encolhe pela metade.
    out = pix.tobytes("jpeg", jpg_quality=85)
    if len(out) <= max_bytes:
        return _nome_com_extensao(anexo.filename, "image/jpeg"), out, "image/jpeg"
    for _ in range(6):
        pix.shrink(1)
        out = pix.tobytes("jpeg", jpg_quality=85)
        if len(out) <= max_bytes:
            return _nome_com_extensao(anexo.filename, "image/jpeg"), out, "image/jpeg"
    raise RuntimeError(f"foto acima de {max_bytes // 1000} KB e não deu pra reduzir")


def _ref_foto(anexo: DevolucaoAnexo) -> dict:
    """Referência guardada em `ml_file_name` (string no ML/Shopee; JSON na TikTok)."""
    raw = (anexo.ml_file_name or "").strip()
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except ValueError:
            return {}
    return {"ref": raw} if raw else {}


def _e_cartao_video(a: DevolucaoAnexo | ChamadoAnexo) -> bool:
    """Vale pro anexo da devolução e pra cópia dele no chamado (mesmo nome, sem autor)."""
    return a.created_by is None and a.filename == cartao_video.CARTAO_VIDEO_NOME


def link_abertura_do_pedido(dev: Devolution, linhas: list[Devolution]) -> str:
    """Vídeo da abertura do pacote (o "Link abertura" de qualquer linha do pedido,
    só endereço http). Fora do "Não recebido": o pacote de volta não chegou, um
    vídeo de abertura contradiz o texto. PURA."""
    if _motivo(dev) == MOTIVO_NAO_RECEBIDO:
        return ""
    for d in [dev, *linhas]:
        v = (d.link_abertura or "").strip()
        if v.lower().startswith(("http://", "https://")):
            return v
    return ""


async def rastreio_do_pedido(session: AsyncSession, pedido: str | None) -> DevolucaoRastreio | None:
    """A linha do pedido em `devolucao_rastreio` (grão de pedido), ou None."""
    pb = (pedido or "").strip()
    if not pb:
        return None
    return await session.get(DevolucaoRastreio, pb)


async def _instrucao_pendente_pro_chamado(
    session: AsyncSession, ch: Chamado, rast: DevolucaoRastreio | None
) -> None:
    """"Instrução IA" escrita na janela antes de o chamado existir: entra nele
    como instrução (a IA de Chamado lê primeiro) assim que ele nasce. NÃO commita."""
    texto = ((rast.instrucao_ia_pendente if rast is not None else None) or "").strip()
    if not texto:
        return
    autor = await session.get(User, rast.instrucao_ia_por) if rast.instrucao_ia_por else None
    nome = nome_do_usuario(autor) if autor is not None else ""
    m = chamados_svc.nova_mensagem(
        ch,
        texto=texto,
        tipo="instrucao",
        direcao="sistema",
        autor_nome=f"Devoluções ({nome})" if nome else "Devoluções",
        autor_id=rast.instrucao_ia_por,
        status="registrada",
    )
    session.add(m)
    rast.instrucao_ia_pendente = None
    rast.instrucao_ia_por = None
    rast.instrucao_ia_em = None


async def _link_video(session: AsyncSession, dev: Devolution, linhas: list[Devolution]) -> str:
    """Link do vídeo da expedição: o "Link envio" de qualquer linha do kit ou,
    sem ele, a coluna Vídeo do Acompanhamento (pedido)."""
    envio = next(((d.link_envio or "").strip() for d in linhas if (d.link_envio or "").strip()), "")
    if envio:
        return envio
    pb = (dev.pedido_bling or "").strip()
    if not pb:
        return ""
    row = (
        await session.execute(
            select(DevolucaoRastreio.video_link)
            .where(DevolucaoRastreio.pedido_bling == pb)
            .limit(1)
        )
    ).scalar_one_or_none()
    return (row or "").strip()


async def _cartao_do_video(
    session: AsyncSession, dev: Devolution, anexos: list[DevolucaoAnexo], link: str
) -> DevolucaoAnexo:
    """Anexo com o cartão do vídeo (PNG: QR code + link) pra esse link. Reusa o
    que já existe (mesmo id = mesmo pedido + link, então sobe uma vez só —
    `ml_file_name`); cartão de um link antigo é apagado. NÃO commita."""
    chave = (dev.pedido_bling or "").strip() or str(dev.id)
    aid = uuid5(_NS_CARTAO_VIDEO, f"{chave}:{link}")
    atual = next((a for a in anexos if a.id == aid), None)
    for a in anexos:
        if a.id != aid and _e_cartao_video(a):
            await session.delete(a)
    if atual is not None:
        return atual
    # A etiqueta que foi colada no pacote (guardada pelo fluxo da NF), quando há.
    etiqueta = None
    pb = (dev.pedido_bling or "").strip()
    if pb:
        etiqueta = (
            await session.execute(
                select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.pedido_bling == pb)
            )
        ).scalar_one_or_none()
    png = cartao_video.gerar_cartao_video(
        link, pedido=dev.pedido_marketplace, produto=dev.produtos, sku=dev.sku,
        etiqueta_pdf=etiqueta or None,
    )
    atual = DevolucaoAnexo(
        id=aid,
        devolution_id=dev.id,
        filename=cartao_video.CARTAO_VIDEO_NOME,
        content_type="image/png",
        size_bytes=len(png),
        blob=png,
        created_by=None,
    )
    session.add(atual)
    await session.flush()
    return atual


# ---------------------------------------------------------------- fluxo


async def garantir_chamado(session: AsyncSession, dev: Devolution) -> Chamado | None:
    """Garante o chamado na aba pra uma devolução cujo motivo pede chamado e,
    se a plataforma tem API, a mensagem de abertura PENDENTE (canal `api`).
    Plataforma sem API (Amazon…) ganha uma mensagem `registrada` com o aviso
    de abrir na mão. Devolve o chamado que precisa de disparo
    (`agendar_disparo`), ou None quando não há o que disparar. NÃO commita."""
    if not chamados_svc.motivo_pede_chamado(dev):
        return None
    rast = await rastreio_do_pedido(session, dev.pedido_bling)
    if rast is not None and rast.abrir_chamado is False:
        return None  # 16/11/2026: "Abrir chamado: Não" na janela da devolução
    ch = await chamados_svc.abrir_chamado_devolucao(session, dev)
    if ch is not None:
        await _instrucao_pendente_pro_chamado(session, ch, rast)
    if ch is None:
        ch = await chamados_svc.chamado_da_devolucao(session, dev)
    # 19/09: Encerrado (a plataforma já decidiu / o motivo foi retirado) conta como
    # fechado aqui — não reenfileira a contestação de um caso que já acabou.
    if ch is None or ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS:
        return None
    if not (ch.plataforma or "").strip():
        ch.plataforma = await _plataforma_da_conta(session, dev.conta or ch.conta)
    plat = plataforma_de(ch.plataforma)
    msg = await mensagem_abertura(session, ch)
    if plat not in COM_API:
        if msg is None:
            nome = (ch.plataforma or "a plataforma").strip()
            if plat == PLAT_AMAZON:
                texto = (
                    "A Amazon não tem API pra contestar devolução: abrir a reivindicação "
                    f"SAFE-T no Seller Central ({LINK_SAFET_AMAZON}) com as fotos da linha. "
                    "Não emitir reembolso antes — reembolso pelo vendedor perde o direito à SAFE-T."
                )
            else:
                texto = f"{nome} não tem API pra contestar devolução: abrir na mão na plataforma."
            msg = chamados_svc.nova_mensagem(
                ch,
                texto=texto,
                tipo=TIPO_ABERTURA,
                autor_nome=chamados_svc.AUTOR_SISTEMA,
                status="registrada",
            )
            msg.erro = "plataforma_sem_api"
            session.add(msg)
            await session.flush()
        return None
    if msg is not None and msg.status == "enviada":
        return None
    if ch.canal == "manual":
        ch.canal = "api"
    if msg is None:
        msg = chamados_svc.nova_mensagem(
            ch,
            texto=texto_padrao(
                dev, reason_para(dev), linhas=await _linhas_do_pedido(session, dev),
                so_reembolso=_so_reembolso(plat, dev, rast),
            ),
            tipo=TIPO_ABERTURA,
            autor_nome=chamados_svc.AUTOR_SISTEMA,
            status="pendente",
        )
        msg.canal = "api"
        session.add(msg)
        await session.flush()
    elif msg.status in ("falhou", "registrada", conferencia.STATUS_SEGURADA):
        # Segurada pela conferência e a pessoa mexeu no lançamento: volta pra
        # fila e a IA confere de novo o que mudou.
        msg.status = "pendente"
        msg.erro = None
        msg.canal = "api"
    return ch


_NOME_PLATAFORMA = {
    PLAT_ML: "Mercado Livre",
    PLAT_TIKTOK: "TikTok Shop",
    PLAT_SHOPEE: "Shopee",
    PLAT_AMAZON: "Amazon",
}


async def encerrar_chamado_por_motivo(
    session: AsyncSession,
    dev: Devolution,
    *,
    motivo_anterior: str | None,
    autor_nome: str | None = None,
) -> str | None:
    """Espelho do `garantir_chamado` — Eduardo 15/09: "encerrar chamado quando
    o motivo for limpo ou for para um motivo que não abre chamado, pois hoje o
    sistema verifica o motivo para abrir". Caso real 293843: lançado Extraviado
    + Não recebido, o pacote chegou depois; a operadora troca a condição pra
    Novo e limpa o motivo, e a contestação aberta não faz mais sentido.

    Kit (várias linhas, 1 chamado): só encerra quando NENHUMA linha do pedido
    ainda tem motivo que pede chamado; enquanto isso só anota no histórico que
    o item chegou e o chamado segue pelos outros. Ao encerrar — 19/09
    (Vinicius): NÃO fecha; põe o chamado no estado Encerrado (status oficial
    `encerrado` + evento) e a pessoa conclui pela aba — se a contestação já
    tinha sido ENVIADA na plataforma, aviso pra desistir dela no painel
    (nenhuma das APIs tem "cancelar disputa"); se ainda estava pendente na
    fila, sai da fila (`registrada`). Não mexe no Valor do chamado. Devolve
    "encerrado", "kit_parcial" ou None (nada a fazer). NÃO commita."""
    if chamados_svc.motivo_pede_chamado(dev):
        return None
    ch = await chamados_svc.chamado_da_devolucao(session, dev)
    if ch is None or ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS:
        return None
    de = (motivo_anterior or "").strip() or "—"
    para = (dev.motivo_devolucao or "").strip() or "—"
    outras = [
        o
        for o in await _linhas_do_pedido(session, dev)
        if o.id != dev.id and chamados_svc.motivo_pede_chamado(o)
    ]
    if outras:
        item = " ".join(
            x for x in ((dev.sku or "").strip(), (dev.produtos or "").strip()) if x
        ) or "item"
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                f"Item {item}: motivo mudou de \"{de}\" para \"{para}\". O chamado "
                f"continua pelos outros {len(outras)} item(ns) do kit que ainda pedem "
                "chamado.",
            )
        )
        logger.info(
            "chamado_devolucao_kit_parcial",
            chamado_id=str(ch.id),
            devolution_id=str(dev.id),
            pedido_bling=dev.pedido_bling,
            restam=len(outras),
        )
        return "kit_parcial"
    quem = autor_nome or chamados_svc.AUTOR_SISTEMA
    await _encerrar_chamado(
        session,
        ch,
        # 07/10 (Vinicius, 296512): o histórico diz em uma linha que foi GENTE que
        # encerrou — "Encerrado: thatcher tirou o motivo "Bloqueado" na aba Devoluções".
        evento=(
            f"{chamados_svc.ENCERRADO_PREFIXO}"
            f"{chamados_svc.quem_mexeu_no_motivo(quem, de, para)} — "
            + (
                "o chamado ficou sem razão de existir"
                if para == "—"
                else "o motivo novo não abre chamado"
            )
            + ". Falta concluir pela aba Chamados."
        ),
    )
    logger.info(
        "chamado_devolucao_encerrado_por_motivo",
        chamado_id=str(ch.id),
        devolution_id=str(dev.id),
        pedido_bling=dev.pedido_bling,
        de=de,
        para=para,
    )
    return "encerrado"


def _nome_plataforma(ch: Chamado) -> str:
    return _NOME_PLATAFORMA.get(
        plataforma_de(ch.plataforma) or "", (ch.plataforma or "a plataforma").strip()
    )


async def _encerrar_chamado(session: AsyncSession, ch: Chamado, *, evento: str) -> None:
    """Põe o chamado no estado Encerrado (status oficial `encerrado`, a pessoa
    conclui pela aba) com o `evento` no histórico e trata a abertura: já ENVIADA
    (pela API ou pelo robô na tela) → aviso pra desistir dela no painel, porque
    nenhuma API cancela; `pendente` na fila (API ou robô) → sai da fila
    (`registrada`); `enviando` (o robô está com a tarefa em mãos) → aviso de que
    ela pode ser aberta mesmo assim. Não mexe no Valor. NÃO commita."""
    chamados_svc.set_status_plataforma(ch, chamados_svc.STATUS_ENCERRADO)
    ch.auto_ligada = False  # réplica automática não faz sentido sem razão de existir
    session.add(chamados_svc.registrar_sistema(ch, evento))
    abertura = await mensagem_abertura(session, ch)
    nome = _nome_plataforma(ch)
    if abertura is not None and abertura.status == "enviada":
        abertura.erro = ERRO_RETIRAR_CONTESTACAO  # a tela Devoluções mostra o aviso
        quando = f", {_fmt_brt(abertura.enviada_at)}" if abertura.enviada_at else ""
        if abertura.canal == "robo":
            onde = (
                f"a solicitação já tinha sido aberta pelo robô na tela da plataforma ({nome}"
                f"{quando}{', protocolo ' + ch.chamado if (ch.chamado or '').strip() else ''})"
            )
        else:
            onde = f"a contestação já tinha sido enviada na plataforma ({nome}{quando})"
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                f"Atenção: {onde}. Se ela ainda estiver aberta lá, desista dela no painel "
                "da plataforma — o DaVinci não tem como cancelar pela API.",
            )
        )
    elif abertura is not None and abertura.status in ("pendente", conferencia.STATUS_SEGURADA):
        abertura.status = "registrada"
        abertura.erro = ERRO_CONTESTACAO_CANCELADA
        fila = "na fila do robô" if abertura.canal == "robo" else "na fila"
        session.add(
            chamados_svc.registrar_sistema(
                ch, f"A contestação ainda não tinha saído (estava pendente {fila}) — cancelada."
            )
        )
    elif abertura is not None and abertura.status == "enviando":
        # O robô está com a tarefa: o resultado dele ainda cai aqui, mas a marca
        # impede que uma falha (ou lease vencido) devolva a tarefa antiga pra fila
        # (`agent_resultado` / `agent_lease` olham o chamado Encerrado).
        abertura.erro = ERRO_CONTESTACAO_CANCELADA
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                "Atenção: o robô está com a tarefa de abertura em mãos neste momento — se ele "
                f"abrir na tela da plataforma ({nome}), desista dela lá; o DaVinci não tem "
                "como cancelar pela API. Se a tarefa falhar, ela não volta pra fila.",
            )
        )


async def trocar_motivo_chamado(
    session: AsyncSession,
    dev: Devolution,
    *,
    motivo_anterior: str | None,
    autor_nome: str | None = None,
) -> str | None:
    """Vinicius 21/09 (caso 260901SXJCU6EG): a operadora lançou "Não recebido",
    o chamado abriu, o pacote chegou dias depois danificado e ela troca o motivo
    pra "Danificado (Outros)". Até aqui NADA acontecia (o dedupe achava o chamado
    e a abertura enviada fazia `garantir_chamado` sair calado) e ele excluía o
    lançamento e refazia — o que também não abria chamado novo.

    Só na TRANSIÇÃO entre dois motivos que abrem chamado (o caller confere).
    O que fazer depende de onde a contestação antiga estava:
      - com o ROBÔ (canal `robo`: Shopee "não recebido" em trânsito abre uma
        solicitação no Seller Center, formulário do ML sem claim) — a devolução
        ainda não tem contestação pela API: encerra o chamado antigo (evento
        "usuário trocou o motivo…", como o Vinicius pediu) e abre OUTRO, que sai
        pela API com o motivo novo. → "substituido"
      - já ENVIADA pela API — nenhuma das três plataformas aceita uma segunda
        contestação nem tem "cancelar": fica o MESMO chamado, com o evento no
        histórico (relato novo incluso) e a pessoa responde no painel da
        plataforma — o robô não fala em canal `api`. → "ja_enviada"
      - ainda NÃO saiu (sem abertura / pendente / falhou / registrada): mesmo
        chamado; o próximo disparo já relê o motivo da linha (código e texto
        novos), então só o evento e a observação. → "atualizado" (plataforma sem
        API, ex. Amazon: "atualizado_sem_api" — abrir na mão com o motivo novo)
    Devolve None quando não há chamado vivo (o `garantir_chamado` de sempre
    cuida). NÃO commita."""
    if not chamados_svc.motivo_pede_chamado(dev):
        return None
    ch = await chamados_svc.chamado_da_devolucao(session, dev)
    if ch is None or ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS:
        return None
    de = (motivo_anterior or "").strip() or "—"
    para = (dev.motivo_devolucao or "").strip()
    quem = autor_nome or chamados_svc.AUTOR_SISTEMA
    abertura = await mensagem_abertura(session, ch)
    nome = _nome_plataforma(ch)
    plat = plataforma_de(ch.plataforma)
    base = {
        "chamado_id": str(ch.id),
        "devolution_id": str(dev.id),
        "pedido_bling": dev.pedido_bling,
        "de": de,
        "para": para,
    }

    if abertura is not None and abertura.canal == "robo":
        await _encerrar_chamado(
            session,
            ch,
            evento=(
                f"{chamados_svc.ENCERRADO_PREFIXO}"
                f"{chamados_svc.quem_mexeu_no_motivo(quem, de, para)} — "
                "outro chamado foi aberto com o motivo novo"
            ),
        )
        novo = await chamados_svc.abrir_chamado_devolucao(
            session, dev, substituindo=ch, motivo_anterior=de
        )
        logger.info(
            "chamado_devolucao_motivo_substituido",
            novo_id=str(novo.id) if novo else None,
            **base,
        )
        return "substituido"

    chamados_svc.atualizar_observacao_motivo(ch, de, para)
    if abertura is not None and abertura.status == "enviada":
        # Já está na plataforma pela API: nenhuma das três aceita uma segunda
        # contestação. O robô não responde em canal `api` sem bloqueio
        # (`agent_analise` → canal_sem_robo), então aqui é gente: o relato novo
        # fica no histórico e a operadora responde no painel (no ML, a réplica
        # da aba Chamados manda na mediação pela API).
        quando = f", {_fmt_brt(abertura.enviada_at)}" if abertura.enviada_at else ""
        onde = (
            "na mediação do Mercado Livre (réplica pela aba Chamados ou no painel do ML)"
            if plat == PLAT_ML
            else f"no caso aberto no Seller Center ({nome})"
        )
        relato = texto_padrao(dev, reason_para(dev), linhas=await _linhas_do_pedido(session, dev))
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                f"{quem} trocou o motivo da devolução de \"{de}\" para \"{para}\". A "
                f"contestação de \"{de}\" já foi enviada ({nome}{quando}) e a plataforma não "
                f"aceita uma segunda pela API — responder {onde} com o relato novo e as fotos "
                f"da linha. Relato: {relato}",
            )
        )
        logger.info("chamado_devolucao_motivo_ja_enviada", **base)
        return "ja_enviada"

    if plat in COM_API:
        detalhe = "a contestação ainda não tinha saído; ela sai com o motivo novo"
        desfecho = "atualizado"
    else:
        detalhe = f"{nome} não tem API — abrir na mão já com o motivo novo"
        desfecho = "atualizado_sem_api"
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            f"{quem} trocou o motivo da devolução de \"{de}\" para \"{para}\" — {detalhe}",
        )
    )
    logger.info("chamado_devolucao_motivo_atualizado", desfecho=desfecho, **base)
    return desfecho


def _fmt_brt(v: object, fmt: str = "%d/%m %H:%M") -> str:
    """dd/mm HH:MM em São Paulo a partir de epoch (int/str) ou ISO 8601; "" se
    não der pra ler. `fmt` troca o formato (ex. com ano)."""
    dt: datetime | None = None
    if isinstance(v, datetime):
        dt = v
    elif isinstance(v, int | float) or (isinstance(v, str) and v.strip().isdigit()):
        dt = _epoch(v)
    elif isinstance(v, str) and v.strip():
        try:
            dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            dt = None
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(chamados_svc.SAO_PAULO).strftime(fmt)


_ML_BENEFICIADO = {"complainant": "COMPRADOR", "respondent": "VENDEDOR"}


class _MlEncerradaError(chamados_svc.ChamadoError):
    """Reclamação do ML já encerrada — carrega o claim pra decidir o formulário."""

    def __init__(self, code: str, claim: dict):
        super().__init__(code)
        self.claim = claim


# Depois disso sem reclamação aberta pelo comprador, a devolução do ML vai pro
# formulário de ajuda (robô) em vez de esperar pra sempre (Eduardo 16/09: "nosso
# agente tem que enviar o chamado correto" — 287876/287144/291752 parados desde 09/09).
ML_FORMULARIO_APOS = timedelta(hours=24)


def _ml_decidido_contra_nos(claim: dict) -> bool:
    beneficiados = {str(b).lower() for b in ((claim.get("resolution") or {}).get("benefited") or [])}
    return not beneficiados or "complainant" in beneficiados


async def _pagamento_ml(session: AsyncSession, ch: Chamado) -> dict:
    """Fatos do pagamento da venda (chamados_pagamento_ml). Best-effort: erro → {}."""
    from app.services import chamados_pagamento_ml  # lazy: evita ciclo de import

    try:
        return await chamados_pagamento_ml.pagamento_da_venda(session, ch.pedido_bling or "", {})
    except Exception as e:  # noqa: BLE001
        logger.info("chamado_devolucao_pagamento_ml_falhou", chamado_id=str(ch.id), err=str(e)[:160])
        return {}


def _encaminhar_formulario_ml(
    session: AsyncSession, ch: Chamado, msg: ChamadoMensagem, contexto: str
) -> ChamadoMensagem:
    """A API do ML não aceita a contestação (reclamação encerrada ou inexistente):
    a abertura vira tarefa do robô do FORMULÁRIO de ajuda (canal robo, `pendente`,
    sem nº — o /agent/lease entrega como `abrir` e o robô devolve o protocolo).
    Mesmo caminho da Logística (07/09: "se não der pela venda, pelo formulário")."""
    claim = (ch.chamado or "").strip()
    msg.texto = f"{(msg.texto or '').rstrip()}\n{contexto}"
    msg.canal = "robo"
    msg.status = "pendente"
    msg.erro = None
    ch.canal = "robo"
    if claim and not claim.isdigit():
        # texto do operador no campo chamado ("08/09 aberto manual…"): o robô também
        # trata (Eduardo 16/09) — a anotação vai pra observação, não se perde
        ch.observacao = f"{(ch.observacao or '').rstrip()}\n{claim}".strip()
    ch.chamado = None  # o protocolo novo do formulário entra aqui
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            "A API do Mercado Livre não aceita esta contestação"
            + (f" (reclamação {claim} encerrada)" if claim.isdigit() else (" (reclamação encerrada)" if claim else " (sem reclamação aberta pelo comprador)"))
            + " — enviado pro robô do formulário de ajuda do ML; o protocolo aparece aqui quando ele abrir.",
        )
    )
    return msg


def _texto_ml_encerrada(claim: dict) -> str:
    res = claim.get("resolution") or {}
    quem = ", ".join(
        _ML_BENEFICIADO.get(str(b).lower(), str(b)) for b in (res.get("benefited") or [])
    )
    quando = _fmt_brt(res.get("date_created") or claim.get("last_updated"))
    partes = [f"Reclamação {claim.get('id')} já ENCERRADA no Mercado Livre"]
    if quando:
        partes[0] += f" em {quando}"
    if quem:
        partes.append(f"decisão a favor do {quem}")
    if res.get("closed_by"):
        partes.append(f"fechada por {res['closed_by']}")
    if res.get("applied_coverage"):
        partes.append("cobertura do ML aplicada")
    return " — ".join(partes) + ". Nada mais a abrir pela API."


async def _resolver_claim_ml(
    session: AsyncSession, client: MercadoLivreClient, ch: Chamado, dev: Devolution
) -> tuple[str, str]:
    """(claim_id, return_id) do caso em que o ML já liberou a revisão da
    devolução pro vendedor. Guarda o claim achado em `ch.chamado` mesmo quando
    a revisão ainda não está liberada (poupa chamadas na retentativa)."""
    guardado = (ch.chamado or "").strip()
    # `chamado` pode carregar texto digitado pelo operador ("08/09 aberto manual
    # chamado dentro da venda", 283344) — só um id numérico serve como claim; o
    # texto do operador é preservado.
    pode_gravar = not guardado or guardado.isdigit()
    if guardado.isdigit():
        claim_ids = [guardado]
    else:
        pedido = (dev.pedido_marketplace or ch.pedido_marketplace or "").strip()
        if not pedido:
            raise _PendenteError("devolucao_sem_pedido_marketplace")
        orders = await logistica_meli._orders_do_pedido(client, pedido)
        claim_ids = []
        for o in orders:
            for cid in logistica_meli._mediation_ids(o):
                if str(cid) not in claim_ids:
                    claim_ids.append(str(cid))
        if not claim_ids:
            raise _PendenteError("devolucao_sem_claim")

    com_return: tuple[str, str] | None = None
    fechado: dict | None = None
    for cid in claim_ids:
        claim = await client.get_claim(cid) or {}
        try:
            rets = await client.get_claim_returns(cid)
        except Exception as e:  # noqa: BLE001 — claim sem devolução → 404
            logger.info("chamado_devolucao_sem_return", claim_id=cid, err=str(e)[:120])
            continue
        rid = _return_id_de(rets)
        if not rid:
            continue
        if ACAO_REVISAO in _seller_actions(claim):
            return cid, rid
        if (claim.get("status") or "").lower() == "closed":
            fechado = dict(claim, id=claim.get("id") or cid)
        elif com_return is None:
            com_return = (cid, rid)
    if com_return is not None:
        if pode_gravar:
            ch.chamado = com_return[0]
        raise _PendenteError("return_review_indisponivel")
    if fechado is not None:
        # Medido 08/09 (283344): reclamação fechada pelo mediador semanas antes
        # (devolução lançada tarde no DaVinci) — ficar "sem devolução aberta,
        # tenta a cada hora" era mentira. Falha de vez, com o desfecho no histórico.
        if pode_gravar:
            ch.chamado = str(fechado.get("id"))
        session.add(chamados_svc.registrar_sistema(ch, _texto_ml_encerrada(fechado)))
        raise _MlEncerradaError("ml_claim_encerrada", fechado)
    raise _PendenteError("devolucao_sem_return")


async def _disparar_ml(
    session: AsyncSession, ch: Chamado, dev: Devolution, fotos: list[DevolucaoAnexo], texto: str
) -> tuple[str, str]:
    reason = _reason_ml(dev, fotos)
    if reason is None:
        raise _PendenteError("devolucao_motivo_sem_chamado")
    if reason in REASONS_DO_PACOTE:
        fotos = []  # motivo do pacote (SRF7): sem anexo
    if reason in REASONS_EXIGEM_FOTO and not fotos:
        raise _PendenteError("devolucao_sem_foto")
    client = await _ml_client_para(session, ch, dev)
    claim_id, return_id = await _resolver_claim_ml(session, client, ch, dev)
    nomes: list[str] = []
    for a in fotos:
        if not a.ml_file_name:
            nome, dados, ctype = preparar_foto(a)
            a.ml_file_name = await client.upload_return_attachment(claim_id, nome, dados, ctype)
            await session.flush()
        nomes.append(a.ml_file_name)
    await client.return_review_fail(return_id, reason, texto, attachments=nomes or None)
    return claim_id, REASON_NOME.get(reason, reason)


async def _casos_tiktok(client: TikTokClient, dev: Devolution) -> list[dict]:
    """TODOS os casos do pedido na TikTok (returns/search por order_id), com status
    FRESCO — devolução com pacote e só reembolso."""
    oid = (dev.pedido_marketplace or "").strip()
    if not oid:
        raise _PendenteError("devolucao_sem_pedido_marketplace")
    return [c for c in await client.get_return_list(order_ids=[oid]) if isinstance(c, dict)]


def _caso_so_reembolso(casos: list[dict], preferido: str | None) -> dict | None:
    """O caso de SÓ REEMBOLSO que o lançamento deve responder (Vinicius 18/09: "o sistema
    verifica se o vigia tem alguma informação; se tiver, responde o caso do vigia").
    Pendente de resposta (prefere o id que o Acompanhamento conhece, senão o mais
    recente). Sem pendente: se o pedido tem devolução COM pacote, é ela que manda (None);
    senão devolve o só-reembolso já decidido, pra registrar o desfecho em vez de ficar
    "aguardando pacote" pra sempre."""
    so = [c for c in casos if tiktok_reembolso.e_so_reembolso(c)]
    if not so:
        return None
    pend = [c for c in so if tiktok_reembolso.e_pendente_de_resposta(c)]
    if pend:
        for c in pend:
            if preferido and str(c.get("return_id") or "") == preferido:
                return c
        return max(pend, key=lambda c: int(c.get("update_time") or 0))
    com_pacote = [
        c for c in casos if str(c.get("return_type") or "").upper() in ("", "RETURN_AND_REFUND")
    ]
    if com_pacote:
        return None
    return max(so, key=lambda c: int(c.get("update_time") or 0))


def _return_tiktok(casos: list[dict], dev: Devolution, preferido: str | None) -> dict | None:
    """Caso de devolução COM pacote do pedido. Prefere o id que o Acompanhamento já
    conhece; senão o vivo mais recente. Só RETURN_AND_REFUND tem pacote."""
    oid = (dev.pedido_marketplace or "").strip()
    casos = [
        c for c in casos
        if str(c.get("return_type") or "").upper() in ("", "RETURN_AND_REFUND")
    ]
    if not casos:
        return None
    if preferido:
        for c in casos:
            if str(c.get("return_id") or "") == preferido:
                return c
    melhor = logistica_tiktok._melhor_devolucao_por_pedido(casos)
    return melhor.get(oid) or casos[-1]


def _tiktok_reason_por_texto(reasons: list[dict], motivo: str) -> str | None:
    """Quando o name esperado não está na lista da TikTok, casa pelo texto
    (pt/en) e, em último caso, usa o ÚNICO motivo de pacote recebido que a
    TikTok oferece — medido ao vivo (04/09, pedido 290845): pra devolução BR a
    lista veio só com `reverse_reject_return_parcel_reason_2` ("O produto foi
    usado e devolvido em uma condição inadequada para revenda") + "acordo com
    o cliente"; recusar com esse é o que o Seller Center também oferece."""
    chaves = {
        "danificado (outros)": ("damaged", "danific", "inadequad", "usado", "used"),
        "bloqueado": ("damaged or used", "usado", "used", "inadequad"),
        "mudou de ideia": ("damaged or used", "usado", "used", "inadequad"),
        "golpe": ("not the product", "diferente", "missing", "falt"),
        "item faltando": ("missing", "falt", "incomplet"),
        "não recebido": ("haven't received", "not received", "não receb"),
    }.get(motivo, ())
    for chave in chaves:
        for r in reasons:
            txt = str(r.get("text") or r.get("reason_text") or "").lower()
            if chave in txt and r.get("name"):
                return str(r["name"])
    de_pacote = [
        str(r["name"]) for r in reasons
        if str(r.get("name") or "").startswith(_TT)
    ]
    if len(de_pacote) == 1 and motivo != "não recebido":
        return de_pacote[0]
    return None


# Estados FINAIS do caso na TikTok: não há mais o que abrir pela API.
_TT_ENCERRADOS: dict[str, str] = {
    "RETURN_OR_REFUND_REQUEST_COMPLETE": "devolução concluída com reembolso ao comprador",
    "RETURN_OR_REFUND_REQUEST_SUCCESS": "reembolso ao comprador aprovado",
    "RETURN_OR_REFUND_REQUEST_CANCEL": "devolução cancelada (valor ficou com o vendedor)",
    "REFUND_OR_RETURN_REQUEST_REJECT": "solicitação de devolução recusada",
}
_TT_ARB_ENCERRADA: dict[str, str] = {
    "SUPPORT_BUYER": "arbitragem da TikTok a favor do COMPRADOR",
    "SUPPORT_SELLER": "arbitragem da TikTok a favor do VENDEDOR",
    "CLOSED": "arbitragem encerrada",
}


async def _tiktok_recusa_registrada(client: TikTokClient, rid: str) -> dict | None:
    """Evento SELLER_REJECT_RECEIVE na linha do tempo do caso = recusa do pacote
    já feita (à mão, no Seller Center). Best-effort: erro na API → None."""
    try:
        records = await client.get_return_records(rid)
    except Exception as e:  # noqa: BLE001
        logger.info("chamado_devolucao_tiktok_records_falhou", return_id=rid, err=str(e)[:120])
        return None
    for r in records or []:
        if isinstance(r, dict) and str(r.get("event") or "").upper() == "SELLER_REJECT_RECEIVE":
            return r
    return None


async def _tiktok_outro_caso_pago(
    client: TikTokClient, oid: str, rid: str
) -> tuple[dict, bool] | None:
    """Outra solicitação do MESMO pedido que pagou o comprador (ex. só reembolso).
    Caso 294865 (16/09): a devolução "danificado" foi cancelada pelo comprador em 13 s
    e a de SÓ REEMBOLSO ("não recebido") foi aprovada pela TikTok por falta de resposta —
    o histórico dizia "valor ficou com o vendedor" com R$ 744 pagos. Devolve
    (caso, aprovado_por_prazo) ou None. Best-effort."""
    try:
        casos = await client.get_return_list(order_ids=[oid])
    except Exception:  # noqa: BLE001
        return None
    pagos = [
        c for c in casos or []
        if isinstance(c, dict)
        and str(c.get("return_id") or "") != rid
        and str(c.get("return_status") or "").upper()
        in ("RETURN_OR_REFUND_REQUEST_COMPLETE", "RETURN_OR_REFUND_REQUEST_SUCCESS")
    ]
    if not pagos:
        return None
    caso = max(pagos, key=lambda c: int(c.get("update_time") or 0))
    try:
        eventos = await client.get_return_records(str(caso.get("return_id")))
    except Exception:  # noqa: BLE001
        eventos = []
    return caso, any("TIMEOUT" in str(e.get("event") or "").upper() for e in eventos or [])


def _texto_tiktok_encerrada(
    caso: dict, recusa: dict | None, outro: tuple[dict, bool] | None = None
) -> str:
    status = str(caso.get("return_status") or "").upper()
    arb = str(caso.get("arbitration_status") or "").upper()
    partes = ["Devolução já ENCERRADA na TikTok Shop"]
    if outro is not None and status == "RETURN_OR_REFUND_REQUEST_CANCEL":
        pago, por_prazo = outro
        tipo = "só reembolso" if str(pago.get("return_type") or "").upper() == "REFUND" else "devolução"
        valor = (pago.get("refund_amount") or {}).get("refund_total")
        txt = (
            f"esta solicitação foi cancelada pelo comprador, mas a de {tipo} "
            f"{pago.get('return_id')} do mesmo pedido PAGOU o comprador"
            + (f" (R$ {valor})" if valor else "")
        )
        if por_prazo:
            txt += " — aprovada pela TikTok por FALTA DE RESPOSTA no prazo"
        partes.append(txt)
        return " — ".join(partes) + ". Nada mais a abrir pela API; só pela Central do Vendedor."
    if status in _TT_ENCERRADOS:
        partes.append(_TT_ENCERRADOS[status])
    if arb in _TT_ARB_ENCERRADA:
        partes.append(_TT_ARB_ENCERRADA[arb])
    if recusa is not None:
        quando = _fmt_brt(recusa.get("create_time"))
        fotos = len(recusa.get("images") or [])
        nota = str(recusa.get("note") or "").strip()
        t = "o vendedor já tinha recusado o pacote"
        if quando:
            t += f" em {quando}"
        t += f" ({fotos} foto(s))"
        if nota:
            t += f': "{nota[:200]}"'
        partes.append(t)
    valor = (caso.get("refund_amount") or {}).get("refund_total")
    if valor:
        partes.append(f"reembolso R$ {valor}")
    return " — ".join(partes) + ". Nada mais a abrir pela API."


async def _subir_fotos_tiktok(
    session: AsyncSession, client: TikTokClient, fotos: list[DevolucaoAnexo]
) -> list[dict]:
    """Sobe as fotos da linha uma vez cada (`ml_file_name` guarda a referência) e
    devolve a lista `images` do reject."""
    images: list[dict] = []
    for a in fotos[:TIKTOK_MAX_FOTOS]:
        ref = _ref_foto(a)
        if not ref.get("uri"):
            nome, dados, ctype = preparar_foto(a)
            d = await client.upload_image(nome, dados, ctype)
            ref = {
                "uri": d.get("uri"),
                "width": d.get("width"),
                "height": d.get("height"),
                "mime": ctype,
            }
            a.ml_file_name = json.dumps(ref)
            await session.flush()
        img: dict = {"image_id": ref["uri"], "mime_type": ref.get("mime") or a.content_type}
        if ref.get("width"):
            img["width"] = int(ref["width"])
        if ref.get("height"):
            img["height"] = int(ref["height"])
        images.append(img)
    return images


_TEXTO_CURTO = ", texto curto — a TikTok recusou o tamanho do longo"

# Só reembolso que a TikTok JÁ PAGOU ao comprador (sem a nossa resposta).
_TT_SO_REEMBOLSO_PAGO = ("RETURN_OR_REFUND_REQUEST_COMPLETE", "RETURN_OR_REFUND_REQUEST_SUCCESS")


def _tiktok_so_reembolso_pago(caso: dict) -> bool:
    """O só reembolso já foi pago e ninguém contestou (sem recusa nossa, sem
    arbitragem): a API não tem mais o que responder — a defesa vai pela tela."""
    status = str(caso.get("return_status") or "").strip().upper()
    return (
        not tiktok_reembolso.e_pendente_de_resposta(caso)
        and status in _TT_SO_REEMBOLSO_PAGO
        and not caso.get("arbitration_status")
    )


async def _texto_robo_tiktok_reembolso(
    session: AsyncSession,
    client: TikTokClient,
    dev: Devolution,
    caso: dict,
    rastreio: DevolucaoRastreio | None,
    fotos: list[DevolucaoAnexo],
    texto_operador: str | None,
) -> tuple[str, str]:
    """(texto pro robô da Central do Vendedor, nota do histórico) do só reembolso que
    a TikTok já pagou — 16/11/2026, Vinicius: "painel fraude tem que abrir chamado".
    Os fatos (alegação, entrega, vídeo) + a observação do lançamento (na Fraude
    automática, a defesa escrita pela IA) + o pedido de revisão. Sem limite de 500
    bytes: é texto de tela, não o `comment` da API."""
    rid = str(caso.get("return_id") or "").strip()
    oid = (dev.pedido_marketplace or "").strip()
    linhas = await _linhas_do_pedido(session, dev)
    video = (rastreio.video_link or "").strip() if rastreio is not None else ""
    video = video or next(
        ((d.link_envio or "").strip() for d in linhas if (d.link_envio or "").strip()), ""
    )
    fotos_reais = [a for a in fotos if not _e_cartao_video(a)]
    if not video and not fotos_reais:
        # Sem prova não adianta pedir revisão (Vinicius 18/09: "não adianta responder
        # sem as informações corretas"): espera o vídeo, como a recusa pela API.
        raise _PendenteError("devolucao_sem_video")
    nota, motivo_txt, eventos = await tiktok_reembolso._nota_e_motivo(client, rid)
    entrega = await tiktok_reembolso._entrega_dados(client, oid)
    observacao = " ".join(
        dict.fromkeys(
            t for t in (
                (texto_operador or "").strip(),
                *((d.observacao or "").strip() for d in linhas),
            ) if t
        )
    )
    com_problema = linhas_com_problema(dev, linhas)
    produto = " + ".join(
        dict.fromkeys(n for d in com_problema if (n := (d.produtos or "").strip()))
    ) or (dev.produtos or "")
    valor = (caso.get("refund_amount") or {}).get("refund_total")
    alegacao = str(caso.get("return_reason_text") or "").strip() or motivo_txt
    por_prazo = any("TIMEOUT" in str(e.get("event") or "").upper() for e in eventos or [])
    partes = [
        f"Pedido {oid}" + (f" ({produto})" if produto else "") + ": o comprador pediu reembolso "
        "SEM devolver o produto"
        + (f', alegando "{alegacao}"' if alegacao else "")
        + (f' ("{" ".join(nota.split())[:200]}")' if nota else "")
        + ".",
        "A TikTok aprovou o reembolso"
        + (f" de R$ {valor}" if valor else "")
        + (" por falta de resposta no prazo" if por_prazo else "")
        + " e o valor saiu da loja.",
    ]
    if entrega.get("quando"):
        partes.append(
            f"O pedido foi entregue em {tiktok_reembolso._fmt(entrega.get('quando'))}"
            + (f" pela {entrega['transp']}" if entrega.get("transp") else "")
            + (f" (rastreio {entrega['rastreio']})" if entrega.get("rastreio") else "")
            + "."
        )
    if observacao:
        partes.append(observacao)
    if video:
        partes.append(f"Vídeo da conferência e embalagem do pedido: {video}")
    if fotos_reais:
        partes.append(f"Seguem {len(fotos_reais)} foto(s) da expedição em anexo.")
    partes.append("Pedimos a revisão do caso e o ressarcimento do valor à loja.")
    nota_hist = (
        f"A TikTok já pagou o só reembolso {rid}"
        + (f" (R$ {valor})" if valor else "")
        + (" por falta de resposta no prazo" if por_prazo else "")
        + " — não há mais o que responder no caso pela API. Enviado pro robô abrir "
        "chamado na Central do Vendedor com a defesa e o vídeo; o protocolo aparece aqui "
        "quando ele abrir."
    )
    return "\n".join(partes), nota_hist


async def _recusar_reembolso(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    client: TikTokClient,
    caso: dict,
    fotos: list[DevolucaoAnexo],
    rastreio: DevolucaoRastreio | None,
    msg: ChamadoMensagem | None,
    texto_operador: str | None,
    *,
    rodada: str = "",
    como: str = "pelo lançamento",
) -> tuple[str, str]:
    """Lançamento → recusa do SÓ REEMBOLSO no caso que o vigia achou. O texto é montado
    sozinho (fatos da entrega + alegação do comprador + link do vídeo + fotos); o que o
    operador digitou entra só como observação. Vídeo obrigatório: sem link de vídeo
    (coluna Vídeo / "Link envio") e sem foto, fica `pendente` — "não adianta responder sem
    as informações corretas" (Vinicius 18/09).

    `rodada`/`como` (23/09): o mesmo texto responde sozinho o caso REABERTO
    (`chamados_devolucao_sync`) — `rodada` separa a chave de idempotência de cada prazo,
    senão a TikTok devolveria a resposta antiga como se fosse a nova."""
    rid = str(caso.get("return_id") or "").strip()
    if not rid:
        raise _PendenteError("devolucao_sem_return")
    ch.chamado = rid
    oid = (dev.pedido_marketplace or "").strip()
    if not tiktok_reembolso.e_pendente_de_resposta(caso):
        _n, _m, eventos = await tiktok_reembolso._nota_e_motivo(client, rid)
        session.add(
            chamados_svc.registrar_sistema(ch, tiktok_reembolso.texto_desfecho(caso, eventos))
        )
        status = str(caso.get("return_status") or "").upper()
        ja = status == "REFUND_OR_RETURN_REQUEST_REJECT" or bool(caso.get("arbitration_status"))
        raise chamados_svc.ChamadoError(
            "tiktok_reembolso_ja_contestado" if ja else "tiktok_reembolso_nao_pendente"
        )
    linhas = await _linhas_do_pedido(session, dev)
    video = (rastreio.video_link or "").strip() if rastreio is not None else ""
    video = video or next(
        ((d.link_envio or "").strip() for d in linhas if (d.link_envio or "").strip()), ""
    )
    if not video and not fotos:
        raise _PendenteError("devolucao_sem_video")
    motivo = tiktok_reembolso._motivo_recusa(await client.get_reject_reasons(rid))
    if not motivo:
        raise chamados_svc.ChamadoError("tiktok_motivo_indisponivel")
    nota, _m, eventos = await tiktok_reembolso._nota_e_motivo(client, rid)
    pedido_em, prova = tiktok_reembolso._pedido_do_comprador(eventos)
    entrega = await tiktok_reembolso._entrega_dados(client, oid)
    # Sem repetir: a "Observação pro chamado" da janela (e a defesa da Fraude
    # automática) é gravada igual em todas as linhas do pedido.
    observacao = " ".join(
        dict.fromkeys(
            t for t in (
                (texto_operador or "").strip(),
                *((d.observacao or "").strip() for d in linhas),
            ) if t
        )
    )
    fotos = fotos[:TIKTOK_MAX_FOTOS]
    # Pedido com mais de um produto com problema (24/09): o texto cita todos.
    com_problema = linhas_com_problema(dev, linhas)
    produto = (
        " + ".join(dict.fromkeys(n for d in com_problema if (n := (d.produtos or "").strip())))
        if len(com_problema) > 1
        else ""
    ) or ch.produto or dev.produtos
    texto = tiktok_reembolso.texto_contestacao(
        caso, oid=oid, produto=produto, entrega=entrega, nota=nota,
        pedido_em=pedido_em, comprador_mandou_prova=prova,
        fotos=len([a for a in fotos if not _e_cartao_video(a)]),  # o cartão não é foto
        video=video or None, observacao=observacao or None,
    )
    if msg is not None:
        msg.texto = texto
    images = await _subir_fotos_tiktok(session, client, fotos)
    enviado = await tiktok_reembolso.recusar_reembolso(
        client, rid, motivo=motivo,
        texto=texto,  # texto_contestacao já cabe em COMENTARIO_MAX_BYTES
        curto=tiktok_reembolso.texto_curto(entrega, video or None),
        images=images,
        chave=str(uuid5(_NS_TIKTOK, f"{ch.id}:{rid}" + (f":{rodada}" if rodada else ""))),
    )
    if msg is not None:
        msg.texto = enviado
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            f"{tiktok_reembolso.MARCA_AUTO} {como} (motivo {motivo},"
            f" {len(images)} foto(s){', vídeo no texto' if video else ''}"
            f"{_TEXTO_CURTO if enviado != texto else ''}).",
        )
    )
    return rid, "recusa do SÓ REEMBOLSO — " + REASON_NOME.get(motivo, motivo)


async def _disparar_tiktok(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    fotos: list[DevolucaoAnexo],
    texto: str,
    *,
    msg: ChamadoMensagem | None = None,
    texto_operador: str | None = None,
) -> tuple[str, str]:
    motivo = _motivo(dev)
    reason = reason_tiktok(dev)
    if reason is None:
        raise _PendenteError("devolucao_motivo_sem_chamado")
    client = await _tiktok_client_para(session, ch, dev)
    rastreio = await _rastreio_devolucao(session, dev, PLAT_TIKTOK)
    preferido = (ch.chamado or "").strip() or (
        (rastreio.devolucao_id_auto or "").strip() if rastreio else ""
    )
    casos = await _casos_tiktok(client, dev)
    # "O sistema verifica se o vigia tem alguma informação; se tiver, responde o caso do
    # vigia; se não tiver, abre o chamado novo" (Vinicius 18/09).
    so_reembolso = _caso_so_reembolso(casos, preferido or None)
    if (
        so_reembolso is not None
        and texto_operador is None
        and _tiktok_so_reembolso_pago(so_reembolso)
    ):
        # 16/11/2026: já pago sem a nossa resposta — antes a ABERTURA falhava
        # (`tiktok_reembolso_nao_pendente`) e ninguém se defendia; agora a defesa vai
        # pela tela, como o só reembolso que a Shopee já aprovou. A réplica digitada
        # (texto_operador) segue como antes: não troca o canal de um chamado vivo.
        texto_robo, nota_robo = await _texto_robo_tiktok_reembolso(
            session, client, dev, so_reembolso, rastreio, fotos, texto_operador
        )
        if msg is not None:
            msg.texto = texto_robo
        raise _RoboError(texto_robo, nota_robo)
    if so_reembolso is not None:
        return await _recusar_reembolso(
            session, ch, dev, client, so_reembolso, fotos, rastreio, msg, texto_operador
        )
    if exige_foto(dev) and not [a for a in fotos if not _e_cartao_video(a)]:
        raise _PendenteError("devolucao_sem_foto")  # pacote que voltou: foto real do dano
    caso = _return_tiktok(casos, dev, preferido or None)
    if caso is None:
        raise _PendenteError("devolucao_sem_return")
    rid = str(caso.get("return_id") or "").strip()
    if not rid:
        raise _PendenteError("devolucao_sem_return")
    ch.chamado = rid
    status = str(caso.get("return_status") or "").strip().upper()
    if caso.get("is_quick_refund"):
        raise chamados_svc.ChamadoError("tiktok_quick_refund")
    arb = str(caso.get("arbitration_status") or "").upper()
    if arb == "IN_PROGRESS":
        raise _PendenteError("tiktok_arbitragem")
    if status == "REJECT_RECEIVE_PACKAGE":
        raise chamados_svc.ChamadoError("tiktok_ja_recusada")
    if status in _TT_ENCERRADOS or arb in _TT_ARB_ENCERRADA:
        # Medido 08/09 (290160/291050): caso já CONCLUÍDO — o pessoal tinha
        # recusado o pacote à mão no Seller Center semanas antes e a TikTok já
        # arbitrou (devolução lançada tarde no DaVinci). Retentar "aguardando
        # pacote" de hora em hora era mentira: falha de vez, desfecho no histórico.
        recusa = await _tiktok_recusa_registrada(client, rid)
        outro = (
            await _tiktok_outro_caso_pago(client, (dev.pedido_marketplace or "").strip(), rid)
            if status == "RETURN_OR_REFUND_REQUEST_CANCEL"
            else None
        )
        session.add(
            chamados_svc.registrar_sistema(ch, _texto_tiktok_encerrada(caso, recusa, outro))
        )
        raise chamados_svc.ChamadoError(
            "tiktok_ja_recusada" if recusa is not None else "tiktok_devolucao_encerrada"
        )
    acoes = {
        str(a.get("action") or "").upper()
        for a in (caso.get("seller_next_action_response") or [])
        if isinstance(a, dict)
    }
    if status != "BUYER_SHIPPED_ITEM" or (acoes and "SELLER_RESPOND_RECEIVE_PACKAGE" not in acoes):
        raise _PendenteError("tiktok_aguardando_pacote")
    reasons = await client.get_reject_reasons(rid)
    names = {str(r.get("name") or "") for r in reasons}
    if names and reason not in names:
        alt = _tiktok_reason_por_texto(reasons, motivo)
        if not alt:
            raise chamados_svc.ChamadoError("tiktok_motivo_indisponivel")
        reason = alt
    images = await _subir_fotos_tiktok(session, client, fotos)
    try:
        await client.reject_return(
            rid,
            decision="REJECT_RECEIVED_PACKAGE",
            reject_reason=reason,
            # Limite do comment da TikTok (98001004 "seller words over limit", 18/09).
            comment=tiktok_reembolso.caber([texto]),
            images=images or None,
            idempotency_key=str(uuid5(_NS_TIKTOK, f"{ch.id}:{rid}")),
        )
    except RuntimeError as e:
        # 17/09 (292357, prazo 18/09 08:47, R$ 1.570,75): pacote de volta ainda em trânsito
        # nos Correios e a TikTok respondeu 25011035 "could not reject parcel now" — o
        # chamado ficava `falhou` e ninguém tentava de novo. Fica pendente: o cron :25 tenta
        # a cada hora até a TikTok liberar (ou o caso sair de BUYER_SHIPPED_ITEM).
        if "25011035" in str(e):
            raise _PendenteError("tiktok_recusa_bloqueada") from e
        raise
    return rid, REASON_NOME.get(reason, reason)


# Shopee — ids dos motivos de disputa (V2.0 Data Definition, ReturnDisputeReasonId;
# três séries com o mesmo significado: 46–56 SEA, 81–89 BR/TW, 1–13 legado). Medido
# ao vivo 04/09 (return 2608310QMDCH65V, só reembolso): a API devolveu SÓ os ids
# (53, 54) + `dispute_requirement`, sem texto — por isso a tabela.
_SHOPEE_ID_SEM = {
    # devolução COM pacote de volta (recebi com problema)
    46: "nao_recebi", 81: "nao_recebi",
    47: "danificado", 82: "danificado",
    48: "incompleto", 83: "incompleto",
    49: "produto_errado", 84: "produto_errado",
    50: "alegacao_incorreta", 86: "alegacao_incorreta",
    56: "usado", 89: "usado",
    # só reembolso / alegação do comprador
    53: "alegacao_incorreta", 42: "enviei_correto", 43: "enviei_bom_estado",
    41: "enviei_com_prova", 1: "rejeito_nao_recebimento",
    55: "outras_preocupacoes", 44: "sem_acordo", 54: "valor_errado",
}
# 28/09 (Vinicius, 290730): o 86 NÃO é "alegação incorreta" na tela da Shopee
# BR — o Seller Center mostra "Eu não concordo com o desconto das taxas de
# devolução" (visto no Histórico da Solicitação do 290730, e antes no 292128 e
# 292317). Loja no Programa Devolução Fácil não paga taxa de devolução, então a
# Shopee responde "este caso não terá desconto das taxas" e fecha em minutos,
# sem olhar o produto (290730: disputa 09:11, recusada 09:25). E disputa é tiro
# único: a errada queima a certa.
# Tabela oficial dos motivos (Centro de Educação do Vendedor, artigo 18651,
# "Como funciona o processo de disputa"): para o aparelho que volta travado com
# a senha do comprador o motivo é "O produto recebido apresenta sinais de uso
# indevido. Gostaria de uma revisão da Shopee." (evidência: fotos do uso, na
# recepção da devolução) — o 89 ("item is used").
# motivo da tela → semânticas aceitas, na ordem de preferência
_SHOPEE_PREF_PACOTE: dict[str, tuple[str, ...]] = {
    "danificado (outros)": ("danificado", "usado", "alegacao_incorreta"),
    "golpe": ("produto_errado", "incompleto", "alegacao_incorreta"),
    "item faltando": ("incompleto", "alegacao_incorreta"),
    "não recebido": ("nao_recebi",),
    # sem o "uso indevido" na lista, não disputa (vai pra gente): o 86 perde
    "bloqueado": ("usado",),
    "mudou de ideia": ("usado",),
}
_SHOPEE_PREF_REEMBOLSO: dict[str, tuple[str, ...]] = {
    # comprador alega (pacote vazio / danificado / errado / faltando) e NÃO há
    # pacote voltando: contesta a alegação com as fotos da expedição
    "golpe": ("alegacao_incorreta", "enviei_correto", "enviei_bom_estado", "enviei_com_prova"),
    "danificado (outros)": ("enviei_bom_estado", "alegacao_incorreta"),
    "item faltando": ("enviei_correto", "alegacao_incorreta"),
    "não recebido": ("rejeito_nao_recebimento", "enviei_com_prova", "alegacao_incorreta"),
    "bloqueado": ("alegacao_incorreta",),
    "mudou de ideia": ("alegacao_incorreta",),
}
_SHOPEE_TEXTO_SEM = (
    ("did not receive", "nao_recebi"), ("physical damage", "danificado"),
    ("incomplete", "incompleto"), ("wrong return product", "produto_errado"),
    ("item is used", "usado"), ("claim is incorrect", "alegacao_incorreta"),
    ("claim incorrect", "alegacao_incorreta"), ("correct item", "enviei_correto"),
    ("good working condition", "enviei_bom_estado"), ("proof of shipment", "enviei_com_prova"),
    ("non-receipt", "rejeito_nao_recebimento"), ("wrong amount", "valor_errado"),
)


def _shopee_semantica(r: dict) -> str | None:
    rid = _shopee_reason_id(r)
    if rid in _SHOPEE_ID_SEM:
        return _SHOPEE_ID_SEM[rid]
    txt = str(r.get("dispute_reason_text") or r.get("reason_text") or r.get("text") or "").lower()
    for chave, sem in _SHOPEE_TEXTO_SEM:
        if chave in txt:
            return sem
    return None


def _shopee_reason(reasons: list[dict], motivo: str, *, so_reembolso: bool = False) -> dict | None:
    """Motivo de disputa da Shopee pro motivo da tela: por id (tabela oficial)
    ou pelo texto, respeitando se o caso tem pacote voltando (devolução) ou é
    só reembolso (contestar a alegação do comprador)."""
    prefs = (_SHOPEE_PREF_REEMBOLSO if so_reembolso else _SHOPEE_PREF_PACOTE).get(motivo, ())
    sem_por_reason = [(r, _shopee_semantica(r)) for r in reasons]
    for sem in prefs:
        for r, s in sem_por_reason:
            if s == sem:
                return r
    return None


def _shopee_reason_id(r: dict) -> int | None:
    v = r.get("dispute_reason")
    if v is None:
        v = r.get("dispute_reason_id")
    if isinstance(v, list):
        v = v[0] if v else None
    try:
        return int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


async def _return_sn_shopee(
    session: AsyncSession, client: ShopeeClient, dev: Devolution
) -> str | None:
    """return_sn da devolução do pedido: o Acompanhamento (sync de 30 min) ou
    varredura da returns API por create_time em fatias de 15 dias, da data do
    pedido até hoje (teto 120 dias), com o cliente JÁ resolvido — a `conta` da
    linha pode ser o nome da loja no Bling e não casar a integração."""
    rastreio = await _rastreio_devolucao(session, dev, PLAT_SHOPEE)
    if rastreio and (rastreio.devolucao_id_auto or "").strip():
        return rastreio.devolucao_id_auto.strip()
    oid = (dev.pedido_marketplace or "").strip()
    if not oid:
        raise _PendenteError("devolucao_sem_pedido_marketplace")
    agora = int(datetime.now(UTC).timestamp())
    piso = agora - 120 * 86400
    inicio = piso
    if dev.data is not None:
        inicio = max(piso, int(dev.data.timestamp()) - 2 * 86400)
    inicio = min(inicio, agora - 86400)
    passo = 15 * 86400 - 300
    casos: list[dict] = []
    a = inicio
    while a < agora:
        b = min(a + passo, agora)
        casos.extend(
            r for r in await client.get_return_list(create_time_from=a, create_time_to=b)
            if isinstance(r, dict) and str(r.get("order_sn") or "") == oid
        )
        a = b
    if not casos:
        return None
    vivos = [r for r in casos if str(r.get("status") or "").upper() != "CANCELLED"]
    esc = max(vivos or casos, key=lambda r: int(r.get("update_time") or r.get("create_time") or 0))
    return str(esc.get("return_sn") or "").strip() or None


def _epoch(v: object) -> datetime | None:
    try:
        n = int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(n, tz=UTC) if n > 0 else None


# Motivo do pedido de só reembolso na Shopee (`reason` do get_return_detail),
# em português, pro texto do chamado.
_SHOPEE_REASON_PT = {
    "NOT_RECEIPT": "não recebeu o pedido",
    "SUSPICIOUS_PARCEL": "recebeu o pacote vazio/violado",
    "MISSING_ITEM": "faltou item no pacote",
    "WRONG_ITEM": "recebeu produto errado",
    "PHYSICAL_DMG": "recebeu o produto danificado",
    "FUNCTIONAL_DMG": "recebeu o produto com defeito",
    "NOT_AS_DESCRIBED": "produto diferente do anúncio",
}
# Situações da SPX (Logistica.meli_status.logistics_status) em que a ida NÃO
# chegou ao comprador: o reembolso é extravio/atraso da transportadora, não
# alegação do cliente — o pedido ao suporte é outro (compensação).
_SHOPEE_IDA_NAO_ENTREGUE = {"LOGISTICS_DELIVERY_FAILED", "LOGISTICS_RETURNED", "LOGISTICS_LOST"}
_SHOPEE_IDA_ENTREGUE = {"LOGISTICS_DELIVERY_DONE"}


async def _entrega_shopee(session: AsyncSession, dev: Devolution) -> dict:
    """O que a Logística sabe da IDA do pedido: {situacao (SPX), localizacao,
    entregue_em}. {} sem linha."""
    from app.models import Logistica  # tardio: evita ciclo

    pb = (dev.pedido_bling or "").strip()
    if not pb:
        return {}
    row = (
        await session.execute(
            select(Logistica).where(Logistica.pedido_bling == pb).order_by(Logistica.created_at)
        )
    ).scalars().first()
    if row is None:
        return {}
    ms = row.meli_status if isinstance(row.meli_status, dict) else {}
    return {
        "situacao": str(ms.get("logistics_status") or "").strip().upper(),
        "localizacao": (row.localizacao or "").strip(),
        "entregue_em": row.entregue_em,
    }


def _nota_robo_so_reembolso_sem_prova(det: dict, return_sn: str) -> str:
    """Nota do histórico: só reembolso + "Não recebido" sem foto e sem vídeo da
    expedição (Vinicius 24/09, 296012) — a disputa da Shopee exige imagem e não
    há o que anexar; ficava "aguardando foto" de um produto que nunca voltou."""
    prazo = _fmt_brt(det.get("return_seller_due_date"))
    return (
        f"Só reembolso {return_sn}: o comprador ficou com o produto (não há pacote de "
        "volta) e a devolução não tem foto nem vídeo da expedição — a disputa da Shopee "
        "exige imagem, não há o que anexar. Enviado pro robô abrir no Assistente do "
        "Vendedor (Seller Center)"
        + (f"; prazo da Shopee: {prazo}" if prazo else "")
        + "; o protocolo aparece aqui quando ele abrir."
    )


def _nota_robo_shopee_reembolso(det: dict, return_sn: str) -> str:
    valor = det.get("refund_amount")
    quando = _fmt_brt(det.get("update_time"))
    return (
        f"A Shopee já aprovou o só reembolso {return_sn}"
        + (f" (R$ {valor})" if valor else "")
        + (f" em {quando}" if quando else "")
        + " — não há mais o que responder no caso pela API. Enviado pro robô abrir "
        "chamado no Seller Center; o protocolo aparece aqui quando ele abrir."
    )


def _nota_robo_shopee_em_analise(det: dict, return_sn: str) -> str:
    valor = det.get("refund_amount")
    return (
        f"A Shopee está analisando o só reembolso {return_sn}"
        + (f" (R$ {valor})" if valor else "")
        + " sem pedir a nossa resposta — não dá pra contestar pela API. Enviado pro robô "
        "abrir chamado no Seller Center com a defesa e o vídeo; o protocolo aparece aqui "
        "quando ele abrir."
    )


async def _texto_robo_shopee_reembolso(
    session: AsyncSession, dev: Devolution, det: dict, fotos: list[DevolucaoAnexo], texto: str
) -> str:
    """Texto de um SÓ REEMBOLSO da Shopee (o comprador fica com o produto): SPX não
    entregou → pedido de compensação pelo extravio; entregue e o comprador alega
    (não recebeu/vazio/errado/danificado) → contestação com o vídeo e as fotos da
    expedição. É o que o robô escreve no Seller Center e, desde 24/09, também o
    texto da disputa pela API no motivo "Não recebido" (antes ia o "O pacote da
    devolução ainda não chegou até nós" — não existe pacote de volta aqui).
    `texto` = o texto padrão da abertura, de onde vêm a identificação do pedido,
    a observação e o link do vídeo. "A Shopee aprovou" só com o caso aceito/pago."""
    reason = str(det.get("reason") or "").strip().upper()
    alegacao = _SHOPEE_REASON_PT.get(
        reason, reason.lower().replace("_", " ") or "motivo não informado"
    )
    nota = " ".join(str(det.get("text_reason") or "").split())
    valor = det.get("refund_amount")
    aprovado_em = _fmt_brt(det.get("update_time"))
    aprovado = str(det.get("status") or "").strip().upper() in ("ACCEPTED", "REFUND_PAID")
    entrega = await _entrega_shopee(session, dev)
    situacao = entrega.get("situacao") or ""
    linhas = [
        f"O comprador pediu reembolso SEM devolução do produto alegando que {alegacao}"
        + (f' ("{nota[:200]}")' if nota else "")
        + (
            ". A Shopee aprovou o reembolso"
            + (f" de R$ {valor}" if valor else "")
            + (f" em {aprovado_em}" if aprovado_em else "")
            + " e descontou o valor da loja."
            if aprovado
            else (f" (R$ {valor})." if valor else ".")
        )
    ]
    # identificação, observação, fotos e vídeo vêm do texto padrão (linhas 2+)
    corpo = [
        ln for ln in (texto or "").split("\n")[1:]
        if ln.strip() and not ln.startswith("Solicitamos")
    ]
    if situacao in _SHOPEE_IDA_NAO_ENTREGUE or (
        reason == "NOT_RECEIPT" and situacao and situacao not in _SHOPEE_IDA_ENTREGUE
    ):
        onde = entrega.get("localizacao") or ""
        linhas.append(
            "O pedido foi postado pela SPX e NÃO foi entregue ao comprador"
            + (f" (última situação: {onde})" if onde else "")
            + ". O produto não voltou pra loja."
        )
        linhas.extend(corpo)
        linhas.append(
            "Solicitamos a compensação pelo extravio/falha de entrega da SPX e a devolução "
            "do pacote ao remetente."
        )
    else:
        entregue = entrega.get("entregue_em")
        if situacao in _SHOPEE_IDA_ENTREGUE or entregue is not None:
            linhas.append(
                "O rastreio da SPX mostra o pedido ENTREGUE ao comprador"
                + (f" em {_fmt_brt(entregue)}" if entregue is not None else "")
                + ", sem avaria/violação registrada na entrega."
            )
        linhas.extend(corpo)
        linhas.append(
            "Contestamos a alegação do comprador e solicitamos a revisão do reembolso "
            "(estorno à loja)."
        )
    return "\n".join(linhas)


# ---- Shopee, motivo "Não recebido" (o pacote de VOLTA não chegou) — Vinicius 21/09

# Situação da perna REVERSA (`reverse_logistics_status` do detalhe) em português
# pro texto do chamado; fora da tabela vai o código cru. LOGISTICS_NOT_STARTED é
# o que a Shopee manda enquanto a devolução aceita ainda não teve coleta
# (medido 16/09, logistica_shopee).
_SHOPEE_REVERSA_PT: dict[str, str] = {
    "LOGISTICS_NOT_STARTED": "não iniciado",
    "LOGISTICS_REQUEST_CREATED": "aguardando postagem",
    "LOGISTICS_PENDING_ARRANGE": "aguardando postagem",
    "LOGISTICS_READY": "aguardando postagem",
    "LOGISTICS_PICKUP_DONE": "coletado",
    "LOGISTICS_PICKUP_RETRY": "em trânsito",
    "LOGISTICS_PICKUP_FAILED": "falha na coleta",
    "LOGISTICS_DELIVERY_FAILED": "falha na entrega",
    "LOGISTICS_DELIVERY_DONE": "entregue",
    "LOGISTICS_LOST": "extraviado",
    "LOGISTICS_RETURNED": "devolvido ao remetente",
}


def _fmt_brt_ano(v: object) -> str:
    """dd/mm/aaaa HH:MM em São Paulo — no texto que vai pra Shopee a data é completa."""
    return _fmt_brt(v, "%d/%m/%Y %H:%M")


def _reversa_status_shopee(det: dict) -> str:
    return str(
        det.get("reverse_logistics_status") or det.get("logistics_status") or ""
    ).strip().upper()


def _reversa_legivel(det: dict) -> str:
    cod = _reversa_status_shopee(det)
    if not cod:
        return "sem movimentação registrada"
    return _SHOPEE_REVERSA_PT.get(cod, cod)


async def _rastreio_reversa_shopee(session: AsyncSession, dev: Devolution, det: dict) -> str:
    """Código de rastreio do pacote de volta: o `tracking_number` do detalhe da
    Shopee ou, sem ele, o que o Acompanhamento tem (automático, senão manual)."""
    tn = det.get("tracking_number")
    if isinstance(tn, str) and tn.strip():
        return tn.strip()
    pb = (dev.pedido_bling or "").strip()
    if not pb:
        return ""
    row = await session.get(DevolucaoRastreio, pb)
    if row is None:
        return ""
    return (row.rastreio_auto or "").strip() or (row.rastreio or "").strip()


def _texto_nao_recebido(
    dev: Devolution,
    det: dict,
    rastreio: str,
    entregue_em: datetime | None,
    *,
    observacao_extra: str | None = None,
    agora: datetime | None = None,
    linhas_pedido: list[Devolution] | None = None,
) -> str:
    """Texto FACTUAL da contestação "não recebi o pacote de volta" (Vinicius
    21/09): só o que a SPX registra + identificação do pedido + observação. Vale
    tanto pra disputa pela API (pacote dado como entregue) quanto pro robô no
    Seller Center (ainda em trânsito). Nunca a frase do cartão/QR nem o
    "comprovante da expedição" — o vídeo da ida não prova nada aqui. O que o
    operador digitar na réplica manual entra só como observação. `linhas_pedido`
    = as linhas do pedido: cita todos os produtos com problema (24/09)."""
    hoje = (agora or datetime.now(UTC)).astimezone(chamados_svc.SAO_PAULO).strftime("%d/%m/%Y")
    cod = f"rastreio {rastreio}" if rastreio else "sem código de rastreio"
    if entregue_em is not None:
        linhas = [
            f"A SPX registra a entrega do pacote de devolução ({cod}) em "
            f"{_fmt_brt_ano(entregue_em)}, mas ele não foi recebido no nosso endereço "
            f"até {hoje}."
        ]
    else:
        desde = _fmt_brt(det.get("update_time"), "%d/%m/%Y")
        linhas = [
            f"O pacote da devolução ({cod}) ainda não chegou até nós — situação na SPX: "
            f"{_reversa_legivel(det)}"
            + (f" desde {desde}" if desde else "")
            + "."
        ]
    ident = _identificacao(dev, linhas_pedido)
    if ident:
        linhas.append(ident)
    obs = _observacao(dev, linhas_pedido, observacao_extra)
    if obs:
        linhas.append(f"Observação: {obs}")
    if entregue_em is not None:
        linhas.append(
            "Solicitamos o comprovante de entrega (foto/assinatura), a apuração junto à "
            "transportadora e que o reembolso não seja liberado até a conclusão."
        )
    else:
        linhas.append(
            "Solicitamos a localização do pacote junto à transportadora e que o reembolso "
            "não seja liberado até a conclusão."
        )
    return "\n".join(linhas)


def _nota_robo_nao_recebido(
    det: dict, return_sn: str, entregue_em: datetime | None
) -> str:
    """Nota do histórico do "não recebi" com pacote de volta — que desde 22/09 NUNCA
    vai pela disputa da API (0 ganhas em 4). Conta o que a SPX diz: entregue (e mesmo
    assim não chegou) ou sem entrega registrada — "sem entrega registrada" e não "em
    trânsito", porque o status pode ser extraviado / falha na coleta / não iniciado."""
    if entregue_em is not None:
        situacao = (
            f"SPX deu como entregue em {_fmt_brt_ano(entregue_em)}, mas o pacote não "
            "chegou até nós"
        )
    else:
        situacao = f"sem entrega registrada pela SPX ({_reversa_legivel(det)})"
    prazo = _fmt_brt(det.get("return_seller_due_date"))
    return (
        f"Pacote da devolução {return_sn}: {situacao}. Sem disputa pela API — "
        "\"não recebi\" só pelo Assistente do Vendedor no Seller Center (a disputa é "
        "tiro único e perde sempre nesse motivo). O robô abre a solicitação"
        + (f"; prazo da Shopee: {prazo}" if prazo else "")
        + "; o protocolo aparece aqui quando ele abrir."
    )


async def _cartao_nao_recebido_shopee(
    session: AsyncSession,
    dev: Devolution,
    fotos: list[DevolucaoAnexo],
    anexos: list[DevolucaoAnexo],
    *,
    so_reembolso: bool,
    cartao_link: str,
) -> bool:
    """Decide o cartão do vídeo no motivo "Não recebido" da Shopee pelo DETALHE do
    caso (única fonte de verdade — a linha do Acompanhamento pode estar sem tipo
    ou desatualizada, e um caso movido na mão pra Fraude não muda o que a Shopee
    tem). Ajusta `fotos` NO LUGAR (o chamador grava no chamado o que sobrar):

    - só reembolso: não há pacote de volta — "Não recebido" é a alegação do
      COMPRADOR sobre a ida e o vídeo da expedição (cartão) é a prova, como
      sempre foi. Sem foto real e com link, gera o cartão aqui. Devolve True se
      o cartão entrou (o texto ganha a frase do QR);
    - pacote de VOLTA: o cartão NUNCA vai (nem o persistido de rodada/motivo
      anterior, mesmo com foto real junto) e some da linha."""
    if so_reembolso:
        if fotos or not cartao_link:
            return False
        fotos.append(await _cartao_do_video(session, dev, anexos, cartao_link))
        return True
    for a in anexos:
        if _e_cartao_video(a):
            await session.delete(a)
    fotos[:] = [a for a in fotos if not _e_cartao_video(a)]
    return False


def _encaminhar_robo(
    session: AsyncSession,
    ch: Chamado,
    msg: ChamadoMensagem,
    fotos: list[DevolucaoAnexo],
    texto: str,
    nota: str,
) -> ChamadoMensagem:
    """A abertura vira tarefa do robô do Seller Center (canal robo, `pendente`,
    sem nº — o /agent/lease entrega como `abrir` e o robô devolve o protocolo).
    As fotos da devolução vão junto na tarefa. Mesmo caminho do formulário do ML."""
    msg.texto = texto
    msg.canal = "robo"
    msg.status = "pendente"
    msg.erro = None
    ch.canal = "robo"
    ch.chamado = None  # o protocolo novo do Seller Center entra aqui
    for a in fotos:
        session.add(
            ChamadoAnexo(
                chamado_id=ch.id,
                mensagem_id=msg.id,
                filename=a.filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                blob=a.blob,
                created_by=a.created_by,
            )
        )
    session.add(chamados_svc.registrar_sistema(ch, nota))
    return msg


async def _subir_foto_shopee(client: ShopeeClient, return_sn: str, a: DevolucaoAnexo) -> str:
    """convert_image com a foto reduzida pro teto da Shopee; se mesmo assim o
    nginx responder 413, encolhe mais uma vez e tenta de novo."""
    limite = SHOPEE_FOTO_MAX_BYTES
    ultimo: Exception | None = None
    for _ in range(3):
        nome, dados, ctype = preparar_foto(a, max_bytes=limite)
        try:
            return await client.convert_image(return_sn, nome, dados, ctype)
        except RuntimeError as e:
            if "413" not in str(e):
                raise
            ultimo = e
            limite //= 2
    assert ultimo is not None
    raise ultimo


async def _disparar_shopee(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    fotos: list[DevolucaoAnexo],
    texto: str,
    *,
    msg: ChamadoMensagem | None = None,
    texto_operador: str | None = None,
    cartao_link: str = "",
    anexos: list[DevolucaoAnexo] | None = None,
    linhas: list[Devolution] | None = None,
    link_video: str = "",
) -> tuple[str, str]:
    """`msg`/`texto_operador`/`cartao_link`/`anexos`/`linhas`/`link_video` só importam
    no motivo "Não recebido", que se decide pelo detalhe do caso
    (`_cartao_nao_recebido_shopee`): com pacote de volta o texto é montado sozinho dos
    fatos da SPX (`_texto_nao_recebido`) e gravado em `msg.texto` — o que o operador
    digitou vira observação — e `fotos` é ajustada NO LUGAR (sem cartão); só reembolso
    ganha o cartão do vídeo gerado aqui (`cartao_link` = link do vídeo, `anexos` = os
    da linha, pra reusar/trocar o cartão) e o texto do só reembolso; sem foto e sem
    vídeo, vai pro robô (24/09). `linhas` = as linhas do pedido, `link_video` = o link
    do vídeo que o texto padrão cita."""
    motivo = _motivo(dev)
    if motivo not in MOTIVO_SHOPEE:
        raise _PendenteError("devolucao_motivo_sem_chamado")
    # A foto é conferida DEPOIS de consultar a Shopee: se o prazo de contestação
    # já venceu, o chamado tem que falhar com esse motivo, não ficar "aguardando
    # foto" pra sempre (289462, 07/09).
    client = await _shopee_client_para(session, ch, dev)
    return_sn = (ch.chamado or "").strip() or await _return_sn_shopee(session, client, dev)
    if not return_sn:
        raise _PendenteError("devolucao_sem_return")
    ch.chamado = return_sn
    det = await client.get_return_detail(return_sn)
    status = str(det.get("status") or "").strip().upper()
    # return_solution 1 / needs_logistics false = só reembolso: não há pacote
    # voltando — a disputa é contra a alegação do comprador (fotos da expedição).
    so_reembolso = str(det.get("return_solution")) == "1" or det.get("needs_logistics") is False
    # "Não recebido" COM pacote de volta nunca vira disputa (ver o bloco adiante):
    # ele sai pelo robô, então também não espera o caso entrar nos estados em que a
    # disputa caberia — a janela de contestação é de horas (293460: 6h28).
    nao_recebido = motivo == MOTIVO_NAO_RECEBIDO and not so_reembolso
    # 16/11/2026: só reembolso que a Shopee analisa SOZINHA (JUDGING sem contestação
    # nossa — ela não pediu a nossa resposta) não é "já contestada": a defesa vai pela
    # tela, depois das guardas de contestação abaixo. Só na ABERTURA: a réplica digitada
    # (texto_operador) segue como antes e não troca o canal de um chamado vivo.
    em_analise_sem_nos = status == "JUDGING" and so_reembolso and texto_operador is None
    if status == "SELLER_DISPUTE" or (status == "JUDGING" and not em_analise_sem_nos):
        raise chamados_svc.ChamadoError("shopee_ja_contestada")
    if status in ("CLOSED", "CANCELLED"):
        raise chamados_svc.ChamadoError("shopee_devolucao_encerrada")
    if (
        status not in ("REQUESTED", "PROCESSING", "ACCEPTED")
        and not (so_reembolso and status == "REFUND_PAID")
        and not nao_recebido
        and not em_analise_sem_nos
    ):
        raise _PendenteError("shopee_aguardando_pacote")
    contestacao = det.get("dispute_reason") or []
    if isinstance(contestacao, str):
        contestacao = [contestacao]
    contestacao = [str(x).strip() for x in contestacao if str(x or "").strip()]
    if contestacao:
        # Medido 08/09 (290297/289967): disputa já registrada À MÃO no Seller
        # Center — `dispute_reason`/`dispute_text_reason` preenchidos com o
        # status ainda ACCEPTED e compensação vazia. Não é "prazo venceu".
        textos = det.get("dispute_text_reason") or []
        if isinstance(textos, str):
            textos = [textos]
        detalhe = " | ".join(str(t).strip()[:300] for t in textos if str(t or "").strip())
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                "Disputa já registrada na Shopee (fora do DaVinci): "
                + "; ".join(contestacao)
                + (f' — "{detalhe}"' if detalhe else "")
                + ". Nada mais a abrir pela API.",
            )
        )
        raise chamados_svc.ChamadoError("shopee_ja_contestada")
    comp = det.get("seller_compensation") or {}
    comp_status = str(comp.get("seller_compensation_status") or "").upper()
    # medido ao vivo: vem "PENDING_REQUEST" (sem o prefixo COMPENSATION_ da doc)
    if comp_status.replace("COMPENSATION_", "") in ("REQUESTED", "APPROVED", "REJECTED"):
        raise chamados_svc.ChamadoError("shopee_ja_contestada")
    if em_analise_sem_nos:
        if not (link_video or cartao_link or fotos):
            raise _PendenteError("devolucao_sem_video")  # sem prova, espera o vídeo
        texto_sr = await _texto_robo_shopee_reembolso(session, dev, det, fotos, texto)
        if msg is not None:
            msg.texto = texto_sr
        raise _RoboError(texto_sr, _nota_robo_shopee_em_analise(det, return_sn))
    # Vinicius 22/09: "quando o item é 'não recebi' não vai poder abrir pela disputa,
    # somente por assistente do vendedor — estamos perdendo tudo". Medido em produção
    # no dia: 4 disputas "não recebi" (id 46) abertas pela API, 0 ganhas, R$ 406,10
    # reembolsados ao comprador; e em 3 delas a SPX JÁ dava a reversa como entregue —
    # ou seja, o critério de 21/09 (entregue → disputa) teria evitado só 1 das 4. Pior:
    # a disputa é TIRO ÚNICO por devolução (guardas de `shopee_ja_contestada` acima), e
    # no 293460 a "não recebi" queimou a contestação de dano que valia R$ 148.
    # Agora, com pacote de VOLTA, o motivo nunca chega no `client.dispute`: vira tarefa
    # do robô no Seller Center, entregue ou não pela SPX. Só reembolso é outro caso —
    # ali "não recebi" é a alegação do COMPRADOR sobre a IDA, a prova é o vídeo da
    # expedição (cartão com QR) e a disputa continua pela API (motivos 1/41/53).
    texto_so_reembolso = False
    if motivo == MOTIVO_NAO_RECEBIDO:
        com_cartao = await _cartao_nao_recebido_shopee(
            session, dev, fotos, anexos or [],
            so_reembolso=so_reembolso, cartao_link=cartao_link,
        )
        if so_reembolso:
            # Vinicius 24/09 (296012: "o cliente foi reembolsado e não devolveu o
            # produto"): não existe pacote de volta — o texto padrão ("O pacote da
            # devolução ainda não chegou até nós") contradizia o caso; vai o texto do
            # só reembolso (alegação do comprador + a entrega da IDA pela SPX). E sem
            # foto nem vídeo da expedição a disputa não tem imagem pra anexar (a
            # Shopee exige): ficava "aguardando foto" de um produto que não voltou,
            # até 45 dias, enquanto a janela da disputa fechava. Vai pro robô, no
            # Assistente do Vendedor — o mesmo caminho do "Não recebido" com pacote.
            base = texto_padrao(
                dev, reason_para(dev),
                fotos=len([a for a in fotos if not _e_cartao_video(a)]),
                link_envio=link_video or cartao_link or None, cartao_video=com_cartao,
                linhas=linhas, observacao_extra=texto_operador,
            )
            texto = await _texto_robo_shopee_reembolso(session, dev, det, fotos, base)
            texto_so_reembolso = True
            if msg is not None:
                msg.texto = texto
            if not fotos:
                raise _RoboError(texto, _nota_robo_so_reembolso_sem_prova(det, return_sn))
    if so_reembolso and not texto_so_reembolso:
        # 16/11/2026 (revisão da Fraude automática): no só reembolso NADA voltou —
        # o texto padrão ("Recebemos a devolução e o produto devolvido é diferente…")
        # contradizia o caso em Golpe / Item faltando / Danificado. Vai o texto do só
        # reembolso (a alegação do comprador + a entrega da ida), como no "Não recebido".
        texto = await _texto_robo_shopee_reembolso(session, dev, det, fotos, texto)
        texto_so_reembolso = True
        if msg is not None:
            msg.texto = texto
    if nao_recebido:
        entregue_em = logistica_shopee._entregue_em_do_detalhe(det)
        texto = _texto_nao_recebido(
            dev, det, await _rastreio_reversa_shopee(session, dev, det), entregue_em,
            observacao_extra=texto_operador, linhas_pedido=linhas,
        )
        if msg is not None:
            msg.texto = texto
        raise _RoboError(texto, _nota_robo_nao_recebido(det, return_sn, entregue_em))
    reasons = await client.get_return_dispute_reason(return_sn)
    if not reasons:
        if so_reembolso and status in ("ACCEPTED", "REFUND_PAID"):
            # 18/09 (Vinicius; 292270/293406/292535/293135/293749): só reembolso que
            # a Shopee JÁ aprovou e pagou — a lista de motivos vem vazia e sem prazo,
            # e vai continuar (o caso acabou pra API). Ficar "esperando liberar" de
            # hora em hora por 45 dias era mentira. Mesmo desenho da TikTok: se ainda
            # dá pra responder o caso, responde pela API; se não, abre CHAMADO pelo
            # robô do Seller Center, com os fatos, o vídeo e as fotos.
            raise _RoboError(
                texto
                if texto_so_reembolso
                else await _texto_robo_shopee_reembolso(session, dev, det, fotos, texto),
                _nota_robo_shopee_reembolso(det, return_sn),
            )
        if so_reembolso and status == "PROCESSING" and texto_operador is None:
            # 16/11/2026: só reembolso em processamento sem motivo de disputa liberado
            # — a Fraude automática trata como "em análise"; esperar 45 dias pela API
            # deixava o pedido sem defesa. A defesa vai pela tela.
            raise _RoboError(
                texto
                if texto_so_reembolso
                else await _texto_robo_shopee_reembolso(session, dev, det, fotos, texto),
                _nota_robo_shopee_em_analise(det, return_sn),
            )
        # Medido 07/09: depois do `return_seller_due_date` (prazo de validação do
        # vendedor, ~3 dias após a entrega do pacote) a lista vem VAZIA — a
        # Shopee não aceita mais contestação. Antes do prazo, ainda pode liberar.
        due = _epoch(det.get("return_seller_due_date"))
        if due is not None and datetime.now(UTC) > due:
            raise chamados_svc.ChamadoError("shopee_prazo_contestacao_esgotado")
        raise _PendenteError("shopee_motivo_indisponivel")
    escolhido = _shopee_reason(reasons, motivo, so_reembolso=so_reembolso)
    rid = _shopee_reason_id(escolhido) if escolhido else None
    if escolhido is None or rid is None:
        raise chamados_svc.ChamadoError("shopee_motivo_indisponivel")
    modulos = [
        m for m in (escolhido.get("evidence_module_list") or []) if isinstance(m, dict)
    ]
    # A Shopee exige foto em todo motivo "recebi com problema"; e disputa sem
    # `image_list` num motivo com módulo obrigatório é recusada ("Unable to
    # raise dispute as mandatory module index is missing", 289462 em 07/09).
    # Sem foto, fica pendente esperando o operador anexar. ("Não recebido" nunca chega
    # aqui sem imagem: com pacote de volta sai pelo robô lá em cima e, desde 24/09, o
    # só reembolso sem foto nem vídeo também — só passa com o cartão ou foto real.)
    if not fotos:
        raise _PendenteError("devolucao_sem_foto")
    urls: list[str] = []
    for a in fotos:
        ref = _ref_foto(a)
        url = ref.get("ref")
        if not url:
            url = await _subir_foto_shopee(client, return_sn, a)
            a.ml_file_name = url
            await session.flush()
        urls.append(url)
    image_list: list[dict] = []
    if urls:
        if modulos:
            for m in modulos:
                image_list.append(
                    {
                        "module_index": m.get("module_index"),
                        "requirement": m.get("requirement") or "",
                        "image_url": urls[:SHOPEE_MAX_FOTOS_MODULO],
                    }
                )
        else:
            image_list.append({"module_index": 1, "requirement": "", "image_url": urls[:3]})
    email = await _email_operador(session)
    if not email:
        raise chamados_svc.ChamadoError("shopee_sem_email")
    await client.dispute(
        return_sn,
        email=email,
        dispute_reason_id=rid,
        image_list=image_list or None,
        text=texto,
    )
    nome_motivo = str(
        escolhido.get("dispute_reason_text")
        or escolhido.get("reason_text")
        or f"{_shopee_semantica(escolhido) or 'motivo'} (id {rid})"
    )
    return return_sn, nome_motivo


async def _conferir_motivo(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    linhas: list[Devolution],
    msg: ChamadoMensagem,
    agora: datetime,
) -> bool:
    """16/11/2026 (Vinicius: "se não bate, segurar e perguntar"): a IA confere
    motivo × condição × observação antes de a disputa sair (services/
    devolucao_conferencia). True = segurou (abertura `segurada`, a pessoa
    decide na janela da devolução). Sem IA, sem pedido ou sem resposta = segue.
    NÃO commita."""
    pb = (dev.pedido_bling or "").strip()
    if not pb:
        return False
    pecas = conferencia.pecas_de(linhas or [dev])
    rast = await rastreio_do_pedido(session, pb)
    # Lançado sozinho pela Fraude automática: a IA é a única conferência antes do
    # tiro único — sem ela (desligada ou sem resposta) a contestação ESPERA alguém.
    robo = conferencia.lancado_pela_ia(rast.observacao if rast is not None else None)
    if robo and not conferencia.ligada():
        anterior = (rast.conferencia if rast is not None else None) or {}
        k = conferencia.chave(pecas, rast.observacao if rast is not None else None)
        if not (anterior.get("chave") == k and anterior.get("resultado") in ("aceito", "bate")):
            if rast is not None:
                rast.conferencia = conferencia.segurado_sem_ia(pecas, k, agora)
            session.add(
                chamados_svc.registrar_sistema(
                    ch,
                    "A conferência da IA está desligada e este lançamento foi feito pela IA "
                    "(Fraude automática ou instrução da equipe): a contestação espera alguém "
                    "conferir na janela da devolução.",
                )
            )
            msg.status = conferencia.STATUS_SEGURADA
            msg.erro = conferencia.ERRO_MOTIVO_DIVERGENTE
            return True
        return False
    if not conferencia.ligada():
        # IA desligada (ou sem chave): o que ela JÁ segurou, com o mesmo
        # lançamento, continua esperando a decisão de alguém.
        anterior = (rast.conferencia if rast is not None else None) or {}
        if anterior.get("resultado") == "nao_bate" and anterior.get("chave") == conferencia.chave(
            pecas, rast.observacao if rast is not None else None
        ):
            msg.status = conferencia.STATUS_SEGURADA
            msg.erro = conferencia.ERRO_MOTIVO_DIVERGENTE
            return True
        return False
    if rast is None:
        # Cria já gravada (outra rota pode criar o mesmo pedido enquanto a IA pensa).
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        await session.execute(
            pg_insert(DevolucaoRastreio)
            .values(pedido_bling=pb)
            .on_conflict_do_nothing(index_elements=["pedido_bling"])
        )
        rast = await rastreio_do_pedido(session, pb)
    res = await conferencia.conferir(
        pecas=pecas,
        observacao_pedido=rast.observacao if rast is not None else None,
        plataforma=_nome_plataforma(ch),
        anterior=rast.conferencia if rast is not None else None,
        agora=agora,
        exigir_ok=robo,
    )
    if res.conferencia is not None and rast is not None:
        rast.conferencia = res.conferencia
    if res.evento:
        session.add(chamados_svc.registrar_sistema(ch, res.evento))
    if res.segurar:
        msg.status = conferencia.STATUS_SEGURADA
        msg.erro = conferencia.ERRO_MOTIVO_DIVERGENTE
        logger.info("chamado_devolucao_segurado", chamado_id=str(ch.id), pedido_bling=pb)
        return True
    return False


async def disparar(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    *,
    agora: datetime | None = None,
    texto_override: str | None = None,
) -> ChamadoMensagem | None:
    """Ponto único do disparo — réplica manual, reenvio do cron, fila do worker
    e o disparo inline quando a fila está fora passam todos por aqui."""
    return await _disparar(session, ch, dev, agora=agora, texto_override=texto_override)


async def _disparar(
    session: AsyncSession,
    ch: Chamado,
    dev: Devolution,
    *,
    agora: datetime | None = None,
    texto_override: str | None = None,
) -> ChamadoMensagem | None:
    """Tenta abrir na plataforma agora. Atualiza a mensagem `abertura` do
    chamado: `enviada` (abriu), `pendente` + código (ainda não dá — repete no
    cron) ou `falhou` + erro (a plataforma recusou / conta sem integração).
    `texto_override` = texto digitado pelo operador na réplica manual (vale no
    lugar do texto padrão). Nunca levanta; NÃO commita."""
    agora = agora or datetime.now(UTC)
    msg = await mensagem_abertura(session, ch)
    if msg is None or msg.status == "enviada" or msg.canal == "robo":
        return msg  # canal robo = já está com o robô do formulário
    # M-835: o chamado da devolução por peça que COBRA (chave ligada) leva o motivo que sai da
    # situação da peça; o da tela antiga e a chave desligada seguem com a própria linha.
    dev = chamados_cobranca.peca_para_o_disparo(ch, dev)
    if texto_override is None:
        # 16/11/2026: o disparo AUTOMÁTICO não manda o que alguém parou — chamado
        # concluído ou Encerrado, abertura cancelada (`registrada`) ou "Abrir
        # chamado: Não". Antes o job que já estava na fila mandava mesmo assim.
        # (Ganhamos/perdemos seguem: o ML encerrado contra nós vira formulário.)
        if (
            ch.resolvido
            or ch.status_plataforma == chamados_svc.STATUS_ENCERRADO
            or msg.status == "registrada"
        ):
            return msg
        rast = await rastreio_do_pedido(session, dev.pedido_bling)
        if rast is not None and rast.abrir_chamado is False:
            return msg
    if not chamados_svc.motivo_pede_chamado(dev):
        # Motivo que deixou de abrir chamado (ex. "item incorreto", 07/09): a
        # abertura que ficou pendente falha de vez em vez de retentar pra sempre.
        msg.status = "falhou"
        msg.erro = "devolucao_motivo_sem_chamado"
        return msg
    plat = plataforma_de(ch.plataforma)
    linhas = await _linhas_do_pedido(session, dev)
    if texto_override is None:
        if await _conferir_motivo(session, ch, dev, linhas, msg, agora):
            return msg  # segurada: a pessoa decide na janela da devolução
        # A conferência pode ter levado segundos: alguém pode ter dito "Não"
        # (ou encerrado) nesse meio-tempo. Relê antes de falar com a plataforma.
        await session.refresh(msg, ["status", "erro"])
        await session.refresh(ch, ["status_plataforma", "resolvido"])
        rast = await rastreio_do_pedido(session, dev.pedido_bling)
        if rast is not None:
            await session.refresh(rast, ["abrir_chamado"])
        if (
            msg.status in ("registrada", "enviada", "enviando")
            or ch.resolvido
            or ch.status_plataforma == chamados_svc.STATUS_ENCERRADO
            or (rast is not None and rast.abrir_chamado is False)
        ):
            return msg
    reason = reason_para(dev)
    anexos = await anexos_de(session, [d.id for d in linhas])
    fotos = [a for a in anexos if (a.content_type or "").lower() in ML_FOTO_TIPOS]
    if plat == PLAT_ML and reason in REASONS_DO_PACOTE:
        fotos = []
    if plat in (PLAT_TIKTOK, PLAT_SHOPEE):
        fotos = [a for a in fotos if (a.content_type or "").lower() in FOTO_TIPOS_IMAGEM]
    # O link do vídeo pode estar em outra linha do kit ou na coluna Vídeo do
    # Acompanhamento: vai no texto de qualquer jeito.
    link = await _link_video(session, dev, linhas)
    # Só o vídeo, nenhuma foto: o cartão (QR + link + etiqueta) vai como a foto —
    # as APIs exigem imagem e não aceitam vídeo. Não em "Danificado" (a prova é a
    # foto do dano, o vídeo da expedição não substitui) nem no motivo "do pacote"
    # do ML (sem anexo).
    fotos_reais = [a for a in fotos if not _e_cartao_video(a)]
    cartao = None
    # Vinicius 21/09: "Não recebido" na Shopee só sabe se o cartão cabe DEPOIS de ler o
    # caso — só reembolso (alegação do comprador sobre a IDA) = o vídeo é a prova;
    # pacote de VOLTA = o vídeo não prova nada e o cartão (QR pro "Link envio") ia
    # parar na disputa. Fica pro `_disparar_shopee` gerar (ou apagar) o cartão pelo
    # detalhe; aqui só vai o link.
    cartao_shopee = ""
    if not fotos_reais:
        # Danificado pede a foto do dano; sem devolução não existe foto — o cartão do
        # vídeo da embalagem é a prova (a TikTok com pacote continua pedindo foto real).
        cabe_cartao = bool(link) and (not exige_foto(dev) or _sem_devolucao(dev)) and not (
            plat == PLAT_ML and reason in REASONS_DO_PACOTE
        )
        if cabe_cartao and plat == PLAT_SHOPEE and _motivo(dev) == MOTIVO_NAO_RECEBIDO:
            cartao_shopee, fotos = link, []  # cartão persistido fica pra reusar/apagar lá
        elif cabe_cartao:
            cartao = await _cartao_do_video(session, dev, anexos, link)
            fotos = [cartao]
        else:
            for a in fotos:  # cartão órfão (link apagado / motivo trocado)
                await session.delete(a)
            fotos = []
    if plat == PLAT_ML:
        reason = _reason_ml(dev, fotos)
    msg.texto = (texto_override or "").strip() or chamados_cobranca.com_o_valor(
        ch,
        texto_padrao(
            dev, reason, fotos=len(fotos_reais), link_envio=link or None,
            cartao_video=cartao is not None, linhas=linhas,
            link_abertura=link_abertura_do_pedido(dev, linhas) or None,
            # 17/11/2026: o disparo que fica pendente/falha deixa este texto na tela.
            so_reembolso=_so_reembolso(
                plat, dev, await rastreio_do_pedido(session, dev.pedido_bling)
            ),
        ),
    )
    referencia = detalhe = None
    try:
        if plat == PLAT_ML:
            referencia, detalhe = await _disparar_ml(session, ch, dev, fotos, msg.texto)
        elif plat == PLAT_TIKTOK:
            referencia, detalhe = await _disparar_tiktok(
                session, ch, dev, fotos, msg.texto, msg=msg,
                texto_operador=(texto_override or "").strip() or None,
            )
        elif plat == PLAT_SHOPEE:
            referencia, detalhe = await _disparar_shopee(
                session, ch, dev, fotos, msg.texto, msg=msg,
                texto_operador=(texto_override or "").strip() or None,
                cartao_link=cartao_shopee, anexos=anexos, linhas=linhas, link_video=link,
            )
        else:
            raise chamados_svc.ChamadoError("plataforma_sem_api")
    except _PendenteError as p:
        criada = msg.created_at
        if (
            plat == PLAT_ML
            and p.code == "devolucao_sem_claim"
            and criada is not None
            and agora - criada > ML_FORMULARIO_APOS
        ):
            return _encaminhar_formulario_ml(
                session, ch, msg,
                "Não há reclamação aberta pelo comprador nesta venda para registrar a contestação. "
                "Pedimos a análise do caso por aqui.",
            )
        msg.status = "pendente"
        msg.erro = p.code
        if criada is not None and agora - criada > PRAZO_PENDENTE:
            msg.status = "falhou"
            msg.erro = "devolucao_prazo_esgotado"
        return msg
    except _RoboError as r:
        return _encaminhar_robo(session, ch, msg, fotos, r.texto, r.nota)
    except _MlEncerradaError as e:
        # Eduardo 16/09: "reclamação encerrada depende — vai ter casos que não vai
        # compensar continuar". Só vai pro formulário se decidiu contra nós E o
        # dinheiro saiu da loja; coberto pelo ML (a loja ficou com o valor) não compensa.
        if _ml_decidido_contra_nos(e.claim):
            pag = await _pagamento_ml(session, ch)
            if pag.get("sem_prejuizo"):
                session.add(
                    chamados_svc.registrar_sistema(
                        ch,
                        "Reclamação encerrada, mas SEM PREJUÍZO: "
                        + (pag.get("resumo") or "o ML cobriu e a loja ficou com o valor")
                        + " — não compensa abrir chamado.",
                    )
                )
                msg.status = "falhou"
                msg.erro = "ml_claim_encerrada_sem_prejuizo"
                return msg
            return _encaminhar_formulario_ml(
                session, ch, msg,
                _texto_ml_encerrada(e.claim).replace(" Nada mais a abrir pela API.", "")
                + " — sem análise da nossa parte. Pedimos a revisão do caso.",
            )
        msg.status = "falhou"
        msg.erro = e.code
        return msg
    except chamados_svc.ChamadoError as e:
        msg.status = "falhou"
        msg.erro = e.code
        return msg
    except Exception as e:  # noqa: BLE001 — erro cru da API da plataforma
        msg.status = "falhou"
        msg.erro = str(e)[:300]
        logger.warning(
            "chamado_devolucao_falhou",
            chamado_id=str(ch.id),
            devolution_id=str(dev.id),
            plataforma=plat,
            err=msg.erro,
        )
        return msg

    msg.status = "enviada"
    msg.erro = None
    msg.enviada_at = agora
    msg.canal = "api"
    ch.chamado = referencia
    ch.canal = "api"  # no ML, o cron fecha sozinho quando o claim encerrar
    for a in fotos:
        session.add(
            ChamadoAnexo(
                chamado_id=ch.id,
                mensagem_id=msg.id,
                filename=a.filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                blob=a.blob,
                created_by=a.created_by,
            )
        )
    nome_plat = {PLAT_ML: "Mercado Livre", PLAT_TIKTOK: "TikTok Shop", PLAT_SHOPEE: "Shopee"}.get(
        plat, plat or "plataforma"
    )
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            f"Chamado aberto na {nome_plat} — contestação da devolução: {detalhe} "
            f"({len(fotos)} foto(s)); referência {referencia}",
        )
    )
    logger.info(
        "chamado_devolucao_aberto",
        chamado_id=str(ch.id),
        plataforma=plat,
        referencia=referencia,
        motivo=detalhe,
        fotos=len(fotos),
    )
    return msg


async def _replica_tiktok_reembolso(
    session: AsyncSession, ch: Chamado, msg: ChamadoMensagem
) -> bool:
    """Réplica num chamado TikTok cujo SÓ REEMBOLSO espera a nossa resposta → recusa na
    TikTok com o texto digitado (+ link do vídeo, se faltou) e as fotos da réplica — sem
    foto na réplica, vão as do lançamento. False = nenhum caso esperando a nossa resposta
    (a réplica fica só no histórico, como antes).

    Vinicius 23/09 (293798): o suporte da TikTok reabriu o caso depois da nossa recusa e a
    réplica do Cairo ficou "registrada — sem API"; a resposta só saiu porque ele entrou
    no Seller Center 25 min antes do prazo. Na disputa não há API, mas no pedido de
    reembolso esperando a loja há — é a mesma recusa que o lançamento faz."""
    dev = await _dev_de_chamado(session, ch)
    if dev is None:
        return False
    client = await _tiktok_client_para(session, ch, dev)
    casos = await _casos_tiktok(client, dev)
    esperando = [c for c in casos if tiktok_reembolso.espera_nossa_recusa(c)]
    if not esperando:
        return False
    atual = (ch.chamado or "").strip()
    caso = next((c for c in esperando if str(c.get("return_id") or "") == atual), None) or max(
        esperando, key=lambda c: int(c.get("update_time") or 0)
    )
    rid = str(caso.get("return_id") or "").strip()
    motivo = tiktok_reembolso._motivo_recusa(await client.get_reject_reasons(rid))
    if not motivo:
        raise chamados_svc.ChamadoError("tiktok_motivo_indisponivel")
    linhas = await _linhas_do_pedido(session, dev)
    video = await _link_video(session, dev, linhas)
    anexos_replica = (
        await session.execute(
            select(ChamadoAnexo)
            .where(ChamadoAnexo.mensagem_id == msg.id)
            .order_by(ChamadoAnexo.created_at)
        )
    ).scalars().all()
    if anexos_replica:
        images = await tiktok_reembolso.subir_fotos_chamado(client, list(anexos_replica))
    else:
        fotos = [
            a for a in await anexos_de(session, [d.id for d in linhas])
            if (a.content_type or "").lower() in FOTO_TIPOS_IMAGEM
        ]
        images = await _subir_fotos_tiktok(session, client, fotos)
    digitado = msg.texto or ""
    enviado = await tiktok_reembolso.recusar_reembolso(
        client, rid, motivo=motivo,
        texto=tiktok_reembolso.caber_com_link(digitado, video or None),
        curto=tiktok_reembolso.caber_com_link(
            digitado, video or None, tiktok_reembolso.COMENTARIO_CURTO_BYTES
        ),
        images=images,
        chave=str(uuid5(_NS_TIKTOK, f"{ch.id}:{rid}:{msg.id}")),
    )
    ch.chamado = rid
    msg.texto = enviado  # o histórico mostra o que a TikTok recebeu
    msg.status = "enviada"
    msg.erro = None
    msg.enviada_at = datetime.now(UTC)
    ajuste = ""
    if enviado != " ".join(digitado.split()):
        ajuste = (
            _TEXTO_CURTO
            if tiktok_reembolso._bytes(enviado) <= tiktok_reembolso.COMENTARIO_CURTO_BYTES
            else ", texto ajustado ao limite da TikTok / link do vídeo incluído"
        )
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            f"{tiktok_reembolso.MARCA_AUTO} pela réplica de {msg.autor_nome or 'operador'}"
            f" (caso {rid}, motivo {motivo}, {len(images)} foto(s){ajuste}).",
        )
    )
    return True


async def _dev_de_chamado(session: AsyncSession, ch: Chamado) -> Devolution | None:
    if not ch.origem_ref:
        return None
    try:
        return await session.get(Devolution, UUID(str(ch.origem_ref)))
    except ValueError:
        return None


async def replicar_devolucao(
    session: AsyncSession, ch: Chamado, msg: ChamadoMensagem
) -> ChamadoMensagem:
    """Réplica MANUAL num chamado de devolução de Shopee/TikTok (canal api).

    Essas plataformas não têm API de mensagem dentro da disputa (o ML tem, na
    mediação). Então: se a abertura ainda NÃO saiu (pendente/falhou), a réplica
    vira uma nova tentativa de abertura com o texto digitado; se a abertura já
    saiu, a réplica fica só no histórico (`registrada`) e o operador responde
    pelo Seller Center. Antes (06/09) tudo virava `falhou — chamado_nao_ml`."""
    abertura = await mensagem_abertura(session, ch)
    if abertura is not None and abertura.status == "enviada":
        if plataforma_de(ch.plataforma) == PLAT_TIKTOK:
            try:
                if await _replica_tiktok_reembolso(session, ch, msg):
                    return msg
            except chamados_svc.ChamadoError as e:
                msg.status = "falhou"
                msg.erro = e.code
                return msg
            except Exception as e:  # noqa: BLE001 — erro cru da API da TikTok
                msg.status = "falhou"
                msg.erro = str(e)[:300]
                logger.warning("chamado_replica_tiktok_falhou", chamado_id=str(ch.id), err=msg.erro)
                return msg
        msg.status = "registrada"
        msg.erro = "plataforma_sem_api_replica"
        return msg
    dev = None
    if ch.origem_ref:
        try:
            dev = await session.get(Devolution, UUID(str(ch.origem_ref)))
        except ValueError:
            dev = None
    if dev is None:
        msg.status = "falhou"
        msg.erro = "devolucao_nao_encontrada"
        return msg
    r = await disparar(session, ch, dev, texto_override=msg.texto)
    st = (r.status if r is not None else "falhou") or "falhou"
    if st == "enviada":
        msg.status = "enviada"
        msg.erro = None
        msg.enviada_at = datetime.now(UTC)
    else:
        msg.status = st
        msg.erro = r.erro if r is not None else "devolucao_nao_encontrada"
    return msg


async def disparar_por_id(session: AsyncSession, chamado_id: UUID) -> ChamadoMensagem | None:
    ch = await session.get(Chamado, chamado_id)
    if ch is None or ch.origem != "devolucao":
        return None
    dev = None
    if ch.origem_ref:
        try:
            dev = await session.get(Devolution, UUID(str(ch.origem_ref)))
        except ValueError:
            dev = None
    if dev is None:
        msg = await mensagem_abertura(session, ch)
        if msg is not None and msg.status != "enviada":
            msg.status = "falhou"
            msg.erro = "devolucao_nao_encontrada"
        return msg
    return await disparar(session, ch, dev)


async def agendar_disparo(session: AsyncSession, ch: Chamado, dev: Devolution) -> None:
    """Depois do commit do router: manda o disparo pro worker (a conversa com
    a plataforma — upload de foto — pode demorar). Sem Redis (teste / fila
    fora), roda inline na sessão dada e commita."""
    if ENFILEIRAR:
        try:
            from app.worker_pool import get_arq_pool

            pool = await get_arq_pool()
            # _job_id fixo por chamado: create + upload de foto no mesmo segundo
            # enfileiravam DOIS disparos que corriam em paralelo (visto 07/09:
            # um "sem foto" e o outro mandou a disputa sem evidência).
            job = await pool.enqueue_job(
                "chamado_devolucao_disparar",
                str(ch.id),
                _job_id=f"chamado_devolucao_disparar:{ch.id}",
                _defer_by=JANELA_FOTOS,
            )
            if job is None:
                # 17/09 (292317): o id fixo já existia (disparo do create rodando, ou
                # o resultado dele guardado por 1 h) e o disparo das FOTOS, que
                # chegaram 7 s depois, era descartado em silêncio — o chamado ficou
                # "aguardando foto" com 5 fotos anexadas. Reagenda um disparo ADIADO
                # (uma vaga a cada 10 s por chamado); o lock do job no worker garante
                # que dois disparos do mesmo chamado nunca rodam juntos.
                await pool.enqueue_job(
                    "chamado_devolucao_disparar",
                    str(ch.id),
                    _job_id=(
                        f"chamado_devolucao_disparar:{ch.id}:"
                        f"{int(datetime.now(UTC).timestamp()) // 10}"
                    ),
                    _defer_by=DISPARO_ADIADO,
                )
            return
        except Exception as e:  # noqa: BLE001 — fila indisponível → inline
            logger.warning(
                "chamado_devolucao_enqueue_falhou", chamado_id=str(ch.id), err=str(e)[:200]
            )
    await disparar(session, ch, dev)
    await session.commit()


async def processar_pendentes(
    session: AsyncSession, *, agora: datetime | None = None
) -> dict:
    """Cron (de hora em hora): retenta as aberturas `pendente` (plataforma
    ainda não liberou, foto que chegou depois). Chamado Encerrado (19/09: a
    plataforma já decidiu, falta a pessoa concluir) fica de fora como o
    resolvido — abrir contestação num caso decidido não faz sentido.

    Uma abertura por vez, com commit por linha (26/10, caso 300978): a lixeira
    da aba Devoluções agora apaga o chamado automático da última linha, e um
    lote com commit só no fim perdia TUDO (inclusive o "enviada" de uma
    contestação que já tinha saído na plataforma) quando um chamado do lote
    sumia no meio. Cada linha pega o mesmo lock do disparo do worker e relê a
    abertura travada (SKIP LOCKED): chamado em exclusão/sendo disparado fica
    para a próxima hora; abertura que sumiu é pulada, não vira "falhou"."""
    rows = (
        await session.execute(
            select(ChamadoMensagem.id, Chamado.id)
            .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
            .where(
                ChamadoMensagem.tipo == TIPO_ABERTURA,
                ChamadoMensagem.status == "pendente",
                ChamadoMensagem.canal != "robo",  # tarefa do robô do formulário
                Chamado.origem == "devolucao",
                Chamado.resolvido.is_(False),
                chamados_svc.NAO_ENCERRADO_SQL,
            )
            .order_by(ChamadoMensagem.created_at)
        )
    ).all()
    abertos = pendentes = falhas = 0
    for msg_id, ch_id in rows:
        try:
            livre = (
                await session.execute(
                    text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"),
                    {"k": f"chamado_devolucao_disparar:{ch_id}"},
                )
            ).scalar()
            msg = None
            if livre:
                msg = (
                    await session.execute(
                        select(ChamadoMensagem)
                        .where(
                            ChamadoMensagem.id == msg_id,
                            ChamadoMensagem.status == "pendente",
                        )
                        .with_for_update(skip_locked=True)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
            ch = await session.get(Chamado, ch_id) if msg is not None else None
            if ch is None:
                # Disparo/exclusão com ele agora, ou já saiu da fila: próxima hora.
                await session.commit()
                continue
            dev = None
            if ch.origem_ref:
                dev = await session.get(Devolution, UUID(str(ch.origem_ref)))
            if dev is None:
                msg.status = "falhou"
                msg.erro = "devolucao_nao_encontrada"
                falhas += 1
                await session.commit()
                continue
            r = await disparar(session, ch, dev, agora=agora)
            await session.commit()
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            falhas += 1
            logger.warning(
                "chamado_devolucao_pendente_erro", chamado_id=str(ch_id), err=str(e)[:200]
            )
            continue
        st = (r.status if r is not None else msg.status) or ""
        if st == "enviada":
            abertos += 1
        elif st == "pendente":
            pendentes += 1
        else:
            falhas += 1
    return {"verificados": len(rows), "abertos": abertos, "pendentes": pendentes, "falhas": falhas}
