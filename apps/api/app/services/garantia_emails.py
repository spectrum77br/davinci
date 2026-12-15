"""Os e-mails trocados com o cliente de um formulário do SAC (M-877, 14/12/2026).

O dono, na aba Garantia do Atendimento: "todos os e-mails trocados com ele que
estejam em e-mail, independente da pasta que ele estiver o e-mail". Junta, sem
repetir, os e-mails de TODAS as caixas que:

  a) estão na conversa do formulário (`GarantiaSac.conversa_id`);
  b) estão em outra conversa do mesmo cliente (o `comprador_id` dela, ou a lista
     `dados.mail.clientes`, tem o e-mail do formulário);
  c) não estão em conversa nenhuma, de um dia antes do formulário para cá, e têm
     o protocolo no assunto ou o e-mail do cliente em De, Para, Cc ou Reply-To.
     É por aqui que entram as respostas do SAC: a ponte não grava o protocolo no
     enviado e, sem achar o fio, o deixa sem conversa. Nunca por
     `meta.protocolo`: o mesmo número mandado por outra cliente abre outra conversa.

O endereço e o assunto só existem CIFRADOS na Central: a parte (c) decifra, no
máximo `SEM_CONVERSA_MAX` por chamada (~0,5 s de CPU). Em produção (14/12) isso
são ~6 dias de e-mails sem conversa, quase todos recebidos: os ENVIADOS são
lidos primeiro (43 desde 05/11). Só do mais novo para o mais antigo, 3 dos 6
formulários já perdiam a resposta do SAC.

Quem vê: a rota já conferiu o acesso ao caso. Aqui se esconde, de todos, a
lixeira local e a cópia do mesmo e-mail em outra caixa; e, de quem não é
admin, o e-mail privado do dono da caixa e o de segurança (`_so_da_equipe`).

Só leitura: nada é marcado, movido nem gravado, e nada do e-mail vai para o log.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoConversa, User, UserRole
from app.models.garantia import GarantiaSac
from app.models.mail import MailMailbox, MailMessage
from app.models.mail_atendimento import MailCaixaIndice, MailMessageMeta
from app.services.mail_atendimento import (
    administracao,
    barra_lojas,
    enderecos,
    indice,
    pastas,
    pedido,
    ponte,
    rotear,
    texto,
)
from app.services.mail_atendimento.constantes import (
    ESTADO_DUPLICADO,
    ESTADO_PRIVADO,
    ESTADO_SEGURANCA,
)

logger = structlog.get_logger()

ITENS_MAX = 200
SEM_CONVERSA_MAX = 2000
SEM_CONVERSA_ANTES = timedelta(days=1)
# Quantos e-mails vêm do banco de cada vez (o conteúdo tem ~30 KB em média).
LOTE = 100
ENVIADO = "sent"
ILEGIVEL = "(não foi possível ler)"


@dataclass(frozen=True)
class EmailDoCliente:
    id: UUID
    recebido_em: datetime
    direcao: str
    de: str | None
    de_nome: str | None
    assunto: str
    pasta: str
    tem_anexos: bool


@dataclass(frozen=True)
class _Achado:
    """O e-mail pronto e o que serve só para juntar: o Message-ID (hash) e se
    ele está numa conversa do cliente."""

    item: EmailDoCliente
    mid: str | None
    na_conversa: bool


async def do_cliente(session: AsyncSession, caso: GarantiaSac, user: User) -> list[EmailDoCliente]:
    """Os e-mails do cliente do caso, do mais novo para o mais antigo (até `ITENS_MAX`)."""
    cliente = await email_do_cliente(session, caso)
    achados: list[_Achado] = []
    async for m in _mensagens(session, await _das_conversas(session, caso, cliente, user)):
        achados.append(_da_conversa(m))
    async for m in _mensagens(session, await _sem_conversa(session, caso, user)):
        achado = _do_caso(m, caso.protocolo, cliente)
        if achado is not None:
            achados.append(achado)
    itens = _sem_repetir(achados)
    itens.sort(key=lambda i: (i.recebido_em, str(i.id)), reverse=True)
    return itens[:ITENS_MAX]


async def email_do_cliente(session: AsyncSession, caso: GarantiaSac) -> str:
    """O e-mail do formulário (minúsculo, sem espaços); '' quando não identifica o cliente.

    Um endereço NOSSO ou de aviso digitado no formulário traria os e-mails de
    todos os outros clientes: não conta — a mesma régua com que a ponte lê o
    contato do formulário (`enderecos.email_do_formulario`)."""
    campos = caso.campos if isinstance(caso.campos, dict) else {}
    cliente = enderecos.normalizar(campos.get("email"))
    if not cliente or enderecos.e_aviso(cliente) or cliente in await _enderecos_nossos(session):
        return ""
    return cliente


async def _enderecos_nossos(session: AsyncSession) -> set[str]:
    """Os endereços das caixas, das lojas e dos sites (os `conhecidos` da ponte)."""
    cad = await rotear.cadastro(session)
    nossos = cad.enderecos_completos() | set(cad.caixas)
    for caixa in (await session.scalars(select(MailMailbox))).all():
        nossos |= ponte.aliases_da_caixa(caixa)[1]
    return nossos


# ── O que a pessoa pode ver ────────────────────────────────────────────────


def _visivel(user: User):
    """A trava de cada e-mail, em SQL (antes de decifrar). Pede o LEFT JOIN da
    meta e do índice."""
    m = MailMessageMeta
    conds = [
        administracao.filtro_mensagem(user, MailMessage.id),
        func.coalesce(m.estado, "") != ESTADO_DUPLICADO,
    ]
    if user.role != UserRole.ADMIN:
        conds.append(_so_da_equipe())
    return and_(*conds)


def _so_da_equipe():
    """Quem não é admin nunca vê o e-mail privado do dono da caixa nem o de
    segurança (código, senha, acesso): a regra de `administracao.filtro_da_caixa`.

    Na conversa, o estado da ponte basta: ela leu o e-mail e o levou à equipe.
    Fora dela, não: a ponte para antes da regra de segurança nas pastas que só
    conta, e o que acabou de chegar ela ainda não leu. Aí quem diz é o selo do
    índice; sem selo (o e-mail do último minuto), não aparece: falha fechada."""
    m = MailMessageMeta
    selo = indice.colunas_do_selo(MailCaixaIndice, m)["selo"]
    return and_(
        func.coalesce(m.estado, "").notin_((ESTADO_PRIVADO, ESTADO_SEGURANCA)),
        or_(m.conversa_id.is_not(None), selo.in_(administracao.SELOS_DA_EQUIPE)),
    )


def _ids(user: User):
    """SELECT dos ids visíveis, com a meta e o índice à mão para filtrar."""
    return (
        select(MailMessage.id)
        .outerjoin(MailMessageMeta, MailMessageMeta.message_id == MailMessage.id)
        .outerjoin(MailCaixaIndice, MailCaixaIndice.message_id == MailMessage.id)
        .where(_visivel(user))
    )


# ── Onde procurar ──────────────────────────────────────────────────────────


async def _das_conversas(
    session: AsyncSession, caso: GarantiaSac, cliente: str, user: User
) -> list[UUID]:
    """(a) e (b): os e-mails da conversa do formulário e das outras do cliente."""
    conversas = {caso.conversa_id}
    if cliente:
        c = AtendimentoConversa
        conversas.update(
            await session.scalars(
                select(c.id).where(
                    or_(
                        c.comprador_id == cliente,
                        c.dados[ponte.CHAVE]["clientes"].contains([cliente]),
                    )
                )
            )
        )
    q = (
        _ids(user)
        .where(MailMessageMeta.conversa_id.in_(conversas))
        .order_by(MailMessage.received_at.desc(), MailMessage.id.desc())
        .limit(ITENS_MAX)
    )
    return list(await session.scalars(q))


async def _sem_conversa(session: AsyncSession, caso: GarantiaSac, user: User) -> list[UUID]:
    """(c): os candidatos sem conversa, na ordem de leitura — os enviados
    primeiro e, em cada grupo, do mais novo para o mais antigo."""
    q = (
        _ids(user)
        .where(
            MailMessageMeta.conversa_id.is_(None),
            MailMessage.received_at >= caso.recebido_em - SEM_CONVERSA_ANTES,
        )
        .order_by(
            case((MailMessage.direction == ENVIADO, 0), else_=1),
            MailMessage.received_at.desc(),
            MailMessage.id.desc(),
        )
        .limit(SEM_CONVERSA_MAX)
    )
    return list(await session.scalars(q))


async def _mensagens(session: AsyncSession, ids: list[UUID]) -> AsyncIterator[MailMessage]:
    """Os e-mails em lotes: a memória fica num lote só. Decifrar é CPU: entre um
    e-mail e outro as outras chamadas da API andam."""
    for inicio in range(0, len(ids), LOTE):
        lote = (
            await session.scalars(
                select(MailMessage).where(MailMessage.id.in_(ids[inicio : inicio + LOTE]))
            )
        ).all()
        for m in lote:
            yield m
            await asyncio.sleep(0)


# ── Um e-mail ──────────────────────────────────────────────────────────────


def _do_caso(message: MailMessage, protocolo: str, cliente: str) -> _Achado | None:
    """O e-mail sem conversa é deste cliente? O protocolo no assunto ou o
    endereço dele em De, Para, Cc ou Reply-To."""
    try:
        email = ponte.decifrar(message)
    except Exception as e:  # noqa: BLE001 — um e-mail estragado não para a lista
        logger.warning("garantia_emails_ilegivel", message_id=str(message.id), err=type(e).__name__)
        return None
    no_assunto = pedido.protocolo(email.assunto)
    if no_assunto is not None and no_assunto.numero == protocolo:
        return _pronto(message, email, na_conversa=False)
    if cliente and cliente in {email.de, *email.para, *email.cc, *email.reply_to}:
        return _pronto(message, email, na_conversa=False)
    return None


def _da_conversa(message: MailMessage) -> _Achado:
    """O e-mail de uma conversa do cliente: o que não abre continua na lista,
    sem nada dele (como nas Caixas da aba E-mail)."""
    try:
        return _pronto(message, ponte.decifrar(message), na_conversa=True)
    except Exception as e:  # noqa: BLE001
        logger.warning("garantia_emails_ilegivel", message_id=str(message.id), err=type(e).__name__)
        item = _item(message, None, None, ILEGIVEL, indice.NOME_ILEGIVEL)
        return _Achado(item=item, mid=None, na_conversa=True)


def _pronto(message: MailMessage, email: ponte.Email, *, na_conversa: bool) -> _Achado:
    assunto, _texto, _links = barra_lojas.texto_da_caixa(email.assunto, texto.legivel(email.texto))
    pasta = indice.nome_da_pasta(pastas.do_conteudo(email.conteudo))
    return _Achado(
        item=_item(message, email.de or None, email.de_nome or None, assunto, pasta),
        mid=ponte.hash_mid(email.conteudo.get("message_id")),
        na_conversa=na_conversa,
    )


def _item(
    message: MailMessage, de: str | None, de_nome: str | None, assunto: str, pasta: str
) -> EmailDoCliente:
    return EmailDoCliente(
        id=message.id,
        recebido_em=message.received_at,
        direcao=message.direction,
        de=de,
        de_nome=de_nome,
        assunto=assunto,
        pasta=pasta,
        tem_anexos=message.attachment_count > 0,
    )


def _sem_repetir(achados: list[_Achado]) -> list[EmailDoCliente]:
    """O mesmo e-mail (o mesmo Message-ID) entra uma vez. A ponte só marca como
    duplicado o que leva à equipe: a cópia de um e-mail sem conversa, em outra
    caixa ou pasta, chega até aqui. Fica a da conversa; senão, a enviada."""
    unicos: dict[str, _Achado] = {}
    soltos: list[EmailDoCliente] = []
    for a in achados:
        if a.mid is None:
            soltos.append(a.item)
            continue
        outro = unicos.get(a.mid)
        if outro is None or _preferencia(a) > _preferencia(outro):
            unicos[a.mid] = a
    return [*soltos, *(a.item for a in unicos.values())]


def _preferencia(a: _Achado) -> tuple[bool, bool]:
    return a.na_conversa, a.item.direcao == ENVIADO
