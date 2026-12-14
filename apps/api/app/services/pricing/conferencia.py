"""Conferência de preços da Tabela de Preços (02/11/2026).

Eduardo, tarefa "Melhorias na Tabela de Preços": botão só de administrador com
"% margem de erro" que compara o preço da Tabela com o preço do anúncio em
cada conta e marca (!) na célula quando passa da margem. Este job lê o preço
VIVO dos anúncios de um departamento e grava em `pricing_conferencia` (uma
linha por célula, o resultado da última conferência); a tela compara com a
margem que o administrador digitar.

Quais células e quais anúncios — EXATAMENTE os do envio:
  * as células do GET /api/pricing/grid do departamento (contas sem loja ou
    integração arquivada, coluna de catálogo só junto da base, cálculo com a
    conta base no catálogo), só as que mandariam preço (`celula_manda_preco`
    e preço calculado);
  * os anúncios do resolvedor do envio (`resolver_anuncios` com os argumentos
    do `push.push_one`: D3 só na conta com o catálogo ligado, e o anúncio de
    catálogo disputado por duas linhas fica de fora das duas). Sem anúncio →
    'sem_anuncio', com o motivo que o envio daria.

Leitura por integração (o catálogo lê pela integração da conta base), com o
leitor da plataforma (`conferencia_leitores.LEITORES`) e o cliente com a
renovação de token segura (`atendimento.clientes.cliente_da_integracao`). No
máximo 3 contas ao mesmo tempo, uma loja Shopee por vez (a cota de chamadas é
do partner-id), e nenhuma sessão do banco aberta durante a chamada ao
marketplace: tudo é carregado antes, e cada conta grava o seu pedaço numa
sessão nova assim que termina (o progresso aparece na tela). Grava só as
células cuja conta e linha ainda existem: excluir uma linha ou conta no meio
da leitura leva só as células dela. Plataforma sem leitor → 'nao_suportada';
a conta inteira falhou (token, acesso) → 'erro_conta' e o job segue com as
outras.

A conferência anterior do departamento fica até esta terminar: cada célula é
substituída quando a sua conta é lida, e só no fim, com sucesso, saem as que
não mandam mais preço. A que não terminou — passou do prazo
('tempo_esgotado') ou foi cancelada de fora, deploy/reinício do worker
('interrompida') — deixa as células não lidas com a leitura anterior.

Só no servidor (`conferencia_liberada`): o refresh token do ML e da Shopee é
de uso único, e o banco local pode ter as credenciais da produção — uma
leitura daqui renovaria o token e derrubaria a loja lá.

M-14, 18/11/2026 (botão "Atualizar ▾" da Tabela): o job pode trazer
`contas` no payload (ids das colunas). Aí só as células dessas contas são
lidas e gravadas, e a limpeza do fim só mexe nelas — o resultado das outras
contas do departamento fica como estava. Sem `contas`, o departamento inteiro.
Revisão M-14: a parcial vira o último job do departamento (a data e o ícone
laranja da linha Conferir), então ela leva adiante o aviso das contas que não
releu: o `contas_com_erro` dela começa com os da última conferência que
terminou bem, menos as contas desta (`_avisos_que_ficam`). Cada aviso guarda
as colunas (`contas`) das células que a integração não leu.

M-15, 18/11/2026: conferir UMA célula (`conferir_celula`, o clique no cartão
vermelho). Monta só aquela célula com as mesmas regras (`montar_celulas` com
`so_celula`), lê só os anúncios vinculados dela e grava só a linha dela, com
`job_id` NULL: não mexe no job nem na data da última conferência do
departamento. Leitura que falhou não grava nada (a célula fica com a leitura
anterior). Com uma conferência do departamento rodando, a gravação dela não
passa por cima da célula conferida sozinha depois que aquela conta começou a
ser lida (`lido_desde` no `_gravar`): dado mais antigo não sobrescreve o novo.
Nem a limpeza do fim a apaga quando ela foi conferida depois que as células
do job foram montadas (`desde` no `_limpar_celulas_que_sairam`).

23/11/2026 (auditoria dos cartões vermelhos, item 7): a marca "o último envio
de preço deu erro" (cell_status `error`) só saía num envio com sucesso — os
TikTok eron/barbosa/jlas ficaram com ela desde 10/09, com a conferência lendo
o preço igual ao da Tabela. Agora a leitura que acha TODOS os anúncios da
célula com o preço IGUAL ao da Tabela tira a marca vencida
(`tirar_erro_de_envio_vencido`), como o "sem anúncio vinculado" de 19/11.
(Revisão de 23/11: dentro da margem não basta — ver `preco_confere`.)
"""

from __future__ import annotations

import asyncio
import importlib
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import structlog
from arq.jobs import Job as ArqJob
from arq.jobs import JobStatus as ArqJobStatus
from sqlalchemy import and_, bindparam, delete, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app import worker_pool
from app.config import get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    CellStatus,
    Integration,
    IntegrationPlatform,
    Listing,
    PricingAccount,
    PricingConferencia,
    PricingOverride,
    PricingProduct,
    Product,
    ProductLink,
)
from app.models.pricing_conferencia import (
    SITUACAO_CONFERIDA,
    SITUACAO_ERRO_CONTA,
    SITUACAO_NAO_SUPORTADA,
    SITUACAO_SEM_ANUNCIO,
    SITUACOES,
)
from app.services import vinculo_saude
from app.services.atendimento.clientes import cliente_da_integracao
from app.services.estoque_familia import chave_familia, irmaos
from app.services.pricing import conferencia_leitores, preco_variacao
from app.services.pricing.anuncios import (
    BLOQUEIO_SO_CATALOGO,
    CANAL_CATALOGO,
    CANAL_KIT,
    TEXTO_BLOQUEIO,
    Resolucao,
    celula_manda_preco,
    kit_pula_catalogo,
    resolver_anuncios,
    separar_anuncios_disputados,
    texto_bloqueio_envio,
)
from app.services.pricing.calc import calculate
from app.services.pricing.conferencia_leitores import Leitor, LeituraAnuncio
from app.services.pricing.estoque_linha import produto_ativo
from app.services.pricing.linha_sucata import eh_linha_sucata, linhas_sucata
from app.services.pricing.push import (
    _resolve_product_type,
    bases_com_catalogo_ligado,
    integracoes_com_marca_lida,
    linhas_do_departamento,
)
from app.services.pricing.sku_match import variants_of

logger = structlog.get_logger()

# Um módulo por plataforma, cada um registra o seu leitor ao ser importado.
# Import tolerante: o que ainda não existe deixa a plataforma "não suportada".
PACOTE_DOS_LEITORES = "app.services.pricing"
MODULOS_DE_LEITOR = (
    "conferencia_ml",
    "conferencia_amazon",
    "conferencia_shopee",
    "conferencia_tiktok",
)

# O leitor da Amazon endereça o anúncio pelo SKU do PRODUTO vinculado, como o
# envio (`conferencia_amazon.sku_do_envio`): o núcleo põe o SKU em cada vínculo.
ATRIBUTO_SKU_DO_PRODUTO = "sku_do_produto"
# M-31: o TikTok nem sempre diz na leitura se o produto está à venda (SKU em
# promoção não passa pelo GET do produto). O núcleo põe em cada vínculo do
# TikTok o status guardado na lista de anúncios importados (`listings`), e o
# leitor usa quando a leitura não disse (`conferencia_tiktok`, mesmo nome).
ATRIBUTO_SITUACAO_TIKTOK = "situacao_tiktok"

CONTAS_AO_MESMO_TEMPO = 3
# Plataformas lidas uma loja por vez: a cota de chamadas da Shopee é do
# partner-id (a mesma do resto do sistema), não da loja.
UMA_LOJA_POR_VEZ = frozenset({"shopee"})
# Teto do job no arq (`worker.py`: func(conferir_precos_run, timeout=3600)) e
# o prazo próprio, antes dele: quem passa do prazo é 'tempo_esgotado'; o
# cancelamento que chega de fora antes disso é deploy ou reinício do worker
# ('interrompida').
TETO_DO_ARQ_S = 3600
FOLGA_ANTES_DO_TETO_S = 100
PRAZO_S = TETO_DO_ARQ_S - FOLGA_ANTES_DO_TETO_S
# Sinal de vida do job (o `background_jobs_gc` e a trava abaixo olham isto).
BATIMENTO_S = 60
# Job "rodando" sem sinal de vida há mais que isto morreu (deploy, worker caiu).
SEM_SINAL = timedelta(minutes=5)
# Job "pendente" mais velho que isto nunca vai ser pego (o teto do job é 1 h).
PENDENTE_ESQUECIDO = timedelta(hours=2)
# Job "pendente" há mais que isto já devia ter começado: pergunta ao arq se ele
# ainda está na fila (o worker no código velho, sem a função, descarta o job
# na hora com "function not found" e a linha daqui ficaria 'pending' por 2 h).
PENDENTE_SUSPEITO = timedelta(minutes=10)
# Status do job no arq que quer dizer "não vai mais rodar": terminou sem passar
# pelo `_comecar` ou sumiu da fila (o resultado só fica 1 h, `keep_result`).
STATUS_ARQ_SEM_VOLTA = frozenset({ArqJobStatus.complete, ArqJobStatus.not_found})
# A consulta ao Redis não pode prender o GET da tela.
CONSULTA_AO_ARQ_S = 3
# A mesma trava no clique e no começo do job: uma conferência por departamento.
TRAVA = "conferir_precos"
MOTIVO_MAX = 200

ERRO_SO_NO_SERVIDOR = "so_no_servidor"
ERRO_DEPARTAMENTO = "invalid_department"
ERRO_EM_ANDAMENTO = "conferencia_em_andamento"
ERRO_TEMPO = "tempo_esgotado"
ERRO_INTERROMPIDA = "interrompida"
ERRO_WORKER_NAO_EXECUTOU = "worker_nao_executou"

MOTIVO_SEM_INTEGRACAO = "conta sem integração"
MOTIVO_SEM_VINCULO = "sem anúncio vinculado"
MOTIVO_SEM_LEITURA = "sem leitura"
MOTIVO_FALHA_AO_GRAVAR = "falha ao gravar o resultado"
MOTIVO_VINCULO_MORTO = "vínculo marcado como morto"

# M-324 (03/12/2026): chaves do anúncio fora do ar só por falta de estoque.
# `sem_estoque`, `vinculo_id` (só no True) e `sem_estoque_porque` (só no
# False) são gravados; `estoque_produto` só existe na resposta (GET e célula).
CHAVE_SEM_ESTOQUE = "sem_estoque"
CHAVE_SEM_ESTOQUE_PORQUE = "sem_estoque_porque"
CHAVE_VINCULO = "vinculo_id"
CHAVE_ESTOQUE_PRODUTO = "estoque_produto"


class DepartamentoInvalidoError(ValueError):
    """O slug não é de nenhuma aba (segmento raiz)."""


class CelulaEmConferenciaError(RuntimeError):
    """Esta célula já está sendo conferida sozinha (dois cliques seguidos)."""


class LeituraDaCelulaFalhouError(RuntimeError):
    """A leitura da célula falhou (token, acesso, leitor): nada foi gravado.
    `tem_vinculo`: a marca "sem anúncio vinculado" não vale nesta célula (já
    tirada antes da leitura) — a tela tira também no ramo de erro."""

    def __init__(self, motivo: str, *, tem_vinculo: bool = False) -> None:
        super().__init__(motivo)
        self.tem_vinculo = tem_vinculo


# M-15: as células sendo conferidas sozinhas neste processo (conta, linha).
# A tela já não deixa clicar duas vezes; isto segura o segundo pedido que
# chegar mesmo assim.
_CELULAS_EM_CONFERENCIA: set[tuple[UUID, UUID]] = set()


@dataclass(slots=True)
class Celula:
    conta: PricingAccount
    produto: PricingProduct
    preco: Decimal
    integracao: Integration | None = None
    links: list[ProductLink] = field(default_factory=list)
    # Já decidida na montagem (sem_anuncio / nao_suportada); None = ler.
    situacao: str | None = None
    motivo: str | None = None
    # O envio de hoje NÃO gravaria "sem anúncio vinculado" (no_link) nesta
    # célula: o resolvedor achou anúncio (com ou sem leitor de preço), ou só
    # anúncio de catálogo (kit com a D3), ou é a coluna Catálogo (que tem
    # bloqueio próprio e nunca grava no_link) — ver `push.push_one`. Uma marca
    # no_link gravada antes já não vale (`tirar_sem_vinculo_vencido`).
    tem_vinculo: bool = False


@dataclass(slots=True)
class Grupo:
    """Uma integração a ler: as células dela e os vínculos, sem repetir."""

    integracao: Integration
    plataforma: str
    celulas: list[Celula] = field(default_factory=list)
    links: list[ProductLink] = field(default_factory=list)


@dataclass(slots=True)
class Desfecho:
    lidos: int = 0
    # A conta inteira falhou na leitura (vira 'erro_conta').
    erro: str | None = None
    gravou: bool = True
    # Células gravadas (as de linha ou conta excluída no meio ficam de fora).
    gravadas: int = 0


@dataclass(slots=True)
class _Comeco:
    celulas: list[Celula]
    grupos: list[Grupo]
    leitores: dict[str, Leitor]
    # Situação das células gravadas já no começo (as que não precisam de leitura).
    imediatas: Counter[str]
    # M-14: só estas contas (do payload do job); None = o departamento inteiro.
    contas: frozenset[UUID] | None = None
    # Revisão M-14: na parcial, os avisos das contas que ela não relê.
    avisos_de_antes: list[dict[str, Any]] = field(default_factory=list)
    # Quando as células foram montadas: a conferida sozinha (M-15) depois
    # disso tem dado mais novo e a limpeza do fim não a apaga.
    inicio: datetime | None = None


def conferencia_liberada() -> bool:
    """A conferência chama os marketplaces: só no servidor (ver o topo)."""
    return get_settings().is_prod


def _agora() -> datetime:
    return datetime.now(UTC)


def _plataforma(integ: Integration) -> str:
    return getattr(integ.platform, "value", integ.platform)


def _motivo_curto(e: BaseException) -> str:
    return (str(e).strip() or type(e).__name__)[:MOTIVO_MAX]


def carregar_leitores() -> dict[str, Leitor]:
    """{plataforma: leitor} dos módulos de leitor que existem."""
    for nome in MODULOS_DE_LEITOR:
        modulo = f"{PACOTE_DOS_LEITORES}.{nome}"
        try:
            importlib.import_module(modulo)
        except ModuleNotFoundError as e:
            if e.name == modulo:
                logger.info("conferencia_leitor_ausente", modulo=nome)
            else:
                logger.exception("conferencia_leitor_quebrado", modulo=nome)
        except Exception:
            logger.exception("conferencia_leitor_quebrado", modulo=nome)
    return dict(conferencia_leitores.LEITORES)


# ------------------------------------------------------------ trava e estado


async def travar_departamento(session: AsyncSession, department: str) -> None:
    """Trava da transação: o clique e o começo do job não correm juntos."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"{TRAVA}:{department}"}
    )


def _vivo_em_sql(agora: datetime):
    return or_(
        and_(
            BackgroundJob.status == BackgroundJobStatus.PENDING,
            BackgroundJob.created_at >= agora - PENDENTE_ESQUECIDO,
        ),
        and_(
            BackgroundJob.status == BackgroundJobStatus.RUNNING,
            func.coalesce(
                BackgroundJob.last_heartbeat_at,
                BackgroundJob.started_at,
                BackgroundJob.created_at,
            )
            >= agora - SEM_SINAL,
        ),
    )


def job_vivo(job: BackgroundJob, *, agora: datetime | None = None) -> bool:
    """O job pendente/rodando ainda vai terminar? (mesma regra da trava)"""
    agora = agora or _agora()
    if job.finished_at is not None:
        return False
    if job.status == BackgroundJobStatus.PENDING:
        return job.created_at >= agora - PENDENTE_ESQUECIDO
    if job.status == BackgroundJobStatus.RUNNING:
        sinal = job.last_heartbeat_at or job.started_at or job.created_at
        return sinal >= agora - SEM_SINAL
    return False


async def worker_nao_executou(job: BackgroundJob, *, agora: datetime | None = None) -> bool:
    """O job está 'pending' há mais de PENDENTE_SUSPEITO e o arq diz que ele
    não vai rodar? (o worker_sync no código velho, sem a função, dá "function
    not found" sem chamar o job; ou o job sumiu da fila). Sem resposta do
    Redis = não sabe (False): vale a regra de sempre (PENDENTE_ESQUECIDO)."""
    agora = agora or _agora()
    if (
        job.status != BackgroundJobStatus.PENDING
        or job.finished_at is not None
        or not job.arq_job_id
        or job.created_at > agora - PENDENTE_SUSPEITO
    ):
        return False
    try:
        async with asyncio.timeout(CONSULTA_AO_ARQ_S):
            pool = await worker_pool.get_arq_sync_pool()
            situacao = await ArqJob(
                job.arq_job_id, pool, _queue_name=worker_pool.ARQ_SYNC_QUEUE
            ).status()
    except Exception as e:  # noqa: BLE001 — Redis fora: a regra de sempre
        logger.warning("conferencia_arq_sem_resposta", job_id=str(job.id), erro=_motivo_curto(e))
        return False
    if situacao not in STATUS_ARQ_SEM_VOLTA:
        return False
    logger.warning(
        "conferencia_worker_nao_executou",
        job_id=str(job.id),
        arq_job_id=job.arq_job_id,
        status_arq=getattr(situacao, "value", situacao),
    )
    return True


async def baixar_se_nao_executou(session: AsyncSession, job: BackgroundJob) -> bool:
    """O job pendente que o worker descartou sem rodar (`worker_nao_executou`)
    vira FAILED 'worker_nao_executou' — só se ainda estiver pendente. True = o
    job não segura mais ninguém. O commit é de quem chama; se o job rodar
    depois mesmo assim, o `_comecar` o barra (não está mais 'pending')."""
    if not await worker_nao_executou(job):
        return False
    agora = _agora()
    await session.execute(
        update(BackgroundJob)
        .where(
            BackgroundJob.id == job.id,
            BackgroundJob.status == BackgroundJobStatus.PENDING,
            BackgroundJob.finished_at.is_(None),
        )
        .values(
            status=BackgroundJobStatus.FAILED,
            error=ERRO_WORKER_NAO_EXECUTOU,
            finished_at=agora,
        )
        .execution_options(synchronize_session=False)
    )
    # O estado de verdade (outro clique pode ter mexido no meio).
    await session.refresh(job)
    return job.finished_at is not None


async def job_em_andamento(
    session: AsyncSession,
    department: str,
    *,
    exceto: UUID | None = None,
    perguntar_ao_arq: bool = False,
) -> BackgroundJob | None:
    """A conferência pendente/rodando (e viva) deste departamento, se houver.
    `perguntar_ao_arq` (o clique): a pendente que o worker descartou sem rodar
    é dada como falha ali mesmo (`baixar_se_nao_executou`, o commit é de quem
    chama) e não segura o clique."""
    stmt = select(BackgroundJob).where(
        BackgroundJob.type == BackgroundJobType.CONFERIR_PRECOS,
        BackgroundJob.payload["department"].astext == department,
        BackgroundJob.finished_at.is_(None),
        _vivo_em_sql(_agora()),
    )
    if exceto is not None:
        stmt = stmt.where(BackgroundJob.id != exceto)
    vivos = (await session.execute(stmt.order_by(BackgroundJob.created_at.desc()))).scalars().all()
    for job in vivos:
        if perguntar_ao_arq and await baixar_se_nao_executou(session, job):
            continue
        return job
    return None


async def ultimo_job(
    session: AsyncSession, department: str, *, so_concluido: bool = False
) -> BackgroundJob | None:
    """O último job de conferência do departamento; `so_concluido`: o último
    que terminou bem (a tela usa os dois para saber que leitura ainda vale —
    a da conferência que parou no meio ou da conta que não gravou, não)."""
    stmt = select(BackgroundJob).where(
        BackgroundJob.type == BackgroundJobType.CONFERIR_PRECOS,
        BackgroundJob.payload["department"].astext == department,
    )
    if so_concluido:
        stmt = stmt.where(BackgroundJob.status == BackgroundJobStatus.SUCCEEDED)
    return (
        await session.execute(stmt.order_by(BackgroundJob.created_at.desc()).limit(1))
    ).scalar_one_or_none()


# ------------------------------------------------------------ automática

# 03/12/2026 (cartões vermelhos, "preciso dessas informações sempre
# atualizadas"): a conferência só rodava no clique — a completa mais nova do
# Celular era de 01/12. O cartão sai da leitura gravada: o anúncio que voltou
# a vender, o vínculo que o robô das 10h criou e o preço acertado no
# marketplace seguiam com o cartão até alguém clicar Atualizar. Agora o worker
# confere sozinho os departamentos da Tabela, um de cada vez
# (`worker._conferencia_automatica`): o mesmo job do botão, com a mesma
# trava — se já há uma rodando (o clique de alguém), aquele departamento fica
# para a próxima vez. A tela aberta acompanha pela consulta de 30 s e relê os
# cartões quando ela termina.
GATILHO_AUTOMATICO = "automatica"
NOME_DO_JOB = "conferir_precos_run"
ERRO_FILA = "fila_indisponivel"


async def enfileirar_automatica(department: str, dono: UUID) -> UUID | None:
    """Cria e enfileira a conferência inteira do departamento, como o botão
    Atualizar (`POST /conferencia`). None: fora do servidor ou já há uma em
    andamento. A fila fora do ar deixa o job `failed` (fila_indisponivel) e
    a exceção sobe para quem chama registrar."""
    if not conferencia_liberada():
        return None
    async with _db.SessionLocal() as s:
        await travar_departamento(s, department)
        if await job_em_andamento(s, department, perguntar_ao_arq=True) is not None:
            # A pendente que o worker descartou e ficou `failed` aqui vai junto.
            await s.commit()
            return None
        job = BackgroundJob(
            type=BackgroundJobType.CONFERIR_PRECOS,
            status=BackgroundJobStatus.PENDING,
            created_by=dono,
            payload={"department": department, "trigger": GATILHO_AUTOMATICO},
        )
        s.add(job)
        # Commit ANTES de enfileirar: o worker pode pegar o job na hora.
        await s.commit()
        try:
            pool = await worker_pool.get_arq_sync_pool()
            arq = await pool.enqueue_job(NOME_DO_JOB, str(job.id), department, str(dono))
        except Exception:
            job.status = BackgroundJobStatus.FAILED
            job.error = ERRO_FILA
            job.finished_at = _agora()
            await s.commit()
            raise
        if arq is not None:
            job.arq_job_id = arq.job_id
            await s.commit()
        return job.id


# ------------------------------------------------------------ montagem


def _chaves_do_sku(sku: str) -> set[str]:
    """Pedaços do SKU do anúncio por onde o resolvedor pode casá-lo com uma
    linha: o SKU inteiro, o lado esquerdo do kit e o código base de cada um.
    Serve só para não passar TODOS os vínculos da conta em cada célula (o
    resolvedor é quem decide, com as regras de sempre)."""
    principal = sku.split("+", 1)[0]
    return {sku, principal, principal.split(".", 1)[0], sku.split(".", 1)[0]}


def _chaves_da_linha(pricing_sku: str | None) -> set[str]:
    variantes = [v.lower() for v in variants_of(pricing_sku)]
    return set(variantes) | {v.split(".", 1)[0] for v in variantes}


@dataclass(slots=True)
class _Vinculos:
    """Os vínculos de UMA integração, carregados uma vez, com o índice."""

    links: list[ProductLink] = field(default_factory=list)
    sku_por_produto: dict[UUID, str] = field(default_factory=dict)
    posicoes: dict[str, list[int]] = field(default_factory=lambda: defaultdict(list))
    candidatos: dict[UUID, list[ProductLink]] = field(default_factory=dict)

    def adicionar(self, link: ProductLink, sku: str | None) -> None:
        if sku:
            self.sku_por_produto[link.product_id] = sku
            for chave in _chaves_do_sku(sku.lower()):
                self.posicoes[chave].append(len(self.links))
        self.links.append(link)

    def da_linha(self, produto: PricingProduct) -> list[ProductLink]:
        """Superconjunto dos vínculos que casam com a linha, na ordem em que o
        banco devolveu (a mesma lista que o envio passaria ao resolvedor,
        menos os que não têm como casar)."""
        if produto.id not in self.candidatos:
            achados: set[int] = set()
            for chave in _chaves_da_linha(produto.sku):
                achados.update(self.posicoes.get(chave, ()))
            self.candidatos[produto.id] = [self.links[i] for i in sorted(achados)]
        return self.candidatos[produto.id]


async def _carregar_vinculos(
    session: AsyncSession, integracao_ids: Iterable[UUID]
) -> dict[UUID, _Vinculos]:
    ids = list(integracao_ids)
    por_integ: dict[UUID, _Vinculos] = {i: _Vinculos() for i in ids}
    if not ids:
        return por_integ
    linhas = await session.execute(
        select(ProductLink, Product.sku)
        .outerjoin(Product, Product.id == ProductLink.product_id)
        .where(ProductLink.integration_id.in_(ids))
    )
    tiktok: list[ProductLink] = []
    for link, sku in linhas.all():
        setattr(link, ATRIBUTO_SKU_DO_PRODUTO, sku or None)
        if link.platform == IntegrationPlatform.TIKTOK:
            tiktok.append(link)
        por_integ[link.integration_id].adicionar(link, sku)
    if tiktok:
        situacoes = await _situacoes_tiktok_guardadas(session, {lk.integration_id for lk in tiktok})
        for link in tiktok:
            setattr(
                link,
                ATRIBUTO_SITUACAO_TIKTOK,
                situacoes.get((link.integration_id, (link.external_id or "").strip())),
            )
    return por_integ


async def _situacoes_tiktok_guardadas(
    session: AsyncSession, integracao_ids: set[UUID]
) -> dict[tuple[UUID, str], str]:
    """M-31: (integração, product_id) → status cru do TikTok (ACTIVATE, DRAFT,
    PENDING, FAILED, SELLER_DEACTIVATED...) guardado na lista de anúncios
    importados (`listings.raw_data` → `status`, uma linha por produto). SÓ
    LEITURA do banco."""
    if not integracao_ids:
        return {}
    linhas = await session.execute(
        select(
            Listing.integration_id, Listing.external_id, Listing.raw_data["status"].astext
        ).where(
            Listing.integration_id.in_(list(integracao_ids)),
            Listing.platform == IntegrationPlatform.TIKTOK,
        )
    )
    return {
        (integ, (ext or "").strip()): status.strip().upper()
        for integ, ext, status in linhas.all()
        if status and status.strip()
    }


def _motivo_sem_anuncio(canal: str, resolucao: Resolucao, *, marca_nao_lida: bool) -> str:
    """O motivo que o envio daria para não mandar a esta célula."""
    if canal == CANAL_CATALOGO:
        bloqueio = texto_bloqueio_envio(resolucao, marca_nao_lida=marca_nao_lida)
        if bloqueio is not None:
            return bloqueio[1]
    if resolucao.so_catalogo:
        ids = ", ".join(lk.external_id for lk in resolucao.so_catalogo)
        return f"{TEXTO_BLOQUEIO[BLOQUEIO_SO_CATALOGO]} ({ids})"
    return MOTIVO_SEM_VINCULO


async def montar_celulas(
    session: AsyncSession,
    department: str,
    plataformas_lidas: Collection[str],
    *,
    so_celula: tuple[UUID, UUID] | None = None,
) -> list[Celula]:
    """As células do departamento que mandariam preço, cada uma com os
    anúncios que receberiam o preço (ou a situação já decidida).

    `so_celula` (conta, linha) — M-15: só aquela célula, com as mesmas regras
    (na coluna de catálogo as outras linhas da coluna entram no cálculo, para
    a disputa do mesmo anúncio valer como no envio). Lista vazia = a célula
    não manda preço (ou a conta/linha não é deste departamento)."""
    # Os mesmos filtros do GET /grid (import tardio, como os outros serviços
    # que reaproveitam regra de router).
    from app.routers.pricing import (
        _exclude_archived_accounts,
        _segment_index,
        _so_filhas_com_base,
    )

    _roots, leaves_by_id, root_id_by_slug = await _segment_index(session)
    raiz = root_id_by_slug.get(department)
    if raiz is None:
        raise DepartamentoInvalidoError(department)
    folhas = [lid for lid, (slug, _tipo) in leaves_by_id.items() if slug == department]
    contas = _so_filhas_com_base(
        (
            await session.execute(
                _exclude_archived_accounts(
                    select(PricingAccount).where(PricingAccount.segment_id == raiz)
                ).order_by(PricingAccount.sort_order, PricingAccount.name)
            )
        )
        .scalars()
        .all()
    )
    # M-526 item 5: a linha inativa (ficou sem produto do cadastro; nunca é apagada) não casa com
    # anúncio — sem célula, sem cartão e sem disputar o anúncio de catálogo de outra linha (como o
    # /grid e o envio).
    produtos = (
        (
            await session.execute(
                select(PricingProduct)
                .where(
                    PricingProduct.segment_id.in_(folhas),
                    PricingProduct.is_active.is_(True),
                )
                .order_by(PricingProduct.sku)
            )
        )
        .scalars()
        .all()
    )
    if not contas or not produtos:
        return []

    por_id = {a.id: a for a in contas}
    if so_celula is not None:
        conta_alvo, linha_alvo = so_celula
        # `por_id` fica com todas: a coluna de catálogo usa a conta base.
        contas = [a for a in contas if a.id == conta_alvo]
        if not contas or not any(p.id == linha_alvo for p in produtos):
            return []
        if contas[0].canal != CANAL_CATALOGO:
            produtos = [p for p in produtos if p.id == linha_alvo]
    overrides = {
        (o.pricing_product_id, o.pricing_account_id): o
        for o in (
            await session.execute(
                select(PricingOverride).where(PricingOverride.pricing_account_id.in_(list(por_id)))
            )
        )
        .scalars()
        .all()
    }

    def _dona(conta: PricingAccount) -> PricingAccount:
        # Coluna de catálogo: a integração e os números são os da conta base.
        return por_id[conta.conta_base_id] if conta.canal == CANAL_CATALOGO else conta

    integ_ids = {_dona(a).integration_id for a in contas} - {None}
    integracoes = {
        i.id: i
        for i in (await session.execute(select(Integration).where(Integration.id.in_(integ_ids))))
        .scalars()
        .all()
    }
    lidas = {i for i, integ in integracoes.items() if _plataforma(integ) in plataformas_lidas}
    # Vínculos de TODAS as integrações: a plataforma sem leitor (Magalu)
    # também passa pelo resolvedor, para "sem anúncio" não virar "não conferido".
    vinculos = await _carregar_vinculos(session, set(integracoes))
    # No celular/eletro o anúncio que outra linha tem pelo SKU inteiro é dela
    # (25/11/2026) — a mesma régua do envio.
    linhas = await linhas_do_departamento(session)
    com_catalogo = await bases_com_catalogo_ligado(
        session, [a.id for a in contas if a.canal != CANAL_CATALOGO]
    )
    marca_lida = await integracoes_com_marca_lida(
        session, {_dona(a).integration_id for a in contas if a.canal == CANAL_CATALOGO}
    )

    celulas: list[Celula] = []
    resolucoes: dict[tuple[UUID, UUID], Resolucao] = {}
    # coluna de catálogo → {linha: resolução}: duas linhas no mesmo anúncio
    # de catálogo = disputa (como no /grid e no `push._separar_disputados`).
    disputa: dict[UUID, dict[UUID, Resolucao]] = defaultdict(dict)
    # M-864 (14/12/2026): a linha SUCATA não tem preço — fica fora da conferência, como toda
    # célula sem preço.
    sucatas = await linhas_sucata(session, produtos)
    for prod in produtos:
        par = leaves_by_id.get(prod.segment_id)
        tipo = par[1] if par else None
        for conta in contas:
            ovr = overrides.get((prod.id, conta.id))
            base = por_id.get(conta.conta_base_id) if conta.canal == CANAL_CATALOGO else None
            outcome = calculate(
                conta, prod, ovr, tipo, conta_base=base, sucata=prod.id in sucatas
            )
            if not celula_manda_preco(outcome, ovr) or outcome.price is None:
                continue
            dona = _dona(conta)
            integ = integracoes.get(dona.integration_id) if dona.integration_id else None
            celula = Celula(conta=conta, produto=prod, preco=outcome.price, integracao=integ)
            celulas.append(celula)
            if integ is None:
                celula.situacao, celula.motivo = SITUACAO_SEM_ANUNCIO, MOTIVO_SEM_INTEGRACAO
                continue
            plataforma = _plataforma(integ)
            canal = conta.canal or CANAL_KIT
            # D3 só na conta ML de Kit com a coluna Catálogo ligada (push_one).
            pula_catalogo = (
                canal == CANAL_KIT
                and plataforma == "ml"
                and kit_pula_catalogo(conta.id in com_catalogo)
            )
            fonte = vinculos[integ.id]
            resolucao = resolver_anuncios(
                fonte.da_linha(prod),
                fonte.sku_por_produto,
                pricing_sku=prod.sku,
                dept=department,
                plataforma=plataforma,
                canal=canal,
                listing_type_conta=conta.listing_type,
                pula_catalogo=pula_catalogo,
                skus_outras_linhas=linhas.outras(department, prod.id),
            )
            resolucoes[(prod.id, conta.id)] = resolucao
            if canal == CANAL_CATALOGO:
                disputa[conta.id][prod.id] = resolucao

    skus_das_linhas = {prod.id: prod.sku or "?" for prod in produtos}
    for por_linha in disputa.values():
        separar_anuncios_disputados(por_linha, skus_das_linhas)

    for celula in celulas:
        if celula.situacao is not None:
            continue
        resolucao = resolucoes[(celula.produto.id, celula.conta.id)]
        celula.tem_vinculo = bool(
            resolucao.links or resolucao.so_catalogo or celula.conta.canal == CANAL_CATALOGO
        )
        if resolucao.links and celula.integracao.id not in lidas:
            # Tem anúncio, mas a plataforma não tem leitor de preço (Magalu).
            celula.situacao = SITUACAO_NAO_SUPORTADA
            celula.motivo = (
                f"sem leitor de preço para a plataforma {_plataforma(celula.integracao)}"
            )
            continue
        if resolucao.links:
            celula.links = list(resolucao.links)
            continue
        celula.situacao = SITUACAO_SEM_ANUNCIO
        celula.motivo = _motivo_sem_anuncio(
            celula.conta.canal or CANAL_KIT,
            resolucao,
            marca_nao_lida=celula.integracao.id not in marca_lida,
        )
    if so_celula is not None:
        celulas = [c for c in celulas if (c.conta.id, c.produto.id) == so_celula]
    return celulas


def agrupar(celulas: Iterable[Celula]) -> list[Grupo]:
    """As células a ler, por integração (vínculos sem repetir), em ordem de nome."""
    grupos: dict[UUID, Grupo] = {}
    vistos: dict[UUID, set[UUID]] = defaultdict(set)
    for celula in celulas:
        if celula.situacao is not None:
            continue
        integ = celula.integracao
        grupo = grupos.get(integ.id)
        if grupo is None:
            grupo = grupos[integ.id] = Grupo(integracao=integ, plataforma=_plataforma(integ))
        grupo.celulas.append(celula)
        for lk in celula.links:
            if lk.id not in vistos[integ.id]:
                vistos[integ.id].add(lk.id)
                grupo.links.append(lk)
    return sorted(grupos.values(), key=lambda g: (g.integracao.name or "", str(g.integracao.id)))


# ------------------------------------------------------------ gravação


def _numero(valor: Decimal | None) -> float | None:
    return float(valor) if valor is not None else None


def _vinculo_morto(morto_desde: datetime | None, morto_motivo: str | None) -> bool:
    """M-31: vínculo já marcado como morto (excluído, encerrado, bloqueado).
    Duplicado (migration 0333) é o mesmo anúncio de outro vínculo: não conta."""
    return morto_desde is not None and not vinculo_saude.eh_duplicado(morto_motivo)


def _anuncio(link: ProductLink, leitura: LeituraAnuncio | None, *, lida: bool) -> dict[str, Any]:
    if not isinstance(leitura, LeituraAnuncio):
        leitura = None
    ativo = leitura.ativo if leitura else None
    motivo = leitura.motivo if leitura else (MOTIVO_SEM_LEITURA if lida else None)
    morto = lida and _vinculo_morto(link.morto_desde, link.morto_motivo)
    # M-31: vínculo já marcado como morto não está à venda — a menos que a
    # leitura de agora diga que está.
    if morto and ativo is not True:
        ativo = False
        motivo = link.morto_motivo or motivo
    item = {
        "anuncio": link.external_id,
        "variacao": link.variation_id,
        "preco": _numero(leitura.preco) if leitura else None,
        "preco_promocional": _numero(leitura.preco_promocional) if leitura else None,
        "ativo": ativo,
        "motivo": motivo,
    }
    # M-324: o anúncio fora do ar só por falta de estoque. Sem a chave quando
    # o leitor não disse (ativo, não lido, Shopee, TikTok) — igual a antes.
    sem_estoque = leitura.sem_estoque if leitura else None
    if sem_estoque is not None:
        porque = leitura.sem_estoque_porque
        if sem_estoque and morto:
            # Vínculo morto nunca conta como "só sem estoque".
            sem_estoque, porque = False, MOTIVO_VINCULO_MORTO
        item[CHAVE_SEM_ESTOQUE] = sem_estoque
        if sem_estoque:
            # A leitura (GET e célula) acha o produto por aqui.
            item[CHAVE_VINCULO] = str(link.id)
        else:
            item[CHAVE_SEM_ESTOQUE_PORQUE] = porque
    return item


async def com_estoque_do_produto(
    session: AsyncSession, listas: Iterable[list[dict[str, Any]] | None]
) -> list[list[dict[str, Any]]]:
    """M-324: as listas de anúncios de cada célula, com `estoque_produto` em
    CÓPIA de cada item `sem_estoque` True (nada é gravado). O estoque é o do
    produto do vínculo (`vinculo_id`): products.stock (no kit, o saldo do
    kit) ou, se maior, a soma dos lotes de venda do mesmo código (kit só com
    kit) — a família do envio de estoque (`services/estoque_familia.py`),
    sem o piso mínimo, como a coluna Estoque do Celular soma os lotes.

    null: vínculo sumido ou morto, produto inativo ou erro na leitura (num
    savepoint — a rota responde mesmo assim). No máximo 2 consultas por
    chamada; nenhuma quando não há item True. Os outros itens voltam iguais."""
    saida = [list(lista or []) for lista in listas]
    alvos = [item for lista in saida for item in lista if _so_sem_estoque(item)]
    if not alvos:
        return saida
    vinculos = {vid for vid in map(_id_do_vinculo, alvos) if vid is not None}
    estoques: dict[UUID, int] = {}
    if vinculos:
        try:
            async with session.begin_nested():
                estoques = await _estoques_dos_vinculos(session, vinculos)
        except Exception as e:  # noqa: BLE001 — sem o número, a rota responde
            estoques = {}
            logger.warning("conferencia_estoque_produto_falhou", erro=_motivo_curto(e))

    def _com_estoque(item: Any) -> Any:
        if not _so_sem_estoque(item):
            return item
        vid = _id_do_vinculo(item)
        return {**item, CHAVE_ESTOQUE_PRODUTO: estoques.get(vid) if vid is not None else None}

    return [[_com_estoque(item) for item in lista] for lista in saida]


def _so_sem_estoque(item: Any) -> bool:
    return isinstance(item, dict) and item.get(CHAVE_SEM_ESTOQUE) is True


def _id_do_vinculo(item: dict[str, Any]) -> UUID | None:
    try:
        return UUID(str(item.get(CHAVE_VINCULO)))
    except (TypeError, ValueError):
        return None


async def _estoques_dos_vinculos(session: AsyncSession, ids: set[UUID]) -> dict[UUID, int]:
    """{vínculo: estoque do produto} dos vínculos vivos com produto ativo (os
    outros ficam de fora = null). Duas consultas: os produtos e os irmãos."""
    linhas = (
        await session.execute(
            select(
                ProductLink.id,
                ProductLink.morto_desde,
                ProductLink.morto_motivo,
                Product.sku,
                Product.stock,
                Product.situacao,
            )
            .join(Product, Product.id == ProductLink.product_id)
            .where(ProductLink.id.in_(sorted(ids)))
        )
    ).all()
    vivos = [
        ln
        for ln in linhas
        if not _vinculo_morto(ln.morto_desde, ln.morto_motivo) and produto_ativo(ln.situacao)
    ]
    nomes = sorted({nome for ln in vivos for nome in irmaos(ln.sku or "")})
    # Soma dos lotes de venda por família (só irmão com situação 'A', como o
    # envio de estoque: estoque_familia.saldo_publicavel; NULL não soma; saldo
    # negativo de um lote não desconta dos outros). O próprio produto do vínculo
    # (NULL = ativo) entra pelo max() abaixo, também como no envio.
    familias: dict[str, int] = defaultdict(int)
    if nomes:
        irmas = await session.execute(
            select(Product.sku, Product.stock).where(
                func.lower(Product.sku).in_(nomes), Product.situacao == "A"
            )
        )
        for sku, stock in irmas.all():
            base = chave_familia(sku)
            if base is not None:
                familias[base] += max(0, int(stock or 0))
    saida: dict[UUID, int] = {}
    for ln in vivos:
        proprio = int(ln.stock or 0)
        base = chave_familia(ln.sku)
        saida[ln.id] = max(proprio, familias.get(base, 0)) if base is not None else proprio
    return saida


def _linha(
    celula: Celula,
    *,
    department: str,
    # None = conferência de uma célula só (M-15), sem job.
    job_id: UUID | None,
    agora: datetime,
    leituras: dict[UUID, LeituraAnuncio] | None = None,
    erro: str | None = None,
) -> dict[str, Any]:
    if celula.situacao is not None:
        situacao, motivo, anuncios = celula.situacao, celula.motivo, []
    elif erro is not None:
        situacao, motivo = SITUACAO_ERRO_CONTA, erro
        anuncios = [_anuncio(lk, None, lida=False) for lk in celula.links]
    else:
        situacao, motivo = SITUACAO_CONFERIDA, None
        anuncios = [_anuncio(lk, (leituras or {}).get(lk.id), lida=True) for lk in celula.links]
    return {
        "pricing_account_id": celula.conta.id,
        "pricing_product_id": celula.produto.id,
        "department": department,
        "preco_tabela": celula.preco,
        "situacao": situacao,
        "motivo": motivo,
        "anuncios": anuncios,
        "job_id": job_id,
        "conferido_em": agora,
    }


# Lote do UPDATE das marcas (pares conta × linha por comando).
_LOTE_SEM_VINCULO = 1000


async def tirar_sem_vinculo_vencido(celulas: Iterable[Celula]) -> set[tuple[UUID, UUID]]:
    """Tira o "sem anúncio vinculado" (cell_status `no_link`) das células em
    que o envio de hoje não gravaria essa marca (`Celula.tem_vinculo`).
    Devolve os pares (conta, linha) que mudaram.

    O `no_link` é gravado pelo envio de preço que não achou vínculo e, até
    19/11/2026, só um envio com sucesso o tirava (`push._persist_cell_status`).
    Assim, um vínculo criado depois do envio deixava o cartão vermelho preso:
    nem o clique no cartão nem a conferência inteira o apagavam. Ex.: wp60 4g
    36.512 na fiore, envio às 10:00 de 18/11 e vínculo às 10:05.

    Só o `no_link` muda, para `auto`, como o envio faria; NA, SV, manual,
    travada, desligada e erro ficam como estão.

    Sessão PRÓPRIA e curta (commit por lote), fora da transação que grava a
    conferência — a revisão de 19/11 achou deadlock quando o UPDATE travava os
    overrides antes do FOR KEY SHARE de `_gravar_vivas`. E só as linhas
    livres (SKIP LOCKED): a que um envio está gravando agora fica com ele, que
    grava `auto` ou `error` de qualquer jeito — nunca espera nem trava o envio
    em lote (`run_push_prices_batch`, commit a cada 10)."""
    pares = {(c.conta.id, c.produto.id) for c in celulas if c.tem_vinculo}
    tirados = await _marca_vira_auto(pares, CellStatus.NO_LINK)
    if tirados:
        logger.info("conferencia_sem_vinculo_tirado", celulas=len(tirados))
    return tirados


async def _marca_vira_auto(
    pares: Iterable[tuple[UUID, UUID]],
    marca: CellStatus,
    *,
    gravada_ate: datetime | None = None,
) -> set[tuple[UUID, UUID]]:
    """`marca` → `auto` nos pares (conta, linha), em sessão própria, commit
    por lote e só nas linhas livres (SKIP LOCKED) — ver
    `tirar_sem_vinculo_vencido`. `gravada_ate`: só a marca gravada até ali
    (a gravada depois é mais nova que a leitura e fica). Devolve os pares
    que mudaram."""
    pares = sorted(set(pares))
    tirados: set[tuple[UUID, UUID]] = set()
    if not pares:
        return tirados
    async with _db.SessionLocal() as s:
        for i in range(0, len(pares), _LOTE_SEM_VINCULO):
            lote = pares[i : i + _LOTE_SEM_VINCULO]
            condicoes = [
                PricingOverride.cell_status == marca,
                tuple_(PricingOverride.pricing_account_id, PricingOverride.pricing_product_id).in_(
                    lote
                ),
            ]
            if gravada_ate is not None:
                condicoes.append(PricingOverride.updated_at <= gravada_ate)
            livres = select(PricingOverride.id).where(*condicoes).with_for_update(skip_locked=True)
            res = await s.execute(
                update(PricingOverride)
                .where(PricingOverride.id.in_(livres), PricingOverride.cell_status == marca)
                .values(cell_status=CellStatus.AUTO)
                .returning(PricingOverride.pricing_account_id, PricingOverride.pricing_product_id)
                .execution_options(synchronize_session=False)
            )
            tirados.update((conta, linha) for conta, linha in res.all())
            await s.commit()
    return tirados


async def _marcas_do_departamento(
    session: AsyncSession, contas: Collection[UUID], marca: CellStatus
) -> list[tuple[UUID, UUID]]:
    if not contas:
        return []
    linhas = await session.execute(
        select(PricingOverride.pricing_account_id, PricingOverride.pricing_product_id).where(
            PricingOverride.cell_status == marca,
            PricingOverride.pricing_account_id.in_(list(contas)),
        )
    )
    return [(conta, linha) for conta, linha in linhas.all()]


async def sem_vinculo_do_departamento(
    session: AsyncSession, contas: Collection[UUID]
) -> list[tuple[UUID, UUID]]:
    """Os pares (conta, linha) com `no_link` gravado hoje, das contas dadas: a
    tela tira da grade aberta a marca que não está mais aqui (a conferência
    ou o clique de outra pessoa tirou), sem reler a grade inteira."""
    return await _marcas_do_departamento(session, contas, CellStatus.NO_LINK)


# ------------------------------------------------------------ erro de envio vencido


def preco_confere(celula: Celula, leituras: dict[UUID, LeituraAnuncio] | None) -> bool:
    """TODOS os anúncios da célula foram lidos e o preço de cada um é IGUAL ao
    da Tabela. Um anúncio sem preço lido (variação sem SKU, excluído, erro de
    leitura) basta para não confirmar.

    Revisão de 23/11/2026: antes bastava estar dentro da margem da linha (a
    régua do (!) da tela). Mas a marca é "o envio de preço falhou": na atv
    "uranyx tag" o envio de 50 falhou às 13:44 e a conferência leu 49 (−2%,
    dentro dos 3%) — a marca saía, o (!) também não acendia, e nada mais
    mostrava que o anúncio ficou no preço velho. Os erros antigos de verdade
    (TikTok eron/barbosa/jlas de 10/09) estão com o preço exato e saem igual.
    Anúncio inativo conta aqui, embora a tela o tire da margem (item 9a) —
    menos o vínculo morto (`_vinculos_que_contam`)."""
    vivos = _vinculos_que_contam(celula, leituras)
    if not vivos:
        return False
    tabela = celula.preco
    if tabela is None or tabela <= 0:
        return False
    for lk in vivos:
        leitura = leituras.get(lk.id)
        if not isinstance(leitura, LeituraAnuncio) or leitura.preco is None:
            return False
        if abs(Decimal(str(leitura.preco)) - Decimal(str(tabela))) >= Decimal("0.01"):
            return False
    return True


def por_variacao_possivel(celula: Celula, department: str | None) -> bool:
    """A célula pode ter anúncio misto/trava da Shopee/TikTok do Celular (M-333):
    aí o envio manda a cada variação o preço do PLANO (`preco_variacao`), não
    o da célula, e o erro de envio só sai comparando com ele."""
    return (
        celula.integracao is not None
        and celula.integracao.platform in preco_variacao.PLATAFORMAS
        and preco_variacao.conta_candidata(celula.conta, department)
    )


def _vinculos_que_contam(
    celula: Celula, leituras: dict[UUID, LeituraAnuncio] | None
) -> list[ProductLink]:
    """Os vínculos que dizem se o erro de envio ainda vale. Fica de fora o
    vínculo já marcado como morto (M-31: congelado, excluído, encerrado) que
    a leitura de agora não diz à venda (`_voltou_a_vender`) — o preço não
    muda mais ali, e o envio que chega num vivo não grava erro (`push.push_one`: o `error` é "nenhum
    anúncio recebeu"). 03/12/2026: no TikTok barbosa A17 Pro Max 12.64 o
    anúncio congelado desde 15/11 (R$ 876) segurava o cartão do anúncio à
    venda. Lista vazia = nada confirma (sem leitura, célula decidida ou só
    vínculo morto)."""
    if celula.situacao is not None or not celula.links or not leituras:
        return []
    vivos = []
    for lk in celula.links:
        leitura = leituras.get(lk.id)
        if _vinculo_morto(lk.morto_desde, lk.morto_motivo) and not _voltou_a_vender(lk, leitura):
            continue
        vivos.append(lk)
    return vivos


def _preco_lido(leitura: Any) -> Decimal | None:
    if not isinstance(leitura, LeituraAnuncio) or leitura.preco is None:
        return None
    return Decimal(str(leitura.preco))


def _voltou_a_vender(lk: ProductLink, leitura: Any) -> bool:
    """O vínculo morto voltou a vender? = a leitura de agora diz ativo. Menos
    a variação excluída na Shopee (morta por VARIAÇÃO) lida sem preço: o
    `ativo` da Shopee é o do anúncio inteiro, e a variação que sumiu de um
    anúncio ainda à venda volta ativa e sem preço. O morto que voltou e só
    não teve o preço lido (promoção não conferida, falha passageira) CONTA —
    o envio de agora manda preço para ele, e sem a leitura a marca fica
    (revisão de 03/12/2026)."""
    if not isinstance(leitura, LeituraAnuncio) or leitura.ativo is not True:
        return False
    return not (
        leitura.preco is None and lk.morto_motivo == vinculo_saude.MOTIVO_VARIACAO_EXCLUIDA_SHOPEE
    )


def _algum_lido(celula: Celula, leituras: dict[UUID, LeituraAnuncio] | None) -> bool:
    """Algum anúncio que conta (`_vinculos_que_contam`) lido com preço. Na
    célula de anúncio misto/trava quem decide o resto é o plano: o vínculo que
    o envio segura não precisa de leitura (`_confere_com_o_plano`)."""
    return any(
        _preco_lido(leituras.get(lk.id)) is not None
        for lk in _vinculos_que_contam(celula, leituras)
    )


@dataclass(slots=True, frozen=True)
class _LidoPorVinculo:
    """Célula candidata ao envio por variação: os vínculos (só id e anúncio,
    fora da sessão da montagem) e o preço lido em cada um (None = sem preço)."""

    links: tuple[SimpleNamespace, ...]
    lidos: dict[UUID, Decimal | None]


async def tirar_erro_de_envio_vencido(
    celulas: Iterable[Celula],
    *,
    montadas_em: datetime,
    leituras: dict[UUID, LeituraAnuncio] | None,
    department: str | None,
) -> set[tuple[UUID, UUID]]:
    """Tira "o último envio de preço deu erro" (cell_status `error`) das
    células dadas — as que a leitura confirmou (`preco_confere`). Devolve os
    pares (conta, linha) que mudaram.

    23/11/2026 (auditoria dos cartões vermelhos, item 7): o `error` é gravado
    pelo envio em que nenhum anúncio recebeu (`push.push_one`) e só um envio
    com sucesso o tirava. Os TikTok eron/barbosa/jlas ficaram com 15 cartões
    desde 10/09 com o preço lido igual ao da Tabela (o anúncio já está certo).

    Só o `error` muda, para `auto`, como o envio com sucesso faria; NA, SV,
    manual, travada, desligada e no_link ficam. Como o "sem anúncio
    vinculado": sessão própria, commit por lote, SKIP LOCKED (o envio que
    está gravando a linha fica com ela). E só o erro gravado ATÉ a montagem
    das células (`montadas_em`, quando o preço da Tabela foi calculado): o
    erro de um envio que falhou depois pode ser de um preço novo que o
    anúncio ainda não tem — fica para a próxima conferência.

    03/12/2026 (segunda revisão): na célula que pode ter anúncio misto/trava
    (`por_variacao_possivel`) o envio manda a cada variação o preço do plano
    — o projetado do kit dela —, não o da célula. Ali cada leitura é
    comparada com o preço que o envio de AGORA mandaria àquele vínculo; sem
    as leituras (`leituras` None), a marca dessas células fica."""
    esperado: dict[tuple[UUID, UUID], Decimal | None] = {}
    por_vinculo: dict[tuple[UUID, UUID], _LidoPorVinculo | None] = {}
    for c in celulas:
        chave = (c.conta.id, c.produto.id)
        esperado[chave] = c.preco
        if por_variacao_possivel(c, department):
            vivos = _vinculos_que_contam(c, leituras) if _algum_lido(c, leituras) else []
            por_vinculo[chave] = (
                _LidoPorVinculo(
                    links=tuple(
                        SimpleNamespace(
                            id=lk.id, external_id=lk.external_id, variation_id=lk.variation_id
                        )
                        for lk in vivos
                    ),
                    lidos={lk.id: _preco_lido(leituras.get(lk.id)) for lk in vivos},
                )
                if vivos
                else None
            )
    tirados = await _erro_vira_auto_se_o_preco_confere(
        esperado, gravada_ate=montadas_em, por_vinculo=por_vinculo, department=department
    )
    if tirados:
        logger.info("conferencia_erro_de_envio_tirado", celulas=len(tirados))
    return tirados


async def _erro_vira_auto_se_o_preco_confere(
    esperado: dict[tuple[UUID, UUID], Decimal | None],
    *,
    gravada_ate: datetime,
    por_vinculo: dict[tuple[UUID, UUID], _LidoPorVinculo | None],
    department: str | None,
) -> set[tuple[UUID, UUID]]:
    """`error` → `auto` nos pares (conta, linha) cujo preço da Tabela de AGORA
    ainda é o que a leitura confirmou (`esperado`, o da montagem).

    03/12/2026 (revisão da conferência automática): o `gravada_ate` sozinho
    não segurava o erro de um envio que falhou depois da montagem. A hora da
    marca é o `now()` do Postgres — o começo da transação do envio (o envio
    em lote só faz commit a cada 10 itens, e o gatilho do updated_at grava
    `now()` de qualquer jeito) —, então o erro do preço NOVO que acabou de
    falhar podia sair com a leitura do preço velho. Agora, com a linha
    segura (FOR UPDATE SKIP LOCKED, como antes), o preço da Tabela é
    calculado de novo com o override desta hora: Tabela mudada depois da
    montagem = o anúncio não tem o preço de agora e a marca fica.
    Na célula de `por_vinculo`, também o plano por variação de agora
    (`_confere_com_o_plano`). Sessão própria e commit por lote, como
    `_marca_vira_auto`."""
    pares = sorted(p for p, preco in esperado.items() if preco is not None)
    tirados: set[tuple[UUID, UUID]] = set()
    if not pares:
        return tirados
    async with _db.SessionLocal() as s:
        for i in range(0, len(pares), _LOTE_SEM_VINCULO):
            lote = pares[i : i + _LOTE_SEM_VINCULO]
            marcadas = (
                (
                    await s.execute(
                        select(PricingOverride)
                        .where(
                            PricingOverride.cell_status == CellStatus.ERROR,
                            tuple_(
                                PricingOverride.pricing_account_id,
                                PricingOverride.pricing_product_id,
                            ).in_(lote),
                            PricingOverride.updated_at <= gravada_ate,
                        )
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            for ovr in marcadas:
                chave = (ovr.pricing_account_id, ovr.pricing_product_id)
                tabela = await _tabela_agora(s, ovr)
                if tabela is None or not _igual(tabela.preco, esperado[chave]):
                    continue
                if chave in por_vinculo and not await _confere_com_o_plano(
                    s, ovr, tabela, por_vinculo[chave]
                ):
                    continue
                ovr.cell_status = CellStatus.AUTO
                tirados.add(chave)
            await s.commit()
    return tirados


def _igual(a: Any, b: Any) -> bool:
    return abs(Decimal(str(a)) - Decimal(str(b))) < Decimal("0.01")


@dataclass(slots=True, frozen=True)
class _TabelaAgora:
    conta: PricingAccount
    linha: PricingProduct
    tipo: int | None
    preco: Decimal


async def _tabela_agora(s: AsyncSession, ovr: PricingOverride) -> _TabelaAgora | None:
    """O preço da Tabela da célula do override, com o override dado (o mesmo
    `calculate` da montagem e do envio). None = a célula não tem preço."""
    conta = await s.get(PricingAccount, ovr.pricing_account_id)
    prod = await s.get(PricingProduct, ovr.pricing_product_id)
    if conta is None or prod is None:
        return None
    base = None
    if conta.canal == CANAL_CATALOGO:
        if conta.conta_base_id is None:
            return None
        base = await s.get(PricingAccount, conta.conta_base_id)
        if base is None:
            return None
    if await eh_linha_sucata(s, prod):
        return None  # M-864: linha SUCATA não tem preço
    tipo = await _resolve_product_type(s, prod)
    preco = calculate(conta, prod, ovr, tipo, conta_base=base).price
    if preco is None:
        return None
    return _TabelaAgora(conta=conta, linha=prod, tipo=tipo, preco=preco)


async def _confere_com_o_plano(
    s: AsyncSession,
    ovr: PricingOverride,
    tabela: _TabelaAgora,
    lido: _LidoPorVinculo | None,
) -> bool:
    """Cada vínculo que o envio de AGORA mandaria preço tem esse preço lido —
    o mesmo `plano_do_envio` do `push.push_one`, com a conta, a linha, o
    override e o tipo de agora. Plano None (todo anúncio comum) = o preço da
    célula em todos, todos lidos. Plano com erro (nada vai) ou nenhum vínculo
    que vai: a marca fica, como no envio (`all_skipped` mantém o `error`).

    Revisão de 03/12/2026: o vínculo que o plano SEGURA (acessórios não
    reconhecidos, sem projeção, dúvida) não conta — o envio pula esse e, com
    algum que recebe, grava `auto` ("partial"). Antes ele prendia o cartão
    para sempre: só um envio tirava, nunca a conferência."""
    if lido is None:
        return False
    plano = await preco_variacao.plano_do_envio(
        s,
        conta=tabela.conta,
        linha=tabela.linha,
        ajuste=ovr,
        tipo=tabela.tipo,
        links=lido.links,
        preco_celula=tabela.preco,
    )
    if plano is not None and plano.erro:
        return False
    conferidos = 0
    for lk in lido.links:
        alvo = tabela.preco if plano is None else plano.precos.get(lk.id)
        if plano is not None and (alvo is None or alvo <= 0):
            continue  # o envio segura este vínculo
        lida = lido.lidos.get(lk.id)
        if lida is None or not _igual(lida, alvo):
            return False
        conferidos += 1
    return conferidos > 0


async def _tirar_erro_das_confirmadas(
    celulas: Iterable[Celula],
    leituras: dict[UUID, LeituraAnuncio] | None,
    montadas_em: datetime | None,
    department: str | None,
) -> list[Celula]:
    """As células cuja leitura confirmou o preço; o erro vencido delas sai.
    A que pode ter anúncio misto/trava (`por_variacao_possivel`) vai com
    algum anúncio lido — o preço de cada variação é conferido contra o plano
    do envio, não contra o da célula (`_confere_com_o_plano`). Falha ao tirar não derruba a
    conferência (a marca fica para a próxima)."""
    if montadas_em is None:
        return []
    confirmadas = [
        c
        for c in celulas
        if (
            _algum_lido(c, leituras)
            if por_variacao_possivel(c, department)
            else preco_confere(c, leituras)
        )
    ]
    if confirmadas:
        try:
            await tirar_erro_de_envio_vencido(
                confirmadas, montadas_em=montadas_em, leituras=leituras, department=department
            )
        except Exception as e:  # noqa: BLE001 — não derruba a conferência
            logger.warning("conferencia_erro_de_envio_falhou", erro=_motivo_curto(e))
    return confirmadas


async def erro_de_envio_do_departamento(
    session: AsyncSession, contas: Collection[UUID]
) -> list[tuple[UUID, UUID]]:
    """Os pares (conta, linha) com `error` gravado agora, das contas dadas:
    como `sem_vinculo_do_departamento`, a tela tira da grade aberta a marca
    que não está mais aqui (23/11/2026)."""
    return await _marcas_do_departamento(session, contas, CellStatus.ERROR)


async def _com_erro_de_envio(conta_id: UUID, produto_id: UUID) -> bool:
    async with _db.SessionLocal() as s:
        marca = (
            await s.execute(
                select(PricingOverride.cell_status).where(
                    PricingOverride.pricing_account_id == conta_id,
                    PricingOverride.pricing_product_id == produto_id,
                )
            )
        ).scalar_one_or_none()
    return marca == CellStatus.ERROR


async def _gravar(
    session: AsyncSession,
    linhas: list[dict[str, Any]],
    *,
    lido_desde: datetime | None = None,
) -> None:
    """Upsert por célula (a chave é a conta × a linha).

    `lido_desde` (a conferência do departamento: quando a leitura daquela
    conta começou) — M-15: a célula conferida sozinha (`job_id` NULL) depois
    disso tem dado mais novo e fica como está. Sem `lido_desde` (a célula
    conferida sozinha), grava sempre."""
    if not linhas:
        return
    tabela = PricingConferencia.__table__
    stmt = pg_insert(tabela)
    stmt = stmt.on_conflict_do_update(
        index_elements=[tabela.c.pricing_account_id, tabela.c.pricing_product_id],
        where=(
            or_(tabela.c.job_id.is_not(None), tabela.c.conferido_em <= lido_desde)
            if lido_desde is not None
            else None
        ),
        set_={
            nome: stmt.excluded[nome]
            for nome in (
                "department",
                "preco_tabela",
                "situacao",
                "motivo",
                "anuncios",
                "job_id",
                "conferido_em",
            )
        },
    )
    await session.execute(stmt, linhas)


async def _ids_que_existem(session: AsyncSession, modelo: Any, ids: set[UUID]) -> set[UUID]:
    """Os ids que ainda existem, travados até o fim da transação com a mesma
    trava que a FK usa (FOR KEY SHARE): ninguém os apaga entre esta consulta e
    o INSERT (quem apaga espera o commit, e o CASCADE leva a célula gravada)."""
    if not ids:
        return set()
    linhas = await session.execute(
        select(modelo.id)
        .where(modelo.id.in_(ids))
        .order_by(modelo.id)
        .with_for_update(read=True, key_share=True)
    )
    return set(linhas.scalars().all())


async def _gravar_vivas(
    session: AsyncSession,
    linhas: list[dict[str, Any]],
    *,
    lido_desde: datetime | None = None,
) -> list[dict[str, Any]]:
    """Upsert só das células cuja conta e linha ainda existem. A linha da
    Tabela, a conta ou a coluna de catálogo excluída enquanto as contas eram
    lidas (minutos) perde só as células dela — antes a violação de FK
    derrubava a gravação da integração inteira. Devolve as linhas gravadas
    (com `lido_desde`, a célula conferida sozinha depois dele fica como está,
    ver `_gravar`, e conta como gravada)."""
    contas = await _ids_que_existem(
        session, PricingAccount, {ln["pricing_account_id"] for ln in linhas}
    )
    produtos = await _ids_que_existem(
        session, PricingProduct, {ln["pricing_product_id"] for ln in linhas}
    )
    vivas = [
        ln
        for ln in linhas
        if ln["pricing_account_id"] in contas and ln["pricing_product_id"] in produtos
    ]
    if len(vivas) < len(linhas):
        logger.info("conferencia_celulas_excluidas_no_meio", descartadas=len(linhas) - len(vivas))
    await _gravar(session, vivas, lido_desde=lido_desde)
    return vivas


async def _limpar_celulas_que_sairam(
    job_id: UUID,
    department: str,
    celulas: list[Celula],
    *,
    contas: Collection[UUID] | None = None,
    desde: datetime | None = None,
) -> int:
    """Fim da conferência com sucesso: tira do departamento as células de
    conferências anteriores que não estão nesta — não mandam mais preço (NA,
    desligada, sem preço, conta arquivada, linha que mudou de aba). A célula
    desta conferência que não conseguiu gravar fica com a leitura anterior.
    `contas` (M-14, conferência parcial): só as células dessas contas; as das
    outras contas do departamento ficam. `desde` (quando as células desta
    foram montadas): a célula conferida sozinha (M-15, `job_id` NULL) depois
    disso é mais nova que a montagem desta e fica."""
    tipo = ARRAY(PG_UUID(as_uuid=True))
    desta = select(
        func.unnest(bindparam("contas", [c.conta.id for c in celulas], type_=tipo)),
        func.unnest(bindparam("linhas", [c.produto.id for c in celulas], type_=tipo)),
    )
    condicoes = [
        PricingConferencia.department == department,
        PricingConferencia.job_id.is_distinct_from(job_id),
        tuple_(PricingConferencia.pricing_account_id, PricingConferencia.pricing_product_id).not_in(
            desta
        ),
    ]
    if contas is not None:
        condicoes.append(PricingConferencia.pricing_account_id.in_(list(contas)))
    if desde is not None:
        condicoes.append(
            or_(PricingConferencia.job_id.is_not(None), PricingConferencia.conferido_em <= desde)
        )
    async with _db.SessionLocal() as s:
        apagadas = await s.execute(delete(PricingConferencia).where(*condicoes))
        await s.commit()
    return apagadas.rowcount


async def _atualizar_job(job_id: UUID, *, so_se_aberto: bool = False, **valores: Any) -> None:
    stmt = update(BackgroundJob).where(BackgroundJob.id == job_id)
    if so_se_aberto:
        # Não passa por cima do desfecho já gravado.
        stmt = stmt.where(BackgroundJob.finished_at.is_(None))
    async with _db.SessionLocal() as s:
        await s.execute(stmt.values(**valores))
        await s.commit()


async def _encerrar(
    job_id: UUID,
    status: BackgroundJobStatus,
    *,
    erro: str | None = None,
    resultado: dict | None = None,
    so_se_aberto: bool = False,
) -> None:
    agora = _agora()
    valores: dict[str, Any] = {"status": status, "finished_at": agora, "last_heartbeat_at": agora}
    if erro is not None:
        valores["error"] = erro
    if resultado is not None:
        valores["result"] = resultado
    await _atualizar_job(job_id, so_se_aberto=so_se_aberto, **valores)


async def _bater_coracao(job_id: UUID, parar: asyncio.Event) -> None:
    """Carimba o sinal de vida enquanto as contas são lidas (uma conta grande
    passa minutos sem terminar)."""
    while not parar.is_set():
        try:
            await asyncio.wait_for(parar.wait(), timeout=BATIMENTO_S)
        except TimeoutError:
            try:
                await _atualizar_job(job_id, last_heartbeat_at=_agora())
            except Exception:  # noqa: BLE001 — o próximo batimento tenta de novo
                logger.warning("conferencia_batimento_falhou", job_id=str(job_id))


async def _conferir_grupo(
    grupo: Grupo,
    leitor: Leitor,
    semaforo: asyncio.Semaphore,
    *,
    job_id: UUID,
    department: str,
    vez_da_plataforma: asyncio.Semaphore | None = None,
    montadas_em: datetime | None = None,
) -> Desfecho:
    integ = grupo.integracao
    # A vez da plataforma (uma loja Shopee por vez) ANTES da vaga geral: quem
    # espera a vez não ocupa vaga das outras plataformas, e a leitura de quem
    # tem a vez conta nas 3 vagas como qualquer outra.
    async with vez_da_plataforma or nullcontext(), semaforo:
        # M-15: a célula conferida sozinha depois disto tem dado mais novo.
        lido_desde = _agora()
        try:
            cliente = await cliente_da_integracao(integ)
            leituras = await leitor(cliente, grupo.links)
            if not isinstance(leituras, dict):
                raise TypeError(f"o leitor de {grupo.plataforma} não devolveu as leituras")
            erro = None
        except Exception as e:  # noqa: BLE001 — a conta inteira vira 'erro_conta'
            leituras, erro = {}, _motivo_curto(e)
            logger.warning(
                "conferencia_conta_falhou",
                integration_id=str(integ.id),
                plataforma=grupo.plataforma,
                erro=erro,
            )
    lidos = sum(
        1
        for lk in grupo.links
        if isinstance(leituras.get(lk.id), LeituraAnuncio) and leituras[lk.id].preco is not None
    )
    agora = _agora()
    linhas = [
        _linha(c, department=department, job_id=job_id, agora=agora, leituras=leituras, erro=erro)
        for c in grupo.celulas
    ]
    gravou = True
    try:
        async with _db.SessionLocal() as s:
            gravadas = len(await _gravar_vivas(s, linhas, lido_desde=lido_desde))
            await s.commit()
    except Exception:  # noqa: BLE001 — as outras contas seguem
        gravou, gravadas = False, 0
        logger.exception("conferencia_gravar_falhou", integration_id=str(integ.id))
    if erro is None and gravou:
        # 23/11/2026: o preço lido confere com a Tabela em todos os anúncios
        # da célula → o erro de um envio antigo não vale mais.
        await _tirar_erro_das_confirmadas(grupo.celulas, leituras, montadas_em, department)
    try:
        await _atualizar_job(
            job_id, processed=BackgroundJob.processed + 1, last_heartbeat_at=_agora()
        )
    except Exception:  # noqa: BLE001 — progresso é só para a tela
        logger.warning("conferencia_progresso_falhou", job_id=str(job_id))
    return Desfecho(lidos=lidos, erro=erro, gravou=gravou, gravadas=gravadas)


async def _comecar(job_id: UUID, department: str) -> _Comeco | None:
    """Marca o job como rodando, monta as células e grava as que não precisam
    de leitura. A conferência anterior do departamento fica: cada célula é
    substituída quando a conta dela é lida, e as que saíram só vão embora no
    fim com sucesso (`_limpar_celulas_que_sairam`). None = o job já foi
    encerrado aqui (com o motivo)."""
    async with _db.SessionLocal() as s:
        job = await s.get(BackgroundJob, job_id)
        if job is None:
            logger.error("conferencia_job_sumiu", job_id=str(job_id))
            return None
        if job.status != BackgroundJobStatus.PENDING:
            # Já tratado (ex.: o clique viu a fila falhar e marcou "failed").
            logger.warning("conferencia_job_ja_tratado", job_id=str(job_id), status=job.status)
            return None
        # TRAVA antes de qualquer cliente: fora da produção não chama nada.
        if not conferencia_liberada():
            await _encerrar(job_id, BackgroundJobStatus.FAILED, erro=ERRO_SO_NO_SERVIDOR)
            return None
        await travar_departamento(s, department)
        outro = await job_em_andamento(s, department, exceto=job_id)
        if outro is not None and outro.status == BackgroundJobStatus.RUNNING:
            await s.rollback()
            await _encerrar(job_id, BackgroundJobStatus.FAILED, erro=ERRO_EM_ANDAMENTO)
            return None
        contas = _contas_do_payload(job.payload)
        avisos_de_antes = (
            await _avisos_que_ficam(s, department, contas) if contas is not None else []
        )
        agora = _agora()
        job.status = BackgroundJobStatus.RUNNING
        job.started_at = agora
        job.last_heartbeat_at = agora
        job.processed = 0
        job.total = 0
        await s.commit()

        leitores = carregar_leitores()
        try:
            celulas = await montar_celulas(s, department, set(leitores))
        except DepartamentoInvalidoError:
            await s.rollback()
            await _encerrar(job_id, BackgroundJobStatus.FAILED, erro=ERRO_DEPARTAMENTO)
            return None
        if contas is not None:
            # Montadas todas (a disputa de catálogo é por coluna inteira, como
            # no envio); ficam só as das contas escolhidas.
            celulas = [c for c in celulas if c.conta.id in contas]
        imediatas = await _gravar_vivas(
            s,
            [
                _linha(c, department=department, job_id=job_id, agora=agora)
                for c in celulas
                if c.situacao is not None
            ],
            lido_desde=agora,
        )
        grupos = agrupar(celulas)
        job.total = len(grupos)
        job.last_heartbeat_at = _agora()
        await s.commit()
    # O vínculo é do banco (não depende da leitura do marketplace): a marca
    # "sem anúncio vinculado" vencida sai já, em transação própria, depois do
    # commit acima. Se falhar, a conferência segue (a marca fica para a próxima).
    try:
        await tirar_sem_vinculo_vencido(celulas)
    except Exception as e:  # noqa: BLE001 — não derruba a conferência
        logger.warning("conferencia_sem_vinculo_falhou", job_id=str(job_id), erro=_motivo_curto(e))
    return _Comeco(
        celulas=celulas,
        grupos=grupos,
        leitores=leitores,
        imediatas=Counter(ln["situacao"] for ln in imediatas),
        contas=contas,
        avisos_de_antes=avisos_de_antes,
        inicio=agora,
    )


async def _avisos_que_ficam(
    session: AsyncSession, department: str, contas: frozenset[UUID]
) -> list[dict[str, Any]]:
    """Revisão M-14: o `contas_com_erro` da última conferência que terminou
    bem, sem as contas que a parcial vai reler — as outras continuam sem
    leitura e o aviso delas não pode sumir só porque a parcial virou o último
    job. Aviso sem `contas` (gravado antes da revisão) fica inteiro até a
    próxima conferência do departamento inteiro."""
    anterior = await ultimo_job(session, department, so_concluido=True)
    ficam: list[dict[str, Any]] = []
    for aviso in ((anterior.result or {}).get("contas_com_erro") or []) if anterior else []:
        ids = aviso.get("contas")
        if ids is None:
            ficam.append(aviso)
            continue
        restantes = [i for i in ids if UUID(str(i)) not in contas]
        if restantes:
            ficam.append({**aviso, "contas": restantes})
    return ficam


def _contas_do_payload(payload: dict[str, Any] | None) -> frozenset[UUID] | None:
    """M-14: as contas escolhidas no payload do job; sem a chave, None (o
    departamento inteiro)."""
    contas = (payload or {}).get("contas")
    if contas is None:
        return None
    return frozenset(UUID(str(c)) for c in contas)


async def run_conferir_precos(*, job_id: UUID, department: str, user_id: UUID) -> None:
    """O job (`worker.conferir_precos_run`): confere um departamento inteiro,
    ou só as contas do payload do job (M-14)."""
    log = logger.bind(job_id=str(job_id), department=department, user_id=str(user_id))
    prazo = asyncio.get_running_loop().time() + PRAZO_S
    try:
        await _conferir(job_id, department, prazo=prazo, log=log)
    except asyncio.CancelledError:
        # Cancelado de fora antes do prazo próprio: deploy ou reinício do
        # worker_sync (no SIGTERM o arq cancela o job em andamento e, com
        # max_tries=1, não roda de novo). Registra e deixa o cancelamento seguir.
        log.warning("conferencia_interrompida")
        await asyncio.shield(
            _encerrar(job_id, BackgroundJobStatus.FAILED, erro=ERRO_INTERROMPIDA, so_se_aberto=True)
        )
        raise


async def _conferir(job_id: UUID, department: str, *, prazo: float, log: Any) -> None:
    try:
        comeco = await _comecar(job_id, department)
    except Exception as e:
        log.exception("conferencia_falhou_ao_comecar")
        await _encerrar(job_id, BackgroundJobStatus.FAILED, erro=_motivo_curto(e))
        return
    if comeco is None:
        return

    parar = asyncio.Event()
    batimento = asyncio.create_task(_bater_coracao(job_id, parar))
    semaforo = asyncio.Semaphore(CONTAS_AO_MESMO_TEMPO)
    vezes = {plataforma: asyncio.Semaphore(1) for plataforma in UMA_LOJA_POR_VEZ}
    try:
        async with asyncio.timeout_at(prazo):
            desfechos = await asyncio.gather(
                *(
                    _conferir_grupo(
                        g,
                        comeco.leitores[g.plataforma],
                        semaforo,
                        job_id=job_id,
                        department=department,
                        vez_da_plataforma=vezes.get(g.plataforma),
                        montadas_em=comeco.inicio,
                    )
                    for g in comeco.grupos
                ),
                return_exceptions=True,
            )
    except TimeoutError:
        # O prazo próprio, antes do teto do arq: as contas já lidas ficam
        # gravadas e as outras, com a leitura anterior.
        log.warning("conferencia_tempo_esgotado")
        await _encerrar(job_id, BackgroundJobStatus.FAILED, erro=ERRO_TEMPO)
        return
    finally:
        parar.set()
        await batimento

    situacoes: Counter[str] = Counter(comeco.imediatas)
    gravadas = sum(comeco.imediatas.values())
    lidos = 0
    # Na parcial, começa com o aviso das contas que ela não releu (revisão M-14).
    contas_com_erro: list[dict[str, Any]] = list(comeco.avisos_de_antes)
    for grupo, desfecho in zip(comeco.grupos, desfechos, strict=True):
        if isinstance(desfecho, BaseException):
            log.error("conferencia_conta_quebrou", erro=_motivo_curto(desfecho))
            desfecho = Desfecho(erro=_motivo_curto(desfecho), gravou=False)
        lidos += desfecho.lidos
        # As colunas das células que ficaram sem leitura: a parcial seguinte
        # tira do aviso só as que ela reler.
        aviso = {
            "conta": grupo.integracao.name,
            "contas": sorted({str(c.conta.id) for c in grupo.celulas}),
        }
        if desfecho.erro is not None:
            contas_com_erro.append({**aviso, "motivo": desfecho.erro})
        if not desfecho.gravou:
            contas_com_erro.append({**aviso, "motivo": MOTIVO_FALHA_AO_GRAVAR})
            continue
        gravadas += desfecho.gravadas
        situacao = SITUACAO_ERRO_CONTA if desfecho.erro is not None else SITUACAO_CONFERIDA
        situacoes[situacao] += desfecho.gravadas
    anuncios = sum(len(g.links) for g in comeco.grupos)
    resultado = {
        "celulas": gravadas,
        "anuncios": anuncios,
        "lidos": lidos,
        "sem_leitura": anuncios - lidos,
        "contas_com_erro": contas_com_erro,
        "situacoes": {s: situacoes.get(s, 0) for s in SITUACOES},
    }
    try:
        saidas = await _limpar_celulas_que_sairam(
            job_id, department, comeco.celulas, contas=comeco.contas, desde=comeco.inicio
        )
    except Exception:  # noqa: BLE001 — a conferência valeu; sobram células velhas
        saidas = 0
        log.exception("conferencia_limpeza_falhou")
    await _encerrar(job_id, BackgroundJobStatus.SUCCEEDED, resultado=resultado)
    log.info(
        "conferencia_precos_fim",
        celulas_que_sairam=saidas,
        **{k: v for k, v in resultado.items() if k != "situacoes"},
    )


# ------------------------------------------------------------ uma célula (M-15)


async def conferir_celula(
    department: str, conta_id: UUID, produto_id: UUID
) -> dict[str, Any] | None:
    """Confere só a célula (conta × linha): o clique no cartão vermelho.

    Devolve a linha gravada, ou None quando a célula não manda mais preço (NA,
    desligada, sem preço, conta arquivada) — aí a leitura antiga dela sai,
    como no fim da conferência do departamento. A leitura que falhou levanta
    `LeituraDaCelulaFalhouError` sem gravar nada; a mesma célula pedida de novo
    antes de terminar, `CelulaEmConferenciaError`. Quem chama confere
    `conferencia_liberada` antes. Nenhuma sessão do banco fica aberta durante
    a chamada ao marketplace."""
    chave = (conta_id, produto_id)
    if chave in _CELULAS_EM_CONFERENCIA:
        raise CelulaEmConferenciaError(str(chave))
    _CELULAS_EM_CONFERENCIA.add(chave)
    try:
        return await _conferir_celula(department, conta_id, produto_id)
    finally:
        _CELULAS_EM_CONFERENCIA.discard(chave)


async def _conferir_celula(
    department: str, conta_id: UUID, produto_id: UUID
) -> dict[str, Any] | None:
    log = logger.bind(
        department=department, pricing_account_id=str(conta_id), pricing_product_id=str(produto_id)
    )
    leitores = carregar_leitores()
    # Antes de calcular o preço da Tabela: o erro de envio gravado depois é
    # mais novo que a leitura e fica (`tirar_erro_de_envio_vencido`).
    montada_em = _agora()
    async with _db.SessionLocal() as s:
        celulas = await montar_celulas(
            s, department, set(leitores), so_celula=(conta_id, produto_id)
        )
    if not celulas:
        async with _db.SessionLocal() as s:
            await s.execute(
                delete(PricingConferencia).where(
                    PricingConferencia.pricing_account_id == conta_id,
                    PricingConferencia.pricing_product_id == produto_id,
                )
            )
            await s.commit()
        log.info("conferencia_celula_nao_manda_preco")
        return None
    celula = celulas[0]
    # A marca "sem anúncio vinculado" vencida sai antes da leitura, como na
    # conferência inteira: o vínculo é do banco, e a conta cuja leitura falha
    # (403) não pode ficar com o cartão falso para sempre (revisão de 19/11).
    try:
        await tirar_sem_vinculo_vencido([celula])
    except Exception as e:  # noqa: BLE001 — não impede a leitura da célula
        log.warning("conferencia_celula_sem_vinculo_falhou", erro=_motivo_curto(e))
    leituras: dict[UUID, LeituraAnuncio] | None = None
    if celula.situacao is None:
        # Tem anúncio e a plataforma tem leitor: lê só os vínculos desta célula.
        integ = celula.integracao
        plataforma = _plataforma(integ)
        try:
            cliente = await cliente_da_integracao(integ)
            leituras = await leitores[plataforma](cliente, celula.links)
            if not isinstance(leituras, dict):
                raise TypeError(f"o leitor de {plataforma} não devolveu as leituras")
        except Exception as e:  # noqa: BLE001 — a célula fica com a leitura anterior
            motivo = _motivo_curto(e)
            log.warning("conferencia_celula_falhou", plataforma=plataforma, erro=motivo)
            raise LeituraDaCelulaFalhouError(motivo, tem_vinculo=celula.tem_vinculo) from e
    linha = _linha(celula, department=department, job_id=None, agora=_agora(), leituras=leituras)
    async with _db.SessionLocal() as s:
        gravadas = await _gravar_vivas(s, [linha])
        await s.commit()
    sem_erro_de_envio = False
    if gravadas:
        # 23/11/2026: o preço lido confere em todos os anúncios → o erro de
        # envio vencido sai. A resposta leva o ESTADO do banco depois disso.
        await _tirar_erro_das_confirmadas([celula], leituras, montada_em, department)
        try:
            sem_erro_de_envio = not await _com_erro_de_envio(conta_id, produto_id)
        except Exception as e:  # noqa: BLE001 — a leitura já foi gravada
            log.warning("conferencia_celula_erro_de_envio_falhou", erro=_motivo_curto(e))
    log.info(
        "conferencia_celula",
        situacao=linha["situacao"],
        anuncios=len(linha["anuncios"]),
        tem_vinculo=celula.tem_vinculo,
        sem_erro_de_envio=sem_erro_de_envio,
    )
    # `tem_vinculo` e `sem_erro_de_envio` não são colunas: dizem à tela que a
    # marca "sem anúncio vinculado" / "o último envio deu erro" não vale nesta
    # célula (o ESTADO, não "eu tirei agora": a grade aberta pode estar velha,
    # outra pessoa pode ter tirado antes).
    if not gravadas:
        return None
    return {
        **gravadas[0],
        "tem_vinculo": celula.tem_vinculo,
        "sem_erro_de_envio": sem_erro_de_envio,
    }
