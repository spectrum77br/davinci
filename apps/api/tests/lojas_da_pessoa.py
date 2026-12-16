"""Ajudante dos testes: as contas do atendimento de uma pessoa (30/10/2026; M-962, 15/12/2026).

Quem não é admin vê no atendimento e na Garantia só as contas das Equipes dele
(`services/atendimento/escopo.py`). Os testes que usam um não-admin que lê dão a ele as contas
do cenário por aqui: cada conta sem equipe ganha uma só dela, e a pessoa entra nas equipes das
contas dela. Assim a conta de uma pessoa não arrasta a de outra.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AtendimentoCanal,
    AtendimentoZapNumero,
    Cadastro,
    Equipe,
    Integration,
    StoreInfo,
    User,
)
from app.services.atendimento import canais_externos
from app.services.mail_atendimento import rotear

CAIXA = {"atendimento_caixa": {"view": True, "edit": False, "delete": False}}
VE_ZAP = {**CAIXA, "atendimento_zap": {"view": True, "edit": False, "delete": False}}
RESPONDE_ZAP = {**CAIXA, "atendimento_zap": {"view": True, "edit": True, "delete": False}}
VE_REDES = {**CAIXA, "atendimento_redes": {"view": True, "edit": False, "delete": False}}


def chave(tipo: str, ident) -> str:
    """ "i:" integração, "f:" ficha de Cadastros › Contas, "c:" canal sem integração."""
    return f"{tipo}:{str(ident).lower()}"


async def _ficha(db: AsyncSession, quem: User, tipo: str, ident: UUID) -> StoreInfo:
    """A ficha da conta; a integração ou o canal sem ficha ganha uma com o nome dele."""
    if tipo == "f":
        return await db.get(StoreInfo, ident)
    if tipo == "i":
        for fid, iid in (await rotear.integracoes_das_fichas(db)).items():
            if iid == ident:
                ficha = await db.get(StoreInfo, fid)
                if ficha.archived_at is None:
                    return ficha
        integ = await db.get(Integration, ident)
        plataforma = getattr(integ.platform, "value", integ.platform)
        ficha = StoreInfo(
            user_id=quem.id, platform=plataforma, account_name=integ.name, integration_id=ident
        )
    else:
        canal = await db.get(AtendimentoCanal, ident)
        nome = ((canal.cursor or {}).get("robo") or {}).get("loja")
        nome = nome or canais_externos.nome_do_canal(canal)
        for achada in (
            await db.execute(select(StoreInfo).where(StoreInfo.account_name == nome))
        ).scalars():
            if rotear.plataforma_da_ficha(achada.platform) == canal.plataforma:
                return achada
        ficha = StoreInfo(user_id=quem.id, platform=canal.plataforma, account_name=nome)
    db.add(ficha)
    await db.flush()
    return ficha


async def _com_equipe(db: AsyncSession, ficha: StoreInfo) -> int:
    if ficha.sales_team is None:
        numero = max(800, (await db.scalar(select(func.max(Equipe.numero)))) or 0) + 1
        db.add(Equipe(id=numero + 100, numero=numero, nome=f"Equipe de teste {numero}"))
        await db.flush()
        ficha.sales_team, ficha.commercial_team = numero + 100, numero
    return ficha.sales_team


async def dar_lojas(db: AsyncSession, user: User, *lojas) -> None:
    """Dá à pessoa as contas: a chave pronta ("i:"/"f:"/"c:") ou a integração (o objeto ou o id).
    As que ela já tem ficam."""
    equipes = set(user.sales_teams or ())
    for loja in lojas:
        tipo, _, ident = (
            loja if isinstance(loja, str) else chave("i", getattr(loja, "id", loja))
        ).partition(":")
        equipes.add(await _com_equipe(db, await _ficha(db, user, tipo, UUID(ident))))
    user.sales_teams = sorted(equipes)
    await db.commit()


async def dar_todas_as_lojas(db: AsyncSession, user: User) -> None:
    """Todas as integrações e fichas que existem agora (o leitor de antes, que via tudo)."""
    fichas = (await db.execute(select(StoreInfo.id))).scalars().all()
    integracoes = (await db.execute(select(Integration.id))).scalars().all()
    await dar_lojas(db, user, *(chave("f", f) for f in fichas), *integracoes)


async def ligar_o_numero(
    db: AsyncSession, canal: AtendimentoCanal, telefone: str, *fichas: StoreInfo, marca_id=None
) -> AtendimentoZapNumero:
    """O telefone do canal "zap:<phone_number_id>", no Celular das `fichas` (sem nenhuma, o número
    existe em Cadastros › Contas › Celular sem conta)."""
    from tests import zap_apoio

    numero = await db.scalar(
        select(AtendimentoZapNumero).where(AtendimentoZapNumero.canal_id == canal.id)
    )
    if numero is None:
        _, _, numero = await zap_apoio.cadastrar(
            db, pnid=canal.externo_ref.removeprefix("zap:"), display=telefone, com_canal=False
        )
        numero.canal_id = canal.id
    numero.display_phone_number, numero.marca_id = telefone, marca_id
    if await db.scalar(select(Cadastro.id).where(Cadastro.codigo == telefone)) is None:
        db.add(Cadastro(tipo="fone", codigo=telefone))
    for ficha in fichas:
        ficha.phone = telefone
    await db.commit()
    return numero
