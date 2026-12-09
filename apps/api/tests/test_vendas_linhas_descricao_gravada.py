"""09/12/2026: a Descrição da linha da tela Vendas é o texto GRAVADO no cadastro, como está.

O caso de produção: as malas Executivas tamanho 20 (ME1, b089–b096, custo 230; ME2, b103–b120,
custo 332) ficam em duas linhas (custos diferentes) e o dono escreveu "Mala ME1 20" e "Mala ME2 20"
no cadastro para separar as duas. A Vendas passava o texto pelo título limpo, que tira do nome o
que a coluna Produto modelo já diz, e mostrava "Mala 20" nas duas linhas ("duplicada"). Depois da
M-646 o cadastro guarda a Descrição pronta e a M-647 fez as telas do Estoque mostrarem o texto
gravado; a Vendas segue igual (linhas_do_cadastro_leitura.descricao_do_cadastro).
"""

from __future__ import annotations

import inspect

from app.services.estoque_movimentacao import titulo_limpo
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests import test_vendas_linhas_carga_m526 as p1

MALAS = p1.MALAS


def test_descricao_e_o_texto_gravado_so_sem_espaco_sobrando():
    assert leitura.descricao_do_cadastro("Mala ME1 20") == "Mala ME1 20"
    assert leitura.descricao_do_cadastro("  Mala   ME2  20 Acessorios ") == "Mala ME2 20 Acessorios"
    assert leitura.descricao_do_cadastro(None) == ""
    assert leitura.descricao_do_cadastro("") == ""


def test_o_titulo_limpo_tirava_o_modelo_e_a_leitura_nao_usa_mais():
    # O que acontecia: com o Produto modelo "ME1 Executivo", o título limpo de "Mala ME1 20" é
    # "Mala 20" — igual ao da ME2.
    produto = {"modelo": "ME1 Executivo", "centro": "Mala", "composto": False}
    assert titulo_limpo("Mala ME1 20", "Azul Escuro", ["Novo"], None, produto) == "Mala 20"
    # A leitura da Vendas não chama mais a limpeza: usa o texto do cadastro.
    fonte = inspect.getsource(leitura.carregar_codigos)
    assert "descricao_do_cadastro(p.nome)" in fonte
    assert "titulo_limpo" not in fonte
    assert not hasattr(leitura, "titulo_limpo")


def test_me1_e_me2_ficam_em_duas_linhas_com_o_nome_de_cada_uma():
    # A regra de hoje (M-584 ligada: o Produto modelo fora da chave). Custos diferentes = duas
    # linhas; o nome de cada linha é a Descrição gravada.
    codigos = [
        p1._c(
            f"{codigo}.ci",
            leitura.descricao_do_cadastro(nome),
            custo,
            dept="mala",
            cat=MALAS,
            produto_modelo=modelo,
        )
        for codigo, nome, custo, modelo in (
            ("b089.20", "Mala ME1 20", 230, "ME1 Executivo"),
            ("b090.20", "Mala ME1 20", 230, "ME1 Executivo"),
            ("b103.20", "Mala ME2 20", 332, "ME2 Executivo"),
            ("b104.20", "Mala ME2 20", 332, "ME2 Executivo"),
        )
    ]
    r = ldc.agrupar(codigos, sem_modelo=True)
    assert not r.paradas
    assert sorted((g.nome, g.numeros) for g in r.grupos) == [
        ("Mala ME1 20", ["b089.20", "b090.20"]),
        ("Mala ME2 20", ["b103.20", "b104.20"]),
    ]
    # Com o texto de antes ("Mala 20" nas duas) as linhas já eram duas, só que com o mesmo nome.
    iguais = [
        p1._c(f"{c}.ci", "Mala 20", custo, dept="mala", cat=MALAS, produto_modelo=m)
        for c, custo, m in (("b089.20", 230, "ME1 Executivo"), ("b103.20", 332, "ME2 Executivo"))
    ]
    assert sorted(g.nome for g in ldc.agrupar(iguais, sem_modelo=True).grupos) == [
        "Mala 20",
        "Mala 20",
    ]
