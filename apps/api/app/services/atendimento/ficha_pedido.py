"""Atendimento › Caixa: a ficha do pedido, a mesma da tela Pedidos (M-882, 14/12/2026).

O dono: a ficha da tela Pedidos (o painel "Pedido N") vai para o painel da direita da Caixa. Quem
monta lá é o navegador, com quatro leituras (erp_local/static/pedidos2-paineis.js, pvLerResumo e
pvResumoHtml): o resumo e a ficha da venda no ERP, o frete da Conciliação e as ALTERAÇÕES do
DaVinci. Aqui a conta é a mesma, feita no SERVIDOR, porque a Caixa é de quem nem sempre tem a tela
Pedidos: o navegador dela não chega no ERP e o CPF, a rua e o telefone saem já mascarados para quem
não tem Pedidos (`erp_acesso.liberado`). O dado inteiro nunca chega ao navegador dessa pessoa.

  - a venda: o pedido da conversa (`pedido_bling_da_conversa`) → a linha dele na lista do ERP →
    o canal, a conta e o número, a chave com que a tela Pedidos abre a ficha;
  - sem margem e sem brinde: a margem saiu da exibição e o brinde é da aba Cupom;
  - só leitura. Nada aqui chama loja nem o sistema de pedidos.

As leituras do ERP ficam 60 s na memória DESTE processo (nunca no Redis: têm CPF, endereço e
telefone de cliente). A máscara, os botões e as alterações são calculados a cada pedido.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoConversa, AtendimentoPedidoComprador, User, UserRole
from app.services import erp_acesso, pedido_alteracoes, pedidos_consulta
from app.services.atendimento import painel
from app.services.atendimento.cliente import SEM_PAGAMENTO
from app.services.atendimento.constantes import PLATAFORMAS_EXTERNAS
from app.services.atendimento.etiqueta_fatos import (
    PedidoBling,
    chaves_do_pedido,
    pedido_bling_da_conversa,
)
from app.services.atendimento.pedidos_comprador import status_texto

logger = structlog.get_logger(__name__)

SEM_PEDIDO = "sem_pedido"
AGUARDANDO_PAGAMENTO = "aguardando_pagamento"
FORA_DO_SISTEMA = "fora_do_sistema"
NAO_ENCONTRADO = "nao_encontrado"
ERP_FORA = "erp_fora"
TEXTOS = {
    SEM_PEDIDO: "Conversa sem pedido.",
    AGUARDANDO_PAGAMENTO: "Pedido aguardando pagamento.",
    FORA_DO_SISTEMA: "Pedido ainda não chegou ao sistema.",
    NAO_ENCONTRADO: "Pedido não encontrado.",
    ERP_FORA: "Não foi possível ler agora.",
}

OCULTO = "•••"
CPF_OCULTO = "•••.•••.•••-••"

# Como a venda sai, nas palavras da tela (store-sales.js, saleLogistica).
_FULL = "Full (estoque na loja)"
_LOGISTICA = {
    "MERCHANT": "Envio pelo vendedor",
    "SELLER": "Envio pelo vendedor",
    "FULFILLMENT": _FULL,
    "FULL": _FULL,
    "FBA": _FULL,
    "PLATFORM": _FULL,
}


def sem_ficha(motivo: str, **extra: Any) -> dict[str, Any]:
    """A resposta de quem não tem ficha: sempre 200, com o porquê e a frase da tela."""
    return {"estado": "sem_ficha", "motivo": motivo, "texto": TEXTOS[motivo], **extra}


# ── A leitura no ERP (60 s de memória) ────────────────────────────────────

MEMORIA_S = 60.0
_MEMORIA_MAX = 500
# {(conversa, pedido): (vence, {"linha", "resumo", "detalhe"})}. Tem dado pessoal: só na memória.
_MEMORIA: dict[tuple[UUID, str], tuple[float, dict[str, Any]]] = {}


def esquecer(conversa_id: UUID) -> None:
    """A próxima leitura desta conversa vai ao ERP (quem corrige o cliente chama)."""
    for chave in [k for k in _MEMORIA if k[0] == conversa_id]:
        _MEMORIA.pop(chave, None)


def _guardar(chave: tuple[UUID, str], venda: dict[str, Any]) -> None:
    agora = time.monotonic()
    for velha in [k for k, (vence, _) in _MEMORIA.items() if vence <= agora]:
        _MEMORIA.pop(velha, None)
    while len(_MEMORIA) >= _MEMORIA_MAX:
        _MEMORIA.pop(next(iter(_MEMORIA)))
    _MEMORIA[chave] = (agora + MEMORIA_S, venda)


async def linha_da_venda(numero: str) -> dict[str, Any] | None:
    """A linha do pedido na lista do ERP (a da tela Pedidos): dela saem o canal, a conta e o número
    que abrem a ficha. None = o ERP não tem esse pedido. ERP fora: `ErpForaError`."""
    try:
        dados = await pedidos_consulta._postar(pedidos_consulta.ROTA_LISTA, {"numeros": [numero]})
    except pedidos_consulta.FiltroInvalidoError:
        raise pedidos_consulta.ErpForaError from None
    itens = dados.get("items")
    if not isinstance(itens, list):
        raise pedidos_consulta.ErpForaError
    return next(
        (i for i in itens if isinstance(i, dict) and str(i.get("bling_number") or "") == numero),
        None,
    )


async def ler_venda(
    conversa_id: UUID, numero: str, *, atualizar: bool = False
) -> dict[str, Any] | None:
    """{"linha", "resumo", "detalhe"} do pedido no ERP; None = o pedido não está lá.

    `detalhe` None = a venda da cópia (a conta que o ERP não lê: sem comprador, sem endereço)."""
    chave = (conversa_id, numero)
    guardada = _MEMORIA.get(chave)
    if not atualizar and guardada is not None and guardada[0] > time.monotonic():
        return guardada[1]
    linha = await linha_da_venda(numero)
    if linha is None:
        return None
    onde = {
        "channel": str(linha.get("channel") or ""),
        "store": str(linha.get("store_id") or ""),
        "number": str(linha.get("number") or ""),
    }
    resumo, detalhe = await asyncio.gather(
        pedidos_consulta._ler(pedidos_consulta.ROTA_RESUMO, onde),
        pedidos_consulta._ler(pedidos_consulta.ROTA_DETALHE, onde),
    )
    if resumo is None:
        return None
    venda = {"linha": linha, "resumo": resumo, "detalhe": detalhe}
    _guardar(chave, venda)
    return venda


# ── Os produtos e os totais com as alterações (pvJaNaLista, pvProdutos, pvTotais) ──


def _num(valor: Any) -> float | None:
    """O número do ERP ("639.73", a quantidade "1,5") ou None."""
    if valor is None or valor == "" or isinstance(valor, bool):
        return None
    try:
        return float(str(valor).replace(",", "."))
    except ValueError:
        return None


def _chave(sku: Any) -> str:
    return str(sku or "").lower()


def _mesmo(a: Any, b: Any) -> bool:
    return _chave(a) == _chave(b)


def ja_na_lista(itens: list[dict], alteracoes: list[dict]) -> int:
    """Quantas alterações (da mais antiga para a mais nova) a lista do ERP JÁ traz.

    Pedido 261211JGHN7BQP (14/12/2026): reaplicar todas por cima apagava o produto. Acha-se até onde
    a lista já está de acordo: cada código mexido presente ou ausente conforme a ÚLTIMA alteração
    dele até ali."""
    na_lista = {_chave(i["sku"]) for i in itens}
    fica: dict[str, bool] = {}
    ate = 0
    for k, a in enumerate(alteracoes):
        if a["tipo"] == "produto_trocado":
            if not a.get("sku_depois"):
                continue
            if a.get("sku_antes"):
                fica[_chave(a["sku_antes"])] = False
            fica[_chave(a["sku_depois"])] = True
        elif a["tipo"] == "produto_incluido":
            if not a.get("sku_depois"):
                continue
            fica[_chave(a["sku_depois"])] = True
        elif a["tipo"] == "produto_removido":
            if not a.get("sku_antes"):
                continue
            fica[_chave(a["sku_antes"])] = False
        else:
            continue
        if all((sku in na_lista) == dentro for sku, dentro in fica.items()):
            ate = k + 1
    return ate


async def _do_cadastro(
    session: AsyncSession, sku: str, quantidade: float | None
) -> tuple[str | None, list[dict]]:
    """(nome, peças) do código no cadastro: o trocado e o incluído que o ERP ainda não traz."""
    produto = (await painel._produtos_por_sku(session, [sku])).get(_chave(sku))
    if produto is None:
        return None, []
    pecas = []
    if produto.bling_product_id:
        for c in await painel._componentes(session, int(produto.bling_product_id), None):
            pecas.append(
                {
                    "sku": c["sku"],
                    "nome": c["nome"],
                    "quantidade": c["quantidade_por_kit"] * (quantidade or 1),
                }
            )
    return produto.name, pecas


def _produto(p: dict) -> dict[str, Any]:
    pecas = [c for c in p.get("componentes") or [] if isinstance(c, dict)]
    return {
        "sku": str(p.get("sku") or "") or None,
        "nome": p.get("nome") or None,
        "quantidade": _num(p.get("quantidade")),
        "valor_total": _num(p.get("valor_total")),
        "componentes": [
            {
                "sku": c.get("sku") or None,
                "nome": c.get("nome") or None,
                "quantidade": _num(c.get("quantidade")),
            }
            for c in pecas
        ],
    }


async def produtos_com_alteracoes(
    session: AsyncSession, produtos: list[dict], alteracoes: list[dict]
) -> list[dict]:
    """Os produtos do pedido: os do resumo do ERP e, por cima, só as alterações que ele ainda não
    traz. `alteracoes` como a rota as manda (a mais nova primeiro)."""
    itens = [_produto(p) for p in produtos if isinstance(p, dict)]
    ordem = list(reversed(alteracoes))
    for a in ordem[ja_na_lista(itens, ordem) :]:
        antes, depois = a.get("sku_antes"), a.get("sku_depois")
        if a["tipo"] == "produto_trocado":
            item = next((i for i in itens if _mesmo(i["sku"], antes)), None)
            if item is None or not depois:
                continue
            nome, pecas = await _do_cadastro(session, depois, item["quantidade"])
            item.update(sku=depois, nome=a.get("nome_depois") or nome or depois, componentes=pecas)
        elif a["tipo"] == "produto_incluido":
            if not depois or any(_mesmo(i["sku"], depois) for i in itens):
                continue
            quantidade = _num(a.get("quantidade"))
            quantidade = 1.0 if quantidade is None else quantidade
            valor = _num(a.get("valor"))
            nome, pecas = await _do_cadastro(session, depois, quantidade)
            itens.append(
                {
                    "sku": depois,
                    "nome": a.get("nome_depois") or nome or depois,
                    "quantidade": quantidade,
                    "valor_total": 0.01 if valor is None else valor,
                    "componentes": pecas,
                }
            )
        elif a["tipo"] == "produto_removido":
            k = next((n for n, i in enumerate(itens) if _mesmo(i["sku"], antes)), None)
            if k is None:
                continue
            saiu = itens.pop(k)
            recebe = next((i for i in itens if _mesmo(i["sku"], a.get("sku_recebe"))), None)
            valor = saiu["valor_total"]
            valor = _num(a.get("valor")) if valor is None else valor
            if recebe is not None and valor is not None and recebe["valor_total"] is not None:
                recebe["valor_total"] = round(recebe["valor_total"] + valor, 2)
    return itens


def totais_com_alteracoes(totais: dict, alteracoes: list[dict]) -> dict[str, float | None]:
    """{"produtos", "desconto", "total"}: cada produto incluído soma o valor dele aos Produtos e ao
    Desconto; o total da venda não muda. O incluído que saiu sem ninguém receber deixa de somar; o
    que foi trocado segue somando com o código novo."""
    t = {campo: _num(totais.get(campo)) for campo in ("produtos", "desconto", "total")}
    de: dict[str, float] = {}
    extra = 0.0
    for a in reversed(alteracoes):
        antes, depois = _chave(a.get("sku_antes")), _chave(a.get("sku_depois"))
        if a["tipo"] == "produto_incluido":
            valor = _num(a.get("valor")) or 0.0
            extra += valor
            de[depois] = de.get(depois, 0.0) + valor
        elif a["tipo"] == "produto_trocado" and depois and antes in de:
            valor = de.pop(antes)
            de[depois] = de.get(depois, 0.0) + valor
        elif a["tipo"] == "produto_removido" and antes in de:
            valor = de.pop(antes)
            if not a.get("sku_recebe"):
                extra -= valor
    extra = round(extra, 2)
    if extra and t["produtos"] is not None:
        t["produtos"] = round(t["produtos"] + extra, 2)
        t["desconto"] = round((t["desconto"] or 0.0) + extra, 2)
    return t


# ── O que sai para a tela ─────────────────────────────────────────────────


def _texto(valor: Any) -> str | None:
    """O texto sem as pontas; vazio = None (a tela mostra "—")."""
    limpo = str(valor).strip() if valor is not None else ""
    return limpo or None


def _logistica(fulfilled_by: Any) -> str | None:
    partes = [p for p in str(fulfilled_by or "").split(", ") if p]
    return ", ".join(_LOGISTICA.get(p.upper(), p) for p in partes) or None


def _oculto(valor: str | None, mascara: str = OCULTO) -> str | None:
    """A máscara só onde há valor: o vazio continua vazio ("—"), senão pareceria haver dado."""
    return mascara if valor else None


def _cep_oculto(cep: str | None) -> str | None:
    if not cep:
        return None
    digitos = re.sub(r"\D", "", cep)
    return f"{digitos[:5]}-{OCULTO}" if len(digitos) == 8 else OCULTO


def _partes_do_comprador(linha: dict, resumo: dict, detalhe: dict, inteiro: bool) -> dict[str, Any]:
    """Dados do cliente, Endereço de entrega e Dados adicionais. `inteiro` False (quem não tem
    Pedidos): o CPF, a rua, o número, o complemento, o telefone e o fim do CEP não saem daqui."""
    b = detalhe.get("buyer") or {}
    e = detalhe.get("recipient") or {}
    documento = _texto(b.get("document"))
    endereco = {
        "nome": _texto(e.get("name")),
        "cep": _texto(e.get("postal_code")),
        "uf": _texto(e.get("state")),
        "cidade": _texto(e.get("city")),
        "bairro": _texto(e.get("district")),
        "endereco": _texto(e.get("street")),
        "numero": _texto(e.get("number")),
        "complemento": _texto(e.get("complement")),
        "telefone": _texto(e.get("phone")),
    }
    if not inteiro:
        documento = _oculto(documento, CPF_OCULTO)
        endereco["cep"] = _cep_oculto(endereco["cep"])
        for campo in ("endereco", "numero", "complemento", "telefone"):
            endereco[campo] = _oculto(endereco[campo])
    nome = b.get("name") or (resumo.get("cliente") or {}).get("nome") or linha.get("buyer")
    return {
        "cliente": {
            "nome": _texto(nome),
            "documento": documento,
            "conta": _texto(linha.get("store")),
            "situacao_na_conta": _texto(detalhe.get("status")),
        },
        "endereco": endereco,
        "adicionais": {
            "guardado_em": _texto(detalhe.get("captured_at")),
            "falta": ", ".join(str(m) for m in detalhe.get("missing") or []) or "Nada",
            "corrigido": [
                {
                    "quem": _texto(x.get("actor")),
                    "quando": _texto(x.get("at")),
                    "campos": [str(c) for c in x.get("fields") or []],
                }
                for x in detalhe.get("edits") or []
                if isinstance(x, dict)
            ],
        },
    }


async def _pode_nos_produtos(session: AsyncSession, user: User, numero: str) -> bool:
    """Quem mexe nos produtos deste pedido: a régua das rotas de `routers/pedido_alteracoes`."""
    if not erp_acesso.altera_produtos_do_pedido(user):
        return False
    if user.role == UserRole.ADMIN:
        return True
    try:
        return numero in await pedidos_consulta.numeros_na_cerca(session, user, [numero])
    except HTTPException:  # 403 no_stock_tag: sem tag de estoque não há pedido dela
        return False


async def _nao_pago(session: AsyncSession, conversa: AtendimentoConversa) -> dict | None:
    """O pedido que a loja tem e o sistema ainda não, por falta de pagamento (o índice de pedidos
    por comprador da Caixa): o status, o total, a data e os itens que ele guarda."""
    if conversa.integration_id is None:
        return None
    p = AtendimentoPedidoComprador
    linhas = (
        await session.execute(
            select(p.status, p.total, p.criado_em, p.itens_resumo)
            .where(
                p.integration_id == conversa.integration_id,
                p.pedido.in_(chaves_do_pedido(conversa)),
            )
            .order_by(p.criado_em.desc().nulls_last())
        )
    ).all()
    for r in linhas:
        if (r.status or "").strip().lower() in SEM_PAGAMENTO:
            return {
                "status": status_texto(conversa.plataforma, r.status),
                "total": r.total,
                "criado_em": r.criado_em,
                "itens_resumo": _texto(r.itens_resumo),
            }
    return None


async def _montar(
    session: AsyncSession, pedido: PedidoBling, venda: dict[str, Any], user: User
) -> dict[str, Any]:
    from app.routers.pedido_frete import frete_da_conciliacao

    numero = pedido.numero
    linha, resumo, detalhe = venda["linha"], venda["resumo"], venda["detalhe"]
    inteiro = erp_acesso.liberado(user)
    # A cópia (a conta que o ERP não lê): a tela Pedidos não oferece mudança nenhuma nela.
    copia = bool(linha.get("source") or linha.get("copia"))
    pode = not copia and await _pode_nos_produtos(session, user, numero)
    alt = await pedido_alteracoes.consultar(session, numero, pode=pode, pode_incluir_tirar=pode)

    itens = await produtos_com_alteracoes(session, resumo.get("produtos") or [], alt["alteracoes"])
    t = totais_com_alteracoes(resumo.get("totais") or {}, alt["alteracoes"])
    ficha_da_venda = detalhe or {}
    plataforma = _texto(resumo.get("plataforma"))
    canal = _texto(linha.get("channel"))
    return {
        "estado": "ficha",
        "numero": numero,
        "numero_loja": _texto(linha.get("number")),
        "cliente": None,
        "endereco": None,
        "adicionais": None,
        **(_partes_do_comprador(linha, resumo, detalhe, inteiro) if detalhe else {}),
        "produtos": itens,
        "totais": {
            "itens": len(itens),
            "quantidades": sum(i["quantidade"] or 0 for i in itens),
            "produtos": t["produtos"],
            "frete": _num(ficha_da_venda.get("freight")),
            # Só de quem tem Pedidos, como GET /api/pedidos-venda/{numero}/frete.
            "ve_frete_plataforma": inteiro,
            "frete_plataforma": await frete_da_conciliacao(session, numero) if inteiro else None,
            "desconto": (
                t["desconto"] if t["desconto"] is not None else _num(ficha_da_venda.get("discount"))
            ),
            "total": t["total"] if t["total"] is not None else _num(linha.get("total")),
        },
        "alteracoes": [
            {c: a[c] for c in ("id", "data", "hora", "usuario", "texto")} for a in alt["alteracoes"]
        ],
        "detalhes": {
            "numero_pedido": _texto(linha.get("number")),
            "data_venda": _texto(linha.get("data")),
            "numero_loja_virtual": ", ".join(str(o) for o in ficha_da_venda.get("orders") or [])
            or None,
            "origem": _texto(linha.get("plataforma")) or plataforma,
            "situacao": _texto(await painel._nome_da_situacao(session, pedido.situacao)),
        },
        "transportador": {
            "logistica": _logistica(ficha_da_venda.get("fulfilled_by")),
            # Fora do cadastro de plataformas o ERP devolve o código do canal: sem serviço.
            "servico": f"Logística {plataforma}" if plataforma and plataforma != canal else None,
        },
        "pode_alterar": alt["pode_alterar"],
        # Sem permissão (e na cópia) a tela não explica nada: só não mostra os botões.
        "motivo": alt["motivo"] if pode else None,
        "aviso_nota": alt["aviso_nota"],
        "pode_incluir": alt["pode_incluir"],
        "pode_tirar": alt["pode_tirar"],
        "pode_tirar_o_unico": alt["pode_tirar_o_unico"],
        "incluidos": alt["incluidos"],
        "estoque": alt["estoque"],
        "pode_alterar_cliente": inteiro and detalhe is not None,
    }


async def ficha_da_conversa(
    session: AsyncSession, conversa: AtendimentoConversa, *, user: User, atualizar: bool = False
) -> dict[str, Any]:
    """O GET /conversas/{id}/ficha: `{"estado": "ficha", …}` ou `{"estado": "sem_ficha", "motivo",
    "texto"}`. `atualizar` relê o ERP na hora (pula os 60 s de memória)."""
    if conversa.plataforma in PLATAFORMAS_EXTERNAS or not chaves_do_pedido(conversa):
        return sem_ficha(SEM_PEDIDO)
    pedido = await pedido_bling_da_conversa(session, conversa)
    if pedido is None:
        nao_pago = await _nao_pago(session, conversa)
        if nao_pago is not None:
            return sem_ficha(AGUARDANDO_PAGAMENTO, **nao_pago)
        return sem_ficha(FORA_DO_SISTEMA)
    try:
        venda = await ler_venda(conversa.id, pedido.numero, atualizar=atualizar)
    except pedidos_consulta.ErpForaError:
        return sem_ficha(ERP_FORA)
    if venda is None:
        return sem_ficha(NAO_ENCONTRADO)
    return await _montar(session, pedido, venda, user)
