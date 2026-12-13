"""Vínculo automático pelo código SEM a tag (M-814, Harry 12/12/2026; chave nova, DESLIGADA).

Pedido: "Um anúncio sem vínculo e ATIVO na loja vincula sozinho quando o código dele, sem a tag de
armazém, é igual ao código de um produto ativo do DaVinci" (dg1010.pi → dg1010; dg110.pi+a001.pi →
dg110+a001, o kit que já existe).

A chave: `Settings.anuncios_vinculo_sem_tag` (ANUNCIOS_VINCULO_SEM_TAG no .env), nasce DESLIGADA.
Desligada, `indice_sem_tag` devolve None e quem vincula (os leitores do auto_link e o "Só vincular")
fica letra por letra como antes: só o código EXATO (`auto_link._SkuIndex`). Ela só vai ser ligada
com o OK do Eduardo, porque todo vínculo novo recebe o Estoque de venda do DaVinci em ~1 min
(saldo_lojas_erp._primeiro_envio).

Ligada, a regra nova é uma SEGUNDA tentativa, só para o anúncio que ficou sem produto pela regra de
hoje (código exato não achou, ou achou dois produtos) e que ainda NÃO tem vínculo nenhum:
  * o código do anúncio perde a tag de cada peça pela lista "Tag de envio" de Cadastros › Produtos
    (produto_regras.sku_base, a mesma do Estoque de venda) e é comparado com o código EXATO de um
    produto (minúsculas, sem espaços em volta);
  * só produto ATIVO (situação "A"), fora dos excluídos no cadastro do ERP (M-616) e SEM tag: o
    código do produto tem de ser igual ao próprio código sem tag. REGRA SEM TAG (10/12): nunca casa
    com produto com tag, nunca cria produto, nunca escolhe armazém trocando o código;
  * kit com "+": casa só com o kit sem tag que já existe (o código inteiro, peça a peça sem tag);
  * dois produtos com o mesmo código: ambíguo, não vincula (como hoje);
  * só anúncio ATIVO na loja (`anuncio_ativo`): o desativado aparece como "Anúncio desativado" e
    vincula na leitura em que voltar a ficar ativo. Na Amazon, "Inactive" muitas vezes é só falta
    de estoque — fica de fora pela regra do texto (pergunta ao Eduardo, 13/12).
Desfeito à mão, apagado da base (M-465), encerrado na loja e vínculo manual continuam como hoje
(quem chama confere antes de criar).

A mesma régua de status serve para a "Situação" da aba Anúncios (M-812): `anuncio_desativado`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from app.config import get_settings

# O status normalizado pelos leitores (list_listings de cada loja; no TikTok,
# marketplaces.tiktok._tiktok_status_to_listing): active | paused | inactive | under_review |
# closed. Amazon "Inactive" → inactive; ML paused/inactive; Shopee UNLIST → paused; Magalu
# paused/inactive; TikTok SELLER_DEACTIVATED → paused; Temu InActive → inactive; Carrefour
# inativa → inactive.
ATIVO = "active"
DESATIVADOS = frozenset({"paused", "inactive"})


def ligado() -> bool:
    """A chave da regra nova (nasce desligada)."""
    return bool(get_settings().anuncios_vinculo_sem_tag)


def _status(status: str | None) -> str:
    return (status or "").strip().lower()


def anuncio_ativo(status: str | None) -> bool:
    """O anúncio está no ar na loja (status normalizado 'active')? Em revisão, pausado, inativo,
    encerrado ou sem status: não."""
    return _status(status) == ATIVO


def anuncio_desativado(status: str | None) -> bool:
    """Desativado na loja (pausado ou inativo; M-812 e M-814 item 3). Em revisão e encerrado têm
    regra própria."""
    return _status(status) in DESATIVADOS


def _chave(sku: str | None) -> str:
    """O código como a regra compara: minúsculas, espaços em volta do "+" e das pontas fora."""
    pecas = [p.strip() for p in str(sku or "").strip().lower().split("+")]
    return "+".join(pecas)


def codigo_sem_tag(sku: str | None, tags: Sequence[str]) -> str:
    """O código sem a tag de envio de cada peça (dg1010.pi → dg1010; dg110.pi+a001.pi →
    dg110+a001; b001.12.sp → b001.12; a003 → a003). A régua de produto_regras.sku_base."""
    from app.services.produto_regras import sku_base

    return sku_base(_chave(sku), tags)


def produto_sem_tag(sku: str | None, tags: Sequence[str]) -> bool:
    """O código do produto não tem tag em nenhuma peça (é igual a ele mesmo sem tag)."""
    chave = _chave(sku)
    return bool(chave) and codigo_sem_tag(chave, tags) == chave and "" not in chave.split("+")


class IndiceSemTag:
    """Código sem tag → o ÚNICO produto ativo e sem tag com esse código exato.

    `produtos`: objetos com `.sku` e `.situacao` (models.Product). `fora`: os códigos "deleted" no
    cadastro do ERP (vinculo_manual.codigos_fora_do_automatico), em minúsculas. `tags`: a lista
    "Tag de envio" (sku_tag_envio.tags_de_envio)."""

    def __init__(self, produtos: Iterable[Any], fora: Iterable[str], tags: Sequence[str]):
        self.tags = list(tags)
        fora_set = {str(c or "").strip().lower() for c in fora}
        self._por_codigo: dict[str, list[Any]] = {}
        for p in produtos:
            if str(getattr(p, "situacao", "") or "").upper() != "A":
                continue
            chave = _chave(getattr(p, "sku", None))
            if not chave or chave in fora_set or not produto_sem_tag(chave, self.tags):
                continue
            self._por_codigo.setdefault(chave, []).append(p)
        self.ambiguos: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._por_codigo)

    def resolve(self, sku_anuncio: str | None) -> tuple[Any | None, str]:
        """→ (produto, motivo) com motivo ∈ {'match', 'not_found', 'ambiguo', 'sem_codigo'}."""
        chave = _chave(sku_anuncio)
        if not chave or "" in chave.split("+"):
            return None, "sem_codigo"
        base = codigo_sem_tag(chave, self.tags)
        if not base or "" in base.split("+"):
            return None, "sem_codigo"
        candidatos = self._por_codigo.get(base)
        if not candidatos:
            return None, "not_found"
        if len(candidatos) > 1:
            self.ambiguos[base] = self.ambiguos.get(base, 0) + 1
            return None, "ambiguo"
        return candidatos[0], "match"


async def indice_sem_tag(session: Any, produtos: Iterable[Any], fora: Iterable[str]):
    """O índice da regra nova, ou None com a chave DESLIGADA (aí nada muda em quem chama)."""
    if not ligado():
        return None
    from app.services.sku_tag_envio import tags_de_envio

    tags = [t for t in (await tags_de_envio(session) or []) if str(t or "").strip()]
    if not tags:
        # Sem a lista "Tag de envio" não dá para saber o que é produto sem tag: regra de hoje.
        return None
    return IndiceSemTag(produtos, fora, tags)
