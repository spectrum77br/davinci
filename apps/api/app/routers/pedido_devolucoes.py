"""Pedidos › subaba Devolução (M-867, Prévia 154 parte A, aprovada em 14/12/2026).

  GET   /api/pedidos-venda/devolucoes                     → a lista inteira, uma linha por peça (a
        tela filtra, ordena e pagina)
        → 200 {"pode_financeiro", "estoque_lido", "itens": [...]}
  POST  /api/pedidos-venda/devolucoes/financeiro/previa   {"pedidos": [{"numero", "bling_id"}]}
        → 200 {"linhas": [...], "total", "centro_custo": null, "regra"}; não grava
  POST  /api/pedidos-venda/devolucoes/financeiro          + `Idempotency-Key`
        {"pedidos": [...], "agente_id", "vencimento", "total"?}
        → 201 {"conta_id", "lancado_em", "total", "linhas"}

(A devolução de UM pedido, a janela da M-834, é outra rota: routers/pedido_devolucao.py.)

Equipe e Centro de custo (M-1003, Prévia 179 parte A, 17/12/2026): cada peça leva `equipe` (o
Nome, no cadastro Venda › Equipe, da equipe da loja do pedido; null sem) e `centro_custo` (o Centro
de custo do PRODUTO da peça; null sem), e a lista vem cortada pela cerca de centro de custo da
pessoa (services/centro_custo_acesso: quem tem só Mala recebe só as peças de Mala; peça sem centro,
só quem vê todos). As duas cercas valem juntas; o pedido sem nenhuma peça liberada some. Agrupar
por pedido é só da tela.

A busca (17/12/2026): a tela procura na lista inteira da pessoa pelo número (do sistema e do
marketplace), pelo nome do cliente (`cliente`, o `nome_destinatario` do pedido, só para a busca),
pelo código e pela descrição; a cerca é esta mesma, nada muda aqui. Sem o nome para quem o grupo
fecha a coluna Cliente da Pedidos.

Quem lê (M-959, 16/12/2026): o Pedidos inteiro e quem tem a linha Devoluções dos grupos
(`devolucoes` Ver, a mesma da tela Devoluções), este com a cerca da equipe; a tag de estoque não
corta (17/12/2026, igual à tela Devoluções: regras.na_cerca). Esta lista só consulta: mover
(`devolucoes_mover`) e resolver (`devolucoes_resolver`) são de /api/devolutions e de
/api/devolucoes-painel. O Financeiro é só do administrador: as duas rotas dele recusam os outros
(403) e a lista manda `financeiro` vazio para quem não é. As regras (qual pedido é o da peça, quem
pode ser lançado, as travas) estão em services/devolucao_financeiro.py.
Recusas: {"detail": {"code", "message"}}.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.deps.erp import require_pedidos_devolucao
from app.models import CentroCusto, Devolution, User, UserRole
from app.routers.pedido_manutencao import _codigo_plataforma, _dia, _txt
from app.services import (
    acesso_colunas,
    centro_custo_acesso,
    equipes,
    financeiro_lancar,
    pedidos_consulta,
)
from app.services import devolucao_financeiro as regras
from app.services import pedido_manutencao as pm
from app.services.plataformas import nome_da_plataforma, plataformas_do_cadastro

router = APIRouter(prefix="/api/pedidos-venda/devolucoes", tags=["pedidos"])
logger = structlog.get_logger()

Sessao = Annotated[AsyncSession, Depends(get_session)]
Le = Annotated[User, Depends(require_pedidos_devolucao)]
Admin = Annotated[User, Depends(require_admin)]


@router.get("")
async def lista(session: Sessao, user: Le) -> dict[str, Any]:
    from app.services.sku_tag_envio import tags_de_envio

    admin = user.role == UserRole.ADMIN
    cadastro = await plataformas_do_cadastro(session)
    pedidos = await regras.ler_pedidos(session, com_financeiro=admin)
    dentro = await regras.na_cerca(session, user, pedidos)
    # Da devolução mais nova para a mais velha (no empate, sempre na mesma ordem).
    linhas = sorted(
        ((d, p) for p in pedidos.values() if p.chave in dentro for d in p.na_lista),
        key=lambda x: (-x[0].created_at.timestamp(), str(x[0].id)),
    )
    # M-1003: o centro do produto de cada peça (o mesmo mapa serve para a coluna e para a cerca de
    # centro) e a equipe da loja de cada pedido. Sem peça, nada disso é lido.
    centros: dict[str, CentroCusto | None] = {}
    if linhas:
        cerca = await centro_custo_acesso.da_pessoa(session, user)
        centros = await _centros_das_pecas(session, [d for d, _p in linhas], cerca)
        if cerca is not None:
            # Só as peças do centro liberado: sem código ou sem centro, só quem vê todos.
            linhas = [(d, p) for d, p in linhas if cerca.permite(centros.get(_txt(d.sku)))]
    nomes_equipes = await equipes.nomes_das_lojas(session, (p.loja for _d, p in linhas))
    estoque = await pm.ler_estoque() if linhas else {}
    tags = await tags_de_envio(session)
    lojas = await regras.lojas_dos_pedidos(session, pedidos.values())
    estados = {k: regras.estado(p) for k, p in pedidos.items()} if admin else {}
    # O grupo que fecha a coluna Cliente da Pedidos também fecha o nome aqui (como o Total na janela
    # da devolução, routers/pedido_devolucao._sem_o_cortado): a busca dela acha pelo número, pelo
    # código e pela descrição, não pelo nome.
    com_nome = "buyer" not in acesso_colunas.campos_cortados(user, pedidos_consulta.TABELA)
    itens = []
    for d, p in linhas:
        conta = _txt(d.conta)
        cc = pm.codigo_e_custo(d.sku, d.quantidade, d.custo_produto, estoque, tags)
        marketplace, apelido = lojas[p.chave]
        plataforma = _codigo_plataforma(marketplace, conta, cadastro)
        estado = estados.get(p.chave)
        lancado = p.financeiro.lancado_em if estado == regras.LANCADO and p.financeiro else None
        quando = regras.em_brasilia(d.created_at)
        centro = centros.get(_txt(d.sku))
        itens.append(
            {
                "id": str(d.id),
                # A chave do pedido para o Financeiro: (pedido_bling, bling_id).
                "pedido_bling": p.numero,
                "bling_id": p.bling_id,
                "pedido_marketplace": _txt(d.pedido_marketplace) or _txt(p.numeroloja) or None,
                # 17/12/2026 (Eduardo: a thatcher "tem que achar pelo nome"): o nome do cliente do
                # pedido, o mesmo do Cliente da aba Pedidos, SÓ para a caixa de busca da subaba. A
                # tela não o mostra em coluna e o Excel não o leva. CPF, telefone e endereço: nunca.
                "cliente": (_txt(p.cliente) or None) if com_nome else None,
                "plataforma": nome_da_plataforma(plataforma, cadastro) if plataforma else None,
                "plataforma_codigo": plataforma,
                "conta": conta or _txt(apelido) or None,
                # M-1003: os nomes de agora (null sem). A tela agrupa e mostra; não corta nada.
                "equipe": nomes_equipes.get(p.loja) if p.loja else None,
                "centro_custo": centro.nome if centro is not None else None,
                "descricao": pm.descricao_do_estoque(d.sku, estoque, tags)
                or _txt(d.produtos)
                or None,
                "codigo": cc.codigo,
                "custo": cc.custo,
                "custo_dica": cc.custo_dica,
                "data_devolucao": quando,
                "dia_devolucao": quando[:10] if quando else None,
                "data_pedido": _dia(p.data),
                "situacao": regras.SITUACOES[p.situacao],
                "situacao_id": p.situacao,
                "financeiro": estado,
                "financeiro_lancado_em": regras.em_brasilia(lancado),
                "pode_financeiro": estado == regras.PODE,
            }
        )
    return {"pode_financeiro": admin, "estoque_lido": estoque is not None, "itens": itens}


async def _centros_das_pecas(
    session: AsyncSession,
    pecas: list[Devolution],
    cerca: centro_custo_acesso.CercaCentros | None,
) -> dict[str, CentroCusto | None]:
    """{código da peça (.strip(), maiúsculas como vieram): o centro do produto}, uma leitura para a
    lista toda (em lotes). Falhou: com cerca, 503 (nunca "tudo"); sem cerca, a lista segue com o
    centro vazio e o aviso fica no log."""
    try:
        return await centro_custo_acesso.centros_em_lotes(session, (d.sku for d in pecas))
    except Exception as e:  # noqa: BLE001 — sem o centro, quem tem cerca não vê nada
        logger.warning(
            "pedido_devolucoes.centro_sem_leitura", erro=type(e).__name__, cercado=cerca is not None
        )
        if cerca is not None:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": centro_custo_acesso.CODE_SEM_LEITURA,
                    "message": centro_custo_acesso.MSG_SEM_LEITURA,
                },
            ) from None
        return {}


class PedidoIn(BaseModel):
    numero: str = Field(min_length=1, max_length=40)
    bling_id: int = Field(gt=0, lt=2**63)


class PreviaIn(BaseModel):
    pedidos: list[PedidoIn]  # o teto (MAX_PEDIDOS) é do serviço, com a frase da tela

    def chaves(self) -> list[regras.Chave]:
        return [(p.numero, p.bling_id) for p in self.pedidos]


class LancarIn(PreviaIn):
    agente_id: UUID
    vencimento: date
    # O total que a pessoa viu na janela: mudou nesse meio tempo, 409 total_mudou.
    total: Decimal | None = None


@router.post("/financeiro/previa")
async def previa(corpo: PreviaIn, session: Sessao, _admin: Admin) -> dict[str, Any]:
    return await regras.previa(session, corpo.chaves())


@router.post("/financeiro", status_code=status.HTTP_201_CREATED)
async def lancar(
    corpo: LancarIn,
    session: Sessao,
    admin: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = financeiro_lancar.chave_da_tela(idempotency_key)
    try:
        return await regras.lancar(
            session,
            pedidos=corpo.chaves(),
            agente_id=corpo.agente_id,
            vencimento=corpo.vencimento,
            total=corpo.total,
            user=admin,
            chave=chave,
        )
    except Exception:
        await session.rollback()  # nada gravado; solta as travas
        raise
