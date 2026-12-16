"""O que o /api/atendimento/resumo ACRESCENTA à Caixa por origem (M-855 S, item 14; Prévia 152).

Nada do resumo de antes muda: só campos novos (a C = M-860 desenha a Caixa com eles).

- `lojas[].store_info_id`: a conta do Cadastros › Contas da loja. Liga pelo
  `store_info.integration_id`; sem ele, por plataforma + nome (a conta da loja OU o nome da
  integração — "Shopee Atlas" = jlas, "Shopee Marquezini" = mega), sem espaço e minúsculo.
  Sem ligação: None ("Sem conta").
- `contas`: TODAS as contas do Cadastros › Contas (ativas e arquivadas), mesmo sem conversa, com a
  soma do `nao_lidas_duoke` das lojas ligadas. `nao_lidas_arquivadas` = a soma das arquivadas.
  Quem não vê todas as equipes só vê as contas dele (`scope.store_info_ids`). `equipe_nome` = o
  Nome do cadastro das equipes (M-926); o código que não está no cadastro vai sem nome.
- `redes`: uma linha por (marca com a flag `atendimento_redes`, rede) — as contas da marca em
  Marcas x redes sociais; `ligado` = alguma delas está na barra (o Atendimento lê).
- `sites`: um por e-mail da lista das marcas com `atendimento_sites`; `ligado` = o domínio é de um
  site que o Atendimento lê (charlots.com.br, uranyx.com.br); o número do site vai na caixa
  sac@<domínio> (sem ela na lista, no primeiro e-mail do site: a M-874 deixa tirar a caixa).
- `whatsapp`: os telefones do Zap (as linhas; telefone do Celular ainda sem linha entra sem id);
  `ligado` = número da Meta com canal; o número vem da loja daquele canal.
Só lê (nunca grava: o /resumo roda a cada 30 s em cada aba).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoZapNumero, Cadastro, CadastroTipo, Marca, RedeSocial, StoreInfo
from app.models.atendimento_zap_linha import AtendimentoZapLinha
from app.models.rede_social_cadastro import RedeSocialCadastro
from app.schemas.atendimento import (
    ContaAtendimentoOut,
    LojaResumoOut,
    RedeAtendimentoOut,
    SiteAtendimentoOut,
    ZapAtendimentoOut,
)
from app.services import imagens_publicas, marca_listas
from app.services.atendimento import zap_linhas
from app.services.atendimento.constantes import SITES, URL_SITE
from app.services.equipes import equipes_do_cadastro
from app.services.plataformas import APELIDOS


def _norm(s: str | None) -> str:
    return "".join((s or "").split()).lower()


def _plat(p: str | None) -> str:
    c = (p or "").strip().lower()
    return APELIDOS.get(c, c)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.").lower()


# Domínio do e-mail → o site que o Atendimento lê ("charlots.com.br" → "charlots").
SITE_DO_DOMINIO: dict[str, str] = {_host(URL_SITE[s]): s for s in SITES if s in URL_SITE}


def ligar_lojas(lojas: list[LojaResumoOut], contas: list[Any]) -> None:
    """Põe o `store_info_id` em cada loja de marketplace (as externas ficam None)."""
    por_integracao: dict[UUID, Any] = {}
    por_nome: dict[tuple[str, str], Any] = {}
    # A ativa ganha da arquivada quando o nome repete.
    for c in sorted(contas, key=lambda c: c.archived_at is None):
        if c.integration_id is not None:
            por_integracao[c.integration_id] = c
        if _norm(c.account_name):
            por_nome[(_plat(c.platform), _norm(c.account_name))] = c
    for lj in lojas:
        if lj.externo_ref or lj.rede_social_id:
            continue
        c = por_integracao.get(lj.integration_id) if lj.integration_id is not None else None
        plat = _plat(lj.plataforma)
        for nome in (lj.conta, lj.integracao):
            if c is None and _norm(nome):
                c = por_nome.get((plat, _norm(nome)))
        lj.store_info_id = c.id if c is not None else None


def _numero_dos_sites(sites: list[SiteAtendimentoOut], duoke_do_site: dict[str, int]) -> None:
    """O número do site vai numa linha só: a caixa SAC dele (sac@<domínio>). Sem ela na lista (a
    M-874 deixa tirar a caixa), no primeiro e-mail do site: conversa não lida nunca some da Caixa,
    e o número nunca conta duas vezes (o mesmo site em duas marcas)."""
    por_site: dict[str, list[SiteAtendimentoOut]] = {}
    for s in sites:
        if s.externo_ref:
            por_site.setdefault(s.externo_ref, []).append(s)
    for ref, linhas in por_site.items():
        da_caixa = [s for s in linhas if s.email.partition("@")[0] == "sac"]
        primeira = min(da_caixa or linhas, key=lambda s: (s.email, s.marca))
        primeira.nao_lidas_duoke = duoke_do_site.get(ref, 0)


async def acrescentar(session: AsyncSession, out: Any, scope: Any) -> None:
    """Preenche os campos novos do ResumoOut `out` (lojas já montadas)."""
    contas = list((await session.execute(select(StoreInfo))).scalars())
    ligar_lojas(out.lojas, contas)
    duoke_da_conta: dict[UUID, int] = {}
    for lj in out.lojas:
        if lj.store_info_id is not None:
            duoke_da_conta[lj.store_info_id] = duoke_da_conta.get(lj.store_info_id, 0) + int(
                lj.nao_lidas_duoke or 0
            )
    if not getattr(scope, "unrestricted", True):
        visiveis = set(getattr(scope, "store_info_ids", set()) or set())
        contas = [c for c in contas if c.id in visiveis]
    nome_da = {e["id"]: e["nome"] for e in await equipes_do_cadastro(session)}
    out.contas = [
        ContaAtendimentoOut(
            id=c.id,
            account_name=c.account_name,
            plataforma=_plat(c.platform),
            sales_team=c.sales_team,
            equipe_nome=nome_da.get(c.sales_team),
            arquivada=c.archived_at is not None,
            nao_lidas_duoke=duoke_da_conta.get(c.id, 0),
        )
        for c in sorted(contas, key=lambda c: (_plat(c.platform), _norm(c.account_name)))
    ]
    out.nao_lidas_arquivadas = sum(c.nao_lidas_duoke for c in out.contas if c.arquivada)

    duoke_da_rede: dict[UUID, int] = {}
    duoke_do_site: dict[str, int] = {}
    for lj in out.lojas:
        n = int(lj.nao_lidas_duoke or 0)
        if lj.rede_social_id is not None:
            duoke_da_rede[lj.rede_social_id] = duoke_da_rede.get(lj.rede_social_id, 0) + n
        if lj.externo_ref:
            # A barra junta as externas pela origem (site:x, zap:<pnid>); o canal_id fica None.
            duoke_do_site[lj.externo_ref] = duoke_do_site.get(lj.externo_ref, 0) + n
    lidas = set(duoke_da_rede)
    for c in getattr(out, "canais", []) or []:
        if getattr(c, "rede_social_id", None) is not None:
            lidas.add(c.rede_social_id)

    marcas = list((await session.execute(select(Marca).order_by(Marca.nome))).scalars())
    cadastro = {r.codigo: r for r in (await session.execute(select(RedeSocialCadastro))).scalars()}

    # REDES
    com_redes = {m.id: m for m in marcas if m.atendimento_redes}
    redes_out: list[RedeAtendimentoOut] = []
    if com_redes:
        contas_rede = list(
            (
                await session.execute(
                    select(RedeSocial).where(
                        RedeSocial.marca_id.in_(list(com_redes)), RedeSocial.ativo.is_(True)
                    )
                )
            ).scalars()
        )
        grupos: dict[tuple[UUID, str], list[RedeSocial]] = {}
        for r in contas_rede:
            grupos.setdefault((r.marca_id, r.plataforma), []).append(r)
        for (marca_id, codigo), rs in grupos.items():
            cad = cadastro.get(codigo)
            ligadas = [r.id for r in rs if r.id in lidas]
            redes_out.append(
                RedeAtendimentoOut(
                    marca_id=marca_id,
                    marca=com_redes[marca_id].nome,
                    rede=codigo,
                    rede_nome=cad.nome if cad is not None else codigo,
                    simbolo=imagens_publicas.caminho_simbolo_rede(cad) if cad is not None else None,
                    rede_social_id=(ligadas or [r.id for r in rs])[0],
                    rede_social_ids=[r.id for r in rs],
                    ligado=bool(ligadas),
                    nao_lidas_duoke=sum(duoke_da_rede.get(r.id, 0) for r in rs),
                )
            )
    out.redes = sorted(redes_out, key=lambda r: (_norm(r.marca), _norm(r.rede_nome)))

    # SITES
    com_sites = [m for m in marcas if m.atendimento_sites]
    caixas = await marca_listas.caixas_por_marca(session, [m.id for m in com_sites])
    sites_out: list[SiteAtendimentoOut] = []
    for m in com_sites:
        cx = caixas.get(m.id, {})
        for email in marca_listas.emails_da_marca(m, cx):
            dominio = email.partition("@")[2]
            site = SITE_DO_DOMINIO.get(dominio)
            ref = f"site:{site}" if site else None
            sites_out.append(
                SiteAtendimentoOut(
                    email=email,
                    marca_id=m.id,
                    marca=m.nome,
                    caixa=marca_listas.caixa_do_email(m, cx, email),
                    ligado=site is not None,
                    externo_ref=ref,
                    nao_lidas_duoke=0,
                )
            )
    _numero_dos_sites(sites_out, duoke_do_site)
    out.sites = sorted(sites_out, key=lambda s: s.email)

    # WHATSAPP
    linhas = list((await session.execute(select(AtendimentoZapLinha))).scalars())
    numeros = {
        zap_linhas.digitos(n.display_phone_number): n
        for n in (await session.execute(select(AtendimentoZapNumero))).scalars()
    }
    marca_do_tel = {zap_linhas.digitos(m.sac_fone): m for m in marcas if m.sac_fone}
    tels = {ln.telefone for ln in linhas}
    fones = (
        (await session.execute(select(Cadastro.codigo).where(Cadastro.tipo == CadastroTipo.FONE)))
        .scalars()
        .all()
    )
    virtuais = sorted({zap_linhas.digitos(f) for f in fones} - tels - {""})
    zap_out: list[ZapAtendimentoOut] = []
    for tel, linha in [*((ln.telefone, ln) for ln in linhas), *((t, None) for t in virtuais)]:
        n = numeros.get(tel)
        m = marca_do_tel.get(tel)
        logo_url, logo_fundo = marca_listas.logo_da_tela(m) if m is not None else (None, None)
        canal_id = n.canal_id if n is not None else None
        ref = f"zap:{n.phone_number_id}" if n is not None else None
        zap_out.append(
            ZapAtendimentoOut(
                id=linha.id if linha is not None else None,
                telefone=tel,
                final=tel[-4:],
                nome=linha.nome if linha is not None else None,
                simbolo=imagens_publicas.caminho_simbolo_zap(linha) if linha is not None else None,
                marca_logo_url=logo_url,
                marca_logo_fundo=logo_fundo,
                ligado=canal_id is not None,
                canal_id=canal_id,
                externo_ref=ref,
                nao_lidas_duoke=duoke_do_site.get(ref, 0) if ref else 0,
            )
        )
    out.whatsapp = sorted(zap_out, key=lambda z: (z.nome is None, z.nome or "", z.telefone))

    if not getattr(scope, "unrestricted", True):
        _so_o_que_a_pessoa_ve(out, scope)


def _so_o_que_a_pessoa_ve(out: Any, scope: Any) -> None:
    """Quem não é admin: as MESMAS réguas da barra (services/atendimento/escopo.py) — as redes só
    com a permissão de Redes sociais; o site só com a dos Sites e só nas caixas SAC/Laudo (a Admin
    nunca); o WhatsApp só os números (canais) que a pessoa vê."""
    if not getattr(scope, "redes", False):
        out.redes = []
    caixas = {str(c).lower() for c in (getattr(scope, "sites_caixas", None) or ())}
    out.sites = [x for x in out.sites if caixas and (x.caixa or "") in caixas]
    canais = set(getattr(scope, "canal_ids", None) or ())
    out.whatsapp = [z for z in out.whatsapp if z.canal_id is not None and z.canal_id in canais]
