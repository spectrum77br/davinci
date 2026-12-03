# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""M-322 (03/12/2026): "Obedece a margem mínima" da Categoria de venda — migration 0552,
services/pricing/custo_total, PATCH/POST de /api/produto-cadastros/categorias-venda e /api/segments,
respostas, Histórico e scripts/m322_recalcular_centros (item 8).

- Cálculo (itens 2 e 3): o "m" do Custo total sai só das ativas que obedecem, na posição delas (a
  N-ésima ativa continua margin{N}); nenhuma que obedece, ou todas as que obedecem sem marg (no par
  do ML, nas duas linhas): todas as ativas, como antes; sem marg nenhuma: vazio. Vale em todo uso
  (PATCH da conta, conta nova, troca de centro, comissão do ML e o recálculo do centro).
- EXEMPLO do pedido (Celular, Shopee 14%): injox 0 → 6 (só salvado e avulso preenchidos: 0, não
  vazio); mega 7; VR (mínima 30) 10, e só salvado fora (avulso 33,2) 2.
- PATCH (itens 4 e 5): só a flag, só o nome, os dois; nome recusado e erro no recálculo não gravam
  nada; null não mexe; "sim" (e "true", 1…) dá 422; valor igual não recalcula; só administrador;
  inativa também; outro centro não muda; Custo total menor não barra nem muda Desconto, Afiliado e
  Ads.
- POST (item 6): sempre true, mesmo com false no corpo, nas duas rotas; o PATCH da aba Segmentos
  não muda a flag.
- Respostas e Histórico (item 7); migration 0552 (vai e volta, " SALVADO ", outra raiz); o script
  do item 8 (conferir desfaz, gravar grava, lista antes → depois).
Contas e categorias FABRICADAS no schema de teste.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    CentroCusto,
    HistoricoAlteracao,
    PricingAccount,
    PricingAdsConta,
    PricingPlatform,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    UserRole,
)
from app.routers import produto_cadastros as rota_cadastros
from app.security.jwt import issue_session_token
from app.services.pricing import custo_total
from app.services.pricing.custo_total import calcular_custo_total, margens_do_calculo
from app.services.pricing.posicoes import CAMPOS_MARGEM
from scripts import m322_recalcular_centros as script

# asyncio_mode = "auto" (pyproject): sem `pytestmark`, os testes sem banco não ganham aviso.
D = Decimal
ROTA = "/api/produto-cadastros/categorias-venda"
FLAG = "obedece_margem_minima"
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0552_segments_obedece_margem_minima.py"

# Celular na ordem das colunas da aba Contas: margin1..6.
CELULAR = ["Acessórios", "Diversos", "Regular", "Robusto", "salvado", "avulso"]
ELETRO = ["1", "salvado", "avulso"]
MALA = ["Acessórios", "salvado", "avulso", "Queima de estoque"]  # a última inativa
CATALOGO = ["Acessórios", "Diversos", "Regular", "Robusto", "Apple"]


def _m(**valores: str) -> dict[str, Decimal]:
    """margin1="0.399" … (só as preenchidas)."""
    return {campo: D(v) for campo, v in valores.items()}


# O EXEMPLO do pedido (Celular: acessórios, diversos, regular, robusto, salvado, avulso).
INJOX = _m(margin1="0.399", margin3="0.349", margin4="0.349", margin5="0.209", margin6="0.244")
MEGA = _m(margin1="0.45", margin3="0.368", margin4="0.368", margin5="0.20", margin6="0.22")
VR = _m(margin1="0.55", margin3="0.474", margin4="0.474", margin5="0.25", margin6="0.332")
SO_SALVADO_AVULSO = _m(margin5="0.209", margin6="0.244")


# ============================================================ o cálculo (sem banco)


def _linha(**margens: str) -> SimpleNamespace:
    return SimpleNamespace(**(dict.fromkeys(CAMPOS_MARGEM) | _m(**margens)))


def _custo(linha_ou_linhas, ativas, minima="25", comissoes=("0.14",)) -> Decimal | None:
    linhas = linha_ou_linhas if isinstance(linha_ou_linhas, list) else [linha_ou_linhas]
    return calcular_custo_total(
        margens_do_calculo(linhas, ativas), D(minima), [D(k) for k in comissoes]
    )


TODAS = (True,) * 6
SEM_SALVADO_AVULSO = (True, True, True, True, False, False)
SO_SALVADO_FORA = (True, True, True, True, False, True)


def test_exemplo_do_pedido_no_calculo():
    injox = _linha(**{k: str(v) for k, v in INJOX.items()})
    mega = _linha(**{k: str(v) for k, v in MEGA.items()})
    vr = _linha(**{k: str(v) for k, v in VR.items()})
    so_dois = _linha(**{k: str(v) for k, v in SO_SALVADO_AVULSO.items()})
    # Regra de hoje (todas obedecem): salvado/avulso abaixo da mínima → 0.
    assert (_custo(injox, TODAS), _custo(mega, TODAS), _custo(vr, TODAS, "30")) == (0, 0, 0)
    # Nova: injox (menor 34,9) 6; mega (36,8) 7; VR (mínima 30, menor 47,4) 10.
    assert _custo(injox, SEM_SALVADO_AVULSO) == D("6")
    assert _custo(mega, SEM_SALVADO_AVULSO) == D("7")
    assert _custo(vr, SEM_SALVADO_AVULSO, "30") == D("10")
    # VR com só o salvado fora (avulso 33,2 obedece): 2.
    assert _custo(vr, SO_SALVADO_FORA, "30") == D("2")
    # Só salvado e avulso preenchidos: as que obedecem estão sem marg → todas → 0, não vazio.
    assert _custo(so_dois, SEM_SALVADO_AVULSO) == D("0")


def test_desmarcada_no_meio_nao_muda_a_posicao_das_outras():
    # 3 ativas, a do meio desmarcada: margin1 e margin3 contam; margin2 (10%) não; margin4 está
    # gravada mas não tem categoria ativa (não conta, como antes).
    linha = _linha(margin1="0.50", margin2="0.10", margin3="0.40", margin4="0.05")
    assert margens_do_calculo([linha], (True, False, True)) == [D("0.50"), D("0.40")]
    assert _custo(linha, (True, False, True)) == calcular_custo_total(
        [D("0.40")], D("25"), [D("0.14")]
    )
    # A mesma conta com as 3 obedecendo: a de 10% volta a contar.
    assert margens_do_calculo([linha], (True, True, True)) == [D("0.50"), D("0.10"), D("0.40")]


def test_par_do_ml_olha_as_duas_linhas():
    classico = _linha(margin2="0.30")
    premium = _linha(margin1="0.40", margin2="0.30")
    ativas = (True, False)
    # A que obedece (margin1) tem marg no Premium: vale ela, nas duas linhas.
    assert margens_do_calculo([classico, premium], ativas) == [None, D("0.40")]
    assert _custo([classico, premium], ativas, comissoes=("0.11", "0.16")) == (
        calcular_custo_total([D("0.40")], D("25"), [D("0.16")])
    )
    # Sem marg nas DUAS linhas nas que obedecem: todas as ativas, como antes.
    premium.margin1 = None
    assert margens_do_calculo([classico, premium], ativas) == [None, D("0.30"), None, D("0.30")]


def test_a_flag_nunca_tira_o_teto():
    linha = _linha(margin1="0.30", margin2="0.40")
    # Nenhuma ativa obedece: todas, como antes.
    assert margens_do_calculo([linha], (False, False)) == [D("0.30"), D("0.40")]
    assert _custo(linha, (False, False)) == calcular_custo_total([D("0.30")], D("25"), [D("0.14")])
    # Categoria nova (obedece, sem marg em nenhuma conta) com as outras desmarcadas: todas.
    assert margens_do_calculo([linha], (False, False, True)) == [D("0.30"), D("0.40"), None]
    # Sem marg nenhuma: vazio; sem categoria ativa: vazio (como antes).
    assert _custo(_linha(), (True, False)) is None
    assert _custo(linha, ()) is None


def test_nenhum_nome_de_categoria_no_calculo():
    """Sem nome fixo no cálculo: avulso e salvado só na carga (migration 0552)."""
    fonte = Path(custo_total.__file__).read_text(encoding="utf-8").lower()
    codigo = fonte.split('"""', 2)[2]  # sem o docstring do topo
    assert "salvado" not in codigo and "avulso" not in codigo


def test_historico_tem_o_nome_da_flag():
    assert nomes.nome_campo(FLAG) == "Obedece a margem mínima"


# ============================================================ cenário


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user) -> SimpleNamespace:
    """Celular (6), Eletro (3), Mala (4, a última inativa) e o Catálogo (5), todas obedecendo
    (como antes da carga); os centros de custo Celular, Eletro e Mala apontando para as raízes."""
    admin = await make_user(role=UserRole.ADMIN)
    vendedor = await make_user(
        role=UserRole.USER,
        permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}},
    )
    raizes: dict[str, Segment] = {}
    folhas: dict[str, Segment] = {}
    for ordem, (nome, filhas) in enumerate(
        (("Celular", CELULAR), ("Eletro", ELETRO), ("Mala", MALA), ("Catálogo", CATALOGO))
    ):
        slug = nome.lower().replace("á", "a")
        raiz = Segment(name=nome, slug=slug, sort_order=ordem)
        db.add(raiz)
        await db.flush()
        raizes[nome] = raiz
        for i, filha in enumerate(filhas):
            s = Segment(
                parent_id=raiz.id,
                name=filha,
                slug=f"{slug}-{i}",
                sort_order=i,
                active=filha != "Queima de estoque",
            )
            db.add(s)
            folhas[f"{nome}/{filha}"] = s
    centros = {
        n: CentroCusto(nome=n, segment_id=raizes[n].id, fixo=True)
        for n in ("Celular", "Eletro", "Mala")
    }
    db.add_all(centros.values())
    await db.commit()
    return SimpleNamespace(
        admin=admin, vendedor=vendedor, raizes=raizes, folhas=folhas, centros=centros
    )


async def _marcar(db: AsyncSession, seg: Segment, valor: bool) -> None:
    """Grava a flag direto no banco (como a carga da 0552), sem recalcular nada."""
    await db.execute(update(Segment).where(Segment.id == seg.id).values({FLAG: valor}))
    await db.commit()


async def _sem_salvado_avulso(db: AsyncSession, cena, *centros: str) -> None:
    for centro in centros or ("Celular", "Eletro", "Mala"):
        for nome in ("salvado", "avulso"):
            await _marcar(db, cena.folhas[f"{centro}/{nome}"], False)


async def _conta(
    db: AsyncSession,
    cena,
    nome: str,
    centro: str = "Celular",
    plataforma=PricingPlatform.SHOPEE,
    **kw,
) -> PricingAccount:
    conta = PricingAccount(
        user_id=cena.admin.id,
        name=nome,
        platform=plataforma,
        segment_id=cena.raizes[centro].id,
        **kw,
    )
    db.add(conta)
    await db.commit()
    await db.refresh(conta)
    return conta


async def _ler(db: AsyncSession, conta_id) -> PricingAccount:
    return (
        await db.execute(
            select(PricingAccount)
            .where(PricingAccount.id == conta_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _custo_de(db: AsyncSession, conta: PricingAccount) -> Decimal | None:
    return (await _ler(db, conta.id)).custo_total_pct


async def _seg(db: AsyncSession, seg: Segment) -> Segment:
    return (
        await db.execute(
            select(Segment).where(Segment.id == seg.id).execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _patch_conta(client: AsyncClient, conta, corpo: dict):
    r = await client.patch(f"/api/pricing/accounts/{conta.id}", json=corpo)
    assert r.status_code == 200, r.text
    return r.json()


# ============================================================ o EXEMPLO pela API


async def test_exemplo_do_pedido_pela_flag(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    injox = await _conta(db, cena, "injox", commission=D("0.14"), **INJOX)
    mega = await _conta(db, cena, "mega", commission=D("0.14"), **MEGA)
    vr = await _conta(
        db,
        cena,
        "VR",
        commission=D("0.14"),
        afiliado_pct=D("5"),
        desconto_pct=D("3"),
        **VR,
    )
    db.add(PricingAdsConta(pricing_account_id=vr.id, pode_gastar_pct=D("4")))
    so_dois = await _conta(db, cena, "só dois", commission=D("0.14"), **SO_SALVADO_AVULSO)
    # Outro centro (Eletro): salvado abaixo da mínima, Custo total 0 — não pode mudar.
    eletro = await _conta(
        db, cena, "eletro", "Eletro", commission=D("0.14"), **_m(margin1="0.50", margin2="0.10")
    )
    for conta, minima in ((injox, 25), (mega, 25), (vr, 30), (so_dois, 25), (eletro, 25)):
        corpo = await _patch_conta(client, conta, {"margem_minima_pct": minima})
        assert D(corpo["custo_total_pct"]) == 0, conta.name  # regra de hoje

    salvado, avulso = cena.folhas["Celular/salvado"], cena.folhas["Celular/avulso"]
    # Só o salvado fora: VR passa a 2 (avulso 33,2 obedece); injox e mega seguem 0 (avulso
    # abaixo da mínima).
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert r.json()[FLAG] is False
    assert [await _custo_de(db, c) for c in (injox, mega, vr, so_dois)] == [0, 0, 2, 0]
    # Os dois fora: injox 6, mega 7, VR 10; só salvado e avulso preenchidos: 0 (não vazio).
    r = await client.patch(f"{ROTA}/{avulso.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert [await _custo_de(db, c) for c in (injox, mega, vr, so_dois)] == [6, 7, 10, 0]
    # Avulso volta: o Custo total do VR cai a 2, abaixo de Desconto 3 + Afiliado 5: a troca não é
    # barrada e Desconto, Afiliado e Ads ficam como estavam (a aba Contas avisa).
    r = await client.patch(f"{ROTA}/{avulso.id}", json={FLAG: True})
    assert r.status_code == 200, r.text
    assert r.json()[FLAG] is True
    depois = await _ler(db, vr.id)
    assert (depois.custo_total_pct, depois.afiliado_pct, depois.desconto_pct) == (2, 5, 3)
    ads = (
        await db.execute(
            select(PricingAdsConta.pode_gastar_pct)
            .where(PricingAdsConta.pricing_account_id == vr.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert ads == D("4")
    assert [await _custo_de(db, c) for c in (injox, mega)] == [0, 0]
    # O Eletro não mudou em nenhum momento.
    assert await _custo_de(db, eletro) == 0


# ============================================================ cada uso do cálculo


async def test_cada_uso_do_calculo_usa_so_as_que_obedecem(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    await _sem_salvado_avulso(db, cena)
    auth_as(cena.admin)
    # 1) Conta nova com a Margem mínima (routers/pricing: recalcular na criação).
    r = await client.post(
        "/api/pricing/accounts",
        json={
            "name": "nova",
            "platform": "shopee",
            "department": "celular",
            "commission": "0.14",
            "margem_minima_pct": 25,
            **{k: str(v) for k, v in INJOX.items()},
        },
    )
    assert r.status_code == 201, r.text
    assert D(r.json()["custo_total_pct"]) == D("6")

    # 2) PATCH da Margem mínima.
    conta = await _conta(db, cena, "injox", commission=D("0.14"), **INJOX)
    assert D((await _patch_conta(client, conta, {"margem_minima_pct": 25}))["custo_total_pct"]) == 6
    # 3) PATCH de uma marg: a do salvado (desmarcada) não mexe; a do Regular, sim.
    corpo = await _patch_conta(client, conta, {"margin5": "0.05"})
    assert D(corpo["custo_total_pct"]) == D("6")
    corpo = await _patch_conta(client, conta, {"margin3": "0.30"})
    # (0,30 − 0,25) × 0,86 ÷ 1,30 × 100 = 3,3 → 3.
    assert D(corpo["custo_total_pct"]) == D("3")
    # 4) PATCH da comissão: (0,30 − 0,25) × 0,70 ÷ 1,30 × 100 = 2,69 → 2.
    corpo = await _patch_conta(client, conta, {"commission": "0.30"})
    assert D(corpo["custo_total_pct"]) == D("2")

    # 5) Troca de centro (POST /department e PATCH department). Na Mala: Acessórios obedece,
    # salvado e avulso não, Queima inativa → só a margin1 (40%): 0,15 × 0,86 ÷ 1,4 → 9.
    kfa = await _conta(
        db,
        cena,
        "kfa",
        commission=D("0.14"),
        margem_minima_pct=D("25"),
        **_m(margin1="0.40", margin2="0.10", margin3="0.12", margin4="0.05", margin5="0.45"),
    )
    r = await client.post(f"/api/pricing/accounts/{kfa.id}/department", json={"department": "mala"})
    assert r.status_code == 200, r.text
    assert D(r.json()["custo_total_pct"]) == D("9")
    # De volta ao Celular: obedecem margin1..4 (40, 10, 12, 5) → menor 5% → 0.
    corpo = await _patch_conta(client, kfa, {"department": "celular"})
    assert D(corpo["custo_total_pct"]) == D("0")

    # 6) Par do ML: conta nova e a janela da comissão.
    r = await client.post(
        "/api/pricing/accounts",
        json={
            "name": "ML",
            "platform": "mercadolivre",
            "department": "celular",
            "margem_minima_pct": 25,
            **{k: str(v) for k, v in INJOX.items()},
        },
    )
    assert r.status_code == 201, r.text
    classico_id = r.json()["id"]
    # Comissões usuais 11% e 16% → a maior: (0,349 − 0,25) × 0,84 ÷ 1,349 → 6.
    assert D(r.json()["custo_total_pct"]) == D("6")
    r = await client.put(
        f"/api/pricing/accounts/{classico_id}/comissao-ml", json={"classico": 0.11, "premium": 0.30}
    )
    assert r.status_code == 200, r.text
    # (0,349 − 0,25) × 0,70 ÷ 1,349 × 100 = 5,1 → 5 nas duas.
    assert D(r.json()["classico"]["custo_total_pct"]) == D("5")
    assert D(r.json()["premium"]["custo_total_pct"]) == D("5")


async def test_recalculo_do_centro_usa_so_as_que_obedecem(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    """recalcular_contas_da_raiz (criar, excluir, ativar, desativar): o Custo total gravado (velho,
    99) volta ao das que obedecem (6), não ao de antes da M-322 (0)."""
    await _sem_salvado_avulso(db, cena)
    auth_as(cena.admin)
    conta = await _conta(
        db, cena, "injox", commission=D("0.14"), margem_minima_pct=D("25"), **INJOX
    )

    async def velho() -> None:
        await db.execute(
            update(PricingAccount)
            .where(PricingAccount.id == conta.id)
            .values(custo_total_pct=D("99"))
        )
        await db.commit()

    celular = cena.raizes["Celular"]
    celular_id = celular.id
    # Criar pela aba Segmentos e por Cadastros › Categoria de venda (a 7ª e a 8ª, sem marg).
    await velho()
    r = await client.post("/api/segments", json={"name": "Nova A", "parent_id": str(celular.id)})
    assert r.status_code == 201, r.text
    nova_a = r.json()["id"]
    assert await _custo_de(db, conta) == 6
    await velho()
    r = await client.post(
        ROTA, json={"centro_custo_id": str(cena.centros["Celular"].id), "nome": "Nova B"}
    )
    assert r.status_code == 201, r.text
    nova_b = r.json()["id"]
    assert await _custo_de(db, conta) == 6
    # Desativar e reativar (a última ativa).
    await velho()
    r = await client.patch(f"/api/segments/{nova_b}", json={"active": False})
    assert r.status_code == 200, r.text
    assert await _custo_de(db, conta) == 6
    await velho()
    r = await client.patch(f"/api/segments/{nova_b}", json={"active": True})
    assert r.status_code == 200, r.text
    assert await _custo_de(db, conta) == 6
    # Excluir pela lixeira e pela aba Segmentos.
    await velho()
    r = await client.delete(f"{ROTA}/{nova_b}")
    assert r.status_code == 204, r.text
    assert await _custo_de(db, conta) == 6
    await velho()
    r = await client.delete(f"/api/segments/{nova_a}")
    assert r.status_code == 204, r.text
    assert await _custo_de(db, conta) == 6
    # Pelo serviço direto, uma vez por centro (o que o item 8 roda): 1 conta.
    await velho()
    db.expire_all()
    feitas = await custo_total.recalcular_contas_da_raiz(db, celular_id)
    await db.commit()
    assert feitas == 1
    assert await _custo_de(db, conta) == 6


async def test_par_do_ml_so_com_as_desmarcadas_preenchidas_usa_todas(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    await _sem_salvado_avulso(db, cena)
    auth_as(cena.admin)
    r = await client.post(
        "/api/pricing/accounts",
        json={
            "name": "ML",
            "platform": "mercadolivre",
            "department": "celular",
            "margem_minima_pct": 25,
            **{k: str(v) for k, v in SO_SALVADO_AVULSO.items()},
        },
    )
    assert r.status_code == 201, r.text
    classico = SimpleNamespace(id=r.json()["id"])
    # As que obedecem sem marg nas duas linhas: todas → salvado 20,9 → 0 (não vazio).
    assert D(r.json()["custo_total_pct"]) == D("0")
    # Uma marg numa que obedece (grava nas duas linhas): vale só ela.
    corpo = await _patch_conta(client, classico, {"margin1": "0.40"})
    # (0,40 − 0,25) × 0,84 ÷ 1,40 × 100 = 9.
    assert D(corpo["custo_total_pct"]) == D("9")
    linhas = (
        (
            await db.execute(
                select(PricingAccount)
                .where(PricingAccount.par_id == r.json()["par_id"])
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert {linha.custo_total_pct for linha in linhas} == {D("9")}


async def test_inativa_nao_conta_e_tambem_se_marca(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    await _sem_salvado_avulso(db, cena, "Mala")
    auth_as(cena.admin)
    # Mala: Acessórios (40%) obedece; salvado (10%) e avulso (12%) não; Queima (5%) inativa.
    conta = await _conta(
        db,
        cena,
        "kfa",
        "Mala",
        commission=D("0.14"),
        **_m(margin1="0.40", margin2="0.10", margin3="0.12", margin4="0.05"),
    )
    assert D((await _patch_conta(client, conta, {"margem_minima_pct": 25}))["custo_total_pct"]) == 9
    queima = cena.folhas["Mala/Queima de estoque"]
    # A inativa também se marca (PATCH 200, "ativa" falso) e nada muda no Custo total.
    r = await client.patch(f"{ROTA}/{queima.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert (r.json()["ativa"], r.json()[FLAG]) == (False, False)
    assert await _custo_de(db, conta) == 9
    # Reativada já desmarcada: a coluna volta à aba Contas, mas fora do cálculo → 9.
    r = await client.patch(f"/api/segments/{queima.id}", json={"active": True})
    assert r.status_code == 200, r.text
    assert await _custo_de(db, conta) == 9
    # Marcada de novo: os 5% entram → 0.
    r = await client.patch(f"{ROTA}/{queima.id}", json={FLAG: True})
    assert r.status_code == 200, r.text
    assert await _custo_de(db, conta) == 0


async def test_item_3_nunca_tira_o_teto_nem_com_categoria_nova(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    await _sem_salvado_avulso(db, cena, "Eletro")
    auth_as(cena.admin)
    # Eletro: "1" obedece mas está sem marg; salvado (30%) e avulso (35%) não obedecem → todas.
    conta = await _conta(
        db, cena, "vortan", "Eletro", commission=D("0.14"), **_m(margin2="0.30", margin3="0.35")
    )
    # (0,30 − 0,25) × 0,86 ÷ 1,30 × 100 = 3,3 → 3.
    assert D((await _patch_conta(client, conta, {"margem_minima_pct": 25}))["custo_total_pct"]) == 3
    # Categoria nova (obedece, sem marg em conta nenhuma): continua 3, não vazio.
    r = await client.post(
        ROTA, json={"centro_custo_id": str(cena.centros["Eletro"].id), "nome": "Nova"}
    )
    assert r.status_code == 201, r.text
    nova = r.json()["id"]
    assert await _custo_de(db, conta) == 3
    # A nova ganha marg (50%): só ela vale → (0,50 − 0,25) × 0,86 ÷ 1,50 × 100 = 14,3 → 14.
    assert D((await _patch_conta(client, conta, {"margin4": "0.50"}))["custo_total_pct"]) == 14
    # Nenhuma ativa obedece ("1" e a nova desmarcadas): todas → menor 30% → 3.
    for alvo in (cena.folhas["Eletro/1"].id, nova):
        r = await client.patch(f"{ROTA}/{alvo}", json={FLAG: False})
        assert r.status_code == 200, r.text
    assert await _custo_de(db, conta) == 3


# ============================================================ PATCH /categorias-venda


async def test_patch_so_a_flag_so_o_nome_e_os_dois(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    salvado = cena.folhas["Celular/salvado"]
    # Só a flag.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()[FLAG]) == ("salvado", False)
    assert (s := await _seg(db, salvado)).name == "salvado" and s.obedece_margem_minima is False
    # Só o nome: a flag fica.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": "Salvado"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()[FLAG]) == ("Salvado", False)
    assert ((s := await _seg(db, salvado)).name, s.obedece_margem_minima) == ("Salvado", False)
    # Os dois.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": "salvado", FLAG: True})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()[FLAG]) == ("salvado", True)
    assert ((s := await _seg(db, salvado)).name, s.obedece_margem_minima) == ("salvado", True)
    # Nome igual ao de agora com a flag: só a flag muda.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": "salvado", FLAG: False})
    assert r.status_code == 200, r.text
    assert ((s := await _seg(db, salvado)).name, s.obedece_margem_minima) == ("salvado", False)


async def test_so_a_flag_nao_confere_o_nome(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    """Nome antigo que o lápis recusaria (repetido no centro, ou "Apple") não trava a flag."""
    auth_as(cena.admin)
    eletro = cena.raizes["Eletro"]
    repetida = Segment(parent_id=eletro.id, name="Avulso", slug="eletro-x", sort_order=3)
    db.add(repetida)
    await db.commit()
    r = await client.patch(f"{ROTA}/{repetida.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert (await _seg(db, repetida)).obedece_margem_minima is False
    # Mandar o MESMO nome junto também não confere.
    r = await client.patch(f"{ROTA}/{repetida.id}", json={"nome": "Avulso", FLAG: True})
    assert r.status_code == 200, r.text
    # O nome reservado não troca, mas a flag dele muda.
    apple = Segment(parent_id=eletro.id, name="Apple", slug="eletro-apple", sort_order=4)
    db.add(apple)
    await db.commit()
    r = await client.patch(f"{ROTA}/{apple.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert (await _seg(db, apple)).obedece_margem_minima is False


async def test_nome_recusado_nao_grava_a_flag(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    conta = await _conta(
        db, cena, "injox", commission=D("0.14"), margem_minima_pct=D("25"), **INJOX
    )
    await db.execute(
        update(PricingAccount).where(PricingAccount.id == conta.id).values(custo_total_pct=99)
    )
    await db.commit()
    salvado = cena.folhas["Celular/salvado"]
    for nome, status, code in (
        ("Acessórios", 409, "nome_repetido"),
        ("Apple", 409, "categoria_venda_nome_reservado"),
        ("   ", 422, "nome_vazio"),
    ):
        r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": nome, FLAG: False})
        assert r.status_code == status, (nome, r.text)
        assert r.json()["detail"]["code"] == code
        s = await _seg(db, salvado)
        assert (s.name, s.obedece_margem_minima) == ("salvado", True), nome
    # Nada recalculado.
    assert await _custo_de(db, conta) == 99


async def test_null_nao_mexe_e_valor_que_nao_e_booleano_da_422(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    salvado = cena.folhas["Celular/salvado"]
    await _marcar(db, salvado, False)
    for corpo in ({FLAG: None}, {}, {"nome": None}, {"nome": None, FLAG: None}):
        r = await client.patch(f"{ROTA}/{salvado.id}", json=corpo)
        assert r.status_code == 200, (corpo, r.text)
        assert (r.json()["nome"], r.json()[FLAG]) == ("salvado", False), corpo
    # null no nome com a flag: só a flag.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": None, FLAG: True})
    assert r.status_code == 200, r.text
    assert ((s := await _seg(db, salvado)).name, s.obedece_margem_minima) == ("salvado", True)
    for ruim in ("sim", "não", "true", "false", 1, 0, "", [], {}):
        r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: ruim, "nome": "Outro"})
        assert r.status_code == 422, (ruim, r.text)
    s = await _seg(db, salvado)
    assert (s.name, s.obedece_margem_minima) == ("salvado", True)


async def test_valor_igual_nao_recalcula(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena, monkeypatch
):
    auth_as(cena.admin)
    chamadas: list = []
    original = rota_cadastros.recalcular_contas_da_raiz

    async def contando(session, raiz_id):
        chamadas.append(raiz_id)
        return await original(session, raiz_id)

    monkeypatch.setattr(rota_cadastros, "recalcular_contas_da_raiz", contando)
    conta = await _conta(
        db, cena, "injox", commission=D("0.14"), margem_minima_pct=D("25"), **INJOX
    )
    await db.execute(
        update(PricingAccount).where(PricingAccount.id == conta.id).values(custo_total_pct=99)
    )
    await db.commit()
    salvado = cena.folhas["Celular/salvado"]
    # Igual ao que está (true), com ou sem o nome: 200 e nenhum recálculo.
    for corpo in ({FLAG: True}, {"nome": "Salvado", FLAG: True}):
        r = await client.patch(f"{ROTA}/{salvado.id}", json=corpo)
        assert r.status_code == 200, r.text
    assert chamadas == []
    assert await _custo_de(db, conta) == 99
    # Mudou: recalcula o centro dela, uma vez.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert chamadas == [cena.raizes["Celular"].id]
    # Só salvado fora: avulso 24,4 < 25 → 0.
    assert await _custo_de(db, conta) == 0


async def test_erro_no_recalculo_nao_grava_nada(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena, monkeypatch
):
    auth_as(cena.admin)

    async def quebra(session, raiz_id):
        raise RuntimeError("recálculo quebrou")

    monkeypatch.setattr(rota_cadastros, "recalcular_contas_da_raiz", quebra)
    salvado = cena.folhas["Celular/salvado"]
    with pytest.raises(RuntimeError, match="recálculo quebrou"):
        await client.patch(f"{ROTA}/{salvado.id}", json={"nome": "Salvado 2", FLAG: False})
    s = await _seg(db, salvado)
    assert (s.name, s.obedece_margem_minima) == ("salvado", True)


async def test_nome_e_flag_travam_a_raiz_antes_de_mexer_na_categoria(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    """Nome + flag: o FOR UPDATE da raiz sai ANTES do UPDATE da categoria (raiz → categoria,
    como excluir e ativar/desativar; ao contrário, duas rotas no mesmo centro dão deadlock)."""
    auth_as(cena.admin)
    salvado = cena.folhas["Celular/salvado"]
    comandos: list[str] = []

    def _antes(_conn, _cursor, statement, *_a, **_kw) -> None:
        comandos.append(" ".join(statement.split()).upper())

    motor = _db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", _antes)
    try:
        r = await client.patch(f"{ROTA}/{salvado.id}", json={"nome": "Salvado", FLAG: False})
    finally:
        event.remove(motor, "before_cursor_execute", _antes)
    assert r.status_code == 200, r.text
    trava = next(i for i, c in enumerate(comandos) if c.endswith("FOR UPDATE"))
    muda = next(i for i, c in enumerate(comandos) if re.match(r"UPDATE (\S+\.)?SEGMENTS SET", c))
    assert trava < muda, comandos
    assert ((s := await _seg(db, salvado)).name, s.obedece_margem_minima) == ("Salvado", False)


async def test_flag_relida_depois_da_trava(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena, monkeypatch
):
    """Outra troca grava a mesma marcação enquanto esta espera a trava: não recalcula (nada
    mudou), e o nome que veio junto grava. Excluída nesse meio-tempo: 404, nada quebra."""
    auth_as(cena.admin)
    salvado = cena.folhas["Celular/salvado"]
    avulso = cena.folhas["Celular/avulso"]
    chamadas: list = []
    original_rec = rota_cadastros.recalcular_contas_da_raiz

    async def contando(session, raiz_id):
        chamadas.append(raiz_id)
        return await original_rec(session, raiz_id)

    monkeypatch.setattr(rota_cadastros, "recalcular_contas_da_raiz", contando)
    original_trava = rota_cadastros.cv.travar_centro
    no_meio: list = []

    async def outra_pessoa_antes(session, raiz_id):
        for passo in no_meio:
            await db.execute(passo)
            await db.commit()
        no_meio.clear()
        await original_trava(session, raiz_id)

    monkeypatch.setattr(rota_cadastros.cv, "travar_centro", outra_pessoa_antes)
    # Só a flag: a outra já gravou false → 200 com false e nenhum recálculo.
    no_meio.append(update(Segment).where(Segment.id == salvado.id).values({FLAG: False}))
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()[FLAG]) == ("salvado", False)
    assert chamadas == []
    # Nome + flag: o nome grava, sem recálculo.
    no_meio.append(update(Segment).where(Segment.id == avulso.id).values({FLAG: False}))
    r = await client.patch(f"{ROTA}/{avulso.id}", json={"nome": "Avulso", FLAG: False})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()[FLAG]) == ("Avulso", False)
    assert ((s := await _seg(db, avulso)).name, s.obedece_margem_minima) == ("Avulso", False)
    assert chamadas == []
    # Ninguém mexeu no meio-tempo: ainda muda → grava e recalcula uma vez.
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: True})
    assert r.status_code == 200, r.text
    assert r.json()[FLAG] is True
    assert (await _seg(db, salvado)).obedece_margem_minima is True
    assert chamadas == [cena.raizes["Celular"].id]
    # Excluída enquanto esperava: 404.
    no_meio.append(delete(Segment).where(Segment.id == salvado.id))
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 404, r.text
    assert r.json()["detail"]["code"] == "categoria_venda_nao_encontrada"


async def test_so_administrador_muda_a_flag(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.vendedor)
    salvado = cena.folhas["Celular/salvado"]
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "admin_only"
    assert (await _seg(db, salvado)).obedece_margem_minima is True
    # Quem vê Cadastros lê a flag na lista.
    r = await client.get("/api/produto-cadastros")
    assert r.status_code == 200, r.text
    linha = next(c for c in r.json()["cadastros"] if c["id"] == str(salvado.id))
    assert linha[FLAG] is True


async def test_outro_centro_nao_muda(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    mala = await _conta(
        db,
        cena,
        "kfa",
        "Mala",
        commission=D("0.14"),
        margem_minima_pct=D("25"),
        custo_total_pct=D("77"),
        **_m(margin1="0.40", margin2="0.10"),
    )
    cel = await _conta(db, cena, "injox", commission=D("0.14"), margem_minima_pct=D("25"), **INJOX)
    r = await client.patch(f"{ROTA}/{cena.folhas['Celular/salvado'].id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    # O Celular foi recalculado; a Mala (com o mesmo nome "salvado") não.
    assert await _custo_de(db, cel) == 0
    assert await _custo_de(db, mala) == 77
    assert (await _seg(db, cena.folhas["Mala/salvado"])).obedece_margem_minima is True


# ============================================================ POST e a aba Segmentos


async def test_criar_sempre_obedece_mesmo_com_false(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    auth_as(cena.admin)
    r = await client.post(
        ROTA,
        json={"centro_custo_id": str(cena.centros["Eletro"].id), "nome": "Nova", FLAG: False},
    )
    assert r.status_code == 201, r.text
    assert r.json()[FLAG] is True
    nova = await db.get(Segment, r.json()["id"])
    assert nova.obedece_margem_minima is True
    r = await client.post(
        "/api/segments",
        json={"name": "Outra", "parent_id": str(cena.raizes["Eletro"].id), FLAG: False},
    )
    assert r.status_code == 201, r.text
    assert r.json()[FLAG] is True
    outra = await db.get(Segment, r.json()["id"])
    assert outra.obedece_margem_minima is True
    # A aba Segmentos não muda a flag (só o PATCH de Cadastros › Categoria de venda).
    r = await client.patch(f"/api/segments/{outra.id}", json={FLAG: False, "name": "Outra 2"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()[FLAG]) == ("Outra 2", True)
    s = await _seg(db, outra)
    assert (s.name, s.obedece_margem_minima) == ("Outra 2", True)


# ============================================================ respostas


async def test_respostas_tem_a_flag_e_null_nos_outros_cadastros(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    await _sem_salvado_avulso(db, cena)
    tipo = ProdutoCadastroTipo(nome="Cor", chave="cor")
    db.add(tipo)
    await db.flush()
    db.add(ProdutoCadastro(tipo_id=tipo.id, nome="Preto"))
    await db.commit()
    auth_as(cena.admin)
    r = await client.get("/api/produto-cadastros")
    assert r.status_code == 200, r.text
    linhas = r.json()["cadastros"]
    vendas = [
        (c["centro_custo"], c["nome"], c[FLAG])
        for c in linhas
        if c["tipo_chave"] == "categoria_venda"
    ]
    # As 13 categorias dos 3 centros (Celular 6, Eletro 3, Mala 4 com a inativa; o Catálogo não
    # aparece aqui): avulso e salvado desmarcadas em cada centro, as outras marcadas.
    assert len(vendas) == 13
    assert [v for v in vendas if v[2] is False] == [
        (centro, nome, False)
        for centro in ("Celular", "Eletro", "Mala")
        for nome in ("salvado", "avulso")
    ]
    assert all(v[2] is True for v in vendas if v[1] not in ("salvado", "avulso"))
    # Nos outros cadastros (Cor, Tipo de conta): null.
    outros = [c for c in linhas if c["tipo_chave"] != "categoria_venda"]
    assert {c["tipo_nome"] for c in outros} >= {"Cor", "Tipo de conta"}
    assert all(c[FLAG] is None for c in outros)
    # A aba Segmentos (e a aba Contas, que lê de lá) também.
    segs = {s["id"]: s for s in (await client.get("/api/segments")).json()}
    assert segs[str(cena.folhas["Celular/salvado"].id)][FLAG] is False
    assert segs[str(cena.folhas["Celular/Regular"].id)][FLAG] is True
    assert segs[str(cena.folhas["Catálogo/Apple"].id)][FLAG] is True
    arvore = (await client.get("/api/segments/tree")).json()
    celular = next(n for n in arvore if n["id"] == str(cena.raizes["Celular"].id))
    assert [(f["name"], f[FLAG]) for f in celular["children"]][-2:] == [
        ("salvado", False),
        ("avulso", False),
    ]
    # POST e PATCH respondem com ela.
    r = await client.post(
        ROTA, json={"centro_custo_id": str(cena.centros["Mala"].id), "nome": "Mochilas"}
    )
    assert r.status_code == 409  # a última da Mala está inativa (regra de antes)
    r = await client.post(
        ROTA, json={"centro_custo_id": str(cena.centros["Celular"].id), "nome": "Mochilas"}
    )
    assert r.status_code == 201 and r.json()[FLAG] is True
    r = await client.patch(f"{ROTA}/{r.json()['id']}", json={FLAG: False})
    assert r.status_code == 200 and r.json()[FLAG] is False


# ============================================================ Histórico


async def test_historico_mostra_obedece_a_margem_minima(
    db: AsyncSession, client: AsyncClient, cena
):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    salvado = cena.folhas["Celular/salvado"]
    r = await client.patch(f"{ROTA}/{salvado.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "segments")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["U"]
    fk = await leitura.nomes_de_fk(db, alteracoes)
    campo = next(c for c in leitura.campos(alteracoes[0], fk) if c["campo"] == FLAG)
    assert campo == {
        "campo": FLAG,
        "nome": "Obedece a margem mínima",
        "antes": "sim",
        "depois": "não",
    }


# ============================================================ migration 0552


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0552", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0552_depois_da_0551_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0552_segments_obedece_margem_minima",
        "0551_produto_regras_prioridade",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    # Uma ponta só (com duas, o `alembic upgrade head` do deploy recusa), e a 0552 nela: hoje é a
    # própria ponta; uma migration depois dela não quebra este teste.
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'segments' AND column_name = :c"
                ),
                {"s": schema, "c": FLAG},
            )
        ).all()
    ]


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0552_carga_vai_e_volta(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0552"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(f'CREATE TABLE "{rascunho}".segments (LIKE "{modelo}".segments INCLUDING ALL)')
    )
    # A tabela como estava na 0551.
    await db.execute(text(f'ALTER TABLE "{rascunho}".segments DROP COLUMN {FLAG}'))
    tabela = f'"{rascunho}".segments'
    # Raízes: Celular, " ELETRO " (maiúscula e espaço), Mala, Catálogo e outra raiz qualquer.
    linhas = {
        "celular": (None, "Celular"),
        "eletro": (None, " ELETRO "),
        "mala": (None, "Mala"),
        "catalogo": (None, "Catálogo"),
        "outra": (None, "Outra"),
        # Filhas que desmarcam: nome exato, sem maiúscula nem espaço nas pontas (ativa ou não).
        "cel-salvado": ("celular", " SALVADO "),
        "cel-avulso": ("celular", "Avulso"),
        "ele-salvado": ("eletro", "salvado"),
        "ele-avulso": ("eletro", "avulso"),
        "mala-salvado": ("mala", "salvado"),
        "mala-avulso": ("mala", "AVULSO"),
        # Ficam marcadas: outros nomes, outra raiz, neto, a própria raiz.
        "cel-acessorios": ("celular", "Acessórios"),
        "cel-salvado2": ("celular", "salvado 2"),
        "cel-meio": ("celular", "sal vado"),
        "cat-salvado": ("catalogo", "salvado"),
        "outra-avulso": ("outra", "avulso"),
        "neto-avulso": ("cel-acessorios", "avulso"),
    }
    ids: dict[str, str] = {}
    for chave, (pai, nome) in linhas.items():
        ids[chave] = (
            await db.execute(
                text(
                    f"INSERT INTO {tabela} (id, parent_id, name, slug, sort_order, active,"
                    " created_at, updated_at) VALUES (gen_random_uuid(), :pai, :nome, :slug, 0,"
                    " :ativa, now(), now()) RETURNING id"
                ),
                {
                    "pai": ids.get(pai) if pai else None,
                    "nome": nome,
                    "slug": chave,
                    "ativa": chave != "mala-salvado",
                },
            )
        ).scalar_one()
    await db.commit()
    desmarcadas = {
        "cel-salvado",
        "cel-avulso",
        "ele-salvado",
        "ele-avulso",
        "mala-salvado",
        "mala-avulso",
    }

    async def flags() -> dict[str, bool]:
        por_id = {
            str(i): v for i, v in (await db.execute(text(f"SELECT id, {FLAG} FROM {tabela}"))).all()
        }
        return {chave: por_id[str(i)] for chave, i in ids.items()}

    mod.SCHEMA = rascunho
    try:
        assert await _coluna(db, rascunho) == []
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert feito == [(FLAG, "boolean", "NO", "true")]
        # Igual ao modelo (o create_all dos testes).
        assert feito == await _coluna(db, modelo)
        assert await flags() == {chave: chave not in desmarcadas for chave in ids}
        # Linha nova nasce marcada (o default do banco).
        await db.execute(
            text(
                f"INSERT INTO {tabela} (id, name, slug, sort_order, active, created_at,"
                " updated_at) VALUES (gen_random_uuid(), 'nova', 'nova', 0, true, now(), now())"
            )
        )
        await db.commit()
        assert (
            await db.execute(text(f"SELECT {FLAG} FROM {tabela} WHERE slug = 'nova'"))
        ).scalar_one() is True
        await db.execute(text(f"DELETE FROM {tabela} WHERE slug = 'nova'"))
        await db.commit()
        # Desce: a coluna sai e as linhas ficam.
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        assert (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one() == len(ids)
        # E sobe de novo igual.
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
        assert await flags() == {chave: chave not in desmarcadas for chave in ids}
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================ item 8 (o script)


async def test_script_do_item_8_conferir_desfaz_e_gravar_grava(
    db: AsyncSession, client: AsyncClient, auth_as: Callable, cena
):
    # Contas calculadas pela regra de antes (todas obedecem) e depois a carga da 0552 (sem
    # recalcular): o Custo total gravado ficou velho.
    auth_as(cena.admin)
    injox = await _conta(db, cena, "injox", commission=D("0.14"), **INJOX)
    vr = await _conta(db, cena, "VR", commission=D("0.14"), **VR)
    so_dois = await _conta(db, cena, "só dois", commission=D("0.14"), **SO_SALVADO_AVULSO)
    sem_minima = await _conta(
        db, cena, "sem mínima", commission=D("0.14"), custo_total_pct=D("8"), **INJOX
    )
    eletro = await _conta(
        db, cena, "vortan", "Eletro", commission=D("0.14"), **_m(margin1="0.55", margin2="0.10")
    )
    for conta, minima in ((injox, 25), (vr, 30), (so_dois, 25), (eletro, 25)):
        assert (
            D((await _patch_conta(client, conta, {"margem_minima_pct": minima}))["custo_total_pct"])
            == 0
        )
    r = await client.post(
        "/api/pricing/accounts",
        json={
            "name": "atlas",
            "platform": "mercadolivre",
            "department": "celular",
            "margem_minima_pct": 25,
            **{k: str(v) for k, v in INJOX.items()},
        },
    )
    assert r.status_code == 201 and D(r.json()["custo_total_pct"]) == 0
    par_id = r.json()["par_id"]
    await _sem_salvado_avulso(db, cena)

    async def valores() -> list:
        return [await _custo_de(db, c) for c in (injox, vr, so_dois, sem_minima, eletro)]

    # CONFERIR: mostra antes → depois e não grava nada.
    texto: list[str] = []
    async with _sessao() as s:
        centros = await script.rodar(s, gravar=False, saida=texto.append)
    saida = "\n".join(texto)
    assert await valores() == [0, 0, 0, 8, 0]
    assert [(c.nome, len(c.mudaram)) for c in centros] == [
        ("Celular", 3),
        ("Eletro", 1),
        ("Mala", 0),
    ]
    assert "Celular: 6 categorias ativas; não obedecem à margem mínima: salvado, avulso" in saida
    assert "Mala: 3 categorias ativas; não obedecem à margem mínima: salvado, avulso" in saida
    assert "Celular · injox (shopee): 0 → 6" in saida
    assert "Celular · VR (shopee): 0 → 10" in saida
    assert "Celular · atlas (mercadolivre, Clássico + Premium): 0 → 6" in saida
    # (0,55 − 0,25) × 0,86 ÷ 1,55 × 100 = 16,6 → 16.
    assert "Eletro · vortan (shopee): 0 → 16" in saida
    assert "só dois" not in saida and "sem mínima" not in saida
    assert "Mudaram o Custo total: 4 de 6 contas (7 linhas na aba Contas)" in saida
    assert "CONFERIR — calculado e desfeito, nada foi gravado" in saida

    # GRAVAR: grava; a 2ª rodada não muda nada.
    texto.clear()
    async with _sessao() as s:
        await script.rodar(s, gravar=True, saida=texto.append)
    assert "Gravado." in "\n".join(texto)
    assert await valores() == [6, 10, 0, 8, 16]
    par = (
        (
            await db.execute(
                select(PricingAccount.custo_total_pct).where(PricingAccount.par_id == par_id)
            )
        )
        .scalars()
        .all()
    )
    assert par == [D("6"), D("6")]
    texto.clear()
    async with _sessao() as s:
        await script.rodar(s, gravar=False, saida=texto.append)
    assert "Mudaram o Custo total: 0 de 6 contas (7 linhas na aba Contas)" in "\n".join(texto)


async def test_script_do_item_8_conexao_do_conferir_e_so_leitura(db: AsyncSession, cena, capsys):
    await script._rodar(script._argumentos([]))
    assert "CONFERIR — calculado e desfeito" in capsys.readouterr().out
    engine = script._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            assert (await conn.execute(text("SHOW transaction_read_only"))).scalar_one() == "on"
    finally:
        await engine.dispose()
    assert script._argumentos(["conferir"]).gravar is False
    assert script._argumentos(["gravar"]).gravar is True
    assert script._argumentos(["--gravar"]).gravar is True
    with pytest.raises(SystemExit):
        script._argumentos(["--conferir", "--gravar"])
    with pytest.raises(SystemExit):
        script._argumentos(["conferir", "--gravar"])


def _sessao():
    import app.db as _db

    return _db.SessionLocal()
