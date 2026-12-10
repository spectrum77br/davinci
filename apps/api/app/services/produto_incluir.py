"""Estoque › Incluir › Novo produto (M-741, servidor, 10/12/2026) — só administrador.

Pedido do dono (09/12): "Deixa uma opção apenas para incluir um produto. Os kits são criados de
forma automática depois que o produto é criado. Ao criar um produto, o sistema deve obrigar a
preencher os campos obrigatórios." Em 10/12, com o Estoque sem o armazém no código do produto, ele
escolheu "b) Na 1ª Entrada": o produto nasce só pelo número (dg200), sem armazém; a 1ª Entrada ou
o Transferir num armazém é que o abre (erp_local/produto_novo.py). O Copiar produto saiu.

O produto novo NÃO vai ao Bling (que só é consultado): nasce no Estoque (o ERP) e no cadastro do
DaVinci, e mais nada.

  POST /api/produtos-incluir/previa  {sku, kind?}  só o código e o Formato: as peças do Composto
                                     e o Custo somado; nenhum obrigatório é pedido
  POST /api/produtos-incluir         o cadastro inteiro (Idempotency-Key): confere tudo antes; um
                                     problema, nada criado

O corpo é um só, plano: `sku`, `kind` ("simple" | "kit"), `name`, `cost_price`, `category` (o nome
da Categoria), `condicao_id`, os campos da ficha do Estoque (`DETALHES`) e os do cadastro do
DaVinci (`REGRAS`, os mesmos do PUT /api/produto-regras). Situação, Compras e Vendas não se
escolhem: o produto nasce Ativo, Compras Não, Vendas Sim.

Os 11 obrigatórios (M-595), na ordem do cadastro: Descrição, Cor, Formato, Código (SKU), Centro de
custo, Categoria, Categoria de venda, Condição, Custo, NCM e DUIMP padrão. O centro Insumos não
pede Categoria de venda nem DUIMP; o Composto não pede NCM nem DUIMP (M-600) e o Custo dele é a
soma das peças.

O que grava, em ordem (cada passo pode repetir sem duplicar; a mesma chave da tela continua de
onde parou):
  1. o cadastro do DaVinci do número (`produto_regras`, pelo mesmo caminho do PUT da ficha; mala e
     eletro Simples ganham a Tag de envio .cd);
  2. o produto no Estoque, com os kits, numa gravação só (POST /api/erp-local/estoque/incluir, a
     chave da tela): UMA linha por produto, sem armazém, saldo zero;
  3. o cadastro do DaVinci de cada kit: Cor, Centro de custo, Categoria de venda e Condição do
     celular.

Os kits: só o Simples do centro Celular com a Categoria Celular, fora a Categoria de venda avulso
e salvado, ganha um kit por Composição do centro em Cadastros › Estoque composição, lida na hora
(dg200 + "+a001" = dg200+a001). A Descrição do kit é a do celular + o "Texto na descrição" da
composição (`produto_composicao_textos`, migration 0603), a Categoria é a "<Categoria> Kit" do
centro e o Custo é a soma das peças.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
import structlog
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    CentroCusto,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoComposicaoTexto,
    Segment,
    User,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_COMPOSICAO,
    CHAVE_CONDICAO,
    CHAVE_COR,
)
from app.services import produto_composicao, produto_ncm
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()

ROTA_ERP = "/api/erp-local/estoque/incluir"
MSG_CONFERIR = "Não consegui conferir agora. Tente de novo."
MSG_SEM_RESPOSTA = "Não deu para confirmar. Tente de novo: nada é criado duas vezes."
MSG_CHAVE = "Chave da tela ausente."
MSG_CUSTO = "Custo maior que 0."
MSG_NCM = "NCM com 8 números."
TAG_SEM_ARMAZEM = ".cd"  # mala e eletro
NOME_MAX = 120

# A ficha do Estoque (os campos do product.update, fora a Situação).
DETALHES = (
    "unit",
    "gtin",
    "gtin_tax",
    "height_cm",
    "width_cm",
    "length_cm",
    "gross_weight_kg",
    "short_description_html",
)
# O cadastro do DaVinci (as chaves do PUT /api/produto-regras). Ficam de fora as que o produto novo
# não escolhe: Compras e Vendas (nasce Compras Não, Vendas Sim), a Prioridade (pede o produto já
# num armazém), a Tag de envio (a do .cd, só mala e eletro) e as da Condição (vem em condicao_id).
REGRAS = (
    "cor_id",
    "centro_custo_id",
    "categoria_venda_id",
    "ncm",
    "duimp_padrao",
    "margem_min",
    "modelo",
    "certificado_id",
    "ean",
    "composicao_id",
    "produto_modelo_id",
    "produto_modelo_fabricante",
    "videos_medidas_url",
    "garantia_meses",
    "origem_fiscal",
)
PROPRIOS = ("sku", "kind", "name", "cost_price", "category", "condicao_id")
CV_SEM_KITS = frozenset({"avulso", "salvado"})
CENTRO_COM_KITS = "celular"
CENTRO_INSUMOS = "insumos"
CENTROS_SEM_ARMAZEM = frozenset({"mala", "eletro"})

# Para os testes trocarem o ERP por um de mentira.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class RecusaError(Exception):
    """Nada foi criado: a frase é a da tela."""

    def __init__(self, code: str, message: str, status: int = 422, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def _chave(nome: Any) -> str:
    return str(nome or "").strip().casefold()


def _vazio(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or v == []


def _uuid(v: Any) -> UUID | None:
    try:
        return UUID(str(v).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def _custo(v: Any) -> Decimal | None:
    """100 / 100.5 / "100,00" / "1.234,56" → Decimal; None = não é número."""
    if isinstance(v, bool) or _vazio(v):
        return None
    texto = str(v).strip().replace("R$", "").replace(" ", "")
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        return None
    return valor if valor.is_finite() else None


def limpar(corpo: Any) -> dict[str, Any]:
    """O corpo com os nomes conhecidos; campo de fora é recusado (nada é ignorado em silêncio)."""
    if not isinstance(corpo, dict):
        raise RecusaError("campos", "Os campos do produto vieram errados.")
    sobra = set(corpo) - set(PROPRIOS) - set(DETALHES) - set(REGRAS)
    if sobra:
        raise RecusaError(
            "campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}."
        )
    out = dict(corpo)
    out["sku"] = str(corpo.get("sku") or "").strip().lower()
    out["name"] = re.sub(r"\s+", " ", str(corpo.get("name") or "")).strip()
    out["kind"] = str(corpo.get("kind") or "").strip().lower()
    out["category"] = str(corpo.get("category") or "").strip()
    return out


class _Lido:
    """O que o corpo aponta em Cadastros, lido uma vez."""

    centro: CentroCusto | None = None
    categoria: ProdutoCadastro | None = None
    categoria_venda: Segment | None = None
    custo: Decimal | None = None
    kits: list[dict[str, str]]
    categoria_kit: str | None = None

    def __init__(self) -> None:
        self.kits = []


async def _categoria(session: AsyncSession, nome: str) -> ProdutoCadastro | None:
    return (
        await session.execute(
            select(ProdutoCadastro)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(
                ProdutoCadastroTipo.chave == CHAVE_CATEGORIA,
                func.lower(ProdutoCadastro.nome) == nome.strip().lower(),
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def _kits_do_centro(session: AsyncSession, centro_id: UUID) -> list[dict[str, str]]:
    """As Composições do centro com estrutura, na ordem do nome (Kit 1 … Kit 10), com o texto."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.nome, ProdutoCadastro.estrutura, ProdutoComposicaoTexto.texto)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .outerjoin(
                ProdutoComposicaoTexto,
                ProdutoComposicaoTexto.produto_cadastro_id == ProdutoCadastro.id,
            )
            .where(
                ProdutoCadastroTipo.chave == CHAVE_COMPOSICAO,
                ProdutoCadastro.centro_custo_id == centro_id,
            )
        )
    ).all()
    tags = await tags_de_envio(session)
    out, vistas = [], set()
    for nome, estrutura, texto in sorted(
        linhas, key=lambda r: produto_composicao.ordem_natural(r[0])
    ):
        normal = produto_composicao.normalizar_estrutura(estrutura, tags)
        if normal is None or normal in vistas:
            continue  # sem estrutura não vira kit; estrutura repetida vale a primeira
        vistas.add(normal)
        out.append({"nome": nome, "estrutura": normal, "texto": texto or ""})
    return out


async def opcoes(session: AsyncSession) -> dict[str, Any]:
    """O que o cadastro em branco oferece, lido de Cadastros numa leitura só (nada de produto
    nenhum): as cores, as condições e, de cada centro de custo, as Categorias dele, as Categorias
    de venda ativas da tabela de contas dele e o que ele dispensa (Insumos: Categoria de venda e
    DUIMP padrão)."""
    linhas = (
        await session.execute(
            select(
                ProdutoCadastroTipo.chave,
                ProdutoCadastro.id,
                ProdutoCadastro.nome,
                ProdutoCadastro.centro_custo_id,
            )
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave.in_((CHAVE_COR, CHAVE_CONDICAO, CHAVE_CATEGORIA)))
        )
    ).all()
    por_nome = sorted(linhas, key=lambda r: produto_composicao.ordem_natural(r.nome))
    centros = (await session.execute(select(CentroCusto))).scalars().all()
    raizes = [c.segment_id for c in centros if c.segment_id is not None]
    vendas = (
        (
            await session.execute(
                select(Segment)
                .where(Segment.parent_id.in_(raizes), Segment.active.is_(True))
                .order_by(Segment.sort_order, Segment.name)
            )
        )
        .scalars()
        .all()
        if raizes
        else []
    )
    saida_centros = []
    for centro in sorted(centros, key=lambda c: produto_composicao.ordem_natural(c.nome)):
        insumos = _chave(centro.nome) == CENTRO_INSUMOS
        saida_centros.append(
            {
                "id": str(centro.id),
                "nome": centro.nome,
                "pede_categoria_venda": not insumos,
                "pede_duimp": not insumos,
                "categorias": [
                    r.nome
                    for r in por_nome
                    if r.chave == CHAVE_CATEGORIA and r.centro_custo_id == centro.id
                ],
                "categorias_venda": [
                    {"id": str(v.id), "nome": v.name}
                    for v in vendas
                    if v.parent_id == centro.segment_id
                ],
            }
        )

    def _lista(chave: str) -> list[dict[str, str]]:
        return [{"id": str(r.id), "nome": r.nome} for r in por_nome if r.chave == chave]

    return {
        "cores": _lista(CHAVE_COR),
        "condicoes": _lista(CHAVE_CONDICAO),
        "centros": saida_centros,
    }


async def conferir(session: AsyncSession, corpo: dict[str, Any]) -> _Lido:
    """Os obrigatórios e o que o corpo aponta em Cadastros. Só lê; `RecusaError` com a frase."""
    lido = _Lido()
    kind = corpo["kind"]
    composto = kind == "kit"
    centro_id = _uuid(corpo.get("centro_custo_id"))
    lido.centro = await session.get(CentroCusto, centro_id) if centro_id else None
    insumos = lido.centro is not None and _chave(lido.centro.nome) == CENTRO_INSUMOS
    lido.custo = _custo(corpo.get("cost_price"))
    pedidos = [
        ("Descrição", not corpo["name"]),
        ("Cor", _vazio(corpo.get("cor_id"))),
        ("Formato", kind not in {"simple", "kit"}),
        ("Código (SKU)", not corpo["sku"]),
        ("Centro de custo", lido.centro is None),
        ("Categoria", not corpo["category"]),
        ("Categoria de venda", not insumos and _vazio(corpo.get("categoria_venda_id"))),
        ("Condição", _vazio(corpo.get("condicao_id"))),
        ("Custo", not composto and _vazio(corpo.get("cost_price"))),
        ("NCM", not composto and _vazio(corpo.get("ncm"))),
        ("DUIMP padrão", not composto and not insumos and _vazio(corpo.get("duimp_padrao"))),
    ]
    faltam = [rotulo for rotulo, falta in pedidos if falta]
    if faltam:
        raise RecusaError("falta", f"Falta preencher: {', '.join(faltam)}.", faltam=faltam)
    if len(corpo["name"]) > NOME_MAX:
        raise RecusaError("nome", f"A Descrição cabe em até {NOME_MAX} letras.")
    if not composto and (lido.custo is None or lido.custo <= 0):
        raise RecusaError("custo", MSG_CUSTO)
    if not _vazio(corpo.get("ncm")):
        try:
            produto_ncm.limpar(corpo["ncm"])
        except produto_ncm.NcmInvalidoError as exc:
            raise RecusaError("ncm", MSG_NCM) from exc
    lido.categoria = await _categoria(session, corpo["category"])
    if lido.categoria is None:
        raise RecusaError("categoria", f"A Categoria {corpo['category']} não está em Cadastros.")
    assert lido.centro is not None
    if lido.categoria.centro_custo_id != lido.centro.id:
        raise RecusaError(
            "categoria",
            f"A Categoria {lido.categoria.nome} não é do centro {lido.centro.nome}.",
        )
    cv_id = _uuid(corpo.get("categoria_venda_id"))
    lido.categoria_venda = await session.get(Segment, cv_id) if cv_id else None
    sem_kits = lido.categoria_venda is not None and (
        {_chave(lido.categoria_venda.name), _chave(lido.categoria_venda.slug)} & CV_SEM_KITS
    )
    if (
        not composto
        and _chave(lido.centro.nome) == CENTRO_COM_KITS
        and _chave(lido.categoria.nome) == CENTRO_COM_KITS
        and not sem_kits
    ):
        lido.kits = await _kits_do_centro(session, lido.centro.id)
        if lido.kits:
            do_kit = await _categoria(session, f"{lido.categoria.nome} Kit")
            if do_kit is None or do_kit.centro_custo_id != lido.centro.id:
                raise RecusaError(
                    "categoria",
                    f"Falta a Categoria {lido.categoria.nome} Kit em Cadastros: "
                    "os kits ficam nela.",
                    409,
                )
            lido.categoria_kit = do_kit.nome
    return lido


def corpo_do_erp(corpo: dict[str, Any], lido: _Lido) -> dict[str, Any]:
    """O comando do Estoque: sempre o mesmo para o mesmo corpo (a chave da tela repete igual)."""
    assert lido.categoria is not None
    out: dict[str, Any] = {
        "sku": corpo["sku"],
        "kind": corpo["kind"],
        "name": corpo["name"],
        "category": lido.categoria.nome,
        "details": {k: corpo[k] for k in DETALHES if k in corpo},
    }
    if corpo["kind"] != "kit":
        assert lido.custo is not None
        out["cost_price"] = format(lido.custo.normalize(), "f")
    if lido.kits:
        out["kits"] = lido.kits
        out["categoria_kit"] = lido.categoria_kit
    return out


def regras_do_numero(corpo: dict[str, Any], lido: _Lido) -> dict[str, Any]:
    assert lido.centro is not None
    out = {k: corpo[k] for k in REGRAS if k in corpo and not _vazio(corpo[k])}
    out["condicao_ids"] = [corpo["condicao_id"]]
    if corpo["kind"] != "kit" and _chave(lido.centro.nome) in CENTROS_SEM_ARMAZEM:
        out["tag_envio"] = TAG_SEM_ARMAZEM
    return out


def regras_do_kit(corpo: dict[str, Any]) -> dict[str, Any]:
    """Cor, Centro de custo, Categoria de venda e Condição do celular; sem EAN, NCM, DUIMP nem
    certificado. Compras Não e Vendas Sim já são o padrão de quem não tem registro."""
    out = {k: corpo[k] for k in ("cor_id", "centro_custo_id", "categoria_venda_id") if k in corpo}
    out["condicao_ids"] = [corpo["condicao_id"]]
    return out


# ---- o Estoque (o ERP)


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


async def _mandar(
    erp: httpx.AsyncClient,
    rota: str,
    corpo: dict[str, Any],
    *,
    chave: str | None = None,
    sem_resposta: RecusaError,
) -> dict[str, Any]:
    try:
        r = await erp.post(rota, json=corpo, headers={"Idempotency-Key": chave} if chave else None)
    except httpx.HTTPError as exc:
        logger.warning("produto_incluir_erp_fora", rota=rota, erro=str(exc)[:200])
        raise sem_resposta from exc
    if r.status_code >= 500:
        logger.warning("produto_incluir_erp_erro", rota=rota, status=r.status_code)
        raise sem_resposta
    try:
        dados = r.json()
    except ValueError as exc:
        raise sem_resposta from exc
    if r.status_code >= 400:
        dados = dados if isinstance(dados, dict) else {}
        raise RecusaError(
            str(dados.get("code") or "recusa"),
            str(dados.get("message") or MSG_CONFERIR),
            r.status_code if r.status_code in (403, 409, 422) else 422,
        )
    return dados


def _nao_conferiu() -> RecusaError:
    return RecusaError("conferir", MSG_CONFERIR, 409)


def _sem_resposta() -> RecusaError:
    return RecusaError("sem_resposta", MSG_SEM_RESPOSTA, 503)


async def previa(user: User, corpo: Any) -> dict[str, Any]:
    """Só o código e o Formato (o Estoque é quem lê): as peças do Composto e o Custo somado."""
    if not isinstance(corpo, dict):
        raise RecusaError("campos", "Informe o código.")
    pedido = {"sku": str(corpo.get("sku") or "").strip().lower()}
    if not _vazio(corpo.get("kind")):
        pedido["kind"] = str(corpo["kind"]).strip().lower()
    async with _erp(user) as erp:
        return await _mandar(erp, f"{ROTA_ERP}/previa", pedido, sem_resposta=_nao_conferiu())


# ---- o cadastro do DaVinci


async def _gravar_regras(
    session: AsyncSession, user: User, codigo: str, regras: dict[str, Any], categoria: str
) -> None:
    """Pelo mesmo caminho do PUT da ficha (as mesmas conferências, o mesmo Histórico). Ele faz o
    commit; repetir com os mesmos valores não grava nada."""
    from app.routers import produto_regras as rota_regras

    try:
        await rota_regras.gravar(codigo, session, user, regras, None, categoria)
    except HTTPException as exc:
        await session.rollback()
        detalhe = exc.detail if isinstance(exc.detail, dict) else {}
        raise RecusaError(
            str(detalhe.get("code") or "cadastro"),
            str(detalhe.get("message") or MSG_CONFERIR),
            409 if exc.status_code == 409 else 422,
        ) from exc


async def criar(session: AsyncSession, user: User, bruto: Any, chave: str) -> dict[str, Any]:
    """POST /api/produtos-incluir. Devolve {sku_abrir, kits: [{nome, sku}]}."""
    corpo = limpar(bruto)
    lido = await conferir(session, corpo)
    comando = corpo_do_erp(corpo, lido)
    assert lido.categoria is not None
    async with _erp(user) as erp:
        feito: dict[str, Any] | None = None
        try:
            await _mandar(
                erp,
                f"{ROTA_ERP}/previa",
                {**comando, "completo": True},
                sem_resposta=_nao_conferiu(),
            )
        except RecusaError as recusa:
            if recusa.code != "existe":
                raise
            # Pode ser este mesmo envio, repetido depois de ter criado: a mesma chave devolve o
            # que ela criou (e o cadastro abaixo se completa); outra chave, a mesma recusa.
            feito = await _mandar(erp, ROTA_ERP, comando, chave=chave, sem_resposta=_sem_resposta())
            if not feito.get("replayed"):  # não acontece: sem a repetição o Estoque recusa igual
                raise
        await _gravar_regras(
            session, user, corpo["sku"], regras_do_numero(corpo, lido), lido.categoria.nome
        )
        if feito is None:
            feito = await _mandar(erp, ROTA_ERP, comando, chave=chave, sem_resposta=_sem_resposta())
    kits = [k for k in feito.get("kits") or [] if isinstance(k, dict) and k.get("sku")]
    for kit in kits:
        await _gravar_regras(
            session, user, kit["sku"], regras_do_kit(corpo), lido.categoria_kit or ""
        )
    logger.info(
        "produto_incluir_criado", sku=feito.get("sku"), kits=len(kits), voltou=feito.get("voltou")
    )
    return {
        "sku_abrir": feito.get("sku_abrir") or corpo["sku"],
        "kits": [{"nome": str(k.get("nome") or ""), "sku": k["sku"]} for k in kits],
    }
