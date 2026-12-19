"""M-727: Financeiro › Contas — abas Pagar e Receber, o Incluir com Repetição (Frequência ou
Parcelamento), a lixeira, a bolinha/aviso de vencimento e a carga das contas de antes.

Só dados de teste (nomes falsos); o banco de teste não se limpa entre os testes destes cadastros:
cada teste começa apagando as contas e os cadastros do Financeiro."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select

from app.models import Alert, Company, ContaAReceber, Fatura, HistoricoEvento, UserRole
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.schemas.financeiro_contas import Repeticao
from app.services import financeiro_carga as carga
from app.services.financeiro_contas import lancamentos, rotulo_parcela
from tests import financeiro_categoria_apoio as cat_apoio

PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
# M-1102 (18/12/2026): a conta incluída à mão pede Empresa e Categoria (a de teste é "fora do
# resultado": vale nas duas abas).
CATEGORIA_TESTE = "Categoria teste M727"


async def _limpar(db) -> None:
    for modelo in (FinanceiroConta, FinanceiroAgente, ContaAReceber, Fatura):
        await db.execute(delete(modelo))
    await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.nome == CATEGORIA_TESTE))
    await db.commit()


async def _base(db) -> dict:
    """Um fornecedor, um cliente e um centro de custo de teste; `o` = a Empresa e a Categoria que a
    conta incluída à mão pede (M-1102) e o Centro de custo que a Pagar também pede (M-1120)."""
    await _limpar(db)
    forn = FinanceiroAgente(papel="fornecedor", nome="hostinguer")
    cli = FinanceiroAgente(papel="cliente", nome="Loja Teste")
    centro = CentroCusto(nome="Centro Teste M727")
    empresa = Company(razao_social="EMPRESA TESTE M727 LTDA", apelido=f"teste-{uuid4().hex[:6]}")
    categoria = FinanceiroCategoria(
        nome=CATEGORIA_TESTE, tipo_id=await cat_apoio.tipo_id(db, "fora_resultado")
    )
    db.add_all([forn, cli, centro, empresa, categoria])
    await db.commit()
    return {
        "forn": str(forn.id),
        "cli": str(cli.id),
        "centro": str(centro.id),
        "o": {
            "company_id": str(empresa.id),
            "categoria_id": str(categoria.id),
            "centro_custo_id": str(centro.id),
        },
    }


async def _admin(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))


async def test_incluir_listar_editar_excluir(client, db, make_user, auth_as):
    b = await _base(db)
    await _admin(client, make_user, auth_as)

    # Só conta: uma linha, Parcela "—".
    r = await client.post(
        PAGAR,
        json={
            **b["o"],
            "agente_id": b["forn"],
            "centro_custo_id": b["centro"],
            "vencimento": "2026-12-18",
            "valor": "59.90",
            "observacao": "  oukitel.com.br\nsegunda linha  ",
        },
    )
    assert r.status_code == 201, r.text
    (c,) = r.json()
    assert c["tipo"] == "pagar" and c["parcela"] == "—" and c["parcela_tipo"] == "so_conta"
    assert c["agente"] == "hostinguer" and c["centro_custo"] == "Centro Teste M727"
    assert c["observacao"] == "oukitel.com.br\nsegunda linha" and c["emissao"] is None
    assert Decimal(c["valor"]) == Decimal("59.90") and c["grupo_id"] is None

    # A Pagar aceita zero e negativo (crédito), como a Contas a pagar de antes; sem valor também.
    for valor in ("0", "-14.10", None):
        r = await client.post(
            PAGAR,
            json={**b["o"], "agente_id": b["forn"], "vencimento": "2027-01-01", "valor": valor},
        )
        assert r.status_code == 201, (valor, r.text)
    # A Receber pede o valor, maior que zero (como a Contas a receber de antes, "Valor (R$) *").
    for valor in ("0", "-1"):
        r = await client.post(
            RECEBER,
            json={**b["o"], "agente_id": b["cli"], "vencimento": "2027-01-01", "valor": valor},
        )
        assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_positivo", r.text
    for corpo in ({}, {"valor": None}, {"repeticao": {"frequencia": "mensal"}}):
        r = await client.post(
            RECEBER, json={**b["o"], "agente_id": b["cli"], "vencimento": "2027-01-01", **corpo}
        )
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"] == {"code": "valor_obrigatorio", "mensagem": "Digite o valor."}
    r = await client.post(
        f"{RECEBER}/previa", json={**b["o"], "agente_id": b["cli"], "vencimento": "2027-01-01"}
    )
    assert r.json()["detail"]["code"] == "valor_obrigatorio", "a prévia diz o mesmo"

    # M-1099 (18/12/2026): qualquer Parceiro vale nas duas abas, mas o incluído à mão tem de estar
    # ATIVO; o que não existe também não passa. Centro que não existe também não.
    inativo = FinanceiroAgente(nome="parceiro inativo m727", ativo=False)
    db.add(inativo)
    await db.commit()
    for agente in (str(inativo.id), str(uuid4())):
        for rota in (RECEBER, f"{RECEBER}/previa", PAGAR):
            r = await client.post(
                rota,
                json={**b["o"], "agente_id": agente, "vencimento": "2027-01-01", "valor": "10"},
            )
            assert r.status_code == 422 and r.json()["detail"] == {
                "code": "agente_invalido",
                "mensagem": "Escolha um parceiro de Cadastros › Financeiro › Parceiro.",
            }, (rota, r.text)
    r = await client.post(
        PAGAR,
        json={
            **b["o"],
            "agente_id": b["forn"],
            "vencimento": "2027-01-01",
            "centro_custo_id": str(uuid4()),
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "centro_invalido"
    # Sem Fornecedor ou sem vencimento: recusado; campo a mais também.
    assert (await client.post(PAGAR, json={"vencimento": "2027-01-01"})).status_code == 422
    assert (await client.post(PAGAR, json={**b["o"], "agente_id": b["forn"]})).status_code == 422
    r = await client.post(
        PAGAR, json={**b["o"], "agente_id": b["forn"], "vencimento": "2027-01-01", "status": "pago"}
    )
    assert r.status_code == 422

    r = await client.post(
        RECEBER, json={**b["o"], "agente_id": b["cli"], "vencimento": "2026-12-20", "valor": "10"}
    )
    assert r.status_code == 201
    receber_id = r.json()[0]["id"]

    # Cada aba vê só as dela, mais perto do vencimento primeiro.
    pagar = (await client.get(PAGAR)).json()
    assert [x["vencimento"] for x in pagar] == [
        "2026-12-18",
        "2027-01-01",
        "2027-01-01",
        "2027-01-01",
    ]
    assert {x["tipo"] for x in pagar} == {"pagar"}
    assert [x["id"] for x in (await client.get(RECEBER)).json()] == [receber_id]

    # Editar: só o que veio; a conta de uma aba não se edita pela outra.
    r = await client.patch(
        f"{PAGAR}/{c['id']}", json={"observacao": "nova", "emissao": "2026-12-01"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["observacao"] == "nova" and r.json()["emissao"] == "2026-12-01"
    assert r.json()["valor"] == "59.90"
    assert (await client.patch(f"{RECEBER}/{c['id']}", json={"observacao": "x"})).status_code == 404
    # M-1099: trocar para o inativo não passa; o "Cliente" (outro parceiro) passa; e o que já está
    # na conta continua mesmo depois de ficar inativo (mandar o mesmo não confere de novo).
    r = await client.patch(f"{PAGAR}/{c['id']}", json={"agente_id": str(inativo.id)})
    assert r.json()["detail"]["code"] == "agente_invalido"
    r = await client.patch(f"{PAGAR}/{c['id']}", json={"agente_id": b["cli"]})
    assert r.status_code == 200 and r.json()["agente_id"] == b["cli"], r.text
    cli = await db.get(FinanceiroAgente, UUID(b["cli"]))
    cli.ativo = False
    await db.commit()
    r = await client.patch(f"{PAGAR}/{c['id']}", json={"agente_id": b["cli"], "observacao": "y"})
    assert r.status_code == 200, r.text
    cli.ativo = True
    await db.commit()
    r = await client.patch(f"{PAGAR}/{c['id']}", json={"agente_id": b["forn"]})
    assert r.status_code == 200, r.text
    r = await client.patch(f"{RECEBER}/{receber_id}", json={"valor": "0"})
    assert r.json()["detail"]["code"] == "valor_positivo"
    r = await client.patch(f"{RECEBER}/{receber_id}", json={"valor": None})
    assert r.json()["detail"]["code"] == "valor_obrigatorio", "o valor da Receber não se apaga"
    assert (await client.patch(f"{PAGAR}/{c['id']}", json={"valor": None})).status_code == 200
    assert (await client.patch(f"{PAGAR}/{c['id']}", json={"valor": "-5"})).status_code == 200
    # Fornecedor e vencimento não se apagam.
    assert (await client.patch(f"{PAGAR}/{c['id']}", json={"agente_id": None})).status_code == 422
    assert (await client.patch(f"{PAGAR}/{c['id']}", json={"vencimento": None})).status_code == 422

    # Excluir: some; de novo, 404.
    assert (await client.delete(f"{RECEBER}/{c['id']}")).status_code == 404, "pela aba errada, não"
    assert (await client.delete(f"{PAGAR}/{c['id']}")).status_code == 204
    r = await client.delete(f"{PAGAR}/{c['id']}")
    assert r.status_code == 404 and r.json()["detail"]["mensagem"] == "Conta não encontrada."


async def test_previa_e_lancamento_com_repeticao(client, db, make_user, auth_as):
    b = await _base(db)
    await _admin(client, make_user, auth_as)
    corpo = {**b["o"], "agente_id": b["forn"], "vencimento": "2027-01-31", "valor": "100.00"}

    # Parcelamento: Total dividido (os centavos que sobram na última), dia ajustado ao mês curto.
    parc = {"parcelamento": {"parcelas": 3, "intervalo": "mensal", "valor_e": "total"}}
    r = await client.post(f"{PAGAR}/previa", json={**corpo, "repeticao": parc})
    assert r.status_code == 200, r.text
    assert [(x["parcela"], x["vencimento"], x["valor"]) for x in r.json()] == [
        ("1/3", "2027-01-31", "33.33"),
        ("2/3", "2027-02-28", "33.33"),
        ("3/3", "2027-03-31", "33.34"),
    ]
    cada = {"parcelamento": {"parcelas": 3, "intervalo": "mensal", "valor_e": "parcela"}}
    r = await client.post(f"{PAGAR}/previa", json={**corpo, "repeticao": cada})
    assert [x["valor"] for x in r.json()] == ["100.00", "100.00", "100.00"]
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0, (
        "a prévia não grava"
    )

    # Parcelamento precisa de valor maior que zero e que dê ao menos 1 centavo por parcela.
    for valor, codigo in (
        (None, "valor_obrigatorio"),
        ("-30", "valor_positivo"),
        ("0.02", "valor_pequeno"),
    ):
        r = await client.post(f"{PAGAR}/previa", json={**corpo, "valor": valor, "repeticao": parc})
        assert r.status_code == 422 and r.json()["detail"]["code"] == codigo, (valor, r.text)
    # Frequência OU Parcelamento, não os dois; parcelas de 2 a 120.
    r = await client.post(
        f"{PAGAR}/previa", json={**corpo, "repeticao": {"frequencia": "mensal", **parc}}
    )
    assert r.status_code == 422 and "não os dois" in r.text
    for n in (1, 121):
        p = {"parcelamento": {"parcelas": n, "intervalo": "mensal", "valor_e": "total"}}
        assert (
            await client.post(f"{PAGAR}/previa", json={**corpo, "repeticao": p})
        ).status_code == 422

    # Frequência: sempre 1 ano (52/24/12/2/1), o mesmo valor em cada; os textos do pedido.
    esperado = {"semanal": 52, "quinzenal": 24, "mensal": 12, "semestral": 2, "anual": 1}
    for freq, n in esperado.items():
        r = await client.post(
            f"{PAGAR}/previa",
            json={**corpo, "vencimento": "2026-12-01", "repeticao": {"frequencia": freq}},
        )
        lista = r.json()
        assert len(lista) == n, freq
        assert len({x["parcela"] for x in lista}) == n, f"{freq}: cada uma com o seu texto"
        assert {x["valor"] for x in lista} == {"100.00"}
    r = await client.post(
        f"{PAGAR}/previa",
        json={**corpo, "vencimento": "2026-12-01", "repeticao": {"frequencia": "semanal"}},
    )
    assert r.json()[0]["parcela"] == "Pagamento semanal · 1ª semana dez.26"
    assert r.json()[1]["parcela"] == "Pagamento semanal · 2ª semana dez.26"
    r = await client.post(
        f"{RECEBER}/previa",
        json={
            **corpo,
            **b["o"],
            "agente_id": b["cli"],
            "vencimento": "2026-12-01",
            "repeticao": {"frequencia": "quinzenal"},
        },
    )
    assert [x["parcela"] for x in r.json()[:3]] == [
        "Recebimento quinzenal · 1ª quinzena dez.26",
        "Recebimento quinzenal · 2ª quinzena dez.26",
        "Recebimento quinzenal · 1ª quinzena jan.27",
    ]
    r = await client.post(
        f"{PAGAR}/previa",
        json={**corpo, "vencimento": "2026-12-31", "repeticao": {"frequencia": "mensal"}},
    )
    assert [x["vencimento"] for x in r.json()[:3]] == ["2026-12-31", "2027-01-31", "2027-02-28"]
    assert r.json()[0]["parcela"] == "Pagamento mensal · dez.26"
    r = await client.post(
        f"{PAGAR}/previa",
        json={**corpo, "vencimento": "2026-12-15", "repeticao": {"frequencia": "semestral"}},
    )
    assert [x["parcela"] for x in r.json()] == [
        "Pagamento semestral · dez.26",
        "Pagamento semestral · jun.27",
    ]

    # Lançar: as 3 parcelas numa vez, no mesmo grupo, com quem lançou.
    r = await client.post(PAGAR, json={**corpo, "repeticao": parc})
    assert r.status_code == 201, r.text
    lancadas = r.json()
    assert [x["parcela"] for x in lancadas] == ["1/3", "2/3", "3/3"]
    assert len({x["grupo_id"] for x in lancadas}) == 1 and lancadas[0]["grupo_id"]
    assert all(x["parcela_tipo"] == "parcelamento" for x in lancadas)
    quem = await db.scalars(select(FinanceiroConta.created_by))
    assert all(q is not None for q in quem)
    # Editar uma parcela não mexe nas outras nem na posição.
    r = await client.patch(f"{PAGAR}/{lancadas[1]['id']}", json={"vencimento": "2027-03-05"})
    assert r.json()["parcela"] == "2/3"
    assert [x["valor"] for x in (await client.get(PAGAR)).json()] == ["33.33", "33.33", "33.34"]


def test_textos_da_parcela():
    """Os textos do pedido, sem banco."""
    assert rotulo_parcela("pagar", "so_conta", None, None, None, date(2026, 12, 1)) == "—"
    assert rotulo_parcela("pagar", "parcelamento", 1, 12, None, date(2026, 12, 1)) == "1/12"
    for dia, pos in ((1, "1ª"), (7, "1ª"), (8, "2ª"), (29, "5ª")):
        assert rotulo_parcela("pagar", "frequencia", 1, 52, "semanal", date(2026, 12, dia)) == (
            f"Pagamento semanal · {pos} semana dez.26"
        )
    assert rotulo_parcela("receber", "frequencia", 1, 24, "quinzenal", date(2026, 12, 15)).endswith(
        "1ª quinzena dez.26"
    )
    assert rotulo_parcela("receber", "frequencia", 1, 24, "quinzenal", date(2026, 12, 16)).endswith(
        "2ª quinzena dez.26"
    )
    assert (
        rotulo_parcela("pagar", "frequencia", 1, 1, "anual", date(2027, 6, 15))
        == "Pagamento anual · jun.27"
    )
    # Quinzenal começando no dia 16 ou no 31: 24 contas, uma por quinzena, sem repetir.
    for inicio in (date(2026, 12, 16), date(2027, 1, 31), date(2027, 1, 1)):
        lista = lancamentos(inicio, Decimal("1"), Repeticao(frequencia="quinzenal"))
        textos = [x.rotulo("pagar") for x in lista]
        assert len(lista) == 24 and len(set(textos)) == 24, (inicio, textos)
        assert [x.vencimento for x in lista] == sorted(x.vencimento for x in lista)


async def test_so_administrador_sem_senha_extra(client, db, make_user, auth_as):
    """Quem não é administrador: 403 em tudo (o menu Contas é só de administrador), mesmo com a
    permissão do Valuation e a senha extra dele. O administrador entra SEM a senha extra das telas
    de antes (valuation_locked): decisão do Eduardo, 10/12/2026."""
    from app.security.senha_extra import fazer_token

    b = await _base(db)
    tudo = {"view": True, "edit": True, "delete": True}
    auth_as(await make_user(role=UserRole.USER, permissions={"valuation": tudo, "faturas": tudo}))
    client.headers["X-Valuation-Token"] = fazer_token("valuation")[0]
    corpo = {**b["o"], "agente_id": b["forn"], "vencimento": "2027-01-01"}
    for metodo, url, json in (
        ("GET", PAGAR, None),
        ("GET", RECEBER, None),
        ("GET", "/api/financeiro/contas/vencendo-count", None),
        ("POST", PAGAR, corpo),
        ("POST", f"{PAGAR}/previa", corpo),
        ("PATCH", f"{PAGAR}/{uuid4()}", {"observacao": "x"}),
        ("DELETE", f"{PAGAR}/{uuid4()}", None),
        ("POST", f"{PAGAR}/excluir-varios", {"ids": [str(uuid4())]}),
    ):
        r = await client.request(metodo, url, json=json)
        assert r.status_code == 403, (metodo, url, r.status_code)
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 0

    # Administrador sem a senha extra: lista, prévia, lança, edita e exclui.
    del client.headers["X-Valuation-Token"]
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.get(PAGAR)).status_code == 200
    assert (await client.get(RECEBER)).status_code == 200
    assert (await client.post(f"{PAGAR}/previa", json=corpo)).status_code == 200
    criada = await client.post(PAGAR, json=corpo)
    assert criada.status_code == 201, criada.text
    uid = criada.json()[0]["id"]
    assert (await client.patch(f"{PAGAR}/{uid}", json={"observacao": "x"})).status_code == 200
    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [uid]})
    assert r.status_code == 200 and r.json()["recusados"] == [], r.text
    assert (await client.get("/api/financeiro/contas/vencendo-count")).status_code == 200

    # O Valuation continua com a senha extra dele: o mesmo administrador, sem ela, é recusado.
    for url in ("/api/financeiro/valuation", "/api/financeiro/valuation/estoque-bling"):
        r = await client.get(url)
        assert r.status_code == 401 and r.json()["detail"]["code"] == "valuation_locked", url


async def test_bolinha_e_aviso_de_vencimento(client, db, make_user, auth_as):
    b = await _base(db)
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.commit()
    hoje = date.today()
    hoje_utc = datetime.now(UTC).date()
    datas = {
        "vencida": hoje - timedelta(days=3),
        "hoje": hoje,
        "amanha": hoje + timedelta(days=1),
        "depois": hoje + timedelta(days=2),
    }
    ids = {}
    for nome, venc in datas.items():
        c = FinanceiroConta(
            tipo="pagar", agente_id=UUID(b["forn"]), vencimento=venc, observacao=nome
        )
        db.add(c)
        await db.flush()
        ids[nome] = c.id
    db.add(FinanceiroConta(tipo="receber", agente_id=UUID(b["cli"]), vencimento=hoje))
    await db.commit()

    await _admin(client, make_user, auth_as)
    r = await client.get("/api/financeiro/contas/vencendo-count")
    assert r.json() == {"count": 3}, "vencida, hoje e amanhã; só a Pagar"

    # O aviso de 1 dia antes (worker): hoje e amanhã, uma vez por conta e vencimento.
    from app.worker import faturas_vencimento_scan

    await faturas_vencimento_scan({})
    await faturas_vencimento_scan({})
    chaves = set(
        (
            await db.scalars(select(Alert.dedupe_key).where(Alert.dedupe_key.like("fatura_venc:%")))
        ).all()
    )
    venc_utc = [n for n, d in datas.items() if hoje_utc <= d <= hoje_utc + timedelta(days=1)]
    assert chaves == {f"fatura_venc:{ids[n]}:{datas[n].isoformat()}" for n in venc_utc}


async def test_excluir_varios(client, db, make_user, auth_as, monkeypatch):
    b = await _base(db)
    await _admin(client, make_user, auth_as)
    parc = {"parcelamento": {"parcelas": 2, "intervalo": "mensal", "valor_e": "total"}}
    r = await client.post(
        PAGAR,
        json={
            **b["o"],
            "agente_id": b["forn"],
            "vencimento": "2026-12-18",
            "valor": "10",
            "repeticao": parc,
        },
    )
    p1, p2 = (x["id"] for x in r.json())
    r = await client.post(
        RECEBER, json={**b["o"], "agente_id": b["cli"], "vencimento": "2026-12-18", "valor": "10"}
    )
    outra_aba = r.json()[0]["id"]

    # O "só conferir" não existe nesta tela (a janela mostra o que está na tela).
    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [p1], "so_conferir": True})
    assert r.status_code == 400

    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [p1, outra_aba, "nao-e-id"]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [p1]
    assert {x["id"] for x in corpo["recusados"]} == {outra_aba, "nao-e-id"}
    assert {x["motivo"] for x in corpo["recusados"]} == {"Conta não encontrada."}
    # O nome da conta na recusa: Fornecedor · Parcela · Vencimento.
    from app.routers import financeiro_contas as rota

    async def recusa(*_a, **_k):
        raise rota.regras.recusa("teste", "Recusada no teste.", 409)

    with monkeypatch.context() as m:
        m.setattr(rota, "_remover", recusa)
        r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [p2]})
    assert r.json()["recusados"] == [
        {"id": p2, "nome": "hostinguer · 2/2 · 18/01/2027", "motivo": "Recusada no teste."}
    ]
    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [p2]})
    assert r.json()["excluidos"] == [p2]
    assert [x["id"] for x in (await client.get(PAGAR)).json()] == []
    assert [x["id"] for x in (await client.get(RECEBER)).json()] == [outra_aba], "a outra aba fica"


async def test_banco_recusa_parcela_sem_numero(db):
    """A regra do banco (parcela_coerente): Parcelamento e Frequência sempre com nº e total."""
    from sqlalchemy.exc import IntegrityError

    b = await _base(db)
    for campos in (
        {"parcela_tipo": "frequencia", "parcela_numero": 1, "parcela_total": 12},
        {"parcela_tipo": "parcelamento"},
        {"parcela_tipo": "parcelamento", "parcela_numero": 1},
        {"parcela_tipo": "frequencia", "frequencia": "mensal", "parcela_total": 12},
        {"parcela_tipo": "so_conta", "parcela_numero": 1, "parcela_total": 1},
    ):
        db.add(
            FinanceiroConta(
                tipo="pagar", agente_id=UUID(b["forn"]), vencimento=date(2027, 1, 1), **campos
            )
        )
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()
    db.add(
        FinanceiroConta(
            tipo="pagar",
            agente_id=UUID(b["forn"]),
            vencimento=date(2027, 1, 1),
            parcela_tipo="parcelamento",
            parcela_numero=1,
            parcela_total=2,
        )
    )
    await db.commit()


async def test_cadastro_e_centro_com_conta_nao_saem(client, db, make_user, auth_as):
    b = await _base(db)
    await _admin(client, make_user, auth_as)
    r = await client.post(
        PAGAR,
        json={
            **b["o"],
            "agente_id": b["forn"],
            "centro_custo_id": b["centro"],
            "vencimento": "2027-01-01",
        },
    )
    assert r.status_code == 201
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{b['forn']}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "em_uso"
    assert "conta" in r.json()["detail"]["mensagem"].lower()
    r = await client.delete(f"/api/centros-custo/{b['centro']}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "centro_em_uso"
    assert "Financeiro › Contas" in r.json()["detail"]["mensagem"]


async def test_carga_copia_as_contas_e_desfaz(db, make_user):
    await _limpar(db)
    # Os ids escolhidos aqui (o objeto expira no commit e não se relê fora do await).
    i1, i2, i3, i4 = uuid4(), uuid4(), uuid4(), uuid4()
    f1 = Fatura(
        id=i1,
        servico="company hero - endereço fiscal",
        detalhes="atlas - tatuapé (SP)",
        plano="mensal",
        valor=Decimal("1152.90"),
        data_vencimento=date(2027, 7, 5),
    )
    f2 = Fatura(id=i2, servico="higgsfield", detalhes="3 planos", data_vencimento=date(2027, 6, 15))
    f3 = Fatura(id=i3, servico="tuta", data_vencimento=date(2026, 12, 4), valor=Decimal("-14.10"))
    r1 = ContaAReceber(
        id=i4, descricao="Consultoria dez", pagador="Loja X", valor=10, vencimento=date(2027, 1, 1)
    )
    db.add_all([f1, f2, f3, r1])
    await db.commit()

    # Passo 2 sem o passo 1: o Fornecedor não existe → nada é gravado.
    copias = await carga.ler_plano_contas(db, ja_rodou=False)
    assert len(copias) == 4 and all(c.copiar for c in copias)
    with pytest.raises(RuntimeError):
        await carga.gravar_contas(db, copias)
    await db.rollback()

    # Os dois planos lidos ANTES de gravar (a marca de "já rodou" é uma só, lida uma vez).
    plano_a, plano_c = await carga.planejar(db)
    assert await carga.gravar_agentes(db, plano_a) == 4
    await db.flush()
    assert await carga.gravar_contas(db, plano_c) == 4
    await db.commit()
    contas = {c.id: c for c in (await db.scalars(select(FinanceiroConta))).all()}
    assert set(contas) == {i1, i2, i3, i4}, "o mesmo id (o aviso de vencimento não repete)"
    hero = contas[i1]
    assert (hero.tipo, hero.observacao, hero.valor, hero.vencimento) == (
        "pagar",
        "endereço fiscal: atlas - tatuapé (SP)",
        Decimal("1152.90"),
        date(2027, 7, 5),
    )
    assert hero.parcela_tipo == "so_conta" and hero.emissao is None and hero.centro_custo_id is None
    assert contas[i2].observacao == "3 planos"
    assert contas[i3].valor == Decimal("-14.10"), "crédito passa como está"
    assert contas[i4].tipo == "receber" and contas[i4].observacao == "Consultoria dez"
    nomes = dict((await db.execute(select(FinanceiroAgente.id, FinanceiroAgente.nome))).all())
    assert nomes[hero.agente_id] == "company hero" and nomes[contas[i4].agente_id] == "loja x"
    # As tabelas de antes ficam (reserva).
    assert await db.scalar(select(func.count()).select_from(Fatura)) == 3

    # Rodar de novo não copia nada.
    _, plano = await carga.planejar(db)
    assert all(c.ja_existe for c in plano)
    assert await carga.gravar_contas(db, plano) == 0

    # Desfazer: a conta que a equipe editou fica (e o cadastro dela também); o resto sai.
    contas[i2].observacao = "editada"
    await db.commit()
    plano_d = await carga.planejar_desfazer(db)
    assert len(plano_d.contas_sair) == 3
    assert [m for _t, m in plano_d.contas_ficam] == ["editada pela equipe"]
    assert ("fornecedor", "higgsfield") not in plano_d.sair
    assert await carga.desfazer(db, plano_d) == (3, 3)
    await db.commit()
    assert set((await db.scalars(select(FinanceiroConta.id))).all()) == {i2}
    assert set((await db.scalars(select(FinanceiroAgente.nome))).all()) == {"higgsfield"}

    # Rodar de novo depois disso não traz de volta o que saiu (a carga já rodou: ficou a i2 e o
    # higgsfield); só com o "de novo".
    plano_a, plano_c = await carga.planejar(db)
    assert plano_a.criar == [] and {n.nome for n in plano_a.nomes if n.pulado} == {
        "company hero",
        "tuta",
        "Loja X",
    }
    assert {c.id for c in plano_c if c.pulada} == {i1, i3, i4} and not any(
        c.copiar for c in plano_c
    )
    assert await carga.gravar_agentes(db, plano_a) == 0
    assert await carga.gravar_contas(db, plano_c) == 0
    plano_a, plano_c = await carga.planejar(db, de_novo=True)
    assert await carga.gravar_agentes(db, plano_a) == 3
    await db.flush()
    assert await carga.gravar_contas(db, plano_c) == 3
    await db.commit()
    assert set((await db.scalars(select(FinanceiroConta.id))).all()) == {i1, i2, i3, i4}


async def test_carga_marca_unica_de_ja_rodou(db):
    """A marca de "já rodou" é uma só para os dois passos: (1) a equipe apagou TODAS as contas
    copiadas (os cadastros da carga ficaram) → elas não voltam; (2) o desfazer tirou todas as contas
    e sobrou só um cadastro editado → o nome tirado e as contas dele ficam pulados juntos (a
    simulação não promete uma cópia que o gravar recusaria)."""
    await _limpar(db)
    i1, i2 = uuid4(), uuid4()
    db.add_all(
        [
            Fatura(id=i1, servico="hostinguer - a.com", data_vencimento=date(2027, 1, 1)),
            Fatura(id=i2, servico="canva", data_vencimento=date(2027, 1, 2), valor=Decimal("2")),
        ]
    )
    await db.commit()
    assert await carga.carga_ja_rodou(db) is False
    plano_a, plano_c = await carga.planejar(db)
    await carga.gravar_agentes(db, plano_a)
    await db.flush()
    assert await carga.gravar_contas(db, plano_c) == 2
    await db.commit()

    # (1) As contas copiadas apagadas na tela não voltam.
    await db.execute(delete(FinanceiroConta))
    await db.commit()
    assert await carga.carga_ja_rodou(db) is True
    _, plano_c = await carga.planejar(db)
    assert [(c.pulada, c.copiar) for c in plano_c] == [(True, False), (True, False)]

    # (2) Voltam as contas; a equipe preenche o e-mail do canva; o desfazer tira as contas e o
    # hostinguer. Sobra o canva (editado): o hostinguer e as duas contas ficam pulados.
    plano_a, plano_c = await carga.planejar(db, de_novo=True)
    assert await carga.gravar_contas(db, plano_c) == 2
    await db.commit()
    canva = await db.scalar(select(FinanceiroAgente).where(FinanceiroAgente.nome == "canva"))
    canva.email = "financeiro@canva.test"
    await db.commit()
    assert await carga.desfazer(db, await carga.planejar_desfazer(db)) == (2, 1)
    await db.commit()
    plano_a, plano_c = await carga.planejar(db)
    assert [(n.nome, n.ja_existe, n.pulado) for n in plano_a.nomes] == [
        ("canva", True, False),
        ("hostinguer", False, True),
    ]
    assert not any(c.copiar for c in plano_c), "nada de COPIAR com o cadastro pulado"
    assert await carga.gravar_agentes(db, plano_a) == 0
    assert await carga.gravar_contas(db, plano_c) == 0, "e o gravar não estoura no meio"


async def test_carga_marca_do_historico_sobrevive_ao_desfazer(db, capsys):
    """Pelo script de verdade (com o Histórico): (1) a equipe apaga a conta paga, o desfazer tira
    todo o resto, e a rodada seguinte sem --de-novo NÃO traz nada de volta (a marca é o evento do
    --gravar no Histórico); só o --de-novo traz. (2) A carga que não criou cadastro (os nomes já
    existiam), com todas as contas copiadas apagadas na tela: também não volta."""
    from scripts import financeiro_carga as script

    contar = lambda m: db.scalar(select(func.count()).select_from(m))  # noqa: E731
    await _limpar(db)
    i1, i2 = uuid4(), uuid4()
    db.add_all(
        [
            Fatura(id=i1, servico="canva", data_vencimento=date(2027, 1, 1), valor=Decimal("2")),
            Fatura(id=i2, servico="tuta", data_vencimento=date(2027, 1, 2), valor=Decimal("3")),
        ]
    )
    await db.commit()
    assert await carga.carga_ja_rodou(db) is False
    await script._rodar(gravar=True, desfazer=False, de_novo=False)
    assert set((await db.scalars(select(FinanceiroConta.id))).all()) == {i1, i2}
    # A tuta foi paga: a equipe apaga na tela. Depois, o desfazer tira o resto (nada editado).
    await db.execute(delete(FinanceiroConta).where(FinanceiroConta.id == i2))
    await db.commit()
    await script._rodar(gravar=True, desfazer=True, de_novo=False)
    assert (await contar(FinanceiroConta), await contar(FinanceiroAgente)) == (0, 0)
    assert await carga.carga_ja_rodou(db) is True, "o evento do --gravar no Histórico"
    plano_a, plano_c = await carga.planejar(db)
    assert plano_a.criar == [] and not any(c.copiar for c in plano_c)
    assert {c.id for c in plano_c if c.pulada} == {i1, i2}
    capsys.readouterr()
    await script._rodar(gravar=True, desfazer=False, de_novo=False)
    assert await contar(FinanceiroConta) == 0, "a conta paga não volta em aberto"
    assert "pulada" in capsys.readouterr().out
    await script._rodar(gravar=True, desfazer=False, de_novo=True)
    assert set((await db.scalars(select(FinanceiroConta.id))).all()) == {i1, i2}, "só o --de-novo"

    # (2) Sem cadastro da carga: os nomes já estavam no cadastro.
    await _limpar(db)
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    db.add_all(
        [
            FinanceiroAgente(papel="fornecedor", nome="canva"),
            Fatura(id=i1, servico="canva", data_vencimento=date(2027, 1, 1), valor=Decimal("2")),
        ]
    )
    await db.commit()
    await script._rodar(gravar=True, desfazer=False, de_novo=False)
    assert await contar(FinanceiroConta) == 1
    await db.execute(delete(FinanceiroConta))
    await db.commit()
    assert await carga.carga_ja_rodou(db) is True
    _, plano_c = await carga.planejar(db)
    assert [(c.pulada, c.copiar) for c in plano_c] == [(True, False)]


def test_carga_planeja_receber_sem_valor_positivo():
    """Na Receber, valor vazio, zero ou negativo vira problema (a Pagar copia como está); a conta
    já recebida copia com aviso; Observação acima do limite da tela vira problema."""
    longa = "x" * (carga.OBSERVACAO_MAX + 1)
    copias = carga.planejar_contas(
        [
            (uuid4(), "canva", None, Decimal("-1"), date(2027, 1, 1)),
            (uuid4(), "canva", longa, Decimal("1"), date(2027, 1, 1)),
        ],
        [
            (uuid4(), "Loja X", "Ajuste", Decimal("0"), date(2027, 1, 1), None),
            (uuid4(), "Loja X", "Negativa", Decimal("-1"), date(2027, 1, 1), None),
            (uuid4(), "Loja X", "Sem valor", None, date(2027, 1, 1), None),
            (uuid4(), "Loja X", "Paga", Decimal("5"), date(2027, 1, 1), date(2026, 12, 2)),
        ],
        set(),
    )
    assert [(c.tipo, c.copiar, c.problema is None) for c in copias] == [
        ("pagar", True, True),
        ("pagar", False, False),
        ("receber", False, False),
        ("receber", False, False),
        ("receber", False, False),
        ("receber", True, True),
    ]
    assert "2001 caracteres" in copias[1].problema
    assert copias[5].aviso.startswith("já recebida em 02/12/2026")
    assert all(c.aviso is None for c in copias[:5])


def test_carga_que_ja_rodou_nao_traz_de_volta():
    """Depois da 1ª cópia, conta que sumiu da Contas (apagada na tela) e nome que sumiu do cadastro
    (apagado ou renomeado) ficam "pulados"; o que já existe segue igual; sem ter rodado, copia."""
    i1, i2 = uuid4(), uuid4()
    faturas = [
        (i1, "hostinguer - a.com", None, None, date(2027, 1, 1)),
        (i2, "canva", None, Decimal("2"), date(2027, 1, 2)),
    ]
    ja_rodou = carga.planejar_contas(faturas, [], {i1}, ja_rodou=True)
    assert [(c.ja_existe, c.pulada, c.copiar) for c in ja_rodou] == [
        (True, False, False),
        (False, True, False),
    ]
    assert all(c.copiar for c in carga.planejar_contas(faturas, [], set()))
    plano = carga.planejar_agentes(
        ["hostinguer - a.com", "canva"], [], {"fornecedor": {"hostinguer"}}, ja_rodou=True
    )
    assert [(n.nome, n.ja_existe, n.pulado) for n in plano.nomes] == [
        ("canva", False, True),
        ("hostinguer", True, False),
    ]
    assert plano.criar == []
    sem = carga.planejar_agentes(["canva"], [], {})
    assert [n.nome for n in sem.criar] == ["canva"]
