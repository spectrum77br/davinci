"""A linha SUCATA da tela Vendas (M-864, 14/12/2026; Prévia 153, parte C).

Linha SUCATA = Condição Salvado (todos os códigos dela, `linha_salvado`) E Categoria de venda
Avulso E Descrição terminando em " SUCATA" (ex.: o z2845 "Uranyx S7 32.256 SUCATA"). As TRÊS
juntas: Salvado + Avulso sem SUCATA no nome, ou só o nome, é linha como outra qualquer.

A linha aparece na Vendas com o estoque e o custo dela, mas não tem preço em nenhuma conta: as
células saem em branco ("—"), nada é enviado a loja nenhuma e a conferência não a lê. O cartão
vermelho (Salvado) e a queima (Avulso) seguem a regra de sempre.

Quem usa o preço da Tabela (`calc.calculate`) pergunta aqui ANTES e passa `sucata=`. O nome é
olhado primeiro: sem nenhuma linha com SUCATA no fim do nome, nenhuma consulta é feita.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PricingProduct, Segment
from app.services.pricing.condicao_linha import (
    _sem_acento,
    condicao_da_linha,
    linha_salvado,
    pecas_da_grade,
)
from app.services.produto_condicao import carregar_leitor

PALAVRA_SUCATA = "sucata"
CATEGORIA_AVULSO = "avulso"
# O motivo do envio recusado (o texto que a pessoa lê no resultado).
TEXTO_SUCATA = "Linha SUCATA: não tem preço na tabela, nada é enviado"


def _chave(texto: str | None) -> str:
    return _sem_acento(str(texto or "")).strip().lower()


def nome_sucata(nome: str | None) -> bool:
    """A Descrição termina na palavra SUCATA, com o aparelho antes dela ("SUCATA APARELHO" e
    "SUCATA" sozinha não). Sem olhar maiúscula, acento nem espaço a mais."""
    palavras = _chave(nome).split()
    return len(palavras) > 1 and palavras[-1] == PALAVRA_SUCATA


def categoria_avulso(nome: str | None, slug: str | None) -> bool:
    """A Categoria de venda Avulso, pelo nome ou pelo slug (como a devolução a acha)."""
    return CATEGORIA_AVULSO in (_chave(nome), _chave(slug))


def linha_sucata(
    nome: str | None, *, avulso: bool, codigos: Sequence[tuple[str, Sequence[str]]]
) -> bool:
    """A regra inteira. `codigos` = `CondicaoDaLinha.codigos` (cada código com as condições)."""
    return nome_sucata(nome) and avulso and linha_salvado(codigos)


async def linhas_sucata(session: AsyncSession, linhas: Iterable[PricingProduct]) -> set[UUID]:
    """Os ids das linhas SUCATA entre as `linhas`. Nenhuma com SUCATA no fim do nome: conjunto
    vazio e nenhuma consulta; senão, uma leitura das categorias e uma do cadastro das peças."""
    pelo_nome = [p for p in linhas if nome_sucata(p.name)]
    if not pelo_nome:
        return set()
    avulsas = {
        sid
        for sid, nome, slug in (
            await session.execute(
                select(Segment.id, Segment.name, Segment.slug).where(
                    Segment.id.in_({p.segment_id for p in pelo_nome})
                )
            )
        ).all()
        if categoria_avulso(nome, slug)
    }
    candidatas = [p for p in pelo_nome if p.segment_id in avulsas]
    if not candidatas:
        return set()
    leitor = await carregar_leitor(session, pecas_da_grade([p.sku for p in candidatas]))
    return {
        p.id
        for p in candidatas
        if linha_sucata(p.name, avulso=True, codigos=condicao_da_linha(leitor, p.sku).codigos)
    }


async def eh_linha_sucata(session: AsyncSession, linha: PricingProduct) -> bool:
    return linha.id in await linhas_sucata(session, [linha])
