"""M-1120 (Prévia 204, 19/12/2026): Financeiro › Contas › Pagar — a conta sem Empresa, Categoria
ou Centro de custo não pode ser paga.

Pedido do dono: "Se o contas a pagar chegar no financeiro sem centro de custo e sem categoria, o
sistema barra o pagamento até acusar a inserção desses itens." Trava:
- a conferência numa função só (services/financeiro_contas.conferir_obrigatorios), sempre na ordem
  empresa, categoria e centro de custo, com cada uma das 7 combinações do que falta;
- o Pago direto na rota (sem a tela) recusa com 422 falta_obrigatorio, depois do "já paga" e com a
  conta travada; preenchida, paga; desfazer o Pago não muda;
- a conta continua ENTRANDO sem eles (a de reembolso e a de lote entram sem categoria; o editar
  salva sem eles);
- o Incluir à mão da Pagar pede o Centro de custo (centro_obrigatorio); a prévia não recusa; a
  Receber segue como era;
- o filtro da lista pela categoria continua na Pagar.

Só dados de teste (nomes, chaves e documentos falsos)."""

import itertools
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.models import BlingOrder, Company, ImportLote, Store, UserRole
from app.models.centro_custo import CentroCusto
from app.models.enums import Marketplace
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.reembolso import Reembolso
from app.services import erp_acesso, financeiro_lancar
from app.services import financeiro_contas as regras
from tests import financeiro_categoria_apoio as cat_apoio

PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
REEMB = "/api/pedidos-venda/reembolsos"
PEDIDO = "261219M1120TESTE"
CAMPOS = ("company_id", "categoria_id", "centro_custo_id")

# As 7 combinações do que falta (True = falta), com a frase de cada uma.
FRASES = {
    (True, False, False): "empresa",
    (False, True, False): "categoria",
    (False, False, True): "centro de custo",
    (True, True, False): "empresa e categoria",
    (True, False, True): "empresa e centro de custo",
    (False, True, True): "categoria e centro de custo",
    (True, True, True): "empresa, categoria e centro de custo",
}


def hoje() -> date:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


@pytest.fixture
async def cena(db, make_user, auth_as, monkeypatch):
    for modelo in (Reembolso, FinanceiroConta, FinanceiroAgente):
        await db.execute(delete(modelo))
    await db.execute(
        delete(FinanceiroCategoria).where(FinanceiroCategoria.nome.like("Teste M1120%"))
    )
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN, email="m1120@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({eu.email}))
    auth_as(eu)
    parceiro = FinanceiroAgente(
        papel="fornecedor", nome="parceiro m1120", forma_pagamento="pix", chave_pix="pix@teste"
    )
    empresa = Company(razao_social="EMPRESA TESTE M1120 LTDA", apelido=f"m1120-{uuid4().hex[:6]}")
    despesa = FinanceiroCategoria(
        nome="Teste M1120 despesa", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    receita = FinanceiroCategoria(
        nome="Teste M1120 receita", tipo_id=await cat_apoio.tipo_id(db, "receita")
    )
    centro = CentroCusto(nome=f"Centro M1120 {uuid4().hex[:6]}")
    db.add_all([parceiro, empresa, despesa, receita, centro])
    await db.commit()
    return {
        "eu": eu,
        "parceiro": parceiro.id,
        "company_id": empresa.id,
        "categoria_id": despesa.id,
        "receita": receita.id,
        "centro_custo_id": centro.id,
    }


async def _conta(db, cena, faltam=(False, False, False), **mais) -> str:
    """Uma conta a pagar com o que NÃO falta preenchido (como as junções e as contas de antes)."""
    campos = {c: (None if f else cena[c]) for c, f in zip(CAMPOS, faltam, strict=True)}
    conta = FinanceiroConta(
        tipo="pagar",
        agente_id=cena["parceiro"],
        vencimento=hoje(),
        valor=Decimal("10.00"),
        **{**campos, **mais},
    )
    db.add(conta)
    await db.commit()
    return str(conta.id)


async def _relida(db, id_) -> FinanceiroConta:
    return await db.get(FinanceiroConta, id_, populate_existing=True)


# ------------------------------------------------------------------ a conferência (uma função só)


def test_conferir_obrigatorios_cada_combinacao_na_ordem():
    assert regras.OBRIGATORIOS_PARA_PAGAR == (
        ("company_id", "empresa"),
        ("categoria_id", "categoria"),
        ("centro_custo_id", "centro de custo"),
    )
    for faltam in itertools.product((False, True), repeat=3):
        conta = FinanceiroConta(
            tipo="pagar",
            **{c: (None if f else uuid4()) for c, f in zip(CAMPOS, faltam, strict=True)},
        )
        if not any(faltam):
            assert regras.faltam_para_pagar(conta) == []
            regras.conferir_obrigatorios(conta)  # nada faltando: passa
            continue
        with pytest.raises(HTTPException) as e:
            regras.conferir_obrigatorios(conta)
        assert e.value.status_code == 422
        assert e.value.detail == {
            "code": "falta_obrigatorio",
            "mensagem": f"Para pagar, preencha: {FRASES[faltam]}.",
        }, faltam


# ------------------------------------------------------------------------------ o Pago na rota


async def test_pago_direto_na_rota_recusa_cada_combinacao(client, db, cena):
    """Sem a tela (a rota chamada direto): recusa, não grava, e a conta continua em aberto."""
    for faltam, frase in FRASES.items():
        id_ = await _conta(db, cena, faltam)
        r = await client.post(f"{PAGAR}/{id_}/pago", json={"pago_em": hoje().isoformat()})
        assert (r.status_code, r.json()["detail"]) == (
            422,
            {"code": "falta_obrigatorio", "mensagem": f"Para pagar, preencha: {frase}."},
        ), faltam
        conta = await _relida(db, id_)
        assert (conta.pago_em, conta.pago_por) == (None, None)
    # Também com o "visto" da janela: o que falta vem antes de conferir se a conta mudou.
    id_ = await _conta(db, cena, (False, True, False))
    r = await client.post(
        f"{PAGAR}/{id_}/pago",
        json={"visto": {"valor": "1.00", "agente_id": None, "pagamento": None}},
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "falta_obrigatorio")


async def test_preencheu_tudo_paga_e_desfazer_nao_muda(client, db, cena):
    id_ = await _conta(db, cena, (True, True, True))
    url = f"{PAGAR}/{id_}"
    # O Editar salva o que já se sabe (sem obrigar os três) e o Pago continua recusando o resto.
    r = await client.patch(url, json={"company_id": str(cena["company_id"])})
    assert r.status_code == 200, r.text
    r = await client.post(f"{url}/pago", json={})
    assert r.json()["detail"]["mensagem"] == "Para pagar, preencha: categoria e centro de custo."
    r = await client.patch(
        url,
        json={
            "categoria_id": str(cena["categoria_id"]),
            "centro_custo_id": str(cena["centro_custo_id"]),
        },
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{url}/pago", json={"pago_em": hoje().isoformat()})
    assert r.status_code == 200 and r.json()["pago_em"] == hoje().isoformat(), r.text
    # O 2º Pago continua dizendo que já foi paga (antes do que falta).
    r = await client.post(f"{url}/pago", json={})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_paga")
    assert (await client.delete(f"{url}/pago")).status_code == 200

    # A conta paga antes da M-1120 sem os três: o Pago repetido diz "já paga", e o Desfazer vale.
    antiga = await _conta(db, cena, (True, True, True), pago_em=hoje(), pago_por=cena["eu"].id)
    r = await client.post(f"{PAGAR}/{antiga}/pago", json={})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_paga")
    r = await client.delete(f"{PAGAR}/{antiga}/pago")
    assert r.status_code == 200 and r.json()["pago_em"] is None, r.text
    # Nenhuma conta foi preenchida sozinha.
    conta = await _relida(db, antiga)
    assert (conta.company_id, conta.categoria_id, conta.centro_custo_id) == (None, None, None)


async def test_editar_tira_o_centro_e_salva(client, db, cena):
    id_ = await _conta(db, cena)
    r = await client.patch(f"{PAGAR}/{id_}", json={"centro_custo_id": None, "categoria_id": None})
    assert r.status_code == 200, r.text
    r = await client.post(f"{PAGAR}/{id_}/pago", json={})
    assert r.json()["detail"]["mensagem"] == "Para pagar, preencha: categoria e centro de custo."


# --------------------------------------------------------------- as contas continuam entrando


async def test_conta_de_lote_entra_sem_categoria_e_o_pago_cobra(client, db, cena):
    lote = ImportLote(nome="LT1120", categoria="celular", abertura=date(2026, 12, 1))
    db.add(lote)
    await db.flush()
    (conta,) = await financeiro_lancar.criar_conta(
        db,
        tipo="pagar",
        agente_id=cena["parceiro"],
        parcelas=[(hoje(), Decimal("30.00"))],
        observacao="Compras · LT1120",
        origem="compras",
        origem_id=lote.id,
        user_id=cena["eu"].id,
        company_id=cena["company_id"],
        centro_custo_id=cena["centro_custo_id"],
    )
    await db.commit()
    lida = {c["id"]: c for c in (await client.get(PAGAR)).json()}[str(conta.id)]
    assert (lida["categoria_id"], lida["origem_rotulo"]) == (None, "Compras · LT1120")
    r = await client.post(f"{PAGAR}/{conta.id}/pago", json={})
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        422,
        "Para pagar, preencha: categoria.",
    )


async def test_conta_de_reembolso_entra_sem_categoria_e_o_pago_cobra(client, db, cena):
    """O reembolso do jeito que a equipe lança, gerando a conta junto (sem a Regra de lançamento,
    sem categoria): a conta entra; o Pago diz o que falta."""
    empresa = Company(
        razao_social="EMPRESA LOJA M1120 LTDA", apelido=f"loja-m1120-{uuid4().hex[:4]}"
    )
    db.add(empresa)
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace=Marketplace.SITE)
    db.add(loja)
    await db.flush()
    db.add(
        BlingOrder(
            bling_id=1120,
            numero="311200",
            numeroloja=PEDIDO,
            data=datetime(2026, 12, 1, 15, tzinfo=UTC),
            item_codigo="dg010.pi",
            item_index=0,
            store_id=loja.id,
        )
    )
    await db.commit()
    r = await client.post(
        REEMB,
        json={
            "pedido": PEDIDO,
            "situacao_id": 84677,
            "valor": "-50,00",
            "observacoes": "teste m1120",
            "conta": {
                "vencimento": hoje().isoformat(),
                "fornecedor_novo": "cliente m1120",
                "pagamento": {
                    "tipo_pessoa": "PF",
                    "documento": "529.982.247-25",
                    "forma_pagamento": "pix",
                    "chave_pix": "cliente-m1120@exemplo.com",
                },
            },
        },
    )
    assert r.status_code == 201, r.text
    conta = (
        await db.execute(select(FinanceiroConta).where(FinanceiroConta.origem == "reembolso"))
    ).scalar_one()
    assert conta.categoria_id is None
    faltam = regras.faltam_para_pagar(conta)
    assert "categoria" in faltam
    r = await client.post(f"{PAGAR}/{conta.id}/pago", json={})
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {
            "code": "falta_obrigatorio",
            "mensagem": f"Para pagar, preencha: {regras._em_lista(faltam)}.",
        },
    )
    assert (await _relida(db, conta.id)).pago_em is None


# --------------------------------------------------------------------- o Incluir à mão


async def test_incluir_sem_centro_recusa_na_pagar_e_aceita_na_receber(client, db, cena):
    corpo = {
        "agente_id": str(cena["parceiro"]),
        "company_id": str(cena["company_id"]),
        "categoria_id": str(cena["categoria_id"]),
        "vencimento": "2027-01-10",
        "valor": "100.00",
    }
    r = await client.post(PAGAR, json=corpo)
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {"code": "centro_obrigatorio", "mensagem": "Escolha o centro de custo."},
    )
    # A ordem de antes: sem Empresa (ou sem Categoria), a frase dela vem primeiro.
    r = await client.post(PAGAR, json={**corpo, "company_id": None})
    assert r.json()["detail"]["code"] == "empresa_obrigatoria"
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0
    # A prévia das parcelas não grava e não recusa.
    r = await client.post(f"{PAGAR}/previa", json={**corpo, "repeticao": {"frequencia": "anual"}})
    assert r.status_code == 200 and len(r.json()) == 1, r.text
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0
    # Com o centro, lança.
    r = await client.post(PAGAR, json={**corpo, "centro_custo_id": str(cena["centro_custo_id"])})
    assert r.status_code == 201, r.text
    # A Receber: sem centro, como antes.
    r = await client.post(RECEBER, json={**corpo, "categoria_id": str(cena["receita"])})
    assert r.status_code == 201, r.text
    (receber,) = r.json()
    assert receber["centro_custo_id"] is None
    # A Receber não tem Pago.
    assert (await client.post(f"{RECEBER}/{receber['id']}/pago", json={})).status_code in (
        404,
        405,
    )
    assert (await client.post(f"{PAGAR}/{receber['id']}/pago", json={})).status_code == 404


# ------------------------------------------------------------- o filtro pela categoria continua


async def test_filtro_pela_categoria_na_pagar(client, db, cena):
    com = await _conta(db, cena)
    sem = await _conta(db, cena, (False, True, False))
    r = await client.get(PAGAR, params={"categoria_id": str(cena["categoria_id"])})
    assert [c["id"] for c in r.json()] == [com]
    r = await client.get(PAGAR, params={"categoria_id": "sem"})
    assert [c["id"] for c in r.json()] == [sem]
    # A lista manda a categoria (o botão Categoria ▾ e a busca da tela usam).
    lista = {c["id"]: c for c in (await client.get(PAGAR)).json()}
    assert lista[com]["categoria"] == "Teste M1120 despesa"
    assert lista[sem]["categoria"] is None
