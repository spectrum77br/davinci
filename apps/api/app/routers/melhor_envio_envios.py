"""Pedidos › Envios Melhor Envio (13/12/2026): a etiqueta do envio próprio pela API do Melhor Envio.

Pedido do Eduardo (13/12/2026): "vai ficar essa função dentro de pedidos, uma sub aba de envios
melhor envio, sempre em sedex correios, valor declarado de 1000, peso 0,500, 15 por 15 por 15 ...
quando aparecer envio próprio no pedido, abre a aba para preencher as informações de envio próprio
para pegar a etiqueta". O caminho e as etapas estão em `services/melhor_envio_fluxo.py`.

  GET    /api/pedidos-venda/melhor-envio?dias=&filtro=a_fazer|todos
         a lista da subaba: os pedidos de envio próprio (o mesmo "Envio próprio" da coluna Envio,
         `pedido_logistica._envios`) dos últimos `dias`, com o envio do Melhor Envio de cada um.
  GET    /api/pedidos-venda/melhor-envio/remetente          o remetente padrão
  PUT    /api/pedidos-venda/melhor-envio/remetente          grava o remetente padrão (Editar)
  GET    /api/pedidos-venda/melhor-envio/{numero}           o formulário (já preenchido)
  PUT    /api/pedidos-venda/melhor-envio/{numero}           grava o formulário (Editar)
  POST   …/{numero}/cotar | autorizar | carrinho | gerar | imprimir | rastreio   (Editar)
  POST   …/{numero}/comprar   {"valor": "23.45"}   (a caixinha "comprar"; GASTA o saldo)
  POST   …/{numero}/cancelar  {"motivo": "…"}      (Excluir)

Quem pode (cadastro de grupos, Cadastros › Usuários grupos): o administrador que abre o Pedidos
inteiro (`erp_acesso.liberado`), sempre; quem lê os pedidos de consulta (`erp_acesso.ve_pedidos`)
com a linha "Pedidos — Envios Melhor Envio" (`melhor_envio`): Ver = a subaba; Editar = as etapas;
Excluir = cancelar; e a linha "… comprar a etiqueta" (`melhor_envio_comprar`) Editar = comprar.
Quem não é administrador só mexe nos pedidos da cerca dele (tags e lojas da equipe). Autorizar
acima do frete projetado (ou sem projetado) é só do administrador.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import (
    BlingOrder,
    MelhorEnvioEnvio,
    MelhorEnvioRemetente,
    NfImpressao,
    SituacaoBling,
    StoreInfo,
    User,
)
from app.routers import pedido_logistica
from app.services import envio_modo, erp_acesso, pedidos_consulta
from app.services import melhor_envio as me
from app.services import melhor_envio_fluxo as fx

logger = structlog.get_logger()

router = APIRouter(prefix="/api/pedidos-venda/melhor-envio", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]
RECURSO = "melhor_envio"
RECURSO_COMPRAR = "melhor_envio_comprar"
MAX_LISTA = 500


# ─── Quem pode ───────────────────────────────────────────────────────────────────────────────────
def _caixinha(user: User, recurso: str, acao: str) -> bool:
    return ((user.permissions or {}).get(recurso) or {}).get(acao) is True


def _inteiro(user: User) -> bool:
    """O administrador que abre o Pedidos inteiro (o mesmo portão do ERP)."""
    return erp_acesso.liberado(user)


def pode(user: User) -> dict[str, bool]:
    """O que a pessoa pode na subaba (a tela usa para mostrar os botões; as rotas conferem)."""
    if _inteiro(user):
        return {
            "ver": True,
            "editar": True,
            "excluir": True,
            "comprar": True,
            "autorizar_acima": True,
        }
    ver = erp_acesso.ve_pedidos(user) and (
        _caixinha(user, RECURSO, "view")
        or _caixinha(user, RECURSO, "edit")
        or _caixinha(user, RECURSO, "delete")
    )
    if not ver:
        return {
            "ver": False,
            "editar": False,
            "excluir": False,
            "comprar": False,
            "autorizar_acima": False,
        }
    excluir = _caixinha(user, RECURSO, "delete")
    editar = excluir or _caixinha(user, RECURSO, "edit")
    return {
        "ver": True,
        "editar": editar,
        "excluir": excluir,
        "comprar": _caixinha(user, RECURSO_COMPRAR, "edit")
        or _caixinha(user, RECURSO_COMPRAR, "delete"),
        "autorizar_acima": False,
    }


async def quem_ve(user: Annotated[User, Depends(require_active_user)]) -> User:
    if not pode(user)["ver"]:
        raise HTTPException(403, detail={"code": "melhor_envio_sem_acesso"})
    return user


Quem = Annotated[User, Depends(quem_ve)]


def _exigir(user: User, chave: str) -> None:
    if not pode(user)[chave]:
        raise HTTPException(
            403,
            detail={
                "code": "melhor_envio_sem_acesso",
                "message": {
                    "editar": "Sem a permissão Editar de Envios Melhor Envio.",
                    "excluir": "Sem a permissão Excluir de Envios Melhor Envio.",
                    "comprar": "Sem a permissão de comprar a etiqueta do Melhor Envio.",
                }.get(chave, "Sem permissão."),
            },
        )


async def _na_cerca(session: AsyncSession, user: User, numero: str) -> None:
    if _inteiro(user):
        return
    if numero not in await pedidos_consulta.numeros_na_cerca(session, user, [numero]):
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})


def _nome(user: User) -> str:
    return (user.name or user.email or "").strip()[:80] or "—"


# ─── Saídas ──────────────────────────────────────────────────────────────────────────────────────
def _num(valor: Any) -> str | None:
    return None if valor is None else str(fx.reais(Decimal(str(valor))))


def _quando(valor: Any) -> str | None:
    return valor.isoformat() if valor is not None else None


def envio_out(e: MelhorEnvioEnvio | None) -> dict[str, Any] | None:
    if e is None:
        return None
    return {
        "id": str(e.id),
        "status": e.status,
        "status_nome": fx.NOMES.get(e.status, e.status),
        "ambiente": e.ambiente,
        "servico_id": e.servico_id,
        "servico_nome": e.servico_nome or fx.SERVICOS.get(e.servico_id),
        "altura": e.altura,
        "largura": e.largura,
        "comprimento": e.comprimento,
        "peso": str(Decimal(e.peso).quantize(Decimal("0.001"))),
        "valor_declarado": _num(e.valor_declarado),
        "destinatario": dict(e.destinatario or {}),
        "remetente": dict(e.remetente or {}),
        "produtos": list(e.produtos or []),
        "nf_chave": e.nf_chave,
        "frete_cotado": _num(e.frete_cotado),
        "prazo_dias": e.prazo_dias,
        "frete_projetado": _num(e.frete_projetado),
        "cotado_em": _quando(e.cotado_em),
        "autorizado_em": _quando(e.autorizado_em),
        "autorizado_por": e.autorizado_por,
        "autorizacao_motivo": e.autorizacao_motivo,
        "autorizacao_texto": fx.MOTIVOS.get(e.autorizacao_motivo or ""),
        "me_id": e.me_id,
        "me_protocolo": e.me_protocolo,
        "me_preco": _num(e.me_preco),
        "carrinho_em": _quando(e.carrinho_em),
        "comprado_em": _quando(e.comprado_em),
        "comprado_por": e.comprado_por,
        "gerado_em": _quando(e.gerado_em),
        "etiqueta_url": e.etiqueta_url,
        "impresso_em": _quando(e.impresso_em),
        "rastreio": e.rastreio,
        "rastreio_em": _quando(e.rastreio_em),
        "cancelado_em": _quando(e.cancelado_em),
        "cancelado_por": e.cancelado_por,
        "erro": e.erro,
        "erro_etapa": e.erro_etapa,
        "historico": list(e.historico or []),
        "acoes": fx.acoes(e),
        "valor_a_pagar": _num(e.me_preco if e.me_preco is not None else e.frete_cotado),
    }


def _etapas() -> list[dict[str, str]]:
    return [{"chave": c, "nome": n} for c, n in fx.ETAPAS]


async def _cabecalho(session: AsyncSession) -> dict[str, Any]:
    cli = await fx.cliente(session)
    return {"ambiente": cli.ambiente, "token": bool(cli.token), "etapas": _etapas()}


# ─── A lista ─────────────────────────────────────────────────────────────────────────────────────
async def _numeros_envio_proprio(
    session: AsyncSession, dias: int
) -> tuple[list[str], dict[str, Any]]:
    """Os pedidos de envio próprio da janela, pelo MESMO modo da coluna Envio (o que a plataforma
    disse no caso da Logística e, sem isso, a Impressão da conta), e os casos da Logística deles."""
    desde = fx.agora() - timedelta(days=dias)
    numeros = [
        str(n).strip()
        for (n,) in (
            await session.execute(
                select(BlingOrder.numero)
                .distinct()
                .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
                .outerjoin(NfImpressao, NfImpressao.id == StoreInfo.nf_impressao_id)
                .where(
                    BlingOrder.data >= desde,
                    BlingOrder.numero.is_not(None),
                    BlingOrder.situacao.is_distinct_from("excluido"),
                    or_(
                        func.lower(StoreInfo.platform) == "amazon",
                        func.lower(NfImpressao.tipo) == envio_modo.PROPRIO,
                    ),
                )
            )
        ).all()
        if str(n or "").strip().isdigit()
    ]
    casos = await pedido_logistica._casos(session, numeros)
    modos = await pedido_logistica._envios(session, numeros, casos, ver_flex=False)
    proprios = [n for n in numeros if (modos.get(n) or {}).get("modo") == envio_modo.PROPRIO]
    return proprios, casos


async def _resumos(session: AsyncSession, numeros: list[str]) -> dict[str, dict[str, Any]]:
    if not numeros:
        return {}
    linhas = (
        await session.execute(
            select(BlingOrder, StoreInfo.account_name, StoreInfo.platform, SituacaoBling.nome)
            .outerjoin(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .outerjoin(SituacaoBling, cast(SituacaoBling.id, Text) == BlingOrder.situacao)
            .where(BlingOrder.numero.in_(numeros))
            .order_by(BlingOrder.numero, BlingOrder.item_index, StoreInfo.archived_at.is_(None))
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for bo, conta, plataforma, situacao in linhas:
        n = str(bo.numero).strip()
        r = out.setdefault(
            n,
            {
                "numero": n,
                "pedido_marketplace": bo.numeroloja,
                "data": _quando(bo.data),
                "cliente": bo.nome_destinatario,
                "cidade": bo.cidade_destino,
                "uf": bo.uf_destino,
                "conta": conta,
                "plataforma": plataforma,
                "situacao": situacao,
                "total": _num(bo.total) if bo.total is not None else None,
                "itens": 0,
            },
        )
        # A conta ativa (lida por último) fica.
        if conta:
            r["conta"], r["plataforma"] = conta, plataforma
        r["itens"] += 1
    return out


def _a_fazer(r: dict[str, Any]) -> bool:
    e = r.get("envio") or {}
    if (r.get("situacao") or "").strip().lower().startswith("cancel"):
        return False
    if r.get("rastreio_logistica") or e.get("rastreio"):
        return False
    return e.get("status") not in (fx.IMPRESSA, fx.POSTADO)


@router.get("")
async def lista(
    session: Sessao,
    user: Quem,
    dias: Annotated[int, Query(ge=1, le=90)] = 30,
    filtro: Annotated[str, Query(pattern="^(a_fazer|todos)$")] = "a_fazer",
) -> dict[str, Any]:
    numeros, casos = await _numeros_envio_proprio(session, dias)
    vivos = (
        (
            await session.execute(
                select(MelhorEnvioEnvio).where(
                    or_(
                        MelhorEnvioEnvio.cancelado_em.is_(None),
                        MelhorEnvioEnvio.created_at >= fx.agora() - timedelta(days=dias),
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    por_pedido: dict[str, MelhorEnvioEnvio] = {}
    for e in sorted(vivos, key=lambda x: (x.cancelado_em is None, x.created_at)):
        por_pedido[e.pedido_bling] = e  # o vivo (ou o mais novo) fica
    todos = sorted(set(numeros) | set(por_pedido), key=lambda n: int(n), reverse=True)
    if not _inteiro(user):
        todos = await pedidos_consulta.numeros_na_cerca(session, user, todos)
    resumos = await _resumos(session, todos)
    faltam_casos = [n for n in todos if n not in casos]
    if faltam_casos:
        casos.update(await pedido_logistica._casos(session, faltam_casos))
    linhas: list[dict[str, Any]] = []
    for n in todos:
        r = resumos.get(n) or {"numero": n}
        caso = casos.get(n)
        r["rastreio_logistica"] = (
            (caso.rastreio or "").strip() or None if caso is not None else None
        )
        r["envio"] = envio_out(por_pedido.get(n))
        if filtro == "todos" or _a_fazer(r):
            linhas.append(r)
    return {
        **(await _cabecalho(session)),
        "pode": pode(user),
        "dias": dias,
        "filtro": filtro,
        "total": len(linhas),
        "pedidos": linhas[:MAX_LISTA],
    }


# ─── Remetente padrão ────────────────────────────────────────────────────────────────────────────
class RemetenteIn(BaseModel):
    dados: dict[str, Any] = Field(default_factory=dict)


@router.get("/remetente")
async def ver_remetente(session: Sessao, user: Quem) -> dict[str, Any]:
    row = await session.get(MelhorEnvioRemetente, "padrao")
    dados = fx.limpar_endereco(row.dados if row else {})
    return {
        "dados": dados,
        "faltas": fx.faltas_endereco(dados, quem="Remetente"),
        "atualizado_por": row.atualizado_por if row else None,
        "atualizado_em": _quando(row.updated_at) if row else None,
    }


@router.put("/remetente")
async def gravar_remetente(body: RemetenteIn, session: Sessao, user: Quem) -> dict[str, Any]:
    _exigir(user, "editar")
    dados = fx.limpar_endereco(body.dados)
    row = await session.get(MelhorEnvioRemetente, "padrao")
    if row is None:
        row = MelhorEnvioRemetente(chave="padrao", dados={})
        session.add(row)
    row.dados = dados
    row.atualizado_por = _nome(user)
    await session.commit()
    await session.refresh(row)
    return await ver_remetente(session, user)


# ─── O formulário ────────────────────────────────────────────────────────────────────────────────
async def _sugestao(session: AsyncSession, pedido: fx.Pedido) -> dict[str, Any]:
    nota = await fx.nota_do_pedido(session, pedido)
    projetado, aviso = await fx.frete_projetado(session, pedido)
    remetente = fx.limpar_endereco(await fx.remetente_para(session, pedido.store_info_id))
    avisos = [a for a in (aviso,) if a]
    if nota is None:
        avisos.append("Nota fiscal do pedido não encontrada: cole a chave (44 números) da NF.")
    elif (
        nota.cnpj
        and so(remetente.get("company_document"))
        and nota.cnpj != so(remetente.get("company_document"))
    ):
        avisos.append(
            f"A nota foi emitida por outro CNPJ ({nota.emitente or nota.cnpj}) que não o do "
            "remetente: confira."
        )
    if not any(remetente.values()):
        avisos.append("Sem remetente cadastrado: preencha o remetente (fica guardado como padrão).")
    return {
        "servico_id": fx.SERVICO_SEDEX,
        "servico_nome": fx.SERVICOS[fx.SERVICO_SEDEX],
        "altura": fx.PADRAO_ALTURA,
        "largura": fx.PADRAO_LARGURA,
        "comprimento": fx.PADRAO_COMPRIMENTO,
        "peso": str(fx.PADRAO_PESO),
        "valor_declarado": str(fx.PADRAO_VALOR_DECLARADO),
        "destinatario": fx.limpar_endereco(pedido.destinatario),
        "remetente": remetente,
        "produtos": pedido.produtos,
        "nf_chave": nota.chave if nota else "",
        "nf_numero": nota.numero if nota else None,
        "nf_emitente": nota.emitente if nota else None,
        "frete_projetado": _num(projetado),
        "avisos": avisos,
    }


def so(valor: Any) -> str:
    return fx.so_digitos(valor)


async def _pedido_ou_404(session: AsyncSession, numero: str) -> fx.Pedido:
    pedido = await fx.ler_pedido(session, numero)
    if pedido is None:
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})
    return pedido


async def _detalhe(session: AsyncSession, user: User, numero: str) -> dict[str, Any]:
    pedido = await _pedido_ou_404(session, numero)
    envio = await fx.envio_vivo(session, numero)
    casos = await pedido_logistica._casos(session, [numero])
    modos = await pedido_logistica._envios(session, [numero], casos, ver_flex=False)
    caso = casos.get(numero)
    return {
        **(await _cabecalho(session)),
        "pode": pode(user),
        "pedido": {
            "numero": numero,
            "pedido_marketplace": pedido.pedido_marketplace,
            "data": _quando(pedido.data),
            "situacao": pedido.situacao,
            "conta": pedido.conta,
            "plataforma": pedido.plataforma,
            "total": _num(pedido.total),
            "envio_modo": (modos.get(numero) or {}).get("modo"),
            "envio_nome": (modos.get(numero) or {}).get("nome"),
            "rastreio_logistica": ((caso.rastreio or "").strip() or None)
            if caso is not None
            else None,
        },
        "sugestao": await _sugestao(session, pedido),
        "envio": envio_out(envio),
        "acoes": fx.acoes(envio),
    }


@router.get("/{numero}")
async def detalhe(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    await _na_cerca(session, user, numero)
    return await _detalhe(session, user, numero)


class FormularioIn(BaseModel):
    servico_id: int = fx.SERVICO_SEDEX
    altura: int = fx.PADRAO_ALTURA
    largura: int = fx.PADRAO_LARGURA
    comprimento: int = fx.PADRAO_COMPRIMENTO
    peso: Decimal = fx.PADRAO_PESO
    valor_declarado: Decimal = fx.PADRAO_VALOR_DECLARADO
    destinatario: dict[str, Any] = Field(default_factory=dict)
    remetente: dict[str, Any] = Field(default_factory=dict)
    produtos: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    nf_chave: str | None = Field(default=None, max_length=60)
    # Guardar este remetente como o padrão (vale para os próximos pedidos).
    remetente_padrao: bool = False


_CAMPOS_QUE_PEDEM_COTAR = (
    "servico_id",
    "altura",
    "largura",
    "comprimento",
    "peso",
    "valor_declarado",
)


async def _travar(session: AsyncSession, numero: str) -> MelhorEnvioEnvio | None:
    """O envio vivo do pedido, preso até o fim da transação (o 2º clique espera e vê a etapa
    nova)."""
    return (
        await session.execute(
            select(MelhorEnvioEnvio)
            .where(MelhorEnvioEnvio.pedido_bling == numero, MelhorEnvioEnvio.cancelado_em.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()


def _erro_etapa(e: fx.EtapaError) -> HTTPException:
    return HTTPException(e.status, detail={"code": e.code, "message": e.message})


async def _guardar_falha(
    session: AsyncSession, envio: MelhorEnvioEnvio, etapa: str, msg: str, quem: str
) -> None:
    envio.erro = msg[:500]
    envio.erro_etapa = etapa
    fx.registrar(envio, f"falhou: {etapa}", quem, msg)
    await session.commit()


@router.put("/{numero}")
async def gravar(numero: Numero, body: FormularioIn, session: Sessao, user: Quem) -> dict[str, Any]:
    _exigir(user, "editar")
    await _na_cerca(session, user, numero)
    pedido = await _pedido_ou_404(session, numero)
    if body.servico_id not in fx.SERVICOS:
        raise HTTPException(
            422, detail={"code": "servico_invalido", "message": "Serviço do Melhor Envio inválido."}
        )
    faltas = fx.faltas_caixa(
        body.altura, body.largura, body.comprimento, body.peso, body.valor_declarado
    )
    if faltas:
        raise HTTPException(
            422, detail={"code": "caixa_invalida", "message": "Confira: " + ", ".join(faltas)}
        )
    envio = await _travar(session, numero)
    try:
        fx.exigir(envio, "salvar")
    except fx.EtapaError as e:
        raise _erro_etapa(e) from e
    quem = _nome(user)
    novo = envio is None
    if envio is None:
        envio = MelhorEnvioEnvio(
            pedido_bling=numero,
            pedido_marketplace=pedido.pedido_marketplace,
            plataforma=pedido.plataforma,
            conta=pedido.conta,
            store_info_id=pedido.store_info_id,
            ambiente=fx.ambiente_configurado(),
            status=fx.RASCUNHO,
            created_by=user.id,
            historico=[],
        )
        session.add(envio)
    antes = {c: getattr(envio, c) for c in _CAMPOS_QUE_PEDEM_COTAR}
    antes_end = (dict(envio.destinatario or {}), dict(envio.remetente or {}))
    envio.servico_id = body.servico_id
    envio.servico_nome = fx.SERVICOS[body.servico_id]
    envio.altura, envio.largura, envio.comprimento = body.altura, body.largura, body.comprimento
    envio.peso = body.peso.quantize(Decimal("0.001"))
    envio.valor_declarado = fx.reais(body.valor_declarado)
    envio.destinatario = fx.limpar_endereco(body.destinatario)
    envio.remetente = fx.limpar_endereco(body.remetente)
    envio.produtos = [
        {
            "name": str(p.get("name") or "")[:100],
            "quantity": max(1, int(fx.dec(p.get("quantity")) or 1)),
            "unitary_value": str(fx.reais(fx.dec(p.get("unitary_value")) or Decimal("0"))),
        }
        for p in body.produtos
        if isinstance(p, dict) and str(p.get("name") or "").strip()
    ]
    envio.nf_chave = so(body.nf_chave) or None
    mudou_cotacao = not novo and (
        any(antes[c] != getattr(envio, c) for c in _CAMPOS_QUE_PEDEM_COTAR)
        or so(antes_end[0].get("postal_code")) != so(envio.destinatario.get("postal_code"))
        or so(antes_end[1].get("postal_code")) != so(envio.remetente.get("postal_code"))
    )
    if mudou_cotacao and envio.status in (fx.COTADO, fx.AUTORIZADO):
        # A caixa, o serviço ou um CEP mudou: a cotação e a autorização de antes não valem mais.
        envio.status = fx.RASCUNHO
        envio.frete_cotado = envio.prazo_dias = envio.cotado_em = None
        envio.autorizado_em = envio.autorizado_por = envio.autorizacao_motivo = None
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "criado" if novo else "formulário salvo", quem)
    if body.remetente_padrao:
        row = await session.get(MelhorEnvioRemetente, "padrao")
        if row is None:
            row = MelhorEnvioRemetente(chave="padrao", dados={})
            session.add(row)
        row.dados = dict(envio.remetente)
        row.atualizado_por = quem
    await session.commit()
    return await _detalhe(session, user, numero)


async def _envio_para(
    session: AsyncSession, user: User, numero: str, acao: str, chave: str = "editar"
) -> MelhorEnvioEnvio:
    _exigir(user, chave)
    await _na_cerca(session, user, numero)
    envio = await _travar(session, numero)
    if envio is None:
        raise HTTPException(
            404, detail={"code": "envio_nao_encontrado", "message": "Salve o formulário primeiro."}
        )
    try:
        fx.exigir(envio, acao)
    except fx.EtapaError as e:
        raise _erro_etapa(e) from e
    return envio


async def _chamar(session: AsyncSession, envio: MelhorEnvioEnvio, etapa: str, quem: str, corrotina):
    """Chama o Melhor Envio; a falha fica gravada no envio (a tela mostra) e vira 400/502."""
    try:
        return await corrotina
    except me.MelhorEnvioConfigError as exc:
        msg = (
            "Falta o token do Melhor Envio no DaVinci "
            "(Conciliação › Amazon › Melhor Envio ou o .env)."
        )
        await _guardar_falha(session, envio, etapa, msg, quem)
        raise HTTPException(
            400, detail={"code": "melhor_envio_token_missing", "message": msg}
        ) from exc
    except me.MelhorEnvioApiError as exc:
        msg = f"O Melhor Envio recusou ({exc.status}): {exc.body}"
        await _guardar_falha(session, envio, etapa, msg, quem)
        raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg}) from exc
    except fx.EtapaError as exc:
        await _guardar_falha(session, envio, etapa, exc.message, quem)
        raise _erro_etapa(exc) from exc


@router.post("/{numero}/cotar")
async def cotar(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "cotar")
    quem = _nome(user)
    faltas = [f for f in fx.faltas_endereco(envio.destinatario, quem="Destinatário") if "CEP" in f]
    faltas += [f for f in fx.faltas_endereco(envio.remetente, quem="Remetente") if "CEP" in f]
    if faltas:
        raise HTTPException(
            422, detail={"code": "cep_faltando", "message": "Confira: " + ", ".join(faltas)}
        )
    cli = await fx.cliente(session)
    resposta = await _chamar(session, envio, "cotar", quem, cli.cotar(fx.corpo_cotacao(envio)))
    try:
        cot = fx.cotacao_do_servico(resposta, envio.servico_id)
    except fx.EtapaError as exc:
        await _guardar_falha(session, envio, "cotar", exc.message, quem)
        raise _erro_etapa(exc) from exc
    pedido = await _pedido_ou_404(session, numero)
    projetado, _aviso = await fx.frete_projetado(session, pedido)
    envio.frete_cotado, envio.prazo_dias, envio.cotado_em = cot.preco, cot.prazo_dias, fx.agora()
    envio.frete_projetado = projetado
    envio.servico_nome = cot.nome or envio.servico_nome
    envio.ambiente = cli.ambiente
    envio.status = fx.COTADO
    envio.autorizado_em = envio.autorizado_por = envio.autorizacao_motivo = None
    envio.erro = envio.erro_etapa = None
    fx.registrar(
        envio,
        "cotado",
        quem,
        f"R$ {cot.preco}"
        + (f", {cot.prazo_dias} dia(s)" if cot.prazo_dias else "")
        + (f"; projetado R$ {projetado}" if projetado is not None else "; sem projetado"),
    )
    await session.commit()
    return await _detalhe(session, user, numero)


class AutorizarIn(BaseModel):
    # Só o administrador: autorizar acima do projetado (ou sem projetado).
    forcar: bool = False


@router.post("/{numero}/autorizar")
async def autorizar(
    numero: Numero, body: AutorizarIn, session: Sessao, user: Quem
) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "autorizar")
    decisao = fx.decidir_autorizacao(
        fx.dec(envio.frete_cotado),
        fx.dec(envio.frete_projetado),
        administrador=pode(user)["autorizar_acima"],
        forcar=body.forcar,
    )
    if not decisao.libera:
        raise HTTPException(409, detail={"code": decisao.motivo, "message": decisao.texto})
    envio.status = fx.AUTORIZADO
    envio.autorizado_em, envio.autorizado_por = fx.agora(), _nome(user)
    envio.autorizacao_motivo = decisao.motivo
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "autorizado", _nome(user), decisao.texto)
    await session.commit()
    return await _detalhe(session, user, numero)


@router.post("/{numero}/carrinho")
async def carrinho(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "carrinho")
    quem = _nome(user)
    faltas = fx.faltas_envio(envio)
    if faltas:
        msg = "Falta preencher: " + ", ".join(faltas)
        await _guardar_falha(session, envio, "carrinho", msg, quem)
        raise HTTPException(422, detail={"code": "formulario_incompleto", "message": msg})
    cli = await fx.cliente(session)
    if cli.ambiente != envio.ambiente:
        msg = (
            f"O envio foi cotado no {envio.ambiente} e o DaVinci está no {cli.ambiente}: "
            "cote de novo."
        )
        raise HTTPException(409, detail={"code": "ambiente_trocou", "message": msg})
    resposta = await _chamar(
        session, envio, "carrinho", quem, cli.carrinho(fx.corpo_carrinho(envio))
    )
    try:
        me_id, protocolo, preco = fx.ler_carrinho(resposta)
    except fx.EtapaError as exc:
        await _guardar_falha(session, envio, "carrinho", exc.message, quem)
        raise _erro_etapa(exc) from exc
    envio.me_id, envio.me_protocolo, envio.me_preco = me_id, protocolo, preco
    envio.carrinho_em = fx.agora()
    envio.status = fx.NO_CARRINHO
    envio.erro = envio.erro_etapa = None
    fx.registrar(
        envio,
        "no carrinho",
        quem,
        f"{protocolo or me_id}" + (f", R$ {preco}" if preco is not None else ""),
    )
    await session.commit()
    return await _detalhe(session, user, numero)


class ComprarIn(BaseModel):
    # O valor que a pessoa viu na confirmação; tem que ser o do carrinho (senão, 409).
    valor: Decimal


@router.post("/{numero}/comprar")
async def comprar(numero: Numero, body: ComprarIn, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "comprar", chave="comprar")
    quem = _nome(user)
    a_pagar = fx.dec(envio.me_preco if envio.me_preco is not None else envio.frete_cotado)
    if a_pagar is None or fx.reais(body.valor) != fx.reais(a_pagar):
        raise HTTPException(
            409,
            detail={
                "code": "valor_mudou",
                "message": f"O valor a pagar é R$ {fx.reais(a_pagar)}: "
                "confirme de novo com este valor.",
            },
        )
    cli = await fx.cliente(session)
    if cli.ambiente != envio.ambiente:
        msg = f"O envio está no carrinho do {envio.ambiente} e o DaVinci está no {cli.ambiente}."
        raise HTTPException(409, detail={"code": "ambiente_trocou", "message": msg})
    resposta = await _chamar(session, envio, "comprar", quem, cli.comprar(envio.me_id))
    try:
        compra_id = fx.ler_compra(resposta, envio.me_id)
    except fx.EtapaError as exc:
        await _guardar_falha(session, envio, "comprar", exc.message, quem)
        raise _erro_etapa(exc) from exc
    envio.me_compra_id = compra_id
    envio.comprado_em, envio.comprado_por = fx.agora(), quem
    envio.status = fx.COMPRADO
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "comprado", quem, f"R$ {fx.reais(a_pagar)} ({cli.ambiente})")
    await session.commit()
    logger.info("melhor_envio_comprado", pedido=numero, me_id=envio.me_id, ambiente=cli.ambiente)
    # Logo depois da compra, gera a etiqueta (sem gastar nada a mais). Falhando, o botão Gerar fica.
    envio = await _travar(session, numero)
    if envio is not None and envio.status == fx.COMPRADO:
        try:
            await _gerar(session, envio, cli, quem)
        except HTTPException:
            pass
    return await _detalhe(session, user, numero)


async def _gerar(
    session: AsyncSession, envio: MelhorEnvioEnvio, cli: fx.MelhorEnvioEtiquetas, quem: str
) -> None:
    resposta = await _chamar(session, envio, "gerar", quem, cli.gerar(envio.me_id))
    r = fx.ler_por_envio(resposta, envio.me_id)
    if r and r.get("status") is False:
        msg = f"O Melhor Envio não gerou a etiqueta: {r.get('message') or 'sem mensagem'}"
        await _guardar_falha(session, envio, "gerar", msg, quem)
        raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg})
    envio.gerado_em = fx.agora()
    envio.status = fx.ETIQUETA_GERADA
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "etiqueta gerada", quem)
    await session.commit()


@router.post("/{numero}/gerar")
async def gerar(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "gerar")
    await _gerar(session, envio, await fx.cliente(session), _nome(user))
    return await _detalhe(session, user, numero)


@router.post("/{numero}/imprimir")
async def imprimir(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "imprimir")
    quem = _nome(user)
    cli = await fx.cliente(session)
    resposta = await _chamar(session, envio, "imprimir", quem, cli.imprimir(envio.me_id))
    url = str(resposta.get("url") or "") if isinstance(resposta, dict) else ""
    if not url.startswith("https://"):
        msg = "O Melhor Envio não devolveu o link da etiqueta."
        await _guardar_falha(session, envio, "imprimir", msg, quem)
        raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg})
    envio.etiqueta_url = url
    envio.impresso_em = fx.agora()
    if fx.ORDEM.get(envio.status, 0) < fx.ORDEM[fx.IMPRESSA]:
        envio.status = fx.IMPRESSA
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "impressa", quem)
    await session.commit()
    return await _detalhe(session, user, numero)


@router.post("/{numero}/rastreio")
async def rastreio(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "rastreio")
    quem = _nome(user)
    cli = await fx.cliente(session)
    resposta = await _chamar(session, envio, "rastreio", quem, cli.rastrear(envio.me_id))
    r = fx.ler_por_envio(resposta, envio.me_id)
    codigo = str(r.get("tracking") or r.get("melhorenvio_tracking") or "").strip()
    if not codigo:
        envio.erro, envio.erro_etapa = (
            "O Melhor Envio ainda não tem o rastreio deste envio.",
            "rastreio",
        )
        await session.commit()
        return await _detalhe(session, user, numero)
    envio.rastreio, envio.rastreio_em = codigo[:40], fx.agora()
    envio.status = fx.POSTADO
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "rastreio", quem, codigo[:40])
    # O rastreio volta para o pedido: o caso da Logística (o painel "Envio do pedido" mostra), só
    # quando ele ainda não tem um (o que a Logística já tem não é trocado).
    casos = await pedido_logistica._casos(session, [numero])
    caso = casos.get(numero)
    if caso is not None and not (caso.rastreio or "").strip():
        caso.rastreio = codigo[:40]
        fx.registrar(envio, "rastreio no pedido", quem, "gravado na Logística do pedido")
    elif caso is not None and (caso.rastreio or "").strip() != codigo:
        fx.registrar(
            envio, "rastreio no pedido", quem, f"a Logística já tinha {caso.rastreio}: não trocado"
        )
    await session.commit()
    return await _detalhe(session, user, numero)


class CancelarIn(BaseModel):
    motivo: str = Field(default="", max_length=200)


@router.post("/{numero}/cancelar")
async def cancelar(numero: Numero, body: CancelarIn, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "cancelar", chave="excluir")
    quem = _nome(user)
    if envio.me_id and envio.status == fx.NO_CARRINHO:
        cli = await fx.cliente(session)
        await _chamar(session, envio, "cancelar", quem, cli.tirar_do_carrinho(envio.me_id))
        detalhe = "tirado do carrinho do Melhor Envio"
    elif envio.me_id and fx.ORDEM.get(envio.status, 0) >= fx.ORDEM[fx.COMPRADO]:
        cli = await fx.cliente(session)
        resposta = await _chamar(
            session,
            envio,
            "cancelar",
            quem,
            cli.cancelar(envio.me_id, body.motivo or "Cancelado no DaVinci"),
        )
        r = fx.ler_por_envio(resposta, envio.me_id)
        if r and r.get("canceled") is False:
            msg = "O Melhor Envio não cancelou (a etiqueta pode já ter sido postada)."
            await _guardar_falha(session, envio, "cancelar", msg, quem)
            raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg})
        detalhe = "cancelado no Melhor Envio (o valor volta para a carteira em até 12 h)"
    else:
        detalhe = "cancelado no DaVinci (nada no Melhor Envio)"
    envio.status = fx.CANCELADO
    envio.cancelado_em, envio.cancelado_por = fx.agora(), quem
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "cancelado", quem, (body.motivo + " · " if body.motivo else "") + detalhe)
    await session.commit()
    return await _detalhe(session, user, numero)
