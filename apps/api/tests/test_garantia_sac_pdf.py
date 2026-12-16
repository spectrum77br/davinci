"""M-901 (15/12/2026): `garantia_sac_pdf`, o PDF do Histórico e/ou do Laudo do caso do SAC.

Serviço puro, sem banco. Todos os nomes, números e endereços daqui são inventados."""

import re
import time
import unicodedata
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pymupdf
import pytest

from app.services import garantia_sac_pdf as pdf
from tests.test_garantia_sac import _formulario

PROTOCOLO = "US-26-9001"
PEDIDO_ML = "2000012345678901"
AGORA = datetime(2026, 12, 15, 16, 5, tzinfo=UTC)  # 13:05 em Brasília
CAMPOS = {
    "nome": "Ivan de Souza",
    "cpf": "123.456.789-09",
    "email": "ivan.souza@exemplo.test",
    "telefone": "(11) 98765-4321",
    "cep": "01234-567",
    "endereco": "Travessa das Flores Inventadas, 123, apto 45 - Centro, São Paulo/SP",
    "modelo": "A17 azul",
    "nota_fiscal": "000123456",
    "data_problema": "05/12/2026",
    "queda_liquido_voltagem": "Não",
    "tipo_conexao": "Direto na tomada",
    "descricao": "A tela apaga — e só volta com “botão”.",
}
VENDA = pdf.VendaDoPdf("Uranyx A17 Pro Max", "Mercado Livre", "Atlas", PEDIDO_ML, "000123456")
MARCA = pdf.MarcaDoPdf("uranyx", "sac@uranyx.com.br")
LAUDO = "LAUDO TÉCNICO\n\nIdentificação\nPedido: " + PEDIDO_ML + "\n\nConector refeito — funciona."
AGENTE = "Feito pelo Agente do Atendimento em 14/12/2026 15:02"


def _caso(**trocas):
    padrao = {
        "protocolo": PROTOCOLO,
        "recebido_em": datetime(2026, 12, 10, 2, 16, tzinfo=UTC),  # 09/12 23:16 em Brasília
        "encerrado_em": None,
        "campos": CAMPOS,
        "venda": VENDA,
    }
    return pdf.CasoDoPdf(**{**padrao, **trocas})


def _email(texto, *, dia=10, enviado=False, anexos=(), formulario=False, terceiro=None):
    return SimpleNamespace(
        recebido_em=datetime(2026, 12, dia, 12, 30, tzinfo=UTC),
        direcao="sent" if enviado else "inbound",
        texto=texto,
        anexos=[SimpleNamespace(nome=n) for n in anexos],
        formulario=formulario,
        terceiro=terceiro,
    )


def _gerar(partes="historico", caso=None, marca=MARCA, **kw):
    return pdf.montar(partes, caso or _caso(), marca, gerado_em=AGORA, **kw)


def _paginas(bruto: bytes) -> list[str]:
    with pymupdf.open(stream=bruto, filetype="pdf") as doc:
        assert doc[0].rect.width < doc[0].rect.height  # em pé
        # NFKC: o MuPDF desenha "fi" como uma letra só ("ﬁ").
        return [unicodedata.normalize("NFKC", p.get_text()) for p in doc]


def _corrido(bruto: bytes) -> str:
    return " ".join(" ".join(_paginas(bruto)).split())


def _logo() -> bytes:
    figura = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 20))
    figura.clear_with(120)
    figura.set_pixel(5, 5, (0, 0, 0))
    return figura.tobytes("png")


# ── O quadro ─────────────────────────────────────────────────────────────────


def test_quadro_do_caso_com_venda():
    texto = _corrido(_gerar())
    for trecho in (
        "Histórico do atendimento Garantia US-26-9001",
        "Cliente Ivan S.",
        "Produto Uranyx A17 Pro Max",
        f"Pedido Mercado Livre · Atlas · {PEDIDO_ML}",
        "Nota fiscal 000123456",
        "Recebido em 09/12/2026 23:16",
        "Data do defeito 05/12/2026",
        "Prazo faltam 20 dias",
        "Situação Aberta",
        pdf.SEM_EMAILS,
    ):
        assert trecho in texto, trecho


def test_quadro_sem_venda_mostra_o_que_o_cliente_escreveu():
    campos = {**CAMPOS, "data_problema": "semana passada", "nota_fiscal": None}
    texto = _corrido(_gerar(caso=_caso(venda=None, campos=campos)))
    assert "Produto A17 azul (cliente) Pedido venda não reconhecida Nota fiscal —" in texto
    assert "Data do defeito semana passada Prazo sem data" in texto


def test_quadro_vazio_e_fechado():
    encerrado = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
    venda = pdf.VendaDoPdf(None, None, None, None, None)
    texto = _corrido(_gerar(caso=_caso(campos={}, venda=venda, encerrado_em=encerrado)))
    assert "Cliente — Produto — Pedido — Nota fiscal —" in texto
    assert "Situação Fechada" in texto


@pytest.mark.parametrize(
    "nome,curto",
    [
        ("Ivan de Souza", "Ivan S."),
        ("  Ivan ", "Ivan"),
        ("", "—"),
        (None, "—"),
        ("a b", "a B."),
        # O apelido da loja não é sobrenome, nem cortado sem o ")".
        ("Maria da Nota (maria_n)", "Maria N."),
        ("Maria da Nota (maria", "Maria N."),
        ("Maria (maria n)", "Maria"),
    ],
)
def test_nome_curto(nome, curto):
    assert pdf.nome_curto(nome) == curto


def test_o_apelido_da_loja_nao_sai_no_quadro():
    campos = {**CAMPOS, "nome": "Maria da Nota (maria_n)"}
    assert "Cliente Maria N. Produto" in _corrido(_gerar(caso=_caso(campos=campos)))


@pytest.mark.parametrize(
    "defeito,encerrado,hoje,esperado",
    [
        # Os textos de `prazo()` em AtendimentoAbaGarantia.vue.
        (None, None, "2026-12-15", "sem data"),
        (None, "2026-12-14T12:00:00+00:00", "2026-12-15", "sem data"),
        ("2026-12-05", None, "2026-12-15", "faltam 20 dias"),
        ("2026-12-05", None, "2027-01-03", "falta 1 dia"),
        ("2026-12-05", None, "2027-01-04", "vence hoje"),
        ("2026-12-05", None, "2027-01-05", "vencido há 1 dia"),
        ("2026-12-05", None, "2027-01-14", "vencido há 10 dias"),
        # O dia do encerramento é o de São Paulo: 02:00 UTC do dia 7 ainda é dia 6.
        ("2026-12-05", "2026-12-07T02:00:00+00:00", "2027-01-14", "resolvido em 1 dia"),
        ("2026-12-05", "2026-12-07T12:00:00+00:00", "2027-01-14", "resolvido em 2 dias"),
        ("2026-12-05", "2026-12-01T12:00:00+00:00", "2027-01-14", "resolvido em 0 dias"),
    ],
)
def test_prazo_igual_ao_da_tela(defeito, encerrado, hoje, esperado):
    assert (
        pdf.prazo(
            date.fromisoformat(defeito) if defeito else None,
            datetime.fromisoformat(encerrado) if encerrado else None,
            date.fromisoformat(hoje),
        )
        == esperado
    )


# ── Os e-mails ───────────────────────────────────────────────────────────────


def test_emails_na_ordem_com_sentido_e_anexos():
    texto = _corrido(
        _gerar(
            emails=[
                _email(None, dia=9, formulario=True, anexos=["01-produto.jpg", "video.mp4"]),
                _email("Olá, Ivan. Recebemos.", dia=10, enviado=True),
                _email("Segue o vídeo → obrigado · tchau", dia=11, anexos=["defeito.mp4", None]),
                _email(None, dia=12),
            ]
        )
    )
    em_ordem = [
        "09/12/2026 09:30 · Site · formulário do SAC",
        "Defeito informado: A tela apaga — e só volta com “botão”.",
        "Data do defeito: 05/12/2026 · Queda: Não · Conexão: Tomada",
        "Arquivos: 01-produto.jpg, video.mp4",
        "10/12/2026 09:30 · SAC → Cliente Olá, Ivan. Recebemos.",
        "11/12/2026 09:30 · Cliente → SAC Segue o vídeo → obrigado · tchau",
        "Anexos: defeito.mp4, anexo",
        f"12/12/2026 09:30 · Cliente → SAC {pdf.ILEGIVEL}",
    ]
    lugares = [texto.find(t) for t in em_ordem]
    assert -1 not in lugares, em_ordem[lugares.index(-1)]
    assert lugares == sorted(lugares)
    assert pdf.SEM_EMAILS not in texto


def test_email_de_terceiro_sai_como_outro_sem_o_endereco():
    """O recado ao técnico e a resposta dele não são conversa com o cliente, e o PDF pode ir para
    fora: o endereço dele não sai nem no título, nem no texto, nem no nome do anexo (M-961)."""
    tecnico = {"terceiro": "tecnico@example.com"}
    texto = _corrido(
        _gerar(
            emails=[
                _email("Faça o orçamento.", dia=10, enviado=True, **tecnico),
                _email("A placa está oxidada.", dia=11, **tecnico),
                _email("E o meu aparelho?", dia=12),
                _email(
                    "Fale com Tecnico@Example.com amanhã.",
                    dia=13,
                    enviado=True,
                    anexos=["orçamento tecnico@example.com.pdf"],
                ),
            ]
        )
    )
    assert "· SAC → Outro Faça o orçamento." in texto
    assert "· Outro → SAC A placa está oxidada." in texto
    assert "· Cliente → SAC E o meu aparelho?" in texto
    assert texto.count("Cliente →") == 1 and texto.count("→ Cliente") == 1
    assert "tecnico@example" not in texto.lower()


def test_texto_comprido_sai_inteiro_com_cabecalho_em_todas_as_paginas():
    palavras = [f"palavra{i}" for i in range(6000)]
    sem_espaco = "k" * 700
    bruto = _gerar(emails=[_email(" ".join(palavras)), _email(f"antes {sem_espaco} depois")])
    paginas = _paginas(bruto)
    assert len(paginas) > 5
    for n, texto in enumerate(paginas, start=1):
        assert "URANYX" in texto and "SAC · sac@uranyx.com.br" in texto
        rodape = f"{PROTOCOLO} · página {n} de {len(paginas)} · gerado em 15/12/2026 13:05"
        assert rodape in texto
    tudo = " ".join(paginas)
    assert re.findall(r"palavra\d+", tudo) == palavras
    assert tudo.count("k") == 700


def test_a_data_do_email_nao_fica_sozinha_no_pe_da_pagina():
    for linhas in range(38, 52):
        bruto = _gerar(emails=[_email("linha\n" * linhas), _email("o segundo", dia=11)])
        for pagina in _paginas(bruto):
            corpo = pagina.split(PROTOCOLO + " · página")[0].replace("URANYX", "").strip()
            corpo = corpo.replace("SAC · sac@uranyx.com.br", "").strip()
            assert not corpo.endswith("Cliente → SAC"), linhas


def test_o_que_parece_html_sai_como_texto():
    texto = _corrido(_gerar(emails=[_email("<b>oi</b> & </p><h4>falso</h4>\x00\x0c\ud83d fim")]))
    assert "<b>oi</b> & </p><h4>falso</h4> fim" in texto


# ── O laudo ──────────────────────────────────────────────────────────────────


def test_tudo_traz_o_laudo_em_pagina_nova():
    paginas = _paginas(_gerar("tudo", emails=[_email("oi")], laudo=LAUDO, agente=AGENTE))
    assert len(paginas) == 2
    assert "Histórico do atendimento" in paginas[0] and "Laudo técnico" not in paginas[0]
    laudo = " ".join(paginas[1].split())
    assert "Laudo técnico de garantia Garantia US-26-9001 LAUDO TÉCNICO" in laudo
    # O pedido do Mercado Livre tem 16 dígitos: não pode virar "[CARTAO]".
    assert f"Pedido: {PEDIDO_ML} Conector refeito — funciona. {AGENTE}" in laudo
    assert "Histórico" not in laudo


def test_laudo_sozinho_e_a_linha_do_agente_uma_vez_so():
    assert "Histórico" not in _corrido(_gerar("laudo", laudo=LAUDO))
    assert "Feito pelo Agente" not in _corrido(_gerar("laudo", laudo=LAUDO))
    texto = _corrido(_gerar("laudo", laudo=f"{LAUDO}\n\n{AGENTE}", agente=AGENTE))
    assert texto.count("Feito pelo Agente") == 1


@pytest.mark.parametrize("laudo", [None, "", "  \n"])
def test_sem_laudo_nao_gera(laudo):
    with pytest.raises(ValueError):
        _gerar("laudo", laudo=laudo)


# ── O cabeçalho ──────────────────────────────────────────────────────────────


def test_logo_em_todas_as_paginas_no_lugar_do_nome():
    marca = pdf.MarcaDoPdf("uranyx", "sac@uranyx.com.br", _logo())
    bruto = _gerar("tudo", marca=marca, laudo=LAUDO)
    with pymupdf.open(stream=bruto, filetype="pdf") as doc:
        assert [len(p.get_images()) for p in doc] == [1, 1]
        assert len({p.get_images()[0][0] for p in doc}) == 1  # a mesma imagem, uma vez no arquivo
        assert all("URANYX" not in p.get_text() for p in doc)


@pytest.mark.parametrize("logo", [b"nao e imagem", b"\x89PNG\r\n\x1a\n", _logo()[:60], b""])
def test_logo_ilegivel_ainda_gera_com_o_nome(logo):
    texto = _corrido(_gerar(marca=pdf.MarcaDoPdf("charlots", None, logo)))
    assert "CHARLOTS" in texto
    assert "SAC ·" not in texto  # a marca sem e-mail do SAC


# ── Nenhum dado pessoal ──────────────────────────────────────────────────────

VAZAMENTOS = (
    "CPF 123.456.789-09 ou 12345678909 ou 123 456 789 09",
    "fone (11) 98765-4321, +55 11 98765-4321, 11987654321, 98765-4321, 987654321, 8765-4321",
    "outro celular 99876-1234 e fixo (11) 3456-7890",
    "e-mail ivan.souza@exemplo.test, IVAN.SOUZA@EXEMPLO.TEST, outra@exemplo.test, ivan arroba"
    " exemplo ponto com",
    "CEP 01234-567, 01234567, 01.234-567, cep: 01234 567, CEP 04.567-890",
    "moro na Travessa das Flores Inventadas, 123, apto 45 - Centro, São Paulo/SP",
    "é na travessa das flores inventadas 123 mesmo",
    "é na Travessa das Flores Inventadas, sabe?",
    "Endereço: Viela Sem Número, fundos",
    "Rua Imaginária, 77",
    "Rua Imaginária, número 77 e Rua Imaginária, s/n",
    "meu endereço é Viela Sem Número, fundos",
    "Endereço:\nViela Sem Número",
    "R das Flores Inventadas, 123, apto 45",
    # Outro traço, o hífen invisível, o caractere de controle e espaço em volta do traço.
    "CPF 123.456.789–09, 123.456.789\u201109, 123.456.\u00ad789-09, 123.456.789\x08-09",
    "fone (11) 98765–4321, CEP 01234–567",
    "de outra pessoa: 529.982.247 - 25, 529.982.247/25, (21) 99876 - 1234, whats 998761234",
    "fulana@exemplo, fulana @ exemplo.test",
)
PROIBIDOS = (
    "456",
    "789",
    "529",
    "982",
    "8765",
    "4321",
    "9876",
    "7890",
    "exemplo",
    "01234",
    "04567",
    "Flores",
    "flores",
    "Viela",
    "Imaginária",
    "apto",
    "Sem Número",
    "fundos",
)


def _confere_sem_dado_pessoal(bruto: bytes):
    texto = _corrido(bruto).replace(PEDIDO_ML, "").replace("000123456", "")
    for proibido in PROIBIDOS:
        assert proibido not in texto, proibido
    with pymupdf.open(stream=bruto, filetype="pdf") as doc:
        assert doc.metadata["title"] == f"Garantia {PROTOCOLO}"
        guardado = " ".join(str(v) for v in doc.metadata.values()) + doc.get_xml_metadata()
    assert not any(p in guardado for p in (*PROIBIDOS, "Ivan", "Souza"))


@pytest.mark.parametrize("vazamento", VAZAMENTOS)
def test_dado_pessoal_nao_sai_em_lugar_nenhum(vazamento):
    campos = {
        **CAMPOS,
        "descricao": f"A tela apaga. {vazamento}",
        "modelo": f"A17 {vazamento}",
        "nota_fiscal": vazamento,
        "data_problema": vazamento,
        "tipo_conexao": vazamento,
    }
    emails = [
        _email(None, formulario=True, anexos=[f"{vazamento}.jpg"]),
        _email(f"Olá, Ivan. {vazamento}", enviado=True, anexos=[f"{vazamento}.pdf"]),
    ]
    for caso in (_caso(campos=campos), _caso(campos=campos, venda=None)):
        bruto = _gerar("tudo", caso=caso, emails=emails, laudo=f"Laudo. {vazamento}")
        _confere_sem_dado_pessoal(bruto)
        assert "Olá, Ivan." in _corrido(bruto)  # o primeiro nome fica


def test_formulario_de_outro_caso_no_texto_sai_sem_o_comprador():
    """O cliente com dois formulários (ou o formulário citado na resposta): o outro vem cru no texto
    do e-mail, com o rótulo colado no valor ("CPF529…"). O resto dele e da resposta fica."""
    cru = _formulario(protocolo="US-26-9002")
    assert "CPF529.982.247-25" in cru and "Endereço completoRua das Flores, 10" in cru
    texto = _corrido(_gerar(emails=[_email(f"Segue:\n\n{cru}\n\nJá mandei o aparelho ontem.")]))
    for fica in (
        "Segue: SAC de Produto · Uranyx",
        "US-26-9002",
        "[dados do comprador] 2. Dados da compra",
        "O celular não liga depois da atualização",
        "Já mandei o aparelho ontem.",
    ):
        assert fica in texto, fica
    for fora in ("529", "Maria", "maria", "98888", "13400", "Flores", "Centro", "Piracicaba"):
        assert fora not in texto, fora


def test_sem_comprador_tira_so_o_bloco_do_formulario_citado():
    """Na tela, para quem não vê o CPF: o formulário inteiro, citado com ">" e cortado."""
    cru = _formulario()
    citado = "\n".join(f"> {linha}" for linha in cru.splitlines())
    cortado = "\n".join(citado.splitlines()[:11]) + "\n> […]"
    sem_comeco = (
        "> Telefone/WhatsApp(19) 98888-7777\n> CEP13400-000\n> Endereço completoRua das Flores"
    )
    for texto in (cru, citado, cortado, sem_comeco):
        saida = pdf.sem_comprador(texto)
        assert pdf.SEM_COMPRADOR in saida
        for fora in ("529", "Maria", "maria@", "98888", "13400", "Flores", "Piracicaba"):
            assert fora not in saida, (fora, saida)
    assert pdf.sem_comprador(citado).splitlines()[4:6] == [
        "> [dados do comprador] ",
        "> 2. Dados da compra",
    ]
    assert "Número do pedido261001ABCD1234" in pdf.sem_comprador(cru)
    # Quem escreve os próprios dados, sem o formulário, é lido inteiro.
    solto = "Nome completo: Ivan. CPF 1. Moro na Rua das Flores, 10, telefone (19) 98888-7777."
    assert pdf.sem_comprador(solto) == solto


def test_o_que_o_cliente_escreve_no_meio_dos_dados_fica():
    """O SAC pede os dados e ele responde em lista, com o defeito no meio: não é o formulário."""
    lista = (
        "Nome completo: Maria da Nota\nCPF: 529.982.247-25\nDefeito: parou de ligar no carro\n"
        "Local da compra: Shopee"
    )
    assert pdf.sem_comprador(lista) == lista
    assert "Defeito: parou de ligar no carro" in pdf.limpador({})(lista)
    colado = "CPF529.982.247-25 e o aparelho não liga desde ontem"
    assert pdf.sem_comprador(colado) == "[dados do comprador] e o aparelho não liga desde ontem"


def test_rotulo_colado_no_dado_nao_escapa():
    limpo = pdf.limpador({})("CPF529.982.247-25\nCEP13400-000\nEndereço completoRua das Flores, 10")
    assert limpo == "CPF [CPF]\nCEP [CEP]\nEndereço completo [ENDERECO]"


@pytest.mark.parametrize(
    "texto",
    [
        f"Pedido {PEDIDO_ML}, NF 000123456, protocolo {PROTOCOLO}.",
        "Comprei em 05/12/2026 às 10:30, bateria de 5.000 mAh, 110/220 V, 2 anos.",
        "Foi em 05.12.2026 10:30, 05-12-2026 10:30 ou 2026-12-05 10:30.",
        "Pedido 702-1234567-1234567 e IMEI 356789104321234.",
        "Código de postagem: 2026123456, código de autorização 2026123456.",
        "Estou decepcionado com a recepção. Telefonei, vi os telefones da capa e o WhatsApp.",
        "Abri o formulário SAC de Produto no site e até hoje ninguém respondeu.",
        "Confirme o endereço? Obs: a tela apaga e reinicia sozinha.",
        "Moro em São Paulo e a tela apaga — sempre.",
        "IMG-20261205-WA0012.jpg",
        "a" * 450 + " fim",
    ],
)
def test_limpeza_nao_come_o_que_nao_e_dado_pessoal(texto):
    assert pdf.limpador(CAMPOS, [PEDIDO_ML, "000123456", "12", None])(texto) == texto


def test_o_que_o_cliente_digitou_de_codigo_fica_e_a_frase_nao_se_protege():
    """Série, pedido e NF do formulário: a máscara leria CPF, CEP e cartão. Só o código fica."""
    for chave, valor, sai in (
        ("serie", "35678910432", True),
        ("serie", "SN 35678910432", True),
        ("serie", "52998224725", False),  # um CPF
        ("serie", "21912345678", False),  # um celular
        ("serie", "12345678909", False),  # o CPF do próprio formulário
        ("serie", "nao achei, whats (21) 91234-5678", False),
        ("serie", "SN 1 - CPF 529.982.247-25", False),
        ("pedido", "2000098765432109", True),
        ("nota_fiscal", "00012345", True),
    ):
        caso = _caso(campos={**CAMPOS, chave: valor}, venda=None)
        texto = _corrido(_gerar("laudo", caso=caso, laudo=f"Informado: {valor}."))
        assert (f"Informado: {valor}." in texto) is sai, valor
    campos = {**CAMPOS, "nota_fiscal": "00012345"}
    assert "Nota fiscal 00012345 (cliente)" in _corrido(
        _gerar(caso=_caso(campos=campos, venda=None))
    )


def test_limpeza_com_none_e_vazio():
    assert pdf.limpador({})(None) == "" and pdf.limpador({})("") == ""


@pytest.mark.parametrize(
    "texto",
    ["a." * 10_000, "a-" * 10_000, "Moro na rua" + " " * 20_000 + "!", "rua" + "\n" * 20_000 + "!",
     "rua" + " \t\xa0" * 7_000, "Travessa das Flores Inventadas" + " " * 20_000, "1 " * 10_000,
     "rua " * 5_000, "endereço: " * 2_000, "Nome completo CPF " * 1_200, "cep " * 5_000,
     "Rua Ana " * 2_500, "(11) " * 4_000, "contato " * 2_500, "[ENDERECO], " * 1_700],
)  # fmt: skip
def test_texto_hostil_nao_trava_a_limpeza(texto):
    """O PDF é feito com a API parada: um e-mail de 20 mil letras não pode levar minutos (os de
    "a.a." e de "rua" com espaços levavam, nas regras de `ia.mascarar`)."""
    inicio = time.process_time()
    pdf.limpador(CAMPOS)(texto)
    assert time.process_time() - inicio < 3
