"""M-1118 (Financeiro, 19/12/2026, Prévia 202): os cadastros Banco e Categoria da conta financeira.

Pedido do dono: "Precisamos fazer um cadastro padrão para aparecer somente a escolha que
cadastrarmos." A conta financeira (a tabela `bancos`, services/bancos.py) passa a escolher a
categoria e o banco destes cadastros (o banco deixa de ser digitado).

- Categoria (`conta_financeira_categorias`): nome (até 100, único sem diferenciar maiúscula) e
  `funciona_como` ('banco' | 'caixa' | 'carteira'), que decide os campos que a conta pede (banco =
  empresa, banco, agência e conta; caixa = só a empresa; carteira = só o banco, empresa opcional) e
  todas as regras de hoje, nunca o nome.
- Banco (`conta_financeira_bancos`): nome (igual) e a categoria (só uma que funciona como banco ou
  carteira). Renomear atualiza, na mesma gravação, o texto `banco` (e a `plataforma`, na carteira)
  das contas financeiras dele; o Nome delas não muda.
- O nome dos dois é gravado em minúsculas, como o do Parceiro (M-985).
- Em uso não sai: a recusa diz o motivo ("Em uso em 4 contas financeiras."; na categoria contam
  também os bancos: "Em uso em 5 bancos e 4 contas financeiras.") e a tela oferece desativar.
  Inativo some das listas de escolha; quem já tem continua. Com uso, o `funciona_como` da categoria
  e a categoria do banco não mudam.
- Travas: quem muda uma categoria ou um banco do cadastro trava a linha (FOR UPDATE) antes de
  contar o uso; a conta financeira que escolhe trava a categoria e o banco para leitura (FOR
  SHARE). O banco renomeado trava antes as contas financeiras dele (a mesma ordem da gravação da
  conta financeira: a conta, depois o cadastro).

Só administrador (as rotas, routers/contas_financeiras_cadastros.py). A IA do Gerente só lê: não
inclui, não altera nem exclui (services/gerente_rotas.py, BLOQUEADAS, como /api/bancos). O
Histórico grava pelo gatilho das duas tabelas (migration 0712) e a frase de cada ação
(historico/nomes.py).
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Banco
from app.models.banco import (
    FUNCIONA_COM_BANCO,
    ContaFinanceiraBanco,
    ContaFinanceiraCategoria,
)
from app.services.pedido_transicoes import chave_az

# A carga da migration 0712 (o que a produção tem depois dela; os testes põem o mesmo).
CATEGORIAS_INICIAIS = ("banco", "caixa", "carteira")
BANCOS_INICIAIS: dict[str, str] = {
    "bb": "banco",
    "bmp": "banco",
    "btg": "banco",
    "inter": "banco",
    "santander": "banco",
    "stone": "banco",
    "amazon": "carteira",
    "mercado pago": "carteira",
    "shopee": "carteira",
    "temu": "carteira",
    "tiktok": "carteira",
}
BANCOS_INATIVOS = ("bmp",)

MSG_CATEGORIA_NAO_ENCONTRADA = "Categoria não encontrada."
MSG_BANCO_NAO_ENCONTRADO = "Banco não encontrado."
MSG_CATEGORIA_REPETIDA = "Já existe uma categoria com este nome."
MSG_BANCO_REPETIDO = "Já existe um banco com este nome."
MSG_CATEGORIA_DO_BANCO = "Escolha uma categoria que funcione como banco ou carteira."
MSG_CATEGORIA_INATIVA = "Essa categoria está inativa: escolha outra."
MSG_RENOMEAR_REPETIDO = (
    "Uma empresa já tem conta financeira com esse banco, agência e conta;"
    " confira antes de renomear."
)


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def nome_limpo(nome: str) -> str:
    """Em minúsculas, sem espaço nas pontas (o schema já tirou e conferiu o tamanho)."""
    return nome.strip().lower()


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _juntar(partes: list[str]) -> str:
    cheias = [p for p in partes if p]
    if len(cheias) <= 1:
        return "".join(cheias)
    return f"{', '.join(cheias[:-1])} e {cheias[-1]}"


def texto_de_uso(bancos: int = 0, contas: int = 0) -> str:
    """ "5 bancos e 4 contas financeiras", "1 conta financeira"; "" sem uso."""
    return _juntar(
        [
            _plural(bancos, "banco", "bancos") if bancos else "",
            _plural(contas, "conta financeira", "contas financeiras") if contas else "",
        ]
    )


def frase_em_uso(bancos: int = 0, contas: int = 0) -> str:
    """A recusa do Excluir: "Em uso em 5 bancos e 4 contas financeiras." (a tela oferece
    desativar). Sem contagem (quem a usou já desfez, ou o uso veio de outra tabela): "Em uso em
    outro cadastro."."""
    return f"Em uso em {texto_de_uso(bancos, contas) or 'outro cadastro'}."


def detalhe_lote(bancos: int = 0, contas: int = 0) -> str:
    """O detalhe da janela da lixeira ("só conferir")."""
    uso = texto_de_uso(bancos, contas)
    return f"em uso em {uso}" if uso else "sem uso"


# ─────────────────────────────────────────────────────────── leitura


async def obter_categoria(
    session: AsyncSession, categoria_id: UUID, *, travar: bool = False
) -> ContaFinanceiraCategoria:
    c = await session.get(ContaFinanceiraCategoria, categoria_id, with_for_update=travar or None)
    if c is None:
        raise recusa("categoria_nao_encontrada", MSG_CATEGORIA_NAO_ENCONTRADA, 404)
    return c


async def obter_banco(
    session: AsyncSession, banco_id: UUID, *, travar: bool = False
) -> ContaFinanceiraBanco:
    b = await session.get(ContaFinanceiraBanco, banco_id, with_for_update=travar or None)
    if b is None:
        raise recusa("banco_nao_encontrado", MSG_BANCO_NAO_ENCONTRADO, 404)
    return b


async def _contar(session: AsyncSession, coluna, valor: UUID) -> int:
    return int(await session.scalar(select(func.count()).where(coluna == valor)) or 0)


async def uso_da_categoria(session: AsyncSession, categoria_id: UUID) -> tuple[int, int]:
    """(bancos do cadastro, contas financeiras) com esta categoria."""
    return (
        await _contar(session, ContaFinanceiraBanco.categoria_id, categoria_id),
        await _contar(session, Banco.categoria_id, categoria_id),
    )


async def uso_do_banco(session: AsyncSession, banco_id: UUID) -> int:
    """Contas financeiras com este banco do cadastro."""
    return await _contar(session, Banco.banco_cadastro_id, banco_id)


async def nomes_das_categorias(session: AsyncSession) -> dict[UUID, ContaFinanceiraCategoria]:
    """Todas as categorias, por id (a tabela é pequena: uma leitura só)."""
    return {c.id: c for c in (await session.scalars(select(ContaFinanceiraCategoria))).all()}


async def listar_categorias(session: AsyncSession) -> list[ContaFinanceiraCategoria]:
    """Todas, em A–Z pelo nome (sem acento e sem maiúscula)."""
    linhas = (await session.scalars(select(ContaFinanceiraCategoria))).all()
    return sorted(linhas, key=lambda c: (chave_az(c.nome), str(c.id)))


async def listar_bancos(
    session: AsyncSession,
) -> list[tuple[ContaFinanceiraBanco, ContaFinanceiraCategoria]]:
    """Todos, em A–Z pelo nome, com a categoria de cada um."""
    linhas = (
        await session.execute(
            select(ContaFinanceiraBanco, ContaFinanceiraCategoria).join(
                ContaFinanceiraCategoria,
                ContaFinanceiraCategoria.id == ContaFinanceiraBanco.categoria_id,
            )
        )
    ).tuples()
    return sorted(linhas, key=lambda x: (chave_az(x[0].nome), str(x[0].id)))


async def _ja_existe(session: AsyncSession, modelo, nome: str, menos: UUID | None) -> bool:
    q = select(modelo.id).where(func.lower(modelo.nome) == func.lower(nome))
    if menos is not None:
        q = q.where(modelo.id != menos)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


# ─────────────────────────────────────────────────────────── categoria


async def conferir_nome_categoria(
    session: AsyncSession, nome: str, menos: UUID | None = None
) -> None:
    if await _ja_existe(session, ContaFinanceiraCategoria, nome, menos):
        raise recusa("categoria_repetida", MSG_CATEGORIA_REPETIDA, 409)


async def mudar_funciona_como(
    session: AsyncSession, categoria: ContaFinanceiraCategoria, novo: str
) -> None:
    """Com uso (bancos do cadastro ou contas financeiras), o que a conta pede não muda. A categoria
    já vem travada (FOR UPDATE): ninguém passa a usá-la no meio da conta."""
    if novo == categoria.funciona_como:
        return
    bancos, contas = await uso_da_categoria(session, categoria.id)
    if bancos or contas:
        raise recusa(
            "categoria_em_uso",
            f"Em uso em {texto_de_uso(bancos, contas)}; o que a conta pede não muda.",
            409,
        )
    categoria.funciona_como = novo


async def remover_categoria(session: AsyncSession, categoria_id: UUID) -> None:
    c = await obter_categoria(session, categoria_id, travar=True)
    bancos, contas = await uso_da_categoria(session, c.id)
    if bancos or contas:
        raise recusa("categoria_em_uso", frase_em_uso(bancos, contas), 409)
    await session.delete(c)
    await session.flush()


# ─────────────────────────────────────────────────────────── banco


async def conferir_nome_banco(session: AsyncSession, nome: str, menos: UUID | None = None) -> None:
    if await _ja_existe(session, ContaFinanceiraBanco, nome, menos):
        raise recusa("banco_repetido", MSG_BANCO_REPETIDO, 409)


async def categoria_do_banco(
    session: AsyncSession, categoria_id: UUID, *, atual: UUID | None = None
) -> ContaFinanceiraCategoria:
    """A categoria escolhida para um banco do cadastro: existe, funciona como banco ou carteira e,
    se é escolhida agora, está ativa. Travada para leitura (o que ela pede não muda no meio)."""
    c = await session.get(ContaFinanceiraCategoria, categoria_id, with_for_update={"read": True})
    if c is None:
        raise recusa("categoria_nao_encontrada", MSG_CATEGORIA_NAO_ENCONTRADA)
    if c.funciona_como not in FUNCIONA_COM_BANCO:
        raise recusa("categoria_sem_banco", MSG_CATEGORIA_DO_BANCO)
    if c.id != atual and not c.ativa:
        raise recusa("categoria_inativa", MSG_CATEGORIA_INATIVA)
    return c


async def travar_contas_do_banco(session: AsyncSession, banco_id: UUID) -> None:
    """As contas financeiras deste banco, presas antes do banco (a ordem da gravação da conta
    financeira), para renomear sem cruzar com quem grava uma delas."""
    await session.execute(
        select(Banco.id).where(Banco.banco_cadastro_id == banco_id).with_for_update()
    )


async def mudar_categoria_do_banco(
    session: AsyncSession, banco: ContaFinanceiraBanco, categoria_id: UUID
) -> ContaFinanceiraCategoria:
    """Com uso (contas financeiras), a categoria do banco não muda."""
    categoria = await categoria_do_banco(session, categoria_id, atual=banco.categoria_id)
    if categoria.id != banco.categoria_id:
        if n := await uso_do_banco(session, banco.id):
            raise recusa(
                "banco_em_uso",
                f"Em uso em {texto_de_uso(contas=n)}; a categoria não muda.",
                409,
            )
        banco.categoria_id = categoria.id
    return categoria


async def renomear_nas_contas(session: AsyncSession, banco: ContaFinanceiraBanco) -> int:
    """O texto `banco` (e a `plataforma`, na carteira) das contas financeiras deste banco passa a
    ser o nome novo, na mesma gravação. O Nome da conta financeira não muda."""
    r = await session.execute(
        update(Banco)
        .where(Banco.banco_cadastro_id == banco.id)
        .values(banco=banco.nome, plataforma=case((Banco.tipo == "carteira", banco.nome)))
        .execution_options(synchronize_session=False)
    )
    return r.rowcount or 0


async def remover_banco(session: AsyncSession, banco_id: UUID) -> None:
    b = await obter_banco(session, banco_id, travar=True)
    if n := await uso_do_banco(session, b.id):
        raise recusa("banco_em_uso", frase_em_uso(contas=n), 409)
    await session.delete(b)
    await session.flush()


async def nomes_para_lote(session: AsyncSession, modelo, ids: Sequence[str]) -> dict[str, str]:
    por_uuid: dict[UUID, str] = {}
    for i in ids:
        try:
            por_uuid[UUID(str(i))] = i
        except (ValueError, TypeError, AttributeError):
            continue
    if not por_uuid:
        return {}
    q = select(modelo.id, modelo.nome).where(modelo.id.in_(list(por_uuid)))
    return {por_uuid[i]: n for i, n in (await session.execute(q)).all()}
