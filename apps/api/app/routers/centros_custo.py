"""Cadastros › Centro de custo (M-76, Harry 25/11/2026; migration 0514).

Aba nova logo depois de Cadastros › Produtos, com a mesma tela (Nome | Ações). Celular, Eletro e
Mala são as raízes de Cadastros › Segmentos (não uma lista paralela); a raiz "Catálogo" não é
centro de custo. Quem pode:
- ver (GET): quem vê Cadastros › Produtos (permissão `cadastro_produtos`, view) — é a fonte do
  menu "Centro de custo" das Categorias de venda e, depois da M-73, do Produtos 2. M-973
  (16/12/2026): também quem vê Financeiro › Contas › Pagar ou Receber (`financeiro_pagar` ou
  `financeiro_receber`, view), para a janela de Incluir/editar conta;
- incluir, renomear e excluir: só administrador (`require_admin`), como em Cadastros › Produtos.

Regras (services/centros_custo.py):
- nome até 60 letras, sem repetir sem olhar maiúsculas (409 `nome_repetido`);
- Celular, Eletro e Mala não mudam de nome (400 `centro_fixo_nome`) e não saem (409
  `centro_fixo`, com quantos usam). Centro novo com raiz troca o nome da raiz junto (o slug não);
- excluir: só sem uso — categorias de venda, contas, lojas e produtos (`uso_do_centro`; desde a
  M-73, também os produtos do Produtos 2 que escolheram o centro); com uso, 409 `centro_em_uso`
  dizendo quantos de cada um;
- centro novo nasce SEM raiz: não vira botão em tela nenhuma e ainda não recebe Categoria de
  venda (services/categorias_venda.centro_para_nova_categoria explica o porquê).

M-136 (28/11/2026): cada centro vem também com `tabela_contas`, só para ver (coluna "Tabela de
contas" da tela): "Contas " + nome quando tem raiz (o mesmo texto da coluna "Tabela" de
Cadastros › Produtos); sem raiz, vazio (None). Nada muda no banco; os outros campos ficam iguais.

M-153 (Harry 28/11/2026), etapa 1: cada centro vem também com `tabela_precos` (a caixinha da tela;
verdadeira e travada em Celular, Eletro e Mala). PATCH /{id}/tabela-precos (só administrador):
marcar cria, numa transação só, a raiz ativa em Segmentos com o nome do centro e grava
`segment_id` (vira botão na Tabela de Preços e aceita categoria de venda); desmarcar só sem
categoria de venda, conta ou linha, e apaga a raiz vazia. A lixeira de um centro novo marcado faz a
mesma conferência (dentro da de sempre) e o mesmo fim da raiz. Regras em services/centros_custo.

M-674 (Harry 09/12/2026): cada centro vem também com `compras` (a caixinha "Compras" da tela:
quais centros têm aba na Compras; verdadeira e travada em Celular, Eletro e Mala). PATCH
/{id}/compras {compras} (só administrador), como o tabela-precos: recusa desmarcar um fixo (409
`centro_fixo_compras`) e devolve o centro inteiro. Só grava a marca (migration 0597): a Compras
ainda não lê a chave (2º pedido).

M-552 (06/12/2026, pedido do dono): excluir vários de uma vez (a peça comum da M-550,
services/excluir_varios). POST /excluir-varios, só administrador (como o DELETE): os ids marcados,
até 1.000; cada um pelas MESMAS travas do DELETE de um só (`svc.bloqueio_exclusao`, depois
`_apagar`), nesta ordem: Celular, Eletro e Mala (o campo `fixo`) nunca saem, mesmo sem uso
("fixo, não pode sair"); os outros só sem uso ("em uso em 1 categoria de venda e 2 lojas", o mesmo
uso que o DELETE conta) e, no centro novo marcado em Vendas, sem conta nem número gravado na
Conferência ("em uso na Conferência"). Não é tudo ou nada: cada um sai inteiro (a linha e, se
marcado em Vendas, a raiz vazia junto) ou não sai, e os recusados voltam com o motivo. Com
`so_conferir`, só lê: o detalhe de cada um para a janela ("fixo, não pode sair", "em uso em …" ou
"sem uso"), nada sai. O DELETE de um só segue com as frases de hoje. O Histórico fica como o do
DELETE: o gatilho registra cada centro (e raiz) que sai pela pessoa (nada a mais).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin, require_permission_any
from app.models import CentroCusto, Segment, User
from app.routers.produto_cadastros import tabela_contas
from app.schemas.centros_custo import (
    CentroCustoIn,
    CentroCustoOut,
    ComprasIn,
    TabelaPrecosIn,
    UsoCentroOut,
)
from app.services import centros_custo as svc
from app.services import contas_acesso
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

router = APIRouter(prefix="/api/centros-custo", tags=["centros_custo"])

_view = require_permission_any(("cadastro_produtos", *contas_acesso.CHAVES), "view")


def _out(c: CentroCusto) -> CentroCustoOut:
    # M-136: a coluna "Tabela de contas" (só para ver). tabela_contas só junta "Contas " ao nome,
    # então a raiz é conferida aqui: centro sem raiz não tem tabela de contas.
    return CentroCustoOut(
        id=c.id,
        nome=c.nome,
        fixo=c.fixo,
        segment_id=c.segment_id,
        tabela_contas=tabela_contas(c.nome) if c.segment_id is not None else None,
        tabela_precos=svc.marcado(c),
        compras=svc.compras_marcado(c),
    )


def _repetido(e: IntegrityError) -> HTTPException:
    """A corrida que passa pela pré-checagem: o índice único em lower(nome) responde."""
    if is_unique_violation(e):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "nome_repetido",
                "mensagem": "Já existe um centro de custo com esse nome.",
            },
        )
    raise e


@router.get("", response_model=list[CentroCustoOut])
async def listar(
    _user: Annotated[User, Depends(_view)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[CentroCustoOut]:
    """Celular, Eletro, Mala e depois os novos, em ordem alfabética."""
    return [_out(c) for c, _raiz in await svc.listar(session)]


@router.get("/{centro_id}/uso", response_model=UsoCentroOut)
async def uso(
    centro_id: UUID,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UsoCentroOut:
    """Para a lixeira avisar antes: quantos usam e se a exclusão é barrada."""
    centro = await svc.obter(session, centro_id)
    u, code, mensagem = await svc.bloqueio_exclusao(session, centro, admin)
    return UsoCentroOut(
        categorias=u.categorias,
        contas=u.contas,
        lojas=u.lojas,
        produtos=u.produtos,
        produtos_tabela=u.produtos_tabela,
        produtos_cadastro=u.produtos_cadastro,
        produtos_centro=u.produtos_centro,
        bloqueia=code is not None,
        mensagem=mensagem,
    )


@router.post("", response_model=CentroCustoOut, status_code=status.HTTP_201_CREATED)
async def criar(
    body: CentroCustoIn,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CentroCustoOut:
    """Centro novo: só o nome. Nasce sem raiz em Segmentos (não vira botão em lugar nenhum)."""
    nome = svc.conferir_nome(body.nome)
    await svc.sem_repetir(session, nome)
    centro = CentroCusto(nome=nome, fixo=False, segment_id=None, criado_por=admin.id)
    session.add(centro)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    await session.refresh(centro)
    return _out(centro)


@router.patch("/{centro_id}", response_model=CentroCustoOut)
async def renomear(
    centro_id: UUID,
    body: CentroCustoIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CentroCustoOut:
    centro = await svc.obter(session, centro_id)
    nome = svc.conferir_nome(body.nome)
    if nome == centro.nome:
        return _out(centro)
    if centro.fixo:
        raise svc.recusa_fixo_nome()
    await svc.sem_repetir(session, nome, menos=centro.id)
    centro.nome = nome
    if centro.segment_id is not None:
        # A raiz (se um dia houver) acompanha o nome; o slug não muda.
        raiz = await session.get(Segment, centro.segment_id)
        if raiz is not None:
            raiz.name = nome
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    return _out(centro)


@router.patch("/{centro_id}/tabela-precos", response_model=CentroCustoOut)
async def tabela_precos(
    centro_id: UUID,
    body: TabelaPrecosIn,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CentroCustoOut:
    """M-153: a caixinha "Tabela de Preços". Grava ao clicar, numa operação só (se falhar, nada
    fica): marcar cria a raiz e grava `segment_id`; desmarcar limpa e apaga a raiz vazia."""
    centro = await svc.travar(session, centro_id)
    if body.tabela_precos:
        await svc.marcar_tabela_precos(session, centro, admin)
    else:
        await svc.desmarcar_tabela_precos(session, centro)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": "tabela_precos_conflito",
                    "mensagem": "Outra pessoa mexeu neste centro de custo agora. Atualize e tente "
                    "de novo.",
                },
            ) from e
        raise
    await session.refresh(centro)
    return _out(centro)


@router.patch("/{centro_id}/compras", response_model=CentroCustoOut)
async def compras(
    centro_id: UUID,
    body: ComprasIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CentroCustoOut:
    """M-674: a caixinha "Compras". Grava ao clicar; os fixos ficam sempre marcados."""
    centro = await svc.travar(session, centro_id)
    svc.gravar_compras(centro, body.compras)
    await session.commit()
    await session.refresh(centro)
    return _out(centro)


@router.delete("/{centro_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    centro_id: UUID,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    # Travado (FOR UPDATE) antes de contar os usos: quem lança uma conta com este centro ao mesmo
    # tempo (Financeiro › Contas trava o centro com FOR KEY SHARE) termina antes, e o uso dela
    # entra na conta → 409 "em uso", nunca o erro 500 da chave.
    centro = await svc.travar(session, centro_id)
    u, code, mensagem = await svc.bloqueio_exclusao(session, centro, admin)
    if code is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": code,
                "mensagem": mensagem,
                "categorias": u.categorias,
                "contas": u.contas,
                "lojas": u.lojas,
                "produtos": u.produtos,
            },
        )
    # M-552: o fim da exclusão de hoje, o mesmo de cada item do excluir vários.
    await _apagar(session, centro)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _apagar(session: AsyncSession, centro: CentroCusto) -> None:
    """O fim da exclusão de UM centro, depois das travas (o DELETE e cada item do POST
    /excluir-varios, M-552). Só descarrega: quem chama faz o commit (uma operação só)."""
    if not centro.fixo and centro.segment_id is not None:
        # M-153: centro novo marcado — o mesmo fim do desmarcar (confere categoria de venda, conta
        # e linha, já dentro da conferência de uso, e a Conferência) e a raiz vazia sai junto.
        await svc.tirar_da_tabela(session, centro)
    # Só a linha do centro sai (e, no centro novo marcado, a raiz vazia dele).
    await session.delete(centro)
    await session.flush()


# ---------------------------------------------------------------- excluir vários (M-552)

# O detalhe da janela e o motivo da recusa (a mesma frase nos dois).
DETALHE_FIXO = "fixo, não pode sair"
DETALHE_SEM_USO = "sem uso"
DETALHE_CONFERENCIA = "em uso na Conferência"
MOTIVO_USO_AGORA = "em uso: passou a ser usado agora. Atualize e tente de novo."


async def _trava_lote(
    session: AsyncSession, centro: CentroCusto, quem: User
) -> tuple[str, str] | None:
    """As travas do DELETE de um só, na mesma ordem, com a frase curta da janela: (code, frase);
    None = pode sair. Só lê. A Conferência (que o DELETE confere ao tirar a raiz do centro novo
    marcado em Vendas) entra aqui também, para a janela não dizer "sem uso" de quem é recusado."""
    uso, code, _mensagem = await svc.bloqueio_exclusao(session, centro, quem)
    if code == "centro_fixo":
        return code, DETALHE_FIXO
    if code is not None:
        return code, f"em uso em {uso.texto()}"
    if (
        not centro.fixo
        and centro.segment_id is not None
        and await svc.usado_na_conferencia(session, centro.segment_id)
    ):
        return "centro_em_uso_na_conferencia", DETALHE_CONFERENCIA
    return None


async def _nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada id que existe (a recusa que a tela não listou mostra o nome, não o id)."""
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(id_)] = id_
        except ValueError:
            continue
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(CentroCusto.id, CentroCusto.nome).where(CentroCusto.id.in_(validos))
        )
    ).all()
    return {validos[i]: nome for i, nome in linhas}


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """M-552: excluir os centros marcados (até 1.000), cada um pelas travas do DELETE de um só; com
    `so_conferir`, só o detalhe de cada um para a janela (nada sai)."""

    async def conferir_um(id_: str) -> str:
        centro = await svc.obter(session, id_uuid(id_))
        trava = await _trava_lote(session, centro, admin)
        return DETALHE_SEM_USO if trava is None else trava[1]

    async def fazer_um(id_: str) -> None:
        # Travado (FOR UPDATE) antes de contar os usos, como o DELETE de um só: quem grava ao mesmo
        # tempo uma conta (M-727) ou uma tarefa da Contas › Gerente (M-728, `centro_custo_ids`, sem
        # FK) com este centro termina antes, e o uso dela entra na conta → 409 "em uso".
        centro = await svc.travar(session, id_uuid(id_))
        if (trava := await _trava_lote(session, centro, admin)) is not None:
            code, frase = trava
            raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": code, "mensagem": frase})
        try:
            await _apagar(session, centro)
        except IntegrityError as e:
            # Alguém ligou o centro a um cadastro ou produto entre a conferência e a exclusão (os
            # FK RESTRICT seguram): nada sai (a peça desfaz este item) e os outros seguem.
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={"code": "centro_em_uso", "mensagem": MOTIVO_USO_AGORA},
            ) from e

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )
