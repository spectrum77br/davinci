"""M-584 (07/12/2026): o Produto modelo sai da regra da linha da tela Vendas (pedido do dono: "Se a
descrição, condição e valor for igual, pode sintetizar o produto na mesma linha").

Atrás da chave config.vendas_linhas_sem_produto_modelo (nasceu desligada; LIGADA pelo padrão em
07/12/2026, M-620):
- item 1: a chave da linha sem o Produto modelo (`agrupar(sem_modelo=True)`); a Categoria de venda
  continua separando (os pares que só ela separa saem numa lista);
- item 3: a linha que fica é a de mais números → mesma Condição e Categoria → a MAIS ANTIGA → o
  menor id (`planejar(juntar=True)`);
- item 4: a linha que perde, com todos os códigos em linhas que ficam, é desativada MESMO
  protegida ("juntada em <id> (Produto modelo saiu da regra)" no Histórico); com código fora, a
  protegida fica só com ele (pendência), a sem proteção sai;
- item 5: o que a que sai tem diferente da que fica (catálogo, MEGA, garantia, certificado; preço
  fixado, margem própria e Ads por conta);
- item 6: nenhum código em duas linhas ativas no fim;
- item 9: desligar volta (o acerto reativa o mesmo id).
Os casos (1)–(6) e (8) do TESTES do pedido, com dados FALSOS; o acerto de verdade (banco) com a
chave ligada e desligada no fim.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    PricingAccount,
    PricingConferenciaMargemProduto,
    PricingOverride,
    PricingProduct,
)
from app.models.pricing_ads import PricingAdsProduto
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from scripts import vendas_linhas_carga_m526 as carga
from tests import test_vendas_linhas_acerto_m526 as p2
from tests import test_vendas_linhas_carga_m526 as p1

# As fixtures das partes 1 e 2 da M-526 (a mesma cena; o redis e a fila falsos).
cena, carregada, redis_falso, fila = p1.cena, p2.carregada, p2.redis_falso, p2.fila

MALAS, REG, DONO = p1.MALAS, p1.REG, p1.DONO
AVULSO = UUID(int=103)
SET04, SET05, DEZ06 = (datetime(2026, m, d, 12, tzinfo=UTC) for m, d in ((9, 4), (9, 5), (12, 6)))


def _mala(codigo: str, modelo: str | None, custo=140, desc: str = "Mala tamanho 24", **kw):
    return p1._c(f"{codigo}.ci", desc, custo, dept="mala", cat=MALAS, produto_modelo=modelo, **kw)


def _lm(n: int, sku: str, name: str, criada: datetime | None = SET04, **kw) -> ldc.LinhaHoje:
    return p1._l(n, sku, name, dept="mala", seg=MALAS, criada_em=criada, **kw)


# Caso (1): "Mala tamanho 24" a 140 nos modelos M1/M2/M4/M5/M6 — a M2 tem mais códigos.
MODELOS_140 = {
    "M1": ["b001.24", "b002.24", "b003.24"],
    "M2": ["b010.24", "b011.24", "b012.24", "b013.24"],
    "M4": ["b020.24", "b021.24"],
    "M5": ["b030.24", "b031.24"],
    "M6": ["b040.24", "b041.24"],
}
ID_140 = {"M1": 50, "M2": 60, "M4": 40, "M5": 30, "M6": 20}


def _cena_140() -> tuple[list[ldc.Codigo], list[ldc.LinhaHoje]]:
    codigos = [_mala(c, f"Modelo {m}") for m, cs in MODELOS_140.items() for c in cs]
    linhas = [
        _lm(ID_140[m], ",".join(cs), "Mala tamanho 24", custos=p1._custos(k1=140))
        for m, cs in MODELOS_140.items()
    ]
    return codigos, linhas


# ================================================================ item 1: a chave sem o modelo


def test_chave_desligada_separa_por_modelo_e_ligada_junta():
    codigos, _ = _cena_140()
    hoje = ldc.agrupar(codigos)
    assert len(hoje.grupos) == 5
    r = ldc.agrupar(codigos, sem_modelo=True)
    [g] = r.grupos
    assert g.numeros == [c for cs in MODELOS_140.values() for c in cs]
    assert (g.nome, g.custo) == ("Mala tamanho 24", Decimal("140.00"))
    # Item 2: o Produto modelo do grupo = a lista dos modelos.
    assert g.produto_modelo == "Modelo M1 / Modelo M2 / Modelo M4 / Modelo M5 / Modelo M6"


def test_p8_sinal_em_8_linhas_cai_com_a_chave_ligada():
    """O teste da M-526 ("P8 Sinal = 8 linhas, P7 Onda separada") vale com a chave desligada; com
    ela ligada, P8 Sinal e P7 Onda do mesmo tamanho e custo são uma linha só."""
    tamanhos = (12, 14, 16, 18, 20, 22, 24, 28)
    codigos = []
    for t in tamanhos:
        desc = f"Mala tamanho {t}"
        codigos += [
            _mala(f"b201.{t}", "P8 Sinal", 100 + t, desc),
            _mala(f"b202.{t}", "P8 Sinal", 100 + t, desc),
            _mala(f"b301.{t}", "P7 Onda", 100 + t, desc),
        ]
    r = ldc.agrupar(codigos, sem_modelo=True)
    assert [g.numeros for g in r.grupos] == [
        [f"b201.{t}", f"b202.{t}", f"b301.{t}"] for t in tamanhos
    ]
    assert {g.produto_modelo for g in r.grupos} == {"P8 Sinal / P7 Onda"}


def test_160_premium_e_avulso_continuam_separados():
    """Caso (3): b106.24 + b108.24 a 160 juntam; "Mala tamanho 24 (Premium)" é outra Descrição;
    z2817.mala (outra Condição) fica sozinha."""
    r = ldc.agrupar(
        [
            _mala("b106.24", "Modelo P5", 160),
            _mala("b108.24", "Modelo P6", 160),
            *(
                _mala(f"b{n}.24", "Premium", 160, "Mala tamanho 24 (Premium)")
                for n in range(109, 117)
            ),
            _mala("z2817.mala", None, 160, cond=("Avulso",)),
        ],
        sem_modelo=True,
    )
    assert [g.numeros for g in r.grupos] == [
        ["b106.24", "b108.24"],
        [f"b{n}.24" for n in range(109, 117)],
        ["z2817.mala"],
    ]


def test_kit_de_malas_194_junta_e_o_de_184_continua():
    """Caso (4): "Kit Malas tamanho 16.20 Polegadas" a 194 = 1 linha com 9 códigos (3 modelos); o
    de 184 continua à parte."""
    desc = "Kit Malas tamanho 16.20 Polegadas"
    a194 = [f"b{n:03d}.16.20" for n in range(100, 109)]
    a184 = ["b097.16.20", "b098.16.20", "b099.16.20"]
    r = ldc.agrupar(
        [
            *(_mala(c, f"P{7 + i % 3}", 194, desc, kit=True) for i, c in enumerate(a194)),
            *(_mala(c, "P7", 184, desc, kit=True) for c in a184),
        ],
        sem_modelo=True,
    )
    assert sorted(g.numeros for g in r.grupos) == sorted([a184, a194])


def test_uranyx_p1_novo_685_em_duas_linhas_pela_categoria_e_listado():
    """Caso (5): regular (dg1016, dg1031, dg1047) e avulso (z2830) — a Categoria de venda separa e o
    par sai na lista "só a Categoria separa"."""
    desc = "Uranyx P1 4+256"
    avulso = replace(p1._c("z2830.ci", desc, 685, cat=AVULSO), categoria="Avulso")
    r = ldc.agrupar(
        [
            p1._c("dg1016.ci", desc, 685, produto_modelo="P1"),
            p1._c("dg1031.ci", desc, 685, produto_modelo="P1 Plus"),
            p1._c("dg1047.ci", desc, 685),
            avulso,
        ],
        sem_modelo=True,
    )
    assert [g.numeros for g in r.grupos] == [["dg1016", "dg1031", "dg1047"], ["z2830"]]
    assert r.listas[ldc.L_SO_CATEGORIA] == [
        "Uranyx P1 4+256 [dg1016,dg1031,dg1047] (Regular) × Uranyx P1 4+256 [z2830] (Avulso)"
    ]
    # Com a chave desligada a lista não existe.
    assert not ldc.agrupar([avulso, p1._c("dg1016.ci", desc, 685)]).listas.get(ldc.L_SO_CATEGORIA)


def test_so_maiuscula_ou_acento_continua_em_duas_linhas_e_na_lista():
    """Caso (6): a Descrição que só muda em maiúscula/acento não junta (continua na lista das
    quase iguais)."""
    r = ldc.agrupar(
        [
            _mala("b007.24", "M1", 140, "Mala tamanho 24 Pólo"),
            _mala("b089.24", "M2", 140, "Mala Tamanho 24 Polo"),
        ],
        sem_modelo=True,
    )
    assert len(r.grupos) == 2
    assert len(r.listas[ldc.L_QUASE_IGUAIS]) == 1


def test_trocar_so_o_produto_modelo_nao_tira_o_numero_da_linha():
    """Caso (8): com a chave ligada, o número que troca só de Produto modelo (a Descrição limpa é a
    mesma) fica na mesma linha, sem mudança nenhuma."""
    linha = _lm(10, "b001.24,b002.24", "Mala tamanho 24", custos=p1._custos(k1=140))
    for modelo in ("Modelo M1", "Modelo M9"):
        r = ldc.agrupar([_mala("b001.24", "Modelo M1"), _mala("b002.24", modelo)], sem_modelo=True)
        plano = ldc.planejar(r, [linha], juntar=True)
        [m] = plano.mudancas
        assert (m.acao, m.linha.id, m.novos) == (ldc.REAPROVEITAR, linha.id, {})


# ================================================================ itens 3 e 4: quem fica, quem sai


def test_140_fica_a_de_mais_codigos_e_as_outras_saem_mesmo_protegidas():
    """Caso (1): 1 linha, 13 códigos, o id da M2 (a de mais códigos); M1, M4, M5 e M6 desativadas
    na mesma rodada — mesmo com anúncio ativo e preço fixado — com o Histórico."""
    codigos, linhas = _cena_140()
    ids = {m: UUID(int=n) for m, n in ID_140.items()}
    protecoes = {ids["M1"]: ["anúncio ativo (2)"], ids["M5"]: ["preço fixado (3 contas)"]}
    plano = ldc.planejar(
        ldc.agrupar(codigos, sem_modelo=True), linhas, protecoes=protecoes, juntar=True
    )
    [fica] = plano.com(ldc.REAPROVEITAR)
    assert fica.linha.id == ids["M2"]
    assert fica.novos["sku"] == ",".join(c for cs in MODELOS_140.values() for c in cs)
    assert fica.valor("name") == "Mala tamanho 24"
    saem = {m.linha.id: m for m in plano.com(ldc.DESATIVAR)}
    assert set(saem) == {ids[m] for m in ("M1", "M4", "M5", "M6")}
    assert all(m.juntada_em == [str(ids["M2"])] for m in saem.values())
    assert saem[ids["M1"]].motivos == ["anúncio ativo (2)"]
    assert not plano.com(ldc.PROTEGIDA) and not plano.avisos and not plano.paradas
    texto = ldc.texto_juntada(saem[ids["M1"]], plano)
    assert texto == (
        f"linha desativada, juntada em {ids['M2']} “Mala tamanho 24” "
        f"({ldc.MOTIVO_JUNTADA}); ficam nela: anúncio ativo (2)"
    )
    assert ldc.MOTIVO_JUNTADA == "Produto modelo saiu da regra"
    # O acerto não segura nada: tudo grava.
    acerto_, pendencias = ldc.plano_do_acerto(plano)
    assert pendencias == [] and len(acerto_.gravam) == 5
    # Com a chave desligada: nada muda (5 linhas, cada uma com o seu modelo).
    plano_hoje = ldc.planejar(ldc.agrupar(codigos), linhas, protecoes=protecoes)
    assert {m.acao for m in plano_hoje.mudancas} == {ldc.REAPROVEITAR}
    assert not plano_hoje.gravam


def test_148_empate_fica_a_mais_antiga_e_nao_a_de_menor_id():
    """Caso (2): P1, P2 e P3 com 2 códigos cada (empate, mesma Condição e Categoria): fica a mais
    antiga (P1, de 04/09), não a de menor id (P2, de 06/12, como seria pela regra de hoje)."""
    cods = {
        "P1": ["b051.24", "b052.24"],
        "P2": ["b053.24", "b054.24"],
        "P3": ["b055.24", "b056.24"],
    }
    codigos = [_mala(c, m, 148) for m, cs in cods.items() for c in cs]
    linhas = [
        _lm(80, "b051.24,b052.24", "Mala P1 24", SET04),
        _lm(70, "b053.24,b054.24", "Mala P2 24", DEZ06),
        _lm(90, "b055.24,b056.24", "Mala P3 24", SET05),
    ]
    r = ldc.agrupar(codigos, sem_modelo=True)
    [fica] = ldc.planejar(r, linhas, juntar=True).com(ldc.REAPROVEITAR)
    assert fica.linha.id == UUID(int=80)
    # Sem o item 3 (só o agrupar novo): o menor id, a P2.
    [hoje] = ldc.planejar(r, linhas).com(ldc.REAPROVEITAR)
    assert hoje.linha.id == UUID(int=70)
    # Sem data (created_at vazio) vai depois de todas as que têm.
    sem_data = [replace(linhas[0], criada_em=None), *linhas[1:]]
    [fica] = ldc.planejar(r, sem_data, juntar=True).com(ldc.REAPROVEITAR)
    assert fica.linha.id == UUID(int=90)


def test_mais_numeros_ainda_vence_a_mais_antiga():
    """A escolha do grupo de cada linha não muda: mais números em comum vencem a idade."""
    codigos = [_mala(c, m) for m, c in (("A", "b001.24"), ("B", "b002.24"), ("B", "b003.24"))]
    linhas = [_lm(1, "b001.24", "Mala A", SET04), _lm(2, "b002.24,b003.24", "Mala B", DEZ06)]
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, juntar=True)
    [fica] = plano.com(ldc.REAPROVEITAR)
    assert fica.linha.id == UUID(int=2)


def test_protegida_com_codigo_fora_fica_so_com_ele_e_vira_pendencia():
    """Item 4: a M1 protegida tem o b009.24 (Vendas = Não): fica ativa SÓ com ele (pendência); a
    M4 sem proteção, também com um código fora, sai."""
    codigos, linhas = _cena_140()
    codigos += [_mala("b009.24", "Modelo M1", vendas=False), _mala("b029.24", "M4", vendas=False)]
    m1, m4 = UUID(int=ID_140["M1"]), UUID(int=ID_140["M4"])
    linhas = [
        replace(x, sku=x.sku + ",b009.24")
        if x.id == m1
        else replace(x, sku=x.sku + ",b029.24")
        if x.id == m4
        else x
        for x in linhas
    ]
    plano = ldc.planejar(
        ldc.agrupar(codigos, sem_modelo=True),
        linhas,
        protecoes={m1: ["anúncio ativo (1)"]},
        juntar=True,
    )
    por_id = {m.linha.id: m for m in plano.mudancas}
    assert (por_id[m1].acao, por_id[m1].novos) == (ldc.REDUZIR, {"sku": "b009.24"})
    assert por_id[m1].juntada_em == [str(UUID(int=ID_140["M2"]))]
    assert por_id[m4].acao == ldc.DESATIVAR
    assert plano.depois["b009.24"] == str(m1) and "b029.24" not in plano.depois
    assert por_id[m1] in plano.gravam
    _, pendencias = ldc.plano_do_acerto(plano)
    assert pendencias == [
        f"{ldc.P_REDUZIDA}: {por_id[m1].linha.rotulo} fica só com b009.24 — anúncio ativo (1)"
    ]
    assert ldc.texto_juntada(por_id[m1], plano).startswith(
        "linha reduzida a b009.24 (os códigos que nenhuma outra linha tem); o resto juntado em "
    )


def test_protegida_sem_nenhum_codigo_em_linha_que_fica_continua_como_antes():
    linha = _lm(5, "b900.24", "Mala velha")
    plano = ldc.planejar(
        ldc.agrupar([_mala("b900.24", "X", vendas=False)], sem_modelo=True),
        [linha],
        protecoes={linha.id: ["preço fixado (1 contas)"]},
        juntar=True,
    )
    [m] = plano.mudancas
    assert (m.acao, m.juntada_em) == (ldc.PROTEGIDA, [])
    # Sem proteção: desativada (sem "juntada").
    [m] = ldc.planejar(
        ldc.agrupar([_mala("b900.24", "X", vendas=False)], sem_modelo=True), [linha], juntar=True
    ).mudancas
    assert (m.acao, m.juntada_em) == (ldc.DESATIVAR, [])


# ================================================================ item 6: duas linhas ativas


def test_codigo_em_duas_linhas_ativas_reduzida_perde_e_o_resto_e_aviso():
    """A reduzida perde o código que outra linha que fica também tem; duas protegidas com o mesmo
    código (nenhuma no grupo) viram aviso e pendência."""
    codigos = [
        _mala("b001.24", "A"),
        _mala("b002.24", "B"),
        _mala("z1.mala", None, vendas=False),
        _mala("z2.mala", None, vendas=False),
    ]
    linhas = [
        _lm(1, "b001.24", "Mala A", SET04),
        _lm(2, "b002.24,z1.mala", "Mala B", DEZ06),  # protegida: reduzida ao z1
        _lm(3, "z1.mala", "Z1", SET05),  # protegida, sem grupo: fica com o z1
        _lm(4, "z2.mala", "Z2a", SET05),
        _lm(5, "z2.mala", "Z2b", SET05),
    ]
    prot = {UUID(int=n): ["anúncio ativo (1)"] for n in (2, 3, 4, 5)}
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, protecoes=prot, juntar=True)
    por_id = {m.linha.id.int: m for m in plano.mudancas}
    assert por_id[1].acao == ldc.REAPROVEITAR
    # A reduzida ficaria com o z1, que a Z1 (protegida) também tem: perde, fica vazia e sai.
    assert (por_id[2].acao, por_id[2].novos) == (ldc.DESATIVAR, {"is_active": False})
    assert por_id[2].juntada_em == [str(UUID(int=1)), str(UUID(int=3))]
    assert por_id[3].acao == ldc.PROTEGIDA
    # O de-para aponta para a linha que ficou com o z1 (não para a reduzida que saiu).
    assert plano.depois["z1.mala"] == str(UUID(int=3))
    assert [a.split(" — ")[0] for a in plano.avisos] == [f"{ldc.P_DUAS_LINHAS}: z2.mala (mala)"]
    _, pendencias = ldc.plano_do_acerto(plano)
    assert sum(p.startswith(ldc.P_DUAS_LINHAS) for p in pendencias) == 1


def test_segurada_perde_o_codigo_que_a_linha_do_grupo_tem():
    """Item 6: a M1 tem o b003.24 sem Centro de custo (SEGURADA, nunca sai) e perde a disputa para
    a M2 (mais códigos). O b001/b002 ficam só na M2; a M1 fica só com o b003.24 (reduzida,
    pendência), em vez de ficar com os 3 e o código em duas linhas ativas."""
    codigos = [
        _mala("b001.24", "M1"),
        _mala("b002.24", "M1"),
        # Sem departamento e sem Centro de custo: fora, e segura a linha.
        p1._c("b003.24.ci", "Mala tamanho 24", 140, dept=None, centro="", cat=MALAS),
        *(_mala(c, "M2") for c in ("b010.24", "b011.24", "b012.24")),
    ]
    linhas = [
        _lm(50, "b001.24,b002.24,b003.24", "Mala tamanho 24", SET04),
        _lm(60, "b010.24,b011.24,b012.24", "Mala tamanho 24", SET05),
    ]
    sem = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas)
    assert {m.linha.id.int: m.acao for m in sem.mudancas}[50] == ldc.SEGURADA
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, juntar=True)
    por_id = {m.linha.id.int: m for m in plano.mudancas}
    assert por_id[60].valor("sku") == "b001.24,b002.24,b010.24,b011.24,b012.24"
    assert (por_id[50].acao, por_id[50].novos) == (ldc.REDUZIR, {"sku": "b003.24"})
    assert por_id[50].juntada_em == [str(UUID(int=60))]
    assert plano.avisos == []
    assert plano.depois["b001.24"] == plano.depois["b002.24"] == str(UUID(int=60))
    _, pendencias = ldc.plano_do_acerto(plano)
    assert [p.split(":")[0] for p in pendencias] == [ldc.P_REDUZIDA]


def test_reduzida_que_bateria_no_sku_de_outra_linha_fica_como_era_sem_parar_o_acerto():
    """A M1 protegida ficaria só com o b009.24 (Vendas = Não), mas uma linha antiga inativa do
    mesmo dono e departamento já tem o sku "b009.24" (chave única). Reduzir pararia o acerto
    inteiro: ela fica como era (protegida), com aviso; o resto acerta."""
    codigos = [
        _mala("b001.24", "M1"),
        _mala("b002.24", "M1"),
        _mala("b009.24", "M1", vendas=False),
        *(_mala(c, "M2") for c in ("b010.24", "b011.24", "b012.24")),
    ]
    dep = {"department": "Malas"}
    linhas = [
        _lm(50, "b001.24,b002.24,b009.24", "Mala tamanho 24", SET04, **dep),
        _lm(60, "b010.24,b011.24,b012.24", "Mala tamanho 24", SET05, **dep),
        replace(_lm(70, "b009.24", "Mala velha", SET04, **dep), ativa=False),
    ]
    m1 = UUID(int=50)
    plano = ldc.planejar(
        ldc.agrupar(codigos, sem_modelo=True),
        linhas,
        protecoes={m1: ["preço fixado (1 contas)"]},
        juntar=True,
    )
    por_id = {m.linha.id.int: m for m in plano.mudancas}
    assert (por_id[50].acao, por_id[50].novos, por_id[50].juntada_em) == (ldc.PROTEGIDA, {}, [])
    assert por_id[60].valor("sku") == "b001.24,b002.24,b010.24,b011.24,b012.24"
    assert plano.paradas == []
    assert plano.avisos[0].startswith(f"{ldc.P_REDUZIDA_BATE}: ")
    acerto_, pendencias = ldc.plano_do_acerto(plano)
    assert acerto_.paradas == [] and not any(p.startswith(ldc.P_NADA) for p in pendencias)
    assert any(p.startswith(ldc.P_REDUZIDA_BATE) for p in pendencias)


def test_codigo_parecido_fora_do_cadastro_nao_junta_pelo_codigo_base():
    """Eletro: o pote de 2,5 L (uaf001m1.2l, Vendas = Não, anúncio ativo) não está na linha do de
    4 L — só parece pelo código base. Não é juntado (o anúncio dele receberia o preço do de 4 L):
    fica protegido, como antes."""
    codigos = [
        p1._c("uaf001m1.4l.ci", "Pote de vidro 4L", 100, dept="eletro", cat=p1.AIR),
        p1._c("uaf001m1.2l.ci", "Pote de vidro 2,5L", 80, dept="eletro", cat=p1.AIR, vendas=False),
    ]
    linhas = [
        p1._l(10, "uaf001m1.4l", "Pote de vidro 4L", dept="eletro", seg=p1.AIR),
        p1._l(20, "uaf001m1.2l", "Pote de vidro 2,5L", dept="eletro", seg=p1.AIR),
    ]
    # O corte do casamento acharia a linha do de 4 L para o código do de 2,5 L.
    idx = ldc.IndiceLinhas("eletro", [(str(UUID(int=10)), frozenset({"uaf001m1.4l"}))])
    assert idx.numeros("uaf001m1.2l") == [str(UUID(int=10))]
    plano = ldc.planejar(
        ldc.agrupar(codigos, sem_modelo=True),
        linhas,
        protecoes={UUID(int=20): ["anúncio ativo (1)"]},
        juntar=True,
    )
    por_id = {m.linha.id.int: m for m in plano.mudancas}
    assert (por_id[20].acao, por_id[20].juntada_em) == (ldc.PROTEGIDA, [])


# ================================================================ item 5: o que é diferente


def test_diferencas_da_juntada_listam_catalogo_mega_garantia_e_certificado():
    codigos, linhas = _cena_140()
    m2 = UUID(int=ID_140["M2"])
    cert = UUID(int=7)
    linhas = [
        replace(x, preco_catalogo=Decimal("199.9"), fotos_path="Malas/M2", certificacao_id=cert)
        if x.id == m2
        else replace(x, preco_catalogo=Decimal("199.90"), fotos_path="Malas/M1", garantia_meses=3)
        if x.id == UUID(int=ID_140["M1"])
        else replace(
            x, preco_catalogo=Decimal("199.90"), fotos_path="Malas/M2", certificacao_id=cert
        )
        for x in linhas
    ]
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, juntar=True)
    sai = next(m for m in plano.com(ldc.DESATIVAR) if m.linha.id == UUID(int=ID_140["M1"]))
    fica = plano.da_chave()[str(m2)]
    assert ldc.diferencas_da_juntada(sai.linha, fica) == [
        "pasta do MEGA: Malas/M1 × Malas/M2",
        "garantia: 3 × 12",
        f"certificado: — × {cert}",
    ]
    sai.diferencas = ["Ads Shopee: 5,00% / 10,00 por dia × —% / — por dia"]
    [log] = ldc.diferencas_das_juntadas(plano)
    assert log.startswith(f"{ldc.P_JUNTADA_DIFERENTE}: {sai.linha.rotulo} → ")
    assert log.endswith(
        "certificado: — × " + str(cert) + "; Ads Shopee: 5,00% / 10,00 por dia × —% / — por dia"
    )


# ================================================================ item 9: a volta


def test_volta_reativa_as_que_sairam_com_o_mesmo_id():
    """Desligar a chave: o acerto (com o modelo na regra) sobre as linhas como o plano deixou —
    a que ficou volta a ter só um modelo e as que saíram voltam (o mesmo id)."""
    codigos, linhas = _cena_140()
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, juntar=True)
    depois = ldc.aplicar(plano)
    assert sum(x.ativa for x in depois) == 1
    volta, pend = carga.planejar_volta(plano, codigos, {})
    assert pend == [] and not volta.com(ldc.CRIAR)
    por_id = {m.linha.id: m for m in volta.mudancas}
    assert {i: (m.acao, m.valor("sku")) for i, m in por_id.items()} == {
        UUID(int=ID_140[m]): (ldc.REAPROVEITAR, ",".join(cs)) for m, cs in MODELOS_140.items()
    }
    # A que saiu volta "reativada" (estava inativa); a que ficou volta ao modelo dela.
    assert all(not m.linha.ativa for i, m in por_id.items() if i != UUID(int=ID_140["M2"]))


def test_volta_no_empate_cada_linha_volta_com_o_seu_modelo():
    """O empate da volta (item 9): a linha que ficou tem 2 códigos de cada modelo (P1, P2, P3) e
    era a do P3. Ela fica com o grupo que NÃO tem linha inativa esperando (o P3, o dela); P1 e P2
    voltam para as linhas deles (o mesmo id). Nenhuma linha nova. Sem isso ela pegaria o 1º grupo
    (P1), o P3 ganharia linha nova e a do P1 ficaria inativa (visto na simulação de 07/12 em 3
    kits de mala)."""
    cods = {
        "P1": ["b051.24", "b052.24"],
        "P2": ["b053.24", "b054.24"],
        "P3": ["b055.24", "b056.24"],
    }
    codigos = [_mala(c, m, 148) for m, cs in cods.items() for c in cs]
    linhas = [
        _lm(80, "b051.24,b052.24", "Mala tamanho 24", DEZ06),
        _lm(70, "b053.24,b054.24", "Mala tamanho 24", DEZ06),
        _lm(90, "b055.24,b056.24", "Mala tamanho 24", SET04),
    ]
    plano = ldc.planejar(ldc.agrupar(codigos, sem_modelo=True), linhas, juntar=True)
    [fica] = plano.com(ldc.REAPROVEITAR)
    assert fica.linha.id == UUID(int=90)  # a mais antiga
    volta, pend = carga.planejar_volta(plano, codigos, {})
    assert pend == [] and not volta.com(ldc.CRIAR)
    assert {m.linha.id.int: m.valor("sku") for m in volta.mudancas} == {
        90: "b055.24,b056.24",
        80: "b051.24,b052.24",
        70: "b053.24,b054.24",
    }
    assert all(m.valor("is_active") for m in volta.mudancas)


def test_desempate_da_volta_nao_mexe_sem_linha_inativa():
    """Sem linha inativa (ou fora do acerto, `reativar` falso) o empate continua o de antes: o
    grupo que vem primeiro."""
    codigos = [_mala("b051.24", "P1", 148), _mala("b055.24", "P3", 148)]
    linha = _lm(90, "b051.24,b055.24", "Mala tamanho 24", SET04)
    for reativar in (False, True):
        plano = ldc.planejar(ldc.agrupar(codigos), [linha], reativar=reativar)
        [m] = plano.com(ldc.REAPROVEITAR)
        assert m.valor("sku") == "b051.24"


def test_desempate_da_volta_so_conta_a_linha_juntada_pela_m584():
    """Chave nunca ligada: a linha inativa que NÃO foi juntada pela M-584 (desativada pela carga
    da M-526, por exemplo) não muda o empate — a linha ativa fica com o 1º grupo (P1) e o P3 ganha
    linha nova, como sempre. Só a marcada `juntada` (o Histórico da M-584) puxa o desempate."""
    cods = {"P1": ["b051.24", "b052.24"], "P3": ["b055.24", "b056.24"]}
    codigos = [_mala(c, m, 148) for m, cs in cods.items() for c in cs]
    ativa = _lm(90, "b051.24,b052.24,b055.24,b056.24", "Mala tamanho 24", SET04)
    velha = replace(_lm(80, "b051.24,b052.24", "Mala tamanho 24", DEZ06), ativa=False)
    plano = ldc.planejar(ldc.agrupar(codigos), [ativa, velha], reativar=True)
    assert {
        (m.acao, m.linha.id.int if m.linha else None, m.valor("sku")) for m in plano.mudancas
    } == {
        (ldc.REAPROVEITAR, 90, "b051.24,b052.24"),
        (ldc.CRIAR, None, "b055.24,b056.24"),
    }
    juntada = replace(velha, juntada=True)
    plano = ldc.planejar(ldc.agrupar(codigos), [ativa, juntada], reativar=True)
    assert {(m.acao, m.linha.id.int, m.valor("sku")) for m in plano.mudancas} == {
        (ldc.REAPROVEITAR, 90, "b055.24,b056.24"),
        (ldc.REAPROVEITAR, 80, "b051.24,b052.24"),
    }


# ================================================================ o acerto de verdade (banco)


def _ligar(monkeypatch, valor: bool) -> None:
    monkeypatch.setattr(get_settings(), "vendas_linhas_sem_produto_modelo", valor)


def test_a_chave_nasce_ligada_desde_a_m620():
    """M-620 (07/12/2026): ligada pelo padrão em config.py, com o ok do dono."""
    from app.config import Settings

    assert Settings.model_fields["vendas_linhas_sem_produto_modelo"].default is True


async def test_acerto_com_a_chave_desligada_nao_muda_nada(db: AsyncSession, carregada, monkeypatch):
    _ligar(monkeypatch, False)
    antes = await p1._linhas(db)
    await p2._acertar(db, p2._produtos(), acerto.EM_DIA)
    assert await p1._linhas(db) == antes


async def test_acerto_ligado_junta_mesmo_protegida_e_desligado_volta(
    db: AsyncSession, carregada, monkeypatch
):
    """ "Mala tamanho 20" a 200: P8 Sinal (b201.20, b202.20) e P7 Onda (b301.20) viram uma linha
    só, a do P8 (mais códigos); a do P7 sai mesmo com preço fixado, com o Histórico, e o que é
    dela fica nela. Desligar: a do P7 volta com o mesmo id."""
    antes = await p1._linhas(db)
    p8 = carregada.linha["p8"]
    p7, _ = p2._uma(antes, "b301.20")
    conta = carregada.conta["mala"]
    db.add(
        PricingOverride(
            user_id=carregada.admin,
            pricing_product_id=p7,
            pricing_account_id=conta,
            price_override=Decimal("299"),
        )
    )
    db.add(PricingConferenciaMargemProduto(pricing_product_id=p7, margem_pct=Decimal("12")))
    db.add(
        PricingAdsProduto(
            pricing_product_id=p7,
            pricing_account_id=conta,
            pode_gastar_pct=Decimal("5"),
            gasto_dia=Decimal("10"),
        )
    )
    await db.commit()
    _ligar(monkeypatch, True)
    r, depois = await p2._acertar(db, p2._produtos())
    assert depois[p8]["sku"] == "b201.20,b202.20,b301.20" and depois[p8]["is_active"] is True
    assert depois[p7]["is_active"] is False and depois[p7]["sku"] == "b301.20"
    nome_conta = (
        await db.execute(select(PricingAccount.name).where(PricingAccount.id == conta))
    ).scalar_one()
    eventos = {e.rota: e.acao for e in await p2._eventos(db)}
    assert eventos[f"/api/pricing/products/{p7}"] == (
        f"{acerto.MOTIVO}: linha desativada, juntada em {p8} “Mala tamanho 20” "
        f"({ldc.MOTIVO_JUNTADA}); ficam nela: preço fixado (1 contas); cartão da Conferência "
        f"(margem própria); diferente da que fica: preço fixado {nome_conta}: 299,00 × —; "
        f"margem própria: 12,00 × —; Ads {nome_conta}: 5,00% / 10,00 por dia × —% / — por dia"
    )
    assert any(p.startswith(ldc.P_JUNTADA_DIFERENTE) for p in r.pendencias)
    # O que é da linha que saiu fica nela (nunca apaga).
    ovr = (
        await db.execute(select(PricingOverride).where(PricingOverride.pricing_product_id == p7))
    ).scalar_one()
    assert ovr.price_override == Decimal("299.00")
    # A marca da volta: a leitura acha a que saiu pelo Histórico (só ela).
    raiz_de, _, _ = await leitura.segmentos(db)
    lidas, _ = await leitura.ler_linhas(db, raiz_de)
    assert {x.id for x in lidas if x.juntada} == {p7}
    # Idempotente.
    await p2._acertar(db, p2._produtos(), acerto.EM_DIA)
    # Desligar: volta (o mesmo id), a do P8 com os dela.
    _ligar(monkeypatch, False)
    _, volta = await p2._acertar(db, p2._produtos())
    assert (volta[p7]["is_active"], volta[p7]["sku"]) == (True, "b301.20")
    assert volta[p8]["sku"] == "b201.20,b202.20"
    linhas_ativas = (
        await db.execute(select(func.count()).where(PricingProduct.is_active.is_(True)))
    ).scalar_one()
    assert linhas_ativas == sum(1 for v in antes.values() if v["is_active"])


async def test_simulacao_da_m584_so_le_e_mostra_o_de_para(db: AsyncSession, carregada):
    """--m584: o acerto com a chave ligada, sem gravar (conexão só leitura no script)."""
    antes = await p1._linhas(db)
    saida: list[str] = []
    plano = await carga.simular_m584(db, p2._produtos(), saida=saida.append, tudo=True)
    assert await p1._linhas(db) == antes
    texto = "\n".join(saida)
    p8 = carregada.linha["p8"]
    assert "SIMULAÇÃO, nada é gravado" in texto
    assert f"{p8} “Mala tamanho 20”" in texto and "FICA" in texto
    assert any(m.juntada_em == [str(p8)] for m in plano.com(ldc.DESATIVAR))
    assert "Volta (item 9)" in texto


def test_m584_so_simula(capsys):
    assert carga.main(["--m584", "--gravar"]) == 2
    assert "--m584 só simula" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--desfazer", "--desativar-protegidas"])
def test_m584_recusa_outros_modos(flag, capsys):
    assert carga.main(["--m584", flag]) == 2


async def test_leitura_traz_a_data_de_criacao(db: AsyncSession, carregada):
    raiz_de, _, _ = await leitura.segmentos(db)
    linhas, _ = await leitura.ler_linhas(db, raiz_de)
    assert linhas and all(x.criada_em is not None for x in linhas)
