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
  - nada aqui chama loja nem o sistema de pedidos. A única gravação é a do "Alterar cliente e
    endereço" (M-883, `alterar_comprador`), na leitura do comprador que o ERP guarda: a conta, a
    etiqueta e a nota seguem com o dado da conta.

As leituras do ERP ficam 60 s na memória DESTE processo (nunca no Redis: têm CPF, endereço e
telefone de cliente). A máscara, os botões e as alterações são calculados a cada pedido.
"""

from __future__ import annotations

import asyncio
import re
import time
from contextlib import nullcontext
from typing import Any
from uuid import UUID

import httpx
import structlog
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app.config import get_settings
from app.models import AtendimentoConversa, AtendimentoPedidoComprador, User, UserRole
from app.services import erp_acesso, pedido_alteracoes, pedidos_consulta
from app.services.atendimento import painel
from app.services.atendimento.cliente import SEM_PAGAMENTO
from app.services.atendimento.constantes import PLATAFORMAS_EXTERNAS
from app.services.atendimento.etiqueta_fatos import (
    PedidoBling,
    chaves_do_pedido,
    pedido_bling,
    pedido_bling_da_conversa,
)
from app.services.atendimento.pedidos_comprador import status_texto
from app.services.equipes import equipes_do_cadastro
from app.services.quem_fez import nomes_por_chave, traduzir

logger = structlog.get_logger(__name__)

SEM_PEDIDO = "sem_pedido"
AGUARDANDO_PAGAMENTO = "aguardando_pagamento"
FORA_DO_SISTEMA = "fora_do_sistema"
NAO_ENCONTRADO = "nao_encontrado"
ERP_FORA = "erp_fora"
SEM_VENDA = "sem_venda"  # só da Garantia (M-902): o caso do SAC ainda sem a venda
TEXTOS = {
    SEM_PEDIDO: "Conversa sem pedido.",
    AGUARDANDO_PAGAMENTO: "Pedido aguardando pagamento.",
    FORA_DO_SISTEMA: "Pedido ainda não chegou ao sistema.",
    NAO_ENCONTRADO: "Pedido não encontrado.",
    ERP_FORA: "Não foi possível ler agora.",
    SEM_VENDA: "Venda não reconhecida.",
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


def esquecer(conversa_id: UUID, numero: str) -> None:
    """A próxima leitura desta conversa, e das outras do mesmo pedido (o chat e o e-mail), vai ao
    ERP: quem corrige o cliente chama."""
    for chave in [k for k in _MEMORIA if k[0] == conversa_id or k[1] == numero]:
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


def _correcoes(detalhe: dict) -> list[dict]:
    return [x for x in detalhe.get("edits") or [] if isinstance(x, dict)]


def _partes_do_comprador(
    linha: dict, resumo: dict, detalhe: dict, inteiro: bool, nomes: dict[str, str] | None = None
) -> dict[str, Any]:
    """Dados do cliente, Endereço de entrega e Dados adicionais. `inteiro` False (quem não tem
    Pedidos): o CPF, a rua, o número, o complemento, o telefone e o fim do CEP não saem daqui.
    `nomes` (`nomes_por_chave`): o "Corrigido à mão" vem do ERP com o e-mail e sai com o nome."""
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
            # Sem a reserva de cima: o "Alterar cliente" parte do que está guardado mesmo.
            "nome_guardado": _texto(b.get("name")),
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
                    "quem": traduzir(_texto(x.get("actor")), nomes or {}),
                    "quando": _texto(x.get("at")),
                    "campos": [str(c) for c in x.get("fields") or []],
                }
                for x in _correcoes(detalhe)
            ],
        },
    }


async def _pode_nos_produtos(session: AsyncSession, user: User, numero: str) -> bool:
    """Quem mexe nos produtos deste pedido: a régua das rotas de `routers/pedido_alteracoes`
    (a equipe pelo cadastro de agora, M-925)."""
    await equipes_do_cadastro(session)
    if not erp_acesso.altera_produtos_do_pedido(user):
        return False
    if user.role == UserRole.ADMIN:
        return True
    try:
        # 17/12/2026: a mesma cerca do Alterar (quem faz a devolução pelos grupos: a tag só no
        # envio).
        return numero in await pedidos_consulta.numeros_na_cerca(
            session, user, [numero], sem_tag_de_quem_devolve=True
        )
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


# O estoque é a última coisa da ficha, e a única que espera o ERP com o resto já pronto.
ESPERA_DO_ESTOQUE_S = 5.0
# As leituras que passaram do tempo e seguem até o fim (a tarefa sem referência seria recolhida).
_ESTOQUE_EM_SEGUNDO_PLANO: set[asyncio.Task] = set()


class _SoltaACadaLeitura(AsyncSession):
    """A sessão da leitura do estoque. A conta (`pedido_alteracoes.estoque_do_pedido`) lê o banco e
    vai ao ERP (o saldo, depois a reserva) alternando: aqui cada consulta devolve a conexão ao
    acabar, com as linhas já lidas, e a espera não segura nenhuma. Só para leitura."""

    async def execute(self, *args: Any, **kw: Any) -> Any:
        lidas = (await super().execute(*args, **kw)).freeze()
        await self.commit()
        return lidas()

    async def scalar(self, *args: Any, **kw: Any) -> Any:
        return (await self.execute(*args, **kw)).scalar()

    async def scalars(self, *args: Any, **kw: Any) -> Any:
        return (await self.execute(*args, **kw)).scalars()

    async def flush(self, *args: Any, **kw: Any) -> None:  # o token que a conta do Bling renovou
        await self.commit()

    def begin_nested(self) -> Any:  # nada a desfazer: sem SAVEPOINT, que seguraria a conexão
        return nullcontext()


async def _estoque_da_ficha(p: pedido_alteracoes.PedidoNoSistema) -> dict[str, Any]:
    """O "estoque N" de cada produto, em até `ESPERA_DO_ESTOQUE_S`. Passou disso: os dois None (a
    tela não mostra o estoque) e a leitura termina sozinha, numa sessão própria. Nunca é cortada:
    fora do Ligado, a conta fala com o Bling, e cortar a renovação do token no meio perderia o
    token novo (o velho já não vale) e trancaria a conta."""

    async def ler() -> dict[str, Any]:
        async with _SoltaACadaLeitura(db.engine, expire_on_commit=False) as propria:
            return await pedido_alteracoes._estoque_para_a_tela(propria, p)

    tarefa = asyncio.create_task(ler())
    _ESTOQUE_EM_SEGUNDO_PLANO.add(tarefa)
    tarefa.add_done_callback(_ESTOQUE_EM_SEGUNDO_PLANO.discard)
    try:
        return await asyncio.wait_for(asyncio.shield(tarefa), ESPERA_DO_ESTOQUE_S)
    except TimeoutError:
        logger.info("ficha_pedido.estoque_demorou", numero=p.numero)
        return {i["sku"]: {"disponivel": None, "falta": None} for i in p.itens}


async def _montar(
    session: AsyncSession,
    pedido: PedidoBling,
    venda: dict[str, Any],
    user: User,
    *,
    so_leitura: bool = False,
) -> dict[str, Any]:
    """`so_leitura` (a Garantia, M-902): nenhum botão, nem para o administrador, e por isso nem o
    porquê de não alterar nem o estoque. A máscara e o frete da plataforma são os de sempre."""
    from app.routers.pedido_frete import frete_da_conciliacao

    numero = pedido.numero
    linha, resumo, detalhe = venda["linha"], venda["resumo"], venda["detalhe"]
    inteiro = erp_acesso.liberado(user)
    # A cópia (a conta que o ERP não lê): a tela Pedidos não oferece mudança nenhuma nela.
    copia = bool(linha.get("source") or linha.get("copia"))
    pode = not so_leitura and not copia and await _pode_nos_produtos(session, user, numero)
    alt = await pedido_alteracoes.consultar(
        session, numero, pode=pode, pode_incluir_tirar=pode, ler_estoque=False
    )

    if alt["sem_produto"]:
        # 17/12/2026, o pedido fake: a lixeira deixou o pedido sem produto da venda. Sem item no
        # espelho o ERP devolve a lista da venda na loja; vale o espelho: da venda, nenhum
        # produto (só os que o Incluir pôs depois, pelas alterações) e os totais do espelho —
        # Produtos e Desconto = os incluídos (0 sem nenhum) e o total que ficou (o frete), o
        # mesmo da tela Pedidos (pvTotais) e do Faturamento.
        itens = await produtos_com_alteracoes(session, [], alt["alteracoes"])
        produtos = alt["produtos_sem_produto"] or 0.0
        t = {"produtos": produtos, "desconto": produtos, "total": alt["total_sem_produto"]}
    else:
        itens = await produtos_com_alteracoes(
            session, resumo.get("produtos") or [], alt["alteracoes"]
        )
        t = totais_com_alteracoes(resumo.get("totais") or {}, alt["alteracoes"])
    nomes = await nomes_por_chave(
        session, (_texto(x.get("actor")) for x in _correcoes(detalhe or {}))
    )
    ficha_da_venda = detalhe or {}
    plataforma = _texto(resumo.get("plataforma"))
    canal = _texto(linha.get("channel"))
    ficha = {
        "estado": "ficha",
        "numero": numero,
        "numero_loja": _texto(linha.get("number")),
        "cliente": None,
        "endereco": None,
        "adicionais": None,
        **(_partes_do_comprador(linha, resumo, detalhe, inteiro, nomes) if detalhe else {}),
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
        "estoque": None,
        "pode_alterar_cliente": not so_leitura and inteiro and detalhe is not None,
    }
    # Por último, depois de toda leitura do banco e com a conexão solta: o ERP pode demorar.
    if alt["pode_alterar"]:
        p = await pedido_alteracoes.pedido_no_sistema(session, numero)
        await session.commit()
        if p is not None:
            ficha["estoque"] = await _estoque_da_ficha(p)
    return ficha


async def _ler_e_montar(
    session: AsyncSession,
    conversa_id: UUID,
    pedido: PedidoBling,
    *,
    user: User,
    atualizar: bool,
    so_leitura: bool = False,
) -> dict[str, Any]:
    """A venda do pedido no ERP e a ficha dela: o trecho comum da Caixa e da Garantia."""
    # Nada foi escrito: solta a conexão do banco antes da ida ao ERP
    # (`expire_on_commit=False` — a conversa, o pedido e a pessoa continuam lidos).
    await session.commit()
    try:
        venda = await ler_venda(conversa_id, pedido.numero, atualizar=atualizar)
    except pedidos_consulta.ErpForaError:
        return sem_ficha(ERP_FORA)
    if venda is None:
        return sem_ficha(NAO_ENCONTRADO)
    return await _montar(session, pedido, venda, user, so_leitura=so_leitura)


async def ficha_da_garantia(
    session: AsyncSession,
    conversa_id: UUID,
    numero: str,
    *,
    user: User,
    atualizar: bool = False,
) -> dict[str, Any]:
    """A ficha da Caixa, só para ler, do pedido `numero` (`Garantia.pedido_bling`) da venda ligada
    ao caso do SAC (M-902). Quem chama já conferiu que a pessoa vê o caso: o ERP não tem cerca."""
    pedido = await pedido_bling(session, numero)
    # A busca também acha pelo nº na loja: o pedido de outra venda não serve.
    if pedido is None or pedido.numero != numero:
        return sem_ficha(FORA_DO_SISTEMA)
    return await _ler_e_montar(
        session, conversa_id, pedido, user=user, atualizar=atualizar, so_leitura=True
    )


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
    return await _ler_e_montar(session, conversa.id, pedido, user=user, atualizar=atualizar)


# ── "Alterar cliente e endereço" (M-883) ──────────────────────────────────

ROTA_COMPRADOR = "/api/erp-local/store-sales/comprador"
NAO_GUARDOU = "Não foi possível guardar agora. Nada mudou."
TIRE_A_MASCARA = "Tire a máscara: digite o dado inteiro."
PEDIDO_MUDOU = "O pedido da conversa mudou. Nada foi guardado."


class CompradorRecusadoError(Exception):
    """A correção não foi guardada: o código HTTP, o código da recusa e a frase da tela."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


def _ator(user: User) -> str:
    """Quem salvou, como o portão do ERP o apresenta (routers/erp_gate.py): é o nome que fica no
    "Corrigido à mão". Cabeçalho HTTP é só ASCII: o e-mail fora disso vai pelo id. Quem não tem
    e-mail vai pelo open_id ("usuario:<uuid>", M-950)."""
    email = (user.email or "").strip()
    if not email:
        return user.open_id
    return email if email.isascii() else str(user.id)


async def _gravar_no_erp(corpo: dict[str, Any], ator: str) -> dict[str, Any]:
    """O POST do comprador no ERP, pela rede interna e com o papel de administrador: no "user" das
    leituras o ERP só deixa ler. Quem chega aqui já passou por `erp_acesso.liberado`, a régua do
    portão da tela Pedidos."""
    try:
        async with httpx.AsyncClient(
            base_url=get_settings().erp_interno_url,
            timeout=pedidos_consulta.TIMEOUT_ERP,
            transport=pedidos_consulta._TRANSPORTE_ERP,
            headers={"X-ERP-Local": "1", "X-ERP-Role": "admin", "X-ERP-Actor": ator},
        ) as erp:
            r = await erp.post(ROTA_COMPRADOR, json=corpo)
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("ficha_comprador.erp_fora", erro=type(e).__name__)
        raise CompradorRecusadoError(503, "erp_fora", NAO_GUARDOU) from None
    if r.status_code in (404, 422) and isinstance(dados, dict) and dados.get("message"):
        raise CompradorRecusadoError(
            r.status_code, str(dados.get("code") or "recusado"), str(dados["message"])
        )
    if r.status_code != 200 or not isinstance(dados, dict):
        logger.warning("ficha_comprador.erp_resposta", status=r.status_code)
        raise CompradorRecusadoError(503, "erp_fora", NAO_GUARDOU)
    return dados


async def alterar_comprador(
    session: AsyncSession,
    conversa: AtendimentoConversa,
    *,
    user: User,
    buyer: dict[str, Any],
    recipient: dict[str, Any],
    numero: str | None = None,
) -> dict[str, Any]:
    """Guarda no ERP o cliente e o endereço de entrega corrigidos à mão e devolve a ficha relida,
    com `changed` (os nomes dos campos que mudaram; vazio = nada mudou).

    A venda é a da conversa, achada aqui: nada do canal, da conta ou do número vem do navegador. As
    chaves, o tamanho e o asterisco quem confere é o ERP; o "•" é a máscara DAQUI, recusada antes
    de sair. `numero` é o pedido da ficha em que a pessoa digitou: outro = 409, sem gravar o
    endereço de uma compra na outra. Recusa: `CompradorRecusadoError`. Quem chama confere
    `erp_acesso.liberado`."""
    if any(OCULTO[0] in str(v) for lado in (buyer, recipient) for v in lado.values()):
        raise CompradorRecusadoError(422, "mascara", TIRE_A_MASCARA)
    pedido = None
    if conversa.plataforma not in PLATAFORMAS_EXTERNAS:
        pedido = await pedido_bling_da_conversa(session, conversa)
    if numero and pedido is not None and pedido.numero != numero:
        raise CompradorRecusadoError(409, "pedido_mudou", PEDIDO_MUDOU)
    await session.commit()  # nada foi escrito: solta a conexão antes da ida ao ERP
    try:
        linha = await linha_da_venda(pedido.numero) if pedido is not None else None
    except pedidos_consulta.ErpForaError:
        raise CompradorRecusadoError(503, "erp_fora", NAO_GUARDOU) from None
    if pedido is None or linha is None:
        raise CompradorRecusadoError(404, NAO_ENCONTRADO, TEXTOS[NAO_ENCONTRADO])
    try:
        feito = await _gravar_no_erp(
            {
                "channel": linha.get("channel"),
                "store": linha.get("store_id"),
                "number": linha.get("number"),
                "buyer": buyer,
                "recipient": recipient,
            },
            _ator(user),
        )
    finally:
        # Também na falha: se o ERP guardou e a resposta se perdeu, a próxima leitura mostra.
        esquecer(conversa.id, pedido.numero)
    ficha = await ficha_da_conversa(session, conversa, user=user, atualizar=True)
    return {**ficha, "changed": [str(c) for c in feito.get("changed") or []]}
