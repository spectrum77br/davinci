"""Pedidos › subaba Manutenção (M-694 + M-703, Prévia 130 Parte B, aprovada em 09/12/2026).

  GET   /api/pedidos-venda/manutencao              → a lista inteira (a tela filtra e pagina)
        → 200 {"itens": [...], "tecnicos": [...], "servicos": [{"nome", "centro"}], "estoque_lido",
               "pode_editar"}
  PATCH /api/pedidos-venda/manutencao/{lancamento}  {"tecnico"?, "servico"?, "valor"?}
        → 200 {"id", "tecnico", "servico", "valor"}
  GET   /api/pedidos-venda/manutencao/{lancamento}/finalizar   (M-695) → a prévia da janela
        "Finalizar manutenção": `condicoes` = [{"condicao": "Novo"|"Salvado"|"Sucata", "codigo",
        "nome", "texto", "aviso", "erro", "faltam", "armazens": [{"armazem", "nome"}], "armazem"}]
        (M-863: o texto, os armazéns e o que falta de cada condição; `erro` = ela não serve para
        esta peça; no Tentar de novo, só a da primeira vez, repetida em `condicao`)
  POST  /api/pedidos-venda/manutencao/{lancamento}/finalizar   (M-695), com `Idempotency-Key`
        {"condicao": "Novo"|"Salvado"|"Sucata", "armazem": ".pi", "campos"?}
        → 200 {"id", "finalizado", "condicao", "codigo", "armazem", "estoque_status",
               "tentar_de_novo", "resumo", "situacao", "mensagem"}
        Sem a condição: 422 condicao_invalida (o Tentar de novo não precisa dela). A pessoa escolhe
        o ARMAZÉM (a tag de envio, ".pi"), nunca o código: o código em que a entrada é lançada sai
        do número + armazém no servidor. A tela só vê o código sem a tag.

  POST  /api/pedidos-venda/manutencao/do-estoque   (16/12/2026), com `Idempotency-Key`
        {"sku", "quantidade", "observacao"?} → 200 {"id", "sku", "quantidade", "estado", "texto"}
        O botão "Manutenção" do quadro do Estoque: tira a peça do Estoque e a põe na lista, sem
        pedido (services/manutencao_do_estoque).

As regras da lista (o Código sempre sem a tag de envio, o Custo do produto pelo Estoque, os
cadastros de Técnico e Serviço, o centro da peça) estão em services/pedido_manutencao.py. São ~60
lançamentos (09/12/2026): a lista vem inteira e a tela faz os filtros, a ordem (data ↓), as páginas
de 50 e o Excel (xlsx.js, como Produtos e Anúncios).

Quem pode:
  - ler: o Pedidos inteiro (`liberado`) e, desde a M-1015 (17/12/2026), quem tem a linha Pedidos ›
    Manutenção dos grupos (`pedidos_manutencao` "ver", `deps.erp.require_pedidos_manutencao`; antes
    era a `erp_pedidos` da linha Pedidos), com ou sem a Pedidos, com a cerca de sempre (as tags de
    estoque e as lojas da equipe, services/pedidos_consulta.numeros_na_cerca, pelo número do
    pedido: lançamento sem número fica fora da cerca; os centros de custo da pessoa não cortam);
  - gravar: até 17/12/2026, só o Pedidos inteiro (`deps.erp.require_erp_pedidos`). Desde
    18/12/2026 (Eduardo, o dono: "O usuário thatcher não tem acesso para poder finalizar o
    produto"; "isso tem que se basear na configuração de grupo", "não pode ter uma trava", "se
    marcar que é para ver é para ver"): o Pedidos inteiro e quem tem a linha Pedidos › Manutenção
    dos grupos com Ver e Editar (Excluir liga os dois; `deps.erp.require_manutencao_grava`,
    `erp_acesso.edita_manutencao`, sem exigir a aba Produtos do Estoque) gravam o Técnico, o
    Serviço e o Valor (PATCH), leem a prévia e finalizam (POST, com o Tentar de novo) — só nas
    linhas que a pessoa vê na lista (a cerca da leitura, `_na_cerca`: o lançamento fora dela, ou
    sem número e fora do estoque, recebe o mesmo 404 do que não existe). O armazém da janela não é
    cortado pelas tags da pessoa (quem cuida das devoluções finaliza as de todos; o Novo volta ao
    armazém da peça). A lista manda `pode_editar` pela mesma régua. Ver sem Editar continua só
    leitura (403). O Financeiro (M-866) continua só do administrador. O Histórico grava a pessoa,
    como sempre.
    17/12/2026: o POST /manutencao/do-estoque vale também pela caixinha do grupo
    (`erp_acesso.manda_do_estoque`, a linha Pedidos › Manutenção "editar" e a aba Produtos), dentro
    das tags de estoque e dos centros de custo da pessoa.

A GRAVAÇÃO muda SÓ `tecnico`, `servico` e `custo_manutencao` do lançamento (os mesmos campos da
Devolução): nada no débito da tela Reembolso, no estoque ou no Bling, por decisão da coordenação
(10/12/2026). O Histórico é o de sempre: o gatilho `historico_captura` grava o antes e o depois da
linha da `devolutions`, com a pessoa (como no PATCH da Devolução), e o evento leva o nome da ação
(historico/nomes.ACOES). Recusas: 404 lancamento_nao_encontrado; 409 fora_da_manutencao (mudou de
condição na Devolução); 422 tecnico_fora_do_cadastro / servico_fora_do_cadastro / valor_invalido.
Depois de finalizado (M-695), Técnico, Serviço e Valor continuam editáveis aqui (o Reembolso usa o
Valor) na linha antiga. M-838: a peça da parte B já finalizada (Resolvido) não muda mais os serviços
(409 ja_finalizada; a lista manda `servicos_travados`): o valor refeito fora da Manutenção zeraria a
cobrança do chamado.

M-695 (Prévia 130 Parte C), M-838 e M-863: a janela "Finalizar manutenção" devolve a peça ao
estoque do DaVinci (Novo no próprio código, Salvado e Sucata num z novo) e resolve o MESMO
lançamento; as regras e a ordem das gravações estão em services/manutencao_finalizar.py. As duas
rotas são de gravação (`require_manutencao_grava`, 18/12/2026: o Pedidos inteiro e a caixinha
Editar da linha Pedidos › Manutenção, na cerca da lista): Ver sem Editar recebe 403 até na prévia.
Celular: no Novo, nunca .cd nem .dv; no Salvado e na Sucata (18/12/2026), o .dv vale (o .cd, nunca).
A lista ganha `finalizado_resumo` (a dica da coluna Finalizado), `pode_finalizar` e
`estoque_status`.

M-862 (14/12/2026): cada item leva `entrada` (ISO com o fuso), a data e a hora em que a peça entrou
em Manutenção (`devolutions.manutencao_entrou_em`, gravada uma vez pelo modelo): a coluna Data da
tela. `data` continua sendo o dia da venda (o filtro Data da barra e a ordem da lista).

M-866 (14/12/2026): no alto, `pode_financeiro` = é administrador (a tela desenha a coluna e o botão
Financeiro). Só para ele, cada item leva `financeiro_lancado_em` (ISO, ou null) e `pode_financeiro`
(finalizada e ainda sem conta). Lançar é outra rota: routers/manutencao_financeiro.py.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db import get_session
from app.deps.auth import require_active_user
from app.deps.erp import require_manutencao_grava, require_pedidos_manutencao
from app.models import BlingOrder, Devolution, Store, User, UserRole
from app.services import erp_acesso
from app.services import estoque_consulta_produto as consulta_produto
from app.services import manutencao_do_estoque as mde
from app.services import manutencao_finalizar as mf
from app.services import manutencao_financeiro as financeiro
from app.services import pedido_manutencao as pm
from app.services.plataformas import (
    codigo_da_plataforma,
    nome_da_plataforma,
    plataformas_do_cadastro,
)
from app.services.sku_tags import tags_da_pessoa

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
# 10/12/2026: o operador de estoque sem a caixinha não lê a Manutenção (custo e valor). M-1015: a
# caixinha é a da linha Pedidos › Manutenção (`pedidos_manutencao`), não mais a da Pedidos.
Le = Annotated[User, Depends(require_pedidos_manutencao)]
# 18/12/2026: grava o Pedidos inteiro e quem tem a caixinha Editar da linha Pedidos › Manutenção
# dos grupos (antes, `require_erp_pedidos`: só o Pedidos inteiro). A linha ainda passa pela cerca
# da lista (`_so_na_cerca`).
Grava = Annotated[User, Depends(require_manutencao_grava)]

_BRT = ZoneInfo("America/Sao_Paulo")
# A plataforma pelo marketplace da loja do pedido; sem loja, pela 1ª palavra da conta
# ("Shopee ATV"). M-772: o código é a chave e o nome que aparece é o Nome de Cadastros ›
# Plataformas (services/plataformas.py); a 1ª palavra da conta vale pelo código, pelo Nome do
# cadastro (sem diferenciar maiúsculas) ou por um destes apelidos.
APELIDOS_DA_CONTA = {"mercado": "ml", "meli": "ml"}
logger = structlog.get_logger(__name__)

VALOR_INVALIDO = "Digite só o número, por exemplo 150,00."


def _txt(v: str | None) -> str:
    return (v or "").strip()


def _dia(v: datetime | None) -> str | None:
    """O dia em Brasília (aaaa-mm-dd): a venda das 22:30 daqui não vira o dia seguinte."""
    if v is None:
        return None
    if v.tzinfo is None:
        return v.date().isoformat()
    return v.astimezone(_BRT).date().isoformat()


def _entrada(d: Devolution) -> str | None:
    """A data e a hora em que a peça entrou em Manutenção (M-862), em ISO com o fuso de Brasília;
    a linha criada na hora da troca do programa, ainda sem a data, o dia do lançamento."""
    v = d.manutencao_entrou_em or d.created_at
    if v is None:
        return None
    return (v if v.tzinfo else v.replace(tzinfo=UTC)).astimezone(_BRT).isoformat()


def _codigo_plataforma(marketplace: Any, conta: str, cadastro: list[dict]) -> str | None:
    """O código da plataforma do lançamento, sempre um do cadastro; fora do cadastro, None."""
    codigos = {p["codigo"] for p in cadastro}
    chave = codigo_da_plataforma(getattr(marketplace, "value", marketplace) or "")
    if chave in codigos:
        return chave
    primeira = conta.split()[0].casefold() if conta.split() else ""
    if not primeira:
        return None
    apelido = APELIDOS_DA_CONTA.get(primeira)
    if apelido in codigos:
        return apelido
    for p in cadastro:
        if primeira in (str(p["codigo"]).casefold(), str(p["nome"]).strip().casefold()):
            return p["codigo"]
    return None


async def _pedidos(session: AsyncSession, numeros: set[str]) -> dict[str, dict[str, Any]]:
    """{número do sistema: o marketplace, a data e a loja do pedido}, numa consulta (a 1ª linha do
    pedido: as de item repetem o cabeçalho)."""
    if not numeros:
        return {}
    # A loja: a do pedido; sem ela, a de mesmo id do Bling (como o painel da Devolução).
    s3 = aliased(Store)
    loja = (
        select(s3.id)
        .where(cast(s3.bling_store_id, Text) == BlingOrder.loja)
        .limit(1)
        .scalar_subquery()
    )
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.numeroloja,
                BlingOrder.data,
                Store.marketplace,
                Store.apelido_override,
            )
            .outerjoin(Store, Store.id == func.coalesce(BlingOrder.store_id, loja))
            .where(BlingOrder.numero.in_(sorted(numeros)))
            .order_by(BlingOrder.numero, BlingOrder.id)
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for numero, numeroloja, data, marketplace, apelido in linhas:
        if numero in out:
            continue
        out[numero] = {
            "numeroloja": numeroloja,
            "data": data,
            "marketplace": marketplace,
            "apelido": apelido,
        }
    return out


async def _na_cerca(
    session: AsyncSession, user: User, linhas: list[Devolution]
) -> list[Devolution]:
    """O Pedidos inteiro vê tudo; o de consulta, só os lançamentos de pedido dentro da cerca."""
    if erp_acesso.liberado(user) or user.role == UserRole.ADMIN:
        return linhas
    from app.services.pedidos_consulta import numeros_na_cerca

    numeros = sorted({_txt(d.pedido_bling) for d in linhas if _txt(d.pedido_bling)})
    # 17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): a Manutenção é um dos
    # destinos da devolução: quem faz a devolução pelos grupos vê a peça do pedido de outra tag fora
    # do envio (`sem_tag_de_quem_devolve`), só com a equipe. 18/12/2026: a MESMA cerca vale também
    # para gravar (PATCH, prévia e Finalizar de quem tem Editar na linha Pedidos › Manutenção dos
    # grupos), de propósito: ela cuida das devoluções de todos e o Finalizar cria z e dá entrada.
    dentro = set(await numeros_na_cerca(session, user, numeros, sem_tag_de_quem_devolve=True))
    # 16/12/2026: a peça que saiu do Estoque não tem pedido nem conta; quem é do estoque (tem tag de
    # envio) a vê, as equipes de venda não.
    do_estoque = bool(tags_da_pessoa(user.stock_tags))
    return [
        d for d in linhas if _txt(d.pedido_bling) in dentro or (do_estoque and mde.do_estoque(d))
    ]


MSG_NAO_ENCONTRADO = "Lançamento não encontrado: atualize a lista."


async def _so_na_cerca(session: AsyncSession, user: User, lancamento_id: UUID) -> None:
    """18/12/2026: quem grava pela caixinha do grupo (não o Pedidos inteiro) só grava nas linhas que
    vê na lista (`_na_cerca`, a mesma cerca da leitura). Fora dela, ou sem o lançamento: o mesmo 404
    (não diz se existe). A linha lida aqui sai da sessão: a rota a lê de novo com a trava dela (FOR
    UPDATE), sem o retrato de antes da trava."""
    if erp_acesso.liberado(user):
        return
    d = await session.get(Devolution, lancamento_id)
    dentro = d is not None and bool(await _na_cerca(session, user, [d]))
    if d is not None:
        session.expunge(d)
    if not dentro:
        raise _recusa(404, "lancamento_nao_encontrado", MSG_NAO_ENCONTRADO)


def _finalizado(d: Devolution) -> str | None:
    """O único lugar da coluna Finalizado: a data em que a peça voltou do técnico, a mesma "data
    de fechamento" da Devolução (routers/devolucoes_painel._fechado_em: a entrada no estoque, não
    estornada, ou o dia do lançamento); com o técnico (ou com a entrada pendente), None = "—".
    M-695: a linha finalizada pela janela, o dia em que foi finalizada
    (manutencao_finalizar.dia_finalizado; Resolvido e data só quando a entrada terminou)."""
    return mf.dia_finalizado(d)


def _do_financeiro(d: Devolution) -> dict[str, Any]:
    """A coluna Financeiro (M-866): quando a peça entrou numa conta a pagar e, sem conta, se já pode
    entrar (finalizada). As regras são as do lançar: services/manutencao_financeiro."""
    lancada = financeiro.lancado_em(d)
    return {
        "financeiro_lancado_em": lancada.isoformat() if lancada else None,
        "pode_financeiro": financeiro.pode_lancar(d),
    }


@router.get("/manutencao")
async def lista(session: Sessao, user: Le) -> dict[str, Any]:
    from app.services.produto_tag_envio import tags_gravadas
    from app.services.sku_tag_envio import tags_de_envio

    # M-772: o cadastro de Plataformas, lido uma vez (o nome de cada linha vem dele).
    cadastro = await plataformas_do_cadastro(session)
    linhas = (
        (
            await session.execute(
                select(Devolution)
                # M-838: a linha antiga pela condição; a peça da parte B (M-834) em Manutenção ou
                # já finalizada por aqui.
                .where(pm.filtro_da_lista())
                .order_by(Devolution.created_at.desc(), Devolution.id)
            )
        )
        .scalars()
        .all()
    )
    linhas = await _na_cerca(session, user, list(linhas))
    pedidos = await _pedidos(
        session, {_txt(d.pedido_bling) for d in linhas if _txt(d.pedido_bling)}
    )
    estoque = await pm.ler_estoque() if linhas else {}
    tags = await tags_de_envio(session)
    gravadas = await tags_gravadas(session)
    centros = await pm.centros_das_pecas(session, (_txt(d.sku) for d in linhas))
    criados = await mf.criados_aqui(session, linhas)
    servicos = await pm.servicos_do_cadastro(session)
    # M-866: a coluna e o botão Financeiro são só do administrador; para os outros, nada dele vai.
    admin = user.role == UserRole.ADMIN
    itens = []
    for d in linhas:
        conta = _txt(d.conta)
        p = pedidos.get(_txt(d.pedido_bling)) or {}
        cc = pm.codigo_e_custo(d.sku, d.quantidade, d.custo_produto, estoque, tags)
        plataforma = _codigo_plataforma(p.get("marketplace"), conta, cadastro)
        itens.append(
            {
                "id": str(d.id),
                "pedido_bling": _txt(d.pedido_bling) or None,
                "pedido_marketplace": _txt(d.pedido_marketplace)
                or _txt(p.get("numeroloja"))
                or None,
                # M-772: o Nome do cadastro (a tela mostra e filtra por ele) e o código (a chave).
                "plataforma": nome_da_plataforma(plataforma, cadastro) if plataforma else None,
                "plataforma_codigo": plataforma,
                "conta": conta or _txt(p.get("apelido")) or None,
                # O dia da VENDA (o filtro Data da barra e a ordem da lista).
                # A peça que saiu do Estoque não tem venda: o dia em que saiu.
                "data": _dia(p.get("data") or (d.data if mde.do_estoque(d) else None)),
                # 16/12/2026: a peça veio do Estoque, sem pedido (a tela escreve "Estoque" no lugar
                # do número) e o defeito escrito na janela.
                "do_estoque": mde.do_estoque(d),
                "defeito": (_txt(d.observacao) or None) if mde.do_estoque(d) else None,
                # M-862: quando a peça entrou em Manutenção (a coluna Data), com o fuso.
                "entrada": _entrada(d),
                # M-784: a Descrição do cadastro do Estoque (pelo número do código); sem cadastro,
                # o texto escrito na Devolução.
                "produto": pm.descricao_do_estoque(d.sku, estoque, tags)
                or _txt(d.produtos)
                or None,
                "quantidade": max(1, int(d.quantidade or 1)),
                # Sempre sem a tag de envio (dg053.sp → dg053; dg023.ci+a004.ci → dg023+a004).
                "codigo": cc.codigo,
                "custo": cc.custo,
                "custo_dica": cc.custo_dica,
                "centro": centros.get(_txt(d.sku)),
                "tecnico": _txt(d.tecnico) or None,
                # M-838: os serviços da peça (vários, cada um com o valor e o máximo do cadastro
                # agora); a célula mostra os nomes por vírgula e o Valor é a soma.
                "servicos": [
                    {"nome": x.nome, "valor": x.valor, "maximo": x.maximo}
                    for x in pm.servicos_lancados(d, servicos)
                ],
                "servico": _txt(d.servico) or None,
                # A peça da parte B já finalizada: a célula Serviço não abre (o PATCH recusa).
                "servicos_travados": pm.servicos_travados(d),
                "valor": d.custo_manutencao,
                "finalizado": _finalizado(d),
                # M-695: a dica da coluna, o botão Finalizar e a entrada no estoque.
                "finalizado_resumo": mf.resumo(d, tags, gravadas, criado=d.id in criados),
                "pode_finalizar": mf.pode_finalizar(d),
                # M-838: a criação do z ou a entrada não terminou: o botão abre a janela com o
                # Tentar de novo.
                "tentar_de_novo": mf.tentar_de_novo(d),
                "estoque_status": mf.dsr.status_estoque(d),
                **(_do_financeiro(d) if admin else {}),
            }
        )
    return {
        "itens": itens,
        "tecnicos": await pm.tecnicos_do_cadastro(session),
        # M-838: TODOS os serviços do cadastro (sem o filtro por centro), com o Valor máximo.
        "servicos": [
            {
                "nome": s.nome,
                "valor_maximo": float(s.valor_maximo) if s.valor_maximo is not None else None,
            }
            for s in servicos
        ],
        "estoque_lido": estoque is not None,
        # 18/12/2026: a caixinha Editar da linha Pedidos › Manutenção dos grupos também grava.
        "pode_editar": erp_acesso.edita_manutencao(user),
        "pode_financeiro": admin,
    }


class ServicoIn(BaseModel):
    nome: str = Field(max_length=pm.NOME_MAX)
    valor: float | None = None


class ManutencaoIn(BaseModel):
    tecnico: str | None = Field(default=None, max_length=pm.NOME_MAX)
    # M-838: os serviços da peça, vários, cada um com o valor (≤ o máximo do cadastro). [] apaga.
    servicos: list[ServicoIn] | None = Field(default=None, max_length=50)
    # Antes da M-838 a tela mandava um Serviço só e o Valor digitado: a aba aberta antes do F5.
    servico: str | None = Field(default=None, max_length=pm.NOME_MAX)
    valor: float | None = None


def _recusa(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


MSG_GANCHO = "O chamado do pedido não respondeu: nada foi gravado. Tente de novo em instantes."
TELA_VELHA = "A Manutenção mudou: atualize a página (F5) e escolha os serviços de novo."
JA_FINALIZADA = "Esta peça já foi finalizada: os serviços dela não mudam mais. Atualize a lista."


def _servicos_conferidos(
    pedidos: list[ServicoIn], cadastro: list[pm.ServicoDoCadastro], ja: list[pm.ServicoLancado]
) -> list[dict[str, Any]]:
    """[{nome, valor}] conferidos: cada nome do cadastro (o que já estava gravado na peça pode
    ficar), uma vez só; cada valor > 0 e ≤ o máximo do cadastro ("Limpeza: máximo R$ 40,00")."""
    gravados = {x.nome.casefold(): x for x in ja}
    out: list[dict[str, Any]] = []
    vistos: set[str] = set()
    for item in pedidos:
        nome = pm.nome_gravado(item.nome)
        if nome is None:
            continue
        chave = nome.casefold()
        if chave in vistos:
            raise _recusa(422, "servico_repetido", f'"{nome}" está duas vezes.')
        vistos.add(chave)
        do_cadastro = next((s for s in cadastro if s.nome.casefold() == chave), None)
        maximo = do_cadastro.valor_maximo if do_cadastro is not None else None
        if do_cadastro is None:
            velho = gravados.get(chave)
            if velho is None or velho.valor != item.valor:
                raise _recusa(
                    422, "servico_fora_do_cadastro", f'"{nome}" não está no cadastro de serviços.'
                )
            nome = velho.nome
        else:
            nome = do_cadastro.nome
        v = item.valor
        if v is None or not math.isfinite(v) or v <= 0 or v > pm.VALOR_MAX:
            raise _recusa(422, "valor_invalido", f"{nome}: {VALOR_INVALIDO}")
        if maximo is not None and pm.valor_gravado(v) > float(maximo):
            raise _recusa(422, "acima_do_maximo", pm.frase_maximo(nome, maximo))
        out.append({"nome": nome, "valor": pm.valor_gravado(v)})
    return out


@router.patch("/manutencao/{lancamento_id}")
async def gravar(
    lancamento_id: UUID, corpo: ManutencaoIn, session: Sessao, user: Grava
) -> dict[str, Any]:
    from app.services import devolucao_pecas

    await _so_na_cerca(session, user, lancamento_id)
    mudou = corpo.model_fields_set
    if "servicos" in mudou:
        # Conferência no ar 14/12: a trava do PEDIDO antes da da linha, na mesma ordem do Salvar
        # da janela, da E e do Finalizar (sem deadlock). Gravar os serviços chama o gancho do
        # chamado (parte C), que lê e abre o chamado do pedido: duas gravações juntas em peças do
        # mesmo pedido não abrem dois chamados nem somam a outra peça com o valor velho.
        numero = _txt(
            (
                await session.execute(
                    select(Devolution.pedido_bling).where(Devolution.id == lancamento_id)
                )
            ).scalar_one_or_none()
        )
        if numero:
            await devolucao_pecas._lock(session, numero)
    chamado: dict[str, Any] | None = None
    # Travada até o commit: duas abas gravando ao mesmo tempo não misturam os serviços de uma com
    # o Valor da outra (o gancho do chamado pode levar alguns segundos).
    d = await session.get(Devolution, lancamento_id, with_for_update=True)
    if d is None:
        raise _recusa(404, "lancamento_nao_encontrado", MSG_NAO_ENCONTRADO)
    if not pm.na_lista(d):
        raise _recusa(
            409,
            "fora_da_manutencao",
            "Este lançamento não está mais em Manutenção: atualize a lista.",
        )
    if mudou & {"servico", "valor"}:
        # A aba de antes da M-838 (um Serviço e o Valor digitado): nada gravado.
        raise _recusa(409, "tela_velha", TELA_VELHA)
    if "tecnico" in mudou:
        nome = pm.nome_gravado(corpo.tecnico)
        # O nome que já está no lançamento (escrito na Devolução) fica; um novo só do cadastro.
        if (
            nome is not None
            and nome != _txt(d.tecnico)
            and nome not in await pm.tecnicos_do_cadastro(session)
        ):
            raise _recusa(
                422, "tecnico_fora_do_cadastro", f'"{nome}" não está no cadastro de técnicos.'
            )
        d.tecnico = nome
    if "servicos" in mudou and pm.servicos_travados(d):
        # A peça já finalizada (Resolvido): o chamado já cobra por estes serviços; refazer o
        # valor com a peça fora da Manutenção zeraria a cobrança. Nada gravado.
        raise _recusa(409, "ja_finalizada", JA_FINALIZADA)
    if "servicos" in mudou:
        cadastro = await pm.servicos_do_cadastro(session)
        lista = _servicos_conferidos(
            corpo.servicos or [], cadastro, pm.servicos_lancados(d, cadastro)
        )
        # A lista vai para a peça (parte B): peca_servicos, custo_manutencao = a soma, servico =
        # os nomes por vírgula e o valor que o chamado cobra. NÃO cria mais linha em Reembolsos
        # (M-838 item A: ela nasce do chamado reembolsado, parte C).
        devolucao_pecas.gravar_servicos(d, lista)
        if d.peca_situacao_id is not None and _txt(d.pedido_bling):
            # A peça da parte B: o chamado refaz o valor (o gancho da parte C). Falhou = nada
            # gravado (o contrato da parte B).
            try:
                chamado = await devolucao_pecas.depois_de_gravar(
                    session, _txt(d.pedido_bling), pecas=[d], motivo="manutencao"
                )
            except Exception as e:  # noqa: BLE001
                await session.rollback()
                logger.warning(
                    "pedido_manutencao.gancho_falhou", id=str(lancamento_id), erro=type(e).__name__
                )
                raise _recusa(503, "chamado_fora", MSG_GANCHO) from e
    await session.commit()
    cadastro = await pm.servicos_do_cadastro(session)
    out: dict[str, Any] = {
        "id": str(d.id),
        "tecnico": _txt(d.tecnico) or None,
        "servicos": [
            {"nome": x.nome, "valor": x.valor, "maximo": x.maximo}
            for x in pm.servicos_lancados(d, cadastro)
        ],
        "servico": _txt(d.servico) or None,
        "valor": d.custo_manutencao,
    }
    if chamado is not None:
        # O pedaço "chamado" da parte C (contrato §5): com acao "erro", a tela mostra a frase dela
        # (os serviços ficaram gravados; o chamado não foi aberto/refeito).
        out["chamado"] = chamado
    return out


# --------------------------------------------------------------- 16/12/2026: a peça do Estoque


class DoEstoqueIn(BaseModel):
    sku: Any = None
    quantidade: Any = None
    observacao: Any = None


@router.post("/manutencao/do-estoque")
async def mandar_do_estoque(
    corpo: DoEstoqueIn,
    session: Sessao,
    user: Annotated[User, Depends(require_active_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    """O botão "Manutenção" do quadro do Estoque: a peça sai do Estoque e entra na lista, sem
    pedido (services/manutencao_do_estoque).

    17/12/2026 (Eduardo: "nao fique so para admin"): também o botão da página do produto no
    Estoque › Produtos dos grupos, pela caixinha do grupo (erp_acesso.manda_do_estoque: a linha
    Pedidos › Manutenção "editar" e a aba Produtos do Estoque), só com um código das tags de estoque
    e dos centros de custo da pessoa (fora: o mesmo 404 da página do produto)."""
    if not erp_acesso.manda_do_estoque(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    chave = _chave_da_tela(idempotency_key)
    sku = corpo.sku
    if not erp_acesso.liberado(user):
        try:
            sku = await consulta_produto.codigo_na_cerca(session, user, corpo.sku)
        except consulta_produto.NaoEncontradoError:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail={"code": "produto_nao_encontrado", "message": "Produto não encontrado."},
            ) from None
        except consulta_produto.mov.ErpForaError:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "estoque_fora", "message": mde.MSG_SEM_RESPOSTA},
            ) from None
    try:
        return await mde.mandar(
            session,
            user,
            chave=chave,
            sku=sku,
            quantidade=corpo.quantidade,
            observacao=corpo.observacao,
        )
    except mf.RecusaError as e:
        await session.rollback()
        raise HTTPException(e.status, detail=e.detail()) from None


# --------------------------------------------------------------- M-695: Finalizar manutenção


class FinalizarIn(BaseModel):
    condicao: str | None = Field(default=None, max_length=20)
    # A tag de envio do armazém escolhido (".pi" ou "pi"): obrigatório nas 3 condições.
    armazem: str | None = Field(default=None, max_length=60)
    campos: dict[str, Any] | None = None


def _chave_da_tela(idempotency_key: str | None) -> str:
    """A chave da tela (8 a 100 letras), como nas alterações do pedido: o 2º clique, a outra aba
    e o reenvio da tela mandam a mesma; a trava de verdade é a da linha (FOR UPDATE + a data de
    finalizada no mesmo commit do "conferindo"), que vale também com chaves diferentes."""
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise _recusa(422, "idempotency_key", "Chave da tela ausente.")
    return chave


@router.get("/manutencao/{lancamento_id}/finalizar")
async def previa_finalizar(lancamento_id: UUID, session: Sessao, user: Grava) -> dict[str, Any]:
    d = await session.get(Devolution, lancamento_id)
    # 18/12/2026: quem grava pela caixinha do grupo, só nas linhas da lista dela (o mesmo 404).
    if d is None or (not erp_acesso.liberado(user) and not await _na_cerca(session, user, [d])):
        raise _recusa(404, "lancamento_nao_encontrado", mf.MSG_NAO_ENCONTRADO)
    try:
        return await mf.previa(session, d)
    except mf.RecusaError as e:
        raise HTTPException(e.status, detail=e.detail()) from None


@router.post("/manutencao/{lancamento_id}/finalizar")
async def finalizar(
    lancamento_id: UUID,
    corpo: FinalizarIn,
    session: Sessao,
    user: Grava,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    # 18/12/2026: quem finaliza pela caixinha do grupo, só nas linhas da lista dela; vale também
    # para o Tentar de novo (a mesma rota).
    await _so_na_cerca(session, user, lancamento_id)
    try:
        return await mf.finalizar(
            session,
            lancamento_id,
            user,
            condicao=corpo.condicao,
            armazem=corpo.armazem,
            campos=corpo.campos,
        )
    except mf.RecusaError as e:
        await session.rollback()
        mf.logger.info(
            "manutencao_finalizar.recusada", id=str(lancamento_id), code=e.code, chave=chave
        )
        raise HTTPException(e.status, detail=e.detail()) from None
