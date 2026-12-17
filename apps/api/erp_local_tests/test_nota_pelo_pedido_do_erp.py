"""A fila de nota e etiqueta do DaVinci em cima do pedido servido pelo ERP (07/12/2026, Marco:
"testa").

Nota e etiqueta não saem do Bling principal: o DaVinci monta a venda avulsa (services/nf_emissao*)
e um executor a importa no UpSeller (.xlsx) ou no Bling avulso do faturador (.csv). O que esse fluxo
usa do Bling principal é o pedido: a cópia dele (`bling_orders`, services/bling_orders), o comprador
lido na hora (`client.get_order`, nf_emissao_gerar._extrair_destinatario) e a gravação de observação
e de situação. Depois da troca o pedido é o do ERP, servido pela API compatível.

Aqui o pedido nasce da venda lida da loja, o cliente de verdade do DaVinci o lê do ERP e o código do
próprio DaVinci, no processo dele, monta a cópia, o comprador e os dois arquivos. Sem banco do
DaVinci: a junção com a loja (`store_info.bling_store_id = bling_orders.loja`) é conferida pelo
código da loja que o pedido leva.
"""

# ruff: noqa: F811 - the fixtures come from test_bling_compat and test_native_ingest

import json
import os
import subprocess
import sys
from pathlib import Path

from test_bling_compat import bling, client, go  # noqa: F401 - fixtures
from test_cancelamento_da_loja import nasce
from test_native_ingest import ML_STORE, ml_account  # noqa: F401 - fixture

LOJA_NO_BLING = 204000111

DAVINCI = r"""
import io, json, sys
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

from openpyxl import load_workbook

from app.services import bling_orders, nf_emissao, nf_relatorio, nf_upseller
from app.services import nf_emissao_gerar as gerar
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes

order = json.load(sys.stdin)
copia = [
    bling_orders._row_from_item(order, item, item_index=i, store_id=None)
    for i, item in enumerate(order.get("itens") or [])
]
cab = copia[0]
comprador = gerar._extrair_destinatario(order)
base = {
    "numero": cab["numero"],
    "data": cab["data"],
    "nome_destinatario": cab["nome_destinatario"],
    "cep_destino": cab["cep_destino"],
    "endereco_destino": cab["endereco_destino"],
    "numero_destino": cab["numero_destino"],
    "complemento_destino": cab["complemento_destino"],
    "bairro_destino": gerar._bairro_sefaz(cab["bairro_destino"]),
    "cidade_destino": cab["cidade_destino"],
    "uf_destino": cab["uf_destino"],
    "documento": cab["documento_destinatario"],
    "loja": "conta de teste",
    "observacao": None,
}
base.update({k: v for k, v in comprador.items() if v})  # nf_emissao_gerar._montar_info
info = nf_relatorio.PedidoInfo(**base)
itens = [
    nf_emissao.ItemPedido(
        sku=r["item_codigo"],
        nome=r["item_descricao"],
        quantidade=int(r["item_quantidade"] or 0),
        valor_unitario=Decimal(str(r["itemvalor"])),
    )
    for r in copia
]
# As regras como estão em produção: "upseller 2%" (29 lojas) e "bling 100%" (16 lojas).
upseller = SimpleNamespace(
    nf_cheia=False, percentual=Decimal("2"), sku_fonte="e3", nome_fonte=None, ncm=None
)
avulso = SimpleNamespace(
    nf_cheia=True, percentual=None, sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10"
)
linhas = nf_emissao.transformar_pedido(upseller, itens)
skus = nf_upseller.skus_para_itens([None] * len(linhas), catalogo_mala=False)
xlsx = nf_upseller.montar_xlsx(
    nf_upseller.LOJA_AVULSA, [(info, [replace(l, sku=s) for l, s in zip(linhas, skus)])]
)
folha = load_workbook(io.BytesIO(xlsx)).active
nomes, dados = [c.value for c in folha[3]], [c.value for c in folha[4]]
csv = nf_relatorio.montar_csv([(info, nf_emissao.transformar_pedido(avulso, itens))])
texto = "Sem estoque — saldo negativo: demo.aparelho"
campos = (
    "bling_id numero numeroloja loja situacao total item_codigo item_quantidade itemvalor "
    "nome_destinatario documento_destinatario cep_destino endereco_destino numero_destino "
    "bairro_destino cidade_destino uf_destino"
).split()
print(
    json.dumps(
        {
            "copia": {k: cab[k] for k in campos},
            "comprador": comprador,
            "upseller": {str(n): v for n, v in zip(nomes, dados) if n and v not in (None, "")},
            "bling_csv": csv.decode("utf-8-sig").splitlines(),
            "observacao": build_observacoes_put_body(
                order, compose_observacoes(order.get("observacoes"), texto)
            ),
        },
        default=str,
        ensure_ascii=False,
    )
)
"""


def davinci(order):
    """O que o código do próprio DaVinci faz com o pedido, no processo dele."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", DAVINCI],
        input=json.dumps(order),
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])},
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def loja_com_codigo(erp, codigo=LOJA_NO_BLING):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_policies VALUES ('ml',?,'active',?,?)",
            (ML_STORE, json.dumps({"source_profile": {"bling_store_id": str(codigo)}}), erp.now()),
        )


def pedido_no_davinci(client, externo):
    achado = go(client.list_pedidos_vendas(numeros_lojas=[externo]))[0]
    return go(client.get_order(achado["id"]))


def test_o_pedido_do_erp_tem_tudo_que_a_nota_e_a_etiqueta_leem(ml_account, client):
    erp = ml_account
    loja_com_codigo(erp)
    nasce(erp, "A1")
    order = pedido_no_davinci(client, "A1")
    visto = davinci(order)
    # A cópia do pedido no DaVinci (bling_orders): o que a fila, a nota e o casamento da etiqueta
    # leem. `loja` é a chave da junção com store_info, que dá o faturador e a etiqueta da conta.
    assert visto["copia"] == {
        "bling_id": order["id"],
        "numero": str(order["numero"]),
        "numeroloja": "A1",
        "loja": str(LOJA_NO_BLING),
        "situacao": "6",
        "total": 10.0,
        "item_codigo": "demo.aparelho",
        "item_quantidade": 1,
        "itemvalor": 10.0,
        "nome_destinatario": "Ana Souza",
        "documento_destinatario": "52998224725",
        "cep_destino": "30110000",
        "endereco_destino": "Rua Exemplo",
        "numero_destino": "20",
        "bairro_destino": "Centro",
        "cidade_destino": "Belo Horizonte",
        "uf_destino": "MG",
    }
    # O comprador que a geração da nota lê na hora (client.get_order): tudo que a NF-e exige.
    assert visto["comprador"] == {
        "documento": "52998224725",
        "tipo_pessoa": "F",
        "nome_destinatario": "Ana Souza",
        "endereco_destino": "Rua Exemplo",
        "numero_destino": "20",
        "complemento_destino": None,
        "bairro_destino": "Centro",
        "cidade_destino": "Belo Horizonte",
        "uf_destino": "MG",
        "cep_destino": "30110000",
    }


def test_os_dois_arquivos_da_venda_avulsa_saem_do_pedido_do_erp(ml_account, client):
    erp = ml_account
    loja_com_codigo(erp)
    nasce(erp, "A1")
    order = pedido_no_davinci(client, "A1")
    visto = davinci(order)
    # UpSeller ("upseller 2%"): SKU genérico do catálogo de lá e 2% do valor.
    linha = visto["upseller"]
    assert linha["Nº do Pedido da Loja*"] == str(order["numero"])
    assert linha["Necessita Emitir NF-e*"] == "Sim"
    assert linha["Nome do Destinatário (Obrigatório para NF-e)"] == "Ana Souza"
    assert linha["Tipo de Tributação (Obrigatório para NF-e)"] == "CPF"
    assert linha["Número de Tributação (Obrigatório para NF-e)"] == "52998224725"
    assert linha["CEP (Obrigatório para NF-e)"] == "30110000"
    assert linha["Estado (Obrigatório para NF-e)"] == "Minas Gerais"
    assert linha["Cidade (Obrigatório para NF-e)"] == "Belo Horizonte"
    assert linha["Bairro (Obrigatório para NF-e)"] == "Centro"
    assert (linha["Endereço 1"], linha["Número"]) == ("Rua Exemplo", "20")
    assert (linha["SKU*"], linha["Quantidade*"], linha["Preço Unitário* "]) == ("e3", 1, 0.2)
    # Bling avulso do faturador ("bling 100%"): o código e o valor reais da venda.
    cabecalho, venda = (
        [campo.strip('"') for campo in texto.split(";")] for texto in visto["bling_csv"]
    )
    csv = dict(zip(cabecalho, venda, strict=True))
    assert csv["Número pedido"] == str(order["numero"])
    assert (csv["Nome Comprador"], csv["CPF/CNPJ Comprador"]) == ("Ana Souza", "52998224725")
    assert (csv["Endereço Comprador"], csv["Número Comprador"]) == ("Rua Exemplo", "20")
    assert (csv["Bairro Comprador"], csv["CEP Comprador"]) == ("Centro", "30110000")
    assert (csv["Cidade Comprador"], csv["UF Comprador"]) == ("Belo Horizonte", "MG")
    assert (csv["SKU"], csv["Quantidade"], csv["Valor Unitário"]) == (
        "demo.aparelho",
        "1,00",
        "10,00",
    )
    assert csv["Nome Entrega"] == "Ana Souza" and csv["CEP Entrega"] == "30110000"


def test_a_fila_grava_a_observacao_e_a_situacao_no_pedido_do_erp(ml_account, client):
    """O "sem estoque" do enfileirador: observação no pedido e Aguardando Cancelamento; e a
    etiqueta pronta: Em digitação. O corpo da observação é o que o código do DaVinci monta."""
    erp = ml_account
    loja_com_codigo(erp)
    nasce(erp, "A1")
    order = pedido_no_davinci(client, "A1")
    go(client.update_order(order["id"], davinci(order)["observacao"]))
    depois = go(client.get_order(order["id"]))
    assert depois["observacoes"].endswith("Sem estoque — saldo negativo: demo.aparelho")
    assert depois["itens"] == order["itens"] and depois["total"] == order["total"]
    assert depois["situacao"]["id"] == 6
    assert go(client.update_order_situacao(order["id"], 83955)) is True
    assert go(client.get_order(order["id"]))["situacao"]["id"] == 83955
    nasce(erp, "A2")
    outro = pedido_no_davinci(client, "A2")
    assert go(client.update_order_situacao(outro["id"], 21)) is True
    assert go(client.get_order(outro["id"]))["situacao"]["id"] == 21


def lista_de_lojas_do_davinci(erp, *lojas):
    """A lista de lojas do DaVinci lida pelo ERP (reference.py): integração e código."""
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL, "
            "search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        for n, (integracao, codigo) in enumerate(lojas):
            row = {"id": f"s{n}", "integration_id": integracao, "bling_store_id": codigo}
            db.execute(
                "INSERT OR REPLACE INTO reference_rows VALUES ('stores',?,?,'')",
                (row["id"], json.dumps(row)),
            )


def politica(erp, canal, conta, **dados):
    with erp.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO store_policies VALUES (?,?,'identity_review',?,?)",
            (canal, conta, json.dumps(dados), erp.now()),
        )


def test_o_pedido_leva_o_codigo_da_loja_mesmo_sem_ele_no_registro_da_conta(ml_account, client):
    """A nota acha o faturador pela loja do pedido (store_info.bling_store_id = bling_orders.loja).
    Em 07/12/2026, 14 das 66 contas não tinham o código no registro do ERP e o pedido delas
    chegaria ao DaVinci com a loja 0: 5 adotadas do DaVinci (ML atlas, ML fiore, e a VR na Amazon,
    Shopee e TikTok), que têm o código na lista de lojas do DaVinci; 5 lidas pela cópia do Bling
    (Temu e ML Fioree), guardadas pelo próprio código; 4 sem código em lugar nenhum."""
    from app.erp_local.bling_compat import store_code

    erp = ml_account
    nasce(erp, "A1")
    assert davinci(pedido_no_davinci(client, "A1"))["copia"]["loja"] == "0"  # ninguém sabe
    # Conta adotada do DaVinci: guardada pela integração de lá.
    politica(erp, "ml", ML_STORE, adopted_from_davinci=True, name="atlas")
    lista_de_lojas_do_davinci(erp, (ML_STORE, "206365164"), ("outra-integracao", "205857216"))
    copia = davinci(pedido_no_davinci(client, "A1"))["copia"]
    assert copia["loja"] == "206365164" and copia["numeroloja"] == "A1"
    # O código do registro da conta, quando existe, é o que vale.
    loja_com_codigo(erp)
    assert davinci(pedido_no_davinci(client, "A1"))["copia"]["loja"] == str(LOJA_NO_BLING)
    politica(erp, "temu", "205925390", copied_from_bling=True, name="Temu Barbosa")
    politica(erp, "magalu", "sem-codigo", active=True, candidate_bling_ids=[])
    lista_de_lojas_do_davinci(erp, ("duas", "1"), ("duas", "2"), ("sem-codigo", None))
    with erp.connection() as db:
        assert store_code(db, "temu", "205925390") == 205925390  # lida pela cópia do Bling
        assert store_code(db, "bling", "206343613") == 206343613  # a cópia do dia da troca
        assert store_code(db, "bling", "manual") == 0
        assert store_code(db, "magalu", "sem-codigo") == 0
        assert store_code(db, "ml", "duas") == 0  # dois códigos para a mesma integração: nenhum


def contas_do_cadastro(erp, *contas):
    """A cópia do Cadastros › Contas lida pelo ERP (reference.py, "contas_cadastro")."""
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reference_rows (kind TEXT, id TEXT, data TEXT NOT NULL, "
            "search TEXT NOT NULL, PRIMARY KEY(kind,id))"
        )
        db.execute("DELETE FROM reference_rows WHERE kind='contas_cadastro'")
        for n, conta in enumerate(contas):
            row = {
                "id": f"c{n}",
                "platform": "ml",
                "name": "",
                "integration_id": None,
                "bling_store_id": None,
                "archived": False,
                **conta,
            }
            db.execute(
                "INSERT INTO reference_rows VALUES ('contas_cadastro',?,?,'')",
                (row["id"], json.dumps(row)),
            )


def test_m1005_a_conta_sem_codigo_e_achada_pelo_cadastro_e_pelo_numero_proprio(ml_account):
    """M-1005 (17/12/2026): depois dos 5 casos de antes, a chave numérica da conta adotada do
    UpSeller; a conta do Cadastros › Contas pela integração e, sem ela, pela plataforma + nome; e só
    no fim o número próprio (codigo_vinculo) da conta achada. O código de verdade sempre ganha;
    dois valores diferentes = 0. Nada é gravado (bling_store_id fica como está)."""
    from app.erp_local.bling_compat import store_code

    erp = ml_account
    vinculo, outro = "800000000000007", "800000000000008"
    # Conta UpSeller com chave numérica (Shein KFA): a chave é o código.
    politica(erp, "shein", "204808793", adopted_from_upseller=True, name="Shein KFA")
    # UpSeller com chave que não é número: segue para as outras fontes.
    politica(erp, "temu", "temu-loja", adopted_from_upseller=True, name="Temu Barbosa")
    politica(erp, "ml", "integ-1", adopted_from_davinci=True, name="atlas")
    politica(erp, "ml", "integ-2", adopted_from_davinci=True, name="ML Fiore")
    politica(erp, "ml", "integ-3", adopted_from_davinci=True, name="duas")
    politica(erp, "ml", "integ-4", adopted_from_davinci=True, name="vr")
    lista_de_lojas_do_davinci(erp, ("integ-sem", None))
    with erp.connection() as db:
        assert store_code(db, "shein", "204808793") == 204808793
        assert store_code(db, "temu", "temu-loja") == 0  # sem cópia do cadastro: como antes
        assert store_code(db, "ml", "integ-1") == 0
    contas_do_cadastro(
        erp,
        # Pela integração, com o código da loja.
        {
            "integration_id": "integ-1",
            "name": "atlas",
            "bling_store_id": "206365164",
            "codigo_vinculo": vinculo,
        },
        # Pelo nome ("ML Fiore" = a Conta "fiore" do ml), sem código: o número próprio.
        {"name": "fiore", "codigo_vinculo": outro},
        # Dois números para o mesmo nome: nenhum.
        {"name": "duas", "codigo_vinculo": "800000000000010"},
        {"name": "duas", "codigo_vinculo": "800000000000011"},
        # A arquivada só vale sem a ativa.
        {"name": "vr", "codigo_vinculo": "800000000000012"},
        {"name": "vr", "codigo_vinculo": "800000000000013", "archived": True},
        # Temu pelo nome (a chave da UpSeller não é número), com código de verdade.
        {
            "platform": "temu",
            "name": "barbosa",
            "bling_store_id": "205925390",
            "codigo_vinculo": "800000000000014",
        },
    )
    with erp.connection() as db:
        # Conta achada pela cópia (integração): o código de verdade ganha do número próprio.
        assert store_code(db, "ml", "integ-1") == 206365164
        # Conta achada pelo nome, sem código: o número próprio.
        assert store_code(db, "ml", "integ-2") == int(outro)
        assert store_code(db, "temu", "temu-loja") == 205925390
        assert store_code(db, "ml", "integ-3") == 0
        assert store_code(db, "ml", "integ-4") == 800000000000012
        # Os 5 de antes seguem.
        assert store_code(db, "shein", "204808793") == 204808793
        assert store_code(db, "bling", "manual") == 0
        assert store_code(db, "ml", "sem-politica") == 0
    # Conta ligada pela integração sem código e, com o mesmo nome, outra (arquivada) com código:
    # vale a ligada, como na Pedidos (_na_conta); o código da outra conta não é emprestado.
    politica(erp, "ml", "integ-5", adopted_from_davinci=True, name="eron")
    contas_do_cadastro(
        erp,
        {"integration_id": "integ-5", "name": "eron", "codigo_vinculo": vinculo},
        {"name": "eron", "bling_store_id": "206288707", "codigo_vinculo": outro, "archived": True},
    )
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-5") == int(vinculo)
    # Sem a ligada, a mesma arquivada achada pelo nome dá o código de verdade dela.
    politica(erp, "ml", "integ-6", adopted_from_davinci=True, name="eron")
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-6") == 206288707
    # Só a ligada, sem código: o número dela. Dois códigos na mesma integração: nenhum.
    contas_do_cadastro(erp, {"integration_id": "integ-5", "codigo_vinculo": vinculo})
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-5") == int(vinculo)
    contas_do_cadastro(
        erp,
        {"integration_id": "integ-5", "bling_store_id": "1", "codigo_vinculo": vinculo},
        {"integration_id": "integ-5", "bling_store_id": "2", "codigo_vinculo": outro},
    )
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-5") == 0
    # A lista de lojas do DaVinci (o código de verdade) vem antes da cópia do cadastro.
    lista_de_lojas_do_davinci(erp, ("integ-5", "205857216"))
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-5") == 205857216
    # A cópia de antes da M-1005 (sem codigo_vinculo): 0, como antes.
    contas_do_cadastro(erp, {"integration_id": "integ-6"})
    politica(erp, "ml", "integ-6", adopted_from_davinci=True, name="nova")
    with erp.connection() as db:
        assert store_code(db, "ml", "integ-6") == 0
        assert (
            db.execute(
                "SELECT count(*) FROM store_policies WHERE data LIKE '%8000000000000%'"
            ).fetchone()[0]
            == 0
        ), "nada gravado"


def test_a_copia_do_dia_da_troca_guarda_o_pedido_na_conta_da_loja(ml_account, client):
    """A conta sem o código no registro também é achada pelo código que o pedido do Bling traz; a
    loja lida duas vezes (pela conta e pela cópia do Bling) fica com a conta."""
    from test_cutover import raw_order

    from app.erp_local import cutover
    from app.erp_local.bling_compat import local_id

    erp = ml_account
    politica(erp, "ml", ML_STORE, adopted_from_davinci=True, name="fiore")
    politica(erp, "ml", "206368117", copied_from_bling=True, name="ML Fioree")
    lista_de_lojas_do_davinci(erp, (ML_STORE, "206368117"))
    feito = cutover.import_open_orders(
        erp,
        [raw_order(555, loja={"id": 206368117}), raw_order(556, loja={"id": 777})],
        depot="geral",
    )
    assert feito["imported"] == 2 and feito["blocked"] == []
    with erp.connection() as db:
        guardado = {
            numero: (data["channel"], data["store"])
            for numero in (555, 556)
            for _row, data in [erp.document(db, local_id(db, "order", numero), "order")]
        }
    assert guardado == {555: ("ml", ML_STORE), 556: ("bling", "777")}
    assert go(client.get_order(555))["loja"]["id"] == 206368117
    assert go(client.get_order(556))["loja"]["id"] == 777
