"""O BRINDE do pedido não pago: a inclusão no pedido e a trava da NF (o dono, 05/11/2026).

3 h depois de um pedido criado e não finalizado, o motor manda a oferta (o brinde pela
faixa do valor, desde a M-881). Se a pessoa comprar, o brinde prometido entra NO MESMO
PEDIDO DO BLING. Desde 07/12/2026 (o dono: "se a compra foi feita daí já altera no
pedidos aqui do DaVinci e Bling … alteração agora é automática pelo sistema") quem põe
é o SISTEMA, assim que o pedido chega pago ao espelho (`brinde_auto.py`, que chama o
`adicionar` daqui com `user=None`); o botão do Comunicador fica de reserva para o que o
sistema não conseguir (sem saldo do brinde, Margem em análise, Bling fora do ar). Em 30
dias (até 07/12), 8 de 12 ofertas pagas ficaram sem o brinde porque ninguém clicou em
12 h. Quem tem o brinde prometido é
a linha do motor em `atendimento_automacao_registros` (`AUTOMACOES_BRINDE`) para
(loja, pedido) em `enviado`, `enviando` ou `revisar` (`ESTADOS_OFERTA_BRINDE`: o envio
ambíguo pode ter entregue, e a pessoa pode ter lido e pago): só o MESMO pedido — quem
cancela e compra de novo fica de fora nesta versão. O motor não grava nada além
disso; `atendimento_brindes` só ganha linha quando alguém (ou o sistema) age ou quando
o prazo vence.

A TELA PEDIDOS (`_registrar_no_pedidos`, 07/12/2026): o resumo do pedido em Pedidos
mostra a venda lida na conta mais as linhas de `pedido_alteracoes`; o brinde só aparece
lá com uma linha `produto_incluido` (a mesma do "Incluir" de Pedidos, que tem o mesmo
molde de PUT). Ela nasce junto com o estado, no clique e no automático, uma por pedido
(`idem_key`). O espelho (`bling_orders`) continua sendo o que a NF, a Margem e o
estoque leem.

A TRAVA DA NF (`segurados_pela_oferta`, chamada no `_candidatos` do sweep): o Bling
só recebe pedido PAGO, em situação 6, e o sweep pega em até 2 min — sem a trava a
NF sairia antes de alguém ver o botão. Fica fora da fila o pedido com oferta
enviada, sem linha `adicionado`/`dispensado`/`expirado`, que entrou no espelho há
menos de `BRINDE_SEGURA_NF_H`. Passado o prazo volta SOZINHO: nunca fica preso. A
ligação é `registro.pedido` = `bling_orders.numeroloja` (conferido em produção em
05/11: 234 de 234 na Shopee). Sem a loja no join de propósito: `store_info.
integration_id` está vazio nas 32 fichas Shopee/TikTok ativas, e o nº da plataforma
não se repete entre lojas. O relógio é `bling_orders.created_at` (o upsert do
pedido não o toca: é a 1ª vez que o espelho viu o pedido).

O PUT (`adicionar`) espelha a troca (`troca.py`): GET ao vivo, corpo do ÚLTIMO GET,
4xx = recusado e nada muda, qualquer outra falha = `incerto`, GETs decidem e o PUT
nunca se repete às cegas. Lock por pedido (`pg_advisory_xact_lock`).

O TOTAL DO PEDIDO NÃO MUDA (`compensar_desconto`): o item novo soma R$ 0,01 aos
produtos; as parcelas ficam como estão (o comprador pagou o mesmo) e o `total` o
Bling recalcula (`_COMPUTED_DROP`), então o `desconto` do PEDIDO sobe os mesmos R$
0,01. É o lugar onde a Shopee e o TikTok já põem o desconto, e o preço do item
vendido não muda. NÃO FOI TESTADO NO BLING REAL em 05/11: se o Bling recusar, é 4xx
e nada muda no pedido. Desconto em percentual: recusa, com a frase clara. Se o Bling
aceitar e o total ou as parcelas mudarem (`divergencia_de_valores`): `incerto`, com o
brinde no espelho e a NF segura, até bater ou o prazo vencer. Nunca `adicionado` em verde.

A MARGEM (conferido em 05/11): a linha de R$ 0,01 que custa R$ 22 tem margem de
-99,9% (`marketplace_margem` é por linha) e o robô (`margem_auto_hold`, BOOL_OR por
pedido) reprovaria TODO pedido com brinde quando o líquido da plataforma chegasse:
o pedido iria para 83955. Por isso o pino `Aprovado` no nome de quem clicou, com a
trilha, SÓ NA LINHA DO BRINDE: o WHERE do robô filtra por linha antes do BOOL_OR, a
linha de -99,9% sai da conta e o celular continua sendo julgado. O pino no pedido
inteiro faria quem atende aprovar uma Margem que o robô nem julgou (a troca é outro
caso: lá a decisão do dono é aprovar). Depois do brinde, o retrato é refeito por inteiro
na hora (`forcar`, M-889), com o pino de cada linha; dali em diante, com uma linha decidida,
o refresh direcionado pula o pedido e os números do celular chegam pelo `rebuild_all`, que é
por linha.
Pedido já `Pendente`/`Reprovado` é recusado: quem decide é a Margem. A prioridade de
estoque segue valendo: o lote de venda do brinde anda junto com o celular
(`_plano_estoque_unico`); `.cd` e sem lote ficam de fora dessa conta.

PELO DAVINCI, SEM O PUT NO BLING (11/12/2026, o Marco: "o estoque também é em Estoque no
DaVinci, o pedido é em Pedidos no DaVinci; alterar tem que alterar no DaVinci e mostrar que
alterou, não tem mais Bling"). Desde 10/12 o código do item chega sem o armazém (dg057+a001) e o
Bling não tem esse produto: o PUT do brinde foi recusado ("Não é possível integrar o estoque…")
e o brinde não entrou em lugar nenhum (pedido 313862). Agora o `adicionar`:
  * lê o pedido na conta (situação, NF, rastreio) como antes, mas NÃO escreve lá;
  * escreve o brinde só com o NÚMERO, sem o armazém no código (`a019`, `a075`), como todo código
    desde 10/12 (o Marco, 11/12: "era só pra escrever a019… o brinde vai vir do mesmo armazém do
    pedido"). De onde ele sai é a reserva do Estoque que decide: o item sem armazém segue o
    armazém do produto principal do pedido quando há saldo lá e, sem isso, fica no de maior
    Disponível (`erp_local/reserva_pedidos.seguir_principal`). O armazém escolhido volta para o
    DaVinci em `pedido_item_armazem` (separação, etiqueta, cerca por equipe);
  * confere no ESTOQUE do DaVinci (`saldo_lojas_erp.ler_saldos`), não no Bling, que algum
    registro do número tem Disponível;
  * guarda o item em `pedido_item_local`: o espelho do pedido passa a levá-lo toda vez que é
    gravado (`bling_orders.upsert_order`), e por ele o Estoque reserva e dá baixa, a planilha da
    NF e a separação o leem. O pino, a linha em Pedidos, o estado e a nota são os de sempre.
`ATENDIMENTO_BRINDE_PELO_BLING=true` volta ao PUT de antes (de reserva).

Texto de cliente nunca vai para o log nem para a tabela: só ids, códigos e SKUs.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import String, and_, cast, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AtendimentoAutomacaoRegistro,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoPedidoComprador,
    BlingOrder,
    Integration,
    NfFaturamento,
    Product,
    StoreInfo,
    User,
)
from app.models.atendimento_brinde import AtendimentoBrinde
from app.models.pedido_situacao import TIPO_PRODUTO_INCLUIDO, PedidoAlteracao
from app.services import bling_orders as bling_orders_svc
from app.services import pedido_itens_locais, saldo_lojas_erp, verificar_margem
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import brinde_centro, etiqueta_fatos
from app.services.atendimento import troca as _troca
from app.services.atendimento.automacoes_catalogo import (
    ESTADOS_OFERTA_BRINDE,
    brinde_do_resumo,
    conta_do_brinde,
)
from app.services.atendimento.cliente import CANCELADOS, SEM_PAGAMENTO
from app.services.atendimento.constantes import (
    AUTOMACOES_BRINDE,
    AUTOMACOES_NAO_PAGO_AVISO,
    BRINDE_ROTULOS,
    BRINDE_SEGURA_NF_H,
    BRINDE_SKU,
    BRINDE_VALOR_NF,
)
from app.services.bling_situacoes import SITUACAO_AGUARDANDO_CANCELAMENTO_STR
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.margem_audit import record_margem_audit
from app.services.prioridade_estoque import (
    _SWEEP_LOCK_KEY as _CHAVE_ROBO_PRIORIDADE,
)
from app.services.prioridade_estoque import (
    _ConsultaFalhouError,
    _produto_exato,
    _saldo,
    _tag_de,
)
from app.services.prioridade_estoque_movimentos import _SITUACOES_MORTAS

logger = structlog.get_logger()

# ── Estados (`atendimento_brindes.estado`) ────────────────────────────────
ADICIONADO = "adicionado"
DISPENSADO = "dispensado"
EXPIRADO = "expirado"
INCERTO = "incerto"
# Os que soltam a NF. `incerto` não solta: o brinde pode estar lá.
SOLTAM_NF = (ADICIONADO, DISPENSADO, EXPIRADO)

SITUACAO_EM_ABERTO = "6"
ORIGEM_MARGEM = "atendimento_brinde"
PINO_APROVADO = "Aprovado"
PINOS_EM_ANALISE = frozenset({"Pendente", "Reprovado"})

ROTULOS = BRINDE_ROTULOS
# Sem pessoa (`user=None`, o brinde automático): o nome nas notas, em Pedidos e no log.
NOME_ROBO = "Sistema"
# A origem gravada em `pedido_alteracoes.dados` da linha do brinde em Pedidos.
ORIGEM_NO_PEDIDOS = "atendimento_brinde"
# A origem do brinde em `pedido_item_local` (o item que o DaVinci põe no pedido).
ORIGEM_LOCAL = "atendimento_brinde"
# `.us` é capa de iPhone (`a019.us`, `a075.us`), não o brinde: nunca.
LOTE_PROIBIDO = "us"
LOTE_RESERVA = "cd"
# Acessório no kit (`dg053.sp+a001.sp`): o lote que vale é o do celular.
_ACESSORIO = re.compile(r"^a\d")

# Depois de um `incerto`: o PUT sem resposta pode chegar depois. O clique seguinte
# começa sempre pelo GET; sem o brinde lá, só tenta de novo passada esta folga.
FOLGA_INCERTO = timedelta(minutes=2)
# Os GETs de conferência depois do PUT sem resposta (s), como a troca.
ESPERAS_CONFERENCIA_S: tuple[float, ...] = _troca.ESPERAS_CONFERENCIA_S
# A janela de quem expira e de quem aparece na lista (a mesma do sweep).
JANELA = timedelta(days=7)
# Por quantas horas o alerta do brinde expirado fica na lista.
ALERTA_H = 48
MAX_EXPIRADOS_POR_PASSADA = 200

NOTA_EXPIROU = "Brinde não adicionado em 12 h: a NF seguiu sem ele."
NOTA_EXPIROU_INCERTO = (
    "Brinde: Pedidos não confirmou a inclusão em 12 h e a NF seguiu. Confira o pedido em Pedidos."
)

TEXTOS = {
    "sem_oferta": "Este pedido não tem oferta de brinde enviada.",
    "ainda_nao_pago": "O pedido ainda não chegou a Pedidos (Pedidos só recebe pedido pago).",
    "pedido_em_dobro": "Há outro pedido vivo em Pedidos com o mesmo número da loja.",
    "dispensado": "Alguém já escolheu não adicionar este brinde.",
    "ja_adicionado": "O brinde já está no pedido.",
    "sem_tipo": "Não sei qual brinde este pedido ganha: confira os itens do pedido.",
    "sku_invalido": "Este produto não é o brinde deste pedido.",
    "nf_emitida": "O pedido já tem NF (emitida ou em emissão): o brinde ficaria fora dela.",
    "em_fila_nf": "O pedido está na fila da NF: o brinde ficaria fora dela.",
    "rastreio": "O pedido já tem rastreio.",
    "situacao_mudou": "O pedido não está Em aberto em Pedidos.",
    "margem_em_analise": "O pedido está em análise na Margem: decida lá primeiro.",
    "bling_indisponivel": (
        "O sistema de pedidos não respondeu agora: tente de novo em instantes. Nada foi escrito."
    ),
    "sem_saldo": "Sem saldo do brinde no Estoque, em nenhum armazém.",
    "estoque_indisponivel": (
        "O Estoque não respondeu agora: tente de novo em instantes. Nada foi escrito."
    ),
    "desconto_percentual": (
        "O pedido tem desconto em percentual: não dá para manter o total igual. Adicione à mão."
    ),
    "espere_incerto": (
        "Pedidos não respondeu à última tentativa e ainda não mostra o brinde: "
        "espere 2 minutos e clique de novo."
    ),
    "incerto": (
        "O sistema de pedidos não respondeu e não sei se o brinde entrou: clique de novo em "
        "instantes (ele confere antes de qualquer coisa)."
    ),
    "espelho_atrasado": (
        "O sistema de pedidos já tem o brinde, mas o DaVinci não atualizou o pedido: clique de "
        "novo."
    ),
    "incerto_nao_dispensa": (
        "O brinde pode já estar no pedido: clique em adicionar para conferir."
    ),
    "sem_permissao": "Quem responde no atendimento é quem adiciona o brinde.",
    # Só o automático: o robô da prioridade de estoque está escrevendo nos pedidos agora.
    "robo_ocupado": "O robô do estoque está mexendo nos pedidos agora: tento na próxima rodada.",
}


# O `incerto` que passa sozinho (o Bling não respondeu, o espelho atrasou): o automático
# volta a ele. O outro `incerto` leva o aviso de valores (`divergencia_de_valores`: o total
# ou as parcelas mudaram) e é da pessoa: repetir o clique aceita a diferença.
# As outras são as frases de antes, como ficaram em `atendimento_brindes.erro`: o brinde
# parado com elas segue voltando sozinho. São só comparação, nunca escritas de novo: as da
# M-887 (15/12/2026, "Pedidos …") e as de antes dela ("O Bling …"); a M-1027 (17/12) trocou
# "Pedidos" por "O sistema de pedidos" no texto de tela.
ERROS_QUE_PASSAM = (
    TEXTOS["incerto"],
    TEXTOS["espelho_atrasado"],
    "Pedidos não respondeu e não sei se o brinde entrou: clique de novo em instantes "
    "(ele confere antes de qualquer coisa).",
    "Pedidos já tem o brinde, mas o DaVinci não atualizou o pedido: clique de novo.",
    "O Bling não respondeu e não sei se o brinde entrou: clique de novo em instantes "
    "(ele confere antes de qualquer coisa).",
    "O Bling já tem o brinde, mas o DaVinci não atualizou o pedido: clique de novo.",
)


class BrindeRecusado(Exception):  # noqa: N818 — nome do domínio, como TrocaRecusada
    """O brinde não pôde ser adicionado. `code` é estável; `status` é o HTTP."""

    def __init__(self, code: str, detail: str | None = None, *, status: int = 409) -> None:
        self.code = code
        self.detail = detail or TEXTOS.get(code, code)
        self.status = status
        super().__init__(code)


@dataclass
class _Espelho:
    """O pedido no espelho do Bling (a linha viva com este nº da plataforma)."""

    numero: str
    bling_id: int | None
    loja: str | None
    situacao: str | None
    pino: str | None
    aprovado_por: UUID | None
    entrou_em: datetime | None
    itens: list[dict[str, Any]] = field(default_factory=list)


def _agora() -> datetime:
    return datetime.now(UTC)


def _prazo() -> timedelta:
    return timedelta(hours=BRINDE_SEGURA_NF_H)


# ── Puras ─────────────────────────────────────────────────────────────────


def familia_do_sku(sku: str | None) -> str | None:
    """A chave em `BRINDE_SKU` ("airtag", "fone"…) ou None: é um brinde? `.us` nunca é. PURA."""
    limpo = (sku or "").strip().lower()
    for tipo, base in BRINDE_SKU.items():
        if limpo == base:
            return tipo
        if limpo.startswith(f"{base}.") and limpo.rsplit(".", 1)[1] != LOTE_PROIBIDO:
            return tipo
    return None


def lote_do_vendido(skus: Iterable[str | None]) -> str | None:
    """O lote do item vendido (`dg002.sp` → `sp`); no kit, o do celular. PURA.

    O brinde que já está no pedido não conta. Acessório só vale se não houver outro.
    """
    reserva: str | None = None
    for sku in skus:
        for pedaco in (sku or "").lower().split("+"):
            pedaco = pedaco.strip()
            if not pedaco or familia_do_sku(pedaco):
                continue
            lote = _tag_de(pedaco)
            if lote is None or lote == LOTE_PROIBIDO:
                continue
            if not _ACESSORIO.match(pedaco):
                return lote
            reserva = reserva or lote
    return reserva


def skus_candidatos(tipo: str, lote: str | None) -> list[str]:
    """Na ordem: o lote do item vendido, depois o CD. O chaveiro não tem lote. PURA."""
    base = BRINDE_SKU[tipo]
    if tipo == "chaveiro":
        return [base]
    nomes = [f"{base}.{lote}"] if lote and lote != LOTE_PROIBIDO else []
    reserva = f"{base}.{LOTE_RESERVA}"
    return nomes if reserva in nomes else [*nomes, reserva]


def _nome(user: User | None) -> str:
    """Quem pôs o brinde: a pessoa do clique; sem pessoa, o sistema (`NOME_ROBO`). PURA."""
    return _troca._nome(user) if user is not None else NOME_ROBO


def _uid(user: User | None) -> UUID | None:
    return user.id if user is not None else None


def linha_observacao(sku: str, nome: str | None) -> str:
    """A linha nas Observações (`compose_observacoes` põe o "dd/mm - " na frente). PURA.

    Sem nome = o automático. O começo, até a vírgula, é a marca que o "Incluir" de Pedidos
    procura para não tomar o brinde por um Incluir (`pedido_alteracoes.linha_incluida`).
    """
    quem = f"por {nome}" if nome else "automático"
    return f"BRINDE {sku} (oferta do não pago, {quem})"


def texto_no_pedidos(nome: str | None, sku: str) -> str:
    """O texto da linha em ALTERAÇÕES da tela Pedidos, no molde do "Produto incluído". PURA."""
    produto = f"{nome} ({sku})" if nome else sku
    return f"Brinde incluído (oferta do não pago): {produto} · Qtd 1 · 0,01"


def brinde_nos_itens(order: Mapping[str, Any], tipo: str) -> str | None:
    """O SKU do brinde se a linha de R$ 0,01 já está no pedido. PURA.

    O mesmo produto comprado de verdade (a preço cheio) não é o brinde.
    """
    for item in _troca._itens_vivos(order):
        codigo = str(item.get("codigo") or "").strip()
        if familia_do_sku(codigo) != tipo:
            continue
        try:
            valor = Decimal(str(item.get("valor") or 0))
        except InvalidOperation:
            continue
        if abs(valor - Decimal(str(BRINDE_VALOR_NF))) < Decimal("0.005"):
            return codigo
    return None


def compensar_desconto(body: dict[str, Any]) -> None:
    """O `desconto` do pedido sobe R$ 0,01: o total e as parcelas ficam iguais. Muda `body`."""
    atual = body.get("desconto") if isinstance(body.get("desconto"), Mapping) else {}
    unidade = str(atual.get("unidade") or "REAL").strip().upper()
    try:
        valor = Decimal(str(atual.get("valor") or 0))
    except InvalidOperation as e:
        raise BrindeRecusado("desconto_percentual") from e
    if unidade != "REAL" and valor != 0:
        raise BrindeRecusado("desconto_percentual")
    novo = (valor + Decimal(str(BRINDE_VALOR_NF))).quantize(Decimal("0.01"))
    body["desconto"] = {**atual, "valor": float(novo), "unidade": "REAL"}


def corpo_do_put(
    order: Mapping[str, Any], *, sku: str, produto: Mapping[str, Any], nome: str | None
) -> dict[str, Any]:
    """O corpo do último GET + o item novo SEM `id` + a linha nas Observações. PURA."""
    body = build_observacoes_put_body(
        dict(order), compose_observacoes(order.get("observacoes"), linha_observacao(sku, nome))
    )
    bruto = produto.get("raw") if isinstance(produto.get("raw"), Mapping) else {}
    body["itens"] = [
        *(body.get("itens") or []),
        {
            "codigo": sku,
            "descricao": produto.get("name") or sku,
            "unidade": bruto.get("unidade") or "UN",
            "quantidade": 1,
            "valor": BRINDE_VALOR_NF,
            "produto": {"id": int(produto["id"])},
        },
    ]
    compensar_desconto(body)
    return body


def _valores_das_parcelas(order: Mapping[str, Any]) -> list[Decimal]:
    parcelas = order.get("parcelas")
    if not isinstance(parcelas, list):
        return []
    valores = (_troca._dec(p.get("valor")) for p in parcelas if isinstance(p, Mapping))
    return [v for v in valores if v is not None]


def divergencia_de_valores(
    depois: Mapping[str, Any], antes: Mapping[str, Any] | None = None
) -> str | None:
    """O aviso se o total ou as parcelas não ficaram como o comprador pagou. PURA.

    Com o `antes` (o GET logo antes do PUT): o total e as parcelas têm de ser os mesmos.
    Sem ele (o clique seguinte, o brinde posto à mão): as parcelas têm de somar o total.
    """
    total = _troca._dec(depois.get("total"))
    parcelas = _valores_das_parcelas(depois)
    fim = "A NF segue segura: corrija em Pedidos e clique de novo."
    if antes is not None:
        total_antes = _troca._dec(antes.get("total"))
        if total_antes is not None and total is not None and total_antes != total:
            return f"Atenção: o total em Pedidos mudou de {total_antes} para {total}. {fim}"
        if _valores_das_parcelas(antes) != parcelas:
            return f"Atenção: as parcelas em Pedidos mudaram. {fim}"
        return None
    if total is not None and parcelas and sum(parcelas, Decimal(0)) != total:
        return f"Atenção: as parcelas não somam o total ({total}) em Pedidos. {fim}"
    return None


def retrato_dos_valores(order: Mapping[str, Any]) -> dict[str, Any]:
    """O total e as parcelas de um GET, só o que o `divergencia_de_valores` lê. PURA.

    O automático guarda o retrato de ANTES do PUT que ficou sem resposta e devolve na
    tentativa seguinte (`adicionar(antes=...)`): sem ele, o "já estava" só conferia a soma.
    """
    total = _troca._dec(order.get("total"))
    return {
        "total": str(total) if total is not None else None,
        "parcelas": [{"valor": str(v)} for v in _valores_das_parcelas(order)],
    }


# ── A trava da NF ─────────────────────────────────────────────────────────


async def segurados_pela_oferta(session: AsyncSession, numeros: list[str]) -> set[str]:
    """Os nºs do Bling que ficam FORA da fila da NF agora. Erro sobe: o sweep trata."""
    if not numeros:
        return set()
    r = AtendimentoAutomacaoRegistro
    linhas = await session.execute(
        select(BlingOrder.numero)
        .join(
            r,
            and_(
                r.pedido == BlingOrder.numeroloja,
                r.automacao.in_(AUTOMACOES_BRINDE),
                r.estado.in_(ESTADOS_OFERTA_BRINDE),
            ),
        )
        .outerjoin(
            AtendimentoBrinde,
            and_(
                AtendimentoBrinde.integration_id == r.integration_id,
                AtendimentoBrinde.pedido == r.pedido,
            ),
        )
        .where(
            BlingOrder.numero.in_(numeros),
            or_(AtendimentoBrinde.id.is_(None), AtendimentoBrinde.estado.not_in(SOLTAM_NF)),
        )
        .group_by(BlingOrder.numero)
        .having(func.min(BlingOrder.created_at) > _agora() - _prazo())
    )
    return {n for n in linhas.scalars() if n}


# ── O filtro "Aguardando pagamento" ─────────────
# O dono, 06/11/2026: "da pra botar um filtro a mais ali em filtros aguardando
# pagamento pra gente ver essas". Quem ainda pode pagar: nos 30 dias medidos
# (05/10 a 02/11), 3 dias cobrem todos os pagamentos depois das 3 h (144 de 144),
# e a Shopee e o TikTok cancelam o não pago em cerca de 1 dia. O prazo protege
# do índice que não relê o pedido: o do TikTok só viu sair de `UNPAID` o cancelado.
JANELA_AGUARDANDO_PAGAMENTO = timedelta(days=3)


def aguardando_pagamento_sql(agora: datetime, c: Any = AtendimentoConversa) -> Any:
    """A conversa recebeu o lembrete ou a oferta e o pedido segue não pago? Nunca NULL.

    Não pago = `UNPAID` no índice, dentro de `JANELA_AGUARDANDO_PAGAMENTO` e fora
    do Bling (o Bling só recebe pedido pago, e o índice é lido de hora em hora).
    A oferta vale como em `_oferta` (`ESTADOS_OFERTA_BRINDE`). Subconsulta sem
    correlação: o /resumo conta por ela em cada loja e ela só roda uma vez.
    """
    r = AtendimentoAutomacaoRegistro
    p = AtendimentoPedidoComprador
    return c.id.in_(
        select(r.conversa_id)
        .join(p, and_(p.integration_id == r.integration_id, p.pedido == r.pedido))
        .where(
            r.automacao.in_(AUTOMACOES_NAO_PAGO_AVISO),
            r.estado.in_(ESTADOS_OFERTA_BRINDE),
            r.conversa_id.is_not(None),
            p.status == "UNPAID",
            p.criado_em >= agora - JANELA_AGUARDANDO_PAGAMENTO,
            ~select(BlingOrder.id).where(BlingOrder.numeroloja == r.pedido).exists(),
        )
    )


# ── A aba Cupom da ficha (M-887, 15/12/2026): na Caixa e na tela Pedidos ───

# Quem avisa o pedido que espera o pagamento: só nessas a oferta existe (`AUTOMACOES_BRINDE`).
PLATAFORMAS_COM_OFERTA = frozenset({"shopee", "tiktok"})
# As que põem o pedido em Em aberto antes de a loja receber (`erp_local/reserva_pedidos.py`,
# 14/12/2026): nelas, estar em Pedidos não prova o pagamento; só a situação que anda.
_ENTRAM_SEM_PAGAR = frozenset({"aliexpress", "shein"})
_SITUACOES_SEM_PROVA = frozenset(
    {"", SITUACAO_EM_ABERTO, SITUACAO_AGUARDANDO_CANCELAMENTO_STR, *_SITUACOES_MORTAS}
)


async def bloco_cupom(
    session: AsyncSession,
    pedido: str | None,
    integration_id: UUID | None = None,
    conversa_id: UUID | None = None,
) -> dict[str, Any] | None:
    """O brinde da oferta de um pedido, para a aba Cupom. SÓ BANCO, e nada do comprador.

    `pedido` = o nº na plataforma; sem ele, o da oferta enviada na conversa. A loja: a dada;
    senão a da oferta; senão a do índice; senão só a plataforma, pela loja de `bling_orders`.
    O centro, a faixa e o brinde são os PROMETIDOS na oferta (M-881); sem promessa, a mesma
    conta, agora. Fora da Shopee e do TikTok, `sem_oferta`: eles só informam, sem brinde.
    O nome e o código só do brinde que pode entrar: o da oferta enviada, o da linha de
    `atendimento_brindes` ou o de quem ainda espera o pagamento. Quem pagou sem receber a
    oferta não ganha nada, e a aba diz "Sem brinde".
    None = o DaVinci não conhece o pedido.
    """
    pedido = (pedido or "").strip()
    oferta = await _oferta_do_cupom(session, pedido, integration_id, conversa_id)
    if not pedido:
        pedido = (oferta.pedido if oferta is not None else None) or ""
    if not pedido:
        return None
    integration_id = integration_id or (oferta.integration_id if oferta is not None else None)
    p = AtendimentoPedidoComprador
    busca = select(p).where(p.pedido == pedido).order_by(p.atualizado_em.desc()).limit(1)
    if integration_id is not None:
        busca = busca.where(p.integration_id == integration_id)
    indice = (await session.execute(busca)).scalar_one_or_none()
    if indice is not None:
        integration_id = indice.integration_id
    linhas = await _linhas_do_cupom(session, pedido)
    if oferta is None and indice is None and not linhas:
        return None
    plataforma = await _plataforma_do_cupom(session, integration_id, linhas)
    com_oferta = plataforma in PLATAFORMAS_COM_OFERTA
    linha = await _linha(session, integration_id, pedido) if integration_id is not None else None
    itens = [
        {"sku": x.item_codigo, "descricao": x.item_descricao, "quantidade": x.item_quantidade}
        for x in linhas
        if x.item_codigo
    ]
    # O total é o de agora (o comprador pode ter pago outro valor); a faixa, a prometida.
    total = indice.total if indice is not None else None
    if total is None:
        total = next((float(x.total) for x in linhas if x.total is not None), None)
    promessa = oferta.brinde if oferta is not None else None
    if isinstance(promessa, Mapping):
        conta = dict(promessa)
        total = conta.get("total") if total is None else total
    else:
        resumo = (indice.itens_resumo or "").strip() if indice is not None else ""
        conta = await _conta_do_cupom(session, integration_id, resumo, itens, total)
        if oferta is not None:
            # A oferta de antes da M-881, sem a promessa: o brinde da mensagem que o cliente
            # leu, o mesmo que entra quando ele paga (`_tipo_do_pedido`), não o da faixa.
            tipo = await _tipo_do_pedido(session, oferta.integration_id, pedido, itens)
            conta.update(codigo=BRINDE_SKU.get(tipo or ""), nome=ROTULOS.get(tipo or ""))
    if linha is not None and linha.tipo in BRINDE_SKU:
        conta.update(codigo=BRINDE_SKU[linha.tipo], nome=ROTULOS[linha.tipo])
    # O critério de `aguardando_pagamento_sql`, deste pedido, com ou sem mensagem.
    aguardando = (
        indice is not None
        and indice.status == "UNPAID"
        and indice.criado_em is not None
        and indice.criado_em >= _agora() - JANELA_AGUARDANDO_PAGAMENTO
        and not linhas
    )
    com_brinde = com_oferta and (oferta is not None or linha is not None or aguardando)
    return {
        "plataforma": plataforma,
        "pago": _pago(plataforma, indice.status if indice is not None else None, linhas),
        "centro": conta.get("centro"),
        "total": total,
        "piso": conta.get("piso"),
        "ate": conta.get("ate"),
        "nome": conta.get("nome") if com_brinde else None,
        "codigo": conta.get("codigo") if com_brinde else None,
        "pedido_criado": _iso(indice.criado_em) if indice is not None else None,
        "mensagem": await _mensagem_da_oferta(session, oferta) if oferta is not None else None,
        "aguardando_pagamento": aguardando,
        "situacao": linha.estado if linha is not None else None,
        "sem_oferta": not com_oferta,
    }


async def _oferta_do_cupom(
    session: AsyncSession, pedido: str, integration_id: UUID | None, conversa_id: UUID | None
) -> AtendimentoAutomacaoRegistro | None:
    """A oferta enviada deste pedido; sem o nº, a última enviada na conversa."""
    r = AtendimentoAutomacaoRegistro
    busca = select(r).where(r.automacao.in_(AUTOMACOES_BRINDE), r.estado.in_(ESTADOS_OFERTA_BRINDE))
    if pedido:
        busca = busca.where(r.pedido == pedido)
    elif conversa_id is not None:
        busca = busca.where(r.conversa_id == conversa_id, r.pedido.is_not(None))
    else:
        return None
    if integration_id is not None:
        busca = busca.where(r.integration_id == integration_id)
    return (await session.execute(busca.order_by(r.devido_em.desc()).limit(1))).scalar_one_or_none()


async def _linhas_do_cupom(session: AsyncSession, pedido: str) -> list[Any]:
    """As linhas do pedido em `bling_orders` pelo nº da plataforma: as de um pedido só, o vivo
    mais recente (`_espelho` recusa o pedido em dobro; aqui é só leitura)."""
    b = BlingOrder
    linhas = (
        await session.execute(
            select(
                b.numero,
                b.loja,
                b.situacao,
                b.total,
                b.item_codigo,
                b.item_descricao,
                b.item_quantidade,
            )
            .where(b.numeroloja == pedido)
            .order_by(b.data.desc().nullslast(), b.numero.desc(), b.item_index)
        )
    ).all()
    usadas = [x for x in linhas if x.situacao not in _SITUACOES_MORTAS] or linhas
    return [x for x in usadas if x.numero == usadas[0].numero]


async def _plataforma_do_cupom(
    session: AsyncSession, integration_id: UUID | None, linhas: Sequence[Any]
) -> str | None:
    """A chave do Atendimento ("ml", "shopee"…): a da conta; sem conta, a da loja do pedido."""
    nome: Any = None
    if integration_id is not None:
        nome = await session.scalar(
            select(Integration.platform).where(Integration.id == integration_id)
        )
    if nome is None and linhas and linhas[0].loja:
        nome = await session.scalar(
            select(StoreInfo.platform)
            .where(StoreInfo.bling_store_id == linhas[0].loja)
            .order_by(StoreInfo.archived_at.desc().nulls_first())
            .limit(1)
        )
    return etiqueta_fatos.normalizar_plataforma(getattr(nome, "value", nome))


async def _conta_do_cupom(
    session: AsyncSession,
    integration_id: UUID | None,
    resumo: str,
    itens: Sequence[Mapping[str, Any]],
    total: float | None,
) -> dict[str, Any]:
    """A conta da oferta (`conta_do_brinde`) pelos itens do índice (`resumo`); sem eles, pelos
    do pedido em `bling_orders`, sem o próprio brinde. Sem conta ligada, só o item decide."""
    resumo = resumo or "; ".join(
        f"{i.get('quantidade') or 1}x {i.get('descricao') or ''}"
        for i in itens
        if not familia_do_sku(i.get("sku"))
    )
    centros: frozenset[str] = frozenset()
    if integration_id is not None:
        das_contas = await brinde_centro.centros_das_contas(session, {integration_id})
        centros = das_contas.get(integration_id, centros)
    _, conta = conta_do_brinde(centros, resumo, total)
    return conta or {}


async def _mensagem_da_oferta(
    session: AsyncSession, oferta: AtendimentoAutomacaoRegistro
) -> dict[str, Any] | None:
    """A parte de TEXTO da oferta (na Shopee a 1ª é o cartão do pedido). A que falhou não saiu."""
    ids = [str(i) for i in (oferta.mensagem_ids or [])]
    if not ids:
        return None
    m = AtendimentoMensagem
    linhas = (
        await session.execute(
            select(m.id, m.enviada_em, m.texto).where(
                m.id.in_([UUID(i) for i in ids]), m.tipo == "texto", m.status != "falhou"
            )
        )
    ).all()
    if not linhas:
        return None
    primeira = min(linhas, key=lambda x: ids.index(str(x.id)))
    return {"enviada_em": _iso(primeira.enviada_em), "texto": primeira.texto}


def _pago(plataforma: str | None, status: str | None, linhas: Sequence[Any]) -> bool:
    """O pedido foi pago? Em Pedidos só entra pedido pago, menos os da AliExpress e da Shein
    (`_ENTRAM_SEM_PAGAR`); fora dele, quem diz é o status do índice. PURA."""
    if linhas:
        if plataforma not in _ENTRAM_SEM_PAGAR:
            return True
        return any((x.situacao or "").strip() not in _SITUACOES_SEM_PROVA for x in linhas)
    lido = (status or "").strip().lower()
    return bool(lido) and lido not in CANCELADOS and lido not in SEM_PAGAMENTO


def _iso(quando: datetime | None) -> str | None:
    if quando is None:
        return None
    return (quando if quando.tzinfo else quando.replace(tzinfo=UTC)).isoformat()


# ── As leituras ───────────────────────────────────────────────────────────


async def _oferta(
    session: AsyncSession, integration_id: UUID, pedido: str
) -> AtendimentoAutomacaoRegistro | None:
    r = AtendimentoAutomacaoRegistro
    return (
        await session.execute(
            select(r)
            .where(
                r.integration_id == integration_id,
                r.pedido == pedido,
                r.automacao.in_(AUTOMACOES_BRINDE),
                r.estado.in_(ESTADOS_OFERTA_BRINDE),
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def _linha(
    session: AsyncSession, integration_id: UUID, pedido: str
) -> AtendimentoBrinde | None:
    return (
        await session.execute(
            select(AtendimentoBrinde).where(
                AtendimentoBrinde.integration_id == integration_id,
                AtendimentoBrinde.pedido == pedido,
            )
        )
    ).scalar_one_or_none()


async def _espelho(session: AsyncSession, pedido: str) -> _Espelho | None:
    """O pedido vivo com este nº da plataforma. Dois vivos = `pedido_em_dobro`."""
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.bling_id,
                BlingOrder.loja,
                BlingOrder.situacao,
                BlingOrder.status,
                BlingOrder.aprovado_por,
                BlingOrder.created_at,
                BlingOrder.item_codigo,
                BlingOrder.item_descricao,
                BlingOrder.item_quantidade,
            )
            .where(BlingOrder.numeroloja == pedido)
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    vivas = [x for x in linhas if x.situacao not in _SITUACOES_MORTAS]
    if not linhas:
        return None
    usadas = vivas or linhas
    if len({x.numero for x in vivas}) > 1:
        raise BrindeRecusado("pedido_em_dobro")
    primeira = usadas[0]
    return _Espelho(
        numero=primeira.numero,
        bling_id=next((int(x.bling_id) for x in usadas if x.bling_id), None),
        loja=primeira.loja,
        situacao=primeira.situacao,
        pino=next((x.status for x in usadas if (x.status or "").strip()), None),
        aprovado_por=next((x.aprovado_por for x in usadas if x.aprovado_por), None),
        entrou_em=min((x.created_at for x in usadas if x.created_at), default=None),
        itens=[
            {"sku": x.item_codigo, "descricao": x.item_descricao, "quantidade": x.item_quantidade}
            for x in usadas
            if x.item_codigo
        ],
    )


async def _tipo_do_pedido(
    session: AsyncSession, integration_id: UUID, pedido: str, itens: list[dict[str, Any]]
) -> str | None:
    """O que foi PROMETIDO na oferta (`registros.brinde`, M-881), sem recalcular: o valor e os
    centros da conta podem ter mudado entre a mensagem e o pagamento.

    A oferta de antes da M-881 não tem a promessa: pelo `itens_resumo` do índice (o que ela
    leu). O índice não tem TikTok: sem a linha lá, pelos nomes dos itens no espelho, sem o
    próprio brinde.
    """
    oferta = await _oferta(session, integration_id, pedido)
    promessa = oferta.brinde if oferta is not None else None
    if isinstance(promessa, Mapping) and (prometido := familia_do_sku(promessa.get("codigo"))):
        return prometido
    resumo = await session.scalar(
        select(AtendimentoPedidoComprador.itens_resumo).where(
            AtendimentoPedidoComprador.integration_id == integration_id,
            AtendimentoPedidoComprador.pedido == pedido,
        )
    )
    if (resumo or "").strip():
        return brinde_do_resumo(resumo)
    vendidos = [i for i in itens if not familia_do_sku(i.get("sku"))]
    return brinde_do_resumo(
        "; ".join(f"{i.get('quantidade') or 1}x {i.get('descricao') or ''}" for i in vendidos)
    )


async def _nf_bloqueia(session: AsyncSession, numero: str) -> str | None:
    """O código da trava da NF no banco, ou None. A planilha da NF congela na fila."""
    status_nf = await session.scalar(
        select(NfFaturamento.status_faturamento).where(NfFaturamento.pedido_bling == numero)
    )
    if (status_nf or "").strip().lower() in ("ok", "processando") or await _troca._tem_nf(
        session, numero
    ):
        return "nf_emitida"
    if await _troca._em_fila_nf(session, numero):
        return "em_fila_nf"
    return None


async def _conversa(
    session: AsyncSession,
    integration_id: UUID,
    pedido: str,
    conversa_id: UUID | None,
) -> AtendimentoConversa | None:
    if conversa_id is not None:
        c = await session.get(AtendimentoConversa, conversa_id)
        if c is not None:
            return c
    return (
        await session.execute(
            select(AtendimentoConversa)
            .where(
                AtendimentoConversa.integration_id == integration_id,
                AtendimentoConversa.pedido_marketplace == pedido,
            )
            .order_by(AtendimentoConversa.ultima_mensagem_em.desc().nulls_last())
            .limit(1)
        )
    ).scalar_one_or_none()


# ── As escritas ───────────────────────────────────────────────────────────


async def _lock(session: AsyncSession, integration_id: UUID, pedido: str) -> None:
    """Duas pessoas no mesmo pedido: a segunda espera e lê o que a primeira fez."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"atendimento_brinde:{integration_id}:{pedido}"},
    )


async def _sem_o_robo_do_estoque(session: AsyncSession) -> None:
    """Só o automático: o lock que o robô da prioridade de estoque toma na volta dele
    (`prioridade_estoque_sweep`, nos minutos ímpares: GET e PUT do pedido inteiro em Em
    aberto, logo que o pedido entra — a mesma hora do brinde). Com ele rodando, um PUT
    apagaria o do outro: recusa (`robo_ocupado`) e a rodada seguinte tenta. Enquanto esta
    transação segura o lock, o robô não começa uma volta (ele usa `pg_try_`, como o
    "Incluir" de Pedidos em `pedido_alteracoes._segurar`). Solta no commit.
    """
    pegou = await session.scalar(
        text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
        {"ns": SYNC_NAMESPACE, "key": _CHAVE_ROBO_PRIORIDADE},
    )
    if not pegou:
        raise BrindeRecusado("robo_ocupado")


async def _gravar(
    session: AsyncSession,
    linha: AtendimentoBrinde | None,
    *,
    integration_id: UUID,
    pedido: str,
    estado: str,
    tipo: str | None,
    sku: str | None = None,
    bling_id: int | None = None,
    por: UUID | None = None,
    erro: str | None = None,
) -> AtendimentoBrinde:
    if linha is None:
        linha = AtendimentoBrinde(integration_id=integration_id, pedido=pedido, estado=estado)
        session.add(linha)
    linha.estado = estado
    linha.tipo = tipo or linha.tipo
    linha.sku = sku or linha.sku
    linha.bling_id = bling_id or linha.bling_id
    linha.por = por or linha.por
    linha.em = _agora()
    linha.erro = erro
    await session.flush()
    return linha


async def _nota(
    session: AsyncSession,
    integration_id: UUID,
    pedido: str,
    conversa_id: UUID | None,
    texto: str,
    user_id: UUID | None,
) -> None:
    """Uma nota interna na conversa, quando houver, sem nunca derrubar quem chamou."""
    from app.services.atendimento import painel

    try:
        async with session.begin_nested():
            conversa = await _conversa(session, integration_id, pedido, conversa_id)
            if conversa is not None:
                await painel.criar_nota(session, conversa, texto, user_id=user_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_brinde_nota_falhou", pedido=pedido, err=type(e).__name__)


def _saida(
    linha: AtendimentoBrinde | None,
    *,
    ok: bool,
    mensagem: str,
    numero: str | None = None,
    ja_estava: bool = False,
) -> dict[str, Any]:
    return {
        "ok": ok,
        "estado": linha.estado if linha is not None else None,
        "sku": linha.sku if linha is not None else None,
        "numero_bling": numero,
        "mensagem": mensagem,
        "ja_estava": ja_estava,
    }


def _com_o_retrato(
    saida: dict[str, Any], antes: Mapping[str, Any], user: User | None
) -> dict[str, Any]:
    """A saída do `incerto` do automático leva o retrato de antes do PUT (ver `adicionar`)."""
    if user is None:
        saida["antes"] = retrato_dos_valores(antes)
    return saida


async def _get(cliente, bling_id: int) -> dict[str, Any]:
    try:
        order = await cliente.get_order(int(bling_id))
    except Exception as e:  # noqa: BLE001 — 429/timeout/5xx: não sei
        raise BrindeRecusado("bling_indisponivel") from e
    return order if isinstance(order, dict) else {}


def _conferir_vivo(order: Mapping[str, Any]) -> None:
    """Situação 6, sem NF e sem rastreio: o que o GET ao vivo diz."""
    if _troca._id_situacao(order) != SITUACAO_EM_ABERTO:
        raise BrindeRecusado("situacao_mudou")
    if _troca._nf_no_bling(order):
        raise BrindeRecusado("nf_emitida")
    if _troca._rastreio_no_bling(order):
        raise BrindeRecusado("rastreio")


async def _escolher_produto(
    cliente, tipo: str, lote: str | None, sku_pedido: str | None
) -> tuple[str, dict[str, Any]]:
    """O primeiro candidato ativo com saldo ao vivo >= 1. Sem nenhum, recusa."""
    candidatos = [sku_pedido.strip().lower()] if sku_pedido else skus_candidatos(tipo, lote)
    cache: dict = {}
    for sku in candidatos:
        try:
            produto = await _produto_exato(cliente, cache, sku)
        except _ConsultaFalhouError as e:
            raise BrindeRecusado("bling_indisponivel") from e
        saldo = _saldo(produto)
        if produto is not None and saldo is not None and saldo >= 1:
            return sku, produto
    raise BrindeRecusado("sem_saldo")


async def _aprovar_na_margem(
    session: AsyncSession, e: _Espelho, user: User | None, sku: str
) -> None:
    """O pino `Aprovado` SÓ na linha do brinde: sem ele o robô reprovaria por ela.

    As outras linhas ficam como estão: o celular segue sendo julgado (05/11/2026). A
    linha de R$ 0,01 sem pino voltaria a contar no BOOL_OR do robô, também no pedido
    que já estava aprovado (daí o `aprovado_por` de quem aprovou). No automático não há
    pessoa: o pino fica sem autor (como o `Aprovado` do próprio robô da Margem) e a trilha
    diz a origem (`ORIGEM_MARGEM`, `mudado_por` vazio = o sistema). É a decisão do dono
    (o brinde a R$ 0,01), não uma aprovação da margem do pedido.
    """
    uid = _uid(user)
    pino = (e.pino or "").strip()
    await session.execute(
        update(BlingOrder)
        .where(
            BlingOrder.numero == e.numero,
            func.lower(func.btrim(BlingOrder.item_codigo)) == sku.strip().lower(),
            BlingOrder.status.is_(None),
        )
        .values(status=PINO_APROVADO, aprovado_por=e.aprovado_por or uid, verificado=True)
        .execution_options(synchronize_session=False)
    )
    if pino != PINO_APROVADO:
        await record_margem_audit(
            session,
            acao="status",
            pedido_bling=e.numero,
            bling_id=e.bling_id,
            sku=sku,
            valor_antigo=pino or None,
            valor_novo=PINO_APROVADO,
            origem=ORIGEM_MARGEM,
            mudado_por=uid,
        )


async def _registrar_no_pedidos(
    session: AsyncSession,
    e: _Espelho,
    order: Mapping[str, Any],
    *,
    integration_id: UUID,
    pedido: str,
    sku: str,
    user: User | None,
) -> None:
    """A linha "Brinde incluído" nas ALTERAÇÕES do pedido: é ela que põe o brinde na tela
    Pedidos (07/12/2026, o dono: "já altera no pedidos aqui do DaVinci e Bling").

    O resumo de Pedidos desenha a venda lida na conta mais as linhas de `pedido_alteracoes`
    (`produto_incluido` = uma linha no fim, Qtd 1 a 0,01, e o mesmo valor somado aos Produtos
    e ao Desconto): só o espelho não basta. Uma por pedido (`idem_key`): o `_confirmar` roda
    de novo no clique seguinte de um `incerto`. Num SAVEPOINT: se falhar, vai para o log e o
    brinde, o espelho e o estado ficam; o commit é de quem chamou.
    """
    idem = f"atendimento_brinde:{integration_id}:{pedido}"
    alvo = sku.strip().lower()
    try:
        async with session.begin_nested():
            # Já gravada por aqui, ou o mesmo código já incluído por Pedidos (a tela soma o
            # valor de cada linha `produto_incluido` aos Produtos e ao Desconto: duas, soma dois).
            ja = await session.scalar(
                select(PedidoAlteracao.id)
                .where(
                    or_(
                        PedidoAlteracao.idem_key == idem,
                        and_(
                            PedidoAlteracao.numero == str(e.numero),
                            PedidoAlteracao.tipo == TIPO_PRODUTO_INCLUIDO,
                            func.lower(func.btrim(PedidoAlteracao.sku_depois)) == alvo,
                        ),
                    )
                )
                .limit(1)
            )
            if ja is not None:
                return
            item = next(
                (
                    i
                    for i in _troca._itens_vivos(order)
                    if str(i.get("codigo") or "").strip().lower() == alvo
                ),
                {},
            )
            nome = str(item.get("descricao") or "").strip() or None
            produto = item.get("produto") if isinstance(item.get("produto"), Mapping) else {}
            dados: dict[str, Any] = {
                "origem": ORIGEM_NO_PEDIDOS,
                "pedido_da_loja": pedido,
                "automatico": user is None,
                "quantidade": 1,
                "valor": float(BRINDE_VALOR_NF),
                "situacao": _troca._id_situacao(order),
            }
            if produto.get("id"):
                dados["produto_id_depois"] = int(produto["id"])
            session.add(
                PedidoAlteracao(
                    numero=str(e.numero),
                    bling_id=int(e.bling_id) if e.bling_id else None,
                    quando=_agora(),
                    usuario_id=_uid(user),
                    usuario_nome=_nome(user),
                    tipo=TIPO_PRODUTO_INCLUIDO,
                    texto=texto_no_pedidos(nome, sku),
                    sku_depois=sku,
                    nome_depois=nome,
                    dados=dados,
                    idem_key=idem,
                )
            )
            await session.flush()
    except Exception as exc:  # noqa: BLE001 — a tela Pedidos fica sem a linha; o brinde está lá
        logger.warning("atendimento_brinde_pedidos_falhou", pedido=e.numero, err=type(exc).__name__)


async def _confirmar(
    session: AsyncSession,
    cliente,
    order: dict[str, Any],
    *,
    integration_id: UUID,
    pedido: str,
    conversa_id: UUID | None,
    tipo: str,
    sku: str,
    e: _Espelho,
    user: User | None,
    ja_estava: bool,
    antes: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """O brinde ESTÁ no pedido vivo: o espelho (a planilha da NF lê dele), o pino, a linha
    da tela Pedidos e o estado. `user` None = o automático.

    Espelho que falhou = `incerto`, não `adicionado`: a NF seguiria sem a linha do
    brinde. O clique seguinte vê o brinde no GET e refaz só isto, sem PUT. Total ou
    parcelas divergentes também (`antes` = o último GET antes do PUT): o espelho e o
    pino valem (o brinde está lá, e o robô leria a linha), a NF não sai e o aviso fica
    no `erro`, que o painel mostra depois de recarregar. O `compensar_desconto` não foi
    testado no Bling real: esta é a defesa do 1º clique em pedido de cliente.
    """
    linha = await _linha(session, integration_id, pedido)
    uid = _uid(user)
    # Antes do espelho: se ele falhar, o aviso dos valores não se perde (a tentativa
    # seguinte chega aqui sem o `antes` e só conferiria a soma).
    aviso = divergencia_de_valores(order, antes)
    try:
        async with session.begin_nested():
            await bling_orders_svc.upsert_order(session, order, client=cliente)
    except Exception as exc:  # noqa: BLE001
        # Só o tipo: a mensagem do SQLAlchemy traz os parâmetros (dados do comprador).
        logger.warning("atendimento_brinde_espelho_falhou", pedido=e.numero, err=type(exc).__name__)
        erro = aviso or TEXTOS["espelho_atrasado"]
        linha = await _gravar(
            session,
            linha,
            integration_id=integration_id,
            pedido=pedido,
            estado=INCERTO,
            tipo=tipo,
            sku=sku,
            bling_id=e.bling_id,
            por=uid,
            erro=erro,
        )
        await session.commit()
        return _saida(linha, ok=False, mensagem=erro, numero=e.numero)
    await _aprovar_na_margem(session, e, user, sku)
    await _registrar_no_pedidos(
        session, e, order, integration_id=integration_id, pedido=pedido, sku=sku, user=user
    )
    linha = await _gravar(
        session,
        linha,
        integration_id=integration_id,
        pedido=pedido,
        estado=INCERTO if aviso else ADICIONADO,
        tipo=tipo,
        sku=sku,
        bling_id=e.bling_id,
        por=uid,
        erro=aviso,
    )
    if aviso:
        mensagem = f"O brinde {sku} está no pedido {pedido}. {aviso}"
    else:
        await _nota(
            session,
            integration_id,
            pedido,
            conversa_id,
            (
                f"Brinde adicionado ao pedido {pedido}: {sku} (por {_nome(user)})."
                if user is not None
                else f"Brinde adicionado ao pedido {pedido}: {sku} "
                "(automático: o pedido da oferta foi pago)."
            ),
            uid,
        )
        mensagem = (
            f"O brinde {sku} já estava no pedido {pedido}."
            if ja_estava
            else f"Brinde {sku} adicionado ao pedido {pedido}."
        )
    # A resposta sai antes do que vem depois: um rollback lá expiraria a linha.
    saida = _saida(linha, ok=not aviso, mensagem=mensagem, numero=e.numero, ja_estava=ja_estava)
    await session.commit()
    if aviso:
        logger.warning("atendimento_brinde_valores_divergem", pedido=e.numero, sku=sku)
    else:
        logger.info(
            "atendimento_brinde_adicionado",
            pedido=e.numero,
            sku=sku,
            ja_estava=ja_estava,
            automatico=user is None,
        )
    # Depois do commit (falha aqui não desfaz nada): as Observações do painel e o
    # retrato da Margem, com a linha nova e o pino. `forcar` (M-889): relê também o pedido
    # que já tem linha decidida. O pino no retrato só na linha do brinde.
    from app.services.atendimento import painel

    await painel.invalidar_observacoes(e.bling_id)
    await verificar_margem.refresh_silent(session, pedido_bling=e.numero, forcar=True)
    try:
        await session.execute(
            text(
                f"UPDATE {verificar_margem.SNAPSHOT_TABLE} "  # noqa: S608 — constante do módulo
                "SET bling_status_margem = :pino, "
                "    aprovado_por = CAST(:por AS uuid), "
                "    verificado = TRUE "
                "WHERE pedido_bling = :numero "
                "  AND lower(btrim(sku)) = :sku "
                "  AND bling_status_margem IS NULL"
            ),
            {
                "pino": PINO_APROVADO,
                # Sem autor (o automático num pedido sem aprovador) = NULL, nunca o texto "None".
                "por": str(e.aprovado_por or uid) if (e.aprovado_por or uid) else None,
                "numero": e.numero,
                "sku": sku.strip().lower(),
            },
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.warning(
            "atendimento_brinde_snapshot_falhou", pedido=e.numero, err=type(exc).__name__
        )
    return saida


async def _conferir_put(cliente, bling_id: int, tipo: str) -> dict[str, Any] | None:
    """Depois de um PUT sem resposta: o pedido, se algum GET já mostra o brinde."""
    for espera in ESPERAS_CONFERENCIA_S:
        if espera:
            await asyncio.sleep(espera)
        try:
            order = await cliente.get_order(int(bling_id))
        except Exception:  # noqa: BLE001, S112 — tenta o próximo
            continue
        if isinstance(order, dict) and brinde_nos_itens(order, tipo):
            return order
    return None


def _pelo_bling() -> bool:
    """A chave de reserva: True = o PUT no pedido do Bling, como até 10/12/2026."""
    return bool(get_settings().atendimento_brinde_pelo_bling)


async def _ler_estoque() -> saldo_lojas_erp.Leitura:
    """A leitura do Estoque do DaVinci (o ERP), fresca. À parte para os testes."""
    return await saldo_lojas_erp.ler_saldos()


async def _escolher_no_estoque(session: AsyncSession, tipo: str) -> tuple[str, dict[str, Any]]:
    """O brinde pelo NÚMERO (`a019`, `a075`), sem o armazém no código. Sem saldo, recusa.

    Quem diz de onde o brinde sai é a reserva do Estoque: o item sem armazém segue o armazém do
    produto principal do pedido quando o número tem registro com saldo lá e, sem isso, fica no de
    maior Disponível (`erp_local/reserva_pedidos.seguir_principal`, 11/12/2026). Aqui só se
    confere que ALGUM registro ativo do número tem Disponível >= 1 no Estoque do DaVinci (o
    `.us` é capa de iPhone, outro produto: não conta).

    Leitura incompleta do Estoque = `estoque_indisponivel` (passa sozinha). Com o Estoque de
    venda em Desligado o Estoque não manda saldo nenhum: vale o cadastro do DaVinci
    (`products.stock`). Devolve o número e o produto do cadastro (só o nome: o id seria o de um
    armazém, e o armazém não é daqui).
    """
    numero = BRINDE_SKU[tipo]
    cadastro = [
        p
        for p in (
            await session.execute(
                select(Product.sku, Product.name, Product.stock, Product.situacao)
                .where(func.lower(func.btrim(Product.sku)).like(f"{numero}%"))
                # O ativo primeiro, e depois pelo código: o nome sai sempre do mesmo registro.
                .order_by(
                    (func.coalesce(Product.situacao, "A") == "A").desc(),
                    func.lower(func.btrim(Product.sku)),
                )
            )
        ).all()
        if familia_do_sku(p.sku) == tipo
    ]
    leitura = await _ler_estoque()
    if not leitura.completa:
        raise BrindeRecusado("estoque_indisponivel")
    if leitura.codigos:
        tem = any(
            c.ativo and c.disponivel >= 1
            for c in leitura.do_numero(numero)
            if familia_do_sku(c.sku) == tipo
        )
    else:
        tem = any((p.situacao or "A") == "A" and int(p.stock or 0) >= 1 for p in cadastro)
    if not tem:
        raise BrindeRecusado("sem_saldo")
    return numero, {"name": next((p.name for p in cadastro if p.name), None)}


async def _brinde_local(
    session: AsyncSession, bling_id: int, tipo: str
) -> pedido_itens_locais.PedidoItemLocal | None:
    """O brinde que o DaVinci já pôs neste pedido (`pedido_item_local`), se houver."""
    for local in await pedido_itens_locais.do_pedido_por_origem(session, bling_id, ORIGEM_LOCAL):
        if familia_do_sku(local.item_codigo) == tipo:
            return local
    return None


def _com_o_brinde(
    order: Mapping[str, Any], local: pedido_itens_locais.PedidoItemLocal
) -> dict[str, Any]:
    """O pedido lido da conta com o brinde do DaVinci no fim: é o que vai ao espelho. PURA."""
    return pedido_itens_locais.com_os_itens(order, [pedido_itens_locais.como_item(local)])


async def _adicionar_no_davinci(
    session: AsyncSession,
    cliente,
    order: dict[str, Any],
    *,
    antes: Mapping[str, Any] | None,
    contexto: dict[str, Any],
) -> dict[str, Any]:
    """O brinde entra pelo DaVinci: `pedido_item_local` + o espelho. Nada é escrito no Bling.

    `order` é o GET de agora (situação 6, sem NF, sem rastreio, sem o brinde). O que já está em
    `pedido_item_local` (a tentativa em que o espelho falhou, ou o brinde de antes de 11/12, que
    foi escrito com o armazém: `a019.ci`) só refaz o espelho, com o código que está guardado.
    """
    e: _Espelho = contexto["e"]
    tipo: str = contexto["tipo"]
    user: User | None = contexto["user"]
    local = await _brinde_local(session, int(e.bling_id), tipo)
    if local is not None:
        return await _confirmar(
            session,
            cliente,
            _com_o_brinde(order, local),
            sku=local.item_codigo,
            ja_estava=True,
            antes=antes,
            **contexto,
        )
    sku_final, produto = await _escolher_no_estoque(session, tipo)
    local = await pedido_itens_locais.incluir(
        session,
        bling_id=int(e.bling_id),
        numero=e.numero,
        codigo=sku_final,
        descricao=produto.get("name") or ROTULOS.get(tipo) or sku_final,
        valor=BRINDE_VALOR_NF,
        origem=ORIGEM_LOCAL,
        # Sem o id do produto: seria o de um armazém, e o item chega sem armazém como os da loja.
        produto_id=None,
        pino=PINO_APROVADO,
        pino_por=e.aprovado_por or _uid(user),
        por=_uid(user),
    )
    return await _confirmar(
        session,
        cliente,
        _com_o_brinde(order, local),
        sku=sku_final,
        ja_estava=False,
        antes=order,
        **contexto,
    )


async def adicionar(
    session: AsyncSession,
    integration_id: UUID,
    pedido: str,
    user: User | None,
    sku: str | None = None,
    *,
    antes: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """O botão, e o automático (`user=None`, de `brinde_auto`): os mesmos passos e travas.

    `BrindeRecusado` = nada mudou no pedido; `ok=False` = `incerto`. O automático ainda
    segura o lock do robô da prioridade de estoque (`_sem_o_robo_do_estoque`).

    `antes` (só o automático): o `retrato_dos_valores` de antes do PUT de uma tentativa
    que ficou `incerto`. Vale se o brinde JÁ ESTÁ no pedido; a saída do `incerto` do
    automático traz o retrato novo em `antes`.
    """
    pedido = (pedido or "").strip()
    await _lock(session, integration_id, pedido)
    if user is None:
        await _sem_o_robo_do_estoque(session)
    oferta = await _oferta(session, integration_id, pedido)
    if oferta is None:
        raise BrindeRecusado("sem_oferta", status=404)
    linha = await _linha(session, integration_id, pedido)
    if linha is not None and linha.estado == ADICIONADO:
        return _saida(linha, ok=True, mensagem=TEXTOS["ja_adicionado"], ja_estava=True)
    if linha is not None and linha.estado == DISPENSADO:
        raise BrindeRecusado("dispensado")
    e = await _espelho(session, pedido)
    if e is None or e.bling_id is None:
        raise BrindeRecusado("ainda_nao_pago")
    tipo = await _tipo_do_pedido(session, integration_id, pedido, e.itens)
    if tipo is None:
        raise BrindeRecusado("sem_tipo")
    if sku and familia_do_sku(sku) != tipo:
        raise BrindeRecusado("sku_invalido", status=422)
    nf = await _nf_bloqueia(session, e.numero)
    if nf is not None:
        raise BrindeRecusado(nf)
    if (e.pino or "").strip() in PINOS_EM_ANALISE:
        raise BrindeRecusado("margem_em_analise")
    cliente = await _troca._cliente_bling(session)
    if cliente is None:
        raise BrindeRecusado("bling_indisponivel", "Sem integração de Pedidos ativa.")

    contexto = {
        "integration_id": integration_id,
        "pedido": pedido,
        "conversa_id": oferta.conversa_id,
        "tipo": tipo,
        "e": e,
        "user": user,
    }
    # 1º GET: o brinde já está lá (o `incerto` que valeu, ou alguém pôs à mão)?
    order = await _get(cliente, e.bling_id)
    presente = brinde_nos_itens(order, tipo)
    if presente:
        return await _confirmar(
            session, cliente, order, sku=presente, ja_estava=True, antes=antes, **contexto
        )
    _conferir_vivo(order)
    if not _pelo_bling():
        # O `sku` do clique só vale no caminho do Bling: aqui o brinde é sempre o número.
        return await _adicionar_no_davinci(session, cliente, order, antes=antes, contexto=contexto)
    if (
        linha is not None
        and linha.estado == INCERTO
        and linha.em is not None
        and _agora() - linha.em < FOLGA_INCERTO
    ):
        raise BrindeRecusado("espere_incerto")

    vendidos = [str(i.get("codigo") or "") for i in _troca._itens_vivos(order)]
    sku_final, produto = await _escolher_produto(cliente, tipo, lote_do_vendido(vendidos), sku)

    # O ÚLTIMO GET antes do PUT: o corpo sai daqui.
    order = await _get(cliente, e.bling_id)
    presente = brinde_nos_itens(order, tipo)
    if presente:
        return await _confirmar(
            session, cliente, order, sku=presente, ja_estava=True, antes=antes, **contexto
        )
    _conferir_vivo(order)
    body = corpo_do_put(
        order, sku=sku_final, produto=produto, nome=_nome(user) if user is not None else None
    )

    try:
        await cliente.update_order(int(e.bling_id), body)
    except httpx.HTTPStatusError as exc:
        st = exc.response.status_code
        if 400 <= st < 500 and st != 429:
            raise BrindeRecusado(
                "bling_recusou",
                _troca._erro_do_bling(exc)
                .replace("O Bling recusou", "Pedidos recusou")
                .replace("a troca", "o brinde"),
            ) from exc
        return await _put_incerto(session, cliente, linha, sku_final, antes=order, **contexto)
    except Exception:  # noqa: BLE001 — 429/503 (BlingCloudflareError), timeout, rede
        return await _put_incerto(session, cliente, linha, sku_final, antes=order, **contexto)

    # O PUT valeu. O GET de depois traz o pedido como o Bling o guardou.
    try:
        depois = await _get(cliente, e.bling_id)
    except BrindeRecusado:
        depois = {}
    if not brinde_nos_itens(depois, tipo):
        linha = await _gravar(
            session,
            linha,
            integration_id=integration_id,
            pedido=pedido,
            estado=INCERTO,
            tipo=tipo,
            sku=sku_final,
            bling_id=e.bling_id,
            por=_uid(user),
            erro=TEXTOS["espelho_atrasado"],
        )
        await session.commit()
        saida = _saida(linha, ok=False, mensagem=TEXTOS["espelho_atrasado"], numero=e.numero)
        return _com_o_retrato(saida, order, user)
    # Não desfaz (o brinde entrou): `_confirmar` compara os valores e segura a NF.
    return await _confirmar(
        session, cliente, depois, sku=sku_final, ja_estava=False, antes=order, **contexto
    )


async def _put_incerto(
    session: AsyncSession,
    cliente,
    linha: AtendimentoBrinde | None,
    sku: str,
    *,
    antes: Mapping[str, Any],
    integration_id: UUID,
    pedido: str,
    conversa_id: UUID | None,
    tipo: str,
    e: _Espelho,
    user: User | None,
) -> dict[str, Any]:
    """O PUT falhou sem resposta clara: `incerto`, COMMIT e os GETs decidem. Nunca repete."""
    linha = await _gravar(
        session,
        linha,
        integration_id=integration_id,
        pedido=pedido,
        estado=INCERTO,
        tipo=tipo,
        sku=sku,
        bling_id=e.bling_id,
        por=_uid(user),
        erro=TEXTOS["incerto"],
    )
    await session.commit()
    logger.warning("atendimento_brinde_put_incerto", pedido=e.numero, sku=sku)
    visto = await _conferir_put(cliente, int(e.bling_id), tipo)
    if visto is None:
        saida = _saida(linha, ok=False, mensagem=TEXTOS["incerto"], numero=e.numero)
        return _com_o_retrato(saida, antes, user)
    await _lock(session, integration_id, pedido)
    return await _confirmar(
        session,
        cliente,
        visto,
        integration_id=integration_id,
        pedido=pedido,
        conversa_id=conversa_id,
        tipo=tipo,
        sku=brinde_nos_itens(visto, tipo) or sku,
        e=e,
        user=user,
        ja_estava=False,
        antes=antes,
    )


async def dispensar(
    session: AsyncSession, integration_id: UUID, pedido: str, user: User
) -> dict[str, Any]:
    """ "Não adicionar": solta a NF. O `incerto` confere primeiro (o brinde pode estar lá)."""
    pedido = (pedido or "").strip()
    await _lock(session, integration_id, pedido)
    oferta = await _oferta(session, integration_id, pedido)
    if oferta is None:
        raise BrindeRecusado("sem_oferta", status=404)
    linha = await _linha(session, integration_id, pedido)
    if linha is not None and linha.estado == ADICIONADO:
        raise BrindeRecusado("ja_adicionado")
    if linha is not None and linha.estado == INCERTO:
        raise BrindeRecusado("incerto_nao_dispensa")
    if linha is not None and linha.estado == DISPENSADO:
        return _saida(linha, ok=True, mensagem="Brinde já dispensado.", ja_estava=True)
    linha = await _gravar(
        session,
        linha,
        integration_id=integration_id,
        pedido=pedido,
        estado=DISPENSADO,
        tipo=linha.tipo if linha is not None else None,
        por=user.id,
    )
    await _nota(
        session,
        integration_id,
        pedido,
        oferta.conversa_id,
        f"Brinde não adicionado (por {_troca._nome(user)}): a NF segue sem ele.",
        user.id,
    )
    await session.commit()
    return _saida(linha, ok=True, mensagem="Brinde dispensado: a NF segue sem ele.")


async def expirar_vencidos(session: AsyncSession) -> int:
    """Uma vez só, passadas as 12 h: `expirado` + a nota na conversa.

    A trava da NF não depende disto (ela solta pelo relógio): aqui é o registro e
    o alerta. Sem commit: quem chama (`session_scope`) grava.
    """
    r = AtendimentoAutomacaoRegistro
    agora = _agora()
    entrou = func.min(BlingOrder.created_at)
    linhas = (
        await session.execute(
            select(
                r.integration_id,
                r.pedido,
                func.max(cast(r.conversa_id, String)).label("conversa"),
                func.max(BlingOrder.situacao).label("situacao"),
                func.max(BlingOrder.bling_id).label("bling_id"),
            )
            .join(BlingOrder, BlingOrder.numeroloja == r.pedido)
            .outerjoin(
                AtendimentoBrinde,
                and_(
                    AtendimentoBrinde.integration_id == r.integration_id,
                    AtendimentoBrinde.pedido == r.pedido,
                ),
            )
            .where(
                r.automacao.in_(AUTOMACOES_BRINDE),
                r.estado.in_(ESTADOS_OFERTA_BRINDE),
                or_(AtendimentoBrinde.id.is_(None), AtendimentoBrinde.estado == INCERTO),
            )
            .group_by(r.integration_id, r.pedido)
            .having(entrou <= agora - _prazo(), entrou >= agora - JANELA)
            .limit(MAX_EXPIRADOS_POR_PASSADA)
        )
    ).all()
    feitos = 0
    for x in linhas:
        try:
            async with session.begin_nested():
                travou = await session.scalar(
                    text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"),
                    {"k": f"atendimento_brinde:{x.integration_id}:{x.pedido}"},
                )
                if not travou:
                    continue
                linha = await _linha(session, x.integration_id, x.pedido)
                if linha is not None and linha.estado != INCERTO:
                    continue
                era_incerto = linha is not None
                await _gravar(
                    session,
                    linha,
                    integration_id=x.integration_id,
                    pedido=x.pedido,
                    estado=EXPIRADO,
                    tipo=await _tipo_do_pedido(session, x.integration_id, x.pedido, []),
                    bling_id=int(x.bling_id) if x.bling_id else None,
                    erro=linha.erro if linha is not None else None,
                )
                # O pedido morto (cancelado) não tem NF para seguir: só o registro.
                if x.situacao not in _SITUACOES_MORTAS:
                    await _nota(
                        session,
                        x.integration_id,
                        x.pedido,
                        UUID(x.conversa) if x.conversa else None,
                        NOTA_EXPIROU_INCERTO if era_incerto else NOTA_EXPIROU,
                        None,
                    )
                feitos += 1
        except Exception as e:  # noqa: BLE001 — um pedido não derruba os outros
            logger.warning(
                "atendimento_brinde_expirar_falhou", pedido=x.pedido, err=type(e).__name__
            )
    if feitos:
        logger.info("atendimento_brinde_expirados", n=feitos)
    return feitos


# ── A tela ────────────────────────────────────────────────────────────────


def _sugestao(tipo: str | None, itens: list[dict[str, Any]]) -> str | None:
    """O código que o painel mostra antes do clique: pelo DaVinci, o número (o armazém é da
    reserva do Estoque); no caminho do Bling (a chave de reserva), o lote do item vendido."""
    if tipo is None:
        return None
    if not _pelo_bling():
        return BRINDE_SKU[tipo]
    return skus_candidatos(tipo, lote_do_vendido(i.get("sku") for i in itens))[0]


def _horas(desde: datetime | None, agora: datetime) -> float | None:
    if desde is None:
        return None
    if desde.tzinfo is None:
        desde = desde.replace(tzinfo=UTC)
    return round((agora - desde).total_seconds() / 3600, 1)


async def bloco_do_painel(
    session: AsyncSession,
    *,
    integration_id: UUID | None,
    pedido: str | None,
    user: User | None,
) -> dict[str, Any] | None:
    """O bloco `brinde` do painel da conversa. Sem GET ao Bling (o clique confere).

    None = o pedido não tem oferta enviada, ou ainda não foi pago: nada aparece.
    """
    pedido = (pedido or "").strip()
    if integration_id is None or not pedido:
        return None
    if await _oferta(session, integration_id, pedido) is None:
        return None
    try:
        e = await _espelho(session, pedido)
    except BrindeRecusado as recusa:
        return {
            "integration_id": str(integration_id),
            "pedido": pedido,
            "tipo": None,
            "rotulo": None,
            "sku_sugerido": None,
            "estado": None,
            "pode_adicionar": False,
            "motivo": recusa.detail,
            "erro": None,
        }
    if e is None:
        return None
    linha = await _linha(session, integration_id, pedido)
    tipo = await _tipo_do_pedido(session, integration_id, pedido, e.itens)
    if linha is not None and linha.tipo:
        tipo = linha.tipo
    motivo: str | None = None
    if linha is not None and linha.estado == ADICIONADO:
        motivo = TEXTOS["ja_adicionado"]
    elif linha is not None and linha.estado == DISPENSADO:
        motivo = TEXTOS["dispensado"]
    elif tipo is None:
        motivo = TEXTOS["sem_tipo"]
    elif not _troca.pode_escrever(user):
        motivo = TEXTOS["sem_permissao"]
    elif (e.situacao or "").strip() != SITUACAO_EM_ABERTO:
        motivo = TEXTOS["situacao_mudou"]
    elif (e.pino or "").strip() in PINOS_EM_ANALISE:
        motivo = TEXTOS["margem_em_analise"]
    else:
        nf = await _nf_bloqueia(session, e.numero)
        if nf is not None:
            motivo = TEXTOS[nf]
    return {
        "integration_id": str(integration_id),
        "pedido": pedido,
        "numero_bling": e.numero,
        "tipo": tipo,
        "rotulo": ROTULOS.get(tipo or ""),
        "sku_sugerido": linha.sku if linha is not None and linha.sku else _sugestao(tipo, e.itens),
        "estado": linha.estado if linha is not None else None,
        "pode_adicionar": motivo is None,
        "motivo": motivo,
        "erro": linha.erro if linha is not None else None,
    }


async def pendentes(session: AsyncSession, scope: Any, user: User) -> dict[str, Any]:
    """A lista "Brindes a adicionar": os pagos em Em aberto sem decisão, e os alertas."""
    r = AtendimentoAutomacaoRegistro
    agora = _agora()
    q = (
        select(
            r.integration_id,
            r.pedido,
            r.plataforma,
            r.conversa_id,
            BlingOrder.numero,
            BlingOrder.loja,
            BlingOrder.created_at,
            AtendimentoBrinde.estado,
            AtendimentoBrinde.erro,
        )
        .join(BlingOrder, and_(BlingOrder.numeroloja == r.pedido, BlingOrder.item_index == 0))
        .outerjoin(
            AtendimentoBrinde,
            and_(
                AtendimentoBrinde.integration_id == r.integration_id,
                AtendimentoBrinde.pedido == r.pedido,
            ),
        )
        .where(
            r.automacao.in_(AUTOMACOES_BRINDE),
            r.estado.in_(ESTADOS_OFERTA_BRINDE),
            BlingOrder.situacao == SITUACAO_EM_ABERTO,
            BlingOrder.created_at >= agora - JANELA,
            or_(AtendimentoBrinde.id.is_(None), AtendimentoBrinde.estado == INCERTO),
        )
        .order_by(BlingOrder.created_at)
    )
    alertas_q = (
        select(AtendimentoBrinde, r.plataforma, r.conversa_id)
        .join(
            r,
            and_(
                r.integration_id == AtendimentoBrinde.integration_id,
                r.pedido == AtendimentoBrinde.pedido,
                r.automacao.in_(AUTOMACOES_BRINDE),
            ),
        )
        .where(
            AtendimentoBrinde.estado == EXPIRADO,
            AtendimentoBrinde.em >= agora - timedelta(hours=ALERTA_H),
        )
        .order_by(AtendimentoBrinde.em.desc())
    )
    if not scope.unrestricted:
        ids = scope.integration_ids or set()
        q = q.where(r.integration_id.in_(ids))
        alertas_q = alertas_q.where(AtendimentoBrinde.integration_id.in_(ids))
    linhas = (await session.execute(q)).all()
    alertas_linhas = (await session.execute(alertas_q)).all()

    numeros = [x.numero for x in linhas]
    pedidos_alerta = [a.pedido for a, *_ in alertas_linhas]
    itens: dict[str, list[dict[str, Any]]] = {}
    if numeros:
        for numero, sku, descricao, qtd in (
            await session.execute(
                select(
                    BlingOrder.numero,
                    BlingOrder.item_codigo,
                    BlingOrder.item_descricao,
                    BlingOrder.item_quantidade,
                )
                .where(BlingOrder.numero.in_(numeros))
                .order_by(BlingOrder.numero, BlingOrder.item_index)
            )
        ).all():
            if sku:
                itens.setdefault(numero, []).append(
                    {"sku": sku, "descricao": descricao, "quantidade": qtd}
                )
    nf_ocupada: set[str] = set()
    if numeros:
        nf_ocupada = {
            n
            for n, st in (
                await session.execute(
                    select(NfFaturamento.pedido_bling, NfFaturamento.status_faturamento).where(
                        NfFaturamento.pedido_bling.in_(numeros)
                    )
                )
            ).all()
            if (st or "").strip().lower() in ("ok", "processando")
        }
    lojas_alerta = (
        dict(
            (
                await session.execute(
                    select(BlingOrder.numeroloja, BlingOrder.loja).where(
                        BlingOrder.numeroloja.in_(pedidos_alerta)
                    )
                )
            ).all()
        )
        if pedidos_alerta
        else {}
    )
    ids_loja = {str(x.loja) for x in linhas if x.loja} | {
        str(v) for v in lojas_alerta.values() if v
    }
    nomes: dict[str, str | None] = {}
    if ids_loja:
        nomes = {
            str(b): nome
            for b, nome in (
                await session.execute(
                    select(StoreInfo.bling_store_id, StoreInfo.account_name).where(
                        StoreInfo.bling_store_id.in_(ids_loja)
                    )
                )
            ).all()
        }
    # A conversa do link: a da oferta, senão a do pedido na loja.
    sem_conversa = [x.pedido for x in linhas if x.conversa_id is None] + [
        a.pedido for a, _p, c in alertas_linhas if c is None
    ]
    conversas: dict[tuple[UUID, str], UUID] = {}
    if sem_conversa:
        for cid, iid, ped in (
            await session.execute(
                select(
                    AtendimentoConversa.id,
                    AtendimentoConversa.integration_id,
                    AtendimentoConversa.pedido_marketplace,
                ).where(AtendimentoConversa.pedido_marketplace.in_(sem_conversa))
            )
        ).all():
            if iid is not None:
                conversas.setdefault((iid, ped), cid)

    pode = _troca.pode_escrever(user)
    saida = []
    for x in linhas:
        tipo = await _tipo_do_pedido(session, x.integration_id, x.pedido, itens.get(x.numero, []))
        conversa = x.conversa_id or conversas.get((x.integration_id, x.pedido))
        motivo = None
        if tipo is None:
            motivo = TEXTOS["sem_tipo"]
        elif x.numero in nf_ocupada:
            motivo = TEXTOS["nf_emitida"]
        elif not pode:
            motivo = TEXTOS["sem_permissao"]
        saida.append(
            {
                "integration_id": str(x.integration_id),
                "pedido": x.pedido,
                "numero_bling": x.numero,
                "plataforma": x.plataforma,
                "loja": nomes.get(str(x.loja)) if x.loja else None,
                "tipo": tipo,
                "rotulo": ROTULOS.get(tipo or ""),
                "sku_sugerido": _sugestao(tipo, itens.get(x.numero, [])),
                "horas": _horas(x.created_at, agora),
                "horas_restantes": max(
                    0.0, round(BRINDE_SEGURA_NF_H - (_horas(x.created_at, agora) or 0.0), 1)
                ),
                "conversa_id": str(conversa) if conversa else None,
                "estado": x.estado,
                "erro": x.erro,
                "pode_adicionar": motivo is None,
                "motivo": motivo,
            }
        )
    alertas = []
    for a, plataforma, conversa_id in alertas_linhas:
        conversa = conversa_id or conversas.get((a.integration_id, a.pedido))
        loja = lojas_alerta.get(a.pedido)
        alertas.append(
            {
                "integration_id": str(a.integration_id),
                "pedido": a.pedido,
                "plataforma": plataforma,
                "loja": nomes.get(str(loja)) if loja else None,
                "rotulo": ROTULOS.get(a.tipo or ""),
                "horas": _horas(a.em, agora),
                "conversa_id": str(conversa) if conversa else None,
                "mensagem": NOTA_EXPIROU,
            }
        )
    return {"total": len(saida), "pendentes": saida, "alertas": alertas}
