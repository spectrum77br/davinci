"""Cadastros › Centro de custo (M-76, Harry 25/11/2026): regras e contagem de uso.

Os três fixos (Celular, Eletro e Mala) são as raízes de Cadastros › Segmentos (`segment_id`).
Centro novo nasce sem raiz. Regras (o router chama daqui; a aba Segmentos também):
- nome com até 60 letras, sem repetir (sem olhar maiúsculas); nem o nome de uma raiz de
  Segmentos que não é centro de custo (o "Catálogo"), para não haver dois "Catálogo";
- os fixos não mudam de nome (aqui nem pela aba Segmentos): as outras telas têm Celular, Eletro e
  Mala escritos fixos (lib/categorias.ts, Lojas, Importação, Produtos 2…);
- excluir: fixo nunca; os outros só sem uso (`uso_do_centro`).

M-153 (Harry 28/11/2026), etapa 1 — a caixinha "Tabela de Preços" (`centros_custo.tabela_precos`):
- Celular, Eletro e Mala: marcados e travados (desmarcar é recusado);
- centro novo nasce desmarcado e sem raiz. Marcar (só administrador) cria, na mesma transação, a
  raiz ATIVA em Segmentos com o nome do centro e grava `segment_id` (o centro vira botão na Tabela
  de Preços e aceita categoria de venda); nome já usado por outra raiz é recusado;
- desmarcar (e a lixeira de um centro novo marcado): só sem categoria de venda (nem desativada),
  conta na aba Contas ou linha na Tabela de Preços, e sem conta nem dia gravado na Conferência
  (M-433); aceito, limpa `segment_id` e apaga a raiz vazia;
- TRAVAS (`segmentos_fora_do_produto` / `recusar_fora_do_produto`): a raiz de centro não fixo e os
  filhos dela não vão para o produto da tela Produtos (`products.segment_id`) nem para a linha da
  Tabela de Preços (`pricing_products.segment_id`) — o segmento do produto vence a Tabela de Preços
  na nota (nf_emissao_gerar) e o produto perderia a DUIMP e a mensagem da nota. A etapa 2 libera.

M-728 (10/12/2026): o uso conta também as tarefas da Contas › Gerente que marcam o centro
(`pricing_tarefas.centro_custo_ids`, sem FK): o centro marcado numa tarefa não sai.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CentroCusto,
    ConferenciaDia,
    ConferenciaShopeeConta,
    PricingAccount,
    PricingProduct,
    PricingTarefa,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    StoreInfo,
    User,
)
from app.models.centro_custo import NOME_MAX
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.models.pricing_tarefa import AREA_CONTAS
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO
from app.schemas.segments import _slugify
from app.services.categorias_ordem import posicao_categoria
from app.services.financeiro_contas import contas_do_centro
from app.services.produto_cadastros import igual, normalizar, ordem
from app.services.store_departments import resolve_store_departments

MSG_FIXO_NOME = (
    "Celular, Eletro e Mala não mudam de nome: o sistema procura esses nomes em outras telas."
)

# M-89 (Harry 26/11/2026): o tipo "Tipo de conta" da tela Cadastros › Produtos (tabela "Lojas").
# NÃO é lista nova: as linhas são os centros de custo com raiz em Segmentos (Celular, Eletro,
# Mala), de onde sai a coluna "Tipo" da tela Lojas. Não tem linha em produto_cadastro_tipos: id
# fixo só para a tela, como o tipo "Categoria de venda". Só para ver (sem lápis nem lixeira).
TIPO_CONTA_ID = UUID("3b8e2f64-89a1-4c7d-a2e5-1f0c4b9d7a89")
MSG_FIXO_TABELA = "Celular, Eletro e Mala ficam sempre na tela Vendas."
# M-674: a caixinha "Compras" dos fixos (a mesma frase da tela).
MSG_FIXO_COMPRAS = "Celular, Eletro e Mala ficam sempre na tela Compras."
# M-153, etapa 1: as travas que protegem a DUIMP e a mensagem da nota fiscal.
MSG_FORA_DO_PRODUTO = (
    "O segmento de um centro de custo novo (e as categorias de venda dele) ainda não vai para o "
    "produto: por enquanto ele fica só na tela Vendas."
)
MSG_FORA_DA_LINHA = (
    "Na tela Vendas, um centro de custo novo ainda não tem linhas: o segmento dele (e as "
    "categorias de venda dele) não vai para a linha."
)
TIPO_CONTA_NOME = "Tipo de conta"
CHAVE_TIPO_CONTA = "tipo_conta"


def _recusa(st: int, code: str, mensagem: str, **extra: object) -> HTTPException:
    return HTTPException(st, detail={"code": code, "mensagem": mensagem, **extra})


def _qtd(n: int, um: str, varios: str) -> str:
    return f"1 {um}" if n == 1 else f"{n:,} {varios}".replace(",", ".")


def _lista(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


# ---------------------------------------------------------------- leitura


async def listar(session: AsyncSession) -> list[tuple[CentroCusto, Segment | None]]:
    """[(centro, raiz)]: os fixos em Celular, Eletro, Mala (M-23) e os novos depois, por nome."""
    linhas = (
        await session.execute(
            select(CentroCusto, Segment).outerjoin(Segment, Segment.id == CentroCusto.segment_id)
        )
    ).all()
    pares = [(c, r) for c, r in linhas]
    pares.sort(
        key=lambda p: (posicao_categoria(p[1].slug if p[1] is not None else None), ordem(p[0].nome))
    )
    return pares


async def obter(session: AsyncSession, centro_id: UUID) -> CentroCusto:
    centro = await session.get(CentroCusto, centro_id)
    if centro is None:
        raise _recusa(
            status.HTTP_404_NOT_FOUND,
            "centro_nao_encontrado",
            "Centro de custo não encontrado.",
        )
    return centro


async def nomes_por_raiz(session: AsyncSession) -> dict[UUID, str]:
    """{id da raiz: nome do centro} — a coluna "Centro de custo" das Categorias de venda."""
    linhas = (
        await session.execute(
            select(CentroCusto.segment_id, CentroCusto.nome).where(
                CentroCusto.segment_id.is_not(None)
            )
        )
    ).all()
    return dict(linhas)


# ---------------------------------------------------------------- nome


def conferir_nome(bruto: str) -> str:
    nome = normalizar(bruto)
    if not nome:
        raise _recusa(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "nome_vazio",
            "Informe o nome do centro de custo.",
        )
    if len(nome) > NOME_MAX:
        raise _recusa(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "nome_longo",
            f"O nome do centro de custo vai até {NOME_MAX} letras.",
        )
    return nome


async def sem_repetir(session: AsyncSession, nome: str, menos: UUID | None = None) -> None:
    q = select(CentroCusto.nome).where(func.lower(CentroCusto.nome) == nome.lower())
    if menos is not None:
        q = q.where(CentroCusto.id != menos)
    existente = (await session.execute(q)).scalar_one_or_none()
    if existente is not None:
        raise _recusa(
            status.HTTP_409_CONFLICT,
            "nome_repetido",
            f"Já existe o centro de custo “{existente}”.",
        )
    # Uma raiz de Segmentos que NÃO é centro de custo (o "Catálogo"): o nome fica com ela, senão
    # a lista de Categorias de venda teria dois "Catálogo" (um com categorias e um sem).
    ligadas = select(CentroCusto.segment_id).where(CentroCusto.segment_id.is_not(None))
    raizes = (
        await session.execute(
            select(Segment.name).where(Segment.parent_id.is_(None), Segment.id.not_in(ligadas))
        )
    ).scalars()
    for r in raizes:
        if igual(r, nome):
            raise _recusa(
                status.HTTP_409_CONFLICT,
                "nome_de_segmento",
                f"“{r}” é o nome de um segmento antigo, que não é centro de custo. "
                "Escolha outro nome.",
            )


def recusa_fixo_nome() -> HTTPException:
    return _recusa(status.HTTP_400_BAD_REQUEST, "centro_fixo_nome", MSG_FIXO_NOME)


async def centro_da_raiz(session: AsyncSession, raiz_id: UUID) -> CentroCusto | None:
    return (
        await session.execute(select(CentroCusto).where(CentroCusto.segment_id == raiz_id))
    ).scalar_one_or_none()


# ---------------------------------------------------------------- uso


@dataclass
class UsoCentro:
    categorias: int  # Categorias de venda (filhos da raiz, inativas também)
    contas: int  # contas da Tabela de Preços na raiz ou num filho
    lojas: int  # lojas com o departamento (services/store_departments)
    produtos_tabela: int  # linhas da Tabela de Preços num segmento do centro
    produtos_cadastro: int  # produtos (cadastro) num segmento do centro
    # M-73: produtos do Produtos 2 com este centro ESCOLHIDO (produto_regras.centro_custo_id). Os
    # em branco usam o departamento, calculado, e não entram aqui.
    produtos_centro: int = 0
    # M-203: categorias de produto (Cadastros › Produtos categoria) ligadas ao centro
    # (produto_cadastros.centro_custo_id).
    categorias_produto: int = 0
    # M-208: composições e modelos (Cadastros › Produtos composição / Produtos modelo) do centro
    # (a mesma coluna; contados à parte para o aviso dizer o que é cada um).
    composicoes_produto: int = 0
    modelos_produto: int = 0
    # M-727: contas de Financeiro › Contas (Pagar e Receber) com este centro.
    contas_financeiro: int = 0
    # M-728: tarefas da Contas › Gerente que marcam o centro (`pricing_tarefas.centro_custo_ids`).
    tarefas_contas: int = 0
    # M-1105: Regras de lançamento (Cadastros › Financeiro) com este centro.
    juncoes_financeiro: int = 0

    @property
    def produtos(self) -> int:
        return self.produtos_tabela + self.produtos_cadastro + self.produtos_centro

    @property
    def total(self) -> int:
        return (
            self.categorias
            + self.categorias_produto
            + self.composicoes_produto
            + self.modelos_produto
            + self.contas
            + self.lojas
            + self.produtos
            + self.contas_financeiro
            + self.tarefas_contas
            + self.juncoes_financeiro
        )

    def texto(self) -> str:
        partes = []
        if self.categorias:
            partes.append(_qtd(self.categorias, "categoria de venda", "categorias de venda"))
        if self.categorias_produto:
            partes.append(
                _qtd(self.categorias_produto, "categoria de produto", "categorias de produto")
            )
        if self.composicoes_produto:
            partes.append(
                _qtd(self.composicoes_produto, "composição de produto", "composições de produto")
            )
        if self.modelos_produto:
            partes.append(_qtd(self.modelos_produto, "modelo de produto", "modelos de produto"))
        if self.contas:
            partes.append(_qtd(self.contas, "conta", "contas"))
        if self.lojas:
            partes.append(_qtd(self.lojas, "loja", "lojas"))
        if self.contas_financeiro:
            partes.append(
                _qtd(
                    self.contas_financeiro,
                    "conta do Financeiro › Contas",
                    "contas do Financeiro › Contas",
                )
            )
        if self.tarefas_contas:
            partes.append(
                _qtd(
                    self.tarefas_contas,
                    "tarefa da Contas › Gerente",
                    "tarefas da Contas › Gerente",
                )
            )
        if self.juncoes_financeiro:
            partes.append(
                _qtd(
                    self.juncoes_financeiro,
                    "regra de lançamento do Financeiro",
                    "regras de lançamento do Financeiro",
                )
            )
        if self.produtos_tabela:
            partes.append(
                _qtd(
                    self.produtos_tabela,
                    "produto da tela Vendas",
                    "produtos da tela Vendas",
                )
            )
        if self.produtos_cadastro:
            partes.append(
                _qtd(self.produtos_cadastro, "produto do cadastro", "produtos do cadastro")
            )
        if self.produtos_centro:
            partes.append(
                _qtd(
                    self.produtos_centro,
                    "produto com este centro na tela Estoque",
                    "produtos com este centro na tela Estoque",
                )
            )
        return _lista(partes) if partes else "nada"


async def _arvore(session: AsyncSession, raiz_id: UUID) -> tuple[set[UUID], set[UUID]]:
    """(filhos diretos da raiz, a raiz e todos os descendentes). Tabela pequena: lida inteira."""
    linhas = (await session.execute(select(Segment.id, Segment.parent_id))).all()
    filhos: dict[UUID, list[UUID]] = {}
    for sid, pai in linhas:
        if pai is not None:
            filhos.setdefault(pai, []).append(sid)
    todos: set[UUID] = set()
    fila = [raiz_id]
    while fila:
        sid = fila.pop()
        if sid in todos:
            continue
        todos.add(sid)
        fila.extend(filhos.get(sid, ()))
    return set(filhos.get(raiz_id, ())), todos


async def _juncoes_do_centro(session: AsyncSession, centro_id: UUID) -> int:
    from app.services.financeiro_juncoes import tabela_existe

    if not await tabela_existe(session):
        return 0
    q = select(func.count()).select_from(FinanceiroJuncao)
    return int(
        (await session.execute(q.where(FinanceiroJuncao.centro_custo_id == centro_id))).scalar_one()
        or 0
    )


async def uso_do_centro(session: AsyncSession, centro: CentroCusto, quem: User) -> UsoCentro:
    """Quem USA o centro de custo — o ÚNICO lugar que conta. Desde a M-73 conta também os produtos
    do Produtos 2 que ESCOLHERAM o centro (`produto_regras.centro_custo_id`), o que vale até para
    um centro sem raiz ("Brinquedos"). M-203: conta também as categorias de produto (Cadastros ›
    Produtos categoria) ligadas ao centro (`produto_cadastros.centro_custo_id`), com ou sem raiz.
    M-208: e as composições e os modelos de produto do centro (a mesma coluna).
    O resto depende da raiz: centro sem raiz não tem categoria de venda, conta, loja nem linha da
    Tabela de Preços.

    `quem` só passa ao services/store_departments (o mesmo das telas Lojas e Faturamento); o
    router manda o administrador, que vê todas as lojas."""

    async def conta(q) -> int:
        return int((await session.execute(q)).scalar_one() or 0)

    produtos_centro = await conta(
        select(func.count())
        .select_from(ProdutoRegra)
        .where(ProdutoRegra.centro_custo_id == centro.id)
    )
    # M-203: os cadastros de Cadastros › Produtos ligados ao centro (vale também para centro sem
    # raiz), por tipo. M-208: as composições e os modelos à parte; o resto (a Categoria) é
    # "categoria de produto", como antes.
    por_chave = {
        chave: int(n)
        for chave, n in (
            await session.execute(
                select(ProdutoCadastroTipo.chave, func.count())
                .select_from(ProdutoCadastro)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.centro_custo_id == centro.id)
                .group_by(ProdutoCadastroTipo.chave)
            )
        ).all()
    }
    composicoes_produto = por_chave.pop(CHAVE_COMPOSICAO, 0)
    modelos_produto = por_chave.pop(CHAVE_MODELO, 0)
    categorias_produto = sum(por_chave.values())
    cadastros = {
        "categorias_produto": categorias_produto,
        "composicoes_produto": composicoes_produto,
        "modelos_produto": modelos_produto,
        # M-727: as contas do Financeiro com o centro (vale também para centro sem raiz).
        "contas_financeiro": await contas_do_centro(session, centro.id),
        # M-728: as tarefas da Contas › Gerente com o centro (também para centro sem raiz).
        "tarefas_contas": await conta(
            select(func.count())
            .select_from(PricingTarefa)
            .where(
                PricingTarefa.area == AREA_CONTAS,
                PricingTarefa.centro_custo_ids.any(centro.id),
            )
        ),
        # M-1105: as Regras de lançamento com o centro (sem a tabela no banco, nenhuma).
        "juncoes_financeiro": await _juncoes_do_centro(session, centro.id),
    }
    if centro.segment_id is None:
        return UsoCentro(0, 0, 0, 0, 0, produtos_centro, **cadastros)
    raiz = await session.get(Segment, centro.segment_id)
    if raiz is None:
        return UsoCentro(0, 0, 0, 0, 0, produtos_centro, **cadastros)
    diretos, arvore = await _arvore(session, raiz.id)

    lojas = list((await session.execute(select(StoreInfo))).scalars())
    departamentos = await resolve_store_departments(session, quem, lojas)
    return UsoCentro(
        categorias=len(diretos),
        contas=await conta(
            select(func.count(PricingAccount.id)).where(PricingAccount.segment_id.in_(arvore))
        ),
        lojas=sum(1 for d in departamentos.values() if raiz.slug in d.departments),
        produtos_tabela=await conta(
            select(func.count(PricingProduct.id)).where(PricingProduct.segment_id.in_(arvore))
        ),
        produtos_cadastro=await conta(
            select(func.count(Product.id)).where(Product.segment_id.in_(arvore))
        ),
        produtos_centro=produtos_centro,
        **cadastros,
    )


async def bloqueio_exclusao(
    session: AsyncSession, centro: CentroCusto, quem: User
) -> tuple[UsoCentro, str | None, str | None]:
    """(uso, code, mensagem) — code None = pode excluir."""
    uso = await uso_do_centro(session, centro, quem)
    if centro.fixo:
        return (
            uso,
            "centro_fixo",
            f"“{centro.nome}” não pode ser excluído: Celular, Eletro e Mala são fixos do "
            f"sistema. Hoje usam: {uso.texto()}.",
        )
    if uso.total:
        return (
            uso,
            "centro_em_uso",
            f"“{centro.nome}” está em uso: {uso.texto()}. Só dá para excluir um centro de "
            "custo que ninguém usa.",
        )
    return uso, None, None


# ---------------------------------------------------------------- M-153: caixinha da Tabela


def marcado(centro: CentroCusto) -> bool:
    """A caixinha "Tabela de Preços": sempre marcada em Celular, Eletro e Mala (a 0528 grava
    verdadeiro neles e o servidor recusa desmarcar); nos outros, o que está gravado."""
    return bool(centro.fixo or centro.tabela_precos)


async def travar(session: AsyncSession, centro_id: UUID) -> CentroCusto:
    """O centro travado até o fim da transação: duas pessoas marcando ou desmarcando o mesmo centro
    ao mesmo tempo esperam uma pela outra (nunca nascem duas raízes)."""
    centro = (
        await session.execute(
            select(CentroCusto)
            .where(CentroCusto.id == centro_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if centro is None:
        raise _recusa(
            status.HTTP_404_NOT_FOUND,
            "centro_nao_encontrado",
            "Centro de custo não encontrado.",
        )
    return centro


async def _slug_de_raiz(session: AsyncSession, nome: str) -> str:
    """O slug da raiz nova: o do nome; se outra raiz já usa (o banco não impede duas raízes com o
    mesmo slug), ganha "-2", "-3"… — o slug é a chave do botão na Tabela de Preços."""
    base = _slugify(nome)[:120]
    if not base:
        raise _recusa(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "nome_sem_letras",
            "O nome do centro de custo precisa ter letras ou números para virar botão na "
            "tela Vendas.",
        )
    usados = set(
        (await session.execute(select(Segment.slug).where(Segment.parent_id.is_(None)))).scalars()
    )
    slug, n = base, 2
    while slug in usados:
        slug, n = f"{base}-{n}", n + 1
    return slug


async def marcar_tabela_precos(session: AsyncSession, centro: CentroCusto, quem: User) -> None:
    """Marca a caixinha: cria a raiz ATIVA em Segmentos com o nome do centro e grava `segment_id`
    (quem chama faz o commit: uma operação só). Já marcado: nada muda."""
    if centro.segment_id is not None:
        centro.tabela_precos = True
        return
    raizes = list(
        (await session.execute(select(Segment).where(Segment.parent_id.is_(None)))).scalars()
    )
    for r in raizes:
        if igual(r.name, centro.nome):
            raise _recusa(
                status.HTTP_409_CONFLICT,
                "nome_de_raiz",
                f"Já existe uma raiz chamada “{r.name}”. Troque o nome do centro de custo antes de "
                "marcar a caixinha Vendas.",
            )
    raiz = Segment(
        user_id=quem.id,
        parent_id=None,
        name=centro.nome,
        slug=await _slug_de_raiz(session, centro.nome),
        sort_order=max((r.sort_order for r in raizes), default=-1) + 1,
        active=True,
    )
    session.add(raiz)
    await session.flush()
    centro.segment_id = raiz.id
    centro.tabela_precos = True


@dataclass
class UsoNaTabela:
    categorias: int  # categorias de venda (filhos da raiz), desativadas também
    contas: int  # contas da aba Contas na raiz ou num filho
    linhas: int  # linhas da Tabela de Preços num segmento do centro
    produtos: int  # produtos da tela Produtos num segmento do centro (a trava não deixa haver)

    def texto(self) -> str:
        partes = []
        if self.categorias:
            partes.append(_qtd(self.categorias, "categoria de venda", "categorias de venda"))
        if self.contas:
            partes.append(_qtd(self.contas, "conta na aba Contas", "contas na aba Contas"))
        if self.linhas:
            partes.append(_qtd(self.linhas, "linha na tela Vendas", "linhas na tela Vendas"))
        if self.produtos:
            partes.append(
                _qtd(self.produtos, "produto da tela Produtos", "produtos da tela Produtos")
            )
        return _lista(partes) if partes else ""


async def uso_na_tabela(session: AsyncSession, raiz_id: UUID) -> UsoNaTabela:
    diretos, arvore = await _arvore(session, raiz_id)

    async def conta(q) -> int:
        return int((await session.execute(q)).scalar_one() or 0)

    return UsoNaTabela(
        categorias=len(diretos),
        contas=await conta(
            select(func.count(PricingAccount.id)).where(PricingAccount.segment_id.in_(arvore))
        ),
        linhas=await conta(
            select(func.count(PricingProduct.id)).where(PricingProduct.segment_id.in_(arvore))
        ),
        produtos=await conta(select(func.count(Product.id)).where(Product.segment_id.in_(arvore))),
    )


async def usado_na_conferencia(session: AsyncSession, raiz_id: UUID) -> bool:
    """M-433: a Conferência guarda o id da raiz em texto, sem FK (o grupo da conta e o histórico por
    dia). Apagada a raiz, os dois ficariam com um id que não existe, e marcar de novo criaria
    outro."""
    raiz = str(raiz_id)
    q = select(
        or_(
            exists().where(ConferenciaShopeeConta.grupo == raiz),
            exists().where(ConferenciaDia.centro == raiz),
        )
    )
    return bool((await session.execute(q)).scalar_one())


async def tirar_da_tabela(session: AsyncSession, centro: CentroCusto) -> None:
    """Fim da raiz de um centro novo (desmarcar e a lixeira): confere que não há categoria de venda
    (nem desativada), conta nem linha, nem uso na Conferência; limpa `segment_id` e apaga a raiz
    vazia. Quem chama faz o commit (uma operação só)."""
    if centro.segment_id is None:
        centro.tabela_precos = False
        return
    uso = await uso_na_tabela(session, centro.segment_id)
    if uso.texto():
        raise _recusa(
            status.HTTP_409_CONFLICT,
            "centro_em_uso_na_tabela",
            f"“{centro.nome}” não pode sair da tela Vendas: tem {uso.texto()}. Só sai sem "
            "categoria de venda (nem desativada), sem conta na aba Contas e sem linha na tela "
            "Vendas.",
            categorias=uso.categorias,
            contas=uso.contas,
            linhas=uso.linhas,
            produtos=uso.produtos,
        )
    if await usado_na_conferencia(session, centro.segment_id):
        raise _recusa(
            status.HTTP_409_CONFLICT,
            "centro_em_uso_na_conferencia",
            f"“{centro.nome}” não pode sair da tela Vendas: a Conferência tem conta ou "
            "números já gravados neste centro de custo.",
        )
    raiz = await session.get(Segment, centro.segment_id)
    centro.segment_id = None
    centro.tabela_precos = False
    await session.flush()
    if raiz is not None:
        await session.delete(raiz)
        await session.flush()


async def desmarcar_tabela_precos(session: AsyncSession, centro: CentroCusto) -> None:
    if centro.fixo:
        raise _recusa(status.HTTP_409_CONFLICT, "centro_fixo_tabela", MSG_FIXO_TABELA)
    await tirar_da_tabela(session, centro)


def compras_marcado(centro: CentroCusto) -> bool:
    """M-674: a caixinha "Compras" — sempre marcada em Celular, Eletro e Mala (a 0597 grava
    verdadeiro neles e o servidor recusa desmarcar); nos outros, o que está gravado."""
    return bool(centro.fixo or centro.compras)


def gravar_compras(centro: CentroCusto, marcar: bool) -> None:
    """M-674: marca ou desmarca a caixinha "Compras" (quem chama faz o commit). Só a marca: não
    cria raiz nem mexe em outra tabela. Os fixos não desmarcam (409 `centro_fixo_compras`)."""
    if centro.fixo:
        if not marcar:
            raise _recusa(status.HTTP_409_CONFLICT, "centro_fixo_compras", MSG_FIXO_COMPRAS)
        centro.compras = True
        return
    centro.compras = marcar


async def segmentos_fora_do_produto(session: AsyncSession) -> set[UUID]:
    """A raiz de cada centro de custo NÃO fixo (os marcados na Tabela de Preços) e todos os
    descendentes dela: o que a etapa 1 deixa fora do produto (tela Produtos) e da linha da Tabela
    de Preços. Celular, Eletro e Mala não entram."""
    raizes = list(
        (
            await session.execute(
                select(CentroCusto.segment_id).where(
                    CentroCusto.fixo.is_(False), CentroCusto.segment_id.is_not(None)
                )
            )
        ).scalars()
    )
    if not raizes:
        return set()
    linhas = (await session.execute(select(Segment.id, Segment.parent_id))).all()
    filhos: dict[UUID, list[UUID]] = {}
    for sid, pai in linhas:
        if pai is not None:
            filhos.setdefault(pai, []).append(sid)
    fora: set[UUID] = set()
    fila = list(raizes)
    while fila:
        sid = fila.pop()
        if sid in fora:
            continue
        fora.add(sid)
        fila.extend(filhos.get(sid, ()))
    return fora


async def recusar_fora_do_produto(
    session: AsyncSession, segment_ids: object, *, linha: bool
) -> None:
    """Recusa (409) gravar a raiz de um centro novo ou um filho dela no produto da tela Produtos
    (`linha=False`) ou na linha da Tabela de Preços (`linha=True`). `segment_ids`: um id, None ou
    uma lista deles."""
    if segment_ids is None:
        return
    lista = segment_ids if isinstance(segment_ids, list | tuple | set) else [segment_ids]
    ids = {s for s in lista if s is not None}
    if not ids:
        return
    if ids & await segmentos_fora_do_produto(session):
        raise _recusa(
            status.HTTP_409_CONFLICT,
            "segmento_centro_novo_linha" if linha else "segmento_centro_novo_produto",
            MSG_FORA_DA_LINHA if linha else MSG_FORA_DO_PRODUTO,
        )
