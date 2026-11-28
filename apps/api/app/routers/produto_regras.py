"""Produtos 2 › cadastro do produto: Margem mín, Condição especial e DUIMP padrão (M-74).

Pedido M-74 do Harry (26/11/2026). Os três valores passam a poder ser POR PRODUTO; em branco, o
produto usa o do segmento (a categoria de venda), como sempre. Guardados no DaVinci (migration
0516, models/produto_regras.py), pela numeração sem a tag de envio (`sku_base`; a tag é a da
lista "Tag de envio" de Cadastros › Produtos): o mesmo valor vale para dg019.ra, dg019.sp…; o kit
tem o seu; b001.12 e b001.24 (tamanhos) são produtos diferentes.

Quem chama é a tela do ERP (Produtos 2), com o login da pessoa (`credentials: 'same-origin'`).
São rotas do DaVinci: não passam pela trava do modo Consulta do ERP, então funcionam nele.

- GET  /api/produto-regras/{sku}: o que está gravado, o que o produto herda quando em branco e
  `pode_editar` (só administrador). Lê quem vê a Tabela de Preços › Produtos
  (`tabela_precos_produtos` view, como a rota de Fotos/Embalagem do mesmo cadastro): a resposta traz
  a margem mínima e a DUIMP do segmento, as condições especiais e a linha da Tabela de Preços, e a
  API é chamada direto, fora do /erp (revisão de 26/11: antes bastava estar logado).
- PUT  /api/produto-regras/{sku}: só administrador. Grava só os campos enviados; vazio (null ou
  "") volta a herdar. Margem em FRAÇÃO (0,12 = 12%), de 0 a 1; DUIMP com as regras do segmento
  (até 75 letras, sem "|").
- POST   /api/produto-regras/{sku}/condicoes: só administrador. Período (data do pedido) e piso.
- DELETE /api/produto-regras/{sku}/condicoes/{id}: só administrador.

M-73 (26/11/2026): o Centro de custo do produto (`centro_custo_id`, migration 0518) entra no
mesmo GET/PUT. Vazio = o departamento do produto, calculado e não copiado: o da linha da Tabela de
Preços; sem linha, o da categoria. Por isso todas as rotas aceitam, no endereço, `linha` (o
`pricing_id` que o ERP acha para o SKU) e `categoria` (a categoria do produto no ERP): a resposta
traz o centro herdado e a linha (categoria de venda atual e as opções do menu, que o ERP troca
pela rota da coluna "Tabela" da Tabela de Preços). O PUT só grava o centro escolhido; a categoria
de venda e a tag NÃO passam por aqui.

M-107 (27/11/2026): a Cor do produto (`cor_id`, migration 0521) entra no mesmo GET/PUT: o GET
devolve `cor_id` e `cor` (o nome de agora; renomear a cor em Cadastros › Produtos muda aqui); o PUT
grava `cor_id` (um id do tipo "Cor" de Cadastros › Produtos; vazio = sem cor), com a regra da
Margem mín (só administrador; rota do DaVinci, funciona no modo Consulta do ERP). Nada vem do nome
do produto e nada vai ao Bling.

M-122 (28/11/2026): a Condição do produto (Avulso, Novo, Salvado…; tabela `produto_regra_condicoes`,
migration 0522) entra no mesmo GET/PUT. Diferente da Cor, o produto pode ter MAIS DE UMA: o GET
devolve `condicao_ids` e `condicao_nomes` (A–Z); o PUT marca uma (`condicao_marcar`), desmarca uma
(`condicao_desmarcar`) — uma por clique, a outra continua marcada — ou troca a lista inteira
(`condicao_ids`). Só administrador, a mesma chave sku_base, funciona no modo Consulta. NÃO é o
`condition` do Bling (novo/usado, no ERP) nem a Condição especial (rotas /condicoes abaixo, que
continuam só dela). A Margem mín sai só da TELA (M-122 item 3): `margem_min` continua no GET/PUT.

M-124 (28/11/2026): as medidas do ANÚNCIO (a caixa "Anúncio" ao lado da "Real" em DIMENSÕES;
colunas `comprimento_anuncio_cm`, `largura_anuncio_cm`, `altura_anuncio_cm`, `peso_anuncio_kg`,
migration 0523) entram no mesmo GET/PUT, com a regra da Margem mín (só administrador; rota do
DaVinci, funciona no modo Consulta; o Histórico registra). Número com vírgula ou ponto, maior ou
igual a zero, até 3 casas; vazio (null ou "") apaga; texto que não é número é recusado (400
`medida_invalida`). A medida "Real" é a do ERP (product.update, a importação do Bling e a API
compatível) e NÃO passa por aqui; nada copia uma na outra e, por enquanto, nada lê o Anúncio.

M-114…M-116 (27/11/2026): POST /api/produto-regras/lista — o que a LISTA do Produtos 2 mostra de
todos os produtos numa chamada só (Cor, Centro de custo, Categoria de venda, Margem mínima,
Condição especial, Foto, Embalagem), com as mesmas regras do cadastro (services/produto_regras.
lista). É leitura (POST só porque leva a lista de códigos com a linha e a categoria de cada um);
mesma permissão do GET de um produto.

O Histórico registra quem mudou, o antes e o depois pelo gatilho do banco (as duas tabelas são
de negócio). Os nomes que aparecem lá ficam em historico/nomes.py.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin, require_permission, user_scope
from app.models import (
    CentroCusto,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoCondicaoEspecial,
    ProdutoRegra,
    ProdutoRegraCondicao,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR
from app.models.produto_regras import MEDIDA_ANUNCIO_CASAS, MEDIDA_ANUNCIO_MAX, MEDIDAS_ANUNCIO
from app.schemas.segments import _limpar_duimp_padrao
from app.services import nf_emissao_gerar as nf
from app.services import produto_regras as svc
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.sku_tag_envio import tags_de_envio

router = APIRouter(prefix="/api/produto-regras", tags=["produto_regras"])

_SP = ZoneInfo("America/Sao_Paulo")

_MSG_DUIMP = {
    "duimp_padrao_sem_barra": 'A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).',
    "duimp_padrao_muito_longo": "A DUIMP padrão cabe em até 75 letras (é o que cabe na etiqueta).",
    "duimp_padrao_caractere_invalido": (
        "A DUIMP padrão tem um caractere que a etiqueta não imprime (emoji ou símbolo)."
    ),
}


def _hoje() -> date:
    return datetime.now(_SP).date()


def _erro(code: str, message: str, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message})


async def _base(session: AsyncSession, sku: str) -> str:
    """A chave do produto (sem a tag de envio). Recusa código vazio, longo demais, com peça vazia
    ("a++b") ou com peça que é só a tag (".ra")."""
    base = svc.base_valida(sku, await tags_de_envio(session))
    if base is None:
        raise _erro("sku_invalido", "Código do produto inválido.")
    return base


def _margem(v: Any) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise _erro("margem_invalida", "A margem mínima precisa ser um número.")
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation as e:
        raise _erro("margem_invalida", "A margem mínima precisa ser um número.") from e
    if not d.is_finite() or d < 0 or d > 1:
        raise _erro("margem_invalida", "A margem mínima vai de 0 a 100%.")
    return d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _piso(v: Any) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise _erro("piso_invalido", "A margem da condição precisa ser um número.")
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation as e:
        raise _erro("piso_invalido", "A margem da condição precisa ser um número.") from e
    if not d.is_finite() or d < -1 or d > 1:
        raise _erro("piso_invalido", "A margem da condição vai de -100% a 100%.")
    return d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _duimp(v: Any) -> str | None:
    try:
        return _limpar_duimp_padrao(v)
    except ValueError as e:
        code = str(e)
        raise _erro(code, _MSG_DUIMP.get(code, "DUIMP padrão inválida.")) from e


def _data(v: Any, campo: str) -> date:
    try:
        return date.fromisoformat(str(v))
    except (TypeError, ValueError) as e:
        raise _erro("periodo_invalido", f"Informe a data {campo} do período.") from e


_UMA_CASA = Decimal(1).scaleb(-MEDIDA_ANUNCIO_CASAS)  # 0.001


def _medida(v: Any, campo: str) -> Decimal | None:
    """M-124: uma medida do ANÚNCIO como a pessoa digitou ("100,00", "0.5", 20) → Decimal com 3
    casas; vazio (null ou "") → None (apaga). Vírgula ou ponto decimal; "1.234,5" (milhar com
    ponto) também vale. Recusa texto que não é número, negativo, mais de 3 casas e acima do teto
    das medidas do ERP (9.999.999)."""
    nome = MEDIDAS_ANUNCIO[campo]
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
    texto = str(v).strip().replace(" ", "")
    if "," in texto and "." in texto:
        if texto.rfind(",") < texto.rfind("."):
            raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
        texto = texto.replace(".", "")
    texto = texto.replace(",", ".")
    try:
        d = Decimal(texto)
    except InvalidOperation as e:
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).") from e
    if not d.is_finite():
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
    if d < 0:
        raise _erro("medida_invalida", f"{nome}: não pode ser negativo.")
    if d != d.quantize(_UMA_CASA, rounding=ROUND_HALF_UP):
        raise _erro(
            "medida_invalida",
            f"{nome}: use no máximo {MEDIDA_ANUNCIO_CASAS} casas depois da vírgula.",
        )
    d = abs(d.quantize(_UMA_CASA))  # abs: "-0" vira 0
    if d > MEDIDA_ANUNCIO_MAX:
        raise _erro("medida_invalida", f"{nome}: o máximo é 9.999.999.")
    return d


async def _centro(session: AsyncSession, v: Any) -> UUID | None:
    """O centro de custo escolhido (id de Cadastros › Centro de custo); vazio = volta ao
    departamento do produto."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    centro_id = svc.uuid_ou_none(v) if isinstance(v, str) else None
    if centro_id is None or await session.get(CentroCusto, centro_id) is None:
        raise _erro(
            "centro_custo_invalido",
            "Centro de custo não encontrado: ele pode ter sido excluído em Cadastros › Centro "
            "de custo. Feche e abra o produto de novo.",
        )
    return centro_id


_MSG_COR = (
    "Cor não encontrada: ela pode ter sido excluída em Cadastros › Produtos. Feche e abra o "
    "produto de novo."
)


async def _cor(session: AsyncSession, v: Any) -> UUID | None:
    """M-107: a cor escolhida (id de um nome do tipo "Cor" de Cadastros › Produtos); vazio = sem
    cor. Id de outro tipo (uma Categoria, uma Tag de envio) é recusado como cor que não existe."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    cor_id = svc.uuid_ou_none(v) if isinstance(v, str) else None
    achou = (
        (
            await session.execute(
                select(ProdutoCadastro.id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.id == cor_id, ProdutoCadastroTipo.chave == CHAVE_COR)
            )
        ).first()
        if cor_id is not None
        else None
    )
    if achou is None:
        raise _erro("cor_invalida", _MSG_COR)
    return cor_id


_MSG_CONDICAO = (
    "Condição não encontrada: ela pode ter sido excluída em Cadastros › Produtos. Feche e abra o "
    "produto de novo."
)
# Quantas condições cabem num pedido de troca da lista inteira (o tipo tem 3 hoje).
CONDICOES_MAX = 50


def _uuid_condicao(v: Any) -> UUID:
    """Um id de condição como veio no corpo (texto uuid); o resto é recusado."""
    u = svc.uuid_ou_none(v) if isinstance(v, str) and v.strip() else None
    if u is None:
        raise _erro("condicao_invalida", _MSG_CONDICAO)
    return u


async def _condicoes_validas(session: AsyncSession, ids: set[UUID]) -> None:
    """M-122: todos os ids precisam ser nomes do tipo "Condição" de Cadastros › Produtos. Id de
    outro tipo (uma Cor, uma Categoria) é recusado como condição que não existe."""
    if not ids:
        return
    achados = set(
        (
            await session.execute(
                select(ProdutoCadastro.id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.id.in_(ids), ProdutoCadastroTipo.chave == CHAVE_CONDICAO)
            )
        ).scalars()
    )
    if achados != ids:
        raise _erro("condicao_invalida", _MSG_CONDICAO)


def _lista_condicoes(v: Any) -> set[UUID]:
    if not isinstance(v, list) or len(v) > CONDICOES_MAX:
        raise _erro("condicao_invalida", "As condições vão numa lista de ids.")
    return {_uuid_condicao(x) for x in v}


async def _marcadas(session: AsyncSession, base: str) -> set[UUID]:
    return set(
        (
            await session.execute(
                select(ProdutoRegraCondicao.condicao_id).where(
                    ProdutoRegraCondicao.sku_base == base
                )
            )
        ).scalars()
    )


async def _condicoes_do_produto(session: AsyncSession, base: str) -> list[tuple[UUID, str]]:
    """As condições marcadas no produto, (id, nome de agora), em ordem A–Z do nome."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == base)
        )
    ).all()
    return [(i, n) for i, n in sorted(linhas, key=lambda r: ordem_nome(r[1]))]


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


# M-73: o que a tela do ERP sabe do produto e o DaVinci não (o endereço de todas as rotas aceita).
# A linha vem como texto: um id que não é uuid (cópia antiga do ERP) vale como "sem linha", e o
# resto da resposta (Margem mín, DUIMP…) não deixa de vir por causa dele.
Linha = Annotated[
    str | None, Query(max_length=64, description="pricing_id da linha da Tabela de Preços")
]
Categoria = Annotated[str | None, Query(max_length=120, description="categoria do produto")]


async def _saida(
    session: AsyncSession,
    sku: str,
    base: str,
    user: User,
    linha: str | None = None,
    categoria: str | None = None,
) -> dict:
    regra = await session.get(ProdutoRegra, base, populate_existing=True)
    herdada = await svc.margem_herdada(session, sku)
    chave = sku.strip().lower()
    duimp_seg = (await nf._texto_segmento_por_sku(session, {chave})).get(chave)
    pecas = nf._pecas_do_sku(chave)
    importacao = await nf._duimp_da_importacao(session, set(pecas))
    hoje = _hoje()
    conds = await svc.condicoes(session, base)
    a_linha = await svc.linha_da_tabela(session, svc.uuid_ou_none(linha) if linha else None)
    herdado = await svc.centro_herdado(session, a_linha, categoria)
    escolhido = (
        await session.get(CentroCusto, regra.centro_custo_id)
        if regra is not None and regra.centro_custo_id is not None
        else None
    )
    cor = (
        await session.get(ProdutoCadastro, regra.cor_id, populate_existing=True)
        if regra is not None and regra.cor_id is not None
        else None
    )
    condicoes_produto = await _condicoes_do_produto(session, base)
    return {
        "sku": sku.strip(),
        "sku_base": base,
        "margem_min": _f(regra.margem_min) if regra else None,
        "margem_min_herdada": float(herdada.valor),
        "margem_min_origem": herdada.origem,
        "duimp_padrao": regra.duimp_padrao if regra else None,
        "duimp_herdada": duimp_seg,
        "duimp_importacao": nf._juntar_duimps(importacao.get(p) for p in pecas),
        "condicoes": [svc.condicao_out(c, hoje) for c in conds],
        "condicao_resumo": svc.resumo_condicao(conds, hoje),
        # M-73: o centro escolhido (vazio = o herdado, que vem sempre junto, como a margem).
        "centro_custo_id": str(escolhido.id) if escolhido is not None else None,
        "centro_custo": escolhido.nome if escolhido is not None else None,
        "centro_custo_herdado": (
            {"id": str(herdado.centro.id), "nome": herdado.centro.nome}
            if herdado.centro is not None
            else None
        ),
        "centro_custo_origem": herdado.origem,
        "linha": svc.linha_out(a_linha),
        # M-107: a cor escolhida (vazio = sem cor; não há cor herdada).
        "cor_id": str(cor.id) if cor is not None else None,
        "cor": cor.nome if cor is not None else None,
        # M-122: as condições marcadas (podem ser várias; lista vazia = nenhuma), em ordem A–Z do
        # nome; os dois na mesma ordem. Não confundir com `condicoes`/`condicao_resumo` (a
        # Condição especial, "Condição de venda" na tela).
        "condicao_ids": [str(i) for i, _ in condicoes_produto],
        "condicao_nomes": [n for _, n in condicoes_produto],
        # M-124: as medidas do ANÚNCIO (cm e kg; None = vazio). A medida Real é a do ERP.
        **{c: _f(getattr(regra, c)) if regra else None for c in MEDIDAS_ANUNCIO},
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.get("/{sku}")
async def ler(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    return await _saida(session, sku, await _base(session, sku), user, linha, categoria)


@router.put("/{sku}")
async def gravar(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    base = await _base(session, sku)
    sobra = set(corpo) - {
        "margem_min",
        "duimp_padrao",
        "centro_custo_id",
        "cor_id",
        "condicao_ids",
        "condicao_marcar",
        "condicao_desmarcar",
        *MEDIDAS_ANUNCIO,
    }
    if sobra:
        raise _erro("campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}.")
    # M-122: as condições — a lista inteira OU uma marca/desmarca (não os dois juntos).
    marcar: set[UUID] = set()
    desmarcar: set[UUID] = set()
    lista_nova: set[UUID] | None = None
    if "condicao_ids" in corpo:
        if "condicao_marcar" in corpo or "condicao_desmarcar" in corpo:
            raise _erro(
                "condicao_invalida",
                "Mande a lista inteira (condicao_ids) ou uma marca/desmarca, não os dois.",
            )
        lista_nova = _lista_condicoes(corpo["condicao_ids"])
        await _condicoes_validas(session, lista_nova)
    if "condicao_marcar" in corpo:
        marcar = {_uuid_condicao(corpo["condicao_marcar"])}
        await _condicoes_validas(session, marcar)
    if "condicao_desmarcar" in corpo:
        desmarcar = {_uuid_condicao(corpo["condicao_desmarcar"])}
        if marcar & desmarcar:
            raise _erro("condicao_invalida", "Marcar e desmarcar a mesma condição de uma vez.")
    novos: dict[str, Any] = {}
    if "margem_min" in corpo:
        novos["margem_min"] = _margem(corpo["margem_min"])
    if "duimp_padrao" in corpo:
        novos["duimp_padrao"] = _duimp(corpo["duimp_padrao"])
    if "centro_custo_id" in corpo:
        novos["centro_custo_id"] = await _centro(session, corpo["centro_custo_id"])
    if "cor_id" in corpo:
        novos["cor_id"] = await _cor(session, corpo["cor_id"])
    for campo in MEDIDAS_ANUNCIO:  # M-124
        if campo in corpo:
            novos[campo] = _medida(corpo[campo], campo)
    regra = await session.get(ProdutoRegra, base)
    try:
        gravar_agora = False
        if regra is None:
            # Linha nova só com valor de verdade: apagar o que não existe não cria nada.
            if any(v is not None for v in novos.values()):
                session.add(ProdutoRegra(sku_base=base, atualizado_por=user.id, **novos))
                gravar_agora = True
        else:
            mudou = {k: v for k, v in novos.items() if getattr(regra, k) != v}
            if mudou:
                for k, v in mudou.items():
                    setattr(regra, k, v)
                regra.atualizado_por = user.id
                regra.atualizado_em = func.now()
                gravar_agora = True
        # M-122: só o que muda vira linha (e Histórico): marcar a já marcada ou desmarcar a que
        # não está marcada não grava nada. Mesma transação dos outros campos.
        if lista_nova is not None:
            atuais = await _marcadas(session, base)
            marcar, desmarcar = lista_nova - atuais, atuais - lista_nova
        if desmarcar:
            r = await session.execute(
                delete(ProdutoRegraCondicao).where(
                    ProdutoRegraCondicao.sku_base == base,
                    ProdutoRegraCondicao.condicao_id.in_(desmarcar),
                )
            )
            gravar_agora = gravar_agora or bool(r.rowcount)
        for condicao_id in sorted(marcar, key=str):
            r = await session.execute(
                pg_insert(ProdutoRegraCondicao)
                .values(sku_base=base, condicao_id=condicao_id, criado_por=user.id)
                .on_conflict_do_nothing()
            )
            gravar_agora = gravar_agora or bool(r.rowcount)
        if gravar_agora:
            await session.commit()
    except IntegrityError as e:
        # A cor, a condição (ou o centro) saiu de Cadastros entre a conferência e a gravação:
        # nada gravado.
        await session.rollback()
        if "cor_id" in novos and "cor_id" in str(e.orig):
            raise _erro("cor_invalida", _MSG_COR) from e
        if marcar and "produto_regra_condicoes" in str(e.orig):
            raise _erro("condicao_invalida", _MSG_CONDICAO) from e
        raise
    return await _saida(session, sku, base, user, linha, categoria)


# --------------------------------------------------------------- M-114…M-116: a lista

LISTA_MAX = 20000


class ItemListaIn(BaseModel):
    sku: str = Field(max_length=svc.SKU_MAX)
    linha: str | None = Field(default=None, max_length=64)
    categoria: str | None = Field(default=None, max_length=120)


class ListaIn(BaseModel):
    produtos: list[ItemListaIn] = Field(max_length=LISTA_MAX)


@router.post("/lista")
async def lista(
    corpo: ListaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
) -> dict:
    """O que a lista do Produtos 2 mostra de cada produto (Cor, Centro de custo, Categoria de
    venda, Margem mínima, Condição especial, Foto, Embalagem), todos de uma vez. Cada produto vai
    com a `linha` e a `categoria` que o GET de um produto recebe no endereço. A resposta é por
    código (como veio); código que não serve de chave sai em `ignorados`."""
    produtos, ignorados = await svc.lista(
        session,
        [svc.ItemLista(i.sku, i.linha, i.categoria) for i in corpo.produtos],
        _hoje(),
        user_scope(PricingProduct, user),
    )
    return {
        "produtos": produtos,
        "ignorados": ignorados,
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.post("/{sku}/condicoes", status_code=status.HTTP_201_CREATED)
async def criar_condicao(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    base = await _base(session, sku)
    de = _data(corpo.get("pedido_de"), "inicial")
    ate = _data(corpo.get("pedido_ate"), "final")
    if ate < de:
        raise _erro("periodo_invalido", "A data final não pode ser antes da inicial.")
    session.add(
        ProdutoCondicaoEspecial(
            sku_base=base,
            pedido_de=de,
            pedido_ate=ate,
            piso=_piso(corpo.get("piso")),
            criado_por=user.id,
        )
    )
    await session.commit()
    return await _saida(session, sku, base, user, linha, categoria)


@router.delete("/{sku}/condicoes/{condicao_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_condicao(
    sku: str,
    condicao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> Response:
    base = await _base(session, sku)
    cond = (
        await session.execute(
            select(ProdutoCondicaoEspecial).where(
                ProdutoCondicaoEspecial.id == condicao_id,
                ProdutoCondicaoEspecial.sku_base == base,
            )
        )
    ).scalar_one_or_none()
    if cond is None:
        raise _erro("condicao_nao_encontrada", "Esta condição já foi removida.", 404)
    await session.delete(cond)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
