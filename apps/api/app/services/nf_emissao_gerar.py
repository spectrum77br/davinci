"""Adaptador de banco da emissão (Fase 3a) — lê os pedidos do Bling principal
já sincronizados no davinci (`bling_orders`), resolve a regra do FATURADOR da
loja (`store_info.nf_faturador_id` → `nf_faturador`), transforma pelos motores
puros (`nf_emissao`) e monta o arquivo de importação avulsa (`nf_relatorio`).

É a cola entre o davinci e os núcleos puros — a única parte que toca o banco.
Um pedido sem faturador atribuído (ou sem itens) é PULADO com um motivo, e o
chamador (endpoint) decide o que reportar.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.security.cipher import decrypt_json, encrypt_json
from app.models import Integration, IntegrationPlatform, NfEtiqueta, NfFaturador
from app.services import (
    nf_catalogo,
    nf_emissao,
    nf_relatorio,
    nf_upseller,
)
from app.services.marketplaces.bling import BlingClient, bling_e_o_erp
from app.services.nf_emissao import ItemPedido
from app.services.nf_relatorio import PedidoInfo
from app.services.produto_regras import algum_produto_com_duimp, duimp_padrao_dos_produtos

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema
_BRT = ZoneInfo("America/Sao_Paulo")

# Todas as linhas (itens) dos pedidos pedidos, com o faturador da loja. Uma
# linha da bling_orders = um item; o cabeçalho (destinatário/data) se repete.
_ITENS_SQL = text(
    f"""
    SELECT
        bo.numero              AS numero,
        bo.data                AS data,
        bo.item_index          AS item_index,
        bo.item_codigo         AS sku,
        bo.item_descricao      AS nome,
        bo.item_quantidade     AS quantidade,
        bo.itemvalor           AS valor_unitario,
        bo.total               AS pedido_total,
        bo.custofrete          AS pedido_frete,
        bo.categoria_nome      AS categoria,
        bo.bling_id            AS bling_id,
        bo.numeroloja          AS numeroloja,
        bo.documento_destinatario AS documento,
        bo.nome_destinatario   AS nome_destinatario,
        bo.cep_destino         AS cep_destino,
        bo.endereco_destino    AS endereco_destino,
        bo.numero_destino      AS numero_destino,
        bo.complemento_destino AS complemento_destino,
        bo.bairro_destino      AS bairro_destino,
        bo.cidade_destino      AS cidade_destino,
        bo.uf_destino          AS uf_destino,
        si.nf_faturador_id     AS nf_faturador_id,
        si.nf_faturador_por_tipo AS nf_faturador_por_tipo,
        si.nf_etiqueta_id      AS nf_etiqueta_id,
        si.account_name        AS conta,
        si.platform            AS plataforma
    FROM "{_SCHEMA}".bling_orders bo
    JOIN "{_SCHEMA}".store_info si ON si.bling_store_id::text = bo.loja
    WHERE bo.numero = ANY(:numeros)
      AND bo.situacao IS DISTINCT FROM 'excluido'
    ORDER BY bo.numero, bo.item_index
    """
)


@dataclass(frozen=True)
class PedidoPulado:
    numero: str
    motivo: str


@dataclass(frozen=True)
class ResultadoGeracao:
    csv: bytes
    pedidos_ok: list[str]
    pulados: list[PedidoPulado]
    # Pedidos que SAEM, mas com aviso (não trava nada), num campo só: M-278, item
    # sem NCM no produto (faturador com "NCM do produto", services/nf_ncm: saiu
    # com o NCM padrão); M-284, item 8, a DUIMP não coube inteira na observação
    # (ver LIMITE_OBSERVACAO). Um por pedido e motivo, na ordem dos pedidos
    # (`_avisos`). Quem chama leva junto com os pulados, no mesmo formato
    # {numero, motivo}.
    avisos: list[PedidoPulado] = field(default_factory=list)


@dataclass(frozen=True)
class BlocoFaturador:
    """Um comando de importação: os pedidos de UM faturador + a planilha
    congelada (CSV do Bling ou XLSX do Upseller, conforme o modo)."""

    faturador_id: UUID
    numeros: list[str]
    planilha: bytes
    nome_arquivo: str


@dataclass(frozen=True)
class ResultadoPorFaturador:
    blocos: list[BlocoFaturador]
    pulados: list[PedidoPulado]
    # M-278 e M-284, item 8: como em `ResultadoGeracao.avisos`.
    avisos: list[PedidoPulado] = field(default_factory=list)


def _dec(v: object) -> Decimal:
    if isinstance(v, Decimal):
        return v
    if v is None:
        return Decimal(0)
    return Decimal(str(v))


def _clean(v: object) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


# A SEFAZ exige bairro (xBairro) com 2 a 60 caracteres — Upseller e Bling recusam a NF fora
# disso. A própria base dos Correios tem CEP com bairro "X": 14870690 (Av. Prudêncio Ortiz,
# Jaboticabal/SP), pedido 298351 em 21/09 — o Upseller devolveu "O comprimento do conteúdo de
# [Bairro] não atende aos requisitos da SEFAZ, precisa estar dentro de 2 e 60 caracteres".
BAIRRO_SEM_NOME = "Nao Informado"


def _bairro_sefaz(v: object) -> str:
    """Bairro que a SEFAZ aceita: vazio ou 1 letra vira "Nao Informado"; acima de 60, corta."""
    s = _clean(v) or ""
    if len(s) < 2:
        return BAIRRO_SEM_NOME
    return s[:60].rstrip()


async def _bling_client_opt(session: AsyncSession) -> BlingClient | None:
    """Cliente Bling BEST-EFFORT pra enriquecer o destinatário do pedido.
    Devolve None quando não há integração Bling (ou em qualquer erro) — a
    geração segue com o que a `bling_orders` já tem (sem quebrar)."""
    try:
        integ = (
            await session.execute(
                select(Integration)
                .where(Integration.platform == IntegrationPlatform.BLING)
                .limit(1)
            )
        ).scalar_one_or_none()
    except Exception:  # noqa: BLE001
        return None
    if integ is None:
        return None
    creds = decrypt_json(integ.credentials)

    async def _persist(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.flush()

    return BlingClient(creds, on_token_refresh=_persist, integration_id=integ.id)


def _extrair_destinatario(order: dict) -> dict:
    """Campos de destinatário do pedido do Bling (`contato` + `transporte.
    etiqueta`) pra completar o que a `bling_orders` não guarda (endereço/UF/CEP,
    tipo de pessoa). Chaves ausentes/vazias saem como None e NÃO sobrescrevem."""
    contato = order.get("contato") or {}
    transporte = order.get("transporte") or {}
    etiqueta = transporte.get("etiqueta") or {}
    return {
        "documento": _clean(contato.get("numeroDocumento")),
        "tipo_pessoa": _clean(contato.get("tipoPessoa")),
        # Nome do Comprador tem que vir da MESMA fonte do CPF (contato) — a
        # etiqueta guarda quem RECEBE (pode ser outra pessoa, ex. Amazon) e
        # pareado com o CPF do contato geraria NF com nome que não bate.
        "nome_destinatario": _clean(contato.get("nome")) or _clean(etiqueta.get("nome")),
        "endereco_destino": _clean(etiqueta.get("endereco")),
        "numero_destino": _clean(etiqueta.get("numero")),
        "complemento_destino": _clean(etiqueta.get("complemento")),
        "bairro_destino": _clean(etiqueta.get("bairro")),
        "cidade_destino": _clean(etiqueta.get("municipio")),
        "uf_destino": _clean(etiqueta.get("uf")),
        "cep_destino": _clean(etiqueta.get("cep")),
    }


# M-1008 (Prévia 177, Fase 1, item 4): o comprador e o endereço que o DaVinci guarda (o ERP
# próprio, pela venda achada pelo número da plataforma, a `numeroloja`). Até a troca (BLING_API_BASE
# vazio, `bling_e_o_erp()` falso) a nota sai IGUAL à de hoje e NÃO espera o ERP: o DaVinci só é
# comparado depois, em segundo plano, e a diferença vai ao log, sem valores. Depois da troca, o
# DaVinci vem primeiro, em dois blocos inteiros (a nota espera a leitura, no máximo 5 s).
_ROTA_COMPRADOR = "/api/erp-local/store-sales/comprador-por-numero"
_TEMPO_COMPRADOR = 5.0  # segundos: a leitura nunca segura a nota mais que isso
_LOTE_COMPRADOR = 200  # o ERP lê até 200 vendas por chamada (store_sales_docs.MAX_NUMBERS)
# As comparações de hoje em andamento (o asyncio só guarda referência fraca da tarefa).
_EM_SEGUNDO_PLANO: set[asyncio.Task] = set()
_CAMPOS_DOS_BLOCOS = (
    "documento", "nome_destinatario", "tipo_pessoa", "endereco_destino", "numero_destino",
    "complemento_destino", "bairro_destino", "cidade_destino", "uf_destino", "cep_destino",
)


def _chave_davinci(numeroloja: object, plataforma: object) -> tuple[str, str]:
    """A venda do pedido no ERP: o número da plataforma e o código da plataforma (o canal do ERP
    usa os mesmos códigos de store_info.platform: ml, shopee, amazon, tiktok, temu…)."""
    return (_clean(numeroloja) or "", (_clean(plataforma) or "").lower())


def _blocos_do_davinci(venda: object, plataforma: object) -> dict[str, dict[str, str | None]]:
    """A leitura do ERP de uma venda nos campos do PedidoInfo, em dois blocos que só valem
    inteiros: "comprador" (documento, nome e tipo de pessoa) e "endereco". Leitura incompleta
    (ready falso), venda em mais de uma conta, venda de OUTRA plataforma (o canal do ERP diferente
    da plataforma do pedido: o mesmo número em duas plataformas) ou valor escondido pela loja ("*")
    não entram."""
    if not isinstance(venda, dict) or venda.get("state") != "found" or not venda.get("ready"):
        return {}
    canal = str(venda.get("channel") or "").strip().lower()
    if not canal or canal != (_clean(plataforma) or "").lower():
        return {}
    comprador = venda.get("buyer") if isinstance(venda.get("buyer"), dict) else {}
    entrega = venda.get("recipient") if isinstance(venda.get("recipient"), dict) else {}
    blocos: dict[str, dict[str, str | None]] = {}
    documento = re.sub(r"\D", "", str(comprador.get("document") or ""))
    nome = _clean(comprador.get("name"))
    if (
        len(documento) in (11, 14)
        and nome
        and not any("*" in str(comprador.get(k) or "") for k in ("document", "name"))
    ):
        blocos["comprador"] = {
            "documento": documento,
            "nome_destinatario": nome,
            "tipo_pessoa": "F" if len(documento) == 11 else "J",
        }
    endereco = {
        "endereco_destino": _clean(entrega.get("street")),
        "numero_destino": _clean(entrega.get("number")),
        "complemento_destino": _clean(entrega.get("complement")),
        "bairro_destino": _bairro_sefaz(entrega.get("district")),
        "cidade_destino": _clean(entrega.get("city")),
        "uf_destino": _clean(entrega.get("state")),
        "cep_destino": re.sub(r"\D", "", str(entrega.get("postal_code") or "")) or None,
    }
    campos_entrega = ("street", "number", "complement", "district", "city", "state", "postal_code")
    obrigatorios = ("endereco_destino", "cidade_destino", "uf_destino", "cep_destino")
    if all(endereco[k] for k in obrigatorios) and not any(
        "*" in str(entrega.get(k) or "") for k in campos_entrega
    ):
        blocos["endereco"] = endereco
    return blocos


async def _comprador_davinci(pedidos: Iterable[tuple[object, object]]) -> dict[tuple, dict]:
    """Uma leitura por lote do comprador e do endereço que o DaVinci guarda, pelo número da
    plataforma: `pedidos` são pares (numeroloja, plataforma) → {`_chave_davinci`: blocos
    (`_blocos_do_davinci`)}. No máximo `_TEMPO_COMPRADOR` segundos. ERP fora, erro, recusa ou
    demora = dicionário vazio (a nota segue como hoje). O log leva só contagens, nunca CPF, nome
    ou endereço."""
    chaves = {c for c in (_chave_davinci(n, p) for n, p in pedidos) if c[0]}
    numeros = sorted({n for n, _ in chaves})
    if not numeros:
        return {}
    try:
        from app.services import pedidos_consulta

        vendas: dict = {}
        async with asyncio.timeout(_TEMPO_COMPRADOR):
            for i in range(0, len(numeros), _LOTE_COMPRADOR):
                resposta = await pedidos_consulta._postar(
                    _ROTA_COMPRADOR,
                    {"numbers": numeros[i : i + _LOTE_COMPRADOR]},
                    timeout=_TEMPO_COMPRADOR,
                )
                parte = resposta.get("sales")
                if isinstance(parte, dict):
                    vendas.update(parte)
        lidos = {c: b for c in chaves if (b := _blocos_do_davinci(vendas.get(c[0]), c[1]))}
    except Exception as e:  # noqa: BLE001 - a comparação nunca derruba a nota
        logger.warning("nf_comprador_davinci_fora", pedidos=len(numeros), erro=type(e).__name__)
        return {}
    logger.info(
        "nf_comprador_davinci",
        pedidos=len(chaves),
        com_comprador=sum("comprador" in b for b in lidos.values()),
        com_endereco=sum("endereco" in b for b in lidos.values()),
    )
    return lidos


def _igual(campo: str, a: object, b: object) -> bool:
    """Mesmo valor para a comparação: CPF/CNPJ e CEP só pelos números; o resto sem acento, sem
    caixa e sem espaço repetido."""
    if campo in ("documento", "cep_destino"):
        return re.sub(r"\D", "", str(a or "")) == re.sub(r"\D", "", str(b or ""))

    def norm(v: object) -> str:
        t = unicodedata.normalize("NFKD", str(v or ""))
        return " ".join("".join(c for c in t if not unicodedata.combining(c)).casefold().split())

    return norm(a) == norm(b)


def _divergentes(campos: dict, davinci: dict[str, dict[str, str | None]]) -> list[str]:
    """O nome dos campos em que o DaVinci difere do que a nota leva (nunca os valores)."""
    return [
        k for bloco in davinci.values() for k, v in bloco.items() if not _igual(k, campos.get(k), v)
    ]


async def _comparar_destinatarios(itens: list[tuple[tuple[str, str], dict]]) -> None:
    """Hoje (chave desligada), DEPOIS de montar a nota: o comprador e o endereço que ela leva ×
    os do DaVinci, por pedido. Só log ("nf_destinatario_divergente", com o nome dos campos); o erro
    também só vai ao log."""
    try:
        davinci = await _comprador_davinci(chave for chave, _ in itens)
        for chave, campos in itens:
            blocos = davinci.get(chave)
            if blocos and (diferentes := _divergentes(campos, blocos)):
                logger.info(
                    "nf_destinatario_divergente", numero=campos.get("numero"), campos=diferentes
                )
    except Exception as e:  # noqa: BLE001 - a comparação nunca chega à nota
        logger.warning("nf_destinatario_davinci_falhou", erro=type(e).__name__)


def _comparar_em_segundo_plano(itens: list[tuple[tuple[str, str], dict]]) -> None:
    """Põe a comparação de hoje para rodar sem a nota esperar (asyncio.create_task)."""
    if not itens:
        return
    try:
        tarefa = asyncio.get_running_loop().create_task(_comparar_destinatarios(itens))
        _EM_SEGUNDO_PLANO.add(tarefa)
        tarefa.add_done_callback(_EM_SEGUNDO_PLANO.discard)
    except Exception as e:  # noqa: BLE001
        logger.warning("nf_destinatario_davinci_falhou", erro=type(e).__name__)


async def _montar_info(
    client: BlingClient | None,
    base: dict,
    bling_id: object,
    davinci: dict[str, dict[str, str | None]] | None = None,
) -> PedidoInfo:
    """Monta o PedidoInfo do cabeçalho e, quando há cliente Bling + bling_id,
    ENRIQUECE o destinatário (só preenche campos vazios, nunca apaga).

    M-1008: `davinci` são os blocos do comprador e do endereço que o DaVinci guarda
    (`_comprador_davinci`), só com `bling_e_o_erp()` verdadeiro (depois da troca): cada bloco que
    o DaVinci tem vem por cima, inteiro; o bloco que falta fica com o get_order e a bling_orders.
    Hoje (falso) a montagem nem lê o DaVinci (`_comparar_em_segundo_plano`, depois da nota); se
    receber os blocos, a nota sai igual e a diferença só vai ao log."""
    campos = dict(base)
    if client is not None and bling_id is not None:
        try:
            order = await client.get_order(int(bling_id))
            for k, v in _extrair_destinatario(order).items():
                if v:
                    campos[k] = v
        except Exception as e:  # noqa: BLE001
            logger.warning("nf_enriquecer_falhou", bling_id=bling_id, err=str(e))
    if davinci:
        try:
            if bling_e_o_erp():
                for bloco in ("comprador", "endereco"):
                    campos.update(davinci.get(bloco) or {})
            elif diferentes := _divergentes(campos, davinci):
                    logger.info(
                        "nf_destinatario_divergente", numero=campos.get("numero"), campos=diferentes
                    )
        except Exception as e:  # noqa: BLE001 - a comparação nunca derruba a nota
            logger.warning("nf_destinatario_davinci_falhou", erro=type(e).__name__)
    return PedidoInfo(**campos)


# Nome (com a família M1..P6/ME1/ME2) de cada SKU base de mala presente, pra
# derivar o modelo do catálogo automaticamente (sem vínculo manual).
_NOMES_BASE_SQL = text(
    f"""
    SELECT DISTINCT ON (split_part(sku, '.', 1))
        split_part(sku, '.', 1) AS base,
        name                    AS nome
    FROM "{_SCHEMA}".products
    WHERE split_part(sku, '.', 1) = ANY(:bases)
      AND name IS NOT NULL
    ORDER BY split_part(sku, '.', 1)
    """
)


async def _modelos_por_base(session: AsyncSession, bases: set[str]) -> dict[str, str]:
    """Mapa base do SKU (ex. `b001`) → modelo do catálogo (`abs`), derivado do
    nome do produto. Bases sem família conhecida ficam de fora."""
    if not bases:
        return {}
    rows = (
        await session.execute(_NOMES_BASE_SQL, {"bases": list(bases)})
    ).mappings().all()
    out: dict[str, str] = {}
    for r in rows:
        modelo = nf_catalogo.modelo_do_nome(r["nome"])
        if modelo:
            out[r["base"]] = modelo
    return out


# DUIMP por SKU do produto importado, digitada à mão na tela Importação. O
# campo já guarda a frase inteira ("produto importado pela duimp 26BR..."), e o
# SKU é gravado COM sufixo (b001.20, uaf001m1.220) — casa direto com o do pedido.
_DUIMP_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(trim(sku)))
        lower(trim(sku)) AS sku,
        trim(duimp)      AS duimp
    FROM "{_SCHEMA}".import_products
    WHERE lower(trim(sku)) = ANY(:skus)
      AND duimp IS NOT NULL
      AND trim(duimp) <> ''
    ORDER BY lower(trim(sku)), updated_at DESC
    """
)


# 14/09 (Eduardo: "a DUIMP tem que ir para todas as etiquetas"): o pedido traz
# o SKU do KIT ("b002.12.18", "b036.10.12.20.24") ou sem tamanho ("b006"), mas a
# tela Importação cadastra a DUIMP por tamanho ("b002.12", "b002.18") — o casamento
# exato falhava e a etiqueta/observação saía sem DUIMP. Fallback: mesmo CÓDIGO-BASE
# (antes do 1º ponto) com DUIMP cadastrada, a mais recente.
_DUIMP_BASE_SQL = text(
    f"""
    SELECT DISTINCT ON (split_part(lower(trim(sku)), '.', 1))
        split_part(lower(trim(sku)), '.', 1) AS base,
        trim(duimp)                          AS duimp
    FROM "{_SCHEMA}".import_products
    WHERE split_part(lower(trim(sku)), '.', 1) = ANY(:bases)
      AND duimp IS NOT NULL
      AND trim(duimp) <> ''
    ORDER BY split_part(lower(trim(sku)), '.', 1), updated_at DESC
    """
)


async def _duimp_da_importacao(
    session: AsyncSession, skus: set[str]
) -> dict[str, str]:
    """Passos 1 e 2: a DUIMP da tela Importação pelo SKU exato e, pra quem
    sobrar, pelo código-base (kit/sem tamanho). SKU sem DUIMP fica de fora."""
    if not skus:
        return {}
    rows = (
        await session.execute(_DUIMP_SQL, {"skus": sorted(skus)})
    ).mappings().all()
    mapa = {r["sku"]: r["duimp"] for r in rows}
    faltam = {s for s in skus if s not in mapa}
    bases = sorted({s.split(".", 1)[0] for s in faltam if s.split(".", 1)[0]})
    if bases:
        rows_b = (
            await session.execute(_DUIMP_BASE_SQL, {"bases": bases})
        ).mappings().all()
        por_base = {r["base"]: r["duimp"] for r in rows_b}
        for s in faltam:
            d = por_base.get(s.split(".", 1)[0])
            if d:
                mapa[s] = d
    return mapa


async def _duimp_por_sku(
    session: AsyncSession, skus: set[str], regra: RegraDuimp | None = None
) -> dict[str, str]:
    """Mapa SKU (minúsculo) → texto da DUIMP (ou a mensagem do segmento). SKU
    sem nada fica de fora. A regra é a das chaves do servidor (M-277,
    `regra_duimp_em_vigor`, ou a `regra` que o chamador já leu); desligadas
    (como nascem), a de antes, letra por letra (`_duimp_de_hoje`). Serve a nota
    (observação) e a etiqueta (routers/nf._duimp_do_pedido), que juntam os
    itens do pedido com `juntar_itens`. Com a "Só o produto" (M-406), o kit que o
    Bling ainda não mostrou por dentro é `DuimpNaoLidaError`."""
    com_origem = await duimp_com_origem(session, skus, regra or regra_duimp_em_vigor())
    if nao_lidos := {s for s, d in com_origem.items() if d == KIT_NAO_LIDO}:
        raise DuimpNaoLidaError(
            f"a composição do kit {', '.join(sorted(nao_lidos))} ainda não foi lida do Bling"
            " — digite a DUIMP no cadastro do kit",
            skus=nao_lidos,
        )
    return {s: texto for s, (texto, _origem) in com_origem.items()}


# ── M-277 (02/12/2026): DUIMP do produto primeiro ─────────────────────────────
# Dono: "Como o faturador usa essas duas informações [DUIMP e NCM], eles devem
# buscar essas informações dentro do produto." Duas chaves do servidor
# (config.py: NF_DUIMP_PRODUTO_PRIMEIRO e NF_DUIMP_KIT_PELAS_PECAS), DESLIGADAS
# ao publicar e iguais na api e nos workers (o mesmo .env):
#   - desligadas: a regra de antes (`_duimp_de_hoje`), letra por letra;
#   - "Produto primeiro": a DUIMP padrão do próprio produto (no kit, a do
#     próprio kit) vence; sem ela, a regra de antes (Importação, segmento; no
#     kit, peça a peça como antes);
#   - "Kit pelas peças" (só com a 1ª): o kit sem DUIMP própria vai peça a peça
#     (a composição: as peças do código "a+b" ou, sem "+", as do cache
#     `bling_kit_components`, ex. b002.12.18), cada peça pela regra do produto
#     simples (a própria da peça, a Importação, o segmento). Kit que não abre
#     em peças: como na 1ª. Muda a decisão da M-74 (a DUIMP padrão da peça
#     passa a valer no kit). M-284 (02/12/2026, o ok do dono: "se o produto for
#     composto envie a duimp de todos os produtos, se a do [DUIMP] for a mesma,
#     você não repete, mas se for diferente, você vai colocando vírgula e
#     citando quais são"): as DUIMPs das peças num texto só, na ordem da
#     composição, a igual uma vez só (`_chave_duimp`: sem diferenciar
#     maiúscula e espaço, escrita como na 1ª peça) e as diferentes separadas
#     por ", " (`_juntar_pecas`), sem " | "; peça sem DUIMP não deixa vírgula
#     sobrando; nenhuma peça com DUIMP: como na 1ª. No pedido, os itens juntam
#     com " | " como antes, e nenhuma DUIMP sai duas vezes (`juntar_itens`).
# A mesma regra serve a nota, a etiqueta, o cinza do cadastro do produto
# (`duimp_do_cadastro`), o "tem DUIMP" da lista do Estoque
# (`duimp_herdada_da_lista`, onde a da Importação continua sem contar) e a
# conferência "hoje × depois" (services/nf_duimp_conferencia). O texto sai como
# está gravado, venha do produto ou da Importação (só sem os espaços das pontas).
#
# M-406 (03/12/2026; dono: "O faturamento deve consultar essas informações na
# tabela de estoque"): a 3ª chave, "Só o produto" (NF_DUIMP_SO_PRODUTO), também
# DESLIGADA ao publicar. Ligada, a nota, a etiqueta e o cinza do cadastro não
# leem a Importação (`_duimp_so_produto`), a "Produto primeiro" não é consultada
# e a "Kit pelas peças" decide só o separador (`RegraDuimp.com_virgula`). O "tem
# DUIMP" da lista do Estoque segue só as chaves da M-277.
# M-516 (06/12/2026): a "Só o produto" passa a nascer LIGADA (config.py); as duas
# da M-277 seguem desligadas e a regra antiga (`_duimp_de_hoje`) fica aqui, para
# voltar desligando a chave.

ORIGEM_PRODUTO = "Produto"
ORIGEM_KIT = "Kit"
ORIGEM_PECAS = "Peças"
ORIGEM_IMPORTACAO = "Importação"
ORIGEM_SEGMENTO = "Segmento"
SEM_ORIGEM = "—"
KIT_NAO_LIDO = ("", SEM_ORIGEM)  # M-406: sem texto, e não "sem DUIMP" (`_kits_nao_lidos`)


@dataclass(frozen=True)
class RegraDuimp:
    """As duas chaves da M-277 (`kit_pelas_pecas` só vale com `produto_primeiro`) e a da M-406
    (`so_produto`)."""

    produto_primeiro: bool = False
    kit_pelas_pecas: bool = False
    so_produto: bool = False

    @property
    def pelas_pecas(self) -> bool:
        return self.produto_primeiro and self.kit_pelas_pecas

    @property
    def com_virgula(self) -> bool:
        """As DUIMPs das peças do kit separadas por ", " (M-284)? Com a "Só o produto", só a "Kit
        pelas peças" decide; sem ela, as duas da M-277."""
        return self.kit_pelas_pecas if self.so_produto else self.pelas_pecas


REGRA_DE_ANTES = RegraDuimp()
REGRA_PRODUTO_PRIMEIRO = RegraDuimp(produto_primeiro=True)
REGRA_KIT_PELAS_PECAS = RegraDuimp(produto_primeiro=True, kit_pelas_pecas=True)


def regra_duimp_em_vigor() -> RegraDuimp:
    """As chaves como estão no servidor agora (lidas a cada chamada)."""
    s = get_settings()
    return RegraDuimp(
        produto_primeiro=bool(s.nf_duimp_produto_primeiro),
        kit_pelas_pecas=bool(s.nf_duimp_kit_pelas_pecas),
        so_produto=bool(s.nf_duimp_so_produto),
    )


class DuimpNaoLidaError(RuntimeError):
    """M-406, item 5: com a "Só o produto", a DUIMP não pôde ser lida (o erro é a causa), ou nenhum
    produto tem DUIMP. Não é "sem DUIMP": os pedidos que dependem dela (`numeros`) não são emitidos
    nesta passada, sem marca nenhuma, e voltam na seguinte. `skus`: os códigos, quando a falta é só
    deles. O texto é o motivo que a pessoa lê no Enfileirar."""

    def __init__(
        self, motivo: str, numeros: Iterable[str] = (), *, skus: Iterable[str] = ()
    ) -> None:
        super().__init__(motivo)
        self.numeros = frozenset(numeros)
        self.skus = frozenset(skus)


DUIMP_NAO_LIDA = "a DUIMP do produto não pôde ser lida — tente de novo em alguns minutos"


async def duimp_com_origem(
    session: AsyncSession, skus: set[str], regra: RegraDuimp
) -> dict[str, tuple[str, str]]:
    """Mapa SKU → (texto da DUIMP, de onde vem: Produto, Kit, Peças, Importação
    ou Segmento) pela `regra`. SKU sem nada fica de fora. Lê em lote: o número
    de consultas não cresce com a lista."""
    skus = {s for s in skus if s}
    if not skus:
        return {}
    if regra.so_produto:
        return await _duimp_so_produto(session, skus, regra)
    if not regra.produto_primeiro:
        return await _duimp_de_hoje(session, skus)
    proprio = await duimp_padrao_dos_produtos(session, skus)
    return await _duimp_produto_primeiro(session, skus, regra, proprio)


async def _duimp_de_hoje(
    session: AsyncSession, skus: set[str], *, com_proprio: bool = True
) -> dict[str, tuple[str, str]]:
    """A regra de antes da M-277 (a das chaves desligadas), com a origem.

    SKU simples: Importação (SKU exato, código-base), depois a DUIMP padrão do
    próprio produto (M-74, Produtos 2) e, sem ela, o texto do segmento (0488).
    Kit "a+b" que não está inteiro na Importação: PEÇA A PEÇA
    pela mesma ordem — a peça importada leva a DUIMP dela e só a peça sem DUIMP
    leva a DUIMP padrão do KIT (M-74) ou, sem ela, o texto do segmento da peça
    (a categoria de venda); a DUIMP padrão da peça nunca vale no kit, como a
    Margem mín e a Condição especial (pedido M-74: "para kit, usar o valor
    cadastrado no próprio kit e, em branco, o da categoria de venda dele").
    As partes juntam na ordem das peças (revisão de 16/11: antes o kit olhava
    só o código-base da 1ª peça e o resultado mudava com a ordem das peças).

    `com_proprio=False` pula a DUIMP padrão do produto/kit (a "Produto
    primeiro" já a olhou antes; o cinza do cadastro é o que vale com ela em
    branco)."""
    if not skus:
        return {}
    kits = {s for s in skus if "+" in s}
    mapa: dict[str, tuple[str, str]] = {}
    if kits:
        # o kit cadastrado inteiro na Importação (hoje nenhum) vale como está
        rows = (
            await session.execute(_DUIMP_SQL, {"skus": sorted(kits)})
        ).mappings().all()
        mapa.update({r["sku"]: (r["duimp"], ORIGEM_IMPORTACAO) for r in rows})
        kits -= set(mapa)
    pecas_de = {k: _pecas_do_sku(k) for k in kits}
    simples = (skus - set(mapa) - kits) | {p for ps in pecas_de.values() for p in ps}
    importacao = await _duimp_da_importacao(session, simples)
    sem_importacao = {s for s in simples if s not in importacao}
    # 3º passo (M-74, 26/11/2026): a DUIMP padrão do PRÓPRIO produto (Produtos 2, pela numeração
    # sem a tag). No kit, só a do kit, para as peças sem DUIMP na Importação; sem ela, o segmento
    # da peça (a da peça não vale no kit). Ninguém preencheu (o dia em que foi ao ar) → {} e
    # nada muda.
    produto = (
        await duimp_padrao_dos_produtos(session, sem_importacao | set(pecas_de))
        if com_proprio
        else {}
    )
    # 4º passo (16/11/2026): quem continua sem DUIMP leva o texto do segmento.
    segmento = await _texto_segmento_por_sku(session, sem_importacao)

    def _de(s: str, kit: str | None = None) -> tuple[str, str] | None:
        if t := importacao.get(s):
            return t, ORIGEM_IMPORTACAO
        if t := produto.get(kit or s):
            return t, ORIGEM_KIT if kit else ORIGEM_PRODUTO
        if t := segmento.get(s):
            return t, ORIGEM_SEGMENTO
        return None

    for s in skus - set(mapa) - kits:
        if d := _de(s):
            mapa[s] = d
    for k, pecas in pecas_de.items():
        partes = [d for p in pecas if (d := _de(p, k))]
        if t := _juntar_duimps(d[0] for d in partes):
            mapa[k] = (t, _origem_das_pecas([d[1] for d in partes]))
    return mapa


def _origem_das_pecas(origens: list[str]) -> str:
    """A origem do kit montado peça a peça: a das peças, quando todas vêm do
    mesmo lugar (Importação, Segmento ou a do Kit); a própria da peça
    ("Kit pelas peças") ou peças de lugares diferentes → "Peças"."""
    tipos = set(origens)
    if len(tipos) == 1 and (o := tipos.pop()) != ORIGEM_PRODUTO:
        return o
    return ORIGEM_PECAS if origens else SEM_ORIGEM


async def _duimp_produto_primeiro(
    session: AsyncSession,
    skus: set[str],
    regra: RegraDuimp,
    proprio: dict[str, str],
) -> dict[str, tuple[str, str]]:
    """Chave "Produto primeiro" (e, com ela, a "Kit pelas peças"). `proprio` =
    a DUIMP padrão de cada SKU que tem (o cinza do cadastro passa {}: o que vale
    com o campo em branco)."""
    compostos = await _pecas_da_composicao(session, {s for s in skus if "+" not in s})
    out: dict[str, tuple[str, str]] = {
        s: (t, ORIGEM_KIT if ("+" in s or s in compostos) else ORIGEM_PRODUTO)
        for s, t in proprio.items()
        if s in skus
    }
    resto = skus - set(out)
    pecas_de: dict[str, list[str]] = {}
    if regra.pelas_pecas:
        pecas_de = {
            s: _pecas_do_sku(s) if "+" in s else compostos[s]
            for s in resto
            if "+" in s or s in compostos
        }
        por_peca = await _duimp_produto_simples(
            session, {p for ps in pecas_de.values() for p in ps}
        )
        for k, pecas in pecas_de.items():
            partes = [por_peca[p] for p in pecas if p in por_peca]
            if t := _juntar_pecas(d[0] for d in partes):
                out[k] = (t, _origem_das_pecas([d[1] for d in partes]))
    # O resto pela regra de antes, sem a DUIMP padrão (já olhada): o simples, o kit que não abre
    # em peças e (M-284, "nenhuma peça com DUIMP: como hoje") o kit sem DUIMP em peça nenhuma.
    out.update(await _duimp_de_hoje(session, resto - set(out), com_proprio=False))
    return out


async def _duimp_so_produto(
    session: AsyncSession, skus: set[str], regra: RegraDuimp, *, com_proprio: bool = True
) -> dict[str, tuple[str, str]]:
    """Chave "Só o produto" (M-406): a Importação não é lida. A DUIMP padrão do próprio produto (no
    kit, a do próprio kit); sem ela, no kit que abre em peças (as mesmas da M-277), as DUIMPs
    padrão das peças, na ordem delas (o texto do segmento da peça não entra); sem nada disso, o
    texto do segmento do código. O kit sem peças é como o simples; o que ainda não foi lido do
    Bling, não (`KIT_NAO_LIDO`).

    Erro de leitura sobe. Nenhum produto com DUIMP no banco inteiro também é erro (item 5), menos
    no cinza do cadastro (`com_proprio=False`: o que vale com o campo em branco), que é onde a
    pessoa digita a DUIMP."""
    compostos = await _pecas_da_composicao(session, {s for s in skus if "+" not in s})
    pecas_de = {
        s: _pecas_do_sku(s) if "+" in s else compostos[s]
        for s in skus
        if "+" in s or s in compostos
    }
    pecas = {p for ps in pecas_de.values() for p in ps}
    produto = await duimp_padrao_dos_produtos(session, pecas | skus if com_proprio else pecas)
    if com_proprio and not produto and not await algum_produto_com_duimp(session):
        raise DuimpNaoLidaError("nenhum produto do Estoque tem DUIMP")
    juntar = _juntar_pecas if regra.com_virgula else _juntar_duimps
    out: dict[str, tuple[str, str]] = {}
    for s in skus:
        if com_proprio and (t := produto.get(s)):
            out[s] = (t, ORIGEM_KIT if s in pecas_de else ORIGEM_PRODUTO)
        elif t := juntar(produto.get(p) for p in pecas_de.get(s, ())):
            out[s] = (t, ORIGEM_PECAS)
    nao_lidos = await _kits_nao_lidos(session, skus - set(out) - set(pecas_de))
    out.update(dict.fromkeys(nao_lidos, KIT_NAO_LIDO))
    segmento = await _texto_segmento_por_sku(session, skus - set(out))
    out.update({s: (t, ORIGEM_SEGMENTO) for s, t in segmento.items()})
    return out


async def _duimp_produto_simples(
    session: AsyncSession, skus: set[str]
) -> dict[str, tuple[str, str]]:
    """A regra do produto simples com a "Produto primeiro": a DUIMP padrão do
    produto, a Importação (SKU exato, código-base), o texto do segmento."""
    if not skus:
        return {}
    out = {
        s: (t, ORIGEM_PRODUTO)
        for s, t in (await duimp_padrao_dos_produtos(session, skus)).items()
    }
    falta = skus - set(out)
    importacao = await _duimp_da_importacao(session, falta)
    out.update({s: (t, ORIGEM_IMPORTACAO) for s, t in importacao.items()})
    segmento = await _texto_segmento_por_sku(session, falta - set(importacao))
    out.update({s: (t, ORIGEM_SEGMENTO) for s, t in segmento.items()})
    return out


# A composição dos kits (produto composto, formato 'E') no cache que o robô de
# domingo regrava a partir do Bling (services/kit_components_sync). É de lá que
# o kit SEM "+" no código (b002.12.18, b011) abre em peças. Só o cadastro que é
# kit HOJE (formato 'E', ativo ou sem situação): o robô só apaga e regrava as
# linhas dos kits ativos, e as de um produto que deixou de ser kit, ou de um
# cadastro excluído, ficam no cache; o mesmo código pode estar em mais de um
# cadastro (nf_duimp_conferencia._PRODUTOS_SQL), e o simples que reaproveita o
# código de um kit antigo não pode herdar as peças dele (mesmo filtro de
# vendas_periodo.pecas_dos_kits_de_base).
_COMPOSICAO_SQL = text(
    f"""
    SELECT DISTINCT
        lower(btrim(k.sku)) AS kit,
        lower(btrim(c.sku)) AS peca
    FROM "{_SCHEMA}".bling_kit_components kc
    JOIN "{_SCHEMA}".products k ON k.bling_product_id = kc.kit_bling_product_id
    JOIN "{_SCHEMA}".products c ON c.bling_product_id = kc.component_bling_product_id
    WHERE lower(btrim(k.sku)) = ANY(:skus)
      AND k.formato = 'E'
      AND upper(btrim(coalesce(k.situacao, ''))) IN ('', 'A')
      AND btrim(coalesce(c.sku, '')) <> ''
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


def _ordem_natural(sku: str) -> tuple:
    """Números em ordem: b002.8 antes de b002.12."""
    return tuple(
        (0, int(x), "") if x.isdigit() else (1, 0, x)
        for x in re.split(r"(\d+)", sku)
        if x
    )


async def _pecas_da_composicao(
    session: AsyncSession, skus: set[str]
) -> dict[str, list[str]]:
    """Kit (minúsculo) → as peças da composição, sem repetir, em ordem natural.
    Só os SKUs que abrem em peças; o resto fica de fora."""
    if not skus:
        return {}
    rows = (
        await session.execute(_COMPOSICAO_SQL, {"skus": sorted(skus)})
    ).mappings().all()
    pecas: dict[str, set[str]] = {}
    for r in rows:
        if r["peca"] != r["kit"]:
            pecas.setdefault(r["kit"], set()).add(r["peca"])
    return {k: sorted(ps, key=_ordem_natural) for k, ps in pecas.items()}


# M-406: o kit de hoje, com id no Bling, sem nenhuma linha no cache da composição: entrou depois do
# robô de domingo (ou a leitura dele falhou).
_KITS_NAO_LIDOS_SQL = text(
    f"""
    SELECT DISTINCT lower(btrim(k.sku))
    FROM "{_SCHEMA}".products k
    WHERE lower(btrim(k.sku)) = ANY(:skus)
      AND k.formato = 'E'
      AND upper(btrim(coalesce(k.situacao, ''))) IN ('', 'A')
      AND k.bling_product_id IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM "{_SCHEMA}".bling_kit_components kc
          WHERE kc.kit_bling_product_id = k.bling_product_id
      )
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


async def _kits_nao_lidos(session: AsyncSession, skus: set[str]) -> set[str]:
    """Dos `skus` (sem "+", que não abrem em peças), os kits que ainda não foram lidos do Bling."""
    if not skus:
        return set()
    return set((await session.execute(_KITS_NAO_LIDOS_SQL, {"skus": sorted(skus)})).scalars())


@dataclass(frozen=True)
class DuimpCadastro:
    """O que o cadastro do produto mostra da DUIMP além da própria
    (GET /api/produto-regras/{sku}): `herdada` = o cinza; `importacao` = a da
    Importação que a dica diz que vai na nota no lugar da DUIMP padrão;
    `origem` = de onde vem o cinza (Segmento, Importação ou Peças; None sem
    cinza), para a dica da caixa não atribuir à categoria de venda o cinza que
    vem de outro lugar (product-details.js, `duimp_herdada_origem`). A origem
    fica fora da comparação: dois cadastros com os mesmos textos são iguais."""

    herdada: str | None
    importacao: str | None
    origem: str | None = field(default=None, compare=False)


async def duimp_do_cadastro(session: AsyncSession, sku: str) -> DuimpCadastro:
    """O cinza do cadastro e a da Importação, pela regra em vigor.

    Chaves desligadas: como antes — o cinza é o texto do segmento (a
    categoria de venda) e a da Importação vem à parte, peça a peça.
    Com a "Produto primeiro": o cinza é sempre o texto que a nota usa com o
    campo em branco (a Importação, o segmento; com a "Kit pelas peças", o das
    peças) e a da Importação vem vazia (ela não passa mais por cima da DUIMP
    padrão; quando vale, já está no cinza). Com a "Só o produto" (M-406), o
    mesmo, sem a Importação: as peças, o segmento ou nada."""
    chave = (sku or "").strip().lower()
    regra = regra_duimp_em_vigor()
    if not regra.produto_primeiro and not regra.so_produto:
        herdada = (await _texto_segmento_por_sku(session, {chave})).get(chave)
        pecas = _pecas_do_sku(chave)
        importacao = await _duimp_da_importacao(session, set(pecas))
        return DuimpCadastro(
            herdada,
            _juntar_duimps(importacao.get(p) for p in pecas),
            ORIGEM_SEGMENTO if herdada else None,
        )
    if not chave:
        return DuimpCadastro(None, None)
    if regra.so_produto:
        mapa = await _duimp_so_produto(session, {chave}, regra, com_proprio=False)
    else:
        mapa = await _duimp_produto_primeiro(session, {chave}, regra, {})
    vale = mapa.get(chave)
    if not vale or vale == KIT_NAO_LIDO:
        return DuimpCadastro(None, None)
    return DuimpCadastro(str(vale[0]), None, vale[1])


async def duimp_herdada_do_cadastro_lista(
    session: AsyncSession, skus: set[str]
) -> dict[str, str]:
    """M-487 (Excel do Produtos 2): o cinza do cadastro (`duimp_do_cadastro(...).herdada`) de
    muitos códigos numa chamada só, pela mesma regra em vigor: {SKU minúsculo: texto}; sem cinza
    fica de fora. Lê em lote: o número de consultas não cresce com a lista."""
    skus = {s.strip().lower() for s in skus if s and s.strip()}
    if not skus:
        return {}
    regra = regra_duimp_em_vigor()
    if not regra.produto_primeiro and not regra.so_produto:
        return await _texto_segmento_por_sku(session, skus)
    if regra.so_produto:
        mapa = await _duimp_so_produto(session, skus, regra, com_proprio=False)
    else:
        mapa = await _duimp_produto_primeiro(session, skus, regra, {})
    return {
        s: str(vale[0])
        for s, vale in mapa.items()
        if s in skus and vale and vale != KIT_NAO_LIDO
    }


async def duimp_herdada_da_lista(
    session: AsyncSession, skus: set[str]
) -> dict[str, str]:
    """A DUIMP herdada do "tem DUIMP" da lista do Estoque (M-228), pela regra
    em vigor. A da Importação nunca conta. Desligadas e com só a "Produto
    primeiro": o texto do segmento, como antes. Com a "Kit pelas peças": o kit
    que abre em peças herda das peças (a própria de cada peça ou, sem ela, o
    segmento dela), juntas como na nota (M-284, `_juntar_pecas`); nenhuma peça
    com texto: o segmento do próprio kit, como antes (e como a nota)."""
    skus = {s.strip().lower() for s in skus if s and s.strip()}
    if not regra_duimp_em_vigor().pelas_pecas:
        return await _texto_segmento_por_sku(session, skus)
    compostos = await _pecas_da_composicao(session, {s for s in skus if "+" not in s})
    pecas_de = {
        s: _pecas_do_sku(s) if "+" in s else compostos[s]
        for s in skus
        if "+" in s or s in compostos
    }
    todas = {p for ps in pecas_de.values() for p in ps}
    proprio = await duimp_padrao_dos_produtos(session, todas)
    # Os kits também: o que não recebe texto de peça nenhuma fica com o segmento dele, como hoje
    # (a nota faz o mesmo: `_duimp_produto_primeiro` → `_duimp_de_hoje`, M-284 item 4). No kit
    # "a+b" o segmento dele é o das peças (já olhadas); no sem "+" (b002.12.18), o do próprio kit.
    segmento = await _texto_segmento_por_sku(session, skus | (todas - set(proprio)))
    out = {s: t for s, t in segmento.items() if s in skus and s not in pecas_de}
    for k, pecas in pecas_de.items():
        if t := _juntar_pecas(proprio.get(p) or segmento.get(p) for p in pecas) or segmento.get(k):
            out[k] = t
    return out


# ── DUIMP padrão do segmento (migration 0488) ────────────────────────────────
# Eduardo, 16/11/2026: produto usado, avulso ou fora da tela Importação não tem
# DUIMP — a nota levava nada. Agora cada segmento (tela Admin › Segmentos) tem
# um texto, e o SKU que ficou sem DUIMP nos 2 passos de cima leva o texto do
# segmento dele. Decisões do dono no mesmo dia: a DUIMP da Importação (inclusive
# a do novo herdada pelo código-base, ex. b014.20us) continua vencendo; e o
# portão é o mesmo (só faturador com observacao_duimp, nota cheia).
#
# O segmento do SKU, peça a peça do kit ("a+b"), nesta ordem:
#   1. products.segment_id pelo SKU exato;
#   2. Tabela de Preços (pricing_products.sku é lista com vírgula) pela variante
#      EXATA — Celular/Mala/Eletro antes de Catálogo, ativa antes de inativa;
#      nunca pelo código-base (b027 cai em 4 segmentos);
#   3. os dois de novo sem o lote (dg053.us → dg053);
#   4. sem segmento: a raiz do departamento reserva (categoria do Bling, a do
#      cadastro, a família do SKU — services/departamento.py).
# O texto: o do segmento; vazio → o do pai, até a raiz. Segmento DESATIVADO vale
# (a "Queima de estoque", desativada, é onde estão os usados de mala).

_PRODUTOS_SEGMENTO_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(btrim(p.sku)))
        lower(btrim(p.sku)) AS sku,
        p.segment_id        AS segment_id,
        p.categoria_nome    AS categoria_nome,
        pc.name             AS categoria_cadastro
    FROM "{_SCHEMA}".products p
    LEFT JOIN "{_SCHEMA}".product_categories pc
      ON pc.bling_category_id::text = btrim(p.category)
    WHERE lower(btrim(p.sku)) = ANY(:skus)
    ORDER BY lower(btrim(p.sku)), (p.segment_id IS NULL), p.updated_at DESC
    """
)

_TABELA_SEGMENTO_SQL = text(
    f"""
    SELECT lower(btrim(v.x)) AS sku, pp.segment_id AS segment_id,
           pp.is_active      AS ativo
    FROM "{_SCHEMA}".pricing_products pp,
         LATERAL regexp_split_to_table(pp.sku::text, ',') AS v(x)
    WHERE lower(btrim(v.x)) = ANY(:skus)
    """
)


def _pecas_do_sku(sku: str) -> list[str]:
    """As peças do kit ("a+b" → [a, b]), sem repetir; SKU simples → [sku]."""
    pecas: list[str] = []
    for p in sku.split("+"):
        p = p.strip().lower()
        if p and p not in pecas:
            pecas.append(p)
    return pecas


def _candidatos_da_peca(peca: str) -> list[str]:
    """A peça e, se ela termina num lote (.ci/.dv/.pi/.ra/.sa/.sp/.us/.cd), a peça
    sem ele."""
    from app.services.estoque_familia import lote_do_pedido

    if lote_do_pedido(peca):
        return [peca, peca.rsplit(".", 1)[0]]
    return [peca]


def _juntar_duimps(textos) -> str | None:
    """Junta DUIMPs/mensagens na ordem, sem repetir, com " | " (o separador de
    linha da etiqueta). Um texto que já vem com " | " (kit com peças de
    segmentos diferentes) entra parte a parte."""
    partes: list[str] = []
    for t in textos:
        for p in (t or "").split(" | "):
            p = p.strip()
            if p and p not in partes:
                partes.append(p)
    return " | ".join(partes) or None


# ── M-284 (02/12/2026): o kit pelas peças, com vírgula ────────────────────────
# Só com a "Kit pelas peças" valendo (`RegraDuimp.com_virgula`: as duas chaves da
# M-277 ou, com a "Só o produto", M-406, só ela); sem isso, nada daqui entra e a
# nota e a etiqueta ficam letra por letra como antes.
SEPARADOR_PECAS = ", "  # entre as DUIMPs diferentes das peças do kit
SEPARADOR_ITENS = " | "  # entre os itens do pedido, como antes (e a linha da etiqueta)


def _chave_duimp(texto: str) -> str:
    """Igual, na M-284: o mesmo texto sem diferenciar maiúscula e espaço (das
    pontas ou dobrado) — "produto importado Duimp 26BR0001731042-4" e
    " produto  importado duimp 26BR0001731042-4" são a mesma."""
    return " ".join(texto.split()).casefold()


class DuimpDasPecas(str):
    """O texto do kit montado pelas peças ("a, b": `_juntar_pecas`). É o
    próprio texto (str) e guarda as DUIMPs das peças (`partes`), para o pedido
    juntar os itens sem repetir nenhuma delas (`juntar_itens`)."""

    partes: tuple[str, ...]

    def __new__(cls, partes) -> DuimpDasPecas:
        partes = tuple(partes)
        obj = super().__new__(cls, SEPARADOR_PECAS.join(partes))
        obj.partes = partes
        return obj

    def __getnewargs__(self) -> tuple[tuple[str, ...]]:
        # copy, deepcopy e pickle recriam pelo `__new__` com isto: as partes, não o texto (o
        # padrão da str passaria o texto, e `tuple(texto)` viraria uma tupla de letras).
        return (self.partes,)


def _juntar_pecas(textos) -> DuimpDasPecas | None:
    """As DUIMPs das peças do kit num texto só (M-284), na ordem das peças:
    cada uma inteira, como está guardada (só sem os espaços das pontas); a
    igual (`_chave_duimp`) uma vez só, escrita como na 1ª peça; as diferentes
    separadas por ", ", sem " | ". Peça sem DUIMP (None ou vazio) não deixa
    vírgula sobrando. Nenhuma → None."""
    partes: list[str] = []
    vistas: set[str] = set()
    for t in textos:
        t = str(t or "").strip()
        if t and (k := _chave_duimp(t)) not in vistas:
            vistas.add(k)
            partes.append(t)
    return DuimpDasPecas(partes) if partes else None


def _itens_sem_repetir(textos) -> list[tuple[str, list[str]]]:
    """Os itens do pedido com a "Kit pelas peças" (M-284, item 7): um item =
    um texto. O kit montado pelas peças traz as DUIMPs delas
    (`DuimpDasPecas.partes`, com ", " entre elas); o resto entra parte a
    parte por " | ", como antes. Uma DUIMP que já saiu num item anterior
    (igual = `_chave_duimp`) não sai de novo, nem dentro de um kit; item sem
    nada novo some. → [(separador do item, DUIMPs que ele leva)]."""
    vistas: set[str] = set()
    itens: list[tuple[str, list[str]]] = []
    for t in textos:
        if not t:
            continue
        if isinstance(t, DuimpDasPecas):
            partes, sep = t.partes, SEPARADOR_PECAS
        else:
            partes, sep = str(t).split(SEPARADOR_ITENS), SEPARADOR_ITENS
        novas: list[str] = []
        for p in partes:
            p = p.strip()
            if p and (k := _chave_duimp(p)) not in vistas:
                vistas.add(k)
                novas.append(p)
        if novas:
            itens.append((sep, novas))
    return itens


def _texto_dos_itens(itens: list[tuple[str, list[str]]]) -> str | None:
    return SEPARADOR_ITENS.join(sep.join(ps) for sep, ps in itens if ps) or None


def juntar_itens(textos, regra: RegraDuimp | None = None) -> str | None:
    """A DUIMP de cada item do pedido (na ordem dos itens) num texto só: a
    observação da nota (`_observacao_no_limite`) e a linha da etiqueta
    (routers/nf._duimp_do_pedido) — o mesmo texto nas duas. Sem a "Kit pelas
    peças" (as chaves desligadas, como nascem, ou só a "Produto primeiro"):
    `_juntar_duimps`, letra por letra como antes. Com ela (M-284): " | " entre
    os itens, como antes, e nenhuma DUIMP sai duas vezes
    (`_itens_sem_repetir`)."""
    regra = regra or regra_duimp_em_vigor()
    if not regra.com_virgula:
        return _juntar_duimps(textos)
    return _texto_dos_itens(_itens_sem_repetir(textos))


# M-284, item 8: o tamanho da observação no destino da nota. A coluna "Observações" da venda no
# Bling aceita até 5.000 letras (o ERP local repete a regra do Bling: erp_local/bling_compat.py,
# "Observações precisam ser texto de até 5000 caracteres") e o Bling a copia para as Informações
# Complementares da NF-e (infCpl, até 5.000 no leiaute da SEFAZ), DEPOIS do texto dele (IBPT:
# `_observacao_pedido`). O Upseller emite a mesma NF-e; o modelo da planilha dele não diz limite
# para a "Observação". Por isso a conta deixa 500 letras para o texto do Bling: a observação que o
# DaVinci manda vai até 4.500. Passou (só com a "Kit pelas peças"): saem só as DUIMPs INTEIRAS que
# cabem, nunca um número pela metade, e a emissão avisa (`_PedidoMontado.avisos`, o log
# "nf_observacao_duimp_passou_do_limite" e `avisos` do resultado, junto com os do NCM do produto
# da M-278, que vão por onde já vão os pulados: os cabeçalhos X-Pedidos-Avisos* da planilha
# avulsa, `avisos` da resposta do Enfileirar e o resumo e o registro do automático e da
# recuperação; a tela, com o item 6 da M-278). A conferência "hoje × depois"
# marca o produto cujo texto sozinho já passa (services/nf_duimp_conferencia). As DUIMPs do
# exemplo do pedido (Importação, 02/12) têm de 40 a 59 letras cada.
LIMITE_OBSERVACAO_DESTINO = 5000
FOLGA_TEXTO_DO_BLING = 500
LIMITE_OBSERVACAO = LIMITE_OBSERVACAO_DESTINO - FOLGA_TEXTO_DO_BLING


def _cabe_na_observacao(observacao: str | None) -> bool:
    return len(observacao or "") <= LIMITE_OBSERVACAO


async def _texto_segmento_por_sku(
    session: AsyncSession, skus: set[str]
) -> dict[str, str]:
    """Mapa SKU (minúsculo) → texto do segmento (DUIMP padrão). SKU cujo
    segmento (e a raiz) está sem texto fica de fora. Ver o bloco acima."""
    from app.models import Segment
    from app.services.departamento import departamento_reserva

    skus = {s.strip().lower() for s in skus if s and s.strip()}
    if not skus:
        return {}
    segmentos = (await session.execute(select(Segment))).scalars().all()
    if not any((s.duimp_padrao or "").strip() for s in segmentos):
        return {}  # ninguém preencheu: nem consulta produto
    por_id = {s.id: s for s in segmentos}

    def _raiz(sid: UUID) -> Segment:
        cur, vistos = por_id[sid], set()
        while cur.parent_id in por_id and cur.id not in vistos:
            vistos.add(cur.id)
            cur = por_id[cur.parent_id]
        return cur

    def _texto(sid: UUID | None) -> str | None:
        vistos: set = set()
        while sid in por_id and sid not in vistos:
            vistos.add(sid)
            seg = por_id[sid]
            if (t := (seg.duimp_padrao or "").strip()):
                return t
            sid = seg.parent_id
        return None

    raiz_do_departamento = {
        s.slug: s.id for s in segmentos if s.parent_id is None
    }

    candidatos = sorted(
        {c for sku in skus for p in _pecas_do_sku(sku) for c in _candidatos_da_peca(p)}
    )
    produtos = {
        r["sku"]: r
        for r in (
            await session.execute(_PRODUTOS_SEGMENTO_SQL, {"skus": candidatos})
        ).mappings().all()
    }
    tabela: dict[str, UUID] = {}
    linhas = (
        await session.execute(_TABELA_SEGMENTO_SQL, {"skus": candidatos})
    ).mappings().all()
    for r in sorted(
        (r for r in linhas if r["segment_id"] in por_id),
        key=lambda r: (
            _raiz(r["segment_id"]).slug == "catalogo",
            not r["ativo"],
            str(r["segment_id"]),
        ),
    ):
        tabela.setdefault(r["sku"], r["segment_id"])

    def _segmento_da_peca(peca: str) -> UUID | None:
        for c in _candidatos_da_peca(peca):
            prod = produtos.get(c)
            if prod is not None and prod["segment_id"] in por_id:
                return prod["segment_id"]
            if c in tabela:
                return tabela[c]
        # 4. sem segmento: a raiz do departamento reserva.
        prod = next(
            (produtos[c] for c in _candidatos_da_peca(peca) if c in produtos), None
        )
        dep = departamento_reserva(
            peca,
            prod["categoria_nome"] if prod is not None else None,
            prod["categoria_cadastro"] if prod is not None else None,
        )
        return raiz_do_departamento.get(dep)

    out: dict[str, str] = {}
    for sku in skus:
        texto = _juntar_duimps(
            _texto(_segmento_da_peca(p)) for p in _pecas_do_sku(sku)
        )
        if texto:
            out[sku] = texto
    return out


def _observacao_no_limite(
    plataforma: str | None,
    numeroloja: str | None,
    duimp_por_sku: dict[str, str],
    itens_rows: list,
    regra: RegraDuimp,
) -> tuple[str | None, int]:
    """A observação da venda com a DUIMP (`_observacao_pedido`) e quantas
    DUIMPs ficaram de fora por não caber no destino (M-284, item 8). A DUIMP
    são as dos itens do pedido, sem repetir e na ordem dos itens — o mesmo
    texto da etiqueta (`juntar_itens`). Nenhum item importado → só o "Pedido"
    do ML, ou None (nota sai sem observação).

    Sem a "Kit pelas peças": como antes, inteira, sem conta (0). Com ela: se
    passa de `LIMITE_OBSERVACAO`, tira DUIMPs INTEIRAS do fim (a última do
    último item primeiro) até caber — o texto nunca é cortado no meio de um
    número; quem chama avisa."""
    textos = [duimp_por_sku.get((r["sku"] or "").strip().lower()) for r in itens_rows]
    if not regra.com_virgula:
        return _observacao_pedido(plataforma, numeroloja, _juntar_duimps(textos)), 0
    itens = _itens_sem_repetir(textos)
    fora = 0
    while itens and not _cabe_na_observacao(
        _observacao_pedido(plataforma, numeroloja, _texto_dos_itens(itens))
    ):
        _sep, partes = itens[-1]
        partes.pop()
        fora += 1
        if not partes:
            itens.pop()
    return _observacao_pedido(plataforma, numeroloja, _texto_dos_itens(itens)), fora


def _observacao_pedido(
    plataforma: str | None, numeroloja: str | None, duimp: str | None
) -> str | None:
    """Observação da venda avulsa = número do pedido do ML + a DUIMP.

    O Bling copia essa coluna pras Informações Complementares da NF-e (`infCpl`)
    e é DE LÁ que o `nf_upload` lê o pedido do ML pra rotear o XML pro
    `/shipments/{id}/invoice_data`. Sem isso o XML sai sem o número e a subida
    em massa não tem como casar a nota com o pedido.

    Só o ML precisa (o `numeroloja` das outras plataformas não é o id que a API
    do ML espera). Vem PRIMEIRO pra ficar logo após o texto do IBPT no infCpl.
    """
    partes: list[str] = []
    if (plataforma or "").strip().lower() == "ml":
        numero_ml = (numeroloja or "").strip()
        if numero_ml:
            partes.append(f"Pedido {numero_ml}")
    if duimp:
        partes.append(duimp)
    return " ".join(partes) or None


def _valor_unitario(
    regra: NfFaturador,
    catalogo_mala: list,
    modelos_por_base: dict[str, str],
    row: object,
) -> Decimal:
    """Valor unitário do item = `itemvalor` (o preço da VENDA, que no Mercado
    Livre é o `unit_price` do pedido).

    Até 02/09 a NF cheia de MALA trocava pelo valor do catálogo (por modelo/
    tamanho). Eduardo (03/09): "nos que é 100% coloque o valor correto, porque
    na hora de colocar o XML na nota ele fica errado e não deixa pôr" — o ML
    confere o total da NF-e contra o valor da venda ao anexar o XML, e as
    malas a 57,40/26,46 (catálogo) contra 109/51 (venda) eram recusadas. O
    catálogo segue cadastrado (tela NF Faturador) mas não entra mais na NF.
    `catalogo_mala`/`modelos_por_base` ficam na assinatura pra não mexer nos
    callers."""
    return _dec(row["valor_unitario"])


def _fator_rateio(regra: NfFaturador, rows: list) -> Decimal:
    """Traz o `itemvalor` (preço de ANÚNCIO) pro valor que o cliente PAGOU.

    Shopee/TikTok põem o desconto no nível do PEDIDO: `item_desconto` vem 0 e o
    `itemvalor` fica no preço de tabela, então o percentual do faturador incidia
    sobre uma base inflada (291422: item 600, pago 362,90 → NF saía 420 em vez
    de 254,03). Rateia `(total − frete) ÷ soma dos itens` em cada linha.

    Nunca passa de 1: quando o pago supera a soma dos itens (ML cobra o frete à
    parte e o `custofrete` é o custo, não o cobrado), o valor fica o de hoje.
    NF cheia não rateia — lá o valor vem do catálogo/venda integral.
    """
    if regra.nf_cheia:
        return Decimal(1)
    soma = sum(
        (_dec(r["valor_unitario"]) * Decimal(int(r["quantidade"] or 0)) for r in rows),
        Decimal(0),
    )
    pago = _dec(rows[0]["pedido_total"]) - _dec(rows[0]["pedido_frete"])
    if soma <= 0 or pago <= 0:
        return Decimal(1)
    return min(Decimal(1), pago / soma)


# Tipos de produto que a loja pode ter num faturador próprio
# (store_info.nf_faturador_por_tipo, migration 0228). A categoria do Bling
# ("Celular Kit", "Mala Usada", "Eletro Kit") casa pelo prefixo.
_TIPOS_FATURADOR = ("celular", "mala", "eletro")


def _uuid(v: object) -> UUID | None:
    if isinstance(v, UUID):
        return v
    try:
        return UUID(str(v))
    except (TypeError, ValueError):
        return None


def _tipo_do_item(categoria: object) -> str | None:
    cat = str(categoria or "").strip().lower()
    for tipo in _TIPOS_FATURADOR:
        if cat.startswith(tipo):
            return tipo
    return None


def _faturador_do_pedido(itens_rows: list) -> UUID | None:
    """Faturador do pedido. A loja pode vender tipos diferentes de produto na
    MESMA conta com regras diferentes (ex. celular 1% e eletro 100%) — isso vem
    de `store_info.nf_faturador_por_tipo`. Cai no faturador base da loja quando
    a categoria não tem regra própria ou quando o pedido mistura tipos com
    faturadores diferentes (aí não dá pra escolher um só sem errar metade)."""
    base = _uuid(itens_rows[0]["nf_faturador_id"])
    por_tipo = itens_rows[0]["nf_faturador_por_tipo"] or {}
    if not por_tipo:
        return base
    escolhidos = {
        _uuid(por_tipo.get(tipo)) if (tipo := _tipo_do_item(r["categoria"])) else None
        for r in itens_rows
    }
    if len(escolhidos) == 1:
        return escolhidos.pop() or base
    return base


async def faturador_pede_duimp(session: AsyncSession, numero: str) -> bool:
    """15/09 (Eduardo: "celular 1% não vai DUIMP"): a DUIMP só entra na etiqueta
    quando o FATURADOR do pedido (o mesmo que decide 1% × nota cheia, por loja e
    por tipo de produto) tem `observacao_duimp` — a mesma regra da observação
    da NF. Pedido sem itens/faturador → False."""
    rows = (
        await session.execute(_ITENS_SQL, {"numeros": [numero]})
    ).mappings().all()
    if not rows:
        return False
    fid = _faturador_do_pedido(list(rows))
    if fid is None:
        return False
    fat = (await _carregar_faturadores(session, {fid})).get(fid)
    return bool(fat and fat.observacao_duimp)


async def _carregar_faturadores(
    session: AsyncSession, ids: set
) -> dict:
    if not ids:
        return {}
    rows = (
        await session.execute(select(NfFaturador).where(NfFaturador.id.in_(ids)))
    ).scalars().all()
    return {f.id: f for f in rows}


async def _carregar_etiquetas(session: AsyncSession, ids: set) -> dict:
    if not ids:
        return {}
    rows = (
        await session.execute(select(NfEtiqueta).where(NfEtiqueta.id.in_(ids)))
    ).scalars().all()
    return {e.id: e for e in rows}


@dataclass(frozen=True)
class BlocoEtiqueta:
    """Um comando de importação da ETIQUETA no Upseller: os pedidos de UM cadastro
    de Etiqueta + a planilha do Upseller com NF-e=NÃO (a NF já saiu do Bling no
    faturamento; o Upseller entra só pra puxar a etiqueta)."""

    etiqueta_id: UUID
    ads_power: str | None
    numeros: list[str]
    planilha: bytes
    nome_arquivo: str


@dataclass(frozen=True)
class ResultadoEtiqueta:
    blocos: list[BlocoEtiqueta]
    pulados: list[PedidoPulado]


@dataclass(frozen=True)
class _PedidoMontado:
    numero: str
    faturador_id: UUID
    etiqueta_id: UUID | None
    info: PedidoInfo
    linhas: list
    # Categoria do Bling (bling_orders.categoria_nome) de cada item, na mesma
    # ordem de `linhas` — usada só no arquivo do Upseller (SKU genérico).
    categorias: list = field(default_factory=list)
    # A conta importa no Upseller com o catálogo de mala (m100/m200)?
    catalogo_mala: bool = False
    # store_info.platform da loja do pedido (shopee/tiktok/ml/amazon). É a chave
    # que divide o trabalho entre os executores no /agent/lease — por isso entra
    # no agrupamento: um comando NUNCA mistura plataformas.
    plataforma: str | None = None
    # Os avisos deste pedido, que não travam (`ResultadoGeracao.avisos`): os do
    # NCM do produto (M-278, services/nf_ncm, um por código, sem repetir) e o da
    # DUIMP que não coube inteira na observação (M-284, item 8: o pedido sai com
    # as DUIMPs inteiras que cabem). Vazio = nada a avisar.
    avisos: list[str] = field(default_factory=list)


def _avisos(montados: list[_PedidoMontado]) -> list[PedidoPulado]:
    """Os avisos dos pedidos montados (NCM, M-278, e DUIMP, M-284) no formato dos
    pulados: um por pedido e motivo, na ordem dos pedidos."""
    return list(
        dict.fromkeys(PedidoPulado(m.numero, a) for m in montados for a in m.avisos)
    )


def _linhas_upseller(m: _PedidoMontado) -> list:
    """Linhas com o SKU trocado pelo GENÉRICO do catálogo Upseller — o import
    rejeita SKU que não exista lá. Só o arquivo .xlsx do Upseller usa; o CSV do
    Bling mantém o SKU real. O catálogo é por CONTA: Shopee poofy usa m200/m100
    (por categoria), as demais usam e3/e4/e2/e5. SKUs NÃO se repetem no mesmo
    pedido (Upseller rejeita duplicados) — itens seguintes andam na cadeia.

    Item de R$ 0 (o brinde, como o fone a001 do TikTok mini, 10/12/2026) NÃO
    entra: o import recusa o pedido INTEIRO com preço unitário 0 ("entre 0,01
    e 999999999") e o total da nota não muda sem ele. Pedido só com item de
    R$ 0 vai como está (o import aponta o erro em vez de sumir com o pedido)."""
    cats = m.categorias or [None] * len(m.linhas)
    pares = list(zip(m.linhas, cats, strict=False))
    cobrados = [p for p in pares if nf_upseller.tem_preco(p[0].valor_unitario)] or pares
    skus = nf_upseller.skus_para_itens(
        [cat for _, cat in cobrados], catalogo_mala=m.catalogo_mala
    )
    return [replace(linha, sku=sku) for (linha, _), sku in zip(cobrados, skus, strict=True)]


async def _itens_e_faturadores(
    session: AsyncSession, numeros: list[str]
) -> tuple[list, dict[str, list], dict]:
    """As linhas dos pedidos, as mesmas por pedido e o mapa dos faturadores deles."""
    rows = (
        await session.execute(_ITENS_SQL, {"numeros": numeros})
    ).mappings().all()

    # Agrupa por numero mantendo a ordem de chegada (item_index já ordenado).
    por_pedido: dict[str, list] = {}
    for r in rows:
        por_pedido.setdefault(r["numero"], []).append(r)

    faturador_ids = {r["nf_faturador_id"] for r in rows if r["nf_faturador_id"]}
    for r in rows:
        for valor in (r["nf_faturador_por_tipo"] or {}).values():
            if (fid := _uuid(valor)) is not None:
                faturador_ids.add(fid)
    return rows, por_pedido, await _carregar_faturadores(session, faturador_ids)


async def _dependem_da_duimp(
    session: AsyncSession, por_pedido: dict[str, list], faturadores: dict, *, etiqueta: bool
) -> dict[str, set[str]]:
    """Os pedidos que levam a DUIMP no arquivo, com os códigos deles: os de faturador com a DUIMP na
    observação; na importação da etiqueta, só os que ela importa (o mesmo corte de
    `gerar_etiqueta_upseller`)."""
    levam: dict[str, UUID | None] = {}
    for numero, itens in por_pedido.items():
        fat = faturadores.get(_faturador_do_pedido(itens))
        if fat is not None and fat.observacao_duimp and not (etiqueta and fat.modo == "upseller"):
            levam[numero] = itens[0]["nf_etiqueta_id"]
    if etiqueta:
        etiquetas = await _carregar_etiquetas(session, {e for e in levam.values() if e})
        upseller = {e.id for e in etiquetas.values() if e.modo == "upseller"}
        levam = {n: e for n, e in levam.items() if e in upseller}
    return {n: {(r["sku"] or "").strip().lower() for r in por_pedido[n]} for n in levam}


async def _duimp_so_dos_que_levam(
    session: AsyncSession,
    por_pedido: dict[str, list],
    faturadores: dict,
    regra: RegraDuimp,
    *,
    etiqueta: bool,
) -> dict[str, str]:
    """A DUIMP dos pedidos que a levam, com a "Só o produto" (M-406). A que não deu para ler levanta
    `DuimpNaoLidaError` com os pedidos que dependem dela, num savepoint: a transação segue boa."""
    levam = await _dependem_da_duimp(session, por_pedido, faturadores, etiqueta=etiqueta)
    if not levam:
        return {}
    try:
        async with session.begin_nested():
            return await _duimp_por_sku(session, set().union(*levam.values()), regra)
    except Exception as e:
        if isinstance(e, DuimpNaoLidaError) and e.skus:  # só o pedido que leva o kit não lido
            raise DuimpNaoLidaError(str(e), {n for n in levam if levam[n] & e.skus}) from e
        raise DuimpNaoLidaError(DUIMP_NAO_LIDA, levam) from e


async def _montar_pedidos(
    session: AsyncSession, numeros: list[str], *, etiqueta: bool = False
) -> tuple[list[_PedidoMontado], list[PedidoPulado], dict]:
    """Núcleo compartilhado: lê itens, resolve o faturador de cada pedido e
    transforma pelos motores puros. Devolve os pedidos montados (na ordem
    pedida) + os pulados (sem itens / sem faturador) + o mapa dos faturadores
    (id → NfFaturador) pra o chamador decidir o formato do arquivo por modo.
    `etiqueta` = a importação da etiqueta (`gerar_etiqueta_upseller`).

    M-406: com a "Só o produto", a DUIMP que não deu para ler levanta
    `DuimpNaoLidaError` (`_duimp_so_dos_que_levam`)."""
    rows, por_pedido, faturadores = await _itens_e_faturadores(session, numeros)

    # Catálogo de mala: valor CHEIO por (modelo, tamanho). Só interessa às linhas
    # de faturador nf_cheia; a família (modelo) vem do nome do produto.
    bases_mala = {
        p[0]
        for r in rows
        if (p := nf_catalogo.parse_sku_mala(r["sku"])) is not None
    }
    catalogo_mala = await nf_catalogo.carregar_todos(session)
    modelos_por_base = await _modelos_por_base(session, bases_mala)

    # DUIMP dos produtos importados (mala/airfryer). Só carrega se algum
    # faturador dos pedidos pedir a observação. As chaves da M-277 lidas uma vez
    # para a leitura e a junção dos itens.
    regra_duimp = regra_duimp_em_vigor()
    duimp_por_sku: dict[str, str] = {}
    if regra_duimp.so_produto:
        duimp_por_sku = await _duimp_so_dos_que_levam(
            session, por_pedido, faturadores, regra_duimp, etiqueta=etiqueta
        )
    elif any(f.observacao_duimp for f in faturadores.values()):
        duimp_por_sku = await _duimp_por_sku(
            session,
            {(r["sku"] or "").strip().lower() for r in rows if r["sku"]},
            regra_duimp,
        )

    # Cliente Bling best-effort pra enriquecer o destinatário (endereço/CEP/UF/
    # tipo de pessoa) que a bling_orders não persiste — obrigatório pra NF-e no
    # Upseller. None se não houver integração: segue com o que já tem.
    client = await _bling_client_opt(session)
    # M-1008: com a troca ligada, o comprador e o endereço do DaVinci, uma leitura por lote (até
    # 5 s; vazio se falhar). Hoje a nota não espera: compara depois, em segundo plano.
    troca_ligada = bling_e_o_erp()
    davinci_por_pedido = (
        await _comprador_davinci((r["numeroloja"], r["plataforma"]) for r in rows)
        if troca_ligada
        else {}
    )
    comparar: list[tuple[tuple[str, str], dict]] = []

    # M-278: o NCM do produto do Estoque (services/nf_ncm), em lote, só se algum faturador
    # dos pedidos ligou "NCM do produto"; sem nenhum, nem consulta e a nota sai como hoje.
    from app.services import nf_ncm

    ncm_produto = await nf_ncm.carregar(
        session, faturadores.values(), (r["sku"] for r in rows)
    )

    montados: list[_PedidoMontado] = []
    pulados: list[PedidoPulado] = []

    for numero in numeros:
        itens_rows = por_pedido.get(numero)
        if not itens_rows:
            pulados.append(PedidoPulado(numero, "pedido não encontrado no davinci"))
            continue
        fid = _faturador_do_pedido(itens_rows)
        regra = faturadores.get(fid) if fid else None
        if regra is None:
            pulados.append(PedidoPulado(numero, "loja sem faturador atribuído"))
            continue

        fator = _fator_rateio(regra, itens_rows)
        itens = [
            ItemPedido(
                sku=r["sku"],
                nome=r["nome"],
                quantidade=int(r["quantidade"] or 0),
                valor_unitario=_valor_unitario(
                    regra, catalogo_mala, modelos_por_base, r
                )
                * fator,
                # M-278: com "NCM do produto", o do produto vendido (pelo código do
                # pedido sem a tag; o kit, o dele); sem a escolha, None como sempre.
                ncm=ncm_produto.do_item(regra, r["sku"]),
            )
            for r in itens_rows
        ]
        linhas = nf_emissao.transformar_pedido(regra, itens)
        cab = itens_rows[0]
        # M-278: item sem NCM no produto (só com "NCM do produto"); M-284: a DUIMP que não coube.
        avisos = ncm_produto.avisos(regra, (r["sku"] for r in itens_rows))
        if regra.observacao_duimp:
            observacao, fora = _observacao_no_limite(
                cab["plataforma"], cab["numeroloja"], duimp_por_sku, itens_rows, regra_duimp
            )
            if fora:
                avisos.append(
                    f"a DUIMP não coube inteira na observação da nota (até "
                    f"{LIMITE_OBSERVACAO} letras): {fora} DUIMP(s) ficaram de fora,"
                    " sem cortar número"
                )
                logger.warning(
                    "nf_observacao_duimp_passou_do_limite",
                    numero=numero,
                    limite=LIMITE_OBSERVACAO,
                    de_fora=fora,
                )
        else:
            observacao = _observacao_pedido(cab["plataforma"], cab["numeroloja"], None)
        base = {
            "numero": numero,
            "data": cab["data"],
            "nome_destinatario": cab["nome_destinatario"],
            "cep_destino": cab["cep_destino"],
            "endereco_destino": cab["endereco_destino"],
            "numero_destino": cab["numero_destino"],
            "complemento_destino": cab["complemento_destino"],
            "bairro_destino": _bairro_sefaz(cab["bairro_destino"]),
            "cidade_destino": cab["cidade_destino"],
            "uf_destino": cab["uf_destino"],
            "documento": cab["documento"],
            # Conta de marketplace = Loja no Upseller (o CSV do Bling ignora).
            "loja": _clean(cab["conta"]),
            "observacao": observacao,
        }
        chave_davinci = _chave_davinci(cab["numeroloja"], cab["plataforma"])
        info = await _montar_info(
            client, base, cab["bling_id"], davinci_por_pedido.get(chave_davinci)
        )
        if not troca_ligada and chave_davinci[0]:
            levado = {k: getattr(info, k, None) for k in ("numero", *_CAMPOS_DOS_BLOCOS)}
            comparar.append((chave_davinci, levado))
        montados.append(
            _PedidoMontado(
                numero,
                regra.id,
                cab["nf_etiqueta_id"],
                info,
                linhas,
                [r["categoria"] for r in itens_rows],
                nf_upseller.usa_catalogo_mala(cab["conta"], cab["plataforma"]),
                (cab["plataforma"] or "").strip().lower() or None,
                avisos=avisos,
            )
        )

    # M-1008: hoje, o DaVinci comparado com o que a nota leva, sem a nota esperar (só log).
    _comparar_em_segundo_plano(comparar)
    return montados, pulados, faturadores


async def gerar_planilha(
    session: AsyncSession, numeros: list[str]
) -> ResultadoGeracao:
    """Gera o CSV de importação avulsa dos `numeros` (pedidos do Bling). Cada
    pedido usa a regra do faturador da sua loja. Pedidos sem faturador ou sem
    itens saem em `pulados`."""
    numeros = [n for n in (str(x).strip() for x in numeros) if n]
    if not numeros:
        return ResultadoGeracao(csv=nf_relatorio.montar_csv([]), pedidos_ok=[], pulados=[])

    montados, pulados, _ = await _montar_pedidos(session, numeros)
    pedidos = [(m.info, m.linhas) for m in montados]
    csv_bytes = nf_relatorio.montar_csv(pedidos)
    logger.info(
        "nf_emissao_planilha",
        pedidos_ok=len(montados),
        pulados=len(pulados),
    )
    return ResultadoGeracao(
        csv=csv_bytes,
        pedidos_ok=[m.numero for m in montados],
        pulados=pulados,
        avisos=_avisos(montados),
    )


# Limites POR ARQUIVO das telas de importação — um faturador com mais pedidos
# que isso gera VÁRIOS blocos (comandos), senão a tela recusa o arquivo inteiro.
#   Bling "Importar vendas": até 500 vendas/arquivo.
#   Upseller "Importar Pedidos": até 300 pedidos E 1500 linhas/arquivo.
_LIMITE_BLING_VENDAS = 500
_LIMITE_UPSELLER_PEDIDOS = 300
_LIMITE_UPSELLER_LINHAS = 1500


def _chunks_por_limite(
    grupo: list[_PedidoMontado], modo: str | None
) -> list[list[_PedidoMontado]]:
    """Fatia os pedidos de UM faturador em pedaços que cabem num arquivo da tela
    de destino. Preenche de forma gulosa preservando a ordem e NUNCA quebra um
    pedido no meio. Upseller respeita os DOIS tetos (pedidos E linhas)."""
    if not grupo:
        return []
    if modo == "upseller":
        lim_pedidos, lim_linhas = _LIMITE_UPSELLER_PEDIDOS, _LIMITE_UPSELLER_LINHAS
    else:
        lim_pedidos, lim_linhas = _LIMITE_BLING_VENDAS, None

    chunks: list[list[_PedidoMontado]] = []
    atual: list[_PedidoMontado] = []
    linhas_atual = 0
    for m in grupo:
        n_linhas = len(m.linhas)
        estoura_pedidos = len(atual) >= lim_pedidos
        estoura_linhas = (
            lim_linhas is not None and atual and linhas_atual + n_linhas > lim_linhas
        )
        if atual and (estoura_pedidos or estoura_linhas):
            chunks.append(atual)
            atual = []
            linhas_atual = 0
        atual.append(m)
        linhas_atual += n_linhas
    if atual:
        chunks.append(atual)
    return chunks


async def gerar_por_faturador(
    session: AsyncSession, numeros: list[str]
) -> ResultadoPorFaturador:
    """Como `gerar_planilha`, mas quebra o resultado em UM bloco por faturador —
    cada bloco tem seu subconjunto de pedidos + a própria planilha CONGELADA. É
    o que o outbox de importação enfileira (um comando por login/AdsPower). O
    FORMATO da planilha depende do `modo` do faturador: 'upseller' vira .xlsx no
    template do Upseller; 'bling' (ou qualquer outro) vira um .csv no template do
    importador de Vendas do Bling (tela Importações de Dados → Importar vendas,
    que aceita CSV/XLSX)."""
    numeros = [n for n in (str(x).strip() for x in numeros) if n]
    if not numeros:
        return ResultadoPorFaturador(blocos=[], pulados=[])

    montados, pulados, faturadores = await _montar_pedidos(session, numeros)

    # Agrupa preservando a ordem em que cada faturador apareceu. A PLATAFORMA
    # entra na chave porque um mesmo faturador pode servir lojas de marketplaces
    # diferentes — e o /agent/lease divide o trabalho entre os executores por
    # plataforma, então um comando não pode misturar duas.
    por_fat: dict[tuple[UUID, str | None], list[_PedidoMontado]] = {}
    for m in montados:
        por_fat.setdefault((m.faturador_id, m.plataforma), []).append(m)

    ts = datetime.now(_BRT).strftime("%Y%m%d_%H%M%S")
    blocos: list[BlocoFaturador] = []
    seq = 0
    for (fid, _plat), grupo in por_fat.items():
        regra = faturadores.get(fid)
        modo = regra.modo if regra is not None else None
        # Quebra o faturador em N arquivos que caibam no limite da tela de
        # destino (Bling 500 vendas; Upseller 300 pedidos/1500 linhas).
        for chunk in _chunks_por_limite(grupo, modo):
            if modo == "upseller":
                # Loja avulsa REGISTRADA + SKU genérico do catálogo Upseller
                # (nome do faturador/SKU real são rejeitados pelo import).
                pedidos = [(m.info, _linhas_upseller(m)) for m in chunk]
                planilha = nf_upseller.montar_xlsx(nf_upseller.LOJA_AVULSA, pedidos)
                ext = "xlsx"
            else:
                pedidos = [(m.info, m.linhas) for m in chunk]
                # Bling destino importa a VENDA avulsa na tela "Importar vendas"
                # (Importações de Dados), que aceita o CSV do relatório de vendas
                # — exatamente o layout que `nf_relatorio.montar_csv` produz.
                planilha = nf_relatorio.montar_csv(pedidos)
                ext = "csv"
            seq += 1
            blocos.append(
                BlocoFaturador(
                    faturador_id=fid,
                    numeros=[m.numero for m in chunk],
                    planilha=planilha,
                    nome_arquivo=f"nf_avulsa_{ts}_{seq}.{ext}",
                )
            )

    logger.info(
        "nf_emissao_por_faturador",
        blocos=len(blocos),
        pedidos_ok=len(montados),
        pulados=len(pulados),
    )
    return ResultadoPorFaturador(blocos=blocos, pulados=pulados, avisos=_avisos(montados))


async def gerar_os_que_podem[T](
    gerar: Callable[[AsyncSession, list[str]], Awaitable[T]],
    session: AsyncSession,
    numeros: Iterable[str],
) -> tuple[T, dict[str, str]]:
    """O `gerar` (uma das `gerar_*` daqui) sem cair pela DUIMP não lida (M-406, item 5): ela vai
    para o log e segura só os pedidos que dependem dela, devolvidos à parte com o motivo, sem
    marca."""
    numeros = [str(n).strip() for n in numeros]
    esperam: dict[str, str] = {}
    while True:
        try:
            return await gerar(session, [n for n in numeros if n not in esperam]), esperam
        except DuimpNaoLidaError as e:
            if e.numeros <= esperam.keys():
                raise
            esperam |= _anotar_nao_lida(e)


def _anotar_nao_lida(e: DuimpNaoLidaError) -> dict[str, str]:
    logger.exception("nf_duimp_nao_lida", pedidos=sorted(e.numeros), motivo=str(e))
    return dict.fromkeys(e.numeros, str(e))


async def esperam_a_duimp(
    session: AsyncSession, numeros: list[str], *, etiqueta: bool = False
) -> dict[str, str]:
    """M-406, item 5: dos `numeros`, os que dependem da DUIMP que não dá para ler agora, com o
    motivo. É para os robôs, antes do corte das vagas: quem espera não toma a vaga dos outros e
    volta na passada seguinte. Com a "Só o produto" desligada: ninguém, sem consulta."""
    regra = regra_duimp_em_vigor()
    if not regra.so_produto or not numeros:
        return {}
    _, por_pedido, faturadores = await _itens_e_faturadores(session, numeros)
    try:
        await _duimp_so_dos_que_levam(
            session, por_pedido, faturadores, regra, etiqueta=etiqueta
        )
    except DuimpNaoLidaError as e:
        return _anotar_nao_lida(e)
    return {}


async def gerar_etiqueta_upseller(
    session: AsyncSession, numeros: list[str]
) -> ResultadoEtiqueta:
    """Gera a planilha de IMPORTAÇÃO da ETIQUETA no Upseller (fluxo ML): a NF já
    saiu do Bling no faturamento, então o Upseller entra só pra puxar a etiqueta
    — o pedido é importado como loja avulsa com **NF-e=NÃO** (senão o Upseller
    emitiria uma 2ª NF). Um bloco por cadastro de ETIQUETA (o AdsPower do comando
    vem do cadastro Etiqueta, não do faturador). PULA:
      - pedido cujo faturador é 'upseller' (já entrou no Upseller com NF-e=SIM no
        fluxo normal — nada a reimportar);
      - pedido cujo cadastro de Etiqueta não é 'upseller' (Amazon ou sem cadastro
        — a etiqueta sai por outro caminho)."""
    numeros = [n for n in (str(x).strip() for x in numeros) if n]
    if not numeros:
        return ResultadoEtiqueta(blocos=[], pulados=[])

    montados, pulados, faturadores = await _montar_pedidos(session, numeros, etiqueta=True)
    etiquetas = await _carregar_etiquetas(
        session, {m.etiqueta_id for m in montados if m.etiqueta_id}
    )

    # Agrupa por cadastro de Etiqueta preservando a ordem; separa por faturador
    # (o nome da loja avulsa no Upseller vem do faturador).
    por_etq: dict[tuple[UUID, UUID, str | None], list[_PedidoMontado]] = {}
    for m in montados:
        etq = etiquetas.get(m.etiqueta_id) if m.etiqueta_id else None
        fat = faturadores.get(m.faturador_id)
        if etq is None or etq.modo != "upseller":
            pulados.append(PedidoPulado(m.numero, "etiqueta não é upseller"))
            continue
        if fat is not None and fat.modo == "upseller":
            pulados.append(PedidoPulado(m.numero, "faturador upseller já importa"))
            continue
        por_etq.setdefault((m.etiqueta_id, m.faturador_id, m.plataforma), []).append(m)

    ts = datetime.now(_BRT).strftime("%Y%m%d_%H%M%S")
    blocos: list[BlocoEtiqueta] = []
    seq = 0
    for (eid, fid, _plat), grupo in por_etq.items():
        etq = etiquetas[eid]
        for chunk in _chunks_por_limite(grupo, "upseller"):
            pedidos = [(m.info, _linhas_upseller(m)) for m in chunk]
            planilha = nf_upseller.montar_xlsx(
                nf_upseller.LOJA_AVULSA, pedidos, emitir_nfe=False
            )
            seq += 1
            blocos.append(
                BlocoEtiqueta(
                    etiqueta_id=eid,
                    ads_power=etq.ads_power,
                    numeros=[m.numero for m in chunk],
                    planilha=planilha,
                    nome_arquivo=f"nf_etiqueta_{ts}_{seq}.xlsx",
                )
            )

    logger.info(
        "nf_emissao_etiqueta_upseller",
        blocos=len(blocos),
        pedidos_ok=sum(len(b.numeros) for b in blocos),
        pulados=len(pulados),
    )
    return ResultadoEtiqueta(blocos=blocos, pulados=pulados)


def nome_arquivo() -> str:
    ts = datetime.now(_BRT).strftime("%Y%m%d_%H%M%S")
    return f"nf_avulsa_{ts}.csv"
