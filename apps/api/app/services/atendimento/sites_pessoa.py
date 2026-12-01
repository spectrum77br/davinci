"""Atendimento › Sites para quem NÃO é admin (01/12/2026).

O dono, 01/12/2026: o "cairo sa" (role user) precisa ver no Atendimento a área
Sites — o CHAT do carrinho dos sites e os e-mails/chamados dos 4 sites
(Charlots, Uranyx, 7buyers, Makisa) nas caixas SAC e Laudo, NUNCA a Admin (tem
e-mail interno: renovação, avisos de API) — e RESPONDER o SAC/Laudo. A
permissão é `atendimento_sites` (view vê, edit responde: `acesso.ve_sites`,
`acesso.responde_sites`); o escopo marca as caixas em `TeamScope.sites_caixas`
(`escopo.escopo_do_atendimento`).

Aqui fica a régua do CHAMADO DE E-MAIL do site (a conversa da ponte com
plataforma `site`, canal `email`, sem integração, canal nem ficha) — a MESMA em
Python e em SQL, para a lista, a contagem e o "abrir por id" nunca discordarem.

REVISÃO 01/12/2026 (a caixa do chamado NÃO é a do último e-mail): o
`dados.mail.alias` da conversa é TROCADO a cada e-mail recebido
(`ponte.gravar_na_conversa`; fora de `_FIXOS_DO_CHAMADO`) — um chamado que
nasceu no admin@ (o Atacado, o "Fale com a gente") e depois recebeu um e-mail
no sac@ com o mesmo protocolo passaria INTEIRO para o SAC, e quem não é admin
leria a linha do tempo do admin@ (as mensagens, os cartões, os anexos, a
citação). E o contrário: o SAC que recebeu um e-mail no admin@ sumia. A régua
agora é PELOS E-MAILS, falha fechada:

  • a caixa de UM e-mail = `barra_lojas.caixa_do_site(meta.alias_recebido,
    meta.tipo_caixa)` — o laudo pelo tipo; sac@ = SAC; o resto (e sem o
    endereço que recebeu) = Admin;
  • o chamado entra para quem não é admin só se TODO e-mail RECEBIDO dele
    está nas caixas da pessoa (e há pelo menos um) — UM e-mail da Admin tira
    o chamado inteiro (fica com o admin); e só das marcas dos 4 sites
    (`MARCAS_DOS_SITES`: o sac@ de qualquer outra marca também vira chamado
    de site, `rotear._rota_do_site`, e não é da área Sites).

Os e-mails da conversa só existem no banco: a régua é SQL
(`chamado_nas_caixas_sql`, dentro de `_clausula_escopo`) e o "abrir por id"
pergunta ao banco (`chamado_nas_caixas`, async). O `_conversa_no_escopo` puro
das rotas NÃO libera o chamado do site (falha fechada): quem precisa dele usa
o `_conversa_visivel` (async) do router.

E a régua da RESPOSTA de quem não é admin (`recusa_da_resposta`, pura: a
permissão de editar, a marca e o e-mail respondido numa caixa permitida;
`recusa_da_resposta_na_fila`, async: e o chamado inteiro nas caixas). A fila
da Central confere de novo na hora do Mac enviar (`job_do_site_liberado`, em
`mail_central.lease`): quem responde o SAC/Laudo pelo site não precisa ser
leitor da caixa do Tuta nem ter `atendimento_email_operacao` — e nada disso
abre a caixa Admin nem a pasta inteira do site.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import AtendimentoConversa, MailMessage, User, UserRole
from app.models.mail_atendimento import MailMessageMeta
from app.services.atendimento import acesso
from app.services.atendimento.constantes import CANAL_EMAIL, PLATAFORMA_SITE
from app.services.mail_atendimento import barra_lojas
from app.services.mail_atendimento.constantes import (
    MARCAS_DOS_SITES_DO_ATENDIMENTO,
    MARCAS_SO_EMAIL,
)

_CHAVE_MAIL = "mail"

# As marcas (`dados.mail.marca`) dos 4 sites da área Sites: Uranyx e Charlots
# (as de carrinho) e Makisa/7buyers (só de e-mail — hoje nunca viram chamado,
# `rotear._marcas_do_local`; ficam aqui para o dia em que virarem).
MARCAS_DOS_SITES: frozenset[str] = MARCAS_DOS_SITES_DO_ATENDIMENTO | MARCAS_SO_EMAIL

MOTIVO_SO_VE = (
    "Atendimento › Sites: você vê o SAC/Laudo dos sites, mas responder pede a "
    "permissão de editar (Permissões › Atendimento › Sites)."
)
MOTIVO_CAIXA_ADMIN = "Este e-mail é da caixa Admin do site: só administrador responde por aqui."
MOTIVO_FORA_DOS_SITES = "Este chamado não é de um dos 4 sites: só administrador responde por aqui."


def e_email_do_site(c: AtendimentoConversa) -> bool:
    """A conversa tem a forma do chamado de e-mail do site (a da ponte, sem loja)? PURA."""
    return c.plataforma == PLATAFORMA_SITE and c.canal == CANAL_EMAIL and c.integration_id is None


def marca_do_chamado(c: AtendimentoConversa) -> str | None:
    mail = (c.dados or {}).get(_CHAVE_MAIL) or {}
    marca = mail.get("marca") if isinstance(mail, dict) else None
    return marca if isinstance(marca, str) else None


def e_chamado_dos_sites(c: AtendimentoConversa) -> bool:
    """O chamado de e-mail de um dos 4 sites (a forma + a marca)? PURA — a caixa
    dos e-mails dele só o banco diz (`chamado_nas_caixas`)."""
    return e_email_do_site(c) and marca_do_chamado(c) in MARCAS_DOS_SITES


def caixa_do_email(meta) -> str:
    """A caixa do site de UM e-mail (a meta da ponte). Sem o endereço que recebeu, Admin."""
    return barra_lojas.caixa_do_site(meta.alias_recebido, meta.tipo_caixa)


def chamado_nas_caixas_sql(c, coluna_integracao, caixas: Iterable[str]):
    """O chamado de e-mail dos sites com TODO e-mail recebido numa das `caixas` (e
    pelo menos um) — só para a tabela das CONVERSAS (`c`: a classe ou um `aliased`
    dela, e a coluna `integration_id` dela). Os e-mails num `aliased` próprio: a
    consulta de fora pode já ter a meta e o e-mail no FROM (a caixa do site)."""
    caixas = sorted(frozenset(caixas))
    m, mm = aliased(MailMessageMeta), aliased(MailMessage)
    caixa = barra_lojas.caixa_do_site_sql(m.alias_recebido, m.tipo_caixa)

    def recebidos(*cond):
        return (
            select(m.message_id)
            .join(mm, mm.id == m.message_id)
            .where(m.conversa_id == c.id, mm.direction != "sent", *cond)
            .correlate_except(m, mm)
        )

    return and_(
        coluna_integracao.is_(None),
        c.plataforma == PLATAFORMA_SITE,
        c.canal == CANAL_EMAIL,
        c.dados[_CHAVE_MAIL]["marca"].astext.in_(sorted(MARCAS_DOS_SITES)),
        exists(recebidos(caixa.in_(caixas))),
        ~exists(recebidos(caixa.not_in(caixas))),
    )


async def chamado_nas_caixas(
    session: AsyncSession, c: AtendimentoConversa, caixas: Iterable[str]
) -> bool:
    """O mesmo, para UMA conversa (o "abrir por id"): pergunta ao banco."""
    caixas = frozenset(caixas)
    if not caixas or not e_chamado_dos_sites(c):
        return False
    t = AtendimentoConversa
    achado = await session.scalar(
        select(t.id).where(t.id == c.id, chamado_nas_caixas_sql(t, t.integration_id, caixas))
    )
    return achado is not None


def recusa_da_resposta(user: User, conversa: AtendimentoConversa, meta=None) -> str | None:
    """Por que quem NÃO é admin não responde/mexe neste chamado do site (None = pode). PURA.

    Fora do chamado de e-mail do site, nada a dizer (as outras travas valem).
    `meta`: o e-mail que vai ser respondido (quando já se sabe qual). A régua do
    chamado INTEIRO (nenhum e-mail da Admin) é do banco: o escopo da rota
    (`_conversa_ou_404`) e `recusa_da_resposta_na_fila`."""
    if not e_email_do_site(conversa) or user.role == UserRole.ADMIN:
        return None
    if not acesso.responde_sites(user):
        return MOTIVO_SO_VE
    if marca_do_chamado(conversa) not in MARCAS_DOS_SITES:
        return MOTIVO_FORA_DOS_SITES
    if meta is not None and caixa_do_email(meta) not in acesso.CAIXAS_DOS_SITES_FORA_DO_ADMIN:
        return MOTIVO_CAIXA_ADMIN
    return None


async def recusa_da_resposta_na_fila(
    session: AsyncSession, user: User, conversa: AtendimentoConversa, meta=None
) -> str | None:
    """`recusa_da_resposta` + o chamado inteiro nas caixas permitidas (o banco): a
    trava do envio (`responder.enfileirar_resposta`) e do Mac (`job_do_site_liberado`)."""
    motivo = recusa_da_resposta(user, conversa, meta)
    if motivo is not None or not e_email_do_site(conversa) or user.role == UserRole.ADMIN:
        return motivo
    if not await chamado_nas_caixas(session, conversa, acesso.CAIXAS_DOS_SITES_FORA_DO_ADMIN):
        return MOTIVO_CAIXA_ADMIN
    return None


async def job_do_site_liberado(session: AsyncSession, job, author: User) -> bool:
    """A resposta na fila da Central é de um chamado SAC/Laudo de site que o autor
    (não admin, com `atendimento_sites` editar) ainda pode responder? A conferência
    do Mac na hora de enviar (`mail_central.lease`), além da de sempre (dono,
    admin ou leitor com `atendimento_email_operacao`): a conversa ligada ao job
    (`mail_outbox_meta.conversa_id`), o e-mail respondido nela, o chamado inteiro
    sem e-mail da Admin e as caixas."""
    from app.models.mail_atendimento import MailOutboxMeta

    if author.role == UserRole.ADMIN or job.message_id is None:
        return False
    liga = await session.get(MailOutboxMeta, job.id)
    if liga is None or liga.conversa_id is None:
        return False
    conversa = await session.get(AtendimentoConversa, liga.conversa_id)
    meta = await session.get(MailMessageMeta, job.message_id)
    if conversa is None or meta is None or meta.conversa_id != conversa.id:
        return False
    if not e_chamado_dos_sites(conversa):
        return False
    return await recusa_da_resposta_na_fila(session, author, conversa, meta) is None
