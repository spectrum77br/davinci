"""Estoque › Anúncios (M-709, 10/12/2026): o Flex das contas e dos anúncios, guardado no ERP.

Quem sabe o Flex é o DaVinci:
  * o armazém da coluna Flex de Cadastros › Contas (store_info_flex.flex_tag_id, M-357) de cada
    conta, ligada à integração pela regra do robô do Flex (flex_tag_conta.integracao_das_contas: a
    integração da conta ou, sem ela, a de mesmo nome). Duas contas na mesma integração com armazéns
    diferentes: nenhum (o robô também não mexe nelas). Conta com "—": nenhum;
  * o Flex que o robô do Flex leu em cada anúncio na loja (flex_anuncio_estado.observado), só das
    contas com armazém;
  * a Tag de envio do cadastro dos códigos sem tag (produto_regras.tag_envio_id, M-463: b061.20 →
    .cd), para achar o produto no armazém da conta.

O serviço do ERP não lê o banco do DaVinci; só o robô (erp_worker, ERP_READ_TRANSPORT=local) lê,
como as tags de envio (tags_envio.py) e os lotes da Compras (lotes_abertos.py): numa sessão só de
leitura, e guarda aqui a última leitura com a hora. Leitura que falha ou vem estranha não apaga a
anterior e nunca para a rodada. Só para mostrar na tela: nada aqui decide nem envia Flex.
"""

import json
import logging
import sqlite3
from uuid import UUID

from app.erp_local.core import dumps

log = logging.getLogger("erp.anuncios_flex")

TABLE = (
    "CREATE TABLE IF NOT EXISTS anuncios_flex (id INTEGER PRIMARY KEY CHECK(id=1),"
    " dados TEXT NOT NULL, lida_em TEXT NOT NULL)"
)
LIGADO, DESLIGADO = "ligado", "desligado"
# Como a tela escreve o Flex (a dica "Hoje na loja: Ativado").
ATIVADO, DESATIVADO = "Ativado", "Desativado"
NA_LOJA = {LIGADO: ATIVADO, DESLIGADO: DESATIVADO}


async def _contas(session):
    """{integração: armazém} das contas do ML e da Shopee não arquivadas com a coluna Flex
    preenchida; integração com contas de armazéns diferentes (ou um "—"): fora."""
    from sqlalchemy import select

    from app.models import StoreInfo
    from app.services import flex_tag_conta, store_info_flex

    lojas = await session.execute(
        select(StoreInfo.id, StoreInfo.platform).where(StoreInfo.archived_at.is_(None))
    )
    ids = [s.id for s in lojas.all() if store_info_flex.plataforma_flex(s.platform)]
    if not ids:
        return {}
    tags = await store_info_flex.tags_das_contas(session, ids) or {}
    por_integracao = {}
    for loja, iid in (await flex_tag_conta.integracao_das_contas(session, ids)).items():
        tag = (tags.get(loja) or "").strip().lower()
        por_integracao.setdefault(str(iid), set()).add(tag if tag.startswith(".") else None)
    return {
        iid: next(iter(achadas))
        for iid, achadas in sorted(por_integracao.items())
        if len(achadas) == 1 and None not in achadas
    }


async def _estados(session, contas):
    """O Flex que o robô do Flex leu de cada anúncio destas contas (flex_anuncio_estado: o estado
    que hoje só a sub-aba Anúncios Flex mostra). As leituras do modo Observar da M-365
    (flex_tag_leitura) ficam de fora, como no exemplo do pedido (kfa MLB5613631241: sem leitura)."""
    from sqlalchemy import select

    from app.models import FlexAnuncioEstado

    e = FlexAnuncioEstado
    linhas = await session.execute(
        select(e.integration_id, e.external_id, e.observado)
        .where(
            e.integration_id.in_([UUID(i) for i in contas]),
            e.observado.in_((LIGADO, DESLIGADO)),
        )
        .order_by(e.integration_id, e.external_id)
    )
    anuncios = {}
    for iid, ext, observado in linhas.all():
        anuncios.setdefault(str(iid), {LIGADO: [], DESLIGADO: []})[observado].append(ext)
    return anuncios


async def _tags_produto(session):
    """{código sem tag: a Tag de envio do cadastro dele} (M-463, produto_regras.tag_envio_id)."""
    from sqlalchemy import select

    from app.models import ProdutoCadastro, ProdutoRegra

    linhas = await session.execute(
        select(ProdutoRegra.sku_base, ProdutoCadastro.nome).join(
            ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.tag_envio_id
        )
    )
    return {sku: (nome or "").strip().lower() for sku, nome in linhas.all() if (nome or "").strip()}


async def ler(session):
    """A leitura, na sessão de quem chama (só SELECT): {"contas": {integração: armazém},
    "anuncios": {integração: {"ligado": [anúncio…], "desligado": [anúncio…]}},
    "tags_produto": {código: armazém}}."""
    contas = await _contas(session)
    anuncios = await _estados(session, contas) if contas else {}
    return {"contas": contas, "anuncios": anuncios, "tags_produto": await _tags_produto(session)}


def ler_davinci():
    """No servidor: `ler` pela configuração do DaVinci, numa transação só de leitura (o mesmo
    caminho da cópia, reference.LocalReference)."""
    import asyncio

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                connection = await session.connection()
                await connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                await connection.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
                dados = await ler(session)
                await session.rollback()
                return dados
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _texto(valor):
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError("flex: texto vazio")
    return valor.strip()


def conferir(dados):
    """A leitura, conferida e arrumada; formato estranho = ValueError (fica a anterior)."""
    if not isinstance(dados, dict):
        raise ValueError("flex: resposta não é objeto")
    contas, anuncios, tags = (dados.get(k) for k in ("contas", "anuncios", "tags_produto"))
    if not all(isinstance(x, dict) for x in (contas, anuncios, tags)):
        raise ValueError("flex: partes fora do formato")
    limpas = {}
    for iid, tag in contas.items():
        tag = _texto(tag).lower()
        if not tag.startswith("."):
            raise ValueError("flex: armazém sem ponto")
        limpas[_texto(iid)] = tag
    lidos = {}
    for iid, estados in anuncios.items():
        if not isinstance(estados, dict) or set(estados) - {LIGADO, DESLIGADO}:
            raise ValueError("flex: estados fora do formato")
        lidos[_texto(iid)] = {
            k: sorted({_texto(e) for e in estados.get(k) or []}) for k in (LIGADO, DESLIGADO)
        }
    return {
        "contas": limpas,
        "anuncios": lidos,
        "tags_produto": {_texto(s).lower(): _texto(t).lower() for s, t in tags.items()},
    }


def guardar(erp, dados):
    with erp.connection() as db:
        db.execute(TABLE)
        db.execute("INSERT OR REPLACE INTO anuncios_flex VALUES (1,?,?)", (dumps(dados), erp.now()))


def atualizar(erp, reader=None):
    """Lê o Flex no DaVinci (só leitura) e guarda, com a hora. Sem resposta ou com resposta
    estranha, fica a última leitura; nunca para a rodada do robô."""
    try:
        dados = conferir((reader or ler_davinci)())
        guardar(erp, dados)
        return {
            "contas": len(dados["contas"]),
            "anuncios": sum(len(e[LIGADO]) + len(e[DESLIGADO]) for e in dados["anuncios"].values()),
        }
    except Exception as error:  # noqa: BLE001 - a rodada segue, com a última leitura
        log.warning("Flex dos anúncios não lido: %s", type(error).__name__)
        return None


def lida_em(db):
    """A hora da última leitura guardada (None = o robô nunca leu): muda a cada leitura."""
    try:
        row = db.execute("SELECT lida_em FROM anuncios_flex WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def lida(db):
    """A última leitura, pronta para a tela: {"contas": {integração: armazém}, "anuncios":
    {(integração, anúncio): "Ativado" | "Desativado"}, "tags_produto": {código: armazém},
    "lida_em"}. Sem leitura (ou ilegível): tudo vazio, `lida_em` None."""
    vazia = {"contas": {}, "anuncios": {}, "tags_produto": {}, "lida_em": None}
    try:
        row = db.execute("SELECT dados,lida_em FROM anuncios_flex WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return vazia
    if not row:
        return vazia
    try:
        dados = conferir(json.loads(row[0]))
    except (TypeError, ValueError):
        return vazia
    anuncios = {}
    for iid, estados in dados["anuncios"].items():
        for estado in (LIGADO, DESLIGADO):
            for ext in estados[estado]:
                anuncios[(iid, ext)] = NA_LOJA[estado]
    return {
        "contas": dados["contas"],
        "anuncios": anuncios,
        "tags_produto": dados["tags_produto"],
        "lida_em": row[1],
    }
