"""Os e-mails trocados com o cliente de um formulário do SAC (M-877, 14/12/2026).

O dono, na aba Garantia do Atendimento: "todos os e-mails trocados com ele que
estejam em e-mail, independente da pasta que ele estiver o e-mail". Junta, sem
repetir, os e-mails de TODAS as caixas que:

  a) estão na conversa do formulário (`GarantiaSac.conversa_id`);
  b) estão em outra conversa do mesmo cliente (o `comprador_id` dela, ou a lista
     `dados.mail.clientes`, tem o e-mail do formulário), menos a que tem outro
     caso do SAC que esta pessoa não abriria (`_abriria`);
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

Cada item traz o texto NOVO (sem a citação), protegido como a mensagem da
conversa na Caixa, e os anexos (M-899, 15/12/2026). O do formulário vem sem
texto: tem o CPF e o endereço do cliente, e a tela o mostra como cartão. O de
outro caso do mesmo cliente, que aqui não é cartão, traz uma frase no lugar
(`OUTRO_FORMULARIO`). O texto inteiro, com a citação, sai de um em um
(`um_do_caso`). Sem `ve_cpf` (a permissão `garantias_cpf`), o CPF vem mascarado
e o bloco do comprador de um formulário citado, fora (`_sem_cpf`).

O e-mail que não é do cliente nem foi para ele (o técnico, um recado interno)
vem com `de_terceiro`; na dúvida, sem (`_terceiro`).

Quem vê: a rota já conferiu o acesso ao caso. Aqui se esconde, de todos, a
lixeira local e a cópia do mesmo e-mail em outra caixa; e, de quem não é
admin, o e-mail privado do dono da caixa e o de segurança (`_so_da_equipe`).

Só leitura: nada é marcado, movido nem gravado, e nada do e-mail vai para o log.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import and_, case, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.team_scope import TeamScope
from app.models import AtendimentoConversa, User, UserRole
from app.models.garantia import Garantia, GarantiaSac
from app.models.mail import MailAttachment, MailMailbox, MailMessage
from app.models.mail_atendimento import MailCaixaIndice, MailMessageMeta
from app.security.cipher import decrypt_json
from app.services import garantia as svc
from app.services import garantia_sac, garantia_sac_pdf
from app.services.atendimento.escopo import escopo_do_atendimento
from app.services.mail_atendimento import (
    administracao,
    barra_lojas,
    codigos,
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
# No lugar do corpo do formulário de outro caso do cliente, que também tem CPF e endereço.
OUTRO_FORMULARIO = "(formulário de outra garantia deste cliente: os dados estão no caso dela)"


@dataclass(frozen=True)
class AnexoDoEmail:
    """Um arquivo do e-mail, sem o conteúdo: ele sai pela `url` (GET autenticado)."""

    id: str
    nome: str | None
    tipo: str | None
    tamanho: int
    url: str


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
    # O que foi escrito neste e-mail (sem a citação); None no que não abre e no do formulário.
    texto: str | None = None
    anexos: list[AnexoDoEmail] = field(default_factory=list)
    # O e-mail do formulário deste caso.
    formulario: bool = False
    # O endereço da outra pessoa, no que não é do cliente nem foi para ele.
    terceiro: str | None = None

    @property
    def de_terceiro(self) -> bool:
        return self.terceiro is not None


@dataclass(frozen=True)
class EmailInteiro:
    """Um e-mail do caso aberto inteiro (com a citação). Só texto, nunca HTML."""

    id: UUID
    recebido_em: datetime
    direcao: str
    pasta: str
    de: str | None
    de_nome: str | None
    para: list[str]
    cc: list[str]
    # Só quando é outro endereço que não o do De.
    reply_to: list[str]
    assunto: str
    texto: str | None
    links_removidos: int
    formulario: bool
    de_terceiro: bool
    anexos: list[AnexoDoEmail]


@dataclass(frozen=True)
class _Busca:
    """O caso e o que serve para achar e ler os e-mails dele."""

    caso: GarantiaSac
    # O e-mail do formulário; '' quando não identifica o cliente.
    cliente: str
    conversas: set[UUID]
    # O chamado em que a equipe juntou este caso, quando a pessoa não o abriria: dele só entram os
    # e-mails do próprio caso.
    juntado_em: AtendimentoConversa | None
    # Os endereços do cliente: o do formulário e os dos chamados dele que a equipe agrupou.
    enderecos: set[str]
    # Os das nossas caixas, lojas e sites.
    nossos: set[str]
    # Os e-mails de formulário do SAC nessas conversas: True no deste caso, False no de outro.
    formularios: dict[UUID, bool]
    ve_cpf: bool

    def campo(self, chave: str) -> str | None:
        campos = self.caso.campos if isinstance(self.caso.campos, dict) else {}
        return campos.get(chave)


@dataclass(frozen=True)
class _Achado:
    """O e-mail pronto e o que serve só para juntar: o Message-ID (hash) e se
    ele está numa conversa do cliente."""

    item: EmailDoCliente
    mid: str | None
    na_conversa: bool
    # De onde o cliente também escreve: o De do recebido que não é de outra pessoa.
    endereco_dele: str = ""
    para: frozenset[str] = frozenset()


async def do_cliente(
    session: AsyncSession,
    caso: GarantiaSac,
    user: User,
    *,
    ve_cpf: bool = False,
    so_da_equipe: bool = False,
) -> list[EmailDoCliente]:
    """Os e-mails do cliente do caso, do mais antigo para o mais novo (os
    `ITENS_MAX` mais novos). `ve_cpf`: o texto como veio, para quem tem
    `garantias_cpf` e para o PDF e o laudo, que tiram o dado pessoal por conta
    própria. `so_da_equipe` tira o privado e o de segurança também para o admin
    (o laudo, que a IA lê)."""
    busca = await _buscar(session, caso, user, ve_cpf)
    achados: list[_Achado] = []
    async for m in _mensagens(session, await _das_conversas(session, busca, user, so_da_equipe)):
        achados.append(_da_conversa(m, _abrir(m), busca))
    async for m in _mensagens(session, await _sem_conversa(session, caso, user, so_da_equipe)):
        achado = _do_caso(m, _abrir(m), busca)
        if achado is not None:
            achados.append(achado)
    itens = _sem_terceiro_que_e_ele(_sem_repetir(achados))
    itens.sort(key=lambda i: (i.recebido_em, str(i.id)))
    itens = itens[-ITENS_MAX:]
    anexos = await _anexos(session, caso, [i.id for i in itens if i.tem_anexos])
    return [replace(i, anexos=anexos.get(i.id, [])) for i in itens]


async def um_do_caso(
    session: AsyncSession,
    user: User,
    caso: GarantiaSac,
    message_id: UUID,
    *,
    ve_cpf: bool = False,
) -> EmailInteiro | None:
    """Este e-mail inteiro, se ele é do caso e a pessoa o vê: a mesma régua de
    `do_cliente`, decifrando só ele. None = não é do caso (ou não pode ver)."""
    busca = await _buscar(session, caso, user, ve_cpf)
    linha = (
        await session.execute(
            _ids(user)
            .add_columns(MailMessageMeta.conversa_id)
            .where(
                MailMessage.id == message_id,
                or_(_nas_conversas(busca), _fora_de_conversa(caso)),
            )
        )
    ).one_or_none()
    message = await session.get(MailMessage, message_id) if linha is not None else None
    if message is None:
        return None
    email = _abrir(message)
    if linha.conversa_id is not None:
        achado = _da_conversa(message, email, busca)
    else:
        achado = _do_caso(message, email, busca)
    if achado is None:
        return None
    item = achado.item
    if item.de_terceiro and item.direcao == ENVIADO:
        # Se foi para outro endereço do cliente, só os outros e-mails do caso dizem.
        itens = await do_cliente(session, caso, user, ve_cpf=ve_cpf)
        item = replace(item, terceiro=next((i.terceiro for i in itens if i.id == item.id), None))
    protegido = None
    # Sem o texto da lista (os formulários e o que não deu para ler), também sai sem ele aqui.
    if email is not None and item.texto not in (None, OUTRO_FORMULARIO):
        protegido = _proteger(email, texto.legivel(email.texto), busca)
    return EmailInteiro(
        id=item.id,
        recebido_em=item.recebido_em,
        direcao=item.direcao,
        pasta=item.pasta,
        de=item.de,
        de_nome=item.de_nome,
        para=email.para if email is not None else [],
        cc=email.cc if email is not None else [],
        reply_to=[r for r in email.reply_to if r != email.de] if email is not None else [],
        assunto=item.assunto,
        texto=protegido.texto if protegido is not None else item.texto,
        links_removidos=protegido.links_removidos if protegido is not None else 0,
        formulario=item.formulario,
        de_terceiro=item.de_terceiro,
        anexos=(await _anexos(session, caso, [item.id])).get(item.id, []),
    )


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


def sac_decidido(confirmado_em: datetime | None, vinculo: str | None) -> bool:
    """A pessoa já decidiu que o caso é desta garantia (confirmou ou vinculou à
    mão): o alerta de outra pessoa no protocolo não tira mais a conversa."""
    return confirmado_em is not None or vinculo == "manual"


def com_outra_pessoa_no_sac(conv: AtendimentoConversa) -> bool:
    return bool(garantia_sac.protocolo_da_conversa(conv)) and garantia_sac.com_outra_pessoa(conv)


def liberado(caso: GarantiaSac, conv: AtendimentoConversa) -> bool:
    """Se outra pessoa escreveu no protocolo, os e-mails do caso só abrem com ele decidido."""
    return sac_decidido(caso.confirmado_em, caso.vinculo) or not com_outra_pessoa_no_sac(conv)


def _abriria(
    scope: TeamScope, conversa: AtendimentoConversa, caso: GarantiaSac, loja: str | None
) -> bool:
    """A pessoa abriria o caso dessa conversa? As travas da rota: a venda nas
    lojas dela (sem venda, só o escopo irrestrito) e `liberado`."""
    no_escopo = scope.unrestricted or (
        caso.garantia_id is not None and loja in scope.bling_store_ids
    )
    return no_escopo and liberado(caso, conversa)


def _visivel(user: User, so_da_equipe: bool = False):
    """A trava de cada e-mail, em SQL (antes de decifrar). Pede o LEFT JOIN da
    meta e do índice."""
    m = MailMessageMeta
    conds = [
        administracao.filtro_mensagem(user, MailMessage.id),
        func.coalesce(m.estado, "") != ESTADO_DUPLICADO,
    ]
    # A IA do Gerentão é administrador, mas lê o e-mail pela régua da equipe.
    if so_da_equipe or user.role != UserRole.ADMIN or user.e_gerente_openbot:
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


def _ids(user: User, so_da_equipe: bool = False):
    """SELECT dos ids visíveis, com a meta e o índice à mão para filtrar."""
    return (
        select(MailMessage.id)
        .outerjoin(MailMessageMeta, MailMessageMeta.message_id == MailMessage.id)
        .outerjoin(MailCaixaIndice, MailCaixaIndice.message_id == MailMessage.id)
        .where(_visivel(user, so_da_equipe))
    )


# ── Onde procurar ──────────────────────────────────────────────────────────


async def _buscar(session: AsyncSession, caso: GarantiaSac, user: User, ve_cpf: bool) -> _Busca:
    cliente = await email_do_cliente(session, caso)
    conversas = await _conversas(session, caso, cliente, user)
    ids = {c.id for c in conversas}
    final = await _juntado_em(session, caso)
    juntado = final if final is not None and final.id not in ids else None
    return _Busca(
        caso=caso,
        cliente=cliente,
        conversas=ids,
        juntado_em=juntado,
        enderecos={cliente}.union(*(ponte.clientes_da_conversa(c) for c in conversas)) - {""},
        nossos=await _enderecos_nossos(session),
        formularios=await _formularios(session, caso, ids | ({juntado.id} if juntado else set())),
        ve_cpf=ve_cpf,
    )


async def _juntado_em(session: AsyncSession, caso: GarantiaSac) -> AtendimentoConversa | None:
    """O chamado que ficou com os e-mails deste caso, quando a equipe o agrupou em outro."""
    conversa = await session.get(AtendimentoConversa, caso.conversa_id)
    if conversa is None:
        return None
    final = await ponte.conversa_final(session, conversa)
    return final if final.id != conversa.id else None


def _nas_conversas(busca: _Busca):
    """Os e-mails das conversas que a pessoa abre. Do chamado que ela não abriria e que ficou com
    os e-mails deste caso, só os do próprio caso: o formulário e, se ninguém mais escreveu no
    protocolo (ou a pessoa já decidiu o caso), os que trazem o protocolo dele."""
    m, caso, outro = MailMessageMeta, busca.caso, busca.juntado_em
    nelas = m.conversa_id.in_(busca.conversas)
    if outro is None:
        return nelas
    dele = [m.mensagem_id == caso.mensagem_id] if caso.mensagem_id is not None else []
    if caso.protocolo and liberado(caso, outro):
        dele.append(m.protocolo == caso.protocolo)
    return or_(nelas, and_(m.conversa_id == outro.id, or_(false(), *dele)))


async def _conversas(
    session: AsyncSession, caso: GarantiaSac, cliente: str, user: User
) -> list[AtendimentoConversa]:
    """(a) e (b): a conversa do formulário e as outras do cliente. A que tem
    outro caso do SAC só entra se a pessoa abriria esse caso: por aqui ela leria
    os e-mails que a rota dele recusa (também pela lixeira do DaVinci)."""
    c, outro = AtendimentoConversa, GarantiaSac
    quais = [c.id == caso.conversa_id]
    if cliente:
        quais += [
            c.comprador_id == cliente,
            c.dados[ponte.CHAVE]["clientes"].contains([cliente]),
        ]
    linhas = await session.execute(
        select(c, outro, Garantia.loja)
        .outerjoin(outro, outro.conversa_id == c.id)
        .outerjoin(Garantia, Garantia.id == outro.garantia_id)
        .where(
            or_(*quais),
            or_(
                c.id == caso.conversa_id,
                outro.id.is_(None),
                administracao.filtro_conversa(user, c),
            ),
        )
    )
    scope = await escopo_do_atendimento(session, user)
    return [
        conversa
        for conversa, sac, loja in linhas.all()
        if sac is None or sac.id == caso.id or _abriria(scope, conversa, sac, loja)
    ]


async def _formularios(
    session: AsyncSession, caso: GarantiaSac, conversas: set[UUID]
) -> dict[UUID, bool]:
    """Os e-mails de formulário do SAC nas conversas do cliente: True no deste caso,
    False no de outro. Um por caso, ou mais se a ponte leu a cópia de outra caixa. A ligação
    é só a mensagem: o Agrupar da Caixa leva o e-mail para outra conversa e a do caso fica."""
    m = MailMessageMeta
    linhas = await session.execute(
        select(m.message_id, GarantiaSac.id)
        .join(GarantiaSac, GarantiaSac.mensagem_id == m.mensagem_id)
        .where(m.conversa_id.in_(conversas))
    )
    return {message_id: sac_id == caso.id for message_id, sac_id in linhas}


async def _das_conversas(
    session: AsyncSession, busca: _Busca, user: User, so_da_equipe: bool
) -> list[UUID]:
    """Os e-mails dessas conversas, os mais novos primeiro."""
    q = (
        _ids(user, so_da_equipe)
        .where(_nas_conversas(busca))
        .order_by(MailMessage.received_at.desc(), MailMessage.id.desc())
        .limit(ITENS_MAX)
    )
    return list(await session.scalars(q))


def _fora_de_conversa(caso: GarantiaSac):
    """(c): o e-mail sem conversa, de um dia antes do formulário para cá."""
    return and_(
        MailMessageMeta.conversa_id.is_(None),
        MailMessage.received_at >= caso.recebido_em - SEM_CONVERSA_ANTES,
    )


async def _sem_conversa(
    session: AsyncSession, caso: GarantiaSac, user: User, so_da_equipe: bool
) -> list[UUID]:
    """(c): os candidatos sem conversa, na ordem de leitura — os enviados
    primeiro e, em cada grupo, do mais novo para o mais antigo."""
    q = (
        _ids(user, so_da_equipe)
        .where(_fora_de_conversa(caso))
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


async def _anexos(
    session: AsyncSession, caso: GarantiaSac, ids: Iterable[UUID]
) -> dict[UUID, list[AnexoDoEmail]]:
    """Os arquivos desses e-mails, sem o conteúdo, numa consulta só."""
    a = MailAttachment
    ids = list(ids)
    if not ids:
        return {}
    saida: dict[UUID, list[AnexoDoEmail]] = {}
    linhas = await session.execute(
        select(a.id, a.message_id, a.size, a.metadata_enc)
        .where(a.message_id.in_(ids))
        .order_by(a.id)
    )
    for x in linhas:
        try:
            info = decrypt_json(x.metadata_enc)
        except Exception as e:  # noqa: BLE001 — um anexo estragado não para a lista
            logger.warning("garantia_emails_anexo_ilegivel", id=str(x.id), err=type(e).__name__)
            info = {}
        saida.setdefault(x.message_id, []).append(
            AnexoDoEmail(
                id=str(x.id),
                nome=info.get("filename"),
                tipo=info.get("content_type"),
                tamanho=x.size,
                url=f"/api/garantias/sac/{caso.id}/anexos/{x.id}",
            )
        )
    return saida


# ── Um e-mail ──────────────────────────────────────────────────────────────


def _abrir(message: MailMessage) -> ponte.Email | None:
    """O e-mail decifrado; None no que não abre (um estragado não para a lista)."""
    try:
        return ponte.decifrar(message)
    except Exception as e:  # noqa: BLE001
        logger.warning("garantia_emails_ilegivel", message_id=str(message.id), err=type(e).__name__)
        return None


def _do_caso(message: MailMessage, email: ponte.Email | None, busca: _Busca) -> _Achado | None:
    """O e-mail sem conversa é deste cliente? O protocolo no assunto ou o
    endereço dele em De, Para, Cc ou Reply-To."""
    if email is None:
        return None
    no_assunto = pedido.protocolo(email.assunto)
    if no_assunto is not None and no_assunto.numero == busca.caso.protocolo:
        return _pronto(message, email, busca, na_conversa=False)
    if busca.cliente and busca.cliente in {email.de, *email.para, *email.cc, *email.reply_to}:
        return _pronto(message, email, busca, na_conversa=False)
    return None


def _da_conversa(message: MailMessage, email: ponte.Email | None, busca: _Busca) -> _Achado:
    """O e-mail de uma conversa do cliente: o que não abre continua na lista,
    sem nada dele (como nas Caixas da aba E-mail)."""
    do_formulario = busca.formularios.get(message.id)
    if email is not None:
        try:
            return _pronto(message, email, busca, na_conversa=True, do_formulario=do_formulario)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "garantia_emails_ilegivel", message_id=str(message.id), err=type(e).__name__
            )
    item = _item(message, None, None, ILEGIVEL, indice.NOME_ILEGIVEL)
    item = replace(item, formulario=bool(do_formulario))
    return _Achado(item=item, mid=None, na_conversa=True)


def _pronto(
    message: MailMessage,
    email: ponte.Email,
    busca: _Busca,
    *,
    na_conversa: bool,
    do_formulario: bool | None = None,
) -> _Achado:
    """`do_formulario`: True no do caso, False no de outro caso, None nos outros e-mails."""
    inteiro = texto.legivel(email.texto)
    assunto, _texto, _links = barra_lojas.texto_da_caixa(email.assunto, inteiro)
    if not busca.ve_cpf:
        assunto = _sem_cpf(assunto, busca)
    pasta = indice.nome_da_pasta(pastas.do_conteudo(email.conteudo))
    item = _item(message, email.de or None, email.de_nome or None, assunto, pasta)
    if do_formulario is False or (do_formulario is None and _e_formulario(inteiro)):
        item = replace(item, texto=OUTRO_FORMULARIO)
    elif not do_formulario:
        # O mesmo texto da mensagem na Caixa: sem a citação, protegido e cortado.
        novo = _proteger(email, texto.sem_citacao(inteiro), busca)
        item = replace(
            item,
            texto=ponte._texto_da_mensagem(novo, email),  # noqa: SLF001
            terceiro=_terceiro(message, email, inteiro, busca),
        )
    return _Achado(
        item=replace(item, formulario=bool(do_formulario)),
        mid=ponte.hash_mid(email.conteudo.get("message_id")),
        na_conversa=na_conversa,
        endereco_dele=_endereco_dele(message, email, busca),
        para=frozenset([*email.recebeu, *email.para, *email.cc]),
    )


def _proteger(email: ponte.Email, corpo: str, busca: _Busca) -> codigos.Protegido:
    """O corpo que a tela mostra: protegido como na Caixa e, para quem não vê o CPF, sem ele."""
    protegido = codigos.proteger(email.assunto, corpo)
    if busca.ve_cpf:
        return protegido
    return replace(protegido, texto=_sem_cpf(protegido.texto, busca))


# O CPF de 3 em 3 sai antes do de pontuação solta: este, começando num número vizinho ("nº 10
# 529.982.247-25"), passaria por cima dele.
_CPF_EM_GRUPOS = re.compile(r"(?<!\d)(?:\d{3}[ \xa0./()\u2010-\u2015\u2212-]{0,3}){3}\d{2}(?!\d)")
_CPF_PONTUADO = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")


def _sem_cpf(corpo: str, busca: _Busca) -> str:
    """Para quem não tem `garantias_cpf`: o formulário citado sem o bloco do comprador e cada CPF
    como no resto do painel (***.982.247-**). Os outros números ficam."""
    do_formulario = svc.so_digitos(busca.campo("cpf"))

    def mascarar(m: re.Match[str]) -> str:
        numero = svc.so_digitos(m.group(0))
        e_cpf = (
            numero == do_formulario
            or svc.cpf_valido(numero)
            or _CPF_PONTUADO.fullmatch(m.group(0)) is not None
        )
        return (svc.mascarar_cpf(numero) or "") if e_cpf else m.group(0)

    corpo = garantia_sac_pdf.sem_comprador(corpo)
    for padrao in (_CPF_EM_GRUPOS, garantia_sac_pdf.CPF_SOLTO):
        corpo = padrao.sub(mascarar, corpo)
    return corpo


def _terceiro(message: MailMessage, email: ponte.Email, inteiro: str, busca: _Busca) -> str | None:
    """O endereço da outra pessoa, no e-mail que não é do cliente nem foi para ele: o técnico, um
    recado interno com o protocolo no assunto. None na dúvida: o formulário não diz o e-mail do
    cliente, falta o endereço ou o nome da outra pessoa, ou quem escreve tem o primeiro nome do
    cliente (ele, de outro endereço)."""
    if not busca.cliente or busca.enderecos & {email.de, *email.recebeu, *email.reply_to}:
        return None
    if message.direction == ENVIADO:
        return next(iter([*email.para, *email.cc]), None)
    if _e_nosso(email.de, busca):
        # O formulário do site chega de sac@ para sac@: o cliente está no "E-mail:" do corpo.
        contato = enderecos.email_do_formulario(inteiro, busca.nossos)
        return None if contato in busca.enderecos else email.de or None
    return email.de or None if _tem_o_nome_dele(email, busca) is False else None


def _tem_o_nome_dele(email: ponte.Email, busca: _Busca) -> bool | None:
    """Quem escreve tem o primeiro nome do cliente ("maria_n" também)? None = falta o nome."""
    primeiro = next((p for p in re.split(r"[\W\d_]+", email.de_nome or "") if p), "")
    return enderecos.mesmo_nome(primeiro, svc.nome_sem_apelido(busca.campo("nome")))


def _endereco_dele(message: MailMessage, email: ponte.Email, busca: _Busca) -> str:
    """O De do recebido, quando é o cliente de outro endereço: tem o nome dele ou, sem nome, nada no
    e-mail diz que é outra pessoa escrevendo com ele em cópia."""
    if message.direction == ENVIADO or _e_nosso(email.de, busca):
        return ""
    tem = _tem_o_nome_dele(email, busca)
    if tem is None:
        tem = not busca.enderecos & {*email.recebeu, *email.reply_to}
    return email.de or "" if tem else ""


def _e_nosso(endereco: str, busca: _Busca) -> bool:
    return endereco in busca.nossos or enderecos.e_aviso(endereco)


def _sem_terceiro_que_e_ele(achados: list[_Achado]) -> list[EmailDoCliente]:
    """A resposta para outro endereço do cliente (ele escreveu de lá) não é para outra pessoa."""
    dele = {a.endereco_dele for a in achados} - {""}
    return [
        replace(a.item, terceiro=None) if a.item.direcao == ENVIADO and a.para & dele else a.item
        for a in achados
    ]


def _e_formulario(corpo: str) -> bool:
    """O corpo abre com o cabeçalho do formulário do SAC: o que ainda não virou caso (o
    robô não passou) e a cópia sem conversa. Só no começo: quem cita a frase segue lido."""
    return corpo.lstrip().startswith(garantia_sac.MARCA_DO_FORMULARIO)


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


def _sem_repetir(achados: list[_Achado]) -> list[_Achado]:
    """O mesmo e-mail (o mesmo Message-ID) entra uma vez. A ponte só marca como
    duplicado o que leva à equipe: a cópia de um e-mail sem conversa, em outra
    caixa ou pasta, chega até aqui. Fica o do formulário; senão, a da conversa;
    senão, a enviada."""
    unicos: dict[str, _Achado] = {}
    soltos: list[_Achado] = []
    for a in achados:
        if a.mid is None:
            soltos.append(a)
            continue
        outro = unicos.get(a.mid)
        if outro is None or _preferencia(a) > _preferencia(outro):
            unicos[a.mid] = a
    return [*soltos, *unicos.values()]


def _preferencia(a: _Achado) -> tuple[bool, bool, bool]:
    return a.item.formulario, a.na_conversa, a.item.direcao == ENVIADO
