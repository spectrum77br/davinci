"""O PDF do caso do SAC: o Histórico e/ou o Laudo (M-901, Prévia 162 F).

Sai do Imprimir da aba Garantia do Atendimento. Serviço PURO: recebe o que a rota já leu (o caso, a
venda, a marca, os e-mails de `garantia_emails.do_cliente` e o laudo salvo) e devolve os bytes.

O PDF sai da mão da equipe, então aqui não entra o custo (nem do caso, nem do Estoque) e todo texto
livre — e-mail, formulário, nome de anexo e laudo — passa por `limpador`: sem CPF, e-mail, telefone,
CEP nem endereço.

Texto longo vai em `<p>`, nunca em célula: a célula mais alta que a página não quebra (o mesmo
cuidado de `certificacoes_pdf`)."""

from __future__ import annotations

import html
import io
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

import pymupdf

from app.services import garantia_sac
from app.services.atendimento import ia
from app.services.garantia import SAO_PAULO, cpf_valido, nome_sem_apelido, so_digitos

Partes = Literal["historico", "laudo", "tudo"]

SEM_VALOR = "—"
SEM_VENDA = "venda não reconhecida"
SEM_EMAILS = "Nenhum e-mail com este cliente"
ILEGIVEL = "(não foi possível ler)"
ENVIADO = "sent"
FORMULARIO = "Site · formulário do SAC"
# O que o cliente digitou e vai numa célula do quadro (o texto inteiro está nos e-mails).
CELULA_MAX = 300


@dataclass(frozen=True)
class VendaDoPdf:
    """A venda achada. `produto`: a descrição do Estoque."""

    produto: str | None
    plataforma: str | None
    conta: str | None
    pedido: str | None
    nota_fiscal: str | None


@dataclass(frozen=True)
class CasoDoPdf:
    """O caso do SAC. `campos`: o formulário (`garantia_sac.campos_do_formulario`); `venda` None =
    não reconhecida."""

    protocolo: str
    recebido_em: datetime
    encerrado_em: datetime | None
    campos: dict
    venda: VendaDoPdf | None


@dataclass(frozen=True)
class MarcaDoPdf:
    nome: str
    email_sac: str | None = None
    logo: bytes | None = None


def montar(
    partes: Partes,
    caso: CasoDoPdf,
    marca: MarcaDoPdf,
    *,
    emails: Iterable[Any] = (),
    laudo: str | None = None,
    agente: str | None = None,
    gerado_em: datetime | None = None,
) -> bytes:
    """`emails`: os itens de `garantia_emails.do_cliente`, do mais antigo ao mais novo. `agente`: a
    linha "Feito pelo Agente…" (`garantia_laudo.linha_do_agente`)."""
    agora = gerado_em or datetime.now(SAO_PAULO)
    da_venda = (caso.venda.pedido, caso.venda.nota_fiscal) if caso.venda else ()
    limpar = limpador(caso.campos, numeros_do_caso(caso.campos, *da_venda))
    corpos = []
    if partes in ("historico", "tudo"):
        corpos.append(_historico(caso, emails, limpar, agora))
    if partes in ("laudo", "tudo"):
        if not (laudo or "").strip():
            raise ValueError("laudo vazio")
        corpos.append(_laudo(caso.protocolo, laudo, agente, limpar))
    return _carimbar(_desenhar(corpos), caso.protocolo, marca, agora)


# ── Os textos do quadro ─────────────────────────────────────────────────────


def data_hora(quando: datetime) -> str:
    """ "15/12/2026 09:30", no horário de Brasília."""
    return quando.astimezone(SAO_PAULO).strftime("%d/%m/%Y %H:%M")


def nome_curto(nome: str | None) -> str:
    """O primeiro nome e a inicial do último ("Ivan S."), como na tela: sem o apelido da loja
    entre parênteses ("Maria da Nota (maria_n)" → "Maria N.")."""
    partes = nome_sem_apelido(nome).split()
    if not partes:
        return SEM_VALOR
    return partes[0] if len(partes) == 1 else f"{partes[0]} {partes[-1][0].upper()}."


def prazo(
    data_defeito: date | None,
    encerrado_em: datetime | None,
    hoje: date,
    dias: int = garantia_sac.PRAZO_DIAS,
) -> str:
    """O cronômetro da tela (`prazo()` de AtendimentoAbaGarantia.vue): a data do defeito + 30 dias;
    no caso finalizado, em quantos dias foi resolvido."""
    if data_defeito is None:
        return "sem data"
    if encerrado_em is not None:
        n = max(0, (encerrado_em.astimezone(SAO_PAULO).date() - data_defeito).days)
        return f"resolvido em {_dias(n)}"
    resta = dias - (hoje - data_defeito).days
    if resta > 0:
        return f"falta{'' if resta == 1 else 'm'} {_dias(resta)}"
    if resta == 0:
        return "vence hoje"
    return f"vencido há {_dias(-resta)}"


def _dias(n: int) -> str:
    return f"{n} dia" if n == 1 else f"{n} dias"


def _campo(campos: dict, chave: str) -> str | None:
    v = campos.get(chave)
    return v.strip() or None if isinstance(v, str) else None


# ── A limpeza dos dados pessoais ────────────────────────────────────────────

# Fica invisível na tela, mas parte o dado e o esconde das regras (o hífen opcional, o espaço de
# largura zero, os de controle).
_INVISIVEL = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff"
    r"\ue100\ud800-\udfff]"
)
_TRACO = re.compile(r"(?<=\d)[\u2010-\u2015\u2212](?=\d)")  # "98765–4321"
_ESPACOS, _LINHAS = re.compile(r"[^\S\n]+"), re.compile(r"\n(?: ?\n)+")
# O bloco do comprador no formulário do SAC. O do caso vira cartão; o de OUTRO caso do mesmo
# cliente, ou o citado numa resposta (com o ">" em cada linha), vem cru no texto do e-mail. O "[…]"
# é o fim da citação que `responder.citacao` cortou.
_COMPRADOR = re.compile(
    r"Nome completo(?=.{0,400}?CPF).{0,1500}?"
    r"(?=[>\s]{0,20}(?:2\. ?Dados da compra|Local da compra|\[…\]))",
    re.S,
)
SEM_COMPRADOR = "[dados do comprador]"
# Esse formulário cola o rótulo no valor: sem o espaço, nenhuma regra reconhece o dado.
_ROTULO_COLADO = re.compile(
    r"(?<![A-Za-zÀ-ÿ])((?:CPF|CEP|Telefone|(?:Telefone/)?WhatsApp)(?=\(?\d)"
    r"|Endere[çc]o completo(?=[A-ZÀ-Ý\d]))"
)
# O formulário, e não o cliente que respondeu em lista ("Nome completo: … / Defeito: …"): tem o
# título do bloco logo antes, ou algum rótulo colado.
_TITULO_DO_COMPRADOR = re.compile(r"Dados do comprador[>\s]{0,20}\Z")
# O dado do formulário fora do bloco: a citação que não traz o começo ou o fim dele. O que vem
# depois do número, na mesma linha, fica; o endereço vai até o fim dela.
_LINHA_DO_COMPRADOR = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:(?:CPF|CEP|Telefone|(?:Telefone/)?WhatsApp)(?=\(?\d)"
    r"[\d().+/-]+(?:[ \xa0][\d().+/-]+)*"
    r"|Endere[çc]o completo(?=[A-ZÀ-Ý\d])[^\n]*)"
)


def sem_comprador(texto: str) -> str:
    """O texto do e-mail sem os dados do comprador do formulário do SAC citado nele (o nome, o CPF,
    o e-mail, o telefone, o CEP e o endereço). O resto fica como está. PURA."""
    return _LINHA_DO_COMPRADOR.sub(SEM_COMPRADOR, _sem_o_bloco(texto))


def _sem_o_bloco(texto: str) -> str:
    def trocar(m: re.Match[str]) -> str:
        antes = texto[max(0, m.start() - 60) : m.start()]
        do_site = _ROTULO_COLADO.search(m.group(0)) or _TITULO_DO_COMPRADOR.search(antes)
        return f"{SEM_COMPRADOR} " if do_site else m.group(0)

    return _COMPRADOR.sub(trocar, texto)


# O que parece dado pessoal e não é, e as regras trocariam: o arquivo do WhatsApp, a data com ponto
# ou traço seguida da hora e o código de postagem dos Correios.
_NAO_E_DADO = (
    re.compile(r"\b[A-Z]{3}-\d{8}-WA\d+"),
    re.compile(r"(?<![\w.-])(?:\d{1,2}[.-]\d{1,2}[.-]20\d{2}|20\d{2}-\d{2}-\d{2})(?![\w-])"),
    re.compile(
        r"\bc[óo]digo (?:de )?(?:postagem|autoriza[çc][ãa]o|rastreio|rastreamento|coleta)"
        r"(?: [ée])?:? ?\d{8,13}(?!\d)",
        re.I,
    ),
)
# Posto entre as letras do que fica, nenhuma regra casa; sai no fim. (De uso privado: não existe
# em texto nenhum.)
_CORTE = "\ue100"
# Num texto sem espaço ("a.a.a.a…", 20 mil letras) a regra do e-mail de `ia.mascarar` leva minutos,
# e o PDF é feito com a API parada: partido em pedaços, é na hora.
_SEM_ESPACO = re.compile(r"[\w.+-]{200}")


# Os 11 números com qualquer pontuação ("529.982.247 - 25"): quem usa confere se é um CPF.
CPF_SOLTO = re.compile(r"(?<!\d)\d(?:[ \xa0./()\u2010-\u2015\u2212-]{0,3}\d){10}(?!\d)")


def _se_for_cpf(m: re.Match[str]) -> str:
    return "[CPF]" if cpf_valido(so_digitos(m.group(0))) else m.group(0)


_VIA = r"(?:Rua|R\.|Avenida|Av\.?|Travessa|Alameda|Viela|Estrada|Rodovia|Pra[çc]a)"
# O que `ia.mascarar` deixa passar.
_A_MAIS: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    # O CPF com outra pontuação: só o que é CPF de verdade.
    (CPF_SOLTO, _se_for_cpf),
    (re.compile(r"(?<![\w/])\(?\d{2}\)? ?9? ?\d{4} ?[–-] ?\d{4}(?![\w/])"), "[TELEFONE]"),
    # O celular sem DDD e o número depois de "fone", "whats"…
    (re.compile(r"(?<![\w/.-])9[ .]?\d{4}[ .-]\d{4}(?![\w/-])"), "[TELEFONE]"),
    (
        re.compile(
            r"\b((?:tele)?fone|whats\w{0,5}|zap|cel|celular|contato)\b([^\d\n]{0,15})"
            r"9?[ .]?\d{4}[ .-]?\d{4}(?!\d)",
            re.I,
        ),
        r"\1\2[TELEFONE]",
    ),
    (re.compile(r"[\w.+-]+ ?@ ?[\w-]+\.[\w.]+|\b[\w.+-]+@[\w-]+"), "[EMAIL]"),
    (re.compile(r"(?<![\w.])\d{2}\.\d{3}-\d{3}(?![\w-])"), "[CEP]"),
    (re.compile(r"\b(cep\W{0,4})\d{2}\.?\d{3}[ .-]?\d{3}\b", re.I), r"\1[CEP]"),
    (re.compile(r"\((?=\[TELEFONE\](?!\)))"), ""),  # o "(" do DDD que sobrou
    # A rua sem número, ou com ele por extenso ("Rua Imaginária, número 77").
    (
        re.compile(
            rf"\b{_VIA} (?:d[aeo]s? )?[A-ZÀ-Ý]\w*(?: (?:d[aeo]s? |e )?[A-ZÀ-Ý]\w*){{0,5}}"
            r"(?:,? (?:n[úu]mero|n[º°o.]*|s/n)\.? ?\d{0,5}\b)?"
        ),
        "[ENDERECO]",
    ),
    # "Endereço: …", até o fim da frase ou da linha.
    (
        re.compile(
            r"\b(endere[çc]o(?: (?:completo|novo|atual|residencial|de entrega|de envio))? ?:)\s*"
            r"[^\s.;][^\n.;]{0,160}",
            re.I,
        ),
        r"\1 [ENDERECO]",
    ),
    # O complemento que sobrou.
    (
        re.compile(
            r"\[ENDERECO\](?:[ ,-]{1,3}(?:(?:ap|apto|apartamento|bloco|bl|torre|casa|conjunto|cj"
            r"|lote)\b\.? ?(?:\d{1,5}[a-z]?|[a-z])\b|fundos\b))+",
            re.I,
        ),
        "[ENDERECO]",
    ),
)


def limpador(
    campos: dict, numeros: Iterable[str | None] = (), nomes: tuple[str, ...] = ()
) -> Callable[[str | None], str]:
    """A função que tira o dado pessoal de um texto livre: `ia.mascarar` e, em volta dela, o que o
    próprio cliente pôs no formulário — escrito de outro jeito no e-mail (sem DDD, sem número) — e
    o que ela não reconhece. É a limpeza do PDF e a da entrada da IA do laudo (`garantia_laudo`).

    `numeros`: o que não é dado pessoal e fica como está (`numeros_do_caso`). Sem isto o pedido do
    Mercado Livre, de 16 dígitos, viraria "[CARTAO]". `nomes`: os que também saem; no PDF, nenhum
    ("Olá, Ivan" fica)."""
    trocas = dados_do_formulario(campos)
    ficam = [
        *(re.compile(rf"(?<![\w-]){re.escape(n)}(?![\w-])") for n in numeros if n and len(n) > 3),
        *_NAO_E_DADO,
    ]

    def limpar(texto: str | None) -> str:
        t = (texto or "").replace("\r\n", "\n").replace("\r", "\n")
        t = _TRACO.sub("-", _INVISIVEL.sub("", t))
        # Um espaço só e uma linha em branco só (o PDF já os junta): com milhares deles seguidos,
        # as regras de endereço levariam minutos.
        t = _LINHAS.sub("\n\n", _ESPACOS.sub(" ", t))
        t = _ROTULO_COLADO.sub(r"\1 ", _sem_o_bloco(t))
        for padrao, marca in trocas:
            t = padrao.sub(marca, t)
        for padrao in ficam:
            t = padrao.sub(lambda m: _CORTE.join(m.group(0)), t)
        t = ia.mascarar(_SEM_ESPACO.sub(rf"\g<0>{_CORTE}", t), nomes)
        for padrao, marca in _A_MAIS:
            t = padrao.sub(marca, t)
        return t.replace(_CORTE, "")

    return limpar


def dados_do_formulario(campos: dict) -> list[tuple[re.Pattern[str], str]]:
    """O CPF, o telefone, o CEP, o e-mail e o endereço do formulário, em qualquer pontuação."""

    def digitos(chave: str) -> str:
        return re.sub(r"\D", "", _campo(campos, chave) or "")

    def soltos(numero: str) -> str:
        return r"[\s.()/–-]{0,4}".join(numero)

    saida: list[tuple[str, str]] = []
    if len(cpf := digitos("cpf")) == 11:
        saida.append((rf"(?<!\d){soltos(cpf)}(?!\d)", "[CPF]"))
    if len(fone := digitos("telefone")) >= 8:
        # Os 8 últimos, com ou sem o 9, o DDD e o +55.
        prefixo = r"(?:\+?55[\s.-]{0,3})?(?:\(?\d{2}\)?[\s.-]{0,3})?(?:9[\s.-]{0,3})?"
        saida.append((rf"(?<!\d){prefixo}{soltos(fone[-8:])}(?!\d)", "[TELEFONE]"))
    if len(cep := digitos("cep")) == 8:
        saida.append((rf"(?<!\d){soltos(cep)}(?!\d)", "[CEP]"))
    if "@" in (email := _campo(campos, "email") or ""):
        saida.append((re.escape(email), "[EMAIL]"))
    endereco = " ".join((_campo(campos, "endereco") or "").split())
    # O endereço inteiro; a rua (o pedaço antes do número); e a rua sem o "Rua" ("R das Flores").
    rua = re.split(r"\s*(?:,|;|\s-\s|\d)", endereco)[0]
    sem_tipo = re.sub(rf"^(?:{_VIA}|R|Al\.?|Tv\.?)\s+", "", rua, flags=re.I)
    for trecho in (endereco, rua, sem_tipo if sem_tipo != rua else ""):
        if len(trecho.split()) >= 2 and re.search(r"[^\W\d_]", trecho):
            nome = r"\s+".join(re.escape(p) for p in trecho.split())
            tipo = r"(?:\b(?:r|av|al|tv)\.?\s+)?" if trecho == sem_tipo else ""
            numero = r"(?:\s{0,2},?\s{0,2}(?:n[º°o.]{0,2}\s?)?\d{1,6})?"
            saida.append((rf"(?<!\w){tipo}{nome}(?!\w){numero}", "[ENDERECO]"))
    return [(re.compile(p, re.IGNORECASE), marca) for p, marca in saida]


# O nº de série, o pedido ou a NF que o cliente digitou: um código só, com ou sem "SN" na frente.
_CODIGO = re.compile(r"(?:(?:S/?N|n[º°o.]{0,2}|lote)[ :]{1,2})?([A-Z\d][\w./-]{3,40})", re.I)
_TELEFONE_PURO = re.compile(r"(?:55)?[1-9]{2}(?:9\d{8}|[2-5]\d{7})|9?\d{4}-\d{4}")


def _codigo(campos: dict, chave: str) -> str | None:
    """O campo do formulário, se é um código; a frase, o CPF e o telefone não ficam."""
    achado = _CODIGO.fullmatch(_campo(campos, chave) or "")
    if achado is None or not re.search(r"\d", achado.group(1)):
        return None
    codigo = achado.group(1)
    pessoal = cpf_valido(re.sub(r"\D", "", codigo)) or _TELEFONE_PURO.fullmatch(codigo)
    return None if pessoal else codigo


def numeros_do_caso(campos: dict, *da_venda: str | None) -> list[str | None]:
    """Os da venda (o pedido, a NF) e os que o cliente digitou (o laudo traz o nº de série): o que
    o `limpador` não tira."""
    return [*(_codigo(campos, c) for c in ("serie", "pedido", "nota_fiscal")), *da_venda]


# ── O conteúdo (HTML) ───────────────────────────────────────────────────────

_CSS = """
body { margin: 0; font-family: sans-serif; font-size: 9.5px; line-height: 1.35; color: #1f2937;
  overflow-wrap: break-word; }
h1 { font-size: 16px; color: #111827; margin: 0; }
h2 { font-size: 10px; font-weight: normal; color: #6b7280; margin: 2px 0 12px; }
h3 { font-size: 12px; color: #111827; margin: 16px 0 4px; }
h4 { font-size: 9.5px; color: #111827; margin: 12px 0 4px; }
table { width: 100%; border-collapse: collapse; }
td { border-top: 1px solid #e5e7eb; padding: 4px 6px 4px 0; vertical-align: top; }
td.rotulo { width: 110px; color: #6b7280; }
p { margin: 0 0 6px; }
p.nota { color: #6b7280; }
"""

# Os de controle quebram a leitura do HTML; a tabulação e a quebra de linha ficam.
_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
# Na célula o MuPDF não parte a palavra comprida (o `overflow-wrap` não vale): o espaço de largura
# zero diz onde.
_PALAVRA_LONGA = re.compile(r"\S{40}")


def _em_linha(texto: str) -> str:
    return html.escape(_CONTROLE.sub("", texto))


def _paragrafos(texto: str) -> str:
    """O texto inteiro: cada bloco separado por linha em branco vira um `<p>`."""
    limpo = _CONTROLE.sub("", texto.replace("\r\n", "\n").replace("\r", "\n"))
    return "".join(
        f"<p>{html.escape(bloco.strip()).replace(chr(10), '<br>')}</p>"
        for bloco in re.split(r"\n\s*\n", limpo)
        if bloco.strip()
    )


def _titulo(titulo: str, protocolo: str) -> str:
    return f"<h1>{titulo}</h1><h2>Garantia {_em_linha(protocolo)}</h2>"


def _historico(
    caso: CasoDoPdf, emails: Iterable[Any], limpar: Callable[[str | None], str], agora: datetime
) -> str:
    venda = caso.venda
    do_cliente = {
        chave: limpar(_campo(caso.campos, chave))[:CELULA_MAX]
        for chave in ("nome", "modelo", "nota_fiscal", "data_problema")
    }
    defeito_em = garantia_sac.data_do_defeito(_campo(caso.campos, "data_problema"))
    data_defeito = defeito_em.strftime("%d/%m/%Y") if defeito_em else do_cliente["data_problema"]
    if venda is not None:
        produto = venda.produto
        pedido = " · ".join(p for p in (venda.plataforma, venda.conta, venda.pedido) if p)
        nota = venda.nota_fiscal
    else:
        produto, nota = (
            f"{v} (cliente)" if v else None
            for v in (do_cliente["modelo"], do_cliente["nota_fiscal"])
        )
        pedido = SEM_VENDA
    hoje = agora.astimezone(SAO_PAULO).date()
    linhas = (
        ("Cliente", nome_curto(do_cliente["nome"])),
        ("Produto", produto),
        ("Pedido", pedido),
        ("Nota fiscal", nota),
        ("Recebido em", data_hora(caso.recebido_em)),
        ("Data do defeito", data_defeito),
        ("Prazo", prazo(defeito_em, caso.encerrado_em, hoje)),
        ("Situação", "Aberta" if caso.encerrado_em is None else "Fechada"),
    )
    quadro = "".join(
        f'<tr><td class="rotulo">{rotulo}</td><td>'
        f"{_em_linha(_PALAVRA_LONGA.sub(lambda m: m.group(0) + chr(0x200B), valor or SEM_VALOR))}"
        "</td></tr>"
        for rotulo, valor in linhas
    )
    trocados = "".join(_email(e, caso.campos, data_defeito, limpar) for e in emails)
    return (
        _titulo("Histórico do atendimento", caso.protocolo)
        + f"<table>{quadro}</table><h3>E-mails</h3>"
        + (trocados or f'<p class="nota">{SEM_EMAILS}</p>')
    )


def _email(e: Any, campos: dict, data_defeito: str, limpar: Callable[[str | None], str]) -> str:
    rotulo = "Anexos"
    # O técnico ou um recado interno: só "Outro", porque o PDF pode ir para fora (M-961).
    quem = "Outro" if e.terceiro else "Cliente"
    sentido = f"SAC → {quem}" if e.direcao == ENVIADO else f"{quem} → SAC"
    if e.formulario:
        # Nunca o corpo cru: é ele que tem o CPF e o endereço.
        sentido, rotulo = FORMULARIO, "Arquivos"
        corpo = _formulario(campos, data_defeito, limpar)
    elif e.texto is None:
        corpo = _paragrafos(ILEGIVEL)
    else:
        corpo = _paragrafos(limpar(e.texto))
    nomes = [limpar(a.nome) or "anexo" for a in e.anexos]
    anexos = f'<p class="nota">{rotulo}: {_em_linha(", ".join(nomes))}</p>' if nomes else ""
    return f"<h4>{data_hora(e.recebido_em)} · {_em_linha(sentido)}</h4>{corpo}{anexos}"


def _formulario(campos: dict, data_defeito: str, limpar: Callable[[str | None], str]) -> str:
    caiu = garantia_sac.queda(_campo(campos, "queda_liquido_voltagem"))
    queda = SEM_VALOR if caiu is None else "Sim" if caiu else "Não"
    conexao = limpar(garantia_sac.conexao(_campo(campos, "tipo_conexao")))
    defeito = limpar(_campo(campos, "descricao"))
    return _paragrafos(f"Defeito informado: {defeito or SEM_VALOR}") + _paragrafos(
        f"Data do defeito: {data_defeito or SEM_VALOR} · Queda: {queda}"
        f" · Conexão: {conexao or SEM_VALOR}"
    )


def _laudo(
    protocolo: str, laudo: str, agente: str | None, limpar: Callable[[str | None], str]
) -> str:
    linha = agente if agente and agente not in laudo else None
    return (
        _titulo("Laudo técnico de garantia", protocolo)
        + _paragrafos(limpar(laudo))
        + (f'<p class="nota">{_em_linha(linha)}</p>' if linha else "")
    )


# ── O desenho ───────────────────────────────────────────────────────────────

_PAGINA = pymupdf.paper_rect("a4")
_MARGEM = 48
_AREA = pymupdf.Rect(_MARGEM, 78, _PAGINA.width - _MARGEM, _PAGINA.height - 54)
_UMA_LINHA = 20
_LOGO_LARGURA, _LOGO_ALTURA = 150, 28
_HELVETICA = pymupdf.Font("helv")  # mede o "·" e o "ã"; `get_text_length` erra a largura deles
_CINZA, _ESCURO, _LINHA = (0.42, 0.45, 0.50), (0.07, 0.09, 0.15), (0.90, 0.91, 0.92)


def _desenhar(corpos: list[str]) -> bytes:
    """Cada corpo começa numa página nova."""
    saida = io.BytesIO()
    writer = pymupdf.DocumentWriter(saida)
    try:
        for corpo in corpos:
            story = pymupdf.Story(html=corpo, user_css=_CSS)
            mais = True
            while mais:
                dispositivo = writer.begin_page(_PAGINA)
                mais, cheio = story.place(_AREA)
                if mais and (corte := _titulo_no_pe(story)):
                    mais, cheio = story.place(_AREA + (0, 0, 0, corte - _AREA.y1))
                story.draw(dispositivo)
                writer.end_page()
                if mais and pymupdf.Rect(cheio).is_empty:
                    # Nada coube na página em branco: sem isto, seriam páginas sem fim.
                    raise RuntimeError("o texto não coube na página")
    finally:
        writer.close()
    return saida.getvalue()


def _titulo_no_pe(story: pymupdf.Story) -> float | None:
    """Onde cortar a página para a data do e-mail não ficar sozinha no pé dela (o MuPDF não lê o
    `page-break-after: avoid`); None = não há o que cortar."""
    alturas: list[tuple[float, float]] = []
    story.element_positions(
        lambda p: alturas.append((p.rect[1], p.rect[3])) if p.heading and p.open_close & 1 else None
    )
    if not alturas:
        return None
    topo, base = max(alturas)
    return topo - 1 if base > _AREA.y1 - _UMA_LINHA and topo > _AREA.y0 + _UMA_LINHA else None


def _carimbar(pdf: bytes, protocolo: str, marca: MarcaDoPdf, agora: datetime) -> bytes:
    """O cabeçalho e o rodapé, depois de saber quantas páginas são."""
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        total = doc.page_count
        direita = f"SAC · {marca.email_sac}" if marca.email_sac else "SAC"
        fim = _PAGINA.width - _MARGEM
        logo = 0
        for n, pagina in enumerate(doc, start=1):
            if n == 1 or logo:
                logo = _por_logo(pagina, marca.logo, logo)
            # Tudo num desenho só: um por texto triplicava o tempo do carimbo.
            forma = pagina.new_shape()
            if not logo:
                forma.insert_text(
                    (_MARGEM, 49), marca.nome.upper(), fontname="hebo", fontsize=13, color=_ESCURO
                )
            forma.insert_text(
                (fim - _HELVETICA.text_length(direita, 9), 48), direita, fontsize=9, color=_CINZA
            )
            rodape = f"{protocolo} · página {n} de {total} · gerado em {data_hora(agora)}"
            forma.insert_text(
                ((_PAGINA.width - _HELVETICA.text_length(rodape, 8)) / 2, _PAGINA.height - 28),
                rodape,
                fontsize=8,
                color=_CINZA,
            )
            forma.draw_line((_MARGEM, 62), (fim, 62))
            forma.finish(color=_LINHA, width=0.8)
            forma.commit()
        doc.set_metadata(
            {"title": f"Garantia {protocolo}", "author": marca.nome, "creator": "DaVinci"}
        )
        return doc.tobytes(garbage=4, deflate=True)


def _por_logo(pagina: pymupdf.Page, logo: bytes | None, xref: int) -> int:
    """O logo à esquerda do cabeçalho; devolve a imagem, para as outras páginas usarem a mesma.
    0 = sem logo ou ilegível: fica o nome da marca."""
    if not logo:
        return 0
    try:
        figura = pymupdf.Pixmap(logo)
        if figura.is_unicolor:
            return 0  # o arquivo cortado abre, mas em branco
        escala = min(_LOGO_LARGURA / figura.width, _LOGO_ALTURA / figura.height)
        caixa = pymupdf.Rect(0, 0, figura.width * escala, figura.height * escala)
        caixa += (_MARGEM, 28, _MARGEM, 28)
        return pagina.insert_image(caixa, stream=None if xref else logo, xref=xref)
    except (RuntimeError, ValueError, ZeroDivisionError, pymupdf.mupdf.FzErrorBase):
        return 0
