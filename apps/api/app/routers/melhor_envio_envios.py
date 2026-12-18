"""Pedidos › Envios Melhor Envio (13/12/2026): a etiqueta do envio próprio pela API do Melhor Envio.

Pedido do Eduardo (13/12/2026): "vai ficar essa função dentro de pedidos, uma sub aba de envios
melhor envio, sempre em sedex correios, valor declarado de 1000, peso 0,500, 15 por 15 por 15 ...
quando aparecer envio próprio no pedido, abre a aba para preencher as informações de envio próprio
para pegar a etiqueta". Em 14/12/2026 a subaba saiu ("precisamos fazer tudo na aba que abre em
envio proprio"): a tela é o painel do Envio do pedido (static/pedidos2-melhor-envio.js). O caminho e
as etapas estão em `services/melhor_envio_fluxo.py`.

  GET    /api/pedidos-venda/melhor-envio?dias=&filtro=a_fazer|todos
         a lista (a tela não a usa mais desde 14/12/2026): os pedidos de envio próprio (o mesmo
         "Envio próprio" da coluna Envio, `pedido_logistica._envios`) dos últimos `dias`, com o
         envio do Melhor Envio de cada um.
  GET    /api/pedidos-venda/melhor-envio/remetente          o remetente padrão
  PUT    /api/pedidos-venda/melhor-envio/remetente          grava o remetente padrão (Editar)
  GET    /api/pedidos-venda/melhor-envio/remetente/bling    o remetente que o Bling usa, lido do
         último envio que ele criou no Melhor Envio (Editar): só preenche a janela, não grava
  GET    /api/pedidos-venda/melhor-envio/saldo              o saldo da conta do Melhor Envio
         (só quem pode comprar)
  GET    /api/pedidos-venda/melhor-envio/{numero}           o formulário (já preenchido)
  PUT    /api/pedidos-venda/melhor-envio/{numero}           grava o formulário (Editar)
  POST   …/{numero}/cotar | autorizar | carrinho | gerar | imprimir | rastreio   (Editar)
  POST   …/{numero}/comprar   {"valor": "23.45"}   (a caixinha "comprar"; GASTA o saldo)
  POST   …/{numero}/cancelar  {"motivo": "…"}      (Excluir)

O Imprimir (14/12/2026, Eduardo: "quando eu clicar em imprimir e sair a etiqueta, já colocar em
digitação ... para o pessoal imprimir a etiqueta") guarda a etiqueta no DaVinci e passa o pedido de
Em aberto para Em digitação: `_mandar_para_o_pessoal`.

Quem pode (cadastro de grupos, Cadastros › Usuários grupos): o administrador que abre o Pedidos
inteiro (`erp_acesso.liberado`), sempre; quem lê os pedidos de consulta (`erp_acesso.ve_pedidos`)
com a linha "Pedidos — Envios Melhor Envio" (`melhor_envio`): Ver = o painel; Editar = as etapas;
Excluir = cancelar; e a linha "… comprar a etiqueta" (`melhor_envio_comprar`) Editar = comprar.
Quem não é administrador só mexe nos pedidos da cerca dele (tags e lojas da equipe). Autorizar
acima do frete projetado (ou sem projetado) é só do administrador.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import (
    BlingOrder,
    MelhorEnvioEnvio,
    MelhorEnvioRemetente,
    NfEtiquetaArquivo,
    NfImpressao,
    SituacaoBling,
    StoreInfo,
    User,
)
from app.routers import pedido_logistica
from app.services import envio_modo, erp_acesso, pedidos_consulta
from app.services import melhor_envio as me
from app.services import melhor_envio_amazon as amz
from app.services import melhor_envio_fluxo as fx
from app.services.conciliacao_melhor_envio import etiquetas
from app.services.nf_etiqueta_nome import nome_da_etiqueta
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

router = APIRouter(prefix="/api/pedidos-venda/melhor-envio", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]
RECURSO = "melhor_envio"
RECURSO_COMPRAR = "melhor_envio_comprar"
MAX_LISTA = 500
_EM_ABERTO = "6"  # bling_orders.situacao
FALTA_LIGAR = (
    "Falta o token do Melhor Envio no DaVinci (Conciliação › Amazon › Melhor Envio ou o .env)."
)


# ─── Quem pode ───────────────────────────────────────────────────────────────────────────────────
def _caixinha(user: User, recurso: str, acao: str) -> bool:
    return ((user.permissions or {}).get(recurso) or {}).get(acao) is True


def _inteiro(user: User) -> bool:
    """O administrador que abre o Pedidos inteiro (o mesmo portão do ERP)."""
    return erp_acesso.liberado(user)


def pode(user: User) -> dict[str, bool]:
    """O que a pessoa pode no envio (a tela usa para mostrar os botões; as rotas conferem)."""
    if _inteiro(user):
        return {
            "ver": True,
            "editar": True,
            "excluir": True,
            "comprar": True,
            "autorizar_acima": True,
        }
    if not erp_acesso.ve_melhor_envio(user):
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
    """17/12/2026: a cerca de sempre, COM a tag do estoque, também para quem faz a devolução pelos
    grupos (que vê na lista o pedido de outra tag fora do envio,
    `pedidos_consulta.tags_dos_pedidos`): a etiqueta com a DANFE, a compra e o Imprimir (que leva
    o pedido a Em digitação) são da expedição do armazém, como o Imprimir da lista
    (`estoque.pacotes_fora_da_cerca`). Por isso não vai a chave `sem_tag_de_quem_devolve`; fora da
    tag, 404 (o painel diz "Pedido não encontrado.")."""
    if _inteiro(user):
        return
    if numero not in await pedidos_consulta.numeros_na_cerca(session, user, [numero]):
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})


def _nome(user: User) -> str:
    return nome_do_usuario(user)[:80]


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
        "etiqueta_guardada_em": _quando(e.etiqueta_guardada_em),
        "amazon_avisado_em": _quando(e.amazon_avisado_em),
        "amazon_aviso": e.amazon_aviso,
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
    # O rastreio do envio cancelado não conta: o pedido precisa de outra etiqueta.
    if r.get("rastreio_logistica") or (e.get("rastreio") and e.get("status") != fx.CANCELADO):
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
        # 17/12/2026: com a tag, como o `_na_cerca` (a lista dos envios é da expedição).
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


@router.get("/remetente/bling")
async def remetente_do_bling(session: Sessao, user: Quem) -> dict[str, Any]:
    """14/12/2026 (dono: "usa esse mesmo ai"): o remetente do envio mais recente que o Bling criou
    no Melhor Envio, para a janela do remetente padrão. Só leitura: nada é gravado aqui nem vai
    para o registro (tem o CPF); quem confere e grava é a pessoa."""
    _exigir(user, "editar")
    try:
        envio = await (await fx.cliente(session)).envio_do_bling()
    except me.MelhorEnvioConfigError as exc:
        raise HTTPException(
            400, detail={"code": "melhor_envio_token_missing", "message": FALTA_LIGAR}
        ) from exc
    except me.MelhorEnvioApiError as exc:
        msg = f"{fx.texto_da_falha(exc)} Tente de novo ou preencha à mão."
        raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg}) from exc
    except fx.EtapaError as exc:
        raise _erro_etapa(exc) from exc
    dados = fx.remetente_do_envio(envio) if envio else {}
    if not any(dados.values()):
        raise HTTPException(
            404,
            detail={
                "code": "remetente_do_bling_nao_achado",
                "message": "Não achei no Melhor Envio nenhum envio recente criado pelo Bling: "
                "preencha à mão.",
            },
        )
    return {
        "dados": dados,
        "faltas": fx.faltas_endereco(dados, quem="Remetente"),
        # De qual envio veio, para a pessoa conferir.
        "pedido": etiquetas(envio).get("mi:reference_code") or None,
        "criado_em": str(envio.get("created_at") or "") or None,
    }


# ─── O saldo da conta ────────────────────────────────────────────────────────────────────────────
@router.get("/saldo")
async def saldo(session: Sessao, user: Quem) -> dict[str, Any]:
    """Quanto ainda tem na conta do Melhor Envio (Eduardo, 14/12/2026). Só para quem compra. Numa
    rota à parte: o painel abre sem esperar o Melhor Envio responder."""
    _exigir(user, "comprar")
    try:
        cli = await fx.cliente(session)
        valor = await cli.saldo()
    except me.MelhorEnvioConfigError as exc:
        raise HTTPException(
            400, detail={"code": "melhor_envio_token_missing", "message": FALTA_LIGAR}
        ) from exc
    except me.MelhorEnvioApiError as exc:
        raise HTTPException(
            502, detail={"code": "melhor_envio_erro", "message": fx.texto_da_falha(exc)}
        ) from exc
    except fx.EtapaError as exc:
        raise _erro_etapa(exc) from exc
    return {"saldo": _num(valor), "ambiente": cli.ambiente}


# ─── O formulário ────────────────────────────────────────────────────────────────────────────────
async def _sugestao(
    session: AsyncSession, pedido: fx.Pedido, preso: dict[str, str] | None
) -> dict[str, Any]:
    nota = await fx.nota_do_pedido(session, pedido)
    projetado, aviso = fx.frete_projetado(pedido)
    remetente = fx.limpar_endereco(await fx.remetente_padrao(session))
    proibido = fx.correios_rs(fx.SERVICO_SEDEX, pedido.destinatario)
    avisos = [a for a in (preso and preso["message"], proibido, aviso) if a]
    if not any(remetente.values()):
        avisos.append(
            "Sem remetente cadastrado: em “Ver ou mudar o remetente padrão”, use o mesmo do Bling "
            "(ou preencha aqui; fica guardado como padrão)."
        )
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
        # Achada só pelo CPF/CNPJ do cliente: pode ser a de outra compra dele.
        "nf_pelo_documento": bool(nota and nota.pelo_documento),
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
    preso = await _pedido_preso(session, numero)
    saida, acoes = envio_out(envio), fx.acoes(envio)
    if preso:
        # Nem os botões nem o link direto do Melhor Envio: a etiqueta não sai.
        acoes = [a for a in acoes if a not in ("carrinho", "comprar", "imprimir")]
        if saida:
            saida["acoes"], saida["etiqueta_url"] = acoes, None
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
            "preso": preso["message"] if preso else None,
            "rastreio_logistica": ((caso.rastreio or "").strip() or None)
            if caso is not None
            else None,
        },
        "sugestao": await _sugestao(session, pedido, preso),
        "envio": saida,
        "acoes": acoes,
        "etiqueta_davinci": await _etiqueta_davinci(session, numero),
        "amazon": _amazon(pedido, envio, preso=preso is not None),
    }


def _eh_amazon(pedido: fx.Pedido) -> bool:
    return (pedido.plataforma or "").strip().lower() == "amazon"


def _amazon(
    pedido: fx.Pedido, envio: MelhorEnvioEnvio | None, *, preso: bool
) -> dict[str, Any] | None:
    """O aviso à Amazon de que o pedido saiu (só pedido da Amazon)."""
    if not _eh_amazon(pedido):
        return None
    return {
        "avisado_em": _quando(envio.amazon_avisado_em) if envio else None,
        "aviso": envio.amazon_aviso if envio else None,
        # Envio de teste (sandbox) nunca avisa: sem o botão.
        "pode_avisar": bool(
            envio is not None
            and not preso
            and envio.ambiente == "producao"
            and envio.status != fx.CANCELADO
            and envio.rastreio
            and envio.amazon_avisado_em is None
        ),
    }


async def _etiqueta_davinci(session: AsyncSession, numero: str) -> dict[str, Any]:
    """A etiqueta guardada no DaVinci (a mesma tabela das outras etiquetas) e se a DANFE
    simplificada do Bling 104 já chegou para sair junto."""
    linha = (
        await session.execute(
            select(
                NfEtiquetaArquivo.size_bytes,
                NfEtiquetaArquivo.nf_size_bytes,
                NfEtiquetaArquivo.impressa_em,
            ).where(NfEtiquetaArquivo.pedido_bling == numero)
        )
    ).first()
    return {
        "guardada": bool(linha and linha[0]),
        "danfe": bool(linha and linha[1]),
        # A 1ª impressão de quem despacha (Controle de Estoque e a coluna Imprimir do Pedidos).
        "impressa_em": _quando(linha[2]) if linha else None,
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
    # Só informação (a nota não vai para o Melhor Envio).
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


def _barrar_rs(envio: MelhorEnvioEnvio) -> None:
    """Nada pelos Correios para o RS: nem cota, nem vai ao carrinho, nem compra."""
    frase = fx.correios_rs(envio.servico_id, envio.destinatario)
    if frase:
        raise HTTPException(422, detail={"code": "correios_rs", "message": frase})


async def _pedido_preso(
    session: AsyncSession,
    numero: str,
    consequencia: str = "não dá para comprar nem imprimir a etiqueta",
) -> dict[str, str] | None:
    """O pedido está Cancelado ou em Aguardando cancelamento (a mesma lista que não deixa imprimir
    a etiqueta, routers/estoque.pedidos_que_nao_imprimem): {"code", "message"}. Assim, não vai ao
    carrinho, não compra, não imprime e a Amazon não é avisada; desistir (Cancelar) continua."""
    from app.routers import estoque

    preso = (await estoque.pedidos_que_nao_imprimem(session, [numero])).get(numero)
    if preso is None:
        return None
    return {
        "code": preso["code"],
        "message": f"O pedido {numero} está em “{preso['nome']}”: {consequencia}.",
    }


_AMAZON_NAO_AVISADA = "a Amazon não é avisada de que ele saiu"


async def _barrar_pedido_preso(session: AsyncSession, numero: str, *consequencia: str) -> None:
    preso = await _pedido_preso(session, numero, *consequencia)
    if preso:
        raise HTTPException(409, detail=preso)


async def _ja_tem_etiqueta(session: AsyncSession, envio: MelhorEnvioEnvio) -> str | None:
    """Por que comprar agora pode ser pagar à toa: o pedido já tem rastreio ou etiqueta que não é
    deste envio (comprada no Bling, por exemplo), ou quem dá a etiqueta é a plataforma. None = nada
    disso. Conferido na hora de pagar: a ficha aberta na tela pode ser de antes."""
    numero = envio.pedido_bling
    casos = await pedido_logistica._casos(session, [numero])
    rastreio = (casos[numero].rastreio or "").strip() if numero in casos else ""
    if rastreio and rastreio != envio.rastreio:
        return f"A Logística já tem o rastreio {rastreio} para este pedido."
    guardada = (await _etiqueta_davinci(session, numero))["guardada"]
    if guardada and envio.etiqueta_guardada_em is None:
        return "Já existe uma etiqueta guardada no DaVinci para este pedido."
    modo = (await pedido_logistica._envios(session, [numero], casos, ver_flex=False)).get(numero)
    if modo and modo.get("modo") and modo["modo"] != envio_modo.PROPRIO:
        return f"Este pedido não é de envio próprio ({modo.get('nome') or modo['modo']})."
    return None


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
        await _guardar_falha(session, envio, etapa, FALTA_LIGAR, quem)
        raise HTTPException(
            400, detail={"code": "melhor_envio_token_missing", "message": FALTA_LIGAR}
        ) from exc
    except me.MelhorEnvioApiError as exc:
        msg = fx.texto_da_falha(exc)
        if isinstance(exc, fx.SemRespostaError):
            msg += " Tente de novo."
        await _guardar_falha(session, envio, etapa, msg, quem)
        raise HTTPException(502, detail={"code": "melhor_envio_erro", "message": msg}) from exc
    except fx.EtapaError as exc:
        await _guardar_falha(session, envio, etapa, exc.message, quem)
        raise _erro_etapa(exc) from exc


@router.post("/{numero}/cotar")
async def cotar(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "cotar")
    _barrar_rs(envio)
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
    projetado, _aviso = fx.frete_projetado(pedido)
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
        fx.em_reais(cot.preco)
        + (f", {cot.prazo_dias} dia(s)" if cot.prazo_dias else "")
        + (f"; projetado {fx.em_reais(projetado)}" if projetado is not None else "; sem projetado"),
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
    _barrar_rs(envio)
    await _barrar_pedido_preso(session, numero)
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
        f"{protocolo or me_id}" + (f", {fx.em_reais(preco)}" if preco is not None else ""),
    )
    await session.commit()
    return await _detalhe(session, user, numero)


class ComprarIn(BaseModel):
    # O valor que a pessoa viu na confirmação; tem que ser o do carrinho (senão, 409).
    valor: Decimal
    # A pessoa leu que o pedido já tem etiqueta (ou não é de envio próprio) e vai pagar assim.
    mesmo_assim: bool = False


@router.post("/{numero}/comprar")
async def comprar(numero: Numero, body: ComprarIn, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "comprar", chave="comprar")
    _barrar_rs(envio)
    await _barrar_pedido_preso(session, numero)
    quem = _nome(user)
    a_pagar = fx.dec(envio.me_preco if envio.me_preco is not None else envio.frete_cotado)
    if a_pagar is None or fx.reais(body.valor) != fx.reais(a_pagar):
        raise HTTPException(
            409,
            detail={
                "code": "valor_mudou",
                "message": f"O valor a pagar é {fx.em_reais(a_pagar)}: "
                "confirme de novo com este valor.",
            },
        )
    autorizado, projetado = fx.dec(envio.frete_cotado), fx.dec(envio.frete_projetado)
    if (
        autorizado is not None
        and a_pagar > autorizado
        and (projetado is None or a_pagar > projetado)
        and not pode(user)["autorizar_acima"]
    ):
        # O carrinho saiu mais caro do que a cotação autorizada.
        raise HTTPException(
            409,
            detail={
                "code": "acima_do_autorizado",
                "message": f"A etiqueta ficou em {fx.em_reais(a_pagar)}, acima do frete autorizado "
                f"({fx.em_reais(autorizado)}): só o administrador compra.",
            },
        )
    if not body.mesmo_assim and (motivo := await _ja_tem_etiqueta(session, envio)):
        raise HTTPException(
            409,
            detail={
                "code": "ja_tem_etiqueta",
                "message": f"{motivo} Nada foi comprado. "
                "Clique de novo em Comprar só se quiser pagar esta etiqueta mesmo assim.",
            },
        )
    cli = await fx.cliente(session)
    if cli.ambiente != envio.ambiente:
        msg = f"O envio está no carrinho do {envio.ambiente} e o DaVinci está no {cli.ambiente}."
        raise HTTPException(409, detail={"code": "ambiente_trocou", "message": msg})
    compra_id, conferida = await _chamar(
        session, envio, "comprar", quem, cli.comprar_conferindo(envio.me_id)
    )
    _marcar_comprado(
        envio,
        quem,
        f"{fx.em_reais(a_pagar)} ({cli.ambiente})"
        + ("; a resposta falhou e o Melhor Envio confirmou que está paga" if conferida else ""),
        compra_id,
    )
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


def _marcar_comprado(
    envio: MelhorEnvioEnvio, quem: str, detalhe: str, compra_id: str | None = None
) -> None:
    envio.me_compra_id = compra_id
    envio.comprado_em, envio.comprado_por = fx.agora(), quem
    envio.status = fx.COMPRADO
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "comprado", quem, detalhe)


async def _gerar(
    session: AsyncSession, envio: MelhorEnvioEnvio, cli: fx.MelhorEnvioEtiquetas, quem: str
) -> None:
    await _chamar(session, envio, "gerar", quem, cli.gerar_conferindo(envio.me_id))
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
    """O link da etiqueta e, na mesma hora (14/12/2026):

    * o PDF guardado no DaVinci (`nf_etiqueta_arquivo`, como as outras etiquetas): o "Imprimir"
      junta a DANFE simplificada do Bling 104 quando ela já chegou;
    * o rastreio, se ainda não veio, e com ele o aviso à Amazon;
    * o pedido em Em digitação, para o pessoal imprimir (`pessoal` na resposta).

    Cada um é tentativa: falhando, fica escrito no envio e os botões continuam."""
    envio = await _envio_para(session, user, numero, "imprimir")
    await _barrar_pedido_preso(session, numero)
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
    envio = await _travar(session, numero)
    if envio is None:
        return await _detalhe(session, user, numero)
    guardada = await _guardar_etiqueta(session, envio, cli, quem, numero)
    if not envio.rastreio:
        await _buscar_rastreio(session, envio, cli, quem, numero)
    ambiente = envio.ambiente
    await session.commit()
    pessoal = await _mandar_para_o_pessoal(session, numero, ambiente, quem) if guardada else None
    return {**(await _detalhe(session, user, numero)), "pessoal": pessoal}


async def _situacao_de_agora(session: AsyncSession, numero: str) -> tuple[str, str]:
    """(o id, o nome) da situação do pedido no espelho do Bling."""
    linha = (
        await session.execute(
            select(BlingOrder.situacao, SituacaoBling.nome)
            .outerjoin(SituacaoBling, cast(SituacaoBling.id, Text) == BlingOrder.situacao)
            .where(BlingOrder.numero == numero, BlingOrder.situacao.is_distinct_from("excluido"))
            .order_by(BlingOrder.item_index)
            .limit(1)
        )
    ).first()
    sid = str(linha[0] or "").strip() if linha else ""
    return sid, (linha[1] if linha else None) or sid or "—"


async def _mandar_para_o_pessoal(
    session: AsyncSession, numero: str, ambiente: str, quem: str
) -> dict[str, Any] | None:
    """Com a etiqueta guardada, o pedido vai de Em aberto para Em digitação: é a situação que o põe
    no Controle de Estoque e no Pedidos para o pessoal imprimir (o mesmo fim das outras etiquetas,
    `nf._marcar_enviado_etiqueta`). Devolve {"mudou", "aviso"}; None no envio de teste (sandbox),
    que nunca mexe no pedido.

    Não vai: sem a DANFE simplificada (o pessoal imprimiria só a etiqueta, e o pacote sairia sem a
    nota) e com o pedido fora de Em aberto (quem o pôs lá sabe por quê). Uma falha aqui não desfaz
    nada: a etiqueta está guardada, e o "Imprimir de novo" tenta outra vez. Nenhuma linha do banco
    fica presa enquanto o Bling responde (o aviso dele relê o mesmo pedido)."""
    from app.routers import nf

    if ambiente != "producao":
        return None
    await nf._marcar_etiqueta(session, [numero], status_txt="ok", erro=None)
    await nf._resolver_comandos_etiqueta(session, [numero])
    await session.commit()
    situacao, nome = await _situacao_de_agora(session, numero)
    mudou, aviso = False, None
    if situacao in nf._SITUACOES_ENVIADO_ETIQUETA_STR:
        pass
    elif situacao != _EM_ABERTO:
        aviso = (
            f"O pedido está em “{nome}”, não em Em aberto: a situação não foi mudada. Para o "
            "pessoal imprimir, mude para Em digitação na coluna Situação."
        )
    elif not (await _etiqueta_davinci(session, numero))["danfe"]:
        aviso = (
            "A DANFE simplificada ainda não chegou ao DaVinci: o pedido continua em Em aberto, "
            "para o pacote não sair sem a nota. Quando ela chegar, clique em Imprimir de novo."
        )
    else:
        await nf._marcar_enviado_etiqueta(session, [numero])
        situacao, _nome_novo = await _situacao_de_agora(session, numero)
        mudou = situacao in nf._SITUACOES_ENVIADO_ETIQUETA_STR
        if not mudou:
            aviso = (
                "A etiqueta está guardada, mas o Bling não aceitou mudar o pedido para Em "
                "digitação agora. Clique em Imprimir de novo daqui a pouco."
            )
    await session.commit()
    if (mudou or aviso) and (envio := await _travar(session, numero)) is not None:
        if mudou:
            fx.registrar(envio, "em digitação", quem, "o pessoal já pode imprimir a etiqueta")
        else:
            fx.registrar(envio, "situação não mudada", quem, aviso)
        await session.commit()
    return {"mudou": mudou, "aviso": aviso}


async def _guardar_etiqueta(
    session: AsyncSession,
    envio: MelhorEnvioEnvio,
    cli: fx.MelhorEnvioEtiquetas,
    quem: str,
    numero: str,
) -> bool:
    """Baixa o PDF da etiqueta e grava na tabela das etiquetas do pedido, como veio do Melhor
    Envio (a etiqueta dos Correios não passa pela regra de visualização das etiquetas de
    marketplace). A DANFE que já estiver na linha (`nf_pdf`) fica."""
    try:
        pdf = await cli.baixar_pdf(envio.me_id)
    except (me.MelhorEnvioApiError, me.MelhorEnvioConfigError, httpx.HTTPError) as exc:
        detalhe = getattr(exc, "body", None) or type(exc).__name__
        fx.registrar(
            envio, "etiqueta não guardada", quem, f"use o link do Melhor Envio ({detalhe})"
        )
        logger.warning("melhor_envio_pdf_nao_guardado", pedido=numero, err=str(detalhe)[:200])
        return False
    nome = await nome_da_etiqueta(session, numero)  # M-1072: o nº do pedido na plataforma
    row = (
        await session.execute(
            select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == numero)
        )
    ).scalar_one_or_none()
    if row is None:
        row = NfEtiquetaArquivo(pedido_bling=numero)
        session.add(row)
    row.filename = nome
    row.content_type = "application/pdf"
    row.size_bytes = len(pdf)
    row.blob = pdf
    row.rastreio_impresso = None
    envio.etiqueta_guardada_em = fx.agora()
    envio.etiqueta_sha256 = hashlib.sha256(pdf).hexdigest()
    fx.registrar(
        envio,
        "etiqueta guardada",
        quem,
        "com a DANFE simplificada" if row.nf_pdf else "a DANFE simplificada ainda não chegou",
    )
    await session.flush()
    return True


async def _buscar_rastreio(
    session: AsyncSession,
    envio: MelhorEnvioEnvio,
    cli: fx.MelhorEnvioEtiquetas,
    quem: str,
    numero: str,
    *,
    falha_levanta: bool = False,
) -> bool:
    """O rastreio dos Correios do envio: gravado no envio e na Logística do pedido e, no pedido da
    Amazon, o aviso de que saiu. Sem o código dos Correios ainda → mensagem no envio."""
    try:
        resposta = await _chamar(session, envio, "rastreio", quem, cli.rastrear(envio.me_id))
    except HTTPException:
        if falha_levanta:
            raise
        return False
    r = fx.ler_por_envio(resposta, envio.me_id)
    codigo = fx.codigo_correios(r)
    if not codigo:
        envio.erro, envio.erro_etapa = (
            "O Melhor Envio ainda não tem o rastreio dos Correios deste envio.",
            "rastreio",
        )
        return False
    envio.rastreio, envio.rastreio_em = codigo, fx.agora()
    envio.status = fx.POSTADO
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "rastreio", quem, codigo)
    # O rastreio volta para o pedido: o caso da Logística (o painel "Envio do pedido" mostra), só
    # quando ele ainda não tem um (o que a Logística já tem não é trocado).
    casos = await pedido_logistica._casos(session, [numero])
    caso = casos.get(numero)
    if caso is not None and not (caso.rastreio or "").strip():
        caso.rastreio = codigo
        fx.registrar(envio, "rastreio no pedido", quem, "gravado na Logística do pedido")
    elif caso is not None and (caso.rastreio or "").strip() != codigo:
        fx.registrar(
            envio, "rastreio no pedido", quem, f"a Logística já tinha {caso.rastreio}: não trocado"
        )
    await session.flush()
    pedido = await fx.ler_pedido(session, numero)
    if pedido is not None and _eh_amazon(pedido):
        await _avisar_amazon(session, envio, pedido, quem, (caso.conta if caso else None))
    return True


async def _cliente_amazon(session: AsyncSession, conta: str | None) -> Any | None:
    """O cliente SP-API da conta (a integração Amazon com o mesmo nome). Os testes trocam."""
    from app.services.logistica_amazon import _amazon_integration_for_conta, _build_amazon_client

    integ = await _amazon_integration_for_conta(session, conta)
    if integ is None or integ.archived_at is not None:
        return None
    return _build_amazon_client(session, integ)


async def _avisar_amazon(
    session: AsyncSession,
    envio: MelhorEnvioEnvio,
    pedido: fx.Pedido,
    quem: str,
    conta: str | None = None,
) -> None:
    """Avisa a Amazon de que o pedido saiu (Correios, SEDEX, o rastreio). Nunca levanta: o
    resultado fica no envio (`amazon_aviso`) e no histórico."""
    if envio.amazon_avisado_em is not None or not envio.rastreio:
        return
    ok, motivo = amz.liberado()
    if ok and envio.ambiente != "producao":
        ok, motivo = False, "Envio de teste (sandbox): a Amazon não é avisada."
    preso = await _pedido_preso(session, envio.pedido_bling, _AMAZON_NAO_AVISADA)
    if preso:
        ok, motivo = False, preso["message"]
    aviso: amz.Aviso | None = None
    if ok:
        conta = conta or pedido.conta
        try:
            client = await _cliente_amazon(session, conta)
        except Exception as exc:  # noqa: BLE001 — credencial quebrada não derruba a etiqueta
            logger.warning("melhor_envio_amazon_sem_cliente", conta=conta, err=str(exc)[:200])
            client = None
        if client is None:
            motivo = f"A conta {conta or '?'} não tem a integração da Amazon no DaVinci."
        else:
            aviso = await amz.avisar(
                client,
                pedido.pedido_marketplace or "",
                envio.rastreio,
                envio.rastreio_em or fx.agora(),
            )
            motivo = aviso.mensagem
    if aviso is not None and aviso.ok:
        envio.amazon_avisado_em = fx.agora()
        fx.registrar(envio, "Amazon avisada", quem, motivo)
    else:
        fx.registrar(envio, "Amazon não avisada", quem, motivo)
    envio.amazon_aviso = motivo
    await session.flush()


@router.post("/{numero}/rastreio")
async def rastreio(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "rastreio")
    quem = _nome(user)
    cli = await fx.cliente(session)
    if envio.rastreio:
        # Já tem: só tenta de novo o aviso à Amazon que ficou para trás.
        pedido = await fx.ler_pedido(session, numero)
        if pedido is not None and _eh_amazon(pedido):
            caso = (await pedido_logistica._casos(session, [numero])).get(numero)
            await _avisar_amazon(session, envio, pedido, quem, caso.conta if caso else None)
    else:
        await _buscar_rastreio(session, envio, cli, quem, numero, falha_levanta=True)
    await session.commit()
    return await _detalhe(session, user, numero)


@router.post("/{numero}/avisar-amazon")
async def avisar_amazon(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    """De novo o aviso à Amazon que não foi (Amazon fora do ar, conta sem integração…)."""
    _exigir(user, "editar")
    await _na_cerca(session, user, numero)
    envio = await _travar(session, numero)
    pedido = await _pedido_ou_404(session, numero)
    if (
        envio is None
        or not envio.rastreio
        or envio.status == fx.CANCELADO
        or not _eh_amazon(pedido)
    ):
        raise HTTPException(
            409,
            detail={
                "code": "sem_aviso",
                "message": "Só pedido da Amazon com o rastreio dos Correios é avisado.",
            },
        )
    await _barrar_pedido_preso(session, numero, _AMAZON_NAO_AVISADA)
    caso = (await pedido_logistica._casos(session, [numero])).get(numero)
    await _avisar_amazon(session, envio, pedido, _nome(user), caso.conta if caso else None)
    await session.commit()
    return await _detalhe(session, user, numero)


@router.get("/{numero}/etiqueta")
async def etiqueta(numero: Numero, request: Request, session: Sessao, user: Quem) -> Response:
    """A etiqueta guardada + a DANFE simplificada, juntas como no Controle de Estoque (a mesma
    montagem, `estoque._pdf_para_impressao`). Abrir por aqui NÃO carimba a 1ª impressão: quem
    imprime é o pessoal, no Controle de Estoque ou no Pedidos (Eduardo, 14/12/2026), e o pedido
    marcado como "impresso" sumiria do filtro "não impressa" deles. Pedido em Aguardando
    cancelamento ou Cancelado não imprime."""
    from app.routers import estoque
    from app.services.nf_etiqueta_itens import itens_para_declaracao, plataformas_dos_pedidos

    await _na_cerca(session, user, numero)
    preso = (await estoque.pedidos_que_nao_imprimem(session, [numero])).get(numero)
    if preso:
        frase = estoque._frase_nao_imprime(numero, preso)
        if "text/html" in (request.headers.get("accept") or ""):
            return estoque._pagina_da_recusa(frase)
        raise HTTPException(409, detail={"code": preso["code"], "message": frase})
    row = (
        await session.execute(
            select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == numero)
        )
    ).scalar_one_or_none()
    if row is None or not row.blob:
        raise HTTPException(
            404,
            detail={
                "code": "nf_etiqueta_nao_encontrada",
                "message": "A etiqueta ainda não está guardada no DaVinci.",
            },
        )
    itens = (await itens_para_declaracao(session, [numero], origem="impressao")).get(numero)
    plataforma = (await plataformas_dos_pedidos(session, [numero], origem="impressao")).get(numero)
    conteudo = estoque._pdf_para_impressao(row, itens, plataforma=plataforma)
    return Response(
        content=conteudo,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{row.filename}"',
            "Cache-Control": "no-store, must-revalidate",
        },
    )


class CancelarIn(BaseModel):
    motivo: str = Field(default="", max_length=200)


async def _tirar_do_carrinho(
    session: AsyncSession, envio: MelhorEnvioEnvio, cli: fx.MelhorEnvioEtiquetas, quem: str
) -> None:
    """Antes de tirar do carrinho, pergunta ao Melhor Envio se a etiqueta não está paga (uma
    compra cuja resposta se perdeu): cancelar aqui uma etiqueta paga deixaria comprar outra."""
    visto = await cli.situacao(envio.me_id)
    if visto.paga and not visto.cancelada:
        _marcar_comprado(envio, quem, "o Melhor Envio mostra esta etiqueta paga")
        await session.commit()
        raise HTTPException(
            409,
            detail={
                "code": "ja_comprada",
                "message": "Esta etiqueta já está paga no Melhor Envio: o envio passou para "
                "“Comprado”. Para desistir, clique em Cancelar de novo (pede o estorno).",
            },
        )
    if visto.cancelada:
        return
    if visto.paga is None and visto.existe is not False:
        # Sem saber se está paga, nunca: a marca da compra sem resposta pode nem ter sido gravada
        # (o servidor reiniciou no meio da compra).
        raise HTTPException(
            409,
            detail={
                "code": "compra_incerta",
                "message": "O Melhor Envio não disse se esta etiqueta já foi paga: tente cancelar "
                "daqui a pouco.",
            },
        )
    try:
        await cli.tirar_do_carrinho(envio.me_id)
    except me.MelhorEnvioApiError as exc:
        # Alguém já tirou do carrinho no site do Melhor Envio: nada a fazer lá.
        if visto.existe is False and exc.status in (400, 404):
            return
        await _chamar(session, envio, "cancelar", quem, _levantar(exc))


async def _levantar(exc: Exception) -> None:
    raise exc


_RETIRADA = "a etiqueta cancelada não imprime mais"


async def _recolher_a_etiqueta(
    session: AsyncSession, envio: MelhorEnvioEnvio, numero: str, quem: str
) -> None:
    """Depois de cancelada no Melhor Envio: a etiqueta que este envio guardou sai do DaVinci (a
    DANFE fica) e o rastreio dela sai da Logística, para ninguém imprimir nem seguir a que não vale
    mais. A etiqueta de outra origem que subiu depois (a mesma linha, o mesmo nome: routers/nf.py)
    fica: só sai o PDF igual ao que este envio guardou."""
    if envio.etiqueta_guardada_em is not None:
        row = (
            await session.execute(
                select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == numero)
            )
        ).scalar_one_or_none()
        if row is not None and row.blob:
            if hashlib.sha256(row.blob).hexdigest() != envio.etiqueta_sha256:
                fx.registrar(
                    envio, "etiqueta mantida", quem, "a guardada no DaVinci não é a deste envio"
                )
            elif row.nf_pdf or row.nf_caixa_pdf:
                # Como fica a linha que só tem a DANFE (routers/nf.py, subir_etiqueta_nf).
                row.blob, row.size_bytes, row.impressa_em = b"", 0, None
                fx.registrar(envio, "etiqueta retirada", quem, _RETIRADA)
            else:
                await session.delete(row)
                fx.registrar(envio, "etiqueta retirada", quem, _RETIRADA)
    if envio.rastreio:
        caso = (await pedido_logistica._casos(session, [numero])).get(numero)
        if caso is not None and (caso.rastreio or "").strip() == envio.rastreio:
            caso.rastreio = None
            fx.registrar(envio, "rastreio retirado", quem, f"{envio.rastreio} saiu da Logística")


@router.post("/{numero}/cancelar")
async def cancelar(numero: Numero, body: CancelarIn, session: Sessao, user: Quem) -> dict[str, Any]:
    envio = await _envio_para(session, user, numero, "cancelar", chave="excluir")
    quem = _nome(user)
    if envio.me_id and envio.status == fx.NO_CARRINHO:
        cli = await fx.cliente(session)
        await _tirar_do_carrinho(session, envio, cli, quem)
        detalhe = "tirado do carrinho do Melhor Envio"
    elif envio.me_id and fx.ORDEM.get(envio.status, 0) >= fx.ORDEM[fx.COMPRADO]:
        cli = await fx.cliente(session)
        await _chamar(
            session,
            envio,
            "cancelar",
            quem,
            cli.cancelar_conferindo(envio.me_id, body.motivo or "Cancelado no DaVinci"),
        )
        detalhe = "cancelado no Melhor Envio (o valor volta para a carteira em até 12 h)"
        await _recolher_a_etiqueta(session, envio, numero, quem)
    else:
        detalhe = "cancelado no DaVinci (nada no Melhor Envio)"
    envio.status = fx.CANCELADO
    envio.cancelado_em, envio.cancelado_por = fx.agora(), quem
    envio.erro = envio.erro_etapa = None
    fx.registrar(envio, "cancelado", quem, (body.motivo + " · " if body.motivo else "") + detalhe)
    await session.commit()
    return await _detalhe(session, user, numero)
