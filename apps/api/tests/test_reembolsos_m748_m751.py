"""M-748 a M-751 (Prévia 142, Partes C a F): a tabela nova de reembolsos — a subaba Pedidos ›
Reembolsos (lista, + Incluir, lixeira), a migração das linhas antigas, a coluna Contas (Gerar
conta, Estornar) e a soma da coluna Reembolso. A migration 0615 roda de verdade (desce e sobe)."""

from __future__ import annotations

import asyncio
import importlib.util
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID as UUID_

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from sqlalchemy import func, select, text, update

from app.config import get_settings
from app.models import BlingOrder, Company, Devolution, Refund, Store, StoreInfo, UserRole
from app.models.centro_custo import CentroCusto
from app.models.enums import Marketplace
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.models.reembolso import Reembolso, ReembolsoTipo, ReembolsoVirada
from app.services import erp_acesso
from app.services import reembolsos as regras
from tests import financeiro_categoria_apoio as cat_apoio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic/versions/0615_reembolsos.py"
ROTA = "/api/pedidos-venda/reembolsos"
SOMA = "/api/pedidos-venda/reembolso"
CNPJ = "11.222.333/0001-81"


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP: abre o Pedidos inteiro."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


@pytest.fixture
async def base(db):
    """Os 5 tipos, dois centros de custo e três pedidos (um com dois centros, um sem produto)."""
    tipos = {n: ReembolsoTipo(nome=n) for n in regras.CLIENTE_DA_PLATAFORMA and ()}
    for nome in ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata"):
        tipos[nome] = ReembolsoTipo(nome=nome)
    centros = {n: CentroCusto(nome=n) for n in ("Celular", "Mala")}
    db.add_all([*tipos.values(), *centros.values()])
    db.add_all(
        [
            BlingOrder(
                bling_id=1,
                numero="313500",
                numeroloja="261024E8WWBNPK",
                data=datetime(2026, 12, 1, 15, tzinfo=UTC),
                item_codigo="dg010.pi",
                item_index=0,
            ),
            BlingOrder(
                bling_id=2,
                numero="313501",
                numeroloja="2000019926924118",
                item_codigo="dg020.pi",
                item_index=0,
            ),
            BlingOrder(
                bling_id=3,
                numero="313501",
                numeroloja="2000019926924118",
                item_codigo="b007.20",
                item_index=1,
            ),
            BlingOrder(bling_id=4, numero="313502", numeroloja="260808RXSGH0JK", item_index=0),
        ]
    )
    await db.flush()
    # M-1107: a conta do reembolso leva a empresa da loja do pedido (sem loja, recusa): os pedidos
    # ficam em lojas da mesma empresa, da plataforma que a conta antiga já dizia (313500 Shopee,
    # 313501 ML); o 313502 numa loja do Site.
    empresa = Company(razao_social="EMPRESA EXEMPLO M1107 LTDA", apelido="exemplo-m1107")
    db.add(empresa)
    await db.flush()
    lojas = {
        "313500": Store(company_id=empresa.id, marketplace=Marketplace.SHOPEE),
        "313501": Store(company_id=empresa.id, marketplace=Marketplace.ML),
        "313502": Store(company_id=empresa.id, marketplace=Marketplace.SITE),
    }
    db.add_all(lojas.values())
    await db.flush()
    for linha in (await db.execute(select(BlingOrder))).scalars():
        linha.store_id = lojas[linha.numero].id
    await db.commit()
    return {"tipos": tipos, "centros": centros, "empresa": empresa.id, "lojas": lojas}


def _corpo(base, pedido="261024E8WWBNPK", valor="-50,00", situacao=84677, **mais):
    # M-833: o corpo leva a Situação (84677 = Manutenção; None = "—"), não o tipo.
    return {"pedido": pedido, "situacao_id": situacao, "valor": valor, **mais}


CPF = "529.982.247-25"


def _conta(nome="Cliente Exemplo", documento=CPF, chave="cliente@exemplo.com", **mais):
    """15/12/2026, o formulário único: os dados da conta, digitados junto com o reembolso."""
    pagamento = {
        "tipo_pessoa": "PF",
        "documento": documento,
        "forma_pagamento": "pix",
        "chave_pix": chave,
    }
    return {
        "vencimento": regras.hoje().isoformat(),
        "fornecedor_novo": nome,
        "pagamento": {**pagamento, **mais},
    }


def _tipo(item):
    """M-833: o tipo antigo das linhas automáticas e migradas está no começo da Observação."""
    return item["observacoes"].split(" · ")[0] if item["observacoes"] else None


# ------------------------------------------------------------------ o que é puro


def test_o_valor_da_tela():
    assert regras.valor_da_tela("1.500,00") == Decimal("1500.00")
    assert regras.valor_da_tela(" -50,00 ") == Decimal("-50.00")
    assert regras.valor_da_tela("R$ 1.234.567,8") == Decimal("1234567.80")
    assert regras.valor_da_tela("70") == Decimal("70.00")
    for ruim in ("", None, "0", "0,00", "abc", "1,500.00", "12,345", "1.50,00", "--5", "5-"):
        with pytest.raises(HTTPException) as e:
            regras.valor_da_tela(ruim)
        assert e.value.detail["mensagem"] == "Valor inválido. Use o formato 1.500,00 ou -50,00."
    assert regras.brl(Decimal("1234.5")) == "1.234,50"
    assert regras.brl(-50) == "-50,00"
    assert regras.brl(1281.35) == "1.281,35"


def test_as_partes_da_linha_antiga():
    # Só Prejuízo → Valor = −Prejuízo; só Reembolso → Valor = Reembolso; os dois → duas linhas.
    assert regras.partes_do_antigo(130.0, 0) == [regras.Parte("prejuizo", Decimal("-130.00"), None)]
    assert regras.partes_do_antigo(None, -40.0) == [
        regras.Parte("reembolso", Decimal("-40.00"), None)
    ]
    assert regras.partes_do_antigo(1180.0, 1281.35) == [
        regras.Parte("prejuizo", Decimal("-1180.00"), "Prejuízo"),
        regras.Parte("reembolso", Decimal("1281.35"), "Reembolso da plataforma"),
    ]
    assert regras.partes_do_antigo(0, None) == [regras.Parte("vazio", None, None)]


def test_o_chamado_a_plataforma_e_a_chave():
    url = "https://www.mercadolivre.com.br/cases/detail/"
    assert regras.chamado_da_url(url + "412345678") == "412345678"
    assert regras.chamado_da_url(url + "Chamado - 55123") == "55123"
    assert regras.chamado_da_url(None) is None
    assert regras.chamado_da_url("sem chamado") is None
    assert regras.chave("Logistica") == regras.chave("Logística")
    assert regras.plataforma_de("ml", None, None) == "Mercado Livre"
    assert regras.plataforma_de(None, "TikTok", None) == "TikTok Shop"
    assert regras.plataforma_de(None, None, "Shopee ATV") == "Shopee"
    assert regras.plataforma_de(None, None, "ML Marquezini") == "Mercado Livre"
    assert regras.plataforma_de(None, None, "Temu 1") == "Temu"
    assert regras.plataforma_de(None, None, "Loja 205660518") is None
    # M-833: a conta leva a Situação; sem situação, "—".
    assert (
        regras.observacao_da_conta("Manutenção", "261024E8WWBNPK", "412")
        == "Reembolso Manutenção · pedido 261024E8WWBNPK · Chamado 412"
    )
    assert regras.observacao_da_conta(None, "X1", None) == "Reembolso — · pedido X1"


# ------------------------------------------------------------------ a migration 0615


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0615", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0615_na_corrente_com_uma_ponta_so():
    mod = _carregar()
    assert mod.revision == "0615_reembolsos"
    assert mod.down_revision == "0614_reembolso_tipos_pagamento_fornecedor"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    scripts = ScriptDirectory.from_config(cfg)
    pontas = scripts.get_heads()
    # Uma ponta só, e a 0615 na corrente dela (as migrations seguintes vêm por cima).
    assert len(pontas) == 1, pontas
    assert "0615_reembolsos" in {r.revision for r in scripts.walk_revisions("base", pontas[0])}


async def test_0615_desce_e_sobe(db):
    mod = _carregar()
    schema = get_settings().database_schema
    mod.SCHEMA = schema

    def _rodar(conn, funcao):
        with Operations.context(MigrationContext.configure(conn)):
            funcao()

    async def _passo(funcao) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, funcao)
        await db.commit()

    async def tabelas() -> set[str]:
        linhas = await db.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                " AND table_name IN ('reembolsos', 'reembolso_virada')"
            ),
            {"s": schema},
        )
        return {t for (t,) in linhas}

    async def tem_coluna() -> bool:
        return bool(
            await db.scalar(
                text(
                    "SELECT 1 FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'financeiro_contas' AND column_name = 'reembolso_id'"
                ),
                {"s": schema},
            )
        )

    await _passo(mod.downgrade)
    assert await tabelas() == set()
    assert not await tem_coluna()
    await _passo(mod.upgrade)
    assert await tabelas() == {"reembolsos", "reembolso_virada"}
    assert await tem_coluna()
    # A coluna que a 0634 (M-833) acrescenta depois na corrente: sem ela o modelo não grava.
    await db.execute(text(f'ALTER TABLE "{schema}".reembolsos ADD COLUMN situacao_id bigint'))
    # E o CHECK da origem como a 0636 (M-835) deixa: com "chamado" (as linhas que o chamado
    # reembolsado cria); sem ele, os testes da cobrança que rodam depois deste não gravam.
    await db.execute(
        text(f'ALTER TABLE "{schema}".reembolsos DROP CONSTRAINT ck_reembolsos_origem_valida')
    )
    await db.execute(
        text(
            f'ALTER TABLE "{schema}".reembolsos ADD CONSTRAINT ck_reembolsos_origem_valida'
            " CHECK (origem IN ('tela', 'migrado', 'manutencao', 'garantia', 'automatico',"
            " 'chamado'))"
        )
    )
    await db.commit()
    indices = {
        i
        for (i,) in await db.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = :s"), {"s": schema}
        )
    }
    assert {
        "uq_reembolsos_origem_ref",
        "uq_reembolsos_conta_id",
        "uq_reembolsos_lancamento_id",
        "uq_financeiro_contas_reembolso_id",
    } <= indices
    # A tabela que a migration cria aceita o que o modelo grava (e as travas valem).
    db.add(Reembolso(valor=Decimal("-10.00"), origem="tela"))
    await db.commit()
    with pytest.raises(Exception, match="ck_reembolsos_origem_valida"):
        await db.execute(text("INSERT INTO reembolsos (origem) VALUES ('outra')"))
    await db.rollback()
    await db.execute(text("INSERT INTO reembolso_virada (por) VALUES ('teste')"))
    await db.commit()
    with pytest.raises(Exception, match="reembolso_virada"):
        await db.execute(text("INSERT INTO reembolso_virada (id, por) VALUES (2, 'outra')"))
    await db.rollback()


# ------------------------------------------------------------------ a subaba: lista e + Incluir


async def test_incluir_e_a_lista(client, db, harry, base):
    r = await client.post(ROTA, json=_corpo(base, observacoes="  combinado no chat  "))
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["pedido"] == "261024E8WWBNPK"
    assert item["pedido_interno"] == "313500"
    assert (item["situacao_id"], item["situacao"]) == (84677, "Manutenção")
    assert "tipo" not in item and "tipo_id" not in item
    assert item["valor"] == -50.0
    assert item["centro"] == "Celular"  # o do produto do pedido (dg…)
    assert item["observacoes"] == "combinado no chat"
    assert item["data"] == regras.hoje().isoformat()
    # O incluído é NOVO: a coluna Contas mostra "Gerar conta".
    assert (item["antigo"], item["estado"], item["contas"]) == (False, "gerar", "Gerar conta")
    assert item["contas_dica"] == "Valor negativo: clique para gerar em Contas › Pagar"
    # Pelo número do sistema o pedido também é achado; positivo gera em Receber.
    r2 = await client.post(ROTA, json=_corpo(base, pedido="313500", valor="1.281,35"))
    assert r2.status_code == 201, r2.text
    assert r2.json()["pedido"] == "261024E8WWBNPK"
    assert r2.json()["contas_dica"] == "Valor positivo: clique para gerar em Contas › Receber"

    lista = (await client.get(ROTA)).json()
    assert [i["valor"] for i in lista["itens"]] == [1281.35, -50.0]  # a mais nova em cima
    assert "tipos" not in lista
    assert lista["situacoes"] == [
        {"id": 83953, "nome": "Entregue"},
        {"id": 84677, "nome": "Manutenção"},
        {"id": 83956, "nome": "Perdimento"},
        {"id": 83960, "nome": "Problemas"},
        {"id": 545902, "nome": "Resolvido"},
    ]
    assert lista["pode_editar"] is True
    # A linha nova não grava mais o tipo antigo.
    assert (await db.scalar(select(func.count()).where(Reembolso.tipo_id.is_not(None)))) == 0


async def test_incluir_recusa_o_que_esta_errado(client, db, harry, base):
    for ruim in ("0", "", "1,500.00", "abc"):
        r = await client.post(ROTA, json=_corpo(base, valor=ruim))
        assert r.status_code == 422, ruim
        assert r.json()["detail"]["mensagem"] == regras.VALOR_INVALIDO
    r = await client.post(ROTA, json=_corpo(base, pedido="NAOEXISTE"))
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "pedido_nao_encontrado")
    # M-833: sem a Situação no corpo (a aba antiga sem F5 manda só o tipo_id), recusa.
    for corpo in (
        {"pedido": "313500", "valor": "-5,00"},
        {"pedido": "313500", "valor": "-5,00", "tipo_id": str(base["tipos"]["Cliente"].id)},
    ):
        r = await client.post(ROTA, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "situacao_obrigatoria")
        # A aba aberta antes da M-833 (com o "Tipo") é quem não manda o campo: o F5 resolve.
        assert r.json()["detail"]["mensagem"] == (
            "Escolha a Situação do reembolso. "
            "Se a janela ainda pede o Tipo, aperte F5 para atualizar a tela."
        )
    # Fora das 5 (Em aberto, Cancelado, Aguardando Devolução, texto, sim/não), recusa.
    for ruim in (6, 12, 83957, "abc", True, 84677.5, "", [84677]):
        r = await client.post(ROTA, json=_corpo(base, situacao=ruim))
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "situacao_invalida"), ruim
        assert r.json()["detail"]["mensagem"] == regras.SITUACAO_INVALIDA
    assert (await db.scalar(select(func.count()).select_from(Reembolso))) == 0


async def test_a_situacao_do_incluir(client, db, harry, base):
    """M-833: as 5 situações e a "—" (null) entram; a conta gerada leva o nome dela."""
    for sid, nome in [*regras.SITUACOES_DO_REEMBOLSO.items(), (None, None)]:
        r = await client.post(ROTA, json=_corpo(base, situacao=sid))
        assert r.status_code == 201, r.text
        assert (r.json()["situacao_id"], r.json()["situacao"]) == (sid, nome)
    # O id como texto ("84677") também vale.
    r = await client.post(ROTA, json=_corpo(base, situacao="84677"))
    assert (r.status_code, r.json()["situacao_id"]) == (201, 84677)
    gravadas = (await db.execute(select(Reembolso.situacao_id, Reembolso.tipo_id))).all()
    assert sorted((s or 0) for s, _ in gravadas) == [0, 83953, 83956, 83960, 84677, 84677, 545902]
    assert all(t is None for _, t in gravadas)


async def test_o_centro_de_custo_do_pedido(client, db, harry, base):
    # Produtos de centros diferentes: a tela precisa escolher (a recusa traz as opções).
    r = await client.post(ROTA, json=_corpo(base, pedido="2000019926924118"))
    assert r.status_code == 422, r.text
    detalhe = r.json()["detail"]
    assert detalhe["code"] == "escolher_centro"
    assert [c["nome"] for c in detalhe["centros"]] == ["Celular", "Mala"]
    mala = str(base["centros"]["Mala"].id)
    r = await client.post(ROTA, json=_corpo(base, pedido="2000019926924118", centro_custo_id=mala))
    assert (r.status_code, r.json()["centro"]) == (201, "Mala")
    # O centro que não é de nenhum produto do pedido não entra.
    r = await client.post(ROTA, json=_corpo(base, centro_custo_id=mala))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "centro_invalido")
    # Pedido sem produto: sem centro ("—").
    r = await client.post(ROTA, json=_corpo(base, pedido="260808RXSGH0JK"))
    assert (r.status_code, r.json()["centro"]) == (201, None)
    # A janela do pedido traz os centros e os reembolsos dele, com a soma.
    j = (await client.get(ROTA + "/pedido", params={"numero": "2000019926924118"})).json()
    assert j["pedido"]["numero"] == "313501"
    assert [c["nome"] for c in j["centros"]] == ["Celular", "Mala"]
    assert (len(j["itens"]), j["soma"]) == (1, -50.0)
    # M-833: a janela também manda as Situações (e não os tipos); o item leva a dele.
    assert "tipos" not in j
    assert [x["nome"] for x in j["situacoes"]] == [
        "Entregue",
        "Manutenção",
        "Perdimento",
        "Problemas",
        "Resolvido",
    ]
    assert j["itens"][0]["situacao"] == "Manutenção"
    assert (await client.get(ROTA + "/pedido", params={"numero": "X"})).status_code == 404


async def test_quem_nao_tem_o_pedidos_com_o_reembolso_nao_entra(
    client, db, base, make_user, auth_as
):
    """Só o Pedidos dos grupos, só o Reembolso (sem abrir o Pedidos) ou administrador fora da lista
    do ERP: nada abre."""
    so_pedidos = await make_user(role=UserRole.USER, permissions={"erp_pedidos": {"view": True}})
    so_pedidos.stock_tags = ["pi"]
    so_reembolso = await make_user(
        role=UserRole.USER, permissions={"reembolso": {"view": True, "edit": True}}
    )
    await db.commit()
    for pessoa in (so_pedidos, so_reembolso):
        auth_as(pessoa)
        assert (await client.get(ROTA)).status_code == 403
        assert (await client.get(ROTA + "/pedido", params={"numero": "313500"})).status_code == 403
        assert (await client.post(ROTA, json=_corpo(base))).status_code == 403
        assert (await client.get(ROTA + "/fornecedores")).status_code == 403
    admin = await make_user(role=UserRole.ADMIN, email="outro@davinci-test.com")
    auth_as(admin)  # administrador que não está na lista do ERP
    assert (await client.get(ROTA)).status_code == 403


async def _equipe(db, make_user, *, equipe=101, editar=True):
    """Uma pessoa de equipe de venda como as de 11/12/2026: Pedidos dos grupos e Reembolso."""
    perms = {"erp_pedidos": {"view": True}, "reembolso": {"view": True, "edit": editar}}
    pessoa = await make_user(role=UserRole.USER, permissions=perms)
    pessoa.stock_tags = ["pi"]
    pessoa.sales_teams = [equipe]
    await db.commit()
    return pessoa


async def _lojas_das_equipes(db, dono):
    """313500 é de loja da equipe 101; 313501, da 102; 313502 fica sem loja."""
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name="vortan",
                bling_store_id="9101",
                sales_team=101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name="aguiar",
                bling_store_id="9102",
                sales_team=102,
            ),
        ]
    )
    for numero, loja in (("313500", "9101"), ("313501", "9102")):
        for linha in (
            await db.execute(select(BlingOrder).where(BlingOrder.numero == numero))
        ).scalars():
            linha.loja = loja
    await db.commit()


async def test_a_equipe_de_venda_ve_e_inclui_so_o_que_e_das_lojas_dela(
    client, db, harry, base, make_user, auth_as
):
    """11/12/2026 (Marco: "ativa pedidos pra eles ver o reembolso", "quem usa hoje"): quem tem o
    Pedidos dos grupos e o Reembolso lê e inclui pelo Pedidos, dentro da cerca da equipe; a conta,
    os fornecedores e a lixeira seguem só de quem abre o Pedidos inteiro."""
    await _lojas_das_equipes(db, harry)
    da_101 = (await client.post(ROTA, json=_corpo(base))).json()  # 313500, pelo administrador
    da_102 = (
        await client.post(ROTA, json=_corpo(base, pedido="2000019926924118", centro_custo_id=None))
    ).json()
    if "id" not in da_102:  # dois centros de custo: escolhe um
        centro = str(base["centros"]["Celular"].id)
        corpo = _corpo(base, pedido="2000019926924118", centro_custo_id=centro)
        da_102 = (await client.post(ROTA, json=corpo)).json()
    inteiro = (await client.get(ROTA)).json()
    assert {i["id"] for i in inteiro["itens"]} == {da_101["id"], da_102["id"]}
    assert (inteiro["pode_editar"], inteiro["pode_conta"]) == (True, True)

    pessoa = await _equipe(db, make_user)
    auth_as(pessoa)
    lista = (await client.get(ROTA)).json()
    assert [i["id"] for i in lista["itens"]] == [da_101["id"]], "só o da loja da equipe"
    assert (lista["pode_editar"], lista["pode_conta"]) == (True, False)
    assert lista["situacoes"][0] == {"id": 83953, "nome": "Entregue"}

    # A janela do pedido: o da equipe abre; o de outra equipe e o sem loja, não.
    janela = await client.get(ROTA + "/pedido", params={"numero": "261024E8WWBNPK"})
    assert janela.status_code == 200
    assert (janela.json()["pode_editar"], janela.json()["pode_conta"]) == (True, False)
    for de_fora in ("2000019926924118", "260808RXSGH0JK"):
        r = await client.get(ROTA + "/pedido", params={"numero": de_fora})
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "pedido_de_outra_equipe")
        corpo = _corpo(base, pedido=de_fora, observacoes="x", conta=_conta())
        r = await client.post(ROTA, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "pedido_de_outra_equipe")
    corpo = _corpo(base, pedido="nao-existe", observacoes="x", conta=_conta())
    assert (await client.post(ROTA, json=corpo)).status_code == 404
    assert await db.scalar(select(func.count()).select_from(FinanceiroAgente)) == 0

    # Estorna o novo ainda sem conta do pedido da equipe (o dela, com a conta, está no teste do
    # formulário único).
    assert (await client.delete(f"{ROTA}/{da_101['id']}")).status_code == 204
    assert (await client.get(ROTA)).json()["itens"] == []
    # A linha de outra equipe é "não encontrada".
    r = await client.delete(f"{ROTA}/{da_102['id']}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "nao_encontrado")
    assert await db.get(Reembolso, da_102["id"]) is not None

    # A conta, os fornecedores e a lixeira: só o Pedidos inteiro.
    conta = {"vencimento": "2026-12-20"}
    assert (await client.post(f"{ROTA}/{da_101['id']}/conta", json=conta)).status_code == 403
    assert (await client.delete(f"{ROTA}/{da_101['id']}/conta")).status_code == 403
    assert (await client.get(ROTA + "/fornecedores")).status_code == 403
    lote = await client.post(ROTA + "/excluir-varios", json={"ids": [da_102["id"]]})
    assert lote.status_code == 403
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0


async def test_a_equipe_le_a_soma_da_coluna_reembolso_so_do_que_ela_ve(
    client, db, harry, base, make_user, auth_as
):
    """14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também"): a coluna
    Reembolso da lista de Pedidos (POST /api/pedidos-venda/reembolso) também para a equipe de
    venda que lê a subaba Reembolsos, com a mesma cerca da subaba; sem o Reembolso "ver", não."""
    soma = "/api/pedidos-venda/reembolso"
    await _lojas_das_equipes(db, harry)
    assert (await client.post(ROTA, json=_corpo(base))).status_code == 201  # 313500, equipe 101
    da_102 = await client.post(
        ROTA, json=_corpo(base, pedido="2000019926924118", valor="-30,00", centro_custo_id=None)
    )
    if da_102.status_code != 201:  # dois centros de custo: escolhe um
        centro = str(base["centros"]["Celular"].id)
        corpo = _corpo(base, pedido="2000019926924118", valor="-30,00", centro_custo_id=centro)
        assert (await client.post(ROTA, json=corpo)).status_code == 201
    inteiro = (await client.post(soma, json={"numeros": None})).json()["pedidos"]
    assert {k: p["valor"] for k, p in inteiro.items()} == {"313500": -50.0, "313501": -30.0}

    auth_as(await _equipe(db, make_user, editar=False))  # o "ver" basta para ler
    for numeros in (None, ["313500", "313501", "2000019926924118", "261024E8WWBNPK"]):
        r = await client.post(soma, json={"numeros": numeros})
        assert r.status_code == 200, r.text
        assert {k: p["valor"] for k, p in r.json()["pedidos"].items()} == {"313500": -50.0}

    sem_reembolso = await make_user(role=UserRole.USER, permissions={"erp_pedidos": {"view": True}})
    sem_reembolso.stock_tags, sem_reembolso.sales_teams = ["pi"], [101]
    await db.commit()
    auth_as(sem_reembolso)
    r = await client.post(soma, json={"numeros": ["313500"]})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


async def test_a_equipe_so_com_o_ver_le_e_nao_inclui(client, db, harry, base, make_user, auth_as):
    await _lojas_das_equipes(db, harry)
    da_101 = (await client.post(ROTA, json=_corpo(base))).json()
    auth_as(await _equipe(db, make_user, editar=False))
    lista = (await client.get(ROTA)).json()
    assert [i["id"] for i in lista["itens"]] == [da_101["id"]]
    assert (lista["pode_editar"], lista["pode_conta"]) == (False, False)
    assert (await client.post(ROTA, json=_corpo(base))).status_code == 403
    assert (await client.delete(f"{ROTA}/{da_101['id']}")).status_code == 403


async def test_a_equipe_ve_a_linha_antiga_pela_conta_e_a_que_ela_lancou(
    client, db, harry, base, make_user, auth_as
):
    """A régua da tela antiga: sem pedido no espelho, vale a loja da linha (plataforma + conta) e
    quem lançou."""
    await _lojas_das_equipes(db, harry)
    pessoa = await _equipe(db, make_user)
    tipo = base["tipos"]["Cliente"].id
    db.add_all(
        [
            Reembolso(conta="Shopee Vortan", tipo_id=tipo, valor=Decimal("-5"), origem="migrado"),
            Reembolso(conta="ML Aguiar", tipo_id=tipo, valor=Decimal("-6"), origem="migrado"),
            Reembolso(
                conta="ML Aguiar",
                tipo_id=tipo,
                valor=Decimal("-7"),
                origem="migrado",
                created_by=pessoa.id,
            ),
        ]
    )
    await db.commit()
    auth_as(pessoa)
    valores = sorted(i["valor"] for i in (await client.get(ROTA)).json()["itens"])
    assert valores == [-7.0, -5.0]


# ------------------------------------------------------------------ a coluna Contas


async def test_gerar_conta_a_pagar_e_estornar(client, db, harry, base):
    id_ = (await client.post(ROTA, json=_corpo(base))).json()["id"]
    sem = FinanceiroAgente(papel="fornecedor", nome="Oficina do Zé")
    db.add(sem)
    await db.commit()
    lista = (await client.get(ROTA + "/fornecedores")).json()["fornecedores"]
    assert [(f["nome"], f["com_dados_de_pagamento"]) for f in lista] == [("Oficina do Zé", False)]
    assert "chave_pix" not in lista[0]

    venc = (regras.hoje() + timedelta(days=7)).isoformat()
    # Fornecedor sem dados de pagamento não gera.
    r = await client.post(
        f"{ROTA}/{id_}/conta", json={"vencimento": venc, "agente_id": str(sem.id)}
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "fornecedor_sem_dados")
    # Completando ali mesmo (grava em Cadastros › Financeiro › Fornecedor).
    pagamento = {
        "tipo_pessoa": "PJ",
        "documento": CNPJ,
        "forma_pagamento": "pix",
        "chave_pix": "oficina@exemplo.com",
    }
    r = await client.post(
        f"{ROTA}/{id_}/conta",
        json={"vencimento": venc, "agente_id": str(sem.id), "pagamento": pagamento},
    )
    assert r.status_code == 201, r.text
    j = r.json()
    dia = (regras.hoje() + timedelta(days=7)).strftime("%d/%m/%Y")
    assert j["aviso"] == f"R$ 50,00 em Contas › Pagar para Oficina do Zé, vencimento {dia}"
    assert (j["item"]["estado"], j["item"]["contas"]) == ("pagar", "A pagar")
    assert j["item"]["contas_dica"] == f"Oficina do Zé · vencimento {dia} · clique para estornar"
    conta = (await db.execute(select(FinanceiroConta))).scalar_one()
    assert (conta.tipo, conta.valor, conta.origem) == ("pagar", Decimal("50.00"), "reembolso")
    assert str(conta.reembolso_id) == id_
    assert conta.emissao == regras.hoje()
    assert conta.centro_custo_id == base["centros"]["Celular"].id
    assert conta.observacao == "Reembolso Manutenção · pedido 261024E8WWBNPK"
    await db.refresh(sem)
    assert (sem.documento, sem.forma_pagamento, sem.com_dados_de_pagamento) == (
        "11222333000181",
        "pix",
        True,
    )
    # Já tem conta: não gera outra, e não sai pela lixeira nem pelo Estornar da janela.
    r = await client.post(
        f"{ROTA}/{id_}/conta", json={"vencimento": venc, "agente_id": str(sem.id)}
    )
    assert r.status_code == 409
    lote = (await client.post(ROTA + "/excluir-varios", json={"ids": [id_]})).json()
    assert lote["excluidos"] == []
    assert lote["recusados"][0]["motivo"] == "Tem conta aberta: estorne a conta antes."
    assert (await client.delete(f"{ROTA}/{id_}")).status_code == 409

    r = await client.delete(f"{ROTA}/{id_}/conta")
    assert (r.status_code, r.json()["item"]["estado"]) == (200, "gerar")
    assert (await db.scalar(select(func.count()).select_from(FinanceiroConta))) == 0
    assert (await client.delete(f"{ROTA}/{id_}/conta")).status_code == 409  # nada a estornar


async def test_fornecedor_novo_e_conta_apagada_em_contas(client, db, harry, base):
    id_ = (await client.post(ROTA, json=_corpo(base, valor="-130,00"))).json()["id"]
    venc = regras.hoje().isoformat()
    corpo = {
        "vencimento": venc,
        "fornecedor_novo": "Técnico Novo",
        "pagamento": {
            "tipo_pessoa": "PJ",
            "documento": CNPJ,
            "forma_pagamento": "transferencia",
            "banco": "Banco X",
            "agencia": "0001",
            "conta": "12345-6",
        },
    }
    r = await client.post(f"{ROTA}/{id_}/conta", json=corpo)
    assert r.status_code == 201, r.text
    # M-985: o nome do fornecedor novo é gravado em minúsculas, e o aviso já diz assim.
    assert r.json()["aviso"].startswith("R$ 130,00 em Contas › Pagar para técnico novo, ")
    novo = (await db.execute(select(FinanceiroAgente))).scalar_one()
    # M-1099 (18/12/2026): o parceiro novo nasce sem papel (o papel virou só informação).
    assert (novo.papel, novo.nome, novo.banco) == (None, "técnico novo", "Banco X")
    # O mesmo nome com outro CNPJ não entra; a mesma pessoa, com os mesmos dados, é reaproveitada.
    outro = (await client.post(ROTA, json=_corpo(base))).json()["id"]
    outra_pessoa = {**corpo, "pagamento": {**corpo["pagamento"], "documento": "11444777000161"}}
    r = await client.post(f"{ROTA}/{outro}/conta", json=outra_pessoa)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "nome_repetido")
    assert (await client.post(f"{ROTA}/{outro}/conta", json=corpo)).status_code == 201
    assert await db.scalar(select(func.count()).select_from(FinanceiroAgente)) == 1
    # A conta excluída em Financeiro › Contas devolve o reembolso para "Gerar conta".
    await db.execute(text("DELETE FROM financeiro_contas"))
    await db.commit()
    itens = {i["id"]: i for i in (await client.get(ROTA)).json()["itens"]}
    assert itens[id_]["estado"] == "gerar"


async def test_m1107_empresa_da_loja_sem_categoria_e_origem(client, db, harry, base):
    """M-1107: a conta do reembolso sai pela porta única — a empresa da loja do pedido (lojas de
    empresas diferentes no mesmo pedido: vazia), o centro do reembolso e a origem = o reembolso.
    Estornar solta a origem: gera de novo. M-1121 (19/12/2026): SEM categoria (a de pagar e a de
    receber), mesmo com a linha antiga da Regra de lançamento ainda preenchida."""
    pagar = FinanceiroCategoria(
        nome="m1107 reembolso cliente", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    receber = FinanceiroCategoria(
        nome="m1107 vendas em marketplace", tipo_id=await cat_apoio.tipo_id(db, "receita")
    )
    outra = Company(razao_social="EMPRESA FALSA DOIS M1107 LTDA", apelido="m1107-dois")
    db.add_all([pagar, receber, outra])
    await db.flush()
    cat_p, cat_r, emp2 = pagar.id, receber.id, outra.id
    db.add(
        FinanceiroJuncao(
            chave="reembolsos",
            nome="Reembolsos",
            regra={},
            empresa_origem="loja_do_pedido",
            categoria_id=cat_p,
            categoria_receber_id=cat_r,
        )
    )
    # O 313501: um item numa loja de outra empresa.
    loja2 = Store(company_id=emp2, marketplace=Marketplace.ML)
    db.add(loja2)
    await db.flush()
    await db.execute(update(BlingOrder).where(BlingOrder.bling_id == 3).values(store_id=loja2.id))
    db.add(FinanceiroAgente(papel="cliente", nome="Shopee"))
    await db.commit()
    hoje = regras.hoje()
    venc = hoje.isoformat()

    async def conta_de(id_) -> FinanceiroConta:
        return (
            await db.execute(
                select(FinanceiroConta)
                .where(FinanceiroConta.reembolso_id == UUID_(id_))
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    try:
        id1 = (await client.post(ROTA, json=_corpo(base, valor="-50,00"))).json()["id"]
        novo = {
            "vencimento": venc,
            "fornecedor_novo": "Oficina M1107",
            "pagamento": {
                "tipo_pessoa": "PJ",
                "documento": CNPJ,
                "forma_pagamento": "pix",
                "chave_pix": "oficina@exemplo.com",
            },
        }
        r = await client.post(f"{ROTA}/{id1}/conta", json=novo)
        assert r.status_code == 201, r.text
        c1 = await conta_de(id1)
        assert (c1.company_id, c1.categoria_id, c1.centro_custo_id) == (
            base["empresa"],
            None,
            base["centros"]["Celular"].id,
        )
        assert (c1.emissao, c1.competencia, c1.origem, str(c1.origem_id)) == (
            hoje,
            hoje.replace(day=1),
            "reembolso",
            id1,
        )
        oficina = await db.scalar(
            select(FinanceiroAgente.id).where(FinanceiroAgente.nome == "oficina m1107")
        )
        # Estornar solta a origem: gera de novo (outra conta, o mesmo reembolso).
        assert (await client.delete(f"{ROTA}/{id1}/conta")).status_code == 200
        r = await client.post(
            f"{ROTA}/{id1}/conta", json={"vencimento": venc, "agente_id": str(oficina)}
        )
        assert r.status_code == 201, r.text
        assert (await conta_de(id1)).id != c1.id

        # Duas empresas no mesmo pedido: a empresa fica vazia (sem recusa).
        mala = str(base["centros"]["Mala"].id)
        corpo = _corpo(base, pedido="2000019926924118", valor="-20,00", centro_custo_id=mala)
        r = await client.post(ROTA, json=corpo)
        assert r.status_code == 201, r.text
        id2 = r.json()["id"]
        r = await client.post(
            f"{ROTA}/{id2}/conta", json={"vencimento": venc, "agente_id": str(oficina)}
        )
        assert r.status_code == 201, r.text
        c2 = await conta_de(id2)
        assert (c2.company_id, c2.categoria_id, c2.centro_custo_id) == (
            None,
            None,
            base["centros"]["Mala"].id,
        )

        # A receber: também sem categoria (M-1121).
        positivo = Reembolso(
            valor=Decimal("30.00"),
            plataforma="Shopee",
            origem="tela",
            pedido="261024E8WWBNPK",
            pedido_interno="313500",
        )
        db.add(positivo)
        await db.commit()
        id3 = str(positivo.id)
        r = await client.post(f"{ROTA}/{id3}/conta", json={"vencimento": venc})
        assert r.status_code == 201, r.text
        c3 = await conta_de(id3)
        assert (c3.tipo, c3.company_id, c3.categoria_id, str(c3.origem_id)) == (
            "receber",
            base["empresa"],
            None,
            id3,
        )
    finally:
        await db.rollback()
        await db.execute(text("DELETE FROM financeiro_juncoes"))
        await db.execute(text("UPDATE reembolsos SET conta_id = NULL"))
        await db.execute(text("DELETE FROM financeiro_contas"))
        await db.execute(
            text("DELETE FROM financeiro_categorias WHERE id IN (:a, :b)"), {"a": cat_p, "b": cat_r}
        )
        await db.commit()


async def test_gerar_conta_a_receber_com_a_plataforma(client, db, harry, base):
    db.add(FinanceiroAgente(papel="cliente", nome="Shopee", origem="carga_m747"))
    db.add_all(
        [
            # M-1107: a conta leva a empresa da loja do pedido do sistema (313500, loja Shopee).
            Reembolso(
                valor=Decimal("1281.35"),
                plataforma="Shopee",
                origem="tela",
                pedido="A1",
                pedido_interno="313500",
            ),
            Reembolso(valor=Decimal("10.00"), plataforma=None, origem="tela", pedido="A2"),
            Reembolso(valor=Decimal("10.00"), plataforma="Temu", origem="tela", pedido="A3"),
        ]
    )
    await db.commit()
    ids = {i["pedido"]: i["id"] for i in (await client.get(ROTA)).json()["itens"]}
    venc = regras.hoje().isoformat()
    r = await client.post(f"{ROTA}/{ids['A1']}/conta", json={"vencimento": venc})
    assert r.status_code == 201, r.text
    assert r.json()["item"]["estado"] == "receber"
    assert r.json()["aviso"].startswith("R$ 1.281,35 em Contas › Receber para Shopee, vencimento")
    conta = (await db.execute(select(FinanceiroConta))).scalar_one()
    assert (conta.tipo, conta.valor) == ("receber", Decimal("1281.35"))
    assert (conta.company_id, conta.origem, conta.origem_id) == (
        base["empresa"],
        "reembolso",
        conta.reembolso_id,
    )
    # Sem pedido do sistema: não dá para saber a empresa.
    sem_pedido = Reembolso(valor=Decimal("5.00"), plataforma="Shopee", origem="tela", pedido="A4")
    db.add(sem_pedido)
    await db.commit()
    r = await client.post(f"{ROTA}/{sem_pedido.id}/conta", json={"vencimento": venc})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_loja")
    assert r.json()["detail"]["message"] == regras.MSG_SEM_LOJA
    for sem in ("A2", "A3"):
        r = await client.post(f"{ROTA}/{ids[sem]}/conta", json={"vencimento": venc})
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_plataforma")


# ------------------------------------------------------------------ a migração e a virada


def _antigo(**campos):
    padrao = {
        "conta": "Shopee ATV",
        "pedido_bling": "313500",
        "pedido_marketplace": "261024E8WWBNPK",
    }
    return Refund(**{**padrao, **campos})


async def _migrar(db) -> regras.Contagem:
    antigos = (await db.execute(select(Refund).order_by(Refund.created_at))).scalars().all()
    n = await regras.espelhar_antigos(db, antigos, migracao=True)
    n += await regras.espelhar_lancamentos(db, migracao=True)
    await db.commit()
    return n


async def test_a_migracao_das_linhas_antigas(client, db, harry, base):
    url = "https://www.mercadolivre.com.br/cases/detail/412345678"
    db.add_all(
        [
            _antigo(tipo="Logistica", prejuizo=100.0, reembolso=0, chamado_url=url, conferido=True),
            _antigo(tipo="Manutenção", prejuizo=0, reembolso=-30.0, observacao="troca de tela"),
            _antigo(
                tipo="Extraviado",
                prejuizo=1180.0,
                reembolso=1281.35,
                pedido_bling="313502",
                pedido_marketplace="260808RXSGH0JK",
                conferido=True,
            ),
            # Pedido interno: sem o número do marketplace, o Pedido fica vazio.
            _antigo(tipo=None, pedido_bling="287000", pedido_marketplace=None, conta="Sem loja"),
            _antigo(tipo="Cliente", reembolso=-50.0, pedido_marketplace=None, conferido=False),
        ]
    )
    await db.commit()

    n = await _migrar(db)
    assert (n.criadas, n.mudadas, n.tiradas) == (6, 0, 0)  # 5 antigas → 6 (uma tinha os dois)
    # De novo: nada repete.
    n = await _migrar(db)
    assert (n.criadas, n.mudadas, n.tiradas) == (0, 0, 0)

    itens = (await client.get(ROTA)).json()["itens"]
    assert len(itens) == 6
    assert all(i["antigo"] for i in itens)
    # M-833: sem Situação ("—") e sem tipo_id; o tipo vai para o começo da Observação.
    assert all(i["situacao_id"] is None and i["situacao"] is None for i in itens)
    assert (await db.scalar(select(func.count()).where(Reembolso.tipo_id.is_not(None)))) == 0
    por = {(_tipo(i), i["valor"]): i for i in itens}
    logistica = por[("Logística", -100.0)]  # "Logistica" vira "Logística"
    assert (logistica["contas"], logistica["estado"]) == ("Finalizado", "finalizado")
    assert (logistica["chamado"], logistica["pedido"]) == ("412345678", "261024E8WWBNPK")
    assert logistica["centro"] == "Celular"
    assert logistica["plataforma"] == "Shopee"
    manut = por[("Manutenção", -30.0)]
    assert (manut["contas"], manut["contas_dica"]) == ("—", "Reembolso antigo: não gera conta")
    assert manut["observacoes"] == "Manutenção · troca de tela"
    assert logistica["observacoes"] == "Logística"
    # A linha com os dois valores vira duas, com o rótulo de cada uma.
    assert por[("Extraviado", -1180.0)]["observacoes"] == "Extraviado · Prejuízo"
    assert por[("Extraviado", 1281.35)]["observacoes"] == "Extraviado · Reembolso da plataforma"
    assert por[("Extraviado", 1281.35)]["contas"] == "Finalizado"
    vazio = por[(None, None)]
    assert (vazio["pedido"], vazio["pedido_interno"]) == (None, "287000")
    assert (vazio["contas"], vazio["contas_dica"]) == ("—", "Sem valor: não gera conta")
    # Sem o número do marketplace na linha antiga, vem o do pedido.
    assert por[("Cliente", -50.0)]["pedido"] == "261024E8WWBNPK"
    # A antiga nunca gera conta nem estorna; a lixeira tira o "—" e recusa o Finalizado.
    r = await client.post(
        f"{ROTA}/{manut['id']}/conta", json={"vencimento": regras.hoje().isoformat()}
    )
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        409,
        "Reembolso antigo: não gera conta.",
    )
    assert (await client.delete(f"{ROTA}/{manut['id']}")).status_code == 409
    lote = (
        await client.post(
            ROTA + "/excluir-varios", json={"ids": [manut["id"], logistica["id"], vazio["id"]]}
        )
    ).json()
    assert sorted(lote["excluidos"]) == sorted([manut["id"], vazio["id"]])
    assert lote["recusados"][0]["motivo"] == "Já foi paga ou recebida: não pode ser excluída."
    # A excluída não volta na próxima migração (fica guardada e escondida).
    n = await _migrar(db)
    assert n.criadas == 0
    assert len((await client.get(ROTA)).json()["itens"]) == 4
    # A soma do pedido (M-751): -1.180,00 + 1.281,35 = 101,35.
    soma = (await client.post(SOMA, json={"numeros": ["260808RXSGH0JK"]})).json()["pedidos"]
    assert soma == {
        "313502": {
            "valor": 101.35,
            "n": 2,
            "pedido_bling": "313502",
            "pedido_marketplace": "260808RXSGH0JK",
        }
    }


async def test_depois_da_virada_o_automatico_entra_como_novo(client, db, harry, base):
    velho = _antigo(tipo="Logistica", prejuizo=20.0)
    db.add(velho)
    await db.commit()
    await _migrar(db)
    db.add(ReembolsoVirada(id=1, por="teste"))
    await db.commit()

    novo = _antigo(tipo="Extraviado", prejuizo=300.0)
    gemeo = _antigo(
        tipo="Manutenção", prejuizo=0, reembolso=-70.0
    )  # o custo é a linha do lançamento
    garantia = _antigo(tipo="Manutenção", prejuizo=45.0, motivo="Garantia US-26-0006")
    db.add_all([novo, gemeo, garantia])
    # A linha antiga que ganhou o reembolso da plataforma depois da virada: a parte nova é NOVA.
    velho.reembolso = 20.0
    await db.commit()

    itens = (await client.get(ROTA)).json()["itens"]  # a leitura traz o que nasceu
    por = {(_tipo(i), i["valor"]): i for i in itens}
    assert set(por) == {
        ("Logística", -20.0),
        ("Logística", 20.0),
        ("Extraviado", -300.0),
        ("Manutenção", -45.0),
    }
    assert por[("Logística", -20.0)]["antigo"] is True
    assert (por[("Logística", 20.0)]["antigo"], por[("Logística", 20.0)]["contas"]) == (
        False,
        "Gerar conta",
    )
    assert por[("Extraviado", -300.0)]["contas"] == "Gerar conta"
    assert por[("Manutenção", -45.0)]["observacoes"] == "Manutenção · Garantia US-26-0006"
    assert por[("Extraviado", -300.0)]["observacoes"] == "Extraviado"
    assert all(i["situacao_id"] is None for i in itens)

    # O valor que muda na antiga muda aqui; com conta aberta, fica como está.
    novo.prejuizo = 310.0
    garantia.prejuizo = 60.0
    db.add(
        FinanceiroAgente(
            papel="fornecedor",
            nome="F",
            tipo_pessoa="PJ",
            documento="11222333000181",
            forma_pagamento="pix",
            chave_pix="f@exemplo.com",
        )
    )
    await db.commit()
    forn = (await db.execute(select(FinanceiroAgente))).scalar_one()
    r = await client.post(
        f"{ROTA}/{por[('Manutenção', -45.0)]['id']}/conta",
        json={"vencimento": regras.hoje().isoformat(), "agente_id": str(forn.id)},
    )
    assert r.status_code == 201, r.text
    await regras.em_dia(db, forcar=True)
    valores = sorted(i["valor"] for i in (await client.get(ROTA)).json()["itens"])
    assert valores == [-310.0, -45.0, -20.0, 20.0]
    # A antiga apagada (a devolução desfeita) leva a linha daqui, menos a que tem conta.
    await db.delete(novo)
    await db.delete(garantia)
    await db.commit()
    await regras.em_dia(db, forcar=True)
    valores = sorted(i["valor"] for i in (await client.get(ROTA)).json()["itens"])
    assert valores == [-45.0, -20.0, 20.0]


async def test_o_custo_da_manutencao_e_a_linha_do_lancamento(client, db, harry, base):
    lanc = Devolution(
        pedido_bling="313500",
        pedido_marketplace="261024E8WWBNPK",
        conta="Shopee ATV",
        sku="dg010.pi",
        condicao_produto="Manutenção",
        custo_manutencao=100.0,
    )
    db.add(lanc)
    # O custo que já estava na tela antiga (a linha gêmea): na migração não repete.
    db.add(_antigo(tipo="Manutenção", prejuizo=0, reembolso=-100.0))
    await db.commit()
    # Antes da virada, a coluna mostra o custo do lançamento, já como débito.
    soma = (await client.post(SOMA, json={"numeros": ["313500"]})).json()["pedidos"]
    assert (soma["313500"]["valor"], soma["313500"]["n"]) == (-100.0, 1)

    n = await _migrar(db)
    assert (n.criadas, n.ligadas) == (1, 1)
    db.add(ReembolsoVirada(id=1, por="teste"))
    await db.commit()
    soma = (await client.post(SOMA, json={"numeros": ["313500"]})).json()["pedidos"]
    assert (soma["313500"]["valor"], soma["313500"]["n"]) == (-100.0, 1)

    # Lançamento novo depois da virada: linha NOVA, sem Situação (M-833) e Observação
    # "Manutenção", Valor = −custo.
    outro = Devolution(
        pedido_bling="313501",
        conta="ML Marquezini",
        sku="b007.20",
        condicao_produto="Manutenção",
        custo_manutencao=30.0,
    )
    db.add(outro)
    await db.commit()
    await regras.custo_gravado(db, outro)
    await db.commit()
    itens = {i["pedido_interno"]: i for i in (await client.get(ROTA)).json()["itens"]}
    nova = itens["313501"]
    assert (nova["situacao"], nova["valor"], nova["contas"]) == (None, -30.0, "Gerar conta")
    assert (nova["observacoes"], nova["centro"], nova["pedido"]) == (
        "Manutenção",
        "Mala",
        "2000019926924118",
    )
    assert nova["plataforma"] == "Mercado Livre"
    # Mudar o custo muda a MESMA linha.
    outro.custo_manutencao = 45.5
    await regras.custo_gravado(db, outro)
    await db.commit()
    itens = [i for i in (await client.get(ROTA)).json()["itens"] if i["pedido_interno"] == "313501"]
    assert [(i["id"], i["valor"]) for i in itens] == [(nova["id"], -45.5)]
    # Com conta aberta, o custo não muda: "estorne a conta antes".
    db.add(
        FinanceiroAgente(
            papel="fornecedor",
            nome="F",
            tipo_pessoa="PJ",
            documento="11222333000181",
            forma_pagamento="pix",
            chave_pix="f@exemplo.com",
        )
    )
    await db.commit()
    forn = (await db.execute(select(FinanceiroAgente))).scalar_one()
    r = await client.post(
        f"{ROTA}/{nova['id']}/conta",
        json={"vencimento": date(2027, 1, 10).isoformat(), "agente_id": str(forn.id)},
    )
    assert r.status_code == 201, r.text
    outro.custo_manutencao = 60.0
    with pytest.raises(HTTPException) as e:
        await regras.custo_gravado(db, outro)
    assert (e.value.status_code, e.value.detail["mensagem"]) == (409, regras.TEM_CONTA)
    outro.custo_manutencao = 45.5  # a tela que recebe a recusa não grava o custo
    await db.commit()
    # Estornada a conta, o custo apagado tira a linha.
    assert (await client.delete(f"{ROTA}/{nova['id']}/conta")).status_code == 200
    outro.custo_manutencao = None
    await regras.custo_gravado(db, outro)
    await db.commit()
    itens = [i for i in (await client.get(ROTA)).json()["itens"] if i["pedido_interno"] == "313501"]
    assert itens == []


async def test_o_estornar_da_janela_apaga_so_o_novo_sem_conta(client, db, harry, base):
    id_ = (await client.post(ROTA, json=_corpo(base, valor="-100,00"))).json()["id"]
    await client.post(ROTA, json=_corpo(base, valor="-30,00"))
    j = (await client.get(ROTA + "/pedido", params={"numero": "313500"})).json()
    assert (len(j["itens"]), j["soma"]) == (2, -130.0)  # o exemplo da prévia: -100,00 + -30,00
    assert (await client.delete(f"{ROTA}/{id_}")).status_code == 204
    j = (await client.get(ROTA + "/pedido", params={"numero": "261024E8WWBNPK"})).json()
    assert (len(j["itens"]), j["soma"]) == (1, -30.0)
    assert (await client.delete(f"{ROTA}/{id_}")).status_code == 404
    soma = (await client.post(SOMA, json={"numeros": ["261024E8WWBNPK", "313501"]})).json()
    assert soma["pedidos"]["313500"]["valor"] == -30.0
    assert "313501" not in soma["pedidos"]


# ─────────────────────── o script da migração (scripts/reembolsos_migrar.py)


@pytest.mark.asyncio
async def test_o_script_da_migracao_conta_grava_e_desfaz(client, db, harry, base, capsys):
    from scripts import reembolsos_migrar as script

    db.add_all(
        [
            _antigo(tipo="Logistica", prejuizo=20.0, reembolso=20.0, conferido=True),
            _antigo(tipo="Cliente", prejuizo=15.0),
            _antigo(tipo="Extraviado"),
        ]
    )
    await db.commit()

    # O que o script mostra são só contagens (nenhum pedido, nenhuma conta, nenhum nome).
    await script._migrar(db)
    saida = capsys.readouterr().out
    assert "Linhas antigas → novas: 4 a criar, 0 a mudar, 0 a tirar" in saida
    assert "Tabela antiga: 3 linhas" in saida
    assert "Tabela nova (migradas): 4 linhas" in saida
    assert "linhas antigas que viraram duas: 1" in saida
    assert 'Contas "Finalizado": 2' in saida
    assert 'Contas "—" (antiga não finalizada): 1 (1 a pagar, 0 a receber)' in saida
    assert 'Contas "—" (sem valor): 1' in saida
    assert "marquezini" not in saida and "2000" not in saida
    db.add(ReembolsoVirada(id=1, por=script.QUEM))
    await db.commit()

    # Rodar de novo não repete nada.
    await script._migrar(db)
    assert "Linhas antigas → novas: 0 a criar, 0 a mudar, 0 a tirar" in capsys.readouterr().out
    await db.commit()

    # Um reembolso novo, incluído na tela depois da virada, fica quando a migração é desfeita.
    novo = await client.post(ROTA, json=_corpo(base, valor="-5,00"))
    assert novo.status_code == 201, novo.text
    await script._desfazer(db)
    await db.commit()
    saida = capsys.readouterr().out
    assert "Desfazer: 4 linhas migradas sairiam; 1 novas ficam; a virada sai" in saida
    assert await regras.virada(db) is None
    restam = (await db.execute(select(Reembolso))).scalars().all()
    assert [(r.origem, float(r.valor)) for r in restam] == [("tela", -5.0)]
    # A tabela antiga não mudou.
    assert (await db.execute(select(func.count()).select_from(Refund))).scalar_one() == 3


async def test_m838_o_lancamento_da_manutencao_nao_cria_mais_linha(client, db, harry, base):
    """M-838 item B: o espelho dos lançamentos da Manutenção parou. Gravar o custo na Manutenção
    não cria, não muda e não apaga linha aqui (a linha nasce do chamado reembolsado, M-835); as
    linhas que a M-749 já criou ficam como estão."""
    db.add(ReembolsoVirada(id=1, por="teste"))
    velho = Devolution(
        pedido_bling="313510",
        conta="Shopee ATV",
        sku="dg010.pi",
        condicao_produto="Manutenção",
        custo_manutencao=30.0,
    )
    db.add(velho)
    await db.commit()
    await regras.custo_gravado(db, velho)  # a linha que a M-749 criou antes da M-838
    await db.commit()
    db.add(
        Devolution(
            pedido_bling="313511",
            conta="Shopee ATV",
            sku="dg011.pi",
            condicao_produto="Manutenção",
            custo_manutencao=80.0,
        )
    )
    velho.custo_manutencao = 99.0
    await db.commit()
    antes = sorted(
        (i["pedido_interno"], i["valor"]) for i in (await client.get(ROTA)).json()["itens"]
    )

    await regras.em_dia(db, forcar=True)

    depois = sorted(
        (i["pedido_interno"], i["valor"]) for i in (await client.get(ROTA)).json()["itens"]
    )
    assert depois == antes
    assert ("313510", -30.0) in depois and "313511" not in [p for p, _v in depois]


# ─────────────────────── 15/12/2026: o formulário único (o reembolso e a conta juntos)


async def _contagens(db) -> tuple[int, int, int]:
    """(reembolsos, contas, parceiros) GRAVADOS: o `db` do teste é outra sessão, só vê o que o
    pedido confirmou (commit). M-1099 (18/12/2026): o parceiro novo nasce sem papel, conta todos."""
    fornecedores = select(func.count()).select_from(FinanceiroAgente)
    return (
        await db.scalar(select(func.count()).select_from(Reembolso)),
        await db.scalar(select(func.count()).select_from(FinanceiroConta)),
        await db.scalar(fornecedores),
    )


async def _cadastro(db) -> tuple:
    """(nome, documento, forma, chave PIX) do único parceiro, lidos do banco (M-1099: sem papel)."""
    colunas = (
        FinanceiroAgente.nome,
        FinanceiroAgente.documento,
        FinanceiroAgente.forma_pagamento,
        FinanceiroAgente.chave_pix,
    )
    q = select(*colunas)
    return tuple((await db.execute(q)).one())


async def test_a_equipe_inclui_o_reembolso_ja_com_a_conta_a_pagar(
    client, db, harry, base, make_user, auth_as
):
    """Eduardo, 15/12/2026: "coloque em uma tabela pro pessoal só, porque hoje eles não estão
    colocando as informações necessárias para ir para os contas a pagar"."""
    await _lojas_das_equipes(db, harry)
    pessoa = await _equipe(db, make_user)
    auth_as(pessoa)
    corpo = _corpo(base, situacao=None, observacoes=" veio quebrado ", conta=_conta())
    r = await client.post(ROTA, json=corpo)
    assert r.status_code == 201, r.text
    j = r.json()
    dia = regras.hoje().strftime("%d/%m/%Y")
    assert j["aviso"] == (
        f"Reembolso incluído: R$ 50,00 em Contas › Pagar para cliente exemplo, vencimento {dia}"
    )
    assert (j["estado"], j["contas"], j["valor"]) == ("pagar", "A pagar", -50.0)
    assert j["observacoes"] == "veio quebrado"
    # O CPF e a chave PIX não voltam para a tela.
    assert "52998224725" not in r.text and "cliente@exemplo.com" not in r.text
    conta = (await db.execute(select(FinanceiroConta))).scalar_one()
    assert (conta.tipo, conta.valor, conta.origem) == ("pagar", Decimal("50.00"), "reembolso")
    assert (str(conta.reembolso_id), conta.created_by) == (j["id"], pessoa.id)
    agente = await db.get(FinanceiroAgente, conta.agente_id)
    assert (agente.papel, agente.nome, agente.tipo_pessoa) == (
        None,  # M-1099: o parceiro novo nasce sem papel
        "cliente exemplo",
        "PF",
    )
    assert (agente.documento, agente.chave_pix) == ("52998224725", "cliente@exemplo.com")
    # Com a conta aberta, quem corrige é o administrador.
    assert (await client.delete(f"{ROTA}/{j['id']}")).status_code == 409
    assert (await client.delete(f"{ROTA}/{j['id']}/conta")).status_code == 403


async def test_a_recusa_da_conta_nao_deixa_o_reembolso_gravado(
    client, db, harry, base, make_user, auth_as
):
    await _lojas_das_equipes(db, harry)
    auth_as(await _equipe(db, make_user))
    sem_chave = _conta(chave=" ")
    sem_documento = _conta(documento=None)
    for conta, codigo in (
        (_conta(documento="529.982.247-26"), "cpf_invalido"),
        (sem_chave, "fornecedor_sem_dados"),
        (sem_documento, "fornecedor_sem_dados"),
        (_conta(nome=" "), "fornecedor_obrigatorio"),
        (_conta(forma_pagamento="transferencia", banco="X"), "fornecedor_sem_dados"),
    ):
        r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=conta))
        assert (r.status_code, r.json()["detail"]["code"]) == (422, codigo)
        assert await _contagens(db) == (0, 0, 0)
    r = await client.post(ROTA, json=_corpo(base, observacoes="  ", conta=_conta()))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "observacao_obrigatoria")
    sem_vencimento = {**_conta(), "vencimento": None}
    r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=sem_vencimento))
    assert r.status_code == 422
    assert await _contagens(db) == (0, 0, 0)


async def test_o_cpf_do_cliente_do_pedido_ja_vem_para_quem_inclui(
    client, db, harry, base, make_user, auth_as
):
    """Eduardo, 15/12/2026: "deixa para colocar o nome, e o cpf já vem automático". Só para quem
    pode incluir, e só um CPF/CNPJ que vale; o nome não vai (é o de quem recebe a entrega)."""
    await _lojas_das_equipes(db, harry)

    async def por(numero, *documentos):
        linhas = await db.execute(
            select(BlingOrder).where(BlingOrder.numero == numero).order_by(BlingOrder.item_index)
        )
        for linha, documento in zip(linhas.scalars(), documentos, strict=True):
            linha.nome_destinatario = "Nome Da Entrega"
            linha.documento_destinatario = documento
        await db.commit()

    async def documento(numero):
        r = await client.get(f"{ROTA}/pedido", params={"numero": numero})
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "private, no-store", "o CPF não fica no navegador"
        assert "Nome Da Entrega" not in r.text, "o nome é de quem recebe a entrega: não vai"
        return r.json()["pedido"]["documento_do_cliente"]

    assert await documento("313500") is None
    await por("313500", CPF)
    certo = "52998224725"
    assert await documento("313500") == certo
    for ruim in ("529.982.247-26", "***.982.247-**", "111.111.111-11", "", None):
        await por("313500", ruim)
        assert await documento("313500") is None, ruim
    # A linha do 2º item completa a do 1º; o CNPJ também vale.
    await por("313501", None, "11.222.333/0001-81")
    assert await documento("313501") == "11222333000181"

    await por("313500", CPF)
    pessoa = await _equipe(db, make_user)
    auth_as(pessoa)
    assert await documento("313500") == certo
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": False}}
    await db.commit()
    assert await documento("313500") is None, "o grupo desligou a coluna Cliente de Pedidos"
    r = await client.get(f"{ROTA}/pedido", params={"numero": "313501"})
    assert r.status_code == 403 and "11222333000181" not in r.text
    auth_as(await _equipe(db, make_user, editar=False))
    assert await documento("313500") is None, "quem só vê não recebe o CPF"

    # O número do sistema repetido em outra compra (a de antes nem tinha o documento): nada, em vez
    # do CPF do cliente da outra.
    auth_as(harry)
    assert await documento("313500") == certo
    primeira = await db.scalar(select(BlingOrder).where(BlingOrder.numero == "313500"))
    copia = {
        c.name: getattr(primeira, c.key)
        for c in BlingOrder.__table__.columns
        if c.name not in ("id", "bling_id", "numeroloja", "documento_destinatario")
        and c.computed is None
    }
    db.add(BlingOrder(**copia, bling_id=primeira.bling_id + 900000, numeroloja="COMPRA-ANTIGA"))
    await db.commit()
    assert await documento("313500") is None
    assert await documento("COMPRA-ANTIGA") is None


async def test_quem_nao_abre_o_pedidos_inteiro_so_inclui_com_a_conta_e_digitando(
    client, db, harry, base, make_user, auth_as
):
    """A aba aberta antes (sem F5) manda sem a `conta`: recusa com o F5. Quem não tem equipe de
    vendas não tem cerca, mas segue a mesma regra. A lista do cadastro é do administrador."""
    await _lojas_das_equipes(db, harry)
    forn = FinanceiroAgente(
        papel="fornecedor",
        nome="Oficina",
        tipo_pessoa="PJ",
        documento="11222333000181",
        forma_pagamento="pix",
        chave_pix="o@exemplo.com",
    )
    db.add(forn)
    await db.commit()
    da_lista = {"vencimento": regras.hoje().isoformat(), "agente_id": str(forn.id)}
    sem_equipe = await _equipe(db, make_user)
    sem_equipe.sales_teams = []
    await db.commit()
    for pessoa in (await _equipe(db, make_user), sem_equipe):
        auth_as(pessoa)
        r = await client.post(ROTA, json=_corpo(base, observacoes="x"))
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "conta_obrigatoria")
        assert "F5" in r.json()["detail"]["mensagem"]
        r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=da_lista))
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "fornecedor_so_digitado")
    assert await _contagens(db) == (0, 0, 1)
    # O administrador escolhe da lista; a aba antiga dele ainda inclui sem a conta.
    auth_as(harry)
    r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=da_lista))
    assert (r.status_code, r.json()["conta_de"]) == (201, "Oficina")
    assert (await client.post(ROTA, json=_corpo(base))).json()["estado"] == "gerar"


async def test_a_mesma_pessoa_pela_segunda_vez_reaproveita_o_cadastro(
    client, db, harry, base, make_user, auth_as
):
    await _lojas_das_equipes(db, harry)
    auth_as(await _equipe(db, make_user))
    uma = _conta(chave="(11) 90000-0000")
    assert (
        await client.post(ROTA, json=_corpo(base, observacoes="1ª", conta=uma))
    ).status_code == 201
    # O CPF sem pontos, o telefone com +55 e o nome escrito de outro jeito: a mesma pessoa.
    outra_vez = _conta(nome="cliente  exemplo da silva", documento="52998224725")
    outra_vez["pagamento"]["chave_pix"] = "+55 11 900000000"
    r = await client.post(ROTA, json=_corpo(base, observacoes="2ª", conta=outra_vez))
    assert (r.status_code, r.json()["conta_de"]) == (201, "cliente exemplo")
    assert await _contagens(db) == (2, 2, 1)
    gravado = ("cliente exemplo", "52998224725", "pix", "(11) 90000-0000")
    assert await _cadastro(db) == gravado

    # Outra chave: recusa, nada muda e o que está gravado não aparece na resposta.
    r = await client.post(
        ROTA, json=_corpo(base, observacoes="3ª", conta=_conta(chave="outra@exemplo.com"))
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "dados_diferentes")
    assert "90000" not in r.text and "Cliente Exemplo" not in r.text
    # O mesmo nome com outro CPF: pede para conferir (dois clientes com o mesmo nome).
    homonimo = _conta(nome="CLIENTE EXEMPLO", documento="111.444.777-35")
    r = await client.post(ROTA, json=_corpo(base, observacoes="4ª", conta=homonimo))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "nome_repetido")
    assert await _contagens(db) == (2, 2, 1)
    assert await _cadastro(db) == gravado


@pytest.mark.parametrize(
    "gravado",
    [{}, {"forma_pagamento": "transferencia", "banco": "Banco X", "agencia": "1234"}],
    ids=["sem_nada", "pela_metade"],
)
async def test_digitar_o_cnpj_nao_grava_a_chave_no_fornecedor_que_ja_existe(
    client, db, harry, base, gravado
):
    """O CNPJ de um fornecedor é público: digitar o dele com outra chave PIX não pode virar o
    cadastro (as contas abertas dele passariam a apontar para essa chave). Quem completa é o
    administrador, escolhendo o fornecedor na lista."""
    quem = FinanceiroAgente(
        papel="fornecedor",
        nome="Fábrica Exemplo",
        tipo_pessoa="PF",
        documento="52998224725",
        **gravado,
    )
    db.add(quem)
    await db.commit()
    antes = await _cadastro(db)
    r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=_conta("Maria")))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "dados_diferentes")
    # Quem tem a lista de fornecedores fica sabendo qual escolher; a equipe, não (o teste de cima).
    assert "Fábrica Exemplo" in r.json()["detail"]["mensagem"]
    assert (await _cadastro(db), await _contagens(db)) == (antes, (0, 0, 1))

    # Pela lista, o administrador completa; a 2ª janela, aberta antes, não troca a chave por cima.
    def pela_lista(chave):
        conta = _conta(chave=chave)
        del conta["fornecedor_novo"]
        return _corpo(base, observacoes="x", conta={**conta, "agente_id": str(quem.id)})

    assert (await client.post(ROTA, json=pela_lista("certa@exemplo.com"))).status_code == 201
    r = await client.post(ROTA, json=pela_lista("outra@exemplo.com"))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "dados_diferentes")
    assert (await _cadastro(db))[2:] == ("pix", "certa@exemplo.com")
    # Nem o CPF / CNPJ: a mesma chave com outro documento também é recusada.
    outro_doc = pela_lista("certa@exemplo.com")
    outro_doc["conta"]["pagamento"]["documento"] = "111.444.777-35"
    r = await client.post(ROTA, json=outro_doc)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "dados_diferentes")
    assert (await _cadastro(db))[1] == "52998224725"


async def test_o_mesmo_envio_repetido_nao_lanca_a_conta_duas_vezes(client, db, harry, base):
    """A resposta se perdeu no caminho e a pessoa clicou de novo: a mesma chave devolve o que já
    foi gravado. A mesma chave com outros dados é recusada; outra chave é outro reembolso."""
    corpo = _corpo(base, observacoes="x", conta=_conta())

    def envia(chave, **muda):
        return client.post(ROTA, json={**corpo, **muda}, headers={"Idempotency-Key": chave})

    um, dois = await envia("envio-0001"), await envia("envio-0001")
    assert (um.status_code, dois.status_code) == (201, 201)
    assert (um.json()["id"], um.json()["aviso"]) == (dois.json()["id"], dois.json()["aviso"])
    assert await _contagens(db) == (1, 1, 1)
    r = await envia("envio-0001", valor="-51,00")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "idempotency_conflito")
    juntos = await asyncio.gather(*(envia("envio-0002") for _ in range(4)))
    assert {r.status_code for r in juntos} == {201}
    assert len({r.json()["id"] for r in juntos}) == 1
    assert await _contagens(db) == (2, 2, 1)
    # A recusa não gasta a chave: corrigido o que faltava, o envio entra.
    assert (await envia("envio-0003", observacoes=" ")).status_code == 422
    assert (await envia("envio-0003")).status_code == 201
    assert await _contagens(db) == (3, 3, 1)
    # A conta estornada entre os dois envios: o reembolso continua lá e não entra outro.
    um = (await envia("envio-0003")).json()
    assert (await client.delete(f"{ROTA}/{um['id']}/conta")).status_code == 200
    r = await envia("envio-0003")
    assert (r.status_code, r.json()["id"], r.json()["estado"]) == (201, um["id"], "gerar")
    assert "estornada" in r.json()["aviso"]
    assert await _contagens(db) == (3, 2, 1)
    # O que entra sem conta a receber também não se repete.
    entra = {"valor": "25,00", "conta": {"vencimento": regras.hoje().isoformat()}}
    pares = [(await envia("envio-0004", **entra)).json()["id"] for _ in range(2)]
    assert pares[0] == pares[1]
    assert await _contagens(db) == (4, 2, 1)


async def test_o_envio_repetido_nao_vira_outro_evento_no_historico(
    client, db, make_user, base, monkeypatch
):
    from tests.test_historico import _eventos, _logar

    # Com o login de verdade: é ele que diz ao Histórico quem é a pessoa.
    eu = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({eu.email}))
    _logar(client, eu)
    corpo = _corpo(base, observacoes="x", conta=_conta())
    for _ in range(2):
        r = await client.post(ROTA, json=corpo, headers={"Idempotency-Key": "envio-0001"})
        assert r.status_code == 201, r.text
    [evento] = await _eventos(db)
    assert (evento.acao, evento.corpo) == (
        "incluiu um reembolso (Pedidos › Reembolsos)",
        None,
    )


@pytest.mark.parametrize("dia", ["0026-12-15", "2206-12-15"])
async def test_o_vencimento_com_o_ano_errado_e_recusado(client, db, harry, base, dia):
    """Digitar 15/12/26 no campo de data vira o ano 26."""
    conta = {**_conta(), "vencimento": dia}
    r = await client.post(ROTA, json=_corpo(base, observacoes="x", conta=conta))
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        422,
        "Confira o vencimento: o ano não parece certo.",
    )
    assert await _contagens(db) == (0, 0, 0)


def test_o_cpf_e_a_chave_do_cliente_nao_ficam_no_historico_nem_no_sentry():
    from app.historico.nomes import SEM_CORPO
    from app.services.sentry import _sem_query_com_segredo

    for url in (ROTA, f"{ROTA}/123/conta"):
        evento = {"request": {"url": f"http://x{url}", "data": {"conta": {"pagamento": "1"}}}}
        assert "data" not in _sem_query_com_segredo(evento)["request"], url

    assert SEM_CORPO.search(ROTA)
    assert SEM_CORPO.search(f"{ROTA}/6d4422ee-0005-457f-beed-3e07b3c2a102/conta")
    assert not SEM_CORPO.search(f"{ROTA}/excluir-varios")


async def test_o_positivo_vai_para_receber_ou_entra_sem_conta(client, db, harry, base):
    """Entrando dinheiro, quem paga é a plataforma: só o vencimento. Sem um Cliente da plataforma
    no cadastro, o reembolso entra sem conta e a resposta diz."""
    so_vencimento = {"vencimento": regras.hoje().isoformat()}
    corpo = _corpo(base, valor="1.281,35", observacoes="a plataforma devolveu", conta=so_vencimento)
    janela = (await client.get(ROTA + "/pedido", params={"numero": "313500"})).json()
    assert janela["pedido"]["recebe_de"] is None
    r = await client.post(ROTA, json=corpo)
    assert (r.status_code, r.json()["estado"]) == (201, "gerar")
    assert r.json()["aviso"].startswith("Reembolso incluído sem conta a receber")
    assert await _contagens(db) == (1, 0, 0)

    plataforma = "Shopee"
    empresa = Company(razao_social="EXEMPLO LTDA", apelido="Exemplo")
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id, marketplace=Marketplace.SHOPEE, apelido_override="Shopee Vortan"
    )
    db.add(loja)
    await db.flush()
    for linha in (
        await db.execute(select(BlingOrder).where(BlingOrder.numero == "313500"))
    ).scalars():
        linha.store_id = loja.id
    db.add(FinanceiroAgente(papel="cliente", nome=plataforma))
    await db.commit()
    janela = (await client.get(ROTA + "/pedido", params={"numero": "313500"})).json()
    assert janela["pedido"]["recebe_de"] == plataforma
    r = await client.post(ROTA, json=corpo)
    assert (r.status_code, r.json()["estado"], r.json()["conta_de"]) == (
        201,
        "receber",
        plataforma,
    )
    # Negativo só com o vencimento: falta quem recebe.
    r = await client.post(ROTA, json={**corpo, "valor": "-10,00"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "fornecedor_obrigatorio")


def test_o_mesmo_pagamento_escrito_de_outro_jeito():
    def banco(nome, agencia, conta):
        return {
            "forma_pagamento": "transferencia",
            "banco": nome,
            "agencia": agencia,
            "conta": conta,
        }

    def pix(chave):
        return {"forma_pagamento": "pix", "chave_pix": chave}

    for gravado, digitado, igual in (
        (pix("Fulano@Exemplo.com"), pix(" fulano@exemplo.com "), True),
        (pix("529.982.247-25"), pix("52998224725"), True),
        (pix("+5511900000000"), pix("(11) 90000-0000"), True),
        (pix("fulano@exemplo.com"), pix("fulana@exemplo.com"), False),
        (pix("fulano@exemplo.com"), banco("BB", "1", "2"), False),
        (pix("+5511900000000"), pix("55 11 90000-0000"), True),
        (pix("55299822472"), pix("299822472"), False),
        (pix("ana.lima@exemplo.com"), pix("analima@exemplo.com"), False),
        (banco("Banco do Brasil", "1234", "012345-6"), banco("BB", "1234", "123456"), True),
        (banco("BB", "1234", "12345-6"), banco("BB", "1235", "12345-6"), False),
        # A agência 0001 é a de todos os bancos digitais: o nome do banco também conta.
        (banco("Inter", "0001", "12345-6"), banco("Banco ÍNTER", "1", "12345-6"), True),
        (banco("Inter", "0001", "12345-6"), banco("Nubank", "0001", "12345-6"), False),
        (banco("Inter", "0001-9", "12345-6"), banco("C6 Bank", "0001-9", "12345-6"), False),
        (banco("Inter", "0001-9", "12345-6"), banco("Inter", "0001", "12345-6"), True),
        (banco("Nu Pagamentos S.A.", "0001", "12345-6"), banco("Nubank", "1", "123456"), True),
        (banco("PagSeguro", "0001", "12345-6"), banco("PagBank", "0001", "12345-6"), True),
        (banco("Mercado Pago", "0001", "12345-6"), banco("PagBank", "0001", "12345-6"), False),
        (banco("Nu Pagamentos", "0001", "12345-6"), banco("PagBank", "0001", "12345-6"), False),
        (banco("BB", "1234-5", "12345-6"), banco("Banco do Brasil", "1234", "12345-6"), True),
        (banco("BB", "1234-5", "12345-6"), banco("Banco do Brasil", "12345", "12345-6"), True),
    ):
        agente = FinanceiroAgente(papel="fornecedor", nome="X", **gravado)
        assert regras.mesmo_pagamento(agente, digitado) is igual, (gravado, digitado)
