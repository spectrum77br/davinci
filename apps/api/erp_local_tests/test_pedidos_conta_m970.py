"""M-970 (16/12/2026, aprovada pelo dono): em Pedidos › Pedidos, a coluna Conta, o filtro Contas e o
Excel mostram o nome da conta em Cadastros › Contas (`store_info.account_name`, sem espaço nas
pontas), não mais o da integração ou da loja ("Temu Eron" é a conta "eron").

A conta é achada como a equipe é (M-759), nas ativas e nas arquivadas: 1) o código da loja; 2) a
coluna Integração da conta; 3) plataforma e nome. Sem conta que case fica o nome de antes. Só o que
se VÊ muda: `store`, a equipe, a busca e os pedidos que aparecem ficam iguais. Dados falsos, fora os
nomes das contas e os códigos das lojas dos exemplos do pedido.
"""

# ruff: noqa: F811 - the fixtures come from test_store_sales_lista

import json
from pathlib import Path

import pytest
from test_bling_old_orders import raw, read
from test_store_sales_excel import sheet_of
from test_store_sales_lista import (  # noqa: F401 - fixtures
    LOCAL,
    account,
    catalog,
    cold,
    lista,
    numbers,
    reference,
    sale,
)

from app.erp_local import reference as erp_reference
from app.erp_local import store_sales_excel, store_sales_filtros

# As lojas dos exemplos do pedido.
ATLAS, ATLAS_CODE = "8355795c-10b9-4efa-a75f-c63c4a5c8f30", "205468332"  # é a conta jlas
FIORE, FIOREE = "f38bb655-b927-42ab-b109-b80e0e9d6616", "206368117"  # a mesma conta fiore
CARREFOUR = "ada98063-ecd0-4e7b-b112-7966b6a7db95"
TEMU_ERON, ERON2 = "206288707", "206356887"
SEM_CONTA = "205018889"  # "Shopee KFA.", que não está no Cadastros


def conta(cid, platform, name, *, code=None, integration=None, archived=False, vinculo=None):
    return {
        "id": cid,
        "platform": platform,
        "name": name,
        "integration_id": integration,
        "bling_store_id": code,
        "codigo_vinculo": vinculo,  # M-1005: o número próprio da conta (só o pedido do ERP lê)
        "archived": archived,
    }


def loja(code, integration, marketplace="ml"):
    return {
        "id": f"s{code}",
        "marketplace": marketplace,
        "status": "active",
        "integration_id": integration,
        "bling_store_id": code,
        "name": "",
        "updated_at": None,
    }


CADASTRO = [
    conta("c01", "shopee", "jlas", code=ATLAS_CODE),
    conta("c02", "ml", "fiore", code=FIOREE),
    conta("c03", "carrefour", "poofy", integration=CARREFOUR),
    conta("c04", "temu", "eron", code=TEMU_ERON),
    conta("c05", "ml", "eron2", archived=True),
    conta("c06", "ml", "atlas", code="206365164"),
    conta("c07", "shopee", "kfa", code="206148901"),
]


@pytest.fixture
def pedidos(erp):
    """Uma venda de cada exemplo do pedido, uma por dia (a mais nova primeiro na lista)."""
    catalog(erp)
    vendas = [
        ("temu", TEMU_ERON, "Temu Eron", "PO-1", "PENDING"),
        ("shopee", ATLAS, "Atlas", "S-ATLAS", "READY_TO_SHIP"),
        ("ml", FIORE, "fiore", "2001", "paid"),
        ("ml", FIOREE, "ML Fioree", "2002", "paid"),
        ("ml", ERON2, "ML Eron 2", "2003", "paid"),
        ("carrefour", CARREFOUR, "Carrefour Poofy", "C-1", "SHIPPING"),
        ("shopee", SEM_CONTA, "Shopee KFA.", "S-KFA", "READY_TO_SHIP"),
    ]
    for dia, (canal, store, nome, numero, status) in enumerate(vendas):
        account(erp, canal, store, nome)
        sale(
            erp,
            canal,
            store,
            numero,
            status,
            [("a001.pi", 1)],
            created=f"2026-12-{16 - dia:02d}T12:00:00+00:00",
        )
    reference(erp, "stores", [loja(ATLAS_CODE, ATLAS, "shopee"), loja(FIOREE, FIORE)])
    return erp


def contas_da_lista(reply):
    return {s["number"]: s["conta"] for s in reply["items"]}


def menu(reply):
    return [(c["plataforma"], c["nome"]) for c in reply["opcoes"]["contas"]]


# ---------------------------------------------------------------- a cópia do Cadastros › Contas


def test_a_copia_traz_o_codigo_da_loja_de_todas_as_contas():
    assert erp_reference.FIELDS["contas_cadastro"] == set(conta("c", "ml", "x"))
    sql = (Path(erp_reference.__file__).parent / "reference.sql").read_text("utf-8")
    bloco = sql.split("'contas_cadastro',", 1)[1].split("'priorities',", 1)[0]
    assert "i.bling_store_id::text" in bloco
    assert "i.codigo_vinculo::text" in bloco, "M-1005: o número próprio de cada conta"
    assert "FROM davinci.store_info i ORDER BY i.id" in bloco, "todas: com e sem equipe, arquivadas"


# ---------------------------------------------------------------- a regra


def regra(contas, channel_, store, name, lojas=()):
    by_code = {s["bling_store_id"]: s["integration_id"] for s in lojas}
    src = {
        "by_code": by_code,
        "code_of": {i: c for c, i in by_code.items()},
        "contas_nome": store_sales_filtros._contas_por(contas, "name"),
    }
    return store_sales_filtros._conta(src, channel_, store, name)[0]


@pytest.mark.parametrize(
    ("contas", "channel_", "store", "name", "lojas", "esperado"),
    [
        # 1) o código da loja, qualquer que seja o nome.
        ([conta("1", "shein", "kfa", code="204808793")], "shein", "204808793", "X", (), "kfa"),
        # ... e o da integração que o ERP lê (a Atlas é a conta jlas, como na M-760).
        (CADASTRO, "shopee", ATLAS, "Atlas", (loja(ATLAS_CODE, ATLAS),), "jlas"),
        # 2) a coluna Integração da conta.
        (CADASTRO, "carrefour", CARREFOUR, "Outro nome", (), "poofy"),
        # ... também a da loja conhecida só pelo código.
        (
            [conta("1", "ml", "nova", integration="i9")],
            "ml",
            "77",
            "zz",
            (loja("77", "i9"),),
            "nova",
        ),
        # 3) plataforma e nome: sem maiúscula, sem espaço, sem a plataforma na frente; arquivada.
        (CADASTRO, "ml", ERON2, "ML Eron 2", (), "eron2"),
        ([conta("1", "ml", "barbosa", archived=True)], "ml", "i1", " barbosa", (), "barbosa"),
        ([conta("1", "shopee", "lucas mei")], "shopee", "i1", "Lucas MEI", (), "lucas mei"),
        # "mercadolivre" no Cadastros é o ml dos pedidos.
        ([conta("1", "mercadolivre", "poofy")], "ml", "i1", "Poofy", (), "poofy"),
        # O nome sai como está no Cadastros, só sem o espaço das pontas.
        ([conta("1", "amazon", "VR ", code="5")], "amazon", "5", "vr", (), "VR"),
        # O código vem antes da Integração, e a Integração antes do nome.
        (
            [conta("1", "ml", "a", code="9"), conta("2", "ml", "b", integration="i9")],
            "ml",
            "i9",
            "zz",
            (loja("9", "i9"),),
            "a",
        ),
        (
            [conta("1", "ml", "a", integration="i1"), conta("2", "ml", "b")],
            "ml",
            "i1",
            "b",
            (),
            "a",
        ),
        # A conta ativa vem antes da arquivada.
        (
            [
                conta("1", "ml", "velha", code="9", archived=True),
                conta("2", "ml", "nova", code="9"),
            ],
            "ml",
            "9",
            "zz",
            (),
            "nova",
        ),
        # Duas contas para o mesmo código: não se adivinha, vale o passo seguinte...
        (
            [conta("1", "ml", "a", code="9"), conta("2", "ml", "b", code="9")],
            "ml",
            "9",
            "ML B",
            (),
            "b",
        ),
        # ... e, sem ele, fica o nome de antes.
        (
            [conta("1", "ml", "a", code="9"), conta("2", "ml", "b", code="9")],
            "ml",
            "9",
            "zz",
            (),
            "zz",
        ),
        # Sem conta que case: outra plataforma, outro nome, Cadastros vazio. O nome de hoje, igual.
        (CADASTRO, "shopee", SEM_CONTA, "Shopee KFA.", (), "Shopee KFA."),
        ([conta("1", "shopee", "eron")], "ml", "x", "eron ", (), "eron "),
        ([], "ml", "x", "ML X", (), "ML X"),
    ],
)
def test_a_regra_da_conta(contas, channel_, store, name, lojas, esperado):
    assert regra(contas, channel_, store, name, lojas) == esperado


def test_uma_copia_de_antes_sem_o_codigo_nao_quebra():
    """Na publicação, até a 1ª cópia nova, `contas_cadastro` vem sem `bling_store_id`."""
    antes = [{k: v for k, v in c.items() if k != "bling_store_id"} for c in CADASTRO]
    assert regra(antes, "temu", TEMU_ERON, "Temu Eron") == "eron"
    assert regra(antes, "shopee", ATLAS, "Atlas", (loja(ATLAS_CODE, ATLAS),)) == "Atlas"
    # Uma montagem sem o Cadastros (nem a chave): o nome de antes.
    assert store_sales_filtros._conta({"by_code": {}}, "ml", "55", "ML X")[0] == "ML X"


# ---------------------------------------------------------------- a lista e o menu


def test_a_coluna_mostra_o_nome_do_cadastro_e_o_resto_fica_igual(pedidos):
    antes = lista(pedidos)
    assert contas_da_lista(antes)["PO-1"] == "Temu Eron", "sem o Cadastros, o nome de hoje"
    reference(pedidos, "contas_cadastro", CADASTRO)
    depois = lista(pedidos)
    assert contas_da_lista(depois) == {
        "PO-1": "eron",
        "S-ATLAS": "jlas",
        "2001": "fiore",
        "2002": "fiore",
        "2003": "eron2",
        "C-1": "poofy",
        "S-KFA": "Shopee KFA.",
    }
    # Só o nome mostrado: os mesmos pedidos, na mesma ordem, com o `store` e tudo o mais de antes.
    assert depois["total"] == antes["total"] == 7

    def sem_conta(reply):
        return [{k: v for k, v in s.items() if k != "conta"} for s in reply["items"]]

    assert sem_conta(depois) == sem_conta(antes)
    assert [s["store"] for s in depois["items"]][:2] == ["Temu Eron", "Atlas"]
    for chave in ("contagens", "situations", "plataformas_cadastro", "equipes_cadastro"):
        assert depois[chave] == antes[chave]
    assert {k: v for k, v in depois["opcoes"].items() if k != "contas"} == {
        k: v for k, v in antes["opcoes"].items() if k != "contas"
    }


def test_a_busca_e_a_equipe_nao_mudam(pedidos):
    reference(pedidos, "contas_cadastro", CADASTRO)
    assert numbers(lista(pedidos, {"q": "temu eron"})) == ["PO-1"]
    assert numbers(lista(pedidos, {"q": "atlas"})) == ["S-ATLAS"]
    assert lista(pedidos)["opcoes"]["equipes"] == [], "a conta sem equipe não dá equipe"


def test_o_menu_contas_tem_o_nome_do_cadastro_em_az_e_uma_opcao_por_conta(pedidos):
    assert len(lista(pedidos)["opcoes"]["contas"]) == 7
    reference(pedidos, "contas_cadastro", CADASTRO)
    reply = lista(pedidos)
    assert menu(reply) == [
        ("Carrefour", "poofy"),
        ("ML", "eron2"),
        ("ML", "fiore"),
        ("Shopee", "jlas"),
        ("Shopee", "Shopee KFA."),
        ("Temu", "eron"),
    ]
    fiore = next(c for c in reply["opcoes"]["contas"] if c["nome"] == "fiore")
    assert fiore["lojas"] == sorted([FIORE, FIOREE]) and fiore["store_id"] == fiore["lojas"][0]
    jlas = next(c for c in reply["opcoes"]["contas"] if c["nome"] == "jlas")
    assert (jlas["channel"], jlas["store_id"], jlas["lojas"]) == ("shopee", ATLAS, [ATLAS])


def test_a_opcao_filtra_as_duas_lojas_da_mesma_conta(pedidos):
    reference(pedidos, "contas_cadastro", CADASTRO)
    # A da opção, e também a outra loja: uma aba aberta antes, ou um filtro já marcado pela "ML
    # Fioree", continua achando os pedidos, nunca uma lista vazia.
    for store in (FIORE, FIOREE):
        body = {"contas": [{"channel": "ml", "store_id": store}]}
        reply = lista(pedidos, body)
        assert numbers(reply) == ["2001", "2002"] and reply["total"] == 2
        with pedidos.connection() as db:
            assert [r["number"] for r in store_sales_filtros.filtered(db, body)] == ["2001", "2002"]
    # As outras, cada uma os seus; nada marcado = nenhum pedido; loja que não existe = nenhum.
    um = {"contas": [{"channel": "shopee", "store_id": ATLAS}]}
    assert numbers(lista(pedidos, um)) == ["S-ATLAS"]
    assert lista(pedidos, {"contas": []})["total"] == 0
    assert lista(pedidos, {"contas": [{"channel": "ml", "store_id": "x"}]})["total"] == 0
    # A mesma chave em outra plataforma não entra junto.
    assert lista(pedidos, {"contas": [{"channel": "shopee", "store_id": FIOREE}]})["total"] == 0


def test_contas_de_mesmo_nome_em_plataformas_diferentes_e_lojas_sem_conta_nao_se_juntam(erp):
    catalog(erp)
    for n, (canal, store, nome) in enumerate(
        [
            ("ml", "i1", "Poofy"),
            ("shopee", "i2", " Poofy"),
            ("shopee", "901", "Sem cadastro"),
            ("shopee", "902", "Sem cadastro"),
        ]
    ):
        account(erp, canal, store, nome)
        status = "paid" if canal == "ml" else "READY_TO_SHIP"
        sale(erp, canal, store, f"N{n}", status, [("a001.pi", 1)])
    reference(erp, "contas_cadastro", [conta("1", "ml", "poofy"), conta("2", "shopee", "poofy")])
    reply = lista(erp)
    assert menu(reply) == [
        ("ML", "poofy"),
        ("Shopee", "poofy"),
        ("Shopee", "Sem cadastro"),
        ("Shopee", "Sem cadastro"),
    ]
    assert numbers(lista(erp, {"contas": [{"channel": "ml", "store_id": "i1"}]})) == ["N0"]
    assert numbers(lista(erp, {"contas": [{"channel": "shopee", "store_id": "901"}]})) == ["N2"]


def test_mudar_o_nome_no_cadastro_muda_as_linhas_ja_montadas(pedidos):
    """As linhas ficam guardadas entre as leituras: o nome novo tem de chegar a todas."""
    reference(pedidos, "contas_cadastro", CADASTRO)
    assert contas_da_lista(lista(pedidos))["PO-1"] == "eron"
    trocado = [{**c, "name": "eron novo"} if c["id"] == "c04" else c for c in CADASTRO]
    reference(pedidos, "contas_cadastro", trocado)
    reply = lista(pedidos)
    assert contas_da_lista(reply)["PO-1"] == "eron novo"
    assert ("Temu", "eron novo") in menu(reply) and ("Temu", "eron") not in menu(reply)


def test_o_pedido_antigo_da_copia_tambem_tem_o_nome_do_cadastro(erp):
    """Os pedidos de 180 dias que o ERP não leu na loja (bling_old_orders), pelo código da loja."""
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE bling_channel_copy (id INTEGER PRIMARY KEY, data TEXT, seen_at TEXT)"
        )
        for code, nome, tipo in (
            (206288703, "Temu ATV", "Temu"),
            (int(SEM_CONTA), "Shopee KFA.", "Shopee"),
        ):
            data = json.dumps({"id": code, "descricao": nome, "tipo": tipo})
            db.execute("INSERT INTO bling_channel_copy VALUES (?,?,?)", (code, data, "x"))
    read(
        erp,
        [raw("PO-9", "280000", store="206288703"), raw("251201X", "280001", store=SEM_CONTA)],
    )
    assert contas_da_lista(lista(erp)) == {"PO-9": "Temu ATV", "251201X": "Shopee KFA."}
    reference(erp, "contas_cadastro", [conta("1", "temu", "atv", code="206288703")])
    assert contas_da_lista(lista(erp)) == {"PO-9": "atv", "251201X": "Shopee KFA."}


def test_com_cerca_o_menu_e_so_do_que_a_pessoa_ve(pedidos):
    reference(pedidos, "contas_cadastro", CADASTRO)
    reference(pedidos, "teams", [{"id": FIORE, "team": "1"}, {"id": ATLAS, "team": "2"}])
    reply = lista(pedidos, {"cerca": {"equipes": ["2"]}})
    assert menu(reply) == [("Shopee", "jlas")] and numbers(reply) == ["S-ATLAS"]
    # O filtro por uma conta de fora da cerca não abre nada.
    fora = {"cerca": {"equipes": ["2"]}, "contas": [{"channel": "ml", "store_id": FIORE}]}
    assert lista(pedidos, fora)["total"] == 0


# ---------------------------------------------------------------- o Excel


def test_o_excel_tem_o_mesmo_nome_e_o_filtro_da_tela(pedidos):
    reference(pedidos, "contas_cadastro", CADASTRO)

    def planilha(body):
        with pedidos.connection() as db:
            content, _ = store_sales_excel.workbook(
                db, {"colunas": ["plataforma", "conta"], **body}
            )
        return sheet_of(content)

    assert planilha({}) == [
        ["Pedido marketplace", "Plataforma", "Conta"],
        ["PO-1", "Temu", "eron"],
        ["S-ATLAS", "Shopee", "jlas"],
        ["2001", "ML", "fiore"],
        ["2002", "ML", "fiore"],
        ["2003", "ML", "eron2"],
        ["C-1", "Carrefour", "poofy"],
        ["S-KFA", "Shopee", "Shopee KFA."],
    ]
    # A opção "fiore" do filtro leva as duas lojas, como na tela.
    filtrada = planilha({"contas": [{"channel": "ml", "store_id": FIOREE}]})
    assert [linha[0] for linha in filtrada[1:]] == ["2001", "2002"]
    # Os marcados seguem pela loja do pedido (a chave da venda não mudou).
    marcado = {"marcados": [{"channel": "ml", "store_id": FIOREE, "number": "2002"}]}
    assert planilha(marcado)[1:] == [["2002", "ML", "fiore"]]
