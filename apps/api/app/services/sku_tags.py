"""Fonte única da classificação SKU → tag de operador.

Tanto o Controle de Estoque (routers/estoque.py, lado SQL) quanto as
Devoluções (routers/devolutions.py, na escrita) derivam a tag a partir do
SKU aqui — assim as duas telas nunca divergem.

Vocabulário (SEM ponto à frente): ci/pi/ra/sa/sp/us/cd, fake, mala, eletro,
insumos. `insumos` ainda não tem padrão de SKU → nunca casa.

Precedência:
  -1. `_SKU_TAG_OVERRIDES` (SKU exato vence tudo — manter SKU do Bling
      mas direcionar pra outra tag)
   0. z (prefixo): z*.mala→mala / z*.eletro→eletro / z* SEM sufixo → us
                   (z* COM sufixo regional cai na regra 1). M-464: z* SEM
                   sufixo com o Centro de custo Mala ou Eletro gravado no
                   produto (a Devolução grava ao criar) → mala / eletro
   1. sufixo regional   `.ci/.pi/.ra/.sa/.sp/.us/.cd`  (z*.pi cai aqui)
   2. fake    prefixo  `fake.`
   3. mala    prefixo  `b` + dígito  (`^b[0-9]`) — mochilas `bp*` não
      casam a regex, entram via override
   4. eletro  prefixo  `u`           (`^u`)
   5. resto → None

Kits (`a+b`) são avaliados componente a componente; a primeira regra que
casar QUALQUER componente vence, seguindo a precedência acima — incluindo
a regra 0. Os dados de prod confirmam que componentes `b`/`u` sempre
aparecem no início do kit e que kits com sufixo regional terminam nesse
sufixo — por isso o clause SQL (`^b[0-9]` / `^u` / `%.{suf}`) produz
exatamente o mesmo resultado.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Sufixos regionais/usado (mapeados por `.{tag}` no fim do SKU).
SUFFIX_TAGS = ("ci", "pi", "ra", "sa", "sp", "us", "cd")
# Tags por prefixo com ponto (`fake.`).
PREFIX_TAGS = ("fake",)
# Conjunto completo de tags válidas (usado para validar input do admin).
VALID_TAGS = frozenset({*SUFFIX_TAGS, *PREFIX_TAGS, "mala", "eletro", "insumos"})

# Overrides por SKU exato. Operador quer manter o nome do Bling (sem
# renomear) mas direcionar pra outra tag. Vence sufixo, prefixo, regra
# do z — vence tudo. Lowercase pra bater com a normalização do
# classifier (`p.strip().lower()`).
_SKU_TAG_OVERRIDES: dict[str, str] = {
    # 6 itens .us que pertencem a sa
    "dg001.us": "sa",
    "dg011.us": "sa",
    "dg017.us": "sa",
    "dg023.us": "sa",
    "dg061.us": "sa",
    "zr010.us": "sa",
    # 3 malas que ficaram com sufixo .us
    "b000.us": "mala",
    "z0097.us": "mala",
    # z0207.mala.us = "Mala Losangulo M4 ... Avariada AVULSO SALVADO": o
    # sufixo .us venceria o infixo .mala e jogava a mala pro estoque de
    # usados. Override manda pra tag mala.
    "z0207.mala.us": "mala",
    # Acessórios de mala com SKU a* (sem sufixo regional) — pertencem ao
    # time da mala, mas `a*` não casa nenhuma regra de prefixo/sufixo e
    # ficava invisível pra quem tem cerca de tags (ex.: pedidos 289273 e
    # 289422 sumiam pros usuários factor/marrocos).
    "a006": "mala",   # Kit 2 Rodinha Dtluggage
    "a015": "mala",   # Balança de Mala
    "a073": "mala",   # Kit 2 Rodinha Omaska
    "a074": "mala",   # Kit 8 Silicone rodinha
    "a075": "mala",   # Chaveiro charlots
    "a076": "mala",   # Encosto Cabeça
    # Demais cores do Kit 8 Silicone rodinha (item avulso): sem isso o pedido
    # 298985 (a078) sumia pros usuários factor/marrocos (Eduardo 24/09).
    "a077": "mala",   # Kit 8 Silicone rodinha preto
    "a078": "mala",   # Kit 8 Silicone rodinha laranja
    "a079": "mala",   # Kit 8 Silicone rodinha roxo
    "a080": "mala",   # Kit 8 Silicone rodinha cinza
    # Mochilas (bp*) — não casam ^b[0-9], mas são do time da mala.
    "bp001": "mala",  # Mochila - Bege
    "bp002": "mala",  # Mochila - Preto
    "bp003": "mala",  # Mochila - Cinza
    # Lotes de malas salvadas (z* sem sufixo cairiam em `us`). Pedido do
    # dono em 18/11/2026: "hoje esses sku estão na tag de usados, preciso
    # que eles vão para a tag mala". Lote ABS = malas 28/24/20/18 +
    # frasqueira/encosto; Lote PP = 4 frasqueiras 14.
    "zabs-01": "mala",
    "zabs-02": "mala",
    "zabs-03": "mala",
    "zabs-04": "mala",
    "zabs-05": "mala",
    "zabs-06": "mala",
    "zabs-07": "mala",
    "zpp-01": "mala",
    "zpp-02": "mala",
    "zpp-03": "mala",
    "zpp-04": "mala",
    "zpp-05": "mala",
}

_MALA_RE = re.compile(r"^b[0-9]")
_ELETRO_RE = re.compile(r"^u")


def _suffix_of(part: str) -> str | None:
    if "." in part:
        tail = part.rsplit(".", 1)[1].lower()
        if tail in SUFFIX_TAGS:
            return tail
    return None


def _z_do_centro_sql(centro: str):
    """Os z sem tag no código com este Centro de custo gravado no produto (M-464)."""
    from sqlalchemy import func, select

    from app.models import CentroCusto, ProdutoRegra

    return (
        select(ProdutoRegra.sku_base)
        .join(CentroCusto, CentroCusto.id == ProdutoRegra.centro_custo_id)
        .where(
            ProdutoRegra.sku_base.like("z%"),
            ProdutoRegra.sku_base.notlike("%.%"),
            func.lower(CentroCusto.nome) == centro,
        )
    )


async def z_do_centro(session: AsyncSession) -> dict[str, str]:
    """{"z2837": "mala"}: para passar ao `classify_sku_tag` onde a tag diz quem vê o pedido."""
    return {
        sku: centro
        for centro in ("mala", "eletro")
        for sku in await session.scalars(_z_do_centro_sql(centro))
    }


def classify_sku_tag(sku: str | None, do_centro: Mapping[str, str] | None = None) -> str | None:
    """Retorna a tag de operador de um SKU (sem ponto à frente), ou None.
    `do_centro` = `z_do_centro`: sem ele, todo z sem tag é dos usados."""
    if not sku:
        return None
    # Override por SKU exato — precedência máxima. Avaliado sobre o SKU
    # inteiro (não componente de kit) porque é uma lista hand-curada.
    sku_lower = sku.strip().lower()
    if sku_lower in _SKU_TAG_OVERRIDES:
        return _SKU_TAG_OVERRIDES[sku_lower]
    parts = [p.strip().lower() for p in sku.split("+") if p.strip()]
    if not parts:
        return None
    # 0. Prefixo z (AVULSO SALVADO). Só vale pra z*.mala (mala),
    #    z*.eletro (eletro), ou z* SEM sufixo (→ us). z* COM sufixo
    #    regional (z*.pi, z*.ra, z*.us, etc.) NÃO casa aqui — cai na
    #    regra 1 e o sufixo vence.
    for p in parts:
        if not p.startswith("z"):
            continue
        if p.endswith(".mala"):
            return "mala"
        if p.endswith(".eletro"):
            return "eletro"
        if "." not in p:
            return (do_centro or {}).get(sku_lower, "us")
        # tem ponto = tem sufixo → não casa a regra 0, deixa a regra 1
        # (sufixo) cuidar. Continuamos o loop pra procurar outro
        # componente do kit que possa casar a regra 0.
    # 1. sufixo regional/usado (sufixo vence)
    for p in parts:
        tail = _suffix_of(p)
        if tail:
            return tail
    # 2. fake
    for p in parts:
        if p.startswith("fake."):
            return "fake"
    # 3. mala (b + dígito)
    for p in parts:
        if _MALA_RE.match(p):
            return "mala"
    # 4. eletro (u…)
    for p in parts:
        if _ELETRO_RE.match(p):
            return "eletro"
    return None


# ── A cerca do estoque (M-949, 15/12/2026) ───────────────────────────────
# `users.stock_tags` guarda as tags de ENVIO da pessoa (Cadastros › Estoque › Tag de envio: cd, ci,
# dv, pi, ra, sp, sem o ponto). A tag do CÓDIGO continua a do `classify_sku_tag`, que não muda: só a
# cerca (quem vê o quê) traduz uma na outra, e só por estas três funções.

# A tag de envio que abre mais do que ela mesma. O espelho no navegador: `ERP_TAGS_DA_PESSOA`
# (erp_local/static/nivel.js) e `TAGS_DO_CODIGO` (web/lib/tagsDeEnvio.ts); mudou aqui, muda lá.
TAGS_DO_CODIGO: dict[str, tuple[str, ...]] = {
    "cd": ("cd", "mala", "eletro"),
    "dv": ("dv", "us"),
}

# O que o filtro de tag do Controle de Estoque (`?tag=`) aceita: as do código e a `.dv` da cerca.
TAGS_DO_FILTRO = VALID_TAGS | {"dv"}


def tags_da_pessoa(stock_tags: Iterable[object] | None) -> list[str]:
    """As tags de código que as tags de envio da pessoa abrem; vazio = ela não vê o estoque.
    É a única leitura de `users.stock_tags` para decidir acesso."""
    out: dict[str, None] = {}
    for t in stock_tags or ():
        tag = t.strip().lower() if isinstance(t, str) else ""
        if tag:
            out.update(dict.fromkeys(TAGS_DO_CODIGO.get(tag, (tag,))))
    return list(out)


def tags_da_cerca(sku: str | None, do_centro: Mapping[str, str] | None = None) -> set[str]:
    """As tags que deixam ver este código: a do `classify_sku_tag` e, somada a ela, a do fim do
    código que ele não conhece (`.dv` e a tag de envio que entrar no cadastro). Assim a mala
    `b0xx.dv` continua mala e passa a ser também dv: ninguém perde."""
    tags = {classify_sku_tag(sku, do_centro)}
    for p in (sku or "").lower().split("+"):
        _, ponto, fim = p.strip().rpartition(".")
        if ponto and fim and fim not in VALID_TAGS:
            tags.add(fim)
    return {t for t in tags if t}


def tag_para_mostrar(sku: str | None, do_centro: Mapping[str, str] | None = None) -> str | None:
    """A tag do código na lista de quem passou pela cerca: a de sempre ou, sem ela, a do fim
    (`.dv`)."""
    return classify_sku_tag(sku, do_centro) or min(tags_da_cerca(sku, do_centro), default=None)


def na_cerca(
    sku: str | None, tags: Collection[str], do_centro: Mapping[str, str] | None = None
) -> bool:
    """O código está dentro das tags de código (`tags_da_pessoa`, ou as do filtro)?"""
    return not tags_da_cerca(sku, do_centro).isdisjoint(tags)


def sql_clause_for_tag(column, tag: str):
    """Expressão booleana SQLAlchemy que casa SKUs cuja tag de operador é
    `tag`. Espelha `classify_sku_tag()` e, no fim de código que ele não
    conhece (`.dv`), o `tags_da_cerca()`. Como sufixo vence sobre prefixo,
    fake/mala/eletro excluem qualquer SKU que carregue um sufixo regional.

    Sufixos casam case-sensitive via ILIKE; os prefixos mala/eletro usam o
    operador regex case-insensitive (`~*`) porque o classificador Python
    normaliza para minúsculas.

    Nuance só em KITS de sufixo misto (`x.ci+y.pi`): o clause usa "termina
    em `.{tag}`" (último componente) enquanto `classify_sku_tag` usa o
    primeiro componente com sufixo. É inofensivo: o único caller (Controle
    de Estoque) já exclui kits (`formato='S'` + `sku NOT LIKE '%+%'`), então
    só recebe SKUs simples, onde primeiro == último == único componente.
    Para SKUs simples os dois são idênticos (validado contra prod).
    """
    from sqlalchemy import and_, func, literal, not_, or_

    def _apply_sku_overrides(base, column, tag):
        """Aplica os overrides do classifier no SQL:
          - SKUs cujo override aponta pra `tag` ENTRAM (OR);
          - SKUs cujo override aponta pra OUTRA tag SAEM (AND NOT IN).
        Mantém o classifier e o clause batendo 1:1 pros SKUs da
        lista. lower() pro `func.lower(column).in_` casar a normalização
        do classifier."""
        to_this = sorted(s for s, t in _SKU_TAG_OVERRIDES.items() if t == tag)
        away = sorted(s for s, t in _SKU_TAG_OVERRIDES.items() if t != tag)
        clause = base
        if to_this:
            clause = or_(clause, func.lower(column).in_(to_this))
        if away:
            clause = and_(clause, func.lower(column).notin_(away))
        return clause

    # Regra 0 do classifier no SQL: z* SEM sufixo (sem ponto) vai pra
    # `us`; z*.mala / z*.eletro entram nas tags correspondentes via OR.
    # z* COM sufixo regional NÃO é tratado aqui — cai na regra 1 (clause
    # de sufixo) sem precisar excluir explicitamente.
    is_z = column.op("~*")("^z")
    z_no_suffix = and_(is_z, column.notlike("%.%"))
    z_do_centro = {
        centro: and_(z_no_suffix, func.lower(column).in_(_z_do_centro_sql(centro)))
        for centro in ("mala", "eletro")
    }
    z_mala = or_(and_(is_z, column.ilike("%.mala")), z_do_centro["mala"])
    z_eletro = or_(and_(is_z, column.ilike("%.eletro")), z_do_centro["eletro"])

    if tag in SUFFIX_TAGS:
        suffix_match = column.ilike(f"%.{tag}")
        if tag == "us":
            # `.us` natural + z* SEM sufixo (z0099, z0101 etc.) caem aqui.
            base = or_(suffix_match, and_(z_no_suffix, not_(or_(*z_do_centro.values()))))
        else:
            # Regional não-us: z*.{regional} agora casa naturalmente
            # via suffix_match (revert do exclude anterior).
            base = suffix_match
        return _apply_sku_overrides(base, column, tag)

    # prefixo (fake/mala/eletro): exclui SKUs com sufixo regional (sufixo vence)
    not_suffixed = [column.notilike(f"%.{s}") for s in SUFFIX_TAGS]
    if tag == "fake":
        base = and_(column.ilike("fake.%"), *not_suffixed)
        return _apply_sku_overrides(base, column, "fake")
    if tag == "mala":
        # Mala "natural" (^b[0-9] sem sufixo) ∪ z*.mala e z* do centro Mala (malas usadas).
        base = or_(
            and_(column.op("~*")("^b[0-9]"), *not_suffixed),
            z_mala,
        )
        return _apply_sku_overrides(base, column, "mala")
    if tag == "eletro":
        base = or_(
            and_(column.op("~*")("^u"), *not_suffixed),
            z_eletro,
        )
        return _apply_sku_overrides(base, column, "eletro")
    if tag not in VALID_TAGS:
        # `.dv` e a tag de envio nova: só o fim do código, somado às outras tags (tags_da_cerca).
        return func.lower(column).endswith(f".{tag}", autoescape=True)
    # insumos — sem padrão de SKU ainda. Não tem override que aponte
    # pra cá, então não precisa de _apply_sku_overrides.
    return literal(False)
