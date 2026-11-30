"""Pedidos 2 › resumo do pedido › ALTERAÇÕES e "Alterar" o produto (M-180, parte do servidor).

O pedido do dono: "Deixe uma opção dentro do pedido para poder alterar o produto. Tudo que for
alterado dentro do pedido deverá ser informado o usuário que alterou e o horário que alterou,
visível dentro do pedido." Tabela `pedido_alteracoes` (migration 0532, models/pedido_situacao).

O QUE ESTE SERVIÇO FAZ (as rotas estão em routers/pedido_alteracoes.py):

- `consultar` (o GET, SÓ BANCO, abre a cada clique no Número): as alterações do pedido, da mais
  nova para a mais velha (`quando DESC, id DESC`), e se quem pede pode alterar agora
  (`pode_alterar` + `motivo`).
- `trocar_produto` (o POST "Salvar"): troca UM produto do pedido por outro do cadastro. É a
  troca de itens do Atendimento (`services/atendimento/troca.py`) SÓ NA PARTE DOS ITENS E DA
  OBSERVAÇÃO: o mesmo PUT do pedido inteiro (`logistica_bling.build_observacoes_put_body`, a
  linha "TROCA a -> b" no topo das Observações por `compose_observacoes`) com o item novo SEM
  `id` (`prioridade_estoque.aplicar_trocas_nos_itens(substituir=True)`: o sistema de pedidos
  refaz a composição do kit sozinho). O `troca.executar` NÃO é chamado: ele exige o pedido em
  Aguardando Cancelamento por falta de estoque, cria a troca do Atendimento
  (`atendimento_trocas`), aprova a Margem no nome de quem clicou e passa o pedido por
  83955 → 9 → 6 — nada disso vale aqui (M-180 item 3: situação, quantidade, valor e total não
  mudam). Do `troca.py` só vêm as funções que leem (sem editar o arquivo): `pode_escrever`,
  `_tem_nf`, `_em_fila_nf`, `_nf_no_bling`, `_id_situacao`, `estado_do_item`, `_lock_pedido`
  e o `_cliente_bling` (a conta principal, a mesma do Atendimento e dos robôs).

AS TRAVAS (nada é gravado e nenhum texto cita o sistema de pedidos):

1. No banco, ANTES de qualquer chamada de fora: o pedido existe (`bling_orders`), a situação do
   espelho é 6, 83955 ou 83962, não tem nota nem está na fila/emissão, não há troca do
   Atendimento aberta, o produto de antes está no pedido e o novo é outro, ativo no cadastro.
2. Os locks: o da chave da tela (o mesmo envio repetido enquanto o primeiro roda = `em_andamento`),
   o dos DOIS robôs que escrevem nos pedidos em Em aberto — o da NF
   (`nf_auto_enfileirar`, a cada 2 min; dentro dele roda também a prioridade de estoque) e o da
   prioridade (`prioridade_estoque_sweep`, nos minutos ímpares). São os `pg_try_advisory_xact_lock`
   que eles mesmos tomam (`CHAVES_DOS_ROBOS`); com algum deles rodando, esperamos alguns
   segundos (`ESPERAS_DOS_ROBOS_S`) e, se não soltar, recusa `ocupado`. Enquanto a troca segura
   os dois, nenhum dos robôs começa (eles pulam a volta, "lock_busy", e voltam em 2 min). Mais o
   lock do pedido da troca do Atendimento (`troca._lock_pedido`): a troca de lá e esta nunca
   escrevem no mesmo pedido juntas. Com os locks, as travas do banco rodam DE NOVO.
3. Ao vivo: o produto novo ativo com o SKU exato (`find_active_product_by_sku(estrito=True)`) e,
   por último, o GET do pedido: a situação LIDA NA HORA em 6, 83955 ou 83962, sem nota no
   pedido (`notaFiscal.id`) e com o produto de antes. O corpo do PUT sai deste GET.
4. A fila e a nota no banco DE NOVO, logo antes do PUT (pega o "Enfileirar" à mão do painel da
   NF, que não usa o lock do robô).

O PUT: 4xx = recusado (nada mudou); sem resposta (429, 5xx, rede) = GETs espaçados decidem
(`ESPERAS_CONFERENCIA_S`, como a troca do Atendimento): o item novo no pedido = deu certo; o
antigo = não mudou (`indisponivel`); sem leitura = `incerto` (nada gravado, log de aviso). NUNCA
repete o PUT.

SÓ SE DEU CERTO: o espelho `bling_orders` do item (código, id do produto, nome e o custo de
`products.bling_cost_price`, como faz a troca do Atendimento — o pino da Margem e a situação
ficam), a linha em `pedido_alteracoes` (login da sessão, `quando` = agora) e COMMIT (solta os
locks). O resumo (M-179) mostra o produto novo pelas ALTERAÇÕES gravadas: o resumo é a venda lida
na conta (o detalhe da venda não muda) e a tela sobrepõe, da mais antiga para a mais nova, o
`sku_antes` pelo `sku_depois`/`nome_depois`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, NfFaturamento, Product, SituacaoBling, User
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TIPO_PRODUTO_TROCADO,
    PedidoAlteracao,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import troca
from app.services.bling_situacoes import (
    SITUACAO_AGUARDANDO_CANCELAMENTO,
    SITUACAO_EM_ABERTO,
)
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.nf_auto_enfileirar import _SWEEP_LOCK_KEY as _CHAVE_NF
from app.services.prioridade_estoque import _SWEEP_LOCK_KEY as _CHAVE_PRIORIDADE
from app.services.prioridade_estoque import aplicar_trocas_nos_itens

logger = structlog.get_logger()

_BRT = ZoneInfo("America/Sao_Paulo")

SITUACAO_VERIFICAR_CANCELAMENTO = 83962
# M-180 item 2 (a regra da prévia): só nestas três.
SITUACOES_QUE_ALTERAM: tuple[int, ...] = (
    SITUACAO_EM_ABERTO,
    SITUACAO_AGUARDANDO_CANCELAMENTO,
    SITUACAO_VERIFICAR_CANCELAMENTO,
)
_SITUACOES_STR = frozenset(str(s) for s in SITUACOES_QUE_ALTERAM)

# Os locks dos robôs que escrevem nos pedidos em Em aberto: (namespace, chave) — os MESMOS que
# eles tomam (`nf_auto_enfileirar._SWEEP_LOCK_KEY`, "nfae"; `prioridade_estoque._SWEEP_LOCK_KEY`,
# "prio").
CHAVE_ROBO_NF = (SYNC_NAMESPACE, _CHAVE_NF)
CHAVE_ROBO_PRIORIDADE = (SYNC_NAMESPACE, _CHAVE_PRIORIDADE)
CHAVES_DOS_ROBOS: tuple[tuple[int, int], ...] = (CHAVE_ROBO_NF, CHAVE_ROBO_PRIORIDADE)
# Robô rodando: tenta de novo depois destas esperas (s); a 1ª é na hora.
ESPERAS_DOS_ROBOS_S: tuple[float, ...] = (0.0, 0.5, 1.0, 1.5, 2.0)
# PUT sem resposta: os GETs de conferência, espaçados (s) — os da troca do Atendimento.
ESPERAS_CONFERENCIA_S: tuple[float, ...] = troca.ESPERAS_CONFERENCIA_S

# Quem fez, na linha das Observações do pedido (o nome de quem clicou vem depois da barra).
ORIGEM_NA_OBSERVACAO = "Pedidos 2"

# As frases da tela (o `message` das recusas e o `motivo` do GET). Nenhuma cita o sistema de
# pedidos nem diz "loja".
TEXTOS: dict[str, str] = {
    "sem_permissao_troca": "Você não pode trocar produto neste pedido.",
    "pedido_nao_encontrado": "Pedido não encontrado.",
    "situacao_nao_permite": (
        "Só dá para alterar o produto com o pedido em Em aberto, Aguardando Cancelamento ou "
        "Verificar Cancelamento."
    ),
    "tem_nota": "O pedido já tem nota: o produto não pode mais ser alterado.",
    "nota_na_fila": (
        "A nota deste pedido está na fila ou em emissão: o produto não pode ser alterado agora."
    ),
    "troca_em_andamento": (
        "Há uma troca de produto do Atendimento em andamento neste pedido. Espere ela terminar."
    ),
    "item_nao_encontrado": "Este produto não está mais no pedido. Abra o resumo de novo.",
    "produto_igual": "Escolha um produto diferente do atual.",
    "produto_invalido": "O produto escolhido não está ativo no cadastro.",
    # 30/11/2026 (P-185): o produto novo só entra com estoque disponível para a quantidade.
    "sem_estoque": "O produto escolhido não tem estoque disponível para esta quantidade.",
    "estoque_sem_leitura": "Não deu para ler o estoque do produto agora. Tente de novo.",
    "campos_vazios": "Escolha o produto de antes e o produto novo.",
    "ocupado": "Os pedidos estão sendo conferidos agora. Tente de novo em alguns segundos.",
    # O mesmo envio (a mesma chave) ainda está sendo feito: a tela guarda a chave e repete.
    "em_andamento": "Esta alteração ainda está sendo feita. Espere um instante e repita.",
    "indisponivel": "Não foi possível alterar agora. Tente de novo.",
    "alteracao_recusada": "A alteração foi recusada. Nada mudou no pedido.",
    "incerto": (
        "Não deu para confirmar se o produto foi trocado. Abra o pedido de novo antes de "
        "tentar outra vez."
    ),
    "idempotency_conflito": (
        "Este envio já foi usado com outro produto. Feche o resumo e abra de novo."
    ),
}


class AlteracaoRecusada(Exception):  # noqa: N818 — nome do domínio, como TrocaRecusada
    """A alteração não foi feita (nada gravado). `code` estável; `status` o HTTP."""

    def __init__(self, code: str, message: str | None = None, *, status: int = 409) -> None:
        self.code = code
        self.message = message or TEXTOS.get(code, code)
        self.status = status
        super().__init__(code)


@dataclass
class PedidoNoSistema:
    """O pedido no espelho `bling_orders` (uma linha por item; número e id repetem)."""

    numero: str
    bling_id: int | None
    situacao: str | None
    # [{sku, produto_id, descricao}] na ordem dos itens.
    itens: list[dict[str, Any]] = field(default_factory=list)

    def item(self, sku: str) -> dict[str, Any] | None:
        alvo = _chave(sku)
        return next((i for i in self.itens if _chave(i["sku"]) == alvo), None)


def _chave(sku: str | None) -> str:
    return (sku or "").strip().lower()


def _agora() -> datetime:
    return datetime.now(UTC)


def nome_de_quem(user: User) -> str:
    """O login da sessão (`user.name or user.email`), o mesmo do Histórico."""
    return (user.name or "").strip() or (user.email or "").strip() or str(user.id)


# ── Leitura ───────────────────────────────────────────────────────────────


def _quando(valor: datetime) -> datetime:
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=UTC)
    return valor.astimezone(_BRT)


def alteracao_out(a: PedidoAlteracao) -> dict[str, Any]:
    """O objeto `Alteracao` do contrato: `quando` em Brasília com fuso + `data` e `hora` prontos."""
    q = _quando(a.quando)
    return {
        "id": int(a.id),
        "quando": q.isoformat(timespec="seconds"),
        "data": q.strftime("%d/%m/%Y"),
        "hora": q.strftime("%H:%M"),
        "usuario": a.usuario_nome,
        "tipo": a.tipo,
        "texto": a.texto,
        "sku_antes": a.sku_antes,
        "nome_antes": a.nome_antes,
        "sku_depois": a.sku_depois,
        "nome_depois": a.nome_depois,
        # 30/11/2026: a tela desenha o produto incluído com a quantidade dele.
        "quantidade": (a.dados or {}).get("quantidade"),
    }


async def listar(session: AsyncSession, numero: str) -> list[PedidoAlteracao]:
    """As alterações do pedido, da mais nova para a mais velha (`quando DESC, id DESC`)."""
    return list(
        (
            await session.execute(
                select(PedidoAlteracao)
                .where(PedidoAlteracao.numero == numero)
                .order_by(PedidoAlteracao.quando.desc(), PedidoAlteracao.id.desc())
            )
        )
        .scalars()
        .all()
    )


async def pedido_no_sistema(session: AsyncSession, numero: str) -> PedidoNoSistema | None:
    linhas = (
        await session.execute(
            select(
                BlingOrder.bling_id,
                BlingOrder.situacao,
                BlingOrder.item_codigo,
                BlingOrder.item_produto_id,
                BlingOrder.item_descricao,
            )
            .where(BlingOrder.numero == numero)
            .order_by(BlingOrder.item_index)
        )
    ).all()
    if not linhas:
        return None
    p = PedidoNoSistema(
        numero=numero,
        bling_id=next((int(r.bling_id) for r in linhas if r.bling_id), None),
        situacao=next((str(r.situacao).strip() for r in linhas if r.situacao), None),
    )
    for r in linhas:
        sku = (r.item_codigo or "").strip()
        if sku and p.item(sku) is None:
            p.itens.append(
                {
                    "sku": sku,
                    "produto_id": int(r.item_produto_id) if r.item_produto_id else None,
                    "descricao": (r.item_descricao or "").strip() or None,
                }
            )
    return p


async def nome_da_situacao(session: AsyncSession, situacao: Any) -> str:
    bruto = str(situacao or "").strip()
    if not bruto:
        return "sem situação"
    if bruto.lower() == "excluido":  # o webhook de exclusão carimba isto no espelho
        return "Excluído"
    try:
        sid = int(bruto)
    except ValueError:
        return bruto
    nome = await session.scalar(select(SituacaoBling.nome).where(SituacaoBling.id == sid))
    return nome or SITUACOES_DA_CARGA.get(sid) or f"Situação {sid}"


async def _texto_da_situacao(session: AsyncSession, situacao: Any) -> str:
    atual = await nome_da_situacao(session, situacao)
    return f"O pedido está em {atual}. {TEXTOS['situacao_nao_permite']}"


async def conferir_nota(session: AsyncSession, numero: str) -> str | None:
    """'tem_nota', 'nota_na_fila' ou None — SÓ BANCO, as mesmas fontes da troca do Atendimento.

    - nota: a `nf_nota` casada com o pedido (`troca._tem_nf`) ou o faturamento `ok`;
    - fila/emissão: o faturamento `processando` ou um comando da etapa da NF ativo — ou falho
      que o recuperador ainda devolve à fila (`troca._em_fila_nf`).
    """
    if await troca._tem_nf(session, numero):
        return "tem_nota"
    status = await session.scalar(
        select(NfFaturamento.status_faturamento).where(NfFaturamento.pedido_bling == numero)
    )
    status = (status or "").strip().lower()
    if status == "ok":
        return "tem_nota"
    if status == "processando":
        return "nota_na_fila"
    if await troca._em_fila_nf(session, numero):
        return "nota_na_fila"
    return None


async def _troca_do_atendimento_aberta(session: AsyncSession, numero: str) -> bool:
    try:
        async with session.begin_nested():
            return await troca.troca_aberta_do_pedido(session, numero) is not None
    except Exception:  # noqa: BLE001 — sem a tabela da troca, não há troca aberta
        return False


async def motivo_de_nao_alterar(
    session: AsyncSession, p: PedidoNoSistema | None, *, pode: bool
) -> tuple[str, str] | None:
    """(code, frase) do porquê NÃO pode alterar agora, ou None. SÓ BANCO."""
    if not pode:
        return "sem_permissao_troca", TEXTOS["sem_permissao_troca"]
    if p is None or p.bling_id is None:
        return "pedido_nao_encontrado", TEXTOS["pedido_nao_encontrado"]
    if (p.situacao or "") not in _SITUACOES_STR:
        return "situacao_nao_permite", await _texto_da_situacao(session, p.situacao)
    nota = await conferir_nota(session, p.numero)
    if nota is not None:
        return nota, TEXTOS[nota]
    if await _troca_do_atendimento_aberta(session, p.numero):
        return "troca_em_andamento", TEXTOS["troca_em_andamento"]
    return None


async def consultar(session: AsyncSession, numero: str, *, pode: bool) -> dict[str, Any]:
    """O corpo do GET: `numero`, `pode_alterar`, `motivo` e `alteracoes` (mais nova primeiro)."""
    p = await pedido_no_sistema(session, numero)
    motivo = await motivo_de_nao_alterar(session, p, pode=pode)
    return {
        "numero": numero,
        "pode_alterar": motivo is None,
        "motivo": motivo[1] if motivo else None,
        "alteracoes": [alteracao_out(a) for a in await listar(session, numero)],
    }


# ── A troca ───────────────────────────────────────────────────────────────


async def _cliente_bling(session: AsyncSession):
    """O cliente da conta principal (o mesmo da troca do Atendimento). Os testes trocam este."""
    return await troca._cliente_bling(session)


async def por_idem(session: AsyncSession, idem_key: str) -> PedidoAlteracao | None:
    return await session.scalar(select(PedidoAlteracao).where(PedidoAlteracao.idem_key == idem_key))


def _repetida(a: PedidoAlteracao, numero: str, sku_antes: str, sku_depois: str) -> None:
    """A mesma chave da tela: só vale com o MESMO pedido e o MESMO corpo."""
    pedido = (a.dados or {}).get("pedido") or {}
    igual = (
        a.numero == numero
        and _chave(pedido.get("sku_antes")) == _chave(sku_antes)
        and _chave(pedido.get("sku_depois")) == _chave(sku_depois)
    )
    if not igual:
        raise AlteracaoRecusada("idempotency_conflito")


async def _produto_do_cadastro(session: AsyncSession, sku: str) -> Product | None:
    """O produto ATIVO do cadastro com este SKU (sem olhar maiúscula). Excluído/inativo = None."""
    linhas = (
        (
            await session.execute(
                select(Product).where(func.lower(func.btrim(Product.sku)) == _chave(sku))
            )
        )
        .scalars()
        .all()
    )
    ativos = [p for p in linhas if (p.situacao or "A").upper() not in ("E", "I")]
    # O SKU exato primeiro (o mesmo texto), depois o ativo de verdade ('A') antes do NULL.
    ativos.sort(key=lambda p: (p.sku.strip() != sku.strip(), (p.situacao or "") != "A"))
    return ativos[0] if ativos else None


async def _nome_no_cadastro(session: AsyncSession, sku: str) -> str | None:
    nome = await session.scalar(
        select(Product.name)
        .where(func.lower(func.btrim(Product.sku)) == _chave(sku))
        .order_by(Product.situacao.is_distinct_from("A"))
        .limit(1)
    )
    return (nome or "").strip() or None


async def _travas_do_banco(
    session: AsyncSession, numero: str, sku_antes: str, sku_depois: str
) -> tuple[PedidoNoSistema, dict[str, Any], Product]:
    p = await pedido_no_sistema(session, numero)
    if p is None or p.bling_id is None:
        raise AlteracaoRecusada("pedido_nao_encontrado", status=404)
    motivo = await motivo_de_nao_alterar(session, p, pode=True)
    if motivo is not None:
        raise AlteracaoRecusada(*motivo)
    item = p.item(sku_antes)
    if item is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    if _chave(sku_depois) == _chave(sku_antes):
        raise AlteracaoRecusada("produto_invalido", TEXTOS["produto_igual"])
    produto = await _produto_do_cadastro(session, sku_depois)
    if produto is None:
        raise AlteracaoRecusada("produto_invalido")
    return p, item, produto


async def _segurar(session: AsyncSession, idem_key: str) -> None:
    """Os locks, todos `pg_try_` (nunca espera às cegas, nunca trava em deadlock), até o commit
    (ou o rollback da recusa):

    - o da CHAVE da tela: o mesmo envio repetido enquanto o primeiro ainda roda recebe
      `em_andamento` (a tela guarda a chave e repete: recebe a alteração do primeiro);
    - os do robô da NF e do robô da prioridade (`CHAVES_DOS_ROBOS`, os que eles tomam): enquanto
      a troca os segura, nenhum dos dois começa uma volta. Com um deles rodando, tenta de novo
      depois de `ESPERAS_DOS_ROBOS_S`; sem soltar, `ocupado`.
    """
    for n, espera in enumerate(ESPERAS_DOS_ROBOS_S):
        if espera:
            await asyncio.sleep(espera)
        envio = await session.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"),
            {"k": f"pedido_alteracao_idem:{idem_key}"},
        )
        if not envio:
            raise AlteracaoRecusada("em_andamento")
        pegou = True
        for ns, chave in CHAVES_DOS_ROBOS:
            pegou = bool(
                await session.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:ns, :key)"), {"ns": ns, "key": chave}
                )
            )
            if not pegou:
                break
        if pegou:
            return
        logger.info("pedido_alteracao_robo_rodando", tentativa=n + 1)
        # Solta o que já pegou: na próxima tentativa, de novo na ordem (nunca um só).
        await session.rollback()
    raise AlteracaoRecusada("ocupado")


def quantidade_da_linha(linha: Mapping[str, Any]) -> Decimal:
    try:
        return Decimal(str(linha.get("quantidade") or 0))
    except InvalidOperation:
        return Decimal(0)


def conferir_estoque(prod: Mapping[str, Any], quantidade: Decimal | int) -> None:
    """O produto NOVO (o do "Trocar por" e o do "Incluir") só entra com estoque disponível para
    a quantidade (P-185 §4: o saldo lido ao vivo, que já desconta as reservas; no kit, o do
    componente mais escasso). Sem leitura do saldo, recusa: nunca no escuro."""
    saldo = prod.get("stock")
    if saldo is None:
        raise AlteracaoRecusada("estoque_sem_leitura")
    try:
        disponivel = Decimal(str(saldo))
    except InvalidOperation as e:
        raise AlteracaoRecusada("estoque_sem_leitura") from e
    if disponivel < Decimal(str(quantidade)):
        raise AlteracaoRecusada("sem_estoque")


def _linha_viva(order: Mapping[str, Any], sku: str) -> Mapping[str, Any] | None:
    alvo = _chave(sku)
    return next(
        (it for it in troca._itens_vivos(order) if _chave(str(it.get("codigo") or "")) == alvo),
        None,
    )


def _quantidade_e_valor(itens: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, str]]:
    return [
        (
            str(it.get("quantidade")),
            str(it.get("valor")),
            str(it.get("desconto")),
        )
        for it in itens
        if isinstance(it, Mapping)
    ]


def corpo_mantem_o_pedido(order: Mapping[str, Any], body: Mapping[str, Any]) -> bool:
    """O PUT só troca o produto: mesma situação, mesma quantidade, valor e desconto em cada
    item, na mesma ordem, e o mesmo desconto/frete do pedido (o total sai igual). PURA."""
    if troca._id_situacao(order) != troca._id_situacao(body):
        return False
    if _quantidade_e_valor(troca._itens_vivos(order)) != _quantidade_e_valor(
        [it for it in (body.get("itens") or []) if isinstance(it, Mapping)]
    ):
        return False
    for campo in ("desconto", "outrasDespesas"):
        if campo in order and str(order.get(campo)) != str(body.get(campo)):
            return False
    return str(_frete(order)) == str(_frete(body))


def _frete(pedido: Mapping[str, Any]) -> Any:
    transporte = pedido.get("transporte")
    return transporte.get("frete") if isinstance(transporte, Mapping) else None


async def _conferir_put(cliente, bling_id: int, antes: str, depois: str) -> str | None:
    """Depois de um PUT sem resposta: 'novo', 'antigo' ou None (não deu para ler)."""
    viu_antigo = False
    for espera in ESPERAS_CONFERENCIA_S:
        if espera:
            await asyncio.sleep(espera)
        try:
            order = await cliente.get_order(int(bling_id))
        except Exception:  # noqa: BLE001, S112 — tenta o próximo
            continue
        estado = troca.estado_do_item(order, antes, depois)
        if estado == "novo":
            return "novo"
        if estado != "antigo":
            return None
        viu_antigo = True
    return "antigo" if viu_antigo else None


def _motivos_da_recusa(e: httpx.HTTPStatusError) -> str:
    """As frases dos campos do 4xx, para a tela — sem o corpo e sem citar o sistema."""
    try:
        erro = e.response.json().get("error") or {}
    except ValueError:
        return ""
    msgs = [
        str(f.get("msg") or "").strip()
        for f in (erro.get("fields") or [])
        if isinstance(f, Mapping) and str(f.get("msg") or "").strip()
    ]
    msgs = [m for m in msgs if "bling" not in m.lower()]
    return "; ".join(msgs)[:200]


async def _espelhar(
    session: AsyncSession,
    p: PedidoNoSistema,
    codigo_antigo: str,
    *,
    sku_novo: str,
    produto_id: int,
    nome_novo: str | None,
) -> int:
    """O espelho do item (como a troca do Atendimento no passo 4, sem o pino da Margem): código,
    id do produto, nome e o custo de `products.bling_cost_price` (o que a releitura do pedido
    carimbaria). A situação e o resto do pedido ficam."""
    custo = await session.scalar(
        select(Product.bling_cost_price)
        .where(
            func.lower(func.btrim(Product.sku)) == _chave(sku_novo),
            Product.bling_cost_price.is_not(None),
        )
        .order_by(Product.situacao.is_distinct_from("A"))
        .limit(1)
    )
    valores: dict[str, Any] = {
        "item_codigo": sku_novo,
        "item_produto_id": int(produto_id),
        "preco_custo": float(custo) if custo is not None else None,
    }
    if nome_novo:
        valores["item_descricao"] = nome_novo
    r = await session.execute(
        update(BlingOrder)
        .where(
            BlingOrder.numero == p.numero,
            BlingOrder.bling_id == int(p.bling_id),
            func.lower(func.btrim(BlingOrder.item_codigo)) == _chave(codigo_antigo),
        )
        .values(**valores)
        .execution_options(synchronize_session=False)
    )
    return int(r.rowcount or 0)


def _parte(nome: str | None, sku: str) -> str:
    return f"{nome} ({sku})" if nome else sku


def texto_produto_trocado(
    nome_antes: str | None, sku_antes: str, nome_depois: str | None, sku_depois: str
) -> str:
    """O texto da tela: "Produto trocado: nome (sku) → nome (sku)". PURA."""
    return f"Produto trocado: {_parte(nome_antes, sku_antes)} → {_parte(nome_depois, sku_depois)}"


def linha_da_observacao(sku_antes: str, sku_depois: str, nome: str) -> str:
    """A linha no topo das Observações do pedido — começa com "TROCA " como a do Atendimento
    (o contrato do painel); `compose_observacoes` põe o "dd/mm - " na frente. PURA."""
    return f"TROCA {sku_antes} -> {sku_depois} - {ORIGEM_NA_OBSERVACAO}/{nome}"


async def _esquecer_observacoes(bling_id: int) -> None:
    """O painel do Atendimento guarda as Observações por 5 min: esquece, para mostrar a linha."""
    try:
        from app.services.atendimento import painel

        await painel.invalidar_observacoes(bling_id)
    except Exception:  # noqa: BLE001, S110 — só a memória do painel
        pass


async def trocar_produto(
    session: AsyncSession,
    *,
    numero: str,
    sku_antes: str,
    sku_depois: str,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """O "Salvar" do Alterar. Devolve (a alteração, nova?) — `nova=False` = a mesma chave da
    tela, sem refazer nada. `AlteracaoRecusada` = nada foi gravado (nem aqui nem no pedido);
    quem chama faz o rollback (solta os locks)."""
    numero = numero.strip()
    antes, depois = sku_antes.strip(), sku_depois.strip()
    if not antes or not depois:
        raise AlteracaoRecusada("campos_vazios", status=422)

    # 1. A mesma chave = a mesma alteração, sem refazer (nem precisa de chamada de fora).
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, antes, depois)
        return existente, False
    # 2. As travas do banco, antes de qualquer chamada de fora.
    await _travas_do_banco(session, numero, antes, depois)

    # 3. Os locks (a chave da tela; os robôs da NF e da prioridade; o pedido, o mesmo da troca
    #    do Atendimento) e as travas do banco de novo, já com eles.
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, antes, depois)
        return existente, False
    p, item, produto = await _travas_do_banco(session, numero, antes, depois)

    # 4. Ao vivo: o produto novo e, por último, o pedido (o corpo do PUT sai deste GET).
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    try:
        prod = await cliente.find_active_product_by_sku(produto.sku.strip(), estrito=True)
    except Exception as e:  # noqa: BLE001 — 429/timeout/5xx: não sei
        logger.info("pedido_alteracao_produto_sem_leitura", numero=numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    if not prod or not prod.get("id") or _chave(str(prod.get("sku") or "")) != _chave(depois):
        raise AlteracaoRecusada("produto_invalido")
    try:
        order = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.info("pedido_alteracao_pedido_sem_leitura", numero=numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    order = order if isinstance(order, dict) else {}
    sit = troca._id_situacao(order)
    if sit not in _SITUACOES_STR:
        raise AlteracaoRecusada("situacao_nao_permite", await _texto_da_situacao(session, sit))
    if troca._nf_no_bling(order):
        raise AlteracaoRecusada("tem_nota")
    viva = _linha_viva(order, antes)
    if viva is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    # 30/11/2026 (P-185): o produto novo com estoque disponível para a quantidade da linha.
    conferir_estoque(prod, quantidade_da_linha(viva))
    codigo_antigo = str(viva.get("codigo") or antes).strip()
    sku_novo = str(prod.get("sku") or depois).strip()
    nome_novo = await _nome_no_cadastro(session, sku_novo) or (prod.get("name") or None)
    nome_antigo = (
        await _nome_no_cadastro(session, codigo_antigo)
        or (str(viva.get("descricao") or "").strip() or None)
        or item.get("descricao")
    )

    # 5. A nota e a fila de novo, logo antes do PUT (o "Enfileirar" à mão não usa o lock do robô).
    nota = await conferir_nota(session, numero)
    if nota is not None:
        raise AlteracaoRecusada(nota)

    # 6. O corpo: o pedido do GET + a linha nas Observações + o item novo sem `id`.
    hoje = datetime.now(_BRT).date()
    linha = linha_da_observacao(codigo_antigo, sku_novo, usuario_nome)
    body = build_observacoes_put_body(
        order, compose_observacoes(order.get("observacoes"), linha, hoje=hoje)
    )
    body["itens"], aplicadas = aplicar_trocas_nos_itens(
        body.get("itens") or [],
        [
            {
                "antigo": codigo_antigo,
                "alvo": sku_novo,
                "alvo_id": int(prod["id"]),
                "alvo_nome": nome_novo,
            }
        ],
        substituir=True,
    )
    if not aplicadas:
        raise AlteracaoRecusada("item_nao_encontrado")
    if not corpo_mantem_o_pedido(order, body):
        logger.error("pedido_alteracao_corpo_mudaria_o_pedido", numero=numero)
        raise AlteracaoRecusada("indisponivel")

    # 7. UM PUT. Nunca repete.
    try:
        await cliente.update_order(int(p.bling_id), body)
    except httpx.HTTPStatusError as e:
        st = e.response.status_code
        if 400 <= st < 500 and st != 429:
            logger.info("pedido_alteracao_recusada_no_put", numero=numero, status=st)
            motivos = _motivos_da_recusa(e)
            raise AlteracaoRecusada(
                "alteracao_recusada",
                f"A alteração foi recusada: {motivos}. Nada mudou no pedido." if motivos else None,
            ) from e
        await _sem_resposta(cliente, p, numero, codigo_antigo, sku_novo, e)
    except Exception as e:  # noqa: BLE001 — 429/503, timeout, rede
        await _sem_resposta(cliente, p, numero, codigo_antigo, sku_novo, e)

    # 8. Deu certo: o espelho do item e a linha da alteração, num commit só (solta os locks). O
    #    pedido JÁ mudou: falha no espelho não pode levar a linha junto (a releitura do pedido
    #    acerta o espelho depois).
    try:
        async with session.begin_nested():
            await _espelhar(
                session,
                p,
                codigo_antigo,
                sku_novo=sku_novo,
                produto_id=int(prod["id"]),
                nome_novo=nome_novo,
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_alteracao_espelho_falhou", numero=numero, err=type(e).__name__)
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=_agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_TROCADO,
        texto=texto_produto_trocado(nome_antigo, codigo_antigo, nome_novo, sku_novo),
        sku_antes=codigo_antigo,
        nome_antes=nome_antigo,
        sku_depois=sku_novo,
        nome_depois=nome_novo,
        dados={
            "pedido": {"sku_antes": antes, "sku_depois": depois},
            "produto_id_antes": viva.get("produto", {}).get("id")
            if isinstance(viva.get("produto"), Mapping)
            else item.get("produto_id"),
            "produto_id_depois": int(prod["id"]),
            "quantidade": viva.get("quantidade"),
            "valor": viva.get("valor"),
            "situacao": sit,
            "observacao": linha,
        },
        idem_key=idem_key,
    )
    session.add(alteracao)
    try:
        await session.commit()
    except Exception as e:  # noqa: BLE001 — o pedido mudou e a linha não ficou: avisa no log
        await session.rollback()
        logger.error(
            "pedido_alteracao_trocou_sem_registro",
            numero=numero,
            de=codigo_antigo,
            para=sku_novo,
            usuario=str(usuario_id) if usuario_id else None,
            err=type(e).__name__,
        )
        # Só a corrida da mesma chave em OUTRO pedido (no mesmo pedido o lock serializa).
        code = "idempotency_conflito" if isinstance(e, IntegrityError) else "incerto"
        raise AlteracaoRecusada(code) from e
    logger.info(
        "pedido_alteracao_produto_trocado",
        numero=numero,
        de=codigo_antigo,
        para=sku_novo,
        usuario=str(usuario_id) if usuario_id else None,
        alteracao=int(alteracao.id),
    )
    await _esquecer_observacoes(int(p.bling_id))
    return alteracao, True


async def _sem_resposta(
    cliente, p: PedidoNoSistema, numero: str, antes: str, depois: str, e: Exception
) -> None:
    """PUT sem resposta clara: os GETs decidem. Volta só quando o item novo está no pedido."""
    visto = await _conferir_put(cliente, int(p.bling_id), antes, depois)
    if visto == "novo":
        logger.info("pedido_alteracao_put_conferido", numero=numero, err=type(e).__name__)
        return
    if visto == "antigo":
        logger.info("pedido_alteracao_put_nao_aplicado", numero=numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    logger.warning(
        "pedido_alteracao_put_incerto", numero=numero, de=antes, para=depois, err=type(e).__name__
    )
    raise AlteracaoRecusada("incerto") from e
