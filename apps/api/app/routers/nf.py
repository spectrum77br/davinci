"""Notas Fiscais automáticas — cadastros (recurso `nf_faturador`) e painel de
faturamento (recurso `nf_faturamento`).

Fase 1: cadastro do FATURADOR (emissor da NF). Cada linha é um tipo de
faturador; a lista é extensível. A automação (emissão da NF) é construída
depois — aqui é só o CRUD do cadastro.
"""

import asyncio
import base64
import dataclasses
import json
import re
import secrets
from collections import Counter
from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import structlog
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, asc, exists, func, literal, or_, select, text, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_admin, require_permission
from app.deps.team_scope import resolve_team_scope
from app.models import (
    BlingKitComponent,
    BlingOrder,
    MargemAudit,
    NfCatalogoMala,
    NfCommand,
    NfEtiqueta,
    NfEtiquetaArquivo,
    NfFaturador,
    NfFaturamento,
    NfImpressao,
    NfNota,
    Product,
    StoreInfo,
    User,
)
from app.models.flex import FlexPedido
from app.models.pedido_situacao import TIPO_PRODUTO_TROCADO, PedidoAlteracao
from app.schemas.nf import (
    ConferirFreteAutoIn,
    ConferirFreteAutoOut,
    ConferirFreteIn,
    ConferirFreteOut,
    ConferirFretePedidoIn,
    ConferirFretePedidoOut,
    ConferirFreteProduto,
    GerarPlanilhaIn,
    NfCatalogoMalaCreate,
    NfCatalogoMalaOut,
    NfCatalogoMalaPatch,
    NfEtiquetaCreate,
    NfEtiquetaOut,
    NfEtiquetaPatch,
    NfFaturadorCreate,
    NfFaturadorOut,
    NfFaturadorPatch,
    NfFaturamentoRowOut,
    NfImpressaoCreate,
    NfImpressaoOut,
    NfImpressaoPatch,
)
from app.security.cipher import decrypt, encrypt
from app.services import (
    melhor_envio,
    nf_duimp_conferencia,
    nf_emissao_gerar,
    nf_etiqueta_codigo,
    nf_etiqueta_lote,
    nf_etiqueta_temu,
    nf_falta_duimp_ncm,
    nf_frete_auto,
    nf_relatorio,
    nf_segurar_duimp_ncm,
    nf_upseller,
    nf_xml,
    saldo_lojas_erp,
)
from app.services.bling_situacoes import SITUACAO_ENVIADO_ETIQUETA as _SITUACAO_ENVIADO_ETIQUETA
from app.services.bling_situacoes import (
    SITUACOES_ENVIADO_ETIQUETA_STR as _SITUACOES_ENVIADO_ETIQUETA_STR,
)
from app.services.estoque_fifo import PedidoPecas, conferir_fifo, negativos_fifo
from app.services.excluir_varios import LoteIn, responder_lote
from app.services.marketplaces.bling import bling_e_o_erp
from app.services.melhor_envio import (
    MelhorEnvioApiError,
    MelhorEnvioClient,
    MelhorEnvioConfigError,
)
from app.services.nf_etiqueta_declaracao import ItemDeclaracao, reescrever_declaracao
from app.services.nf_etiqueta_itens import itens_para_declaracao
from app.services.nf_etiqueta_nome import nome_da_etiqueta, nome_do_arquivo, numeros_da_plataforma
from app.services.nf_etiqueta_picking import PickingRodape, escrever_picking, ler_picking
from app.services.nf_etiqueta_transform import (
    EtiquetaTransformError,
    transformar_etiqueta,
)
from app.services.pedido_situacao_historico import ROBO_NF, quem_fez
from app.services.plataformas import (
    codigo_da_plataforma,
    nome_da_plataforma,
    plataformas_do_cadastro,
)
from app.services.prioridade_estoque import aplicar_prioridade_estoque

# Teto do PDF cru da etiqueta que a marionete sobe pra transformação (item 2).
_ETIQUETA_MAX_BYTES = 8 * 1024 * 1024

# Teto do PDF ÚNICO da impressão em LOTE (N etiquetas + declarações num PDF só).
_ETIQUETA_LOTE_MAX_BYTES = 40 * 1024 * 1024

# Janela do casamento reserva do lote (destinatário + SKU): pedidos mais velhos
# que isso não entram como candidatos — evita casar homônimo antigo.
_ETIQUETA_LOTE_JANELA = timedelta(days=14)

# Pausa entre PATCHes de situação no Bling (rate limit — PATCHes em rajada
# derrubavam parte dos PATCHes pra Em digitação (21; antes 83965 Enviado
# Etiqueta)).
_BLING_PATCH_PAUSA_S = 0.5

# Situação de "etiqueta enviada" no Bling — importada acima de
# services/bling_situacoes: _SITUACAO_ENVIADO_ETIQUETA = 21 (Em digitação,
# nativa; canônica desde 03/09/2026) é pra onde o pedido VAI quando a etiqueta
# sobe, e é ela que o faz aparecer na aba Pedidos do Controle de Estoque pra
# ser impresso (ver routers/estoque.py). _SITUACOES_ENVIADO_ETIQUETA_STR
# também inclui a custom 83965 (Enviado Etiqueta, legado) pra não re-PATCHar
# pedido antigo que já está lá.

# Pedido sem estoque não vira etiqueta: vai pra Aguardando Cancelamento e sai
# do fluxo (o humano decide cancelar ou repor). Id da davinci.situacao_bling.
_SITUACAO_AGUARDANDO_CANCELAMENTO = 83955

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema
# Prefixo próprio (/api/nf já é usado pelo nf_upload). Umbrella dos cadastros
# do sistema de NF automáticas (faturador; etiqueta/impressão virão depois).
router = APIRouter(prefix="/api/nf-cadastro", tags=["nf_cadastro"])

# Cadastros (Faturador/Etiqueta/Impressão) = recurso `nf_faturador`; o painel
# de faturamento = `nf_faturamento`. Antes tudo era admin-only (require_admin).
_cad_view = require_permission("nf_faturador", "view")
_cad_edit = require_permission("nf_faturador", "edit")
_cad_delete = require_permission("nf_faturador", "delete")
_painel_view = require_permission("nf_faturamento", "view")
_painel_edit = require_permission("nf_faturamento", "edit")


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


def _clean_ncm_fonte(v: str | None) -> str | None:
    """Normaliza a fonte do NCM: NULL/''/'padrao' = NCM padrão (fixo);
    'importacao' = NCM do produto de importação (só cadastro: a nota sai com o
    NCM padrão); 'produto' = NCM do produto (M-278, services/nf_ncm: o NCM do
    Estoque em cada linha, o padrão quando o produto não tem). Outro valor: 422."""
    v = _clean(v)
    if v == "padrao":
        v = None
    if v not in (None, "importacao", "produto"):
        raise HTTPException(422, detail={"code": "invalid_ncm_fonte"})
    return v


def _to_out(f: NfFaturador) -> NfFaturadorOut:
    return NfFaturadorOut(
        id=f.id,
        nome=f.nome,
        modo=f.modo,
        nf_cheia=f.nf_cheia,
        percentual=f.percentual,
        sku_fonte=f.sku_fonte,
        nome_fonte=f.nome_fonte,
        ncm=f.ncm,
        ncm_fonte=f.ncm_fonte,
        observacao_duimp=f.observacao_duimp,
        ads_power=f.ads_power,
        usuario=f.usuario,
        has_senha=bool(f.senha_enc),
        observacao=f.observacao,
        sort_order=f.sort_order,
        created_by=f.created_by,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )


@router.get("/faturadores", response_model=list[NfFaturadorOut])
async def list_faturadores(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_view)],
) -> list[NfFaturadorOut]:
    stmt = select(NfFaturador).order_by(asc(NfFaturador.sort_order), asc(NfFaturador.nome))
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_out(f) for f in rows]


@router.post("/faturadores", response_model=NfFaturadorOut, status_code=status.HTTP_201_CREATED)
async def create_faturador(
    body: NfFaturadorCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(_cad_edit)],
) -> NfFaturadorOut:
    f = NfFaturador(
        nome=body.nome.strip(),
        modo=body.modo.strip(),
        nf_cheia=body.nf_cheia,
        percentual=body.percentual,
        sku_fonte=_clean(body.sku_fonte),
        nome_fonte=_clean(body.nome_fonte),
        ncm=_clean(body.ncm),
        ncm_fonte=_clean_ncm_fonte(body.ncm_fonte),
        observacao_duimp=body.observacao_duimp,
        ads_power=_clean(body.ads_power),
        usuario=_clean(body.usuario),
        senha_enc=encrypt(body.senha) if body.senha else None,
        observacao=_clean(body.observacao),
        sort_order=body.sort_order or 0,
        created_by=admin.id,
    )
    session.add(f)
    await session.commit()
    await session.refresh(f)
    logger.info("nf_faturador_created", id=str(f.id), nome=f.nome)
    return _to_out(f)


@router.patch("/faturadores/{faturador_id}", response_model=NfFaturadorOut)
async def patch_faturador(
    faturador_id: UUID,
    body: NfFaturadorPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_edit)],
) -> NfFaturadorOut:
    f = (
        await session.execute(select(NfFaturador).where(NfFaturador.id == faturador_id))
    ).scalar_one_or_none()
    if f is None:
        raise HTTPException(404, detail={"code": "nf_faturador_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "nome" in data and data["nome"] is not None:
        f.nome = data["nome"].strip()
    if "modo" in data and data["modo"] is not None:
        f.modo = data["modo"].strip()
    if "nf_cheia" in data and data["nf_cheia"] is not None:
        f.nf_cheia = data["nf_cheia"]
    if "percentual" in data:
        f.percentual = data["percentual"]
    if "sku_fonte" in data:
        f.sku_fonte = _clean(data["sku_fonte"])
    if "nome_fonte" in data:
        f.nome_fonte = _clean(data["nome_fonte"])
    if "ncm" in data:
        f.ncm = _clean(data["ncm"])
    if "ncm_fonte" in data:
        f.ncm_fonte = _clean_ncm_fonte(data["ncm_fonte"])
    if "observacao_duimp" in data and data["observacao_duimp"] is not None:
        f.observacao_duimp = data["observacao_duimp"]
    if "ads_power" in data:
        f.ads_power = _clean(data["ads_power"])
    if "usuario" in data:
        f.usuario = _clean(data["usuario"])
    if "senha" in data:
        # None não vem aqui (exclude_unset). "" limpa; texto (re)criptografa.
        pwd = data["senha"]
        f.senha_enc = encrypt(pwd) if pwd else None
    if "observacao" in data:
        f.observacao = _clean(data["observacao"])
    if "sort_order" in data and data["sort_order"] is not None:
        f.sort_order = data["sort_order"]

    await session.commit()
    await session.refresh(f)
    return _to_out(f)


@router.get("/faturadores/{faturador_id}/senha")
async def reveal_faturador_senha(
    faturador_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_edit)],
) -> dict[str, str]:
    """Devolve a senha descriptografada sob demanda (só quem tem edit).

    O front esvazia o campo ao reabrir (a senha nunca volta no GET da lista);
    este endpoint permite CONFERIR/ver a senha já salva clicando no olho.
    """
    f = (
        await session.execute(select(NfFaturador).where(NfFaturador.id == faturador_id))
    ).scalar_one_or_none()
    if f is None:
        raise HTTPException(404, detail={"code": "nf_faturador_not_found"})
    return {"senha": decrypt(f.senha_enc) if f.senha_enc else ""}


@router.get("/faturadores/{faturador_id}/conferencia-ncm")
async def conferencia_ncm_faturador(
    faturador_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> Response:
    """M-278: o Excel do faturador para o contador conferir ANTES de ligar o "NCM
    do produto" (services/nf_ncm): todos os produtos ativos (simples e kits), A–Z
    pelo código, com o NCM padrão, o do produto, o que sairia e a situação. Só
    administrador; só leitura (não grava nada)."""
    from app.services import nf_ncm

    f = (
        await session.execute(select(NfFaturador).where(NfFaturador.id == faturador_id))
    ).scalar_one_or_none()
    if f is None:
        raise HTTPException(404, detail={"code": "nf_faturador_not_found"})
    linhas = await nf_ncm.conferencia(session, f.ncm)
    return Response(
        content=nf_ncm.planilha(linhas),
        media_type=nf_ncm.XLSX_MEDIA,
        headers={
            "Content-Disposition": f'attachment; filename="{nf_ncm.nome_arquivo(f.nome)}"'
        },
    )


async def _remover(
    session: AsyncSession, obj: NfFaturador | NfEtiqueta | NfImpressao, evento: str
) -> None:
    """O "remover" de UM cadastro (Faturador, Etiqueta ou Impressão), o mesmo de sempre: apaga a
    linha, grava e anota no log. Não confere uso: as contas que usavam o cadastro ficam sem ele
    (FK SET NULL em store_info.nf_faturador_id / nf_faturador_produto_id / nf_etiqueta_id /
    nf_impressao_id e em nf_command.faturador_id; as impressões adicionais da conta,
    store_info_impressao, saem em cascata). O Histórico registra pelo gatilho da tabela.
    M-571 (06/12/2026): saiu de dentro dos três DELETE para o excluir vários fazer o MESMO em
    cada item (a busca e o 404 de cada DELETE continuam nele)."""
    obj_id = obj.id
    await session.delete(obj)
    await session.commit()
    logger.info(evento, id=str(obj_id))


@router.delete("/faturadores/{faturador_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_faturador(
    faturador_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_delete)],
) -> None:
    f = (
        await session.execute(select(NfFaturador).where(NfFaturador.id == faturador_id))
    ).scalar_one_or_none()
    if f is None:
        raise HTTPException(404, detail={"code": "nf_faturador_not_found"})
    await _remover(session, f, "nf_faturador_deleted")
    return None


# ---------------------------------------------------------------------------
# ETIQUETA — onde a NF é inserida na plataforma p/ liberar a etiqueta.
# ---------------------------------------------------------------------------


def _etiqueta_out(e: NfEtiqueta) -> NfEtiquetaOut:
    return NfEtiquetaOut(
        id=e.id,
        plataforma=e.plataforma,
        modo=e.modo,
        ads_power=e.ads_power,
        observacao=e.observacao,
        sort_order=e.sort_order,
        created_by=e.created_by,
        created_at=e.created_at,
        updated_at=e.updated_at,
    )


@router.get("/etiquetas", response_model=list[NfEtiquetaOut])
async def list_etiquetas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_view)],
) -> list[NfEtiquetaOut]:
    stmt = select(NfEtiqueta).order_by(asc(NfEtiqueta.sort_order), asc(NfEtiqueta.plataforma))
    rows = (await session.execute(stmt)).scalars().all()
    return [_etiqueta_out(e) for e in rows]


@router.post("/etiquetas", response_model=NfEtiquetaOut, status_code=status.HTTP_201_CREATED)
async def create_etiqueta(
    body: NfEtiquetaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(_cad_edit)],
) -> NfEtiquetaOut:
    e = NfEtiqueta(
        plataforma=body.plataforma.strip(),
        modo=_clean(body.modo),
        ads_power=_clean(body.ads_power),
        observacao=_clean(body.observacao),
        sort_order=body.sort_order or 0,
        created_by=admin.id,
    )
    session.add(e)
    await session.commit()
    await session.refresh(e)
    logger.info("nf_etiqueta_created", id=str(e.id), plataforma=e.plataforma)
    return _etiqueta_out(e)


@router.patch("/etiquetas/{etiqueta_id}", response_model=NfEtiquetaOut)
async def patch_etiqueta(
    etiqueta_id: UUID,
    body: NfEtiquetaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_edit)],
) -> NfEtiquetaOut:
    e = (
        await session.execute(select(NfEtiqueta).where(NfEtiqueta.id == etiqueta_id))
    ).scalar_one_or_none()
    if e is None:
        raise HTTPException(404, detail={"code": "nf_etiqueta_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "plataforma" in data and data["plataforma"] is not None:
        e.plataforma = data["plataforma"].strip()
    if "modo" in data:
        e.modo = _clean(data["modo"])
    if "ads_power" in data:
        e.ads_power = _clean(data["ads_power"])
    if "observacao" in data:
        e.observacao = _clean(data["observacao"])
    if "sort_order" in data and data["sort_order"] is not None:
        e.sort_order = data["sort_order"]

    await session.commit()
    await session.refresh(e)
    return _etiqueta_out(e)


@router.delete("/etiquetas/{etiqueta_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_etiqueta(
    etiqueta_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_delete)],
) -> None:
    e = (
        await session.execute(select(NfEtiqueta).where(NfEtiqueta.id == etiqueta_id))
    ).scalar_one_or_none()
    if e is None:
        raise HTTPException(404, detail={"code": "nf_etiqueta_not_found"})
    await _remover(session, e, "nf_etiqueta_deleted")
    return None



# ---------------------------------------------------------------------------
# IMPRESSÃO — como a etiqueta é impressa depois da NF emitida + inserida.
# ---------------------------------------------------------------------------


def _impressao_out(i: NfImpressao) -> NfImpressaoOut:
    return NfImpressaoOut(
        id=i.id,
        tipo=i.tipo,
        observacao=i.observacao,
        visualizacao=i.visualizacao,
        usa_etiqueta=i.usa_etiqueta,
        usa_declaracao=i.usa_declaracao,
        usa_nota=i.usa_nota,
        sort_order=i.sort_order,
        created_by=i.created_by,
        created_at=i.created_at,
        updated_at=i.updated_at,
    )


@router.get("/impressoes", response_model=list[NfImpressaoOut])
async def list_impressoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_view)],
) -> list[NfImpressaoOut]:
    stmt = select(NfImpressao).order_by(asc(NfImpressao.sort_order), asc(NfImpressao.tipo))
    rows = (await session.execute(stmt)).scalars().all()
    return [_impressao_out(i) for i in rows]


@router.post("/impressoes", response_model=NfImpressaoOut, status_code=status.HTTP_201_CREATED)
async def create_impressao(
    body: NfImpressaoCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(_cad_edit)],
) -> NfImpressaoOut:
    i = NfImpressao(
        tipo=body.tipo.strip(),
        observacao=_clean(body.observacao),
        visualizacao=_clean(body.visualizacao),
        usa_etiqueta=body.usa_etiqueta,
        usa_declaracao=body.usa_declaracao,
        usa_nota=body.usa_nota,
        sort_order=body.sort_order or 0,
        created_by=admin.id,
    )
    session.add(i)
    await session.commit()
    await session.refresh(i)
    logger.info("nf_impressao_created", id=str(i.id), tipo=i.tipo)
    return _impressao_out(i)


@router.patch("/impressoes/{impressao_id}", response_model=NfImpressaoOut)
async def patch_impressao(
    impressao_id: UUID,
    body: NfImpressaoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_edit)],
) -> NfImpressaoOut:
    i = (
        await session.execute(select(NfImpressao).where(NfImpressao.id == impressao_id))
    ).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "nf_impressao_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "tipo" in data and data["tipo"] is not None:
        i.tipo = data["tipo"].strip()
    if "observacao" in data:
        i.observacao = _clean(data["observacao"])
    if "visualizacao" in data:
        i.visualizacao = _clean(data["visualizacao"])
    if "usa_etiqueta" in data and data["usa_etiqueta"] is not None:
        i.usa_etiqueta = data["usa_etiqueta"]
    if "usa_declaracao" in data and data["usa_declaracao"] is not None:
        i.usa_declaracao = data["usa_declaracao"]
    if "usa_nota" in data and data["usa_nota"] is not None:
        i.usa_nota = data["usa_nota"]
    if "sort_order" in data and data["sort_order"] is not None:
        i.sort_order = data["sort_order"]

    await session.commit()
    await session.refresh(i)
    return _impressao_out(i)


@router.delete("/impressoes/{impressao_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_impressao(
    impressao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_delete)],
) -> None:
    i = (
        await session.execute(select(NfImpressao).where(NfImpressao.id == impressao_id))
    ).scalar_one_or_none()
    if i is None:
        raise HTTPException(404, detail={"code": "nf_impressao_not_found"})
    await _remover(session, i, "nf_impressao_deleted")
    return None


# ---------------------------------------------------------------------------
# EXCLUIR VÁRIOS (M-571, Harry 06/12/2026, pedido do dono; regra 18, a peça comum da M-550 —
# services/excluir_varios.py): POST /api/nf-cadastro/excluir-varios, uma rota para as três
# sub-abas de NF Faturador › Cadastros (`tipo`: faturador, etiqueta ou impressao). A mesma
# permissão do "remover" de hoje (`nf_faturador` › excluir; administrador sempre). Em CADA id: o
# cadastro é procurado SÓ na tabela do tipo (o id de outra sub-aba, ou que já saiu, volta recusado
# como não encontrado: nada de cruzar tabelas) e sai pela exclusão de hoje (`_remover`: sem
# conferência de uso, os mesmos efeitos nas contas). Hoje o "remover" só recusa o que não existe
# mais e quem não tem a permissão; nada mais é recusado. Não é tudo ou nada: cada um sai inteiro ou
# não sai, e os recusados voltam com o motivo. Sem detalhe por item: o "só conferir" é recusado sem
# apagar nada (a janela não consulta o servidor). Os três DELETE de um por vez continuam.
# ---------------------------------------------------------------------------


class _TipoNf(NamedTuple):
    modelo: type[NfFaturador] | type[NfEtiqueta] | type[NfImpressao]
    nome: str  # a 1ª coluna da sub-aba (Nome, Plataforma, Tipo): o nome nas recusas
    codigo_404: str  # o mesmo código do 404 do DELETE de hoje
    sumiu: str
    evento: str  # o mesmo log do DELETE de hoje


_TIPOS_NF: dict[str, _TipoNf] = {
    "faturador": _TipoNf(
        NfFaturador,
        "nome",
        "nf_faturador_not_found",
        "Faturador não encontrado.",
        "nf_faturador_deleted",
    ),
    "etiqueta": _TipoNf(
        NfEtiqueta,
        "plataforma",
        "nf_etiqueta_not_found",
        "Etiqueta não encontrada.",
        "nf_etiqueta_deleted",
    ),
    "impressao": _TipoNf(
        NfImpressao,
        "tipo",
        "nf_impressao_not_found",
        "Impressão não encontrada.",
        "nf_impressao_deleted",
    ),
}
MSG_TIPO_NF_INVALIDO = "Escolha Faturador, Etiqueta ou Impressão."


class ExcluirNfCadastrosIn(LoteIn):
    """O corpo do excluir vários: o da peça (ids, confirmados, vistos, so_conferir) e a sub-aba
    de onde a pessoa marcou."""

    tipo: str = ""


def _tipo_nf(v: str) -> _TipoNf:
    t = _TIPOS_NF.get((v or "").strip().lower())
    if t is None:
        raise HTTPException(400, detail={"code": "tipo_invalido", "mensagem": MSG_TIPO_NF_INVALIDO})
    return t


async def _cadastro_do_tipo(
    session: AsyncSession, t: _TipoNf, id_: str
) -> NfFaturador | NfEtiqueta | NfImpressao:
    """O cadastro do id, procurado só na tabela do tipo; senão, 404 "não encontrado"."""
    sumiu = {"code": t.codigo_404, "mensagem": t.sumiu}
    try:
        uid = UUID(str(id_))
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(404, detail=sumiu) from e
    obj = (await session.execute(select(t.modelo).where(t.modelo.id == uid))).scalar_one_or_none()
    if obj is None:
        raise HTTPException(404, detail=sumiu)
    return obj


async def _nomes_do_tipo(session: AsyncSession, t: _TipoNf, ids: list[str]) -> dict[str, str]:
    """A 1ª coluna de cada id da tabela do tipo (o nome nas recusas que a tela não listou)."""
    uids: dict[UUID, str] = {}
    for id_ in ids:
        try:
            uids[UUID(id_)] = id_
        except ValueError:
            continue
    if not uids:
        return {}
    coluna = getattr(t.modelo, t.nome)
    q = select(t.modelo.id, coluna).where(t.modelo.id.in_(list(uids)))
    return {uids[i]: nome for i, nome in (await session.execute(q)).all()}


@router.post("/excluir-varios")
async def excluir_varios_nf_cadastros(
    body: ExcluirNfCadastrosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_delete)],
) -> dict:
    """Excluir os cadastros marcados numa sub-aba (até 1.000), cada um pelo "remover" de hoje."""
    t = _tipo_nf(body.tipo)

    async def fazer_um(id_: str) -> None:
        await _remover(session, await _cadastro_do_tipo(session, t, id_), t.evento)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_do_tipo(session, t, ids),
    )


# ---------------------------------------------------------------------------
# CATÁLOGO DE MALA — valor CHEIO da NF de mala por (modelo, tamanho). Usado
# pela emissão quando o faturador é nf_cheia; o casamento é automático — a
# família da mala (M1..M6 → abs, P1..P6 → pp, ME1/ME2) vem do nome do produto.
# ---------------------------------------------------------------------------


def _catalogo_out(c: NfCatalogoMala) -> NfCatalogoMalaOut:
    return NfCatalogoMalaOut(
        id=c.id,
        modelo=c.modelo,
        tamanho=c.tamanho,
        valor=c.valor,
        ncm=c.ncm,
        sort_order=c.sort_order,
        created_by=c.created_by,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("/catalogo-mala", response_model=list[NfCatalogoMalaOut])
async def list_catalogo_mala(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_view)],
) -> list[NfCatalogoMalaOut]:
    stmt = select(NfCatalogoMala).order_by(
        asc(NfCatalogoMala.sort_order),
        asc(NfCatalogoMala.modelo),
        asc(NfCatalogoMala.tamanho),
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_catalogo_out(c) for c in rows]


@router.post("/catalogo-mala", response_model=NfCatalogoMalaOut, status_code=status.HTTP_201_CREATED)
async def create_catalogo_mala(
    body: NfCatalogoMalaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(_cad_edit)],
) -> NfCatalogoMalaOut:
    c = NfCatalogoMala(
        modelo=body.modelo.strip(),
        tamanho=_clean(body.tamanho),
        valor=body.valor,
        ncm=_clean(body.ncm),
        sort_order=body.sort_order or 0,
        created_by=admin.id,
    )
    session.add(c)
    await session.commit()
    await session.refresh(c)
    logger.info("nf_catalogo_mala_created", id=str(c.id), modelo=c.modelo)
    return _catalogo_out(c)


@router.patch("/catalogo-mala/{catalogo_id}", response_model=NfCatalogoMalaOut)
async def patch_catalogo_mala(
    catalogo_id: UUID,
    body: NfCatalogoMalaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_edit)],
) -> NfCatalogoMalaOut:
    c = (
        await session.execute(select(NfCatalogoMala).where(NfCatalogoMala.id == catalogo_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "nf_catalogo_mala_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "modelo" in data and data["modelo"] is not None:
        c.modelo = data["modelo"].strip()
    if "tamanho" in data:
        c.tamanho = _clean(data["tamanho"])
    if "valor" in data and data["valor"] is not None:
        c.valor = data["valor"]
    if "ncm" in data:
        c.ncm = _clean(data["ncm"])
    if "sort_order" in data and data["sort_order"] is not None:
        c.sort_order = data["sort_order"]

    await session.commit()
    await session.refresh(c)
    return _catalogo_out(c)


@router.delete("/catalogo-mala/{catalogo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_catalogo_mala(
    catalogo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_cad_delete)],
) -> None:
    c = (
        await session.execute(select(NfCatalogoMala).where(NfCatalogoMala.id == catalogo_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "nf_catalogo_mala_not_found"})
    await session.delete(c)
    await session.commit()
    logger.info("nf_catalogo_mala_deleted", id=str(catalogo_id))
    return None


# ---------------------------------------------------------------------------
# PAINEL DE FATURAMENTO (aba NF R37–R39) — read-only.
#
# Uma linha por pedido do Bling (janela de `dias`), só das lojas que têm algum
# cadastro de NF atribuído (Faturador/Etiqueta/Impressão). Os 3 status de etapa
# vêm do LEFT JOIN com nf_faturamento (a automação das fases seguintes grava lá);
# pedido sem linha aparece 'pendente'. Não há escrita aqui — é o painel de
# acompanhamento pra ver onde cada pedido travou.
# ---------------------------------------------------------------------------

def _sql_faturamento(data_expr: str, janela: str):
    """O SELECT do painel com a data da linha e o recorte de datas trocáveis (M-807). A janela de
    `dias` de sempre é `_FATURAMENTO_SQL`. `data_expr` e `janela` são sempre as constantes deste
    arquivo (nunca texto de quem chama); os valores vão por parâmetro. M-772: sai o VALUES fixo dos
    nomes; a linha traz o código (`plataforma_codigo`) e o nome vem do cadastro
    (`_com_plataforma`)."""
    return text(
        f"""
    SELECT * FROM (
        SELECT DISTINCT ON (bo.numero)
            {data_expr}                         AS data,
            bo.numero                             AS pedido_bling,
            bo.numeroloja                         AS pedido_marketplace,
            si.platform                           AS plataforma_codigo,
            initcap(si.platform)                  AS plataforma,
            si.account_name                       AS conta,
            sb.nome                               AS status_bling,
            COALESCE(nf.status_faturamento, 'pendente') AS status_faturamento,
            nf.erro_faturamento                   AS erro_faturamento,
            COALESCE(nf.status_etiqueta, 'pendente')    AS status_etiqueta,
            nf.erro_etiqueta                      AS erro_etiqueta,
            COALESCE(nf.status_impressao, 'pendente')   AS status_impressao,
            nf.erro_impressao                     AS erro_impressao,
            nf.recado                             AS recado
        FROM "{_SCHEMA}".bling_orders bo
        JOIN "{_SCHEMA}".store_info si
            ON si.bling_store_id::text = bo.loja
        LEFT JOIN "{_SCHEMA}".situacao_bling sb ON sb.id::text = bo.situacao
        LEFT JOIN "{_SCHEMA}".nf_faturamento nf ON nf.pedido_bling = bo.numero
        WHERE {janela}
          AND bo.numero IS NOT NULL
          AND bo.situacao IS DISTINCT FROM 'excluido'
          AND si.archived_at IS NULL
          AND (
              si.nf_faturador_id IS NOT NULL
              OR si.nf_etiqueta_id IS NOT NULL
              OR si.nf_impressao_id IS NOT NULL
          )
        ORDER BY bo.numero, bo.data DESC
    ) t
    ORDER BY t.data DESC, t.pedido_bling
    LIMIT :limit
    """  # noqa: S608 — só constantes do arquivo no f-string
    )


_FATURAMENTO_SQL = _sql_faturamento(
    "bo.data::date", "bo.data >= now() - make_interval(days => :dias)"
)
# M-807 (11/12/2026): a barra nova manda o período (De/Até, dias de Brasília) e o dia que ele
# filtra: o da compra (`bling_orders.data`) ou o do envio (`em_andamento_data`, o mesmo da
# Logística › Notas fiscais). A Data da linha é o dia da compra em Brasília.
_DATA_COMPRA_SP = "(bo.data AT TIME ZONE 'America/Sao_Paulo')::date"
_FATURAMENTO_SQL_COMPRA = _sql_faturamento(_DATA_COMPRA_SP, "bo.data >= :ini AND bo.data < :fim")
_FATURAMENTO_SQL_ENVIO = _sql_faturamento(
    _DATA_COMPRA_SP, "bo.em_andamento_data BETWEEN :de AND :ate"
)


_FATURAMENTO_LIMITE = 10000
_FATURAMENTO_MAX_DIAS = 62  # o mesmo teto da Logística › Notas fiscais (MAX_POS_VENDAS_DAYS)
_SAO_PAULO = ZoneInfo("America/Sao_Paulo")
_SEM_ITENS = {"sku": None, "produto": None, "valor": None, "data_envio": None}
_LIMITE_ANTIGO = 2000  # o teto do `limit` sem `por` (a chamada de antes da M-807)


async def _faturamento_itens(
    session: AsyncSession, numeros: list[str], lojas: set[str] | None
) -> dict[str, dict]:
    """M-807: SKU, Produto e Valor do pedido e o dia do envio, por número — as mesmas contas da
    Logística › Notas fiscais (`montar_pos_vendas`: os itens na ordem, ", " e " | ", o maior
    total), sem as linhas "excluido" (como o SQL do Faturamento). Só leitura.

    Cerca de equipe (`lojas`, a mesma da Notas fiscais; None = sem cerca): SKU, Produto e Valor
    só dos pedidos das lojas da equipe; dos outros saem vazios (o Faturamento nunca mostrou o
    conteúdo do pedido, só o número e as etapas). O dia do envio sai sempre (só ordena a lista)."""
    bo = BlingOrder
    out: dict[str, dict] = {}
    for i in range(0, len(numeros), 5000):
        lote = numeros[i : i + 5000]
        for r in (
            await session.execute(
                select(
                    bo.numero,
                    func.string_agg(
                        bo.item_codigo, aggregate_order_by(literal(", "), bo.item_index)
                    ),
                    func.string_agg(
                        bo.item_descricao, aggregate_order_by(literal(" | "), bo.item_index)
                    ),
                    func.max(bo.total),
                    func.max(bo.em_andamento_data),
                    func.max(bo.loja),
                )
                .where(bo.numero.in_(lote), bo.situacao.is_distinct_from("excluido"))
                .group_by(bo.numero)
            )
        ).all():
            if lojas is not None and r[5] not in lojas:
                out[r[0]] = {**_SEM_ITENS, "data_envio": r[4]}
                continue
            out[r[0]] = {
                "sku": r[1],
                "produto": r[2],
                "valor": float(r[3]) if r[3] is not None else None,
                "data_envio": r[4],
            }
    return out


class NfFaturamentoLinhaOut(NfFaturamentoRowOut):
    """M-772: a linha do Painel com o código da plataforma da loja (`plataforma_codigo`: a chave
    do filtro da tela); `plataforma` é o Nome de Cadastros › Plataformas."""

    plataforma_codigo: str | None = None


def _com_plataforma(linha: dict, cadastro: list[dict]) -> dict:
    """M-772: `plataforma_codigo` = si.platform normalizado ('mercadolivre' → 'ml'); `plataforma`
    = o Nome do cadastro e, fora do cadastro, o initcap(si.platform) de antes (nada some)."""
    codigo = codigo_da_plataforma(linha.get("plataforma_codigo") or "") or None
    linha["plataforma_codigo"] = codigo
    if codigo:
        linha["plataforma"] = nome_da_plataforma(codigo, cadastro, padrao=linha.get("plataforma"))
    return linha


# `response_model_exclude_unset`: o campo `bloqueio` (M-302) só sai com alguma chave da falta de
# DUIMP/NCM ligada; desligadas (como nascem), a linha é a de antes. As outras colunas vêm sempre
# do SQL (todas "set").
@router.get(
    "/faturamento",
    response_model=list[NfFaturamentoLinhaOut],
    response_model_exclude_unset=True,
)
async def list_faturamento(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_painel_view)],
    dias: Annotated[int, Query(ge=1, le=90)] = 7,
    limit: Annotated[int, Query(ge=1, le=_FATURAMENTO_LIMITE)] = 500,
    por: Annotated[Literal["compra", "envio"] | None, Query()] = None,
    de: Annotated[date | None, Query()] = None,
    ate: Annotated[date | None, Query()] = None,
) -> list[NfFaturamentoLinhaOut]:
    # M-807: com `por` (a barra nova), o período De/Até pelo dia da compra ou do envio e, na linha,
    # o SKU, o Produto e o Valor do próprio pedido e o dia do envio. Sem `por`: a janela de `dias`
    # e a linha de antes (os campos novos nem saem: `response_model_exclude_unset`).
    if por is None:
        if limit > _LIMITE_ANTIGO:
            # A chamada de antes responde como antes: o mesmo 422 do Query(le=2000).
            raise RequestValidationError(
                [
                    {
                        "type": "less_than_equal",
                        "loc": ("query", "limit"),
                        "msg": f"Input should be less than or equal to {_LIMITE_ANTIGO}",
                        "input": str(limit),
                        "ctx": {"le": _LIMITE_ANTIGO},
                    }
                ]
            )
        rows = (
            await session.execute(_FATURAMENTO_SQL, {"dias": dias, "limit": limit})
        ).mappings().all()
    else:
        if de is None or ate is None:
            raise HTTPException(422, detail={"code": "periodo_obrigatorio"})
        # Data fora de 2000–2100 (ex.: 9999-12-31) é engano: 422, nunca erro 500 no "Até + 1 dia".
        if ate < de or de.year < 2000 or ate.year > 2100:
            raise HTTPException(422, detail={"code": "periodo_invalido"})
        if (ate - de).days > _FATURAMENTO_MAX_DIAS:
            raise HTTPException(
                422,
                detail={
                    "code": "periodo_muito_longo",
                    "message": f"período máximo de {_FATURAMENTO_MAX_DIAS} dias",
                },
            )
        if por == "compra":
            sql = _FATURAMENTO_SQL_COMPRA
            params = {
                "ini": datetime.combine(de, time.min, tzinfo=_SAO_PAULO),
                "fim": datetime.combine(ate + timedelta(days=1), time.min, tzinfo=_SAO_PAULO),
                "limit": limit,
            }
        else:
            sql = _FATURAMENTO_SQL_ENVIO
            params = {"de": de, "ate": ate, "limit": limit}
        rows = (await session.execute(sql, params)).mappings().all()
    # M-772: o cadastro de Plataformas, lido uma vez (o nome de cada linha vem dele).
    cadastro = await plataformas_do_cadastro(session)
    linhas = [_com_plataforma(dict(r), cadastro) for r in rows]
    # M-1009: o recado da nota gravado no DaVinci só vai à tela com a troca ligada
    # (BLING_API_BASE); desligada (hoje), a linha sai sem o campo, igual à de antes.
    if not bling_e_o_erp():
        for linha in linhas:
            linha.pop("recado", None)
    if por is not None and linhas:
        scope = await resolve_team_scope(session, _user)
        lojas = None if scope.unrestricted else set(scope.bling_store_ids)
        extras = await _faturamento_itens(session, [x["pedido_bling"] for x in linhas], lojas)
        for linha in linhas:
            linha.update(extras.get(linha["pedido_bling"], _SEM_ITENS))
    # M-302, item 6: o que falta (DUIMP / NCM) no pedido Em aberto, sem nota e pendente —
    # calculado na leitura, sem gravar e sem sino (`avisar=False`). Chaves desligadas: nem a
    # consulta nem o campo. Falha ao ler: `bloqueio` null em todas.
    modos = nf_falta_duimp_ncm.modos_em_vigor()
    if modos.desligadas:
        return [NfFaturamentoLinhaOut(**linha) for linha in linhas]
    pendentes = [x["pedido_bling"] for x in linhas if x["status_faturamento"] == "pendente"]
    av = await nf_falta_duimp_ncm.avaliar(session, pendentes, modos=modos, avisar=False)
    out: list[NfFaturamentoLinhaOut] = []
    for linha in linhas:
        pendente = linha["status_faturamento"] == "pendente"
        b = av.bloqueio(linha["pedido_bling"]) if pendente else None
        out.append(NfFaturamentoLinhaOut(**linha, bloqueio=b.painel() if b else None))
    return out


# M-302, item 4: o detalhe dos pulados no cabeçalho `X-Pedidos-Pulados-Detalhe` tem de caber com
# muitos (a falta de DUIMP/NCM pode pular centenas de uma vez, e cabeçalho grande demais derruba a
# resposta num proxy). O teto SÓ vale quando a regra segurou algum pedido (`cortar`); sem
# bloqueado — e sempre com as chaves desligadas — vai a lista inteira, os bytes de hoje, por
# maior que seja. Com o teto: até ele, a lista inteira; passando, os primeiros que cabem e um
# último item "e mais N" — o total segue em `X-Pedidos-Pulados`.
_PULADOS_CABECALHO_MAX = 6000


def _pulados_no_cabecalho(pulados: list[dict], *, cortar: bool = True) -> str:
    """O base64 do JSON dos pulados; com `cortar`, com no máximo `_PULADOS_CABECALHO_MAX`
    caracteres."""

    def _b64(lista: list[dict]) -> str:
        return base64.b64encode(json.dumps(lista).encode("utf-8")).decode("ascii")

    tudo = _b64(pulados)
    if not cortar or len(tudo) <= _PULADOS_CABECALHO_MAX:
        return tudo

    def _resto(cabem: int) -> dict:
        return {"numero": "…", "motivo": f"e mais {len(pulados) - cabem}"}

    cabem: list[dict] = []
    for p in pulados:
        if len(_b64([*cabem, p, _resto(len(cabem) + 1)])) > _PULADOS_CABECALHO_MAX:
            break
        cabem.append(p)
    return _b64([*cabem, _resto(len(cabem))])


@router.post("/faturamento/gerar-planilha")
async def gerar_planilha_faturamento(
    body: GerarPlanilhaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_painel_edit)],
) -> StreamingResponse:
    """Gera a planilha de importação AVULSA (Fase 3a) dos pedidos escolhidos.

    Lê os itens do Bling principal (já no davinci), aplica a regra do faturador
    da loja de cada pedido e devolve o CSV no layout do relatório de vendas do
    Bling — que se importa no destino como venda avulsa (desacoplada do
    intermediador). Pedidos sem faturador/sem itens não entram no arquivo; o
    total e os pulados (com motivo) vão em headers `X-Pedidos-*`. 422 se
    nenhum pedido pôde ser gerado. M-406: o que espera a DUIMP do produto que não
    deu para ler também sai nos pulados, sem marca.

    M-302: o pedido que falta a DUIMP ou o NCM no produto (chave em "ativo") sai ANTES do
    gerador, sem marca, nos pulados {numero, motivo, bloqueado: true} — no 422 e no cabeçalho."""
    sep = await nf_segurar_duimp_ncm.separar(session, body.numeros)
    if sep.avisou:
        await session.commit()  # o aviso por hora da regra (esta rota não grava mais nada)
    res, esperam = await nf_emissao_gerar.gerar_os_que_podem(
        nf_emissao_gerar.gerar_planilha, session, sep.livres
    )
    pulados = (
        sep.pulados
        + [{"numero": p.numero, "motivo": p.motivo} for p in res.pulados]
        + [{"numero": n, "motivo": m} for n, m in esperam.items()]
    )
    if not res.pedidos_ok:
        raise HTTPException(
            422,
            detail={"code": "nf_nenhum_pedido_gerado", "pulados": pulados},
        )
    # Motivo tem acento → header precisa ser ASCII-safe (base64 do JSON). O teto só quando a regra
    # da M-302 (ou a espera da DUIMP, M-406) segurou alguém; sem isso (chaves desligadas,
    # inclusive), os bytes de hoje.
    pulados_b64 = _pulados_no_cabecalho(pulados, cortar=bool(sep.bloqueados or esperam))
    fname = nf_emissao_gerar.nome_arquivo()
    headers = {
        "Content-Disposition": f'attachment; filename="{fname}"',
        "X-Pedidos-Ok": str(len(res.pedidos_ok)),
        "X-Pedidos-Pulados": str(len(pulados)),
        "X-Pedidos-Pulados-Detalhe": pulados_b64,
        "Access-Control-Expose-Headers": (
            "Content-Disposition, X-Pedidos-Ok, X-Pedidos-Pulados, "
            "X-Pedidos-Pulados-Detalhe"
        ),
    }
    if res.avisos:
        # Pedidos que ESTÃO no arquivo, mas com aviso (não trava): M-278, item sem NCM no
        # produto (saiu com o NCM padrão); M-284, item 8, a DUIMP não coube inteira na
        # observação. Os dois no mesmo par de cabeçalhos, no formato dos pulados. Só aparecem
        # quando há aviso: sem ele, os cabeçalhos são os de antes.
        avisos = [{"numero": a.numero, "motivo": a.motivo} for a in res.avisos]
        headers["X-Pedidos-Avisos"] = str(len(avisos))
        headers["X-Pedidos-Avisos-Detalhe"] = base64.b64encode(
            json.dumps(avisos).encode("utf-8")
        ).decode("ascii")
        headers["Access-Control-Expose-Headers"] += ", X-Pedidos-Avisos, X-Pedidos-Avisos-Detalhe"
    return StreamingResponse(iter([res.csv]), media_type=nf_relatorio.CSV_MEDIA, headers=headers)


@router.post("/faturamento/conferir-frete/auto", response_model=ConferirFreteAutoOut)
async def conferir_frete_auto(
    body: ConferirFreteAutoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_painel_edit)],
) -> ConferirFreteAutoOut:
    """Prefill do confere-frete a partir de um pedido do Bling.

    Resolve CEP destino (`bling_orders.cep_destino`), a caixa (dimensões do
    produto no Bling; com a troca ligada, do cadastro do DaVinci — M-1010) e o
    frete projetado (Tabela de Preços da loja) pra o operador só revisar e cotar.
    Não cota nem decide `libera` — isso segue no `/conferir-frete`. 400 se o
    CEP de origem (.env) não estiver configurado; 404 se o pedido não existir."""
    origem_cep = (get_settings().nf_origem_cep or "").strip()
    if not origem_cep:
        raise HTTPException(400, detail={"code": "nf_origem_cep_missing"})
    try:
        res = await nf_frete_auto.resolver_prefill(session, body.pedido_bling)
    except nf_frete_auto.PedidoNaoEncontrado:
        raise HTTPException(404, detail={"code": "nf_pedido_nao_encontrado"})
    return ConferirFreteAutoOut(
        from_cep=origem_cep,
        to_cep=res.to_cep,
        produtos=[
            ConferirFreteProduto(
                id=p.id,
                width=p.width,
                height=p.height,
                length=p.length,
                weight=p.weight,
                quantity=p.quantity,
            )
            for p in res.produtos
        ],
        frete_projetado=res.frete_projetado,
        plataforma=res.plataforma,
        conta=res.conta,
        nome_destinatario=res.nome_destinatario,
        avisos=res.avisos,
    )


@router.post("/faturamento/conferir-frete", response_model=ConferirFreteOut)
async def conferir_frete_faturamento(
    body: ConferirFreteIn,
    _user: Annotated[User, Depends(_painel_edit)],
) -> ConferirFreteOut:
    """Cota o frete no Melhor Envio e confere contra o frete projetado.

    Fluxo "impressão tipo próprio" (Amazon): depois da NF emitida, cota a
    etiqueta (CEP origem/destino + caixa) e vê se a menor opção cabe no frete
    projetado da Tabela de Preços. Só CONSULTA o ME (não compra); a decisão
    `libera` é o sinal pra gerar a etiqueta. 502 se o ME falhar; 400 se o token
    não estiver configurado."""
    produtos = [p.model_dump(mode="json") for p in body.produtos]
    client = MelhorEnvioClient()
    try:
        cotacoes = await client.calcular_frete(
            from_cep=body.from_cep,
            to_cep=body.to_cep,
            produtos=produtos,
            servicos=body.servicos,
        )
    except MelhorEnvioConfigError:
        raise HTTPException(400, detail={"code": "melhor_envio_token_missing"})
    except MelhorEnvioApiError as exc:
        logger.warning("nf_conferir_frete_api_erro", status=exc.status, body=exc.body[:200])
        raise HTTPException(502, detail={"code": "melhor_envio_erro"})
    res = melhor_envio.conferir_frete(cotacoes, body.frete_projetado)
    return _montar_conferir_out(res, cotacoes)


def _montar_conferir_out(res, cotacoes) -> ConferirFreteOut:
    """Monta o ConferirFreteOut da conferência + lista de cotações."""
    return ConferirFreteOut(
        libera=res.libera,
        motivo=res.motivo,
        menor_frete=res.menor_frete,
        servico_escolhido=res.servico_escolhido,
        empresa_escolhida=res.empresa_escolhida,
        prazo_dias=res.prazo_dias,
        frete_projetado=res.frete_projetado,
        diferenca=res.diferenca,
        cotacoes=[
            {
                "servico_id": c.servico_id,
                "servico_nome": c.servico_nome,
                "empresa": c.empresa,
                "preco": c.preco,
                "prazo_dias": c.prazo_dias,
                "erro": c.erro,
            }
            for c in cotacoes
        ],
    )


@router.post(
    "/faturamento/conferir-frete/pedido", response_model=ConferirFretePedidoOut
)
async def conferir_frete_pedido(
    body: ConferirFretePedidoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_painel_edit)],
) -> ConferirFretePedidoOut:
    """Confere-frete AUTO ponta a ponta a partir do nº do pedido.

    Junta o /auto (resolve CEP/caixa/frete projetado do pedido) com o
    /conferir-frete (cota no Melhor Envio e decide `libera`) numa chamada só —
    é o "fio automático" da impressão tipo próprio (Amazon): um clique cota e
    já mostra se libera. Reusa `resolver_prefill` e o cliente do ME.

    400 nf_origem_cep_missing (CEP origem no .env) / 404 nf_pedido_nao_encontrado
    / 400 melhor_envio_token_missing / 502 melhor_envio_erro."""
    origem_cep = (get_settings().nf_origem_cep or "").strip()
    if not origem_cep:
        raise HTTPException(400, detail={"code": "nf_origem_cep_missing"})
    try:
        pref = await nf_frete_auto.resolver_prefill(session, body.pedido_bling)
    except nf_frete_auto.PedidoNaoEncontrado:
        raise HTTPException(404, detail={"code": "nf_pedido_nao_encontrado"})

    produtos = [
        {
            "id": p.id,
            "width": str(p.width),
            "height": str(p.height),
            "length": str(p.length),
            "weight": str(p.weight),
            "insurance_value": "0",
            "quantity": p.quantity,
        }
        for p in pref.produtos
    ]
    client = MelhorEnvioClient()
    try:
        cotacoes = await client.calcular_frete(
            from_cep=origem_cep,
            to_cep=pref.to_cep,
            produtos=produtos,
            servicos=body.servicos,
        )
    except MelhorEnvioConfigError:
        raise HTTPException(400, detail={"code": "melhor_envio_token_missing"})
    except MelhorEnvioApiError as exc:
        logger.warning(
            "nf_conferir_frete_pedido_api_erro", status=exc.status, body=exc.body[:200]
        )
        raise HTTPException(502, detail={"code": "melhor_envio_erro"})

    res = melhor_envio.conferir_frete(cotacoes, pref.frete_projetado)
    return ConferirFretePedidoOut(
        # O nº de hoje achado (o digitado pode ter sido o nº da plataforma).
        pedido_bling=pref.numero or body.pedido_bling,
        from_cep=origem_cep,
        to_cep=pref.to_cep,
        plataforma=pref.plataforma,
        conta=pref.conta,
        nome_destinatario=pref.nome_destinatario,
        avisos=pref.avisos,
        prefill_ok=pref.frete_projetado is not None,
        conferencia=_montar_conferir_out(res, cotacoes),
    )


# ---------------------------------------------------------------------------
# ENFILEIRAR IMPORTAÇÃO (Fase 3a-4) — cria o outbox pro executor AdsPower.
#
# Em vez de baixar o CSV pra importar à mão, o admin ENFILEIRA os pedidos: a
# planilha é gerada por FATURADOR (cada login/AdsPower vira um comando com seu
# subconjunto + CSV congelado) e o executor local faz poll de /agent/lease,
# loga no Bling destino e importa. O status de cada pedido vai pra
# nf_faturamento.status_faturamento ('processando' aqui; 'ok'/'erro' no result).
# ---------------------------------------------------------------------------


class EnfileirarOut(BaseModel):
    comandos: int
    pedidos_ok: int
    pulados: list[dict]
    # Pedidos enfileirados, mas com aviso (não trava): [{numero, motivo}], como os pulados.
    # M-278: item sem NCM no produto (saiu com o NCM padrão); M-284, item 8: a DUIMP não coube
    # inteira na observação da nota. Vazio sem aviso (sempre, com o "NCM do produto" e as
    # chaves da M-277 desligados). A tela mostra os dois juntos (item 6 da M-278).
    avisos: list[dict] = Field(default_factory=list)


async def _marcar_faturamento(
    session: AsyncSession, numeros: list[str], *, status_txt: str, erro: str | None
) -> None:
    """Upsert do status_faturamento de cada pedido em nf_faturamento (chave
    única pedido_bling). Não toca as etapas de etiqueta/impressão."""
    if not numeros:
        return
    existentes = {
        f.pedido_bling: f
        for f in (
            await session.execute(
                select(NfFaturamento).where(NfFaturamento.pedido_bling.in_(numeros))
            )
        ).scalars().all()
    }
    for numero in numeros:
        row = existentes.get(numero)
        if row is None:
            row = NfFaturamento(pedido_bling=numero)
            session.add(row)
        row.status_faturamento = status_txt
        row.erro_faturamento = erro


async def _marcar_etiqueta(
    session: AsyncSession, numeros: list[str], *, status_txt: str, erro: str | None
) -> None:
    """Upsert do status_etiqueta de cada pedido em nf_faturamento (chave única
    pedido_bling). Não toca as etapas de faturamento/impressão."""
    if not numeros:
        return
    existentes = {
        f.pedido_bling: f
        for f in (
            await session.execute(
                select(NfFaturamento).where(NfFaturamento.pedido_bling.in_(numeros))
            )
        ).scalars().all()
    }
    for numero in numeros:
        row = existentes.get(numero)
        if row is None:
            row = NfFaturamento(pedido_bling=numero)
            session.add(row)
        row.status_etiqueta = status_txt
        row.erro_etiqueta = erro


async def _marcar_enviado_etiqueta(
    session: AsyncSession, numeros: list[str]
) -> None:
    """Move os pedidos pra "Em digitação" (situação 21, nativa do Bling — decisão
    do Eduardo 03/09/2026; antes era a custom 83965 "Enviado Etiqueta", que
    segue válida como legado nos pedidos antigos) depois que a etiqueta foi
    capturada — é o gatilho que faz o pedido aparecer no Controle de Estoque pra
    impressão. Espelha a situação na `bling_orders` local pra a tela refletir na
    hora (sem esperar o próximo sync).

    BEST-EFFORT: o comando já fechou e a etiqueta está guardada; falha no Bling
    só loga (a situação pode ser corrigida à mão), nunca derruba o /result.
    """
    if not numeros:
        return
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.bling_id, BlingOrder.situacao)
            .where(BlingOrder.numero.in_(numeros))
            .where(BlingOrder.bling_id.is_not(None))
            .distinct()
        )
    ).all()
    # bling_orders tem uma linha por ITEM — o pedido só precisa de um PATCH.
    # Quem já está em QUALQUER situação de etiqueta enviada (21 ou o legado
    # 83965) fica como está — não re-PATCHa legado pra 21.
    pendentes = {
        r.numero: r.bling_id
        for r in rows
        if str(r.situacao or "") not in _SITUACOES_ENVIADO_ETIQUETA_STR
    }
    if not pendentes:
        return
    client = await nf_emissao_gerar._bling_client_opt(session)
    if client is None:
        logger.warning("nf_enviado_etiqueta_sem_bling", numeros=list(pendentes))
        return
    primeiro = True
    for numero, bling_id in pendentes.items():
        if not primeiro:
            await asyncio.sleep(_BLING_PATCH_PAUSA_S)
        primeiro = False
        try:
            # M-173: quem fez = o robô da NF (quem clicou, se veio da tela).
            with quem_fez(ROBO_NF):
                await client.update_order_situacao(
                    int(bling_id), _SITUACAO_ENVIADO_ETIQUETA
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "nf_enviado_etiqueta_falhou", numero=numero, erro=str(exc)
            )
            continue
        await session.execute(
            update(BlingOrder)
            .where(BlingOrder.numero == numero)
            .values(situacao=str(_SITUACAO_ENVIADO_ETIQUETA))
        )
        logger.info("nf_enviado_etiqueta", numero=numero)


# Situações que SEGURAM peça no Bling — o saldo virtual já desconta a reserva
# delas (medido em prod 30/10: reserva = unidades em 6 + 21 em 97,7% dos
# componentes; a 83955 solta a reserva na hora em que o pedido entra nela). A
# 83965 (Enviado Etiqueta, legado) vai junto da 21 por segurança.
_SITUACOES_QUE_RESERVAM = ("6", *_SITUACOES_ENVIADO_ETIQUETA_STR)
# Pedido Em aberto que já entrou na fila da NF (passou no check antes): a peça
# é dele — nunca é o "negativo" de um pedido conferido depois.
_STATUS_PECA_GARANTIDA = ("processando", "ok")
# Quem segura a peça no espelho: só pedido dos últimos 30 dias e nunca o
# excluído. O espelho tem fantasma (21 de 2025, 6 de maio que nunca saíram) —
# sem a janela ele entraria na fila FIFO e absorveria o déficit.
_JANELA_SEGURAM = timedelta(days=30)


def _peca(produto_id: int | None, sku: str | None) -> str:
    """Chave da peça no FIFO: o id do produto no Bling (o mesmo do componente
    do kit); sem id, o SKU."""
    return f"id:{int(produto_id)}" if produto_id else f"sku:{sku}"


def _segura_peca(corte: datetime) -> tuple:
    """Filtros do espelho pra quem segura peça no Bling: situação que reserva,
    dentro da janela e sem linha 'excluido' do MESMO pedido no Bling (mesmo
    `bling_id`). Pelo número não: pedido excluído e reimportado ganha outro
    `bling_id` com o mesmo número, e a versão viva continua segurando a peça."""
    excluido = aliased(BlingOrder)
    return (
        BlingOrder.situacao.in_(_SITUACOES_QUE_RESERVAM),
        BlingOrder.data >= corte,
        ~exists().where(
            excluido.bling_id == BlingOrder.bling_id, excluido.situacao == "excluido"
        ),
    )


_ANTIGO = datetime.min.replace(tzinfo=UTC)


def _linhas_vivas(rows) -> dict[str, tuple]:
    """numero → (linha que decide, linhas dos itens) — DETERMINÍSTICO.

    `bling_orders` tem uma linha por item e pode ter mais de um `bling_id` pro
    mesmo número (pedido excluído e reimportado). Quem decide a situação e a
    ordem de entrada é a linha VIVA (não 'excluido') mais recente: maior
    `bling_id`, depois `updated_at`. Só os itens desse `bling_id` contam — a
    versão excluída não soma peça nem empresta a situação dela."""
    por_numero: dict[str, list] = {}
    for r in rows:
        por_numero.setdefault(r.numero, []).append(r)
    out: dict[str, tuple] = {}
    for numero, rs in por_numero.items():
        dono = max(
            rs,
            key=lambda r: (
                str(r.situacao or "") != "excluido",
                int(r.bling_id or 0),
                r.updated_at or _ANTIGO,
            ),
        )
        vistos: set[tuple] = set()
        itens = []
        for r in sorted(rs, key=lambda r: (r.item_index or 0, r.item_codigo or "")):
            chave = (r.item_index, r.item_codigo)
            if r.bling_id != dono.bling_id or chave in vistos:
                continue
            vistos.add(chave)
            itens.append(r)
        out[numero] = (dono, itens)
    return out


async def _composicao_kits(
    session: AsyncSession, kit_ids: set[int]
) -> dict[int, list[tuple[int, float]]]:
    """kit (id Bling) → [(componente, quantidade)] do cache `bling_kit_components`."""
    if not kit_ids:
        return {}
    comp: dict[int, list[tuple[int, float]]] = {}
    for r in (
        await session.execute(
            select(
                BlingKitComponent.kit_bling_product_id,
                BlingKitComponent.component_bling_product_id,
                BlingKitComponent.quantidade,
            ).where(BlingKitComponent.kit_bling_product_id.in_(kit_ids))
        )
    ).all():
        comp.setdefault(int(r.kit_bling_product_id), []).append(
            (int(r.component_bling_product_id), float(r.quantidade or 1))
        )
    return comp


async def _kits_sem_composicao(
    session: AsyncSession, numeros: list[str], corte: datetime
) -> set[int]:
    """Kits (`formato='E'`) SEM composição no cache que estão no lote ou
    seguram peça no espelho. Não dá pra saber qual componente eles prendem —
    o saldo deles vai na mesma leitura do Bling pra ver se algum está curto."""
    kits = select(Product.bling_product_id).where(
        Product.formato == "E", Product.bling_product_id.is_not(None)
    )
    com_composicao = select(BlingKitComponent.kit_bling_product_id)
    return {
        int(k)
        for k in (
            await session.execute(
                select(BlingOrder.item_produto_id)
                .where(BlingOrder.item_produto_id.in_(kits))
                .where(BlingOrder.item_produto_id.not_in(com_composicao))
                .where(or_(BlingOrder.numero.in_(numeros), and_(*_segura_peca(corte))))
                .distinct()
            )
        ).scalars().all()
        if k
    }


def _num(valor) -> float | None:
    try:
        return None if valor is None else float(valor)
    except (TypeError, ValueError):
        return None


async def _saldos_bling(
    client, produto_ids: set[int]
) -> dict[int, tuple[float | None, float | None]]:
    """produto → (saldo virtual, saldo físico) numa leitura só do Bling:
    `GET /estoques/saldos` em lotes de 50 ids, os dois da MESMA resposta (foto
    consistente; 1 chamada a cada 50 produtos, em vez de 1 `get_product` por
    SKU + 1 a mais pro físico). Vale também pro kit (formato E): o Bling
    devolve o saldo dele como devolve no `get_product`.

    Lote que falha só fica de fora (log) — os que responderam valem. Produto
    sem leitura (lote que falhou ou id que o Bling não devolveu) NÃO entra no
    mapa: quem chama ADIA o pedido que depende dele, nunca o deixa passar sem
    conferência."""
    ids = sorted(produto_ids)
    out: dict[int, tuple[float | None, float | None]] = {}
    for i in range(0, len(ids), 50):
        lote = ids[i : i + 50]
        try:
            r = await client._request(  # noqa: SLF001
                "GET",
                "/estoques/saldos",
                params=[("idsProdutos[]", str(b)) for b in lote],
            )
            r.raise_for_status()
            linhas = (r.json() or {}).get("data") or []
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "nf_sem_estoque_bling_falhou",
                produtos=len(lote),
                primeiro=lote[0],
                erro=str(exc)[:200],
            )
            continue
        for row in linhas:
            try:
                pid = int((row.get("produto") or {}).get("id") or 0)
            except (TypeError, ValueError, AttributeError):
                continue
            if pid:
                out[pid] = (
                    _num(row.get("saldoVirtualTotal")),
                    _num(row.get("saldoFisicoTotal")),
                )
    return out


class _SemEstoque(NamedTuple):
    # numero → SKUs: pedidos DO LOTE que estouram o saldo (vão pra 83955).
    lote: dict[str, list[str]]
    # numero → SKUs: o FIFO aponta (com certeza), mas o pedido NÃO está no lote
    # (ex.: ML / Amazon que o sweep não confere) — nunca é movido daqui, só
    # avisado.
    fora_do_lote: dict[str, list[str]]
    # numero → SKUs sem leitura no Bling: pedido do lote ADIADO nesta passada
    # (nem 83955, nem fila, nem marca) — a próxima confere de novo.
    adiados: dict[str, list[str]]
    # Kits sem composição no cache segurando peça curta com pedido do lote na
    # dúvida por causa deles (aviso).
    kits_sem_composicao: list[int]
    # numero → SKUs: a conta com o físico e a só com o virtual discordam
    # (uma manda pra 83955, a outra deixa). ADIADO, como o sem leitura, até o
    # prazo (`_aplicar_prazo_duvida`); vencido, sai daqui pra `lote` ou pra fila.
    duvidas: dict[str, list[str]] = {}  # noqa: RUF012 — nunca mutado
    # Das dúvidas, quem vai pra 83955 quando o prazo vencer (as outras ficam com
    # a peça): regra do físico; com kit sem composição suspeito, a do virtual.
    vencem_83955: frozenset[str] = frozenset()
    duvida_pelo_virtual: bool = False
    # M-708 (Estoque de venda, `_sem_estoque_fifo`): a posição da chave usada nesta volta —
    # None = Desligado (a conta de hoje, letra por letra); "ligada" = a conta pelo Estoque
    # (`_conferir_pelo_estoque`); "observar" = a conta de hoje + as `notas` do que o Estoque faria.
    estoque_venda: str | None = None
    # numero → por que o pedido espera a volta seguinte pela conta do Estoque (leitura incompleta,
    # troca recente, estrutura do kit): o texto dos pulados do Enfileirar (sem citar o Bling).
    motivos: dict[str, str] = {}  # noqa: RUF012 — nunca mutado
    # numero → a anotação no motivo do painel (`_anotar_estoque_venda`, à frente do de hoje).
    notas: dict[str, str] = {}  # noqa: RUF012 — nunca mutado
    # numero → {peça curta: Disponível} de quem vai (Ligado) ou iria (Observar) para 83955 pelo
    # Estoque.
    disponiveis: dict[str, dict[str, int]] = {}  # noqa: RUF012 — nunca mutado
    # numero → SKUs: (Ligado, pela reserva) reservado num armazém sem a peça, com o número tendo
    # saldo em outro — espera (está em `adiados`); o Alterar do pedido mostra como falta.
    armazem_vazio: dict[str, list[str]] = {}  # noqa: RUF012 — nunca mutado


def _nada() -> _SemEstoque:
    return _SemEstoque({}, {}, {}, [], {}, frozenset(), False)


async def _pedidos_sem_estoque(
    session: AsyncSession, numeros: list[str]
) -> dict[str, list[str]]:
    """Pedidos do lote que estouram o saldo VIRTUAL com CERTEZA — conferido
    AO VIVO, por FIFO. Devolve numero → SKUs do pedido. Só confere (não mexe
    no relógio da dúvida): o negativo fora do lote, os adiados por falta de
    leitura e as dúvidas físico × virtual ficam de fora daqui; quem enfileira
    usa `_sem_estoque_fifo` e respeita adiados e dúvidas."""
    return (await _sem_estoque_fifo(session, numeros, prazo=False)).lote


async def _sem_estoque_fifo(
    session: AsyncSession, numeros: list[str], *, prazo: bool = True
) -> _SemEstoque:
    """Quem estoura o saldo VIRTUAL — conferido AO VIVO, por FIFO.

    `prazo=False`: só confere (nada no Redis) — a dúvida volta crua em
    `duvidas`, sem o relógio decidir (conferência de quem só olha). Ver
    `_conferir_sem_estoque` (a regra) e `_aplicar_prazo_duvida` (o prazo).

    M-708 (Estoque de venda): com a chave em Desligado, exatamente isto (nada é lido do Estoque).
    Em Ligado a conta é a do Estoque (`_conferir_pelo_estoque`, uma leitura por volta, depois da
    Prioridade); em Observar, a de hoje e, além disso, as `notas` do que o Estoque faria.
    """
    leitura = await _leitura_estoque_venda() if numeros else None
    if leitura is not None and leitura.ligado:
        res = await _conferir_pelo_estoque_seguro(session, numeros, leitura)
    else:
        res = await _conferir_sem_estoque(session, numeros)
    if prazo and numeros:
        res = await _aplicar_prazo_duvida(numeros, res)
    if leitura is not None and leitura.observar:
        res = await _observar_pelo_estoque(session, numeros, leitura, res)
    return res


async def _conferir_sem_estoque(session: AsyncSession, numeros: list[str]) -> _SemEstoque:
    """Quem estoura o saldo VIRTUAL — conferido AO VIVO, por FIFO.

    A fonte é o Bling (`GET /estoques/saldos` → `saldoVirtualTotal`), nunca o
    `products.stock` local: o sync clampa negativo pra 0 no cache (pro push),
    então o local é estruturalmente cego pra saldo negativo. O virtual já
    desconta a reserva dos pedidos em aberto: 0 ainda é atendível, negativo é
    que falta peça. O check local (best-effort) só vale sem integração Bling
    ou pra item sem id de produto (o Bling não reserva o que não tem produto).

    FIFO (Eduardo 30/10): negativo NÃO derruba todo pedido com o SKU — a peça
    fica com os mais antigos (ordem de entrada no Bling) e só os MAIS NOVOS que
    estouram o déficit são o negativo (`estoque_fifo.negativos_fifo`). Quem
    segura a peça sai do espelho local (`bling_orders` nas situações que
    reservam, 30 dias, de qualquer loja). Kit com composição no cache conta
    SEMPRE pelos componentes, no lote e entre quem segura — é neles que o
    Bling reserva (b026.12.18 e b026.18.24 disputam a b026.18; o kit "+"
    dg075.pi+a004.pi disputa a dg075.pi com o simples), e o saldo do próprio
    kit não acompanha o componente. UMA leitura no Bling (`_saldos_bling`)
    traz o virtual e o físico de tudo: com peça curta, o físico deixa a
    reserva de pedido que ainda não entrou no espelho com ele (é o mais novo),
    não com os conhecidos.

    Na dúvida, adia: pedido do lote que leva produto/componente SEM leitura no
    Bling (lote da consulta que falhou, id que não voltou) não vai pra 83955
    nem pra fila nesta passada — sai em `adiados` e a próxima confere de novo.
    A exceção é o pedido que já estoura uma peça LIDA: esse vai (é certo,
    qualquer que seja o saldo da outra peça).

    Dúvida do físico (`estoque_fifo.conferir_fifo`): só vai pra 83955 quem as
    DUAS contas (com o físico e só com o virtual) mandam. Quando discordam, o
    pedido sai em `duvidas` (adiado): a reserva que o espelho não vê pode ser
    de um pedido MAIS ANTIGO que ainda não entrou (30/10: o 306580 chegou
    depois do 306581) — o espelho alcança o Bling em minutos (pelo webhook)
    ou até a varredura de hora em hora (webhook perdido). Kit SEM
    composição no cache com saldo negativo (ou sem leitura) prende peça que o
    espelho não enxerga como dele: ele não desliga mais o físico de tudo — os
    pedidos que dependem do físico caem na dúvida e, vencido o prazo, decide o
    virtual (e sai o aviso do kit).
    """
    if not numeros:
        return _nada()
    colunas = (
        BlingOrder.numero,
        BlingOrder.bling_id,
        BlingOrder.item_index,
        BlingOrder.item_codigo,
        BlingOrder.item_produto_id,
        BlingOrder.item_quantidade,
        BlingOrder.situacao,
        BlingOrder.updated_at,
    )
    vivos_lote = _linhas_vivas(
        (
            await session.execute(
                select(*colunas)
                .where(BlingOrder.numero.in_(numeros))
                .where(BlingOrder.item_codigo.is_not(None))
                .distinct()
            )
        ).all()
    )
    linhas_lote = [r for _dono, rs in vivos_lote.values() for r in rs]
    skus = {r.item_codigo for r in linhas_lote if r.item_codigo}
    if not skus:
        return _nada()
    pid_por_sku: dict[str, int] = {}
    for r in linhas_lote:
        if r.item_codigo and r.item_produto_id:
            pid_por_sku.setdefault(r.item_codigo, int(r.item_produto_id))
    pids_lote = {
        int(r.item_produto_id or pid_por_sku.get(r.item_codigo) or 0) for r in linhas_lote
    } - {0}

    client = await nf_emissao_gerar._bling_client_opt(session)
    corte = datetime.now(UTC) - _JANELA_SEGURAM
    sem_composicao = await _kits_sem_composicao(session, numeros, corte)
    # Kit com composição no cache → abre nos componentes (sempre, com o Bling
    # em mãos). Sem o Bling não há saldo de componente: tudo fica pelo SKU.
    expandir: dict[int, list[tuple[int, float]]] = (
        await _composicao_kits(session, pids_lote) if client is not None else {}
    )
    bling: dict[int, tuple[float | None, float | None]] = {}

    def _virtual(pid: int | None) -> float | None:
        return bling.get(pid, (None, None))[0] if pid is not None else None

    def _pecas_do_item(r) -> dict[str, float]:
        qtd = float(r.item_quantidade) if r.item_quantidade is not None else 1.0
        if qtd <= 0:
            return {}
        pid = int(r.item_produto_id or pid_por_sku.get(r.item_codigo) or 0) or None
        if pid in expandir:
            out: dict[str, float] = {}
            for c, q in expandir[pid]:
                out[_peca(c, None)] = out.get(_peca(c, None), 0.0) + qtd * q
            return out
        return {_peca(pid, r.item_codigo): qtd}

    # peça → saldo virtual. Peça fora do mapa é desconhecida e não bloqueia.
    saldos: dict[str, float] = {}
    # Peças que o Bling devia ter lido e não leu: o pedido que depende delas
    # é ADIADO (nunca passa sem conferência).
    sem_leitura: set[str] = set()
    fallback_local: set[str] = set()
    if client is None:
        logger.warning("nf_sem_estoque_sem_bling_fallback_local", skus=len(skus))
        fallback_local = set(skus)
    else:
        componentes = {c for comps in expandir.values() for c, _q in comps}
        pedidos_ao_bling = (pids_lote - set(expandir)) | componentes
        bling = await _saldos_bling(client, pedidos_ao_bling | sem_composicao)
        for pid in pedidos_ao_bling:
            saldo = _virtual(pid)
            if saldo is None:
                sem_leitura.add(_peca(pid, None))
            else:
                saldos[_peca(pid, None)] = saldo
        # Item sem id de produto: o Bling não tem o que ler (nem reserva).
        fallback_local = {s for s in skus if s not in pid_por_sku}
    if fallback_local:
        for sku, stock in (
            await session.execute(
                select(Product.sku, func.min(Product.stock))
                .where(Product.sku.in_(fallback_local), Product.stock < 0)
                .group_by(Product.sku)
            )
        ).all():
            saldos[_peca(pid_por_sku.get(sku), sku)] = float(stock)

    # numero → linhas dos itens (o lote agora; quem segura a peça, adiante).
    linhas: dict[str, list] = {n: rs for n, (_d, rs) in vivos_lote.items()}

    def _skus_com(numero: str, pecas_alvo: set[str]) -> list[str]:
        """SKUs (na ordem dos itens) do pedido que levam alguma das peças."""
        out: list[str] = []
        for r in linhas.get(numero, []):
            if pecas_alvo & set(_pecas_do_item(r)) and r.item_codigo not in out:
                out.append(r.item_codigo)
        return out

    sem_leitura_lote = {
        n: s for n in dict.fromkeys(numeros) if (s := _skus_com(n, sem_leitura))
    }

    curtas = {p for p, v in saldos.items() if v < 0}
    if not curtas:
        if sem_leitura_lote:
            logger.warning(
                "nf_sem_estoque_adiado_sem_leitura",
                pedidos=sem_leitura_lote,
                pecas=sorted(sem_leitura),
            )
        return _nada()._replace(adiados=sem_leitura_lote)
    pids_curtos = {int(p[3:]) for p in curtas if p.startswith("id:")}
    skus_curtos = {p[4:] for p in curtas if p.startswith("sku:")}
    if pids_curtos and client is not None:
        # Kits FORA do lote que levam peça curta também seguram a peça no
        # Bling — abertos nos componentes, como os do lote.
        kits_fora = {
            int(k)
            for k in (
                await session.execute(
                    select(BlingKitComponent.kit_bling_product_id)
                    .where(BlingKitComponent.component_bling_product_id.in_(pids_curtos))
                    .distinct()
                )
            ).scalars().all()
        } - set(expandir)
        expandir.update(await _composicao_kits(session, kits_fora))

    # Quem segura alguma peça curta: os pedidos nas situações que reservam (de
    # qualquer loja/plataforma, não só os do lote) + o próprio lote.
    filtros = []
    if pids_curtos or expandir:
        filtros.append(BlingOrder.item_produto_id.in_(pids_curtos | set(expandir)))
    if skus_curtos:
        filtros.append(BlingOrder.item_codigo.in_(skus_curtos))
    seguram = (
        await session.execute(
            select(*colunas)
            .where(*_segura_peca(corte))
            .where(BlingOrder.item_codigo.is_not(None))
            .where(or_(*filtros))
            .distinct()
        )
    ).all()
    lote = set(numeros)
    vivos_fora = _linhas_vivas(r for r in seguram if r.numero not in lote)
    linhas.update({n: rs for n, (_d, rs) in vivos_fora.items()})
    donos = {n: d for n, (d, _rs) in (*vivos_lote.items(), *vivos_fora.items())}
    pecas: dict[str, dict[str, float]] = {}
    for numero, rs in linhas.items():
        soma = pecas.setdefault(numero, {})
        for r in rs:
            for p, q in _pecas_do_item(r).items():
                if p in curtas:
                    soma[p] = soma.get(p, 0.0) + q
    na_fila = {
        n
        for n, st in (
            await session.execute(
                select(NfFaturamento.pedido_bling, NfFaturamento.status_faturamento)
                .where(NfFaturamento.pedido_bling.in_(set(pecas) - lote))
            )
        ).all()
        if st in _STATUS_PECA_GARANTIDA
    }
    # Físico das peças curtas, da MESMA leitura. Kit SEM composição fica só no
    # virtual: o físico do kit não enxerga a reserva dos outros SKUs que levam
    # o mesmo componente. É o físico que separa a reserva dos pedidos que o
    # espelho já conhece da de quem ainda não entrou (ingest atrasado de 30/10).
    fisicos = {
        _peca(pid, None): bling[pid][1]
        for pid in pids_curtos - sem_composicao
        if pid in bling and bling[pid][1] is not None
    }
    # Kit SEM composição no cache com saldo negativo (ou sem leitura) prende
    # componente que o espelho não enxerga como dele: a reserva dele cairia
    # nos "que ainda não entraram" e o déficit do físico encolheria. Não
    # desliga o físico de tudo: quem depende dele fica na dúvida e, vencido o
    # prazo, decide o virtual (o lado seguro contra vender sem peça).
    suspeitos = sorted(
        k for k in sem_composicao if (v := _virtual(k)) is None or v < 0
    )
    conf = conferir_fifo(
        saldos,
        [
            PedidoPecas(
                numero=n,
                ordem=int(donos[n].bling_id) if donos[n].bling_id else None,
                pecas=p,
                reserva=str(donos[n].situacao or "") in _SITUACOES_QUE_RESERVAM,
                garantido=(
                    str(donos[n].situacao or "") in _SITUACOES_ENVIADO_ETIQUETA_STR
                    or n in na_fila
                ),
            )
            for n, p in pecas.items()
            if p
        ],
        fisicos,
    )
    certos = conf.certos
    em_duvida = conf.duvidas
    regra_do_prazo = conf.pelo_virtual if suspeitos else conf.pelo_fisico

    faltando = {
        n: s
        for n in dict.fromkeys(numeros)
        if n in certos and (s := _skus_com(n, certos[n]))
    }
    duvidas = {
        n: s
        for n in dict.fromkeys(numeros)
        if n in em_duvida and n not in faltando and (s := _skus_com(n, em_duvida[n]))
    }
    fora = {
        n: s
        for n in sorted(set(certos) - lote)
        if (s := _skus_com(n, certos[n]))
    }
    adiados = {n: s for n, s in sem_leitura_lote.items() if n not in faltando}
    kits_aviso = suspeitos if duvidas else []
    poupados = sorted(
        n
        for n in lote
        if pecas.get(n) and n not in faltando and n not in adiados and n not in duvidas
    )
    if poupados:
        # Tinham peça com saldo negativo, mas são os mais antigos: a peça é deles.
        logger.info("nf_sem_estoque_fifo_poupados", pedidos=poupados)
    if adiados:
        logger.warning(
            "nf_sem_estoque_adiado_sem_leitura", pedidos=adiados, pecas=sorted(sem_leitura)
        )
    if duvidas:
        logger.warning(
            "nf_sem_estoque_duvida_fisico_virtual",
            pedidos=duvidas,
            kits_sem_composicao=suspeitos,
            fisicos={p: fisicos[p] for p in sorted(fisicos)},
        )
    if fora:
        # O negativo é um pedido que ninguém conferiu agora (ex.: ML/Amazon fora
        # do sweep): não move sozinho — quem chama decide se avisa.
        logger.warning("nf_sem_estoque_fifo_negativo_fora_do_lote", pedidos=fora)
    return _SemEstoque(
        faltando,
        fora,
        adiados,
        kits_aviso,
        duvidas,
        frozenset(n for n in duvidas if n in regra_do_prazo),
        bool(suspeitos),
    )


async def _aplicar_prazo_duvida(numeros: list[str], res: _SemEstoque) -> _SemEstoque:
    """Prazo da dúvida físico × virtual: o relógio do 1º adiamento fica no
    Redis (chave por pedido, validade de um dia). Dentro do prazo o pedido
    segue ADIADO; vencido, decide a regra do prazo — a do físico (a peça fica
    com quem o espelho conhece) ou, com kit sem composição suspeito, a do
    virtual — com warning. Pedido do lote que saiu da dúvida zera o relógio.
    Redis fora = sem relógio: a dúvida segue adiada (nunca 83955 no escuro) e
    fica o warning."""
    from app.services import nf_auto_enfileirar as auto

    zerar = [n for n in dict.fromkeys(numeros) if n not in res.duvidas and n not in res.adiados]
    relogio = await auto.relogio_adiamento("duvida", list(res.duvidas), zerar=zerar)
    if not res.duvidas:
        return res
    if relogio is None:
        logger.warning("nf_sem_estoque_duvida_sem_relogio", pedidos=res.duvidas)
        return res
    # Quem também está sem leitura segue adiado (sem teto) até o Bling ler.
    vencidas = [
        n
        for n in res.duvidas
        if n not in res.adiados and relogio.get(n, 0.0) >= auto.PRAZO_DUVIDA_S
    ]
    if not vencidas:
        return res
    vao = {n: res.duvidas[n] for n in vencidas if n in res.vencem_83955}
    logger.warning(
        "nf_sem_estoque_duvida_vencida",
        regra="virtual (kit sem composição)" if res.duvida_pelo_virtual else "fisico",
        vao_83955=vao,
        ficam=sorted(set(vencidas) - set(vao)),
        minutos={n: round(relogio[n] / 60, 1) for n in vencidas},
    )
    lote = {
        n: s
        for n in dict.fromkeys(numeros)
        if (s := res.lote.get(n) or vao.get(n))
    }
    return res._replace(
        lote=lote,
        duvidas={n: s for n, s in res.duvidas.items() if n not in vencidas},
    )


# --------------------------------------------------------------------------- Estoque de venda
# M-708 (10/12/2026; pedido do dono: "A Prioridade, o Flex, os anúncios e a trava da nota passam a
# usar o Estoque do DaVinci, todos juntos"). A trava da NF (o robô a cada 2 min e o Enfileirar) e o
# Alterar do pedido (services/pedido_alteracoes) seguem a chave do Estoque de venda
# (services/saldo_lojas_erp, M-705), a mesma da Prioridade e do Flex:
#   * Desligado: nada daqui roda — a conta de hoje, pelo Bling, letra por letra.
#   * Ligado (`_conferir_pelo_estoque`; decisão do dono, 10/12 13:40): a trava confere pela
#     RESERVA do Estoque (erp_local/reserva_conferencia), não pela soma do número. A reserva pelos
#     pedidos chega de 2 a 55 s depois do pedido e o robô roda a cada 2 min: pela soma, 2 pedidos
#     saíam para 1 peça. Agora o pedido que o Estoque ainda NÃO reservou (fora do livro, reserva
#     velha, itens de antes, troca recente ainda não refeita) espera a volta seguinte, com o motivo
#     à vista; o que o Estoque tentou reservar e não achou a peça (não encontrado, estrutura, em
#     conferência…) fica segurado, com o motivo; o item sem produto no Bling (produto.id 0) cai na
#     mesma regra (o Estoque reserva pelo código). O reservado confere pela reserva dele: as peças
#     do livro no armazém em que estão; Disponível (Físico − Reservado, já sem a reserva do próprio
#     pedido) 0 ou mais passa; −k: entre os donos da peça (todos os pedidos vivos que a seguram), os
#     mais novos que somam k vão para Aguardando Cancelamento (o FIFO de sempre,
#     `estoque_fifo.negativos_fifo`). Quem ficaria sem a peça mas tem o número com saldo em outro
#     armazém (fora .cd e .dv) espera, com o motivo — nunca vai para Aguardando Cancelamento com a
#     peça em casa. Reserva pelos pedidos fora de "ligada", ERP sem resposta, leitura incompleta ou
#     erro na conta: ninguém vai para Aguardando Cancelamento, o Bling não é lido e todos esperam.
#   * Observar: a conta de hoje e, além disso, a do Estoque decide e só anota, no motivo do painel:
#     "Observar · pelo Estoque iria para Aguardando Cancelamento (dg056: Disponível −1)".

# Em Aberto, Em digitação e Verificar Cancelamento: os pedidos que o Estoque reserva (o Bling não
# reservava o 83962; erp_local/reserva_pedidos.VIVAS_FIXAS).
_SITUACOES_QUE_O_ESTOQUE_RESERVA = frozenset({"6", "21", "83962"})
# Item 4: troca de código mais nova que isto pode ainda não estar refeita na reserva do Estoque. O
# Estoque refaz em ~60 s depois de ver o pedido trocado, mas a hora da trilha (margem_audit) é a do
# começo da transação de quem trocou, e a volta da NF fala com o Bling por minutos antes do commit.
_TROCA_RECENTE = timedelta(minutes=10)
# O livro da reserva pelos pedidos (erp_local/reserva_conferencia), até 500 pedidos por pergunta.
_ROTA_RESERVA = "/api/erp-local/estoque/reserva-pedidos/conferencia"
_RESERVA_LOTE = 500
# O que o item do livro diz sem segurar o pedido: reservou a peça, ou não leva peça (serviço).
_RESERVA_SEM_FALTA = frozenset({"pecas", "servico"})
_RESULTADO_DA_RESERVA = {
    "nao_encontrado": "não está no Estoque",
    "sem_codigo": "item sem código",
    "quantidade": "quantidade que não reserva",
    "estrutura": "estrutura do kit",
    "conferencia": "em conferência",
}
# Decisão do dono (10/12, 13:40; o par de erp_local/estoque_venda.FORA_DA_VENDA): o .cd e o .dv
# não entram no número; o saldo deles não conta como "o número tem em outro armazém".
_FORA_DA_VENDA = frozenset({".cd", ".dv"})
# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None
# As anotações no motivo do painel (`erro_faturamento`), à frente do motivo de hoje.
_PREFIXO_OBSERVAR = "Observar · "
_PREFIXO_ESPERA = "Estoque de venda: "
_SEPARADOR_NOTA = " | "


async def _leitura_estoque_venda() -> saldo_lojas_erp.Leitura | None:
    """A leitura do Estoque de venda desta volta, ou None = Desligado (a conta de hoje).

    A posição guardada (Redis, a da última leitura completa, a mesma que a Prioridade e o Flex do
    anúncio veem) decide se lê: Desligado = None, sem chamada nenhuma. Senão, UMA leitura fresca do
    ERP (`ler_saldos`); ele dizendo Desligado agora (a chave voltou ou um motor parou) também é
    None. ERP sem resposta: a leitura vem incompleta na posição guardada — em Ligado ninguém decide
    nada com ela."""
    try:
        if await saldo_lojas_erp.estado() == saldo_lojas_erp.DESLIGADO:
            return None
    except Exception:  # noqa: BLE001 — a chave nunca derruba a conta de hoje
        logger.exception("nf_estoque_venda_estado_falhou")
        return None
    try:
        leitura = await saldo_lojas_erp.ler_saldos()
    except Exception:  # noqa: BLE001
        logger.exception("nf_estoque_venda_leitura_falhou")
        posicao = await saldo_lojas_erp.estado()
        leitura = saldo_lojas_erp.Leitura(estado=posicao, chave=posicao, motivo="erro na leitura")
    return None if leitura.estado == saldo_lojas_erp.DESLIGADO else leitura


def _erp_estoque() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=30,
        transport=_TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": "trava da nf",  # só letras simples
        },
    )


def _com_sinal(valor: float) -> str:
    v = int(valor)
    return f"−{abs(v)}" if v < 0 else str(v)


def nota_observar(disponiveis: dict[str, int]) -> str:
    """"Observar · pelo Estoque iria para Aguardando Cancelamento (dg056: Disponível −1)"."""
    pecas = "; ".join(f"{p}: Disponível {_com_sinal(v)}" for p, v in sorted(disponiveis.items()))
    return f"{_PREFIXO_OBSERVAR}pelo Estoque iria para Aguardando Cancelamento ({pecas})"


def _motivo_espera(razao: str) -> str:
    return f"{_PREFIXO_ESPERA}{razao} — o pedido espera a próxima volta"


async def _trocas_recentes(session: AsyncSession) -> dict[tuple[str, str, str], float]:
    """(numero, código antigo, código novo) → unidades das trocas de código dos últimos
    `_TROCA_RECENTE`: a trilha da Margem (`acao='sku'`: a Prioridade, o Flex e a troca do
    Atendimento) e as ALTERAÇÕES do pedido (o Alterar e a Prioridade do número, M-295; a mesma
    troca nas duas conta uma vez). Unidades: as do Alterar; sem elas, as do item novo no espelho;
    sem item, 1."""
    desde = datetime.now(UTC) - _TROCA_RECENTE
    feitas: dict[tuple[str, str, str], float | None] = {}

    def _chave(numero, antigo, novo) -> tuple[str, str, str] | None:
        c = (str(numero or "").strip(), _sku_min(antigo), _sku_min(novo))
        return c if all(c) and c[1] != c[2] else None

    for numero, antigo, novo in (
        await session.execute(
            select(MargemAudit.pedido_bling, MargemAudit.valor_antigo, MargemAudit.valor_novo)
            .where(MargemAudit.acao == "sku", MargemAudit.created_at >= desde)
        )
    ).all():
        if (c := _chave(numero, antigo, novo)) is not None:
            feitas.setdefault(c, None)
    for numero, antes, depois, dados in (
        await session.execute(
            select(
                PedidoAlteracao.numero,
                PedidoAlteracao.sku_antes,
                PedidoAlteracao.sku_depois,
                PedidoAlteracao.dados,
            ).where(
                PedidoAlteracao.tipo == TIPO_PRODUTO_TROCADO, PedidoAlteracao.quando >= desde
            )
        )
    ).all():
        if (c := _chave(numero, antes, depois)) is None:
            continue
        q = _num((dados or {}).get("quantidade")) if isinstance(dados, dict) else None
        feitas[c] = feitas.get(c) or (q if q and q > 0 else None)
    sem_qtd = {n for (n, _a, _b), q in feitas.items() if q is None}
    atuais: dict[tuple[str, str], float] = {}
    if sem_qtd:
        rows = (
            await session.execute(
                select(
                    BlingOrder.numero,
                    BlingOrder.bling_id,
                    BlingOrder.item_index,
                    BlingOrder.item_codigo,
                    BlingOrder.item_quantidade,
                    BlingOrder.situacao,
                    BlingOrder.updated_at,
                )
                .where(BlingOrder.numero.in_(sem_qtd), BlingOrder.item_codigo.is_not(None))
                .distinct()
            )
        ).all()
        for numero, (_dono, rs) in _linhas_vivas(rows).items():
            for r in rs:
                k = (numero, _sku_min(r.item_codigo))
                atuais[k] = atuais.get(k, 0.0) + float(r.item_quantidade or 1)
    return {c: (q or atuais.get((c[0], c[2])) or 1.0) for c, q in feitas.items()}


def _sku_min(sku) -> str:
    return str(sku or "").strip().lower()


def _item_da_reserva(codigo, quantidade) -> tuple[str, str]:
    """O item do pedido como o livro da reserva o guarda (reserva_pedidos._chave_item): o código
    sem os espaços das pontas e a quantidade como texto decimal ("1", "2.5"); a que não reserva
    (vazia, 0, negativa) fica como veio. PURA."""
    c = str(codigo or "").strip()
    q = None
    if quantidade is not None and not isinstance(quantidade, bool):
        try:
            q = Decimal(str(quantidade).strip())
        except (InvalidOperation, ValueError):
            q = None
    if q is not None and q.is_finite() and Decimal(0) < q <= Decimal("9999999"):
        return c, format(q.normalize(), "f")
    return c, "" if quantidade is None else str(quantidade).strip()[:40]


def _sem_peca(item: dict) -> str:
    """"zz9 (não está no Estoque)" — o item que o Estoque tentou reservar e não achou a peça."""
    rotulo = _RESULTADO_DA_RESERVA.get(str(item.get("resultado")), str(item.get("resultado")))
    motivo = item.get("motivo")
    return f"{item.get('codigo')} ({rotulo}{': ' + str(motivo) if motivo else ''})"


async def _reserva_do_estoque(bling_ids: list[int]) -> dict | None:
    """O livro da reserva pelos pedidos destes pedidos (erp_local/reserva_conferencia, só
    leitura), em perguntas de até `_RESERVA_LOTE`. None = não deu para ler (ninguém passa)."""
    out: dict = {"reserva": None, "pedidos": {}, "pecas": {}}
    ids = sorted(set(bling_ids))
    try:
        async with _erp_estoque() as erp:
            for i in range(0, max(len(ids), 1), _RESERVA_LOTE):
                parte = ids[i : i + _RESERVA_LOTE]
                r = await erp.get(
                    _ROTA_RESERVA, params={"bling_ids": ",".join(str(b) for b in parte)}
                )
                r.raise_for_status()
                lido = r.json()
                if out["reserva"] not in (None, lido["reserva"]):
                    raise ValueError("a reserva mudou de posição no meio da leitura")
                out["reserva"] = lido["reserva"]
                out["pedidos"].update(lido["pedidos"])
                out["pecas"].update(lido["pecas"])
    except Exception as exc:  # noqa: BLE001 — ERP fora, resposta estranha: não sei
        logger.warning("nf_estoque_venda_reserva_falhou", erro=str(exc)[:200])
        return None
    return out


def _itens_do_livro(pedido: dict) -> Counter:
    return Counter(
        (str(i.get("codigo") or ""), str(i.get("quantidade") or ""))
        for i in pedido.get("itens") or []
    )


def _reserva_vai_mudar(
    espelho: Counter, pedido: dict, armazem_flex: str, trocados: set[str]
) -> str | None:
    """Por que a reserva deste pedido no livro ainda vai mudar (o Estoque refaz em até ~60 s), ou
    None: presa num erro do motor; itens do espelho ≠ itens do livro (reserva_pedidos.
    itens_diferem: o multiconjunto (código, quantidade)); o Flex do pedido mudou o armazém de
    saída de um item aberto sem o armazém no código (reserva_pedidos._mudou_saida); troca de código
    recente que nem o livro tem ainda. `espelho`: Counter de `_item_da_reserva`."""
    itens = pedido.get("itens") or []
    if pedido.get("pendente"):
        return f"o Estoque não conseguiu reservar ({pedido['pendente']})"
    if espelho != _itens_do_livro(pedido):
        return "a reserva do Estoque ainda tem os itens de antes"
    if any(i.get("saida") is not None and i["saida"] != armazem_flex for i in itens):
        return "a reserva do Estoque ainda tem o armazém do Flex de antes"
    if novos := sorted(trocados - {_sku_min(i.get("codigo")) for i in itens}):
        return f"troca de produto ainda não refeita no Estoque ({', '.join(novos)})"
    return None


async def _armazem_flex(session: AsyncSession, bling_ids) -> dict[int, str]:
    """{bling_id: ".sp"} — de onde o pedido Flex sai, como o Estoque o lê (reserva_pedidos.flex_sql:
    `flex_pedido.lote`, menos a conta que não sai da cidade da tag dela)."""
    ids = sorted({int(b) for b in bling_ids})
    if not ids:
        return {}
    rows = await session.execute(
        select(FlexPedido.bling_id, FlexPedido.lote, FlexPedido.tag_da_conta).where(
            FlexPedido.bling_id.in_(ids)
        )
    )
    return {
        int(b): "." + str(lote or "").strip().lower()
        for b, lote, tag in rows.all()
        if tag is not False
    }


def _numero_tem_em_outro_armazem(
    leitura: saldo_lojas_erp.Leitura, itens: list[dict], curtas: set[str]
) -> str | None:
    """"dg054.sp tem 5": o número de um item que leva a peça curta tem, em outro registro ativo
    (fora do .cd e do .dv), o item inteiro — o kit pelo registro de kit do armazém, que já é a
    menor peça ali. Quem ficaria sem a peça por estar reservado no armazém vazio espera, em vez de
    ir para Aguardando Cancelamento com o item em casa. `curtas`: os códigos das peças curtas."""
    for item in itens:
        try:
            q = max(float(item.get("quantidade") or 1), 1.0)
        except (TypeError, ValueError):
            q = 1.0
        c = _sku_min(item.get("codigo"))
        for cv in leitura.do_numero(leitura.numero_de(c)):
            if (
                cv.sku not in curtas
                and cv.ativo
                and cv.armazem
                and cv.armazem not in _FORA_DA_VENDA
                and (cv.disponivel or 0) >= q
            ):
                return f"{cv.sku} tem {cv.disponivel}"
    return None


async def _conferir_pelo_estoque(
    session: AsyncSession, numeros: list[str], leitura: saldo_lojas_erp.Leitura
) -> _SemEstoque:
    """Quem fica sem a peça pela RESERVA do Estoque (M-708, Ligado; Observar só anota com isto).

    `lote` (vão para Aguardando Cancelamento, com os códigos do pedido que levam a peça curta),
    `fora_do_lote` (o FIFO aponta um pedido fora desta volta: aviso, como hoje), `adiados` +
    `motivos` + `notas` (esperam a volta seguinte, sem marca: não reservado ainda, reserva com os
    itens de antes, peça que o Estoque não achou…) e `disponiveis` (as peças curtas de quem vai,
    pelo código das telas: dg054.ci). Nunca lê o Bling. Ver o bloco acima."""
    base = _nada()._replace(estoque_venda=leitura.estado)
    if not numeros:
        return base
    colunas = (
        BlingOrder.numero,
        BlingOrder.bling_id,
        BlingOrder.item_index,
        BlingOrder.item_codigo,
        BlingOrder.item_produto_id,
        BlingOrder.item_quantidade,
        BlingOrder.situacao,
        BlingOrder.updated_at,
    )
    vivos_lote = _linhas_vivas(
        (
            await session.execute(
                select(*colunas)
                .where(BlingOrder.numero.in_(numeros))
                .where(BlingOrder.item_codigo.is_not(None))
                .distinct()
            )
        ).all()
    )
    linhas: dict[str, list] = {n: rs for n, (_d, rs) in vivos_lote.items() if rs}
    lote_ordem = [n for n in dict.fromkeys(numeros) if n in linhas]
    if not lote_ordem:
        return base
    esperam: dict[str, list[str]] = {}
    razoes: dict[str, str] = {}

    def _codigos(numero: str) -> list[str]:
        return list(dict.fromkeys(r.item_codigo for r in linhas.get(numero, [])))

    def _resultado(**campos) -> _SemEstoque:
        if esperam:
            logger.warning("nf_estoque_venda_espera", estado=leitura.estado, pedidos=razoes)
        motivos = {n: _motivo_espera(r) for n, r in razoes.items()}
        return base._replace(adiados=esperam, motivos=motivos, notas=motivos, **campos)

    def _todos_esperam(razao: str) -> _SemEstoque:
        for n in lote_ordem:
            esperam[n], razoes[n] = _codigos(n), razao
        return _resultado()

    if not leitura.completa:
        return _todos_esperam(f"leitura incompleta ({leitura.motivo or 'sem detalhe'})")
    bling_de = {
        n: int(vivos_lote[n][0].bling_id) for n in lote_ordem if vivos_lote[n][0].bling_id
    }
    livro = await _reserva_do_estoque(list(bling_de.values()))
    if livro is None:
        return _todos_esperam("a reserva do Estoque não respondeu")
    if livro["reserva"] != "ligada":
        return _todos_esperam(f"a reserva do Estoque está {livro['reserva']}")
    trocas: dict[str, set[str]] = {}
    for n, _antigo, novo in await _trocas_recentes(session):
        trocas.setdefault(n, set()).add(novo)
    flex = await _armazem_flex(session, bling_de.values())

    pedidos: dict[str, dict] = livro["pedidos"]
    reservados: list[str] = []
    # bling_id → numero: quem segura peça no livro com a reserva ainda por mudar (o pedido vai
    # sair dela ou trocar de peça). Por essa peça ninguém vai para Aguardando Cancelamento agora.
    incertos: dict[int, str] = {}
    for n in lote_ordem:
        p = pedidos.get(str(bling_de[n])) if n in bling_de else None
        estado = (p or {}).get("estado")
        itens = (p or {}).get("itens") or []
        espelho = Counter(_item_da_reserva(r.item_codigo, r.item_quantidade) for r in linhas[n])
        if estado is None:
            razao = "o Estoque ainda não reservou este pedido"
        elif estado != "viva":
            razao = f"a reserva do Estoque deste pedido está {estado}"
        elif muda := _reserva_vai_mudar(
            espelho, p, flex.get(bling_de[n], ""), trocas.get(n, set())
        ):
            razao = muda
            incertos[bling_de[n]] = n
        elif sem := [i for i in itens if i.get("resultado") not in _RESERVA_SEM_FALTA]:
            esperam[n] = list(dict.fromkeys(str(i.get("codigo") or "") for i in sem))
            razoes[n] = "o Estoque não achou a peça: " + "; ".join(_sem_peca(i) for i in sem)
            continue
        else:
            reservados.append(n)
            continue
        esperam[n], razoes[n] = _codigos(n), razao

    pecas: dict[str, dict] = livro["pecas"]

    def _disponivel(chave: str) -> float | None:
        try:
            return float((pecas.get(chave) or {})["disponivel"])
        except (KeyError, TypeError, ValueError):
            return None

    curtas = {c for c in pecas if (d := _disponivel(c)) is not None and d < 0}
    lote = set(lote_ordem)
    numero_de_bid = {b: n for n, b in bling_de.items()}
    donos: dict[int, tuple[str, dict[str, float]]] = {}
    for c in sorted(curtas):
        for d in pecas[c].get("donos") or []:
            bid = int(d["bling_id"])
            numero = numero_de_bid.get(bid) or str(d.get("numero") or bid)
            if bid not in numero_de_bid and numero in lote:
                numero = f"{numero}#{bid}"  # outro bling_id do mesmo número (excluído e refeito)
            donos.setdefault(bid, (numero, {}))[1][c] = float(d.get("quantidade") or 0)
    fora_ids = sorted(b for b in donos if b not in numero_de_bid)
    situacao = {b: str(vivos_lote[n][0].situacao or "") for b, n in numero_de_bid.items()}
    na_fila: set[str] = set()
    if fora_ids:
        espelho_fora: dict[int, Counter] = {}
        numero_fora: dict[int, str] = {}
        for r in (
            await session.execute(
                select(
                    BlingOrder.bling_id,
                    BlingOrder.numero,
                    BlingOrder.item_codigo,
                    BlingOrder.item_quantidade,
                    BlingOrder.situacao,
                ).where(BlingOrder.bling_id.in_(fora_ids))
            )
        ).all():
            bid, sit = int(r.bling_id), str(r.situacao or "")
            if sit != "excluido" or bid not in situacao:
                situacao[bid] = sit
            if sit == "excluido":
                continue
            numero_fora[bid] = str(r.numero or "")
            if r.item_codigo is not None:
                espelho_fora.setdefault(bid, Counter())[
                    _item_da_reserva(r.item_codigo, r.item_quantidade)
                ] += 1
        # O livro deles (uma pergunta a mais, só com peça curta fora da volta).
        deles = await _reserva_do_estoque(fora_ids)
        flex_fora = await _armazem_flex(session, fora_ids)
        for bid in fora_ids:
            p = (deles or {}).get("pedidos", {}).get(str(bid))
            if (
                deles is None
                or deles["reserva"] != "ligada"
                or not p
                or p.get("estado") != "viva"
                or bid not in numero_fora
                or _reserva_vai_mudar(
                    espelho_fora.get(bid, Counter()),
                    p,
                    flex_fora.get(bid, ""),
                    trocas.get(numero_fora[bid], set()),
                )
            ):
                incertos[bid] = donos[bid][0]
        na_fila = {
            n
            for n, st in (
                await session.execute(
                    select(NfFaturamento.pedido_bling, NfFaturamento.status_faturamento).where(
                        NfFaturamento.pedido_bling.in_({donos[b][0] for b in fora_ids})
                    )
                )
            ).all()
            if st in _STATUS_PECA_GARANTIDA
        }
    negativos = (
        negativos_fifo(
            {c: _disponivel(c) for c in curtas},
            [
                PedidoPecas(
                    numero=numero,
                    ordem=bid,
                    pecas=pp,
                    reserva=True,
                    garantido=(
                        situacao.get(bid, "") in _SITUACOES_ENVIADO_ETIQUETA_STR
                        or numero in na_fila
                    ),
                )
                for bid, (numero, pp) in donos.items()
            ],
        )
        if curtas
        else {}
    )

    incertas = {c for b in incertos if b in donos for c in donos[b][1]}
    faltando: dict[str, list[str]] = {}
    disponiveis: dict[str, dict[str, int]] = {}
    vazio: dict[str, list[str]] = {}
    for n in reservados:
        if not (curta := negativos.get(n)):
            continue
        itens = [
            i for i in pedidos[str(bling_de[n])]["itens"] if set(i.get("pecas") or {}) & curta
        ]
        skus = list(dict.fromkeys(str(i["codigo"]) for i in itens)) or _codigos(n)
        pelo_codigo = {
            str(pecas[c].get("codigo") or c): int(_disponivel(c) or 0) for c in sorted(curta)
        }
        if duvida := curta & incertas:
            quem = sorted(
                {incertos[b] for b in incertos if b in donos and set(donos[b][1]) & duvida}
            )
            esperam[n] = skus
            razoes[n] = (
                "a reserva de outro pedido com a peça ainda vai mudar no Estoque ("
                + ", ".join(quem)
                + ")"
            )
            continue
        if outro := _numero_tem_em_outro_armazem(
            leitura, itens, {_sku_min(k) for k in pelo_codigo}
        ):
            esperam[n] = vazio[n] = skus
            razoes[n] = (
                "a reserva está num armazém sem a peça ("
                + "; ".join(f"{k}: Disponível {_com_sinal(v)}" for k, v in pelo_codigo.items())
                + f"), e {outro} — falta trocar o armazém do pedido"
            )
            continue
        faltando[n] = skus
        disponiveis[n] = pelo_codigo
    fora = {
        n: sorted({str(pecas[c].get("codigo") or c) for c in negativos[n] - incertas})
        for n in sorted(set(negativos) - lote)
        if negativos[n] - incertas
    }
    if faltando:
        logger.info(
            "nf_estoque_venda_sem_estoque",
            estado=leitura.estado,
            pedidos=faltando,
            disponiveis=disponiveis,
        )
    if fora:
        logger.warning(
            "nf_estoque_venda_negativo_fora_do_lote", estado=leitura.estado, pedidos=fora
        )
    return _resultado(
        lote=faltando, fora_do_lote=fora, disponiveis=disponiveis, armazem_vazio=vazio
    )


async def _conferir_pelo_estoque_seguro(
    session: AsyncSession, numeros: list[str], leitura: saldo_lojas_erp.Leitura
) -> _SemEstoque:
    """`_conferir_pelo_estoque` que nunca cai na conta do Bling: erro na conta = a leitura vale
    como incompleta (ninguém vai para 83955 e o pedido espera a volta seguinte, item 7)."""
    try:
        async with session.begin_nested():
            return await _conferir_pelo_estoque(session, numeros, leitura)
    except Exception:  # noqa: BLE001
        logger.exception("nf_estoque_venda_conferencia_falhou")
    falhou = dataclasses.replace(leitura, completa=False, motivo="erro na conferência")
    return await _conferir_pelo_estoque(session, numeros, falhou)


async def _observar_pelo_estoque(
    session: AsyncSession,
    numeros: list[str],
    leitura: saldo_lojas_erp.Leitura,
    res: _SemEstoque,
) -> _SemEstoque:
    """Observar (item 6): `res` (a conta de hoje) segue igual; a conta do Estoque decide e só
    anota quem ela mandaria para Aguardando Cancelamento (`notas`). Nada muda no pedido por ela;
    falha nela só vai para o log."""
    res = res._replace(estoque_venda=leitura.estado)
    if not leitura.completa:
        logger.info(
            "nf_estoque_venda_observar_sem_leitura", motivo=leitura.motivo, pedidos=len(numeros)
        )
        return res
    try:
        async with session.begin_nested():
            novo = await _conferir_pelo_estoque(session, numeros, leitura)
    except Exception:  # noqa: BLE001
        logger.exception("nf_estoque_venda_observar_falhou")
        return res
    notas = {n: nota_observar(novo.disponiveis.get(n) or {}) for n in novo.lote}
    if notas or novo.fora_do_lote or novo.adiados:
        logger.info(
            "nf_estoque_venda_observar",
            iria_83955=novo.lote,
            disponiveis=novo.disponiveis,
            fora_do_lote=novo.fora_do_lote,
            esperaria=novo.motivos,
            hoje_83955=sorted(res.lote),
        )
    return res._replace(notas=notas, disponiveis=novo.disponiveis)


def _sem_anotacao(texto: str | None) -> str:
    """O motivo de hoje sem a anotação do Estoque de venda que estava na frente."""
    t = texto or ""
    if t.startswith((_PREFIXO_OBSERVAR, _PREFIXO_ESPERA)):
        _nota, sep, resto = t.partition(_SEPARADOR_NOTA)
        return resto if sep else ""
    return t


async def _anotar_estoque_venda(session: AsyncSession, notas: dict[str, str]) -> None:
    """Põe a anotação da conta do Estoque (M-708: a de Observar e o motivo de quem espera em
    Ligado) no motivo do painel (`nf_faturamento.erro_faturamento`, o texto do selo do
    Faturamento), À FRENTE do motivo de hoje — quem lê os códigos depois de "saldo negativo:"
    continua achando. Não mexe no status (o pedido sem marca segue candidato); a anotação anterior
    é trocada, não somada."""
    if not notas:
        return
    existentes = {
        f.pedido_bling: f
        for f in (
            await session.execute(
                select(NfFaturamento).where(NfFaturamento.pedido_bling.in_(list(notas)))
            )
        ).scalars().all()
    }
    for numero, nota in notas.items():
        row = existentes.get(numero)
        if row is None:
            row = NfFaturamento(pedido_bling=numero)
            session.add(row)
        resto = _sem_anotacao(row.erro_faturamento)
        row.erro_faturamento = f"{nota}{_SEPARADOR_NOTA}{resto}" if resto else nota


async def _marcar_aguardando_cancelamento(
    session: AsyncSession, numeros: list[str]
) -> set[str]:
    """Move os pedidos sem estoque pra "Aguardando Cancelamento" no Bling.

    BEST-EFFORT igual ao `_marcar_enviado_etiqueta`: falha no Bling só loga (o
    pedido fica de fora da fila do mesmo jeito, e a situação pode ser corrigida
    à mão). Espelha na `bling_orders` pra a tela refletir sem esperar o sync.

    Devolve quem ESTÁ em Aguardando Cancelamento agora (o Bling aceitou, ou já
    estava): só esses levam a marca no painel — quem falhou fica sem marca
    pra próxima passada tentar de novo (mesmo desenho do `_travar_ml`).
    """
    if not numeros:
        return set()
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.bling_id, BlingOrder.situacao)
            .where(BlingOrder.numero.in_(numeros))
            .where(BlingOrder.bling_id.is_not(None))
            .distinct()
        )
    ).all()
    pendentes = {
        r.numero: r.bling_id
        for r in rows
        if str(r.situacao or "") != str(_SITUACAO_AGUARDANDO_CANCELAMENTO)
    }
    movidos = {r.numero for r in rows} - set(pendentes)
    if not pendentes:
        return movidos
    client = await nf_emissao_gerar._bling_client_opt(session)
    if client is None:
        logger.warning("nf_aguardando_cancelamento_sem_bling", numeros=list(pendentes))
        return movidos
    for numero, bling_id in pendentes.items():
        try:
            with quem_fez(ROBO_NF):
                await client.update_order_situacao(
                    int(bling_id), _SITUACAO_AGUARDANDO_CANCELAMENTO
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "nf_aguardando_cancelamento_falhou", numero=numero, erro=str(exc)
            )
            continue
        await session.execute(
            update(BlingOrder)
            .where(BlingOrder.numero == numero)
            .values(situacao=str(_SITUACAO_AGUARDANDO_CANCELAMENTO))
        )
        movidos.add(numero)
        logger.info("nf_aguardando_cancelamento", numero=numero)
    return movidos


async def _enfileirar_emissao_upseller(
    session: AsyncSession,
    faturador_id: UUID | None,
    numeros: list[str],
    *,
    urgente: bool = False,
) -> bool:
    """Auto-enfileira UM comando `emitir_nf_upseller` por pedido depois que a
    importação avulsa fecha no Upseller.

    Importar o avulso NÃO emite a nota: o pedido cai na fila "Para Emitir" e
    ainda faltam três passos na tela (emitir a NF, exportar o XML e subir esse
    XML no pedido ORIGINAL do marketplace). Só depois disso a etiqueta fica
    imprimível — por isso a captura (`imprimir_etiqueta`) é encadeada quando
    ESTE comando fecha 'ok', não quando o import fecha.

    Só pra faturador `modo='upseller'`. Grão = 1 pedido: um pedido que falhe na
    tela não segura os outros. Dedupe: pula quem já tem um comando de emissão
    ATIVO (pending/claimed) na fila.

    Devolve se o faturador é Upseller — quem chama usa isso pra saber se o
    faturamento fechou (Bling) ou ainda está em curso (Upseller)."""
    if not numeros or faturador_id is None:
        return False
    fat = await session.get(NfFaturador, faturador_id)
    if fat is None or (fat.modo or "").lower() != "upseller":
        return False
    em_fila = await _em_fila(session, "emitir_nf_upseller")
    criar = [n for n in numeros if n not in em_fila]
    for numero in criar:
        session.add(
            NfCommand(
                faturador_id=faturador_id,
                action="emitir_nf_upseller",
                numeros=[numero],
                planilha=b"",
                nome_arquivo="",
                status="pending",
                source="auto",
                ads_power=fat.ads_power,
                urgente=urgente,
            )
        )
    return True


async def _enfileirar_emissao_bling(
    session: AsyncSession,
    faturador_id: UUID | None,
    numeros: list[str],
    *,
    urgente: bool = False,
) -> bool:
    """Auto-enfileira UM comando `emitir_nf_bling` por pedido depois que a
    importação avulsa fecha no Bling destino.

    Importar a venda avulsa (tela "Importação de Vendas") NÃO emite a nota —
    ela só cria o pedido. A marionete precisa ir na tela de Vendas do Bling
    destino e emitir a NF de cada pedido; só quando ESTE comando fecha 'ok' o
    faturamento encerra e a captura da DANFE (`capturar_nf`) é encadeada.

    Só pra faturador `modo='bling'`. Grão = 1 pedido: um pedido que falhe na
    tela não segura os outros. Dedupe: pula quem já tem um comando de emissão
    ATIVO (pending/claimed) na fila.

    Devolve se o faturador é Bling — quem chama usa isso pra saber se o
    faturamento fechou de vez ou segue em curso (emissão pendente)."""
    if not numeros or faturador_id is None:
        return False
    fat = await session.get(NfFaturador, faturador_id)
    if fat is None or (fat.modo or "").lower() != "bling":
        return False
    em_fila = await _em_fila(session, "emitir_nf_bling")
    criar = [n for n in numeros if n not in em_fila]
    for numero in criar:
        session.add(
            NfCommand(
                faturador_id=faturador_id,
                action="emitir_nf_bling",
                numeros=[numero],
                planilha=b"",
                nome_arquivo="",
                status="pending",
                source="auto",
                ads_power=fat.ads_power,
                urgente=urgente,
            )
        )
    return True


async def _enfileirar_captura_nf(
    session: AsyncSession,
    numeros: list[str],
    *,
    faturador_id: UUID | None = None,
    ads_power: str | None = None,
    urgente: bool = False,
) -> int:
    """Cria UM comando `capturar_nf` por pedido: a marionete baixa a DANFE
    ("Gerar PDF DANFE") do Bling destino e sobe em /agent/nf — no fluxo
    correios/ML a etiqueta sai junto com a NF, não com declaração. Best-effort:
    não marca etapa no painel (capturar_nf não tem coluna própria) e a falha
    dele não derruba o faturamento já emitido. Dedupe via comando ativo."""
    if not numeros:
        return 0
    em_fila = await _em_fila(session, "capturar_nf")
    criar = [n for n in numeros if n not in em_fila]
    for numero in criar:
        session.add(
            NfCommand(
                faturador_id=faturador_id,
                action="capturar_nf",
                numeros=[numero],
                planilha=b"",
                nome_arquivo="",
                status="pending",
                source="auto",
                ads_power=ads_power,
                urgente=urgente,
            )
        )
    return len(criar)


async def _em_fila(session: AsyncSession, action: str) -> set[str]:
    """Pedidos que já têm um comando ATIVO (pending/claimed) dessa ação."""
    ativos = (
        await session.execute(
            select(NfCommand.numeros).where(
                NfCommand.action == action,
                NfCommand.status.in_(["pending", "claimed"]),
            )
        )
    ).scalars().all()
    return {n for arr in ativos for n in (arr or [])}


async def _criar_comandos_etiqueta(
    session: AsyncSession,
    numeros: list[str],
    *,
    faturador_id: UUID | None = None,
    ads_power: str | None = None,
    urgente: bool = False,
) -> int:
    """Cria UM comando `imprimir_etiqueta` por pedido (grão = 1 etiqueta), com o
    AdsPower do comando (perfil do cadastro Etiqueta no fluxo ML). Dedupe: pula
    quem já tem etiqueta 'ok' ou um comando de etiqueta ATIVO (pending/claimed)."""
    if not numeros:
        return 0
    ja_ok = {
        f.pedido_bling
        for f in (
            await session.execute(
                select(NfFaturamento).where(
                    NfFaturamento.pedido_bling.in_(numeros),
                    NfFaturamento.status_etiqueta == "ok",
                )
            )
        ).scalars().all()
    }
    em_fila = await _em_fila(session, "imprimir_etiqueta")
    criar = [n for n in numeros if n not in ja_ok and n not in em_fila]
    for numero in criar:
        session.add(
            NfCommand(
                faturador_id=faturador_id,
                action="imprimir_etiqueta",
                numeros=[numero],
                planilha=b"",
                nome_arquivo="",
                status="pending",
                source="auto",
                ads_power=ads_power,
                urgente=urgente,
            )
        )
    if criar:
        await _marcar_etiqueta(session, criar, status_txt="processando", erro=None)
    return len(criar)


async def _resolver_comandos_etiqueta(
    session: AsyncSession, numeros: list[str]
) -> int:
    """Fecha como 'done' os comandos `imprimir_etiqueta` não concluídos cujos
    pedidos tiveram a etiqueta capturada pelo LOTE — o comando individual não
    precisa mais rodar. Só fecha quando TODOS os numeros do comando foram
    cobertos. Inclui os 'failed': o recuperador devolve failed→pending, então
    sem isso o comando voltaria a tentar pra sempre uma etiqueta que já saiu
    da fila do Upseller."""
    if not numeros:
        return 0
    cobertos = set(numeros)
    cmds = (
        await session.execute(
            select(NfCommand).where(
                NfCommand.action == "imprimir_etiqueta",
                NfCommand.status.in_(["pending", "claimed", "failed"]),
            )
        )
    ).scalars().all()
    fechados = 0
    for cmd in cmds:
        if cmd.numeros and set(cmd.numeros) <= cobertos:
            cmd.status = "done"
            cmd.result = "etiqueta capturada pelo lote"
            cmd.completed_at = datetime.now(UTC)
            fechados += 1
    return fechados


async def _enfileirar_etiqueta_ml(
    session: AsyncSession, numeros: list[str], *, urgente: bool = False
) -> int:
    """Auto-enfileira a IMPORTAÇÃO da etiqueta no Upseller (fluxo ML): pedidos com
    faturador Bling + cadastro de Etiqueta 'upseller'. A NF já saiu do Bling, então
    o Upseller importa a venda avulsa com NF-e=NÃO só pra puxar a etiqueta. Um
    comando `import_etiqueta` por cadastro de Etiqueta (o AdsPower do cadastro
    Etiqueta viaja no próprio comando). A captura (`imprimir_etiqueta`) é
    encadeada quando este import fechar 'ok'."""
    if not numeros:
        return 0
    res, esperam = await nf_emissao_gerar.gerar_os_que_podem(
        nf_emissao_gerar.gerar_etiqueta_upseller, session, numeros
    )
    if esperam:
        # M-406, item 5: sem a DUIMP lida, esta importação espera. 'processando' sem comando é o
        # que o recuperador refaz na passada seguinte; o /result de quem chamou fica gravado.
        await _marcar_etiqueta(session, sorted(esperam), status_txt="processando", erro=None)
    for bloco in res.blocos:
        session.add(
            NfCommand(
                faturador_id=None,
                action="import_etiqueta",
                numeros=bloco.numeros,
                planilha=bloco.planilha,
                nome_arquivo=bloco.nome_arquivo,
                status="pending",
                source="auto",
                ads_power=bloco.ads_power,
                urgente=urgente,
            )
        )
        await _marcar_etiqueta(
            session, bloco.numeros, status_txt="processando", erro=None
        )
    return len(res.blocos)


@router.post("/faturamento/enfileirar", response_model=EnfileirarOut)
async def enfileirar_importacao(
    body: GerarPlanilhaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_painel_edit)],
) -> EnfileirarOut:
    """Enfileira a importação avulsa dos pedidos escolhidos: gera a planilha por
    faturador, cria um NfCommand por faturador (CSV congelado) e marca cada
    pedido como 'processando'. 422 se nenhum pedido pôde ser gerado.

    Pedido sem estoque (estourou o saldo virtual — FIFO: os mais novos perdem a
    peça, o antigo segue) NÃO entra na fila: vai pra Aguardando Cancelamento no
    Bling e sai como pulado — não faz sentido emitir NF/etiqueta de peça que
    não existe. Pedido cujo saldo o Bling não respondeu também sai como pulado
    (adiado, sem marca): nunca entra na fila sem conferir o estoque. Idem o
    pedido na dúvida físico × virtual (o espelho ainda não alcançou o Bling):
    adiado até o prazo da dúvida, depois decide a regra do prazo.

    M-302: o pedido que falta a DUIMP ou o NCM no produto (chave em "ativo"; vale também para o
    Em aberto com "erro") sai ANTES de tudo — da prioridade, que escreve no pedido, e da
    conferência de estoque —, sem marca, nos pulados {numero, motivo, bloqueado: true}. Os
    outros seguem; nenhum saiu: o 422 de hoje, com a lista. M-406: o que espera a DUIMP do produto
    que não deu para ler também sai nos pulados, sem marca.

    M-708 (Estoque de venda; Desligado = tudo acima, letra por letra): em Ligado a conferência é a
    do Estoque (`_sem_estoque_fifo` → `_conferir_pelo_estoque`) e quem espera sai nos pulados com
    o motivo dela; em Observar a de hoje segue e o que o Estoque faria vai nos `avisos`. As duas
    anotações ficam no motivo do painel (`_anotar_estoque_venda`)."""
    # M-302: a falta de DUIMP/NCM (chaves desligadas: tudo livre, sem consulta).
    sep = await nf_segurar_duimp_ncm.separar(session, body.numeros)
    if sep.avisou:
        await session.commit()  # o aviso por hora da regra fica no sino mesmo com o 422
    entrada = sep.livres
    # PRIORIDADE de estoque (a do produto, no Estoque — M-293): troca o
    # SKU pra tag prioritária ANTES do check de estoque — o check abaixo e a
    # NF já enxergam o SKU novo. Falha aqui nunca trava o enfileiramento.
    adiados: set[str] = set()
    adiados_envio: set[str] = set()
    if entrada:
        try:
            prio = await aplicar_prioridade_estoque(session, entrada)
            adiados = set(prio.get("adiados") or [])
            adiados_envio = set(prio.get("adiados_envio") or [])
        except Exception:  # noqa: BLE001
            logger.exception("enfileirar_prioridade_falhou")
    # O Bling não respondeu sobre o estoque destes: ficam de fora desta vez
    # (sem passar pelo check que mandaria para Aguardando Cancelamento). Os
    # ML/Shopee recém-chegados esperam a plataforma dizer se o envio é Flex
    # (pedido Flex sai do .sp — a NF não pode sair antes com o lote errado).
    pulados_adiados = [
        {
            "numero": n,
            "motivo": (
                "aguardando a plataforma informar o tipo de envio (Flex ou não)"
                " — tente de novo em alguns minutos"
                if n in adiados_envio
                else "o Bling não respondeu à consulta de estoque — tente de novo em alguns minutos"
            ),
        }
        for n in entrada
        if n in adiados
    ]
    candidatos = [n for n in entrada if n not in adiados]
    conferencia = await _sem_estoque_fifo(session, candidatos) if candidatos else _nada()
    sem_estoque = conferencia.lote
    # Pedido que leva produto sem leitura no Bling (consulta falhou) ou na
    # dúvida físico × virtual: fica de fora desta vez, sem marca — nunca passa
    # sem conferir o estoque, nunca vai pra 83955 sem certeza.
    adiados_estoque = conferencia.adiados
    duvidas = {n: s for n, s in conferencia.duvidas.items() if n not in adiados_estoque}
    if conferencia.kits_sem_composicao:
        from app.services.nf_auto_enfileirar import avisar_kit_sem_composicao

        try:
            async with session.begin_nested():
                await avisar_kit_sem_composicao(session, conferencia.kits_sem_composicao)
        except Exception:  # noqa: BLE001
            logger.exception("nf_sem_estoque_kit_sem_composicao_aviso_falhou")
    movidos: set[str] = set()
    if sem_estoque:
        # Recado nas Observações ANTES da situação (o PUT leva o body inteiro).
        from app.services.nf_auto_enfileirar import escrever_observacoes, observacao_sem_estoque

        await escrever_observacoes(
            session,
            {n: observacao_sem_estoque(skus) for n, skus in sem_estoque.items()},
            evento="nf_sem_estoque_observacao",
        )
        movidos = await _marcar_aguardando_cancelamento(session, list(sem_estoque))
        # Erro por pedido com os SKUs negativos — o painel mostra no tooltip
        # do badge "Sem estoque" QUAL peça travou (sem ir caçar no log). Só
        # pra quem o Bling ACEITOU: quem falhou fica sem marca e fora da fila.
        for numero, skus in sem_estoque.items():
            if numero not in movidos:
                continue
            await _marcar_faturamento(
                session,
                [numero],
                status_txt="sem_estoque",
                erro=f"Aguardando Cancelamento — saldo negativo: {', '.join(skus)}",
            )
        await session.commit()
    pulados_estoque = [
        {
            "numero": numero,
            "motivo": (
                f"sem estoque ({', '.join(skus)}) — Aguardando Cancelamento"
                if numero in movidos
                else f"sem estoque ({', '.join(skus)}) — o Bling não aceitou Aguardando"
                " Cancelamento; tente de novo em alguns minutos"
            ),
        }
        for numero, skus in sem_estoque.items()
    ] + [
        {
            "numero": numero,
            # M-708, Ligado: o motivo da conta do Estoque (leitura incompleta, troca recente...).
            "motivo": conferencia.motivos.get(numero) or (
                f"o Bling não respondeu o saldo de {', '.join(skus)}"
                " — tente de novo em alguns minutos"
            ),
        }
        for numero, skus in adiados_estoque.items()
    ] + [
        {
            "numero": numero,
            "motivo": (
                f"estoque em dúvida ({', '.join(skus)}): o saldo físico e o virtual do"
                " Bling discordam — o espelho ainda não tem todos os pedidos que"
                " reservam a peça; tente de novo em alguns minutos"
            ),
        }
        for numero, skus in duvidas.items()
    ]
    numeros = [
        n
        for n in candidatos
        if n not in sem_estoque and n not in adiados_estoque and n not in duvidas
    ]
    res, esperam = (
        await nf_emissao_gerar.gerar_os_que_podem(
            nf_emissao_gerar.gerar_por_faturador, session, numeros
        )
        if numeros
        else (nf_emissao_gerar.ResultadoPorFaturador(blocos=[], pulados=[]), {})
    )
    pulados = sep.pulados + pulados_adiados + pulados_estoque + [
        {"numero": p.numero, "motivo": p.motivo} for p in res.pulados
    ] + [{"numero": n, "motivo": m} for n, m in esperam.items()]
    # M-708: Observar só anota o que o Estoque faria (vai nos avisos); em Ligado, o motivo de quem
    # espera. As duas ficam no motivo do painel (`_anotar_estoque_venda`). Desligado: nada.
    avisos_estoque = (
        [{"numero": n, "motivo": m} for n, m in conferencia.notas.items()]
        if conferencia.estoque_venda == saldo_lojas_erp.OBSERVAR
        else []
    )
    if not res.blocos:
        if conferencia.notas:
            await _anotar_estoque_venda(session, conferencia.notas)
        if esperam or conferencia.notas:
            await session.commit()  # a troca pela prioridade já foi ao Bling: a cópia fica com ela
        raise HTTPException(
            422,
            detail={"code": "nf_nenhum_pedido_gerado", "pulados": pulados},
        )
    total_ok = 0
    for bloco in res.blocos:
        session.add(
            NfCommand(
                faturador_id=bloco.faturador_id,
                action="import_avulsa",
                numeros=bloco.numeros,
                planilha=bloco.planilha,
                nome_arquivo=bloco.nome_arquivo,
                status="pending",
                source="manual",
                created_by=user.id,
                # Clique no painel = alguém esperando esse pedido agora.
                urgente=True,
            )
        )
        await _marcar_faturamento(
            session, bloco.numeros, status_txt="processando", erro=None
        )
        total_ok += len(bloco.numeros)
    if conferencia.notas:
        await _anotar_estoque_venda(session, conferencia.notas)
    await session.commit()
    avisos = [{"numero": a.numero, "motivo": a.motivo} for a in res.avisos] + avisos_estoque
    logger.info(
        "nf_importacao_enfileirada",
        comandos=len(res.blocos),
        pedidos_ok=total_ok,
        sem_estoque=len(sem_estoque),
    )
    if avisos:
        logger.warning("nf_importacao_enfileirada_avisos", avisos=avisos)
    return EnfileirarOut(
        comandos=len(res.blocos),
        pedidos_ok=total_ok,
        pulados=pulados,
        avisos=avisos,
    )


# ---------------------------------------------------------------------------
# AGENTE (executor de importação AdsPower) — superfície M2M gated por token.
#
# O executor local faz poll de /agent/lease, abre o AdsPower do faturador (login
# entregue no lease), importa a planilha no Bling destino e reporta em
# /agent/commands/{id}/result. A planilha crua sai por /agent/commands/{id}/
# planilha. Os três são guardados pelo X-Agent-Token (vazio = fechado/401).
# ---------------------------------------------------------------------------


async def _require_nf_agent_token(
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> None:
    expected = get_settings().nf_agent_token
    if (
        not expected
        or not x_agent_token
        or not secrets.compare_digest(x_agent_token, expected)
    ):
        raise HTTPException(401, detail={"code": "nf_agent_unauthorized"})


# Divisão de trabalho entre os dois executores. O robô da NUVEM (Windows) é o
# consumidor PADRÃO: o código dele não muda, então ele continua chamando o lease
# sem dizer plataforma nenhuma e recebe só o que é dele. O Mac local pede
# explicitamente `["ml", "amazon"]`.
# Temu (18/11): mesmo faturador Upseller e mesmo perfil AdsPower (58) da Shopee,
# então a cadeia é da nuvem (import → emitir_nf_upseller → imprimir_etiqueta).
# Tem que andar JUNTO com o `_PLATAFORMAS` do sweep (nf_auto_enfileirar): sem
# isto o comando Temu fica 'pending' pra sempre — ninguém o pede e o
# recuperador não olha pending.
_PLATAFORMAS_PADRAO: tuple[str, ...] = ("shopee", "tiktok", "temu")

# Impressão de etiqueta do ML sai do MESMO perfil AdsPower (58) que a nuvem usa
# pra Shopee/TikTok. Às 12h o Mac imprime o lote do ML; se a nuvem imprimir junto,
# os dois dirigem o mesmo Firefox e corrompem a sessão. Nessa janela o consumidor
# padrão não pega etiqueta — só importação, que segue normal.
_ACOES_ETIQUETA: tuple[str, ...] = ("imprimir_etiqueta", "import_etiqueta")
_HORA_ETIQUETA_ML = 12

_TZ_BRT = ZoneInfo("America/Sao_Paulo")


def _agora_brt() -> datetime:
    """Agora em Brasília (função separada pra teste monkeypatchar)."""
    return datetime.now(_TZ_BRT)


class NfAgentLeaseIn(BaseModel):
    limit: int = Field(default=5, ge=1, le=50)
    # Filtros opcionais por action: o loop contínuo do executor exclui
    # `imprimir_etiqueta` (impressão roda em passe horário separado) e o passe
    # horário pede SÓ `imprimir_etiqueta`. Vazio/None = sem filtro (compat).
    actions: list[str] | None = None
    exclude_actions: list[str] | None = None
    # Plataformas que ESTE executor atende. Vazio/None = consumidor PADRÃO (o
    # robô da nuvem, cujo código não muda) → recebe só `_PLATAFORMAS_PADRAO`.
    plataformas: list[str] | None = None


class NfAgentCommandOut(BaseModel):
    id: UUID
    faturador_id: UUID | None
    faturador_nome: str | None
    ads_power: str | None
    usuario: str | None
    senha: str | None
    action: str
    numeros: list[str]
    # Mesma ordem de `numeros`: o número do pedido NA PLATAFORMA (numeroloja do
    # Bling). É por ele que a fila do Upseller lista o pedido; o `numeros` (nº do
    # Bling) segue sendo a chave de gravação da etiqueta. Cai no próprio número
    # quando o pedido não tem numeroloja (avulso digitado à mão).
    numeros_plataforma: list[str]
    nome_arquivo: str
    planilha_b64: str
    ncm: str | None


class NfAgentResultIn(BaseModel):
    status: str  # "done" | "failed"
    result: str | None = None


@router.post("/agent/lease", dependencies=[Depends(_require_nf_agent_token)])
async def nf_agent_lease(
    body: NfAgentLeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Reivindica até `limit` comandos pendentes (FOR UPDATE SKIP LOCKED), vira
    pra 'claimed' e devolve cada um com o login do faturador (AdsPower/usuário/
    senha descriptografada) + a planilha em base64. Seguro sob concorrência."""
    # Urgente (clique no "Enfileirar" do painel) sai antes de todo o resto;
    # dentro de cada grupo segue a ordem de chegada.
    stmt = (
        select(NfCommand)
        .where(NfCommand.status == "pending")
        .order_by(NfCommand.urgente.desc(), NfCommand.created_at.asc())
        .limit(body.limit)
        .with_for_update(skip_locked=True)
    )
    if body.actions:
        stmt = stmt.where(NfCommand.action.in_(body.actions))
    if body.exclude_actions:
        # O loop contínuo do robô da nuvem pede tudo menos `imprimir_etiqueta`
        # (etiqueta fica pro passe horário). Comando urgente fura esse filtro:
        # a etiqueta de quem foi enfileirado na mão não espera a hora cheia.
        # Se o loop falhar nela, o recuperador devolve e o lote horário cobre.
        stmt = stmt.where(
            or_(
                NfCommand.urgente.is_(True),
                NfCommand.action.not_in(body.exclude_actions),
            )
        )

    # Plataforma do comando: derivada do 1º pedido (loja do Bling → store_info).
    # Não precisa de coluna nova porque os geradores agrupam por plataforma — um
    # comando nunca mistura marketplaces, então o 1º pedido vale por todos.
    plataforma_do_comando = (
        select(func.lower(func.trim(StoreInfo.platform)))
        .select_from(BlingOrder)
        .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
        .where(BlingOrder.numero == NfCommand.numeros[0].astext)
        .limit(1)
        .scalar_subquery()
    )
    pedidas = [p.strip().lower() for p in (body.plataformas or []) if p.strip()]
    if pedidas:
        stmt = stmt.where(plataforma_do_comando.in_(pedidas))
    else:
        # Consumidor padrão. Comando sem plataforma resolvível (pedido avulso,
        # loja não cadastrada) cai aqui pra não ficar órfão na fila.
        stmt = stmt.where(
            or_(
                plataforma_do_comando.in_(_PLATAFORMAS_PADRAO),
                plataforma_do_comando.is_(None),
            )
        )
        if _agora_brt().hour == _HORA_ETIQUETA_ML:
            stmt = stmt.where(NfCommand.action.not_in(_ACOES_ETIQUETA))

    claimed = (await session.execute(stmt)).scalars().all()

    out: list[NfAgentCommandOut] = []
    if claimed:
        now = datetime.now(UTC)
        fat_ids = {c.faturador_id for c in claimed if c.faturador_id}
        faturadores = {
            f.id: f
            for f in (
                await session.execute(
                    select(NfFaturador).where(NfFaturador.id.in_(fat_ids))
                )
            ).scalars().all()
        } if fat_ids else {}
        todos_numeros = {n for c in claimed for n in (c.numeros or [])}
        plataforma_por_numero = {
            r.numero: r.numeroloja
            for r in (
                await session.execute(
                    select(BlingOrder.numero, BlingOrder.numeroloja)
                    .where(BlingOrder.numero.in_(todos_numeros))
                    .where(BlingOrder.numeroloja.is_not(None))
                    .distinct()
                )
            ).all()
            if r.numeroloja
        } if todos_numeros else {}
        for cmd in claimed:
            cmd.status = "claimed"
            cmd.claimed_at = now
            cmd.attempts += 1
            fat = faturadores.get(cmd.faturador_id) if cmd.faturador_id else None
            out.append(
                NfAgentCommandOut(
                    id=cmd.id,
                    faturador_id=cmd.faturador_id,
                    faturador_nome=fat.nome if fat else None,
                    # etiqueta ML carrega o perfil do cadastro Etiqueta no
                    # próprio comando; senão cai no ads_power do faturador.
                    ads_power=cmd.ads_power or (fat.ads_power if fat else None),
                    usuario=fat.usuario if fat else None,
                    senha=(decrypt(fat.senha_enc) if fat and fat.senha_enc else None),
                    action=cmd.action,
                    numeros=list(cmd.numeros or []),
                    numeros_plataforma=[
                        plataforma_por_numero.get(n) or n
                        for n in (cmd.numeros or [])
                    ],
                    nome_arquivo=cmd.nome_arquivo,
                    planilha_b64=base64.b64encode(cmd.planilha).decode("ascii"),
                    ncm=(fat.ncm if fat else None),
                )
            )
        await session.commit()

    logger.info("nf_agent_lease", leased=len(out))
    return {"commands": [o.model_dump(mode="json") for o in out]}


@router.get(
    "/agent/commands/{command_id}/planilha",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_command_planilha(
    command_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Planilha crua do comando (o arquivo que o executor sobe no destino). CSV
    pro Bling (Importar vendas), XLSX pro Upseller — o media type vem da extensão
    do nome."""
    cmd = await session.get(NfCommand, command_id)
    if cmd is None:
        raise HTTPException(404, detail={"code": "nf_command_not_found"})
    nome = cmd.nome_arquivo.lower()
    if nome.endswith(".xlsx"):
        media = nf_upseller.UPSELLER_MEDIA
    else:
        media = nf_relatorio.CSV_MEDIA
    return Response(
        content=cmd.planilha,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{cmd.nome_arquivo}"'
        },
    )


@router.post(
    "/agent/commands/{command_id}/result",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_command_result(
    command_id: UUID,
    body: NfAgentResultIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Reporta o resultado de um comando. Marca a etapa do pedido conforme a
    `action`: 'import_avulsa' → status_faturamento (Upseller e Bling seguem
    'processando' e encadeiam a emissão da NF; ML encadeia o import da
    etiqueta); 'emitir_nf_upseller' → fecha o faturamento e encadeia a captura
    da etiqueta; 'emitir_nf_bling' → fecha o faturamento e encadeia a captura
    da DANFE ('capturar_nf', best-effort); 'import_etiqueta' → ao fechar 'ok'
    encadeia a captura; 'imprimir_etiqueta' → status_etiqueta. 'done' vira 'ok',
    'failed' vira 'erro' + guarda a mensagem."""
    cmd = await session.get(NfCommand, command_id)
    if cmd is None:
        raise HTTPException(404, detail={"code": "nf_command_not_found"})
    new_status = "done" if body.status == "done" else "failed"
    cmd.status = new_status
    cmd.result = (body.result or "")[:2000] or None
    cmd.completed_at = datetime.now(UTC)

    numeros = list(cmd.numeros or [])
    if cmd.action == "imprimir_etiqueta":
        if new_status == "done":
            await _marcar_etiqueta(session, numeros, status_txt="ok", erro=None)
            # Etiqueta na mão → o pedido entra na fila de impressão do DaVinci.
            await _marcar_enviado_etiqueta(session, numeros)
        else:
            await _marcar_etiqueta(
                session, numeros, status_txt="erro",
                erro=cmd.result or "falha na etiqueta",
            )
    elif cmd.action == "emitir_nf_upseller":
        # Emitiu a NF, exportou o XML e subiu no pedido ORIGINAL — só AGORA o
        # faturamento fechou de fato e a etiqueta fica imprimível.
        if new_status == "done":
            await _marcar_faturamento(session, numeros, status_txt="ok", erro=None)
            await _criar_comandos_etiqueta(
                session,
                numeros,
                faturador_id=cmd.faturador_id,
                ads_power=cmd.ads_power,
                urgente=cmd.urgente,
            )
        else:
            await _marcar_faturamento(
                session, numeros, status_txt="erro",
                erro=cmd.result or "falha ao emitir a NF no Upseller",
            )
    elif cmd.action == "emitir_nf_bling":
        # Emitiu a NF na tela de Vendas do Bling destino — o faturamento fechou.
        # A captura da DANFE é best-effort: alimenta a junção etiqueta+NF do
        # fluxo correios/ML, mas a falha dela não desfaz a emissão.
        if new_status == "done":
            await _marcar_faturamento(session, numeros, status_txt="ok", erro=None)
            await _enfileirar_captura_nf(
                session,
                numeros,
                faturador_id=cmd.faturador_id,
                ads_power=cmd.ads_power,
                urgente=cmd.urgente,
            )
        else:
            await _marcar_faturamento(
                session, numeros, status_txt="erro",
                erro=cmd.result or "falha ao emitir a NF no Bling",
            )
    elif cmd.action == "capturar_nf":
        # Sem etapa própria no painel: a NF já foi emitida; a captura da DANFE
        # só afeta a junção etiqueta+NF. Falha vira log, não erro do pedido.
        if new_status != "done":
            logger.warning(
                "nf_capturar_nf_falhou",
                command_id=str(command_id),
                numeros=numeros,
                erro=cmd.result,
            )
    elif cmd.action == "import_etiqueta":
        # Importou a venda avulsa NF-e=NÃO no Upseller — agora encadeia a captura
        # da etiqueta (imprimir_etiqueta) no mesmo AdsPower do cadastro Etiqueta.
        if new_status == "done":
            await _criar_comandos_etiqueta(
                session, numeros, ads_power=cmd.ads_power, urgente=cmd.urgente
            )
        else:
            await _marcar_etiqueta(
                session, numeros, status_txt="erro",
                erro=cmd.result or "falha ao importar a etiqueta",
            )
    elif new_status == "done":
        # Importar o avulso é só o 1º passo — a NF ainda não saiu, então o
        # pedido segue 'processando' até a emissão fechar (Upseller ou Bling).
        emitindo = await _enfileirar_emissao_upseller(
            session, cmd.faturador_id, numeros, urgente=cmd.urgente
        ) or await _enfileirar_emissao_bling(
            session, cmd.faturador_id, numeros, urgente=cmd.urgente
        )
        if not emitindo:
            await _marcar_faturamento(session, numeros, status_txt="ok", erro=None)
        await _enfileirar_etiqueta_ml(session, numeros, urgente=cmd.urgente)
    else:
        await _marcar_faturamento(
            session, numeros, status_txt="erro", erro=cmd.result or "falha na importação"
        )

    await session.commit()
    logger.info("nf_agent_result", command_id=str(command_id), status=new_status)
    return {"ok": True, "status": new_status}



async def _duimp_do_pedido(session: AsyncSession, numero: str | None) -> str | None:
    """DUIMPs dos itens do pedido (mesma fonte da observação da NF 100%,
    `nf_emissao_gerar._duimp_por_sku`: com as chaves da M-277 desligadas,
    `import_products.duimp` por SKU, a DUIMP padrão do produto e, sem elas, o
    texto do segmento — 0488; com a "Produto primeiro", a do produto antes; com
    a "Só o produto", M-406, sem a Importação, e o erro ao ler sobe),
    sem repetir, na ordem dos itens, juntas como na observação
    (`nf_emissao_gerar.juntar_itens`; com a "Kit pelas peças", M-284, o kit com
    as DUIMPs das peças separadas por ", "). Nada → None (etiqueta sai sem a
    linha)."""
    if not numero:
        return None
    # 15/09: só faturador de nota cheia (observacao_duimp) leva DUIMP na etiqueta;
    # celular a 1% (Correios) sai sem a linha, mesmo com DUIMP cadastrada no SKU.
    if not await nf_emissao_gerar.faturador_pede_duimp(session, numero):
        return None
    rows = (
        await session.execute(
            select(BlingOrder.item_codigo)
            .where(BlingOrder.numero == numero)
            .order_by(BlingOrder.item_index)
        )
    ).scalars().all()
    skus = [(s or "").strip().lower() for s in rows if (s or "").strip()]
    if not skus:
        return None
    regra = nf_emissao_gerar.regra_duimp_em_vigor()
    mapa = await nf_emissao_gerar._duimp_por_sku(session, set(skus), regra)
    return nf_emissao_gerar.juntar_itens((mapa.get(sku) for sku in skus), regra)


def _duimp_quebra_na_virgula() -> bool:
    """M-284: a etiqueta quebra na ", " a linha do kit que não cabe
    (`nf_etiqueta_transform._linhas_duimp`) só com a "Kit pelas peças" valendo
    (`RegraDuimp.com_virgula`), quando o kit vem com as DUIMPs das peças
    separadas por ", ". Desligada (como nasce), a etiqueta fica como antes."""
    return nf_emissao_gerar.regra_duimp_em_vigor().com_virgula


@router.get("/duimp/conferencia.xlsx")
async def duimp_conferencia(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> StreamingResponse:
    """M-277: conferência "hoje × depois" da DUIMP da nota, só administrador e
    SÓ LEITURA (transação somente-leitura, desfeita no fim): Excel com as abas
    "Produto primeiro" e "Kit pelas peças" (as chaves desligadas × as da M-277
    ligadas) e, da M-407, "Só o produto", "Pedidos" e "Segmento" (o que a chave
    da M-406 mudaria na nota): services/nf_duimp_conferencia. Rodar antes de
    ligar cada chave (config.py: NF_DUIMP_PRODUTO_PRIMEIRO,
    NF_DUIMP_KIT_PELAS_PECAS e NF_DUIMP_SO_PRODUTO)."""
    await session.execute(text("SET TRANSACTION READ ONLY"))
    try:
        abas = await nf_duimp_conferencia.conferir(session)
    finally:
        await session.rollback()
    buf = nf_duimp_conferencia.planilha(abas)
    agora = datetime.now(UTC).astimezone(_TZ_BRT).strftime("%Y-%m-%d_%H%M")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="duimp_conferencia_{agora}.xlsx"'
        },
    )


# M-301, item 11: a conferência da falta de DUIMP e de NCM (services/nf_falta_duimp_ncm), só
# administrador e SÓ LEITURA (transação somente-leitura, desfeita no fim; nada vai ao sino). Conta
# como se as duas chaves (NF_EXIGIR_DUIMP e NF_EXIGIR_NCM) estivessem em "ativo". Rodar antes de
# ligar cada chave.
@router.get("/duimp-ncm/conferencia")
async def duimp_ncm_conferencia(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> dict:
    """O resumo: o modo de cada chave e quantos pedidos parariam pela DUIMP, pelo NCM e no
    total (os Em aberto sem nota, sem etiqueta e fora da fila; e os dos últimos 7 dias em
    qualquer situação)."""
    from app.services import nf_falta_duimp_ncm_conferencia as conferencia

    await session.execute(text("SET TRANSACTION READ ONLY"))
    try:
        conf = await conferencia.conferir(session)
    finally:
        await session.rollback()
    return conf.resumo()


@router.get("/duimp-ncm/conferencia.xlsx")
async def duimp_ncm_conferencia_xlsx(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> StreamingResponse:
    """O Excel de duas abas: Pedidos (Data | Pedido | Pedido Marketplace | Plataforma | Conta |
    Situação | Falta) e Produtos (ativos com falta, simples e kit que não abriu, A–Z: Código |
    Descrição | Condição | DUIMP | NCM, com Ok, Falta ou —)."""
    from app.services import nf_falta_duimp_ncm_conferencia as conferencia

    await session.execute(text("SET TRANSACTION READ ONLY"))
    try:
        conf = await conferencia.conferir(session)
    finally:
        await session.rollback()
    return StreamingResponse(
        conferencia.planilha(conf),
        media_type=conferencia.XLSX_MEDIA,
        headers={
            "Content-Disposition": f'attachment; filename="{conferencia.nome_arquivo()}"'
        },
    )


def _declaracao_do_bling(
    pdf: bytes, numero: str, itens: list[ItemDeclaracao], origem: str
) -> tuple[bytes, str]:
    """Reescreve a DECLARAÇÃO DE CONTEÚDO com os itens atuais do pedido no
    Bling (Eduardo, 06/11/2026: o papel na caixa mostra o item do pedido, não
    o do anúncio). Nunca trava a subida: qualquer status que não seja 'ok'
    guarda a etiqueta como veio do transform. 'erro' (exceção, grade que não
    deu pra ler — ex. o Upseller mudou o layout) é warning, como na impressão:
    o blob fica com a declaração do anúncio e precisa aparecer no filtro.
    Devolve (bytes, status) — `sem_declaracao` é a deixa da Temu
    (`_declaracao_temu`)."""
    try:
        novo, status, detalhe = reescrever_declaracao(pdf, itens)
    except Exception as exc:  # noqa: BLE001 — reescrever_declaracao já não levanta
        novo, status, detalhe = pdf, "erro", f"{type(exc).__name__}: {exc}"[:300]
    log = logger.warning if status == "erro" else logger.info
    log(
        "nf_etiqueta_declaracao",
        pedido=numero, status=status, detalhe=detalhe, origem=origem,
    )
    return novo, status


def _declaracao_temu(
    pdf: bytes,
    numero: str,
    itens: list[ItemDeclaracao],
    temu: nf_etiqueta_temu.PedidoTemu | None,
    nome: str | None,
    origem: str,
) -> bytes:
    """Etiqueta de pedido TEMU que chegou SEM declaração de conteúdo (a da
    Anjun nunca traz — 18/11/2026): acrescenta a 2ª página com os itens do
    Bling, no modelo do `~/nf-executor/temu_declaracao.py`. Chamada quando
    `_declaracao_do_bling` devolveu `sem_declaracao` ou `sem_itens`; pedido
    que não é Temu (`temu` None — Amazon, SEDEX…), etiqueta que não é da
    Anjun ou que já tem a declaração passam direto, como antes. Nunca trava a
    subida: falha guarda a etiqueta como estava (warning no log)."""
    if temu is None:
        return pdf
    novo, status, detalhe = nf_etiqueta_temu.acrescentar_declaracao(
        pdf, temu, itens, nome_destinatario=nome
    )
    if status in ("nao_anjun", "ja_tem_declaracao"):
        return novo
    # `sem_itens` (consulta dos itens falhou/voltou vazia) também é warning:
    # a etiqueta da Anjun fica gravada sem a página — a impressão acrescenta
    # (`estoque._pdf_para_impressao`), mas precisa aparecer no filtro.
    log = logger.warning if status in ("erro", "sem_itens") else logger.info
    log(
        "nf_etiqueta_declaracao_temu",
        pedido=numero, status=status, detalhe=detalhe, origem=origem,
    )
    return novo


def _picking_do_bling(
    pdf: bytes,
    numero: str,
    itens: list[ItemDeclaracao],
    rodape: PickingRodape | None,
    origem: str,
) -> bytes:
    """Devolve o RODAPÉ DE PICKING da etiqueta da Shopee (Eduardo, 07/11 e
    09/11/2026) com o SKU e a quantidade do pedido no Bling — o transform
    apaga o do Upseller (regra 4) e aqui ele é redesenhado no mesmo lugar,
    com o #ref e o Deadline que o Upseller imprimiu. `rodape` é o que
    `ler_picking` leu no PDF CRU, antes do transform: sem ele (TikTok, ML,
    Amazon…) nada muda. Sem itens do Bling (pedido fake, consulta que
    falhou) o rodapé volta com os itens, o #ref e o Deadline (inclusive o
    "Deadline: -") que o Upseller imprimiu. Nunca trava a subida: qualquer
    status que não seja 'ok' guarda a etiqueta como estava."""
    if rodape is None:
        return pdf
    try:
        novo, status, detalhe = escrever_picking(pdf, itens or rodape.itens_declaracao(), rodape)
    except Exception as exc:  # noqa: BLE001 — escrever_picking já não levanta
        novo, status, detalhe = pdf, "erro", f"{type(exc).__name__}: {exc}"[:300]
    log = logger.warning if status == "erro" else logger.info
    log(
        "nf_etiqueta_picking",
        pedido=numero, status=status, detalhe=detalhe, origem=origem,
        itens_do_bling=bool(itens),
    )
    return novo


@router.post(
    "/agent/etiqueta",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_etiqueta(
    session: Annotated[AsyncSession, Depends(get_session)],
    pedido_bling: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    destinatario_nome: Annotated[str | None, Form()] = None,
) -> dict:
    """Recebe o PDF CRU da etiqueta (a marionete pega no Upseller/Correios),
    aplica a regra de visualização (item 2: remetente=destinatário, sem bloco NF,
    sem logo do marketplace, sem o rodapé de picking do Upseller), reescreve a
    DECLARAÇÃO DE CONTEÚDO com os itens atuais do pedido no Bling (06/11/2026),
    redesenha o rodapé de picking da Shopee com o SKU/quantidade do Bling
    (09/11/2026, `nf_etiqueta_picking`) e faz UPSERT do PDF transformado em
    `nf_etiqueta_arquivo` por pedido — de onde o Controle de Estoque serve o botão
    "Imprimir Etiqueta". O nome do destinatário é lido da própria etiqueta quando
    `destinatario_nome` não vem.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "nf_etiqueta_vazia"})
    if len(raw) > _ETIQUETA_MAX_BYTES:
        raise HTTPException(413, detail={"code": "nf_etiqueta_grande"})
    # Rodapé de picking (Shopee) lido no CRU: o transform apaga e ele volta
    # depois da declaração, com os itens do Bling.
    rodape = ler_picking(raw)
    try:
        transformado = transformar_etiqueta(
            raw,
            (destinatario_nome or "").strip() or None,
            duimp=await _duimp_do_pedido(session, pedido_bling),
            quebrar_na_virgula=_duimp_quebra_na_virgula(),
            pedido=pedido_bling,
        )
    except EtiquetaTransformError as exc:
        raise HTTPException(422, detail={"code": "nf_etiqueta_invalida", "erro": str(exc)}) from exc
    itens = await itens_para_declaracao(session, [pedido_bling], origem="upload")
    itens_pedido = itens.get(pedido_bling, [])
    transformado, st_decl = _declaracao_do_bling(
        transformado, pedido_bling, itens_pedido, "upload"
    )
    if st_decl in ("sem_declaracao", "sem_itens"):
        # Temu (Anjun) vem sem declaração: a página entra aqui (18/11/2026).
        temu = (
            await nf_etiqueta_temu.pedidos_temu(session, [pedido_bling], origem="upload")
        ).get(pedido_bling)
        transformado = _declaracao_temu(
            transformado, pedido_bling, itens_pedido, temu,
            (destinatario_nome or "").strip() or None, "upload",
        )
    transformado = _picking_do_bling(transformado, pedido_bling, itens_pedido, rodape, "upload")

    # M-1072: o arquivo leva o nº do pedido na plataforma (sem ele, o de hoje).
    filename = await nome_da_etiqueta(session, pedido_bling)
    row = (
        await session.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == pedido_bling
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = NfEtiquetaArquivo(pedido_bling=pedido_bling)
        session.add(row)
    row.filename = filename
    row.content_type = "application/pdf"
    row.size_bytes = len(transformado)
    row.blob = transformado
    # Código impresso (Anjun/Shein) do PDF CRU: a câmera da bancada abre o
    # pedido por ele (01/12/2026). Regrava junto do blob — etiqueta nova sem
    # código apaga o da antiga.
    row.rastreio_impresso = nf_etiqueta_codigo.codigo_no_pdf(raw)
    await session.commit()
    logger.info(
        "nf_agent_etiqueta", pedido_bling=pedido_bling, size=len(transformado),
        rastreio_impresso=row.rastreio_impresso,
    )
    return {"ok": True, "pedido_bling": pedido_bling, "size_bytes": len(transformado)}


@router.post(
    "/agent/etiqueta-lote",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_etiqueta_lote(
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File()],
) -> dict:
    """Recebe o PDF ÚNICO da impressão em LOTE do Upseller (todas as etiquetas
    marcadas de uma vez), fatia em uma etiqueta por pedido, casa cada fatia com
    o pedido do davinci, transforma (mesma regra do /agent/etiqueta, inclusive
    a declaração e o rodapé de picking da Shopee com os itens do Bling) e grava.
    Pros pedidos gravados: status_etiqueta='ok', fecha os comandos
    `imprimir_etiqueta` cobertos e move pra "Em digitação" (21) no Bling.

    Casamento em cascata: 1º pelo nº da plataforma impresso na etiqueta
    ("Pedido: X" → bling_orders.numeroloja, Shopee); 2º pelo CPF/CNPJ da
    declaração de conteúdo → bling_orders.documento_destinatario (chave mais
    específica, cobre os layouts sem o nº da plataforma); 3º pelo NOME do
    destinatário + SKU da declaração (TikTok); 4º, só pra etiqueta da ANJUN
    que sobrou e só entre pedidos de loja TEMU (18/11/2026): pela chave da NF
    impressa → `nf_nota.chave` (chave conhecida decide sozinha), senão pelo
    CEP + nome do destinatário (`casa_por_cep_nome`: cancelados concorrem,
    pedido já etiquetado com outro código AJ sai da disputa). Duas etiquetas
    Anjun DIFERENTES no mesmo pedido voltam as duas pra mão. Todos só quando
    inequívoco — o que não casar volta em `nao_casadas` pra tratamento humano,
    nunca chuta. Etiqueta de pedido Temu sem declaração ganha a 2ª página
    (`_declaracao_temu`).
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "nf_etiqueta_lote_vazio"})
    if len(raw) > _ETIQUETA_LOTE_MAX_BYTES:
        raise HTTPException(413, detail={"code": "nf_etiqueta_lote_grande"})
    try:
        fatias = nf_etiqueta_lote.fatiar_lote(raw)
    except nf_etiqueta_lote.EtiquetaLoteError as exc:
        raise HTTPException(
            422, detail={"code": "nf_etiqueta_lote_invalido", "erro": str(exc)}
        ) from exc

    # 1) Casamento primário: nº da plataforma na etiqueta → numeroloja. Cada
    #    fatia traz TODOS os candidatos (no layout DANFE o "Pedido:" vem com o
    #    código de triagem e o numeroloja real aparece solto) — quem existir no
    #    banco vence.
    numerolojas = list(
        dict.fromkeys(n for f in fatias for n in f.numerolojas)
    )
    por_loja: dict[str, tuple[str, str | None]] = {}
    if numerolojas:
        rows = (
            await session.execute(
                select(
                    BlingOrder.numeroloja,
                    BlingOrder.numero,
                    BlingOrder.nome_destinatario,
                )
                .where(BlingOrder.numeroloja.in_(numerolojas))
                .where(BlingOrder.numero.is_not(None))
                .distinct()
            )
        ).all()
        por_loja = {r.numeroloja: (r.numero, r.nome_destinatario) for r in rows}

    # 2) Candidatos dos casamentos reserva (CPF/CNPJ e destinatário + SKU),
    #    janela recente.
    cutoff = datetime.now(UTC) - _ETIQUETA_LOTE_JANELA
    cand_rows = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.nome_destinatario,
                BlingOrder.documento_destinatario,
                BlingOrder.item_codigo,
            )
            .where(
                BlingOrder.numero.is_not(None),
                or_(
                    BlingOrder.nome_destinatario.is_not(None),
                    BlingOrder.documento_destinatario.is_not(None),
                ),
                BlingOrder.data >= cutoff,
            )
            .distinct()
        )
    ).all()
    cand_map: dict[str, tuple[str | None, str | None, set[str]]] = {}
    for r in cand_rows:
        _nome, _doc, skus = cand_map.setdefault(
            r.numero, (r.nome_destinatario, r.documento_destinatario, set())
        )
        if r.item_codigo:
            skus.add(r.item_codigo)
    cand_doc = [(n, doc, skus) for n, (_nome, doc, skus) in cand_map.items()]
    cand_nome = [(n, nome, skus) for n, (nome, _doc, skus) in cand_map.items()]

    gravadas: list[str] = []
    nao_casadas: list[dict] = []
    falhas: list[dict] = []
    casadas: list[tuple[nf_etiqueta_lote.EtiquetaFatia, str, str | None]] = []
    achados: list[tuple[str, str | None] | None] = []
    for fatia in fatias:
        numero: str | None = None
        nome: str | None = None
        for candidato_loja in fatia.numerolojas:
            if candidato_loja in por_loja:
                numero, nome = por_loja[candidato_loja]
                break
        if numero is None:
            numero = nf_etiqueta_lote.casa_por_documento(
                fatia.documentos, fatia.texto, cand_doc
            )
        if numero is None:
            numero = nf_etiqueta_lote.casa_por_texto(fatia.texto, cand_nome)
        if numero is not None and nome is None:
            nome = cand_map.get(numero, (None, None, set()))[0]
        achados.append((numero, nome) if numero is not None else None)

    # 3) Etiqueta da TEMU (Anjun, 18/11/2026: sem CPF, sem o nº do pedido na
    #    Temu e sem declaração — nada acima casa). Só pras fatias da Anjun que
    #    sobraram e só entre pedidos de loja Temu: 1º pela chave da NF impressa
    #    (nf_nota, quando o XML já foi coletado) — chave conhecida DECIDE, nunca
    #    cai no CEP + nome —, 2º pelo CEP + nome do destinatário. As consultas
    #    só rodam quando sobrou fatia da Anjun.
    sobras = [
        i
        for i, a in enumerate(achados)
        if a is None and nf_etiqueta_lote.e_etiqueta_anjun(fatias[i].texto)
    ]
    temu_ident: dict[int, str] = {}
    if sobras:
        temu_etq = {i: nf_etiqueta_lote.ler_etiqueta_temu(fatias[i].texto) for i in sobras}
        por_chave = await nf_etiqueta_temu.pedidos_por_chave(
            session, [c for e in temu_etq.values() for c in e.chaves], origem="upload_lote"
        )
        if por_chave is None:
            sobras = []  # consulta falhou: sem a chave, o CEP + nome podia errar
        cand_temu = (
            await nf_etiqueta_temu.candidatos_cep_nome(
                session,
                cutoff,
                ceps={e.cep for e in temu_etq.values() if e.cep},
                origem="upload_lote",
            )
            if sobras
            else []
        )
        nome_temu = {c.numero: c.nome for c in cand_temu}
        for i in sobras:
            etq = temu_etq[i]
            if nf_etiqueta_lote.chave_conhecida(etq.chaves, por_chave or {}):
                via = "chave"
                numero = nf_etiqueta_lote.casa_por_chave(etq.chaves, por_chave or {})
            else:
                via = "cep_nome"
                numero = nf_etiqueta_lote.casa_por_cep_nome(fatias[i].texto, cand_temu)
            if numero is None:
                if via == "chave":
                    # a NF impressa é de pedido cancelado/de outra loja: fica pra mão
                    logger.warning(
                        "nf_etiqueta_lote_temu_chave_sem_pedido",
                        fatia=i, rastreio=etq.rastreio,
                    )
                continue
            nome = nome_temu.get(numero) or cand_map.get(numero, (None, None, set()))[0]
            achados[i] = (numero, nome)
            temu_ident[i] = nf_etiqueta_lote.identidade_etiqueta(etq) or f"#{i}"
            logger.info(
                "nf_etiqueta_lote_temu_casou",
                fatia=i, pedido=numero, via=via, rastreio=etq.rastreio,
            )

    # Duas etiquetas DIFERENTES (outro código AJ/outra chave) no mesmo pedido:
    # uma está no pedido errado e a 2ª sobrescreveria a 1ª no blob. As que
    # casaram pelo caminho da Temu voltam pra mão; as dos 3 casamentos de
    # antes ficam como sempre. A mesma etiqueta impressa 2 vezes segue.
    if temu_ident:
        por_pedido: dict[str, list[int]] = {}
        for i, a in enumerate(achados):
            if a is not None:
                por_pedido.setdefault(a[0], []).append(i)
        for numero, idxs in por_pedido.items():
            if len(idxs) < 2 or not any(i in temu_ident for i in idxs):
                continue
            idents = {
                temu_ident.get(i)
                or nf_etiqueta_lote.identidade_etiqueta(
                    nf_etiqueta_lote.ler_etiqueta_temu(fatias[i].texto)
                )
                or f"#{i}"
                for i in idxs
            }
            if len(idents) > 1:
                for i in idxs:
                    if i in temu_ident:
                        achados[i] = None
                logger.warning(
                    "nf_etiqueta_lote_temu_conflito", pedido=numero, fatias=idxs
                )

    for i, (fatia, achado) in enumerate(zip(fatias, achados, strict=True)):
        if achado is None:
            nao_casadas.append(
                {
                    "fatia": i,
                    "numeroloja": fatia.numeroloja,
                    "paginas": [fatia.pagina_ini, fatia.pagina_fim],
                }
            )
            continue
        casadas.append((fatia, achado[0], achado[1]))

    # Itens do Bling de todos os casados numa consulta só (declaração). Falha
    # na consulta = sobe com a declaração como veio (nunca derruba o lote).
    itens_por_pedido = await itens_para_declaracao(
        session, [n for _f, n, _nm in casadas], origem="upload_lote"
    )
    # Pedidos Temu do lote — só consultado se alguma fatia vier sem declaração
    # (ou sem itens do Bling).
    temu_por_pedido: dict[str, nf_etiqueta_temu.PedidoTemu] | None = None
    # M-1072: o nº na plataforma de todos os casados numa consulta só (nome do arquivo).
    na_plataforma = await numeros_da_plataforma(session, [n for _f, n, _nm in casadas])
    so_produto = nf_emissao_gerar.regra_duimp_em_vigor().so_produto
    for fatia, numero, nome in casadas:
        rodape = ler_picking(fatia.pdf)  # na fatia CRUA, antes do transform
        try:
            # M-406: com a "Só o produto", a DUIMP que não deu para ler deixa de fora só esta
            # etiqueta (o savepoint salva as outras); desligada, o erro sobe como antes.
            async with session.begin_nested() if so_produto else nullcontext():
                duimp = await _duimp_do_pedido(session, numero)
        except Exception as exc:
            if not so_produto:
                raise
            logger.exception("nf_etiqueta_lote_duimp_nao_lida", pedido=numero)
            nao_lida = isinstance(exc, nf_emissao_gerar.DuimpNaoLidaError)
            erro = str(exc) if nao_lida else nf_emissao_gerar.DUIMP_NAO_LIDA
            falhas.append({"numero": numero, "erro": erro})
            continue
        try:
            transformado = transformar_etiqueta(
                fatia.pdf,
                (nome or "").strip() or None,
                duimp=duimp,
                quebrar_na_virgula=_duimp_quebra_na_virgula(),
                pedido=numero,
            )
        except EtiquetaTransformError as exc:
            falhas.append({"numero": numero, "erro": str(exc)})
            continue
        itens_pedido = itens_por_pedido.get(numero, [])
        transformado, st_decl = _declaracao_do_bling(
            transformado, numero, itens_pedido, "upload_lote"
        )
        if st_decl in ("sem_declaracao", "sem_itens"):
            if temu_por_pedido is None:
                temu_por_pedido = await nf_etiqueta_temu.pedidos_temu(
                    session, [n for _f, n, _nm in casadas], origem="upload_lote"
                )
            transformado = _declaracao_temu(
                transformado, numero, itens_pedido, temu_por_pedido.get(numero), nome,
                "upload_lote",
            )
        transformado = _picking_do_bling(
            transformado, numero, itens_pedido, rodape, "upload_lote"
        )
        row = (
            await session.execute(
                select(NfEtiquetaArquivo).where(
                    NfEtiquetaArquivo.pedido_bling == numero
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = NfEtiquetaArquivo(pedido_bling=numero)
            session.add(row)
        row.filename = nome_do_arquivo(numero, na_plataforma.get(numero))
        row.content_type = "application/pdf"
        row.size_bytes = len(transformado)
        row.blob = transformado
        # Código impresso (Anjun/Shein) da fatia CRUA (01/12/2026), como no
        # /agent/etiqueta: a câmera da bancada abre o pedido por ele.
        row.rastreio_impresso = nf_etiqueta_codigo.codigo_no_texto(fatia.texto)
        # Flush pra próxima fatia do mesmo pedido achar a linha no SELECT.
        await session.flush()
        gravadas.append(numero)

    unicos = list(dict.fromkeys(gravadas))
    comandos_resolvidos = 0
    if unicos:
        await _marcar_etiqueta(session, unicos, status_txt="ok", erro=None)
        comandos_resolvidos = await _resolver_comandos_etiqueta(session, unicos)
        await _marcar_enviado_etiqueta(session, unicos)
    await session.commit()
    logger.info(
        "nf_agent_etiqueta_lote",
        total_fatias=len(fatias),
        casadas=len(unicos),
        nao_casadas=len(nao_casadas),
        falhas=len(falhas),
        comandos_resolvidos=comandos_resolvidos,
    )
    return {
        "ok": True,
        "total_fatias": len(fatias),
        "casadas": unicos,
        "nao_casadas": nao_casadas,
        "falhas": falhas,
        "comandos_resolvidos": comandos_resolvidos,
    }


@router.post(
    "/agent/nf",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_nf(
    session: Annotated[AsyncSession, Depends(get_session)],
    pedido_bling: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> dict:
    """Recebe o PDF do DANFE do Bling (fluxo correios/ML) por pedido e grava em
    `nf_etiqueta_arquivo.nf_pdf`. A NF vem do Bling ("Gerar PDF DANFE") — a
    marionete captura e sobe aqui. Guardado CRU (sem transformar — a NF vai
    como está). Quando a etiqueta já existe, o botão "Imprimir Etiqueta" passa a
    servir etiqueta + NF juntadas (correios não aceita declaração). A ordem de
    chegada (etiqueta antes ou depois da NF) não importa — a junção é feita na
    hora de servir.
    """
    raw = await _ler_pdf_nf(file)
    row = await _linha_etiqueta(session, pedido_bling)
    row.nf_pdf = raw
    row.nf_size_bytes = len(raw)
    await session.commit()
    logger.info("nf_agent_nf", pedido_bling=pedido_bling, size=len(raw))
    return {"ok": True, "pedido_bling": pedido_bling, "nf_size_bytes": len(raw)}


@router.post(
    "/agent/nf-caixa",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_nf_caixa(
    session: Annotated[AsyncSession, Depends(get_session)],
    pedido_bling: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> dict:
    """DANFE da NF de 100% (produto) que vai DENTRO DA CAIXA (28/09/2026).

    Os pedidos Correios seguem com a NF de 1% (`/agent/nf`, viaja com a
    etiqueta) e passam a levar também esta. Guardada à parte em
    `nf_caixa_pdf`: a impressão sai etiqueta → NF 1% → NF 100%, e o Controle de
    Estoque mostra na tela qual é a da caixa (o aviso NÃO vai pro papel — pedido
    do Eduardo). Mesma regra da `/agent/nf`: pode chegar antes da etiqueta."""
    raw = await _ler_pdf_nf(file)
    row = await _linha_etiqueta(session, pedido_bling)
    row.nf_caixa_pdf = raw
    row.nf_caixa_size_bytes = len(raw)
    await session.commit()
    logger.info("nf_agent_nf_caixa", pedido_bling=pedido_bling, size=len(raw))
    return {"ok": True, "pedido_bling": pedido_bling, "nf_caixa_size_bytes": len(raw)}


async def _ler_pdf_nf(file: UploadFile) -> bytes:
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "nf_pdf_vazia"})
    if len(raw) > _ETIQUETA_MAX_BYTES:
        raise HTTPException(413, detail={"code": "nf_pdf_grande"})
    return raw


async def _linha_etiqueta(session: AsyncSession, pedido_bling: str) -> NfEtiquetaArquivo:
    """A linha do pedido em `nf_etiqueta_arquivo`. A NF pode chegar antes da
    etiqueta; cria a linha só com a NF (a etiqueta preenche blob/filename
    depois via /agent/etiqueta)."""
    row = (
        await session.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == pedido_bling
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = NfEtiquetaArquivo(
            pedido_bling=pedido_bling,
            filename=await nome_da_etiqueta(session, pedido_bling),
            content_type="application/pdf",
            size_bytes=0,
            blob=b"",
        )
        session.add(row)
    return row


# Janela do casamento nota → pedido. Nota emitida hoje casa com pedido recente;
# fora disso o risco de pegar um homônimo antigo do mesmo CPF é maior que o ganho.
_NOTA_JANELA = timedelta(days=30)
# 30/10/2026 — "faça esse ajuste para termos mais entregas de NF automaticamente
# quando é requisitado": a janela é contada da EMISSÃO da nota, dos dois lados
# (pedido de até 30 dias antes até 1 dia depois — o pedido do Bling vem só com a
# data, 00:00 de SP). Contada de hoje, a nota antiga re-enviada pelo robô casava
# com o pedido NOVO do mesmo CPF: vínculo errado em Pós Vendas/garantia e, se o
# novo já tem a sua nota cheia, a do pedido certo nunca saía no automático.
_NOTA_FOLGA_DEPOIS = timedelta(days=1)


async def _pedido_informado(
    session: AsyncSession, nota: nf_xml.NotaXml, pedido_bling: str | None
) -> str | None:
    """Pedido que o remetente do XML já conhece (lote Bling 100%): vale se
    existe no espelho e, quando os dois lados têm documento, o CPF/CNPJ do
    destinatário confere — senão ignora e cai na adivinhação normal."""
    numero = (pedido_bling or "").strip()
    if not numero:
        return None
    docs = (
        await session.execute(
            select(BlingOrder.documento_destinatario)
            .where(
                BlingOrder.numero == numero,
                BlingOrder.situacao.is_distinct_from("excluido"),
            )
            .distinct()
        )
    ).scalars().all()
    if not docs:
        return None
    doc_nota = re.sub(r"\D", "", nota.destinatario_doc or "")
    docs_pedido = {re.sub(r"\D", "", d or "") for d in docs if d}
    if doc_nota and docs_pedido and doc_nota not in docs_pedido:
        logger.warning(
            "nf_agent_nf_xml_pedido_nao_bate", pedido=numero, chave=nota.chave
        )
        return None
    return numero


async def _casar_pedido_da_nota(
    session: AsyncSession, nota: nf_xml.NotaXml
) -> str | None:
    """Acha o pedido do Bling que gerou a nota, pelo CPF/CNPJ do destinatário.

    O XML não traz o número do pedido do Bling (o `<xPed>` é o número interno do
    Upseller), então a chave é o documento do destinatário. Se o mesmo documento
    tem mais de um pedido na janela, desempata pelo nome. Continuou ambíguo →
    devolve None: a nota fica guardada sem pedido e uma passada futura tenta de
    novo, em vez de casar errado.
    """
    # Sem data de emissão não há âncora pra janela: não adivinha (a nota entra
    # sem pedido; só o `pedido_bling` informado casa).
    if not nota.destinatario_doc or nota.data_emissao is None:
        return None
    emissao = nota.data_emissao
    if emissao.tzinfo is None:
        emissao = emissao.replace(tzinfo=UTC)
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.nome_destinatario)
            .where(
                BlingOrder.documento_destinatario == nota.destinatario_doc,
                BlingOrder.numero.is_not(None),
                BlingOrder.situacao.is_distinct_from("excluido"),
                BlingOrder.data >= emissao - _NOTA_JANELA,
                BlingOrder.data <= emissao + _NOTA_FOLGA_DEPOIS,
            )
            .distinct()
        )
    ).all()
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0].numero

    alvo = nf_etiqueta_lote._norm(nota.destinatario_nome or "")
    if not alvo:
        return None
    por_nome = {
        r.numero
        for r in rows
        if r.nome_destinatario and nf_etiqueta_lote._norm(r.nome_destinatario) == alvo
    }
    return por_nome.pop() if len(por_nome) == 1 else None


@router.post(
    "/agent/nf-xml",
    dependencies=[Depends(_require_nf_agent_token)],
)
async def nf_agent_nf_xml(
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File()],
    pedido_bling: Annotated[str | None, Form()] = None,
) -> dict:
    """Recebe o XML autorizado de uma NF-e e grava a nota no davinci (`nf_nota`).

    O robô da nuvem já baixa esses XMLs; o coletor só os transporta pra cá. A
    identidade é a chave de acesso (44 dígitos), então re-subir o mesmo arquivo
    atualiza a linha em vez de duplicar. O pedido é descoberto pelo CPF/CNPJ do
    destinatário — quando não dá pra ter certeza, a nota entra sem pedido e o
    casamento é re-tentado depois. Quem já sabe o pedido (lote Bling 100% das
    22:30, que gerou a nota a partir dele) manda `pedido_bling` e pula a
    adivinhação — só é aceito se o pedido existe no espelho e o CPF/CNPJ bate.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "nf_xml_vazio"})
    if len(raw) > _ETIQUETA_MAX_BYTES:
        raise HTTPException(413, detail={"code": "nf_xml_grande"})
    try:
        nota = nf_xml.parse_nfe(raw)
    except nf_xml.NfXmlError as exc:
        raise HTTPException(422, detail={"code": exc.code}) from exc

    row = (
        await session.execute(select(NfNota).where(NfNota.chave == nota.chave))
    ).scalar_one_or_none()
    if row is None:
        row = NfNota(chave=nota.chave, numero=nota.numero, xml=raw)
        session.add(row)

    pedido = await _pedido_informado(session, nota, pedido_bling)
    # 30/10/2026: a adivinhação pelo CPF só preenche nota SEM pedido. Trocar um
    # vínculo existente só com o `pedido_bling` informado e validado — re-subir
    # o XML sem ele não pode mover a nota pra outra compra do mesmo comprador.
    if pedido is None and not row.pedido_bling:
        pedido = await _casar_pedido_da_nota(session, nota)
    row.numero = nota.numero
    row.serie = nota.serie
    row.emitente_cnpj = nota.emitente_cnpj
    row.emitente_nome = nota.emitente_nome
    row.destinatario_doc = nota.destinatario_doc
    row.destinatario_nome = nota.destinatario_nome
    row.valor = nota.valor
    row.data_emissao = nota.data_emissao
    row.protocolo = nota.protocolo
    row.situacao = nota.situacao
    row.situacao_motivo = nota.situacao_motivo
    row.upseller_pedido = nota.upseller_pedido
    row.xml = raw
    # Casamento só avança: uma passada que não conseguiu decidir não apaga o
    # pedido que uma anterior já achou.
    if pedido:
        row.pedido_bling = pedido
    await session.commit()
    logger.info(
        "nf_agent_nf_xml",
        chave=nota.chave,
        numero=nota.numero,
        pedido_bling=row.pedido_bling,
    )
    return {
        "ok": True,
        "chave": nota.chave,
        "numero": nota.numero,
        "pedido_bling": row.pedido_bling,
    }
