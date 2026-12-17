"""M-694 + M-703 (10/12/2026) — Pedidos › subaba Manutenção: a lista dos lançamentos Manutenção da
Devolução (GET /api/pedidos-venda/manutencao) e a gravação de Técnico, Serviço e Valor no mesmo
lançamento (PATCH /api/pedidos-venda/manutencao/{id}); a migration 0601 (devolutions.servico).

O Estoque (o CSV de produtos do ERP) é de mentira: `buscar_produtos_do_erp` devolve o texto do
teste. Só dados FALSOS.

- a lista: pendentes e finalizados, sem o corte de 180 dias da Pedidos; outra condição fica fora; pedido,
  plataforma, conta (sem o espaço da frente) e data do pedido da devolução;
- o Código SEMPRE sem a tag de envio (linha simples e kit, também sem a leitura do Estoque); o
  Custo do produto: o do sem tag ativo; senão, o do registro com tag ativo; nenhum ativo, o
  gravado na Devolução; sem a dica de armazém (a ideia nova de 10/12/2026);
- os cadastros de Técnico e Serviço vazios (P-683);
- quem só consulta: só os pedidos da cerca, e 403 ao gravar;
- a gravação muda só tecnico/servico/custo_manutencao, com o Histórico (gatilho + evento), sem
  mexer no Reembolso, no estoque ou no Bling; Valor aceito e recusado; nome fora do cadastro;
- a migration 0601 sobe igual ao modelo e desce.
- M-772: a plataforma pelo cadastro de Plataformas (services/plataformas.py, M-756): `plataforma`
  com o Nome do cadastro e `plataforma_codigo` com o código; o marketplace da loja; sem loja, a 1ª
  palavra da conta pelos apelidos ('mercado', 'meli'), pelo código ou pelo Nome (sem diferenciar
  maiúsculas); fora do cadastro, None. O cadastro é o de mentira do teste (`cadastro`), lido uma
  vez por chamada da lista.
"""

# ruff: noqa: S608

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import (
    Base,
    BlingOrder,
    Company,
    Devolution,
    HistoricoAlteracao,
    HistoricoEvento,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Refund,
    Store,
    UserRole,
)
from app.models.enums import Marketplace, StoreStatus
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_regras import ProdutoRegra
from app.security.jwt import issue_session_token
from app.services import erp_acesso
from app.services import pedido_manutencao as pm
from app.services.plataformas import RESERVA_PLATAFORMAS
from app.services.pricing import linhas_do_cadastro_leitura as leitura

ROTA = "/api/pedidos-venda/manutencao"
# M-1015 (17/12/2026): quem lê a Manutenção pelos grupos é a linha Pedidos › Manutenção.
VER = {"pedidos_manutencao": {"view": True, "edit": False, "delete": False}}
TAGS = (".ci", ".pi", ".ra", ".sp")
CSV = "\n".join(
    [
        "Código;Descrição;Tipo;Situação;Custo inicial",
        "dg010.pi;Uranyx F105;simple;active;1720,00",
        "dg023.ra;Uranyx A17 antigo;simple;inactive;300,00",
        "dg023;Uranyx A17;simple;active;470,00",
        "b030.18;Mala Lisa M2;simple;inactive;80,00",
        "z0399;Uranyx salvado;simple;active;674,50",
        "dg050.sp;Uranyx G50 armazém sp;simple;active;910,00",
        "dg050;Uranyx G50;simple;active;880,00",
        "dg023.ci+a004.ci;Kit Uranyx A17 + capa;kit;active;520,00",
        "dg060.ci;Uranyx G60;simple;deleted;300,00",
        "dg053.sp;Uranyx G53 armazém sp;simple;inactive;700,00",
        "dg053.ci;Uranyx G53 armazém ci;simple;active;650,00",
        "dg070.ci;Uranyx G70 armazém ci;simple;inactive;400,00",
        "dg070.sp;Uranyx G70 armazém sp;simple;deleted;400,00",
        "dg077.ci+a001;Kit Uranyx G77 + capa;kit;active;300,00",
    ]
)


@pytest.fixture
def estoque(monkeypatch):
    """O CSV de produtos do ERP, de mentira (o texto do teste)."""
    estado = {"texto": CSV, "erro": None}

    async def _buscar(transport=None):
        if estado["erro"]:
            raise estado["erro"]
        return estado["texto"]

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _buscar)
    return estado


@pytest.fixture(autouse=True)
def cadastro(monkeypatch):
    """M-772: o cadastro de Plataformas de mentira (as 11 de hoje; cada teste pode renomear,
    incluir ou tirar), no lugar da leitura do banco que a rota faz. `lidas` guarda a sessão de
    cada leitura."""
    from app.routers import pedido_manutencao as rota

    estado = {"lista": [dict(p) for p in RESERVA_PLATAFORMAS], "lidas": []}

    async def _ler(session=None):
        estado["lidas"].append(session)
        return [dict(p) for p in estado["lista"]]

    monkeypatch.setattr(rota, "plataformas_do_cadastro", _ler)
    return estado


@pytest.fixture
async def harry(db, make_user, monkeypatch):
    """Administrador liberado no ERP: o Pedidos inteiro."""
    u = await make_user(role=UserRole.ADMIN, email=f"harry-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    return u


def _logar(client, user) -> None:
    """O login de verdade (o cookie): o Histórico fica com a pessoa."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _tags(db) -> dict[str, UUID]:
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    cads = {t: ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS}
    db.add_all(cads.values())
    await db.flush()
    return {t: c.id for t, c in cads.items()}


async def _loja(db, user) -> Store:
    empresa = Company(
        razao_social="Empresa Teste",
        cnpj=uuid4().hex[:14],
        apelido=f"e-{uuid4().hex[:6]}",
        responsavel_id=user.id,
    )
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id,
        marketplace=Marketplace.SHOPEE,
        status=StoreStatus.ACTIVE,
        apelido_override="Shopee ATV",
        bling_store_id=990001,
    )
    db.add(loja)
    await db.flush()
    return loja


def _lanc(**kw) -> Devolution:
    base = {"conta": "Shopee ATV", "condicao_produto": "Manutenção", "quantidade": 1}
    return Devolution(**{**base, **kw})


async def _por_id(client) -> dict[str, dict]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return {i["id"]: i for i in r.json()["itens"]}


# ================================================================ a lista


async def test_lista_pendentes_e_finalizados_com_codigo_e_custo_pelo_estoque(
    client, db, harry, auth_as, estoque
):
    tags = await _tags(db)
    await _loja(db, harry)
    # dg023 sem tag: o armazém dele é o .sp (a Tag de envio do cadastro).
    db.add(ProdutoRegra(sku_base="dg023", tag_envio_id=tags[".sp"]))
    db.add(
        BlingOrder(
            bling_id=91,
            numero="313500",
            numeroloja="2000018509205724",
            data=datetime(2026, 12, 8, 1, 30, tzinfo=UTC),  # 22:30 de 07/12 em Brasília
            loja="990001",
            item_codigo="dg010.pi",
            item_index=0,
        )
    )
    velho = datetime.now(UTC) - timedelta(days=200)
    a = _lanc(
        pedido_bling="313500",
        conta=" Shopee ATV",
        sku="dg010.pi",
        produtos="Uranyx F105 12.64 - Preto",
        custo_produto=900.0,  # a) ativo: nunca o custo da Devolução
        tecnico="Ozarias",
        custo_manutencao=70.0,
    )
    b = _lanc(
        pedido_bling="313501",
        pedido_marketplace="261028QWSD5BTF",
        sku="dg023.ra",
        produtos="Uranyx A17 Pro Max",
        custo_produto=10.0,
        quantidade=2,
        tecnico="Bogota",
        manutencao_destino="Novo",  # finalizado (voltou do técnico)
        data_devolvido_estoque=datetime(2026, 12, 9, 15, 0, tzinfo=UTC),
        created_at=velho,  # sem o corte de 180 dias da Pedidos
    )
    c = _lanc(
        pedido_marketplace="261119P0T83BCG", conta="ML Fiore", sku="dg1017.pi", custo_produto=55.5
    )
    d = _lanc(pedido_marketplace="261026K38S60YH", sku="b030.18", custo_produto=100.0)
    kit = _lanc(pedido_marketplace="261026KIT0001", sku="dg023.ci+a004.ci", custo_produto=1.0)
    fora = _lanc(pedido_bling="313509", sku="dg010.pi", condicao_produto="Novo")
    db.add_all([a, b, c, d, kit, fora])
    await db.commit()
    auth_as(harry)

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["tecnicos"], corpo["servicos"]) == ([], [])  # P-683 ainda não feito
    assert corpo["estoque_lido"] is True and corpo["pode_editar"] is True
    itens = {i["id"]: i for i in corpo["itens"]}
    assert set(itens) == {str(x.id) for x in (a, b, c, d, kit)}
    ia, ib, ic, idd, ikit = (itens[str(x.id)] for x in (a, b, c, d, kit))
    # Nenhum código com a tag de envio na lista (nem o do lançamento à parte).
    for item in itens.values():
        assert "sku" not in item and "codigo_dica" not in item
    assert {
        k: ia[k] for k in ("pedido_marketplace", "plataforma", "plataforma_codigo", "conta", "data")
    } == {
        "pedido_marketplace": "2000018509205724",
        "plataforma": "Shopee",
        "plataforma_codigo": "shopee",
        "conta": "Shopee ATV",
        "data": "2026-12-07",
    }
    # O código sem a tag; o dg010 sem tag não existe: o custo do registro com a tag (dg010.pi).
    assert (ia["codigo"], ia["custo"], ia["custo_dica"]) == (
        "dg010",
        1720.0,
        "Custo do produto no Estoque",
    )
    assert (ia["tecnico"], ia["servico"], ia["valor"], ia["finalizado"]) == (
        "Ozarias",
        None,
        70.0,
        None,
    )
    # O produto sem a tag ativo: o custo dele × 2, sem "custo do armazém" na dica (M-463 saiu).
    assert (ib["codigo"], ib["custo"]) == ("dg023", 940.0)
    assert ib["custo_dica"] == "Custo do produto no Estoque · 2 unidades de 470,00"
    assert (ib["finalizado"], ib["data"], ib["pedido_marketplace"]) == (
        "2026-12-09",
        None,
        "261028QWSD5BTF",
    )
    # A dica da coluna Finalizado: o código sem a tag, o armazém à parte.
    assert ib["finalizado_resumo"] == "Resolvido em 09/12/2026. dg023 voltou Novo ao armazém ra"
    # c) sem cadastro: o código sem a tag e o custo gravado; sem pedido do sistema, a conta diz a
    # plataforma (M-772: o Nome do cadastro, "ML").
    assert (ic["codigo"], ic["custo"], ic["custo_dica"], ic["plataforma"]) == (
        "dg1017",
        55.5,
        "dg1017 não tem cadastro no Estoque: custo gravado na Devolução",
        "ML",
    )
    assert ic["plataforma_codigo"] == "ml"
    assert (idd["codigo"], idd["custo"], idd["custo_dica"]) == (
        "b030.18",
        100.0,
        "b030.18 está inativo no Estoque: custo gravado na Devolução",
    )
    # O kit: cada peça sem a tag; o kit sem tag não existe: o custo do registro com a tag.
    assert (ikit["codigo"], ikit["custo"], ikit["custo_dica"]) == (
        "dg023+a004",
        520.0,
        "Custo do produto no Estoque",
    )
    # M-784: a coluna Descrição é a do cadastro do Estoque, pelo número do código (não o texto da
    # Devolução, "Uranyx F105 12.64 - Preto"); sem cadastro (dg1017), o texto da Devolução.
    assert (ia["produto"], ib["produto"], ikit["produto"]) == (
        "Uranyx F105",
        "Uranyx A17",
        "Kit Uranyx A17 + capa",
    )
    assert ic["produto"] == _txt_do_lancamento(c) and idd["produto"] == "Mala Lisa M2"
    assert (ic["centro"], idd["centro"]) == ("Celular", "Mala")


async def test_sem_o_estoque_o_custo_fica_vazio_com_o_motivo(client, db, harry, auth_as, estoque):
    estoque["erro"] = leitura.CadastroErpError("fora do ar")
    await _tags(db)
    db.add(_lanc(pedido_bling="313600", sku="dg023.ra", custo_produto=10.0))
    await db.commit()
    auth_as(harry)

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    [item] = r.json()["itens"]
    assert r.json()["estoque_lido"] is False
    # Sem o Estoque, o código continua sem a tag (a lista de tags é do DaVinci).
    assert (item["codigo"], item["custo"], item["custo_dica"]) == (
        "dg023",
        None,
        "Não foi possível ler o Estoque agora.",
    )


def _txt_do_lancamento(d):
    return (d.produtos or "").strip() or None


# ================================================================ M-772: a plataforma pelo cadastro


async def test_m772_plataforma_pelo_marketplace_da_loja_com_o_nome_do_cadastro(
    client, db, harry, auth_as, estoque, cadastro
):
    await _loja(db, harry)  # Shopee, bling_store_id 990001
    db.add(BlingOrder(bling_id=95, numero="313700", loja="990001", item_index=0))
    # A conta diz outra coisa ("ML Fiore"): vale o marketplace da loja do pedido.
    a = _lanc(pedido_bling="313700", conta="ML Fiore", sku="dg010.pi")
    db.add(a)
    await db.commit()
    auth_as(harry)

    item = (await _por_id(client))[str(a.id)]
    assert (item["plataforma"], item["plataforma_codigo"]) == ("Shopee", "shopee")
    assert len(cadastro["lidas"]) == 1 and cadastro["lidas"][0] is not None, "lido uma vez"

    # Renomeada no cadastro: o nome que aparece muda; o código (a chave) não.
    for p in cadastro["lista"]:
        if p["codigo"] == "shopee":
            p["nome"] = "Shopee Brasil"
    item = (await _por_id(client))[str(a.id)]
    assert (item["plataforma"], item["plataforma_codigo"]) == ("Shopee Brasil", "shopee")
    assert len(cadastro["lidas"]) == 2, "uma leitura por chamada da lista"

    # O marketplace fora do cadastro: a 1ª palavra da conta decide ("ML" → ml).
    cadastro["lista"] = [p for p in cadastro["lista"] if p["codigo"] != "shopee"]
    item = (await _por_id(client))[str(a.id)]
    assert (item["plataforma"], item["plataforma_codigo"]) == ("ML", "ml")


async def test_m772_sem_loja_a_primeira_palavra_da_conta(
    client, db, harry, auth_as, estoque, cadastro
):
    # Uma plataforma nova no cadastro, com o Nome diferente do código.
    cadastro["lista"].append({"codigo": "cbahia", "nome": "Casas", "ordem": 12, "simbolo": ""})
    contas = {
        "ML Fiore": ("ML", "ml"),  # o código
        "mercado Livre Atlas": ("ML", "ml"),  # o apelido 'mercado'
        "MELI teste": ("ML", "ml"),  # o apelido 'meli', sem diferenciar maiúsculas
        "TIKTOK Loja": ("TikTok", "tiktok"),  # o código em maiúsculas
        "aliexpress conta": ("AliExpress", "aliexpress"),
        "casas bahia": ("Casas", "cbahia"),  # o Nome do cadastro
        "Bahia casas": (None, None),  # só a 1ª palavra conta
        "Loja Qualquer": (None, None),  # fora do cadastro
        "Mercadolivre Fiore": (None, None),  # não é apelido da 1ª palavra
        "": (None, None),  # sem conta
    }
    lancs = {
        conta: _lanc(pedido_marketplace=f"MP{i}", conta=conta, sku="dg010.pi")
        for i, conta in enumerate(contas)
    }
    db.add_all(lancs.values())
    await db.commit()
    auth_as(harry)

    itens = await _por_id(client)

    for conta, esperado in contas.items():
        item = itens[str(lancs[conta].id)]
        assert (item["plataforma"], item["plataforma_codigo"]) == esperado, conta


async def test_m772_apelido_fora_do_cadastro_fica_none(
    client, db, harry, auth_as, estoque, cadastro
):
    # Sem a ml no cadastro, o apelido não inventa plataforma: fora do cadastro continua None.
    cadastro["lista"] = [p for p in cadastro["lista"] if p["codigo"] != "ml"]
    a = _lanc(pedido_marketplace="MP1", conta="Mercado Fiore", sku="dg010.pi")
    b = _lanc(pedido_marketplace="MP2", conta="ML Fiore", sku="dg010.pi")
    c = _lanc(pedido_marketplace="MP3", conta="Shopee ATV", sku="dg010.pi")
    db.add_all([a, b, c])
    await db.commit()
    auth_as(harry)

    itens = await _por_id(client)

    assert (itens[str(a.id)]["plataforma"], itens[str(a.id)]["plataforma_codigo"]) == (None, None)
    assert (itens[str(b.id)]["plataforma"], itens[str(b.id)]["plataforma_codigo"]) == (None, None)
    assert (itens[str(c.id)]["plataforma"], itens[str(c.id)]["plataforma_codigo"]) == (
        "Shopee",
        "shopee",
    )


def test_m784_a_descricao_vem_do_cadastro_do_estoque_pelo_numero_do_codigo():
    estoque = pm.indice_do_estoque(leitura.ler_produtos_csv(CSV))
    tags = list(TAGS)
    # O produto sem a tag (o número) primeiro, mesmo com o registro do armazém ativo.
    assert pm.descricao_do_estoque("dg050.sp", estoque, tags) == "Uranyx G50"
    assert pm.descricao_do_estoque("z0399", estoque, tags) == "Uranyx salvado"
    # Sem o produto sem a tag: o registro do armazém; o kit pelo kit.
    assert pm.descricao_do_estoque("dg010.pi", estoque, tags) == "Uranyx F105"
    assert pm.descricao_do_estoque("dg023.ci+a004.ci", estoque, tags) == "Kit Uranyx A17 + capa"
    # O ativo vence o inativo; só com inativo, o nome dele (tem cadastro).
    assert pm.descricao_do_estoque("dg053.sp", estoque, tags) == "Uranyx G53 armazém ci"
    assert pm.descricao_do_estoque("b030.18", estoque, tags) == "Mala Lisa M2"
    # Sem cadastro, excluído, sem código ou sem a leitura do Estoque: None (fica o texto da
    # Devolução).
    assert pm.descricao_do_estoque("dg1017.pi", estoque, tags) is None
    assert pm.descricao_do_estoque("dg060.ci", estoque, tags) is None
    assert pm.descricao_do_estoque("", estoque, tags) is None
    assert pm.descricao_do_estoque("dg050", None, tags) is None


def test_codigo_e_custo_sempre_sem_tag_e_o_custo_do_produto():
    estoque = pm.indice_do_estoque(leitura.ler_produtos_csv(CSV))
    tags = list(TAGS)
    # O produto sem a tag ativo: o custo dele, mesmo com o registro com a tag ativo (dg050.sp).
    produto = pm.codigo_e_custo("dg050.sp", 2, 1.0, estoque, tags)
    assert (produto.caso, produto.codigo, produto.custo) == ("produto", "dg050", 1760.0)
    assert produto.custo_dica == "Custo do produto no Estoque · 2 unidades de 880,00"
    sem_tag = pm.codigo_e_custo("z0399", 1, 1.0, estoque, tags)
    assert (sem_tag.caso, sem_tag.codigo, sem_tag.custo) == ("produto", "z0399", 674.5)
    # Sem o produto sem a tag: o registro com a tag (o custo é do produto, não do armazém).
    armazem = pm.codigo_e_custo("dg010.pi", 1, 1.0, estoque, tags)
    assert (armazem.caso, armazem.codigo, armazem.custo) == ("armazem", "dg010", 1720.0)
    assert armazem.custo_dica == "Custo do produto no Estoque"
    kit = pm.codigo_e_custo("dg023.ci+a004.ci", 1, 1.0, estoque, tags)
    assert (kit.caso, kit.codigo, kit.custo) == ("armazem", "dg023+a004", 520.0)
    # O sem tag ativo vence o com tag inativo.
    inativo = pm.codigo_e_custo("dg023.ra", 1, 1.0, estoque, tags)
    assert (inativo.caso, inativo.codigo, inativo.custo) == ("produto", "dg023", 470.0)
    # Nenhum ativo: o custo gravado; excluído conta como sem cadastro.
    nenhum = pm.codigo_e_custo("dg1017.pi", 3, 55.5, estoque, tags)
    assert (nenhum.caso, nenhum.codigo, nenhum.custo) == ("devolucao", "dg1017", 55.5)
    excluido = pm.codigo_e_custo("dg060.ci", 1, 12.0, estoque, tags)
    assert (excluido.codigo, excluido.custo, excluido.custo_dica) == (
        "dg060",
        12.0,
        "dg060 não tem cadastro no Estoque: custo gravado na Devolução",
    )
    # O lançamento sem tag (o pedido sem tag, a ideia nova): o registro do mesmo número num
    # armazém ativo (dg010.pi), nunca "não tem cadastro".
    sem_tag_no_pedido = pm.codigo_e_custo("dg010", 1, 55.0, estoque, tags)
    assert (sem_tag_no_pedido.caso, sem_tag_no_pedido.codigo, sem_tag_no_pedido.custo) == (
        "armazem",
        "dg010",
        1720.0,
    )
    # O registro vendido inativo e o mesmo número ativo em outro armazém: o custo dele (o produto
    # não está inativo).
    outro_armazem = pm.codigo_e_custo("dg053.sp", 1, 99.0, estoque, tags)
    assert (outro_armazem.caso, outro_armazem.custo, outro_armazem.custo_dica) == (
        "armazem",
        650.0,
        "Custo do produto no Estoque",
    )
    # Nenhum registro do número ativo (um inativo, um excluído): o produto está inativo.
    todos_inativos = pm.codigo_e_custo("dg070.sp", 1, 99.0, estoque, tags)
    assert (todos_inativos.custo, todos_inativos.custo_dica) == (
        99.0,
        "dg070 está inativo no Estoque: custo gravado na Devolução",
    )
    # O kit com o acessório sem tag: o próprio registro vendido.
    kit_acessorio = pm.codigo_e_custo("dg077.ci+a001", 1, 9.0, estoque, tags)
    assert (kit_acessorio.codigo, kit_acessorio.custo) == ("dg077+a001", 300.0)
    sem_leitura = pm.codigo_e_custo("dg010.pi", 1, None, None, tags)
    assert (sem_leitura.caso, sem_leitura.codigo, sem_leitura.custo) == (
        "sem_leitura",
        "dg010",
        None,
    )
    # Nenhuma dica fala de armazém.
    for c in (
        produto,
        sem_tag,
        armazem,
        kit,
        inativo,
        nenhum,
        excluido,
        sem_tag_no_pedido,
        outro_armazem,
        todos_inativos,
        kit_acessorio,
        sem_leitura,
    ):
        assert "armazém" not in (c.custo_dica or "")


async def test_quem_so_consulta_le_so_a_cerca_e_nao_grava(client, db, make_user, auth_as, estoque):
    db.add_all(
        [
            BlingOrder(bling_id=31, numero="313401", item_codigo="dg090.pi", item_index=0),
            BlingOrder(bling_id=32, numero="313402", item_codigo="b007.20", item_index=0),
        ]
    )
    pi_lanc = _lanc(pedido_bling="313401", sku="dg090.pi")
    db.add_all([pi_lanc, _lanc(pedido_bling="313402", sku="b007.20"), _lanc(sku="dg090.pi")])
    await db.commit()
    pi = await make_user(role=UserRole.USER, permissions=VER)
    pi.stock_tags = ["pi"]
    await db.commit()
    auth_as(pi)

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()["itens"]] == [str(pi_lanc.id)]
    assert r.json()["pode_editar"] is False
    r = await client.patch(f"{ROTA}/{pi_lanc.id}", json={"valor": 10})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
    await db.refresh(pi_lanc)
    assert pi_lanc.custo_manutencao is None
    # Sem a caixinha da Manutenção, nem a lista. M-1015: nem com a Pedidos inteira marcada.
    auth_as(await make_user(role=UserRole.USER, permissions={}))
    assert (await client.get(ROTA)).status_code == 403
    tudo = {"view": True, "edit": True, "delete": True}
    so_pedidos = await make_user(role=UserRole.USER, permissions={"erp_pedidos": tudo})
    so_pedidos.stock_tags = ["pi"]
    await db.commit()
    auth_as(so_pedidos)
    assert (await client.get(ROTA)).status_code == 403


# ================================================================ a gravação


def _cadastro_m838(monkeypatch, tecnicos=()):
    """O cadastro Serviços (M-832) com o Valor máximo; TODOS valem para qualquer centro (M-838)."""
    from decimal import Decimal

    async def _tecnicos(_s):
        return list(tecnicos)

    async def _servicos(_s):
        return [
            pm.ServicoDoCadastro("Limpeza", None, Decimal("40")),
            pm.ServicoDoCadastro("Troca de película", None, Decimal("20")),
            pm.ServicoDoCadastro("Troca de rodinha", None, Decimal("50")),
        ]

    monkeypatch.setattr(pm, "tecnicos_do_cadastro", _tecnicos)
    monkeypatch.setattr(pm, "servicos_do_cadastro", _servicos)


async def test_grava_varios_servicos_com_o_maximo_e_o_historico_sem_reembolso(
    client, db, harry, estoque, monkeypatch
):
    """M-838: vários serviços do cadastro, cada um com o valor (até o máximo); o Valor = a soma;
    gravar NÃO cria linha em Reembolsos (ela nasce do chamado, M-835); a aba de antes (servico /
    valor) recebe 409."""
    _cadastro_m838(monkeypatch)
    lanc = _lanc(
        pedido_bling="313700",
        sku="uaf012",  # Eletro: sem o filtro por centro, vê todos
        tecnico="Bogota",  # escrito na Devolução, fora do cadastro
        custo_produto=900.0,
        estoque_status=None,
    )
    reembolso = Refund(
        pedido_bling="313700", conta="Shopee ATV", tipo="Manutenção", reembolso=-10.0
    )
    db.add_all([lanc, reembolso])
    await db.commit()
    _logar(client, harry)
    url = f"{ROTA}/{lanc.id}"
    refunds_antes = await db.scalar(select(func.count()).select_from(Refund))

    r = await client.patch(
        url,
        json={
            "servicos": [
                {"nome": "Limpeza", "valor": 30},
                {"nome": "troca de película", "valor": 15},
                {"nome": "Troca de rodinha", "valor": 50},
            ]
        },
    )

    assert r.status_code == 200, r.text
    assert r.json() == {
        "id": str(lanc.id),
        "tecnico": "Bogota",
        "servicos": [
            {"nome": "Limpeza", "valor": 30.0, "maximo": 40.0},
            {"nome": "Troca de película", "valor": 15.0, "maximo": 20.0},
            {"nome": "Troca de rodinha", "valor": 50.0, "maximo": 50.0},
        ],
        "servico": "Limpeza, Troca de película, Troca de rodinha",
        "valor": 95.0,
    }
    await db.refresh(lanc)
    await db.refresh(reembolso)
    assert (lanc.custo_manutencao, lanc.tecnico, lanc.reembolso) == (95.0, "Bogota", False)
    assert reembolso.reembolso == -10.0  # nada no débito da tela Reembolso
    assert await db.scalar(select(func.count()).select_from(Refund)) == refunds_antes
    assert (lanc.estoque_status, lanc.data_devolvido_estoque) == (None, None)  # nem no estoque
    # A lista: os serviços com o valor e o máximo, e o cadastro inteiro com o máximo.
    lista = (await client.get(ROTA)).json()
    item = next(i for i in lista["itens"] if i["id"] == str(lanc.id))
    assert (item["servico"], item["valor"]) == (
        "Limpeza, Troca de película, Troca de rodinha",
        95.0,
    )
    assert item["servicos"][0] == {"nome": "Limpeza", "valor": 30.0, "maximo": 40.0}
    assert lista["servicos"] == [
        {"nome": "Limpeza", "valor_maximo": 40.0},
        {"nome": "Troca de película", "valor_maximo": 20.0},
        {"nome": "Troca de rodinha", "valor_maximo": 50.0},
    ]

    [alt] = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "devolutions")
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert (alt.operacao, alt.ator_id) == ("U", harry.id)
    assert (alt.depois or {}).get("custo_manutencao") == 95.0
    [ev] = (
        (
            await db.execute(
                select(HistoricoEvento)
                .where(HistoricoEvento.req_id == alt.req_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    rota = "/api/pedidos-venda/manutencao/{lancamento_id}"
    assert (ev.metodo, ev.rota, ev.tela) == ("PATCH", rota, "Pedidos")

    # Acima do máximo, valor ruim, nome fora do cadastro, repetido: 422 e nada muda.
    for corpo, code, msg in (
        ([{"nome": "Limpeza", "valor": 40.01}], "acima_do_maximo", "Limpeza: máximo R$ 40,00"),
        ([{"nome": "Limpeza", "valor": 0}], "valor_invalido", None),
        ([{"nome": "Limpeza", "valor": -1}], "valor_invalido", None),
        ([{"nome": "Limpeza", "valor": None}], "valor_invalido", None),
        ([{"nome": "Troca de tela", "valor": 10}], "servico_fora_do_cadastro", None),
        (
            [{"nome": "Limpeza", "valor": 10}, {"nome": "limpeza", "valor": 5}],
            "servico_repetido",
            None,
        ),
    ):
        r = await client.patch(url, json={"servicos": corpo})
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"]["code"] == code
        if msg:
            assert r.json()["detail"]["message"] == msg
    await db.refresh(lanc)
    assert lanc.custo_manutencao == 95.0
    # A aba de antes (um Serviço e o Valor digitado): 409, nada gravado.
    for corpo in ({"valor": 10}, {"servico": "Limpeza"}):
        r = await client.patch(url, json=corpo)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "tela_velha", corpo
    # O nome que já está no lançamento fica; um novo, só do cadastro (hoje vazio).
    assert (await client.patch(url, json={"tecnico": " Bogota "})).status_code == 200
    r = await client.patch(url, json={"tecnico": "Fulano"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "tecnico_fora_do_cadastro"
    # A lista vazia apaga.
    r = await client.patch(url, json={"tecnico": None, "servicos": []})
    assert r.json()["servicos"] == [] and r.json()["valor"] in (None, 0, 0.0)
    await db.refresh(lanc)
    assert (lanc.tecnico, lanc.custo_produto) == (None, 900.0)


async def test_nome_antigo_fora_do_cadastro_fica_com_o_valor_dele(
    client, db, harry, auth_as, monkeypatch, estoque
):
    _cadastro_m838(monkeypatch, tecnicos=["Ozarias"])
    lanc = _lanc(pedido_bling="313800", sku="dg010.pi", servico="Troca de tela")
    lanc.custo_manutencao = 150.0
    db.add(lanc)
    await db.commit()
    auth_as(harry)
    url = f"{ROTA}/{lanc.id}"
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(lanc.id))
    assert item["servicos"] == [{"nome": "Troca de tela", "valor": 150.0, "maximo": None}]

    r = await client.patch(
        url,
        json={
            "tecnico": "Ozarias",
            "servicos": [{"nome": "Troca de tela", "valor": 150}, {"nome": "Limpeza", "valor": 20}],
        },
    )

    assert r.status_code == 200, r.text
    assert (r.json()["tecnico"], r.json()["servico"], r.json()["valor"]) == (
        "Ozarias",
        "Troca de tela, Limpeza",
        170.0,
    )
    # O nome antigo só fica com o valor que tinha.
    r = await client.patch(url, json={"servicos": [{"nome": "Troca de tela", "valor": 999}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "servico_fora_do_cadastro"


async def test_peca_nova_chama_o_gancho_do_chamado_e_falha_nao_grava(
    client, db, harry, auth_as, monkeypatch, estoque
):
    """A peça da parte B (situação por peça): gravar os serviços chama o gancho do chamado
    (parte C) com motivo "manutencao"; o gancho que falha = 503 e nada gravado. A linha antiga
    não chama."""
    from app.services import devolucao_pecas as dp

    _cadastro_m838(monkeypatch)
    chamadas = []

    async def _gancho(session, numero, *, pecas, motivo):
        chamadas.append((numero, [p.id for p in pecas], motivo))

    monkeypatch.setattr(dp, "depois_de_gravar", _gancho)
    nova = _lanc(pedido_bling="314000", sku="dg010.pi", condicao_produto=None)
    nova.peca_situacao_id = 84677
    antiga = _lanc(pedido_bling="314001", sku="dg011.pi")
    db.add_all([nova, antiga])
    await db.commit()
    nova_id = nova.id
    auth_as(harry)

    ids = [i["id"] for i in (await client.get(ROTA)).json()["itens"]]
    assert str(nova.id) in ids and str(antiga.id) in ids
    corpo = {"servicos": [{"nome": "Limpeza", "valor": 30}]}
    assert (await client.patch(f"{ROTA}/{nova.id}", json=corpo)).status_code == 200
    assert (await client.patch(f"{ROTA}/{antiga.id}", json=corpo)).status_code == 200
    assert chamadas == [("314000", [nova.id], "manutencao")]
    await db.refresh(nova)
    assert nova.peca_servicos == [{"nome": "Limpeza", "valor": 30.0}]

    async def _cai(*_a, **_k):
        raise RuntimeError("o chamado caiu")

    monkeypatch.setattr(dp, "depois_de_gravar", _cai)
    r = await client.patch(
        f"{ROTA}/{nova_id}", json={"servicos": [{"nome": "Limpeza", "valor": 35}]}
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "chamado_fora"
    db.expire_all()
    nova = await db.get(Devolution, nova_id)
    assert nova.custo_manutencao == 30.0


async def test_peca_ja_finalizada_nao_muda_os_servicos(
    client, db, harry, auth_as, monkeypatch, estoque
):
    """Auditoria 13/12: a peça da parte B já finalizada (Resolvido) segue na lista, mas os
    serviços dela não mudam (o valor refeito fora da Manutenção zeraria a cobrança do chamado):
    409 ja_finalizada, nada gravado, o gancho não é chamado; a lista manda servicos_travados e o
    Técnico segue editável. A linha antiga já finalizada (sem situação por peça) segue como
    antes."""
    from datetime import UTC, datetime

    from app.services import devolucao_pecas as dp

    _cadastro_m838(monkeypatch, tecnicos=("Ozarias",))
    chamadas = []

    async def _gancho(session, numero, *, pecas, motivo):
        chamadas.append(numero)

    monkeypatch.setattr(dp, "depois_de_gravar", _gancho)
    agora = datetime.now(UTC)
    fin = _lanc(pedido_bling="314100", sku="dg060.pi", condicao_produto=None)
    fin.peca_situacao_id = 545902
    fin.manutencao_finalizada_em = agora
    fin.peca_servicos = [{"nome": "Troca de película", "valor": 15.0}]
    fin.custo_manutencao = 15.0
    fin.servico = "Troca de película"
    velha = _lanc(pedido_bling="314101", sku="dg061.pi")
    velha.manutencao_finalizada_em = agora
    no_tecnico = _lanc(pedido_bling="314102", sku="dg062.pi", condicao_produto=None)
    no_tecnico.peca_situacao_id = 84677
    db.add_all([fin, velha, no_tecnico])
    await db.commit()
    fin_id = fin.id
    auth_as(harry)

    itens = await _por_id(client)
    assert itens[str(fin.id)]["servicos_travados"] is True
    assert itens[str(velha.id)]["servicos_travados"] is False
    assert itens[str(no_tecnico.id)]["servicos_travados"] is False

    corpo = {"servicos": [{"nome": "Troca de película", "valor": 20}]}
    r = await client.patch(f"{ROTA}/{fin_id}", json=corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_finalizada"
    assert chamadas == []
    fin = await db.get(Devolution, fin_id, populate_existing=True)
    assert (fin.custo_manutencao, fin.peca_servicos) == (
        15.0,
        [{"nome": "Troca de película", "valor": 15.0}],
    )
    # O Técnico da peça finalizada segue editável (não mexe no valor).
    r = await client.patch(f"{ROTA}/{fin_id}", json={"tecnico": "Ozarias"})
    assert r.status_code == 200, r.text
    # A linha antiga finalizada e a peça ainda no técnico gravam como antes.
    assert (await client.patch(f"{ROTA}/{velha.id}", json=corpo)).status_code == 200
    assert (await client.patch(f"{ROTA}/{no_tecnico.id}", json=corpo)).status_code == 200
    assert chamadas == ["314102"]


async def test_lancamento_que_mudou_de_condicao_ou_sumiu_nao_grava(client, db, harry, auth_as):
    lanc = _lanc(pedido_bling="313900", sku="dg010.pi", condicao_produto="Novo")
    db.add(lanc)
    await db.commit()
    auth_as(harry)

    r = await client.patch(f"{ROTA}/{lanc.id}", json={"tecnico": None})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "fora_da_manutencao"
    r = await client.patch(f"{ROTA}/{uuid4()}", json={"tecnico": None})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "lancamento_nao_encontrado"
    await db.refresh(lanc)
    assert lanc.custo_manutencao is None


# ================================================================ migration 0601

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0601", _VERSOES / "0601_devolutions_servico.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'devolutions' AND column_name = 'servico'"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0601_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0601_devolutions_servico",
        "0600_celulares",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0601"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".devolutions (id int PRIMARY KEY, tecnico text)'))
    await db.execute(text(f"INSERT INTO \"{r}\".devolutions VALUES (1, 'Bogota')"))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        esperado = [("servico", "text", "YES", None)]
        assert await _coluna(db, r) == await _coluna(db, modelo) == esperado
        # nada retroativo: o lançamento que existe fica sem Serviço ("—")
        servico = (await db.execute(text(f'SELECT servico FROM "{r}".devolutions'))).scalar_one()
        assert servico is None
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, r) == []
        await _passo(db, mod, "upgrade")
        assert len(await _coluna(db, r)) == 1
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ================================================== conferência no ar 14/12: a trava do pedido


def _kit_em_manutencao(pedido_bling: str, mkt: str) -> list[Devolution]:
    """Um kit da janela nova (parte B) com duas peças em Manutenção, ainda sem serviço e sem
    chamado."""
    pecas = []
    for sku in ("dg060.pi", "a004.pi"):
        d = _lanc(pedido_bling=pedido_bling, pedido_marketplace=mkt, sku=sku, condicao_produto=None)
        d.conta = "atlas"
        d.peca_situacao_id = 84677
        d.peca_chegou = True
        d.peca_fabrica = False
        pecas.append(d)
    return pecas


async def test_duas_gravacoes_juntas_no_mesmo_pedido_abrem_um_chamado_so(
    client, db, harry, auth_as, monkeypatch, estoque, make_user
):
    """Conferência no ar 14/12 (C-835 #0): duas pessoas gravam ao mesmo tempo os serviços de duas
    peças do MESMO pedido, ainda sem chamado. O PATCH pega a trava do pedido (a do Salvar da
    janela) antes da linha: a segunda espera a primeira e acha o chamado dela. Um chamado só, com
    o valor das duas peças. O gancho da C é o de verdade, mais lento de propósito (sem a trava,
    as duas leriam "sem chamado" e abririam dois)."""
    import asyncio

    from app.models import Chamado, StoreInfo
    from app.services import chamados_cobranca as cc

    _cadastro_m838(monkeypatch)

    async def _tags(_s):
        return [".pi", ".ci", ".sp"]

    monkeypatch.setattr(cc.sku_tag_envio, "tags_de_envio", _tags)
    devagar = cc.cobrar_devolucao

    async def _cobrar_devagar(session, pecas, **kw):
        await asyncio.sleep(0.4)
        return await devagar(session, pecas, **kw)

    monkeypatch.setattr(cc, "cobrar_devolucao", _cobrar_devagar)
    dono = await make_user()
    db.add(StoreInfo(user_id=dono.id, platform="shopee", account_name="atlas"))
    a, b = _kit_em_manutencao("314300", "2612141TRAVA01")
    db.add_all([a, b])
    await db.commit()
    auth_as(harry)

    ra, rb = await asyncio.gather(
        client.patch(f"{ROTA}/{a.id}", json={"servicos": [{"nome": "Limpeza", "valor": 30}]}),
        client.patch(
            f"{ROTA}/{b.id}", json={"servicos": [{"nome": "Troca de película", "valor": 15}]}
        ),
    )

    assert (ra.status_code, rb.status_code) == (200, 200), (ra.text, rb.text)
    chamados = (
        await db.scalars(select(Chamado).where(Chamado.pedido_marketplace == "2612141TRAVA01"))
    ).all()
    assert len(chamados) == 1
    assert float(chamados[0].valor_cobrado) == 45.0
    # As duas respostas trazem o pedaço "chamado" da C: uma abriu, a outra refez o mesmo.
    ids = {ra.json()["chamado"]["chamado_id"], rb.json()["chamado"]["chamado_id"]}
    assert ids == {str(chamados[0].id)}


async def test_chamado_com_erro_no_patch_grava_e_a_resposta_traz_a_frase(
    client, db, harry, auth_as, monkeypatch, estoque, make_user
):
    """O gancho da C com erro no sistema (contrato §5): os serviços ficam gravados e a resposta
    traz o pedaço "chamado" com acao "erro" e a frase da C (a tela mostra em vermelho)."""
    from app.models import Chamado, StoreInfo
    from app.services import chamados_cobranca as cc

    _cadastro_m838(monkeypatch)

    async def _cai(*_a, **_k):
        raise RuntimeError("a regra caiu")

    monkeypatch.setattr(cc, "cobrar_devolucao", _cai)
    dono = await make_user()
    db.add(StoreInfo(user_id=dono.id, platform="shopee", account_name="atlas"))
    a, _b = _kit_em_manutencao("314301", "2612141ERRO01")
    db.add_all([a, _b])
    await db.commit()
    a_id = a.id
    auth_as(harry)

    r = await client.patch(f"{ROTA}/{a_id}", json={"servicos": [{"nome": "Limpeza", "valor": 30}]})

    assert r.status_code == 200, r.text
    assert r.json()["chamado"]["acao"] == "erro"
    assert r.json()["chamado"]["texto"] == cc.FALHOU
    db.expire_all()
    assert (await db.get(Devolution, a_id)).custo_manutencao == 30.0
    assert (
        await db.scalars(select(Chamado).where(Chamado.pedido_marketplace == "2612141ERRO01"))
    ).all() == []
