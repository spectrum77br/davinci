"""Respostas prontas por equipe (03/11/2026).

O Eduardo: "separe por 3 equipes que separamos la mas as q ja tem la deixe pra
todos mas as novas que eles vao criar vai ter essa ideia de especifico por
equipe". A equipe é a de vendas de 30/10/2026 (`deps/team_scope.py`): o número
de `users.sales_teams` e de `store_info.sales_team`, e vale a lista de Cadastros ›
Venda › Equipe (M-925, 15/12/2026; `services/equipes.py`). Os outros códigos de
`sales_teams` (o cairo tem 201 e 10001) não são equipe do atendimento: quem só tem
esses fica sem equipe.

`atendimento_modelos.equipe` NULL = para todos (as de antes da 0443).

  • quem vê: o admin, todas; os outros, as "para todos" + as da equipe dele;
  • o agente (`consultar_manual`): as "para todos" + as da equipe da LOJA da
    conversa (`equipes_da_loja`).

05/11/2026, o Eduardo: "os 3 grupos devem poder desativar as respostas padroes
pra deixar quais eles querem ... se um desativar e outro nao nao afeta o outro".
Cada equipe desativa uma "para todos" só para ela (`atendimento_modelos_desativados`):
some do "/" e do menu dela, e continua na aba para reativar. É a lista da equipe,
não o conhecimento da IA: o agente segue usando as "para todos" que o admin deixou
ativas (o `ativo` da resposta, que vale para todos).

Quem cria, edita e apaga fica no router (depende da fase de observação).
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoModelo, AtendimentoModeloDesativado, User, UserRole
from app.models.pricing import StoreInfo
from app.services.equipes import e_codigo_de_equipe, equipes_do_cadastro


def equipe_valida(numero: object) -> bool:
    """O código é de uma equipe do cadastro (a última leitura: quem confere lê antes)."""
    return e_codigo_de_equipe(numero)


def equipes_do_usuario(user: User) -> frozenset[int]:
    """As equipes do atendimento da pessoa. Admin não é "de equipe": vê todas."""
    if user.role == UserRole.ADMIN:
        return frozenset()
    return frozenset(t for t in user.sales_teams or [] if equipe_valida(t))


def ve_todas(user: User) -> bool:
    return user.role == UserRole.ADMIN


def clausula_visivel(user: User):
    """O WHERE da lista de quem pediu (None = sem filtro, o admin)."""
    if ve_todas(user):
        return None
    return clausula_das_equipes(equipes_do_usuario(user))


def clausula_das_equipes(equipes: set[int] | frozenset[int]):
    """As "para todos" + as destas equipes."""
    m = AtendimentoModelo
    if not equipes:
        return m.equipe.is_(None)
    return or_(m.equipe.is_(None), m.equipe.in_(sorted(equipes)))


async def desativadas_por_modelo(
    session: AsyncSession, modelo_ids: Iterable[UUID]
) -> dict[UUID, set[int]]:
    """{resposta: as equipes que a desativaram só para elas}."""
    ids = list(modelo_ids)
    if not ids:
        return {}
    d = AtendimentoModeloDesativado
    saida: dict[UUID, set[int]] = {}
    for modelo_id, equipe in (
        await session.execute(select(d.modelo_id, d.equipe).where(d.modelo_id.in_(ids)))
    ).all():
        saida.setdefault(modelo_id, set()).add(equipe)
    return saida


async def marcar_nas_equipes(
    session: AsyncSession,
    modelo_id: UUID,
    equipes: Iterable[int],
    *,
    ativo: bool,
    quem: UUID | None = None,
) -> None:
    """Ativa ou desativa a resposta só nestas equipes (repetir não muda nada)."""
    d = AtendimentoModeloDesativado
    lista = sorted(equipes)
    if ativo:
        await session.execute(delete(d).where(d.modelo_id == modelo_id, d.equipe.in_(lista)))
    elif lista:
        await session.execute(
            insert(d)
            .values([{"modelo_id": modelo_id, "equipe": e, "desativada_por": quem} for e in lista])
            .on_conflict_do_nothing()
        )


async def limpar_desativadas(session: AsyncSession, modelo_id: UUID) -> None:
    """A resposta passou a ser de uma equipe: a escolha das outras não vale mais."""
    d = AtendimentoModeloDesativado
    await session.execute(delete(d).where(d.modelo_id == modelo_id))


async def equipes_da_loja(session: AsyncSession, integration_id: UUID | None) -> set[int]:
    """A equipe da loja da conversa: a `sales_team` da ficha da integração.

    Pelo FK da ficha; sem ele, pela ponte do e-mail (`rotear.integracoes_das_fichas`:
    o FK ativo, senão o par nome + plataforma), a mesma do escopo do atendimento.
    Loja sem equipe (ou conversa sem integração) = só as "para todos".
    """
    if integration_id is None:
        return set()
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    times = set(
        (
            await session.execute(
                select(StoreInfo.sales_team).where(StoreInfo.integration_id == integration_id)
            )
        ).scalars()
    )
    if not {t for t in times if equipe_valida(t)}:
        from app.services.mail_atendimento import rotear

        da_ficha = await rotear.integracoes_das_fichas(session)
        fichas = {f for f, i in da_ficha.items() if i == integration_id}
        if fichas:
            times |= set(
                (
                    await session.execute(
                        select(StoreInfo.sales_team).where(StoreInfo.id.in_(fichas))
                    )
                ).scalars()
            )
    return {t for t in times if equipe_valida(t)}
