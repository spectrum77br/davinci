"""Os centros de custo que a pessoa enxerga (M-982, Prévia 173, Parte C1; 16/12/2026).

O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode enxergar,
ele so conseguira ver os produtos do centro de custo que ele tiver acesso" (ex.: a marrocos só com
Mala).

O campo é `users.centros_custo` (migration 0679): os id de Cadastros › Centro de custo. A regra,
num lugar só (as rotas chamam daqui; `deps/auth.user_scope` cerca pela mesma regra só as linhas da
Vendas, `PricingProduct` — `centros_de_custo=False` tira essa cerca; as outras tabelas não mudam):
  * administrador: sem cerca (vê tudo);
  * NULL: sem cerca (todos os centros, também os criados depois);
  * a lista com todos os centros que existem hoje: sem cerca;
  * senão: só os centros da lista (um id que saiu do cadastro não abre nada; lista vazia, nada).

O centro de um PRODUTO é o da regra que já existe (M-73; a coluna Centro de custo do Produtos 2 e
da Movimentação): o escolhido no produto; vazio, o da linha da tela Vendas; sem linha, o da
categoria — `centros_dos_codigos`, com a linha e a categoria achadas no servidor
(importacao_estoque.itens_no_servidor) e `produto_regras.centros_da_lista`. Produto sem centro: só
o administrador vê. Se a leitura do centro falhar, quem tem cerca recebe 503 (nunca "tudo").
O código que chega como NÚMERO, sem a tag de envio (b777 em vez de b777.cd), acha a categoria
pelos códigos com tag do mesmo número (`_categorias_pelo_numero`; correção da M-982).

O centro de uma LINHA da Vendas, de uma conta ou de uma aba da Compras é o departamento (a raiz
em Segmentos = `centros_custo.segment_id`; o slug é o `?department=` e o `?categoria=`): um centro
sem raiz (Insumos) não abre departamento nenhum.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import TextClause, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import CentroCusto, Segment, User, UserRole

if TYPE_CHECKING:
    from app.services.produto_regras import ItemLista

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
    chave fica com None. O código que não está em `products` (o NÚMERO, sem a tag de envio) acha
    a categoria pelos códigos com tag do mesmo número (`_categorias_pelo_numero`), sem mudar a
    ordem da regra."""
    from app.services import produto_regras as pregras
    from app.services.importacao_estoque import itens_no_servidor

    itens = await itens_no_servidor(session, skus)
    if not itens:
        return {}
    pelo_numero = await _categorias_pelo_numero(session, itens)
    if pelo_numero:
        itens = [
            replace(i, categoria=pelo_numero[i.sku]) if i.sku in pelo_numero else i for i in itens
        ]
    centros = await pregras.centros_da_lista(session, itens)
    return {i.sku: centros.get(i.sku) for i in itens}


# Quantos códigos vão de uma vez a `centros_dos_codigos`: cada código é um parâmetro da consulta
# (o Postgres aceita 32.767) e uma lista inteira pode ter milhares (estoque_anuncios.LOTE_CODIGOS).
LOTE_CODIGOS = 5000


async def centros_em_lotes(
    session: AsyncSession, skus: Iterable[str | None]
) -> dict[str, CentroCusto | None]:
    """`centros_dos_codigos` dos `skus` crus (com .strip(), sem repetir), em lotes de
    LOTE_CODIGOS, uma vez para a lista toda. A chave é o código com .strip() e as maiúsculas como
    vieram. Num savepoint: a falha não estraga a sessão de quem chamou e sobe para ele decidir
    (quem tem cerca recebe 503, nunca "tudo")."""
    codigos = sorted({s.strip() for s in skus if isinstance(s, str) and s.strip()})
    out: dict[str, CentroCusto | None] = {}
    if not codigos:
        return out
    async with session.begin_nested():
        for i in range(0, len(codigos), LOTE_CODIGOS):
            out.update(await centros_dos_codigos(session, codigos[i : i + LOTE_CODIGOS]))
    return out


# M-982, correção (16/12/2026; achado da revisão da cerca): o código que chega como NÚMERO, sem a
# tag de envio — b777 em vez de b777.cd: a busca do Alterar/Incluir da Pedidos
# (pedido_alteracoes.buscar_pelo_numero) e o que a tela grava no incluir-produto/trocar-produto, e
# o Filtrar dos Anúncios com por_numero=1 — não está em `products`, e a categoria (M-203) só era
# achada pelo código exato (importacao_estoque.itens_no_servidor). Sem linha na Vendas, o centro
# virava None: quem tem cerca perdia o produto (sumia da busca e gravar dava 403). Agora, sem o
# código exato, vale a categoria dos códigos com tag do MESMO número (`sku_base_sql`, a regra da
# `sku_base` e do número do ERP), cada código com a do registro mais recente não excluído (como
# em itens_no_servidor). Critério quando os códigos do número dão centros diferentes (b777.cd de
# Mala e b777.pi de Celular): NENHUM — o número fica sem centro (só quem não tem cerca o vê). O
# "algum" não serve: o item da busca é o número inteiro (o nome e o saldo somam os armazéns) e o
# Incluir grava o número, então abriria a peça do outro centro para as duas pessoas. Código do
# número sem categoria (ou com categoria sem centro) não decide nem impede: ele não é de outro
# centro. A ordem da regra fica: o escolhido no produto (pela sku_base = o número) e a linha da
# Vendas continuam vencendo a categoria (o item com linha nem é lido aqui).
# O LIKE só adianta o corte (o código sempre começa pela 1ª peça do número, como em
# nf_falta_duimp_ncm); com números demais, ele custaria mais que ler a tabela inteira uma vez.
_PREFIXOS_MAX = 64


def _numeros_sql(com_prefixos: bool) -> TextClause:
    """Os códigos não excluídos de `products` cujo número (`sku_base_sql`) é um de :bases, com a
    categoria (o nome) — o mais recente primeiro em cada código."""
    from app.services.produto_regras import sku_base_sql

    schema = get_settings().database_schema
    corte = " AND lower(btrim(p.sku)) LIKE ANY(:prefixos)" if com_prefixos else ""
    # Só o schema das settings entra no texto; os códigos vão como parâmetro.
    return text(
        "SELECT x.chave, x.base, pc.name FROM ("  # noqa: S608
        f" SELECT lower(btrim(p.sku)) AS chave, {sku_base_sql('p.sku', schema)} AS base,"
        " p.category, p.updated_at"
        f' FROM "{schema}".products p'
        " WHERE upper(coalesce(btrim(p.situacao), '')) <> 'E'"
        f" AND btrim(coalesce(p.sku, '')) <> ''{corte}) x"
        " JOIN unnest(CAST(:bases AS text[])) AS q(base) ON q.base = x.base"
        f' LEFT JOIN "{schema}".product_categories pc'
        " ON CAST(pc.bling_category_id AS text) = btrim(x.category)"
        " ORDER BY x.chave, x.updated_at DESC"
    )


def _like(texto: str) -> str:
    """O texto literal num padrão do LIKE (o "\\" é o escape padrão do Postgres)."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _categorias_pelo_numero(
    session: AsyncSession, itens: Sequence[ItemLista]
) -> dict[str, str]:
    """{código: a categoria que vale para ele} só dos `itens` sem categoria e sem linha da Vendas
    cujo código exato não está em `products` (não excluído): a categoria dos códigos com tag do
    mesmo número, quando todos os que têm centro dão o MESMO centro (ver o comentário acima).
    Uma consulta para todos; sem item assim, nenhuma."""
    from app.services import produto_regras as pregras

    candidatos = [i for i in itens if i.categoria is None and i.linha is None]
    if not candidatos:
        return {}
    tags = await pregras.tags_de_envio(session)
    bases = {i.sku: b for i in candidatos if (b := pregras.base_valida(i.sku, tags))}
    if not bases:
        return {}
    alvo = sorted(set(bases.values()))
    prefixos = sorted({_like(b.split("+", 1)[0]) + "%" for b in alvo})
    com_prefixos = len(prefixos) <= _PREFIXOS_MAX
    params: dict[str, list[str]] = {"bases": alvo}
    if com_prefixos:
        params["prefixos"] = prefixos
    categoria_do_codigo: dict[str, str | None] = {}
    codigos_do_numero: dict[str, list[str]] = {}
    for chave, base, nome in (await session.execute(_numeros_sql(com_prefixos), params)).all():
        if chave in categoria_do_codigo:
            continue  # o mesmo código em outro dono: vale o mais recente (veio primeiro)
        categoria_do_codigo[chave] = (nome or "").strip() or None
        codigos_do_numero.setdefault(base, []).append(chave)
    if not codigos_do_numero:
        return {}
    centros = list((await session.execute(select(CentroCusto))).scalars())
    gravados = await pregras.centros_gravados_nas_categorias(session)
    out: dict[str, str] = {}
    for sku, base in bases.items():
        codigos = codigos_do_numero.get(base) or []
        if sku.lower() in codigos:
            continue  # o código exato existe, sem categoria: como antes (sem centro)
        por_centro: dict[UUID, str] = {}
        for codigo in sorted(codigos):
            categoria = categoria_do_codigo[codigo]
            centro = pregras.centro_por_categoria(centros, categoria, gravados)
            if centro is not None and categoria is not None:
                por_centro.setdefault(centro.id, categoria)
        if len(por_centro) == 1:
            out[sku] = next(iter(por_centro.values()))
    return out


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
