"""Operação › Pedidos para quem não é administrador (09/12/2026, Marco) — só leitura.

Pedido do Marco (08 e 09/12/2026, os grupos de Cadastros › Usuários grupos): "o pessoal de estoque
será do grupo de estoque (...) ao invés de controle de estoque (...) pedidos também poderá ver, na
aba de usuários escolhendo as tabelas que poderão ser vistas por ele". A tela é a mesma de
Operação › Pedidos (a do ERP); quem não é administrador a abre pela permissão `erp_pedidos`
(services/erp_acesso.ve_pedidos) e lê os pedidos POR AQUI, nunca direto no ERP (o Caddy só deixa
os administradores chegarem em /api/erp-local/*).

A cerca é a do Controle de Estoque › Pedidos (routers/estoque.py), que esta tela vai substituir:
  - as tags de estoque da pessoa (`_tags_pedidos`: o gerente de etiquetas vê todas; sem tag
    nenhuma, 403 no_stock_tag): o pedido entra com UM código das tags dela;
  - as lojas da equipe de vendas dela (`users.sales_teams`), por cima da tag; sem equipe, todas.
Quem aplica é o ERP (store_sales_filtros.within, o campo `cerca` do corpo), ANTES dos filtros, da
busca pelo número inteiro e da página: o total e as páginas já saem cercados. O `cerca` que vier
do navegador é jogado fora; o daqui é sempre o da pessoa.

As colunas que os grupos dela fecham (services/acesso_colunas, tabela "pedidos") somem da tela;
Cliente, CEP e Total também saem da resposta.

11/12/2026 (Eduardo: "Sim, travar nas 3"): o pessoal de armazém (o operador de estoque com o
Layout travado) lê só os pedidos nas situações de trabalho do armazém
(erp_acesso.SITUACOES_DO_ARMAZEM: Em aberto, Em digitação e Em andamento).
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps.team_scope import numero_da_equipe
from app.models import User, UserRole
from app.services import acesso_colunas, erp_acesso
from app.services.sku_tags import z_do_centro

logger = structlog.get_logger(__name__)

TABELA = "pedidos"
ROTA_LISTA = "/api/erp-local/store-sales/lista"
ATOR_ERP = "davinci-api/pedidos-consulta"  # cabeçalho HTTP: só ASCII
TIMEOUT_ERP = 25.0
ERP_FORA = "Não foi possível ler os pedidos agora."
# Os testes ligam aqui o próprio app do ERP (httpx.ASGITransport); em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class ErpForaError(Exception):
    """O ERP não respondeu (ou respondeu algo que não é a lista): nunca vira lista vazia."""


class FiltroInvalidoError(Exception):
    """O ERP recusou o que a tela pediu (um filtro fora do formato): a mensagem é a dele."""


def _equipes(user: User) -> list[str] | None:
    """As equipes das lojas que a pessoa vê, no número do ERP ("1", "2", "3"). None = sem cerca
    de equipe (administrador e quem não tem equipe de vendas, como no resto do DaVinci)."""
    if user.role == UserRole.ADMIN or not (user.sales_teams or []):
        return None
    numeros: set[int] = set()
    for t in user.sales_teams:
        try:
            n = numero_da_equipe(int(t))
        except (TypeError, ValueError):
            continue
        if n is not None:
            numeros.add(n)
    return sorted(str(n) for n in numeros)


def situacoes_da_pessoa(user: User) -> list[str] | None:
    """As situações do pedido que a pessoa lê, no formato do ERP; None = todas
    (erp_acesso.situacoes_do_armazem: o pessoal de armazém, só as três de trabalho)."""
    do_armazem = erp_acesso.situacoes_do_armazem(user)
    return None if do_armazem is None else [str(s) for s in do_armazem]


async def cerca(session: AsyncSession, user: User) -> dict[str, Any] | None:
    """A cerca da pessoa no formato do ERP; None = nenhuma (administrador)."""
    from app.routers.estoque import _tags_pedidos

    tags = _tags_pedidos(user, None)  # 403 no_stock_tag para quem não tem tag nem é o gerente
    equipes = _equipes(user)
    situacoes = situacoes_da_pessoa(user)
    if tags is None and equipes is None and situacoes is None:
        return None
    return {
        "tags": tags,
        "equipes": equipes,
        "situacoes": situacoes,
        # O z sem tag com o Centro de custo Mala/Eletro é da mala/do eletro (M-464), como lá.
        "z_centro": await z_do_centro(session) if tags is not None else {},
    }


async def _postar(rota: str, corpo: dict[str, Any]) -> dict[str, Any]:
    """POST numa rota só de leitura do ERP, pela rede interna, como uma pessoa comum (o ERP confia
    em X-ERP-Actor/X-ERP-Role só porque o Caddy os apaga do navegador)."""
    url = get_settings().erp_interno_url.rstrip("/") + rota
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.post(
                url,
                json=corpo,
                # X-ERP-Local: o ERP só aceita POST de quem diz que é a página dele.
                headers={"X-ERP-Local": "1", "X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"},
            )
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("pedidos_consulta.erp_fora", rota=rota, erro=type(e).__name__)
        raise ErpForaError from None
    if r.status_code == 422 and isinstance(dados, dict):
        raise FiltroInvalidoError(str(dados.get("message") or "Filtro inválido."))
    if r.status_code != 200 or not isinstance(dados, dict):
        logger.warning("pedidos_consulta.erp_resposta", rota=rota, status=r.status_code)
        raise ErpForaError
    return dados


def _opcoes_da_equipe(opcoes: Any, equipes: list[str] | None) -> Any:
    """Os menus Contas e Equipes só com o que é das equipes da pessoa."""
    if equipes is None or not isinstance(opcoes, dict):
        return opcoes
    dentro = set(equipes)
    return {
        **opcoes,
        "contas": [
            c for c in opcoes.get("contas") or []
            if isinstance(c, dict) and c.get("equipe") in dentro
        ],
        "equipes": [e for e in opcoes.get("equipes") or [] if e in dentro],
    }


async def lista(session: AsyncSession, user: User, corpo: dict[str, Any] | None) -> dict[str, Any]:
    """A página da lista de pedidos da pessoa: os filtros e a ordem que a tela pediu, dentro da
    cerca dela, sem os campos das colunas que os grupos dela fecham."""
    pedido = {k: v for k, v in (corpo or {}).items() if k != "cerca"}
    da_pessoa = await cerca(session, user)
    if da_pessoa is not None:
        pedido["cerca"] = da_pessoa
    dados = await _postar(ROTA_LISTA, pedido)
    itens = dados.get("items")
    if not isinstance(itens, list):
        raise ErpForaError
    cortados = acesso_colunas.campos_cortados(user, TABELA)
    for item in itens:
        if isinstance(item, dict):
            if user.role != UserRole.ADMIN:
                # O saldo do catálogo pertence à operação de estoque. Esta consulta é por pedido
                # inteiro: um pedido misto também pode trazer produtos de outras tags.
                for produto in item.get("itens") or ():
                    if isinstance(produto, dict):
                        produto.pop("estoque", None)
            for campo in cortados:
                if campo in item:
                    item[campo] = None
    if da_pessoa is not None:
        dados["opcoes"] = _opcoes_da_equipe(dados.get("opcoes"), da_pessoa["equipes"])
    return dados


async def numeros_na_cerca(session: AsyncSession, user: User, numeros: list[str]) -> list[str]:
    """Dentre os números de pedido do sistema, os que a pessoa vê (a mesma cerca, pelo espelho
    do pedido no DaVinci). Administrador: todos."""
    from app.routers.estoque import _lojas_da_equipe, _pedidos_na_cerca, _tags_pedidos

    if user.role == UserRole.ADMIN:
        return numeros
    tags = _tags_pedidos(user, None)
    lojas = await _lojas_da_equipe(session, user)
    if tags is None and lojas is None:
        return numeros
    dentro = await _pedidos_na_cerca(session, numeros, tags, lojas=lojas)
    return [n for n in numeros if n in dentro]
