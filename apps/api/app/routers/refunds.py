from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import Text, cast, desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.deps.team_scope import (
    TeamScope,
    clausula_conta,
    conta_no_escopo,
    resolve_team_scope,
)
from app.models import BlingOrder, Refund, SituacaoBling, User, UserRole
from app.schemas.refunds import (
    RefundCreate,
    RefundExistenteOut,
    RefundLookupOut,
    RefundLookupPage,
    RefundOrderCostOut,
    RefundOut,
    RefundPage,
    RefundPatch,
    _clamp_cliente_reembolso,
)
from app.services import reembolso_cliente
from app.services.quem_fez import nome_ou_traco
from app.services.reembolso_sync import sync_reembolso_for_pedido
from app.services.verificar_margem import (
    refresh_for_pedido as _refresh_verificar_margem_for_pedido,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/api/refunds", tags=["refunds"])
settings = get_settings()
SCHEMA = settings.database_schema
SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def _ident(name: str) -> str:
    return f'"{name.replace(chr(34), chr(34) + chr(34))}"'


def _qualified_table(name: str) -> str:
    return f"{_ident(SCHEMA)}.{_ident(name)}"


def _search_clause(search: str):
    q = f"%{search}%"
    return (
        or_(
            Refund.pedido_bling.ilike(q),
            Refund.pedido_marketplace.ilike(q),
            Refund.plataforma.ilike(q),
            Refund.conta.ilike(q),
            Refund.tipo.ilike(q),
            Refund.chamado.ilike(q),
            Refund.chamado_url.ilike(q),
            Refund.operacao.ilike(q),
            Refund.observacao.ilike(q),
        ),
        q,
    )


def _team_scope_clause(scope: TeamScope, user_id: UUID):
    """Restringe os reembolsos à equipe do usuário (não-admin com equipe). Casa
    por `created_by` (o que ele mesmo lançou) OU pela loja da linha
    (`plataforma` + `conta`) OU por `pedido_bling` de um pedido das lojas da
    equipe (bling_orders.loja == bling_store_id). Retorna None quando
    irrestrito (admin / sem equipe).

    O ramo `created_by` NÃO é conveniência: o POST não valida escopo, então
    quem lançasse um reembolso de conta fora da própria equipe gravava uma
    linha que sumia da tela dele. Caso real: pedido 289662 (Shopee Vortan, loja
    da equipe 101) lançado por quem é da equipe 102 em 20/08/2026 e relançado
    no dia seguinte; a conferência pegou e anotou "duplicado" na primeira linha.
    No 281297 o próprio operador escreveu na observação que relançou por causa
    do "erro de não aparecer salvo". Quem só tem equipe sem loja cadastrada
    (bug de cadastro) enxergava a lista inteira vazia; agora vê ao menos o que
    é dele.

    Atenção ao casamento por `conta`: os reembolsos gravam o nome com a
    plataforma na frente ("Shopee ATV", quase sempre com a coluna `plataforma`
    vazia) e `store_info.account_name` guarda só "atv"; comparando o nome
    sozinho esse ramo não casava nada (0 de 961 linhas em 18/09/2026). Desde
    30/10/2026 casa pela plataforma + nome (`team_scope.clausula_conta`: o
    prefixo, a coluna ou, sem nenhum dos dois, só o nome exclusivo da equipe),
    para "inova" da Shopee não cair na equipe do "inova" do ML.
    """
    if scope.unrestricted:
        return None
    ors = [Refund.created_by == user_id]
    pela_conta = clausula_conta(scope, Refund.plataforma, Refund.conta)
    if pela_conta is not None:
        ors.append(pela_conta)
    if scope.bling_store_ids:
        ors.append(
            Refund.pedido_bling.in_(
                select(BlingOrder.numero).where(
                    BlingOrder.loja.in_(scope.bling_store_ids)
                )
            )
        )
    return or_(*ors)


async def _pedido_de_outra_equipe(session: AsyncSession, scope: TeamScope, *pedidos: str) -> bool:
    """O pedido (nº do Bling ou da plataforma) é de uma loja FORA da equipe do
    usuário? Só diz sim quando o pedido existe no espelho do Bling e nenhuma
    linha dele é de loja da equipe (30/10/2026, equipes: a busca e o custo do
    pedido não mostram pedido de outra equipe). Irrestrito: nunca."""
    if scope.unrestricted:
        return False
    numeros = [p.strip() for p in pedidos if p and p.strip()]
    if not numeros:
        return False
    lojas = (
        await session.execute(
            select(BlingOrder.loja)
            .where(or_(BlingOrder.numero.in_(numeros), BlingOrder.numeroloja.in_(numeros)))
            .distinct()
        )
    ).scalars().all()
    return bool(lojas) and not any(str(lj) in scope.bling_store_ids for lj in lojas if lj)


def _erro_outra_equipe() -> HTTPException:
    return HTTPException(403, detail={"code": "pedido_de_outra_equipe"})


# ── Novos procedimentos 3/6 (17/11/2026): o reembolso ao cliente da conversa ──
# Os dados do Pix (decisão 7) só para ADM, na tela e na resposta da API; nunca
# no export. "Aguardando ADM" não pode ser Finalizado por aqui (decisão 3).


def _ve_pix(user: User) -> bool:
    """Quem vê os dados do Pix na tela Reembolso: só ADM (o mesmo de quem aprova), e não a IA."""
    return user.role == UserRole.ADMIN and not user.e_gerente_openbot


# ── O limite do ADM também por aqui (17/11/2026, revisão da 3/6) ─────────────
# Sem isto a tela antiga fugia do ADM: o "adicionar pedido" com tipo Cliente
# lançava qualquer valor, e o PATCH subia o valor de uma linha já lançada (ou
# aprovada) sem pedir o ADM de novo. A regra é a mesma da conversa
# (`reembolso_cliente.requer_aprovacao`); o valor pago aqui é o total do pedido
# no Bling (sem ele, vai para o ADM). O ADM continua livre.


async def _pago_do_pedido(session: AsyncSession, pedido_bling: str | None) -> int | None:
    """O total do pedido no Bling, em centavos; None sem o pedido (ou zerado)."""
    pedido = (pedido_bling or "").strip()
    if not pedido:
        return None
    total = await session.scalar(
        select(func.max(BlingOrder.total)).where(BlingOrder.numero == pedido)
    )
    pago = reembolso_cliente.centavos(total)
    return pago if pago is not None and pago > 0 else None


def _centavos_do_valor(reembolso: float | None) -> int:
    """O valor do reembolso em centavos, em módulo (o Cliente fica negativo); vazio = 0."""
    if reembolso is None:
        return 0
    return reembolso_cliente.centavos(abs(reembolso)) or 0


async def _pede_o_adm(
    session: AsyncSession, reembolso: float | None, pedido_bling: str | None
) -> bool:
    """O reembolso pede o ADM pela regra da conversa? Sem valor, nada a aprovar."""
    valor = _centavos_do_valor(reembolso)
    if valor <= 0:
        return False
    return reembolso_cliente.requer_aprovacao(valor, await _pago_do_pedido(session, pedido_bling))


def _segue_o_limite_do_adm(row: Refund, tipo_depois: str | None) -> bool:
    """A linha segue o limite do ADM? A que veio do Atendimento (origem, ou com a
    aprovação/motivo preenchidos) e o reembolso Cliente da tela — senão o
    "adicionar" pequeno e o PATCH grande (ou Logística → Cliente) fugiam do ADM."""
    return (
        row.origem == reembolso_cliente.ORIGEM_ATENDIMENTO
        or bool(row.requer_aprovacao)
        or row.motivo is not None
        or tipo_depois == reembolso_cliente.TIPO_CLIENTE
    )


def _mudou_o_que_o_adm_olha(
    row: Refund,
    *,
    tipo: str | None,
    reembolso: float | None,
    pedido_bling: str | None,
    conta: str | None,
) -> bool:
    """O PATCH muda o que o limite olha: o valor PARA MAIS (em módulo), o tipo, o
    pedido ou a conta? Baixar o valor ou mexer no resto não pede o ADM de novo."""
    limpo = reembolso_cliente.texto_limpo
    return (
        _centavos_do_valor(reembolso) > _centavos_do_valor(row.reembolso)
        or limpo(tipo) != limpo(row.tipo)
        or limpo(pedido_bling) != limpo(row.pedido_bling)
        or limpo(conta) != limpo(row.conta)
    )


async def _nomes_dos_aprovadores(session: AsyncSession, rows) -> dict[UUID, str | None]:
    """{id: nome} de quem aprovou as linhas (uma consulta; nenhuma, sem aprovação)."""
    ids = {r.aprovado_por for r in rows if getattr(r, "aprovado_por", None) is not None}
    if not ids:
        return {}
    return {
        uid: nome_ou_traco(nome)
        for uid, nome in (
            await session.execute(select(User.id, User.name).where(User.id.in_(ids)))
        ).all()
    }


def _saida(row: Refund, *, ve_pix: bool, nomes: dict[UUID, str | None] | None = None) -> RefundOut:
    """O RefundOut da linha: o RefundOut nunca lê a cifra do Pix (schema); aqui ela
    vira texto só para ADM. O nome de quem aprovou vem de `nomes`."""
    out = RefundOut.model_validate(row)
    if ve_pix and row.dados_pagamento:
        out.dados_pagamento = reembolso_cliente.ler_dados_pagamento(
            row.dados_pagamento, refund_id=row.id
        )
    if row.aprovado_por is not None and nomes:
        out.aprovado_por_nome = nomes.get(row.aprovado_por)
    return out


async def _situacoes_by_pedido(
    session: AsyncSession, pedidos: set[str]
) -> dict[str, str]:
    """Situacao Bling ATUAL por numero de pedido (nome via situacao_bling;
    fallback no id cru quando o catalogo nao tem a situacao)."""
    if not pedidos:
        return {}
    rows = await session.execute(
        select(
            BlingOrder.numero,
            func.max(func.coalesce(SituacaoBling.nome, BlingOrder.situacao)),
        )
        .join(
            SituacaoBling,
            cast(SituacaoBling.id, Text) == BlingOrder.situacao,
            isouter=True,
        )
        .where(BlingOrder.numero.in_(pedidos))
        .group_by(BlingOrder.numero)
    )
    return {str(numero): nome for numero, nome in rows.all() if numero and nome}


async def _sync_reembolso_to_bling_orders(
    session: AsyncSession, pedido_bling: str | None
) -> None:
    """Replica os refunds conferidos do pedido em `bling_orders.reembolso`.

    Delega para o serviço compartilhado `sync_reembolso_for_pedido` (mesma
    lógica usada pelo ingest de pedidos). NÃO faz commit — o caller controla a
    transação."""
    await sync_reembolso_for_pedido(session, pedido_bling)


async def _refresh_margem_snapshot(
    session: AsyncSession, pedido_bling: str | None
) -> None:
    """Reconstrói a linha do pedido no snapshot `verificar_margem` (lê da view
    `_all`, sem janela de 20d) para que a página de Margem reflita o reembolso
    recém-gravado em `bling_orders`. Tolerante a falha: o reembolso já está
    commitado; um erro/lentidão no refresh não pode derrubar o save — o cron de
    30 min e o botão "atualizar" são fallbacks. Deve ser chamado APÓS o commit
    que persiste `bling_orders.reembolso`."""
    pedido = (pedido_bling or "").strip()
    if not pedido:
        return
    try:
        await _refresh_verificar_margem_for_pedido(session, pedido)
    except Exception:  # noqa: BLE001
        logger.warning("refund_margem_snapshot_refresh_failed", pedido_bling=pedido)
        # A falha deixa a transação da sessão abortada; sem este rollback o
        # `session.refresh(row)` seguinte estoura e o save (já commitado)
        # volta como erro 500 pra tela.
        await session.rollback()


def _build_where(
    search: str | None,
    platform: str | None,
    tipo: str | None,
    conferido: bool | None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
) -> list:
    where = []
    if search and search.strip():
        clause, _q = _search_clause(search.strip())
        where.append(clause)
    if platform:
        where.append(Refund.plataforma == platform)
    if tipo:
        where.append(Refund.tipo == tipo)
    if conferido is not None:
        where.append(Refund.conferido.is_(conferido))
    # Filtro por "data do conferido" (Refund.conferido_at), exposto só a admins
    # na UI. Período inclusivo [data_inicio 00:00, data_fim 23:59:59] no fuso de
    # SP. Refunds não conferidos (conferido_at NULL) ficam de fora quando há filtro.
    if data_inicio is not None:
        start = datetime.combine(data_inicio, time.min, tzinfo=SAO_PAULO)
        where.append(Refund.conferido_at >= start.astimezone(UTC))
    if data_fim is not None:
        end = datetime.combine(data_fim, time.min, tzinfo=SAO_PAULO) + timedelta(days=1)
        where.append(Refund.conferido_at < end.astimezone(UTC))
    return where


@router.get("", response_model=RefundPage)
async def list_refunds(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("reembolso", "view"))],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    platform: str | None = Query(None),
    tipo: str | None = Query(None),
    conferido: bool | None = Query(None),
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
) -> RefundPage:
    where = _build_where(search, platform, tipo, conferido, data_inicio, data_fim)
    team_clause = _team_scope_clause(await resolve_team_scope(session, user), user.id)
    if team_clause is not None:
        where = [*where, team_clause]

    stmt = (
        select(Refund)
        .where(*where)
        .order_by(desc(Refund.data).nulls_last(), desc(Refund.created_at))
        .limit(limit)
        .offset(offset)
    )
    count_stmt = select(func.count()).select_from(Refund).where(*where)
    # Totais do conjunto filtrado INTEIRO (todas as páginas), não só os `items`
    # carregados — assim o rodapé bate com a linha Reembolso do quadro Operacional.
    summary_stmt = select(
        func.coalesce(func.sum(Refund.prejuizo), 0.0),
        func.coalesce(func.sum(Refund.reembolso), 0.0),
        func.count().filter(Refund.conferido.is_(False)),
    ).where(*where)
    # O seletor de plataforma leva SÓ o recorte de equipe, nunca os filtros que
    # o usuário escolheu: com o `where` inteiro ele passa a listar apenas a
    # plataforma já selecionada e a pessoa fica presa nela, sem como trocar.
    platforms_where = [Refund.plataforma.is_not(None)]
    if team_clause is not None:
        platforms_where.append(team_clause)
    platforms_stmt = (
        select(Refund.plataforma)
        .where(*platforms_where)
        .distinct()
        .order_by(Refund.plataforma)
    )

    items = (await session.execute(stmt)).scalars().all()
    total = (await session.execute(count_stmt)).scalar_one()
    sum_prejuizo, sum_reembolso, n_a_conferir = (await session.execute(summary_stmt)).one()
    platforms = [p for p in (await session.execute(platforms_stmt)).scalars().all() if p]

    situacoes = await _situacoes_by_pedido(
        session, {item.pedido_bling for item in items if item.pedido_bling}
    )
    # 3/6 (17/11/2026): os dados do Pix só para ADM; o nome de quem aprovou.
    ve_pix = _ve_pix(user)
    nomes = await _nomes_dos_aprovadores(session, items)
    out_items = []
    for item in items:
        out = _saida(item, ve_pix=ve_pix, nomes=nomes)
        if item.pedido_bling:
            out.situacao_bling = situacoes.get(item.pedido_bling)
        out_items.append(out)

    from app.services import reembolsos

    return RefundPage(
        items=out_items,
        total=int(total or 0),
        so_leitura=await reembolsos.virada(session) is not None,
        limit=limit,
        offset=offset,
        platforms=platforms,
        total_prejuizo=round(float(sum_prejuizo or 0), 2),
        total_reembolso=round(float(sum_reembolso or 0), 2),
        total_a_conferir=int(n_a_conferir or 0),
    )


def _fmt_dt_sp(dt: datetime | None) -> str:
    """Datetime → 'dd/mm/aaaa HH:MM' no fuso de São Paulo (vazio se None)."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(SAO_PAULO).strftime("%d/%m/%Y %H:%M")


_EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("Data", "data"),
    ("Pedido Bling", "pedido_bling"),
    ("Pedido Marketplace", "pedido_marketplace"),
    ("Plataforma", "plataforma"),
    ("Conta", "conta"),
    ("Tipo", "tipo"),
    ("Prejuízo", "prejuizo"),
    ("Reembolso", "reembolso"),
    ("Reembolso em", "reembolso_at"),
    ("Chamado", "chamado"),
    ("Link chamado", "chamado_url"),
    ("Chamado resolvido", "chamado_resolvido"),
    ("Operação", "operacao"),
    ("Conferido", "conferido"),
    ("Situação Bling", "situacao_bling"),
    ("Observação", "observacao"),
    ("Criado em", "created_at"),
    # 3/6 (17/11/2026): o reembolso ao cliente da conversa, no fim da planilha.
    # Os dados do Pix NUNCA entram aqui (decisão 7 do dono) — o teste confere.
    ("Situação", "situacao"),
    ("Motivo", "motivo"),
    ("Detalhe do motivo", "motivo_detalhe"),
    ("Forma de pagamento", "forma_pagamento"),
    ("Aprovado por", "aprovado_por_nome"),
    ("Aprovado em", "aprovado_em"),
    ("Origem", "origem"),
]
# As colunas que a planilha nunca leva (o teste do export confere a lista acima).
_FORA_DO_EXPORT = frozenset({"dados_pagamento"})


@router.get("/export.xlsx")
async def export_refunds(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("reembolso", "view"))],
    search: str | None = Query(None),
    platform: str | None = Query(None),
    tipo: str | None = Query(None),
    conferido: bool | None = Query(None),
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
) -> StreamingResponse:
    """Exporta os reembolsos (com os mesmos filtros da lista) em XLSX — e o
    mesmo recorte de equipe da lista (30/10/2026: o botão é escondido na tela,
    mas a rota estava aberta para quem chamasse direto)."""
    where = _build_where(search, platform, tipo, conferido, data_inicio, data_fim)
    team_clause = _team_scope_clause(await resolve_team_scope(session, _u), _u.id)
    if team_clause is not None:
        where = [*where, team_clause]
    rows = (
        await session.execute(
            select(Refund)
            .where(*where)
            .order_by(desc(Refund.data).nulls_last(), desc(Refund.created_at))
        )
    ).scalars().all()

    situacoes = await _situacoes_by_pedido(
        session, {r.pedido_bling for r in rows if r.pedido_bling}
    )
    aprovadores = await _nomes_dos_aprovadores(session, rows)

    # Cinto: o que nunca sai na planilha fica fora mesmo se alguém o listar.
    colunas = [(label, field) for label, field in _EXPORT_COLUMNS if field not in _FORA_DO_EXPORT]

    wb = Workbook()
    ws = wb.active
    ws.title = "Reembolsos"
    ws.append([label for label, _ in colunas])

    for r in rows:
        line = []
        for _, field in colunas:
            if field == "situacao_bling":
                line.append(situacoes.get(r.pedido_bling or "", ""))
            elif field in ("data", "created_at", "reembolso_at", "aprovado_em"):
                line.append(_fmt_dt_sp(getattr(r, field, None)))
            elif field in ("conferido", "chamado_resolvido"):
                line.append("Sim" if getattr(r, field, False) else "Não")
            elif field == "situacao":
                line.append(
                    reembolso_cliente.ROTULO_SITUACAO.get(reembolso_cliente.situacao(r), "")
                )
            elif field == "motivo":
                line.append(reembolso_cliente.MOTIVOS.get(r.motivo or "", r.motivo or ""))
            elif field == "forma_pagamento":
                line.append(
                    reembolso_cliente.FORMAS.get(r.forma_pagamento or "", r.forma_pagamento or "")
                )
            elif field == "aprovado_por_nome":
                nome = aprovadores.get(r.aprovado_por) if r.aprovado_por else None
                line.append(nome or "")
            else:
                value = getattr(r, field, None)
                line.append(value if value is not None else "")
        ws.append(line)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = datetime.now(SAO_PAULO).strftime("%Y%m%d_%H%M")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="reembolsos_{stamp}.xlsx"'},
    )


def _lookup_refund_sql(view_name: str) -> str:
    return f"""
        SELECT
            MAX(v.data) AS data,
            v.pedido_bling::text AS pedido_bling,
            MAX(v.pedido_marketplace)::text AS pedido_marketplace,
            COALESCE(v.plataforma_bling, v.plataforma_financeiro)::text AS plataforma,
            btrim(v.loja_nome) AS conta,
            SUM(v.bling_custo_produtos)::double precision AS custo_produto,
            MAX(d.custo_manutencao)::double precision AS custo_manutencao
        FROM {_qualified_table(view_name)} v
        LEFT JOIN {_qualified_table("devolutions")} d
            ON d.pedido_bling = v.pedido_bling::text
            AND btrim(d.conta) = btrim(v.loja_nome)
        WHERE (
            v.pedido_bling::text = :pedido
            OR v.pedido_marketplace::text = :pedido
            OR (
                CAST(:pedido_bling AS text) IS NOT NULL
                AND v.pedido_bling::text = CAST(:pedido_bling AS text)
            )
        )
          AND v.loja_nome IS NOT NULL
          AND btrim(v.loja_nome) <> ''
        GROUP BY
            v.pedido_bling,
            COALESCE(v.plataforma_bling, v.plataforma_financeiro),
            btrim(v.loja_nome)
        ORDER BY MAX(v.data) DESC NULLS LAST
        LIMIT 20
        """  # noqa: S608


def _lookup_refund_all_sql() -> str:
    # force_refresh path (orders outside the default view's 20-day window).
    # Reads vw_bling_pedidos directly so the pedido predicate pushes down to an
    # index scan, instead of materializing the full margins view
    # (vw_conciliacao_margens_marketplace_all). That view has no date filter and
    # builds the entire pricing/freight/event machinery before the outer WHERE
    # can apply (>2 min -> proxy 502). The lookup only needs Bling-side columns,
    # which all come from vw_bling_pedidos plus the cheap financials lateral
    # (for the plataforma fallback). Output columns match _lookup_refund_sql.
    return f"""
        SELECT
            MAX(bp.data) AS data,
            bp.numero::text AS pedido_bling,
            MAX(bp.numeroloja)::text AS pedido_marketplace,
            COALESCE(bp.marketplace, f.platform::text)::text AS plataforma,
            btrim(bp.loja_nome) AS conta,
            SUM(bp.preco_custo * bp.item_quantidade::numeric)::double precision AS custo_produto,
            MAX(d.custo_manutencao)::double precision AS custo_manutencao
        FROM {_qualified_table("vw_bling_pedidos")} bp
        LEFT JOIN LATERAL (
            SELECT mf.platform
            FROM {_qualified_table("marketplace_order_financials")} mf
            WHERE mf.bling_id = bp.bling_id
              AND (bp.numeroloja IS NULL OR mf.external_order_id = bp.numeroloja)
            ORDER BY (CASE WHEN mf.external_order_id = bp.numeroloja THEN 0 ELSE 1 END),
                     mf.fetched_at DESC NULLS LAST, mf.created_at DESC
            LIMIT 1
        ) f ON true
        LEFT JOIN {_qualified_table("devolutions")} d
            ON d.pedido_bling = bp.numero::text
            AND btrim(d.conta) = btrim(bp.loja_nome)
        WHERE (
            bp.numero::text = :pedido
            OR bp.numeroloja::text = :pedido
            OR (
                CAST(:pedido_bling AS text) IS NOT NULL
                AND bp.numero::text = CAST(:pedido_bling AS text)
            )
        )
          AND bp.loja_nome IS NOT NULL
          AND btrim(bp.loja_nome) <> ''
        GROUP BY
            bp.numero,
            COALESCE(bp.marketplace, f.platform::text),
            btrim(bp.loja_nome)
        ORDER BY MAX(bp.data) DESC NULLS LAST
        LIMIT 20
        """  # noqa: S608


async def _find_bling_numero(session: AsyncSession, pedido: str) -> str | None:
    row = (
        await session.execute(
            text(
                f"""
                SELECT numero
                FROM {_qualified_table("bling_orders")}
                WHERE numero = :pedido OR numeroloja = :pedido
                ORDER BY data DESC NULLS LAST
                LIMIT 1
                """  # noqa: S608
            ),
            {"pedido": pedido},
        )
    ).first()
    return str(row[0]) if row and row[0] else None


@router.get("/order-lookup", response_model=RefundLookupPage)
async def lookup_refund_order(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("reembolso", "view"))],
    pedido: str = Query(..., min_length=1),
    force_refresh: bool = Query(False),
) -> RefundLookupPage:
    pedido = pedido.strip()
    if not pedido:
        raise HTTPException(422, detail={"code": "pedido_required"})
    if await _pedido_de_outra_equipe(session, await resolve_team_scope(session, _u), pedido):
        raise _erro_outra_equipe()

    params = {"pedido": pedido, "pedido_bling": None}

    async def _execute(sql: str) -> list:
        return list((await session.execute(text(sql), params)).mappings().all())

    rows = await _execute(_lookup_refund_sql("vw_conciliacao_margens_marketplace"))
    historico_disponivel = False
    bling_numero: str | None = None

    if not rows:
        bling_numero = await _find_bling_numero(session, pedido)
        if bling_numero:
            if force_refresh:
                params["pedido_bling"] = bling_numero
                rows = await _execute(_lookup_refund_all_sql())
            else:
                historico_disponivel = True

    return RefundLookupPage(
        items=[RefundLookupOut.model_validate(dict(row)) for row in rows],
        historico_disponivel=historico_disponivel,
        **(
            await _reembolsos_ja_lancados(
                session, pedido, rows, bling_numero=bling_numero, user=_u,
            )
        ),
    )


async def _reembolsos_ja_lancados(
    session: AsyncSession,
    pedido: str,
    rows: list,
    *,
    bling_numero: str | None,
    user: User,
) -> dict:
    """O que já existe para o pedido consultado, para a tela avisar antes de
    adicionar outro.

    Ignora o filtro de equipe e o "a finalizar" DE PROPÓSITO: são os dois
    caminhos pelos quais um lançamento some da tela de quem o fez, e é
    justamente deles que o operador precisa ser avisado.

    Devolve a LISTA, não só o número: um pedido pode ter vários reembolsos
    legítimos (tipos ou contas diferentes — 119 pedidos em produção estão nessa
    situação, um deles com 40 linhas de Extraviado). Um contador solto viraria
    ruído e o operador aprenderia a ignorar o aviso.

    O número digitado pode ser o do Bling ou o do marketplace; as linhas do
    lookup trazem o par dos dois, então a busca cobre os dois campos. Só entram
    números que apareceram para ESTE pedido, nunca um prefixo ou parte.
    """
    numeros: set[str] = {pedido.strip()}
    # No caminho do histórico as `rows` vêm vazias e só o texto digitado entraria
    # no conjunto — o aviso não apareceria justamente no pedido mais antigo, que
    # é onde o relançamento é mais provável.
    if bling_numero:
        numeros.add(str(bling_numero).strip())
    for row in rows:
        d = dict(row)
        for chave in ("pedido_bling", "pedido_marketplace"):
            valor = d.get(chave)
            if valor is not None and str(valor).strip():
                numeros.add(str(valor).strip())
    numeros = {n for n in numeros if n}
    if not numeros:
        return {"reembolsos_existentes": 0, "reembolsos_do_pedido": []}

    achados = (
        await session.execute(
            select(Refund, User.name)
            .join(User, User.id == Refund.created_by, isouter=True)
            .where(
                or_(
                    Refund.pedido_bling.in_(numeros),
                    Refund.pedido_marketplace.in_(numeros),
                )
            )
            .order_by(desc(Refund.created_at))
            .limit(20)
        )
    ).all()

    # O aviso precisa alcançar lançamento de outra equipe — é o que a pessoa não
    # vê e acaba repetindo. Mas o detalhe (valor e quem lançou) só sai para o que
    # ela já poderia ver na lista: fora disso vai só a existência e a data, que
    # bastam para ela parar e perguntar, sem expor número de outra equipe.
    scope = await resolve_team_scope(session, user)

    def _visivel(r: Refund) -> bool:
        if scope.unrestricted or r.created_by == user.id:
            return True
        # A mesma régua da conta na lista (plataforma + nome, 30/10/2026).
        return conta_no_escopo(scope, r.plataforma, r.conta)

    return {
        "reembolsos_existentes": len(achados),
        "reembolsos_do_pedido": [
            RefundExistenteOut(
                data=r.data,
                conta=r.conta if _visivel(r) else None,
                tipo=r.tipo if _visivel(r) else None,
                reembolso=r.reembolso if _visivel(r) else None,
                conferido=bool(r.conferido),
                situacao=reembolso_cliente.situacao(r),
                criado_por=nome if _visivel(r) else None,
                de_outra_equipe=not _visivel(r),
            )
            for r, nome in achados
        ],
    }


@router.get("/order-cost", response_model=RefundOrderCostOut)
async def get_order_cost(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("reembolso", "view"))],
    pedido_bling: str = Query(..., min_length=1),
    conta: str = Query(..., min_length=1),
) -> RefundOrderCostOut:
    pedido_bling = pedido_bling.strip()
    conta = conta.strip()
    if not pedido_bling or not conta:
        raise HTTPException(422, detail={"code": "pedido_and_conta_required"})
    if await _pedido_de_outra_equipe(session, await resolve_team_scope(session, _u), pedido_bling):
        raise _erro_outra_equipe()

    row = (
        await session.execute(
            text(
                f"""
                SELECT SUM(v.bling_custo_produtos)::double precision AS custo_produto
                FROM "{SCHEMA}".vw_conciliacao_margens_marketplace v
                WHERE v.pedido_bling::text = :pedido_bling
                  AND btrim(v.loja_nome) = :conta
                """  # noqa: S608
            ),
            {"pedido_bling": pedido_bling, "conta": conta},
        )
    ).mappings().first()

    return RefundOrderCostOut(
        pedido_bling=pedido_bling,
        conta=conta,
        custo_produto=row["custo_produto"] if row else None,
    )


async def _so_leitura_depois_da_virada(session: AsyncSession) -> None:
    """M-749 (Prévia 142, Parte D): depois da migração para Pedidos › Reembolsos, a tela antiga
    fica só de leitura (sem incluir, editar, finalizar nem excluir) até sair do menu (M-752). Os
    lançamentos automáticos e o Atendimento não passam por estas rotas."""
    from app.services import reembolsos

    if await reembolsos.virada(session) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "so_leitura",
                "message": "A tela Reembolso ficou só de leitura: use Pedidos › Reembolsos.",
            },
        )



@router.post("", response_model=RefundOut, status_code=status.HTTP_201_CREATED)
async def create_refund(
    body: RefundCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(require_permission("reembolso", "edit"))],
) -> RefundOut:
    await _so_leitura_depois_da_virada(session)
    agora = datetime.now(UTC)
    # 17/11/2026 (3/6): o reembolso Cliente lançado por aqui segue o limite do
    # ADM da conversa; o ADM que lança já aprova (decisão 3), como lá.
    cliente = body.tipo == reembolso_cliente.TIPO_CLIENTE
    aprova_na_hora = cliente and u.role == UserRole.ADMIN
    row = Refund(
        data=body.data,
        pedido_bling=body.pedido_bling,
        pedido_marketplace=body.pedido_marketplace,
        plataforma=body.plataforma,
        conta=body.conta,
        tipo=body.tipo,
        prejuizo=body.prejuizo,
        reembolso=body.reembolso,
        # Valor já lançado na criação = carimbo agora ("Reembolso em").
        reembolso_at=agora if body.reembolso is not None else None,
        chamado=body.chamado,
        chamado_url=body.chamado_url,
        chamado_resolvido=body.chamado_resolvido,
        operacao=body.operacao,
        conferido=False,
        observacao=body.observacao,
        created_by=u.id,
        requer_aprovacao=(
            await _pede_o_adm(session, body.reembolso, body.pedido_bling) if cliente else False
        ),
        aprovado_por=u.id if aprova_na_hora else None,
        aprovado_em=agora if aprova_na_hora else None,
    )
    session.add(row)
    await session.flush()
    pedido = row.pedido_bling  # lido antes do commit: o rollback do refresh expira o objeto
    ve_pix = _ve_pix(u)  # idem: o usuário é da mesma sessão
    await _sync_reembolso_to_bling_orders(session, pedido)
    await session.commit()
    await _refresh_margem_snapshot(session, pedido)
    await session.refresh(row)
    logger.info(
        "refund_created",
        id=str(row.id),
        pedido_bling=row.pedido_bling,
        created_by=str(u.id),
        requer_aprovacao=row.requer_aprovacao,
    )
    return _saida(row, ve_pix=ve_pix, nomes=await _nomes_dos_aprovadores(session, [row]))


@router.patch("/{refund_id}", response_model=RefundOut)
async def patch_refund(
    refund_id: UUID,
    body: RefundPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("reembolso", "edit"))],
) -> RefundOut:
    await _so_leitura_depois_da_virada(session)
    # Só a linha que a pessoa enxerga na lista (o recorte de equipe): a de
    # outra equipe é "não encontrada" (30/10/2026).
    onde = [Refund.id == refund_id]
    team_clause = _team_scope_clause(await resolve_team_scope(session, _u), _u.id)
    if team_clause is not None:
        onde.append(team_clause)
    row = (await session.execute(select(Refund).where(*onde))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "refund_not_found"})

    prev_pedido_bling = row.pedido_bling
    was_conferido = row.conferido
    prev_reembolso = row.reembolso
    # Antes do commit: o rollback do refresh da margem expira o usuário (mesma sessão).
    ve_pix = _ve_pix(_u)
    admin = _u.role == UserRole.ADMIN

    data = body.model_dump(exclude_unset=True)
    if data.get("conta") is None and "conta" in data:
        raise HTTPException(422, detail={"code": "conta_required"})

    # 17/11/2026 (revisão da 3/6): quem não é ADM e muda o valor para mais, o
    # tipo, o pedido ou a conta de uma linha que segue o limite refaz a conta
    # do limite; passando dele, a aprovação que havia cai (volta a "Aguardando
    # ADM"). A conta é a do estado DEPOIS do PATCH (o corpo sobre a linha).
    def depois(campo: str):
        return data[campo] if campo in data else getattr(row, campo)

    tipo_depois = depois("tipo")
    reembolso_depois = _clamp_cliente_reembolso(tipo_depois, depois("reembolso"))
    requer_depois = bool(row.requer_aprovacao)
    aprovado_depois = row.aprovado_em is not None
    refaz_limite = (
        not admin
        and _segue_o_limite_do_adm(row, tipo_depois)
        and _mudou_o_que_o_adm_olha(
            row,
            tipo=tipo_depois,
            reembolso=reembolso_depois,
            pedido_bling=depois("pedido_bling"),
            conta=depois("conta"),
        )
    )
    if refaz_limite:
        requer_depois = await _pede_o_adm(session, reembolso_depois, depois("pedido_bling"))
        aprovado_depois = aprovado_depois and not requer_depois
    aguardando_depois = requer_depois and not aprovado_depois

    # 3/6 (17/11/2026, decisão 3 do dono): o reembolso que pede o ADM não é
    # Finalizado antes da aprovação — nem pela tela, nem pela API.
    finalizando = data.get("conferido") is True and not row.conferido
    if finalizando and aguardando_depois:
        raise HTTPException(
            409,
            detail={
                "code": "aguardando_adm",
                "detail": "Este reembolso espera a aprovação do ADM: só depois dela pode ser "
                "marcado como Finalizado.",
            },
        )
    # O já Finalizado (pago) que passa do limite com a mudança: só o ADM muda.
    fica_finalizado = bool(row.conferido) and data.get("conferido", True) is not False
    if refaz_limite and aguardando_depois and fica_finalizado:
        raise HTTPException(
            409,
            detail={
                "code": "finalizado_pede_adm",
                "detail": "Este reembolso já está Finalizado e a mudança passa do limite: só "
                "um ADM pode fazê-la.",
            },
        )

    for key, value in data.items():
        setattr(row, key, value)
    if refaz_limite:
        row.requer_aprovacao = requer_depois
        if requer_depois:
            row.aprovado_por = None
            row.aprovado_em = None
        logger.info(
            "refund_limite_refeito",
            id=str(refund_id),
            requer_aprovacao=requer_depois,
            aguardando_adm=aguardando_depois,
            por=str(_u.id),
        )

    # Carimba quando `conferido` transiciona (false->true grava agora; true->false
    # limpa). Única fonte da data usada no quadro "Operacional — 3 meses".
    if "conferido" in data and row.conferido != was_conferido:
        row.conferido_at = datetime.now(UTC) if row.conferido else None

    # Enforce Cliente -> reembolso <= 0 against the merged state (tipo or
    # reembolso may have come from either the patch or the existing row).
    row.reembolso = _clamp_cliente_reembolso(row.tipo, row.reembolso)

    # "Reembolso em": carimba quando o VALOR muda (lançado/alterado); limpar o
    # valor limpa a data. Mexer em outros campos não toca no carimbo.
    if "reembolso" in data and row.reembolso != prev_reembolso:
        row.reembolso_at = datetime.now(UTC) if row.reembolso is not None else None

    await session.flush()
    # Ressincroniza o pedido atual; se o patch mudou o pedido, ressincroniza o
    # antigo também (perdeu este refund) antes de gravar.
    await _sync_reembolso_to_bling_orders(session, row.pedido_bling)
    if prev_pedido_bling and prev_pedido_bling != row.pedido_bling:
        await _sync_reembolso_to_bling_orders(session, prev_pedido_bling)

    pedido = row.pedido_bling  # lido antes do commit: o rollback do refresh expira o objeto
    await session.commit()
    await _refresh_margem_snapshot(session, pedido)
    if prev_pedido_bling and prev_pedido_bling != pedido:
        await _refresh_margem_snapshot(session, prev_pedido_bling)
    await session.refresh(row)
    return _saida(row, ve_pix=ve_pix, nomes=await _nomes_dos_aprovadores(session, [row]))


@router.delete("/{refund_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_refund(
    refund_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("reembolso", "delete"))],
) -> None:
    await _so_leitura_depois_da_virada(session)
    onde = [Refund.id == refund_id]
    team_clause = _team_scope_clause(await resolve_team_scope(session, _u), _u.id)
    if team_clause is not None:
        onde.append(team_clause)
    row = (await session.execute(select(Refund).where(*onde))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "refund_not_found"})
    pedido_bling = row.pedido_bling
    await session.delete(row)
    await session.flush()
    await _sync_reembolso_to_bling_orders(session, pedido_bling)
    await session.commit()
    await _refresh_margem_snapshot(session, pedido_bling)
    logger.info("refund_deleted", id=str(refund_id))
    return None
