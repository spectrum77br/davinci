# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do job_details.
"""Atualizar por conta (M-160, 29/11/2026): ler os anúncios SÓ das contas
escolhidas — uma leitura por loja — e vincular pelo SKU só nelas, numa tarefa
com andamento e uma rodada (de massa) por vez.

Pedido do dono (Prévia 58, aprovada em 28/11/2026): o "Atualizar" das abas
Anúncios e Produto x Anúncio do Produtos 2 abre "O que atualizar" ("Ler os
anúncios das lojas e vincular pelo SKU.") com "Geral · todas as visíveis (N
contas)" ou "Por conta · N marcadas". A rota é `POST /api/anuncios/atualizar-contas`
(routers/anuncios.py); o job é IMPORT_LISTINGS com trigger 'atualizar_por_conta'
(sem tipo novo: já entra na trava de massa), na fila davinci_sync
(`worker.atualizar_contas_run`).

O QUE RODA — UMA leitura por conta:
- ML, Shopee, TikTok, Magalu, Temu e Amazon: o adaptador do Vincular
  (`auto_link.ler_e_vincular_conta`), que lê a conta ao vivo e É a leitura: o
  coletor das variações (M-157) ouve essa mesma leitura e grava a
  `listing_variations` nas plataformas já liberadas (`PLATAFORMAS_COLETA`).
- Carrefour (sem leitor no Vincular): a lista (`importar_anuncios_conta`) e o
  vínculo pela lista SÓ desta conta (`_link_by_sku` +
  `_create_product_links_for_matched` com `integration_ids`), como a rotina das
  02h/14h faz para todas.
- As outras (Shein…): conta pulada, "sem leitor".
Não lê produtos do Bling, não grava a `listings` (salvo o Carrefour, que vincula
por ela), não faz o espelho na aba Anúncios do DaVinci, não envia estoque nem
preço (vínculo novo recebe estoque no próximo envio, auto_link.py:75) e não
mexe no robô do Flex. A regra do vínculo é a do Vincular: só SKU igual, nunca
apaga, não move o vínculo manual nem refaz chave desfeita à mão (M-158).

TRAVAS: a de massa (a rota dá 409 com a frase em português). ML e Shopee leem
com a trava da rodada do Flex, como o Atualizar (espera até 10 min; sem
conseguir, as contas ML/Shopee ficam puladas), e a Shopee também com a da
rodada de 1h30 (ocupada → as contas Shopee ficam puladas). As duas soltam
assim que a última conta ML/Shopee termina; as outras contas seguem sem elas.

TEMPO: 4 contas ao mesmo tempo, ML/Shopee primeiro. Prazo por conta 15 min;
ML 30 e Shopee 50 ("Shopee grande lida inteira": 2.000 anúncios com variação
≈ 17 min hoje); TikTok 1.000 s (o adaptador já para sozinho em 15 min). Teto
da tarefa 80 min (o arq mata em 90). Conta que não pode mais começar (menos de
2 min de teto) fica "não lida"; a que começa perto do teto leva o que sobra e,
cortada, fica "incompleta". Cortada ou com erro não marca "sumiu da loja".

MODOS (M-815, 13/12/2026; `payload.modo` do job):
- "geral" / "por_conta" (ou sem modo): como acima, a leitura inteira de cada conta.
- "novos": "Anúncios novos" — lê só o que foi criado ou mudou na loja desde a última leitura de
  cada conta (o início dela, com 10 min de folga; marco de até 14 dias), onde a loja deixa
  (Shopee e TikTok); nas outras, e na conta sem marco, a leitura inteira. A leitura do "Anúncios
  novos" fecha SEMPRE "incompleta" com o motivo próprio, em toda loja (não marca "sumiu da loja";
  só ela e a leitura inteira servem de marco).
- "so_vincular": "Só vincular" — não lê a loja e não pega a trava do Flex: o vínculo pela regra
  que vale (services/vincular_lidos) nas variações já guardadas (ML, Shopee e Amazon); as outras
  plataformas ficam "puladas". A conta sai "vinculada".
O `result` final traz também `modo`, `novos` (soma das leituras), `sem_vinculo` (variações
guardadas das contas que continuam sem vínculo) e `contas_com_problema` (conta, plataforma,
resultado e motivo de cada conta com erro, pulada ou não lida).

ANDAMENTO (GET /api/jobs/{id}): `total` = contas, `processed` = contas
terminadas, `result` reescrito a cada conta e a cada 15 s (`_Rodada.resultado`);
/api/jobs/{id}/details: um detalhe 'conta' por conta (`_Rodada._terminar`).
"""

from __future__ import annotations

import asyncio
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select, text, update

from app.config import get_settings
from app.db import session_scope
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    Integration,
    IntegrationPlatform,
    ProductLink,
)
from app.services import anuncios_variacoes as av
from app.services import produtos_botoes as pb
from app.services.job_details import append_job_detail, sinal_de_vida
from app.services.plataformas import nome_da_plataforma as _nome_do_cadastro
from app.services.plataformas import plataformas_do_cadastro

logger = structlog.get_logger()

P = IntegrationPlatform
TRIGGER = "atualizar_por_conta"
ORIGEM = "atualizar_por_conta"

# Quem lê cada plataforma.
LEITOR_VINCULAR = frozenset({P.ML, P.SHOPEE, P.TIKTOK, P.AMAZON, P.MAGALU, P.TEMU})
LEITOR_LISTA = frozenset({P.CARREFOUR})
# O que o robô do Flex lê (flex_motor.montar_anuncios): com a trava dele.
PLATAFORMAS_FLEX = frozenset({P.ML, P.SHOPEE})


# Módulo-level para os testes encurtarem.
CONCORRENCIA = 4
PRAZO_CONTA_S = 900.0
PRAZO_POR_PLATAFORMA: dict[IntegrationPlatform, float] = {
    P.ML: 1800.0,
    P.SHOPEE: 3000.0,
    P.TIKTOK: 1000.0,
}
TETO_TAREFA_S = 4800.0
MINIMO_PARA_COMECAR_S = 120.0
ANDAMENTO_INTERVALO_S = 15.0

RESULTADOS = ("lida_inteira", "incompleta", "erro", "pulada", "nao_lida", "vinculada")
MODOS = ("geral", "por_conta", "novos", "so_vincular")
# "Anúncios novos": lê desde o início da última leitura da conta, com esta folga.
FOLGA_NOVOS_S = 600.0
# … e só com marco de até 14 dias (a Shopee limita a janela de datas em outras rotas a 15 dias).
MARCO_MAXIMO_S = 14 * 24 * 3600
MSG_SO_VINCULAR_SEM_LISTA = (
    "esta plataforma não guarda os anúncios lidos; o Só vincular não tem o que vincular"
    " (use Por conta)"
)

MSG_SEM_LEITOR = "esta plataforma ainda não tem leitor de anúncios no DaVinci"
MSG_ARQUIVADA = "a conta foi arquivada depois do clique"
MSG_APAGADA = "a conta não existe mais"
MSG_NAO_COUBE = "não coube no tempo desta tarefa (teto de {teto} min); marque de novo"
MSG_INTERROMPIDA = "a tarefa parou antes de ler esta conta (publicação ou reinício); marque de novo"
MSG_PAROU_NO_MEIO = (
    "a tarefa parou no meio da leitura desta conta (publicação ou reinício); marque de novo"
)
MSG_SEM_DIZER = "o leitor não disse se leu a conta até o fim"
MSG_NAO_GUARDA = (
    "esta plataforma ainda não guarda as variações (entra por etapa); vinculou pelo SKU"
)

_TERMINAIS = (
    BackgroundJobStatus.SUCCEEDED,
    BackgroundJobStatus.FAILED,
    BackgroundJobStatus.CANCELLED,
)

_ROTULOS_RESULTADO = {
    "incompleta": ("incompleta", "incompletas"),
    "erro": ("com erro", "com erro"),
    "pulada": ("pulada", "puladas"),
    "nao_lida": ("não lida", "não lidas"),
}
_PROBLEMAS = ("erro", "pulada", "nao_lida")


def _com_problema(det: dict[str, Any]) -> bool:
    """Vai para o aviso do fim: erro, pulada, não lida e a leitura CORTADA (incompleta por outro
    motivo que não o da leitura só dos novos, que é incompleta de propósito)."""
    resultado = det.get("resultado")
    if resultado in _PROBLEMAS:
        return True
    return resultado == "incompleta" and det.get("motivo") != av.MOTIVO_PARCIAL


def _now() -> datetime:
    return datetime.now(UTC)


def _schema() -> str:
    return get_settings().database_schema


def leitor_da_plataforma(platform: IntegrationPlatform | str | None) -> str | None:
    """'vincular' (o adaptador do Vincular lê a conta), 'lista' (Carrefour:
    a lista e o vínculo por ela) ou None (sem leitor: a conta é pulada)."""
    if platform is None:
        return None
    p = IntegrationPlatform(platform)
    if p in LEITOR_VINCULAR:
        return "vincular"
    if p in LEITOR_LISTA:
        return "lista"
    return None


def prazo_da_conta(platform: IntegrationPlatform) -> float:
    return PRAZO_POR_PLATAFORMA.get(platform, PRAZO_CONTA_S)


def nome_da_plataforma(platform: IntegrationPlatform | str) -> str:
    """M-776 (11/12/2026): o Nome do cadastro de Plataforma (M-756) pelo código (`.value`, sem
    o enum: aceita código novo do cadastro); "Bling" fica fixo; fora do cadastro, o código cru.
    Síncrono: usa a última leitura do cadastro (quem chama lê uma vez com
    `plataformas_do_cadastro`, na rota ou no começo do job)."""
    codigo = str(getattr(platform, "value", platform) or "")
    if codigo == P.BLING.value:
        return "Bling"
    return _nome_do_cadastro(codigo)


def _contagem(por_resultado: dict[str, int]) -> str:
    partes = []
    for chave, (um, varios) in _ROTULOS_RESULTADO.items():
        n = int(por_resultado.get(chave) or 0)
        if n:
            partes.append(f"{n} {um if n == 1 else varios}")
    return ", ".join(partes)


def _vistos_pelo_vincular(stats: dict[str, Any]) -> int:
    """Quantas variações o adaptador do Vincular percorreu (cada uma cai em
    exatamente um contador) — o "anúncios lidos" das plataformas que ainda
    não guardam as variações."""
    chaves = (
        "created",
        "already_present",
        "not_found",
        "sku_vazio",
        "sku_ambiguo",
        "repointed",
        "manual_mantido",
        "desfeito_a_mao",
        "mortos_nao_criados",
        "not_published",
    )
    return sum(int(stats.get(k) or 0) for k in chaves)


@dataclass
class _Conta:
    id: UUID
    nome: str | None
    plataforma: IntegrationPlatform | None
    leitor: str | None = None
    prazo: float = PRAZO_CONTA_S
    pular: dict[str, Any] | None = None
    detalhe: dict[str, Any] | None = None
    gravado: bool = False
    comecou: bool = False

    @property
    def flex(self) -> bool:
        return self.plataforma in PLATAFORMAS_FLEX


@dataclass
class _Rodada:
    """O estado de UMA tarefa (no processo do worker). As contas rodam em
    tasks; o `lock` serializa as gravações do andamento no job."""

    job_id: UUID
    ids: list[UUID]
    modo: str | None = None
    contas: list[_Conta] = field(default_factory=list)
    # M-815 "Anúncios novos": {conta: desde quando ler}; e a regra do "Só vincular" (uma vez).
    desde: dict[UUID, datetime] = field(default_factory=dict)
    regra: Any = None
    novos: int = 0
    sem_vinculo: int | None = None
    fase: str = "preparando"
    flex: dict[str, Any] = field(default_factory=lambda: {"esperou_s": 0, "conseguiu": None})
    em_leitura: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    por_resultado: dict[str, int] = field(default_factory=lambda: dict.fromkeys(RESULTADOS, 0))
    feitas: int = 0
    lidas_feitas: int = 0
    lidas_vivas: int = 0
    criados: int = 0
    movidos: int = 0
    iniciou_em: datetime = field(default_factory=_now)
    t0: float = field(default_factory=time.monotonic)
    resumo_v: dict[str, Any] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        from app.services.auto_link import novo_resumo_vincular

        self.resumo_v = novo_resumo_vincular()
        self.sem = asyncio.Semaphore(CONCORRENCIA)

    # ------------------------------------------------------------ resultado

    def resultado(self, *, final: bool = False) -> dict[str, Any]:
        """O `job.result`. Durante a tarefa, só números (é reescrito a cada
        conta e a cada 15 s); no fim, também o resumo do Vincular inteiro (com
        as amostras do que foi criado/movido, até 50 por conta)."""
        em_leitura = sorted(self.em_leitura.values(), key=lambda x: x["desde"])
        vincular = {
            k: v for k, v in self.resumo_v.items() if k not in ("mudancas", "skus_sem_produto")
        }
        if final:
            vincular = self.resumo_v
        out: dict[str, Any] = {
            "contas": len(self.contas),
            "feitas": self.feitas,
            "faltam": max(0, len(self.contas) - self.feitas),
            "em_leitura": em_leitura,
            "conta_atual": em_leitura[0]["conta"] if em_leitura else None,
            "anuncios_lidos": self.lidas_feitas + (0 if final else self.lidas_vivas),
            "vinculos_criados": self.criados,
            "vinculos_movidos": self.movidos,
            "por_resultado": dict(self.por_resultado),
            "fase": self.fase,
            "flex": dict(self.flex),
            "iniciou_em": self.iniciou_em.isoformat(),
            "teto_min": round(TETO_TAREFA_S / 60),
            "vincular": vincular,
        }
        out["modo"] = self.modo or "geral"
        out["novos"] = self.novos
        if final:
            out["terminou_em"] = _now().isoformat()
            aviso = _contagem(self.por_resultado)
            out["aviso"] = f"Contas {aviso}." if aviso else None
            out["sem_vinculo"] = self.sem_vinculo
            out["contas_com_problema"] = [
                {
                    "conta": c.detalhe.get("conta"),
                    "plataforma": c.detalhe.get("plataforma"),
                    "plataforma_nome": c.detalhe.get("plataforma_nome"),
                    "resultado": c.detalhe.get("resultado"),
                    "motivo": c.detalhe.get("motivo"),
                }
                for c in self.contas
                if c.detalhe is not None and _com_problema(c.detalhe)
            ]
        return out

    def status_final(self) -> tuple[BackgroundJobStatus, str | None]:
        """FAILED só quando NENHUMA conta foi lida (nem inteira, nem em parte).
        O parcial fica SUCCEEDED, com o que faltou em `error` (como o Vincular)."""
        lidas = (
            self.por_resultado["lida_inteira"]
            + self.por_resultado["incompleta"]
            + self.por_resultado["vinculada"]
        )
        resto = _contagem(self.por_resultado)
        if self.contas and lidas == 0:
            return BackgroundJobStatus.FAILED, (
                f"nenhuma conta lida: {resto}" if resto else "nenhuma conta lida"
            )[:1000]
        if resto:
            return BackgroundJobStatus.SUCCEEDED, f"Atualizar por conta incompleto: {resto}"[:1000]
        return BackgroundJobStatus.SUCCEEDED, None

    # -------------------------------------------------------------- gravação

    async def _gravar_andamento(self, s) -> None:
        await s.execute(
            update(BackgroundJob)
            .where(BackgroundJob.id == self.job_id, BackgroundJob.finished_at.is_(None))
            .values(result=self.resultado(), processed=self.feitas, last_heartbeat_at=_now())
        )

    async def andamento(self) -> None:
        """Reescreve o `job.result` (com o "anúncios lidos" ao vivo das contas
        em leitura que guardam as variações). Erro de banco só vai ao log."""
        async with self.lock:
            try:
                async with session_scope() as s:
                    self.lidas_vivas = await self._lidas_em_andamento(s)
                    await self._gravar_andamento(s)
            except Exception as e:  # noqa: BLE001 — é só o andamento da tela
                logger.warning(
                    "atualizar_contas_andamento_falhou", job_id=str(self.job_id), erro=str(e)[:300]
                )

    async def _lidas_em_andamento(self, s) -> int:
        if not self.em_leitura:
            return 0
        sc = _schema()
        r = await s.execute(
            text(
                f'SELECT count(*) FROM "{sc}".listing_variations lv'
                f' JOIN "{sc}".listing_leituras ll ON ll.id = lv.leitura_id'
                " WHERE ll.job_id = :j AND ll.resultado = 'em_andamento'"
            ),
            {"j": self.job_id},
        )
        return int(r.scalar() or 0)

    async def _ticker(self) -> None:
        while True:
            await asyncio.sleep(ANDAMENTO_INTERVALO_S)
            await self.andamento()

    def _detalhe(self, c: _Conta, det: dict[str, Any]) -> dict[str, Any]:
        """O detalhe 'conta' de /api/jobs/{id}/details."""
        guardou = bool(det.get("leitura_id"))
        motivo = det.get("motivo")
        if (
            det["resultado"] in ("lida_inteira", "incompleta", "erro")
            and not guardou
            and (c.plataforma is not None and c.plataforma not in av.PLATAFORMAS_COLETA)
        ):
            det.setdefault("aviso", MSG_NAO_GUARDA)
        return {
            "etapa": "conta",
            "integration_id": str(c.id),
            "conta": c.nome,
            "plataforma": c.plataforma.value if c.plataforma else None,
            "plataforma_nome": nome_da_plataforma(c.plataforma) if c.plataforma else None,
            "resultado": det["resultado"],
            "motivo": motivo,
            "dica": det.get("dica"),
            "aviso": det.get("aviso"),
            "variacoes_guardadas": guardou,
            "leitura_id": det.get("leitura_id"),
            "lidas": int(det.get("lidas") or 0),
            "novas": int(det.get("novas") or 0),
            "voltaram": int(det.get("voltaram") or 0),
            "sumiram": int(det.get("sumiram") or 0),
            "criados": int(det.get("criados") or 0),
            "movidos": int(det.get("movidos") or 0),
            "manual_mantido": int(det.get("manual_mantido") or 0),
            "desfeito_a_mao": int(det.get("desfeito_a_mao") or 0),
            "mortos": int(det.get("mortos") or 0),
            "revividos": int(det.get("revividos") or 0),
            "sem_produto": int(det.get("sem_produto") or 0),
            "sku_vazio": int(det.get("sku_vazio") or 0),
            "contagem_parcial": bool(det.get("contagem_parcial")),
            "mudancas": list(det.get("mudancas") or []),
            "skus_sem_produto": list(det.get("skus_sem_produto") or []),
            "inicio": det.get("inicio"),
            "fim": det.get("fim") or _now().isoformat(),
            "segundos": det.get("segundos"),
        }

    async def _terminar(self, c: _Conta, det: dict[str, Any]) -> None:
        """Fecha a conta: soma no resultado, grava o detalhe e o andamento."""
        async with self.lock:
            if c.detalhe is None:
                c.detalhe = self._detalhe(c, det)
                self.feitas += 1
                self.por_resultado[c.detalhe["resultado"]] += 1
                self.lidas_feitas += c.detalhe["lidas"]
                self.novos += c.detalhe["novas"]
                self.criados += c.detalhe["criados"]
                self.movidos += c.detalhe["movidos"]
            try:
                async with session_scope() as s:
                    await append_job_detail(s, self.job_id, c.detalhe)
                    self.lidas_vivas = await self._lidas_em_andamento(s)
                    await self._gravar_andamento(s)
                c.gravado = True
            except Exception as e:  # noqa: BLE001 — o fim da tarefa tenta de novo
                logger.warning(
                    "atualizar_contas_detalhe_falhou",
                    job_id=str(self.job_id),
                    integration_id=str(c.id),
                    erro=str(e)[:300],
                )

    async def fechar_faltantes(self) -> None:
        """Toda conta sai com um detalhe, inclusive a que a tarefa não chegou a
        ler (interrompida) e a que estava no meio (incompleta)."""
        for c in self.contas:
            if c.gravado:
                continue
            if c.detalhe is None:
                if c.comecou:
                    det = {"resultado": "incompleta", "motivo": MSG_PAROU_NO_MEIO}
                    det.update(await self._leitura_do_banco(c))
                else:
                    det = {"resultado": "nao_lida", "motivo": MSG_INTERROMPIDA}
                await self._terminar(c, det)
            else:
                await self._terminar(c, c.detalhe)

    async def _leitura_do_banco(self, c: _Conta) -> dict[str, Any]:
        """A última leitura desta conta nesta tarefa (`listing_leituras`), para
        a conta cortada pelo prazo ou que deu erro: o que foi gravado até ali."""
        if c.plataforma not in av.PLATAFORMAS_COLETA:
            return {}
        sc = _schema()
        try:
            async with session_scope() as s:
                row = (
                    await s.execute(
                        text(
                            "SELECT id, lidas, novas, voltaram, sumiram"
                            f' FROM "{sc}".listing_leituras'
                            " WHERE job_id = :j AND integration_id = :i"
                            " ORDER BY iniciou_em DESC LIMIT 1"
                        ),
                        {"j": self.job_id, "i": c.id},
                    )
                ).first()
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "atualizar_contas_leitura_falhou", integration_id=str(c.id), erro=str(e)[:300]
            )
            return {}
        if row is None:
            return {}
        return {
            "leitura_id": str(row.id),
            "lidas": row.lidas,
            "novas": row.novas,
            "voltaram": row.voltaram,
            "sumiram": row.sumiram,
        }

    async def _parcial(self, c: _Conta, det: dict[str, Any], inicio: datetime) -> None:
        """Conta cortada pelo prazo ou que quebrou fora do Vincular: o que já
        tinha sido gravado (variações e vínculos criados) entra nas contas; o
        "movidos" dela fica desconhecido (`contagem_parcial`)."""
        det.update(await self._leitura_do_banco(c))
        det["criados"] = await self._criados_desde(c, inicio)
        det["contagem_parcial"] = True
        self.resumo_v["created"] += det["criados"]
        if c.leitor == "vincular":
            self.resumo_v["pending_integrations"] += 1
            self.resumo_v["failed_integrations"] += 1

    async def _criados_desde(self, c: _Conta, inicio: datetime) -> int:
        """Conta cortada no meio: os vínculos que ela já tinha criado (o
        adaptador grava de 100 em 100) — o "movidos" dela fica desconhecido."""
        try:
            async with session_scope() as s:
                return int(
                    (
                        await s.execute(
                            select(func.count(ProductLink.id)).where(
                                ProductLink.integration_id == c.id,
                                ProductLink.created_at >= inicio,
                            )
                        )
                    ).scalar()
                    or 0
                )
        except Exception:  # noqa: BLE001
            return 0

    # ---------------------------------------------------------------- contas

    async def carregar(self) -> None:
        vistos: list[UUID] = list(dict.fromkeys(self.ids))
        async with session_scope() as s:
            rows = (
                await s.execute(
                    select(
                        Integration.id,
                        Integration.name,
                        Integration.platform,
                        Integration.archived_at,
                    ).where(Integration.id.in_(vistos))
                )
            ).all()
        por_id = {r.id: r for r in rows}
        for iid in vistos:
            r = por_id.get(iid)
            if r is None:
                self.contas.append(_Conta(iid, None, None, pular={"motivo": MSG_APAGADA}))
                continue
            c = _Conta(
                iid,
                r.name,
                r.platform,
                leitor=leitor_da_plataforma(r.platform),
                prazo=prazo_da_conta(r.platform),
            )
            if r.archived_at is not None:
                c.pular = {"motivo": MSG_ARQUIVADA}
            elif self.modo == "so_vincular":
                # M-815: sem ler a loja — só onde as variações lidas ficam guardadas.
                if r.platform in av.PLATAFORMAS_COLETA:
                    c.leitor = "so_vincular"
                else:
                    c.pular = {"motivo": MSG_SO_VINCULAR_SEM_LISTA}
            elif c.leitor is None:
                c.pular = {"motivo": MSG_SEM_LEITOR}
            self.contas.append(c)
        if self.modo == "novos":
            await self._carregar_desde()

    async def _carregar_desde(self) -> None:
        """M-815 "Anúncios novos": o início da última leitura que foi ATÉ O FIM de cada conta (a
        inteira, ou a "só os novos" que terminou). Leitura cortada no meio não serve de marco (o
        que ela não alcançou ficaria de fora); sem marco, a conta é lida inteira."""
        ids = [c.id for c in self.contas if c.pular is None]
        if not ids:
            return
        sc = _schema()
        async with session_scope() as s:
            rows = (
                await s.execute(
                    text(
                        "SELECT DISTINCT ON (integration_id) integration_id, iniciou_em"
                        f' FROM "{sc}".listing_leituras'
                        " WHERE integration_id = ANY(CAST(:ids AS uuid[]))"
                        " AND (resultado = 'lida_inteira'"
                        " OR (resultado = 'incompleta' AND motivo = :parcial))"
                        " ORDER BY integration_id, iniciou_em DESC"
                    ),
                    {"ids": [str(i) for i in ids], "parcial": av.MOTIVO_PARCIAL},
                )
            ).all()
        limite = datetime.now(UTC).timestamp() - MARCO_MAXIMO_S
        for integration_id, iniciou_em in rows:
            # Marco velho demais: a conta é lida inteira (a loja pode recusar janela comprida).
            if iniciou_em is not None and iniciou_em.timestamp() >= limite:
                self.desde[integration_id] = datetime.fromtimestamp(
                    iniciou_em.timestamp() - FOLGA_NOVOS_S, UTC
                )

    def _ordem(self) -> list[_Conta]:
        """ML/Shopee primeiro (seguram a trava do Flex: quanto antes terminarem,
        antes ela solta), as de prazo maior antes (cabem no teto)."""
        return sorted(
            self.contas,
            key=lambda c: (0 if c.flex else 1, -c.prazo, (c.nome or "").lower()),
        )

    async def _pegar_travas(self, trava, flex: list[_Conta]) -> None:
        from app.services.flex_motor import _MOTOR_LOCK_KEY
        from app.services.listings_import import _SHOPEE_SWEEP_LOCK_KEY

        if await pb._tentar_trava(trava, _MOTOR_LOCK_KEY):
            ok, esperou = True, 0.0
        else:
            self.fase = "esperando_flex"
            await self.andamento()
            ok, esperou = await pb._esperar_trava_flex(trava, _MOTOR_LOCK_KEY)
        self.flex = {"esperou_s": int(round(esperou)), "conseguiu": ok}
        if not ok:
            logger.warning(
                "atualizar_contas_flex_ocupado", job_id=str(self.job_id), esperou_s=int(esperou)
            )
            for c in flex:
                c.pular = {"motivo": pb.MSG_FLEX_OCUPADO}
            return
        shopee = [c for c in flex if c.plataforma == P.SHOPEE]
        if shopee and not await pb._tentar_trava(trava, _SHOPEE_SWEEP_LOCK_KEY):
            for c in shopee:
                c.pular = {"motivo": pb.MSG_SHOPEE_OCUPADA}

    async def rodar(self) -> None:
        await self.carregar()
        if self.modo == "so_vincular":
            from app.services.vincular_lidos import montar_regra

            async with session_scope() as s:
                self.regra = await montar_regra(s)
        # "Só vincular" não lê a loja: sem as travas do Flex e da rodada da Shopee.
        flex = [c for c in self.contas if c.pular is None and c.flex and c.leitor != "so_vincular"]
        tarefas: list[asyncio.Task] = []
        ticker: asyncio.Task | None = None
        try:
            async with AsyncExitStack() as pilha:
                if flex:
                    trava = await pilha.enter_async_context(session_scope())
                    await self._pegar_travas(trava, flex)
                self.fase = "lendo"
                await self.andamento()
                ticker = asyncio.create_task(self._ticker())
                ordem = self._ordem()
                tarefas = [asyncio.create_task(self._uma(c)) for c in ordem]
                if flex:
                    das_flex = [
                        t for c, t in zip(ordem, tarefas, strict=True) if c.flex and c.pular is None
                    ]
                    if das_flex:
                        await asyncio.wait(das_flex)
                    # A última conta ML/Shopee terminou: as travas do Flex e da
                    # rodada da Shopee soltam já (o resto segue sem elas).
                    await pilha.aclose()
                    self.flex["soltou_em"] = _now().isoformat()
                resultados = await asyncio.gather(*tarefas, return_exceptions=True)
            for c, r in zip(ordem, resultados, strict=True):
                if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError):
                    logger.warning(
                        "atualizar_contas_conta_quebrou",
                        job_id=str(self.job_id),
                        integration_id=str(c.id),
                        erro=f"{type(r).__name__}: {r}"[:300],
                    )
                    if c.detalhe is None:
                        await self._terminar(
                            c, {"resultado": "erro", "motivo": f"{type(r).__name__}: {r}"[:300]}
                        )
            self.fase = "terminou"
        finally:
            pendentes = [t for t in tarefas if not t.done()]
            if ticker is not None:
                ticker.cancel()
                pendentes.append(ticker)
            for t in pendentes:
                t.cancel()
            if pendentes:
                await asyncio.gather(*pendentes, return_exceptions=True)

    async def _uma(self, c: _Conta) -> None:
        if c.pular is not None:
            await self._terminar(
                c,
                {
                    "resultado": c.pular.get("resultado") or "pulada",
                    "motivo": c.pular.get("motivo"),
                },
            )
            return
        async with self.sem:
            restante = TETO_TAREFA_S - (time.monotonic() - self.t0)
            if restante < MINIMO_PARA_COMECAR_S:
                teto = round(TETO_TAREFA_S / 60)
                await self._terminar(
                    c, {"resultado": "nao_lida", "motivo": MSG_NAO_COUBE.format(teto=teto)}
                )
                return
            prazo = min(c.prazo, restante)
            pelo_teto = prazo < c.prazo
            inicio = _now()
            t_inicio = time.monotonic()
            c.comecou = True
            self.em_leitura[c.id] = {
                "integration_id": str(c.id),
                "conta": c.nome,
                "plataforma": c.plataforma.value if c.plataforma else None,
                "desde": inicio.isoformat(),
            }
            await self.andamento()
            try:
                ler = {
                    "vincular": self._ler_vincular,
                    "so_vincular": self._so_vincular,
                }.get(c.leitor or "", self._ler_lista)
                det = await asyncio.wait_for(ler(c), timeout=prazo)
            except TimeoutError as e:
                passou = time.monotonic() - t_inicio
                if passou < prazo * 0.95:
                    # Não foi o prazo desta conta: um timeout lá de dentro.
                    texto = f"{type(e).__name__}: {e}"[:300]
                    det = {"resultado": "erro", "motivo": texto, "dica": pb.DICA_LENTO}
                elif pelo_teto:
                    det = {
                        "resultado": "incompleta",
                        "motivo": f"cortada no teto de {round(TETO_TAREFA_S / 60)} min da tarefa",
                    }
                else:
                    det = {
                        "resultado": "incompleta",
                        "motivo": f"cortada no limite de {round(c.prazo / 60)} min da conta",
                        "dica": pb.DICA_LENTO,
                    }
                await self._parcial(c, det, inicio)
            except Exception as e:  # noqa: BLE001 — uma conta não derruba as outras
                texto = f"{type(e).__name__}: {e}"[:300]
                logger.warning(
                    "atualizar_contas_conta_falhou",
                    job_id=str(self.job_id),
                    integration_id=str(c.id),
                    conta=c.nome,
                    erro=texto,
                )
                det = {"resultado": "erro", "motivo": texto, "dica": pb._dica(texto)}
                await self._parcial(c, det, inicio)
            finally:
                self.em_leitura.pop(c.id, None)
            det["inicio"] = inicio.isoformat()
            det["segundos"] = int(round(time.monotonic() - t_inicio))
            await self._terminar(c, det)

    # -------------------------------------------------------------- leitores

    async def _ler_vincular(self, c: _Conta) -> dict[str, Any]:
        """A leitura do adaptador do Vincular (com o coletor) — só nesta conta."""
        from app.services.auto_link import ler_e_vincular_conta, somar_no_resumo

        async with session_scope() as cs:
            integ = await cs.get(Integration, c.id)
            if integ is None or integ.archived_at is not None:
                return {
                    "resultado": "pulada",
                    "motivo": MSG_APAGADA if integ is None else MSG_ARQUIVADA,
                }
            stats, pendente, leitura = await ler_e_vincular_conta(
                cs,
                self.job_id,
                integ,
                origem_leitura=ORIGEM,
                desde=self.desde.get(c.id),
                so_novos=self.modo == "novos",
            )
        somar_no_resumo(self.resumo_v, stats)
        if pendente:
            self.resumo_v["pending_integrations"] += 1
            self.resumo_v["failed_integrations"] += 1
        else:
            self.resumo_v["ok_integrations"] += 1
        leitura = leitura or {}
        guardou = bool(leitura.get("leitura_id"))
        if pendente:
            erro = str(stats.get("error") or "o Vincular desta conta não terminou")
            resultado, motivo, dica = "erro", erro[:300], pb._dica(erro)
        else:
            resultado = leitura.get("resultado") or "incompleta"
            motivo = (
                None if resultado == "lida_inteira" else (leitura.get("motivo") or MSG_SEM_DIZER)
            )
            dica = None
        return {
            "resultado": resultado,
            "motivo": motivo,
            "dica": dica,
            "leitura_id": leitura.get("leitura_id"),
            "lidas": leitura.get("lidas") if guardou else _vistos_pelo_vincular(stats),
            "novas": leitura.get("novas") if guardou else 0,
            "voltaram": leitura.get("voltaram") if guardou else 0,
            "sumiram": leitura.get("sumiram") if guardou else 0,
            "criados": stats.get("created", 0),
            "movidos": stats.get("repointed", 0),
            "manual_mantido": stats.get("manual_mantido", 0),
            "desfeito_a_mao": stats.get("desfeito_a_mao", 0),
            "mortos": stats.get("mortos", 0),
            "revividos": stats.get("revividos", 0),
            "sem_produto": stats.get("not_found", 0),
            "sku_vazio": stats.get("sku_vazio", 0),
            "mudancas": stats.get("mudancas") or [],
            "skus_sem_produto": stats.get("skus_sem_produto") or [],
        }

    async def _so_vincular(self, c: _Conta) -> dict[str, Any]:
        """M-815 "Só vincular": sem ler a loja, o vínculo pela regra que vale nas variações já
        guardadas desta conta (services/vincular_lidos)."""
        from app.services.vincular_lidos import vincular_conta

        async with session_scope() as cs:
            integ = await cs.get(Integration, c.id)
            if integ is None or integ.archived_at is not None:
                return {
                    "resultado": "pulada",
                    "motivo": MSG_APAGADA if integ is None else MSG_ARQUIVADA,
                }
            r = await vincular_conta(cs, integ, self.regra)
        self.resumo_v["created"] += r["created"]
        self.resumo_v["already_present"] += r["already_present"]
        self.resumo_v["not_found"] += r["not_found"]
        self.resumo_v["sku_vazio"] += r["sku_vazio"]
        self.resumo_v["sku_ambiguo"] += r["sku_ambiguo"]
        self.resumo_v["desfeito_a_mao"] += r["desfeito_a_mao"]
        self.resumo_v["mortos_nao_criados"] += r["mortos_nao_criados"]
        self.resumo_v["skipped"] += r["skipped"]
        self.resumo_v["mudancas"].extend(r["mudancas"])
        if self.regra is not None and self.regra.sem_tag is not None:
            self.resumo_v["criados_sem_tag"] = (
                self.resumo_v.get("criados_sem_tag", 0) + r["criados_sem_tag"]
            )
        self.resumo_v["ok_integrations"] += 1
        return {
            "resultado": "vinculada",
            "motivo": None,
            "lidas": 0,
            "novas": 0,
            "criados": r["created"],
            "movidos": 0,
            "desfeito_a_mao": r["desfeito_a_mao"],
            "sem_produto": r["not_found"],
            "sku_vazio": r["sku_vazio"],
            "mudancas": r["mudancas"],
        }

    async def _ler_lista(self, c: _Conta) -> dict[str, Any]:
        """Carrefour: a lista da conta e o vínculo pela lista SÓ nela (a rotina
        das 02h/14h faz o mesmo para todas)."""
        from app.services.listings_import import (
            _create_product_links_for_matched,
            _link_by_sku,
            importar_anuncios_conta,
        )

        leitura: dict[str, Any] = {}
        async with session_scope() as cs:
            integ = await cs.get(Integration, c.id)
            if integ is None or integ.archived_at is not None:
                return {
                    "resultado": "pulada",
                    "motivo": MSG_APAGADA if integ is None else MSG_ARQUIVADA,
                }
            r = await importar_anuncios_conta(
                cs, integ, origem=ORIGEM, job_id=self.job_id, leitura=leitura
            )
            na_lista = await _link_by_sku(cs, integration_ids=[c.id])
            criados = await _create_product_links_for_matched(cs, integration_ids=[c.id])
        guardou = bool(leitura.get("leitura_id"))
        resultado = leitura.get("resultado") or (
            "lida_inteira" if r.get("leitura_completa") else "incompleta"
        )
        lidas_lista = (
            int(r.get("created") or 0) + int(r.get("updated") or 0) + int(r.get("skipped") or 0)
        )
        self.resumo_v["created"] += criados
        self.resumo_v["ok_integrations"] += 1
        motivo = None if resultado == "lida_inteira" else (leitura.get("motivo") or MSG_SEM_DIZER)
        return {
            "resultado": resultado,
            "motivo": motivo,
            "leitura_id": leitura.get("leitura_id"),
            "lidas": leitura.get("lidas") if guardou else lidas_lista,
            "novas": leitura.get("novas") if guardou else int(r.get("created") or 0),
            "voltaram": leitura.get("voltaram") if guardou else 0,
            "sumiram": leitura.get("sumiram") if guardou else 0,
            "criados": criados,
            "movidos": 0,
            "ligados_na_lista": na_lista,
        }


async def _gravar_fim(
    job_id: UUID,
    status: BackgroundJobStatus,
    erro: str | None,
    resultado: dict[str, Any],
    processed: int,
) -> None:
    """Estado final numa sessão limpa: o job nunca fica RUNNING sem dono (a
    trava de massa é global)."""
    try:
        async with session_scope() as s:
            await s.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == job_id)
                .values(
                    status=status,
                    error=erro,
                    result=resultado,
                    processed=processed,
                    finished_at=_now(),
                    last_heartbeat_at=_now(),
                )
            )
    except Exception:  # noqa: BLE001
        logger.exception("atualizar_contas_fim_falhou", job_id=str(job_id))


async def run_atualizar_contas(job_id: UUID, integration_ids: list[UUID]) -> None:
    """O job do Atualizar por conta (ver o cabeçalho do módulo).

    Idempotente: rodada repetida pelo arq com o job já terminado não faz nada;
    com o job ainda RUNNING (worker morto no meio) recomeça do zero — o
    Vincular e a lista são por chave única, a leitura nova é outra linha da
    `listing_leituras`. Timeout/reinício no meio → FAILED 'interrompido', com
    um detalhe para cada conta (as que não começaram ficam "não lida")."""
    async with session_scope() as s:
        job = await s.get(BackgroundJob, job_id)
        if job is None:
            logger.error("atualizar_contas_job_missing", job_id=str(job_id))
            return
        if job.finished_at is not None or job.status in _TERMINAIS:
            logger.info("atualizar_contas_ja_terminado", job_id=str(job_id), status=str(job.status))
            return
        # M-776: os nomes do cadastro de Plataforma, lidos uma vez por job.
        await plataformas_do_cadastro(s)
        modo = (job.payload or {}).get("modo")
        modo = modo if modo in MODOS else None
        job.status = BackgroundJobStatus.RUNNING
        job.started_at = _now()
        job.last_heartbeat_at = _now()
        job.processed = 0
        job.total = len(dict.fromkeys(integration_ids))
        job.error = None
        job.result = {}
        # Rodada repetida (worker morto no meio): os detalhes da anterior saem,
        # senão a conta aparecia duas vezes.
        await s.execute(
            text(f'DELETE FROM "{_schema()}".background_job_details WHERE job_id = :jid'),
            {"jid": str(job_id)},
        )

    rodada = _Rodada(job_id, list(integration_ids), modo=modo)
    status_final: BackgroundJobStatus | None = None
    erro: str | None = None
    try:
        async with sinal_de_vida(job_id):
            await rodada.rodar()
        status_final, erro = rodada.status_final()
    except Exception as e:  # noqa: BLE001
        logger.exception("atualizar_contas_falhou", job_id=str(job_id))
        status_final = BackgroundJobStatus.FAILED
        erro = f"{type(e).__name__}: {e}"[:1000]
        rodada.fase = "erro"
    finally:
        # Timeout do arq e reinício do worker chegam como CancelledError (não é
        # Exception): sem isto o job ficava 'running' para sempre na tela.
        if status_final is None:
            status_final = BackgroundJobStatus.FAILED
            erro = "interrompido (timeout/reinício)"
            rodada.fase = "interrompida"
        try:
            await rodada.fechar_faltantes()
        except BaseException:  # noqa: BLE001 — o fim do job vem antes de tudo
            logger.exception("atualizar_contas_faltantes_falhou", job_id=str(job_id))
        try:
            # M-815: quantas variações guardadas dessas contas continuam sem vínculo.
            from app.services.vincular_lidos import sem_vinculo_nas_contas

            async with session_scope() as s:
                rodada.sem_vinculo = await sem_vinculo_nas_contas(
                    s, [c.id for c in rodada.contas if c.plataforma is not None]
                )
        except BaseException:  # noqa: BLE001 — é só o número do aviso final
            logger.exception("atualizar_contas_sem_vinculo_falhou", job_id=str(job_id))
        await _gravar_fim(job_id, status_final, erro, rodada.resultado(final=True), rodada.feitas)
