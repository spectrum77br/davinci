"""Como a leitura do robô do Mac se divide entre os centros de custo da conta (M-435 a M-437).

Só contas, sem banco; quem lê e grava é leituras.py. Conta de um centro só: tudo nele. Nas outras:

  • Amazon: item a item, pelo SKU. O que não é de item nenhum (anúncio sem SKU) fica em
    CENTRO_SO_CONTA.
  • Mercado Livre: Eletro pelo domínio ou pelo título do produto; o resto é Celular. A soma dos
    produtos pode não bater com o resumo do dia: o que vale é o resumo, na proporção dos produtos.
    Resumo com número e nenhum produto: os centros ficam sem número e o total em CENTRO_SO_CONTA.
  • TikTok: a venda e a comissão dos afiliados pela categoria; categoria de centro que a conta não
    tem, e o que sobrar do total, vão em CENTRO_FORA. Os outros números (e o Ads inteiro) só existem
    para a conta: CENTRO_SO_CONTA.

As partes somam o total: R$ ao centavo, contagem inteira.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.services.conferencia_shopee import classificacao, historico
from app.services.conferencia_shopee.contas_tabela import ContaTabela
from app.services.conferencia_shopee.vendas import (
    _CENTAVO,
    _centro_do_item,
    partes_do_pedido,
)
from app.services.departamento import departamento_do_centro

SO_CONTA, FORA = historico.CENTRO_SO_CONTA, historico.CENTRO_FORA

# Para onde vai o que sobra do total depois dos itens.
_RESTO = {"amazon": SO_CONTA, "tiktok": FORA}
_CATEGORIAS_TIKTOK = {"601739": "celular", "600942": "eletro", "824584": "mala"}
# Domínio sem o país na frente: "MLB-ELECTRIC_FRYERS" → "ELECTRIC_FRYERS".
_DOMINIO_ELETRO = re.compile(
    r"^ELECTRIC|(^|_)(FRYER|COFFEE|COOKER|COOKWARE|PAN|POT|SLUSH|OVEN|BLENDER|MIXER)S?(_|$)"
)

SEM_ITENS = "a leitura veio sem os itens e não dá para separar por centro de custo"
SEM_PRODUTOS = "sem a lista de produtos, o total ficou só na conta"


def eletro_no_ml(dominio: str | None, titulo: str | None) -> bool:
    dominio = (dominio or "").upper().rpartition("-")[2]
    if "AUDIO" not in dominio and _DOMINIO_ELETRO.search(dominio):
        return True
    titulo = classificacao.sem_acento(titulo)
    return bool(classificacao.TITULO_ELETRO.search(titulo)) or "cesto de vidro" in titulo


def _destino(conta: ContaTabela, item: Mapping[str, Any], eletro: Mapping[str, bool]) -> str:
    """O centro de custo do item."""
    chave = (item["chave"] or "").strip()
    if conta.plataforma == "tiktok":
        centros = {departamento_do_centro(c.nome): str(c.id) for c in conta.centros}
        return centros.get(_CATEGORIAS_TIKTOK.get(chave), FORA)
    if conta.plataforma == "ml":
        return str(_centro_do_item(conta, None, eletro_no_ml(chave, item["titulo"])))
    if not chave:
        return SO_CONTA
    return str(_centro_do_item(conta, chave, eletro.get(chave.lower(), False)))


def _partes(metrica: str, total: Decimal, pesos: Mapping[str, Decimal]) -> dict[str, Decimal]:
    # partes_do_pedido divide em centavos: a contagem vai ÷ 100 e volta inteira.
    escala = 1 if metrica in historico._EM_REAIS else 100
    partes = partes_do_pedido(total / escala, list(pesos.values()))
    return {centro: parte * escala for centro, parte in zip(pesos, partes, strict=True)}


def dividir(
    conta: ContaTabela, canal: str, bloco: Mapping[str, Any], eletro: Mapping[str, bool]
) -> tuple[dict[str, dict[str, Decimal]], str | None]:
    """({centro: {métrica: número}}, o motivo do que ficou sem número) de um dia de um canal.

    `bloco` é o do contrato (routers/marketing_conferencia_leituras); `eletro`, o SKU → eletro? da
    Amazon. Vem uma linha por centro da conta, mais a de CENTRO_SO_CONTA, com zero no que ficou sem
    movimento: senão a releitura soma em dobro. Métrica que não está na linha = não lida. Sem linha
    nenhuma = não dá para gravar o dia."""
    totais = {m: Decimal(str(v)) for m, v in bloco["total"].items() if v is not None}
    ids = [str(c.id) for c in conta.centros]
    if len(ids) == 1:
        return {ids[0]: totais, SO_CONTA: dict.fromkeys(totais, Decimal(0))}, None
    tiktok = conta.plataforma == "tiktok"
    so_da_conta = tiktok and canal == historico.ADS
    if bloco["itens"] is None and not so_da_conta:
        return {}, SEM_ITENS
    itens = [(_destino(conta, item, eletro), item) for item in bloco["itens"] or ()]
    saida: dict[str, dict[str, Decimal]] = {centro: {} for centro in (*ids, SO_CONTA)}
    if tiktok:
        saida[FORA] = {}
    motivo = None
    for metrica, total in totais.items():
        if so_da_conta or (tiktok and metrica not in historico._EM_REAIS):
            saida[SO_CONTA][metrica] = total
            continue
        pesos = dict.fromkeys(saida, Decimal(0))
        for centro, item in itens:
            pesos[centro] += Decimal(str(item[metrica] or 0))
        if tiktok and metrica == "investimento" and not any(pesos.values()):
            # O TikTok não deu a comissão por categoria: na proporção da venda.
            pesos |= {c: numeros.get("vendas", Decimal(0)) for c, numeros in saida.items()}
        soma = sum(pesos.values())
        # O robô arredonda cada item ao centavo: sobra desse tamanho se divide entre eles.
        folga = len(itens) * _CENTAVO if soma and metrica in historico._EM_REAIS else 0
        if conta.plataforma in _RESTO and total - soma > folga:
            pesos[_RESTO[conta.plataforma]] += total - soma
        if total and not sum(pesos.values()):
            saida[SO_CONTA][metrica] = total
            motivo = SEM_PRODUTOS
            continue
        for centro, parte in _partes(metrica, total, pesos).items():
            saida[centro][metrica] = parte
    return saida, motivo
