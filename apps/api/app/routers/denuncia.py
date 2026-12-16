"""Denúncia — as três telas (Anúncios, Denúncias, Casos) e a porta por onde o
Mac mini da Makisa manda a cópia.

Contexto em `models/denuncia.py`. Duas metades:

1. **`/api/denuncia/sync/*`** — só o remetente cadastrado (`denuncia_remetentes`,
   `Authorization: Bearer <token>`). O `enviar_ao_davinci.py` do mini manda,
   por tabela, as linhas novas ou mudadas e os ids que sumiram. Os ARQUIVOS das
   provas ficam no MEGA (Vinicius, 30/09: disco do servidor curto); a porta de
   arquivo (`PUT …/provas/{id}/arquivo`) existe mas o mini roda `--so-dados`;
   desde 01/10 o arquivo sobe sob demanda: a tela pede (`POST
   /provas/{id}/preparar`), o mini vê em `GET …/sync/provas-pedidas` e sobe só
   aquele, e o DaVinci guarda até `TETO_PROVAS_BYTES`.
2. **Telas** — `require_permission("denuncia", "view")`. Só leitura: quem muda
   algo é o sistema do mini.

Fora do openapi a porta do sync (é o mini, não uma tela).
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import secrets
import tempfile
from collections import OrderedDict, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import structlog
from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.models.denuncia import (
    DenunciaAnexo,
    DenunciaAnuncio,
    DenunciaCaso,
    DenunciaCasoExtra,
    DenunciaCompra,
    DenunciaDenuncia,
    DenunciaJuridicoPasta,
    DenunciaLoja,
    DenunciaProva,
    DenunciaRelatorio,
    DenunciaRemetente,
    DenunciaRoboAgenda,
    DenunciaRoboConfig,
    DenunciaRoboComando,
    DenunciaRoboStatus,
    DenunciaRoboTratada,
    DenunciaVerificacao,
)
from app.models.user import User
from app.services import denuncia_painel as painel
from app.services import denuncia_relatorio as relatorio_dia
from app.services.denuncia_robo import (
    EM_CRIACAO,
    JANELA_PADRAO,
    PASSOS,
    montar_painel,
    normalizar_horarios,
    normalizar_janela,
)
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

router = APIRouter(prefix="/api/denuncia", tags=["denuncia"])
sync_router = APIRouter(prefix="/api/denuncia/sync", tags=["denuncia"], include_in_schema=False)

_ver = require_permission("denuncia", "view")
_editar = require_permission("denuncia", "edit")

# Pasta das provas dentro de `uploads_dir` (volume compartilhado api/worker).
PASTA_PROVAS = "denuncia/provas"
# "Anexar prova" da ficha do caso (01/10): o arquivo espera aqui até o mini buscar
PASTA_ANEXOS = "denuncia/anexos"
TETO_ANEXO_BYTES = 30 * 1024 * 1024
# tipo na tela → (tipo de prova no sistema do mini, nome na tela). Os tipos do mini são os que o
# checklist do advogado procura (modelos.CHECKLIST_ADVOGADO / db.DOCS_CASO); a devolução vai como
# "Outro" com "Devolução" na observação (o checklist procura "devolu"). Vídeo só como link do MEGA.
TIPOS_ANEXO: dict[str, tuple[str, str]] = {
    "video": ("Vídeo", "Vídeo da embalagem sendo aberta (link do MEGA)"),
    "foto": ("Foto", "Foto do produto / selo Anatel"),
    "nfe": ("NF-e", "NF-e da compra (PDF)"),
    "fatura": ("Fatura do cartão", "Comprovante na fatura do cartão"),
    "pedido": ("Tela do pedido", "Tela do pedido (compra de prova)"),
    "devolucao": ("Outro", "Comprovante do pedido de devolução"),
    "print": ("Print", "Print do anúncio"),
    "outro": ("Outro", "Outro documento"),
}
# "Montar pasta jurídico" (13/10): o zip que o mini monta (dossiê + anexos + vídeo) fica aqui para
# baixar; só o da última pasta de cada caso (as velhas saem do disco quando chega uma nova)
PASTA_JURIDICO = "denuncia/juridico"
TETO_PASTA_BYTES = 80 * 1024 * 1024
# Um lote do sync: o mini manda de 500 em 500.
MAX_LINHAS_LOTE = 2000
# Provas sob demanda (01/10): pedido que o mini não atendeu em 10 min caduca
# (mini desligado); o DaVinci guarda os arquivos abertos até este teto e
# apaga os abertos há mais tempo (disco do servidor curto — ver migration 0349).
PEDIDO_PROVA_VALE = timedelta(minutes=10)
TETO_PROVAS_BYTES = 1024 * 1024 * 1024
# Resumo do robô: hoje ~30 itens (um por tarefa do dia + contas); folga larga.
MAX_ITENS_ROBO = 1000
# Grupos que a lista de anúncios esconde por padrão (igual ao sistema do mini).
GRUPOS_ESCONDIDOS = ("DESCARTADO", "FORA DE ESCOPO")


def _txt(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v)
    return s if s != "" else None


def _int(v: Any, padrao: int | None = 0) -> int | None:
    if v is None or v == "":
        return padrao
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return padrao


# tabela do mini → (modelo, coluna-chave, conversor da chave, colunas próprias)
# Cada coluna própria: nome → função que tira o valor da linha original.
TABELAS: dict[str, tuple[type, str, Any, dict[str, Any]]] = {
    "anuncios": (
        DenunciaAnuncio,
        "id",
        str,
        {
            "marketplace": lambda r: _txt(r.get("marketplace")),
            "shop_id": lambda r: _txt(r.get("shop_id")),
            "loja": lambda r: _txt(r.get("loja")),
            "titulo": lambda r: _txt(r.get("titulo")),
            "grupo": lambda r: _txt(r.get("grupo")),
            "escopo": lambda r: _txt(r.get("escopo")),
            "situacao": lambda r: _txt(r.get("situacao")),
            "propria": lambda r: _int(r.get("propria")),
            "vendas": lambda r: _int(r.get("vendas")),
            "visto_primeiro": lambda r: _txt(r.get("visto_primeiro")),
        },
    ),
    "lojas": (
        DenunciaLoja,
        "shop_id",
        str,
        {
            "marketplace": lambda r: _txt(r.get("marketplace")),
            "nome": lambda r: _txt(r.get("nome")),
            "propria": lambda r: _int(r.get("propria")),
        },
    ),
    "denuncias": (
        DenunciaDenuncia,
        "id",
        int,
        {
            "anuncio_id": lambda r: _txt(r.get("anuncio_id")),
            "canal": lambda r: _txt(r.get("canal")),
            "protocolo": lambda r: _txt(r.get("protocolo")),
            "data": lambda r: _txt(r.get("data")),
            "situacao": lambda r: _txt(r.get("situacao")),
            "resultado": lambda r: _txt(r.get("resultado")),
            "tipo": lambda r: _txt(r.get("tipo")),
            "prazo": lambda r: _txt(r.get("prazo")),
        },
    ),
    "casos": (
        DenunciaCaso,
        "id",
        int,
        {
            "codigo": lambda r: _txt(r.get("codigo")),
            "anuncio_id": lambda r: _txt(r.get("anuncio_id")),
            "status": lambda r: _txt(r.get("status")),
        },
    ),
    "compras": (
        DenunciaCompra,
        "id",
        int,
        {
            "anuncio_id": lambda r: _txt(r.get("anuncio_id")),
            "caso_id": lambda r: _int(r.get("caso_id"), None),
            "status": lambda r: _txt(r.get("status")),
        },
    ),
    "provas": (
        DenunciaProva,
        "id",
        int,
        {
            "anuncio_id": lambda r: _txt(r.get("anuncio_id")),
            "caso_id": lambda r: _int(r.get("caso_id"), None),
            "denuncia_id": lambda r: _int(r.get("denuncia_id"), None),
            "tipo": lambda r: _txt(r.get("tipo")),
            "sha256": lambda r: _txt(r.get("sha256")),
            "tamanho": lambda r: _int(r.get("tamanho"), None),
        },
    ),
    "verificacoes": (
        DenunciaVerificacao,
        "id",
        int,
        {"anuncio_id": lambda r: _txt(r.get("anuncio_id"))},
    ),
}


# ─────────────────────────────────────────────────────────────── sync (mini)


async def _remetente(
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> DenunciaRemetente:
    token = ""
    if authorization and authorization[:7].lower() == "bearer ":
        token = authorization[7:].strip()
    if not token:
        raise HTTPException(401, detail={"code": "denuncia_sync_sem_token"})
    h = hashlib.sha256(token.encode()).hexdigest()
    rows = (
        await session.execute(
            select(DenunciaRemetente).where(DenunciaRemetente.revoked_at.is_(None))
        )
    ).scalars().all()
    for r in rows:
        if secrets.compare_digest(r.token_hash, h):
            return r
    raise HTTPException(401, detail={"code": "denuncia_sync_token_invalido"})


@sync_router.post("/pulso")
async def sync_pulso(
    session: Annotated[AsyncSession, Depends(get_session)],
    remetente: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """O mini chama no fim de toda rodada, mesmo sem nada novo — é o "cópia
    de há 3 min" do topo das telas. Sem isso, horário parado (noite, fim de
    semana) pareceria mini desligado."""
    remetente.ultimo_envio_em = datetime.now(UTC)
    await session.commit()
    return {"ok": True}


@sync_router.post("/robo")
async def sync_robo(
    session: Annotated[AsyncSession, Depends(get_session)],
    remetente: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """O resumo do robô (`status_mac.py`, a cada 60 s) — a aba Robô. Guarda
    só o último, por remetente; e anota no relatório do dia (05/10) os passos e
    as ocorrências, que o "último" esquece."""
    itens = corpo.get("itens")
    if not isinstance(itens, list) or len(itens) > MAX_ITENS_ROBO:
        raise HTTPException(422, detail={"code": "denuncia_robo_corpo_invalido"})
    agora = datetime.now(UTC)
    stmt = pg_insert(DenunciaRoboStatus).values(
        remetente=remetente.nome, dados=corpo, recebido_em=agora
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["remetente"],
            set_={"dados": stmt.excluded.dados, "recebido_em": stmt.excluded.recebido_em},
        )
    )
    await session.commit()
    try:
        await relatorio_dia.anotar_resumo(session, corpo, agora, await _agenda(session),
                                          await _janela(session))
        await session.commit()
    except Exception:   # o relatório nunca derruba o estado do robô
        await session.rollback()
        logger.exception("denuncia_relatorio_anotar_falhou")
    return {"ok": True}


# Botões da aba Robô (01/10): o mini busca os comandos pendentes a cada 5 s.
# Comando que ninguém pegou em 1 h (mini desligado) não vale mais.
COMANDO_VALE = timedelta(hours=1)
# "Tratado" vale 3 dias — o robô guarda o problema 24 h; a ocorrência "agora"
# que voltar depois disso é problema novo.
TRATADA_VALE = timedelta(days=3)


@sync_router.get("/robo/comandos")
async def sync_robo_comandos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    rows = (
        await session.execute(
            select(DenunciaRoboComando)
            .where(
                DenunciaRoboComando.entregue_em.is_(None),
                DenunciaRoboComando.pedido_em >= datetime.now(UTC) - COMANDO_VALE,
            )
            .order_by(DenunciaRoboComando.id)
        )
    ).scalars().all()
    return {"comandos": [
        {"id": c.id, "tipo": c.tipo, "dados": c.dados, "pedido_por": c.pedido_por} for c in rows
    ]}


async def _agenda(session: AsyncSession) -> dict[str, dict]:
    """A agenda dos passos (tabela denuncia_robo_agenda): acao → {ligado, horarios}.
    Só os passos atuais."""
    rows = (await session.execute(select(DenunciaRoboAgenda))).scalars().all()
    return {r.acao: {"ligado": bool(r.ligado), "horarios": list(r.horarios or [])}
            for r in rows if r.acao in PASSOS}


async def _janela(session: AsyncSession) -> dict:
    """16/10: a janela da noite (denuncia_robo_config, chave janela_noite); sem linha = a padrão."""
    row = await session.get(DenunciaRoboConfig, "janela_noite")
    return normalizar_janela(row.valor if row else None) or dict(JANELA_PADRAO)


@sync_router.get("/robo/agenda")
async def sync_robo_agenda(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """02/10: o mini puxa a agenda a cada minuto e grava no despertador.json do agente (o comando
    "agenda" só adianta o puxão). Passo fora da tabela = desligado. 16/10: + a janela da noite."""
    return {"agenda": await _agenda(session), "janela_noite": await _janela(session)}


@sync_router.post("/robo/comandos/{comando_id}")
async def sync_robo_comando_feito(
    comando_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    c = (
        await session.execute(
            select(DenunciaRoboComando).where(DenunciaRoboComando.id == comando_id)
        )
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "denuncia_comando_nao_encontrado"})
    c.entregue_em = datetime.now(UTC)
    c.ok = bool(corpo.get("ok"))
    c.resultado = str(corpo.get("resultado") or "")[:1000]
    await session.commit()
    return {"ok": True}


def _pasta_anexos() -> Path:
    p = Path(get_settings().uploads_dir) / PASTA_ANEXOS
    p.mkdir(parents=True, exist_ok=True)
    return p


def _anexo_resumo(x: DenunciaAnexo) -> dict:
    tipo_mini, nome_tipo = TIPOS_ANEXO.get(x.tipo, ("Outro", x.tipo))
    return {
        "id": x.id, "caso_id": x.caso_id, "anuncio_id": x.anuncio_id, "tipo": x.tipo,
        "tipo_nome": nome_tipo, "tipo_prova": tipo_mini, "nome": x.nome, "tamanho": x.tamanho,
        "sha256": x.sha256, "link": x.link, "obs": x.obs, "tem_arquivo": bool(x.arquivo_local),
        "enviado_por": x.enviado_por,
        "enviado_em": x.enviado_em.isoformat() if x.enviado_em else None,
        "entregue_em": x.entregue_em.isoformat() if x.entregue_em else None,
        "ok": x.ok, "resultado": x.resultado,
    }


@sync_router.get("/anexos")
async def sync_anexos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """Provas anexadas no DaVinci que o mini ainda não entregou ao sistema de lá (sem prazo:
    mini desligado na hora = entrega quando voltar)."""
    rows = (
        await session.execute(
            select(DenunciaAnexo)
            .where(DenunciaAnexo.entregue_em.is_(None))
            .order_by(DenunciaAnexo.id)
            .limit(20)
        )
    ).scalars().all()
    return {"anexos": [_anexo_resumo(x) for x in rows]}


@sync_router.get("/anexos/{anexo_id}/arquivo")
async def sync_anexo_arquivo(
    anexo_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> FileResponse:
    x = (
        await session.execute(select(DenunciaAnexo).where(DenunciaAnexo.id == anexo_id))
    ).scalar_one_or_none()
    if x is None or not x.arquivo_local:
        raise HTTPException(404, detail={"code": "denuncia_anexo_sem_arquivo"})
    caminho = Path(get_settings().uploads_dir) / x.arquivo_local
    if not caminho.is_file():
        raise HTTPException(404, detail={"code": "denuncia_anexo_sem_arquivo"})
    return FileResponse(caminho, filename=x.nome or caminho.name)


@sync_router.post("/anexos/{anexo_id}")
async def sync_anexo_entregue(
    anexo_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """O mini entregou (ou não) ao sistema de lá. Entregue com sucesso: o arquivo daqui some
    (a prova volta na cópia, e o original fica no mini e no MEGA)."""
    x = (
        await session.execute(select(DenunciaAnexo).where(DenunciaAnexo.id == anexo_id))
    ).scalar_one_or_none()
    if x is None:
        raise HTTPException(404, detail={"code": "denuncia_anexo_nao_encontrado"})
    x.entregue_em = datetime.now(UTC)
    x.ok = bool(corpo.get("ok"))
    x.resultado = str(corpo.get("resultado") or "")[:1000]
    if x.ok and x.arquivo_local:
        (Path(get_settings().uploads_dir) / x.arquivo_local).unlink(missing_ok=True)
        x.arquivo_local = None
    await session.commit()
    return {"ok": True}


# ── pasta do jurídico (13/10/2026) — o mini conta como foi a montagem e o envio ──────────────────
# Vinicius: "eu acionar esses botão dentro dos casos e enviar quando eu quiser". O mini pega os
# comandos `juridico_montar` / `juridico_enviar` (GET …/robo/comandos) e responde por aqui: a
# montagem (status + o que montou em `info`), o zip (PUT …/arquivo — de preferência ANTES do
# "pronta") e o envio pelo Tuta.
_STATUS_PASTA_MINI = ("montando", "pronta", "erro")
_STATUS_ENVIO_MINI = ("enviando", "enviado", "erro")


def _pasta_juridico() -> Path:
    p = Path(get_settings().uploads_dir) / PASTA_JURIDICO
    p.mkdir(parents=True, exist_ok=True)
    return p


async def _pasta_do_sync(session: AsyncSession, pasta_id: int) -> DenunciaJuridicoPasta:
    p = await session.get(DenunciaJuridicoPasta, pasta_id)
    if p is None:
        raise HTTPException(404, detail={"code": "denuncia_pasta_nao_encontrada"})
    return p


@sync_router.post("/juridico/pastas/{pasta_id}")
async def sync_pasta_juridico(
    pasta_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Corpo: {status: 'montando' | 'pronta' | 'erro', resultado?, info?}. `info` (arquivos,
    avisos, nome_zip, para/cc/de do e-mail…) junta com o que já veio."""
    p = await _pasta_do_sync(session, pasta_id)
    status = corpo.get("status")
    info = corpo.get("info")
    if status not in _STATUS_PASTA_MINI or (info is not None and not isinstance(info, dict)):
        raise HTTPException(422, detail={"code": "denuncia_pasta_status_invalido"})
    p.status = status
    p.resultado = str(corpo.get("resultado") or "")[:2000] or None
    if info:
        p.info = {**(p.info or {}), **info}
    if status == "pronta":
        p.pronta_em = datetime.now(UTC)
    await session.commit()
    logger.info("denuncia_pasta_juridico", pasta=pasta_id, caso=p.caso_id, status=status)
    return {"ok": True}


@sync_router.put("/juridico/pastas/{pasta_id}/arquivo")
async def sync_pasta_juridico_arquivo(
    pasta_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """Corpo = o zip cru (até `TETO_PASTA_BYTES`). Chegou: o zip das pastas mais velhas do mesmo
    caso sai do disco (disco do servidor curto — só a última pasta interessa)."""
    p = await _pasta_do_sync(session, pasta_id)
    pasta = _pasta_juridico()
    h, total = hashlib.sha256(), 0
    fd, tmp = tempfile.mkstemp(dir=pasta, prefix=f".{pasta_id}-")
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                total += len(chunk)
                if total > TETO_PASTA_BYTES:
                    raise HTTPException(413, detail={"code": "denuncia_pasta_grande_demais"})
                h.update(chunk)
                f.write(chunk)
        os.replace(tmp, pasta / f"{pasta_id}.zip")
        tmp = ""
    finally:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
    p.arquivo_local, p.tamanho = f"{PASTA_JURIDICO}/{pasta_id}.zip", total
    velhas = (
        await session.execute(
            select(DenunciaJuridicoPasta).where(
                DenunciaJuridicoPasta.caso_id == p.caso_id,
                DenunciaJuridicoPasta.id < p.id,
                DenunciaJuridicoPasta.arquivo_local.is_not(None),
            )
        )
    ).scalars().all()
    for v in velhas:
        (Path(get_settings().uploads_dir) / str(v.arquivo_local)).unlink(missing_ok=True)
        v.arquivo_local = None
    await session.commit()
    return {"ok": True, "tamanho": total, "sha256": h.hexdigest()}


@sync_router.post("/juridico/pastas/{pasta_id}/envio")
async def sync_pasta_juridico_envio(
    pasta_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Corpo: {status: 'enviando' | 'enviado' | 'erro', resultado?, enviado_em? (ISO), info?}.
    Enviado ao advogado: o caso vira "Com jurídico" na hora (`juridico_data` = dia do envio, em
    Brasília — o mesmo campo do status trocado à mão; o status escolhido à mão não muda). Enviado a
    outro e-mail (teste, escolhido na tela): fica 'teste' e o caso não muda."""
    p = await _pasta_do_sync(session, pasta_id)
    status = corpo.get("status")
    info = corpo.get("info")
    if status not in _STATUS_ENVIO_MINI or (info is not None and not isinstance(info, dict)):
        raise HTTPException(422, detail={"code": "denuncia_envio_status_invalido"})
    quando = datetime.now(UTC)
    if status == "enviado" and corpo.get("enviado_em"):
        try:
            quando = datetime.fromisoformat(str(corpo["enviado_em"]))
        except ValueError:
            raise HTTPException(
                422, detail={"code": "denuncia_data_invalida", "campo": "enviado_em"}
            ) from None
        if quando.tzinfo is None:   # sem fuso = hora do mini (Brasília)
            quando = quando.replace(tzinfo=relatorio_dia.FUSO)
    teste = bool((p.envio_info or {}).get("teste"))
    p.envio_status = "teste" if status == "enviado" and teste else status
    p.envio_resultado = str(corpo.get("resultado") or "")[:2000] or None
    if info:
        p.envio_info = {**(p.envio_info or {}), **info}
    if status == "enviado":
        p.envio_em = quando
        if not teste:
            x = await session.get(DenunciaCasoExtra, p.caso_id)
            if x is None:
                x = DenunciaCasoExtra(caso_id=p.caso_id)
                session.add(x)
            x.juridico_data = quando.astimezone(relatorio_dia.FUSO).date()
    await session.commit()
    logger.info("denuncia_pasta_juridico_envio", pasta=pasta_id, caso=p.caso_id,
                status=p.envio_status)
    return {"ok": True}


# Rota genérica por último: `/pulso` e `/robo` acima não podem cair aqui.
@sync_router.post("/{tabela}")
async def sync_tabela(
    tabela: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    remetente: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Grava as linhas novas/mudadas (`linhas`) e apaga as que sumiram no mini
    (`removidos`). Idempotente: mandar a mesma linha duas vezes só regrava."""
    if tabela not in TABELAS:
        raise HTTPException(404, detail={"code": "denuncia_tabela_desconhecida", "tabela": tabela})
    modelo, chave, conv, colunas = TABELAS[tabela]
    linhas = corpo.get("linhas") or []
    removidos = corpo.get("removidos") or []
    if not isinstance(linhas, list) or not isinstance(removidos, list):
        raise HTTPException(422, detail={"code": "denuncia_corpo_invalido"})
    if len(linhas) > MAX_LINHAS_LOTE or len(removidos) > 50_000:
        raise HTTPException(413, detail={"code": "denuncia_lote_grande"})

    valores = []
    for r in linhas:
        if not isinstance(r, dict) or r.get(chave) in (None, ""):
            raise HTTPException(422, detail={"code": "denuncia_linha_sem_chave", "chave": chave})
        try:
            k = conv(r[chave])
        except (TypeError, ValueError):
            raise HTTPException(
                422, detail={"code": "denuncia_chave_invalida", "valor": str(r[chave])[:40]}
            ) from None
        v = {chave: k, "dados": r, "recebido_em": datetime.now(UTC)}
        for col, f in colunas.items():
            v[col] = f(r)
        valores.append(v)

    if valores:
        stmt = pg_insert(modelo).values(valores)
        atualiza = {c: stmt.excluded[c] for c in ["dados", "recebido_em", *colunas.keys()]}
        await session.execute(
            stmt.on_conflict_do_update(index_elements=[chave], set_=atualiza)
        )
    apagados = 0
    if removidos:
        try:
            ids = [conv(x) for x in removidos]
        except (TypeError, ValueError):
            raise HTTPException(422, detail={"code": "denuncia_removido_invalido"}) from None
        res = await session.execute(delete(modelo).where(getattr(modelo, chave).in_(ids)))
        apagados = res.rowcount or 0
        if tabela == "provas":
            # o arquivo vai junto (a linha que sumiu no mini não volta)
            for pid in ids:
                for f in _pasta_provas().glob(f"{pid}.*"):
                    f.unlink(missing_ok=True)
    remetente.ultimo_envio_em = datetime.now(UTC)
    await session.commit()
    logger.info(
        "denuncia_sync", tabela=tabela, gravadas=len(valores), apagadas=apagados,
        remetente=remetente.nome,
    )
    return {"gravadas": len(valores), "apagadas": apagados}


@sync_router.get("/provas-pedidas")
async def sync_provas_pedidas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """Provas que alguém clicou pra ver e ainda não estão aqui. O mini
    pergunta a cada poucos segundos e sobe só essas (PUT abaixo)."""
    ids = (
        await session.execute(
            select(DenunciaProva.id)
            .where(
                DenunciaProva.arquivo_local.is_(None),
                DenunciaProva.arquivo_pedido_em >= datetime.now(UTC) - PEDIDO_PROVA_VALE,
            )
            .order_by(DenunciaProva.arquivo_pedido_em)
        )
    ).scalars().all()
    return {"ids": list(ids)}


@sync_router.get("/provas-sem-arquivo")
async def sync_provas_sem_arquivo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """Ids das provas cuja linha já chegou mas o arquivo não."""
    ids = (
        await session.execute(
            select(DenunciaProva.id)
            .where(DenunciaProva.arquivo_local.is_(None))
            .order_by(DenunciaProva.id.desc())
        )
    ).scalars().all()
    return {"ids": list(ids)}


def _pasta_provas() -> Path:
    p = Path(get_settings().uploads_dir) / PASTA_PROVAS
    p.mkdir(parents=True, exist_ok=True)
    return p


_EXT_OK = re.compile(r"^\.[a-z0-9]{1,5}$")


@sync_router.put("/provas/{prova_id}/arquivo")
async def sync_prova_arquivo(
    prova_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """Corpo = o arquivo cru. Confere o sha256 com o da linha (quando a linha
    tem) antes de guardar; arquivo diferente → 409 e nada muda."""
    prova = (
        await session.execute(select(DenunciaProva).where(DenunciaProva.id == prova_id))
    ).scalar_one_or_none()
    if prova is None:
        raise HTTPException(404, detail={"code": "denuncia_prova_sem_linha"})
    nome = str(prova.dados.get("arquivo") or prova.dados.get("nome_original") or "")
    ext = os.path.splitext(nome)[1].lower()
    if not _EXT_OK.match(ext):
        ext = ".bin"
    pasta = _pasta_provas()
    h = hashlib.sha256()
    fd, tmp = tempfile.mkstemp(dir=pasta, prefix=f".{prova_id}-")
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                h.update(chunk)
                f.write(chunk)
        digest = h.hexdigest()
        if prova.sha256 and prova.sha256.lower() != digest:
            raise HTTPException(
                409, detail={"code": "denuncia_prova_sha256_diferente", "recebido": digest}
            )
        destino = pasta / f"{prova_id}{ext}"
        os.replace(tmp, destino)
        tmp = ""
    finally:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
    prova.arquivo_local = f"{PASTA_PROVAS}/{prova_id}{ext}"
    prova.arquivo_pedido_em = None
    apagados = _caber_no_teto(manter=destino)
    if apagados:
        await session.execute(
            update(DenunciaProva).where(DenunciaProva.id.in_(apagados)).values(arquivo_local=None)
        )
    await session.commit()
    return {"ok": True, "sha256": digest}


def _caber_no_teto(manter: Path) -> list[int]:
    """Apaga do disco as provas abertas há mais tempo (mtime: chegada ou
    última abertura) até o total caber em `TETO_PROVAS_BYTES`. Devolve os ids
    apagados — clicando de novo, o mini manda outra vez."""
    arquivos = [f for f in _pasta_provas().iterdir() if f.is_file() and not f.name.startswith(".")]
    total = sum(f.stat().st_size for f in arquivos)
    apagados: list[int] = []
    for f in sorted(arquivos, key=lambda f: f.stat().st_mtime):
        if total <= TETO_PROVAS_BYTES:
            break
        if f == manter:
            continue
        total -= f.stat().st_size
        f.unlink(missing_ok=True)
        if f.stem.isdigit():
            apagados.append(int(f.stem))
    return apagados


# ─────────────────────────────────────────────────────────────── telas


def _nome_prova(p: DenunciaProva) -> str:
    d = p.dados or {}
    return d.get("nome_original") or os.path.basename(str(d.get("arquivo") or "")) or f"prova {p.id}"


_RE_EXTENSAO_PROVA = re.compile(r"\.(png|jpe?g|html?|pdf)$", re.I)


def _print_do_anuncio(p: DenunciaProva) -> bool:
    """Print da página tirado pelo robô (não a cópia que foi anexada à Anatel)."""
    obs = str((p.dados or {}).get("obs") or "")
    return p.tipo == "Captura no ato" and not obs.startswith("Captura enviada à Anatel")


def _grupos_provas(provas: list[DenunciaProva]) -> dict[int, str]:
    """28/10/2026 (Vinicius: "essa lista de prova enorme… muito print, muita besteira"): onde cada prova
    aparece na tela. "atual" = o último print de cada anúncio (a imagem e a cópia da página, mesmo nome),
    as cópias que foram à Anatel, o dossiê e as provas do caso; "denuncias" = os registros de cada
    denúncia na loja (também aparecem na própria denúncia); "historico" = prints antigos (já há um mais
    novo) e inválidos (captcha, outra página). Nada é apagado — só fica fechado na tela."""
    ultimo: dict[str | None, tuple[tuple[str, int], str]] = {}
    for p in provas:
        if _print_do_anuncio(p):
            chave = (str((p.dados or {}).get("enviado_em") or ""), p.id)
            if p.anuncio_id not in ultimo or chave > ultimo[p.anuncio_id][0]:
                ultimo[p.anuncio_id] = (chave, _RE_EXTENSAO_PROVA.sub("", _nome_prova(p)))
    grupos: dict[int, str] = {}
    for p in provas:
        tipo = p.tipo or ""
        if tipo.startswith("Captura inválida"):
            grupos[p.id] = "historico"
        elif _print_do_anuncio(p):
            mais_novo = _RE_EXTENSAO_PROVA.sub("", _nome_prova(p)) == ultimo[p.anuncio_id][1]
            grupos[p.id] = "atual" if mais_novo else "historico"
        elif tipo == "Registro da denúncia":
            grupos[p.id] = "denuncias"
        else:
            grupos[p.id] = "atual"
    return grupos


def _prova_resumo(p: DenunciaProva, grupo: str = "atual") -> dict:
    d = p.dados or {}
    nome = _nome_prova(p)
    tipo_mime = mimetypes.guess_type(nome)[0] or mimetypes.guess_type(str(d.get("arquivo") or ""))[0]
    return {
        "id": p.id,
        "anuncio_id": p.anuncio_id,
        "caso_id": p.caso_id,
        "denuncia_id": p.denuncia_id,
        "tipo": p.tipo,
        "grupo": grupo,
        "nome": nome,
        "mime": tipo_mime,
        "tamanho": p.tamanho,
        "enviado_em": d.get("enviado_em"),
        "enviado_por": d.get("enviado_por"),
        "obs": d.get("obs"),
        # 30/09: as provas ficam no MEGA (conta sac@makisa), não no disco do
        # DaVinci — a tela mostra a pasta e copia o caminho.
        "mega_caminho": d.get("mega_caminho"),
        "mega_em": d.get("mega_em"),
        "tem_arquivo": p.arquivo_local is not None,
    }


@router.get("/resumo")
async def resumo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    ultimo = (
        await session.execute(
            select(func.max(DenunciaRemetente.ultimo_envio_em)).where(
                DenunciaRemetente.revoked_at.is_(None)
            )
        )
    ).scalar()
    contagens = {}
    for nome, m in (
        ("anuncios", DenunciaAnuncio),
        ("denuncias", DenunciaDenuncia),
        ("casos", DenunciaCaso),
        ("provas", DenunciaProva),
    ):
        contagens[nome] = (await session.execute(select(func.count()).select_from(m))).scalar() or 0
    # prova que o sistema do mini ainda não conseguiu pôr no MEGA (login do
    # MEGA caiu, sem internet…) — a tela avisa quando passa de zero.
    contagens["provas_fora_do_mega"] = (
        await session.execute(
            select(func.count())
            .select_from(DenunciaProva)
            .where(DenunciaProva.dados["mega_em"].astext.is_(None))
        )
    ).scalar() or 0
    return {"ultimo_envio_em": ultimo, **contagens}


@router.get("/robo")
async def robo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    """Aba Robô: em que passo a rodada está, o que cada frente faz agora e o
    que precisa de alguém (regras em `services/denuncia_robo.py`)."""
    st = (
        await session.execute(
            select(DenunciaRoboStatus).order_by(DenunciaRoboStatus.recebido_em.desc()).limit(1)
        )
    ).scalar_one_or_none()
    tratadas = set(
        (
            await session.execute(
                select(DenunciaRoboTratada.chave).where(
                    DenunciaRoboTratada.tratada_em >= datetime.now(UTC) - TRATADA_VALE
                )
            )
        ).scalars().all()
    )
    painel = montar_painel(st.dados if st else None, st.recebido_em if st else None,
                           datetime.now(UTC), tratadas=tratadas, agenda=await _agenda(session),
                           janela=await _janela(session))
    comandos = (
        await session.execute(
            select(DenunciaRoboComando).order_by(DenunciaRoboComando.id.desc()).limit(30)
        )
    ).scalars().all()
    painel["comandos"] = [
        {"id": c.id, "tipo": c.tipo, "dados": c.dados, "pedido_por": c.pedido_por,
         "pedido_em": c.pedido_em, "entregue_em": c.entregue_em, "ok": c.ok,
         "resultado": c.resultado,
         "caducou": c.entregue_em is None and datetime.now(UTC) - c.pedido_em > COMANDO_VALE}
        for c in comandos
    ]
    # 05/10: relatório do dia fechado e não lido = linha nas Ocorrências
    painel["relatorios"] = await relatorio_dia.pendentes(session, datetime.now(UTC))
    return painel


async def _comando(session: AsyncSession, u: User, tipo: str, dados: dict) -> dict:
    c = DenunciaRoboComando(tipo=tipo, dados=dados, pedido_por=nome_do_usuario(u))
    session.add(c)
    await session.flush()
    cid = c.id
    await session.commit()
    logger.info("denuncia_robo_comando", tipo=tipo, dados=dados, por=u.email)
    return {"id": cid}


@router.post("/robo/automatico")
async def robo_automatico(
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Liga/desliga a rotina automática do robô (despertador das 06/12/18h e
    o ciclo de e-mails de 3 em 3 h). Desligada = só roda o passo pedido."""
    if not isinstance(corpo.get("ligado"), bool):
        raise HTTPException(422, detail={"code": "denuncia_robo_ligado_invalido"})
    return await _comando(session, u, "automatico", {"ligado": corpo["ligado"]})


@router.post("/robo/ocorrencias/tratar")
async def robo_tratar(
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """"Tratado" numa ocorrência do robô: some da lista. Se o problema tem
    chave própria no robô, o mini também grava a resolução lá."""
    chave = corpo.get("chave")
    if not isinstance(chave, str) or not chave.startswith(("prob:", "agora:")) or len(chave) > 300:
        raise HTTPException(422, detail={"code": "denuncia_ocorrencia_invalida"})
    stmt = pg_insert(DenunciaRoboTratada).values(
        chave=chave, titulo=str(corpo.get("titulo") or "")[:300], tratada_por=nome_do_usuario(u),
        tratada_em=datetime.now(UTC),
    )
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["chave"],
        set_={"tratada_por": stmt.excluded.tratada_por, "tratada_em": stmt.excluded.tratada_em},
    ))
    robo_chave = corpo.get("robo_chave")
    if isinstance(robo_chave, str) and robo_chave and chave == f"prob:{robo_chave}":
        session.add(DenunciaRoboComando(
            tipo="resolver", dados={"chave": robo_chave}, pedido_por=nome_do_usuario(u)
        ))
    await session.commit()
    return {"ok": True}


@router.post("/robo/passo")
async def robo_passo(
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Pede ao robô um passo da rodada agora (o mesmo que o pedir_tarefa.py
    --retomar faz no mini)."""
    acao = corpo.get("acao")
    if acao not in PASSOS:
        raise HTTPException(422, detail={"code": "denuncia_robo_passo_invalido", "acao": acao})
    if acao in EM_CRIACAO:   # 07/10: passo ainda sem robô ou sendo refeito (13/10: nenhum)
        raise HTTPException(422, detail={"code": "denuncia_robo_passo_em_criacao", "acao": acao})
    return await _comando(session, u, "passo", {"acao": acao})


@router.put("/robo/agenda/{acao}")
async def robo_agenda(
    acao: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """02/10 (Vinicius): liga/desliga um passo e/ou troca os horários dele. O despertador do mini
    passa a seguir na hora (comando "agenda"; e o mini relê a agenda a cada minuto)."""
    if acao not in PASSOS:
        raise HTTPException(422, detail={"code": "denuncia_robo_passo_invalido", "acao": acao})
    if acao in EM_CRIACAO:   # 07/10: passo ainda sem robô ou sendo refeito (13/10: nenhum)
        raise HTTPException(422, detail={"code": "denuncia_robo_passo_em_criacao", "acao": acao})
    if "ligado" in corpo and not isinstance(corpo["ligado"], bool):
        raise HTTPException(422, detail={"code": "denuncia_robo_ligado_invalido"})
    horarios = None
    if "horarios" in corpo:
        horarios = normalizar_horarios(corpo["horarios"])
        if horarios is None:
            raise HTTPException(422, detail={"code": "denuncia_robo_horario_invalido"})
    if "ligado" not in corpo and horarios is None:
        raise HTTPException(422, detail={"code": "denuncia_robo_agenda_vazia"})
    row = await session.get(DenunciaRoboAgenda, acao)
    if row is None:
        row = DenunciaRoboAgenda(acao=acao, ligado=False, horarios=[])
        session.add(row)
    if "ligado" in corpo:
        row.ligado = corpo["ligado"]
    if horarios is not None:
        row.horarios = horarios
    row.atualizado_por = nome_do_usuario(u)
    await session.flush()
    dados = {"acao": acao, "ligado": row.ligado, "horarios": list(row.horarios or [])}
    await _comando(session, u, "agenda", dados)   # commita a linha junto
    return dados


@router.put("/robo/janela")
async def robo_janela(
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """16/10 (Vinicius): a janela da noite do robô — início e fim, ligada ou não. Fora dela o robô
    não começa passo da agenda e o que estiver rodando no fim para no ponto seguro. Vai pro mini
    junto com a agenda (comando "agenda" na hora; o mini também relê a cada minuto)."""
    janela = normalizar_janela(corpo)
    if janela is None:
        raise HTTPException(422, detail={"code": "denuncia_robo_janela_invalida"})
    row = await session.get(DenunciaRoboConfig, "janela_noite")
    if row is None:
        row = DenunciaRoboConfig(chave="janela_noite", valor={})
        session.add(row)
    row.valor = janela
    row.atualizado_por = nome_do_usuario(u)
    await session.flush()
    await _comando(session, u, "agenda", {"janela_noite": janela})   # commita a linha junto
    return janela


# ───────────────────── relatório do dia (05/10/2026) — regras em services/denuncia_relatorio.py


def _dia_valido(dia: date) -> date:
    hoje = datetime.now(UTC).astimezone(relatorio_dia.FUSO).date()
    if dia > hoje or dia < date(2026, 9, 1):
        raise HTTPException(404, detail={"code": "denuncia_relatorio_dia_invalido"})
    return dia


@router.get("/relatorios")
async def relatorios(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    limite: Annotated[int, Query(ge=1, le=120)] = 60,
) -> dict:
    """Os relatórios guardados (do mais novo pro mais velho), com os números da manchete. Hoje
    não entra (ainda em andamento: abre por `/relatorios/{hoje}`)."""
    rows = (await session.execute(
        select(DenunciaRelatorio).where(DenunciaRelatorio.fechado_em.is_not(None))
        .order_by(DenunciaRelatorio.dia.desc()).limit(limite)
    )).scalars().all()
    return {
        "hoje": datetime.now(UTC).astimezone(relatorio_dia.FUSO).date().isoformat(),
        "dias": [{"dia": r.dia.isoformat(), "lido_em": r.lido_em, "lido_por": r.lido_por,
                  **relatorio_dia.manchete(r.numeros)} for r in rows],
    }


@router.get("/relatorios/{dia}")
async def relatorio(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    """O relatório de um dia: hoje ao vivo; dia que passou congelado (congela na 1ª vez)."""
    rel = await relatorio_dia.relatorio(session, _dia_valido(dia), datetime.now(UTC))
    await session.commit()
    return rel


@router.get("/relatorios/{dia}/excel")
async def relatorio_excel(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> StreamingResponse:
    """Vinicius, 05/10: "esse relatório tem que sair em Excel" — abas Resumo, Anúncios novos,
    Denúncias nas lojas, Anatel, Respostas, Saíram do ar e Robô (passos + ocorrências)."""
    rel = await relatorio_dia.relatorio(session, _dia_valido(dia), datetime.now(UTC))
    await session.commit()
    return StreamingResponse(
        relatorio_dia.excel(rel),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="robo-denuncia-{dia.isoformat()}.xlsx"'
        },
    )


@router.get("/relatorios/{dia}/excel/link")
async def relatorio_excel_link(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    t: str = "",
) -> StreamingResponse:
    """06/10 (Vinicius): o Excel do link que vai no Threema — baixa SEM login (o Roma não tem),
    só com o token assinado daquele dia, que vale 7 dias (services/denuncia_relatorio_threema)."""
    from app.services.denuncia_relatorio_threema import confere_excel

    agora = datetime.now(UTC)
    if not confere_excel(dia, t, agora):
        raise HTTPException(403, detail={"code": "denuncia_relatorio_link_invalido"})
    rel = await relatorio_dia.relatorio(session, _dia_valido(dia), agora)
    await session.commit()
    return StreamingResponse(
        relatorio_dia.excel(rel),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="robo-denuncia-{dia.isoformat()}.xlsx"'
        },
    )


@router.post("/relatorios/{dia}/threema/teste")
async def relatorio_threema_teste(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """06/10 ("manda só no Cairo um teste… para eu aprovar"): a mensagem do relatório de um dia
    pra UM destinatário do diretório do Threema ({"para": "M5TT27JA"}), sem marcar o dia como
    enviado."""
    from app.services.denuncia_relatorio_threema import enviar_teste

    para = str(corpo.get("para") or "")
    r = await enviar_teste(session, _dia_valido(dia), para, datetime.now(UTC))
    if not r["enviado"]:
        raise HTTPException(422, detail={"code": "denuncia_relatorio_teste", "motivo": r["motivo"]})
    return r


@router.post("/relatorios/{dia}/lido")
async def relatorio_lido(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
) -> dict:
    """"Lido": o relatório sai das Ocorrências (continua na lista dos anteriores)."""
    row = await session.get(DenunciaRelatorio, dia)
    if row is None or row.fechado_em is None:
        raise HTTPException(404, detail={"code": "denuncia_relatorio_nao_fechado"})
    row.lido_em = datetime.now(UTC)
    row.lido_por = nome_do_usuario(u)
    await session.commit()
    return {"ok": True}


_ORDEM_ANUNCIOS = {
    "vendas": (DenunciaAnuncio.vendas.desc(), DenunciaAnuncio.id),
    "novos": (DenunciaAnuncio.visto_primeiro.desc().nulls_last(), DenunciaAnuncio.id),
    "loja": (DenunciaAnuncio.loja, DenunciaAnuncio.vendas.desc()),
    "grupo": (DenunciaAnuncio.grupo, DenunciaAnuncio.vendas.desc()),
}


# "Por loja" (01/10): loja sem shop_id no anúncio vem com este valor no filtro.
SEM_LOJA = "_sem"


def _filtro_anuncios(
    q: str | None, marketplace: str | None, grupo: str | None, situacao: str | None,
    loja: str | None, den: str | None, propria: str,
) -> tuple[list, Any]:
    """Recorte da aba Anúncios — o mesmo nas visões "por anúncio" e "por loja"."""
    A = DenunciaAnuncio
    nden = (
        select(func.count())
        .select_from(DenunciaDenuncia)
        .where(DenunciaDenuncia.anuncio_id == A.id)
        .correlate(A)
        .scalar_subquery()
    )
    conds = []
    if propria in ("0", "1"):
        conds.append(A.propria == int(propria))
    if grupo:
        conds.append(A.grupo == grupo)
    else:
        conds.append(func.coalesce(A.grupo, "").notin_(GRUPOS_ESCONDIDOS))
    if situacao:
        conds.append(A.situacao == situacao)
    if marketplace:
        conds.append(A.marketplace == marketplace)
    if loja == SEM_LOJA:
        conds.append(A.shop_id.is_(None))
    elif loja:
        conds.append(A.shop_id == loja)
    if den == "com":
        conds.append(nden > 0)
    elif den == "sem":
        conds.append(nden == 0)
    if q and q.strip():
        t = f"%{q.strip()}%"
        conds.append(
            or_(
                A.id.ilike(t),
                A.loja.ilike(t),
                A.titulo.ilike(t),
                A.shop_id.ilike(t),
                A.dados["hom"].astext.ilike(t),
                A.dados["inmetro"].astext.ilike(t),
            )
        )
    return conds, nden


async def _numeros_e_opcoes(session: AsyncSession, conds: list, nden: Any, total: int) -> dict:
    """Números do topo e opções dos filtros, sobre o mesmo recorte (sem limite)."""
    A = DenunciaAnuncio
    base = select(A.situacao, func.count()).where(*conds).group_by(A.situacao)
    por_situacao = {k or "": v for k, v in (await session.execute(base)).all()}
    com_den = (
        await session.execute(select(func.count()).select_from(A).where(*conds, nden > 0))
    ).scalar() or 0
    marketplaces = (
        await session.execute(select(A.marketplace).distinct().order_by(A.marketplace))
    ).scalars().all()
    grupos = (
        await session.execute(select(A.grupo).distinct().order_by(A.grupo))
    ).scalars().all()
    return {
        "numeros": {
            "total": total,
            "ativos": por_situacao.get("ativo", 0),
            "fora_do_ar": por_situacao.get("fora do ar", 0),
            "com_denuncia": com_den,
        },
        "opcoes": {
            "marketplaces": [m for m in marketplaces if m],
            "grupos": [g for g in grupos if g],
        },
    }


@router.get("/anuncios")
async def listar_anuncios(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    q: str | None = None,
    marketplace: str | None = None,
    grupo: str | None = None,
    situacao: str | None = None,
    loja: str | None = None,
    den: Annotated[str | None, Query(pattern="^(com|sem)$")] = None,
    propria: Annotated[str, Query(pattern="^(0|1|todas)$")] = "0",
    ordem: str = "vendas",
    limite: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    A = DenunciaAnuncio
    conds, nden = _filtro_anuncios(q, marketplace, grupo, situacao, loja, den, propria)
    nprov = (
        select(func.count())
        .select_from(DenunciaProva)
        .where(DenunciaProva.anuncio_id == A.id)
        .correlate(A)
        .scalar_subquery()
    )
    caso = (
        select(DenunciaCaso.codigo)
        .where(DenunciaCaso.anuncio_id == A.id)
        .correlate(A)
        .limit(1)
        .scalar_subquery()
    )
    total = (await session.execute(select(func.count()).select_from(A).where(*conds))).scalar() or 0
    rows = (
        await session.execute(
            select(A, nden.label("nden"), nprov.label("nprov"), caso.label("caso"))
            .where(*conds)
            .order_by(*_ORDEM_ANUNCIOS.get(ordem, _ORDEM_ANUNCIOS["vendas"]))
            .limit(limite)
            .offset(offset)
        )
    ).all()
    itens = []
    for a, n_den, n_prov, cod in rows:
        d = a.dados or {}
        itens.append(
            {
                "id": a.id,
                "marketplace": a.marketplace,
                "shop_id": a.shop_id,
                "loja": a.loja,
                "titulo": a.titulo,
                "url": d.get("url"),
                "hom": d.get("hom"),
                "inmetro": d.get("inmetro"),
                "certificacao": d.get("certificacao"),
                "grupo": a.grupo,
                "escopo": a.escopo,
                "vendas": a.vendas,
                "situacao": a.situacao,
                "propria": a.propria,
                "marca_uranyx": d.get("marca_uranyx"),
                "a_conferir": d.get("a_conferir"),
                "visto_primeiro": a.visto_primeiro,
                "visto_ultimo": d.get("visto_ultimo"),
                "saiu_em": d.get("saiu_em"),
                "nden": n_den,
                "nprov": n_prov,
                "caso": cod,
            }
        )
    return {"total": total, "itens": itens, **await _numeros_e_opcoes(session, conds, nden, total)}


_ORDEM_LOJAS = {"vendas", "anuncios", "denuncias", "nome"}


@router.get("/anuncios/lojas")
async def anuncios_por_loja(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    q: str | None = None,
    marketplace: str | None = None,
    grupo: str | None = None,
    situacao: str | None = None,
    den: Annotated[str | None, Query(pattern="^(com|sem)$")] = None,
    propria: Annotated[str, Query(pattern="^(0|1|todas)$")] = "0",
    ordem: str = "vendas",
    limite: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> dict:
    """Vinicius, 01/10: "por loja — essa loja quantos anúncios tem, a soma das
    vendas". Os anúncios do mesmo recorte da lista, somados por marketplace +
    loja; abrir a loja = GET /anuncios?loja=<shop_id>."""
    A = DenunciaAnuncio
    conds, nden = _filtro_anuncios(q, marketplace, grupo, situacao, None, den, propria)
    dens = (
        select(DenunciaDenuncia.anuncio_id.label("aid"), func.count().label("n"))
        .group_by(DenunciaDenuncia.anuncio_id)
        .subquery()
    )

    def conta(cond: Any) -> Any:
        return func.sum(case((cond, 1), else_=0))

    n_den = func.coalesce(func.sum(dens.c.n), 0)
    vendas = func.coalesce(func.sum(A.vendas), 0)
    n_anuncios = func.count()
    ordenar = {
        "vendas": (vendas.desc(), n_anuncios.desc()),
        "anuncios": (n_anuncios.desc(), vendas.desc()),
        "denuncias": (n_den.desc(), vendas.desc()),
        "nome": (func.max(A.loja),),
    }[ordem if ordem in _ORDEM_LOJAS else "vendas"]
    q_lojas = (
        select(
            A.marketplace,
            A.shop_id,
            func.max(A.loja).label("loja"),
            n_anuncios.label("anuncios"),
            conta(A.situacao == "ativo").label("no_ar"),
            conta(A.situacao == "fora do ar").label("fora_do_ar"),
            vendas.label("vendas"),
            conta(A.grupo == "GRUPO 1").label("nosso"),
            conta(A.grupo == "GRUPO 2").label("diversos"),
            n_den.label("denuncias"),
            conta(dens.c.n > 0).label("com_denuncia"),
            func.max(A.visto_primeiro).label("ultimo_achado"),
        )
        .outerjoin(dens, dens.c.aid == A.id)
        .where(*conds)
        .group_by(A.marketplace, A.shop_id)
    )
    total_lojas = (
        await session.execute(select(func.count()).select_from(q_lojas.subquery()))
    ).scalar() or 0
    rows = (await session.execute(q_lojas.order_by(*ordenar).limit(limite))).all()
    itens = [
        {
            "marketplace": r.marketplace,
            "shop_id": r.shop_id,
            "chave": r.shop_id or SEM_LOJA,
            "loja": r.loja,
            "anuncios": r.anuncios,
            "no_ar": r.no_ar,
            "fora_do_ar": r.fora_do_ar,
            "vendas": int(r.vendas or 0),
            "nosso": r.nosso,
            "diversos": r.diversos,
            "outros": r.anuncios - r.nosso - r.diversos,
            "denuncias": int(r.denuncias or 0),
            "com_denuncia": r.com_denuncia,
            "ultimo_achado": r.ultimo_achado,
        }
        for r in rows
    ]
    total = (await session.execute(select(func.count()).select_from(A).where(*conds))).scalar() or 0
    return {
        "total": total_lojas,
        "itens": itens,
        **await _numeros_e_opcoes(session, conds, nden, total),
    }


@router.get("/anuncios/{anuncio_id}")
async def ver_anuncio(
    anuncio_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    a = (
        await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id == anuncio_id))
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, detail={"code": "denuncia_anuncio_nao_encontrado"})
    loja = None
    if a.shop_id:
        loja = (
            await session.execute(select(DenunciaLoja).where(DenunciaLoja.shop_id == a.shop_id))
        ).scalar_one_or_none()
    dens = (
        await session.execute(
            select(DenunciaDenuncia)
            .where(DenunciaDenuncia.anuncio_id == anuncio_id)
            .order_by(DenunciaDenuncia.data.desc(), DenunciaDenuncia.id.desc())
        )
    ).scalars().all()
    provas = (
        await session.execute(
            select(DenunciaProva)
            .where(DenunciaProva.anuncio_id == anuncio_id)
            .order_by(DenunciaProva.id.desc())
        )
    ).scalars().all()
    grupos = _grupos_provas(list(provas))
    verifs = (
        await session.execute(
            select(DenunciaVerificacao)
            .where(DenunciaVerificacao.anuncio_id == anuncio_id)
            .order_by(DenunciaVerificacao.id.desc())
            .limit(60)
        )
    ).scalars().all()
    casos = _cobertura(await _casos_ativos(session))(a)
    compras = (
        await session.execute(
            select(DenunciaCompra).where(DenunciaCompra.anuncio_id == anuncio_id)
        )
    ).scalars().all()
    # 01/10: a ficha mostra tudo junto — o status "na loja"/"na Anatel" e, em cada denúncia com
    # protocolo (a petição do SEI é por loja), os outros anúncios que ela cobre
    st = (await _status_dos_anuncios(session, [a]))[0]
    A = DenunciaAnuncio
    chaves = {(d.canal, d.protocolo) for d in dens if d.protocolo}
    junto: dict[str, list[dict]] = defaultdict(list)
    if chaves:
        rows = (
            await session.execute(
                select(
                    DenunciaDenuncia.canal, DenunciaDenuncia.protocolo,
                    A.id, A.loja, A.titulo, A.situacao,
                )
                .join(A, A.id == DenunciaDenuncia.anuncio_id)
                .where(
                    DenunciaDenuncia.protocolo.in_([p for _, p in chaves]),
                    DenunciaDenuncia.anuncio_id != anuncio_id,
                )
            )
        ).all()
        for canal, proto, aid, lj, tit, sit in rows:
            if (canal, proto) in chaves:
                junto[f"{canal}|{proto}"].append(
                    {"id": aid, "loja": lj, "titulo": tit, "situacao": sit}
                )
    return {
        "anuncio": a.dados,
        "loja": loja.dados if loja else None,
        "status": {"na_loja": st["loja_st"], "na_anatel": st["anatel_st"]},
        "junto": junto,
        "denuncias": [{**(d.dados or {}), "id": d.id} for d in dens],
        "provas": [_prova_resumo(p, grupos[p.id]) for p in provas],
        "verificacoes": [v.dados for v in verifs],
        "casos": [c.dados for c in casos],
        "compras": [c.dados for c in compras],
    }


def _den_dict(d: DenunciaDenuncia) -> dict:
    return {**(d.dados or {}), "id": d.id, "anuncio_id": d.anuncio_id, "canal": d.canal,
            "protocolo": d.protocolo, "data": d.data, "situacao": d.situacao,
            "resultado": d.resultado, "tipo": d.tipo, "prazo": d.prazo}


def _anuncio_base(a: DenunciaAnuncio) -> dict:
    d = a.dados or {}
    return {
        "id": a.id, "marketplace": a.marketplace, "shop_id": a.shop_id, "loja": a.loja,
        "titulo": a.titulo, "url": d.get("url"), "hom": d.get("hom"), "inmetro": d.get("inmetro"),
        "grupo": a.grupo, "vendas": a.vendas, "situacao": a.situacao, "propria": a.propria,
        "visto_primeiro": a.visto_primeiro, "saiu_em": d.get("saiu_em"),
    }


# ── caso por loja e lixeira (01/10/2026) ──────────────────────────────────────────────────────
# Vinicius: "o caso vai ser por loja informando todos os anúncios da loja" e "faz um botão excluir
# caso… ele estorna tudo e a loja volta a ficar zerada". Quem cria/exclui é o sistema do mini (o
# DaVinci só pede, pelo mesmo canal dos botões do Robô); até a cópia trazer o resultado, a tela já
# mostra "criando…" / esconde o caso. Excluído no mini nunca é apagado: status "Excluído".
CASO_EXCLUIDO = "Excluído"
# pedido entregue ao mini, mas a cópia (a cada 5 min — o mini também manda na hora) ainda não chegou
PEDIDO_CASO_VALE = timedelta(minutes=15)
FALHA_CASO_VALE = timedelta(hours=24)


def _anuncios_do_caso(k: DenunciaCaso) -> list[str]:
    """O anúncio principal e, no caso por loja, a lista que o mini guardou (JSON em `anuncios`)."""
    bruto = (k.dados or {}).get("anuncios")
    try:
        lista = json.loads(bruto) if isinstance(bruto, str) else (bruto or [])
    except ValueError:
        lista = []
    ids = [k.anuncio_id] if k.anuncio_id else []
    for x in lista if isinstance(lista, list) else []:
        if x and str(x) not in ids:
            ids.append(str(x))
    return ids


def _loja_do_caso(k: DenunciaCaso) -> tuple[str | None, str | None]:
    d = k.dados or {}
    return (_txt(d.get("marketplace")), _txt(d.get("shop_id")))


async def _pedidos_de_caso(session: AsyncSession) -> dict:
    """criar/excluir caso e trocar o anúncio principal pedidos ao mini que a cópia ainda não
    mostra, e os que deram errado."""
    agora = datetime.now(UTC)
    rows = (
        await session.execute(
            select(DenunciaRoboComando)
            .where(
                DenunciaRoboComando.tipo.in_(("criar_caso", "excluir_caso", "trocar_principal")),
                DenunciaRoboComando.pedido_em >= agora - FALHA_CASO_VALE,
            )
            .order_by(DenunciaRoboComando.id)
        )
    ).scalars().all()
    # o caso novo já chegou na cópia (linha da loja recebida depois do pedido)? sai do "criando…"
    # — e a troca do principal já chegou (a cópia mostra o anúncio novo)? sai do "trocando…"
    chegou: dict[str, datetime] = {}
    principal: dict[int, str | None] = {}
    if any(c.tipo in ("criar_caso", "trocar_principal") for c in rows):
        for k in (await session.execute(select(DenunciaCaso))).scalars():
            principal[k.id] = k.anuncio_id
            shop = _loja_do_caso(k)[1]
            if shop and (shop not in chegou or k.recebido_em > chegou[shop]):
                chegou[shop] = k.recebido_em
    criando: set[tuple[str | None, str]] = set()
    excluindo: set[int] = set()
    trocando: dict[int, str] = {}
    falhas: list[dict] = []
    for c in rows:
        d = c.dados or {}
        if c.tipo == "trocar_principal" and principal.get(int(d.get("caso_id") or 0)) == d.get(
            "anuncio_id"
        ):
            continue  # a cópia já mostra o anúncio novo
        no_ar = (c.entregue_em is None and agora - c.pedido_em <= COMANDO_VALE) or (
            c.ok and c.entregue_em is not None and agora - c.entregue_em <= PEDIDO_CASO_VALE
        )
        if no_ar and c.tipo == "criar_caso" and c.entregue_em is not None:
            veio = chegou.get(str(d.get("shop_id") or ""))
            no_ar = not (veio and veio > c.pedido_em)
        if no_ar:
            if c.tipo == "criar_caso" and d.get("shop_id"):
                criando.add((d.get("marketplace"), str(d["shop_id"])))
            elif c.tipo == "excluir_caso" and d.get("caso_id") is not None:
                excluindo.add(int(d["caso_id"]))
            elif c.tipo == "trocar_principal" and d.get("caso_id") is not None:
                trocando[int(d["caso_id"])] = str(d.get("anuncio_id") or "")
            continue
        if c.entregue_em is None or c.ok is False:
            o_que = {
                "criar_caso": f"criar o caso da loja {d.get('loja') or d.get('shop_id')}",
                "excluir_caso": f"excluir o {d.get('codigo') or 'caso'}",
                "trocar_principal": f"trocar o anúncio do {d.get('codigo') or 'caso'}",
            }[c.tipo]
            falhas.append({
                "id": c.id, "tipo": c.tipo, "texto": o_que, "pedido_em": c.pedido_em,
                "por": c.pedido_por,
                "resultado": c.resultado if c.entregue_em
                else "o robô do mini não pegou o pedido em 1 h (Mac desligado?)",
            })
    return {"criando": criando, "excluindo": excluindo, "trocando": trocando, "falhas": falhas}


async def _casos_ativos(session: AsyncSession, pedidos: dict | None = None) -> list[DenunciaCaso]:
    """Casos que valem nas telas: sem os excluídos (e os que estão sendo excluídos agora)."""
    pedidos = pedidos if pedidos is not None else await _pedidos_de_caso(session)
    casos = (await session.execute(select(DenunciaCaso).order_by(DenunciaCaso.id))).scalars().all()
    return [k for k in casos if k.status != CASO_EXCLUIDO and k.id not in pedidos["excluindo"]]


def _cobertura(casos: list[DenunciaCaso]) -> Any:
    """Índice "casos de um anúncio": ele é o principal ou está na lista do caso, ou o caso é da
    loja dele (o caso por loja cobre também anúncio achado depois). Devolve f(anúncio) → casos."""
    por_anuncio: dict[str, list[DenunciaCaso]] = defaultdict(list)
    por_loja: dict[str, list[tuple[str | None, DenunciaCaso]]] = defaultdict(list)
    for k in casos:
        for i in _anuncios_do_caso(k):
            por_anuncio[i].append(k)
        mp, shop = _loja_do_caso(k)
        if shop:
            por_loja[shop].append((mp, k))

    def de(a: Any) -> list[DenunciaCaso]:
        out = {k.id: k for k in por_anuncio.get(a.id, [])}
        for mp, k in por_loja.get(a.shop_id or "", []):
            if not mp or not a.marketplace or mp == a.marketplace:
                out[k.id] = k
        return [out[i] for i in sorted(out)]

    return de


async def _status_dos_anuncios(
    session: AsyncSession, anuncios: list[DenunciaAnuncio],
) -> list[dict]:
    """Cada anúncio com o status "na loja" e "na Anatel" (services/denuncia_painel)."""
    ids = [a.id for a in anuncios]
    dens: dict[str, list[dict]] = defaultdict(list)
    com_print: set[str] = set()
    if ids:
        for d in (
            await session.execute(
                select(DenunciaDenuncia).where(DenunciaDenuncia.anuncio_id.in_(ids))
            )
        ).scalars():
            dens[d.anuncio_id].append(_den_dict(d))
        com_print = set(
            (
                await session.execute(
                    select(DenunciaProva.anuncio_id)
                    .where(
                        DenunciaProva.anuncio_id.in_(ids), DenunciaProva.tipo == "Captura no ato",
                    )
                    .distinct()
                )
            ).scalars()
        )
    # 01/10 (Vinicius): coluna "Caso" — o número do caso e um botão que leva direto a ele. O caso
    # por loja cobre todos os anúncios dela; "criando…" enquanto o mini não devolve o caso novo.
    pedidos = await _pedidos_de_caso(session)
    casos_de = _cobertura(await _casos_ativos(session, pedidos) if ids else [])
    out = []
    for a in anuncios:
        base = _anuncio_base(a)
        base["casos"] = [{"id": k.id, "codigo": k.codigo, "status": k.status} for k in casos_de(a)]
        base["caso_pendente"] = not base["casos"] and bool(a.shop_id) and (
            (a.marketplace, a.shop_id) in pedidos["criando"] or (None, a.shop_id) in pedidos["criando"]
        )
        ds = dens.get(a.id, [])
        lst = painel.status_loja(ds, a.grupo)
        base["loja_st"] = painel.rotular(lst, painel.LOJA)
        ana = painel.status_anatel(base, ds, lst, a.id in com_print)
        base["anatel_st"] = painel.rotular(ana, painel.ANATEL)
        base["ultima_denuncia"] = max((x.get("data") or "" for x in ds), default="") or None
        base["nden"] = len(ds)
        out.append(base)
    return out


@router.get("/painel")
async def painel_anuncios_e_denuncias(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    visao: Annotated[str, Query(pattern="^(lojas|anuncios)$")] = "lojas",
    q: str | None = None,
    marketplace: str | None = None,
    grupo: str | None = None,
    situacao: str | None = None,
    loja: str | None = None,
    na_loja: str | None = None,
    na_anatel: str | None = None,
    propria: Annotated[str, Query(pattern="^(0|1|todas)$")] = "0",
    ordem: str = "vendas",
    limite: Annotated[int, Query(ge=1, le=2000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Vinicius, 01/10: as abas Anúncios e Denúncias numa só ("são quase as mesmas
    informações") — por loja ou por anúncio, cada um com o que a loja fez com a nossa
    denúncia e onde ele está no caminho da Anatel. na_loja / na_anatel filtram pelas
    chaves de services/denuncia_painel (LOJA, ANATEL)."""
    A = DenunciaAnuncio
    conds, _nden = _filtro_anuncios(q, marketplace, grupo, situacao, loja, None, propria)
    anuncios = (await session.execute(select(A).where(*conds))).scalars().all()
    itens = await _status_dos_anuncios(session, list(anuncios))
    if na_loja in painel.LOJA:
        itens = [a for a in itens if a["loja_st"]["chave"] == na_loja]
    if na_anatel in painel.ANATEL:
        # 07/10: "na fila" na tela junta a fila e o que ainda espera o print
        quais = ("fila", "falta_print") if na_anatel in ("fila", "falta_print") else (na_anatel,)
        itens = [a for a in itens if a["anatel_st"]["chave"] in quais]
    elif na_anatel in painel.FASE_CHAVE.values():   # 07/10: filtra pela situação na Anatel (respondida, em análise…)
        itens = [a for a in itens if a["anatel_st"].get("fase") == na_anatel]
    lojas = painel.somar_lojas(itens)
    marketplaces = (await session.execute(select(A.marketplace).distinct())).scalars().all()
    grupos = (await session.execute(select(A.grupo).distinct())).scalars().all()
    resp: dict[str, Any] = {
        "falhas_caso": (await _pedidos_de_caso(session))["falhas"],
        "numeros": painel.numeros(itens, lojas),
        "opcoes": {
            "marketplaces": sorted(m for m in marketplaces if m),
            "grupos": sorted(g for g in grupos if g),
            "na_loja": [
                {"chave": k, "rotulo": v[0]} for k, v in painel.LOJA.items() if k != "vazio"
            ],
            "na_anatel": [
                {"chave": k, "rotulo": v[0]} for k, v in painel.ANATEL.items()
                if k not in ("nada", "falta_print", "esperando_recusa", "falta_loja")
            ] + [
                {"chave": painel.FASE_CHAVE[k], "rotulo": v[0]} for k, v in painel.FASE_SEI.items()
            ],
        },
    }
    if visao == "lojas":
        lojas = painel.ordenar_lojas(lojas, ordem)
        return {**resp, "total": len(lojas), "itens": lojas[offset: offset + limite]}
    ordens = {
        "vendas": lambda x: (-(x["vendas"] or 0), x["id"]),
        "recentes": lambda x: (x["visto_primeiro"] or "",),
        "loja": lambda x: ((x["loja"] or "").lower(), -(x["vendas"] or 0)),
    }
    itens.sort(key=ordens.get(ordem, ordens["vendas"]), reverse=(ordem == "recentes"))
    return {**resp, "total": len(itens), "itens": itens[offset: offset + limite]}


def _chave_grupo(d: DenunciaDenuncia) -> tuple:
    # mesma regra do sistema do mini: o mesmo protocolo que cobre vários
    # anúncios é UMA denúncia.
    return (d.canal, d.protocolo) if d.protocolo else ("_id", d.id)


async def _denuncias_agrupadas(session: AsyncSession) -> list[dict]:
    """Todas as denúncias, uma linha por denúncia (mesmo canal + protocolo = uma
    só), com os anúncios — e a loja de cada um — que ela cobre."""
    D, A = DenunciaDenuncia, DenunciaAnuncio
    rows = (
        await session.execute(
            select(D, A.loja, A.titulo, A.situacao, A.shop_id, A.marketplace)
            .outerjoin(A, A.id == D.anuncio_id)
            .order_by(D.data.desc().nulls_last(), D.id.desc())
        )
    ).all()
    grupos: OrderedDict[tuple, dict] = OrderedDict()
    for d, loja, titulo, sit_anuncio, shop_id, mp in rows:
        k = _chave_grupo(d)
        g = grupos.get(k)
        if g is None:
            dd = d.dados or {}
            g = grupos[k] = {
                "id": d.id,
                "ids": [],
                "canal": d.canal,
                "protocolo": d.protocolo,
                "data": d.data,
                "hora": dd.get("hora"),
                "situacao": d.situacao,
                "resultado": d.resultado,
                "resultado_confirmado": dd.get("resultado_confirmado"),
                "prazo": d.prazo,
                "tipo": d.tipo,
                "tentativa": dd.get("tentativa"),
                "motivo": dd.get("motivo"),
                "refazer": dd.get("refazer"),
                "anuncios": [],
            }
        g["ids"].append(d.id)
        g["anuncios"].append(
            {"id": d.anuncio_id, "loja": loja, "titulo": titulo, "situacao": sit_anuncio,
             "shop_id": shop_id, "marketplace": mp}
        )
    return list(grupos.values())


def _resumo_e_filtro(
    todos: list[dict], canal: str | None, situacao: str | None, tipo: str | None, q: str | None,
) -> tuple[dict, list[dict]]:
    resumo: dict[str, dict[str, int]] = {}
    for g in todos:
        r = resumo.setdefault(g["canal"] or "—", {"total": 0})
        r["total"] += 1
        r[g["situacao"] or "—"] = r.get(g["situacao"] or "—", 0) + 1
    filtrados = todos
    if canal:
        filtrados = [g for g in filtrados if g["canal"] == canal]
    if situacao:
        filtrados = [g for g in filtrados if g["situacao"] == situacao]
    if tipo:
        filtrados = [g for g in filtrados if (g["tipo"] or "") == tipo]
    if q and q.strip():
        t = q.strip().lower()
        filtrados = [
            g
            for g in filtrados
            if t in (g["protocolo"] or "").lower()
            or any(
                t in (x["id"] or "").lower() or t in (x["loja"] or "").lower()
                for x in g["anuncios"]
            )
        ]
    return resumo, filtrados


def _opcoes_denuncias(todos: list[dict], resumo: dict) -> dict:
    return {
        "canais": sorted(resumo.keys()),
        "situacoes": sorted({g["situacao"] for g in todos if g["situacao"]}),
    }


@router.get("/denuncias")
async def listar_denuncias(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    canal: str | None = None,
    situacao: str | None = None,
    tipo: str | None = None,
    q: str | None = None,
    loja: str | None = None,
    limite: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> dict:
    todos = await _denuncias_agrupadas(session)
    resumo, filtrados = _resumo_e_filtro(todos, canal, situacao, tipo, q)
    if loja:   # abrir a loja na visão "por loja"
        alvo = None if loja == SEM_LOJA else loja
        filtrados = [g for g in filtrados if any(x["shop_id"] == alvo for x in g["anuncios"])]
    return {
        "total": len(filtrados),
        "itens": filtrados[:limite],
        "resumo": resumo,
        "opcoes": _opcoes_denuncias(todos, resumo),
    }


# resultado de uma denúncia → coluna da visão por loja
_RESOLVEU = ("Anúncio removido", "Anúncio ajustado", "Loja suspensa")


def _desfecho(g: dict) -> str:
    if (g.get("resultado") or "") in _RESOLVEU:
        return "removidas"
    if "improcedente" in f"{g.get('resultado') or ''} {g.get('situacao') or ''}".lower():
        return "recusadas"
    return "aguardando"


@router.get("/denuncias/lojas")
async def denuncias_por_loja(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    canal: str | None = None,
    situacao: str | None = None,
    tipo: str | None = None,
    q: str | None = None,
    limite: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> dict:
    """Vinicius, 01/10: as denúncias somadas por loja — quantas, o resultado,
    por qual canal e a última. Abrir a loja = GET /denuncias?loja=<shop_id>."""
    todos = await _denuncias_agrupadas(session)
    resumo, filtrados = _resumo_e_filtro(todos, canal, situacao, tipo, q)
    lojas: dict[tuple, dict] = {}
    for g in filtrados:
        quando = f"{g.get('data') or ''} {g.get('hora') or ''}".strip()
        for chave_loja in {(x["marketplace"], x["shop_id"]) for x in g["anuncios"]}:
            mp, shop = chave_loja
            lj = lojas.get(chave_loja)
            if lj is None:
                lj = lojas[chave_loja] = {
                    "marketplace": mp, "shop_id": shop, "chave": shop or SEM_LOJA, "loja": None,
                    "denuncias": 0, "removidas": 0, "recusadas": 0, "aguardando": 0,
                    "canais": {}, "_anuncios": set(), "_no_ar": set(), "ultima": "",
                }
            lj["denuncias"] += 1
            lj[_desfecho(g)] += 1
            lj["canais"][g["canal"] or "—"] = lj["canais"].get(g["canal"] or "—", 0) + 1
            for x in g["anuncios"]:
                if (x["marketplace"], x["shop_id"]) != chave_loja:
                    continue
                lj["loja"] = lj["loja"] or x["loja"]
                lj["_anuncios"].add(x["id"])
                if x["situacao"] == "ativo":
                    lj["_no_ar"].add(x["id"])
            lj["ultima"] = max(lj["ultima"], quando)
    itens = []
    for lj in lojas.values():
        lj["anuncios"] = len(lj.pop("_anuncios"))
        lj["anuncios_no_ar"] = len(lj.pop("_no_ar"))
        lj["ultima"] = lj["ultima"] or None
        itens.append(lj)
    itens.sort(key=lambda x: (-x["denuncias"], x["loja"] or ""))
    return {
        "total": len(itens),
        "itens": itens[:limite],
        "resumo": resumo,
        "opcoes": _opcoes_denuncias(todos, resumo),
    }


@router.get("/denuncias/{denuncia_id}")
async def ver_denuncia(
    denuncia_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    D = DenunciaDenuncia
    d = (await session.execute(select(D).where(D.id == denuncia_id))).scalar_one_or_none()
    if d is None:
        raise HTTPException(404, detail={"code": "denuncia_nao_encontrada"})
    if d.protocolo:
        irmas = (
            await session.execute(
                select(D).where(D.canal == d.canal, D.protocolo == d.protocolo).order_by(D.id)
            )
        ).scalars().all()
    else:
        irmas = [d]
    ids = [x.id for x in irmas]
    anuncio_ids = [x.anuncio_id for x in irmas if x.anuncio_id]
    anuncios = (
        await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id.in_(anuncio_ids)))
    ).scalars().all()
    provas = (
        await session.execute(
            select(DenunciaProva)
            .where(DenunciaProva.denuncia_id.in_(ids))
            .order_by(DenunciaProva.id)
        )
    ).scalars().all()
    return {
        "denuncia": d.dados,
        "linhas": [x.dados for x in irmas],
        "anuncios": [
            {
                "id": a.id,
                "loja": a.loja,
                "titulo": a.titulo,
                "situacao": a.situacao,
                "url": (a.dados or {}).get("url"),
            }
            for a in anuncios
        ],
        "provas": [_prova_resumo(p) for p in provas],
    }


# 01/10 (Vinicius: "o caso 2 aparece com jurídico mas não foi enviado"): o status na tela sai do
# que aconteceu — enviado ao advogado = "Com jurídico"; compra entregue = "Produto recebido"; compra
# feita = "Aguardando produto"; sem compra = "Aberto". "Ajuizado" e "Encerrado" (marcados à mão no
# sistema do mini) valem como estão. O status gravado lá vai junto em "status_mini".
# 06/10 (Vinicius: "clicar no status e conseguir trocar"): o escolhido à mão no DaVinci vale por
# cima — o fato que o robô não vê (compra do TikTok, Shopee diz entregue e não chegou, envio sem
# registro).
# 11/11 (Vinicius: "pode tirar esse ajuizado, tem que deixar com jurídico"): o andamento depois
# do advogado mora no painel Jurídico (Ouvidoria); "Ajuizado" (do mini ou marcado à mão) vira
# "Com jurídico".
STATUS_CASO = (
    "Aberto", "Aguardando produto", "Produto recebido", "Com jurídico", "Encerrado",
)
_ANTES_DO_JURIDICO = ("Aberto", "Aguardando produto", "Produto recebido")


def _status_caso(
    status: str | None, enviado_em: Any, compra: dict | None, manual: str | None = None
) -> str:
    if manual:
        return "Com jurídico" if manual == "Ajuizado" else manual
    if status == "Ajuizado":
        return "Com jurídico"
    if status == "Encerrado":
        return status
    if enviado_em:
        return "Com jurídico"
    if compra and (compra.get("entregue_em") or str(compra.get("status") or "").lower().startswith("receb")):
        return "Produto recebido"
    if compra:
        return "Aguardando produto"
    return "Aberto"


def _extra_dict(x: DenunciaCasoExtra | None) -> dict:
    campos = ("compra_data", "compra_loja", "compra_pedido", "compra_previsao", "processo_numero",
              "processo_link", "mov_data", "mov_texto", "mov_status", "atualizado_por",
              "status_manual", "status_manual_por", "status_manual_em", "juridico_data",
              "selo_anatel", *_CAMPOS_ROBO_COMPRA)
    if x is None:
        return dict.fromkeys(campos)
    out = {k: getattr(x, k) for k in campos}
    for k in ("compra_data", "compra_previsao", "mov_data", "status_manual_em", "juridico_data",
              "compra_evento_em", "compra_entregue_em", "compra_lido_em"):
        out[k] = out[k].isoformat() if out[k] else None
    return out


# 16/10 (Vinicius: "ele pega no pedido a ultima localizacao e status"): o que o robô lê do pedido da
# compra de prova — só ele grava (POST /sync/compras/rastreio); a tela só mostra
_CAMPOS_ROBO_COMPRA = ("compra_situacao", "compra_localizacao", "compra_evento_em", "compra_rastreio",
                       "compra_previsao_texto", "compra_entregue_em", "compra_lido_em")


def _enviado_ao_juridico(dados: dict | None, x: DenunciaCasoExtra | None) -> str | None:
    """Quando o caso foi ao advogado: a data do sistema do mini; sem ela, a digitada no DaVinci."""
    return (dados or {}).get("juridico_enviado_em") or (
        x.juridico_data.isoformat() if x is not None and x.juridico_data else None
    )


@router.get("/casos")
async def listar_casos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    return await _casos(session)


async def _casos(session: AsyncSession) -> dict:
    """A lista da aba Casos (também o que o robô usa para saber quem está aguardando produto)."""
    C, A = DenunciaCaso, DenunciaAnuncio
    pedidos = await _pedidos_de_caso(session)
    rows = (
        await session.execute(
            select(C, A.loja, A.titulo, A.marketplace, A.dados, A.vendas, A.shop_id)
            .outerjoin(A, A.id == C.anuncio_id)
            .where(or_(C.status.is_(None), C.status != CASO_EXCLUIDO))
            .order_by(C.id.desc())
        )
    ).all()
    rows = [r for r in rows if r[0].id not in pedidos["excluindo"]]
    # a compra de prova do caso: ligada pelo caso OU pelo anúncio (as de 29/09 vieram só com o
    # anúncio — a tabela mostrava "—" para os casos 004–006); vale a mais recente
    compras_por_caso: dict[int, dict] = {}
    compras_por_anuncio: dict[str, dict] = {}
    for k in (await session.execute(select(DenunciaCompra).order_by(DenunciaCompra.id))).scalars():
        d = {**(k.dados or {}), "status": k.status}
        if k.caso_id is not None:
            compras_por_caso[k.caso_id] = d
        if k.anuncio_id:
            compras_por_anuncio[k.anuncio_id] = d
    extras = {
        x.caso_id: x for x in (await session.execute(select(DenunciaCasoExtra))).scalars()
    }
    # 02/10 (Vinicius: "ver se tá com certificado nosso ou diversos igual tem na aba anúncios"):
    # o grupo de cada anúncio do caso — no caso por loja, quantos de cada
    ids_casos = {i for r in rows for i in _anuncios_do_caso(r[0])}
    grupo_de = dict(
        (await session.execute(select(A.id, A.grupo).where(A.id.in_(ids_casos)))).all()
    ) if ids_casos else {}
    itens = []
    for c, loja, titulo_anuncio, mp, ad, vendas, shop_id in rows:
        grupos = [grupo_de.get(i) for i in _anuncios_do_caso(c)]
        d = c.dados or {}
        ad = ad or {}
        cp = compras_por_caso.get(c.id) or compras_por_anuncio.get(c.anuncio_id or "")
        compra = (
            {k: cp.get(k) for k in ("pedido", "status", "valor_pago", "data", "entregue_em", "comprador")}
            if cp else None
        )
        x = extras.get(c.id)
        enviado = _enviado_ao_juridico(d, x)
        itens.append(
            {
                "id": c.id,
                "codigo": c.codigo,
                "titulo": d.get("titulo"),
                "status": _status_caso(c.status, enviado, compra, x.status_manual if x else None),
                # o que os fatos dizem — a tela mostra quando alguém trocou à mão
                "status_auto": _status_caso(c.status, enviado, compra),
                "status_mini": c.status,
                "anuncio_id": c.anuncio_id,
                "loja": loja,
                "titulo_anuncio": titulo_anuncio,
                "marketplace": mp,
                "aberto_em": d.get("aberto_em"),
                "juridico": d.get("juridico"),
                "juridico_enviado_em": enviado,
                "url": ad.get("url"),
                "hom": ad.get("hom"),
                # 02/10: o preço que a varredura leu no anúncio principal (lista de compra)
                "preco": ad.get("preco"),
                "preco_em": ad.get("preco_em"),
                "vendas": vendas,
                "shop_id": shop_id or _loja_do_caso(c)[1],
                "n_anuncios": len(_anuncios_do_caso(c)),
                "por_loja": bool(_loja_do_caso(c)[1]),
                # 13/10: o anúncio escolhido na Lista de compra enquanto o mini não troca
                "trocando_para": pedidos["trocando"].get(c.id),
                "grupo": ad.get("grupo"),
                "nosso": grupos.count("GRUPO 1"),
                "diversos": grupos.count("GRUPO 2"),
                "compra": compra,
                "extra": _extra_dict(x),
            }
        )
    por_status: dict[str, int] = {}
    for i in itens:
        por_status[i["status"] or "—"] = por_status.get(i["status"] or "—", 0) + 1
    return {"total": len(itens), "itens": itens, "por_status": por_status,
            "falhas_caso": pedidos["falhas"]}


@router.post("/casos/criar")
async def criar_casos(
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Aba Anúncios e denúncias: "criar" (uma loja) ou "enviar para caso" (as marcadas). Um caso
    por loja com todos os anúncios dela (concorrentes, menos os descartados pelo robô) — o mais
    vendido no ar é o principal. Loja que já tem caso (ou pedido em andamento) fica de fora.
    Corpo: {lojas: [{marketplace, shop_id}]}."""
    lojas = corpo.get("lojas")
    if not isinstance(lojas, list) or not lojas or len(lojas) > 200:
        raise HTTPException(422, detail={"code": "denuncia_lojas_invalidas"})
    pedidos = await _pedidos_de_caso(session)
    casos_de = _cobertura(await _casos_ativos(session, pedidos))
    A = DenunciaAnuncio  # noqa: N806 — mesmo apelido das outras consultas daqui
    criados: list[dict] = []
    pulados: list[dict] = []
    vistos: set[tuple] = set()
    for item in lojas:
        if not isinstance(item, dict):
            raise HTTPException(422, detail={"code": "denuncia_lojas_invalidas"})
        shop = _txt(item.get("shop_id"))
        mp = _txt(item.get("marketplace"))
        if not shop:
            pulados.append({"loja": item.get("loja"), "motivo": "sem o código da loja"})
            continue
        if (mp, shop) in vistos:
            continue
        vistos.add((mp, shop))
        conds = [A.shop_id == shop, A.propria == 0]
        if mp:
            conds.append(A.marketplace == mp)
        anuncios = (await session.execute(select(A).where(*conds))).scalars().all()
        nome = next((a.loja for a in anuncios if a.loja), None) or shop
        if not anuncios:
            pulados.append({"loja": nome, "motivo": "nenhum anúncio de concorrente nesta loja"})
            continue
        if (mp, shop) in pedidos["criando"] or (None, shop) in pedidos["criando"]:
            pulados.append({"loja": nome, "motivo": "o caso já está sendo criado"})
            continue
        ja = {k.codigo for a in anuncios for k in casos_de(a)}
        if ja:
            codigos = ", ".join(sorted(c or "?" for c in ja))
            pulados.append({"loja": nome, "motivo": f"já tem caso ({codigos})"})
            continue
        # 13/10: o descartado pelo robô (itel, Poco… fora do escopo) não entra no caso — no Caso 010
        # o itel A90 (378 vendas) virou o principal no lugar do A17 Pro Max e a compra iria errada.
        validos = [a for a in anuncios if (a.grupo or "") not in GRUPOS_ESCONDIDOS]
        if not validos:
            pulados.append({"loja": nome, "motivo": "só tem anúncios descartados pelo robô"})
            continue
        ordem = sorted(validos, key=lambda a: (a.situacao != "ativo", -(a.vendas or 0), a.id))
        dados = {"shop_id": shop, "marketplace": mp or ordem[0].marketplace, "loja": nome,
                 "anuncio_ids": [a.id for a in ordem]}
        session.add(
            DenunciaRoboComando(tipo="criar_caso", dados=dados, pedido_por=nome_do_usuario(u))
        )
        criados.append({"loja": nome, "shop_id": shop, "anuncios": len(ordem)})
    await session.commit()
    logger.info("denuncia_criar_casos", criados=len(criados), pulados=len(pulados), por=u.email)
    return {"criados": criados, "pulados": pulados}


@router.post("/casos/{caso_id}/excluir")
async def excluir_caso(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict | None, Body()] = None,
) -> dict:
    """Lixeira da aba Casos: pede ao mini para estornar o caso (lá ele vira "Excluído" — nada é
    apagado) e a loja volta a ficar sem caso. A tela já esconde o caso enquanto o mini faz."""
    c = await session.get(DenunciaCaso, caso_id)
    if c is None:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    if c.status == CASO_EXCLUIDO:
        raise HTTPException(409, detail={"code": "denuncia_caso_ja_excluido"})
    if caso_id in (await _pedidos_de_caso(session))["excluindo"]:
        return {"ok": True, "ja_pedido": True}
    motivo = str((corpo or {}).get("motivo") or "").strip()[:500]
    session.add(DenunciaRoboComando(
        tipo="excluir_caso", dados={"caso_id": caso_id, "codigo": c.codigo, "motivo": motivo},
        pedido_por=nome_do_usuario(u),
    ))
    await session.commit()
    logger.info("denuncia_excluir_caso", caso=c.codigo, por=u.email)
    return {"ok": True}


@router.post("/casos/{caso_id}/principal")
async def trocar_principal(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """13/10 (Vinicius, Lista de compra: "selecionar anúncio… dai eu escolho qual produto eu
    quero"): o anúncio escolhido vira o principal do caso — é o que vai na lista de compra e na
    pasta do jurídico. Pede ao mini (lá é a fonte); só antes da compra de prova, para a compra
    não ficar ligada a um anúncio e o caso a outro. Corpo: {anuncio_id}."""
    anuncio_id = _txt(corpo.get("anuncio_id"))
    c = await session.get(DenunciaCaso, caso_id)
    if c is None:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    pedidos = await _pedidos_de_caso(session)
    if c.status == CASO_EXCLUIDO or caso_id in pedidos["excluindo"]:
        raise HTTPException(409, detail={"code": "denuncia_caso_ja_excluido"})
    if not anuncio_id or anuncio_id not in _anuncios_do_caso(c):
        raise HTTPException(422, detail={"code": "denuncia_anuncio_fora_do_caso"})
    if anuncio_id == c.anuncio_id:
        return {"ok": True, "ja_e": True}
    compra = (
        await session.execute(
            select(DenunciaCompra.id).where(or_(
                DenunciaCompra.caso_id == caso_id, DenunciaCompra.anuncio_id == c.anuncio_id,
            )).limit(1)
        )
    ).first()
    extra = await session.get(DenunciaCasoExtra, caso_id)
    if compra is not None or (extra is not None and extra.compra_pedido):
        raise HTTPException(409, detail={"code": "denuncia_caso_ja_tem_compra"})
    session.add(DenunciaRoboComando(
        tipo="trocar_principal",
        dados={"caso_id": caso_id, "codigo": c.codigo, "anuncio_id": anuncio_id,
               "anterior": c.anuncio_id},
        pedido_por=nome_do_usuario(u),
    ))
    await session.commit()
    logger.info("denuncia_trocar_principal", caso=c.codigo, anuncio=anuncio_id, por=u.email)
    return {"ok": True}


@sync_router.get("/compras/aguardando")
async def sync_compras_aguardando(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
) -> dict:
    """16/10: os casos com status "Aguardando produto" (o mesmo da aba Casos) — o passo 1 do robô
    procura o pedido de cada um na conta compradora do perfil 50 (Shopee pela loja do caso, Mercado
    Livre pelo nº do pedido) e devolve em POST /sync/compras/rastreio. Vai junto o que já foi lido."""
    out = []
    for i in (await _casos(session))["itens"]:
        if i["status"] != "Aguardando produto":
            continue
        ex, cp = i["extra"] or {}, i["compra"] or {}
        out.append({
            "id": i["id"], "codigo": i["codigo"], "marketplace": i["marketplace"],
            "shop_id": i["shop_id"], "loja": i["loja"],
            "pedido": ex.get("compra_pedido") or cp.get("pedido"),
            "compra_data": ex.get("compra_data") or cp.get("data"),
            **{k: ex.get(k) for k in ("compra_previsao", *_CAMPOS_ROBO_COMPRA)},
        })
    return {"casos": out}


def _data_robo(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _txt_robo(li: dict, k: str) -> str | None:
    return str(li.get(k) or "").strip()[:1000] or None


def _momento_robo(v: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v)) if v else None
    except ValueError:
        return None
    return d.replace(tzinfo=relatorio_dia.FUSO) if d and d.tzinfo is None else d


@sync_router.post("/compras/rastreio")
async def sync_compras_rastreio(
    session: Annotated[AsyncSession, Depends(get_session)],
    _r: Annotated[DenunciaRemetente, Depends(_remetente)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """16/10: o que o robô leu no pedido de cada caso. Escolhas do Vinicius: a previsão lida
    SOBRESCREVE a digitada; o nº do pedido é corrigido (os casos 008–012 tinham todos o pedido da
    Nova.Era.); entregue → o caso vira "Produto recebido". Corpo: {leituras: [{caso_id, pedido,
    situacao, localizacao, evento_em, rastreio, previsao, previsao_texto, entregue, entregue_em}]}."""
    leituras = corpo.get("leituras")
    if not isinstance(leituras, list) or len(leituras) > 200:
        raise HTTPException(422, detail={"code": "denuncia_leituras_invalidas"})
    agora = datetime.now(UTC)
    feitos, recebidos = [], []
    for li in leituras:
        if not isinstance(li, dict) or not isinstance(li.get("caso_id"), int):
            continue
        c = (
            await session.execute(select(DenunciaCaso).where(DenunciaCaso.id == li["caso_id"]))
        ).scalar_one_or_none()
        if c is None:
            continue
        x = await session.get(DenunciaCasoExtra, c.id)
        if x is None:
            x = DenunciaCasoExtra(caso_id=c.id)
            session.add(x)
        x.compra_situacao = _txt_robo(li, "situacao")
        x.compra_localizacao = _txt_robo(li, "localizacao")
        x.compra_evento_em = _momento_robo(li.get("evento_em"))
        x.compra_rastreio = _txt_robo(li, "rastreio") or x.compra_rastreio
        x.compra_previsao_texto = _txt_robo(li, "previsao_texto")
        x.compra_lido_em = agora
        if _data_robo(li.get("previsao")):
            x.compra_previsao = _data_robo(li.get("previsao"))
        pedido = _txt_robo(li, "pedido")
        if pedido and pedido != x.compra_pedido:
            x.compra_pedido = pedido
        if li.get("entregue"):
            x.compra_entregue_em = _data_robo(li.get("entregue_em")) or agora.astimezone(relatorio_dia.FUSO).date()
            if x.status_manual in (None, "Aguardando produto"):
                x.status_manual = "Produto recebido"
                x.status_manual_por = "robô (pedido entregue)"
                x.status_manual_em = agora
                recebidos.append(c.codigo)
        x.atualizado_por = "robô (pedido da compra)"
        feitos.append(c.codigo)
    await session.commit()
    logger.info("denuncia_compras_rastreio", casos=feitos, recebidos=recebidos)
    return {"atualizados": feitos, "produto_recebido": recebidos}


_CAMPOS_EXTRA_TEXTO = ("compra_loja", "compra_pedido", "processo_numero", "processo_link",
                       "mov_texto", "mov_status")
_CAMPOS_EXTRA_DATA = ("compra_data", "compra_previsao", "mov_data")


@router.put("/casos/{caso_id}/extra")
async def editar_caso_extra(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """Onde comprou / pedido / previsão de entrega e o processo (nº, link do Jusbrasil, última
    movimentação). Só os campos enviados mudam; "" apaga. 13/10: + `selo_anatel` ('sim' | 'nao',
    a pergunta "Selo Anatel aparece nas fotos?" do checklist do jurídico)."""
    c = (
        await session.execute(select(DenunciaCaso).where(DenunciaCaso.id == caso_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    x = await session.get(DenunciaCasoExtra, caso_id)
    if x is None:
        x = DenunciaCasoExtra(caso_id=caso_id)
        session.add(x)
    for k in _CAMPOS_EXTRA_TEXTO:
        if k in corpo:
            v = str(corpo[k] or "").strip()[:2000]
            setattr(x, k, v or None)
    for k in _CAMPOS_EXTRA_DATA:
        if k in corpo:
            v = str(corpo[k] or "").strip()
            try:
                setattr(x, k, datetime.strptime(v[:10], "%Y-%m-%d").date() if v else None)
            except ValueError:
                raise HTTPException(422, detail={"code": "denuncia_data_invalida", "campo": k}) from None
    if "selo_anatel" in corpo:
        v = str(corpo["selo_anatel"] or "").strip().lower().replace("não", "nao")
        if v not in ("", "sim", "nao"):
            raise HTTPException(422, detail={"code": "denuncia_selo_invalido"})
        x.selo_anatel = v or None
    link = x.processo_link or ""
    if link and not link.startswith(("https://", "http://")):
        raise HTTPException(422, detail={"code": "denuncia_link_invalido"})
    x.atualizado_por = nome_do_usuario(u)
    await session.commit()
    return {"ok": True, "extra": _extra_dict(x)}


@router.put("/casos/{caso_id}/status")
async def trocar_status_caso(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """06/10 (Vinicius: "clicar no status e conseguir trocar"): o status escolhido à mão vale por
    cima do automático. Corpo: {status, juridico_data?}; status vazio = volta ao automático.
    "Com jurídico" precisa da data do envio ao advogado (a do mini, a já digitada ou a do corpo).
    Status de antes do jurídico apaga a data digitada aqui (o caso não foi ao advogado)."""
    c = (
        await session.execute(select(DenunciaCaso).where(DenunciaCaso.id == caso_id))
    ).scalar_one_or_none()
    if c is None or c.status == CASO_EXCLUIDO:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    novo = str(corpo.get("status") or "").strip() or None
    if novo is not None and novo not in STATUS_CASO:
        raise HTTPException(422, detail={"code": "denuncia_status_invalido"})
    data_txt = str(corpo.get("juridico_data") or "").strip()
    try:
        data = datetime.strptime(data_txt[:10], "%Y-%m-%d").date() if data_txt else None
    except ValueError:
        raise HTTPException(
            422, detail={"code": "denuncia_data_invalida", "campo": "juridico_data"}
        ) from None
    x = await session.get(DenunciaCasoExtra, caso_id)
    if x is None:
        x = DenunciaCasoExtra(caso_id=caso_id)
        session.add(x)
    if data is not None:
        x.juridico_data = data
    if novo == "Com jurídico" and not _enviado_ao_juridico(c.dados, x):
        raise HTTPException(422, detail={"code": "denuncia_juridico_sem_data"})
    if novo in _ANTES_DO_JURIDICO:
        x.juridico_data = None
    x.status_manual = novo
    x.status_manual_por = nome_do_usuario(u) if novo else None
    x.status_manual_em = datetime.now(UTC) if novo else None
    x.atualizado_por = nome_do_usuario(u)
    await session.commit()
    return {"ok": True, "extra": _extra_dict(x)}


@router.get("/casos/{caso_id}")
async def ver_caso(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    c = (await session.execute(select(DenunciaCaso).where(DenunciaCaso.id == caso_id))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    anuncio = None
    if c.anuncio_id:
        anuncio = (
            await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id == c.anuncio_id))
        ).scalar_one_or_none()
    compras = (
        await session.execute(
            select(DenunciaCompra)
            .where(or_(DenunciaCompra.caso_id == caso_id, DenunciaCompra.anuncio_id == c.anuncio_id))
            .order_by(DenunciaCompra.id)
        )
    ).scalars().all()
    provas = (
        await session.execute(
            select(DenunciaProva)
            .where(or_(DenunciaProva.caso_id == caso_id, DenunciaProva.anuncio_id == c.anuncio_id))
            .order_by(DenunciaProva.id.desc())
        )
    ).scalars().all()
    grupos = _grupos_provas(list(provas))
    # caso por loja: a lista de anúncios dela e as denúncias de todos
    excluido = (c.dados or {}).get("excluido_anuncio_id")
    ids = _anuncios_do_caso(c) or ([excluido] if excluido else [])
    dens = []
    if ids:
        dens = (
            await session.execute(
                select(DenunciaDenuncia)
                .where(DenunciaDenuncia.anuncio_id.in_(ids))
                .order_by(DenunciaDenuncia.data.desc(), DenunciaDenuncia.id.desc())
            )
        ).scalars().all()
    do_caso = []
    if len(ids) > 1:
        por_id = {
            a.id: a for a in (
                await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id.in_(ids)))
            ).scalars()
        }
        do_caso = [
            {"id": i, "titulo": por_id[i].titulo, "situacao": por_id[i].situacao,
             "vendas": por_id[i].vendas, "grupo": por_id[i].grupo,
             "url": (por_id[i].dados or {}).get("url"),
             "preco": (por_id[i].dados or {}).get("preco"),
             "hom": (por_id[i].dados or {}).get("hom")}
            for i in ids if i in por_id
        ]
    extra = await session.get(DenunciaCasoExtra, caso_id)
    # o envio ao advogado digitado no DaVinci (06/10) aparece na ficha como se viesse do mini
    caso = {**(c.dados or {}), "juridico_enviado_em": _enviado_ao_juridico(c.dados, extra)}
    compra = {**(compras[-1].dados or {}), "status": compras[-1].status} if compras else None
    return {
        "caso": caso,
        "anuncios_do_caso": do_caso,
        "anuncio": anuncio.dados if anuncio else None,
        "compras": [x.dados for x in compras],
        "provas": [_prova_resumo(p, grupos[p.id]) for p in provas],
        "denuncias": [d.dados for d in dens],
        "anexos": await _anexos_do_caso(session, caso_id),
        "extra": _extra_dict(extra),
        "status_tela": _status_caso(
            c.status, caso["juridico_enviado_em"], compra,
            extra.status_manual if extra else None,
        ),
        "status_auto": _status_caso(c.status, caso["juridico_enviado_em"], compra),
        "tipos_anexo": [{"chave": k, "nome": v[1]} for k, v in TIPOS_ANEXO.items()],
        # 13/10: a última pasta do jurídico (montar / baixar / enviar)
        "pasta": _pasta_resumo(await _ultima_pasta(session, caso_id)),
    }


async def _anexos_do_caso(session: AsyncSession, caso_id: int) -> list[dict]:
    rows = (
        await session.execute(
            select(DenunciaAnexo)
            .where(DenunciaAnexo.caso_id == caso_id)
            .order_by(DenunciaAnexo.id.desc())
        )
    ).scalars().all()
    return [_anexo_resumo(x) for x in rows]


@router.post("/casos/{caso_id}/anexos")
async def anexar_ao_caso(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    tipo: Annotated[str, Form()],
    obs: Annotated[str, Form()] = "",
    link: Annotated[str, Form()] = "",
    arquivo: Annotated[UploadFile | None, File()] = None,
) -> dict:
    """Vinicius, 01/10: "chegou o produto, onde eu vou colocar as provas?" — anexa aqui; o mini
    busca e entrega ao sistema de lá (que guarda e sobe pro MEGA). Vídeo só como link do MEGA."""
    c = (
        await session.execute(select(DenunciaCaso).where(DenunciaCaso.id == caso_id))
    ).scalar_one_or_none()
    if c is None or not c.anuncio_id:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    if tipo not in TIPOS_ANEXO:
        raise HTTPException(422, detail={"code": "denuncia_anexo_tipo_invalido"})
    link = (link or "").strip()
    if tipo == "video":
        if not re.match(r"^https://mega\.nz/\S+#\S+$", link):
            raise HTTPException(422, detail={"code": "denuncia_anexo_video_so_link_mega"})
        arquivo = None
    elif arquivo is None or not arquivo.filename:
        raise HTTPException(422, detail={"code": "denuncia_anexo_sem_arquivo"})
    x = DenunciaAnexo(
        caso_id=caso_id, anuncio_id=c.anuncio_id, tipo=tipo, link=link or None,
        obs=(obs or "").strip()[:1000] or None, enviado_por=nome_do_usuario(u),
        nome=(arquivo.filename if arquivo else None),
    )
    session.add(x)
    await session.flush()
    if arquivo is not None:
        ext = os.path.splitext(arquivo.filename or "")[1].lower()
        if not _EXT_OK.match(ext):
            ext = ".bin"
        destino = _pasta_anexos() / f"{x.id}{ext}"
        h, total = hashlib.sha256(), 0
        try:
            with open(destino, "wb") as f:
                while chunk := await arquivo.read(1024 * 1024):
                    total += len(chunk)
                    if total > TETO_ANEXO_BYTES:
                        raise HTTPException(413, detail={"code": "denuncia_anexo_grande_demais"})
                    h.update(chunk)
                    f.write(chunk)
        except HTTPException:
            destino.unlink(missing_ok=True)
            raise
        x.arquivo_local, x.tamanho, x.sha256 = f"{PASTA_ANEXOS}/{x.id}{ext}", total, h.hexdigest()
    await session.commit()
    return {"ok": True, "anexos": await _anexos_do_caso(session, caso_id)}


# ── pasta do jurídico (13/10/2026) ───────────────────────────────────────────────────────────────
# Vinicius: o passo 9 do robô (Jurídico) virou botão na ficha do caso — "eu acionar esses botão
# dentro dos casos e enviar quando eu quiser". "Montar pasta jurídico" confere o checklist aqui e
# pede ao mini (comando `juridico_montar`); o mini monta o dossiê + anexos + vídeo, sobe o zip e
# conta como foi (sync acima). "Enviar ao jurídico" pede o e-mail pelo Tuta do mini (comando
# `juridico_enviar`) para o destinatário escolhido na tela: o advogado (info.para da pasta) ou
# outro e-mail = teste, que não muda o caso.
# O checklist "Pronto para enviar ao advogado?" (o mesmo da tela, DenunciaCasos.vue): nome → tipos
# de prova que valem. Comprovante das denúncias também vale qualquer denúncia do anúncio.
CHECKLIST_JURIDICO: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Tela do anúncio (print)", ("Captura no ato", "Print", "PDF do anúncio")),
    ("Tela do pedido (compra de prova)", ("Tela do pedido",)),
    ("Vídeo da embalagem sendo aberta", ("Vídeo",)),
    ("Fotos do produto (com o selo Anatel)", ("Foto",)),
    ("NF-e da compra (PDF)", ("NF-e",)),
    ("Comprovantes das denúncias", ("Captura no ato", "Registro da denúncia", "Protocolo")),
)
SELO_RESPONDIDO = "Selo Anatel respondido"
# pedido que o mini não pegou em COMANDO_VALE (ele só vê comando de até 1 h) não vai mais rodar; e a
# montagem/envio que começou e não terminou nesse tempo também não (o mini parou no meio)
PASTA_CADUCOU = "o robô do mini não pegou o pedido em 1 h (mini desligado?) — monte de novo"
PASTA_PAROU = "o robô do mini começou a montar e não terminou em 1 h — monte de novo"
ENVIO_CADUCOU = "o robô do mini não pegou o envio em 1 h — envie de novo"
ENVIO_PAROU = ("o robô do mini começou a enviar e não respondeu em 1 h — confira a caixa de saída "
               "do Tuta antes de enviar de novo")
_RE_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


async def _ultima_pasta(session: AsyncSession, caso_id: int) -> DenunciaJuridicoPasta | None:
    return (
        await session.execute(
            select(DenunciaJuridicoPasta)
            .where(DenunciaJuridicoPasta.caso_id == caso_id)
            .order_by(DenunciaJuridicoPasta.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _estado_pasta(
    p: DenunciaJuridicoPasta, agora: datetime
) -> tuple[str, str | None, str | None, str | None]:
    """(status, resultado, envio_status, envio_resultado) valendo agora: o pedido que caducou vira
    'erro' (só na resposta — o mini que responder depois ainda grava o que fez)."""
    status, resultado = p.status, p.resultado
    if status in ("pedida", "montando") and agora - p.pedido_em > COMANDO_VALE:
        status, resultado = "erro", PASTA_CADUCOU if status == "pedida" else PASTA_PAROU
    envio, envio_resultado = p.envio_status, p.envio_resultado
    pedido_envio = p.envio_pedido_em
    if envio in ("pedido", "enviando") and pedido_envio and agora - pedido_envio > COMANDO_VALE:
        envio, envio_resultado = "erro", ENVIO_CADUCOU if envio == "pedido" else ENVIO_PAROU
    return status, resultado, envio, envio_resultado


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _pasta_resumo(p: DenunciaJuridicoPasta | None) -> dict | None:
    if p is None:
        return None
    status, resultado, envio, envio_resultado = _estado_pasta(p, datetime.now(UTC))
    return {
        "id": p.id, "status": status, "resultado": resultado, "info": p.info or {},
        "tamanho": p.tamanho, "tem_arquivo": bool(p.arquivo_local),
        "pedido_por": p.pedido_por, "pedido_em": _iso(p.pedido_em), "pronta_em": _iso(p.pronta_em),
        "envio_status": envio, "envio_pedido_por": p.envio_pedido_por,
        "envio_pedido_em": _iso(p.envio_pedido_em), "envio_em": _iso(p.envio_em),
        "envio_resultado": envio_resultado, "envio_info": p.envio_info,
    }


def _barrar_pasta_ocupada(p: DenunciaJuridicoPasta | None) -> None:
    """409 enquanto a última pasta do caso está sendo montada/enviada ou já foi ao advogado
    (o envio de teste não prende nada)."""
    if p is None:
        return
    status, _r, envio, _er = _estado_pasta(p, datetime.now(UTC))
    if status in ("pedida", "montando"):
        raise HTTPException(409, detail={"code": "denuncia_pasta_em_andamento"})
    if envio in ("pedido", "enviando"):
        raise HTTPException(409, detail={"code": "denuncia_envio_em_andamento"})
    if envio == "enviado":
        raise HTTPException(409, detail={"code": "denuncia_juridico_ja_enviado"})


async def _faltam_para_o_juridico(
    session: AsyncSession, c: DenunciaCaso, x: DenunciaCasoExtra | None
) -> list[str]:
    """O checklist com a cópia daqui: as provas do caso e do anúncio principal e as denúncias dos
    anúncios do caso (os mesmos que a ficha mostra)."""
    conds = [DenunciaProva.caso_id == c.id]
    if c.anuncio_id:
        conds.append(DenunciaProva.anuncio_id == c.anuncio_id)
    tipos = set(
        (await session.execute(select(DenunciaProva.tipo).where(or_(*conds)).distinct())).scalars()
    )
    excluido = (c.dados or {}).get("excluido_anuncio_id")
    ids = _anuncios_do_caso(c) or ([excluido] if excluido else [])
    tem_denuncia = bool(ids) and bool(
        (await session.execute(
            select(func.count()).select_from(DenunciaDenuncia)
            .where(DenunciaDenuncia.anuncio_id.in_(ids))
        )).scalar()
    )
    faltam = []
    for nome, aceitos in CHECKLIST_JURIDICO:
        if tipos & set(aceitos) or (nome == "Comprovantes das denúncias" and tem_denuncia):
            continue
        faltam.append(nome)
    if not (x is not None and x.selo_anatel):
        faltam.append(SELO_RESPONDIDO)
    return faltam


async def _caso_para_pasta(session: AsyncSession, caso_id: int) -> DenunciaCaso:
    c = await session.get(DenunciaCaso, caso_id)
    if c is None or c.status == CASO_EXCLUIDO:
        raise HTTPException(404, detail={"code": "denuncia_caso_nao_encontrado"})
    return c


def _dados_do_comando(c: DenunciaCaso, p: DenunciaJuridicoPasta) -> dict:
    return {"pasta_id": p.id, "caso_id": c.id, "codigo": c.codigo or f"CASO-{c.id:03d}",
            "anuncio_id": c.anuncio_id}


@router.post("/casos/{caso_id}/pasta")
async def montar_pasta_juridico(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
) -> dict:
    """"Montar pasta jurídico": o checklist completo (422 com o que falta) e nada em andamento
    (409) → pede ao mini. "Montar de novo" é o mesmo botão: cria outra pasta."""
    c = await _caso_para_pasta(session, caso_id)
    _barrar_pasta_ocupada(await _ultima_pasta(session, caso_id))
    x = await session.get(DenunciaCasoExtra, caso_id)
    faltam = await _faltam_para_o_juridico(session, c, x)
    if faltam:
        raise HTTPException(422, detail={"code": "denuncia_juridico_incompleto", "faltam": faltam})
    p = DenunciaJuridicoPasta(
        caso_id=caso_id, pedido_por=nome_do_usuario(u), pedido_em=datetime.now(UTC),
        status="pedida", info={},
    )
    session.add(p)
    await session.flush()
    session.add(DenunciaRoboComando(
        tipo="juridico_montar",
        dados={**_dados_do_comando(c, p), "selo_anatel": x.selo_anatel if x else None},
        pedido_por=nome_do_usuario(u),
    ))
    await session.commit()
    logger.info("denuncia_pasta_juridico_pedida", caso=c.codigo, pasta=p.id, por=u.email)
    return {"ok": True, "pasta": _pasta_resumo(p)}


@router.get("/casos/{caso_id}/pasta/arquivo")
async def baixar_pasta_juridico(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> FileResponse:
    p = await _ultima_pasta(session, caso_id)
    if p is None or not p.arquivo_local:
        raise HTTPException(404, detail={"code": "denuncia_pasta_sem_arquivo"})
    caminho = Path(get_settings().uploads_dir) / p.arquivo_local
    if not caminho.is_file():
        raise HTTPException(404, detail={"code": "denuncia_pasta_sem_arquivo"})
    nome = os.path.basename(str((p.info or {}).get("nome_zip") or ""))
    return FileResponse(caminho, media_type="application/zip",
                        filename=nome or f"Caso_{caso_id}_juridico.zip")


@router.post("/casos/{caso_id}/enviar")
async def enviar_pasta_juridico(
    caso_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
    corpo: Annotated[dict, Body()],
) -> dict:
    """"Enviar ao jurídico": a pasta pronta vai por e-mail pelo Tuta do mini. Corpo: {para, cc?}.
    `para` diferente do advogado da pasta (info.para.email) = teste: a pessoa manda pra ela mesma
    antes, e o caso não muda."""
    c = await _caso_para_pasta(session, caso_id)
    para = str(corpo.get("para") or "").strip()
    cc = str(corpo.get("cc") or "").strip() or None
    if not _RE_EMAIL.match(para) or (
        cc and not all(_RE_EMAIL.match(e.strip()) for e in re.split(r"[,;]", cc) if e.strip())
    ):
        raise HTTPException(422, detail={"code": "denuncia_email_invalido"})
    p = await _ultima_pasta(session, caso_id)
    status, _r, envio, _er = _estado_pasta(p, datetime.now(UTC)) if p else (None, None, None, None)
    if p is None or status != "pronta" or not p.arquivo_local:
        raise HTTPException(409, detail={"code": "denuncia_pasta_nao_pronta"})
    if envio in ("pedido", "enviando"):
        raise HTTPException(409, detail={"code": "denuncia_envio_em_andamento"})
    if envio == "enviado":
        raise HTTPException(409, detail={"code": "denuncia_juridico_ja_enviado"})
    advogado = (p.info or {}).get("para")
    email_adv = str((advogado.get("email") if isinstance(advogado, dict) else None) or "")
    teste = para.lower() != email_adv.strip().lower()
    p.envio_status, p.envio_resultado, p.envio_em = "pedido", None, None
    p.envio_pedido_por, p.envio_pedido_em = nome_do_usuario(u), datetime.now(UTC)
    p.envio_info = {"para": para, "cc": cc, "teste": teste}
    session.add(DenunciaRoboComando(
        tipo="juridico_enviar",
        dados={**_dados_do_comando(c, p), "para": para, "cc": cc, "teste": teste},
        pedido_por=nome_do_usuario(u),
    ))
    await session.commit()
    logger.info("denuncia_pasta_juridico_enviar", caso=c.codigo, pasta=p.id, teste=teste,
                por=u.email)
    return {"ok": True, "pasta": _pasta_resumo(p)}


@router.post("/provas/{prova_id}/preparar")
async def preparar_prova(
    prova_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> dict:
    """Clique em "abrir": o arquivo já está aqui → pronto; senão pede ao
    mini e a tela pergunta de novo a cada 2 s até chegar."""
    p = (
        await session.execute(select(DenunciaProva).where(DenunciaProva.id == prova_id))
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, detail={"code": "denuncia_prova_nao_encontrada"})
    agora = datetime.now(UTC)
    if p.arquivo_local and (Path(get_settings().uploads_dir) / p.arquivo_local).exists():
        return {"pronto": True}
    p.arquivo_local = None
    if p.arquivo_pedido_em is None or agora - p.arquivo_pedido_em > PEDIDO_PROVA_VALE:
        p.arquivo_pedido_em = agora
    pedido = p.arquivo_pedido_em
    await session.commit()
    esperando = int((agora - pedido).total_seconds())
    return {"pronto": False, "pedido_em": pedido, "esperando_s": esperando}


@router.get("/provas/{prova_id}/arquivo")
async def baixar_prova(
    prova_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    baixar: bool = False,
) -> FileResponse:
    p = (
        await session.execute(select(DenunciaProva).where(DenunciaProva.id == prova_id))
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, detail={"code": "denuncia_prova_nao_encontrada"})
    if not p.arquivo_local:
        raise HTTPException(404, detail={"code": "denuncia_prova_sem_arquivo"})
    caminho = Path(get_settings().uploads_dir) / p.arquivo_local
    if not caminho.exists():
        raise HTTPException(404, detail={"code": "denuncia_prova_sumiu_do_disco"})
    # aberta agora: fica por último na fila do teto (_caber_no_teto)
    os.utime(caminho)
    resumo_p = _prova_resumo(p)
    mime = resumo_p["mime"] or "application/octet-stream"
    headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    # Página salva do marketplace (html/svg/xml) rodaria o script dela na
    # origem do DaVinci, com o cookie de quem abriu: sempre baixa, e com CSP
    # sandbox por garantia. Imagem, PDF e vídeo abrem na aba.
    ativo = not mime.startswith(("image/", "video/", "audio/")) and mime != "application/pdf"
    if ativo or mime == "image/svg+xml":
        baixar = True
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(
        caminho,
        media_type=mime,
        filename=resumo_p["nome"],
        content_disposition_type="attachment" if baixar else "inline",
        headers=headers,
    )


# 07/10/2026 (Vinicius: "uma forma muito eficaz de não mandar nada errado para a Anatel"): uma pessoa bate o olho no que
# FOI para o SEI. Por anúncio do processo: o print original que virou o anexo "captura do anúncio" (o último print do
# anúncio até a hora da petição, a mesma escolha do robô) e o PDF exato que foi anexado (a prova "Captura enviada à
# Anatel (SEI) — processo X", que fica só no anúncio, sem denuncia_id). Print que hoje consta como inválido (tela de
# captcha, catálogo de outro vendedor — remarcados em 07/10) vem marcado.
_TIPOS_PRINT = ("Captura no ato", "Captura inválida (tela de verificação)", "Captura inválida (não é a página do anúncio)")


def _quando_prova(p: DenunciaProva) -> str:
    return str((p.dados or {}).get("enviado_em") or "").replace("T", " ")[:19]


def _eh_imagem(p: DenunciaProva) -> bool:
    return str(_prova_resumo(p)["mime"] or "").startswith("image/")


@router.get("/anatel/prints")
async def prints_do_processo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    protocolo: str,
) -> dict:
    protocolo = protocolo.strip()
    dens = (
        await session.execute(
            select(DenunciaDenuncia)
            .where(DenunciaDenuncia.canal == "Anatel SEI", DenunciaDenuncia.protocolo == protocolo)
            .order_by(DenunciaDenuncia.anuncio_id)
        )
    ).scalars().all()
    if not dens:
        raise HTTPException(404, detail={"code": "denuncia_processo_nao_encontrado"})
    ids = {d.anuncio_id for d in dens if d.anuncio_id}
    anuncios = {
        a.id: a for a in (await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id.in_(ids)))).scalars()
    }
    provas_por_anuncio: dict[str, list[DenunciaProva]] = defaultdict(list)
    for p in (
        await session.execute(select(DenunciaProva).where(DenunciaProva.anuncio_id.in_(ids)).order_by(DenunciaProva.id))
    ).scalars():
        provas_por_anuncio[p.anuncio_id or ""].append(p)
    itens, data = [], ""
    for d in dens:
        dd = d.dados or {}
        quando = str(dd.get("sei_peticionado_em") or d.data or "").replace("T", " ")[:19]
        data = max(data, quando)
        provas = provas_por_anuncio.get(d.anuncio_id or "", [])
        enviados = [
            p for p in provas
            if str((p.dados or {}).get("obs") or "").startswith("Captura enviada à Anatel") and protocolo in str((p.dados or {}).get("obs"))
        ]
        # 07/10/2026: o conserto por peticionamento intercorrente juntou no MESMO processo uma captura nova (obs
        # "Captura enviada à Anatel (SEI, intercorrente) — processo X") — fica separado do que foi na petição
        consertos = [p for p in enviados if "intercorrente" in str((p.dados or {}).get("obs") or "")]
        enviados = [p for p in enviados if p not in consertos]
        originais = [
            p for p in provas
            if p.tipo in _TIPOS_PRINT and _eh_imagem(p) and p not in enviados
            and not str((p.dados or {}).get("obs") or "").startswith("Captura enviada à Anatel")
            and (not quando or _quando_prova(p) <= quando)
        ]
        original = max(originais, key=lambda p: (_quando_prova(p), p.id)) if originais else None
        enviado = max(enviados, key=lambda p: p.id) if enviados else None
        conserto = max(consertos, key=lambda p: p.id) if consertos else None
        print_novo = None
        if conserto:
            novos = [
                p for p in provas
                if p.tipo == "Captura no ato" and _eh_imagem(p) and p not in consertos
                and not str((p.dados or {}).get("obs") or "").startswith("Captura enviada à Anatel")
                and quando < _quando_prova(p) <= _quando_prova(conserto)
            ]
            print_novo = max(novos, key=lambda p: (_quando_prova(p), p.id)) if novos else None
        a = anuncios.get(d.anuncio_id or "")
        itens.append({
            "anuncio_id": d.anuncio_id,
            "titulo": a.titulo if a else None,
            "loja": a.loja if a else None,
            "marketplace": a.marketplace if a else None,
            "print": _prova_resumo(original) if original else None,
            "invalido": original.tipo if original and original.tipo != "Captura no ato" else None,
            "pdf": _prova_resumo(enviado) if enviado else None,
            "conserto": {
                "pdf": _prova_resumo(conserto),
                "print": _prova_resumo(print_novo) if print_novo else None,
                "em": _quando_prova(conserto) or None,
            } if conserto else None,
        })
    return {"protocolo": protocolo, "data": data or None, "itens": itens}


# 07/10/2026 (Vinicius: "pode fazer a lista das respostas da Anatel no DaVinci"; "vamos conseguir ver no painel qual
# teve resposta da Anatel e qual o texto?"): duas respostas de 29/09 ("URL inexistente na Shopee") ficaram 8 dias sem
# ninguém ver — só o sistema do mini sabia. O passo 1 grava em cada denúncia da Anatel (Consumidor e SEI) a situação
# (status_anatel), a data (status_anatel_em) e o texto da Anatel (resposta_anatel); a cópia chega aqui em `dados`.
_ANATEL_PEDE_ACAO = ("Respondida — analisar", "Exigência")
# o que fizemos depois: o robô anota na obs da denúncia ("… reaberta no Anatel Consumidor …", "… juntada por intercorrente …")
_RE_NOSSA_ACAO = re.compile(r"[^·]*(?:reabert|intercorrente|juntad|respondemos)[^·]*", re.I)


def _anatel_sim(v: Any) -> bool:
    try:
        return int(v or 0) == 1
    except (TypeError, ValueError):
        return False


@router.get("/anatel/respostas")
async def respostas_da_anatel(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    todas: bool = False,
    q: str | None = None,
) -> dict:
    """Uma linha por protocolo (Anatel Consumidor) ou processo (SEI) em que a Anatel respondeu: situação, data, área,
    o texto dela, os anúncios (e se seguem no ar) e o que fizemos depois. Padrão: só o que pede ação (respondida ou
    exigência); `todas=1` traz também as que já tratamos (reabertas, com o texto da resposta antiga). `q` (protocolo,
    anúncio, loja ou shop_id — o clique na coluna Anatel do painel) busca entre todas."""
    busca = (q or "").strip().lower()
    todas = todas or bool(busca)
    D = DenunciaDenuncia
    rows = (
        await session.execute(select(D).where(D.canal.in_(("Anatel", "Anatel SEI"))).order_by(D.id))
    ).scalars().all()
    sei_do_anuncio: dict[str, str] = {}
    for d in rows:
        if d.canal == "Anatel SEI" and d.anuncio_id and d.protocolo:
            sei_do_anuncio[d.anuncio_id] = d.protocolo
    grupos: dict[tuple, dict] = {}
    for d in rows:
        dd = d.dados or {}
        if _anatel_sim(dd.get("teste")) or not d.protocolo:
            continue
        st = str(dd.get("status_anatel") or "")
        texto = str(dd.get("resposta_anatel") or "").strip()
        if st not in _ANATEL_PEDE_ACAO and not (todas and texto):
            continue
        g = grupos.setdefault((d.canal, d.protocolo), {
            "canal": "Anatel Consumidor" if d.canal == "Anatel" else "Anatel SEI",
            "protocolo": d.protocolo, "situacao": st, "pede_acao": False, "area": "", "respondida_em": "",
            "lido_em": "", "prazo_oficial": "", "texto": "", "acoes": [], "_anuncios": [], "_sei": set(),
            "denuncia_id": d.id,
        })
        quando = str(dd.get("status_anatel_em") or "")
        if quando >= g["respondida_em"]:
            g.update(situacao=st or g["situacao"], respondida_em=quando,
                     area=str(dd.get("status_anatel_area") or "") or g["area"])
        g["pede_acao"] = g["pede_acao"] or st in _ANATEL_PEDE_ACAO
        if len(texto) > len(g["texto"]):
            g["texto"] = texto
        g["lido_em"] = max(g["lido_em"], str(dd.get("anatel_lido_em") or ""))
        g["prazo_oficial"] = g["prazo_oficial"] or str(dd.get("prazo_oficial") or "")
        for m in _RE_NOSSA_ACAO.finditer(str(dd.get("obs") or "")):
            a = m.group(0).strip(" ·;")
            if a and a not in g["acoes"]:
                g["acoes"].append(a)
        if d.anuncio_id and d.anuncio_id not in g["_anuncios"]:
            g["_anuncios"].append(d.anuncio_id)
            if d.canal == "Anatel" and d.anuncio_id in sei_do_anuncio:
                g["_sei"].add(sei_do_anuncio[d.anuncio_id])
    if busca:
        ids_busca = {aid for g in grupos.values() for aid in g["_anuncios"]}
        lojas_de = {
            a.id: f"{a.loja or ''} {a.shop_id or ''}".lower()
            for a in (await session.execute(
                select(DenunciaAnuncio).where(DenunciaAnuncio.id.in_(ids_busca)))).scalars()
        } if ids_busca else {}
        grupos = {
            k: g for k, g in grupos.items()
            if busca in g["protocolo"].lower()
            or any(busca == aid.lower() or busca in lojas_de.get(aid, "") for aid in g["_anuncios"])
        }
    ids = {aid for g in grupos.values() for aid in g["_anuncios"]}
    anuncios = {
        a.id: a for a in (await session.execute(select(DenunciaAnuncio).where(DenunciaAnuncio.id.in_(ids)))).scalars()
    } if ids else {}
    hoje = date.today()
    itens = []
    for g in grupos.values():
        g["anuncios"] = [
            {
                "id": aid,
                "titulo": anuncios[aid].titulo if aid in anuncios else None,
                "loja": anuncios[aid].loja if aid in anuncios else None,
                "marketplace": anuncios[aid].marketplace if aid in anuncios else None,
                "situacao": anuncios[aid].situacao if aid in anuncios else None,
                "verificado_em": ((anuncios[aid].dados or {}).get("verificado_em") or None) if aid in anuncios else None,
            }
            for aid in g.pop("_anuncios")
        ]
        g["processo_sei"] = sorted(g.pop("_sei"))
        try:
            g["dias"] = (hoje - date.fromisoformat(g["respondida_em"][:10])).days
        except ValueError:
            g["dias"] = None
        for k in ("respondida_em", "lido_em", "prazo_oficial"):
            g[k] = g[k] or None
        itens.append(g)
    # o que pede ação primeiro; dentro de cada parte, a resposta mais nova primeiro
    itens.sort(key=lambda g: g["respondida_em"] or "", reverse=True)
    itens.sort(key=lambda g: not g["pede_acao"])
    resumo = {s: sum(1 for g in itens if g["situacao"] == s) for s in sorted({g["situacao"] for g in itens})}
    return {"total": len(itens), "pede_acao": sum(1 for g in itens if g["pede_acao"]), "resumo": resumo, "itens": itens}
