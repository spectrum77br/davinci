"""Cadastros › Origem fiscal (M-532, 06/12/2026): as 9 origens da mercadoria da SEFAZ.

Tabela `origens_fiscais` (models/origem_fiscal.py, migration 0581): Código (0 a 8, fixo e único) e
Descrição. A tela (a sub-aba de Cadastros e a aba Fiscal da ficha) é a M-533; aqui ficam as rotas.

- GET    /api/origens-fiscais: as origens na ordem do Código (0 a 8), cada uma com o texto
  ("0 - Nacional, exceto…"), quantos produtos a gravaram e se a lixeira vale. Lê quem acessa o
  Produtos 2: quem vê a ficha do produto (`tabela_precos_produtos`, a permissão das rotas
  /api/produto-regras) ou a aba Produtos do Estoque (`estoque_produtos`); o administrador sempre.
- POST   /api/origens-fiscais: só administrador. {codigo, descricao}; Código de 0 a 8 que ainda não
  existe (400 `codigo_invalido`, 409 `origem_repetida`), Descrição com texto (até 200 letras, sem
  quebra de linha).
- PATCH  /api/origens-fiscais/{codigo}: só administrador. Só a Descrição muda; mandar outro Código é
  400 `codigo_fixo`.
- DELETE /api/origens-fiscais/{codigo}: só administrador. A 0 nunca sai (é a do produto novo, 409
  `origem_padrao`); origem que algum produto gravou também não (409 `origem_em_uso`, com a
  quantidade em `produtos` e na frase). O FK RESTRICT segura a corrida.
- POST   /api/origens-fiscais/excluir-varios (M-553, 06/12/2026, pedido do dono): só administrador.
  Excluir as marcadas na tela de uma vez (a peça comum da M-550, services/excluir_varios): os
  Códigos marcados (até 1.000), cada um pelas MESMAS travas do DELETE de um só (`_trava`), nesta
  ordem: a 0 nunca sai, mesmo em uso ("Origem 0 não pode ser excluída"); depois, a origem que algum
  produto gravou ("Em uso por N produtos", contado como no DELETE). Não é tudo ou nada: cada uma
  sai inteira ou não sai, e as recusadas voltam com a frase. Com `so_conferir`, só lê e devolve o
  uso de cada uma para a janela ("Sem uso", "Em uso por N produtos"; a 0 com "Origem 0 não pode ser
  excluída").

O Histórico registra pelo gatilho do banco (quem, o antes e o depois); no excluir vários, cada
origem que sai fica como a do DELETE (nada a mais).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin, require_permission_any
from app.models import OrigemFiscal, User, UserRole
from app.models.origem_fiscal import CODIGO_MAX, CODIGO_MIN, ORIGEM_PADRAO
from app.services import produto_origem_fiscal as pof
from app.services.excluir_varios import LoteIn, id_inteiro, responder_lote

router = APIRouter(prefix="/api/origens-fiscais", tags=["origens_fiscais"])

# "Quem acessa o Produtos 2" (o pedido): quem lê a ficha do produto ou a aba Produtos do Estoque.
_ver = require_permission_any(("tabela_precos_produtos", "estoque_produtos"), "view")


def _erro(code: str, message: str, status_code: int = 400, **extra: Any) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message, **extra})


def _recusa(e: pof.OrigemRecusadaError) -> HTTPException:
    return _erro(e.code, e.mensagem, e.status)


def _saida(codigo: int, descricao: str, produtos: int) -> dict:
    return {
        "codigo": str(codigo),
        "descricao": descricao,
        "texto": pof.texto(codigo, {codigo: descricao}),
        "produtos": produtos,
        "pode_excluir": codigo != ORIGEM_PADRAO and produtos == 0,
    }


async def _achar(session: AsyncSession, codigo: int) -> OrigemFiscal:
    o = (
        await session.get(OrigemFiscal, codigo, populate_existing=True)
        if CODIGO_MIN <= codigo <= CODIGO_MAX
        else None
    )
    if o is None:
        raise _erro(
            "origem_nao_encontrada",
            f"A origem fiscal {codigo} não está no cadastro: ela pode ter sido excluída.",
            404,
        )
    return o


async def _trava(session: AsyncSession, o: OrigemFiscal) -> tuple[str, int] | None:
    """M-553: as travas da exclusão (do DELETE de um só e de cada item do excluir vários), nesta
    ordem: a 0 nunca sai, mesmo em uso; depois, a origem que algum produto gravou. Devolve o código
    da recusa e quantos produtos usam a origem (0 na origem 0, que nem conta); None = pode sair."""
    if o.codigo == ORIGEM_PADRAO:
        return "origem_padrao", 0
    n = (await pof.uso(session)).get(o.codigo, 0)
    return ("origem_em_uso", n) if n else None


@router.get("")
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
) -> dict:
    usados = await pof.uso(session)
    origens = [_saida(c, d, usados.get(c, 0)) for c, d in (await pof.cadastro(session)).items()]
    return {
        "origens": origens,
        "total": len(origens),
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
) -> dict:
    if sobra := set(corpo) - {"codigo", "descricao"}:
        raise _erro("campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}.")
    if corpo.get("codigo") is None or corpo.get("codigo") == "":
        raise _erro("codigo_invalido", pof.MSG_CODIGO)
    try:
        codigo = pof.limpar_codigo(corpo["codigo"], code="codigo_invalido")
        descricao = pof.limpar_descricao(corpo.get("descricao"))
    except pof.OrigemRecusadaError as e:
        raise _recusa(e) from e
    repetida = _erro("origem_repetida", f"Já existe a origem fiscal {codigo}.", 409)
    if await session.get(OrigemFiscal, codigo) is not None:
        raise repetida
    o = OrigemFiscal(codigo=codigo, descricao=descricao)
    session.add(o)
    try:
        await session.commit()
    except IntegrityError as e:  # outra pessoa incluiu o mesmo Código no meio
        await session.rollback()
        if is_unique_violation(e):
            raise repetida from e
        raise
    return _saida(o.codigo, o.descricao, 0)


@router.patch("/{codigo}")
async def alterar(
    codigo: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
) -> dict:
    if sobra := set(corpo) - {"codigo", "descricao"}:
        raise _erro("campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}.")
    o = await _achar(session, codigo)
    if "codigo" in corpo:
        try:
            outro = pof.limpar_codigo(corpo["codigo"], code="codigo_fixo")
        except pof.OrigemRecusadaError:
            outro = None
        if outro != o.codigo:
            raise _erro("codigo_fixo", "O Código é fixo: só a Descrição muda.")
    if "descricao" in corpo:
        try:
            descricao = pof.limpar_descricao(corpo["descricao"])
        except pof.OrigemRecusadaError as e:
            raise _recusa(e) from e
        if descricao != o.descricao:
            o.descricao = descricao
            await session.commit()
    return _saida(o.codigo, o.descricao, (await pof.uso(session)).get(o.codigo, 0))


@router.delete("/{codigo}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    codigo: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> Response:
    o = await _achar(session, codigo)
    # M-553: as mesmas travas do excluir vários (`_trava`), com as frases de sempre.
    if (trava := await _trava(session, o)) is not None:
        code, n = trava
        if code == "origem_padrao":
            raise _erro(code, pof.MSG_PADRAO, 409)
        raise _erro(code, pof.msg_em_uso(o.codigo, n), 409, produtos=n)
    await session.delete(o)
    try:
        await session.commit()
    except IntegrityError as e:  # um produto gravou esta origem no meio (FK RESTRICT)
        await session.rollback()
        n = (await pof.uso(session)).get(codigo, 0) or 1
        raise _erro("origem_em_uso", pof.msg_em_uso(codigo, n), 409, produtos=n) from e
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- excluir vários (M-553)


def _frase_lote(code: str, n: int) -> str:
    """A frase do excluir vários (a recusa e o detalhe da janela), na ordem das travas."""
    return pof.MSG_LOTE_PADRAO if code == "origem_padrao" else pof.msg_lote_em_uso(n)


async def _nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada id na resposta ("8 - Nacional, …"), para a recusa que a tela não listou."""
    cadastro = await pof.cadastro(session)
    nomes: dict[str, str] = {}
    for id_ in ids:
        try:
            codigo = int(id_.strip())
        except ValueError:
            continue
        if codigo in cadastro:
            nomes[id_] = pof.texto(codigo, cadastro) or id_
    return nomes


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    """Excluir as origens marcadas (o Código de cada uma em `ids`), cada uma pelas travas do DELETE
    de um só; com `so_conferir`, só o uso de cada uma (nada sai)."""

    async def conferir_um(id_: str) -> str:
        trava = await _trava(session, await _achar(session, id_inteiro(id_)))
        return pof.MSG_LOTE_SEM_USO if trava is None else _frase_lote(*trava)

    async def fazer_um(id_: str) -> None:
        codigo = id_inteiro(id_)
        o = await _achar(session, codigo)
        if (trava := await _trava(session, o)) is not None:
            code, n = trava
            extra = {"produtos": n} if code == "origem_em_uso" else {}
            raise _erro(code, _frase_lote(code, n), 409, **extra)
        await session.delete(o)
        try:
            await session.flush()  # o commit é da peça, depois de cada origem que passou
        except IntegrityError as e:  # um produto gravou esta origem no meio (FK RESTRICT)
            await session.rollback()
            n = (await pof.uso(session)).get(codigo, 0) or 1
            raise _erro("origem_em_uso", pof.msg_lote_em_uso(n), 409, produtos=n) from e

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )
