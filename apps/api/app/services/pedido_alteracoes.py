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

EM QUALQUER ETAPA (11/12/2026, o Marco: "a parte de alterar remover add produto ali do pedido tem
que deixar em qualquer etapa sem travas, porque em alguns casos específicos é necessário fazer
essa alteração"). Saíram, do Alterar, do Incluir e do Tirar: a trava da situação (só 6, 83955 e
83962), a da nota (emitida, na fila ou em emissão — hoje só o `aviso_nota` do GET) e, do Alterar,
o "só o produto sem estoque para o pedido" (`ja_tem_estoque`). Ficaram: a permissão, a troca do
Atendimento aberta, os locks, o produto novo ativo e COM saldo, o brinde da oferta, o pedido que
não pode ficar sem produto e o "só administrador" do Incluir/Tirar. O que está escrito abaixo
sobre situação e nota vale como história. Depois da saída do estoque, o Físico acompanha a
alteração pelo motor do Estoque (erp_local/baixa_pedidos, "acerto").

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

M-188/M-189/M-190 (30/11/2026), no mesmo molde (as mesmas travas, locks, chave da tela e o "só
grava se deu certo"):

- ESTOQUE DE CADA PRODUTO (`estoque_do_pedido`, no GET quando `pode_alterar`): o saldo é o
  `saldoVirtualTotal` lido AO VIVO no sistema de pedidos (`GET /estoques/saldos`, a mesma leitura
  do robô da NF, `routers/nf._saldos_bling`) = físico − reserva dos pedidos em 6 e 21. Falta
  para ESTE pedido: em Em aberto (6, a reserva dele já está no saldo) pela conta FIFO do robô da
  NF (`routers/nf._conferir_sem_estoque`: no saldo negativo, os mais novos é que ficam sem a
  peça); em Aguardando/Verificar Cancelamento (83955/83962), que NÃO guardam reserva (medido em
  23/11 e 30/11: a reserva é só das unidades em 6 e 21), falta = saldo < quantidade.
  M-708 (10/12/2026): com o Estoque de venda em Ligado (services/saldo_lojas_erp), a mesma conta
  da trava da NF pelo Estoque: o Disponível do número no Estoque (a soma dos registros) e o FIFO
  dos pedidos que ele reserva (6, 21 e 83962); no 83955, Disponível < quantidade. Desligado e
  Observar: como acima, letra por letra.
- BUSCA COM SALDO (`buscar_com_estoque`): produtos ativos com `products.stock` (o saldo virtual
  que o aviso de estoque manda; o mesmo número do Disponível do ERP) ≥ quantidade. Quem grava
  confere AO VIVO.
- "Alterar" (`trocar_produto`): ao vivo, o antigo segue sem estoque para este pedido e o novo
  tem saldo ≥ quantidade.
- INCLUIR (`incluir_produto`, M-188) e TIRAR (`tirar_produto`, M-189): o PUT do pedido lido na
  hora no molde do Brinde do Atendimento (`brinde.corpo_do_put`/`compensar_desconto`): incluir =
  uma linha a mais (sem `id`, Qtd 1, 0,01) e o desconto +0,01; tirar = sem a linha inteira e o
  valor dela no `sku_recebe` (a linha dele mantém o `id`). O total, as parcelas, o frete e a
  situação ficam (`corpo_so_inclui` / `corpo_so_tira` conferem antes do PUT). SÓ ADMINISTRADOR
  enquanto `INCLUIR_TIRAR_PARA_TODOS` for False.
  DEPOIS DO PUT, como o Brinde: o GET do pedido como ficou; dele saem o espelho
  (`bling_orders.upsert_order`, valores absolutos: o aviso do pedido gravado antes não duplica
  nada) e a conferência do total e das parcelas (`valores_mudaram`; diferente = a alteração fica,
  a tela recebe o `aviso` e a nota não sai sozinha). Depois de um `incerto`, o clique seguinte vê
  o pedido já feito (`linha_incluida` / `retirada_feita`) e registra SEM PUT.
  NO TIRAR (revisão de 30/11): o espelho tira a linha e sobe as de baixo ANTES do upsert (cada uma
  com o seu id e a sua decisão da Margem); se o aviso do pedido já gravou o pedido novo por
  posição, a decisão de cada linha volta pelo `item_id` (`_devolver_as_decisoes`). Logo antes do
  PUT, o pedido de antes e as decisões ficam guardados numa linha `produto_removido_pendente`
  (sessão própria, fora das ALTERAÇÕES): com o `incerto` e o aviso antes do clique seguinte, é ela
  que deixa o clique seguinte registrar (e conferir o total contra o de antes). Depois do commit,
  o retrato da Margem é refeito, como no Incluir.
"""

from __future__ import annotations

import asyncio
import copy
import math
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    MargemAudit,
    NfFaturamento,
    Product,
    SituacaoBling,
    User,
)
from app.models.atendimento_brinde import AtendimentoBrinde
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TIPO_PRODUTO_INCLUIDO,
    TIPO_PRODUTO_REMOVIDO,
    TIPO_PRODUTO_REMOVIDO_PENDENTE,
    TIPO_PRODUTO_TROCADO,
    PedidoAlteracao,
)
from app.services import (
    custo_do_estoque,
    pedido_ajustes_locais,
    pedido_itens_locais,
    saldo_lojas_erp,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import troca
from app.services.bling_situacoes import (
    SITUACAO_AGUARDANDO_CANCELAMENTO,
    SITUACAO_EM_ABERTO,
)
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.marketplaces.bling import bling_e_o_erp
from app.services.nf_auto_enfileirar import _SWEEP_LOCK_KEY as _CHAVE_NF
from app.services.prioridade_estoque import _SWEEP_LOCK_KEY as _CHAVE_PRIORIDADE
from app.services.prioridade_estoque import ORIGEM_NA_ALTERACAO as _ORIGEM_ROBO_PRIORIDADE
from app.services.prioridade_estoque import aplicar_trocas_nos_itens
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

_BRT = ZoneInfo("America/Sao_Paulo")

SITUACAO_VERIFICAR_CANCELAMENTO = 83962
# As três em que o pedido ainda espera o estoque. Até 11/12/2026 eram as únicas em que dava para
# alterar o produto (M-180 item 2); hoje só dizem onde a tela mostra "sem estoque" (a falta).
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
# M295-R1 (02/12/2026): a origem que o robô da prioridade grava no margem_audit em toda troca
# (services/prioridade_estoque, `record_margem_audit(..., origem="prioridade_estoque")`).
_ORIGEM_ROBO_NA_MARGEM = "prioridade_estoque"

# M-188/M-189 (30/11/2026): o "Incluir" e a lixeira (tirar produto) saem liberados SÓ PARA
# ADMINISTRADOR. O pedido manda testar num pedido real e o faturador conferir a nota (igual ao
# valor pago) ANTES de liberar para todos. Depois desse teste e da conferência da nota, isto vira
# True e passam a valer as mesmas permissões do "Alterar" (quem vê o Pedidos 2 e pode a troca de
# produto do Atendimento, `troca.pode_escrever`). O GET (`pode_incluir`/`pode_tirar`) e as duas
# rotas leem só daqui.
# 11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas ... as 3 de vendas"):
# o Incluir e o Tirar deixaram de ser só do administrador. Valem para quem altera
# (`erp_acesso.altera_produtos_do_pedido`): o administrador com o Pedidos inteiro e as três equipes
# de venda. A constante fica True só para quem ainda a lê.
INCLUIR_TIRAR_PARA_TODOS = True

# M-188: o produto incluído entra com Qtd 1 a 0,01 e o desconto do pedido sobe o mesmo 0,01.
VALOR_INCLUIDO = Decimal("0.01")
# Origem do pino `Aprovado` na linha incluída (trilha da Margem, `margem_audit.origem`).
ORIGEM_MARGEM_INCLUIR = "pedidos2_incluir"
# M-188/M-190: a busca com saldo devolve até 8.
BUSCA_MAXIMO = 8

# As frases da tela (o `message` das recusas e o `motivo` do GET). Nenhuma cita o sistema de
# pedidos nem diz "loja".
TEXTOS: dict[str, str] = {
    "sem_permissao_troca": "Você não pode trocar produto neste pedido.",
    "pedido_nao_encontrado": "Pedido não encontrado.",
    "troca_em_andamento": (
        "Há uma troca de produto do Atendimento em andamento neste pedido. Espere ela terminar."
    ),
    "item_nao_encontrado": "Este produto não está mais no pedido. Abra o resumo de novo.",
    "produto_igual": "Escolha um produto diferente do atual.",
    "produto_invalido": "O produto escolhido não está ativo no cadastro.",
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
    # O mesmo `incerto` no Incluir e no Tirar, com a palavra da ação (`_incerto`).
    "incerto_incluir": (
        "Não deu para confirmar se o produto foi incluído. Abra o pedido de novo antes de "
        "tentar outra vez."
    ),
    "incerto_tirar": (
        "Não deu para confirmar se o produto foi tirado. Abra o pedido de novo antes de "
        "tentar outra vez."
    ),
    "idempotency_conflito": (
        "Este envio já foi usado com outro produto. Feche o resumo e abra de novo."
    ),
    # M-188/M-189/M-190 (as com {sku} recebem o código na hora).
    "sem_permissao_alterar": "Você não pode alterar os produtos deste pedido.",
    "so_administrador": (
        "Incluir e tirar produto do pedido ainda estão em teste: por enquanto, só o "
        "administrador pode usar."
    ),
    "sem_estoque": "Sem estoque disponível de {sku} agora.",
    "ja_no_pedido": "{sku} já está neste pedido.",
    "campo_vazio": "Escolha o produto.",
    "campos_vazios_tirar": "Escolha o produto que sai e o que recebe o valor dele.",
    "sobraria_zero": (
        "O pedido não pode ficar sem produto: só dá para tirar com 2 ou mais produtos."
    ),
    "recebe_fora": "{sku} não está neste pedido: o valor tem de ir para um produto que fica.",
    "recebe_igual": "O valor tem de ir para outro produto, que fica no pedido.",
    "recebe_incluido": (
        "{sku} foi incluído por aqui a 0,01 e não recebe o valor de outro produto. Para trocar "
        "o produto vendido, use o Alterar."
    ),
    "brinde_nao_altera": (
        "{sku} é o brinde da oferta do pedido não pago: ele não é alterado por aqui."
    ),
    "brinde_da_oferta": (
        "{sku} é o brinde da oferta do pedido não pago: ele não sai nem recebe valor por aqui."
    ),
    "desconto_percentual": (
        "O desconto deste pedido está em percentual: não dá para incluir produto sem mudar o "
        "total da venda."
    ),
    "desconto_no_item": (
        "Há desconto na linha do produto: não dá para passar o valor sem mudar o total da venda."
    ),
    "valor_quebrado": (
        "O valor da linha tem fração de centavo: não dá para passar o valor sem mudar o total "
        "da venda."
    ),
    # O PUT valeu, mas o total ou as parcelas não ficaram como o comprador pagou
    # (`valores_mudaram`): a alteração fica gravada e a nota não sai sozinha (`_segurar_a_nota`).
    "valores_mudaram": (
        "{acao}, mas {motivo}. A nota não sai sozinha: confira o pedido antes de emitir a nota."
    ),
    # 17/12/2026, o pedido fake: a lixeira tirou o único produto (o total cai para o frete). No
    # lugar do "confira o pedido": não há nota a emitir (a conta de origem ainda tem o produto).
    "sem_produto": "Produto tirado: o pedido ficou sem produto{detalhe}. Não há nota a emitir.",
}


# 11/12/2026: a nota não segura mais a alteração do produto; a tela só avisa (o `aviso_nota` do
# GET, pelo código de `conferir_nota`). Como as outras frases, sem citar o sistema de pedidos.
AVISOS_DA_NOTA: dict[str | None, str] = {
    "tem_nota": "O pedido já tem nota: a nota emitida continua com o produto de antes.",
    "nota_na_fila": (
        "A nota deste pedido está na fila ou em emissão: ela pode sair com o produto de antes."
    ),
}


def _frase(code: str, sku: str) -> str:
    return TEXTOS[code].format(sku=sku)


def _incerto(evento: str) -> AlteracaoRecusada:
    """O `incerto` do Incluir/Tirar: o mesmo código, a frase com a ação ("incluído"/"tirado")."""
    return AlteracaoRecusada("incerto", TEXTOS.get(f"incerto_{evento}"))


def pode_alterar_produtos(user: User | None) -> bool:
    """Pode o "Alterar", o "Incluir" e a lixeira? 11/12/2026 (Marco): o administrador com o Pedidos
    inteiro e as três equipes de venda (`erp_acesso.altera_produtos_do_pedido`). Antes: o Alterar
    era de quem responde no Atendimento (`troca.pode_escrever`) e o Incluir/Tirar, só do
    administrador."""
    from app.services import erp_acesso

    return erp_acesso.altera_produtos_do_pedido(user)


def libera_incluir_tirar(user: User | None) -> bool:
    """O nome de antes (M-188/M-189): hoje é a mesma régua do "Alterar"."""
    return pode_alterar_produtos(user)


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
    # [{sku, produto_id, descricao, quantidade}] na ordem dos itens (a quantidade soma as linhas do
    # mesmo código).
    itens: list[dict[str, Any]] = field(default_factory=list)

    def item(self, sku: str) -> dict[str, Any] | None:
        alvo = _chave(sku)
        return next((i for i in self.itens if _chave(i["sku"]) == alvo), None)


def _chave(sku: str | None) -> str:
    return (sku or "").strip().lower()


def _agora() -> datetime:
    return datetime.now(UTC)


def nome_de_quem(user: User) -> str:
    """O nome de quem está na sessão, o mesmo do Histórico (sem nome: "—")."""
    return nome_do_usuario(user)


# ── Leitura ───────────────────────────────────────────────────────────────


def _quando(valor: datetime) -> datetime:
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=UTC)
    return valor.astimezone(_BRT)


def alteracao_out(a: PedidoAlteracao) -> dict[str, Any]:
    """O objeto `Alteracao` do contrato: `quando` em Brasília com fuso + `data` e `hora` prontos.

    M-188/M-189: `quantidade`, `valor` (da linha, em reais) e `sku_recebe` (só no produto tirado:
    quem recebeu o valor), para a tela refazer a lista e os totais ao reabrir."""
    q = _quando(a.quando)
    dados = a.dados or {}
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
        "quantidade": dados.get("quantidade"),
        "valor": dados.get("valor"),
        "sku_recebe": dados.get("sku_recebe"),
    }


async def listar(session: AsyncSession, numero: str) -> list[PedidoAlteracao]:
    """As alterações do pedido, da mais nova para a mais velha (`quando DESC, id DESC`). O Tirar
    pendente (`TIPO_PRODUTO_REMOVIDO_PENDENTE`) fica de fora: não é alteração feita."""
    return list(
        (
            await session.execute(
                select(PedidoAlteracao)
                .where(
                    PedidoAlteracao.numero == numero,
                    PedidoAlteracao.tipo != TIPO_PRODUTO_REMOVIDO_PENDENTE,
                )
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
                BlingOrder.item_quantidade,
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
        if not sku:
            continue
        qtd = int(r.item_quantidade or 0)
        ja = p.item(sku)
        if ja is not None:
            ja["quantidade"] += qtd
            continue
        p.itens.append(
            {
                "sku": sku,
                "produto_id": int(r.item_produto_id) if r.item_produto_id else None,
                "descricao": (r.item_descricao or "").strip() or None,
                "quantidade": qtd,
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
    """(code, frase) do porquê NÃO pode alterar agora, ou None. SÓ BANCO. Desde 11/12/2026 só a
    permissão, o pedido que não existe e a troca do Atendimento no meio do caminho."""
    if not pode:
        return "sem_permissao_troca", TEXTOS["sem_permissao_troca"]
    if p is None or p.bling_id is None:
        return "pedido_nao_encontrado", TEXTOS["pedido_nao_encontrado"]
    # 11/12/2026 (Marco): a situação e a nota não seguram mais (ver "EM QUALQUER ETAPA" no topo).
    if await _troca_do_atendimento_aberta(session, p.numero):
        return "troca_em_andamento", TEXTOS["troca_em_andamento"]
    return None


async def consultar(
    session: AsyncSession,
    numero: str,
    *,
    pode: bool,
    pode_incluir_tirar: bool = False,
    ler_estoque: bool = True,
) -> dict[str, Any]:
    """O corpo do GET: `numero`, `pode_alterar`, `motivo`, `alteracoes` (mais nova primeiro) e,
    desde a M-188/M-190, `pode_incluir`, `pode_tirar` e `estoque`. `aviso_nota` (11/12/2026): a
    frase de `AVISOS_DA_NOTA` quando o pedido já tem nota ou ela está na fila (só avisa).

    `estoque` ({código: {"disponivel", "falta"}}) só quando `pode_alterar`: é a ÚNICA leitura de
    fora do GET (o saldo ao vivo, `estoque_do_pedido`). Sem leitura, o código vem com os dois
    None (a tela não mostra estoque nem "Alterar" nele). Fora disso, `estoque` é None."""
    p = await pedido_no_sistema(session, numero)
    motivo = await motivo_de_nao_alterar(session, p, pode=pode)
    pode_alterar = motivo is None
    pode_incluir = pode_alterar and pode_incluir_tirar
    # 11/12/2026: a nota não segura mais a alteração; a tela só avisa que ela não muda junto.
    nota = await conferir_nota(session, numero) if pode_alterar else None
    estoque: dict[str, dict[str, Any]] | None = None
    if pode_alterar and p is not None and ler_estoque:
        estoque = await _estoque_para_a_tela(session, p)
    # A lixeira com 2 ou mais produtos no espelho — ou com um Tirar pendente (o PUT de um
    # `incerto`): o aviso do pedido pode ter deixado o espelho com 1 só, e o clique seguinte é que
    # registra o Tirar que valeu.
    pode_tirar = (
        pode_incluir
        and p is not None
        and (len(p.itens) >= 2 or await tem_tirar_pendente(session, numero))
    )
    # O pedido fake (07/12/2026): o único produto pode sair e o pedido fica sem produto, onde a
    # lixeira grava (`tirar_o_unico_liberado`: no DaVinci desde 17/12/2026). No sistema de pedidos
    # de antes o pedido não fica sem item (levava o fake.fake).
    pode_tirar_o_unico = (
        pode_incluir and p is not None and len(p.itens) == 1 and tirar_o_unico_liberado()
    )
    alteracoes = await listar(session, numero)
    # 17/12/2026: o pedido que a lixeira deixou sem produto da venda (o pedido fake). A tela não
    # refaz a lista pela venda da loja e mostra os totais do espelho (`totais_sem_produto`).
    sem = await totais_sem_produto(session, p, alteracoes)
    return {
        "numero": numero,
        "pode_alterar": pode_alterar,
        "motivo": motivo[1] if motivo else None,
        "aviso_nota": AVISOS_DA_NOTA.get(nota),
        "pode_incluir": pode_incluir,
        "pode_tirar": pode_tirar,
        "pode_tirar_o_unico": pode_tirar_o_unico,
        # 11/12/2026: os códigos que o Incluir pôs pelo DaVinci (a lixeira deles não passa valor).
        "incluidos": await incluidos_no_pedido(session, p.bling_id) if pode_incluir and p else [],
        "estoque": estoque,
        "sem_produto": sem is not None,
        "total_sem_produto": sem["total"] if sem else None,
        "produtos_sem_produto": sem["produtos"] if sem else None,
        "alteracoes": [alteracao_out(a) for a in alteracoes],
    }


async def totais_sem_produto(
    session: AsyncSession, p: PedidoNoSistema | None, alteracoes: Sequence[PedidoAlteracao] = ()
) -> dict[str, float | None] | None:
    """17/12/2026, o pedido fake: o pedido que a lixeira deixou sem produto DA VENDA (a retirada
    sem quem receba em `pedido_ajuste_local`, e no espelho só os itens que o DaVinci pôs, ou
    nenhum). Devolve os totais do espelho — {"produtos", "desconto", "total"} —, os mesmos que o
    Faturamento soma; None quando o pedido ainda tem produto da venda.

    Sem item da venda no espelho, a lista e os totais da venda na loja não valem mais (o produto
    voltou ao estoque): os Produtos são os incluídos por aqui (0,01 cada; nenhum = 0), o desconto
    é o mesmo valor (o Incluir não muda o total) e o total é o que ficou (o frete). Também depois
    de um Incluir no pedido vazio: a tela deixa de mostrar o total da venda na loja. A lixeira do
    único pelo PUT na conta (os pedidos no ERP próprio) não guarda a retirada aqui: vale o espelho
    sem item nenhum depois de um produto tirado."""
    if p is None or p.bling_id is None:
        return None
    vazio_pela_conta = not p.itens and any(a.tipo == TIPO_PRODUTO_REMOVIDO for a in alteracoes)
    if not vazio_pela_conta:
        try:
            async with session.begin_nested():
                ajustes = await pedido_ajustes_locais.do_pedido(session, p.bling_id)
                if pedido_ajustes_locais.esvaziou(ajustes) is None:
                    return None
                locais = await pedido_itens_locais.do_pedido(session, p.bling_id)
        except Exception as e:  # noqa: BLE001 — a tabela ainda não existe (deploy antes da migration)
            logger.info("pedido_alteracao_sem_produto_sem_leitura", err=type(e).__name__)
            return None
        daqui = {pedido_itens_locais.chave(x.item_codigo) for x in locais}
        if any(_chave(i["sku"]) not in daqui for i in p.itens):
            return None  # a venda ainda tem produto (a conta mudou depois)
    produtos, total = (
        await session.execute(
            select(func.max(BlingOrder.totalprodutos), func.max(BlingOrder.total)).where(
                BlingOrder.bling_id == int(p.bling_id)
            )
        )
    ).one()
    produtos = round(float(produtos), 2) if produtos is not None else 0.0
    return {
        "produtos": produtos,
        "desconto": produtos,
        "total": round(float(total), 2) if total is not None else None,
    }


async def _estoque_para_a_tela(session: AsyncSession, p: PedidoNoSistema) -> dict[str, Any]:
    """`estoque_do_pedido` que nunca derruba o GET: sem leitura, os códigos com None."""
    try:
        cliente = await _cliente_bling(session)
        async with session.begin_nested():
            return await estoque_do_pedido(session, p, cliente)
    except Exception as e:  # noqa: BLE001 — 429/timeout/5xx: a tela não mostra estoque
        logger.info("pedido_alteracao_estoque_sem_leitura", numero=p.numero, err=type(e).__name__)
        return {i["sku"]: {"disponivel": None, "falta": None} for i in p.itens}


# ── O estoque de cada produto (M-190) ─────────────────────────────────────


async def _ids_dos_produtos(session: AsyncSession, p: PedidoNoSistema) -> dict[str, int]:
    """código (minúsculo) → id do produto no sistema de pedidos: o do item no espelho; sem ele, o
    do cadastro (`products.bling_product_id`, o ativo primeiro)."""
    out: dict[str, int] = {}
    faltam: list[str] = []
    for i in p.itens:
        if i.get("produto_id"):
            out[_chave(i["sku"])] = int(i["produto_id"])
        else:
            faltam.append(_chave(i["sku"]))
    if faltam:
        linhas = (
            await session.execute(
                select(func.lower(func.btrim(Product.sku)), Product.bling_product_id)
                .where(
                    func.lower(func.btrim(Product.sku)).in_(faltam),
                    Product.bling_product_id.is_not(None),
                )
                .order_by(Product.situacao.is_distinct_from("A"))
            )
        ).all()
        for sku, pid in linhas:
            out.setdefault(sku, int(pid))
    return out


async def _fifo_do_pedido(session: AsyncSession, numero: str) -> tuple[set[str], set[str]]:
    """(códigos em falta, códigos sem leitura) do pedido Em aberto pela conta FIFO do robô da NF
    (`routers/nf._conferir_sem_estoque`, ao vivo, só confere: nada no relógio da dúvida). Falta =
    as duas contas (com o físico e só com o virtual) mandam o pedido para Aguardando Cancelamento,
    ou a dúvida que a regra do prazo mandaria. Códigos em minúsculas."""
    from app.routers import nf as nf_router  # import tardio: o router puxa o resto da NF

    res = await nf_router._conferir_sem_estoque(session, [numero])
    falta = set(res.lote.get(numero, []))
    if numero in res.vencem_83955:
        falta |= set(res.duvidas.get(numero, []))
    return {_chave(s) for s in falta}, {_chave(s) for s in res.adiados.get(numero, [])}


# M-708: "ler a leitura do Estoque de venda" (o padrão de `estoque_do_pedido`); quem já leu passa.
_LER = object()


async def estoque_do_pedido(
    session: AsyncSession,
    p: PedidoNoSistema,
    cliente,
    *,
    situacao: str | None = None,
    skus: Sequence[str] | None = None,
    leitura: Any = _LER,
) -> dict[str, dict[str, Any]]:
    """{código do pedido: {"disponivel": int | None, "falta": bool | None}} — AO VIVO.

    `disponivel`: o `saldoVirtualTotal` do produto como foi vendido (o kit pelo saldo dele), lido
    em `GET /estoques/saldos` (`routers/nf._saldos_bling`, uma chamada a cada 50 produtos).
    `falta` para ESTE pedido: Em aberto (6) pela conta FIFO (`_fifo_do_pedido`); nas outras
    (83955/83962, que não guardam reserva), saldo < quantidade do pedido. Sem leitura do saldo (ou
    a conta FIFO sem leitura do código): os dois None. Erro da conta FIFO SOBE (quem chama
    decide).

    M-708: com o Estoque de venda em Ligado, a mesma conta da trava da NF pelo Estoque
    (`_estoque_pelo_estoque_de_venda`); em Desligado e Observar, isto, letra por letra. `leitura`:
    a do Estoque já lida (`routers/nf._leitura_estoque_venda`), para não ler duas vezes."""
    from app.routers import nf as nf_router

    if leitura is _LER:
        leitura = await nf_router._leitura_estoque_venda()
    if leitura is not None and leitura.ligado:
        return await _estoque_pelo_estoque_de_venda(
            session, p, leitura, situacao=situacao, skus=skus
        )
    alvo = {_chave(s) for s in skus} if skus is not None else None
    itens = [i for i in p.itens if alvo is None or _chave(i["sku"]) in alvo]
    out: dict[str, dict[str, Any]] = {i["sku"]: {"disponivel": None, "falta": None} for i in itens}
    if cliente is None or not itens:
        return out
    pids = await _ids_dos_produtos(session, p)
    lidos = await nf_router._saldos_bling(
        cliente, {pids[_chave(i["sku"])] for i in itens if _chave(i["sku"]) in pids}
    )
    sit = str(situacao if situacao is not None else p.situacao or "").strip()
    em_aberto = sit == str(SITUACAO_EM_ABERTO)
    falta_fifo: set[str] = set()
    sem_leitura: set[str] = set()
    if em_aberto:
        falta_fifo, sem_leitura = await _fifo_do_pedido(session, p.numero)
    for i in itens:
        k = _chave(i["sku"])
        pid = pids.get(k)
        saldo = lidos.get(pid, (None, None))[0] if pid else None
        if saldo is None or k in sem_leitura:
            continue
        if em_aberto:
            falta = k in falta_fifo
        else:
            falta = sit in _SITUACOES_STR and float(saldo) < float(i.get("quantidade") or 1)
        out[i["sku"]] = {"disponivel": math.floor(float(saldo)), "falta": falta}
    return out


async def _estoque_pelo_estoque_de_venda(
    session: AsyncSession,
    p: PedidoNoSistema,
    leitura: Any,
    *,
    situacao: str | None = None,
    skus: Sequence[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """M-708 item 5, Ligado: o `estoque_do_pedido` pela conta da trava da NF no Estoque.

    `disponivel`: o Disponível do NÚMERO do código no Estoque (regra nova, 10/12: a soma de todos
    os registros do número — dg054, dg054.ci, dg054.sp —; o código sem tag acha o número sozinho).
    `falta` para ESTE pedido: nas situações que o Estoque reserva (6, 21 e 83962) pela mesma conta
    da trava da NF, pela RESERVA do Estoque (`routers/nf._conferir_pelo_estoque`, decisão do dono
    de 10/12 13:40): falta = iria para Aguardando Cancelamento, ou está reservado num armazém sem a
    peça com o número tendo em outro (a troca resolve); nas outras (83955), Disponível <
    quantidade. Leitura incompleta, nenhum registro do número no Estoque ou código que espera a
    volta seguinte (o Estoque ainda não reservou, reserva com os itens de antes, troca recente,
    peça que o Estoque não achou): os dois None. Nunca lê o Bling."""
    from app.routers import nf as nf_router

    alvo = {_chave(s) for s in skus} if skus is not None else None
    itens = [i for i in p.itens if alvo is None or _chave(i["sku"]) in alvo]
    out: dict[str, dict[str, Any]] = {i["sku"]: {"disponivel": None, "falta": None} for i in itens}
    if not itens or not leitura.completa:
        return out
    sit = str(situacao if situacao is not None else p.situacao or "").strip()
    reserva = sit in nf_router._SITUACOES_QUE_O_ESTOQUE_RESERVA
    falta_fifo: set[str] = set()
    nao_sei: set[str] = set()
    if reserva:
        res = await nf_router._conferir_pelo_estoque(session, [p.numero], leitura)
        vazio = {_chave(s) for s in res.armazem_vazio.get(p.numero, [])}
        falta_fifo = {_chave(s) for s in res.lote.get(p.numero, [])} | vazio
        nao_sei = {_chave(s) for s in res.adiados.get(p.numero, [])} - vazio
    for i in itens:
        k = _chave(i["sku"])
        disponivel = leitura.disponivel(k)
        if disponivel is None or k in nao_sei:
            continue
        if reserva:
            falta = k in falta_fifo
        else:
            falta = sit in _SITUACOES_STR and disponivel < int(i.get("quantidade") or 1)
        out[i["sku"]] = {"disponivel": int(disponivel), "falta": falta}
    return out


def _sem_acento(texto: Any) -> str:
    """Minúsculas sem acento (a busca da tela: `pvNorm`)."""
    nfd = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(c for c in nfd if not unicodedata.combining(c)).casefold()


async def buscar_com_estoque(
    session: AsyncSession,
    termo: str,
    *,
    quantidade: int = 1,
    sem: Sequence[str] = (),
    maximo: int = BUSCA_MAXIMO,
) -> dict[str, Any]:
    """A busca com saldo (M-190 item 2): produtos ATIVOS (`situacao` 'A') com o texto no nome ou
    no código (sem acento, sem maiúscula) e saldo ≥ `quantidade` (a régua do
    `prioridade_estoque._cobertura` para o item que muda de produto), menos os códigos de `sem`.
    A–Z pelo nome; até `maximo` e o `total` achado.

    O saldo é o `products.stock` (o `saldoVirtualTotal` que o aviso de estoque manda; o kit pelo
    menor dos de dentro — conferido em 30/11: igual em 1.554 de 1.554 kits ativos); é o mesmo
    número do Disponível do ERP. Não chama nada de fora: quem grava confere ao vivo."""
    alvo = _sem_acento(termo).strip()
    if not alvo:
        return {"itens": [], "total": 0}
    fora = {_chave(s) for s in sem}
    linhas = (
        await session.execute(
            select(Product.sku, Product.name, Product.stock).where(
                Product.situacao == "A", Product.stock >= max(1, int(quantidade))
            )
        )
    ).all()
    achados: dict[str, dict[str, Any]] = {}
    for sku, nome, stock in linhas:
        k = _chave(sku)
        if not k or k in fora or k in achados:
            continue
        if alvo in _sem_acento(nome) or alvo in _sem_acento(sku):
            achados[k] = {
                "sku": str(sku).strip(),
                "nome": (nome or "").strip() or str(sku).strip(),
                "disponivel": int(stock),
            }
    lista = sorted(achados.values(), key=lambda x: (_sem_acento(x["nome"]), _sem_acento(x["sku"])))
    return {"itens": lista[:maximo], "total": len(lista)}


# ── O Incluir pelo DaVinci (11/12/2026) ───────────────────────────────────
#
# O Marco, com o pedido 313791 na tela: "não tá dando pra add produto … tá aparecendo .pi também
# ao invés de só o código; tem que adicionar e entrar se tiver no estoque, e esse tem 20 em pi".
# O Incluir gravava o pedido na conta de origem, que recusava pelo saldo DELA ("Não é possível
# integrar o estoque…"): desde 10/12 o estoque é o do Estoque do DaVinci e o código do item chega
# sem o armazém. Agora, como o brinde do Atendimento (`brinde._adicionar_no_davinci`): o item fica
# em `pedido_item_local` com o NÚMERO do produto (dg1016+a001), o espelho do pedido o leva e a
# reserva do Estoque escolhe o armazém (`erp_local/reserva_pedidos.seguir_principal`). Nada é
# escrito na conta de origem.

# A `origem` do item em `pedido_item_local` (o brinde é "atendimento_brinde").
ORIGEM_LOCAL_INCLUIR = "pedidos_incluir"
PINO_DO_INCLUIDO = "Aprovado"


def _incluir_pelo_bling() -> bool:
    """A chave de reserva: True = o PUT no pedido da conta de origem, como até 11/12/2026."""
    return bool(get_settings().pedidos_incluir_pelo_bling)


async def _ler_estoque() -> saldo_lojas_erp.Leitura:
    """A leitura do Estoque do DaVinci (o ERP), fresca. À parte para os testes."""
    return await saldo_lojas_erp.ler_saldos()


async def _estoque_para_incluir() -> saldo_lojas_erp.Leitura:
    """A leitura inteira do Estoque, ou `indisponivel` (nada decide com leitura pela metade)."""
    try:
        leitura = await _ler_estoque()
    except Exception as e:  # noqa: BLE001 — o Estoque não respondeu: não sei
        logger.info("pedido_alteracao_estoque_sem_leitura", err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    if not leitura.completa:
        raise AlteracaoRecusada("indisponivel")
    return leitura


def _ativo(situacao: Any) -> bool:
    return str(situacao or "A").strip().upper() == "A"


async def _cadastro_do_numero(
    session: AsyncSession, numero: str, tags: tuple[str, ...]
) -> list[Any]:
    """Os registros do cadastro com este número (um por armazém: dg1016.pi+a001.pi, …): o ativo
    primeiro, depois pelo código — o nome sai sempre do mesmo registro."""
    primeira = numero.split("+")[0]
    if not primeira:
        return []
    linhas = (
        await session.execute(
            select(Product.sku, Product.name, Product.stock, Product.situacao).where(
                func.lower(func.btrim(Product.sku)).startswith(primeira, autoescape=True)
            )
        )
    ).all()
    achados = [r for r in linhas if saldo_lojas_erp.numero_do_codigo(r.sku, tags) == numero]
    achados.sort(key=lambda r: (not _ativo(r.situacao), _chave(r.sku)))
    return achados


def saldo_do_numero(
    leitura: saldo_lojas_erp.Leitura, numero: str, cadastro: Sequence[Any]
) -> tuple[bool, int, int]:
    """(o número tem registro ativo, o maior Disponível num armazém, a soma do que há). PURA.

    O item entra num armazém só (a reserva do Estoque escolhe qual): serve quando ALGUM registro
    ativo do número tem o Disponível pedido; a soma é o que a tela mostra. Com o Estoque de venda
    em Desligado o Estoque não manda saldo nenhum: vale o cadastro (`products.stock`)."""
    if leitura.codigos:
        saldos = [int(c.disponivel) for c in leitura.do_numero(numero) if c.ativo]
    else:
        saldos = [int(r.stock or 0) for r in cadastro if _ativo(r.situacao)]
    if not saldos:
        return False, 0, 0
    return True, max(saldos), sum(s for s in saldos if s > 0)


def _nome_do_numero(cadastro: Sequence[Any]) -> str | None:
    return next(((r.name or "").strip() for r in cadastro if (r.name or "").strip()), None)


# 17/12/2026: o código que só o Estoque do DaVinci tem. O ERP abre um registro novo do produto num
# armazém (dg053.pi, dg054.pi, dg087.pi das devoluções de 17/12; os kits dg053.pi+a001.pi…) ou um
# número inteiro (uwp001m1.110/.220/.pct/.ro) sem ganhar linha em `products` (a cópia do Bling).
# A busca montava os produtos só pela cópia: digitar "dg053.pi" não achava nada, o número que só o
# ERP tem nunca aparecia e o número com todos os registros inativos na cópia sumia mesmo com saldo
# no ERP. Agora os códigos ATIVOS da leitura do Estoque que a cópia (ativa) não tem entram no
# número deles (`CodigoVenda.numero`): a busca casa o texto também com eles. O saldo já era o do
# Estoque (`saldo_do_numero`). Nada é gravado na cópia nem na conta de origem. Os números da cópia
# saem como antes (o mesmo código, nome e saldo); Estoque de venda Desligado = nenhum código do
# ERP (a busca de sempre).


def grupos_da_busca(
    linhas: Sequence[Any], leitura: saldo_lojas_erp.Leitura, fora: set[str]
) -> tuple[dict[str, list[Any]], dict[str, list[str]]]:
    """(os registros ATIVOS da cópia por número, como sempre; os códigos ATIVOS do Estoque que a
    cópia ativa não tem, por número, em ordem). Os números de `fora` (os do pedido) não entram.
    PURA."""
    tags = leitura.tags
    grupos: dict[str, list[Any]] = {}
    na_copia: set[str] = set()
    for r in linhas:
        na_copia.add(_chave(r.sku))
        n = saldo_lojas_erp.numero_do_codigo(r.sku, tags)
        if n and n not in fora:
            grupos.setdefault(n, []).append(r)
    so_no_estoque: dict[str, list[str]] = {}
    for c in leitura.codigos.values():  # vazio com o Estoque de venda Desligado
        codigo, n = _chave(c.sku), _chave(c.numero)
        if c.ativo and codigo and n and codigo not in na_copia and n not in fora:
            so_no_estoque.setdefault(n, []).append(codigo)
    for codigos in so_no_estoque.values():
        codigos.sort()
    return grupos, so_no_estoque


async def _nomes_no_estoque(codigos: Sequence[str]) -> dict[str, dict]:
    """O nome dos códigos no Estoque (`pedidos_estoque_catalogo.por_sku`). À parte para os
    testes."""
    from app.services import pedidos_estoque_catalogo  # import tardio: puxa o Estoque inteiro

    return await pedidos_estoque_catalogo.por_sku(codigos)


async def _nomes_sem_registro_ativo(
    session: AsyncSession, codigos: Mapping[str, Sequence[str]], tags: tuple[str, ...]
) -> dict[str, str]:
    """{número: nome} dos números sem registro ativo na cópia: o da cópia do número (inativo ou
    excluído; a mesma ordem de `_cadastro_do_numero`), senão o do Estoque. Uma consulta à cópia e
    uma leitura do Estoque (só dos que ainda não têm nome); o Estoque fora deixa o número sem nome
    (quem chama mostra o código), sem erro."""
    primeiras = sorted({n.split("+")[0] for n in codigos if n.split("+")[0]})
    chave_sql = func.lower(func.btrim(Product.sku))
    linhas: Sequence[Any] = ()
    if primeiras:
        linhas = (
            await session.execute(
                select(Product.sku, Product.name, Product.situacao).where(
                    or_(*(chave_sql.startswith(p, autoescape=True) for p in primeiras))
                )
            )
        ).all()
    da_copia: dict[str, list[Any]] = {}
    for r in linhas:
        n = saldo_lojas_erp.numero_do_codigo(r.sku, tags)
        if n in codigos:
            da_copia.setdefault(n, []).append(r)
    nomes: dict[str, str] = {}
    for n, registros in da_copia.items():
        registros.sort(key=lambda r: (not _ativo(r.situacao), _chave(r.sku)))
        if nome := _nome_do_numero(registros):
            nomes[n] = nome
    faltam = sorted({c for n, cs in codigos.items() if n not in nomes for c in cs})
    if not faltam:
        return nomes
    try:
        lidos = await _nomes_no_estoque(faltam)
    except Exception as e:  # noqa: BLE001 — o Estoque não respondeu: o código no lugar do nome
        logger.info("pedido_alteracao_busca_nome_sem_leitura", err=type(e).__name__)
        return nomes
    for n, cs in codigos.items():
        if n in nomes:
            continue
        if nome := _nome_lido(lidos, cs):
            nomes[n] = nome
    return nomes


def _nome_lido(lidos: Mapping[str, Any], codigos: Sequence[str]) -> str | None:
    """O primeiro nome preenchido destes códigos na leitura do Estoque (`_nomes_no_estoque`).
    PURA."""
    return next(
        (
            p["nome"].strip()
            for c in codigos
            if isinstance((p := lidos.get(c)), dict)
            and isinstance(p.get("nome"), str)
            and p["nome"].strip()
        ),
        None,
    )


async def _nome_para_gravar(
    leitura: saldo_lojas_erp.Leitura, numero: str, cadastro: Sequence[Any]
) -> str | None:
    """O nome do produto que o Alterar e o Incluir gravam: o mesmo que a busca mostrou.

    18/12/2026 (a revisão): a busca oferece o número que só o Estoque tem com o nome do Estoque,
    mas o Alterar tirava o nome só da cópia; vinha None, a troca guardada ficava sem descrição
    (`pedido_ajustes_locais._trocar` só troca a descrição que vem) e o espelho seguia com o código
    novo e o nome do produto que SAIU. Agora: o nome da cópia do número (`_cadastro_do_numero`,
    como sempre); sem registro ATIVO na cópia e sem nome nela, o do Estoque (os códigos ativos do
    número, como `_nomes_sem_registro_ativo`). None = não sei: quem chama grava o código. O
    número com registro ativo na cópia sai como hoje (o Estoque nem é lido); com o Estoque de
    venda Desligado não há código do Estoque para ler; o Estoque fora para o nome não é erro."""
    if nome := _nome_do_numero(cadastro):
        return nome
    if any(_ativo(r.situacao) for r in cadastro):
        return None
    codigos = sorted({_chave(c.sku) for c in leitura.do_numero(numero) if c.ativo} - {""})
    if not codigos:
        return None
    try:
        lidos = await _nomes_no_estoque(codigos)
    except Exception as e:  # noqa: BLE001 — o Estoque não respondeu: o código no lugar do nome
        logger.info("pedido_alteracao_nome_sem_leitura", numero=numero, err=type(e).__name__)
        return None
    return _nome_lido(lidos, codigos)


async def buscar_pelo_numero(
    session: AsyncSession,
    termo: str,
    *,
    quantidade: int = 1,
    sem: Sequence[str] = (),
    maximo: int = BUSCA_MAXIMO,
) -> dict[str, Any]:
    """A busca do Incluir: UM resultado por produto, com o código sem o armazém (dg1016+a001) e o
    saldo do Estoque do DaVinci. Acha pelo nome, pelo número ou pelo código de qualquer armazém,
    sem acento e sem maiúscula; só entra o que tem o Disponível pedido em algum armazém. Primeiro o
    código igual ao digitado, depois os que começam por ele, depois A–Z pelo nome; até `maximo` e o
    `total` achado. Estoque sem leitura = `indisponivel`.

    17/12/2026: também os códigos ativos que só o Estoque tem (`grupos_da_busca`): acham pelo
    código; o nome é o da cópia do número, senão o do Estoque, senão o próprio código."""
    alvo = _sem_acento(termo).strip()
    if not alvo:
        return {"itens": [], "total": 0}
    leitura = await _estoque_para_incluir()
    tags = leitura.tags
    fora = {saldo_lojas_erp.numero_do_codigo(s, tags) for s in sem}
    linhas = (
        await session.execute(
            select(Product.sku, Product.name, Product.stock, Product.situacao).where(
                Product.situacao == "A"
            )
        )
    ).all()
    grupos, so_no_estoque = grupos_da_busca(linhas, leitura, fora)
    minimo = max(1, int(quantidade))
    achados: list[dict[str, Any]] = []
    sem_nome: dict[str, list[str]] = {}
    for n in [*grupos, *(x for x in so_no_estoque if x not in grupos)]:
        registros = grupos.get(n, [])
        codigos = so_no_estoque.get(n, [])
        if (
            alvo not in _sem_acento(n)
            and not any(
                alvo in _sem_acento(r.name) or alvo in _sem_acento(r.sku) for r in registros
            )
            and not any(alvo in _sem_acento(c) for c in codigos)
        ):
            continue
        registros.sort(key=lambda r: _chave(r.sku))
        tem, melhor, soma = saldo_do_numero(leitura, n, registros)
        if not tem or melhor < minimo:
            continue
        if not registros:
            sem_nome[n] = codigos
        achados.append({"sku": n, "nome": _nome_do_numero(registros) or n, "disponivel": soma})
    if sem_nome:
        nomes = await _nomes_sem_registro_ativo(session, sem_nome, tags)
        for x in achados:
            if x["sku"] in nomes:
                x["nome"] = nomes[x["sku"]]
    # 17/12/2026 (Eduardo: "não está aparecendo o código da mochila sozinho, o bp003"): A–Z pelo
    # nome punha os 145 kits com o bp003 ("Kit Malas…") antes da "Mochila" e ela caía fora dos 8.
    # Primeiro o produto com o código igual ao digitado, depois os que começam por ele, depois o
    # resto A–Z pelo nome. O código digitado com o armazém (bp003.pi, dg053.pi) vale pelo número.
    numero_do_alvo = saldo_lojas_erp.numero_do_codigo(alvo, tags)
    achados.sort(
        key=lambda x: (
            _ordem_do_codigo(x["sku"], alvo, numero_do_alvo),
            _sem_acento(x["nome"]),
            x["sku"],
        )
    )
    return {"itens": achados[:maximo], "total": len(achados)}


def _ordem_do_codigo(numero: str, alvo: str, numero_do_alvo: str = "") -> int:
    """0 = o código é o digitado (ou o número dele, sem o armazém); 1 = começa por ele; 2 = o resto
    (achado no nome ou no meio)."""
    codigo = _sem_acento(numero).strip()
    base = numero_do_alvo or alvo
    if codigo in (alvo, base):
        return 0
    return 1 if codigo.startswith(alvo) or codigo.startswith(base) else 2


async def incluidos_no_pedido(session: AsyncSession, bling_id: int | None) -> list[str]:
    """Os códigos que o Incluir pôs neste pedido pelo DaVinci (a lixeira deles tira daqui)."""
    try:
        async with session.begin_nested():
            locais = await pedido_itens_locais.do_pedido_por_origem(
                session, bling_id, ORIGEM_LOCAL_INCLUIR
            )
    except Exception as e:  # noqa: BLE001 — a tabela ainda não existe (deploy antes da migration)
        logger.info("pedido_alteracao_incluidos_sem_leitura", err=type(e).__name__)
        return []
    return [x.item_codigo for x in locais]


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
    # 11/12/2026 (Marco): como no pedido que entra, vale o Custo do Estoque › Produtos quando
    # ele resolve o código (services/custo_do_estoque); senão o do Bling, acima.
    do_estoque = (await custo_do_estoque.custos_dos_codigos(session, {sku_novo})).get(sku_novo)
    if do_estoque is not None:
        custo = do_estoque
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


async def _conferir_estoque_da_troca(
    session: AsyncSession,
    cliente,
    p: PedidoNoSistema,
    item: Mapping[str, Any],
    prod: Mapping[str, Any],
    *,
    numero: str,
) -> None:
    """Logo depois de ler o produto novo ao vivo: o novo com saldo (`stock` do
    `find_active_product_by_sku`) ≥ a quantidade do item. Sem leitura = `indisponivel`.

    11/12/2026 (Marco, "em qualquer etapa sem travas"): saiu a outra metade da M-190 item 3, a
    que só trocava o produto que estava SEM estoque para o pedido (`ja_tem_estoque`).

    M-708 item 5: com o Estoque de venda em Ligado, o saldo do novo é o Disponível do NÚMERO dele no
    Estoque (a soma dos registros; nenhum registro do número: sem estoque); leitura incompleta =
    `indisponivel`. Desligado e Observar: o `stock` lido ao vivo."""
    from app.routers import nf as nf_router

    sku_novo = str(prod.get("sku") or "").strip()
    quantidade = max(1, int(item.get("quantidade") or 1))
    leitura = await nf_router._leitura_estoque_venda()
    if leitura is not None and leitura.ligado:
        if not leitura.completa:
            raise AlteracaoRecusada("indisponivel")
        disponivel = leitura.disponivel(_chave(sku_novo))
        tem = disponivel is not None and disponivel >= quantidade
    else:
        saldo = prod.get("stock")
        try:
            tem = saldo is not None and float(saldo) >= quantidade
        except (TypeError, ValueError):
            tem = False
    if not tem:
        raise AlteracaoRecusada("sem_estoque", _frase("sem_estoque", sku_novo))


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
    # 11/12/2026: o Alterar grava só no DaVinci (a conta de origem recusa o código sem o armazém).
    if not _incluir_pelo_bling():
        return await _trocar_pelo_davinci(
            session,
            numero=numero,
            antes=antes,
            depois=depois,
            idem_key=idem_key,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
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
    # M-190 item 3: ao vivo, o novo tem saldo para a quantidade do pedido; senão nada é gravado.
    await _conferir_estoque_da_troca(session, cliente, p, item, prod, numero=numero)
    try:
        order = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.info("pedido_alteracao_pedido_sem_leitura", numero=numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    order = order if isinstance(order, dict) else {}
    sit = troca._id_situacao(order)
    viva = _linha_viva(order, antes)
    if viva is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    codigo_antigo = str(viva.get("codigo") or antes).strip()
    sku_novo = str(prod.get("sku") or depois).strip()
    nome_novo = await _nome_no_cadastro(session, sku_novo) or (prod.get("name") or None)
    nome_antigo = (
        await _nome_no_cadastro(session, codigo_antigo)
        or (str(viva.get("descricao") or "").strip() or None)
        or item.get("descricao")
    )

    # 5. (Saiu em 11/12/2026: a nota e a fila não seguram mais a alteração.)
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
    # O retrato da Margem com o custo do produto novo, como no Alterar pelo DaVinci (M-889).
    await _depois_da_retirada(session, numero)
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


# ── Incluir (M-188) e tirar (M-189) ───────────────────────────────────────


def _dec(valor: Any) -> Decimal | None:
    """Decimal exato do número que o pedido traz (sem arredondar). None se não for número."""
    if valor is None or valor == "":
        return None
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return None


def _reais(valor: Decimal) -> str:
    """1234.5 → "1.234,50" (o formato da tela). PURA."""
    texto = f"{valor.quantize(Decimal('0.01')):,.2f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _itens(pedido: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [it for it in (pedido.get("itens") or []) if isinstance(it, Mapping)]


def _assinatura(it: Mapping[str, Any]) -> tuple:
    """O que não pode mudar numa linha que fica: id, código, quantidade, valor e desconto."""
    return (
        str(it.get("id") or ""),
        _chave(str(it.get("codigo") or "")),
        _dec(it.get("quantidade")),
        _dec(it.get("valor")),
        _dec(it.get("desconto")) or Decimal(0),
    )


def _soma_dos_itens(itens: Sequence[Mapping[str, Any]]) -> Decimal | None:
    soma = Decimal(0)
    for it in itens:
        q, v = _dec(it.get("quantidade")), _dec(it.get("valor"))
        if q is None or v is None:
            return None
        soma += q * v
    return soma


def _desconto_em_reais(pedido: Mapping[str, Any]) -> Decimal | None:
    """O desconto do pedido em reais; None se for percentual (≠ 0) ou ilegível."""
    d = pedido.get("desconto")
    if not isinstance(d, Mapping):
        return Decimal(0) if d in (None, "", 0) else _dec(d)
    valor = _dec(d.get("valor") or 0)
    if valor is None:
        return None
    unidade = str(d.get("unidade") or "REAL").strip().upper()
    if unidade != "REAL" and valor != 0:
        return None
    return valor


def _desconto_como_veio(pedido: Mapping[str, Any]) -> tuple[Decimal, str] | None:
    """O desconto do pedido como veio (valor e unidade, sem converter), para comparar o corpo do
    PUT com o pedido; None se ilegível. PURA."""
    d = pedido.get("desconto")
    if not isinstance(d, Mapping):
        valor = Decimal(0) if d in (None, "") else _dec(d)
        return None if valor is None else (valor, "REAL")
    valor = _dec(d.get("valor") or 0)
    if valor is None:
        return None
    return valor, str(d.get("unidade") or "REAL").strip().upper()


def _parcelas(pedido: Mapping[str, Any]) -> list[tuple]:
    return [
        (_dec(p.get("valor")), str(p.get("dataVencimento") or ""))
        for p in (pedido.get("parcelas") or [])
        if isinstance(p, Mapping)
    ]


def _resto_igual(order: Mapping[str, Any], body: Mapping[str, Any]) -> bool:
    """Situação, Observações, frete, outras despesas e parcelas iguais (o total pago não muda).
    PURA."""
    if troca._id_situacao(order) != troca._id_situacao(body):
        return False
    if str(order.get("observacoes") or "") != str(body.get("observacoes") or ""):
        return False
    if _dec(_frete(order)) != _dec(_frete(body)):
        return False
    if "outrasDespesas" in order and _dec(order.get("outrasDespesas")) != _dec(
        body.get("outrasDespesas")
    ):
        return False
    return _parcelas(order) == _parcelas(body)


def _corpo_base(order: Mapping[str, Any]) -> dict[str, Any]:
    """O pedido do GET pronto para o PUT (`build_observacoes_put_body`), com as Observações como
    estão: só os itens e o desconto mudam."""
    obs = order.get("observacoes")
    return build_observacoes_put_body(dict(order), obs if obs is not None else "")


def corpo_para_incluir(
    order: Mapping[str, Any], *, sku: str, produto: Mapping[str, Any], nome: str | None
) -> dict[str, Any]:
    """M-188 item 7, no molde do `brinde.corpo_do_put`: o corpo do ÚLTIMO GET + a linha nova SEM
    `id` (Qtd 1, 0,01) no fim e o desconto do pedido +0,01 (`brinde.compensar_desconto`). Desconto
    em percentual: recusa. PURA."""
    body = _corpo_base(order)
    bruto = produto.get("raw") if isinstance(produto.get("raw"), Mapping) else {}
    body["itens"] = [
        *(body.get("itens") or []),
        {
            "codigo": sku,
            "descricao": nome or produto.get("name") or sku,
            "unidade": bruto.get("unidade") or "UN",
            "quantidade": 1,
            "valor": float(VALOR_INCLUIDO),
            "produto": {"id": int(produto["id"])},
        },
    ]
    atual = body.get("desconto") if isinstance(body.get("desconto"), Mapping) else {}
    desconto = _desconto_em_reais(order)
    if desconto is None:
        raise AlteracaoRecusada("desconto_percentual")
    novo = (desconto + VALOR_INCLUIDO).quantize(Decimal("0.01"))
    body["desconto"] = {**atual, "valor": float(novo), "unidade": "REAL"}
    return body


def corpo_so_inclui(order: Mapping[str, Any], body: Mapping[str, Any], sku: str) -> bool:
    """No molde do `corpo_mantem_o_pedido`: o PUT do Incluir só põe a linha nova no fim (sem
    `id`, o código pedido, Qtd 1, 0,01) e sobe o desconto o mesmo 0,01. As linhas de antes
    iguais (id, código, quantidade, valor, desconto, na ordem), a situação, o frete, as outras
    despesas e as parcelas iguais: o total recalculado é o mesmo. PURA."""
    antes, depois = _itens(order), _itens(body)
    if len(depois) != len(antes) + 1 or not _resto_igual(order, body):
        return False
    if [_assinatura(i) for i in antes] != [_assinatura(i) for i in depois[:-1]]:
        return False
    nova = depois[-1]
    if nova.get("id") or _chave(str(nova.get("codigo") or "")) != _chave(sku):
        return False
    if _dec(nova.get("quantidade")) != 1 or _dec(nova.get("valor")) != VALOR_INCLUIDO:
        return False
    if _dec(nova.get("desconto")) not in (None, Decimal(0)):
        return False
    d_antes, d_depois = _desconto_em_reais(order), _desconto_em_reais(body)
    s_antes, s_depois = _soma_dos_itens(antes), _soma_dos_itens(depois)
    if None in (d_antes, d_depois, s_antes, s_depois):
        return False
    return d_depois - d_antes == VALOR_INCLUIDO == s_depois - s_antes


@dataclass
class Retirada:
    """O que o corpo do Tirar fez (para o espelho e a linha da alteração)."""

    codigo: str  # o código tirado, como está no pedido
    quantidade: int  # todas as unidades tiradas
    valor: Decimal  # o valor das linhas tiradas (soma de quantidade × valor)
    codigo_recebe: str
    id_recebe: Any
    quantidade_recebe: int  # a quantidade do que recebe (não muda no total)
    unitario: Decimal  # o novo preço unitário do que recebe (a linha com o id)
    # A divisão que não fecha no centavo (Qtd > 1): `quantidade_extra` unidades a
    # `unitario + 0,01` numa linha nova do mesmo produto, no fim (sem id); a linha com o id fica com
    # `quantidade_recebe - quantidade_extra` unidades a `unitario`. 0 = sem linha nova.
    quantidade_extra: int = 0
    nome: str | None = None
    produto_id: int | None = None


def _inteiro(valor: Any) -> int | None:
    d = _dec(valor)
    if d is None or d != d.to_integral_value() or d < 1:
        return None
    return int(d)


def corpo_para_tirar(
    order: Mapping[str, Any], *, sku: str, sku_recebe: str
) -> tuple[dict[str, Any], Retirada]:
    """M-189 item 6: o corpo do ÚLTIMO GET SEM a linha inteira do `sku` (todas as linhas e
    unidades) e com o valor dela somado ao do `sku_recebe` — a PRIMEIRA linha dele, que mantém o
    `id`: preço unitário = (valor total dela + valor tirado) ÷ quantidade dela. Desconto, frete,
    parcelas e situação iguais.

    A DIVISÃO QUE NÃO FECHA NO CENTAVO (Qtd > 1): o novo total T da linha, em centavos, dividido
    pela quantidade q dá u centavos e sobra r (1 ≤ r < q). A linha com o id fica com q − r
    unidades a u e uma linha NOVA do mesmo produto (sem id, no fim) leva as r unidades a u + 0,01:
    (q − r)·u + r·(u + 0,01) = T exato — o total da venda e o desconto não mudam, a quantidade do
    produto é a mesma e os preços diferem em 1 centavo. Ex.: Qtd 3 a 100,00 recebendo 100,01 →
    1 × 133,33 + 2 × 133,34 = 400,01. PURA."""
    body = _corpo_base(order)
    itens = [dict(it) for it in (body.get("itens") or []) if isinstance(it, Mapping)]
    saem = [it for it in itens if _chave(str(it.get("codigo") or "")) == _chave(sku)]
    ficam = [it for it in itens if _chave(str(it.get("codigo") or "")) != _chave(sku)]
    if not saem:
        raise AlteracaoRecusada("item_nao_encontrado")
    if not ficam:
        raise AlteracaoRecusada("sobraria_zero")
    if _chave(sku_recebe) == _chave(sku):
        raise AlteracaoRecusada("recebe_igual")
    recebe = next(
        (it for it in ficam if _chave(str(it.get("codigo") or "")) == _chave(sku_recebe)), None
    )
    if recebe is None:
        raise AlteracaoRecusada("recebe_fora", _frase("recebe_fora", sku_recebe))
    if any((_dec(it.get("desconto")) or Decimal(0)) != 0 for it in [*saem, recebe]):
        raise AlteracaoRecusada("desconto_no_item")
    tirado = _soma_dos_itens(saem)
    q = _inteiro(recebe.get("quantidade"))
    v = _dec(recebe.get("valor"))
    q_saem = [_inteiro(it.get("quantidade")) for it in saem]
    if tirado is None or q is None or v is None or None in q_saem:
        raise AlteracaoRecusada("indisponivel")
    novo_total = q * v + tirado
    centavos = novo_total * 100
    if centavos != centavos.to_integral_value() or tirado != tirado.quantize(Decimal("0.01")):
        raise AlteracaoRecusada("valor_quebrado")
    u, r = divmod(int(centavos), q)
    unitario = (Decimal(u) / 100).quantize(Decimal("0.01"))
    recebe["valor"] = float(unitario)
    extra: dict[str, Any] | None = None
    if r:
        recebe["quantidade"] = q - r
        extra = {k: val for k, val in recebe.items() if k != "id"}
        extra["quantidade"] = r
        extra["valor"] = float(unitario + Decimal("0.01"))
    body["itens"] = [*ficam, *([extra] if extra else [])]
    produto = recebe.get("produto") if isinstance(recebe.get("produto"), Mapping) else {}
    return body, Retirada(
        codigo=str(saem[0].get("codigo") or sku).strip(),
        quantidade=sum(q_saem),
        valor=tirado.quantize(Decimal("0.01")),
        codigo_recebe=str(recebe.get("codigo") or sku_recebe).strip(),
        id_recebe=recebe.get("id"),
        quantidade_recebe=q,
        unitario=unitario,
        quantidade_extra=r,
        nome=(str(saem[0].get("descricao") or "").strip() or None),
        produto_id=int(produto["id"]) if produto.get("id") else None,
    )


def corpo_so_tira(
    order: Mapping[str, Any], body: Mapping[str, Any], sku: str, sku_recebe: str
) -> bool:
    """No molde do `corpo_mantem_o_pedido`: o PUT do Tirar só tira as linhas do `sku` e muda a
    linha do `sku_recebe` (a 1ª, pelo id): a quantidade dele continua a mesma (na linha com o id e,
    na divisão em centavos, numa linha nova do mesmo código no fim) e o valor total dele sobe
    exatamente o valor tirado. As outras linhas iguais e na mesma ordem; o desconto, a situação,
    o frete, as outras despesas e as parcelas iguais; a soma dos itens igual (o total recalculado
    é o mesmo). PURA."""
    if not _resto_igual(order, body):
        return False
    # O desconto igual ao que veio (o mesmo valor e a mesma unidade): em reais OU em percentual —
    # tirar não muda a soma dos itens, então o desconto percentual e o total também não mudam.
    desconto = _desconto_como_veio(order)
    if desconto is None or desconto != _desconto_como_veio(body):
        return False
    antes, depois = _itens(order), _itens(body)
    saem = [i for i in antes if _chave(str(i.get("codigo") or "")) == _chave(sku)]
    ficam = [i for i in antes if _chave(str(i.get("codigo") or "")) != _chave(sku)]
    if not saem or not ficam:
        return False
    if any(_chave(str(i.get("codigo") or "")) == _chave(sku) for i in depois):
        return False
    recebe = next(
        (i for i in ficam if _chave(str(i.get("codigo") or "")) == _chave(sku_recebe)), None
    )
    if recebe is None or not recebe.get("id"):
        return False
    extra = depois[len(ficam) :]
    if len(extra) > 1 or len(depois) < len(ficam):
        return False
    if extra and (
        extra[0].get("id") or _chave(str(extra[0].get("codigo") or "")) != _chave(sku_recebe)
    ):
        return False
    for a, d in zip(ficam, depois[: len(ficam)], strict=True):
        if a is recebe:
            if str(d.get("id") or "") != str(a.get("id")) or _chave(
                str(d.get("codigo") or "")
            ) != _chave(sku_recebe):
                return False
            continue
        if _assinatura(a) != _assinatura(d):
            return False
    linhas_recebe = [depois[ficam.index(recebe)], *extra]
    q_antes, q_depois = (
        _dec(recebe.get("quantidade")),
        sum((_dec(i.get("quantidade")) or Decimal(0)) for i in linhas_recebe),
    )
    v_antes, v_depois = _soma_dos_itens([recebe]), _soma_dos_itens(linhas_recebe)
    tirado, s_antes, s_depois = (
        _soma_dos_itens(saem),
        _soma_dos_itens(antes),
        _soma_dos_itens(depois),
    )
    if None in (q_antes, v_antes, v_depois, tirado, s_antes, s_depois):
        return False
    return q_antes == q_depois and v_depois - v_antes == tirado and s_antes == s_depois


def tirar_o_unico_liberado() -> bool:
    """Tirar o ÚNICO produto do pedido (o pedido fake): vale onde a lixeira grava e o pedido pode
    ficar sem produto. Desde 11/12/2026 a lixeira grava só no DaVinci (`_incluir_pelo_bling()`
    False, o de fábrica): o pedido fica sem produto aqui e a conta de origem só é lida. Com a
    chave de reserva ligada (o PUT no pedido da conta), só com os pedidos no ERP próprio
    (`bling_e_o_erp`): o sistema de pedidos de antes não guarda pedido sem item.

    17/12/2026 (Eduardo: "quando fosse pedido fake, a gente deixava o codigo de dentro do pedido
    sem nada ... ele sai e fica zerado no pedido porque e fake e volta para o estoque normal"):
    antes dependia só do `bling_e_o_erp` (BLING_API_BASE), vazio em produção, e a lixeira do
    último produto nunca aparecia."""
    return not _incluir_pelo_bling() or bling_e_o_erp()


def corpo_para_tirar_o_unico(
    order: Mapping[str, Any], *, sku: str
) -> tuple[dict[str, Any], Retirada]:
    """O pedido fake (Marco, 07/12/2026: "no Bling tem que incluir pra aceitar o fake; como aqui
    é o nosso vamos poder retirar o produto"): o corpo do ÚLTIMO GET sem produto nenhum e com o
    desconto zerado (não há de onde descontar). Só quando o `sku` é o único produto do pedido;
    ninguém recebe o valor: o total da venda cai para o frete. Situação, Observações, frete e
    parcelas como vieram. PURA."""
    body = _corpo_base(order)
    itens = [dict(it) for it in (body.get("itens") or []) if isinstance(it, Mapping)]
    saem = [it for it in itens if _chave(str(it.get("codigo") or "")) == _chave(sku)]
    if not saem:
        raise AlteracaoRecusada("item_nao_encontrado")
    if len(saem) != len(itens):
        raise AlteracaoRecusada("campos_vazios_tirar", status=422)
    tirado = _soma_dos_itens(saem)
    q_saem = [_inteiro(it.get("quantidade")) for it in saem]
    if tirado is None or None in q_saem:
        raise AlteracaoRecusada("indisponivel")
    body["itens"] = []
    body["desconto"] = {"valor": 0, "unidade": "REAL"}
    return body, Retirada(
        codigo=str(saem[0].get("codigo") or sku).strip(),
        quantidade=sum(q_saem),
        valor=tirado.quantize(Decimal("0.01")),
        codigo_recebe="",
        id_recebe=None,
        quantidade_recebe=0,
        unitario=Decimal(0),
        nome=(str(saem[0].get("descricao") or "").strip() or None),
    )


def corpo_so_tira_o_unico(order: Mapping[str, Any], body: Mapping[str, Any], sku: str) -> bool:
    """No molde do `corpo_so_tira`: o pedido só tinha o `sku`, o corpo vai sem item nenhum e com
    o desconto zerado; a situação, as Observações, o frete, as outras despesas e as parcelas
    iguais. PURA."""
    if not _resto_igual(order, body):
        return False
    antes = _itens(order)
    if not antes or any(_chave(str(i.get("codigo") or "")) != _chave(sku) for i in antes):
        return False
    return body.get("itens") == [] and _desconto_em_reais(body) == 0


def retirada_do_unico_feita(
    antes: Sequence[Mapping[str, Any]], order: Mapping[str, Any], *, sku: str
) -> Retirada | None:
    """O pedido lido é o Tirar do único produto JÁ FEITO (o PUT de um `incerto` valeu)? Bate só
    quando o pedido de antes tinha só o `sku` e o de agora está sem produto nenhum. PURA."""
    k = _chave(sku)
    if _itens(order) or not antes:
        return None
    if any(_chave(str(i.get("codigo") or "")) != k for i in antes):
        return None
    total = Decimal(0)
    quantidades = []
    for it in antes:
        q, v = _inteiro(it.get("quantidade")), _centavos(it.get("valor"))
        if q is None or v is None:
            return None
        total += q * v
        quantidades.append(q)
    return Retirada(
        codigo=str(antes[0].get("codigo") or sku).strip(),
        quantidade=sum(quantidades),
        valor=total.quantize(Decimal("0.01")),
        codigo_recebe="",
        id_recebe=None,
        quantidade_recebe=0,
        unitario=Decimal(0),
        nome=(str(antes[0].get("descricao") or "").strip() or None),
    )


def texto_produto_incluido(nome: str | None, sku: str) -> str:
    """ "Produto incluído: nome (sku) · Qtd 1 · 0,01". PURA."""
    return f"Produto incluído: {_parte(nome, sku)} · Qtd 1 · {_reais(VALOR_INCLUIDO)}"


def texto_produto_removido(
    nome: str | None, sku: str, quantidade: int, valor: Decimal, sku_recebe: str
) -> str:
    """ "Produto tirado: nome (sku) · Qtd q · valor; o valor passou para sku" ou, sem quem
    receba (o único produto do pedido), "…; o pedido ficou sem produto". PURA."""
    destino = f"o valor passou para {sku_recebe}" if sku_recebe else "o pedido ficou sem produto"
    return f"Produto tirado: {_parte(nome, sku)} · Qtd {quantidade} · {_reais(valor)}; {destino}"


def texto_produto_tirado_do_davinci(
    nome: str | None, sku: str, quantidade: int, valor: Decimal
) -> str:
    """ "Produto tirado: nome (sku) · Qtd q · valor; o total da venda não mudou": a lixeira do
    produto que o Incluir pôs pelo DaVinci (nenhum valor passa para outro produto). PURA."""
    return (
        f"Produto tirado: {_parte(nome, sku)} · Qtd {quantidade} · {_reais(valor)}; "
        "o total da venda não mudou"
    )


def _centavos(valor: Any) -> Decimal | None:
    """O número no centavo (o espelho guarda o float do pedido em Numeric: 0,01 vira
    0,0100000000000000002…). PURA."""
    d = _dec(valor)
    return d.quantize(Decimal("0.01")) if d is not None else None


def _valores_das_parcelas(pedido: Mapping[str, Any]) -> list[Decimal]:
    valores = (
        _centavos(p.get("valor")) for p in (pedido.get("parcelas") or []) if isinstance(p, Mapping)
    )
    return [v for v in valores if v is not None]


def valores_mudaram(
    depois: Mapping[str, Any], antes: Mapping[str, Any] | None = None
) -> str | None:
    """O que NÃO ficou como o comprador pagou, ou None — no molde do
    `brinde.divergencia_de_valores` (a defesa do 1º clique: o PUT do Incluir/Tirar nunca foi
    testado no sistema de pedidos real), sem citar o sistema.

    Com o `antes` (o GET logo antes do PUT): o total e as parcelas têm de ser os mesmos. Sem ele
    (o clique seguinte registra o que o PUT de um `incerto` fez): as parcelas têm de somar o
    total. PURA."""
    total = _centavos(depois.get("total"))
    parcelas = _valores_das_parcelas(depois)
    if antes is not None:
        total_antes = _centavos(antes.get("total"))
        if total_antes is not None and total is not None and total_antes != total:
            return f"o total da venda mudou de {_reais(total_antes)} para {_reais(total)}"
        if _valores_das_parcelas(antes) != parcelas:
            return "as parcelas do pedido mudaram"
        return None
    soma = sum(parcelas, Decimal(0))
    if total is not None and parcelas and soma != total:
        return f"as parcelas ({_reais(soma)}) não somam o total da venda ({_reais(total)})"
    return None


def _e_a_linha_do_incluir(quantidade: Any, valor: Any, desconto: Any) -> bool:
    return (
        _dec(quantidade) == 1
        and _centavos(valor) == VALOR_INCLUIDO
        and not (_dec(desconto) or Decimal(0))
    )


def linha_incluida(order: Mapping[str, Any], sku: str) -> bool:
    """O pedido lido já tem o `sku` COMO O INCLUIR O PÕE: uma linha só, Qtd 1 a 0,01, sem
    desconto — e não é o brinde do Atendimento (a mesma forma, com a linha "BRINDE {sku} (…" nas
    Observações, `brinde.linha_observacao`). PURA."""
    from app.services.atendimento import brinde

    linhas = [it for it in _itens(order) if _chave(str(it.get("codigo") or "")) == _chave(sku)]
    if len(linhas) != 1:
        return False
    it = linhas[0]
    if not _e_a_linha_do_incluir(it.get("quantidade"), it.get("valor"), it.get("desconto")):
        return False
    marca = brinde.linha_observacao(sku.strip(), "").split(",")[0].casefold()
    return marca not in str(order.get("observacoes") or "").casefold()


def retirada_feita(
    antes: Sequence[Mapping[str, Any]], order: Mapping[str, Any], *, sku: str, sku_recebe: str
) -> Retirada | None:
    """O pedido lido é o Tirar JÁ FEITO (o PUT de um `incerto` valeu e nada o gravou)? `antes` =
    as linhas do espelho, ainda com o pedido de antes ({codigo, quantidade, valor, id,
    descricao}). Bate só quando o `sku` estava lá e saiu do pedido, o `sku_recebe` tem a mesma
    quantidade e o valor dele subiu EXATAMENTE o valor do `sku`, e as outras linhas estão iguais
    (código, quantidade e valor, na ordem). Devolve a `Retirada` (para a linha da alteração) ou
    None. PURA."""
    k, kr = _chave(sku), _chave(sku_recebe)

    def cod(it: Mapping[str, Any]) -> str:
        return _chave(str(it.get("codigo") or ""))

    def soma(linhas: Sequence[Mapping[str, Any]]) -> Decimal | None:
        total = Decimal(0)
        for it in linhas:
            q, v = _dec(it.get("quantidade")), _centavos(it.get("valor"))
            if q is None or v is None:
                return None
            total += q * v
        return total

    def resto(linhas: Sequence[Mapping[str, Any]]) -> list[tuple]:
        return [
            (cod(i), _dec(i.get("quantidade")), _centavos(i.get("valor")))
            for i in linhas
            if cod(i) not in (k, kr)
        ]

    depois = _itens(order)
    if k == kr or any(cod(i) == k for i in depois):
        return None
    saem = [i for i in antes if cod(i) == k]
    recebe_antes = [i for i in antes if cod(i) == kr]
    recebe_depois = [i for i in depois if cod(i) == kr]
    if not saem or not recebe_antes or not recebe_depois or resto(antes) != resto(depois):
        return None
    tirado, v_antes, v_depois = soma(saem), soma(recebe_antes), soma(recebe_depois)
    q_saem = [_inteiro(i.get("quantidade")) for i in saem]
    q_antes = [_inteiro(i.get("quantidade")) for i in recebe_antes]
    q_depois = [_inteiro(i.get("quantidade")) for i in recebe_depois]
    if None in (tirado, v_antes, v_depois) or None in (*q_saem, *q_antes, *q_depois):
        return None
    if sum(q_antes) != sum(q_depois) or v_depois - v_antes != tirado:
        return None
    principal = recebe_depois[0]
    return Retirada(
        codigo=str(saem[0].get("codigo") or sku).strip(),
        quantidade=sum(q_saem),
        valor=tirado.quantize(Decimal("0.01")),
        codigo_recebe=str(principal.get("codigo") or sku_recebe).strip(),
        id_recebe=principal.get("id"),
        quantidade_recebe=sum(q_antes),
        unitario=_centavos(principal.get("valor")) or Decimal(0),
        quantidade_extra=sum(q_depois[1:]),
        nome=(str(saem[0].get("descricao") or "").strip() or None),
    )


def _repetida_pedido(a: PedidoAlteracao, numero: str, pedido: Mapping[str, str]) -> None:
    """A mesma chave da tela no Incluir/Tirar: só vale com o MESMO pedido e o MESMO corpo."""
    gravado = (a.dados or {}).get("pedido") or {}
    igual = a.numero == numero and {k: _chave(str(v)) for k, v in gravado.items()} == {
        k: _chave(str(v)) for k, v in pedido.items()
    }
    if not igual:
        raise AlteracaoRecusada("idempotency_conflito")


async def _travas_do_pedido(session: AsyncSession, numero: str) -> PedidoNoSistema:
    p = await pedido_no_sistema(session, numero)
    if p is None or p.bling_id is None:
        raise AlteracaoRecusada("pedido_nao_encontrado", status=404)
    motivo = await motivo_de_nao_alterar(session, p, pode=True)
    if motivo is not None:
        raise AlteracaoRecusada(*motivo)
    return p


async def _ultima_do_codigo(session: AsyncSession, numero: str, sku: str) -> PedidoAlteracao | None:
    """A alteração gravada mais nova do pedido com este código (antes ou depois). Desde a M-295
    (02/12/2026), também a troca do robô da prioridade (`_troca_do_robo`): quem lê decide."""
    alvo = _chave(sku)
    return await session.scalar(
        select(PedidoAlteracao)
        .where(
            PedidoAlteracao.numero == numero,
            PedidoAlteracao.tipo != TIPO_PRODUTO_REMOVIDO_PENDENTE,
            or_(
                func.lower(func.btrim(PedidoAlteracao.sku_antes)) == alvo,
                func.lower(func.btrim(PedidoAlteracao.sku_depois)) == alvo,
            ),
        )
        .order_by(PedidoAlteracao.quando.desc(), PedidoAlteracao.id.desc())
        .limit(1)
    )


def _troca_do_robo(a: PedidoAlteracao) -> bool:
    """M-295 (02/12/2026): a linha que o robô da prioridade grava quando troca o item."""
    return a.tipo == TIPO_PRODUTO_TROCADO and (a.dados or {}).get("origem") == (
        _ORIGEM_ROBO_PRIORIDADE
    )


async def _robo_mexeu_depois(
    session: AsyncSession, numero: str, sku: str, *, depois_de: datetime
) -> bool | None:
    """M295-R1 (02/12/2026): a troca mais nova do robô da prioridade com este código DEPOIS da
    linha dele (`depois_de`), inclusive as que não gravam linha em ALTERAÇÕES (lote irmão com
    saldo, pedido num estoque só levado a outro estoque — item 5 da M-295). True = ela PÔS o
    código no pedido; False = ela o TIROU; None = nenhuma. O rastro de toda troca do robô é o
    margem_audit de sempre (o `record_margem_audit` dele), só lido aqui. A hora dele é a do começo
    da rodada (o `now()` da transação, antes do PUT e da linha): a troca da MESMA rodada da linha
    (a própria linha, ou outro item do mesmo PUT) não entra."""
    alvo = _chave(sku)
    trocas = (
        await session.execute(
            select(MargemAudit.created_at, MargemAudit.valor_antigo, MargemAudit.valor_novo).where(
                MargemAudit.pedido_bling == str(numero),
                MargemAudit.origem == _ORIGEM_ROBO_NA_MARGEM,
                MargemAudit.acao == "sku",
                MargemAudit.created_at > depois_de,
                or_(
                    func.lower(func.btrim(MargemAudit.valor_novo)) == alvo,
                    func.lower(func.btrim(MargemAudit.valor_antigo)) == alvo,
                ),
            )
        )
    ).all()
    pos = max((t.created_at for t in trocas if _chave(t.valor_novo) == alvo), default=None)
    tirou = max((t.created_at for t in trocas if _chave(t.valor_antigo) == alvo), default=None)
    if pos is None and tirou is None:
        return None
    return tirou is None or (pos is not None and pos >= tirou)


async def _ja_registrada(session: AsyncSession, numero: str, tipo: str, sku: str) -> bool:
    """O Incluir (ou o Tirar) deste código já está gravado: é a última alteração dele.

    M-295 (02/12/2026): a troca do robô da prioridade nunca é tomada por um Incluir ou um Tirar.
    Sendo ela a última do código: o código que ela PÔS no pedido (`sku_depois`) está explicado
    por ela — a linha de 0,01 que o Incluir trocado pelo robô deixou (dg010.pi → dg010.sp) não é
    registrada como um Incluir de dg010.sp; o código que ela TIROU (`sku_antes`) volta a ser um
    código sem registro (um Incluir ou Tirar dele depois da troca é que ainda não foi gravado).
    02/12/2026 (M295-R1): vale a troca do robô MAIS NOVA com o código, mesmo a que não grava linha
    (`_robo_mexeu_depois`): o código que a linha tirou e o robô devolveu depois (dg010.sp →
    dg010.pi, lote irmão com saldo) continua explicado; o que a linha pôs e o robô tirou depois,
    não."""
    a = await _ultima_do_codigo(session, numero, sku)
    if a is not None and _troca_do_robo(a):
        if tipo != TIPO_PRODUTO_INCLUIDO:
            return False
        depois = await _robo_mexeu_depois(session, numero, sku, depois_de=a.quando)
        return depois if depois is not None else _chave(a.sku_depois) == _chave(sku)
    if a is None or a.tipo != tipo:
        return False
    return _chave(a.sku_depois if tipo == TIPO_PRODUTO_INCLUIDO else a.sku_antes) == _chave(sku)


async def _itens_do_espelho(session: AsyncSession, p: PedidoNoSistema) -> list[dict[str, Any]]:
    """As linhas do espelho no formato dos itens do pedido (para comparar com o pedido lido)."""
    return [
        {
            "id": x.item_id,
            "codigo": x.item_codigo,
            "quantidade": x.item_quantidade,
            "valor": x.itemvalor,
            "desconto": x.item_desconto,
            "descricao": x.item_descricao,
        }
        for x in await _linhas_do_espelho(session, p)
    ]


async def _travas_incluir(
    session: AsyncSession, numero: str, sku: str
) -> tuple[PedidoNoSistema, Product]:
    p = await _travas_do_pedido(session, numero)
    if p.item(sku) is not None:
        # O espelho já tem o código. Só segue (para a conferência ao vivo) a linha que o Incluir
        # põe e que nenhuma alteração gravou: o PUT de um `incerto` valeu e o aviso do pedido a
        # trouxe antes do clique seguinte.
        linhas = [
            i for i in await _itens_do_espelho(session, p) if _chave(i["codigo"]) == _chave(sku)
        ]
        candidata = len(linhas) == 1 and _e_a_linha_do_incluir(
            linhas[0]["quantidade"], linhas[0]["valor"], linhas[0]["desconto"]
        )
        if not candidata or await _ja_registrada(session, numero, TIPO_PRODUTO_INCLUIDO, sku):
            raise AlteracaoRecusada("ja_no_pedido", _frase("ja_no_pedido", p.item(sku)["sku"]))
    produto = await _produto_do_cadastro(session, sku)
    if produto is None:
        raise AlteracaoRecusada("produto_invalido")
    return p, produto


async def _e_o_brinde_da_oferta(session: AsyncSession, bling_id: int | None, sku: str) -> bool:
    """O código é o brinde que o Atendimento pôs neste pedido (a oferta do não pago).

    Desde 07/12/2026 a linha do brinde aparece na tela Pedidos (`brinde._registrar_no_pedidos`),
    e com ela a lixeira. Tirar por aqui deixaria o Atendimento dizendo "adicionado" e a linha
    BRINDE nas Observações: quem tira o brinde é o Bling, à mão. `incerto` também: o PUT do
    brinde pode ter valido, e o automático poria de novo.
    """
    alvo = _chave(sku)
    if bling_id is None or not alvo:
        return False
    achou = await session.scalar(
        select(AtendimentoBrinde.id)
        .where(
            AtendimentoBrinde.bling_id == bling_id,
            AtendimentoBrinde.estado.in_(("adicionado", "incerto")),
            func.lower(func.btrim(AtendimentoBrinde.sku)) == alvo,
        )
        .limit(1)
    )
    return achou is not None


async def _travas_tirar(
    session: AsyncSession, numero: str, sku: str, sku_recebe: str
) -> tuple[PedidoNoSistema, PedidoAlteracao | None]:
    """As travas do banco do Tirar e o Tirar pendente deste código (o PUT de um `incerto`), se
    houver. Com o pendente, o código pode já ter saído do espelho (o aviso do pedido gravou o
    pedido novo antes do clique seguinte): segue para a conferência ao vivo, que registra sem PUT
    se o Tirar valeu."""
    p = await _travas_do_pedido(session, numero)
    for codigo in (sku, sku_recebe):
        if await _e_o_brinde_da_oferta(session, p.bling_id, codigo):
            raise AlteracaoRecusada("brinde_da_oferta", _frase("brinde_da_oferta", codigo))
    pendente = await _tirar_pendente(session, numero, sku, sku_recebe)
    if not sku_recebe:
        # O único produto do pedido (o pedido fake no ERP próprio): ninguém recebe o valor.
        if p.item(sku) is None:
            if pendente is None:
                raise AlteracaoRecusada("item_nao_encontrado")
        elif len(p.itens) != 1:
            raise AlteracaoRecusada("campos_vazios_tirar", status=422)
        return p, pendente
    if p.item(sku) is None:
        if pendente is None:
            raise AlteracaoRecusada("item_nao_encontrado")
    elif len(p.itens) < 2:
        raise AlteracaoRecusada("sobraria_zero")
    if _chave(sku_recebe) == _chave(sku):
        raise AlteracaoRecusada("recebe_igual")
    if p.item(sku_recebe) is None:
        raise AlteracaoRecusada("recebe_fora", _frase("recebe_fora", sku_recebe))
    return p, pendente


# ── O Tirar pendente (o estado de antes, guardado antes do PUT) ───────────


def _e_o_pendente(a: PedidoAlteracao, sku: str, sku_recebe: str | None) -> bool:
    pedido = (a.dados or {}).get("pedido") or {}
    if _chave(pedido.get("sku")) != _chave(sku):
        return False
    return sku_recebe is None or _chave(pedido.get("sku_recebe")) == _chave(sku_recebe)


async def _pendentes(session: AsyncSession, numero: str) -> list[PedidoAlteracao]:
    return list(
        (
            await session.execute(
                select(PedidoAlteracao)
                .where(
                    PedidoAlteracao.numero == numero,
                    PedidoAlteracao.tipo == TIPO_PRODUTO_REMOVIDO_PENDENTE,
                )
                .order_by(PedidoAlteracao.quando.desc(), PedidoAlteracao.id.desc())
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _tirar_pendente(
    session: AsyncSession, numero: str, sku: str, sku_recebe: str
) -> PedidoAlteracao | None:
    """O Tirar pendente mais novo deste código com o MESMO produto recebendo o valor."""
    return next(
        (a for a in await _pendentes(session, numero) if _e_o_pendente(a, sku, sku_recebe)), None
    )


async def tem_tirar_pendente(session: AsyncSession, numero: str) -> bool:
    return bool(await _pendentes(session, numero))


def _linhas_do_pedido(order: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Os itens do pedido lido, no formato que `retirada_feita` compara (JSON)."""
    campos = ("id", "codigo", "quantidade", "valor", "desconto", "descricao")
    return [{k: it.get(k) for k in campos} for it in _itens(order)]


def _valores_do_pedido(order: Mapping[str, Any]) -> dict[str, Any]:
    """O total e as parcelas do pedido lido (o que `valores_mudaram` compara)."""
    return {
        "total": order.get("total"),
        "parcelas": [
            {"valor": x.get("valor")}
            for x in (order.get("parcelas") or [])
            if isinstance(x, Mapping)
        ],
    }


async def _guardar_pendente(
    p: PedidoNoSistema,
    order: Mapping[str, Any],
    r: Retirada,
    *,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
    decisoes: Sequence[Mapping[str, Any]],
) -> int:
    """LOGO ANTES do PUT do Tirar, numa sessão própria com commit curto (a recusa desfaz a sessão
    de quem clicou; isto fica): o pedido como estava (as linhas do GET, o total, as parcelas) e as
    decisões da Margem de cada linha do espelho. Se o PUT ficar `incerto` e o aviso do pedido
    gravar o pedido novo antes do clique seguinte, o código some do espelho: é com isto que o
    clique seguinte vê que o Tirar valeu e o registra. Tira os pendentes velhos deste código.
    Sem gravar = `indisponivel` (nada foi mandado)."""
    import app.db as _db

    try:
        async with _db.session_scope() as s:
            await s.execute(text("SET LOCAL statement_timeout = '5s'"))
            velhos = [
                a.id for a in await _pendentes(s, p.numero) if _e_o_pendente(a, r.codigo, None)
            ]
            if velhos:
                await s.execute(delete(PedidoAlteracao).where(PedidoAlteracao.id.in_(velhos)))
            pendente = PedidoAlteracao(
                numero=p.numero,
                bling_id=int(p.bling_id),
                quando=_agora(),
                usuario_id=usuario_id,
                usuario_nome=usuario_nome,
                tipo=TIPO_PRODUTO_REMOVIDO_PENDENTE,
                texto=f"Tirar pendente: {r.codigo} → {r.codigo_recebe}",
                sku_antes=r.codigo,
                dados={
                    "pedido": dict(pedido),
                    "idem_key": idem_key,
                    "linhas": _linhas_do_pedido(order),
                    "antes": _valores_do_pedido(order),
                    "decisoes": [dict(d) for d in decisoes],
                },
            )
            s.add(pendente)
            await s.flush()
            return int(pendente.id)
    except Exception as e:  # noqa: BLE001
        logger.error("pedido_alteracao_pendente_falhou", numero=p.numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e


async def _apagar_pendente(numero: str, pendente_id: int | None) -> None:
    """O Tirar não valeu (ou não dá mais para registrar): o pendente sai, numa sessão própria
    (a recusa desfaz a sessão de quem clicou). Falha aqui só fica no log."""
    if pendente_id is None:
        return
    import app.db as _db

    try:
        async with _db.session_scope() as s:
            await s.execute(
                delete(PedidoAlteracao).where(
                    PedidoAlteracao.id == int(pendente_id),
                    PedidoAlteracao.tipo == TIPO_PRODUTO_REMOVIDO_PENDENTE,
                )
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_alteracao_pendente_nao_apagado", numero=numero, err=type(e).__name__)


async def _ler_pedido_ao_vivo(session: AsyncSession, cliente, p: PedidoNoSistema) -> dict[str, Any]:
    """O GET do pedido (o corpo do PUT sai dele). Desde 11/12/2026 em qualquer situação, com ou
    sem nota."""
    try:
        order = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.info("pedido_alteracao_pedido_sem_leitura", numero=p.numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    return order if isinstance(order, dict) else {}


async def _conferir_put_com(
    cliente, bling_id: int, estado: Callable[[Mapping[str, Any]], str]
) -> tuple[str | None, dict[str, Any] | None]:
    """Os GETs depois do PUT: ('novo', o pedido lido) = valeu; ('antigo', None) = não valeu;
    (None, None) = sem leitura. `estado(pedido)` diz qual dos dois o pedido lido mostra (outra
    coisa = None)."""
    viu_antigo = False
    for espera in ESPERAS_CONFERENCIA_S:
        if espera:
            await asyncio.sleep(espera)
        try:
            order = await cliente.get_order(int(bling_id))
        except Exception:  # noqa: BLE001, S112 — tenta o próximo
            continue
        order = order if isinstance(order, dict) else {}
        visto = estado(order)
        if visto == "novo":
            return "novo", order
        if visto != "antigo":
            return None, None
        viu_antigo = True
    return ("antigo" if viu_antigo else None), None


async def _um_put(
    cliente,
    p: PedidoNoSistema,
    body: Mapping[str, Any],
    estado: Callable[[Mapping[str, Any]], str],
    *,
    evento: str,
) -> dict[str, Any]:
    """UM PUT, nunca repetido, e o pedido COMO FICOU (o GET de depois, como o Brinde): o espelho e a
    conferência do total saem dele. 4xx = recusado (nada mudou). Respondendo ou não, os GETs
    decidem: `novo` devolve o pedido lido; sem resposta e `antigo` = `indisponivel`; sem leitura
    (ou o PUT respondeu e nenhum GET mostra o pedido novo) = `incerto` — o clique seguinte confere
    o pedido e registra sem PUT (`linha_incluida` / `retirada_feita`)."""
    erro: Exception | None = None
    try:
        await cliente.update_order(int(p.bling_id), body)
    except httpx.HTTPStatusError as e:
        st = e.response.status_code
        if 400 <= st < 500 and st != 429:
            logger.info("pedido_alteracao_recusada_no_put", numero=p.numero, status=st, tipo=evento)
            motivos = _motivos_da_recusa(e)
            raise AlteracaoRecusada(
                "alteracao_recusada",
                f"A alteração foi recusada: {motivos}. Nada mudou no pedido." if motivos else None,
            ) from e
        erro = e
    except Exception as e:  # noqa: BLE001 — 429/503, timeout, rede
        erro = e
    visto, depois = await _conferir_put_com(cliente, int(p.bling_id), estado)
    if visto == "novo" and depois is not None:
        if erro is not None:
            logger.info("pedido_alteracao_put_conferido", numero=p.numero, tipo=evento)
        return depois
    if erro is None:
        logger.warning("pedido_alteracao_put_sem_conferencia", numero=p.numero, tipo=evento)
        raise _incerto(evento)
    if visto == "antigo":
        logger.info("pedido_alteracao_put_nao_aplicado", numero=p.numero, tipo=evento)
        raise AlteracaoRecusada("indisponivel") from erro
    logger.warning(
        "pedido_alteracao_put_incerto", numero=p.numero, tipo=evento, err=type(erro).__name__
    )
    raise _incerto(evento) from erro


async def _linhas_do_espelho(session: AsyncSession, p: PedidoNoSistema) -> list[BlingOrder]:
    return list(
        (
            await session.execute(
                select(BlingOrder)
                .where(BlingOrder.numero == p.numero, BlingOrder.bling_id == int(p.bling_id))
                .order_by(BlingOrder.item_index)
            )
        )
        .scalars()
        .all()
    )


# A decisão da Margem em cada linha do espelho: o `upsert_order` grava por POSIÇÃO
# (bling_id, item_index) e nunca escreve estas colunas — a linha que sobe de posição ficaria com a
# decisão da que estava lá.
_COLUNAS_DA_DECISAO = ("status", "aprovado_por", "verificado", "observacao")


def _decisao(linha: Any) -> dict[str, Any]:
    """As colunas da decisão de uma linha do espelho, prontas para JSON (o pendente as guarda)."""
    return {
        "status": linha.status,
        "aprovado_por": str(linha.aprovado_por) if linha.aprovado_por else None,
        "verificado": bool(linha.verificado),
        "observacao": linha.observacao,
    }


async def _decisoes_do_espelho(session: AsyncSession, p: PedidoNoSistema) -> list[dict[str, Any]]:
    """Antes do PUT do Tirar: cada linha do espelho (o id dela, o `item_id` do pedido e a decisão
    da Margem). Lido por colunas (nunca do mapa de identidade da sessão)."""
    linhas = (
        await session.execute(
            select(BlingOrder.id, BlingOrder.item_id, *map(_coluna, _COLUNAS_DA_DECISAO)).where(
                BlingOrder.bling_id == int(p.bling_id)
            )
        )
    ).all()
    return [
        {
            "linha": str(r.id),
            "item_id": str(r.item_id) if r.item_id is not None else None,
            **_decisao(r),
        }
        for r in linhas
    ]


def _coluna(nome: str) -> Any:
    return getattr(BlingOrder, nome)


async def _tirar_do_espelho(session: AsyncSession, p: PedidoNoSistema, codigo: str) -> None:
    """Antes do upsert do Tirar: as linhas do código saem do espelho e as de baixo sobem uma
    posição, levando o que é delas (o id, a decisão da Margem, o reembolso). O upsert grava por
    POSIÇÃO: sem isto, a linha que sobe ficaria com a decisão e o id da que saiu."""
    linhas = (
        await session.execute(
            select(
                BlingOrder.id, BlingOrder.item_index, BlingOrder.item_codigo, BlingOrder.created_at
            )
            .where(BlingOrder.bling_id == int(p.bling_id))
            .order_by(BlingOrder.item_index)
        )
    ).all()
    saem = {r.id for r in linhas if _chave(r.item_codigo) == _chave(codigo)}
    if not saem:
        return
    await session.execute(
        delete(BlingOrder)
        .where(BlingOrder.id.in_(saem))
        .execution_options(synchronize_session=False)
    )
    base = min(int(r.item_index or 0) for r in linhas)
    ficam = [r for r in linhas if r.id not in saem]
    for posicao, r in enumerate(ficam, start=base):
        if int(r.item_index or 0) != posicao:  # de cima para baixo: o destino já está livre
            await session.execute(
                update(BlingOrder)
                .where(BlingOrder.id == r.id)
                .values(item_index=posicao)
                .execution_options(synchronize_session=False)
            )
    # M-367: em "ativo", a hora em que o pedido entrou (a da linha mais antiga) decide a regra de
    # prioridade dele: se ela saiu com o item, passa para o que ficou.
    if ficam and get_settings().prioridade_regras == "ativo":
        entrou = min(r.created_at for r in linhas)
        if all(r.created_at > entrou for r in ficam):
            await session.execute(
                update(BlingOrder)
                .where(BlingOrder.id == ficam[0].id)
                .values(created_at=entrou)
                .execution_options(synchronize_session=False)
            )


async def _devolver_as_decisoes(
    session: AsyncSession, p: PedidoNoSistema, antes: Sequence[Mapping[str, Any]]
) -> int:
    """Depois do espelho do Tirar: a linha do espelho que passou a guardar OUTRO item do pedido (o
    aviso do pedido gravou o pedido novo por posição antes daqui) e que ainda tem a decisão
    herdada da que estava lá volta a ter a decisão do SEU item (`antes`, guardado antes do PUT,
    pelo `item_id`); item sem decisão guardada (a linha nova da divisão em centavos) fica sem.
    Decisão mudada depois por alguém fica. Devolve quantas linhas acertou."""
    por_linha = {str(a["linha"]): a for a in antes}
    por_item = {str(a["item_id"]): a for a in antes if a.get("item_id") is not None}
    agora = (
        await session.execute(
            select(BlingOrder.id, BlingOrder.item_id, *map(_coluna, _COLUNAS_DA_DECISAO)).where(
                BlingOrder.bling_id == int(p.bling_id)
            )
        )
    ).all()
    vazia = {"status": None, "aprovado_por": None, "verificado": False, "observacao": None}
    acertadas = 0
    for r in agora:
        era = por_linha.get(str(r.id))
        item = str(r.item_id) if r.item_id is not None else None
        if era is None or item is None or str(era.get("item_id")) == item:
            continue  # linha nova no espelho, ou a mesma do pedido: nada herdado
        herdada = {k: era.get(k) for k in vazia}
        if _decisao(r) != herdada:
            continue  # alguém decidiu depois: fica
        certa = por_item.get(item)
        alvo = {k: certa.get(k) for k in vazia} if certa is not None else dict(vazia)
        if alvo == herdada:
            continue
        await session.execute(
            update(BlingOrder)
            .where(BlingOrder.id == r.id)
            .values(
                status=alvo["status"],
                aprovado_por=UUID(alvo["aprovado_por"]) if alvo["aprovado_por"] else None,
                verificado=bool(alvo["verificado"]),
                observacao=alvo["observacao"],
            )
            .execution_options(synchronize_session=False)
        )
        acertadas += 1
    return acertadas


async def _espelhar_do_pedido(
    session: AsyncSession,
    p: PedidoNoSistema,
    depois: Mapping[str, Any],
    *,
    evento: str,
    pino_sku: str | None = None,
    usuario_id: UUID | None = None,
    saiu: str | None = None,
    decisoes: Sequence[Mapping[str, Any]] | None = None,
) -> None:
    """M-188/M-189 item 8/7: o espelho a partir do pedido LIDO DEPOIS do PUT, como o Brinde
    (`brinde._confirmar`): `bling_orders.upsert_order` num SAVEPOINT — valores absolutos por
    (bling_id, item_index), o mesmo que o aviso do pedido grava. O worker do aviso não usa os
    locks daqui: se ele gravou o pedido novo antes, o upsert dá no mesmo (nada em dobro, nenhuma
    soma).

    No Tirar (`saiu`), no mesmo SAVEPOINT e antes do upsert, a linha do código sai e as de baixo
    sobem (`_tirar_do_espelho`): cada uma fica com o seu id e a sua decisão da Margem. Se o aviso
    do pedido já gravou o pedido novo por posição, `_devolver_as_decisoes` devolve a cada linha a
    decisão que era do item dela (`decisoes`, guardadas antes do PUT).

    No Incluir, o pino `Aprovado` da Margem SÓ na linha incluída (`pino_sku`), no nome de quem
    clicou, onde ainda não há decisão: sem ele a linha de 0,01 (margem de -99,9%) entraria no
    BOOL_OR do robô da Margem e o pedido iria para 83955 (brinde.py). O upsert nunca escreve o
    `status`, então o aviso seguinte não apaga o pino. Falha aqui não leva a alteração junto."""
    from app.services import bling_orders as bling_orders_svc
    from app.services.margem_audit import record_margem_audit

    try:
        async with session.begin_nested():
            if saiu:
                await _tirar_do_espelho(session, p, saiu)
            await bling_orders_svc.upsert_order(session, copy.deepcopy(dict(depois)))
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "pedido_alteracao_espelho_falhou", numero=p.numero, tipo=evento, err=type(e).__name__
        )
    if decisoes:
        try:
            async with session.begin_nested():
                acertadas = await _devolver_as_decisoes(session, p, decisoes)
            if acertadas:
                logger.info(
                    "pedido_alteracao_decisoes_devolvidas", numero=p.numero, linhas=acertadas
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "pedido_alteracao_decisoes_falharam", numero=p.numero, err=type(e).__name__
            )
    if not pino_sku:
        return
    try:
        async with session.begin_nested():
            r = await session.execute(
                update(BlingOrder)
                .where(
                    BlingOrder.numero == p.numero,
                    BlingOrder.bling_id == int(p.bling_id),
                    func.lower(func.btrim(BlingOrder.item_codigo)) == _chave(pino_sku),
                    BlingOrder.status.is_(None),
                )
                .values(status="Aprovado", aprovado_por=usuario_id, verificado=True)
                .execution_options(synchronize_session=False)
            )
            if r.rowcount:
                await record_margem_audit(
                    session,
                    acao="status",
                    pedido_bling=p.numero,
                    bling_id=int(p.bling_id),
                    sku=pino_sku,
                    valor_antigo=None,
                    valor_novo="Aprovado",
                    origem=ORIGEM_MARGEM_INCLUIR,
                    mudado_por=usuario_id,
                )
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_alteracao_pino_falhou", numero=p.numero, err=type(e).__name__)


async def _segurar_a_nota(session: AsyncSession, numero: str, erro: str) -> None:
    """O total ou as parcelas mudaram: a nota não sai sozinha. É a marca que o próprio robô da NF
    usa quando não pode seguir (`status_faturamento = 'erro'` + o motivo, que o painel da NF
    mostra): o robô pula o pedido que já tem `status_faturamento` e o faturador confere e
    enfileira à mão. Nunca por cima de `ok`/`processando` (a nota já saiu ou está saindo)."""
    try:
        async with session.begin_nested():
            linha = await session.scalar(
                select(NfFaturamento).where(NfFaturamento.pedido_bling == numero)
            )
            atual = ((linha.status_faturamento if linha else None) or "").strip().lower()
            if atual in ("ok", "processando"):
                logger.error("pedido_alteracao_nota_nao_segurada", numero=numero, status=atual)
                return
            if linha is None:
                linha = NfFaturamento(pedido_bling=numero)
                session.add(linha)
            linha.status_faturamento = "erro"
            linha.erro_faturamento = erro
            await session.flush()
    except Exception as e:  # noqa: BLE001
        logger.error("pedido_alteracao_nota_nao_segurada", numero=numero, err=type(e).__name__)


async def _conferir_valores(
    session: AsyncSession,
    alteracao: PedidoAlteracao,
    depois: Mapping[str, Any],
    antes: Mapping[str, Any] | None,
    *,
    acao: str,
    rotulo: str,
    sku: str,
) -> None:
    """`valores_mudaram`: com diferença, a alteração fica (o pedido JÁ mudou) com o aviso em
    `dados["aviso"]` (a rota devolve; a tela mostra no lugar do "feito") e a nota segura."""
    motivo = valores_mudaram(depois, antes)
    if motivo is None:
        return
    alteracao.dados = {
        **(alteracao.dados or {}),
        "aviso": TEXTOS["valores_mudaram"].format(acao=acao, motivo=motivo),
    }
    logger.warning("pedido_alteracao_valores_mudaram", numero=alteracao.numero, tipo=rotulo)
    await _segurar_a_nota(
        session,
        alteracao.numero,
        f"Pedidos ({rotulo} {sku}): {motivo}. Confira o pedido antes de emitir a nota.",
    )


def aviso_da_alteracao(a: PedidoAlteracao) -> str | None:
    """O aviso gravado com a alteração (o total ou as parcelas mudaram), ou None."""
    return (a.dados or {}).get("aviso")


async def _gravar_alteracao(
    session: AsyncSession, alteracao: PedidoAlteracao, *, evento: str, numero: str
) -> None:
    """A linha da alteração e o COMMIT (solta os locks). O pedido JÁ mudou: sem a linha, avisa."""
    session.add(alteracao)
    try:
        await session.commit()
    except Exception as e:  # noqa: BLE001
        await session.rollback()
        logger.error(
            "pedido_alteracao_sem_registro", numero=numero, tipo=evento, err=type(e).__name__
        )
        if isinstance(e, IntegrityError):
            raise AlteracaoRecusada("idempotency_conflito") from e
        raise _incerto(evento) from e


async def _depois_da_inclusao(session: AsyncSession, numero: str, sku: str, usuario_id) -> None:
    """Depois do commit (falha aqui não desfaz nada), como o Brinde: o retrato da Margem com a
    linha nova e o pino só nela. `forcar` (M-889): relê também o pedido com linha decidida."""
    from app.services import verificar_margem

    await verificar_margem.refresh_silent(session, pedido_bling=numero, forcar=True)
    try:
        await session.execute(
            text(
                f"UPDATE {verificar_margem.SNAPSHOT_TABLE} "  # noqa: S608 — constante do módulo
                "SET bling_status_margem = 'Aprovado', "
                "    aprovado_por = CAST(:por AS uuid), "
                "    verificado = TRUE "
                "WHERE pedido_bling = :numero "
                "  AND lower(btrim(sku)) = :sku "
                "  AND bling_status_margem IS NULL"
            ),
            {"por": str(usuario_id) if usuario_id else None, "numero": numero, "sku": _chave(sku)},
        )
        await session.commit()
    except Exception as e:  # noqa: BLE001
        await session.rollback()
        logger.warning("pedido_alteracao_snapshot_falhou", numero=numero, err=type(e).__name__)


async def _concluir_inclusao(
    session: AsyncSession,
    p: PedidoNoSistema,
    depois: Mapping[str, Any],
    *,
    antes: Mapping[str, Any] | None,
    sku: str,
    produto_id: int | None,
    nome: str | None,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
    local: pedido_itens_locais.PedidoItemLocal | None = None,
) -> tuple[PedidoAlteracao, bool]:
    """O produto ESTÁ no pedido lido (`depois`): o espelho e o pino, a conferência do total e a
    linha da alteração, num commit só. `antes` = o GET logo antes do PUT; None = o clique seguinte
    registra, sem PUT, o que o PUT de um `incerto` fez. `local` = o item entrou pelo DaVinci
    (`pedido_item_local`, sem PUT): `depois` é o pedido lido com ele no fim."""
    numero = p.numero
    await _espelhar_do_pedido(
        session, p, depois, evento="incluir", pino_sku=sku, usuario_id=usuario_id
    )
    if local is not None:
        # A decisão da Margem acompanha o item: a linha dele renasce Aprovada sempre que o aviso
        # do pedido reescrever o espelho (`pedido_itens_locais.aplicar_pinos`). Só agora, para o
        # pino desta vez sair com o rastro na Margem (`_espelhar_do_pedido`).
        local.pino, local.pino_por = PINO_DO_INCLUIDO, usuario_id
    d_depois = _desconto_em_reais(depois)
    if antes is not None:
        d_antes = _desconto_em_reais(antes)
    else:
        d_antes = d_depois - VALOR_INCLUIDO if d_depois is not None else None
    dados: dict[str, Any] = {
        "pedido": dict(pedido),
        "produto_id_depois": int(produto_id) if produto_id else None,
        "quantidade": 1,
        "valor": float(VALOR_INCLUIDO),
        "desconto_antes": float(d_antes) if d_antes is not None else None,
        "desconto_depois": float(d_depois) if d_depois is not None else None,
        "situacao": troca._id_situacao(depois),
    }
    if antes is None:
        dados["sem_put"] = True
    if local is not None:
        dados["pelo_davinci"] = True
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=_agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_INCLUIDO,
        texto=texto_produto_incluido(nome, sku),
        sku_depois=sku,
        nome_depois=nome,
        dados=dados,
        idem_key=idem_key,
    )
    await _conferir_valores(
        session, alteracao, depois, antes, acao="Produto incluído", rotulo="Incluir", sku=sku
    )
    await _gravar_alteracao(session, alteracao, evento="incluir", numero=numero)
    logger.info(
        "pedido_alteracao_produto_incluido",
        numero=numero,
        sku=sku,
        usuario=str(usuario_id) if usuario_id else None,
        alteracao=int(alteracao.id),
        sem_put=antes is None,
        pelo_davinci=local is not None,
    )
    await _depois_da_inclusao(session, numero, sku, usuario_id)
    return alteracao, True


async def _incluir_pelo_davinci(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """O Incluir sem escrever na conta de origem: o item em `pedido_item_local` com o NÚMERO do
    produto (sem o armazém), o espelho refeito do pedido lido e a linha da alteração, num commit
    só. O saldo é o do Estoque do DaVinci; o armazém, a reserva do Estoque escolhe."""
    # 2. As travas do banco antes de qualquer chamada de fora; 3. os locks e as travas de novo.
    await _travas_do_pedido(session, numero)
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    p = await _travas_do_pedido(session, numero)

    # 4. O Estoque do DaVinci: o produto pelo número (ativo) e o saldo (>= 1 em algum armazém).
    leitura = await _estoque_para_incluir()
    tags = leitura.tags
    alvo = saldo_lojas_erp.numero_do_codigo(sku, tags)
    cadastro = await _cadastro_do_numero(session, alvo, tags)
    existe, melhor, _soma = saldo_do_numero(leitura, alvo, cadastro)
    if not alvo or not existe:
        raise AlteracaoRecusada("produto_invalido")
    ja = next(
        (i for i in p.itens if saldo_lojas_erp.numero_do_codigo(i["sku"], tags) == alvo), None
    )
    if ja is not None:
        raise AlteracaoRecusada("ja_no_pedido", _frase("ja_no_pedido", ja["sku"]))
    if melhor < 1:
        raise AlteracaoRecusada("sem_estoque", _frase("sem_estoque", alvo))

    # 5. O pedido lido da conta (só leitura: o espelho é refeito dele, com o item no fim).
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    order = await _ler_pedido_ao_vivo(session, cliente, p)
    # Como o DaVinci o guarda: o produto que o Alterar ou a lixeira tiraram daqui pode entrar.
    atual = await _como_o_davinci_ve(session, p, order)
    viva = next(
        (
            it
            for it in troca._itens_vivos(atual)
            if saldo_lojas_erp.numero_do_codigo(str(it.get("codigo") or ""), tags) == alvo
        ),
        None,
    )
    if viva is not None:
        raise AlteracaoRecusada(
            "ja_no_pedido", _frase("ja_no_pedido", str(viva.get("codigo") or alvo).strip())
        )

    # 6. O item (sem o id do produto: seria o de um armazém, e o armazém não é daqui) e 7. o
    #    espelho, o pino e a linha da alteração. O nome é o que a busca mostrou.
    nome = await _nome_para_gravar(leitura, alvo, cadastro)
    local = await pedido_itens_locais.incluir(
        session,
        bling_id=int(p.bling_id),
        numero=numero,
        codigo=alvo,
        descricao=nome or alvo,
        valor=VALOR_INCLUIDO,
        origem=ORIGEM_LOCAL_INCLUIR,
        produto_id=None,
        por=usuario_id,
    )
    depois = await _como_o_davinci_ve(session, p, order)
    return await _concluir_inclusao(
        session,
        p,
        depois,
        antes=order,
        sku=alvo,
        produto_id=None,
        nome=nome,
        pedido=pedido,
        idem_key=idem_key,
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        local=local,
    )


async def _incluido_local(
    session: AsyncSession, bling_id: int | None, sku: str
) -> pedido_itens_locais.PedidoItemLocal | None:
    """O item que o Incluir pôs neste pedido pelo DaVinci com este código, se houver."""
    alvo = pedido_itens_locais.chave(sku)
    for local in await pedido_itens_locais.do_pedido_por_origem(
        session, bling_id, ORIGEM_LOCAL_INCLUIR
    ):
        if local.item_codigo == alvo:
            return local
    return None


async def _tirar_o_incluido(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool] | None:
    """A lixeira do produto que o Incluir pôs pelo DaVinci: o item sai de `pedido_item_local`, o
    espelho é refeito do pedido lido e a linha da alteração é gravada, num commit só. Nada é
    escrito na conta de origem e nenhum valor passa para outro produto (o item entrou a 0,01 sem
    mexer no total). None = o código não é um item desses (segue a lixeira de sempre)."""
    p = await pedido_no_sistema(session, numero)
    if p is None or p.bling_id is None:
        return None
    if await _incluido_local(session, p.bling_id, sku) is None:
        return None
    await _travas_do_pedido(session, numero)
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    p = await _travas_do_pedido(session, numero)
    local = await _incluido_local(session, p.bling_id, sku)
    if local is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    order = await _ler_pedido_ao_vivo(session, cliente, p)

    codigo, nome = local.item_codigo, local.descricao
    quantidade, valor = int(local.quantidade or 1), Decimal(str(local.valor))
    await pedido_itens_locais.remover(session, local)
    await _espelhar_do_pedido(session, p, order, evento="tirar", saiu=codigo)
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=_agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_REMOVIDO,
        texto=texto_produto_tirado_do_davinci(nome, codigo, quantidade, valor),
        sku_antes=codigo,
        nome_antes=nome,
        dados={
            "pedido": dict(pedido),
            "quantidade": quantidade,
            "valor": float(valor),
            "sku_recebe": None,
            "pelo_davinci": True,
            "situacao": troca._id_situacao(order),
        },
        idem_key=idem_key,
    )
    await _gravar_alteracao(session, alteracao, evento="tirar", numero=numero)
    logger.info(
        "pedido_alteracao_produto_tirado",
        numero=numero,
        sku=codigo,
        usuario=str(usuario_id) if usuario_id else None,
        alteracao=int(alteracao.id),
        pelo_davinci=True,
    )
    await _depois_da_retirada(session, numero)
    return alteracao, True


# ── O Alterar e a lixeira pelo DaVinci (11/12/2026) ───────────────────────
#
# O Marco: "alterar tem que alterar no DaVinci e mostrar que alterou, não tem mais Bling". Desde
# 10/12 o código do item chega sem o armazém e a conta de origem não tem esse produto: o PUT do
# pedido inteiro é recusado. A mudança fica em `pedido_ajuste_local` e o espelho a refaz toda vez
# que é gravado (services/pedido_ajustes_locais); a conta de origem só é lida.


async def _como_o_davinci_ve(
    session: AsyncSession, p: PedidoNoSistema, bruto: Mapping[str, Any]
) -> dict[str, Any]:
    """O pedido lido da conta como o DaVinci o guarda: com o que o Alterar e a lixeira já
    mudaram e, no fim, os itens incluídos por aqui. É o que `upsert_order` grava no espelho."""
    ajustes = await pedido_ajustes_locais.do_pedido(session, p.bling_id)
    locais = await pedido_itens_locais.do_pedido(session, p.bling_id)
    atual = pedido_ajustes_locais.aplicar(bruto, ajustes)
    return pedido_itens_locais.com_os_itens(
        atual, [pedido_itens_locais.como_item(x) for x in locais]
    )


async def _travas_da_troca_local(
    session: AsyncSession, numero: str, sku_antes: str
) -> tuple[PedidoNoSistema, dict[str, Any]]:
    """As travas do banco do Alterar (`_travas_do_banco`), sem o produto novo: ele vem do Estoque
    do DaVinci, pelo número."""
    p = await pedido_no_sistema(session, numero)
    if p is None or p.bling_id is None:
        raise AlteracaoRecusada("pedido_nao_encontrado", status=404)
    motivo = await motivo_de_nao_alterar(session, p, pode=True)
    if motivo is not None:
        raise AlteracaoRecusada(*motivo)
    item = p.item(sku_antes)
    if item is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    return p, item


async def _trocar_pelo_davinci(
    session: AsyncSession,
    *,
    numero: str,
    antes: str,
    depois: str,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """O Alterar sem escrever na conta de origem: a troca em `pedido_ajuste_local` (ou, no item
    que o Incluir pôs por aqui, na linha dele em `pedido_item_local`), o espelho refeito do pedido
    lido e a linha da alteração, num commit só. O produto novo entra com o NÚMERO dele (sem o
    armazém) e o saldo é o do Estoque do DaVinci."""
    # 2. As travas do banco antes de qualquer chamada de fora; 3. os locks e as travas de novo.
    await _travas_da_troca_local(session, numero, antes)
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, antes, depois)
        return existente, False
    p, item = await _travas_da_troca_local(session, numero, antes)

    # 4. O Estoque do DaVinci: o produto novo pelo número (ativo), fora do pedido, com saldo para
    #    a quantidade do item em algum armazém.
    leitura = await _estoque_para_incluir()
    tags = leitura.tags
    alvo = saldo_lojas_erp.numero_do_codigo(depois, tags)
    cadastro = await _cadastro_do_numero(session, alvo, tags)
    existe, melhor, _soma = saldo_do_numero(leitura, alvo, cadastro)
    if not alvo or not existe:
        raise AlteracaoRecusada("produto_invalido")
    if alvo == saldo_lojas_erp.numero_do_codigo(antes, tags):
        raise AlteracaoRecusada("produto_invalido", TEXTOS["produto_igual"])
    ja = next(
        (i for i in p.itens if saldo_lojas_erp.numero_do_codigo(i["sku"], tags) == alvo), None
    )
    if ja is not None:
        raise AlteracaoRecusada("ja_no_pedido", _frase("ja_no_pedido", ja["sku"]))
    quantidade = max(1, int(item.get("quantidade") or 1))
    if melhor < quantidade:
        raise AlteracaoRecusada("sem_estoque", _frase("sem_estoque", alvo))

    # 5. O pedido lido da conta (só leitura), como o DaVinci o guarda.
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    bruto = await _ler_pedido_ao_vivo(session, cliente, p)
    atual = await _como_o_davinci_ve(session, p, bruto)
    viva = _linha_viva(atual, antes)
    if viva is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    for it in troca._itens_vivos(atual):
        codigo = str(it.get("codigo") or "").strip()
        if saldo_lojas_erp.numero_do_codigo(codigo, tags) == alvo:
            raise AlteracaoRecusada("ja_no_pedido", _frase("ja_no_pedido", codigo or alvo))
    codigo_antigo = str(viva.get("codigo") or antes).strip()
    # O nome que a busca mostrou (o do Estoque para o número que só ele tem); sem nome, o código
    # vai na descrição: nunca fica a do produto que saiu.
    nome_novo = await _nome_para_gravar(leitura, alvo, cadastro)
    nome_antigo = (
        await _nome_no_cadastro(session, codigo_antigo)
        or (str(viva.get("descricao") or "").strip() or None)
        or item.get("descricao")
    )

    # 6. A troca guardada e 7. o espelho refeito do pedido lido (a decisão da Margem fica na
    #    linha, que é a mesma posição do pedido).
    marca = viva.get(pedido_itens_locais.MARCA)
    if marca:
        local = next(
            (
                x
                for x in await pedido_itens_locais.do_pedido(session, p.bling_id)
                if str(x.id) == str(marca)
            ),
            None,
        )
        if local is None:
            raise AlteracaoRecusada("item_nao_encontrado")
        if local.origem != ORIGEM_LOCAL_INCLUIR:
            raise AlteracaoRecusada("brinde_da_oferta", _frase("brinde_nao_altera", codigo_antigo))
        local.item_codigo = pedido_itens_locais.chave(alvo)
        local.descricao = nome_novo or alvo
        await session.flush()
    else:
        await pedido_ajustes_locais.trocar(
            session,
            bling_id=int(p.bling_id),
            numero=numero,
            codigo=codigo_antigo,
            codigo_novo=alvo,
            descricao_nova=nome_novo or alvo,
            por=usuario_id,
        )
    await _espelhar_do_pedido(session, p, bruto, evento="trocar")
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=_agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_TROCADO,
        texto=texto_produto_trocado(nome_antigo, codigo_antigo, nome_novo, alvo),
        sku_antes=codigo_antigo,
        nome_antes=nome_antigo,
        sku_depois=alvo,
        nome_depois=nome_novo,
        dados={
            "pedido": {"sku_antes": antes, "sku_depois": depois},
            "produto_id_antes": item.get("produto_id"),
            "produto_id_depois": None,
            "quantidade": viva.get("quantidade"),
            "valor": viva.get("valor"),
            "situacao": troca._id_situacao(bruto),
            "pelo_davinci": True,
        },
        idem_key=idem_key,
    )
    await _gravar_alteracao(session, alteracao, evento="trocar", numero=numero)
    logger.info(
        "pedido_alteracao_produto_trocado",
        numero=numero,
        de=codigo_antigo,
        para=alvo,
        usuario=str(usuario_id) if usuario_id else None,
        alteracao=int(alteracao.id),
        pelo_davinci=True,
    )
    # O retrato da Margem com o custo do produto novo (a conta de origem não vai avisar nada).
    await _depois_da_retirada(session, numero)
    return alteracao, True


async def _tirar_pelo_davinci(
    session: AsyncSession,
    p: PedidoNoSistema,
    *,
    numero: str,
    sku: str,
    sku_recebe: str,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """A lixeira do produto vendido sem escrever na conta de origem (já com as travas e os locks
    de `tirar_produto`): a retirada em `pedido_ajuste_local`, o espelho refeito do pedido lido
    (cada linha com a sua decisão da Margem) e a linha da alteração, num commit só. O valor do
    que sai vai para o produto vendido que fica: o total da venda não muda.

    Sem `sku_recebe` (17/12/2026, o pedido fake): o ÚNICO produto do pedido COMO O DAVINCI O VÊ
    (o pedido da conta com as mudanças já feitas aqui: 3 produtos na conta, 1 aqui) sai e
    ninguém recebe o valor. O pedido fica sem produto, o total da venda cai para o frete
    (`pedido_ajustes_locais.aplicar`), a reserva e a baixa do Estoque devolvem as peças pelo
    espelho e a nota fica segura (`_concluir_retirada`)."""
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    bruto = await _ler_pedido_ao_vivo(session, cliente, p)
    atual = await _como_o_davinci_ve(session, p, bruto)
    viva = _linha_viva(atual, sku)
    if viva is None:
        raise AlteracaoRecusada("item_nao_encontrado")
    if viva.get(pedido_itens_locais.MARCA):
        # O item que entrou por aqui e não é do Incluir (esse já saiu por `_tirar_o_incluido`).
        raise AlteracaoRecusada("brinde_da_oferta", _frase("brinde_da_oferta", sku))
    if sku_recebe:
        recebe = _linha_viva(atual, sku_recebe)
        if recebe is not None and recebe.get(pedido_itens_locais.MARCA):
            raise AlteracaoRecusada("recebe_incluido", _frase("recebe_incluido", sku_recebe))
        # As recusas e a conta são as de sempre (`corpo_para_tirar`); o corpo não vai a lugar
        # nenhum.
        _corpo, r = corpo_para_tirar(atual, sku=sku, sku_recebe=sku_recebe)
    else:
        # O único produto: outro produto no pedido = 422, como no caminho de antes.
        _corpo, r = corpo_para_tirar_o_unico(atual, sku=sku)
    nome = await _nome_no_cadastro(session, r.codigo) or r.nome
    decisoes = await _decisoes_do_espelho(session, p)
    await pedido_ajustes_locais.tirar(
        session,
        bling_id=int(p.bling_id),
        numero=numero,
        codigo=r.codigo,
        codigo_recebe=r.codigo_recebe,
        por=usuario_id,
    )
    depois = await _como_o_davinci_ve(session, p, bruto)
    return await _concluir_retirada(
        session,
        p,
        depois,
        r,
        antes=atual,
        sem_put=False,
        decisoes=decisoes,
        pendente=None,
        nome=nome,
        pedido=pedido,
        idem_key=idem_key,
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        pelo_davinci=True,
    )


async def incluir_produto(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """O "Incluir" (M-188). Devolve (a alteração, nova?). `AlteracaoRecusada` = nada gravado (nem
    aqui nem no pedido); quem chama faz o rollback (solta os locks)."""
    numero, sku = numero.strip(), sku.strip()
    if not sku:
        raise AlteracaoRecusada("campo_vazio", status=422)
    pedido = {"tipo": "incluir", "sku": sku}

    # 1. A mesma chave = a mesma alteração, sem refazer.
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    if not _incluir_pelo_bling():
        # 11/12/2026: pelo DaVinci, com o número do produto e o saldo do Estoque do DaVinci.
        return await _incluir_pelo_davinci(
            session,
            numero=numero,
            sku=sku,
            pedido=pedido,
            idem_key=idem_key,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    # 2. As travas do banco antes de qualquer chamada de fora; 3. os locks e as travas de novo.
    await _travas_incluir(session, numero, sku)
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    p, produto = await _travas_incluir(session, numero, sku)

    # 4. Ao vivo: o produto (ativo, o código exato, saldo ≥ 1) e, por último, o pedido.
    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    try:
        prod = await cliente.find_active_product_by_sku(produto.sku.strip(), estrito=True)
    except Exception as e:  # noqa: BLE001 — 429/timeout/5xx: não sei
        logger.info("pedido_alteracao_produto_sem_leitura", numero=numero, err=type(e).__name__)
        raise AlteracaoRecusada("indisponivel") from e
    if not prod or not prod.get("id") or _chave(str(prod.get("sku") or "")) != _chave(sku):
        raise AlteracaoRecusada("produto_invalido")
    sku_novo = str(prod.get("sku") or sku).strip()
    try:
        tem = prod.get("stock") is not None and float(prod["stock"]) >= 1
    except (TypeError, ValueError):
        tem = False
    order = await _ler_pedido_ao_vivo(session, cliente, p)
    nome = await _nome_no_cadastro(session, sku_novo) or (prod.get("name") or None)
    contexto = {
        "sku": sku_novo,
        "produto_id": int(prod["id"]),
        "nome": nome,
        "pedido": pedido,
        "idem_key": idem_key,
        "usuario_id": usuario_id,
        "usuario_nome": usuario_nome,
    }
    viva = _linha_viva(order, sku_novo)
    if viva is not None:
        # O pedido já tem o código. A linha que o Incluir põe e que nenhuma alteração gravou = o
        # PUT de um `incerto` valeu: registra agora, SEM PUT (como o Brinde no clique seguinte),
        # no nome de quem clicou. Qualquer outra = recusa.
        if not linha_incluida(order, sku_novo) or await _ja_registrada(
            session, numero, TIPO_PRODUTO_INCLUIDO, sku_novo
        ):
            raise AlteracaoRecusada(
                "ja_no_pedido", _frase("ja_no_pedido", str(viva.get("codigo") or sku_novo).strip())
            )
        logger.info("pedido_alteracao_registrada_sem_put", numero=numero, tipo="incluir")
        return await _concluir_inclusao(session, p, order, antes=None, **contexto)
    if not tem:
        raise AlteracaoRecusada("sem_estoque", _frase("sem_estoque", sku_novo))

    # 5. (Saiu em 11/12/2026: a nota e a fila não seguram mais.)
    # 6. O corpo e a conferência dele; 7. UM PUT e o pedido como ficou.
    body = corpo_para_incluir(order, sku=sku_novo, produto=prod, nome=nome)
    if not corpo_so_inclui(order, body, sku_novo):
        logger.error("pedido_alteracao_corpo_mudaria_o_pedido", numero=numero, tipo="incluir")
        raise AlteracaoRecusada("indisponivel")

    def _estado(o: Mapping[str, Any]) -> str:
        return "novo" if _linha_viva(o, sku_novo) is not None else "antigo"

    depois = await _um_put(cliente, p, body, _estado, evento="incluir")

    # 8. Deu certo: o espelho do pedido lido, o pino, a conferência do total e a linha.
    return await _concluir_inclusao(session, p, depois, antes=order, **contexto)


async def _depois_da_retirada(session: AsyncSession, numero: str) -> None:
    """Depois do commit (falha aqui não desfaz nada), como o Incluir: o retrato da Margem com as
    linhas de agora (sem a do produto tirado; o valor novo no que ficou; cada linha com a sua
    decisão). Vale também para o Alterar. `forcar` (M-889): relê também a linha decidida."""
    from app.services import verificar_margem

    try:
        await verificar_margem.refresh_silent(session, pedido_bling=numero, forcar=True)
        await session.commit()
    except Exception as e:  # noqa: BLE001
        await session.rollback()
        logger.warning("pedido_alteracao_snapshot_falhou", numero=numero, err=type(e).__name__)


async def _concluir_retirada(
    session: AsyncSession,
    p: PedidoNoSistema,
    depois: Mapping[str, Any],
    r: Retirada,
    *,
    antes: Mapping[str, Any] | None,
    sem_put: bool,
    decisoes: Sequence[Mapping[str, Any]] | None,
    pendente: PedidoAlteracao | None,
    nome: str | None,
    pedido: Mapping[str, str],
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
    pelo_davinci: bool = False,
) -> tuple[PedidoAlteracao, bool]:
    """O produto SAIU do pedido lido (`depois`): o espelho (cada linha com a sua decisão da
    Margem), a conferência do total e a linha da alteração, num commit só — que também apaga o
    Tirar pendente. `antes` = o total e as parcelas de antes do PUT (o GET do clique, ou o que o
    pendente guardou); `sem_put` = o clique seguinte registra o que o PUT de um `incerto` fez."""
    numero = p.numero
    if r.codigo_recebe:
        await _espelhar_do_pedido(
            session, p, depois, evento="tirar", saiu=r.codigo, decisoes=decisoes
        )
    else:
        # O único produto saiu: a linha do pedido fica no espelho, sem item (o upsert do pedido
        # sem itens), com a hora em que o pedido entrou. Nenhuma decisão a devolver. A linha, sem
        # código, nasce `Aprovado` na Margem (o upsert já o faz pela retirada guardada aqui; no
        # caminho do PUT, só aqui): sem isso o robô a tomaria por "sem categoria" e seguraria o
        # pedido na conta de origem.
        await _espelhar_do_pedido(session, p, depois, evento="tirar")
        await pedido_ajustes_locais.fixar_pino_sem_produto(
            session, int(p.bling_id), numero, usuario_id
        )
    dados: dict[str, Any] = {
        "pedido": dict(pedido),
        "quantidade": r.quantidade,
        "valor": float(r.valor),
        "sku_recebe": r.codigo_recebe or None,
        "recebe_unitario": float(r.unitario),
        "recebe_quantidade": r.quantidade_recebe,
        "recebe_linha_nova": r.quantidade_extra,
        "situacao": troca._id_situacao(depois),
    }
    if pelo_davinci:  # a retirada ficou em `pedido_ajuste_local`: nada foi escrito na conta
        dados["pelo_davinci"] = True
    if sem_put:
        dados["sem_put"] = True
        if pendente is not None:  # quem clicou primeiro (o PUT saiu daquele clique)
            dados["primeiro_clique"] = {
                "usuario": pendente.usuario_nome,
                "quando": _quando(pendente.quando).isoformat(timespec="seconds"),
            }
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=_agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_REMOVIDO,
        texto=texto_produto_removido(nome, r.codigo, r.quantidade, r.valor, r.codigo_recebe),
        sku_antes=r.codigo,
        nome_antes=nome,
        dados=dados,
        idem_key=idem_key,
    )
    await _conferir_valores(
        session, alteracao, depois, antes, acao="Produto tirado", rotulo="Tirar", sku=r.codigo
    )
    if not r.codigo_recebe:
        # O pedido ficou sem produto (o pedido fake): a nota nunca sai, e o motivo que o faturador
        # lê é este, por cima do "confira o pedido" do `_conferir_valores` (o total cai para o
        # frete): a conta de origem ainda tem o produto, e a nota enfileirada à mão sairia com
        # ele, que já voltou ao estoque.
        motivo = valores_mudaram(depois, antes)
        detalhe = f" ({motivo})" if motivo else ""
        alteracao.dados = {
            **(alteracao.dados or {}),
            "aviso": TEXTOS["sem_produto"].format(detalhe=detalhe),
        }
        await _segurar_a_nota(
            session,
            numero,
            f"Pedidos (Tirar {r.codigo}): o pedido ficou sem produto{detalhe}. Não há nota a "
            "emitir: não enfileire a nota deste pedido.",
        )
    if pendente is not None:
        await session.execute(
            delete(PedidoAlteracao)
            .where(PedidoAlteracao.id == int(pendente.id))
            .execution_options(synchronize_session=False)
        )
    await _gravar_alteracao(session, alteracao, evento="tirar", numero=numero)
    logger.info(
        "pedido_alteracao_produto_tirado",
        numero=numero,
        sku=r.codigo,
        recebe=r.codigo_recebe,
        usuario=str(usuario_id) if usuario_id else None,
        alteracao=int(alteracao.id),
        sem_put=sem_put,
    )
    await _depois_da_retirada(session, numero)
    return alteracao, True


async def tirar_produto(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    sku_recebe: str,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool]:
    """A lixeira (M-189). Devolve (a alteração, nova?). `AlteracaoRecusada` = nada gravado (fora o
    Tirar pendente, guardado antes do PUT e que só fica quando o PUT ficou `incerto`)."""
    numero, sku, sku_recebe = numero.strip(), sku.strip(), sku_recebe.strip()
    # Sem quem receba o valor = tirar o ÚNICO produto (o pedido fake): só no ERP próprio.
    unico = not sku_recebe
    if not sku or (unico and not tirar_o_unico_liberado()):
        raise AlteracaoRecusada("campos_vazios_tirar", status=422)
    pedido = {"tipo": "tirar", "sku": sku, "sku_recebe": sku_recebe}

    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    # 11/12/2026: o produto que o Incluir pôs pelo DaVinci sai pelo DaVinci (sem PUT, sem valor).
    do_davinci = await _tirar_o_incluido(
        session,
        numero=numero,
        sku=sku,
        pedido=pedido,
        idem_key=idem_key,
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
    )
    if do_davinci is not None:
        return do_davinci
    await _travas_tirar(session, numero, sku, sku_recebe)
    await _segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await por_idem(session, idem_key)
    if existente is not None:
        _repetida_pedido(existente, numero, pedido)
        return existente, False
    p, pendente = await _travas_tirar(session, numero, sku, sku_recebe)
    # 11/12/2026: a lixeira do produto vendido grava só no DaVinci. 17/12/2026: o único produto
    # do pedido (o pedido fake) também — nunca um PUT na conta de origem, que recusa pedido sem
    # item. Fica no caminho de antes só o Tirar pendente de um PUT que ficou `incerto`.
    if pendente is None and not _incluir_pelo_bling():
        return await _tirar_pelo_davinci(
            session,
            p,
            numero=numero,
            sku=sku,
            sku_recebe=sku_recebe,
            pedido=pedido,
            idem_key=idem_key,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )

    cliente = await _cliente_bling(session)
    if cliente is None:
        raise AlteracaoRecusada("indisponivel")
    order = await _ler_pedido_ao_vivo(session, cliente, p)
    contexto = {
        "pedido": pedido,
        "idem_key": idem_key,
        "usuario_id": usuario_id,
        "usuario_nome": usuario_nome,
    }
    if _linha_viva(order, sku) is None:
        # O pedido já está sem o código. Se é o Tirar feito (o PUT de um `incerto` valeu: o valor
        # está no `sku_recebe`) e nenhuma alteração o gravou, registra agora, SEM PUT, no nome de
        # quem clicou. O pedido de antes vem do pendente (guardado antes do PUT; o aviso do pedido
        # pode já ter tirado o código do espelho) ou, sem ele, do espelho. Senão, recusa.
        dados = (pendente.dados or {}) if pendente is not None else {}
        feita = None
        if not await _ja_registrada(session, numero, TIPO_PRODUTO_REMOVIDO, sku):
            linhas = dados.get("linhas") or await _itens_do_espelho(session, p)
            feita = (
                retirada_do_unico_feita(linhas, order, sku=sku)
                if unico
                else retirada_feita(linhas, order, sku=sku, sku_recebe=sku_recebe)
            )
        if feita is None:
            await _apagar_pendente(numero, pendente.id if pendente is not None else None)
            raise AlteracaoRecusada("item_nao_encontrado")
        logger.info("pedido_alteracao_registrada_sem_put", numero=numero, tipo="tirar")
        nome = await _nome_no_cadastro(session, feita.codigo) or feita.nome
        decisoes = dados.get("decisoes") or await _decisoes_do_espelho(session, p)
        return await _concluir_retirada(
            session,
            p,
            order,
            feita,
            antes=dados.get("antes"),
            sem_put=True,
            decisoes=decisoes,
            pendente=pendente,
            nome=nome,
            **contexto,
        )
    if unico:
        body, r = corpo_para_tirar_o_unico(order, sku=sku)
    else:
        body, r = corpo_para_tirar(order, sku=sku, sku_recebe=sku_recebe)
    nome = await _nome_no_cadastro(session, r.codigo) or r.nome

    so_tira = (
        corpo_so_tira_o_unico(order, body, r.codigo)
        if unico
        else corpo_so_tira(order, body, r.codigo, r.codigo_recebe)
    )
    if not so_tira:
        logger.error("pedido_alteracao_corpo_mudaria_o_pedido", numero=numero, tipo="tirar")
        raise AlteracaoRecusada("indisponivel")

    # O pedido de antes e a decisão da Margem de cada linha, guardados antes do PUT (fora desta
    # sessão): é o que o clique seguinte compara se o PUT ficar `incerto`.
    decisoes = await _decisoes_do_espelho(session, p)
    pendente_id = await _guardar_pendente(p, order, r, decisoes=decisoes, **contexto)

    def _estado(o: Mapping[str, Any]) -> str:
        return "antigo" if _linha_viva(o, r.codigo) is not None else "novo"

    try:
        depois = await _um_put(cliente, p, body, _estado, evento="tirar")
    except AlteracaoRecusada as e:
        if e.code != "incerto":  # recusado ou não aplicado: nada a registrar depois
            await _apagar_pendente(numero, pendente_id)
        raise
    pendente = await session.get(PedidoAlteracao, pendente_id)
    return await _concluir_retirada(
        session,
        p,
        depois,
        r,
        antes=order,
        sem_put=False,
        decisoes=decisoes,
        pendente=pendente,
        nome=nome,
        **contexto,
    )
