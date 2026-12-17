"""Transforma a etiqueta pra a "visualização" da impressão (item 2 da Fase 3b).

Regra do faturador (áudios 25/07): antes de imprimir a etiqueta tipo Correios/
Agência, ela passa por uma limpeza pra NÃO expor a origem real do envio:

1. REMETENTE = DESTINATÁRIO — o nome do remetente (a loja/marketplace, ex.
   "Ribeiro Malas" / "Shopee Minas") é trocado pelo nome do destinatário. No
   Mercado Livre o remetente não tem rótulo: são linhas soltas no topo (nome,
   endereço, cidade/UF/CEP e Pack ID); TUDO fica (endereço/cidade são do hub do
   ML, o Pack ID e o logo o ML usa na triagem) — só o nome da 1ª linha vira o
   do destinatário. Na Declaração de Conteúdo o CPF/CNPJ e o CEP do remetente
   também são apagados.
2. Sem NF — apaga o bloco DANFE SIMPLIFICADO (número, série, emissão, a chave
   de acesso em texto E o código de barras da chave).
3. Sem marketplace — remove o logo do marketplace (imagem pequena no topo).
4. Picking do Upseller sai — apaga o rodapé "SKU: N; Total Items: N; #PEDIDO;
   Deadline:..." e as linhas de itens abaixo (SKU do ANÚNCIO). Desde 09/11/2026
   ele VOLTA redesenhado por `nf_etiqueta_picking` com o SKU e a quantidade do
   pedido no Bling (quem sobe lê o rodapé cru com `ler_picking` antes daqui e
   escreve depois; esta função continua pura e só apaga).

O que é PRESERVADO: QR codes, código de barras de rastreio dos Correios, blocos
de roteirização (agência/rota) e a Declaração de Conteúdo. O nome do destinatário
é lido da própria etiqueta (bloco DESTINATÁRIO) quando não vem explícito, então o
transform funciona só com os bytes do PDF.

Camada PURA (sem rede, sem banco): `transformar_etiqueta(pdf_bytes, nome?) -> bytes`.
O landing zone (nf_etiqueta_arquivo) e o endpoint de impressão são de outra camada.
"""

from __future__ import annotations

import re

import fitz  # PyMuPDF
import structlog

from app.services.nf_etiqueta_declaracao import _largura

logger = structlog.get_logger()

_MIN_CHAVE_DIGITOS = 40  # a chave da NF-e tem 44 dígitos
_MAX_BLOCO_NF = 0.25     # bloco NF nunca passa de 1/4 da altura da página
_GAP_IMAGEM = 6.0        # imagem só estende o bloco se estiver colada nele
_MIN_TOPO_PICKING = 0.55  # rodapé de picking só existe na parte de baixo
_MAX_TOPO_REMETENTE_ML = 0.25  # bloco do remetente do ML fica no topo da etiqueta

_RE_UF_ML = re.compile(r"^BR-[A-Z]{2}$")  # o ML escreve o estado como "BR-SP"

# Linha "DUIMP: ..." no rodapé da etiqueta: Helvetica-Bold 9 pt (14/09). Quando a
# frase não cabe na largura (16/11: celular com 2 DUIMPs — "…26BR0001329175-1 e
# 26BR0001193241-5" — saía com o 2º número cortado na borda), a letra encolhe até
# caber, nunca abaixo de _DUIMP_FS_MIN. Continua UMA linha por DUIMP: o picking
# (`nf_etiqueta_picking._e_duimp`) reconhece a linha pelo começo "DUIMP".
_DUIMP_FS = 9.0
_DUIMP_FS_MIN = 5.5
_DUIMP_MARGEM = 6.0  # margem esquerda e direita da linha


def _fonte_duimp(texto: str, largura: float) -> float:
    """Maior tamanho (≤ 9 pt, ≥ 5,5 pt) em que `texto` cabe em `largura`.

    Mede com `_largura` da declaração (caractere a caractere): o
    `fitz.get_text_length` na frase inteira mede a menos quando há acento."""
    w = _largura(texto, "hebo", _DUIMP_FS)
    if w <= largura:
        return _DUIMP_FS
    # arredonda pra BAIXO (décimo de ponto) pra não estourar por arredondamento
    return max(_DUIMP_FS_MIN, int(_DUIMP_FS * largura / w * 10) / 10)


# M-284 (02/12/2026): com a "Kit pelas peças" ligada (as duas chaves da M-277), o kit leva as
# DUIMPs das peças num texto só, separadas por ", " (nf_emissao_gerar.SEPARADOR_PECAS), e a
# etiqueta recebe o MESMO texto da nota (os itens do pedido com " | ", como antes). Uma linha
# por item continua; o item que não cabe nem a 5,5 pt quebra na ", ": uma DUIMP por linha, cada
# linha começando com "DUIMP: " (o picking reconhece assim), nunca no meio de um número (sem a
# quebra, a 2ª DUIMP do kit dg115.sp+a003.sp+a004.sp — 316 pt a 5,5 pt, numa largura de 271 pt
# — sairia pela borda). Passou de _DUIMP_LINHAS linhas: as DUIMPs se juntam com ", " no menor
# número de linhas que cabem; o que ainda sobrar fica de fora, sempre DUIMP inteira, e vai para
# o registro ("nf_etiqueta_duimp_nao_coube"), nunca calado. Sem a chave
# (`quebrar_na_virgula=False`, como nasce): a regra de antes, letra por letra (uma linha por
# " | ", até 3).
_DUIMP_LINHAS = 3
_SEP_ITENS = " | "  # entre os itens do pedido (nf_emissao_gerar.SEPARADOR_ITENS)
_SEP_PECAS = ", "  # entre as DUIMPs das peças do kit (nf_emissao_gerar.SEPARADOR_PECAS)


def _cabe_duimp(txt: str, largura: float) -> bool:
    """A linha "DUIMP: txt" cabe em `largura` com a letra no mínimo (5,5 pt)."""
    return _largura(f"DUIMP: {txt}", "hebo", _DUIMP_FS_MIN) <= largura


def _duimps_do_item(item: str) -> list[str]:
    return [p.strip() for p in item.split(_SEP_PECAS) if p.strip()] or [item]


def _empacotar(duimps: list[str], largura: float) -> list[str]:
    """As DUIMPs, na ordem, no menor número de linhas que cabem (juntas com ", ")."""
    linhas: list[str] = []
    for d in duimps:
        if linhas and _cabe_duimp(f"{linhas[-1]}{_SEP_PECAS}{d}", largura):
            linhas[-1] = f"{linhas[-1]}{_SEP_PECAS}{d}"
        else:
            linhas.append(d)
    return linhas


def _linhas_duimp(
    duimp: str, largura: float, quebrar_na_virgula: bool
) -> tuple[list[str], int]:
    """(o texto de cada linha "DUIMP: …", de cima para baixo; quantas DUIMPs ficaram de fora).

    Sem `quebrar_na_virgula`: como antes da M-284 — uma linha por item (" | "), até 3, e
    nada contado. Com ela: ver o bloco acima."""
    itens = [t.strip() for t in duimp.split(_SEP_ITENS) if t.strip()]
    if not quebrar_na_virgula:
        return itens[:3] or [duimp], 0
    itens = itens or [duimp]
    linhas = [
        linha
        for item in itens
        for linha in ([item] if _cabe_duimp(item, largura) else _duimps_do_item(item))
    ]
    if len(linhas) > _DUIMP_LINHAS:
        linhas = _empacotar([d for item in itens for d in _duimps_do_item(item)], largura)
    fora = sum(len(_duimps_do_item(linha)) for linha in linhas[_DUIMP_LINHAS:])
    return linhas[:_DUIMP_LINHAS], fora


class EtiquetaTransformError(RuntimeError):
    """Falha ao abrir/transformar o PDF da etiqueta."""


def _nome_destinatario(page: fitz.Page) -> str | None:
    """Lê o nome logo abaixo do cabeçalho DESTINATÁRIO da etiqueta."""
    hits = page.search_for("DESTINATÁRIO")
    if not hits:
        return None
    hdr = hits[0]
    faixa = [
        w for w in page.get_text("words")
        if hdr.y1 <= w[1] <= hdr.y1 + 14 and (hdr.x0 - 20) <= w[0] <= (hdr.x0 + 130)
    ]
    if not faixa:
        return None
    # a faixa pode abraçar mais de uma linha quando a fonte é miúda (na
    # Declaração o CPF/CNPJ vem logo abaixo) — fica só com a primeira.
    topo = min(w[1] for w in faixa)
    linha = sorted((w for w in faixa if w[1] - topo < 3), key=lambda w: w[0])
    nome = " ".join(w[4] for w in linha).strip()
    return nome or None


def _metricas_da_linha(
    page: fitz.Page, x0: float, y0: float, y1: float
) -> tuple[float, float] | None:
    """(tamanho da fonte, baseline) do span que escreve a linha em (x0, y0..y1).

    O bbox de `get_text("words")` inclui a entrelinha, então derivar a fonte da
    altura dele sai maior que a original — o nome reescrito ficava graúdo. O
    span traz o `size` e a `origin` (baseline) exatos do texto que está lá.
    """
    meio = (y0 + y1) / 2
    for bloco in page.get_text("dict")["blocks"]:
        for linha in bloco.get("lines", []):
            for span in linha["spans"]:
                sx0, sy0, _sx1, sy1 = span["bbox"]
                if sy0 <= meio <= sy1 and abs(sx0 - x0) < 2:
                    return float(span["size"]), float(span["origin"][1])
    return None


def _plano_da_linha(
    page: fitz.Page, alvo: list, folga_baixo: float = 0.5
) -> tuple[fitz.Rect, float, float, float]:
    """Monta (caixa, x, baseline, fonte) pra redigir e reescrever UMA linha."""
    x0 = min(w[0] for w in alvo)
    y0 = min(w[1] for w in alvo)
    y1 = max(w[3] for w in alvo)
    x1 = max(w[2] for w in alvo)
    metricas = _metricas_da_linha(page, x0, y0, y1)
    if metricas:
        fs, baseline = metricas
    else:
        fs = (y1 - y0) * 0.92
        baseline = y1 - fs * 0.15
    caixa = fitz.Rect(x0 - 0.5, y0 + 0.3, x1 + 0.5, y1 - folga_baixo)
    return (caixa, x0, baseline, fs)


def _redigir(page: fitz.Page, rect: fitz.Rect, pad: float = 1.0) -> None:
    r = fitz.Rect(rect.x0 - pad, rect.y0 - pad, rect.x1 + pad, rect.y1 + pad)
    page.add_redact_annot(r, fill=(1, 1, 1))


def _plano_remetente_ml(page: fitz.Page) -> tuple[fitz.Rect, float, float, float] | None:
    """Layout Mercado Livre: o remetente vem SOLTO no topo, sem o rótulo REMETENTE.

    São 3-4 linhas coladas logo abaixo da tarja de cabeçalho (lote/data/hora) e à
    direita do logo do marketplace: nome da loja, endereço, cidade/UF/CEP e o
    "Pack ID". Endereço, cidade, Pack ID e o logo FICAM (o ML/correio usam na
    triagem) — some SÓ o nome da loja na 1ª linha, que vira o do destinatário.
    """
    words = page.get_text("words")
    if not words:
        return None
    cabecalho = min(w[3] for w in words)  # fim da 1ª linha (lote/data/hora)
    pack = page.search_for("Pack ID:")
    if pack:
        fim = max(p.y1 for p in pack)
    else:  # envio avulso não traz Pack ID — o bloco acaba na linha do "BR-UF"
        ufs = [w[3] for w in words if _RE_UF_ML.match(w[4])]
        if not ufs:
            return None
        fim = max(ufs)
    if fim > page.rect.height * _MAX_TOPO_REMETENTE_ML:
        return None  # âncora longe do topo: não é o bloco do remetente
    bloco = [w for w in words if w[1] > cabecalho and w[3] <= fim + 1]
    if not bloco:
        return None
    y0 = min(w[1] for w in bloco)
    primeira = [w for w in bloco if w[1] - y0 < 3]
    # a caixa cobre SÓ a linha do nome — endereço, cidade, Pack ID e o logo
    # (à esquerda de x0, fora da caixa) ficam na etiqueta.
    return _plano_da_linha(page, primeira)


def _limpar_dados_remetente_declaracao(page: fitz.Page) -> None:
    """Na Declaração de Conteúdo, apaga CPF/CNPJ e CEP do lado do REMETENTE.

    Só age quando REMETENTE e DESTINATÁRIO são cabeçalhos LADO A LADO (o layout
    da declaração). Nas etiquetas em que os dois blocos são empilhados, o corte
    horizontal não valeria e apagaria dados do destinatário.
    """
    rem = page.search_for("REMETENTE")
    dest = page.search_for("DESTINATÁRIO")
    if not rem or not dest or abs(rem[0].y0 - dest[0].y0) >= 3:
        return
    corte = (rem[0].x1 + dest[0].x0) / 2
    words = page.get_text("words")
    for rotulo in ("CPF/CNPJ:", "CEP:"):
        for hit in page.search_for(rotulo):
            if hit.x0 >= corte:
                continue  # lado do destinatário
            alvo = [
                w for w in words
                if abs(w[1] - hit.y0) < 3 and hit.x1 - 1 <= w[0] < corte
            ]
            if not alvo:
                continue
            _redigir(page, fitz.Rect(
                min(w[0] for w in alvo),
                min(w[1] for w in alvo),
                max(w[2] for w in alvo),
                max(w[3] for w in alvo),
            ))


def _plano_remetente(page: fitz.Page) -> tuple[fitz.Rect, float, float, float] | None:
    """Localiza o NOME do remetente e devolve (caixa_p/redigir, x, baseline, fonte)."""
    rem = page.search_for("REMETENTE")
    if not rem:
        return _plano_remetente_ml(page)
    rr = rem[0]
    words = page.get_text("words")
    nomes = [w for w in words if w[4].upper().rstrip(":").startswith("NOME")]
    if nomes:
        # DECLARAÇÃO: valor após o "NOME:" do lado do REMETENTE (metade esquerda)
        dest = page.search_for("DESTINATÁRIO")
        corte = (rr.x1 + dest[0].x0) / 2 if dest else page.rect.width / 2
        candidatos = [w for w in nomes if w[0] < corte]
        if not candidatos:
            return None
        nome_lbl = min(candidatos, key=lambda w: abs(w[1] - rr.y1))
        alvo = [
            w for w in words
            if abs(w[1] - nome_lbl[1]) < 3 and nome_lbl[2] < w[0] < corte
        ]
    else:
        # ETIQUETA: nome na linha logo abaixo do rótulo REMETENTE, mesma coluna
        alvo = [
            w for w in words
            if rr.y1 <= w[1] <= rr.y1 + 12 and (rr.x0 - 8) <= w[0] <= (rr.x0 + 130)
        ]
    if not alvo:
        return None
    # só a PRIMEIRA linha da janela é o nome. Quando as linhas do bloco vêm
    # coladas (etiqueta dos Correios), a janela pega também o endereço logo
    # abaixo — aí o nome seria redigido junto e reescrito no dobro do tamanho.
    topo = min(w[1] for w in alvo)
    alvo = [w for w in alvo if w[1] - topo < 3]
    # caixa apertada no fundo pra não invadir a linha seguinte (ex. CPF/CNPJ:)
    return _plano_da_linha(page, alvo, folga_baixo=0.8)


def _redigir_numero_nf(page: fitz.Page) -> None:
    """Apaga só o rótulo "NF:" e o número ao lado, sem tocar no resto da linha."""
    words = page.get_text("words")
    for hit in page.search_for("NF:"):
        alvo = fitz.Rect(hit)
        for w in words:
            mesma_linha = abs(w[1] - hit.y0) < 3
            a_direita = hit.x1 - 1 <= w[0] <= hit.x1 + 60
            if mesma_linha and a_direita and w[4].strip(".-/").isdigit():
                alvo |= fitz.Rect(w[0], w[1], w[2], w[3])
        _redigir(page, alvo)


def _remover_nf(page: fitz.Page) -> None:
    """Redige o bloco DANFE/NF: número, série, emissão, chave texto + barras."""
    chaves = [
        w for w in page.get_text("words")
        if len(w[4]) >= _MIN_CHAVE_DIGITOS and w[4].isdigit()
    ]
    # o "NF:" só vale como âncora de bloco quando a chave de acesso está junto.
    # Nas etiquetas do Mercado Livre ele aparece solto no cabeçalho dos Correios
    # (Contrato/Sedex/PESO/rastreio) — ali a faixa comeria o código de rastreio.
    anchors = page.search_for("DANFE") or (page.search_for("NF:") if chaves else [])
    if not anchors:
        # etiqueta sem bloco DANFE (ex. J&T, Mercado Livre): apaga a chave solta
        # e o número da NF, preservando o cabeçalho postal em volta.
        for w in chaves:
            _redigir(page, fitz.Rect(w[0], w[1], w[2], w[3]))
        _redigir_numero_nf(page)
        return
    top = min(a.y0 for a in anchors) - 2
    teto = top + page.rect.height * _MAX_BLOCO_NF
    bottom = top + 24
    for w in chaves:
        if w[1] <= teto:
            bottom = max(bottom, w[3])
    # só a imagem COLADA no bloco (o código de barras da chave) o estende. Uma
    # imagem solta mais abaixo não pode arrastar a faixa branca até o fim da
    # página — foi o que apagava o destinatário nas etiquetas do Mercado Livre.
    rects = sorted(
        (r for img in page.get_images(full=True) for r in page.get_image_rects(img[0])),
        key=lambda r: r.y0,
    )
    for r in rects:
        if top - 4 <= r.y0 <= bottom + _GAP_IMAGEM:
            bottom = max(bottom, r.y1)
    bottom = min(bottom + 2, teto, page.rect.height)
    _redigir(page, fitz.Rect(0, top, page.rect.width, bottom), pad=0)


def _remover_logo_marketplace(page: fitz.Page) -> None:
    """Remove logo de marketplace: imagem pequena, não-quadrada (não QR) e não
    código de barras, posicionada no topo da etiqueta."""
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            if r.height <= 0:
                continue
            asp = r.width / r.height
            quadrada = 0.7 <= asp <= 1.4      # QR code
            barra = asp >= 5                  # código de barras
            no_topo = r.y0 < 32
            pequena = (r.width * r.height) < 2500
            if no_topo and pequena and not quadrada and not barra:
                faixa = _faixa_sem_texto_vizinho(page, r)
                if not faixa.is_empty:
                    _redigir(page, faixa, pad=0)


def _faixa_sem_texto_vizinho(page: fitz.Page, img: fitz.Rect, pad: float = 0.5) -> fitz.Rect:
    """Faixa branca do logo, encolhida até não encostar em palavra de fora dele.

    17/12 (Eduardo, pedido 313325): na etiqueta Temu/Anjun o código de triagem
    "SC-88" fica colado no logo da Temu; a faixa (com a folga de 0,5) encostava
    no "S" e a redação levava a letra junto ("C-88"). A palavra cujo centro está
    dentro do logo é do próprio logo e não conta.
    """
    r = fitz.Rect(img.x0 - pad, img.y0 - pad, img.x1 + pad, img.y1 + pad)
    for w in page.get_text("words"):
        p = fitz.Rect(w[:4])
        cx, cy = (p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2
        if not r.intersects(p) or img.contains(fitz.Point(cx, cy)):
            continue
        dx = cx - (img.x0 + img.x1) / 2
        dy = cy - (img.y0 + img.y1) / 2
        if abs(dx) / max(img.width, 0.1) >= abs(dy) / max(img.height, 0.1):
            if dx > 0:
                r.x1 = min(r.x1, p.x0 - 0.5)
            else:
                r.x0 = max(r.x0, p.x1 + 0.5)
        elif dy > 0:
            r.y1 = min(r.y1, p.y0 - 0.5)
        else:
            r.y0 = max(r.y0, p.y1 + 0.5)
    return r


def _remover_picking(page: fitz.Page) -> None:
    """Redige o rodapé de picking da etiqueta (SKU/Total Items/pedido/Deadline
    + a linha de itens abaixo). A âncora é "Total Items", que só existe nesse
    rodapé — a Declaração de Conteúdo tem a coluna "SKU", mas não esse rótulo.
    O rodapé com os itens do Bling é redesenhado depois, fora daqui
    (`nf_etiqueta_picking.escrever_picking`)."""
    anchors = page.search_for("Total Items")
    if not anchors:
        return
    top = min(a.y0 for a in anchors) - 2
    if top < page.rect.height * _MIN_TOPO_PICKING:
        return  # âncora fora do rodapé: apagar daqui até o fim comeria a etiqueta
    _redigir(page, fitz.Rect(0, top, page.rect.width, page.rect.height), pad=0)


def transformar_etiqueta(
    pdf_bytes: bytes,
    destinatario_nome: str | None = None,
    duimp: str | None = None,
    *,
    quebrar_na_virgula: bool = False,
    pedido: str | None = None,
) -> bytes:
    """Aplica as 4 regras de visualização e devolve os bytes do PDF transformado.

    Continua PURA e só APAGA o rodapé de picking: quem sobe a etiqueta lê o
    rodapé cru antes (`nf_etiqueta_picking.ler_picking`) e o redesenha depois
    com os itens do Bling, desviando das linhas DUIMP carimbadas aqui.

    `duimp` (Eduardo 09/09: "colocar o número da DUIMP nas etiquetas também"):
    texto pequeno no rodapé da 1ª página (a etiqueta), depois das redações.
    `quebrar_na_virgula` (M-284: só com a "Kit pelas peças" ligada) quebra na
    ", " a linha do kit que não cabe (`_linhas_duimp`); `pedido` só vai para o
    registro quando alguma DUIMP não cabe na etiqueta.

    `destinatario_nome` opcional sobrepõe o nome lido da etiqueta (o caller que
    tem o pedido pode passar o nome oficial). Sem ele, lê do bloco DESTINATÁRIO.
    """
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise EtiquetaTransformError(f"pdf_invalido: {exc}") from exc
    if doc.page_count == 0:
        raise EtiquetaTransformError("pdf_vazio")

    nome = (destinatario_nome or "").strip()
    if not nome:
        # no ML o rótulo DESTINATÁRIO só existe na Declaração (2ª página).
        for page in doc:
            nome = (_nome_destinatario(page) or "").strip()
            if nome:
                break
    inserts: list[tuple[fitz.Page, float, float, float]] = []
    for page in doc:
        _remover_logo_marketplace(page)          # 3) logo (imagem)
        _remover_nf(page)                        # 2) bloco NF
        _remover_picking(page)                   # 4) rodapé de picking
        _limpar_dados_remetente_declaracao(page)  # 1) CPF/CEP do remetente
        if nome:                                 # 1) remetente = destinatário
            plano = _plano_remetente(page)
            if plano:
                caixa, x0, baseline, fs = plano
                _redigir(page, caixa, pad=0)
                inserts.append((page, x0, baseline, fs))
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE)
    for page, x0, baseline, fs in inserts:
        page.insert_text(
            (x0, baseline), nome, fontsize=fs, fontname="helv", color=(0, 0, 0)
        )
    duimp = (duimp or "").strip()
    if duimp:
        # 14/09 (Eduardo): "tá um pouco pequena — um pouco maior e em negrito".
        # Uma linha por DUIMP (o caller junta várias com " | "), empilhadas de
        # baixo pra cima no rodapé da etiqueta, Helvetica-Bold 9 pt — menor só
        # quando a frase não cabe na largura (16/11, ver _fonte_duimp). M-284:
        # com a "Kit pelas peças", o kit que não cabe quebra na ", " (_linhas_duimp).
        first = doc[0]
        r = first.rect
        largura = r.width - 2 * _DUIMP_MARGEM
        linhas, fora = _linhas_duimp(duimp, largura, quebrar_na_virgula)
        if fora:
            logger.warning(
                "nf_etiqueta_duimp_nao_coube",
                pedido=pedido,
                linhas=len(linhas),
                de_fora=fora,
            )
        for i, txt in enumerate(reversed(linhas)):
            texto = f"DUIMP: {txt}"
            first.insert_text(
                (r.x0 + _DUIMP_MARGEM, r.y1 - 4 - i * (_DUIMP_FS + 2)), texto,
                fontsize=_fonte_duimp(texto, largura), fontname="hebo", color=(0, 0, 0),
            )
    return doc.tobytes()
