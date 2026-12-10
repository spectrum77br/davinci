"""Tag de envio do produto sem tag no código (M-463, migration 0567).

Em qual tag conta o estoque de um código: a do fim dele (dg057.sp → .sp); senão, a escolhida no
cadastro do produto (`produto_regras.tag_envio_id`: z0218 → .dv). Só muda onde o estoque conta: o
código, os pedidos, os anúncios e o Bling ficam como estão. Kit não tem Tag de envio própria.

A chave da linha é o código em minúsculas, a mesma de z0218.sp: por isso quem lê olha antes o fim do
código, e o código com tag não grava nem apaga aqui.
"""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, ProdutoCadastro, ProdutoRegra
from app.services.produto_prioridade import tag_pedida
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio
from app.services.store_info_flex import tag_pelo_nome

MSG_KIT = "Kit não tem Tag de envio própria."
MSG_INVALIDA = "Escolha uma tag de Cadastros › Produtos › Tag de envio."


class TagEnvioRecusadaError(Exception):
    def __init__(self, code: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem


async def tags_gravadas(session: AsyncSession) -> dict[str, str]:
    """{"z0218": ".dv"}: os produtos com a Tag de envio preenchida, numa consulta só."""
    linhas = await session.execute(
        select(ProdutoRegra.sku_base, ProdutoCadastro.nome).join(
            ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.tag_envio_id
        )
    )
    return {base: nome.strip().lower() for base, nome in sorted(linhas.tuples())}


def tag_gravada(sku: str | None, tags: list[str], gravadas: Mapping[str, str]) -> str | None:
    """Só a do cadastro do produto, se ela está em `tags`; kit e código que termina em tag (a .us
    que virou tag depois): nenhuma."""
    codigo = (sku or "").strip().lower()
    tag = None if "+" in codigo or tag_do_sku(codigo, tags) else gravadas.get(codigo)
    return tag if tag in tags else None


def tag_de_envio(sku: str | None, tags: list[str], gravadas: Mapping[str, str]) -> str | None:
    """A tag do fim do código; sem ela, a do cadastro do produto."""
    return tag_do_sku(sku, tags) or tag_gravada(sku, tags, gravadas)


async def _kit(session: AsyncSession, codigo: str) -> bool:
    """Com "+" ou, em `products`, só como composição (formato E: o kit de malas não tem "+")."""
    formatos = await session.execute(
        select(Product.formato).where(
            func.lower(func.btrim(Product.sku)) == codigo,
            or_(Product.situacao.is_(None), Product.situacao != "E"),
        )
    )
    return "+" in codigo or set(formatos.scalars()) == {"E"}


async def conferir_codigo(session: AsyncSession, sku: str) -> None:
    """O código pode ter a Tag de envio? Kit e código com tag: TagEnvioRecusadaError."""
    codigo = sku.strip().lower()
    if await _kit(session, codigo):
        raise TagEnvioRecusadaError("tag_envio_kit", MSG_KIT)
    tag = tag_do_sku(codigo, await tags_de_envio(session))
    if tag:
        raise TagEnvioRecusadaError(
            "tag_envio_no_codigo",
            f"O código {sku.strip()} já termina em {tag}: a tag é a do código.",
        )


async def conferir(session: AsyncSession, sku: str, valor: object) -> UUID | None:
    """O id da tag pedida (".dv", "dv" ou ".DV"); null ou vazio = None (apaga). Levanta
    TagEnvioRecusadaError."""
    await conferir_codigo(session, sku)
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    tag_id = await tag_pelo_nome(session, tag_pedida(valor)) if isinstance(valor, str) else None
    if tag_id is None:
        raise TagEnvioRecusadaError("tag_envio_invalida", MSG_INVALIDA)
    await _armazem_livre(session, sku, tag_pedida(valor))
    return tag_id


async def _armazem_livre(session: AsyncSession, sku: str, tag: str) -> None:
    """M-686 item 4 (10/12/2026): o campo recusa o armazém que outro código do número já ocupa
    (bp003 → .ci com o bp003.ci no ar): "O armazém .ci do bp003 já existe." Excluído não ocupa."""
    tag = "." + str(tag or "").strip().lower().lstrip(".")
    outro = (sku or "").strip().lower() + tag
    ocupado = await session.scalar(
        select(Product.sku)
        .where(
            func.lower(func.btrim(Product.sku)) == outro,
            or_(Product.situacao.is_(None), Product.situacao != "E"),
        )
        .limit(1)
    )
    if ocupado is not None:
        raise TagEnvioRecusadaError(
            "tag_envio_ocupada", f"O armazém {tag} do {sku.strip()} já existe."
        )


async def gravar(
    session: AsyncSession, sku: str, tag: str, *, ator: UUID | None, so_vazio: bool = False
) -> bool:
    """Grava a Tag de envio do produto e diz se gravou. `so_vazio`: quem já tem fica como está.
    NÃO faz commit."""
    tag_id = await conferir(session, sku, tag)
    if tag_id is None:
        raise TagEnvioRecusadaError("tag_envio_invalida", MSG_INVALIDA)
    coluna = ProdutoRegra.tag_envio_id
    novo = {"tag_envio_id": tag_id, "atualizado_por": ator, "atualizado_em": func.now()}
    r = await session.execute(
        insert(ProdutoRegra)
        .values(sku_base=sku.strip().lower(), **novo)
        .on_conflict_do_update(
            index_elements=[ProdutoRegra.sku_base],
            set_=novo,
            where=coluna.is_(None) if so_vazio else coluna.is_distinct_from(tag_id),
        )
    )
    return bool(r.rowcount)
