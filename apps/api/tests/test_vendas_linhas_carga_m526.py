# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-526 (06/12/2026): as linhas da tela Vendas nascem do cadastro (Produtos 2), mantendo o id das
linhas de hoje (services/pricing/linhas_do_cadastro e scripts/vendas_linhas_carga_m526).

- A REGRA (itens 1–4): mesmos Centro de custo + Descrição + Produto modelo + Custo + Condição +
  Categoria de venda; Simples separado de Composto; as cores e as tags juntas. Celular: Composto
  "Kit 2…8" vai para o cost_kitN do aparelho (o maior das cores), "Kit 1" não muda nada, Composto
  sem "Kit N" é linha própria. Número com duas Descrições: PARA.
- O CASAMENTO (item 5): cada linha para um grupo só, o de mais códigos em comum (empate: mesma
  Condição e Categoria de venda, depois o menor id). Reaproveitada mantém o id; grupo sem linha
  cria; linha sem grupo é desativada (com anúncio/preço fixado/Conferência, só com ok; com Insumos
  ou sem centro, nunca).
- Os casos do TESTES do pedido: A17 Pro Max 12.128 = 1 linha (dg052/dg053/dg054/dg115) com o id
  da "uranyx A17 pro max 12.128", Salvado z2825 em outra; "Oukitel C2 4.256 AVULSO" vira
  "Uranyx C2 4+256" com o mesmo id e preços; P8 Sinal = 8 linhas, P7 Onda separada; dg1029+a004
  em kit 3, não linha; Vendas Não no dg115 tira só ele; --desfazer volta tudo.
- SIMULAR só lê (conexão só leitura); GRAVAR trava e confere, guarda a cópia completa, grava com
  o Histórico (de onde veio o código); DESFAZER volta tudo e apaga só as linhas que a carga criou.
Só dados FALSOS; nenhuma rede (o ERP é um arquivo/texto).
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import delete, event, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico.sistema import NOME_SISTEMA
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    HistoricoEvento,
    Integration,
    IntegrationPlatform,
    PricingAccount,
    PricingGarantiaPrazo,
    PricingOverride,
    PricingProduct,
    Product,
    ProductLink,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    ProdutoRegraCondicao,
    Segment,
    UserRole,
)
from app.models.enums import CellStatus, Department
from app.models.pricing import PricingPlatform
from app.models.produto_cadastro import (
    CHAVE_COMPOSICAO,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_MODELO,
    CHAVE_TAG_ENVIO,
)
from app.models.produto_regras import CARGA_VENDAS_M525
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.produto_regras import sku_base
from scripts import vendas_linhas_carga_m526 as carga

TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
DIA = date(2026, 12, 6)
COPIA = "pricing_products_backup_m526_20261206"
SCHEMA = get_settings().database_schema
REG, ROB, MALAS, AIR = (UUID(int=n) for n in (101, 102, 201, 301))
DONO = UUID(int=999)
A17 = "Uranyx A17 Pro Max 12.128"


def _custos(**por_kit) -> tuple[Decimal | None, ...]:
    """cost_kit1..8: _custos(k1=640, k2=700) → (640, 700, None, …); kit 1 sem valor = 0."""
    out: list[Decimal | None] = [Decimal("0")] + [None] * 7
    for k, v in por_kit.items():
        out[int(k[1:]) - 1] = Decimal(str(v))
    return tuple(out)


def _c(
    codigo: str,
    descricao: str,
    custo,
    *,
    dept: str | None = "celular",
    cond: tuple[str, ...] = ("Novo",),
    cat: UUID | None = REG,
    kit: bool | None = None,
    centro: str | None = None,
    **campos,
) -> ldc.Codigo:
    """Um código do Produtos 2 (o número pela Tag de envio; com "+" = Composto, salvo `kit`)."""
    numero = sku_base(codigo, TAGS)
    return ldc.Codigo(
        codigo=codigo,
        numero=numero,
        kit=("+" in numero) if kit is None else kit,
        centro=centro if centro is not None else (dept.capitalize() if dept else None),
        departamento=dept,
        descricao=descricao,
        custo=None if custo is None else Decimal(str(custo)),
        condicao=cond,
        categoria_id=cat,
        categoria="Regular",
        **{"garantia_meses": 12, **campos},
    )


def _l(n: int, sku: str, name: str, *, dept: str = "celular", seg: UUID = REG, **campos):
    """Uma linha de hoje (id = UUID(int=n): a ordem do id é a de n)."""
    return ldc.LinhaHoje(
        id=UUID(int=n),
        departamento=dept,
        sku=sku,
        name=name,
        segment_id=seg,
        user_id=DONO,
        **{"garantia_meses": 12, "custos": _custos(k1=0), **campos},
    )


def _a17(*, dg115_vendas: bool = True) -> list[ldc.Codigo]:
    """O A17 Pro Max 12.128 Novo em 4 números (duas cores, o dg053 em duas tags), o Salvado
    z2825, o Kit 1 (+a001) e o Kit 2 (+a003) em duas cores com custos diferentes."""
    return [
        _c("dg052.ci", A17, 650),
        _c("dg053.ci", A17, 650),
        _c("dg053.sp", A17, 650),
        _c("dg054.ci", A17, 650),
        _c("dg115.ci", A17, 650, vendas=dg115_vendas),
        _c("dg115.sp", A17, 650, vendas=dg115_vendas),
        _c("z2825.ci", A17, 665, cond=("Salvado",)),
        _c("dg052+a001.ci", f"{A17} + Carregador", "654.50", composicao="Kit 1"),
        _c("dg052+a003.ci", f"{A17} + Relogio", 700, composicao="Kit 2"),
        _c("dg053+a003.ci", f"{A17} + Relogio", 702, composicao="Kit 2"),
    ]


L_A17 = _l(
    1,
    "dg052,dg053,dg054,dg115",
    "uranyx A17 pro max 12.128",
    garantia_meses=6,
    custos=_custos(k1=640, k2=700),
)
L_A17B = _l(2, "dg054", "A17 avulso", seg=ROB, custos=_custos(k1=640))


# ================================================================ a regra e o casamento (puro)


def test_a17_pro_max_uma_linha_com_o_id_de_hoje_e_o_salvado_em_outra():
    r = ldc.agrupar(_a17())
    assert r.paradas == []
    grupos = r.por_departamento("celular")
    assert [g.numeros for g in grupos] == [["dg052", "dg053", "dg054", "dg115"], ["z2825"]]
    g = grupos[0]
    assert (g.nome, g.custo, g.condicao, g.segment_id) == (A17, Decimal("650.00"), ("Novo",), REG)
    # Kit 2: as duas cores, vale o maior (listado); Kit 1 não vira linha nem muda o cost_kit1.
    assert g.custos_kit == {2: Decimal("702.00")}
    assert g.kits == {2: ["dg052+a003", "dg053+a003"]}
    assert r.kit_do_aparelho == {
        "dg052+a001": ("dg052", 1),
        "dg052+a003": ("dg052", 2),
        "dg053+a003": ("dg053", 2),
    }
    assert r.listas[ldc.L_KIT1] == [f"dg052+a001 654,50 (linha {A17})"]
    assert r.listas[ldc.L_KIT_CUSTOS] == [
        f"{A17} [dg052,dg053,dg054,dg115] kit 2: dg052+a003 700,00, dg053+a003 702,00 → 702,00"
    ]

    plano = ldc.planejar(r, [L_A17, L_A17B])
    assert plano.paradas == []
    [reuso] = plano.com(ldc.REAPROVEITAR)
    assert reuso.linha.id == L_A17.id, "o id da “uranyx A17 pro max 12.128”"
    # O sku tem os mesmos códigos: o texto fica. Muda o nome, a garantia e os custos.
    assert reuso.novos == {
        "name": A17,
        "garantia_meses": 12,
        "cost_kit1": Decimal("650.00"),
        "cost_kit2": Decimal("702.00"),
    }
    [nova] = plano.com(ldc.CRIAR)
    assert nova.grupo.numeros == ["z2825"] and nova.chave == "nova:1" and nova.origem is None
    assert (nova.valor("sku"), nova.valor("cost_kit1"), nova.valor("is_active")) == (
        "z2825",
        Decimal("665.00"),
        True,
    )
    # O dg054 está em duas linhas hoje: fica só na do grupo; a outra fica sem código e sai.
    assert plano.antes["dg054"] == [L_A17.id, L_A17B.id]
    assert plano.depois["dg054"] == str(L_A17.id)
    assert [m.linha.id for m in plano.com(ldc.DESATIVAR)] == [L_A17B.id]
    assert plano.com(ldc.DESATIVAR)[0].novos == {"is_active": False}
    # Os Compostos Kit N andam com a linha do aparelho.
    assert plano.depois["dg052+a003"] == plano.depois["dg053+a003"] == str(L_A17.id)
    assert ldc.texto_veio_de(reuso) == "dg054 veio de “A17 avulso”"


def test_vendas_nao_no_dg115_tira_so_ele():
    base = ldc.planejar(ldc.agrupar(_a17()), [L_A17, L_A17B])
    r = ldc.agrupar(_a17(dg115_vendas=False))
    plano = ldc.planejar(r, [L_A17, L_A17B])
    assert r.fora["dg115"] == ldc.FORA_VENDAS
    [reuso] = plano.com(ldc.REAPROVEITAR)
    assert reuso.linha.id == L_A17.id
    assert reuso.novos == {**base.com(ldc.REAPROVEITAR)[0].novos, "sku": "dg052,dg053,dg054"}
    # Sai da tela Vendas; o resto do plano é o mesmo.
    assert plano.antes["dg115"] == [L_A17.id] and "dg115" not in plano.depois
    assert [m.grupo.numeros for m in plano.com(ldc.CRIAR)] == [["z2825"]]
    assert [m.linha.id for m in plano.com(ldc.DESATIVAR)] == [L_A17B.id]


def test_oukitel_c2_avulso_vira_uranyx_c2_com_o_mesmo_id_e_precos():
    linha = _l(3, "dg1032,dg1033", "Oukitel C2 4.256 AVULSO", custos=_custos(k1=600, k5=687))
    r = ldc.agrupar(
        [
            _c("dg1032.ci", "Uranyx C2 4+256", 600),
            _c("dg1033.ci", "Oukitel C2 4.256", 600, ativo=False),
            _c("dg1032+a005.ci", "Uranyx C2 4+256 + Kit", 687, composicao="Kit 5"),
        ]
    )
    plano = ldc.planejar(r, [linha])
    [m] = plano.mudancas
    assert (m.acao, m.linha.id) == (ldc.REAPROVEITAR, linha.id)
    assert m.novos == {"sku": "dg1032", "name": "Uranyx C2 4+256"}
    # Os custos (o que entra no preço) e a categoria não mudam.
    assert [m.valor(f"cost_kit{k}") for k in ldc.KITS] == list(linha.custos)
    assert m.valor("segment_id") == linha.segment_id
    # O inativo sai da tela Vendas.
    assert r.fora["dg1033"] == ldc.FORA_INATIVO and "dg1033" not in plano.depois


def test_p8_sinal_em_8_linhas_e_p7_onda_separada():
    tamanhos = (12, 14, 16, 18, 20, 22, 24, 28)
    codigos = []
    for t in tamanhos:
        desc = f"Mala tamanho {t}"
        codigos += [
            _c(f"b201.{t}.ci", desc, 100 + t, dept="mala", cat=MALAS, produto_modelo="P8 Sinal"),
            _c(f"b202.{t}.ci", desc, 100 + t, dept="mala", cat=MALAS, produto_modelo="P8 Sinal"),
            _c(f"b301.{t}.ci", desc, 100 + t, dept="mala", cat=MALAS, produto_modelo="P7 Onda"),
        ]
    p8 = ",".join(f"b201.{t},b202.{t}" for t in tamanhos)
    linhas = [
        _l(10, p8, "Mala P8 Sinal", dept="mala", seg=MALAS),
        _l(11, ",".join(f"b301.{t}" for t in tamanhos), "Mala P7 Onda", dept="mala", seg=MALAS),
    ]
    r = ldc.agrupar(codigos)
    grupos = r.por_departamento("mala")
    assert [g.numeros for g in grupos if g.produto_modelo == "P8 Sinal"] == [
        [f"b201.{t}", f"b202.{t}"] for t in tamanhos
    ]
    assert [g.numeros for g in grupos if g.produto_modelo == "P7 Onda"] == [
        [f"b301.{t}"] for t in tamanhos
    ]
    assert len(grupos) == 16 and not r.listas.get(ldc.L_QUASE_IGUAIS)
    plano = ldc.planejar(r, linhas)
    reusos = {m.linha.id: m.grupo.numeros for m in plano.com(ldc.REAPROVEITAR)}
    assert reusos == {linhas[0].id: ["b201.12", "b202.12"], linhas[1].id: ["b301.12"]}
    novas = plano.com(ldc.CRIAR)
    assert len(novas) == 14
    assert {m.origem.id for m in novas} == {linhas[0].id, linhas[1].id}
    assert {m.valor("name") for m in novas} == {f"Mala tamanho {t}" for t in tamanhos[1:]}


def test_kit_n_do_celular_vai_para_o_cost_kit_do_aparelho_e_nao_vira_linha():
    """dg1029+a004 (Kit 3) entra no kit 3 da linha do C50; cores com custos diferentes: o maior.
    Sem Composto do kit 2: o cost_kit2 fica como está. O Kit 1 não muda o cost_kit1."""
    linha = _l(4, "dg1029,dg1031", "Uranyx C50 4+128", custos=_custos(k1=500, k2=540, k3=555))
    r = ldc.agrupar(
        [
            _c("dg1029.ci", "Uranyx C50 4+128", 500),
            _c("dg1031.ci", "Uranyx C50 4+128", 500),
            _c("dg1029+a001.ci", "Uranyx C50 4+128 + Carregador", "504.50", composicao="Kit 1"),
            _c("dg1029+a004.ci", "Uranyx C50 4+128 + Fone", 560, composicao="kit  3"),
            _c("dg1031+a004.ci", "Uranyx C50 4+128 + Fone", 565, composicao="Kit 3"),
            # Kit sem a linha do aparelho (dg2000 com Vendas = Não): não vira linha, listado.
            _c("dg2000.ci", "Uranyx X", 100, vendas=False),
            _c("dg2000+a004.ci", "Uranyx X + Fone", 160, composicao="Kit 3"),
        ]
    )
    assert [g.numeros for g in r.grupos] == [["dg1029", "dg1031"]]
    assert r.grupos[0].custos_kit == {3: Decimal("565.00")}
    assert r.fora["dg2000+a004"] == ldc.FORA_KIT_SEM_APARELHO
    assert r.listas[ldc.L_KIT_SEM_APARELHO] == ["dg2000+a004 (Kit 3; aparelho dg2000 sem linha)"]
    plano = ldc.planejar(r, [linha])
    [m] = plano.mudancas
    assert (m.acao, m.linha.id, m.novos) == (
        ldc.REAPROVEITAR,
        linha.id,
        {"cost_kit3": Decimal("565.00")},
    )
    assert plano.depois["dg1029+a004"] == str(linha.id)


def test_composto_sem_kit_n_e_o_de_mala_sao_linha_propria():
    r = ldc.agrupar(
        [
            _c("dg1056.ci", "Uranyx WP200 PRO 36.512", 1800),
            _c("dg1056+a019.ci", "Uranyx WP200 PRO 36.512 + Tag", 2000),
            # "+" marcado como Simples conta como Composto (listado).
            _c("dg1057+a019.ci", "Uranyx WP200 PRO 36.512 + Tag", 2000, kit=False),
            # Mala: o kit é linha própria, separado do Simples de mesma Descrição e custo.
            _c("b007.20.ci", "Mala tamanho 20", 300, dept="mala", cat=MALAS),
            _c("b007.8.20.ci", "Mala tamanho 20", 300, dept="mala", cat=MALAS, kit=True),
        ]
    )
    assert {g.sku: g.composto for g in r.grupos} == {
        "dg1056": False,
        "dg1056+a019,dg1057+a019": True,
        "b007.20": False,
        "b007.8.20": True,
    }
    assert r.listas[ldc.L_COMPOSTO_SEM_KIT] == [
        "dg1056+a019 (Uranyx WP200 PRO 36.512 + Tag; composição: nenhuma)",
        "dg1057+a019 (Uranyx WP200 PRO 36.512 + Tag; composição: nenhuma)",
    ]
    assert r.listas[ldc.L_MAIS_SIMPLES] == ["dg1057+a019 (Uranyx WP200 PRO 36.512 + Tag)"]


def test_numero_com_duas_descricoes_para_e_so_maiuscula_vai_para_a_lista():
    r = ldc.agrupar(
        [
            _c("uaf001m1.6l.ci", "Pote 6L", 50, dept="eletro", cat=AIR),
            _c("uaf001m1.6l.sp", "Airfryer vidro 6L", 50, dept="eletro", cat=AIR),
            # Outro número (a voltagem): não é parada.
            _c("uaf001m1.220.ci", "Airfryer vidro 220v", 400, dept="eletro", cat=AIR),
            _c("dg053+a003.ci", f"{A17} + Relogio", 702, composicao="Kit 2"),
            _c("dg053+a003.sp", f"{A17} + relógio", 702, composicao="Kit 2"),
        ]
    )
    assert r.paradas == [
        "uaf001m1.6l: uaf001m1.6l.ci “Pote 6L” × uaf001m1.6l.sp “Airfryer vidro 6L”"
    ]
    assert r.listas[ldc.L_TAGS_MAIUSCULA] == [
        f"dg053+a003: dg053+a003.ci “{A17} + Relogio” × dg053+a003.sp “{A17} + relógio” → "
        f"“{A17} + Relogio”"
    ]
    assert ldc.planejar(r, []).paradas == r.paradas


def test_descricao_letra_a_letra_e_a_lista_das_quase_iguais():
    """Maiúscula e acento contam (como o Excel de 05/12); só os espaços repetidos não."""
    r = ldc.agrupar(
        [
            _c("b007.20.ci", "Mala tamanho 20 + Acessorios", 300, dept="mala", cat=MALAS),
            _c("b008.20.ci", " Mala  tamanho 20 + Acessorios", 300, dept="mala", cat=MALAS),
            _c("b089.20.ci", "Mala tamanho 20 + Acessórios", 300, dept="mala", cat=MALAS),
        ]
    )
    assert [g.numeros for g in r.grupos] == [["b007.20", "b008.20"], ["b089.20"]]
    assert r.listas[ldc.L_QUASE_IGUAIS] == [
        "Mala tamanho 20 + Acessorios [b007.20,b008.20] × Mala tamanho 20 + Acessórios [b089.20]"
    ]


def test_fora_da_tela_vendas_e_as_linhas_que_insumos_e_sem_centro_seguram():
    r = ldc.agrupar(
        [
            _c("a007.ci", "Cabo Tipo C", 3, dept=None, centro="Insumos"),
            _c("z2831.ci", "Sem centro", 10, dept=None, centro=""),
            _c("x500.ci", "Outro", 10, dept=None, centro="Contabilidade"),
            _c("z2837.ci", "Sem categoria", 10, cat=None),
        ]
    )
    assert r.grupos == [] and r.fora == {
        "a007": ldc.FORA_INSUMOS,
        "z2831": ldc.FORA_SEM_CENTRO,
        "x500": f"{ldc.FORA_OUTRO_CENTRO} (Contabilidade)",
        "z2837": ldc.FORA_SEM_CATEGORIA,
    }
    cabo, sem_centro, sem_cat = (
        _l(5, "a007", "Cabo"),
        _l(6, "z2831", "Z"),
        _l(7, "z2837", "Z37"),
    )
    plano = ldc.planejar(r, [cabo, sem_centro, sem_cat])
    acoes = {m.linha.id: (m.acao, m.motivos) for m in plano.mudancas}
    assert acoes == {
        cabo.id: (ldc.SEGURADA, ["a007 (Insumos)"]),
        sem_centro.id: (ldc.SEGURADA, ["z2831 (sem Centro de custo)"]),
        sem_cat.id: (ldc.DESATIVAR, []),
    }
    assert plano.gravam == [plano.da_chave()[str(sem_cat.id)]]


def test_linha_protegida_so_desativa_com_ok():
    fixado = _l(8, "dg901", "Fixado")
    protecoes = {fixado.id: ["preço fixado (1 contas)"]}
    plano = ldc.planejar(ldc.Resultado(), [fixado], protecoes=protecoes)
    [m] = plano.mudancas
    assert (m.acao, m.motivos, plano.gravam) == (ldc.PROTEGIDA, ["preço fixado (1 contas)"], [])
    plano = ldc.planejar(ldc.Resultado(), [fixado], protecoes=protecoes, desativar_protegidas=True)
    [m] = plano.mudancas
    assert (m.acao, m.novos, m.motivos) == (
        ldc.DESATIVAR,
        {"is_active": False},
        ["preço fixado (1 contas)"],
    )
    # Linha inativa não entra no casamento (nem casa com o cadastro).
    inativa = _l(9, "dg052", "Inativa", ativa=False)
    plano = ldc.planejar(ldc.agrupar(_a17()), [inativa])
    assert plano.com(ldc.REAPROVEITAR) == [] and "dg052" not in plano.antes


def test_empate_mesma_condicao_e_categoria_depois_o_menor_id():
    codigos = [_c("dg060.ci", "Uranyx Y", 100), _c("dg061.ci", "Uranyx Y", 100)]
    # La (menor id) é de outra categoria; Lb é da mesma: Lb fica com o grupo.
    la, lb = _l(20, "dg060", "La", seg=ROB), _l(30, "dg061", "Lb")
    plano = ldc.planejar(ldc.agrupar(codigos), [la, lb])
    [reuso] = plano.com(ldc.REAPROVEITAR)
    assert reuso.linha.id == lb.id and reuso.vieram == {"dg060": [la]}
    assert [m.linha.id for m in plano.com(ldc.DESATIVAR)] == [la.id]
    # Tudo igual: o menor id.
    la = _l(20, "dg060", "La")
    plano = ldc.planejar(ldc.agrupar(codigos), [la, lb])
    assert plano.com(ldc.REAPROVEITAR)[0].linha.id == la.id


def test_garantia_a_mais_comum_e_sem_garantia_fica_a_da_linha():
    r = ldc.agrupar(
        [
            _c("dg070.ci", "Uranyx G", 100, garantia_meses=12),
            _c("dg071.ci", "Uranyx G", 100, garantia_meses=6),
            _c("dg072.ci", "Uranyx G", 100, garantia_meses=12),
            _c("dg080.ci", "Uranyx H", 100, garantia_meses=None),
        ]
    )
    assert [(g.numeros, g.garantia_meses) for g in r.grupos] == [
        (["dg070", "dg071", "dg072"], 12),
        (["dg080"], None),
    ]
    assert r.listas[ldc.L_GARANTIA] == [
        "Uranyx G [dg070,dg071,dg072]: dg070 12, dg071 6, dg072 12 → 12"
    ]
    linha = _l(40, "dg080", "Uranyx H", garantia_meses=9, custos=_custos(k1=100))
    [m] = ldc.planejar(r, [linha]).com(ldc.REAPROVEITAR)
    assert m.linha.id == linha.id and m.novos == {}


def test_casamento_pelo_corte_de_sku_match():
    """Mala e "+": o código inteiro; Celular/Eletro: o mais específico vence."""
    assert ldc.numero_casa("b201.20", "mala", {"b201.20"}, set())
    assert not ldc.numero_casa("b201", "mala", {"b201.20"}, set())
    assert not ldc.numero_casa("b201.20", "mala", {"b201"}, set())
    assert ldc.numero_casa("dg052", "celular", {"dg052", "dg053"}, set())
    assert ldc.numero_casa("dg052+a003", "celular", {"dg052+a003"}, set())
    assert not ldc.numero_casa("dg052+a003", "celular", {"dg052"}, set())
    assert ldc.numero_casa("uaf001m1.6l", "eletro", {"uaf001m1.6l", "uaf001m1.220"}, set())
    indice = ldc.IndiceLinhas("mala", [("L", {"b201.20"}), ("M", {"b201.24"})])
    assert indice.numeros("b201.20") == ["L"] and indice.numeros("b201.22") == []


def test_ordem_de_gravar_nao_bate_na_chave_unica():
    """(user_id, sku, department): a que fica com o sku que outra ainda tem vai depois dela."""
    d = UUID(int=1)
    assert ldc.ordenar_trocas([("A", d, "celular", "x", "y"), ("B", d, "celular", "y", "z")]) == [
        "B",
        "A",
    ]
    with pytest.raises(ValueError, match="ciclo"):
        ldc.ordenar_trocas([("A", d, "celular", "x", "y"), ("B", d, "celular", "y", "x")])
    # department vazio nunca disputa; dono diferente também não.
    assert ldc.ordenar_trocas([("A", d, None, "x", "y"), ("B", d, None, "y", "x")]) == ["A", "B"]
    assert ldc.ordenar_trocas(
        [("A", d, "celular", "x", "y"), ("B", UUID(int=2), "celular", "y", "x")]
    ) == ["A", "B"]


def test_le_o_csv_de_produtos_do_erp_com_o_custo():
    texto = (
        "\ufeffCódigo;Descrição;Tipo;Situação;Unidade;Custo inicial;Categoria\n"
        "dg052.ci;Uranyx A17;simple;active;UN;650.00;Eletrônicos > Celular\n"
        "dg052+a001.ci;Uranyx A17 + Carregador;kit;inactive;UN;654,50;Celular\n"
        "'=x;Nome;simple;;UN;;\n"
    )
    a, b, c = carga.ler_produtos_csv(texto)
    assert (a.sku, a.tipo, a.ativo, a.categoria, a.custo) == (
        "dg052.ci",
        "simple",
        True,
        "Celular",
        Decimal("650.00"),
    )
    assert (b.ativo, b.custo) == (False, Decimal("654.50"))
    assert (c.sku, c.ativo, c.custo) == ("=x", True, None)
    with pytest.raises(carga.CargaError, match="não tem as colunas"):
        carga.ler_produtos_csv("Código;NCM\nb001;1")


def test_planejar_desfazer_so_mexe_no_que_a_carga_deixou():
    u = [UUID(int=n) for n in range(1, 6)]
    deixada = {"sku": "a", "name": "Novo", "is_active": True}
    voltas = [
        carga.Volta(5, u[0], ldc.CRIAR, None, deixada),  # criada, nada pendurado: apaga
        carga.Volta(4, u[1], ldc.CRIAR, None, deixada),  # criada, com preço: desativa
        carga.Volta(3, u[2], ldc.REAPROVEITAR, {"sku": "b", "name": "Velho"}, deixada),
        carga.Volta(2, u[3], ldc.REAPROVEITAR, {"sku": "c"}, deixada),  # mexeram depois
        carga.Volta(1, u[4], ldc.CRIAR, None, deixada),  # já apagada
    ]
    atuais = {u[0]: deixada, u[1]: deixada, u[2]: deixada, u[3]: {**deixada, "name": "Outro"}}
    carga.planejar_desfazer(voltas, atuais, {u[1]})
    assert [v.acao for v in voltas] == [
        carga.APAGAR,
        carga.DESLIGAR,
        carga.DEVOLVER,
        "",
        carga.JA_FOI,
    ]
    assert voltas[3].detalhe == "alguém mexeu na linha depois da carga: não mexo"


def test_desfazer_olha_so_as_colunas_da_carga():
    """A recontagem do MEGA (midias_contadas_em, todo dia, em toda linha com pasta) e o EAN
    digitado na tela não tiram a linha reaproveitada do desfazer; na linha nova com dado digitado,
    desativa e guarda (não apaga)."""
    u = [UUID(int=n) for n in range(1, 3)]
    deixada = {"sku": "a", "name": "Novo", "is_active": True, "ean": None, "fotos_count": 3}
    voltas = [
        carga.Volta(2, u[0], ldc.CRIAR, None, deixada),
        carga.Volta(1, u[1], ldc.REAPROVEITAR, {"sku": "b", "name": "Velho"}, deixada),
    ]
    mexida_fora = {**deixada, "ean": "7908000000001", "midias_contadas_em": "2026-12-07"}
    carga.planejar_desfazer(voltas, {u[0]: mexida_fora, u[1]: mexida_fora}, set())
    assert [v.acao for v in voltas] == [carga.DESLIGAR, carga.DEVOLVER]


def test_desfazer_linha_nova_ignora_a_recontagem_do_mega_e_nao_a_pasta_trocada():
    """A linha nova herdou da origem o EAN e a pasta do MEGA (a carga gravou: está na `deixada`).
    A recontagem do MEGA (fotos/vídeos/embalagens e midias_contadas_em, todo dia às 07h25) não
    impede apagar; pasta ou EAN trocados depois da carga = alguém mexeu (desativa, não apaga)."""
    u = [UUID(int=n) for n in range(1, 5)]
    deixada = {
        "sku": "b201.24",
        "name": "Mala tamanho 24",
        "is_active": True,
        "ean": "7908000000001",
        "fotos_path": "Malas/P8 Sinal",
        "fotos_count": 7,
        "videos_count": 2,
        "embalagens_count": 3,
        "midias_contadas_em": None,
    }
    recontada = {
        **deixada,
        "fotos_count": 9,
        "videos_count": 0,
        "embalagens_count": 4,
        "midias_contadas_em": "2026-12-07T07:25:00-03:00",
    }
    voltas = [carga.Volta(n, u[n], ldc.CRIAR, None, deixada) for n in range(4)]
    atuais = {
        u[0]: dict(deixada),
        u[1]: recontada,
        u[2]: {**recontada, "fotos_path": "Malas/Outra pasta"},
        u[3]: {**deixada, "ean": "7908000000099"},
    }
    carga.planejar_desfazer(voltas, atuais, set())
    assert [v.acao for v in voltas] == [
        carga.APAGAR,
        carga.APAGAR,
        carga.DESLIGAR,
        carga.DESLIGAR,
    ]


CERT = UUID(int=777)
HERDADOS = {
    "preco_catalogo": Decimal("1290.00"),
    "certificacao_id": CERT,
    "in_catalog": True,
    "prioridade_estoque": "sp",
    "ean": "7908000000001",
    "fotos_url": "https://mega.nz/folder/p8",
    "fotos_path": "Malas/P8 Sinal",
    "fotos_count": 7,
    "videos_count": 2,
    "embalagens_url": "https://mega.nz/folder/p8-emb",
    "embalagens_path": "Malas/P8 Sinal/Embalagens",
    "embalagens_count": 3,
}


def test_linha_nova_herda_da_origem_e_sem_origem_fica_vazia():
    """Fechamento: a linha NOVA copia da linha de onde vieram mais números do grupo (`_origem`) o
    preço de catálogo, o certificado, o "no catálogo", a prioridade antiga, o EAN e a pasta do MEGA
    (fotos e embalagens, com as contagens); sem origem, nada. A reaproveitada (o mesmo id) fica com
    os dela. O de-para diz o que a nova herdou."""
    codigos = [
        _c("b201.12.ci", "Mala tamanho 12", 112, dept="mala", cat=MALAS, produto_modelo="P8 Sinal"),
        _c("b202.12.ci", "Mala tamanho 12", 112, dept="mala", cat=MALAS, produto_modelo="P8 Sinal"),
        _c("b201.14.ci", "Mala tamanho 14", 114, dept="mala", cat=MALAS, produto_modelo="P8 Sinal"),
        _c("b999.20.ci", "Mala Nova 20", 120, dept="mala", cat=MALAS, produto_modelo="P7 Onda"),
    ]
    p8 = _l(10, "b201.12,b202.12,b201.14", "Mala P8 Sinal", dept="mala", seg=MALAS, **HERDADOS)
    plano = ldc.planejar(ldc.agrupar(codigos), [p8])
    [reuso] = plano.com(ldc.REAPROVEITAR)
    assert reuso.linha.id == p8.id and not set(ldc.HERDADOS) & set(reuso.novos)
    assert {c: reuso.valor(c) for c in ldc.HERDADOS} == HERDADOS  # os dela, sem mudar
    novas = {m.valor("sku"): m for m in plano.com(ldc.CRIAR)}
    assert sorted(novas) == ["b201.14", "b999.20"]
    herda = novas["b201.14"]
    assert herda.origem.id == p8.id
    assert {c: herda.novos[c] for c in ldc.HERDADOS} == HERDADOS
    sem = novas["b999.20"]
    assert sem.origem is None and not set(ldc.HERDADOS) & set(sem.novos)
    assert [sem.valor(c) for c in ldc.HERDADOS] == [None] * len(ldc.HERDADOS)
    # O que o robô do MEGA conta (midias_contadas_em) não vai: a nova nasce "nunca contada".
    assert "midias_contadas_em" not in ldc.HERDADOS and "midias_contadas_em" not in herda.novos
    # O cálculo da simulação usa o preço de catálogo herdado; o de-para diz o que veio.
    leitura = SimpleNamespace(certificados={CERT: "Anatel 01234-22"})
    assert carga._produto_depois(herda, leitura).preco_catalogo == Decimal("1290.00")
    assert carga._produto_depois(sem, leitura).preco_catalogo is None
    assert carga.texto_herda(herda, leitura) == (
        "herda da origem: preço catálogo 1290,00, certificado Anatel 01234-22, pasta do MEGA "
        "Malas/P8 Sinal, EAN 7908000000001, no catálogo, prioridade sp"
    )
    assert carga.texto_herda(sem, leitura) == "" and carga.texto_herda(reuso, leitura) == ""
    so_preco = ldc.Mudanca(ldc.CRIAR, origem=p8, novos={"preco_catalogo": Decimal("80")})
    assert carga.texto_herda(so_preco, leitura) == (
        "herda da origem: preço catálogo 80,00, certificado —, pasta do MEGA —, EAN —"
    )
    # O EAN separado por código sai curto (quantos códigos), e o muito comprido é cortado.
    por_codigo = ldc.Mudanca(
        ldc.CRIAR, origem=p8, novos={"ean": "b201.12: 7908000000001, b202.12: 7908000000002"}
    )
    assert carga.texto_herda(por_codigo, leitura).endswith(", EAN de 2 códigos")
    assert carga._ean_curto("7908000000001 7908000000002") == "EAN 7908000000001 79080…"


# ================================================================ com banco


class _Comandos:
    """Guarda o primeiro verbo de cada comando SQL mandado ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement.lstrip().split(None, 1)[0].upper())


ESCRITA = {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "TRUNCATE"}

# O CSV de produtos do ERP (Código;Descrição;Tipo;Situação;Categoria;Custo inicial). A Descrição é a
# GRAVADA no cadastro (depois da M-646: sem a cor e sem o Produto modelo, que têm coluna
# própria) — desde 09/12/2026 a linha da Vendas mostra esse texto como está, sem limpar de novo
# (linhas_do_cadastro_leitura.descricao_do_cadastro). Antes a cena tinha os nomes do Bling
# ("… - Preto", "Mala P8 Sinal tamanho 20 - Preto") e contava com a limpeza.
ERP = [
    # Celular: o A17 (duas cores, o dg053 em duas tags), o Salvado, os kits 1 e 2.
    ("dg052.ci", A17, "simple", "active", "Celular", "650.00"),
    ("dg053.ci", A17, "simple", "active", "Celular", "650.00"),
    ("dg053.sp", A17, "simple", "active", "Celular", "650.00"),
    ("dg054.ci", A17, "simple", "active", "Celular", "650.00"),
    ("dg115.ci", A17, "simple", "active", "Celular", "650.00"),
    ("z2825.ci", A17, "simple", "active", "Celular", "665.00"),
    ("dg052+a001.ci", f"{A17} + Carregador", "kit", "active", "Celular", "654.50"),
    ("dg052+a003.ci", f"{A17} + Relogio", "kit", "active", "Celular", "700.00"),
    ("dg053+a003.ci", f"{A17} + Relogio", "kit", "active", "Celular", "702.00"),
    # C50 e o kit 3; o C2 (o Oukitel inativo); o WP200 + Tag (Composto sem Kit N).
    ("dg1029.ci", "Uranyx C50 4+128", "simple", "active", "Celular", "500.00"),
    ("dg1029+a004.ci", "Uranyx C50 4+128 + Fone", "kit", "active", "Celular", "560.00"),
    ("dg1032.ci", "Uranyx C2 4+256", "simple", "active", "Celular", "600.00"),
    ("dg1033.ci", "Oukitel C2 4.256", "simple", "inactive", "Celular", "600.00"),
    ("dg1056+a019.ci", "Uranyx WP200 PRO 36.512 + Tag", "kit", "active", "Celular", "2000.00"),
    # Insumos; os inativos das linhas Velho e Fixado; um serviço (fora).
    ("a007.ci", "Cabo Tipo C", "simple", "active", "Insumos", "3.00"),
    ("dg900.ci", "Velho", "simple", "inactive", "Celular", "100.00"),
    ("dg901.ci", "Fixado", "simple", "inactive", "Celular", "100.00"),
    ("s001", "Frete", "service", "active", "", ""),
    # Mala: P8 Sinal 20 em duas cores, P8 Sinal 24, P7 Onda 20.
    ("b201.20.ci", "Mala tamanho 20", "simple", "active", "Mala", "200.00"),
    ("b202.20.ci", "Mala tamanho 20", "simple", "active", "Mala", "200.00"),
    ("b201.24.ci", "Mala tamanho 24", "simple", "active", "Mala", "250.00"),
    ("b301.20.ci", "Mala tamanho 20", "simple", "active", "Mala", "200.00"),
    # Eletro: o pote e a airfryer na mesma linha hoje.
    ("uaf001m1.6l.ci", "Pote 6L", "simple", "active", "Eletro", "50.00"),
    ("uaf001m1.220.ci", "Airfryer vidro 220v", "simple", "active", "Eletro", "400.00"),
]


def _csv_do_erp(extra: tuple = ()) -> str:
    linhas = ["Código;Descrição;Tipo;Situação;Categoria;Custo inicial"]
    linhas += [";".join(p) for p in (*ERP, *extra)]
    return "\ufeff" + "\n".join(linhas) + "\n"


def _produtos(extra: tuple = ()) -> list[carga.ProdutoErp]:
    return carga.ler_produtos_csv(_csv_do_erp(extra))


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    # A lista do Produtos 2 (a margem herdada) lê esta tabela, que só a migration cria; vazia.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{SCHEMA}".pricing_product_variant'))
    tipos = {
        c: ProdutoCadastroTipo(nome=c, chave=c)
        for c in (CHAVE_TAG_ENVIO, CHAVE_COR, CHAVE_CONDICAO, CHAVE_COMPOSICAO, CHAVE_MODELO)
    }
    raiz = {
        n: Segment(name=n, slug=n.lower(), sort_order=i)
        for i, n in enumerate(("Celular", "Mala", "Eletro"))
    }
    db.add_all([*tipos.values(), *raiz.values()])
    await db.flush()
    folha = {
        nome: Segment(parent_id=raiz[pai].id, name=nome, slug=f"f{i}", sort_order=ordem)
        for i, (pai, nome, ordem) in enumerate(
            (
                ("Celular", "Regular", 0),
                ("Celular", "Robusto", 1),
                ("Mala", "Malas", 0),
                ("Eletro", "Airfryer", 0),
            )
        )
    }
    cc = {n: CentroCusto(nome=n, segment_id=raiz[n].id, fixo=True) for n in raiz}
    cc["Insumos"] = CentroCusto(nome="Insumos", fixo=True)
    db.add_all([*folha.values(), *cc.values()])
    await db.flush()

    def _cad(tipo: str, nome: str, **kw) -> ProdutoCadastro:
        c = ProdutoCadastro(tipo_id=tipos[tipo].id, nome=nome, **kw)
        db.add(c)
        return c

    for t in TAGS:
        _cad(CHAVE_TAG_ENVIO, t)
    cor = {n: _cad(CHAVE_COR, n) for n in ("Preto", "Azul")}
    cond = {n: _cad(CHAVE_CONDICAO, n) for n in ("Novo", "Salvado")}
    for nome, estrutura in (("Kit 1", "+a001"), ("Kit 2", "+a003"), ("Kit 3", "+a004")):
        _cad(CHAVE_COMPOSICAO, nome, centro_custo_id=cc["Celular"].id, estrutura=estrutura)
    modelo = {
        n: _cad(CHAVE_MODELO, n, centro_custo_id=cc["Mala"].id) for n in ("P8 Sinal", "P7 Onda")
    }
    await db.flush()

    def _regra(base, centro, categoria, garantia, cor_=None, cond_=None, modelo_=None):
        db.add(
            ProdutoRegra(
                sku_base=base,
                centro_custo_id=cc[centro].id,
                categoria_venda_id=folha[categoria].id if categoria else None,
                garantia_meses=garantia,
                cor_id=cor[cor_].id if cor_ else None,
                produto_modelo_id=modelo[modelo_].id if modelo_ else None,
            )
        )
        if cond_:
            db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=cond[cond_].id))

    for base, cor_ in (("dg052", "Preto"), ("dg053", "Azul"), ("dg054", "Preto")):
        _regra(base, "Celular", "Regular", 12, cor_, "Novo")
    _regra("dg115", "Celular", "Regular", 12, "Preto", "Novo")
    _regra("z2825", "Celular", "Regular", 12, "Preto", "Salvado")
    for base in ("dg052+a001", "dg052+a003", "dg053+a003", "dg1029+a004", "dg1056+a019"):
        _regra(base, "Celular", "Regular", 12, None, "Novo")
    _regra("dg1029", "Celular", "Regular", 12, "Preto", "Novo")
    _regra("dg1032", "Celular", "Regular", 12, "Preto", "Novo")
    _regra("a007", "Insumos", None, None)
    for base, cor_, modelo_ in (
        ("b201.20", "Preto", "P8 Sinal"),
        ("b202.20", "Azul", "P8 Sinal"),
        ("b201.24", "Preto", "P8 Sinal"),
        ("b301.20", "Preto", "P7 Onda"),
    ):
        _regra(base, "Mala", "Malas", 3, cor_, None, modelo_)
    for base in ("uaf001m1.6l", "uaf001m1.220"):
        _regra(base, "Eletro", "Airfryer", 3)
    db.add(ProdutoRegraCarga(nome=CARGA_VENDAS_M525, copia="produto_regras_backup_m525_teste"))

    def _linha(sku, nome, seg, garantia=12, **custos):
        return PricingProduct(
            user_id=admin.id,
            sku=sku,
            name=nome,
            segment_id=folha[seg].id,
            garantia_meses=garantia,
            **{"cost_kit1": Decimal("0"), **{c: Decimal(str(v)) for c, v in custos.items()}},
        )

    linha = {
        "a17": _linha(
            "dg052,dg053,dg054,dg115",
            "uranyx A17 pro max 12.128",
            "Regular",
            6,
            cost_kit1=640,
            cost_kit2=700,
        ),
        "a17b": _linha("dg054", "A17 avulso", "Robusto", cost_kit1=640),
        "c50": _linha(
            "dg1029", "Uranyx C50 4+128", "Regular", cost_kit1=500, cost_kit2=540, cost_kit3=555
        ),
        "c2": _linha("dg1032,dg1033", "Oukitel C2 4.256 AVULSO", "Regular", cost_kit1=600),
        "velho": _linha("dg900", "Velho", "Regular", cost_kit1=100),
        "fixado": _linha("dg901", "Fixado", "Regular", cost_kit1=100),
        "cabo": _linha("a007", "Cabo", "Regular", cost_kit1=3),
        "p8": _linha("b201.20,b202.20,b201.24,b301.20", "Mala P8 Sinal", "Malas", 3, cost_kit1=190),
        "air": _linha("uaf001m1.6l, uaf001m1.220", "Airfryer", "Airfryer", 3, cost_kit1=45),
    }
    db.add_all(linha.values())

    def _conta(nome, centro, kit):
        return PricingAccount(
            user_id=admin.id,
            name=nome,
            platform=PricingPlatform.SHOPEE,
            segment_id=raiz[centro].id,
            kit_number=kit,
            commission=Decimal("0.2"),
            margin1=Decimal("0.1"),
            shipping1=Decimal("10"),
            margin2=Decimal("0.15"),
            shipping2=Decimal("12"),
        )

    conta = {"k1": _conta("Shopee K1", "Celular", 1), "k3": _conta("Shopee K3", "Celular", 3)}
    conta["mala"] = _conta("Shopee Mala", "Mala", 1)
    db.add_all(conta.values())
    await db.flush()
    db.add(
        PricingOverride(
            user_id=admin.id,
            pricing_product_id=linha["fixado"].id,
            pricing_account_id=conta["k1"].id,
            price_override=Decimal("999"),
        )
    )
    await db.commit()
    # Só os ids: o rollback da simulação expira os objetos da sessão.
    yield SimpleNamespace(
        admin=admin.id,
        linha={k: v.id for k, v in linha.items()},
        folha={k: v.id for k, v in folha.items()},
        conta={k: v.id for k, v in conta.items()},
    )
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def _linhas(db: AsyncSession) -> dict[UUID, dict]:
    """Cada linha inteira (menos updated_at), como a cópia a guarda."""
    await db.commit()
    rows = await db.execute(
        text(f"SELECT id, (to_jsonb(p) - 'updated_at')::text FROM \"{SCHEMA}\".pricing_products p")
    )
    return {UUID(str(i)): json.loads(j) for i, j in rows.all()}


def _por_sku(linhas: dict[UUID, dict]) -> dict[str, dict]:
    return {v["sku"]: v for v in linhas.values()}


def _dec(v) -> Decimal | None:
    return None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))


async def test_simular_nao_grava_nada(db: AsyncSession, cena):
    antes = await _linhas(db)
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, _produtos(), gravar_=False, saida=saida.append)
    assert comandos.sql and not (ESCRITA & set(comandos.sql)), Counter(comandos.sql)
    assert feito == Counter() and await _linhas(db) == antes
    assert plano.paradas == []
    assert saida[0] == (
        "M-526 — linhas da tela Vendas pelo cadastro: SIMULAÇÃO, nada é gravado (para gravar, "
        "--gravar)"
    )
    assert (
        "  Celular: hoje 7 → depois 7 (o Excel de 05/12 esperava 60 (+1)) — reaproveitadas 3, "
        "novas 2, desativadas 2, protegidas 1, seguras 1" in saida
    )
    assert (
        "  Mala: hoje 1 → depois 3 (o Excel de 05/12 esperava 177) — reaproveitadas 1, novas 2, "
        "desativadas 0, protegidas 0, seguras 0" in saida
    )
    assert (
        "  Eletro: hoje 1 → depois 2 (o Excel de 05/12 esperava 14) — reaproveitadas 1, novas 1, "
        "desativadas 0, protegidas 0, seguras 0" in saida
    )
    assert saida[-1] == "\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar"


async def test_simulacao_mostra_o_que_muda_por_departamento(db: AsyncSession, cena):
    plano, leitura, rel = await carga.planejar_tudo(db, _produtos())
    await db.rollback()
    ids = cena.linha
    acoes = {m.chave: m.acao for m in plano.mudancas if m.linha is not None}
    assert acoes == {
        str(ids["a17"]): ldc.REAPROVEITAR,
        str(ids["c50"]): ldc.REAPROVEITAR,
        str(ids["c2"]): ldc.REAPROVEITAR,
        str(ids["p8"]): ldc.REAPROVEITAR,
        str(ids["air"]): ldc.REAPROVEITAR,
        str(ids["a17b"]): ldc.DESATIVAR,
        str(ids["velho"]): ldc.DESATIVAR,
        str(ids["fixado"]): ldc.PROTEGIDA,
        str(ids["cabo"]): ldc.SEGURADA,
    }
    novas = sorted(m.valor("sku") for m in plano.com(ldc.CRIAR))
    assert novas == ["b201.24", "b301.20", "dg1056+a019", "uaf001m1.220", "z2825"]
    m = plano.da_chave()
    # A Descrição sem a cor, a condição e o fabricante (as cores juntas).
    assert m[str(ids["a17"])].novos == {
        "name": A17,
        "garantia_meses": 12,
        "cost_kit1": Decimal("650.00"),
        "cost_kit2": Decimal("702.00"),
    }
    assert m[str(ids["c2"])].novos == {"sku": "dg1032", "name": "Uranyx C2 4+256"}
    assert m[str(ids["c50"])].novos == {"cost_kit3": Decimal("560.00")}
    assert m[str(ids["p8"])].novos == {
        "sku": "b201.20,b202.20",
        "name": "Mala tamanho 20",
        "cost_kit1": Decimal("200.00"),
    }
    assert m[str(ids["air"])].novos == {
        "sku": "uaf001m1.6l",
        "name": "Pote 6L",
        "cost_kit1": Decimal("50.00"),
    }
    p7 = next(x for x in plano.com(ldc.CRIAR) if x.valor("sku") == "b301.20")
    assert (p7.valor("name"), p7.grupo.produto_modelo, p7.origem.id) == (
        "Mala tamanho 20",
        "P7 Onda",
        ids["p8"],
    )

    def _itens(dept, secao, *campos):
        return {tuple(getattr(i, c) for c in campos) for i in rel.de(dept, secao)}

    assert _itens(
        "celular", carga.S_CUSTO_KIT, "antes", "conta", "valor_antes", "valor_depois"
    ) == {
        ("“uranyx A17 pro max 12.128”", "kit 1", "640,00", "650,00"),
        ("“uranyx A17 pro max 12.128”", "kit 2", "700,00", "702,00"),
        ("“Uranyx C50 4+128”", "kit 3", "555,00", "560,00"),
    }
    assert _itens("mala", carga.S_CUSTO_KIT, "valor_antes", "valor_depois") == {
        ("190,00", "200,00")
    }
    assert _itens("celular", carga.S_SAEM, "codigos", "detalhe") == {
        ("dg900", "inativo"),
        ("dg1033", "inativo"),
    }
    assert _itens("celular", carga.S_MUDAM, "codigos", "depois") == {
        ("dg054", f"“{A17}”"),
        ("z2825", f"“{A17}” (nova)"),
        ("dg1056+a019", "“Uranyx WP200 PRO 36.512 + Tag” (nova)"),
    }
    assert _itens("mala", carga.S_MUDAM, "codigos", "antes", "depois") == {
        ("b201.24", "“Mala P8 Sinal”", "“Mala tamanho 24” (nova)"),
        ("b301.20", "“Mala P8 Sinal”", "“Mala tamanho 20” (nova)"),
    }
    [duas] = rel.de("celular", carga.S_DUAS)
    assert duas.codigos == "dg054" and set(duas.antes.split(" e ")) == {
        "“uranyx A17 pro max 12.128”",
        "“A17 avulso”",
    }
    [protegida] = rel.de("celular", carga.S_PROTEGIDA)
    assert protegida.detalhe == "preço fixado (1 contas)"
    # Preço por código e conta: o C2 não muda; o C50 só na conta do kit 3.
    precos = rel.de("celular", carga.S_PRECO)
    assert not [i for i in precos if i.codigos == "dg1032"]
    assert {i.conta for i in precos if i.codigos == "dg1029"} == {"Shopee K3 (kit 3)"}
    assert {i.conta for i in precos if i.codigos == "dg052, dg053, dg054, dg115"} == {
        "Shopee K1 (kit 1)",
        "Shopee K3 (kit 3)",
    }
    assert {(i.antes, i.valor_antes) for i in precos if i.codigos == "z2825"} == {
        ("(sem linha)", "—")
    }
    # As listas e o que fica fora.
    assert _itens("", carga.S_FORA, "codigos", "detalhe") == {("a007", "Insumos (1)")}
    listas = {i.antes for i in rel.itens if i.secao == carga.S_LISTA}
    assert {ldc.L_KIT1, ldc.L_KIT_CUSTOS, ldc.L_COMPOSTO_SEM_KIT} <= listas
    assert leitura.carga_m525


async def test_linha_de_comando_simula_por_conexao_so_leitura(
    db: AsyncSession, cena, tmp_path, capsys
):
    antes = await _linhas(db)
    arquivo = tmp_path / "produtos.csv"
    arquivo.write_text(_csv_do_erp(), encoding="utf-8")
    lista = tmp_path / "m526.csv"
    args = carga._argumentos(["--produtos-csv", str(arquivo), "--csv", str(lista), "--tudo"])
    assert await carga._rodar(args) == 0
    fora = capsys.readouterr().out
    assert "SIMULAÇÃO, nada é gravado" in fora and "Para gravar: --gravar" in fora
    assert await _linhas(db) == antes
    linhas = lista.read_text(encoding="utf-8-sig").splitlines()
    assert (
        linhas[0]
        == "Departamento;Seção;Códigos;Antes;Depois;Conta;Valor antes;Valor depois;Detalhe"
    )
    assert any(x.startswith("Celular;cost_kit muda;;“Uranyx C50 4+128”;") for x in linhas)
    engine = carga._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(text(f'UPDATE "{SCHEMA}".pricing_products SET name = name'))
    finally:
        await engine.dispose()
    with pytest.raises(SystemExit):
        carga._argumentos(["--simular", "--gravar"])
    # Sem cópia, o desfazer não tem o que fazer.
    assert await carga._rodar(carga._argumentos(["--desfazer"])) == 0
    assert "Nada a desfazer: não achei nenhuma cópia desta carga." in capsys.readouterr().out


async def test_gravar_reaproveita_cria_desativa_com_copia_e_historico(db: AsyncSession, cena):
    antes = await _linhas(db)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, _produtos(), gravar_=True, saida=saida.append, dia=DIA)
    assert feito == Counter(
        {
            ldc.REAPROVEITAR: 5,
            ldc.CRIAR: 5,
            ldc.DESATIVAR: 2,
            "eventos no Histórico": 12,
            "linhas na cópia": 9,
            "vigências da garantia": 1,
        }
    )
    assert f"\nGravado. Cópia completa das linhas em {COPIA}." in saida
    # A garantia do A17 que muda (6 → 12) vira vigência, como no PATCH da tela.
    [vig] = (await db.execute(select(PricingGarantiaPrazo))).scalars().all()
    assert (vig.pricing_product_id, vig.meses_anterior, vig.meses, vig.user_nome) == (
        cena.linha["a17"],
        6,
        12,
        "Sistema (cadastro do produto)",
    )
    depois = await _linhas(db)
    ids = cena.linha
    # Reaproveitadas: o mesmo id (o resto da linha não muda).
    a17 = depois[ids["a17"]]
    assert (a17["sku"], a17["name"], a17["garantia_meses"]) == ("dg052,dg053,dg054,dg115", A17, 12)
    assert [_dec(a17[f"cost_kit{k}"]) for k in (1, 2, 3)] == [
        Decimal("650.00"),
        Decimal("702.00"),
        None,
    ]
    c2 = depois[ids["c2"]]
    assert (c2["sku"], c2["name"], _dec(c2["cost_kit1"])) == (
        "dg1032",
        "Uranyx C2 4+256",
        Decimal("600.00"),
    )
    assert _dec(depois[ids["c50"]]["cost_kit3"]) == Decimal("560.00")
    assert depois[ids["p8"]]["sku"] == "b201.20,b202.20"
    assert depois[ids["air"]]["sku"] == "uaf001m1.6l"
    for k in ("a17", "c2", "c50", "p8", "air", "fixado", "cabo"):
        assert depois[ids[k]]["is_active"] is True, k
        assert {c: v for c, v in depois[ids[k]].items() if c not in ldc.COLUNAS} == {
            c: v for c, v in antes[ids[k]].items() if c not in ldc.COLUNAS
        }, k
    # Desativadas, nunca apagadas; a protegida e a segura ficam como estão.
    assert depois[ids["a17b"]]["is_active"] is False and depois[ids["velho"]]["is_active"] is False
    assert (
        depois[ids["fixado"]] == antes[ids["fixado"]] and depois[ids["cabo"]] == antes[ids["cabo"]]
    )
    # Novas: o dono das linhas, department vazio, a categoria e a garantia do produto.
    novas = {v["sku"]: v for i, v in depois.items() if i not in antes}
    assert sorted(novas) == ["b201.24", "b301.20", "dg1056+a019", "uaf001m1.220", "z2825"]
    z = novas["z2825"]
    assert (z["name"], _dec(z["cost_kit1"]), z["user_id"], z["department"]) == (
        A17,
        Decimal("665.00"),
        str(cena.admin),
        None,
    )
    assert (z["segment_id"], z["garantia_meses"], z["is_active"]) == (
        str(cena.folha["Regular"]),
        12,
        True,
    )
    assert (novas["b201.24"]["name"], novas["b301.20"]["name"]) == (
        "Mala tamanho 24",
        "Mala tamanho 20",
    )
    assert not [v for v in depois.values() if v["sku"] in ("dg1029+a004", "dg052+a003")]
    # A cópia: todas as linhas de antes (inteiras) e as criadas, com o que a carga fez.
    copia = (
        await db.execute(
            text(
                "SELECT linha_id, acao, linha_antes::text, linha_deixada IS NOT NULL "
                f'FROM "{SCHEMA}"."{COPIA}"'
            )
        )
    ).all()
    assert Counter(r[1] for r in copia) == Counter(
        {ldc.REAPROVEITAR: 5, ldc.CRIAR: 5, ldc.DESATIVAR: 2, "": 2}
    )
    for lid, acao, linha_antes, deixada in copia:
        if acao == ldc.CRIAR:
            assert linha_antes is None and deixada
            continue
        guardada = json.loads(linha_antes)
        guardada.pop("updated_at")
        assert guardada == antes[UUID(str(lid))]
        assert deixada == (acao != "")
    # Histórico: um evento do sistema por linha, dizendo de onde veio o código.
    eventos = (
        (await db.execute(select(HistoricoEvento).where(HistoricoEvento.acao.like("Carga%"))))
        .scalars()
        .all()
    )
    assert len(eventos) == 12 and {e.ator_nome for e in eventos} == {NOME_SISTEMA}
    por_rota = {e.rota: e for e in eventos}
    e = por_rota[f"/api/pricing/products/{ids['a17']}"]
    assert (e.metodo, e.acao) == ("PATCH", f"{carga.MOTIVO}: dg054 veio de “A17 avulso”")
    assert por_rota[f"/api/pricing/products/{ids['c2']}"].acao == carga.MOTIVO
    assert por_rota[f"/api/pricing/products/{ids['velho']}"].acao == (
        f"{carga.MOTIVO}: linha desativada (nenhum produto do cadastro ficou nela)"
    )
    criadas = sorted(e.acao for e in eventos if e.metodo == "POST")
    assert f"{carga.MOTIVO}: linha nova; b201.24 veio de “Mala P8 Sinal”" in criadas
    assert f"{carga.MOTIVO}: linha nova" in criadas  # z2825: não estava em linha nenhuma
    # De novo: nada a gravar e nenhuma cópia nova.
    saida2: list[str] = []
    plano2, feito2 = await carga.rodar(db, _produtos(), gravar_=True, saida=saida2.append, dia=DIA)
    assert plano2.gravam == [] and feito2 == Counter()
    assert (
        saida2[-1] == "\nNada a gravar (as linhas já estão como o cadastro): nenhuma cópia criada."
    )
    assert await _linhas(db) == depois
    saida3: list[str] = []
    await carga.rodar(db, _produtos(), gravar_=False, saida=saida3.append)
    assert saida3[-1] == (
        "\nSIMULAÇÃO — nada foi gravado. As linhas já estão como o cadastro: nada a gravar."
    )


async def test_desativar_protegidas_so_com_a_opcao(db: AsyncSession, cena):
    await carga.rodar(
        db, _produtos(), gravar_=True, desativar_protegidas=True, saida=lambda _: None, dia=DIA
    )
    linhas = await _linhas(db)
    assert linhas[cena.linha["fixado"]]["is_active"] is False
    assert linhas[cena.linha["cabo"]]["is_active"] is True, "Insumos segura a linha sempre"


async def test_desfazer_volta_tudo_e_apaga_as_linhas_criadas(db: AsyncSession, cena):
    antes = await _linhas(db)
    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    gravado = await _linhas(db)
    # Simular o desfazer não muda nada.
    saida: list[str] = []
    voltas, feito = await carga.desfazer(db, gravar_=False, saida=saida.append)
    assert feito == Counter() and await _linhas(db) == gravado
    assert Counter(v.acao for v in voltas) == Counter({carga.DEVOLVER: 7, carga.APAGAR: 5})
    assert saida[0] == (
        f"M-526 — DESFAZER pela cópia {COPIA}: SIMULAÇÃO, nada é gravado (para desfazer, "
        "--desfazer --gravar)"
    )
    # Desfazer de verdade: tudo volta ao que era; as 5 linhas novas somem.
    voltas, feito = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    assert feito[carga.DEVOLVER] == 7 and feito[carga.APAGAR] == 5
    assert await _linhas(db) == antes
    # A garantia do A17 volta (12 → 6) e isso também vira vigência.
    vigs = (
        (await db.execute(select(PricingGarantiaPrazo).order_by(PricingGarantiaPrazo.id)))
        .scalars()
        .all()
    )
    assert [(v.pricing_product_id, v.meses_anterior, v.meses) for v in vigs] == [
        (cena.linha["a17"], 6, 12),
        (cena.linha["a17"], 12, 6),
    ]
    assert feito["vigências da garantia"] == 1
    [evento] = (
        (
            await db.execute(
                select(HistoricoEvento).where(HistoricoEvento.acao == carga.MOTIVO_DESFAZER)
            )
        )
        .scalars()
        .all()
    )
    assert evento.n_alteracoes == 12
    # De novo: nada mais a desfazer (as linhas da cópia ficam marcadas).
    voltas2, feito2 = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    assert voltas2 == [] and feito2 == Counter()


async def _p8_com_herdados(db: AsyncSession, cena) -> UUID:
    """A linha do P8 com tudo que a linha nova herda (preço de catálogo, certificado, "no
    catálogo", prioridade, EAN e a pasta do MEGA com as contagens) e a data da última contagem do
    MEGA (que NÃO vai). Devolve o id do certificado."""
    cert = FinanceiroSuprimentos(certificado="anatel", numero="01234-22", modelo="P8")
    db.add(cert)
    await db.flush()
    cert_id = cert.id
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == cena.linha["p8"])
        .values(**{**HERDADOS, "certificacao_id": cert_id}, midias_contadas_em=func.now())
    )
    await db.commit()
    return cert_id


async def test_simulacao_mostra_o_que_a_linha_nova_herda_e_o_preco_de_catalogo(
    db: AsyncSession, cena
):
    """A coluna de catálogo da linha nova calcula com o preço herdado (não fica "—"), e o de-para
    diz o que ela herda."""
    await _p8_com_herdados(db, cena)
    base = await db.get(PricingAccount, cena.conta["mala"])
    filha = PricingAccount(
        user_id=cena.admin,
        name="Catálogo Mala",
        platform=PricingPlatform.SHOPEE,
        segment_id=base.segment_id,
        kit_number=1,
        canal="catalogo",
        conta_base_id=base.id,
    )
    db.add(filha)
    await db.commit()
    filha_id = filha.id
    plano, leitura, rel = await carga.planejar_tudo(db, _produtos())
    # O preço da coluna de catálogo antes (linha do P8) e depois (cada linha nova), com as contas
    # ainda carregadas (o rollback abaixo expira os objetos da sessão).
    novas = {m.valor("sku"): m for m in plano.com(ldc.CRIAR)}
    conta = leitura.contas_por_id[filha_id]
    p8 = leitura.linha(cena.linha["p8"])
    tipo_p8 = leitura.tipo_de.get(p8.segment_id)
    antes = carga._preco(conta, carga._produto_antes(p8, leitura), None, tipo_p8, leitura)
    depois = {
        sku: carga._preco(
            conta,
            carga._produto_depois(novas[sku], leitura),
            None,
            leitura.tipo_de.get(novas[sku].valor("segment_id")),
            leitura,
        )
        for sku in ("b201.24", "b301.20")
    }
    await db.rollback()
    assert antes is not None
    assert depois == {"b201.24": antes, "b301.20": antes}
    assert {novas[sku].origem.id for sku in depois} == {cena.linha["p8"]}
    # Na coluna de catálogo, nenhum preço muda (antes saía "—" na linha nova).
    rotulo = "Catálogo Mala (kit 1, catálogo)"
    assert not [i for i in rel.de("mala", carga.S_PRECO) if i.conta == rotulo]
    depara = {i.depois: i.detalhe for i in rel.de("mala", carga.S_DEPARA)}
    herda = (
        "; herda da origem: preço catálogo 1290,00, certificado Anatel 01234-22, pasta do MEGA "
        "Malas/P8 Sinal, EAN 7908000000001, no catálogo, prioridade sp"
    )
    assert depara["“Mala tamanho 24” [b201.24]"].endswith(herda)
    assert depara["“Mala tamanho 20” [b301.20]"].endswith(herda)
    # Sem origem (z2825 não estava em linha nenhuma): nada a herdar, nada no de-para.
    [z] = [i for i in rel.de("celular", carga.S_DEPARA) if i.depois.endswith("[z2825]")]
    assert z.detalhe.endswith("; sem origem")


def _herdados_gravados(v: dict) -> dict:
    """Os campos que a linha nova herda, como estão na linha gravada (jsonb)."""
    return {c: _dec(v[c]) if c == "preco_catalogo" else v[c] for c in ldc.HERDADOS}


async def _recontagem_do_mega(db: AsyncSession) -> int:
    """O robô do MEGA (07h25): regrava as contagens e midias_contadas_em de TODA linha com pasta,
    noutra conexão. Devolve quantas linhas."""
    async with _db.SessionLocal() as outra:
        n = (
            await outra.execute(
                update(PricingProduct)
                .where(PricingProduct.fotos_path.is_not(None))
                .values(
                    fotos_count=9, videos_count=0, embalagens_count=4, midias_contadas_em=func.now()
                )
            )
        ).rowcount
        await outra.commit()
    return n


async def test_gravar_linha_nova_herda_da_origem_e_o_desfazer_ainda_apaga(db: AsyncSession, cena):
    """A linha nova grava da origem o preço de catálogo, o certificado, o "no catálogo", a
    prioridade, o EAN e a pasta do MEGA (fotos e embalagens, com as contagens; a data da contagem
    não); a sem origem fica vazia; a reaproveitada fica com os dela. O desfazer apaga a nova mesmo
    com os herdados (foi a carga que os gravou: não é "alguém digitou") e mesmo depois de uma
    recontagem do MEGA, que agora passa também pela linha nova (ela tem a pasta)."""
    cert_id = await _p8_com_herdados(db, cena)
    antes = await _linhas(db)
    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    depois = await _linhas(db)
    novas = {v["sku"]: v for i, v in depois.items() if i not in antes}
    esperado = {**HERDADOS, "certificacao_id": str(cert_id)}
    for sku in ("b201.24", "b301.20"):
        v = novas[sku]
        assert _herdados_gravados(v) == esperado, sku
        assert v["midias_contadas_em"] is None, sku  # "nunca contada" até o robô passar
    vazio = {c: (False if c == "in_catalog" else None) for c in ldc.HERDADOS}
    assert _herdados_gravados(novas["z2825"]) == vazio
    p8 = depois[cena.linha["p8"]]
    assert _herdados_gravados(p8) == _herdados_gravados(antes[cena.linha["p8"]]) == esperado
    assert p8["midias_contadas_em"] == antes[cena.linha["p8"]]["midias_contadas_em"]
    # O robô do MEGA reconta: o P8 e as 2 linhas novas com a pasta dele.
    assert await _recontagem_do_mega(db) == 3
    voltas, feito = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    assert Counter(v.acao for v in voltas) == Counter({carga.DEVOLVER: 7, carga.APAGAR: 5})
    assert feito[carga.APAGAR] == 5
    agora = await _linhas(db)
    assert set(agora) == set(antes)
    # Tudo volta; no P8 fica só a recontagem do MEGA (fora das colunas da carga).
    recontagem = {"fotos_count", "videos_count", "embalagens_count", "midias_contadas_em"}
    for i, v in antes.items():
        assert {c: x for c, x in agora[i].items() if c not in recontagem} == {
            c: x for c, x in v.items() if c not in recontagem
        }, i
    assert (agora[cena.linha["p8"]]["fotos_count"], agora[cena.linha["p8"]]["videos_count"]) == (
        9,
        0,
    )


async def test_desfazer_desativa_a_linha_nova_com_a_pasta_trocada_depois(db: AsyncSession, cena):
    """Pasta do MEGA trocada na linha nova depois da carga = alguém mexeu: o desfazer desativa (e
    lista), não apaga; a outra linha nova, só recontada pelo MEGA, é apagada."""
    await _p8_com_herdados(db, cena)
    antes = await _linhas(db)
    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    novas = _por_sku({i: v for i, v in (await _linhas(db)).items() if i not in antes})
    trocada, recontada = UUID(novas["b201.24"]["id"]), UUID(novas["b301.20"]["id"])
    await _recontagem_do_mega(db)
    async with _db.SessionLocal() as outra:
        await outra.execute(
            update(PricingProduct)
            .where(PricingProduct.id == trocada)
            .values(fotos_path="Malas/P8 Sinal 24")
        )
        await outra.commit()
    voltas, _ = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    acoes = {v.linha_id: v.acao for v in voltas}
    assert (acoes[trocada], acoes[recontada]) == (carga.DESLIGAR, carga.APAGAR)
    depois = await _linhas(db)
    assert recontada not in depois
    assert (depois[trocada]["is_active"], depois[trocada]["fotos_path"]) == (
        False,
        "Malas/P8 Sinal 24",
    )


async def test_desfazer_apaga_a_linha_nova_depois_que_o_mega_liga_a_caixa_da_pasta(
    db: AsyncSession, cena
):
    """Revisão: a caixa (embalagens) é da PASTA — o robô do MEGA (07h25) e o envio de embalagem
    de qualquer linha da pasta gravam embalagens_path/embalagens_url em TODAS as linhas com a mesma
    pasta de fotos, a nova também (ela herdou a pasta). Isso não é "alguém mexeu na linha nova": o
    desfazer ainda a apaga (a caixa continua no MEGA e na linha de origem, que tem a mesma pasta).
    Usa a função de verdade do robô (mega_midias._aplicar), com o link já em cache (sem sidecar)."""
    from app.services import mega_midias

    await _p8_com_herdados(db, cena)
    # O P8 ainda sem caixa: a pasta de embalagens nasce depois da carga.
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == cena.linha["p8"])
        .values(embalagens_path=None, embalagens_url=None, embalagens_count=None)
    )
    await db.commit()
    antes = await _linhas(db)
    pasta = antes[cena.linha["p8"]]["fotos_path"]
    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    novas = {UUID(v["id"]) for i, v in (await _linhas(db)).items() if i not in antes}
    caixa = f"{pasta}/Embalagens"
    async with _db.SessionLocal() as outra:
        linhas = list(
            (await outra.execute(select(PricingProduct).where(PricingProduct.fotos_path == pasta)))
            .scalars()
            .all()
        )
        # O P8 e as 2 linhas novas que herdaram a pasta dele.
        assert len(linhas) == 3 and len({p.id for p in linhas} & novas) == 2
        await mega_midias._aplicar(
            linhas,
            {"fotos": 9, "videos": 1, "embalagens": 2, "embalagens_pasta": caixa},
            agora=datetime.now(UTC),
            links={caixa: "https://mega.nz/folder/p8-caixa"},
        )
        await outra.commit()
    depois = await _linhas(db)
    com_caixa = {i for i in novas if depois[i]["embalagens_path"] == caixa}
    assert len(com_caixa) == 2  # b201.24 e b301.20, as que herdaram a pasta do P8
    voltas, _ = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    acoes = {v.linha_id: v.acao for v in voltas}
    assert {acoes[i] for i in com_caixa} == {carga.APAGAR}
    assert not com_caixa & set(await _linhas(db))
    # A caixa continua ligada na linha de origem.
    p8 = (await _linhas(db))[cena.linha["p8"]]
    assert (p8["embalagens_path"], p8["embalagens_url"]) == (
        caixa,
        "https://mega.nz/folder/p8-caixa",
    )


async def test_desfazer_nao_mexe_no_que_alguem_mudou_depois(db: AsyncSession, cena):
    antes = await _linhas(db)
    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    gravado = _por_sku(await _linhas(db))
    nova_z = UUID(gravado["z2825"]["id"])
    async with _db.SessionLocal() as outra:
        # Alguém renomeou a linha do C2 depois da carga (fica).
        await outra.execute(
            update(PricingProduct)
            .where(PricingProduct.id == cena.linha["c2"])
            .values(name="C2 editado")
        )
        # A recontagem do MEGA e o EAN digitado na linha do P8 (fora das colunas da carga):
        # ela volta assim mesmo, e o EAN fica.
        await outra.execute(
            update(PricingProduct)
            .where(PricingProduct.id == cena.linha["p8"])
            .values(ean="7908000000001", midias_contadas_em=func.now())
        )
        # Alguém fixou um preço na linha nova do Salvado (desativa, não apaga).
        outra.add(
            PricingOverride(
                user_id=cena.admin,
                pricing_product_id=nova_z,
                pricing_account_id=cena.conta["k1"],
                price_override=Decimal("1500"),
            )
        )
        await outra.commit()
    saida: list[str] = []
    voltas, feito = await carga.desfazer(db, gravar_=True, saida=saida.append)
    acoes = {v.linha_id: v.acao for v in voltas}
    assert acoes[cena.linha["c2"]] == "" and acoes[nova_z] == carga.DESLIGAR
    depois = await _linhas(db)
    assert depois[cena.linha["c2"]]["name"] == "C2 editado"
    assert depois[nova_z]["is_active"] is False
    assert depois[cena.linha["a17"]] == antes[cena.linha["a17"]]
    assert acoes[cena.linha["p8"]] == carga.DEVOLVER
    p8 = depois[cena.linha["p8"]]
    assert {c: p8[c] for c in ldc.COLUNAS} == {c: antes[cena.linha["p8"]][c] for c in ldc.COLUNAS}
    assert p8["ean"] == "7908000000001"
    assert any("alguém mexeu na linha depois da carga: não mexo" in x for x in saida)
    pendentes = (
        await db.execute(
            text(
                f'SELECT linha_id FROM "{SCHEMA}"."{COPIA}" '
                "WHERE desfeito_em IS NULL AND acao <> ''"
            )
        )
    ).scalars()
    assert [UUID(str(x)) for x in pendentes] == [cena.linha["c2"]]


async def test_gravar_para_se_as_linhas_mudaram_entre_a_leitura_e_a_trava(
    db: AsyncSession, cena, monkeypatch
):
    ler = carga.ler_tudo

    async def ler_e_alguem_grava(session: AsyncSession) -> carga.Leitura:
        leitura = await ler(session)
        async with _db.SessionLocal() as outra:
            await outra.execute(
                update(PricingProduct)
                .where(PricingProduct.id == cena.linha["c50"])
                .values(cost_kit3=Decimal("600"))
            )
            await outra.commit()
        return leitura

    monkeypatch.setattr(carga, "ler_tudo", ler_e_alguem_grava)
    antes = await _linhas(db)
    with pytest.raises(carga.CargaError, match="mudaram entre a leitura e a trava"):
        await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    depois = await _linhas(db)
    assert _dec(depois[cena.linha["c50"]]["cost_kit3"]) == Decimal("600.00")
    assert {i: v for i, v in depois.items() if i != cena.linha["c50"]} == {
        i: v for i, v in antes.items() if i != cena.linha["c50"]
    }
    assert await carga.copias_existentes(db) == []


async def test_numero_com_duas_descricoes_para_e_nada_e_gravado(
    db: AsyncSession, cena, tmp_path, capsys
):
    antes = await _linhas(db)
    arquivo = tmp_path / "produtos.csv"
    extra = (("dg054.sp", f"{A17[:-4]}.256", "simple", "active", "Celular", "650.00"),)
    arquivo.write_text(_csv_do_erp(extra), encoding="utf-8")
    args = carga._argumentos(["--produtos-csv", str(arquivo), "--gravar"])
    assert await carga._rodar(args) == 3
    fora = capsys.readouterr().out
    assert "PARADO — 1 caso(s); nada pode ser gravado até resolver:" in fora
    assert f"dg054: dg054.ci “{A17}” × dg054.sp “Uranyx A17 Pro Max 12.256”" in fora
    assert "\nPARADO — nada foi gravado: resolva os casos acima e rode de novo." in fora
    assert await _linhas(db) == antes and await carga.copias_existentes(db) == []


async def test_vendas_nao_no_dg115_tira_so_ele_do_sku(db: AsyncSession, cena):
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "dg115").values(vendas=False)
    )
    await db.commit()
    plano, _, rel = await carga.planejar_tudo(db, _produtos())
    await db.rollback()
    m = plano.da_chave()[str(cena.linha["a17"])]
    assert m.novos["sku"] == "dg052,dg053,dg054"
    assert {(i.codigos, i.detalhe) for i in rel.de("celular", carga.S_SAEM)} == {
        ("dg115", ldc.FORA_VENDAS),
        ("dg900", "inativo"),
        ("dg1033", "inativo"),
    }


async def test_sem_a_carga_da_m525_para(db: AsyncSession, cena):
    await db.execute(delete(ProdutoRegraCarga))
    await db.commit()
    plano, feito = await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    assert feito == Counter() and any("M-525 não está gravada" in p for p in plano.paradas)
    assert await carga.copias_existentes(db) == []


async def test_anuncios_ativos_que_ficam_sem_linha_e_protegem_a_linha(db: AsyncSession, cena):
    """Anúncio ativo (vínculo vivo, não encerrado) da conta do departamento: o do dg1033 (o C2
    inativo) fica sem linha; o do dg901 protege a linha Fixado; o morto e o encerrado não contam."""
    integ = Integration(
        user_id=cena.admin, platform=IntegrationPlatform.SHOPEE, name="Loja", credentials=b"x"
    )
    db.add(integ)
    await db.flush()
    await db.execute(
        update(PricingAccount)
        .where(PricingAccount.id == cena.conta["k1"])
        .values(integration_id=integ.id)
    )
    for sku, anuncio, campos in (
        ("dg1033.ci", "111", {}),
        ("dg901.ci", "333", {}),
        ("dg900.ci", "444", {"morto_desde": datetime(2026, 12, 1, tzinfo=UTC)}),
        ("dg900.sp", "555", {"anuncio_status": "closed"}),
    ):
        produto = Product(user_id=cena.admin, sku=sku, name=sku, stock=1, situacao="A")
        db.add(produto)
        await db.flush()
        db.add(
            ProductLink(
                user_id=cena.admin,
                product_id=produto.id,
                integration_id=integ.id,
                platform=IntegrationPlatform.SHOPEE,
                external_id=anuncio,
                **campos,
            )
        )
    await db.commit()
    plano, _, rel = await carga.planejar_tudo(db, _produtos())
    await db.rollback()
    [sem] = rel.de("celular", carga.S_ANUNCIO_SEM)
    assert (sem.codigos, sem.conta, sem.antes, sem.depois) == (
        "dg1033.ci",
        "Shopee K1 111",
        "“Oukitel C2 4.256 AVULSO”",
        "(sem linha)",
    )
    [protegida] = rel.de("celular", carga.S_PROTEGIDA)
    assert protegida.detalhe == "anúncio ativo (1); preço fixado (1 contas)"
    acoes = {m.chave: m.acao for m in plano.mudancas}
    assert acoes[str(cena.linha["velho"])] == ldc.DESATIVAR


async def test_ida_e_volta_com_linhas_como_as_da_producao(db: AsyncSession, cena):
    """Revisão (dados): a ida e volta com as linhas no formato da produção — Mala com department
    gravado, catálogo = custo, EAN por código e pasta do MEGA; Eletro com certificado. As novas
    herdam da origem o catálogo, o certificado, o EAN e a pasta do MEGA (com as contagens; nem
    department, nem modelo, nem a data da contagem); a coluna de catálogo não vai para "—" na
    simulação; a recontagem do MEGA das 07h25 (nas linhas com pasta — as novas também) não tira a
    linha nova do desfazer; a que ganhou cartão da Conferência é desativada, não apagada."""
    cert = FinanceiroSuprimentos(certificado="inmetro", numero="MODERNA-0069/25", modelo="UAF001")
    db.add(cert)
    await db.flush()
    cert_id = cert.id
    contada = datetime(2026, 12, 5, 7, 25, tzinfo=UTC)
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == cena.linha["p8"])
        .values(
            department=Department.MALA,
            preco_catalogo=Decimal("190"),
            model="PP",
            ean="b201.20: 7908855910303, b202.20: 7908855910297, b201.24: 7908855910280, "
            "b301.20: 7908855910273",
            fotos_path="/Malas/P8 Sinal",
            fotos_url="https://mega.nz/folder/x",
            fotos_count=7,
            midias_contadas_em=contada,
        )
    )
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == cena.linha["air"])
        .values(
            preco_catalogo=Decimal("45"),
            certificacao_id=cert_id,
            ean="uaf001m1.6l: 7908855902322, uaf001m1.220: 7908855902339",
            fotos_path="/uranyx/airfryer vidro UAF001 M1",
            fotos_count=3,
            midias_contadas_em=contada,
        )
    )
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == cena.linha["a17"])
        .values(department=Department.CELULAR, preco_catalogo=Decimal("640"))
    )
    base = await db.get(PricingAccount, cena.conta["mala"])
    db.add(
        PricingAccount(
            user_id=cena.admin,
            name="kfa catálogo",
            platform=PricingPlatform.ML,
            segment_id=base.segment_id,
            kit_number=1,
            canal="catalogo",
            conta_base_id=base.id,
        )
    )
    await db.commit()
    antes = await _linhas(db)

    plano, _, rel = await carga.planejar_tudo(db, _produtos())
    await db.rollback()
    assert plano.paradas == []
    origem = {m.valor("sku"): m.origem.id if m.origem else None for m in plano.com(ldc.CRIAR)}
    assert origem["b201.24"] == origem["b301.20"] == cena.linha["p8"]
    assert origem["uaf001m1.220"] == cena.linha["air"]
    catalogo = [i for i in rel.itens if i.secao == carga.S_PRECO and "catálogo" in i.conta]
    assert not [i.texto() for i in catalogo if i.valor_depois == "—"]

    await carga.rodar(db, _produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    depois = await _linhas(db)
    novas = {v["sku"]: (i, v) for i, v in depois.items() if i not in antes}
    ar = novas["uaf001m1.220"][1]
    assert (_dec(ar["preco_catalogo"]), ar["certificacao_id"]) == (Decimal("45.00"), str(cert_id))
    assert (ar["ean"], ar["fotos_path"], ar["fotos_count"]) == (
        "uaf001m1.6l: 7908855902322, uaf001m1.220: 7908855902339",
        "/uranyx/airfryer vidro UAF001 M1",
        3,
    )
    p8 = antes[cena.linha["p8"]]
    for sku in ("b201.24", "b301.20"):
        v = novas[sku][1]
        assert _dec(v["preco_catalogo"]) == Decimal("190.00"), sku
        assert (v["ean"], v["fotos_path"], v["fotos_url"], v["fotos_count"]) == (
            p8["ean"],
            "/Malas/P8 Sinal",
            "https://mega.nz/folder/x",
            7,
        ), sku
        assert (v["department"], v["model"], v["midias_contadas_em"]) == (None,) * 3, sku

    # 07h25 do dia seguinte: a recontagem do MEGA grava a data em toda linha COM pasta; e a
    # Conferência põe cartão na linha nova da airfryer (o anúncio dela trocou de linha).
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.fotos_path.is_not(None))
        .values(midias_contadas_em=datetime(2026, 12, 6, 7, 25, tzinfo=UTC))
    )
    db.add(
        PricingOverride(
            user_id=cena.admin,
            pricing_product_id=novas["uaf001m1.220"][0],
            pricing_account_id=cena.conta["mala"],
            cell_status=CellStatus.AUTO,
        )
    )
    await db.commit()
    voltas, _ = await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    acoes = Counter(v.acao for v in voltas)
    assert (acoes[carga.APAGAR], acoes[carga.DESLIGAR]) == (4, 1), acoes
    final = await _linhas(db)
    for i, v in antes.items():  # tudo volta, menos a data da recontagem (é do robô)
        f = {**final[i], "midias_contadas_em": v["midias_contadas_em"]}
        assert f == v, (v["name"], {k: (v[k], f.get(k)) for k in v if v[k] != f.get(k)})
    sobra = [(v["sku"], v["is_active"]) for i, v in final.items() if i not in antes]
    assert sobra == [("uaf001m1.220", False)]
