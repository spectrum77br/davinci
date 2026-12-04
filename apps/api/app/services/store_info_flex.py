"""Cadastros › Contas, coluna Flex: a tag de envio de cada conta (M-357, migration 0557).

Só cadastro: o Flex continua no local único até a chave da tag por conta valer (M-370,
services/flex_tag_em_uso); antes disso só `flex_tag_conta`, que nada muda, lê. A migration
sobe antes do código; enquanto a tabela não existe no banco (`tabela_no_ar`), nada muda: a lista de
contas sai sem `flex_tag`, e o PATCH da conta e a lixeira da Tag de envio ficam como antes.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, insert, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico.contexto import (
    DESMARCAR_TRANSACAO,
    MARCAR_TRANSACAO,
    ator_atual,
    deve_marcar,
)
from app.models import ProdutoCadastro, ProdutoCadastroTipo, StoreInfo, StoreInfoFlex
from app.models.flex import FLEX_PLATAFORMAS
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import produto_cadastros

TABELA = StoreInfoFlex.__tablename__
# Como a tela chama cada plataforma de FLEX_PLATAFORMAS.
ROTULOS = {"ml": "ML", "shopee": "Shopee"}
# Quantas contas a recusa da lixeira mostra pelo nome.
CONTAS_NA_MENSAGEM = 5


def plataforma_flex(plataforma: str | None) -> str | None:
    """A plataforma como em FLEX_PLATAFORMAS ("ml" ou "shopee"); None = sem Flex. (O ML está na
    conta como "ml" ou, na criada pela tela, "mercadolivre".)"""
    p = (plataforma or "").strip().lower()
    p = "ml" if p == "mercadolivre" else p
    return p if p in FLEX_PLATAFORMAS else None


async def tabela_no_ar(session: AsyncSession) -> bool:
    """A 0557 já rodou neste banco? (Perguntar não aborta a transação, como um SELECT abortaria.)"""
    nome = f'"{StoreInfoFlex.__table__.schema}".{TABELA}'
    r = await session.execute(text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": nome})
    return bool(r.scalar())


async def tags_das_contas(
    session: AsyncSession, store_ids: Sequence[UUID]
) -> dict[UUID, str] | None:
    """{conta: tag escolhida (".sp")}, só das que têm; None = a tabela ainda não está no banco."""
    if not await tabela_no_ar(session):
        return None
    linhas = await session.execute(
        select(StoreInfoFlex.store_info_id, ProdutoCadastro.nome)
        .join(ProdutoCadastro, ProdutoCadastro.id == StoreInfoFlex.flex_tag_id)
        .where(StoreInfoFlex.store_info_id.in_(store_ids))
    )
    return dict(linhas.tuples().all())


async def tag_pelo_nome(session: AsyncSession, nome: str) -> UUID | None:
    """A linha da Tag de envio no cadastro (sem olhar maiúsculas). Presa até o commit: a lixeira da
    tag espera, e a escolha não aponta para uma tag que saiu no meio."""
    return (
        await session.execute(
            select(ProdutoCadastro.id)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(
                ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO,
                func.lower(ProdutoCadastro.nome) == nome.lower(),
            )
            .with_for_update(read=True, key_share=True, of=ProdutoCadastro)
        )
    ).scalar_one_or_none()


async def _gravar(session: AsyncSession, store_id: UUID, tag_id: UUID | None) -> None:
    valores: dict[str, Any] = {"flex_tag_id": tag_id}
    if tag_id is None:
        # M-370: "—" vale na hora no robô do Flex, com qualquer chave.
        valores |= {"tag_em_uso": None, "cidade_em_uso": None, "em_uso_desde": None}
        em_uso = select(StoreInfoFlex.tag_em_uso).where(StoreInfoFlex.store_info_id == store_id)
        if await session.scalar(em_uso):
            from app.services import flex_tag_em_uso  # tardio: ele importa este módulo

            await flex_tag_em_uso.registrar_saida(session, store_id)
    troca = update(StoreInfoFlex).where(StoreInfoFlex.store_info_id == store_id).values(valores)
    if (await session.execute(troca)).rowcount or tag_id is None:
        return
    # 1ª escolha da conta: a linha nasce vazia e fora do Histórico, que assim mostra a escolha como
    # as outras, de "—" para a tag (a criação apareceria só como "registro novo").
    await session.execute(DESMARCAR_TRANSACAO)
    await session.execute(insert(StoreInfoFlex).values(store_info_id=store_id))
    ator = ator_atual()
    if deve_marcar(ator):
        marca = {"ator": str(ator.user_id), "req": str(ator.req_id)}
        await session.execute(MARCAR_TRANSACAO, marca)
    await session.execute(troca)


async def aplicar_patch(session: AsyncSession, row: StoreInfo, data: dict[str, Any]) -> None:
    """Tira `flex_tag` do corpo do PATCH da conta e grava a escolha (null = nenhuma). 422 se a tag
    não está em Cadastros › Tag de envio ou se a plataforma da conta não tem Flex. NÃO faz commit;
    chamar antes de mexer na conta (a 1ª escolha desliga o Histórico por um comando)."""
    escolheu = "flex_tag" in data
    nome: str | None = data.pop("flex_tag", None)
    if not (escolheu or "platform" in data) or not await tabela_no_ar(session):
        return
    if plataforma_flex(data.get("platform") or row.platform) is None:
        if escolheu:
            raise HTTPException(422, detail={"code": "plataforma_sem_flex"})
        # A conta mudou para uma plataforma sem Flex: lá a coluna é "—" e não daria para desmarcar.
        await _gravar(session, row.id, None)
        return
    if not escolheu:
        return
    tag_id = await tag_pelo_nome(session, nome) if nome is not None else None
    if nome is not None and tag_id is None:
        raise HTTPException(422, detail={"code": "tag_fora_do_cadastro"})
    await _gravar(session, row.id, tag_id)


async def contas_com_a_tag(session: AsyncSession, tag_id: UUID, nome: str) -> list[str]:
    """As contas ("ML kfa", A–Z; arquivadas também) com esta tag no Flex: a escolhida ou a que o
    robô do Flex diz estar em uso (texto, com ou sem o ponto)."""
    if not await tabela_no_ar(session):
        return []
    em_uso = func.ltrim(func.lower(func.btrim(StoreInfoFlex.tag_em_uso)), ".")
    linhas = await session.execute(
        select(StoreInfo.platform, StoreInfo.account_name)
        .join(StoreInfoFlex, StoreInfoFlex.store_info_id == StoreInfo.id)
        .where(or_(StoreInfoFlex.flex_tag_id == tag_id, em_uso == nome.strip().lower().lstrip(".")))
    )
    contas = (
        f"{ROTULOS.get(plataforma_flex(plataforma) or '', plataforma)} {conta or 'sem nome'}"
        for plataforma, conta in linhas
    )
    return sorted(contas, key=produto_cadastros.ordem)


def mensagem_em_uso(nome: str, contas: Sequence[str]) -> str:
    """Por que a tag não sai: as contas pelo nome (até 5 e "e mais N"). Sem nenhuma = o banco barrou
    a exclusão e a conta foi desmarcada logo depois."""
    if not contas:
        return f"A tag {nome} acabou de ser usada no Flex de uma conta. Tente de novo."
    partes = list(contas[:CONTAS_NA_MENSAGEM])
    if len(contas) > CONTAS_NA_MENSAGEM:
        partes.append(f"mais {len(contas) - CONTAS_NA_MENSAGEM}")
    lista = " e ".join(x for x in (", ".join(partes[:-1]), partes[-1]) if x)
    return (
        f"A tag {nome} está no Flex de {len(contas)} conta{'' if len(contas) == 1 else 's'}: "
        f"{lista}. Troque em Cadastros › Contas antes de excluir."
    )
