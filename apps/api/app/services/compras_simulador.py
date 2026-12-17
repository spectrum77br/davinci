"""M-987 (Prévia 157, Parte A; 16/12/2026): o Simulador de importação de Compras.

O MESMO Simulador para Celular, Eletro e Mala (decisão do dono), numa linha só
(`compras_simulador`, migration 0680). A conta NÃO é copiada: é a de
services/simulacao_pdf.calcular, com os mesmos nomes de atributo. Este módulo só monta o objeto
que ela lê:
- o câmbio (`taxa_cambio`) é o do dia (PTAX de venda) ou o que o produto mudou só para ele;
- o frete nacional é guardado em R$ e entra como `frete_nacional_usd` = R$ ÷ câmbio;
- a inspeção é guardada em US$ e entra como `inspecao_brl` = US$ × câmbio;
- o AFRMM entra como `aliquota_afrmm` (antes fixo em 8%).

O câmbio do dia: PTAX de VENDA do Banco Central, sem chave
(olinda.bcb.gov.br, CotacaoDolarPeriodo), o último dia da resposta (dia sem cotação = último dia
útil). Buscado pelo robô uma vez por dia e, na leitura, quando o guardado não é do dia — no
máximo uma tentativa a cada 30 minutos (no fim de semana o PTAX do dia não existe). Falhou: fica o
último guardado, com a data dele.

REGRA DO DONO: este câmbio NUNCA se mistura com o de Compras (a Taxa de cada lote, média da
cotação da compra e da do imposto no Brasil). Nada aqui lê ou grava import_cotacao_params nem
taxa/frete_pct/adicional de lote.

"proprio" = os itens do Simulador que um produto da Cotação mudou só para ele (M-988,
`cotacao_itens.simulador_proprio`): as mesmas chaves dos campos, mais "cambio".
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ComprasSimulador
from app.services import simulacao_pdf

logger = structlog.get_logger()

FUSO = ZoneInfo("America/Sao_Paulo")
CAMBIO = "cambio"

# Os campos do Simulador, na ordem da tela, com o valor de fábrica (o mesmo da migration 0680).
PADRAO: dict[str, Decimal] = {
    "frete_seguro_usd": Decimal("6500.00"),
    "frete_nacional_brl": Decimal("6500.00"),
    "inspecao_usd": Decimal("200.00"),
    "aliquota_ii": Decimal("0.18"),
    "aliquota_ipi": Decimal("0.065"),
    "aliquota_pis": Decimal("0.021"),
    "aliquota_cofins": Decimal("0.0965"),
    "aliquota_afrmm": Decimal("0.08"),
    "armazenagem_brl": Decimal("5000.00"),
    "corretagem_cambio_brl": Decimal("400.00"),
    "despachante_honorarios_brl": Decimal("1688.00"),
    "despachante_sda_brl": Decimal("500.00"),
    "taxa_bl_brl": Decimal("6600.00"),
    "taxa_siscomex_brl": Decimal("154.23"),
    "aliquota_icms": Decimal("0.04"),
    "aliquota_impostos_fed": Decimal("0.035"),
    "aliquota_taxas_gerais": Decimal("0.03"),
    "aliquota_intermediacao": Decimal("0.16"),
}
CAMPOS: tuple[str, ...] = tuple(PADRAO)
# As chaves que um produto pode mudar só para ele.
CHAVES_PROPRIAS: frozenset[str] = frozenset((*CAMPOS, CAMBIO))
# As linhas da conta que o Simulador não tem (a "Outras Taxas" é da Simulação do Financeiro) e o
# fator, que sai à parte.
_LINHAS_FORA = frozenset({"Outras Taxas", "FATOR DE MULTIPLICAÇÃO"})

# O PTAX de venda: o período cobre feriados e fins de semana (pega o último dia da resposta).
URL_PTAX = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
    "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
)
DIAS_PARA_TRAS = 10
TIMEOUT_PTAX_S = 6.0
# O prazo da busca inteira (o do httpx vale por etapa: conectar, ler…).
TIMEOUT_TOTAL_PTAX_S = 10.0
# Os limites do que se digita: o câmbio (um câmbio quase zero faria a conta dar infinito) e os
# valores em R$/US$ (a coluna é Numeric(12,2)).
CAMBIO_MIN = Decimal("0.01")
CAMBIO_MAX = Decimal("1000")
VALOR_MAX = Decimal("9999999999.99")
# Na leitura, o câmbio velho não é buscado de novo antes disto (fim de semana, BCB fora).
ESPERA_ENTRE_BUSCAS = timedelta(minutes=30)


class ValorInvalidoError(ValueError):
    """Um valor do Simulador (ou do próprio produto) fora do que a conta aceita."""


def hoje() -> date:
    return datetime.now(FUSO).date()


def eh_aliquota(campo: str) -> bool:
    return campo.startswith("aliquota_")


def conferir_valor(campo: str, valor: Any) -> Decimal:
    """O valor como Decimal, ou ValorInvalidoError: alíquota entre 0 e 1 (fração), câmbio maior
    que 0, o resto 0 ou mais."""
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValorInvalidoError(f"{campo}: não é um número.") from exc
    if not d.is_finite():
        raise ValorInvalidoError(f"{campo}: não é um número.")
    if campo == CAMBIO:
        if d <= 0:
            raise ValorInvalidoError("O câmbio tem de ser maior que zero.")
        if not CAMBIO_MIN <= d <= CAMBIO_MAX:
            raise ValorInvalidoError("O câmbio tem de ficar entre 0,01 e 1.000.")
    elif d < 0:
        raise ValorInvalidoError(f"{campo}: não pode ser negativo.")
    elif eh_aliquota(campo) and d > 1:
        raise ValorInvalidoError(f"{campo}: a alíquota vai de 0% a 100%.")
    elif d > VALOR_MAX:
        raise ValorInvalidoError(f"{campo}: valor grande demais.")
    return d


def proprio_limpo(proprio: dict[str, Any] | None) -> dict[str, Decimal]:
    """O `proprio` conferido: só as chaves do Simulador (e "cambio"), cada uma com valor válido.
    Chave que não existe → ValorInvalidoError (a tela mandou algo errado)."""
    if not proprio:
        return {}
    estranhas = sorted(set(proprio) - CHAVES_PROPRIAS)
    if estranhas:
        raise ValorInvalidoError(f"Item do Simulador que não existe: {', '.join(estranhas)}.")
    return {k: conferir_valor(k, v) for k, v in proprio.items() if v is not None}


async def ler(session: AsyncSession) -> ComprasSimulador:
    """A linha do Simulador (criada com os valores de fábrica se faltar; sem commit)."""
    row = await session.get(ComprasSimulador, 1)
    if row is None:
        row = ComprasSimulador(id=1, **PADRAO)
        session.add(row)
        await session.flush()
    return row


def campos_de(row: ComprasSimulador) -> dict[str, Decimal]:
    return {c: Decimal(getattr(row, c)) for c in CAMPOS}


# ── câmbio do dia (PTAX) ───────────────────────────────────────────────


async def baixar_ptax(dia: date) -> tuple[Decimal, date] | None:
    """O PTAX de venda mais novo até `dia` (valor, data da cotação) ou None se não veio.
    É A ÚNICA função que fala com o Banco Central: os testes trocam ela (nunca chamam o BCB)."""
    inicio = dia - timedelta(days=DIAS_PARA_TRAS)
    params = {
        "@dataInicial": f"'{inicio:%m-%d-%Y}'",
        "@dataFinalCotacao": f"'{dia:%m-%d-%Y}'",
        "$format": "json",
        "$select": "cotacaoVenda,dataHoraCotacao",
    }
    async with httpx.AsyncClient(timeout=TIMEOUT_PTAX_S) as client:
        resp = await client.get(URL_PTAX, params=params)
    resp.raise_for_status()
    return ultimo_ptax(resp.json())


def ultimo_ptax(dados: Any) -> tuple[Decimal, date] | None:
    """O último dia da resposta do CotacaoDolarPeriodo: {"value": [{"cotacaoVenda": 5.7691,
    "dataHoraCotacao": "2026-12-16 13:04:25.555"}, ...]}."""
    if not isinstance(dados, dict) or not isinstance(dados.get("value"), list):
        return None  # resposta que não é a do BCB (proxy, página de erro com status 200…)
    melhor: tuple[Decimal, date] | None = None
    for item in dados["value"]:
        try:
            valor = Decimal(str(item["cotacaoVenda"]))
            dia = date.fromisoformat(str(item["dataHoraCotacao"])[:10])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if valor > 0 and (melhor is None or dia >= melhor[1]):
            melhor = (valor, dia)
    return melhor


async def atualizar_cambio(session: AsyncSession, *, forcar: bool = False) -> bool:
    """Busca o PTAX se o guardado não é do dia (o robô passa `forcar`); grava e faz commit.
    Na leitura, no máximo uma tentativa a cada 30 minutos. Devolve se o câmbio mudou.
    Falhou (BCB fora, lento ou com resposta estranha): fica o último guardado, com a data dele.

    A tentativa é marcada ANTES de chamar o BCB (UPDATE condicional + commit): com o BCB lento,
    só um pedido espera por ele; os outros seguem com o guardado. O câmbio novo só é gravado se a
    data dele não for mais velha que a guardada naquela hora (o robô e uma leitura juntos)."""
    row = await ler(session)
    dia = hoje()
    agora = datetime.now(UTC)
    if not forcar and row.data_cambio == dia:
        return False
    marca = update(ComprasSimulador).where(ComprasSimulador.id == 1)
    if not forcar:
        marca = marca.where(
            or_(
                ComprasSimulador.cambio_buscado_em.is_(None),
                ComprasSimulador.cambio_buscado_em < agora - ESPERA_ENTRE_BUSCAS,
            )
        )
    marcou = (
        await session.execute(marca.values(cambio_buscado_em=agora).returning(ComprasSimulador.id))
    ).first()
    await session.commit()
    if marcou is None:
        return False  # outro pedido buscou (ou está buscando) há menos de 30 minutos
    try:
        achado = await asyncio.wait_for(baixar_ptax(dia), timeout=TIMEOUT_TOTAL_PTAX_S)
    except Exception as exc:  # noqa: BLE001 — o Banco Central nunca derruba a tela
        logger.warning("simulador_ptax_falhou", erro=f"{type(exc).__name__}: {exc}"[:300])
        achado = None
    mudou = False
    if achado is not None:
        valor, data_cotacao = achado
        gravou = await session.execute(
            update(ComprasSimulador)
            .where(
                ComprasSimulador.id == 1,
                or_(
                    ComprasSimulador.data_cambio.is_(None),
                    ComprasSimulador.data_cambio <= data_cotacao,
                ),
                or_(
                    ComprasSimulador.cambio_dia.is_(None),
                    ComprasSimulador.data_cambio.is_(None),
                    ComprasSimulador.cambio_dia != valor,
                    ComprasSimulador.data_cambio != data_cotacao,
                ),
            )
            .values(cambio_dia=valor, data_cambio=data_cotacao)
            .returning(ComprasSimulador.id)
        )
        mudou = gravou.first() is not None
        await session.commit()
    await session.refresh(row)
    return mudou


# ── a conta ────────────────────────────────────────────────────────────


def objeto_da_conta(
    valores: dict[str, Decimal],
    cambio: Decimal,
    valor_unitario_usd: Decimal,
    quantidade: Decimal,
    **extra: Any,
) -> SimpleNamespace:
    """O objeto que services/simulacao_pdf.calcular (e o montar_pdf) lê, com os mesmos nomes de
    atributo da Simulação do Financeiro. `extra` = os campos do cabeçalho do PDF."""
    c = float(cambio)
    return SimpleNamespace(
        taxa_cambio=c,
        frete_seguro_usd=float(valores["frete_seguro_usd"]),
        valor_unitario_usd=float(valor_unitario_usd),
        quantidade=float(quantidade),
        aliquota_ii=float(valores["aliquota_ii"]),
        aliquota_ipi=float(valores["aliquota_ipi"]),
        aliquota_pis=float(valores["aliquota_pis"]),
        aliquota_cofins=float(valores["aliquota_cofins"]),
        aliquota_afrmm=float(valores["aliquota_afrmm"]),
        taxa_siscomex_brl=float(valores["taxa_siscomex_brl"]),
        taxa_bl_brl=float(valores["taxa_bl_brl"]),
        armazenagem_brl=float(valores["armazenagem_brl"]),
        despachante_sda_brl=float(valores["despachante_sda_brl"]),
        despachante_honorarios_brl=float(valores["despachante_honorarios_brl"]),
        corretagem_cambio_brl=float(valores["corretagem_cambio_brl"]),
        inspecao_brl=float(valores["inspecao_usd"]) * c,
        outras_taxas_brl=0.0,
        aliquota_taxas_gerais=float(valores["aliquota_taxas_gerais"]),
        aliquota_impostos_fed=float(valores["aliquota_impostos_fed"]),
        aliquota_icms=float(valores["aliquota_icms"]),
        frete_nacional_usd=float(valores["frete_nacional_brl"]) / c,
        aliquota_intermediacao=float(valores["aliquota_intermediacao"]),
        **extra,
    )


class SemCambioError(ValueError):
    """Nem o câmbio do dia (nunca buscado) nem o do produto."""


def valores_que_valem(
    row: ComprasSimulador, proprio: dict[str, Decimal]
) -> tuple[dict[str, Decimal], Decimal, bool]:
    """(os campos que valem, o câmbio, se o câmbio é o do produto): o Simulador com o `proprio`
    por cima. Sem câmbio nenhum → SemCambioError."""
    valores = campos_de(row)
    valores.update({k: v for k, v in proprio.items() if k != CAMBIO})
    if CAMBIO in proprio:
        return valores, proprio[CAMBIO], True
    if row.cambio_dia is None:
        raise SemCambioError("Ainda não há câmbio do dia. Digite o câmbio para simular.")
    return valores, Decimal(row.cambio_dia), False


def calculo(
    row: ComprasSimulador,
    valor_unitario_usd: Decimal,
    quantidade: Decimal,
    proprio: dict[str, Decimal] | None = None,
) -> dict[str, Any]:
    """A resposta do POST /simulador/calcular (e do usar-fator): as linhas US$/R$, o total, o
    valor por unidade e o fator, pela conta de services/simulacao_pdf."""
    valores, cambio, do_produto = valores_que_valem(row, proprio or {})
    d = simulacao_pdf.calcular(objeto_da_conta(valores, cambio, valor_unitario_usd, quantidade))
    c = float(cambio)
    return {
        "cambio": c,
        "data_cambio": row.data_cambio,
        "cambio_proprio": do_produto,
        "linhas": [
            {
                "label": ln.label,
                "usd": round(ln.usd, 2),
                "brl": round(ln.brl, 2),
                "aliquota": ln.aliquota,
                "destaque": ln.bold,
            }
            for ln in d["linhas"]
            if ln.label not in _LINHAS_FORA
        ],
        "total_processo_usd": round(d["total_processo"], 2),
        "total_processo_brl": round(d["total_processo"] * c, 2),
        "valor_unidade_usd": round(d["valor_unidade"], 2),
        "valor_unidade_brl": round(d["valor_unidade"] * c, 2),
        "fator": round(d["fator"], 4),
    }


def so_o_que_difere(row: ComprasSimulador, proprio: dict[str, Decimal]) -> dict[str, float]:
    """O `proprio` sem o que é igual ao Simulador de agora ("vazio = tudo do Simulador"), em
    número para o JSON. O câmbio igual ao do dia também sai (amanhã vale o de amanhã)."""
    atuais: dict[str, Decimal | None] = {**campos_de(row), CAMBIO: row.cambio_dia}
    return {k: float(v) for k, v in sorted(proprio.items()) if atuais.get(k) != v}
