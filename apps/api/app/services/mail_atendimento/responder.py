"""A RESPOSTA de e-mail pela CONVERSA do /atendimento — saindo pela fila DELA (RF5/RF6).

    pessoa clica Enviar → `enviar.enviar_resposta` (o caminho ÚNICO) vê que a
    conversa é da ponte (`ponte.e_conversa_da_ponte`) e vem para cá, ANTES de
    qualquer adaptador de marketplace (nunca o SMTP da Amazon):

1. TRAVAS (`EnvioRecusado`, nada entra na fila), na ordem da explicação:
     envio_desligado        — o freio geral do .env (ATENDIMENTO_ENVIO_ATIVO);
     auto_desligado         — a IA nunca responde e-mail;
     conversa_bloqueada, sem_email;
     remetente_suspeito, email_historico (pasta vendas), resposta_pela_amazon
     (a Amazon continua pelo Gmail), encaminhado;
     sem_alias              — nenhum endereço da caixa recebeu (nunca cai no
                              principal: a resposta sai PELO ENDEREÇO QUE RECEBEU);
     so_endereco_principal  — numa caixa `empresa`, só o endereço PRINCIPAL (o
                              login da conta do Tuta) recebeu: ele nunca vai
                              para o cliente — responder pelo Tuta;
     sem_destinatario, para_e_nosso;
     caixa_sem_envio / mac_desconectado — as chaves da Central (o admin liga
                              o envio da caixa; a entrega requer sinal recente do Mac);
     envio_pausado, fora_da_lista_de_teste, teto_da_hora, teto_do_dia,
     teto_da_conta          — numa caixa `empresa`, a pausa, o modo teste e os
                              tetos (`caixa.trava_de_envio`), NA HORA DE ENFILEIRAR;
     remetente_nao_responde — "não responder"/aviso: CONFIRMÁVEL ("enviar
                              mesmo assim", decisão padrão de 08/10/2026);
     ja_respondido_pela_caixa — o MESMO e-mail já tem resposta pela caixa crua
                              da Central (E-mail › Caixas): CONFIRMÁVEL;
     e as de sempre: texto_invalido, envio_repetido, conversa_mudou,
     envio_em_andamento.
2. A RESPOSTA: De = o endereço da caixa que RECEBEU (no site, desde
   27/10/2026, também: o SAC como sac@, o Admin como admin@ — `de_do_site`;
   sem ele, o do TIPO do chamado na marca, `marca_emails`);
   Para = o que a Central calcula (Reply-To, senão o remetente; nunca um
   endereço nosso) — no formulário do site (DE sac@ PARA sac@) o cliente
   lido do corpo, no SERVIDOR; Assunto = "Re: " + o original (+ o
   [protocolo] no site); Texto = o da pessoa + a assinatura da loja/marca +
   a citação curta ("Em DD/MM/AAAA HH:MM, Fulano escreveu:"), com o texto
   citado já protegido (links de acesso e códigos fora). No SITE (28/10/2026,
   "se for respondido o email pelo proprio davinci deve ser colocado o rodape
   de assinatura"), a assinatura é a de Cadastros › E-mails — a MESMA função
   (`app.services.assinatura_email`), da caixa que envia (sac@ → SAC, o resto
   → Admin) — e a resposta leva também o HTML (logo e cores; `html` do job da
   fila, que o conector usa no lugar do texto). Fora do site, só o texto.
3. A mensagem nasce `enviando` e é COMMITADA junto do job da fila DELA
   (`mail_central.queue_reply`, request_id = o id da mensagem: o mesmo
   clique repetido nunca vira 2 envios; a Central só deixa 1 resposta viva
   por e-mail) e da ligação `mail_outbox_meta`. Quem envia é o Mac (lease,
   recibo); o worker da ponte passa o status do job para a mensagem
   (`ponte.sincronizar_envios`): enviada, falhou ou revisar.

Texto (do cliente e o nosso) nunca vai para o log: só ids, estados e códigos.
"""

from __future__ import annotations

import base64
import html
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import is_unique_violation
from app.models import (
    AtendimentoConversa,
    AtendimentoMensagem,
    Integration,
    MailMailbox,
    MailMessage,
    MailOutbox,
    Marca,
    MarcaEmail,
    MarcaEmailTipo,
    User,
)
from app.models.mail_atendimento import MailMessageMeta, MailOutboxMeta
from app.schemas.mail import ReplyIn
from app.security.cipher import decrypt_json
from app.services import assinatura_email, mail_central
from app.services.atendimento import gravar, lojas
from app.services.atendimento.constantes import (
    AUTOR_LOJA,
    AUTOR_SISTEMA,
    CONVERSA_BLOQUEADA,
    MSG_ENVIANDO,
    ORIGEM_HUMANO,
    ORIGEM_IA,
)
from app.services.mail_atendimento import caixa as config_caixa
from app.services.mail_atendimento import codigos, enderecos, ponte, texto
from app.services.mail_atendimento.constantes import (
    ASSINATURA_LOJA,
    CAIXA_DO_SITE_ADMIN,
    CAIXA_DO_SITE_SAC,
    CITACAO_MAX_CARACTERES,
    CITACAO_MAX_LINHAS,
    ESTADO_GRAVADO,
    ESTADO_SEM_VINCULO,
    FINALIDADE_VENDAS,
    JOBS_VIVOS,
    LINK_TUTA,
    PLATAFORMA_SITE,
    REMETENTE_NOSSO,
    RESPOSTA_MAX_CARACTERES,
    SEM_LOJA_ENCAMINHADO,
    TIPO_LAUDO,
)

logger = structlog.get_logger()

_SP = ZoneInfo("America/Sao_Paulo")

# Códigos de recusa próprios do e-mail (os outros são os de `enviar`).
RECUSA_SEM_EMAIL = "sem_email"
RECUSA_SUSPEITO = "remetente_suspeito"
RECUSA_HISTORICO = "email_historico"
RECUSA_AMAZON = "resposta_pela_amazon"
RECUSA_ENCAMINHADO = "encaminhado"
RECUSA_SEM_ALIAS = "sem_alias"
RECUSA_SEM_DESTINATARIO = "sem_destinatario"
RECUSA_PARA_NOSSO = "para_e_nosso"
RECUSA_CAIXA_SEM_ENVIO = "caixa_sem_envio"
RECUSA_MAC_DESCONECTADO = "mac_desconectado"
RECUSA_PAUSADO = "envio_pausado"
RECUSA_FORA_DO_TESTE = "fora_da_lista_de_teste"
RECUSA_TETO_HORA = "teto_da_hora"
RECUSA_TETO_DIA = "teto_do_dia"
RECUSA_TETO_CONTA = "teto_da_conta"
RECUSA_NAO_RESPONDE = "remetente_nao_responde"
RECUSA_SO_PRINCIPAL = "so_endereco_principal"
RECUSA_JA_RESPONDIDO = "ja_respondido_pela_caixa"
RECUSA_PARA_FORA_DO_CHAMADO = "para_fora_do_chamado"
# As recusas que a pessoa pode passar por cima confirmando ("enviar mesmo
# assim" — o `confirmar_nao_responde` do corpo vale para todas).
CONFIRMAVEIS = frozenset({RECUSA_NAO_RESPONDE, RECUSA_JA_RESPONDIDO, RECUSA_PARA_FORA_DO_CHAMADO})

MOTIVO_IA = "A IA não envia e-mail: a resposta é sempre de uma pessoa."
MOTIVO_SEM_EMAIL = "Não há e-mail para responder nesta conversa."
MOTIVO_SUSPEITO = (
    "Remetente pode ser falso: a resposta está bloqueada. Confira no Tuta antes de qualquer coisa."
)
MOTIVO_HISTORICO = (
    "E-mail de vendas (histórico da plataforma): não é para responder. Use o canal da plataforma."
)
MOTIVO_AMAZON = (
    "E-mail da Amazon: responda pela conversa da Amazon (pelo Gmail, o caminho de hoje), "
    "não pelo Tuta."
)
MOTIVO_ENCAMINHADO = (
    "Chegou encaminhado de um endereço que não é da caixa: a resposta fica bloqueada até decisão."
)
MOTIVO_SEM_ALIAS = (
    "Nenhum endereço da caixa recebeu este e-mail: não há de onde responder (a resposta nunca "
    "sai pelo endereço principal no lugar do que recebeu)."
)
MOTIVO_SO_PRINCIPAL = (
    "Este e-mail chegou só no endereço PRINCIPAL da conta do Tuta (o de login): ele nunca "
    "aparece para o cliente. Responda pelo Tuta, por um alias."
)
MOTIVO_JA_RESPONDIDO = (
    "Este e-mail já tem resposta pela caixa da Central de e-mail ({quando}, {status}). "
    'Confira antes de responder de novo — ou confirme "enviar mesmo assim".'
)
_STATUS_DA_CRUA = {
    "sent": "saiu",
    "queued": "na fila do Mac",
    "leased": "saindo pelo Mac",
    "uncertain": "pode ter saído",
}
MOTIVO_SEM_DESTINATARIO = "Não há para quem responder (sem remetente nem Reply-To válido)."
MOTIVO_PARA_NOSSO = (
    "A resposta iria para um endereço NOSSO. No formulário do site, o e-mail do cliente "
    "não foi achado no corpo: responda pelo Tuta."
)
MOTIVO_CAIXA_SEM_ENVIO = (
    "O envio desta caixa está desligado na Central de e-mail (o admin liga em E-mail › Caixas)."
)
MOTIVO_MAC_DESCONECTADO = (
    "O Mac desta caixa ainda não confirmou a conexão ou está configurado apenas para leitura."
)
AVISO_AGUARDANDO_PONTE = (
    "A ponte do Tuta está temporariamente indisponível. Você pode deixar a resposta na fila. "
    "Ela poderá ser enviada se a ponte voltar em até 2 horas."
)
MOTIVO_TRAVA = {
    "sending_paused": (RECUSA_PAUSADO, "O envio desta caixa está pausado."),
    "test_mode_recipient": (
        RECUSA_FORA_DO_TESTE,
        "Modo de teste: a resposta só sai para os endereços de teste desta caixa. Este "
        "destinatário não está na lista.",
    ),
    "hourly_limit": (RECUSA_TETO_HORA, "Teto de respostas da hora desta caixa atingido."),
    "daily_limit": (RECUSA_TETO_DIA, "Teto de respostas do dia desta caixa atingido."),
    "account_hourly_limit": (
        RECUSA_TETO_CONTA,
        "A conta do Tuta chegou ao teto de envios da hora (somando tudo).",
    ),
}
MOTIVO_NAO_RESPONDE = (
    'A resposta iria para um endereço "não responder"/aviso da plataforma ({endereco}): '
    'provavelmente ninguém lê. Use o canal da plataforma — ou confirme "enviar mesmo assim".'
)
MOTIVO_PARA_FORA_DO_CHAMADO = (
    "A resposta iria para {para}, que não é o e-mail da cliente deste chamado ({cliente}). "
    'Confira se é a mesma pessoa — ou confirme "enviar mesmo assim".'
)
MOTIVO_TEXTO_VAZIO = "A resposta está vazia."
MOTIVO_TEXTO_LONGO = "A resposta passou de {n} caracteres."
MOTIVO_LACUNA = "Há uma lacuna não preenchida no texto ({lacuna})."
_RE_LACUNA = re.compile(r"\{[a-z_]{2,40}\}")

# O código da Central (queue_reply) → a recusa nossa (o que a tela mostra).
_DA_CENTRAL: dict[str, tuple[str, str]] = {
    "sending_disabled": (
        "envio_desligado",
        "O envio pelo DaVinci está desligado (ATENDIMENTO_ENVIO_ATIVO).",
    ),
    "sending_unavailable": (RECUSA_MAC_DESCONECTADO, MOTIVO_MAC_DESCONECTADO),
    "mailbox_sending_disabled": (RECUSA_CAIXA_SEM_ENVIO, MOTIVO_CAIXA_SEM_ENVIO),
    "message_not_replyable": (RECUSA_PARA_NOSSO, MOTIVO_PARA_NOSSO),
    "form_recipient_not_allowed": (RECUSA_PARA_NOSSO, MOTIVO_PARA_NOSSO),
    "sender_not_authorized": (RECUSA_SEM_ALIAS, MOTIVO_SEM_ALIAS),
    "no_receiving_alias": (RECUSA_SEM_ALIAS, MOTIVO_SEM_ALIAS),
    "sender_not_receiving_alias": (RECUSA_SEM_ALIAS, MOTIVO_SEM_ALIAS),
    "main_address_not_allowed": (RECUSA_SO_PRINCIPAL, MOTIVO_SO_PRINCIPAL),
    **MOTIVO_TRAVA,
}


@dataclass
class Bloqueio:
    codigo: str
    texto: str
    confirmavel: bool = False


@dataclass
class Previa:
    """Como a resposta vai sair (a tela mostra antes do Enviar) e as travas de agora."""

    meta: MailMessageMeta | None = None
    message: MailMessage | None = None
    mailbox: MailMailbox | None = None
    cfg: config_caixa.ConfigCaixa | None = None
    de: str | None = None
    para: str | None = None
    formulario: bool = False
    assunto: str = ""
    tag: str | None = None
    assinatura: str = ""
    # A mesma assinatura em HTML (só no site): a resposta sai também em HTML.
    assinatura_html: str = ""
    citacao_cabeca: str = ""
    citacao: str = ""
    bloqueios: list[Bloqueio] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    aguardando_ponte: bool = False
    modo: str = "caixa"
    abrir_no_tuta: str | None = None

    def corpo_texto(self, texto_pessoa: str) -> str:
        partes = [texto_pessoa.strip()]
        if self.assinatura:
            partes.append(self.assinatura)
        if self.citacao_cabeca:
            citado = "\n".join(f"> {linha}" for linha in self.citacao.splitlines())
            partes.append(f"{self.citacao_cabeca}\n{citado}")
        return "\n\n".join(p for p in partes if p)

    def corpo_html(self, texto_pessoa: str) -> str | None:
        """O corpo em HTML (só com a assinatura em HTML, no site): o texto da
        pessoa escapado, a assinatura e a citação. Sem ela: None (o conector
        faz o HTML do texto, como sempre)."""
        if not self.assinatura_html:
            return None
        fonte = (
            "font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:21px;color:#222222;"
        )
        partes = [f'<div style="{fonte}">{_texto_html(texto_pessoa.strip())}</div>']
        partes.append(f'<div style="margin-top:18px;">{self.assinatura_html}</div>')
        if self.citacao_cabeca:
            partes.append(
                f'<div style="{fonte}margin-top:18px;color:#555555;">'
                f"{_texto_html(self.citacao_cabeca)}</div>"
                '<blockquote style="margin:4px 0 0 0;padding:0 0 0 10px;'
                f'border-left:2px solid #cccccc;{fonte}color:#555555;">'
                f"{_texto_html(self.citacao)}</blockquote>"
            )
        return "\n".join(partes)


def _texto_html(texto: str) -> str:
    """Texto → HTML escapado, cada quebra de linha um <br>."""
    linhas = texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "<br>".join(html.escape(linha) for linha in linhas)


# ── O e-mail respondido ───────────────────────────────────────────────────


async def email_a_responder(
    session: AsyncSession, conversa: AtendimentoConversa, mail_message_id: UUID | None = None
) -> tuple[MailMessageMeta, MailMessage] | None:
    """O e-mail que a resposta responde: o pedido, ou o mais novo que não é nosso."""
    q = (
        select(MailMessageMeta, MailMessage)
        .join(MailMessage, MailMessage.id == MailMessageMeta.message_id)
        .where(
            MailMessageMeta.conversa_id == conversa.id,
            MailMessageMeta.estado.in_((ESTADO_GRAVADO, ESTADO_SEM_VINCULO)),
            MailMessage.direction == "inbound",
        )
    )
    if mail_message_id is not None:
        q = q.where(MailMessageMeta.message_id == mail_message_id)
    else:
        q = q.where(
            or_(
                MailMessageMeta.remetente_tipo.is_(None),
                MailMessageMeta.remetente_tipo != REMETENTE_NOSSO,
            )
        ).order_by(MailMessage.received_at.desc())
    linha = (await session.execute(q.limit(1))).first()
    return (linha[0], linha[1]) if linha is not None else None


def assunto_da_resposta(original: str | None, protocolo: str | None) -> str:
    """ "Re: " + o assunto (se ainda não tiver); no site, com o [protocolo] (a prévia)."""
    base = " ".join((original or "").split()) or "Sua mensagem"
    if protocolo and protocolo.upper() not in base.upper():
        base = f"[{protocolo}] {base}"
    if not re.match(r"^\s*(re|res|aw|sv|antw)\s*(\[\d+\])?\s*:", base, re.IGNORECASE):
        base = f"Re: {base}"
    return base[:400]


def citacao(email: ponte.Email) -> tuple[str, str]:
    """(cabeça, linhas citadas) — "Em 08/10/2026 10:15, Fulano <x@y> escreveu:".

    O texto citado já vai PROTEGIDO (links de acesso e códigos fora).
    """
    quando = gravar._utc(email.message.received_at) or datetime.now(UTC)
    quem = email.de_nome or email.de or "o remetente"
    if email.de_nome and email.de:
        quem = f"{email.de_nome} <{email.de}>"
    cabeca = f"Em {quando.astimezone(_SP):%d/%m/%Y %H:%M}, {quem} escreveu:"
    protegido = codigos.proteger("", texto.texto_novo(email.texto)).texto.strip()
    linhas = protegido.splitlines()[:CITACAO_MAX_LINHAS]
    citado = "\n".join(linhas)[:CITACAO_MAX_CARACTERES]
    if len(protegido) > len(citado):
        citado = citado.rstrip() + "\n[…]"
    return cabeca, citado


async def assinatura(
    session: AsyncSession, conversa: AtendimentoConversa, de: str | None = None
) -> tuple[str, str]:
    """(texto, html) da assinatura. Site: a da marca em Cadastros › E-mails
    (`assinatura_email`: a caixa pelo endereço que envia — sac@ → SAC, o resto →
    Admin —, esse endereço, o site e o WhatsApp da marca), em texto e em HTML.
    Loja: o nome dela, só texto."""
    mail = ponte.dados_mail(conversa)
    if conversa.plataforma == PLATAFORMA_SITE:
        slug = mail.get("marca")
        marca = None
        # A marca que assina (`MARCA_DA_ASSINATURA`: a Charlots do chamado é a
        # `charlots-park`, a da assinatura é a `poofy`); sem ela, a do chamado.
        for candidata in dict.fromkeys(
            (assinatura_email.MARCA_DA_ASSINATURA.get(slug or "", slug), slug)
        ):
            if candidata and marca is None:
                marca = (
                    await session.execute(select(Marca).where(Marca.slug == candidata))
                ).scalar_one_or_none()
        if marca is not None:
            tipo = assinatura_email.tipo_do_endereco(de)
            email = de or ""
            fone = assinatura_email.formatar_fone(marca.sac_fone)
            return (
                assinatura_email.montar_texto(marca, tipo, email, fone),
                assinatura_email.montar_html(marca, tipo, email, fone),
            )
        return "Atenciosamente,\n" + (mail.get("marca_nome") or conversa.conta or "Equipe"), ""
    integration = (
        await session.get(Integration, conversa.integration_id) if conversa.integration_id else None
    )
    nome = await lojas.nome_da_loja(session, integration) if integration is not None else ""
    # M-1123: o apelido da Empresas é gravado em minúsculas; o cliente lê "Kia", não "kia",
    # e a sigla da integração fica ("VR", não "Vr").
    nome = lojas.nome_para_o_cliente(nome, integration)
    return ASSINATURA_LOJA.format(loja=nome or conversa.conta or "Equipe"), ""


def de_do_site(alias_recebido: str | None) -> list[str]:
    """Os endereços que respondem o e-mail de SITE recebido por `alias_recebido`, na
    ordem de preferência (PURA). sac@ → ele mesmo; qualquer outro endereço (a
    caixa Admin: admin@, duvidas@, atacado@…) → admin@ do mesmo domínio, depois
    ele mesmo."""
    alias = enderecos.normalizar(alias_recebido)
    if not alias:
        return []
    local, _, dominio = alias.partition("@")
    if local == CAIXA_DO_SITE_SAC or local == CAIXA_DO_SITE_ADMIN or not dominio:
        return [alias]
    return [f"{CAIXA_DO_SITE_ADMIN}@{dominio}", alias]


async def de_alias(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    meta: MailMessageMeta,
    *,
    aliases: set[str],
    recebidos: list[str],
    estrito: bool,
    principal: str | None = None,
) -> str | None:
    """O endereço que envia: o que RECEBEU (RF5) — no site também (27/10/2026).

    Site (o dono, 27/10/2026: "o SAC responde como sac@, o Admin como admin@"):
    a caixa SAC (recebido por sac@) responde pelo sac@ que recebeu; a caixa
    Admin pelo admin@ do MESMO domínio (o e-mail que ainda chegar no
    duvidas@/atacado@ antigo sai como admin@) quando ele é da caixa — e, com o
    remetente estrito, só se também recebeu; senão pelo próprio endereço que
    recebeu (`de_do_site`). Sem o recebido na caixa, o de antes: o da marca em
    `marca_emails` (desde 28/10/2026 só sac@ e admin@: o chamado SAC pelo sac@,
    qualquer outro tipo pelo admin@), nas mesmas condições. Nunca o endereço
    principal no lugar do que recebeu; `principal` (a caixa `empresa`): nem
    quando foi ELE que recebeu (o login da conta do Tuta nunca vai para o cliente).
    """
    aliases = {a for a in aliases if a != principal}
    recebidos = [a for a in recebidos if a != principal]

    def serve(endereco: str | None) -> bool:
        return bool(endereco) and endereco in aliases and (not estrito or endereco in recebidos)

    if conversa.plataforma == PLATAFORMA_SITE:
        for candidato in de_do_site(meta.alias_recebido):
            if serve(candidato):
                return candidato
    if conversa.plataforma == PLATAFORMA_SITE and meta.marca_id is not None:
        tipo = ponte.dados_mail(conversa).get("caixa") or meta.tipo_caixa
        if tipo:
            # O laudo é um SAC (24/11/2026): responde pelo e-mail do SAC da marca.
            cadastro = (
                MarcaEmailTipo.SAC
                if tipo in (MarcaEmailTipo.SAC, TIPO_LAUDO)
                else MarcaEmailTipo.ADMIN
            )
            # A marca do chamado e, depois, a que assina por ela (a Charlots da
            # `charlots-park` tem os e-mails na `poofy` — Cadastros › E-mails).
            marcas = [meta.marca_id]
            assina = assinatura_email.MARCA_DA_ASSINATURA.get(
                ponte.dados_mail(conversa).get("marca") or ""
            )
            if assina:
                outra = await session.scalar(select(Marca.id).where(Marca.slug == assina))
                if outra is not None and outra != meta.marca_id:
                    marcas.append(outra)
            for marca_id in marcas:
                achado = enderecos.normalizar(
                    await session.scalar(
                        select(MarcaEmail.email)
                        .where(MarcaEmail.marca_id == marca_id, MarcaEmail.tipo == cadastro)
                        .limit(1)
                    )
                )
                if achado and achado in aliases and (not estrito or achado in recebidos):
                    return achado
    if meta.alias_recebido and meta.alias_recebido in aliases:
        if not estrito or meta.alias_recebido in recebidos:
            return meta.alias_recebido
    return recebidos[0] if recebidos else None


# ── A prévia e as travas ──────────────────────────────────────────────────


async def previa(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    *,
    mail_message_id: UUID | None = None,
    origem: str = ORIGEM_HUMANO,
) -> Previa:
    """A resposta montada + TODAS as travas de agora (sem o texto). Não grava nada."""
    from app.services.atendimento import enviar

    p = Previa()
    if not get_settings().atendimento_envio_ativo:
        p.bloqueios.append(
            Bloqueio(
                enviar.RECUSA_ENVIO_DESLIGADO,
                "O envio pelo DaVinci está desligado (ATENDIMENTO_ENVIO_ATIVO).",
            )
        )
    if origem == ORIGEM_IA:
        p.bloqueios.append(Bloqueio(enviar.RECUSA_AUTO_DESLIGADO, MOTIVO_IA))
    if conversa.situacao == CONVERSA_BLOQUEADA:
        p.bloqueios.append(
            Bloqueio(
                enviar.RECUSA_CONVERSA_BLOQUEADA,
                conversa.bloqueio_motivo or "A conversa está bloqueada.",
            )
        )
    achado = await email_a_responder(session, conversa, mail_message_id)
    if achado is None:
        p.bloqueios.append(Bloqueio(RECUSA_SEM_EMAIL, MOTIVO_SEM_EMAIL))
        return p
    meta, message = achado
    mailbox = await session.get(MailMailbox, message.mailbox_id)
    if mailbox is None:
        p.bloqueios.append(Bloqueio(RECUSA_SEM_EMAIL, MOTIVO_SEM_EMAIL))
        return p
    cfg = await config_caixa.config_da_caixa(session, mailbox.id)
    p.meta, p.message, p.mailbox, p.cfg = meta, message, mailbox, cfg
    p.modo = cfg.envio_modo if cfg.empresa else "caixa"
    email = ponte.decifrar(message)
    principal, aliases = ponte.aliases_da_caixa(mailbox)
    envelope = mail_central.reply_envelope(mailbox, message, strict=cfg.remetente_estrito)
    recebidos = list(envelope["receiving_aliases"])
    p.de = await de_alias(
        session,
        conversa,
        meta,
        aliases=aliases,
        recebidos=recebidos,
        estrito=cfg.remetente_estrito,
        principal=principal if cfg.empresa else None,
    )
    so_principal = cfg.empresa and not p.de and principal in recebidos
    # O formulário do site (DE um endereço nosso): o cliente vem do corpo, aqui.
    if conversa.plataforma == PLATAFORMA_SITE and email.de in aliases:
        p.formulario = True
        p.para = enderecos.email_do_formulario(texto.legivel(email.texto), aliases) or None
    else:
        p.para = enderecos.normalizar(envelope["to"]) or None
    p.tag = meta.protocolo if conversa.plataforma == PLATAFORMA_SITE else None
    p.assunto = assunto_da_resposta(codigos.proteger(email.assunto, "").assunto, p.tag)
    p.assinatura, p.assinatura_html = await assinatura(session, conversa, p.de)
    p.citacao_cabeca, p.citacao = citacao(email)
    if meta.tuta_id:
        lista, _, elemento = meta.tuta_id.partition("/")
        p.abrir_no_tuta = LINK_TUTA.format(lista=lista, elemento=elemento)

    if meta.suspeito:
        p.bloqueios.append(Bloqueio(RECUSA_SUSPEITO, MOTIVO_SUSPEITO))
    if meta.finalidade == FINALIDADE_VENDAS:
        p.bloqueios.append(Bloqueio(RECUSA_HISTORICO, MOTIVO_HISTORICO))
    if conversa.plataforma == "amazon":
        p.bloqueios.append(Bloqueio(RECUSA_AMAZON, MOTIVO_AMAZON))
    if meta.motivo == SEM_LOJA_ENCAMINHADO:
        p.bloqueios.append(Bloqueio(RECUSA_ENCAMINHADO, MOTIVO_ENCAMINHADO))
    if so_principal:
        p.bloqueios.append(Bloqueio(RECUSA_SO_PRINCIPAL, MOTIVO_SO_PRINCIPAL))
    elif not p.de:
        p.bloqueios.append(Bloqueio(RECUSA_SEM_ALIAS, MOTIVO_SEM_ALIAS))
    if not p.para:
        if p.formulario:
            p.bloqueios.append(Bloqueio(RECUSA_PARA_NOSSO, MOTIVO_PARA_NOSSO))
        else:
            p.bloqueios.append(Bloqueio(RECUSA_SEM_DESTINATARIO, MOTIVO_SEM_DESTINATARIO))
    elif not p.formulario and p.para in aliases:
        p.bloqueios.append(Bloqueio(RECUSA_PARA_NOSSO, MOTIVO_PARA_NOSSO))
    if not mailbox.send_enabled:
        p.bloqueios.append(Bloqueio(RECUSA_CAIXA_SEM_ENVIO, MOTIVO_CAIXA_SEM_ENVIO))
    elif not mail_central.can_queue_atendimento_reply(mailbox):
        p.bloqueios.append(Bloqueio(RECUSA_MAC_DESCONECTADO, MOTIVO_MAC_DESCONECTADO))
    elif not mail_central.send_ready(mailbox):
        p.aguardando_ponte = True
    if p.para:
        trava = await config_caixa.trava_de_envio(session, cfg, p.para)
        if trava and trava != "sending_disabled":  # o freio já está acima
            codigo, frase = MOTIVO_TRAVA.get(trava, (trava, trava))
            p.bloqueios.append(Bloqueio(codigo, frase))
    if (
        p.para
        and conversa.plataforma == PLATAFORMA_SITE
        and p.para != (conversa.comprador_id or "").lower()
    ):
        # O chamado do site: a resposta para um endereço que NÃO é o da cliente
        # do chamado (o e-mail direto de outro endereço com o protocolo dela, o
        # outro e-mail de um chamado agrupado) só sai com a pessoa confirmando.
        cliente = " · ".join(x for x in (conversa.comprador_nome, conversa.comprador_id) if x)
        p.bloqueios.append(
            Bloqueio(
                RECUSA_PARA_FORA_DO_CHAMADO,
                MOTIVO_PARA_FORA_DO_CHAMADO.format(
                    para=p.para, cliente=cliente or "sem e-mail no formulário"
                ),
                confirmavel=True,
            )
        )
    if p.para and (enderecos.nao_responde(p.para) or enderecos.e_aviso(p.para)):
        p.bloqueios.append(
            Bloqueio(
                RECUSA_NAO_RESPONDE,
                MOTIVO_NAO_RESPONDE.format(endereco=p.para),
                confirmavel=True,
            )
        )
    crua = await resposta_pela_caixa(session, message.id, conversa.id)
    if crua is not None:
        quando = gravar._utc(crua.created_at) or datetime.now(UTC)
        p.bloqueios.append(
            Bloqueio(
                RECUSA_JA_RESPONDIDO,
                MOTIVO_JA_RESPONDIDO.format(
                    quando=f"{quando.astimezone(_SP):%d/%m %H:%M}",
                    status=_STATUS_DA_CRUA.get(crua.status, crua.status),
                ),
                confirmavel=True,
            )
        )
    if cfg.empresa and cfg.envio_modo != "real":
        p.avisos.append("Modo de teste: só os endereços de teste desta caixa recebem.")
    if meta.codigo_mascarado:
        p.avisos.append("O e-mail tinha código de verificação: a citação vai com ele mascarado.")
    return p


async def resposta_pela_caixa(
    session: AsyncSession, message_id: UUID, conversa_id: UUID
) -> MailOutbox | None:
    """A resposta ao MESMO e-mail dada fora desta conversa (a caixa crua da Central),
    que saiu ou ainda pode sair — a mais nova. A que comprovadamente não saiu
    (`failed`) não conta; a da própria conversa também não."""
    return (
        await session.execute(
            select(MailOutbox)
            .outerjoin(MailOutboxMeta, MailOutboxMeta.outbox_id == MailOutbox.id)
            .where(
                MailOutbox.message_id == message_id,
                MailOutbox.status.in_(("sent", "queued", "leased", "uncertain")),
                or_(
                    MailOutboxMeta.outbox_id.is_(None),
                    MailOutboxMeta.conversa_id.is_(None),
                    MailOutboxMeta.conversa_id != conversa_id,
                ),
            )
            .order_by(MailOutbox.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def primeira_trava(p: Previa, *, confirmar_nao_responde: bool) -> Bloqueio | None:
    for b in p.bloqueios:
        if b.confirmavel and confirmar_nao_responde:
            continue
        return b
    return None


async def motivo_sem_envio(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    *,
    origem: str = ORIGEM_HUMANO,
    mail_message_id: UUID | None = None,
    confirmar_nao_responde: bool = False,
):
    """A recusa que o envio daria AGORA (sem olhar o texto); None = pode."""
    from app.services.atendimento.enviar import EnvioRecusado

    p = await previa(session, conversa, mail_message_id=mail_message_id, origem=origem)
    trava = primeira_trava(p, confirmar_nao_responde=confirmar_nao_responde)
    return EnvioRecusado(trava.codigo, trava.texto) if trava else None


LACUNA_PROTOCOLO = "{protocolo}"


def preencher_protocolo(texto_pessoa: str | None, conversa: AtendimentoConversa) -> str:
    """A lacuna {protocolo} das respostas prontas → o protocolo PRINCIPAL do
    chamado do site (RF6/§7 `modelo_resposta`). Fora de chamado (ou chamado
    sem protocolo) a lacuna fica: o envio segura ("lacuna não preenchida")."""
    bruto = texto_pessoa or ""
    if LACUNA_PROTOCOLO not in bruto or conversa.plataforma != PLATAFORMA_SITE:
        return bruto
    protocolo = ponte.dados_mail(conversa).get("protocolo")
    return bruto.replace(LACUNA_PROTOCOLO, protocolo) if protocolo else bruto


def preparar_texto(texto_pessoa: str | None) -> str:
    """Normaliza e valida o texto da pessoa; levanta `texto_invalido` com os motivos."""
    from app.services.atendimento.enviar import RECUSA_TEXTO_INVALIDO, EnvioRecusado

    normalizado = "\n".join(
        linha.rstrip() for linha in (texto_pessoa or "").replace("\r\n", "\n").split("\n")
    )
    normalizado = gravar.sem_nul(normalizado).strip()
    motivos: list[str] = []
    if not normalizado:
        motivos.append(MOTIVO_TEXTO_VAZIO)
    if len(normalizado) > RESPOSTA_MAX_CARACTERES:
        motivos.append(MOTIVO_TEXTO_LONGO.format(n=RESPOSTA_MAX_CARACTERES))
    lacuna = _RE_LACUNA.search(normalizado)
    if lacuna:
        motivos.append(MOTIVO_LACUNA.format(lacuna=lacuna.group(0)))
    if motivos:
        raise EnvioRecusado(RECUSA_TEXTO_INVALIDO, motivos)
    return normalizado


# ── Enfileirar ────────────────────────────────────────────────────────────


async def _travar_email_e_caixa(
    session: AsyncSession, message: MailMessage
) -> tuple[MailMessage, MailMailbox]:
    """As mesmas travas da rota /reply da Central: o e-mail e depois a caixa (FOR UPDATE).

    Dois cliques ao mesmo tempo não chegam juntos ao índice de "1 resposta
    viva" (que daria 500); o lease do Mac espera a gravação acabar.
    """
    message = await session.scalar(
        select(MailMessage)
        .where(MailMessage.id == message.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    mailbox = await session.scalar(
        select(MailMailbox)
        .where(MailMailbox.id == message.mailbox_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return message, mailbox


async def enfileirar_resposta(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    texto_pessoa: str,
    *,
    user: User | None,
    rascunho_id: UUID | None = None,
    origem: str = ORIGEM_HUMANO,
    ultima_vista_id: UUID | None = None,
    confirmar: bool = False,
    confirmar_nao_responde: bool = False,
    mail_message_id: UUID | None = None,
    anexos: Sequence[Any] = (),
    nf_chave: str | None = None,
) -> AtendimentoMensagem:
    """A resposta na FILA da Central: travas, mensagem `enviando` + job + ligação.

    Commita uma vez (tudo junto). Recusa = `EnvioRecusado` (nada gravado; a
    trava da conversa solta na hora). Quem envia é o Mac.

    `anexos` (02/12/2026, o PDF da etiqueta de devolução): as `foto.Foto` já
    conferidas pela rota (PDF, JPG ou PNG) — vão NO MESMO e-mail, no job da
    fila (`attachments`, o formato do compositor da Central), com o texto da
    pessoa. A linha vira `arquivo` (PDF) ou `imagem`, com a marca de cada um
    (`payload.foto`/`fotos`, a trava de repetida) e a chave da NF do botão
    "NF" (`payload.nf`). Sem anexo, a resposta de sempre.
    """
    from app.services.atendimento import enviar

    if user is None or origem == ORIGEM_IA:
        raise enviar.EnvioRecusado(enviar.RECUSA_AUTO_DESLIGADO, MOTIVO_IA)
    arquivos = _conferir_anexos(anexos)
    # O chamado do SITE por quem não é admin (01/12/2026, `atendimento_sites`): só
    # com a permissão de editar, só das marcas dos 4 sites e só com TODO e-mail
    # recebido do chamado no SAC/Laudo (o banco) — a caixa Admin nunca.
    from app.services.atendimento import sites_pessoa

    recusa_site = await sites_pessoa.recusa_da_resposta_na_fila(session, user, conversa)
    if recusa_site is not None:
        raise enviar.EnvioRecusado(enviar.RECUSA_SOMENTE_LEITURA, recusa_site)
    ponto = await session.begin_nested()
    try:
        await enviar.travar_conversa(session, conversa)
        recusa = await motivo_sem_envio(
            session,
            conversa,
            origem=origem,
            mail_message_id=mail_message_id,
            confirmar_nao_responde=confirmar_nao_responde,
        )
        if recusa is not None:
            raise recusa
        normalizado = preparar_texto(preencher_protocolo(texto_pessoa, conversa))
        p = await previa(session, conversa, mail_message_id=mail_message_id, origem=origem)
        if p.meta is None or p.message is None or not p.de or not p.para:
            raise enviar.EnvioRecusado(RECUSA_SEM_EMAIL, MOTIVO_SEM_EMAIL)
        # O e-mail escolhido também precisa ser do SAC/Laudo (o que chegou no admin@
        # dentro do chamado não sai pela mão de quem não é admin).
        recusa_site = sites_pessoa.recusa_da_resposta(user, conversa, p.meta)
        if recusa_site is not None:
            raise enviar.EnvioRecusado(enviar.RECUSA_SOMENTE_LEITURA, recusa_site)
        rascunho = await enviar._rascunho_da_conversa(session, conversa, rascunho_id)
        if arquivos:
            # Com anexo, a repetida é a do ARQUIVO (como a foto do ML): o mesmo
            # texto com o PDF que faltou na primeira resposta pode sair.
            for f in arquivos:
                await enviar._conferir_foto_repetida(session, conversa, f.sha256)
        else:
            await enviar._conferir_repetido(session, conversa, normalizado)
        if ultima_vista_id is not None and not confirmar:
            await enviar._conferir_mudou(session, conversa, ultima_vista_id)
        await enviar.aposentar_envios_presos(session, conversa_id=conversa.id)
        marcas = [{"sha256": f.sha256, "mime": f.mime, "bytes": f.tamanho} for f in arquivos]
        mensagem = AtendimentoMensagem(
            conversa_id=conversa.id,
            externo_id=None,
            autor=AUTOR_LOJA,
            origem=origem,
            autor_user_id=user.id,
            tipo=_tipo_da_linha(arquivos),
            texto=normalizado,
            anexos=[
                {
                    "tipo": "arquivo" if f.mime == PDF else "imagem",
                    "nome": f.nome,
                    "mime": f.mime,
                    "tamanho": f.tamanho,
                }
                for f in arquivos
            ],
            enviada_em=None,
            status=MSG_ENVIANDO,
            rascunho_id=rascunho.id if rascunho is not None else None,
            payload={
                "mail_envio": {
                    "de": p.de,
                    "para": p.para,
                    "assunto": p.assunto,
                    "message_id": str(p.message.id),
                    "modo": p.modo,
                },
                **({"foto": marcas[0]} if marcas else {}),
                **({"fotos": marcas} if len(marcas) > 1 else {}),
                # A NF do botão "NF": o agente nunca a repete (`nf_automatica.ja_enviada`).
                **({"nf": {"chave": nf_chave, "automatica": False}} if nf_chave else {}),
            },
        )
        await session.flush()
        try:
            async with session.begin_nested():
                session.add(mensagem)
                await session.flush()
        except IntegrityError as e:
            if not is_unique_violation(e):
                raise
            raise enviar.EnvioRecusado(
                enviar.RECUSA_ENVIO_EM_ANDAMENTO, "Há uma resposta sendo enviada nesta conversa."
            ) from e
        message, mailbox = await _travar_email_e_caixa(session, p.message)
        try:
            job = await mail_central.queue_reply(
                session,
                mailbox,
                message,
                user,
                ReplyIn(
                    request_id=mensagem.id,
                    text=p.corpo_texto(normalizado),
                    from_address=p.de,
                ),
                wait_for_agent=True,
                form_recipient=p.para if p.formulario else None,
                subject_tag=p.tag,
                html=p.corpo_html(normalizado),
                attachments=[
                    {
                        "filename": f.nome,
                        "content_type": f.mime,
                        "data_base64": base64.b64encode(f.conteudo).decode("ascii"),
                    }
                    for f in arquivos
                ]
                or None,
            )
        except mail_central.MailError as erro:
            if erro.code == "reply_already_pending":
                raise enviar.EnvioRecusado(
                    enviar.RECUSA_ENVIO_EM_ANDAMENTO,
                    "Já há uma resposta na fila para este e-mail (ou um envio a conferir no Tuta).",
                ) from None
            codigo, frase = _DA_CENTRAL.get(erro.code, (erro.code, "A Central recusou o envio."))
            raise enviar.EnvioRecusado(codigo, frase) from None
        mensagem.payload = {
            **mensagem.payload,
            "mail_envio": {**mensagem.payload["mail_envio"], "job_id": str(job.id)},
        }
        # O `queue_reply` já pode ter criado a ligação (caixa `empresa`:
        # `caixa_empresa`); a resposta pela conversa a completa.
        liga = await session.get(MailOutboxMeta, job.id)
        if liga is None:
            liga = MailOutboxMeta(outbox_id=job.id)
            session.add(liga)
        liga.atendimento_mensagem_id = mensagem.id
        liga.conversa_id = conversa.id
        liga.origem = "conversa"
        liga.status_visto = job.status
        await session.flush()
    except BaseException:
        await ponto.rollback()
        raise
    await ponto.commit()
    gravar.recalcular(conversa, [mensagem])
    await session.commit()
    logger.info(
        "mail_resposta_na_fila",
        conversa_id=str(conversa.id),
        mensagem_id=str(mensagem.id),
        job_id=str(job.id),
        modo=p.modo,
        anexos=len(arquivos),
        bytes=sum(f.tamanho for f in arquivos),
    )
    return mensagem


# ── O anexo da resposta (02/12/2026) ──────────────────────────────────────

PDF = "application/pdf"  # o mesmo de `foto.PDF` (sem importar o módulo aqui em cima)
MOTIVO_ANEXO_VIDEO = "No e-mail o vídeo não sai pelo DaVinci: anexe PDF ou foto (JPG/PNG)."


def _conferir_anexos(anexos: Sequence[Any]) -> list[Any]:
    """Os arquivos da resposta, conferidos: PDF/JPG/PNG, quantos e quanto somam.

    A rota já conferiu cada um (`foto.validar_foto`: os bytes, o PDF abre,
    10 MB); aqui o que é do e-mail: vídeo não, até `MAX_ANEXOS_NUMA_MENSAGEM`,
    nenhum repetido e o total até `MAX_BYTES_EMAIL_PONTE` (o do compositor).
    """
    from app.services.atendimento import enviar
    from app.services.atendimento import foto as foto_mod

    arquivos = list(anexos or ())
    if not arquivos:
        return []
    if any(not isinstance(f, foto_mod.Foto) for f in arquivos):
        raise enviar.EnvioRecusado(enviar.RECUSA_FOTO_INVALIDA, MOTIVO_ANEXO_VIDEO)
    if any(f.mime not in foto_mod.TIPOS_ACEITOS for f in arquivos):
        raise enviar.EnvioRecusado(
            enviar.RECUSA_FOTO_INVALIDA, "No e-mail vão PDF e foto (JPG ou PNG)."
        )
    if len(arquivos) > foto_mod.MAX_ANEXOS_NUMA_MENSAGEM:
        raise enviar.EnvioRecusado(
            enviar.RECUSA_FOTO_INVALIDA,
            f"Cabem até {foto_mod.MAX_ANEXOS_NUMA_MENSAGEM} anexos num e-mail.",
        )
    if len({f.sha256 for f in arquivos}) < len(arquivos):
        raise enviar.EnvioRecusado(
            enviar.RECUSA_FOTO_INVALIDA, "O mesmo arquivo foi anexado duas vezes — tire o repetido."
        )
    total = sum(f.tamanho for f in arquivos)
    if total > foto_mod.MAX_BYTES_EMAIL_PONTE:
        raise enviar.EnvioRecusado(
            enviar.RECUSA_FOTO_INVALIDA,
            f"Os anexos juntos passam de {foto_mod.MAX_BYTES_EMAIL_PONTE // (1024 * 1024)} MB "
            "— mande menos ou menores.",
        )
    return arquivos


def _tipo_da_linha(arquivos: Sequence[Any]) -> str:
    """`arquivo` com PDF, `imagem` só com fotos, `texto` sem anexo."""
    if not arquivos:
        return "texto"
    return "arquivo" if any(f.mime == PDF for f in arquivos) else "imagem"


# ── A fila viva (o `enviar` não aposenta) e a conferência por pessoa ──────


def fila_viva_existe():
    """SQL: a mensagem tem job VIVO na fila da Central (não é "enviando parado").

    Vivo = `queued`, ou `leased` há menos que o LEASE_TIMEOUT da Central (15
    min). O `leased` mais velho é de um Mac que sumiu no meio: a mensagem
    deixa de estar "em voo", o `aposentar_envios_presos` a põe em `revisar` e
    o "Conferir" da conversa resolve o job (nunca reenvia).
    """
    queued, leased = JOBS_VIVOS
    return (
        exists()
        .where(
            MailOutboxMeta.atendimento_mensagem_id == AtendimentoMensagem.id,
            MailOutboxMeta.outbox_id == MailOutbox.id,
            or_(
                MailOutbox.status == queued,
                and_(
                    MailOutbox.status == leased,
                    MailOutbox.leased_at >= datetime.now(UTC) - mail_central.LEASE_TIMEOUT,
                ),
            ),
        )
        .correlate(AtendimentoMensagem)
    )


async def ligacao_da_mensagem(
    session: AsyncSession, mensagem_id: UUID
) -> tuple[MailOutboxMeta, MailOutbox] | None:
    linha = (
        await session.execute(
            select(MailOutboxMeta, MailOutbox)
            .join(MailOutbox, MailOutbox.id == MailOutboxMeta.outbox_id)
            .where(MailOutboxMeta.atendimento_mensagem_id == mensagem_id)
        )
    ).first()
    return (linha[0], linha[1]) if linha is not None else None


def registrar_resolucao(liga: MailOutboxMeta, user: User, *, saiu: bool) -> None:
    liga.resolvido_por = user.id
    liga.resolvido_em = datetime.now(UTC)
    liga.resolucao = "saiu" if saiu else "nao_saiu"


async def resolver_job(
    session: AsyncSession, job: MailOutbox, user: User, *, saiu: bool
) -> MailOutboxMeta:
    """Uma pessoa conferiu no Tuta: o job incerto sai da trava (nunca reenvia).

    Usa a regra DA Central (`resolve_uncertain`: só `uncertain` ou lease
    vencido) e grava quem resolveu na ligação (`mail_outbox_meta`); a
    mensagem da conversa, se houver, segue o status novo. Não commita.
    """
    job = await session.scalar(
        select(MailOutbox)
        .where(MailOutbox.id == job.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    mail_central.resolve_uncertain(job, user, sent=saiu)
    liga = await registrar_na_ligacao(session, job, user, saiu=saiu)
    await ponte.aplicar_status(session, liga, job)
    return liga


async def registrar_na_ligacao(
    session: AsyncSession, job: MailOutbox, user: User, *, saiu: bool
) -> MailOutboxMeta:
    """Quem resolveu o job (cria a ligação `caixa` quando o job não veio de conversa)."""
    liga = await session.get(MailOutboxMeta, job.id)
    if liga is None:
        liga = MailOutboxMeta(outbox_id=job.id, origem="caixa")
        session.add(liga)
    registrar_resolucao(liga, user, saiu=saiu)
    await session.flush()
    return liga


async def apos_resolver_na_caixa(
    session: AsyncSession, job: MailOutbox, user: User, *, saiu: bool
) -> None:
    """A rota DA Central (`POST /api/mail/outbox/{job}/resolve`) resolveu um job:
    grava quem resolveu e, se o job veio de uma conversa, passa o status para a
    mensagem dela (a mesma coisa que a ponte faria na volta seguinte). Não commita."""
    liga = await registrar_na_ligacao(session, job, user, saiu=saiu)
    await ponte.aplicar_status(session, liga, job)


async def registrar_recibo_tardio(session: AsyncSession, job: MailOutbox, *, status: str) -> None:
    """O Mac mandou o recibo DEPOIS de uma pessoa resolver o job (a Central
    devolve o 409 `receipt_conflict` de sempre e não muda nada nela).

    Aqui fica guardado À PARTE (`mail_outbox_meta.recibo_tardio`) e, se o job
    veio de uma conversa, uma nota de sistema avisa nela: "saiu depois da
    conferência" (o cliente pode ter recebido duas respostas). Só ids e
    status. Não commita (a rota do agente commita antes do 409).
    """
    recibo = decrypt_json(job.receipt_enc) if job.receipt_enc else {}
    if not isinstance(recibo, dict) or not recibo.get("resolved_by"):
        return  # não foi pessoa que resolveu: o 409 é o conflito normal do contrato
    agora = datetime.now(UTC)
    liga = await session.get(MailOutboxMeta, job.id)
    if liga is None:
        liga = MailOutboxMeta(outbox_id=job.id, origem="caixa")
        session.add(liga)
    if liga.recibo_tardio is not None:
        return  # o mesmo recibo repetido (o Mac tenta de novo): uma nota só
    liga.recibo_tardio = status[:16]
    liga.recibo_tardio_em = agora
    await session.flush()
    if liga.atendimento_mensagem_id is None or status != "sent":
        return
    mensagem = await session.get(AtendimentoMensagem, liga.atendimento_mensagem_id)
    conversa = await session.get(AtendimentoConversa, mensagem.conversa_id) if mensagem else None
    if mensagem is None or conversa is None:
        return
    await gravar.travar_linha(session, conversa)
    mensagem.payload = {
        **(mensagem.payload or {}),
        "mail_envio": {
            **((mensagem.payload or {}).get("mail_envio") or {}),
            "recibo_tardio": status,
        },
    }
    feita_em = gravar._utc(mensagem.created_at) or agora
    await gravar.gravar_mensagem(
        session,
        conversa,
        externo_id=f"mail-recibo-tardio:{job.id}",
        autor=AUTOR_SISTEMA,
        texto=(
            f"O Mac confirmou DEPOIS da conferência que a resposta de "
            f"{feita_em.astimezone(_SP):%d/%m %H:%M} saiu. Se alguém respondeu de novo, o "
            "cliente pode ter recebido as duas: confira no Tuta."
        ),
        enviada_em=agora,
        payload={ponte.CHAVE: {"recibo_tardio": True}},
    )
    await gravar.recalcular_conversa(session, conversa)
