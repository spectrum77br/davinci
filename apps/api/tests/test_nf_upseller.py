"""Camada de ARQUIVO da emissão pelo UPSELLER (Fase 3a-4).

`nf_upseller.montar_xlsx(loja_nome, pedidos)` monta o .xlsx no template do
Upseller (aba `order_`, 44 colunas): linhas 1-3 são o cabeçalho do modelo e da
linha 4 em diante um item por linha. O destinatário (obrigatório pra NF-e) só
vai na 1ª linha de cada pedido — o Upseller unifica os itens pelo par Nome da
Loja + Nº do Pedido.
"""

from __future__ import annotations

import io
from dataclasses import replace
from decimal import Decimal

from openpyxl import load_workbook

from app.services import nf_upseller
from app.services.nf_emissao import NfLinha
from app.services.nf_relatorio import PedidoInfo

_HEADERS = nf_upseller._HEADERS


def _c(ws, row: int, header: str):
    return ws.cell(row=row, column=_HEADERS.index(header) + 1).value


def _pedido() -> tuple[PedidoInfo, list[NfLinha]]:
    info = PedidoInfo(
        numero="830001",
        data=None,
        nome_destinatario="Cleso Menezes",
        cep_destino="30570050",
        endereco_destino="Rua Emídio Beruto",
        numero_destino="30",
        complemento_destino="Apto 2",
        bairro_destino="Cinquentenário",
        cidade_destino="Belo Horizonte",
        uf_destino="MG",
        documento="12345678901",
        tipo_pessoa="F",
        telefone="31999990000",
    )
    linhas = [
        NfLinha(sku="a001", nome="embalagem", ncm=None,
                quantidade=2, valor_unitario=Decimal("161.00"), valor_total=Decimal("322.00")),
        NfLinha(sku="a002", nome="capa", ncm=None,
                quantidade=1, valor_unitario=Decimal("50.00"), valor_total=Decimal("50.00")),
    ]
    return info, linhas


def test_xlsx_cabecalho_no_template():
    xlsx = nf_upseller.montar_xlsx("Loja Avulsa", [_pedido()])
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb.active
    assert ws.title == "order_"
    # linha 3 = os nomes dos campos que o Upseller casa (verbatim, na ordem).
    header = [ws.cell(row=3, column=i + 1).value for i in range(len(_HEADERS))]
    assert header == _HEADERS


def test_xlsx_primeira_linha_traz_destinatario():
    xlsx = nf_upseller.montar_xlsx("Loja Avulsa", [_pedido()])
    ws = load_workbook(io.BytesIO(xlsx)).active
    # dados começam na linha 4 (1ª linha do pedido)
    assert _c(ws, 4, "Nome da Loja*") == "Loja Avulsa"
    assert _c(ws, 4, "Nº do Pedido da Loja*") == "830001"
    assert _c(ws, 4, "Necessita Emitir NF-e*") == "Sim"
    assert _c(ws, 4, "SKU*") == "a001"
    # quantidade/preço são células NUMÉRICAS (texto BR é rejeitado no import)
    assert _c(ws, 4, "Quantidade*") == 2
    assert _c(ws, 4, "Preço Unitário* ") == 161.0
    assert _c(ws, 4, "Método de Pagamento") == "Dinheiro"
    # destinatário (obrigatório pra NF-e) na 1ª linha
    assert _c(ws, 4, "Nome do Destinatário (Obrigatório para NF-e)") == "Cleso Menezes"
    assert _c(ws, 4, "Tipo de Tributação (Obrigatório para NF-e)") == "CPF"
    assert _c(ws, 4, "Número de Tributação (Obrigatório para NF-e)") == "12345678901"
    assert _c(ws, 4, "CEP (Obrigatório para NF-e)") == "30570050"
    # UF vira nome por extenso
    assert _c(ws, 4, "Estado (Obrigatório para NF-e)") == "Minas Gerais"
    assert _c(ws, 4, "Cidade (Obrigatório para NF-e)") == "Belo Horizonte"
    assert _c(ws, 4, "Bairro (Obrigatório para NF-e)") == "Cinquentenário"
    assert _c(ws, 4, "Número") == "30"
    assert _c(ws, 4, "Endereço 1") == "Rua Emídio Beruto"
    assert _c(ws, 4, "Endereço 2") == "Apto 2"
    assert _c(ws, 4, "Nº de Celular") == "31999990000"


def test_xlsx_observacao_duimp_em_todas_as_linhas_do_pedido():
    """A DUIMP do produto importado vai na coluna "Observação" — o Upseller
    joga esse texto nas Informações Complementares da NF-e. Vai em TODAS as
    linhas do pedido (o Upseller unifica pelo par loja+pedido)."""
    info, linhas = _pedido()
    duimp = "produto importado pela duimp 26BR0001398015-8"
    info = replace(info, observacao=duimp)
    ws = load_workbook(io.BytesIO(nf_upseller.montar_xlsx("Loja", [(info, linhas)]))).active
    assert _c(ws, 4, "Observação") == duimp
    assert _c(ws, 5, "Observação") == duimp


def test_xlsx_sem_observacao_deixa_coluna_vazia():
    ws = load_workbook(io.BytesIO(nf_upseller.montar_xlsx("Loja", [_pedido()]))).active
    assert not _c(ws, 4, "Observação")


def test_xlsx_itens_seguintes_com_destinatario():
    xlsx = nf_upseller.montar_xlsx("Loja Avulsa", [_pedido()])
    ws = load_workbook(io.BytesIO(xlsx)).active
    # 2ª linha do pedido (linha 5): SKU/qtd/preço presentes E o destinatário
    # repetido — com "Necessita Emitir NF-e = Sim" o Upseller exige os campos do
    # destinatário em todas as linhas e rejeita o pedido com a 2ª linha vazia
    # (08/09/2026, pedidos 294746/294869/294963).
    assert _c(ws, 5, "Nome da Loja*") == "Loja Avulsa"
    assert _c(ws, 5, "Nº do Pedido da Loja*") == "830001"
    assert _c(ws, 5, "SKU*") == "a002"
    assert _c(ws, 5, "Quantidade*") == 1
    assert _c(ws, 5, "Preço Unitário* ") == 50.0
    dest = "Nome do Destinatário (Obrigatório para NF-e)"
    assert _c(ws, 5, dest) == _c(ws, 4, dest)
    assert _c(ws, 5, "CEP (Obrigatório para NF-e)") == _c(ws, 4, "CEP (Obrigatório para NF-e)")
    assert _c(ws, 5, "Método de Pagamento") == _c(ws, 4, "Método de Pagamento")


def test_endereco_sem_pontuacao_final():
    """A Temu manda o endereço com vírgula sobrando no fim ("Rua Tucuna,") —
    no avulso manual do 309594 (18/11) ela foi tirada à mão. Só o FIM sai."""
    f = nf_upseller.endereco_sem_pontuacao_final
    assert f("Rua Tucuna,") == "Rua Tucuna"
    assert f("Rua Tucuna;") == "Rua Tucuna"
    assert f("  Rua Tucuna , ; ") == "Rua Tucuna"
    assert f("Rua A, Bloco 2") == "Rua A, Bloco 2"  # vírgula do meio fica
    assert f("Av. Brasil") == "Av. Brasil"
    assert f("Rua Sto.") == "Rua Sto."  # ponto de abreviatura não é sobra
    assert f(None) == ""
    assert f(",") == ""


def test_xlsx_endereco_temu_sem_virgula_final_e_resto_intacto():
    """No arquivo, só a coluna Endereço 1 perde a vírgula do fim: complemento,
    bairro, cidade e nome seguem exatamente como vieram (mesmo com vírgula)."""
    info, linhas = _pedido()
    info = replace(
        info,
        endereco_destino="Rua Tucuna,",
        complemento_destino="Casa 2,",
        bairro_destino="Perdizes,",
        nome_destinatario="Silva, Maria",
    )
    ws = load_workbook(io.BytesIO(nf_upseller.montar_xlsx("Loja", [(info, linhas)]))).active
    for row in (4, 5):  # o destinatário repete em todas as linhas do pedido
        assert _c(ws, row, "Endereço 1") == "Rua Tucuna"
        assert _c(ws, row, "Endereço 2") == "Casa 2,"
        assert _c(ws, row, "Bairro (Obrigatório para NF-e)") == "Perdizes,"
        assert _c(ws, row, "Nome do Destinatário (Obrigatório para NF-e)") == "Silva, Maria"
        assert _c(ws, row, "Número") == "30"


def test_xlsx_nfe_nao_para_import_ml():
    # Fluxo ML: a NF já saiu do Bling; o Upseller entra só pra puxar a etiqueta,
    # então "Necessita Emitir NF-e = NÃO" (senão o Upseller emitiria 2ª NF). O
    # destinatário continua indo (é quem recebe a etiqueta).
    xlsx = nf_upseller.montar_xlsx("Loja Avulsa", [_pedido()], emitir_nfe=False)
    ws = load_workbook(io.BytesIO(xlsx)).active
    assert _c(ws, 4, "Necessita Emitir NF-e*") == "Não"
    assert _c(ws, 4, "Nome do Destinatário (Obrigatório para NF-e)") == "Cleso Menezes"
    assert _c(ws, 4, "SKU*") == "a001"


def test_usa_catalogo_mala_so_shopee_poofy():
    # O catálogo do Upseller é por CONTA, não por categoria: só a Shopee da
    # poofy importa com m100/m200; as outras lojas da poofy, não.
    assert nf_upseller.usa_catalogo_mala("poofy", "shopee") is True
    assert nf_upseller.usa_catalogo_mala(" Poofy ", "Shopee") is True
    assert nf_upseller.usa_catalogo_mala("poofy", "tiktok") is False
    assert nf_upseller.usa_catalogo_mala("minas", "shopee") is False
    assert nf_upseller.usa_catalogo_mala(None, None) is False


def test_sku_generico_por_categoria():
    # Fora do catálogo de mala é sempre e3, mesmo que a categoria seja mala.
    assert nf_upseller.sku_para_categoria("Celular") == "e3"
    assert nf_upseller.sku_para_categoria("Mala") == "e3"
    assert nf_upseller.sku_para_categoria("Mala Kit") == "e3"
    assert nf_upseller.sku_para_categoria(None) == "e3"
    # No catálogo de mala, kit→m100 e o resto→m200.
    m = {"catalogo_mala": True}
    assert nf_upseller.sku_para_categoria("Mala", **m) == "m200"
    assert nf_upseller.sku_para_categoria("Mala Usada", **m) == "m200"
    assert nf_upseller.sku_para_categoria("Mala Kit", **m) == "m100"
    assert nf_upseller.sku_para_categoria("Celular", **m) == "m200"
    assert nf_upseller.sku_para_categoria(None, **m) == "m200"


def test_skus_para_itens_nao_repete_no_pedido():
    # O Upseller rejeita SKUs duplicados no mesmo pedido: os itens seguintes
    # andam na cadeia da conta (e3→E4→e5→e6 — catálogo real do Upseller, E4 em
    # MAIÚSCULO e sem e2) e só então na do outro catálogo.
    assert nf_upseller.skus_para_itens(["Celular", "Celular"]) == ["e3", "E4"]
    assert nf_upseller.skus_para_itens(["Mala", "Mala"]) == ["e3", "E4"]
    # 1 item só: mantém o base.
    assert nf_upseller.skus_para_itens(["Celular"]) == ["e3"]
    assert nf_upseller.skus_para_itens([None]) == ["e3"]
    assert nf_upseller.skus_para_itens(["Celular"] * 4) == ["e3", "E4", "e5", "e6"]
    # 5º item: esgotada a cadeia da conta, segue na do outro catálogo.
    assert nf_upseller.skus_para_itens(["Celular"] * 6) == [
        "e3",
        "E4",
        "e5",
        "e6",
        "m200",
        "m100",
    ]


def test_skus_para_itens_catalogo_mala():
    # Shopee poofy: mala vira m200/m100 e, esgotado, cai na cadeia eletro.
    m = {"catalogo_mala": True}
    assert nf_upseller.skus_para_itens(["Mala", "Mala"], **m) == ["m200", "m100"]
    assert nf_upseller.skus_para_itens(["Mala Kit", "Mala"], **m) == ["m100", "m200"]
    assert nf_upseller.skus_para_itens(["Mala"], **m) == ["m200"]
    assert nf_upseller.skus_para_itens(["Mala"] * 3, **m) == ["m200", "m100", "e3"]
    assert nf_upseller.skus_para_itens(["Mala"] * 7, **m) == [
        "m200",
        "m100",
        "e3",
        "E4",
        "e5",
        "e6",
        "m200",
    ]


def test_loja_upseller_renomeia_victor_mei():
    # A Loja física registrada no Upseller mudou de nome; o arquivo tem que
    # sair com o nome de lá, senão o import rejeita ("loja não existe").
    assert nf_upseller.loja_upseller("victor mei") == "rodrigues (victor mei)"
    assert nf_upseller.loja_upseller(" Victor Mei ") == "rodrigues (victor mei)"
    # Conta sem renome passa direto.
    # Kia: no Upseller a loja chama "kia/fiore" (Eduardo 10/09) — sem isso a
    # importação do pedido é recusada pela lista suspensa.
    assert nf_upseller.loja_upseller("kia") == "kia/fiore"
    assert nf_upseller.loja_upseller(" Kia ") == "kia/fiore"
    # Lucas Mei: no Upseller a loja chama "sl lucas" (Eduardo 18/11).
    assert nf_upseller.loja_upseller("lucas mei") == "sl lucas"
    assert nf_upseller.loja_upseller(" Lucas Mei ") == "sl lucas"
    # Shopee VR: no Upseller a loja chama "VR fisica" (314261, 14/12).
    assert nf_upseller.loja_upseller("VR") == "VR fisica"
    assert nf_upseller.loja_upseller(" vr ") == "VR fisica"
    assert nf_upseller.loja_upseller("poofy") == "poofy"
    assert nf_upseller.loja_upseller(None) == ""


def test_loja_avulsa_registrada():
    # A loja do arquivo precisa ser uma loja REGISTRADA na conta Upseller.
    assert nf_upseller.LOJA_AVULSA == "Loja Padrão"


def test_tipo_tributacao_infere_por_documento():
    # sem tipoPessoa, infere pelo tamanho do documento (14 dígitos = CNPJ)
    assert nf_upseller._tipo_tributacao(None, "12345678000199") == "CNPJ"
    assert nf_upseller._tipo_tributacao(None, "12345678901") == "CPF"
    assert nf_upseller._tipo_tributacao("J", "12345678901") == "CNPJ"
    assert nf_upseller._tipo_tributacao(None, None) == ""


def test_estado_por_extenso():
    assert nf_upseller.estado_por_extenso("sp") == "São Paulo"
    assert nf_upseller.estado_por_extenso("MG") == "Minas Gerais"
    # UF desconhecida devolve o valor cru
    assert nf_upseller.estado_por_extenso("ZZ") == "ZZ"


def test_loja_upseller_contas_shopee_renomeadas_23_09():
    """23/09: as contas Shopee viraram 'atlas'/'fiore' no DaVinci, mas no Upseller
    as lojas continuam 'jlas' e 'kia/fiore' — o import recusava todo pedido."""
    from app.services import nf_upseller
    assert nf_upseller.loja_upseller("atlas") == "jlas"
    assert nf_upseller.loja_upseller("Atlas") == "jlas"
    assert nf_upseller.loja_upseller("fiore") == "kia/fiore"
    assert nf_upseller.loja_upseller("kia") == "kia/fiore"
    assert nf_upseller.loja_upseller("mega") == "mega"


def _montado(linhas, categorias=None):
    from uuid import uuid4

    from app.services.nf_emissao_gerar import _PedidoMontado

    info, _ = _pedido()
    return _PedidoMontado(
        numero=info.numero, faturador_id=uuid4(), etiqueta_id=None, info=info,
        linhas=linhas, categorias=categorias or [], plataforma="tiktok",
    )


def _l(sku: str, preco: str) -> NfLinha:
    return NfLinha(sku=sku, nome=sku, ncm=None, quantidade=1,
                   valor_unitario=Decimal(preco), valor_total=Decimal(preco))


def test_brinde_de_preco_zero_nao_vai_pra_planilha():
    """11/12/2026: TikTok mini com o fone a001 de brinde (R$ 0) — o Upseller
    recusava o pedido inteiro ("preço unitário entre 0,01 e 999999999"). O item
    de R$ 0 sai e o que sobra pega o SKU base (e3), em qualquer ordem."""
    from app.services.nf_emissao_gerar import _linhas_upseller

    for linhas in ([_l("a001", "0"), _l("dg115.ci", "9.17")],
                   [_l("dg053", "8.77"), _l("a001", "0.00")]):
        out = _linhas_upseller(_montado(linhas))
        assert [(x.sku, x.valor_unitario) for x in out] == [
            ("e3", next(x.valor_unitario for x in linhas if x.valor_unitario))
        ]
    # menos de meio centavo vira 0,00 na planilha: também sai.
    assert [x.sku for x in _linhas_upseller(_montado([_l("a", "5"), _l("b", "0.004")]))] == ["e3"]
    # pedido sem brinde segue igual: dois itens, SKUs sem repetir.
    dois = _linhas_upseller(_montado([_l("a", "5"), _l("b", "0.01")]))
    assert [x.sku for x in dois] == ["e3", "E4"]
    # só item de R$ 0: vai como está (o import aponta o erro, não some o pedido).
    assert [x.sku for x in _linhas_upseller(_montado([_l("a001", "0")]))] == ["e3"]
