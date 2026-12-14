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

M-333 (03/12/2026) — o envio por variação: `plano_do_envio` recebe a conta, a linha, o ajuste e o
tipo que o envio (`push.push_one`) já usa e os vínculos que o resolvedor deu à célula, e diz o
preço de cada vínculo (`PlanoDoEnvio`): anúncio comum, o da célula; misto ou trava, com motivo
nada, com `preco_esperado` esse, sem os dois o da célula só se o kit é o da conta. Antes de gravar,
o envio lê na loja o SKU (e o nome) de cada variação e devolve aqui (`PlanoDoEnvio.conferir_na
_loja`): vazio, não lido ou de outra linha/kit = "Vínculo em dúvida". Erro ou lista de tags vazia:
nada vai ("Preço não calculado"). No TikTok, o anúncio comum desta linha que é misto ou trava para
OUTRA linha do Celular também é marcado (a promoção no anúncio inteiro gravaria por cima dele).

M-334 (03/12/2026), por cima da M-333: variações com o mesmo SKU são do mesmo kit (regra normal,
não é dúvida); "dois vínculos de kits diferentes" é só na MESMA variação. No misto e na trava, o
vínculo com SKU sem "+" numa variação cujo nome tem "+" ou "acess" (sem caixa) fica "Vínculo em
dúvida" (`duvida_pelo_nome`): o nome de listing_variations; vazio, o que o envio lê na loja; sem
os dois, o SKU.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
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
    PricingPlatform,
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
from app.services.pricing.linha_sucata import linhas_sucata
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
# M-333 (03/12/2026): erro no módulo ou lista de tags vazia — nada vai na célula.
MOTIVO_NAO_CALCULADO = "Preço não calculado"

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
# M-333: as mesmas, na plataforma da conta (a do envio sabe antes de ler a integração).
_PLATAFORMAS_DA_CONTA = frozenset({PricingPlatform.SHOPEE, PricingPlatform.TIKTOK})

# M-334: o nome da variação que diz "com acessório" (sem caixa).
_NOME_COM_ACESSORIO = ("+", "acess")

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
    # M-334 (03/12/2026): o nome SÓ de listing_variations (o `nome` cai no SKU) e se algum SKU
    # de vínculo da variação não tem "+" — a regra do nome (`duvida_pelo_nome`).
    nome_loja: str | None = None
    sku_sem_mais: bool = False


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
        nome_loja=_nome(loja.variacao_nome if loja else None),
        sku_sem_mais=any((sku := norm_sku(v.sku)) and "+" not in sku for v in vinculos),
    )


def duvida_pelo_nome(v: Variacao, nome: str | None) -> bool:
    """M-334 (03/12/2026): o vínculo com SKU sem "+" numa variação cujo nome tem "+" ou "acess"
    (sem caixa) — "Preto + Acessorios" ligada ao dg101.pi — é "Vínculo em dúvida". `nome`: o de
    listing_variations; vazio, o lido na loja pelo envio; sem os dois, vale o SKU (que, sem "+",
    não segura nada)."""
    if not v.com_vinculo or not v.sku_sem_mais:
        return False
    texto = (_nome(nome) or "").casefold()
    return any(marca in texto for marca in _NOME_COM_ACESSORIO)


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
    `preco_do_kit` da célula (só é chamado no misto). M-334: no misto e na trava, a regra do nome
    com o nome de listing_variations (`duvida_pelo_nome`; o envio aplica de novo com o nome lido
    na loja quando este é vazio) — depois da situação, que não muda por ela."""
    variacoes = variacoes_do_anuncio(vinculos, da_loja, regra)
    situacao = situacao_do_anuncio(variacoes)
    for v in variacoes:
        p = _preco_da_variacao(situacao, v, conta_kit, precos)
        v.preco, v.sem_projecao = p.preco, p.motivo
        if situacao != COMUM and v.sem_projecao is None and duvida_pelo_nome(v, v.nome_loja):
            v.preco, v.sem_projecao = None, MOTIVO_DUVIDA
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
            # M-864: a linha SUCATA não tem preço projetado (o item gravado é de antes de ela
            # virar SUCATA e sai na próxima conferência).
            das_celulas = {celulas[a.indice][1] for a in alvos}
            sucatas = await linhas_sucata(
                session, [p for i, p in lido.linhas.items() if i in das_celulas]
            )
        saida = list(nada)
        for alvo in alvos:
            linha_id = celulas[alvo.indice][1]
            if linha_id not in sucatas:
                saida[alvo.indice] = _acrescimo(alvo, linha_id, lido, admin=admin)
        return saida
    except SemTagsDeEnvio:
        # O `_ler` já registrou "preco_variacao_sem_tags".
        return nada
    except Exception as e:  # noqa: BLE001 — sem o acréscimo, a rota responde como hoje
        logger.warning("preco_variacao_falhou", erro=f"{type(e).__name__}: {e}"[:300])
        return nada


class SemTagsDeEnvio(Exception):  # noqa: N818 — o nome diz o caso, como o log
    """A lista "Tag de envio" está vazia: o kit de nenhum SKU sai certo (dg101.pi ≠ dg101). M-333:
    separa este caso do "não se aplica" — a leitura responde como hoje; o envio não manda nada."""


async def _ler(
    session: AsyncSession, celulas: Sequence[tuple[UUID, UUID, Sequence[Any] | None]]
) -> tuple[list[_Alvo], _Lido | None]:
    """(alvos, o que foi lido). Nenhum alvo (`[], None`) = não se aplica: fora do Celular, outra
    plataforma, outro canal ou kit. A lista de tags vazia levanta `SemTagsDeEnvio`."""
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
        if conta is None or plataforma not in PLATAFORMAS or conta.segment_id != raiz:
            continue
        if (conta.canal or CANAL_KIT) != CANAL_KIT or int(conta.kit_number or 0) not in MAPA_KITS:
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
    # M-526 item 5: só as linhas ATIVAS — a inativa (ficou sem produto do cadastro) não casa com
    # anúncio: a célula dela não manda preço por variação nem tira a variação de outra linha (o
    # "mais específico vence" de `outras`).
    produtos = (
        (
            await session.execute(
                select(PricingProduct).where(
                    PricingProduct.segment_id == _uuids([raiz, *folhas]),
                    PricingProduct.is_active.is_(True),
                )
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
        raise SemTagsDeEnvio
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


def _linha_do_celular(lido: _Lido, linha_id: UUID) -> tuple[PricingProduct, int] | None:
    """A linha (e o tipo dela) quando é do Celular; senão None (não se aplica)."""
    linha = lido.linhas.get(linha_id)
    par = lido.leaves_by_id.get(linha.segment_id) if linha is not None else None
    if linha is None or par is None or par[0] != DEPARTAMENTO_CELULAR:
        return None
    return linha, par[1]


def _regra_de(lido: _Lido, linha: PricingProduct) -> RegraDaLinha:
    return RegraDaLinha.de(linha.sku, lido.tags, lido.outras.outras(DEPARTAMENTO_CELULAR, linha.id))


def _analises(
    alvo: _Alvo, linha: PricingProduct, lido: _Lido, *, ajuste: Any, tipo: int | None
) -> tuple[RegraDaLinha, dict[str, Anuncio]]:
    """A regra da linha e a análise de cada anúncio do alvo, com o ajuste e o tipo dados (a
    leitura: os do /grid; o envio, M-333: os que o push usa no `calculate`)."""
    conta = alvo.conta
    conta_kit = int(conta.kit_number)
    regra = _regra_de(lido, linha)
    feitos: dict[int, PrecoDoKit] = {}

    def precos(kit: int) -> PrecoDoKit:
        if kit not in feitos:
            feitos[kit] = preco_do_kit(
                conta, linha, ajuste, tipo, kit, fora_do_mapa=lido.fora_do_mapa
            )
        return feitos[kit]

    integ = conta.integration_id
    return regra, {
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


def _acrescimo(alvo: _Alvo, linha_id: UUID, lido: _Lido, *, admin: bool) -> Acrescimo | None:
    achada = _linha_do_celular(lido, linha_id)
    if achada is None:
        return None
    linha, tipo = achada
    _regra, analises = _analises(
        alvo, linha, lido, ajuste=lido.ajustes.get((alvo.conta.id, linha.id)), tipo=tipo
    )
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


# ------------------------------------------------------------ o envio (M-333)


def conta_candidata(conta: Any, departamento: str | None) -> bool:
    """M-333 (03/12/2026): a conta pode ter envio por variação? Celular (`departamento` = a raiz
    do segmento da própria conta), canal de kit, kit 1 a 8 e Shopee ou TikTok na conta — o envio
    pergunta ANTES de ler a integração (a idempotência dessas vai para depois do módulo). Quem
    decide de vez é o `plano_do_envio` (integração).

    Revisão M-333 (03/12/2026): o Celular entra AQUI — o `kit_number` tem padrão 1, e sem ele
    toda conta Shopee/TikTok de kit da Mala ou do Eletro virava candidata e a chave dela saía do
    lugar de sempre (fora do item 1, idêntica a hoje)."""
    return (
        (departamento or "").strip().lower() == DEPARTAMENTO_CELULAR
        and (conta.canal or CANAL_KIT) == CANAL_KIT
        and int(conta.kit_number or 0) in MAPA_KITS
        and conta.platform in _PLATAFORMAS_DA_CONTA
    )


def _vai(preco: Any) -> bool:
    return preco is not None and preco > 0


@dataclass(slots=True)
class PlanoDoEnvio:
    """M-333 (03/12/2026): o preço de cada vínculo da célula (chave = `ProductLink.id`).

    `precos`: o da célula (anúncio comum; no misto/trava, a variação do kit da conta sem preço
    projetado) ou o projetado (inteiro > 0); None = não vai, com o motivo em `motivos`.
    `esperados`: só os vínculos de anúncio misto ou trava → o `preco_esperado` (None = o da
    célula). `alvos`: os preços de antes da leitura da loja (entram na chave de idempotência).
    `tiktok`: os anúncios do TikTok cujo nível da promoção o envio lê antes de gravar (misto ou
    trava desta linha; comum desta e misto ou trava de outra linha do Celular). `erro`: o módulo
    falhou ou a lista de tags está vazia — nada vai ("Preço não calculado")."""

    precos: dict[UUID, Any]
    motivos: dict[UUID, str]
    esperados: dict[UUID, int | None] = field(default_factory=dict)
    alvos: dict[UUID, Any] = field(default_factory=dict)
    tiktok: set[str] = field(default_factory=set)
    regra: RegraDaLinha | None = None
    variacoes_dos_links: dict[UUID, Variacao] = field(default_factory=dict)
    anuncio_dos_links: dict[UUID, str] = field(default_factory=dict)
    erro: bool = False

    @classmethod
    def nao_calculado(cls, links: Iterable[Any]) -> PlanoDoEnvio:
        ids = [lk.id for lk in links]
        return cls(
            precos=dict.fromkeys(ids),
            motivos=dict.fromkeys(ids, MOTIVO_NAO_CALCULADO),
            erro=True,
        )

    def por_variacao(self, link_id: UUID) -> bool:
        """O vínculo é de anúncio misto ou trava (ganha preco_esperado/preco_enviado)."""
        return link_id in self.esperados

    def vai(self, link_id: UUID) -> bool:
        return _vai(self.precos.get(link_id))

    def algum_vai(self) -> bool:
        return any(_vai(p) for p in self.precos.values())

    def segurar(self, link_id: UUID, motivo: str) -> None:
        """O vínculo não vai (o primeiro motivo fica)."""
        if self.vai(link_id):
            self.precos[link_id] = None
            self.motivos[link_id] = motivo

    def segurar_anuncio(self, anuncio: str, motivo: str) -> None:
        for link_id, ext in self.anuncio_dos_links.items():
            if ext == anuncio:
                self.segurar(link_id, motivo)

    def envio_por_sku(self) -> set[UUID]:
        """Os vínculos cujo preço tem de ir só na variação: os de anúncio misto/trava e, no
        TikTok, os dos anúncios marcados (`tiktok`)."""
        return {
            link_id
            for link_id, ext in self.anuncio_dos_links.items()
            if self.por_variacao(link_id) or ext in self.tiktok
        }

    def a_conferir(self) -> dict[str, list[UUID]]:
        """Anúncio (normalizado) → os vínculos misto/trava que ainda vão: o SKU e o nome deles
        o envio lê na loja antes de gravar."""
        saida: dict[str, list[UUID]] = {}
        for link_id, ext in self.anuncio_dos_links.items():
            if self.por_variacao(link_id) and self.vai(link_id):
                saida.setdefault(ext, []).append(link_id)
        return saida

    def conferir_na_loja(
        self, link_id: UUID, *, lido: bool, sku_loja: str | None, nome_loja: str | None
    ) -> None:
        """O SKU (e o nome) que a loja tem AGORA na variação do vínculo misto/trava: não lido,
        vazio ou de outra linha/kit (o curinga "xx1" também) = "Vínculo em dúvida"; com o nome
        de listing_variations vazio, a regra do nome (M-334) com o nome lido."""
        v = self.variacoes_dos_links.get(link_id)
        if v is None or self.regra is None or not self.por_variacao(link_id):
            return
        sku = norm_sku(sku_loja)
        if (
            not lido
            or not sku
            or v.kit is None
            or _loja_de_outra_linha_ou_kit(sku, v.kit, self.regra)
        ):
            self.segurar(link_id, MOTIVO_DUVIDA)
        elif not v.nome_loja and duvida_pelo_nome(v, nome_loja):
            self.segurar(link_id, MOTIVO_DUVIDA)


def _preco_do_vinculo(
    v: Variacao | None, conta_kit: int, preco_celula: Any
) -> tuple[Any, str | None]:
    """Misto ou trava, por variação: com motivo nada; com preço projetado (inteiro > 0) esse;
    sem os dois o da célula, só se o kit é o da conta; senão nada. A variação que o módulo não
    achou (chave diferente da do resolvedor) é dúvida."""
    if v is None:
        return None, MOTIVO_DUVIDA
    if v.sem_projecao:
        return None, v.sem_projecao
    if v.preco is not None:
        return (v.preco, None) if v.preco > 0 else (None, MOTIVO_SEM_PROJECAO)
    if v.kit is not None and v.kit == conta_kit:
        return preco_celula, None
    return None, MOTIVO_SEM_PROJECAO


def _protegidos(
    alvo: _Alvo, linha: PricingProduct, lido: _Lido, analises: dict[str, Anuncio]
) -> set[str]:
    """TikTok: os anúncios comuns desta linha que são misto ou trava para OUTRA linha do Celular
    (a promoção no anúncio inteiro gravaria o preço desta célula por cima das variações dela)."""
    comuns = [ext for ext, a in analises.items() if a.situacao == COMUM]
    if not comuns:
        return set()
    regras = [
        _regra_de(lido, p)
        for p in lido.linhas.values()
        if p.id != linha.id and p.sku and _linha_do_celular(lido, p.id) is not None
    ]
    integ = alvo.conta.integration_id
    saida: set[str] = set()
    for ext in comuns:
        vinculos = lido.vinculos.get((integ, ext), ())
        da_loja = lido.da_loja.get((integ, ext), ())
        if any(
            situacao_do_anuncio(variacoes_do_anuncio(vinculos, da_loja, regra)) != COMUM
            for regra in regras
        ):
            saida.add(ext)
    return saida


def _plano(
    alvo: _Alvo,
    linha: PricingProduct,
    lido: _Lido,
    *,
    ajuste: Any,
    tipo: int | None,
    links: Sequence[Any],
    preco_celula: Decimal,
) -> PlanoDoEnvio | None:
    regra, analises = _analises(alvo, linha, lido, ajuste=ajuste, tipo=tipo)
    tiktok = alvo.plataforma == IntegrationPlatform.TIKTOK
    protegidos = _protegidos(alvo, linha, lido, analises) if tiktok else set()
    if not protegidos and all(a.situacao == COMUM for a in analises.values()):
        return None
    conta_kit = int(alvo.conta.kit_number)
    plano = PlanoDoEnvio(precos={}, motivos={}, regra=regra, tiktok=set(protegidos))
    for lk in links:
        ch = chave(alvo.plataforma, lk.external_id, lk.variation_id)
        plano.anuncio_dos_links[lk.id] = ch[0]
        anuncio = analises.get(ch[0])
        if anuncio is None or anuncio.situacao == COMUM:
            plano.precos[lk.id] = preco_celula
            continue
        if tiktok:
            plano.tiktok.add(ch[0])
        v = anuncio.variacao(ch)
        plano.esperados[lk.id] = v.preco if v is not None else None
        if v is not None:
            plano.variacoes_dos_links[lk.id] = v
        preco, motivo = _preco_do_vinculo(v, conta_kit, preco_celula)
        plano.precos[lk.id] = preco
        if motivo:
            plano.motivos[lk.id] = motivo
    plano.alvos = dict(plano.precos)
    return plano


async def plano_do_envio(
    session: AsyncSession,
    *,
    conta: PricingAccount,
    linha: PricingProduct,
    ajuste: Any,
    tipo: int | None,
    links: Sequence[Any],
    preco_celula: Decimal,
) -> PlanoDoEnvio | None:
    """M-333 (03/12/2026): o envio não decide — pergunta aqui o preço de cada vínculo que o
    resolvedor deu à célula, com a conta, a linha, o ajuste e o tipo que o `calculate` do envio
    usou (os mesmos do /grid). None = não se aplica (fora do Celular, outra plataforma, canal ou
    kit) ou todo anúncio comum: o envio como hoje. Erro (no banco, numa regra) ou a lista de tags
    vazia: `PlanoDoEnvio.nao_calculado` — nada vai na célula —, com o registro. Custos de agora,
    nada gravado (savepoint), as mesmas consultas da leitura."""
    if not links:
        return None
    itens = [{"anuncio": lk.external_id, "variacao": lk.variation_id} for lk in links]
    try:
        async with session.begin_nested():
            alvos, lido = await _ler(session, [(conta.id, linha.id, itens)])
        if not alvos or lido is None or _linha_do_celular(lido, linha.id) is None:
            return None
        return _plano(
            alvos[0],
            linha,
            lido,
            ajuste=ajuste,
            tipo=tipo,
            links=links,
            preco_celula=preco_celula,
        )
    except SemTagsDeEnvio:
        return PlanoDoEnvio.nao_calculado(links)
    except Exception as e:  # noqa: BLE001 — sem o módulo, nada vai (nunca o preço da célula)
        logger.warning("preco_variacao_envio_falhou", erro=f"{type(e).__name__}: {e}"[:300])
        return PlanoDoEnvio.nao_calculado(links)
