"""M-955 (15/12/2026, Prévia 168): o cartão vermelho da tela Vendas contado no SERVIDOR.

A regra é a de `apps/web/lib/cartaoVermelho.ts` (`cartoesPorConta`), que só rodava no navegador:
lá a grade mostra o cartão com o motivo e a coluna Pendências do Faturamento conta quantos cada
conta tem. Aqui só interessa a CONTAGEM (a foto diária da Comissão), então cada célula responde só
"tem cartão?", sem montar o texto do balão.

As duas têm de dar o mesmo número: `tests/test_cartao_vermelho_m955.py` sorteia grades e compara
esta conta com a do arquivo da tela, rodando o .ts de verdade. Mudou a regra lá, muda aqui.

Entradas: o `GET /api/pricing/grid?department=` e o `GET /api/pricing/conferencia?department=` em
dicionários (`model_dump(mode="json")`). Só contas, sem banco.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

Dados = Mapping[str, Any]

MARGEM_PADRAO = 5.0
FOLGA = 1e-9  # na margem exata não marca
MOTIVO_SEM_INTEGRACAO = "conta sem integração"
MOTIVO_SEM_VINCULO = "sem anúncio vinculado"
PREFIXO_KIT_SEM_INTEGRACAO = "Conta de kit sem integração"
PREFIXO_CATALOGO_SEM_VINCULO = "Sem anúncio de catálogo vinculado"
PREFIXO_CATALOGO_NAO_LIDO = "Marca de catálogo ainda não lida"
BLOQUEIOS_INATIVO = frozenset({"pausado", "em_revisao", "encerrado"})
# Status gravado do anúncio de catálogo que é anúncio parado.
STATUS_INATIVO = frozenset({"paused", "inactive", "under_review", "closed"})
FORA_DE_VENDA = re.compile(
    r"pausad|em revis|encerrad|exclu[íi]d|modera|rascunho|reprovad|removid|banid|bloquead"
    r"|congelad|desativad|n[ãa]o existe mais",
    re.I,
)
ANUNCIO_INATIVO = re.compile(r"pausad|em revis|encerrad|exclu[íi]d|modera", re.I)


def _eh_numero(v: Any) -> bool:
    """Número de verdade no JSON (texto e verdadeiro/falso não são)."""
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _numero(v: Any) -> float | None:
    """O `Number(v)` da tela: o NUMERIC pode vir como texto. Sem número = None."""
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip() or 0)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


# ------------------------------------------------------------------------------- linha Salvado
def _codigo_salvado(nomes: Iterable[Any] | None) -> bool:
    limpos = [
        "".join(c for c in unicodedata.normalize("NFD", str(n)) if not unicodedata.combining(c))
        for n in nomes or ()
    ]
    return bool(limpos) and all(n.strip().lower() == "salvado" for n in limpos)


def linha_salvado(codigos: Iterable[Dados] | None) -> bool:
    """Todos os códigos da linha com a Condição Salvado, e só ela."""
    lista = list(codigos or ())
    return bool(lista) and all(_codigo_salvado(c.get("nomes")) for c in lista)


# -------------------------------------------------------------------------------------- margem
def _margem(bruta: Dados | None) -> dict[str, Any]:
    bruta = bruta or {}
    geral, por_produto = bruta.get("geral_ligada"), bruta.get("por_produto_ligada")
    pct = _numero(bruta.get("margem_pct"))
    produtos = {str(k): _numero(v) for k, v in (bruta.get("produtos") or {}).items()}
    return {
        "pct": MARGEM_PADRAO if pct is None else pct,
        "geral": True if geral is None else bool(geral),
        "por_produto": True if por_produto is None else bool(por_produto),
        "produtos": {k: v for k, v in produtos.items() if v is not None},
    }


def _margem_da_linha(m: Dados, produto: str) -> float | None:
    """O % próprio do produto, senão a Geral, senão nenhuma (a linha não é conferida)."""
    if m["por_produto"] and produto in m["produtos"]:
        return m["produtos"][produto]
    return m["pct"] if m["geral"] else None


# ------------------------------------------------------------------------------------ anúncios
def _a_venda(a: Dados) -> bool:
    if a.get("ativo") is False:
        return False
    motivo = a.get("motivo")
    return not (a.get("preco") is None and motivo is not None and FORA_DE_VENDA.search(motivo))


def _estoque_zerado(v: Any) -> bool:
    return _eh_numero(v) and v <= 0


def _sem_estoque(a: Dados) -> bool:
    """Fora só porque o produto não tem estoque: não é problema da Tabela."""
    return (
        a.get("ativo") is False
        and a.get("sem_estoque") is True
        and _estoque_zerado(a.get("estoque_produto"))
    )


def _fora_da_margem(a: Dados, regua: float, pct: float) -> bool:
    preco = _numero(a.get("preco"))
    if preco is None or not regua > 0:
        return False
    return abs(preco - regua) / regua * 100 > pct + FOLGA


def _regua(a: Dados, celula: Dados, tabela: float, por_variacao: bool) -> float:
    """Com quem o anúncio é comparado: no envio por variação, a variação com preço projetado
    (inteiro > 0) e célula calculada usa o projetado; o resto, o preço da célula."""
    p = a.get("preco_esperado")
    if (
        por_variacao
        and _eh_numero(p)
        and float(p).is_integer()
        and p > 0
        and celula.get("source") == "computed"
    ):
        return float(p)
    return tabela


def _diverge(celula: Dados | None, conf: Dados | None, margem: Dados | None, produto: str) -> bool:
    """Algum anúncio À VENDA com o preço fora da margem da linha (o "(!)" da grade)."""
    if margem is None or conf is None or conf.get("situacao") != "conferida":
        return False
    pct = _margem_da_linha(margem, produto)
    if pct is None or celula is None or celula.get("price") is None:
        return False
    if celula.get("cell_status") in ("NA", "SV") or celula.get("source") == "disabled":
        return False
    tabela = _numero(celula["price"])
    if tabela is None:
        return False
    por_variacao = conf.get("envio_por_variacao") is True
    return any(
        _fora_da_margem(a, _regua(a, celula, tabela, por_variacao), pct)
        for a in conf.get("anuncios") or ()
        if _a_venda(a)
    )


def _tipo_sem_anuncio(motivo: str | None) -> str:
    m = motivo or ""
    if m == MOTIVO_SEM_INTEGRACAO or m.startswith(PREFIXO_KIT_SEM_INTEGRACAO):
        return "sem_integracao"
    if not m or m == MOTIVO_SEM_VINCULO or m.startswith(PREFIXO_CATALOGO_SEM_VINCULO):
        return "sem_anuncio"
    if m.startswith(PREFIXO_CATALOGO_NAO_LIDO):
        return "catalogo_nao_lido"
    return "fora_do_envio"


def _catalogo_pulado(an: Dados) -> bool:
    """Anúncio de catálogo parado que não acende: há outro ativo do mesmo produto, ou está
    pausado só por falta de estoque (M-330)."""
    bloqueio = an.get("bloqueio")
    if bloqueio not in BLOQUEIOS_INATIVO:
        return False
    if an.get("outro_ativo") is True:
        return True
    return (
        bloqueio == "pausado"
        and (an.get("status") or "").lower() == "paused"
        and _estoque_zerado(an.get("estoque_produto"))
    )


def _catalogo_inativo(cat: Dados) -> bool:
    pulados = False
    for an in cat.get("anuncios") or ():
        if an.get("bloqueio") == "so_catalogo":
            continue  # é da coluna Catálogo, não desta
        if _catalogo_pulado(an):
            pulados = True
        elif (
            an.get("bloqueio") in BLOQUEIOS_INATIVO
            or (an.get("status") or "").lower() in STATUS_INATIVO
        ):
            return True
    return not pulados and cat.get("bloqueio") in BLOQUEIOS_INATIVO


def _anuncios_do_salvado(bloco: Dados | None) -> list[dict[str, Any]]:
    """O bloco `salvado` do /grid no formato da conferência (M-586)."""
    saida = []
    for a in (bloco or {}).get("anuncios") or ():
        status = (a.get("status") or "").strip().lower()
        ativo = {"active": True}.get(status, False if status in STATUS_INATIVO else None)
        saida.append(
            {
                "preco": None,
                "motivo": None,  # a situação já está no `ativo`
                "ativo": ativo,
                "sem_estoque": status == "paused",
                "estoque_produto": a.get("estoque_produto"),
            }
        )
    return saida


def _tem_cartao(
    conta: Dados, celula: Dados | None, conf: Dados | None, diverge: bool, salvado: bool
) -> bool:
    """`motivosDoCartao` da tela, só com o sim ou não."""
    celula = celula or {}
    cat = celula.get("catalogo")
    # Na linha Salvado a caixinha Salvado da conta decide: marcada, precisa de anúncio; desmarcada,
    # não acende "sem integração" nem "sem anúncio".
    exige = salvado and conta.get("exige_anuncio_salvado") is True
    dispensa = salvado and not exige
    bloco = celula.get("salvado") if exige and cat is None and conf is None else None
    tipo_cat = tipo_conf = None
    if cat is not None and cat.get("bloqueio") == "sem_anuncio":
        tipo_cat = _tipo_sem_anuncio(cat.get("texto"))
    if conf is not None and conf.get("situacao") == "sem_anuncio":
        tipo_conf = _tipo_sem_anuncio(conf.get("motivo"))
    # a) sem integração; b) sem anúncio vinculado
    if not dispensa:
        if conta.get("integration_id") is None or tipo_cat == "sem_integracao":
            return True
        sem_vinculo = tipo_conf if cat is None else tipo_cat
        if celula.get("cell_status") == "no_link" or sem_vinculo == "sem_anuncio":
            return True
        if bloco is not None and not bloco.get("anuncios"):
            return True
    # c) anúncio vinculado inativo
    if cat is not None:
        if _catalogo_inativo(cat):
            return True
    elif tipo_conf == "fora_do_envio" and ANUNCIO_INATIVO.search(conf["motivo"]):
        return True
    lidos = _anuncios_do_salvado(bloco) if conf is None else conf.get("anuncios") or []
    if lidos and not any(map(_a_venda, lidos)) and not all(map(_sem_estoque, lidos)):
        return True
    # d) o último envio deu erro; e) fora da margem
    return celula.get("cell_status") == "error" or diverge


# ----------------------------------------------------------------------------------- a contagem
def _chave(c: Dados) -> tuple[str, str]:
    return str(c["pricing_product_id"]), str(c["pricing_account_id"])


def _marcadas(conferencia: Dados | None, campo: str) -> set[tuple[str, str]] | None:
    lista = (conferencia or {}).get(campo)
    return None if lista is None else {_chave(c) for c in lista}


def cartoes_por_conta(grade: Dados, conferencia: Dados | None) -> dict[str, int]:
    """{conta da Vendas: quantos cartões vermelhos}, de UM departamento; conta sem cartão = 0."""
    # A marca que a conferência já tirou do banco (sem vínculo, último envio com erro) não vale.
    vivas = {
        "no_link": _marcadas(conferencia, "sem_vinculo"),
        "error": _marcadas(conferencia, "erro_de_envio"),
    }
    celulas: dict[tuple[str, str], Dados] = {}
    for c in grade["cells"]:
        chave = _chave(c)
        ainda = vivas.get(c.get("cell_status") or "")
        vencida = ainda is not None and chave not in ainda
        celulas[chave] = {**c, "cell_status": "auto"} if vencida else c
    conferidas = {_chave(c): c for c in (conferencia or {}).get("celulas") or ()}
    margem = _margem(conferencia.get("margem")) if conferencia is not None else None
    contas = {str(a["id"]): a for a in grade["accounts"]}
    produtos = [(str(p["id"]), linha_salvado(p.get("condicao_codigos"))) for p in grade["products"]]
    saida = dict.fromkeys(contas, 0)
    for id_, conta in contas.items():
        # Na coluna de catálogo, quem tem a integração (e a caixinha Salvado) é a conta de kit dela.
        base = conta.get("conta_base_id") if conta.get("canal") == "catalogo" else None
        dona = contas.get(str(base), conta) if base else conta
        for produto, salvado in produtos:
            celula, conf = celulas.get((produto, id_)), conferidas.get((produto, id_))
            diverge = _diverge(celula, conf, margem, produto)
            saida[id_] += _tem_cartao(dona, celula, conf, diverge, salvado)
    return saida
