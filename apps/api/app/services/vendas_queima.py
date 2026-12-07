"""M-549 (06/12/2026) — queima de estoque: o Vendas desliga sozinho quando o Disponível chega a 0 e
religa quando volta peça.

Pedido do dono (06/12/2026, aprovado sobre a Prévia 107): "produto da categoria de venda que não
tem exigência para 'obedecer à margem mínima', estiver com estoque disponível 0, deve se desmarcar
dentro da tabela de produtos a flag vendas, para que o mesmo não apareça na tabela de vendas… são
produtos que fazem parte de queima de estoque. Então, a transição na tabela de vendas é sempre
temporária."

A RODADA (`rodar`, a cada 5 min no worker, logo ANTES do acerto das linhas da tela Vendas — o cron
`vendas_linhas_ciclo` roda esta e depois o `vendas_linhas_acerto`, então a linha sai no mesmo
ciclo):
  1. Chave desligada (config.vendas_queima_estoque, VENDAS_QUEIMA_ESTOQUE no .env; nasce ligada):
     não lê nem grava nada.
  2. Lê o Disponível de todos os códigos do ERP numa leitura (services/disponivel_erp) e o cadastro
     do ERP (o CSV de produtos, a mesma leitura do acerto da M-526). ERP sem resposta (qualquer das
     duas): a rodada inteira não faz nada.
  3. Cada NÚMERO (a chave do interruptor, produto_regras.sku_base) com código ativo: a categoria de
     venda CADASTRADA de cada código ativo (a mesma ligação do acerto da M-526,
     linhas_do_cadastro_leitura.carregar_codigos — não o nome nem a Condição) e o
     `segments.obedece_margem_minima` dela.
       * todos numa categoria que NÃO obedece → entra na regra;
       * categorias que divergem (uma obedece, outra não; ou algum código sem categoria): não mexe
         e vai para a lista `divergentes`;
       * os outros (obedecem, ou sem categoria): fora da regra.
  4. Disponível do número (disponivel_erp.DisponivelNumero.total): soma dos Simples de qualquer tag
     (ativos ou não), só kit = os kits; desconhecido = None (não mexe; lista `desconhecidos`).
  5. Desliga: na regra, Vendas = Sim e Disponível ≤ 0 → Vendas = Não com a marca
     (produto_regras.vendas_desligado_pelo_sistema_em = agora), Histórico como "Sistema" com o
     motivo "queima de estoque sem Disponível".
     Religa: Vendas = Não COM a marca e Disponível > 0 (devolução, entrada, recontagem) → Vendas =
     Sim, marca vazia, Histórico "Sistema: voltou estoque". Religa mesmo que a categoria tenha
     mudado depois (a marca é só da regra; divergentes ficam). O que uma pessoa desligou à mão (sem
     a marca) NUNCA é religado; mexer no Vendas por qualquer caminho apaga a marca (o gatilho da
     migration 0586).
  6. Cada troca grava com a condição de ainda estar como foi lida (a pessoa que mexeu entre a
     leitura e a gravação vence: nada é gravado para aquele número); commit; havendo troca, pede o
     acerto das linhas (linhas_do_cadastro_acerto.pedir). A linha cujo número saiu pela queima é
     desativada mesmo com anúncio ativo, preço fixado ou cartão da Conferência e volta (o mesmo id)
     quando ele é religado (M-549 item 7, linhas_do_cadastro.linhas_da_queima).
`simular=True` (o roteiro scripts/vendas_queima_m549): faz as contas e devolve a rodada SEM gravar
(nem a chave é olhada: mostra o que a rodada faria com ela ligada).

TROCA DE TAG NO ERP (item 4 do pedido): Transferir (a001.cd → a001.pi, a antiga loja Centro de
Distribuição) e Trocar a tag são UM comando do ERP cada, numa transação do SQLite (saída e entrada
juntas, erp_local/estoque_proprio._transfer); a leitura do Disponível é uma transação de leitura só
(uma foto do banco). A rodada nunca vê o meio do caminho — e, como a soma é por número, uma troca
de tag do mesmo número nem muda a soma.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.models import ProdutoRegra, Segment
from app.services import disponivel_erp as derp
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as linhas_acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from app.services.produto_composicao import ordem_natural
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()

DESLIGAR = "desligou"
RELIGAR = "religou"
MOTIVO_DESLIGA = "queima de estoque sem Disponível"
MOTIVO_RELIGA = "voltou estoque"

# Situação da rodada.
DESLIGADA = "desligada"  # a chave (VENDAS_QUEIMA_ESTOQUE) está desligada: nada lido nem gravado
ERP_FORA = "erp_fora"  # o ERP não respondeu (Disponível ou cadastro): nada gravado
EM_DIA = "em_dia"  # nada a trocar
GRAVOU = "gravou"  # trocou algum número
SIMULADA = "simulada"  # o roteiro: as contas, sem gravar


def ligada() -> bool:
    return bool(get_settings().vendas_queima_estoque)


# --------------------------------------------------------------- a regra (PURA)


@dataclass(frozen=True)
class NumeroCadastro:
    """Um número do cadastro com o que a regra olha: o Vendas, a marca, e (de cada código ATIVO)
    se a categoria de venda cadastrada obedece à margem mínima (None = sem categoria) e o nome."""

    numero: str
    vendas: bool
    marcado: bool
    obedece: tuple[bool | None, ...]
    categorias: tuple[str, ...] = ()


@dataclass(frozen=True)
class Troca:
    numero: str
    acao: str  # DESLIGAR | RELIGAR
    disponivel: derp.DisponivelNumero
    categorias: tuple[str, ...] = ()

    @property
    def texto(self) -> str:
        return f"{self.numero} (Disponível: {self.disponivel.texto})"


@dataclass
class Plano:
    trocas: list[Troca] = field(default_factory=list)
    divergentes: list[str] = field(default_factory=list)
    desconhecidos: list[str] = field(default_factory=list)

    def com(self, acao: str) -> list[Troca]:
        return [t for t in self.trocas if t.acao == acao]


def decidir(
    cadastro: Iterable[NumeroCadastro], disponivel: Mapping[str, derp.DisponivelNumero]
) -> Plano:
    """A regra (itens 2, 5, 6 e 8 do pedido) sobre os números do cadastro. PURA."""
    plano = Plano()
    for n in sorted(cadastro, key=lambda x: ordem_natural(x.numero)):
        flags = set(n.obedece)
        if False in flags and len(flags) > 1:
            cats = ", ".join(n.categorias) or "—"
            plano.divergentes.append(f"{n.numero}: categorias de venda que divergem ({cats})")
            continue
        na_regra = flags == {False}
        quer_desligar = na_regra and n.vendas
        quer_religar = n.marcado and not n.vendas
        if not (quer_desligar or quer_religar):
            continue
        d = disponivel.get(n.numero)
        total = d.total if d is not None else None
        if d is None or total is None:
            texto = d.texto if d is not None else "sem código no ERP"
            plano.desconhecidos.append(f"{n.numero}: Disponível desconhecido ({texto})")
            continue
        if quer_desligar and total <= 0:
            plano.trocas.append(Troca(n.numero, DESLIGAR, d, n.categorias))
        elif quer_religar and total > 0:
            plano.trocas.append(Troca(n.numero, RELIGAR, d, n.categorias))
    return plano


def numeros_do_cadastro(
    codigos: Iterable[ldc.Codigo],
    obedece: Mapping[UUID, bool],
    marcados: Iterable[str],
) -> list[NumeroCadastro]:
    """Os números com código ATIVO (o Vendas e a categoria vêm do código ativo, como a lista do
    Produtos 2), com a marca. PURA."""
    ativos: dict[str, list[ldc.Codigo]] = defaultdict(list)
    for c in codigos:
        if c.ativo:
            ativos[c.numero].append(c)
    marca = set(marcados)
    out: list[NumeroCadastro] = []
    for numero, cs in ativos.items():
        cs.sort(key=lambda c: ordem_natural(c.codigo))
        out.append(
            NumeroCadastro(
                numero=numero,
                vendas=cs[0].vendas,
                marcado=numero in marca,
                obedece=tuple(
                    obedece.get(c.categoria_id) if c.categoria_id is not None else None for c in cs
                ),
                categorias=tuple(dict.fromkeys(c.categoria or "sem categoria" for c in cs)),
            )
        )
    return out


# --------------------------------------------------------------- a rodada


@dataclass
class Rodada:
    situacao: str
    plano: Plano = field(default_factory=Plano)
    # Os números trocados de verdade (sem os que uma pessoa mexeu no meio).
    desligados: list[str] = field(default_factory=list)
    religados: list[str] = field(default_factory=list)
    erro: str = ""
    em: datetime = field(default_factory=lambda: datetime.now(UTC))
    # O que a rodada leu (o roteiro de simulação mostra quem está na tela Vendas).
    produtos: list[leitura.ProdutoErp] = field(default_factory=list)

    def como_dict(self) -> dict:
        return {
            "situacao": self.situacao,
            "desligou": list(self.desligados),
            "religou": list(self.religados),
            "divergentes": list(self.plano.divergentes),
            "desconhecidos": list(self.plano.desconhecidos),
            "erro": self.erro,
            "em": self.em.isoformat(),
        }


async def _ler_cadastro(
    session: AsyncSession, produtos: Sequence[leitura.ProdutoErp]
) -> list[NumeroCadastro]:
    codigos = await leitura.carregar_codigos(session, produtos)
    obedece = dict((await session.execute(select(Segment.id, Segment.obedece_margem_minima))).all())
    marcados = (
        await session.execute(
            select(ProdutoRegra.sku_base).where(
                ProdutoRegra.vendas_desligado_pelo_sistema_em.is_not(None)
            )
        )
    ).scalars()
    return numeros_do_cadastro(codigos, obedece, marcados)


def _acao_historico(t: Troca) -> str:
    motivo = MOTIVO_DESLIGA if t.acao == DESLIGAR else MOTIVO_RELIGA
    return f"Sistema: {motivo} (M-549; Disponível no Estoque: {t.disponivel.texto})"


async def _gravar(session: AsyncSession, trocas: Sequence[Troca]) -> tuple[list[str], list[str]]:
    """Grava cada troca com a condição de ainda estar como foi lida, com o Histórico. NÃO
    commita."""
    t = ProdutoRegra.__table__
    desligados: list[str] = []
    religados: list[str] = []
    for troca in trocas:
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        if troca.acao == DESLIGAR:
            # Sem registro = Vendas Sim (o padrão): o registro nasce desligado.
            stmt = pg_insert(t).values(
                sku_base=troca.numero,
                vendas=False,
                vendas_desligado_pelo_sistema_em=func.now(),
                atualizado_por=None,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[t.c.sku_base],
                set_={
                    "vendas": False,
                    "vendas_desligado_pelo_sistema_em": func.now(),
                    "atualizado_por": None,
                    "atualizado_em": func.now(),
                },
                where=t.c.vendas.is_(True),
            )
        else:
            stmt = (
                update(t)
                .where(
                    t.c.sku_base == troca.numero,
                    t.c.vendas.is_(False),
                    t.c.vendas_desligado_pelo_sistema_em.is_not(None),
                )
                .values(
                    vendas=True,
                    vendas_desligado_pelo_sistema_em=None,
                    atualizado_por=None,
                    atualizado_em=func.now(),
                )
            )
        if (await session.execute(stmt)).rowcount:
            (desligados if troca.acao == DESLIGAR else religados).append(troca.numero)
            await historico_sistema.registrar(
                session,
                req_id,
                metodo="PUT",
                rota=f"/api/produto-regras/{troca.numero}",
                acao=_acao_historico(troca),
            )
    await historico_sistema.desmarcar(session)
    return desligados, religados


async def rodar(
    session: AsyncSession,
    *,
    simular: bool = False,
    produtos: Sequence[leitura.ProdutoErp] | None = None,
    saldos: Sequence[derp.SaldoCodigo] | None = None,
) -> Rodada:
    """Uma rodada. `produtos`/`saldos` = o cadastro e o Disponível do ERP (sem eles, pede ao serviço
    erp). Faz o commit (ou o rollback) dela. Com `simular`, só lê (e devolve o plano)."""
    if not simular and not ligada():
        await session.rollback()
        return Rodada(DESLIGADA)
    try:
        if saldos is None:
            saldos = await derp.ler_saldos()
        if produtos is None:
            produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
    except (derp.ErpSemRespostaError, leitura.CadastroErpError) as e:
        await session.rollback()
        return Rodada(ERP_FORA, erro=str(e))
    tags = await tags_de_envio(session)
    disponivel = derp.por_numero(saldos, tags)
    plano = decidir(await _ler_cadastro(session, produtos), disponivel)
    rodada = Rodada(SIMULADA if simular else EM_DIA, plano=plano, produtos=list(produtos))
    if simular or not plano.trocas:
        await session.rollback()
        return rodada
    try:
        rodada.desligados, rodada.religados = await _gravar(session, plano.trocas)
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    if rodada.desligados or rodada.religados:
        rodada.situacao = GRAVOU
        await linhas_acerto.pedir(session)
    return rodada
