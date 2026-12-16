"""M-955 (15/12/2026): os cartões vermelhos contados no servidor = os da tela Vendas.

As grades e o resultado de cada uma vêm de `fixtures/cartao_vermelho_m955.json`, gravado pelo teste
da tela (apps/web/tests/cartao-vermelho-servidor-m955.cjs), que roda a regra de verdade
(lib/cartaoVermelho.ts) e falha se ela mudar."""

import json
from pathlib import Path

import pytest

from app.services import cartao_vermelho as cv

CASOS = json.loads(
    (Path(__file__).parent / "fixtures" / "cartao_vermelho_m955.json").read_text(encoding="utf-8")
)


def test_o_servidor_conta_igual_a_tela():
    assert len(CASOS) > 100
    errados = [
        (n, c["esperado"], saiu)
        for n, c in enumerate(CASOS)
        if (saiu := cv.cartoes_por_conta(c["grade"], c["conferencia"])) != c["esperado"]
    ]
    assert errados == []


def _grade(celula=None, **conta):
    base = {"id": "A", "canal": "kit", "conta_base_id": None, "integration_id": "I"}
    cel = {
        "pricing_account_id": "A",
        "pricing_product_id": "P",
        "price": "100",
        "source": "computed",
    }
    return {
        "accounts": [{**base, **conta}],
        "products": [{"id": "P", "condicao_codigos": []}],
        "cells": [{**cel, "cell_status": "auto", **(celula or {})}],
    }


def _conferida(**anuncio):
    an = {"anuncio": "X", "preco": 100, "ativo": True, "motivo": None, **anuncio}
    chave = {"pricing_account_id": "A", "pricing_product_id": "P"}
    return {"celulas": [{**chave, "situacao": "conferida", "motivo": None, "anuncios": [an]}]}


@pytest.mark.parametrize(
    ("grade", "conferencia", "cartoes"),
    [
        (_grade(), None, 0),
        (_grade(), _conferida(), 0),
        (_grade(integration_id=None), None, 1),
        (_grade({"cell_status": "no_link"}), None, 1),
        (_grade({"cell_status": "no_link"}), {"sem_vinculo": []}, 0),  # a marca já saiu do banco
        (_grade({"cell_status": "error"}), None, 1),
        (_grade({"cell_status": "error"}), {"erro_de_envio": []}, 0),
        (_grade(), _conferida(preco=105), 0),  # na margem exata (5%)
        (_grade(), _conferida(preco=105.01), 1),
        (_grade(), _conferida(ativo=False), 1),
        (_grade(), _conferida(ativo=False, sem_estoque=True, estoque_produto=0), 0),
        (_grade(), _conferida(ativo=False, sem_estoque=True, estoque_produto=2), 1),
    ],
)
def test_casos_a_mao(grade, conferencia, cartoes):
    assert cv.cartoes_por_conta(grade, conferencia) == {"A": cartoes}
