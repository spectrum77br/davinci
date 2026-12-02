"""Produtos 2 › Incluir › Copiar produto (M-230, servidor, 02/12/2026) — só administrador.

Pedido do dono: "opção de copiar, criar uma cópia (selecionar a tag, se trocar a tag troca o sku e
suas composições)". A cópia é um produto NOVO no cadastro (o Bling, enquanto ele manda no
cadastro), com a mesma numeração e outra tag de envio:

- Código novo: a numeração com a tag nova (`codigo_com_tag`: a001.cd + .us = a001.us; sem tag, como
  as malas, código + tag: b001.24 + .cd = b001.24.cd). Kit (produto com composição, mesmo o que o
  DaVinci tem como simples): peça por peça, no código e na composição, na mesma ordem e com as
  mesmas quantidades (dg002.pi+a001.pi + .cd = dg002.cd+a001.cd).
- Recusa sem criar nada, com o motivo e sem citar o Bling (`CopiaRecusadaError`): origem ou peça
  inativa, serviço ou sem número; tag igual ou fora do cadastro; código ou peça que termina em
  ponto + letras fora do cadastro ("A tag de a001.sa não está no cadastro."); código novo já usado
  ativo ou inativo, no DaVinci ou no cadastro ("Já existe a001.us." / "Já existe a001.us
  (inativo)." — o só excluído é criado mesmo assim, M-244); nova peça só inativa, ou sem número;
  peça que é kit ou repetida; código com "+" que, sem as tags, não bate com a composição.
  Consulta com erro nunca é "não existe": "Não consegui conferir agora. Tente de novo." A origem
  é lida pelo NÚMERO (o código pode repetir um excluído); na peça nova, vale a ativa.
- Simples: criado ativo, sem estoque, com nome, preço, categoria, fornecedor, custo e NCM da
  origem, lidos na hora; gravado no DaVinci com o número. Não vão GTIN/EAN, DUN, peso, descrição,
  imagens, listas de preço, anúncios nem vínculos.
- Kit: guarda o custo das peças, cria as que faltam, depois o kit (com a estrutura da origem e as
  peças novas) e regrava os custos das peças (o cadastro zera o custo da peça que entra num kit).
  Falha antes do kit: para, não apaga e responde "O kit não foi criado. Criado: … Falta: …
  Confira no catálogo." Custo que falhar: tenta de novo; se não der, só avisa.
- Nunca duas vezes: uma trava por código (o kit e as peças); "enviando" gravado ANTES de mandar
  (`produto_copias`); sem resposta, o código é procurado no cadastro — se surgiu agora, é desta
  cópia e vale aquele. A mesma chave da tela: pronta → o mesmo resultado; parada → continua de
  onde parou; rodando → "A cópia ainda está sendo feita. Tente de novo."; outro produto ou tag →
  recusa. Outra chave (a janela fechou e abriu) para o mesmo produto e tag de uma cópia que parou
  depois de criar (ou na dúvida) continua aquela: só ela tem os custos guardados e o que falta.
- Avisos: "[código] sem linha na Tabela de Preços." (a origem tem linha e a cópia não acha
  nenhuma pela regra do ERP — a mala, que casa pelo código inteiro) e "[código] já existe com outro
  nome: [nome]." (peça que já existia com nome diferente do da peça da origem).

Não usa product.clone, bling_product_create.py nem product_exists_by_sku. Não muda Importação,
Devoluções, troca de tag, anúncios, vínculos, Tabela de Preços nem estoque.

M-244 (02/12/2026, "Criar mesmo assim"): o código que só existe EXCLUÍDO no cadastro não recusa
mais — a cópia nasce com número novo e a linha antiga do DaVinci com esse código vira a dela (o
excluído fica como está no cadastro). Recusa só com ativo ("Já existe a001.us.") ou inativo ("Já
existe a001.us (inativo)."). Regras, a gravação única da linha, os anúncios antigos em estoque
virtual 0 e a prévia sem tag em services/produto_copiar_linha.py; a limpeza que parou no meio
termina sozinha (`terminar_limpezas`, worker).
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import BlingKitComponent, Integration, IntegrationPlatform, PricingProduct, Product
from app.models.produto_copia import ProdutoCopia
from app.services import produto_copiar_linha as linha_svc
from app.services.devolution_stock_return import _falha_sem_envio
from app.services.sku_tag_envio import (
    codigo_com_tag,
    numeracao_do_sku,
    tag_do_sku,
    tags_de_envio,
)

logger = structlog.get_logger()

# Minutos até a cópia aparecer no Produtos 2 (item 8): o ERP procura as cópias prontas na rodada
# rápida (a cada minuto) e traz o produto novo com a Categoria da origem
# (erp_local/service_loop.copy_follow); o produto chega ao DaVinci na hora (`gravar_no_davinci`) ou,
# se essa gravação falhar, pela leitura dos produtos novos (até 15 min). Sem o ERP adiantar, seria
# a leitura do catálogo de 1 hora (60).
PRAZO_MIN = 15

TAG_DE_HOJE = "tag de hoje"
JA_EXISTE = "já existe"
LIVRE = "livre"

RODANDO, PRONTA, PARADA = "rodando", "pronta", "parada"
PENDENTE, ENVIANDO, OK, FALHOU = "pendente", "enviando", "ok", "falhou"
# M-244: a linha antiga do excluído (presa do "enviando" até a gravação única) e os anúncios dela.
LIMPEZA_PENDENTE, LIMPEZA_FEITA = "pendente", "feita"
VINCULOS_ZERADOS, VINCULOS_RESTAURADOS = "zerados", "restaurados"
SIMPLES, PECA, KIT = "simples", "peca", "kit"

MSG_CONFERIR = "Não consegui conferir agora. Tente de novo."
MSG_RODANDO = "A cópia ainda está sendo feita. Tente de novo."
MSG_NAO_CRIADA = "A cópia não foi criada. Tente de novo."
MSG_OUTRA_COPIA = "Esta janela já fez outra cópia. Feche e abra de novo."
MSG_ESCOLHA_TAG = "Escolha a nova tag de envio."
MSG_CHAVE = "Chave da tela ausente."

# O cadastro pode criar e responder erro (como no PATCH da troca de tag, casos 300334/298826):
# sem resposta, o código é procurado; se ainda não apareceu, espera este tempo antes de mandar de
# novo (antes disso: "A cópia ainda está sendo feita").
ESPERA_DUVIDA = timedelta(minutes=3)

# A estrutura do kit novo quando a origem não diz (a mesma da Importação, bling_kit_create).
_TIPO_ESTOQUE = "V"
_LANCAMENTO = "M"


# A peça que termina em ponto + letras tem tag; ponto + números é numeração (b001.24, a voltagem
# uaf001m1.110).
_TAG_DE_LETRAS = re.compile(r"\.[a-z]+$")


class CopiaRecusadaError(Exception):
    """Nada foi criado (ou a cópia parou): a mensagem vai para a tela como veio."""

    def __init__(self, code: str, message: str, status: int = 422):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(code)


def _recusa(message: str, code: str = "recusa", status: int = 422) -> CopiaRecusadaError:
    return CopiaRecusadaError(code, message, status)


def _conferir_depois() -> CopiaRecusadaError:
    return CopiaRecusadaError("conferir", MSG_CONFERIR, 409)


def _rodando() -> CopiaRecusadaError:
    return CopiaRecusadaError("em_andamento", MSG_RODANDO, 409)


def norm(sku: Any) -> str:
    return str(sku or "").strip().lower()


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _letra(v: Any) -> str:
    return str(v or "").strip().upper()[:1]


def _decimal(v: Any) -> Decimal | None:
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


def _numero(d: Decimal | None) -> int | float | None:
    """1.0000 → 1; 1.5 → 1.5 (a quantidade como a tela mostra)."""
    if d is None:
        return None
    return int(d) if d == d.to_integral_value() else float(d)


def _nome_igual(a: Any, b: Any) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


# ── Tags e código novo ────────────────────────────────────────────────────


def tag_escolhida(bruta: str | None, tags: list[str]) -> str:
    """ ".us", "us" ou ".US" → ".us" (a da lista Tag de envio); fora da lista recusa."""
    b = str(bruta or "").strip().lower().lstrip(".")
    if not b:
        raise _recusa(MSG_ESCOLHA_TAG, "tag")
    t = next((t for t in tags if t.lstrip(".") == b), None)
    if t is None:
        raise _recusa(f"A tag .{b} não está no cadastro.", "tag")
    return t


def conferir_tags(codigo: str, tags: list[str]) -> None:
    """Cada peça do código que termina em ponto + letras tem de terminar numa tag do cadastro."""
    for p in str(codigo or "").split("+"):
        p = p.strip()
        if _TAG_DE_LETRAS.search(p.lower()) and tag_do_sku(p, tags) is None:
            raise _recusa(f"A tag de {p} não está no cadastro.", "tag")


def codigo_novo(codigo: str, tag: str, tags: list[str]) -> str:
    """Peça por peça: dg002.pi+a001.pi + .cd → dg002.cd+a001.cd; a001.cd + .us → a001.us."""
    return "+".join(codigo_com_tag(p.strip(), tag, tags) for p in str(codigo or "").split("+"))


# ── O que a tela vê sem consultar o cadastro ─────────────────────────────


async def origem_no_davinci(session: AsyncSession, sku: str) -> Product:
    """O produto a copiar no DaVinci: ativo e com número (o ativo vence o inativo do mesmo
    código)."""
    k = norm(sku)
    rows = (
        (await session.execute(select(Product).where(func.lower(func.btrim(Product.sku)) == k)))
        .scalars()
        .all()
    )
    if not rows:
        raise _recusa(f"Não existe {str(sku).strip()}.", "nao_existe")
    ativos = [p for p in rows if (_letra(p.situacao) or "A") == "A"]
    if not ativos:
        excluido = all(_letra(p.situacao) == "E" for p in rows)
        raise _recusa(
            f"{rows[0].sku.strip()} está {'excluído' if excluido else 'inativo'}.", "origem"
        )
    com_numero = [p for p in ativos if p.bling_product_id]
    if not com_numero:
        raise _recusa(f"{ativos[0].sku.strip()} não tem número.", "origem")
    return com_numero[0]


async def lista_de_tags(
    session: AsyncSession, codigo: str, tags: list[str], cliente: Any = None
) -> list[dict]:
    """Cadastros › Tag de envio, A–Z: o código com cada tag e se é a "tag de hoje" (o mesmo
    código), se "já existe" ou se está "livre". M-244 item 5: sem linha ou só linha excluída,
    "livre"; linha ativa, "já existe" (sem consultar); linha inativa ou vazia, conferida no
    cadastro (até 6 códigos, até 5 s; sem resposta, "livre") — `cliente()` dá o cliente."""
    novos = {t: codigo_novo(codigo, t, tags) for t in tags}
    situacoes = await linha_svc.situacao_das_tags(session, novos, codigo, cliente)
    return [{"tag": t, "codigo": novos[t], "situacao": situacoes[t]} for t in sorted(tags)]


# ── Leitura do cadastro (sempre na hora) ─────────────────────────────────


async def _ler(client: Any, pid: Any) -> dict:
    """O produto pelo número. Erro na consulta (ou resposta de outro produto) = não deu para
    conferir, nunca "não existe"."""
    n = _int(pid)
    try:
        raw = await client.get_product(int(n))
    except Exception as exc:  # noqa: BLE001
        logger.warning("produto_copiar_leitura_falhou", pid=pid, erro=str(exc)[:200])
        raise _conferir_depois() from exc
    if not isinstance(raw, dict) or _int(raw.get("id")) != n:
        logger.warning("produto_copiar_leitura_estranha", pid=pid)
        raise _conferir_depois()
    return raw


async def _com_codigo(client: Any, codigo: str) -> list[dict]:
    """Os produtos do cadastro com exatamente este código, em qualquer situação
    (`produtos_com_codigo`: erro na consulta sobe)."""
    try:
        return list(await client.produtos_com_codigo(codigo))
    except Exception as exc:  # noqa: BLE001
        logger.warning("produto_copiar_consulta_falhou", codigo=codigo, erro=str(exc)[:200])
        raise _conferir_depois() from exc


def _componentes(raw: dict) -> list[tuple[int, Decimal]]:
    est = raw.get("estrutura") or {}
    comps = est.get("componentes") if isinstance(est, dict) else None
    out: list[tuple[int, Decimal]] = []
    for c in comps or []:
        if not isinstance(c, dict):
            continue
        pid = _int((c.get("produto") or {}).get("id"))
        if pid:
            q = _decimal(c.get("quantidade"))
            out.append((pid, q if q is not None and q > 0 else Decimal(1)))
    return out


def _custo(raw: dict) -> Decimal | None:
    """O custo no detalhe por número mora em `fornecedor.precoCusto` (o da raiz, se vier)."""
    bruto = raw.get("precoCusto")
    forn = raw.get("fornecedor")
    if bruto in (None, "") and isinstance(forn, dict):
        bruto = forn.get("precoCusto")
    d = _decimal(bruto)
    return d if d is not None and d > 0 else None


def _fornecedor(raw: dict) -> int | None:
    forn = raw.get("fornecedor")
    contato = forn.get("contato") if isinstance(forn, dict) else None
    cid = _int((contato or {}).get("id")) if isinstance(contato, dict) else None
    return cid if cid and cid > 0 else None


def _corpo(raw: dict, codigo: str, formato: str) -> dict:
    """O que vai no cadastro novo: nome, código, ativo, formato, preço, categoria e NCM da
    origem. Sem estoque, GTIN/EAN, DUN, peso, descrição, imagens."""
    body: dict[str, Any] = {
        "nome": str(raw.get("nome") or codigo).strip(),
        "codigo": codigo,
        "tipo": "P",
        "situacao": "A",
        "formato": formato,
    }
    preco = _decimal(raw.get("preco"))
    if preco is not None and preco >= 0:
        body["preco"] = float(preco)
    cat = (
        _int((raw.get("categoria") or {}).get("id"))
        if isinstance(raw.get("categoria"), dict)
        else None
    )
    if cat and cat > 0:
        body["categoria"] = {"id": cat}
    trib = raw.get("tributacao")
    ncm = str((trib or {}).get("ncm") or "").strip() if isinstance(trib, dict) else ""
    if ncm:
        body["tributacao"] = {"ncm": ncm}
    return body


def _conferir_produto(raw: dict, codigo: str, *, peca: bool) -> None:
    sit = _letra(raw.get("situacao"))
    if sit and sit != "A":
        raise _recusa(f"{codigo} está {'excluído' if sit == 'E' else 'inativo'}.", "origem")
    if _letra(raw.get("tipo")) == "S":
        raise _recusa(f"{codigo} é serviço.", "origem")
    if _letra(raw.get("formato")) == "V":
        raise _recusa(f"{codigo} tem variações.", "origem")
    if peca and (_letra(raw.get("formato")) == "E" or _componentes(raw)):
        raise _recusa(f"A peça {codigo} é kit.", "peca")


def _ja_existe(recusa: tuple[str, str]) -> CopiaRecusadaError:
    """M-244 item 2: ativo, "Já existe a001.us."; inativo, "Já existe a001.us (inativo)"."""
    return _recusa(linha_svc.mensagem_ja_existe(recusa), "ja_existe", 409)


async def _conferir_livre(session: AsyncSession, client: Any, codigo: str) -> str:
    """M-244 itens 1 a 3: o código novo sempre conferido no cadastro; nenhum ou só excluído,
    pode criar. Recusa com ativo ou inativo, lá ou numa linha do DaVinci que não é do excluído;
    erro na consulta, "Não consegui conferir agora". Devolve o código a criar: o da linha antiga,
    como está gravado (maiúscula conta), ou o calculado."""
    linhas = await linha_svc.linhas_do_codigo(session, codigo)
    la = await _com_codigo(client, codigo)
    av = linha_svc.avaliar(codigo, linhas, la)
    if av.recusa:
        raise _ja_existe(av.recusa)
    if av.antigas:
        return linha_svc.escolher(codigo, av.antigas, av.excluidos).sku.strip()
    return codigo


# ── Linha da Tabela de Preços (regra do ERP) ─────────────────────────────


async def _indice_linhas(session: AsyncSession) -> set[str]:
    """Os códigos que alguma linha da Tabela de Preços lista (erp_local/price_table.index)."""
    out: set[str] = set()
    for (sku,) in (await session.execute(select(PricingProduct.sku))).all():
        out.update(c.strip().lower() for c in str(sku or "").split(",") if c.strip())
    return out


def _tem_linha(indice: set[str], sku: str) -> bool:
    """A regra do ERP (erp_local/price_table._line_code): o código inteiro, o código antes do "+"
    ou a família (dg053.sp → dg053). A mala casa pelo código inteiro: b001.24 tem linha,
    b001.24.cd não."""
    inteiro = norm(sku)
    antes = inteiro.split("+")[0].strip()
    familia = antes.split(".")[0].strip()
    return inteiro in indice or antes in indice or familia in indice


# ── O plano (a conferência completa, com o cadastro) ─────────────────────


@dataclass
class PecaPlano:
    hoje: str
    hoje_id: int
    quantidade: Decimal
    nova: str
    hoje_raw: dict = field(repr=False, default_factory=dict)
    existe: bool = False
    nova_id: int | None = None
    corpo: dict | None = None
    fornecedor_id: int | None = None
    custo: Decimal | None = None
    segment_id: str | None = None


@dataclass
class Plano:
    origem: str
    origem_id: int
    nome: str
    tag: str
    codigo: str
    kit: bool
    corpo: dict
    fornecedor_id: int | None
    custo: Decimal | None
    segment_id: str | None
    tipo_estoque: str = _TIPO_ESTOQUE
    lancamento: str = _LANCAMENTO
    pecas: list[PecaPlano] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    def pecas_tela(self) -> list[dict]:
        return [
            {
                "hoje": p.hoje,
                "nova": p.nova,
                "quantidade": _numero(p.quantidade),
                "existe": p.existe,
            }
            for p in self.pecas
        ]

    def chaves(self) -> list[str]:
        """Os códigos que a trava segura: o kit (ou o simples) e as peças."""
        return sorted({norm(self.codigo), *(norm(p.nova) for p in self.pecas)})


async def planejar(
    session: AsyncSession, client: Any, origem: Product, tags: list[str], tag_bruta: str | None
) -> Plano:
    """Confere tudo, lendo o cadastro na hora. Não grava nada. Recusa = `CopiaRecusadaError`."""
    codigo_origem = origem.sku.strip()
    tag = tag_escolhida(tag_bruta, tags)
    conferir_tags(codigo_origem, tags)
    codigo = codigo_novo(codigo_origem, tag, tags)
    if norm(codigo) == norm(codigo_origem):
        raise _recusa(f"O produto já está na tag .{tag.lstrip('.')}. Escolha outra.", "tag")

    # A origem pelo número: o código pode repetir um excluído (dg002.pi).
    raw = await _ler(client, origem.bling_product_id)
    if norm(raw.get("codigo")) != norm(codigo_origem):
        # O código mudou no cadastro e o DaVinci ainda não acompanhou: confere depois.
        logger.warning(
            "produto_copiar_codigo_divergente", davinci=codigo_origem, cadastro=raw.get("codigo")
        )
        raise _conferir_depois()
    _conferir_produto(raw, codigo_origem, peca=False)
    comps = _componentes(raw)
    kit = bool(comps) or _letra(raw.get("formato")) == "E"
    if kit and not comps:
        raise _recusa(f"{codigo_origem} está sem composição.", "origem")
    if "+" in codigo_origem and not comps:
        raise _recusa(f"O código {codigo_origem} não bate com a composição.", "origem")

    est = raw.get("estrutura") if isinstance(raw.get("estrutura"), dict) else {}
    plano = Plano(
        origem=codigo_origem,
        origem_id=int(origem.bling_product_id),
        nome=str(raw.get("nome") or origem.name or "").strip(),
        tag=tag,
        codigo=codigo,
        kit=kit,
        corpo=_corpo(raw, codigo, "E" if kit else "S"),
        fornecedor_id=_fornecedor(raw),
        custo=_custo(raw),
        segment_id=str(origem.segment_id) if origem.segment_id else None,
        tipo_estoque=str((est or {}).get("tipoEstoque") or _TIPO_ESTOQUE),
        lancamento=str((est or {}).get("lancamentoEstoque") or _LANCAMENTO),
    )

    segmentos: dict[int, Any] = {}
    if kit:
        vistos: dict[int, str] = {}
        novas: set[str] = set()
        for pid, qtd in comps:
            if pid in vistos:
                raise _recusa(f"A peça {vistos[pid]} está repetida.", "peca")
            praw = await _ler(client, pid)
            pc = str(praw.get("codigo") or "").strip()
            vistos[pid] = pc
            conferir_tags(pc, tags)
            _conferir_produto(praw, pc, peca=True)
            nova = codigo_com_tag(pc, tag, tags)
            if norm(nova) in novas:
                raise _recusa(f"A peça {nova} está repetida.", "peca")
            novas.add(norm(nova))
            plano.pecas.append(
                PecaPlano(hoje=pc, hoje_id=pid, quantidade=qtd, nova=nova, hoje_raw=praw)
            )
        if "+" in codigo_origem:
            do_codigo = Counter(numeracao_do_sku(p, tags) for p in codigo_origem.split("+"))
            da_composicao = Counter(numeracao_do_sku(p.hoje, tags) for p in plano.pecas)
            if do_codigo != da_composicao:
                raise _recusa(f"O código {codigo_origem} não bate com a composição.", "origem")
        segmentos = {
            int(bid): seg
            for bid, seg in (
                await session.execute(
                    select(Product.bling_product_id, Product.segment_id).where(
                        Product.bling_product_id.in_([p.hoje_id for p in plano.pecas]),
                        Product.segment_id.is_not(None),
                    )
                )
            ).all()
        }

    # O código novo (M-244): nenhum ou só excluído no cadastro; a linha do excluído não recusa.
    codigo = await _conferir_livre(session, client, codigo)
    plano.codigo = codigo
    plano.corpo["codigo"] = codigo

    avisos_nome: list[str] = []
    for p in plano.pecas:
        aqui = await linha_svc.linhas_do_codigo(session, p.nova)
        la = await _com_codigo(client, p.nova)
        ativos = [a for a in la if (_letra(a.get("situacao")) or "A") == "A"]
        if ativos:
            # Na peça vale a ativa (a do mesmo número do DaVinci, se houver) — o número da
            # consulta, nunca o da linha.
            ids_aqui = {ln.bling_id for ln in aqui if ln.bling_id}
            escolhida = next((a for a in ativos if _int(a.get("id")) in ids_aqui), ativos[0])
            nraw = await _ler(client, escolhida.get("id"))
            _conferir_produto(nraw, p.nova, peca=True)
            p.existe, p.nova_id = True, int(nraw["id"])
            p.custo, p.fornecedor_id = _custo(nraw), _fornecedor(nraw)
            nome = str(nraw.get("nome") or "").strip()
            if nome and not _nome_igual(nome, p.hoje_raw.get("nome")):
                avisos_nome.append(f"{p.nova} já existe com outro nome: {nome}.")
            continue
        # M-244 item 4: inativa sem ativa, recusa; só excluída (ou nenhuma), "será criada".
        if any(_letra(a.get("situacao")) == "I" for a in la):
            raise _recusa(f"{p.nova} está inativo.", "peca")
        av = linha_svc.avaliar(p.nova, aqui, la)
        if av.outras:
            letras = {linha_svc.para_recusa(ln.situacao) for ln in av.outras}
            if "A" in letras:
                raise _recusa(f"{p.nova} não tem número.", "peca")
            raise _recusa(f"{p.nova} está inativo.", "peca")
        if av.antigas:
            p.nova = linha_svc.escolher(p.nova, av.antigas, av.excluidos).sku.strip()
        p.existe = False
        p.corpo = _corpo(p.hoje_raw, p.nova, "S")
        p.custo, p.fornecedor_id = _custo(p.hoje_raw), _fornecedor(p.hoje_raw)
        seg = segmentos.get(p.hoje_id)
        p.segment_id = str(seg) if seg else None

    indice = await _indice_linhas(session)
    pares = [(plano.origem, plano.codigo)] + [(p.hoje, p.nova) for p in plano.pecas if not p.existe]
    plano.avisos = [
        f"{depois} sem linha na Tabela de Preços."
        for antes, depois in pares
        if _tem_linha(indice, antes) and not _tem_linha(indice, depois)
    ] + avisos_nome
    return plano


# ── Prévia ────────────────────────────────────────────────────────────────


async def previa(session: AsyncSession, conexao_factory: Any, sku: str, tag: str | None) -> dict:
    """POST /previa: sem tag, só o DaVinci (a lista de tags); com tag, a conferência inteira, com
    o cadastro. Não grava nada."""
    tags = await tags_de_envio(session)
    origem = await origem_no_davinci(session, sku)
    codigo_origem = origem.sku.strip()
    conferir_tags(codigo_origem, tags)

    async def cliente() -> Any:
        return (await conexao_factory()).client

    out: dict[str, Any] = {
        "sku": codigo_origem,
        "nome": origem.name,
        "prazo_min": PRAZO_MIN,
        # M-244 item 5: só as linhas inativas ou vazias são conferidas no cadastro.
        "tags": await lista_de_tags(session, codigo_origem, tags, cliente),
    }
    if not str(tag or "").strip():
        return out
    conexao = await conexao_factory()
    plano = await planejar(session, conexao.client, origem, tags, tag)
    out.update(
        {
            "tag": plano.tag,
            "codigo": plano.codigo,
            "kit": plano.kit,
            # Só no kit (a composição com a nova tag).
            "pecas": plano.pecas_tela() if plano.kit else None,
            "avisos": plano.avisos,
        }
    )
    return out


# ── Execução ──────────────────────────────────────────────────────────────


@dataclass
class Conexao:
    client: Any
    user_id: UUID | None
    integration_id: UUID | None


async def obter_conexao(session: AsyncSession) -> Conexao | None:
    """O cliente do cadastro e o dono da integração (o produto novo no DaVinci fica com ele, como
    na Importação). A mesma integração de `devolution_stock_return._get_bling_client`, com a
    renovação do token como no atendimento (`clientes.cliente_da_integracao`): o token novo é
    gravado pelo próprio cliente numa sessão dele (`_persist_bling_creds`) e só espelhado na
    integração desta sessão (sem marcá-la como alterada, sem commit aqui); e a renovação é
    blindada (`blindar_renovacao`): o teto de 5 s da prévia sem tag corta a consulta, nunca a
    renovação no meio (o cadastro troca o refresh token a cada renovação; perdido o novo, a
    integração trancaria)."""
    from sqlalchemy.orm.attributes import set_committed_value

    from app.security.cipher import decrypt_json, encrypt_json
    from app.services.atendimento.clientes import blindar_renovacao
    from app.services.marketplaces.bling import BlingClient

    integ = (
        await session.execute(
            select(Integration).where(Integration.platform == IntegrationPlatform.BLING).limit(1)
        )
    ).scalar_one_or_none()
    if integ is None:
        return None

    async def _espelhar(novas: dict) -> None:
        set_committed_value(integ, "credentials", encrypt_json(novas))
        exp = novas.get("expires_at")
        if exp:
            set_committed_value(integ, "token_expires_at", datetime.fromtimestamp(int(exp), tz=UTC))

    client = BlingClient(
        decrypt_json(integ.credentials), on_token_refresh=_espelhar, integration_id=integ.id
    )
    blindar_renovacao(client, integ.id)
    return Conexao(client=client, user_id=integ.user_id, integration_id=integ.id)


async def por_idem(session: AsyncSession, idem_key: str) -> ProdutoCopia | None:
    return (
        await session.execute(
            select(ProdutoCopia)
            .where(ProdutoCopia.idem_key == idem_key)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


@asynccontextmanager
async def _travas(chaves: list[str]):
    """Uma cópia por código (o kit e as peças) — clique repetido, aba repetida ou outro kit que
    cria a mesma peça. Não espera: ocupado = "A cópia ainda está sendo feita"."""
    async with session_scope() as s:
        pegas: list[str] = []
        livre = True
        try:
            for k in sorted(set(chaves)):
                ok = (
                    await s.execute(
                        text("SELECT pg_try_advisory_lock(hashtext(:k))"),
                        {"k": "produto_copia:" + k},
                    )
                ).scalar()
                if not ok:
                    livre = False
                    break
                pegas.append(k)
            yield livre
        finally:
            for k in pegas:
                await s.execute(
                    text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": "produto_copia:" + k}
                )


def _agora() -> datetime:
    return datetime.now(UTC)


def _quando(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _passos_do_plano(plano: Plano) -> list[dict]:
    passos: list[dict] = []
    for p in plano.pecas:
        if p.existe:
            continue
        passos.append(
            {
                "tipo": PECA,
                "codigo": p.nova,
                "chave": norm(p.nova),
                "origem": p.hoje,
                "estado": PENDENTE,
                "bling_id": None,
                "enviado_em": None,
                "criado": False,
                "corpo": p.corpo,
                "fornecedor_id": p.fornecedor_id,
                "custo": str(p.custo) if p.custo is not None else None,
                "segment_id": p.segment_id,
            }
        )
    principal = {
        "tipo": KIT if plano.kit else SIMPLES,
        "codigo": plano.codigo,
        "chave": norm(plano.codigo),
        "origem": plano.origem,
        "estado": PENDENTE,
        "bling_id": None,
        "enviado_em": None,
        "criado": False,
        "corpo": plano.corpo,
        "fornecedor_id": plano.fornecedor_id,
        "custo": str(plano.custo) if plano.custo is not None else None,
        "segment_id": plano.segment_id,
    }
    if plano.kit:
        principal["estrutura"] = {
            "tipoEstoque": plano.tipo_estoque,
            "lancamentoEstoque": plano.lancamento,
            "componentes": [
                {"codigo": p.nova, "quantidade": str(p.quantidade)} for p in plano.pecas
            ],
        }
    passos.append(principal)
    return passos


def _pecas_do_plano(plano: Plano) -> list[dict]:
    return [
        {
            "hoje": p.hoje,
            "hoje_id": p.hoje_id,
            "nova": p.nova,
            "chave": norm(p.nova),
            "quantidade": str(p.quantidade),
            "existe": p.existe,
            "bling_id": p.nova_id,
        }
        for p in plano.pecas
    ]


def _custos_do_plano(plano: Plano) -> list[dict]:
    """O custo de cada peça do kit novo guardado ANTES do kit: a que já existe, com o que ela tem
    hoje; a que vai ser criada, com o da peça da origem."""
    return [
        {
            "codigo": p.nova,
            "chave": norm(p.nova),
            "fornecedor_id": p.fornecedor_id,
            "custo": str(p.custo) if p.custo is not None else None,
        }
        for p in plano.pecas
    ]


class _ParadaError(Exception):
    """A execução parou: `recusa` vai para a tela; a cópia fica "parada"."""

    def __init__(self, recusa: CopiaRecusadaError):
        self.recusa = recusa
        super().__init__(recusa.code)


class _Execucao:
    def __init__(self, copia: ProdutoCopia, conexao: Conexao):
        self.id = copia.id
        self.codigo = copia.codigo
        self.criado_por = copia.criado_por
        self.passos: list[dict] = copy.deepcopy(list(copia.codigos or []))
        self.pecas: list[dict] = copy.deepcopy(list(copia.pecas or []))
        self.custos: list[dict] = copy.deepcopy(list(copia.custos or []))
        self.falhas: list[dict] = copy.deepcopy(list(copia.falhas or []))
        self.avisos: list[str] = list(copia.avisos or [])
        self.conexao = conexao
        self.client = conexao.client

    @property
    def kit(self) -> bool:
        return any(p["tipo"] == KIT for p in self.passos)

    async def salvar(self, **campos: Any) -> None:
        async with session_scope() as s:
            await self._gravar(s, **campos)

    async def _gravar(self, s: AsyncSession, **campos: Any) -> None:
        """O estado da cópia, dentro da transação de quem chama (a gravação única da M-244 junta
        a linha, os anúncios e o passo)."""
        c = await s.get(ProdutoCopia, self.id)
        c.codigos = copy.deepcopy(self.passos)
        c.falhas = copy.deepcopy(self.falhas)
        c.avisos = list(self.avisos)
        c.codigo = self.codigo
        c.linhas_antigas = self.linhas_pendentes()
        for k, v in campos.items():
            setattr(c, k, v)

    def linhas_pendentes(self) -> list[UUID]:
        """M-244: as linhas do DaVinci que esta cópia reaproveita e ainda não limpou."""
        return [
            UUID(p["linha"]["id"])
            for p in self.passos
            if p.get("limpeza") == LIMPEZA_PENDENTE and p.get("linha")
        ]

    def falha(self, codigo: str, oque: str, erro: Any) -> None:
        self.falhas.append(
            {"codigo": codigo, "oque": oque, "erro": str(erro)[:300], "em": _agora().isoformat()}
        )

    def avisar(self, texto: str) -> None:
        if texto not in self.avisos:
            self.avisos.append(texto)

    def pecas_criadas(self) -> list[str]:
        return [p["codigo"] for p in self.passos if p["tipo"] == PECA and p.get("criado")]

    def resultado(self) -> dict:
        return {
            "codigo": self.codigo,
            "pecas_criadas": self.pecas_criadas(),
            "avisos": list(self.avisos),
            "prazo_min": PRAZO_MIN,
        }

    def mensagem_parada(self, recusa: CopiaRecusadaError) -> CopiaRecusadaError:
        """Kit que parou antes de ser criado: o que foi criado e o que falta. Código mandado sem
        resposta e a consulta com erro na volta: pode já existir, então não é "não foi criado" —
        "ainda sendo feita" (a tela repete com a mesma chave)."""
        if recusa.code == "conferir" and any(p["estado"] == ENVIANDO for p in self.passos):
            return _rodando()
        if recusa.code == "em_andamento" or not self.kit:
            return recusa
        criados = self.pecas_criadas()
        falta = [p["codigo"] for p in self.passos if p["estado"] != OK]
        partes = ["O kit não foi criado."]
        if criados:
            partes.append(f"Criado: {', '.join(criados)}.")
        partes.append(f"Falta: {', '.join(falta)}.")
        partes.append("Confira no catálogo.")
        return _recusa(" ".join(partes), "kit_nao_criado", 409)

    # — um código ———————————————————————————————————————————————

    async def _duvida_de_outra_copia(self, chave: str) -> bool:
        """Outra cópia mandou este código há pouco e ficou sem resposta: ainda pode aparecer."""
        limite = _agora() - ESPERA_DUVIDA
        async with session_scope() as s:
            rows = (
                await s.execute(
                    select(ProdutoCopia.codigos).where(
                        ProdutoCopia.id != self.id,
                        ProdutoCopia.estado != PRONTA,
                        ProdutoCopia.updated_at >= limite,
                    )
                )
            ).scalars()
            for passos in rows:
                for p in passos or []:
                    quando = _quando(p.get("enviado_em"))
                    if (
                        p.get("chave") == chave
                        and p.get("estado") == ENVIANDO
                        and quando is not None
                        and quando >= limite
                    ):
                        return True
        return False

    async def _adotar(self, passo: dict, achados: list[dict]) -> bool:
        """Sem resposta: o código surgiu agora no cadastro → é desta cópia. M-244 item 9: só um
        número NOVO (ativo e fora dos que o código já tinha no "enviando"), nunca o excluído."""
        antes = {int(n) for n in passo.get("numeros_antes") or []}
        novos = [
            a
            for a in achados
            if (_letra(a.get("situacao")) or "A") == "A" and (_int(a.get("id")) or 0) not in antes
        ]
        if not novos:
            return False
        escolhido = max(novos, key=lambda a: _int(a.get("id")) or 0)
        antes_do_passo = copy.deepcopy(passo)
        try:
            passo.update(
                estado=OK,
                bling_id=int(escolhido["id"]),
                criado=True,
                duvida=False,
                concluido_em=_agora().isoformat(),
            )
            async with session_scope() as s:
                if passo.get("linha") and passo.get("limpeza") != LIMPEZA_FEITA:
                    # Nasceu e há linha antiga: ela fica presa (fora de kit, Transferir e
                    # entrada) até a gravação única, que o robô termina se esta parar.
                    if passo.get("vinculos_estado") == VINCULOS_RESTAURADOS:
                        # Os anúncios tinham voltado (parecia não ter nascido): 0 de novo.
                        await self._zerar_de_novo(s, passo)
                    passo["limpeza"] = LIMPEZA_PENDENTE
                await self._gravar(s)
        except Exception:
            # A gravação caiu: o passo volta ao que era (nada disso foi gravado).
            passo.clear()
            passo.update(antes_do_passo)
            raise
        logger.info("produto_copiar_surgiu", codigo=passo["codigo"], bling_id=passo["bling_id"])
        return True

    async def _zerar_de_novo(self, s: AsyncSession, passo: dict) -> None:
        """Os anúncios da linha antiga em estoque virtual 0 de novo (tinham voltado como estavam),
        na transação de quem chama; o "como estava" guardado no primeiro "enviando" vale."""
        agora = _agora()
        passo["vinculos"] = await linha_svc.zerar_vinculos(
            s,
            UUID(passo["linha"]["id"]),
            registros=passo.get("vinculos") or [],
            por=self.criado_por,
            em=agora,
        )
        passo["vinculos_em"] = agora.isoformat()
        passo["vinculos_estado"] = VINCULOS_ZERADOS

    async def _corpo_para_mandar(self, passo: dict) -> dict:
        body = copy.deepcopy(passo["corpo"])
        if passo["tipo"] == KIT:
            ids = self.ids_das_pecas()
            comps = []
            for c in passo["estrutura"]["componentes"]:
                pid = ids.get(norm(c["codigo"]))
                if not pid:
                    raise _ParadaError(_conferir_depois())
                comps.append(
                    {"produto": {"id": int(pid)}, "quantidade": float(Decimal(c["quantidade"]))}
                )
            body["estrutura"] = {
                "tipoEstoque": passo["estrutura"]["tipoEstoque"],
                "lancamentoEstoque": passo["estrutura"]["lancamentoEstoque"],
                "componentes": comps,
            }
        return body

    def ids_das_pecas(self) -> dict[str, int]:
        ids = {p["chave"]: int(p["bling_id"]) for p in self.pecas if p.get("bling_id")}
        for p in self.passos:
            if p["tipo"] == PECA and p.get("bling_id"):
                ids[p["chave"]] = int(p["bling_id"])
        return ids

    async def garantir_criado(self, passo: dict) -> None:
        """Cria UM código no cadastro, sem nunca mandar duas vezes. Levanta `_ParadaError`."""
        codigo, chave = passo["codigo"], passo["chave"]
        try:
            achados = await _com_codigo(self.client, codigo)
        except CopiaRecusadaError as r:
            raise _ParadaError(r) from None
        if passo["estado"] == ENVIANDO or passo.get("duvida"):
            # Mandado antes, sem resposta: o número novo que surgiu agora é desta cópia (a
            # repetição procura esse número antes de recusar).
            if await self._adotar(passo, achados):
                return
        if passo["estado"] == ENVIANDO:
            quando = _quando(passo.get("enviado_em"))
            if quando is not None and _agora() - quando < ESPERA_DUVIDA:
                raise _ParadaError(_rodando())
            # Passou o tempo e não apareceu: não foi criado — manda de novo.
        # M-244 itens 1 a 3: ativo ou inativo recusa; só excluído (e a linha dele) não.
        async with session_scope() as s:
            aqui = await linha_svc.linhas_do_codigo(s, codigo)
        av = linha_svc.avaliar(codigo, aqui, achados)
        if av.recusa:
            raise _ParadaError(_ja_existe(av.recusa))
        if await self._duvida_de_outra_copia(chave):
            raise _ParadaError(_rodando())

        linha = self._linha_antiga(passo, av)
        if linha is not None:
            # O código da cópia é o da linha, como está gravado (maiúscula conta).
            passo["codigo"] = codigo = linha.sku.strip()
            if passo is self.passos[-1]:
                self.codigo = codigo
        body = await self._corpo_para_mandar(passo)
        body["codigo"] = passo["codigo"]
        # "enviando" gravado ANTES de mandar, com os números que o código já tinha (até
        # excluídos) e, havendo linha antiga, como ela estava e os anúncios dela em estoque
        # virtual 0 — tudo numa gravação.
        agora = _agora()
        passo.update(
            estado=ENVIANDO,
            enviado_em=agora.isoformat(),
            numeros_antes=sorted(
                {int(n) for n in passo.get("numeros_antes") or []}
                | {i for a in achados if (i := _int(a.get("id")))}
            ),
        )
        async with session_scope() as s:
            if linha is not None:
                await self._prender_linha(s, passo, linha, agora)
            await self._gravar(s)
        try:
            r = await self.client._request("POST", "/produtos", json=body, repetir_503=False)  # noqa: SLF001
            r.raise_for_status()
            novo_id = _int(((r.json() or {}).get("data") or {}).get("id"))
            if not novo_id:
                raise RuntimeError("cadastro_sem_id")
        except Exception as exc:  # noqa: BLE001 — classificado abaixo
            logger.warning("produto_copiar_envio_erro", codigo=codigo, erro=str(exc)[:200])
            self.falha(codigo, "criar", _texto_erro(exc))
            if _recusa_certa(exc):
                passo.update(estado=FALHOU)
                # A cópia não nasceu: a linha e os anúncios dela voltam como estavam.
                await self.nao_nasceu(passo)
                raise _ParadaError(_recusa(MSG_NAO_CRIADA, "nao_criada", 409)) from None
            # Dúvida: procura o código; nunca manda de novo às cegas.
            passo["duvida"] = True
            try:
                depois = await _com_codigo(self.client, passo["codigo"])
            except CopiaRecusadaError:
                depois = []
            if await self._adotar(passo, depois):
                return
            await self.salvar()
            raise _ParadaError(_rodando()) from None
        passo.update(estado=OK, bling_id=novo_id, criado=True, concluido_em=_agora().isoformat())
        await self.salvar()
        logger.info("produto_copiar_criado", codigo=codigo, bling_id=novo_id)

    # — a linha antiga do excluído (M-244) ———————————————————————

    def _linha_antiga(self, passo: dict, av: Any) -> Any:
        """A linha do DaVinci do excluído que vira a desta cópia: a já guardada num "enviando"
        anterior, se ainda for do excluído; senão, a escolhida agora. None = não há."""
        if not av.antigas:
            return None
        guardada = (passo.get("linha") or {}).get("id")
        for ln in av.antigas:
            if guardada and str(ln.id) == guardada:
                return ln
        return linha_svc.escolher(passo["codigo"], av.antigas, av.excluidos)

    async def _prender_linha(self, s: AsyncSession, passo: dict, linha: Any, agora: datetime):
        """No "enviando": guarda como a linha estava (a primeira vez vale), liga o estoque
        virtual 0 nos anúncios dela e a prende até a gravação única (kit, Transferir e entrada não
        a usam)."""
        if (passo.get("linha") or {}).get("id") != str(linha.id):
            p = await s.get(Product, linha.id)
            passo["linha"] = linha_svc.foto(p) if p is not None else {"id": str(linha.id)}
            passo["vinculos"] = []
        passo["vinculos"] = await linha_svc.zerar_vinculos(
            s, linha.id, registros=passo.get("vinculos") or [], por=self.criado_por, em=agora
        )
        passo["vinculos_em"] = agora.isoformat()
        passo["vinculos_estado"] = VINCULOS_ZERADOS
        passo["limpeza"] = LIMPEZA_PENDENTE

    async def nao_nasceu(self, passo: dict) -> None:
        """A cópia deste código com certeza não nasceu: os anúncios da linha antiga voltam como
        estavam (se ninguém mudou) e a linha fica livre de novo. Numa gravação."""
        async with session_scope() as s:
            if passo.get("vinculos_estado") == VINCULOS_ZERADOS:
                voltaram = await linha_svc.restaurar_vinculos(
                    s,
                    passo.get("vinculos") or [],
                    por=self.criado_por,
                    em=_quando(passo.get("vinculos_em")),
                )
                passo["vinculos_estado"] = VINCULOS_RESTAURADOS
                logger.info(
                    "produto_copiar_vinculos_voltaram", codigo=passo["codigo"], vinculos=voltaram
                )
            if passo.get("limpeza") == LIMPEZA_PENDENTE:
                passo["limpeza"] = None
            await self._gravar(s)

    async def reaproveitar_linha(self, passo: dict) -> None:
        """M-244 item 6: a linha antiga vira a da cópia numa gravação só (linha, vínculo do
        cadastro, anúncios e o passo), depois de criar. Uma vez só: feita por outra mão (o robô
        das limpezas), não faz de novo. Falha aqui não para a cópia: a linha continua presa e o
        robô termina depois (o passo volta ao que era antes da tentativa: nada dela foi gravado)."""
        corpo = passo["corpo"]
        antes_do_passo = copy.deepcopy(passo)
        try:
            async with session_scope() as s:
                c = await s.get(ProdutoCopia, self.id, with_for_update=True)
                no_banco = next(
                    (p for p in c.codigos or [] if p.get("chave") == passo["chave"]), None
                )
                if no_banco and no_banco.get("limpeza") == LIMPEZA_FEITA:
                    passo.update(limpeza=LIMPEZA_FEITA, limpeza_em=no_banco.get("limpeza_em"))
                    return
                linha_id = UUID(passo["linha"]["id"])
                p = await linha_svc.reaproveitar(
                    s,
                    linha_id,
                    bling_id=int(passo["bling_id"]),
                    corpo=corpo,
                    custo=passo.get("custo"),
                    segment_id=passo.get("segment_id"),
                    integration_id=self.conexao.integration_id,
                )
                if p is None:
                    # A linha sumiu: o produto novo entra como numa cópia sem linha antiga.
                    s.add(self._produto_novo(passo))
                elif passo.get("vinculos_estado") == VINCULOS_RESTAURADOS:
                    # Tinha voltado (parecia não ter nascido) e nasceu: os anúncios em 0 de novo.
                    await self._zerar_de_novo(s, passo)
                passo.update(limpeza=LIMPEZA_FEITA, limpeza_em=_agora().isoformat())
                await self._gravar(s)
        except Exception as exc:  # noqa: BLE001
            logger.exception("produto_copiar_linha_falhou", codigo=passo["codigo"])
            # A transação caiu inteira: o passo volta ao que era (os anúncios não foram a 0 nem a
            # linha mudou) e a linha fica presa — o robô termina a limpeza depois.
            passo.clear()
            passo.update(antes_do_passo)
            passo["limpeza"] = LIMPEZA_PENDENTE
            self.falha(passo["codigo"], "linha", exc)
            await self.salvar()

    def _produto_novo(self, passo: dict) -> Product:
        corpo = passo["corpo"]
        cat = (corpo.get("categoria") or {}).get("id")
        return Product(
            user_id=self.conexao.user_id,
            sku=passo["codigo"],
            name=corpo["nome"],
            bling_product_id=int(passo["bling_id"]),
            situacao="A",
            formato=corpo.get("formato") or "S",
            price=_decimal(corpo.get("preco")),
            bling_cost_price=_decimal(passo.get("custo")),
            category=str(cat) if cat else None,
            segment_id=UUID(passo["segment_id"]) if passo.get("segment_id") else None,
            integration_id=self.conexao.integration_id,
        )

    # — depois de criado ——————————————————————————————————————————

    async def gravar_no_davinci(self, passo: dict) -> None:
        """O produto novo no DaVinci na hora, com o número (como a Importação faz). Falha aqui não
        para a cópia: os produtos novos do cadastro chegam sozinhos em até 15 min. M-244: havendo
        linha antiga do excluído, ela vira a da cópia (`reaproveitar_linha`)."""
        if passo.get("linha"):
            if passo.get("limpeza") != LIMPEZA_FEITA:
                await self.reaproveitar_linha(passo)
            return
        bid = int(passo["bling_id"])
        try:
            async with session_scope() as s:
                rows = (
                    (
                        await s.execute(
                            select(Product).where(
                                func.lower(func.btrim(Product.sku)) == passo["chave"]
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if rows:
                    p = next((r for r in rows if r.bling_product_id == bid), rows[0])
                    if p.bling_product_id is None:
                        p.bling_product_id = bid
                    return
                s.add(self._produto_novo(passo))
        except IntegrityError:
            logger.info("produto_copiar_davinci_ja_tinha", codigo=passo["codigo"])
        except Exception as exc:  # noqa: BLE001
            logger.exception("produto_copiar_davinci_falhou", codigo=passo["codigo"])
            self.falha(passo["codigo"], "davinci", exc)

    async def gravar_custo(
        self, codigo: str, bling_id: int, fornecedor_id: Any, custo: Any, *, regravar: bool = False
    ) -> None:
        """Fornecedor e custo. Falhou: tenta de novo; se não der, só avisa. Origem com fornecedor
        e sem custo: só o fornecedor (não ao `regravar` o custo das peças depois do kit)."""
        valor = _decimal(custo)
        if valor is None or valor <= 0:
            if not regravar and _int(fornecedor_id):
                await self._so_fornecedor(codigo, int(bling_id), int(fornecedor_id))
            return
        forn = _int(fornecedor_id) or await self._fornecedor_padrao()
        ultimo: Exception | None = None
        if forn:
            for _tentativa in range(2):
                try:
                    await self.client.link_supplier_to_product(
                        product_id=int(bling_id), supplier_id=int(forn), cost_price=float(valor)
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    ultimo = exc
        self.falha(codigo, "custo", ultimo or "sem fornecedor")
        self.avisar(f"O custo de {codigo} não foi gravado. Confira no catálogo.")

    async def _so_fornecedor(self, codigo: str, bling_id: int, fornecedor_id: int) -> None:
        """O fornecedor da origem sem custo (`link_supplier_to_product` não liga com custo 0).
        "Registro duplicado" = já ligado. Falhou duas vezes: fica em `falhas` (o registro)."""
        body = {"idProduto": bling_id, "idContato": fornecedor_id}
        ultimo: Exception | None = None
        for _tentativa in range(2):
            try:
                r = await self.client._request("POST", "/produtos/fornecedores", json=body)  # noqa: SLF001
                r.raise_for_status()
                return
            except httpx.HTTPStatusError as exc:
                if _duplicado(exc):
                    return
                ultimo = exc
            except Exception as exc:  # noqa: BLE001
                ultimo = exc
        self.falha(codigo, "fornecedor", _texto_erro(ultimo) if ultimo else "sem resposta")

    async def _fornecedor_padrao(self) -> int | None:
        """Origem com custo e sem fornecedor: o fornecedor padrão, como a Importação."""
        try:
            from app.services.import_product_bling_create import resolve_default_supplier_id

            return await resolve_default_supplier_id(self.client)
        except Exception:  # noqa: BLE001
            return None

    async def depois_do_kit(self, passo: dict) -> None:
        kit_id = int(passo["bling_id"])
        ids = self.ids_das_pecas()
        comps = [
            (int(ids[norm(c["codigo"])]), Decimal(c["quantidade"]))
            for c in passo["estrutura"]["componentes"]
            if ids.get(norm(c["codigo"]))
        ]
        estrutura = {
            "tipoEstoque": passo["estrutura"]["tipoEstoque"],
            "lancamentoEstoque": passo["estrutura"]["lancamentoEstoque"],
            "componentes": [{"produto": {"id": i}, "quantidade": float(q)} for i, q in comps],
        }
        # Reforço da estrutura (como a Importação): o mesmo conteúdo de novo, não duplica nada.
        gravada = False
        ultimo: Exception | None = None
        for _tentativa in range(2):
            try:
                await self.client.update_product_estrutura(product_id=kit_id, estrutura=estrutura)
                gravada = True
                break
            except Exception as exc:  # noqa: BLE001
                ultimo = exc
        if not gravada:
            try:
                raw = await self.client.get_product(kit_id)
                gravada = {i for i, _q in _componentes(raw or {})} == {i for i, _q in comps}
            except Exception:  # noqa: BLE001
                gravada = False
            if not gravada:
                self.falha(passo["codigo"], "estrutura", ultimo)
                self.avisar(
                    f"A composição de {passo['codigo']} não foi gravada. Confira no catálogo."
                )
        # A composição do kit novo no DaVinci (a cópia semanal da estrutura): o ERP traz o kit
        # com as peças sem esperar domingo.
        try:
            async with session_scope() as s:
                await s.execute(
                    delete(BlingKitComponent).where(
                        BlingKitComponent.kit_bling_product_id == kit_id
                    )
                )
                for i, q in comps:
                    s.add(
                        BlingKitComponent(
                            kit_bling_product_id=kit_id, component_bling_product_id=i, quantidade=q
                        )
                    )
        except Exception as exc:  # noqa: BLE001
            logger.exception("produto_copiar_estrutura_davinci_falhou", codigo=passo["codigo"])
            self.falha(passo["codigo"], "estrutura_davinci", exc)
        # O custo do kit novo (o da origem) depois da composição, como a Importação.
        await self.gravar_custo(
            passo["codigo"], kit_id, passo.get("fornecedor_id"), passo.get("custo")
        )
        # O cadastro zera o custo da peça que entra num kit: regrava o guardado antes.
        for c in self.custos:
            pid = ids.get(c["chave"])
            if pid:
                await self.gravar_custo(
                    c["codigo"], pid, c.get("fornecedor_id"), c.get("custo"), regravar=True
                )

    async def rodar(self) -> dict:
        if not self.passos:
            raise _ParadaError(_conferir_depois())
        for passo in self.passos:
            if passo["estado"] != OK:
                await self.garantir_criado(passo)
            if not passo.get("completo"):
                # O DaVinci e o custo do código criado (também na volta de uma cópia que parou
                # logo depois de criar). O custo do kit vai depois da composição (depois_do_kit).
                await self.gravar_no_davinci(passo)
                if passo["tipo"] != KIT:
                    await self.gravar_custo(
                        passo["codigo"],
                        passo["bling_id"],
                        passo.get("fornecedor_id"),
                        passo.get("custo"),
                    )
                passo["completo"] = True
                await self.salvar()
        principal = self.passos[-1]
        if principal["tipo"] == KIT:
            await self.depois_do_kit(principal)
        resultado = self.resultado()
        await self.salvar(estado=PRONTA, mensagem=None, concluido_em=_agora())
        logger.info("produto_copiar_pronta", codigo=self.codigo, pecas=resultado["pecas_criadas"])
        return resultado


def _recusa_certa(exc: Exception) -> bool:
    """O cadastro com certeza NÃO criou: limite/conexão que nem abriu, recusa 4xx do POST, ou erro
    de outra chamada (renovar o token) antes de mandar. 5xx, timeout, conexão caída na resposta
    e resposta sem número = dúvida (procura o código)."""
    if _falha_sem_envio(exc):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            req = exc.request
            do_post = req.method == "POST" and req.url.path.rstrip("/").endswith("/produtos")
        except (AttributeError, RuntimeError):
            do_post = True
        return not do_post or exc.response.status_code < 500
    return isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout)


def _duplicado(exc: httpx.HTTPStatusError) -> bool:
    """400 com o código 279 ("Registro duplicado"): o fornecedor já está ligado ao produto."""
    if exc.response.status_code != 400:
        return False
    try:
        campos = ((exc.response.json() or {}).get("error") or {}).get("fields") or []
    except Exception:  # noqa: BLE001
        return False
    return any(isinstance(f, dict) and f.get("code") == 279 for f in campos)


def _texto_erro(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        detalhe = ""
        try:
            err = (exc.response.json() or {}).get("error") or {}
            detalhe = str(err.get("description") or err.get("message") or "").strip()
        except Exception:  # noqa: BLE001
            detalhe = ""
        return f"HTTP {exc.response.status_code}: {detalhe[:200]}".strip(": ")
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def _mesmo_pedido(copia: ProdutoCopia, sku: str, tag: str | None) -> bool:
    return norm(copia.origem_sku) == norm(sku) and (
        str(tag or "").strip().lower().lstrip(".") == copia.tag.lstrip(".")
    )


def _criou_sem_terminar(copia: ProdutoCopia) -> bool:
    """A cópia parou com código criado (ou mandado sem resposta) e sem o resto: o DaVinci, o custo
    ou, no kit, a composição e o custo das peças (guardado nela, antes do kit). Só ela termina."""
    passos = list(copia.codigos or [])
    if not passos:
        return False
    return passos[-1].get("estado") == OK or any(
        p.get("estado") == ENVIANDO or (p.get("estado") == OK and not p.get("completo"))
        for p in passos
    )


async def _parada_do_mesmo_pedido(
    session: AsyncSession, sku: str, tag: str | None
) -> ProdutoCopia | None:
    """Outra chave (a janela fechou e abriu) para o mesmo produto e tag: a cópia que parou depois
    de criar, a mais recente. Com chave nova, a conferência diria "Já existe …" e o custo, o
    DaVinci e a composição dela nunca seriam feitos."""
    copias = (
        (
            await session.execute(
                select(ProdutoCopia)
                .where(
                    ProdutoCopia.estado != PRONTA,
                    func.lower(func.btrim(ProdutoCopia.origem_sku)) == norm(sku),
                )
                .order_by(ProdutoCopia.created_at.desc())
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return next((c for c in copias if _mesmo_pedido(c, sku, tag) and _criou_sem_terminar(c)), None)


async def _continuar(session: AsyncSession, copia: ProdutoCopia, conexao_factory: Any) -> dict:
    """A mesma chave de uma cópia que não terminou: rodando de verdade (a trava ocupada) →
    "ainda sendo feita"; parada (ou o processo caiu no meio) → continua de onde parou."""
    chaves = [norm(copia.codigo), *(p.get("chave") for p in copia.pecas or [])]
    async with _travas([c for c in chaves if c]) as livre:
        if not livre:
            raise _rodando()
        atual = await por_idem(session, copia.idem_key)
        if atual is not None and atual.estado == PRONTA:
            return _resultado_salvo(atual)
        conexao = await conexao_factory()
        execucao = _Execucao(atual or copia, conexao)
        await execucao.salvar(estado=RODANDO, mensagem=None)
        try:
            return await execucao.rodar()
        except _ParadaError as p:
            recusa = execucao.mensagem_parada(p.recusa)
            await execucao.salvar(estado=PARADA, mensagem=recusa.message)
            raise recusa from None


def _resultado_salvo(copia: ProdutoCopia) -> dict:
    return {
        "codigo": copia.codigo,
        "pecas_criadas": [
            p["codigo"] for p in copia.codigos or [] if p.get("tipo") == PECA and p.get("criado")
        ],
        "avisos": list(copia.avisos or []),
        "prazo_min": PRAZO_MIN,
    }


async def criar(
    session: AsyncSession,
    conexao_factory: Any,
    *,
    idem_key: str,
    user_id: UUID | None,
    user_nome: str | None,
    sku: str,
    tag: str,
) -> dict:
    """POST /api/produtos-copiar: confere de novo, cria e devolve {codigo, pecas_criadas, avisos,
    prazo_min}. Recusa/parada = `CopiaRecusadaError`."""
    existente = await por_idem(session, idem_key)
    if existente is not None:
        if not _mesmo_pedido(existente, sku, tag):
            raise CopiaRecusadaError("idempotency_conflito", MSG_OUTRA_COPIA, 409)
        if existente.estado == PRONTA:
            return _resultado_salvo(existente)
        return await _continuar(session, existente, conexao_factory)
    anterior = await _parada_do_mesmo_pedido(session, sku, tag)
    if anterior is not None:
        return await _continuar(session, anterior, conexao_factory)

    tags = await tags_de_envio(session)
    origem = await origem_no_davinci(session, sku)
    conexao = await conexao_factory()
    plano = await planejar(session, conexao.client, origem, tags, tag)
    async with _travas(plano.chaves()) as livre:
        if not livre:
            raise _rodando()
        copia = ProdutoCopia(
            idem_key=idem_key,
            origem_sku=plano.origem,
            origem_bling_id=plano.origem_id,
            tag=plano.tag,
            codigo=plano.codigo,
            estado=RODANDO,
            codigos=_passos_do_plano(plano),
            pecas=_pecas_do_plano(plano),
            custos=_custos_do_plano(plano),
            falhas=[],
            avisos=list(plano.avisos),
            criado_por=user_id,
            criado_por_nome=(user_nome or "").strip() or None,
        )
        session.add(copia)
        try:
            await session.commit()
        except IntegrityError:
            # A mesma chave ao mesmo tempo: a outra está rodando.
            await session.rollback()
            raise _rodando() from None
        logger.info(
            "produto_copiar_inicio",
            origem=plano.origem,
            codigo=plano.codigo,
            pecas=[p.nova for p in plano.pecas if not p.existe],
        )
        execucao = _Execucao(copia, conexao)
        try:
            return await execucao.rodar()
        except _ParadaError as p:
            recusa = execucao.mensagem_parada(p.recusa)
            await execucao.salvar(estado=PARADA, mensagem=recusa.message)
            raise recusa from None


# ── M-244: a limpeza da linha antiga que parou no meio termina sozinha ───


async def ha_limpeza_pendente(session: AsyncSession) -> bool:
    """1 SELECT: alguma cópia com linha antiga ainda presa?"""
    return (
        await session.execute(
            select(ProdutoCopia.id)
            .where(func.cardinality(ProdutoCopia.linhas_antigas) > 0)
            .limit(1)
        )
    ).first() is not None


async def _conexao_sem_cliente(session: AsyncSession) -> Conexao:
    integ = (
        await session.execute(
            select(Integration).where(Integration.platform == IntegrationPlatform.BLING).limit(1)
        )
    ).scalar_one_or_none()
    return Conexao(
        client=None,
        user_id=integ.user_id if integ else None,
        integration_id=integ.id if integ else None,
    )


async def terminar_limpezas(conexao_factory: Any = None) -> dict:
    """O robô (worker, a cada 2 min): a cópia que criou o código e parou antes da gravação única
    da linha antiga (o processo caiu, a gravação falhou) termina essa gravação — uma vez só, com a
    trava dos códigos (cópia rodando de verdade = pula). O código mandado sem resposta há mais de
    ESPERA_DUVIDA: o número novo que surgiu é desta cópia (e a linha é limpa); não surgiu, a cópia
    não nasceu e os anúncios da linha voltam como estavam (a mesma chave da tela manda de novo
    depois). Sem pendência = 1 SELECT, zero cadastro."""
    out = {"limpas": 0, "adotadas": 0, "voltaram": 0, "ocupadas": 0, "sem_conferir": 0}
    async with session_scope() as s:
        ids = (
            (
                await s.execute(
                    select(ProdutoCopia.id)
                    .where(func.cardinality(ProdutoCopia.linhas_antigas) > 0)
                    .order_by(ProdutoCopia.updated_at)
                )
            )
            .scalars()
            .all()
        )
        base = await _conexao_sem_cliente(s) if ids else None
    conexao_cheia: Conexao | None = None
    for cid in ids:
        async with session_scope() as s:
            copia = await s.get(ProdutoCopia, cid)
            chaves = [norm(copia.codigo), *(p.get("chave") for p in copia.pecas or [])]
        async with _travas([c for c in chaves if c]) as livre:
            if not livre:
                out["ocupadas"] += 1
                continue
            async with session_scope() as s:
                copia = (
                    await s.execute(
                        select(ProdutoCopia)
                        .where(ProdutoCopia.id == cid)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one()
            execucao = _Execucao(copia, conexao_cheia or base)
            for passo in execucao.passos:
                if passo.get("limpeza") != LIMPEZA_PENDENTE:
                    continue
                if passo["estado"] == OK and passo.get("bling_id"):
                    await execucao.reaproveitar_linha(passo)
                    out["limpas"] += int(passo.get("limpeza") == LIMPEZA_FEITA)
                    continue
                if passo["estado"] in (PENDENTE, FALHOU):
                    # Não nasceu e a volta não foi gravada (o processo caiu): termina a volta.
                    await execucao.nao_nasceu(passo)
                    out["voltaram"] += 1
                    continue
                quando = _quando(passo.get("enviado_em"))
                if passo["estado"] != ENVIANDO or (
                    quando is not None and _agora() - quando < ESPERA_DUVIDA
                ):
                    continue
                if conexao_cheia is None and conexao_factory is not None:
                    try:
                        conexao_cheia = await conexao_factory()
                    except Exception:  # noqa: BLE001
                        conexao_cheia = None
                if conexao_cheia is None or conexao_cheia.client is None:
                    out["sem_conferir"] += 1
                    continue
                execucao.conexao, execucao.client = conexao_cheia, conexao_cheia.client
                try:
                    achados = await _com_codigo(execucao.client, passo["codigo"])
                except CopiaRecusadaError:
                    out["sem_conferir"] += 1
                    continue
                if await execucao._adotar(passo, achados):
                    await execucao.reaproveitar_linha(passo)
                    out["adotadas"] += 1
                    continue
                # Não surgiu: não nasceu. A mesma chave da tela manda de novo (uma vez).
                passo.update(estado=FALHOU, duvida=True)
                await execucao.nao_nasceu(passo)
                out["voltaram"] += 1
    return out
