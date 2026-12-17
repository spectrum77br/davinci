"""Devolução por peça no DaVinci (M-834, parte B de 8 da "Devolução vai para Pedidos", prévia
aprovada pelo dono em 13/12/2026). Só servidor; a janela é a parte D (M-836) e o painel a E (M-837).

Cada PEÇA do pedido (kit aberto, uma por unidade, como a busca da Devolução já expande:
routers/devolutions.pecas_do_pedido) vira uma linha de `devolutions` com a situação dela
(`peca_situacao_id`) e o resto da peça (migration 0635). `peca_situacao_id` NULL = linha antiga:
segue pela condição e pelo robô antigo, como hoje, até a parte H. Nas linhas daqui a
`condicao_produto` e o `motivo_devolucao` ficam NULL, e o robô antigo pula o pedido (sem Bling).

NADA VAI AO BLING. O que muda no estoque muda no Estoque do DaVinci (o ERP):
  * Resolvido: Entrada de 1 no MESMO código, sem tag, no armazém escolhido (o ERP abre o armazém
    na Entrada). Celular nunca .cd/.dv; mala e eletro ficam no .cd (o saldo deles mora no próprio
    código). Código sem tag inativo ou excluído: volta ativo (reabilitar_no_erp) e Vendas = Sim.
    REGRA SEM TAG: só o código sem tag é reabilitado; registro com tag é recusado com aviso.
    Quem confere é o registro que RECEBE a Entrada (destino_da_entrada; 17/12/2026, o a003 que só
    mora nos registros com tag, a003.pi…, era recusado como "sem cadastro").
  * Perdimento com o produto que veio no lugar: nasce pelo Novo produto (Ativo, Vendas = Sim), com
    o código seguinte da série, sem tag; Entrada de 1 como no Resolvido.
  * Manutenção, Entregue, Problemas, Perdimento sem produto: nada no estoque.
Estoque fora (503) ou recusa (409): nada é gravado no DaVinci.

A situação do pedido é a PIOR das peças: Problemas › Perdimento › Manutenção › Aguardando ›
Resolvido (Entregue só quando todas são Entregue, o "não chegou"). Vai ao espelho
(espelho_situacao.adiantar_situacao) e ao histórico de situação (origem DaVinci), com a Observação
"Devolução: dg060 Manutenção · a003 Resolvido · a004 Perdimento". O sync não troca essa situação
(services/bling_orders: pedido com peça daqui).

O contrato com as partes C, D, E e F: side-session-notes/…/contrato_devolucao_1412.md.
"""

from __future__ import annotations

import asyncio
import functools
import re
from collections.abc import Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import httpx
import structlog
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models import BlingOrder, Devolution, User
from app.models.enums import UserStatus
from app.models.pedido_situacao import ORIGEM_DAVINCI, PedidoSituacaoHistorico
from app.models.produto_regras import ProdutoRegra
from app.services import devolucao_erp, espelho_situacao
from app.services import pedido_manutencao as pm
from app.services.importacao_estoque import codigo_sem_tag
from app.services.quem_fez import nome_do_usuario

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

# ------------------------------------------------------------------ as situações

ENTREGUE = 83953
MANUTENCAO = 84677
PERDIMENTO = 83956
PROBLEMAS = 83960
RESOLVIDO = 545902
AGUARDANDO = 83957

NOMES: dict[int, str] = {
    ENTREGUE: "Entregue",
    MANUTENCAO: "Manutenção",
    PERDIMENTO: "Perdimento",
    PROBLEMAS: "Problemas",
    RESOLVIDO: "Resolvido",
    AGUARDANDO: "Aguardando Devolução",
}
# A pior primeiro. Entregue fica de fora: só vale quando todas as peças são Entregue.
ORDEM_PIOR: tuple[int, ...] = (PROBLEMAS, PERDIMENTO, MANUTENCAO, AGUARDANDO, RESOLVIDO)
DA_PECA = frozenset({ENTREGUE, MANUTENCAO, PERDIMENTO, PROBLEMAS, RESOLVIDO})
# O que cada resposta de "O pacote chegou?" deixa escolher.
COM_CHEGOU = frozenset({MANUTENCAO, PERDIMENTO, RESOLVIDO})
SEM_CHEGOU = frozenset({ENTREGUE, PERDIMENTO, PROBLEMAS})
PEDEM_FABRICA = frozenset({MANUTENCAO, PERDIMENTO})

CENTAVO = Decimal("0.01")
VIDEO_MAX = 2000
OBS_MAX = 500
# Armazéns que o celular nunca recebe; o de mala e eletro (o saldo mora no próprio código).
SO_MALA_ELETRO = frozenset({".cd", ".dv"})
ARMAZEM_MALA = ".cd"
GERAL = "geral"
TIMEOUT_DISPONIVEL = 8.0

MSG = {
    "pedido_nao_encontrado": "Pedido não encontrado.",
    "nao_aguardando": "O pedido não está mais em Aguardando Devolução. Abra o pedido de novo.",
    "ja_salva": (
        "A devolução deste pedido já foi salva. Para mudar uma peça, use Situações do pedido."
    ),
    "lancada_na_tela_antiga": (
        "Este pedido já tem peça lançada na tela Devolução: termine por lá."
    ),
    "pecas_mudaram": "As peças do pedido mudaram. Abra a janela de novo.",
    "sem_pecas": "Este pedido não tem peças para devolver.",
    "estoque_fora": "Não foi possível falar com o Estoque agora: tente de novo em instantes.",
    "sem_permissao": "Você não pode mudar a situação deste pedido.",
    "sem_chave": "Falta a chave do envio (Idempotency-Key). Abra a janela de novo.",
    "em_manutencao": "Finalize esta peça em Pedidos › Manutenção.",
    "peca_nao_encontrada": "Peça não encontrada: abra o pedido de novo.",
    "situacao_falhou": "Não deu para mudar a situação do pedido agora: tente de novo.",
    "erro_ao_gravar": "Não deu para gravar agora (erro no sistema): tente de novo.",
}


# Valor de serviço/custo acima disto é erro de digitação (e não cabe na coluna numeric(14,2)).
LIMITE_VALOR = Decimal("100000000")


class PecaRecusada(Exception):  # noqa: N818 — nome do domínio
    """Recusa da gravação: nada foi gravado. `status` 404/409/422/503."""

    def __init__(self, status: int, code: str, message: str | None = None) -> None:
        self.status = status
        self.code = code
        self.duvida: str | None = None
        self.duvida_chave: str | None = None
        self.message = message or MSG.get(code, code)
        super().__init__(code)


def _falta(texto: str) -> PecaRecusada:
    return PecaRecusada(422, "falta", f"Falta: {texto}")


# ------------------------------------------------------------------ contas PURAS


def dinheiro(v: Any) -> Decimal | None:
    """Valor em centavos (aceita "40,00"); None = vazio. Recusa (ValueError) o que não é número."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise ValueError("valor")
    bruto = str(v).strip().replace("R$", "").strip()
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        d = Decimal(bruto)
    except InvalidOperation as e:
        raise ValueError("valor") from e
    if not d.is_finite() or abs(d) >= LIMITE_VALOR:
        raise ValueError("valor")
    return d.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def brl(v: Decimal | float | None) -> str:
    return pm.brl(Decimal(str(v or 0)))


def pior_situacao(ids: Iterable[int | None]) -> int | None:
    """PURA. A situação do pedido pela pior peça: Problemas › Perdimento › Manutenção › Aguardando
    › Resolvido. Entregue só quando TODAS são Entregue (o "não chegou"); misturada, não conta.
    Nenhuma peça: None."""
    lista = [int(i) for i in ids if i is not None]
    if not lista:
        return None
    if all(i == ENTREGUE for i in lista):
        return ENTREGUE
    return next((s for s in ORDEM_PIOR if s in lista), None)


def soma_servicos(servicos: Sequence[Mapping[str, Any]] | None) -> Decimal:
    total = Decimal("0.00")
    for s in servicos or []:
        total += dinheiro(s.get("valor")) or Decimal("0.00")
    return total.quantize(CENTAVO)


def valor_a_cobrar(
    situacao_id: int | None,
    chegou: bool | None,
    fabrica: bool | None,
    custo: Decimal | float | None,
    servicos: Sequence[Mapping[str, Any]] | None,
) -> Decimal:
    """PURA. O que o chamado (parte C) cobra desta peça. Chegou: Manutenção não de fábrica = a soma
    dos serviços; Perdimento não de fábrica = o custo. Não chegou: Perdimento e Problemas = o
    custo. De fábrica, Resolvido e Entregue: 0."""
    zero = Decimal("0.00")
    custo_d = dinheiro(custo) or zero
    if chegou is False:
        return custo_d if situacao_id in (PERDIMENTO, PROBLEMAS) else zero
    if fabrica is not False:
        return zero
    if situacao_id == MANUTENCAO:
        return soma_servicos(servicos)
    if situacao_id == PERDIMENTO:
        return custo_d
    return zero


def codigo_da_linha(row: Any, tags: Sequence[str]) -> str:
    return codigo_sem_tag((getattr(row, "sku", None) or "").strip(), tags) or "—"


def observacao_do_pedido(pecas: Sequence[tuple[str, int | None]]) -> str:
    """PURA. "Devolução: dg060 Manutenção · a003 Resolvido · a004 Perdimento" (código sem tag e a
    situação de cada peça, na ordem das peças)."""
    partes = [f"{c} {NOMES.get(int(s), str(s))}" for c, s in pecas if s is not None]
    return "Devolução: " + " · ".join(partes)


def detalhe_da_peca(row: Any) -> str:
    """PURA. O Detalhe da peça (janela D e painel E): o que foi gravado nela."""
    sit = getattr(row, "peca_situacao_id", None)
    fabrica = getattr(row, "peca_fabrica", None)
    valor = dinheiro(getattr(row, "peca_valor_cobrar", None)) or Decimal("0.00")
    partes: list[str] = []
    if sit == MANUTENCAO or (sit == RESOLVIDO and getattr(row, "peca_servicos", None)):
        servs = getattr(row, "peca_servicos", None) or []
        if servs:
            partes.append(
                " + ".join(f"{s.get('nome')} R$ {brl(dinheiro(s.get('valor')))}" for s in servs)
            )
    if sit == RESOLVIDO and getattr(row, "peca_entrada_sku", None):
        arm = getattr(row, "peca_armazem", None)
        partes.append(f"+1 no {arm}" if arm and arm != GERAL else "+1 no estoque")
    if sit == PERDIMENTO and getattr(row, "peca_produto_veio", None):
        arm = getattr(row, "peca_armazem", None)
        onde = f" no {arm}" if arm and arm != GERAL else ""
        partes.append(f"veio {row.peca_produto_veio}: +1{onde}")
    if fabrica is True:
        partes.append("defeito de fábrica")
    if valor > 0:
        origem = "serviços" if getattr(row, "peca_servicos", None) else "custo"
        partes.append(f"cobrado R$ {brl(valor)} ({origem})")
    return " · ".join(partes)


def gravar_servicos(row: Devolution, servicos: Sequence[Mapping[str, Any]] | None) -> None:
    """PURA sobre a linha (parte F usa): a lista [{nome, valor}] vai para a peça, a soma para o
    `custo_manutencao` (o Valor da Manutenção), os nomes para o `servico` e o valor a cobrar é
    refeito. Quem chama confere o máximo de cada serviço e chama o gancho depois."""
    lista = [
        {"nome": str(s.get("nome") or "").strip(), "valor": float(dinheiro(s.get("valor")) or 0)}
        for s in servicos or []
        if str(s.get("nome") or "").strip()
    ]
    row.peca_servicos = lista or None
    soma = soma_servicos(lista)
    row.custo_manutencao = float(soma) if lista else None
    row.servico = ", ".join(s["nome"] for s in lista)[: pm.NOME_MAX * 4] or None
    row.peca_valor_cobrar = valor_a_cobrar(
        row.peca_situacao_id, row.peca_chegou, row.peca_fabrica, row.peca_custo, lista
    )


# ------------------------------------------------------------------ o gancho da parte C


async def depois_de_gravar(
    session: AsyncSession, numero: str, *, pecas: Sequence[Devolution], motivo: str
) -> Any:
    """GANCHO da parte C (M-835): abrir, refazer ou encerrar o chamado do pedido pelo
    `peca_valor_cobrar` das peças. Chamado DEPOIS de gravar as peças e a situação, na MESMA
    transação, antes do commit. Exceção aqui = rollback (nada gravado). M-835: a C
    (chamados_cobranca) não deixa escapar exceção dela (SAVEPOINT; a resposta avisa)."""
    from app.services import chamados_cobranca

    return await chamados_cobranca.depois_de_gravar(
        session, numero, pecas=list(pecas), motivo=motivo
    )


# ------------------------------------------------------------------ o pedido e as peças


@dataclass
class Pedido:
    numero: str
    bling_id: int | None
    situacao: int | None
    pedido_marketplace: str | None = None
    conta: str | None = None
    data: datetime | None = None
    total: Decimal | None = None


def _int(v: Any) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


async def _lock(session: AsyncSession, numero: str) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"devolucao_pecas:{numero}"}
    )


async def _pedido(session: AsyncSession, numero: str, bling_id: Any = None) -> Pedido | None:
    """O pedido no espelho: o `bling_id` das peças quando há; senão o mais novo com o número (o
    número se repete entre anos)."""
    filtro = [BlingOrder.numero == numero, BlingOrder.bling_id.is_not(None)]
    if bling_id is not None:
        filtro.append(BlingOrder.bling_id == int(bling_id))
    linha = (
        await session.execute(
            select(
                BlingOrder.bling_id,
                BlingOrder.situacao,
                BlingOrder.numeroloja,
                BlingOrder.data,
                BlingOrder.total,
            )
            .where(*filtro)
            .order_by(BlingOrder.data.desc().nullslast())
            .limit(1)
        )
    ).first()
    if linha is None:
        return None
    return Pedido(
        numero=numero,
        bling_id=int(linha.bling_id),
        situacao=_int(linha.situacao),
        pedido_marketplace=linha.numeroloja,
        data=linha.data,
        total=Decimal(str(linha.total)) if linha.total is not None else None,
    )


async def linhas_do_pedido(session: AsyncSession, numero: str) -> list[Devolution]:
    return list(
        (
            await session.execute(
                select(Devolution)
                .where(func.btrim(Devolution.pedido_bling) == numero)
                .order_by(Devolution.created_at, Devolution.id)
            )
        )
        .scalars()
        .all()
    )


async def tem_pecas(session: AsyncSession, numero: str | None) -> bool:
    """O pedido tem peça gravada por aqui? (o robô antigo e o sync pulam esse pedido). O Bling
    manda o número como inteiro: aceita os dois."""
    n = str(numero if numero is not None else "").strip()
    if not n:
        return False
    achou = await session.scalar(
        select(Devolution.id)
        .where(func.btrim(Devolution.pedido_bling) == n, Devolution.peca_situacao_id.is_not(None))
        .limit(1)
    )
    return achou is not None


async def situacao_pelas_pecas(
    session: AsyncSession, numero: Any, bling_id: Any = None
) -> int | None:
    """A situação que o pedido tem pelas peças gravadas por aqui (a pior); None = pedido sem peça
    (segue o Bling). O sync usa: o pedido com peça fica com a situação do DaVinci, e uma releitura
    que leu o espelho antes do Salvar não deixa o pedido voltar para Aguardando."""
    n = str(numero if numero is not None else "").strip()
    if not n:
        return None
    filtro = [func.btrim(Devolution.pedido_bling) == n, Devolution.peca_situacao_id.is_not(None)]
    if bling_id is not None:
        # O número se repete entre anos: só as peças DESTE pedido (a linha antiga adotada pela F
        # sem o pedido gravado vale pelo número).
        filtro.append(
            or_(Devolution.peca_bling_id.is_(None), Devolution.peca_bling_id == int(bling_id))
        )
    ids = (await session.scalars(select(Devolution.peca_situacao_id).where(*filtro))).all()
    return pior_situacao(ids) if ids else None


async def numeros_com_pecas(session: AsyncSession, numeros: Iterable[str]) -> set[str]:
    alvo = sorted({(n or "").strip() for n in numeros if (n or "").strip()})
    if not alvo:
        return set()
    rows = await session.execute(
        select(func.btrim(Devolution.pedido_bling))
        .where(
            func.btrim(Devolution.pedido_bling).in_(alvo), Devolution.peca_situacao_id.is_not(None)
        )
        .distinct()
    )
    return {r[0] for r in rows}


def _bling_id_das(linhas: Iterable[Devolution]) -> int | None:
    """O pedido do Bling das peças (gravado no Salvar); None = peça sem ele (linha antiga)."""
    return next((int(r.peca_bling_id) for r in linhas if r.peca_bling_id is not None), None)


def _devolucao_em(salvas: Iterable[Devolution]) -> str | None:
    """Quando a devolução foi salva por aqui (a 1ª peça gravada), em ISO; None = não salva."""
    datas = [r.created_at for r in salvas if r.created_at is not None]
    return min(datas).isoformat() if datas else None


async def devolucao_em_dos_pedidos(
    session: AsyncSession, numeros: Iterable[str] | None
) -> dict[str, str]:
    """Para a coluna da Pedidos (D): {numero: quando a devolução foi salva por aqui (ISO)}.
    Pedido sem peça gravada não aparece. Usa o índice parcial ix_devolutions_peca_pedido.
    `numeros` None = todos os pedidos (o Filtrar da coluna vale na lista inteira, M-910)."""
    consulta = select(func.btrim(Devolution.pedido_bling), func.min(Devolution.created_at)).where(
        Devolution.peca_situacao_id.is_not(None)
    )
    if numeros is not None:
        alvo = sorted({(n or "").strip() for n in numeros if (n or "").strip()})
        if not alvo:
            return {}
        consulta = consulta.where(func.btrim(Devolution.pedido_bling).in_(alvo))
    rows = await session.execute(consulta.group_by(func.btrim(Devolution.pedido_bling)))
    return {n: quando.isoformat() for n, quando in rows if n and quando is not None}


async def _pecas_vendidas(session: AsyncSession, numero: str) -> list[dict[str, Any]]:
    """As peças do pedido (unidades, kit aberto), como a busca da Devolução as expande, cada uma
    com a `chave` "<código vendido>#<n>" (n = a unidade daquele código, na ordem)."""
    from app.routers.devolutions import pecas_do_pedido  # tardio: roteador pesado

    pecas = [
        p
        for p in await pecas_do_pedido(session, numero, exato=True)
        if (p.get("pedido_bling") or "").strip() == numero
    ]
    vistos: dict[str, int] = {}
    for p in pecas:
        sku = (p.get("sku") or "").strip()
        vistos[sku.lower()] = vistos.get(sku.lower(), 0) + 1
        p["chave"] = f"{sku}#{vistos[sku.lower()]}"
    return pecas


async def _tags(session: AsyncSession) -> list[str]:
    from app.services.sku_tag_envio import tags_de_envio

    return await tags_de_envio(session)


def armazens_da_lista(tags: Sequence[str]) -> list[str]:
    """Os armazéns: as tags da lista Tag de envio que começam com ponto, A–Z."""
    return sorted({t for t in tags if t.startswith(".")})


def _fica_no_geral(codigo: str, centro: str | None) -> bool:
    return (centro or "") in ("Mala", "Eletro") or bool(re.fullmatch(r"z\d{4,}", codigo or ""))


def armazens_da_peca(codigo: str, centro: str | None, tags: Sequence[str]) -> list[str]:
    """PURA. Para onde o Resolvido pode entrar: mala e eletro só .cd (o saldo mora no próprio
    código); o z da Devolução, no próprio código ("geral"); o resto (celular, acessório) em todo
    armazém menos .cd e .dv."""
    if (centro or "") in ("Mala", "Eletro"):
        return [ARMAZEM_MALA]
    if re.fullmatch(r"z\d{4,}", codigo or ""):
        return [GERAL]
    return [a for a in armazens_da_lista(tags) if a not in SO_MALA_ELETRO]


def codigo_da_entrada(codigo: str, armazem: str, centro: str | None) -> str:
    """PURA. O código que a Entrada manda ao Estoque: o número sem tag + o armazém (o ERP põe a
    unidade no armazém do mesmo produto e o abre se preciso; pedido_manutencao.registro_do_armazem
    é a tradução); mala, eletro e z, o próprio código."""
    if _fica_no_geral(codigo, centro) or armazem == GERAL:
        return codigo
    return pm.registro_do_armazem(codigo, armazem)


def estado_no_estoque(codigo: str, estoque: Mapping[str, pm.NoEstoque] | None) -> str | None:
    """ativo | inativo | excluido | sem_cadastro (None sem a leitura)."""
    if estoque is None:
        return None
    p = estoque.get(codigo.lower())
    if p is None:
        return "sem_cadastro"
    if p.ativo:
        return "ativo"
    return "excluido" if p.excluido else "inativo"


def registro_com_tag_parado(
    codigo: str, estoque: Mapping[str, pm.NoEstoque] | None, tags: Sequence[str]
) -> str | None:
    """PURA. Sem o código sem tag no Estoque: o registro COM tag do mesmo número que está
    inativo ou excluído (a forma antiga). Ele nunca é reabilitado (REGRA SEM TAG)."""
    if estoque is None or estoque.get(codigo.lower()) is not None:
        return None
    for t in armazens_da_lista(tags):
        p = estoque.get(pm.registro_do_armazem(codigo, t).lower())
        if p is not None and not p.ativo:
            return p.sku or pm.registro_do_armazem(codigo, t)
    return None


def _ativo_em_algum_armazem(
    codigo: str, estoque: Mapping[str, pm.NoEstoque], tags: Sequence[str]
) -> bool:
    """PURA. Algum registro COM tag do número (um por armazém da lista) está ativo."""
    return any(
        p.ativo
        for t in armazens_da_lista(tags)
        if (p := estoque.get(pm.registro_do_armazem(codigo, t).lower())) is not None
    )


def estado_do_numero(
    codigo: str,
    centro: str | None,
    estoque: Mapping[str, pm.NoEstoque] | None,
    tags: Sequence[str],
) -> str | None:
    """PURA. O estado do número para a janela: ativo | inativo | excluido | sem_cadastro (None
    sem a leitura). O do código sem tag; sem ele, o número que ainda mora nos registros com tag
    (um por armazém, REGRA SEM TAG: o celular e o acessório antes da conversão) é "ativo" se
    algum armazém dele está ativo. Mala, eletro e z: só o próprio código (a Entrada vai nele)."""
    estado = estado_no_estoque(codigo, estoque)
    if estado != "sem_cadastro" or estoque is None or _fica_no_geral(codigo, centro):
        return estado
    return "ativo" if _ativo_em_algum_armazem(codigo, estoque, tags) else estado


def destino_da_entrada(
    codigo: str,
    armazem: str,
    centro: str | None,
    estoque: Mapping[str, pm.NoEstoque],
    tags: Sequence[str],
) -> tuple[str, str, str | None]:
    """PURA. O Resolvido de `codigo` no `armazem`: (o código que RECEBE a Entrada, como, o
    registro parado que recusa). `como`: "entra" | "reabilita" (o código sem tag inativo ou
    excluído volta ativo antes) | "parado" (recusa: registro com tag parado, nunca reabilitado) |
    "sem_cadastro". Quem decide é o registro que recebe a Entrada (codigo_da_entrada), como o ERP
    faz (erp_local/produto_novo.a_abrir):
      * ele existe: ativo entra; parado recusa, só neste armazém (os outros do número seguem);
      * ele não existe (o armazém ainda não foi aberto): vale o código sem tag (ativo entra; parado
        volta ativo); sem ele, o número ativo em algum armazém basta (o ERP abre o armazém na
        Entrada); todo parado recusa pelo registro parado; nada no Estoque: sem cadastro;
      * mala, eletro e z (a Entrada no próprio código): só o código sem tag, como sempre."""
    entrada = codigo_da_entrada(codigo, armazem, centro)
    if entrada.lower() != codigo.lower():
        p = estoque.get(entrada.lower())
        if p is not None:
            return (entrada, "entra", None) if p.ativo else (entrada, "parado", p.sku or entrada)
    estado = estado_do_numero(codigo, centro, estoque, tags)
    if estado == "ativo":
        return entrada, "entra", None
    if estado in ("inativo", "excluido"):
        return entrada, "reabilita", None
    tag = registro_com_tag_parado(codigo, estoque, tags)
    return (entrada, "parado", tag) if tag else (entrada, "sem_cadastro", None)


def proximo_da_serie(codigo: str, existentes: Iterable[str], *, manter_tamanho: bool) -> str | None:
    """PURA. O código seguinte da série do código da peça: as letras do começo + o maior número já
    usado nelas + 1, com os mesmos dígitos (a003 → a031 se a030 é o maior). Mala/eletro guardam o
    tamanho do fim (b098.20 → b099.20). None = o código não tem série (sem letras + número)."""
    m = re.fullmatch(r"([a-z]+)(\d+)(\..*)?", (codigo or "").strip().lower())
    if not m:
        return None
    letras, digitos, resto = m.group(1), m.group(2), m.group(3) or ""
    padrao = re.compile(rf"{re.escape(letras)}(\d+)(\..*)?")
    maior = int(digitos)
    for c in existentes:
        mm = padrao.fullmatch((c or "").strip().lower())
        if mm:
            maior = max(maior, int(mm.group(1)))
    novo = f"{letras}{str(maior + 1).zfill(len(digitos))}"
    return novo + (resto if manter_tamanho else "")


# ------------------------------------------------------------------ a saída (GET e respostas)


def peca_out(row: Devolution, tags: Sequence[str]) -> dict[str, Any]:
    sit = row.peca_situacao_id
    valor = dinheiro(row.peca_valor_cobrar)
    return {
        "id": str(row.id),
        "chave": _chave_da_linha(row),
        "codigo": codigo_da_linha(row, tags),
        "nome": (row.produtos or "").strip() or None,
        "custo": float(row.peca_custo) if row.peca_custo is not None else None,
        "situacao": {"id": int(sit), "nome": NOMES.get(int(sit), str(sit))} if sit else None,
        "detalhe": detalhe_da_peca(row),
        "valor_cobrar": float(valor) if valor is not None else None,
        "fabrica": row.peca_fabrica,
        "chegou": row.peca_chegou,
        "servicos": row.peca_servicos or [],
        "armazem": row.peca_armazem,
        "produto_veio": row.peca_produto_veio,
    }


def _chave_da_linha(row: Devolution) -> str | None:
    """A chave guardada na peça: "sku#n" fica no fim da peca_chave ("<envio>|<sku#n>")."""
    c = row.peca_chave or ""
    return c.split("|", 1)[1] if "|" in c else None


async def pecas_salvas(session: AsyncSession, numero: str) -> list[dict[str, Any]]:
    """As peças gravadas por aqui (para o painel da E), na ordem; [] = pedido sem peças."""
    linhas = [r for r in await linhas_do_pedido(session, numero) if r.peca_situacao_id is not None]
    if not linhas:
        return []
    tags = await _tags(session)
    return [peca_out(r, tags) for r in linhas]


async def _responsaveis(session: AsyncSession) -> list[dict[str, str]]:
    rows = await session.execute(
        select(User.id, User.name).where(User.status == UserStatus.ACTIVE)
    )
    out = [{"id": str(r.id), "nome": nome_do_usuario(r)} for r in rows]
    out.sort(key=lambda u: u["nome"].casefold())
    return out


async def _disponiveis(entradas: Sequence[str]) -> dict[str, int | None]:
    """{código da entrada: Disponível} pelo ERP (GET /estoque/disponivel). Não aberto: 0; falhou:
    None. Só para a janela (o Salvar não depende disto)."""
    if not entradas:
        return {}

    async def um(erp: httpx.AsyncClient, sku: str) -> tuple[str, int | None]:
        try:
            r = await erp.get("/api/erp-local/estoque/disponivel", params={"sku": sku})
            if r.status_code in (404, 409, 422):
                return sku, 0
            r.raise_for_status()
            return sku, int(r.json().get("disponivel") or 0)
        except Exception:  # noqa: BLE001 — sem o número, a janela mostra "—"
            return sku, None

    try:
        async with devolucao_erp._erp() as erp:
            pares = await asyncio.wait_for(
                asyncio.gather(*(um(erp, s) for s in dict.fromkeys(entradas))),
                TIMEOUT_DISPONIVEL,
            )
    except Exception:  # noqa: BLE001
        return dict.fromkeys(entradas)
    return dict(pares)


def _aviso_do_estoque(
    codigo: str,
    estado: str | None,
    centro: str | None,
    estoque: Mapping[str, pm.NoEstoque] | None,
    tags: Sequence[str],
) -> str | None:
    if estoque is None or estado is None:
        return None
    if estado in ("inativo", "excluido"):
        palavra = "excluído" if estado == "excluido" else "inativo"
        return (
            f"{codigo} está {palavra}. Ao salvar ele volta ativo, com Vendas = Sim, no mesmo código"
        )
    if estado == "sem_cadastro" and (tag := registro_com_tag_parado(codigo, estoque, tags)):
        return f"{tag} está parado no Estoque e tem tag no código: não volta pelo Resolvido."
    # O número entra, mas não em todo armazém da janela: o registro com tag parado recusa nele.
    destinos = [
        destino_da_entrada(codigo, a, centro, estoque, tags)
        for a in armazens_da_peca(codigo, centro, tags)
    ]
    parados = list(dict.fromkeys(r for _e, como, r in destinos if como == "parado" and r))
    if not parados:
        return None
    if len(parados) == 1:
        return (
            f"{parados[0]} está parado no Estoque e tem tag no código: o Resolvido não entra "
            "nesse armazém"
        )
    return (
        f"{', '.join(parados[:-1])} e {parados[-1]} estão parados no Estoque e têm tag no código: "
        "o Resolvido não entra nesses armazéns"
    )


async def previa(
    session: AsyncSession, numero: str, *, pode: bool, eu: Any = None
) -> dict[str, Any]:
    """GET /api/pedidos-venda/{numero}/devolucao (a janela D). Só lê."""
    p = await _pedido(session, numero)
    if p is None:
        raise PecaRecusada(404, "pedido_nao_encontrado")
    linhas = await linhas_do_pedido(session, numero)
    salvas = [r for r in linhas if r.peca_situacao_id is not None]
    tags = await _tags(session)
    # Já salva: as peças são as gravadas (a vw_devolucoes de produção não lista o pedido em
    # Perdimento nem em Entregue, e as peças não mudam mais pela janela).
    vendidas = [] if salvas else await _pecas_vendidas(session, numero)
    estoque = await pm.ler_estoque() if (vendidas or salvas) else {}
    centros = await pm.centros_das_pecas(session, [(v.get("sku") or "") for v in vendidas])
    servicos = await pm.servicos_do_cadastro(session)
    motivo = None
    if not pode:
        motivo = MSG["sem_permissao"]
    elif salvas:
        motivo = MSG["ja_salva"]
    elif linhas:
        motivo = MSG["lancada_na_tela_antiga"]
    elif p.situacao != AGUARDANDO:
        motivo = MSG["nao_aguardando"]
    elif not vendidas:
        motivo = MSG["sem_pecas"]

    por_chave = {_chave_da_linha(r): r for r in salvas}
    existentes = list((estoque or {}).keys())
    pecas: list[dict[str, Any]] = []
    entradas: list[str] = []
    planos: list[tuple[dict[str, Any], list[tuple[str, str]]]] = []
    for v in vendidas:
        sku = (v.get("sku") or "").strip()
        codigo = codigo_sem_tag(sku, tags)
        centro = centros.get(sku)
        cc = pm.codigo_e_custo(sku, 1, v.get("custo_produto"), estoque, tags)
        estado = estado_do_numero(codigo, centro, estoque, tags)
        aviso = _aviso_do_estoque(codigo, estado, centro, estoque, tags)
        arms = armazens_da_peca(codigo, centro, tags)
        destinos = [(a, codigo_da_entrada(codigo, a, centro)) for a in arms]
        entradas += [e for _a, e in destinos]
        salva = por_chave.get(v["chave"])
        item = {
            "chave": v["chave"],
            "codigo": codigo,
            "nome": (v.get("produtos") or "").strip() or cc.codigo,
            "custo": cc.custo if cc.caso != "sem_leitura" else None,
            "celular": (centro or "Celular") == "Celular",
            "situacao": None,
            "detalhe": "",
            "valor_cobrar": None,
            "estoque": estado,
            "aviso": aviso,
            "armazens": [],
            "codigo_sugerido": proximo_da_serie(
                codigo, existentes, manter_tamanho=(centro or "") in ("Mala", "Eletro")
            ),
        }
        if salva is not None:
            item.update({k: w for k, w in peca_out(salva, tags).items() if k != "nome"})
        pecas.append(item)
        planos.append((item, destinos))
    disp = await _disponiveis(entradas) if motivo is None and estoque is not None else {}
    for item, destinos in planos:
        item["armazens"] = [{"armazem": a, "disponivel": disp.get(e)} for a, e in destinos]
    if salvas:
        # As peças gravadas, com o que o painel da E precisa para mudar uma delas: o estado no
        # Estoque, o aviso, os armazéns (celular sem .cd/.dv; mala/eletro só .cd) com o Disponível
        # e o código sugerido do produto que veio.
        cs = await pm.centros_das_pecas(session, [(r.sku or "") for r in salvas])
        pecas = []
        entradas_s: list[str] = []
        planos_s: list[tuple[dict[str, Any], list[tuple[str, str]]]] = []
        for r in salvas:
            codigo = codigo_da_linha(r, tags)
            centro = cs.get((r.sku or "").strip())
            estado = estado_do_numero(codigo, centro, estoque, tags)
            destinos = [
                (a, codigo_da_entrada(codigo, a, centro))
                for a in armazens_da_peca(codigo, centro, tags)
            ]
            entradas_s += [e for _a, e in destinos]
            item = {
                **peca_out(r, tags),
                "celular": (centro or "Celular") == "Celular",
                "estoque": estado,
                "aviso": _aviso_do_estoque(codigo, estado, centro, estoque, tags),
                "armazens": [],
                "codigo_sugerido": proximo_da_serie(
                    codigo, existentes, manter_tamanho=(centro or "") in ("Mala", "Eletro")
                ),
            }
            pecas.append(item)
            planos_s.append((item, destinos))
        disp_s = await _disponiveis(entradas_s) if estoque is not None else {}
        for item, destinos in planos_s:
            item["armazens"] = [{"armazem": a, "disponivel": disp_s.get(e)} for a, e in destinos]
    video = next((r.link_abertura for r in linhas if (r.link_abertura or "").strip()), None)
    return {
        "numero": numero,
        "pedido_marketplace": p.pedido_marketplace
        or next((v.get("pedido_marketplace") for v in vendidas), None)
        or next((r.pedido_marketplace for r in salvas if r.pedido_marketplace), None),
        "conta": next((v.get("conta") for v in vendidas), None)
        or next((r.conta for r in salvas if r.conta), None),
        "compra": p.data.isoformat() if p.data else None,
        "total": float(p.total) if p.total is not None else None,
        "situacao": (
            {"id": p.situacao, "nome": NOMES.get(p.situacao) or str(p.situacao)}
            if p.situacao
            else None
        ),
        "eu": str(eu) if eu else None,
        "devolucao_em": _devolucao_em(salvas),
        "pode_salvar": motivo is None,
        "motivo": motivo,
        "salva": bool(salvas),
        "video": video,
        "responsaveis": await _responsaveis(session),
        "servicos": [{"nome": s.nome, "valor_maximo": _maximo_float(s)} for s in servicos],
        "estoque_ok": estoque is not None,
        "pecas": pecas,
    }


def _maximo_float(s: Any) -> float | None:
    m = getattr(s, "valor_maximo", None)
    return float(m) if m is not None else None


# ------------------------------------------------------------------ o recálculo pela pior


async def _gravar_historico(
    session: AsyncSession,
    p: Pedido,
    de: int | None,
    para: int,
    *,
    usuario_id: UUID | None,
    usuario_nome: str | None,
    observacao: str,
) -> None:
    from app.services.pedido_situacao_historico import _conferir

    fora, acoes = await _conferir(session, de, int(para)) if de != para else (False, None)
    session.add(
        PedidoSituacaoHistorico(
            bling_id=int(p.bling_id),
            numero=p.numero,
            de_id=de,
            para_id=int(para),
            quando=datetime.now(UTC),
            usuario_id=usuario_id,
            usuario_nome=(usuario_nome or "").strip() or "Devolução",
            observacao=observacao[:2000],
            fora_da_tabela=bool(fora),
            acoes_previstas=acoes,
            origem=ORIGEM_DAVINCI,
        )
    )


async def recalcular_pedido(
    session: AsyncSession,
    numero: str,
    *,
    usuario_id: UUID | None = None,
    usuario_nome: str | None = None,
    observacao: str | None = None,
    so_estas: Sequence[Devolution] | None = None,
) -> dict[str, Any] | None:
    """A situação do pedido pela pior peça: espelho + uma linha no histórico (origem DaVinci). A
    pior não mudou: a linha fica com de = para ("só observação"). Sem commit. Sem Bling.
    `so_estas` = as peças que a Observação cita (padrão: todas). Sem peça: None."""
    await session.flush()
    linhas = [r for r in await linhas_do_pedido(session, numero) if r.peca_situacao_id is not None]
    if not linhas:
        return None
    p = await _pedido(session, numero, _bling_id_das(linhas))
    if p is None or p.bling_id is None:
        return None
    tags = await _tags(session)
    para = pior_situacao(r.peca_situacao_id for r in linhas)
    if para is None:
        return None
    citar = list(so_estas) if so_estas is not None else linhas
    obs = observacao_do_pedido([(codigo_da_linha(r, tags), r.peca_situacao_id) for r in citar])
    extra = (observacao or "").strip()
    if extra:
        obs = f"{obs} · {extra}"
    de = p.situacao
    if de != para and not await espelho_situacao.adiantar_situacao(session, p.bling_id, para):
        raise PecaRecusada(503, "situacao_falhou")
    await _gravar_historico(
        session, p, de, para, usuario_id=usuario_id, usuario_nome=usuario_nome, observacao=obs
    )
    pior = next((codigo_da_linha(r, tags) for r in linhas if r.peca_situacao_id == para), None)
    logger.info("devolucao_pecas.recalculado", numero=numero, de=de, para=para)
    return {
        "de": de,
        "para": para,
        "nome": NOMES.get(para, str(para)),
        "mudou": de != para,
        "observacao": obs,
        "pior_peca": pior,
        "situacao": {"id": para, "nome": NOMES.get(para, str(para))},
    }


# ------------------------------------------------------------------ o Estoque (ERP)


async def _movimento(rota: str, sku: str, observacao: str, chave: str) -> httpx.Response:
    """Um lançamento de 1 no Estoque. Caiu a conexão no meio: manda de novo com a MESMA chave (o
    ERP devolve o que já fez, sem lançar duas vezes), para saber se entrou."""
    ultimo: Exception | None = None
    for _ in range(2):
        try:
            async with devolucao_erp._erp() as erp:
                return await erp.post(
                    rota,
                    headers={"Idempotency-Key": chave[:200]},
                    json={"sku": sku, "quantidade": 1, "observacao": observacao[:500]},
                )
        except httpx.HTTPError as e:
            ultimo = e
    assert ultimo is not None
    raise ultimo


async def _entrada(sku: str, observacao: str, chave: str) -> None:
    """Entrada de 1 no Estoque (o ERP abre o armazém se preciso). Recusa → 409; fora → 503."""
    try:
        r = await _movimento("/api/erp-local/estoque/entradas", sku, observacao, chave)
    except httpx.HTTPError as e:
        logger.warning("devolucao_pecas.entrada_fora", sku=sku, erro=type(e).__name__)
        recusa = PecaRecusada(
            503,
            "estoque_fora",
            f"O Estoque não respondeu e pode ter entrado 1 em {sku}. NÃO feche esta janela e NÃO "
            "tire nada à mão: salve de novo aqui (o que já entrou não entra de novo).",
        )
        recusa.duvida = sku  # a resposta não veio: pode ter entrado (não é desfeita às cegas)
        recusa.duvida_chave = chave  # o reenvio da janela (`retomar`) usa a MESMA chave: sem +1
        raise recusa from e
    if r.status_code >= 500:
        raise PecaRecusada(503, "estoque_fora")
    if r.status_code >= 400:
        try:
            corpo = r.json()
        except ValueError:
            corpo = {}
        msg = str((corpo or {}).get("message") or (corpo or {}).get("detail") or r.text)[:300]
        tentativa = _TENTATIVA.get()
        if tentativa is not None:
            tentativa["recusadas"].append(
                chave
            )  # recusada de vez: nunca entrou (ver _guarda_retomar)
        raise PecaRecusada(
            409,
            "estoque_recusou",
            f"O Estoque recusou a entrada de {sku}: {msg}.",
        )
    logger.info("devolucao_pecas.entrada", sku=sku, observacao=observacao)


async def _desfazer(
    numero: str,
    feitas: Sequence[tuple[str, str]],
    criados: Sequence[str],
    erro: Exception,
    reabilitados: Sequence[str] = (),
) -> PecaRecusada:
    """A gravação falhou depois de entrar no Estoque: desfaz cada Entrada desta tentativa com uma
    Saída de 1 no mesmo registro (chave própria; a Entrada usou uma chave só desta tentativa, então
    salvar de novo lança de novo, uma vez). Devolve a recusa a mostrar, dizendo o que ficou.

    A Entrada feita com a chave do `retomar` NÃO é desfeita (a recusa devolve o mesmo `retomar`, ver
    _guarda_retomar): a chave retomada nunca tem Saída, então o reenvio com ela — mesmo depois de
    uma resposta perdida — encontra a Entrada de pé. Só quando esta tentativa deixou OUTRA Entrada
    em dúvida (a recusa leva aquela chave, não esta) a retomada é desfeita como as outras."""
    tentativa = _TENTATIVA.get() or {}
    guardada = None if getattr(erro, "duvida_chave", None) else tentativa.get("retomar")
    ficam = [(sku, chave) for sku, chave in feitas if chave == guardada]
    presas: list[str] = []
    for sku, chave in reversed([f for f in feitas if f[1] != guardada]):
        try:
            r = await _movimento(
                "/api/erp-local/estoque/saidas",
                sku,
                f"Devolução pedido {numero} — desfeita (erro ao salvar)",
                f"{chave}:desfaz",
            )
            ok = r.status_code < 400
        except httpx.HTTPError:
            ok = False
        if not ok:
            presas.append(sku)
    base = erro if isinstance(erro, PecaRecusada) else PecaRecusada(503, "erro_ao_gravar")
    partes = [base.message.rstrip()]
    if presas:
        partes.append(
            "ATENÇÃO: não deu para desfazer a entrada de "
            + ", ".join(presas)
            + " no Estoque: tire 1 à mão em Estoque › Movimentação."
        )
    for c in criados:
        partes.append(
            f"O produto {c} já foi criado no Estoque, sem saldo: ao salvar de novo sai outro "
            f"código; exclua o {c} se não for usar."
        )
    for c in reabilitados:
        partes.append(f"O {c} voltou ativo no Estoque (estava inativo ou excluído).")
    if (
        not presas
        and not criados
        and not reabilitados
        and not ficam
        and not getattr(erro, "duvida", None)
    ):
        partes.append("Nada foi gravado.")
    logger.warning(
        "devolucao_pecas.desfeito",
        numero=numero,
        desfeitas=[x for x, c in feitas if x not in presas and c != guardada],
        retomada_fica=[x for x, _ in ficam],
        presas=presas,
        criados=list(criados),
        reabilitados=list(reabilitados),
        erro=type(erro).__name__,
    )
    out = PecaRecusada(base.status, base.code, " ".join(partes))
    out.duvida = getattr(erro, "duvida", None)
    out.duvida_chave = getattr(erro, "duvida_chave", None)
    return out


# A tentativa de salvar / gravar_pecas: a chave do `retomar` que veio e as chaves que o Estoque
# recusou de vez (4xx).
_TENTATIVA: ContextVar[dict[str, Any] | None] = ContextVar(
    "devolucao_pecas_tentativa", default=None
)


def _guarda_retomar(fn: Any) -> Any:
    """O `retomar` que veio volta em TODA recusa desta tentativa — o mesmo {chave, sku} —, para a
    janela não perder a Entrada em dúvida: a chave retomada nunca é desfeita (_desfazer), então
    reenviá-la é sempre seguro. Exceções: o Estoque recusou essa chave de vez (4xx: ela nunca
    entrou) e esta tentativa deixou OUTRA Entrada em dúvida (a recusa leva a chave dela)."""

    @functools.wraps(fn)
    async def envolta(*a: Any, **k: Any) -> Any:
        numero = str(a[1] if len(a) > 1 else k.get("numero") or "").strip()
        r = retomar_valido(k.get("retomar"), numero)
        tentativa: dict[str, Any] = {"retomar": r["chave"] if r else None, "recusadas": []}
        token = _TENTATIVA.set(tentativa)
        try:
            return await fn(*a, **k)
        except PecaRecusada as e:
            _manter_retomar(e, r, tentativa["recusadas"])
            raise
        finally:
            _TENTATIVA.reset(token)

    return envolta


def _manter_retomar(e: PecaRecusada, r: Mapping[str, str] | None, recusadas: Sequence[str]) -> None:
    if r is None or getattr(e, "duvida_chave", None) or r["chave"] in recusadas:
        return
    if getattr(e, "code", None) in JA_MUDOU:
        e.message = f"{e.message.rstrip()} {aviso_ja_mudou(r['sku'])}"
        return
    e.duvida, e.duvida_chave = r["sku"], r["chave"]
    e.message = f"{e.message.rstrip()} {aviso_retomar(r['sku'])}"


def retomar_valido(retomar: Mapping[str, Any] | None, numero: str) -> dict[str, str] | None:
    """{chave, sku} se o `retomar` tem a forma de uma chave de Entrada deste pedido (a da B, com
    no máximo 113 caracteres); senão None."""
    if not retomar:
        return None
    k, sku = str(retomar.get("chave") or ""), str(retomar.get("sku") or "")
    if not sku or not 0 < len(k) <= 113:
        return None
    if not re.fullmatch(rf"devolucao-peca:{re.escape(numero)}:.+:[0-9a-f]{{12}}", k):
        return None
    return {"chave": k, "sku": sku}


# Recusas que dizem que o pedido JÁ mudou — o Salvar anterior pode ter gravado e a resposta se
# perdeu: o `retomar` não volta e a frase não diz "salve de novo" (viraria um laço).
JA_MUDOU = frozenset({"ja_no_estoque", "situacao_mudou", "nada_a_mudar", "pecas_mudaram"})


def aviso_ja_mudou(sku: str) -> str:
    return (
        "O Salvar anterior pode já ter gravado: feche esta janela e abra o pedido de novo para "
        "conferir. Se a peça não estiver onde você escolheu, avise quem cuida do Estoque: pode "
        f"ter ficado +1 em {sku}."
    )


def _trava_do_destino(
    retomar: Mapping[str, Any] | None, numero: str, chave_venda: str, pl: Plano
) -> None:
    """Com uma Entrada guardada desta peça (o `retomar`), ela só sai pelo MESMO código: outro
    armazém, outra situação (Perdimento, Problemas…) ou o pacote que "não chegou" deixariam o +1
    de antes sobrando no Estoque, com o DaVinci sem a Entrada. O produto que veio fica de fora
    (o código dele muda a cada tentativa). Recusa antes do Estoque: o `retomar` volta."""
    r = retomar_valido(retomar, numero)
    if r is None or pl.produto_veio is not None:
        return
    resto = r["chave"].removeprefix(f"devolucao-peca:{numero}:{chave_venda}:")
    if resto == r["chave"] or not re.fullmatch(r"[0-9a-f]{12}", resto):
        return  # o retomar é de outra peça
    if pl.entrada_sku != r["sku"]:
        raise PecaRecusada(
            409,
            "entrada_guardada",
            f"A entrada de {r['sku']} ficou guardada no Estoque: salve esta peça como Resolvido "
            "no mesmo armazém (o que já entrou não entra de novo). Para mudar depois, use o "
            "Transferir ou a Saída do Estoque.",
        )


def aviso_retomar(sku: str) -> str:
    """A frase da recusa que guarda a Entrada em dúvida de antes (a janela é modal)."""
    return (
        f"A entrada de {sku} fica guardada no Estoque: NÃO feche esta janela e NÃO tire nada à "
        "mão; salve de novo aqui (o que já entrou não entra de novo). Se não for salvar, avise "
        f"quem cuida do Estoque: pode ter ficado +1 em {sku}."
    )


def _chave_retomada(
    retomar: Mapping[str, Any] | None, numero: str, chave_venda: str, sku: str | None
) -> str | None:
    """A chave da Entrada que ficou em dúvida (o Estoque não respondeu, `duvida_chave`), quando o
    reenvio da janela a devolve em `retomar` e ela é desta peça e deste código: a mesma chave faz o
    Estoque devolver o que já fez, sem +1. Qualquer outra coisa: None (chave nova, como antes)."""
    if not retomar or not sku:
        return None
    k = str(retomar.get("chave") or "")
    # ≤ 113: o Estoque corta a chave em 120 e o desfazer usa `k:desfaz` (a mesma regra da B).
    if str(retomar.get("sku") or "") != sku or not 0 < len(k) <= 113:
        return None
    resto = k.removeprefix(f"devolucao-peca:{numero}:{chave_venda}:")
    if resto == k or not re.fullmatch(r"[0-9a-f]{12}", resto):
        return None
    return k


async def _reabilitar(codigo: str) -> None:
    from app.services import manutencao_finalizar as mf

    try:
        await mf.reabilitar_no_erp(codigo)
    except mf.RecusaError as e:
        raise PecaRecusada(e.status, e.code, e.message) from e


async def _vendas_sim(session: AsyncSession, codigo: str, usuario_id: UUID | None) -> None:
    """Vendas = Sim no cadastro do DaVinci do número (produto_regras), sem mexer no resto."""
    from app.services.produto_regras import sku_base

    base = sku_base(codigo, [])
    stmt = pg_insert(ProdutoRegra).values(sku_base=base, vendas=True, atualizado_por=usuario_id)
    stmt = stmt.on_conflict_do_update(
        index_elements=[ProdutoRegra.sku_base],
        set_={
            "vendas": True,
            "vendas_desligado_pelo_sistema_em": None,
            "atualizado_por": usuario_id,
            "atualizado_em": func.now(),
        },
        where=ProdutoRegra.vendas.is_(False),
    )
    await session.execute(stmt)


async def _criar_produto_veio(user: User, corpo: dict[str, Any], sku: str, chave: str) -> str:
    """O produto que veio no lugar, pelo Novo produto (Ativo, Vendas = Sim), numa sessão à parte
    (o cadastro do DaVinci dá commit). Devolve o código."""
    from app.db import session_scope
    from app.services import produto_incluir

    try:
        async with session_scope() as s:
            feito = await produto_incluir.criar(s, user, {**corpo, "sku": sku}, chave[:200])
    except produto_incluir.RecusaError as e:
        status = getattr(e, "status", 422)
        code = getattr(e, "code", "produto_recusado")
        raise PecaRecusada(
            503 if status == 503 else 409 if status == 409 else 422,
            "estoque_fora" if status == 503 else code,
            f"Produto que veio: {getattr(e, 'message', str(e))}",
        ) from e
    return str(feito.get("sku_abrir") or sku).strip().lower()


# ------------------------------------------------------------------ o plano de cada peça


@dataclass
class Plano:
    chave: str
    venda: dict[str, Any]
    codigo: str
    centro: str | None
    situacao_id: int
    fabrica: bool | None = None
    servicos: list[dict[str, Any]] = field(default_factory=list)
    armazem: str | None = None
    entrada_sku: str | None = None
    reabilitar: bool = False
    produto_veio: dict[str, Any] | None = None
    produto_veio_sku: str | None = None
    custo: Decimal | None = None


def _bool(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


def _servicos_validos(bruto: Any, cadastro: Sequence[Any], codigo: str) -> list[dict[str, Any]]:
    if not isinstance(bruto, list) or not bruto:
        raise _falta(f"os serviços de {codigo}.")
    if not cadastro:
        raise _falta("cadastre os serviços em Cadastros › Pedidos › Serviços.")
    por_nome = {str(s.nome).strip().casefold(): s for s in cadastro}
    out: list[dict[str, Any]] = []
    vistos: set[str] = set()
    for s in bruto:
        if not isinstance(s, dict):
            raise _falta(f"os serviços de {codigo}.")
        nome = str(s.get("nome") or "").strip()
        cad = por_nome.get(nome.casefold())
        if cad is None:
            raise PecaRecusada(422, "falta", f'"{nome}" não está no cadastro de Serviços.')
        if nome.casefold() in vistos:
            raise PecaRecusada(422, "falta", f"{cad.nome} repetido em {codigo}.")
        vistos.add(nome.casefold())
        try:
            valor = dinheiro(s.get("valor"))
        except ValueError:
            valor = None
        if valor is None or valor <= 0:
            raise _falta(f"o valor de {cad.nome} em {codigo}.")
        maximo = getattr(cad, "valor_maximo", None)
        if maximo is not None and valor > Decimal(str(maximo)):
            raise PecaRecusada(422, "falta", f"{cad.nome}: máximo R$ {brl(Decimal(str(maximo)))}")
        out.append({"nome": cad.nome, "valor": float(valor)})
    return out


def _plano_da_peca(
    venda: dict[str, Any],
    pedido: Mapping[str, Any],
    *,
    chegou: bool,
    situacao_sem_chegar: int | None,
    tags: Sequence[str],
    centro: str | None,
    estoque: Mapping[str, pm.NoEstoque],
    cadastro: Sequence[Any],
) -> Plano:
    """Confere a escolha de UMA peça (sem gravar nada). `pedido` = o que veio no corpo para a
    peça ({} quando chegou = Não)."""
    sku = (venda.get("sku") or "").strip()
    codigo = codigo_sem_tag(sku, tags)
    sit = situacao_sem_chegar if not chegou else _int(pedido.get("situacao_id"))
    if sit is None:
        raise _falta(f"o que fazer com {codigo}.")
    validas = COM_CHEGOU if chegou else SEM_CHEGOU
    if sit not in validas:
        nome = NOMES.get(sit, str(sit))
        quando = "só quando o pacote chegou" if chegou is False else "só quando o pacote não chegou"
        raise PecaRecusada(422, "falta", f"{nome} {quando} ({codigo}).")
    plano = Plano(chave=venda["chave"], venda=venda, codigo=codigo, centro=centro, situacao_id=sit)
    if chegou and sit in PEDEM_FABRICA:
        plano.fabrica = _bool(pedido.get("fabrica"))
        if plano.fabrica is None:
            raise _falta(f'"Foi defeito de fábrica?" de {codigo}.')
    if sit == MANUTENCAO:
        plano.servicos = _servicos_validos(pedido.get("servicos"), cadastro, codigo)
    if sit == RESOLVIDO:
        plano.armazem = _armazem_valido(pedido.get("armazem"), codigo, centro, tags)
        # 17/12/2026: confere o registro que RECEBE a Entrada (o a003.pi), não o número sozinho.
        entrada, como, parado = destino_da_entrada(codigo, plano.armazem, centro, estoque, tags)
        if como == "parado":
            outro = any(
                destino_da_entrada(codigo, a, centro, estoque, tags)[1] in ("entra", "reabilita")
                for a in armazens_da_peca(codigo, centro, tags)
                if a != plano.armazem
            )
            raise PecaRecusada(
                409,
                "codigo_com_tag",
                f"O {parado} está parado no Estoque e tem tag no código: não dá para reabilitar. "
                f"{'Escolha outro armazém ou ajuste' if outro else 'Ajuste'} no Estoque antes de "
                "salvar. Nada foi gravado.",
            )
        if como == "sem_cadastro":
            raise PecaRecusada(
                409, "sem_cadastro", f"O {codigo} não tem cadastro no Estoque. Nada foi gravado."
            )
        plano.reabilitar = como == "reabilita"
        plano.entrada_sku = entrada
    if sit == PERDIMENTO and chegou and isinstance(pedido.get("produto_veio"), dict):
        corpo = dict(pedido["produto_veio"])
        plano.armazem = _armazem_valido(corpo.pop("armazem", None), codigo, centro, tags)
        corpo.pop("sku", None)
        plano.produto_veio = corpo
    custo = pm.codigo_e_custo(sku, 1, venda.get("custo_produto"), estoque, tags).custo
    plano.custo = dinheiro(custo) if custo is not None else None
    precisa_custo = (not chegou and sit in (PERDIMENTO, PROBLEMAS)) or (
        chegou and sit == PERDIMENTO and plano.fabrica is False
    )
    if precisa_custo and plano.custo is None:
        raise PecaRecusada(
            422, "falta", f"o custo de {codigo} no Estoque › Produtos (o chamado cobra o custo)."
        )
    return plano


def _armazem_valido(bruto: Any, codigo: str, centro: str | None, tags: Sequence[str]) -> str:
    arm = str(bruto or "").strip().lower()
    if not arm:
        raise _falta(f"o armazém de {codigo}.")
    opcoes = armazens_da_peca(codigo, centro, tags)
    if arm not in opcoes:
        if arm in SO_MALA_ELETRO and (centro or "Celular") not in ("Mala", "Eletro"):
            raise PecaRecusada(422, "falta", f"Celular nunca vai para {arm} ({codigo}).")
        raise PecaRecusada(422, "falta", f"Escolha um dos armazéns da janela para {codigo}.")
    return arm


# ------------------------------------------------------------------ o Salvar da janela


async def _resultado(
    session: AsyncSession, numero: str, *, repetido: bool, rec: dict | None, chamado: Any
) -> dict[str, Any]:
    tags = await _tags(session)
    linhas = [r for r in await linhas_do_pedido(session, numero) if r.peca_situacao_id is not None]
    p = await _pedido(session, numero, _bling_id_das(linhas))
    sit = p.situacao if p else None
    pecas = [peca_out(r, tags) for r in linhas]
    cobrar = [
        {"chave": x["chave"], "codigo": x["codigo"], "valor": x["valor_cobrar"]}
        for x in pecas
        if (x["valor_cobrar"] or 0) > 0
    ]
    return {
        "numero": numero,
        "repetido": repetido,
        "situacao": {"id": sit, "nome": NOMES.get(sit or 0, str(sit))} if sit else None,
        "devolucao_em": _devolucao_em(linhas),
        "observacao": (rec or {}).get("observacao")
        or observacao_do_pedido([(codigo_da_linha(r, tags), r.peca_situacao_id) for r in linhas]),
        "pecas": pecas,
        "cobrar": {
            "total": float(sum((Decimal(str(c["valor"])) for c in cobrar), Decimal("0.00"))),
            "pecas": cobrar,
        },
        "chamado": chamado,
    }


def _video(bruto: Any) -> str | None:
    v = str(bruto or "").strip()
    if not v:
        return None
    if len(v) > VIDEO_MAX or not re.match(r"^https?://\S+$", v, re.IGNORECASE):
        raise PecaRecusada(422, "falta", "o link do vídeo da devolução (começa com http).")
    return v


@_guarda_retomar
async def salvar(
    session: AsyncSession,
    numero: str,
    corpo: Mapping[str, Any],
    *,
    chave: str,
    user: User,
    retomar: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """O Salvar da janela "Devolução do pedido N" (rota em routers/pedido_devolucao.py).
    Ordem: trava o pedido; a mesma chave de novo devolve o gravado; confere TUDO (o Estoque só é
    lido); depois o Estoque (reabilita, cria o produto que veio, dá as entradas); por fim grava
    as peças, a situação pela pior e chama o gancho da C, e dá o commit. Recusa = nada gravado.
    `retomar` ({chave, sku}, o que a recusa em dúvida devolveu): a Entrada daquela peça e daquele
    código usa a mesma chave (sem +1 no reenvio), como no gravar_pecas."""
    numero = (numero or "").strip()
    chave = (chave or "").strip()
    if not chave:
        raise PecaRecusada(422, "sem_chave")
    usuario_id = user.id
    usuario_nome = nome_do_usuario(user)
    await _lock(session, numero)
    p = await _pedido(session, numero)
    if p is None:
        raise PecaRecusada(404, "pedido_nao_encontrado")
    linhas = await linhas_do_pedido(session, numero)
    salvas = [r for r in linhas if r.peca_situacao_id is not None]
    if salvas:
        if all((r.peca_chave or "").split("|", 1)[0] == chave for r in salvas):
            return await _resultado(session, numero, repetido=True, rec=None, chamado=None)
        raise PecaRecusada(409, "ja_salva")
    if linhas:
        raise PecaRecusada(409, "lancada_na_tela_antiga")
    if p.situacao != AGUARDANDO:
        raise PecaRecusada(409, "nao_aguardando")

    # ---- o corpo
    resp_id = corpo.get("responsavel_id")
    try:
        resp_uuid = UUID(str(resp_id)) if resp_id else None
    except ValueError:
        resp_uuid = None
    if resp_uuid is None:
        raise _falta("o responsável pela devolução.")
    responsavel = await session.get(User, resp_uuid)
    if responsavel is None or responsavel.status != UserStatus.ACTIVE:
        raise _falta("o responsável pela devolução (um usuário ativo).")
    chegou = _bool(corpo.get("chegou"))
    if chegou is None:
        raise _falta('"O pacote chegou?".')
    # 17/12/2026 (Eduardo: "tire a obrigatoriedade do video devolução"): o vídeo é opcional; com
    # link, ele continua tendo que ser um link (começa com http).
    video = _video(corpo.get("video"))
    sem_chegar = None
    if not chegou:
        sem_chegar = _int(corpo.get("o_que_aconteceu"))
        if sem_chegar is None:
            raise _falta('"O que aconteceu?".')

    vendidas = await _pecas_vendidas(session, numero)
    if not vendidas:
        raise PecaRecusada(409, "sem_pecas")
    pedidas: dict[str, Mapping[str, Any]] = {}
    for x in corpo.get("pecas") or []:
        if not isinstance(x, dict) or not str(x.get("chave") or "").strip():
            raise PecaRecusada(409, "pecas_mudaram")
        k = str(x["chave"]).strip()
        if k in pedidas:
            raise PecaRecusada(409, "pecas_mudaram")
        pedidas[k] = x
    chaves = [v["chave"] for v in vendidas]
    if chegou and set(pedidas) != set(chaves):
        raise PecaRecusada(409, "pecas_mudaram")
    if not chegou and pedidas and not set(pedidas) <= set(chaves):
        raise PecaRecusada(409, "pecas_mudaram")

    tags = await _tags(session)
    estoque = await pm.ler_estoque()
    if estoque is None:
        raise PecaRecusada(503, "estoque_fora")
    centros = await pm.centros_das_pecas(session, [(v.get("sku") or "") for v in vendidas])
    cadastro = await pm.servicos_do_cadastro(session)
    planos = [
        _plano_da_peca(
            v,
            pedidas.get(v["chave"], {}),
            chegou=chegou,
            situacao_sem_chegar=sem_chegar,
            tags=tags,
            centro=centros.get((v.get("sku") or "").strip()),
            estoque=estoque,
            cadastro=cadastro,
        )
        for v in vendidas
    ]
    for pl in planos:
        _trava_do_destino(retomar, numero, pl.chave, pl)
    obs_mov = f"Devolução pedido {numero}"
    # A chave das Entradas é desta tentativa: a mesma tentativa repetida (rede) não lança duas
    # vezes; a tentativa que falhou é desfeita (Saída) e a próxima lança de novo, uma vez. A
    # repetição do MESMO envio que já gravou para antes, no "repetido" lá em cima.
    lote = uuid4().hex[:12]
    feitas: list[tuple[str, str]] = []
    criados: list[str] = []
    reabilitados: list[str] = []
    try:
        return await _gravar_salvar(
            session,
            numero,
            p,
            planos,
            estoque=estoque,
            obs_mov=obs_mov,
            lote=lote,
            feitas=feitas,
            criados=criados,
            reabilitados=reabilitados,
            chave=chave,
            retomar=retomar,
            chegou=chegou,
            video=video,
            resp_uuid=resp_uuid,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
            user=user,
        )
    except Exception as e:
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001 — o Estoque ainda precisa ser desfeito
            logger.warning("devolucao_pecas.rollback_falhou", numero=numero)
        if not feitas and not criados and not reabilitados:
            raise
        if not isinstance(e, PecaRecusada):
            logger.exception("devolucao_pecas.salvar_falhou", numero=numero)
        raise await _desfazer(numero, feitas, criados, e, reabilitados) from e


async def _gravar_salvar(
    session: AsyncSession,
    numero: str,
    p: Pedido,
    planos: list[Plano],
    *,
    estoque: Mapping[str, pm.NoEstoque],
    obs_mov: str,
    lote: str,
    feitas: list[tuple[str, str]],
    criados: list[str],
    reabilitados: list[str],
    chave: str,
    retomar: Mapping[str, Any] | None,
    chegou: bool,
    video: str | None,
    resp_uuid: UUID,
    usuario_id: UUID | None,
    usuario_nome: str | None,
    user: User,
) -> dict[str, Any]:
    # ---- o Estoque: reabilitar (não lança nada), o que entra no próprio código, e por último o
    # produto que veio (criar e lançar).
    for pl in planos:
        if pl.reabilitar and pl.codigo not in reabilitados:
            await _reabilitar(pl.codigo)
            reabilitados.append(pl.codigo)
    for pl in planos:
        if pl.entrada_sku and pl.produto_veio is None:
            k = (
                _chave_retomada(retomar, numero, pl.chave, pl.entrada_sku)
                or f"devolucao-peca:{numero}:{pl.chave}:{lote}"
            )
            await _entrada(pl.entrada_sku, obs_mov, k)
            feitas.append((pl.entrada_sku, k))
    existentes = list(estoque.keys())
    for pl in planos:
        if pl.produto_veio is not None:
            novo = proximo_da_serie(
                pl.codigo, existentes, manter_tamanho=(pl.centro or "") in ("Mala", "Eletro")
            )
            if novo is None:
                raise PecaRecusada(
                    422, "falta", f"O código de {pl.codigo} não tem série para o produto que veio."
                )
            pl.produto_veio_sku = await _criar_produto_veio(
                user, pl.produto_veio, novo, f"devolucao-peca:{numero}:{pl.chave}:novo:{lote}"
            )
            criados.append(pl.produto_veio_sku)
            existentes.append(pl.produto_veio_sku)
            pl.entrada_sku = codigo_da_entrada(pl.produto_veio_sku, pl.armazem or GERAL, pl.centro)
            k = (
                _chave_retomada(retomar, numero, pl.chave, pl.entrada_sku)
                or f"devolucao-peca:{numero}:{pl.chave}:{lote}"
            )
            await _entrada(pl.entrada_sku, obs_mov, k)
            feitas.append((pl.entrada_sku, k))

    # ---- o DaVinci
    agora = datetime.now(UTC)
    novas: list[Devolution] = []
    for i, pl in enumerate(planos):
        v = pl.venda
        row = Devolution(
            # A ordem das peças é a da venda (o created_at desempata a leitura).
            created_at=agora + timedelta(microseconds=i),
            data=v.get("data"),
            pedido_bling=numero,
            pedido_marketplace=v.get("pedido_marketplace") or p.pedido_marketplace,
            conta=v.get("conta") or "Sem loja",
            sku=(v.get("sku") or "").strip() or None,
            produtos=v.get("produtos"),
            custo_produto=float(pl.custo) if pl.custo is not None else None,
            quantidade=1,
            link_abertura=video if chegou else None,
            peca_situacao_id=pl.situacao_id,
            peca_chegou=chegou,
            peca_fabrica=pl.fabrica,
            peca_armazem=pl.armazem,
            peca_entrada_sku=pl.entrada_sku,
            peca_entrada_em=agora if pl.entrada_sku else None,
            peca_produto_veio=pl.produto_veio_sku,
            peca_custo=pl.custo,
            peca_responsavel_id=resp_uuid,
            peca_salva_em=agora,
            peca_salva_por=usuario_id,
            peca_chave=f"{chave}|{pl.chave}",
            peca_bling_id=p.bling_id,
        )
        gravar_servicos(row, pl.servicos)
        session.add(row)
        novas.append(row)
    for pl in planos:
        if pl.reabilitar:
            await _vendas_sim(session, pl.codigo, usuario_id)
    rec = await recalcular_pedido(session, numero, usuario_id=usuario_id, usuario_nome=usuario_nome)
    chamado = await depois_de_gravar(session, numero, pecas=novas, motivo="salvar")
    await session.commit()
    # Gravado: daqui em diante nada desfaz o Estoque (um erro ao montar a resposta não tira 1).
    entradas = [x for x, _ in feitas]
    feitas.clear()
    criados.clear()
    reabilitados.clear()
    logger.info(
        "devolucao_pecas.salva",
        numero=numero,
        pecas=len(novas),
        entradas=entradas,
        situacao=(rec or {}).get("para"),
    )
    return await _resultado(session, numero, repetido=False, rec=rec, chamado=chamado)


# ------------------------------------------------------------------ uma peça (E) e a Manutenção (F)


async def _peca(session: AsyncSession, numero: str, peca_id: Any) -> Devolution:
    linhas = [r for r in await linhas_do_pedido(session, numero) if r.peca_situacao_id is not None]
    alvo = str(peca_id or "").strip()
    for r in linhas:
        if str(r.id) == alvo or _chave_da_linha(r) == alvo:
            return r
    raise PecaRecusada(404, "peca_nao_encontrada")


async def gravar_peca(
    session: AsyncSession,
    numero: str,
    peca_id: Any,
    *,
    situacao_id: int,
    fabrica: bool | None = None,
    servicos: Sequence[Mapping[str, Any]] | None = None,
    armazem: str | None = None,
    produto_veio: Mapping[str, Any] | None = None,
    observacao: str | None = None,
    usuario_id: UUID | None = None,
    usuario_nome: str | None = None,
    user: User | None = None,
    confirmar: bool = False,
    retomar: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Grava UMA peça (o POST de situação da parte E): `gravar_pecas` com uma peça. Devolve o dict
    do recalcular_pedido + "peca" + "chamado"."""
    out = await gravar_pecas(
        session,
        numero,
        [
            {
                "peca_id": peca_id,
                "situacao_id": situacao_id,
                "fabrica": fabrica,
                "servicos": servicos,
                "armazem": armazem,
                "produto_veio": produto_veio,
            }
        ],
        observacao=observacao,
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        user=user,
        confirmar=confirmar,
        retomar=retomar,
    )
    pecas = out.pop("pecas")
    return {**out, "peca": pecas[0]}


@_guarda_retomar
async def gravar_pecas(
    session: AsyncSession,
    numero: str,
    itens: Sequence[Mapping[str, Any]],
    *,
    observacao: str | None = None,
    usuario_id: UUID | None = None,
    usuario_nome: str | None = None,
    user: User | None = None,
    confirmar: bool = False,
    retomar: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Grava VÁRIAS peças numa gravação só (o "Peça: todas" da parte E): tudo ou nada. Cada item:
    {"peca_id" (id ou chave), "situacao_id", "fabrica", "servicos", "armazem", "produto_veio"}.
    As regras da Salvar para a situação nova; UM recálculo pela pior (Observação "Devolução: a003
    Resolvido · a004 Resolvido" + a digitada) e UMA chamada do gancho. A peça em Manutenção só sai
    pela parte F. Todas as recusas vêm ANTES de mexer no Estoque; erro depois = as Entradas desta
    gravação são desfeitas. `confirmar=True` (o que a rota usa): o commit é aqui dentro. Sem ele,
    quem chama dá o commit (e o rollback na recusa). Devolve o dict do recalcular_pedido +
    "pecas" (formato do GET) + "chamado". `retomar` ({chave, sku}, o que a recusa em dúvida
    devolveu): a Entrada daquela peça e daquele código usa a mesma chave (sem +1 no reenvio)."""
    numero = (numero or "").strip()
    if not itens:
        raise PecaRecusada(422, "falta", "as peças.")
    await _lock(session, numero)
    tags = await _tags(session)
    estoque = await pm.ler_estoque()
    if estoque is None:
        raise PecaRecusada(503, "estoque_fora")
    cadastro = await pm.servicos_do_cadastro(session)
    preparados: list[tuple[Devolution, Plano, bool, str | None, str]] = []
    vistas: set[Any] = set()
    for it in itens:
        row = await _peca(session, numero, it.get("peca_id"))
        if row.id in vistas:
            raise PecaRecusada(422, "falta", "a mesma peça veio duas vezes.")
        vistas.add(row.id)
        sit = _int(it.get("situacao_id"))
        if row.peca_situacao_id == MANUTENCAO and sit != MANUTENCAO:
            raise PecaRecusada(409, "em_manutencao")
        if sit not in DA_PECA or sit == ENTREGUE:
            raise PecaRecusada(
                422,
                "falta",
                "Entregue é só para o pedido todo (pelo Iniciar)."
                if sit == ENTREGUE
                else "a situação da peça.",
            )
        sku = (row.sku or "").strip()
        centro = (await pm.centros_das_pecas(session, [sku])).get(sku)
        pv = it.get("produto_veio")
        pedido = {
            "situacao_id": sit,
            "fabrica": it.get("fabrica"),
            "servicos": list(it.get("servicos") or []),
            "armazem": it.get("armazem"),
            "produto_veio": dict(pv) if pv else None,
        }
        chave_venda = _chave_da_linha(row) or str(row.id)
        venda = {"chave": chave_venda, "sku": sku, "custo_produto": row.custo_produto}
        # Manutenção e Resolvido: a peça está aqui (chegou). Problemas: não chegou. Perdimento:
        # como estava (o cliente ficou com ela, ou chegou e se perdeu).
        chegou = (
            True
            if sit in (MANUTENCAO, RESOLVIDO)
            else False
            if sit == PROBLEMAS
            else bool(row.peca_chegou)
        )
        pl = _plano_da_peca(
            venda,
            pedido,
            chegou=chegou,
            situacao_sem_chegar=sit,
            tags=tags,
            centro=centro,
            estoque=estoque,
            cadastro=cadastro,
        )
        if (pl.entrada_sku or pl.produto_veio is not None) and row.peca_entrada_sku:
            # Uma peça entra no Estoque uma vez só (Resolvido → Resolvido em outro armazém = +1).
            raise PecaRecusada(
                409,
                "ja_no_estoque",
                f"Esta peça já entrou no Estoque ({row.peca_entrada_sku}): não entra de novo. "
                "Para mudar o armazém, use o Transferir do Estoque.",
            )
        if pl.produto_veio is not None and user is None:
            raise PecaRecusada(422, "falta", "quem cadastra o produto que veio.")
        _trava_do_destino(retomar, numero, chave_venda, pl)
        preparados.append((row, pl, chegou, centro, chave_venda))

    lote = uuid4().hex[:12]
    feitas: list[tuple[str, str]] = []
    criados: list[str] = []
    reabilitados: list[str] = []
    obs_mov = f"Devolução pedido {numero}"
    try:
        existentes = list(estoque.keys())
        for _row, pl, _c, centro, chave_venda in preparados:
            if pl.reabilitar and pl.codigo not in reabilitados:
                await _reabilitar(pl.codigo)
                reabilitados.append(pl.codigo)
            if pl.produto_veio is not None:
                assert user is not None
                novo = proximo_da_serie(
                    pl.codigo, existentes, manter_tamanho=(centro or "") in ("Mala", "Eletro")
                )
                if novo is None:
                    raise PecaRecusada(
                        422,
                        "falta",
                        f"O código de {pl.codigo} não tem série para o produto que veio.",
                    )
                pl.produto_veio_sku = await _criar_produto_veio(
                    user,
                    pl.produto_veio,
                    novo,
                    f"devolucao-peca:{numero}:{chave_venda}:novo:{lote}",
                )
                criados.append(pl.produto_veio_sku)
                existentes.append(pl.produto_veio_sku)
                pl.entrada_sku = codigo_da_entrada(pl.produto_veio_sku, pl.armazem or GERAL, centro)
            if pl.entrada_sku:
                k = (
                    _chave_retomada(retomar, numero, chave_venda, pl.entrada_sku)
                    or f"devolucao-peca:{numero}:{chave_venda}:{lote}"
                )
                await _entrada(pl.entrada_sku, obs_mov, k)
                feitas.append((pl.entrada_sku, k))
        rows = []
        for row, pl, chegou, _centro, _k in preparados:
            await _aplicar_na_linha(session, row, pl, chegou, usuario_id)
            rows.append(row)
        rec = await recalcular_pedido(
            session,
            numero,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
            observacao=observacao,
            so_estas=rows,
        )
        chamado = await depois_de_gravar(session, numero, pecas=rows, motivo="peca")
        out = {**(rec or {}), "pecas": [peca_out(r, tags) for r in rows], "chamado": chamado}
        if confirmar:
            await session.commit()
            feitas.clear()
            criados.clear()
            reabilitados.clear()
        return out
    except Exception as e:
        if confirmar:
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001 — o Estoque ainda precisa ser desfeito
                logger.warning("devolucao_pecas.rollback_falhou", numero=numero)
        if not feitas and not criados and not reabilitados:
            raise
        if not isinstance(e, PecaRecusada):
            logger.exception("devolucao_pecas.gravar_peca_falhou", numero=numero)
        raise await _desfazer(numero, feitas, criados, e, reabilitados) from e


async def _aplicar_na_linha(
    session: AsyncSession, row: Devolution, pl: Plano, chegou: bool, usuario_id: UUID | None
) -> None:
    """O lado DaVinci de uma peça do gravar_pecas (o Estoque já lançou). Sem commit."""
    agora = datetime.now(UTC)
    row.peca_situacao_id = pl.situacao_id
    row.peca_chegou = chegou
    row.peca_fabrica = pl.fabrica
    if pl.armazem is not None:
        row.peca_armazem = pl.armazem
    if pl.entrada_sku:
        row.peca_entrada_sku = pl.entrada_sku
        row.peca_entrada_em = agora
    if pl.produto_veio_sku:
        row.peca_produto_veio = pl.produto_veio_sku
    if pl.custo is not None and pl.situacao_id in (PERDIMENTO, PROBLEMAS):
        row.peca_custo = pl.custo
        row.custo_produto = float(pl.custo)
    row.peca_salva_em = agora
    row.peca_salva_por = usuario_id
    gravar_servicos(row, pl.servicos if pl.situacao_id == MANUTENCAO else row.peca_servicos)
    if pl.reabilitar:
        await _vendas_sim(session, pl.codigo, usuario_id)


async def finalizar_manutencao_da_peca(
    session: AsyncSession,
    devolution_id: Any,
    *,
    usuario_id: UUID | None = None,
    usuario_nome: str | None = None,
) -> dict[str, Any]:
    """A parte F finalizou a Manutenção desta peça: ela vira Resolvido (serviços e valor ficam),
    o pedido recalcula pela pior e o gancho da C é chamado. Não cria z nem dá entrada. Sem
    commit. Devolve o dict do recalcular_pedido (`situacao`, `pior_peca`…)."""
    row = await session.get(Devolution, devolution_id)
    if row is None or row.peca_situacao_id is None:
        raise PecaRecusada(404, "peca_nao_encontrada")
    numero = (row.pedido_bling or "").strip()
    await _lock(session, numero or f"peca:{row.id}")
    if row.peca_situacao_id != MANUTENCAO:
        raise PecaRecusada(409, "fora_da_manutencao", "Esta peça não está mais em Manutenção.")
    if not numero:
        # 16/12/2026: a peça que saiu do Estoque para a Manutenção (services/manutencao_do_estoque):
        # não há pedido para recalcular nem chamado para abrir.
        row.peca_situacao_id = RESOLVIDO
        row.peca_salva_em = datetime.now(UTC)
        row.peca_salva_por = usuario_id
        return {}
    if row.peca_bling_id is None:
        # A linha antiga adotada pela F: fica com o pedido de agora (o número se repete).
        pedido = await _pedido(session, numero)
        row.peca_bling_id = pedido.bling_id if pedido else None
    row.peca_situacao_id = RESOLVIDO
    row.peca_salva_em = datetime.now(UTC)
    row.peca_salva_por = usuario_id
    rec = await recalcular_pedido(
        session,
        numero,
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        observacao="manutenção finalizada",
        so_estas=[row],
    )
    chamado = await depois_de_gravar(session, numero, pecas=[row], motivo="manutencao")
    return {**(rec or {}), "chamado": chamado}
