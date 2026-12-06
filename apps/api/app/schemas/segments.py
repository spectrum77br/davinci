from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator


def _slugify(v: str) -> str:
    s = v.strip().lower()
    out = []
    prev_dash = False
    for ch in s:
        if ch.isalnum():
            out.append(ch)
            prev_dash = False
        elif ch in (" ", "-", "_", "/", "."):
            if not prev_dash and out:
                out.append("-")
                prev_dash = True
    return "".join(out).strip("-")


# migration 0488: o texto vai na observação da NF (infCpl) e na etiqueta, onde
# " | " separa uma DUIMP da outra (uma linha cada) — por isso "|" é recusado.
# 75 caracteres: o que cabe numa linha "DUIMP: …" da etiqueta de 10 cm na
# fonte mínima (5,5 pt), mesmo em MAIÚSCULAS (medido com _largura em 16/11).
DUIMP_PADRAO_MAX = 75
# A Helvetica da etiqueta só imprime Latin-1: o que o teclado/Mac troca sozinho
# (travessão, aspas curvas, reticências) vira o equivalente simples; o resto
# fora do Latin-1 (emoji etc.) é recusado — sairia "·" na etiqueta.
_TROCAS = str.maketrans({
    "\u2014": "-", "\u2013": "-", "\u2012": "-", "\u2212": "-",
    "\u201c": '"', "\u201d": '"', "\u201e": '"',
    "\u2018": "'", "\u2019": "'", "\u201a": "'",
    "\u2026": "...", "\u00a0": " ",
})


def _limpar_duimp_padrao(v: Any) -> str | None:
    """strip; vazio → None (apaga); "|", caractere que a etiqueta não imprime
    ou mais de 75 caracteres → erro."""
    if v is None:
        return None
    s = " ".join(str(v).translate(_TROCAS).split())
    if not s:
        return None
    if "|" in s:
        raise ValueError("duimp_padrao_sem_barra")
    if any(ord(c) > 0xFF or (ord(c) < 0x20) or (0x7F <= ord(c) < 0xA0) for c in s):
        raise ValueError("duimp_padrao_caractere_invalido")
    if len(s) > DUIMP_PADRAO_MAX:
        raise ValueError("duimp_padrao_muito_longo")
    return s

class SegmentCreate(BaseModel):
    # M-498 (05/12/2026): altura, largura, comprimento e peso saíram (aqui, no SegmentPatch e no
    # SegmentOut). Corpo que ainda os mande não é recusado: o pydantic descarta campo desconhecido
    # em silêncio (extra="ignore", o padrão) e nada é gravado.
    # M-537 (06/12/2026): a Margem Mín do segmento (`min_margin`) saiu do mesmo jeito (aqui, no
    # SegmentPatch e no SegmentOut): o corpo que ainda a mande é aceito e nada é gravado.
    name: str
    slug: str | None = None
    parent_id: UUID | None = None
    sort_order: int = 0
    active: bool = True
    duimp_padrao: str | None = None

    @field_validator("duimp_padrao", mode="before")
    @classmethod
    def _v_duimp_padrao(cls, v: Any) -> str | None:
        return _limpar_duimp_padrao(v)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v: Any) -> str:
        if v is None:
            raise ValueError("name_required")
        s = str(v).strip()
        if not s:
            raise ValueError("name_required")
        if len(s) > 128:
            raise ValueError("name_too_long")
        return s

    @field_validator("slug", mode="before")
    @classmethod
    def _v_slug(cls, v: Any) -> str | None:
        if v is None or v == "":
            return None
        s = _slugify(str(v))
        if not s:
            raise ValueError("slug_invalid")
        if len(s) > 128:
            raise ValueError("slug_too_long")
        return s


class SegmentPatch(BaseModel):
    name: str | None = None
    slug: str | None = None
    parent_id: UUID | None = None
    sort_order: int | None = None
    active: bool | None = None
    # M-498 e M-537: sem altura, largura, comprimento, peso e min_margin (ver o SegmentCreate).
    duimp_padrao: str | None = None

    @field_validator("duimp_padrao", mode="before")
    @classmethod
    def _v_duimp_padrao(cls, v: Any) -> str | None:
        return _limpar_duimp_padrao(v)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            raise ValueError("name_required")
        if len(s) > 128:
            raise ValueError("name_too_long")
        return s

    @field_validator("slug", mode="before")
    @classmethod
    def _v_slug(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = _slugify(str(v))
        if not s:
            raise ValueError("slug_invalid")
        if len(s) > 128:
            raise ValueError("slug_too_long")
        return s


class SegmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None
    parent_id: UUID | None
    name: str
    slug: str
    sort_order: int
    active: bool
    # M-537: sem min_margin (ver o SegmentCreate).
    # M-322 (migration 0552): a categoria de venda obedece à Margem mínima da conta (entra no
    # Custo total). Só a categoria de venda usa; nas outras linhas vem como está no banco (true).
    # Muda só pelo PATCH /api/produto-cadastros/categorias-venda/{id}: o POST e o PATCH daqui
    # não a recebem (o corpo com ela é ignorado; a nova nasce true).
    obedece_margem_minima: bool = True
    # M-498: sem altura, largura, comprimento e peso (ver o SegmentCreate).
    duimp_padrao: str | None = None
    # M-499 (05/12/2026): sem special_dates (a Condição Especial do segmento deixou de existir).
    created_at: datetime
    updated_at: datetime
    # M-153 (28/11/2026), etapa 1: a raiz de um centro de custo novo (marcado na caixinha "Tabela
    # de Preços") e os filhos dela. A tela Produtos os deixa fora do menu de segmento e do filtro,
    # e a Tabela de Preços abre o botão dele sem linhas (o servidor recusa gravá-los no produto e
    # na linha: services/centros_custo.recusar_fora_do_produto). Vem certo no GET /api/segments e
    # no /tree; nas respostas de criar/alterar um segmento vem falso.
    fora_do_produto: bool = False


class SegmentTreeNode(SegmentOut):
    children: list["SegmentTreeNode"] = []


SegmentTreeNode.model_rebuild()


__all__ = [
    "SegmentCreate",
    "SegmentOut",
    "SegmentPatch",
    "SegmentTreeNode",
]
