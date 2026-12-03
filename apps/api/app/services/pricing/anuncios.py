"""Resolvedor único de anúncios da Tabela de Preços, por canal (Catálogo ML, 06/10/2026).

Quem decide PARA QUAIS anúncios vai o preço de uma célula (conta × linha da
tabela). O mesmo código serve o envio (`push.push_one`), a informação de cada
célula de catálogo no `/grid` e o `/actual-prices` — antes eram três regras
parecidas e não iguais.

- canal 'kit' (a conta de sempre): a regra que já existia (tipo do anúncio,
  SKU por departamento, kits primeiro no ML celular/eletro) MENOS os anúncios
  marcados como catálogo (decisão D3: a coluna de Kit não manda mais preço
  direto para anúncio de catálogo; o anúncio comum, inclusive o "gêmeo"
  sincronizado, continua recebendo). A D3 só vale na conta de Kit que tem a
  coluna Catálogo ligada (`kit_pula_catalogo`); sem ela, nada muda.
- canal 'catalogo' (coluna de catálogo, "filha" de uma conta ML de kit): só
  anúncios com `catalog_listing` TRUE (NULL não serve), do tipo da conta
  (clássico/premium, obrigatório), SKU simples (sem '+'); celular/eletro casam
  pelo código base, mala pelo SKU exato. Cada anúncio volta com o motivo de
  bloqueio, se houver (sincronizado/pausado/em_revisao/encerrado).
  Anúncio de catálogo que casa com MAIS DE UMA linha que manda preço (código
  base igual: uaf001m1 110/220 × 2L) fica de fora das duas — 'mesmo_anuncio'
  (`separar_anuncios_disputados`): senão o último preço enviado vale.

Módulo folha de propósito: `marketplaces/ml.py` importa daqui as mesmas regras
de status para conferir o item vivo antes do PUT.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.services.pricing.sku_match import (
    casa_pelo_codigo,
    dedup_links_for_push,
    ml_listing_type_for_account,
    sku_casa_no_departamento,
    variants_of,
)

if TYPE_CHECKING:
    from app.models import ProductLink

CANAL_KIT = "kit"
CANAL_CATALOGO = "catalogo"

# D2 (o dono ainda vai confirmar): anúncio de catálogo SINCRONIZADO com um
# anúncio comum (item_relations não vazio) não recebe o preço da coluna
# Catálogo — o ML replica o preço entre os dois e quem manda é a coluna de Kit
# pelo anúncio comum. Trocar para False libera o envio (vale para a tela, o
# resolvedor e a conferência do item vivo no ML).
CATALOGO_SINCRONIZADO_BLOQUEIA = True

# D3 só na conta de Kit que tem a coluna Catálogo LIGADA (existe a filha
# canal='catalogo' com conta_base_id = a conta). Sem ela, a coluna de Kit
# continua mandando também para o anúncio de catálogo, como antes (o dono,
# 07/10/2026: nada muda para quem não ligou o catálogo). Trocar para False
# aplica a D3 em toda conta ML de Kit (vale para o resolvedor, o /grid, o
# /actual-prices e a conferência do item vivo no envio).
KIT_PULA_CATALOGO_SO_COM_CATALOGO_LIGADO = True


def kit_pula_catalogo(catalogo_ligado: bool) -> bool:
    """A coluna de Kit desta conta deixa de fora os anúncios de catálogo (D3)?
    Lida na hora: a flag mora num lugar só."""
    return catalogo_ligado or not KIT_PULA_CATALOGO_SO_COM_CATALOGO_LIGADO

# Status do anúncio (como o ML devolve / a varredura grava) → motivo de não
# enviar ao catálogo (D6). 'inactive' é anúncio parado pelo ML: igual a pausado.
_MOTIVO_POR_STATUS = {
    "paused": "pausado",
    "inactive": "pausado",
    "under_review": "em_revisao",
    "closed": "encerrado",
}

# Anúncio de catálogo que receberia o preço de duas linhas da tabela.
MOTIVO_MESMO_ANUNCIO = "mesmo_anuncio"

# Coluna de Kit (com o catálogo ligado) em que o único anúncio que casa é de
# catálogo: não é "sem vínculo" — o preço vai pela coluna Catálogo.
BLOQUEIO_SO_CATALOGO = "so_catalogo"

# Quando todos os anúncios da célula estão bloqueados, o motivo mostrado é o
# primeiro desta lista que aparecer (o mais "de regra" antes do "de estado").
_ORDEM_BLOQUEIO = (MOTIVO_MESMO_ANUNCIO, "sincronizado", "pausado", "em_revisao", "encerrado")

_TEXTO_MOTIVO = {
    MOTIVO_MESMO_ANUNCIO: (
        "também casa com a linha {outras} e receberia os dois preços — deixe o "
        "preço de catálogo só na linha certa"
    ),
    "sincronizado": "sincronizado com o anúncio comum {rel} — o preço vem da coluna de Kit",
    "pausado": "pausado — não envia",
    "em_revisao": "em revisão no Mercado Livre — não envia",
    "encerrado": "encerrado — não envia",
}


def motivo_por_status(status: str | None) -> str | None:
    """'pausado' / 'em_revisao' / 'encerrado' para o status do anúncio, ou None."""
    return _MOTIVO_POR_STATUS.get((status or "").strip().lower())


def relacionados_do_link(link: ProductLink) -> list[str]:
    """Anúncios comuns ligados ao de catálogo (`catalogo_relacionado`)."""
    return [p.strip() for p in (link.catalogo_relacionado or "").split(",") if p.strip()]


def motivo_bloqueio_catalogo(link: ProductLink) -> str | None:
    """Por que este anúncio de catálogo não recebe o preço (None = recebe)."""
    if link.morto_desde is not None:
        return "encerrado"
    motivo = motivo_por_status(link.anuncio_status)
    if motivo:
        return motivo
    if CATALOGO_SINCRONIZADO_BLOQUEIA and relacionados_do_link(link):
        return "sincronizado"
    return None


@dataclass(slots=True)
class AnuncioBloqueado:
    link: ProductLink
    motivo: str
    # Só em 'mesmo_anuncio': as outras linhas (SKU) que também mandariam preço.
    outras_linhas: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Resolucao:
    # Anúncios que recebem o preço.
    links: list[ProductLink] = field(default_factory=list)
    # Só no canal catálogo: anúncios que casaram mas não recebem (e por quê).
    bloqueados: list[AnuncioBloqueado] = field(default_factory=list)
    # Canal catálogo numa conta sem tipo clássico/premium válido.
    sem_tipo: bool = False
    # Só no canal kit com a D3 valendo: nenhum anúncio comum casou, mas estes
    # anúncios de catálogo casariam (o preço deles vem da coluna Catálogo).
    so_catalogo: list[ProductLink] = field(default_factory=list)

    @property
    def todos(self) -> list[ProductLink]:
        return [*self.links, *(b.link for b in self.bloqueados)]


def _casa_catalogo(
    sku: str,
    *,
    dept: str,
    full: set[str],
    base: set[str],
    outras: Collection[str] = (),
) -> bool:
    if not sku or "+" in sku:
        return False
    if dept == "mala":
        return sku in full
    # celular/eletro: o mais específico vence; sem disputa, o código base
    return casa_pelo_codigo(
        sku, sku_full_set=full, sku_base_set=base, skus_outras_linhas=outras
    )


@dataclass(slots=True)
class LinhasDoDepartamento:
    """Os SKUs (minúsculos, inteiros) de cada linha da Tabela de Preços, por
    departamento — para o resolvedor saber quais anúncios são de OUTRA linha
    (`casa_pelo_codigo`). Quem chama carrega do banco uma vez
    (`push.linhas_do_departamento`)."""

    por_dept: dict[str, dict[Hashable, frozenset[str]]] = field(default_factory=dict)
    _cache: dict[tuple[str, Hashable], frozenset[str]] = field(default_factory=dict)

    @classmethod
    def de(
        cls, linhas: Iterable[tuple[Hashable, str | None, str | None]]
    ) -> LinhasDoDepartamento:
        """`linhas` = (id da linha, departamento, SKU da linha)."""
        out = cls()
        for chave, dept, sku in linhas:
            if not dept:
                continue
            out.por_dept.setdefault(dept.lower(), {})[chave] = frozenset(
                v.lower() for v in variants_of(sku)
            )
        return out

    def outras(self, dept: str | None, linha: Hashable) -> frozenset[str]:
        """SKUs das linhas do departamento `dept`, menos a `linha`."""
        d = (dept or "").lower()
        chave = (d, linha)
        pronto = self._cache.get(chave)
        if pronto is None:
            pronto = frozenset().union(
                *(skus for k, skus in self.por_dept.get(d, {}).items() if k != linha)
            )
            self._cache[chave] = pronto
        return pronto


def resolver_anuncios(
    links: Iterable[ProductLink],
    sku_por_produto: Mapping[UUID, str],
    *,
    pricing_sku: str | None,
    dept: str | None,
    plataforma: str,
    canal: str,
    listing_type_conta: str | None,
    pula_catalogo: bool = True,
    skus_outras_linhas: Collection[str] = (),
) -> Resolucao:
    """Quais anúncios recebem o preço desta célula.

    `links` são os vínculos da integração (a da BASE, no canal catálogo) — pode
    vir um superconjunto; `sku_por_produto` é {products.id: sku} desses
    vínculos. Função pura: quem chama carrega do banco (uma vez por
    integração no /grid).

    `pula_catalogo` (só canal kit, ML): aplica a D3 — quem chama decide com
    `kit_pula_catalogo(conta tem a coluna Catálogo ligada?)`.

    `skus_outras_linhas`: SKUs das OUTRAS linhas do departamento
    (`LinhasDoDepartamento.outras`) — no celular/eletro o anúncio que outra
    linha tem pelo SKU inteiro é dela, não desta (`casa_pelo_codigo`)."""
    variantes = variants_of(pricing_sku)
    if not variantes:
        return Resolucao()
    full = {s.lower() for s in variantes}
    base = {s.split(".", 1)[0].lower() for s in variantes}
    outras = {s.lower() for s in skus_outras_linhas} - full
    dept_lc = (dept or "celular").lower()

    if canal == CANAL_CATALOGO:
        if plataforma != "ml":
            return Resolucao()
        tipo = ml_listing_type_for_account(listing_type_conta)
        if not tipo:
            return Resolucao(sem_tipo=True)
        casados = [
            lk
            for lk in links
            if lk.catalog_listing is True
            and (lk.listing_type or "") == tipo
            and _casa_catalogo(
                (sku_por_produto.get(lk.product_id) or "").lower(),
                dept=dept_lc, full=full, base=base, outras=outras,
            )
        ]
        out = Resolucao()
        for lk in dedup_links_for_push("ml", casados):
            motivo = motivo_bloqueio_catalogo(lk)
            if motivo:
                out.bloqueados.append(AnuncioBloqueado(lk, motivo))
            else:
                out.links.append(lk)
        return out

    # canal kit — a regra de sempre; com a D3 valendo, sem os anúncios de
    # catálogo (guardados para dizer "só catálogo" se nada mais casar).
    candidatos = list(links)
    de_catalogo: list[ProductLink] = []
    if plataforma == "ml":
        if pula_catalogo:
            de_catalogo = [lk for lk in candidatos if lk.catalog_listing is True]
            candidatos = [lk for lk in candidatos if lk.catalog_listing is not True]
        tipo = ml_listing_type_for_account(listing_type_conta)
        if tipo:
            candidatos = [lk for lk in candidatos if (lk.listing_type or "") == tipo]
            de_catalogo = [lk for lk in de_catalogo if (lk.listing_type or "") == tipo]

    def _casa(lk: ProductLink) -> bool:
        return sku_casa_no_departamento(
            (sku_por_produto.get(lk.product_id) or "").lower(),
            dept=dept_lc, sku_full_set=full, sku_base_set=base,
            skus_outras_linhas=outras,
        )

    casados = [lk for lk in candidatos if _casa(lk)]
    # ML celular/eletro: havendo kit, só os kits (paridade SSH).
    if dept_lc not in ("mala", "catalogo") and plataforma == "ml":
        if any("+" in (sku_por_produto.get(lk.product_id) or "") for lk in casados):
            casados = [lk for lk in casados if "+" in (sku_por_produto.get(lk.product_id) or "")]
    out = Resolucao(links=dedup_links_for_push(plataforma, casados))
    if not out.links and de_catalogo:
        out.so_catalogo = dedup_links_for_push(plataforma, [lk for lk in de_catalogo if _casa(lk)])
    return out


def celula_manda_preco(outcome: Any, override: Any = None) -> bool:
    """A célula manda preço se for enviada? (tem preço e não é NA). É o que
    faz uma linha disputar um anúncio de catálogo com outra."""
    if getattr(outcome, "price", None) is None:
        return False
    if getattr(outcome, "source", None) == "disabled":
        return False
    cs = getattr(override, "cell_status", None) if override is not None else None
    return getattr(cs, "value", cs) != "NA"


def separar_anuncios_disputados(
    resolucoes: Mapping[Hashable, Resolucao],
    linhas: Mapping[Hashable, str],
) -> None:
    """Canal catálogo, UMA coluna: o anúncio que está em `links` de mais de
    uma linha recebe o preço das duas, e fica o último enviado (Eletro: a
    linha 2L, custo 60, mandaria o preço dela para o catálogo da 110V, custo
    240). Esse anúncio sai das linhas envolvidas e vira bloqueado
    'mesmo_anuncio', com as outras linhas. Muda as resoluções no lugar.

    `resolucoes` = {linha: Resolucao} só das linhas que mandam preço
    (`celula_manda_preco`); `linhas` = {linha: SKU da linha} para o texto."""
    donos: dict[str, list[Hashable]] = defaultdict(list)
    for chave, res in resolucoes.items():
        for lk in res.links:
            donos[lk.external_id].append(chave)
    disputados = {ext: chaves for ext, chaves in donos.items() if len(chaves) > 1}
    if not disputados:
        return
    for chave, res in resolucoes.items():
        livres: list[ProductLink] = []
        for lk in res.links:
            chaves = disputados.get(lk.external_id)
            if not chaves:
                livres.append(lk)
                continue
            outras = sorted(linhas.get(c) or "?" for c in chaves if c != chave)
            res.bloqueados.append(AnuncioBloqueado(lk, MOTIVO_MESMO_ANUNCIO, outras))
        res.links = livres


# ------------------------------------------------------------ célula do /grid

TEXTO_BLOQUEIO = {
    "sem_tipo": (
        "Conta sem tipo (clássico/premium): preencha o tipo da conta de kit para "
        "enviar ao catálogo"
    ),
    "sem_anuncio": "Sem anúncio de catálogo vinculado nesta conta",
    "sem_preco_catalogo": "Produto sem preço de catálogo (coluna Catálogo em Produtos)",
    BLOQUEIO_SO_CATALOGO: (
        "Este produto só tem anúncio de catálogo nesta conta — o preço vai pela "
        "coluna Catálogo"
    ),
}

# Célula de catálogo sem anúncio numa integração em que a varredura ainda não
# leu a marca de nenhum vínculo (catalogo_lido_em vazio em todos): "sem
# anúncio" seria falso — ainda não se sabe.
TEXTO_MARCA_NAO_LIDA = (
    "Marca de catálogo ainda não lida nesta conta (a varredura diária lê às 10h; "
    "ou rode Vincular Automático)"
)


def _texto_anuncio(b: AnuncioBloqueado) -> str:
    rel = ", ".join(relacionados_do_link(b.link)) or "?"
    outras = ", ".join(b.outras_linhas) or "?"
    return f"{b.link.external_id} " + _TEXTO_MOTIVO[b.motivo].format(rel=rel, outras=outras)


# M-329 (03/12/2026): só estes bloqueios (de ESTADO do anúncio) dizem se há
# outro anúncio ativo do mesmo produto na célula. Sincronizado e mesmo_anuncio
# ficam sem os dois campos (null).
_BLOQUEIOS_DE_ESTADO = frozenset({"pausado", "em_revisao", "encerrado"})


def _status_lc(link: ProductLink) -> str:
    return (link.anuncio_status or "").strip().lower()


def pausados_para_estoque(resolucao: Resolucao) -> list[ProductLink]:
    """M-329: os anúncios bloqueados 'pausado' com status 'paused' (o
    'inactive', parado pelo ML, não) — os que levam o estoque do produto."""
    return [
        b.link
        for b in resolucao.bloqueados
        if b.motivo == "pausado" and _status_lc(b.link) == "paused"
    ]


def _chave_do_produto(sku: str) -> tuple[str, str]:
    """A família de lotes de venda (`chave_familia`) ou, se ela não formar
    (sem lote, `.cd`, kit de lotes misturados, mala), o código inteiro. O tipo
    vai junto: família nunca casa com código inteiro."""
    # Tardio: este módulo é folha (o `marketplaces/ml.py` importa daqui).
    from app.services.estoque_familia import chave_familia

    base = chave_familia(sku)
    if base is not None:
        return ("familia", base)
    return ("codigo", sku.strip().lower())


def mesmo_produto(
    a: ProductLink, b: ProductLink, sku_por_produto: Mapping[UUID, str]
) -> bool:
    """M-329: os dois anúncios são do mesmo produto? Mesmo product_id, ou a
    mesma família de lotes de venda (dg063.pi com dg063.sp; kit só com o mesmo
    kit), ou — sem família nos dois — o mesmo código inteiro (minúsculas).
    Sem o SKU de um deles: não (na dúvida, False)."""
    if a.product_id is not None and a.product_id == b.product_id:
        return True
    sku_a = sku_por_produto.get(a.product_id) if a.product_id is not None else None
    sku_b = sku_por_produto.get(b.product_id) if b.product_id is not None else None
    if not sku_a or not sku_b or not sku_a.strip() or not sku_b.strip():
        return False
    return _chave_do_produto(sku_a) == _chave_do_produto(sku_b)


def _tem_outro_ativo(
    link: ProductLink, livres: Iterable[ProductLink], sku_por_produto: Mapping[UUID, str]
) -> bool:
    """Há na célula outro anúncio (external_id diferente), livre (sem
    bloqueio), com status 'active' e do mesmo produto?"""
    try:
        return any(
            o.external_id != link.external_id
            and _status_lc(o) == "active"
            and mesmo_produto(link, o, sku_por_produto)
            for o in livres
        )
    except Exception:  # noqa: BLE001 — na dúvida, não diz que há outro ativo
        return False


def _item_bloqueado(
    b: AnuncioBloqueado,
    livres: list[ProductLink],
    estoques: Mapping[Any, int] | None,
    sku_por_produto: Mapping[UUID, str],
) -> dict:
    estoque = None
    if estoques is not None and b.motivo == "pausado" and _status_lc(b.link) == "paused":
        estoque = estoques.get(b.link.id)
    outro_ativo = None
    if b.motivo in _BLOQUEIOS_DE_ESTADO:
        outro_ativo = _tem_outro_ativo(b.link, livres, sku_por_produto)
    return {
        "external_id": b.link.external_id,
        "status": b.link.anuncio_status,
        "listing_type": b.link.listing_type,
        "sincronizado_com": relacionados_do_link(b.link),
        "bloqueio": b.motivo,
        "estoque_produto": estoque,
        "outro_ativo": outro_ativo,
    }


def info_celula_catalogo(
    resolucao: Resolucao,
    *,
    sem_preco: bool,
    sem_integracao: bool = False,
    marca_nao_lida: bool = False,
    estoques: Mapping[Any, int] | None = None,
    sku_por_produto: Mapping[UUID, str] | None = None,
) -> dict:
    """O campo `catalogo` de uma célula de conta de catálogo no /grid.

    `bloqueio`: None | sem_tipo | sem_anuncio | mesmo_anuncio | sincronizado |
    pausado | em_revisao | encerrado | sem_preco_catalogo; `texto` é a frase
    do tooltip.
    Com parte dos anúncios livres a célula envia (só para os livres) e o texto
    diz quais ficam de fora. `marca_nao_lida`: a integração ainda não teve a
    marca de catálogo lida — muda só o texto do 'sem_anuncio'.

    M-329 (03/12/2026), por anúncio, só dados (nada muda no bloqueio/texto):
    - `estoque_produto`: no bloqueado 'pausado' com status 'paused', o valor
      de `estoques` ({vínculo: estoque}, lido uma vez pela rota); null nos
      outros, sem o mapa ou sem o vínculo nele;
    - `outro_ativo`: nos bloqueados pausado/em_revisao/encerrado, se há na
      célula outro anúncio livre, 'active', do mesmo produto (`mesmo_produto`,
      com `sku_por_produto` = {products.id: sku}); null nos outros."""
    skus = sku_por_produto or {}
    anuncios = [
        {
            "external_id": lk.external_id,
            "status": lk.anuncio_status,
            "listing_type": lk.listing_type,
            "sincronizado_com": relacionados_do_link(lk),
            "bloqueio": None,
            "estoque_produto": None,
            "outro_ativo": None,
        }
        for lk in resolucao.links
    ] + [
        _item_bloqueado(b, resolucao.links, estoques, skus)
        for b in resolucao.bloqueados
    ]

    if resolucao.sem_tipo:
        return {"anuncios": [], "bloqueio": "sem_tipo", "texto": TEXTO_BLOQUEIO["sem_tipo"]}
    if not anuncios:
        texto = TEXTO_BLOQUEIO["sem_anuncio"]
        if sem_integracao:
            texto = "Conta de kit sem integração do Mercado Livre — sem anúncio de catálogo"
        elif marca_nao_lida:
            texto = TEXTO_MARCA_NAO_LIDA
        return {"anuncios": [], "bloqueio": "sem_anuncio", "texto": texto}
    if not resolucao.links:
        presentes = {b.motivo for b in resolucao.bloqueados}
        motivo = next(m for m in _ORDEM_BLOQUEIO if m in presentes)
        texto = "; ".join(
            "Anúncio de catálogo " + _texto_anuncio(b) for b in resolucao.bloqueados
        )
        return {"anuncios": anuncios, "bloqueio": motivo, "texto": texto}
    if sem_preco:
        return {
            "anuncios": anuncios,
            "bloqueio": "sem_preco_catalogo",
            "texto": TEXTO_BLOQUEIO["sem_preco_catalogo"],
        }
    texto = "Envia para " + ", ".join(lk.external_id for lk in resolucao.links)
    if resolucao.bloqueados:
        texto += "; pula " + "; ".join(_texto_anuncio(b) for b in resolucao.bloqueados)
    return {"anuncios": anuncios, "bloqueio": None, "texto": texto}


def texto_bloqueio_envio(
    resolucao: Resolucao, *, marca_nao_lida: bool = False
) -> tuple[str, str] | None:
    """(bloqueio, texto) quando a célula de catálogo não tem para onde enviar."""
    info = info_celula_catalogo(resolucao, sem_preco=False, marca_nao_lida=marca_nao_lida)
    if info["bloqueio"] is None:
        return None
    return info["bloqueio"], info["texto"]


def info_celula_kit_so_catalogo(resolucao: Resolucao) -> dict | None:
    """O campo `catalogo` de uma célula de KIT (conta com o catálogo ligado)
    cujo único anúncio que casa é de catálogo — o mesmo formato da célula de
    catálogo, para a tela mostrar o cadeado e pular no envio. None nos outros
    casos (a célula de kit fica como sempre)."""
    if resolucao.links or not resolucao.so_catalogo:
        return None
    return {
        "anuncios": [
            {
                "external_id": lk.external_id,
                "status": lk.anuncio_status,
                "listing_type": lk.listing_type,
                "sincronizado_com": relacionados_do_link(lk),
                "bloqueio": BLOQUEIO_SO_CATALOGO,
            }
            for lk in resolucao.so_catalogo
        ],
        "bloqueio": BLOQUEIO_SO_CATALOGO,
        "texto": TEXTO_BLOQUEIO[BLOQUEIO_SO_CATALOGO],
    }
