"""M-832 (parte A de 8 de "Devolução vai para Pedidos", 13/12/2026): Cadastros › Pedidos › Serviços.

/api/pedido-servicos — o cadastro dos serviços de manutenção (tabela `pedido_servicos`), no molde
de routers/marketing_insumos.py, sem PATCH (a tela não edita: clicar na linha não abre nada):

- GET: os serviços em A–Z (sem diferenciar maiúscula), cada um com o Valor máximo. Vê quem vê as
  abas vizinhas (Situação e Transições): `cadastro_produtos` "view" (como reembolso_tipos.py).
- POST: inclui. Nome obrigatório, até 120, sem repetir (sem diferenciar maiúscula); Valor máximo
  maior que zero e até 99.999.999,99 ("40,00", "1.500,00" ou número).
- DELETE /{id} e POST /excluir-varios (a lixeira da peça da M-550): APAGA de vez. O que já foi
  lançado na Manutenção guarda o nome e o valor (o lançamento grava texto).
Incluir e excluir: só administrador (require_admin), como nas Transições. O Histórico grava pelo
gatilho da migration 0633 ("Cadastros › Pedidos › Serviços", historico/nomes.py).

Quem lê o cadastro fora daqui: services/pedido_manutencao.servicos_do_cadastro (o ÚNICO lugar).
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin, require_permission
from app.models import User
from app.models.pedido_servico import NOME_MAX, VALOR_MAXIMO_TETO, PedidoServico
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.pedido_transicoes import chave_az

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pedido-servicos", tags=["cadastros"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]
Ve = Annotated[User, Depends(require_permission("cadastro_produtos", "view"))]

MSG_NOME_OBRIGATORIO = "Digite o nome do serviço."
MSG_NOME_LONGO = f"O nome do serviço tem no máximo {NOME_MAX} letras."
MSG_VALOR_INVALIDO = "Valor máximo inválido: use um valor maior que zero, ex.: 40,00."
MSG_NAO_ENCONTRADO = "Serviço não encontrado: atualize a lista."
_CENTAVO = Decimal("0.01")
# "40", "40,00", "1.500,00", "1500,5" (o jeito da tela); "40.00" também (número em texto).
_BR = re.compile(r"\d{1,3}(\.\d{3})*(,\d{1,2})?|\d+(,\d{1,2})?")
_PONTO = re.compile(r"\d+\.\d{1,2}")


def recusa(codigo: str, mensagem: str, status_code: int = 422) -> HTTPException:
    return HTTPException(status_code, detail={"code": codigo, "mensagem": mensagem})


def nome_limpo(nome: Any) -> str:
    """O nome como fica gravado: sem espaço nas pontas e com os espaços de dentro um só."""
    return " ".join(str(nome or "").split())


def valor_maximo_de(valor: Any) -> Decimal:
    """O Valor máximo digitado → Decimal de 2 casas. Recusa vazio, zero, negativo, acima de
    99.999.999,99 e o que não é número."""
    if isinstance(valor, bool) or valor is None:
        raise recusa("valor_invalido", MSG_VALOR_INVALIDO)
    if isinstance(valor, int | float):
        if isinstance(valor, float) and not math.isfinite(valor):
            raise recusa("valor_invalido", MSG_VALOR_INVALIDO)
        v = Decimal(str(valor))
    else:
        s = str(valor).replace("R$", "").replace(" ", "").strip()
        try:
            if _BR.fullmatch(s):
                v = Decimal(s.replace(".", "").replace(",", "."))
            elif _PONTO.fullmatch(s):
                v = Decimal(s)
            else:
                raise recusa("valor_invalido", MSG_VALOR_INVALIDO)
        except InvalidOperation as e:
            raise recusa("valor_invalido", MSG_VALOR_INVALIDO) from e
    # O teto antes de arredondar: um número enorme (1e30) não cabe no quantize e virava erro 500.
    if v <= 0 or v > VALOR_MAXIMO_TETO:
        raise recusa("valor_invalido", MSG_VALOR_INVALIDO)
    if v != v.quantize(_CENTAVO):  # mais de 2 casas: não arredonda calado
        raise recusa("valor_invalido", MSG_VALOR_INVALIDO)
    return v.quantize(_CENTAVO)


def _mensagem_duplicado(nome: str) -> str:
    return f"Já existe o serviço “{nome}”."


def saida(s: PedidoServico) -> dict[str, Any]:
    return {"id": str(s.id), "nome": s.nome, "valor_maximo": float(s.valor_maximo)}


class ServicoIn(BaseModel):
    # O nome passa pelo limite aqui com folga (o espaço sobrando sai antes de conferir os 120).
    nome: str | None = Field(default=None, max_length=1000)
    # Como a pessoa digitou ("40,00") ou número; quem confere é `valor_maximo_de` (Any: o true/false
    # do JSON chega como está e é recusado, em vez de virar 1).
    valor_maximo: Any = None


async def _com_nome(session: AsyncSession, nome: str) -> PedidoServico | None:
    q = select(PedidoServico).where(func.lower(PedidoServico.nome) == nome.lower())
    return (await session.scalars(q)).first()


@router.get("")
async def listar(session: Sessao, _user: Ve) -> dict[str, Any]:
    """Os serviços em A–Z (sem acento e sem maiúscula, em Python: o banco ordena byte a byte e
    poria "Árvore" depois de "Troca"), com o Valor máximo."""
    linhas = (await session.scalars(select(PedidoServico))).all()
    em_ordem = sorted(linhas, key=lambda s: (chave_az(s.nome), str(s.id)))
    return {"servicos": [saida(s) for s in em_ordem]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def incluir(body: ServicoIn, session: Sessao, _admin: Admin) -> dict[str, Any]:
    nome = nome_limpo(body.nome)
    if not nome:
        raise recusa("nome_obrigatorio", MSG_NOME_OBRIGATORIO)
    if len(nome) > NOME_MAX:
        raise recusa("nome_longo", MSG_NOME_LONGO)
    maximo = valor_maximo_de(body.valor_maximo)
    ja = await _com_nome(session, nome)
    if ja is not None:
        raise recusa("servico_ja_existe", _mensagem_duplicado(ja.nome), 409)
    s = PedidoServico(nome=nome, valor_maximo=maximo)
    session.add(s)
    try:
        await session.commit()
    except IntegrityError as e:
        # Dois ao mesmo tempo com o mesmo nome: o índice único recusa.
        await session.rollback()
        if not is_unique_violation(e):
            raise
        outro = await _com_nome(session, nome)
        raise recusa(
            "servico_ja_existe", _mensagem_duplicado(outro.nome if outro else nome), 409
        ) from e
    await session.refresh(s)
    logger.info("pedido_servico_incluido", id=str(s.id))
    return saida(s)


async def _remover(session: AsyncSession, servico_id: UUID) -> None:
    s = await session.get(PedidoServico, servico_id, with_for_update=True)
    if s is None:
        raise recusa("servico_nao_encontrado", MSG_NAO_ENCONTRADO, 404)
    await session.delete(s)
    await session.flush()
    logger.info("pedido_servico_excluido", id=str(servico_id))


@router.delete("/{servico_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(servico_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover(session, servico_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(str(id_))] = id_
        except (ValueError, TypeError, AttributeError):
            continue
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(PedidoServico.id, PedidoServico.nome).where(PedidoServico.id.in_(validos))
        )
    ).all()
    return {validos[i]: nome for i, nome in linhas}


@router.post("/excluir-varios")
async def excluir_varios(body: LoteIn, session: Sessao, _admin: Admin) -> dict[str, Any]:
    """A lixeira (um ou vários): cada serviço é apagado de vez. Com `so_conferir`, a janela
    mostra antes o Valor máximo de cada um (só lê)."""

    async def conferir_um(id_: str) -> str:
        s = await session.get(PedidoServico, id_uuid(id_))
        if s is None:
            raise recusa("servico_nao_encontrado", MSG_NAO_ENCONTRADO, 404)
        inteiro, _, cent = f"{s.valor_maximo:.2f}".partition(".")
        return f"máximo R$ {int(inteiro):,}".replace(",", ".") + f",{cent}"

    async def fazer_um(id_: str) -> None:
        await _remover(session, id_uuid(id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )
