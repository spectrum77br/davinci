"""M-918 (Prévia 165 S1, 15/12/2026): Cadastros › Venda › Equipe.

/api/equipes — o cadastro das equipes de venda (tabela `equipes`, migration 0658):

- GET: [{id, numero, nome}] em A–Z, para quem está ativo (as opções das outras telas);
- GET /cadastro: a tabela da aba, com as contas ativas e as pessoas de cada equipe;
- POST e PATCH /{id}: incluir e editar o nome, o Fornecedor (M-946, de Cadastros › Financeiro ›
  Fornecedor; opcional), a Comissão (M-947, em %, de 0 a 100; opcional; só cadastro, nada é
  calculado com ela aqui) e a Empresa pagadora (M-1105, `company_id`, de Cadastros › Empresas;
  opcional; null tira; a que não existe é recusada). O número vem da sequência (não reaproveita o
  de uma excluída) e o código é sempre o número + 100: nenhum dos dois muda depois;
- POST /excluir-varios: a lixeira (a peça da M-550) com UM destino para as em uso: contas (também as
  arquivadas), pessoas, respostas prontas e avisos sem integração passam juntos, no mesmo item. O
  Fornecedor e a Comissão da excluída não passam. Com comissão lançada (M-955), a equipe não sai.

Escrever é só do administrador, e a tabela da aba também. "Sem equipe" nunca é destino: quem fica
sem equipe vê TODAS as contas (deps/team_scope.resolve_team_scope), menos no Atendimento, em que não
vê nenhuma conta (M-962; o Zap segue a caixinha do grupo, M-981). Não muda o retrato das Tarefas
(`pricing_tarefas_resumo.equipes`).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable
from decimal import Decimal
from typing import Annotated, Any, NamedTuple
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_active_user, require_admin
from app.models import (
    Alert,
    AtendimentoModelo,
    AtendimentoModeloDesativado,
    Company,
    Equipe,
    User,
    UserRole,
    UserStatus,
)
from app.models.comissao import ComissaoPagamento
from app.models.equipe import NOME_MAX, numero_seq
from app.models.financeiro_contas import FinanceiroAgente
from app.models.pricing import StoreInfo
from app.services import financeiro_contas, tag_fornecedor
from app.services.comissao import mes_curto
from app.services.equipes import chave_da_equipe, equipes_do_cadastro
from app.services.excluir_varios import LoteIn, id_inteiro, ids_sem_repetir, responder_lote
from app.services.pedido_transicoes import chave_az
from app.services.plataformas import nome_da_plataforma, plataformas_do_cadastro
from app.services.quem_fez import nome_ou_traco

logger = structlog.get_logger()
router = APIRouter(prefix="/api/equipes", tags=["cadastros"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]
Ativo = Annotated[User, Depends(require_active_user)]

_INT_MAX = 2**31 - 1
MSG_COMISSAO = "Comissão inválida: use de 0 a 100, com até 2 casas."
_CENTESIMO = Decimal("0.01")
# O texto aceito: "1", "0,40" ou "0.40".
_PORCENTAGEM = re.compile(r"[0-9]{1,3}([.,][0-9]{1,2})?")


def _recusa(codigo: str, mensagem: str, status_code: int = 409) -> HTTPException:
    return HTTPException(status_code, detail={"code": codigo, "mensagem": mensagem})


def _nao_encontrada() -> HTTPException:
    return _recusa("equipe_nao_encontrada", "Equipe não encontrada: atualize a lista.", 404)


def _repetida(nome: str) -> HTTPException:
    return _recusa("equipe_ja_existe", f"Já existe a equipe {nome}.")


def _saida(e: Equipe) -> dict[str, Any]:
    return {"id": e.id, "numero": e.numero, "nome": e.nome}


def _comissao(valor: Any) -> Decimal | None:
    """M-947: a Comissão digitada (número, "0,40" ou "0.40") como fica gravada, em % com 2 casas.
    None = vazia; 0 vale. Nada é arredondado calado: casa a mais é recusada."""
    if valor is None:
        return None
    pct: Decimal | None = None
    if isinstance(valor, str):
        texto = valor.strip()
        if _PORCENTAGEM.fullmatch(texto):
            pct = Decimal(texto.replace(",", "."))
    elif isinstance(valor, int | float) and not isinstance(valor, bool) and math.isfinite(valor):
        pct = Decimal(str(valor))
    # O teto antes do quantize: um número enorme (1e30) não cabe nele e viraria erro 500.
    if pct is None or not 0 <= pct <= 100 or pct != pct.quantize(_CENTESIMO):
        raise _recusa("comissao_invalida", MSG_COMISSAO, 422)
    return pct.quantize(_CENTESIMO) + Decimal("0.00")  # -0 vira 0


class EquipeIn(BaseModel):
    # Folga no tamanho: o espaço sobrando sai antes de conferir os 120.
    nome: str | None = Field(default=None, max_length=1000)
    fornecedor_id: UUID | None = None
    # Any: o true/false chega como está e é recusado, em vez de virar 1 (quem confere: _comissao).
    comissao: Any = None
    # M-1105: a Empresa pagadora (Cadastros › Empresas); null tira.
    company_id: UUID | None = None


class LoteEquipesIn(LoteIn):
    """O corpo da lixeira: as marcadas e para onde vão as contas, as pessoas e as respostas prontas
    das em uso (null = nenhuma escolhida)."""

    transferir_para: int | None = Field(default=None, ge=1, le=_INT_MAX)


# --------------------------------------------------------------- ler e incluir


@router.get("")
async def listar(_user: Ativo, session: Sessao) -> list[dict[str, Any]]:
    return await equipes_do_cadastro(session)


@router.get("/cadastro")
async def cadastro(_admin: Admin, session: Sessao) -> list[dict[str, Any]]:
    """A tabela da aba: o Fornecedor, a Comissão, a Empresa pagadora (M-1105), as contas ATIVAS e as
    pessoas, sem suspensos nem administradores, em A–Z."""
    equipes = (
        await session.execute(
            select(Equipe, FinanceiroAgente.nome, Company.apelido)
            .outerjoin(FinanceiroAgente, FinanceiroAgente.id == Equipe.fornecedor_id)
            .outerjoin(Company, Company.id == Equipe.company_id)
        )
    ).all()
    plataformas = await plataformas_do_cadastro(session)
    contas: dict[int, list[dict[str, str]]] = {}
    for codigo, conta, plataforma in (
        await session.execute(
            select(StoreInfo.sales_team, StoreInfo.account_name, StoreInfo.platform).where(
                StoreInfo.sales_team.is_not(None), StoreInfo.archived_at.is_(None)
            )
        )
    ).all():
        contas.setdefault(codigo, []).append(
            {"conta": conta or "", "plataforma": nome_da_plataforma(plataforma, plataformas)}
        )
    # As pessoas pelas Equipes do bloco Contas da janela delas (`sales_teams`; a Equipe única saiu
    # na M-977, 16/12/2026). Quem tem várias aparece em cada uma; os códigos soltos (201, 10001) não
    # são equipe e não aparecem.
    usuarios: dict[int, list[str]] = {}
    for codigos, nome in (
        await session.execute(
            select(User.sales_teams, User.name).where(
                User.sales_teams.is_not(None), _pessoa_da_equipe()
            )
        )
    ).all():
        for codigo in dict.fromkeys(codigos or ()):
            usuarios.setdefault(codigo, []).append(nome_ou_traco(nome))
    return [
        {
            **_saida(e),
            "fornecedor": {"id": str(e.fornecedor_id), "nome": fornecedor}
            if e.fornecedor_id
            else None,
            "comissao": float(e.comissao_pct) if e.comissao_pct is not None else None,
            "empresa": {"id": str(e.company_id), "nome": empresa} if e.company_id else None,
            "contas": sorted(
                contas.get(e.id, []),
                key=lambda c: (chave_da_equipe(c["conta"]), chave_da_equipe(c["plataforma"])),
            ),
            "usuarios": sorted(usuarios.get(e.id, []), key=chave_da_equipe),
        }
        for e, fornecedor, empresa in sorted(
            equipes, key=lambda x: (chave_da_equipe(x[0].nome), x[0].id)
        )
    ]


async def _conferir_nome(session: AsyncSession, bruto: str | None, menos: int | None = None) -> str:
    """O nome como fica gravado (espaços de dentro um só); vazio, longo ou repetido é recusado."""
    nome = " ".join(unicodedata.normalize("NFC", bruto or "").split())
    if not nome:
        raise _recusa("nome_obrigatorio", "Digite o nome da equipe.", 422)
    if len(nome) > NOME_MAX:
        raise _recusa("nome_longo", f"O nome da equipe tem no máximo {NOME_MAX} letras.", 422)
    igual = chave_az(nome)
    for codigo, outro in (await session.execute(select(Equipe.id, Equipe.nome))).all():
        if codigo != menos and chave_az(outro) == igual:
            raise _repetida(outro)
    return nome


async def _conferir_fornecedor(session: AsyncSession, fornecedor_id: UUID | None) -> UUID | None:
    """M-946: um cadastro de Cadastros › Financeiro. M-1099 (18/12/2026): qualquer Parceiro (o
    papel não separa mais), basta existir. Fica travado até gravar."""
    if fornecedor_id is not None and not await tag_fornecedor.existe(session, fornecedor_id):
        raise _recusa("fornecedor_invalido", tag_fornecedor.FORNECEDOR_INVALIDO, 422)
    return fornecedor_id


async def _conferir_empresa(session: AsyncSession, company_id: UUID | None) -> UUID | None:
    """M-1105: a Empresa pagadora existe em Cadastros › Empresas (travada até gravar, como na
    Contas: a exclusão da empresa ao mesmo tempo espera). Senão, 422 empresa_invalida."""
    await financeiro_contas.conferir_empresa(session, company_id)
    return company_id


async def _gravar(session: AsyncSession, nome: str) -> None:
    try:
        await session.commit()
    except IntegrityError as e:
        # Duas pessoas ao mesmo tempo com o mesmo nome: o índice único recusa.
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise _repetida(nome) from e


async def _codigos_soltos(session: AsyncSession) -> set[int]:
    """Os códigos que alguém já usa sem (ou além de) equipe, como 201 e 10001: equipe nova com um
    deles daria a essa pessoa as contas da equipe."""
    usados = set(
        (
            await session.scalars(
                select(StoreInfo.sales_team).where(StoreInfo.sales_team.is_not(None)).distinct()
            )
        ).all()
    )
    for lista in (
        await session.scalars(select(User.sales_teams).where(User.sales_teams.is_not(None)))
    ).all():
        usados.update(lista or ())
    return usados


@router.post("", status_code=status.HTTP_201_CREATED)
async def incluir(body: EquipeIn, admin: Admin, session: Sessao) -> dict[str, Any]:
    nome = await _conferir_nome(session, body.nome)
    comissao_pct = _comissao(body.comissao)
    fornecedor_id = await _conferir_fornecedor(session, body.fornecedor_id)
    company_id = await _conferir_empresa(session, body.company_id)
    soltos = await _codigos_soltos(session)
    while (numero := await session.scalar(select(numero_seq.next_value()))) + 100 in soltos:
        pass
    equipe = Equipe(
        id=numero + 100,
        numero=numero,
        nome=nome,
        fornecedor_id=fornecedor_id,
        comissao_pct=comissao_pct,
        company_id=company_id,
        criado_por=admin.id,
    )
    saida = _saida(equipe)
    session.add(equipe)
    await _gravar(session, nome)
    await equipes_do_cadastro(session)
    logger.info("equipe_incluida", id=saida["id"])
    return saida


@router.patch("/{equipe_id}")
async def editar(equipe_id: int, body: EquipeIn, _admin: Admin, session: Sessao) -> dict[str, Any]:
    """Só o que veio no corpo muda: campo ausente fica como está e `null` tira o Fornecedor, a
    Comissão e a Empresa pagadora (o Nome vazio é recusado). Tudo é conferido antes de mudar
    qualquer um, e o valor igual não grava."""
    equipe = await _travada(session, equipe_id)
    novo: dict[str, Any] = {}
    if "nome" in body.model_fields_set:
        novo["nome"] = await _conferir_nome(session, body.nome, menos=equipe.id)
    if "fornecedor_id" in body.model_fields_set:
        novo["fornecedor_id"] = await _conferir_fornecedor(session, body.fornecedor_id)
    if "comissao" in body.model_fields_set:
        novo["comissao_pct"] = _comissao(body.comissao)
    if "company_id" in body.model_fields_set and body.company_id != equipe.company_id:
        novo["company_id"] = await _conferir_empresa(session, body.company_id)
    for campo, valor in novo.items():
        if getattr(equipe, campo) != valor:
            setattr(equipe, campo, valor)
    saida = _saida(equipe)
    await _gravar(session, saida["nome"])
    await equipes_do_cadastro(session)
    return saida


async def _travada(session: AsyncSession, equipe_id: int) -> Equipe:
    if not 0 < equipe_id <= _INT_MAX:
        raise _nao_encontrada()
    e = await session.get(Equipe, equipe_id, with_for_update=True, populate_existing=True)
    if e is None:
        raise _nao_encontrada()
    return e


# ------------------------------------------------------------ o uso e a lixeira


class Uso(NamedTuple):
    contas: int = 0
    usuarios: int = 0
    respostas: int = 0

    @property
    def partes(self) -> list[str]:
        nomes = (
            ("conta", "contas"),
            ("usuário", "usuários"),
            ("resposta pronta", "respostas prontas"),
        )
        return [
            f"1 {um}" if n == 1 else f"{n:,} {varios}".replace(",", ".")
            for n, (um, varios) in zip(self, nomes, strict=True)
            if n
        ]

    @property
    def texto(self) -> str:
        """O MESMO na janela e na exclusão: "17 contas · 3 usuários · 4 respostas prontas"."""
        return " · ".join(self.partes) or "sem uso"


def _pessoa_da_equipe() -> ColumnElement[bool]:
    """Quem conta como pessoa da equipe: nem suspenso, nem administrador (ele já vê tudo)."""
    return and_(User.status != UserStatus.SUSPENDED, User.role != UserRole.ADMIN)


def _contas_de(e: Equipe) -> ColumnElement[bool]:
    return or_(StoreInfo.sales_team == e.id, StoreInfo.commercial_team == e.numero)


def _pessoas_de(e: Equipe) -> ColumnElement[bool]:
    """Só as Equipes do bloco Contas (`sales_teams`): a Equipe única saiu na M-977."""
    return User.sales_teams.contains([e.id])


async def _uso(session: AsyncSession, e: Equipe) -> Uso:
    """Com as contas arquivadas: elas também passam para o destino."""
    linha = (
        await session.execute(
            select(
                select(func.count(StoreInfo.id)).where(_contas_de(e)).scalar_subquery(),
                select(func.count(User.id))
                .where(_pessoas_de(e), _pessoa_da_equipe())
                .scalar_subquery(),
                select(func.count(AtendimentoModelo.id))
                .where(AtendimentoModelo.equipe == e.id)
                .scalar_subquery(),
            )
        )
    ).one()
    return Uso(*linha)


def _trocar_codigo(codigos: Iterable[int], sai: int, entra: int | None) -> list[int]:
    """Os códigos da pessoa com `entra` no lugar de `sai`, sem repetir."""
    novos = (entra if c == sai else c for c in codigos)
    return list(dict.fromkeys(c for c in novos if c is not None))


async def _passar_pessoas(session: AsyncSession, e: Equipe, destino: Equipe | None) -> None:
    pessoas = await session.scalars(
        select(User)
        .where(_pessoas_de(e))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for u in pessoas:
        # O administrador não entra em equipe (já vê todas as contas): só sai desta.
        para = None if u.role == UserRole.ADMIN else destino
        codigos = u.sales_teams or []
        if e.id in codigos:
            novos = _trocar_codigo(codigos, e.id, para.id if para else None)
            # Lista vazia = vê TODAS as contas. Só o suspenso chega aqui sem destino e só com esta
            # equipe: fica com o código antigo, que não abre conta nenhuma (o número não volta), até
            # alguém escolher a equipe dele.
            if novos or u.role == UserRole.ADMIN:
                u.sales_teams = novos or None


async def _passar(session: AsyncSession, e: Equipe, destino: Equipe) -> None:
    """Tudo o que é da equipe vai para o destino (as pessoas antes das contas: a ordem das travas
    do resto do sistema)."""
    await _passar_pessoas(session, e, destino)
    await session.flush()
    sem_sincronia = {"synchronize_session": False}
    await session.execute(
        update(StoreInfo)
        .where(_contas_de(e))
        .values(sales_team=destino.id, commercial_team=destino.numero)
        .execution_options(**sem_sincronia)
    )
    await session.execute(
        update(AtendimentoModelo)
        .where(AtendimentoModelo.equipe == e.id)
        .values(equipe=destino.id)
        .execution_options(**sem_sincronia)
    )
    # O aviso com integração segue a equipe de agora da conta; este, só o número gravado.
    await session.execute(
        update(Alert)
        .where(Alert.equipe == e.id, Alert.integration_id.is_(None))
        .values(equipe=destino.id)
        .execution_options(**sem_sincronia)
    )


async def _conferir_comissao(session: AsyncSession, e: Equipe) -> None:
    """M-955: a equipe com comissão lançada fica no cadastro — sem ela, o mês pago sumiria da tela
    Comissão e o estorno dos 3 meses seguintes não seria mais descontado."""
    ultima = await session.scalar(
        select(func.max(ComissaoPagamento.competencia)).where(
            ComissaoPagamento.equipe_id == e.id, ComissaoPagamento.financeiro_conta_id.is_not(None)
        )
    )
    if ultima is not None:
        raise _recusa(
            "equipe_com_comissao",
            f"tem comissão lançada (a última, de {mes_curto(ultima)}) e não pode sair do cadastro.",
        )


@router.post("/excluir-varios")
async def excluir_varios(body: LoteEquipesIn, _admin: Admin, session: Sessao) -> dict[str, Any]:
    para = body.transferir_para
    if para is not None and not body.so_conferir:
        if str(para) in ids_sem_repetir(body.ids):
            raise _recusa(
                "destino_marcado",
                "A equipe escolhida para receber também está marcada para sair.",
                422,
            )
        if await session.get(Equipe, para) is None:
            raise _recusa(
                "destino_inexistente", "A equipe escolhida para receber não existe mais.", 422
            )
    # id → (nome do destino, uso) das que passaram; a frase do fim só conta as que saíram mesmo.
    passadas: dict[str, tuple[str, Uso]] = {}

    async def conferir_um(id_: str) -> dict[str, Any]:
        codigo = id_inteiro(id_)
        e = await session.get(Equipe, codigo) if 0 < codigo <= _INT_MAX else None
        if e is None:
            raise _nao_encontrada()
        await _conferir_comissao(session, e)
        uso = await _uso(session, e)
        return {"texto": uso.texto, "em_uso": bool(uso.partes), **uso._asdict()}

    async def fazer_um(id_: str) -> None:
        codigo = id_inteiro(id_)
        # Todas travadas (são poucas), sempre na mesma ordem: a equipe e o destino não mudam no
        # meio, e duas exclusões ao mesmo tempo não deixam o cadastro vazio.
        todas = {
            e.id: e
            for e in await session.scalars(
                select(Equipe)
                .order_by(Equipe.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        e = todas.get(codigo)
        if e is None:
            raise _nao_encontrada()
        if len(todas) == 1:
            raise _recusa("ultima_equipe", "É a última equipe: deixe pelo menos uma no cadastro.")
        await _conferir_comissao(session, e)
        uso = await _uso(session, e)
        destino = todas.get(para) if para is not None else None
        if body.confirmado(id_) and not body.confirmado(id_, detalhe=uso.texto):
            raise _recusa(
                "equipe_uso_mudou",
                f"O uso mudou desde a conferência (agora: {uso.texto}). Abra a janela de novo.",
            )
        if uso.partes:
            if para is None:
                raise _recusa("equipe_em_uso", f"em uso: {uso.texto}")
            if not body.confirmado(id_, detalhe=uso.texto):
                raise _recusa(
                    "equipe_sem_conferencia",
                    "Confira o uso antes de passar para outra equipe: abra a janela de novo.",
                )
        if para is not None and destino is None:
            raise _recusa("destino_inexistente", "A equipe escolhida para receber não existe mais.")
        if destino is None:
            await _passar_pessoas(session, e, None)
        else:
            nome_destino = destino.nome
            try:
                async with session.begin_nested():
                    await _passar(session, e, destino)
            except IntegrityError as erro:
                # Até a E2 (M-921) o banco só aceita 1, 2 e 3 na Equipe da conta e da pessoa.
                raise _recusa(
                    "destino_nao_aceita", f"A equipe {nome_destino} ainda não pode receber contas."
                ) from erro
            if uso.partes:
                passadas[id_] = (nome_destino, uso)
        await session.execute(
            delete(AtendimentoModeloDesativado).where(AtendimentoModeloDesativado.equipe == codigo)
        )
        # A foto de uma comissão cuja conta foi excluída (M-955) não vale mais e segura a equipe.
        await session.execute(
            delete(ComissaoPagamento).where(ComissaoPagamento.equipe_id == codigo)
        )
        await session.delete(e)
        await session.flush()
        logger.info("equipe_excluida", id=codigo, destino=para, **uso._asdict())

    async def nomes(ids: list[str]) -> dict[str, str]:
        linhas = (await session.execute(select(Equipe.id, Equipe.nome))).all()
        return {str(i): n for i, n in linhas if str(i) in ids}

    resposta = await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, nomes=nomes
    )
    if body.so_conferir:
        return resposta
    saiu = [passadas[i] for i in resposta["excluidos"] if i in passadas]
    if saiu:
        total = Uso(*(sum(n) for n in zip(*(uso for _nome, uso in saiu), strict=True)))
        *antes, ultima = total.partes
        lista = f"{', '.join(antes)} e {ultima}" if antes else ultima
        verbo = "foi" if sum(total) == 1 else "foram"
        resposta["mensagem"] = f"{lista} {verbo} para {saiu[0][0]}."
    await equipes_do_cadastro(session)
    return resposta
