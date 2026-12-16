"""Aba E-mail › Caixas: as PASTAS (como no Tuta) e a LOJA de cada e-mail (09/10/2026).

O dono (print da aba, que mostra só remetente, assunto e data): "visualmente
na aba de e-mail poderia trazer o nome da loja aqui também; deixar separado e
visualmente igual ao Tuta".

  GET /api/mail/mailboxes/{id}/pastas?loja=&pasta=
      As pastas da caixa com a quantidade — "Todas" no topo, as de sistema na
      ordem do Tuta (Entrada, Rascunhos, Enviados, Lixeira, Arquivo, Spam), em
      português, e as pessoais A–Z — e as LOJAS que aparecem na caixa, com a
      quantidade (+ sem loja, segurança, privado). Com `loja` (uma ou várias:
      `?loja=a&loja=b`, M-732), a quantidade das pastas é só a dessas lojas;
      com `pasta`, a das lojas é só a daquela pasta (`total` = sem o filtro).
  GET /api/mail/mailboxes/{id}/lista?pasta=&loja=&q=&antes=&limite=
      Uma página de resumos, o mais novo primeiro: data, direção, remetente,
      assunto, anexos, a pasta e o SELO da loja — nunca o texto. O de
      SEGURANÇA não traz o assunto ("e-mail de acesso/código"). `antes` = o
      `proximo` da página anterior. `q` busca assunto visível, remetente e
      loja sem acentos/maiúsculas, junto dos filtros; percorre lotes limitados
      e devolve continuação mesmo em página sem coincidência.
      `conversa_id` (13/10/2026) = a conversa
      de E-MAIL da ponte onde está o e-mail (`separa_email`), só para quem vê
      o /atendimento e no escopo da equipe — a aba E-mail abre a conversa por
      ela (vincular ao pedido, responder) sem passar pela Caixa do chat. O
      que a ponte ligou a uma conversa de CHAT (o aviso de até 13/10, a mesma
      mensagem da Amazon pelo Gmail) não leva: o chat não mostra e-mail.

A caixa inteira da Central exige administrador ou concessão explícita de leitura,
além do acesso à caixa. Concessões antigas sozinhas não abrem a Central. Os e-mails das lojas
no Atendimento continuam usando suas rotas e seu escopo próprios.
O conteúdo continua cifrado: o índice
(`services/mail_atendimento/indice.py`) guarda só a pasta e a loja; o
assunto, o remetente e o nome da pasta são decifrados aqui, na hora, só os da
página. A rota completa o índice quando falta pouco (o resto é do job). Nada
disto muda a ponte nem a Central. Texto de e-mail nunca vai para o log.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import DateTime, Uuid, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import AtendimentoConversa, Integration, Marca, StoreInfo, UserRole
from app.models.mail import MailMailbox, MailMessage
from app.models.mail_admin import MailLixeira
from app.models.mail_atendimento import MailCaixaIndice, MailFolder, MailMailboxSettings
from app.models.user import User
from app.routers.atendimento import _nomes_das_lojas
from app.routers.mail import MailReader, readable_mailbox
from app.security.cipher import decrypt_json
from app.services import mail_bridge_sync
from app.services import plataformas as cadastro_plataformas
from app.services.atendimento import acesso, separa_email
from app.services.atendimento import lojas as lojas_svc
from app.services.atendimento.escopo import escopo_do_atendimento
from app.services.atendimento.nome_plataforma import nome_no_texto
from app.services.mail_atendimento import administracao as mail_admin
from app.services.mail_atendimento import indice, pastas, ponte, regras, rotear

router = APIRouter(prefix="/api/mail", tags=["mail"])
Session = Annotated[AsyncSession, Depends(get_session)]

POR_PAGINA = 50
# Conteúdo cifrado: a busca varre só resumos autorizados, em lotes limitados.
# O cursor avança mesmo se o lote não contiver resultado; o cliente continua.
BUSCA_LOTE = 200
BUSCA_LOTES = 10
_RE_PASTA = re.compile(r"^(s\d{1,2}|p[0-9a-f]{31}|x)$")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_RE_LOJA = re.compile(rf"^([fim]:{_UUID}|sem_loja|seguranca|privado)$")
_RE_ANTES = re.compile(rf"^(\d{{1,20}})_({_UUID})$")
_EPOCA = datetime(1970, 1, 1, tzinfo=UTC)
_MICRO = timedelta(microseconds=1)
# A plataforma curta do selo ("JLAS2 · ML"): desde a M-763 (11/12/2026) é o
# Nome do cadastro de Plataforma (Carrefour e Netshoes ganham "· Carrefour" e
# "· Netshoes"); esta é a de hoje, que vale para o código fora do cadastro (o
# que não está aqui nem lá fica sem sigla, como antes).
SIGLA = {
    "ml": "ML",
    "shopee": "Shopee",
    "tiktok": "TikTok",
    "amazon": "Amazon",
    "magalu": "Magalu",
    "temu": "Temu",
    "aliexpress": "AliExpress",
    "shein": "Shein",
}


def _invalido(campo: str) -> HTTPException:
    return HTTPException(422, detail={"code": "parametro_invalido", "campo": campo})


def _pasta(valor: str | None) -> str | None:
    if not valor:
        return None
    if not _RE_PASTA.match(valor):
        raise _invalido("pasta")
    return valor


def _loja(valor: str | None) -> str | None:
    if not valor:
        return None
    if not _RE_LOJA.match(valor):
        raise _invalido("loja")
    return valor


# M-732 (Harry 10/12/2026, Prévia 139): o filtro Conta/Plataforma da aba E-mail escolhe UMA OU
# VÁRIAS contas (`?loja=a&loja=b`; uma só continua igual). A plataforma vira, na tela, as contas
# dela. Sem nenhuma = sem filtro.
_MAX_LOJAS = 300


def _lojas(valores: list[str] | None) -> tuple[str, ...] | None:
    escolhidas: list[str] = []
    for valor in valores or []:
        loja = _loja(valor)
        if loja is not None and loja not in escolhidas:
            escolhidas.append(loja)
    if len(escolhidas) > _MAX_LOJAS:
        raise _invalido("loja")
    return tuple(escolhidas) or None


def _equivalentes(lojas: str | Sequence[str], cad: rotear.Cadastro) -> list[str]:
    """As chaves cruas de todas as contas escolhidas (a ficha e a integração de cada uma)."""
    saida: set[str] = set()
    for loja in (lojas,) if isinstance(lojas, str) else lojas:
        saida.update(indice.equivalentes(loja, cad))
    return sorted(saida)


def cursor(recebido_em: datetime, message_id: UUID) -> str:
    """O `proximo` da página: microssegundos desde 1970 + o id (sem nada do e-mail)."""
    return f"{(recebido_em - _EPOCA) // _MICRO}_{message_id}"


def _antes(valor: str | None) -> tuple[datetime, UUID] | None:
    if not valor:
        return None
    m = _RE_ANTES.match(valor)
    if not m:
        raise _invalido("antes")
    try:
        return _EPOCA + timedelta(microseconds=int(m.group(1))), UUID(m.group(2))
    except (OverflowError, ValueError):
        raise _invalido("antes") from None


async def rotulos(session: AsyncSession, chaves: set[str], cad: rotear.Cadastro) -> dict[str, dict]:
    """O selo de cada chave de loja: tipo, rótulo ("JLAS2 · ML", "Site Uranyx"), plataforma.

    O nome da loja com integração é o mesmo do /atendimento (`_nomes_das_lojas`);
    a ficha sem integração, o nome do cadastro sem o prefixo da plataforma.
    """

    def ids(prefixo: str) -> set[UUID]:
        return {UUID(c[2:]) for c in chaves if c.startswith(prefixo)}

    fichas, integs, marcas = ids("f:"), ids("i:"), ids("m:")
    por_ficha = {lj.store_info_id: lj for lj in cad.lojas}
    integ_da_ficha = {
        f: por_ficha[f].integration_id
        for f in fichas
        if f in por_ficha and por_ficha[f].integration_id is not None
    }
    # Tuplas (não objetos): o SAVEPOINT de `_nomes_das_lojas` não expira nada daqui.
    linhas_fichas = (
        {
            r[0]: (r[1], r[2])
            for r in (
                await session.execute(
                    select(StoreInfo.id, StoreInfo.account_name, StoreInfo.platform).where(
                        StoreInfo.id.in_(fichas)
                    )
                )
            ).all()
        }
        if fichas
        else {}
    )
    todas_integs = integs | {i for i in integ_da_ficha.values() if i is not None}
    linhas_integs = (
        {
            r[0]: (r[1], str(getattr(r[2], "value", r[2]) or "").lower())
            for r in (
                await session.execute(
                    select(Integration.id, Integration.name, Integration.platform).where(
                        Integration.id.in_(todas_integs)
                    )
                )
            ).all()
        }
        if todas_integs
        else {}
    )
    nomes_marcas = (
        {
            r[0]: r[1]
            for r in (
                await session.execute(select(Marca.id, Marca.nome).where(Marca.id.in_(marcas)))
            ).all()
        }
        if marcas
        else {}
    )
    nomes = await _nomes_das_lojas(session, set(todas_integs))
    # A leitura do cadastro, uma vez por chamada (o nome renomeado aparece na hora).
    await cadastro_plataformas.plataformas_do_cadastro(session)

    def selo_de_loja(nome: str, plataforma: str | None) -> dict:
        sigla = nome_no_texto(plataforma, SIGLA, cru=False) if plataforma else None
        return {
            "tipo": indice.SELO_LOJA,
            "rotulo": f"{nome} · {sigla}" if sigla else nome,
            "plataforma": plataforma or None,
            "loja": nome,
        }

    saida: dict[str, dict] = {}
    for chave in chaves:
        if chave in indice.CHAVES_FIXAS:
            saida[chave] = {
                "tipo": chave,
                "rotulo": indice.ROTULO_FIXO[chave],
                "plataforma": None,
                "loja": None,
            }
            continue
        alvo = UUID(chave[2:])
        if chave.startswith("f:"):
            conta, plat_bruta = linhas_fichas.get(alvo, (None, None))
            lj = por_ficha.get(alvo)
            plat_ficha = lj.plataforma if lj else rotear.plataforma_da_ficha(plat_bruta)
            integ = integ_da_ficha.get(alvo)
            nome_ficha = (nomes.get(integ) if integ else None) or lojas_svc.sem_prefixo(
                conta or "", plat_ficha or ""
            )
            saida[chave] = selo_de_loja(nome_ficha or "loja", plat_ficha)
        elif chave.startswith("i:"):
            nome_integ, plat_integ = linhas_integs.get(alvo, (None, None))
            saida[chave] = selo_de_loja(nomes.get(alvo) or nome_integ or "loja", plat_integ)
        else:
            nome_marca = nomes_marcas.get(alvo) or "marca"
            saida[chave] = {
                "tipo": indice.SELO_SITE,
                "rotulo": f"Site {nome_marca}",
                "plataforma": rotear.PLATAFORMA_SITE,
                "loja": nome_marca,
            }
    return saida


def _ordem_da_loja(item: dict) -> tuple:
    fixas = indice.CHAVES_FIXAS
    if item["chave"] in fixas:
        return (1, fixas.index(item["chave"]), "")
    return (0, 0, " ".join(regras.palavras(item["rotulo"])))


async def _contar_lojas(
    session: AsyncSession,
    mailbox: MailMailbox,
    cad: rotear.Cadastro,
    *,
    pasta: str | None,
    user: User,
) -> dict[str, int]:
    caixa = indice.linhas_da_caixa(mailbox.id)
    q = (
        select(caixa.c.chave, func.count())
        .where(
            mail_admin.filtro_da_caixa(user, caixa.c.message_id),
            mail_bridge_sync.visible_in_inventory(mailbox, caixa.c.message_id),
        )
        .group_by(caixa.c.chave)
    )
    if pasta is not None:
        q = q.where(caixa.c.pasta_chave == pasta)
    saida: dict[str, int] = {}
    for chave, n in (await session.execute(q)).all():
        canon = indice.canonica(chave, cad)
        saida[canon] = saida.get(canon, 0) + int(n)
    return saida


async def _contar_pastas(
    session: AsyncSession,
    mailbox: MailMailbox,
    cad: rotear.Cadastro,
    *,
    loja: str | Sequence[str] | None,
    user: User,
) -> dict[tuple[str, str], int]:
    if not loja:
        # Sem filtro de loja: só o índice (sem a meta) — o mais barato.
        i = MailCaixaIndice
        q = (
            select(i.pasta_chave, i.pasta_tipo, func.count())
            .where(
                i.mailbox_id == mailbox.id,
                mail_admin.filtro_da_caixa(user, i.message_id),
                mail_bridge_sync.visible_in_inventory(mailbox, i.message_id),
            )
            .group_by(i.pasta_chave, i.pasta_tipo)
        )
    else:
        caixa = indice.linhas_da_caixa(mailbox.id)
        q = (
            select(caixa.c.pasta_chave, caixa.c.pasta_tipo, func.count())
            .where(caixa.c.chave.in_(_equivalentes(loja, cad)))
            .where(
                mail_admin.filtro_da_caixa(user, caixa.c.message_id),
                mail_bridge_sync.visible_in_inventory(mailbox, caixa.c.message_id),
            )
            .group_by(caixa.c.pasta_chave, caixa.c.pasta_tipo)
        )
    return {(c, t): int(n) for c, t, n in (await session.execute(q)).all()}


async def _nomes_das_pastas(
    session: AsyncSession, mailbox: MailMailbox, chaves: set[str], user: User
) -> dict[str, tuple[str, str | None]]:
    """O nome (e o caminho) de cada pasta PESSOAL: do e-mail mais novo dela, decifrado aqui."""
    pessoais = [c for c in chaves if c.startswith("p")]
    if not pessoais:
        return {}
    i = MailCaixaIndice
    amostras = (
        await session.execute(
            select(i.pasta_chave, i.message_id)
            .distinct(i.pasta_chave)
            .where(
                i.mailbox_id == mailbox.id,
                i.pasta_chave.in_(pessoais),
                mail_admin.filtro_da_caixa(user, i.message_id),
                mail_bridge_sync.visible_in_inventory(mailbox, i.message_id),
            )
            .order_by(i.pasta_chave, i.recebido_em.desc(), i.message_id.desc())
        )
    ).all()
    por_id = {mid: chave for chave, mid in amostras}
    saida: dict[str, tuple[str, str | None]] = {}
    for message in (
        await session.scalars(select(MailMessage).where(MailMessage.id.in_(list(por_id))))
    ).all():
        try:
            lida = pastas.do_conteudo(ponte.decifrar(message).conteudo)
            saida[por_id[message.id]] = (indice.nome_da_pasta(lida), lida.caminho)
        except Exception:  # noqa: BLE001 — sem o nome, a pasta continua na lista
            saida[por_id[message.id]] = ("(pasta)", None)
    return saida


async def _acesso_versao(session: AsyncSession, mailbox: MailMailbox, user: User) -> str:
    """Invalida pesquisa parada quando muda acesso, sem expor a política.

    Não inclui heartbeat/sync nem a chegada de novos e-mails: a pessoa pode
    percorrer os resultados sem a lista recomeçar a cada atualização do Mac.
    """
    settings = await session.get(MailMailboxSettings, mailbox.id, populate_existing=True)
    scope = await escopo_do_atendimento(session, user)
    lixeira = (
        await session.execute(
            select(func.max(MailLixeira.updated_at), func.count())
            .join(MailMessage, MailMessage.id == MailLixeira.message_id)
            .where(MailMessage.mailbox_id == mailbox.id)
        )
    ).one()
    config = decrypt_json(mailbox.config_enc)
    # The bridge refreshes folder names and counts independently of access.
    # Re-encryption or a new inventory must not close a draft or reset a search.
    config.pop("bridge_folder_catalog", None)
    payload = {
        "mailbox": str(mailbox.id),
        "owner": str(mailbox.owner_user_id),
        "config": config,
        "user": str(user.id),
        "role": user.role,
        "status": user.status,
        "permissions": user.permissions,
        "sales_teams": sorted(user.sales_teams or []),
        "stock_tags": sorted(user.stock_tags or []),
        "pode_ver": acesso.pode_ver(user),
        "pode_mexer": acesso.pode_mexer(user),
        "scope": [
            scope.unrestricted,
            sorted(str(x) for x in scope.integration_ids | scope.store_info_ids),
        ],
        "settings": {
            "visibilidade": settings.visibilidade,
            "leitor": str(user.id) in (settings.leitores or []),
            "leitores_updated_at": settings.leitores_updated_at,
        }
        if settings
        else None,
        "lixeira": list(lixeira),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _pastas_do_catalogo(mailbox: MailMailbox) -> dict[str, pastas.PastaDoEmail]:
    """Current bridge folders, including empty ones; names stay encrypted at rest."""
    catalogo = decrypt_json(mailbox.config_enc).get("bridge_folder_catalog")
    if not isinstance(catalogo, dict) or catalogo.get("version") != 1:
        return {}
    folders = catalogo.get("folders")
    if not isinstance(folders, list):
        return {}
    saida = {}
    for folder in folders:
        if not isinstance(folder, dict) or not isinstance(folder.get("name"), str):
            continue
        if not folder["name"].strip() or folder.get("kind") not in {
            "inbox",
            "sent",
            "drafts",
            "trash",
            "spam",
            "archive",
            "custom",
        }:
            continue
        lida = pastas.do_conteudo(mail_bridge_sync.folder_content(folder))
        saida[indice.chave_da_pasta(mailbox.id, lida)] = lida
    return saida


def _pastas_atuais(mailbox: MailMailbox, itens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only a complete acknowledged inventory can remove folders from the sidebar."""
    snapshot = mail_bridge_sync.confirmed_inventory(mail_bridge_sync.catalog(mailbox))
    if snapshot is None:
        return itens
    atuais = {
        indice.chave_da_pasta(
            mailbox.id, pastas.do_conteudo(mail_bridge_sync.folder_content(f.model_dump()))
        )
        for f in snapshot.folders
    }
    return [item for item in itens if item["tipo"] != "pessoal" or item["id"] in atuais]


async def _marcar_na_caixa(
    session: AsyncSession, mailbox: MailMailbox, itens: list[dict[str, Any]]
) -> None:
    """M-859 (13/12/2026): cada pasta PESSOAL de "Suas pastas" ganha `pasta_id` (a linha da
    `mail_folders` da ponte, a que a caixinha grava em PATCH /api/atendimento/email/pastas/{id})
    e `na_caixa` (marcada = aparece debaixo da conta na Caixa). Sem a linha (a caixa sem ponte)
    e nas de sistema: `pasta_id` null, sem caixinha."""
    da_ponte = {
        indice.chave_da_pasta(
            mailbox.id,
            pastas.PastaDoEmail(
                chave=f.chave, nome=f.nome, caminho=f.caminho or f.nome, tipo_tuta=f.tipo_tuta or ""
            ),
        ): f
        for f in (
            await session.execute(select(MailFolder).where(MailFolder.mailbox_id == mailbox.id))
        ).scalars()
    }
    for item in itens:
        f = da_ponte.get(item["id"]) if item.get("tipo") == "pessoal" else None
        item["pasta_id"] = str(f.id) if f is not None else None
        item["na_caixa"] = bool(f is not None and f.na_caixa)


async def montar_pastas(
    session: AsyncSession,
    mailbox: MailMailbox,
    user: User,
    *,
    cad: rotear.Cadastro | None = None,
    loja: str | Sequence[str] | None = None,
    incluir_historicas: bool = False,
) -> list[dict[str, Any]]:
    """As pastas da caixa (índice + catálogo para dono/admin), com nome e números,
    na ordem do Tuta. Usada também pela lista de usuários do e-mail (12/11/2026)."""
    todas = await _contar_pastas(session, mailbox, cad, loja=None, user=user)
    filtradas = (
        todas if not loja else await _contar_pastas(session, mailbox, cad, loja=loja, user=user)
    )
    nomes = await _nomes_das_pastas(session, mailbox, {c for c, _t in todas}, user)
    # O dono e o admin veem também as pastas novas/vazias logo após o sync. Quem
    # o admin marcou na caixa (12/11/2026) só conhece as pastas pelos e-mails que
    # pode ler: o nome de uma pasta particular do dono nunca aparece para ele.
    # A IA do Gerentão (15/12/2026) segue a mesma régua: conhece só as pastas do que pode ler.
    if (
        user.role == UserRole.ADMIN and not user.e_gerente_openbot
    ) or mailbox.owner_user_id == user.id:
        for chave, lida in _pastas_do_catalogo(mailbox).items():
            todas.setdefault((chave, lida.tipo_tuta), 0)
            nomes[chave] = (indice.nome_da_pasta(lida), lida.caminho)
    itens = []
    for (chave, tipo_tuta), total in todas.items():
        tipo = indice.tipo_da_chave(chave)
        if tipo == "sistema":
            nome, caminho = indice.NOME_SISTEMA.get(tipo_tuta, tipo_tuta), None
        elif tipo == "ilegivel":
            nome, caminho = indice.NOME_ILEGIVEL, None
        else:
            nome, caminho = nomes.get(chave, ("(pasta)", None))
        itens.append(
            {
                "id": chave,
                "nome": nome,
                "caminho": caminho,
                "tipo": tipo,
                "quantidade": filtradas.get((chave, tipo_tuta), 0),
                "total": total,
                "chave": chave,
            }
        )
    # Duas pastas pessoais com o mesmo nome (pais diferentes): o caminho inteiro.
    repetidos = [i["nome"] for i in itens if i["tipo"] == "pessoal"]
    for item in itens:
        if item["tipo"] == "pessoal" and repetidos.count(item["nome"]) > 1 and item["caminho"]:
            item["nome"] = item["caminho"]
    itens.sort(key=indice.ordem_das_pastas)
    for item in itens:
        item.pop("chave")
    return itens if incluir_historicas else _pastas_atuais(mailbox, itens)


@router.get("/mailboxes/{mailbox_id}/pastas")
async def pastas_da_caixa(
    mailbox_id: UUID,
    session: Session,
    user: MailReader,
    response: Response,
    loja: list[str] | None = Query(default=None),
    pasta: str | None = Query(default=None, max_length=40),
) -> dict[str, Any]:
    mailbox = await readable_mailbox(session, mailbox_id, user)
    lojas, pasta = _lojas(loja), _pasta(pasta)
    base, faltam = await indice.preparar(session, mailbox)
    await session.commit()
    if faltam:
        faltando = (
            indice._faltando(base, so_urgente=True)
            .where(
                mail_admin.filtro_da_caixa(user),
                mail_bridge_sync.visible_in_inventory(mailbox, MailMessage.id),
            )
            .subquery()
        )
        faltam = int(await session.scalar(select(func.count()).select_from(faltando)) or 0)
    cad = base.cad
    itens = await montar_pastas(
        session, mailbox, user, cad=cad, loja=lojas, incluir_historicas=True
    )
    await _marcar_na_caixa(session, mailbox, itens)

    lojas_todas = await _contar_lojas(session, mailbox, cad, pasta=None, user=user)
    lojas_filtradas = (
        lojas_todas
        if pasta is None
        else await _contar_lojas(session, mailbox, cad, pasta=pasta, user=user)
    )
    selos = await rotulos(session, set(lojas_todas), cad)
    lojas = [
        {
            "chave": chave,
            **selos[chave],
            "quantidade": lojas_filtradas.get(chave, 0),
            "total": total,
        }
        for chave, total in lojas_todas.items()
    ]
    lojas.sort(key=_ordem_da_loja)
    inventario_tuta = None
    ve_tudo = user.role == UserRole.ADMIN and not user.e_gerente_openbot
    if ve_tudo and loja is None and pasta is None:
        inventario = mail_bridge_sync.catalog(mailbox)
        if (
            mail_bridge_sync.confirmed_inventory(inventario)
            and "pending_import_count" in inventario
        ):
            inventario_tuta = {
                "total": inventario["source_count"],
                "pendentes": inventario["pending_import_count"],
            }
    response.headers["Cache-Control"] = "no-store"
    return {
        "pastas": [
            {
                "id": None,
                "nome": "Todas",
                "caminho": None,
                "tipo": "todas",
                "quantidade": sum(i["quantidade"] for i in itens),
                "total": sum(i["total"] for i in itens),
                # M-859: "Todas" não é pasta (sem caixinha), como as do sistema.
                "pasta_id": None,
                "na_caixa": False,
            },
            *_pastas_atuais(mailbox, itens),
        ],
        "lojas": lojas,
        "faltam": faltam,
        "inventario_tuta": inventario_tuta,
        "acesso_versao": await _acesso_versao(session, mailbox, user),
    }


async def _conversas_abriveis(session: AsyncSession, user: User, ids: set[UUID]) -> set[UUID]:
    """As conversas de E-MAIL da ponte destes ids que a pessoa abre no
    /atendimento (quem vê, no escopo da equipe) — uma consulta, só a página."""
    if not ids or not acesso.pode_ver(user):
        return set()
    scope = await escopo_do_atendimento(session, user)
    c = AtendimentoConversa
    ficha = c.dados[separa_email.CHAVE_MAIL]["store_info_id"].astext
    linhas = (
        await session.execute(
            select(c.id, c.integration_id, ficha).where(
                c.id.in_(ids),
                separa_email.conversa_de_email_sql(c),
                mail_admin.filtro_conversa(user, c),
            )
        )
    ).all()
    # A loja da conversa: a integração ou — sem ela — a ficha da ponte (30/10/2026).
    fichas = {str(f) for f in scope.store_info_ids}
    return {
        i
        for i, integration_id, da_ficha in linhas
        if scope.unrestricted
        or (integration_id is not None and integration_id in scope.integration_ids)
        or (integration_id is None and da_ficha in fichas)
    }


def normalizar_busca(texto: str) -> str:
    """Busca sem acento/caixa, sem persistir conteúdo ou texto pesquisado."""
    normal = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join("".join(c for c in normal if not unicodedata.combining(c)).split())


def _coincide(item: dict[str, Any], busca: str) -> bool:
    # A pesquisa nunca compara o assunto bruto: o que não aparece no resumo
    # também não pode ser descoberto observando acertos ou páginas vazias.
    selo = item["selo"]
    visivel = " ".join(
        str(v or "")
        for v in (
            item.get("assunto"),
            item.get("de"),
            item.get("de_nome"),
            selo.get("rotulo"),
            selo.get("loja"),
            selo.get("plataforma"),
        )
    )
    return busca in normalizar_busca(visivel)


async def _resumos_da_pagina(
    session: AsyncSession,
    user: User,
    pagina: list,
    cad: rotear.Cadastro,
    selos_cache: dict[str, dict] | None = None,
) -> list[dict[str, Any]]:
    """Decifra só as linhas que já passaram pela autorização SQL."""
    mensagens = (
        {
            m.id: m
            for m in (
                await session.scalars(
                    select(MailMessage).where(MailMessage.id.in_([r.message_id for r in pagina]))
                )
            ).all()
        }
        if pagina
        else {}
    )
    chaves = {indice.canonica(r.chave, cad) for r in pagina}
    selos = selos_cache if selos_cache is not None else {}
    novas = chaves - selos.keys()
    if novas:
        selos.update(await rotulos(session, novas, cad))
    abriveis = await _conversas_abriveis(
        session, user, {r.conversa_id for r in pagina if r.conversa_id is not None}
    )

    itens = []
    for r in pagina:
        message = mensagens.get(r.message_id)
        if message is None:  # apagado agora há pouco
            continue
        seguro = r.selo == indice.SELO_SEGURANCA
        chave = indice.canonica(r.chave, cad)
        item: dict[str, Any] = {
            "id": str(r.message_id),
            "recebido_em": message.received_at,
            "direcao": message.direction,
            "tem_anexos": message.attachment_count > 0,
            "ponte": r.estado,
            "conversa_id": str(r.conversa_id) if r.conversa_id in abriveis else None,
            "selo": {**selos[chave], "chave": chave, "provavel": r.fonte == indice.FONTE_INDICE},
        }
        try:
            email = ponte.decifrar(message)
            lida = pastas.do_conteudo(email.conteudo)
            pasta_id = indice.chave_da_pasta(message.mailbox_id, lida)
            item.update(
                de=email.de or None,
                de_nome=email.de_nome or None,
                assunto=indice.ASSUNTO_DE_SEGURANCA if seguro else email.assunto,
                assunto_oculto=seguro,
                pasta={
                    "id": pasta_id,
                    "nome": indice.nome_da_pasta(lida),
                    "tipo": indice.tipo_da_chave(pasta_id),
                },
            )
        except Exception:  # noqa: BLE001 — o e-mail ilegível continua na lista, sem nada dele
            item.update(
                de=None,
                de_nome=None,
                assunto=indice.ASSUNTO_DE_SEGURANCA if seguro else "(não foi possível ler)",
                assunto_oculto=True,
                pasta={"id": r.pasta_chave, "nome": indice.NOME_ILEGIVEL, "tipo": "ilegivel"},
            )
        itens.append(item)
    return itens


@router.get("/mailboxes/{mailbox_id}/lista")
async def lista_da_caixa(
    mailbox_id: UUID,
    session: Session,
    user: MailReader,
    response: Response,
    pasta: str | None = Query(default=None, max_length=40),
    loja: list[str] | None = Query(default=None),
    antes: str | None = Query(default=None, max_length=64),
    q: str | None = Query(default=None, max_length=120),
    limite: int = Query(default=POR_PAGINA, ge=1, le=100),
) -> dict[str, Any]:
    mailbox = await readable_mailbox(session, mailbox_id, user)
    pasta, lojas, depois_de = _pasta(pasta), _lojas(loja), _antes(antes)
    busca = normalizar_busca(q or "")
    base, faltam = await indice.preparar(session, mailbox)
    await session.commit()
    if faltam:
        faltando = (
            indice._faltando(base, so_urgente=True)
            .where(
                mail_admin.filtro_da_caixa(user),
                mail_bridge_sync.visible_in_inventory(mailbox, MailMessage.id),
            )
            .subquery()
        )
        faltam = int(await session.scalar(select(func.count()).select_from(faltando)) or 0)

    caixa = indice.linhas_da_caixa(mailbox.id)
    consulta = select(caixa).where(
        mail_admin.filtro_da_caixa(user, caixa.c.message_id),
        mail_bridge_sync.visible_in_inventory(mailbox, caixa.c.message_id),
    )
    if pasta is not None:
        consulta = consulta.where(caixa.c.pasta_chave == pasta)
    if lojas is not None:
        consulta = consulta.where(caixa.c.chave.in_(_equivalentes(lojas, base.cad)))

    itens: list[dict[str, Any]] = []
    selos_cache: dict[str, dict] = {}
    ultimo, tem_mais = None, False
    tamanho = BUSCA_LOTE if busca else limite
    # Sem busca, conserva a mesma página e o mesmo cursor de antes.
    for _ in range(BUSCA_LOTES if busca else 1):
        pagina_sql = consulta
        if depois_de is not None:
            pagina_sql = pagina_sql.where(
                tuple_(caixa.c.recebido_em, caixa.c.message_id)
                < tuple_(
                    literal(depois_de[0], DateTime(timezone=True)), literal(depois_de[1], Uuid())
                )
            )
        linhas = (
            await session.execute(
                pagina_sql.order_by(caixa.c.recebido_em.desc(), caixa.c.message_id.desc()).limit(
                    tamanho + 1
                )
            )
        ).all()
        pagina = linhas[:tamanho]
        resumos = {
            item["id"]: item
            for item in await _resumos_da_pagina(session, user, pagina, base.cad, selos_cache)
        }
        tem_mais = len(linhas) > tamanho
        for pos, r in enumerate(pagina):
            ultimo = r
            item = resumos.get(str(r.message_id))
            if item is not None and (not busca or _coincide(item, busca)):
                itens.append(item)
            if len(itens) >= limite:
                tem_mais = pos + 1 < len(pagina) or tem_mais
                break
        if len(itens) >= limite or not tem_mais:
            break
        depois_de = (ultimo.recebido_em, ultimo.message_id) if ultimo else None
    response.headers["Cache-Control"] = "no-store"
    return {
        "itens": itens,
        "proximo": cursor(ultimo.recebido_em, ultimo.message_id)
        if ultimo is not None and tem_mais
        else None,
        "faltam": faltam,
    }
