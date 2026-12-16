"""Devolução por peça → chamado que COBRA a plataforma pelo custo das peças (M-835, parte C).

Pedido M-835 do Harry (13/12/2026, "Devolução vai para Pedidos", parte C de 8). Ao salvar a janela
da devolução por peça (rota da parte B, M-834), o pedido ganha UM chamado na plataforma, pelo nº do
marketplace, somando o que cada peça tem a cobrar:

- chegou = Sim: Manutenção ou Perdimento com "Foi defeito de fábrica?" = Não;
- chegou = Não: Perdimento ou Problemas.
  De fábrica, Resolvido e Entregue nunca cobram.

Quanto: Perdimento e Problemas = o Custo da peça gravado ao salvar (nunca o valor da venda);
Manutenção = a soma dos serviços lançados. O total vai no "Valor cobrado" do chamado
(`Chamado.valor_cobrado`) e o de cada peça em `Chamado.cobranca`, com a conta no texto:
"Limpeza R$ 30,00 + Troca de película R$ 15,00 (dg060) + Perdimento Relógio R$ 65,00 (a004,
custo) = R$ 110,00". Peça que muda antes da decisão refaz o valor; nada a cobrar → Encerrado,
como hoje.

CHAVE `chamados_cobranca_plataforma_ativa` (nasce DESLIGADA): desligada, o chamado e o valor
ficam registrados no DaVinci (canal `manual`, o texto que iria no histórico) e NADA novo vai para
ML/Shopee/TikTok. Ligada, a abertura fica `pendente` no canal `api` e o disparo de hoje
(`chamados_devolucao._disparar`, varrido pelo cron de hora em hora) leva o motivo que sai da
situação da peça (`MOTIVO_EQUIVALENTE`) e o valor no texto. Amazon: registrado com o aviso de
abrir na mão (não fala com ninguém).

Chamado reembolsado (`reembolsar`): quando a pessoa grava Valor > 0 (o `/resolver` ou a coluna
Valor) ou a plataforma paga a compensação lida pela API, o SISTEMA cria em Pedidos › Reembolsos
UMA linha POSITIVA por peça cobrada — proporcional ao cobrado quando pagou diferente do total —,
origem `chamado`, `origem_ref` "chamado:<chamado>:<peça>" (o índice único: nunca duplica). Essas
linhas são internas: valem com a chave desligada. Perdemos: nenhuma linha.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Chamado, Devolution
from app.models.reembolso import ORIGEM_CHAMADO, Reembolso
from app.services import chamados as chamados_svc
from app.services import reembolsos as reembolsos_svc
from app.services import sku_tag_envio
from app.services.importacao_estoque import codigo_sem_tag
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

# As situações do pedido (Cadastros › Pedidos › Situação; models/pedido_situacao.py).
SIT_ENTREGUE = 83953
SIT_PERDIMENTO = 83956
SIT_PROBLEMAS = 83960
SIT_MANUTENCAO = 84677
SIT_RESOLVIDO = 545902
NOME_SITUACAO: dict[int, str] = {
    SIT_ENTREGUE: "Entregue",
    SIT_PERDIMENTO: "Perdimento",
    SIT_PROBLEMAS: "Problemas",
    SIT_MANUTENCAO: "Manutenção",
    SIT_RESOLVIDO: "Resolvido",
}
_SITUACAO_POR_NOME = {v.lower(): k for k, v in NOME_SITUACAO.items()}

# O que se pede à plataforma (item 4 do texto), da mais forte para a mais fraca: o chamado é um
# só por pedido, então vale a mais forte das peças cobradas.
PEDE_OUTRO_PRODUTO = "outro_produto"  # Perdimento com "Chegou outro produto no lugar"
PEDE_DANIFICADO = "danificado"  # Manutenção ou Perdimento que chegou: danificado ou usado
PEDE_SEM_PACOTE = "sem_pacote"  # Perdimento sem pacote: a defesa do só reembolso
PEDE_NAO_CHEGOU = "nao_chegou"  # Problemas: o pacote não chegou
PRIORIDADE = (PEDE_OUTRO_PRODUTO, PEDE_DANIFICADO, PEDE_SEM_PACOTE, PEDE_NAO_CHEGOU)
# O motivo da tela antiga que leva o disparo de hoje ao mesmo pedido na plataforma
# (chamados_devolucao.MOTIVO_ML / MOTIVO_TIKTOK / MOTIVO_SHOPEE):
#   danificado → SRF2 / _5 / "physical damage"; outro produto → SRF4 / _1 / "wrong return
#   product"; não chegou → SRF7 / _4 / robô do Assistente na Shopee; sem pacote → o mesmo
#   "não recebido" com a condição "Não devolvido": no só reembolso da Shopee/TikTok, a defesa
#   que a IA já escreve (chamados_devolucao._so_reembolso).
MOTIVO_EQUIVALENTE: dict[str, str] = {
    PEDE_OUTRO_PRODUTO: "golpe",
    PEDE_DANIFICADO: "danificado (outros)",
    PEDE_SEM_PACOTE: "não recebido",
    PEDE_NAO_CHEGOU: "não recebido",
}
CONDICAO_SEM_PACOTE = "Não devolvido"

OBS_ABERTURA = "Aberto pela devolução por peça — cobra "
EVENTO_DESLIGADA = (
    "Não enviado à plataforma: o envio do chamado com valor está desligado "
    "(chave CHAMADOS_COBRANCA_PLATAFORMA_ATIVA)."
)
REF_PREFIXO = "chamado:"
_CENTAVO = Decimal("0.01")


# ---------------------------------------------------------------- leitura da peça


@dataclass(frozen=True)
class Peca:
    """O que a C lê de uma peça da devolução (uma linha de `devolutions`, gravada pela B)."""

    id: str
    codigo: str
    nome: str
    situacao_id: int | None
    chegou: bool | None
    fabrica: bool | None
    servicos: tuple[tuple[str, Decimal], ...]
    custo: Decimal | None
    outro_produto: bool
    pedido_marketplace: str
    pedido_bling: str
    conta: str
    # O "valor a cobrar" que a B gravou (`peca_valor_cobrar`, mesma regra): decide SE a peça
    # cobra e quanto (a resposta do Salvar mostra o dela). None = a B não gravou.
    valor_cobrar: Decimal | None = None


@dataclass(frozen=True)
class Cobrada:
    """Uma peça com o que cobrar: o valor e as partes que aparecem na conta do texto."""

    peca: Peca
    valor: Decimal
    partes: tuple[tuple[str, Decimal], ...]
    pede: str
    custo: bool = False  # o valor é o custo da peça (Perdimento/Problemas)


@dataclass
class Resultado:
    chamado: Chamado | None
    valor: Decimal = Decimal("0")
    texto: str = ""
    cobradas: list[Cobrada] = field(default_factory=list)
    acao: str = "nada"  # aberto | refeito | igual | encerrado | decidido | nada
    enviado: bool = False  # True só quando a abertura foi para a fila da API (chave ligada)

    def para_a_resposta(self) -> dict[str, Any] | None:
        """O pedaço `chamado` da resposta do Salvar (a tela mostra)."""
        if self.chamado is None or not self.cobradas:
            return None
        return {
            "chamado_id": str(self.chamado.id),
            "texto": self.texto,
            "valor": float(self.valor),  # como o "cobrar" da B (110.0)
            "acao": self.acao,
            "enviado": self.enviado,
        }


def ativa() -> bool:
    return bool(get_settings().chamados_cobranca_plataforma_ativa)


def _txt(v: object) -> str:
    return str(v or "").strip()


def _dec(v: object) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    return d.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _situacao_id(v: object) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, int):
        return v
    s = _txt(v)
    if s.isdigit():
        return int(s)
    return _SITUACAO_POR_NOME.get(s.lower())


def _servicos(v: object) -> tuple[tuple[str, Decimal], ...]:
    out: list[tuple[str, Decimal]] = []
    for s in v or []:
        if not isinstance(s, dict):
            continue
        valor = _dec(s.get("valor"))
        if valor is None or valor <= 0:
            continue
        nome = _txt(s.get("nome") or s.get("servico") or s.get("servico_nome")) or "Serviço"
        out.append((nome, valor))
    return tuple(out)


def ler_peca(d: Devolution, tags: Sequence[str] = ()) -> Peca:
    """A peça pelas colunas `peca_*` da parte B (M-834; contrato_devolucao_1412.md §1). O código
    sem a tag de envio (dg060.pi → dg060), como a janela e a B mostram (`tags` = a lista "Tag de
    envio", sku_tag_envio.tags_de_envio)."""
    return Peca(
        id=str(d.id),
        codigo=codigo_sem_tag(_txt(d.sku), tags),
        nome=_txt(d.produtos),
        situacao_id=_situacao_id(getattr(d, "peca_situacao_id", None)),
        chegou=getattr(d, "peca_chegou", None),
        fabrica=getattr(d, "peca_fabrica", None),
        servicos=_servicos(getattr(d, "peca_servicos", None)),
        custo=_dec(getattr(d, "peca_custo", None)),
        outro_produto=bool(getattr(d, "peca_produto_veio", None)),
        pedido_marketplace=_txt(d.pedido_marketplace),
        pedido_bling=_txt(d.pedido_bling),
        conta=_txt(d.conta),
        valor_cobrar=_dec(getattr(d, "peca_valor_cobrar", None)),
    )


# ---------------------------------------------------------------- o que cobrar


def o_que_cobrar(p: Peca) -> Cobrada | None:
    """Regra dos itens 1 e 2 do texto (a mesma de devolucao_pecas.valor_a_cobrar, da B). Com o
    valor gravado pela B, vale o dela: 0 não cobra; diferente do daqui, uma parte só com ele
    (a soma do chamado bate com o "cobrar" da resposta do Salvar)."""
    minha = _regra(p)
    b = p.valor_cobrar
    if b is None or (minha is not None and minha.valor == b):
        return minha
    if b <= 0:
        return None
    if p.situacao_id == SIT_RESOLVIDO and p.servicos and sum(v for _, v in p.servicos) == b:
        # A Manutenção finalizada (F; contrato §6): vira Resolvido e mantém serviços e valor —
        # segue cobrando como Manutenção (o chamado não muda).
        return Cobrada(replace(p, situacao_id=SIT_MANUTENCAO), b, p.servicos, PEDE_DANIFICADO)
    nome_sit = NOME_SITUACAO.get(p.situacao_id or 0, "")
    pede = minha.pede if minha is not None else _pede_da_situacao(p)
    logger.warning(
        "chamado_cobranca_valor_diferente", peca=p.id, b=str(b), c=str(minha and minha.valor)
    )
    return Cobrada(p, b, ((f"{nome_sit} {p.nome}".strip(), b),), pede)


def _pede_da_situacao(p: Peca) -> str:
    if p.chegou is False:
        return PEDE_SEM_PACOTE if p.situacao_id == SIT_PERDIMENTO else PEDE_NAO_CHEGOU
    return PEDE_OUTRO_PRODUTO if p.outro_produto else PEDE_DANIFICADO


def _regra(p: Peca) -> Cobrada | None:
    """Fábrica desconhecida não cobra (lado seguro)."""
    sit = p.situacao_id
    nome_sit = NOME_SITUACAO.get(sit or 0, "")
    custo = p.custo if p.custo is not None and p.custo > 0 else None
    if p.chegou is False:
        if sit in (SIT_PERDIMENTO, SIT_PROBLEMAS) and custo is not None:
            pede = PEDE_SEM_PACOTE if sit == SIT_PERDIMENTO else PEDE_NAO_CHEGOU
            return Cobrada(p, custo, ((f"{nome_sit} {p.nome}".strip(), custo),), pede, custo=True)
        return None
    if p.chegou is not True or p.fabrica is not False:
        return None
    if sit == SIT_MANUTENCAO:
        total = sum((v for _, v in p.servicos), Decimal("0"))
        if total > 0:
            return Cobrada(p, total, p.servicos, PEDE_DANIFICADO)
        return None
    if sit == SIT_PERDIMENTO and custo is not None:
        pede = PEDE_OUTRO_PRODUTO if p.outro_produto else PEDE_DANIFICADO
        return Cobrada(p, custo, ((f"{nome_sit} {p.nome}".strip(), custo),), pede, custo=True)
    return None


def reais(v: Decimal) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_da_conta(cobradas: list[Cobrada]) -> str:
    """ "Limpeza R$ 30,00 + Troca de película R$ 15,00 (dg060) + Perdimento Relógio R$ 65,00
    (a004, custo) = R$ 110,00"."""
    pedacos = []
    for c in cobradas:
        partes = " + ".join(f"{nome} {reais(v)}" for nome, v in c.partes)
        quem = c.peca.codigo or c.peca.nome or "peça"
        pedacos.append(f"{partes} ({quem}, custo)" if c.custo else f"{partes} ({quem})")
    total = sum((c.valor for c in cobradas), Decimal("0"))
    return " + ".join(pedacos) + f" = {reais(total)}"


def o_que_pedir(cobradas: list[Cobrada]) -> str | None:
    pedidos = {c.pede for c in cobradas}
    return next((p for p in PRIORIDADE if p in pedidos), None)


def _registro(cobradas: list[Cobrada]) -> list[dict[str, Any]]:
    return [
        {
            "peca": c.peca.id,
            "codigo": c.peca.codigo,
            "nome": c.peca.nome,
            "situacao_id": c.peca.situacao_id,
            "situacao": NOME_SITUACAO.get(c.peca.situacao_id or 0),
            "valor": str(c.valor),
            "pede": c.pede,
        }
        for c in cobradas
    ]


# ---------------------------------------------------------------- o chamado


async def chamado_do_pedido(
    session: AsyncSession, pedido_marketplace: str, pedidos_bling: set[str]
) -> Chamado | None:
    """O chamado de devolução do pedido: pelo nº do marketplace (o da parte C) ou pelo do
    sistema (o que a tela antiga abriu pelo motivo) — UM por pedido. O não concluído vence;
    depois o que já cobra; depois o mais recente. O concluído também vale (fica "decidido":
    nunca nasce um 2º chamado do mesmo pedido)."""
    conds = []
    if pedido_marketplace:
        conds.append(Chamado.pedido_marketplace == pedido_marketplace)
    if pedidos_bling:
        conds.append(Chamado.pedido_bling.in_(sorted(pedidos_bling)))
    if not conds:
        return None
    rows = (
        (
            await session.execute(
                select(Chamado)
                .where(Chamado.origem == "devolucao", or_(*conds))
                .order_by(Chamado.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    # O nº do sistema se repete entre anos: o chamado achado só por ele que é de OUTRO nº do
    # marketplace é de outro pedido (o de 2025 com o mesmo nº) e não vale para este.
    mkt = (pedido_marketplace or "").strip()
    rows = [c for c in rows if not (mkt and (c.pedido_marketplace or "").strip() not in ("", mkt))]
    if not rows:
        return None
    # min() fica com o 1º empatado: o mais recente.
    return min(rows, key=lambda c: (bool(c.resolvido), c.cobranca is None))


def _mesmo(antes: list | None, agora: list[dict[str, Any]]) -> bool:
    """O mesmo registro de cobrança, sem olhar a ordem das peças."""
    if antes is None:
        return False

    def chave(r: object) -> str:
        return str(r.get("peca")) if isinstance(r, dict) else ""

    return sorted(antes, key=chave) == sorted(agora, key=chave)


def _encerrado_pela_cobranca(ch: Chamado) -> bool:
    """Encerrado pela própria C (nada sobrou a cobrar: `cobranca` = []), sem decisão."""
    return (
        ch.status_plataforma == chamados_svc.STATUS_ENCERRADO
        and not ch.resolvido
        and isinstance(ch.cobranca, list)
        and not ch.cobranca
    )


def _decidido(ch: Chamado) -> bool:
    return bool(ch.resolvido) or ch.status_plataforma in chamados_svc.STATUS_FINAIS


async def cobrar_devolucao(
    session: AsyncSession, pecas: list[Devolution], *, autor_nome: str | None = None
) -> Resultado:
    """O gancho que o Salvar da parte B chama DEPOIS de gravar as peças, com TODAS as peças do
    pedido, na mesma transação. Abre, refaz ou encerra o chamado do pedido. NÃO commita."""
    tags = await sku_tag_envio.tags_de_envio(session)
    lidas = [ler_peca(d, tags) for d in pecas]
    # Na ordem das peças do pedido (a do texto: "dg060 … + a004 …").
    cobradas = [c for p in lidas if (c := o_que_cobrar(p)) is not None]
    mkt = next((p.pedido_marketplace for p in lidas if p.pedido_marketplace), "")
    blings = {p.pedido_bling for p in lidas if p.pedido_bling}
    ch = await chamado_do_pedido(session, mkt, blings)
    quem = autor_nome or chamados_svc.AUTOR_SISTEMA
    if ch is not None and ch.cobranca:
        ordem = {str(r.get("peca")): i for i, r in enumerate(ch.cobranca)}
        cobradas.sort(key=lambda c: ordem.get(c.peca.id, len(ordem)))

    if not cobradas:
        if ch is None or ch.cobranca is None or not ch.cobranca or _decidido(ch):
            return Resultado(chamado=None)
        # Nada sobrou para cobrar: Encerrado, como hoje (tira da fila o que não saiu).
        from app.services import chamados_devolucao

        antes = ch.valor_cobrado
        ch.valor_cobrado = Decimal("0")
        ch.cobranca = []
        await chamados_devolucao._encerrar_chamado(
            session,
            ch,
            evento=(
                f"{chamados_svc.ENCERRADO_PREFIXO}{quem} mudou as peças na devolução e nada mais "
                f"tem a cobrar da plataforma (antes {reais(antes or Decimal('0'))}). "
                "Falta concluir pela aba Chamados."
            ),
        )
        logger.info("chamado_cobranca_encerrado", chamado_id=str(ch.id), pedido=mkt)
        return Resultado(chamado=ch, acao="encerrado")

    total = sum((c.valor for c in cobradas), Decimal("0"))
    texto = texto_da_conta(cobradas)
    registro = _registro(cobradas)
    if ch is not None and _encerrado_pela_cobranca(ch):
        evento = chamados_svc.sair_de_encerrado(
            ch, f"{quem} mudou as peças da devolução e voltou a ter o que cobrar ({texto})."
        )
        if evento is not None:
            session.add(evento)
    if ch is not None and _decidido(ch):
        # Depois da decisão o valor não muda: fica o que foi pedido.
        if not _mesmo(ch.cobranca, registro):
            session.add(
                chamados_svc.registrar_sistema(
                    ch,
                    f"{quem} mudou as peças da devolução depois da decisão da plataforma: o "
                    f"valor cobrado fica {reais(ch.valor_cobrado or Decimal('0'))} "
                    f"(agora seria {texto}).",
                )
            )
        return Resultado(
            chamado=ch,
            valor=ch.valor_cobrado or Decimal("0"),
            texto=texto,
            cobradas=cobradas,
            acao="decidido",
        )

    acao = "igual"
    if ch is None:
        ch = await _abrir(session, cobradas[0].peca, pecas, total)
        session.add(
            chamados_svc.registrar_sistema(
                ch, f"Chamado aberto pela devolução por peça ({quem}): cobrar {texto}."
            )
        )
        acao = "aberto"
    elif not _mesmo(ch.cobranca, registro):
        antes = ch.valor_cobrado
        if ch.cobranca is None:
            evento = f"A devolução por peça ({quem}) passa a cobrar neste chamado: {texto}."
        else:
            evento = (
                f"Valor cobrado refeito ({quem}): de {reais(antes or Decimal('0'))} para "
                f"{reais(total)} — {texto}."
            )
        session.add(chamados_svc.registrar_sistema(ch, evento))
        if (ch.observacao or "").startswith(OBS_ABERTURA):
            ch.observacao = f"{OBS_ABERTURA}{reais(total)} da plataforma"
        acao = "refeito"
    ch.valor_cobrado = total
    ch.cobranca = registro
    enviado = False
    if acao != "igual":
        enviado = await _pedido_a_plataforma(session, ch, texto, o_que_pedir(cobradas))
    logger.info(
        "chamado_cobranca",
        chamado_id=str(ch.id),
        pedido=mkt,
        acao=acao,
        valor=str(total),
        ligada=ativa(),
    )
    return Resultado(
        chamado=ch, valor=total, texto=texto, cobradas=cobradas, acao=acao, enviado=enviado
    )


FALHOU = (
    "O chamado da devolução não foi aberto/refeito agora (erro no sistema). As peças foram "
    "gravadas; abra o chamado pela aba Chamados."
)


async def depois_de_gravar(
    session: AsyncSession, numero: str, *, pecas: list[Devolution], motivo: str
) -> dict[str, Any] | None:
    """O corpo do gancho da B (`devolucao_pecas.depois_de_gravar`, contrato §5): o Salvar da
    janela ("salvar"), a situação de UMA peça ("peca", E) e a Manutenção finalizada
    ("manutencao", F). Lê TODAS as peças do pedido (as que vieram + as gravadas antes), abre,
    refaz ou encerra o chamado e devolve o pedaço `chamado` da resposta. NÃO commita.

    Erro aqui não desfaz as peças: o que a C fez volta (SAVEPOINT) e a resposta avisa."""
    todas: list[Devolution] = list(pecas)
    try:
        async with session.begin_nested():
            todas = await pecas_do_pedido(session, numero, pecas)
            if not todas:
                return None
            autor = await _quem_gravou(session, todas)
            r = await cobrar_devolucao(session, todas, autor_nome=autor)
    except Exception:
        logger.exception("chamado_cobranca_falhou", numero=numero, motivo=motivo)
        try:
            total: Decimal | None = sum(
                (c.valor for p in todas if (c := o_que_cobrar(ler_peca(p))) is not None),
                Decimal("0"),
            )
        except Exception:  # o erro veio da própria regra: avisa sem o valor, sem desfazer nada
            total = None
        if total is not None and total <= 0:
            return None
        return {
            "chamado_id": None,
            "texto": FALHOU,
            "valor": float(total) if total is not None else 0.0,
            "acao": "erro",
            "enviado": False,
        }
    return r.para_a_resposta()


async def pecas_do_pedido(
    session: AsyncSession, numero: str, pecas: list[Devolution]
) -> list[Devolution]:
    """As que vieram (na ordem delas) + as outras peças do pedido gravadas pela janela nova
    (`peca_situacao_id` não nulo; a linha antiga segue a regra antiga)."""
    vistas = {d.id for d in pecas}
    out = list(pecas)
    if not (numero or "").strip():
        return out
    coluna = Devolution.peca_situacao_id
    # O número se repete entre anos: só as peças DESTE pedido do Bling (como a B,
    # devolucao_pecas.situacao_pelas_pecas; a linha antiga adotada pela F, sem ele, vale pelo nº).
    bling_id = next((int(d.peca_bling_id) for d in pecas if d.peca_bling_id is not None), None)
    do_pedido = (
        or_(Devolution.peca_bling_id.is_(None), Devolution.peca_bling_id == bling_id)
        if bling_id is not None
        else coluna.is_not(None)
    )
    ordem = (Devolution.created_at, Devolution.sku, Devolution.id)
    resto = (
        await session.execute(
            select(Devolution)
            .where(
                func.btrim(Devolution.pedido_bling) == numero.strip(),
                coluna.is_not(None),
                do_pedido,
            )
            .order_by(*ordem)
        )
    ).scalars()
    for d in resto:
        if d.id not in vistas:
            vistas.add(d.id)
            out.append(d)
    # O chamado é pelo nº do marketplace: as peças do mesmo nº em outro pedido do sistema
    # (pedido em dobro) também entram — senão um encerraria o chamado do outro.
    mkts = sorted({m for d in out if (m := _txt(d.pedido_marketplace))})
    if mkts:
        outras = (
            await session.execute(
                select(Devolution)
                .where(func.btrim(Devolution.pedido_marketplace).in_(mkts), coluna.is_not(None))
                .order_by(*ordem)
            )
        ).scalars()
        out.extend(d for d in outras if d.id not in vistas)
    return out


async def _quem_gravou(session: AsyncSession, pecas: list[Devolution]) -> str | None:
    """O nome de quem gravou a peça por último (`peca_salva_por`, B) — para o histórico."""
    from app.models import User

    salvas = [d for d in pecas if getattr(d, "peca_salva_por", None)]
    if not salvas:
        return None
    ultima = max(
        salvas, key=lambda d: getattr(d, "peca_salva_em", None) or datetime.min.replace(tzinfo=UTC)
    )
    user = await session.get(User, ultima.peca_salva_por)
    return nome_do_usuario(user) if user is not None else None


async def _abrir(
    session: AsyncSession, peca: Peca, pecas: list[Devolution], total: Decimal
) -> Chamado:
    dev = next((d for d in pecas if str(d.id) == peca.id), pecas[0])
    item = await chamados_svc.item_do_pedido(session, dev)
    ch = Chamado(
        data=datetime.now(chamados_svc.SAO_PAULO).date(),
        pedido_bling=peca.pedido_bling or None,
        pedido_marketplace=peca.pedido_marketplace or None,
        conta=peca.conta or None,
        produto=item[0] if item else (peca.nome or None),
        sku=item[1] if item else (peca.codigo or None),
        origem="devolucao",
        origem_ref=peca.id,
        canal="manual",
        observacao=f"{OBS_ABERTURA}{reais(total)} da plataforma",
    )
    await chamados_svc.preencher_do_pedido(session, ch)
    session.add(ch)
    await session.flush()
    return ch


async def _pedido_a_plataforma(
    session: AsyncSession, ch: Chamado, texto: str, pede: str | None
) -> bool:
    """O que vai para a plataforma. Desligada: só registra (nada sai). Ligada: abertura
    `pendente` no canal `api` (o cron do disparo leva); Amazon e sem API: o aviso de abrir na
    mão. Contestação que já saiu (inclusive a da tela antiga) não sai de novo."""
    from app.services import chamados_devolucao as cd

    if not (ch.plataforma or "").strip():
        ch.plataforma = await cd._plataforma_da_conta(session, ch.conta)
    plat = cd.plataforma_de(ch.plataforma)
    abertura = await cd.mensagem_abertura(session, ch)
    pedido = f"Pedimos o ressarcimento de {texto}."
    if abertura is not None and abertura.status in ("enviada", "enviando"):
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                "A contestação deste pedido já foi aberta na plataforma: o valor novo fica "
                f"registrado aqui e NÃO foi mandado de novo ({pedido})",
            )
        )
        return False
    if plat not in cd.COM_API:
        texto_aviso = (
            f"{cd._nome_plataforma(ch)} não tem API para cobrar a devolução: abrir na mão "
            f"na plataforma. {pedido}"
        )
        if plat == cd.PLAT_AMAZON:
            texto_aviso = (
                "A Amazon não tem API para cobrar a devolução: abrir a reivindicação SAFE-T no "
                f"Seller Central ({cd.LINK_SAFET_AMAZON}) com as fotos e o vídeo. {pedido}"
            )
        if abertura is None:
            msg = chamados_svc.nova_mensagem(
                ch,
                texto=texto_aviso,
                tipo=cd.TIPO_ABERTURA,
                autor_nome=chamados_svc.AUTOR_SISTEMA,
                status="registrada",
            )
            msg.erro = "plataforma_sem_api"
            session.add(msg)
        else:
            abertura.texto = texto_aviso
        return False
    if not ativa():
        session.add(chamados_svc.registrar_sistema(ch, f"{EVENTO_DESLIGADA} {pedido}"))
        return False
    if pede is None:
        return False
    if abertura is not None and not (
        abertura.status == "pendente"
        or (abertura.status == "registrada" and abertura.erro == cd.ERRO_CONTESTACAO_CANCELADA)
    ):
        # Segurada, falhou (já acompanhada) ou do robô: fica como está; o valor fica aqui.
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                f"A abertura deste chamado está como {abertura.status} e fica como está: o "
                f"valor novo fica registrado aqui ({pedido})",
            )
        )
        return False
    ch.canal = "api"
    if abertura is None:
        abertura = chamados_svc.nova_mensagem(
            ch,
            texto=pedido,
            tipo=cd.TIPO_ABERTURA,
            autor_nome=chamados_svc.AUTOR_SISTEMA,
            status="pendente",
        )
        abertura.canal = "api"
        session.add(abertura)
    else:
        abertura.status = "pendente"
        abertura.erro = None
        abertura.canal = "api"
        abertura.texto = pedido
    session.add(
        chamados_svc.registrar_sistema(
            ch, f"Na fila para a plataforma ({cd._nome_plataforma(ch)}): {pedido}"
        )
    )
    return True


# ---------------------------------------------------------------- o disparo (chave ligada)


class _PecaParaODisparo:
    """A peça vista pelo disparo de hoje com o motivo que sai da situação (MOTIVO_EQUIVALENTE).
    Só leitura do motivo/condição; o resto (e o que o disparo grava) vai para a linha real."""

    __slots__ = ("_dev", "_motivo", "_condicao")

    def __init__(self, dev: Devolution, motivo: str, condicao: str | None) -> None:
        object.__setattr__(self, "_dev", dev)
        object.__setattr__(self, "_motivo", motivo)
        object.__setattr__(self, "_condicao", condicao)

    @property
    def motivo_devolucao(self) -> str:
        return self._motivo

    @property
    def condicao_produto(self) -> str | None:
        return self._condicao if self._condicao is not None else self._dev.condicao_produto

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._dev, nome)

    def __setattr__(self, nome: str, valor: Any) -> None:
        setattr(self._dev, nome, valor)


def peca_para_o_disparo(ch: Chamado, dev: Devolution) -> Any:
    """No disparo de um chamado que cobra (chave ligada): a peça com o motivo equivalente. Fora
    disso (chamado da tela antiga, chave desligada), a própria linha."""
    if not ch.cobranca or not ativa():
        return dev
    pedidos = {str(c.get("pede")) for c in ch.cobranca if isinstance(c, dict)}
    pede = next((p for p in PRIORIDADE if p in pedidos), None)
    if pede is None:
        return dev
    condicao = CONDICAO_SEM_PACOTE if pede == PEDE_SEM_PACOTE else None
    return _PecaParaODisparo(dev, MOTIVO_EQUIVALENTE[pede], condicao)


def com_o_valor(ch: Chamado, texto: str) -> str:
    """O texto padrão do disparo com o valor cobrado antes do "Solicitamos a análise"."""
    if not ch.cobranca or not ativa() or ch.valor_cobrado is None:
        return texto
    linha = f"Valor do prejuízo a ressarcir: {reais(ch.valor_cobrado)}."
    fim = "Solicitamos a análise do caso."
    if texto.endswith(fim):
        return texto[: -len(fim)] + linha + "\n" + fim
    return f"{texto}\n{linha}"


# ---------------------------------------------------------------- Reembolsos


def ref_da_linha(ch: Chamado, peca_id: str) -> str:
    return f"{REF_PREFIXO}{ch.id}:{peca_id}"


def dividir(pago: Decimal, valores: list[Decimal]) -> list[Decimal]:
    """O pago dividido na proporção do cobrado, em centavos (os que sobram vão para os maiores
    restos): a soma bate exato e nenhuma parte fica negativa."""
    total = sum(valores, Decimal("0"))
    if total <= 0 or pago <= 0:
        return [Decimal("0") for _ in valores]
    centavos = int((pago / _CENTAVO).to_integral_value(rounding=ROUND_HALF_UP))
    brutos = [Decimal(centavos) * v / total for v in valores]
    inteiros = [int(b) for b in brutos]  # para baixo (todos ≥ 0)
    sobra = centavos - sum(inteiros)
    for i in sorted(range(len(brutos)), key=lambda i: (-(brutos[i] - inteiros[i]), i))[:sobra]:
        inteiros[i] += 1
    return [Decimal(n) * _CENTAVO for n in inteiros]


async def _pecas_com_linha_da_manutencao(
    session: AsyncSession, itens: list[dict[str, Any]]
) -> set[str]:
    """As peças (devolutions.id) que já têm a linha de origem "manutencao" em Reembolsos
    (`lancamento_id` = a peça; M-749), não excluída."""
    ids: list[UUID] = []
    for item in itens:
        try:
            ids.append(UUID(str(item.get("peca"))))
        except ValueError:
            continue
    if not ids:
        return set()
    linhas = await session.execute(
        select(Reembolso.lancamento_id).where(
            Reembolso.origem == "manutencao",
            Reembolso.lancamento_id.in_(ids),
            Reembolso.excluido_em.is_(None),
        )
    )
    return {str(x) for x in linhas.scalars()}


async def reembolsar(
    session: AsyncSession, ch: Chamado, pago: Decimal | None, *, quem: str | None = None
) -> int:
    """Chamado reembolsado → as linhas em Pedidos › Reembolsos (uma por peça cobrada). Só o
    chamado que cobra e com valor > 0. A linha que já tem conta, lançamento ou foi excluída na tela
    não muda. Devolve quantas linhas criou ou acertou. NÃO commita."""
    pago = _dec(pago)
    if pago is None or pago <= 0 or not ch.cobranca:
        return 0
    itens = [c for c in ch.cobranca if isinstance(c, dict) and _dec(c.get("valor"))]
    if not itens:
        return 0
    valores = [_dec(c["valor"]) or Decimal("0") for c in itens]
    partes = dividir(pago, valores)
    refs = [ref_da_linha(ch, str(c.get("peca"))) for c in itens]
    ja = {
        r.origem_ref: r
        for r in (
            await session.execute(select(Reembolso).where(Reembolso.origem_ref.in_(refs)))
        ).scalars()
    }
    da_manutencao = await _pecas_com_linha_da_manutencao(session, itens)
    from app.services import chamados_devolucao as cd

    plataforma = cd._nome_plataforma(ch)
    # Como as linhas da tela (G, M-833): o nº do sistema e o centro de custo do pedido (um só
    # centro: ele; vários ou nenhum: vazio).
    pedido = await reembolsos_svc.achar_pedido(
        session, _txt(ch.pedido_marketplace) or _txt(ch.pedido_bling)
    )
    centros = await reembolsos_svc.centros_do_pedido(session, pedido) if pedido else []
    mudou = 0
    for item, valor, ref in zip(itens, partes, refs, strict=True):
        linha = ja.get(ref)
        if linha is None and str(item.get("peca")) in da_manutencao:
            # A peça já tem a linha da Manutenção (M-749, pelo Valor; fica como está): a C não
            # cria outra para a mesma peça (M-838, item B).
            continue
        if linha is not None:
            parada = (
                linha.conta_id is not None
                or linha.lancamento_id is not None
                or linha.excluido_em is not None
            )
            if not parada and linha.valor != valor:
                linha.valor = valor
                mudou += 1
            continue
        if valor <= 0:
            continue
        peca = " ".join(x for x in (_txt(item.get("codigo")), _txt(item.get("nome"))) if x)
        dados: dict[str, Any] = {
            "pedido": _txt(ch.pedido_marketplace) or None,
            "pedido_interno": (pedido.numero if pedido else _txt(ch.pedido_bling)) or None,
            "centro_custo_id": centros[0].id if len(centros) == 1 else None,
            "conta": _txt(ch.conta) or None,
            "plataforma": reembolsos_svc.plataforma_de(ch.plataforma, plataforma, ch.conta),
            "valor": valor,
            "observacoes": f"Chamado reembolsado pela {plataforma} · {peca}".strip(" ·"),
            "chamado": _txt(ch.chamado) or None,
            "data": datetime.now(UTC),
            "origem": ORIGEM_CHAMADO,
            "origem_ref": ref,
        }
        sit = item.get("situacao_id")  # a Situação da G (M-833): só as 5 da lista dela
        dados["situacao_id"] = sit if sit in reembolsos_svc.SITUACOES_DO_REEMBOLSO else None
        try:
            # Duas gravações ao mesmo tempo (o Valor e a leitura da plataforma): a 2ª acha a
            # linha pela origem_ref única e não cria outra (nem derruba quem chamou).
            async with session.begin_nested():
                session.add(Reembolso(**dados))
                await session.flush()
        except IntegrityError:
            existe = await session.scalar(
                select(Reembolso.id).where(Reembolso.origem_ref == ref).limit(1)
            )
            if existe is None:
                # Outra trava do banco (CHECK, chave de fora): erro de verdade, não "já existe".
                # Vai para o log como erro; a gravação de quem chamou (o Valor, o Resolver, a
                # leitura da plataforma) segue como hoje, só sem esta linha.
                logger.exception("chamado_cobranca_linha_recusada", origem_ref=ref)
                continue
            logger.info("chamado_cobranca_linha_ja_existe", origem_ref=ref)
            continue
        mudou += 1
    if mudou:
        session.add(
            chamados_svc.registrar_sistema(
                ch,
                f"Chamado reembolsado ({reais(pago)}"
                f"{', ' + quem if quem else ''}): {mudou} linha(s) em Pedidos › Reembolsos.",
            )
        )
        await session.flush()
    logger.info("chamado_cobranca_reembolsos", chamado_id=str(ch.id), pago=str(pago), linhas=mudou)
    return mudou
