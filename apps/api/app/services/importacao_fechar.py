"""Compras › Fechar lote (M-739, 10/12/2026): o lote fechado lança a Entrada só no Estoque do
DaVinci, dividida entre os armazéns escolhidos para cada produto. Nada sai do DaVinci.

A rota (routers/importacao.py) confere e grava; aqui ficam as regras:

- `armazens`: a lista Cadastros › Tag de envio, A–Z, com o ponto;
- `previa`: o que a janela "Fechar lote AG001" mostra (itens com quantidade, armazéns, o que já
  foi lançado);
- `conferir` (PURA): um problema = `RecusaError` 400 e nada é gravado;
- `gravar_divisao`: troca as partes ainda não lançadas pelas novas (a lançada fica como está);
- `lancar`: cada parte > 0 ainda não lançada vira UMA Entrada no Estoque (a rota gêmea
  POST /api/erp-local/estoque/entradas, com a chave lote+item+armazém: repetir não lança em
  dobro). O produto é o código da linha sem o armazém do fim; o armazém que o produto ainda não
  tem é aberto pelo próprio Estoque (M-741). Quem diz se a Entrada entra, e com que código, é o
  Estoque (`conferir_no_estoque`, só leitura): a mala e o eletro não levam o armazém no código e
  só entram no .cd. Conta como lançada a Entrada que já existe à mão no
  mesmo produto e armazém, com a mesma quantidade e a observação "Lote AG001" (ou começando por
  "Lote AG001 "). Uma parte que falha fica com o motivo e as outras seguem.

Sem custo: a Entrada não leva custo e o custo do produto não muda.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import ImportLote, ImportLoteDivisao, ImportLoteItem, ImportProduct, User
from app.services import importacao_estoque
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

logger = structlog.get_logger()

PENDENTE, LANCADA, ERRO = "pendente", "lancada", "erro"
# O começo da chave de retomada das Entradas lançadas daqui (no Estoque: "estoque:lote-…").
PREFIXO_CHAVE = "lote-"
MSG_ANTES = "Lote fechado antes da mudança; lance pelo Estoque."
MSG_FORA = "O Estoque não respondeu. Tente de novo."

# Só os testes trocam: a ponte para o Estoque sem rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class RecusaError(Exception):
    """Um problema do pedido: nada foi gravado."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class Item:
    """Um item do lote como o Fechar lote o vê: `codigo` = o código da linha sem o armazém."""

    id: UUID
    codigo: str
    quantidade: int


@dataclass(frozen=True)
class Parte:
    item_id: UUID
    armazem: str
    quantidade: int


async def armazens(session: AsyncSession) -> list[str]:
    """Cadastros › Tag de envio, A–Z, com o ponto (".cd", ".ci"…)."""
    return sorted(await tags_de_envio(session))


def sem_armazem(codigo: str | None, tags: Sequence[str]) -> str:
    """O código da linha sem o fim que é armazém (só os de Cadastros › Tag de envio): dg090.pi →
    dg090; b057.24 fica b057.24 (o .24 é tamanho)."""
    texto = str(codigo or "").strip()
    tag = tag_do_sku(texto, list(tags))
    return texto[: -len(tag)] if tag else texto


async def itens_do_lote(session: AsyncSession, lote_id: UUID, tags: Sequence[str]) -> list[Item]:
    """Os itens do lote para a divisão. O item que o lançamento de antes já lançou (lote fechado
    antes da M-739 e reaberto: `bling_stock_pushed_at`) entra com 0 — não é lançado de novo."""
    linhas = (
        await session.execute(
            select(
                ImportLoteItem.id,
                ImportProduct.sku,
                ImportLoteItem.quantidade,
                ImportLoteItem.bling_stock_pushed_at,
            )
            .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
            .where(ImportLoteItem.lote_id == lote_id)
            .order_by(ImportProduct.sku, ImportLoteItem.id)
        )
    ).all()
    return [
        Item(i, sem_armazem(sku, tags), 0 if antes is not None else int(q or 0))
        for i, sku, q, antes in linhas
    ]


async def divisao_do_lote(session: AsyncSession, lote_id: UUID) -> list[ImportLoteDivisao]:
    return list(
        (
            await session.execute(
                select(ImportLoteDivisao)
                .where(ImportLoteDivisao.lote_id == lote_id)
                .order_by(ImportLoteDivisao.armazem, ImportLoteDivisao.id)
            )
        )
        .scalars()
        .all()
    )


# --------------------------------------------------------------- a janela


async def previa(session: AsyncSession, lote: ImportLote) -> dict[str, Any]:
    """O que a janela mostra: os itens com quantidade > 0 (Descrição, Cor e Código como a grade
    da Compras, M-673), os armazéns e as partes já lançadas (que o fechar de novo não muda)."""
    tags = await tags_de_envio(session)
    vista = await importacao_estoque.vista_do_estoque(session)
    linhas = (
        await session.execute(
            select(ImportLoteItem, ImportProduct)
            .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
            .where(ImportLoteItem.lote_id == lote.id, ImportLoteItem.quantidade > 0)
            .order_by(ImportProduct.sku, ImportLoteItem.id)
        )
    ).all()
    itens = []
    # Lançados pelo lançamento de antes (lote fechado antes da M-739 e reaberto): ficam fora.
    antes = sum(1 for item, _ in linhas if item.bling_stock_pushed_at is not None)
    for item, produto in linhas:
        if item.bling_stock_pushed_at is not None:
            continue
        do_estoque = importacao_estoque.campos_do_estoque(vista, produto.sku, produto.modelo_bling)
        cadastro = importacao_estoque.campos_do_cadastro(vista, do_estoque["codigo_estoque"])
        cor = cadastro["cor_cadastro"]
        itens.append(
            {
                "item_id": str(item.id),
                "descricao": cadastro["descricao"]
                or do_estoque["nome_estoque"]
                or produto.modelo_bling
                or "",
                "cor": cor if cor is not None else (do_estoque["cor"] or produto.cor or ""),
                "codigo": sem_armazem(produto.sku, tags),
                "quantidade": int(item.quantidade or 0),
            }
        )
    lancadas = [
        {"item_id": str(d.item_id), "armazem": d.armazem, "quantidade": d.quantidade}
        for d in await divisao_do_lote(session, lote.id)
        if d.situacao == LANCADA
    ]
    return {
        "lote_id": str(lote.id),
        "nome": lote.nome,
        "categoria": lote.categoria,
        "fechamento": lote.fechamento.isoformat() if lote.fechamento else None,
        "armazens": sorted(tags),
        "itens": itens,
        "lancadas": lancadas,
        "lancados_antes": antes,
    }


# --------------------------------------------------------------- conferir (pura)


def _inteiro(valor: Any) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor


def conferir(
    fechado: bool,
    itens: Sequence[Item],
    tags: Sequence[str],
    divisao: Any,
    lancadas: Sequence[Parte] = (),
) -> list[Parte]:
    """As partes pedidas, conferidas. Um problema = RecusaError (400) e nada é gravado."""
    if fechado:
        raise RecusaError("lote_fechado", "Lote já fechado.")
    if not isinstance(divisao, list):
        raise RecusaError("divisao", "Informe a divisão entre os armazéns.")
    por_id = {str(i.id): i for i in itens}
    aceitos = {str(t).strip().lower() for t in tags}
    partes: dict[tuple[UUID, str], Parte] = {}
    for bruto in divisao:
        if not isinstance(bruto, dict):
            raise RecusaError("divisao", "Informe a divisão entre os armazéns.")
        armazem = str(bruto.get("armazem") or "").strip().lower()
        if armazem not in aceitos:
            raise RecusaError("armazem", f"O armazém {armazem or '(vazio)'} não existe.")
        item = por_id.get(str(bruto.get("item_id") or "").strip().lower())
        if item is None:
            raise RecusaError("item", "Item fora do lote.")
        if (item.id, armazem) in partes:
            raise RecusaError("repetido", f"O {item.codigo} está duas vezes no {armazem}.")
        quantidade = _inteiro(bruto.get("quantidade"))
        if quantidade is None or quantidade < 0:
            raise RecusaError("quantidade", f"Quantidade inválida no {item.codigo}.")
        if quantidade > 0 and item.quantidade <= 0:
            raise RecusaError("sem_pecas", f"O {item.codigo} não tem peças neste lote.")
        partes[(item.id, armazem)] = Parte(item.id, armazem, quantidade)
    for item in itens:
        soma = sum(p.quantidade for p in partes.values() if p.item_id == item.id)
        if soma != max(item.quantidade, 0):
            raise RecusaError(
                "soma", f"A soma do {item.codigo} dá {soma}; o lote tem {max(item.quantidade, 0)}."
            )
    codigo_de = {i.id: i.codigo for i in itens}
    for feita in lancadas:
        if feita.item_id not in codigo_de:
            continue
        nova = partes.get((feita.item_id, feita.armazem))
        if nova is None or nova.quantidade != feita.quantidade:
            raise RecusaError(
                "ja_lancado",
                f"Este lote já lançou {feita.quantidade} do {codigo_de[feita.item_id]} no "
                f"{feita.armazem}; acerte pelo Estoque.",
            )
    return [p for p in partes.values() if p.quantidade > 0]


async def gravar_divisao(session: AsyncSession, lote_id: UUID, partes: Sequence[Parte]) -> None:
    """A divisão do lote: as partes lançadas ficam como estão (conferir já garantiu que são as
    mesmas); as outras saem e entram as novas, 'pendente'."""
    feitas = {
        (d.item_id, d.armazem)
        for d in await divisao_do_lote(session, lote_id)
        if d.situacao == LANCADA
    }
    await session.execute(
        delete(ImportLoteDivisao).where(
            ImportLoteDivisao.lote_id == lote_id, ImportLoteDivisao.situacao != LANCADA
        )
    )
    for parte in partes:
        if (parte.item_id, parte.armazem) in feitas:
            continue
        session.add(
            ImportLoteDivisao(
                lote_id=lote_id,
                item_id=parte.item_id,
                armazem=parte.armazem,
                quantidade=parte.quantidade,
                situacao=PENDENTE,
            )
        )
    await session.flush()


# --------------------------------------------------------------- lançar


def chave_da_parte(lote_id: UUID, item_id: UUID, armazem: str) -> str:
    return f"{PREFIXO_CHAVE}{lote_id}-{item_id}-{armazem}"


def _erp(user: User) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=20,
        transport=_TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": user.email or str(user.id),
        },
    )


def _motivo(r: httpx.Response) -> str:
    try:
        dados = r.json()
    except ValueError:
        dados = None
    if isinstance(dados, dict):
        detalhe = dados.get("detail") if isinstance(dados.get("detail"), dict) else dados
        texto = str(detalhe.get("message") or "").strip()
        if texto:
            return texto[:500]
    return f"O Estoque recusou ({r.status_code})."


def _a_mao(entradas: Any, tags: Sequence[str]) -> list[dict[str, Any]]:
    """As Entradas com a observação do lote feitas à mão (as lançadas daqui têm a nossa chave):
    produto sem o armazém, armazém ("" = sem armazém no código), quantidade e número."""
    saida = []
    for e in entradas if isinstance(entradas, list) else []:
        if not isinstance(e, dict) or str(e.get("chave") or "").startswith(
            f"estoque:{PREFIXO_CHAVE}"
        ):
            continue
        codigo = str(e.get("codigo") or e.get("sku") or "")
        saida.append(
            {
                "produto": sem_armazem(codigo, tags).lower(),
                "armazem": str(e.get("armazem") or "") or (tag_do_sku(codigo, list(tags)) or ""),
                "quantidade": e.get("quantidade"),
                "numero": str(e.get("numero") or ""),
            }
        )
    return saida


async def _conferir_codigos(
    erp: httpx.AsyncClient, codigos: Sequence[str]
) -> dict[str, dict[str, Any]] | None:
    """O que o Estoque diz de cada código (produto + armazém): {codigo: {lancar, abre, erro}}.
    None = o Estoque não respondeu."""
    try:
        r = await erp.post(
            "/api/erp-local/estoque/entradas/conferir", json={"codigos": list(codigos)}
        )
        if r.status_code >= 400:
            logger.warning("importacao_fechar_conferir_recusado", status=r.status_code)
            return None
        linhas = r.json().get("linhas")
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        logger.warning("importacao_fechar_erp_fora", erro=str(exc)[:200])
        return None
    if not isinstance(linhas, list):
        return None
    return {str(x.get("codigo")): x for x in linhas if isinstance(x, dict)}


async def conferir_no_estoque(
    user: User, itens: Sequence[Item], partes: Sequence[Parte], feitas: Sequence[Parte] = ()
) -> None:
    """Antes de gravar: o Estoque diz se cada parte nova entra (o produto existe, não é kit, não
    está inativo, a mala e o eletro só no .cd). Um problema = RecusaError 400; o Estoque sem
    responder também (o lote fica aberto)."""
    codigo_de = {i.id: i.codigo for i in itens}
    ja = {(p.item_id, p.armazem) for p in feitas}
    novas = [p for p in partes if (p.item_id, p.armazem) not in ja]
    if not novas:
        return
    async with _erp(user) as erp:
        respostas = await _conferir_codigos(
            erp, sorted({codigo_de[p.item_id] + p.armazem for p in novas})
        )
    if respostas is None:
        raise RecusaError("estoque_fora", MSG_FORA)
    for parte in novas:
        dito = respostas.get(codigo_de[parte.item_id] + parte.armazem) or {}
        if dito.get("erro") or not dito.get("lancar"):
            motivo = str(dito.get("erro") or "O Estoque não aceitou.").strip()
            raise RecusaError("estoque", f"{codigo_de[parte.item_id]} no {parte.armazem}: {motivo}")


async def lancar(session: AsyncSession, lote: ImportLote, user: User) -> list[dict[str, str]]:
    """Lança as partes > 0 ainda não lançadas do lote. Devolve as que falharam
    ([{codigo, armazem, motivo}]). Grava parte por parte: o que entrou no Estoque fica marcado
    mesmo se a seguinte falhar."""
    tags = await tags_de_envio(session)
    linhas = (
        await session.execute(
            select(ImportLoteDivisao, ImportProduct.sku)
            .join(ImportLoteItem, ImportLoteItem.id == ImportLoteDivisao.item_id)
            .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
            .where(ImportLoteDivisao.lote_id == lote.id, ImportLoteDivisao.quantidade > 0)
            .order_by(ImportProduct.sku, ImportLoteDivisao.armazem, ImportLoteDivisao.id)
        )
    ).all()
    usados = {d.entrada for d, _ in linhas if d.situacao == LANCADA and d.entrada}
    a_lancar = [(d, sem_armazem(sku, tags)) for d, sku in linhas if d.situacao != LANCADA]
    if not a_lancar:
        return []
    observacao = f"Lote {lote.nome}"
    falhas: list[dict[str, str]] = []
    async with _erp(user) as erp:
        ditos = await _conferir_codigos(erp, sorted({p + d.armazem for d, p in a_lancar}))
        fora = ditos is None
        feitas_a_mao: list[dict[str, Any]] = []
        if not fora:
            try:
                r = await erp.get(
                    "/api/erp-local/estoque/entradas", params={"observacao": observacao}
                )
                if r.status_code >= 400:
                    fora = True
                else:
                    feitas_a_mao = _a_mao(r.json().get("entradas"), tags)
            except (httpx.HTTPError, ValueError, AttributeError) as exc:
                logger.warning("importacao_fechar_erp_fora", lote=lote.nome, erro=str(exc)[:200])
                fora = True
        for parte, produto in a_lancar:
            motivo: str | None = None
            entrada: str | None = None
            dito = (ditos or {}).get(produto + parte.armazem) or {}
            # O código que o Estoque manda lançar: dg090.sp, ou b057.24 (mala no .cd, sem armazém).
            alvo = str(dito.get("lancar") or "")
            if fora:
                motivo = MSG_FORA
            elif dito.get("erro") or not alvo:
                motivo = str(dito.get("erro") or "O Estoque não aceitou.")[:500]
            else:
                onde = (sem_armazem(alvo, tags).lower(), tag_do_sku(alvo, list(tags)) or "")
                achada = next(
                    (
                        e
                        for e in feitas_a_mao
                        if e["numero"] not in usados
                        and (e["produto"], e["armazem"]) == onde
                        and e["quantidade"] == parte.quantidade
                    ),
                    None,
                )
                if achada is not None:
                    entrada = achada["numero"]
                else:
                    try:
                        r = await erp.post(
                            "/api/erp-local/estoque/entradas",
                            json={
                                "sku": alvo,
                                "quantidade": parte.quantidade,
                                "observacao": observacao,
                            },
                            headers={
                                "Idempotency-Key": chave_da_parte(
                                    lote.id, parte.item_id, parte.armazem
                                )
                            },
                        )
                    except httpx.HTTPError as exc:
                        logger.warning(
                            "importacao_fechar_erp_fora", lote=lote.nome, erro=str(exc)[:200]
                        )
                        fora, motivo = True, MSG_FORA
                    else:
                        if r.status_code >= 500:
                            motivo = MSG_FORA
                        elif r.status_code >= 400:
                            motivo = _motivo(r)
                        else:
                            try:
                                entrada = str(r.json().get("numero") or "")
                            except (ValueError, AttributeError):
                                entrada = ""
            if motivo is None:
                parte.situacao, parte.erro = LANCADA, None
                parte.entrada = entrada or None
                parte.lancado_em = datetime.now(UTC)
                if entrada:
                    usados.add(entrada)
            else:
                parte.situacao, parte.erro = ERRO, motivo
                falhas.append({"codigo": produto, "armazem": parte.armazem, "motivo": motivo})
            await session.commit()
    logger.info(
        "importacao_fechar_lancado",
        lote=lote.nome,
        partes=len(a_lancar),
        falhas=len(falhas),
    )
    return falhas


async def falhas_do_lote(session: AsyncSession, lote_id: UUID) -> list[dict[str, str]]:
    """As partes com erro do lote, como a resposta do fechar diz: produto, armazém e motivo."""
    tags = await tags_de_envio(session)
    linhas = (
        await session.execute(
            select(ImportLoteDivisao, ImportProduct.sku)
            .join(ImportLoteItem, ImportLoteItem.id == ImportLoteDivisao.item_id)
            .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
            .where(ImportLoteDivisao.lote_id == lote_id, ImportLoteDivisao.situacao == ERRO)
            .order_by(ImportProduct.sku, ImportLoteDivisao.armazem)
        )
    ).all()
    return [
        {"codigo": sem_armazem(sku, tags), "armazem": d.armazem, "motivo": d.erro or ""}
        for d, sku in linhas
    ]
