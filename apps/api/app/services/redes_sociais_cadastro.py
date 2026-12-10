"""Cadastros › Marketing › Redes sociais (M-720, 10/12/2026): as regras do cadastro das redes.

Um lugar só para o que a tela do cadastro (routers/redes_sociais_cadastro.py) e a "Marcas x redes
sociais" (routers/redes_sociais.py: as colunas da grade e a rede de uma conta) precisam saber:

- os CÓDIGOS nunca mudam. Renomear troca só o nome; rede nova ganha o slug do nome sem colidir (se
  o nome ou o slug for o de uma rede DESLIGADA, ela é religada com o nome novo — as contas dela
  voltam);
- excluir só DESLIGA (ativo = false), nunca apaga, e as contas das marcas não são tocadas (nenhum
  UPDATE nem DELETE em `redes_sociais` sai daqui);
- as colunas da grade: as redes ligadas, mais as desligadas que ainda têm conta (marcadas
  "desligada"), na ordem do cadastro (e, por segurança, qualquer conta numa rede que não está no
  cadastro, no fim: o dado não some da tela);
- conta NOVA (ou conta que troca de rede) só numa rede ligada; editar a conta que já está numa
  rede desligada continua valendo (a rede só some do Incluir);
- rede fora das 6 de hoje (enums.RedeSocialPlataforma) não conecta nem publica: o robô de
  postagem, os tokens, a Shopee Vídeo e o Atendimento seguem pelos códigos das 6 e NÃO leem esta
  tabela — desligar uma das 6 não tira nada do robô (decisão P3 da coordenadora, 10/12/2026).

Sem nenhuma linha na tabela (banco de teste sem as 6) ou sem a tabela (o código no ar antes do
`alembic upgrade` da 0605b — outra pessoa publicando o main também leva este código), vale a lista
de hoje (REDES_PADRAO): a grade e as contas funcionam como antes. A conferência da tabela roda num
SAVEPOINT (molde de services/threema._contatos_ativos), para o erro não envenenar a transação.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import REDES_SOCIAIS_PLATAFORMAS
from app.models.marca import RedeSocial
from app.models.rede_social_cadastro import CODIGO_MAX, NOME_MAX, RedeSocialCadastro

logger = structlog.get_logger()

# As 6 de hoje, na ordem das colunas de hoje e com os nomes que a tela usa (apps/web/lib/
# redesSociais.ts, PLATAFORMA_LABELS). A migration 0605b insere exatamente estas (o teste confere).
REDES_PADRAO: tuple[tuple[str, str], ...] = (
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("twitter", "X (Twitter)"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("shopee", "Shopee Vídeo"),
)

# As redes que conectam e publicam (o robô, os tokens, a Shopee Vídeo, o Atendimento): as 6 de hoje.
REDES_QUE_CONECTAM: frozenset[str] = frozenset(REDES_SOCIAIS_PLATAFORMAS)

MSG_NOME_VAZIO = "Digite o nome da rede social."
MSG_NOME_LONGO = f"O nome tem no máximo {NOME_MAX} letras."
# O código da rede sai do nome sem acento (unicodedata): um nome sem letra latina nem número (ex.:
# só ideogramas) não tem código — a frase diz isso, em vez de "sem letra".
MSG_NOME_SEM_LETRA = "O nome precisa de pelo menos uma letra de a a z ou um número."
# Desligar a última rede ligada deixaria a Marcas x redes sociais sem coluna para conta nova.
MSG_ULTIMA_LIGADA = (
    "Pelo menos uma rede social precisa ficar ligada: é nela que as marcas cadastram as contas."
)
MSG_REDE_DESCONHECIDA = "Essa rede social não está em Cadastros › Marketing › Redes sociais."
MSG_REDE_NOVA_CONECTAR = (
    "Rede social nova não conecta: só guarda a conta. Conectar e publicar ficam nas redes de "
    "sempre (Instagram, Facebook, X, TikTok, YouTube e Shopee Vídeo)."
)
MSG_REDE_NOVA_PUBLICAR = (
    "Rede social nova não publica sozinha: deixe a publicação automática e o perfil do AdsPower "
    "em branco."
)


def mensagem_duplicada(nome: str) -> str:
    return f"Já existe a rede social “{nome}”."


def mensagem_desligada(nome: str) -> str:
    return f"A rede social “{nome}” está desligada."


def frase_contas(n: int) -> str:
    """A frase da janela da lixeira, com a contagem das contas das marcas nesta rede."""
    if n == 0:
        quantas = "Nenhuma conta usa esta rede"
    elif n == 1:
        quantas = "1 conta usa esta rede"
    else:
        quantas = f"{n} contas usam esta rede"
    return f"{quantas}; ela será desligada, nada é apagado"


def conecta(codigo: str | None) -> bool:
    """A rede conecta e publica (as 6 de hoje); rede nova, não."""
    return (codigo or "") in REDES_QUE_CONECTAM


def slug(nome: str) -> str:
    """O código de uma rede nova: minúsculas sem acento, o resto vira "_" (até 32)."""
    s = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s[:CODIGO_MAX].strip("_")


def limpar_nome(nome: str | None) -> str:
    """O nome como vai ser gravado (espaços de sobra fora); recusa vazio e comprido demais."""
    n = " ".join((nome or "").split())
    if not n:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "nome_vazio", "mensagem": MSG_NOME_VAZIO},
        )
    if len(n) > NOME_MAX:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "nome_longo", "mensagem": MSG_NOME_LONGO},
        )
    return n


def _chave_nome(nome: str) -> str:
    return " ".join(nome.split()).casefold()


@dataclass(frozen=True)
class Coluna:
    codigo: str
    nome: str
    ativo: bool

    @property
    def conecta(self) -> bool:
        return conecta(self.codigo)


async def todas(session: AsyncSession) -> list[RedeSocialCadastro]:
    """As linhas do cadastro (ligadas e desligadas), na ordem das colunas."""
    return list(
        (
            await session.execute(
                select(RedeSocialCadastro).order_by(
                    RedeSocialCadastro.ordem, RedeSocialCadastro.codigo
                )
            )
        )
        .scalars()
        .all()
    )


# A 1ª leitura boa liga a chave e o processo não confere mais (molde do threema).
_TABELA_OK = False


def _tabela_ausente(exc: BaseException) -> bool:
    """O erro do banco é 'relation does not exist' (SQLSTATE 42P01)? (threema._tabela_ausente)"""
    orig = getattr(exc, "orig", None)
    cause = getattr(orig, "__cause__", None) or orig
    return getattr(cause, "sqlstate", None) == "42P01"


async def linhas_ou_nada(session: AsyncSession) -> list[RedeSocialCadastro]:
    """As linhas do cadastro para a grade e a conferência da rede de uma conta. Sem a tabela (o
    código antes do alembic), nenhuma — e quem chama usa a lista de hoje. Num SAVEPOINT: o erro
    da tabela ausente não derruba a transação da rota."""
    global _TABELA_OK
    if _TABELA_OK:
        return await todas(session)
    try:
        async with session.begin_nested():
            linhas = await todas(session)
    except DBAPIError as exc:
        if not _tabela_ausente(exc):
            raise
        logger.warning("redes_sociais_cadastro_tabela_ausente")
        return []
    _TABELA_OK = True
    return linhas


async def contas_por_rede(session: AsyncSession) -> dict[str, int]:
    """Quantas contas (linhas de `redes_sociais`, de todas as marcas, com ou sem @) cada código
    tem. Só lê."""
    linhas = (
        await session.execute(
            select(RedeSocial.plataforma, func.count()).group_by(RedeSocial.plataforma)
        )
    ).all()
    return {p: int(n) for p, n in linhas}


async def colunas_da_grade(session: AsyncSession, com_conta: set[str]) -> list[Coluna]:
    """As colunas de rede da Marcas x redes sociais: as ligadas e as desligadas com conta, na ordem
    do cadastro; uma conta numa rede fora do cadastro vira coluna no fim (o dado não some)."""
    linhas = await linhas_ou_nada(session)
    if linhas:
        colunas = [
            Coluna(r.codigo, r.nome, r.ativo) for r in linhas if r.ativo or r.codigo in com_conta
        ]
    else:
        colunas = [Coluna(c, n, True) for c, n in REDES_PADRAO]
    conhecidas = {c.codigo for c in colunas} | {r.codigo for r in linhas}
    sobras = sorted(com_conta - conhecidas)
    return colunas + [Coluna(c, c, False) for c in sobras]


async def validar_para_conta(session: AsyncSession, codigo: str) -> None:
    """A rede de uma conta NOVA (ou da conta que troca de rede): tem de estar no cadastro e ligada.
    Sem o cadastro (tabela vazia ou ausente), valem as 6 de hoje, como antes da M-720."""
    linhas = await linhas_ou_nada(session)
    if not linhas:
        if codigo in REDES_QUE_CONECTAM:
            return
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "rede_social_desconhecida", "mensagem": MSG_REDE_DESCONHECIDA},
        )
    r = next((x for x in linhas if x.codigo == codigo), None)
    if r is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "rede_social_desconhecida", "mensagem": MSG_REDE_DESCONHECIDA},
        )
    if not r.ativo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "rede_social_desligada", "mensagem": mensagem_desligada(r.nome)},
        )


def recusar_conectar(codigo: str | None) -> None:
    """Rede nova não conecta (token da Meta, app de vídeo da Shopee): 422 com a frase."""
    if not conecta(codigo):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "rede_nova_nao_conecta", "mensagem": MSG_REDE_NOVA_CONECTAR},
        )


def recusar_publicar(
    codigo: str | None, *, postagem_auto: bool, adspower_user_id: str | None
) -> None:
    """Rede nova não publica: a conta dela não liga a publicação automática nem guarda perfil do
    AdsPower (o estado FINAL da conta — também a que troca de rede). 422 com a frase."""
    if conecta(codigo):
        return
    if postagem_auto or (adspower_user_id or "").strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "rede_nova_nao_publica", "mensagem": MSG_REDE_NOVA_PUBLICAR},
        )


async def obter(session: AsyncSession, rede_id: UUID) -> RedeSocialCadastro:
    r = await session.get(RedeSocialCadastro, rede_id)
    if r is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "rede_cadastro_not_found", "mensagem": "Não encontrado."},
        )
    return r


async def _nome_em_uso(
    session: AsyncSession, nome: str, *, exceto: UUID | None = None
) -> RedeSocialCadastro | None:
    """A rede LIGADA com o mesmo nome (sem diferença de maiúscula e espaço)."""
    chave = _chave_nome(nome)
    for r in await todas(session):
        if r.ativo and r.id != exceto and _chave_nome(r.nome) == chave:
            return r
    return None


async def incluir(session: AsyncSession, nome: str) -> tuple[RedeSocialCadastro, bool]:
    """Rede nova no fim (código = slug do nome, sem colidir). Se o nome ou o slug é o de uma rede
    desligada, ela é religada com o nome novo, no lugar e com o código dela (as contas que ficaram
    nela voltam). Devolve (rede, religada). Só descarrega (o commit é da rota)."""
    nome = limpar_nome(nome)
    if (igual := await _nome_em_uso(session, nome)) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "rede_ja_existe", "mensagem": mensagem_duplicada(igual.nome)},
        )
    base = slug(nome)
    if not base:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "nome_sem_letra", "mensagem": MSG_NOME_SEM_LETRA},
        )
    linhas = await todas(session)
    por_codigo = {r.codigo: r for r in linhas}
    # Desligada com o MESMO nome ("X (Twitter)" desligada e incluída de novo) volta com o código
    # de sempre — senão nasceria um código novo e as contas dela ficariam na coluna desligada.
    chave = _chave_nome(nome)
    existente = next(
        (r for r in linhas if not r.ativo and _chave_nome(r.nome) == chave), None
    ) or por_codigo.get(base)
    if existente is not None and not existente.ativo:
        existente.nome = nome
        existente.ativo = True
        await session.flush()
        return existente, True
    codigo = base
    n = 2
    while codigo in por_codigo:
        sufixo = f"_{n}"
        codigo = base[: CODIGO_MAX - len(sufixo)].rstrip("_") + sufixo
        n += 1
    ordem = max((r.ordem for r in linhas), default=0) + 1
    nova = RedeSocialCadastro(codigo=codigo, nome=nome, ordem=ordem, ativo=True)
    session.add(nova)
    await session.flush()
    return nova, False


async def nome_do_conflito(session: AsyncSession, nome: str) -> str:
    """O nome da rede que já existe quando o código repetido estoura no banco (duas inclusões ao
    mesmo tempo): a do nome igual ou a do código que o nome daria — não o nome digitado."""
    digitado = " ".join((nome or "").split())
    if (igual := await _nome_em_uso(session, digitado)) is not None:
        return igual.nome
    codigo = slug(digitado)
    existente = next((r for r in await todas(session) if r.codigo == codigo), None)
    return existente.nome if existente is not None else digitado


async def renomear(session: AsyncSession, rede: RedeSocialCadastro, nome: str) -> None:
    """Só o nome muda (o código, as contas e o robô ficam). Só descarrega."""
    nome = limpar_nome(nome)
    if not rede.ativo:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "rede_social_desligada", "mensagem": mensagem_desligada(rede.nome)},
        )
    if (igual := await _nome_em_uso(session, nome, exceto=rede.id)) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "rede_ja_existe", "mensagem": mensagem_duplicada(igual.nome)},
        )
    rede.nome = nome
    await session.flush()


async def desligar(session: AsyncSession, rede: RedeSocialCadastro) -> str | None:
    """Excluir = desligar (nunca apaga; as contas das marcas não mudam). Já desligada: nota.
    A última ligada não desliga (422): a grade ficaria sem rede para conta nova. As ligadas são
    lidas com trava (FOR UPDATE): duas lixeiras ao mesmo tempo não desligam as duas últimas."""
    if not rede.ativo:
        return "já estava desligada"
    ligadas = (
        (
            await session.execute(
                select(RedeSocialCadastro.id)
                .where(RedeSocialCadastro.ativo.is_(True))
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if not any(i != rede.id for i in ligadas):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "ultima_rede_ligada", "mensagem": MSG_ULTIMA_LIGADA},
        )
    rede.ativo = False
    await session.flush()
    return None
