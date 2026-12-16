"""Estoque › Anúncios e Produto x Anúncio para quem não é administrador (11/12/2026).

Marco, para tirar a tela antiga Operação › Produtos: "deixa eles de venda ali, as 3 equipes, ver
essa parte de anúncio toda pra vincular". As duas abas são as mesmas do administrador
(erp_local/static/listings-tab.js e produto-anuncio.js); o que muda é de onde vêm os dados: o
navegador de quem não é administrador nunca fala com o ERP (/api/erp-local/* é só do nível
completo, o portão do Caddy). Quem lê é esta API, pela rede interna, como uma pessoa comum do ERP
(papel "user": só lê), e só as rotas abaixo — a lista de anúncios (a cópia do DaVinci com o
catálogo do Estoque), os códigos do Filtrar, os produtos do menu Vincular, o Estoque produto da
linha recém-vinculada, a Produto x Anúncio, o pedido de releitura da cópia e a hora dela.

O catálogo (`catalogo`): produtos e kits do Estoque com nome, situação, categoria e saldo — o que
as duas abas usam do `state` do ERP —, sem custo, sem fornecedor e sem nada das outras telas.

A cerca da equipe (deps/team_scope, a mesma do resto do DaVinci): quem tem equipe de vendas só lê os
anúncios das contas da equipe dela — a lista vai ao ERP já com as equipes da pessoa (o que ela
marcar no filtro Equipes só estreita) e, da resposta, os filtros Contas e Equipes e as contas da
Produto x Anúncio ficam só com as dela. Sem equipe (ou administrador), tudo, como nas outras telas.
Os códigos do Filtrar e os produtos do menu Vincular são do catálogo, que é de todos.

Gravar continua onde sempre esteve, com a permissão e a cerca de cada rota: POST
/api/vinculos/manual e /desfazer, POST /api/anuncios/atualizar-contas, PUT
/api/product-links/<id>/estoque-virtual.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps.team_scope import resolve_team_scope
from app.models import User
from app.services import estoque_movimentacao as mov
from app.services.equipes import equipes_do_cadastro, numero_da_equipe

logger = structlog.get_logger()

# O que a tela pede → a rota (só de leitura) do ERP.
LEITURAS = {
    "lista": "/api/erp-local/anuncios",
    "codigos": "/api/erp-local/anuncios/codigos",
    "produtos": "/api/erp-local/anuncios/produtos",
    "produto-anuncio": "/api/erp-local/produto-anuncio",
    "copia": "/api/erp-local/reference",
    # M-710: os números da linha que a pessoa acabou de vincular ou desfazer (Estoque produto,
    # Estoque Flex, Flex), os mesmos da lista; a rota confere a conta na cerca.
    "venda": "/api/erp-local/anuncios/venda",
}
RELEITURA = "/api/erp-local/anuncios/releitura"
CATALOGO = "/api/erp-local/estoque-consulta"
ERP_FORA = "O Estoque não respondeu. Tente de novo em instantes."
# Uma equipe que nenhuma conta tem: a lista de quem tem equipe fora das três vem vazia (o filtro
# vazio, no ERP, seria "todas").
SEM_EQUIPE = "-"


@dataclass(frozen=True)
class Cerca:
    """As contas que a pessoa lê: as equipes dela como o ERP as escreve ("1", "2", "3") e as
    integrações dessas equipes (as mesmas de quem ela vincula, vinculo_manual._conta)."""

    equipes: frozenset[str]
    contas: frozenset[str]


async def cerca_da_pessoa(session: AsyncSession, user: User) -> Cerca | None:
    """None = sem cerca (administrador ou sem equipe de vendas)."""
    scope = await resolve_team_scope(session, user)
    if scope.unrestricted:
        return None
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    equipes = (numero_da_equipe(e) for e in user.sales_teams or [])
    return Cerca(
        frozenset(str(n) for n in equipes if n is not None),
        frozenset(str(i) for i in scope.integration_ids),
    )


def cercar_pedido(params: list[tuple[str, str]], cerca: Cerca | None) -> list[tuple[str, str]]:
    """Os parâmetros da lista com o `equipe` da cerca: as equipes da pessoa, ou as que ela marcou
    dentre as dela."""
    if cerca is None:
        return params
    pedidas = {e.strip() for k, v in params if k == "equipe" for e in v.split(",") if e.strip()}
    valem = pedidas & cerca.equipes if pedidas else cerca.equipes
    fora = [(k, v) for k, v in params if k != "equipe"]
    return [*fora, ("equipe", ",".join(sorted(valem)) or SEM_EQUIPE)]


def _da_cerca(conta: Any, cerca: Cerca) -> bool:
    return isinstance(conta, dict) and str(conta.get("integration_id")) in cerca.contas


def cortar_lista(corpo: Any, cerca: Cerca | None) -> Any:
    """A resposta da lista só com o que é da cerca nos filtros Contas e Equipes."""
    if cerca is None or not isinstance(corpo, dict):
        return corpo
    if isinstance(corpo.get("equipes"), list):
        corpo["equipes"] = [e for e in corpo["equipes"] if str(e) in cerca.equipes]
    if isinstance(corpo.get("contas"), list):
        nomes = []
        for c in corpo["contas"]:
            ids = [i for i in (c.get("integration_ids") or []) if str(i) in cerca.contas]
            if ids:
                nomes.append({**c, "integration_ids": ids})
        corpo["contas"] = nomes
    if isinstance(corpo.get("contas_visiveis"), list):
        corpo["contas_visiveis"] = [a for a in corpo["contas_visiveis"] if _da_cerca(a, cerca)]
    return corpo


def cortar_produto_anuncio(corpo: Any, cerca: Cerca | None) -> Any:
    """A Produto x Anúncio só com as contas da cerca (as colunas e o número de cada linha)."""
    if cerca is None or not isinstance(corpo, dict):
        return corpo
    if isinstance(corpo.get("contas"), list):
        corpo["contas"] = [a for a in corpo["contas"] if _da_cerca(a, cerca)]
    for linha in corpo.get("rows") or []:
        if isinstance(linha, dict) and isinstance(linha.get("contas"), dict):
            linha["contas"] = {k: v for k, v in linha["contas"].items() if k in cerca.contas}
    return corpo


async def _erp(
    metodo: str, rota: str, params: list[tuple[str, str]] | None = None
) -> httpx.Response:
    url = get_settings().erp_interno_url.rstrip("/") + rota
    cabecalhos = {"X-ERP-Actor": mov.ATOR_ERP, "X-ERP-Role": "user"}
    if metodo == "POST":
        cabecalhos |= {"X-ERP-Local": "1", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(
            timeout=mov.TIMEOUT_ERP, transport=mov._TRANSPORTE_ERP
        ) as client:
            return await client.request(
                metodo,
                url,
                params=params,
                headers=cabecalhos,
                content=b"{}" if metodo == "POST" else None,
            )
    except httpx.HTTPError as e:
        logger.warning("estoque_anuncios.erp_fora", rota=rota, erro=type(e).__name__)
        raise mov.ErpForaError from None


async def ler(
    nome: str, params: list[tuple[str, str]], cerca: Cerca | None = None
) -> tuple[int, Any]:
    """(status, corpo) da leitura `nome` no ERP, com os mesmos parâmetros que a tela mandou e a
    cerca da equipe (a lista e a Produto x Anúncio). O 422 do ERP (filtro que ele não aceita)
    volta como veio; o resto que não é 200 = ERP fora."""
    if nome == "lista":
        params = cercar_pedido(params, cerca)
    r = await _erp("GET", LEITURAS[nome], params)
    status, corpo = _resposta(r, LEITURAS[nome], aceitos=(200, 422))
    if status == 200 and nome == "lista":
        corpo = cortar_lista(corpo, cerca)
    elif status == 200 and nome == "produto-anuncio":
        corpo = cortar_produto_anuncio(corpo, cerca)
    return status, corpo


async def pedir_releitura() -> tuple[int, Any]:
    """Pede ao ERP a releitura da cópia dos anúncios (só o DaVinci é lido)."""
    r = await _erp("POST", RELEITURA)
    return _resposta(r, RELEITURA, aceitos=(200, 202))


def _resposta(r: httpx.Response, rota: str, *, aceitos: tuple[int, ...]) -> tuple[int, Any]:
    if r.status_code not in aceitos:
        logger.warning("estoque_anuncios.erp_resposta", rota=rota, status=r.status_code)
        raise mov.ErpForaError
    try:
        return r.status_code, r.json()
    except ValueError:
        raise mov.ErpForaError from None


def _numero(valor: Any) -> float | int | None:
    if valor is None:
        return None
    try:
        return mov._num(mov._dec(valor))
    except Exception:  # noqa: BLE001 — número que o ERP mandou torto: saldo desconhecido
        return None


async def catalogo() -> list[dict[str, Any]]:
    """Os produtos e kits do Estoque (ativos e inativos, nunca os excluídos) no formato que as
    abas leem do `state.products` do ERP: código, nome, tipo, categoria, situação e um saldo só
    (o da coluna Estoque da lista Produtos)."""
    _status, dados = _resposta(
        await _erp("GET", CATALOGO, [("situacao", "todas"), ("saldos", "true")]),
        CATALOGO,
        aceitos=(200,),
    )
    produtos = dados.get("produtos") if isinstance(dados, dict) else None
    if not isinstance(produtos, list):
        raise mov.ErpForaError
    out = []
    for p in produtos:
        if not isinstance(p, dict) or not isinstance(p.get("sku"), str):
            raise mov.ErpForaError
        out.append(
            {
                "sku": p["sku"],
                "name": p.get("nome") or "",
                "kind": "kit" if p.get("kit") else "simple",
                # O nome da categoria (product-number.js: a mala e o eletro sem tag).
                "category_name": p.get("categoria") or "",
                "details": {"status": p.get("situacao") or "active"},
                "balances": [
                    {
                        "in_total": True,
                        "available": _numero(p.get("disponivel")),
                        "physical": _numero(p.get("fisico")),
                        "reserved": _numero(p.get("reserva")),
                    }
                ],
            }
        )
    return out
