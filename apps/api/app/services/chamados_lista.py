"""Lista de Chamados — o que a M-819 (12/12/2026) soma em cada linha, em LOTE.

Base da tela Chamados nova (M-821) e da subaba Chamados dos Gerentes (M-823). Só
leitura: nada aqui grava nem fala com plataforma.

- `cliente`: o nome do destinatário do pedido no espelho (`bling_orders`), um por
  pedido (o pedido de 3 itens tem 3 linhas no espelho e 1 cliente).
- `mensagens_conversa`: quantas FALAS a conversa tem — a mesma regra que o painel
  usa para mostrar a conversa (`na_conversa`), mensagem a mensagem. Conta também
  as falas da loja copiadas do Atendimento como `historico` (M-822).
- `ultima_acao_quem`: quem fez a última ação da coluna Atualização
  (plataforma | robo | humano), pela mensagem da ação (`quem_da_acao`).
- `conta_nome` / `conta_arquivada`: o nome da conta como está em Cadastros › Contas
  (`store_info.account_name`), com a régua da M-760 (routers/conciliacao.py): 1º pela
  loja do pedido (plataforma + `bling_orders.loja` = `store_info.bling_store_id`),
  senão pela plataforma + nome sem o prefixo da plataforma ("ML Marquezini" =
  marquezini de ml, como erp_local/store_sales_filtros.py `_conta_names`). Conta
  ativa vence a arquivada; duas de nomes diferentes = não se adivinha.

São DUAS consultas por chamada da lista (bling_orders agrupado por número e a
store_info inteira), nenhuma por linha.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, ChamadoMensagem, StoreInfo
from app.services import chamados as svc

# ------------------------------------------------------------------ conversa

# A fala que não saiu não é conversa: na fila, saindo, falhou, cancelada pela
# lixeira ou segurada.
_STATUS_DA_CONVERSA = frozenset({"enviada", "registrada"})
# A tarefa "abrir à mão" (a plataforma não tem API para abrir o chamado) fica
# registrada como fala nossa com este erro: é recado para a equipe, não conversa.
_ERRO_FORA_DA_CONVERSA = "plataforma_sem_api"


def na_conversa(m: ChamadoMensagem) -> bool:
    """A mensagem é FALA da conversa com a plataforma/cliente? Nossa (`enviada`) ou
    deles (`recebida`), não escondida pela lixeira, que saiu ou foi registrada, e que
    não é a tarefa "abrir à mão". Análise, instrução e evento do sistema não são."""
    return (
        m.direcao in ("enviada", "recebida")
        and m.excluida_at is None
        and m.status in _STATUS_DA_CONVERSA
        and not (m.erro or "").strip().startswith(_ERRO_FORA_DA_CONVERSA)
    )


def falas_da_conversa(msgs: Iterable[ChamadoMensagem]) -> list[ChamadoMensagem]:
    """As falas da conversa, na ordem em que vieram (coluna Msgs e painel)."""
    return [m for m in msgs if na_conversa(m)]


# ------------------------------------------------------------------ quem agiu

QUEM_PLATAFORMA = "plataforma"
QUEM_ROBO = "robo"
QUEM_HUMANO = "humano"


def quem_da_acao(tipo: str | None, m: ChamadoMensagem | None) -> str | None:
    """Quem fez a ação de `svc.ultima_acao`: plataforma → plataforma; ia → robô;
    instrução → humano; fala nossa → humano quando tem `autor_id` (réplica de
    pessoa pela aba), senão robô (IA, réplica automática, robô de abertura)."""
    if tipo == "plataforma":
        return QUEM_PLATAFORMA
    if tipo == "ia":
        return QUEM_ROBO
    if tipo == "instrucao":
        return QUEM_HUMANO
    if tipo == "nos":
        return QUEM_HUMANO if (m is not None and m.autor_id is not None) else QUEM_ROBO
    return None


def quem_da_mensagem(m: ChamadoMensagem) -> str | None:
    """A mesma régua, mensagem a mensagem (painel da conversa): recebida →
    plataforma; nossa → humano com `autor_id`, senão robô; análise → robô;
    instrução de pessoa → humano. Evento do sistema e o lembrete automático → None."""
    if m.direcao == "recebida":
        return QUEM_PLATAFORMA
    if m.direcao == "enviada":
        return QUEM_HUMANO if m.autor_id is not None else QUEM_ROBO
    if m.tipo == "analise":
        return QUEM_ROBO
    if (
        m.tipo == "instrucao"
        and (m.autor_id is not None or (m.autor_nome or "").strip().lower() not in ("", "sistema"))
    ):
        return QUEM_HUMANO
    return None


def ultima_acao_quem(msgs: list[ChamadoMensagem]) -> str | None:
    acao, m = svc._ultima_acao_e_mensagem(msgs)
    return quem_da_acao(acao[1], m) if acao is not None else None


# ------------------------------------------------------------------ conta do cadastro

# Os nomes escritos na frente da conta que a régua reconhece — os mesmos de
# erp_local/store_sales_filtros.py (CONTA_ROTULOS + CONTA_PLATFORMS), sem espaço nem
# pontuação. Fixos de propósito (a régua de antes do cadastro de Plataforma, M-756).
_ROTULOS: dict[str, tuple[str, ...]] = {
    "aliexpress": ("aliexpress",),
    "amazon": ("amazon",),
    "carrefour": ("carrefour",),
    "magalu": ("magalu",),
    "ml": ("ml", "mercadolivre", "meli"),
    "netshoes": ("netshoes",),
    "shein": ("shein",),
    "shopee": ("shopee",),
    "temu": ("temu",),
    "tiktok": ("tiktok", "tiktokshop"),
}


def _chave(valor: object) -> str:
    return "".join(c for c in str(valor or "").casefold() if c.isalnum())


def chaves_do_nome(plataforma: str, nome: str | None) -> list[str]:
    """As chaves pelas quais um nome de conta responde: o nome inteiro (sem caixa,
    espaço nem pontuação) e, se começar pelo nome da plataforma, o resto ("ML Eron 2"
    = "eron2" do ml)."""
    inteiro = _chave(nome)
    chaves = [inteiro] if inteiro else []
    rotulos = (set(_ROTULOS.get(plataforma, ())) | {_chave(plataforma)}) - {""}
    for rotulo in sorted(rotulos, key=len, reverse=True):
        if inteiro.startswith(rotulo):
            resto = inteiro[len(rotulo) :]
            if resto and resto not in chaves:
                chaves.append(resto)
    return chaves


@dataclass
class _Achadas:
    ativas: set[str]
    arquivadas: set[str]


@dataclass
class Cadastro:
    """As contas do cadastro, indexadas por (plataforma, código da loja) e por
    (plataforma, chave do nome)."""

    por_loja: dict[tuple[str, str], _Achadas]
    por_nome: dict[tuple[str, str], _Achadas]


def _plataforma(valor: object, cadastro_plataformas) -> str:
    return svc.plataforma_canonica(str(valor or ""), cadastro_plataformas)


def montar_cadastro(contas: Iterable[tuple], cadastro_plataformas=()) -> Cadastro:
    """`contas`: (account_name, platform, bling_store_id, archived_at) de store_info."""
    por_loja: dict[tuple[str, str], _Achadas] = {}
    por_nome: dict[tuple[str, str], _Achadas] = {}
    for nome, plat, codigo, arquivada_em in contas:
        nome = (nome or "").strip()
        if not nome:
            continue
        p = _plataforma(plat, cadastro_plataformas)
        arquivada = arquivada_em is not None
        codigo = str(codigo or "").strip()
        if codigo:
            a = por_loja.setdefault((p, codigo), _Achadas(set(), set()))
            (a.arquivadas if arquivada else a.ativas).add(nome)
        for chave in chaves_do_nome(p, nome):
            a = por_nome.setdefault((p, chave), _Achadas(set(), set()))
            (a.arquivadas if arquivada else a.ativas).add(nome)
    return Cadastro(por_loja=por_loja, por_nome=por_nome)


_AMBIGUA = object()


def _unica(achadas: _Achadas | None):
    """(nome, arquivada) da conta achada; `_AMBIGUA` com duas de nomes diferentes;
    None sem nenhuma. A ativa vence a arquivada."""
    if achadas is None:
        return None
    for nomes, arquivada in ((achadas.ativas, False), (achadas.arquivadas, True)):
        if nomes:
            return (next(iter(nomes)), arquivada) if len(nomes) == 1 else _AMBIGUA
    return None


def conta_do_cadastro(
    cadastro: Cadastro,
    *,
    plataforma: str | None,
    conta: str | None,
    origem: str | None,
    loja: str | None,
    cadastro_plataformas=(),
) -> tuple[str | None, bool]:
    """(conta_nome, conta_arquivada) da linha.

    Conta vazia ou origem melhor_envio: a gravada, não arquivada. Achou pela loja
    do pedido ou pelo nome: o nome do cadastro (arquivada = só achou arquivada; a
    ativa vence a arquivada mesmo achada por outra chave do nome — "ML Hero"
    arquivada e "Hero" ativa: vale a "Hero"). Duas contas de nomes diferentes: a
    gravada, não arquivada (não se adivinha). Chamado sem plataforma: não dá para
    procurar — a gravada, não arquivada. Não achou: a gravada, arquivada (a conta não
    existe mais no cadastro)."""
    gravada = (conta or "").strip() or None
    if gravada is None or (origem or "") == "melhor_envio":
        return gravada, False
    p = _plataforma(plataforma, cadastro_plataformas)
    if not p:
        return gravada, False
    ambigua = False
    codigo = str(loja or "").strip()
    if codigo:
        achada = _unica(cadastro.por_loja.get((p, codigo)))
        if achada is _AMBIGUA:
            ambigua = True
        elif achada is not None:
            return achada
    chaves = chaves_do_nome(p, gravada)
    for arquivada in (False, True):
        for chave in chaves:
            achadas = cadastro.por_nome.get((p, chave))
            nomes = (achadas.arquivadas if arquivada else achadas.ativas) if achadas else set()
            if len(nomes) > 1:
                ambigua = True
            elif nomes:
                return next(iter(nomes)), arquivada
        if ambigua:
            break
    return gravada, not ambigua


# ------------------------------------------------------------------ lote


@dataclass
class DadosDaLista:
    clientes: dict[str, str]
    lojas: dict[str, str]
    cadastro: Cadastro
    cadastro_plataformas: list[tuple[str, str]]


def _cadastro_plataformas_em_memoria() -> list[tuple[str, str]]:
    """(código, nome) do cadastro de Plataformas da última leitura deste processo
    (ou a reserva) — sem consulta nova: a lista já lê o cadastro no começo."""
    from app.services.plataformas import codigos_das_plataformas, nome_da_plataforma

    return [(c, nome_da_plataforma(c)) for c in codigos_das_plataformas()]


async def dados_da_lista(session: AsyncSession, pedidos: Iterable[str | None]) -> DadosDaLista:
    """Cliente e loja de cada pedido (1 consulta, agrupada por número) e as contas
    do cadastro (1 consulta)."""
    numeros = sorted({(p or "").strip() for p in pedidos if (p or "").strip()})
    clientes: dict[str, str] = {}
    lojas: dict[str, str] = {}
    if numeros:
        for numero, cliente, loja in (
            await session.execute(
                select(
                    BlingOrder.numero,
                    func.max(func.nullif(func.trim(BlingOrder.nome_destinatario), "")),
                    func.max(BlingOrder.loja),
                )
                .where(BlingOrder.numero.in_(numeros))
                .group_by(BlingOrder.numero)
            )
        ).all():
            if not numero:
                continue
            if cliente:
                clientes[str(numero)] = cliente
            if (loja or "").strip():
                lojas[str(numero)] = str(loja).strip()
    contas = (
        await session.execute(
            select(
                StoreInfo.account_name,
                StoreInfo.platform,
                StoreInfo.bling_store_id,
                StoreInfo.archived_at,
            )
        )
    ).all()
    plataformas = _cadastro_plataformas_em_memoria()
    return DadosDaLista(
        clientes=clientes,
        lojas=lojas,
        cadastro=montar_cadastro(contas, plataformas),
        cadastro_plataformas=plataformas,
    )
