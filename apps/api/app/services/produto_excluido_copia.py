"""07/12/2026 (M-618): o produto excluído no cadastro do ERP fica "E" na cópia products.

Pedido do dono (Prévia 113): "Não pode acontecer de apagar um produto na tabela de produto e eles
continuarem ativos em outras tabelas, pois as tabelas são reflexo da tabela de produto." Excluir no
Estoque › Produtos (lixeira ou API, product.delete) só marca "deleted" no cadastro do ERP; a cópia
products continuava "A" ou "I" (ex.: z2828) e o "E" só vinha quando o Bling dizia que apagou.

"Está deleted no cadastro" = a MESMA leitura da Compras (M-615): o CSV de produtos do ERP
(`importacao_estoque.situacoes_do_erp`) com a regra dela (`excluidos_do_erp`: marcado "deleted" e
sem outro registro vivo com o mesmo código). O código vale com a tag, sem diferenciar maiúscula
(dg115.ci ≠ dg115.sp). Leitura que falha: nada é marcado.

1. `marcar_na_copia(codigos, *, simular=False)` — a parte "copia_products" da M-617 (logo depois
   de cada exclusão): confere de novo, na hora, no cadastro e põe "E" nas linhas da cópia desses
   códigos que ainda não são "E" (todas as linhas do código, de qualquer dono). Código que não
   está "deleted" não muda. Nada é apagado. Idempotente: o mesmo código de novo (a rede de
   segurança, outra volta do vigia) não acha o que mudar. "E" publica 0 em todos os anúncios do
   produto (estoque_familia.saldo_publicavel): os marcados com anúncio vão para a fila de envio na
   hora. Por isso a marcação fica atrás da chave `copia_marca_excluido_do_erp` (config.py), que
   nasce DESLIGADA: desligada, a função só simula e escreve no log o que faria.
2. A trava (`segurados` / `pode_voltar`, o ponto único): a leitura diária e a sincronização não
   trocam esse "E" por "A" ou "I" enquanto o código estiver "deleted" no cadastro (nem a leitura
   diária reativa o "I" dele). Vale sempre, com a chave desligada também: só impede a volta. Quem
   grava products.situacao (revisto em 07/12/2026):
     - sync_orchestrator: `_marcar_excluido` (→ E) e `_reviver_se_voltou` (E → A/I: TRAVA) — a
       sincronização (envio de estoque, aviso do Bling, varredura) e a reconferência do "E" sem
       vínculo (`_excluido_sem_vinculo`) passam por ele;
     - refresh_bling_stock._reconcile_excluidos: → E; o "E" que reaparece na lista do Bling
       (E → A: TRAVA); o preenchimento da situação vazia só mexe em NULL;
     - bling_produtos_novos (a leitura diária): `_reativar` (I/E → A: TRAVA) e
       `_inativar_quem_saiu` (só A → I);
     - produto novo nasce "A" (bling_product_create, import_product_bling_create, produto_copiar):
       código que já está na cópia não nasce de novo. produto_copiar_linha.reaproveitar (a pessoa
       que copia um produto para um código livre reaproveita a linha "E") é ação de pessoa: fica;
     - esta mudança (→ E).
   Para o código que NÃO está "deleted" nada muda: a trava só lê o cadastro quando alguém ia tirar
   um "E" (ou reativar um "I") — e confere de novo antes de soltar.
3. A limpeza única (`planejar` + `aplicar`, pelo scripts/produtos_excluidos_copia_m618): todos os
   códigos "deleted" no cadastro que não estão "E" na cópia. Simula por padrão; só grava com
   --gravar.
4. 07/12/2026 (M-618, revisão): a rede de segurança (`rede_de_seguranca`, cron de 1 h no worker
   default), só com a chave ligada: o mesmo plano da limpeza sobre todos os excluídos do cadastro
   — pega o que a parte da M-617 não marcou (chave desligada na hora, a M-617 desistiu). Leitura
   que falha devolve "erp_fora", o texto que a M-617 já manda de novo.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Integration, IntegrationPlatform, Product, ProductLink

logger = structlog.get_logger()

SITUACAO_E = "E"
# O que a trava guarda da leitura do cadastro (a sincronização pergunta a cada produto "E").
CACHE_SEGUNDOS = 60.0
# Antes de SOLTAR um "E" (o guardado diz que o código não está "deleted"), a trava relê o
# cadastro se o guardado tiver mais que isto: o código pode ter sido excluído agora há pouco, e o
# envio que zera os anúncios relê o Bling (que ainda diz "ativo") logo depois da marcação.
CONFIRMA_SEGUNDOS = 5.0
# A leitura falhou (ERP fora): a trava usa a última que deu certo por até isto; depois, como antes
# (nada é segurado).
VALIDADE_DA_ULTIMA = 3600.0
# 07/12/2026 (M-618): o cadastro do ERP não respondeu (nada mudou). É o MESMO texto do acerto da
# Vendas (pricing/linhas_do_cadastro_acerto.ERP_FORA), que a M-617 (produtos_excluidos._de_novo)
# já reconhece e devolve o lote ao vigia: ligada numa linha, esta parte também volta. (Antes era
# "sem_cadastro", que a M-617 não conhece: o código ficava como visto e nunca mais voltava.)
ERP_FORA = "erp_fora"
# A situação que a parte da M-617 trata como "não deu agora, mande de novo".
TENTA_DE_NOVO = frozenset({ERP_FORA})
# O envio do estoque (job SYNC_PRODUCT) dos marcados.
TRIGGER_ENVIO = "produto_excluido_erp"
# O Histórico (Sistema › Histórico) guarda a marcação como do sistema, na tela Produtos.
ROTA_HISTORICO = "/api/products"
_PEDACO = 1000  # códigos/ids por consulta


def chave(codigo: object) -> str:
    """O código como a regra compara: sem espaços em volta, minúsculo (a tag fica)."""
    return str(codigo or "").strip().lower()


def _unicos(codigos: Iterable[object]) -> list[str]:
    out: dict[str, None] = {}
    for c in codigos or ():
        k = chave(c)
        if k:
            out.setdefault(k, None)
    return list(out)


def _pedacos(itens: Sequence, n: int = _PEDACO) -> Iterable[Sequence]:
    for i in range(0, len(itens), n):
        yield itens[i : i + n]


# --------------------------------------------------------------- a leitura do cadastro (M-615)


@dataclass(frozen=True)
class _Leitura:
    lido_em: float  # time.monotonic()
    codigos: frozenset[str] | None  # None = a leitura falhou


_guardada: _Leitura | None = None
_ultima_boa: _Leitura | None = None
_trava_da_leitura: tuple[object, asyncio.Lock] | None = None


def limpar_cache() -> None:
    """Esquece as leituras guardadas (os testes começam sem elas)."""
    global _guardada, _ultima_boa, _trava_da_leitura
    _guardada = _ultima_boa = None
    _trava_da_leitura = None


def _uma_leitura_por_vez() -> asyncio.Lock:
    """Uma leitura do CSV por vez neste processo (a sincronização em paralelo pergunta junto)."""
    global _trava_da_leitura
    loop = asyncio.get_running_loop()
    if _trava_da_leitura is None or _trava_da_leitura[0] is not loop:
        _trava_da_leitura = (loop, asyncio.Lock())
    return _trava_da_leitura[1]


async def _cadastro() -> list | None:
    """O cadastro do ERP pela leitura da M-615 (o CSV de produtos). None = a leitura falhou."""
    # Tardio: importacao_estoque puxa produto_regras, pricing e a Compras inteira.
    from app.services import importacao_estoque as est

    return await est.situacoes_do_erp()


def _guardada_serve(idade_maxima: float) -> tuple[bool, frozenset[str] | None]:
    g = _guardada
    if g is None:
        return False, None
    idade = time.monotonic() - g.lido_em
    if g.codigos is not None and idade <= idade_maxima:
        return True, g.codigos
    # Falhou há pouco: não espera o ERP de novo agora (a leitura espera até 15 s).
    if g.codigos is None and idade_maxima > 0 and idade < CACHE_SEGUNDOS:
        return True, None
    return False, None


async def excluidos_no_cadastro(*, idade_maxima: float | None = None) -> frozenset[str] | None:
    """Os códigos (`chave`) marcados "deleted" no cadastro do ERP, pela regra da M-615
    (`importacao_estoque.excluidos_do_erp`). Lê de novo se a leitura guardada tiver mais que
    `idade_maxima` segundos (None = CACHE_SEGUNDOS; 0 = sempre lê). None = a leitura falhou."""
    global _guardada, _ultima_boa
    if idade_maxima is None:
        idade_maxima = CACHE_SEGUNDOS
    serve, codigos = _guardada_serve(idade_maxima)
    if serve:
        return codigos
    async with _uma_leitura_por_vez():
        # Outra pergunta leu enquanto esta esperava a vez.
        serve, codigos = _guardada_serve(idade_maxima)
        if serve:
            return codigos
        cadastro = await _cadastro()
        if cadastro is None:
            _guardada = _Leitura(time.monotonic(), None)
            return None
        from app.services import importacao_estoque as est

        codigos = est.excluidos_do_erp(cadastro, (), ())[0]
        _guardada = _ultima_boa = _Leitura(time.monotonic(), codigos)
        return codigos


def _ultima_valida() -> frozenset[str]:
    u = _ultima_boa
    if u is None or u.codigos is None or time.monotonic() - u.lido_em > VALIDADE_DA_ULTIMA:
        return frozenset()
    return u.codigos


# --------------------------------------------------------------- item 2: a trava (ponto único)


async def segurados(skus: Iterable[str | None]) -> frozenset[str]:
    """Dos códigos dados, os (`chave`) que estão "deleted" no cadastro do ERP: a leitura diária e
    a sincronização não tiram o "E" deles (nem reativam o "I"). Quem chama só pergunta quando ia
    mudar a situação — para o código que não está "deleted", a resposta é vazia e nada muda.

    O "deleted" guardado (até 60 s) já segura; o "não está deleted" é conferido de novo
    (CONFIRMA_SEGUNDOS) antes de soltar. Leitura que falha: vale a última boa (até
    VALIDADE_DA_ULTIMA); sem ela, nada é segurado (como antes)."""
    pedidos = set(_unicos(skus))
    if not pedidos:
        return frozenset()
    guardados = await excluidos_no_cadastro()
    segura = pedidos & (guardados or frozenset())
    resto = pedidos - segura
    if resto and guardados is not None:
        agora = await excluidos_no_cadastro(idade_maxima=CONFIRMA_SEGUNDOS)
        segura |= resto & (agora if agora is not None else _ultima_valida())
    elif resto:
        segura |= resto & _ultima_valida()
    if segura:
        logger.info(
            "copia_excluido_no_erp_segura_situacao", n=len(segura), codigos=sorted(segura)[:20]
        )
    return frozenset(segura)


async def pode_voltar(sku: str | None) -> bool:
    """False = o código está "deleted" no cadastro do ERP: a situação dele na cópia não sai do
    "E" (e o "I" não vira "A") pela leitura diária nem pela sincronização."""
    return not await segurados([sku])


# --------------------------------------------------------------- itens 1 e 3: o plano e a gravação


@dataclass
class Linha:
    """Uma linha da cópia products que vai para "E", com o efeito nos anúncios dela."""

    id: UUID
    user_id: UUID
    sku: str
    situacao: str | None
    estoque: int
    anuncios: int = 0  # anúncios vivos (fora do Bling, não encerrados, conta não arquivada)
    a_zero: int = 0  # desses, os que hoje mostram mais que 0 (vão a 0)
    unidades: int = 0  # o que esses mostram hoje (saem da loja)
    ultimo_na_loja: int = 0  # o último número que o DaVinci sabe em cada anúncio vivo, somado


@dataclass
class Plano:
    pedidos: list[str] = field(default_factory=list)
    excluidos: list[str] = field(default_factory=list)  # dos pedidos, os "deleted" no cadastro
    nao_excluidos: list[str] = field(default_factory=list)  # não estão "deleted": não mudam
    ja_e: list[str] = field(default_factory=list)  # todas as linhas já "E"
    sem_copia: list[str] = field(default_factory=list)  # "deleted" sem linha na cópia
    marcar: list[Linha] = field(default_factory=list)
    # Estoque somado por família: unidades dos marcados (ativos) que deixam de somar nos anúncios
    # dos outros lotes, e quantos anúncios vivos desses outros lotes há.
    familia_unidades: int = 0
    familia_anuncios: int = 0

    @property
    def anuncios(self) -> int:
        return sum(ln.anuncios for ln in self.marcar)

    @property
    def anuncios_a_zero(self) -> int:
        return sum(ln.a_zero for ln in self.marcar)

    @property
    def unidades_a_zero(self) -> int:
        return sum(ln.unidades for ln in self.marcar)

    @property
    def ultimo_na_loja(self) -> int:
        return sum(ln.ultimo_na_loja for ln in self.marcar)

    def por_situacao(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for ln in self.marcar:
            out[ln.situacao or "vazia"] += 1
        return dict(sorted(out.items()))

    def como_dict(self) -> dict:
        return {
            "pedidos": len(self.pedidos),
            "excluidos_no_cadastro": len(self.excluidos),
            "nao_excluidos": self.nao_excluidos[:50],
            "ja_e": len(self.ja_e),
            "sem_copia": len(self.sem_copia),
            "a_marcar": len(self.marcar),
            "a_marcar_por_situacao": self.por_situacao(),
            "codigos": [ln.sku for ln in self.marcar][:50],
            "anuncios": self.anuncios,
            "anuncios_a_zero": self.anuncios_a_zero,
            "unidades_a_zero": self.unidades_a_zero,
            "ultimo_na_loja": self.ultimo_na_loja,
            "familia_unidades": self.familia_unidades,
            "familia_anuncios": self.familia_anuncios,
        }


def _vivos(*condicoes):
    """Os vínculos que recebem envio de estoque: fora do Bling, não encerrados, conta ativa."""
    return (
        select(ProductLink)
        .join(Integration, Integration.id == ProductLink.integration_id)
        .where(
            ProductLink.platform != IntegrationPlatform.BLING,
            ProductLink.morto_desde.is_(None),
            Integration.archived_at.is_(None),
            *condicoes,
        )
    )


async def planejar(
    session: AsyncSession, codigos: Iterable[str], excluidos: frozenset[str]
) -> Plano:
    """O que a marcação faria (só lê): dos `codigos`, os "deleted" no cadastro (`excluidos`,
    pela `chave`) e as linhas deles na cópia que ainda não são "E", com o efeito nos anúncios."""
    from app.services import estoque_familia, estoque_virtual, saldo_lojas_erp

    plano = Plano(pedidos=_unicos(codigos))
    plano.excluidos = [c for c in plano.pedidos if c in excluidos]
    plano.nao_excluidos = [c for c in plano.pedidos if c not in excluidos]
    if not plano.excluidos:
        return plano
    por_codigo: dict[str, list[Product]] = defaultdict(list)
    for pedaco in _pedacos(plano.excluidos):
        for p in (
            await session.execute(
                select(Product).where(func.lower(func.btrim(Product.sku)).in_(list(pedaco)))
            )
        ).scalars():
            por_codigo[chave(p.sku)].append(p)
    produtos: dict[UUID, Product] = {}
    for c in plano.excluidos:
        linhas = por_codigo.get(c)
        if not linhas:
            plano.sem_copia.append(c)
            continue
        vivas = [p for p in linhas if p.situacao != SITUACAO_E]
        if not vivas:
            plano.ja_e.append(c)
            continue
        for p in sorted(vivas, key=lambda x: str(x.id)):
            produtos[p.id] = p
            plano.marcar.append(
                Linha(p.id, p.user_id, p.sku, p.situacao, max(0, int(p.stock or 0)))
            )
    if not produtos:
        return plano

    # O efeito nos anúncios: o número de hoje (o mesmo do envio, com a família e o virtual) vai
    # a 0 em cada anúncio vivo do produto.
    por_id = {ln.id: ln for ln in plano.marcar}
    cache: dict[str, int] = {}
    ids = list(produtos)
    for pedaco in _pedacos(ids):
        for link in (
            await session.execute(_vivos(ProductLink.product_id.in_(list(pedaco))))
        ).scalars():
            ln = por_id[link.product_id]
            ln.anuncios += 1
            ln.ultimo_na_loja += max(0, int(link.stock or 0))
            try:
                qty, _ = await estoque_virtual.numero_para_o_anuncio(
                    session, produtos[link.product_id], link, cache=cache
                )
            except saldo_lojas_erp.SemRegistroNoEstoqueError:
                qty = 0  # M-705, Ligado: sem registro no Estoque o anúncio não recebe nada
            if qty > 0:
                ln.a_zero += 1
                ln.unidades += qty

    # Estoque somado por família: o ativo marcado deixa de somar nos anúncios dos outros lotes.
    marcados = {chave(p.sku) for p in produtos.values()}
    somam = [
        p
        for p in produtos.values()
        if p.situacao == "A" and (p.stock or 0) > 0 and estoque_familia.familia_ligada(p.sku)
    ]
    if somam:
        irmaos_de = {
            p.id: [s for s in estoque_familia.irmaos(p.sku) if s not in marcados] for p in somam
        }
        nomes = sorted({s for lista in irmaos_de.values() for s in lista})
        if nomes:
            vivos_por_sku: dict[str, int] = defaultdict(int)
            for sku, n in (
                await session.execute(
                    select(func.lower(Product.sku), func.count(ProductLink.id))
                    .join(ProductLink, ProductLink.product_id == Product.id)
                    .join(Integration, Integration.id == ProductLink.integration_id)
                    .where(
                        func.lower(Product.sku).in_(nomes),
                        Product.situacao == "A",
                        ProductLink.platform != IntegrationPlatform.BLING,
                        ProductLink.morto_desde.is_(None),
                        Integration.archived_at.is_(None),
                    )
                    .group_by(func.lower(Product.sku))
                )
            ).all():
                vivos_por_sku[sku] += int(n)
            contados: set[str] = set()
            for p in somam:
                outros = [s for s in irmaos_de[p.id] if vivos_por_sku.get(s)]
                if outros:
                    plano.familia_unidades += int(p.stock or 0)
                    for s in outros:
                        if s not in contados:
                            contados.add(s)
                            plano.familia_anuncios += vivos_por_sku[s]
    return plano


def _acao(n: int) -> str:
    alvo = "um produto excluído" if n == 1 else f"{n} produtos excluídos"
    return f"Marcou como Excluído {alvo} na tabela de produtos (M-618)"


async def aplicar(session: AsyncSession, plano: Plano, *, enviar: bool = True) -> list[tuple]:
    """Grava o "E" nas linhas do plano que AINDA não são "E" (outra volta pode ter feito antes:
    nada muda de novo), com o Histórico como do sistema, e faz o commit. Depois põe na fila o
    envio do estoque (0) dos marcados que têm anúncio vivo (`enviar`). Devolve (id, dono, código)
    dos que mudaram agora."""
    from app.historico import sistema as historico_sistema

    ids = [ln.id for ln in plano.marcar]
    if not ids:
        return []
    req_id = uuid4()
    await historico_sistema.marcar(session, req_id)
    feitos: list[tuple] = []
    for pedaco in _pedacos(ids):
        feitos += (
            await session.execute(
                update(Product)
                .where(Product.id.in_(list(pedaco)), Product.situacao.is_distinct_from(SITUACAO_E))
                .values(situacao=SITUACAO_E, updated_at=func.now())
                .returning(Product.id, Product.user_id, Product.sku)
                .execution_options(synchronize_session=False)
            )
        ).all()
    if feitos:
        await historico_sistema.registrar(
            session, req_id, metodo="POST", rota=ROTA_HISTORICO, acao=_acao(len(feitos))
        )
    await historico_sistema.desmarcar(session)
    await session.commit()
    feitos = [(r[0], r[1], r[2]) for r in feitos]
    if feitos:
        logger.info(
            "copia_excluido_no_erp_marcado",
            n=len(feitos),
            codigos=[sku for _i, _d, sku in feitos][:50],
        )
    if enviar and feitos:
        com_anuncio = {ln.id for ln in plano.marcar if ln.anuncios}
        await _enfileirar(session, [f for f in feitos if f[0] in com_anuncio])
    return feitos


async def _enfileirar(session: AsyncSession, feitos: list[tuple]) -> int:
    """O envio do estoque (0) dos marcados, pelo mesmo caminho do refresh que rebaixa para 'E'
    (refresh_bling_stock._enfileirar_envio: um job SYNC_PRODUCT por produto, na fila de sync).
    O envio relê o Bling antes; a trava (`segurados`) mantém o "E"."""
    if not feitos:
        return 0
    from app.services.refresh_bling_stock import _enfileirar_envio

    por_dono: dict[UUID, list[tuple]] = defaultdict(list)
    for pid, dono, sku in feitos:
        por_dono[dono].append((pid, dono, sku))
    total = 0
    for dono, lista in por_dono.items():
        total += await _enfileirar_envio(session, lista, dono, TRIGGER_ENVIO)
    return total


# --------------------------------------------------------------- item 1: a função pública


async def marcar_na_copia(codigos: list[str], *, simular: bool = False) -> dict:
    """M-618, a parte "copia_products" da M-617 (logo depois de cada exclusão no cadastro): os
    `codigos` (com a tag, sem diferenciar maiúscula) que estão "deleted" no cadastro do ERP —
    conferido de novo agora — ficam "E" na cópia products; os outros não mudam. Nada é apagado.
    Idempotente. Com a chave `copia_marca_excluido_do_erp` desligada (o padrão) ou `simular`,
    só calcula e escreve no log o que faria.

    Devolve um dict com "situacao": "vazio" (sem código), "erp_fora" (o cadastro não respondeu:
    nada mudou; mande de novo — TENTA_DE_NOVO, o mesmo texto do acerto da Vendas), "nada_a_fazer"
    (nenhuma linha a mudar), "simulado", "desligada" (a chave desligada: só simulou) ou
    "marcado"; e os números do plano (`Plano.como_dict`). O que ficar para trás (a chave
    desligada, a M-617 que desistiu), a `rede_de_seguranca` marca quando a chave estiver ligada."""
    lista = _unicos(codigos)
    ligada = bool(get_settings().copia_marca_excluido_do_erp)
    if not lista:
        return {"situacao": "vazio", "chave": ligada}
    excluidos = await excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None:
        logger.warning("copia_excluido_no_erp_erp_fora", pedidos=len(lista), codigos=lista[:20])
        return {"situacao": ERP_FORA, "chave": ligada, "pedidos": len(lista)}
    return await _marcar(lista, excluidos, simular=simular, ligada=ligada)


async def _marcar(
    lista: list[str], excluidos: frozenset[str], *, simular: bool, ligada: bool
) -> dict:
    """O plano dos códigos sobre a leitura `excluidos` e, com a chave `ligada` e sem `simular`,
    a gravação (o miolo de `marcar_na_copia` e da `rede_de_seguranca`)."""
    from app.db import session_scope

    async with session_scope() as session:
        plano = await planejar(session, lista, excluidos)
        marcados: list[tuple] = []
        if not plano.marcar:
            situacao = "nada_a_fazer"
        elif simular:
            situacao = "simulado"
        elif not ligada:
            situacao = "desligada"
        else:
            marcados = await aplicar(session, plano)
            situacao = "marcado"
    out = {"situacao": situacao, "chave": ligada, **plano.como_dict()}
    if situacao == "marcado":
        out["marcados"] = len(marcados)
    if plano.marcar or plano.nao_excluidos:
        logger.info("copia_excluido_no_erp", **out)
    return out


# --------------------------------------------------------------- a rede de segurança (cron de 1 h)


async def rede_de_seguranca() -> dict:
    """07/12/2026 (M-618): de hora em hora (cron `produtos_excluidos_copia_rede` do worker
    default), SÓ com a chave `copia_marca_excluido_do_erp` ligada: todos os códigos "deleted" no
    cadastro do ERP que ainda não são "E" na cópia passam para "E" (o mesmo plano da limpeza
    única). Pega o que a parte da M-617 não marcou: os excluídos enquanto a chave estava
    desligada, os que a M-617 desistiu de mandar de novo e os de antes do vigia começar (ele não
    trata os que já via na 1ª volta). Idempotente: no dia a dia não acha nada e não grava.

    Por isso, LIGAR a chave já marca, na 1ª volta, todos os excluídos que ainda não são "E" — o
    mesmo que o --gravar do script (ver a simulação dele antes de ligar).

    Chave desligada: nem lê o cadastro ("desligada"). Devolve o dict de `marcar_na_copia`
    ("erp_fora" se o cadastro não respondeu: a próxima volta tenta de novo)."""
    if not get_settings().copia_marca_excluido_do_erp:
        return {"situacao": "desligada", "chave": False}
    excluidos = await excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None:
        logger.warning("copia_excluido_no_erp_rede_erp_fora")
        return {"situacao": ERP_FORA, "chave": True}
    if not excluidos:
        return {"situacao": "nada_a_fazer", "chave": True, "excluidos_no_cadastro": 0}
    return await _marcar(sorted(excluidos), excluidos, simular=False, ligada=True)
