"""Operação › Pedidos para quem não é administrador (09/12/2026, Marco) — só leitura.

Pedido do Marco (08 e 09/12/2026, os grupos de Cadastros › Usuários grupos): "o pessoal de estoque
será do grupo de estoque (...) ao invés de controle de estoque (...) pedidos também poderá ver, na
aba de usuários escolhendo as tabelas que poderão ser vistas por ele". A tela é a mesma de
Operação › Pedidos (a do ERP); quem não é administrador a abre pela permissão `erp_pedidos`
(services/erp_acesso.ve_pedidos) e lê os pedidos POR AQUI, nunca direto no ERP (o Caddy só deixa
os administradores chegarem em /api/erp-local/*).

A cerca é a do Controle de Estoque › Pedidos (routers/estoque.py), que esta tela vai substituir:
  - as tags de estoque da pessoa (`_tags_pedidos`: o gerente de etiquetas vê todas; sem tag
    nenhuma, 403 no_stock_tag): o pedido entra com UM código das tags dela;
  - as lojas da equipe de vendas dela (`users.sales_teams`), por cima da tag; sem equipe, todas.
Quem aplica é o ERP (store_sales_filtros.within, o campo `cerca` do corpo), ANTES dos filtros, da
busca pelo número inteiro e da página: o total e as páginas já saem cercados. O `cerca` que vier
do navegador é jogado fora; o daqui é sempre o da pessoa.

As colunas que os grupos dela fecham (services/acesso_colunas, tabela "pedidos") somem da tela;
Cliente, CEP e Total também saem da resposta, e o filtro Total (M-908) sai do corpo de quem tem a
coluna Total fechada.

11/12/2026 (Eduardo: "Sim, travar nas 3"): o pessoal de armazém (o operador de estoque com o
Layout travado) lê só os pedidos nas situações de trabalho do armazém
(erp_acesso.SITUACOES_DO_ARMAZEM: Em aberto, Em digitação e Em andamento).

11/12/2026 (Eduardo, comparando com o Controle de Estoque › Pedidos: 51 pedidos lá, 18 aqui, com
as mesmas datas): a tela antiga filtra pelo DIA DO ENVIO (`bling_orders.em_andamento_data`: o dia
da etiqueta, recarimbado quando o pedido sai) e esta, pelo dia da compra. O menu Data ganhou a
escolha. O dia do envio mora aqui no DaVinci, não no ERP: com `data_por: "envio"` no corpo, o
`data_de`/`data_ate` viram os números dos pedidos enviados no período (`numeros_enviados`) e vão
ao ERP no filtro `enviados` (store_sales_filtros), que roda DEPOIS da cerca: só estreita. O
`enviados` que vier do navegador é jogado fora, como a `cerca`. Sem `data_por` (ou "compra"),
tudo como antes. O filtro é só a data: a situação continua com o filtro Situação e com a cerca
(o Em digitação também tem dia do envio, o da etiqueta).

11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas que botamos tudo em
Produtos ... as 3 de vendas"): as três equipes de venda passam a abrir o painel do pedido para o
Alterar, o Incluir e o Tirar produto (routers/pedido_alteracoes). O painel delas lê o pedido por
aqui (`resumo`): o resumo do ERP (GET /api/erp-local/store-sales/resumo) SEM o cliente e SEM os
totais, só de pedido da cerca da pessoa; com a coluna Total fechada pelo grupo, os valores das
linhas também saem.

17/12/2026 (Eduardo: "mas ela está fazendo devolução, ela tem que ver para poder fazer os
processos"): para quem faz a devolução pelos grupos (`faz_devolucao`: Devoluções "editar" e lê os
pedidos) a tag do estoque não corta os PEDIDOS (`tags_dos_pedidos`): a cerca da lista e, em
`numeros_na_cerca`, as rotas que pedem (`sem_tag_de_quem_devolve`: as que só leem o pedido e o
Alterar/Incluir/Tirar produto, o passo da devolução). A equipe e as situações do armazém cortam
como antes. O estoque segue com a tag, e também as rotas que mexem no estoque ou na expedição do
armazém (a situação do pedido, o Melhor Envio, o Imprimir da etiqueta).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps.team_scope import numero_da_equipe
from app.models import BlingOrder, User, UserRole
from app.services import acesso_colunas, erp_acesso
from app.services import produto_regras as pregras
from app.services.equipes import equipes_do_cadastro
from app.services.sku_tags import z_do_centro

logger = structlog.get_logger(__name__)

TABELA = "pedidos"
ROTA_LISTA = "/api/erp-local/store-sales/lista"
ROTA_RESUMO = "/api/erp-local/store-sales/resumo"
# A ficha da venda (o comprador, o endereço, o frete e o transporte): só a ficha da Caixa do
# Atendimento a lê por aqui (services/atendimento/ficha_pedido.py, M-882), que mascara o que sai.
ROTA_DETALHE = "/api/erp-local/store-sales/detail"
# O que o painel de quem altera recebe do resumo do ERP (nunca `cliente` nem `totais`).
CAMPOS_DO_RESUMO = (
    "number",
    "channel",
    "store_id",
    "store",
    "plataforma",
    "bling_number",
    "created_at",
    "source",
)
ATOR_ERP = "davinci-api/pedidos-consulta"  # cabeçalho HTTP: só ASCII
TIMEOUT_ERP = 25.0
ERP_FORA = "Não foi possível ler os pedidos agora."
# Os testes ligam aqui o próprio app do ERP (httpx.ASGITransport); em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None
_BRT = ZoneInfo("America/Sao_Paulo")
# O dia que o filtro Data da tela usa: o da compra (de fábrica, o ERP filtra) ou o do envio.
DATAS_POR = ("compra", "envio")
# O período do dia do envio: a cópia de pedidos que a lista do ERP guarda
# (erp_local/bling_old_orders.DAYS); mais para trás não há linha para mostrar.
ENVIO_JANELA_DIAS = 180
# Igual a erp_local/store_sales_filtros.MAX_ENVIADOS (o teto que o ERP aceita no filtro).
ENVIADOS_MAX = 100_000
ENVIO_PERIODO_GRANDE = "Dia do envio: escolha um período de até 180 dias."
# 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): a tela de
# quem consulta filtra o Total e a Previsão de entrega como a do administrador; a coluna que os
# grupos da pessoa fecham não filtra nem conta (dava para descobrir pelo filtro o que ela não vê).
# Por coluna: a chave do corpo da lista que filtra por ela e a de `contagens` que conta por ela.
# 17/12/2026 (a mesma regra): e o Status na plataforma (M-913), com os casos postos aqui (`lista`).
FILTROS_DAS_COLUNAS = {
    "total": "total",
    "previsao_entrega": "previsao",
    "status": "status_plataforma",
}
CONTAGENS_DAS_COLUNAS = {"previsao_entrega": "previsao", "status": "status"}
# 17/12/2026: os números que o Monitorar e o Envio de quem consulta passam pela cerca, em lotes (o
# Postgres leva um parâmetro por número).
LOTE_DA_CERCA = 5_000


class ErpForaError(Exception):
    """O ERP não respondeu (ou respondeu algo que não é a lista): nunca vira lista vazia."""


class FiltroInvalidoError(Exception):
    """O ERP recusou o que a tela pediu (um filtro fora do formato): a mensagem é a dele."""


class PedidoForaError(Exception):
    """O pedido não existe ou não é da cerca da pessoa (a resposta é a mesma: 404)."""


def _equipes(user: User) -> list[str] | None:
    """As equipes das lojas que a pessoa vê, no número do ERP ("1", "2", "3"). None = sem cerca
    de equipe (administrador e quem não tem equipe de vendas, como no resto do DaVinci)."""
    if user.role == UserRole.ADMIN or not (user.sales_teams or []):
        return None
    numeros: set[int] = set()
    for t in user.sales_teams:
        try:
            n = numero_da_equipe(int(t))
        except (TypeError, ValueError):
            continue
        if n is not None:
            numeros.add(n)
    return sorted(str(n) for n in numeros)


def coluna_aberta(user: User, chave: str) -> bool:
    """17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo", "se marcar que e
    para ver e para ver", "não pode ter uma trava"): a coluna da tabela Pedidos que a pessoa vê, e
    por isso filtra: só o que os grupos dela fecham (e a trava do operador de estoque sem Layout,
    acesso_colunas.da_pessoa) decide. Vale para a célula (POST /api/pedidos-venda/logistica), o
    Envio dos urgentes e o Filtrar do Status na plataforma."""
    return chave not in acesso_colunas.ocultas(user, TABELA)


def situacoes_da_pessoa(user: User) -> list[str] | None:
    """As situações do pedido que a pessoa lê, no formato do ERP; None = todas
    (erp_acesso.situacoes_do_armazem: o pessoal de armazém, só as três de trabalho)."""
    do_armazem = erp_acesso.situacoes_do_armazem(user)
    return None if do_armazem is None else [str(s) for s in do_armazem]


def _dia(valor: Any, nome: str) -> date | None:
    """A data do filtro (AAAA-MM-DD); vazio = None. A recusa tem a mesma frase do ERP."""
    if valor in (None, ""):
        return None
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise FiltroInvalidoError(f"Filtro inválido: {nome}.") from None


def _hoje() -> date:
    """O dia de hoje em Brasília (o mesmo relógio do carimbo do dia do envio)."""
    return datetime.now(_BRT).date()


def periodo_do_envio(
    de: date | None, ate: date | None, hoje: date | None = None
) -> tuple[date, date | None]:
    """O período do dia do envio a ler: (de, ate). Sem `ate` = SEM TETO (a etiqueta de domingo é
    carimbada na segunda: "de hoje em diante" tem de trazê-la); sem `de` = a janela inteira até o
    `ate`. Mais de ENVIO_JANELA_DIAS dias (contando até hoje quando não há `ate`): recusa."""
    hoje = hoje or _hoje()
    fim = ate or hoje
    de = de or fim - timedelta(days=ENVIO_JANELA_DIAS - 1)
    if (fim - de).days >= ENVIO_JANELA_DIAS:
        raise FiltroInvalidoError(ENVIO_PERIODO_GRANDE)
    return de, ate


async def numeros_enviados(session: AsyncSession, de: date, ate: date | None) -> list[str]:
    """Os números (do sistema) dos pedidos com o dia do envio no período, um por pedido, em ordem.

    O dia do envio é `bling_orders.em_andamento_data`, o mesmo de Controle de Estoque › Pedidos
    (routers/estoque.itens_do_estoque): o dia da etiqueta (Em digitação), recarimbado quando o
    pedido sai (Em andamento). Só a data: nenhuma situação é tirada aqui (fica com o filtro
    Situação e com a cerca). SEM cerca de propósito: os números não saem do servidor na consulta,
    e a rota que os devolve (routers/pedido_expedicao, /enviados) é só do administrador; quem
    cerca é o ERP, antes deste filtro."""
    consulta = select(BlingOrder.numero).where(
        BlingOrder.em_andamento_data >= de, BlingOrder.numero.isnot(None)
    )
    if ate is not None:
        consulta = consulta.where(BlingOrder.em_andamento_data <= ate)
    linhas = (await session.execute(consulta.distinct())).scalars().all()
    numeros = sorted({str(n).strip() for n in linhas} - {""})
    if len(numeros) > ENVIADOS_MAX:
        raise FiltroInvalidoError(ENVIO_PERIODO_GRANDE)
    return numeros


# O que não segue para o ERP como a tela mandou (filtros_da_tela). 17/12/2026: nem
# `produtos_da_cerca` (a marca do catálogo dos filtros, que só o servidor manda:
# produtos_dos_filtros; vinda do navegador, a resposta traria a linha da Tabela de Preços de cada
# produto).
_SO_DO_SERVIDOR = frozenset(
    (
        "cerca",
        "data_por",
        "enviados",
        "regras",
        "regras_do_cadastro",
        "sim_nao",
        "chamado",
        "produtos_da_cerca",
    )
)


async def filtros_da_tela(session: AsyncSession, corpo: dict[str, Any] | None) -> dict[str, Any]:
    """O corpo que a tela mandou, pronto para o ERP (ainda sem a cerca): sem o que só o servidor
    põe (`cerca`, `enviados`) e com o período do dia do envio trocado pelos pedidos enviados."""
    corpo = corpo or {}
    # 16/12/2026: `regras` (a tela pede as três colunas do produto) e `regras_do_cadastro` (a marca
    # que só o servidor manda ao ERP: `lista`) não seguem como vieram. 17/12/2026: nem `sim_nao` e
    # `chamado` (a escolha da tela: `escolhas_da_tela`; os números, `filtros_da_lista_inteira`).
    pedido = {k: v for k, v in corpo.items() if k not in _SO_DO_SERVIDOR}
    por = corpo.get("data_por")
    if por is not None and (not isinstance(por, str) or por not in DATAS_POR):
        raise FiltroInvalidoError("Filtro inválido: data_por.")
    if por == "envio":
        # As datas deixam de ser o dia da compra: não seguem para o ERP.
        de = _dia(pedido.pop("data_de", None), "data_de")
        ate = _dia(pedido.pop("data_ate", None), "data_ate")
        if de or ate:
            pedido["enviados"] = await numeros_enviados(session, *periodo_do_envio(de, ate))
    return pedido


# 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e
# mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o
# Filtrar do Vídeo envio, do Vídeo devolução, da Devolução, do Reembolso e do Chamado também para
# quem só consulta, para toda coluna que os grupos da pessoa deixam abertas. A tela manda só a
# escolha (`sim_nao`: {coluna: {"quer"}}; `chamado`: {"marcados"}); os números da lista inteira
# são lidos AQUI e vão ao ERP no formato da tela inteira, sem nunca sair do servidor. Quem cerca é
# o ERP (store_sales_filtros.lista: a cerca da pessoa antes dos filtros e das contagens), então um
# número de fora da cerca só deixa de achar. A coluna que os grupos fecham não filtra nem conta (o
# "Sim (n)" contaria o que a coluna esconde).
SIM_NAO = ("reembolso", "video_envio", "video_devolucao", "devolucao")  # = store_sales_filtros
QUER = ("sim", "nao", "nenhum", None)  # = store_sales_filtros.QUER
CHAMADO_OPCOES = ("aberto", "resolvido", "sem")  # o menu do Chamado (pedidos2.js, pvOptions)


def escolhas_da_tela(
    corpo: dict[str, Any] | None,
) -> tuple[dict[str, str | None], frozenset[str] | None]:
    """O que a tela pediu: ({coluna do Sim / Não: o `quer`}, as opções marcadas do Chamado; None
    = sem o filtro). O número que vier do navegador é jogado fora. A recusa tem a frase do ERP."""
    corpo = corpo or {}
    sim_nao: dict[str, str | None] = {}
    valor = corpo.get("sim_nao")
    if valor is not None:
        if not isinstance(valor, dict) or not set(valor) <= set(SIM_NAO):
            raise FiltroInvalidoError("Filtro inválido: sim_nao.")
        for coluna, pede in valor.items():
            if pede is None:
                continue
            if not isinstance(pede, dict) or pede.get("quer") not in QUER:
                raise FiltroInvalidoError("Filtro inválido: sim_nao.")
            sim_nao[coluna] = pede.get("quer")
    chamado = corpo.get("chamado")
    if chamado is None:
        return sim_nao, None
    marcados = chamado.get("marcados") if isinstance(chamado, dict) else None
    if (
        not isinstance(chamado, dict)
        or set(chamado) != {"marcados"}
        or not isinstance(marcados, list)
        or not all(isinstance(m, str) and m in CHAMADO_OPCOES for m in marcados)
    ):
        raise FiltroInvalidoError("Filtro inválido: chamado.")
    return sim_nao, frozenset(marcados)


def _ve_reembolso(user: User) -> bool:
    """A coluna Reembolso: o Pedidos inteiro ou o Reembolso "ver" nos grupos (a régua da célula,
    routers/pedido_reembolsos.require_reembolsos_ler, e da tela: erpPessoa.reembolsos)."""
    from app.routers.pedido_reembolsos import _da_equipe

    return erp_acesso.liberado(user) or _da_equipe(user)


def _numeros(*listas: Any) -> list[str]:
    return sorted({str(n).strip() for lista in listas for n in lista if n} - {""})


def _limpo(valor: Any) -> str:
    """O número como texto, sem espaços ("" = sem número)."""
    return str(valor or "").strip()


async def _numeros_do_sim_nao(
    session: AsyncSession, user: User, colunas: set[str]
) -> dict[str, list[str]]:
    """Os números (do sistema e do marketplace) de TODOS os pedidos com o dado de cada coluna,
    com as fontes das células (sem cerca: quem cerca é o ERP)."""
    from app.routers.pedido_expedicao import numeros_de_todos
    from app.routers.pedido_reembolso import somas_da_pessoa

    numeros = await numeros_de_todos(session, colunas - {"reembolso"})
    if "reembolso" in colunas:
        # Todo pedido com alguma linha (também com a soma zero), na cerca da equipe, como a célula;
        # sem o `em_dia` (somas_da_pessoa), que desfaz a transação desta leitura.
        somas = await somas_da_pessoa(session, user, None, sincronizar=False)
        numeros["reembolso"] = _numeros(
            somas,
            (p.get("pedido_bling") for p in somas.values()),
            (p.get("pedido_marketplace") for p in somas.values()),
        )
    return numeros


async def _filtro_do_chamado(
    session: AsyncSession, user: User, marcados: frozenset[str]
) -> dict[str, list[str] | None] | None:
    """O filtro do Chamado no formato do ERP, com a régua da tela inteira (pvChamadoFiltro): com
    "Sem chamado" marcado, tira os pedidos do estado desmarcado; sem ele, só os do estado marcado
    (pelo número do sistema e pelo do marketplace). Os chamados são os da cerca da equipe da
    pessoa (chamados.chamados_por_pedidos, aberto vence). As três marcadas = sem filtro (None).

    17/12/2026 (revisão): só os chamados que a célula mostraria à pessoa
    (routers/pedido_logistica.chamados_dos_pedidos: `_chamados_da_celula`), e só pelos números que
    não acham pedido de fora da cerca dela. O pedido da lista de fora da cerca da célula (o
    Aguardando Devolução que a tag não corta para quem só vê a devolução) fica "Sem chamado",
    como a célula dele."""
    if marcados >= set(CHAMADO_OPCOES):
        return None
    sem = "sem" in marcados
    achados: list[str] = []
    for c, numeros in await _chamados_da_celula(session, user):
        marcado = ("aberto" if c.get("estado") == "aberto" else "resolvido") in marcados
        if marcado != sem:
            achados += numeros
    numeros = _numeros(achados)
    return {"incluir": None, "excluir": numeros} if sem else {"incluir": numeros, "excluir": None}


async def _chamados_da_celula(
    session: AsyncSession, user: User
) -> list[tuple[dict[str, Any], list[str]]]:
    """Os chamados da equipe da pessoa (chamados.chamados_por_pedidos, `numeros: null`) que a
    coluna Chamado mostraria a ela, cada um com os números pelos quais o filtro o acha na lista.

    A célula (routers/pedido_logistica.chamados_dos_pedidos) lê a cerca das colunas da lista
    (`numeros_na_cerca` com `sem_tag_de_quem_devolve`, sem `para_devolucao`), acha o chamado pelo
    número do sistema do pedido e pelo da plataforma dele (o espelho, `numeroloja`) e tira o
    chamado de um pedido do sistema de fora da cerca, mesmo com o nº da plataforma igual. Aqui, o
    mesmo para a lista inteira: fica o chamado sem pedido do sistema ou com ele na cerca; vai o
    número do sistema (na cerca), os do sistema dos pedidos da cerca com o nº da plataforma dele
    e o próprio nº da plataforma só quando todo pedido com ele é da cerca (pelo nº da plataforma
    o ERP acharia também o pedido de fora). Sem cerca (administrador, ou sem tag que corte e sem
    equipe), todos, como antes (a célula também: `_marketplaces_na_cerca`, `livre`)."""
    from app.routers.chamados import ChamadosPorPedidosIn, chamados_por_pedidos

    lidos = await chamados_por_pedidos(ChamadosPorPedidosIn(numeros=None), session, user)
    chamados = [
        (str(chave), c) for chave, c in (lidos.get("pedidos") or {}).items() if isinstance(c, dict)
    ]
    if await _cerca_das_colunas(session, user) is None:
        return [
            (c, _numeros([chave, c.get("pedido_bling"), c.get("pedido_marketplace")]))
            for chave, c in chamados
        ]
    do_sistema = {_limpo(c.get("pedido_bling")) for _, c in chamados} - {""}
    plataforma = {_limpo(c.get("pedido_marketplace")) for _, c in chamados} - {""}
    espelho = await _espelho(session, plataforma)
    pedir = sorted(do_sistema | {n for ns in espelho.values() for n in ns})
    dentro: set[str] = set()
    for i in range(0, len(pedir), LOTE_DA_CERCA):
        dentro.update(
            await numeros_na_cerca(
                session, user, pedir[i : i + LOTE_DA_CERCA], sem_tag_de_quem_devolve=True
            )
        )
    saida: list[tuple[dict[str, Any], list[str]]] = []
    for _, c in chamados:
        bling, mk = _limpo(c.get("pedido_bling")), _limpo(c.get("pedido_marketplace"))
        if bling and bling not in dentro:
            continue  # o chamado de um pedido de fora da cerca: a célula o tira
        numeros = [bling] if bling else []
        if mk:
            pedidos = espelho.get(mk, frozenset())
            numeros += sorted(pedidos & dentro)
            if pedidos and pedidos <= dentro:
                numeros.append(mk)
        saida.append((c, numeros))
    return saida


async def filtros_da_lista_inteira(
    session: AsyncSession,
    user: User,
    sim_nao: dict[str, str | None],
    marcados: frozenset[str] | None,
) -> dict[str, Any]:
    """`sim_nao` e `chamado` prontos para o ERP, só das colunas abertas para a pessoa (a coluna
    fechada pelos grupos, ou pela trava do operador de estoque, sai do corpo). As colunas são
    lidas da pessoa ANTES de qualquer leitura no banco."""
    fechadas = acesso_colunas.ocultas(user, TABELA)
    abertas = {
        c for c in sim_nao if c not in fechadas and (c != "reembolso" or _ve_reembolso(user))
    }
    chamado = None if "chamado" in fechadas else marcados
    saida: dict[str, Any] = {}
    if abertas:
        numeros = await _numeros_do_sim_nao(session, user, abertas)
        saida["sim_nao"] = {
            c: {"numeros": numeros[c], "quer": sim_nao[c]} for c in SIM_NAO if c in abertas
        }
    if chamado is not None:
        filtro = await _filtro_do_chamado(session, user, chamado)
        if filtro is not None:
            saida["chamado"] = filtro
    return saida


async def cerca(session: AsyncSession, user: User) -> dict[str, Any] | None:
    """A cerca da pessoa no formato do ERP; None = nenhuma (administrador).

    17/12/2026: quem faz a devolução pelos grupos vai sem `tags` (`tags_dos_pedidos`): o ERP não
    corta pela tag (store_sales_filtros._fence/within, `tags` None) e segue cortando pela equipe e
    pelas situações do armazém. Sem a tag, não vão o `sem_tag_nas_situacoes` nem o `z_centro`
    (os dois só valem junto com a tag)."""
    # 403 no_stock_tag para quem não tem tag nem é o gerente
    tags = tags_dos_pedidos(user)
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    equipes = _equipes(user)
    situacoes = situacoes_da_pessoa(user)
    if tags is None and equipes is None and situacoes is None:
        return None
    livres = situacoes_sem_tag(user) if tags is not None else []
    return {
        "tags": tags,
        "equipes": equipes,
        "situacoes": situacoes,
        # 17/12/2026: a situação em que a tag não corta (a devolução, `situacoes_sem_tag`). O ERP
        # antigo ignora a chave: só corta mais, nunca menos.
        **({"sem_tag_nas_situacoes": livres} if livres else {}),
        # O z sem tag com o Centro de custo Mala/Eletro é da mala/do eletro (M-464), como lá.
        "z_centro": await z_do_centro(session) if tags is not None else {},
    }


async def _postar(rota: str, corpo: dict[str, Any]) -> dict[str, Any]:
    """POST numa rota só de leitura do ERP, pela rede interna, como uma pessoa comum (o ERP confia
    em X-ERP-Actor/X-ERP-Role só porque o Caddy os apaga do navegador)."""
    url = get_settings().erp_interno_url.rstrip("/") + rota
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.post(
                url,
                json=corpo,
                # X-ERP-Local: o ERP só aceita POST de quem diz que é a página dele.
                headers={"X-ERP-Local": "1", "X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"},
            )
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("pedidos_consulta.erp_fora", rota=rota, erro=type(e).__name__)
        raise ErpForaError from None
    if r.status_code == 422 and isinstance(dados, dict):
        raise FiltroInvalidoError(str(dados.get("message") or "Filtro inválido."))
    if r.status_code != 200 or not isinstance(dados, dict):
        logger.warning("pedidos_consulta.erp_resposta", rota=rota, status=r.status_code)
        raise ErpForaError
    return dados


async def _ler(rota: str, params: dict[str, str]) -> dict[str, Any] | None:
    """GET numa rota de leitura do ERP, pela rede interna, como em `_postar`. None = o ERP disse
    que não existe (404)."""
    url = get_settings().erp_interno_url.rstrip("/") + rota
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.get(
                url, params=params, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"}
            )
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("pedidos_consulta.erp_fora", rota=rota, erro=type(e).__name__)
        raise ErpForaError from None
    if r.status_code == 404:
        return None
    if r.status_code != 200 or not isinstance(dados, dict):
        logger.warning("pedidos_consulta.erp_resposta", rota=rota, status=r.status_code)
        raise ErpForaError
    return dados


def _opcoes_da_equipe(opcoes: Any, equipes: list[str] | None) -> Any:
    """Os menus Contas e Equipes só com o que é das equipes da pessoa."""
    if equipes is None or not isinstance(opcoes, dict):
        return opcoes
    dentro = set(equipes)
    return {
        **opcoes,
        "contas": [
            c
            for c in opcoes.get("contas") or []
            if isinstance(c, dict) and c.get("equipe") in dentro
        ],
        "equipes": [e for e in opcoes.get("equipes") or [] if e in dentro],
    }


# 16/12/2026 (Eduardo: "precisa ter todos corretamente"): a Categoria de venda, as Produtos
# condições e o Centro de custo de quem só consulta, com os MESMOS valores da tela inteira. A tela
# inteira lê POST /api/produto-regras/lista com o cadastro inteiro do ERP (fora da cerca de quem
# consulta); aqui o ERP manda, só para os itens da página — já cercada —, o mesmo par
# linha/categoria (`regra`, erp_local/stock_consult.regras_dos_pedidos), e a conta é a mesma função
# (produto_regras.lista; sem escopo = user_scope de PricingProduct, true() para todos). Vão à tela
# só os três valores, por código do item, e só das colunas que os grupos da pessoa abrem; a linha da
# Tabela de Preços nunca sai daqui.
COLUNAS_DAS_REGRAS = ("categoria_venda", "produtos_condicoes", "centro_custo")


def colunas_das_regras(user: User) -> frozenset[str]:
    """As três que a pessoa vê (sem as que os grupos dela ou a trava do estoque fecham)."""
    return frozenset(COLUNAS_DAS_REGRAS) - acesso_colunas.ocultas(user, TABELA)


def _texto(valor: Any) -> str | None:
    return valor if isinstance(valor, str) and valor else None


async def regras_da_pagina(
    session: AsyncSession, pedidos: list[Any], abertas: frozenset[str]
) -> dict[str, dict[str, Any]] | None:
    """{código do item: os valores das colunas abertas}. Tira `regra` de todo item (também sem
    `abertas`). None = a conta falhou (a tela mostra "—", como a tela inteira sem a leitura)."""
    por_codigo: dict[str, str] = {}
    entradas: dict[str, pregras.ItemLista] = {}
    for pedido in pedidos:
        if not isinstance(pedido, dict):
            continue
        for produto in pedido.get("itens") or ():
            if not isinstance(produto, dict):
                continue
            regra, sku = produto.pop("regra", None), produto.get("sku")
            codigo = regra.get("codigo") if isinstance(regra, dict) else None
            if not abertas or not (isinstance(sku, str) and sku):
                continue
            if not (isinstance(codigo, str) and codigo):
                continue
            por_codigo[sku] = codigo
            # A tela inteira manda o código do CADASTRO, com a linha e a categoria dele
            # (p2RulesItems).
            entradas.setdefault(
                codigo,
                pregras.ItemLista(
                    codigo, _texto(regra.get("linha")), _texto(regra.get("categoria"))
                ),
            )
    if not entradas:
        return {}
    try:
        async with session.begin_nested():
            dados, _ignorados = await pregras.lista(session, list(entradas.values()), _hoje())
    except Exception as e:  # noqa: BLE001 — a lista sai assim mesmo, como a tela inteira sem as regras
        logger.warning("pedidos_consulta.regras_falhou", erro=type(e).__name__)
        return None
    saida: dict[str, dict[str, Any]] = {}
    for sku, codigo in por_codigo.items():
        d = dados.get(codigo)
        if isinstance(d, dict):
            saida[sku] = _valores_abertos(d, abertas)
    return saida


def _valores_abertos(d: dict[str, Any], abertas: frozenset[str]) -> dict[str, Any]:
    """Do que produto_regras.lista devolve de um produto, só os valores das colunas abertas."""
    uma: dict[str, Any] = {}
    if "categoria_venda" in abertas:
        uma["categoria_venda"] = d.get("categoria_venda")
    if "produtos_condicoes" in abertas:
        uma["condicao_nomes"] = list(d.get("condicao_nomes") or [])
    if "centro_custo" in abertas:
        # pvCentro da tela inteira: o escolhido ?? o herdado (o mesmo texto, sem cinza).
        escolhido = d.get("centro_custo")
        herdado = d.get("centro_custo_herdado")
        uma["centro_custo"] = escolhido if escolhido is not None else herdado
    return uma


# 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e
# mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o
# Filtrar da Descrição, do Código e das três colunas do produto também para quem só consulta. A
# tela inteira busca e monta as listas de códigos sobre o cadastro inteiro do ERP; aqui o catálogo
# é o dos produtos que aparecem nos pedidos da cerca da pessoa (o ERP o monta: store_sales_filtros
# .produtos_da_cerca), com os mesmos valores (a mesma conta de regras_da_pagina). Um código de fora
# da cerca daria zero pedidos: o filtro dá o mesmo que na tela inteira, dentro da cerca.
# `listas_skus` do corpo da lista: a chave da tela -> a coluna dos grupos que a abre. Lista FECHADA:
# o ERP aceita qualquer nome de chave e junta todas com E; a de fora ou a de coluna fechada sai.
LISTAS_SKUS = {
    "produtos": "produtos",
    "sku": "sku",
    "categoria_venda": "categoria_venda",
    "centro_custo": "centro_custo",
    "condicoes": "produtos_condicoes",
}
COLUNAS_DO_CATALOGO = frozenset(("produtos", "sku", *COLUNAS_DAS_REGRAS))


class ColunaFechadaError(Exception):
    """Os grupos da pessoa fecham todas as colunas que usam o catálogo dos filtros."""


def listas_abertas(listas: Any, fechadas: frozenset[str]) -> Any:
    """`listas_skus` só com as chaves conhecidas cuja coluna a pessoa vê. Vazio = None (sem filtro);
    o que não é dicionário segue como veio (o ERP recusa: 422)."""
    if not isinstance(listas, dict):
        return listas
    dentro = {
        k: v for k, v in listas.items() if k in LISTAS_SKUS and LISTAS_SKUS[k] not in fechadas
    }
    return dentro or None


async def produtos_dos_filtros(session: AsyncSession, user: User) -> dict[str, Any]:
    """O catálogo dos filtros da pessoa: {produtos: [{sku, name}], regras: {sku: os valores das
    colunas abertas} | None}. `name` vazio com a Descrição fechada; `regras` None = a conta falhou
    (a tela avisa no Filtrar das três, como a tela inteira sem a leitura). A linha da Tabela de
    Preços nunca sai daqui."""
    fechadas = acesso_colunas.ocultas(user, TABELA)
    if not COLUNAS_DO_CATALOGO - fechadas:
        raise ColunaFechadaError
    abertas = frozenset(COLUNAS_DAS_REGRAS) - fechadas
    da_pessoa = await cerca(session, user)
    corpo: dict[str, Any] = {"produtos_da_cerca": True, "limit": 1}
    if da_pessoa is not None:
        corpo["cerca"] = da_pessoa
    lidos = (await _postar(ROTA_LISTA, corpo)).get("produtos_da_cerca")
    if not isinstance(lidos, list):
        raise ErpForaError  # o ERP antigo (sem a marca) ou a leitura que falhou lá
    com_nome = "produtos" not in fechadas
    produtos: list[dict[str, str]] = []
    entradas: dict[str, pregras.ItemLista] = {}
    for p in lidos:
        sku = p.get("sku") if isinstance(p, dict) else None
        if not (isinstance(sku, str) and sku):
            continue
        produtos.append({"sku": sku, "name": str(p.get("nome") or "") if com_nome else ""})
        regra = p.get("regra")
        if abertas and isinstance(regra, dict) and regra.get("codigo") == sku:
            entradas[sku] = pregras.ItemLista(
                sku, _texto(regra.get("linha")), _texto(regra.get("categoria"))
            )
    regras: dict[str, dict[str, Any]] | None = {}
    if entradas:
        try:
            async with session.begin_nested():
                dados, _ignorados = await pregras.lista(session, list(entradas.values()), _hoje())
        except Exception as e:  # noqa: BLE001 — o catálogo sai assim mesmo (a Descrição e o Código)
            logger.warning("pedidos_consulta.regras_do_catalogo_falhou", erro=type(e).__name__)
            regras = None
        else:
            regras = {
                sku: _valores_abertos(d, abertas)
                for sku, d in dados.items()
                if sku in entradas and isinstance(d, dict)
            }
    return {"produtos": produtos, "regras": regras}


async def lista(session: AsyncSession, user: User, corpo: dict[str, Any] | None) -> dict[str, Any]:
    """A página da lista de pedidos da pessoa: os filtros e a ordem que a tela pediu, dentro da
    cerca dela, sem os campos das colunas que os grupos dela fecham."""
    da_pessoa = await cerca(session, user)
    pedido = await filtros_da_tela(session, corpo)
    sim_nao, marcados = escolhas_da_tela(corpo)
    fechadas = acesso_colunas.ocultas(user, TABELA)
    cortados = acesso_colunas.campos_cortados(user, TABELA)
    # M-908: com o filtro "maior que" daria para descobrir o valor que o grupo dela não vê.
    # 17/12/2026: vale para toda coluna de FILTROS_DAS_COLUNAS (a Previsão de entrega também).
    for coluna, chave in FILTROS_DAS_COLUNAS.items():
        if coluna in fechadas:
            pedido.pop(chave, None)
    # 17/12/2026 (Eduardo: "se marcar que e para ver e para ver"): o Filtrar do Status na
    # plataforma (M-913) de quem consulta. A tela manda só os textos que a pessoa desmarcou
    # (`fora`); os casos (o texto de cada pedido de TODA a Logística) são sempre os daqui, nunca os
    # do navegador, e não saem do servidor: o ERP conta (`contagens.status`) e filtra só os pedidos
    # da cerca dela (store_sales_filtros.scoped_rows antes de _chosen). Fora do formato, o ERP
    # recusa como antes.
    status = pedido.get("status_plataforma")
    if isinstance(status, dict):
        pedido["status_plataforma"] = {
            "casos": await _status_dos_casos(session, user),
            "fora": status.get("fora"),
        }
    if "listas_skus" in pedido:
        # 17/12/2026: só as listas de códigos das colunas que a pessoa vê (LISTAS_SKUS).
        listas = listas_abertas(pedido.pop("listas_skus"), fechadas)
        if listas is not None:
            pedido["listas_skus"] = listas
    if da_pessoa is not None:
        pedido["cerca"] = da_pessoa
    # 16/12/2026: as regras do produto só quando a tela pede e só das colunas que os grupos da
    # pessoa abrem.
    pede = isinstance(corpo, dict) and corpo.get("regras") is True
    abertas = colunas_das_regras(user) if pede else frozenset()
    if abertas:
        pedido["regras_do_cadastro"] = True
    # 17/12/2026: o Filtrar do Sim / Não e do Chamado (os números da lista inteira, daqui).
    pedido.update(await filtros_da_lista_inteira(session, user, sim_nao, marcados))
    dados = await _postar(ROTA_LISTA, pedido)
    dados.pop("produtos_da_cerca", None)  # a linha da Tabela de Preços nunca vai ao navegador
    itens = dados.get("items")
    if not isinstance(itens, list):
        raise ErpForaError
    for item in itens:
        if isinstance(item, dict):
            if user.role != UserRole.ADMIN:
                # O saldo do catálogo pertence à operação de estoque. Esta consulta é por pedido
                # inteiro: um pedido misto também pode trazer produtos de outras tags.
                for produto in item.get("itens") or ():
                    if isinstance(produto, dict):
                        produto.pop("estoque", None)
            for campo in cortados:
                if campo in item:
                    item[campo] = None
    # Sempre: tira o `regra` de todo item (a linha da Tabela de Preços não vai ao navegador).
    regras = await regras_da_pagina(session, itens, abertas)
    if abertas:
        dados["regras"] = regras
    if da_pessoa is not None:
        dados["opcoes"] = _opcoes_da_equipe(dados.get("opcoes"), da_pessoa["equipes"])
    contagens = dados.get("contagens")
    if isinstance(contagens, dict):
        for coluna, chave in CONTAGENS_DAS_COLUNAS.items():
            if coluna in fechadas:
                contagens.pop(chave, None)
    return dados


# 17/12/2026 (Eduardo: "a thatcher precisa ver o botão iniciar, ela que vai fazer a devolução", "o
# grupo dela no caso"): a devolução pela tela Pedidos (o Iniciar e a janela da M-836) é de quem tem
# a linha Devoluções no grupo, como a tela Devoluções era. Nela a tag do estoque não corta, só a
# equipe (a decisão do mesmo dia para a subaba Devolução, devolucao_financeiro.na_cerca): o pedido
# em Aguardando Devolução da equipe aparece na lista mesmo sem item das tags da pessoa.
SITUACOES_DA_DEVOLUCAO = ("83957",)  # Aguardando Devolução (devolucao_pecas.AGUARDANDO)


def _devolucoes(user: User, acao: str) -> bool:
    return ((user.permissions or {}).get("devolucoes") or {}).get(acao) is True


def faz_devolucao(user: User | None) -> bool:
    """O Iniciar da coluna Devolução e o Salvar da janela "Devolução do pedido N": o Pedidos
    inteiro com a régua da M-836 (`troca.pode_escrever`), como era, OU quem tem Devoluções
    "editar" nos grupos e lê os pedidos. A rota ainda confere a equipe do pedido."""
    if user is None:
        return False
    from app.services.atendimento import troca

    if erp_acesso.liberado(user) and troca.pode_escrever(user):
        return True
    return _devolucoes(user, "edit") and (erp_acesso.liberado(user) or erp_acesso.ve_pedidos(user))


def ve_devolucao(user: User | None) -> bool:
    """A prévia da janela (só lê): o Pedidos inteiro, como era, ou Devoluções "ver" nos grupos."""
    if user is None:
        return False
    if erp_acesso.liberado(user):
        return True
    return _devolucoes(user, "view") and erp_acesso.ve_pedidos(user)


def situacoes_sem_tag(user: User) -> list[str]:
    """As situações em que a tag do estoque não corta a lista da pessoa (a equipe e as situações
    do armazém continuam cortando): Aguardando Devolução, para quem tem Devoluções "ver"."""
    if user.role == UserRole.ADMIN or not _devolucoes(user, "view"):
        return []
    sit = situacoes_da_pessoa(user)
    return [s for s in SITUACOES_DA_DEVOLUCAO if sit is None or s in sit]


# 17/12/2026 (Eduardo: "mas ela está fazendo devolução, ela tem que ver para poder fazer os
# processos"; a regra de sempre: "se marcar que é para ver é para ver", "não pode ter uma trava"): a
# thatcher (Devoluções "editar" e o Pedidos dos grupos, equipes 101/102/103) buscou o nome de um
# cliente na Pedidos e não achou nada, nem pelo número: ela tem só a tag de estoque `dv` e os
# pedidos do cliente são de mala (`cd`). Para quem FAZ a devolução pelos grupos (`faz_devolucao`)
# a tag do estoque deixa de cortar os PEDIDOS: a lista, a busca, os painéis que leem o pedido e o
# Alterar/Incluir/Tirar produto (o passo da devolução, `numeros_na_cerca` com
# `sem_tag_de_quem_devolve`). A equipe de vendas (as lojas dela) e as situações do armazém
# continuam cortando como antes. O ESTOQUE (o saldo, a Movimentação, a página do produto, a
# etiqueta que o armazém imprime) segue com a tag: lá vale routers/estoque._tags_pedidos, sem esta
# exceção; e também as rotas do pedido que mexem no estoque ou na expedição do armazém (a situação
# do pedido, o Melhor Envio), que chamam `numeros_na_cerca` sem a chave.
def tags_dos_pedidos(user: User) -> list[str] | None:
    """As tags do estoque que cortam os PEDIDOS da pessoa; None = a tag não corta.

    Primeiro a régua de sempre (routers/estoque._tags_pedidos: o 403 no_stock_tag de quem não tem
    tag nenhuma nem é o gerente de etiquetas continua igual); depois, quem não é administrador e
    faz a devolução pelos grupos fica sem o corte da tag."""
    from app.routers.estoque import _tags_pedidos

    tags = _tags_pedidos(user, None)
    if tags is not None and user.role != UserRole.ADMIN and faz_devolucao(user):
        return None
    return tags


# 17/12/2026 (revisão do Filtrar de quem consulta): os números da conta guardada dos urgentes
# (routers/pedido_logistica.urgentes_guardados: o Monitorar, o Envio e o Status de TODOS os casos da
# Logística, refeita a cada URGENTES_TTL) passam pela cerca de quem consulta UMA vez por conta e por
# cerca (as tags e as lojas da equipe): o resultado de cada número fica em `_MEMO_DA_CERCA` até a
# conta mudar. Antes, cada leitura dos urgentes (por pessoa, a cada minuto) e cada página da lista
# com o Filtrar do Status passariam a história inteira dos casos pela cerca, crescendo sem fim. O
# armazém (as situações da pessoa) nem passa a história: só os números com pedido nas situações
# dela, lidos de novo a cada leitura (a situação vale na hora; só a tag e a loja de um pedido podem
# ficar até um minuto atrás, como a própria conta). Medida: tests/test_pedidos_estoque_migracao
# (test_revisao_a_cerca_dos_urgentes_…) e a nota do commit.
_MEMO_DA_CERCA: dict[str, Any] = {"dados": None, "numeros": None, "do_status": None, "cercas": {}}
MEMO_CERCAS_MAX = 256


def esquecer_a_cerca_da_conta() -> None:
    """Joga fora o memo (routers/pedido_logistica.esquecer_urgentes)."""
    _MEMO_DA_CERCA.update(dados=None, numeros=None, do_status=None, cercas={})


def _memo_da_conta(dados: dict[str, Any]) -> dict[str, Any]:
    """O memo da conta guardada `dados` (outra conta: começa vazio)."""
    if _MEMO_DA_CERCA["dados"] is not dados:
        _MEMO_DA_CERCA.update(dados=dados, numeros=None, do_status=None, cercas={})
    return _MEMO_DA_CERCA


def _numeros_da_conta(dados: dict[str, Any]) -> tuple[frozenset[str], frozenset[str]]:
    """(os números do sistema, os só da plataforma) de toda a conta guardada: os casos sem o número
    do sistema entram nos urgentes pelo da plataforma (`so_marketplace`)."""
    memo = _memo_da_conta(dados)
    if memo["numeros"] is None:
        todos: set[str] = set()
        for g in dados.get("grupos") or ():
            todos.update(g.get("numeros") or ())
        for listas in (
            (dados.get("envio_modos") or {}).values(),
            (dados.get("status") or {}).values(),
        ):
            for numeros in listas:
                todos.update(numeros)
        plataforma = frozenset(set(dados.get("so_marketplace") or ()) & todos)
        memo["numeros"] = (frozenset(todos - plataforma), plataforma)
    return memo["numeros"]


async def _cerca_das_colunas(
    session: AsyncSession, user: User
) -> tuple[list[str] | None, set[str] | None] | None:
    """(tags, lojas) da cerca que as colunas da lista leem (`numeros_na_cerca` com
    `sem_tag_de_quem_devolve`: quem faz a devolução pelos grupos vai sem a tag); None = sem cerca
    (o administrador, e quem não tem tag que corte nem equipe). O 403 no_stock_tag de quem não tem
    tag nenhuma nem é o gerente, como lá."""
    from app.routers.estoque import _lojas_da_equipe

    if user.role == UserRole.ADMIN:
        return None
    tags = tags_dos_pedidos(user)
    lojas = await _lojas_da_equipe(session, user)
    if tags is None and lojas is None:
        return None
    return tags, lojas


async def _na_cerca_pela_conta(
    session: AsyncSession,
    dados: dict[str, Any],
    cerca_das_colunas: tuple[list[str] | None, set[str] | None],
    numeros: set[str],
) -> set[str]:
    """Dentre `numeros` (do sistema), os da cerca (a régua de `numeros_na_cerca`:
    routers/estoque._pedidos_na_cerca), cada um lido uma vez por conta guardada e por cerca."""
    from app.routers.estoque import _pedidos_na_cerca

    tags, lojas = cerca_das_colunas
    chave = (
        None if tags is None else tuple(sorted(tags)),
        None if lojas is None else frozenset(lojas),
    )
    cercas = _memo_da_conta(dados)["cercas"]
    # (os da cerca, os de fora, a trava) já lidos nesta conta, nesta cerca. A trava: duas leituras
    # juntas da mesma cerca (a virada do minuto) não leem a história duas vezes.
    vistos: tuple[set[str], set[str], asyncio.Lock] | None = cercas.get(chave)
    if vistos is None:
        vistos = (set(), set(), asyncio.Lock())
        if len(cercas) < MEMO_CERCAS_MAX:
            cercas[chave] = vistos
    dentro, fora, trava = vistos
    async with trava:
        faltam = sorted(numeros - dentro - fora)
        for i in range(0, len(faltam), LOTE_DA_CERCA):
            lote = faltam[i : i + LOTE_DA_CERCA]
            achados = await _pedidos_na_cerca(session, lote, tags, lojas=lojas)
            dentro.update(n for n in lote if n in achados)
            fora.update(n for n in lote if n not in achados)
    return numeros & dentro


async def _espelho(session: AsyncSession, plataforma: set[str]) -> dict[str, frozenset[str]]:
    """Nº da plataforma -> os números do sistema dos pedidos com ele (o espelho, `numeroloja`)."""
    achados: dict[str, set[str]] = {m: set() for m in plataforma}
    pedir = sorted(plataforma)
    for i in range(0, len(pedir), LOTE_DA_CERCA):
        linhas = await session.execute(
            select(BlingOrder.numero, BlingOrder.numeroloja).where(
                BlingOrder.numeroloja.in_(pedir[i : i + LOTE_DA_CERCA])
            )
        )
        for numero, da_plataforma in linhas:
            if (n := _limpo(numero)) and da_plataforma in achados:
                achados[da_plataforma].add(n)
    return {m: frozenset(ns) for m, ns in achados.items()}


async def _com_pedido_nas_situacoes(session: AsyncSession, situacoes: list[str]) -> set[str]:
    """Os números com algum pedido numa das `situacoes` (o que a lista do armazém pode mostrar:
    poucos, os de trabalho; o índice ix_bling_orders_situacao)."""
    linhas = await session.execute(
        select(BlingOrder.numero)
        .where(BlingOrder.situacao.in_(situacoes), BlingOrder.bling_id.is_not(None))
        .distinct()
    )
    return {n for (n,) in linhas if n}


async def _da_conta_na_cerca(
    session: AsyncSession, user: User, dados: dict[str, Any], numeros: set[str]
) -> tuple[set[str], dict[str, frozenset[str]]]:
    """Dentre `numeros` da conta guardada `dados`: (os do sistema na cerca das colunas da lista,
    os só da plataforma com os pedidos do espelho deles que estão na cerca). O nº da plataforma só
    fica com pedido no espelho e TODOS na cerca (pelo nº da plataforma o ERP e a célula achariam
    também o pedido de fora); sem cerca, todos ficam, como para o administrador. Para o armazém (as
    situações da pessoa), os do sistema sem pedido nas situações dela nem passam pela cerca: a
    lista dela não os mostra."""
    do_sistema, so_plataforma = _numeros_da_conta(dados)
    sistema = numeros & do_sistema
    plataforma = numeros & so_plataforma
    situacoes = situacoes_da_pessoa(user)
    if situacoes is not None and sistema:
        sistema &= await _com_pedido_nas_situacoes(session, situacoes)
    espelho = await _espelho(session, plataforma) if plataforma else {}
    cerca_das_colunas = await _cerca_das_colunas(session, user)
    if cerca_das_colunas is None:
        return sistema, {m: espelho.get(m, frozenset()) for m in plataforma}
    pedir = sistema | {n for ns in espelho.values() for n in ns}
    dentro = await _na_cerca_pela_conta(session, dados, cerca_das_colunas, pedir)
    return sistema & dentro, {m: ns for m, ns in espelho.items() if ns and ns <= dentro}


async def _status_dos_casos(session: AsyncSession, user: User) -> dict[str, list[str]]:
    """{texto do Status na plataforma: [números do sistema]} dos casos da Logística (a conta
    guardada dos urgentes, routers/pedido_logistica.urgentes_guardados) que a célula Status da
    pessoa mostra: 17/12/2026 (revisão), só os da cerca das colunas da lista (a célula: POST
    /api/pedidos-venda/logistica, `numeros_na_cerca` com `sem_tag_de_quem_devolve`). O ERP aplica
    os casos a todo pedido da cerca da lista, que solta a tag no Aguardando Devolução para quem só
    vê a devolução (`situacoes_sem_tag`): sem este corte, o filtro e a contagem diriam o texto do
    caso que a célula desse pedido não mostra. O pedido sem o caso conta pelo texto da conta, como
    a célula dele. Para o armazém, só os pedidos nas situações dele (os outros a lista não
    mostra)."""
    from app.routers.pedido_logistica import urgentes_guardados  # o router importa este módulo

    dados = await urgentes_guardados(session)
    casos = dados.get("status") or {}
    if not casos:
        return {}
    memo = _memo_da_conta(dados)
    if memo.get("do_status") is None:
        memo["do_status"] = frozenset(n for numeros in casos.values() for n in numeros)
    todos = memo["do_status"]
    dentro, _ = await _da_conta_na_cerca(session, user, dados, todos)
    if dentro == todos:
        return casos
    saida = {texto: [n for n in numeros if n in dentro] for texto, numeros in casos.items()}
    return {texto: numeros for texto, numeros in saida.items() if numeros}


async def numeros_na_lista(
    session: AsyncSession, user: User, dados: dict[str, Any], numeros: set[str]
) -> set[str]:
    """17/12/2026: dentre os números da conta guardada `dados`, os que a LISTA da pessoa pode
    mostrar (o Monitorar e o Envio de quem consulta: routers/pedido_logistica._para_a_consulta): a
    cerca das colunas da lista (`_da_conta_na_cerca`: as tags e as lojas da equipe; quem faz a
    devolução pelos grupos, sem a tag) e as situações dela (`situacoes_da_pessoa`, a do pedido MAIS
    NOVO com o número, lida na hora). Sem as situações, o armazém receberia o número (e o modo de
    envio) de um pedido Cancelado ou Entregue que a lista dele nunca mostra. 17/12/2026 (revisão):
    o caso só com o nº da plataforma vale pelos pedidos dele (o espelho): o nº fica quando a cerca
    tem todos e as situações, algum."""
    sistema, plataforma = await _da_conta_na_cerca(session, user, dados, numeros)
    situacoes = situacoes_da_pessoa(user)
    if situacoes is None:
        return sistema | set(plataforma)
    pedir = sorted(sistema | {n for ns in plataforma.values() for n in ns})
    nas: set[str] = set()
    for i in range(0, len(pedir), LOTE_DA_CERCA):
        nas |= await _da_equipe_nas_situacoes(
            session, pedir[i : i + LOTE_DA_CERCA], situacoes, None
        )
    return (sistema & nas) | {m for m, ns in plataforma.items() if ns & nas}


async def numeros_na_cerca(
    session: AsyncSession,
    user: User,
    numeros: list[str],
    *,
    para_devolucao: bool = False,
    sem_tag_de_quem_devolve: bool = False,
) -> list[str]:
    """Dentre os números de pedido do sistema, os que a pessoa vê (a mesma cerca, pelo espelho
    do pedido no DaVinci). Administrador: todos.

    `para_devolucao` (17/12/2026): só a leitura da coluna Devolução da lista (a expedição) solta
    a tag para o Aguardando Devolução da equipe (`situacoes_sem_tag`, quem tem Devoluções "ver"),
    como a lista. As outras rotas não soltam a tag por esta chave.

    `sem_tag_de_quem_devolve` (17/12/2026, Eduardo: "ela tem que ver para poder fazer os
    processos"): para quem faz a devolução pelos grupos a tag não corta (`tags_dos_pedidos`), só a
    equipe. Vai nas rotas que só LEEM o pedido (o painel, a ficha do Atendimento, as colunas da
    lista, a Manutenção) e no Alterar/Incluir/Tirar produto (o passo da devolução: o produto
    enviado errado se troca no pedido antes de salvar a devolução, e a troca devolve ao estoque o
    que não saiu). Sem a chave (o padrão, o lado seguro para rota nova), a tag de sempre: é o caso
    das rotas que mexem no estoque ou na expedição do armazém (a troca de situação do pedido, que
    pode Lançar/Estornar o estoque pelo quadro de transições, e o Melhor Envio: a etiqueta com a
    DANFE, a compra e o Imprimir), como o Imprimir da expedição (`pacotes_fora_da_cerca`)."""
    from app.routers.estoque import _lojas_da_equipe, _pedidos_na_cerca, _tags_pedidos

    if user.role == UserRole.ADMIN:
        return numeros
    # 403 no_stock_tag (sem tag nenhuma nem gerente) nos dois caminhos, como sempre.
    tags = tags_dos_pedidos(user) if sem_tag_de_quem_devolve else _tags_pedidos(user, None)
    lojas = await _lojas_da_equipe(session, user)
    if tags is None and lojas is None:
        return numeros
    dentro = await _pedidos_na_cerca(session, numeros, tags, lojas=lojas)
    livres = situacoes_sem_tag(user) if tags is not None and para_devolucao else []
    fora = [n for n in numeros if n not in dentro]
    if livres and fora:
        dentro = set(dentro) | await _da_equipe_nas_situacoes(session, fora, livres, lojas)
    return [n for n in numeros if n in dentro]


async def _da_equipe_nas_situacoes(
    session: AsyncSession, numeros: list[str], situacoes: list[str], lojas: set[str] | None
) -> set[str]:
    """Dentre os números, os do pedido MAIS NOVO com o número (ele se repete entre anos) que está
    numa das `situacoes` e é de loja da equipe (None = sem cerca de equipe)."""
    linhas = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.situacao, BlingOrder.loja)
            .where(BlingOrder.numero.in_(numeros), BlingOrder.bling_id.is_not(None))
            .order_by(BlingOrder.numero, BlingOrder.data.desc().nullslast())
        )
    ).all()
    mais_novo: dict[str, tuple[str, str]] = {}
    for n, sit, loja in linhas:
        mais_novo.setdefault(n, (str(sit or ""), str(loja or "")))
    return {
        n
        for n, (sit, loja) in mais_novo.items()
        if sit in situacoes and (lojas is None or loja in lojas)
    }


async def resumo(
    session: AsyncSession, user: User, channel: str, store: str, number: str
) -> dict[str, Any]:
    """O pedido para o painel de quem altera os produtos (11/12/2026): a venda e os produtos com
    as peças de cada kit, sem o cliente e sem os totais. Quem não é administrador só lê o pedido
    da cerca dela (pelo número do pedido no sistema); fora dela ou sem número, `PedidoForaError`."""
    dados = await _ler(ROTA_RESUMO, {"channel": channel, "store": store, "number": number})
    if dados is None:
        raise PedidoForaError
    numero = str(dados.get("bling_number") or "")
    produtos = [p for p in dados.get("produtos") or [] if isinstance(p, dict)]
    if user.role != UserRole.ADMIN:
        # 17/12/2026: só lê (o painel de quem altera): para quem faz a devolução, sem a tag.
        if not numero or numero not in await numeros_na_cerca(
            session, user, [numero], sem_tag_de_quem_devolve=True
        ):
            raise PedidoForaError
        if "total" in acesso_colunas.campos_cortados(user, TABELA):
            produtos = [{**p, "valor_total": None} for p in produtos]
    return {**{c: dados.get(c) for c in CAMPOS_DO_RESUMO}, "produtos": produtos}
