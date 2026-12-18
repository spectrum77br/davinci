"""M-748 a M-751 (Prévia 142, Partes C a F): as regras da tabela nova de reembolsos.

O pedido do dono (11/12/2026), letra por letra no que importa:
- "crie uma subaba reembolsos dentro de pedidos" com "Centro de custo, pedido, tipo do reembolso,
  valor, contas, observações";
- "o prejuizo é um valor negativo"; "valor positivo gera contas a receber, negativo gera contas a
  pagar"; "coloque uma opçao para extornar contas"; "o processo vale funcionar para os novos";
- "a coluna reembolso passa a somar todos os reembolsos dos pedidos".

COMO A TABELA NOVA É ALIMENTADA
1. A tela: o + Incluir da subaba e o "Incluir reembolso" da janela do pedido (`origem` 'tela').
2. A migração (scripts/reembolsos_migrar, à parte, com prévia): cada linha da tela antiga
   (`refunds`) vira uma ou duas linhas ANTIGAS (`origem` 'migrado'): só Prejuízo → Valor =
   −Prejuízo; só Reembolso → Valor = Reembolso; os dois → duas linhas ("Prejuízo" e "Reembolso da
   plataforma"). A migração grava a virada (`reembolso_virada`).
3. Depois da virada, o que continua nascendo na tabela antiga (frete, extravio, sucata, reembolso ao
   cliente do Atendimento, custo da Garantia) é trazido para cá como linha NOVA (`em_dia`): a
   tabela antiga segue sendo gravada por esses lançamentos porque o Valuation e a Garantia ainda
   leem de lá. A Conciliação e a Margem leem as duas, sem contar as cópias duas vezes: a regra do
   que desconta é de services/reembolso_sync (15/12/2026).
4. O custo da Manutenção (`devolutions.custo_manutencao`) é uma linha por lançamento
   (`lancamento_id`): mudar o custo muda o Valor da mesma linha; com conta aberta, recusa
   ("estorne a conta antes"). A linha gêmea que a Devolução grava na tabela antiga não entra de
   novo.

A COLUNA CONTAS (`estado`)
  sem_valor   "—"            sem valor: não gera conta
  antigo      "—"            linha migrada não finalizada: não gera conta
  finalizado  "Finalizado"   linha migrada finalizada (não estorna)
  gerar       "Gerar conta"  nova, sem conta
  pagar       "A pagar"      nova, com conta em Contas › Pagar
  receber     "A receber"    nova, com conta em Contas › Receber
Financeiro › Contas (M-727) ainda não tem a baixa da conta: quando tiver, a conta paga vira
"Finalizado" aqui (`estado`), sem mudar a tabela.

M-1107 (Financeiro passo 3, 18/12/2026): a conta sai pela porta única (financeiro_lancar
.criar_conta) com a empresa da loja do pedido (relido pelo número do sistema; sem pedido ou loja,
a recusa; lojas de empresas diferentes, vazia), a categoria da Regra de lançamento (pagar = a de
pagar, receber = a de receber), o centro do reembolso e a origem 'reembolso' + o id do reembolso.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import HTTPException
from sqlalchemy import Text, cast, delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.deps.team_scope import TeamScope, clausula_conta
from app.models import BlingOrder, Devolution, Refund, Store
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.pedido_situacao import SITUACOES_DA_CARGA
from app.models.reembolso import ORIGEM_MIGRADO, Reembolso, ReembolsoTipo, ReembolsoVirada
from app.services import financeiro_agentes as cadastro
from app.services import financeiro_juncoes, financeiro_lancar
from app.services import pedido_manutencao as pm
from app.services.nfse.texto import cnpj_valido, normalizar_documento
from app.services.reembolso_sync import muda_a_conta, sync_reembolso_for_pedido

logger = structlog.get_logger()

BRT = ZoneInfo("America/Sao_Paulo")
CENTAVO = Decimal("0.01")
# M-1107: a junção da Regra de lançamento e a origem da conta gerada (origem_id = o reembolso).
JUNCAO = "reembolsos"
ORIGEM_CONTA = "reembolso"
VALOR_MAX = Decimal("999999999.99")
VALOR_INVALIDO = "Valor inválido. Use o formato 1.500,00 ou -50,00."
TIPO_MANUTENCAO = "Manutenção"
CONDICAO_MANUTENCAO = "Manutenção"
OBS_MANUTENCAO = "Manutenção"
# M-833 (13/12/2026, "Não existe mais tipo de reembolso. A situação gera um reembolso."): a Situação
# do reembolso, de Cadastros › Pedidos › Situação, em A–Z. Fora dela o servidor recusa; vazia = "—"
# (frete, acerto com o cliente, as linhas antigas e as automáticas da regra antiga).
SITUACOES_DO_REEMBOLSO: dict[int, str] = {
    i: SITUACOES_DA_CARGA[i] for i in (83953, 84677, 83956, 83960, 545902)
}
SEM_SITUACAO = "—"
SITUACAO_INVALIDA = (
    "Situação inválida: escolha Entregue, Manutenção, Perdimento, Problemas, Resolvido ou"
    " — (sem situação)."
)
ROTULO_PREJUIZO = "Prejuízo"
ROTULO_REEMBOLSO = "Reembolso da plataforma"
TEM_CONTA = "Este reembolso tem conta em Financeiro › Contas: estorne a conta antes."
# De quanto em quanto tempo a leitura traz os lançamentos automáticos (e a folga para o lançamento
# que começou antes e gravou depois).
SINCRONIA_S = 120
FOLGA = timedelta(minutes=10)
_TRAVA_SINCRONIA = 74874901

# O Cliente da conta a receber (Cadastros › Financeiro › Cliente, carga da M-747).
CLIENTE_DA_PLATAFORMA = {
    "ml": "Mercado Livre",
    "mercado": "Mercado Livre",
    "meli": "Mercado Livre",
    "mercado livre": "Mercado Livre",
    "mercadolivre": "Mercado Livre",
    "shopee": "Shopee",
    "amazon": "Amazon",
    "tiktok": "TikTok Shop",
    "tiktok shop": "TikTok Shop",
    "tiktokshop": "TikTok Shop",
}
OUTRAS_PLATAFORMAS = {
    "temu": "Temu",
    "shein": "Shein",
    "magalu": "Magalu",
    "carrefour": "Carrefour",
    "aliexpress": "AliExpress",
    "netshoes": "Netshoes",
    "site": "Site",
}

TEXTO_DO_ESTADO = {
    "sem_valor": "—",
    "antigo": "—",
    "finalizado": "Finalizado",
    "gerar": "Gerar conta",
    "pagar": "A pagar",
    "pago": "Pago",
    "receber": "A receber",
}


def recusa(codigo: str, mensagem: str, status: int = 422, **mais: Any) -> HTTPException:
    return HTTPException(
        status, detail={"code": codigo, "mensagem": mensagem, "message": mensagem, **mais}
    )


# ------------------------------------------------------------------------------ o que é PURO


def _txt(v: Any) -> str:
    return str(v or "").strip()


def chave(nome: str | None) -> str:
    """Sem acento e sem maiúscula ("Logistica" = "Logística")."""
    sem = unicodedata.normalize("NFKD", _txt(nome))
    return "".join(c for c in sem if not unicodedata.combining(c)).casefold()


_VALOR = re.compile(r"-?(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?")


def valor_da_tela(texto: Any) -> Decimal:
    """ "1.500,00" → 1500.00; "-50,00" → -50.00. Zero, vazio ou fora do formato: recusa."""
    s = _txt(texto).replace("R$", "").replace(" ", "")
    if s.startswith("+"):
        s = s[1:]
    if not _VALOR.fullmatch(s):
        raise recusa("valor_invalido", VALOR_INVALIDO)
    v = Decimal(s.replace(".", "").replace(",", "."))
    if v == 0 or abs(v) > VALOR_MAX:
        raise recusa("valor_invalido", VALOR_INVALIDO)
    return v.quantize(CENTAVO)


def brl(v: Decimal | float | None) -> str:
    """1234.5 → "1.234,50"; -50 → "-50,00"."""
    d = Decimal(str(v or 0)).quantize(CENTAVO)
    inteiro, _, cent = f"{abs(d):.2f}".partition(".")
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return ("-" if d < 0 else "") + ".".join(grupos) + "," + cent


def _dec(v: Any) -> Decimal:
    if v is None:
        return Decimal("0.00")
    return Decimal(str(round(float(v), 2))).quantize(CENTAVO)


def plataforma_de(
    marketplace: Any = None, escrita: str | None = None, conta: str | None = None
) -> str | None:
    """O nome da plataforma do pedido: o marketplace da loja; sem ele, o que a linha antiga
    escreveu; sem os dois, a 1ª palavra da conta ("Shopee ATV", "ML Marquezini")."""
    palavras = _txt(conta).split()
    candidatos = (
        _txt(getattr(marketplace, "value", marketplace)),
        _txt(escrita),
        palavras[0] if palavras else "",
    )
    for c in candidatos:
        k = chave(c)
        if k in CLIENTE_DA_PLATAFORMA:
            return CLIENTE_DA_PLATAFORMA[k]
        if k in OUTRAS_PLATAFORMAS:
            return OUTRAS_PLATAFORMAS[k]
    return None


_CHAMADO_URL = re.compile(r"/cases/detail/\D*(\d+)")


def chamado_da_url(url: str | None) -> str | None:
    achado = _CHAMADO_URL.search(_txt(url))
    return achado.group(1) if achado else None


@dataclass(frozen=True)
class Parte:
    nome: str  # 'prejuizo' | 'reembolso' | 'vazio'
    valor: Decimal | None
    rotulo: str | None  # só quando a linha antiga tem os dois valores


def partes_do_antigo(prejuizo: Any, reembolso: Any) -> list[Parte]:
    """As linhas novas de UMA linha antiga (M-749, item 1)."""
    p, r = _dec(prejuizo), _dec(reembolso)
    dois = p != 0 and r != 0
    partes = []
    if p != 0:
        partes.append(Parte("prejuizo", -p, ROTULO_PREJUIZO if dois else None))
    if r != 0:
        partes.append(Parte("reembolso", r, ROTULO_REEMBOLSO if dois else None))
    return partes or [Parte("vazio", None, None)]


def ref_do_antigo(refund_id: Any, parte: str) -> str:
    return f"refund:{refund_id}:{parte}"


def ref_do_lancamento(lancamento_id: Any) -> str:
    return f"devolucao:{lancamento_id}"


def _da_garantia(r: Refund) -> bool:
    return _txt(r.motivo).startswith("Garantia ")


def gemeo_da_manutencao(r: Refund) -> bool:
    """A linha que a Devolução grava sozinha na tabela antiga para o custo da Manutenção: aqui o
    custo é a linha do lançamento (`lancamento_id`), então ela não entra de novo."""
    return chave(r.tipo) == chave(TIPO_MANUTENCAO) and r.created_by is None and not _da_garantia(r)


def observacoes_do_antigo(r: Refund, parte: Parte) -> str | None:
    pedacos = [
        _txt(r.motivo) if _da_garantia(r) else "",
        parte.rotulo or "",
        _txt(r.observacao),
    ]
    return " · ".join(p for p in pedacos if p) or None


def estado(r: Reembolso, conta: FinanceiroConta | None = None) -> str:
    if r.valor is None or r.valor == 0:
        return "sem_valor"
    if r.origem == ORIGEM_MIGRADO:
        return "finalizado" if r.finalizado else "antigo"
    if r.conta_id is not None and conta is not None:
        if conta.pago_em is not None:
            return "pago"
        return "receber" if conta.tipo == "receber" else "pagar"
    return "gerar"


def dica_do_estado(
    est: str, r: Reembolso, conta: FinanceiroConta | None, agente: str | None
) -> str:
    if est == "sem_valor":
        return "Sem valor: não gera conta"
    if est == "antigo":
        return "Reembolso antigo: não gera conta"
    if est == "finalizado":
        return "já foi pago ou recebido (não estorna)"
    if est == "pago":
        pago = conta.pago_em.strftime("%d/%m/%Y") if conta and conta.pago_em else "—"
        return f"{agente or '—'} · pago em {pago} (não estorna)"
    if est == "gerar":
        onde = "Pagar" if (r.valor or 0) < 0 else "Receber"
        sinal = "negativo" if (r.valor or 0) < 0 else "positivo"
        return f"Valor {sinal}: clique para gerar em Contas › {onde}"
    quando = conta.vencimento.strftime("%d/%m/%Y") if conta and conta.vencimento else "—"
    return f"{agente or '—'} · vencimento {quando} · clique para estornar"


def observacao_da_conta(situacao: str | None, pedido: str | None, chamado: str | None) -> str:
    """M-833: "Reembolso <Situação> · pedido N · Chamado X"; sem situação,
    "Reembolso — · pedido N"."""
    texto = f"Reembolso {situacao or SEM_SITUACAO} · pedido {pedido or 'interno'}"
    return f"{texto} · Chamado {chamado}" if chamado else texto


def nome_da_situacao(situacao_id: int | None) -> str | None:
    """O nome da Situação do reembolso; None (a "—") sem situação."""
    return SITUACOES_DO_REEMBOLSO.get(situacao_id) if situacao_id is not None else None


def situacao_do_reembolso(situacao_id: Any) -> int | None:
    """A Situação que a tela (ou o código) mandou, conferida: None passa (a "—"); fora da lista,
    recusa 422 `situacao_invalida`."""
    if situacao_id is None:
        return None
    if isinstance(situacao_id, bool):
        raise recusa("situacao_invalida", SITUACAO_INVALIDA)
    try:
        i = int(str(situacao_id).strip()) if isinstance(situacao_id, str) else int(situacao_id)
    except (TypeError, ValueError, OverflowError):  # OverflowError: o Infinity do JSON
        raise recusa("situacao_invalida", SITUACAO_INVALIDA) from None
    if i not in SITUACOES_DO_REEMBOLSO or (isinstance(situacao_id, float) and situacao_id != i):
        raise recusa("situacao_invalida", SITUACAO_INVALIDA)
    return i


def observacao_com_tipo(tipo: str | None, obs: str | None) -> str | None:
    """M-833, item 5 e 6: o nome do tipo antigo no COMEÇO da Observação — "<tipo>" se ela está
    vazia, senão "<tipo> · <texto>"; a que já começa pelo tipo fica como está; sem tipo, igual.
    (A migration 0634 faz o mesmo nas linhas que já existiam.)"""
    t, o = _txt(tipo), _txt(obs)
    if not t or o.startswith(t):
        return o or None
    return f"{t} · {o}" if o else t


def hoje() -> date:
    return datetime.now(BRT).date()


# ------------------------------------------------------------------------------ os pedidos


@dataclass
class Pedido:
    numero: str  # o do sistema (bling_orders.numero)
    numeroloja: str | None = None  # o do marketplace
    data: datetime | None = None
    marketplace: Any = None
    apelido: str | None = None
    skus: list[str] = field(default_factory=list)
    # M-1107: as lojas ligadas às linhas do pedido e a empresa (Cadastros › Empresas) de cada uma.
    lojas: set[UUID] = field(default_factory=set)
    empresas: set[UUID | None] = field(default_factory=set)

    @property
    def do_marketplace(self) -> str | None:
        n = _txt(self.numeroloja)
        return n if n and n != self.numero else None


async def pedidos_por_numero(session: AsyncSession, numeros: Iterable[str]) -> dict[str, Pedido]:
    """{número do sistema: o pedido}, numa consulta (as linhas de item repetem o cabeçalho)."""
    alvo = sorted({_txt(n) for n in numeros} - {""})
    if not alvo:
        return {}
    s3 = aliased(Store)
    loja = (
        select(s3.id)
        .where(cast(s3.bling_store_id, Text) == BlingOrder.loja)
        .limit(1)
        .scalar_subquery()
    )
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.numeroloja,
                BlingOrder.data,
                Store.marketplace,
                Store.apelido_override,
                BlingOrder.item_codigo,
                Store.id,
                Store.company_id,
            )
            .outerjoin(Store, Store.id == func.coalesce(BlingOrder.store_id, loja))
            .where(BlingOrder.numero.in_(alvo))
            .order_by(BlingOrder.numero, BlingOrder.item_index, BlingOrder.id)
        )
    ).all()
    out: dict[str, Pedido] = {}
    for numero, numeroloja, data, marketplace, apelido, sku, loja_id, empresa in linhas:
        p = out.get(numero)
        if p is None:
            p = out[numero] = Pedido(numero, numeroloja, data, marketplace, apelido)
        if _txt(sku) and _txt(sku) not in p.skus:
            p.skus.append(_txt(sku))
        if loja_id is not None:
            p.lojas.add(loja_id)
            p.empresas.add(empresa)
    return out


MSG_SEM_LOJA = "O pedido não tem loja ligada: não dá para saber a empresa."


async def empresa_do_pedido(session: AsyncSession, numero: str | None) -> UUID | None:
    """M-1107 (3): a empresa da conta do reembolso = a da loja do pedido (Store.company_id), relida
    pelo número do sistema. Sem pedido ou sem loja: a recusa. Lojas de empresas diferentes no mesmo
    número (ou loja sem empresa): vazia."""
    p = (await pedidos_por_numero(session, [numero or ""])).get(_txt(numero))
    if p is None or not p.lojas:
        raise recusa("sem_loja", MSG_SEM_LOJA)
    return next(iter(p.empresas)) if len(p.empresas) == 1 else None


async def achar_pedido(session: AsyncSession, numero: str) -> Pedido | None:
    """O pedido pelo número da tela: o do marketplace; sem achar, o do sistema."""
    n = _txt(numero)
    if not n:
        return None
    do_sistema = (
        await session.execute(
            select(BlingOrder.numero)
            .where(or_(BlingOrder.numeroloja == n, BlingOrder.numero == n))
            .order_by((BlingOrder.numeroloja == n).desc(), BlingOrder.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if do_sistema is None:
        return None
    return (await pedidos_por_numero(session, [do_sistema])).get(do_sistema)


async def documento_do_cliente(session: AsyncSession, pedido: Pedido) -> str | None:
    """O CPF/CNPJ do cliente do pedido (só dígitos, e só o que vale), para o formulário já vir com ele
    (Eduardo, 15/12/2026: "deixa para colocar o nome, e o cpf já vem automático"). O nome a pessoa
    digita: o do pedido é o de quem recebe a entrega, e nem sempre é o do dono do CPF. O número do
    sistema pode se repetir entre anos: com mais de uma compra nele, nada (podia ser o da outra)."""
    linhas = (
        await session.execute(
            select(BlingOrder.documento_destinatario, BlingOrder.numeroloja)
            .where(BlingOrder.numero == pedido.numero)
            .order_by(BlingOrder.item_index, BlingOrder.id)
        )
    ).all()
    if len({_txt(compra) for _documento, compra in linhas}) > 1:
        return None
    documentos = (normalizar_documento(documento) for documento, _compra in linhas)
    return next((d for d in documentos if cadastro.cpf_certo(d) or cnpj_valido(d)), None)


async def centros_por_sku(session: AsyncSession, skus: Iterable[str]) -> dict[str, CentroCusto]:
    """{código: o Centro de custo do produto} (o do cadastro; sem ele, pelo começo do código)."""
    nomes = await pm.centros_das_pecas(session, skus)
    chaves = {n.lower() for n in nomes.values() if n}
    if not chaves:
        return {}
    centros = (
        (
            await session.execute(
                select(CentroCusto).where(func.lower(CentroCusto.nome).in_(sorted(chaves)))
            )
        )
        .scalars()
        .all()
    )
    por_nome = {c.nome.lower(): c for c in centros}
    return {sku: por_nome[n.lower()] for sku, n in nomes.items() if n and n.lower() in por_nome}


async def centros_do_pedido(session: AsyncSession, pedido: Pedido) -> list[CentroCusto]:
    """Os centros de custo dos produtos do pedido, sem repetir, na ordem dos itens."""
    por_sku = await centros_por_sku(session, pedido.skus)
    out: list[CentroCusto] = []
    for sku in pedido.skus:
        c = por_sku.get(sku)
        if c is not None and all(c.id != x.id for x in out):
            out.append(c)
    return out


# ------------------------------------------------------------------------------ a leitura


async def tipos(session: AsyncSession) -> list[ReembolsoTipo]:
    linhas = (await session.execute(select(ReembolsoTipo))).scalars().all()
    return sorted(linhas, key=lambda t: chave(t.nome))


async def _mapas(session: AsyncSession, linhas: Sequence[Reembolso]) -> dict[str, dict]:
    ids_conta = {r.conta_id for r in linhas if r.conta_id}
    contas = (
        {
            c.id: c
            for c in (
                await session.execute(
                    select(FinanceiroConta).where(FinanceiroConta.id.in_(ids_conta))
                )
            ).scalars()
        }
        if ids_conta
        else {}
    )
    ids_agente = {c.agente_id for c in contas.values() if c.agente_id}
    agentes = (
        dict(
            (
                await session.execute(
                    select(FinanceiroAgente.id, FinanceiroAgente.nome).where(
                        FinanceiroAgente.id.in_(ids_agente)
                    )
                )
            ).all()
        )
        if ids_agente
        else {}
    )
    ids_centro = {r.centro_custo_id for r in linhas if r.centro_custo_id}
    centros = (
        dict(
            (
                await session.execute(
                    select(CentroCusto.id, CentroCusto.nome).where(CentroCusto.id.in_(ids_centro))
                )
            ).all()
        )
        if ids_centro
        else {}
    )
    return {"contas": contas, "agentes": agentes, "centros": centros}


def _dia(v: datetime | None) -> str | None:
    if v is None:
        return None
    return (v.astimezone(BRT) if v.tzinfo else v).date().isoformat()


def saida(r: Reembolso, m: dict[str, dict]) -> dict[str, Any]:
    conta = m["contas"].get(r.conta_id) if r.conta_id else None
    agente = m["agentes"].get(conta.agente_id) if conta is not None else None
    est = estado(r, conta)
    return {
        "id": str(r.id),
        "centro_id": str(r.centro_custo_id) if r.centro_custo_id else None,
        "centro": m["centros"].get(r.centro_custo_id),
        "pedido": _txt(r.pedido) or None,
        "pedido_interno": _txt(r.pedido_interno) or None,
        "conta": _txt(r.conta) or None,
        "plataforma": _txt(r.plataforma) or None,
        "situacao_id": r.situacao_id,
        "situacao": nome_da_situacao(r.situacao_id),
        "valor": float(r.valor) if r.valor is not None else None,
        "observacoes": _txt(r.observacoes) or None,
        "chamado": _txt(r.chamado) or None,
        "data": _dia(r.data),
        "antigo": r.antigo,
        "estado": est,
        "contas": TEXTO_DO_ESTADO[est],
        "contas_dica": dica_do_estado(est, r, conta, agente),
        "conta_de": agente,
        "conta_vencimento": conta.vencimento.isoformat() if conta is not None else None,
    }


def _visiveis():
    return Reembolso.excluido_em.is_(None)


# ── A cerca da equipe (11/12/2026, Marco: as equipes de venda lançam o reembolso pelo Pedidos) ──
# A mesma régua da tela antiga (routers/refunds._team_scope_clause), nas linhas novas: a linha é
# da equipe quando foi a pessoa que lançou, quando a loja da linha (plataforma + conta) é da equipe
# ou quando o pedido é de uma loja da equipe (bling_orders.loja). None = sem cerca (quem abre o
# Pedidos inteiro e quem não tem equipe de vendas, como no resto do DaVinci).


def clausula_da_equipe(scope: TeamScope, user_id: UUID):
    if scope.unrestricted:
        return None
    ors = [Reembolso.created_by == user_id]
    pela_conta = clausula_conta(scope, Reembolso.plataforma, Reembolso.conta)
    if pela_conta is not None:
        ors.append(pela_conta)
    if scope.bling_store_ids:
        da_equipe = select(BlingOrder.numero).where(
            BlingOrder.loja.in_(sorted(scope.bling_store_ids))
        )
        ors.append(Reembolso.pedido_interno.in_(da_equipe))
    return or_(*ors)


async def pedido_da_equipe(session: AsyncSession, scope: TeamScope, pedido: Pedido) -> bool:
    """O pedido é de uma loja da equipe? (Incluir e a janela do pedido.) Sem cerca: sempre."""
    if scope.unrestricted:
        return True
    lojas = (
        (
            await session.execute(
                select(BlingOrder.loja).where(BlingOrder.numero == pedido.numero).distinct()
            )
        )
        .scalars()
        .all()
    )
    return any(str(lj) in scope.bling_store_ids for lj in lojas if lj)


async def na_cerca(session: AsyncSession, id_: UUID, cerca: Any) -> bool:
    """A linha é das que a pessoa vê na lista? A de outra equipe é "não encontrada"."""
    if cerca is None:
        return True
    achou = await session.execute(select(Reembolso.id).where(Reembolso.id == id_, cerca))
    return achou.scalar_one_or_none() is not None


async def lista(session: AsyncSession, cerca: Any = None) -> list[dict[str, Any]]:
    conds = [_visiveis()] if cerca is None else [_visiveis(), cerca]
    linhas = (
        (
            await session.execute(
                select(Reembolso)
                .where(*conds)
                .order_by(Reembolso.data.desc(), Reembolso.created_at.desc(), Reembolso.id)
            )
        )
        .scalars()
        .all()
    )
    m = await _mapas(session, linhas)
    return [saida(r, m) for r in linhas]


async def do_pedido(session: AsyncSession, pedido: Pedido) -> list[Reembolso]:
    conds = [Reembolso.pedido_interno == pedido.numero]
    if pedido.do_marketplace:
        conds.append(Reembolso.pedido == pedido.do_marketplace)
    return list(
        (
            await session.execute(
                select(Reembolso)
                .where(_visiveis(), or_(*conds))
                .order_by(Reembolso.data, Reembolso.created_at, Reembolso.id)
            )
        )
        .scalars()
        .all()
    )


async def somas(
    session: AsyncSession, numeros: Sequence[str] | None, cerca: Any = None
) -> dict[str, dict[str, Any]]:
    """{chave do pedido: {"valor": a soma com sinal, "n", "pedido_bling", "pedido_marketplace"}}.
    A chave é o número do sistema da linha ou, sem ele, o do marketplace (a tela procura pelos
    dois). Só os pedidos com alguma linha com valor. `cerca` (14/12/2026) = a da equipe de venda
    (`clausula_da_equipe`): só as linhas que ela vê na subaba Reembolsos; None = todas."""
    q = select(Reembolso.pedido_interno, Reembolso.pedido, Reembolso.valor).where(
        _visiveis(), Reembolso.valor.isnot(None)
    )
    if cerca is not None:
        q = q.where(cerca)
    if numeros is not None:
        alvo = sorted({_txt(n) for n in numeros} - {""})
        if not alvo:
            return {}
        q = q.where(or_(Reembolso.pedido_interno.in_(alvo), Reembolso.pedido.in_(alvo)))
    out: dict[str, dict[str, Any]] = {}
    for interno, mkt, valor in (await session.execute(q)).all():
        interno, mkt = _txt(interno), _txt(mkt)
        k = interno or mkt
        if not k:
            continue
        item = out.setdefault(
            k,
            {
                "valor": Decimal("0.00"),
                "n": 0,
                "pedido_bling": interno or None,
                "pedido_marketplace": mkt or None,
            },
        )
        item["valor"] += valor
        item["n"] += 1
        item["pedido_marketplace"] = item["pedido_marketplace"] or mkt or None
    for item in out.values():
        item["valor"] = float(item["valor"])
    return out


# ------------------------------------------------------------------------------ a tela grava


async def incluir(
    session: AsyncSession,
    *,
    numero: str,
    situacao_id: Any,
    valor: Any,
    observacoes: str | None,
    centro_custo_id: UUID | None,
    user_id: UUID | None,
) -> Reembolso:
    pedido = await achar_pedido(session, numero)
    if pedido is None:
        raise recusa("pedido_nao_encontrado", "Pedido não encontrado: confira o número.", 404)
    situacao = situacao_do_reembolso(situacao_id)
    v = valor_da_tela(valor)
    centros = await centros_do_pedido(session, pedido)
    if centro_custo_id is not None:
        if centros and all(c.id != centro_custo_id for c in centros):
            raise recusa(
                "centro_invalido", "Escolha o Centro de custo de um dos produtos do pedido."
            )
        if not centros and await session.get(CentroCusto, centro_custo_id) is None:
            raise recusa("centro_invalido", "Centro de custo não encontrado.")
        centro = centro_custo_id
    elif len(centros) > 1:
        raise recusa(
            "escolher_centro",
            "Os produtos do pedido têm centros de custo diferentes: escolha o Centro de custo.",
            centros=[{"id": str(c.id), "nome": c.nome} for c in centros],
        )
    else:
        centro = centros[0].id if centros else None
    r = Reembolso(
        pedido=pedido.do_marketplace,
        pedido_interno=pedido.numero,
        conta=_txt(pedido.apelido) or None,
        plataforma=plataforma_de(pedido.marketplace, None, pedido.apelido),
        situacao_id=situacao,
        centro_custo_id=centro,
        valor=v,
        observacoes=_txt(observacoes) or None,
        data=datetime.now(UTC),
        origem="tela",
        created_by=user_id,
    )
    session.add(r)
    await session.flush()
    if muda_a_conta(r):
        await sync_reembolso_for_pedido(session, r.pedido_interno)
    return r


async def _buscar(session: AsyncSession, id_: UUID) -> Reembolso:
    r = await session.get(Reembolso, id_, with_for_update=True, populate_existing=True)
    if r is None or r.excluido_em is not None:
        raise recusa("nao_encontrado", "Reembolso não encontrado: atualize a lista.", 404)
    return r


async def _conta_de(session: AsyncSession, r: Reembolso) -> FinanceiroConta | None:
    return await session.get(FinanceiroConta, r.conta_id) if r.conta_id else None


async def _sair(session: AsyncSession, r: Reembolso) -> str | None:
    """A linha da tela é apagada; a que veio de outro lugar fica guardada e escondida. Nos dois
    casos ela deixa de descontar do pedido: devolve o número dele (None = não descontava)."""
    pedido = r.pedido_interno if muda_a_conta(r) else None
    if r.origem == "tela":
        await session.delete(r)
    else:
        r.excluido_em = datetime.now(UTC)
    await session.flush()
    await sync_reembolso_for_pedido(session, pedido)
    return pedido


async def excluir(session: AsyncSession, id_: UUID, *, so_novo: bool = False) -> str | None:
    """A lixeira da subaba tira o "—" e o "Gerar conta"; o Estornar da janela do pedido
    (`so_novo`), só o novo ainda sem conta. Devolve o pedido cuja conta mudou (`_sair`), para quem
    chama reler a Margem dele depois do commit."""
    r = await _buscar(session, id_)
    est = estado(r, await _conta_de(session, r))
    if est in ("pagar", "receber"):
        raise recusa("tem_conta", "Tem conta aberta: estorne a conta antes.", 409)
    if est in ("finalizado", "pago"):
        raise recusa("finalizado", "Já foi paga ou recebida: não pode ser excluída.", 409)
    if so_novo and est != "gerar":
        raise recusa("so_novo", "Só o reembolso novo ainda não pago pode ser estornado.", 409)
    return await _sair(session, r)


CAMPOS_DO_FORNECEDOR = ("tipo_pessoa", "documento", *cadastro.CAMPOS_PAGAMENTO)
# M-1099 (18/12/2026): Fornecedor e Cliente viraram o Parceiro (as recusas dizem "parceiro"; o
# parceiro novo do reembolso nasce sem papel).
SEM_DADOS = (
    "Só chega em Contas › Pagar parceiro com dados de pagamento: complete o CPF/CNPJ e a forma"
    " de pagamento."
)
DADOS_DIFERENTES = (
    "Este CPF / CNPJ já está cadastrado com outros dados de pagamento (ou sem eles). Confira o que"
    " você digitou; se está certo, um administrador atualiza em Cadastros › Financeiro ›"
    " Parceiro."
)
PREENCHIDO_AGORA = (
    "Os dados de pagamento deste parceiro foram preenchidos enquanto a janela estava aberta, e"
    " são outros. Feche a janela e abra de novo para conferir."
)


def _solto(v: Any) -> str:
    """Um dado de pagamento só para COMPARAR: sem espaço, ponto, traço, barra e parênteses, sem
    maiúscula e sem o 55 do telefone ("(11) 90000-0000" = "+55 11 900000000"). No e-mail o ponto e
    o traço valem: "ana.lima@" e "analima@" podem ser duas pessoas."""
    s = re.sub(r"\s", "", _txt(v)).casefold()
    if "@" in s:
        return s
    return re.sub(r"^\+?55(?=\d{10,11}$)", "", re.sub(r"[.\-/()]", "", s))


def _agencias(v: Any) -> set[str]:
    """A agência "1234-5" vale como 1234-5 e como 1234: o dígito nem sempre é escrito."""
    s = _txt(v)
    return {_solto(x).lstrip("0") for x in (s, s.split("-")[0])}


def _banco(v: Any) -> str:
    """O nome do banco sem a palavra banco ("Banco Inter" = "Inter", "C6 Bank" = "Banco C6")."""
    s = _solto(chave(v))
    return re.sub("banco|bank", "", s) or s


def mesmo_pagamento(agente: FinanceiroAgente, campos: dict[str, Any]) -> bool:
    """O que a pessoa digitou é o que está no cadastro? Na transferência, com a mesma agência (com
    ou sem o dígito) e a mesma conta (sem os zeros da frente) é a mesma, e o nome do banco não conta
    ("BB" = "Banco do Brasil"). Menos na agência 0001, que é a de todos os bancos digitais: aí o
    nome do banco também tem de bater ("Inter" = "Banco Inter", "Nubank" = "Nu Pagamentos")."""
    if agente.forma_pagamento != campos.get("forma_pagamento"):
        return False
    if agente.forma_pagamento == "pix":
        return _solto(agente.chave_pix) == _solto(campos.get("chave_pix"))
    if _solto(agente.conta).lstrip("0") != _solto(campos.get("conta")).lstrip("0"):
        return False
    iguais = _agencias(agente.agencia) & _agencias(campos.get("agencia"))
    gravado, digitado = _banco(agente.banco), _banco(campos.get("banco"))
    mesmo_banco = gravado.startswith(digitado) or digitado.startswith(gravado)
    return bool(iguais) and ("1" not in iguais or mesmo_banco)


async def _quem_recebe(
    session: AsyncSession, nome: str, campos: dict[str, Any], *, inteiro: bool
) -> FinanceiroAgente:
    """Quem recebe, DIGITADO (15/12/2026, o formulário único): com o CPF/CNPJ já no cadastro é a
    mesma pessoa e o cadastro é reaproveitado (o cliente que recebe pela 2ª vez), só com os MESMOS
    dados de pagamento. Os diferentes são recusados, sem dizer quais são os gravados: gravar a
    chave aqui mudaria o pagamento das outras contas abertas dele. O cadastro que está sem os dados
    também não é completado por aqui (o CNPJ de um fornecedor é público): quem completa é o
    administrador, escolhendo o fornecedor na lista. Sem o CPF/CNPJ lá, entra um fornecedor
    novo. `inteiro`: quem abre o Pedidos inteiro (tem a lista) fica sabendo de quem é o CPF/CNPJ."""
    if not FinanceiroAgente(
        **{k: campos.get(k) for k in CAMPOS_DO_FORNECEDOR}
    ).com_dados_de_pagamento:
        raise recusa("fornecedor_sem_dados", SEM_DADOS)
    # M-1099: o CPF/CNPJ e o nome valem na tabela inteira (o papel não separa mais).
    agente = (
        await session.execute(
            select(FinanceiroAgente)
            .where(FinanceiroAgente.documento == campos["documento"])
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if agente is not None:
        if not (agente.com_dados_de_pagamento and mesmo_pagamento(agente, campos)):
            de_quem = (
                f"Este CPF / CNPJ já está no parceiro “{agente.nome}”, com outros dados de"
                " pagamento (ou sem eles): escolha esse parceiro na lista."
            )
            raise recusa("dados_diferentes", de_quem if inteiro else DADOS_DIFERENTES, 409)
        return agente
    repetido = recusa(
        "nome_repetido",
        f"Já existe um parceiro com o nome “{nome}” e outro CPF / CNPJ (ou sem nenhum). Confira"
        " o CPF / CNPJ ou escreva o nome completo.",
        409,
    )
    mesmo_nome = select(FinanceiroAgente.id).where(
        func.lower(FinanceiroAgente.nome) == nome.lower()
    )
    if (await session.execute(mesmo_nome.limit(1))).scalar_one_or_none() is not None:
        raise repetido
    # O parceiro novo nasce sem papel (como o da tela Parceiro) e ativo.
    agente = FinanceiroAgente(nome=nome, **{k: campos.get(k) for k in CAMPOS_DO_FORNECEDOR})
    try:
        # Duas pessoas incluindo a mesma ao mesmo tempo: o índice único do banco recusa a 2ª.
        async with session.begin_nested():
            session.add(agente)
    except IntegrityError as e:
        raise recusa(
            "nome_repetido", "Este cadastro acabou de entrar por outra pessoa: tente de novo.", 409
        ) from e
    return agente


async def _fornecedor(
    session: AsyncSession,
    agente_id: UUID | None,
    novo_nome: str | None,
    dados: dict[str, Any] | None,
    *,
    inteiro: bool,
) -> FinanceiroAgente:
    """O Fornecedor da conta a pagar: o do cadastro (completando os dados de pagamento na hora) ou
    o digitado (`_quem_recebe`). Grava em Cadastros › Financeiro › Fornecedor com as regras de
    lá."""
    mandou = {k: (_txt(v) or None) for k, v in (dados or {}).items() if k in CAMPOS_DO_FORNECEDOR}
    if agente_id is None:
        # M-985: em minúsculas AQUI (e não só no conferir), porque é esta variável que o
        # _quem_recebe grava e põe no aviso "R$ … em Contas › Pagar para {nome}".
        nome = " ".join(_txt(novo_nome).split()).lower()
        if not nome:
            raise recusa("fornecedor_obrigatorio", "Escolha o Parceiro.")
        campos = cadastro.conferir({**mandou, "nome": nome}, set(mandou))
        return await _quem_recebe(session, nome, campos, inteiro=inteiro)
    agente = await session.get(FinanceiroAgente, agente_id, with_for_update=True)
    if agente is None:
        raise recusa("agente_invalido", "Parceiro não encontrado: atualize e escolha de novo.")
    if mandou:
        juntos = {k: getattr(agente, k) for k in ("nome", *CAMPOS_DO_FORNECEDOR)} | mandou
        campos = cadastro.conferir(juntos, set(mandou))
        if agente.com_dados_de_pagamento and not (
            agente.documento == campos.get("documento") and mesmo_pagamento(agente, campos)
        ):
            # A tela só manda os dados de quem está sem eles: outra pessoa acabou de completar.
            raise recusa("dados_diferentes", PREENCHIDO_AGORA, 409)
        await cadastro.conferir_repetidos(session, agente.nome, campos.get("documento"), agente.id)
        for k in CAMPOS_DO_FORNECEDOR:
            if getattr(agente, k) != campos.get(k):
                setattr(agente, k, campos.get(k))
        await session.flush()
    return agente


async def cliente_da_plataforma(
    session: AsyncSession, plataforma: str | None
) -> FinanceiroAgente | None:
    """De quem é a conta a RECEBER: o parceiro da plataforma do pedido (Cadastros › Financeiro ›
    Parceiro; M-1099: só pelo nome, sem papel). None: a plataforma não tem um (Temu, Magalu…) e a
    conta não é gerada."""
    nome = CLIENTE_DA_PLATAFORMA.get(chave(plataforma))
    if not nome:
        return None
    return (
        await session.execute(
            select(FinanceiroAgente)
            .where(func.lower(FinanceiroAgente.nome) == nome.lower())
            .limit(1)
        )
    ).scalar_one_or_none()


async def gerar_conta(
    session: AsyncSession,
    id_: UUID,
    *,
    vencimento: date,
    agente_id: UUID | None = None,
    fornecedor_novo: str | None = None,
    dados_pagamento: dict[str, Any] | None = None,
    user_id: UUID | None = None,
    envio: tuple[str, str] | None = None,
    inteiro: bool = True,
) -> tuple[Reembolso, FinanceiroConta, FinanceiroAgente]:
    """`envio`: (chave, impressão) do envio da tela, guardadas na conta (financeiro_lancar).
    `inteiro`: quem pede abre o Pedidos inteiro (`_quem_recebe`)."""
    if not 2000 <= vencimento.year <= 2100:
        raise recusa("vencimento_invalido", financeiro_lancar.MSG_VENCIMENTO)
    r = await _buscar(session, id_)
    est = estado(r, await _conta_de(session, r))
    if est != "gerar":
        motivos = {
            "sem_valor": "Sem valor: não gera conta.",
            "antigo": "Reembolso antigo: não gera conta.",
            "finalizado": "Já foi pago ou recebido.",
            "pago": "Este reembolso já foi pago.",
        }
        raise recusa("nao_gera", motivos.get(est, "Este reembolso já tem conta."), 409)
    tipo_conta = "pagar" if r.valor < 0 else "receber"
    if tipo_conta == "pagar":
        agente = await _fornecedor(
            session, agente_id, fornecedor_novo, dados_pagamento, inteiro=inteiro
        )
        if not agente.com_dados_de_pagamento:
            raise recusa("fornecedor_sem_dados", SEM_DADOS)
    else:
        agente = await cliente_da_plataforma(session, r.plataforma)
        if agente is None:
            raise recusa(
                "sem_plataforma",
                "O pedido não tem plataforma (Amazon, Mercado Livre, Shopee ou TikTok Shop) em"
                " Cadastros › Financeiro › Parceiro: não gera conta a receber.",
            )
    # M-1107: pela porta única — a empresa da loja do pedido, a categoria da Regra de lançamento
    # (pagar: a de pagar; receber: a de receber), o centro do reembolso e a origem = o reembolso.
    empresa = await empresa_do_pedido(session, r.pedido_interno)
    regra = await financeiro_juncoes.da_juncao(session, JUNCAO)
    try:
        (conta,) = await financeiro_lancar.criar_conta(
            session,
            tipo=tipo_conta,
            agente_id=agente.id,
            parcelas=[(vencimento, abs(r.valor))],
            observacao=observacao_da_conta(nome_da_situacao(r.situacao_id), r.pedido, r.chamado),
            origem=ORIGEM_CONTA,
            origem_id=r.id,
            reembolso_id=r.id,
            emissao=hoje(),
            company_id=empresa,
            categoria_id=(
                regra.categoria_id if tipo_conta == "pagar" else regra.categoria_receber_id
            ),
            centro_custo_id=r.centro_custo_id,
            user_id=user_id,
            chave=envio[0] if envio else None,
            assinatura=envio[1] if envio else None,
        )
    except HTTPException as e:  # a recusa da porta no formato daqui (`mensagem` e `message`)
        d = e.detail if isinstance(e.detail, dict) else {}
        raise recusa(str(d.get("code")), str(d.get("message")), e.status_code) from None
    r.conta_id = conta.id
    await session.flush()
    return r, conta, agente


async def incluir_com_conta(
    session: AsyncSession,
    *,
    vencimento: date,
    agente_id: UUID | None = None,
    fornecedor_novo: str | None = None,
    dados_pagamento: dict[str, Any] | None = None,
    user_id: UUID | None = None,
    observacoes: str | None = None,
    envio: tuple[str, str] | None = None,
    inteiro: bool = True,
    **do_reembolso: Any,
) -> tuple[Reembolso, FinanceiroConta | None, FinanceiroAgente | None]:
    """O formulário único (15/12/2026): o reembolso e a conta dele JUNTOS, na transação de quem
    chama (a recusa de qualquer parte não deixa nada gravado). O positivo de plataforma sem Cliente
    no cadastro entra sem conta (None, None): não há de quem receber."""
    if not _txt(observacoes):
        raise recusa("observacao_obrigatoria", "Escreva em Observações o motivo do reembolso.")
    r = await incluir(session, observacoes=observacoes, user_id=user_id, **do_reembolso)
    if envio:
        r.origem_ref = _ref_do_envio(envio)
        await session.flush()
    if r.valor > 0 and await cliente_da_plataforma(session, r.plataforma) is None:
        return r, None, None
    return await gerar_conta(
        session,
        r.id,
        vencimento=vencimento,
        agente_id=agente_id,
        fornecedor_novo=fornecedor_novo,
        dados_pagamento=dados_pagamento,
        user_id=user_id,
        envio=envio,
        inteiro=inteiro,
    )


def _ref_do_envio(envio: tuple[str, str]) -> str:
    """O envio da tela, guardado no reembolso (origem_ref, única): vale também para o que entra sem
    conta e para o que teve a conta estornada depois."""
    return f"envio:{envio[0]}:{envio[1]}"


async def ja_incluido(
    session: AsyncSession, envio: tuple[str, str]
) -> tuple[Reembolso, FinanceiroConta | None, FinanceiroAgente | None] | None:
    """O que este MESMO envio da tela já gravou (a resposta se perdeu e a pessoa clicou de novo):
    devolve o de antes em vez de lançar duas vezes. Trava a chave até o fim da transação
    (financeiro_lancar.conta_da_chave)."""
    await financeiro_lancar.conta_da_chave(session, *envio)
    mesmo = select(Reembolso).where(Reembolso.origem_ref == _ref_do_envio(envio))
    r = (await session.execute(mesmo)).scalar_one_or_none()
    if r is None:
        return None
    conta = await _conta_de(session, r)
    return r, conta, await session.get(FinanceiroAgente, conta.agente_id) if conta else None


async def estornar_conta(session: AsyncSession, id_: UUID) -> Reembolso:
    """A conta sai de Financeiro › Contas e o reembolso volta para "Gerar conta". A já paga não:
    ele poderia ser pago de novo. Trava a conta: o Pago pode estar sendo clicado agora."""
    r = await _buscar(session, id_)
    conta = (
        await session.get(FinanceiroConta, r.conta_id, with_for_update=True, populate_existing=True)
        if r.conta_id
        else None
    )
    if r.antigo or conta is None:
        raise recusa("sem_conta", "Este reembolso não tem conta aberta.", 409)
    if conta.pago_em is not None:
        raise recusa(
            "ja_paga",
            f"Este reembolso já foi pago em {conta.pago_em:%d/%m/%Y}. Para estornar, desfaça o Pago"
            " em Financeiro › Contas › Pagar antes.",
            409,
        )
    r.conta_id = None
    await session.flush()
    await session.delete(conta)
    await session.flush()
    return r


# ------------------------------------------------------------------------------ a virada


async def virada(session: AsyncSession) -> ReembolsoVirada | None:
    return await session.get(ReembolsoVirada, 1)


@dataclass
class Contagem:
    criadas: int = 0
    mudadas: int = 0
    tiradas: int = 0
    ligadas: int = 0

    def __iadd__(self, o: Contagem) -> Contagem:
        self.criadas += o.criadas
        self.mudadas += o.mudadas
        self.tiradas += o.tiradas
        self.ligadas += o.ligadas
        return self


async def _ids_dos_tipos(session: AsyncSession) -> dict[str, UUID]:
    return {chave(t.nome): t.id for t in await tipos(session)}


def _linha_do_antigo(
    r: Refund,
    parte: Parte,
    *,
    origem: str,
    pedido: Pedido | None,
    tipo: str | None,
    centro: CentroCusto | None,
) -> Reembolso:
    """M-833: sem Situação ("—") e sem `tipo_id`; o nome do tipo antigo vai para o começo da
    Observação (até a parte H trocar a regra destas linhas)."""
    do_marketplace = _txt(r.pedido_marketplace) or (pedido.do_marketplace if pedido else None)
    return Reembolso(
        pedido=do_marketplace or None,
        pedido_interno=_txt(r.pedido_bling) or None,
        conta=_txt(r.conta) or None,
        plataforma=plataforma_de(pedido.marketplace if pedido else None, r.plataforma, r.conta),
        centro_custo_id=centro.id if centro else None,
        valor=parte.valor,
        observacoes=observacao_com_tipo(tipo, observacoes_do_antigo(r, parte)),
        chamado=chamado_da_url(r.chamado_url),
        data=r.data or r.created_at or datetime.now(UTC),
        origem=origem,
        origem_ref=ref_do_antigo(r.id, parte.nome),
        finalizado=bool(r.conferido) if origem == ORIGEM_MIGRADO else False,
        created_by=r.created_by,
    )


async def espelhar_antigos(
    session: AsyncSession, antigos: Sequence[Refund], *, migracao: bool
) -> Contagem:
    """As linhas da tabela antiga na nova. Na migração, TODAS, como ANTIGAS; depois da virada, só o
    que não é o custo da Manutenção (esse é a linha do lançamento), como NOVAS.
    A linha que já tem conta, a que foi excluída na tela e a do lançamento da Manutenção não
    mudam por aqui."""
    n = Contagem()
    if not antigos:
        return n
    refs = [ref_do_antigo(r.id, p) for r in antigos for p in ("prejuizo", "reembolso", "vazio")]
    ja: dict[str, Reembolso] = {}
    for i in range(0, len(refs), 3000):
        q = select(Reembolso).where(Reembolso.origem_ref.in_(refs[i : i + 3000]))
        ja.update({x.origem_ref: x for x in (await session.execute(q)).scalars()})
    pedidos = await pedidos_por_numero(session, (_txt(r.pedido_bling) for r in antigos))
    centros = await centros_por_sku(session, (p.skus[0] for p in pedidos.values() if p.skus))
    nomes_tipo = {chave(t.nome): t.nome for t in await tipos(session)}
    for r in antigos:
        gemeo = not migracao and gemeo_da_manutencao(r)
        partes = [] if gemeo else partes_do_antigo(r.prejuizo, r.reembolso)
        vivas = set()
        for parte in partes:
            ref = ref_do_antigo(r.id, parte.nome)
            vivas.add(ref)
            linha = ja.get(ref)
            if linha is None:
                if parte.nome == "vazio" and not migracao:
                    continue
                pedido = pedidos.get(_txt(r.pedido_bling))
                origem = "garantia" if _da_garantia(r) else "automatico"
                if migracao:
                    origem = ORIGEM_MIGRADO
                session.add(
                    _linha_do_antigo(
                        r,
                        parte,
                        origem=origem,
                        pedido=pedido,
                        tipo=nomes_tipo.get(chave(r.tipo)),
                        centro=centros.get(pedido.skus[0]) if pedido and pedido.skus else None,
                    )
                )
                n.criadas += 1
            elif _parada(linha):
                continue
            elif linha.valor != parte.valor:
                linha.valor = parte.valor
                n.mudadas += 1
        if gemeo:
            continue
        for parte in ("prejuizo", "reembolso", "vazio"):
            ref = ref_do_antigo(r.id, parte)
            linha = ja.get(ref)
            if linha is not None and ref not in vivas and not _parada(linha):
                await session.delete(linha)
                n.tiradas += 1
    await session.flush()
    return n


def _parada(linha: Reembolso) -> bool:
    """A linha que a leitura dos lançamentos não mexe."""
    return (
        linha.conta_id is not None
        or linha.excluido_em is not None
        or linha.lancamento_id is not None
    )


async def tirar_orfaos(session: AsyncSession) -> int:
    """A linha antiga apagada (a devolução desfeita apaga o prejuízo automático dela) leva a
    linha daqui junto, se ela não tem conta."""
    sem_antiga = ~exists(
        select(Refund.id).where(
            cast(Refund.id, Text) == func.split_part(Reembolso.origem_ref, ":", 2)
        )
    )
    feito = await session.execute(
        delete(Reembolso)
        .where(Reembolso.origem_ref.like("refund:%"), Reembolso.conta_id.is_(None), sem_antiga)
        .execution_options(synchronize_session=False)
    )
    return feito.rowcount or 0


def _custo(d: Devolution) -> Decimal | None:
    """O custo do lançamento em Manutenção (o que vira linha); sem custo, nada."""
    if _txt(d.condicao_produto) != CONDICAO_MANUTENCAO or d.custo_manutencao is None:
        return None
    c = _dec(d.custo_manutencao)
    return c if c != 0 else None


async def _linha_do_lancamento(
    session: AsyncSession, d: Devolution, custo: Decimal, *, origem: str
) -> Reembolso:
    pedido = (await pedidos_por_numero(session, [_txt(d.pedido_bling)])).get(_txt(d.pedido_bling))
    centro = (await centros_por_sku(session, [_txt(d.sku)])).get(_txt(d.sku))
    conta = _txt(d.conta) or (_txt(pedido.apelido) if pedido else "")
    quando = (d.data or d.created_at) if origem == ORIGEM_MIGRADO else None
    return Reembolso(
        pedido=_txt(d.pedido_marketplace) or (pedido.do_marketplace if pedido else None) or None,
        pedido_interno=_txt(d.pedido_bling) or None,
        conta=conta or None,
        plataforma=plataforma_de(pedido.marketplace if pedido else None, None, conta),
        centro_custo_id=centro.id if centro else None,
        valor=-custo,
        # M-833: sem Situação e sem tipo_id; a Observação "Manutenção" já começa pelo tipo antigo.
        observacoes=observacao_com_tipo(TIPO_MANUTENCAO, OBS_MANUTENCAO),
        data=quando or datetime.now(UTC),
        origem=origem,
        origem_ref=ref_do_lancamento(d.id),
        lancamento_id=d.id,
    )


async def _gemea_migrada(session: AsyncSession, d: Devolution, custo: Decimal) -> Reembolso | None:
    """Na migração: a linha antiga de Manutenção do mesmo pedido com o mesmo valor é a do
    lançamento (o custo já estava lá: não repete)."""
    conds = []
    if _txt(d.pedido_bling):
        conds.append(Reembolso.pedido_interno == _txt(d.pedido_bling))
    if _txt(d.pedido_marketplace):
        conds.append(Reembolso.pedido == _txt(d.pedido_marketplace))
    if not conds:
        return None
    # A de Manutenção: pelo tipo antigo (as migradas até 13/12) ou, desde a M-833 (que não grava
    # mais o tipo), pelo começo da Observação.
    manutencao = [
        Reembolso.observacoes == TIPO_MANUTENCAO,
        Reembolso.observacoes.startswith(f"{TIPO_MANUTENCAO} · ", autoescape=True),
    ]
    tipo_id = (await _ids_dos_tipos(session)).get(chave(TIPO_MANUTENCAO))
    if tipo_id is not None:
        manutencao.append(Reembolso.tipo_id == tipo_id)
    return (
        await session.execute(
            select(Reembolso)
            .where(
                or_(*conds),
                Reembolso.origem == ORIGEM_MIGRADO,
                or_(*manutencao),
                Reembolso.valor == -custo,
                Reembolso.lancamento_id.is_(None),
            )
            .order_by(Reembolso.data.desc(), Reembolso.id)
            .limit(1)
        )
    ).scalar_one_or_none()


async def custo_do_lancamento(
    session: AsyncSession, d: Devolution, *, migracao: bool = False, recusar: bool = False
) -> Contagem:
    """O custo da Manutenção de UM lançamento na linha dele. `recusar`: quem está gravando o custo
    na tela recebe a recusa quando a linha já tem conta aberta; a leitura só pula."""
    n = Contagem()
    custo = _custo(d)
    linha = (
        await session.execute(
            select(Reembolso)
            .where(Reembolso.lancamento_id == d.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    alvo = -custo if custo is not None else None
    if linha is None:
        if custo is None:
            return n
        gemea = await _gemea_migrada(session, d, custo) if migracao else None
        if gemea is not None:
            gemea.lancamento_id = d.id
            n.ligadas += 1
        else:
            origem = ORIGEM_MIGRADO if migracao else "manutencao"
            session.add(await _linha_do_lancamento(session, d, custo, origem=origem))
            n.criadas += 1
        await session.flush()
        return n
    if linha.valor == alvo or linha.excluido_em is not None:
        return n
    if linha.conta_id is not None:
        if recusar:
            raise recusa("tem_conta", TEM_CONTA, 409)
        return n
    if alvo is None and linha.origem == "manutencao":
        await session.delete(linha)
        n.tiradas += 1
    else:
        linha.valor = alvo
        n.mudadas += 1
    await session.flush()
    return n


async def espelhar_lancamentos(session: AsyncSession, *, migracao: bool) -> Contagem:
    """Todos os lançamentos em Manutenção com custo, mais as linhas cujo lançamento deixou de ter
    custo (ou saiu da Manutenção, ou foi apagado)."""
    n = Contagem()
    com_custo = (
        (
            await session.execute(
                select(Devolution).where(
                    func.btrim(Devolution.condicao_produto) == CONDICAO_MANUTENCAO,
                    Devolution.custo_manutencao.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    vistos = set()
    for d in com_custo:
        vistos.add(d.id)
        n += await custo_do_lancamento(session, d, migracao=migracao)
    soltas = (
        (
            await session.execute(
                select(Reembolso).where(
                    Reembolso.lancamento_id.isnot(None),
                    Reembolso.conta_id.is_(None),
                    Reembolso.excluido_em.is_(None),
                    Reembolso.valor.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for linha in soltas:
        if linha.lancamento_id in vistos:
            continue
        if linha.origem == "manutencao":
            await session.delete(linha)
            n.tiradas += 1
        else:
            linha.valor = None
            n.mudadas += 1
    await session.flush()
    return n


async def custo_gravado(session: AsyncSession, d: Devolution) -> None:
    """Para quem grava o custo da Manutenção (Pedidos › Manutenção e a Devolução): depois da
    virada, a linha do lançamento acompanha na mesma gravação. NÃO commita."""
    if await virada(session) is None:
        return
    await custo_do_lancamento(session, d, recusar=True)


async def em_dia(session: AsyncSession, *, forcar: bool = False) -> Contagem | None:
    """Traz para a tabela nova o que nasceu ou mudou na antiga desde a última vez (os lançamentos
    da Manutenção não vêm mais, M-838). Só depois da virada; no máximo uma vez a cada
    `SINCRONIA_S`. A leitura que chama isto não cai se a trazida falhar. COMMITA."""
    try:
        v = await virada(session)
        if v is None:
            return None
        agora = datetime.now(UTC)
        ultima = v.espelhado_em
        if not forcar and ultima is not None and (agora - ultima).total_seconds() < SINCRONIA_S:
            return None
        livre = await session.execute(select(func.pg_try_advisory_xact_lock(_TRAVA_SINCRONIA)))
        if not livre.scalar():
            await session.rollback()
            return None
        desde = (ultima or v.migrado_em) - FOLGA
        mudados = (
            (
                await session.execute(
                    select(Refund).where(
                        or_(Refund.updated_at >= desde, Refund.created_at >= desde)
                    )
                )
            )
            .scalars()
            .all()
        )
        n = await espelhar_antigos(session, mudados, migracao=False)
        n.tiradas += await tirar_orfaos(session)
        # M-838: o espelho dos lançamentos da Manutenção parou: gravar serviço lá não cria, não
        # muda e não apaga linha aqui (a linha nasce do chamado reembolsado, M-835). As linhas que
        # a M-749 já criou ficam como estão.
        v.espelhado_em = agora
        await session.commit()
        if n.criadas or n.mudadas or n.tiradas:
            logger.info(
                "reembolsos_em_dia", criadas=n.criadas, mudadas=n.mudadas, tiradas=n.tiradas
            )
        return n
    except Exception as e:  # noqa: BLE001 — a lista abre mesmo sem a trazida
        await session.rollback()
        logger.warning("reembolsos_em_dia_falhou", erro=type(e).__name__)
        return None
