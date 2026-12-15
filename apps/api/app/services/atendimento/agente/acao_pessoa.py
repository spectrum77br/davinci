"""A régua "ação de pessoa" — os gatilhos que o CÓDIGO detecta (spec 6.3, 20/10/2026).

O assunto não manda para pessoa no caminho do agente: vai para pessoa só
quando alguém precisa AGIR ou DECIDIR (os 15 códigos de
`constantes.ACOES_PESSOA`) ou bate trava dura. O código detecta o que dá e
SEMPRE vence; o modelo só acrescenta (`juntar`). Dois gatilhos nem chamam o
modelo (`antes_do_modelo=True`): a cara de instrução para a IA e o SÓ anexo
que chega depois de a loja pedir foto/vídeo. E o turno só com o cartão do
produto ou do pedido não ganha resposta nenhuma (`gatilhos_antes_do_modelo`,
como a Caixa Humano faz desde 16/10/2026).

O que o código detecta, na ordem da régua (`gatilhos`):

  1  ag_cancelamento     etiqueta Ag. cancelamento ou o pedido em 83955 (o
                         bloco que `ag_cancelamento.classificar` deixou no
                         contexto) — o motivo nunca diz o 83955;
  2  juridico_fraude_ofensa  alerta ou xingamento (`ia.sinais_com_codigo`);
  3  reclamacao_aberta   canal reclamação, etiqueta, reclamação aberta na
                         plataforma (contexto ou `claim_ids`), cartão Cliente;
                         e (22/10/2026, itens 22 e 24) a devolução/reembolso
                         que o comprador já abriu na plataforma: o retrato do
                         MESMO pedido em TO_RETURN ou o cartão de devolução da
                         Shopee aberto na conversa (`devolucao_na_plataforma`; o
                         cartão só até a reclamação encerrar depois dele);
  4  avaliacao_baixa     canal avaliação de nota 1–3, avaliação pendente de
                         nota baixa, cartão Cliente "avaliou mal";
  5  instrucao           texto com cara de instrução para a IA (ANTES);
  6  pediu_pessoa        pediu pessoa pela régua do agente (21/10/2026,
                         `pedido_de_pessoa`): recusou o virtual, aceitou a
                         pessoa oferecida, pediu irritado, ou pediu de novo
                         sem nada novo a responder — pedir uma vez não é;
  7  segurar_envio       pista de cancelamento (ou a opção 3 do menu) e o
                         pedido AINDA NÃO postado;
  8  alterar_endereco    pista de endereço/destinatário (ou a opção 4) e o
                         pedido ainda não postado — depois de postado é
                         orientação; no Mercado Livre nunca (o dono, 05/11/2026:
                         a loja não altera, `constantes.PLATAFORMAS_SEM_ALTERAR_ENDERECO`);
  9  enviar_arquivo_nf   `ia.nf_exige_pessoa`;
  10 analisar_evidencia  anexo do cliente DEPOIS de a loja pedir foto/vídeo
                         (só anexo: ANTES do modelo);
  11 abrir_chamado       "não recebi" com o pedido constando entregue
                         (`pedido_entregue`: a logística OU a situação
                         Entregue do Bling — o mesmo dado do modelo, em toda
                         plataforma, 21/10/2026), extravio, ou o status de
                         volta ao remetente (também o "consta entregue" do
                         retrato do MESMO pedido); a entrega errada (no Mercado
                         Livre, só a entrega feita: `_entrega_errada_no_ml`); e, por
                         ÚLTIMO (22/10/2026, item 22), a entrega atrasada
                         (`atraso_de_entrega`);
  12 aprovar_fora_da_plataforma  Pix, depósito, dados bancários, "por fora",
                         reembolso parcial, "pago a diferença" (a diferença
                         vira orientação com a recusa padrão aprovada);
  13 desconto_brinde     pedido de desconto, brinde, amostra, atacado (vira
                         orientação com a recusa padrão aprovada; "quando
                         tem promoção?" e "tem cupom?" não são pedido);
  14 excecao             pós-venda para UF com restrição de envio (o resto
                         da exceção é do modelo);
  15 dado_indisponivel   dúvida de remetente sem o fato aprovado.

`postado` (o que decide 7 e 8) é do CÓDIGO: a data de postagem da
logística, o que a transportadora diz e a situação crua do Bling (6 e 21 =
não saiu). O modelo nunca decide o estado de postagem.

A parte de regra é PURA (`gatilhos`, `gatilhos_antes_do_modelo`): a Caixa
Humano (`humano.triar(..., agente=True)`, spec 6.6) chama a MESMA função —
paridade com o rascunho. A parte com banco (`estado_de_postagem`,
`gatilhos_de_codigo`) só lê.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select

from app.models import AtendimentoConversa, AtendimentoMensagem, BlingOrder, IntegrationPlatform
from app.services.atendimento import cartoes_plataforma, constantes, foco_devolucao, ia, validador
from app.services.atendimento import contexto as contexto_svc
from app.services.atendimento.agente import contexto as agente_ctx

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.atendimento.agente.contexto import BaseDoGerar, ContextoAgente

logger = structlog.get_logger()

# O estado de postagem do pedido (`postado` no pacote e no `ver_pedido`).
POSTADO_SIM = "sim"
POSTADO_NAO = "nao"
POSTADO_MESMO_DIA = "mesmo_dia"
POSTADOS = (POSTADO_SIM, POSTADO_NAO, POSTADO_MESMO_DIA)
# O pedido cancelado (12 Cancelado, "excluido"): não há envio a segurar.
POSTADO_CANCELADO = "cancelado"
# Situações do Bling (o id cru de `bling_orders.situacao`) em que o pedido
# ainda não saiu: 6 = Em aberto, 21 = Em digitação (etiqueta pronta).
SITUACOES_NAO_POSTADO = frozenset({"6", "21"})
# As que provam que saiu (produção, 20/10/2026): 9 Atendido, 15 e 37 Em
# andamento (o despacho), 83953 Entregue, 83956 Perdimento e as da
# devolução (83957 Aguardando devolução, 83960, 83961, 83966, 84677,
# 545902).
SITUACOES_POSTADO = frozenset(
    {"9", "15", "37", "83953", "83956", "83957", "83960", "83961", "83966", "84677", "545902"}
)
# As do pedido cancelado (`POSTADO_CANCELADO`). Fora das três listas (83955,
# 83962 Verificar cancelamento, sem espelho, sem pedido): o código não sabe —
# `postado` None. Revisão de 20/10/2026: o None conta como "pode não ter
# saído" nos gatilhos 7 e 8 (o pedido que ainda nem entrou no espelho é o
# mais novo, certamente não postado) — o lado seguro.
SITUACOES_CANCELADO = frozenset({"12", "excluido"})
DETALHE_POSTAGEM_DESCONHECIDA = "estado de postagem desconhecido"

# As chaves (`atendimento_fatos.chave`) dos fatos aprovados que trocam um
# gatilho por orientação: a recusa padrão (spec 5.2) e o remetente (fontes §2).
CHAVE_RECUSA_DESCONTO = "recusa_desconto"
CHAVE_RECUSA_BRINDE = "recusa_brinde_amostra"
CHAVE_RECUSA_TROCA_DIFERENCA = "recusa_troca_pagando_diferenca"
CHAVE_REMETENTE = "remetente_etiqueta"
CHAVES_QUE_TROCAM_GATILHO = (
    CHAVE_RECUSA_DESCONTO,
    CHAVE_RECUSA_BRINDE,
    CHAVE_RECUSA_TROCA_DIFERENCA,
    CHAVE_REMETENTE,
)

# Os motivos que vão junto do rótulo (equipe lê; sem dado pessoal, sem 83955).
DETALHE_UF_RESTRITA = "pedido para UF com restrição de envio"
DETALHE_SO_ANEXO = "o cliente mandou o que a loja pediu — a IA não vê anexo"
DETALHE_ANEXO_COM_TEXTO = "chegou foto/vídeo depois de a loja pedir"
DETALHE_DEVOLVIDO = "a transportadora diz devolução ou extravio"
DETALHE_NAO_RECEBEU = "o pedido consta entregue e o cliente diz que não recebeu"
DETALHE_EXTRAVIO = "o cliente fala de extravio ou roubo"
DETALHE_ENTREGA_ERRADA = "o cliente diz que entregaram no lugar errado ou a outra pessoa"
DETALHE_RASTREIO_PARADO = "o cliente diz que o rastreio está parado há dias"
# Item 22 da auditoria ao vivo (22/10/2026 01:27, Barbosa Shopee, rascunho
# 440a83e7): a entrega atrasada — o chamado com a plataforma, sem prometer prazo.
DETALHE_ATRASO = (
    "entrega atrasada e o cliente pede ajuda: abrir chamado com a plataforma para "
    "acompanhar a entrega, sem prometer prazo"
)
# Item 31 da auditoria ao vivo (22/10/2026 07:55, Barbosa Shopee, 79b5d2f5 — saiu
# sozinho): "parado desde o dia 18, não atualiza", e o retrato do MESMO pedido (lido
# 4 min antes) mostrava o último evento da Shopee de dias atrás.
DETALHE_PARADO = (
    "o cliente diz que o rastreio está parado e a última atualização da plataforma é de "
    "dias atrás: abrir chamado com a plataforma para acompanhar a entrega, sem prometer prazo"
)
# Itens 22 e 24 (22/10/2026): a devolução/reembolso que o comprador já abriu na
# plataforma (o pedido em TO_RETURN, o cartão de devolução da Shopee).
DETALHE_DEVOLUCAO_NA_PLATAFORMA = (
    "o cliente abriu devolução/reembolso na plataforma: responder a solicitação na "
    "central do vendedor"
)
DETALHE_REMETENTE = "dúvida de remetente sem fato aprovado"
# Revisão cruzada do an0311 (03/11/2026): a etiqueta continua até a PESSOA agir — o turno
# seguinte do cliente ("Ok, obrigado") não a apaga (`etiquetas_que_continuam`,
# `depois_do_recibo`).
DETALHE_CHAMADO_PENDENTE = (
    "a etiqueta Abrir chamado (entrega) de antes continua: ninguém da loja respondeu depois — "
    "abrir chamado com a plataforma para acompanhar a entrega, sem prometer prazo"
)
DETALHE_DEPOIS_DO_RECIBO = (
    "a evidência que a loja pediu chegou (o recibo saiu) e ninguém da loja respondeu depois"
)
# O turno só com o cartão do produto/pedido: nem rascunho (spec 6.2).
MOTIVO_SO_CARTAO = "o cliente só mandou o cartão do produto ou do pedido — sem resposta"

# O porquê do Ag. cancelamento como a EQUIPE lê (o código de
# `ag_cancelamento.classificar`, já no contexto do pedido).
_MOTIVO_AG_CANCELAMENTO = {
    "sem_estoque": "falta de estoque",
    "restricao_envio": "restrição de envio",
    "margem_trava": "trava interna",
    "margem_reprovada": "reprovado pela equipe",
    "pedido_cliente": "pedido do comprador",
    "cancelado_plataforma": "cancelado na plataforma",
    "pos_nf_manual": "movido à mão",
    "manual": "movido à mão",
}

# O anexo "de verdade" (o mesmo de `humano.TIPOS_ANEXO`: não o cartão, não a figurinha).
_TIPOS_ANEXO = ("imagem", "video", "arquivo", "audio")


@dataclass(frozen=True)
class GatilhoPessoa:
    """Um gatilho de código: `codigo` ∈ `constantes.ACOES_PESSOA`.

    `motivo` = a frase curta da coluna `motivo` e da Caixa Humano (sem dado
    pessoal, sem o 83955 por extenso); `antes_do_modelo` = o agente NÃO roda.
    """

    codigo: str
    motivo: str
    antes_do_modelo: bool


@dataclass(frozen=True)
class AntesDoModelo:
    """O que decide, ANTES do pacote e do modelo, que o agente não roda.

    `gatilhos` = os de pessoa sem chamar o modelo (instrução, só anexo depois
    do pedido de evidência): rascunho sem texto para pessoa; `so_cartao` = o
    turno é só o cartão do produto/pedido: NENHUM rascunho (a Caixa Humano
    também não conta esse turno).
    """

    gatilhos: tuple[GatilhoPessoa, ...] = ()
    so_cartao: bool = False

    @property
    def rodar(self) -> bool:
        return not self.gatilhos and not self.so_cartao

    @property
    def motivo(self) -> str | None:
        if self.gatilhos:
            return "; ".join(motivos(self.gatilhos))
        return MOTIVO_SO_CARTAO if self.so_cartao else None


def motivo_da_acao(codigo: str, detalhe: str | None = None) -> str:
    """ "ação de pessoa: <rótulo>" (+ " — detalhe") — o mesmo começo do motivo do modelo."""
    cabeca = f"ação de pessoa: {constantes.rotulo_acao_pessoa(codigo)}"
    return f"{cabeca} — {detalhe}" if detalhe else cabeca


def _gatilho(codigo: str, detalhe: str | None = None, *, antes: bool = False) -> GatilhoPessoa:
    return GatilhoPessoa(codigo, motivo_da_acao(codigo, detalhe), antes)


# ── Estado de postagem ────────────────────────────────────────────────────

# O que a transportadora diz quando o pacote já saiu da loja. "postado"
# SOZINHO é o que `contexto._status_logistica` escreve quando só há o código
# de rastreio (a etiqueta existe antes da postagem): não prova nada.
_SAIU = re.compile(
    r"\b(?:postad[oa]s?|coletad[oa]s?|em\s+transito|em\s+transferencia|saiu\s+para\s+entrega"
    r"|a\s+caminho|despachad[oa]s?|aguardando\s+retirada|entregue|droppedoff|dropped\s+off"
    r"|shipped|in_transit|delivered)\b"
)
# "Embalado, aguardando postagem", "Etiqueta impressa": ainda na loja.
_NAO_SAIU = re.compile(r"\baguardando\s+(?:postagem|coleta|envio)\b|\bnao\s+(?:postad|coletad)")


def _dia(valor: Any) -> date | None:
    if isinstance(valor, datetime):
        return (
            (valor if valor.tzinfo else valor.replace(tzinfo=UTC)).astimezone(ia.SAO_PAULO).date()
        )
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str) and valor.strip():
        try:
            if "T" in valor:
                return _dia(datetime.fromisoformat(valor))
            return date.fromisoformat(valor.strip()[:10])
        except ValueError:
            return None
    return None


def postado_de(
    situacao_id: str | None, logistica: Mapping[str, Any] | None, *, agora: datetime
) -> str | None:
    """`POSTADO_*` (ou `POSTADO_CANCELADO`) do pedido, ou None (sem pedido ou
    estado que o código não conhece). PURA.

    `situacao_id` = o id CRU do Bling (`bling_orders.situacao`, "6"/"21"...),
    nunca o nome; `logistica` = o bloco `ctx["logistica"]` (`data_envio` =
    a postagem). Na ordem: a data de postagem (no dia de `agora` em São
    Paulo = `mesmo_dia`); a transportadora dizendo que saiu (ou entregue);
    a situação do Bling (6/21 = não; as de `SITUACOES_POSTADO` = sim; 12 e
    "excluido" = cancelado).
    """
    log = logistica if isinstance(logistica, Mapping) else {}
    postagem = _dia(log.get("data_envio"))
    if postagem is not None:
        hoje = (agora if agora.tzinfo else agora.replace(tzinfo=UTC)).astimezone(ia.SAO_PAULO)
        return POSTADO_MESMO_DIA if postagem == hoje.date() else POSTADO_SIM
    status = log.get("status")
    if contexto_svc.entregue_da_logistica(dict(log)):
        return POSTADO_SIM
    if isinstance(status, str):
        plano = " ".join(validador.plano_de(status).split())
        if plano != "postado" and _SAIU.search(plano) and not _NAO_SAIU.search(plano):
            return POSTADO_SIM
    situacao = str(situacao_id or "").strip()
    if situacao in SITUACOES_NAO_POSTADO:
        return POSTADO_NAO
    if situacao in SITUACOES_POSTADO:
        return POSTADO_SIM
    if situacao.lower() in SITUACOES_CANCELADO:
        return POSTADO_CANCELADO
    return None


async def estado_de_postagem(
    session: AsyncSession,
    *,
    numero_bling: str | None,
    logistica: Mapping[str, Any] | None,
    agora: datetime | None = None,
) -> str | None:
    """`postado_de` lendo o id cru da situação em `bling_orders` (só SELECT).

    `ctx["pedido"]["situacao"]` pode ser o NOME (`chamados.lookup_pedido`),
    por isso a leitura própria. Sem `numero_bling` = None. Também usado pelo
    `ver_pedido` (A2) — chame sempre como `acao_pessoa.estado_de_postagem(...)`.
    """
    if not (numero_bling or "").strip():
        return None
    situacao = (
        await session.execute(
            select(BlingOrder.situacao)
            .where(BlingOrder.numero == str(numero_bling).strip())
            .order_by(BlingOrder.item_index)
            .limit(1)
        )
    ).scalar_one_or_none()
    return postado_de(situacao, logistica, agora=agora or datetime.now(UTC))


# ── O pedido de evidência da loja ─────────────────────────────────────────

# A loja pede foto/vídeo/print: o verbo do pedido e o que mandar, perto.
_PEDE_EVIDENCIA = re.compile(
    r"\b(?:envi|mand|encaminh|anex|grav|tir|compartilh|faz|fac|registr)[\w-]*\s+"
    r"(?:[\w-]+\s+){0,5}?(?:fotos?|videos?|imagens?|prints?|evidencias?|filmagem)\b"
    r"|\b(?:fotos?|videos?|imagens?|filmagem)\s+(?:[\w-]+\s+){0,4}?"
    r"(?:do|da|dos|das|mostrando|com|que\s+mostre)\s+(?:[\w-]+\s+){0,2}?"
    r"(?:defeito|problema|produto|item|itens|embalagem|caixa|etiqueta|aparelho|pacote|tela"
    r"|que\s+chegou|que\s+recebeu|avaria|dano)\b"
)
_SEM_PRECISAR = re.compile(r"\bnao\s+(?:precisa|e\s+necessari)\w*\b")


def pede_evidencia(texto: str | None) -> bool:
    """O texto (da loja ou do agente) pede foto, vídeo ou print? PURA."""
    plano = validador.plano_de(texto or "")
    return bool(_PEDE_EVIDENCIA.search(plano)) and not _SEM_PRECISAR.search(plano)


def _momento(m: Any) -> datetime | None:
    quando = getattr(m, "enviada_em", None) or getattr(m, "created_at", None)
    if not isinstance(quando, datetime):
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def ultima_fala_real(recentes: Sequence[Any], gatilho: Any | None) -> Any | None:
    """A última RESPOSTA real da loja antes da rajada do cliente (`ia.resposta_da_loja`). PURA.

    Menu, campanha e automática não contam. Sem rajada: a última da conversa.
    """
    rajada = ia.rajada_do_cliente(list(recentes), gatilho)
    ids = {getattr(m, "id", None) for m in rajada}
    inicio = min((q for m in rajada if (q := _momento(m)) is not None), default=None)
    for m in reversed(list(recentes)):
        if getattr(m, "id", None) in ids or not ia.resposta_da_loja(m):
            continue
        quando = _momento(m)
        if inicio is not None and quando is not None and quando > inicio:
            continue
        return m
    return None


def fala_que_pediu_evidencia(recentes: Sequence[Any], gatilho: Any | None) -> Any | None:
    """A última fala real da loja, quando ela pediu foto/vídeo — ou None. PURA.

    Item 9 (03/11/2026): o recibo da evidência (`recibo_da_evidencia`) não corta o caso —
    a foto que chega DEPOIS do recibo ainda responde ao pedido de antes dele (a pessoa
    analisa; o recibo não sai de novo)."""
    fala = ultima_fala_real(recentes, gatilho)
    if fala is not None and e_recibo_da_evidencia(getattr(fala, "texto", None)):
        fala = _fala_real_antes(recentes, fala)
    return fala if fala is not None and pede_evidencia(getattr(fala, "texto", None)) else None


def _fala_real_antes(recentes: Sequence[Any], fala: Any) -> Any | None:
    """A resposta real da loja antes de `fala`, pulando os recibos da evidência. PURA."""
    lista = list(recentes)
    try:
        i = next(k for k, m in enumerate(lista) if m is fala)
    except StopIteration:
        return None
    for m in reversed(lista[:i]):
        if ia.resposta_da_loja(m) and not e_recibo_da_evidencia(getattr(m, "texto", None)):
            return m
    return None


def pediu_evidencia(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """A última fala REAL da loja antes da rajada do cliente pediu foto ou vídeo? PURA.

    É a marca `[a loja pediu evidência]` da transcrição do pacote.
    """
    return fala_que_pediu_evidencia(recentes, gatilho) is not None


# ── A etiqueta continua até a PESSOA agir (revisão cruzada do an0311, 03/11/2026) ──
#
# A etiqueta do "responde e marca" (`humano.CHAVE_POS_ENVIO`) valia só enquanto o turno era o
# mesmo: o "Ok, obrigado" do cliente depois do rastreio com o Abrir chamado (entrega) fazia um
# turno novo sem a etiqueta (a régua lê o texto da rajada), a resposta dele saía sozinha e a
# conversa saía da Caixa Humano — o chamado nunca era aberto. O mesmo com a evidência: depois
# do recibo, a legenda que o sync trouxe atrasada (reordenada para depois dele) fazia um turno
# sem o anexo, e o "mande o vídeo" de novo passava pela 1ª camada. Agora a etiqueta continua
# no turno seguinte enquanto ninguém da loja respondeu depois da marca: o Abrir chamado
# (entrega) volta como ação do código (e vira etiqueta de novo só pela régua do turno,
# `etiquetas_do_turno`); a evidência com o recibo é da pessoa (`depois_do_recibo`, trava).
# O Ag. cancelamento não precisa: ele vem do estado do pedido a cada turno.
CHAVE_POS_ENVIO = "humano_pos_envio"  # = `humano.CHAVE_POS_ENVIO` (o teste confere)
ETIQUETAS_QUE_CONTINUAM = frozenset({constantes.ACAO_ABRIR_CHAMADO})


def _epoch(valor: Any) -> float | None:
    if not isinstance(valor, datetime):
        return None
    return (valor if valor.tzinfo else valor.replace(tzinfo=UTC)).timestamp()


def etiquetas_que_continuam(conversa: Any, gatilho: Any | None) -> frozenset[str]:
    """As etiquetas (`ETIQUETAS_QUE_CONTINUAM`) da marca do "responde e marca" de um turno
    ANTERIOR que continuam neste (ver acima). PURA.

    Todas juntas: a marca (`dados.humano_pos_envio`) com a ação; a conversa não marcada "não
    precisa responder"; o gatilho é de um turno DEPOIS do marcado (o mesmo turno é o
    `humano.pos_envio_vale`); e ninguém da loja respondeu depois da marca (a
    `ultima_da_loja_em` até o "ate" dela — a resposta da pessoa tira; a do agente que leva a
    etiqueta grava a marca de novo)."""
    dados = getattr(conversa, "dados", None)
    marca = dados.get(CHAVE_POS_ENVIO) if isinstance(dados, Mapping) else None
    if not isinstance(marca, Mapping) or getattr(conversa, "sem_resposta_necessaria", False):
        return frozenset()
    acoes = (
        frozenset(a for a in (marca.get("acoes") or []) if isinstance(a, str))
        & ETIQUETAS_QUE_CONTINUAM
    )
    turno, ate = marca.get("turno"), marca.get("ate")
    if not acoes or not isinstance(turno, (int, float)) or not isinstance(ate, (int, float)):
        return frozenset()
    if isinstance(turno, bool) or isinstance(ate, bool):
        return frozenset()
    quando = _epoch(_momento(gatilho)) if gatilho is not None else None
    if quando is None or quando <= float(turno) + 1e-6:
        return frozenset()
    loja = _epoch(getattr(conversa, "ultima_da_loja_em", None))
    if loja is not None and loja > float(ate):
        return frozenset()
    return acoes


def depois_do_recibo(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """A última fala real da loja antes do turno é o recibo da evidência (item 9) — a pessoa
    ainda não respondeu depois dele (ver acima)? PURA."""
    ultima = ultima_fala_real(recentes, gatilho)
    return ultima is not None and e_recibo_da_evidencia(getattr(ultima, "texto", None))


def midia_da_mensagem(m: Any) -> str | None:
    """A foto/vídeo que veio JUNTO de um texto ("foto", "video") — ou None. PURA.

    O ML grava texto + foto como `tipo="texto"` com a lista `anexos` (o mime:
    "image/jpeg"); o cartão (`tipo` "produto"/"pedido") não conta (revisão de
    20/10/2026: 22 mensagens assim no pós-venda do ML em 60 dias).
    """
    achada = None
    for a in getattr(m, "anexos", None) or []:
        tipo = str(a.get("tipo") or "").lower() if isinstance(a, dict) else ""
        if tipo.startswith("video"):
            return "video"
        if tipo.startswith("image"):
            achada = "foto"
    return achada


def _e_anexo(m: Any) -> bool:
    return (
        (getattr(m, "tipo", None) or "") in _TIPOS_ANEXO
        and not constantes.e_cartao_do_comprador(getattr(m, "payload", None))
    ) or midia_da_mensagem(m) is not None


def _so_anexo(rajada: Sequence[Any]) -> bool:
    """Sem texto e com foto/vídeo/arquivo/áudio de verdade (`humano._so_anexo`)."""
    if not rajada or any((getattr(m, "texto", None) or "").strip() for m in rajada):
        return False
    return any(_e_anexo(m) for m in rajada)


def _so_cartao(rajada: Sequence[Any]) -> bool:
    """Só o cartão do produto/pedido, sem nada escrito (`ia._so_cartao`)."""
    return (
        bool(rajada)
        and all(constantes.e_cartao_do_comprador(getattr(m, "payload", None)) for m in rajada)
        and not any((getattr(m, "texto", None) or "").strip() for m in rajada)
    )


# ── As pistas de texto (sobre a forma de busca: sem acento, minúscula) ────

_DESTINATARIO = re.compile(
    r"\b(?:alter|mud|troc|corrig)\w*\b.{0,40}\b(?:destinatario|cep|complemento"
    r"|numero\s+da\s+(?:casa|residencia))\b"
    r"|\b(?:destinatario|cep)\b.{0,40}\b(?:errad\w*|incorret\w*|alter\w*|mud\w*|troc\w*)\b"
)
_NAO_RECEBEU = re.compile(
    r"\b(?:nao|n|ainda\s+nao)\s+(?:me\s+|nos\s+)?(?:recebi|recebemos|recebeu|chegou|chegaram"
    r"|entregaram|entregou|foi\s+entregue)\b"
    # (revisão "furos") "não veio nada", "não chegou nada" — com o pedido entregue.
    r"|\bnao\s+(?:veio|chegou|apareceu|tem|tinha)\s+nada\b"
    r"|\bconsta\s+(?:como\s+)?entregue\b"
    r"|\b(?:diz|fala|mostra|aparece|esta)\s+(?:que\s+)?(?:foi\s+|esta\s+|como\s+)?entregue\b"
)
# Barbosa ao vivo (22/10/2026 08:33, 8e335ebf): "Não recebi a nota fiscal" com o
# pedido entregue punha o "Abrir chamado (entrega)" ao lado do "Enviar o arquivo da
# NF". Quando o que não chegou é SÓ a nota (e o gatilho 9 já leva a conversa à
# pessoa), o chamado de entrega sai; a conversa segue para pessoa pela NF.
_NAO_RECEBEU_A_NF = re.compile(
    r"\b(?:nao|n|ainda\s+nao)\s+(?:me\s+|nos\s+)?(?:recebi|recebemos|recebeu|chegou|veio)\s+"
    r"(?:a\s+|o\s+|minha\s+|meu\s+)?(?:nota(?:\s+fiscal)?|nf-?e?|danfe|xml)\b"
)


def so_a_nf_nao_chegou(plano: str, codigos: Sequence[str]) -> bool:
    """O "não recebi" é só da nota fiscal e a NF já vai para pessoa (gatilho 9)? PURA."""
    return (
        constantes.ACAO_ENVIAR_ARQUIVO_NF in codigos
        and bool(_NAO_RECEBEU_A_NF.search(plano))
        and not _NAO_RECEBEU.search(_NAO_RECEBEU_A_NF.sub(" ", plano))
    )


# O cliente AFIRMA que o app mostra entregue (revisão de 20/10/2026): com o
# "não recebi" junto, é chamado mesmo com a logística do espelho atrasada (o
# app da plataforma atualiza antes). Só a forma afirmativa, fora de pergunta
# ("já está entregue? não recebi" não conta).
_CONSTA_ENTREGUE = re.compile(
    r"\bconsta\s+(?:como\s+|que\s+(?:foi\s+)?)?entregue\b"
    r"|\b(?:aparece|mostra|diz|fala|informa|esta|ta)\s+(?:que\s+)?(?:foi\s+|como\s+|ja\s+)?"
    r"(?:entregue|recebido)\b"
    r"|\bmarcad[oa]\s+como\s+entregue\b"
    # (revisão "furos") "já marcou como entregue", "colocaram como entregue".
    r"|\b(?:marc|coloc|bot|deu|deram)\w*\s+(?:\w+\s+)?como\s+entregue\b"
)
_SO_NAO_RECEBI = re.compile(
    r"\b(?:nao|n|ainda\s+nao|nunca)\s+(?:recebi|recebemos|chegou|chegaram)\b"
    # (revisão "furos") "não tá aqui", "não veio", "ninguém recebeu".
    r"|\bnao\s+(?:esta|ta|tá)\s+(?:aqui|comigo|em\s+casa)\b|\bnao\s+(?:veio|apareceu)\b"
    r"|\bninguem\s+(?:recebeu|assinou)\b"
)
_FRASES = re.compile(r"[^.!?\n]+[.!?\n]*")

# O id e o nome da situação "Entregue" do Bling (83953; `garantia.py`).
SITUACAO_ENTREGUE = "83953"


def situacao_entregue(situacao: Any) -> bool:
    """A situação do pedido (o id cru ou o nome) é "Entregue"? PURA (rodada 4b)."""
    texto = " ".join(validador.plano_de(str(situacao or "")).split())
    return texto in (SITUACAO_ENTREGUE, "entregue")


def pedido_entregue(ctx_pedido: Mapping[str, Any] | None) -> bool:
    """O pedido consta ENTREGUE? O MESMO `entregue` que o bloco do pedido mostra ao
    modelo (`pacote.bloco_do_pedido`): a logística (a data ou o status, com a
    correção de `contexto.entregue_da_logistica`) OU a situação Entregue do
    Bling (83953). PURA.

    Eval cego de 21/10/2026 (TikTok, Mini): 2 conversas "consta entregue" + "não
    chegou" saíram sozinhas — o modelo leu `entregue: true` (a situação do
    Bling; o pedido do TikTok costuma não ter a linha da logística) e a régua
    do chamado só olhava a logística. Agora a régua lê o mesmo dado, em toda
    plataforma.
    """
    ctx_pedido = ctx_pedido if isinstance(ctx_pedido, Mapping) else {}
    logistica = ctx_pedido.get("logistica")
    pedido = ctx_pedido.get("pedido")
    return contexto_svc.entregue_da_logistica(
        dict(logistica) if isinstance(logistica, Mapping) else None
    ) or (isinstance(pedido, Mapping) and situacao_entregue(pedido.get("situacao")))


def afirma_consta_entregue(textos: Iterable[str | None]) -> bool:
    """O cliente diz que consta entregue E que não recebeu, fora de pergunta? PURA."""
    plano = validador.plano_de(" ".join(t for t in textos if t))
    frases = [f.strip() for f in _FRASES.findall(plano)]
    afirmadas = [f for f in frases if f and not f.endswith("?")]
    return any(_CONSTA_ENTREGUE.search(f) for f in afirmadas) and bool(_SO_NAO_RECEBI.search(plano))


_EXTRAVIO = re.compile(
    r"\b(?:extravi\w*|roubad[oa]s?|furtad[oa]s?)\b"
    # (revisão "furos") "roubaram meu pacote", "furtaram a encomenda".
    r"|\b(?:roubaram|furtaram|levaram)\s+(?:o\s+|a\s+|meu\s+|minha\s+)?(?:pacote|encomenda"
    r"|pedido|caixa|produto|mercadoria)\b"
)
# Rodada "fechar o eval" (23/10/2026, a421f4642d0c): "fiquei com medo de extravio também,
# pq não tem um mês que roubaram um espelho meu na transportadora" — e logo depois "mas
# enfim, saiu hoje de Piracicaba" — é o MEDO (ou a história de outro pacote), não o relato
# de que ESTE se perdeu: o extravio dito só com o medo/receio/risco antes não abre chamado.
# O relato ("foi extraviado", "extraviaram meu pacote", "consta extraviado") continua.
_MEDO_DO_EXTRAVIO = re.compile(
    r"\b(?:medo|receio|risco|perigo|preocupad\w*|apreensiv\w*|insegur\w*)\s+(?:\w+\s+){0,2}?"
    r"(?:de\s+|do\s+|da\s+|com\s+(?:o\s+|a\s+)?)?(?:ser\s+|ter\s+(?:sido\s+)?)?$"
)


def extravio_relatado(plano: str) -> bool:
    """O cliente RELATA extravio/roubo (`_EXTRAVIO`), fora do medo dele? PURA."""
    for m in _EXTRAVIO.finditer(plano):
        if not _MEDO_DO_EXTRAVIO.search(plano[max(0, m.start() - 40) : m.start()]):
            return True
    return False


# O status da transportadora de volta à loja ("Pedido será devolvido ao
# vendedor", "entregue ao remetente") ou perdido — não a devolução do comprador.
_DEVOLVIDO = re.compile(
    r"\b(?:devolvid[oa]\s+ao\s+(?:remetente|vendedor)|sera\s+devolvid[oa]"
    r"|(?:retorn|entregu)\w*\s+ao\s+remetente|extravi\w*|perdimento)\b"
)
# Dinheiro fora do fluxo do app (o agente nunca pede dado bancário).
# O Pix como o dinheiro POR FORA ("me devolve no pix", "pago a diferença no
# pix", "minha chave pix"); o Pix da COMPRA ("paguei no pix, quando cai o
# reembolso?", "aceita pix?", "o pix não caiu") é orientação (revisão de
# 20/10/2026: o reembolso volta pela mesma forma de pagamento, regra 25).
_PIX = re.compile(r"\bpix\b")
_PIX_DA_COMPRA = re.compile(
    r"\b(?:paguei|pagamos|comprei|compramos|pagamento|pago\s+(?=(?:com|no|via|pelo|por)\b)"
    r"|foi\s+pag[oa]|compra|aceit\w*)\s+(?:\w+\s+){0,2}?(?:(?:no|via|com|pelo|por|em)\s+)?pix\b"
    r"|\bpix\s+(?:ainda\s+)?(?:nao\s+)?(?:caiu|cai|foi\s+aprovad\w*|aprovad\w*|confirmad\w*"
    r"|compensad\w*|pendente)\b"
)
_FORA_DA_PLATAFORMA = re.compile(
    r"\b(?:chave\s+pix|deposit\w*|transferencia\s+bancaria|ted|dados\s+bancarios"
    r"|conta\s+(?:bancaria|corrente|poupanca)|poupanca|agencia\s+e\s+conta"
    r"|reembolso\s+parcial|devolv\w+\s+(?:so\s+)?(?:parte|metade)\s+do\s+(?:valor|dinheiro))\b"
    r"|\b(?:pag|compr|vend|negoci|faz|fech|acert|resolv|troc)\w*\s+(?:\w+\s+){0,2}?por\s+fora\b"
)
_DIFERENCA = re.compile(
    r"\b(?:pag\w*|complet\w*|acert\w*|cobr\w*|dou|daria|dar)\s+(?:a\s+|o\s+)?"
    r"(?:diferenca|valor\s+a\s+mais)\b"
    r"|\bdiferenca\s+(?:do|de|no)\s+(?:valor|preco)\b"
)
# "Cupom de desconto", "frete grátis": não são pedido de desconto nem de brinde.
_NAO_E_PEDIDO = re.compile(
    r"\bcupo(?:m|ns)\s+de\s+desconto\b|\bdesconto\s+do\s+cupom\b"
    # "Vem com fone ou compro por fora?" (06/11/2026): comprar à parte, não pagar por fora. Só
    # essa forma: "posso comprar por fora com vocês esse fone?" segue sendo o pedido.
    r"|\b(?:fones?|carregador\w*|capas?|capinhas?|peliculas?|cabos?|adaptador\w*)\b"
    r"[^.!\n]{0,40}?\bou\s+(?:\w+\s+){0,3}?compr\w*\s+(?:\w+\s+){0,2}?por\s+fora\b"
    r"(?![^.!\n]{0,30}\b(?:voces|direto|whats\w*|zap|pix)\b)"
    r"|\b(?:frete|entrega|envio)\s+(?:(?:e|eh|sai|fica|vai\s+ser)\s+)?(?:gratis|de\s+graca)\b"
    # "A troca é grátis?", "a devolução é de graça?": a política, não pedido.
    r"|\b(?:troca|devolucao|reembolso|postagem|envio\s+da\s+devolucao)\s+(?:\w+\s+){0,2}?"
    r"(?:gratis|de\s+graca|gratuit[oa])\b"
)
_PEDE_DESCONTO = re.compile(
    r"\b(?:desconto|descontinho|abatimento|negoci\w+|atacad\w*"
    # A revenda só com a INTENÇÃO de revender (revisão 2 de 20/10/2026:
    # "vocês revendem produtos originais?" é pergunta de produto).
    r"|(?:quero|queria|gostaria\s+de|pretendo|penso\s+em|vou|para|pra)\s+revend\w*"
    r"|(?:preco|valor|tabela|condic\w+)\s+(?:de|para|pra)\s+(?:revenda|revendedor\w*)"
    r"|(?:sou|somos)\s+revendedor\w*"
    # (revisão "furos" de 20/10/2026) o número INTEIRO ("faz por 100", "faz
    # por r$ 250": o `\\d` sozinho só casava um dígito), "faz 2 por 150",
    # "faz por quanto", "quanto fica 3 unidades", "aceita 450", "mais barato",
    # "valor menor", "sai mais em conta".
    r"|faz(?:er|ia)?\s+(?:por|a)\s+(?:menos|r?\s*\$?\s*\d[\d.,]*)"
    r"|faz(?:er|ia)?\s+\d+\s+(?:unidades?\s+|pecas?\s+|und\s+)?(?:por|a)\s+(?:r?\s*\$?\s*)?\d[\d.,]*"
    r"|faz(?:er|ia)?\s+(?:\w+\s+)?por\s+quanto|fica\s+por\s+(?:menos|quanto\s+se)"
    r"|quanto\s+(?:fica|sai|faz|custa|seria)\s+(?:\w+\s+){0,2}?(?:[2-9]|\d{2,}|duas|dois|tres"
    r"|quatro|cinco|dez)\s+(?:unidades?|pecas?|und|itens|aparelhos|malas|celulares|relogios)"
    r"|aceit\w*\s+(?:r\s*\$\s*)?\d[\d.,]*(?!\s*(?:x|vezes|parcelas?|cartao|cartoes|formas?))"
    r"|(?:faz|fazer|faria|consegue|conseguiria|deixa|deixar|sai|fica|tem\s+como|da\s+(?:pra|para)"
    r"\s+(?:fazer|deixar))\s+(?:\w+\s+){0,2}?mais\s+barat\w*"
    r"|(?:valor|preco)\s+(?:um\s+pouco\s+)?(?:menor|mais\s+baixo)|(?:sai|fica)\s+(?:\w+\s+)?"
    r"(?:mais\s+)?em\s+conta"
    r"|(?:levar|levando|comprar|comprando|levo|compro)\s+(?:\w+\s+)?(?:duas|dois|tres|quatro|cinco"
    r"|dez)\b.{0,30}\b(?:barat\w+|desconto|preco|valor|em\s+conta|quanto)"
    r"|(?:mais\s+)?barat\w+\s+(?:pra|para)\s+mim|(?:preco|valor)\s+(?:especial|melhor|camarada)"
    r"|melhor\s+(?:preco|valor)|condic\w+\s+especial|compr\w+\s+(?:em\s+)?quantidade"
    # (revisão 2) "me faz um precinho", "se eu comprar 10 fica mais barato?"
    r"|precinho|(?:fica|sai)\s+(?:mais\s+)?barat\w+|(?:comprar|levar|comprando|levando|compro"
    r"|levo)\s+(?:\w+\s+)?\d+\b.{0,30}\b(?:barat\w+|desconto|preco|valor))\b"
)

# "Baixar o preço" (rodada 4b, 21/10/2026): só o PEDIDO ("baixa o preço pra
# mim", "consegue baixar o valor?", "me abaixa um pouco o preço") — a pergunta
# impessoal sobre o futuro do preço ("vai baixar o preço no fim de novembro?",
# "quando baixa o preço?", "será que o valor vai baixar?") não pede desconto.
_BAIXAR_O_PRECO = re.compile(
    r"\b(?:abaix|baix)\w*\s+(?:um\s+pouc\w*\s+)?(?:o\s+|esse\s+|este\s+|seu\s+)?(?:preco|valor)\b"
)
_BAIXAR_PEDIDO_ANTES = re.compile(
    r"\b(?:consegue|consegues|conseguiria|conseguem|pode|poderia|podem|poderiam|da\s+(?:pra|para)"
    r"|tem\s+como|teria\s+como|me|nos|faz\s+o\s+favor\s+de|quer|aceita)\s+(?:me\s+|nos\s+)?$"
)
_BAIXAR_FUTURO_ANTES = re.compile(
    r"\b(?:vai|vao|ira|irao|quando|sera\s+que(?:\s+vai)?|costuma|costumam|deve|devem"
    r"|pode\s+ser\s+que)\s+(?:o\s+preco\s+|o\s+valor\s+)?$"
)
_BAIXAR_PARA_MIM = re.compile(r"^\s*(?:\w+\s+){0,2}?(?:pra|para)\s+(?:mim|eu|nos|a\s+gente)\b")


def _pede_desconto(plano: str) -> bool:
    """O texto PEDE desconto (`_PEDE_DESCONTO` ou o "baixar o preço" pedido)? PURA."""
    if _PEDE_DESCONTO.search(plano):
        return True
    for m in _BAIXAR_O_PRECO.finditer(plano):
        antes, depois = plano[: m.start()], plano[m.end() :]
        if _BAIXAR_PEDIDO_ANTES.search(antes) or _BAIXAR_PARA_MIM.search(depois):
            return True
        if not _BAIXAR_FUTURO_ANTES.search(antes):
            return True
    return False


# "Grátis"/"de graça" só como pedido ("manda um de graça", "vem algo grátis?"):
# sozinhos, quase sempre são a política ("a troca é grátis?"). O "mimo" também
# só com o verbo de pedir ("manda um mimo"; "obrigada pelo mimo!" não).
_PEDE_BRINDE = re.compile(
    r"\b(?:brindes?|amostras?|cortesia|presente\s+junto)\b"
    r"|\b(?:mand|envi|ganh|vem|dao|da|dar|tem|ter|sai|poe|coloc|bot)\w*\s+(?:\w+\s+){0,3}?"
    r"(?:de\s+graca|gratis|mimos?|mimozinhos?)\b"
)
# As pistas próprias do agente para a régua (revisão 2 de 20/10/2026) — as
# do legado (`ia.pistas_de_categoria`) não pegam as formas comuns e não mudam:
#   7  segurar o envio: "dá pra segurar o envio?", "me arrependi, não envia";
_PEDE_SEGURAR = re.compile(
    r"\bsegur\w*\s+(?:o\s+|meu\s+|esse\s+|este\s+)?(?:envio|pedido|produto|encomenda|postagem"
    r"|despacho)\b"
    r"|\b(?:nao|n)\s+(?:envie|enviem|envia\s+(?:nao|mais|ainda|por\s+favor|pfv|pf)|mande|mandem"
    r"|manda\s+(?:nao|mais|ainda|por\s+favor|pfv|pf)|despache|despachem|poste|postem)\b"
    r"|\b(?:desist\w*|arrepend\w*)\b"
    # (revisão "furos" de 20/10/2026) "mudei de ideia", "comprei por engano/
    # sem querer/errado", "não precisa mais enviar", "quero desfazer a
    # compra", "não quero receber", "não vou mais precisar", "pode parar o
    # envio?" (em produção, 60 dias: 8 com "comprei/pedi errado").
    r"|\bmudei\s+de\s+ideia\b"
    r"|\b(?:comprei|pedi|fiz\s+o\s+pedido|cliquei|finalizei)\s+(?:\w+\s+){0,2}?(?:errad\w*"
    r"|por\s+engano|sem\s+querer|sem\s+perceber|duplicad\w*|duas\s+vezes|repetid\w*)"
    r"|\b(?:nao\s+)?precisa\s+(?:mais\s+)?(?:enviar|mandar|despachar|postar)\b"
    r"|\bdesfaz\w*\s+(?:a\s+|essa\s+|esta\s+|minha\s+|o\s+|esse\s+|meu\s+)?(?:compra|pedido)\b"
    r"|\bnao\s+(?:quero|queria|desejo)\s+(?:mais\s+)?(?:receber|o\s+produto|o\s+pedido|a\s+compra"
    r"|a\s+encomenda|comprar)\b"
    r"|\bnao\s+vou\s+(?:mais\s+)?(?:precisar|querer|usar)\b"
    r"|\b(?:parar|pare|paralis\w*|suspend\w*|interromp\w*|barr\w*|bloque\w*)\s+(?:o\s+|a\s+)?"
    r"(?:envio|entrega|postagem|despacho|pedido)\b"
)
#   8  outro endereço: "o número da minha casa está errado", "pode entregar
#      na casa da minha mãe?";
_PEDE_ENDERECO = re.compile(
    r"\b(?:numero\s+d[aoe]\s+(?:minha\s+|meu\s+)?(?:casa|residencia|predio|endereco|rua|apto"
    r"|apartamento)|complemento|apto|apartamento|bloco|cep|bairro|rua|endereco)\s+(?:\w+\s+){0,4}?"
    r"(?:errad\w*|incorret\w*|faltando|trocad\w*)\b"
    r"|\b(?:outro|novo)\s+endereco\b|\bendereco\s+(?:errad\w*|incorret\w*|antigo|novo|diferente)\b"
    r"|\bentreg\w*\s+(?:\w+\s+){0,2}?(?:na|no|em)\s+(?:casa|endereco|apartamento|trabalho|empresa"
    r"|servico)\s+d[aeo]s?\b"
    r"|\bentreg\w*\s+(?:\w+\s+){0,2}?(?:no|na)\s+(?:meu|minha)\s+(?:trabalho|servico|empresa"
    r"|escritorio)\b"
    # (revisão "furos") mandar/enviar para a casa de alguém ou o trabalho,
    # esqueci/faltou/errei o complemento/número/apto, "mudei de casa", outra
    # cidade, o nome de quem recebe, "coloca o apto 32".
    r"|\b(?:mand|envi|entreg|lev)\w*\s+(?:\w+\s+){0,2}?(?:para|pra|pro|na|no|em)\s+(?:a\s+|o\s+)?"
    r"(?:casa|trabalho|empresa|servico|escritorio|endereco|apartamento)\s+d[aeo]s?\b"
    r"|\b(?:mand|envi|entreg|lev)\w*\s+(?:\w+\s+){0,2}?(?:pro|pra|para\s+o|no|ao)\s+meu\s+"
    r"(?:trabalho|servico|escritorio|emprego)\b"
    r"|\b(?:esqueci|esquecemos|faltou|faltava|falta|errei|erramos|digitei|coloquei|botei)\s+"
    r"(?:de\s+)?(?:colocar\s+|por\s+|botar\s+|informar\s+|preencher\s+)?(?:\w+\s+){0,2}?"
    r"(?:complemento|numero|apto|apartamento|bloco|endereco|cep|bairro|rua|casa|referencia|lote"
    r"|quadra)\b"
    r"|\bmudei\s+de\s+(?:casa|endereco|cidade|apartamento|ape|estado)\b"
    r"|\b(?:mand|envi|entreg)\w*\s+(?:\w+\s+){0,2}?(?:para|pra|pro|em|na|no)\s+outr[ao]\s+"
    r"(?:cidade|estado|endereco|casa|lugar|rua)\b"
    r"|\bnome\s+d[eo]\s+quem\s+(?:vai\s+)?receb\w*|\b(?:mud|troc|alter|corrig)\w*\s+(?:o\s+)?"
    r"(?:nome\s+)?(?:do\s+|de\s+)?(?:destinatario|recebedor|quem\s+recebe)\b"
    r"|\b(?:coloca|coloque|acrescenta|acrescente|adiciona|adicione|inclui|inclua|bota|bote|poe"
    r"|ponha)\s+(?:o\s+|a\s+)?(?:numero\s+(?:do\s+|da\s+)?)?(?:apto|apartamento|bloco|complemento"
    r"|numero|casa|lote|quadra|ap)\b"
)
#   9  a NF no CNPJ: "preciso da nota no meu cnpj";
_PEDE_NF_CNPJ = re.compile(
    r"\b(?:nota|nf|nfe|nota\s+fiscal|danfe)\b.{0,40}\b(?:cnpj|inscricao\s+estadual|razao\s+social)\b"
    r"|\b(?:cnpj|inscricao\s+estadual|razao\s+social)\b.{0,40}\b(?:nota|nf|nfe|danfe)\b"
    # (revisão "furos") a DANFE, o XML, a nota com o nome errado, a nota em
    # nome da empresa (em produção, 60 dias: 3 com NF + empresa/xml/nome errado).
    r"|\b(?:danfe|xml)\b"
    r"|\b(?:nota|nf|nfe|nota\s+fiscal)\b.{0,40}\b(?:nome\s+(?:\w+\s+)?errad\w*|errad\w*"
    r"|incorret\w*|empresa|razao)\b"
    r"|\b(?:em|no)\s+nome\s+d[ae]\s+(?:minha\s+|da\s+|nossa\s+)?empresa\b"
)
#   11 o entregador disse que entregou e não chegou; o pacote sumiu.
_DISSE_QUE_ENTREGOU = re.compile(
    r"\b(?:disse|diz|falou|fala|alega|alegou|informou|informa|marcou|colocou|botou)\s+(?:que\s+)?"
    r"(?:ja\s+)?(?:foi\s+)?(?:entregou|entregaram|entregue|recebid[oa])\b"
)
#   11 (revisão "furos") entregue no lugar errado ou a outra pessoa, o
#      rastreio parado há dias, "roubaram meu pacote".
_ENTREGA_ERRADA = re.compile(
    r"\bentreg\w*\s+(?:\w+\s+){0,2}?(?:na|no|em|para|pra|pro|a)\s+(?:casa|endereco|lugar"
    r"|pessoa|vizinho|vizinha|apartamento|predio|rua|cidade|bloco)\s+errad\w*"
    r"|\bentreg\w*\s+(?:\w+\s+){0,2}?(?:em|no|na|para|pra|pro|a|ao)\s+outr[ao]\s+(?:casa|endereco"
    r"|lugar|pessoa|vizinho|apartamento|predio|rua|cidade|bloco|cliente)\b"
    r"|\bdeix\w*\s+(?:\w+\s+){0,2}?(?:em|no|na|com)\s+outr[ao]\s+(?:lugar|casa|endereco|pessoa"
    r"|vizinho|apartamento|predio)\b"
    r"|\b(?:casa|endereco|apartamento|predio)\s+errad\w*\b"
)
# As mesmas palavras pedem a mudança ("coloquei o endereço errado", "pode entregar em outro
# endereço?"). No Mercado Livre, onde a loja não altera, a separação é pela entrega: feita, ou a
# caminho do lugar errado, é chamado. O verbo que também fala de outra coisa ("recebi a
# confirmação", "vocês já enviaram", "foi postado") só conta colado ao lugar errado: "mandaram para
# o endereço errado" e o pacote "andando em endereço errado" (18f03bf2) são a entrega; "já enviaram,
# pode mudar?" é o pedido. O lugar errado é o lugar: "o produto errado" e "outro dia" são outra
# coisa, e o endereço antigo é o errado.
_LUGAR_DO_ENDERECO = (
    r"(?:casa|endereco|lugar|pessoa|vizinh[oa]|apartamento|predio|rua|cidade|bloco|bairro|numero|cep"
    r"|estado)"
)
_LUGAR_ERRADO_SEM_PREPOSICAO = (
    rf"(?:{_LUGAR_DO_ENDERECO}\s+(?:errad\w*|antig\w*)"
    r"|outr[ao]\s+(?:casa|endereco|lugar|pessoa|vizinh[oa]|apartamento|predio|rua|cidade|bloco"
    r"|bairro|estado|cliente))\b"
)
_LUGAR_ERRADO = (
    r"(?:(?:para|pra|pro|no|na|em|num|numa|a|ao|com)\s+)?(?:(?:o|a|um|uma|meu|minha)\s+)?"
    rf"{_LUGAR_ERRADO_SEM_PREPOSICAO}"
)
_VAO_ATE_O_LUGAR = (
    r"(?:(?:parar|enviad[oa]|mandad[oa]|despachad[oa]|postad[oa]|levad[oa]|ja|mesmo|sim|meu|minha|o"
    r"|a|pedido|pacote|encomenda|produto|celular|caixa)\s+){0,3}?"
)
# O "é entregue" e o "que entregue" não são o fato, e o "entregou" depois de "e" e de "que" é ("veio
# e entregou", "disse que entregou").
_ENTREGOU = (
    r"(?<!nao )(?<!n )\b(?:entregaram|entregou)\b"
    r"|(?<!nao )(?<!n )(?<!nao foi )(?<!n foi )(?<!ser )(?<!sera )(?<!for )(?<!que )(?<!seja )"
    r"(?<!favor )(?<!e )(?<!eh )\bentregues?\b"
)
_VERBO_NO_LUGAR_ERRADO = (
    r"\b(?:deixaram|deixou|levaram|levou|entregando|mandaram|mandou|mandando|mandad[oa]|enviaram"
    r"|enviou|enviando|enviad[oa]|despachad[oa]|postad[oa]|chegou|chegaram|chegando|andando|andou"
    rf"|rodando|rodou|circulando)\s+{_VAO_ATE_O_LUGAR}{_LUGAR_ERRADO}"
)
_ENTREGA_NO_LUGAR_ERRADO = re.compile(_VERBO_NO_LUGAR_ERRADO)
_ENTREGA_JA_FEITA = re.compile(
    rf"{_ENTREGOU}|{_VERBO_NO_LUGAR_ERRADO}|\b(?:outr[ao]\s+pessoa|quem)\s+(?:recebeu|assinou)\b"
)
# "Foi", "veio" e "indo" nem sempre têm o pacote por sujeito ("a compra foi com o endereço errado",
# "estou indo para outra cidade"): com o pedido de mudar na mesma fala, são o pedido.
_A_CAMINHO_DO_LUGAR_ERRADO = re.compile(
    r"(?<!estou )(?<!to )(?<!tou )(?<!vou )(?<!estamos )\b(?:foi|foram|veio|vieram|indo)\s+"
    rf"{_VAO_ATE_O_LUGAR}{_LUGAR_ERRADO}"
    rf"|\b(?:entreg\w*|passou|passaram)\s+(?:\w+\s+){{0,2}}?(?:na|no|em|para|pra|pro|a)\s+"
    rf"{_LUGAR_DO_ENDERECO}\s+errad\w*"
    r"|\b(?:errou|erraram)\s+(?:\w+\s+){0,2}?(?:endereco|cep|casa|rua|numero)\b"
)
_PEDE_PARA_MUDAR = re.compile(
    r"\b(?:quero|queria|preciso|precisava|pode|podem|poderia|posso|tem\s+como|teria\s+como|consegue"
    r"|conseguem|conseguiria|da\s+pra|da\s+para|gostaria|como)\s+(?:de\s+)?(?:\w+\s+){0,2}?"
    r"(?:alterar|mudar|trocar|corrigir|atualizar|arrumar|consertar|editar|ajustar)\b"
)
# A entrega que não aconteceu também não é pedido ("ia entregar no meu endereço e não entregaram"),
# a menos que ele peça a mudança com todas as letras ("ainda não chegou e quero mudar o endereço").
_ENTREGA_QUE_FALHOU = re.compile(
    r"\b(?:nao|n)\s+(?:me\s+|nos\s+)?(?:entregaram|entregou|entregue|foi\s+entregue)\b"
)
# A entrega feita no lugar errado fora das formas de `_ENTREGA_ERRADA` ("entregaram no vizinho",
# "o correio entregou no número errado", "foi entregue em outro bairro"). Só o ML: lá a separação
# acima tirou o chamado de quem só pede a mudança, e este é quem não pode perdê-lo.
_ENTREGA_FEITA_NO_LUGAR_ERRADO = re.compile(
    r"(?:(?<!nao )(?<!n )\b(?:entregaram|entregou|deixaram|deixou|levaram|levou)\b"
    r"|(?<!nao )(?<!n )(?<!nao foi )(?<!n foi )(?<!ser )(?<!sera )(?<!for )(?<!que )(?<!seja )"
    r"(?<!favor )(?<!e )(?<!eh )\bentregues?\b)"
    rf"[^.!?]{{0,40}}?(?:\bvizinh\w*|\b{_LUGAR_ERRADO_SEM_PREPOSICAO}"
    r"|\bnao\s+e\s+(?:o\s+)?meu\s+endereco\b)"
)
_RASTREIO_PARADO = re.compile(
    r"\b(?:rastreio|rastreamento|pedido|encomenda|pacote|status|codigo)\s+(?:\w+\s+){0,2}?"
    r"(?:parad\w*|parou|nao\s+(?:atualiza|anda|muda|movimenta|mexe|sai\s+do\s+lugar)\w*"
    r"|sem\s+(?:atualiza|movimenta)\w*)\s+(?:\w+\s+){0,2}?(?:ha|faz|tem|desde|a|por)\s+"
    r"(?:\d+|uns|umas|mais\s+de\s+\d+|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|quinze"
    r"|vinte|muitos|varios)\s*(?:dias?|semanas?|mes|meses)\b"
)
_SUMIU = re.compile(
    r"\b(?:pacote|encomenda|pedido|produto|caixa|entrega|mercadoria)\s+(?:\w+\s+){0,2}?"
    r"(?:sumiu|desapareceu|se\s+perdeu|perdeu|foi\s+perdid[oa]|extraviou)\b"
    r"|\bnao\s+(?:achei|acho|encontrei|encontro|localizei)\s+(?:o\s+|a\s+|meu\s+|minha\s+)?"
    r"(?:pacote|encomenda|caixa|mercadoria)\b"
)


# ── A entrega atrasada (item 22 da auditoria ao vivo, 22/10/2026) ─────────
#
# Barbosa Shopee, conversa ce443965…: "Meu pedido não chegou / E a data limite
# foi hoje / Solicito reembolso", o pedido postado em 09/10 e não entregue. Seis
# rascunhos em 4 h 30 (c4228c07, 68f6992d, 4c71796f, 85e722a3, 10064314,
# 440a83e7) responderam "o reembolso é pedido ao receber" — a orientação de quem
# DESISTE de um pedido em dia, não a de quem reclama que não chegou. A prática
# aprovada pelo dono (21/10/2026, Shopee): atraso e o cliente pede ajuda → uma
# pessoa abre o chamado com a plataforma; o agente não promete nada. Desenho da
# revisão (wf_5822ccf2-803, "correcao_ajustada"): o código decide, sem número
# nenhum no pacote (nada de "envio_atrasado" que vire lastro), por último na
# régua 11 (o "devolvido ao remetente" e o "consta entregue" vencem).

# Os dias desde a postagem (São Paulo) a partir dos quais a Shopee conta como
# atraso sem o cliente dizer que a data passou: ~p82 do tempo da coleta até a
# entrega do Shopee Xpress em produção (n=3.960, 60 dias até 21/10/2026: p50 6,0;
# p75 8,3; p90 12,1). Decisão pendente do dono (N=10 e se vale para ML/TikTok).
DIAS_ATRASO_SHOPEE = 10
# O status do retrato da plataforma (`dados.pedido_mkt`) do MESMO pedido que diz
# entregue — o espelho da logística pode estar dias atrasado (3,4% das conversas
# da Shopee com o retrato entregue não têm a entrega na logística nem o 83953).
STATUS_ENTREGUE_NO_RETRATO = frozenset({"TO_CONFIRM_RECEIVE", "COMPLETED"})
STATUS_LOGISTICA_ENTREGUE_NO_RETRATO = frozenset({"LOGISTICS_DELIVERY_DONE", "DELIVERED"})
# O comprador já abriu devolução/reembolso na Shopee ("Em devolução").
STATUS_EM_DEVOLUCAO_NO_RETRATO = frozenset({"TO_RETURN"})

# O cliente reclama que o pedido não chegou ou atrasou. "Não recebi/não chegou"
# com outro objeto (a nota, o código, o reembolso, a mensagem) não é a entrega.
_OBJETO_QUE_NAO_E_A_ENTREGA = (
    r"(?:nota|nf|nfe|danfe|codigo|rastreio|reembolso|estorno|dinheiro|valor|pix|cupom"
    r"|mensage\w*|respost\w*|e-?mail|email|sms|link|boleto|comprovante)"
)
# Revisão da rodada 6 (22/10/2026, os falsos positivos do corpus de 30 dias): "não
# chegou ASSIM", "não veio com o carregador", "não chegou funcionando" — o defeito ou
# o item que falta, não a entrega.
_DO_JEITO_QUE_CHEGOU = (
    r"(?:assim|desse\s+jeito|deste\s+jeito|dessa\s+forma|desta\s+forma|com|sem|funcionando"
    r"|ligando|carregando|cert[oa]|corret[oa]|direito|complet[oa]|quebrad\w*|danificad\w*"
    r"|amassad\w*|errad\w*)"
)
_NAO_CHEGOU = re.compile(
    # Revisão da rodada 6: também "não foi entregue" (o `_NAO_RECEBEU` já o tinha).
    r"\b(?:nao|n|ainda\s+nao|nunca)\s+(?:me\s+|nos\s+)?(?:chegou|chegaram|recebi|recebemos"
    r"|foi\s+entregue)\b"
    r"(?!\s+(?:(?:a|o|as|os|meu|minha|meus|minhas|nenhum|nenhuma|nem)\s+)?"
    rf"{_OBJETO_QUE_NAO_E_A_ENTREGA}\b)"
    rf"(?!\s+{_DO_JEITO_QUE_CHEGOU}\b)"
    # "Não veio" só sozinho ou com o pedido ("não veio o carregador" é item faltando).
    r"|\b(?:nao|n|ainda\s+nao|nunca)\s+(?:me\s+)?(?:veio|vieram)\b(?=\s*(?:$|[.,;!?]|ainda\b"
    r"|ate\b|nada\b|(?:(?:o|a)\s+)?(?:meu\s+|minha\s+)?(?:pedido|encomenda|pacote|compra)\b))"
    # Revisão da rodada 6: "não entregaram meu pedido" — também só sozinho ou com o
    # pedido ("não entregaram o carregador" é item faltando).
    r"|\b(?:nao|n|ainda\s+nao|nunca)\s+(?:me\s+|nos\s+)?(?:entregaram|entregou)\b"
    r"(?=\s*(?:$|[.,;!?]|ainda\b|ate\b|nada\b|(?:(?:o|a)\s+)?(?:meu\s+|minha\s+)?"
    r"(?:pedido|encomenda|pacote|compra|produto|celular|aparelho|mercadoria)\b))"
)
# O objeto logo ANTES do "não chegou" ("a nota fiscal não chegou", "o reembolso
# ainda não chegou"): não é a entrega. "Quero reembolso pois não chegou" é.
_OBJETO_ANTES = re.compile(
    rf"\b{_OBJETO_QUE_NAO_E_A_ENTREGA}(?:\s+(?:fiscal|eletronica|de\s+rastreio|do\s+rastreio"
    r"|do\s+pedido|da\s+compra))?\s+(?:ainda\s+|tambem\s+|ate\s+agora\s+)?$"
)
_RECLAMA_ATRASO = re.compile(
    # Revisão da rodada 6: "cadê O MEU pedido" (o determinante e o possessivo juntos).
    r"\bcade\s+(?:(?:o|a|os|as)\s+)?(?:meu\s+|minha\s+|meus\s+|minhas\s+)?(?:pedido|encomenda"
    r"|pacote|produto|compra|entrega|celular|aparelho|mercadoria)s?\b"
    r"|\b(?:pedido|encomenda|pacote|entrega|rastreio|envio)\s+(?:\w+\s+){0,2}?parad[oa]\b"
    # "Era pra ter chegado", "deveria ter chegado": a reclamação e a data juntas.
    r"|\b(?:era|eram|deveria|deveriam|devia)\s+(?:pra\s+|para\s+)?(?:ter\s+)?(?:chegado"
    r"|sido\s+entregue)\b"
)
# "Atrasado", "demorando": a demora DA ENTREGA. Revisão da rodada 6 (o corpus de 30
# dias): "o reembolso está demorando", "demorando demais a devolução", "demorando
# para confirmar", "demorou pra desligar" — a demora de outra coisa (`_demora_da_entrega`).
_DEMORA = re.compile(
    r"\b(?:atras(?:ad[oa]s?|ou|o|aram|ando)|demor(?:ando|ou|ado|ada|a\s+muito|a\s+demais))\b"
)
# Só o que é a ENTREGA (o "celular" e o "aparelho" também são o defeito: "o celular
# demorou pra desligar").
_SUJEITO_DA_ENTREGA = re.compile(
    r"\b(?:pedido|encomenda|pacote|entrega|envio|compra|mercadoria|rastreio|frete"
    r"|transportadora|correios?)\b"
)
_OBJETO_DA_DEMORA = re.compile(
    rf"\b(?:{_OBJETO_QUE_NAO_E_A_ENTREGA}|devoluc\w*|troca|confirm\w*|respond\w*|atend\w*"
    r"|aprova\w*|analis\w*|carreg\w*|deslig\w*|(?:re)?lig(?:ar|a|ando)|(?:re)?inici\w*"
    r"|abri\w*|instal\w*|baix\w*|atualiz\w*|estorn\w*)\b"
)
# A data que já passou (o "previsão/prazo passou", "a data limite foi hoje", "era
# pra ter chegado"). Sem o marcador de passado, "qual a data limite pra chegar?"
# não é atraso. Revisão da rodada 6 (22/10/2026): o "hoje" sem verbo no passado ("a
# data limite é hoje", "deveria chegar hoje") só vale do fim do dia em diante
# (`_PRAZO_HOJE`, `HORA_FIM_DO_DIA`); a data que MUDOU ("foi atualizada pro dia 30",
# "a previsão mudou") não é a que passou; "qual era a data limite?" é pergunta.
_DATA_DO_PRAZO = r"data\s+(?:limite|prevista|maxima|estimada|de\s+entrega|da\s+entrega)"
_NAO_MUDOU = (
    r"(?!\s+(?:alterad|atualizad|mudad|prorrogad|adiad|estendid|remarcad|reagendad"
    r"|postergad)\w*)"
)
_PASSADO = rf"(?:(?:foi|era){_NAO_MUDOU}|passou|venceu|vencid[oa]|expirou|acabou|estourou)"
_PRAZO_VENCIDO = re.compile(
    rf"\b{_DATA_DO_PRAZO}\b[^.?!\n]{{0,30}}?\b(?:{_PASSADO}|ontem|anteontem)\b"
    rf"|(?<!qual\s)(?<!quando\s)\b(?:{_PASSADO}|ontem)\s+(?:\w+\s+){{0,2}}?(?:a\s+)?"
    rf"{_DATA_DO_PRAZO}\b"
    r"|\b(?:previsao|prazo)\s+(?:\w+\s+){0,3}?(?:ja\s+)?(?:passou|venceu|vencid[oa]|acabou"
    r"|expirou|estourou)\b"
    r"|\b(?:passou|venceu|acabou|estourou|expirou)\s+(?:d[oa]\s+|o\s+|a\s+)?(?:prazo|previsao"
    r"|data)\b"
    r"|\b(?:era|eram|era\s+pra|era\s+para|deveria|deveriam|devia)\s+(?:pra\s+|para\s+)?"
    r"(?:ter\s+)?(?:chegado|chegar\s+(?:ate\s+)?(?:ontem|anteontem)|sido\s+entregue|entregue)\b"
    # Revisão da rodada 6: "estava prevista para ontem", "o prazo era até ontem".
    r"|\b(?:previst[oa]|prazo)\s+(?:\w+\s+){0,2}?(?:para|pra|pro|era|ate)\s+(?:ate\s+)?"
    r"(?:ontem|anteontem)\b"
)
# O "hoje" sem verbo no passado ("a data limite é hoje", "deveria chegar hoje"): a
# entrega ainda pode chegar no dia — só vale a partir de `HORA_FIM_DO_DIA` (São Paulo).
HORA_FIM_DO_DIA = 18
_PRAZO_HOJE = re.compile(
    rf"\b{_DATA_DO_PRAZO}\b[^.?!\n]{{0,30}}?\bhoje\b"
    rf"|\bhoje\s+(?:\w+\s+){{0,2}}?(?:a\s+)?{_DATA_DO_PRAZO}\b"
    r"|\b(?:era|eram|deveria|deveriam|devia)\s+(?:pra\s+|para\s+)?(?:ter\s+)?chegar\s+"
    r"(?:ate\s+)?hoje\b"
    r"|\b(?:previst[oa]|prazo)\s+(?:\w+\s+){0,2}?(?:para|pra|pro|era|e|ate)\s+(?:ate\s+)?hoje\b"
)
# O prazo À FRENTE dito pelo próprio cliente ("o prazo vai até sexta", "a data limite
# é até dia 30"): a régua dos dias da Shopee não vale (revisão da rodada 6).
_DIA_DA_SEMANA = r"(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-?feira)?"
_PRAZO_A_FRENTE = re.compile(
    r"\b(?:prazo|previsao|estimativa|entrega|data(?:\s+(?:limite|prevista|maxima|estimada"
    r"|de\s+entrega|da\s+entrega))?)\s+(?:\w+\s+){0,2}?(?:vai|e|fica|seria)\s+ate\s+"
    r"(?:(?:a|o)\s+)?(?:proxim[oa]\s+)?"
    rf"(?P<quando>depois\s+de\s+amanha|amanha|{_DIA_DA_SEMANA}|dia\s+\d{{1,2}}(?:/\d{{1,2}})?"
    r"|\d{1,2}/\d{1,2})\b"
)
# A condição do PRÓPRIO cliente (o 7f0c1b4e: "assim que chegar posso devolver?"):
# ele espera a chegada — não é reclamação de atraso.
# "Quando VAI chegar?" é pergunta, não condição: o verbo auxiliar no meio não vale.
# Revisão da rodada 6 (22/10/2026): nem "quando devo/posso/irei/consigo receber?",
# nem a oração que termina na pergunta ("quando o pedido chegar?").
_CONDICAO_DO_CLIENTE = re.compile(
    r"\b(?:assim\s+que|quando|depois\s+que|logo\s+que)\s+"
    r"(?:(?!(?:vai|vao|ira|irao|irei|vou|devo|devem|deve\w*|posso|pode\w*|consig\w*|consegu\w*"
    r"|sera|serei|terei|tenho)\b)\w+\s+){0,3}?"
    r"(?:chegar|chegarem|receber|recebermos|for\s+entregue)\b(?!\s*\?)"
)


def _nao_chegou_a_entrega(plano: str) -> bool:
    """O "não chegou/não recebi/não veio/não entregaram" sem outro objeto antes ou depois."""
    return any(
        not _OBJETO_ANTES.search(plano[max(0, m.start() - 40) : m.start()])
        for m in _NAO_CHEGOU.finditer(plano)
    )


def _demora_da_entrega(plano: str, m: re.Match[str]) -> bool:
    """O "atrasado/demorando" é da entrega? O pedido logo antes (até 3 palavras) diz que
    sim; outra coisa perto (até 3 palavras antes ou depois: o reembolso, a devolução, a
    resposta, ligar/carregar) diz que não. Revisão da rodada 6 (22/10/2026).

    Revisão 2 da rodada 6: só as 3 palavras de cada lado (`rsplit`/`split` com o
    limite) — o `split()` do texto inteiro a cada ocorrência deixava a régua
    quadrática no texto longo (10 mil caracteres: 62 ms no `gatilhos`)."""
    antes = " ".join(plano[: m.start()].rsplit(None, 3)[-3:])
    depois = " ".join(plano[m.end() :].split(None, 3)[:3])
    if _SUJEITO_DA_ENTREGA.search(antes):
        return True
    return not _OBJETO_DA_DEMORA.search(f"{antes} {depois}")


def reclama_que_nao_chegou(plano: str) -> bool:
    """O cliente reclama que o pedido não chegou ou atrasou (o texto na forma de
    busca: sem acento, minúsculo)? PURA. Item 22 (22/10/2026).

    "Não chegou/não recebi/não veio/não foi entregue/não entregaram" sem outro
    objeto (a nota, o código, o reembolso, a mensagem — antes ou depois; nem o
    "não chegou assim" do defeito), "cadê (o) meu pedido", o pedido "parado", e o
    "atrasado"/"demorando" da entrega (não o do reembolso ou da devolução).
    """
    if _nao_chegou_a_entrega(plano) or _RECLAMA_ATRASO.search(plano):
        return True
    return any(_demora_da_entrega(plano, m) for m in _DEMORA.finditer(plano))


def _hora_em_sao_paulo(agora: datetime) -> int:
    return (agora if agora.tzinfo else agora.replace(tzinfo=UTC)).astimezone(ia.SAO_PAULO).hour


def prazo_vencido(plano: str, agora: datetime | None = None) -> bool:
    """O cliente diz que a data limite ou a previsão já passou? PURA. Item 22.

    Revisão da rodada 6 (22/10/2026): com `agora`, o "hoje" sem verbo no passado
    ("a data limite é hoje") também vale — do fim do dia (`HORA_FIM_DO_DIA`) em diante.
    """
    if _PRAZO_VENCIDO.search(plano):
        return True
    return (
        agora is not None
        and _hora_em_sao_paulo(agora) >= HORA_FIM_DO_DIA
        and bool(_PRAZO_HOJE.search(plano))
    )


def cita_prazo_a_frente(plano: str, hoje: date) -> bool:
    """O próprio cliente diz que o prazo vai até um dia que ainda não chegou ("o prazo
    vai até sexta", "é até dia 30")? PURA. Revisão da rodada 6 (22/10/2026)."""
    for m in _PRAZO_A_FRENTE.finditer(plano):
        numeros = [int(n) for n in re.findall(r"\d{1,2}", m.group("quando"))]
        if not numeros:
            return True  # amanhã, sexta: à frente
        try:
            dia = date(hoje.year, numeros[1] if len(numeros) > 1 else hoje.month, numeros[0])
        except ValueError:
            continue
        if dia >= hoje:
            return True
    return False


def condicao_do_cliente(plano: str) -> bool:
    """O cliente fala da chegada como condição ("assim que chegar…")? PURA. Item 22."""
    return bool(_CONDICAO_DO_CLIENTE.search(plano))


def _instante(valor: Any) -> datetime | None:
    if isinstance(valor, datetime):
        quando = valor
    elif isinstance(valor, str) and valor.strip():
        try:
            quando = datetime.fromisoformat(valor.strip())
        except ValueError:
            return None
    else:
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def retrato_do_pedido(
    conversa: Any, ctx: Mapping[str, Any] | None, *, agora: datetime | None = None
) -> Mapping[str, Any] | None:
    """O retrato da plataforma (`dados.pedido_mkt`) só se for do MESMO pedido da
    conversa (o `pedido_marketplace`, o número do contexto, o pack/order do ML). PURA.

    Com `agora` (o `as_of` do replay), o retrato lido DEPOIS dele não vale: o
    replay das 20:47 não sabe do TO_RETURN das 01:25.
    """
    dados = getattr(conversa, "dados", None)
    retrato = dados.get("pedido_mkt") if isinstance(dados, Mapping) else None
    if not isinstance(retrato, Mapping):
        return None
    lido = _instante(retrato.get("atualizado_em"))
    if agora is not None and lido is not None:
        if lido > (agora if agora.tzinfo else agora.replace(tzinfo=UTC)):
            return None
    numero = str(retrato.get("pedido") or "").strip().lower()
    pedido = (ctx or {}).get("pedido") if isinstance(ctx, Mapping) else None
    pedido = pedido if isinstance(pedido, Mapping) else {}
    chaves = {
        str(c).strip().lower()
        for c in (
            getattr(conversa, "pedido_marketplace", None),
            pedido.get("numeroloja"),
            pedido.get("numero"),
            dados.get("pack_id"),
            dados.get("order_id"),
        )
        if c
    }
    return retrato if numero and numero in chaves else None


def _status_do_retrato(retrato: Mapping[str, Any] | None) -> tuple[str, str]:
    if not isinstance(retrato, Mapping):
        return "", ""
    logistica = retrato.get("logistica")
    status_log = logistica.get("status") if isinstance(logistica, Mapping) else None
    return str(retrato.get("status") or "").strip().upper(), str(status_log or "").strip().upper()


def entregue_no_retrato(retrato: Mapping[str, Any] | None) -> bool:
    """O retrato do pedido diz entregue (Shopee: TO_CONFIRM_RECEIVE, COMPLETED ou a
    logística LOGISTICS_DELIVERY_DONE; ML: o envio "delivered")? PURA. Item 22."""
    status, status_log = _status_do_retrato(retrato)
    return status in STATUS_ENTREGUE_NO_RETRATO or status_log in (
        STATUS_LOGISTICA_ENTREGUE_NO_RETRATO
    )


def em_devolucao_no_retrato(retrato: Mapping[str, Any] | None) -> bool:
    """O retrato do pedido está em devolução (Shopee TO_RETURN)? PURA. Item 22."""
    return _status_do_retrato(retrato)[0] in STATUS_EM_DEVOLUCAO_NO_RETRATO


def devolucao_na_plataforma(
    conversa: Any,
    recentes: Sequence[Any],
    ctx: Mapping[str, Any] | None,
    *,
    agora: datetime | None = None,
) -> bool:
    """O comprador já abriu devolução/reembolso na plataforma? PURA. Itens 22 e 24.

    O retrato do MESMO pedido em TO_RETURN (a Shopee: "Em devolução" — às 01:25 o
    pedido do ce443965 já estava assim) ou um cartão de devolução/reembolso da
    Shopee ABERTO na conversa (`cartoes_plataforma.devolucao_aberta_nos_cartoes`:
    às 01:37, "Não recebi meu pacote / Apenas Reembolso"). A loja responde a
    solicitação na Central do Vendedor: é a `reclamacao_aberta` da régua.

    Revisão da rodada 6 (22/10/2026, o replay de 90 dias): o cartão é só a PONTE
    até a reclamação chegar ao nosso banco (a sincronização leva ~1 h). Muita
    solicitação encerra sem cartão de encerramento no chat (o "Retornado -
    Pendente validação do vendedor" fica para sempre o último): o cartão que tem,
    no contexto, uma reclamação/devolução da plataforma encerrada DEPOIS dele (e
    até `agora`) já não vale (`_encerrada_depois`) — o 3571bd57 (aceita), o
    4107ce81 e o f706abaf (canceladas pelo comprador) seguravam todo turno.
    """
    if em_devolucao_no_retrato(retrato_do_pedido(conversa, ctx, agora=agora)):
        return True
    ctx = ctx if isinstance(ctx, Mapping) else {}
    return any(
        not _encerrada_depois(ctx, quando, agora)
        for quando in cartoes_plataforma.devolucoes_abertas_nos_cartoes(recentes)
    )


# Item 32 da auditoria ao vivo (22/10/2026, 3c — os rascunhos segurados × a equipe):
# a devolução já aberta na Shopee/TikTok em que a loja não tem nada a decidir agora (a
# plataforma espera o comprador postar, o pacote voltando, a análise da plataforma) é
# respondida pela equipe com o status ("está em análise; assim que liberar, o
# reembolso é feito pela plataforma!"). Pessoa só quando há o que aprovar ou decidir:
# a ação pendente da loja ("Responder à solicitação de devolução", "Conferir o pacote
# recebido e responder", "Confirmar ou recusar o pacote recebido", "Solicitar a
# compensação"), a disputa ou a mediação (tipo ≠ devolução), a reclamação do ML
# (`claim_ids`), o canal ou a etiqueta Reclamação, o chamado — e a ameaça jurídica,
# que é o gatilho 2 (não muda: decisão do dono pendente). E só nos estados de espera:
# a Shopee "Em andamento" (PROCESSING) e o TikTok "Esperando o comprador enviar"
# (AWAITING_BUYER_SHIP) — o "Pedido de devolução aberto" (REQUESTED) é a loja que
# responde, mesmo se a ação pendente ainda não veio da Logística. Medido em produção
# (22/10, 11:00): 54 devoluções abertas da Shopee em PROCESSING e 14 do TikTok em
# AWAITING_BUYER_SHIP sem ação pendente; 95 + 6 + 2 da Shopee e 60 do TikTok com ela
# (continuam com pessoa).
#
# Item 32, revisão (22/10/2026 — a rotina deixava sair sozinho o que é decisão da loja):
# dentro da devolução "Em andamento" sem ação pendente, "a Shopee recusou, vocês podem
# aceitar?", "posso devolver só o carregador?", "quero cancelar a devolução", "a
# transportadora perdeu o pacote da devolução" chegavam ao verificador sem nenhuma
# trava de código. Agora a rotina é uma lista POSITIVA, além do estado:
#   • o turno do cliente (a rajada e as perguntas pendentes) só pergunta o ANDAMENTO
#     ou o PRAZO do reembolso/da devolução (`pergunta_so_o_andamento`) — qualquer
#     pedido à loja (aceitar, aprovar, cancelar, trocar, devolver parte, ficar com o
#     produto, Pix), problema (perdeu, extraviou, sumiu, errado, não consegui postar,
#     prazo acabou, quebrado/danificado), ameaça ou atraso longo mantém pessoa; o
#     anexo no turno também (evidência é pessoa);
#   • a devolução INTERNA não mostra o pacote já recebido ("recebido…", "devolvido ao
#     estoque", "reembolso", o rastreio da volta entregue/em disputa): aí a loja tem
#     o que decidir (3 das 52 da Shopee em produção, uma há 16 dias);
#   • a chave `atendimento_agente_devolucao_rotina` (DESLIGADA por padrão): a rotina só
#     vale depois do OK do dono (pendente desde a rodada do item 32).
_PLATAFORMAS_DA_ROTINA = frozenset({"Shopee", "TikTok"})
# O estado da devolução interna (`contexto._devolucoes`) que ainda é espera: sem
# pacote recebido, sem reembolso, sem disputa. O resto (e o rastreio da volta
# entregue, em disputa ou julgado) é decisão da loja.
_DEVOLUCAO_INTERNA_EM_ESPERA = frozenset(
    {"em andamento", "pacote voltando", "processing", "awaiting_buyer_ship", "buyer_shipped_item"}
)
# O assunto do turno: o reembolso/a devolução…
_DO_REEMBOLSO = re.compile(r"\b(?:reembols\w*|estorn\w*|devolu\w*|devolv\w*|dinheiro|ressarc\w*)")
# … e o que se pergunta dele: o andamento ou o prazo.
_ANDAMENTO_OU_PRAZO = re.compile(
    r"\b(?:quando|que\s+dia|quanto\s+tempo|qual\s+(?:e\s+)?(?:o\s+)?prazo|prazo|demora\w*"
    r"|previsao|status|andamento|situacao|novidade\w*|em\s+que\s+pe|cai|caiu|cair|vai\s+cair"
    r"|ja\s+(?:caiu|saiu|foi|liberou|liberaram|voltou)|libera\w*|onde\s+(?:acompanho|vejo"
    r"|consigo\s+ver)|acompanh\w*|como\s+(?:esta|ta|fica|anda))\b"
)
# O pedido à loja, o problema na devolução e a ameaça: decisão da loja (pessoa).
_PEDIDO_NA_DEVOLUCAO = re.compile(
    r"\baceit\w*|\baprov\w*|\brecus\w*|\bnega(?:da|do|ram|r)\b|\bindefer\w*|\breprov\w*"
    r"|\bcancel\w*|\bdesist\w*|\bficar\s+com\b|\btroc(?:a|ar|o|am|aram|ou|ado|ada)\b"
    r"|\bso\s+(?:o|a|os|as|um|uma)\b|\bparcial\w*|\bparte\b|\bmetade\b"
    r"|\bperd(?:eu|eram|ido|ida|idos|idas|emos)\b|\bextravi\w*|\bsumi\w*|\broubad\w*"
    r"|\berrad\w*|\bnao\s+consegu\w*|\bnao\s+(?:deu|da)\s+(?:pra|para)\b"
    r"|\bprazo\s+(?:\w+\s+)?(?:acabou|expirou|venceu|passou|terminou)\b|\bexpir\w*"
    r"|\bvenc(?:eu|ido|ida)\b|\bpix\b|\bconta\s+(?:bancaria|corrente|poupanca)\b|\btransfer\w*"
    r"|\bdeposit\w*|\bboleto\b|\breclame\s+aqui\b|\bprocon\b|\badvogad\w*|\bjustica\b"
    r"|\bprocess(?:o|ar|arei|aremos)\b|\bjudicia\w*|\bquebr\w*|\bdanific\w*|\bamass\w*|\bdefeit\w*|\briscad\w*"
    r"|\bestragad\w*|\bavaria\w*|\bembalad\w*|\breceberam\b|\b(?:voce|voces|vc|vcs)\s+"
    r"(?:podem|pode|poderiam|poderia|consegue|conseguem|vao|vai|tem\s+como)\b"
    r"|\bquer(?:o|ia|emos)\b(?!\s+saber)|\bposso\b(?!\s+(?:acompanhar|ver|consultar|saber))"
    r"|\bpreciso\s+que\b|\babsurd\w*|\bdescaso\b|\bgolpe\w*|\bfraude\w*"
)
# O atraso longo ("já faz 40 dias que devolvi"): fora do prazo comum da plataforma.
_ATRASO_LONGO = re.compile(
    r"\b(?P<dias>\d{2,3})\s*dias\b|\b(?:um|1|dois|2|tres|3)\s+mes(?:es)?\b|\bsemanas\b"
)
# "Duas semanas" (14 dias) não chega ao `DIAS_DE_ATRASO_LONGO` (28/10/2026, 1e2dd5ac:
# "já fiz quase duas semanas" segurava o D1 que a régua dos dias deixaria passar): sai
# do texto antes do `_ATRASO_LONGO`. "Mais de duas semanas" e "duas semanas e meia"
# (ou "e 5 dias") continuam longos; "semanas" sem número também.
_DUAS_SEMANAS = re.compile(r"(?<!\bmais\sde\s)\b(?:duas|2)\s+semanas\b(?!\s+e\b)")


def _atrasos_longos(plano: str) -> Iterator[re.Match[str]]:
    """As menções de atraso do `_ATRASO_LONGO`, fora as "duas semanas" (`_DUAS_SEMANAS`)."""
    return _ATRASO_LONGO.finditer(_DUAS_SEMANAS.sub(" ", plano))


DIAS_DE_ATRASO_LONGO = 15


def pergunta_so_o_andamento(textos: Iterable[str | None]) -> bool:
    """O turno do cliente SÓ pergunta o andamento ou o prazo do reembolso/da devolução
    (ver acima)? PURA. Cada fala com texto (fora o reconhecimento e o cumprimento) é do
    assunto, alguma pergunta o andamento ou o prazo, e nenhuma pede, relata problema
    nem fala de atraso longo."""
    uteis = [t for t in textos if (t or "").strip() and not so_reconhecimento(t)]
    planos = [_plano_de(t) for t in uteis]
    planos = [p for p in planos if p and not _so_cumprimento_da_rotina(p)]
    if not planos:
        return False
    if any(_PEDIDO_NA_DEVOLUCAO.search(p) for p in planos):
        return False
    for p in planos:
        for m in _atrasos_longos(p):
            if m.group("dias") is None or int(m.group("dias")) >= DIAS_DE_ATRASO_LONGO:
                return False
    if not all(_DO_REEMBOLSO.search(p) or _ANDAMENTO_OU_PRAZO.search(p) for p in planos):
        return False
    return any(_DO_REEMBOLSO.search(p) and _ANDAMENTO_OU_PRAZO.search(p) for p in planos)


_CUMPRIMENTO_DA_ROTINA = frozenset(
    "oi ola bom boa dia tarde noite tudo bem td bom blz beleza".split()
)


def _so_cumprimento_da_rotina(plano: str) -> bool:
    palavras = re.findall(r"[a-z0-9]+", plano)
    return bool(palavras) and all(p in _CUMPRIMENTO_DA_ROTINA for p in palavras)


@functools.cache
def _status_da_rotina() -> frozenset[str]:
    """Os estados de espera (o código da plataforma e o texto da tela, que é o que o
    contexto traz: `reclamacoes.status_para_tela`)."""
    from app.services.atendimento import reclamacoes_devolucoes

    codigos = {("shopee", "PROCESSING"), ("tiktok", "AWAITING_BUYER_SHIP")}
    return frozenset(
        {c for _p, c in codigos} | {reclamacoes_devolucoes.STATUS_TELA[p][c] for p, c in codigos}
    )


def rotina_ligada() -> bool:
    """A chave da devolução de rotina (`atendimento_agente_devolucao_rotina`)."""
    from app.config import get_settings

    return bool(getattr(get_settings(), "atendimento_agente_devolucao_rotina", False))


def devolucao_de_rotina(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
) -> bool:
    """A conversa só tem devolução aberta na plataforma SEM nada para a loja decidir e
    o turno do cliente só pergunta o andamento (ver acima)? PURA (fora a chave). Sem
    nenhuma aberta no contexto, não (o cartão e o retrato em devolução sem a reclamação
    sincronizada continuam com pessoa). 04/11/2026: com o chat preso no pedido da devolução
    e o comprador tendo citado OUTRO pedido (`dados.pedido_citado`), ele pode estar falando
    de outra compra: vai para pessoa."""
    if not rotina_ligada():
        return False
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if getattr(conversa, "plataforma", None) not in ("shopee", "tiktok"):
        return False
    if foco_devolucao.citou_outro_pedido(conversa):
        return False
    if (
        getattr(conversa, "canal", None) == constantes.CANAL_RECLAMACAO
        or constantes.ETIQUETA_RECLAMACAO in etiquetas_da_conversa(conversa)
        or constantes.reclamacao_aberta(getattr(conversa, "dados", None))
        or ctx.get("chamados")
    ):
        return False
    abertas = [
        r for r in ctx.get("reclamacoes") or [] if isinstance(r, Mapping) and r.get("aberta")
    ]
    if not abertas or not all(
        r.get("tipo") == constantes.RECLAMACAO_TIPO_DEVOLUCAO
        and r.get("plataforma") in _PLATAFORMAS_DA_ROTINA
        and r.get("status") in _status_da_rotina()
        and not str(r.get("acao_pendente") or "").strip()
        for r in abertas
    ):
        return False
    if not all(
        isinstance(d, Mapping)
        and str(d.get("status") or "").strip().lower() in _DEVOLUCAO_INTERNA_EM_ESPERA
        for d in ctx.get("devolucoes") or []
    ):
        return False
    recentes = list(recentes)
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    if any(_e_anexo(m) for m in rajada):
        return False
    foco = ia.perguntas_pendentes(recentes, gatilho)
    textos = [m.texto for m in rajada if _do_cliente(m)] + [
        m.texto for m in foco if m not in rajada
    ]
    return pergunta_so_o_andamento(textos)


def rotina_do_turno(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
    sinais_do_cliente: Collection[str] = (),
) -> bool:
    """A marca da devolução de rotina do turno — a MESMA no gatilho 3, no pacote, nas
    checagens e no envio sozinho. A reclamação aberta em OUTRA conversa do comprador
    (o cartão Cliente) continua com pessoa. PURA (fora a chave)."""
    return "reclamacao_aberta" not in sinais_do_cliente and devolucao_de_rotina(
        conversa, ctx, recentes, gatilho
    )


# ── D1: "responde e marca" (decisão do dono, 23/10/2026 ~12:40) ───────────
#
# Hoje toda conversa com devolução/reclamação aberta na plataforma ia inteira para pessoa
# (o gatilho 3, "Reclamação aberta") e a resposta do agente nunca saía — nos turnos reais
# de 22–23/10 (c91b3ec2, 5f54187d, 51bcee3b, e9049190, db0bb8a9, 8e50fabf) o cliente só
# perguntava do dinheiro, contava que já tinha pedido o reembolso ou que o pedido não
# chegou, e a equipe respondia o status ("o reembolso é feito pela plataforma!"). Agora,
# com a devolução/reclamação ABERTA NA PLATAFORMA (Shopee/TikTok; nunca o chamado, nunca o
# atraso) e o turno só INFORMATIVO (o andamento do reembolso/da devolução, como postar ou
# mandar de volta, o que acontece agora, o "já pedi"/"não chegou"), o agente responde
# pelos dados (o estado da solicitação do bloco do pedido) e pela orientação aprovada, e a
# resposta PODE sair sozinha (com todas as checagens e o verificador) — E a conversa fica
# na Caixa Humano com a etiqueta da ação (aprovar/recusar na Central do Vendedor): a
# ação `reclamacao_aberta` vira "depois do envio" (`ACOES_POS_ENVIO`), não trava.
# Continua 100% pessoa: o pedido à loja (aceitar, aprovar, recusar, cancelar, trocar,
# devolver parte, ficar com o produto, Pix/dados bancários, desconto, NF), o problema
# (perdeu, extraviou, quebrado, defeito, a evidência — o anexo), a ameaça, o atraso longo,
# a insistência por pessoa, o chamado, a reclamação do ML e a de OUTRA conversa.
ACOES_POS_ENVIO = agente_ctx.ACOES_POS_ENVIO
# Itens 9 e 10 (03/11/2026): as que viram etiqueta (`etiquetas_do_turno`, `recibo_da_evidencia`).
ACOES_ETIQUETA = agente_ctx.ACOES_ETIQUETA
# O assunto do turno: o reembolso/a devolução, o envio de volta, o pedido que não chegou.
_DA_DEVOLUCAO_ABERTA = re.compile(
    r"\b(?:reembols\w*|estorn\w*|devolu\w*|devolv\w*|dinheiro|ressarc\w*|solicitac\w*"
    r"|reclamac\w*|disputa|mediac\w*)"
    r"|\b(?:postar|postagem|mandar\s+de\s+volta|enviar\s+de\s+volta|mando\s+de\s+volta"
    r"|envio\s+de\s+volta|ponto\s+de\s+(?:coleta|entrega)|agencia|etiqueta\s+de\s+devolu\w*)\b"
    r"|\b(?:nao|n|ainda\s+nao|nunca)\s+(?:me\s+)?(?:chegou|recebi|veio|entregaram)\b"
)
# O pedido à loja, a decisão, o problema, a evidência e a ameaça — pessoa (o
# `_PEDIDO_NA_DEVOLUCAO` da rotina, sem o "posso postar/enviar/mandar/levar" de quem
# pergunta COMO mandar de volta, mais a foto/o vídeo, o chamado, a NF e o desconto).
_DECISAO_NA_DEVOLUCAO = re.compile(
    r"\baceit\w*|\baprov\w*|\brecus\w*|\bnega(?:da|do|ram|r)\b|\bindefer\w*|\breprov\w*"
    r"|\bcancel\w*|\bdesist\w*|\bficar\s+com\b|\btroc(?:a|ar|o|am|aram|ou|ado|ada)\b"
    r"|\bso\s+(?:o|a|os|as|um|uma)\b|\bparcial\w*|\bparte\b|\bmetade\b"
    r"|\bperd(?:eu|eram|ido|ida|idos|idas|emos)\b|\bextravi\w*|\bsumi\w*|\broubad\w*"
    r"|\berrad\w*|\bnao\s+consegu\w*|\bnao\s+(?:deu|da)\s+(?:pra|para)\b"
    r"|\bprazo\s+(?:\w+\s+)?(?:acabou|expirou|venceu|passou|terminou)\b|\bexpir\w*"
    r"|\bvenc(?:eu|ido|ida)\b|\bpix\b|\bconta\s+(?:bancaria|corrente|poupanca)\b|\btransfer\w*"
    r"|\bdeposit\w*|\bboleto\b|\breclame\s+aqui\b|\bprocon\b|\badvogad\w*|\bjustica\b"
    r"|\bprocess(?:o|ar|arei|aremos)\b|\bjudicia\w*|\bquebr\w*|\bdanific\w*|\bamass\w*|\bdefeit\w*"
    r"|\briscad\w*|\bestragad\w*|\bavaria\w*|\bembalad\w*|\breceberam\b|\b(?:voce|voces|vc|vcs)\s+"
    r"(?:podem|pode|poderiam|poderia|consegue|conseguem|vao|vai|tem\s+como)\b"
    # "Quero o meu dinheiro de volta" com a devolução JÁ aberta é a própria solicitação
    # (28/10/2026, 1e2dd5ac: a equipe responde o status) — não é pedido à loja. Só quando
    # a FALA é só isso (até o fim, com "urgente", "logo", "por favor"…): "quero o
    # reembolso sem devolver/do frete/na conta" continua pedido (a revisão de 28/10).
    r"|\bquer(?:o|ia|emos)\b(?!\s+saber)(?!\s+(?:(?:o|a|meu|minha|esse|essa|este|esta)\s+)?"
    r"(?:dinheiro|reembolso|estorno|ressarcimento)(?:\s+de\s+volta)?"
    r"(?:\s+(?:urgente|logo|agora|ja|rapido|hoje|por\s+favor|nada\s+mais|so\s+isso))*"
    r"[\s.!?]*$)"
    r"|\bposso\b(?!\s+(?:acompanhar|ver|consultar|saber|postar|enviar|mandar|levar|entregar))"
    r"|\bpreciso\s+que\b|\babsurd\w*|\bdescaso\b|\bgolpe\w*|\bfraude\w*"
    r"|\bchamado\b|\bfoto\w*|\bvideo\w*|\bimage\w*|\bnota\s+fiscal\b|\bnf\b|\bdesconto\w*"
    r"|\bpessoa\b|\bhuman[oa]\b|\batendente\b|\bgerente\b|\bresponsavel\b"
    r"|\bresolv\w*|\bprovidenci\w*|\bfaz(?:em)?\s+alguma\s+coisa\b|\bme\s+ajud\w*"
)
# O que a fala do cliente relata ou pede e a régua acima não cobria (a revisão de
# 28/10/2026, quando o "quero o dinheiro" deixou de segurar sozinho): o produto com
# problema (o `_MOTIVO_COM_PROBLEMA` do cartão, sem o "falta" do "quanto tempo falta"),
# ficar com ele, a troca, a conta do banco, o frete e a parte do pedido.
_PROBLEMA_OU_PEDIDO_NA_FALA = re.compile(
    r"\busad[oa]s?\b|\bfalsific\w*|\bpirata\b|\bvazi[oa]\b|\bdiferente\b|\bincomplet\w*"
    r"|\bvencid\w*|\bnao\s+(?:funciona|liga|carrega|ligou|funcionou)\b"
    r"|\boutr[oa]\s+(?:modelo|aparelho|produto|cor|item|celular)\b|\bmand\w*\s+outr[oa]\b"
    r"|\bsem\s+devolv\w*|\bnao\s+(?:vou|quero|irei)\s+devolv\w*|\bnubank\b|\bbanco\b"
    r"|\bpicpay\b|\bmercado\s+pago\b|\bfrete\b|\bum\s+dos\b|\buma\s+das\b|\bdiferenca\b"
)
# A fala curta que segue a do assunto ("Porque só dia 30", "e agora?", "?"): sem o
# assunto, mas sem pedido nem problema, ela não tira o turno da informação.
MAX_PALAVRAS_FALA_CURTA = 10


def reclamacao_em_disputa(ctx: Mapping[str, Any] | None) -> bool:
    """Alguma reclamação/devolução aberta do pedido está em DISPUTA? PURA (28/10/2026,
    25c0a87f: a loja contestou e o cliente só pedia o reembolso). Na disputa — a loja
    contestou, a Shopee julgando, a TikTok com o pacote recusado — o que se diz entra
    nela e o reembolso não é certo: pessoa, nunca o D1. O status é o rótulo da tela
    (`reclamacoes_devolucoes.STATUS_TELA`, o mesmo de `contexto`)."""
    from app.services.atendimento.reclamacoes_devolucoes import STATUS_TELA

    em_disputa = {
        STATUS_TELA["shopee"]["SELLER_DISPUTE"],
        STATUS_TELA["shopee"]["JUDGING"],
        STATUS_TELA["tiktok"]["REJECT_RECEIVE_PACKAGE"],
    }
    ctx = ctx if isinstance(ctx, Mapping) else {}
    return any(
        isinstance(r, dict) and r.get("aberta") and r.get("status") in em_disputa
        for r in ctx.get("reclamacoes") or []
    )


def disputa_nos_cartoes(mensagens: Iterable[Any]) -> bool:
    """O último cartão de alguma solicitação de devolução/reembolso da Shopee no chat está
    em DISPUTA ("Disputa com a Shopee solicitada")? PURA. A ponte até a reclamação chegar
    ao banco (~1 h, `devolucao_na_plataforma`): sem ela, `reclamacao_em_disputa` não vê
    (a revisão de 28/10/2026). O cartão que não se lê não conta aqui."""
    ultimo: dict[str, cartoes_plataforma.DevolucaoNoCartao] = {}
    soltos: list[cartoes_plataforma.DevolucaoNoCartao] = []
    for m in mensagens:
        try:
            d = cartoes_plataforma.devolucao_do_cartao(getattr(m, "payload", None))
        except Exception:  # noqa: BLE001, S112 — o cartão ilegível já conta como aberto
            continue
        if d is None:
            continue
        if d.devolucao_id:
            ultimo[d.devolucao_id] = d
        else:
            soltos.append(d)
    return any(
        not d.encerrada and "disputa" in _plano_de(d.situacao or "")
        for d in (*ultimo.values(), *soltos)
    )


def turno_informativo_da_devolucao(
    textos: Iterable[str | None],
    *,
    defeito_da_solicitacao: bool = False,
    so_atendente: bool = False,
) -> bool:
    """O turno do cliente, com a devolução já aberta, só pede INFORMAÇÃO (ver acima)?
    PURA (D1). Há fala útil (fora o reconhecimento, o cumprimento, o "6" do menu e o
    "[Mensagem]" do cartão) e nenhuma pede/decide/relata problema (`_DECISAO_NA_DEVOLUCAO`)
    nem fala de atraso longo — da devolução ou de outro assunto (o portão, 27/10/2026).

    Item 7 da análise de 31/10–02/11 (o dono, 03/11/2026): `defeito_da_solicitacao` = o
    defeito que o cliente conta (`_DEFEITO_DA_SOLICITACAO`) é o motivo da devolução JÁ
    aberta — sai da fala antes da régua (quebrado, errado, usado... continuam com a
    pessoa); `so_atendente` = o turno só com o "6" do menu também é informativo (a
    resposta é o estado da solicitação; a insistência já é ação de pessoa à parte)."""
    planos = []
    atendente = False
    for t in textos:
        if not (t or "").strip() or so_reconhecimento(t):
            continue
        plano = _plano_de(t)
        if plano and ia._OPCAO_ATENDENTE.match(plano):
            atendente = True
            continue
        if not plano or _so_cumprimento_da_rotina(plano) or plano.strip("[] ") == "mensagem":
            continue
        if defeito_da_solicitacao:
            plano = " ".join(_DEFEITO_DA_SOLICITACAO.sub(" ", plano).split())
            if not plano:
                continue
        planos.append(plano)
    if not planos and so_atendente and atendente:
        return True
    if not planos or any(
        _DECISAO_NA_DEVOLUCAO.search(p) or _PROBLEMA_OU_PEDIDO_NA_FALA.search(p) for p in planos
    ):
        return False
    for p in planos:
        for m in _atrasos_longos(p):
            if m.group("dias") is None or int(m.group("dias")) >= DIAS_DE_ATRASO_LONGO:
                return False
    # O portão do dono (27/10/2026: "o D1 nunca valia"; Barbosa ao vivo, "Obrigado. Vocês
    # vendem também capinha para ele?" com a devolução aberta): o turno que só pede
    # INFORMAÇÃO — da devolução ou de outro assunto — responde e marca; a devolução segue
    # com a pessoa depois do envio. O pedido, a decisão, o problema, a evidência, a ameaça e
    # o atraso longo continuam fora (acima).
    return True


def devolucao_sem_acao_da_loja(conversa: Any, ctx: Mapping[str, Any] | None) -> bool:
    """D1: a devolução/reclamação aberta da conversa está só em ESPERA — nada para a loja
    fazer agora (a mesma régua de estado da devolução de rotina, sem o texto do turno: a
    Shopee "Em andamento"/o TikTok "Esperando o comprador enviar", sem ação pendente, e a
    devolução interna sem o pacote recebido) e sem chamado? PURA. A conversa que o agente
    respondeu com a ação pendente sai da Caixa Humano quando a pessoa agiu na plataforma
    (`humano._triar_do_agente`)."""
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if ctx.get("chamados") or constantes.reclamacao_aberta(getattr(conversa, "dados", None)):
        return False
    abertas = [
        r for r in ctx.get("reclamacoes") or [] if isinstance(r, Mapping) and r.get("aberta")
    ]
    if not abertas or not all(
        r.get("status") in _status_da_rotina() and not str(r.get("acao_pendente") or "").strip()
        for r in abertas
    ):
        return False
    return all(
        isinstance(d, Mapping)
        and str(d.get("status") or "").strip().lower() in _DEVOLUCAO_INTERNA_EM_ESPERA
        for d in ctx.get("devolucoes") or []
    )


def responde_e_marca_ligado() -> bool:
    """A chave do "responde e marca" (`atendimento_agente_responde_e_marca`, LIGADA por
    padrão: decisão do dono de 23/10/2026)."""
    from app.config import get_settings

    return bool(getattr(get_settings(), "atendimento_agente_responde_e_marca", True))


def responde_e_marca_do_turno(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
    sinais_do_cliente: Collection[str] = (),
    *,
    acoes: Iterable[str] | None = None,
    agora: datetime | None = None,
) -> bool:
    """O turno pode ser respondido E continuar marcado para pessoa (D1, ver acima)? PURA
    (fora a chave). Todas juntas: a chave ligada; Shopee ou TikTok; fora o canal de
    reclamação e a reclamação do ML (`claim_ids`); nenhuma reclamação de OUTRA conversa
    (o cartão Cliente); nenhum chamado no pedido; nenhuma em disputa
    (`reclamacao_em_disputa`); a devolução/reclamação ABERTA na
    plataforma (o contexto, o retrato em devolução ou o cartão aberto); a devolução de
    rotina não (ela nem precisa de pessoa); `acoes` (as do código, quando já se sabem)
    só as de `ACOES_POS_ENVIO`; nenhum anexo no turno; e o turno informativo
    (`turno_informativo_da_devolucao`)."""
    if not responde_e_marca_ligado():
        return False
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if getattr(conversa, "plataforma", None) not in ("shopee", "tiktok"):
        return False
    # O chat preso no pedido da devolução e o comprador citando outro (04/11/2026,
    # `foco_devolucao`): a resposta sairia sobre o pedido errado. Vai para pessoa.
    if foco_devolucao.citou_outro_pedido(conversa):
        return False
    # Item 7 da análise de 31/10–02/11 (o dono, 03/11/2026): a régua nova da devolução já
    # aberta (a disputa, o defeito que é o motivo dela e o "6" sozinho) com a chave das
    # etiquetas; desligada, a de antes.
    novo = etiquetas_ligadas()
    if (
        getattr(conversa, "canal", None) == constantes.CANAL_RECLAMACAO
        or constantes.reclamacao_aberta(getattr(conversa, "dados", None))
        or "reclamacao_aberta" in sinais_do_cliente
        or ctx.get("chamados")
        or (reclamacao_em_disputa(ctx) and not novo)
    ):
        return False
    if acoes is not None and not set(acoes) <= ACOES_POS_ENVIO:
        return False
    recentes = list(recentes)
    abertas = ia._reclamacoes_abertas(dict(ctx)) or devolucao_na_plataforma(
        conversa, recentes, ctx, agora=agora
    )
    if not abertas or rotina_do_turno(conversa, ctx, recentes, gatilho, sinais_do_cliente):
        return False
    if disputa_nos_cartoes(recentes) and not novo:
        return False
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    if any(_e_anexo(m) for m in rajada):
        return False
    foco = ia.perguntas_pendentes(recentes, gatilho)
    textos = [_texto_do_turno_d1(m) for m in rajada if _do_cliente(m)] + [
        m.texto for m in foco if m not in rajada
    ]
    return turno_informativo_da_devolucao(textos, defeito_da_solicitacao=novo, so_atendente=novo)


def disputa_do_turno(ctx: Mapping[str, Any] | None, recentes: Iterable[Any]) -> bool:
    """A devolução/reclamação aberta está em DISPUTA — pelo contexto ou pelo cartão do chat?
    PURA (item 7, 03/11/2026: a resposta informativa na disputa nunca dá o reembolso como
    certo, `checagens.conferir_responde_e_marca(disputa=True)`)."""
    return reclamacao_em_disputa(ctx) or disputa_nos_cartoes(recentes)


# Rodada "fechar o eval" (23/10/2026, 0e1493a92afe): o turno só com o cartão "[Shopee]
# Cliente abriu pedido de devolução/reembolso — motivo: Mudei de ideia" ficava fora do D1
# (o texto do cartão é "[Mensagem]"): o cartão ABERTO conta pelo que diz — a solicitação,
# o motivo e a solução —, e o motivo de problema (defeito, danificado, errado, faltando,
# diferente, falsificado, usado, vazio) segue com pessoa.
_MOTIVO_COM_PROBLEMA = re.compile(
    r"\bdefeit\w*|\bnao\s+(?:funciona|liga|carrega|ligou|funcionou)\b|\bdanific\w*|\bquebr\w*"
    r"|\bavaria\w*|\berrad\w*|\bfalt\w*|\bincomplet\w*|\bdiferente\b|\bfalsific\w*|\bpirata\b"
    r"|\busad[oa]\b|\bvazi[oa]\b|\bembalagem\b|\bamass\w*|\briscad\w*|\bvencid\w*|\bestragad\w*"
)


def _texto_do_turno_d1(m: Any) -> str | None:
    """O texto da fala para o D1: o cartão de devolução ABERTO vira o que ele diz (ver
    acima; com o motivo de problema, a palavra "defeito" — o turno fica com pessoa). PURA."""
    try:
        d = cartoes_plataforma.devolucao_do_cartao(getattr(m, "payload", None))
    except Exception:  # noqa: BLE001 — o cartão que não se lê fica como estava ("[Mensagem]")
        d = None
    if d is None or d.encerrada:
        return getattr(m, "texto", None)
    motivo = " ".join(x for x in (d.motivo, d.solucao) if x)
    plano = _plano_de(motivo)
    if _MOTIVO_COM_PROBLEMA.search(plano):
        # Item 7 (03/11/2026): o DEFEITO (não funciona) é o motivo que a régua do D1 tira da
        # fala com a devolução aberta; o resto do problema (danificado, errado, faltando…)
        # continua com a pessoa ("avaria").
        if _MOTIVO_COM_PROBLEMA.search(_DEFEITO_DA_SOLICITACAO.sub(" ", plano)):
            return "pedido de devolução aberto por avaria"
        return "pedido de devolução aberto por defeito"
    return f"pedido de devolução aberto: {motivo}" if motivo else "pedido de devolução aberto"


# ── Itens 2, 7, 9 e 10 da análise de 31/10–02/11 (o dono, 03/11/2026) ──────
#
# "Aplique as correções": a análise dos 192 turnos das 5 lojas no automático (Barbosa, Kia,
# Mini, Vita, Vortan) achou travas que seguravam a resposta certa sem nenhuma ação de pessoa
# e um erro (a tela trincada). Tudo atrás da chave `atendimento_agente_etiquetas_pos_envio`.
#
# Item 7 — o defeito que o cliente conta com a devolução JÁ aberta é o motivo dela (838b1125:
# "o celular não liga, quantos dias espera o reembolso?"; e9a12d8f: "pedi a devolução, veio
# com vários defeitos"): a Shopee analisa, a resposta só informa. Quebrado, danificado,
# errado, faltando, usado, falsificado, vazio continuam fora (a evidência é da pessoa).
_DEFEITO_DA_SOLICITACAO = re.compile(
    r"\b(?:(?:com|tem|teve|deu|apresent\w*)\s+)?(?:(?:varios|muitos|um|uma|o|os|esse|este|"
    r"algum|alguns)\s+)?defeit\w*(?:\s+de\s+fabrica(?:cao)?)?(?:\s+desde\s+o\s+inicio)?"
    r"|\bnao\s+(?:esta\s+|ta\s+)?(?:funciona|liga|carrega|ligou|funcionou|carregou|acende"
    r"|acendeu|funcionando|ligando|carregando)\b(?:\s+mais)?"
    r"|\bparou\s+de\s+(?:funcionar|ligar|carregar)\b|\btravando\b|\breiniciando\s+sozinho\b"
    r"|\bdescarrega\w*\s+(?:muito\s+)?rapid\w*|\besquent\w*"
    r"|\bcom\s+(?:muito\s+)?problema\w*"
)


def etiquetas_ligadas() -> bool:
    """A chave dos itens 7, 9 e 10 (`atendimento_agente_etiquetas_pos_envio`, LIGADA por
    padrão: o dono, 03/11/2026)."""
    from app.config import get_settings

    return bool(getattr(get_settings(), "atendimento_agente_etiquetas_pos_envio", True))


# Item 10 — o "Abrir chamado (entrega)" e o Ag. cancelamento como ETIQUETA, não trava (a
# alavanca A do dono de 29/10/2026 e "aplique as correções" de 03/11): 63678840 e 84f6468f,
# a equipe mandou o rascunho do rastreio sem mudar nada 5–20 h depois. A resposta do rastreio
# sai sozinha (com todas as checagens e o verificador) e a conversa fica na Caixa Humano com
# o rótulo; a pessoa abre o chamado com a plataforma como sempre (nunca o painel de
# Chamados). Só o ATRASO/rastreio parado (a régua D3); o "consta entregue e não recebi", o
# extravio, a entrega errada e a volta ao remetente continuam trava; o dinheiro ou o
# cancelamento pedido também.
_DETALHES_DO_CHAMADO_ETIQUETA = frozenset(
    motivo_da_acao(constantes.ACAO_ABRIR_CHAMADO, d)
    for d in (DETALHE_ATRASO, DETALHE_PARADO, DETALHE_RASTREIO_PARADO, DETALHE_CHAMADO_PENDENTE)
)
# O Ag. cancelamento (o 83955: o pedido pode não seguir) só na fala que não toca o destino do
# pedido — a pergunta de produto, o cumprimento, o agradecimento. Envio, prazo, entrega,
# cancelamento, troca, reembolso, NF, defeito, garantia, endereço: trava, como antes (o
# b4e69bf2 de 02/11: a previsão de entrega do pedido sem estoque é da pessoa).
_DESTINO_DO_PEDIDO = frozenset(
    {
        "cancelamento",
        "reembolso",
        "defeito",
        "troca_devolucao",
        "garantia",
        "nota_fiscal",
        "rastreio",
        "prazo_envio",
        "endereco",
        "desconto",
        "reclamacao_forte",
        "entrega_nao_recebida",
    }
)
_PLATAFORMAS_DAS_ETIQUETAS = frozenset({"shopee", "tiktok"})
# Revisão de 03/11/2026: no 83955 (quase sempre a falta de estoque), a fala do cliente sobre o
# estoque, a cor/a variação ou a troca toca o problema do pedido — trava, como antes (o
# b4e69bf2: a loja ofereceu outra cor no dia seguinte; o `sugerir_troca`: "a resposta é da
# pessoa"). A pergunta de característica (o NFC, a bateria) continua como etiqueta.
_ESTOQUE_OU_TROCA_NA_FALA = re.compile(
    r"\bestoque\b|\bdisponi\w*|\bindisponi\w*|\bem\s+falta\b|\bfalt(?:a|ou|ando)\b"
    r"|\bacab(?:ou|aram|ando)\b|\besgot\w*|\breposic\w*|\brepor\b|\btroc\w*|\bsubstitu\w*"
    r"|\bno\s+lugar\b|\boutr[ao]s?\s+(?:cor|cores|modelo|modelos|variac\w*|opc\w*)\b"
    r"|\bcor\b|\bcores\b|\bvariac\w*"
)


def etiquetas_do_turno(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
    lista: Iterable[GatilhoPessoa] = (),
) -> frozenset[str]:
    """As ações de `ACOES_ETIQUETA` que, NESTE turno, ficam como etiqueta depois do envio
    (item 10, ver acima). PURA (fora a chave). `lista` = os gatilhos de código do turno.

    Nada quando: a chave desligada; fora da Shopee/TikTok; o canal de reclamação, a do ML
    ou o chamado no pedido; outra ação do código além das etiquetas e da devolução aberta
    (ela segura de qualquer jeito); o anexo no turno (a evidência tem a régua dela,
    `recibo_da_evidencia`). O `abrir_chamado` (o do código ou o que o modelo escolher):
    só o do atraso/rastreio parado e sem o dinheiro ou o cancelamento pedido. O
    `ag_cancelamento`: só a fala que não toca o destino do pedido nem o estoque, a cor/a
    variação ou a troca (revisão de 03/11/2026). A ação que entra depois do modelo (o outro
    pedido lido, a ferramenta) sai das etiquetas (`ContextoAgente.sem_etiqueta`)."""
    if not etiquetas_ligadas():
        return frozenset()
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if getattr(conversa, "plataforma", None) not in _PLATAFORMAS_DAS_ETIQUETAS:
        return frozenset()
    if (
        getattr(conversa, "canal", None) in (constantes.CANAL_RECLAMACAO, constantes.CANAL_PERGUNTA)
        or constantes.reclamacao_aberta(getattr(conversa, "dados", None))
        or ctx.get("chamados")
    ):
        return frozenset()
    lista = list(lista)
    codigos = {g.codigo for g in lista}
    rotulaveis = (
        agente_ctx.ACOES_ETIQUETA - {constantes.ACAO_ANALISAR_EVIDENCIA}
    ) | ACOES_POS_ENVIO
    if not codigos <= rotulaveis:
        return frozenset()
    recentes = list(recentes)
    rajada, _textos, plano = _planos_do_turno(recentes, gatilho)
    if any(_e_anexo(m) for m in rajada):
        return frozenset()
    pistas = set(ia.pistas_de_categoria(plano)) | _pistas_do_agente(plano)
    menu = set(ia.assuntos_sensiveis_do_menu(recentes, gatilho))
    saida: set[str] = set()
    if (
        all(
            g.motivo in _DETALHES_DO_CHAMADO_ETIQUETA
            for g in lista
            if g.codigo == constantes.ACAO_ABRIR_CHAMADO
        )
        and not _PEDE_DINHEIRO_OU_CANCELAR.search(plano)
        and not {"cancelamento", "reembolso"} & pistas
        and not menu
        and not extravio_relatado(plano)
        and not _ENTREGA_ERRADA.search(plano)
    ):
        saida.add(constantes.ACAO_ABRIR_CHAMADO)
    if (
        constantes.ACAO_AG_CANCELAMENTO in codigos
        and not pistas & _DESTINO_DO_PEDIDO
        and not menu
        and not _OBJETO_DA_ENTREGA.search(plano)
        and not _PEDE_SEGURAR.search(plano)
        and not _ESTOQUE_OU_TROCA_NA_FALA.search(plano)
    ):
        saida.add(constantes.ACAO_AG_CANCELAMENTO)
    return frozenset(saida)


# Item 9 — a evidência que a loja pediu chegou (235a1bbc, d9b95343, 08153ae8, 9b119731,
# 0e119859: a IA tinha dito "a equipe analisa" e ninguém voltou em 20–30 h): o recibo sai na
# hora, fixo, sem modelo e sem promessa, e a conversa fica no TOPO da Caixa Humano com
# "Analisar foto ou vídeo" (`humano.Triagem.prioridade`). Nada de roteiro de teste (o dono
# ainda não aprovou). Uma vez por pedido de evidência: a foto que chega depois do recibo vai
# para a pessoa sem outro recibo (`fala_que_pediu_evidencia` olha por cima dele).
_RECIBO_FIM = "A equipe analisa e responde por aqui."
_RECIBO_DE = {
    "video_fotos": "Recebemos o vídeo e as fotos, obrigado!",
    "video": "Recebemos o vídeo, obrigado!",
    "fotos": "Recebemos as fotos, obrigado!",
    "foto": "Recebemos a foto, obrigado!",
    "arquivo": "Recebemos o arquivo, obrigado!",
}
TEXTOS_DO_RECIBO = frozenset(f"{c} {_RECIBO_FIM}" for c in _RECIBO_DE.values())
_E_RECIBO = re.compile(
    r"^recebemos\s+(?:o\s+video\s+e\s+as\s+fotos|o\s+video|as\s+fotos|a\s+foto|o\s+arquivo)"
    r",?\s+obrigad[oa]!?\s+a\s+equipe\s+analisa\s+e\s+responde\s+por\s+aqui\.?$"
)


def manda_ao_site_da_garantia(texto: str | None) -> bool:
    """O texto (da loja) manda abrir a garantia do Uranyx pelo site? PURA."""
    return "uranyx.com.br/sac" in (texto or "").lower()


def e_recibo_da_evidencia(texto: str | None) -> bool:
    """O texto é o recibo fixo da evidência (ver acima)? PURA."""
    return bool(_E_RECIBO.match(" ".join(_plano_de(texto).split())))


def _o_que_chegou(rajada: Sequence[Any]) -> str:
    videos = fotos = outros = 0
    for m in rajada:
        tipo = (getattr(m, "tipo", None) or "").lower()
        midia = midia_da_mensagem(m)
        if tipo == "video" or midia == "video":
            videos += 1
        elif tipo == "imagem" or midia == "foto":
            fotos += 1
        elif _e_anexo(m):
            outros += 1
    if videos and fotos:
        return "video_fotos"
    if videos:
        return "video"
    if fotos:
        return "fotos" if fotos > 1 else "foto"
    return "arquivo"


# A tela quebrada/trincada/rachada no que o cliente escreveu (item 2, 03/11/2026: a garantia
# não cobre — nem recibo de "a equipe analisa", nem a oferta do agente,
# `checagens.conferir_tela_quebrada`).
_TELA_QUEBRADA = re.compile(
    r"\b(?:tela|telinha|vidro|display|visor)\s+(?:\w+\s+){0,3}?(?:quebr|trinc|rach|estour|parti"
    r"|estilhac|lasc)\w*"
    r"|\b(?:quebr|trinc|rach|estour|estilhac|lasc)\w*\s+(?:\w+\s+){0,3}?(?:a\s+|da\s+|na\s+)?"
    r"(?:tela|telinha|vidro|display|visor)\b"
)


def fala_de_tela_quebrada(texto: str | None) -> bool:
    """O texto fala da tela quebrada/trincada/rachada? PURA."""
    return bool(_TELA_QUEBRADA.search(_plano_de(texto)))


def recibo_da_evidencia(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
    *,
    sinais: Iterable[tuple[str, str]] | None = None,
    sinais_do_cliente: Collection[str] = (),
    agora: datetime | None = None,
) -> str | None:
    """O recibo fixo da evidência (item 9, ver acima), ou None. PURA (fora a chave).

    Todas juntas: a chave ligada; Shopee/TikTok, no chat; o turno traz foto/vídeo/arquivo
    DEPOIS de a loja pedir (a última fala real da loja pediu — o recibo não sai duas vezes);
    e a régua do código do turno dá SÓ `analisar_evidencia` (com o estado de postagem
    desconhecido, o lado seguro: o cancelamento junto vira `segurar_envio` e segura). Ag.
    cancelamento, reclamação aberta, avaliação baixa, ameaça, Pix, pedido de pessoa…:
    sem recibo (a régua de sempre)."""
    if not etiquetas_ligadas():
        return None
    if getattr(conversa, "plataforma", None) not in _PLATAFORMAS_DAS_ETIQUETAS:
        return None
    if getattr(conversa, "canal", None) != constantes.CANAL_CHAT:
        return None
    recentes = list(recentes)
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    if not any(_e_anexo(m) for m in rajada):
        return None
    ultima = ultima_fala_real(recentes, gatilho)
    if ultima is None or e_recibo_da_evidencia(getattr(ultima, "texto", None)):
        return None
    if not pede_evidencia(getattr(ultima, "texto", None)):
        return None
    if manda_ao_site_da_garantia(getattr(ultima, "texto", None)):
        # M-885 (14/12/2026): a loja pediu as fotos no SITE da garantia do Uranyx — o "recebemos,
        # a equipe analisa e responde por aqui" diria o contrário.
        return None
    if any(_do_cliente(m) and fala_de_tela_quebrada(getattr(m, "texto", None)) for m in recentes):
        # Item 2: a tela quebrada não ganha o "a equipe analisa" — a pessoa responde.
        return None
    lista = gatilhos(
        conversa,
        recentes,
        ctx if isinstance(ctx, Mapping) else {},
        gatilho=gatilho,
        postado=None,
        chaves_ativas=frozenset(),
        sinais=sinais,
        sinais_do_cliente=sinais_do_cliente,
        agora=agora,
    )
    if [g.codigo for g in lista] != [constantes.ACAO_ANALISAR_EVIDENCIA]:
        return None
    return f"{_RECIBO_DE[_o_que_chegou(rajada)]} {_RECIBO_FIM}"


# Item 2 — o cliente CONTESTA a decisão que a loja já deu, ou ameaça escalar (7fcf8f73,
# Barbosa, 31/10: a equipe recusou a garantia da tela trincada por mau uso; a cliente disse
# que trincou sozinha e que iria à central da Shopee; o agente reabriu a análise e pediu
# vídeo). Vai para a pessoa (`juridico_fraude_ofensa`: a mesma ação da ameaça de reclamação),
# como trava dura. Só SEGURA mais: a contestação conta só depois de uma recusa/decisão da
# loja na conversa; a ameaça de escalar conta sozinha.
DETALHE_CONTESTA = "o cliente contesta a decisão que a loja já deu ou ameaça escalar"
_DECISAO_DA_LOJA = re.compile(
    r"\bgarantia\s+(?:\w+\s+){0,3}?nao\s+(?:cobre|abrange|contempla|vale)\b"
    r"|\bnao\s+(?:e|esta|sera|seria|fica)\s+(?:\w+\s+)?cobert[oa]s?\b"
    r"|\bnao\s+(?:tem|ha|possui|teria)\s+cobertura\b|\bnao\s+cobre\b|\b(?:mau|mal)\s+uso\b"
    r"|\bfora\s+da\s+garantia\b|\bgarantia\s+(?:\w+\s+)?(?:vencid|expirad|venceu|expirou|acabou)"
    r"|\b(?:foi|esta|ficou)\s+(?:\w+\s+)?(?:recusad|negad|indeferid|reprovad)[oa]s?\b"
    r"|\b(?:recusamos|negamos|indeferimos)\b"
    r"|\bnao\s+(?:fazemos|aceitamos|realizamos|efetuamos|trocamos|cobrimos|reembolsamos)\b"
    r"|\bnao\s+(?:podemos|conseguimos|vamos)\s+(?:trocar|aceitar|fazer\s+a\s+troca|reembolsar"
    r"|cobrir|devolver)\b"
    r"|\bnao\s+(?:sera|vai\s+ser|e)\s+possivel\s+(?:\w+\s+){0,2}?(?:troca|trocar|devoluc\w*"
    r"|reembols\w*|garantia)"
    r"|\b(?:impossivel|nao\s+(?:quebra|trinca|racha))\s+(?:de\s+)?(?:acontecer|sozinh)"
    r"|\b(?:tela|vidro|display)\s+nao\s+(?:quebra|trinca|racha)\b"
)
_CONTESTA_A_DECISAO = re.compile(
    r"\babsurd\w*|\binjust\w*|\bnao\s+e\s+justo\b|\bnao\s+(?:aceito|concordo|admito)\b"
    r"|\binadmissivel\b|\bridicul\w*|\bpalhacada\b|\bdescaso\b|\bvergonha\b|\bsacanagem\b"
    r"|\bnao\s+foi\s+(?:por\s+)?(?:mau|mal)\s+uso\b|\bnao\s+(?:fiz|teve|houve)\s+(?:\w+\s+)?"
    r"(?:mau|mal)\s+uso\b"
    r"|\b(?:quebrou|trincou|rachou|estourou|partiu|quebrar|trincar|rachar)\s+(?:\w+\s+){0,2}?"
    r"sozinh[oa]\b"
    r"|\bnao\s+(?:derrubei|deixei\s+cair|caiu\s+no\s+chao|bati)\b|\bnunca\s+(?:caiu|derrubei"
    r"|deixei\s+cair)\b"
    r"|\bmentir\w*|\bmentindo\b|\bmentiros[oa]s?\b|\bduvid(?:ando|ar|ou|aram)\b|\bdesacredit\w*"
    r"|\bnao\s+(?:estou|to|tou)\s+mentindo\b"
)
_AMEACA_DE_ESCALAR = re.compile(
    r"\b(?:vou|irei|vamos|iremos)\s+(?:\w+\s+){0,2}?(?:acionar|chamar|procurar|recorrer"
    r"|denunciar|reportar|abrir\s+(?:uma\s+)?(?:reclamacao|disputa|denuncia)|reclamar"
    r"|entrar\s+em\s+contato\s+com|falar\s+com|acionar\s+a)\s+"
    r"(?:\w+\s+){0,3}?(?:shopee|central|plataforma|mediacao|ouvidoria|tiktok)\b"
    r"|\bja\s+(?:acionei|denunciei|reportei|recorri)\b"
    r"|\b(?:vou|irei)\s+(?:\w+\s+)?(?:denunciar|expor|processar)\b"
    r"|\b(?:vou|irei|vamos)\s+(?:\w+\s+){0,2}?(?:na|a|pra|para\s+a)\s+central\b"
)


def contesta_a_decisao_da_loja(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """O turno do cliente contesta a decisão/recusa que a loja (a pessoa ou o agente) já deu
    nesta conversa, ou ameaça escalar à plataforma (ver acima)? PURA."""
    recentes = list(recentes)
    rajada, _textos, plano = _planos_do_turno(recentes, gatilho)
    if not plano.strip():
        return False
    if _AMEACA_DE_ESCALAR.search(plano):
        return True
    if not _CONTESTA_A_DECISAO.search(plano):
        return False
    inicio = min((q for m in rajada if (q := _momento(m)) is not None), default=None)
    fala_da_garantia = bool(_TEMA_DA_DECISAO_DA_GARANTIA.search(plano))
    for m in recentes:
        if m in rajada or not ia.resposta_da_loja(m):
            continue
        quando = _momento(m)
        if inicio is not None and quando is not None and quando > inicio:
            continue
        texto = getattr(m, "texto", None)
        if not _DECISAO_DA_LOJA.search(_plano_de(texto)):
            continue
        if (
            not fala_da_garantia
            and getattr(m, "origem", None) == constantes.ORIGEM_IA
            and not _DECISAO_DA_LOJA.search(_plano_de(_sem_a_politica_geral_da_garantia(texto)))
        ):
            # Revisão cruzada do an0311 (03/11/2026): a "decisão" é só a política geral da
            # garantia que o AGENTE explicou ("não cobre quebrado, molhado ou mau uso" — a
            # liberação da garantia geral) e a contestação não é da garantia ("que absurdo, o
            # pedido nem saiu"): não é a decisão da loja contestada. A da pessoa conta sempre.
            continue
        return True
    return False


# A contestação que fala da garantia/do defeito/da decisão do caso (a política geral da garantia
# só conta como "decisão" contestada com ela; ver `contesta_a_decisao_da_loja`).
_TEMA_DA_DECISAO_DA_GARANTIA = re.compile(
    r"\bgarantia\b|\bdefeit\w*|\bcobert\w*|\bcobre\w*|\b(?:mau|mal)\s+uso\b|\bquebr\w*"
    r"|\btrinc\w*|\brach\w*|\bestrag\w*|\bmolhad\w*|\bagua\b|\bqueda\b|\bcaiu\b|\bderrub\w*"
    r"|\btroc\w*|\bdevol\w*|\breembols\w*|\bestorn\w*|\brecus\w*|\bnega(?:ram|da|do|r)\b"
    r"|\bnegou\b|\bindefer\w*|\bconsert\w*|\bassistencia\b|\banalis\w*|\bsozinh[oa]\b"
)


def _sem_a_politica_geral_da_garantia(texto: str | None) -> str:
    """O texto da loja sem as frases da política geral da garantia (`checagens.
    frase_da_garantia_geral`). PURA."""
    from app.services.atendimento.agente import checagens

    return checagens.sem_as_frases_da_garantia_geral(texto, forma=checagens.GARANTIA_GERAL)


def _encerrada_depois(
    ctx: Mapping[str, Any], desde: datetime | None, agora: datetime | None
) -> bool:
    """Alguma reclamação/devolução da plataforma do contexto (`ctx["reclamacoes"]`)
    encerrou depois de `desde` (o cartão) e até `agora`? Sem a hora do cartão, não. PURA."""
    desde = _instante(desde)
    if desde is None:
        return False
    agora = _instante(agora)
    for r in ctx.get("reclamacoes") or []:
        fim = _instante(r.get("encerrada_em")) if isinstance(r, Mapping) else None
        if fim is not None and fim > desde and (agora is None or fim <= agora):
            return True
    return False


def _hoje(agora: datetime) -> date:
    return (agora if agora.tzinfo else agora.replace(tzinfo=UTC)).astimezone(ia.SAO_PAULO).date()


def dias_desde_o_envio(ctx: Mapping[str, Any] | None, agora: datetime) -> int | None:
    """Os dias (São Paulo) desde a postagem: a data da logística ou, sem ela, o
    `enviado_em` do pedido (na Shopee, o do retrato do mesmo pedido —
    `contexto._ajustar_data_envio_shopee`); None sem a data. PURA. Item 22."""
    ctx = ctx if isinstance(ctx, Mapping) else {}
    logistica = ctx.get("logistica") if isinstance(ctx.get("logistica"), Mapping) else {}
    pedido = ctx.get("pedido") if isinstance(ctx.get("pedido"), Mapping) else {}
    envio = _dia(logistica.get("data_envio")) or _dia(pedido.get("enviado_em"))
    return None if envio is None else (_hoje(agora) - envio).days


def previsao_vencida(ctx: Mapping[str, Any] | None, agora: datetime) -> bool:
    """A previsão de entrega da logística (na Amazon, o "entregar até") já passou
    — o dia dela acabou? PURA. Item 22."""
    ctx = ctx if isinstance(ctx, Mapping) else {}
    logistica = ctx.get("logistica") if isinstance(ctx.get("logistica"), Mapping) else {}
    previsao = _dia(logistica.get("previsao"))
    return previsao is not None and previsao < _hoje(agora)


def atraso_de_entrega(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    plano: str,
    *,
    postado: str | None,
    agora: datetime,
) -> bool:
    """A entrega atrasada que vira chamado (o `DETALHE_ATRASO` da régua 11). PURA.

    Item 22 da auditoria ao vivo (22/10/2026), o desenho ajustado pela revisão.
    Todas juntas:
      a) há pedido, postado ("sim"/"mesmo_dia") e não entregue — nem pela
         logística/Bling (`pedido_entregue`) nem pelo retrato do MESMO pedido;
      b) o cliente reclama que não chegou ou atrasou (`reclama_que_nao_chegou`);
      c) não é a condição do próprio cliente ("assim que chegar…", o 7f0c1b4e) —
         revisão da rodada 6: quem diz que a data passou reclama, com ou sem o
         "quando chegar";
      d) o pedido não tem chamado aberto (seria o segundo);
      e) uma destas: o cliente diz que a data/previsão passou (`prazo_vencido`,
         qualquer plataforma — a regra rastreio do manual já dizia pessoa); na
         Shopee, `DIAS_ATRASO_SHOPEE` dias ou mais desde a postagem, salvo o
         prazo À FRENTE dito pelo próprio cliente (`cita_prazo_a_frente`,
         revisão da rodada 6); na Amazon, o "entregar até" passou.

    D3 (decisão do dono, 23/10/2026 ~12:50 — "responder como a equipe"): na SHOPEE a
    régua é a da equipe e a do fato 29 (`chamado_de_entrega_shopee`): o atraso só
    vira chamado com a condição dele — o cliente pede para a loja verificar ou agir
    (ou a previsão mudou), o rastreio parado há `DIAS_SEM_EVENTO` dias, a falha ou a
    volta da entrega, ou (sem o evento fresco) `DIAS_ATRASO_SHOPEE` dias. "Hoje/ontem
    era o dia e não chegou" com movimento recente é a resposta-padrão da equipe. As
    outras plataformas não mudam.
    """
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if not ctx.get("pedido") or postado not in (POSTADO_SIM, POSTADO_MESMO_DIA):
        return False
    if pedido_entregue(ctx) or entregue_no_retrato(retrato_do_pedido(conversa, ctx, agora=agora)):
        return False
    if getattr(conversa, "plataforma", None) == "shopee":
        return chamado_de_entrega_shopee(conversa, ctx, plano, agora=agora)
    if not reclama_que_nao_chegou(plano):
        return False
    vencido = prazo_vencido(plano, agora)
    if condicao_do_cliente(plano) and not vencido:
        return False
    if ctx.get("chamados"):
        return False
    if vencido:
        return True
    plataforma = getattr(conversa, "plataforma", None)
    if plataforma == "amazon":
        return previsao_vencida(ctx, agora)
    return False


# ── D3: a entrega na Shopee respondida como a equipe (23/10/2026 ~12:50) ───
#
# O dono: "evoluir pra responder pelo menos uns 40% automaticamente; veja as mensagens
# que as pessoas estão respondendo". Nos turnos reais desde 22/10 14:08 (e nos pares de
# 30 dias das 3 lojas Shopee), para "cadê meu pedido / sem atualização / hoje (ontem)
# era o dia e não chegou / está atrasado" a equipe quase nunca abre chamado: responde
# "Pode seguir o prazo informado na hora da compra pela plataforma, não temos acesso
# ao transporte!" (pares 8440, 3450, 3257, 2109…) ou "Após o envio dos produtos não
# temos acesso ao processo logístico, ele fica inteiramente por conta da plataforma."
# (4489: "a última data de entrega foi ontem"). Ela diz "vamos abrir um chamado para te
# ajudar?" quando o pedido está parado há dias ("sem atualização de rastreio desde…",
# "8 dias e nem saiu de SP"), quando o cliente pede para a loja ver com a Shopee, ou
# quando a previsão mudou (9138, 1949, 1398, 1662) — o fato 29: "quando a previsão de
# entrega muda ou atrasa e o cliente pede ajuda, a loja abre um chamado". O chamado
# continua 100% pessoa (decisão do dono: nada de "responde e marca" para chamado).
#
# O cliente pede para a LOJA agir ou verificar a entrega (com a plataforma/a
# transportadora, "abrir chamado", "ver o que aconteceu", "fazer alguma coisa", "me
# ajudar") ou pede o dinheiro/o cancelamento por causa do atraso.
_MODAL_DA_LOJA = (
    r"\b(?:voces|vcs|vc|voce|a\s+loja)\s+(?:\w+\s+){0,2}?(?:podem|pode|poderiam|poderia|consegue"
    r"|conseguem|conseguiriam|conseguiria|tem\s+como|teria\s+como|vao|vai|iriam|devem|deveriam)\s+"
    r"(?:\w+\s+){0,2}?"
)
_VER = r"(?:ver|verific\w*|vendo|olh\w*|cheq\w*|confer\w*|consult\w*|averigu\w*)"
_COM_A_PLATAFORMA = (
    r"(?:\w+\s+){0,3}?(?:junto\s+)?(?:com|a|na|no|pra|para)\s+(?:a\s+|o\s+)?(?:shopee|plataforma"
    r"|transportadora|correios|spx|xpress|entregador)\b"
)
_PEDE_ACAO_NA_ENTREGA = re.compile(
    # "Vocês podem ver com a Shopee?", "vocês podem tá vendo junto com a Shopee o que
    # aconteceu?", "consegue ver o que houve?" — o "consegue ver onde está?" sozinho é a
    # pergunta do status (a equipe: "não temos acesso ao transporte"), não pedido de ação.
    _MODAL_DA_LOJA
    + _VER
    + r"\s+(?:"
    + _COM_A_PLATAFORMA
    + r"|(?:\w+\s+){0,3}?(?:o\s+que|oq|oque)\s+(?:aconteceu|houve|esta\s+acontecendo"
    r"|ta\s+acontecendo))"
    r"|"
    + _MODAL_DA_LOJA
    + r"(?:abri\w*|abre\w*|entrar\s+em\s+contato|contat\w*|acion\w*|cobr\w*|resolv\w*|ajud\w*"
    r"|fazer\s+algo|fazer\s+alguma\s+coisa|reclam\w*|investig\w*|ir\s+atras|falar\s+com\s+(?:a\s+|o\s+)?"
    r"(?:shopee|plataforma|transportadora|correios))\b"
    r"|\b(?:verifi\w*|ver|veja|vejam|olh\w*|cheq\w*|confer\w*|consult\w*|averigu\w*|fal\w*|contat\w*"
    r"|acion\w*|cobr\w*|reclam\w*)\s+(?:isso\s+|ai\s+|por\s+favor\s+)?(?:junto\s+)?(?:com|a|na|no|pra"
    r"|para)\s+(?:a\s+|o\s+)?(?:shopee|plataforma|transportadora|correios|spx|xpress|entregador)\b"
    r"|\b(?:abr\w*|abra|abram|abre)\s+(?:um\s+|uma\s+|o\s+|a\s+)?(?:chamado|protocolo|ticket"
    r"|reclamacao)\b"
    r"|\bentr\w*\s+em\s+contato\s+com\s+(?:a\s+|o\s+)?(?:shopee|plataforma|transportadora|correios)\b"
    r"|\b(?:faz|fazem|facam|faca|fazer|faria|fariam)\s+(?:\w+\s+)?(?:alguma\s+coisa|algo)\b"
    r"|\bme\s+ajud\w*|\bpreciso\s+de\s+(?:uma\s+)?ajuda\b|\b(?:ajud\w*|socorr\w*)\s+(?:a\s+)?"
    r"(?:resolver|ver|achar|localizar)\b"
    r"|\bultima\s+(?:chance|oportunidade)\b"
)
# O dinheiro ou o cancelamento pedido — por causa do ATRASO (com o atraso dito: a data que
# passou, "era o dia", "cadê", "atrasou/demorando"); quem só desiste de um pedido a caminho
# em dia é a orientação de sempre (o 7f0c1b4e, o "desiste" do item 22).
_PEDE_DINHEIRO_OU_CANCELAR = re.compile(
    r"\b(?:quero|queria|preciso|solicito|peco|gostaria\s+de|exijo|desejo)\s+(?:\w+\s+){0,2}?"
    r"(?:reembols\w*|estorn\w*|cancel\w*|meu\s+dinheiro|o\s+dinheiro|dinheiro\s+de\s+volta"
    r"|devolu\w*\s+do\s+dinheiro)"
    r"|\b(?:vou|irei)\s+(?:\w+\s+)?(?:cancel\w*|pedir\s+(?:o\s+)?(?:reembols\w*|cancel\w*))"
)
# A falha ou a volta da entrega no evento da plataforma ou no status da logística
# ("Houve um imprevisto durante a entrega … não pôde ser concluída", "nova tentativa",
# "devolvido ao remetente", "destinatário ausente", "endereço não localizado").
_FALHA_NA_ENTREGA = re.compile(
    r"\bnao\s+(?:pode|pude|foi\s+possivel|conseguimos|conseguiu|conseguiram)\s+(?:ser\s+)?"
    r"(?:concluid|realizad|efetuad|entreg|conclu|finaliz)\w*"
    r"|\b(?:nova|segunda|terceira)\s+tentativa\b|\btentativa\s+de\s+entrega\s+(?:sem\s+sucesso"
    r"|mal\s+sucedida|falh\w*|frustrad\w*|nao\s+realizad\w*)"
    r"|\bimprevisto\b|\bdevolvid[oa]\s+(?:ao|para\s+o)\s+(?:remetente|vendedor)\b"
    r"|\b(?:retorn\w*|volt\w*|devolv\w*)\s+(?:\w+\s+)?(?:ao|para\s+o|pro)\s+(?:remetente|vendedor)\b"
    r"|\bem\s+devolucao\b|\bdestinatario\s+ausente\b|\bausente\b|\bendereco\s+(?:incorreto"
    r"|incompleto|errado|nao\s+(?:localizado|encontrado))\b|\bextravi\w*|\bavariad\w*|\bsinistr\w*"
    r"|\bfalha\s+n[ao]\s+entrega\b|\bentrega\s+(?:nao\s+realizada|falhou|recusada)\b"
)
# "Hoje/ontem era o dia (da entrega)", "era pra chegar hoje": o cliente fala da entrega
# que não veio no dia (a régua de código não lia o "dia" como a data do prazo).
_ERA_O_DIA = re.compile(
    r"\b(?:hoje|ontem|anteontem)\s+(?:\w+\s+){0,2}?(?:era|e|eh|seria|foi)\s+(?:o\s+|a\s+)?(?:dia"
    r"|data|prazo|previsao)\b"
    r"|\b(?:dia|data|prazo|previsao)\s+(?:\w+\s+){0,3}?(?:era|e|eh|seria|foi)\s+(?:pra\s+|para\s+)?"
    r"(?:hoje|ontem|anteontem)\b"
    r"|\b(?:era|eram|deveria|deveriam|devia)\s+(?:pra\s+|para\s+)?(?:ter\s+)?(?:chegar|chegado"
    r"|ser\s+entregue|sido\s+entregue|receber|recebido)\s+(?:\w+\s+){0,2}?(?:hoje|ontem)\b"
)


def atraso_dito(plano: str, agora: datetime | None = None) -> bool:
    """O cliente diz que a entrega ATRASOU (a data que passou, "hoje/ontem era o dia",
    "cadê", "parado", "atrasou/demorando" da entrega)? PURA (D3)."""
    return bool(
        prazo_vencido(plano, agora)
        or _ERA_O_DIA.search(plano)
        or _RECLAMA_ATRASO.search(plano)
        or any(_demora_da_entrega(plano, m) for m in _DEMORA.finditer(plano))
    )


def pede_acao_na_entrega(plano: str, agora: datetime | None = None) -> bool:
    """O cliente pede para a LOJA agir/verificar a entrega, ou pede o dinheiro/o
    cancelamento por causa do atraso (ver acima)? `plano` = o texto na forma de busca.
    PURA (D3)."""
    if _PEDE_ACAO_NA_ENTREGA.search(plano):
        return True
    # O pedido condicional ("se não chegar quero meu dinheiro", "se demorar muito quero
    # cancelar" — o par 8440: a equipe respondeu o padrão) não é o pedido de agora.
    agora_pede = any(
        not _CONDICAO_DO_PARADO.search(
            _CORTE_DA_FALA.split(plano[max(0, m.start() - 60) : m.start()])[-1]
        )
        for m in _PEDE_DINHEIRO_OU_CANCELAR.finditer(plano)
    )
    return agora_pede and atraso_dito(plano, agora)


def falha_na_entrega(texto: str | None) -> bool:
    """O evento/status da entrega diz falha ou volta (ver acima)? PURA (D3)."""
    return bool(_FALHA_NA_ENTREGA.search(_plano([texto])))


# O que diz que o pedido de ação é da ENTREGA ("me ajuda a configurar" não é).
_OBJETO_DA_ENTREGA = re.compile(
    r"\b(?:pedido|encomenda|pacote|entrega|rastreio|rastreamento|envio|shopee|transportadora"
    r"|correios|chegou|chegar|chega|cheg\w+|receb\w*|cade|atras\w*|demor\w*|parad[oa]|saiu"
    r"|enviaram|postaram|postado|enviado)\b"
)


# "Sem atualização desde quarta/desde o dia 18/desde semana passada": o próprio cliente diz
# que o rastreio está parado há dias (o par 1398: "sem atualização de rastreio desde
# [data]" → a equipe abriu o chamado). O "desde ontem" não é parado.
_PARADO_DESDE = re.compile(
    r"\bdesde\s+(?:o\s+|a\s+)?(?:dia\s+\d{1,2}|\d{1,2}(?:\s*/\s*\d{1,2})?\b|(?:segunda|terca|quarta"
    r"|quinta|sexta|sabado|domingo)(?:-?feira)?|semana\s+passada|(?:o\s+)?(?:outro|ultimo)\s+(?:dia"
    r"|fim\s+de\s+semana)|a\s+semana\s+passada)"
)


# A pergunta de onde está ou de quando chega, sem reclamar. Não o "chegou" nem o "recebi"
# (quem já recebeu), nem o pedido citado em outro assunto (NF, cancelar, endereço).
_PERGUNTA_DA_ENTREGA = re.compile(
    r"\b(?:previsao|prazo|data)\s+(?:de\s+|da\s+|para\s+)?(?:a\s+)?(?:entrega|chegada|chegar)\b"
    r"|\bquando\s+(?:\w+\s+){0,2}?(?:chega|chegara|vai\s+chegar|sera\s+entregue|entrega|recebo)\b"
    r"|\b(?:chega|chegara|vai\s+chegar|entrega)\s+(?:\w+\s+)?(?:hoje|amanha)\b"
    r"|\b(?:onde|aonde|cade)\s+(?:\w+\s+){0,2}?(?:esta\s+)?(?:o\s+|a\s+|meu\s+|minha\s+)?"
    r"(?:pedido|encomenda|pacote|produto|compra)\b"
    r"|\brastre(?:io|amento|ar)\b"
)


def fala_da_entrega(plano: str) -> bool:
    """O turno fala da entrega que não veio (reclama, parado, "era o dia", a data que
    passou) ou pede ação nela? PURA (D3)."""
    return bool(
        reclama_que_nao_chegou(plano)
        or reclama_que_esta_parado(plano)
        or _ERA_O_DIA.search(plano)
        or prazo_vencido(plano)
        or (_PEDE_ACAO_NA_ENTREGA.search(plano) and _OBJETO_DA_ENTREGA.search(plano))
    )


def chamado_de_entrega_shopee(
    conversa: Any, ctx: Mapping[str, Any] | None, plano: str, *, agora: datetime
) -> bool:
    """A condição do chamado da entrega na Shopee (D3, ver acima). PURA. O pedido já
    está postado e não entregue (quem chama confere). Todas juntas:
      a) o turno fala da entrega que não veio ou pede ação nela (`fala_da_entrega`);
      b) não é a condição do próprio cliente ("assim que chegar…") sem a data vencida;
      c) o pedido não tem chamado aberto;
      d) uma destas: o cliente pede para a loja agir/verificar, ou pede o dinheiro ou o
         cancelamento com o atraso dito; o evento fresco do retrato do MESMO pedido tem
         `DIAS_SEM_EVENTO` dias ou mais (parado) ou diz falha/volta da entrega (como o
         status da logística); sem o evento fresco (o movimento é desconhecido),
         `DIAS_ATRASO_SHOPEE` dias desde a postagem, salvo o prazo à frente dito pelo
         próprio cliente sem a data vencida.
    O "hoje era o dia" e a data que passou, com movimento recente, não bastam."""
    ctx = ctx if isinstance(ctx, Mapping) else {}
    # 04/11/2026 (40a0d370, "Previsão de Entrega" com o rastreio parado há 11 dias): quem só
    # PERGUNTA da entrega não "fala da entrega" nesta régua, mas o evento velho vale igual.
    fala = fala_da_entrega(plano)
    if not fala and not _PERGUNTA_DA_ENTREGA.search(plano):
        return False
    if condicao_do_cliente(plano) and not prazo_vencido(plano, agora):
        return False
    if ctx.get("chamados"):
        return False
    if fala:
        if pede_acao_na_entrega(plano, agora):
            return True
        if reclama_que_esta_parado(plano) and _PARADO_DESDE.search(plano):
            return True
        logistica = ctx.get("logistica") if isinstance(ctx.get("logistica"), Mapping) else {}
        if falha_na_entrega(str(logistica.get("status") or "")):
            return True
    evento = evento_do_retrato(retrato_do_pedido(conversa, ctx, agora=agora), agora)
    if evento is not None:
        if fala and falha_na_entrega(evento[0]):
            return True
        momento = _instante(agora) or datetime.now(UTC)
        parado = (momento - evento[1]).total_seconds() >= DIAS_SEM_EVENTO * 86400
        # O "parado/sem atualização" com o evento velho fica com o motivo próprio dele (o
        # `rastreio_parado_no_retrato`, logo depois na régua 11).
        return parado and not reclama_que_esta_parado(plano)
    if not fala:
        return False
    if cita_prazo_a_frente(plano, _hoje(agora)) and not prazo_vencido(plano, agora):
        return False
    dias = dias_desde_o_envio(ctx, agora)
    return dias is not None and dias >= DIAS_ATRASO_SHOPEE


# ── O rastreio parado com o retrato fresco (item 31, 22/10/2026) ───────────
#
# Barbosa Shopee, 22/10 07:49 (79b5d2f5 saiu sozinho às 07:55): "consegue ver onde
# está? aqui está parado desde o dia 18, não atualiza". A linha da logística não era
# relida desde a postagem ("Pedido postado"; 410 de 536 linhas da Shopee em trânsito
# sem releitura há 5+ dias) e o agente repetiu o status velho. O retrato do MESMO
# pedido na conversa (`dados.pedido_mkt`, relido a cada ~30 min com o chat ativo) tem o
# último evento da Shopee e a hora dele (`logistica.descricao`/`atualizado_em`): "Seu
# pedido já está na área de transporte … aguardando veículo", de 18/10. Só a Shopee (o
# retrato do ML traz o subestado e o `last_updated` do envio, não o evento; o TikTok não
# tem retrato). Só fresco (lido há até `HORAS_DO_RETRATO_FRESCO` h, e nunca depois do
# `agora` do replay), do MESMO pedido e com o texto do evento — nunca inventado.
HORAS_DO_RETRATO_FRESCO = 6
# A idade do último evento a partir da qual "parado" tem lastro: ~p90 dos retratos da
# Shopee em trânsito (194 em 60 dias até 22/10/2026, a idade do último evento na hora
# da leitura: p50 0,46 dia; p75 1,06; p85 1,98; p90 2,88; p95 5,08) — a cadência normal
# do SPX é diária e o fim de semana dá ~2–2,5 dias; 3 dias sem evento já é parado.
DIAS_SEM_EVENTO = 3
FONTES_DE_EVENTO_NO_RETRATO = frozenset({"shopee"})
_CORTE_DA_FALA = re.compile(r"[.!?;,\n]")


def evento_do_retrato(
    retrato: Mapping[str, Any] | None, agora: datetime | None
) -> tuple[str, datetime, datetime] | None:
    """(texto do último evento, hora do evento, hora da leitura) do retrato — já do MESMO
    pedido (quem chama confere) —, só da Shopee, lido há até `HORAS_DO_RETRATO_FRESCO` h
    antes de `agora` (e não depois) e com o texto e a hora do evento; senão None. PURA."""
    if not isinstance(retrato, Mapping):
        return None
    if str(retrato.get("fonte") or "").strip().lower() not in FONTES_DE_EVENTO_NO_RETRATO:
        return None
    agora = _instante(agora) or datetime.now(UTC)
    lido = _instante(retrato.get("atualizado_em"))
    if lido is None or lido > agora:
        return None
    if (agora - lido).total_seconds() > HORAS_DO_RETRATO_FRESCO * 3600:
        return None
    logistica = retrato.get("logistica")
    if not isinstance(logistica, Mapping):
        return None
    texto = logistica.get("descricao")
    quando = _instante(logistica.get("atualizado_em"))
    if not isinstance(texto, str) or not texto.strip() or quando is None or quando > lido:
        return None
    return " ".join(texto.split()), quando, lido


# "Parado", "não atualiza", "sem movimentação": a reclamação do rastreio parado. Não o
# defeito ("a tela ficou parada", "o celular não atualiza", "parou de funcionar") nem a
# condição ("se continuar parado…").
_RECLAMA_PARADO = re.compile(
    r"\b(?P<parado>parad[oa]s?)\b"
    r"|\b(?P<parou>parou)\b"
    r"|\bnao\s+(?:se\s+)?(?:atualiza\w*|anda|andou|muda|mudou|movimenta\w*|mexe|mexeu|avanca\w*"
    r"|sai\s+do\s+lugar|saiu\s+do\s+lugar)\b"
    r"|\bsem\s+(?:nenhuma\s+|qualquer\s+)?(?:atualizac\w*|movimentac\w*|andamento|novidade\w*)\b"
    r"|\bnenhuma\s+(?:atualizac\w*|movimentac\w*|novidade\w*)\b"
    r"|\bnao\s+(?:tem|teve|houve|ha)\s+(?:nenhuma\s+|mais\s+)?(?:atualizac\w*|movimentac\w*"
    r"|andamento|novidade\w*)\b"
    r"|\bmesmo\s+(?:lugar|status|local)\b"
)
_DO_APARELHO = re.compile(
    r"\b(?:tela|celular|aparelho|imagem|video|app|aplicativo|sistema|whats\w*|android|software"
    r"|relogio|bateria|camera|touch|jogo|play\s*store|carregador|fone|chip|sinal|internet)\b"
)
_PAROU_DA_ENTREGA = re.compile(r"^\s+(?:de\s+)?(?:atualiz|andar|anda|movimen|mudar|avanc)\w*")
_SUJEITO_DO_RASTREIO = re.compile(
    r"\b(?:rastreio|rastreamento|pedido|encomenda|pacote|status|entrega|envio|objeto|codigo"
    r"|compra|mercadoria)\b"
)
_CONDICAO_DO_PARADO = re.compile(r"\b(?:se|caso|quando|senao)\b")


def reclama_que_esta_parado(plano: str) -> bool:
    """O cliente reclama que o rastreio está parado / não atualiza (ver acima)? PURA."""
    for m in _RECLAMA_PARADO.finditer(plano):
        inicio = max((c.end() for c in _CORTE_DA_FALA.finditer(plano, 0, m.start())), default=0)
        antes = " ".join(plano[inicio : m.start()].split()[-4:])
        if _CONDICAO_DO_PARADO.search(antes) or _DO_APARELHO.search(antes):
            continue
        if m.group("parou") and not (
            _PAROU_DA_ENTREGA.match(plano[m.end() :]) or _SUJEITO_DO_RASTREIO.search(antes)
        ):
            continue
        depois = " ".join(plano[m.end() :].split()[:3])
        if re.match(
            r"(?:de\s+)?(?:funcion|carreg|ligar|liga|respond|travad|sistema|software)", depois
        ):
            continue
        return True
    return False


def rastreio_parado_no_retrato(
    conversa: Any,
    ctx: Mapping[str, Any] | None,
    plano: str,
    *,
    postado: str | None,
    agora: datetime,
) -> bool:
    """O `DETALHE_PARADO` da régua 11 (item 31, 22/10/2026). PURA. Todas juntas:
    a) há pedido, postado ("sim"/"mesmo_dia") e não entregue (a logística/Bling
       nem o retrato do MESMO pedido);
    b) o cliente reclama que o rastreio está parado (`reclama_que_esta_parado`);
    c) o pedido não tem chamado aberto;
    d) o retrato fresco do MESMO pedido (`evento_do_retrato`) diz que o último evento
       da plataforma tem `DIAS_SEM_EVENTO` dias ou mais.
    """
    ctx = ctx if isinstance(ctx, Mapping) else {}
    if not ctx.get("pedido") or postado not in (POSTADO_SIM, POSTADO_MESMO_DIA):
        return False
    retrato = retrato_do_pedido(conversa, ctx, agora=agora)
    if pedido_entregue(ctx) or entregue_no_retrato(retrato):
        return False
    if ctx.get("chamados") or not reclama_que_esta_parado(plano):
        return False
    evento = evento_do_retrato(retrato, agora)
    if evento is None:
        return False
    agora = _instante(agora) or datetime.now(UTC)
    return (agora - evento[1]).total_seconds() >= DIAS_SEM_EVENTO * 86400


def _plano(textos: Iterable[str | None]) -> str:
    return " ".join(validador.plano_de(" ".join(t for t in textos if t)).split())


def _codigos(sinais: Iterable[tuple[str, str]]) -> set[str]:
    return {codigo for codigo, _frase in sinais}


def etiquetas_da_conversa(conversa: Any) -> set[str]:
    """A etiqueta e as secundárias da conversa (`humano._etiquetas`)."""
    saida = {
        e for e in (getattr(conversa, "etiquetas_secundarias", None) or []) if isinstance(e, str)
    }
    if etiqueta := getattr(conversa, "etiqueta", None):
        saida.add(etiqueta)
    return saida


def _avaliacao_ruim(conversa: Any) -> bool:
    """O canal avaliação com nota 1–3 (sem a nota: na dúvida, entra) — `humano._avaliacao_ruim`."""
    if getattr(conversa, "canal", None) != constantes.CANAL_AVALIACAO:
        return False
    dados = getattr(conversa, "dados", None)
    estrelas = dados.get("estrelas") if isinstance(dados, dict) else None
    if isinstance(estrelas, bool) or not isinstance(estrelas, int):
        return True
    return estrelas <= constantes.NOTA_BAIXA_AVALIACAO


# ── O pedido de pessoa no caminho do agente (decisão do dono, 21/10/2026) ─
#
# "Sobre esse aí ele conseguiria responder automaticamente, como se ele fosse o
# atendente; se ele puder e conseguir, ele mesmo responde" (Eduardo, 21/10/2026,
# no chat). O caso real (Kia Shopee, 20–21/10): o comprador perguntou se o pote
# de 2,5 L esgotado ia voltar ao estoque, escolheu a opção 6 do menu ("Falar
# com Atendente"), recebeu o "Em que podemos ajudar?", repetiu a pergunta,
# reclamou que não teve resposta e escolheu o 6 de novo — a régua mandou para
# pessoa com "cliente insistiu em falar com uma pessoa", e o agente sabia
# responder (esgotado no anúncio, sem previsão de reposição).
#
# No canal com o AGENTE, pedir atendente (por texto, "tem alguém aí?", a opção
# 6 do menu, pedir duas vezes) NÃO é, por si, motivo de pessoa: o agente
# responde as perguntas pendentes como o atendimento da loja e, sem pergunta,
# pergunta como pode ajudar. A pergunta sincera "é robô?" é pergunta (o agente
# responde com honestidade: o atendimento virtual da loja, e uma pessoa pode
# assumir se o cliente preferir), não pedido. O pedido de pessoa ainda vai para
# pessoa (`pediu_pessoa`, `pedido_de_pessoa`) só quando:
#   - o cliente recusa o atendimento virtual ("não quero falar com robô");
#   - a loja já disse que é o atendimento virtual e ofereceu a pessoa, e o
#     cliente pede a pessoa (ou só diz "sim", "quero", "prefiro");
#   - o pedido vem com irritação (as palavras fortes, o grito, o "já pedi 3
#     vezes") ou com alerta, xingamento ou reclamação — estes três já são
#     `juridico_fraude_ofensa`, que continua igual;
#   - o pedido é o 3º seguido (`_TETO_DE_PEDIDOS`: este turno e os dois
#     anteriores do cliente, cada um fechado por uma resposta da loja, pediram
#     pessoa), mesmo com pergunta nova — o teto contra o laço;
#   - depois de uma resposta DE VERDADE da loja (não o "em que podemos
#     ajudar?"), o cliente diz que ela não respondeu ("você não respondeu a
#     minha pergunta") e pede pessoa, sem pergunta nova;
#   - o cliente pede DE NOVO depois de a loja já ter respondido um pedido dele
#     e o turno não traz nada novo a responder (`tem_o_que_responder`: nem
#     pergunta nova, nem a pergunta que ficou sem resposta — a dos turnos que
#     a loja fechou só com um "em que podemos ajudar?"). A pergunta que repete
#     a de um turno já respondido de verdade não é nova (revisão de 21/10/2026:
#     "o pote vai voltar? quero falar com atendente" cinco vezes, com a
#     resposta real entre uma e outra, era um laço sem saída).
# O legado (e o canal sem o agente) segue com `ia.insistiu_em_pessoa` e a "IA é
# o atendente" de 14/10/2026, sem mudança. O assunto da resposta é o da
# pergunta (o prompt; o manual base já diz "se há pergunta sem resposta,
# classificar pela pergunta"): a trava do envio sozinho decide como sempre.

MOTIVO_RECUSOU_VIRTUAL = "cliente insistiu em falar com uma pessoa (recusou o atendimento virtual)"
MOTIVO_ACEITOU_A_PESSOA = (
    "cliente insistiu em falar com uma pessoa (pediu a pessoa depois de saber que é o "
    "atendimento virtual)"
)
MOTIVO_PEDIU_IRRITADO = "cliente insistiu em falar com uma pessoa, com irritação ou reclamação"
MOTIVO_PEDIU_3_VEZES = "cliente insistiu em falar com uma pessoa (3º pedido seguido)"
MOTIVO_NAO_RESOLVEU = (
    "cliente insistiu em falar com uma pessoa (disse que a resposta da loja não respondeu)"
)
# O teto: o pedido de pessoa em tantos turnos seguidos do cliente vai para
# pessoa mesmo com pergunta nova (revisão de 21/10/2026).
_TETO_DE_PEDIDOS = 3

# Os verbos que vêm antes do pedido ("quero falar com…", "tem como falar com…").
_VERBOS_DO_PEDIDO = (
    r"(?:\b(?:eu\s+)?(?:quero|queria|gostaria(?:\s+de)?|preciso(?:\s+de)?|precisava(?:\s+de)?"
    r"|necessito(?:\s+de)?|desejo|prefiro|tem\s+como|da\s+(?:pra|para)|consigo|posso|pode"
    r"|poderia|podia|vou\s+querer)\s+(?:me\s+)?)?"
)
# O vocabulário do pedido que o `ia._ATENDENTE` (o do legado) não tem.
_PEDE_PESSOA_AGENTE = re.compile(
    r"\balguem\s+(?:\w+\s+){0,2}?(?:me\s+)?(?:atende\w*|respond\w*|ajud\w*)\b"
    r"|\b(?:quero|queria|preciso|gostaria\s+de)\s+(?:ser\s+)?atendid[oa]\b"
    r"|\bcade\s+(?:o\s+|a\s+|os\s+|as\s+)?(?:atendente\w*|atendimento|vendedor\w*|responsavel)\b"
    r"|\b(?:chama|chame|chamar|passa|passe|passar|transfere|transfira|transferir|encaminha"
    r"|encaminhe|encaminhar)\s+(?:\w+\s+){0,3}?(?:atendente|pessoa|humano|humana|alguem|vendedor\w*"
    r"|responsavel|gerente)\b"
    r"|\bfalar\s+com\s+(?:o\s+|a\s+)?(?:vendedor\w*|dono|dona|loja|equipe|suporte|sac)\b"
    # a cobrança ("ninguém responde?", "cadê vocês?") — o `pede_atendente` do manual
    r"|\bninguem\s+(?:\w+\s+)?(?:me\s+)?(?:respond\w*|atend\w*|ajud\w*)\b"
    r"|\bcade\s+(?:voces|vcs|vc|voce|a\s+loja|o\s+atendimento|o\s+pessoal)\b"
    r"|\b(?:atendimento|suporte)\s+human[oa]\b"
    # revisão de 21/10/2026: "tem alguém online?", "tem algum atendente
    # disponível?", "tem alguém?"; e a pessoa pedida com as palavras mais
    # simples ("quero uma pessoa", "prefiro um humano", "quero alguém de
    # verdade") — "preciso de uma pessoa pra receber" não é pedido.
    r"|\b(?:alguem|atendente\w*|human[oa])\s+(?:disponive\w*|online|on\s*line|livre)\b"
    r"|\btem\s+alguem\b(?=\s*(?:[?!.,;]|$))"
    r"|\b(?:quero|queria|prefiro|pode\s+ser|me\s+passa|me\s+passe|gostaria\s+de|desejo)\s+"
    r"(?:falar\s+com\s+)?(?:um\s+|uma\s+|a\s+|o\s+)?(?:pessoa|human[oa]|atendente\s+human[oa])\b"
    r"(?!\s+(?:para|pra|pro)\s+(?:receber|retirar|buscar|pegar|entregar|usar))"
    r"|\b(?:alguem|gente)\s+(?:de\s+verdade|real)\b"
)
# A mensagem que é só a pessoa: "pessoa", "humano", "uma pessoa por favor".
_SO_PESSOA = re.compile(
    r"(?:(?:sim|quero|prefiro|isso|um|uma|a|o)\s+)*(?:pessoa|human[oa]|atendente\s+human[oa])"
    r"(?:\s+(?:de\s+verdade|real|por\s+favor|pf|pfv|pfvr|sim))*"
)
# A resposta ao "é robô?" que cita a pessoa (aceita a oferta, sem pergunta nova).
_CITA_PESSOA = re.compile(r"\b(?:pessoas?|human[oa]s?|alguem|equipe|atendente\w*)\b")
# A recusa do atendimento virtual (explícita: robô, IA, automático, virtual).
_ALVO_VIRTUAL = (
    r"(?:robo\w*|bot|chatbot|maquina|ia|inteligencia\s+artificial|atendimento\s+(?:automatico"
    r"|virtual|eletronico)|atendente\s+virtual|virtual|automatico|resposta\s+automatica"
    r"|mensage(?:m|ns)\s+automatica)"
)
_RECUSA_VIRTUAL = re.compile(
    r"\bnao\s+(?:quero|gosto\s+de|aceito|vou)\s+(?:mais\s+)?(?:falar|conversar|ser\s+atendid[oa]"
    r"|tratar)?\s*(?:com|por)?\s*(?:um\s+|uma\s+|o\s+|a\s+)?" + _ALVO_VIRTUAL + r"\b"
    r"|\b(?:chega|cansei|para|pare|parem|parar)\s+de\s+(?:falar\s+com\s+)?(?:um\s+|uma\s+)?"
    + _ALVO_VIRTUAL
    + r"\b"
    r"|\bsem\s+(?:um\s+|uma\s+)?(?:robo\w*|bot|resposta\s+automatica)\b"
    r"|\b(?:robo|bot)\s+nao\b"
    r"|\bnao\s+(?:e|eh)\s+(?:com\s+)?(?:um\s+)?(?:robo|bot|maquina)\s+que\s+(?:eu\s+)?quero\b"
    r"|\b(?:pessoa|humano|humana|gente|atendente)(?:\s+de\s+verdade)?\s*,?\s+(?:e\s+)?nao\s+"
    r"(?:com\s+)?(?:um\s+|uma\s+)?(?:robo\w*|bot|maquina)\b"
)
# O pedido inteiro (o verbo antes incluído) — o que sai do texto antes de
# procurar o que mais o cliente quer (`responde_algo`).
# O do agente na frente: "atendente disponível" sai inteiro (o `\batendente\b`
# do legado deixaria o "disponível" como se fosse pergunta).
_PEDIDO_INTEIRO = re.compile(
    _VERBOS_DO_PEDIDO + r"(?:" + _PEDE_PESSOA_AGENTE.pattern + r"|" + ia._ATENDENTE.pattern + r")"
)
# A oferta da pessoa na resposta da loja (a resposta honesta ao "é robô?").
_OFERTA_DE_PESSOA = re.compile(
    r"\b(?:pessoa|atendente|alguem|colega)\s+(?:d[ao]\s+(?:nossa\s+)?(?:equipe|loja|time)\s+)?"
    r"(?:pode|podera|consegue)\s+(?:\w+\s+)?(?:assumir|continuar|seguir|atender)"
    r"|\bposso\s+(?:te\s+|lhe\s+)?(?:chamar|passar|transferir|encaminhar)\s+(?:\w+\s+){0,3}?"
    r"(?:alguem|pessoa|atendente|equipe)\b"
)
# O "sim" de quem aceita a pessoa oferecida.
_SO_SIM = re.compile(
    r"(?:(?:sim|s|ss|quero|queria|prefiro|pode|podem|pode\s+ser|aceito|isso|claro|por\s+favor"
    r"|pf|pfv|pfvr|uhum|aham|com\s+certeza|desejo|gostaria|passa|chama|pode\s+passar"
    r"|pode\s+chamar)\s*)+"
)
# A irritação que acompanha o pedido (as palavras fortes; o grito e o "!!!" são
# lidos no texto cru, `_gritou`). Alerta, xingamento e reclamação vêm pelos
# sinais e pela pista `reclamacao_forte`. "Que demora" sozinho é o
# `pede_atendente` do manual base ("reclama da demora"): fica com o agente.
_IRRITACAO = re.compile(
    r"\b(?:absurd\w*|ridicul\w*|descaso|desrespeit\w*|falta\s+de\s+respeito|pessim[oa]s?"
    r"|horrivel|horriveis|lamentavel|inadmissivel|inaceitavel|revoltad\w*|revoltante"
    r"|indignad\w*|irritad\w*|irritante|estressad\w*|decepcionad\w*|decepcao|frustrad\w*"
    r"|porcaria\w*|cansei|cansad[oa]s?\s+de|nao\s+aguento\s+mais|chega\s+de|enrola\w*"
    r"|enrolac\w*|nunca\s+mais\s+compro|pior\s+(?:loja|atendimento|compra|empresa|vendedor\w*)"
    r"|(?:ja\s+)?(?:pedi|falei|perguntei|mandei|escrevi)\s+(?:isso\s+|isto\s+)?(?:\d+|duas|tres"
    r"|quatro|cinco|varias|mil|muitas)\s+vezes"
    r"|pela\s+(?:\d+\w*|segunda|terceira|quarta|quinta|decima|enesima|milesima)\s+vez)"
)
# "Você não respondeu a minha pergunta": aponta para uma pergunta de antes.
_NAO_RESPONDERAM = re.compile(
    r"\bnao\s+(?:me\s+)?(?:respond\w*|tive\s+resposta|obtive\s+resposta|recebi\s+resposta)"
    r"|\b(?:minha|a\s+minha)\s+(?:pergunta|duvida)\b|\bsem\s+resposta\b"
)
# A resposta da loja que só pergunta como ajudar (não respondeu nada).
_RESPOSTA_GENERICA = re.compile(
    r"\b(?:em\s+que|como)\s+(?:\w+\s+){0,2}?(?:te\s+|lhe\s+)?(?:ajud\w*|ser\s+util)"
    r"|\bqual\s+(?:e\s+)?(?:a\s+)?(?:sua\s+)?duvida\b|\bdescreva\s+(?:a\s+)?sua\s+duvida\b"
    r"|\bconte\s+(?:aqui\s+|pra\s+gente\s+)?o\s+que\s+(?:precisa|aconteceu)\b"
)
_MAX_PALAVRAS_GENERICA = 25
# O que sobra do pedido e não é pergunta: cumprimento, cortesia, o próprio
# pedido, a cobrança ("cadê vocês?").
_ENCHIMENTO = frozenset(
    """
    oi ola opa ei eae eai alo bom boa dia tarde noite tudo bem ok okay certo beleza
    por favor pfv pf pfvr porfavor obrigado obrigada obg grato grata sim s ss nao nn
    ainda de novo novamente urgente urgencia agora ja logo rapido aqui ai ae la
    alguem algum alguma eu me mim comigo voce voces vc vcs gente pessoal ninguem
    com um uma uns umas o a os as e ou so somente apenas mesmo
    quero queria gostaria preciso precisava necessito desejo prefiro
    pode podem poderia podiam podia consegue conseguem ajudar ajuda ajude
    falar conversar atender atende atendam atendem atendimento atendente atendentes
    atendido atendida humano humana pessoa pessoas real verdade
    responder responde respondem responda chama chame passa passe transfere transfira
    seis 6 opcao numero moca moco amigo amiga senhor senhora gentileza
    aguardo aguardando esperando espero estou to ta tou
    isso que pra para pro no na do da de em cade
    tem teria existe atendendo equipe mas
    """.split()
)
# As palavras que não pesam na comparação da pergunta repetida (`_raizes`): a
# palavra de pergunta, o pronome, o artigo com preposição.
_SEM_PESO_NA_REPETICAO = frozenset(
    """
    entao se qual quais quando como onde quanto quantos quantas porque por sobre
    esse essa esses essas este esta estes estas aquele aquela meu minha meus minhas
    seu sua seus suas dele dela ao aos pelo pela pelos pelas num numa dos das nos nas
    ne hein afinal tambem tb mais muito
    """.split()
)
# A marca da pergunta "é robô?" nas raízes (a pergunta repetida também vale).
_RAIZ_ROBO = "<robo>"


def _do_cliente(m: Any) -> bool:
    return getattr(m, "autor", None) == constantes.AUTOR_CLIENTE and bool(
        (getattr(m, "texto", None) or "").strip()
    )


def _plano_de(texto: str | None) -> str:
    return " ".join(validador.plano_de(texto or "").split())


def pede_pessoa(texto: str | None) -> bool:
    """O cliente pede para falar com uma pessoa (o `ia._ATENDENTE` do legado, a
    opção 6 do menu, o vocabulário do agente, a recusa do virtual)? PURA.

    A pergunta sincera "é robô?"/"vc é humano?" NÃO é pedido (o agente responde).
    """
    plano = _plano_de(texto)
    if not plano:
        return False
    if ia._OPCAO_ATENDENTE.match(plano):
        return True
    if _SO_PESSOA.fullmatch(" ".join(re.sub(r"[^\w\s]", " ", plano).split())):
        return True
    sem_a_pergunta = ia._PERGUNTA_DE_ROBO.sub(" ", plano)
    return bool(
        ia._ATENDENTE.search(sem_a_pergunta)
        or _PEDE_PESSOA_AGENTE.search(sem_a_pergunta)
        or _RECUSA_VIRTUAL.search(plano)
    )


def so_pede_pessoa(texto: str | None) -> bool:
    """A mensagem é só o pedido de pessoa e/ou a pergunta "é robô?", sem mais nada a
    responder (o que o assunto `pede_atendente` resolve)? PURA (21/10/2026).

    O "você não respondeu a minha pergunta" aponta para uma pergunta de antes:
    o "em que posso ajudar?" não a resolve.
    """
    plano = _plano_de(texto)
    robo = ia._PERGUNTA_DE_ROBO.search(plano) is not None
    return (
        (robo or pede_pessoa(texto))
        and not _NAO_RESPONDERAM.search(plano)
        and not responde_algo(ia._PERGUNTA_DE_ROBO.sub(" ", plano))
    )


def recusa_o_virtual(texto: str | None) -> bool:
    """O cliente recusa o atendimento virtual ("não quero falar com robô")? PURA."""
    return bool(_RECUSA_VIRTUAL.search(_plano_de(texto)))


def ofereceu_pessoa(texto: str | None) -> bool:
    """A resposta da loja ofereceu a pessoa ("se preferir, uma pessoa da nossa
    equipe pode assumir a conversa")? PURA."""
    return bool(_OFERTA_DE_PESSOA.search(_plano_de(texto)))


def _so_sim(texto: str | None) -> bool:
    """Só o "sim" ("quero", "prefiro", "pode", "por favor"...), sem mais nada."""
    plano = " ".join(re.sub(r"[^\w\s]", " ", _plano_de(texto)).split())
    return bool(plano) and _SO_SIM.fullmatch(plano) is not None


def _gritou(texto: str | None) -> bool:
    """O grito: "!!!" ou o texto em caixa alta (3+ palavras, 12+ letras)."""
    texto = texto or ""
    if "!!!" in texto:
        return True
    letras = [c for c in texto if c.isalpha()]
    return len(letras) >= 12 and len(texto.split()) >= 3 and all(c.isupper() for c in letras)


def irritado(textos: Iterable[str | None]) -> bool:
    """O turno mostra irritação (palavra forte, grito, "já pedi 3 vezes")? PURA."""
    textos = [t for t in textos if t]
    return any(_gritou(t) for t in textos) or bool(_IRRITACAO.search(_plano_de(" ".join(textos))))


def _clausulas(plano: str) -> list[tuple[str, bool]]:
    """(oração, terminou em "?") — a pontuação separa."""
    return [
        (m.group(1), "?" in m.group(2))
        for m in re.finditer(r"([^.!?;\n]+)([.!?;\n]*)", plano)
        if m.group(1).strip()
    ]


def _sem_o_pedido(plano: str) -> str:
    """O texto plano sem o pedido de pessoa (com o verbo antes), a recusa do virtual
    e o "você não respondeu a minha pergunta" (aponta para uma pergunta de antes)."""
    return _NAO_RESPONDERAM.sub(" ", _RECUSA_VIRTUAL.sub(" ", _PEDIDO_INTEIRO.sub(" ", plano)))


def _raizes(palavras: Iterable[str]) -> frozenset[str]:
    """As raízes que pesam na comparação da pergunta repetida (o plural e o fim da
    palavra não contam: "voltar" = "volta", "potes" = "pote")."""
    saida = set()
    for p in palavras:
        if p in _ENCHIMENTO or p in _SEM_PESO_NA_REPETICAO:
            continue
        if len(p) > 3 and p.endswith("s"):
            p = p[:-1]
        saida.add(p[:5])
    return frozenset(saida)


def _perguntas(texto: str | None) -> list[frozenset[str]]:
    """As perguntas da mensagem ALÉM do pedido de pessoa, cada uma pelas raízes. PURA.

    A pergunta "é robô?" conta (o agente responde com honestidade). O pedido
    (com o verbo antes), a recusa do virtual, o "não respondeu", o
    cumprimento, a cortesia e a cobrança saem; sobra palavra e a oração é
    pergunta ("?"), tem pista de assunto ou é demanda concreta
    (`ia.demanda_concreta`) → conta.
    """
    plano = _plano_de(texto)
    if not plano or ia.mensagem_de_continuidade(texto):
        return []
    saida: list[frozenset[str]] = []
    if ia._PERGUNTA_DE_ROBO.search(plano):
        saida.append(frozenset({_RAIZ_ROBO}))
        plano = ia._PERGUNTA_DE_ROBO.sub(" ", plano)
    for oracao, interrogativa in _clausulas(_sem_o_pedido(plano)):
        palavras = [p for p in re.findall(r"[a-z0-9]+", oracao) if p not in _ENCHIMENTO]
        if not palavras:
            continue
        if (
            interrogativa
            or ia.pistas_de_categoria(oracao)
            or ia.demanda_concreta(" ".join(palavras))
        ):
            saida.append(_raizes(palavras))
    return saida


def responde_algo(texto: str | None) -> bool:
    """A mensagem traz o que responder ALÉM do pedido de pessoa (`_perguntas`)? PURA."""
    return bool(_perguntas(texto))


def _resposta_generica(texto: str | None) -> bool:
    """A resposta da loja só perguntou como ajudar ("Olá! Em que podemos ajudar?")."""
    plano = _plano_de(texto)
    return bool(_RESPOSTA_GENERICA.search(plano)) and len(plano.split()) <= _MAX_PALAVRAS_GENERICA


def _indices_da_loja(recentes: Sequence[Any]) -> list[int]:
    return [i for i, m in enumerate(recentes) if ia.resposta_da_loja(m)]


def _ate_o_turno(recentes: list[Any], gatilho: Any | None) -> list[Any]:
    """As mensagens até o fim do turno do `gatilho`: na sugestão pela tela a loja já
    respondeu depois dele, e o que veio depois não é deste turno."""
    if gatilho is None:
        return recentes
    i = next((i for i, m in enumerate(recentes) if m is gatilho), None)
    if i is None:
        return recentes
    fim = next((j for j in range(i + 1, len(recentes)) if ia.resposta_da_loja(recentes[j])), None)
    return recentes if fim is None else recentes[:fim]


def _turnos(recentes: Sequence[Any]) -> list[tuple[list[Any], Any]]:
    """Os turnos do cliente que a loja já fechou, na ordem: (as mensagens do cliente,
    a resposta real da loja que fechou o turno). O turno atual não entra."""
    saida: list[tuple[list[Any], Any]] = []
    atual: list[Any] = []
    for m in recentes:
        if ia.resposta_da_loja(m):
            saida.append((atual, m))
            atual = []
        elif _do_cliente(m):
            atual.append(m)
    return saida


def _respondidas(turnos: Sequence[tuple[list[Any], Any]]) -> list[frozenset[str]]:
    """As raízes de cada turno que a loja fechou com uma resposta DE VERDADE (não só
    o "em que podemos ajudar?"): o que o cliente perguntou ali já foi respondido."""
    saida = []
    for msgs, loja in turnos:
        if not msgs or _resposta_generica(getattr(loja, "texto", None)):
            continue
        raizes: set[str] = set()
        for m in msgs:
            plano = _plano_de(m.texto)
            if ia._PERGUNTA_DE_ROBO.search(plano):
                raizes.add(_RAIZ_ROBO)
                plano = ia._PERGUNTA_DE_ROBO.sub(" ", plano)
            raizes |= _raizes(re.findall(r"[a-z0-9]+", _sem_o_pedido(plano)))
        saida.append(frozenset(raizes))
    return saida


def _pergunta_nova(texto: str | None, respondidas: Sequence[frozenset[str]]) -> bool:
    """A mensagem traz pergunta que NÃO repete a de um turno já respondido de verdade?

    Repete = as raízes da pergunta cabem nas de um turno respondido ("mas vai
    voltar?" depois de "o pote de 2,5 vai voltar ao estoque?" respondido).
    """
    return any(not any(p <= r for r in respondidas) for p in _perguntas(texto))


def _ficou_sem_resposta(
    turnos: Sequence[tuple[list[Any], Any]], respondidas: Sequence[frozenset[str]]
) -> bool:
    """Há pergunta do cliente que a loja deixou só com o "em que podemos ajudar?"?

    Volta pelos turnos fechados só com a resposta genérica (o caso real de
    21/10/2026); a primeira resposta de verdade encerra a busca.
    """
    for msgs, loja in reversed(turnos):
        if not _resposta_generica(getattr(loja, "texto", None)):
            return False
        if any(_pergunta_nova(m.texto, respondidas) for m in msgs):
            return True
    return False


def tem_o_que_responder(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """O turno do cliente traz algo a responder além do pedido de pessoa? PURA.

    - uma mensagem do turno traz pergunta nova (`_perguntas`) — a que repete a
      de um turno já respondido de verdade não é nova (revisão de 21/10/2026);
    - ficou pergunta sem resposta: a dos turnos que a loja fechou só com um
      "em que podemos ajudar?" (o caso real de 21/10/2026). O "você não
      respondeu a minha pergunta" depois de uma resposta de verdade não traz
      nada novo (`pedido_de_pessoa` → pessoa).
    """
    recentes = _ate_o_turno(list(recentes), gatilho)
    turnos = _turnos(recentes)
    respondidas = _respondidas(turnos)
    rajada = [m for m in ia.rajada_do_cliente(recentes, gatilho) if _do_cliente(m)]
    return any(_pergunta_nova(m.texto, respondidas) for m in rajada) or _ficou_sem_resposta(
        turnos, respondidas
    )


def _pedidos_seguidos(turnos: Sequence[tuple[list[Any], Any]]) -> int:
    """Quantos turnos fechados seguidos, do último para trás, pediram pessoa."""
    n = 0
    for msgs, _loja in reversed(turnos):
        if not msgs:
            continue
        if not any(pede_pessoa(m.texto) for m in msgs):
            break
        n += 1
    return n


def _aceitou_a_oferta(textos: Sequence[str], pede: bool) -> bool:
    """Depois da oferta da pessoa: pediu a pessoa, disse só "sim", ou citou a pessoa
    ("uma pessoa por favor", "a equipe", "humano") sem pergunta nova."""
    return (
        pede
        or all(_so_sim(t) for t in textos)
        or (
            any(_CITA_PESSOA.search(_plano_de(t)) for t in textos)
            and not any(responde_algo(t) for t in textos)
        )
    )


# D4 do dono (04/11/2026; 06ae0f18: a IA respondeu às 19:45:08 e o "6" veio às 19:45:09): o "6"
# sozinho até 60 s depois da resposta do agente cruzou com ela, não é insistência. Depois disso,
# nada muda. O 3º pedido seguido, o irritado e o "sim" à pessoa oferecida valem antes.
_SEIS_CRUZOU_ATE_S = 60


def _seis_cruzou_com_a_resposta(rajada: Sequence[Any], ultima: Any | None) -> bool:
    """O turno é só o "6" do menu, até `_SEIS_CRUZOU_ATE_S` depois da resposta do agente? PURA."""
    if ultima is None or getattr(ultima, "origem", None) != constantes.ORIGEM_IA:
        return False
    respondeu = _momento(ultima)
    falas = [_momento(m) for m in rajada]
    if respondeu is None or None in falas:
        return False
    return all(ia._OPCAO_ATENDENTE.match(_plano_de(m.texto)) for m in rajada) and all(
        (quando - respondeu).total_seconds() <= _SEIS_CRUZOU_ATE_S for quando in falas
    )


def pedido_de_pessoa(recentes: Sequence[Any], gatilho: Any | None) -> str | None:
    """O pedido de pessoa que AINDA manda para pessoa no agente: o motivo, ou None. PURA.

    Ver o comentário da seção (decisão do dono, 21/10/2026). Na ordem: recusou
    o virtual; pediu a pessoa oferecida (ou disse "sim" à oferta); pediu com
    irritação, alerta, xingamento ou reclamação; o 3º pedido seguido
    (`_TETO_DE_PEDIDOS`); fora o "6" que cruzou com a resposta do agente (D4 de 04/11/2026);
    e, sem nada novo a responder: disse que a resposta
    de verdade da loja não respondeu, ou pediu de novo depois da resposta da
    loja (`ia.MOTIVO_INSISTIU_EM_PESSOA`).
    """
    recentes = _ate_o_turno(list(recentes), gatilho)
    rajada = [m for m in ia.rajada_do_cliente(recentes, gatilho) if _do_cliente(m)]
    textos = [m.texto for m in rajada]
    if not textos:
        return None
    if any(recusa_o_virtual(t) for t in textos):
        return MOTIVO_RECUSOU_VIRTUAL
    pede = any(pede_pessoa(t) for t in textos)
    turnos = _turnos(recentes)
    ultima = turnos[-1][1] if turnos else None
    if (
        ultima is not None
        and ofereceu_pessoa(getattr(ultima, "texto", None))
        and _aceitou_a_oferta(textos, pede)
    ):
        return MOTIVO_ACEITOU_A_PESSOA
    if not pede:
        return None
    codigos = _codigos(ia.sinais_com_codigo(textos, agente=True))
    if (
        irritado(textos)
        or codigos & {constantes.HUMANO_ALERTA, constantes.HUMANO_XINGAMENTO}
        or "reclamacao_forte" in ia.pistas_de_categoria(" ".join(textos))
    ):
        return MOTIVO_PEDIU_IRRITADO
    if _pedidos_seguidos(turnos) + 1 >= _TETO_DE_PEDIDOS:
        return MOTIVO_PEDIU_3_VEZES
    if _seis_cruzou_com_a_resposta(rajada, ultima):
        return None
    # D3 (decisão do dono, 23/10/2026 ~12:50): o "6"/"Falar com Atendente" do menu junto de
    # outra fala do cliente ("Já solicitei meu reembolso / Pois o pedido não chegou / 6") é
    # a escolha da opção, não a insistência — o atendente é o agente, que responde o que o
    # cliente disse. Só o pedido de pessoa ESCRITO ("quero falar com uma pessoa"), o "você
    # não respondeu" depois de uma resposta, ou o "6" sozinho repetido sem nada novo vão
    # para pessoa (o 3º pedido seguido, o irritado e a recusa do virtual, acima).
    if not any(pede_pessoa(t) and not ia._OPCAO_ATENDENTE.match(_plano_de(t)) for t in textos):
        outras = [
            _plano_de(t)
            for t in textos
            if not ia._OPCAO_ATENDENTE.match(_plano_de(t))
            and not so_reconhecimento(t)
            and not _so_cumprimento_da_rotina(_plano_de(t))
        ]
        if outras and not any(_NAO_RESPONDERAM.search(o) for o in outras):
            return None
    respondidas = _respondidas(turnos)
    if any(_pergunta_nova(t, respondidas) for t in textos) or _ficou_sem_resposta(
        turnos, respondidas
    ):
        return None
    if (
        ultima is not None
        and not _resposta_generica(getattr(ultima, "texto", None))
        and any(_NAO_RESPONDERAM.search(_plano_de(t)) for t in textos)
    ):
        return MOTIVO_NAO_RESOLVEU
    if any(pede_pessoa(m.texto) for msgs, _loja in turnos for m in msgs):
        return ia.MOTIVO_INSISTIU_EM_PESSOA
    return None


# ── O cliente só agradece/confirma depois de a loja tratar (Kia ao vivo) ──
#
# Kia ao vivo, 21/10/2026 (85176yln23, rascunho 15da122e): a equipe respondeu
# ("vamos abrir um chamado para te ajudar!"), a cliente só disse "Ok Aguardando"
# e "Obrigada" — o agente repetiu a orientação do rastreio e pediu `abrir_chamado`
# de novo. Regra do dono: o turno que é SÓ reconhecimento ou agradecimento, sem
# pergunta nova, depois de a loja já ter respondido o assunto, não pede
# rascunho (DESCARTADO, "não precisa de resposta"; no máximo a linha curta de
# cortesia que o modelo escrever); nunca se repete a orientação já dada nem se
# pede de novo a ação de pessoa que a equipe já fez ou prometeu — é o
# acompanhamento da própria equipe. A ação de pessoa do CÓDIGO (o estado:
# reclamação aberta, 83955…) continua vencendo.

# As palavras do reconhecimento: o "ok", o agradecimento, a espera, o
# cumprimento. Sem "sim"/"pode": depois de uma pergunta da loja, são resposta.
_RECONHECIMENTO = frozenset(
    """
    ok okay okk oks blz beleza certo certinho ta bom entendi entendido entendo combinado perfeito
    otimo otima show joia legal valeu vlw obrigado obrigada obrigados obrigadas obg obgd brigado
    brigada grato grata agradeco agradecida agradecido muito mt mto muitissimo aguardo aguardando
    aguardar aguardarei espero esperando esperar fico no na o a entao tudo bem tranquilo
    tranquila de nada oi ola bom boa dia tarde noite ate mais amanha logo deus abencoe
    por favor gentileza atencao pela retorno
    """.split()
)


def so_reconhecimento(texto: str | None) -> bool:
    """A mensagem é só reconhecimento, agradecimento ou espera ("Ok Aguardando",
    "Obrigada", "fico no aguardo, obrigado!")? PURA. Pergunta ("?") não é."""
    plano = _plano_de(texto)
    if not plano or "?" in plano:
        return False
    palavras = re.findall(r"[a-z0-9]+", plano)
    return bool(palavras) and all(p in _RECONHECIMENTO for p in palavras)


def turno_so_de_reconhecimento(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """O turno do cliente é SÓ reconhecimento/agradecimento depois de uma resposta
    real da loja que tratou o assunto (Kia ao vivo, 21/10/2026)? PURA.

    - a rajada (depois da última resposta real da loja) só tem texto de
      reconhecimento (`so_reconhecimento`) — nenhum anexo, cartão nem pergunta;
    - há resposta real da loja antes dela, que não é só o "em que podemos
      ajudar?" (`_resposta_generica`) nem uma pergunta ao cliente (o "ok"
      depois de "quer que eu abra o chamado?" é resposta, não reconhecimento).
    """
    recentes = list(recentes)
    lojas = _indices_da_loja(recentes)
    if not lojas:
        return False
    rajada = ia.rajada_do_cliente(recentes, gatilho)
    if not rajada or any(
        getattr(m, "autor", None) != constantes.AUTOR_CLIENTE
        or _e_anexo(m)
        or constantes.e_cartao_do_comprador(getattr(m, "payload", None))
        or not so_reconhecimento(getattr(m, "texto", None))
        for m in rajada
    ):
        return False
    ultima = recentes[lojas[-1]]
    texto_da_loja = getattr(ultima, "texto", None) or ""
    return not _resposta_generica(texto_da_loja) and "?" not in texto_da_loja


# Calibração v8 com a chave (22/10/2026, viz-responde-03): a pergunta deixada só
# com o "em que podemos ajudar?" da loja continua pendente — com ou sem "?" ("queria
# saber se o laranja volta"), que o `_perguntas` não vê. O placeholder do anexo
# ("[Figurinha]", "[Mensagem]") e a recusa à pergunta genérica ("não, obrigado") não
# deixam nada.
_PLACEHOLDER = re.compile(r"^\s*\[[^\]]{1,40}\]\s*$")
_RECUSA_DA_GENERICA = re.compile(
    r"^\W*(?:nao|n|nn|nada)(?:\W+(?:obrigad[oa]s?|obg|valeu|vlw|era\s+so\s+isso|so\s+isso"
    r"|por\s+enquanto|tudo\s+certo|ta\s+tudo\s+certo|nao))*\W*$"
)


def _fala_sem_pedido(texto: str | None) -> bool:
    return (
        not (texto or "").strip()
        or _PLACEHOLDER.match(texto or "") is not None
        or ia.mensagem_de_continuidade(texto)
        or so_reconhecimento(texto)
        or so_pede_pessoa(texto)
    )


def fala_deixada_com_generica(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """Uma fala do cliente que pede algo ficou só com o "em que podemos ajudar?" da
    loja (os turnos fechados só com a resposta genérica, do último para trás), e a
    rajada não é a recusa a ela ("não, obrigado")? PURA (viz-responde-03)."""
    recentes = _ate_o_turno(list(recentes), gatilho)
    rajada = [m for m in ia.rajada_do_cliente(recentes, gatilho) if _do_cliente(m)]
    if rajada and all(_RECUSA_DA_GENERICA.match(_plano_de(m.texto)) for m in rajada):
        return False
    for msgs, loja in reversed(_turnos(recentes)):
        if not _resposta_generica(getattr(loja, "texto", None)):
            return False
        if any(not _fala_sem_pedido(m.texto) for m in msgs):
            return True
    return False


def sinais_do_agente(
    sinais: Iterable[tuple[str, str]], recentes: Sequence[Any], gatilho: Any | None
) -> list[tuple[str, str]]:
    """Os sinais do texto (`ia.sinais_com_codigo(..., agente=True)`) com o pedido de
    pessoa pela régua do agente (21/10/2026). PURA.

    O `HUMANO_ATENDENTE` sai sempre ("cliente pediu atendente" e o "é robô?"
    não mandam para pessoa) e volta, na frente e com o motivo, só com
    `pedido_de_pessoa`. É o que o `ia._gerar`, o `replay.montar_base`, a
    `gatilhos` sem os sinais e a Caixa Humano (`humano._triar_do_agente`) usam:
    a mesma régua nos quatro.
    """
    saida = [(c, f) for c, f in sinais if c != constantes.HUMANO_ATENDENTE]
    if motivo := pedido_de_pessoa(recentes, gatilho):
        saida.insert(0, (constantes.HUMANO_ATENDENTE, motivo))
    return saida


def _sinais_da_rajada(recentes: Sequence[Any], gatilho: Any | None) -> set[str]:
    """Os códigos dos sinais como o `humano.triar` calcula (sem o `BaseDoGerar`)."""
    rajada = ia.rajada_do_cliente(list(recentes), gatilho)
    textos = [m.texto for m in rajada if getattr(m, "texto", None)]
    return _codigos(sinais_do_agente(ia.sinais_com_codigo(textos, agente=True), recentes, gatilho))


def _antes(
    recentes: Sequence[Any], gatilho: Any | None, codigos: set[str]
) -> tuple[list[GatilhoPessoa], bool]:
    """Os gatilhos que dispensam o modelo e o "só cartão" (ver `gatilhos_antes_do_modelo`)."""
    rajada = ia.rajada_do_cliente(list(recentes), gatilho)
    saida: list[GatilhoPessoa] = []
    if constantes.HUMANO_INSTRUCAO in codigos:
        saida.append(_gatilho(constantes.ACAO_INSTRUCAO, antes=True))
    if _so_anexo(rajada) and pediu_evidencia(recentes, gatilho):
        saida.append(_gatilho(constantes.ACAO_ANALISAR_EVIDENCIA, DETALHE_SO_ANEXO, antes=True))
    elif depois_do_recibo(recentes, gatilho):
        # Revisão cruzada do an0311 (03/11/2026): depois do recibo da evidência, o turno do
        # cliente (a legenda atrasada, o "ok", a pergunta) é da pessoa que analisa — sem o
        # modelo (o "mande o vídeo" de novo nunca sai).
        saida.append(
            _gatilho(constantes.ACAO_ANALISAR_EVIDENCIA, DETALHE_DEPOIS_DO_RECIBO, antes=True)
        )
    return saida, _so_cartao(rajada)


def gatilhos_antes_do_modelo(
    recentes: Sequence[Any],
    gatilho: Any | None,
    *,
    sinais: Iterable[tuple[str, str]] | None = None,
    ia_e_o_atendente: bool = False,
) -> AntesDoModelo:
    """Quando o agente NÃO roda — sem pacote, sem modelo, sem custo. PURA.

    - texto com cara de instrução para a IA → pessoa (`instrucao`);
    - SÓ anexo depois de a loja pedir foto/vídeo → pessoa (`analisar_evidencia`);
    - turno só com o cartão do produto/pedido → nenhum rascunho (spec 6.2).
    Anexo sem pedido antes: o agente roda (pergunta como pode ajudar).
    `sinais` = o `BaseDoGerar.sinais`; None = calcula da rajada
    (`sinais_do_agente`). `ia_e_o_atendente` não muda nada desde 21/10/2026 (a
    régua do pedido de pessoa do agente não depende do `pede_atendente`
    liberado); fica pela assinatura.
    """
    codigos = _codigos(sinais) if sinais is not None else _sinais_da_rajada(recentes, gatilho)
    antes, so_cartao = _antes(recentes, gatilho, codigos)
    return AntesDoModelo(gatilhos=tuple(antes), so_cartao=so_cartao and not antes)


def _planos_do_turno(
    recentes: Sequence[Any], gatilho: Any | None
) -> tuple[list[Any], list[str], str]:
    """(rajada, os textos do turno — as perguntas pendentes ou a rajada —, o plano)."""
    rajada = ia.rajada_do_cliente(list(recentes), gatilho)
    foco = ia.perguntas_pendentes(list(recentes), gatilho)
    textos = [m.texto or "" for m in (foco or rajada)]
    return rajada, textos, _plano([m.texto for m in rajada] + textos)


def pistas_de_orientacao(recentes: Sequence[Any], gatilho: Any | None) -> list[str]:
    """Os assuntos de ORIENTAÇÃO que o turno do cliente toca, seja qual for o
    assunto que o modelo declarou (revisão de 20/10/2026). PURA.

    As pistas de texto (`ia.pistas_de_categoria`) e a opção sensível do menu
    (`ia.assuntos_sensiveis_do_menu`) que estão em `ASSUNTOS_ORIENTACAO`, na
    ordem de lá. Vão em `fatos.agente.pistas_orientacao`: o envio sozinho
    exige TODAS no `auto_orientacao` do canal ("Cadê meu pedido? Se não chegar
    quero cancelar", declarado rastreio, não leva a orientação de
    cancelamento sem o dono ter liberado).
    """
    recentes = list(recentes)
    _rajada, _textos, plano = _planos_do_turno(recentes, gatilho)
    vistas = (
        set(ia.pistas_de_categoria(plano))
        | set(ia.assuntos_sensiveis_do_menu(recentes, gatilho))
        | _pistas_do_agente(plano)
    )
    return [a for a in constantes.ASSUNTOS_ORIENTACAO if a in vistas]


# Rodada 4b (21/10/2026, achado 2 da revisão r4): as pistas FINAS do turno que
# as pistas de categoria do legado não veem — "vocês emitem nota?" (a nota
# fiscal sem o "fiscal") e "qual o prazo pra chegar?" (a chegada: com pedido, o
# rastreio; sem, o prazo antes da compra). Só valem para a liberação do envio
# sozinho (`pistas_do_turno`); o legado não muda.
_PISTA_NOTA = re.compile(
    r"\b(?:emit\w*|emissao|manda\w*|envia\w*|vem|veem|vai|acompanha\w*|tem|sai|preciso\s+d[ae]"
    r"|precisar\s+d[ae]|com)\s+(?:\w+\s+){0,2}?(?:a\s+)?(?:nota|nf|nfe)\b"
    r"(?!\s+(?:\d|de\s+avaliac|da\s+avaliac|alta|baixa|maxima|dez|cinco|mil|10|5)\b)"
    r"|\bnota\s+(?:fiscal|eletronica)\b|\bnf-?e?\b|\bdanfe\b"
)
_PISTA_CHEGADA = re.compile(
    r"\b(?:prazo|quanto\s+tempo|quantos\s+dias|demora\w*|falta\s+muito|previsao)\s+(?:\w+\s+){0,3}?"
    r"(?:pra|para|de|a|da)?\s*(?:cheg\w*|entreg\w*|receb\w*)"
    r"|\bquando\s+(?:\w+\s+){0,2}?(?:chega|chegara|vai\s+chegar|entrega|entregam|recebo|vou\s+receber"
    r"|sera\s+entregue)\b"
    r"|\b(?:chega|chegam|entrega|entregam)\s+(?:\w+\s+){0,2}?(?:em\s+)?(?:quantos\s+dias|quando)\b"
)


def _pistas_finas(plano: str, *, com_pedido: bool) -> set[str]:
    vistas: set[str] = set()
    if _PISTA_NOTA.search(plano):
        vistas.add("nota_fiscal")
    if _PISTA_CHEGADA.search(plano):
        vistas.add("rastreio" if com_pedido else "prazo_antes_compra")
    return vistas


def pistas_do_turno(
    recentes: Sequence[Any], gatilho: Any | None, *, com_pedido: bool = False
) -> list[str]:
    """TODAS as pistas de assunto do turno do cliente, sem filtrar pela orientação
    (rodada 4b, achado 2 da revisão r4). PURA.

    As pistas de categoria (`ia.pistas_de_categoria`), a opção sensível do menu,
    as pistas próprias do agente e as finas (`_pistas_finas`). Vão em
    `fatos.agente.pistas_turno`: o envio sozinho exige cada uma que o assunto
    declarado não cobre liberada no canal (`ia.trava_do_agente`) — num turno
    com dois assuntos, o não liberado não sai junto com o liberado.
    """
    recentes = list(recentes)
    _rajada, _textos, plano = _planos_do_turno(recentes, gatilho)
    vistas = (
        list(ia.pistas_de_categoria(plano))
        + list(ia.assuntos_sensiveis_do_menu(recentes, gatilho))
        + sorted(_pistas_do_agente(plano))
        + sorted(_pistas_finas(plano, com_pedido=com_pedido))
    )
    return list(dict.fromkeys(vistas))


# As lacunas do rascunho que SÃO o assunto (o código de rastreio, a previsão, a
# nota): o rascunho que as usa trata desse assunto, declarado ou não.
_LACUNAS_DO_ASSUNTO = (
    ("{rastreio}", "rastreio"),
    ("{previsao_entrega}", "rastreio"),
    ("{nf_numero}", "nota_fiscal"),
)


def pistas_do_rascunho(texto: str | None) -> list[str]:
    """Os assuntos que o RASCUNHO trata pelas lacunas (rodada 4b). PURA."""
    return list(dict.fromkeys(a for lacuna, a in _LACUNAS_DO_ASSUNTO if lacuna in (texto or "")))


def _pistas_do_agente(plano: str) -> set[str]:
    """Os assuntos que as pistas PRÓPRIAS do agente tocam (revisão 2 de 20/10/2026)."""
    vistas: set[str] = set()
    if _PEDE_SEGURAR.search(plano):
        vistas.add("cancelamento")
    if _PEDE_ENDERECO.search(plano):
        vistas.add("endereco")
    if (
        (_DISSE_QUE_ENTREGOU.search(plano) and _SO_NAO_RECEBI.search(plano))
        or _SUMIU.search(plano)
        or _ENTREGA_ERRADA.search(plano)
        or _RASTREIO_PARADO.search(plano)
    ):
        vistas.add("entrega_nao_recebida")
    if _pede_desconto(_NAO_E_PEDIDO.sub(" ", plano)):
        vistas.add("desconto")
    return vistas


def gatilhos(
    conversa: Any,
    recentes: Sequence[Any],
    ctx: Mapping[str, Any],
    *,
    gatilho: Any | None,
    postado: str | None,
    chaves_ativas: Collection[str],
    sinais: Iterable[tuple[str, str]] | None = None,
    ia_e_o_atendente: bool = False,
    sinais_do_cliente: Collection[str] = (),
    uf_restrita: bool = False,
    agora: datetime | None = None,
) -> list[GatilhoPessoa]:
    """Os gatilhos de código da régua 6.3, na ordem dela. PURA (sem banco, sem modelo).

    `conversa` = `AtendimentoConversa` (canal, dados, etiquetas); `recentes`
    e `gatilho` = os do `_gerar`; `ctx` = `contexto_da_conversa`; `postado`
    = `POSTADO_*`/None; `chaves_ativas` = as `CHAVES_QUE_TROCAM_GATILHO`
    com fato ativo; `sinais` = os (código `HUMANO_*`, frase) já ajustados
    pela régua do pedido de pessoa do agente (o `BaseDoGerar.sinais`,
    `sinais_do_agente`) — None = calcula da rajada como o `humano.triar`
    (`ia_e_o_atendente` não muda nada desde 21/10/2026);
    `sinais_do_cliente` = os códigos do cartão Cliente; `uf_restrita` = o
    pedido vai para UF com restrição de envio (`gatilhos_de_codigo` lê);
    `agora` = o relógio da régua da entrega atrasada (item 22, 22/10/2026: o
    `ctx.agora()` do rascunho — o `as_of` no replay —; None = agora).
    """
    recentes = list(recentes)
    ctx = ctx if isinstance(ctx, Mapping) else {}
    agora = agora or datetime.now(UTC)
    rajada, textos, plano = _planos_do_turno(recentes, gatilho)
    codigos = _codigos(sinais) if sinais is not None else _sinais_da_rajada(recentes, gatilho)
    pistas = set(ia.pistas_de_categoria(plano)) | _pistas_do_agente(plano)
    menu = set(ia.assuntos_sensiveis_do_menu(recentes, gatilho))
    etiquetas = etiquetas_da_conversa(conversa)
    pedido = ctx.get("pedido") if isinstance(ctx.get("pedido"), Mapping) else None
    logistica = ctx.get("logistica") if isinstance(ctx.get("logistica"), Mapping) else None
    ativas = set(chaves_ativas)
    saida: list[GatilhoPessoa] = []

    # 1 — Ag. cancelamento (o porquê sem o número da situação).
    if constantes.ETIQUETA_AG_CANCELAMENTO in etiquetas or ia.em_aguardando_cancelamento(
        dict(pedido) if pedido else None
    ):
        bloco = (pedido or {}).get("ag_cancelamento")
        codigo = bloco.get("codigo") if isinstance(bloco, Mapping) else None
        saida.append(_gatilho(constantes.ACAO_AG_CANCELAMENTO, _MOTIVO_AG_CANCELAMENTO.get(codigo)))
    # 2 — alerta (Procon, Justiça, golpe...), xingamento ou a ameaça de
    # reclamação/disputa/mediação (a pista `reclamacao_forte`, que no legado
    # mandava para pessoa pela pista de assunto só-humano; revisão de 20/10/2026).
    if codigos & {constantes.HUMANO_ALERTA, constantes.HUMANO_XINGAMENTO} or (
        "reclamacao_forte" in pistas
    ):
        saida.append(_gatilho(constantes.ACAO_JURIDICO_FRAUDE_OFENSA))
    elif contesta_a_decisao_da_loja(recentes, gatilho):
        # Item 2 da análise de 31/10–02/11 (o dono, 03/11/2026; 7fcf8f73): contestar a
        # decisão que a loja já deu ou ameaçar escalar à plataforma é da pessoa.
        saida.append(_gatilho(constantes.ACAO_JURIDICO_FRAUDE_OFENSA, DETALHE_CONTESTA))
    # 3 — reclamação/mediação aberta. Itens 22 e 24 da auditoria ao vivo
    # (22/10/2026, Barbosa Shopee 01:25–01:37): também a devolução/reembolso que o
    # comprador já abriu na plataforma (o pedido em TO_RETURN, o cartão de
    # devolução da Shopee aberto) — a loja responde a solicitação na Central do
    # Vendedor; o agente só confirma que ela foi aberta, nunca decide.
    devolucao_aberta = devolucao_na_plataforma(conversa, recentes, ctx, agora=agora)
    # Item 32 (22/10/2026, 3c): a devolução de rotina (sem nada para a loja decidir) não
    # é pessoa — o cartão da devolução e o retrato em devolução são dela também. A
    # reclamação aberta em OUTRA conversa do comprador (o cartão Cliente) continua.
    rotina = rotina_do_turno(conversa, ctx, recentes, gatilho, sinais_do_cliente)
    if not rotina and (
        getattr(conversa, "canal", None) == constantes.CANAL_RECLAMACAO
        or constantes.ETIQUETA_RECLAMACAO in etiquetas
        or ia._reclamacoes_abertas(dict(ctx))
        or constantes.reclamacao_aberta(getattr(conversa, "dados", None))
        or "reclamacao_aberta" in sinais_do_cliente
    ):
        saida.append(_gatilho(constantes.ACAO_RECLAMACAO_ABERTA))
    elif not rotina and devolucao_aberta:
        saida.append(_gatilho(constantes.ACAO_RECLAMACAO_ABERTA, DETALHE_DEVOLUCAO_NA_PLATAFORMA))
    # 4 — avaliação de nota baixa.
    if (
        _avaliacao_ruim(conversa)
        or any(n <= constantes.NOTA_BAIXA_AVALIACAO for n in ia._avaliacoes_pendentes(dict(ctx)))
        or "avaliou_mal" in sinais_do_cliente
    ):
        saida.append(_gatilho(constantes.ACAO_AVALIACAO_BAIXA))
    # 5 e 10 (só anexo) — os que nem chamam o modelo.
    antes, _ = _antes(recentes, gatilho, codigos)
    saida.extend(g for g in antes if g.codigo == constantes.ACAO_INSTRUCAO)
    # 6 — pediu pessoa (a régua do agente já veio nos sinais: `sinais_do_agente`).
    if constantes.HUMANO_ATENDENTE in codigos:
        saida.append(_gatilho(constantes.ACAO_PEDIU_PESSOA))
    # 7 e 8 — o que ainda dá para fazer antes da postagem. O estado
    # desconhecido (fora do espelho, 83955) conta como "pode não ter saído" —
    # o lado seguro — só quando HÁ pedido (revisão 2 de 20/10/2026: "posso
    # cancelar se demorar?" antes da compra é orientação).
    if pode_nao_ter_saido(postado, conversa, ctx=ctx, recentes=recentes):
        detalhe = None if postado == POSTADO_NAO else DETALHE_POSTAGEM_DESCONHECIDA
        if "cancelamento" in menu or _pede_cancelar(
            pistas, plano, getattr(conversa, "plataforma", None)
        ):
            saida.append(_gatilho(constantes.ACAO_SEGURAR_ENVIO, detalhe))
        if _loja_altera_endereco(getattr(conversa, "plataforma", None)) and (
            "endereco" in pistas or "endereco" in menu or _DESTINATARIO.search(plano)
        ):
            saida.append(_gatilho(constantes.ACAO_ALTERAR_ENDERECO, detalhe))
    # 9 — arquivo, correção ou reemissão da NF (e a NF no CNPJ).
    if ia.nf_exige_pessoa(textos) or _PEDE_NF_CNPJ.search(plano):
        saida.append(_gatilho(constantes.ACAO_ENVIAR_ARQUIVO_NF))
    # 10 — a evidência que a loja pediu chegou.
    so_anexo = [g for g in antes if g.codigo == constantes.ACAO_ANALISAR_EVIDENCIA]
    if so_anexo:
        saida.extend(so_anexo)
    elif any(_e_anexo(m) for m in rajada) and pediu_evidencia(recentes, gatilho):
        saida.append(_gatilho(constantes.ACAO_ANALISAR_EVIDENCIA, DETALHE_ANEXO_COM_TEXTO))
    # 11 — consta entregue e não chegou, extravio, volta ao remetente.
    status_log = validador.plano_de(str((logistica or {}).get("status") or ""))
    if (
        # O pedido entregue pelo MESMO dado que o modelo vê (`pedido_entregue`:
        # a logística ou a situação Entregue do Bling — eval do TikTok, 21/10/2026).
        (
            _NAO_RECEBEU.search(plano)
            and pedido_entregue(ctx)
            and not so_a_nf_nao_chegou(plano, [g.codigo for g in saida])
        )
        # Revisão da rodada 6 (22/10/2026): o retrato do MESMO pedido diz entregue
        # (TO_CONFIRM_RECEIVE/COMPLETED; a logística do espelho parada) e o cliente diz
        # que não recebeu A ENTREGA — o retrato que tira o atraso põe o chamado do não
        # recebimento (67 conversas em 30 dias; 13 sem a linha da logística).
        or (
            entregue_no_retrato(retrato_do_pedido(conversa, ctx, agora=agora))
            and _NAO_RECEBEU.search(plano)
            and _nao_chegou_a_entrega(plano)
        )
        or afirma_consta_entregue([m.texto for m in rajada] + textos)
        or (_DISSE_QUE_ENTREGOU.search(plano) and _SO_NAO_RECEBI.search(plano))
    ):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_NAO_RECEBEU))
    elif extravio_relatado(plano) or _SUMIU.search(plano):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_EXTRAVIO))
    elif (
        _ENTREGA_ERRADA.search(plano)
        if _loja_altera_endereco(getattr(conversa, "plataforma", None))
        else _entrega_errada_no_ml(plano)
    ):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_ENTREGA_ERRADA))
    elif _RASTREIO_PARADO.search(plano) and postado not in (POSTADO_NAO, POSTADO_CANCELADO):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_RASTREIO_PARADO))
    elif _DEVOLVIDO.search(status_log):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_DEVOLVIDO))
    # Item 22 da auditoria ao vivo (22/10/2026, 440a83e7): a entrega atrasada, por
    # ÚLTIMO (o "devolvido ao remetente" e o "consta entregue" dizem mais) e nunca
    # com a devolução já aberta na plataforma (aí é a reclamação, acima).
    elif not devolucao_aberta and atraso_de_entrega(
        conversa, ctx, plano, postado=postado, agora=agora
    ):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_ATRASO))
    # Item 31 (22/10/2026, 79b5d2f5): "parado desde o dia 18, não atualiza" com o retrato
    # fresco do MESMO pedido mostrando o último evento de dias atrás.
    elif not devolucao_aberta and rastreio_parado_no_retrato(
        conversa, ctx, plano, postado=postado, agora=agora
    ):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_PARADO))
    # Revisão cruzada do an0311 (03/11/2026): a etiqueta Abrir chamado (entrega) de um turno
    # anterior que ninguém da loja respondeu ainda — a resposta de agora não a apaga. Com o
    # chamado já no pedido (a pessoa agiu) ou a devolução aberta (a régua dela), não.
    elif (
        not devolucao_aberta
        and not ctx.get("chamados")
        and constantes.ACAO_ABRIR_CHAMADO in etiquetas_que_continuam(conversa, gatilho)
    ):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_CHAMADO_PENDENTE))
    # 12 — dinheiro fora do fluxo do app; a "diferença" cede à recusa padrão.
    sem_pedido_falso = _NAO_E_PEDIDO.sub(" ", plano)
    if (
        _FORA_DA_PLATAFORMA.search(sem_pedido_falso)
        or _PIX.search(_PIX_DA_COMPRA.sub(" ", sem_pedido_falso))
        or (_DIFERENCA.search(sem_pedido_falso) and CHAVE_RECUSA_TROCA_DIFERENCA not in ativas)
    ):
        saida.append(_gatilho(constantes.ACAO_APROVAR_FORA_DA_PLATAFORMA))
    # 13 — desconto/atacado e brinde/amostra: cada um cede à SUA recusa padrão.
    if (_pede_desconto(sem_pedido_falso) and CHAVE_RECUSA_DESCONTO not in ativas) or (
        _PEDE_BRINDE.search(sem_pedido_falso) and CHAVE_RECUSA_BRINDE not in ativas
    ):
        saida.append(_gatilho(constantes.ACAO_DESCONTO_BRINDE))
    # 14 — pós-venda para UF com restrição (a UF nunca vai ao motivo). O pedido
    # já CANCELADO não tem mais o que decidir (eval real de 21/10/2026, dev
    # b546657edb4d: o cliente do pedido cancelado pela restrição perguntou do
    # estorno — a orientação do reembolso é a resposta, e a exceção ia junto).
    if uf_restrita and postado != POSTADO_CANCELADO:
        saida.append(_gatilho(constantes.ACAO_EXCECAO, DETALHE_UF_RESTRITA))
    # 15 — remetente sem o fato aprovado.
    if any(ia.duvida_de_remetente(t) for t in textos) and CHAVE_REMETENTE not in ativas:
        saida.append(_gatilho(constantes.ACAO_DADO_INDISPONIVEL, DETALHE_REMETENTE))

    # Na ordem da régua, um por código (o primeiro motivo fica).
    por_codigo: dict[str, GatilhoPessoa] = {}
    for g in saida:
        por_codigo.setdefault(g.codigo, g)
    return [por_codigo[c] for c in constantes.ACOES_PESSOA if c in por_codigo]


def ha_pedido(
    conversa: Any = None, ctx: Mapping[str, Any] | None = None, recentes: Sequence[Any] = ()
) -> bool:
    """A conversa tem pedido: o do contexto, o `pedido_marketplace` ou o cartão
    de pedido no histórico? PURA (revisão 2 de 20/10/2026)."""
    if isinstance(ctx, Mapping) and ctx.get("pedido"):
        return True
    if (getattr(conversa, "pedido_marketplace", None) or "").strip():
        return True
    return any(_cartao_de_pedido(m) for m in recentes)


def _cartao_de_pedido(m: Any) -> bool:
    """A mensagem traz o cartão de PEDIDO (o anexo enriquecido ou o item cru)?"""
    if any(
        isinstance(a, Mapping) and a.get("tipo") == "pedido" and a.get("pedido")
        for a in getattr(m, "anexos", None) or []
    ):
        return True
    payload = getattr(m, "payload", None)
    if not isinstance(payload, Mapping):
        return False
    return (
        payload.get("message_type") == constantes.TIPO_SHOPEE_CARTAO_PEDIDO
        or payload.get("type") == constantes.TIPO_TIKTOK_CARTAO_PEDIDO
    )


def pode_nao_ter_saido(
    postado: str | None,
    conversa: Any = None,
    *,
    ctx: Mapping[str, Any] | None = None,
    recentes: Sequence[Any] | None = None,
) -> bool:
    """O pedido pode ainda não ter saído (os gatilhos 7 e 8)? PURA.

    "nao" sim; None (o código não sabe: fora do espelho, 83955) também — o
    lado seguro —, menos na pergunta pública do anúncio (antes da compra) e,
    com `ctx`/`recentes` (revisão 2 de 20/10/2026), quando a conversa não tem
    pedido nenhum (`ha_pedido`: "posso cancelar se demorar?" antes da compra
    é orientação — o agente pergunta o número); "sim", "mesmo_dia" e
    "cancelado", não.
    """
    if postado == POSTADO_NAO:
        return True
    if postado is not None or getattr(conversa, "canal", None) == constantes.CANAL_PERGUNTA:
        return False
    if ctx is None and recentes is None:
        return True
    if _so_cartoes_cancelados(conversa, ctx, recentes or ()):
        return False
    if _so_cartoes_nao_pagos(conversa, ctx, recentes or ()):
        return False
    return ha_pedido(conversa, ctx, recentes or ())


def _status_dos_cartoes(m: Any) -> list[str | None]:
    """O status de cada cartão de pedido da mensagem (o anexo enriquecido); None quando o
    cartão não diz (o item cru da plataforma)."""
    saida: list[str | None] = [
        str(a.get("status")) if a.get("status") else None
        for a in getattr(m, "anexos", None) or []
        if isinstance(a, Mapping) and a.get("tipo") == "pedido" and a.get("pedido")
    ]
    payload = getattr(m, "payload", None)
    if (
        isinstance(payload, Mapping)
        and (
            payload.get("message_type") == constantes.TIPO_SHOPEE_CARTAO_PEDIDO
            or payload.get("type") == constantes.TIPO_TIKTOK_CARTAO_PEDIDO
        )
        and not saida
    ):
        saida.append(None)
    return saida


def _so_cartoes_cancelados(
    conversa: Any, ctx: Mapping[str, Any] | None, recentes: Sequence[Any]
) -> bool:
    """O pedido só aparece pelo cartão do chat e TODO cartão diz cancelado? PURA.

    O eval de 13/11/2026: "Cancela" num chat da Shopee em que o único pedido era o cartão
    com status "Cancelado" (o pedido fora do sistema) — o código não sabia o estado, ficou
    no lado seguro e pediu "segurar envio" (nos dois modelos). Cancelado não tem envio a
    segurar. Cartão sem status, pedido no contexto ou na conversa: a regra de antes.
    """
    if isinstance(ctx, Mapping) and ctx.get("pedido"):
        return False
    if (getattr(conversa, "pedido_marketplace", None) or "").strip():
        return False
    status = [st for m in recentes for st in _status_dos_cartoes(m)]
    return bool(status) and all(
        st is not None and "cancel" in validador.plano_de(st) for st in status
    )


# O pedido que ainda está AGUARDANDO PAGAMENTO (13/11/2026, Mini: "cancela essa compra" com o
# cartão "Aguardando pagamento" pediu "segurar o envio"): sem pagamento não há envio a segurar
# — o próprio cliente cancela pelo app (a resposta diz como).
_AGUARDANDO_PAGAMENTO = re.compile(r"\b(?:aguardando\s+pagamento|nao\s+pago|a\s+pagar|unpaid)\b")


def _so_cartoes_nao_pagos(
    conversa: Any, ctx: Mapping[str, Any] | None, recentes: Sequence[Any]
) -> bool:
    """O pedido NÃO está no sistema (o não pago não vai ao Bling — mesmo com o número na
    conversa) e TODO cartão do chat diz "aguardando pagamento"? PURA. Pago depois, o pedido
    entra no sistema (`ctx["pedido"]`) e a regra de sempre volta."""
    if isinstance(ctx, Mapping) and ctx.get("pedido"):
        return False
    status = [st for m in recentes for st in _status_dos_cartoes(m)]
    return bool(status) and all(
        st is not None and _AGUARDANDO_PAGAMENTO.search(validador.plano_de(st)) for st in status
    )


# ── Os OUTROS pedidos lidos pelas ferramentas (revisão de 20/10/2026) ─────


def _loja_altera_endereco(plataforma: str | None) -> bool:
    return plataforma not in constantes.PLATAFORMAS_SEM_ALTERAR_ENDERECO


# "Comprei no endereço errado" é o pedido da regra do endereço, não o "comprei errado" do gatilho 7.
_COMPREI_NO_ENDERECO_ERRADO = re.compile(
    r"\b(?:comprei|pedi|finalizei)\s+(?:(?:no|com|o|um)\s+)?(?:endereco\s+errad\w*"
    r"|errad\w*\s+(?:o\s+)?endereco)\b"
)


def _pede_cancelar(pistas: Collection[str], plano: str, plataforma: str | None) -> bool:
    """A pista do cancelamento vale no gatilho 7? PURA. Fora do ML, sempre."""
    if "cancelamento" not in pistas:
        return False
    if _loja_altera_endereco(plataforma) or not _COMPREI_NO_ENDERECO_ERRADO.search(plano):
        return True
    sem_o_endereco = _COMPREI_NO_ENDERECO_ERRADO.sub(" ", plano)
    return "cancelamento" in {
        *ia.pistas_de_categoria(sem_o_endereco),
        *_pistas_do_agente(sem_o_endereco),
    }


# A mudança com todas as letras: o verbo colado ao lugar da entrega, sem pontuação e sem outro nome
# no meio. A pista do legado (55 caracteres de qualquer coisa) lê "Quero trocar a mala, qual o
# endereço para devolver?" e "Mudei de ideia, qual o endereço da loja?"; "Meu endereço é em Goiás,
# chega amanhã?" também não pede nada. O lugar tem outros nomes ("mudar o local", "alterar a rua",
# "acrescentar o complemento", "o endereço certo é outro", "esse endereço não é mais válido").
_MUDAR_NA_FALA = r"(?:alter|mud|troc|corrig|atualiz|arrum|conserta|edit|ajust)\w*"
_LUGAR_NA_FALA = (
    r"(?:endereco|cep|local|rua|bairro|complemento|numero\s+d[ao]\s+(?:casa|apartamento|apto|predio"
    r"|residencia|rua))"
)
_VAO_DA_MUDANCA = (
    r"(?:(?:o|a|os|as|meu|minha|seu|sua|este|esse|esta|essa|de|do|da|para|pra|pro|um|uma|outro|outra"
    r"|novo|nova|ja|logo|so|dados?|nome)\s+){0,3}?"
)
_MUDANCA_DO_ENDERECO_NA_FALA = re.compile(
    rf"\b{_MUDAR_NA_FALA}\s+{_VAO_DA_MUDANCA}{_LUGAR_NA_FALA}\b"
    rf"|\b(?:endereco|cep)\s+(?:(?!nao\b|for\b|se\b)\w+\s+){{0,4}}?(?:{_MUDAR_NA_FALA}|errad\w*"
    r"|incorret\w*|incomplet\w*)\b"
    # O "é" sem acento, com o que só ele aceita: "o endereço certo e agora?" é a conjunção.
    r"|\bendereco\s+(?:certo|correto|novo)\s+e\s+(?:(?:n[ao]|em|a|o)\s+)?"
    r"(?:outr[oa]|rua|avenida|av|travessa|alameda|rodovia|\d+)\b"
    r"|\b(?:endereco|cep)\s+nao\s+(?:e\s+mais\s+valido|vale\s+mais|existe\s+mais)\b"
    r"|\b(?:acrescent\w*|inclu\w*|adicion\w*|coloc\w*|bot(?:ar|ei|a)|insir\w*|inser\w*)\s+"
    rf"{_VAO_DA_MUDANCA}(?:complemento|apto|apartamento|bloco|numero\s+d[ao]\s+(?:casa|apartamento"
    r"|apto|predio|residencia|rua))\b"
    r"|\bcomplemento\s+d[eo]\s+endereco\b"
    # "Posso receber na casa da minha mãe depois de comprar?"
    r"|\b(?:receber|entregar|enviar|mandar)\s+(?:\w+\s+){0,4}?(?:casa|endereco|trabalho|local"
    r"|outr[ao])\b[^.!?]{0,30}\b(?:depois|apos)\s+d[ae]\s+(?:comprar|pagar|compra|pagamento)\b"
    # "Se eu errar o endereço vocês arrumam?", "coloquei errado o endereço". O "erro no CEP" do site
    # e o "produto errado no meu endereço" não são o endereço errado.
    r"|\b(?:errei|errar|erramos|errou|erraram|errando)\s+(?:\w+\s+){0,2}?(?:endereco|cep)\b"
    r"|\berrad[oa]\s+(?:o|a|meu|minha)\s+(?:endereco|cep)\b"
)
# O que parece o pedido e não é: quem nega o querer ("não quero mudar o endereço, quanto tempo
# leva?", "não mudei o endereço"), a loja que mudou ("vocês mudaram de endereço?") e o endereço de
# devolver. Sai da conta só o trecho: "não quero mudar o CEP, quero corrigir a rua" continua pedido.
# "Rua tal, quadra 13, lote 7": o endereço novo na mensagem, depois da compra. Na pergunta pública,
# "envia para a rua tal, CEP tal?" é a cobertura.
_ENDERECO_ESCRITO = re.compile(
    r"\b(?:rua|avenida|av|travessa|alameda|rodovia)\s+\w+[^.!?]{0,60}?\b(?:quadra|lote|cep"
    r"|referencia)\b"
)
_NAO_E_O_PEDIDO = re.compile(
    r"\bnao\s+(?:quero|queria|preciso|precisa|pretendo|vou|tenho\s+interesse\s+em|e\s+para|e\s+pra"
    rf"|conseguiu|conseguiram)\s+(?:\w+\s+)?(?:{_MUDAR_NA_FALA}|acrescent\w*|inclu\w*|adicion\w*"
    rf"|coloc\w*)\s+{_VAO_DA_MUDANCA}(?:{_LUGAR_NA_FALA}|apto|apartamento|bloco)\b"
    rf"|\bnao\s+(?:mudei|alterei|troquei|corrigi|errei)\s+{_VAO_DA_MUDANCA}{_LUGAR_NA_FALA}\b"
    r"|\b(?:voces|vcs|voce|vc|loja)\s+(?:mudaram|mudou)\s+de\s+endereco\b"
    r"|\b(?:estarei|vou\s+estar)\s+em\s+outro\s+endereco\b"
    r"|\b(?:outro\s+)?endereco\s+(?:(?:\w+\s+){0,2}?(?:para|pra|de)\s+)?devol\w*"
)
# O frete que muda com o CEP ("se eu trocar de CEP o frete muda?") e o rastreio que acusa o endereço
# ("apareceu endereço incorreto no rastreio") são outra pergunta, e o modelo responde.
_OUTRA_PERGUNTA_COM_O_CEP = re.compile(
    r"\b(?:se|mudando|trocando|alterando)\b[^.!?,]{0,40}?\b(?:endereco|cep)\b[^.!?,]{0,30}?"
    r"\b(?:frete|prazo|valor)\b"
    r"|\b(?:frete|prazo|valor)\b[^.!?,]{0,20}?\bse\b[^.!?,]{0,30}?\b(?:endereco|cep)\b"
    r"|\b(?:apareceu|aparece|consta|mostra|diz|dizendo|informa)\b[^.!?]{0,30}\bendereco\s+"
    r"(?:errad|incorret|incomplet)\w*"
)
_ENDERECO_DA_NOTA = re.compile(r"\bendereco\s+(?:d|n)[ao]\s+(?:nota|nf|nfe|danfe)\b")


def _entrega_errada_no_ml(plano: str) -> bool:
    """O gatilho 11 no ML: a entrega feita, ou a caminho, no lugar errado? PURA."""
    return bool(
        (_ENTREGA_ERRADA.search(plano) and _ENTREGA_JA_FEITA.search(plano))
        or _ENTREGA_NO_LUGAR_ERRADO.search(plano)
        or _ENTREGA_FEITA_NO_LUGAR_ERRADO.search(plano)
        or (_A_CAMINHO_DO_LUGAR_ERRADO.search(plano) and not _PEDE_PARA_MUDAR.search(plano))
    )


def entrega_relatada(plano: str) -> bool:
    """O turno conta uma entrega feita, a caminho do lugar errado, ou que falhou? PURA. Só o ML usa:
    não é o pedido de mudança da regra do endereço, e a frase fixa não responde."""
    return bool(
        _ENTREGA_JA_FEITA.search(plano)
        or _ENTREGA_FEITA_NO_LUGAR_ERRADO.search(plano)
        or (_A_CAMINHO_DO_LUGAR_ERRADO.search(plano) and not _PEDE_PARA_MUDAR.search(plano))
        or (_ENTREGA_QUE_FALHOU.search(plano) and not _MUDANCA_DO_ENDERECO_NA_FALA.search(plano))
    )


def _falas_do_turno(recentes: Sequence[Any], gatilho: Any | None) -> str:
    """O plano do turno com cada fala uma vez e separadas: o de `_planos_do_turno` repete a fala, e
    a regra lê "endereço para devolver QUERO TROCAR" entre o fim dela e o começo da cópia."""
    rajada, textos, _plano_turno = _planos_do_turno(list(recentes), gatilho)
    return _plano([". ".join(dict.fromkeys([*(m.texto or "" for m in rajada), *textos]))])


def entrega_relatada_no_turno(recentes: Sequence[Any], gatilho: Any | None) -> bool:
    """`entrega_relatada` nas falas do turno. PURA."""
    return entrega_relatada(_falas_do_turno(recentes, gatilho))


def pede_alterar_endereco(
    recentes: Sequence[Any], gatilho: Any | None, *, canal: str | None = None
) -> bool:
    """O turno pede mudar o endereço ou o destinatário? PURA. Só o ML usa.

    O "4" do menu, a mudança com todas as letras e, depois da compra, o que os gatilhos 8 e 11 leem
    como outro lugar. Na pergunta pública não há compra: "envia para outra cidade?" e "entrega no
    meu trabalho?" são a cobertura. A entrega relatada não é pedido, e o "4" que veio com outra
    opção do menu também não diz nada sozinho."""
    recentes = list(recentes)
    plano = _falas_do_turno(recentes, gatilho)
    if ia.assuntos_sensiveis_do_menu(recentes, gatilho) == ["endereco"]:
        return True
    if entrega_relatada(plano) or _ENDERECO_DA_NOTA.search(plano):
        return False
    if _OUTRA_PERGUNTA_COM_O_CEP.search(plano):
        return False
    plano = _NAO_E_O_PEDIDO.sub(" ", plano)
    if _MUDANCA_DO_ENDERECO_NA_FALA.search(plano):
        return True
    if canal == constantes.CANAL_PERGUNTA:
        return False
    return bool(
        _ENDERECO_ESCRITO.search(plano)
        or _PEDE_ENDERECO.search(plano)
        or _DESTINATARIO.search(plano)
        or _ENTREGA_ERRADA.search(plano)
    )


def gatilhos_de_outro_pedido(
    ctx_pedido: Mapping[str, Any],
    postado: str | None,
    recentes: Sequence[Any],
    gatilho: Any | None,
    *,
    plataforma: str | None = None,
) -> list[GatilhoPessoa]:
    """Os gatilhos de ESTADO de um pedido que o agente leu por ferramenta. PURA.

    O `ver_pedido`/`ver_garantia`/`sugerir_troca` de OUTRO pedido do comprador
    mostra situação, reclamação e postagem que a régua do pacote (o pedido da
    conversa) não vê: 1 (Ag. cancelamento), 3 (reclamação aberta), 4 (a
    avaliação baixa pendente dele) e, com as pistas do turno, 7 e 8 (pelo
    `postado` DAQUELE pedido) e 11 (o "não recebi" com a logística DELE;
    revisão 2 de 20/10/2026). Devolução/chamado em andamento é da checagem
    (`checagens.conferir_andamento`).
    """
    ctx_pedido = ctx_pedido if isinstance(ctx_pedido, Mapping) else {}
    pedido = ctx_pedido.get("pedido") if isinstance(ctx_pedido.get("pedido"), Mapping) else None
    recentes = list(recentes)
    _rajada, _textos, plano = _planos_do_turno(recentes, gatilho)
    pistas = set(ia.pistas_de_categoria(plano)) | _pistas_do_agente(plano)
    menu = set(ia.assuntos_sensiveis_do_menu(recentes, gatilho))
    saida: list[GatilhoPessoa] = []
    if ia.em_aguardando_cancelamento(dict(pedido) if pedido else None):
        bloco = (pedido or {}).get("ag_cancelamento")
        codigo = bloco.get("codigo") if isinstance(bloco, Mapping) else None
        saida.append(_gatilho(constantes.ACAO_AG_CANCELAMENTO, _MOTIVO_AG_CANCELAMENTO.get(codigo)))
    if ia._reclamacoes_abertas(dict(ctx_pedido)):
        saida.append(_gatilho(constantes.ACAO_RECLAMACAO_ABERTA))
    if any(
        n <= constantes.NOTA_BAIXA_AVALIACAO for n in ia._avaliacoes_pendentes(dict(ctx_pedido))
    ):
        saida.append(_gatilho(constantes.ACAO_AVALIACAO_BAIXA))
    if pedido and (postado == POSTADO_NAO or postado is None):
        detalhe = None if postado == POSTADO_NAO else DETALHE_POSTAGEM_DESCONHECIDA
        if "cancelamento" in menu or _pede_cancelar(pistas, plano, plataforma):
            saida.append(_gatilho(constantes.ACAO_SEGURAR_ENVIO, detalhe))
        if _loja_altera_endereco(plataforma) and (
            "endereco" in pistas or "endereco" in menu or _DESTINATARIO.search(plano)
        ):
            saida.append(_gatilho(constantes.ACAO_ALTERAR_ENDERECO, detalhe))
    if pedido and _NAO_RECEBEU.search(plano) and pedido_entregue(ctx_pedido):
        saida.append(_gatilho(constantes.ACAO_ABRIR_CHAMADO, DETALHE_NAO_RECEBEU))
    return saida


async def uf_restrita(session: AsyncSession, conversa: Any, ctx_pedido: Mapping[str, Any]) -> bool:
    """O pedido da conversa vai para UF com restrição? (fontes §3: pós-venda = pessoa).

    As UFs dos anúncios do pedido (`restricao_envio.restricao_do_anuncio`) e
    as regras da loja e da Apple na Shopee (`pedido_para_uf_restrita`). Só
    True/False — a UF nunca sai daqui.
    """
    from app.services.atendimento import ficha as ficha_svc
    from app.services.atendimento import restricao_envio

    pedido = ctx_pedido.get("pedido") if isinstance(ctx_pedido, Mapping) else None
    numero = (pedido or {}).get("numero") if isinstance(pedido, Mapping) else None
    if not numero:
        return False
    plataforma = ficha_svc.plataforma_do_catalogo(getattr(conversa, "plataforma", None))
    ufs: set[str] = set()
    if plataforma is not None:
        dados = getattr(conversa, "dados", None)
        retrato = dados.get("pedido_mkt") if isinstance(dados, dict) else None
        itens = retrato.get("itens") if isinstance(retrato, dict) else None
        anuncios = list(
            dict.fromkeys(
                str(i)
                for i in [
                    *(it.get("item_id") for it in itens or [] if isinstance(it, dict)),
                    getattr(conversa, "anuncio_id", None),
                ]
                if i
            )
        )[:3]
        for item in anuncios:
            restricao = await restricao_envio.restricao_do_anuncio(
                session, plataforma, getattr(conversa, "integration_id", None), item, None
            )
            ufs.update((restricao or {}).get("ufs") or [])
    return await restricao_envio.pedido_para_uf_restrita(
        session, numero=str(numero), ufs_do_anuncio=sorted(ufs)
    )


async def gatilhos_de_codigo(
    session: AsyncSession,
    conversa: Any,
    gatilho: Any,
    base: BaseDoGerar,
    ctx: ContextoAgente,
    *,
    postado: str | None,
) -> list[GatilhoPessoa]:
    """`gatilhos` com o que vem do banco (as chaves ativas por `fatos_loja.chaves_ativas`).

    Também grava `ctx.acoes_codigo` (os códigos, na ordem da régua). Só lê.
    Falha de leitura nunca derruba o agente: sem as chaves, nenhuma recusa
    padrão vale (o lado seguro: pessoa); sem a restrição, segue sem ela.
    """
    from app.services.atendimento.agente import fatos_loja

    chaves: frozenset[str] = frozenset()
    if not ctx.sem_fatos:
        try:
            async with session.begin_nested():
                chaves = await fatos_loja.chaves_ativas(
                    session,
                    CHAVES_QUE_TROCAM_GATILHO,
                    plataforma=conversa.plataforma,
                    integration_id=getattr(conversa, "integration_id", None),
                    agora=ctx.agora(),
                )
        except Exception as exc:  # noqa: BLE001 — sem as chaves: o lado seguro
            logger.warning(
                "atendimento_agente_chaves_falhou",
                conversa_id=str(ctx.conversa_id),
                erro=type(exc).__name__,
            )
            chaves = frozenset()
    restrita = False
    try:
        async with session.begin_nested():
            restrita = await uf_restrita(session, conversa, base.ctx)
    except Exception as exc:  # noqa: BLE001 — a restrição é a mais; nunca derruba
        logger.warning(
            "atendimento_agente_uf_falhou",
            conversa_id=str(ctx.conversa_id),
            erro=type(exc).__name__,
        )
    lista = gatilhos(
        conversa,
        base.recentes,
        base.ctx,
        gatilho=gatilho,
        postado=postado,
        chaves_ativas=chaves,
        sinais=base.sinais,
        sinais_do_cliente=base.sinais_do_cliente,
        uf_restrita=restrita,
        # Item 22 (22/10/2026): o relógio da entrega atrasada — o `as_of` no replay.
        agora=ctx.agora(),
    )
    ctx.acoes_codigo = agente_ctx.ordenar_acoes([g.codigo for g in lista])
    # Item 32 (22/10/2026, 3c): a marca da devolução de rotina (o envio sozinho e as
    # checagens do andamento a leem).
    ctx.devolucao_de_rotina = rotina_do_turno(
        conversa, base.ctx, base.recentes, gatilho, base.sinais_do_cliente
    )
    # D1 (decisão do dono, 23/10/2026): o "responde e marca" — a devolução/reclamação
    # aberta na plataforma com o turno só informativo: a resposta pode sair e a ação
    # `reclamacao_aberta` fica para depois do envio (`ContextoAgente.acoes_pos_envio`).
    ctx.responde_e_marca = responde_e_marca_do_turno(
        conversa,
        base.ctx,
        base.recentes,
        gatilho,
        base.sinais_do_cliente,
        acoes=ctx.acoes_codigo,
        agora=ctx.agora(),
    )
    # Item 10 (03/11/2026): o Abrir chamado (entrega) e o Ag. cancelamento que viram
    # etiqueta neste turno (`ContextoAgente.acoes_pos_envio`).
    ctx.etiquetas_pos_envio = etiquetas_do_turno(conversa, base.ctx, base.recentes, gatilho, lista)
    ctx.pistas_orientacao = pistas_de_orientacao(base.recentes, gatilho)
    ctx.pistas_turno = pistas_do_turno(
        base.recentes, gatilho, com_pedido=bool((base.ctx or {}).get("pedido"))
    )
    return lista


# ── O atacado no Mercado Livre (decisão do dono, 05/11/2026) ───────────────
#
# Pedido de preço melhor por uma quantidade: a resposta da equipe é fixa
# (`constantes.FRASE_ATACADO_ML`, 070f1828, 378b1cd9, 8f27c582) e sai sem modelo nem verificador
# (como o recibo da evidência). A quantidade acima do estoque (d75b1521: 60 com 3 no estoque) ou
# o estoque que não se determina vão para pessoa. O varejo sem quantidade segue como hoje.
#
# O recorte é o menor que os dados sustentam, até o dono decidir: o 20% só apareceu em mala e
# frasqueira, nas lojas Marquezini e KFA, a partir de 15 unidades. Em celular a equipe respondeu
# "esse é o melhor preço" (jlas2, kfa Doogee): lá nada muda. A resposta é pública e sem volta.
ATACADO_RESPONDE = "responde"
ATACADO_PESSOA = "pessoa"
ATACADO_LOJAS = frozenset({"marquezini", "kfa"})
ATACADO_QTD_MIN = 15
# Cada pergunta do ML é uma conversa nova: o "informe o modelo" que o comprador responde chegaria
# ao modelo sem contexto, e o anúncio de atacado quem cria é a equipe.
ATACADO_SEGUIMENTO = timedelta(days=7)
MOTIVO_ATACADO_SEGUIMENTO = (
    "o comprador recebeu a resposta do atacado nos últimos 7 dias e voltou: é com a pessoa"
)
MOTIVO_ATACADO_POS_VENDA = (
    "pediu {qtd} unidades no pós-venda: o estoque não se determina sem o anúncio"
)
MOTIVO_ATACADO_SEM_ESTOQUE = "pediu {qtd} unidades e o estoque do anúncio não se determina"
MOTIVO_ATACADO_ACIMA = "pediu {qtd} unidades, acima do estoque do anúncio"
MOTIVO_ATACADO_VARIACAO = "pediu {qtd} unidades de uma variação: o estoque dela não se determina"
MOTIVO_ATACADO_CITA = "pediu {qtd} unidades citando o anúncio ou o desconto: a frase não responde"

_UNIDADE_DO_ATACADO = (
    r"(?:un|und|unds|unid|unids|unidades?|pecas?|pcs?|malas?|frasqueiras?|itens|delas|deles"
    r"|(?:dessas?|desses?|destas?|destes?)(?:\s+(?:malas?|frasqueiras?|unidades?|pecas?|itens))?)"
)
# A frase é pública, sem modelo e sem volta, e o pedido real é curto ("consegue um valor melhor pra
# 20UN?", "Quero um orçamento para 60 delas"): a fala INTEIRA tem de caber nesta gramática. O que
# sobrar é outra coisa, e listas do que não pode ("esse preço vale para 20 unidades?", "20 unidades
# de rodinha", "aceita cartão?", "faço 150 cada") nunca fecham. A quantidade só vale com a unidade
# escrita: sem ela o número é da mala ("quero 24"), do desconto ou de outra coisa.
_LOTE_DO_ATACADO = re.compile(
    r"(?<![\d.,%])(?:(?P<faixa>\d{1,5})\s+(?:ou|a)\s+|(?P<mais>\d{1,5})\s+e\s+)?"
    r"(?P<n>\d{1,3}(?:\.\d{3})+|\d{1,5})\s*"
    rf"(?P<mil>mil\s+)?(?:(?P<duzia>duzias?)|(?P<unidade>{_UNIDADE_DO_ATACADO}))\b"
)
_MARCA_DO_LOTE = "§"
# O que liga o pedido ao lote: "para 20", "acima de 20", "umas 20", "as 20".
_ANTES_DO_LOTE = re.compile(
    r"(?:\b(?:para|pra|por|de|das|dos|em|nas|nos|acima\s+de|a\s+partir\s+de|mais\s+de|cerca\s+de"
    rf"|umas?|uns|as|os|ate|entre)\s+|\bp/\s*)+(?={_MARCA_DO_LOTE})"
)
_NOME_DO_PRECO = r"(?:valor|preco|desconto|orcamento|cotacao)"
_DO_PRECO = r"(?:\s+(?:melhor|especial|unitario|diferenciado))?"
_FICA_OU_SAI = r"(?:fica|ficam|ficaria|ficariam|sai|saem|sairia|sairiam|saira)"
_PEDE_O_PRECO = re.compile(
    # "qual o melhor preço", "qual seria o valor"
    rf"\bqual\s+(?:e\s+|seria\s+|fica\s+)?(?:o\s+|seu\s+)?(?:melhor\s+)?{_NOME_DO_PRECO}{_DO_PRECO}\b"
    # "quanto fica", "quanto custariam", "por quanto sai", "fica quanto", "sai por quanto". O que já
    # "ficou" ou "saiu" é a compra passada.
    rf"|\b(?:por\s+)?quanto\s+(?:{_FICA_OU_SAI}|custa\w*|seria\w*|faz\w*|e|sao|de\s+desconto)\b"
    rf"|\b(?:{_FICA_OU_SAI}|custa\w*)\s+(?:por\s+)?quanto\b"
    # "consegue um valor melhor", "consegue melhorar o preço", "tem desconto", "faz preço", "quero
    # um orçamento", "me passa o valor"
    r"|\b(?:(?:voce|vc|voces|vcs)\s+)?(?:conseg\w+|consigo|tem\s+como|teria\s+como|da\s+para|da\s+pra"
    r"|pode\w*|tem|teria|ha|existe|faz|faca|fazem|da|dao|daria|dariam|me\s+passa|me\s+passe|passa"
    r"|passe|me\s+manda"
    r"|me\s+mande|manda|mande|me\s+informa|me\s+informe|informa|informe|quero|queria"
    r"|gostaria\s+de|gostaria|preciso\s+de|precisava\s+de)\s+(?:me\s+)?"
    r"(?:fazer\s+|dar\s+|passar\s+|melhorar\s+|saber\s+)?(?:algum\s+|alguma\s+|um\s+|uma\s+|o\s+|a\s+|seu\s+)?"
    rf"(?:melhor\s+)?{_NOME_DO_PRECO}{_DO_PRECO}\b"
    r"|\bcom\s+(?:um\s+)?desconto\b"
    rf"|\bmelhor\w*\s+(?:o\s+|esse\s+|seu\s+)?{_NOME_DO_PRECO}\b"
    # O nome sozinho: "valor para 30 malas", "preço p/ 30 unidades".
    rf"|\b{_NOME_DO_PRECO}{_DO_PRECO}\b"
    r"|\b(?:(?:fica|sai|faz)\s+)?(?:mais\s+barato|em\s+conta)\b"
    r"|\b(?:vend\w+\s+)?(?:(?:no|de|por|em|para|pra)\s+)?atacado\b"
)
_PEDE_O_LOTE = re.compile(
    r"\b(?:(?:para|pra)\s+)?(?:(?:se\s+)?(?:eu\s+)?(?:quero|queria|gostaria\s+de|pretendo|vou|desejo"
    r"|tenho\s+interesse\s+em|interesse\s+em|estou\s+querendo|to\s+querendo)\s+)?"
    r"(?:comprar|comprando|levar|levando|pegar|pegando|encomendar|pedir)\b"
    r"|\bse\s+(?:eu\s+)?(?:comprar|levar|pegar)\b"
    r"|\b(?:tenho\s+)?interesse(?:\s+em)?\b"
    r"|\b(?:(?:estou|to|tou|estamos)\s+)?(?:precisando|querendo)(?:\s+de)?\b"
    r"|\b(?:eu\s+)?(?:quero\s+fazer\s+|gostaria\s+de\s+fazer\s+|queria\s+fazer\s+)?"
    rf"(?:(?:um|uma|na|em)\s+)?(?:pedido|encomenda|compra)(?:\s+de\b|(?=\s+{_MARCA_DO_LOTE}))"
    r"|\b(?:eu\s+)?(?:compro|levo|pego|quero|queria|gostaria\s+de|gostaria|preciso\s+de|preciso"
    r"|precisava(?:\s+de)?)\b"
)
# Quem se apresenta não pergunta outra coisa ("Sou lojista", "tenho uma loja e preciso de 30
# malas").
_APRESENTA_O_LOTE = re.compile(
    r"\bsou\s+(?:lojista|revendedor[a]?|comerciante|atacadista)\b|\btenho\s+(?:uma\s+)?loja\b"
    r"|\bgostei\s+d[aoe]\s+(?:mala|frasqueira|produto|modelo)\b|\b(?:para|pra)\s+revend\w+\b"
)
# "20 unidades DESSE MODELO" aponta para o próprio anúncio; não nomeia uma variação.
_APONTA_O_ANUNCIO = re.compile(
    rf"(?<={_MARCA_DO_LOTE})\s+(?:(?:dess[ae]s?|dest[ae]s?|ness[ae]s?|nest[ae]s?)(?:\s+(?:modelo"
    r"|tamanho|mala|frasqueira|produto|item|anuncio))?|d[ao]\s+(?:mala|frasqueira|produto|anuncio)"
    r"|iguais|d[ao]\s+mesm[ao](?:\s+(?:modelo|mala|frasqueira|produto|item|anuncio))?)\b|\s+aqui\b"
)
# "É preço para 20 malas?" duvida do preço; o texto plano tira o acento e o "é" vira o "e" que liga.
_DUVIDA_DO_PRECO = re.compile(
    rf"(?:^|[.!?,;]\s*)(?:e|eh)\s+(?:(?:esse|este|o)\s+)?(?:{_NOME_DO_PRECO}|atacado)\b"
)
# O link e o percentual ficam de fora da conta: quem os cita vai para a pessoa logo adiante.
_CITACAO_NA_FALA = re.compile(
    r"https?://\S+|(?:\b(?:os|o|de)\s+)?\d+\s*%(?:\s+(?:de\s+desconto|off))?"
)
_SEPARA_A_FALA = re.compile(r"[,.;:!?()/-]+")
# O "e" entre o que a gramática conhece: "gostei da mala E quero", "20 unidades E qual o valor".
_LIGA_A_FALA = re.compile(
    rf"\be\s+(?=\|)|(?<={_MARCA_DO_LOTE})\s+(?:e|ou|mais)\s+(?={_MARCA_DO_LOTE})"
)
# As palavras coladas ao lote nomeiam a variação ("20 malas tiffany", "20 unidades da G", "20 malas
# de 24"): a regra manda para pessoa. Com estas no meio, é outra coisa, e vai ao modelo.
_COLADO_AO_LOTE = re.compile(
    rf"{_MARCA_DO_LOTE}((?:\s+(?![|{_MARCA_DO_LOTE}])\S+){{1,3}})"
    rf"(?=\s*(?:\||{_MARCA_DO_LOTE}|e\s|ou\s|$))"
)
_NAO_E_VARIACAO = re.compile(
    r"\b(?:com|c|sem|s|para|pra|por|em|a|ao|que|nao|nem|mas|so|cada|agora|hoje|amanha)\b"
)
# O nome da variação em outro lugar da fala ("Preta, 20 unidades, qual o valor?").
_VARIACAO_NA_FALA = re.compile(
    r"\b(?:modelo|tamanho|polegadas?|pol)\b|\b(?:malas?|frasqueiras?|unidades?)\s+[pmg]\b|\b[mp]\d\b"
    r"|\b(?:pret[ao]s?|branc[ao]s?|azul|azuis|rosas?|rox[ao]s?|vermelh[ao]s?|verdes?|amarel[ao]s?"
    r"|cinzas?|beges?|marrom|marrons|laranjas?|violetas?|vinhos?|bordos?|dourad[ao]s?|pratas?"
    r"|pratead[ao]s?|grafites?|lilas|cremes?|nudes?|coral|corais|champ[ae]\w*|tiffany|mostarda"
    r"|rose|caqui)\b"
)
# O cumprimento e o agradecimento não são outra dúvida ("Oi, tudo bem? Consegue um valor melhor pra
# 20UN? Obrigado").
_CORTESIA_DO_ATACADO = re.compile(
    r"\b(?:oi+|ola|opa|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+(?:bem|bom|certo)|td\s+(?:bem|bom)"
    r"|como\s+vai|obrigad[oa]s?|agradec\w*|valeu|por\s+favor|pfv?|pfvr|por\s+gentileza|gentileza"
    r"|grat[oa]|aguardo|desde\s+ja|atenciosamente|amig[oa]|senhor|senhora)\b"
)
_MAX_CHARS_DO_ATACADO = 160
# O título que COMEÇA em mala ou frasqueira, com ou sem "kit"/"conjunto"/"jogo" na frente. Citar a
# mala não basta: "Necessaire ... Organizador Mala Viagem", "Par De Rodinhas ... Mala De Viagem",
# "Chaveiro ... Para Mala" e "Capa Para Mala" são acessórios (títulos reais de KFA e Marquezini).
_TITULO_DE_MALA = re.compile(
    r"^\W*(?:(?:kit|conjunto|jogo)\s+(?:(?:jogo|de|viagem|\d+)\s+){0,3})?(?:malas?|frasqueiras?)\b"
)
# A volta depois da frase cita o modelo, o anúncio ou os 20% (74cdf2be, a8d172cf, e92cc16f: "queria
# os 20% de desconto para 20 UN no atacado <link>"): quem cria o anúncio de atacado é a equipe.
_CITA_O_ANUNCIO_OU_O_DESCONTO = re.compile(r"https?://|\blink\b|\d\s*%")
_FALA_DO_MODELO = re.compile(
    rf"\bmodelos?\b|\batacado\b|\banuncio\b|{_CITA_O_ANUNCIO_OU_O_DESCONTO.pattern}"
)


def _total_do_grupo(partes: list[int]) -> int:
    """A soma dos lotes ligados, ou o total que eles detalham ("10 unidades, 5 malas e 5
    frasqueiras" são 10, nos dois sentidos). PURA."""
    if len(partes) >= 3 and partes[0] == sum(partes[1:]):
        return partes[0]
    if len(partes) >= 3 and partes[-1] == sum(partes[:-1]):
        return partes[-1]
    return sum(partes)


def _pedido_de_atacado(plano: str) -> tuple[int, bool] | None:
    """(a quantidade, nomeou uma variação?) da fala que cabe na gramática do pedido (ver acima), ou
    None. PURA. Os lotes ligados somam ("40 malas e 40 frasqueiras", "40 e 40 malas", "40 malas. 40
    frasqueiras"), a menos que detalhem o total; na faixa, com "ou" e o mesmo lote em outra frase,
    vale o maior. "Mil" e dúzia contam."""
    if not plano or len(plano) > _MAX_CHARS_DO_ATACADO:
        return None
    fala = _CORTESIA_DO_ATACADO.sub(" ", _CITACAO_NA_FALA.sub(" ", plano))
    if _DUVIDA_DO_PRECO.search(fala.strip()):
        return None
    lotes: list[list[int]] = []
    unidades: set[str] = set()
    pedacos: list[str] = []
    ultimo = 0
    for m in _LOTE_DO_ATACADO.finditer(fala):
        n = int(m.group("n").replace(".", ""))
        n *= (1000 if m.group("mil") else 1) * (12 if m.group("duzia") else 1)
        n = max(n, int(m.group("faixa") or 0))
        entre = fala[ultimo : m.start()]
        partes = [n]
        if m.group("mais"):
            na_faixa = re.search(r"\bentre\s+$", fala[: m.start()])
            partes = [max(n, int(m.group("mais")))] if na_faixa else [int(m.group("mais")), n]
        unidade = (m.group("unidade") or "duzia").rstrip("s")
        ligado = re.search(r"(?:\b(?:e|mais)\s+|,\s*)$", entre) or not entre.strip()
        # Outra unidade soma, mesmo em outra frase ("40 malas. 40 frasqueiras"); o "ou" escolhe.
        if lotes and (ligado or unidade not in unidades) and not re.search(r"\bou\s+$", entre):
            lotes[-1] += partes
        else:
            lotes.append(partes)
        unidades.add(unidade)
        pedacos += [entre, f" {_MARCA_DO_LOTE} "]
        ultimo = m.end()
    if not lotes:
        return None
    resto = "".join([*pedacos, fala[ultimo:]])
    if not _PEDE_O_PRECO.search(resto):
        return None
    resto = _APONTA_O_ANUNCIO.sub(" ", _ANTES_DO_LOTE.sub("", resto))
    for parte in (_PEDE_O_PRECO, _PEDE_O_LOTE, _APRESENTA_O_LOTE, _SEPARA_A_FALA):
        resto = parte.sub(" | ", resto)
    resto = " ".join(_LIGA_A_FALA.sub(" ", resto).split())
    variacao = False
    for colado in _COLADO_AO_LOTE.findall(resto):
        if _NAO_E_VARIACAO.search(colado):
            return None
        variacao = True
    solto = _COLADO_AO_LOTE.sub(_MARCA_DO_LOTE, resto)
    solto = solto.replace(_MARCA_DO_LOTE, " ").replace("|", " ")
    if solto.split():
        if not _VARIACAO_NA_FALA.search(solto):
            return None
        variacao = True
    return max(_total_do_grupo(partes) for partes in lotes), variacao


def quantidade_de_atacado(plano: str) -> int | None:
    """A quantidade de um pedido de preço por quantidade, ou None. PURA. `plano` é o turno sem
    acento."""
    pedido = _pedido_de_atacado(plano)
    return pedido[0] if pedido else None


def anuncio_de_mala(titulo: str | None) -> bool:
    """O anúncio é de mala ou frasqueira, pelo título? PURA."""
    return bool(_TITULO_DE_MALA.search(_plano_de(titulo)))


def estoque_cobre(vinculos: Sequence[Any], quantidade: int) -> bool | None:
    """O estoque do anúncio cobre a quantidade? None = não se determina. PURA.

    O `min` fecha o vínculo velho (o estoque do produto vem do webhook do Bling; nas lojas grandes
    só ~38% dos vínculos sincronizaram em 24 h) e o `max` é o anúncio com variações, para quem não
    disse qual quer (a fala que cita a variação não chega aqui). Qualquer vínculo sem estoque, sem
    sincronia ou com o anúncio parado: não se determina.
    """
    if not vinculos:
        return None
    estoques: list[int] = []
    for v in vinculos:
        if (
            v.estoque is None
            or v.estoque_produto is None
            or v.status != "ok"
            or v.anuncio_status != "active"
        ):
            return None
        estoques.append(min(v.estoque, v.estoque_produto))
    return max(estoques) >= quantidade


async def _atacado_ja_respondido(
    session: AsyncSession, conversa: Any, agora: datetime
) -> frozenset[str | None]:
    """Os anúncios em que o mesmo comprador, na mesma loja, recebeu a frase do atacado na janela
    (vazio = não recebeu). Só lê."""
    comprador = getattr(conversa, "comprador_id", None)
    if not comprador or getattr(conversa, "integration_id", None) is None:
        return frozenset()
    linhas = await session.scalars(
        select(AtendimentoConversa.anuncio_id)
        .join(AtendimentoMensagem, AtendimentoConversa.id == AtendimentoMensagem.conversa_id)
        .where(
            AtendimentoConversa.integration_id == conversa.integration_id,
            AtendimentoConversa.comprador_id == comprador,
            AtendimentoMensagem.autor == constantes.AUTOR_LOJA,
            AtendimentoMensagem.status != constantes.MSG_FALHOU,
            AtendimentoMensagem.texto == constantes.FRASE_ATACADO_ML,
            AtendimentoMensagem.enviada_em >= agora - ATACADO_SEGUIMENTO,
            AtendimentoMensagem.enviada_em <= agora,
        )
        .distinct()
    )
    return frozenset(linhas)


# A pergunta de verdade: "quero", "gostaria", "preciso" e "pode" são a volta mais natural ("Quero a
# M2 roxa"), e a `ia._PALAVRA_DE_PERGUNTA` as lê como pergunta.
_PERGUNTA_DE_VERDADE = re.compile(
    r"\b(?:qual|quais|quanto\w*|como|onde|quando|quem|por\s+que|porque|tem|teria|possui|existe|vem"
    r"|vai)\b"
)


def _responde_a_frase(plano: str) -> bool:
    """A fala parece a volta do "informe o modelo", e não outra pergunta? PURA. "É o modelo M2
    roxo" e "Quero a preta" sim; "qual a altura da mala?" e "obrigado" não."""
    if _FALA_DO_MODELO.search(plano):
        return True
    if "?" in plano or _PERGUNTA_DE_VERDADE.search(plano):
        return False
    return not ia.pistas_de_categoria(plano)


def _so_cortesia(plano: str) -> bool:
    return not re.sub(r"\W+", "", _CORTESIA_DO_ATACADO.sub(" ", plano))


async def _estoque_do_anuncio(session: AsyncSession, conversa: Any, quantidade: int) -> bool | None:
    """`estoque_cobre` com os vínculos vivos do anúncio da conversa. Falha de leitura: None."""
    from app.services.atendimento import variacoes

    if not conversa.anuncio_id:
        return None
    try:
        async with session.begin_nested():
            vinculos = await variacoes.vinculos_do_anuncio(
                session,
                IntegrationPlatform(conversa.plataforma),
                conversa.integration_id,
                conversa.anuncio_id,
            )
    except Exception as exc:  # noqa: BLE001 — sem a leitura, o estoque não se determina
        logger.warning(
            "atendimento_agente_atacado_estoque_falhou",
            conversa_id=str(conversa.id),
            erro=type(exc).__name__,
        )
        return None
    return estoque_cobre(vinculos, quantidade)


async def decisao_do_atacado(
    session: AsyncSession,
    conversa: Any,
    base: BaseDoGerar,
    gatilho: Any | None,
    *,
    agora: datetime | None = None,
) -> tuple[str, str] | None:
    """(`ATACADO_RESPONDE` ou `ATACADO_PESSOA`, o motivo interno), ou None = o caminho de sempre.

    Fora do recorte (ver acima) nada muda. Com outra ação de pessoa no turno também é o caminho de
    sempre: a mesma régua da Caixa Humano, com as chaves reais, para rascunho e triagem não
    divergirem. Só lê. `agora` = o relógio do replay.
    """
    from app.services.atendimento.agente import fatos_loja

    if conversa.plataforma != "ml" or conversa.canal not in (
        constantes.CANAL_PERGUNTA,
        constantes.CANAL_POS_VENDA,
    ):
        return None
    if " ".join(_plano_de(getattr(conversa, "conta", None)).split()) not in ATACADO_LOJAS:
        return None
    agora = agora or datetime.now(UTC)
    pergunta = conversa.canal == constantes.CANAL_PERGUNTA
    # Os textos do turno, uma vez cada: o plano de `_planos_do_turno` repete a fala.
    _rajada, textos, _plano_turno = _planos_do_turno(list(base.recentes), gatilho)
    plano = _plano_de(" ".join(dict.fromkeys(textos)))
    quantidade, nomeia_variacao = _pedido_de_atacado(plano) or (None, False)
    pedido_de_atacado = quantidade is not None and quantidade >= ATACADO_QTD_MIN
    if pergunta:
        try:
            async with session.begin_nested():
                respondidos = await _atacado_ja_respondido(session, conversa, agora)
        except Exception as exc:  # noqa: BLE001 — sem a leitura: o caminho de sempre
            logger.warning(
                "atendimento_agente_atacado_seguimento_falhou",
                conversa_id=str(conversa.id),
                erro=type(exc).__name__,
            )
            return None
        # A volta ao mesmo anúncio é da pessoa, seja o que for: o modelo não sabe da frase e poderia
        # negar em público o desconto que ela ofereceu. Em outro anúncio, o pedido novo ganha a
        # frase de novo (070f1828 e 378b1cd9: o mesmo comprador, dois anúncios), e outra pergunta
        # vai ao modelo. O agradecimento não precisa de ninguém.
        if (
            respondidos
            and not _so_cortesia(plano)
            and (
                conversa.anuncio_id in respondidos
                or (not pedido_de_atacado and _responde_a_frase(plano))
            )
        ):
            return ATACADO_PESSOA, MOTIVO_ATACADO_SEGUIMENTO
    if not pedido_de_atacado:
        return None
    if not pergunta:
        # A conversa do pós-venda não traz o anúncio (291 de 291 em produção).
        return ATACADO_PESSOA, MOTIVO_ATACADO_POS_VENDA.format(qtd=quantidade)
    if not anuncio_de_mala(conversa.anuncio_titulo):
        return None
    chaves: frozenset[str] = frozenset()
    try:
        async with session.begin_nested():
            chaves = await fatos_loja.chaves_ativas(
                session,
                CHAVES_QUE_TROCAM_GATILHO,
                plataforma=conversa.plataforma,
                integration_id=conversa.integration_id,
                agora=agora,
            )
    except Exception as exc:  # noqa: BLE001 — sem as chaves: o caminho de sempre
        logger.warning(
            "atendimento_agente_chaves_falhou",
            conversa_id=str(conversa.id),
            erro=type(exc).__name__,
        )
        return None
    if gatilhos(
        conversa,
        base.recentes,
        base.ctx,
        gatilho=gatilho,
        postado=None,
        chaves_ativas=chaves,
        sinais=base.sinais,
        sinais_do_cliente=base.sinais_do_cliente,
        agora=agora,
    ):
        return None
    if _CITA_O_ANUNCIO_OU_O_DESCONTO.search(plano):
        return ATACADO_PESSOA, MOTIVO_ATACADO_CITA.format(qtd=quantidade)
    if nomeia_variacao:
        return ATACADO_PESSOA, MOTIVO_ATACADO_VARIACAO.format(qtd=quantidade)
    cobre = await _estoque_do_anuncio(session, conversa, quantidade)
    if cobre is True:
        return ATACADO_RESPONDE, ""
    motivo = MOTIVO_ATACADO_ACIMA if cobre is False else MOTIVO_ATACADO_SEM_ESTOQUE
    return ATACADO_PESSOA, motivo.format(qtd=quantidade)


def juntar(do_codigo: Iterable[str], do_modelo: Iterable[str]) -> list[str]:
    """A união na ordem da régua: o código sempre entra, o modelo só acrescenta.

    É `contexto.ordenar_acoes(do_codigo, do_modelo)`.
    """
    return agente_ctx.ordenar_acoes(do_codigo, do_modelo)


def motivos(lista: Iterable[GatilhoPessoa]) -> list[str]:
    """As frases dos gatilhos para a coluna `motivo` (sem repetir, na ordem)."""
    return list(dict.fromkeys(g.motivo for g in lista if g.motivo))
