# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do listings_import.
"""Anúncios por variação (M-157, 29/11/2026): o coletor que guarda TODAS as
variações de todas as contas, com e sem vínculo, em `listing_variations`.

Pedido do dono (Prévia 58, aprovada em 28/11/2026): "uma linha por variação
que existe na loja", com o status na loja e o "visto em"; numa leitura
completa da conta, o que não veio fica "sumiu da loja" com a data.

COMO FUNCIONA — gravação PASSIVA, ouvindo as leituras que já existem:

- `coletor_de_leitura(...)` abre uma leitura (`listing_leituras`) e devolve o
  coletor; `coletor.espelhar(client)` devolve o MESMO cliente embrulhado num
  proxy fino que repassa tudo e só copia para o coletor cada item que o
  `list_listings` (e, no TikTok, o `search_products`) já entrega a quem lê.
  Quem lê recebe exatamente o que receberia sem o coletor. Duas ajudas do
  leitor, só para o coletor e na MESMA chamada: o corpo inteiro do item do ML
  (`ao_ler_corpo`: a variação sem SKU, que a lista pula) e, na Shopee, a
  passada pelos anúncios "em revisão" (`ao_ler_em_revisao`: REVIEWING não vem
  na lista de hoje e, sem ela, "sumiria").
- O coletor grava numa sessão PRÓPRIA, em lotes de 500. Erro de banco só vai ao
  log: ele para de gravar, a leitura fecha como "erro ao gravar" e NADA muda na
  leitura, no vínculo, na `listings`, no preço nem no estoque. O Flex não lê
  esta tabela (P-119).
- "Sumiu da loja" (`sumiu_em`) só é marcado quando a leitura se declara
  completa (o leitor diz que foi até o fim, sem erro, timeout nem corte) e a
  plataforma está em `PLATAFORMAS_MARCA_SUMIU`. Válvula de UMA leitura: se o
  sumiço passar de max(50, 30%) das linhas vivas da conta, ou se a leitura
  não trouxe nenhum anúncio, essas linhas ganham só o `faltou_em` (a leitura
  fecha "incompleta", com o motivo) e a leitura inteira SEGUINTE confirma:
  o que segue sem vir fica "sumiu da loja" com a data em que faltou pela 1ª
  vez — a válvula segura uma leitura, nunca a conta para sempre. Qualquer
  leitura em que a linha aparece tira o `faltou_em`. A marca não é o
  `morto_desde`: não mexe em vínculo nem em envio. Se voltar, sai.

Ids como no `product_links`, para casar com o vínculo: ML item e variação
(vazia sem variação), Shopee item e modelo ("0" sem modelo, P-103), TikTok
produto e SKU, Temu goodsId e skuId, Magalu o SKU cru, Carrefour a oferta,
Amazon o seller-SKU e o ASIN.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import text

from app.config import get_settings
from app.models import IntegrationPlatform
from app.services.anuncios_inativos import ChavesExcluidas, chaves_excluidas
from app.services.anuncios_lixeira import Lixeira, lixeira_da_conta

logger = structlog.get_logger()

P = IntegrationPlatform

# Liberação por etapa (item 6 do pedido): constante de código, sem `.env`.
# Fora daqui o coletor não faz nada (nem abre leitura) e o cliente sai do
# `espelhar` sem proxy.
PLATAFORMAS_COLETA: frozenset[IntegrationPlatform] = frozenset({P.SHOPEE, P.ML, P.AMAZON})

# Onde a leitura completa marca "sumiu da loja". O ML fica de fora até a
# conferência dos 960 vínculos vivos do ML com envio pulado (pausado, em
# revisão, inativo): se algum desses status não vier no `search_type=scan`,
# a marca diria "sumiu" de anúncio que existe (plano §4.4).
PLATAFORMAS_MARCA_SUMIU: frozenset[IntegrationPlatform] = frozenset({P.SHOPEE, P.AMAZON})

ORIGENS = frozenset(
    {"atualizar_por_conta", "atualizar", "vincular", "varredura_10h", "shopee_1h30", "importar"}
)

# M-815 (13/12/2026): a "hora da última leitura" de cada conta vale para TODAS as plataformas. As
# que não guardam as variações (TikTok, Temu, Magalu, Carrefour…) passam a abrir e fechar a linha
# da `listing_leituras` (início, fim, resultado), sem gravar nenhuma variação e sem marcar nada
# como "sumiu da loja". Os números da leitura delas ficam em 0 (o "lidos" do Atualizar continua
# vindo do Vincular).
# A leitura PARCIAL (o "Anúncios novos" do Atualizar, que só lê o que mudou desde a última
# leitura) fecha SEMPRE como "incompleta": não marca "sumiu" no que não veio.
MOTIVO_PARCIAL = "leitura só dos anúncios novos ou alterados desde a última leitura"

LOTE = 500
# Válvula do "sumiu": mais que isto de uma vez (ou leitura "inteira" que não
# trouxe NENHUM anúncio) não é marcado NESTA leitura — fica com `faltou_em` e
# a próxima leitura inteira confirma (marca o que seguir sem vir).
VALVULA_MINIMO = 50
VALVULA_FRACAO = 0.30
# O status "em revisão" da Shopee (a passada a mais que só o coletor recebe).
REVISAO_SHOPEE = "REVIEWING"
# Fechar uma leitura que terminou por cancelamento (timeout do arq / da conta)
# não pode segurar quem cancelou.
FECHAR_CANCELADA_TIMEOUT_S = 10.0
LEITURA_ORFA_HORAS = 3
LEITURAS_GUARDADAS_DIAS = 90


def _schema() -> str:
    return get_settings().database_schema


def _txt(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _int(v: Any) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None


# ---------------------------------------------------------------- extração


def _sku_ml(obj: dict) -> str | None:
    """A mesma prioridade do `_iter_ml_variants`: SELLER_SKU (value_name →
    value) → seller_custom_field → sku."""
    for attr in obj.get("attributes") or []:
        if isinstance(attr, dict) and (attr.get("id") or "").upper() == "SELLER_SKU":
            v = _txt(attr.get("value_name") or attr.get("value"))
            if v:
                return v
            break
    return _txt(obj.get("seller_custom_field")) or _txt(obj.get("sku"))


def _status_ml(body: dict) -> str:
    status = (body.get("status") or "").lower() or "active"
    return status if status in {"active", "paused", "closed", "under_review", "inactive"} else (
        "inactive"
    )


def linhas_do_corpo_ml(body: dict) -> list[dict]:
    """Todas as variações do item do ML — com e sem SKU (o `_iter_ml_variants`
    pula a sem SKU; o item com TODAS sem SKU não sairia de lá)."""
    from app.services.marketplaces.ml import _map_ml_listing_type

    item_id = _txt(body.get("id"))
    if not item_id:
        return []
    sub = body.get("sub_status")
    detalhe = ",".join(str(s) for s in sub if s) if isinstance(sub, list) else _txt(sub)
    base = {
        "external_id": item_id,
        "titulo": _txt(body.get("title")),
        "status": _status_ml(body),
        "status_loja": _txt(body.get("status")),
        "status_detalhe": detalhe or None,
        "listing_type": _map_ml_listing_type(body.get("listing_type_id")),
    }
    variacoes = [v for v in body.get("variations") or [] if isinstance(v, dict)]
    if not variacoes:
        return [
            {
                **base,
                "variation_id": None,
                "sku_loja": _sku_ml(body),
                "variacao_nome": None,
                "estoque_loja": _int(body.get("available_quantity")),
            }
        ]
    out = []
    for v in variacoes:
        vid = _txt(v.get("id"))
        if not vid:
            continue
        combo = " / ".join(
            (a.get("value_name") or "").strip()
            for a in v.get("attribute_combinations") or []
            if isinstance(a, dict) and (a.get("value_name") or "").strip()
        )
        out.append(
            {
                **base,
                "variation_id": vid,
                "sku_loja": _sku_ml(v),
                "variacao_nome": combo or None,
                "estoque_loja": _int(v.get("available_quantity")),
            }
        )
    return out


def linhas_do_produto_tiktok(p: dict) -> list[dict]:
    """Um produto da busca do TikTok (`search_products`) → uma linha por SKU.
    Rascunho e falha (DRAFT/FAILED) entram com o status (item 4)."""
    from app.services.marketplaces.tiktok import _tiktok_status_to_listing

    pid = _txt(p.get("product_id"))
    if not pid:
        return []
    out = []
    for sku in p.get("skus") or []:
        if not isinstance(sku, dict):
            continue
        sid = _txt(sku.get("id"))
        if not sid:
            continue
        out.append(
            {
                "external_id": pid,
                "variation_id": sid,
                "sku_loja": _txt(sku.get("seller_sku")),
                "titulo": _txt(p.get("title")),
                "variacao_nome": None,
                "estoque_loja": _int(sku.get("stock")),
                "status": _tiktok_status_to_listing(p.get("status")),
                "status_loja": _txt(p.get("status")),
            }
        )
    return out


def linha_do_item(platform: IntegrationPlatform, norm: dict) -> dict | None:
    """Um item já normalizado pelo `list_listings` da plataforma → a linha."""
    ext = _txt(norm.get("external_id"))
    if not ext:
        return None
    raw = norm.get("raw") if isinstance(norm.get("raw"), dict) else {}
    linha: dict[str, Any] = {
        "external_id": ext,
        "variation_id": _txt(norm.get("variation_id")),
        "sku_loja": _txt(norm.get("sku")),
        "titulo": _txt(norm.get("title")),
        "variacao_nome": None,
        "estoque_loja": _int(norm.get("stock")),
        "status": _txt(norm.get("status")),
        "status_loja": None,
        "listing_type": _txt(norm.get("listing_type")),
    }
    if platform == P.SHOPEE:
        it = raw.get("item") if isinstance(raw.get("item"), dict) else raw
        model = raw.get("model") if isinstance(raw.get("model"), dict) else None
        linha["titulo"] = _txt(it.get("item_name")) or linha["titulo"]
        linha["status_loja"] = _txt(it.get("item_status"))
        if (linha["status_loja"] or "").upper() == REVISAO_SHOPEE:
            # O leitor de hoje chama de "inactive" o que não conhece.
            linha["status"] = "under_review"
        if model is not None:
            linha["variacao_nome"] = _txt(model.get("model_name"))
        if not linha["variation_id"]:
            linha["variation_id"] = "0"
    elif platform == P.TIKTOK:
        linha["status_loja"] = _txt(raw.get("status"))
    elif platform == P.TEMU:
        linha["titulo"] = _txt(raw.get("goodsName")) or linha["titulo"]
        linha["variacao_nome"] = _txt(raw.get("specName"))
        linha["status_loja"] = _txt(raw.get("skuStatus"))
    elif platform == P.MAGALU:
        # Magalu: o portfólio não traz estoque (fica NULL, não 0).
        linha["estoque_loja"] = None
        linha["status_loja"] = _txt(raw.get("status"))
    elif platform == P.CARREFOUR:
        linha["status_loja"] = "active" if raw.get("active") is True else "inactive"
    elif platform == P.AMAZON:
        linha["status_loja"] = _txt(norm.get("status_loja"))
        linha["asin"] = _txt(norm.get("asin")) or linha["variation_id"]
        linha["asin_pai"] = _txt(norm.get("asin_pai"))
    elif platform == P.ML:
        # ML vem pelo corpo inteiro (`linhas_do_corpo_ml`); aqui só o que sobrar.
        linha["status_loja"] = _txt(raw.get("status"))
    return linha


def linha_sem_modelos_shopee(it: dict) -> dict | None:
    """Anúncio da Shopee com variação cujos modelos não vieram (falha do
    `get_model_list` ou lista vazia): uma linha do ANÚNCIO, marcada
    `variacoes_nao_lidas` (M-163 item 5)."""
    from app.services.marketplaces.shopee import _shopee_status_to_listing

    ext = _txt(it.get("item_id"))
    if not ext:
        return None
    status_loja = _txt(it.get("item_status")) or _txt(it.get("_status_busca"))
    return {
        "external_id": ext,
        "variation_id": None,
        "sku_loja": _txt(it.get("item_sku")),
        "titulo": _txt(it.get("item_name")),
        "variacao_nome": None,
        "estoque_loja": None,
        "status": (
            "under_review"
            if (status_loja or "").upper() == REVISAO_SHOPEE
            else _shopee_status_to_listing(status_loja)
        ),
        "status_loja": status_loja,
        "variacoes_nao_lidas": True,
    }


_COLUNAS = (
    ("external_id", "text"),
    ("variation_id", "text"),
    ("sku_loja", "text"),
    ("titulo", "text"),
    ("variacao_nome", "text"),
    ("estoque_loja", "integer"),
    ("status", "text"),
    ("status_loja", "text"),
    ("status_detalhe", "text"),
    ("listing_type", "text"),
    ("asin", "text"),
    ("asin_pai", "text"),
    ("variacoes_nao_lidas", "boolean"),
)


def leitura_inteira(client: Any) -> bool:
    """O leitor diz que leu a conta até o fim? (`leitura_inteira` nos leitores
    novos; `listagem_completa` no ML e no TikTok.) Sem dizer = não."""
    alvo = client
    if isinstance(alvo, ClienteEspelhado):
        return alvo.leitura_inteira
    interno = getattr(alvo, "cliente", None)  # TemuListaPorProduto
    if interno is not None and not hasattr(alvo, "leitura_inteira"):
        return leitura_inteira(interno)
    valor = getattr(alvo, "leitura_inteira", None)
    if valor is None:
        valor = getattr(alvo, "listagem_completa", None)
    return valor is True


# ---------------------------------------------------------------- o coletor


class ColetorVariacoes:
    """Ouve UMA leitura de UMA conta. Nenhum método levanta para quem lê."""

    def __init__(
        self,
        integration_id: UUID,
        platform: IntegrationPlatform,
        *,
        origem: str,
        job_id: UUID | None = None,
    ) -> None:
        self.integration_id = integration_id
        self.platform = platform
        self.origem = origem if origem in ORIGENS else "vincular"
        self.job_id = job_id
        self.ativo = platform in PLATAFORMAS_COLETA
        # M-815: só a linha da leitura (hora e resultado), sem as variações.
        self.so_registro = not self.ativo
        self.registro_id: UUID | None = None
        # M-815: leitura só dos novos (fecha sempre como incompleta).
        self.parcial = False
        self.leitura_id: UUID | None = None
        self.iniciou_em = None
        self.lidas = 0
        self.novas = 0
        self.voltaram = 0
        self.sumiram = 0
        self.erro_gravar: str | None = None
        self.resultado: str | None = None
        self.motivo: str | None = None
        self._completa: bool | None = None
        self._erro_leitura: str | None = None
        self._motivo_leitura: str | None = None
        self._buffer: dict[tuple[str, str], dict] = {}
        self._vistos: set[tuple[str, str]] = set()
        # Shopee: anúncios cujos modelos vieram (a linha "variações não lidas"
        # deles sai) e os que ficaram sem modelos (as linhas deles não somem).
        self._com_modelos: set[str] = set()
        self._sem_modelos: set[str] = set()
        # ML: itens que já vieram pelo corpo inteiro (`ver_corpo_ml`); as
        # linhas normalizadas deles (que pulam a variação sem SKU) não contam.
        self._corpos_ml: set[str] = set()
        # M-465: os anúncios apagados da base nesta conta e as linhas inativas deles que vieram.
        self._excluidos: ChavesExcluidas | None = None
        self._puladas: dict[str, list[dict]] = {}
        # M-813: os anúncios na lixeira do Estoque › Anúncios (só voltam se alguém restaurar).
        self._lixeira: Lixeira | None = None

    # ---- quem lê diz como terminou

    def terminar(
        self, *, completa: bool, erro: str | None = None, motivo: str | None = None
    ) -> None:
        """Chamado por quem leu, ao fim: a leitura foi inteira? Erro tratado
        (o adaptador do Vincular engole a exceção e devolve `error`) vai em
        `erro`. Sem chamar, a leitura fecha como incompleta."""
        self._completa = bool(completa)
        self._erro_leitura = _txt(erro)
        self._motivo_leitura = _txt(motivo)

    # ---- espelho

    def espelhar(self, client: Any) -> Any:
        if not self.ativo or client is None:
            return client
        from app.services.marketplaces.temu import TemuListaPorProduto

        if isinstance(client, TemuListaPorProduto):
            # A lista grava por produto; o coletor precisa por SKU: espelha o
            # leitor de SKUs que fica dentro dele.
            return TemuListaPorProduto(ClienteEspelhado(client.cliente, self))
        return ClienteEspelhado(client, self)

    # ---- o que chega

    async def ver(self, norm: dict) -> None:
        if not self.ativo:
            return
        try:
            linha = linha_do_item(self.platform, norm)
            if linha is not None and self.platform == P.ML and (
                linha["external_id"] in self._corpos_ml
            ):
                return
            if linha is not None:
                if self.platform == P.SHOPEE and norm.get("variation_id") not in (None, "", "0"):
                    self._com_modelos.add(linha["external_id"])
                await self._guardar(linha)
        except Exception as e:  # noqa: BLE001 — o coletor nunca muda a leitura
            self._quebrar("extrair", e)

    async def ver_corpo_ml(self, body: dict) -> None:
        if not self.ativo:
            return
        try:
            linhas = linhas_do_corpo_ml(body)
            if linhas:
                self._corpos_ml.add(linhas[0]["external_id"])
            for linha in linhas:
                await self._guardar(linha)
        except Exception as e:  # noqa: BLE001
            self._quebrar("extrair", e)

    async def ver_produto_tiktok(self, p: dict) -> None:
        if not self.ativo:
            return
        try:
            for linha in linhas_do_produto_tiktok(p):
                await self._guardar(linha)
        except Exception as e:  # noqa: BLE001
            self._quebrar("extrair", e)

    async def sem_modelos_shopee(self, it: dict) -> None:
        if not self.ativo:
            return
        try:
            linha = linha_sem_modelos_shopee(it)
            if linha is not None:
                self._sem_modelos.add(linha["external_id"])
                await self._guardar(linha)
        except Exception as e:  # noqa: BLE001
            self._quebrar("extrair", e)

    def _quebrar(self, etapa: str, e: BaseException) -> None:
        self.ativo = False
        self._buffer.clear()
        self.erro_gravar = self.erro_gravar or f"{etapa}: {type(e).__name__}: {e}"[:300]
        logger.warning(
            "anuncios_variacoes_coletor_parou",
            integration_id=str(self.integration_id),
            platform=self.platform.value,
            etapa=etapa,
            err=str(e)[:300],
        )

    async def _guardar(self, linha: dict) -> None:
        chave = (linha["external_id"], linha.get("variation_id") or "")
        if chave in self._vistos:
            return
        ext = linha["external_id"]
        if self._lixeira and self._lixeira.tem(self.platform, ext, linha.get("variation_id")):
            # Fora também do "sumiu da loja": a linha não existe mais na tabela.
            return
        if self._excluidos and await self._excluidos.pular(ext, linha.get("status")):
            self._puladas.setdefault(ext, []).append(linha)
            return
        for pulada in self._puladas.pop(ext, ()):
            # Uma variação viva basta: o anúncio volta com todas.
            await self._guardar(pulada)
        self._vistos.add(chave)
        self._buffer[chave] = linha
        if len(self._buffer) >= LOTE:
            await self._gravar_lote()

    # ---- banco (sessão própria)

    async def _abrir(self) -> None:
        if self.so_registro:
            await self._abrir_registro()
            return
        if not self.ativo:
            return
        from app.db import session_scope

        s = _schema()
        try:
            async with session_scope() as db:
                await db.execute(text("SET LOCAL lock_timeout = '5s'"))
                self._excluidos = await chaves_excluidas(db, self.integration_id)
                self._lixeira = await lixeira_da_conta(db, self.integration_id)
                # Leitura que nunca fechou (processo morto): fecha como erro.
                await db.execute(
                    text(
                        f'UPDATE "{s}".listing_leituras SET resultado = \'erro\','
                        " motivo = 'interrompida (o processo parou antes do fim)',"
                        " terminou_em = now()"
                        " WHERE integration_id = :i AND resultado = 'em_andamento'"
                        f" AND iniciou_em < now() - interval '{LEITURA_ORFA_HORAS} hours'"
                    ),
                    {"i": self.integration_id},
                )
                await db.execute(
                    text(
                        f'DELETE FROM "{s}".listing_leituras WHERE integration_id = :i'
                        f" AND iniciou_em < now() - interval '{LEITURAS_GUARDADAS_DIAS} days'"
                    ),
                    {"i": self.integration_id},
                )
                row = (
                    await db.execute(
                        text(
                            f'INSERT INTO "{s}".listing_leituras'
                            " (integration_id, platform, origem, job_id)"
                            f' VALUES (:i, CAST(:p AS "{s}".integration_platform), :o, :j)'
                            " RETURNING id, iniciou_em"
                        ),
                        {
                            "i": self.integration_id,
                            "p": self.platform.value,
                            "o": self.origem,
                            "j": self.job_id,
                        },
                    )
                ).one()
            self.leitura_id, self.iniciou_em = row[0], row[1]
        except Exception as e:  # noqa: BLE001
            self._quebrar("abrir", e)

    async def _gravar_lote(self) -> None:
        if not self._buffer or not self.ativo or self.leitura_id is None:
            self._buffer.clear()
            return
        from app.db import session_scope

        # Ordenado pela chave: duas leituras da mesma conta ao mesmo tempo
        # (rodada da Shopee × Vincular) não se travam uma na outra.
        lote = [self._buffer[k] for k in sorted(self._buffer)]
        self._buffer = {}
        s = _schema()
        colunas = ", ".join(nome for nome, _t in _COLUNAS)
        arrays = ", ".join(f"CAST(:{nome} AS {tipo}[])" for nome, tipo in _COLUNAS)
        atualiza = ", ".join(
            f"{nome} = EXCLUDED.{nome}" for nome, _t in _COLUNAS
            if nome not in ("external_id", "variation_id")
        )
        try:
            async with session_scope() as db:
                await db.execute(text("SET LOCAL lock_timeout = '5s'"))
                # M-813: a lixeira lida de novo na hora de gravar — quem excluiu no meio da
                # leitura não vê a linha voltar.
                self._lixeira = await lixeira_da_conta(db, self.integration_id)
                lote = [
                    x
                    for x in lote
                    if not self._lixeira.tem(self.platform, x["external_id"], x.get("variation_id"))
                ]
                params: dict[str, Any] = {
                    nome: [linha.get(nome) for linha in lote] for nome, _t in _COLUNAS
                }
                params["variacoes_nao_lidas"] = [bool(x) for x in params["variacoes_nao_lidas"]]
                params.update(i=self.integration_id, p=self.platform.value, leitura=self.leitura_id)
                voltaram = await db.execute(
                    text(
                        f'UPDATE "{s}".listing_variations lv SET sumiu_em = NULL'
                        " FROM unnest(CAST(:external_id AS text[]), CAST(:variation_id AS text[]))"
                        " AS d(external_id, variation_id)"
                        " WHERE lv.integration_id = :i AND lv.sumiu_em IS NOT NULL"
                        " AND lv.external_id = d.external_id"
                        " AND COALESCE(lv.variation_id, '') = COALESCE(d.variation_id, '')"
                    ),
                    {"i": self.integration_id, "external_id": params["external_id"],
                     "variation_id": params["variation_id"]},
                )
                inseridos = (
                    await db.execute(
                        text(
                            f'INSERT INTO "{s}".listing_variations'
                            f" (integration_id, platform, {colunas}, leitura_id,"
                            " primeira_vez_em, visto_em, updated_at)"
                            f' SELECT :i, CAST(:p AS "{s}".integration_platform), d.*, :leitura,'
                            " now(), now(), now()"
                            f" FROM unnest({arrays}) AS d({colunas})"
                            " ON CONFLICT (integration_id, platform, external_id,"
                            " (COALESCE(variation_id, '')))"
                            f" DO UPDATE SET {atualiza}, leitura_id = EXCLUDED.leitura_id,"
                            " visto_em = now(), sumiu_em = NULL, faltou_em = NULL,"
                            " updated_at = now()"
                            " RETURNING (xmax = 0)"
                        ),
                        params,
                    )
                ).scalars().all()
            self.voltaram += voltaram.rowcount or 0
            self.novas += sum(1 for x in inseridos if x)
            self.lidas += len(lote)
        except Exception as e:  # noqa: BLE001 — o coletor nunca muda a leitura
            self._quebrar("gravar", e)

    async def _abrir_registro(self) -> None:
        """M-815: só a linha da leitura (a hora), para a plataforma que não guarda as variações.
        Erro só vai ao log: a leitura segue igual."""
        from app.db import session_scope

        s = _schema()
        try:
            async with session_scope() as db:
                await db.execute(text("SET LOCAL lock_timeout = '5s'"))
                await db.execute(
                    text(
                        f'UPDATE "{s}".listing_leituras SET resultado = \'erro\','
                        " motivo = 'interrompida (o processo parou antes do fim)',"
                        " terminou_em = now()"
                        " WHERE integration_id = :i AND resultado = 'em_andamento'"
                        f" AND iniciou_em < now() - interval '{LEITURA_ORFA_HORAS} hours'"
                    ),
                    {"i": self.integration_id},
                )
                row = (
                    await db.execute(
                        text(
                            f'INSERT INTO "{s}".listing_leituras'
                            " (integration_id, platform, origem, job_id)"
                            f' VALUES (:i, CAST(:p AS "{s}".integration_platform), :o, :j)'
                            " RETURNING id"
                        ),
                        {
                            "i": self.integration_id,
                            "p": self.platform.value,
                            "o": self.origem,
                            "j": self.job_id,
                        },
                    )
                ).one()
            self.registro_id = row[0]
        except Exception as e:  # noqa: BLE001 — a hora da leitura é extra
            logger.warning(
                "anuncios_leitura_registro_falhou",
                integration_id=str(self.integration_id),
                platform=self.platform.value,
                err=str(e)[:300],
            )

    async def _fechar_registro(self) -> None:
        if self.registro_id is None:
            return
        from app.db import session_scope

        s = _schema()
        try:
            async with session_scope() as db:
                await db.execute(text("SET LOCAL lock_timeout = '5s'"))
                await db.execute(
                    text(
                        f'UPDATE "{s}".listing_leituras SET terminou_em = now(),'
                        " resultado = :r, motivo = :m WHERE id = :id"
                    ),
                    {"r": self.resultado, "m": self.motivo, "id": self.registro_id},
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "anuncios_leitura_registro_fechar_falhou",
                integration_id=str(self.integration_id),
                err=str(e)[:300],
            )

    def _decidir(self, exc: BaseException | None) -> tuple[str, str | None]:
        """Como a leitura terminou (antes da válvula do "sumiu")."""
        decidido = self._decidir_sem_parcial(exc)
        if self.parcial and decidido[0] == "lida_inteira":
            # M-815: a leitura só dos novos nunca é "inteira" (nada vira "sumiu da loja").
            return "incompleta", MOTIVO_PARCIAL
        return decidido

    def _decidir_sem_parcial(self, exc: BaseException | None) -> tuple[str, str | None]:
        if exc is not None:
            if isinstance(exc, (asyncio.CancelledError, TimeoutError)):
                return "incompleta", "cortada no limite de tempo"
            return "erro", f"{type(exc).__name__}: {exc}"[:300]
        if self.erro_gravar:
            return "erro", f"erro ao gravar ({self.erro_gravar})"[:300]
        if self._erro_leitura:
            return "erro", self._erro_leitura[:300]
        if self._completa:
            return "lida_inteira", None
        return "incompleta", self._motivo_leitura or "o leitor não leu a conta até o fim"

    async def _fechar(self, exc: BaseException | None) -> None:
        """Grava o que falta, decide o resultado e, se puder, marca o que
        sumiu. Nunca levanta."""
        if self.leitura_id is None:
            # Nada a gravar (plataforma fora da coleta, ou a leitura não
            # abriu): o resultado fica só em memória, para quem leu saber como
            # a leitura terminou (M-160: os detalhes por conta do Atualizar
            # por conta). Nenhuma marca de "sumiu".
            self.resultado, self.motivo = self._decidir(exc)
            if self.registro_id is not None:
                # M-815: a hora da leitura da plataforma que não guarda as variações.
                cancelada = isinstance(exc, (asyncio.CancelledError, TimeoutError))
                try:
                    if cancelada:
                        await asyncio.wait_for(self._fechar_registro(), FECHAR_CANCELADA_TIMEOUT_S)
                    else:
                        await self._fechar_registro()
                except BaseException as e:  # noqa: BLE001
                    logger.warning(
                        "anuncios_leitura_registro_fechar_falhou",
                        integration_id=str(self.integration_id),
                        err=f"{type(e).__name__}: {e}"[:300],
                    )
                    if isinstance(e, asyncio.CancelledError) and not cancelada:
                        raise
            return
        cancelada = isinstance(exc, (asyncio.CancelledError, TimeoutError))
        try:
            if cancelada:
                await asyncio.wait_for(self._fechar_dentro(exc), FECHAR_CANCELADA_TIMEOUT_S)
            else:
                await self._fechar_dentro(exc)
        except BaseException as e:  # noqa: BLE001 — inclusive um 2º cancelamento
            logger.warning(
                "anuncios_variacoes_fechar_falhou",
                integration_id=str(self.integration_id),
                err=f"{type(e).__name__}: {e}"[:300],
            )
            if isinstance(e, asyncio.CancelledError) and not cancelada:
                raise

    async def _marcar_sumiu(
        self, db: Any, s: str, resultado: str, motivo: str | None
    ) -> tuple[str, str | None, int]:
        """Leitura inteira: o que não veio fica "sumiu da loja" (pedido, item 3).

        Válvula de UMA leitura: falta grande demais (mais de max(50, 30%) das
        vivas) ou leitura que não trouxe nenhum anúncio não marca NESTA
        leitura — as linhas ganham `faltou_em` e a leitura fecha "incompleta".
        A leitura inteira seguinte confirma: a linha com `faltou_em` que de
        novo não veio fica "sumiu da loja" com a data em que faltou pela 1ª
        vez. Qualquer leitura em que ela aparece tira o `faltou_em`. Assim a
        válvula segura uma leitura (contra uma resposta errada da loja), nunca
        a conta para sempre."""
        filtro = (
            "integration_id = :i AND sumiu_em IS NULL AND visto_em < :inicio"
            " AND NOT (external_id = ANY(CAST(:prot AS text[])))"
        )
        args = {
            "i": self.integration_id,
            "inicio": self.iniciou_em,
            "prot": sorted(self._sem_modelos),
        }
        vivas, some, confirmadas = (
            await db.execute(
                text(
                    "SELECT count(*) FILTER (WHERE sumiu_em IS NULL),"
                    f" count(*) FILTER (WHERE {filtro}),"
                    f" count(*) FILTER (WHERE {filtro} AND faltou_em IS NOT NULL)"
                    f' FROM "{s}".listing_variations WHERE integration_id = :i'
                ),
                args,
            )
        ).one()
        sumiram = 0
        if confirmadas:
            # Faltaram numa leitura inteira anterior (a válvula segurou) e
            # seguem sem vir: agora é sumiço confirmado.
            r = await db.execute(
                text(
                    f'UPDATE "{s}".listing_variations SET sumiu_em = faltou_em,'
                    f" faltou_em = NULL, updated_at = now() WHERE {filtro}"
                    " AND faltou_em IS NOT NULL"
                ),
                args,
            )
            sumiram += r.rowcount or 0
        novas = (some or 0) - (confirmadas or 0)
        if novas <= 0:
            return resultado, motivo, sumiram
        teto = max(VALVULA_MINIMO, int(VALVULA_FRACAO * (vivas or 0)))
        if self.lidas == 0 or novas > teto:
            await db.execute(
                text(
                    f'UPDATE "{s}".listing_variations SET faltou_em = now(),'
                    f" updated_at = now() WHERE {filtro} AND faltou_em IS NULL"
                ),
                args,
            )
            if self.lidas == 0:
                # A loja respondeu "nada" para uma conta que tinha anúncio
                # (relatório vazio, página vazia): pode não ser sumiço.
                motivo = (
                    f"a leitura não trouxe nenhum anúncio ({vivas} guardados) — conferir;"
                    " nada foi marcado agora: o que seguir sem vir na próxima leitura inteira"
                    " fica \"sumiu da loja\""
                )
            else:
                motivo = (
                    f"sumiço grande demais — conferir ({novas} de {vivas} variações"
                    " não vieram); nada foi marcado agora: o que seguir sem vir na próxima"
                    " leitura inteira fica \"sumiu da loja\""
                )
            if sumiram:
                motivo += f" ({sumiram} que já tinham faltado antes foram marcadas)"
            return "incompleta", motivo, sumiram
        r = await db.execute(
            text(
                f'UPDATE "{s}".listing_variations SET sumiu_em = now(),'
                f" updated_at = now() WHERE {filtro} AND faltou_em IS NULL"
            ),
            args,
        )
        sumiram += r.rowcount or 0
        return resultado, motivo, sumiram

    async def _fechar_dentro(self, exc: BaseException | None) -> None:
        from app.db import session_scope

        await self._gravar_lote()
        s = _schema()
        resultado, motivo = self._decidir(exc)
        sumiram = 0
        async with session_scope() as db:
            await db.execute(text("SET LOCAL lock_timeout = '5s'"))
            if self._com_modelos:
                # A linha "variações não lidas" do anúncio cujos modelos vieram agora.
                await db.execute(
                    text(
                        f'DELETE FROM "{s}".listing_variations WHERE integration_id = :i'
                        " AND variacoes_nao_lidas AND variation_id IS NULL"
                        " AND external_id = ANY(CAST(:ids AS text[]))"
                        " AND NOT (external_id = ANY(CAST(:sem AS text[])))"
                    ),
                    {
                        "i": self.integration_id,
                        "ids": sorted(self._com_modelos),
                        "sem": sorted(self._sem_modelos),
                    },
                )
            if self._sem_modelos:
                # O anúncio veio (só os modelos não): as linhas dele foram
                # vistas — a falta guardada de antes não vale mais.
                await db.execute(
                    text(
                        f'UPDATE "{s}".listing_variations SET faltou_em = NULL'
                        " WHERE integration_id = :i AND faltou_em IS NOT NULL"
                        " AND external_id = ANY(CAST(:sem AS text[]))"
                    ),
                    {"i": self.integration_id, "sem": sorted(self._sem_modelos)},
                )
            if resultado == "lida_inteira" and self.platform in PLATAFORMAS_MARCA_SUMIU:
                resultado, motivo, sumiram = await self._marcar_sumiu(db, s, resultado, motivo)
            await db.execute(
                text(
                    f'UPDATE "{s}".listing_leituras SET terminou_em = now(),'
                    " resultado = :r, motivo = :m, lidas = :lidas, novas = :novas,"
                    " voltaram = :voltaram, sumiram = :sumiram WHERE id = :id"
                ),
                {
                    "r": resultado,
                    "m": motivo,
                    "lidas": self.lidas,
                    "novas": self.novas,
                    "voltaram": self.voltaram,
                    "sumiram": sumiram,
                    "id": self.leitura_id,
                },
            )
        self.sumiram = sumiram
        self.resultado = resultado
        self.motivo = motivo

    def resumo(self) -> dict[str, Any]:
        """Para quem quer mostrar (M-160: os detalhes por conta)."""
        return {
            "leitura_id": str(self.leitura_id) if self.leitura_id else None,
            "resultado": self.resultado,
            "motivo": self.motivo,
            "lidas": self.lidas,
            "novas": self.novas,
            "voltaram": self.voltaram,
            "sumiram": self.sumiram,
        }


@asynccontextmanager
async def coletor_de_leitura(
    integration_id: UUID,
    platform: IntegrationPlatform,
    *,
    origem: str,
    job_id: UUID | None = None,
) -> AsyncIterator[ColetorVariacoes]:
    """Abre a leitura, entrega o coletor e fecha ao sair. A exceção de quem
    lê sobe intacta (a leitura fecha como erro/cortada, sem marcar nada)."""
    col = ColetorVariacoes(integration_id, platform, origem=origem, job_id=job_id)
    await col._abrir()
    try:
        yield col
    except BaseException as e:
        await col._fechar(e)
        raise
    await col._fechar(None)


# ---------------------------------------------------------------- o proxy


class ClienteEspelhado:
    """Repassa tudo ao cliente de verdade. Só `list_listings` (e, no TikTok,
    `search_products`) copiam para o coletor o que já entregam — quem lê
    recebe exatamente o mesmo."""

    def __init__(self, cliente: Any, coletor: ColetorVariacoes) -> None:
        self._cliente = cliente
        self._coletor = coletor
        self._extra_ok = True

    def __getattr__(self, nome: str) -> Any:
        valor = getattr(self._cliente, nome)
        if nome == "search_products" and self._coletor.platform == P.TIKTOK:
            return self._search_products_tiktok
        return valor

    @property
    def leitura_inteira(self) -> bool:
        if not self._extra_ok:
            return False
        if self._coletor.platform == P.SHOPEE and (
            getattr(self._cliente, "revisao_lida", None) is not True
        ):
            # Sem a passada "em revisão" a leitura não é inteira: o que está
            # em revisão "sumiria".
            return False
        return leitura_inteira(self._cliente)

    async def _search_products_tiktok(self, *args: Any, **kwargs: Any):
        res = await self._cliente.search_products(*args, **kwargs)
        try:
            produtos = res[0] if isinstance(res, tuple) else []
            for p in produtos or []:
                if isinstance(p, dict):
                    await self._coletor.ver_produto_tiktok(p)
        except Exception as e:  # noqa: BLE001
            self._coletor._quebrar("extrair", e)
        return res

    async def list_listings(self, *args: Any, **kwargs: Any) -> AsyncIterator[dict]:
        col = self._coletor
        plat = col.platform
        if plat == P.SHOPEE:
            if "item_status" in kwargs or kwargs.get("update_time_from") is not None:
                # Quem lê escolheu os status, ou só os novos (M-815): não leu a conta inteira.
                self._extra_ok = False
            elif col.ativo and _aceita(self._cliente.list_listings, "ao_ler_em_revisao"):
                # "Em revisão" (REVIEWING) não vem na lista de hoje: o leitor
                # faz uma passada a mais, entregue SÓ ao coletor, na MESMA
                # chamada (quem lê recebe exatamente o de hoje).
                kwargs["ao_ler_em_revisao"] = col.ver
        if plat == P.ML and _aceita(self._cliente.list_listings, "ao_ler_corpo"):
            proprio = kwargs.get("ao_ler_corpo")

            async def _ao_ler(body: dict) -> None:
                await col.ver_corpo_ml(body)
                if proprio is not None:
                    await proprio(body)

            kwargs["ao_ler_corpo"] = _ao_ler
        async for norm in self._cliente.list_listings(*args, **kwargs):
            # ML: o item que veio pelo corpo inteiro já foi guardado (o `ver`
            # ignora as linhas dele); sem o corpo, vale a linha normalizada.
            await col.ver(norm)
            yield norm
        if plat == P.SHOPEE:
            for it in getattr(self._cliente, "itens_sem_modelos", None) or []:
                await col.sem_modelos_shopee(it)


async def gravar_linhas_avulsas(
    integration_id: UUID, platform: IntegrationPlatform, linhas: list[dict]
) -> int:
    """M-815 "Um anúncio": grava as variações de UM anúncio lido agora, fora de uma leitura da
    conta (sem linha na `listing_leituras`: a hora da última leitura da conta não muda, e nada
    é marcado como "sumiu"). Só nas plataformas que guardam as variações. A linha que já existe
    fica com a leitura de antes (`leitura_id`). Erro só vai ao log. Devolve quantas gravou."""
    if platform not in PLATAFORMAS_COLETA or not linhas:
        return 0
    from app.db import session_scope

    vistas: dict[tuple[str, str], dict] = {}
    for linha in linhas:
        if linha and linha.get("external_id"):
            vistas[(linha["external_id"], linha.get("variation_id") or "")] = linha
    lote = [vistas[k] for k in sorted(vistas)]
    if not lote:
        return 0
    s = _schema()
    colunas = ", ".join(nome for nome, _t in _COLUNAS)
    arrays = ", ".join(f"CAST(:{nome} AS {tipo}[])" for nome, tipo in _COLUNAS)
    # O que a leitura de um anúncio só não traz (nome da variação e detalhe do status do ML, o
    # ASIN pai da Amazon) fica como a leitura inteira guardou: vazio não apaga.
    guarda = ("variacao_nome", "status_detalhe", "asin_pai")
    atualiza = ", ".join(
        (
            f"{nome} = COALESCE(EXCLUDED.{nome}, listing_variations.{nome})"
            if nome in guarda
            else f"{nome} = EXCLUDED.{nome}"
        )
        for nome, _t in _COLUNAS
        if nome not in ("external_id", "variation_id")
    )
    try:
        async with session_scope() as db:
            await db.execute(text("SET LOCAL lock_timeout = '5s'"))
            # M-813: o que está na lixeira do Estoque › Anúncios não volta para a lista por aqui.
            lixeira = await lixeira_da_conta(db, integration_id)
            lote = [
                x
                for x in lote
                if not lixeira.tem(platform, x["external_id"], x.get("variation_id"))
            ]
            if not lote:
                return 0
            params: dict[str, Any] = {
                nome: [linha.get(nome) for linha in lote] for nome, _t in _COLUNAS
            }
            params["variacoes_nao_lidas"] = [bool(x) for x in params["variacoes_nao_lidas"]]
            params.update(i=integration_id, p=platform.value)
            await db.execute(
                text(
                    f'INSERT INTO "{s}".listing_variations'
                    f" (integration_id, platform, {colunas}, leitura_id,"
                    " primeira_vez_em, visto_em, updated_at)"
                    f' SELECT :i, CAST(:p AS "{s}".integration_platform), d.*, NULL,'
                    " now(), now(), now()"
                    f" FROM unnest({arrays}) AS d({colunas})"
                    " ON CONFLICT (integration_id, platform, external_id,"
                    " (COALESCE(variation_id, '')))"
                    f" DO UPDATE SET {atualiza},"
                    " visto_em = now(), sumiu_em = NULL, faltou_em = NULL,"
                    " updated_at = now()"
                ),
                params,
            )
        return len(lote)
    except Exception as e:  # noqa: BLE001 — a lista da aba é extra; o vínculo segue
        logger.warning(
            "anuncios_variacoes_avulsas_falhou",
            integration_id=str(integration_id),
            platform=platform.value,
            err=str(e)[:300],
        )
        return 0


def _aceita(fn: Any, nome: str) -> bool:
    """O leitor aceita o parâmetro `nome` (ou `**kwargs`)? Leitor que não
    aceita não recebe — passar quebraria a leitura de quem lê."""
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == nome or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)
