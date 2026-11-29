"""Rastreio físico dos pedidos Temu — "postado de verdade" (Vinicius, 21/10/2026).

Por que existe: a Temu marca o pedido "Enviado" quando a etiqueta é COMPRADA
(não quando a transportadora pega o pacote), e o Bling recebe o pedido Temu com
Tracking "N/A". Nenhum dos dois diz se o pacote saiu — o pedido fica vermelho
no Controle de Estoque mesmo postado.

O código da transportadora só existe na etiqueta que o DaVinci já guarda
(`nf_etiqueta_arquivo`, PDF da Temu com fonte CID — grep cru não acha, o
PyMuPDF decodifica):
  * AnjunExpress — `AJ` + 15 dígitos (ex. AJ261021123794101);
  * J&T Express  — `888` + 12 dígitos (ex. 888002704060957).

O 17track rastreia as duas (catálogo `apicarrier.all.json`):
  * Anjunexpress (BR), carrier 191915 — só com o código;
  * J&T Express (BR), carrier 100797 — exige o CPF/CNPJ do destinatário
    (`cpf_or_cnpj`, campo do /register da v2.4). Mandar o CPF do comprador ao
    17track foi decisão do Vinicius (21/10), ciente da regra de dados da Temu e
    da LGPD. O CPF sai de `bling_orders.documento_destinatario` na hora e nunca
    volta em resposta nem vai pro log.

Fase 1: `sondar` — registra e lê no 17track, devolve o que ele respondeu. Não
mexe em pedido nenhum.

Fase 2: `rodada` (cron a cada 15 min, só automático — Vinicius 21/10, sem
botão): pedidos Temu ainda vermelhos → código da etiqueta → 17track; o que já
tem evento de transportadora vai pra 15 no Bling (mesmas travas da Magalu,
`magalu_shipment_sync`) com a hora do 1º evento como hora do envio. O CPF da
J&T só vai no /register, uma vez; a leitura (`gettrackinfo`) é de graça.

Fase 3 (Vinicius, 22/10 — o 305438 coletado às 11:09 seguia "não encontrado"
no 17track às 15h): o 17track pergunta à transportadora no cadastro e depois
só a cada 6–12 h. Cadastrado logo na etiqueta, antes da coleta, a única
consulta rápida voltava vazia. Agora:
  * cadastro só 3 h depois da etiqueta;
  * se ainda não saiu, consulta na hora no modo econômico
    (`getRealTimeTrackInfo` sem `cacheLevel` = 1 crédito; devolve o que o
    17track buscou na transportadora nas últimas 3 h) de 3 em 3 h, das 8h às
    20h de Brasília, até 10 por código. Só Anjun: a J&T pediria o CPF de novo.
  * coletado → fica verde e sai da lista; as consultas param sozinhas.

AliExpress (Vinicius, 27/10 — o 305840 foi postado 26/10 15:15 e ficou
vermelho até alguém trocar à mão no dia seguinte): mesma armadilha. O
AliExpress marca "Enviado" na etiqueta (UpSeller: 08:00) e o Bling vem sem
logística nem objeto de postagem. A etiqueta é dos Correios (Sislogica, "BR
local 3PL Standard Delivery") e o código AD…BR está no PDF. Mesma rodada, com
`ALIEXPRESS`: candidatos pelas lojas cadastradas com plataforma aliexpress,
17track como Correios (carrier 2151), "Etiqueta emitida" não conta e a hora
do envio é a do "Objeto postado". A consulta na hora vale pros Correios (não
pede documento).
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import fitz  # PyMuPDF
import httpx
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingEnvioEvento, BlingOrder, NfEtiquetaArquivo, StoreInfo
from app.redis_client import redis
from app.services import logistica_track
from app.services.bling_situacoes import SITUACOES_ENVIADO_ETIQUETA_STR
from app.services.margem_audit import record_margem_audit
from app.services.pedido_situacao_historico import ROBO_ENVIO, quem_fez

logger = structlog.get_logger()
_BRT = ZoneInfo("America/Sao_Paulo")

# A v2.4 é a que documenta o `cpf_or_cnpj` no /register.
BASE_V24 = "https://api.17track.net/track/v2.4"

ANJUN_CARRIER = 191915
JT_CARRIER = 100797
CORREIOS_CARRIER = logistica_track.CORREIOS_CARRIER

# Fronteiras nos dois lados: a etiqueta tem PK-<19 dígitos>, PO-029-<17> e a
# NF junta pode ter a chave de 44 dígitos — nenhum pedaço deles pode casar.
_RE_ANJUN = re.compile(r"(?<![A-Z0-9])AJ\d{15}(?!\d)")
_RE_JT = re.compile(r"(?<!\d)888\d{12}(?!\d)")
# Correios (S10): 2 letras + 8 dígitos + DV + BR. A etiqueta imprime em blocos
# ("AD 240 461 125 BR"); a declaração de conteúdo e o picklist, grudado.
_RE_CORREIOS = re.compile(r"(?<![A-Z0-9])([A-Z]{2}) ?(\d{3}) ?(\d{3}) ?(\d{3}) ?BR(?![A-Z0-9])")
_PESOS_S10 = (8, 6, 4, 2, 3, 5, 9, 7)


def _dv_correios_ok(digitos: str) -> bool:
    """Dígito verificador do S10 (o 9º dígito) — descarta número parecido."""
    resto = sum(int(d) * p for d, p in zip(digitos[:8], _PESOS_S10, strict=True)) % 11
    dv = 5 if resto == 0 else 0 if resto == 1 else 11 - resto
    return dv == int(digitos[8])


# Erros do /register que importam aqui (os demais voltam como número).
_ERRO_JA_REGISTRADO = logistica_track.ERRO_JA_REGISTRADO
_ERRO_SEM_QUOTA = logistica_track.ERRO_SEM_QUOTA

_MAX_EVENTOS = 8


@dataclass(frozen=True)
class CodigoEtiqueta:
    codigo: str
    carrier: int
    transportadora: str  # "Anjun" | "J&T" | "Correios"


def codigo_da_etiqueta(pdf: bytes) -> CodigoEtiqueta | None:
    """Código de rastreio impresso na etiqueta (Temu ou AliExpress); None se
    não achou ou se o PDF não abre. Anjun primeiro: é a transportadora que a
    Temu usa desde 16/10 (a Barbosa era J&T até 13/10). Correios por último:
    é a do AliExpress."""
    try:
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            texto = "\n".join(p.get_text() for p in doc)
    except Exception:  # noqa: BLE001 — PDF corrompido vale "sem código"
        return None
    if m := _RE_ANJUN.search(texto):
        return CodigoEtiqueta(m.group(0), ANJUN_CARRIER, "Anjun")
    if m := _RE_JT.search(texto):
        return CodigoEtiqueta(m.group(0), JT_CARRIER, "J&T")
    for m in _RE_CORREIOS.finditer(texto):
        digitos = "".join(m.groups()[1:])
        if _dv_correios_ok(digitos):
            return CodigoEtiqueta(f"{m.group(1)}{digitos}BR", CORREIOS_CARRIER, "Correios")
    return None


def _so_digitos(doc: str | None) -> str | None:
    d = re.sub(r"\D", "", doc or "")
    return d if len(d) in (11, 14) else None


async def _documento_do_pedido(session: AsyncSession, pedido: str) -> str | None:
    docs = (
        await session.execute(
            select(BlingOrder.documento_destinatario).where(
                BlingOrder.numero == pedido,
                BlingOrder.documento_destinatario.isnot(None),
            )
        )
    ).scalars()
    return next((d for d in map(_so_digitos, docs) if d), None)


async def _preparar(
    session: AsyncSession, pedido: str
) -> tuple[CodigoEtiqueta | None, dict[str, Any] | None, str | None]:
    """(código, linha do /register, erro). A linha só leva o CPF/CNPJ na J&T."""
    blob = (
        await session.execute(
            select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.pedido_bling == pedido)
        )
    ).scalar_one_or_none()
    if not blob:
        return None, None, "sem_etiqueta"
    cod = codigo_da_etiqueta(blob)
    if cod is None:
        return None, None, "codigo_nao_achado_na_etiqueta"
    linha: dict[str, Any] = {"number": cod.codigo, "carrier": cod.carrier}
    if cod.carrier == JT_CARRIER:
        doc = await _documento_do_pedido(session, pedido)
        if doc is None:
            return cod, None, "jt_sem_cpf_no_pedido"
        linha["cpf_or_cnpj"] = doc
    return cod, linha, None


def _registro(code: int | None) -> str:
    if code is None:
        return "aceito"
    if code == _ERRO_JA_REGISTRADO:
        return "ja_registrado"
    if code == _ERRO_SEM_QUOTA:
        return "sem_quota"
    return f"recusado:{code}"


async def sondar(session: AsyncSession, pedidos: list[str]) -> dict[str, Any]:
    """Pra cada pedido Bling: acha o código na etiqueta, registra no 17track
    (1 crédito na 1ª vez; repetir não cobra) e lê o que ele já tem. Pode rodar
    de novo depois de uns minutos — o 17track busca na transportadora por conta
    própria e o 1º evento costuma aparecer horas depois da coleta."""
    itens: list[dict[str, Any]] = []
    registrar: list[dict[str, Any]] = []
    por_codigo: dict[str, dict[str, Any]] = {}
    for pedido in dict.fromkeys(p.strip() for p in pedidos if p and p.strip()):
        item: dict[str, Any] = {"pedido": pedido}
        itens.append(item)
        cod, linha, erro = await _preparar(session, pedido)
        if cod is not None:
            item.update(codigo=cod.codigo, transportadora=cod.transportadora, carrier=cod.carrier)
        if linha is None:
            item["erro"] = erro
            continue
        item["cpf_enviado"] = "cpf_or_cnpj" in linha
        registrar.append(linha)
        por_codigo[cod.codigo] = item

    saida: dict[str, Any] = {"pedidos": itens}
    if not registrar:
        return saida
    try:
        async with httpx.AsyncClient(timeout=40.0) as c:
            reg = await logistica_track._chamar(c, "register", registrar, base=BASE_V24)
            aceitos, recusados = logistica_track._aceitos_e_recusados(reg)
            for n in aceitos:
                if n in por_codigo:
                    por_codigo[n]["registro"] = _registro(None)
            for n, code in recusados.items():
                if n in por_codigo:
                    por_codigo[n]["registro"] = _registro(code)
            info = await logistica_track._chamar(
                c,
                "gettrackinfo",
                [{"number": li["number"], "carrier": li["carrier"]} for li in registrar],
                base=BASE_V24,
            )
            for it in (info.get("data") or {}).get("accepted") or []:
                item = por_codigo.get(str((it or {}).get("number") or "").strip())
                if item is None:
                    continue
                ti = it.get("track_info") or {}
                ult = ti.get("latest_status") or {}
                item["status"] = ult.get("status")
                item["sub_status"] = ult.get("sub_status")
                item["eventos"] = [
                    {"quando": e.quando.isoformat(), "descricao": e.descricao, "local": e.local}
                    for e in logistica_track.eventos_de_track_info(ti)[:_MAX_EVENTOS]
                ]
    except logistica_track.Track17Error as e:
        saida["erro_17track"] = str(e)[:300]
    saida["quota_restante"] = await logistica_track.quota_restante()
    logger.info(
        "temu_rastreio_sonda",
        pedidos=len(itens),
        registrados=len(registrar),
        com_evento=sum(1 for i in itens if i.get("eventos")),
    )
    return saida


# ── Fase 2: rodada automática ──────────────────────────────────────────────

# "Ainda não saiu": 21 (Em digitação = etiqueta enviada), 83965 (legado) e 6
# (Em aberto com etiqueta — o Bling anda na frente do sync). Mesmo conjunto
# da Magalu.
_ABERTAS = (*SITUACOES_ENVIADO_ETIQUETA_STR, "6")
_JANELA = timedelta(days=14)  # o mesmo anti-zumbi da aba Pedidos
_RE_PO_TEMU = re.compile(r"PO-\d{3}-\d{10,}")
# latest_status do 17track que provam que a transportadora já pegou o pacote.
# NotFound, InfoReceived (só o aviso da etiqueta) e Expired não provam nada.
_SAIU = frozenset(
    {
        "InTransit",
        "AvailableForPickup",
        "OutForDelivery",
        "DeliveryFailure",
        "Delivered",
        "Exception",
    }
)
_LOTE = 40  # máximo do /register e do /gettrackinfo
_ERROS_BLING = frozenset({"bling_nao_confere", "bling_nao_confirmou", "bling_falhou"})

# Fase 3 — quando perguntar ao 17track (ver docstring do módulo).
_ESPERA_CADASTRO = timedelta(hours=3)  # da etiqueta ao cadastro
_INTERVALO_CONSULTA = timedelta(hours=3)  # o econômico reaproveita até 3 h
_HORARIO_CONSULTA = (8, 20)  # Brasília: das 8h às 19h59
_MAX_CONSULTAS = 10  # pagas, por código
# Redis: {"n": consultas pagas, "ultima": quando o 17track foi à transportadora
# por nossa conta (cadastro ou consulta)}. Some depois da janela de 14 dias.
_CHAVE_CONSULTA = "temu17:consulta:"
_TTL_CONSULTA = 15 * 24 * 3600


@dataclass(frozen=True)
class Plataforma:
    """O que muda entre a rodada da Temu e a do AliExpress."""

    nome: str  # prefixo dos logs
    lock: int  # trava da rodada (namespace SYNC)
    chave_consulta: str  # prefixo no Redis do contador de consultas pagas
    origem: str  # margem_audit: quem trocou a situação
    origem_hora: str  # margem_audit: de onde veio a hora do envio
    pagas: frozenset[int]  # transportadoras com consulta na hora
    # Lojas da tela Lojas com essa plataforma. None = Temu, que vai pelo
    # número PO-…: nem toda loja Temu tem cadastro com o id do Bling.
    plataforma_loja: str | None = None


TEMU = Plataforma(
    nome="temu",
    lock=0x74656D75,  # ascii "temu"
    chave_consulta=_CHAVE_CONSULTA,
    origem="job_envio_temu",
    origem_hora="temu_17track_coleta",
    pagas=frozenset({ANJUN_CARRIER}),
)
ALIEXPRESS = Plataforma(
    nome="aliexpress",
    lock=0x616C6965,  # ascii "alie"
    chave_consulta="ali17:consulta:",
    origem="job_envio_aliexpress",
    origem_hora="aliexpress_17track_postagem",
    pagas=frozenset({CORREIOS_CARRIER}),
    plataforma_loja="aliexpress",
)


def _agora() -> datetime:
    return datetime.now(UTC)


async def _ler_consultas(
    codigos: list[str], chave: str = _CHAVE_CONSULTA
) -> dict[str, dict[str, Any]] | None:
    """{código: {"n", "ultima"}} só dos que já têm registro. None se o Redis
    falhou — aí a rodada não paga consulta nenhuma (sem contador, sem limite)."""
    if not codigos:
        return {}
    try:
        valores = await redis.mget([f"{chave}{c}" for c in codigos])
    except Exception as e:  # noqa: BLE001 — Redis fora não derruba a rodada
        logger.warning("temu_rastreio_redis_falhou", err=str(e)[:200])
        return None
    saida: dict[str, dict[str, Any]] = {}
    for codigo, valor in zip(codigos, valores, strict=True):
        if not valor:
            continue
        try:
            d = json.loads(valor)
            ultima = datetime.fromisoformat(d["ultima"]) if d.get("ultima") else None
            saida[codigo] = {"n": int(d.get("n") or 0), "ultima": ultima}
        except (ValueError, TypeError, KeyError):
            # Registro ilegível conta como teto atingido: não gasta às cegas.
            saida[codigo] = {"n": _MAX_CONSULTAS, "ultima": None}
    return saida


async def _anotar_consulta(
    codigo: str, n: int, quando: datetime, chave: str = _CHAVE_CONSULTA
) -> None:
    try:
        await redis.set(
            f"{chave}{codigo}",
            json.dumps({"n": n, "ultima": quando.isoformat()}),
            ex=_TTL_CONSULTA,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("temu_rastreio_redis_falhou", err=str(e)[:200])


def _sync_17track(track_info: dict) -> datetime | None:
    """Última vez que o 17track foi à transportadora (`latest_sync_time`), nos
    dois lugares onde os `providers` aparecem."""
    vezes: list[datetime] = []
    for p in logistica_track._providers(track_info):
        try:
            dt = datetime.fromisoformat(str(p.get("latest_sync_time") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        vezes.append(dt if dt.tzinfo else dt.replace(tzinfo=UTC))
    return max(vezes, default=None)


def _motivo_sem_consulta(
    agora: datetime, anotado: dict[str, Any] | None, sync_17track: datetime | None
) -> str | None:
    """None = pode pagar a consulta agora; senão, o motivo de esperar."""
    if not (_HORARIO_CONSULTA[0] <= agora.astimezone(_BRT).hour < _HORARIO_CONSULTA[1]):
        return "fora_do_horario"
    anotado = anotado or {"n": 0, "ultima": None}
    if anotado["n"] >= _MAX_CONSULTAS:
        return "limite"
    # A última ida à transportadora: a nossa (cadastro/consulta) ou a do
    # próprio 17track (6–12 h). Menos de 3 h = o econômico devolveria o mesmo.
    ultimas = [t for t in (anotado["ultima"], sync_17track) if t is not None]
    if ultimas and agora - max(ultimas) < _INTERVALO_CONSULTA:
        return "aguardando"
    return None


async def _consultar_na_hora(c: httpx.AsyncClient, linha: dict[str, Any]) -> dict | None:
    """Consulta na hora, modo econômico (1 crédito). Sem `cacheLevel`: a doc
    da v2.4 diz 0 na tabela e "Standard" no texto — o padrão é o econômico."""
    body = await logistica_track._chamar(
        c,
        "getRealTimeTrackInfo",
        [{"number": linha["number"], "carrier": linha["carrier"]}],
        base=BASE_V24,
    )
    for it in (body.get("data") or {}).get("accepted") or []:
        if str((it or {}).get("number") or "").strip() == linha["number"]:
            return it.get("track_info") or {}
    return None


async def _candidatos(session: AsyncSession, plat: Plataforma = TEMU) -> list[BlingOrder]:
    corte = datetime.now(UTC) - _JANELA
    da_plataforma = (
        BlingOrder.loja.in_(
            select(StoreInfo.bling_store_id).where(
                StoreInfo.platform == plat.plataforma_loja,
                StoreInfo.bling_store_id.isnot(None),
            )
        )
        if plat.plataforma_loja
        else BlingOrder.numeroloja.like("PO-%")
    )
    rows = (
        await session.execute(
            select(BlingOrder)
            .where(
                da_plataforma,
                BlingOrder.situacao.in_(_ABERTAS),
                BlingOrder.item_index == 0,
                BlingOrder.bling_id.isnot(None),
                BlingOrder.created_at >= corte,
            )
            .limit(500)
        )
    ).scalars()
    if plat.plataforma_loja:
        return list(rows)
    return [o for o in rows if _RE_PO_TEMU.fullmatch(o.numeroloja or "")]


# ── Coleta pela Open API da Temu (26/11/2026) ──────────────────────────────
# Loja Temu com a API ligada (a Barbosa): a prova da coleta é o rastreio da
# própria Temu (`logistica_temu.coleta_pela_api`, lista POSITIVA de status),
# com as mesmas travas do `_aplicar`. O 17track fica pras lojas sem API e de
# reserva: API que falha (fora do ar, token vencido) manda o pedido pro 17track
# nesta rodada.
ORIGEM_HORA_API = "temu_api_coleta"
_API_TETO_PEDIDO = 45  # s por pedido (detalhe + rastreio de cada pacote)


async def integracoes_temu_por_loja(session: AsyncSession) -> dict[str, Any]:
    """{id da loja no Bling (texto, como `bling_orders.loja`): Integração} das
    lojas Temu com a Open API ativa — pela loja ligada à integração
    (`stores.integration_id`) ou pela integração ligada à loja
    (`integrations.store_id`)."""
    from sqlalchemy import or_

    from app.models import Integration, IntegrationPlatform
    from app.models.company import Store

    integs = (
        await session.execute(
            select(Integration).where(
                Integration.platform == IntegrationPlatform.TEMU,
                Integration.archived_at.is_(None),
                # A Conciliação tem "âncoras" Temu (status "ancora", arquivadas).
                Integration.status == "active",
            )
        )
    ).scalars().all()
    if not integs:
        return {}
    por_id = {i.id: i for i in integs}
    por_loja_db = {i.store_id: i for i in integs if i.store_id is not None}
    lojas = (
        await session.execute(
            select(Store.id, Store.integration_id, Store.bling_store_id).where(
                or_(Store.integration_id.in_(list(por_id)), Store.id.in_(list(por_loja_db))),
                Store.bling_store_id.isnot(None),
            )
        )
    ).all()
    saida: dict[str, Any] = {}
    for sid, iid, bling_id in lojas:
        integ = por_id.get(iid) or por_loja_db.get(sid)
        if integ is not None:
            saida[str(bling_id)] = integ
    return saida


async def lojas_temu_com_api(session: AsyncSession) -> set[str]:
    return set(await integracoes_temu_por_loja(session))


async def _coletas_pela_api(
    session: AsyncSession, cands: list[BlingOrder]
) -> tuple[list[tuple[BlingOrder, datetime]], list[BlingOrder], dict[str, int]]:
    """(coletados pela API, candidatos que seguem pro 17track, contadores).
    Pedido que a API diz que ainda não saiu NÃO vai pro 17track (a API manda).
    A 1ª falha da API numa loja manda o resto dela pro 17track nesta rodada."""
    from app.security.cipher import decrypt_json
    from app.services import logistica_temu
    from app.services.marketplaces.temu import TemuClient, TemuErro

    cont = {"api_coletados": 0, "api_ainda_nao_saiu": 0, "api_falhou": 0}
    por_loja = await integracoes_temu_por_loja(session)
    if not por_loja:
        return [], list(cands), cont
    coletados: list[tuple[BlingOrder, datetime]] = []
    restantes: list[BlingOrder] = []
    clientes: dict[str, Any] = {}
    quebradas: set[str] = set()
    for i, o in enumerate(cands):
        loja = str(o.loja or "")
        integ = por_loja.get(loja)
        if integ is None or loja in quebradas:
            restantes.append(o)
            continue
        if i:
            # Mesmo ritmo do `logistica_temu` (limite "too frequent requests").
            await asyncio.sleep(logistica_temu.PAUSA_ENTRE_LINHAS)
        try:
            if loja not in clientes:
                clientes[loja] = TemuClient(decrypt_json(integ.credentials))
            estado, hora = await asyncio.wait_for(
                logistica_temu.coleta_pela_api(clientes[loja], str(o.numeroloja)),
                timeout=_API_TETO_PEDIDO,
            )
        except (TemuErro, TimeoutError, httpx.HTTPError, ValueError) as e:
            quebradas.add(loja)
            cont["api_falhou"] += 1
            logger.warning(
                "temu_rastreio_api_falhou",
                loja=loja,
                pedido=o.numero,
                erro=type(e).__name__,
                detalhe=str(e)[:200],
            )
            restantes.append(o)
            continue
        if estado == logistica_temu.COLETA_SAIU and hora is not None:
            coletados.append((o, hora))
            cont["api_coletados"] += 1
        elif estado == logistica_temu.COLETA_NAO_SAIU:
            cont["api_ainda_nao_saiu"] += 1
        else:
            restantes.append(o)
    return coletados, restantes, cont


async def _coletas_pelo_17track(
    linhas: dict[str, dict[str, Any]],
    pedido_do_codigo: dict[str, BlingOrder],
    agora: datetime,
    plat: Plataforma,
    resumo: dict[str, int],
) -> dict[str, datetime]:
    """{código: hora da coleta} pelo 17track (leitura grátis, cadastro dos
    novos e consulta paga na hora). Track17Error sobe."""
    async with httpx.AsyncClient(timeout=40.0) as c:
        lidos, nao_registrados = await _ler(c, list(linhas.values()))
        anotados = await _ler_consultas(list(linhas), plat.chave_consulta)
        novos = [linhas[n] for n in nao_registrados if n in linhas]
        if novos:
            aceitos = await _registrar(c, novos)
            resumo["registrados"] = len(aceitos)
            for codigo in aceitos:
                pagas = ((anotados or {}).get(codigo) or {}).get("n", 0)
                await _anotar_consulta(codigo, pagas, agora, plat.chave_consulta)
        coletados = {n: h for n, ti in lidos.items() if n in linhas and (h := _coletado_em(ti))}
        # Sem Redis não há contador nem teto: não paga nada nesta rodada.
        pagaveis = lidos if anotados is not None else {}
        anotados = anotados or {}
        for codigo, ti in pagaveis.items():
            if (
                codigo not in linhas
                or codigo in coletados
                or linhas[codigo]["carrier"] not in plat.pagas
                or _motivo_sem_consulta(agora, anotados.get(codigo), _sync_17track(ti))
            ):
                continue
            pagas = (anotados.get(codigo) or {}).get("n", 0) + 1
            # Anota antes de chamar: consulta que falhou também conta no teto.
            await _anotar_consulta(codigo, pagas, agora, plat.chave_consulta)
            if resumo["consultas_pagas"]:
                await asyncio.sleep(logistica_track._PAUSA_ENTRE_LOTES)
            resumo["consultas_pagas"] += 1
            pedido = pedido_do_codigo[codigo].numero
            try:
                novo = await _consultar_na_hora(c, linhas[codigo])
            except logistica_track.Track17Error as e:
                logger.warning(
                    f"{plat.nome}_rastreio_consulta_falhou",
                    pedido=pedido,
                    n=pagas,
                    err=str(e)[:200],
                )
                resumo["erros"] += 1
                continue
            hora = _coletado_em(novo or {})
            logger.info(
                f"{plat.nome}_rastreio_consulta_paga",
                pedido=pedido,
                n=pagas,
                status=((novo or {}).get("latest_status") or {}).get("status"),
                coletado=hora is not None,
            )
            if hora is not None:
                coletados[codigo] = hora
    return coletados


async def _ler(
    c: httpx.AsyncClient, linhas: list[dict[str, Any]]
) -> tuple[dict[str, dict], list[str]]:
    """({código: track_info} dos que o 17track conhece, [códigos que ele não
    conhece]). Leitura de graça — sem CPF."""
    lidos: dict[str, dict] = {}
    nao_registrados: list[str] = []
    for i in range(0, len(linhas), _LOTE):
        if i:
            await asyncio.sleep(logistica_track._PAUSA_ENTRE_LOTES)
        lote = [{"number": li["number"], "carrier": li["carrier"]} for li in linhas[i : i + _LOTE]]
        body = await logistica_track._chamar(c, "gettrackinfo", lote, base=BASE_V24)
        data = body.get("data") or {}
        for it in data.get("accepted") or []:
            n = str((it or {}).get("number") or "").strip()
            if n:
                lidos[n] = it.get("track_info") or {}
        for it in data.get("rejected") or []:
            if logistica_track._erro_code(it) == logistica_track.ERRO_NAO_REGISTRADO:
                nao_registrados.append(str(it.get("number") or "").strip())
    return lidos, nao_registrados


async def _registrar(c: httpx.AsyncClient, linhas: list[dict[str, Any]]) -> list[str]:
    """Registra quem o 17track ainda não conhece (1 crédito cada) e devolve os
    aceitos. Sem saldo, para: o resto fica pra quando recarregarem."""
    feitos: list[str] = []
    for i in range(0, len(linhas), _LOTE):
        if i:
            await asyncio.sleep(logistica_track._PAUSA_ENTRE_LOTES)
        body = await logistica_track._chamar(c, "register", linhas[i : i + _LOTE], base=BASE_V24)
        aceitos, recusados = logistica_track._aceitos_e_recusados(body)
        feitos += aceitos
        if _ERRO_SEM_QUOTA in recusados.values():
            logger.warning("temu_rastreio_sem_quota", registrados=len(feitos))
            break
    return feitos


def _coletado_em(track_info: dict) -> datetime | None:
    """Hora do 1º evento da transportadora (o "Objeto coletado" da Anjun, a
    entrega na agência da J&T, o "Objeto postado" dos Correios) — só quando o
    status prova que saiu. "Etiqueta emitida" é de antes da postagem: não é a
    hora do envio."""
    status = str(((track_info.get("latest_status") or {}).get("status")) or "")
    if status not in _SAIU:
        return None
    eventos = [
        e
        for e in logistica_track.eventos_de_track_info(track_info)
        if not logistica_track.evento_pre_postagem(e.descricao)
    ]
    return eventos[-1].quando if eventos else None


async def _aplicar(
    session: AsyncSession,
    bling: Any,
    cand: BlingOrder,
    coletado_em: datetime,
    plat: Plataforma = TEMU,
    *,
    origem_hora: str | None = None,
) -> str:
    """Pedido coletado/postado → 15 no Bling e no DaVinci. Mesmas travas da
    Magalu (`magalu_shipment_sync.apply_magalu_shipment`): trava do ingest,
    relê as linhas e o Bling, só grava depois de LER 15 no Bling. Devolve o
    motivo."""
    bid, numero, po, loja = cand.bling_id, cand.numero, cand.numeroloja, cand.loja
    if coletado_em > datetime.now(UTC):
        return "hora_invalida"
    travou = await session.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
        {"key": f"ingest_bling_order:{bid}"},
    )
    if not travou:
        return "ingest_rodando"
    rows = (
        await session.scalars(
            select(BlingOrder)
            .where(BlingOrder.bling_id == bid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if not rows or any(
        r.numero != numero
        or r.loja != loja
        or r.numeroloja != po
        or r.situacao not in _ABERTAS
        or r.item_index is None
        for r in rows
    ):
        return "mudou_no_davinci"
    # Já saiu antes e alguém voltou a situação à mão: não reescreve histórico.
    if (
        await session.scalar(
            select(BlingEnvioEvento.bling_id).where(BlingEnvioEvento.bling_id == bid).limit(1)
        )
        is not None
    ):
        return "ja_teve_envio"

    async def ler_bling() -> dict | None:
        r = await bling._request("GET", f"/pedidos/vendas/{bid}")
        if r.status_code != 200:
            return None
        d = r.json().get("data")
        if (
            not isinstance(d, dict)
            or str(d.get("id")) != str(bid)
            or str(d.get("numero")) != str(numero)
            or str(d.get("numeroLoja") or "").strip() != po
        ):
            return None
        return d

    try:
        vivo = await ler_bling()
        if vivo is None:
            return "bling_nao_confere"
        estado = str((vivo.get("situacao") or {}).get("id"))
        if estado not in (*_ABERTAS, "15"):
            return "mudou_no_bling"
        if estado != "15":
            # Mesmo se o PATCH falhar, só o 15 LIDO em seguida autoriza gravar.
            try:
                with quem_fez(ROBO_ENVIO):  # M-173: quem fez
                    await bling.update_order_situacao(bid, 15)
            except httpx.HTTPError:
                pass
        confirmado = await ler_bling()
        if confirmado is None or str((confirmado.get("situacao") or {}).get("id")) != "15":
            return "bling_nao_confirmou"
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return "bling_falhou"

    antiga = rows[0].situacao
    for r in rows:
        r.situacao = "15"
        r.em_andamento_data = coletado_em.astimezone(_BRT).date()
    await session.flush()  # o gatilho cria o registro de envio (hora = agora)
    for ev in (
        await session.scalars(select(BlingEnvioEvento).where(BlingEnvioEvento.bling_id == bid))
    ).all():
        ev.occurred_at = coletado_em
        ev.shipping_day = (coletado_em.astimezone(_BRT) - timedelta(hours=10)).date()
    await record_margem_audit(
        session,
        acao="situacao",
        pedido_bling=numero,
        bling_id=bid,
        sku=rows[0].item_codigo,
        valor_antigo=antiga,
        valor_novo=15,
        origem=plat.origem,
        mudado_por=None,
    )
    await record_margem_audit(
        session,
        acao="data_envio",
        pedido_bling=numero,
        bling_id=bid,
        sku=rows[0].item_codigo,
        valor_antigo=None,
        valor_novo=coletado_em.isoformat(),
        origem=origem_hora or plat.origem_hora,
        mudado_por=None,
    )
    return "confirmado"


async def rodada(plat: Plataforma = TEMU) -> dict[str, int]:
    """Uma passada: pedidos vermelhos da plataforma → 17track → os coletados
    (Temu) ou postados (AliExpress) ficam verdes. Contadores pro log (o cron
    não tem tela)."""
    from app.db import session_scope
    from app.services.advisory_lock import SYNC_NAMESPACE
    from app.services.marketplace_shipment_check import (
        _build_bling_client,
        _get_bling_integration,
    )

    resumo = dict.fromkeys(
        (
            "candidatos",
            "aguardando_3h",
            "sem_etiqueta",
            "sem_codigo",
            "jt_sem_cpf",
            "registrados",
            "consultas_pagas",
            "ainda_nao_saiu",
            "verdes",
            "erros",
        ),
        0,
    )
    contador = {
        "sem_etiqueta": "sem_etiqueta",
        "codigo_nao_achado_na_etiqueta": "sem_codigo",
        "jt_sem_cpf_no_pedido": "jt_sem_cpf",
    }
    async with session_scope() as session:
        travou = (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, :k)"),
                {"ns": SYNC_NAMESPACE, "k": plat.lock},
            )
        ).scalar()
        if not travou:
            resumo["ocupado"] = 1
            return resumo
        cands = await _candidatos(session, plat)
        resumo["candidatos"] = len(cands)
        # 26/11/2026: loja Temu com a Open API (a Barbosa) — a coleta vem do
        # rastreio da própria Temu; o 17track fica pras outras e de reserva
        # (API fora do ar / token vencido).
        coletados_api: list[tuple[BlingOrder, datetime]] = []
        if plat.plataforma_loja is None:
            coletados_api, cands, cont_api = await _coletas_pela_api(session, cands)
            resumo.update(cont_api)
        agora = _agora()
        etiqueta_em = dict(
            (
                await session.execute(
                    select(NfEtiquetaArquivo.pedido_bling, NfEtiquetaArquivo.created_at).where(
                        NfEtiquetaArquivo.pedido_bling.in_([str(o.numero) for o in cands])
                    )
                )
            ).all()
        )
        linhas: dict[str, dict[str, Any]] = {}
        pedido_do_codigo: dict[str, BlingOrder] = {}
        for o in cands:
            # Antes da coleta o cadastro gasta a única consulta rápida do 17track.
            feita = etiqueta_em.get(str(o.numero))
            if feita is not None and agora - feita < _ESPERA_CADASTRO:
                resumo["aguardando_3h"] += 1
                continue
            _cod, linha, erro = await _preparar(session, str(o.numero))
            if linha is None:
                resumo[contador[erro or "sem_etiqueta"]] += 1
                continue
            linhas[linha["number"]] = linha
            pedido_do_codigo[linha["number"]] = o
        if not linhas and not coletados_api:
            return resumo
        coletados: dict[str, datetime] = {}
        if linhas:
            try:
                coletados = await _coletas_pelo_17track(
                    linhas, pedido_do_codigo, agora, plat, resumo
                )
            except logistica_track.Track17Error as e:
                logger.warning(f"{plat.nome}_rastreio_17track_falhou", err=str(e)[:200])
                resumo["erros"] += 1
                if not coletados_api:
                    return resumo
                coletados = {}
        resumo["ainda_nao_saiu"] = (
            len(linhas) - len(coletados) + resumo.get("api_ainda_nao_saiu", 0)
        )
        aplicar_lista = [
            (pedido_do_codigo[codigo], hora, plat.origem_hora) for codigo, hora in coletados.items()
        ] + [(o, hora, ORIGEM_HORA_API) for o, hora in coletados_api]
        if not aplicar_lista:
            return resumo
        integracao = await _get_bling_integration(session)
        if integracao is None:
            logger.warning(f"{plat.nome}_rastreio_sem_bling")
            resumo["erros"] += 1
            return resumo
        # Igual à Magalu: savepoint por pedido não pode travar a linha da
        # integração (a rotação de token grava numa transação própria).
        bling = await _build_bling_client(session, integracao, persist_in_session=False)
        for o, hora, origem_hora in aplicar_lista:
            try:
                async with session.begin_nested():
                    motivo = await _aplicar(session, bling, o, hora, plat, origem_hora=origem_hora)
            except Exception as exc:  # noqa: BLE001 — um pedido não derruba os outros
                resumo["erros"] += 1
                logger.warning(
                    f"{plat.nome}_rastreio_aplicar_falhou", pedido=o.numero, erro=type(exc).__name__
                )
                continue
            resumo["verdes"] += int(motivo == "confirmado")
            resumo["erros"] += int(motivo in _ERROS_BLING)
            logger.info(f"{plat.nome}_rastreio_aplicado", pedido=o.numero, motivo=motivo)
    logger.info(f"{plat.nome}_rastreio_rodada", **resumo)
    return resumo
