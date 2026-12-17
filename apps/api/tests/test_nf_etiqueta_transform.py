"""Transforma a etiqueta pra a "visualização" da impressão (item 2 da Fase 3b).

Cobre a camada PURA `transformar_etiqueta(pdf_bytes, nome?) -> bytes` com uma
etiqueta SINTÉTICA (sem depender de nenhum PDF de amostra): as 3 regras do
faturador — remetente=destinatário, sem bloco NF, sem logo do marketplace — e
a preservação do QR code.
"""

from __future__ import annotations

import fitz  # PyMuPDF
import pytest

from app.config import get_settings
from app.services.nf_etiqueta_transform import (
    EtiquetaTransformError,
    transformar_etiqueta,
)


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Aqui a
    DUIMP chega pronta (nada lê a chave), mas o módulo foi escrito com a regra de antes e a
    desliga só nele, como os outros da DUIMP; o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


_CHAVE = "35260730734713000140550040000029931203736630"

# PDF válido com zero páginas (o fitz não SALVA um doc sem páginas, então o
# caso "pdf_vazio" precisa vir de bytes montados à mão).
_PDF_SEM_PAGINAS = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
    b"trailer<</Root 1 0 R>>\n"
    b"%%EOF"
)


def _etiqueta_sintetica(*, com_logo: bool = True) -> bytes:
    """Monta uma etiqueta tipo Correios: DESTINATÁRIO/REMETENTE, bloco DANFE com
    a chave, um logo pequeno no topo (marketplace) e um QR quadrado (preservar).
    """
    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((20, 20), "DESTINATÁRIO", fontsize=7, fontname="helv")
    page.insert_text((20, 32), "Fulano De Tal", fontsize=8, fontname="helv")
    page.insert_text((20, 280), "REMETENTE", fontsize=7, fontname="helv")
    page.insert_text((20, 294), "Loja Origem XYZ", fontsize=8, fontname="helv")
    page.insert_text((20, 340), "DANFE SIMPLIFICADO - ETIQUETA", fontsize=6, fontname="helv")
    page.insert_text((20, 350), _CHAVE, fontsize=5, fontname="helv")
    page.insert_text(
        (5, 392), "SKU: 1; Total Items: 1; #UP123; Deadline:05/08/2026",
        fontsize=6, fontname="helv",
    )
    page.insert_text((5, 402), "1. dg053.sp+a001.sp", fontsize=6, fontname="helv")
    if com_logo:
        logo = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 79, 22), False)
        logo.set_rect(logo.irect, (200, 120, 255))
        page.insert_image(fitz.Rect(216, 14, 260, 27), pixmap=logo)
    qr = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 60), False)
    qr.set_rect(qr.irect, (0, 0, 0))
    page.insert_image(fitz.Rect(20, 60, 80, 120), pixmap=qr)
    return doc.tobytes()


def _etiqueta_jt() -> bytes:
    """Etiqueta tipo J&T (TikTok): o nome do destinatário começa um pouco à
    ESQUERDA do rótulo e a chave da NF vem solta, sem o rótulo DANFE/NF:.
    """
    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((42.9, 20), "DESTINATÁRIO", fontsize=7, fontname="helv")
    page.insert_text((34, 32), "yasmin", fontsize=8, fontname="helv")
    page.insert_text((34, 280), "REMETENTE:", fontsize=7, fontname="helv")
    page.insert_text((34, 292), "m**1", fontsize=8, fontname="helv")
    page.insert_text((60, 376), _CHAVE, fontsize=5, fontname="helv")
    return doc.tobytes()


def _etiqueta_ml() -> bytes:
    """Etiqueta tipo Mercado Livre: o bloco da NF fica no MEIO da etiqueta, com o
    destinatário e o código de barras de rastreio LOGO ABAIXO dele.
    """
    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((20, 20), "REMETENTE", fontsize=7, fontname="helv")
    page.insert_text((20, 32), "KFA Comercio Varejista", fontsize=8, fontname="helv")
    page.insert_text((20, 150), "DANFE SIMPLIFICADO", fontsize=6, fontname="helv")
    page.insert_text((20, 160), _CHAVE, fontsize=5, fontname="helv")
    page.insert_text((20, 200), "DESTINATÁRIO", fontsize=7, fontname="helv")
    page.insert_text((20, 212), "Daniel Do Carmo", fontsize=8, fontname="helv")
    page.insert_text((20, 230), "Rua Teste 100 - Sumaré/SP", fontsize=7, fontname="helv")
    barras = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 260, 40), False)
    barras.set_rect(barras.irect, (0, 0, 0))
    page.insert_image(fitz.Rect(20, 300, 280, 340), pixmap=barras)
    return doc.tobytes()


def _etiqueta_ml_correios() -> bytes:
    """Etiqueta ML postada nos Correios: o "NF:" aparece SOLTO no cabeçalho
    postal (Contrato/Sedex/PESO), colado no código de rastreio e no código de
    barras dele — e sem nenhuma chave de acesso na página.
    """
    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((20, 20), "NF: 1464559", fontsize=7, fontname="helv")
    page.insert_text((20, 30), "SHP: 47733455146", fontsize=7, fontname="helv")
    page.insert_text((20, 40), "Contrato: 9912278851", fontsize=7, fontname="helv")
    page.insert_text((20, 50), "AD779019760BR", fontsize=7, fontname="helv")
    barras = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 260, 40), False)
    barras.set_rect(barras.irect, (0, 0, 0))
    page.insert_image(fitz.Rect(20, 60, 280, 100), pixmap=barras)
    page.insert_text((20, 150), "DESTINATARIO", fontsize=7, fontname="helv")
    page.insert_text((20, 162), "Daniel do Carmo", fontsize=8, fontname="helv")
    return doc.tobytes()


def _etiqueta_ml_flex() -> bytes:
    """Etiqueta tipo Mercado Livre Flex: a 1ª página NÃO tem rótulo REMETENTE nem
    DESTINATÁRIO — o remetente vem SOLTO no topo (nome da loja, endereço,
    cidade/UF/CEP e Pack ID) logo abaixo da tarja de cabeçalho, com o logo do
    marketplace colado à esquerda. O nome do destinatário só existe na Declaração
    de Conteúdo (2ª página), onde REMETENTE e DESTINATÁRIO são colunas LADO A LADO.
    """
    doc = fitz.open()
    p0 = doc.new_page(width=300, height=442)
    p0.insert_text((10, 10), "UP2NYY220582  18/08/2026  13:02:07", fontsize=7, fontname="helv")
    p0.insert_text((64, 25), "Keila Lojas #1423186352", fontsize=7, fontname="helv")
    p0.insert_text((64, 36), "Estrada Particular Sadae Takagi 2235", fontsize=7, fontname="helv")
    p0.insert_text((64, 47), "Sao Bernardo do Campo BR-SP 09852070", fontsize=7, fontname="helv")
    p0.insert_text((64, 59), "Pack ID: 2000014590774099", fontsize=7, fontname="helv")
    p0.insert_text((51, 82), "XSP4", fontsize=7, fontname="helv")
    p0.insert_text((92, 199), "SSP36", fontsize=7, fontname="helv")
    p0.insert_text((33, 285), "Retira na JULLY BANHO E TOSA", fontsize=7, fontname="helv")
    logo = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 25, 18), False)
    logo.set_rect(logo.irect, (200, 120, 255))
    p0.insert_image(fitz.Rect(33, 17, 58, 35), pixmap=logo)
    barras = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 170, 52), False)
    barras.set_rect(barras.irect, (0, 0, 0))
    p0.insert_image(fitz.Rect(50, 100, 220, 152), pixmap=barras)

    p1 = doc.new_page(width=297, height=421)
    p1.insert_text((68, 25), "DECLARAÇÃO DE CONTEÚDO", fontsize=8, fontname="helv")
    p1.insert_text((55, 48), "REMETENTE", fontsize=7, fontname="helv")
    p1.insert_text((194, 48), "DESTINATÁRIO", fontsize=7, fontname="helv")
    for x_rot, x_val, valores in (
        (9, 34, ("Aguiar", "30734713000140", "09852070")),
        (152, 177, ("Júnior graça", "11728252890", "13423580")),
    ):
        for i, (rotulo, valor) in enumerate(
            zip(("NOME:", "CPF/CNPJ:", "CEP:"), valores)
        ):
            y = 59 + i * 7
            p1.insert_text((x_rot, y), rotulo, fontsize=6, fontname="helv")
            p1.insert_text((x_val, y), valor, fontsize=6, fontname="helv")
    return doc.tobytes()


_FONTE_REMETENTE = 5.98  # a real do bloco do remetente (etiqueta_291332.pdf)


def _etiqueta_remetente_multilinha() -> bytes:
    """Etiqueta dos Correios com a geometria REAL do bloco do remetente: rótulo
    "Remetente:" e, abaixo dele, nome / endereço / complemento a 9,2pt um do
    outro — nome e endereço caem os DOIS dentro da janela de busca do rótulo.
    """
    doc = fitz.open()
    page = doc.new_page(width=300, height=442)
    page.insert_text((28.8, 178.6), "DESTINATÁRIO", fontsize=6.8, fontname="helv")
    page.insert_text((24.3, 192.3), "walmir da Silva Xavier", fontsize=6.8, fontname="helv")
    fs = _FONTE_REMETENTE
    for i, linha in enumerate((
        "Remetente:",
        "Comercio JLLAS",
        "Rua Particular Flora Bulcao 70",
        "torre 3 apto 84 sl13",
    )):
        page.insert_text((24.3, 278.1 + i * 9.2), linha, fontsize=fs, fontname="helv")
    return doc.tobytes()


def _span_do_texto(pdf_bytes: bytes, trecho: str, *, abaixo_de: float = 0) -> dict:
    page = fitz.open(stream=pdf_bytes, filetype="pdf")[0]
    for bloco in page.get_text("dict")["blocks"]:
        for linha in bloco.get("lines", []):
            for span in linha["spans"]:
                if trecho in span["text"] and span["origin"][1] > abaixo_de:
                    return span
    raise AssertionError(f"{trecho!r} não encontrado")


def _texto(pdf_bytes: bytes, pagina: int = 0) -> str:
    return fitz.open(stream=pdf_bytes, filetype="pdf")[pagina].get_text()


def _imagens_renderizadas(pdf_bytes: bytes, pagina: int = 0) -> list[tuple[int, int]]:
    page = fitz.open(stream=pdf_bytes, filetype="pdf")[pagina]
    return [
        (round(r.width), round(r.height))
        for img in page.get_images(full=True)
        for r in page.get_image_rects(img[0])
    ]


def test_remetente_vira_destinatario():
    out = transformar_etiqueta(_etiqueta_sintetica())
    txt = _texto(out)
    # o nome antigo do remetente sumiu e virou o nome do destinatário
    assert "Loja Origem" not in txt
    assert txt.count("Fulano") == 2


def test_remetente_reescrito_no_tamanho_original():
    out = transformar_etiqueta(_etiqueta_remetente_multilinha())
    txt = _texto(out)
    assert "Comercio JLLAS" not in txt
    # só a linha do NOME entra na caixa: endereço e complemento ficam
    assert "Rua Particular Flora Bulcao 70" in txt
    assert "torre 3 apto 84 sl13" in txt
    # o nome sai na fonte e na baseline da linha que ele substituiu — antes
    # a fonte era derivada da altura de DUAS linhas e saía com o dobro.
    span = _span_do_texto(out, "walmir da Silva Xavier", abaixo_de=250)
    assert span["size"] == pytest.approx(_FONTE_REMETENTE, abs=0.05)
    assert span["origin"][1] == pytest.approx(278.1 + 9.2, abs=0.05)


def test_remove_bloco_nf():
    out = transformar_etiqueta(_etiqueta_sintetica())
    txt = _texto(out)
    assert "DANFE" not in txt
    assert _CHAVE not in txt


def test_remove_logo_preserva_qr():
    imgs = _imagens_renderizadas(transformar_etiqueta(_etiqueta_sintetica()))
    # o logo pequeno (79x22) sai; o QR quadrado (60x60) fica
    assert (60, 60) in imgs
    assert (79, 22) not in imgs


def test_logo_colado_no_codigo_de_triagem_nao_leva_a_letra():
    """17/12 (pedido 313325): etiqueta Temu/Anjun — o logo da Temu (51x36, fora da
    faixa "quadrada") fica colado no "SC-88"; o logo sai e o código fica inteiro."""
    doc = fitz.open()
    page = doc.new_page(width=283, height=435)
    logo = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 51, 36), False)
    logo.set_rect(logo.irect, (255, 120, 0))
    page.insert_image(fitz.Rect(72, 2, 123, 38), pixmap=logo)
    page.insert_text((121.0, 30), "SC-88", fontsize=24, fontname="hebo")
    page.insert_text((20, 120), "DESTINATÁRIO", fontsize=7, fontname="helv")
    page.insert_text((20, 132), "Valdineia Maria Siqueira", fontsize=8, fontname="helv")
    out = transformar_etiqueta(doc.tobytes())
    assert "SC-88" in _texto(out)
    assert (51, 36) not in _imagens_renderizadas(out)


def test_remove_rodape_picking():
    out = transformar_etiqueta(_etiqueta_sintetica())
    txt = _texto(out)
    assert "Total Items" not in txt
    assert "Deadline" not in txt
    assert "dg053.sp+a001.sp" not in txt
    # o resto da etiqueta continua lá
    assert "Fulano" in txt


def test_destinatario_nome_sobrepoe_o_lido():
    out = transformar_etiqueta(_etiqueta_sintetica(), destinatario_nome="Beltrano Oficial")
    txt = _texto(out)
    assert "Beltrano Oficial" in txt
    assert "Loja Origem" not in txt


def test_etiqueta_jt_nome_desalinhado_e_chave_sem_rotulo():
    txt = _texto(transformar_etiqueta(_etiqueta_jt()))
    # 1) o nome do destinatário é lido mesmo começando à esquerda do rótulo
    assert "m**1" not in txt
    assert txt.count("yasmin") == 2
    # 2) a chave da NF sai mesmo sem o rótulo DANFE/NF: como âncora
    assert _CHAVE not in txt


def test_etiqueta_ml_nao_corta_o_destinatario():
    # O bloco da NF no meio da etiqueta NÃO pode arrastar a faixa branca até o
    # fim da página (era o que apagava destinatário/endereço/barras no ML).
    out = transformar_etiqueta(_etiqueta_ml())
    txt = _texto(out)
    assert _CHAVE not in txt
    assert "DANFE" not in txt
    assert "KFA" not in txt
    assert txt.count("Daniel Do Carmo") == 2
    assert "Rua Teste 100" in txt
    assert (260, 40) in _imagens_renderizadas(out)


def test_etiqueta_ml_correios_preserva_cabecalho_postal():
    # O "NF:" solto no cabeçalho dos Correios NÃO pode virar âncora de bloco: a
    # faixa branca comia o rastreio, o código de barras dele e o destinatário.
    out = transformar_etiqueta(_etiqueta_ml_correios())
    txt = _texto(out)
    assert "NF:" not in txt
    assert "1464559" not in txt
    assert "AD779019760BR" in txt
    assert "Contrato: 9912278851" in txt
    assert "SHP: 47733455146" in txt
    assert "Daniel do Carmo" in txt
    assert (260, 40) in _imagens_renderizadas(out)


def test_etiqueta_ml_flex_troca_nome_e_preserva_o_resto_do_topo():
    # Sem rótulo REMETENTE na 1ª página: da 1ª linha some SÓ o nome da loja
    # (entra o destinatário, lido da Declaração na 2ª página) — endereço,
    # cidade/UF/CEP, Pack ID e o logo do ML FICAM (triagem do ML usa).
    out = transformar_etiqueta(_etiqueta_ml_flex())
    txt = _texto(out)
    for vazamento in ("Keila", "1423186352"):
        assert vazamento not in txt
    assert "Júnior graça" in txt
    # endereço/cidade do hub e o Pack ID continuam na etiqueta
    assert "Sadae Takagi 2235" in txt
    assert "Sao Bernardo do Campo BR-SP 09852070" in txt
    assert "Pack ID: 2000014590774099" in txt
    # roteirização e destinatário da etiqueta continuam lá
    assert "XSP4" in txt
    assert "SSP36" in txt
    assert "JULLY" in txt
    imgs = _imagens_renderizadas(out)
    assert (25, 18) in imgs       # logo do ML colado no bloco FICA
    assert (170, 52) in imgs      # código de barras do rastreio fica


def test_declaracao_apaga_cpf_e_cep_do_remetente():
    txt = _texto(transformar_etiqueta(_etiqueta_ml_flex()), pagina=1)
    # lado REMETENTE: nome trocado, documento e CEP apagados
    assert "Aguiar" not in txt
    assert "30734713000140" not in txt
    assert txt.count("Júnior graça") == 2
    # lado DESTINATÁRIO intacto
    assert "11728252890" in txt
    assert "13423580" in txt
    assert txt.count("09852070") == 0


def test_declaracao_nao_apaga_dados_quando_blocos_sao_empilhados():
    # Na etiqueta tipo Correios REMETENTE e DESTINATÁRIO ficam um embaixo do
    # outro — ali o corte horizontal não vale e nada pode ser apagado por ele.
    txt = _texto(transformar_etiqueta(_etiqueta_sintetica()))
    assert "Fulano" in txt


def test_pdf_invalido_levanta():
    with pytest.raises(EtiquetaTransformError):
        transformar_etiqueta(b"nao sou um pdf")


def test_pdf_vazio_levanta():
    with pytest.raises(EtiquetaTransformError):
        transformar_etiqueta(_PDF_SEM_PAGINAS)


def test_duimp_no_rodape_da_etiqueta():
    """Eduardo 09/09: a DUIMP dos itens vai impressa na etiqueta (rodapé da 1ª
    página, fonte pequena). Sem `duimp` nada muda."""
    raw = _etiqueta_sintetica()
    sem = transformar_etiqueta(raw, "Fulano De Tal")
    com = transformar_etiqueta(raw, "Fulano De Tal", duimp="26BR00012345678 | 26BR00098765432")
    t_sem = fitz.open(stream=sem, filetype="pdf")[0].get_text()
    t_com = fitz.open(stream=com, filetype="pdf")[0].get_text()
    assert "DUIMP" not in t_sem
    # 07c9c665: uma linha por DUIMP (o caller junta várias com " | ").
    assert "DUIMP: 26BR00012345678" in t_com
    assert "DUIMP: 26BR00098765432" in t_com
    assert "26BR00012345678 | 26BR00098765432" not in t_com
    assert "Fulano De Tal" in t_com  # o nome do destinatário continua no remetente


def _spans_duimp(pdf: bytes) -> list[dict]:
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    return [
        s
        for b in page.get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line["spans"]
        if s["text"].startswith("DUIMP")
    ]


def test_duimp_longa_encolhe_e_cabe_inteira_na_etiqueta():
    """16/11 (Eduardo): celular com 2 DUIMPs — a frase passava da largura e o 2º
    número saía cortado na borda ("…e 26BR000"). A letra encolhe até caber; a
    linha continua uma só, começando com "DUIMP" (o picking reconhece assim)."""
    raw = _etiqueta_sintetica()
    frase = "produto importado pela duimp 26BR0001329175-1 e 26BR0001193241-5"
    out = transformar_etiqueta(raw, "Fulano De Tal", duimp=frase)
    page = fitz.open(stream=out, filetype="pdf")[0]
    assert f"DUIMP: {frase}" in " ".join(page.get_text().split())
    spans = _spans_duimp(out)
    assert len(spans) == 1
    assert spans[0]["bbox"][2] <= page.rect.width - 5  # termina antes da borda direita
    assert 5.5 <= spans[0]["size"] < 9


def test_duimp_curta_continua_9pt():
    raw = _etiqueta_sintetica()
    out = transformar_etiqueta(
        raw, "Fulano De Tal", duimp="produto importado pela duimp 26BR0001398015-8"
    )
    spans = _spans_duimp(out)
    assert len(spans) == 1 and round(spans[0]["size"], 1) == 9.0


def test_duimp_com_acento_tambem_cabe():
    """Frase cadastrada à mão com acento/'nº': o get_text_length do PyMuPDF
    mede a menos com não-ASCII; a medição caractere a caractere não estoura."""
    raw = _etiqueta_sintetica()
    frase = "Produto de importação própria — DUIMP nº 26BR0001329175-1 e nº 26BR0001193241-5"
    out = transformar_etiqueta(raw, "Fulano De Tal", duimp=frase)
    page = fitz.open(stream=out, filetype="pdf")[0]
    spans = _spans_duimp(out)
    assert len(spans) == 1
    assert spans[0]["bbox"][2] <= page.rect.width - 5


# ── M-284 (02/12/2026): o kit com as DUIMPs das peças separadas por ", " ─────────────────────
# Com a "Kit pelas peças" ligada, a etiqueta recebe o mesmo texto da nota; a linha do kit que
# não cabe nem a 5,5 pt quebra na ", " (uma DUIMP por linha, cada uma começando com "DUIMP: ").
# Sem a chave (`quebrar_na_virgula=False`, como nasce): letra por letra como antes.

_D_DG115 = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
_D_A003 = "produto importado duimp 26BR0001252270-9"
_D_A019 = "produto importado Duimp 26BR0001731042-4"
_D_A020 = "produto importado duimp 26BR0001726130-0"


def _linhas_e_fontes(pdf: bytes) -> list[tuple[str, float, float, float]]:
    """(texto, tamanho, x final, baseline) de cada linha DUIMP, de cima para baixo."""
    return sorted(
        ((s["text"], round(s["size"], 1), s["bbox"][2], s["origin"][1]) for s in _spans_duimp(pdf)),
        key=lambda t: t[3],
    )


def _pagina(pdf: bytes) -> list:
    """O que a 1ª página desenha (texto, fonte, tamanho e posição de cada trecho): o PDF muda
    o /ID a cada `tobytes`, então a comparação é pelo conteúdo."""
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    return [
        (s["text"], s["font"], round(s["size"], 2), tuple(round(v, 2) for v in s["origin"]))
        for b in page.get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line["spans"]
    ]


def test_m284_separadores_iguais_aos_da_nota():
    from app.services import nf_emissao_gerar as g
    from app.services import nf_etiqueta_transform as t

    assert (t._SEP_ITENS, t._SEP_PECAS) == (g.SEPARADOR_ITENS, g.SEPARADOR_PECAS)


def test_m284_kit_que_nao_cabe_quebra_na_virgula():
    """O exemplo do pedido: "dg115…, a003…" mede 316 pt a 5,5 pt e a etiqueta tem 288 pt úteis.
    Com a chave, duas linhas inteiras, cada uma dentro da etiqueta; sem ela, a linha de antes."""
    raw = _etiqueta_sintetica()
    kit = f"{_D_DG115}, {_D_A003}"
    out = transformar_etiqueta(raw, "Fulano De Tal", duimp=kit, quebrar_na_virgula=True)
    largura = fitz.open(stream=out, filetype="pdf")[0].rect.width
    linhas = _linhas_e_fontes(out)
    assert [t for t, *_ in linhas] == [f"DUIMP: {_D_DG115}", f"DUIMP: {_D_A003}"]
    assert all(x <= largura - 5 for _t, _fs, x, _y in linhas)
    assert linhas[1][1] == 9.0  # a que cabe inteira continua 9 pt
    # sem a chave: uma linha só, encolhida até 5,5 pt, e o 2º número sai cortado na borda (a
    # página só mostra até "…26BR00012") — como antes; por isso a chave não liga sem a quebra
    antes = _linhas_e_fontes(transformar_etiqueta(raw, "Fulano De Tal", duimp=kit))
    assert len(antes) == 1 and antes[0][1] == 5.5
    assert f"DUIMP: {kit}".startswith(antes[0][0]) and "26BR0001252270-9" not in antes[0][0]


def test_m284_kit_que_cabe_fica_numa_linha():
    """Um item = um texto: "a019…, a020…" cabe a 5,5 pt e sai numa linha só, igual sem a chave."""
    raw = _etiqueta_sintetica()
    kit = f"{_D_A019}, {_D_A020}"
    com = transformar_etiqueta(raw, "Fulano De Tal", duimp=kit, quebrar_na_virgula=True)
    sem = transformar_etiqueta(raw, "Fulano De Tal", duimp=kit)
    assert _pagina(com) == _pagina(sem)
    assert [t for t, *_ in _linhas_e_fontes(com)] == [f"DUIMP: {kit}"]


def test_m284_pedido_com_dois_itens_uma_linha_por_item_e_o_kit_quebrado():
    raw = _etiqueta_sintetica()
    texto = f"{_D_A019} | {_D_DG115}, {_D_A020}"
    out = transformar_etiqueta(raw, "Fulano De Tal", duimp=texto, quebrar_na_virgula=True)
    largura = fitz.open(stream=out, filetype="pdf")[0].rect.width
    linhas = _linhas_e_fontes(out)
    assert [t for t, *_ in linhas] == [
        f"DUIMP: {_D_A019}", f"DUIMP: {_D_DG115}", f"DUIMP: {_D_A020}"
    ]
    assert all(x <= largura - 5 for _t, _fs, x, _y in linhas)


def test_m284_mais_de_tres_linhas_junta_com_virgula_sem_perder_nenhuma():
    """Cinco DUIMPs curtas (uma por item) passariam de 3 linhas: juntam com ", " no menor número
    de linhas que cabem, na ordem, sem nenhuma ficar de fora."""
    from structlog.testing import capture_logs

    raw = _etiqueta_sintetica()
    d = [f"produto importado duimp 26BR000000000{i}-{i}" for i in range(1, 6)]
    with capture_logs() as logs:
        out = transformar_etiqueta(
            raw, "Fulano De Tal", duimp=" | ".join(d), quebrar_na_virgula=True
        )
    largura = fitz.open(stream=out, filetype="pdf")[0].rect.width
    linhas = _linhas_e_fontes(out)
    assert [t for t, *_ in linhas] == [
        f"DUIMP: {d[0]}, {d[1]}", f"DUIMP: {d[2]}, {d[3]}", f"DUIMP: {d[4]}"
    ]
    assert all(x <= largura - 5 for _t, _fs, x, _y in linhas)
    assert not [e for e in logs if e["event"] == "nf_etiqueta_duimp_nao_coube"]


def test_m284_o_que_nao_cabe_nem_junto_sai_inteiro_e_vai_para_o_registro():
    """Cinco DUIMPs longas (nenhuma cabe ao lado de outra): as 3 primeiras, inteiras; as outras
    ficam de fora e o registro conta quantas (nunca calado, nunca um número pela metade)."""
    from structlog.testing import capture_logs

    raw = _etiqueta_sintetica()
    d = [f"produto importado duimp 26BR000000000{i}-{i} e 26BR000000001{i}-{i}" for i in range(5)]
    with capture_logs() as logs:
        out = transformar_etiqueta(
            raw, "Fulano De Tal", duimp=", ".join(d), quebrar_na_virgula=True, pedido="85299"
        )
    assert [t for t, *_ in _linhas_e_fontes(out)] == [f"DUIMP: {x}" for x in d[:3]]
    aviso = [e for e in logs if e["event"] == "nf_etiqueta_duimp_nao_coube"]
    assert aviso == [{
        "event": "nf_etiqueta_duimp_nao_coube", "log_level": "warning",
        "pedido": "85299", "linhas": 3, "de_fora": 2,
    }]


def test_m284_sem_a_chave_letra_por_letra_como_antes():
    """`quebrar_na_virgula=False` (como nasce): as mesmas linhas da regra de antes (uma por
    " | ", até 3, nada contado) e a mesma página que a chamada sem o parâmetro."""
    from app.services.nf_etiqueta_transform import _linhas_duimp

    textos = [
        "26BR00012345678",
        "26BR00012345678 | 26BR00098765432",
        f"{_D_DG115}, {_D_A003}",
        f"{_D_A019} | {_D_DG115}, {_D_A020}",
        " | ".join(f"x{i}, y{i}" for i in range(5)),
        " | ",
        "a |  | b",
    ]
    for texto in textos:
        antes = [t.strip() for t in texto.split(" | ") if t.strip()][:3] or [texto]
        assert _linhas_duimp(texto, 271.5, False) == (antes, 0), texto
    raw = _etiqueta_sintetica()
    for texto in textos[:5]:
        assert _pagina(transformar_etiqueta(raw, "Fulano De Tal", duimp=texto)) == _pagina(
            transformar_etiqueta(raw, "Fulano De Tal", duimp=texto, quebrar_na_virgula=False)
        ), texto
