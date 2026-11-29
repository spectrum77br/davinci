"""Executor da Mensagem Bling — anexa a `mensagem_bling` da regra da aba Status
nas Observações (Dados adicionais) do pedido de venda no Bling.

O Bling v3 NÃO tem PATCH parcial de pedido: pra mexer só nas Observações é
preciso reenviar o pedido INTEIRO via `PUT /pedidos/vendas/{id}`. O GET devolve
os objetos aninhados quase todos como referência (`{id: ...}`), mas ainda traz
campos calculados/read-only (`total`, `taxas`, `tributacao`) e objetos com
`id: 0` (`categoria`, `vendedor`, `notaFiscal`, `naturezaOperacao` do item) que
o PUT rejeita. `build_observacoes_put_body` sanitiza o body preservando os
campos que NÃO podem ser perdidos (itens, contato, loja, parcelas, transporte)
e trocando só as Observações.

Regra de escrita (confirmada pelo usuário): APPEND de uma linha datada no TOPO
das Observações, nunca sobrescrever.

`preview_mensagem_bling` faz só GET (leitura) e devolve o body EXATO que seria
enviado — pra conferir antes. `apply_mensagem_bling` faz o PUT de verdade.
"""

from __future__ import annotations

import copy
from collections.abc import Collection
from datetime import UTC, date, datetime
from uuid import UUID

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    Integration,
    IntegrationPlatform,
    Logistica,
    LogisticaStatus,
    SituacaoBling,
)
from app.redis_client import redis
from app.security.cipher import decrypt_json, encrypt_json
from app.services import (
    logistica_match,
    logistica_rules,
    logistica_track,
    threema,
    threema_envios,
)
from app.services.amazon_shipment_status import AMAZON_SHIPPED, amazon_shipment_confirmed
from app.services.bling_situacoes import SITUACAO_ENVIADO_ETIQUETA, SITUACOES_ENVIADO_ETIQUETA
from app.services.marketplaces.bling import BlingClient
from app.services.pedido_situacao_historico import ROBO_LOGISTICA, quem_fez
from app.services.threema_catalogo import K

logger = structlog.get_logger()

_ML_PLATAFORMAS = logistica_rules._ML_PLATAFORMAS
_SHOPEE_PLATAFORMAS = logistica_rules._SHOPEE_PLATAFORMAS
_TIKTOK_PLATAFORMAS = logistica_rules._TIKTOK_PLATAFORMAS
_AMAZON_PLATAFORMAS = logistica_rules._AMAZON_PLATAFORMAS
_TEMU_PLATAFORMAS = logistica_rules._TEMU_PLATAFORMAS
# Plataformas com Status Plataforma enriquecido (alvo dos executores da aba Status).
_PLATAFORMAS_COM_STATUS = (
    _ML_PLATAFORMAS | _SHOPEE_PLATAFORMAS | _TIKTOK_PLATAFORMAS | _AMAZON_PLATAFORMAS
    | _TEMU_PLATAFORMAS
)

# Campos calculados/read-only do GET que o Bling recomputa ou rejeita no PUT.
_COMPUTED_DROP = ("totalProdutos", "total", "taxas", "tributacao")


class BlingObsError(Exception):
    """Falha de negócio ao aplicar a Mensagem Bling (código legível pro endpoint)."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _id_ref(obj: object) -> dict | None:
    """`{id: N}` quando N>0 (referência válida); None caso contrário (id=0 ou
    ausente — o Bling rejeita `id: 0`)."""
    if isinstance(obj, dict):
        i = obj.get("id")
        try:
            if i is not None and int(i) > 0:
                return {"id": int(i)}
        except (TypeError, ValueError):
            return None
    return None


def compose_observacoes(atual: str | None, mensagem: str, *, hoje: date | None = None) -> str:
    """Monta as Observações novas = linha datada nova NO TOPO + as anteriores.
    Ex.: "15/07 - <mensagem>\\n<observações anteriores>". Não duplica se a
    linha idêntica já estiver no topo."""
    hoje = hoje or date.today()
    linha = f"{hoje:%d/%m} - {mensagem.strip()}"
    atual = (atual or "").strip()
    if not atual:
        return linha
    if atual.splitlines()[0].strip() == linha:
        return atual  # idempotente: já anexada hoje com a mesma mensagem
    return f"{linha}\n{atual}"


def build_observacoes_put_body(order: dict, novo_texto: str) -> dict:
    """Body sanitizado pro PUT /pedidos/vendas/{id} com as Observações trocadas.

    Preserva TUDO que não pode ser perdido (itens, contato, loja, parcelas,
    transporte, desconto, datas) e remove só o que o Bling recomputa ou rejeita:
    campos calculados (`_COMPUTED_DROP`) e objetos com `id: 0`. Nested vira
    referência por id.
    """
    body = copy.deepcopy(order)
    body["observacoes"] = novo_texto
    for k in _COMPUTED_DROP:
        body.pop(k, None)
    # contato: manda só a referência (não mexe no cadastro do cliente).
    ref = _id_ref(body.get("contato"))
    if ref is not None:
        body["contato"] = ref
    # objetos opcionais com id inválido (0) -> remover.
    for k in ("categoria", "vendedor", "notaFiscal"):
        if _id_ref(body.get(k)) is None:
            body.pop(k, None)
    # loja: referência por id.
    lref = _id_ref(body.get("loja"))
    if lref is not None:
        body["loja"] = lref
    # situacao: mantém a MESMA (referência por id) — não movemos status aqui.
    sref = _id_ref(body.get("situacao"))
    if sref is not None:
        body["situacao"] = sref
    else:
        body.pop("situacao", None)
    # itens: produto vira referência; remove sub-objetos zerados/inválidos.
    for it in body.get("itens") or []:
        pref = _id_ref(it.get("produto"))
        if pref is not None:
            it["produto"] = pref
        if _id_ref(it.get("naturezaOperacao")) is None:
            it.pop("naturezaOperacao", None)
        com = it.get("comissao")
        if isinstance(com, dict) and not any(com.get(x) for x in ("base", "aliquota", "valor")):
            it.pop("comissao", None)
    # transporte.contato com id=0 -> remove.
    tp = body.get("transporte")
    if isinstance(tp, dict) and _id_ref(tp.get("contato")) is None:
        tp.pop("contato", None)
    return body


def regra_mensagem_bling_para(
    rows: list[LogisticaStatus], row: Logistica
) -> LogisticaStatus | None:
    """Regra da aba Status cuja `mensagem_bling` vale AGORA pra linha: chave
    (assinatura PT) casada — específica da plataforma > geral — E aplicável ao
    estado atual do Bling (status_atual igual ou curinga). Regra de outro
    estado não empresta mensagem. None se nenhuma aplicável tiver."""
    assinatura = logistica_rules.assinatura_para(row.plataforma, row.meli_status or {})
    cands = logistica_match.find_matching_rules(
        rows,
        assinatura=assinatura,
        plataforma=logistica_match.plataforma_regra_da_linha(row),
        localizacao=logistica_match.localizacao_da_linha(row),
    )
    for r in logistica_match.regras_aplicaveis(cands, row.status_bling):
        if (r.mensagem_bling or "").strip():
            return r
    return None


def mensagem_bling_para(rows: list[LogisticaStatus], row: Logistica) -> str | None:
    """Texto da `regra_mensagem_bling_para` (None se nenhuma aplicável tiver)."""
    rule = regra_mensagem_bling_para(rows, row)
    return (rule.mensagem_bling or "").strip() if rule is not None else None


async def _bling_order_id_for_row(session: AsyncSession, row: Logistica) -> int:
    """Resolve o id interno do pedido no Bling a partir de `pedido_bling`
    (número) da linha da Logística."""
    numero = (row.pedido_bling or "").strip()
    if not numero:
        raise BlingObsError("logistica_sem_pedido_bling")
    bid = (
        await session.execute(
            select(BlingOrder.bling_id)
            .where(BlingOrder.numero == numero, BlingOrder.bling_id.isnot(None))
            .limit(1)
        )
    ).scalar_one_or_none()
    if bid is None:
        raise BlingObsError("logistica_pedido_bling_nao_achado")
    return int(bid)


async def _bling_client(session: AsyncSession) -> BlingClient:
    integ = (
        await session.execute(
            select(Integration).where(Integration.platform == IntegrationPlatform.BLING).limit(1)
        )
    ).scalar_one_or_none()
    if integ is None:
        raise BlingObsError("logistica_sem_integracao_bling")
    creds = decrypt_json(integ.credentials)

    async def _persist(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        await session.flush()

    return BlingClient(creds, on_token_refresh=_persist, integration_id=integ.id)


async def _resolve(
    session: AsyncSession, row: Logistica
) -> tuple[int, LogisticaStatus, BlingClient]:
    """Valida a linha e devolve (bling_order_id, regra com a mensagem, client).
    Levanta BlingObsError com código quando falta algo."""
    rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    rule = regra_mensagem_bling_para(rows, row)
    if rule is None:
        raise BlingObsError("logistica_sem_mensagem_bling")
    bling_id = await _bling_order_id_for_row(session, row)
    client = await _bling_client(session)
    return bling_id, rule, client


def _carimbar_mensagem_bling(row: Logistica, regra_id: UUID) -> None:
    """Mensagem Bling desta regra feita: deixa de contar como pendência no
    painel e o motor não escreve de novo (`escrever_mensagem_bling_em_lote`)."""
    row.mensagem_bling_regra_id = regra_id
    row.mensagem_bling_at = datetime.now(UTC)


async def preview_mensagem_bling(session: AsyncSession, row: Logistica) -> dict:
    """Dry-run: faz só GET (leitura) e devolve o que SERIA feito, sem escrever
    no Bling. `{bling_order_id, mensagem, observacoes_atual, observacoes_novo,
    put_body}`."""
    bling_id, rule, client = await _resolve(session, row)
    mensagem = (rule.mensagem_bling or "").strip()
    order = await client.get_order(bling_id)
    atual = order.get("observacoes")
    novo = compose_observacoes(atual, mensagem)
    body = build_observacoes_put_body(order, novo)
    return {
        "bling_order_id": bling_id,
        "mensagem": mensagem,
        "observacoes_atual": atual,
        "observacoes_novo": novo,
        "put_body": body,
    }


async def apply_mensagem_bling(session: AsyncSession, row: Logistica) -> dict:
    """Aplica de verdade: GET -> compõe Observações -> PUT, e carimba a regra
    na linha (o motor não repete). Retorna `{bling_order_id, observacoes_novo}`."""
    bling_id, rule, client = await _resolve(session, row)
    order = await client.get_order(bling_id)
    novo = compose_observacoes(order.get("observacoes"), rule.mensagem_bling or "")
    body = build_observacoes_put_body(order, novo)
    await client.update_order(bling_id, body)
    _carimbar_mensagem_bling(row, rule.id)
    logger.info("logistica_mensagem_bling_aplicada", bling_order_id=bling_id, pedido=row.pedido_bling)
    return {"bling_order_id": bling_id, "observacoes_novo": novo}


async def escrever_mensagem_bling_em_lote(
    session: AsyncSession, ids: Collection[UUID] | None = None
) -> dict[str, int]:
    """Executor AUTOMÁTICO da "Mensagem Bling" da aba Status (Vinicius, 13/10:
    Amazon 303203 cancelado pela regra "Cancelado" + "Em aberto" — o Threema
    saiu e o status mudou, mas nada ficou escrito no pedido). Pra cada linha de
    marketplace que casa uma regra APLICÁVEL AO ESTADO ATUAL com
    `mensagem_bling` que ESSA regra ainda não escreveu
    (`mensagem_bling_regra_id`), anexa a linha datada no topo das Observações
    — o mesmo que o botão por linha faz — e carimba a regra.

    Roda ANTES da troca de situação, pelo mesmo motivo do Threema: depois que
    o status muda a regra deixa de valer e a mensagem nunca sairia (e no
    Bling o pedido ainda está editável, ex. "Em aberto" antes de Cancelado).

    - escritas: PUT feito (ou a linha de hoje já estava no topo) e carimbou.
    - recusadas: o Bling recusou o pedido (4xx que não é 429) — determinístico,
      repetir não resolve: loga o corpo e carimba pra não martelar a cada 5 min.
    - falhas: Bling fora do ar/429/rede, ou pedido ainda não espelhado — não
      carimba, tenta no próximo passe.
    Commit por linha; re-busca a linha por id (o rollback de uma falha expira
    as instâncias da sessão — ver `aplicar_status_em_lote`)."""
    status_rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    stmt = select(Logistica)
    if ids is not None:
        stmt = stmt.where(Logistica.id.in_(list(ids)))
    alvo = _PLATAFORMAS_COM_STATUS
    pendentes: list[tuple[UUID, UUID]] = []
    for r in (await session.execute(stmt)).scalars().all():
        if (r.plataforma or "").strip().lower() not in alvo:
            continue
        rule = regra_mensagem_bling_para(status_rows, r)
        if rule is not None and rule.id != r.mensagem_bling_regra_id:
            pendentes.append((r.id, rule.id))
    escritas = recusadas = falhas = 0
    for row_id, regra_id in pendentes:
        row = await session.get(Logistica, row_id)
        rule = await session.get(LogisticaStatus, regra_id)
        if row is None or rule is None:  # apagada por outro fluxo no meio do lote
            continue
        pedido = row.pedido_bling
        try:
            bling_id = await _bling_order_id_for_row(session, row)
            client = await _bling_client(session)
            order = await client.get_order(bling_id)
            atual = order.get("observacoes")
            novo = compose_observacoes(atual, rule.mensagem_bling or "")
            if novo != (atual or "").strip():
                await client.update_order(bling_id, build_observacoes_put_body(order, novo))
            escritas += 1
        except BlingObsError as e:
            falhas += 1
            logger.info("logistica_mensagem_bling_lote_pulada", pedido=pedido, motivo=e.code)
            continue
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            if status >= 500 or status == 429:
                falhas += 1
                await session.rollback()
                logger.warning(
                    "logistica_mensagem_bling_lote_falha", pedido=pedido, status=status
                )
                continue
            recusadas += 1
            logger.warning(
                "logistica_mensagem_bling_lote_recusada",
                pedido=pedido,
                status=status,
                bling=e.response.text[:300],
            )
        except Exception as e:  # noqa: BLE001 — best-effort, não derruba o lote
            falhas += 1
            await session.rollback()
            # NUNCA tocar `row.*` aqui: pós-rollback a instância está expirada.
            logger.warning("logistica_mensagem_bling_lote_falha", pedido=pedido, err=str(e)[:200])
            continue
        _carimbar_mensagem_bling(row, regra_id)
        await session.commit()
        logger.info("logistica_mensagem_bling_auto", pedido=pedido, regra=str(regra_id))
    await session.commit()
    return {"escritas": escritas, "recusadas": recusadas, "falhas": falhas}


# ---- Executor: Alterar Status Bling (muda a situação do pedido no Bling) ----
#
# A regra da aba Status guarda `alterar_status_bling` = o NOME de uma situação
# (dropdown alimentado por `situacao_bling.nome`). O Bling muda situação por ID
# via `PATCH /pedidos/vendas/{id}/situacoes/{idSituacao}` — endpoint dedicado,
# NÃO destrutivo (não reenvia o pedido). Aqui: casa a regra -> nome do alvo ->
# resolve o id da situação -> PATCH.


def _regra_status_para(rows: list[LogisticaStatus], row: Logistica) -> LogisticaStatus | None:
    """Regra da aba Status que casa com a linha (prefere específica, cai na
    geral). None se nenhuma casar."""
    assinatura = logistica_rules.assinatura_para(row.plataforma, row.meli_status or {})
    return logistica_match.find_matching_rule(
        rows,
        assinatura=assinatura,
        plataforma=logistica_match.plataforma_regra_da_linha(row),
        localizacao=logistica_match.localizacao_da_linha(row),
    )


def alterar_status_bling_para(rows: list[LogisticaStatus], row: Logistica) -> str | None:
    """Nome da situação-alvo (`alterar_status_bling`) da regra que casa. None se
    nenhuma casar ou a regra não pedir mudança."""
    rule = _regra_status_para(rows, row)
    if rule is None:
        return None
    alvo = (rule.alterar_status_bling or "").strip()
    return alvo or None


async def _situacao_id_por_nome(session: AsyncSession, nome: str) -> int:
    """id da situação no Bling a partir do nome (case-insensitive). Levanta se
    o nome não existir no catálogo."""
    sid = await _situacao_id_por_nome_opt(session, nome)
    if sid is None:
        raise BlingObsError("logistica_status_bling_desconhecido")
    return sid


def _situacao_canonica(sid: int | None) -> int | None:
    """Colapsa apelidos da mesma situação lógica num só id. 21 = Em digitação
    (canônico desde 03/09/2026) e 83965 = Enviado Etiqueta (legado) são o mesmo
    estado "etiqueta enviada": regra escrita com um casa pedido que está no
    outro, e quem MOVE o pedido manda sempre pra 21."""
    if sid is not None and sid in SITUACOES_ENVIADO_ETIQUETA:
        return SITUACAO_ENVIADO_ETIQUETA
    return sid


async def _situacao_id_por_nome_opt(session: AsyncSession, nome: str) -> int | None:
    """id da situação por nome (case-insensitive) ou None se não achar. Apelidos
    (ver `_situacao_canonica`) voltam já no id canônico. Nome repetido no
    catálogo: prefere a situação que ainda existe no Bling (`ativo`)."""
    sid = (
        await session.execute(
            select(SituacaoBling.id)
            .where(func.lower(func.trim(SituacaoBling.nome)) == nome.strip().lower())
            .order_by(SituacaoBling.ativo.desc(), SituacaoBling.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return _situacao_canonica(int(sid)) if sid is not None else None


async def _situacao_nome_por_id(session: AsyncSession, sid: int) -> str | None:
    return (
        await session.execute(select(SituacaoBling.nome).where(SituacaoBling.id == sid))
    ).scalar_one_or_none()


async def sync_status_bling_row(session: AsyncSession, row: Logistica) -> str | None:
    """Lê a situação VIVA do pedido no Bling e sincroniza `row.status_bling` do
    painel (que é populado só na ingestão e envelhece). Best-effort: engole
    BlingObsError (sem pedido/integração) devolvendo None. Independe de a regra
    ter "Alterar Status Bling" — só espelha o Bling. Devolve o nome atual."""
    try:
        bling_id = await _bling_order_id_for_row(session, row)
        client = await _bling_client(session)
    except BlingObsError:
        return None
    order = await client.get_order(bling_id)
    atual_id = (order.get("situacao") or {}).get("id")
    if atual_id is None:
        return None
    atual_nome = await _situacao_nome_por_id(session, int(atual_id))
    if atual_nome and (row.status_bling or "") != atual_nome:
        row.status_bling = atual_nome
    return atual_nome


async def _cand_infos(session: AsyncSession, rule: LogisticaStatus) -> list[dict]:
    """Resolve os nomes/ids de "de" (Status Atual) e "alvo" (Alterar Status
    Bling) de uma regra candidata — uma entrada por "de" (a regra pode partir de
    vários estados; curinga = uma entrada com `de` None). `de_todos` junta os
    "de" da regra pra explicar a transição. Levanta se o alvo não existir no
    catálogo."""
    alvo = (rule.alterar_status_bling or "").strip()
    alvo_id = await _situacao_id_por_nome(session, alvo) if alvo else None
    des = logistica_match.status_atuais(rule.status_atual)
    de_todos = " ou ".join(des) or None
    out = []
    for de in des or [None]:
        de_id = await _situacao_id_por_nome_opt(session, de) if de else None
        out.append(
            {
                "de": de,
                "de_id": de_id,
                "de_todos": de_todos,
                "alvo": alvo,
                "alvo_id": alvo_id,
                # Regra com "Localização contém" (só chega aqui se casou).
                "condicao": logistica_match.tem_condicao_localizacao(rule),
            }
        )
    return out


async def _resolve_status(session: AsyncSession, row: Logistica) -> dict:
    """Escolhe a regra a aplicar entre as candidatas da chave, desambiguando pela
    situação ATUAL do pedido no Bling (máquina de estados).

    Faz o GET do pedido e, entre as regras que casam a assinatura do ML:
      - prefere a que tem "Status Atual" == situação atual (transição pra frente);
      - senão uma regra "curinga" (sem Status Atual, vale de qualquer situação);
      - senão, se o pedido já está no ALVO de alguma regra, marca `ja_no_alvo`
        (chegou ao fim da cadeia, nada a fazer);
      - senão nenhuma se aplica (`aplicavel=False`) e mostra a 1ª candidata só
        pra explicar a transição esperada.
    Devolve tudo que preview/apply precisam (inclui o pedido já lido)."""
    rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    assinatura = logistica_rules.assinatura_para(row.plataforma, row.meli_status or {})
    todas = logistica_match.find_matching_rules(
        rows,
        assinatura=assinatura,
        plataforma=logistica_match.plataforma_regra_da_linha(row),
        localizacao=logistica_match.localizacao_da_linha(row),
    )
    cands = [c for c in todas if (c.alterar_status_bling or "").strip()]
    if not cands:
        raise BlingObsError("logistica_sem_status_bling")

    # Resolve nomes/ids das candidatas ANTES de falar com o Bling (valida o
    # catálogo → "desconhecido" sem custo de rede).
    infos_por_regra = [(c, await _cand_infos(session, c)) for c in cands]
    infos = [i for _, lst in infos_por_regra for i in lst]

    bling_id = await _bling_order_id_for_row(session, row)
    client = await _bling_client(session)
    order = await client.get_order(bling_id)
    atual_id = (order.get("situacao") or {}).get("id")
    atual_id = int(atual_id) if atual_id else None
    atual_nome = await _situacao_nome_por_id(session, atual_id) if atual_id else None

    # O painel guarda `status_bling` do momento da ingestão (join do bling_orders)
    # e NÃO é mantido fresco. O GET acima é a verdade viva — sincroniza aqui de
    # graça pra a coluna se auto-corrigir ao clicar (mesmo quando é "nada a fazer").
    if atual_nome and (row.status_bling or "") != atual_nome:
        row.status_bling = atual_nome

    # Compara pelo id CANÔNICO: pedido legado em 83965 casa regra "Em digitação"
    # (21) e vice-versa — mesmo estado lógico "etiqueta enviada".
    atual_canon = _situacao_canonica(atual_id)
    # Regra com condição na Localização só decide nos estados que ela cobre;
    # nos outros, decide a sem condição (`regras_do_estado`). A escolha olha
    # TODAS as candidatas, inclusive as que não trocam status: com condição
    # "não faz nada" no estado atual, a troca da regra normal não vale.
    decide = {
        id(r) for r in logistica_match.regras_do_estado(todas, atual_nome or row.status_bling)
    }
    do_estado = [i for c, lst in infos_por_regra if id(c) in decide for i in lst]
    exatas = [i for i in do_estado if i["de_id"] is not None and i["de_id"] == atual_canon]
    curingas = [i for i in do_estado if i["de_id"] is None]
    chosen = exatas[0] if exatas else (curingas[0] if curingas else None)
    ja_alvo = next(
        (i for i in infos if i["alvo_id"] is not None and i["alvo_id"] == atual_canon), None
    )

    override_humano = False
    if chosen is not None:
        # Regra aplicável ao estado atual; se o pedido já está no alvo dela, é no-op.
        if chosen["alvo_id"] == atual_canon:
            display, aplicavel, ja_no_alvo = chosen, False, True
        else:
            display, aplicavel, ja_no_alvo = chosen, True, False
            # O robô JÁ levou este pedido a esse alvo com a mesma assinatura da
            # plataforma e alguém tirou dali (o estado de partida voltou a casar):
            # decisão humana — não reaplica enquanto a plataforma não mudar.
            memo = row.auto_status if isinstance(row.auto_status, dict) else {}
            if (
                memo.get("alvo_id") == chosen["alvo_id"]
                and memo.get("assinatura") == assinatura
            ):
                aplicavel, override_humano = False, True
    elif ja_alvo is not None:
        # Nenhuma regra parte do estado atual, mas o pedido já está no alvo de
        # alguma regra: chegou ao fim da cadeia, nada a fazer.
        display, aplicavel, ja_no_alvo = ja_alvo, False, True
    else:
        # Nenhuma regra parte daqui: explica com TODOS os "de" da 1ª candidata
        # ("Em aberto ou Em andamento → Entregue"), não só o primeiro.
        display, aplicavel, ja_no_alvo = infos[0], False, False
        display = {**display, "de": display["de_todos"]}

    return {
        "bling_id": bling_id,
        "client": client,
        "atual_id": atual_id,
        "atual_nome": atual_nome,
        "de": display["de"],
        "de_id": display["de_id"],
        "alvo": display["alvo"],
        "alvo_id": display["alvo_id"],
        "aplicavel": aplicavel,
        "ja_no_alvo": ja_no_alvo,
        "override_humano": override_humano,
        "assinatura": assinatura,
        "condicao": bool(display.get("condicao")),
    }


async def preview_alterar_status_bling(session: AsyncSession, row: Logistica) -> dict:
    """Dry-run: mostra a transição da regra escolhida (Status Atual -> Alterar
    Status Bling) pra situação ATUAL do pedido, sem escrever. `aplicavel`=há uma
    regra cujo "de" bate o estado atual (ou curinga); `ja_no_alvo`=o pedido já
    está no alvo de alguma regra (fim da cadeia)."""
    r = await _resolve_status(session, row)
    return {
        "bling_order_id": r["bling_id"],
        "situacao_de": r["de"],
        "situacao_de_id": r["de_id"],
        "situacao_alvo": r["alvo"],
        "situacao_alvo_id": r["alvo_id"],
        "situacao_atual_id": r["atual_id"],
        "situacao_atual_nome": r["atual_nome"],
        "ja_no_alvo": r["ja_no_alvo"],
        "override_humano": r.get("override_humano", False),
        "aplicavel": r["aplicavel"],
    }


# ── Trava: regra não marca como enviado o que ainda está no galpão ────────
# Eduardo, 10/09/2026: "ela fica mudando para em andamento, antes de ser
# enviado". A causa era uma REGRA da aba Status (Amazon "Enviado |
# PendingDropOff" → Em andamento): PendingDropOff é justamente o estado em que
# NÓS ainda temos de levar o pacote ao ponto de entrega. O motor de envio já
# sabia disso desde 04/09 (marketplace_shipment_check._AMAZON_EASYSHIP_SAIU),
# mas a regra passava por fora dele.
#
# Amazon exige confirmação física positiva para promover a 15: ausência do
# EasyShip não comprova envio (caso 296762, 14/09). Nas demais plataformas,
# preserva a trava contra um sinal explícito de que o pacote não saiu.
#
# Envio próprio (MFN sem EasyShip) é o caso em que a Amazon NUNCA confirma: o
# "Enviado" dela nasce com a NF e não existe EasyShip pra dizer que o pacote
# foi coletado. Aí quem viu o pacote são os Correios — 18/09, pedidos 296762 e
# 297371 já "em transferência" e a regra Enviado / Em digitação → Em andamento
# barrada pra sempre. Com EasyShip presente, a palavra da Amazon segue mandando.
_SITUACAO_EM_ANDAMENTO_ID = 15


def correios_confirmam_saida(row: Logistica) -> bool:
    """Os Correios já viram o pacote? Entrega carimbada, ou um evento físico do
    rastreio — qualquer coisa além de "Etiqueta emitida"/pré-postagem, que
    existem antes de o pacote sair. `localizacao_at` vazio = a Localização
    ainda é o proxy do marketplace, não leitura dos Correios."""
    if row.entregue_em is not None:
        return True
    if row.localizacao_at is None:
        return False
    return not logistica_track.evento_pre_postagem(row.localizacao)


def transportadora_flex_confirmou(row: Logistica, *, regra_com_condicao: bool) -> bool:
    """Flex: a transportadora (Tracken) confirmou a saída do pacote pela palavra
    que o operador escreveu na regra. A regra que decide tem "Localização
    contém" e, no Flex, essa condição casa só com o texto do Tracken
    (`logistica_match.localizacao_da_linha`) — então casou, a transportadora
    disse o que a regra pede (ex.: "coletado").

    Vinicius, 17/11/2026 (Shopee Flex 309413): a Shopee segue "Processado"
    depois da coleta da transportadora do Flex; sem isto a regra "Processado ·
    Em digitação · coletado → Em andamento" casaria e seria barrada por
    `pacote_ainda_com_o_vendedor` (a Shopee não diz SHIPPED). Fora do Flex nada
    muda: a condição olha a Localização do marketplace/Correios e a trava vale."""
    return (
        row.envio_flex is True
        and regra_com_condicao
        and bool((row.localizacao_tracken or "").strip())
    )


def pacote_ainda_com_o_vendedor(
    plataforma: str | None, meli_status: dict | None, *, correios_saiu: bool = False
) -> bool:
    """Barra saída contrariada pela plataforma ou não confirmada na Amazon.
    `correios_saiu` (ver `correios_confirmam_saida`) só conta onde a plataforma
    não tem como confirmar: Amazon Envio próprio."""
    from app.services.marketplace_shipment_check import (
        _ML_CONFIRMED_SHIPPED_SUBSTATUS,
        _ML_SHIPPED,
        _SHOPEE_SHIPPED,
        _TIKTOK_SHIPPED,
    )

    m = meli_status or {}
    p = (plataforma or "").strip().lower()
    if p in _AMAZON_PLATAFORMAS:
        if amazon_shipment_confirmed(m):
            return False
        if str(m.get("order_status") or "").strip() not in AMAZON_SHIPPED:
            return True
        if str(m.get("easyship_status") or "").strip():
            return True  # DBA: o EasyShip está dizendo que ainda não saiu
        return not correios_saiu
    if p in _SHOPEE_PLATAFORMAS:
        ordem = str(m.get("order_status") or "").strip().upper()
        return bool(ordem) and ordem not in _SHOPEE_SHIPPED
    if p in _TIKTOK_PLATAFORMAS:
        ordem = str(m.get("order_status") or "").strip().upper()
        return bool(ordem) and ordem not in _TIKTOK_SHIPPED
    if p in _TEMU_PLATAFORMAS:
        # Na Temu o pedido vira "Enviado" na compra da etiqueta; quem prova a
        # saída é o rastreio (primeiro evento depois da pré-coleta).
        return bool(m) and not logistica_rules.temu_saiu(m)
    if p in _ML_PLATAFORMAS:
        ship = str(m.get("ship_status") or "").strip().lower()
        sub = str(m.get("ship_substatus") or "").strip().lower()
        if ship in _ML_SHIPPED:
            return False
        return bool(sub) and sub not in _ML_CONFIRMED_SHIPPED_SUBSTATUS
    return False


async def apply_alterar_status_bling(
    session: AsyncSession, row: Logistica, *, forcar: bool = False, por: str | None = None
) -> dict:
    """Aplica de verdade: só muda quando uma regra se aplica ao estado atual
    (guarda contra regressão/pulo de etapa), então PATCH da situação no Bling e
    sincroniza o `status_bling` local. `logistica_status_atual_divergente` se o
    pedido não está no "de" de nenhuma regra.

    `forcar` passa só a trava do "humano tirou dali" (`override_humano`): essa
    trava existe pra o ROBÔ não brigar com quem mexeu, não pra barrar a pessoa
    que aperta o botão de propósito (Vinicius, 01/10/2026, TikTok 296856). O
    lote do robô nunca força; as demais guardas valem pros dois."""
    r = await _resolve_status(session, row)
    if r.get("override_humano"):
        if not forcar:
            logger.info(
                "logistica_status_override_humano",
                pedido=row.pedido_bling,
                situacao_atual=r["atual_id"],
                situacao_alvo=r["alvo_id"],
            )
            raise BlingObsError("logistica_status_override_humano")
        logger.info(
            "logistica_status_override_humano_forcado",
            pedido=row.pedido_bling,
            situacao_atual=r["atual_id"],
            situacao_alvo=r["alvo_id"],
            por=por,
        )
    elif not r["aplicavel"]:
        raise BlingObsError("logistica_status_atual_divergente")
    alvo, alvo_id = r["alvo"], r["alvo_id"]
    if (
        alvo_id == _SITUACAO_EM_ANDAMENTO_ID
        and not transportadora_flex_confirmou(row, regra_com_condicao=r["condicao"])
        and pacote_ainda_com_o_vendedor(
            row.plataforma, row.meli_status or {}, correios_saiu=correios_confirmam_saida(row)
        )
    ):
        logger.info(
            "logistica_status_promocao_barrada",
            pedido=row.pedido_bling,
            plataforma=row.plataforma,
            assinatura=r["assinatura"],
            motivo="envio nao confirmado pela plataforma",
        )
        raise BlingObsError("logistica_promocao_sem_envio_confirmado")
    # M-173: quem fez. Da tela vem `por` (o e-mail de quem clicou; o clique já
    # identifica a pessoa, isto cobre quem chama sem ela); o lote é o robô.
    with quem_fez(ROBO_LOGISTICA, usuario_nome=por):
        await r["client"].update_order_situacao(r["bling_id"], alvo_id)
    # Nome do catálogo pro id realmente aplicado (regra escrita com o apelido
    # legado "Enviado Etiqueta" move pra 21 → espelho local diz "Em digitação").
    row.status_bling = await _situacao_nome_por_id(session, alvo_id) or alvo
    row.auto_status = {
        "alvo_id": alvo_id,
        "de_id": r["de_id"],
        "assinatura": r["assinatura"],
        "em": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    await session.flush()
    logger.info(
        "logistica_alterar_status_bling_aplicada",
        bling_order_id=r["bling_id"],
        situacao_de=r["de_id"],
        situacao_id=alvo_id,
        pedido=row.pedido_bling,
    )
    return {"bling_order_id": r["bling_id"], "situacao_alvo": alvo, "situacao_alvo_id": alvo_id}


async def aplicar_status_em_lote(
    session: AsyncSession, ids: Collection[UUID] | None = None
) -> dict[str, int]:
    """Aplica a mudança de situação no Bling das linhas (ML/Shopee/TikTok/
    Amazon) que casam uma regra da aba Status com `alterar_status_bling`.
    `ids` restringe às linhas dadas (o recarregar passa as pendentes do painel);
    sem `ids` varre todas. Best-effort e idempotente:
    `apply_alterar_status_bling` só age quando a transição parte do estado atual
    (guarda contra regressão/pulo), então rodar de novo não bagunça.

    - aplicados: mudou a situação de fato.
    - pulados: casou regra mas não havia o que mudar (já no alvo / fora do fluxo).
      O `status_bling` local ainda é sincronizado pelo GET que o resolve faz.
    - falhas: erro inesperado (Bling/rede) — logado, não interrompe o lote.

    Commit por linha (não só no fim): se o job morrer no meio (timeout), o que
    já foi feito fica gravado — a versão commit-só-no-fim perdeu TODAS as
    marcas em 12-13/ago, quando três recargas estouraram os 1800s bem neste
    passo. Mesma lição do push de estoque (incidente ML27/28).
    """
    status_rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    stmt = select(Logistica)
    if ids is not None:
        stmt = stmt.where(Logistica.id.in_(list(ids)))
    todos = list((await session.execute(stmt)).scalars().all())
    # ML + Shopee + TikTok + Amazon: têm assinatura enriquecida (via
    # assinatura_para). Linhas sem enrich caem na guarda de "sem regra" logo
    # abaixo e são ignoradas.
    alvo = (
        _PLATAFORMAS_COM_STATUS
    )
    # Só os IDs (valores planos): `session.rollback()` numa falha expira TODAS
    # as instâncias ORM da sessão, e tocar atributo expirado fora do greenlet
    # levanta MissingGreenlet — foi assim que um único 400 do Bling matou o
    # lote inteiro (e o cron de 5min ficou semanas sem aplicar nada depois do
    # pedido problemático). Cada iteração re-busca a linha por id.
    row_ids = [r.id for r in todos if (r.plataforma or "").strip().lower() in alvo]
    aplicados = pulados = falhas = 0
    rolled_back = False
    for row_id in row_ids:
        row = await session.get(Logistica, row_id)
        if row is None:  # apagada por outro fluxo no meio do lote
            continue
        if rolled_back:
            # O rollback também expirou o catálogo de regras — recarrega.
            status_rows = list(
                (await session.execute(select(LogisticaStatus))).scalars().all()
            )
            rolled_back = False
        pedido = row.pedido_bling
        assinatura = logistica_rules.assinatura_para(row.plataforma, row.meli_status or {})
        cands = logistica_match.find_matching_rules(
            status_rows,
            assinatura=assinatura,
            plataforma=logistica_match.plataforma_regra_da_linha(row),
            localizacao=logistica_match.localizacao_da_linha(row),
        )
        if not any((c.alterar_status_bling or "").strip() for c in cands):
            # A chave casa regra(s) mas nenhuma muda status (ex.: "Problemas →
            # não faz nada"). Nada a fazer: o `refresh_status_bling` do
            # recarregar já realinhou o status_bling de TODAS as linhas com o
            # espelho do Bling — um GET vivo por linha aqui seria redundante.
            continue
        try:
            await apply_alterar_status_bling(session, row)
            aplicados += 1
            await session.commit()
        except BlingObsError:
            pulados += 1
            await session.commit()  # o GET do resolve pode ter sincronizado o status_bling
        except Exception as e:  # noqa: BLE001 — best-effort, não derruba o lote
            falhas += 1
            await session.rollback()
            rolled_back = True
            # NUNCA tocar `row.*` aqui: pós-rollback a instância está expirada
            # e o refresh implícito é IO síncrono (MissingGreenlet).
            logger.warning(
                "logistica_status_lote_falha",
                id=str(row_id),
                pedido=pedido,
                err=str(e)[:200],
            )
    await session.commit()
    return {"aplicados": aplicados, "pulados": pulados, "falhas": falhas}


# Ninguém válido no Cadastro para a Mensagem da regra (tarefa 16, F4/C11): sem
# carimbo, a mesma linha volta a cada rodada do motor (5 min), e cada volta
# gravaria um registro `ok=false` (um lote no Histórico). A tentativa que chega
# ao núcleo (registro + sino dos admins) sai no máximo uma vez por hora para o
# envio, como na F1/F3 (`nf_auto_enfileirar._pode_avisar`,
# `ouvidoria.AVISO_NINGUEM_PREFIXO`); Redis fora = não passa. Nenhum carimbo é
# gasto: quem acertar a lista recebe o aviso da linha na rodada seguinte.
_AVISO_NINGUEM_PREFIXO = "logistica:threema_regra_ninguem:"
_AVISO_NINGUEM_S = 3600


async def _ninguem_passa() -> bool:
    """A tentativa com ninguém válido desta hora (`_AVISO_NINGUEM_PREFIXO`):
    a 1ª da hora marca e passa; as outras, não. Redis fora = não passa."""
    try:
        marcou = await redis.set(
            f"{_AVISO_NINGUEM_PREFIXO}{K.LOGISTICA_MENSAGEM_REGRA}",
            "1",
            nx=True,
            ex=_AVISO_NINGUEM_S,
        )
    except Exception as e:  # noqa: BLE001 — sem a marca, melhor calar que repetir
        logger.warning("logistica_threema_ninguem_dedupe_falhou", err=str(e)[:200])
        return False
    return bool(marcou)


async def enviar_threema_em_lote(
    session: AsyncSession, ids: Collection[UUID] | None = None
) -> dict[str, int]:
    """Executor AUTOMÁTICO da "Mensagem Threema" da aba Status (ligado 07/09 a
    pedido do usuário: "não está mandando a mensagem no Threema"). Pra cada
    linha de marketplace que casa uma regra APLICÁVEL AO ESTADO ATUAL com
    `mensagem_threema` e ainda não foi avisada (`threema_enviado_at` NULL),
    manda o texto já com `Pedido X | Loja Y` — o mesmo que o botão por linha
    faz.

    Quem recebe vem de Cadastros › Envios Threema (tarefa 16, F4/C11; o envio
    "Mensagem da regra de status"): a lista própria da regra (escopo = o id da
    regra) ou, sem ela, a lista padrão do envio. O envio não tem interruptor:
    o liga/desliga de cada regra é a própria Mensagem Threema dela. A
    semente copiou o 👤 de cada regra e o THREEMA_RECIPIENTS (a padrão).

    Dedupe pela própria coluna: carimba `threema_enviado_at` ao enviar, então
    o motor (a cada 5 min) não reenvia; depois disso a Mensagem Threema deixa
    de contar como pendência e a linha resolve. `ids` restringe às linhas dadas
    (o recarregar passa as pendentes do painel); sem `ids` varre todas.

    - enviados: avisou ao menos um destinatário e carimbou.
    - falhas: nenhum destinatário recebeu / erro no gateway / ninguém para
      receber (não carimba → tenta de novo na próxima rodada).
    - Ninguém pela configuração antiga (emergência ou sem semente, com o 👤
      e o THREEMA_RECIPIENTS vazios): calado, como antes, sem carimbo.
    - Ninguém válido no Cadastro: o núcleo grava o registro `ok=false` e
      acende o sino dos admins, no máximo uma vez por hora (`_ninguem_passa`);
      sem carimbo.
    Sem gateway configurado (ThreemaConfigError) o lote para na hora, sem
    marcar nada. Commit por linha."""
    status_rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    stmt = select(Logistica)
    if ids is not None:
        stmt = stmt.where(Logistica.id.in_(list(ids)))
    alvo = _PLATAFORMAS_COM_STATUS
    rows = [
        r
        for r in (await session.execute(stmt)).scalars().all()
        if (r.plataforma or "").strip().lower() in alvo and r.threema_enviado_at is None
    ]
    # Quem recebe, por regra (escopo), lido uma vez por rodada.
    quem: dict[UUID, threema_envios.Resolucao] = {}
    enviados = falhas = 0
    for row in rows:
        assinatura = logistica_rules.assinatura_para(row.plataforma, row.meli_status or {})
        cands = logistica_match.find_matching_rules(
            status_rows,
            assinatura=assinatura,
            plataforma=logistica_match.plataforma_regra_da_linha(row),
            localizacao=logistica_match.localizacao_da_linha(row),
        )
        rule = next(
            (
                r
                for r in logistica_match.regras_aplicaveis(cands, row.status_bling)
                if (r.mensagem_threema or "").strip()
            ),
            None,
        )
        if rule is None:
            continue
        if rule.id not in quem:
            quem[rule.id] = await threema_envios.resolver(
                K.LOGISTICA_MENSAGEM_REGRA, escopo=rule.id, session=session
            )
        res = quem[rule.id]
        if not res.ativo:  # o item 1 não desliga (a Mensagem é o interruptor)
            continue
        if not res.ids:
            if res.motivo != threema_envios.NINGUEM_VALIDO:
                logger.info(
                    "logistica_threema_lote_sem_destinatarios",
                    regra=str(rule.id),
                    via=res.via,
                    motivo=res.motivo,
                )
                continue
            if not await _ninguem_passa():
                falhas += 1
                continue
        texto = threema.compose_texto(
            (rule.mensagem_threema or "").strip(),
            pedido=row.pedido_marketplace or row.pedido_bling,
            loja=row.plataforma,
        )
        try:
            result = await threema_envios.enviar(
                K.LOGISTICA_MENSAGEM_REGRA, texto, escopo=rule.id, session=session
            )
        except threema.ThreemaConfigError as e:
            logger.warning("logistica_threema_lote_sem_config", err=str(e))
            break
        except Exception as e:  # noqa: BLE001 — best-effort, não derruba o lote
            falhas += 1
            logger.warning("logistica_threema_lote_falha", id=str(row.id), err=str(e)[:200])
            continue
        if result["sent"]:
            row.threema_enviado_at = datetime.now(UTC)
            enviados += 1
            logger.info(
                "logistica_threema_auto_enviado",
                id=str(row.id),
                pedido=row.pedido_marketplace or row.pedido_bling,
                regra=str(rule.id),
                via=result["via"],
                sent=len(result["sent"]),
                failed=len(result["failed"]),
            )
            await session.commit()
        else:
            falhas += 1
            if result.get("motivo"):
                logger.warning(
                    "logistica_threema_lote_nao_saiu",
                    id=str(row.id),
                    regra=str(rule.id),
                    motivo=result["motivo"],
                    via=result["via"],
                )
    await session.commit()
    return {"enviados": enviados, "falhas": falhas}
