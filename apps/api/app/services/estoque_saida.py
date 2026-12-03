"""Saída manual de estoque — botão "Saída" do painel de estoque do Estoque (antigo Produtos 2),
M-252 (dono, 02/12/2026; aprovado na Prévia 72): só administrador e até o disponível, guardando
sempre quem lançou, com data e hora.

No molde da entrada (services/estoque_entrada.py, botão "Entrada"/"Incluir"), com operação S e o
que a perna de saída da transferência já faz (services/estoque_transferencia.py):

- Só administrador (o router usa `require_admin`). Quem lançou vem do login, nunca do corpo.
- Só produto simples, ativo e com número (`estoque_entrada.produto_para_entrada`, as mesmas
  regras da entrada). Kit: "Kit não tem estoque próprio: dê saída nas peças".
- Disponível = físico menos reserva, lido AO VIVO (`estoque_transferencia.saldos_bling`, que traz
  os dois); com reserva negativa (pedido de entrada em aberto: o virtual passa do físico), vale o
  físico; negativo conta 0. Pedido acima dele: 422 `sem_disponivel`, nada gravado.
- Nesta ordem: grava "pendente"; pega a MESMA trava por produto da saída da transferência
  (`estoque_transferencia._trava_origem`, até 90 s — nunca as duas ao mesmo tempo); relê o
  disponível; só então marca "enviando" (transação própria, já gravada) e faz UM envio, operação
  S, sem custo, no depósito padrão (o mesmo da entrada). Não dá mais: "falhou". Trava ocupada ou
  releitura sem resposta: segue "pendente" e o robô termina.
- Em dúvida (sem resposta, ou erro que não garante a recusa): "sem_confirmacao" na hora, com
  aviso no sino de quem lançou. Nunca é relançada nem confirmada sozinha pelo extrato — uma venda
  do mesmo SKU passaria por ela.
- Robô de 2 min (o da entrada, `worker.estoque_entrada_tick`): "pendente" há 1 min é lançada pelo
  mesmo caminho (com os prazos da entrada: passados 30 min, "falhou", nada saiu); "enviando"
  parada há 5 min vira "sem_confirmacao". Falha no robô vai ao sino de quem lançou. Uma saída
  igual e mais nova do mesmo produto NÃO encerra a pendente (o pedido não manda; duas saídas
  iguais podem ser de propósito): a releitura do disponível dentro da trava já impede que saia
  mais do que há.

M-299 (02/12/2026):
- POST e GET trazem `numero` ("S2", o `manuais[].numero` do /stock-movements do ERP) e
  `lancada_em` (a `lancada_at`, no formato da `manuais[].lancada_em`; sem ela, null).
- `saldo_ao_vivo` é a leitura da Saída, também usada por GET /api/estoque/disponivel (só lê:
  sem gravar nada nem pegar a trava).
- Recusa por falta de disponível (na conferência e na releitura dentro da trava) com OUTRA saída
  manual do produto nos últimos 30 min (ok, pendente ou enviando): o texto de hoje e mais uma
  frase com a mais nova ("A saída de 54, de harry potter, às 18:15, já foi lançada.") —
  `texto_recusa`. Uma consulta, só ao recusar, num savepoint: se falhar, o texto de hoje.
- Frase do ok: "Saída lançada." (sem "O saldo atualiza em alguns minutos.").

Nenhum texto que chega à pessoa cita o Bling. Para desfazer uma saída, lança-se uma entrada.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import EstoqueSaida
from app.models.enums import AlertSeverity, AlertType
from app.services import estoque_entrada as entrada
from app.services import estoque_transferencia as transf
from app.services.alerts import emit_alert

logger = structlog.get_logger()

PENDENTE = transf.PENDENTE
ENVIANDO = transf.ENVIANDO
OK = transf.OK
FALHOU = transf.FALHOU
SEM_CONFIRMACAO = transf.SEM_CONFIRMACAO

MAX_QUANTIDADE = transf.MAX_QUANTIDADE
MAX_OBSERVACAO = transf.MAX_OBSERVACAO

# Textos do pedido M-252.
KIT = "Kit não tem estoque próprio: dê saída nas peças"
NAO_PODE = "{sku} não pode ter saída de estoque."
NAO_ENCONTRADO = "Produto não encontrado."
SEM_CONEXAO = "Não consegui lançar agora. Tente de novo."
SALDO_ILEGIVEL = "Não consegui conferir o saldo agora. Tente de novo."
# M-299: sem "O saldo atualiza em alguns minutos." — a tela mostra na hora.
TEXTO_OK = "Saída lançada."
TEXTO_ANDAMENTO = "Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém."
TEXTO_FALHOU = "A saída não foi lançada."
TEXTO_SEM_CONFIRMACAO = "Não deu para confirmar a saída. Confira o estoque antes de lançar de novo."
# Os de forma (chave, quantidade, observação), no molde da entrada e da transferência.
TEXTO_CHAVE = "Chave da tela ausente."
TEXTO_QUANTIDADE = "Quantidade precisa ser um número inteiro de 1 a 100.000."
TEXTO_OBSERVACAO = f"A observação pode ter até {MAX_OBSERVACAO} letras."
IDEMPOTENCY_VELHA = entrada.IDEMPOTENCY_VELHA

# Os prazos da entrada.
_CHAVE_VALIDADE = entrada._CHAVE_VALIDADE  # a mesma chave só repete a saída até 15 min
_ENVIANDO_ORFA = entrada._ENVIANDO_ORFA  # "enviando" parado há 5 min → sem_confirmacao
_PENDENTE_ORFA = entrada._PENDENTE_ORFA  # "pendente" há 1 min → o robô lança
_PENDENTE_VELHA = entrada._PENDENTE_VELHA  # …mas não depois de 30 min (nada saiu)

# M-299: a recusa por falta de disponível cita a outra saída manual do produto destes últimos
# 30 min (pela `lancada_at`; sem ela, `created_at`) que ainda conta: lançada ou a caminho.
RECENTE = timedelta(minutes=30)
_ESTADOS_RECENTE = (OK, PENDENTE, ENVIANDO)
# O texto inteiro que cabe na coluna `erro` e no sino; passou disso (nome enorme), só a 1ª frase.
MAX_TEXTO_RECUSA = 500
# A consulta da outra saída nunca segura a trava do produto por mais que isto.
_CONSULTA_RECENTE_TIMEOUT = "2s"
_BRT = ZoneInfo("America/Sao_Paulo")


class SaidaInvalidaError(Exception):
    """A saída não pode ser lançada: nada foi gravado nem lançado."""

    def __init__(self, code: str, message: str, status: int = 422):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(code)


def norm(sku: str | None) -> str:
    return entrada.norm(sku)


def numero_tela(s: EstoqueSaida) -> str:
    """M-299: "S" e o número gravado ("S2"), igual ao `manuais[].numero` do /stock-movements."""
    return f"S{int(s.numero)}"


def lancada_em(momento: datetime | None) -> str | None:
    """M-299: a `lancada_at` no formato da `manuais[].lancada_em` (UTC até o segundo); sem
    ela, None."""
    return entrada.lancada_em(momento)


def numero_br(n: int) -> str:
    """1000 → "1.000"."""
    return f"{int(n):,}".replace(",", ".")


def texto_disponivel(n: int) -> str:
    """ "Só há N disponíveis." (um: "Só há 1 disponível."; negativo conta 0)."""
    n = max(0, int(n))
    if n == 1:
        return "Só há 1 disponível."
    return f"Só há {numero_br(n)} disponíveis."


def quantidade_valida(valor: Any) -> int | None:
    """Inteiro de 1 a 100.000, ou None. 1,5 / "1,5" / 0 / 100.001 / true não passam."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, float):
        if not valor.is_integer():
            return None
        valor = int(valor)
    elif isinstance(valor, str):
        bruto = valor.strip()
        if not (bruto.isascii() and bruto.isdigit()):
            return None
        valor = int(bruto)
    if not isinstance(valor, int):
        return None
    return valor if 1 <= valor <= MAX_QUANTIDADE else None


async def por_idem(session: AsyncSession, idem_key: str) -> EstoqueSaida | None:
    return (
        await session.execute(select(EstoqueSaida).where(EstoqueSaida.idem_key == idem_key))
    ).scalar_one_or_none()


def conferir_repeticao(
    existente: EstoqueSaida, sku: Any, quantidade: Any, *, agora: datetime | None = None
) -> None:
    """A tela mandou de novo uma chave que já tem saída. Só vale como repetição
    do MESMO envio, logo em seguida (sem relançar nem reler o saldo): saída
    criada há mais de 15 min → 409 `idempotency_velha`; outro produto ou outra
    quantidade → 409 `idempotency_conflito`. Nada é lançado nos dois."""
    agora = agora or datetime.now(UTC)
    criada = existente.created_at
    if criada is not None and agora - criada > _CHAVE_VALIDADE:
        _, texto = situacao(existente)
        raise SaidaInvalidaError(
            IDEMPOTENCY_VELHA,
            f"Esse envio é antigo: abra a Saída de novo. Envio anterior (Saída DaVinci "
            f"#{existente.numero}): {texto} Confira o estoque antes de lançar de novo.",
            409,
        )
    sku_txt = sku if isinstance(sku, str) else ""
    if norm(existente.sku) != norm(sku_txt) or quantidade_valida(quantidade) != int(
        existente.quantidade
    ):
        raise SaidaInvalidaError(
            "idempotency_conflito",
            "Esta janela já lançou outra saída. Feche e abra de novo para lançar outra.",
            409,
        )


async def produto_para_saida(session: AsyncSession, sku: str):
    """O produto que dá a saída: as regras da entrada (`produto_para_entrada`:
    simples, ativo, com número; kit primeiro), com os textos da saída."""
    chave = norm(sku)
    try:
        return await entrada.produto_para_entrada(session, chave)
    except entrada.EntradaInvalidaError as exc:
        if exc.code == "kit":
            raise SaidaInvalidaError("kit", KIT) from exc
        if exc.code in ("nao_simples", "inativo", "sem_bling"):
            raise SaidaInvalidaError(exc.code, NAO_PODE.format(sku=chave)) from exc
        raise SaidaInvalidaError("nao_encontrado", NAO_ENCONTRADO) from exc


async def saldo_ao_vivo(client: Any, pid: int) -> tuple[int, int]:
    """(físico, virtual) AO VIVO, numa leitura só — nunca a cópia do DaVinci. Só lê: não grava
    nada nem pega a trava. Não deu para ler → 503 `saldo_indisponivel`."""
    try:
        saldo = (await transf.saldos_bling(client, {int(pid)})).get(int(pid))
    except Exception as exc:  # noqa: BLE001 — qualquer falha = não sei o saldo
        logger.warning("estoque_saida_saldo_falhou", bling_product_id=int(pid), erro=str(exc)[:200])
        raise SaidaInvalidaError("saldo_indisponivel", SALDO_ILEGIVEL, 503) from exc
    if saldo is None:
        logger.warning("estoque_saida_saldo_ausente", bling_product_id=int(pid))
        raise SaidaInvalidaError("saldo_indisponivel", SALDO_ILEGIVEL, 503)
    fisico, virtual = saldo
    return int(fisico), int(virtual)


def disponivel_de(fisico: int, virtual: int) -> int:
    """Físico menos reserva (= o virtual); com reserva negativa, o físico; nunca abaixo de 0.
    É o N com que a Saída aceita ou recusa."""
    return max(0, min(int(fisico), int(virtual)))


async def disponivel(client: Any, pid: int) -> int:
    """O disponível AO VIVO (`saldo_ao_vivo` + `disponivel_de`). Não deu para ler → 503
    `saldo_indisponivel`."""
    fisico, virtual = await saldo_ao_vivo(client, pid)
    return disponivel_de(fisico, virtual)


# ── Recusa explicada (M-299) ──────────────────────────────────────────────


@dataclass(frozen=True)
class SaidaRecente:
    """A outra saída manual do produto que a recusa cita."""

    quantidade: int
    nome: str | None
    status: str
    quando: datetime  # lancada_at; sem ela, created_at


def texto_recusa(disp: int, outra: SaidaRecente | None) -> str:
    """ "Só há N disponíveis." e, com outra saída recente do produto, mais uma frase: "A saída
    de 54, de harry potter, às 18:15, já foi lançada." (pendente ou enviando: "está sendo
    lançada."; sem nome: sem ", de …"; hora de Brasília; quantidade como o N, "1.000").
    Passou de MAX_TEXTO_RECUSA, só a 1ª frase."""
    base = texto_disponivel(disp)
    if outra is None:
        return base
    quem = (outra.nome or "").strip()
    de = f", de {quem}" if quem else ""
    quando = outra.quando if outra.quando.tzinfo else outra.quando.replace(tzinfo=UTC)
    hora = quando.astimezone(_BRT).strftime("%H:%M")
    fim = "já foi lançada." if outra.status == OK else "está sendo lançada."
    texto = f"{base} A saída de {numero_br(outra.quantidade)}{de}, às {hora}, {fim}"
    return texto if len(texto) <= MAX_TEXTO_RECUSA else base


def consulta_recente(pid: int, *, sem: UUID | None, agora: datetime):
    """A saída manual mais nova do produto (por `bling_product_id`, que tem índice) em ok,
    pendente ou enviando, de `agora` - 30 min em diante, contada pela `lancada_at` (sem ela,
    `created_at`); `sem` = a própria saída recusada, nunca citada."""
    quando = func.coalesce(EstoqueSaida.lancada_at, EstoqueSaida.created_at)
    q = select(
        EstoqueSaida.quantidade, EstoqueSaida.criado_por_nome, EstoqueSaida.status, quando
    ).where(
        EstoqueSaida.bling_product_id == int(pid),
        EstoqueSaida.status.in_(_ESTADOS_RECENTE),
        quando >= agora - RECENTE,
    )
    if sem is not None:
        q = q.where(EstoqueSaida.id != sem)
    return q.order_by(quando.desc(), EstoqueSaida.numero.desc()).limit(1)


async def texto_da_recusa(
    session: AsyncSession,
    pid: int,
    disp: int,
    *,
    sem: UUID | None = None,
    agora: datetime | None = None,
) -> str:
    """O texto da recusa por falta de disponível (`texto_recusa`). Uma consulta, só ao recusar,
    num savepoint e com prazo curto: se falhar, o texto de hoje ("Só há N disponíveis."), sem
    500 e sem desfazer o resto da transação de quem chama."""
    agora = agora or datetime.now(UTC)
    try:
        async with session.begin_nested():
            await session.execute(
                text(f"SET LOCAL statement_timeout = '{_CONSULTA_RECENTE_TIMEOUT}'")
            )
            row = (await session.execute(consulta_recente(pid, sem=sem, agora=agora))).first()
    except Exception as exc:  # noqa: BLE001 — a recusa sai, só sem a 2ª frase
        logger.warning(
            "estoque_saida_recusa_sem_recente", bling_product_id=int(pid), erro=str(exc)[:200]
        )
        return texto_disponivel(disp)
    if row is None:
        return texto_disponivel(disp)
    quantidade, nome, status, quando = row
    return texto_recusa(disp, SaidaRecente(int(quantidade), nome, str(status), quando))


async def criar(
    session: AsyncSession,
    client: Any,
    *,
    idem_key: str,
    user_id: UUID | None,
    user_nome: str,
    sku: str,
    quantidade: int,
    observacao: str | None,
) -> tuple[EstoqueSaida, bool]:
    """Confere e grava a saída como "pendente" (sem lançar). Mesma `idem_key` =
    a mesma saída de antes (`False` no 2º item; `conferir_repeticao`). Produto
    que não pode ter saída, saldo que não deu para ler ou pedido acima do
    disponível → SaidaInvalidaError e nada gravado."""
    existente = await por_idem(session, idem_key)
    if existente is not None:
        conferir_repeticao(existente, sku, quantidade)
        return existente, False
    qtd = quantidade_valida(quantidade)
    if qtd is None:
        raise SaidaInvalidaError("quantidade", TEXTO_QUANTIDADE)
    obs = (observacao or "").strip()
    if len(obs) > MAX_OBSERVACAO:
        raise SaidaInvalidaError("observacao", TEXTO_OBSERVACAO)
    nome = (user_nome or "").strip()
    if not nome:
        raise ValueError("estoque_saida: quem lançou é obrigatório")
    produto = await produto_para_saida(session, sku)
    pid = int(produto.bling_product_id)
    disp = await disponivel(client, pid)
    if qtd > disp:
        # M-299: com outra saída recente do produto, o texto diz qual (nada gravado ainda).
        raise SaidaInvalidaError("sem_disponivel", await texto_da_recusa(session, pid, disp))
    s = EstoqueSaida(
        idem_key=idem_key,
        sku=produto.sku.strip(),
        bling_product_id=pid,
        quantidade=qtd,
        custo=None,
        observacao=obs or None,
        criado_por=user_id,
        criado_por_nome=nome,
        status=PENDENTE,
    )
    session.add(s)
    try:
        await session.commit()
    except IntegrityError:
        # Dois POSTs com a mesma chave ao mesmo tempo: fica o primeiro.
        await session.rollback()
        existente = await por_idem(session, idem_key)
        if existente is None:
            raise
        conferir_repeticao(existente, sku, quantidade)
        return existente, False
    await session.refresh(s)
    return s, True


# ── Lançamento ────────────────────────────────────────────────────────────


def observacao_extrato(s: EstoqueSaida) -> str:
    """ "<observação> · Saída DaVinci #N · <nome>" (sem observação, sem o começo)."""
    partes = []
    if s.observacao:
        partes.append(s.observacao[:300])
    partes.append(f"Saída DaVinci #{s.numero}")
    if s.criado_por_nome:
        partes.append(s.criado_por_nome)
    return " · ".join(partes)


def _id_do_lancamento(data: Any) -> int | None:
    try:
        lid = int((data or {}).get("id"))
    except (TypeError, ValueError, AttributeError):
        return None
    return lid if lid > 0 else None


async def _carregar(saida_id: UUID) -> EstoqueSaida | None:
    async with session_scope() as s:
        row = (
            await s.execute(
                select(EstoqueSaida)
                .where(EstoqueSaida.id == saida_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is not None:
            s.expunge(row)
        return row


async def _marcar_enviando(saida_id: UUID, permitidos: tuple[str, ...]) -> datetime | None:
    """Trava a saída ANTES do envio (transação própria, já gravada): quem vier
    depois vê "enviando" e não lança de novo. Devolve a marca da tentativa, ou
    None se ela não estava num estado que permite lançar."""
    agora = datetime.now(UTC)
    async with session_scope() as s:
        row = (
            await s.execute(
                select(EstoqueSaida).where(EstoqueSaida.id == saida_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status not in permitidos:
            return None
        row.status = ENVIANDO
        row.tentativa_at = agora
        row.erro = None
    return agora


async def _gravar_se(
    saida_id: UUID, *, de: tuple[str, ...], marca: datetime | None = None, **campos: Any
) -> bool:
    """Grava só se a saída ainda está num dos estados `de` (e, com `marca`, na
    mesma tentativa): uma resposta atrasada não volta o estado."""
    async with session_scope() as s:
        row = (
            await s.execute(
                select(EstoqueSaida).where(EstoqueSaida.id == saida_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status not in de:
            logger.warning("estoque_saida_gravacao_ignorada", saida=str(saida_id))
            return False
        if marca is not None and row.tentativa_at != marca:
            logger.warning("estoque_saida_resposta_atrasada", saida=str(saida_id))
            return False
        for k, v in campos.items():
            setattr(row, k, v)
    return True


async def _recusar(saida_id: UUID, *, de: tuple[str, ...], pid: int, disp: int) -> bool:
    """A releitura na trava barrou: "falhou" com o texto da recusa, só se a saída ainda está
    num dos estados `de`. A outra saída recente (nunca esta) é lida antes de mexer na linha,
    num savepoint da mesma transação: se a consulta falhar, "falhou" é gravado igual, com o
    texto de hoje."""
    async with session_scope() as s:
        row = (
            await s.execute(
                select(EstoqueSaida).where(EstoqueSaida.id == saida_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status not in de:
            logger.warning("estoque_saida_gravacao_ignorada", saida=str(saida_id))
            return False
        texto = await texto_da_recusa(s, pid, disp, sem=saida_id)
        row.status = FALHOU
        row.erro = texto
    return True


async def _avisar_se(saida_id: UUID, status: str) -> None:
    """Sino de quem lançou, se a saída ainda está em `status`."""
    async with session_scope() as sess:
        row = await sess.get(EstoqueSaida, saida_id)
        if row is not None and row.status == status:
            await _avisar(sess, row)


async def _lancar(client: Any, s: EstoqueSaida, marca: datetime) -> str:
    """UM envio (operação S, sem custo, depósito padrão — o da entrada) da
    saída já marcada "enviando". Recusa certa: falhou. Em dúvida:
    sem_confirmacao na hora e sino — nunca relançada nem confirmada pelo
    extrato."""
    try:
        data = await client.update_stock_by_id(
            int(s.bling_product_id),
            int(s.quantidade),
            operation="S",
            observacao=observacao_extrato(s),
            custo=None,
            repetir_503=False,
        )
    except Exception as exc:  # noqa: BLE001 — classificado abaixo
        duvida = transf._classificar(exc) != FALHOU
        status = SEM_CONFIRMACAO if duvida else FALHOU
        logger.warning(
            "estoque_saida_erro",
            saida=s.numero,
            sku=s.sku,
            status=status,
            erro=entrada.texto_erro(exc)[:300],
        )
        gravada = await _gravar_se(
            s.id,
            de=(ENVIANDO,),
            marca=marca,
            status=status,
            erro=TEXTO_SEM_CONFIRMACAO if duvida else TEXTO_FALHOU,
        )
        if duvida and gravada:
            await _avisar_se(s.id, SEM_CONFIRMACAO)
        return status
    await _gravar_se(
        s.id,
        de=(ENVIANDO,),
        marca=marca,
        status=OK,
        lancada_at=datetime.now(UTC),
        erro=None,
        bling_lancamento_id=_id_do_lancamento(data),
    )
    logger.info("estoque_saida_ok", saida=s.numero, sku=s.sku, qtd=s.quantidade)
    return OK


async def executar(
    client: Any, saida_id: UUID, *, permitidos: tuple[str, ...] = (PENDENTE,)
) -> str | None:
    """A saída já gravada "pendente": pega a trava do produto (a mesma da
    saída da transferência, até 90 s), relê o disponível, marca "enviando" e
    faz UM envio. Devolve o estado: ok | falhou | sem_confirmacao | pendente
    (trava ocupada ou releitura sem resposta — o robô termina) | None (não
    estava para lançar: outro caminho já cuidou dela)."""
    s = await _carregar(saida_id)
    if s is None or s.status not in permitidos:
        return None
    pid = int(s.bling_product_id)
    entrou = False
    try:
        async with transf._trava_origem(pid):
            entrou = True
            s = await _carregar(saida_id)
            if s is None or s.status not in permitidos:
                return None  # quem tinha a trava antes já cuidou dela
            try:
                disp = await disponivel(client, pid)
            except SaidaInvalidaError:
                logger.warning("estoque_saida_releitura_falhou", saida=s.numero, sku=s.sku)
                return PENDENTE
            if disp < int(s.quantidade):
                gravada = await _recusar(saida_id, de=permitidos, pid=pid, disp=disp)
                return FALHOU if gravada else None
            marca = await _marcar_enviando(saida_id, permitidos)
            if marca is None:
                return None
            s.tentativa_at = marca
            return await _lancar(client, s, marca)
    except Exception as exc:
        if entrou:
            raise
        # A trava não veio em 90 s: outra saída do mesmo produto (manual ou da
        # transferência) está lançando agora. Nada foi enviado: o robô termina.
        logger.warning("estoque_saida_trava_ocupada", saida=str(saida_id), erro=str(exc)[:200])
        return PENDENTE


# ── Robô (a cada 2 min, junto com o da entrada) ──────────────────────────


async def _avisar(session: AsyncSession, s: EstoqueSaida) -> None:
    """Sino de quem lançou (best-effort, savepoint): número, SKU e quantidade.
    Um aviso por estado e tentativa."""
    if s.criado_por is None:
        return
    _, texto = situacao(s)
    quando = s.tentativa_at.isoformat() if s.tentativa_at else "-"
    try:
        async with session.begin_nested():
            await emit_alert(
                session,
                user_id=s.criado_por,
                type=AlertType.GENERIC,
                escopo="pessoal",  # M-19: só a pessoa vê
                severity=AlertSeverity.WARNING,
                title=f"Saída DaVinci #{s.numero} · {s.sku} · {s.quantidade}",
                message=texto,
                dedupe_key=f"estoque_saida:{s.id}:{s.status}:{quando}",
                payload={
                    "saida": s.numero,
                    "saida_id": str(s.id),
                    "sku": s.sku,
                    "quantidade": s.quantidade,
                },
            )
    except Exception:  # noqa: BLE001
        logger.warning("estoque_saida_aviso_falhou", saida=str(s.id))


async def _parar(session: AsyncSession, s: EstoqueSaida) -> None:
    s.status = FALHOU
    s.erro = TEXTO_FALHOU
    await _avisar(session, s)


async def processar_pendentes(client: Any, *, agora: datetime | None = None) -> dict[str, int]:
    """Robô (a cada 2 min). Sem pendência = 1 SELECT e nenhuma chamada fora.
    - "pendente" há 1 min (nada foi enviado): lança pelo caminho do clique
      (trava, releitura, enviando, um envio) — salvo se já passaram 30 min:
      aí "falhou" (nada saiu). Outra saída igual não a encerra;
    - "enviando" há 5 min (caiu no meio do envio) → "sem_confirmacao";
    - toda falha do robô vai ao sino de quem lançou."""
    agora = agora or datetime.now(UTC)
    out = {"lancadas": 0, "sem_confirmacao": 0, "paradas": 0, "adiadas": 0}
    a_lancar: list[UUID] = []
    async with session_scope() as sess:
        rows = (
            (
                await sess.execute(
                    select(EstoqueSaida)
                    .where(EstoqueSaida.status.in_((PENDENTE, ENVIANDO)))
                    .order_by(EstoqueSaida.created_at)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        for s in rows:
            if s.status == ENVIANDO:
                quando = s.tentativa_at or s.updated_at
                if quando is None or agora - quando < _ENVIANDO_ORFA:
                    continue
                s.status = SEM_CONFIRMACAO
                s.erro = TEXTO_SEM_CONFIRMACAO
                out["sem_confirmacao"] += 1
                await _avisar(sess, s)
                continue
            idade = agora - (s.created_at or agora)
            if idade < _PENDENTE_ORFA:
                continue
            if idade >= _PENDENTE_VELHA:
                await _parar(sess, s)
                out["paradas"] += 1
                continue
            a_lancar.append(s.id)
    for saida_id in a_lancar:
        r = await executar(client, saida_id)
        if r == PENDENTE:
            out["adiadas"] += 1
            continue
        if r is None:
            continue
        out["lancadas"] += 1
        if r == FALHOU:
            await _avisar_se(saida_id, FALHOU)
        # sem_confirmacao já avisou no sino (`_lancar`).
    return out


# ── Tela ──────────────────────────────────────────────────────────────────


def situacao(s: EstoqueSaida) -> tuple[str, str]:
    """(estado, texto) para a tela. estado: ok | pendente | enviando | falhou |
    sem_confirmacao."""
    if s.status == OK:
        return "ok", TEXTO_OK
    if s.status == FALHOU:
        return "falhou", s.erro or TEXTO_FALHOU
    if s.status == SEM_CONFIRMACAO:
        return "sem_confirmacao", TEXTO_SEM_CONFIRMACAO
    if s.status == ENVIANDO:
        return "enviando", TEXTO_ANDAMENTO
    return "pendente", TEXTO_ANDAMENTO
