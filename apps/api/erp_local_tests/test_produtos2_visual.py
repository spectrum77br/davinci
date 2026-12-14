# ruff: noqa: E501 — as regras de CSS conferidas aqui são trechos exatos do bling-layout.css.
"""Produtos 2 (o ERP dentro do DaVinci, /erp?embed=1#products): sem a faixa do modo e sem o
"Todas as lojas", e com as letras da Tabela de Preços — só nessa tela embutida (M-28, 24/11/2026).

Feito pelo robô de mudanças (fora das pastas dele) e revisado: o painel da direita (#action-rail)
sobe os mesmos 29 px da faixa (79 → 50 px) e continua começando logo abaixo da linha do título e do
Atualizar, como antes (conferido na tela: título 22–48 px, Atualizar até 49 px, painel em 50 px;
antes, título 50–78, Atualizar até 78, painel em 79)."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "app" / "erp_local" / "static"
TELA = "body.embedded[data-screen=products]"
# O título da lista ("Estoque" desde a M-382); o editor de produto (nome do produto no título) fica como era.
TITULO = f"{TELA}:not([data-product-editor=true]) header h1"


def _css():
    return (STATIC / "bling-layout.css").read_text(encoding="utf-8")


def _mudanca(js):
    """O que conta como mudança no cadastro do produto (M-362): só o que o Fechar salva."""
    inicio = js.index("function productChanges(")
    return js[inicio : js.index("\n}", inicio)]


def test_faixa_e_todas_as_lojas_somem_so_no_produtos_embutido():
    css = _css()
    assert f"{TELA} #environment,{TELA} #header-context{{display:none!important}}" in css
    # Fora do DaVinci (o ERP inteiro) e nas outras telas a faixa continua: nada de esconder geral.
    assert "body.embedded #environment" not in css
    assert "body.embedded #header-context" not in css


def test_titulo_abas_e_atualizar_com_as_letras_da_tabela_de_precos():
    css = _css()
    assert f"{TITULO}{{font-family:ui-sans-serif,system-ui,sans-serif" in css
    assert "font-size:22px;font-weight:600;letter-spacing:-.55px;color:rgb(15,23,41)" in css
    assert f"{TELA} #products-view-tabs{{gap:8px}}" in css
    assert (
        "font-size:14px;font-weight:400;line-height:20px;padding:6px 12px;border-radius:8px;"
        "border:1px solid rgb(229,231,235);background:#fff;color:rgb(15,23,41)"
    ) in css
    assert f"{TELA} #products-view-tabs button.active{{background:var(--tema)" in css
    assert f"{TELA} header #refresh{{" in css
    assert "font-size:12px;font-weight:500;line-height:16px;height:28px" in css
    assert f"{TELA} #action-rail{{top:50px}}" in css
    assert "body.embedded #action-rail{top:79px}" in css, "Pedidos 2 continua como estava"


def test_a_tela_ja_vem_marcada_na_abertura_embutida():
    # Sem isso a faixa apareceria por um instante antes do primeiro desenho.
    js = (STATIC / "navigation.js").read_text(encoding="utf-8")
    assert "document.body.classList.add('embedded');" in js
    assert "function erpTituloEmbutido(){if(!erpEmbutido())return;document.body.dataset.screen=page;" in js
    assert "if(erpNivel==='completo')erpTituloEmbutido();" in js


def test_o_titulo_do_editor_de_produto_tem_a_regra_dele():
    # Revisão (24/11): `body.embedded[data-screen=products] header h1` (0,2,3) ganhava de
    # `body[data-product-editor=true] header h1` (0,1,3) e mudava o nome do produto no editor junto.
    # O título da lista continua só na regra dela; o do editor, desde a M-112 (27/11/2026), tem as
    # letras da Tabela de Preços na regra do próprio editor (22px, 600, -0,55px, rgb(15,23,41)).
    css = _css()
    assert f"{TELA} header h1{{" not in css
    editor = "body[data-product-editor=true] header h1"
    assert (
        f'{editor}{{font-family:ui-sans-serif,system-ui,sans-serif,"Apple Color Emoji","Segoe UI Emoji","Segoe UI Symbol","Noto Color Emoji";'
        "font-size:22px;font-weight:600;letter-spacing:-.55px;color:rgb(15,23,41);line-height:1.4;white-space:normal}"
    ) in css


def test_m382_cabecalho_do_estoque_nas_medidas_da_tabela_de_precos():
    # M-382 (03/12/2026): medido na tela (janela de 2133): título 272/80, abas 272/127,5, barra 272/177,5 e
    # tabela 272/218,5, com o quadro do DaVinci começando em 272/80. Só dentro do DaVinci (o data-tema, que só
    # existe com ele em volta: a Movimentação aberta sozinha também é .embedded), só no Estoque e sem o cadastro
    # aberto: nenhuma regra do bloco sai disso (Pedidos 2 e o ERP sozinho ficam como eram).
    css = _css()
    tela = f":where(:root[data-tema]) {TELA}:not([data-product-editor=true])"
    inicio = css.index("@media screen{", css.index("/* M-382 (03/12/2026)"))
    bloco = css[inicio + len("@media screen{") : css.index("\n}\n", inicio)].strip().splitlines()
    assert len(bloco) > 8
    for regra in bloco:
        assert regra.strip().startswith(tela + " "), regra
    for regra in (
        " .workspace header{align-items:flex-start;min-height:0;margin:0 0 20px;padding:0}",
        " header h1{line-height:27.5px}",
        " #content{padding-left:0;padding-right:0}",
        " #products-view-tabs{margin:0 0 16px}",
        " #products-view-tabs button{height:34px}",
        " .catalog-bar{margin-bottom:13px}",
        # O contorno de foco por dentro em tudo o que encosta na borda do quadro, que o cortaria.
        " :is(header button,#products-view-tabs button,.catalog-bar-button,.catalog-bar-count button,.reference-pager button,.lst-page,.fx-cartao,.fx-grupo-topo):focus-visible{outline-offset:-3px}",
    ):
        assert f" {tela}{regra}\n" in css, regra
    # As regras comuns (a barra e o cabeçalho de todas as telas do ERP) não mudaram.
    assert ".catalog-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 10px;" in css
    assert "header{margin:0;padding:15px 238px 10px 14px;min-height:65px;" in css
    assert ".products-view-tabs{margin:2px 0 10px}" in css


# M-40…M-47 (25/11/2026): a lista de Produtos no padrão da grade da Tabela de Preços, sem o painel
# da direita, e o estoque do produto ao lado (tela dividida 55/45). O comportamento está em ui.cjs;
# aqui, as medidas do pedido no CSS.
GRADE = ".p2-grid"


def test_m40_titulo_sem_reticencias_sem_painel_e_largura_toda_so_na_lista():
    css = _css()
    lista = "body[data-screen=products]:not([data-product-editor=true])"
    assert f"{lista} header h1:before{{content:none}}" in css
    assert f"{lista} #action-rail{{display:none!important}}" in css
    for regra in (
        f"{lista} .workspace header{{padding-right:14px}}",
        f"{lista} #content{{padding-right:14px}}",
        f"{lista} #notice{{margin-right:14px}}",
        f"{lista} footer{{padding-right:14px}}",
    ):
        assert regra in css, regra
    # O Atualizar do canto sai só da aba Produtos (o novo fica na barra), já no primeiro desenho;
    # a aba Anúncios e o editor ficam com ele.
    assert (
        f"{lista}:not([data-products-tab=listings]) header #refresh{{display:none!important}}"
        in css
    )
    # As colunas e as alturas antigas (imagem, 68px, preço azul em negrito) não sobram.
    for antiga in (
        ".product-list td{height:68px}",
        ".product-price{",
        ".product-image{",
        ".price-adjust{",
    ):
        assert antiga not in css, antiga


def test_m40_grade_com_as_medidas_da_tabela_de_precos():
    css = _css()
    fonte = 'font-family:ui-sans-serif,system-ui,sans-serif,"Apple Color Emoji","Segoe UI Emoji","Segoe UI Symbol","Noto Color Emoji"'
    assert ".p2-frame{border:1px solid rgb(229,231,235);border-radius:4px;background:#fff;" in css
    assert (
        f"{GRADE}{{width:100%;min-width:0;table-layout:fixed;border-collapse:separate;border-spacing:0;{fonte};font-size:12px;font-weight:400;"
        in css
    )
    assert f"{GRADE}>thead>tr,{GRADE}>tbody>tr.p2-row-head{{height:24px}}" in css
    assert f"{GRADE}>tbody>tr{{height:34px}}" in css
    assert (
        f"{GRADE}>thead>tr>th,{GRADE}>tbody>tr>th{{padding:0 8px;border:0;background:#fff;"
        "font-size:11px;font-weight:600;"
    ) in css
    assert (
        f"{GRADE}>tbody>tr>td{{padding:4px 8px;border:0;border-top:1px solid rgb(229,231,235);"
        "background:#fff;font-size:12px;font-weight:400;line-height:16px;color:rgb(15,23,41);"
    ) in css
    # M-213 (01/12/2026): a lista (.p2-list) sem a linha vertical entre as colunas; centralizadas como
    # antes; o traço fica só nas outras tabelas da grade (o painel de estoque da direita).
    assert f"{GRADE}>thead>tr>.p2-num,{GRADE}>tbody>tr>.p2-num{{text-align:center}}" in css
    assert (
        f"{GRADE}:not(.p2-list)>thead>tr>.p2-num,{GRADE}:not(.p2-list)>tbody>tr>.p2-num{{border-left:1px solid rgb(229,231,235)}}"
        in css
    )
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # M-254 (02/12/2026): a única outra regra é a que TIRA o traço do painel, só dentro do DaVinci
    # (html[data-tema], Prévia 68); sem tema, o painel fica com ele (os testes da linha valem sem tema).
    assert [(sel.strip(), corpo) for sel, corpo in re.findall(r"([^{}]*\.p2-num[^{}]*)\{([^}]*border-left[^}]*)\}", sem_comentarios)] == [
        (f"{GRADE}:not(.p2-list)>thead>tr>.p2-num,{GRADE}:not(.p2-list)>tbody>tr>.p2-num", "border-left:1px solid rgb(229,231,235)"),
        (
            "html[data-tema] .p2-side .p2-grid>thead>tr>.p2-num,html[data-tema] .p2-side .p2-grid>tbody>tr>.p2-num,"
            "html[data-tema] .p2-side .p2-grid>tbody>tr>td.p2-fact+td.p2-fact",
            "border-left:0",
        ),
    ], "nenhuma outra regra põe a linha no .p2-num"
    assert 'class="p2-grid p2-list p2-produtos"' in (STATIC / "catalog.js").read_text(encoding="utf-8")
    assert 'class="p2-grid p2-moves"' in (STATIC / "product-stock.js").read_text(encoding="utf-8")
    assert f"{GRADE} .p2-col-code{{width:130px}}" in css
    # M-113 (27/11/2026): o Preço virou Custo (mesma largura) e o número do Estoque ficou na letra das
    # outras células (rgb(15,23,41), peso 400), sem fundo; o link das peças do kit continua azul.
    assert ".p2-col-price" not in css
    assert (
        f"{GRADE} .p2-stock{{padding:0;border:0;border-radius:0;background:none;font:inherit;font-weight:400;color:rgb(15,23,41);"
        in css
    )
    assert (
        f"{GRADE} .p2-link{{padding:0;border:0;border-radius:0;background:none;font:inherit;font-weight:500;color:var(--tema-texto);"
        in css
    )
    assert (
        f"{GRADE}>tbody>tr>td.p2-stock-cell.is-open{{outline:2px solid var(--tema);outline-offset:-2px}}"
        in css
    )


def test_m42_tela_dividida_e_estoque_com_as_mesmas_linhas():
    css = _css()
    # M-129 (28/11/2026): o estoque com 400px (nunca mais que os 45% de antes), a lista com o resto e
    # o mesmo vão de 16px (a regra completa está em test_m129_…).
    assert ".p2-split{display:grid;grid-template-columns:minmax(0,1fr) min(400px," in css
    assert "column-gap:16px;align-items:start}" in _regra(css, ".p2-split") + "}"
    # À direita: 24px com código - nome (linha do cabeçalho da lista), 34px para quadros, cabeçalho
    # Data | Entrada | Saída | Observação e lançamentos; quadros com rótulo 11px/600 e número 12px.
    assert ".p2-moves>thead>tr{height:34px}" in css
    assert ".p2-fact span{font-size:11px;font-weight:600;line-height:13px}" in css
    assert ".p2-fact strong{font-size:12px;font-weight:400;line-height:14px;color:rgb(15,23,41)}" in css
    assert ".p2-grid .p2-side-button.is-primary{background:var(--tema)" in css
    # M-113: os botões do painel de estoque em 12px, peso 500.
    assert "font:inherit;font-size:12px;font-weight:500;line-height:16px" in _regra(css, ".p2-grid .p2-side-button")


def test_m41_botoes_da_barra_no_tamanho_dos_filtros():
    css = _css()
    assert (
        ".catalog-bar .catalog-bar-primary{background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)}"
        in css
    )
    # Excel, Atualizar e Configuração usam a mesma classe dos filtros (28px, 12px, peso 500).
    assert (
        ".catalog-bar .catalog-bar-button{display:inline-flex;align-items:center;justify-content:center;gap:4px;height:28px;"
        in css
    )


def test_arquivos_novos_carregam_antes_do_app():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ordem = [
        html.index(f'/assets/{nome}"')
        # product-title.js (título limpo, 30/11/2026): a regra pura, antes da lista que a usa.
        # M-256: a aba Movimentação (product-movement.js) usa o orderLink do product-stock.js.
        # M-354: product-number.js (a função única por número) antes de todos que a usam.
        for nome in ("product-number.js", "catalog.js", "product-details.js", "product-title.js", "product-list.js",
                     "listings-tab.js", "xlsx.js", "product-stock.js", "product-movement.js", "app.js")
    ]
    assert ordem == sorted(ordem)


def test_m70_editor_sem_reticencias_e_alto_em_linhas_de_caixas_iguais():
    # M-70 (26/11/2026): o "… ›" sai só do título do cadastro do produto; as outras telas ficam.
    # M-112 (27/11/2026): as linhas passaram de 7 para 9 colunas iguais em tela larga.
    css = _css()
    assert "body[data-product-editor=true] header h1:before{content:none}" in css
    assert "header h1:before{content:'… ›'" in css
    assert (
        ".product-head-row{display:grid;grid-template-columns:repeat(9,minmax(0,1fr));gap:16px;"
        in css
    )
    # A linha só com caixas reservadas (dos pedidos seguintes) não ocupa espaço.
    assert ".product-head-row:not(:has(label,a,button)){display:none}" in css
    for velha in (".product-head-image{", ".product-head-grid{", ".product-status-price{"):
        assert velha not in css, velha


def test_m72_fotos_e_embalagem_com_o_selo_da_tabela_de_precos():
    # Mesmas cores da classeEtiquetaMidia de pages/pricing/[tab].vue.
    css = _css()
    assert ".p2-midia.is-vazio{border-style:dashed;border-color:rgba(107,114,128,.4)" in css
    assert ".p2-midia.is-ok{border-color:rgb(186,230,253);background:rgb(240,249,255)" in css
    assert ".p2-midia.is-ambar{border-color:rgb(252,211,77);background:rgb(255,251,235)" in css
    # M-112: rótulo em cima e o botão (28px, raio 8px, 12px/500) embaixo.
    assert (
        ".p2-midia-cell{grid-template-rows:auto 28px;align-items:center;justify-items:start}" in css
    )
    assert (
        "min-width:5.5rem;height:28px;padding:0 10px;border:1px solid;border-radius:8px;"
        "font-size:12px;font-weight:500;" in css
    )
    # M-358 (03/12/2026): "3 fotos" e "4 vídeos" com a letra do selo (12px/500), a 8px um do outro.
    assert "justify-content:center;gap:8px;" in _regra(css, ".p2-midia")
    assert ".p2-midia-sub" not in css


# M-107…M-112 (27/11/2026): o cadastro do produto. O comportamento está em ui.cjs; aqui, as medidas
# dos pedidos no CSS.
EDITOR = "body[data-product-editor=true]"
FONTE = 'font-family:ui-sans-serif,system-ui,sans-serif,"Apple Color Emoji","Segoe UI Emoji","Segoe UI Symbol","Noto Color Emoji"'


def test_m112_grade_de_nove_colunas_com_os_grupos_e_quebra_em_quatro_e_dois():
    css = _css()
    for regra in (
        # M-211 (01/12/2026): o Nome com 3 colunas (eram 5): Composição e Produto modelo antes da Cor.
        # M-251 (02/12/2026): com 2, para o Produto modelo fabricante entrar entre Produto modelo e Cor.
        ".product-group-cells>[data-campo=nome]{grid-column:span 2}",
        ".product-head-row>.product-group[data-grupo=certificado]{grid-column:span 5}",
        ".product-head-row>.product-group[data-grupo=dimensoes]{grid-column:span 4}",
        # M-358 (03/12/2026): DESCRIÇÃO e VENDA na linha inteira.
        ".product-head-row>.product-group[data-grupo=descricao],.product-head-row>.product-group[data-grupo=venda]{grid-column:1/-1}",
        ".product-group-cells{display:grid;gap:16px;grid-template-columns:repeat(var(--p2-colunas,9),minmax(0,1fr))}",
        # M-187 (30/11/2026): + Garantia (meses): 6 caixas iguais no mesmo span 5 de antes.
        ".product-group[data-grupo=certificado]>.product-group-cells{--p2-colunas:6}",
        ".product-group[data-grupo=dimensoes]>.product-group-cells{--p2-colunas:4}",
        # M-358 (03/12/2026): VENDA sem a Tag de envio e a Prioridade (aba Envio): 8 caixas iguais.
        ".product-group[data-grupo=venda]>.product-group-cells{--p2-colunas:8}",
        # Título do grupo: maiúsculas, 11px, 700, 0,55px, cinza, fio de 0,75px embaixo. M-126
        # (28/11/2026): numa faixa de 34px (.product-group-head) com o texto embaixo e 8px depois.
        ".product-group-head{display:flex;align-items:flex-end;justify-content:space-between;gap:8px;"
        "height:34px;margin:0 0 8px;padding:0 0 4px;border-bottom:.75px solid rgb(229,231,235)}",
        ".product-group-title{min-width:0;margin:0;padding:0;font-size:11px;line-height:16px;font-weight:700;"
        "letter-spacing:.55px;text-transform:uppercase;color:rgb(107,114,128)}",
    ):
        assert regra in css, regra
    # Abaixo de 1100px (a área do Produtos 2 no iframe): 4 por linha, o Nome e cada grupo na linha
    # inteira; abaixo de 620px, 2 por linha. M-276 (02/12/2026): a DUIMP padrão tem 1 coluna em qualquer
    # largura (a regra do "span 2" e a que a desfazia abaixo de 1100px saíram).
    estreita = css[css.index("@media(max-width:1099.98px){\n .product-head-row") :]
    for regra in (
        ".product-head-row,.product-group-cells{grid-template-columns:repeat(4,minmax(0,1fr))}",
        ".product-group-cells>[data-campo=nome],.product-head-row>.product-group[data-grupo]{grid-column:1/-1}",
    ):
        assert regra in estreita[: estreita.index("}\n}")], regra
    # M-533 (06/12/2026): a DUIMP padrão saiu de VENDA para a aba Fiscal; regra de largura dela só lá (largo).
    for seletor in re.findall(r"[^{}]*\[data-campo=duimp_padrao\][^{}]*\{", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        assert "[data-grupo=fiscal]" in seletor, seletor
    # M-358: as 8 colunas de VENDA só fora das regras de 4 e 2 por linha (abaixo de 1100px não mudam).
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert "--p2-colunas:8" in sem_comentarios.split("@media(max-width:1099.98px){\n .product-head-row")[0]
    assert (
        "@media(max-width:619.98px){.product-head-row,.product-group-cells{grid-template-columns:repeat(2,minmax(0,1fr))}}"
        in css
    )
    # As quebras antigas (900px e 560px) não mexem mais no alto do cadastro.
    assert "@media(max-width:900px){.product-head-row" not in css
    assert "@media(max-width:560px){.product-head-row" not in css


def test_m112_letras_e_caixas_da_tabela_de_precos_so_no_cadastro():
    css = _css()
    assert f"{EDITOR} #content,{EDITOR} header,{EDITOR} #notice,{EDITOR} dialog{{{FONTE}}}" in css
    for regra in (
        # Rótulo 11px/600 e valor 12px/400, rgb(15,23,41); caixas de 28px, borda 0,75px, raio 4px.
        "#product-edit-form .product-head-cell>label,#product-edit-form .product-descricao-curta>.field-title"
        "{font-size:11px;line-height:16px;font-weight:600;color:rgb(15,23,41)}",
        "#product-edit-form .product-head-cell input:not([type=checkbox]):not([type=hidden]){height:28px;"
        "min-height:28px;padding:0 8px;border:.75px solid rgb(229,231,235);border-radius:4px;font-size:12px;"
        "line-height:16px;font-weight:400;color:rgb(15,23,41)",
        ".p2-menu-caixa{display:flex;align-items:center;justify-content:space-between;gap:6px;width:100%;"
        "height:28px;min-height:28px;padding:0 8px;border:.75px solid rgb(229,231,235);border-radius:4px;"
        "background:#fff;color:rgb(15,23,41);font-size:12px;font-weight:400;",
        ".p2-regra-botao{display:block;width:100%;height:28px;min-height:28px;padding:0 8px;"
        "border:.75px solid rgb(229,231,235);border-radius:4px;background:#fff;color:rgb(15,23,41);"
        "font-size:12px;font-weight:400;",
        # M-358 (03/12/2026): as abas como as do alto da lista (34px, 14px/400, raio 8px, 8px até o
        # conteúdo), a ligada cheia na cor do tema, sem cor fixa.
        "#product-edit-form [role=tablist]{gap:8px;margin-bottom:8px}",
        "#product-edit-form [role=tab]{height:34px;min-height:34px;padding:6px 12px;border:1px solid rgb(229,231,235);"
        "border-radius:8px;background:#fff;color:rgb(15,23,41);box-shadow:none;font-size:14px;font-weight:400;line-height:20px}",
        "#product-edit-form [role=tab][aria-selected=true]{border-color:var(--tema);background:var(--tema);"
        "color:var(--tema-sobre);filter:none}",
        # M-362 (03/12/2026): o aviso sob o Fechar, verde quando salvou e vermelho no erro.
        "header .header-actions #product-edit-aviso{order:1;flex:0 0 100%;margin:0;",
        "text-align:right;color:rgb(18,99,72)}",
        "header .header-actions #product-edit-aviso.error{color:rgb(185,28,28)}",
        # M-107: sem cor, "—" em cinza.
        ".p2-menu-caixa.is-vazio>span{color:rgb(107,114,128)}",
    ):
        assert regra in css, regra
    # A fonte do cadastro é só do cadastro: a lista continua com as regras dela.
    assert "body[data-screen=products] #content{font-family" not in css


def test_m110_sem_o_painel_da_direita_e_largura_toda_so_com_o_cadastro_aberto():
    css = _css()
    for regra in (
        f"{EDITOR} #action-rail{{display:none!important}}",
        f"{EDITOR} .workspace header{{padding-right:14px}}",
        f"{EDITOR} #content{{padding-right:14px}}",
        f"{EDITOR} #notice{{margin-right:14px}}",
        f"{EDITOR} footer{{padding-right:14px}}",
    ):
        assert regra in css, regra
    # As outras telas continuam reservando os 238px do painel.
    assert "#content{padding:0 238px 24px 10px;" in css
    for velha in (".product-history-action{", ".product-tag{", ".dun-remove{"):
        assert velha not in css, velha


def test_m111_tabela_da_estrutura_nas_letras_da_tabela_de_precos():
    css = _css()
    for regra in (
        ".p2-estrutura-tipo-linha>[data-campo=tipo_estoque]{grid-column:span 2}",
        ".p2-estrutura-moldura{border:.75px solid rgb(229,231,235);border-radius:4px;",
        # M-358 (03/12/2026): cabeçalho do tema (11px/700, 28px), tudo no centro menos a 2ª coluna, Qtde sem
        # caixinha (a borda só ao clicar) e a linha de soma em 700, branca.
        ".p2-estrutura>thead>tr{height:28px}",
        ".p2-estrutura>thead>tr>th{padding:0 8px;border:0;background:var(--tema-cabecalho);font-size:11px;line-height:16px;"
        "font-weight:700;letter-spacing:0;text-transform:none;color:var(--tema-cabecalho-texto)}",
        ".p2-estrutura>tbody>tr,.p2-estrutura>tfoot>tr{height:34px}",
        ".p2-estrutura>tbody>tr>td,.p2-estrutura>tfoot>tr>td{padding:4px 8px;border:0;border-top:1px solid rgb(229,231,235);"
        "background:#fff;font-size:12px;line-height:16px;font-weight:400;color:rgb(15,23,41);",
        ".p2-estrutura>*>tr>*{text-align:center}\n.p2-estrutura>*>tr>:nth-child(2){text-align:left}",
        ".p2-estrutura>*>tr>.p2-estrutura-n{width:36px}\n.p2-estrutura>tbody>tr>.p2-estrutura-n{color:rgb(107,114,128)}",
        ".p2-estrutura>tfoot>tr>td{font-weight:700}",
        "#product-edit-form .p2-estrutura input.p2-estrutura-qtde{width:80px;height:24px;min-height:24px;padding:0 6px;"
        "border:.75px solid transparent;border-radius:4px;background:transparent;",
        "#product-edit-form .p2-estrutura input.p2-estrutura-qtde:focus{border-color:var(--tema)}",
        ".p2-estrutura-del{display:inline-flex;align-items:center;justify-content:center;padding:4px;border:0;"
        "border-radius:4px;background:none;color:rgb(220,38,38);",
        ".p2-estrutura-add{margin-top:8px;height:28px;min-height:28px;padding:0 10px;border:1px solid rgb(229,231,235);"
        "border-radius:8px;background:#fff;color:rgb(15,23,41);font-size:12px;line-height:16px;font-weight:500;",
    ):
        assert regra in css, regra


def _regra(css, seletor):
    """O corpo da regra cujo seletor é exatamente `seletor` (a primeira)."""
    inicio = css.index(seletor + "{") + len(seletor) + 1
    return css[inicio : css.index("}", inicio)]


# M-113…M-116 (27/11/2026): a lista com Custo, Cor e o Layout ▾ (colunas e filtros). O comportamento
# está em ui.cjs; aqui, as letras e medidas do pedido no CSS.
LISTA_JS = STATIC / "product-list.js"


def test_m113_rodape_de_paginas_com_as_letras_da_tabela_de_precos_so_na_lista():
    css = _css()
    rodape = _regra(css, ".product-list .reference-pager.p2-pager")
    assert rodape.startswith("font-family:ui-sans-serif,system-ui,sans-serif,")
    assert "font-size:12px;font-weight:400;" in rodape
    assert "color:rgb(107,114,128)" in rodape
    botao = _regra(css, ".product-list .reference-pager.p2-pager .action")
    for parte in (
        "height:28px;",
        "padding:0 10px;",
        "border:.75px solid rgb(229,231,235);",
        "border-radius:8px;",
        "background:#fff;",
        "color:rgb(15,23,41);",
        "font-size:12px;font-weight:500;",
    ):
        assert parte in botao, parte
    # As outras telas que usam .reference-pager ficam como eram.
    assert ".reference-pager{font-size:10px;color:#8594ac;margin-top:18px}" in css
    assert ".reference-pager button{font-size:10px}" in css
    js = (STATIC / "catalog.js").read_text(encoding="utf-8")
    assert js.count('class="reference-pager p2-pager"') == 1


def test_m115_larguras_das_colunas_iguais_no_css_e_na_conta_da_largura_minima():
    """Cada coluna do Layout tem a largura do pedido no CSS (.p2-col-<chave>) e a MESMA no
    p2ListColumns, que soma as à vista na largura mínima da tabela (Descrição ≥ 280px)."""
    import re

    css = _css()
    js = LISTA_JS.read_text(encoding="utf-8")
    colunas = re.findall(r"\['([a-z_]+)','([^']+)','([^']+)',(\d+)\]", js)
    # M-127 (28/11/2026): Condição (110px) no lugar da Margem mínima; M-128: Fotos 90px, Embalagem 100px.
    # M-200 (30/11/2026): a Condição passou a ser a 1ª (logo depois da Descrição); as outras na ordem de antes.
    # Modelo da mala (30/11/2026): Modelo com 130px no lugar de 90px (o modelo nosso da mala, como
    # "Brilho Listrada P1", saía cortado) e dentro das colunas do padrão.
    # M-212 (01/12/2026): "Produto modelo" (produto_modelo, 130px, a largura que a Modelo tinha) logo antes
    # da Cor; a Modelo vira "Modelo do certificado" com 156px (o nome numa linha).
    # M-229 (02/12/2026): depois de Estoque, em A–Z, Certificado, Composição, Dimensões, DUIMP, Formato e
    # Garantia (desligadas no padrão).
    # M-294 (02/12/2026): "Prioridade" (84px), desligada no padrão.
    # M-363 (03/12/2026): a coluna Tag de envio saiu; as tags ficam lado a lado em Estoque, com o Total.
    # M-518/M-525 (06/12/2026): + Compras e Vendas (90px), no mesmo A–Z das de depois de Estoque.
    assert [c[0] for c in colunas] == [
        "condicao", "produto_modelo", "cor", "code", "model", "number", "category", "sale_category",
        "prioridade", "cost_center", "special", "cost", "photo", "packaging", "stock",
        "certificado", "composicao", "compras", "dimensoes", "duimp", "formato", "garantia", "vendas",
    ]
    assert [c[1:3] for c in colunas[-8:]] == [
        ("Certificado", "Certificado"), ("Composição", "Composição"), ("Compras", "Compras"),
        ("Dimensões", "Dimensões"), ("DUIMP", "DUIMP"), ("Formato", "Formato"),
        ("Garantia", "Garantia"), ("Vendas", "Vendas"),
    ]
    assert [c[1:3] for c in colunas if c[0] in ("produto_modelo", "model")] == [
        ("Produto modelo", "Produto modelo"),
        ("Modelo do certificado", "Modelo do certificado"),
    ]
    # M-212: o padrão é Condição, Produto modelo, Cor, Código, Modelo do certificado, Custo e Estoque.
    assert "const p2ListDefault=new Set(['condicao','produto_modelo','cor','code','model','cost','stock'])" in js
    pedido = {
        "produto_modelo": 130,
        "cor": 90, "code": 130, "model": 156, "number": 130, "category": 120,
        "sale_category": 140, "prioridade": 84, "cost_center": 110, "condicao": 110,
        "special": 170, "cost": 110, "photo": 90, "packaging": 100, "stock": 110,
        "certificado": 110, "composicao": 110, "dimensoes": 190, "duimp": 80, "formato": 100, "garantia": 100,
        # M-518/M-525 (revisão, 06/12/2026): sem a regra no CSS, a tabela fixa dividia a sobra em partes
        # iguais com a Descrição (153px cada, num Chrome de verdade em 1280 e 1600px).
        "compras": 90, "vendas": 90,
    }
    no_css = {}
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for seletores, largura in re.findall(r"([^{}]+)\{width:(\d+)px\}", sem_comentarios):
        for s in seletores.split(","):
            m = re.fullmatch(r"\s*\.p2-grid \.p2-col-([a-z_]+)\s*", s)
            if m:
                no_css[m.group(1)] = int(largura)
    for chave, _menu, _cabecalho, largura in colunas:
        assert int(largura) == pedido[chave] == no_css[chave], chave
    # M-363: cada tag com 50px e o Total com 64px, iguais no JS e no CSS; o cabeçalho com 48px (dois andares
    # de 24px ou um só), como a linha dos botões do resumo; recuo lateral 2px e 700 só no Total.
    assert "P2_TAG_COL=50,P2_TOTAL_COL=64" in js
    assert (no_css["tag"], no_css["total"]) == (50, 64)
    assert ".p2-produtos>thead>tr:only-child,.p2-facts>tbody>tr.p2-row-head{height:48px}" in css
    assert ".p2-grid>thead>tr,.p2-grid>tbody>tr.p2-row-head{height:24px}" in css
    assert "td.p2-saldo{padding-left:2px;padding-right:2px}" in css
    assert ".p2-produtos>tbody>tr>td.p2-total{font-weight:700;cursor:default}" in css
    assert "P2_DESC_MIN=280" in js
    # A tabela rola para o lado dentro da moldura; a página não (a tela dividida tem minmax(0,…)).
    assert ".p2-frame.p2-list-frame{overflow-x:auto}" in css
    # M-127: a Margem mínima saiu da lista (e, com ela, a classe da margem herdada em cinza).
    assert "min_margin" not in sem_comentarios
    assert "'min_margin'" not in js and "min_margin:" not in js and "data-layout-margin-op" not in js
    assert ".p2-herdada" not in css


def test_m116_layout_com_filtro_ligado_e_letras_do_menu():
    css = _css()
    assert ".catalog-bar .catalog-bar-button.is-filtered{border-color:var(--tema-400)}" in css
    opcoes = _regra(css, ".catalog-bar .p2-layout-menu label")
    assert "font-size:12px;line-height:16px;font-weight:400;" in opcoes
    link = _regra(css, ".catalog-bar .p2-layout-link")
    assert "color:var(--tema-texto);" in link
    assert "font-size:11px;font-weight:500;" in link
    assert _regra(css, ".catalog-bar .p2-layout-link.is-on") == "font-weight:700"
    quadro = _regra(css, ".p2-layout-filter")
    assert "border:.75px solid rgb(229,231,235);" in quadro
    assert "border-radius:4px;" in quadro
    assert "background:rgb(249,250,251)" in quadro
    # Lista comprida rola dentro do filtro.
    assert "max-height:168px;overflow-y:auto" in _regra(css, ".p2-layout-values")


# M-138…M-140 (28/11/2026): os "Filtrar" novos de Fotos, Embalagem, Estoque e Custo usam o link, o
# quadro e a lista de caixas que já existiam (acima; o comportamento está em ui.cjs). O Custo traz as
# bolinhas no azul, no tamanho e no passo das caixas de marcar do menu e a caixa do valor com 88×28px.
def test_m140_bolinhas_do_custo_como_as_caixas_do_menu_e_valor_com_88px():
    css = _css()
    # As caixas de marcar do menu: --tema-caixa, que no Azul é #285be7 = rgb(40,91,231) (a regra geral do
    # ERP, depois do style.css; nas outras cores do tema, a cor escolhida — test_tema_davinci.py).
    assert (
        "input[type=checkbox]{border:1px solid #bfccdf;border-radius:2px;width:15px;height:15px;"
        "min-height:15px;accent-color:var(--tema-caixa);margin:0}"
    ) in css
    assert "--tema-caixa:#285be7;" in css
    assert tuple(int("285be7"[i : i + 2], 16) for i in (0, 2, 4)) == (40, 91, 231)
    assert "\n.catalog-bar .p2-layout-menu input[type=radio]{accent-color:rgb(40,91,231)}\n" in css
    # O mesmo tamanho (16px) das caixas, na mesma regra, e o mesmo passo de 24px (4 + 16 + 4) e recuo
    # (4px) do label do menu, que vale para os dois.
    assert _regra(
        css, ".catalog-bar .p2-layout-menu input[type=checkbox],.catalog-bar .p2-layout-menu input[type=radio]"
    ) == "width:16px;height:16px;min-height:16px;margin:0;padding:0;flex:none"
    opcoes = _regra(css, ".catalog-bar .p2-layout-menu label")
    assert "display:flex;align-items:center;gap:8px;margin:0;padding:4px;" in opcoes
    assert "line-height:16px;" in opcoes
    # A caixa do valor: 28px de altura (a do número que já existia) e 88px de largura.
    assert "width:72px;height:28px;min-height:28px;" in _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-number input")
    assert _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-number.p2-layout-cost input") == "width:88px"
    js = LISTA_JS.read_text(encoding="utf-8")
    assert 'data-layout-number="cost"' in js and 'inputmode="decimal" maxlength="12" placeholder="0,00"' in js
    # Sem regra nova de cor: as bolinhas não pintam o "Filtrar" nem o quadro.
    assert css.count("rgb(40,91,231)") == 1


# M-229 (02/12/2026): os filtros novos do Layout (Garantia, Dimensões e a busca do Produto modelo) com as
# peças que já existiam — bolinhas e caixas do menu, o campo do número, a busca das contas do Pedidos 2 — e
# só regras de lugar: nenhuma cor nova. O comportamento está em ui.cjs.
def test_m229_filtros_novos_sem_cor_nova_e_bolinhas_lado_a_lado():
    css = _css()
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert _regra(css, ".p2-layout-lado") == "display:flex;flex-wrap:wrap;column-gap:4px"
    assert _regra(css, ".p2-layout-medida") == "padding-top:4px"
    # Em cada medida, o campo à direita do nome (os quatro alinhados) e com 56px para caber no menu de 256px.
    assert _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-medida .p2-layout-number span") == "flex:1 1 auto;min-width:0"
    assert _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-medida .p2-layout-number input") == "width:56px"
    # "Sem preenchimento" trava o campo: o cinza-claro que o quadro do filtro já usa.
    assert _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-number input:disabled") == "background:rgb(249,250,251);cursor:not-allowed"
    assert "background:rgb(249,250,251)" in _regra(css, ".p2-layout-filter")
    # A busca do Produto modelo como a das contas do Pedidos 2 (lst-menu-search) e o nome escondido sai mesmo.
    assert _regra(css, ".catalog-bar .p2-layout-menu label.p2-layout-busca") == "display:block;margin:0 0 6px;padding:0;cursor:default"
    assert _regra(css, ".catalog-bar .p2-layout-menu label[hidden]") == "display:none"
    js = LISTA_JS.read_text(encoding="utf-8")
    assert 'class="lst-menu-search p2-layout-busca"' in js and 'placeholder="Buscar modelo..."' in js
    # Nenhuma cor nova nas regras da M-229 (só as que o CSS já tinha antes).
    m229 = sem_comentarios[sem_comentarios.index(".p2-layout-lado{") : sem_comentarios.index(".catalog-bar .p2-layout-menu label[hidden]{display:none}")]
    for cor in re.findall(r"rgb\([^)]*\)|#[0-9a-fA-F]{3,6}\b", m229):
        assert sem_comentarios.count(cor) > m229.count(cor), cor


# M-294 (02/12/2026): a Prioridade — na lista, a coluna de 84px e, no "Filtrar", as tags com recuo de 26px dentro de
# "Com prioridade". M-372 (03/12/2026): no cadastro, o menu de antes virou a janela "Regras de prioridade" (abaixo). Sem
# cor nova. O comportamento está em ui.cjs.
def test_m294_prioridade_coluna_e_recuo_sem_o_menu_de_antes():
    css = _css()
    assert _regra(css, ".p2-grid .p2-col-prioridade") == "width:84px"
    assert _regra(css, ".catalog-bar .p2-layout-menu label.p2-layout-sub") == "padding-left:26px"
    for antigo in ("data-p2-menu-box=prioridade", ".p2-menu-estoque", ".p2-menu-rodape"):
        assert antigo not in css, antigo
    # Nenhum texto da aba Envio, da Prioridade e da janela das regras cita o Bling.
    detalhes = (STATIC / "product-details.js").read_text(encoding="utf-8")
    trecho = detalhes[detalhes.index("// M-366 (03/12/2026): a aba Envio — uma linha") : detalhes.index("function p2Choose(value){")]
    assert "Bling" not in trecho and "regrasSalvar" in trecho


# M-372 (03/12/2026): a janela "Regras de prioridade" — 660px (tela estreita: a largura menos 48px), a 86px do alto; quem
# rola é a tela toda, por fora do quadro, para nenhum menu ser cortado.
def test_m372_janela_das_regras_de_prioridade_medidas_e_cor_do_tema():
    css = _css()
    link = _regra(css, ".p2-envio-link")
    assert "color:var(--tema-texto);font-size:11px;font-weight:500;" in link
    fora = _regra(css, "#p2-prioridade")
    for parte in ("width:100%;", "max-width:none;", "height:100%;", "max-height:none;", "overflow:auto;", "background:none;"):
        assert parte in fora, parte
    quadro = _regra(css, ".p2-regras")
    assert quadro.startswith("width:min(660px,calc(100% - 48px));margin:86px auto 24px;") and "overflow" not in quadro
    assert _regra(css, ".p2-regras-topo h2").endswith("font-size:16px;font-weight:600;line-height:24px")
    # As tabelas são as da aba Envio, com o cabeçalho de 28px e as larguras do pedido.
    assert _regra(css, ".p2-regras .p2-envio>thead>tr") == "height:28px"
    especificas = ".p2-regras [data-regras=especificas]>thead>tr>th"
    assert [
        _regra(css, seletor)
        for seletor in (
            ".p2-regras .p2-envio>thead>tr>th:first-child",
            ".p2-regras .p2-envio>thead>tr>th",
            f"{especificas}:is(:nth-child(2),:nth-child(3))",
            f"{especificas}:nth-child(4)",
            f"{especificas}:last-child",
        )
    ] == ["width:34%", "width:33%", "width:18%", "width:22%", "width:8%"]
    hora = _regra(css, ".p2-regras .p2-regras-hora")
    assert hora.startswith("width:56px;") and "border:.75px solid transparent;" in hora, "a caixa só aparece ao clicar"
    assert _regra(css, ".p2-regras .p2-regras-hora:focus") == "border-color:var(--tema)"
    assert "width:256px;" in _regra(css, ".p2-regras .p2-menu")
    assert _regra(css, ".p2-regras .p2-menu-linha") == _regra(css, ".p2-menu[data-p2-menu-box=condicao] .p2-menu-linha")
    assert _regra(css, ".p2-regras .p2-menu-linha input[type=checkbox]") == "accent-color:var(--tema-caixa)"
    # Nenhuma cor nova (só as que o CSS já tinha antes).
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    m372 = "".join(re.findall(r"^(?:#p2-prioridade|\.p2-regras|\.p2-envio-link)[^\n]*$", sem_comentarios, flags=re.M))
    for cor in re.findall(r"rgb\([^)]*\)|#[0-9a-fA-F]{3,8}\b", m372):
        assert sem_comentarios.count(cor) > m372.count(cor), cor


# M-366 (03/12/2026): a aba Envio — a faixa de 22px e a tabela das tags, com as medidas do pedido e a cor do
# cabeçalho do tema (a linha sob o mouse, só a de tag que o produto tem). O comportamento está em ui.cjs.
def test_m366_tabela_da_aba_envio_medidas_e_cor_do_tema():
    css = _css()
    assert _regra(css, ".p2-envio-faixa").endswith(";height:22px")
    assert "border:1px solid rgb(229,231,235);border-radius:4px" in _regra(css, ".p2-envio-moldura")
    assert _regra(css, ".p2-envio>thead>tr") == "height:48px"
    assert _regra(css, ".p2-envio>:not(thead)>tr") == "height:34px"
    cabecalho = _regra(css, ".p2-envio>thead>tr>th")
    for parte in ("width:17%;", "background:var(--tema-cabecalho);", "font-size:11px;", "font-weight:700;", "text-align:center;"):
        assert parte in cabecalho, parte
    assert _regra(css, ".p2-envio>thead>tr>th:first-child").startswith("width:23%;")
    assert _regra(css, ".p2-envio>thead>tr>th:last-child").startswith("width:26%;")
    linha = _regra(css, ".p2-envio>:not(thead)>tr>td")
    assert "border:0;border-top:1px solid" in linha and "font-size:12px;" in linha and "font-weight:400;" in linha
    assert _regra(css, ".p2-envio>tfoot>tr>td") == "font-weight:700"
    assert _regra(css, ".p2-envio>tbody>tr[data-envio-sku]:hover>td") == "background:var(--tema-cabecalho)"


# M-369 (03/12/2026): o resumo do estoque na aba Envio é o quadro da lista, sem medida própria fora o lugar: o que é
# só dele não muda largura, letra, borda nem cor, e cada linha mede os 34px da tabela ao lado.
def test_m369_resumo_do_estoque_na_aba_envio_sem_medida_propria():
    css = _css()
    assert _regra(css, ".p2-envio>tbody>tr.is-open>td") == "background:var(--tema-cabecalho)"
    assert re.findall(r"#p2-resumo([^{,]*)\{([^}]*)\}", css) == [
        ("", "position:absolute;z-index:90"),
        (" .p2-frame", "max-height:var(--p2-resumo-alto);overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin"),
        (" td.p2-held", "padding-top:0;padding-bottom:0"),
        (" .held-list", "row-gap:0;margin:0 0 -1px"),
        (" .held-list>*", "height:34px;line-height:34px"),
    ]
    js = (STATIC / "product-stock.js").read_text(encoding="utf-8")
    assert "const RESUMO_ABRE=250,RESUMO_FECHA=220,RESUMO_VAO=16,RESUMO_LARGURA=400;" in js
    trecho = js[js.index("// ═══ M-369") :]
    assert "Bling" not in trecho and trecho.count("sideStockPanel(") == 1 and 'class="p2-' not in trecho


# M-121 (28/11/2026): no cadastro do produto o Atualizar do canto some (o botão fica na página) e o Fechar
# fica no canto superior direito como botão de barra (M-362: em qualquer modo, e nenhum botão de salvar
# dentro do cadastro); a frase "Somente consulta…" saiu com o estilo dela; a regra que trava os campos na
# Consulta não muda. O comportamento (e as medidas calculadas com este CSS) está em ui.cjs.
def test_m121_atualizar_escondido_e_fechar_no_canto_so_com_o_cadastro_aberto():
    css = _css()
    assert f"{EDITOR} header #refresh{{display:none!important}}" in css
    fechar = _regra(css, f"{EDITOR} header #product-edit-cancel")
    for parte in (
        FONTE,
        "font-size:12px;font-weight:500;line-height:16px;height:28px;min-height:28px;padding:0 10px;",
        "border-radius:8px;border:1px solid rgb(229,231,235);background:#fff;color:rgb(15,23,41)",
    ):
        assert parte in fechar, parte
    # As mesmas medidas do Atualizar do Produtos 2 (o botão de barra que o ERP já tinha).
    atualizar = _regra(css, f"{TELA} header #refresh")
    assert (
        "font-size:12px;font-weight:500;line-height:16px;height:28px;padding:0 10px;"
        "border-radius:8px;border:1px solid rgb(229,231,235);background:#fff;color:rgb(15,23,41)"
    ) in atualizar
    assert "#product-edit-form>.form-footer" not in css, "M-362: sem botão de salvar no cadastro"
    # A frase saiu (e o estilo dela); a trava dos campos no modo Consulta continua igual.
    assert "consulta-note" not in css
    assert (
        "#product-edit-form.read-only input,#product-edit-form.read-only select,"
        "#product-edit-form.read-only textarea{pointer-events:none;background:#f6f7f9;color:#4a5568}"
    ) in css
    # A lista (aba Produtos) continua sem o Atualizar do canto; a aba Anúncios e as outras telas, com ele.
    assert (
        "body[data-screen=products]:not([data-product-editor=true]):not([data-products-tab=listings]) "
        "header #refresh{display:none!important}"
    ) in css
    # Só essas duas regras escondem o Atualizar do canto sozinho (nenhuma esconde de vez).
    assert css.count("header #refresh{display:none!important}") == 2
    # M-176 (29/11/2026): no Pedidos 2 (a lista das contas) ele também sai — o Atualizar foi para a
    # barra da lista —, mas só nessa tela: toda regra que esconde o #refresh é de uma destas três
    # telas (a lista do Produtos 2, o cadastro aberto ou o Pedidos 2), nenhuma geral.
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    escondem = [
        seletor.strip()
        for seletores, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", sem_comentarios)
        if "display:none" in corpo
        for seletor in seletores.split(",")
        if seletor.strip().endswith("#refresh")
    ]
    assert escondem == [
        "body[data-screen=products]:not([data-product-editor=true]):not([data-products-tab=listings]) "
        "header #refresh",
        "body[data-product-editor=true] header #refresh",
        "body[data-screen=orders][data-orders-view=store] header #refresh",
        "body.embedded[data-screen=orders] header #refresh",
    ]


# M-122 (28/11/2026): a Condição é uma caixa de menu como a Cor (sem seta) e o menu dela tem 280px.
def test_m122_condicao_caixa_de_menu_e_menu_de_280px():
    css = _css()
    # A caixa da Condição segura o menu como as outras caixas de menu do cadastro.
    assert (
        ".product-head-cell[data-campo=condicao],"
        ".product-head-cell[data-campo=tipo_estoque]{position:relative}"
    ) in css
    assert _regra(css, ".p2-menu[data-p2-menu-box=condicao]") == "width:280px"
    # M-201 (30/11/2026): menu no padrão — opções de 12px em linhas de 24px (4px + 16px + 4px), como os
    # outros menus (.lst-menu, .pv-…), e a caixinha de 16px azul.
    assert _regra(css, ".p2-menu[data-p2-menu-box=condicao] .p2-menu-linha") == (
        "padding:4px 6px;font-size:12px;line-height:16px"
    )
    # Na tela estreita, o menu cabe na tela (o teto que todos os menus do cadastro já têm).
    assert "max-width:min(280px,calc(100vw - 32px))" in _regra(css, ".p2-menu")


# M-124…M-126 (28/11/2026): o cadastro do produto. O comportamento está em ui.cjs; aqui, as medidas
# dos pedidos no CSS (o que o navegador de mentira não confere: especificidade e quebra de tela).
def test_m124_real_e_anuncio_lado_a_lado_com_recuo_de_4px_e_sem_setinha():
    css = _css()
    # Subtítulo e caixas em duas colunas iguais com 6px de vão, sem quebra em janela estreita.
    assert _regra(css, ".p2-medida-sub,.p2-medida-par") == (
        "display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px"
    )
    assert _regra(css, ".p2-medida-sub") == (
        "font-size:11px;font-weight:400;line-height:12px;color:rgb(107,114,128)"
    )
    assert "@media" not in css[css.index(".p2-medida-sub,.p2-medida-par{") - 40 : css.index(".p2-medida-sub,.p2-medida-par{")]
    # As oito caixas com a regra das outras caixas do cadastro (seletor mais forte só para o recuo).
    assert (
        _regra(css, "#product-edit-form .product-head-cell .p2-medida-par input:not([type=checkbox]):not([type=hidden])")
        == "padding:0 4px"
    )
    assert ".p2-medida-par input[type=number]{-moz-appearance:textfield;appearance:textfield}" in css
    assert (
        ".p2-medida-par input[type=number]::-webkit-inner-spin-button,.p2-medida-par input[type=number]"
        "::-webkit-outer-spin-button{-webkit-appearance:none;margin:0}"
    ) in css
    # A Anúncio branca e digitável no modo Consulta (vence a trava geral do formulário).
    assert (
        "#product-edit-form.read-only .p2-medida-par input[data-p2-medida-anuncio]:not(:disabled)"
        "{pointer-events:auto;background:#fff}"
    ) in css
    # Simetria: a folga do subtítulo fica ACIMA do rótulo no CERTIFICADO, só com os grupos lado a lado.
    assert (
        "@media(min-width:1100px){.product-group[data-grupo=certificado]>.product-group-cells>"
        ".product-head-cell{padding-top:16px}}"
    ) in css


# M-141 (28/11/2026): a borda vermelha do obrigatório vazio saiu (pedido do dono: "Tire a marcação em
# vermelho dos quadros"). A regra da M-125 foi apagada (pintar por cima com cor fixa mudaria a borda da
# caixa com foco): nenhuma regra olha a marca data-p2-obrigatorio, e a caixa fica com a borda das outras
# caixas do cadastro. O vermelho que não é de obrigatório (a lixeira da Estrutura) continua.
def test_m141_obrigatorio_vazio_sem_borda_vermelha():
    css = _css()
    assert "data-p2-obrigatorio=vazio]:not([type=checkbox])" not in css
    assert "[data-p2-obrigatorio" not in css
    # M-694 (10/12/2026): o Valor recusado da subaba Manutenção do Pedidos tem borda vermelha. É a
    # lista de pedidos (.pm-grid), não o cadastro do Produto: as regras .pm-grid ficam fora desta
    # conta, e fora delas o único vermelho continua sendo a lixeira da Estrutura.
    fora_da_manutencao = re.sub(r"\.pm-grid [^{}]*\{[^{}]*\}", "", css)
    # M-748 e M-751 (11/12/2026): o Valor negativo dos Reembolsos do Pedidos é vermelho (pedido do
    # dono: "negativo vermelho, positivo verde"). É a letra do valor (.pr-valor), não uma borda do
    # cadastro: também fica fora desta conta.
    fora_da_manutencao = fora_da_manutencao.replace(".pr-valor.is-neg{color:rgb(220,38,38)}", "")
    assert fora_da_manutencao.count("rgb(220,38,38)") == 1
    assert css.count("rgb(220,38,38)") == 3
    assert ".pr-valor.is-neg{color:rgb(220,38,38)}" in css
    assert ".pm-grid .pm-valor-campo[aria-invalid=true]{border-color:rgb(220,38,38)}" in css
    assert "border-radius:4px;background:none;color:rgb(220,38,38);" in css
    # A borda de todas as caixas do cadastro (obrigatórias ou não) continua a mesma.
    caixas = "#product-edit-form .product-head-cell input:not([type=checkbox]):not([type=hidden]){height:28px"
    assert caixas in css
    assert "border:.75px solid rgb(229,231,235)" in _regra(css, ".p2-menu-caixa")
    # O " *", a marca e as dicas continuam: isso está em ui.cjs (M-125/M-141).


# M-142 (28/11/2026): o Certificado é uma caixa de menu (segura o menu como as outras) e o menu dele tem
# 480px, com rolagem e uma certificação por linha; na tela estreita, cabe na tela. O Modelo digitável
# usa a regra da DUIMP padrão (branca e clicável no modo Consulta).
def test_m142_certificado_menu_de_480px_e_modelo_digitavel_no_modo_consulta():
    css = _css()
    assert _regra(css, ".product-head-cell[data-campo=certificado]") == "position:relative"
    assert _regra(css, ".p2-menu[data-p2-menu-box=certificado]") == "width:480px;max-width:calc(100vw - 32px)"
    assert _regra(css, ".p2-menu[data-p2-menu-box=certificado] .p2-menu-linha>span") == (
        "min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"
    )
    assert "max-height:320px;overflow:auto" in _regra(css, ".p2-menu")
    assert (
        "#product-edit-form.read-only .p2-regra input:not(:disabled){pointer-events:auto;background:#fff;color:#21314b}"
    ) in css
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    assert '<label class="p2-regra"' in js[js.index("function productModeloInput") :]


# M-211 (01/12/2026): 1ª linha Nome (3 colunas) | Composição | Produto modelo | Cor | Formato | Código |
# Situação; "Modelo do certificado *" numa linha só, depois do Certificado (em tela larga a coluna dele
# não fica mais estreita que o rótulo); os menus da Composição (280px, com a estrutura em letra de máquina
# 12px cinza à direita) e do Produto modelo no padrão. O comportamento está em ui.cjs.
# M-595 (07/12/2026): o Modelo do certificado perdeu o " *" (com ou sem certificado); o resto igual.
def test_m211_composicao_e_produto_modelo_na_linha_1_e_modelo_do_certificado_numa_linha_so():
    css = _css()
    # M-251 (02/12/2026): o Nome passou a 2 colunas (test_m251_…).
    assert _regra(css, ".product-group-cells>[data-campo=nome]") == "grid-column:span 2"
    assert ".product-head-cell[data-campo=composicao],.product-head-cell[data-campo=produto_modelo],.product-head-cell[data-campo=cor]," in css
    assert _regra(css, ".product-group[data-grupo=certificado] [data-campo=modelo]>label") == "white-space:nowrap"
    assert (
        "@media(min-width:1100px){.product-group[data-grupo=certificado]>.product-group-cells{grid-template-columns:"
        "minmax(0,1fr) minmax(0,1fr) minmax(min-content,1fr) minmax(0,1fr) minmax(0,1fr) minmax(0,1fr)}}"
    ) in css
    assert _regra(css, ".p2-menu[data-p2-menu-box=composicao]") == "width:280px"
    estrutura = _regra(css, ".p2-menu-estrutura")
    for parte in ("margin-left:auto", "monospace", "font-size:12px", "color:rgb(107,114,128)", "white-space:nowrap"):
        assert parte in estrutura, parte
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    # M-251: + produto_modelo_fabricante entre produto_modelo e cor. M-518/M-525 (06/12/2026): + Compras e
    # Vendas logo depois da Situação (test_m518_…).
    assert (
        "campos:['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao',"
        "'compras','vendas']}]" in js
    )
    caixa = js[js.index("function productModeloInput") :]
    caixa = caixa[: caixa.index("\n}")]
    assert ">Modelo do certificado<input " in caixa and 'aria-label="Modelo do certificado"' in caixa
    assert " *" not in caixa and "data-p2-obrigatorio" not in caixa and "p2Marca" not in caixa


def test_m518_compras_e_vendas_na_mesma_linha_so_onde_as_caixas_cabem():
    """M-518/M-525 (revisão, 06/12/2026): Compras e Vendas logo depois da Situação. As 11 colunas (Nome 2 +
    9 caixas) só a partir de 1520px de janela, onde cada caixa tem 100px ou mais; de 1100px a 1519px a grade
    de 9 colunas de antes, com Compras e Vendas na linha de baixo, embaixo de Código e Situação. Medido
    num Chrome de verdade com a ficha do kit b113.16.20.24: com 11 colunas em 1280px as caixas tinham 79px
    e o Código saía cortado (61px para 77px de texto); agora, em 1280px, caixas de 100px (o Código cabe,
    82/82, e o "Trocar código" com 93px), e em 1520px 11 caixas de 101px."""
    css = _css()
    linha = ".product-group[data-grupo=descricao]>.product-group-cells"
    assert "@media(min-width:1520px){" + linha + "{--p2-colunas:11}}" in css
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # Fora da quebra de 1520px, a DESCRIÇÃO fica com as 9 colunas de sempre (o padrão da grade).
    assert sem_comentarios.count("--p2-colunas:11") == 1
    assert linha + "{--p2-colunas:11}" not in sem_comentarios.replace(
        "@media(min-width:1520px){" + linha + "{--p2-colunas:11}}", ""
    )
    media = css[css.index("@media(min-width:1100px) and (max-width:1519.98px){") :]
    media = media[: media.index("\n}")]
    assert linha + ">[data-campo=compras]{grid-column:8;margin-top:12px}" in media
    assert linha + ">[data-campo=vendas]{grid-column:9;margin-top:12px}" in media
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    assert "'codigo','situacao','compras','vendas']}]" in js


def test_m126_m251_fotos_medidas_na_linha_de_caracteristicas_com_o_botao_de_fotos():
    # M-251 (02/12/2026): "Fotos medidas" saiu da faixa do título DIMENSÕES e é a 4ª caixa de
    # Características (p2-midia-cell, como Fotos salvado): as regras dela no título saíram (nada mais as
    # usa) e a faixa dos títulos continua a mesma nos três grupos.
    css = _css()
    assert ".product-group-head>[data-campo=fotos_medidas]" not in css
    assert "p2-midia-titulo" not in css
    js = "".join(
        (STATIC / f).read_text(encoding="utf-8")
        for f in ("product-details.js", "product-characteristics.js")
    )
    assert "p2-midia-titulo" not in js and "cabeca:'fotos_medidas'" not in js
    assert '`<label class="p2-midia-cell">Fotos medidas${' in js
    assert (
        _regra(css, ".p2-midia-cell") == "grid-template-rows:auto 28px;align-items:center;justify-items:start"
    )
    # O botão é o mesmo do quadro Fotos (28px, raio 8px, 12px/500).
    assert "min-width:5.5rem;height:28px;padding:0 10px;border:1px solid;border-radius:8px;" in css


# M-251 (02/12/2026): a 1ª linha Nome (2 colunas) | Composição | Produto modelo | Produto modelo fabricante
# | Cor | Formato | Código (SKU) | Situação. Em tela larga (1100px ou mais), o rótulo que não cabe quebra
# entre palavras e as caixas continuam alinhadas (subgrade: a faixa do rótulo, com o texto embaixo, a da
# caixa e a do "Trocar código"); abaixo de 1100px, as regras de sempre (4 por linha, o Nome na linha
# inteira; a caixa nova aparece mesmo vazia, porque tem o rótulo). A caixa é da classe p2-regra: branca e
# digitável no modo Consulta, cinza travada. Conferido também num Chrome de verdade (1100, 1440 e 1920px:
# as 8 caixas da linha 1 na mesma altura, com o rótulo novo em 2 ou 3 linhas). O comportamento está em
# ui.cjs.
def test_m251_produto_modelo_fabricante_na_linha_1_com_as_caixas_alinhadas():
    css = _css()
    assert _regra(css, ".product-group-cells>[data-campo=nome]") == "grid-column:span 2"
    # M-358: a 1ª linha é o grupo DESCRIÇÃO.
    linha = ".product-group[data-grupo=descricao]>.product-group-cells"
    larga = css[css.index("@media(min-width:1100px){\n " + linha) :]
    larga = larga[: larga.index("\n}")]
    for regra in (
        linha + "{row-gap:0}",
        linha + ">.product-head-cell{display:grid;grid-row:span 3;"
        "grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr)}",
        linha + ">.product-head-cell>label{grid-row:span 2;"
        "grid-template-rows:subgrid;align-items:end}",
        linha + ">.product-head-cell>:not(label){justify-self:start}",
    ):
        assert regra in larga, regra
    # Abaixo de 1100px, as regras de hoje: nada da subgrade, o Nome na linha inteira, 4 e 2 por linha; a
    # caixa vazia que some é a sem rótulo (:empty), e a nova sempre tem o rótulo.
    estreita = css[css.index("@media(max-width:1099.98px){\n .product-head-row") :]
    estreita = estreita[: estreita.index("}\n}") + 1]
    assert "subgrid" not in estreita
    assert ".product-group-cells>[data-campo]:empty{display:none}" in estreita
    assert css.count("subgrid") == 2
    # Branca e digitável no modo Consulta; travada, cinza (as regras da p2-regra, sem cor nova).
    assert (
        "#product-edit-form.read-only .p2-regra input:not(:disabled){pointer-events:auto;background:#fff;color:#21314b}"
        in css
    )
    assert ".p2-regra input:disabled{background:#f6f7f9;color:#4a5568}" in css
    assert ".p2-regra input::placeholder{color:#9aa6b8}" in css
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    caixa = js[js.index("function productFabricanteInput") :]
    caixa = caixa[: caixa.index("\n}")]
    assert '<label class="p2-regra"${title}>Produto modelo fabricante<input data-p2-fabricante maxlength="60"' in caixa
    assert "name=" not in caixa, "fora do Salvar produto"
    for texto in ("Bling", "bling"):
        assert texto not in caixa
    assert "data-p2-fabricante" not in _mudanca(js), "M-362: grava sozinho, não conta como mudança"


# M-127/M-128 (28/11/2026): a coluna Condição na letra das outras (o comportamento está em ui.cjs) e o
# selo de Fotos / Embalagem da lista: 11px/500, texto rgb(7,89,133), fundo rgb(240,249,255), borda de
# 0,75px rgb(186,230,253), raio 4px, 20px de altura, recuo 1px 8px; sem arquivo, "—" em rgb(107,114,128).
def test_m128_selo_da_lista_de_fotos_e_embalagem():
    css = _css()
    selo = _regra(css, ".p2-grid .p2-list-midia")
    for parte in (
        "display:inline-flex;",
        "height:20px;",
        "padding:1px 8px;",
        "border:.75px solid rgb(186,230,253);",
        "border-radius:4px;",
        "background:rgb(240,249,255);",
        "color:rgb(7,89,133);",
        "font-size:11px;font-weight:500;",
        "white-space:nowrap;",
        "vertical-align:middle;",
    ):
        assert parte in selo, parte
    assert "cursor:default" in selo, "fora da moldura não é clicável"
    assert _regra(css, ".p2-grid button.p2-list-midia") == "cursor:pointer"
    assert _regra(css, ".p2-grid .p2-list-midia-none") == "color:rgb(107,114,128)"
    # A linha da lista continua com 34px e as células centralizadas como o Código.
    assert f"{GRADE}>tbody>tr{{height:34px}}" in css
    # Sem seta e sem desenho: só o texto.
    js = LISTA_JS.read_text(encoding="utf-8")
    corpo = js[js.index("function p2MidiaCell") : js.index("// O que a janela da moldura mudou numa linha")]
    assert "<svg" not in corpo and "lucide(" not in corpo


# M-129 (28/11/2026): o quadro do estoque com 400px, nunca mais largo que os 45% de antes (45% do que
# sobra depois do vão de 16px), e a lista com o resto; na janela estreita, um embaixo do outro, como
# antes. Os cinco números com o nome em cima e o valor embaixo, nos mesmos 34px da linha (3 + 13 + 14
# + 3 + a borda de 1px; *{box-sizing:border-box}); o título e a Observação cortam com reticências.
# Medido no Chrome (sem janela) com a tela de verdade: diferença zero entre as linhas dos dois lados.
def test_m129_estoque_com_400px_e_as_mesmas_alturas():
    css = _css()
    assert _regra(css, ".p2-split") == (
        "display:grid;grid-template-columns:minmax(0,1fr) min(400px,calc((100% - 16px)*.45));"
        "column-gap:16px;align-items:start"
    )
    assert "@media(max-width:900px){.p2-split{grid-template-columns:minmax(0,1fr);row-gap:16px}" in css
    assert _regra(css, ".p2-grid.p2-facts") == "table-layout:fixed"
    # M-354 (03/12/2026): seis quadros (Tag de envio antes de Entradas), com 2px de recuo lateral e as
    # larguras do pedido: 20, 15, 12, 18, 17,5 e 17,5%.
    assert _regra(css, f"{GRADE}>tbody>tr>td.p2-fact") == "height:34px;padding:3px 2px"
    assert ".p2-facts col:nth-child(5),.p2-facts col:nth-child(6){width:17.5%}" in css
    larguras = [_regra(css, f".p2-facts col:nth-child({n})") for n in (1, 2, 3, 4)]
    assert larguras == ["width:20%", "width:15%", "width:12%", "width:18%"]
    caixa = _regra(css, ".p2-fact-box")
    assert "display:flex;flex-direction:column;" in caixa and "text-align:left" in caixa
    assert _regra(css, ".p2-fact-box>span,.p2-fact-box>strong") == (
        "display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"
    )
    # 3 + 13 + 14 + 3 + 1 = 34: a altura da linha não muda.
    assert 3 + 13 + 14 + 3 + 1 == 34
    assert "*{box-sizing:border-box}" in (STATIC / "style.css").read_text(encoding="utf-8")
    # As linhas de 24px (título / cabeçalho da lista) e 34px (o resto) continuam as mesmas.
    assert f"{GRADE}>thead>tr,{GRADE}>tbody>tr.p2-row-head{{height:24px}}" in css
    assert ".p2-moves>thead>tr{height:34px}" in css
    # M-254: sem o nome. O código (quando aparece) numa linha só, com reticências; Entrada, Saída e
    # Transferir inteiros (test_m254_…).
    assert "min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" in _regra(css, ".p2-side-code")
    assert "min-width:max-content" in _regra(css, ".p2-side-tip")
    # Data, Entrada e Saída com as larguras de antes; a Observação fica com o resto (corta, sem quebrar).
    assert _regra(css, ".p2-grid .p2-col-date") == "width:120px"
    assert _regra(css, ".p2-grid .p2-col-qty") == "width:72px"
    celula = _regra(css, f"{GRADE}>tbody>tr>td")
    assert "white-space:nowrap;overflow:hidden;text-overflow:ellipsis" in celula


# M-186/M-187 (30/11/2026): o CERTIFICADO com 6 caixas (EAN, Modelo, Certificado, Número, Validade,
# Garantia) na mesma largura de antes (span 5 da grade de 9) e DIMENSÕES igual; o EAN digitável usa a
# regra do Modelo (branca e clicável no modo Consulta: classe p2-regra) e grava à parte. O
# comportamento está em ui.cjs.
def test_m186_m187_certificado_com_seis_caixas_e_ean_como_o_modelo():
    css = _css()
    assert _regra(css, ".product-group[data-grupo=certificado]>.product-group-cells") == "--p2-colunas:6"
    assert _regra(css, ".product-head-row>.product-group[data-grupo=certificado]") == "grid-column:span 5"
    assert _regra(css, ".product-group[data-grupo=dimensoes]>.product-group-cells") == "--p2-colunas:4"
    assert _regra(css, ".product-head-row>.product-group[data-grupo=dimensoes]") == "grid-column:span 4"
    assert (
        "#product-edit-form.read-only .p2-regra input:not(:disabled){pointer-events:auto;background:#fff;color:#21314b}"
    ) in css
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    caixa = js[js.index("function productEanInput") :]
    assert '<label class="p2-regra"' in caixa and "data-p2-ean" in caixa and 'inputmode="numeric"' in caixa
    assert 'maxlength="20"' in caixa and " name=" not in caixa[: caixa.index("</label>")]
    # M-211: o Modelo (do certificado) depois do Certificado.
    assert "campos:['ean','certificado','modelo','numero','validade','garantia']" in js
    assert "data-p2-ean" not in _mudanca(js), "M-362: grava sozinho, não conta como mudança"


# M-238 (02/12/2026, Prévia 68): Produtos 2 (Anúncios, Produto x Anúncio, Produtos) e Pedidos 2 no padrão
# das tabelas do DaVinci, por cima do tema (o cabeçalho e as cores estão em test_tema_davinci.py; a tela de
# verdade, em pedidos2.cjs, anuncios.cjs, produto_anuncio.cjs e ui.cjs). Um bloco só, à parte, entre o
# comentário "M-238 (02/12/2026" e o "fim M-238" (o que vier depois dele no arquivo é de outro pedido): as
# regras de antes continuam (os testes acima) e tudo o que muda a tela vale só dentro do DaVinci
# (html[data-tema]) e na tela (@media screen) — o /erp aberto sozinho e o papel ficam como sempre.
# M-267 (02/12/2026): o cabeçalho e a linha com o mouse pegam também o .fx-grid (Anúncios Flex, Pedidos Flex e o
# aviso de pedidos sem peça); na linha com o mouse, a de "nenhum resultado" do Flex (tr.fx-vazio) fica de fora.
LISTAS = ":is(.p2-list,.lst-grid,.pxa-grid,.pv-grid,.fx-grid)"
M238_INICIO, M238_FIM = "/* M-238 (02/12/2026", "/* fim M-238 */"
# A linha com o mouse: menos a linha aberta, a de "nenhum resultado" e a célula aberta (td.is-open).
M238_MOUSE = f":root[data-tema] {LISTAS}>tbody>tr:not(.is-open,.pv-vazio,.fx-vazio):hover>td:not(.empty,.is-open)"


def _m238():
    """O CSS inteiro, o bloco da M-238 (do comentário de início ao "fim M-238") e as regras de dentro do
    @media screen dele, sem os comentários."""
    css = _css()
    inicio = css.index(M238_INICIO)
    bloco = css[inicio : css.index(M238_FIM, inicio)]
    tela = bloco[bloco.index("\n@media screen{\n") + len("\n@media screen{\n") : bloco.index("\n}\n/* No papel")]
    return css, bloco, re.sub(r"/\*.*?\*/", "", tela, flags=re.S)


def test_m238_bloco_a_parte_so_na_tela_e_so_dentro_do_davinci():
    css, bloco, tela = _m238()
    # Um começo e um fim só (02/12/2026: o fim marcado deixa outro pedido colar regras depois do bloco).
    assert css.count(M238_INICIO) == 1 and css.count(M238_FIM) == 1
    assert css.index(M238_FIM) > css.index(M238_INICIO)
    regras = re.findall(r"([^{}]+)\{([^{}]*)\}", tela)
    assert len(regras) >= 15
    for seletor, _ in regras:
        for parte in seletor.strip().split(",:root"):
            assert (parte if parte.startswith(":root") else ":root" + parte).startswith(":root[data-tema]"), seletor
        # Nunca o .p2-grid inteiro: o estoque à direita (Entrada, Saída, "Por kit") fica como está.
        assert ".p2-grid" not in seletor, seletor
    # Fora da tela, só as variáveis (a cor do cabeçalho de cada tema) e o papel (test_tema_davinci.py).
    sem_comentarios = re.sub(r"/\*.*?\*/", "", bloco, flags=re.S)
    antes_da_tela, depois_da_tela = sem_comentarios.split("\n@media screen{\n")
    assert [s.strip() for s, _ in re.findall(r"([^{}]+)\{([^{}]*)\}", antes_da_tela)] == [
        ":root",
        ":root[data-tema=amarelo]",
        ":root[data-tema=azul-marinho]",
        ":root[data-tema=rosa]",
        ":root[data-tema=roxo]",
        ":root[data-tema=verde]",
    ]
    papel = depois_da_tela[depois_da_tela.index("\n}\n") + 3 :].strip()
    assert papel.startswith("@media print{:root[data-tema]{--tema:") and papel.endswith("}}") and papel.count("{") == 2
    # As regras de antes não mudaram (o /erp aberto sozinho): cabeçalho branco no Produtos e cinza-claro no
    # Anúncios e no Pedidos 2, linha vertical no Anúncios, sombra nas colunas fixas, filtro ligado na borda.
    for antes in (
        ".p2-grid>thead>tr>th,.p2-grid>tbody>tr>th{padding:0 8px;border:0;background:#fff;font-size:11px;font-weight:600;",
        ".lst-grid>thead>tr>th{background:rgb(243,244,246);text-align:center}",
        ".lst-grid>thead>tr>th+th,.lst-grid>tbody>tr>td+td{border-left:1px solid rgb(229,231,235)}",
        "position:sticky;left:0;z-index:1;box-shadow:inset -1px 0 0 rgb(229,231,235)}",
        "position:sticky;left:34px;z-index:2;box-shadow:inset -1px 0 0 rgb(229,231,235)}",
        ".pv-grid>thead>tr>th{background:rgb(243,244,246);",
        ".catalog-bar .catalog-bar-button.is-filtered{border-color:var(--tema-400)}",
        ":root{--accent:#285be7;--muted:#8a9ab1;--line:#cbd6e5;color:#121b2d;background:#f7f9fb;",
        "\nbody{background:#f7f9fb}",
    ):
        assert antes in css, antes


def test_m238_abas_e_filtro_ligado_cheios_na_cor_tambem_com_o_mouse():
    css, _, tela = _m238()
    # As abas já estão no padrão: 34px (linha 20 + 6 + 6 + borda 1 + 1), recuo 12px, 14px/400, raio 8px, 8px
    # entre elas; a ligada na cor (regras de antes).
    aba = _regra(css, f"{TELA} #products-view-tabs button")
    for parte in ("font-size:14px;", "font-weight:400;", "line-height:20px;", "padding:6px 12px;", "border-radius:8px;", "border:1px solid rgb(229,231,235);"):
        assert parte in aba, parte
    assert _regra(css, f"{TELA} #products-view-tabs") == "gap:8px"
    assert _regra(css, f"{TELA} #products-view-tabs button.active") == "background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)"
    # Com o mouse a ligada continua cheia (sem o escurecer do style.css).
    assert (
        f":root[data-tema] {TELA} #products-view-tabs button.active:hover"
        "{background-color:var(--tema);border-color:var(--tema);color:var(--tema-sobre);filter:none}"
    ) in tela
    # Filtro ligado (os do Pedidos 2 e o Layout, que acende também com os filtros da M-229): cheio, com e sem o
    # mouse; a seta acompanha a letra (currentColor).
    assert (
        ":root[data-tema] .catalog-bar .catalog-bar-button.is-filtered,:root[data-tema] .catalog-bar .catalog-bar-button.is-filtered:hover"
        "{background-color:var(--tema);border-color:var(--tema);color:var(--tema-sobre);filter:none}"
    ) in tela
    assert 'stroke="currentColor"' in LISTA_JS.read_text(encoding="utf-8").split("const catalogBarIcons=")[0].split("const lucide=")[1]
    # Caixinhas na cor da caixinha: as bolinhas do Layout (a regra antiga com rgb(40,91,231) fica para o
    # /erp sozinho, onde a --tema-caixa é o mesmo #285be7) e as tags do Copiar produto (M-231).
    assert (
        ":root[data-tema] .catalog-bar .p2-layout-menu input[type=radio],:root[data-tema] .p2-copy-tags input[type=radio]{accent-color:var(--tema-caixa)}"
    ) in tela
    # O botão principal das janelas (Incluir/Transferir estoque, Copiar produto…) na cor;
    # Cancelar e Fechar (.secondary) ficam brancos.
    assert (
        ":root[data-tema] .product-supplier-dialog .form-footer button:not(.secondary)"
        "{background-color:var(--tema);color:var(--tema-sobre)}"
    ) in tela
    assert "{background-color:var(--tema-forte);filter:none}" in tela


def test_m238_as_quatro_listas_cabecalho_linha_com_o_mouse_sem_linha_vertical():
    _, _, tela = _m238()
    # Cabeçalho inteiro na cor do cabeçalho, letra preta 11px/700, quebra só entre palavras.
    assert (
        f":root[data-tema] {LISTAS}>thead>tr>th{{background-color:var(--tema-cabecalho);color:var(--tema-cabecalho-texto);"
        "font-size:11px;font-weight:700;line-height:14px;text-transform:none;letter-spacing:0;white-space:normal;word-break:normal;overflow-wrap:normal}"
    ) in tela
    # A linha com o mouse inteira (tr:hover>td: as fixas também), menos a aberta, a de "nenhum resultado" e a
    # célula aberta.
    assert M238_MOUSE + "{background-color:var(--tema-cabecalho)}" in tela
    # Célula branca, 12px/400, letra do sistema rgb(15,23,41): a regra do .p2-grid (nada a mudar); os códigos
    # saem da letra de máquina; a 2ª linha da Situação do Anúncios com 12px/400.
    assert ":root[data-tema] .lst-grid .lst-code,:root[data-tema] .pv-grid .pv-mono{font-family:inherit}" in tela
    # Na letra das células também (o .lst-mark é cinza, rgb(107,114,128); a 2ª linha, não).
    assert (
        ":root[data-tema] .lst-grid .lst-motivo>.lst-mark{font-size:12px;font-weight:400;line-height:16px;color:rgb(15,23,41)}"
    ) in tela
    celula = _regra(_css(), f"{GRADE}>tbody>tr>td")
    assert "background:#fff;font-size:12px;font-weight:400;line-height:16px;color:rgb(15,23,41)" in celula
    assert "border-top:1px solid rgb(229,231,235)" in celula
    # Nenhuma regra nova pinta a célula fora o mouse (a linha aberta do Pedidos 2 e as cores das células ficam).
    pintam = [sel.strip() for sel, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", tela) if ">td" in sel and "background" in corpo]
    assert pintam == [M238_MOUSE]
    # Sem linha vertical nem sombra; colunas fixas com fundo opaco (branco no corpo, a cor do cabeçalho em cima).
    assert ":root[data-tema] .lst-grid>thead>tr>th+th,:root[data-tema] .lst-grid>tbody>tr>td+td{border-left:0}" in tela
    assert (
        ":root[data-tema] .pxa-grid>thead>tr>th.pxa-nome,:root[data-tema] .pxa-grid>tbody>tr>td.pxa-nome,"
        ":root[data-tema] .pv-grid>thead>tr>.pv-numero,:root[data-tema] .pv-grid>tbody>tr>.pv-numero{box-shadow:none}"
    ) in tela
    assert ".pv-grid>tbody>tr.is-open>td.pv-pick{box-shadow:inset 2px 0 0 var(--tema)}" in _css(), "a barra da linha aberta fica"
    assert "box-shadow:inset" not in tela and "border-right" not in tela
    # UMA moldura de 0,75px e raio de 4px.
    assert (
        ":root[data-tema] .product-list .p2-list-frame,:root[data-tema] .lst-frame,:root[data-tema] .pv-frame"
        "{border:.75px solid rgb(229,231,235);border-radius:4px}"
    ) in tela


def test_m238_anuncios_ate_a_moldura_pedidos2_no_centro_e_fundo_branco():
    _, _, tela = _m238()
    # Anúncios (não o Produto x Anúncio) estica até a moldura; o min-width em px vem do style da tabela.
    assert ":root[data-tema] .lst-grid:not(.pxa-grid){min-width:100%!important}" in tela
    assert "table.style.minWidth=`${px}px`" in (STATIC / "listings-tab.js").read_text(encoding="utf-8")
    # Pedidos 2: cabeçalho e células no centro, o "Pedido marketplace" (.pv-numero) à esquerda.
    assert ":root[data-tema] .pv-grid>thead>tr>th,:root[data-tema] .pv-grid>tbody>tr>td{text-align:center}" in tela
    assert ":root[data-tema] .pv-grid>thead>tr>.pv-numero,:root[data-tema] .pv-grid>tbody>tr>.pv-numero{text-align:left}" in tela
    assert '<th class="pv-numero">Pedido marketplace</th>' in (STATIC / "pedidos2.js").read_text(encoding="utf-8")
    assert "text-align" not in re.sub(r":root\[data-tema\] \.pv-grid[^{]*\{text-align:(center|left)\}", "", tela)
    # Fundo da página branco (só dentro do DaVinci) e o do quadro em volta (ErpTelas.vue) também.
    assert ":root[data-tema],:root[data-tema] body{background:#fff}" in tela
    vue = (Path(__file__).resolve().parents[2] / "web" / "components" / "ErpTelas.vue")
    if vue.exists():
        quadro = vue.read_text(encoding="utf-8").split(".erp-tela {")[1].split("}")[0]
        assert "background: #fff;" in quadro and "#f7f9fb" not in quadro


# M-267 (02/12/2026, ajuste da M-238; pedido do dono: "cabeçalho e linha na mesma cor" em todas as tabelas):
# Anúncios Flex e Pedidos Flex (e o aviso de pedidos sem peça) com o cabeçalho e a linha com o mouse na cor
# do tema, como as 4 listas. Só as duas regras da M-238 ganham o .fx-grid (e a do mouse, o tr.fx-vazio):
# nenhuma outra regra do bloco o pega, e as regras próprias do Flex ficam como estão (valem no /erp aberto
# sozinho e no papel). A tela de verdade (as 6 cores e o mouse, linha a linha) está em flex.cjs.
def _virgulas(texto):
    """Separa por vírgula só no nível de fora (a vírgula de dentro de :is(…)/:not(…) fica)."""
    partes, prof, atual = [], 0, ""
    for ch in texto:
        prof += (ch == "(") - (ch == ")")
        if ch == "," and prof == 0:
            partes.append(atual)
            atual = ""
        else:
            atual += ch
    return [*partes, atual]


def _especificidade(seletor):
    """(ids, classes/atributos/pseudo-classes, tipos) de um seletor; :is/:not/:has contam o argumento mais
    pesado e :where não conta (a regra do navegador). Só o necessário para os seletores deste arquivo."""
    a = b = c = 0
    i = 0
    while i < len(seletor):
        ch = seletor[i]
        if ch == ":" and seletor[i + 1] != ":":
            nome = re.match(r":([\w-]+)", seletor[i:]).group(1)
            i += len(nome) + 1
            if i < len(seletor) and seletor[i] == "(":
                prof, j = 0, i
                while True:
                    prof += (seletor[j] == "(") - (seletor[j] == ")")
                    if prof == 0:
                        break
                    j += 1
                dentro, i = seletor[i + 1 : j], j + 1
                if nome in ("is", "not", "has"):
                    x = max(_especificidade(p.strip()) for p in _virgulas(dentro))
                    a, b, c = a + x[0], b + x[1], c + x[2]
                elif nome != "where":
                    b += 1
            else:
                b += 1
        elif ch == "#":
            a += 1
            i += len(re.match(r"#[\w-]+", seletor[i:]).group(0))
        elif ch == ".":
            b += 1
            i += len(re.match(r"\.[\w-]+", seletor[i:]).group(0))
        elif ch == "[":
            b += 1
            i = seletor.index("]", i) + 1
        elif re.match(r"[A-Za-z]", ch):
            c += 1
            i += len(re.match(r"[\w-]+", seletor[i:]).group(0))
        else:
            i += 1
    return (a, b, c)


def test_m267_flex_no_cabecalho_e_na_linha_com_o_mouse_das_listas():
    css, bloco, tela = _m238()
    cabecalho = f":root[data-tema] {LISTAS}>thead>tr>th"
    # Só as duas regras ganham o .fx-grid, e a do mouse o tr.fx-vazio (o resto delas como na M-238, conferido
    # em test_m238_as_quatro_listas_cabecalho_linha_com_o_mouse_sem_linha_vertical).
    regras = [(s.strip(), corpo) for s, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", tela)]
    assert [s for s, _ in regras if ".fx-grid" in s] == [cabecalho, M238_MOUSE]
    assert [s for s, _ in regras if ".fx-vazio" in s] == [M238_MOUSE]
    assert LISTAS == ":is(.p2-list,.lst-grid,.pxa-grid,.pv-grid,.fx-grid)"
    assert ":not(.is-open,.pv-vazio,.fx-vazio):hover>td" in M238_MOUSE
    # Nada mais do Flex no bloco: sem .fp-grid, sem a moldura, sem as marcas das linhas.
    for fora in (".fp-grid", ".fp-sem-peca-grid", ".fx-frame", "data-fp-row", "is-ligar", "is-desligar", "is-aguardando", "is-nao-pronta"):
        assert fora not in re.sub(r"/\*.*?\*/", "", bloco, flags=re.S), fora
    # As regras próprias do Flex ficam, fora do bloco (o /erp aberto sozinho e o papel): cabeçalho cinza-claro,
    # as marcadas para ligar/desligar em rgb(249,250,251), a barra laranja da aguardando, o cinza da conta não
    # pronta, a linha vazia; no Pedidos Flex, a linha com o mouse rgb(249,250,251) e a aberta no Raio-X.
    fora_do_bloco = css.replace(bloco, "")
    for antes in (
        ".fx-grid>thead>tr>th{background:rgb(243,244,246)}",
        ".fx-grid>tbody>tr.is-ligar>td,.fx-grid>tbody>tr.is-desligar>td{background:rgb(249,250,251)}",
        ".fx-grid>tbody>tr.is-aguardando>td:first-child{box-shadow:inset 3px 0 0 rgb(245,158,11)}",
        ".fx-grid>tbody>tr.is-nao-pronta>td{color:rgb(107,114,128)}",
        ".fx-grid>tbody>tr.fx-vazio>td{height:68px;text-align:center;color:rgb(107,114,128)}",
        ".fp-grid>tbody>tr[data-fp-row]:hover>td{background:rgb(249,250,251)}",
        ".fp-grid>tbody>tr.is-open>td{background:var(--tema-50)}",
        ".fp-grid>tbody>tr.is-open>td:first-child{box-shadow:inset 3px 0 0 var(--tema)}",
        ".fp-grid>tbody>tr.is-atencao>td:first-child{box-shadow:inset 3px 0 0 rgb(225,29,72)}",
    ):
        assert antes in fora_do_bloco, antes
    # As tabelas do Flex são .fx-grid; a linha de "nenhum resultado"/"Carregando…" é tr.fx-vazio. M-710 (10/12/2026):
    # a do Anúncios Flex (flex-tab.js) saiu com a vista; ficam as duas do Pedidos Flex.
    tab = (STATIC / "flex-tab.js").read_text(encoding="utf-8")
    ped = (STATIC / "flex-pedidos.js").read_text(encoding="utf-8")
    assert '<table class="p2-grid fx-grid">' not in tab and '<tr class="fx-vazio">' not in tab
    assert '<table class="p2-grid fx-grid fp-grid">' in ped and '<table class="p2-grid fx-grid fp-sem-peca-grid">' in ped
    assert '<tr class="fx-vazio">' in ped
    # Dentro do DaVinci as duas regras passam por cima de toda regra do Flex que pinta o cabeçalho ou a célula
    # (o mouse do Pedidos Flex, as marcadas para ligar/desligar, o cinza-claro do cabeçalho): pesam mais.
    assert _especificidade(M238_MOUSE) == (0, 6, 3) and _especificidade(cabecalho) == (0, 3, 3)
    assert _especificidade(".fp-grid>tbody>tr[data-fp-row]:hover>td") == (0, 3, 3)
    pintam_flex = [
        (parte.strip(), corpo)
        for seletor, corpo in re.findall(r"([^{}@]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", fora_do_bloco, flags=re.S))
        for parte in _virgulas(seletor)
        if re.search(r"\.(fx|fp)-[\w-]*grid\b", parte) and re.search(r">(td|th)(:[\w-]+(\([^)]*\))?)*\s*$", parte)
    ]
    assert len(pintam_flex) >= 8
    for parte, corpo in pintam_flex:
        if re.search(r"(^|;)background(-color)?:", corpo):
            alvo = M238_MOUSE if re.search(r">td\b", parte) else cabecalho
            assert _especificidade(parte) < _especificidade(alvo), parte
        if parte.endswith(">th") and re.search(r"(^|;)(color|font-size|font-weight):", corpo):
            assert _especificidade(parte) < _especificidade(cabecalho), parte


# M-254 (02/12/2026): o painel de estoque com Entrada, Saída e Transferir no lugar do Incluir, sem o nome
# do produto, e a linha da lista aberta no painel azul-clara. O padrão da Prévia 68 (como a M-238) só
# dentro do DaVinci (html[data-tema]) e só na tela (@media screen). O comportamento está em ui.cjs.
def _bloco_m254(css):
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    inicio = sem_comentarios.index("@media screen{\nhtml[data-tema] .p2-side")
    fim = sem_comentarios.index("\n}\n", inicio)
    return sem_comentarios, sem_comentarios[inicio : fim + 2]


def test_m254_tres_botoes_numa_linha_com_a_mesma_largura_e_sem_o_nome():
    css = _css()
    js = (STATIC / "product-stock.js").read_text(encoding="utf-8")
    # O nome saiu (CSS e tela); o código, quando aparece, é quem encurta.
    assert ".p2-side-name" not in css and "p2-side-name" not in js
    assert _regra(css, ".p2-side-code") == (
        "flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
        "font-size:12px;font-weight:400;line-height:16px"
    )
    # Os três no painel todo, com a mesma largura (nunca menores que o próprio texto).
    assert _regra(css, ".p2-side-actions") == "display:flex;align-items:center;gap:4px;flex:1 1 auto;min-width:0"
    assert _regra(css, ".p2-side-tip") == "display:inline-flex;flex:1 1 0;min-width:max-content"
    assert _regra(css, ".p2-grid .p2-side-tip>.p2-side-button") == "flex:1 1 auto"
    # A altura de hoje (20px) e Entrada e Saída na cor do tema (is-primary).
    assert "height:20px;min-height:20px;" in _regra(css, ".p2-grid .p2-side-button")
    assert ".p2-grid .p2-side-button.is-primary{background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)}" in css
    assert "button(' is-primary','data-stock-include','Entrada',include)" in js
    assert "button(' is-primary','data-stock-saida','Saída',exit)" in js
    assert "button('','data-stock-transfer','Transferir',transfer)" in js


def test_m254_linha_aberta_azul_clara_em_todo_tema_e_com_o_mouse():
    css = _css()
    assert ".p2-list>tbody>tr.is-open>td,.p2-list>tbody>tr.is-open:hover>td{background-color:rgb(239,246,255)}" in css
    # Sem a barra azul; a célula do Estoque continua com o contorno.
    assert "tr.is-open>td:first-child{box-shadow" not in css.split(".p2-list>tbody>tr.is-open>td")[1].split("@media")[0]
    assert ".p2-grid>tbody>tr>td.p2-stock-cell.is-open{outline:2px solid var(--tema);outline-offset:-2px}" in css
    # O <tr> da lista ganha is-open quando é o produto do painel.
    # M-363: a linha é do número (a do código aberto em qualquer das tags dela).
    assert "<tr${l.todos.includes(sideStockSku)?' class=\"is-open\"':''}>" in (STATIC / "catalog.js").read_text(encoding="utf-8")


def test_m254_previa_68_no_painel_so_com_o_tema_e_na_tela():
    css = _css()
    sem_comentarios, bloco = _bloco_m254(css)
    regras = re.findall(r"([^{}]+)\{([^{}]*)\}", bloco[len("@media screen{") :])
    # Toda regra do bloco é do painel e só vale com html[data-tema] (dentro do DaVinci).
    for seletor, _ in regras:
        for parte in seletor.strip().split(","):
            assert parte.startswith("html[data-tema] .p2-side "), parte
    corpo = {seletor.strip(): decl for seletor, decl in regras}
    assert corpo[
        "html[data-tema] .p2-side .p2-grid>thead>tr>.p2-num,html[data-tema] .p2-side .p2-grid>tbody>tr>.p2-num,"
        "html[data-tema] .p2-side .p2-grid>tbody>tr>td.p2-fact+td.p2-fact"
    ] == "border-left:0"
    assert corpo["html[data-tema] .p2-side .p2-fact-box"] == "text-align:center"
    assert corpo["html[data-tema] .p2-side .p2-moves>thead>tr>th,html[data-tema] .p2-side .p2-moves>tbody>tr>td"] == "text-align:center"
    assert corpo["html[data-tema] .p2-side .p2-moves>thead>tr>th"] == (
        "background-color:var(--tema-cabecalho,rgb(229,231,235));color:var(--tema-cabecalho-texto,rgb(15,23,41));"
        "font-size:11px;font-weight:700"
    )
    assert corpo["html[data-tema] .p2-side .p2-moves>tbody>tr:hover>td:not(.empty)"] == (
        "background-color:var(--tema-cabecalho,rgb(229,231,235))"
    )
    assert corpo["html[data-tema] .p2-side .p2-moves:not(.p2-parts)>tbody>tr>td"] == "font-size:12px"
    assert corpo["html[data-tema] .p2-side .p2-moves:not(.p2-parts) .p2-col-date"] == "width:116px"
    assert corpo["html[data-tema] .p2-side .p2-moves:not(.p2-parts) .p2-col-qty"] == "width:52px"
    # Nos 116px, a data inteira ("05/11/2026 09:00", medida no Chrome): 4px de recuo de cada lado.
    assert corpo["html[data-tema] .p2-side .p2-moves:not(.p2-parts)>tbody>tr>td:first-child"] == (
        "padding-left:4px;padding-right:4px"
    )
    # Só cores que o ERP já tinha (o cinza do traço e a letra das células). As variáveis do tema vêm
    # da M-238 (no :root); o bloco só as usa, não define nenhuma.
    for cor in set(re.findall(r"rgb\([^)]*\)", bloco)):
        assert sem_comentarios.count(cor) > bloco.count(cor), f"cor nova: {cor}"
    assert ":root{--tema-cabecalho:rgb(229,231,235);--tema-cabecalho-texto:rgb(15,23,41)}" in sem_comentarios
    assert "--tema-cabecalho:" not in bloco and "--tema-cabecalho-texto:" not in bloco
    # Sem tema, o traço e as larguras de antes continuam (test_m40 / test_m129).
    assert _regra(css, ".p2-grid .p2-col-date") == "width:120px"
    assert _regra(css, ".p2-grid .p2-col-qty") == "width:72px"
    assert ".p2-grid>tbody>tr>td.p2-fact+td.p2-fact{border-left:1px solid rgb(229,231,235)}" in css
    # A Observação numa linha (reticências na tela) e o texto inteiro na dica.
    js = (STATIC / "product-stock.js").read_text(encoding="utf-8")
    assert '<td class="p2-obs"${note?` title="${esc(note)}"`:\'\'}>' in js


# M-255 (02/12/2026): "Tabela de estoque" no fim do Layout. Desligada e sem produto aberto, não há quadro
# de estoque: a lista ocupa a largura toda (o vão e o lugar do quadro também). No menu, o traço fino é o
# mesmo do alto da lista de colunas (nenhuma cor nova) e a caixinha usa a linha e o rótulo das colunas. O
# comportamento está em ui.cjs.
def test_m255_sem_quadro_a_lista_na_largura_toda_e_o_traco_da_tabela_de_estoque():
    css = _css()
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # Com o quadro, a grade de antes (test_m129); sem ele, a lista é a única filha e passa as duas colunas.
    assert _regra(css, ".p2-split>.p2-split-list:only-child") == "grid-column:1/-1"
    assert sem_comentarios.index(".p2-split{") < sem_comentarios.index(".p2-split>.p2-split-list:only-child{")
    assert "@media(max-width:900px){.p2-split{grid-template-columns:minmax(0,1fr);row-gap:16px}" in css
    # O traço: 1px rgb(229,231,235), o mesmo de .p2-layout-options; as letras e a linha das caixas das colunas.
    assert _regra(css, ".p2-layout-extra") == "margin-top:4px;border-top:1px solid rgb(229,231,235);padding-top:4px"
    assert "border-top:1px solid rgb(229,231,235)" in _regra(css, ".p2-layout-options")
    js = LISTA_JS.read_text(encoding="utf-8")
    assert '<div class="p2-layout-extra"><div class="p2-layout-row"><label><input type="checkbox" data-layout-tabela-estoque ' in js
    assert ">Tabela de estoque</label>" in js
    # Chave própria, fora das colunas (p2ListColumns) e do Excel.
    assert "const P2_SIDE_TABLE_KEY='erp.produtos2.tabela_estoque';" in js
    colunas = js[js.index("const p2ListColumns=[") : js.index("].map(([key,label,head,width])")]
    excel = js[js.index("const excelColumns=") : js.index("\n", js.index("const excelColumns="))]
    for trecho in (colunas, excel):
        assert "tabela" not in trecho.lower() and "Tabela de estoque" not in trecho
    # Desligada e sem produto: o quadro não é desenhado.
    estoque = (STATIC / "product-stock.js").read_text(encoding="utf-8")
    assert "if(!product)return p2SideTableOn()?'<aside class=\"p2-side\" aria-label=\"Estoque do produto\">" in estoque


# M-256 (02/12/2026): a aba Movimentação. O comportamento está em movimentacao.cjs; aqui, o CSS dela: um
# arquivo próprio, carregado logo depois do bling-layout.css (para não mexer nele junto com os outros
# pedidos do dia), com as larguras do pedido (as mesmas do movColunas do product-movement.js) e só as
# cores do tema (M-238): nenhum azul escrito à mão.
MOV_CSS = STATIC / "product-movement.css"


def test_m256_css_da_movimentacao_carrega_depois_do_bling_layout():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/assets/bling-layout.css">\n  <link rel="stylesheet" href="/assets/product-movement.css">' in html
    assert html.count("product-movement.css") == 1 and html.count("product-movement.js") == 1


def test_m256_larguras_iguais_no_css_e_no_js():
    css = MOV_CSS.read_text(encoding="utf-8")
    js = (STATIC / "product-movement.js").read_text(encoding="utf-8")
    colunas = dict(re.findall(r"\['(\w+)','[^']*','[^']*',(\d+)\]", js.split("const movColunas=[", 1)[1].split("].map(", 1)[0]))
    # M-383 (03/12/2026): entram Condição e Estoque (as tags de envio, 50px cada, e o Total, 64px). M-386: e os
    # Pedidos enviados e conferidos, 80px, com o título em duas linhas. M-627 (07/12/2026): Centro de custo e Produto
    # categoria, 110px cada, logo depois do Código. M-872 (14/12/2026): a Financeiro, 80px, a última.
    assert colunas == {
        "produto_modelo": "118", "cor": "88", "condicao": "88", "code": "104", "centro_custo": "110", "categoria": "110", "estoque": "64",
        "entrada": "68", "saida": "68", "saldo": "68", "reserva": "68", "pedidos_enviados": "80", "pedidos_conferidos": "80", "conferido": "80",
        "financeiro": "80",
    }
    assert _regra(css, ".mov-grid>thead>tr>th[data-column^=pedidos]") == "white-space:normal"
    # M-386: o contador, mais comprido, quebra linha na tela estreita; só nesta aba.
    assert _regra(css, ".mov-list .catalog-bar-count") == "white-space:normal"
    for chave, largura in colunas.items():
        assert re.search(rf"\.mov-grid \.mov-col-{chave}[,{{][^}}]*width:{largura}px", css), chave
    assert "MOV_TAG_COL=50" in js and _regra(css, ".mov-grid .mov-col-tag") == "width:50px"
    assert "MOV_DESC_MIN=240" in js, "a Descrição nunca com menos de 240px"
    assert "const MOV_COLUNAS_KEY='erp.produtos2.movimentacao.colunas'" in js


def test_m256_linha_e_numero_abertos_com_as_cores_do_tema_so_na_tela():
    css = MOV_CSS.read_text(encoding="utf-8")
    tela = css.split("@media screen{", 1)[1].split("\n}", 1)[0]
    # A linha: o fundo claro do tema (rgb(239,246,255) no Azul), sem a barra da linha aberta do Pedidos 2.
    assert ".mov-grid>tbody>tr.is-open>td{background:var(--tema-50)}" in tela
    assert "inset" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S), "sem a barra azul"
    # O número: o mesmo contorno do estoque aberto da lista Produtos.
    aberto = _regra(_css(), ".p2-grid>tbody>tr>td.p2-stock-cell.is-open")
    assert f".mov-grid>tbody>tr>td.is-open{{{aberto}}}" in tela
    assert "--tema-50:rgb(239,246,255)" in _css()
    # Sem cor nova: só as variáveis do tema; nenhum azul do tema escrito à mão (fora dos comentários).
    regras = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for azul in ("rgb(37,99,235)", "rgb(29,78,216)", "#285be7", "rgb(239,246,255)", "rgb(219,234,254)", "rgb(96,165,250)"):
        assert azul not in regras, azul


# M-383 a M-385 (03/12/2026): a linha por produto. O comportamento está em movimentacao.cjs.
def test_m383_cabecalho_recuo_total_tag_clicada_e_caixinha_travada():
    css = MOV_CSS.read_text(encoding="utf-8")
    # 48px de cabeçalho (dois andares de 24px, os do .p2-grid, ou um só), como na lista Produtos.
    assert _regra(_css(), ".p2-grid>thead>tr,.p2-grid>tbody>tr.p2-row-head") == "height:24px"
    assert _regra(css, ".mov-grid>thead>tr:only-child") == "height:48px"
    # 2px de recuo lateral só nas colunas de menos de 90px; o Total em negrito.
    assert _regra(css, ".mov-grid>thead>tr>th.mov-fina,.mov-grid>tbody>tr>td.mov-fina") == "padding-left:2px;padding-right:2px"
    assert "const movFina=c=>c.width<90?' mov-fina':'';" in (STATIC / "product-movement.js").read_text(encoding="utf-8")
    assert _regra(css, ".mov-grid .mov-total .p2-stock") == "font-weight:700"
    # A tag clicada: contorno de 2px na cor de link do tema, só na tela.
    tela = css.split("@media screen{", 1)[1].split("\n}", 1)[0]
    assert ".mov-grid>tbody>tr>td.is-clicada{outline:2px solid var(--tema-texto);outline-offset:-2px}" in tela
    # O tique e o traço do Conferido na cor do tema: a regra de toda caixinha, que a aba não troca.
    assert "accent-color:var(--tema-caixa)" in re.search(r"\}input\[type=checkbox\]\{([^}]*)\}", _css()).group(1)
    assert "accent-color" not in css and "opacity" not in css.split("@media screen{", 1)[0]


# M-628 (07/12/2026): a linha de Total, embaixo da tabela da Movimentação. O comportamento está em movimentacao.cjs; aqui,
# o visual do pedido: linha de 40px, 12px em negrito, padding 8px 6px, o traço de cima das linhas e fundo branco; os
# totais no centro e "Total dos N produtos" à esquerda.
def test_m628_linha_de_total_da_movimentacao():
    css = MOV_CSS.read_text(encoding="utf-8")
    assert _regra(css, ".mov-grid>tfoot>tr") == "height:40px"
    celula = _regra(css, ".mov-grid>tfoot>tr>td")
    for parte in ("padding:8px 6px;", "border-top:1px solid rgb(229,231,235);", "background:#fff;", "font-size:12px;", "font-weight:700;", "text-align:center;"):
        assert parte in celula, parte
    assert _regra(css, ".mov-grid>tfoot>tr>td.mov-soma-texto") == "text-align:left"
    # O traço é o mesmo das linhas da lista.
    assert "border-top:1px solid rgb(229,231,235)" in _regra(_css(), ".p2-grid>tbody>tr>td")


def test_m256_caixinhas_da_data_como_as_dos_menus_da_barra():
    css = MOV_CSS.read_text(encoding="utf-8")
    # "Uma função só" com o Pedidos 2 (M-257): as caixinhas da Data são as do app.js (periodoCaixinhas)
    # dentro de um .catalog-bar-options.pv-data-atalhos, sem regra própria aqui. No .lst-menu: 16px na cor
    # do tema, texto 12px, linha de 24px (16 + 4 + 4); o clique no texto também marca (label).
    assert "data-atalhos" not in css
    js = (STATIC / "product-movement.js").read_text(encoding="utf-8")
    assert "<div class=\"catalog-bar-menu lst-menu mov-menu-data\"" in js
    assert "<div class=\"catalog-bar-options pv-data-atalhos\">${periodoCaixinhas('data-mov-atalho',movAtalho)}</div>" in js
    tudo = _css()
    assert _regra(tudo, ".catalog-bar .pv-data-atalhos") == "border-top:0;padding:0 0 4px"
    caixa = _regra(tudo, ".catalog-bar .lst-menu input[type=checkbox],.catalog-bar .lst-menu input[type=radio]")
    assert caixa == "width:16px;height:16px;min-height:16px;margin:0;padding:0;flex:none;accent-color:var(--tema-caixa)"
    assert _regra(tudo, ".catalog-bar .lst-menu .catalog-bar-options label,.catalog-bar .lst-menu .catalog-bar-line") == "font-size:12px;line-height:16px"
    linha = _regra(tudo, ".catalog-bar .catalog-bar-options label")
    assert "padding:4px;" in linha and "cursor:pointer" in linha
    # O quadro de Entradas/Saídas: "Data e hora" com os 120px da .p2-grid .p2-col-date (nos 116px de antes,
    # "02/12/2026 20:00" saía cortado com "…").
    assert _regra(css, ".mov-quadro .mov-q-data") == "width:120px" == _regra(tudo, ".p2-grid .p2-col-date")
    # As páginas iguais às da lista Produtos.
    for fim in ("", ">div", " .action", " .action:hover", " .action:disabled"):
        assert _regra(css, f".mov-list .reference-pager.p2-pager{fim}") == _regra(_css(), f".product-list .reference-pager.p2-pager{fim}"), fim


# M-276 (02/12/2026): VENDA com o NCM entre Condição de venda e DUIMP padrão, uma coluna cada (o grupo não
# muda de largura). M-358 (03/12/2026): sem a Tag de envio e a Prioridade, 8 caixas iguais em 8 colunas.
# Abaixo de 1100px, as regras de sempre (4 por linha; 2 abaixo de 620px) e o NCM à vista mesmo vazio (a caixa vazia
# que some é a sem rótulo, :empty; a do NCM sempre tem o rótulo). A caixa é da classe p2-regra: branca e
# digitável no modo Consulta, cinza travada, o cinza da sugestão no placeholder (sem cor nova). O
# comportamento está em ui.cjs.
def test_m276_ncm_em_venda_com_a_duimp_em_uma_coluna():
    css = _css()
    assert _regra(css, ".product-head-row>.product-group[data-grupo=venda]") == "grid-column:1/-1"
    assert ".product-group-cells{display:grid;gap:16px;grid-template-columns:repeat(var(--p2-colunas,9),minmax(0,1fr))}" in css
    assert _regra(css, ".product-group[data-grupo=venda]>.product-group-cells") == "--p2-colunas:8"
    # M-533 (06/12/2026): NCM e DUIMP padrão foram para a aba Fiscal; regra deles só lá (nenhuma em VENDA).
    sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for campo in ("duimp_padrao", "ncm"):
        for seletor in re.findall(r"[^{}]*\[data-campo=" + campo + r"\][^{}]*\{", sem_comentarios):
            assert "[data-grupo=fiscal]" in seletor and "venda" not in seletor, seletor
    estreita = css[css.index("@media(max-width:1099.98px){\n .product-head-row") :]
    estreita = estreita[: estreita.index("}\n}") + 1]
    assert ".product-group-cells>[data-campo]:empty{display:none}" in estreita
    for regra in (
        "#product-edit-form.read-only .p2-regra input:not(:disabled){pointer-events:auto;background:#fff;color:#21314b}",
        ".p2-regra input:disabled{background:#f6f7f9;color:#4a5568}",
        ".p2-regra input::placeholder{color:#9aa6b8}",
    ):
        assert regra in css, regra
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    # M-533 (06/12/2026): VENDA sem NCM e DUIMP padrão (foram, iguais, para a aba Fiscal); o resto na mesma ordem.
    assert "campos:['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial']" in js
    assert "const P2_FISCAL=['origem_fiscal','ncm','duimp_padrao'];" in js
    caixa = js[js.index("function productNcmInput") :]
    caixa = caixa[: caixa.index("\n}")]
    # M-595 (07/12/2026): o NCM obrigatório, com o " *" (e a marca, em ui.cjs).
    # 07/12/2026 (M-600): o " *" só no Simples; no Composto (p2EhKit), sem ele e sem a marca (ui.cjs confere os dois).
    assert "const p2FiscalObrigatorio=product=>!p2EhKit(product);" in js
    rotulo = "NCM${obrigatorio?' *':''}"
    assert f'<label class="p2-regra"${{title}}>{rotulo}<input data-p2-ncm maxlength="20" autocomplete="off" aria-label="NCM"' in caixa
    assert "name=" not in caixa, "fora do Salvar produto"
    ncm = js[js.index("// M-276 (02/12/2026): NCM no grupo VENDA") : js.index("// A janela da Condição de venda")]
    # O cadastro fiscal do ERP não muda: o código (fora dos comentários) não usa tax_ncm, product.tax.save
    # nem comando do ERP; nenhum texto cita o Bling.
    codigo = "\n".join(linha for linha in ncm.splitlines() if not linha.lstrip().startswith("//"))
    for proibido in ("tax_ncm", "product.tax.save", "command("):
        assert proibido not in codigo, proibido
    assert "rulesRequest('PUT',rulesUrl(sku),{ncm:limpo.ncm})" in codigo
    assert "Bling" not in ncm and "bling" not in ncm
    assert "data-p2-ncm" not in _mudanca(js), "M-362: grava sozinho, não conta como mudança"


# M-533 (06/12/2026): a aba Fiscal, a última (Envio, Especificações[, Estrutura], Fiscal): uma linha com Origem fiscal
# (largo, 3 colunas), NCM (1) e DUIMP padrão (largo, 3) na grade de 9; abaixo de 1100px a Origem fiscal na linha
# inteira; abaixo de 620px a DUIMP padrão também. O menu da Origem fiscal com 480px (cabe na tela estreita), no padrão
# dos menus. A ficha continua abrindo na Envio. O comportamento está em ui.cjs.
def test_m533_aba_fiscal_com_origem_ncm_e_duimp():
    css = _css()
    largo = (
        ".product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=origem_fiscal],"
        ".product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=duimp_padrao]"
    )
    assert _regra(css, largo) == "grid-column:span 3"
    assert "@media(max-width:1099.98px){.product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=origem_fiscal]{grid-column:1/-1}}" in css
    assert "@media(max-width:619.98px){.product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=duimp_padrao]{grid-column:1/-1}}" in css
    assert _regra(css, ".p2-menu[data-p2-menu-box=origem_fiscal]") == "width:480px;max-width:calc(100vw - 32px)"
    # Revisão (06/12/2026): a coluna do rótulo da Origem fiscal não cresce até o texto inteiro — sem isto, no Chrome, a
    # caixa passava da célula e cobria o NCM e a DUIMP padrão, sem "…" (a medida de verdade: fiscal_largura.cjs).
    assert _regra(css, ".product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=origem_fiscal]>label") == "grid-template-columns:minmax(0,1fr)"
    # Sem cor nova: a caixinha na cor do tema, como as outras.
    assert _regra(css, ".p2-menu[data-p2-menu-box=origem_fiscal] .p2-menu-linha input[type=checkbox]") == "accent-color:var(--tema-caixa)"
    js = (STATIC / "product-details.js").read_text(encoding="utf-8")
    assert "const P2_FISCAL=['origem_fiscal','ncm','duimp_padrao'];" in js
    assert "...(kit?[['structure','Estrutura',()=>productStructureEditor(product,consulta,menus.tipo_estoque)]]:[]),['fiscal','Fiscal',()=>productFiscal(cells)]];" in js
    # O PUT da Origem fiscal só com ela (como o NCM), sem comando do ERP nem o Bling.
    escolha = js[js.index("async function p2ChooseOrigem") :]
    escolha = escolha[: escolha.index("\n}")]
    assert "rulesRequest('PUT',rulesUrl(sku),{origem_fiscal:value})" in escolha
    for proibido in ("command(", "product.tax.save", "Bling", "bling"):
        assert proibido not in escolha, proibido
    assert "origem_fiscal" not in _mudanca(js), "grava sozinha, não conta como mudança"


# M-371 (03/12/2026): as tags de envio embaixo de Estoque, no Layout, e o quadro do filtro (o mesmo no Layout, no
# botão Estoque da barra e no Excel). O comportamento está em ui.cjs.
def test_m371_tags_no_layout_e_quadro_do_estoque_com_as_medidas_do_pedido():
    css = _css()
    assert _regra(css, ".catalog-bar .p2-layout-menu .p2-layout-tag>label") == "padding-left:24px"
    assert "font-size:12px;font-weight:400" in _regra(css, ".p2-layout-tag>span")
    assert _regra(css, ".p2-layout-filter[data-layout-filter-box=stock]") == "margin-left:4px"
    grade = _regra(css, ".p2-estoque")
    assert "grid-template-columns:40px repeat(3,minmax(0,1fr))" in grade
    assert "font-size:12px;font-weight:400;line-height:24px" in grade
    assert _regra(css, ".p2-estoque>b") == "font-size:11px;font-weight:600;line-height:22px;text-align:center;text-transform:none"
    # As caixinhas como as dos outros menus da barra: 16px, na cor do tema.
    assert _regra(css, ".catalog-bar .p2-estoque input[type=checkbox]") == _regra(css, ".catalog-bar .lst-menu input[type=checkbox],.catalog-bar .lst-menu input[type=radio]")
    # O menu rola; nenhuma cor nova e nenhum texto cita o Bling.
    assert "overflow-y:auto" in _regra(css, ".catalog-bar .catalog-bar-menu:has(.p2-estoque)")
    bloco = css[css.index("/* M-371") : css.index("@media(max-width:900px){.p2-split{")]
    assert set(re.findall(r"#[0-9a-f]{3,6}\b|rgb\([^)]*\)", bloco)) <= {"rgb(229,231,235)", "rgb(15,23,42)"}
    js = (STATIC / "product-list.js").read_text(encoding="utf-8")
    assert "Bling" not in js[js.index("function p2EstoqueQuadro") : js.index("// Passa nos filtros")]


# M-529 (06/12/2026), item 5: "Fotos no MEGA" no fim do menu Configuração (veio da sub-aba Produtos da tela Vendas).
# O comportamento está em ui.cjs; aqui, as cores (as dos selos de Fotos, nenhuma nova) e que nenhum texto cita o Bling.
def test_m529_mega_no_menu_configuracao_com_as_cores_dos_selos_de_fotos():
    css = _css()
    bloco = css[css.index("/* M-529") : css.index("/* M-231 (02/12/2026): Incluir")]
    usadas = set(re.findall(r"#[0-9a-f]{3,6}\b|rgb\([^)]*\)", bloco))
    # As do selo .p2-midia (is-ok, is-ambar, is-ver) e o cinza das linhas do menu.
    midia = css[css.index(".p2-midia{") : css.index(".p2-midia-none")]
    assert usadas <= set(re.findall(r"rgb\([^)]*\)", midia)) | {"rgb(229,231,235)", "rgb(107,114,128)"}
    assert "border-top:1px solid rgb(229,231,235)" in _regra(css, ".catalog-bar .p2-mega")
    assert _regra(css, ".catalog-bar .p2-mega[hidden]") == "display:none"
    assert "border-radius:999px" in _regra(css, ".catalog-bar .p2-mega-selo")
    assert _regra(css, ".catalog-bar .p2-mega-selo.is-ok").startswith(
        _regra(css, ".p2-midia.is-ok")
    )
    js = LISTA_JS.read_text(encoding="utf-8")
    mega = js[js.index("const megaP2=") : js.index("// M-231 (02/12/2026): Incluir ▾ — ")]
    mega += js[js.index("// M-529: os botões do MEGA") : js.index("document.addEventListener('change'")]
    assert "Bling" not in mega and "bling" not in mega
    # As rotas de sempre do DaVinci, com o login da pessoa.
    for rota in ("/api/pricing/mega/status", "/api/pricing/mega/login", "/api/pricing/mega/sync", "/api/pricing/mega/counts/refresh", "/api/auth/me"):
        assert f"'{rota}'" in mega, rota
    assert "credentials:'same-origin'" in mega
