"""Local de saída do Flex: a cidade de onde o motoboy sai e o lote do estoque
de lá (Eduardo, 08/10/2026: "o motoboy vai sair de São Bernardo" e "não vai
ser pra sempre fixo em São Bernardo, eu quero poder alterar").

Uma linha só (`flex_local`), editada na aba Flex por um admin. Sem linha vale
São Bernardo do Campo / .sp. Quem usa:

  • o motor (services/flex_motor): o LOTE é o estoque que liga e desliga o
    Flex (o "saldo Flex") e a CIDADE é a trava de origem — só mexe na conta
    do ML cuja saída do Flex (a `origin.city.name` da assinatura) é nela;
  • o robô de prioridade (services/prioridade_estoque) e a detecção do pedido
    Flex (services/flex_envio): o pedido Flex vai para esse lote;
  • os textos da tela (services/flex_textos e a aba Flex).

O motor e os robôs são código síncrono no meio de uma rodada: o valor fica
num cache do processo, recarregado do banco por `carregar()` no começo de
cada rodada/pedido (no máximo a cada `_VALIDADE_S`). A API recarrega a cada
pedido do /api/flex e atualiza o cache na hora em que alguém salva; o worker
vê a troca na rodada seguinte.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.flex import FLEX_LOTES, FlexLocal

logger = structlog.get_logger()

PADRAO_CIDADE = "São Bernardo do Campo"
PADRAO_LOTE = "sp"
LOTES = FLEX_LOTES
_VALIDADE_S = 30.0
_TAMANHO_CIDADE = 100


@dataclass(frozen=True)
class LocalFlex:
    cidade: str = PADRAO_CIDADE
    lote: str = PADRAO_LOTE
    atualizado_em: datetime | None = None
    atualizado_por: UUID | None = None
    # A chave da tag por conta em "ativo" (M-370); None = todas as contas neste local.
    contas: TagsEmUso | None = field(default=None, compare=False)


@dataclass(frozen=True)
class TagDaConta(LocalFlex):
    """A tag de envio de uma conta (M-365), no lugar do local de saída: `lote` sem o ponto ("cd") e
    `cidade` a de Cadastros › Tag de envio ("" = sem). `sem_tag`: os códigos sem tag que são o
    próprio produto dela (b025.12 no .cd; services/flex_tag_conta). `sem_composicao`: destes,
    os kits de que não se sabe as peças: o estoque do kit segura o Flex já ligado, mas não liga."""

    sem_tag: frozenset[str] = frozenset()
    sem_composicao: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TagsEmUso:
    """A tag em uso de cada conta, pela integração (M-370, services/flex_tag_em_uso). Na conta fora
    de `contas` o robô não mexe; com `resto_no_local`, ela segue o local de saída."""

    contas: Mapping[UUID, TagDaConta] = field(default_factory=dict)
    resto_no_local: bool = False
    so_desligam: frozenset[UUID] = frozenset()  # nestas, nada é ligado
    liberadas: Mapping[UUID, datetime] = field(default_factory=dict)  # por um administrador
    entrou: Mapping[UUID, datetime] = field(default_factory=dict)  # quando a conta entrou em uso


_PADRAO = LocalFlex()
NAO_LIDAS = TagsEmUso()  # ainda não deu para ler nenhuma conta (comparado por identidade)
_cache: tuple[float, LocalFlex] | None = None
# O local de UMA rodada (motor, emergência, robô de prioridade): fixado no
# começo dela e usado até o fim — trocar o local no meio da rodada não pode
# misturar o lote velho com o novo (revisão de 08/10/2026).
_da_rodada: ContextVar[LocalFlex | None] = ContextVar("flex_local_da_rodada", default=None)


class LocalFlexInvalidoError(ValueError):
    def __init__(self, codigo: str, detalhe: str) -> None:
        super().__init__(detalhe)
        self.codigo = codigo
        self.detalhe = detalhe


def atual() -> LocalFlex:
    """O local da rodada em andamento (`fixar`); fora de rodada, o do cache do
    processo (o padrão se nunca carregou)."""
    fixo = _da_rodada.get()
    if fixo is not None:
        return fixo
    return _cache[1] if _cache is not None else _PADRAO


@contextmanager
def fixar(local: LocalFlex) -> Iterator[LocalFlex]:
    """A rodada inteira usa ESTE local (e as tarefas que ela criar)."""
    token = _da_rodada.set(local)
    try:
        yield local
    finally:
        _da_rodada.reset(token)


def trocar(local: LocalFlex) -> None:
    """Dentro de um `fixar`, que desfaz no fim: daqui em diante vale ESTE (o robô de prioridade, de
    um pedido para o outro, M-373)."""
    _da_rodada.set(local)


def cidade() -> str:
    return atual().cidade


def lote() -> str:
    return atual().lote


def da_conta(integracao: UUID) -> TagDaConta | None:
    """De onde sai o Flex da conta (M-370): a tag em uso dela. None = o local de saída, a resposta
    de sempre com a chave da tag por conta fora de "ativo". Todo o robô pergunta aqui."""
    em_uso = atual().contas
    return em_uso.contas.get(integracao) if em_uso else None


def sem_tag_em_uso(integracao: UUID) -> bool:
    """A chave está valendo e a conta não tem tag em uso: o robô não mexe nela (M-370)."""
    em_uso = atual().contas
    return em_uso is not None and not (em_uso.resto_no_local or integracao in em_uso.contas)


def pedido_por_conta() -> bool:
    """O pedido Flex novo é gravado com a tag em uso da conta dele (M-373)? Com a chave da tag por
    conta fora de "ativo", ou "ativo" valendo como "observar", não."""
    em_uso = atual().contas
    return em_uso is not None and not em_uso.resto_no_local


def dos_textos(integracao: UUID | None = None) -> LocalFlex:
    """A cidade e a tag que os textos dizem: as do local de saída ou, com a tag por conta valendo
    (M-373), as da conta; sem `integracao`, as de todas as contas em uso ("sp e .cd")."""
    em_uso = atual().contas
    if em_uso is None or em_uso.resto_no_local:
        return atual()
    tags = [em_uso.contas.get(integracao)] if integracao else em_uso.contas.values()
    usadas = {(t.cidade or f".{t.lote}", t.lote) for t in tags if t}
    if not usadas:
        return atual()
    return LocalFlex(_lista({c for c, _ in usadas}), _lista({x for _, x in usadas}, "."))


def _lista(itens: Iterable[str], antes: str = "") -> str:
    *resto, ultimo = sorted(itens)
    return f"{f', {antes}'.join(resto)} e {antes}{ultimo}" if resto else ultimo


def em_outra_tag() -> frozenset[UUID]:
    """As contas cuja tag em uso não é a do local de saída (M-370)."""
    em_uso = atual().contas
    tags = em_uso.contas if em_uso else {}
    return frozenset(iid for iid, tag in tags.items() if tag.lote != lote())


def so_desliga(integracao: UUID) -> bool:
    """Nada é ligado na conta: a tag dela não foi lida ou ainda não vale (M-370)."""
    em_uso = atual().contas
    return em_uso is not None and integracao in em_uso.so_desligam


def liberadas() -> Mapping[UUID, datetime]:
    """As contas que um administrador liberou, e quando (M-370)."""
    em_uso = atual().contas
    return em_uso.liberadas if em_uso else {}


def limpar_cache() -> None:
    """Testes: esquecer o que o processo carregou."""
    global _cache
    _cache = None


def _guardar(local: LocalFlex) -> LocalFlex:
    global _cache
    _cache = (time.monotonic(), local)
    return local


def local_da_linha(linha: FlexLocal | None) -> LocalFlex:
    """O local de uma linha já lida (o router lê com a trava da linha)."""
    return _da_linha(linha)


def _da_linha(linha: FlexLocal | None) -> LocalFlex:
    if linha is None:
        return _PADRAO
    lote_ok = (linha.lote or "").strip().lower()
    if lote_ok not in LOTES or not (linha.cidade or "").strip():
        # O CHECK do banco não deixa; defesa: valor estranho vira o padrão.
        logger.warning("flex_local_invalido", cidade=linha.cidade, lote=linha.lote)
        return _PADRAO
    return LocalFlex(linha.cidade.strip(), lote_ok, linha.atualizado_em, linha.atualizado_por)


async def carregar(*, forcar: bool = False) -> LocalFlex:
    """O local de saída (`_carregar`). Com a chave da tag por conta em "ativo" (M-370), mais as tags
    em uso, relidas a cada vez: a conta em "—" sai na hora."""
    global _cache
    from app.services import flex_config

    novo = _cache is None
    local = await _carregar(forcar=forcar)
    if flex_config.tag_por_conta() != flex_config.TAG_ATIVO or local is _da_rodada.get():
        return local
    from app.services import flex_tag_em_uso

    if novo:  # se não der para ler, não se sabe de nenhuma conta: o robô não mexe
        local = replace(local, contas=NAO_LIDAS)
    local = replace(local, contas=await flex_tag_em_uso.ler(local))
    _cache = (_cache[0] if _cache else -_VALIDADE_S, local)
    return local


async def _carregar(*, forcar: bool) -> LocalFlex:
    """Relê do banco se o cache tem mais de `_VALIDADE_S` (ou `forcar`). Usa
    sessão PRÓPRIA: um erro aqui não aborta a transação de quem chamou.
    Banco fora: fica o que já estava no cache (ou o padrão).

    Relê junto os ajustes da tela (modo, escrita da Shopee, pedido no .sp —
    services/flex_config): quem já relê o local passa a ver os ajustes também."""
    from app.services import flex_config

    await flex_config.carregar(forcar=forcar)
    fixo = _da_rodada.get()
    if fixo is not None and not forcar:
        return fixo  # dentro de uma rodada: o local dela, sem reler
    if not forcar and _cache is not None and time.monotonic() - _cache[0] < _VALIDADE_S:
        return _cache[1]
    try:
        from app.db import session_scope

        async with session_scope() as s:
            linha = (
                await s.execute(select(FlexLocal).where(FlexLocal.id == 1))
            ).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 — sem banco, fica o que se sabia
        logger.warning("flex_local_nao_carregou", erro=str(exc)[:200])
        return _cache[1] if _cache is not None else _PADRAO
    return _guardar(replace(_da_linha(linha), contas=_cache[1].contas if _cache else None))


_UF_NO_FIM = re.compile(r"\s*(?:[-/,(]\s*)[a-z]{2}\)?\s*$")
_SEM_LETRA = re.compile(r"[^0-9a-z]+")


def normalizar_cidade(texto: str | None) -> str:
    """ "São Bernardo do Campo" ≈ "sao-bernardo do CAMPO - SP": sem acento, sem
    diferença de maiúscula, hífen/apóstrofo/ponto viram espaço e a UF no fim
    (" - SP", "/SP", ", SP", "(SP)") sai."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    ).casefold()
    sem_uf = _UF_NO_FIM.sub("", sem_acento.strip())
    return " ".join(_SEM_LETRA.sub(" ", sem_uf).split())


def mesma_cidade(a: str | None, b: str | None) -> bool:
    na, nb = normalizar_cidade(a), normalizar_cidade(b)
    return bool(na) and na == nb


def cidades_da_origem(origem_cidade: str | None) -> list[str]:
    """`flex_conta.origem_cidade` guarda as cidades separadas por ", "."""
    return [c.strip() for c in (origem_cidade or "").split(",") if c.strip()]


def origem_ok(origem_cidade: str | None, local: LocalFlex | None = None) -> bool:
    """TODAS as saídas do Flex da conta são na cidade do local? Sem cidade
    lida = False (não se sabe de onde o motoboy sai)."""
    alvo = (local or atual()).cidade
    cidades = cidades_da_origem(origem_cidade)
    return bool(cidades) and all(mesma_cidade(c, alvo) for c in cidades)


async def contas_do_local(session: AsyncSession, local: LocalFlex | None = None) -> frozenset[UUID]:
    """As contas cujo pedido Flex SAI do local de saída — só o pedido delas o
    robô de prioridade leva para o lote do local (Vinicius, 12/11/2026: as 4
    contas do ML com Flex saem de Piracicaba; com o pedido no .sp ligado, a
    venda Flex delas ia para o estoque de São Bernardo, e a peça sai de
    Piracicaba). O saldo e o acerto usam `contas_fora_do_local`.

    Só as contas liberadas (`flex_contas`) que o motor já conferiu
    (`flex_conta`):
      • ML: TODAS as saídas do Flex da conta (a última cidade lida) na cidade
        do local — sem cidade lida, não;
      • Shopee: a loja liberada — a coleta da Entrega Direta não vem na API
        (o motor também trata a loja liberada como do local)."""
    from app.models.flex import FlexConta
    from app.services import flex_config

    liberadas = flex_config.contas()
    if not liberadas:
        return frozenset()
    alvo = local or atual()
    rows = await session.execute(
        select(FlexConta.integration_id, FlexConta.plataforma, FlexConta.origem_cidade).where(
            FlexConta.integration_id.in_(liberadas)
        )
    )
    return frozenset(
        iid
        for iid, plataforma, origem_cidade in rows.all()
        if plataforma == "shopee" or origem_ok(origem_cidade, alvo)
    )


async def contas_fora_do_local(
    session: AsyncSession, local: LocalFlex | None = None
) -> frozenset[UUID]:
    """As contas do ML cuja saída do Flex é SABIDAMENTE em outra cidade (a
    última cidade lida não é a do local): o pedido Flex delas não tira peça
    do saldo Flex do local nem espera o acerto do estoque (12/11/2026).

    É o lado oposto de `contas_do_local`, para quem desconta: conta que não
    se sabe (não conferida, sem cidade lida, Shopee) continua descontando —
    o lado seguro do saldo."""
    from app.models.flex import FlexConta

    alvo = local or atual()
    rows = await session.execute(
        select(FlexConta.integration_id, FlexConta.origem_cidade).where(
            FlexConta.plataforma == "ml", FlexConta.origem_cidade.is_not(None)
        )
    )
    return frozenset(
        iid
        for iid, origem_cidade in rows.all()
        if cidades_da_origem(origem_cidade) and not origem_ok(origem_cidade, alvo)
    )


async def salvar(session: AsyncSession, *, cidade: str, lote: str, por: UUID | None) -> LocalFlex:
    """Troca o local (quem pode é conferido no router). Valida e grava na
    sessão de quem chama; o cache só troca com `usar` depois do commit."""
    # Espaço especial (NBSP do texto copiado do ML, Option+Espaço, TAB) e
    # caractere de controle viram espaço — nunca grudam as palavras.
    limpo = "".join(c if c.isprintable() and not c.isspace() else " " for c in (cidade or ""))
    nome = " ".join(limpo.split())
    if not nome:
        raise LocalFlexInvalidoError("cidade_vazia", "informe a cidade de onde o motoboy sai")
    if "," in nome or ";" in nome:
        raise LocalFlexInvalidoError(
            "cidade_invalida",
            "digite só o nome da cidade, como o Mercado Livre mostra (sem vírgula)",
        )
    if len(nome) > _TAMANHO_CIDADE:
        raise LocalFlexInvalidoError("cidade_longa", "nome de cidade comprido demais")
    lote_ok = (lote or "").strip().lower().lstrip(".")
    if lote_ok not in LOTES:
        raise LocalFlexInvalidoError(
            "lote_invalido", f"lote .{lote_ok or '?'} não é um lote de venda"
        )
    linha = await session.get(FlexLocal, 1)
    agora = datetime.now(UTC)
    antes = _da_linha(linha)
    if linha is None:
        linha = FlexLocal(id=1, cidade=nome, lote=lote_ok, atualizado_em=agora, atualizado_por=por)
        session.add(linha)
    else:
        linha.cidade = nome
        linha.lote = lote_ok
        linha.atualizado_em = agora
        linha.atualizado_por = por
    await session.flush()
    novo = LocalFlex(nome, lote_ok, agora, por)
    logger.info(
        "flex_local_trocado",
        cidade_antes=antes.cidade,
        lote_antes=antes.lote,
        cidade=nome,
        lote=lote_ok,
        por=str(por) if por else None,
    )
    # O cache do processo só troca DEPOIS do commit (quem chama: `usar`).
    return novo


def usar(local: LocalFlex) -> LocalFlex:
    """Depois do commit da troca: o cache deste processo já sai com o novo."""
    return _guardar(replace(local, contas=atual().contas))
