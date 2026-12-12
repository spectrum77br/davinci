"""M-776 (11/12/2026): o Atualizar por conta mostra o Nome do cadastro de Plataforma (M-756).

Busca pelo código (`.value`, sem o enum: código novo do cadastro também), "Bling" fixo e código
fora do cadastro cru. Não chama marketplace nenhum: só o nome.
"""

from __future__ import annotations

import pytest

from app.models import IntegrationPlatform as P
from app.services import atualizar_contas as ac


def test_os_nomes_de_hoje() -> None:
    assert ac.nome_da_plataforma(P.ML) == "ML", "o Nome do ml no cadastro (era 'Mercado Livre')"
    assert ac.nome_da_plataforma("ml") == "ML"
    assert ac.nome_da_plataforma(P.SHOPEE) == "Shopee"
    assert ac.nome_da_plataforma(P.TIKTOK) == "TikTok"
    assert ac.nome_da_plataforma(P.CARREFOUR) == "Carrefour"
    assert ac.nome_da_plataforma(P.BLING) == "Bling", "o Bling fica fixo (não é do cadastro)"
    assert ac.nome_da_plataforma("bling") == "Bling"
    assert ac.nome_da_plataforma("xyz") == "xyz", "fora do cadastro: o código cru"


def test_busca_pelo_codigo_e_aceita_codigo_novo(monkeypatch: pytest.MonkeyPatch) -> None:
    pedidos: list[object] = []
    cadastro = {"ml": "Mercado Livre", "kabum": "KaBuM"}

    def nome(codigo: object, *a: object, **k: object) -> str:
        pedidos.append(codigo)
        return cadastro.get(str(codigo), str(codigo))

    monkeypatch.setattr(ac, "_nome_do_cadastro", nome)
    assert ac.nome_da_plataforma(P.ML) == "Mercado Livre", "renomeado no cadastro"
    assert ac.nome_da_plataforma("kabum") == "KaBuM", "código novo do cadastro (fora do enum)"
    assert ac.nome_da_plataforma(P.BLING) == "Bling"
    assert pedidos == ["ml", "kabum"], "pelo código (str), nunca pelo enum; o Bling nem pergunta"
    assert all(type(c) is str for c in pedidos)


def test_sem_lista_fixa_de_nomes() -> None:
    assert not hasattr(ac, "NOMES_PLATAFORMA"), "a lista fixa saiu: o nome vem do cadastro"
