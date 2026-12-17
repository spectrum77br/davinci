"""As equipes de venda, lidas de Cadastros › Venda › Equipe (M-917, Prévia 165 S2, 15/12/2026).

Códigos compartilhados pelo DaVinci e pelo ERP. A "Equipe" da tela de Contas
(`store_info.commercial_team`: 1, 2, 3…) e a equipe de vendas da conta (`sales_team`: 101, 102,
103…) são a MESMA coisa desde 03/11/2026 (trocar a equipe da conta troca quem a vê): o código é
sempre o número + 100.

Quem precisa de nome ou conversão faz `await equipes_do_cadastro(session)` uma vez no começo e usa
as funções daqui, que respondem pela última leitura deste processo (ou pela reserva das três de
hoje). Os três mapas são SEMPRE os mesmos objetos, atualizados no lugar: quem importou
`NOMES_EQUIPES` pelo nome vê a lista nova.

Leve de propósito: o ERP importa este módulo e não lê o cadastro (lá vale a reserva). Por isso o
model só é importado dentro da leitura.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

import structlog

logger = structlog.get_logger()

# As três de hoje, como a migration 0658 as grava.
RESERVA_EQUIPES: tuple[dict[str, Any], ...] = (
    {"id": 101, "numero": 1, "nome": "Equipe 1"},
    {"id": 102, "numero": 2, "nome": "Equipe 2"},
    {"id": 103, "numero": 3, "nome": "Equipe 3"},
)

NOMES_EQUIPES: dict[int, str] = {}
EQUIPE_DE_VENDAS_DO_NUMERO: dict[int, int] = {}
NUMERO_DA_EQUIPE_DE_VENDAS: dict[int, int] = {}

# A última lista lida neste processo (None = nenhuma: vale a reserva).
_ultima: list[dict[str, Any]] | None = None


def _trocar(mapa: dict, novo: dict) -> None:
    """Deixa `mapa` igual a `novo` sem trocar o objeto nem passar por vazio: no ERP outra linha de
    execução pode estar lendo, e para ela uma equipe que existe nunca some."""
    mapa.update(novo)
    for chave in mapa.keys() - novo.keys():
        del mapa[chave]


def _atualizar_mapas(equipes: Iterable[dict[str, Any]]) -> None:
    equipes = list(equipes)
    _trocar(NOMES_EQUIPES, {e["id"]: e["nome"] for e in equipes})
    _trocar(EQUIPE_DE_VENDAS_DO_NUMERO, {e["numero"]: e["id"] for e in equipes})
    _trocar(NUMERO_DA_EQUIPE_DE_VENDAS, {e["id"]: e["numero"] for e in equipes})


_atualizar_mapas(RESERVA_EQUIPES)


def chave_da_equipe(nome: str | None) -> tuple[int | str, ...]:
    """A–Z das equipes: sem acento nem maiúscula e com o número pelo valor ("Equipe 2" antes de
    "Equipe 10")."""
    s = unicodedata.normalize("NFKD", nome or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().strip()
    # Texto nas posições pares e número nas ímpares: duas chaves sempre se comparam.
    return tuple(int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", s)))


def _da_ultima() -> list[dict[str, Any]]:
    return [dict(e) for e in _ultima or RESERVA_EQUIPES]


async def _ler(session) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from app.models.equipe import Equipe  # tardio: o ERP importa este módulo

    linhas = (await session.execute(select(Equipe.id, Equipe.numero, Equipe.nome))).all()
    return sorted(
        ({"id": i, "numero": n, "nome": nome} for i, n, nome in linhas),
        key=lambda e: (chave_da_equipe(e["nome"]), e["id"]),
    )


async def equipes_do_cadastro(session=None) -> list[dict[str, Any]]:
    """[{id, numero, nome}] em A–Z. Falha (ou cadastro vazio) → a última lista lida neste processo
    ou a reserva, sem estragar a transação de quem chamou. Sem `session`, abre uma própria."""
    global _ultima
    if session is None:
        from app.db import SessionLocal

        try:
            async with SessionLocal() as propria:
                return await equipes_do_cadastro(propria)
        except Exception as e:  # noqa: BLE001 — sem banco: a última leitura ou a reserva
            logger.warning("equipes_sem_leitura", erro=type(e).__name__)
            return _da_ultima()
    try:
        async with session.begin_nested():
            lista = await _ler(session)
    except Exception as e:  # noqa: BLE001 — a leitura não derruba quem chamou
        logger.warning("equipes_sem_leitura", erro=type(e).__name__)
        return _da_ultima()
    if lista:
        _ultima = lista
        _atualizar_mapas(lista)
    return _da_ultima()


def nome_da_equipe(codigo: int, padrao: str | None = None) -> str:
    """O Nome do cadastro pelo código (101, 102…). Fora dele, `padrao` ou "Equipe N"."""
    nome = NOMES_EQUIPES.get(codigo)
    if nome is not None:
        return nome
    return padrao if padrao is not None else f"Equipe {codigo}"


async def nomes_das_lojas(session, lojas: Iterable[str | None]) -> dict[str, str]:
    """{loja do pedido (`BlingOrder.loja`, o texto como vem, sem mexer): o Nome da equipe dela}
    com a régua da cerca de equipe (deps/team_scope.escopo_das_equipes e routers/estoque._na_equipe:
    a `StoreInfo` cujo `bling_store_id` é a loja, o código em `sales_team`). Só vale o código de
    equipe do cadastro (201, 10001: fora); loja com duas equipes: os nomes A–Z, sem repetir, com
    " · ". Loja sem equipe fica de fora do mapa. Lê o cadastro antes (os nomes de agora) e as lojas
    numa consulta só (M-1003, Pedidos › Devolução, 17/12/2026)."""
    from sqlalchemy import select

    from app.models import StoreInfo  # tardio: o ERP importa este módulo

    alvo = sorted({loja for loja in lojas if loja})
    if not alvo:
        return {}
    await equipes_do_cadastro(session)
    linhas = (
        await session.execute(
            select(StoreInfo.bling_store_id, StoreInfo.sales_team).where(
                StoreInfo.bling_store_id.in_(alvo), StoreInfo.sales_team.is_not(None)
            )
        )
    ).all()
    nomes: dict[str, set[str]] = {}
    for loja, codigo in linhas:
        if numero_da_equipe(codigo) is None:
            continue
        nomes.setdefault(loja, set()).add(nome_da_equipe(codigo))
    return {
        loja: " · ".join(sorted(n, key=lambda x: (chave_da_equipe(x), x)))
        for loja, n in nomes.items()
    }


def equipe_de_vendas(numero: int | None) -> int | None:
    """O número da equipe (1, 2, 3…) → o código dela (101, 102, 103…). None = sem equipe ou fora
    do cadastro."""
    return EQUIPE_DE_VENDAS_DO_NUMERO.get(numero) if numero is not None else None


def numero_da_equipe(sales_team: int | None) -> int | None:
    """O código (101, 102, 103…) → o número da equipe; código que não é de equipe (201, 10001) ou
    None → None."""
    return NUMERO_DA_EQUIPE_DE_VENDAS.get(sales_team) if sales_team is not None else None


async def conferir_equipes(
    session,
    *,
    numero: int | None = None,
    codigo: int | None = None,
    codigos: Iterable[int] | None = (),
    ja_tinha: Iterable[int] | None = (),
) -> None:
    """M-920: 422 `equipe_inexistente` se a Equipe escolhida não é do cadastro: `numero` (o
    commercial_team), `codigo` (o sales_team da conta) ou algum dos `codigos` (os sales_teams da
    pessoa) que ela ainda não tinha. Quem já tem um código solto (201, 10001) continua salvando;
    ninguém ganha um novo. None e lista vazia passam (Sem equipe)."""
    if numero is None and codigo is None and not codigos:
        return
    equipes = await equipes_do_cadastro(session)
    ids = {e["id"] for e in equipes}
    if (
        (numero is None or numero in {e["numero"] for e in equipes})
        and (codigo is None or codigo in ids)
        and set(codigos or ()) <= ids | set(ja_tinha or ())
    ):
        return
    from fastapi import HTTPException  # tardio: o ERP importa este módulo

    raise HTTPException(
        422,
        detail={"code": "equipe_inexistente", "message": "Equipe não existe no cadastro."},
    )


# ------------------------------------------------------------------ quem lê o cadastro (Prévia 165)


def codigos_das_equipes(equipes=None) -> list[int]:
    """Os códigos (101, 102…) das equipes do cadastro, na ordem dele. Sem `equipes`, a última
    leitura deste processo (ou a reserva): quem decide por aqui chama `equipes_do_cadastro`
    antes."""
    lista = equipes if equipes is not None else (_ultima or RESERVA_EQUIPES)
    return [e["id"] for e in lista]


def e_codigo_de_equipe(codigo: object) -> bool:
    """O código é de uma equipe do cadastro? 201 e 10001 (`users.sales_teams`) são códigos soltos
    de acesso, não equipe (M-925)."""
    return (
        isinstance(codigo, int) and not isinstance(codigo, bool) and codigo in codigos_das_equipes()
    )


def nome_pelo_numero(numero: int | None, lista) -> str | None:
    """O Nome da equipe pelo NÚMERO (`commercial_team`: 1, 2, 3…) na `lista` de
    `equipes_do_cadastro`; sem número ou fora dela, None."""
    return next((e["nome"] for e in lista if e["numero"] == numero), None)


def rotulo_da_loja(plataforma: str | None, conta: str | None, numero: int | None, lista) -> str:
    """A loja nos avisos do Threema (M-943): "shopee vortan Equipe 2". Sem equipe, só a plataforma
    e a conta; número fora da `lista`, "equipe N" (para nada sumir)."""
    equipe = None if numero is None else nome_pelo_numero(numero, lista) or f"equipe {numero}"
    return " ".join(p for p in (plataforma, conta, equipe) if p)
