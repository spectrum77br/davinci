"""As contas que a pessoa vê no /atendimento, nos e-mails das lojas e na Garantia.

15/12/2026 (M-962, Prévia 167, Parte G1), o dono: "Cada usuário deve haver apenas as contas da
sua equipe". A divisão é a Equipe de cada conta em Cadastros › Contas (`store_info.sales_team`) e
as Equipes da pessoa em Cadastros › Usuários (`users.sales_teams`). Antes (30/10/2026) era uma
lista por pessoa, `atendimento_lojas_pessoa`: a tabela fica, sem uso.

`escopo_do_atendimento` devolve o MESMO `TeamScope` que as telas do atendimento já aplicavam:

  • admin → vê tudo (`unrestricted`), como sempre;
  • quem não é admin → só as contas das Equipes dele (`escopo_das_contas`). SEM equipe, nenhuma
    conta (o Zap vem só da caixinha, abaixo): aqui não vale o `resolve_team_scope`, em que vazio é
    irrestrito;
  • conta sem equipe, e canal ou integração sem conta no cadastro → só o admin;
  • o ZAP (M-981, 16/12/2026): com `atendimento_zap` Ver (e a Caixa), TODOS os números do Zap
    ligados à Meta, sem olhar equipe, conta, Celular ou marca (`_canais_do_zap`); Editar responde
    em todos. Quem não tem equipe também vê todos. Até a M-981, só os das contas dele
    (`zap_linhas.canais_das_contas`, que fica para a 0673);
  • as REDES: com `atendimento_redes` Ver, os comentários ("rede:*" em `canal_ids`) e o Direct
    (`TeamScope.redes`);
  • o SITE (01/12/2026): com `atendimento_sites` Ver, o chat do carrinho ("site:*") e os
    chamados/e-mails dos sites só nas caixas SAC e Laudo (`sites_caixas`; a Admin NUNCA).

A conta traz a integração dela pelo vínculo da ponte (`rotear.integracoes_das_fichas`: o FK ativo,
senão o par nome + plataforma), o canal sem integração do mesmo par (o robô da Temu/AliExpress, a
Amazon só de e-mail), os pedidos do Bling (`bling_store_ids`: Troca e Garantia) e o nome.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.team_scope import TeamScope, _chave_da_conta, _norm
from app.models import (
    AtendimentoCanal,
    AtendimentoZapNumero,
    Integration,
    StoreInfo,
    User,
    UserRole,
)
from app.services.atendimento import acesso, canais_externos

# As fichas que não são loja de venda (o CD, a venda presencial): nunca no Atendimento.
_FICHAS_QUE_NAO_SAO_LOJA = frozenset({"interno", "presencial"})
# A conta ARQUIVADA continua da equipe dela no histórico e na Garantia. Decisão do dono de
# 16/12/2026 ("Sim, continuam vendo"): a equipe vê as conversas, os e-mails e as garantias dela; os
# canais de hoje não mudam, porque só conta ativa os dá (o Zap não depende da conta, M-981).
ARQUIVADAS_DA_EQUIPE = True


def _plataforma(valor: Any) -> str:
    return str(getattr(valor, "value", valor) or "").strip().lower()


async def _canais_sem_integracao(session: AsyncSession) -> dict[tuple[str, str], set[UUID]]:
    """{(plataforma, nome da conta): os canais} dos que são loja sem ter integração: o do robô
    (Temu/AliExpress) e a Amazon só de e-mail ("amazon:<tag>")."""
    saida: dict[tuple[str, str], set[UUID]] = {}
    for c in (
        await session.execute(
            select(AtendimentoCanal).where(
                AtendimentoCanal.integration_id.is_(None),
                or_(
                    AtendimentoCanal.robo_perfil_id.is_not(None),
                    AtendimentoCanal.externo_ref.like(f"{canais_externos.PREFIXO_AMAZON}%"),
                ),
            )
        )
    ).scalars():
        if c.robo_perfil_id is not None:
            nome = ((c.cursor or {}).get("robo") or {}).get("loja") or ""
        else:
            nome = canais_externos.nome_do_canal(c)
        conta = _chave_da_conta(c.plataforma, nome)
        if conta is not None:
            saida.setdefault(conta, set()).add(c.id)
    return saida


async def escopo_das_contas(
    session: AsyncSession, equipes: Iterable[int], *, email_user: User | None = None
) -> TeamScope:
    """As contas das `equipes` em Cadastros › Contas, com as arquivadas (`ARQUIVADAS_DA_EQUIPE`) e
    sem o que não é loja (interno, presencial), com a integração e os canais de cada uma. Sem
    equipe, nenhuma."""
    from app.services.mail_atendimento import rotear

    scope = TeamScope(unrestricted=False, email_user=email_user)
    equipes = set(equipes)
    if not equipes:
        return scope
    das_equipes = select(
        StoreInfo.id,
        StoreInfo.platform,
        StoreInfo.account_name,
        StoreInfo.bling_store_id,
        StoreInfo.archived_at,
    ).where(StoreInfo.sales_team.in_(equipes))
    if not ARQUIVADAS_DA_EQUIPE:
        das_equipes = das_equipes.where(StoreInfo.archived_at.is_(None))
    ativas: set[UUID] = set()
    for fid, plataforma, nome, bling, arquivada in (await session.execute(das_equipes)).all():
        if rotear.plataforma_da_ficha(_plataforma(plataforma)) in _FICHAS_QUE_NAO_SAO_LOJA:
            continue
        scope.store_info_ids.add(fid)
        if bling:
            scope.bling_store_ids.add(bling)
        if (nm := _norm(nome)) is not None:
            scope.account_names.add(nm)
        if arquivada is not None:
            continue
        ativas.add(fid)
        if (conta := _chave_da_conta(plataforma, nome)) is not None:
            scope.platform_accounts.add(conta)
    scope.integration_ids = set((await rotear.integracoes_das_fichas(session, ativas)).values())
    if arquivadas := scope.store_info_ids - ativas:
        # A arquivada só traz a integração que foi arquivada com ela: a ativa é de quem a usa hoje.
        scope.integration_ids |= set(
            (
                await session.execute(
                    select(Integration.id)
                    .join(StoreInfo, StoreInfo.integration_id == Integration.id)
                    .where(StoreInfo.id.in_(arquivadas), Integration.archived_at.is_not(None))
                )
            ).scalars()
        )
    if not scope.platform_accounts:
        return scope
    for conta, canais in (await _canais_sem_integracao(session)).items():
        if conta in scope.platform_accounts:
            scope.canal_ids |= canais
    return scope


async def _canais_dos_sites(session: AsyncSession) -> set[UUID]:
    """Os canais do CARRINHO dos sites ("site:uranyx", "site:charlots"), sem integração."""
    from app.services.atendimento.constantes import CANAL_CARRINHO, PLATAFORMA_SITE

    return set(
        (
            await session.execute(
                select(AtendimentoCanal.id).where(
                    AtendimentoCanal.plataforma == PLATAFORMA_SITE,
                    AtendimentoCanal.canal == CANAL_CARRINHO,
                    AtendimentoCanal.integration_id.is_(None),
                    AtendimentoCanal.externo_ref.like(f"{canais_externos.PREFIXO_SITE}%"),
                )
            )
        ).scalars()
    )


async def _canais_das_redes(session: AsyncSession) -> set[UUID]:
    """Os canais dos comentários das redes ("rede:instagram:…", "rede:facebook:…")."""
    return set(
        (
            await session.execute(
                select(AtendimentoCanal.id).where(
                    AtendimentoCanal.integration_id.is_(None),
                    AtendimentoCanal.externo_ref.like(f"{canais_externos.PREFIXO_REDE}%"),
                )
            )
        ).scalars()
    )


async def _canais_do_zap(session: AsyncSession) -> set[UUID]:
    """TODOS os canais do Zap ("zap:<phone_number_id>") dos números ligados à Meta, a mesma base da
    coluna WHATSAPP do resumo (`AtendimentoZapNumero.canal_id`). Sem filtro de conta nem de marca
    (M-981, o dono: "quando o campo zap estiver liberado no cadastro do grupo do usuario, libere
    todos os zap sem restrição"). O número sem Meta (sem canal) não tem conversa: fica de fora."""
    return set(
        (
            await session.execute(
                select(AtendimentoZapNumero.canal_id).where(
                    AtendimentoZapNumero.canal_id.is_not(None)
                )
            )
        ).scalars()
    )


async def pode_o_zap(
    session: AsyncSession, user: User | None, canal_id: UUID | None, *, responder: bool = True
) -> bool:
    """A pessoa responde (ou, com `responder=False`, vê) o Zap deste número? Admin sempre; os
    outros, com `atendimento_zap` no grupo (Ver vê, Editar responde), em todos os números ligados
    à Meta (M-981)."""
    if user is None:
        return False
    if user.role == UserRole.ADMIN:
        return True
    if not (acesso.responde_zap(user) if responder else acesso.ve_zap(user)):
        return False
    return canal_id is not None and canal_id in (await _escopo(session, user)).canal_ids


# Guardado por pedido (M-962): a mesma tela pergunta mais de uma vez. Vale só na mesma transação
# (o commit ou o rollback jogam fora) e para as mesmas Equipes e permissões da pessoa.
_CHAVE_CACHE = "atendimento_escopo"


def _assinatura(user: User) -> tuple[Any, ...]:
    return (
        user.id,
        user.role,
        user.status,
        tuple(user.sales_teams or ()),
        acesso.ve_sites(user),
        acesso.ve_redes(user),
        acesso.ve_zap(user),
    )


async def _escopo(session: AsyncSession, user: User) -> TeamScope:
    """O escopo de quem não é admin (o guardado: quem recebe não mexe nele)."""
    transacao = session.sync_session.get_transaction()
    assinatura = _assinatura(user)
    guardado = session.info.get(_CHAVE_CACHE)
    if transacao is not None and guardado is not None and guardado[:2] == (transacao, assinatura):
        return guardado[2]
    scope = await _montar(session, user)
    session.info[_CHAVE_CACHE] = (session.sync_session.get_transaction(), assinatura, scope)
    return scope


async def _montar(session: AsyncSession, user: User) -> TeamScope:
    scope = await escopo_das_contas(session, user.sales_teams or (), email_user=user)
    if acesso.ve_zap(user):
        # M-981: todos os números, também para quem não tem equipe (as contas seguem a equipe).
        scope.canal_ids |= await _canais_do_zap(session)
    if acesso.ve_redes(user):
        scope.redes = True
        scope.canal_ids |= await _canais_das_redes(session)
    if acesso.ve_sites(user):
        # Atendimento › Sites (01/12/2026): o chat do carrinho dos sites e as
        # caixas SAC/Laudo dos chamados de e-mail — a Admin nunca.
        scope.canal_ids |= await _canais_dos_sites(session)
        scope.sites_caixas = acesso.CAIXAS_DOS_SITES_FORA_DO_ADMIN
    return scope


async def escopo_do_atendimento(session: AsyncSession, user: User) -> TeamScope:
    """O `TeamScope` do atendimento (e da Garantia) pelas contas das Equipes da pessoa."""
    if user.role == UserRole.ADMIN:
        return TeamScope(unrestricted=True, email_user=user)
    s = await _escopo(session, user)
    return replace(
        s,
        store_info_ids=set(s.store_info_ids),
        integration_ids=set(s.integration_ids),
        bling_store_ids=set(s.bling_store_ids),
        account_names=set(s.account_names),
        platform_accounts=set(s.platform_accounts),
        canal_ids=set(s.canal_ids),
    )
