"""O Flex de cada conta pela tag de envio dela (M-365, 03/12/2026): só calcula e registra.

O robô do Flex (`flex_motor`) usa um local de saída só. Com a chave `flex_tag_por_conta` em
"observar", esta rodada, de hora em hora, vê o que a MESMA regra faria com a tag de Cadastros ›
Contas e a Cidade dela: `calcular` é a função única (a conferência e o modo ativo usam ela) e
`observar` guarda os totais em `flex_tag_conta`. Nada vai para a plataforma nem para as tabelas que
a tela Anúncios Flex, a aprovação e o vigia leem.

M-707 (10/12/2026): com o Estoque de venda em Observar ou Ligado, a conta é a da regra nova — o
Estoque Flex do Estoque no armazém da conta, liga com 1 ou mais, desliga com 0 (item 11: em
Observar, é só este registro) — e o desligado à mão não fica mais de fora (item 6).
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import Text, cast, delete, func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    BlingKitComponent,
    FlexAnuncioEstado,
    FlexConta,
    FlexTagConta,
    FlexTagLeitura,
    Product,
    ProductCategory,
    ProdutoCadastro,
    StoreInfo,
    StoreInfoFlex,
)
from app.models.produto_cadastro import ProdutoTagCidade
from app.services import (
    faturamento_contas,
    flex_config,
    flex_local,
    flex_motor,
    flex_pedido_tag,
    produto_tag_envio,
    store_info_flex,
    tag_cidade,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.estoque_familia import LOTES_DE_VENDA
from app.services.flex_motor import DESLIGADO, LIGADO
from app.services.garantia_resumo import departamento_da_categoria
from app.services.marketplaces import flex_api
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

logger = structlog.get_logger()

# A tag em que o código sem tag, de mala ou de eletro, já é o produto (b025.12).
TAG_DO_CODIGO_SEM_TAG = ".cd"
SemTag = tuple[frozenset[str], frozenset[str]]  # `_sem_tag`
_FIM_DE_TAG = re.compile(r"\.[a-z]{2}$")  # z2827.us: tag, mesmo fora do cadastro

# Por que o robô não mexeria na conta: vale o primeiro, nesta ordem.
SEM_TAG = "Sem tag: não mexe"
FORA_DA_LISTA = "Fora da lista de contas do Flex"
SEM_INTEGRACAO = "Sem integração"
INTEGRACAO_REPETIDA = "Duas contas na mesma integração"
ML_SEM_FLEX = "Flex não contratado"
SHOPEE_SEM_FLEX = "Entrega Direta desligada"
TAG_SEM_CIDADE = "Tag sem Cidade"
SAIDA_NAO_LIDA = "Cidade de saída não lida"

# Por que desligaria: a decisão do motor só guarda a frase. Vale o 1º que casar.
_POR_QUE_DESLIGARIA = {
    "falta_de_saldo": re.compile(r"^saldo Flex "),
    "sem_vinculo": re.compile(r"vínculo|variação sem produto no DaVinci"),
    "sem_produto_na_tag": re.compile(
        r"não existe ativo|inativo ou excluído|sem lote de venda|fora dos lotes de venda"
    ),
    "outros": re.compile(""),  # pausado, kit fora do Flex, limite por família…
}

_PRAZO_LEITURAS_S = 300
_ESPERA_ROBO_S = 5
_RELER_EM = timedelta(days=3)
_REPETIR_EM = timedelta(hours=6)  # a leitura que caiu (429, 5xx, rede)


def por_que_desligaria(decisao: flex_motor.Decisao) -> str:
    """O motivo do motor em um dos quatro de `_POR_QUE_DESLIGARIA`."""
    return next(k for k, frase in _POR_QUE_DESLIGARIA.items() if frase.search(decisao.motivo))


@dataclass(frozen=True)
class AnuncioTag:
    anuncio: flex_motor.Anuncio
    decisao: flex_motor.Decisao
    acao: str | None  # o que o robô faria: "ligar", "desligar" ou nada


@dataclass(frozen=True)
class ContaTag:
    """Uma conta do ML ou da Shopee. `motivo`: por que o robô não mexeria nela (None = mexeria);
    com motivo, `anuncios` vem vazio."""

    store_id: UUID
    plataforma: str
    conta: str
    integration_id: UUID | None  # a da conta ou, sem ela, a de mesmo nome
    tag: str | None  # como no cadastro (".sp")
    cidade: str | None  # a da tag
    cidade_saida: str | None  # a da conta (só ML)
    motivo: str | None
    movida_hoje: bool  # o robô mexe nela: pelo local único ou, em "ativo", pela tag em uso
    anuncios: tuple[AnuncioTag, ...] = ()

    @property
    def ligaria(self) -> int:
        return sum(a.acao == "ligar" for a in self.anuncios)

    @property
    def desligaria(self) -> int:
        return sum(a.acao == "desligar" for a in self.anuncios)

    @property
    def desligaria_por_motivo(self) -> dict[str, int]:
        porques = Counter(
            por_que_desligaria(a.decisao) for a in self.anuncios if a.acao == "desligar"
        )
        return {k: porques[k] for k in _POR_QUE_DESLIGARIA}

    @property
    def sem_leitura(self) -> int:
        return sum(a.anuncio.observado is None for a in self.anuncios)


async def _no_ar(session: AsyncSession, *modelos: type) -> bool:
    """As tabelas já estão neste banco?"""
    nomes = [f'"{m.__table__.schema}".{m.__tablename__}' for m in modelos]
    r = await session.execute(
        text("SELECT bool_and(to_regclass(n) IS NOT NULL) FROM unnest(CAST(:n AS text[])) n"),
        {"n": nomes},
    )
    return bool(r.scalar_one())


async def _sem_tag(
    session: AsyncSession, *, kits: bool, da_tag: str = TAG_DO_CODIGO_SEM_TAG
) -> SemTag:
    """Os códigos sem tag que são o próprio produto em `da_tag`: os ativos com ela na Tag de envio
    do cadastro (M-463) e, no .cd, os sem nenhuma, com a Categoria começando por Mala ou Eletro (a
    regra do Estoque). Kit sem "+" (b002.12.18): só com todas as peças do .cd. O segundo grupo são
    os kits, também no primeiro, de que não se sabe a composição."""
    tags = await tags_de_envio(session)
    gravadas = await produto_tag_envio.tags_gravadas(session)
    linhas = await session.execute(
        select(
            Product.bling_product_id,
            func.lower(func.btrim(Product.sku)),
            Product.formato,
            # `category` guarda ora o id da categoria, ora o próprio nome.
            func.coalesce(ProductCategory.name, Product.categoria_nome, Product.category),
        )
        .outerjoin(
            ProductCategory,
            cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category),
        )
        .where(Product.situacao == "A", func.strpos(Product.sku, "+") == 0)
    )
    do_cd: set[int] = set()
    simples: set[str] = set()
    compostos: dict[int, str] = {}
    for pid, sku, formato, categoria in linhas.all():
        if sku.endswith(da_tag):  # com a tag renomeada também
            do_cd.add(pid)
        if tag_do_sku(sku, tags):
            continue
        if do_cadastro := produto_tag_envio.tag_gravada(sku, tags, gravadas):
            if do_cadastro != da_tag:
                continue
        elif (
            da_tag != TAG_DO_CODIGO_SEM_TAG
            or _FIM_DE_TAG.search(sku)
            or departamento_da_categoria(categoria) not in ("mala", "eletro")
        ):
            continue
        if formato == "E":
            compostos[pid] = sku
        else:
            simples.add(sku)
            do_cd.add(pid)
    if not kits or not compostos:
        return frozenset(simples), frozenset()
    pecas: dict[int, set[int]] = defaultdict(set)
    composicao = select(
        BlingKitComponent.kit_bling_product_id, BlingKitComponent.component_bling_product_id
    ).where(BlingKitComponent.kit_bling_product_id.in_(compostos))
    for kit, peca in (await session.execute(composicao)).all():
        pecas[kit].add(peca)
    todo_do_cd = {compostos[kit] for kit, ps in pecas.items() if ps <= do_cd}
    if flex_config.tag_por_conta() != flex_config.TAG_ATIVO:  # "observar" é o que já estava no ar
        return frozenset(simples | todo_do_cd), frozenset()
    sem_composicao = {sku for kit, sku in compostos.items() if kit not in pecas}
    return frozenset(simples | todo_do_cd | sem_composicao), frozenset(sem_composicao)


def _por_que_nao(
    conta: ContaTag, flex: flex_motor.ContaFlex | None, repetidas: Collection[UUID]
) -> str | None:
    """Por que o robô não mexeria na conta que está na lista do Flex e tem tag e integração."""
    if conta.integration_id in repetidas:
        return INTEGRACAO_REPETIDA
    ml = conta.plataforma == "ml"
    if flex is None or not flex.ativo:
        return ML_SEM_FLEX if ml else SHOPEE_SEM_FLEX
    if not ml:
        return None
    if not conta.cidade:
        return TAG_SEM_CIDADE
    bloqueio = flex_motor.bloqueio_da_origem(flex, _tag(conta))
    if bloqueio is None:
        return None
    if bloqueio == flex_motor.MOTIVO_SEM_ORIGEM:
        return SAIDA_NAO_LIDA
    return f"Sai de {conta.cidade_saida}; a tag é de {conta.cidade}"


def _tag(conta: ContaTag, codigos: SemTag = (frozenset(), frozenset())) -> flex_local.TagDaConta:
    return flex_local.TagDaConta(
        cidade=conta.cidade or "",
        lote=(conta.tag or "").lstrip("."),
        sem_tag=codigos[0],
        sem_composicao=codigos[1],
    )


async def integracao_das_contas(session: AsyncSession, lojas: Collection[UUID]) -> dict[UUID, UUID]:
    """{conta: a integração dela}. Quase toda conta está sem `integration_id`: vale a integração de
    mesmo nome, como no resto."""
    das_lojas = await faturamento_contas.integracoes_das_lojas(session)
    vivas = await flex_motor.integracoes_permitidas(session, set().union(*das_lojas.values()))
    achadas = {loja: das_lojas.get(loja, set()) & vivas.keys() for loja in lojas}
    return {loja: ids.pop() for loja, ids in achadas.items() if len(ids) == 1}


async def _contas(session: AsyncSession) -> list[ContaTag]:
    """As contas do ML e da Shopee não arquivadas, A–Z, ainda sem os anúncios."""
    colunas = (StoreInfo.id, StoreInfo.platform, StoreInfo.account_name)
    todas = await session.execute(select(*colunas).where(StoreInfo.archived_at.is_(None)))
    lojas = [s for s in todas.all() if store_info_flex.plataforma_flex(s.platform)]
    tags = await store_info_flex.tags_das_contas(session, [s.id for s in lojas]) or {}
    tags = {sid: t.strip().lower() for sid, t in tags.items() if t.strip().startswith(".")}
    cidades: dict[str, str] = {}
    if tags and await tag_cidade.tabela_existe(session):
        por_id = await tag_cidade.cidades(session)
        nomes = select(ProdutoCadastro.id, ProdutoCadastro.nome).where(
            ProdutoCadastro.id.in_(por_id)
        )
        cidades = {
            nome.strip().lower(): por_id[i] for i, nome in (await session.execute(nomes)).all()
        }
    liberadas = flex_config.contas()
    integracao = await integracao_das_contas(session, [s.id for s in lojas])
    flex = {
        c.integration_id: flex_motor.conta_flex_da_linha(c)
        for c in (await session.execute(select(FlexConta))).scalars()
    }
    # ".sp" e "—" na mesma integração também são tags diferentes.
    na_integracao: dict[UUID, set[str | None]] = defaultdict(set)
    for sid, da_loja in integracao.items():
        na_integracao[da_loja].add(tags.get(sid))
    repetidas = {iid for iid, ts in na_integracao.items() if len(ts) > 1}

    out: list[ContaTag] = []
    for s in lojas:
        plataforma = store_info_flex.plataforma_flex(s.platform) or ""
        iid = integracao.get(s.id)
        da_conta = flex.get(iid) if iid else None
        tag = tags.get(s.id)
        conta = ContaTag(
            store_id=s.id,
            plataforma=plataforma,
            conta=(s.account_name or "").strip(),
            integration_id=iid,
            tag=tag,
            cidade=cidades.get(tag or ""),
            cidade_saida=da_conta.origem_cidade if da_conta else None,
            motivo=None,
            movida_hoje=iid in liberadas
            and flex_motor.por_que_nao_mexe(plataforma, da_conta, iid) is None,
        )
        if tag is None:
            motivo: str | None = SEM_TAG
        elif iid is None:
            motivo = SEM_INTEGRACAO
        elif iid not in liberadas:
            motivo = FORA_DA_LISTA
        else:
            motivo = _por_que_nao(conta, da_conta, repetidas)
        out.append(replace(conta, motivo=motivo))
    return sorted(out, key=lambda c: (c.plataforma, c.conta.lower(), str(c.store_id)))


async def _leituras(session: AsyncSession, ids: Iterable[UUID]) -> dict[tuple[UUID, str], str]:
    if not await _no_ar(session, FlexTagLeitura):
        return {}
    linhas = await session.execute(
        select(
            FlexTagLeitura.integration_id, FlexTagLeitura.external_id, FlexTagLeitura.observado
        ).where(FlexTagLeitura.integration_id.in_(list(ids)))
    )
    return {(iid, ext): observado for iid, ext, observado in linhas.all()}


async def calcular(session: AsyncSession, so: UUID | None = None) -> list[ContaTag]:
    """O que o robô do Flex faria em cada conta pela tag dela, ou por que não mexeria. Só lê o banco
    (nem a plataforma, nem a chave) e não grava nada; sem as tabelas, as contas vêm sem tag. `so`:
    os anúncios só desta integração."""
    contas = await _contas(session)
    vale = [c for c in contas if c.motivo is None and so in (None, c.integration_id)]
    if not vale:
        return contas
    ids = {c.integration_id for c in vale}
    integracoes = await flex_motor.integracoes_permitidas(session, ids)
    anuncios = flex_motor._com_estado(
        await flex_motor.montar_anuncios(session, integracoes),
        await flex_motor._fotos_dos_estados(session, ids),
    )
    # Conta que o robô não move hoje: vale a leitura desta rodada, e o ligado conta como dele.
    novas = {c.integration_id for c in vale if not c.movida_hoje}
    lidos = await _leituras(session, novas) if novas else {}
    # M-707 item 6 só com a chave das regras novas em "ligado": sem ela, o desligado à mão fica de
    # fora, como sempre.
    na_mao: set[tuple[UUID, str]] = (
        set()
        if flex_config.sem_aprovacao()
        else set(
            (
                await session.execute(
                    select(FlexAnuncioEstado.integration_id, FlexAnuncioEstado.external_id).where(
                        FlexAnuncioEstado.integration_id.in_(ids),
                        FlexAnuncioEstado.desligado_mao_em.is_not(None),
                    )
                )
            )
            .tuples()
            .all()
        )
    )
    shopee_escreve = flex_config.shopee_escrita()
    da_conta: dict[UUID, list[flex_motor.Anuncio]] = defaultdict(list)
    for a in anuncios:
        if a.integration_id in novas:
            visto = lidos.get(a.chave)
            ligado = visto == LIGADO
            # Como no robô: ligado na plataforma, a recusa antiga não vale mais.
            recusa = None if ligado else a.recusa
            a = replace(a, observado=visto, ligado_pelo_davinci=ligado, recusa=recusa)
        pode = shopee_escreve or a.plataforma != "shopee"
        da_conta[a.integration_id].append(replace(a, pode_ligar=pode))

    # M-707: em Observar e Ligado, a regra nova pelo Estoque (a leitura do minuto, ou uma nova).
    estoque = await flex_motor.estoque_para_registrar()
    cfg = flex_motor.ConfigFlex.das_configuracoes(estoque=estoque is not None)
    prontos: dict[UUID, tuple[AnuncioTag, ...]] = {}
    for tag in {c.tag: c for c in vale}.values():
        lote = _tag(tag)
        if lote.lote not in LOTES_DE_VENDA:
            da_tag = f".{lote.lote}"
            lote = _tag(tag, await _sem_tag(session, kits=cfg.kits, da_tag=da_tag))
        do_lote = {c.integration_id for c in vale if c.tag == tag.tag}
        lista = [a for iid in do_lote for a in da_conta[iid]]
        skus = flex_motor._skus_sp(lista, cfg, lote)
        if estoque is not None:
            saldos = flex_motor.saldos_do_estoque(estoque, skus)
        else:
            saldos = await flex_motor.calcular_saldos(session, skus, lote)
        decisoes = flex_motor.decidir_lote(lista, saldos, cfg, lote)
        for iid in do_lote:
            prontos[iid] = tuple(
                AnuncioTag(a, decisoes[a.chave], _acao(a, decisoes[a.chave], na_mao))
                for a in da_conta[iid]
            )
    return [replace(c, anuncios=prontos.get(c.integration_id, ())) for c in contas]


def _acao(
    a: flex_motor.Anuncio, d: flex_motor.Decisao, na_mao: Collection[tuple[UUID, str]] = ()
) -> str | None:
    """Como o robô: sem leitura, não mexe; o desligado à mão não é religado (M-707 item 6, com a
    chave das regras novas em "ligado": `na_mao` vazio, volta pela regra como o resto); na Shopee
    só leitura, nada é escrito."""
    if a.observado is None or not a.pode_ligar or (d.desejado == LIGADO) == (a.observado == LIGADO):
        return None
    if d.desejado != LIGADO:
        return "desligar"
    return None if a.chave in na_mao else "ligar"


# ---- A rodada de observar (worker, de hora em hora) --------------------------------


async def observar() -> None:
    """Calcula, guarda os totais por conta e lê até 400 anúncios que faltam (os totais da hora usam
    as leituras até a rodada anterior). Chave ou Flex desligados, sem as tabelas, ou todas as contas
    em "—": nada."""
    if flex_config.tag_por_conta() == flex_config.MODO_DESLIGADO:
        return
    local = await flex_local.carregar(forcar=True)
    if flex_config.modo() == flex_config.MODO_DESLIGADO:
        return
    with flex_local.fixar(local):
        async with session_scope() as s:
            if not await _no_ar(s, StoreInfoFlex, ProdutoTagCidade, FlexTagConta, FlexTagLeitura):
                return
            contas = await calcular(s)
            flex_pedido_tag.prever(contas)
            if all(c.tag is None for c in contas):
                return
            agora = flex_motor._agora()
            await s.execute(delete(FlexTagConta))
            await s.execute(
                insert(FlexTagConta),
                [
                    {
                        "store_info_id": c.store_id,
                        "tag": c.tag,
                        "motivo": c.motivo,
                        "ligaria": c.ligaria,
                        "desligaria": c.desligaria,
                        "sem_leitura": c.sem_leitura,
                        "calculado_em": agora,
                    }
                    for c in contas
                ],
            )
        lidos = await _ler_o_que_falta(contas, agora)
    logger.info(
        "flex_tag_conta_rodada",
        contas=sum(c.motivo is None for c in contas),
        ligaria=sum(c.ligaria for c in contas),
        desligaria=sum(c.desligaria for c in contas),
        sem_leitura=sum(c.sem_leitura for c in contas),
        lidos=lidos,
    )


async def _rodada_do_robo() -> bool:
    """A trava do robô do Flex está ocupada? (A rodada de 15 min, ou a curta, do pedido novo.)"""
    async with session_scope() as s:
        trava = text(
            "SELECT EXISTS (SELECT 1 FROM pg_locks l JOIN pg_database d"
            " ON d.oid = l.database AND d.datname = current_database()"
            " WHERE l.locktype = 'advisory' AND l.granted AND l.objsubid = 2"
            " AND l.classid = :ns AND l.objid = :chave)"
        )
        chaves = {"ns": SYNC_NAMESPACE, "chave": flex_motor._MOTOR_LOCK_KEY}
        return bool((await s.execute(trava, chaves)).scalar_one())


async def _ler_o_que_falta(contas: Iterable[ContaTag], agora: datetime) -> int:
    """Lê o Flex (só GET) dos anúncios do ML que o robô não move hoje, e os da conta que espera
    liberação (M-370), do mesmo jeito e no mesmo ritmo dele: primeiro os nunca lidos, depois os mais
    velhos. Com a rodada dele em andamento, espera; acabado o prazo, o resto fica para a hora
    seguinte."""
    faltam = {
        a.anuncio.chave: a.anuncio
        for c in contas
        if not c.movida_hoje
        for a in c.anuncios
        if c.plataforma == "ml" or flex_local.sem_tag_em_uso(a.anuncio.integration_id)
    }
    if not faltam:
        return 0
    async with session_scope() as s:
        integracoes = await flex_motor.integracoes_permitidas(s, {iid for iid, _ in faltam})
        reler_em = {
            (iid, ext): em
            for iid, ext, em in await s.execute(
                select(
                    FlexTagLeitura.integration_id,
                    FlexTagLeitura.external_id,
                    FlexTagLeitura.reler_em,
                ).where(FlexTagLeitura.integration_id.in_(integracoes))
            )
        }
    fila = sorted(
        (a for k, a in faltam.items() if k not in reler_em or reler_em[k] <= agora),
        key=lambda a: (a.chave in reler_em, reler_em.get(a.chave, agora), a.external_id),
    )
    prazo = time.monotonic() + _PRAZO_LEITURAS_S

    async def parar() -> bool:
        while await _rodada_do_robo():
            if time.monotonic() >= prazo:
                return True
            await asyncio.sleep(_ESPERA_ROBO_S)
        return False

    leituras = await flex_motor._ler(
        flex_motor._rodizio(fila), integracoes, {}, Counter(), prazo=prazo, parar=parar
    )
    if not leituras:
        return 0
    novas = pg_insert(FlexTagLeitura).values(
        [
            {
                "integration_id": iid,
                "external_id": ext,
                "observado": (LIGADO if r.has_flex else DESLIGADO)
                if r.ok and r.has_flex is not None
                else None,
                "reler_em": agora + (_REPETIR_EM if r.tipo == flex_api.REPETIR else _RELER_EM),
            }
            for (iid, ext), r in leituras.items()
        ]
    )
    async with session_scope() as s:
        await s.execute(
            novas.on_conflict_do_update(
                index_elements=[FlexTagLeitura.integration_id, FlexTagLeitura.external_id],
                set_={
                    # Leitura que falhou não apaga a anterior.
                    "observado": func.coalesce(novas.excluded.observado, FlexTagLeitura.observado),
                    "reler_em": novas.excluded.reler_em,
                },
            )
        )
    return len(leituras)
