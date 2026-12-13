"""Lixeira dos anúncios: excluir na aba Estoque › Anúncios do ERP, só do DaVinci (M-813).

Pedido M-813 (Harry, 12/12/2026; prévia 150 aprovada pelo dono): caixinhas e "Excluir selecionados"
na aba Anúncios. Excluir tira o anúncio SÓ do DaVinci: não encerra, não pausa e não muda nada na
loja. Ele vai para a lixeira (`anuncios_lixeira`, migration 0630) e pode ser restaurado, voltando
como estava. Enquanto estiver lá, nenhuma leitura da loja nem robô o traz de volta.

A chave é a da linha da aba (`chave_id` do ERP, "conta|plataforma|anúncio|variação"): a do vínculo
e da `listing_variations` (na Shopee sem modelo, a variação "0"). Variação '' = o anúncio sem
variação, ou o anúncio inteiro que só a lista (`listings`) conhece (etapa (a) da M-161).

Excluir uma chave apaga, com cópia em `dados` (para restaurar):
- a linha da `listing_variations` e os vínculos da chave (o morto também: a varredura das 10h
  reviveria um vínculo morto de anúncio que voltou a vender);
- a linha da LISTA (`listings`) quando não sobra nada do anúncio (outra variação ou vínculo): sem
  isso, o robô do Flex vê um anúncio sem vínculo vivo e desliga o Flex dele na loja. Sobrando
  outra variação, a linha fica (a regra do Flex continua vendo o anúncio como hoje).
A marca "desfeito à mão" (`vinculo_desfeito`) não é tocada.

Quem a pessoa vê como "Vinculado" (vínculo vivo de produto não excluído) é recusado com o motivo
"vinculado — desvincule antes" enquanto `EXCLUI_VINCULADO` estiver desligado: com o Estoque de
venda ligado, a loja ficaria parada no último número enviado (pergunta ao dono, 13/12). O vínculo
vivo de produto EXCLUÍDO ("Produto não encontrado" na aba) sai quando a loja já recebeu o zero
(o último envio foi 0, com sucesso): ela fica no zero, como já está.

As barreiras (`Lixeira.tem`, `Lixeira.fora_da_lista`, `sql_fora_da_lixeira`) ficam nos mesmos
pontos que já barram o "desfeito à mão" (M-158) e o inativo apagado (M-465): o coletor das
variações (Atualizar, varredura das 10h, lista da Shopee de 1h30, Vincular), a gravação da
`listings` (Atualizar, lista da Shopee, importação), a promoção da lista para vínculo (23h e 11h,
o relink ao criar ou alterar produto, o fim da importação), o Vincular automático (varredura das
10h) e o Sincronizar anúncio. O vínculo manual recusa a chave na lixeira.

Sem a migration 0630 a lixeira está vazia: as leituras seguem iguais e a exclusão recusa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AnuncioLixeira,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingVariation,
    Product,
    ProductLink,
    User,
)
from app.services.vinculo_manual import _condicao_chave, normalizar_chave

logger = structlog.get_logger()

# M-813 (13/12/2026): o vinculado não sai enquanto o dono não decidir (item 3 de
# perguntas_para_o_eduardo_1312). Ligado (True), sai também: o DaVinci para de mandar estoque e a
# loja fica no último número enviado.
EXCLUI_VINCULADO = False

MOTIVO_VINCULADO = "vinculado — desvincule antes"
MOTIVO_SEM_ZERO = (
    "preso a produto excluído e a loja ainda não recebeu o estoque zero — tente de novo depois do"
    " próximo envio"
)
MOTIVO_EM_USO = "em uso agora por outra rotina — tente de novo"
MOTIVO_SEM_TABELA = "A lixeira ainda não existe no banco: nada foi excluído."
MOTIVO_NAO_ENCONTRADO = "Não encontrado."
MOTIVO_NAO_ESTA = "não está mais na lixeira"
NOTA_JA_NA_LIXEIRA = "já estava na lixeira"
NOTA_JA_RESTAURADO = "já tinha sido restaurado"

# O detalhe de cada item na janela (so_conferir).
DETALHE_VINCULADO = "vinculado"
DETALHE_SEM_VINCULO = "sem vínculo"


def _recusa(status: int, mensagem: str, code: str = "recusado") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": mensagem})


# --------------------------------------------------------------------------- tabela e barreira


async def _tem_tabela(session: AsyncSession) -> bool:
    """A migration 0630 já rodou? Sem ela, nada está na lixeira e as leituras seguem."""
    nome = f'"{get_settings().database_schema}".anuncios_lixeira'
    return (
        await session.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": nome})
    ).scalar_one()


def _plataforma(platform: Any) -> IntegrationPlatform | None:
    try:
        return IntegrationPlatform(getattr(platform, "value", platform))
    except ValueError:
        return None


def _chave(platform: Any, external_id: Any, variation_id: Any) -> tuple[str, str]:
    """(anúncio, variação ou '') como a lixeira guarda: a chave do vínculo (normalizar_chave)."""
    p = _plataforma(platform)
    ext = str(external_id or "").strip()
    var = "" if variation_id is None else str(variation_id).strip()
    if p is None:
        return ext, var
    ext, v = normalizar_chave(p, ext, var or None)
    return ext, v or ""


@dataclass
class Lixeira:
    """Os anúncios na lixeira de UMA conta, lidos uma vez por leitura (como `chaves_desfeitas`)."""

    integration_id: UUID | None = None
    chaves: set[tuple[str, str]] = field(default_factory=set)
    # Os anúncios cuja linha da `listings` saiu junto (não sobrou nada deles).
    inteiros: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.chaves)

    def tem(self, platform: Any, external_id: Any, variation_id: Any = None) -> bool:
        """A chave está na lixeira? (ela, ou o anúncio inteiro: variação '')."""
        if not self.chaves:
            return False
        ext, var = _chave(platform, external_id, variation_id)
        if not ext:
            return False
        return (ext, var) in self.chaves or (ext, "") in self.chaves

    def fora_da_lista(self, platform: Any, external_id: Any, variation_id: Any = None) -> bool:
        """A leitura da LISTA não grava esta linha da `listings`: o anúncio saiu inteiro, ou esta
        variação está na lixeira (as outras do mesmo anúncio gravam a linha normalmente)."""
        if not self.chaves:
            return False
        ext, _ = _chave(platform, external_id, variation_id)
        return ext in self.inteiros or self.tem(platform, external_id, variation_id)


async def lixeira_da_conta(session: AsyncSession, integration_id: UUID) -> Lixeira:
    lixeira = Lixeira(integration_id=integration_id)
    if not await _tem_tabela(session):
        return lixeira
    rows = await session.execute(
        select(
            AnuncioLixeira.external_id,
            AnuncioLixeira.variation_id,
            AnuncioLixeira.anuncio_inteiro,
        ).where(
            AnuncioLixeira.integration_id == integration_id,
            AnuncioLixeira.restaurado_em.is_(None),
        )
    )
    for ext, var, inteiro in rows.all():
        lixeira.chaves.add((ext or "", var or ""))
        if inteiro:
            lixeira.inteiros.add(ext or "")
    return lixeira


async def tem_na_lixeira(session: AsyncSession) -> bool:
    return await _tem_tabela(session) and bool(
        (
            await session.execute(
                select(AnuncioLixeira.id).where(AnuncioLixeira.restaurado_em.is_(None)).limit(1)
            )
        ).first()
    )


def sql_fora_da_lixeira(schema: str, *, conta: str, anuncio: str, variacao: str, cru: str) -> str:
    """O `AND NOT EXISTS` da promoção da lista para vínculo: a chave do vínculo que seria criado
    (`anuncio`, `variacao`), o anúncio inteiro, ou a linha crua da lista (`cru`, o "item_model"
    antigo da Shopee) que esteja na lixeira não ganha vínculo."""
    return f"""AND NOT EXISTS (
                  SELECT 1 FROM "{schema}".anuncios_lixeira lx
                  WHERE lx.integration_id = {conta}
                    AND lx.restaurado_em IS NULL
                    AND ((lx.external_id = {anuncio}
                          AND lx.variation_id IN ('', COALESCE({variacao}, '')))
                         OR (lx.external_id = {cru} AND lx.variation_id = '')))"""  # noqa: S608


# --------------------------------------------------------------------------- a chave da tela


def ler_chave_id(chave_id: str) -> tuple[UUID, str, str, str]:
    """O chave_id da aba ("conta|plataforma|anúncio|variação") → as quatro partes. O anúncio pode
    ter "|" (o SKU da Amazon): a conta e a plataforma são as duas primeiras partes, a variação, a
    última."""
    partes = str(chave_id or "").split("|")
    if len(partes) < 4:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    try:
        conta = UUID(partes[0])
    except ValueError as e:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found") from e
    ext, var = "|".join(partes[2:-1]).strip(), partes[-1].strip()
    if not ext:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    return conta, partes[1].strip(), ext, var


@dataclass
class _Achado:
    integ: Integration
    ext: str
    var: str  # '' = o anúncio inteiro
    variacoes: list[ListingVariation]
    vinculos: list[ProductLink]
    produtos: dict[UUID, Product]
    listas: list[Listing]  # as linhas da `listings` da chave (só na chave '' de etapa (a))
    lista_inteira: bool = False  # a linha da lista é o anúncio inteiro (não a "item_modelo")

    @property
    def vazio(self) -> bool:
        return not (self.variacoes or self.vinculos or self.listas)

    def vivos(self) -> list[ProductLink]:
        return [v for v in self.vinculos if v.morto_desde is None]

    def vinculado(self) -> bool:
        """Algum vínculo vivo de produto não excluído (o "Vinculado" da aba)."""
        return any(not self._excluido(v) for v in self.vivos())

    def _excluido(self, v: ProductLink) -> bool:
        p = self.produtos.get(v.product_id)
        return p is not None and str(p.situacao or "").upper() == "E"

    def sem_zero(self) -> bool:
        """Vínculo vivo de produto excluído cuja loja ainda não recebeu o zero."""
        return any(
            self._excluido(v) and not (v.stock == 0 and v.last_sync_status == LinkSyncStatus.OK)
            for v in self.vivos()
        )

    def sku(self) -> str | None:
        for v in self.variacoes:
            if v.sku_loja:
                return v.sku_loja
        for v in self.vinculos:
            if v.external_sku:
                return v.external_sku
        return next((x.sku for x in self.listas if x.sku), None)

    def titulo(self) -> str | None:
        for v in self.variacoes:
            if v.titulo:
                return v.titulo
        for v in self.vinculos:
            if v.listing_title:
                return v.listing_title
        return next((x.title for x in self.listas if x.title), None)


def _do_anuncio(modelo, platform: IntegrationPlatform, ext: str):
    """WHERE de tudo do anúncio `ext` (qualquer variação), com o "item_model" antigo da Shopee."""
    if platform == IntegrationPlatform.SHOPEE:
        return or_(modelo.external_id == ext, modelo.external_id.like(f"{ext}\\_%", escape="\\"))
    return modelo.external_id == ext


async def _linhas(session: AsyncSession, modelo, onde: list, travar: bool) -> list:
    """As linhas de `modelo` que casam com `onde`. Travando (SKIP LOCKED), a linha em uso por outra
    rotina (envio de estoque, Vincular, Atualizar) não espera: o item é recusado ("em uso")."""
    q = select(modelo).where(*onde).order_by(modelo.id)
    if not travar:
        return list((await session.execute(q)).scalars().all())
    linhas = list((await session.execute(q.with_for_update(skip_locked=True))).scalars().all())
    todas = (
        await session.execute(select(func.count()).select_from(modelo).where(*onde))
    ).scalar_one()
    if todas != len(linhas):
        raise _recusa(409, MOTIVO_EM_USO, "em_uso")
    return linhas


async def _achar(session: AsyncSession, chave_id: str, *, travar: bool) -> _Achado:
    conta, plataforma, ext_tela, var_tela = ler_chave_id(chave_id)
    integ = await session.get(Integration, conta)
    if integ is None or getattr(integ.platform, "value", integ.platform) != plataforma:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    p = integ.platform
    # Variação '' na tela = a linha que só a lista conhece (etapa (a)): o anúncio inteiro. Na
    # Shopee, a linha antiga "item_modelo" da lista é UM modelo: vale a chave (item, modelo).
    com_lista = var_tela == ""
    ext, v = normalizar_chave(p, ext_tela, var_tela or None)
    inteiro = com_lista and (ext, v) == normalizar_chave(p, ext, None) and ext == ext_tela
    if inteiro:
        ext, var = ext_tela, ""
    else:
        var = v or ""

    def _onde(modelo):
        base = [modelo.integration_id == integ.id]
        if modelo is not ListingVariation:
            base.append(modelo.platform == p)
        if inteiro:
            return [*base, _do_anuncio(modelo, p, ext)]
        return [*base, _condicao_chave(modelo, p, ext, var or None)]

    variacoes = await _linhas(session, ListingVariation, _onde(ListingVariation), travar)
    vinculos = await _linhas(session, ProductLink, _onde(ProductLink), travar)
    listas: list[Listing] = []
    if com_lista:
        onde = [Listing.integration_id == integ.id, Listing.external_id == ext_tela]
        listas = await _linhas(session, Listing, onde, travar)
    ids = {v.product_id for v in vinculos if v.product_id is not None}
    produtos = (
        {
            x.id: x
            for x in (await session.execute(select(Product).where(Product.id.in_(ids)))).scalars()
        }
        if ids
        else {}
    )
    return _Achado(integ, ext, var, variacoes, vinculos, produtos, listas, inteiro)


async def _na_lixeira(session: AsyncSession, integ: Integration, ext: str, var: str) -> bool:
    return bool(
        (
            await session.execute(
                select(AnuncioLixeira.id).where(
                    AnuncioLixeira.integration_id == integ.id,
                    AnuncioLixeira.external_id == ext,
                    AnuncioLixeira.variation_id.in_({var, ""}),
                    AnuncioLixeira.restaurado_em.is_(None),
                )
            )
        ).first()
    )


def _conferir_achado(a: _Achado) -> str:
    """O detalhe para a janela, ou a recusa (HTTPException) com o motivo."""
    if a.vinculado():
        if not EXCLUI_VINCULADO:
            raise _recusa(409, MOTIVO_VINCULADO, "vinculado")
        return DETALHE_VINCULADO
    if a.sem_zero() and not EXCLUI_VINCULADO:
        raise _recusa(409, MOTIVO_SEM_ZERO, "sem_zero")
    return DETALHE_SEM_VINCULO


# --------------------------------------------------------------------------- excluir


async def conferir(session: AsyncSession, chave_id: str) -> str:
    """Só lê: "vinculado" / "sem vínculo", ou a recusa com o motivo."""
    if not await _tem_tabela(session):
        raise _recusa(409, MOTIVO_SEM_TABELA, "sem_lixeira")
    a = await _achar(session, chave_id, travar=False)
    if a.vazio:
        if await _na_lixeira(session, a.integ, a.ext, a.var):
            return NOTA_JA_NA_LIXEIRA
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    return _conferir_achado(a)


def _copia(modelo):
    return func.to_jsonb(modelo.__table__.table_valued(), type_=JSONB)


async def _copias(session: AsyncSession, modelo, ids: set[UUID]) -> list[dict[str, Any]]:
    if not ids:
        return []
    rows = await session.execute(
        select(_copia(modelo)).where(modelo.id.in_(ids)).order_by(modelo.id)
    )
    return [{"tabela": modelo.__tablename__, "linha": linha} for (linha,) in rows.all()]


async def _sobrou_do_anuncio(session: AsyncSession, integ: Integration, ext: str) -> bool:
    """Ainda há variação ou vínculo (vivo ou morto) deste anúncio na conta?"""
    for modelo in (ListingVariation, ProductLink):
        onde = [modelo.integration_id == integ.id, _do_anuncio(modelo, integ.platform, ext)]
        if modelo is ProductLink:
            onde.append(modelo.platform == integ.platform)
        if (await session.execute(select(modelo.id).where(*onde).limit(1))).first():
            return True
    return False


async def excluir_um(session: AsyncSession, user: User, chave_id: str) -> str | None:
    """Exclui UMA linha da aba (a transação é da rota: `responder_lote` faz o commit). Devolve uma
    nota quando não havia nada a fazer ("já estava na lixeira")."""
    if not await _tem_tabela(session):
        raise _recusa(409, MOTIVO_SEM_TABELA, "sem_lixeira")
    await session.execute(text("SET LOCAL lock_timeout = '5s'"))
    a = await _achar(session, chave_id, travar=True)
    if a.vazio:
        if await _na_lixeira(session, a.integ, a.ext, a.var):
            return NOTA_JA_NA_LIXEIRA
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    _conferir_achado(a)

    dados = [
        *await _copias(session, ProductLink, {v.id for v in a.vinculos}),
        *await _copias(session, ListingVariation, {v.id for v in a.variacoes}),
    ]
    sku, titulo = a.sku(), a.titulo()
    for modelo, ids in (
        (ProductLink, {v.id for v in a.vinculos}),
        (ListingVariation, {v.id for v in a.variacoes}),
    ):
        if ids:
            await session.execute(
                delete(modelo)
                .where(modelo.id.in_(ids))
                .execution_options(synchronize_session=False)
            )
    # A linha da LISTA sai quando não sobra nada do anúncio (o robô do Flex desligaria o Flex de
    # um anúncio importado sem vínculo vivo). Na chave '' de etapa (a), a linha é o próprio anúncio.
    listas = {x.id for x in a.listas}
    inteiro = a.lista_inteira and bool(listas)
    if not await _sobrou_do_anuncio(session, a.integ, a.ext):
        onde = [Listing.integration_id == a.integ.id, _do_anuncio(Listing, a.integ.platform, a.ext)]
        listas |= {x.id for x in await _linhas(session, Listing, onde, True)}
        inteiro = True
    if listas:
        dados += await _copias(session, Listing, listas)
        await session.execute(
            delete(Listing)
            .where(Listing.id.in_(listas))
            .execution_options(synchronize_session=False)
        )
    if inteiro:
        # As outras variações deste anúncio que já estavam na lixeira: a lista não volta por elas.
        await session.execute(
            update(AnuncioLixeira)
            .where(
                AnuncioLixeira.integration_id == a.integ.id,
                AnuncioLixeira.external_id == a.ext,
                AnuncioLixeira.restaurado_em.is_(None),
            )
            .values(anuncio_inteiro=True)
        )
    session.add(
        AnuncioLixeira(
            integration_id=a.integ.id,
            platform=a.integ.platform,
            external_id=a.ext,
            variation_id=a.var,
            sku=sku,
            titulo=titulo,
            anuncio_inteiro=inteiro,
            excluido_por=user.id,
            dados=dados,
        )
    )
    await session.flush()
    logger.info(
        "anuncio_para_a_lixeira",
        integration_id=str(a.integ.id),
        external_id=a.ext,
        variation_id=a.var,
        linhas=len(dados),
        anuncio_inteiro=inteiro,
    )
    return None


async def nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada chave para as recusas: "anúncio · variação" (sem ler a loja)."""
    out: dict[str, str] = {}
    for chave_id in ids:
        try:
            _, _, ext, var = ler_chave_id(chave_id)
        except HTTPException:
            continue
        out[chave_id] = f"{ext} · {var}" if var and var != "0" else ext
    return out


# --------------------------------------------------------------------------- lixeira e restaurar


async def listar(session: AsyncSession, *, limite: int = 500) -> dict[str, Any]:
    """Os anúncios na lixeira, do mais novo ao mais velho."""
    if not await _tem_tabela(session):
        return {"itens": [], "total": 0}
    total = (
        await session.execute(
            select(func.count())
            .select_from(AnuncioLixeira)
            .where(AnuncioLixeira.restaurado_em.is_(None))
        )
    ).scalar_one()
    rows = await session.execute(
        select(AnuncioLixeira, Integration.name, User.name, User.email)
        .join(Integration, Integration.id == AnuncioLixeira.integration_id)
        .outerjoin(User, User.id == AnuncioLixeira.excluido_por)
        .where(AnuncioLixeira.restaurado_em.is_(None))
        .order_by(AnuncioLixeira.excluido_em.desc(), AnuncioLixeira.id)
        .limit(limite)
    )
    itens = []
    for x, conta, nome, email in rows.all():
        plataforma = getattr(x.platform, "value", x.platform)
        itens.append(
            {
                "id": str(x.id),
                # A chave da linha da aba (o chave_id do ERP): a tela mostra a linha de novo.
                "chave_id": f"{x.integration_id}|{plataforma}|{x.external_id}|{x.variation_id}",
                "integration_id": str(x.integration_id),
                "plataforma": plataforma,
                "conta": conta,
                "anuncio": x.external_id,
                "variacao": x.variation_id,
                "sku": x.sku,
                "titulo": x.titulo,
                "excluido_em": x.excluido_em.isoformat() if x.excluido_em else None,
                "excluido_por": nome or email,
            }
        )
    return {"itens": itens, "total": total}


async def _devolver(session: AsyncSession, item: dict[str, Any]) -> None:
    tabela, linha = item.get("tabela"), item.get("linha")
    if tabela not in {"listings", "listing_variations", "product_links"} or not isinstance(
        linha, dict
    ):
        return
    schema = get_settings().database_schema
    await session.execute(
        text(
            f'INSERT INTO "{schema}".{tabela} SELECT * FROM jsonb_populate_record('  # noqa: S608
            f'NULL::"{schema}".{tabela}, CAST(:linha AS jsonb)) ON CONFLICT DO NOTHING'
        ),
        {"linha": _json(linha)},
    )


def _json(v: Any) -> str:
    import json

    return json.dumps(v, ensure_ascii=False, default=str)


async def restaurar_um(session: AsyncSession, user: User, id_: str) -> str | None:
    """Devolve UM anúncio da lixeira como estava (a transação é da rota)."""
    if not await _tem_tabela(session):
        raise _recusa(409, MOTIVO_SEM_TABELA, "sem_lixeira")
    try:
        uid = UUID(str(id_))
    except ValueError as e:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found") from e
    await session.execute(text("SET LOCAL lock_timeout = '5s'"))
    x = (
        await session.execute(
            select(AnuncioLixeira).where(AnuncioLixeira.id == uid).with_for_update()
        )
    ).scalar_one_or_none()
    if x is None:
        raise _recusa(404, MOTIVO_NAO_ENCONTRADO, "not_found")
    if x.restaurado_em is not None:
        return NOTA_JA_RESTAURADO
    dados = list(x.dados or [])
    # A linha da lista volta primeiro (a variação e o vínculo a esperam); se ela saiu com outra
    # variação deste anúncio que segue na lixeira, volta de lá (antes desta saída ela existia).
    if x.anuncio_inteiro and not any(d.get("tabela") == "listings" for d in dados):
        outras = await session.execute(
            select(AnuncioLixeira.dados).where(
                AnuncioLixeira.integration_id == x.integration_id,
                AnuncioLixeira.external_id == x.external_id,
                AnuncioLixeira.id != x.id,
            )
        )
        for (d,) in outras.all():
            dados += [i for i in (d or []) if i.get("tabela") == "listings"]
    ordem = {"listings": 0, "listing_variations": 1, "product_links": 2}
    for item in sorted(dados, key=lambda i: ordem.get(i.get("tabela"), 9)):
        await _devolver(session, item)
    x.restaurado_em = func.now()
    x.restaurado_por = user.id
    if x.anuncio_inteiro:
        # A lista voltou: as outras variações deste anúncio na lixeira não a seguram mais.
        await session.execute(
            update(AnuncioLixeira)
            .where(
                AnuncioLixeira.integration_id == x.integration_id,
                AnuncioLixeira.external_id == x.external_id,
                AnuncioLixeira.restaurado_em.is_(None),
                AnuncioLixeira.id != x.id,
            )
            .values(anuncio_inteiro=False)
        )
    await session.flush()
    logger.info("anuncio_restaurado", id=str(x.id), external_id=x.external_id)
    return None


async def nomes_da_lixeira(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    uids = []
    for i in ids:
        try:
            uids.append(UUID(str(i)))
        except ValueError:
            continue
    if not uids or not await _tem_tabela(session):
        return {}
    rows = await session.execute(
        select(AnuncioLixeira.id, AnuncioLixeira.external_id, AnuncioLixeira.variation_id).where(
            AnuncioLixeira.id.in_(uids)
        )
    )
    return {str(i): (f"{e} · {v}" if v and v != "0" else e) for i, e, v in rows.all()}
