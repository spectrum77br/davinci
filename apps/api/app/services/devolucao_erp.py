"""O código z da Devolução também existe no ERP (Produtos 2), com o saldo (M-464).

O estoque do ERP é separado do Bling desde 03/12/2026: a venda não tira a unidade de lá, e o que
entra só no Bling não aparece no Produtos 2. Por isso cada entrada e cada saída leva o saldo do ERP
na direção do saldo do Bling, sem passar dele: a unidade que o ERP já conta (vendida, voltou no
próprio código) não entra de novo, e a que ele nunca recebeu não sai.

O que falta fazer fica guardado no Redis até terminar: tenta na hora e, com o ERP ou o Bling fora do
ar, o worker completa (a cada 2 min). Nada aqui derruba a volta ao estoque no Bling.

M-540 (06/12/2026, D22 do desenho): com a reserva pelos pedidos ligada (ou pausada) no ERP, um z
vendido e ainda em Em aberto ou Em digitação fica reservado lá, e a saída (o estorno da entrada) é
recusada por saldo (409 "saldo"). Ela espera: a pendência fica, marcada com `esperando_reserva`
(desde quando), e é tentada de novo a cada 1 h até a reserva sair; a quantidade é recalculada a cada
tentativa, então repetir é seguro. O aviso das 08:15 conta essas pendências. Com a chave desligada
(ou um ERP sem a M-540), o 409 "saldo" é descartado como antes; "idempotency_conflict" sempre.

07/12/2026 (M-596): o código z nasce no ERP com a Categoria escolhida na criação (a do original no
ERP, pelo id; ou a que a pessoa escolheu, pelo nome), que vai junto na entrada guardada
(`categoria`). A entrada guardada antes, sem ela, segue como antes (a categoria do espelho do
Bling, pelo nome). `ler_produto` lê o original no ERP (nome, categoria e NCM) para a janela.

07/12/2026 (M-596, revisão): `categorias` lê a lista do ERP (a janela só cria com uma Categoria que
o ERP tem e aceita, pelo id). A entrada que só vem depois (a conferência do worker, o "Já entrou" e
a Correção com resposta incerta do Bling) não traz a Categoria: quem cria o z no ERP usa a de outra
entrada guardada do mesmo código (a que a criação deixou ao receber a resposta incerta). Categoria
recusada pelo ERP: `entrada` devolve o aviso para a pessoa (antes ficava só no log).

10/12/2026 (dia da troca do estoque): a peça que volta no código do próprio pedido (não z) também
entra no ERP. Até aqui só o z entrava; com o Físico pelos pedidos ligado (07/12) a venda sai do
ERP e a volta não entrava: o ERP ficava 1 abaixo do Bling a cada devolução (22 unidades em 20
códigos de 07/12 a 10/12, conferidas no saldo) e o pedido seguinte do código ficava segurado sem
saldo. No código normal a regra é outra, porque o estoque passa a ser só o do ERP e o número do
Bling deixa de servir de régua: entra a quantidade da devolução, inteira, uma vez por lançamento
aceito pelo Bling (a entrada na hora, a que o worker confirmou e o "Já entrou"), e o estorno tira
a mesma quantidade. Fica de fora, com aviso no log e sem pendência: o código que o ERP não tem
(nunca cria: só o z nasce pela Devolução) ou que lá é kit; a entrada com resposta incerta do Bling
(a Correção: não há linha para conferir e, sem a régua do saldo, não dá para saber se entrou); e o
estorno de uma unidade que não está no Físico do ERP (a entrada dela é de antes de 10/12). O z
segue como antes, na direção do saldo do Bling.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
import structlog
from redis.exceptions import RedisError
from sqlalchemy import Text, cast, func, select

from app.config import get_settings
from app.db import session_scope
from app.models import Product, ProductCategory

logger = structlog.get_logger()

_Z_DA_DEVOLUCAO = re.compile(r"z\d{4,}(\.\w+)?", re.IGNORECASE)
# {"z2837:entrada:<número único>": {"quantidade", "observacao", "custo", "a_partir_de"}} (+ M-596:
# "categoria" {"id", "nome"} na entrada do código recém-criado)
PENDENTES_KEY = "devolucao:erp_pendente"
_NOME_MAX = 120  # limite do ERP
# M-540: a saída recusada pela reserva pelos pedidos tenta de novo depois de 1 h.
ESPERA_RESERVA = 3600
# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class EsperandoReservaError(Exception):
    """M-540: o ERP recusou a saída por saldo com a reserva pelos pedidos ligada: espera."""


def _erp() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=10,
        transport=_TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": "devolucoes",  # só letras simples
        },
    )


async def _saldo(erp: httpx.AsyncClient, sku: str) -> int | None:
    """As unidades no ERP; None = ele não tem o código."""
    r = await erp.get("/api/erp-local/estoque/disponivel", params={"sku": sku})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()["fisico"]


async def existe(sku: str) -> bool:
    """O ERP já tem este código? Com ele fora do ar, responde que não (o Bling e o DaVinci já foram
    conferidos)."""
    try:
        async with _erp() as erp:
            return await _saldo(erp, sku) is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("devolucao_erp_nao_respondeu", sku=sku, error=str(exc))
        return False


@dataclass(frozen=True)
class ProdutoNoErp:
    """07/12/2026 (M-596): o produto como o ERP o tem. `lido` = o ERP respondeu (False: fora do ar
    ou erro, nada se sabe); `existe` = ele tem o código. `categoria_id`/`categoria` = a categoria do
    produto (a última do caminho), `ncm` = o NCM fiscal dele, como está."""

    lido: bool
    existe: bool = False
    nome: str | None = None
    categoria_id: str | None = None
    categoria: str | None = None
    ncm: str | None = None


async def ler_produto(sku: str | None) -> ProdutoNoErp:
    """07/12/2026 (M-596): o nome, a categoria e o NCM do produto no ERP (GET .../full, o que o
    Produtos 2 abre). Nunca levanta: com o ERP fora do ar, `lido=False`."""
    codigo = (sku or "").strip()
    if not codigo:
        return ProdutoNoErp(lido=True)
    try:
        async with _erp() as erp:
            r = await erp.get(f"/api/erp-local/products/{quote(codigo, safe='')}/full")
        if r.status_code == 404:
            return ProdutoNoErp(lido=True)
        r.raise_for_status()
        p = r.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("devolucao_erp_nao_leu_o_produto", sku=codigo, error=str(exc))
        return ProdutoNoErp(lido=False)
    caminho = (p.get("category") or {}).get("path") or []
    categoria = caminho[-1] if caminho and isinstance(caminho[-1], dict) else {}
    fiscal = (p.get("tax") or {}).get("data") or {}
    return ProdutoNoErp(
        lido=True,
        existe=True,
        nome=(str(p.get("name") or "").strip() or None),
        categoria_id=categoria.get("id") or None,
        categoria=(str(categoria.get("name") or "").strip() or None),
        ncm=(str(fiscal.get("ncm") or "").strip() or None),
    )


async def categorias() -> list[dict[str, Any]] | None:
    """07/12/2026 (M-596, revisão): as categorias do ERP, [{id, name, parent_id, status,
    effective_active}] (GET /api/erp-local/catalog/categories). None = não deu para ler (ERP fora
    do ar, ou um ERP de antes da rota, até o contêiner dele ser refeito): quem chama segue como
    antes, sem conferir. Nunca levanta."""
    try:
        async with _erp() as erp:
            r = await erp.get("/api/erp-local/catalog/categories")
        r.raise_for_status()
        lista = r.json().get("categories")
    except Exception as exc:  # noqa: BLE001
        logger.warning("devolucao_erp_nao_leu_as_categorias", error=str(exc))
        return None
    if not isinstance(lista, list):
        return None
    return [c for c in lista if isinstance(c, dict) and c.get("id") and c.get("name")]


def _motivo_da_recusa(r: httpx.Response) -> str:
    """O texto do ERP para a recusa (o "message" da resposta; sem ele, o código HTTP)."""
    try:
        texto = str((r.json() or {}).get("message") or "").strip()
    except ValueError:
        texto = ""
    return texto[:200] or f"HTTP {r.status_code}"


async def _por_na_categoria(
    erp: httpx.AsyncClient, sku: str, categoria: dict[str, Any] | None, do_espelho: str | None
) -> str | None:
    """A Categoria do produto recém-criado no ERP. M-596: a escolhida na criação — pelo id (a do
    original no ERP) ou, sem ele, pelo nome; sem nenhuma (entrada guardada antes da M-596), a do
    espelho do Bling pelo nome, como antes. Recusada: o produto fica sem, e a pessoa escolhe.
    07/12/2026 (M-596, revisão): a recusa volta como aviso para a pessoa (antes, só o log)."""
    categoria = categoria or {}
    motivo = None
    if categoria.get("id"):
        r = await erp.post(
            "/api/erp-local/commands",
            json={
                "operation_key": f"devolucao:{sku}:categoria",
                "kind": "category.assign",
                "payload": {"items": [{"sku": sku, "version": 0, "category_id": categoria["id"]}]},
            },
        )
        if not r.is_error:
            return None
        logger.warning("devolucao_erp_sem_categoria", sku=sku, resposta=r.text[:200])
        motivo = _motivo_da_recusa(r)
    nome = categoria.get("nome") or do_espelho
    if nome:
        r = await erp.post(
            "/api/erp-local/catalog/bulk-category", json={"skus": [sku], "category": nome}
        )
        if not r.is_error:
            return None
        # categoria que o ERP não tem: o produto fica sem, e a pessoa escolhe
        logger.warning("devolucao_erp_sem_categoria", sku=sku, resposta=r.text[:200])
        motivo = _motivo_da_recusa(r)
    if motivo is None:
        return None
    return (
        f"A Categoria {nome or categoria.get('id')} não entrou no ERP ({motivo}): "
        f"Escolha a Categoria de {sku} no Produtos 2."
    )


async def _criar(
    erp: httpx.AsyncClient,
    sku: str,
    custo: float | None,
    categoria: dict[str, Any] | None = None,
) -> str | None:
    """O produto como está no DaVinci (o nome com que nasceu no Bling) e a Categoria escolhida na
    criação (M-596; `_por_na_categoria`). A Cor, a Condição e a Tag de envio o Produtos 2 já lê do
    DaVinci. Devolve o aviso da Categoria recusada (None = entrou)."""
    async with session_scope() as s:
        p = (
            await s.execute(
                select(
                    Product.name,
                    Product.cost_price,
                    Product.bling_cost_price,
                    ProductCategory.name.label("categoria"),
                )
                .outerjoin(
                    ProductCategory,
                    cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category),
                )
                .where(func.lower(func.btrim(Product.sku)) == sku.lower())
                .limit(1)
            )
        ).one_or_none()
    if p is None:
        raise RuntimeError(f"{sku} ainda não está em products")
    valor = str(round(custo or p.cost_price or p.bling_cost_price or 0, 4))
    r = await erp.post(
        "/api/erp-local/commands",
        json={
            "operation_key": f"devolucao:{sku}:criar-z",
            "kind": "product.create",
            "payload": {
                "sku": sku,
                "name": p.name.strip()[:_NOME_MAX],
                "kind": "simple",
                "price": valor,
                "cost_price": valor,
            },
        },
    )
    r.raise_for_status()
    return await _por_na_categoria(erp, sku, categoria, p.categoria)


async def _no_bling(sku: str) -> int:
    """As unidades no Bling, agora."""
    from app.services.devolution_stock_return import _get_bling_client, _local_bling_product_id
    from app.services.estoque_saida import saldo_ao_vivo

    async with session_scope() as s:
        pid = await _local_bling_product_id(s, sku)
        fisico, _virtual = await saldo_ao_vivo(await _get_bling_client(s), pid)
    return max(0, fisico)


async def _no_codigo_do_pedido(erp: httpx.AsyncClient, sku: str, tipo: str, quantidade: int) -> int:
    """10/12/2026: quanto lançar no ERP num código que não é z (a peça voltou no código do próprio
    pedido): a quantidade da devolução, inteira; 0 = nada a lançar.

    Não olha o saldo do Bling: a venda sai do Físico do ERP (baixa pelos pedidos) e a volta entra,
    uma vez por lançamento. O código que o ERP não tem, ou que lá é kit, fica de fora (aqui nunca
    se cria produto: só o z nasce pela Devolução). O estorno só tira a unidade que está no Físico:
    sem ela, a entrada desta devolução não chegou ao ERP (é de antes de 10/12) e não há o que
    tirar; com ela reservada por um pedido, o ERP recusa por saldo e a saída espera (M-540)."""
    r = await erp.get("/api/erp-local/estoque/disponivel", params={"sku": sku})
    if r.status_code in (404, 422):
        logger.warning("devolucao_erp_codigo_fora", sku=sku, tipo=tipo, resposta=r.text[:200])
        return 0
    r.raise_for_status()
    fisico = r.json()["fisico"]
    if tipo == "saida" and fisico < quantidade:
        logger.warning(
            "devolucao_erp_estorno_sem_entrada", sku=sku, quantidade=quantidade, fisico=fisico
        )
        return 0
    return quantidade


async def _fazer(
    campo: str, op: dict[str, Any], categoria_guardada: dict[str, Any] | None = None
) -> str | None:
    """Faz a operação no ERP. Devolve o aviso da Categoria recusada ao criar o z (None = nada).
    M-596 (revisão): `categoria_guardada` = a de outra entrada guardada do mesmo código, para a
    entrada que veio sem ela (conferência, "Já entrou", Correção) não criar o z sem a Categoria."""
    sku, tipo, _ = campo.split(":")
    aviso = None
    async with _erp() as erp:
        if _Z_DA_DEVOLUCAO.fullmatch(sku):
            saldo = await _saldo(erp, sku)
            if saldo is None:
                if tipo == "saida":
                    return None  # a entrada nunca chegou ao ERP: não há o que tirar
                aviso = await _criar(
                    erp, sku, op["custo"], op.get("categoria") or categoria_guardada
                )
            falta = await _no_bling(sku) - (saldo or 0)
            quantidade = min(op["quantidade"], falta if tipo == "entrada" else -falta)
        else:
            quantidade = await _no_codigo_do_pedido(erp, sku, tipo, op["quantidade"])
        if quantidade <= 0:
            return aviso
        r = await erp.post(
            f"/api/erp-local/estoque/{tipo}s",
            headers={"Idempotency-Key": f"devolucao:{campo}"},
            json={"sku": sku, "quantidade": quantidade, "observacao": op["observacao"][:500]},
        )
        if r.status_code == 409 and r.json().get("code") in ("saldo", "idempotency_conflict"):
            # M-540: as unidades estão reservadas pelos pedidos: a saída espera a reserva sair.
            if tipo == "saida" and r.json()["code"] == "saldo" and await _reserva_ligada(erp):
                raise EsperandoReservaError(r.json().get("message") or "saldo")
            # As unidades estão reservadas no ERP, ou esta entrada/saída já foi feita.
            logger.warning("devolucao_erp_recusou", sku=sku, tipo=tipo, resposta=r.text[:200])
            return aviso
        r.raise_for_status()
    return aviso


async def _reserva_ligada(erp: httpx.AsyncClient) -> bool:
    """M-540: a reserva pelos pedidos está ligada (ou pausada) no ERP? Um ERP sem a rota (de antes
    da M-540) responde que não. Sem resposta na leitura da chave (rede ou tempo), vale a última
    chave vista (Redis, lida a cada 10 min pelo reserva_pedidos_alerta): ligada ou pausada, a
    saída espera; desligada, nenhuma ou sem o Redis, descarta como antes da M-540 (e as outras
    pendências seguem, em vez de esperar como se o ERP estivesse fora do ar)."""
    from app.services import reserva_pedidos_alerta as alerta

    try:
        chave = await alerta.chave_no_erp(erp)
    except httpx.HTTPError as exc:
        chave = await alerta._ultima_chave()
        logger.info("devolucao_erp_chave_pela_ultima_vista", chave=chave, erro=type(exc).__name__)
    return chave in alerta.LIGADA


def _categorias_guardadas(pendentes: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """07/12/2026 (M-596, revisão): {código: Categoria} das entradas guardadas que a levam (mesmo
    as que ainda esperam a hora delas). A criação do z que recebe resposta incerta do Bling deixa
    uma assim (devolution_stock_return._entrada_em_produto_criado); a entrada que chega antes dela
    sem a Categoria cria o z com esta."""
    out: dict[str, dict[str, Any]] = {}
    for campo, op in pendentes.items():
        if campo.split(":")[1] == "entrada" and isinstance(op.get("categoria"), dict):
            out.setdefault(campo.split(":")[0], op["categoria"])
    return out


async def completar_pendentes(sku: str | None = None, avisos: list[str] | None = None) -> int:
    """Faz no ERP o que está guardado; o que falhar fica para a próxima. Devolve quantas operações
    terminaram. M-596 (revisão): `avisos` recebe o aviso da Categoria recusada ao criar o z."""
    from app.redis_client import redis

    feitas = 0
    pendentes = {
        campo: json.loads(valor) for campo, valor in (await redis.hgetall(PENDENTES_KEY)).items()
    }
    guardadas = _categorias_guardadas(pendentes)
    for campo, op in pendentes.items():
        if sku not in (None, campo.split(":")[0]) or op["a_partir_de"] > time.time():
            continue
        try:
            aviso = await _fazer(campo, op, guardadas.get(campo.split(":")[0]))
        except EsperandoReservaError as exc:
            # M-540: fica, e só volta a tentar daqui a 1 h (a quantidade é recalculada).
            agora = time.time()
            op["esperando_reserva"] = op.get("esperando_reserva") or agora
            op["a_partir_de"] = agora + ESPERA_RESERVA
            logger.info("devolucao_erp_esperando_reserva", operacao=campo, resposta=str(exc))
            try:
                await redis.hset(PENDENTES_KEY, campo, json.dumps(op))
            except RedisError as erro:  # fica como estava: tenta de novo na próxima volta
                logger.warning("devolucao_erp_pendente", operacao=campo, error=str(erro))
            continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("devolucao_erp_pendente", operacao=campo, error=str(exc))
            if isinstance(exc, httpx.TransportError):
                break  # ERP fora do ar: as outras também esperam
            continue
        await redis.hdel(PENDENTES_KEY, campo)
        feitas += 1
        if aviso and avisos is not None:
            avisos.append(aviso)
    return feitas


async def esperando_reserva() -> int:
    """M-540: quantos estornos de devolução esperam a reserva pelos pedidos sair (aviso das
    08:15). Sem o Redis, 0."""
    from app.redis_client import redis

    try:
        valores = (await redis.hgetall(PENDENTES_KEY)).values()
    except RedisError:
        return 0
    n = 0
    for valor in valores:
        try:
            n += bool(json.loads(valor).get("esperando_reserva"))
        except (ValueError, AttributeError):
            continue
    return n


async def _lancar(sku: str | None, tipo: str, espera: float = 0, **op: Any) -> str | None:
    """Guarda a operação e tenta na hora. Devolve o aviso da Categoria recusada (M-596)."""
    from app.redis_client import redis

    # Com o ERP respondendo no lugar do Bling, lançar aqui dobraria. O ":" separa o campo guardado.
    sku = (sku or "").strip()
    if get_settings().bling_api_base or not sku or ":" in sku:
        return None
    if not _Z_DA_DEVOLUCAO.fullmatch(sku) and espera:
        # 10/12/2026: no código normal não há a régua do saldo do Bling para dizer, depois, se a
        # entrada incerta entrou: não lança (a pessoa confere no extrato; repetindo, entra).
        logger.warning("devolucao_erp_incerta_sem_lancar", sku=sku, tipo=tipo)
        return None
    sku = sku.lower()
    campo = f"{sku}:{tipo}:{uuid4().hex}"
    op["a_partir_de"] = time.time() + espera
    avisos: list[str] = []
    try:
        try:
            await redis.hset(PENDENTES_KEY, campo, json.dumps(op))
        except RedisError:  # sem onde guardar: só dá para fazer agora
            avisos.append(await _fazer(campo, op) or "")
        else:
            await completar_pendentes(sku, avisos)
    except Exception as exc:  # noqa: BLE001
        logger.error("devolucao_erp_falhou", sku=sku, tipo=tipo, error=str(exc))
    return " ".join(a for a in avisos if a) or None


async def entrada(
    sku: str | None,
    quantidade: int,
    observacao: str,
    custo: float | None = None,
    espera: float = 0,
    categoria: dict[str, Any] | None = None,
) -> str | None:
    """A entrada de `quantidade` no Bling, num código z, entra também no ERP (cria o produto, se
    faltar). `espera` (segundos) = não se sabe se o Bling gravou: o saldo dele diz depois. Outro
    código (10/12/2026): entra a quantidade inteira, no código que o ERP já tem; com `espera`, não
    lança. Nunca levanta. M-596: `categoria` ({"id", "nome"}) = a Categoria com que
    o código que a Devolução acabou de criar nasce no ERP; sem ela, vale a de outra entrada
    guardada do mesmo código. Devolve o aviso para a pessoa quando o ERP recusou a Categoria ao
    criar o z agora (None = nada a avisar)."""
    op = {"quantidade": quantidade, "observacao": observacao, "custo": custo}
    if categoria:
        op["categoria"] = categoria
    return await _lancar(sku, "entrada", espera, **op)


async def saida(sku: str | None, quantidade: int, observacao: str) -> None:
    """O estorno de uma `entrada`. Nunca levanta."""
    await _lancar(sku, "saida", quantidade=quantidade, observacao=observacao)
