"""Pedidos 2 › Etiqueta, Impressão, Horário de corte e os vídeos do pedido (08/12/2026).

Pedido do Marco: "na aba de pedidos faremos igual essa parte no controle de estoque:
adicionaremos as colunas de etiqueta, impressão, o horário de corte da plataforma que está ali em
conta, e também coluna de vídeo envio e vídeo devolução". O Controle de Estoque e a Devolução
seguem como estão; o Pedidos 2 só LÊ o que eles já guardam, uma vez por página da lista:

  POST /api/pedidos-venda/expedicao   {"numeros": ["313138", …]}   (até 200)
       → 200 {"pedidos": {numero: {
             "etiqueta_em"      quando a etiqueta ficou pronta (a coluna "Etiqueta" do Controle
                                de Estoque: `nf_etiqueta_arquivo.created_at`, só com o arquivo)
             "impressa_em"      a 1ª impressão dela (a coluna "Impressão": `impressa_em`)
             "nf_caixa"         a impressão leva também a nota que vai DENTRO DA CAIXA (a última
                                página), como a tela de lá avisa no botão Imprimir
             "compartilhado"    o pedido sai de mais de um armazém (itens de tags diferentes): a
                                tela pede a confirmação "estoque compartilhado" antes de imprimir
             "restrita"         (10/12/2026) a pessoa não imprime esta etiqueta: algum item do
                                pacote é de outro armazém ou de outra equipe (a regra da rota da
                                etiqueta); a tela esconde o Imprimir. Administrador: sempre false
             "nao_imprime"      (11/12/2026) {"code", "situacao", "nome"} quando a etiqueta não
                                imprime para ninguém pela situação do pedido: Aguardando
                                cancelamento (83955) ou Cancelado (12) (`bling_orders.situacao`,
                                a mesma regra e a mesma leitura das rotas de impressão, que
                                recusam com 409); a tela mostra o nome no lugar do Imprimir e o
                                tira das marcadas. Senão null
             "corte"            o "despachar até" da plataforma (o "envio dd/mm hh:mm" embaixo
                                da Conta: `bling_orders.marketplace_ship_deadline`)
             "corte_agenda"     {"vendido_ate", "envie_ate"} quando o prazo saiu da agenda da
                                conta no Mercado Livre (a dica de lá), senão null
             "a_enviar"         o pedido ainda não saiu (Em aberto ou com a etiqueta pronta):
                                só nesses o horário vencido é atraso
             "video_envio"      {"link", "em", "por", "origem"}: o vídeo da embalagem. Primeiro
                                o do botão "Vídeo" do Controle de Estoque
                                (`estoque_pedido_video`); sem ele, o que a Devolução guarda (a
                                resposta ao pedido de vídeo, depois o "Link envio" do lançamento)
             "video_devolucao"  {"link"}: o vídeo da abertura do pacote que voltou (o "Vídeo da
                                abertura" da Devolução: `devolutions.link_abertura`)
             "devolucao_em"     (M-836, 13/12/2026) quando a devolução por peça foi salva pela
                                janela "Devolução do pedido N" (a 1ª peça gravada; serviço da
                                parte B, `devolucao_pecas.devolucao_em_dos_pedidos`), senão null
       }}, "pode_iniciar": bool} só com os números que têm algum desses dados. As horas vão em ISO
       (UTC). `pode_iniciar` (M-836): a pessoa pode mudar a situação do pedido
       (`troca.pode_escrever`, a régua do POST .../situacao e do Salvar da devolução) e tem o
       Pedidos inteiro: a coluna Devolução mostra o botão "Iniciar" (o servidor decide; a tela não).

Quem pode: quem lê os pedidos (`deps.erp.require_pedidos_ler`): o Pedidos 2 inteiro ou, desde
09/12/2026, o de consulta dos grupos (a permissão `erp_pedidos`), que só recebe os pedidos da cerca
dele (services/pedidos_consulta.numeros_na_cerca: tags de estoque e lojas da equipe; os outros
números saem da resposta como se não tivessem dado nenhum). SÓ LEITURA, SÓ BANCO: nenhuma
chamada de fora e nenhuma consulta por pedido (cada tabela é lida uma vez, com os números da
página). Salvar o vídeo e pedir vídeo continuam nas telas de origem. O número é o do pedido no
sistema (`bling_orders.numero`, só dígitos).

Imprimir (Marco, 08/12/2026: "tem que permitir eles de imprimirem aqui então, como é lá, porque
agora aqui que teremos esse controle"): o Pedidos 2 imprime pelas MESMAS rotas do Controle de
Estoque (`GET /api/estoque/pedidos/{numero}/etiqueta` e `POST /api/estoque/pedidos/etiquetas`): o
mesmo PDF, o mesmo carimbo da 1ª impressão e a mesma cerca de equipe. Daqui saem só os dois avisos
que a tela de lá dá antes (`nf_caixa`, `compartilhado`).

11/12/2026 (Eduardo, comparando com o Controle de Estoque › Pedidos): o menu Data da tela filtra
também pelo DIA DO ENVIO (`bling_orders.em_andamento_data`, o dia que a tela antiga usa). O ERP
não tem esse dia; quem lê a lista direto nele (o administrador) pede aqui os números do período,
logo antes de cada leitura da lista e do Excel, e os manda no filtro `enviados`:

  POST /api/pedidos-venda/enviados   {"de": "AAAA-MM-DD" | null, "ate": "AAAA-MM-DD" | null}
       → 200 {"de": "AAAA-MM-DD", "ate": "AAAA-MM-DD" | null, "numeros": ["313138", …]}
       um número por pedido, em ordem. Sem `ate` = sem teto; sem `de` = os 180 dias até o `ate`.
       422 filtro_invalido "Dia do envio: escolha um período de até 180 dias."

15/12/2026 (M-910): o Filtrar de Vídeo envio, Vídeo devolução e Devolução vale na lista INTEIRA, e
a /expedicao só lê a página. Os números de todos os pedidos com cada dado, com as mesmas fontes e a
mesma régua das células:

  POST /api/pedidos-venda/expedicao/numeros   (sem corpo)
       → 200 {"video_envio": ["313138", …], "video_devolucao": […], "devolucao": […]}
       números do sistema, em ordem. A coluna fechada pelo grupo vem vazia.

As duas SÓ para o Pedidos inteiro (`deps.erp.require_erp_pedidos`, o administrador liberado; 403
erp_sem_acesso para os outros): a resposta NÃO passa pela cerca de ninguém. Quem só consulta nunca
chama essas rotas (elas não estão em static/nivel.js): no dia do envio, manda
`data_por: "envio"` para /api/pedidos-consulta/lista e o servidor faz a troca sem os números saírem
dele (services/pedidos_consulta.filtros_da_tela). Só leitura, só banco.

17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o Filtrar
do Vídeo envio, do Vídeo devolução e da Devolução também para quem só consulta, do mesmo jeito: a
tela manda só a escolha e o servidor lê os números aqui (`numeros_de_todos`, a mesma conta da rota
/expedicao/numeros) dentro de /api/pedidos-consulta/lista, sem eles saírem dele. E a /expedicao
deixa de mandar a quem só consulta o dado da coluna que os grupos dela fecham (nem o pedido que só
tinha esse dado vem).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos, require_pedidos_ler
from app.models import (
    BlingOrder,
    DevolucaoRastreio,
    Devolution,
    EstoquePedidoVideo,
    NfEtiquetaArquivo,
    User,
)
from app.services import (
    acesso_colunas,
    devolucao_pecas,
    erp_acesso,
    ml_agenda_envio,
    pedido_armazem,
    pedidos_consulta,
)
from app.services.bling_situacoes import SITUACAO_EM_ABERTO, SITUACOES_ENVIADO_ETIQUETA_STR
from app.services.quem_fez import nome_ou_traco
from app.services.sku_tags import classify_sku_tag, z_do_centro

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])
logger = structlog.get_logger()

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_pedidos_ler)]
# O Pedidos inteiro (o administrador liberado): para o que não passa pela cerca de ninguém.
QuemInteiro = Annotated[User, Depends(require_erp_pedidos)]
MAX_NUMEROS = 200
_NUMERO = re.compile(r"[0-9]{1,20}")
_LINK = re.compile(r"https?://\S+", re.IGNORECASE)
# Ainda não saiu: Em aberto (6) e a etiqueta pronta (21; 83965 é a de antes).
_A_ENVIAR = frozenset({str(SITUACAO_EM_ABERTO), *SITUACOES_ENVIADO_ETIQUETA_STR})
ORIGEM_ESTOQUE = "controle_estoque"
ORIGEM_DEVOLUCAO = "devolucao"
# As colunas cujo Filtrar lê os números da lista inteira (M-910), na ordem da resposta.
COLUNAS_DE_TODOS = ("video_envio", "video_devolucao", "devolucao")


class ExpedicaoIn(BaseModel):
    numeros: list[str] = Field(..., max_length=MAX_NUMEROS)


class EnviadosIn(BaseModel):
    de: date | None = None
    ate: date | None = None


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


def _link(valor: str | None) -> str | None:
    """Só endereço http(s) vira link na tela ("ok", "feito" e afins ficam de fora)."""
    v = (valor or "").strip()
    return v if _LINK.fullmatch(v) else None


async def _etiquetas(session: AsyncSession, numeros: list[str]) -> dict[str, dict[str, Any]]:
    linhas = (
        await session.execute(
            select(
                NfEtiquetaArquivo.pedido_bling,
                NfEtiquetaArquivo.created_at,
                NfEtiquetaArquivo.impressa_em,
                (func.coalesce(func.length(NfEtiquetaArquivo.nf_caixa_pdf), 0) > 0).label(
                    "tem_nf_caixa"
                ),
            ).where(
                NfEtiquetaArquivo.pedido_bling.in_(numeros),
                # A linha só com a nota (arquivo vazio) não é etiqueta: o Controle de Estoque
                # também não mostra hora para ela.
                func.length(NfEtiquetaArquivo.blob) > 0,
            )
        )
    ).all()
    return {
        r.pedido_bling: {
            "etiqueta_em": _iso(r.created_at),
            "impressa_em": _iso(r.impressa_em),
            "nf_caixa": bool(r.tem_nf_caixa),
        }
        for r in linhas
    }


async def _cortes(
    session: AsyncSession, numeros: list[str]
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """(o prazo de despacho e se o pedido ainda está por sair, os pedidos que saem de mais de um
    armazém). O espelho tem uma linha por item."""
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.bling_id,
                BlingOrder.situacao,
                BlingOrder.marketplace_ship_deadline,
                # com o armazém que a reserva escolheu para o item que chegou sem ele no código
                pedido_armazem.codigo_de_saida_sql(),
            )
            .where(BlingOrder.numero.in_(numeros))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    por_numero: dict[str, dict[str, Any]] = {}
    # A mesma conta do Controle de Estoque: itens com tags de armazém diferentes, o pedido inteiro.
    do_centro = await z_do_centro(session) if linhas else {}
    tags: dict[str, set[str]] = {}
    for numero, bling_id, situacao, prazo, sku in linhas:
        numero = str(numero).strip()
        atual = por_numero.setdefault(
            numero, {"bling_id": bling_id, "situacao": situacao, "prazo": None}
        )
        if atual["prazo"] is None and prazo is not None:
            atual["prazo"], atual["bling_id"] = prazo, bling_id or atual["bling_id"]
        tag = classify_sku_tag(sku, do_centro)
        if tag:
            tags.setdefault(numero, set()).add(tag)
    compartilhados = {n for n, ts in tags.items() if len(ts) >= 2}
    com_prazo = {n: d for n, d in por_numero.items() if d["prazo"] is not None}
    # A dica da agenda é só texto: num SAVEPOINT, e qualquer falha fica sem dica.
    agenda: dict[int, dict[str, str]] = {}
    try:
        async with session.begin_nested():
            agenda = await ml_agenda_envio.dicas_dos_prazos(
                session, {d["bling_id"]: d["prazo"] for d in com_prazo.values() if d["bling_id"]}
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_expedicao_dica_agenda_falhou", err=type(e).__name__)
    cortes = {
        n: {
            "corte": _iso(d["prazo"]),
            "corte_agenda": agenda.get(int(d["bling_id"])) if d["bling_id"] else None,
            "a_enviar": str(d["situacao"] or "").strip() in _A_ENVIAR,
        }
        for n, d in com_prazo.items()
    }
    return cortes, compartilhados


async def _videos(
    session: AsyncSession, numeros: list[str] | None
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """(vídeo do envio, vídeo da devolução) de cada pedido que tem um. `numeros` None = todos os
    pedidos (M-910)."""

    def destes(coluna: Any) -> list[Any]:
        return [] if numeros is None else [coluna.in_(numeros)]

    envio: dict[str, dict[str, Any]] = {}
    devolucao: dict[str, dict[str, Any]] = {}
    estoque = (
        await session.execute(
            select(EstoquePedidoVideo, User.id, User.name)
            .join(User, User.id == EstoquePedidoVideo.salvo_por, isouter=True)
            .where(*destes(EstoquePedidoVideo.pedido_bling))
        )
    ).all()
    for video, quem, nome in estoque:
        link = _link(video.link)
        if link:
            envio[video.pedido_bling] = {
                "link": link,
                "em": _iso(video.updated_at),
                "por": nome_ou_traco(nome) if quem else None,
                "origem": ORIGEM_ESTOQUE,
            }
    respostas = (
        await session.execute(
            select(
                DevolucaoRastreio.pedido_bling,
                DevolucaoRastreio.video_link,
                DevolucaoRastreio.video_enviado_em,
            ).where(
                *destes(DevolucaoRastreio.pedido_bling),
                DevolucaoRastreio.video_link.isnot(None),
            )
        )
    ).all()
    for numero, video_link, enviado_em in respostas:
        link = _link(video_link)
        if link and numero not in envio:
            envio[numero] = {
                "link": link,
                "em": _iso(enviado_em),
                "por": None,
                "origem": ORIGEM_DEVOLUCAO,
            }
    # Os lançamentos, do mais antigo para o mais novo: o primeiro link de cada pedido fica (a
    # janela da Devolução mostra o mesmo: "vale pro pedido inteiro").
    lancamentos = (
        await session.execute(
            select(Devolution.pedido_bling, Devolution.link_envio, Devolution.link_abertura)
            .where(
                *destes(Devolution.pedido_bling),
                or_(Devolution.link_envio.isnot(None), Devolution.link_abertura.isnot(None)),
            )
            .order_by(Devolution.created_at)
        )
    ).all()
    for numero, link_envio, link_abertura in lancamentos:
        numero = (numero or "").strip()
        colado = _link(link_envio)
        if colado and numero not in envio:
            envio[numero] = {"link": colado, "em": None, "por": None, "origem": ORIGEM_DEVOLUCAO}
        abertura = _link(link_abertura)
        if abertura and numero not in devolucao:
            devolucao[numero] = {"link": abertura}
    return envio, devolucao


@router.post("/expedicao")
async def expedicao_dos_pedidos(body: ExpedicaoIn, session: Sessao, user: Quem) -> dict[str, Any]:
    numeros = sorted({n.strip() for n in body.numeros if _NUMERO.fullmatch(n.strip())})
    # M-836: o "Iniciar" da coluna Devolução para quem salva a janela: o Pedidos inteiro que pode
    # mudar a situação e, desde 17/12/2026 ("o grupo dela no caso"), quem tem Devoluções "editar"
    # nos grupos (pedidos_consulta.faz_devolucao); os outros veem a data ou "—".
    pode_iniciar = pedidos_consulta.faz_devolucao(user)
    if numeros and not erp_acesso.liberado(user):
        # 17/12/2026: só lê (as colunas da lista): quem faz a devolução pelos grupos, com a tag só
        # nas situações do envio (como a lista).
        numeros = await pedidos_consulta.numeros_na_cerca(
            session, user, numeros, para_devolucao=True, sem_tag_de_quem_devolve=True
        )
    if not numeros:
        return {"pedidos": {}, "pode_iniciar": pode_iniciar}
    etiquetas = await _etiquetas(session, numeros)
    cortes, compartilhados = await _cortes(session, numeros)
    envio, devolucao = await _videos(session, numeros)
    salvas = await devolucao_pecas.devolucao_em_dos_pedidos(session, numeros)
    if not erp_acesso.liberado(user):
        # 17/12/2026: a coluna que os grupos da pessoa fecham não vem, nem diz que o pedido tem o
        # dado (o pedido que só tinha ele sai da resposta, como os outros sem dado nenhum).
        fechadas = acesso_colunas.ocultas(user, "pedidos")
        envio = {} if "video_envio" in fechadas else envio
        devolucao = {} if "video_devolucao" in fechadas else devolucao
        salvas = {} if "devolucao" in fechadas else salvas
    # 10/12/2026: o pedido cuja etiqueta a pessoa não imprime (algum item de outro armazém ou de
    # outra equipe; a rota da etiqueta recusa com 403): a tela esconde o Imprimir, como o
    # Controle de Estoque (etiqueta_restrita).
    from app.routers.estoque import pacotes_fora_da_cerca, pedidos_que_nao_imprimem

    # 17/12/2026: aqui a tag SEGUE valendo, também para quem faz a devolução pelos grupos (que vê o
    # pedido de outra tag fora do envio, pedidos_consulta.tags_dos_pedidos): imprimir a etiqueta é
    # do armazém (o estoque), e a rota da etiqueta no Controle de Estoque continua com a tag.
    restritos: set[str] = set()
    if not erp_acesso.liberado(user):
        restritos = set(await pacotes_fora_da_cerca(session, user, numeros))
    # 11/12/2026 (Eduardo: "quando o pedido estiver em aguardando cancelamento, não pode aparecer
    # para imprimir etiqueta"): para todo mundo, administrador também.
    sem_impressao = await pedidos_que_nao_imprimem(session, numeros)
    pedidos: dict[str, dict[str, Any]] = {}
    for numero in numeros:
        if not (
            numero in etiquetas
            or numero in cortes
            or numero in envio
            or numero in devolucao
            or numero in salvas
        ):
            continue
        pedidos[numero] = {
            "etiqueta_em": None,
            "impressa_em": None,
            "nf_caixa": False,
            "compartilhado": numero in compartilhados,
            "restrita": numero in restritos,
            "nao_imprime": sem_impressao.get(numero),
            "corte": None,
            "corte_agenda": None,
            "a_enviar": False,
            **etiquetas.get(numero, {}),
            **cortes.get(numero, {}),
            "video_envio": envio.get(numero),
            "video_devolucao": devolucao.get(numero),
            "devolucao_em": salvas.get(numero),
        }
    return {"pedidos": pedidos, "pode_iniciar": pode_iniciar}


async def numeros_de_todos(session: AsyncSession, colunas: Iterable[str]) -> dict[str, list[str]]:
    """M-910: os pedidos com vídeo de envio, com vídeo de devolução e com devolução salva, só das
    `colunas` pedidas (das COLUNAS_DE_TODOS), com as fontes e a régua das células. Um número que
    não é do sistema não chega a célula nenhuma: fica fora. SEM cerca: quem chama não deixa os
    números saírem para quem só consulta (17/12/2026: services/pedidos_consulta os manda ao ERP,
    que cerca antes de filtrar e de contar)."""
    pedidas = set(colunas)
    achados: dict[str, Any] = {}
    if pedidas & {"video_envio", "video_devolucao"}:
        achados["video_envio"], achados["video_devolucao"] = await _videos(session, None)
    if "devolucao" in pedidas:
        achados["devolucao"] = await devolucao_pecas.devolucao_em_dos_pedidos(session, None)
    return {
        coluna: sorted(
            {n for cru in achados[coluna] if _NUMERO.fullmatch(n := (cru or "").strip())}
        )
        for coluna in COLUNAS_DE_TODOS
        if coluna in pedidas
    }


@router.post("/expedicao/numeros")
async def numeros_da_lista_inteira(session: Sessao, user: QuemInteiro) -> dict[str, list[str]]:
    """M-910: os números de `numeros_de_todos` para o Filtrar dessas colunas. A coluna fechada
    pelo grupo vem vazia (e nem é lida)."""
    fechadas = acesso_colunas.ocultas(user, "pedidos")
    achados = await numeros_de_todos(session, (c for c in COLUNAS_DE_TODOS if c not in fechadas))
    return {coluna: achados.get(coluna, []) for coluna in COLUNAS_DE_TODOS}


@router.post("/enviados")
async def enviados_no_periodo(
    body: EnviadosIn, session: Sessao, _user: QuemInteiro
) -> dict[str, Any]:
    """Os números dos pedidos com o dia do envio no período (o filtro Data > "Dia do envio" de
    quem lê a lista direto no ERP)."""
    try:
        de, ate = pedidos_consulta.periodo_do_envio(body.de, body.ate)
        numeros = await pedidos_consulta.numeros_enviados(session, de, ate)
    except pedidos_consulta.FiltroInvalidoError as e:
        raise HTTPException(422, detail={"code": "filtro_invalido", "message": str(e)}) from None
    return {"de": de.isoformat(), "ate": ate.isoformat() if ate else None, "numeros": numeros}
