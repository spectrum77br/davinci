# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-526 parte 2 (06/12/2026): depois da carga, a linha da tela Vendas se acerta sozinha pelo
cadastro (services/pricing/linhas_do_cadastro_acerto) e a criação manual de linha sai.

- Item 7: cada gatilho (Custo, custo do Composto "Kit N" → cost_kitN, Vendas, Situação, Descrição,
  Produto modelo, Condição, Categoria de venda, Centro de custo, Composição, produto criado e
  excluído) acerta a linha com o mesmo id; código que vai para linha nova diz de onde veio no
  Histórico; a linha que ficou sem códigos volta (reativada) quando eles voltam. Idempotente.
  Nunca desativa linha protegida nem resolve "número com mais de uma Descrição" (pendência). Não
  roda antes da carga (nem depois do --desfazer); outra gravação de linhas ao mesmo tempo, linhas
  que mudaram no meio e ERP fora: nada gravado. O PUT do Produtos 2 pede o acerto na fila; o cron
  de 5 min e o job da fila estão no worker.
- Item 8: POST, importar e DELETE de /api/pricing/products recusam (409) depois da carga; o robô de
  kits de mala não cria nem junta linha (o Bling segue).
Só dados FALSOS (a mesma cena da parte 1); nenhuma rede (o ERP é texto).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app import worker
from app.config import get_settings
from app.erp_local import price_table
from app.erp_local import reference as erp_reference
from app.historico.sistema import NOME_SISTEMA
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    HistoricoEvento,
    ImportKitMark,
    PricingGarantiaPrazo,
    PricingOverride,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    User,
)
from app.models.enums import Department
from app.models.produto_cadastro import CHAVE_COMPOSICAO
from app.routers import pricing as rota_pricing
from app.services import bling_kit_create as kit
from app.services import importacao_estoque
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from scripts import vendas_linhas_carga_m526 as carga
from tests import test_importacao_kit_bling as kb
from tests import test_importacao_kit_pricing as kp
from tests import test_vendas_linhas_carga_m526 as p1

# As fixtures da parte 1 e dos testes do robô de kits (só elas: os testes de lá não rodam aqui).
cena = p1.cena
segments_setup, owner_user = kp.segments_setup, kp.owner_user
bling_integration, kit_setup = kb.bling_integration, kb.kit_setup

A17, COPIA, DIA, ESCRITA, ERP = p1.A17, p1.COPIA, p1.DIA, p1.ESCRITA, p1.ERP
SCHEMA = get_settings().database_schema
FRASE = "As linhas de Vendas nascem do cadastro do produto (Estoque › Produtos 2)."
A17_NOVO = ("dg052.ci", "dg053.ci", "dg053.sp", "dg054.ci", "dg115.ci")
_COL = {"descricao": 1, "tipo": 2, "situacao": 3, "categoria": 4, "custo": 5}


def _mudado(codigo: str, **campos: str) -> tuple:
    """A linha do CSV do ERP com campos trocados."""
    r = list(next(x for x in ERP if x[0] == codigo))
    for k, v in campos.items():
        r[_COL[k]] = v
    return tuple(r)


def _produtos(*, troca: dict | None = None, sem: tuple = (), extra: tuple = ()) -> list:
    troca = troca or {}
    linhas = [troca.get(r[0], r) for r in ERP if r[0] not in sem]
    cab = "Código;Descrição;Tipo;Situação;Categoria;Custo inicial"
    texto = "﻿" + "\n".join([cab, *(";".join(r) for r in (*linhas, *extra))]) + "\n"
    return carga.ler_produtos_csv(texto)


def _custo_do_a17(valor: str) -> dict:
    return {c: _mudado(c, custo=valor) for c in A17_NOVO}


class _RedisFalso:
    def __init__(self) -> None:
        self.dados: dict[str, str] = {}

    async def set(self, chave, valor, ex=None):
        self.dados[chave] = valor

    async def get(self, chave):
        return self.dados.get(chave)


class _FilaFalsa:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict]] = []
        self.fora = False

    async def enqueue_job(self, nome, *args, **kwargs):
        if self.fora:
            raise ConnectionError("redis fora")
        self.jobs.append((nome, kwargs))


@pytest.fixture(autouse=True)
def chave_m584_desligada(monkeypatch):
    """M-620 (07/12/2026): a chave da M-584 nasce ligada; estes testes são da regra da M-526 (o
    Produto modelo separa a linha) e fixam a chave desligada (ligada: test_vendas_linhas_m584)."""
    monkeypatch.setattr(get_settings(), "vendas_linhas_sem_produto_modelo", False)


@pytest.fixture(autouse=True)
def redis_falso(monkeypatch):
    import app.redis_client as rc

    r = _RedisFalso()
    monkeypatch.setattr(rc, "redis", r)
    return r


@pytest.fixture(autouse=True)
def fila(monkeypatch):
    import app.worker_pool as wp

    f = _FilaFalsa()

    async def _pool():
        return f

    monkeypatch.setattr(wp, "get_arq_ui_pool", _pool)
    return f


@pytest_asyncio.fixture
async def carregada(db: AsyncSession, cena):
    """A cena da parte 1 com a carga gravada (a cópia existe: o acerto e a recusa valem)."""
    await carga.rodar(db, p1._produtos(), gravar_=True, saida=lambda _: None, dia=DIA)
    assert await acerto.ligadas(db)
    return cena


async def _acertar(db: AsyncSession, produtos, situacao: str = acerto.ACERTADO):
    r = await acerto.acertar(db, produtos)
    assert r.situacao == situacao, r
    return r, await p1._linhas(db)


async def _eventos(db: AsyncSession) -> list[HistoricoEvento]:
    await db.commit()
    return list(
        (
            await db.execute(
                select(HistoricoEvento)
                .where(HistoricoEvento.acao.like(f"{acerto.MOTIVO}%"))
                .order_by(HistoricoEvento.acao)
            )
        )
        .scalars()
        .all()
    )


async def _id_do_cadastro(db: AsyncSession, nome: str) -> UUID:
    return (
        await db.execute(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == nome))
    ).scalar_one()


async def _regra(db: AsyncSession, base: str, **valores) -> None:
    await db.execute(update(ProdutoRegra).where(ProdutoRegra.sku_base == base).values(**valores))
    await db.commit()


def _uma(linhas: dict, sku: str) -> tuple[UUID, dict]:
    [(i, v)] = [(i, v) for i, v in linhas.items() if v["sku"] == sku]
    return i, v


_dec = p1._dec


# ================================================================ antes da carga e em dia


async def test_antes_da_carga_nao_faz_nada(db: AsyncSession, cena, monkeypatch):
    async def _erp_proibido():
        raise AssertionError("não pede o ERP antes da carga")

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _erp_proibido)
    antes = await p1._linhas(db)
    assert await acerto.ligadas(db) is False
    with p1._Comandos() as comandos:
        r = await acerto.acertar(db, _produtos(troca=_custo_do_a17("660.00")))
        r2 = await acerto.acertar(db)
    assert (r.situacao, r2.situacao) == (acerto.DESLIGADO, acerto.DESLIGADO)
    assert not (ESCRITA & set(comandos.sql)), Counter(comandos.sql)
    assert await p1._linhas(db) == antes
    assert await acerto.pedir(db) is False


async def test_logo_depois_da_carga_esta_em_dia_e_e_idempotente(db: AsyncSession, carregada):
    antes = await p1._linhas(db)
    for _ in range(2):
        with p1._Comandos() as comandos:
            r = await acerto.acertar(db, p1._produtos())
        assert r.situacao == acerto.EM_DIA and r.feito == Counter()
        assert not (ESCRITA & set(comandos.sql)), Counter(comandos.sql)
    assert await p1._linhas(db) == antes
    # A linha Fixado (preço fixado) ficou sem produto do cadastro: fica de pé, como pendência.
    assert r.pendencias == [f"{ldc.P_PROTEGIDA}: “Fixado” [dg901] — preço fixado (1 contas)"]


# ================================================================ cada gatilho


async def test_custo_muda_o_kit1_com_o_mesmo_id_e_o_historico(db: AsyncSession, carregada):
    a17 = carregada.linha["a17"]
    r, depois = await _acertar(db, _produtos(troca=_custo_do_a17("660.00")))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, "eventos no Histórico": 1})
    assert _dec(depois[a17]["cost_kit1"]) == Decimal("660.00")
    assert depois[a17]["sku"] == "dg052,dg053,dg054,dg115"
    [e] = await _eventos(db)
    assert (e.metodo, e.rota, e.acao, e.ator_nome) == (
        "PATCH",
        f"/api/pricing/products/{a17}",
        acerto.MOTIVO,
        NOME_SISTEMA,
    )
    # De novo: nada a fazer (idempotente).
    r2, _ = await _acertar(db, _produtos(troca=_custo_do_a17("660.00")), acerto.EM_DIA)
    assert r2.feito == Counter()


async def test_garantia_do_produto_muda_a_da_linha_com_vigencia(db: AsyncSession, carregada):
    """A garantia digitada no produto (M-525) vai para a linha e vira vigência
    (pricing_garantia_prazo), como no PATCH da tela: sem ela a redução nunca valeria."""
    a17 = carregada.linha["a17"]
    await db.execute(delete(PricingGarantiaPrazo))
    for base in ("dg052", "dg053", "dg054", "dg115"):
        await _regra(db, base, garantia_meses=3)
    r, depois = await _acertar(db, p1._produtos())
    assert r.feito == Counter(
        {ldc.REAPROVEITAR: 1, "eventos no Histórico": 1, "vigências da garantia": 1}
    )
    assert depois[a17]["garantia_meses"] == 3
    [vig] = (await db.execute(select(PricingGarantiaPrazo))).scalars().all()
    assert (vig.pricing_product_id, vig.meses_anterior, vig.meses, vig.user_nome) == (
        a17,
        12,
        3,
        acerto.ROTULO_GARANTIA,
    )


async def test_custo_do_composto_kit_n_vai_para_o_cost_kit_n(db: AsyncSession, carregada):
    troca = {"dg053+a003.ci": _mudado("dg053+a003.ci", custo="710.00")}
    _, depois = await _acertar(db, _produtos(troca=troca))
    a17 = depois[carregada.linha["a17"]]
    assert (_dec(a17["cost_kit1"]), _dec(a17["cost_kit2"])) == (
        Decimal("650.00"),
        Decimal("710.00"),
    )


async def test_vendas_nao_tira_o_numero_da_linha(db: AsyncSession, carregada):
    await _regra(db, "dg115", vendas=False)
    _, depois = await _acertar(db, p1._produtos())
    assert depois[carregada.linha["a17"]]["sku"] == "dg052,dg053,dg054"


async def test_situacao_inativa_desativa_e_ativa_de_novo_reativa_o_mesmo_id(
    db: AsyncSession, carregada
):
    c2 = carregada.linha["c2"]
    inativo = {"dg1032.ci": _mudado("dg1032.ci", situacao="inactive")}
    r, depois = await _acertar(db, _produtos(troca=inativo))
    assert r.feito == Counter({ldc.DESATIVAR: 1, "eventos no Histórico": 1})
    assert depois[c2]["is_active"] is False and depois[c2]["sku"] == "dg1032"
    # Volta a ficar ativo: a mesma linha volta (não nasce outra).
    r, depois = await _acertar(db, p1._produtos())
    assert r.feito == Counter({"reativada": 1, "eventos no Histórico": 1})
    assert depois[c2]["is_active"] is True
    assert len([v for v in depois.values() if v["sku"] == "dg1032"]) == 1
    acoes = [e.acao for e in await _eventos(db)]
    assert acoes == [
        f"{acerto.MOTIVO}: linha desativada (nenhum produto do cadastro ficou nela)",
        f"{acerto.MOTIVO}: linha reativada",
    ]


async def test_descricao_nova_vai_para_linha_nova_e_o_historico_diz_de_onde_veio(
    db: AsyncSession, carregada
):
    troca = {"dg115.ci": _mudado("dg115.ci", descricao="Uranyx A18 Pro 8.256 - Preto")}
    r, depois = await _acertar(db, _produtos(troca=troca))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, ldc.CRIAR: 1, "eventos no Histórico": 2})
    assert depois[carregada.linha["a17"]]["sku"] == "dg052,dg053,dg054"
    nova_id, nova = _uma(depois, "dg115")
    assert (nova["name"], _dec(nova["cost_kit1"]), nova["is_active"], nova["department"]) == (
        "Uranyx A18 Pro 8.256",
        Decimal("650.00"),
        True,
        None,
    )
    assert (nova["user_id"], nova["segment_id"]) == (
        str(carregada.admin),
        str(carregada.folha["Regular"]),
    )
    por_rota = {e.rota: e for e in await _eventos(db)}
    e = por_rota["/api/pricing/products"]
    assert (e.metodo, e.acao) == ("POST", f"{acerto.MOTIVO}: linha nova; dg115 veio de “{A17}”")
    assert por_rota[f"/api/pricing/products/{carregada.linha['a17']}"].acao == acerto.MOTIVO


def _herdados(v: dict) -> dict:
    """Os campos que a linha nova herda da origem (linhas_do_cadastro.HERDADOS), como estão na
    linha gravada."""
    return {c: _dec(v[c]) if c == "preco_catalogo" else v[c] for c in ldc.HERDADOS}


async def test_linha_nova_do_acerto_herda_da_origem_e_a_reativada_fica_com_os_dela(
    db: AsyncSession, carregada
):
    """Fechamento: a linha que o acerto CRIA herda da origem o preço de catálogo, o certificado,
    o "no catálogo", a prioridade antiga, o EAN e a pasta do MEGA (com as contagens; a data da
    contagem não); a que ele REATIVA (o mesmo id) fica com os dela, sem mexer."""
    a17, c2 = carregada.linha["a17"], carregada.linha["c2"]
    cert = FinanceiroSuprimentos(certificado="anatel", numero="05555-21", modelo="A17")
    db.add(cert)
    await db.flush()
    cert_id = cert.id
    da_a17 = {
        "preco_catalogo": Decimal("1290.00"),
        "certificacao_id": cert_id,
        "in_catalog": True,
        "prioridade_estoque": "sp",
        "ean": "dg052: 7908000000001, dg115: 7908000000002",
        "fotos_url": "https://mega.nz/folder/a17",
        "fotos_path": "Celular/A17 Pro Max",
        "fotos_count": 12,
        "videos_count": 1,
        "embalagens_url": "https://mega.nz/folder/a17-emb",
        "embalagens_path": "Celular/A17 Pro Max/Embalagens",
        "embalagens_count": 2,
    }
    da_c2 = {
        **dict.fromkeys(ldc.HERDADOS),
        "in_catalog": False,
        "preco_catalogo": Decimal("777.00"),
        "prioridade_estoque": "ra",
        "ean": "7908000000777",
        "fotos_path": "Celular/C2",
        "fotos_count": 4,
    }
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == a17)
        .values(**da_a17, midias_contadas_em=func.now())
    )
    await db.execute(update(PricingProduct).where(PricingProduct.id == c2).values(**da_c2))
    await db.commit()
    gravado = {**da_a17, "certificacao_id": str(cert_id)}
    # Reativada: a C2 sai (Situação inativa) e volta com os dela.
    inativo = {"dg1032.ci": _mudado("dg1032.ci", situacao="inactive")}
    await _acertar(db, _produtos(troca=inativo))
    r, depois = await _acertar(db, p1._produtos())
    assert r.feito["reativada"] == 1 and depois[c2]["is_active"] is True
    assert _herdados(depois[c2]) == da_c2
    # Linha nova: o dg115 com Descrição própria nasce da A17 e herda dela (o EAN por código
    # continua achando o do dg115; a data da contagem do MEGA não vai).
    troca = {"dg115.ci": _mudado("dg115.ci", descricao="Uranyx A18 Pro 8.256 - Preto")}
    r, depois = await _acertar(db, _produtos(troca=troca))
    assert r.feito[ldc.CRIAR] == 1
    _, nova = _uma(depois, "dg115")
    assert _herdados(nova) == gravado
    assert nova["midias_contadas_em"] is None
    assert price_table._ean_for(nova["ean"], "dg115") == "7908000000002"
    assert _herdados(depois[a17]) == gravado
    assert depois[a17]["midias_contadas_em"] is not None


async def test_descricao_nova_reativa_a_linha_velha_do_numero(db: AsyncSession, carregada):
    """O dg054 estava na “A17 avulso” (desativada pela carga): com Descrição própria, ela volta."""
    a17b = carregada.linha["a17b"]
    troca = {"dg054.ci": _mudado("dg054.ci", descricao="Uranyx A18 Pro 8.256 - Preto")}
    r, depois = await _acertar(db, _produtos(troca=troca))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, "reativada": 1, "eventos no Histórico": 2})
    assert (depois[a17b]["is_active"], depois[a17b]["sku"], depois[a17b]["name"]) == (
        True,
        "dg054",
        "Uranyx A18 Pro 8.256",
    )
    assert depois[a17b]["segment_id"] == str(carregada.folha["Regular"])
    assert depois[carregada.linha["a17"]]["sku"] == "dg052,dg053,dg115"
    acoes = {e.rota: e.acao for e in await _eventos(db)}
    assert acoes[f"/api/pricing/products/{a17b}"] == (
        f"{acerto.MOTIVO}: linha reativada; dg054 veio de “{A17}”"
    )


async def test_produto_modelo_junta_a_cor_na_linha_do_outro_modelo(db: AsyncSession, carregada):
    """A mala azul passa para o modelo P7 Onda (e o nome do ERP acompanha): sai da linha do P8
    Sinal 20 e entra na do P7 Onda 20 (a Descrição das duas é "Mala tamanho 20"; o Produto modelo
    é o que separa)."""
    p8, troca = (
        carregada.linha["p8"],
        {"b202.20.ci": _mudado("b202.20.ci", descricao="Mala P7 Onda tamanho 20 - Azul")},
    )
    # Só o nome muda (o modelo ainda é o P8 Sinal): a Descrição fica outra, linha própria.
    _, depois = await _acertar(db, _produtos(troca=troca))
    assert depois[p8]["sku"] == "b201.20"
    propria, linha = _uma(depois, "b202.20")
    assert linha["name"] == "Mala P7 Onda tamanho 20"
    do_p7, _ = _uma(depois, "b301.20")
    # Produto modelo P7 Onda: a Descrição volta a "Mala tamanho 20" e ela junta com o P7 20. As duas
    # linhas têm 1 número do grupo (empate, mesma Condição e Categoria): fica a de menor id, e a
    # outra sai.
    await _regra(db, "b202.20", produto_modelo_id=await _id_do_cadastro(db, "P7 Onda"))
    r, depois = await _acertar(db, _produtos(troca=troca))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, ldc.DESATIVAR: 1, "eventos no Histórico": 2})
    fica, sai = sorted((propria, do_p7), key=str)
    assert (depois[fica]["sku"], depois[fica]["name"], depois[fica]["is_active"]) == (
        "b202.20,b301.20",
        "Mala tamanho 20",
        True,
    )
    assert depois[sai]["is_active"] is False and depois[p8]["sku"] == "b201.20"
    veio = (
        "b301.20 veio de “Mala tamanho 20”"
        if fica == propria
        else "b202.20 veio de “Mala P7 Onda tamanho 20”"
    )
    acoes = {e.rota: e.acao for e in await _eventos(db) if e.rota.endswith(str(fica))}
    assert acoes == {f"/api/pricing/products/{fica}": f"{acerto.MOTIVO}: {veio}"}


async def test_condicao_junta_ou_separa_a_linha(db: AsyncSession, carregada):
    a17 = carregada.linha["a17"]
    troca = {"z2825.ci": _mudado("z2825.ci", custo="650.00")}
    # O Salvado com o custo do Novo continua na linha dele (a Condição separa).
    _, depois = await _acertar(db, _produtos(troca=troca))
    z_id, z = _uma(depois, "z2825")
    assert _dec(z["cost_kit1"]) == Decimal("650.00") and z["is_active"] is True
    # Condição Novo: entra na linha do A17; a dele fica sem código e sai.
    novo = await _id_do_cadastro(db, "Novo")
    await db.execute(
        update(ProdutoRegraCondicao)
        .where(ProdutoRegraCondicao.sku_base == "z2825")
        .values(condicao_id=novo)
    )
    await db.commit()
    r, depois = await _acertar(db, _produtos(troca=troca))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, ldc.DESATIVAR: 1, "eventos no Histórico": 2})
    assert depois[a17]["sku"] == "dg052,dg053,dg054,dg115,z2825"
    assert depois[z_id]["is_active"] is False
    acoes = {e.rota: e.acao for e in await _eventos(db)}
    assert acoes[f"/api/pricing/products/{a17}"] == f"{acerto.MOTIVO}: z2825 veio de “{A17}”"


async def test_categoria_de_venda_muda_o_segmento_da_linha(db: AsyncSession, carregada):
    await _regra(db, "dg1029", categoria_venda_id=carregada.folha["Robusto"])
    _, depois = await _acertar(db, p1._produtos())
    c50 = depois[carregada.linha["c50"]]
    assert c50["segment_id"] == str(carregada.folha["Robusto"])
    assert _dec(c50["cost_kit3"]) == Decimal("560.00"), "o kit 3 continua"


async def test_centro_de_custo_leva_o_produto_para_a_tela_de_outro_departamento(
    db: AsyncSession, carregada
):
    mala = (await db.execute(select(CentroCusto.id).where(CentroCusto.nome == "Mala"))).scalar_one()
    _, antes = _uma(await p1._linhas(db), "uaf001m1.220")
    await _regra(
        db, "uaf001m1.220", centro_custo_id=mala, categoria_venda_id=carregada.folha["Malas"]
    )
    r, depois = await _acertar(db, p1._produtos())
    assert r.feito == Counter({ldc.CRIAR: 1, ldc.DESATIVAR: 1, "eventos no Histórico": 2})
    linhas = [v for v in depois.values() if v["sku"] == "uaf001m1.220"]
    assert sorted((v["segment_id"], v["is_active"]) for v in linhas) == sorted(
        [(antes["segment_id"], False), (str(carregada.folha["Malas"]), True)]
    )


async def test_composicao_kit_n_leva_o_custo_para_o_cost_kit_n(db: AsyncSession, carregada):
    tipo = (
        await db.execute(
            select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_COMPOSICAO)
        )
    ).scalar_one()
    celular = (
        await db.execute(select(CentroCusto.id).where(CentroCusto.nome == "Celular"))
    ).scalar_one()
    kit4 = ProdutoCadastro(tipo_id=tipo, nome="Kit 4", centro_custo_id=celular, estrutura="+a099")
    db.add(kit4)
    await db.flush()
    await _regra(db, "dg1029+a004", composicao_id=kit4.id)
    _, depois = await _acertar(db, p1._produtos())
    c50 = depois[carregada.linha["c50"]]
    # Kit 4 = o custo do Composto; o kit 3 fica como estava (sem Composto do kit 3).
    assert (_dec(c50["cost_kit3"]), _dec(c50["cost_kit4"])) == (
        Decimal("560.00"),
        Decimal("560.00"),
    )


async def test_produto_criado_vira_linha_nova(db: AsyncSession, carregada):
    regular, preto, novo = (
        carregada.folha["Regular"],
        await _id_do_cadastro(db, "Preto"),
        await _id_do_cadastro(db, "Novo"),
    )
    celular = (
        await db.execute(select(CentroCusto.id).where(CentroCusto.nome == "Celular"))
    ).scalar_one()
    db.add(
        ProdutoRegra(
            sku_base="dg1100",
            centro_custo_id=celular,
            categoria_venda_id=regular,
            garantia_meses=6,
            cor_id=preto,
        )
    )
    db.add(ProdutoRegraCondicao(sku_base="dg1100", condicao_id=novo))
    await db.commit()
    extra = (("dg1100.ci", "Uranyx X1 6+128 - Preto", "simple", "active", "Celular", "300.00"),)
    r, depois = await _acertar(db, _produtos(extra=extra))
    assert r.feito == Counter({ldc.CRIAR: 1, "eventos no Histórico": 1})
    _, nova = _uma(depois, "dg1100")
    assert (nova["name"], _dec(nova["cost_kit1"]), nova["garantia_meses"]) == (
        "Uranyx X1 6+128",
        Decimal("300.00"),
        6,
    )
    [e] = await _eventos(db)
    assert (e.metodo, e.acao) == ("POST", f"{acerto.MOTIVO}: linha nova")


async def test_produto_excluido_desativa_a_linha_sem_apagar(db: AsyncSession, carregada):
    c2 = carregada.linha["c2"]
    _, depois = await _acertar(db, _produtos(sem=("dg1032.ci", "dg1033.ci")))
    assert depois[c2]["is_active"] is False, "desativada, nunca apagada"


# ================================================================ o que ele nunca faz sozinho


async def test_linha_protegida_nao_e_desativada_e_vira_pendencia(db: AsyncSession, carregada):
    c2 = carregada.linha["c2"]
    db.add(
        PricingOverride(
            user_id=carregada.admin,
            pricing_product_id=c2,
            pricing_account_id=carregada.conta["k1"],
            price_override=Decimal("777"),
        )
    )
    await db.commit()
    antes = await p1._linhas(db)
    r, depois = await _acertar(db, _produtos(sem=("dg1032.ci", "dg1033.ci")), acerto.EM_DIA)
    assert depois == antes and depois[c2]["is_active"] is True
    assert sorted(r.pendencias) == [
        f"{ldc.P_PROTEGIDA}: “Fixado” [dg901] — preço fixado (1 contas)",
        f"{ldc.P_PROTEGIDA}: “Uranyx C2 4+256” [dg1032] — preço fixado (1 contas)",
    ]


async def test_numero_com_duas_descricoes_segura_so_a_linha_dele(db: AsyncSession, carregada):
    """O dg054 com duas Descrições: a linha do A17 fica como está (nem o custo novo entra); o C50,
    que não tem nada com ele, acerta."""
    extra = (("dg054.sp", f"{A17[:-4]}.256 - Preto", "simple", "active", "Celular", "660.00"),)
    await _regra(db, "dg1029", categoria_venda_id=carregada.folha["Robusto"])
    antes = await p1._linhas(db)
    r, depois = await _acertar(db, _produtos(troca=_custo_do_a17("660.00"), extra=extra))
    assert r.feito == Counter({ldc.REAPROVEITAR: 1, "eventos no Histórico": 1})
    a17 = carregada.linha["a17"]
    assert depois[a17] == antes[a17]
    assert depois[carregada.linha["c50"]]["segment_id"] == str(carregada.folha["Robusto"])
    assert r.pendencias[0] == (
        f"{ldc.P_DUAS_DESCRICOES}: dg054: dg054.ci “{A17}” × dg054.sp “Uranyx A17 Pro Max 12.256”"
    )
    assert f"{ldc.P_FICOU}: “{A17}” [dg052,dg053,dg054,dg115]" in r.pendencias


# ================================================================ nada gravado


async def test_linhas_que_mudaram_no_meio_nada_grava(db: AsyncSession, carregada, monkeypatch):
    planejar = acerto.planejar

    async def planejar_e_alguem_grava(session, produtos):
        out = await planejar(session, produtos)
        async with _db.SessionLocal() as outra:
            await outra.execute(
                update(PricingProduct)
                .where(PricingProduct.id == carregada.linha["c50"])
                .values(cost_kit5=Decimal("999"))
            )
            await outra.commit()
        return out

    monkeypatch.setattr(acerto, "planejar", planejar_e_alguem_grava)
    antes = await p1._linhas(db)
    r, depois = await _acertar(db, _produtos(troca=_custo_do_a17("660.00")), acerto.MUDOU)
    assert _dec(depois[carregada.linha["a17"]]["cost_kit1"]) == Decimal("650.00")
    assert {i: v for i, v in depois.items() if i != carregada.linha["c50"]} == {
        i: v for i, v in antes.items() if i != carregada.linha["c50"]
    }
    assert await _eventos(db) == []


async def test_outra_gravacao_de_linhas_ao_mesmo_tempo_nada_grava(db: AsyncSession, carregada):
    antes = await p1._linhas(db)
    async with _db.SessionLocal() as outra:
        await outra.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": acerto.TRAVA})
        r, depois = await _acertar(db, _produtos(troca=_custo_do_a17("660.00")), acerto.OCUPADO)
        await outra.rollback()
    assert depois == antes
    # Solta a trava: a próxima volta acerta.
    await _acertar(db, _produtos(troca=_custo_do_a17("660.00")))


async def test_erp_fora_do_ar_nada_grava(db: AsyncSession, carregada, monkeypatch):
    async def _fora():
        raise leitura.CadastroErpError("o serviço erp não respondeu (ConnectError)")

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _fora)
    antes = await p1._linhas(db)
    r = await acerto.acertar(db)
    assert (r.situacao, r.pendencias) == (
        acerto.ERP_FORA,
        ["o serviço erp não respondeu (ConnectError)"],
    )
    assert await p1._linhas(db) == antes


async def test_desfazer_a_carga_desliga_o_acerto(db: AsyncSession, carregada):
    await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    assert await acerto.ligadas(db) is False
    antes = await p1._linhas(db)
    r, depois = await _acertar(db, _produtos(troca=_custo_do_a17("660.00")), acerto.DESLIGADO)
    assert depois == antes


# ================================================================ o worker e a fila


async def test_job_do_worker_le_o_erp_acerta_e_guarda_o_ultimo(
    db: AsyncSession, carregada, monkeypatch, redis_falso, client: AsyncClient, auth_as
):
    texto = "\n".join(
        ";".join(_mudado(r[0], custo="660.00") if r[0] in A17_NOVO else r) for r in ERP
    )

    async def _erp():
        return "Código;Descrição;Tipo;Situação;Categoria;Custo inicial\n" + texto + "\n"

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _erp)
    out = await worker.vendas_linhas_acerto({})
    assert out["situacao"] == acerto.ACERTADO
    assert out["feito"] == {ldc.REAPROVEITAR: 1, "eventos no Histórico": 1}
    linhas = await p1._linhas(db)
    assert _dec(linhas[carregada.linha["a17"]]["cost_kit1"]) == Decimal("660.00")
    assert acerto.CHAVE_ULTIMO in redis_falso.dados
    # A tela lê a marca e a última volta.
    auth_as(await db.get(User, carregada.admin))
    r = await client.get("/api/pricing/linhas-do-cadastro")
    assert r.status_code == 200
    corpo = r.json()
    assert (corpo["ligado"], corpo["mensagem"]) == (True, FRASE)
    assert corpo["ultimo"]["situacao"] == acerto.ACERTADO
    assert corpo["ultimo"]["pendencias"] == [
        f"{ldc.P_PROTEGIDA}: “Fixado” [dg901] — preço fixado (1 contas)"
    ]
    # De novo: em dia.
    assert (await worker.vendas_linhas_acerto({}))["situacao"] == acerto.EM_DIA


async def test_job_antes_da_carga_nao_guarda_nada(db: AsyncSession, cena, redis_falso):
    out = await worker.vendas_linhas_acerto({})
    assert (out["situacao"], out["feito"], out["pendencias"]) == (acerto.DESLIGADO, {}, [])
    assert redis_falso.dados == {}


def test_worker_roda_a_cada_5_minutos_e_na_fila_da_tela():
    # M-549: o cron de 5 min é o ciclo (a queima de estoque e, logo depois, este acerto).
    [c] = [c for c in worker.WorkerSettings.cron_jobs if c.coroutine is worker.vendas_linhas_ciclo]
    assert c.minute == set(range(1, 60, 5)) and c.run_at_startup is False
    nomes = {getattr(f, "name", None) for f in worker.WorkerSettingsUI.functions}
    assert acerto.JOB in nomes


async def test_put_do_produtos_2_pede_o_acerto_na_fila(
    db: AsyncSession, carregada, client: AsyncClient, auth_as, fila
):
    auth_as(await db.get(User, carregada.admin))
    r = await client.put("/api/produto-regras/dg115.ci", json={"vendas": False})
    assert r.status_code == 200, r.text
    assert fila.jobs == [
        (
            acerto.JOB,
            {"_job_id": acerto.JOB_ID_PEDIDO, "_defer_by": acerto.ESPERA_PEDIDO},
        )
    ]
    assert acerto.ESPERA_PEDIDO <= timedelta(seconds=30)
    # O job pedido acerta a linha (sem o dg115).
    _, depois = await _acertar(db, p1._produtos())
    assert depois[carregada.linha["a17"]]["sku"] == "dg052,dg053,dg054"
    # Campo que não muda a linha e gravação que não muda nada: não pede.
    fila.jobs.clear()
    r = await client.put("/api/produto-regras/dg115.ci", json={"compras": False})
    assert r.status_code == 200, r.text
    r = await client.put("/api/produto-regras/dg115.ci", json={"vendas": False})
    assert r.status_code == 200, r.text
    assert fila.jobs == []
    # Fila fora do ar: a gravação do cadastro vale (o cron de 5 min acerta).
    fila.fora = True
    r = await client.put("/api/produto-regras/dg115.ci", json={"vendas": True})
    assert r.status_code == 200, r.text
    regra = (
        await db.execute(select(ProdutoRegra.vendas).where(ProdutoRegra.sku_base == "dg115"))
    ).scalar_one()
    assert regra is True


async def test_put_antes_da_carga_nao_pede(db: AsyncSession, cena, client, auth_as, fila):
    auth_as(await db.get(User, cena.admin))
    r = await client.put("/api/produto-regras/dg115.ci", json={"vendas": False})
    assert r.status_code == 200, r.text
    assert fila.jobs == []


# ================================================================ item 5: linha inativa


async def test_linha_inativa_sai_da_tela_e_nao_casa_com_anuncio(
    db: AsyncSession, carregada, client: AsyncClient, auth_as
):
    """Item 5: a linha desativada (ficou sem produto do cadastro; nunca é apagada) não aparece na
    grade da tela Vendas, não manda preço e não tira anúncio de outra linha."""
    from app.services.pricing import push

    admin = await db.get(User, carregada.admin)
    auth_as(admin)
    velho, c50 = carregada.linha["velho"], carregada.linha["c50"]
    assert (await p1._linhas(db))[velho]["is_active"] is False
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 200, r.text
    ids = {p["id"] for p in r.json()["products"]}
    assert str(c50) in ids and str(velho) not in ids
    linhas = await push.linhas_do_departamento(db)
    assert velho not in linhas.por_dept["celular"] and c50 in linhas.por_dept["celular"]
    out = await push.push_one(db, user=admin, account_id=carregada.conta["k1"], product_id=velho)
    assert (out.ok, out.code) == (False, "product_not_found")


def _consulta_pricing() -> str:
    """A lista "pricing" de reference.sql (a cópia da Tabela no ERP local), no schema do teste."""
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    m = re.search(r"'pricing',(\(SELECT .*?\) t\)),\n 'certificate_skus'", sql, re.S)
    assert m, "a lista pricing sumiu de reference.sql"
    return "SELECT " + m.group(1).replace("davinci.", f'"{SCHEMA}".')


async def test_erp_local_copia_todas_as_linhas_a_ativa_vence_e_o_departamento(
    db: AsyncSession, carregada
):
    """Fechamento no ERP local (itens 2 e 3 da revisão). A cópia da Tabela leva TODAS as linhas,
    com o is_active: a ATIVA que lista o código vence (a “A17 avulso”, desativada pela carga, ainda
    tem o dg054 — a A17 fica com ele); o código que só uma inativa tem (dg900, da “Velho”) fica
    com ela, como reserva (EAN, garantia, fotos e "é celular" do produto que saiu de venda). O
    departamento: a coluna antiga, ou — vazia, como em toda linha nova — a raiz da Categoria de
    venda, a mesma que o servidor usa. O servidor acha a mesma linha que o ERP."""
    todas = await p1._linhas(db)
    a17, a17b, velho = (carregada.linha[k] for k in ("a17", "a17b", "velho"))
    assert todas[a17b]["is_active"] is False and todas[a17b]["sku"] == "dg054"
    assert todas[velho]["is_active"] is False and todas[velho]["sku"] == "dg900"
    # A coluna antiga gravada vale (a C50 com "mala", só para o teste); vazia, a raiz.
    c50 = carregada.linha["c50"]
    await db.execute(
        update(PricingProduct).where(PricingProduct.id == c50).values(department=Department.MALA)
    )
    await db.commit()
    valor = (await db.execute(text(_consulta_pricing()))).scalar_one()
    linhas = json.loads(valor) if isinstance(valor, str) else valor
    assert {r["id"]: r["is_active"] for r in linhas} == {
        str(i): v["is_active"] for i, v in todas.items()
    }
    assert all(set(r) == erp_reference.FIELDS["pricing"] for r in linhas)
    raiz_de, _, _ = await leitura.segmentos(db)
    do_servidor = {str(x.id): x.departamento for x in (await leitura.ler_linhas(db, raiz_de))[0]}
    for r in linhas:
        assert r["department"] == ("mala" if r["id"] == str(c50) else do_servidor[r["id"]]), r
    nova = next(r for r in linhas if r["sku"] == "b201.24")  # nasceu na carga, sem department
    assert todas[UUID(nova["id"])]["department"] is None and nova["department"] == "mala"
    erp = sqlite3.connect(":memory:")
    erp.execute("CREATE TABLE reference_rows (kind TEXT, data TEXT)")
    erp.executemany(
        "INSERT INTO reference_rows VALUES ('pricing', ?)", [(json.dumps(r),) for r in linhas]
    )
    indice = price_table.index(erp)
    assert indice["dg054"]["id"] == str(a17)
    assert indice["dg900"]["id"] == str(velho)
    assert price_table.for_sku(indice, "b201.24")["department"] == "Mala"
    assert price_table.for_sku(indice, "dg900.ci")["department"] == "Celular"
    assert price_table.for_sku(indice, "uaf001m1.220")["department"] == "Eletro"
    nosso = await importacao_estoque.ler_indice_de_linhas(db)
    for sku in ("dg054.ci", "dg052.sp", "dg900.ci", "b201.24", "uaf001m1.220", "dg1029+a004.ci"):
        do_erp = (price_table.for_sku(indice, sku) or {}).get("pricing_id") or None
        assert importacao_estoque.linha_do_codigo(nosso, sku) == do_erp, sku


# ================================================================ item 8: as rotas recusam


async def test_rotas_recusam_criar_importar_e_excluir_linha_depois_da_carga(
    db: AsyncSession, carregada, client: AsyncClient, auth_as
):
    auth_as(await db.get(User, carregada.admin))
    antes = await p1._linhas(db)
    esperado = {"detail": {"code": "linhas_do_cadastro", "message": FRASE}}
    r = await client.post(
        "/api/pricing/products", json={"sku": "zz1", "name": "x", "cost_kit1": "1"}
    )
    assert (r.status_code, r.json()) == (409, esperado)
    r = await client.post(
        "/api/pricing/products/import",
        json={"items": [{"sku": "zz2", "name": "y", "cost_kit1": "2"}]},
    )
    assert (r.status_code, r.json()) == (409, esperado)
    r = await client.delete(f"/api/pricing/products/{carregada.linha['velho']}")
    assert (r.status_code, r.json()) == (409, esperado)
    assert await p1._linhas(db) == antes
    # Editar a linha (Catálogo, EAN…) continua.
    r = await client.patch(
        f"/api/pricing/products/{carregada.linha['c50']}", json={"ean": "7890000000001"}
    )
    assert r.status_code == 200, r.text
    # Depois do --desfazer, tudo como era.
    await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    r = await client.get("/api/pricing/linhas-do-cadastro")
    assert r.json() == {"ligado": False, "mensagem": FRASE, "ultimo": None}
    r = await client.post(
        "/api/pricing/products", json={"sku": "zz1", "name": "x", "cost_kit1": "1"}
    )
    assert r.status_code in (200, 201), r.text


async def test_antes_da_carga_as_rotas_criam_como_antes(
    db: AsyncSession, cena, client: AsyncClient, auth_as
):
    auth_as(await db.get(User, cena.admin))
    r = await client.get("/api/pricing/linhas-do-cadastro")
    assert r.json() == {"ligado": False, "mensagem": FRASE, "ultimo": None}
    r = await client.post(
        "/api/pricing/products", json={"sku": "zz1", "name": "x", "cost_kit1": "1"}
    )
    assert r.status_code in (200, 201), r.text
    r = await client.delete(f"/api/pricing/products/{r.json()['id']}")
    assert r.status_code in (200, 204), r.text


# ================================================================ item 9: o PATCH da grade


async def test_patch_recusa_o_que_vem_do_cadastro_depois_da_carga(
    db: AsyncSession, carregada, client: AsyncClient, auth_as
):
    """Item 9: com a carga gravada, o PATCH da linha recusa (409, a mesma frase) mudar o SKU, o
    nome, a categoria (segment_id, também pelo departamento + tipo), o ativo e os kits — nada é
    gravado, nem o outro campo do mesmo pedido. O mesmo valor passa; Catálogo, EAN… seguem."""
    auth_as(await db.get(User, carregada.admin))
    c50 = carregada.linha["c50"]
    url = f"/api/pricing/products/{c50}"
    _, folhas, _ = await rota_pricing._segment_index(db)
    tipo = {nome: folhas[carregada.folha[nome]][1] for nome in ("Regular", "Robusto")}
    antes = await p1._linhas(db)
    esperado = {"detail": {"code": "linhas_do_cadastro", "message": FRASE}}
    for corpo in (
        {"sku": "dg1029,dg9999"},
        {"name": "Outro nome", "ean": "7890000000001"},
        {"segment_id": str(carregada.folha["Robusto"])},
        {"department": "celular", "product_type": tipo["Robusto"]},
        {"is_active": False},
        {"cost_kit1": "501"},
        {"cost_kit3": None},
        {"cost_kit8": "999"},
    ):
        r = await client.patch(url, json=corpo)
        assert (r.status_code, r.json()) == (409, esperado), corpo
    assert await p1._linhas(db) == antes
    # O mesmo valor que está gravado passa (centavos: 500 = 500,00), junto do campo livre.
    linha = antes[c50]
    r = await client.patch(
        url,
        json={
            "sku": linha["sku"],
            "name": linha["name"],
            "segment_id": linha["segment_id"],
            "is_active": True,
            "cost_kit1": "500",
            "cost_kit2": "540.00",
            "cost_kit4": None,
            "ean": "7890000000001",
            "preco_catalogo": "1290",
        },
    )
    assert r.status_code == 200, r.text
    r = await client.patch(url, json={"department": "celular", "product_type": tipo["Regular"]})
    assert r.status_code == 200, r.text
    depois = (await p1._linhas(db))[c50]
    assert (depois["ean"], _dec(depois["preco_catalogo"])) == ("7890000000001", Decimal("1290.00"))
    assert {c: depois[c] for c in ldc.COLUNAS} == {c: linha[c] for c in ldc.COLUNAS}
    # Depois do --desfazer, a grade volta a editar tudo.
    await carga.desfazer(db, gravar_=True, saida=lambda _: None)
    r = await client.patch(url, json={"name": "Outro nome", "cost_kit1": "501"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], Decimal(str(r.json()["cost_kit1"]))) == ("Outro nome", Decimal("501"))


async def test_patch_antes_da_carga_muda_tudo_como_antes(
    db: AsyncSession, cena, client: AsyncClient, auth_as
):
    auth_as(await db.get(User, cena.admin))
    c50 = cena.linha["c50"]
    r = await client.patch(
        f"/api/pricing/products/{c50}",
        json={
            "sku": "dg1029,dg9999",
            "name": "Outro nome",
            "segment_id": str(cena.folha["Robusto"]),
            "cost_kit1": "501",
            "cost_kit8": "999",
            "is_active": False,
        },
    )
    assert r.status_code == 200, r.text
    v = (await p1._linhas(db))[c50]
    assert (v["sku"], v["name"], v["segment_id"], v["is_active"]) == (
        "dg1029,dg9999",
        "Outro nome",
        str(cena.folha["Robusto"]),
        False,
    )
    assert (_dec(v["cost_kit1"]), _dec(v["cost_kit8"])) == (Decimal("501.00"), Decimal("999.00"))


# ================================================================ item 8: o robô de kits de mala


async def _ligar(db: AsyncSession, *, desfeita: bool = False) -> None:
    """A marca da carga (a cópia com uma linha gravada; `desfeita` = depois do --desfazer)."""
    alvo = f'"{SCHEMA}"."{COPIA}"'
    await db.execute(text(carga._CRIAR_COPIA.format(alvo=alvo)))
    await db.execute(
        text(
            f"INSERT INTO {alvo} (linha_id, acao, desfeito_em) "
            "VALUES (:i, 'reaproveitada', CASE WHEN :d THEN now() + interval '1 second' END)"
        ),
        {"i": uuid4(), "d": desfeita},
    )
    await db.commit()


@pytest_asyncio.fixture
async def marca_da_carga(db: AsyncSession):
    yield
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def test_robo_de_kits_nao_cria_linha_depois_da_carga(
    db: AsyncSession, owner_user, segments_setup, marca_da_carga
):
    await _ligar(db)
    s = await kp._make_mark_setup(
        db, modelo="M5 mista", sku_base="b045", cor="preto", variation_code="8+18"
    )
    with pytest.raises(kit.LinhasDoCadastroError, match="nascem do cadastro"):
        await kit._ensure_pricing_product_for_kit(
            db, s["mark"], s["base"], s["variation"], owner_user_id=owner_user.id
        )
    await db.rollback()
    assert (await db.execute(select(func.count()).select_from(PricingProduct))).scalar_one() == 0


async def test_robo_de_kits_volta_a_criar_depois_do_desfazer(
    db: AsyncSession, owner_user, segments_setup, marca_da_carga
):
    await _ligar(db, desfeita=True)
    s = await kp._make_mark_setup(
        db, modelo="M5 mista", sku_base="b045", cor="preto", variation_code="8+18"
    )
    pp = await kit._ensure_pricing_product_for_kit(
        db, s["mark"], s["base"], s["variation"], owner_user_id=owner_user.id
    )
    await db.commit()
    assert pp.sku == "b045.8.18"


async def test_robo_de_kits_cria_no_bling_e_nao_mexe_na_linha(
    db: AsyncSession, bling_integration, kit_setup, monkeypatch, marca_da_carga
):
    await _ligar(db)
    kb._install_bling_mock(monkeypatch, return_id=88888)
    out = await kit.create_bling_kit_for_mark(kit_setup["mark"].id)
    assert out == {"ok": True, "bling_product_id": 88888, "pricing": "linhas_do_cadastro"}
    mark = await db.get(ImportKitMark, kit_setup["mark"].id, populate_existing=True)
    assert (mark.bling_sync_status, mark.bling_product_id) == ("sent", 88888)
    assert (mark.pricing_product_id, mark.pricing_sync_status, mark.pricing_sync_error) == (
        None,
        None,
        None,
    )
    assert (await db.execute(select(func.count()).select_from(PricingProduct))).scalar_one() == 0


async def test_robo_de_kits_tentar_de_novo_diz_por_que(
    db: AsyncSession, bling_integration, owner_user, segments_setup, marca_da_carga
):
    await _ligar(db)
    s = await kp._make_mark_setup(
        db, modelo="M5 mista", sku_base="b045", cor="preto", variation_code="8+18"
    )
    out = await kit.retry_pricing_sync_for_mark(s["mark"].id)
    assert out == {"ok": False, "error": "linhas_do_cadastro", "message": FRASE}
    mark = await db.get(ImportKitMark, s["mark"].id, populate_existing=True)
    assert (mark.pricing_sync_status, mark.pricing_sync_error, mark.pricing_product_id) == (
        "error",
        FRASE,
        None,
    )


# ================================================================ a regra do acerto (pura)


def test_plano_do_acerto_congela_o_que_anda_com_o_numero_parado_e_reativa():
    codigos = [
        *p1._a17(),
        p1._c("dg054.sp", "Outra descrição", 650),
        p1._c("dg1029.ci", "Uranyx C50 4+128", 510),
        p1._c("dg1032.ci", "Uranyx C2 4+256", 600),
    ]
    r = ldc.agrupar(codigos)
    assert r.numeros_parados == {"dg054"}
    c50 = p1._l(3, "dg1029", "Uranyx C50 4+128", custos=p1._custos(k1=500))
    # A C2 foi desativada (ficou sem código): o código voltou, ela volta.
    c2 = p1._l(4, "dg1032", "Uranyx C2 4+256", custos=p1._custos(k1=600), ativa=False)
    fixa = p1._l(5, "dg901", "Fixado")
    plano = ldc.planejar(
        r,
        [p1.L_A17, p1.L_A17B, c50, c2, fixa],
        protecoes={fixa.id: ["preço fixado (1 contas)"]},
        reativar=True,
    )
    acerto_, pendencias = ldc.plano_do_acerto(plano)
    chaves = {m.chave: m for m in acerto_.mudancas}
    # O A17 (e a A17 avulso, que divide o dg054 com ele) ficam como estão.
    assert str(p1.L_A17.id) not in chaves and str(p1.L_A17B.id) not in chaves
    assert chaves[str(c50.id)].novos == {"cost_kit1": Decimal("510.00")}
    assert chaves[str(c2.id)].novos == {"is_active": True}
    assert chaves[str(fixa.id)].acao == ldc.PROTEGIDA
    assert not [m for m in acerto_.gravam if m.acao == ldc.DESATIVAR]
    assert pendencias[0].startswith(f"{ldc.P_DUAS_DESCRICOES}: dg054: ")
    assert f"{ldc.P_FICOU}: {p1.L_A17.rotulo}" in pendencias
    assert f"{ldc.P_PROTEGIDA}: “Fixado” [dg901] — preço fixado (1 contas)" in pendencias
    # Sem reativar (a carga), a C2 inativa não casa: nasce outra.
    plano_carga = ldc.planejar(r, [p1.L_A17, c50, c2])
    assert [m.valor("sku") for m in plano_carga.com(ldc.CRIAR)] == ["dg1032", "z2825"]
