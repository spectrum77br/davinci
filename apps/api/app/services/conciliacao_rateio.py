"""Conciliação — rateio de despesa sem pedido entre pedidos (tarefa 14, 19/11/2026).

Decisões do dono (19/11, "pode construir no localhost", lista de 14 pontos; o mapa e a
crítica estão no desenho da tarefa):

* A despesa (linhas INTEIRAS do extrato ou da fatura do ML, todas da mesma loja) é
  dividida entre pedidos da MESMA loja. A parte de cada pedido desconta só do Sobrou e
  da margem — como o ICMS DIFAL e o frete pago fora: fora do recebido e da situação.
  Não é vínculo: a linha continua sem pedido, com a classificação "rateado".
* Critério: proporcional ao total do pedido no Bling (padrão), partes iguais ou
  digitado à mão. Centavos: arredonda o meio pra cima; o que sobra ou falta vai pro
  pedido de MAIOR total do Bling (empate: o menor nº do Bling). O servidor recusa se a
  soma não bater no centavo.
* A lista de pedidos é uma foto. Pedido que deixou de ser venda (cancelado, devolvido,
  estornado sem sobrar dinheiro, saiu da loja, venda não lida) não recebe parte; se ficar
  assim DEPOIS, a parte fica nele (a tela avisa e oferece refazer) — motivo_pedido_sem_parte.

Aqui: as regras puras (o que pode ser rateado, quem pode receber, a conta das partes) e
os passos com banco que o recálculo e os robôs que apagam linha usam (a soma por pedido,
a transferência para a linha gêmea e o vigia do rateio órfão).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conciliacao import (
    ORIGEM_FATURA,
    ORIGENS_EXTRATO,
    ConciliacaoLoja,
    ConciliacaoMovimento,
    ConciliacaoPedido,
    ConciliacaoRateio,
    ConciliacaoRateioOrigem,
    ConciliacaoRateioParte,
)
from app.services.conciliacao_extrato import TIPOS_RESERVA

logger = structlog.get_logger()
BRT = ZoneInfo("America/Sao_Paulo")

CENTAVO = Decimal("0.01")
ZERO = Decimal("0.00")
# Numeric(10,4) da coluna margem (o mesmo teto do recálculo)
MARGEM_MAXIMA = Decimal("999999")
# ids por consulta em `origens_ativas` (o asyncpg aceita até 32.767 parâmetros)
LOTE_ORIGENS = 10_000

RATEADO = "rateado"
# rótulo à parte: "rateado" NÃO entra nos botões de classificação da tela
ROTULO_RATEADO = "Rateada entre pedidos"
CRITERIO_PADRAO = "proporcional"
CRITERIO_LABELS = {
    "proporcional": "Proporcional ao total do pedido",
    "iguais": "Partes iguais",
    "digitado": "Digitado à mão",
}
# Linha que pode ser rateada: sem classificação ou classificada como despesa
CLASSIFICACOES_RATEAVEIS = (None, "publicidade", "ajuste", "outro")
# Do extrato, nunca: saque, reservas (vão e voltam), o pagamento da fatura do ML (o Ads
# já entra pelas linhas da própria fatura — contaria duas vezes, regra de 09/11), o
# segurado pra pagar a fatura e o imposto (o DIFAL vai pro pedido do nº do texto)
TIPOS_NUNCA = frozenset({"saque", "fatura_cobrada", "cobranca_divida", "imposto"})
# Da fatura do ML, só o Product Ads (o que o quadro de Cobranças já lê)
TIPO_ADS_DA_FATURA = "fatura_publicidade"
# Pedido que deixou de ser venda: NÃO RECEBE parte e, se ficar assim DEPOIS do rateio, a
# tela avisa e oferece "Refazer". É a MESMA regra nos dois lados (teste de 19/11: um
# estornado_depois era aceito e o rateio já nascia com o aviso) — além destas situações,
# o pedido devolvido (custo_regra), o "bateu" com recebido ≤ 0 e o estornado_depois que
# não ficou com dinheiro nenhum (motivo_pedido_sem_parte / pode_receber_parte). O
# estornado que ficou com parte do dinheiro (mediação do ML com o produto entregue,
# reembolso parcial) continua venda e recebe.
SITUACOES_SEM_PARTE = ("cancelado", "fora_da_loja", "sem_venda")

_MOTIVO_CLASSIFICACAO = {
    "saque": "saque não é despesa",
    "reserva": "reserva vai e volta: não é despesa",
    "fatura_ml": "pagamento da fatura do ML (o Ads já entra pelas linhas da fatura)",
    "venda_desfeita": "venda desfeita: o dinheiro entrou e saiu",
    "anterior_ao_inicio": "é de pedido anterior ao início da conta",
    "imposto": "imposto vai pro pedido (ICMS DIFAL)",
}
_MOTIVO_TIPO = {
    "saque": "saque não é despesa",
    "fatura_cobrada": "pagamento da fatura do ML (o Ads já entra pelas linhas da fatura)",
    "cobranca_divida": "segurado pra pagar a fatura do ML",
    "imposto": "imposto vai pro pedido (ICMS DIFAL)",
}


class RateioInvalido(Exception):  # noqa: N818 — o nome diz o que a pessoa vê
    """O pedido do rateio não pode ser atendido: vira 422 (ou 409) com `code` e
    `mensagem` legíveis; `extra` vai junto no corpo (lista de pedidos, de linhas…)."""

    def __init__(self, code: str, mensagem: str, *, status: int = 422, **extra: Any) -> None:
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem
        self.status = status
        self.extra = extra

    def detalhe(self) -> dict[str, Any]:
        # "mensagem" é o que as telas da Conciliação leem; "message" é o do contrato
        return {
            "code": self.code,
            "mensagem": self.mensagem,
            "message": self.mensagem,
            **self.extra,
        }


# --- regras puras -----------------------------------------------------------------


def centavos(v: Any) -> Decimal:
    """Valor em reais no centavo, arredondando o meio pra cima (0,005 → 0,01)."""
    try:
        d = Decimal(str(v))
        if not d.is_finite():  # NaN passa calado pelo quantize e quebra no "<=" (500)
            raise InvalidOperation
        return d.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as e:
        raise RateioInvalido("valor_invalido", f"valor inválido: {v!r}") from e


def valor_da_linha(m: Any) -> Decimal:
    """O que a linha tirou da loja: débito − crédito (positivo = despesa)."""
    return centavos((m.debito or ZERO) - (m.credito or ZERO))


def dia_da_linha(m: Any) -> date | None:
    return m.data.astimezone(BRT).date() if m.data is not None else None


def e_do_extrato(origem: str | None) -> bool:
    return origem in ORIGENS_EXTRATO


def motivo_nao_rateavel(m: Any, inicio: date, numero: str | None = None) -> str | None:
    """Por que a linha NÃO pode ser rateada (None = pode). A linha já rateada é tratada
    à parte (409 `linha_rateada`). `numero`: como o pedido ligado aparece na tela
    (17/12, M-1070: nome da plataforma + nº nela); sem ele, o nº de hoje."""
    if m.pedido_bling:
        return f"já está vinculada ao pedido {numero or m.pedido_bling}"
    if valor_da_linha(m) <= ZERO:
        return "é crédito (ou zero), não despesa"
    dia = dia_da_linha(m)
    if dia is None or dia < inicio:
        return f"é de antes do início da conta ({inicio:%d/%m/%Y})"
    tipo = m.tipo or ""
    if m.origem == ORIGEM_FATURA:
        if tipo != TIPO_ADS_DA_FATURA:
            return "linha da fatura do ML que não é publicidade (Product Ads)"
    elif e_do_extrato(m.origem):
        if tipo in TIPOS_NUNCA:
            return _MOTIVO_TIPO[tipo]
        if tipo in TIPOS_RESERVA or tipo.startswith("reserva"):
            return "reserva vai e volta: não é despesa"
    else:
        return "origem da linha desconhecida"
    if m.classificacao not in CLASSIFICACOES_RATEAVEIS:
        return _MOTIVO_CLASSIFICACAO.get(
            m.classificacao or "", f"classificada como {m.classificacao}"
        )
    return None


def motivo_pedido_sem_parte(
    situacao: str | None,
    custo_regra: str | None = None,
    recebido: Decimal | None = None,
    *,
    venda_liquido: Decimal | None = None,
    liberado_em: Any = None,
) -> str | None:
    """Por que o pedido não recebe parte (deixou de ser venda), ou None se pode. A mesma
    regra do aviso "pedido cancelado" do rateio já feito (decisões 2 e 6)."""
    if situacao == "cancelado":
        return "cancelado"
    if situacao == "fora_da_loja":
        return "saiu da conta"
    if situacao == "sem_venda":
        return "venda não lida"
    if situacao == "estornado_depois" and (recebido is None or recebido <= 0):
        return "estornado depois"
    if custo_regra == "devolvido":
        return "devolvido"
    if situacao == "bateu" and recebido is not None and recebido <= 0:
        return "nada recebido"
    # 30/11 (rebase sobre 529cba6d): aguardando com previsto NEGATIVO e nada liberado =
    # a plataforma devolveu ao comprador antes de liquidar (TikTok; o mesmo teste de
    # `devolvido_antes_de_liquidar` da tela). Ao liquidar vira "bateu" sem dinheiro e o
    # rateio ganharia o aviso — então já não recebe (o rateio nunca nasce com o aviso).
    # Só "aguardando", como o rótulo da tela: o "vencido" recebe (regra aprovada em 19/11;
    # passados 30 dias o cálculo devolve o TikTok a "vencido" de propósito, como anomalia,
    # e um previsto negativo de outra plataforma pode ser venda) — se liquidar depois sem
    # dinheiro, cai no aviso + Refazer, como todo pedido que deixa de ser venda.
    if (
        situacao == "aguardando"
        and venda_liquido is not None
        and venda_liquido < 0
        and liberado_em is None
    ):
        return "devolvido antes de liquidar"
    return None


def motivo_do_pedido(p: Any) -> str | None:
    """motivo_pedido_sem_parte com as colunas do pedido (ORM ou linha com os mesmos nomes)."""
    return motivo_pedido_sem_parte(
        p.situacao,
        p.custo_regra,
        p.recebido,
        venda_liquido=p.venda_liquido,
        liberado_em=p.liberado_em,
    )


def pode_receber_parte(ped: Any = ConciliacaoPedido) -> Any:
    """motivo_pedido_sem_parte(...) is None, em SQL (lista de elegíveis e conferência
    depois do recálculo)."""
    return and_(
        ped.situacao.notin_(SITUACOES_SEM_PARTE),
        or_(ped.custo_regra.is_(None), ped.custo_regra != "devolvido"),
        or_(ped.situacao != "bateu", ped.recebido.is_(None), ped.recebido > 0),
        # devolvido antes de liquidar (sem NULL solto, como abaixo)
        or_(
            ped.situacao != "aguardando",
            ped.venda_liquido.is_(None),
            ped.venda_liquido >= 0,
            ped.liberado_em.is_not(None),
        ),
        # sem NULL solto: o ~ desta expressão (conferência depois do recálculo) não pode
        # virar NULL e deixar o pedido escapar das duas listas
        or_(
            ped.situacao != "estornado_depois",
            and_(ped.recebido.is_not(None), ped.recebido > 0),
        ),
    )


def ordem_do_numero(pedido_bling: str) -> tuple[int, int, str]:
    """Ordem do nº do Bling: como número quando der (\"9\" antes de \"10\")."""
    try:
        return (0, int(pedido_bling), pedido_bling)
    except (TypeError, ValueError):
        return (1, 0, str(pedido_bling))


@dataclass(frozen=True)
class Alvo:
    """Um pedido que recebe parte: o id da linha da Conciliação, o nº e a base
    (bling_total na hora)."""

    pedido_id: Any
    pedido_bling: str
    base: Decimal | None


def quem_leva_o_centavo(alvos: Sequence[Alvo]) -> Alvo:
    """O pedido de MAIOR base (bling_total); empate → o menor nº do Bling."""
    return min(
        alvos,
        key=lambda a: (-(a.base if a.base is not None else ZERO), ordem_do_numero(a.pedido_bling)),
    )


def calcular_partes(
    total: Decimal,
    alvos: Sequence[Alvo],
    criterio: str,
    digitadas: dict[Any, Any] | None = None,
) -> list[tuple[Alvo, Decimal]]:
    """As partes do rateio na ordem dos `alvos`. Recusa (RateioInvalido) o que não fecha:
    base zero no proporcional, parte digitada ≤ 0 ou soma diferente, parte que zera."""
    total = centavos(total)
    if total <= ZERO:
        raise RateioInvalido("valor_nao_positivo", "o total a ratear precisa ser maior que zero")
    if not alvos:
        raise RateioInvalido(
            "sem_pedidos",
            "nenhum pedido no período — a despesa continua nas Cobranças",
        )
    if criterio not in CRITERIO_LABELS:
        raise RateioInvalido(
            "criterio_invalido",
            "critério inválido: use proporcional, iguais ou digitado",
            criterios=list(CRITERIO_LABELS),
        )
    if criterio == "digitado":
        return _partes_digitadas(total, alvos, digitadas)
    if criterio == "proporcional":
        sem_base = [a.pedido_bling for a in alvos if a.base is None or a.base <= ZERO]
        if sem_base:
            raise RateioInvalido(
                "base_zero",
                "pedido sem total não entra no proporcional: tire o pedido ou use partes "
                "iguais",
                pedidos=sem_base,
            )
        soma_bases = sum((a.base for a in alvos if a.base is not None), ZERO)
        brutas = [centavos(total * a.base / soma_bases) for a in alvos if a.base is not None]
    else:  # iguais
        brutas = [centavos(total / len(alvos)) for _ in alvos]
    partes = list(zip(alvos, brutas, strict=True))
    sobra = total - sum(brutas, ZERO)
    if sobra:
        leva = quem_leva_o_centavo(alvos)
        partes = [(a, v + sobra if a is leva else v) for a, v in partes]
    zeradas = [a.pedido_bling for a, v in partes if v <= ZERO]
    if zeradas:
        raise RateioInvalido(
            "parte_zerada",
            "o valor é pequeno demais pra tantos pedidos (alguma parte fica com 0,00): tire "
            "pedidos ou junte mais linhas",
            pedidos=zeradas,
        )
    conferir_soma(total, [v for _, v in partes])
    return partes


def _partes_digitadas(
    total: Decimal, alvos: Sequence[Alvo], digitadas: dict[Any, Any] | None
) -> list[tuple[Alvo, Decimal]]:
    if not digitadas:
        raise RateioInvalido(
            "partes_obrigatorias", "no critério digitado, informe o valor de cada pedido"
        )
    ids = {str(a.pedido_id) for a in alvos}
    chaves = {str(k): v for k, v in digitadas.items()}
    sobrando = sorted(set(chaves) - ids)
    faltando = [a.pedido_bling for a in alvos if str(a.pedido_id) not in chaves]
    if sobrando or faltando:
        raise RateioInvalido(
            "partes_nao_batem",
            "cada pedido escolhido precisa de um valor (e só eles)",
            faltando=faltando,
            sobrando=sobrando,
        )
    partes = [(a, centavos(chaves[str(a.pedido_id)])) for a in alvos]
    invalidas = [a.pedido_bling for a, v in partes if v <= ZERO]
    if invalidas:
        raise RateioInvalido(
            "parte_invalida", "toda parte precisa ser maior que zero", pedidos=invalidas
        )
    conferir_soma(total, [v for _, v in partes])
    return partes


def conferir_soma(total: Decimal, valores: Iterable[Decimal]) -> None:
    soma = sum(valores, ZERO)
    if soma != total:
        raise RateioInvalido(
            "soma_nao_bate",
            f"a soma das partes ({soma:.2f}) não bate com o total ({total:.2f})",
            soma=float(soma),
            total=float(total),
            diferenca=float(soma - total),
        )


def sobrou_com_rateio_novo(
    sobrou: Decimal | None,
    custo: Decimal | None,
    rateio_antigo: Decimal | None,
    rateio_novo: Decimal | None,
) -> tuple[Decimal | None, Decimal | None]:
    """Sobrou e margem de um pedido que a rodada NÃO recalcula (saiu da loja) quando a
    parte dele no rateio muda: a conta da última rodada, trocando só a parte (o Sobrou
    vazio — aguardando — continua vazio). Margem = sobrou ÷ custo, como no recálculo."""
    if sobrou is None:
        return None, None
    novo = sobrou + (rateio_antigo or ZERO) - (rateio_novo or ZERO)
    custo = custo or ZERO
    margem = (novo / custo).quantize(Decimal("0.0001")) if custo > ZERO else None
    if margem is not None and abs(margem) >= MARGEM_MAXIMA:
        margem = None
    return novo, margem


def passar_rateio_para_gemea(
    origem: ConciliacaoRateioOrigem,
    apagada: ConciliacaoMovimento,
    gemea: ConciliacaoMovimento,
    *,
    gemea_ja_rateada: bool,
) -> str:
    """A linha rateada vai ser apagada pelo robô (é a cópia pobre de uma linha gêmea
    completa): o rateio passa pra gêmea. Devolve o que aconteceu (em todos os casos a
    linha pobre SAI — ficar com as duas era a mesma despesa em dobro no extrato):

    * "gemea_com_pedido" — a gêmea está vinculada a um pedido, ou traz o nº de uma venda
      que a linha rateada não tinha (o pedido do Bling só é resolvido mais adiante na
      rodada): o rateio NÃO passa (um pedido e um rateio na mesma despesa contariam
      duas vezes). A origem fica sem linha — órfã: o vigia conta, o Resumo mostra em
      "Onde agir hoje" e a pessoa desfaz o rateio (revisão de 19/11: pular a pobre
      deixava a despesa em dobro sem aviso nenhum);
    * "gemea_ja_rateada" — a gêmea já está em outro rateio: a origem fica sem linha (o
      vigia conta como órfã e o Resumo mostra); a linha pobre pode sair;
    * "transferido" — a origem aponta pra gêmea, que vira "rateado" com quem/quando da
      linha apagada; a classificação que a gêmea tinha fica na origem (o desfazer
      devolve)."""
    venda_nova = gemea.pedido_marketplace and gemea.pedido_marketplace != apagada.pedido_marketplace
    if gemea.pedido_bling or venda_nova:
        origem.movimento_id = None
        return "gemea_com_pedido"
    if gemea_ja_rateada:
        origem.movimento_id = None
        return "gemea_ja_rateada"
    if gemea.classificacao and gemea.classificacao != RATEADO:
        origem.classificacao_anterior = gemea.classificacao
        origem.vinculado_por_anterior = gemea.vinculado_por
        origem.vinculado_em_anterior = gemea.vinculado_em
    origem.movimento_id = gemea.id
    origem.id_externo = gemea.id_externo
    gemea.classificacao = RATEADO
    gemea.vinculado_por, gemea.vinculado_em = apagada.vinculado_por, apagada.vinculado_em
    return "transferido"


# --- com banco ----------------------------------------------------------------------


async def origens_ativas(
    session: AsyncSession, movimento_ids: Iterable[Any]
) -> dict[UUID, ConciliacaoRateioOrigem]:
    """Origem ativa de cada linha (movimento_id → origem). Em lotes: o robô da duplicata
    pobre passa TODOS os ids dos pares da loja (2 por par) e o asyncpg recusa mais de
    32.767 parâmetros num comando — sem o lote, 16.384 pares derrubavam o recálculo da
    loja inteira, mesmo sem rateio nenhum (revisão de 19/11)."""
    ids = list({i for i in movimento_ids if i is not None})
    achadas: dict[UUID, ConciliacaoRateioOrigem] = {}
    for k in range(0, len(ids), LOTE_ORIGENS):
        rows = (
            await session.execute(
                select(ConciliacaoRateioOrigem)
                .where(
                    ConciliacaoRateioOrigem.ativa.is_(True),
                    ConciliacaoRateioOrigem.movimento_id.in_(ids[k : k + LOTE_ORIGENS]),
                )
                .execution_options(populate_existing=True)
            )
        ).scalars()
        achadas.update({o.movimento_id: o for o in rows if o.movimento_id is not None})
    return achadas


async def rateio_por_pedido(
    session: AsyncSession, integration_id: UUID, numeros: Iterable[str] | None = None
) -> dict[str, Decimal]:
    """Soma das partes ATIVAS da loja por nº do Bling — sempre filtrando a loja: o nº se
    repete entre contas (o molde do reembolso, que busca só pelo nº, não serve aqui)."""
    parte = ConciliacaoRateioParte
    q = (
        select(parte.pedido_bling, func.sum(parte.valor))
        .where(parte.integration_id == integration_id, parte.ativa.is_(True))
        .group_by(parte.pedido_bling)
    )
    if numeros is not None:
        alvo = {str(n) for n in numeros if n}
        if not alvo:
            return {}
        q = q.where(parte.pedido_bling.in_(alvo))
    return {str(n): centavos(v) for n, v in (await session.execute(q)).all() if n and v}


def _orfa(origem: ConciliacaoRateioOrigem, mov: ConciliacaoMovimento | None) -> bool:
    return (mov is None or mov.classificacao != RATEADO or bool(mov.pedido_bling)) and origem.ativa


async def vigiar_rateios(session: AsyncSession, loja: ConciliacaoLoja) -> dict[str, int]:
    """Vigia do rateio órfão (dentro do recálculo): origem ativa sem a linha, ou com a
    linha que deixou de ser "rateado". Tenta religar — a mesma linha, se ainda está sem
    pedido; senão a linha da mesma origem e id externo, sem pedido, sem outro rateio e
    com o mesmo valor — e a marca "rateado" de novo (quem/quando do rateio). O que não
    der fica contado como órfão (o Resumo mostra em "Onde agir hoje"); nunca some calado.
    """
    origem_t = ConciliacaoRateioOrigem
    linhas = (
        await session.execute(
            select(origem_t, ConciliacaoRateio)
            .join(ConciliacaoRateio, ConciliacaoRateio.id == origem_t.rateio_id)
            .where(origem_t.integration_id == loja.integration_id, origem_t.ativa.is_(True))
            .execution_options(populate_existing=True)
        )
    ).all()
    if not linhas:
        return {"religados": 0, "orfaos": 0}
    ligadas = {o.movimento_id for o, _ in linhas if o.movimento_id}
    movs = (
        {
            m.id: m
            for m in (
                await session.execute(
                    select(ConciliacaoMovimento).where(ConciliacaoMovimento.id.in_(ligadas))
                )
            ).scalars()
        }
        if ligadas
        else {}
    )
    problemas = [(o, r) for o, r in linhas if _orfa(o, movs.get(o.movimento_id))]
    if not problemas:
        return {"religados": 0, "orfaos": 0}
    ocupadas = {o.movimento_id for o, _ in linhas if o.movimento_id} - {
        o.movimento_id for o, _ in problemas
    }
    religados = 0
    # conta RATEIOS (o que o Resumo diz e o "Ver rateios" lista), não linhas: um rateio
    # do Ads de 3 dias que perde as 3 linhas é 1 rateio órfão
    orfaos: set[UUID] = set()
    for o, r in problemas:
        atual = movs.get(o.movimento_id)
        candidata = atual if (atual is not None and not atual.pedido_bling) else None
        if candidata is None and o.origem and o.id_externo:
            achada = (
                await session.execute(
                    select(ConciliacaoMovimento).where(
                        ConciliacaoMovimento.integration_id == loja.integration_id,
                        ConciliacaoMovimento.origem == o.origem,
                        ConciliacaoMovimento.id_externo == o.id_externo,
                        ConciliacaoMovimento.pedido_bling.is_(None),
                    )
                )
            ).scalar_one_or_none()
            candidata = achada
        if (
            candidata is not None
            and candidata.id not in ocupadas
            and valor_da_linha(candidata) == centavos(o.valor)
        ):
            o.movimento_id = candidata.id
            o.id_externo = candidata.id_externo
            candidata.classificacao = RATEADO
            candidata.vinculado_por = r.criado_por
            candidata.vinculado_em = r.criado_em
            ocupadas.add(candidata.id)
            religados += 1
            continue
        orfaos.add(r.id)
        logger.warning(
            "conciliacao_rateio_orfao",
            loja=loja.conta,
            rateio=str(r.id),
            origem=str(o.id),
            id_externo=o.id_externo,
        )
    if religados:
        await session.flush()
    return {"religados": religados, "orfaos": len(orfaos)}


async def contar_orfaos(session: AsyncSession, integration_ids: Sequence[UUID]) -> dict[UUID, int]:
    """Rateios com alguma origem ativa sem a linha (ou com a linha fora de "rateado"),
    por loja — o Resumo lê sem mexer em nada (quem religa é o recálculo). Conta
    RATEIOS distintos, não linhas (o texto diz "N rateio(s)" e o botão lista rateios)."""
    if not integration_ids:
        return {}
    origem_t = ConciliacaoRateioOrigem
    mov = ConciliacaoMovimento
    rows = (
        await session.execute(
            select(origem_t.integration_id, func.count(func.distinct(origem_t.rateio_id)))
            .select_from(origem_t)
            .outerjoin(mov, mov.id == origem_t.movimento_id)
            .where(
                origem_t.integration_id.in_(list(integration_ids)),
                origem_t.ativa.is_(True),
                _sem_a_linha(origem_t, mov),
            )
            .group_by(origem_t.integration_id)
        )
    ).all()
    return {iid: int(n) for iid, n in rows}


def _sem_a_linha(origem_t: Any, mov: Any) -> Any:
    """A condição de `_orfa` em SQL (com `mov` em outer join pela origem)."""
    return or_(
        origem_t.movimento_id.is_(None),
        mov.id.is_(None),
        mov.classificacao.is_distinct_from(RATEADO),
        and_(mov.pedido_bling.isnot(None), mov.pedido_bling != ""),
    )


def rateio_com_origem_orfa() -> Any:
    """EXISTS (ligado ao `ConciliacaoRateio` da consulta de fora): o rateio tem origem
    ativa órfã — a mesma regra de `contar_orfaos`, pra lista bater com o contador."""
    origem_t = ConciliacaoRateioOrigem
    mov = ConciliacaoMovimento
    return (
        select(origem_t.id)
        .select_from(origem_t)
        .outerjoin(mov, mov.id == origem_t.movimento_id)
        .where(
            origem_t.rateio_id == ConciliacaoRateio.id,
            origem_t.ativa.is_(True),
            _sem_a_linha(origem_t, mov),
        )
        .exists()
    )


async def partes_por_rateio(
    session: AsyncSession, rateio_ids: Iterable[UUID]
) -> tuple[dict[UUID, list[ConciliacaoRateioOrigem]], dict[UUID, list[ConciliacaoRateioParte]]]:
    """Origens e partes de cada rateio (todas, ativas ou não)."""
    ids = list(set(rateio_ids))
    origens: dict[UUID, list[ConciliacaoRateioOrigem]] = defaultdict(list)
    partes: dict[UUID, list[ConciliacaoRateioParte]] = defaultdict(list)
    if not ids:
        return origens, partes
    for o in (
        await session.execute(
            select(ConciliacaoRateioOrigem)
            .where(ConciliacaoRateioOrigem.rateio_id.in_(ids))
            .order_by(ConciliacaoRateioOrigem.data, ConciliacaoRateioOrigem.id)
            .execution_options(populate_existing=True)
        )
    ).scalars():
        origens[o.rateio_id].append(o)
    for p in (
        await session.execute(
            select(ConciliacaoRateioParte)
            .where(ConciliacaoRateioParte.rateio_id.in_(ids))
            .execution_options(populate_existing=True)
        )
    ).scalars():
        partes[p.rateio_id].append(p)
    for lista in partes.values():
        lista.sort(key=lambda p: ordem_do_numero(p.pedido_bling))
    return origens, partes


def origem_orfa(origem: ConciliacaoRateioOrigem, mov: ConciliacaoMovimento | None) -> bool:
    """A origem ativa perdeu a linha (ou a linha não está mais "rateado")."""
    return _orfa(origem, mov)
