"""Preço por variação no anúncio com kits diferentes da linha (M-331, 03/12/2026).

Pedido do dono (aprovado na Prévia 82): "tem o sku do kit8 e kit 1 no anuncio. [...] faça uma
projeçao de valor do anuncio que nao tem o valor previsto".

Hoje a célula (conta × linha da Tabela de Preços) tem UM preço e ele vale para todas as variações
do anúncio: o que vem depois do "+" no SKU não é olhado. Na Shopee e no TikTok o preço é por
variação, e o mesmo anúncio pode ter o kit 1 e o kit 8 da linha. Ex.: Shopee lucas mei (kit 8), T8
(dg101, célula 1780): o anúncio 58270127108 tem dg101.pi (kit 1) e dg101.pi+a003.pi+a019.pi+
a020.pi (kit 8) — a conferência comparava o kit 1 com os 1780 do kit 8; o preço dele é 1177.

Este módulo diz, por conta, linha e anúncio, se o anúncio é COMUM, MISTO ou TRAVA e, por variação,
o kit, o preço (inteiro ou null) e o motivo (com motivo: preço null, não envia). As regras são
funções puras (o envio vai usá-las depois); `acrescimos_da_conferencia` lê o banco de uma vez
(número fixo de consultas, num savepoint) para o GET /api/pricing/conferencia e o POST
/api/pricing/conferencia/celula — nada é gravado.

1. Variações do anúncio (`variacoes_do_anuncio`): todo vínculo do anúncio que casa com a linha pela
   regra do resolvedor (`sku_casa_no_departamento` com o products.sku; external_sku só sem
   product_id), até morto e repetido; e, de `listing_variations` (não as sumidas da loja nem a
   linha "variações não lidas"), a variação SEM vínculo nenhum (de produto nenhum) cujo SKU da
   loja casa com a linha: conta, mas não recebe preço ("Vínculo em dúvida"). A chave de cada
   ponta é a do Vincular (`vinculo_manual.normalizar_chave`).
2. Kit (`kit_do_sku`): o SKU em minúsculas, peças sem espaço e sem a tag de envio
   (`produto_regras.sku_base`). A 1ª peça é um código da linha (vários, por vírgula); sem "+" =
   kit 1; as outras peças, em qualquer ordem e sem juntar repetidas, no mapa fixo `MAPA_KITS`.
3. Kit null: "Acessórios não reconhecidos" (sem SKU, outra 1ª peça, peça vazia, fora do mapa) ou
   "Vínculo em dúvida" (variação vazia ou "0"; dois vínculos de kits diferentes na variação; SKU
   da loja — a coluna `sku_loja` de listing_variations, senão o external_sku — de outra linha ou
   de outro kit, o curinga "xx1" da Shopee também; vazio não conta).
4. Só Shopee/TikTok, conta de kit 1 a 8, Celular. MISTO: 2 ou mais kits no anúncio, até fora da
   venda ou morto (null não conta). TRAVA: não misto, 2 ou mais variações, alguma não morta com
   kit null e restos de SKU diferentes (o resto = as peças depois da 1ª, sem tag, em ordem e com
   as repetidas; do SKU do vínculo e do SKU da loja). COMUM: como hoje.
5. Misto: o kit da conta fica null (vale a célula); outro kit, `calculate` com uma CÓPIA da conta
   (`copia_da_conta`; mudar `account.kit_number` gravaria) no kit dele, com a linha, o ajuste e o
   tipo do /grid (`preco_do_kit`), ou "Sem preço projetado". Trava: o kit da conta como hoje; as
   outras variações, o motivo delas ou "Sem preço projetado".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import Text, any_, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CentroCusto,
    Integration,
    IntegrationPlatform,
    ListingVariation,
    PricingAccount,
    PricingOverride,
    PricingProduct,
    Product,
    ProductLink,
    ProdutoCadastro,
    ProdutoCadastroTipo,
)
from app.models.produto_cadastro import CHAVE_COMPOSICAO
from app.services.pricing.anuncios import CANAL_KIT, LinhasDoDepartamento
from app.services.pricing.calc import _kit_value, calculate
from app.services.pricing.estoque_linha import DEPARTAMENTO_CELULAR
from app.services.pricing.posicoes import CAMPOS_MARGEM_FRETE
from app.services.pricing.sku_match import sku_casa_no_departamento, variants_of
from app.services.produto_composicao import normalizar_estrutura
from app.services.produto_regras import sku_base
from app.services.sku_tag_envio import tags_de_envio
from app.services.vinculo_manual import normalizar_chave
from app.services.vinculo_saude import norm_sku

logger = structlog.get_logger()

COMUM = "comum"
MISTO = "misto"
TRAVA = "trava"

MOTIVO_ACESSORIOS = "Acessórios não reconhecidos"
MOTIVO_DUVIDA = "Vínculo em dúvida"
MOTIVO_SEM_PROJECAO = "Sem preço projetado"

# As peças depois da 1ª de cada kit, em qualquer ordem (o kit 1 também é a linha sozinha, sem
# "+"). Fora daqui: "Acessórios não reconhecidos".
MAPA_KITS: dict[int, tuple[str, ...]] = {
    1: ("a001",),
    2: ("a003",),
    3: ("a004",),
    4: ("a003", "a004"),
    5: ("a004", "a019"),
    6: ("a003", "a019"),
    7: ("a020",),
    8: ("a003", "a019", "a020"),
}
_KIT_POR_RESTO: dict[tuple[str, ...], int] = {
    tuple(sorted(pecas)): kit for kit, pecas in MAPA_KITS.items()
}

# D1: o SKU-curinga que a Shopee usa em variação sem produto (o anúncio 58270127117 tem umas 20
# variações com ele). Na variação com vínculo é SKU de outra linha (dúvida); sem vínculo não casa
# com linha nenhuma e nem entra.
SKU_CURINGA = "xx1"

# Variação vazia ou "0" (a Shopee grava "0" no anúncio sem modelo): "Vínculo em dúvida".
_SEM_VARIACAO = frozenset({"", "0"})

PLATAFORMAS = frozenset({IntegrationPlatform.SHOPEE, IntegrationPlatform.TIKTOK})

# D3: "KIT 08" = "Kit 8" (sem caixa, número inteiro).
_NOME_DO_KIT = re.compile(r"kit\s*0*(\d+)")

FONTE_CALCULADA = "computed"

Chave = tuple[str, str]


# ------------------------------------------------------------ kit do SKU


@dataclass(frozen=True, slots=True)
class KitLido:
    """O kit de um SKU para a linha. `motivo` só com `kit` None. `primeira` e `resto` (as peças
    depois da 1ª, em ordem e com as repetidas: o kit 1 sozinho tem resto vazio) vêm da chave sem
    as tags; os dois são None sem SKU."""

    kit: int | None
    motivo: str | None = None
    primeira: str | None = None
    resto: tuple[str, ...] | None = None


def kit_do_sku(sku: str | None, codigos: Collection[str], tags: Sequence[str]) -> KitLido:
    """O kit do SKU na linha de `codigos` (a 1ª peça possível, já sem tag).

    "dg101.pi" → 1; "dg101.pi+a001.pi" → 1; "DG101.PI + A020.PI+a003+a019" → 8;
    "dg101.pi+a003+a003", "dg101.pi+", "dg102.pi+a001", "dg101.xx+a003" (tag fora da lista) →
    None, "Acessórios não reconhecidos"."""
    texto = norm_sku(sku)
    if not texto:
        return KitLido(None, MOTIVO_ACESSORIOS)
    pecas = sku_base(texto, tags).split("+")
    primeira, resto = pecas[0], tuple(sorted(pecas[1:]))
    if not all(pecas) or primeira not in codigos:
        return KitLido(None, MOTIVO_ACESSORIOS, primeira, resto)
    kit = _KIT_POR_RESTO.get(resto) if resto else 1
    return KitLido(kit, None if kit else MOTIVO_ACESSORIOS, primeira, resto)


@dataclass(frozen=True, slots=True)
class RegraDaLinha:
    """O que decide se um SKU é da linha (a régua do resolvedor no Celular) e o kit dele."""

    codigos: frozenset[str]
    tags: tuple[str, ...]
    full: frozenset[str]
    base: frozenset[str]
    outras: frozenset[str]

    @classmethod
    def de(
        cls, sku_da_linha: str | None, tags: Sequence[str], skus_outras_linhas: Iterable[str] = ()
    ) -> RegraDaLinha:
        """`skus_outras_linhas` = `LinhasDoDepartamento.outras('celular', linha)`, como no
        `montar_celulas` (o anúncio que outra linha tem pelo SKU inteiro é dela)."""
        variantes = variants_of(sku_da_linha)
        full = frozenset(v.lower() for v in variantes)
        return cls(
            codigos=frozenset(sku_base(norm_sku(v), tags) for v in variantes) - {""},
            tags=tuple(tags),
            full=full,
            base=frozenset(v.split(".", 1)[0].lower() for v in variantes),
            outras=frozenset(s.lower() for s in skus_outras_linhas) - full,
        )

    def casa(self, sku: str | None) -> bool:
        return sku_casa_no_departamento(
            sku or "",
            dept=DEPARTAMENTO_CELULAR,
            sku_full_set=self.full,  # type: ignore[arg-type]
            sku_base_set=self.base,  # type: ignore[arg-type]
            skus_outras_linhas=self.outras,
        )

    def kit(self, sku: str | None) -> KitLido:
        return kit_do_sku(sku, self.codigos, self.tags)


# ------------------------------------------------------------ variações do anúncio


def chave(plataforma: IntegrationPlatform, external_id: Any, variation_id: Any) -> Chave:
    """(anúncio, variação) como o Vincular grava; variação '' = nenhuma. Na Shopee, sem modelo é
    "0" e o legado "item_model" vira (item, model)."""
    ext, var = normalizar_chave(
        plataforma,
        None if external_id is None else str(external_id),
        None if variation_id is None else str(variation_id),
    )
    return ext, var or ""


@dataclass(frozen=True, slots=True)
class VinculoDoAnuncio:
    """Um vínculo do anúncio, de qualquer produto (o morto e o repetido também)."""

    chave: Chave
    # products.sku (external_sku só no vínculo sem product_id).
    sku: str | None
    external_sku: str | None = None
    morto: bool = False


@dataclass(frozen=True, slots=True)
class VariacaoDaLoja:
    """Uma linha de `listing_variations` do anúncio (não sumida da loja)."""

    chave: Chave
    sku_loja: str | None
    variacao_nome: str | None = None


@dataclass(slots=True)
class Variacao:
    chave: Chave
    kit: int | None
    # Por que o kit é null (a variação sem vínculo tem sempre "Vínculo em dúvida").
    motivo: str | None
    com_vinculo: bool
    morta: bool
    # listing_variations; senão o SKU; senão None.
    nome: str | None
    restos: frozenset[tuple[str, ...]] = field(default_factory=frozenset)
    # Depois de `analisar_anuncio`: o preço (None = o da célula) e o motivo de não enviar.
    preco: int | None = None
    sem_projecao: str | None = None


def _restos(regra: RegraDaLinha, lidos: Iterable[KitLido], skus_loja: Iterable[str]) -> frozenset:
    restos = {lido.resto for lido in lidos if lido.resto is not None}
    for sku in skus_loja:
        if sku and sku != SKU_CURINGA:
            resto = regra.kit(sku).resto
            if resto is not None:
                restos.add(resto)
    return frozenset(restos)


def _loja_de_outra_linha_ou_kit(sku_loja: str, kit: int, regra: RegraDaLinha) -> bool:
    if sku_loja == SKU_CURINGA:
        return True
    lido = regra.kit(sku_loja)
    return lido.primeira not in regra.codigos or lido.kit != kit


def _ordem_da_chave(ch: Chave) -> tuple:
    """A variação em ordem de número (os ids da Shopee e do TikTok são números)."""
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in ch)


def _nome(*opcoes: str | None) -> str | None:
    return next((t.strip() for t in opcoes if t and t.strip()), None)


def _com_vinculo(
    ch: Chave,
    vinculos: Sequence[VinculoDoAnuncio],
    loja: VariacaoDaLoja | None,
    regra: RegraDaLinha,
) -> Variacao:
    lidos = [regra.kit(v.sku) for v in vinculos]
    # SKU da loja: a coluna de listing_variations; sem a linha dela, o external_sku.
    if loja is not None:
        skus_loja = [norm_sku(loja.sku_loja)]
    else:
        skus_loja = [norm_sku(v.external_sku) for v in vinculos]
    skus_loja = [s for s in skus_loja if s]
    kits = {lido.kit for lido in lidos}
    if ch[1] in _SEM_VARIACAO or len(kits) > 1:
        kit, motivo = None, MOTIVO_DUVIDA
    elif lidos[0].kit is None:
        kit, motivo = None, lidos[0].motivo
    elif any(_loja_de_outra_linha_ou_kit(s, lidos[0].kit, regra) for s in skus_loja):
        kit, motivo = None, MOTIVO_DUVIDA
    else:
        kit, motivo = lidos[0].kit, None
    return Variacao(
        chave=ch,
        kit=kit,
        motivo=motivo,
        com_vinculo=True,
        morta=all(v.morto for v in vinculos),
        nome=_nome(loja.variacao_nome if loja else None, *(v.sku for v in vinculos)),
        restos=_restos(regra, lidos, skus_loja),
    )


def variacoes_do_anuncio(
    vinculos: Iterable[VinculoDoAnuncio],
    da_loja: Iterable[VariacaoDaLoja],
    regra: RegraDaLinha,
) -> list[Variacao]:
    """As variações do anúncio que contam para a linha: as dos vínculos que casam com ela (todos
    os vínculos do anúncio vêm, de qualquer produto: o que não casa fica de fora) e as da loja sem
    vínculo NENHUM cujo SKU da loja casa (essas com "Vínculo em dúvida")."""
    todos = list(vinculos)
    com_vinculo = {v.chave for v in todos}
    loja: dict[Chave, VariacaoDaLoja] = {}
    for lv in da_loja:
        loja.setdefault(lv.chave, lv)
    da_linha: dict[Chave, list[VinculoDoAnuncio]] = {}
    for v in todos:
        if regra.casa(v.sku):
            da_linha.setdefault(v.chave, []).append(v)
    saida = [_com_vinculo(ch, vs, loja.get(ch), regra) for ch, vs in da_linha.items()]
    for ch, lv in sorted(loja.items(), key=lambda par: _ordem_da_chave(par[0])):
        sku = norm_sku(lv.sku_loja)
        if ch in com_vinculo or not regra.casa(sku):
            continue
        lido = regra.kit(sku)
        saida.append(
            Variacao(
                chave=ch,
                kit=lido.kit,
                motivo=MOTIVO_DUVIDA,
                com_vinculo=False,
                morta=False,
                nome=_nome(lv.variacao_nome, lv.sku_loja),
                restos=_restos(regra, [lido], ()),
            )
        )
    return saida


def situacao_do_anuncio(variacoes: Sequence[Variacao]) -> str:
    """MISTO: 2 ou mais kits (null não conta; morto conta). TRAVA: não misto, 2 ou mais
    variações, alguma não morta com kit null e restos de SKU diferentes. Senão COMUM."""
    if len({v.kit for v in variacoes if v.kit is not None}) >= 2:
        return MISTO
    if (
        len(variacoes) >= 2
        and any(v.kit is None and not v.morta for v in variacoes)
        and len(frozenset().union(*(v.restos for v in variacoes))) >= 2
    ):
        return TRAVA
    return COMUM


# ------------------------------------------------------------ preço projetado


@dataclass(frozen=True, slots=True)
class PrecoDoKit:
    """O que a variação de um kit recebe no anúncio misto: `preco` None e `motivo` None = o
    preço da célula; com `motivo`, nada."""

    preco: int | None = None
    motivo: str | None = None


_SEM_PROJECAO = PrecoDoKit(None, MOTIVO_SEM_PROJECAO)


def copia_da_conta(conta: Any, kit: int) -> SimpleNamespace:
    """A conta com outro `kit_number`, numa CÓPIA: mudar `account.kit_number` no objeto do banco
    mandaria um UPDATE no próximo flush. O `calculate` lê só estes campos no canal de kit."""
    return SimpleNamespace(
        canal=CANAL_KIT,
        kit_number=kit,
        commission=conta.commission,
        **{campo: getattr(conta, campo, None) for campo in CAMPOS_MARGEM_FRETE},
    )


def kits_fora_do_mapa(
    cadastros: Iterable[tuple[str | None, str | None]], tags: Sequence[str]
) -> frozenset[int]:
    """D3: os kits cuja composição "Kit N" do Celular (Cadastros › Composição; (nome, estrutura))
    tem outras peças que as do `MAPA_KITS`. "KIT 08" = "Kit 8"; a estrutura comparada
    normalizada (`normalizar_estrutura`, sem as tags), em qualquer ordem e com as repetidas. Sem
    cadastro do kit, vale o mapa; com mais de um, basta um diferente."""
    fora: set[int] = set()
    for nome, estrutura in cadastros:
        achado = _NOME_DO_KIT.fullmatch(" ".join(str(nome or "").lower().split()))
        if achado is None:
            continue
        kit = int(achado.group(1))
        if kit not in MAPA_KITS:
            continue
        normalizada = normalizar_estrutura(estrutura, tags)
        pecas = tuple(sorted(normalizada.split("+")[1:])) if normalizada else ()
        if pecas != tuple(sorted(MAPA_KITS[kit])):
            fora.add(kit)
    return frozenset(fora)


def preco_do_kit(
    conta: Any,
    linha: Any,
    ajuste: Any,
    tipo: int | None,
    kit: int,
    *,
    fora_do_mapa: Collection[int] = (),
) -> PrecoDoKit:
    """O preço da variação do `kit` num anúncio misto desta célula (conta × linha), com os custos
    de agora. Kit da conta: o da célula (None), salvo os motivos de qualquer kit. "Sem preço
    projetado":
      - qualquer kit: cost_kit dele vazio ou ≤ 0 (o calculate usaria o do kit 1) ou a composição
        "Kit N" do Celular com outras peças (`kits_fora_do_mapa`);
      - outro kit: o custo do kit 2 a 8 (dele ou da conta) vazio ou ≤ cost_kit1; a célula sem
        preço ou não calculada (override, travada, desligada, sem dados; o has_override e o
        cell_status sozinhos não contam); a cópia com o kit da conta não dá o preço da célula; o
        projetado vazio, igual ao da célula, menos da metade ou mais do dobro dele."""
    conta_kit = int(conta.kit_number or 1)
    if _kit_value(linha, kit) is None or kit in fora_do_mapa:
        return _SEM_PROJECAO
    if kit == conta_kit:
        return PrecoDoKit()
    custo1 = _kit_value(linha, 1)
    if tipo is None or custo1 is None:
        return _SEM_PROJECAO
    for k in (kit, conta_kit):
        custo = _kit_value(linha, k)
        if k != 1 and (custo is None or custo <= custo1):
            return _SEM_PROJECAO
    celula = calculate(conta, linha, ajuste, tipo)
    if celula.price is None or celula.source != FONTE_CALCULADA:
        return _SEM_PROJECAO
    if calculate(copia_da_conta(conta, conta_kit), linha, ajuste, tipo).price != celula.price:
        return _SEM_PROJECAO
    projetado = calculate(copia_da_conta(conta, kit), linha, ajuste, tipo)
    preco = projetado.price
    if (
        preco is None
        or projetado.source != FONTE_CALCULADA
        or preco == celula.price
        or preco * 2 < celula.price
        or preco > celula.price * 2
    ):
        return _SEM_PROJECAO
    return PrecoDoKit(int(preco))


# ------------------------------------------------------------ o anúncio inteiro


@dataclass(slots=True)
class Anuncio:
    external_id: str
    situacao: str
    variacoes: list[Variacao]
    _por_chave: dict[Chave, Variacao] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._por_chave = {v.chave: v for v in self.variacoes}

    def variacao(self, ch: Chave) -> Variacao | None:
        return self._por_chave.get(ch)


def _preco_da_variacao(
    situacao: str, v: Variacao, conta_kit: int, precos: Callable[[int], PrecoDoKit]
) -> PrecoDoKit:
    if situacao == COMUM:
        return PrecoDoKit()
    if not v.com_vinculo:
        return PrecoDoKit(None, MOTIVO_DUVIDA)
    if v.kit is None:
        return PrecoDoKit(None, v.motivo)
    if situacao == TRAVA:
        return PrecoDoKit() if v.kit == conta_kit else _SEM_PROJECAO
    return precos(v.kit)


def analisar_anuncio(
    external_id: str,
    vinculos: Iterable[VinculoDoAnuncio],
    da_loja: Iterable[VariacaoDaLoja],
    regra: RegraDaLinha,
    *,
    conta_kit: int,
    precos: Callable[[int], PrecoDoKit],
) -> Anuncio:
    """Comum, misto ou trava, com o preço e o motivo de cada variação. `precos(kit)` =
    `preco_do_kit` da célula (só é chamado no misto)."""
    variacoes = variacoes_do_anuncio(vinculos, da_loja, regra)
    situacao = situacao_do_anuncio(variacoes)
    for v in variacoes:
        p = _preco_da_variacao(situacao, v, conta_kit, precos)
        v.preco, v.sem_projecao = p.preco, p.motivo
    return Anuncio(external_id, situacao, variacoes)


# ------------------------------------------------------------ a leitura da conferência


@dataclass(slots=True)
class Acrescimo:
    """O que a célula com anúncio misto ou trava ganha na resposta: os itens (cópias) com
    `preco_esperado`, `sem_projecao`, `variacao_nome` (e `kit`, só o administrador, no misto) e
    as variações desses anúncios que existem na loja sem vínculo e não estão nos itens (cada
    variação sai uma vez só)."""

    anuncios: list[dict[str, Any]]
    variacoes_sem_vinculo: list[dict[str, Any]]


@dataclass(slots=True)
class _Alvo:
    indice: int
    conta: PricingAccount
    plataforma: IntegrationPlatform
    itens: list[Any]
    # anúncios (normalizados) dos itens, na ordem em que aparecem
    anuncios: list[str]


@dataclass(slots=True)
class _Lido:
    leaves_by_id: dict[UUID, tuple[str, int]]
    linhas: dict[UUID, PricingProduct]
    outras: LinhasDoDepartamento
    ajustes: dict[tuple[UUID, UUID], PricingOverride]
    tags: list[str]
    fora_do_mapa: frozenset[int]
    vinculos: dict[tuple[UUID, str], list[VinculoDoAnuncio]]
    da_loja: dict[tuple[UUID, str], list[VariacaoDaLoja]]


def _uuids(valores: Iterable[UUID]) -> Any:
    tipo = ARRAY(PG_UUID(as_uuid=True))
    return any_(cast(literal(sorted(set(valores)), type_=tipo), tipo))


def _textos(valores: Iterable[str]) -> Any:
    tipo = ARRAY(Text)
    return any_(cast(literal(sorted(set(valores)), type_=tipo), tipo))


def _item_com_anuncio(item: Any) -> bool:
    return isinstance(item, dict) and bool(str(item.get("anuncio") or "").strip())


async def acrescimos_da_conferencia(
    session: AsyncSession,
    department: str | None,
    celulas: Sequence[tuple[UUID, UUID, Sequence[Any] | None]],
    *,
    admin: bool,
) -> list[Acrescimo | None]:
    """Para cada célula (conta, linha, itens gravados da conferência), o `Acrescimo` quando ela
    tem algum anúncio misto ou trava; None = a célula como hoje. Custos de agora, nada gravado.

    Fora do Celular, ou sem item com anúncio: nenhuma consulta. Senão, 2 consultas (segmentos e
    contas) quando nenhuma célula é Shopee/TikTok de kit 1 a 8 do Celular, e 8 com alguma —
    seja 1 célula ou 50. Tudo num savepoint: erro (ou a lista de tags de envio vazia) → todas
    como hoje, com o registro no log."""
    nada: list[Acrescimo | None] = [None] * len(celulas)
    if (department or "").strip().lower() != DEPARTAMENTO_CELULAR:
        return nada
    if not any(_item_com_anuncio(i) for _c, _l, itens in celulas for i in itens or ()):
        return nada
    try:
        async with session.begin_nested():
            alvos, lido = await _ler(session, celulas)
        if lido is None:
            return nada
        saida = list(nada)
        for alvo in alvos:
            saida[alvo.indice] = _acrescimo(alvo, celulas[alvo.indice][1], lido, admin=admin)
        return saida
    except Exception as e:  # noqa: BLE001 — sem o acréscimo, a rota responde como hoje
        logger.warning("preco_variacao_falhou", erro=f"{type(e).__name__}: {e}"[:300])
        return nada


async def _ler(
    session: AsyncSession, celulas: Sequence[tuple[UUID, UUID, Sequence[Any] | None]]
) -> tuple[list[_Alvo], _Lido | None]:
    # Os mesmos índices do /grid (import tardio, como o `montar_celulas`).
    from app.routers.pricing import _segment_index

    _roots, leaves_by_id, root_id_by_slug = await _segment_index(session)
    raiz = root_id_by_slug.get(DEPARTAMENTO_CELULAR)
    if raiz is None:
        return [], None
    contas = {
        conta.id: (conta, plataforma)
        for conta, plataforma in (
            await session.execute(
                select(PricingAccount, Integration.platform)
                .outerjoin(Integration, Integration.id == PricingAccount.integration_id)
                .where(PricingAccount.id == _uuids(c for c, _l, _i in celulas))
            )
        ).all()
    }
    alvos: list[_Alvo] = []
    for indice, (conta_id, _linha_id, itens) in enumerate(celulas):
        conta, plataforma = contas.get(conta_id, (None, None))
        if (
            conta is None
            or plataforma not in PLATAFORMAS
            or conta.segment_id != raiz
            or (conta.canal or CANAL_KIT) != CANAL_KIT
            or int(conta.kit_number or 0) not in MAPA_KITS
        ):
            continue
        lista = list(itens or [])
        anuncios = list(
            dict.fromkeys(
                chave(plataforma, i.get("anuncio"), i.get("variacao"))[0]
                for i in lista
                if _item_com_anuncio(i)
            )
        )
        if anuncios:
            alvos.append(_Alvo(indice, conta, plataforma, lista, anuncios))
    if not alvos:
        return [], None

    folhas = [sid for sid, (slug, _tipo) in leaves_by_id.items() if slug == DEPARTAMENTO_CELULAR]
    produtos = (
        (
            await session.execute(
                select(PricingProduct).where(PricingProduct.segment_id == _uuids([raiz, *folhas]))
            )
        )
        .scalars()
        .all()
    )
    linhas_ids = {celulas[a.indice][1] for a in alvos}
    ajustes = {
        (o.pricing_account_id, o.pricing_product_id): o
        for o in (
            await session.execute(
                select(PricingOverride).where(
                    PricingOverride.pricing_account_id == _uuids(a.conta.id for a in alvos),
                    PricingOverride.pricing_product_id == _uuids(linhas_ids),
                )
            )
        )
        .scalars()
        .all()
    }
    tags = await tags_de_envio(session)
    if not tags:
        # Sem a lista "Tag de envio" o kit de nenhum SKU sai certo (dg101.pi ≠ dg101).
        logger.warning("preco_variacao_sem_tags")
        return [], None
    cadastros = (
        await session.execute(
            select(ProdutoCadastro.nome, ProdutoCadastro.estrutura)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .join(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(CentroCusto.segment_id == raiz, ProdutoCadastroTipo.chave == CHAVE_COMPOSICAO)
        )
    ).all()

    integracoes = {a.conta.integration_id: a.plataforma for a in alvos}
    exts = {ext for a in alvos for ext in a.anuncios}
    vinculos: dict[tuple[UUID, str], list[VinculoDoAnuncio]] = {}
    for integ, ext, var, product_id, external_sku, morto_desde, sku in (
        await session.execute(
            select(
                ProductLink.integration_id,
                ProductLink.external_id,
                ProductLink.variation_id,
                ProductLink.product_id,
                ProductLink.external_sku,
                ProductLink.morto_desde,
                Product.sku,
            )
            .outerjoin(Product, Product.id == ProductLink.product_id)
            .where(
                ProductLink.integration_id == _uuids(integracoes),
                # O legado "item_model" da Shopee também (a chave o separa).
                or_(
                    ProductLink.external_id == _textos(exts),
                    func.split_part(ProductLink.external_id, "_", 1) == _textos(exts),
                ),
            )
            # Ordem fixa: o 1º vínculo da variação dá o nome quando a loja não dá.
            .order_by(ProductLink.created_at, ProductLink.id)
        )
    ).all():
        ch = chave(integracoes[integ], ext, var)
        vinculos.setdefault((integ, ch[0]), []).append(
            VinculoDoAnuncio(
                chave=ch,
                sku=sku if product_id is not None else external_sku,
                external_sku=external_sku,
                morto=morto_desde is not None,
            )
        )
    da_loja: dict[tuple[UUID, str], list[VariacaoDaLoja]] = {}
    for integ, ext, var, sku_loja, nome in (
        await session.execute(
            select(
                ListingVariation.integration_id,
                ListingVariation.external_id,
                ListingVariation.variation_id,
                ListingVariation.sku_loja,
                ListingVariation.variacao_nome,
            ).where(
                ListingVariation.integration_id == _uuids(integracoes),
                ListingVariation.external_id == _textos(exts),
                ListingVariation.sumiu_em.is_(None),
                ListingVariation.variacoes_nao_lidas.is_(False),
            )
        )
    ).all():
        ch = chave(integracoes[integ], ext, var)
        da_loja.setdefault((integ, ch[0]), []).append(VariacaoDaLoja(ch, sku_loja, nome))

    return alvos, _Lido(
        leaves_by_id=leaves_by_id,
        linhas={p.id: p for p in produtos},
        outras=LinhasDoDepartamento.de((p.id, DEPARTAMENTO_CELULAR, p.sku) for p in produtos),
        ajustes=ajustes,
        tags=tags,
        fora_do_mapa=kits_fora_do_mapa(cadastros, tags),
        vinculos=vinculos,
        da_loja=da_loja,
    )


def _acrescimo(alvo: _Alvo, linha_id: UUID, lido: _Lido, *, admin: bool) -> Acrescimo | None:
    linha = lido.linhas.get(linha_id)
    par = lido.leaves_by_id.get(linha.segment_id) if linha is not None else None
    if linha is None or par is None or par[0] != DEPARTAMENTO_CELULAR:
        return None
    conta = alvo.conta
    conta_kit = int(conta.kit_number)
    regra = RegraDaLinha.de(
        linha.sku, lido.tags, lido.outras.outras(DEPARTAMENTO_CELULAR, linha.id)
    )
    ajuste = lido.ajustes.get((conta.id, linha.id))
    feitos: dict[int, PrecoDoKit] = {}

    def precos(kit: int) -> PrecoDoKit:
        if kit not in feitos:
            feitos[kit] = preco_do_kit(
                conta, linha, ajuste, par[1], kit, fora_do_mapa=lido.fora_do_mapa
            )
        return feitos[kit]

    integ = conta.integration_id
    analises = {
        ext: analisar_anuncio(
            ext,
            lido.vinculos.get((integ, ext), ()),
            lido.da_loja.get((integ, ext), ()),
            regra,
            conta_kit=conta_kit,
            precos=precos,
        )
        for ext in alvo.anuncios
    }
    if all(a.situacao == COMUM for a in analises.values()):
        return None

    def _campos(item: dict[str, Any]) -> dict[str, Any]:
        ch = chave(alvo.plataforma, item.get("anuncio"), item.get("variacao"))
        anuncio = analises.get(ch[0])
        v = anuncio.variacao(ch) if anuncio is not None else None
        if anuncio is None or anuncio.situacao == COMUM:
            return {"preco_esperado": None, "sem_projecao": None, "variacao_nome": _nome_de(v)}
        campos: dict[str, Any] = {
            "preco_esperado": v.preco if v else None,
            # O item da última conferência cuja variação não é mais desta linha.
            "sem_projecao": v.sem_projecao if v else MOTIVO_DUVIDA,
            "variacao_nome": _nome_de(v),
        }
        if admin and anuncio.situacao == MISTO:
            campos["kit"] = v.kit if v else None
        return campos

    itens = [{**i, **_campos(i)} if _item_com_anuncio(i) else i for i in alvo.itens]
    # M-331 (03/12/2026): o item gravado cujo vínculo foi desfeito depois da conferência já sai
    # em `anuncios` ("Vínculo em dúvida", sem preço) até a próxima — não sai de novo aqui.
    nos_itens = {
        chave(alvo.plataforma, i.get("anuncio"), i.get("variacao"))
        for i in alvo.itens
        if _item_com_anuncio(i)
    }
    sem_vinculo = []
    for anuncio in analises.values():
        if anuncio.situacao == COMUM:
            continue
        for v in anuncio.variacoes:
            if v.com_vinculo or v.chave in nos_itens:
                continue
            item: dict[str, Any] = {
                "anuncio": v.chave[0],
                "variacao": v.chave[1] or None,
                "preco": None,
                "preco_promocional": None,
                "ativo": None,
                "motivo": None,
                "preco_esperado": None,
                "sem_projecao": v.sem_projecao,
                "variacao_nome": v.nome,
            }
            if admin and anuncio.situacao == MISTO:
                item["kit"] = v.kit
            sem_vinculo.append(item)
    return Acrescimo(itens, sem_vinculo)


def _nome_de(v: Variacao | None) -> str | None:
    return v.nome if v is not None else None
