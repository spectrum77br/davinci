"""Os centros de custo que a pessoa enxerga (M-982, Prévia 173, Parte C1; 16/12/2026).

O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode enxergar,
ele so conseguira ver os produtos do centro de custo que ele tiver acesso" (ex.: a marrocos só com
Mala).

O campo é `users.centros_custo` (migration 0679): os id de Cadastros › Centro de custo. A regra,
num lugar só (as rotas chamam daqui; `deps/auth.user_scope` NÃO muda — ele é usado por dezenas de
rotas que não são de produto):
  * administrador: sem cerca (vê tudo);
  * NULL: sem cerca (todos os centros, também os criados depois);
  * a lista com todos os centros que existem hoje: sem cerca;
  * senão: só os centros da lista (um id que saiu do cadastro não abre nada; lista vazia, nada).

O centro de um PRODUTO é o da regra que já existe (M-73; a coluna Centro de custo do Produtos 2 e
da Movimentação): o escolhido no produto; vazio, o da linha da tela Vendas; sem linha, o da
categoria — `centros_dos_codigos`, com a linha e a categoria achadas no servidor
(importacao_estoque.itens_no_servidor) e `produto_regras.centros_da_lista`. Produto sem centro: só
o administrador vê. Se a leitura do centro falhar, quem tem cerca recebe 503 (nunca "tudo").

O centro de uma LINHA da Vendas, de uma conta ou de uma aba da Compras é o departamento (a raiz
em Segmentos = `centros_custo.segment_id`; o slug é o `?department=` e o `?categoria=`): um centro
sem raiz (Insumos) não abre departamento nenhum.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CentroCusto, Segment, User, UserRole

logger = structlog.get_logger()

CODE_FORA = "centro_nao_permitido"
MSG_FORA = "Este centro de custo não está liberado para você."
CODE_SEM_LEITURA = "centro_indisponivel"
MSG_SEM_LEITURA = "Não deu para ler o centro de custo dos produtos agora. Tente de novo."


def recusa() -> HTTPException:
    """403 de um departamento, categoria ou produto de outro centro."""
    return HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": CODE_FORA, "message": MSG_FORA})


@dataclass(frozen=True)
class CercaCentros:
    """Os centros que a pessoa vê (só quem tem cerca; sem cerca é None)."""

    ids: frozenset[UUID]
    # Os slugs das raízes desses centros, na ordem de Cadastros › Centro de custo (Celular, Eletro,
    # Mala e os novos A–Z): os departamentos da Vendas e as abas da Compras que eles abrem.
    departamentos: tuple[str, ...]

    def permite(self, centro: CentroCusto | None) -> bool:
        return centro is not None and centro.id in self.ids

    def permite_departamento(self, slug: str | None) -> bool:
        return bool(slug) and slug in self.departamentos


def ids_gravados(valor: object) -> list[UUID] | None:
    """Os id de `users.centros_custo` (texto) como UUID; o que não é id fica de fora.
    None = NULL (todos)."""
    if valor is None:
        return None
    out: list[UUID] = []
    for v in valor if isinstance(valor, list) else []:
        try:
            out.append(UUID(str(v)))
        except (TypeError, ValueError):
            continue
    return out


async def _centros(session: AsyncSession) -> list[tuple[CentroCusto, Segment | None]]:
    """Os centros com a raiz, na ordem da tela Cadastros › Centro de custo."""
    from app.services.centros_custo import listar  # import tardio: centros_custo importa muito

    return await listar(session)


async def da_pessoa(session: AsyncSession, user: User) -> CercaCentros | None:
    """A cerca dos centros de `user`; None = vê todos."""
    if user.role == UserRole.ADMIN:
        return None
    gravados = ids_gravados(user.centros_custo)
    if gravados is None:
        return None
    pares = await _centros(session)
    existentes = {c.id for c, _ in pares}
    ids = frozenset(gravados) & existentes
    if existentes and ids == existentes:
        return None
    departamentos = tuple(
        r.slug for c, r in pares if c.id in ids and r is not None and r.parent_id is None
    )
    return CercaCentros(ids, departamentos)


async def para_o_me(session: AsyncSession, user: User) -> dict[str, list[str] | None]:
    """O que o /api/auth/me manda para a tela esconder as abas (M-982 item 2 / M-984):
    `centros_custo` (os id) e `centros_departamentos` (os slugs que eles abrem na Vendas e na
    Compras). Os dois null = sem cerca (administrador ou todos os centros)."""
    cerca = await da_pessoa(session, user)
    if cerca is None:
        return {"centros_custo": None, "centros_departamentos": None}
    ordem = [c.id for c, _ in await _centros(session)]
    return {
        "centros_custo": [str(i) for i in ordem if i in cerca.ids],
        "centros_departamentos": list(cerca.departamentos),
    }


async def exigir_departamento(
    session: AsyncSession, user: User, slug: str | None
) -> CercaCentros | None:
    """A cerca de `user`; com `slug` (departamento da Vendas ou aba da Compras) fora dela, 403."""
    cerca = await da_pessoa(session, user)
    if cerca is not None and slug is not None and not cerca.permite_departamento(slug):
        raise recusa()
    return cerca


# ------------------------------------------------------------------ o centro dos produtos


async def centros_dos_codigos(
    session: AsyncSession, skus: Iterable[str]
) -> dict[str, CentroCusto | None]:
    """{código (sem espaços em volta): o Centro de custo do produto} pela regra do produto (o
    escolhido; vazio, o da linha da Vendas; sem linha, o da categoria). Código que não serve de
    chave fica com None."""
    from app.services import produto_regras as pregras
    from app.services.importacao_estoque import itens_no_servidor

    itens = await itens_no_servidor(session, skus)
    if not itens:
        return {}
    centros = await pregras.centros_da_lista(session, itens)
    return {i.sku: centros.get(i.sku) for i in itens}


async def codigos_permitidos(
    session: AsyncSession, cerca: CercaCentros | None, skus: Iterable[str]
) -> set[str]:
    """Os códigos de `skus` (como vieram) que a cerca deixa ver: o centro do produto é um dos da
    pessoa. Sem cerca, todos. A leitura que falha vira 503 (fechado, nunca "tudo")."""
    codigos = [s for s in skus if isinstance(s, str) and s.strip()]
    if cerca is None:
        return set(codigos)
    if not codigos:
        return set()
    try:
        async with session.begin_nested():
            centros = await centros_dos_codigos(session, codigos)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 — sem o centro, quem tem cerca não vê nada
        logger.warning("centro_custo_acesso.leitura_falhou", erro=type(e).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": CODE_SEM_LEITURA, "message": MSG_SEM_LEITURA},
        ) from None
    return {s for s in codigos if cerca.permite(centros.get(s.strip()))}


async def permite_codigo(session: AsyncSession, cerca: CercaCentros | None, sku: str) -> bool:
    """Se o produto `sku` é de um centro da pessoa (sem cerca, sempre)."""
    return cerca is None or sku in await codigos_permitidos(session, cerca, [sku])
