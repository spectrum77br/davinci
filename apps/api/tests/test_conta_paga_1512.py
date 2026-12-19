"""15/12/2026 (Eduardo): "em contas a pagar não está aparecendo o pix … depois que for feito o pix,
como é que damos baixa?" — Financeiro › Contas › Pagar mostra como pagar (o PIX ou a conta do banco
do cadastro) e o motivo escrito no reembolso, e ganha o botão Pago.

Só dados de teste (nomes, chaves e documentos falsos)."""

# ruff: noqa: S608  (schema de teste, nada de fora)

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import Alert, Base, BlingOrder, Company, Store, User, UserRole
from app.models.centro_custo import CentroCusto
from app.models.enums import Marketplace
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.reembolso import Reembolso
from app.services import erp_acesso, insumos_da_pagar
from tests import financeiro_categoria_apoio as cat_apoio

PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
REEMB = "/api/pedidos-venda/reembolsos"
PEDIDO = "261024E8WWBNPK"


def hoje():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


@pytest.fixture
async def eu(db, make_user, auth_as, monkeypatch):
    for modelo in (Reembolso, FinanceiroConta, FinanceiroAgente):
        await db.execute(delete(modelo))
    await db.commit()
    u = await make_user(role=UserRole.ADMIN, email="pago@davinci-test.com")
    u.name = "Eu Teste"
    await db.commit()
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


def _pix(nome="Cliente Exemplo", chave="cliente@exemplo.com", **mais):
    return FinanceiroAgente(
        papel="fornecedor", nome=nome, forma_pagamento="pix", chave_pix=chave, **mais
    )


async def _completa(db) -> dict:
    """M-1120: a conta a pagar só se paga com Empresa, Categoria e Centro de custo (o que falta
    tem o teste próprio: test_financeiro_contas_m1120.py). Aqui as contas a pagar nascem com os
    três."""
    empresa = (
        await db.execute(select(Company).where(Company.apelido == "completa-1512"))
    ).scalar_one_or_none() or Company(
        razao_social="EMPRESA COMPLETA 1512 LTDA", apelido="completa-1512"
    )
    categoria = (
        await db.execute(
            select(FinanceiroCategoria).where(FinanceiroCategoria.nome == "Completa 1512")
        )
    ).scalar_one_or_none() or FinanceiroCategoria(
        nome="Completa 1512", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    centro = (
        await db.execute(select(CentroCusto).where(CentroCusto.nome == "Centro completa 1512"))
    ).scalar_one_or_none() or CentroCusto(nome="Centro completa 1512")
    db.add_all([empresa, categoria, centro])
    await db.flush()
    return {"company_id": empresa.id, "categoria_id": categoria.id, "centro_custo_id": centro.id}


async def _completar(db, conta_id) -> None:
    """Preenche o que falta para pagar na conta (a de reembolso entra sem categoria)."""
    conta = await db.get(FinanceiroConta, conta_id, populate_existing=True)
    for campo, valor in (await _completa(db)).items():
        if getattr(conta, campo) is None:
            setattr(conta, campo, valor)
    await db.commit()


async def _conta(db, agente, **mais):
    completa = await _completa(db) if mais.get("tipo", "pagar") == "pagar" else {}
    c = FinanceiroConta(
        **{
            "tipo": "pagar",
            "agente_id": agente.id if agente else None,
            "vencimento": hoje(),
            "valor": Decimal("91.20"),
            **completa,
            **mais,
        }
    )
    db.add(c)
    await db.commit()
    return str(c.id)


async def _lista(client, rota=PAGAR):
    r = await client.get(rota)
    assert r.status_code == 200, r.text
    return {c["id"]: c for c in r.json()}


async def _reembolso_com_conta(client, db, obs="cliente devolveu o frete", completar=False):
    """Um reembolso do jeito que a equipe lança: com o motivo e o PIX, gerando a conta junto.
    `completar`: preenche o que falta para pagar (M-1120)."""
    # M-1107: a conta do reembolso leva a empresa da loja do pedido (sem loja, recusa).
    empresa = Company(razao_social="EMPRESA EXEMPLO M1107 LTDA", apelido="exemplo-m1107")
    db.add(empresa)
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace=Marketplace.SITE)
    db.add(loja)
    await db.flush()
    db.add_all(
        [
            CentroCusto(nome="Celular"),
            BlingOrder(
                bling_id=1,
                numero="313500",
                numeroloja=PEDIDO,
                data=datetime(2026, 12, 1, 15, tzinfo=UTC),
                item_codigo="dg010.pi",
                item_index=0,
                store_id=loja.id,
            ),
        ]
    )
    await db.commit()
    r = await client.post(
        REEMB,
        json={
            "pedido": PEDIDO,
            "situacao_id": 84677,
            "valor": "-50,00",
            "observacoes": obs,
            "conta": {
                "vencimento": hoje().isoformat(),
                "fornecedor_novo": "Cliente Exemplo",
                "pagamento": {
                    "tipo_pessoa": "PF",
                    "documento": "529.982.247-25",
                    "forma_pagamento": "pix",
                    "chave_pix": "cliente@exemplo.com",
                },
            },
        },
    )
    assert r.status_code == 201, r.text
    conta = (await db.execute(select(FinanceiroConta))).scalar_one()
    if completar:
        await _completar(db, conta.id)
    return str(conta.reembolso_id), str(conta.id)


# ------------------------------------------------------------------ o PIX e o motivo na lista


async def test_a_pagar_mostra_o_pix_ou_a_conta_do_banco(client, db, eu):
    pix = _pix(chave="52998224725", documento="52998224725")
    banco = FinanceiroAgente(
        papel="fornecedor",
        nome="Oficina",
        forma_pagamento="transferencia",
        banco="Banco X",
        agencia="0001",
        conta="12345-6",
    )
    sem = FinanceiroAgente(papel="fornecedor", nome="Sem dados")
    meio = FinanceiroAgente(papel="fornecedor", nome="Só a forma", forma_pagamento="pix")
    meia_conta = FinanceiroAgente(
        papel="fornecedor", nome="Meia conta", forma_pagamento="transferencia", banco="Banco X"
    )
    cliente = FinanceiroAgente(
        papel="cliente", nome="Loja", forma_pagamento="pix", chave_pix="loja@exemplo.com"
    )
    db.add_all([pix, banco, sem, meio, meia_conta, cliente])
    await db.commit()
    ids = {a.nome: await _conta(db, a) for a in (pix, banco, sem, meio, meia_conta)}
    solta = await _conta(db, None)
    receber = await _conta(db, cliente, tipo="receber")

    contas = await _lista(client)
    vazio = {"chave_pix": None, "banco": None, "agencia": None, "conta": None, "documento": None}
    assert contas[ids["Cliente Exemplo"]]["pagamento"] == {
        **vazio,
        "forma": "pix",
        "chave_pix": "52998224725",
        "documento": "52998224725",
    }
    assert contas[ids["Oficina"]]["pagamento"] == {
        **vazio,
        "forma": "transferencia",
        "banco": "Banco X",
        "agencia": "0001",
        "conta": "12345-6",
    }
    # Dado pela metade não paga ninguém: a tela mostra "—" e leva ao cadastro.
    for nome in ("Sem dados", "Só a forma", "Meia conta"):
        assert contas[ids[nome]]["pagamento"] is None, nome
    assert contas[solta]["pagamento"] is None
    # A Receber é dinheiro que entra: sem PIX e sem baixa.
    assert (await _lista(client, RECEBER))[receber]["pagamento"] is None


async def test_motivo_do_reembolso_aparece_e_segue_o_que_a_equipe_escreve(client, db, eu):
    reembolso, conta = await _reembolso_com_conta(client, db, "  cliente devolveu o frete ")
    c = (await _lista(client))[conta]
    assert c["motivo"] == "cliente devolveu o frete"
    assert c["pagamento"]["chave_pix"] == "cliente@exemplo.com"
    assert PEDIDO in c["observacao"]
    assert (c["pago_em"], c["pago_por"]) == (None, None)
    # Corrigido no reembolso, muda aqui; sem texto, some.
    r = await db.get(Reembolso, reembolso)
    r.observacoes = "   "
    await db.commit()
    assert (await _lista(client))[conta]["motivo"] is None


# ------------------------------------------------------------------------------ a baixa


async def test_pago_sai_da_bolinha_e_trava_a_conta(client, db, eu):
    agente = _pix()
    db.add(agente)
    await db.commit()
    id_ = await _conta(db, agente)
    outra = await _conta(db, agente)
    assert (await client.get("/api/financeiro/contas/vencendo-count")).json() == {"count": 2}

    ontem = hoje() - timedelta(days=1)
    r = await client.post(f"{PAGAR}/{id_}/pago", json={"pago_em": ontem.isoformat()})
    assert r.status_code == 200, r.text
    assert (r.json()["pago_em"], r.json()["pago_por"]) == (ontem.isoformat(), eu.name)
    assert r.json()["pagamento"]["chave_pix"] == "cliente@exemplo.com"
    assert (await client.get("/api/financeiro/contas/vencendo-count")).json() == {"count": 1}
    # Continua na lista: quem separa Em aberto e Pagas é a tela.
    assert (await _lista(client))[id_]["pago_em"] == ontem.isoformat()

    # De novo (o 2º clique, outra pessoa): recusa e não troca o dia.
    dia = ontem.strftime("%d/%m/%Y")
    r = await client.post(f"{PAGAR}/{id_}/pago", json={})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_paga")
    # A frase do Pago repetido não manda desfazer (apagaria a baixa certa).
    assert r.json()["detail"]["mensagem"] == (
        f"Esta conta já foi paga em {dia} por {eu.name}. Não pague de novo."
    )
    # Paga não se edita nem sai, nem pela lixeira de várias.
    r = await client.patch(f"{PAGAR}/{id_}", json={"valor": "1.00"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_paga")
    assert (await client.delete(f"{PAGAR}/{id_}")).status_code == 409
    r = (await client.post(f"{PAGAR}/excluir-varios", json={"ids": [id_, outra]})).json()
    assert r["excluidos"] == [outra]
    assert [x["id"] for x in r["recusados"]] == [id_]
    assert "desfaça o Pago" in r["recusados"][0]["motivo"]
    conta = await db.get(FinanceiroConta, id_, populate_existing=True)
    assert (conta.valor, conta.pago_em, conta.pago_por) == (Decimal("91.20"), ontem, eu.id)

    # Desfazer: volta para Em aberto, e aí edita e exclui como antes.
    r = await client.delete(f"{PAGAR}/{id_}/pago")
    assert (r.status_code, r.json()["pago_em"], r.json()["pago_por"]) == (200, None, None)
    r = await client.delete(f"{PAGAR}/{id_}/pago")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "nao_paga")
    assert (await client.get("/api/financeiro/contas/vencendo-count")).json() == {"count": 1}
    assert (await client.patch(f"{PAGAR}/{id_}", json={"valor": "1.00"})).status_code == 200
    assert (await client.delete(f"{PAGAR}/{id_}")).status_code == 204


async def test_a_conta_que_mudou_com_a_janela_aberta_nao_da_baixa(client, db, eu):
    agente = _pix()
    outro = _pix(nome="Outro", chave="outro@exemplo.com")
    db.add_all([agente, outro])
    await db.commit()
    id_ = await _conta(db, agente)

    async def visto():
        c = (await _lista(client))[id_]
        return {k: c[k] for k in ("valor", "agente_id", "pagamento")}

    async def paga(v):
        return await client.post(f"{PAGAR}/{id_}/pago", json={"visto": v})

    antes = await visto()
    # O valor, o Fornecedor e o PIX do cadastro: qualquer um que mude, recusa e não grava.
    for muda in (
        lambda: client.patch(f"{PAGAR}/{id_}", json={"valor": "191.20"}),
        lambda: client.patch(f"{PAGAR}/{id_}", json={"agente_id": str(outro.id)}),
    ):
        assert (await muda()).status_code == 200
        r = await paga(antes)
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "conta_mudou")
        antes = await visto()
    outro.chave_pix = "corrigido@exemplo.com"
    await db.commit()
    r = await paga(antes)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "conta_mudou")
    assert (await db.get(FinanceiroConta, id_, populate_existing=True)).pago_em is None

    # Só a Observação mudou: paga-se a mesma coisa.
    antes = await visto()
    assert antes["pagamento"]["chave_pix"] == "corrigido@exemplo.com"
    r = await client.patch(f"{PAGAR}/{id_}", json={"observacao": "outra"})
    assert r.status_code == 200
    assert (await paga(antes)).status_code == 200
    # Sem Fornecedor e sem valor também é um visto.
    id_ = await _conta(db, None, valor=None)
    assert (await paga({"valor": None, "agente_id": None, "pagamento": None})).status_code == 200


async def test_motivo_do_reembolso_so_na_pagar(client, db, eu):
    _, conta = await _reembolso_com_conta(client, db)
    assert (await _lista(client))[conta]["motivo"] == "cliente devolveu o frete"
    c = await db.get(FinanceiroConta, conta, populate_existing=True)
    c.tipo = "receber"
    await db.commit()
    assert (await _lista(client, RECEBER))[conta]["motivo"] is None


async def test_dia_do_pagamento(client, db, eu):
    id_ = await _conta(db, None)
    amanha = (hoje() + timedelta(days=1)).isoformat()
    for dia in (amanha, "1999-12-31", "2062-12-15"):
        r = await client.post(f"{PAGAR}/{id_}/pago", json={"pago_em": dia})
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "pago_em_invalido"), dia
    assert (await client.post(f"{PAGAR}/{id_}/pago", json={"valor": "1"})).status_code == 422
    # Sem o dia, hoje (no horário de Brasília, não no do servidor).
    r = await client.post(f"{PAGAR}/{id_}/pago", json={})
    assert r.json()["pago_em"] == hoje().isoformat()


async def test_so_a_pagar_e_so_o_administrador(client, db, eu, make_user, auth_as):
    receber = await _conta(db, None, tipo="receber")
    pagar = await _conta(db, None)
    assert (await client.post(f"{PAGAR}/{receber}/pago", json={})).status_code == 404
    assert (await client.post(f"{RECEBER}/{receber}/pago", json={})).status_code in (404, 405)
    assert (await client.post(f"{PAGAR}/{uuid4()}/pago", json={})).status_code == 404
    # O banco também recusa a baixa na conta a receber.
    with pytest.raises(IntegrityError, match="ck_financeiro_contas_pago_so_a_pagar"):
        await db.execute(
            text("UPDATE financeiro_contas SET pago_em = current_date WHERE id = :i"),
            {"i": receber},
        )
    await db.rollback()
    auth_as(await make_user(role=UserRole.USER, email="equipe@davinci-test.com"))
    assert (await client.post(f"{PAGAR}/{pagar}/pago", json={})).status_code == 403
    assert (await client.delete(f"{PAGAR}/{pagar}/pago")).status_code == 403
    assert (await db.get(FinanceiroConta, pagar, populate_existing=True)).pago_em is None


async def test_dois_cliques_juntos_dao_uma_baixa(client, db, eu):
    id_ = await _conta(db, None)
    dias = [hoje() - timedelta(days=n) for n in range(4)]
    rs = await asyncio.gather(
        *(client.post(f"{PAGAR}/{id_}/pago", json={"pago_em": d.isoformat()}) for d in dias)
    )
    assert sorted(r.status_code for r in rs) == [200, 409, 409, 409]
    venceu = next(r.json()["pago_em"] for r in rs if r.status_code == 200)
    conta = await db.get(FinanceiroConta, id_, populate_existing=True)
    assert conta.pago_em.isoformat() == venceu


async def test_quem_pagou_sai_do_sistema_e_a_baixa_fica(client, db, eu, make_user):
    outro = await make_user(role=UserRole.ADMIN, email="saiu@davinci-test.com")
    id_ = await _conta(db, None, pago_em=hoje(), pago_por=outro.id)
    assert (await _lista(client))[id_]["pago_por"] == outro.name
    await db.execute(delete(User).where(User.id == outro.id))
    await db.commit()
    c = (await _lista(client))[id_]
    assert (c["pago_em"], c["pago_por"]) == (hoje().isoformat(), None)


async def test_paga_nao_gera_aviso_de_vencimento_nem_vira_insumo(client, db, eu):
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    hero = FinanceiroAgente(papel="fornecedor", nome="hostinguer")
    db.add(hero)
    await db.commit()
    venc = datetime.now(UTC).date()
    paga = await _conta(db, hero, vencimento=venc, origem="fatura", pago_em=hoje(), pago_por=eu.id)
    aberta = await _conta(db, hero, vencimento=venc, origem="fatura")
    from app.worker import faturas_vencimento_scan

    await faturas_vencimento_scan({})
    chaves = (
        await db.scalars(select(Alert.dedupe_key).where(Alert.dedupe_key.like("fatura_venc:%")))
    ).all()
    assert list(chaves) == [f"fatura_venc:{aberta}:{venc.isoformat()}"]
    plano = await insumos_da_pagar.planejar(db)
    motivos = {str(x.conta_id): x.motivo for x in plano.linhas}
    assert motivos[paga] == "a conta já foi paga"
    assert motivos[aberta] != "a conta já foi paga"


async def test_historico_diz_quem_marcou_e_quem_desfez():
    from app.historico import nomes

    rota = "/api/financeiro/contas/pagar/{id_}/pago"
    assert nomes.ACOES[("POST", rota)].startswith("marcou uma conta a pagar como paga")
    assert nomes.ACOES[("DELETE", rota)].startswith("desfez o Pago de uma conta a pagar")
    assert nomes.nome_campo("pago_em", "financeiro_contas") == "Pago em"


# ------------------------------------------------------------------ o reembolso da conta paga


async def test_reembolso_pago_nao_paga_de_novo(client, db, eu):
    reembolso, conta = await _reembolso_com_conta(client, db, completar=True)

    async def linha():
        return next(i for i in (await client.get(REEMB)).json()["itens"] if i["id"] == reembolso)

    assert ((await linha())["estado"], (await linha())["contas"]) == ("pagar", "A pagar")
    await client.post(f"{PAGAR}/{conta}/pago", json={})
    i = await linha()
    dia = hoje().strftime("%d/%m/%Y")
    assert (i["estado"], i["contas"]) == ("pago", "Pago")
    assert i["contas_dica"] == f"cliente exemplo · pago em {dia} (não estorna)"
    assert i["valor"] is not None

    # Estornar a conta ou o reembolso, gerar outra conta e a lixeira: nada disso com a conta paga.
    r = await client.delete(f"{REEMB}/{reembolso}/conta")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_paga")
    assert "desfaça o Pago" in r.json()["detail"]["message"]
    assert (await client.delete(f"{REEMB}/{reembolso}")).status_code == 409
    agente = (await db.execute(select(FinanceiroAgente))).scalar_one()
    r = await client.post(
        f"{REEMB}/{reembolso}/conta",
        json={"vencimento": hoje().isoformat(), "agente_id": str(agente.id)},
    )
    assert (r.status_code, r.json()["detail"]["message"]) == (409, "Este reembolso já foi pago.")
    lote = (await client.post(f"{REEMB}/excluir-varios", json={"ids": [reembolso]})).json()
    assert lote["excluidos"] == []
    assert "Já foi pag" in lote["recusados"][0]["motivo"]
    assert (await db.scalar(select(func.count()).select_from(FinanceiroConta))) == 1

    # Desfeito o Pago, tudo volta a ser como antes.
    await client.delete(f"{PAGAR}/{conta}/pago")
    assert (await linha())["estado"] == "pagar"
    assert (await client.delete(f"{REEMB}/{reembolso}/conta")).status_code == 200
    assert (await linha())["estado"] == "gerar"


async def test_pago_e_estorno_ao_mesmo_tempo(client, db, eu):
    """Ou a conta é paga e fica, ou é estornada e não há o que pagar: nunca paga E gerar de novo."""
    for _ in range(4):
        for modelo in (Reembolso, FinanceiroConta, FinanceiroAgente, BlingOrder, CentroCusto):
            await db.execute(delete(modelo))
        await db.commit()
        db.expunge_all()
        reembolso, conta = await _reembolso_com_conta(client, db, completar=True)
        pago, estorno = await asyncio.gather(
            client.post(f"{PAGAR}/{conta}/pago", json={}),
            client.delete(f"{REEMB}/{reembolso}/conta"),
        )
        resta = await db.scalar(select(func.count()).select_from(FinanceiroConta))
        assert (pago.status_code, estorno.status_code, resta) in {(200, 409, 1), (404, 200, 0)}
        await db.commit()


# ------------------------------------------------------------------------------ a migration

_RAIZ = Path(__file__).resolve().parent.parent
ANTERIOR = "0655_amazon_agente_automatico"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0656", _RAIZ / "alembic/versions/0656_conta_paga.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome):
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _estrutura(db, schema):
    colunas = await db.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'financeiro_contas' AND column_name LIKE 'pago%' ORDER BY 1"
        ),
        {"s": schema},
    )
    travas = await db.execute(
        text(
            "SELECT c.conname, replace(pg_get_constraintdef(c.oid), :p, '') FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = :s"
            " AND c.conname LIKE '%financeiro_contas_pago%' ORDER BY 1"
        ),
        {"s": schema, "p": f"{schema}."},
    )
    return [tuple(x) for x in colunas], [tuple(x) for x in travas]


async def test_migration_0656_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0656_conta_paga", ANTERIOR)
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    modelo = Base.metadata.schema
    r = f"{modelo}_m0656"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY)'))
    await db.execute(
        text(f'CREATE TABLE "{r}".financeiro_contas (id int PRIMARY KEY, tipo text NOT NULL)')
    )
    await db.execute(
        text(f"INSERT INTO \"{r}\".financeiro_contas VALUES (1, 'pagar'), (2, 'receber')")
    )
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        nova = await _estrutura(db, r)
        assert nova == await _estrutura(db, modelo)
        assert [len(x) for x in nova] == [2, 2]
        # Nada retroativo: as contas que já existiam seguem em aberto.
        abertas = text(f'SELECT count(*) FROM "{r}".financeiro_contas WHERE pago_em IS NULL')
        assert await db.scalar(abertas) == 2
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, r) == ([], [])
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".financeiro_contas')) == 2
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
