# ruff: noqa: E501 — as regras de CSS conferidas aqui são trechos exatos do bling-layout.css.
"""Tema do DaVinci nas telas do ERP (02/12/2026, pedido do dono: "o Pedidos tem que seguir a
adaptação de tema").

Dentro do DaVinci, Pedidos 2 e Estoque usam a cor que a pessoa escolheu na engrenagem (M-235). O
navigation.js repete no <html> da tela o `data-tema` do DaVinci e o fim do bling-layout.css tem as
seis cores. Este teste trava:

  • as cores do ERP são as do DaVinci (apps/web/assets/css/globals.css): o botão cheio é o
    `--primary`, a letra em cima é o `--primary-foreground` e a letra solta é a `--tema-texto`;
  • os fundos e as bordas claras são a cor misturada com branco, e o botão com o mouse, com preto;
  • sem `data-tema` (ERP aberto sozinho) valem os azuis que estavam escritos nas regras;
  • nenhuma regra voltou a escrever o azul do tema à mão (só o azul de aviso, que não é tema);
  • os nomes aceitos pela tela são os seis do DaVinci (useTema.ts).

A tela em si (abrir já na cor, acompanhar a troca) está no pedidos2.cjs."""

import colorsys
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "app" / "erp_local" / "static"
WEB = Path(__file__).resolve().parents[2] / "web"
GLOBALS = WEB / "assets" / "css" / "globals.css"
USE_TEMA = WEB / "composables" / "useTema.ts"

BRANCO, PRETO = (255, 255, 255), (0, 0, 0)
CLAROS = {
    "--tema-50": 0.07,
    "--tema-100": 0.15,
    "--tema-200": 0.27,
    "--tema-300": 0.45,
    "--tema-400": 0.68,
}
# O Azul de sempre: os valores que estavam escritos em cada regra antes do tema.
AZUL = {
    "--tema": "rgb(37,99,235)",
    "--tema-sobre": "#fff",
    "--tema-forte": "rgb(29,78,216)",
    "--tema-texto": "rgb(37,99,235)",
    "--tema-texto-forte": "rgb(29,78,216)",
    "--tema-caixa": "#285be7",
    "--tema-50": "rgb(239,246,255)",
    "--tema-100": "rgb(219,234,254)",
    "--tema-200": "rgb(191,219,254)",
    "--tema-300": "rgb(147,197,253)",
    "--tema-400": "rgb(96,165,250)",
}
# Azul de aviso (ponto e etiqueta "azul" ao lado de verde, âmbar e cinza): não é tema.
AZUL_DE_AVISO = (".fx-azul-fundo", ".pv-etiqueta-azul", ".fp-situacao.fp-azul::before")


def _css() -> str:
    return (STATIC / "bling-layout.css").read_text(encoding="utf-8")


def _variaveis(corpo: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;}]+?)\s*(?:;|$)", corpo))


def _rgb(hsl: str) -> tuple[int, int, int]:
    matiz, saturacao, luz = (float(x.rstrip("%")) for x in hsl.split())
    r, g, b = colorsys.hls_to_rgb(matiz / 360, luz / 100, saturacao / 100)
    return round(r * 255), round(g * 255), round(b * 255)


def _mistura(cor: tuple[int, int, int], outra: tuple[int, int, int], parte: float) -> str:
    r, g, b = (round(a * parte + b * (1 - parte)) for a, b in zip(cor, outra, strict=True))
    return f"rgb({r},{g},{b})"


def _texto(cor: tuple[int, int, int]) -> str:
    return "#fff" if cor == BRANCO else "rgb({},{},{})".format(*cor)


def _do_erp() -> dict[str, dict[str, str]]:
    return {
        nome: _variaveis(corpo)
        for nome, corpo in re.findall(r":root\[data-tema=([a-z-]+)\]\{([^}]*)\}", _css())
    }


def _do_davinci() -> dict[str, dict[str, str]]:
    css = GLOBALS.read_text(encoding="utf-8")
    claro = css.split("\n  .dark {")[0]  # o Noite só escurece o menu e a barra do DaVinci
    return {
        nome: _variaveis(corpo)
        for nome, corpo in re.findall(r'\[data-tema="([a-z-]+)"\]\s*\{([^}]*)\}', claro)
    }


def test_sem_tema_valem_os_azuis_de_sempre():
    css = _css()
    padrao = _variaveis(re.search(r"\n:root\{(--tema:[^}]*)\}", css).group(1))
    assert padrao == AZUL
    assert _variaveis(re.match(r":root\{([^}]*)\}", css).group(1))["--accent"] == "#285be7"


@pytest.mark.skipif(not GLOBALS.exists(), reason="sem o apps/web por perto")
def test_as_cores_sao_as_do_davinci():
    erp, davinci = _do_erp(), _do_davinci()
    # O Azul é o que a tela já era: não tem bloco próprio aqui.
    assert sorted(erp) == sorted(n for n in davinci if n != "azul")
    assert len(erp) == 5
    # O Azul do DaVinci (221 83.3% 53.1%) arredonda para rgb(36,99,235); a tela sempre escreveu o 37
    # (o #2563eb de origem) na maior parte das regras: um ponto de vermelho, a mesma cor.
    assert _rgb(davinci["azul"]["--primary"]) == (36, 99, 235)
    assert AZUL["--tema"] == "rgb(37,99,235)"
    for nome, v in erp.items():
        d = davinci[nome]
        cor, letra = _rgb(d["--primary"]), _rgb(d["--tema-texto"])
        esperado = {
            "--tema": _texto(cor),
            "--tema-sobre": _texto(_rgb(d["--primary-foreground"])),
            "--tema-forte": _mistura(cor, PRETO, 0.86),
            "--tema-texto": _texto(letra),
            "--tema-texto-forte": _mistura(letra, PRETO, 0.86),
            "--tema-caixa": _texto(cor),
            "--blue": _texto(letra),
            "--accent": _texto(letra),
            **{k: _mistura(cor, BRANCO, parte) for k, parte in CLAROS.items()},
        }
        assert v == esperado, nome
    # Só no Amarelo a letra em cima é preta e a letra solta é mais escura que a cor.
    assert [n for n, v in erp.items() if v["--tema-sobre"] != "#fff"] == ["amarelo"]
    assert [n for n, v in erp.items() if v["--tema-texto"] != v["--tema"]] == ["amarelo"]
    assert erp["roxo"]["--tema"] == "rgb(109,40,217)"  # o exemplo do pedido da M-235


def test_nenhuma_regra_escreve_o_azul_do_tema_a_mao():
    css = _css()
    azul = re.compile(
        r"rgb\(3[67],99,235\)|rgb\(29,78,216\)|rgb\(239,246,255\)|rgb\(219,234,254\)|rgb\(191,219,254\)|rgb\(147,197,253\)|rgb\(96,165,250\)|#285be7"
    )
    achadas = []
    for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        seletor = re.sub(r"/\*.*?\*/", "", seletor, flags=re.S).strip()
        if seletor == ":root" or seletor.endswith(AZUL_DE_AVISO):
            continue
        if azul.search(corpo):
            achadas.append(seletor)
    assert achadas == []
    # O azul de aviso continua azul em qualquer tema.
    assert ".fx-azul-fundo{background:rgb(37,99,235)}" in css
    assert ".fp-situacao.fp-azul::before{background:rgb(37,99,235)}" in css


def test_o_que_era_azul_na_tela_usa_as_variaveis():
    css = _css()
    for regra in (
        # Pedidos 2 (o que o dono mostrou em azul com o Rosa marcado) e os painéis
        ".catalog-bar .catalog-bar-primary{background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)}",
        ".catalog-bar .catalog-bar-primary:hover{background:var(--tema-forte);border-color:var(--tema-forte);color:var(--tema-sobre)}",
        ".fx-subtabs button.active{background:none;color:rgb(15,23,41);border-bottom-color:var(--tema)}",
        ".catalog-bar .catalog-bar-button.is-filtered{border-color:var(--tema-400)}",
        ".pv-grid>tbody>tr.is-open>td{background:var(--tema-50)}",
        ".pv-grid>tbody>tr.is-open>td.pv-pick{box-shadow:inset 2px 0 0 var(--tema)}",
        ".pv-painel .pv-botao.is-primario:hover{background:var(--tema-forte)}",
        ".pv-grid .pv-etiqueta{color:var(--tema-texto)}",
        # Estoque (a mesma folha): a aba ligada e a caixinha de marcar
        "body.embedded[data-screen=products] #products-view-tabs button.active{background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)}",
        "accent-color:var(--tema-caixa);margin:0}",
    ):
        assert regra in css, regra
    # O foco e os botões das regras antigas só mudam fora do Azul, sem passar por cima das regras da tela.
    assert (
        ":where(:root[data-tema]:not([data-tema=azul])) :is(input,select,textarea):focus{border-color:var(--tema);box-shadow:0 0 0 2px var(--tema-100)}"
        in css
    )
    assert (
        ":where(:root[data-tema]:not([data-tema=azul])) .action{background:var(--tema-50);color:var(--tema-texto)}"
        in css
    )


def test_a_tela_aceita_so_os_nomes_do_davinci_e_le_do_proprio_site():
    js = (STATIC / "navigation.js").read_text(encoding="utf-8")
    nomes = re.search(r"const TEMA_CORES=\[([^\]]*)\];", js).group(1)
    aceitos = re.findall(r"'([a-z-]+)'", nomes)
    assert aceitos == ["amarelo", "azul", "azul-marinho", "rosa", "roxo", "verde"]
    assert sorted(aceitos) == sorted([*_do_erp(), "azul"])
    if USE_TEMA.exists():
        ts = USE_TEMA.read_text(encoding="utf-8")
        assert (
            re.findall(r"\{ id: '([a-z-]+)', nome: '[^']+' \},", ts.split("TEMA_MENUS")[0])
            == aceitos
        )
    # Lê a cor do <html> do DaVinci (a janela em volta, do mesmo site) e confere o nome antes de usar.
    assert "window.parent.document.documentElement.getAttribute('data-tema')" in js
    assert "return TEMA_CORES.includes(cor)?cor:'';" in js
    assert "if(window.parent===window)return;" in js
    # Só dentro do DaVinci (a tela embutida); nada de cookie nem de pedido ao servidor para isso.
    assert (
        "document.body.classList.add('embedded');document.body.dataset.screen=page;temaAcompanhar();"
        in js
    )
    assert "davinci_tema" not in js and "document.cookie" not in js
