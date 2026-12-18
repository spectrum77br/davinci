"""Pedidos 2 › resumo do pedido › ALTERAÇÕES e "Alterar" o produto (M-180).

Arquivo da frente ALT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §5. Regras e o passo a passo em
`services/pedido_alteracoes.py`. Tabela: models/pedido_situacao.PedidoAlteracao (migration 0532).

  GET  /api/pedidos-venda/{numero}/alteracoes
       quem vê o Pedidos 2 (`deps.erp.require_erp_pedidos`) → 200
       {"numero", "pode_alterar", "motivo", "alteracoes": [Alteracao…]} (mais nova primeiro).
       SÓ BANCO: não chama nada de fora (abre a cada clique no Número).
  POST /api/pedidos-venda/{numero}/trocar-produto   {"sku_antes", "sku_depois"}
       quem vê o Pedidos 2 E pode a troca de produto do Atendimento (`troca.pode_escrever`;
       senão 403 `sem_permissao_troca`), com `Idempotency-Key` (8–100; sem ela 422
       `idempotency_key`; a mesma chave devolve a mesma alteração; com outro corpo, 409
       `idempotency_conflito`) → 201 {"alteracao", "alteracoes", "pode_alterar"}; recusa → 409
       {"detail": {"code", "message"}} com nada gravado (404 `pedido_nao_encontrado`).

  M-188/M-189/M-190 (30/11/2026):
  GET  /api/pedidos-venda/{numero}/alteracoes também devolve `pode_incluir`, `pode_tirar` e
       `estoque` ({código: {"disponivel", "falta"}}, lido ao vivo, só quando `pode_alterar`).
  GET  /api/pedidos-venda/{numero}/produtos-com-estoque?q=&quantidade=1&sem=a&sem=b[&incluir=1]
       a busca com saldo (a permissão do GET) → {"itens": [{"sku", "nome", "disponivel"}…] (até
       8, A–Z), "total"}. "Trocar por": a quantidade do item, sem o atual; "Incluir": 1, sem os
       do pedido.
  POST /api/pedidos-venda/{numero}/incluir-produto   {"sku"}
  POST /api/pedidos-venda/{numero}/tirar-produto     {"sku", "sku_recebe"}
       sem `sku_recebe` = tirar o ÚNICO produto (o pedido fake fica sem produto), quando o GET
       diz `pode_tirar_o_unico`: desde 17/12/2026 sempre que a lixeira grava só no DaVinci (o de
       fábrica); com a chave de reserva (o PUT na conta), só com os pedidos no ERP próprio.
       O GET e o 201 trazem `sem_produto` (o pedido ficou sem produto da venda pela lixeira;
       continua assim com os produtos que o Incluir puser depois), `total_sem_produto` (o total
       do espelho que ficou: o frete) e `produtos_sem_produto` (os Produtos do espelho: os
       incluídos por aqui, 0 sem nenhum; o Desconto da tela é o mesmo valor).
       as mesmas regras do trocar-produto (Idempotency-Key, 201/409/404/422). Até 11/12/2026
       eram só do administrador (403 `so_administrador`); hoje, de quem altera (ver abaixo).
       O 201 traz `aviso` (texto, senão null) quando o pedido mudou mas o total ou as parcelas
       não ficaram como o pago: a alteração fica gravada e a nota não sai sozinha.

  11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas ... as 3 de vendas"):
  as cinco rotas passam a ser de quem mexe nos produtos do pedido
  (`deps.erp.require_pedido_produtos`: o administrador com o Pedidos inteiro e as três equipes de
  venda; os outros, 403 `erp_sem_acesso`). O Incluir e o Tirar deixam de ser só do administrador e
  a régua do Atendimento (`troca.pode_escrever`) sai daqui. Quem não é administrador só alcança os
  pedidos da cerca dela (as lojas da equipe e as tags de estoque,
  `pedidos_consulta.numeros_na_cerca`); fora dela, 404 `pedido_nao_encontrado`, como um número que
  não existe.

  17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): para quem faz a devolução
  pelos grupos (`pedidos_consulta.faz_devolucao`) a tag do estoque não corta estas rotas fora
  das situações do envio, só a equipe (`_quem_altera`): o Alterar é o passo da devolução do
  produto enviado errado. Em aberto e Em digitação (pedidos_consulta.SITUACOES_DO_ENVIO): a tag.

  15/12/2026 (M-888): a aba Cupom da ficha do pedido.
  GET  /api/pedidos-venda/{numero}/cupom?loja=<id da conta>
       só o Pedidos inteiro (`deps.erp.require_erp_pedidos`, como o frete: as equipes não veem o
       total da venda; 403 `erp_sem_acesso`) → 200 {"numero", "cupom"}: o bloco do brinde da
       oferta, o mesmo da aba Cupom do Atendimento (`atendimento/brinde.bloco_cupom`, M-887), ou
       null (a tela mostra "—"). SÓ BANCO, só leitura. Número que não existe: 404.

  17/12/2026 (M-1012, Prévia 177): a nota do pedido no DaVinci, na aba Pedido da ficha.
  GET  /api/pedidos-venda/{numero}/nota?loja=<id da conta>
       a mesma permissão e o mesmo pedido do Cupom (o mais recente com o número; 404/422 iguais)
       → 200 {"numero", "linhas": ["dd/mm - texto", …]} (a mais nova primeiro; [] = vazia), pelo
       número da plataforma (`services/pedido_nota`). Quem não vê a Margem (`ve_margem`) recebe
       sem as linhas do recado do robô da Margem ("Margem DaVinci:"). SÓ BANCO, só leitura.

O número é o do pedido no sistema (`bling_orders.numero`, só dígitos; fora disso, 422).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos, require_pedido_produtos
from app.models import BlingOrder, Integration, User, UserRole
from app.services import centro_custo_acesso, pedido_nota, pedidos_consulta
from app.services import pedido_alteracoes as svc
from app.services.atendimento import brinde
from app.services.atendimento.painel import ve_margem

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]


async def _quem_altera(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_pedido_produtos)],
) -> User:
    """Quem mexe nos produtos do pedido (o administrador com o Pedidos inteiro e as três equipes
    de venda) e, para quem não é administrador, só nos pedidos da cerca dela.

    17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): para quem faz a
    devolução pelos grupos a tag do estoque só corta aqui nas situações do envio, como na lista
    (`sem_tag_de_quem_devolve`); nas outras, só a equipe. O Alterar é um passo da devolução: o
    produto enviado errado (vendida uma peça, enviada outra) se troca no pedido ANTES de salvar a
    devolução, e a troca devolve ao estoque o que não saiu e baixa o que saiu, também no armazém
    de outra tag. A troca de situação do pedido e o Melhor Envio seguem com a tag
    (routers/pedido_situacoes, melhor_envio_envios)."""
    if user.role != UserRole.ADMIN and numero not in await pedidos_consulta.numeros_na_cerca(
        session, user, [numero], sem_tag_de_quem_devolve=True
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "pedido_nao_encontrado",
                "message": svc.TEXTOS["pedido_nao_encontrado"],
            },
        )
    return user


def _chave_da_tela(idempotency_key: str | None) -> str:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise HTTPException(
            422, detail={"code": "idempotency_key", "message": "Chave da tela ausente."}
        )
    return chave


async def _resposta(session: AsyncSession, numero: str, alteracao, user_flags) -> dict[str, Any]:
    """O corpo do 201: a alteração, a lista e o GET de agora (com o estoque relido)."""
    pode, pode_incluir_tirar = user_flags
    saida = await svc.consultar(session, numero, pode=pode, pode_incluir_tirar=pode_incluir_tirar)
    return {
        "alteracao": svc.alteracao_out(alteracao),
        "alteracoes": saida["alteracoes"],
        "pode_alterar": saida["pode_alterar"],
        "motivo": saida["motivo"],
        "aviso_nota": saida["aviso_nota"],
        "pode_incluir": saida["pode_incluir"],
        "pode_tirar": saida["pode_tirar"],
        "pode_tirar_o_unico": saida["pode_tirar_o_unico"],
        "incluidos": saida["incluidos"],
        "estoque": saida["estoque"],
        "sem_produto": saida["sem_produto"],
        "total_sem_produto": saida["total_sem_produto"],
        "produtos_sem_produto": saida["produtos_sem_produto"],
        # Incluir/Tirar: o PUT valeu, mas o total ou as parcelas mudaram (a nota fica segura).
        "aviso": svc.aviso_da_alteracao(alteracao),
    }


class TrocarProdutoIn(BaseModel):
    sku_antes: str = Field(..., max_length=200)
    sku_depois: str = Field(..., max_length=200)


class IncluirProdutoIn(BaseModel):
    sku: str = Field(..., max_length=200)


class TirarProdutoIn(BaseModel):
    sku: str = Field(..., max_length=200)
    # Vazio = tirar o ÚNICO produto (o pedido fake, quando o GET diz `pode_tirar_o_unico`).
    sku_recebe: str = Field("", max_length=200)


@router.get("/{numero}/alteracoes")
async def alteracoes_do_pedido(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(_quem_altera)],
) -> dict[str, Any]:
    return await svc.consultar(session, numero, pode=True, pode_incluir_tirar=True)


async def _conta(session: AsyncSession, loja: str) -> UUID | None:
    """A conta da venda na lista (`store_id`), quando é uma conta ligada ao DaVinci; senão None
    (o bloco acha a loja pelo pedido)."""
    try:
        conta = UUID(loja)
    except ValueError:
        return None
    return await session.scalar(select(Integration.id).where(Integration.id == conta))


async def _numero_da_plataforma(session: AsyncSession, numero: str) -> str:
    """O número da plataforma (`numeroloja`) do pedido; 404 se o número não existe. O número se
    repete entre anos: vale o pedido mais recente, pela data dele (como em
    `pedido_situacao_historico.bling_id_do_numero`); o excluído, só se não houver outro."""
    linha = (
        await session.execute(
            select(BlingOrder.numeroloja)
            .where(BlingOrder.numero == numero, BlingOrder.item_index == 0)
            .order_by(
                func.lower(func.coalesce(BlingOrder.situacao, "")) == "excluido",
                BlingOrder.data.desc().nullslast(),
            )
            .limit(1)
        )
    ).one_or_none()
    if linha is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "pedido_nao_encontrado",
                "message": svc.TEXTOS["pedido_nao_encontrado"],
            },
        )
    return (linha.numeroloja or "").strip()


@router.get("/{numero}/cupom")
async def cupom_do_pedido(
    numero: Numero,
    session: Sessao,
    _user: Annotated[User, Depends(require_erp_pedidos)],
    loja: Annotated[str, Query(max_length=64)] = "",
) -> dict[str, Any]:
    pedido = await _numero_da_plataforma(session, numero)
    cupom = (
        await brinde.bloco_cupom(session, pedido, await _conta(session, loja)) if pedido else None
    )
    return {"numero": numero, "cupom": cupom}


@router.get("/{numero}/nota")
async def nota_do_pedido(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_erp_pedidos)],
    loja: Annotated[str, Query(max_length=64)] = "",
) -> dict[str, Any]:
    """M-1012: a nota do pedido no DaVinci (a ficha da Pedidos lê ao abrir). Quem não vê a
    Margem recebe sem as linhas do recado do robô da Margem, como no Atendimento."""
    pedido = await _numero_da_plataforma(session, numero)
    linhas = (
        await pedido_nota.linhas(session, pedido, await _conta(session, loja)) if pedido else []
    )
    if not ve_margem(user):
        linhas = [x for x in linhas if "margem davinci:" not in x.lower()]
    return {"numero": numero, "linhas": linhas}


@router.get("/{numero}/produtos-com-estoque")
async def produtos_com_estoque(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(_quem_altera)],
    q: Annotated[str, Query(max_length=120)] = "",
    quantidade: Annotated[int, Query(ge=1, le=100000)] = 1,
    sem: Annotated[list[str] | None, Query(max_length=200)] = None,
    incluir: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    # 11/12/2026: a busca do "Incluir" e a do "Alterar" são pelo NÚMERO do produto (sem o armazém
    # no código), com o saldo do Estoque do DaVinci. `incluir` fica aceito (a tela o manda).
    # M-982 (16/12/2026): só os produtos dos centros de custo da pessoa — a busca vem inteira, o
    # corte é feito e só então ela é cortada nos 8 (o `total` conta só os dela).
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    maximo: dict[str, int] = {} if cerca is None else {"maximo": _BUSCA_INTEIRA}
    if not svc._incluir_pelo_bling():
        try:
            achados = await svc.buscar_pelo_numero(
                session, q, quantidade=quantidade, sem=sem or [], **maximo
            )
        except svc.AlteracaoRecusada as e:
            raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    else:
        achados = await svc.buscar_com_estoque(
            session, q, quantidade=quantidade, sem=sem or [], **maximo
        )
    if cerca is None:
        return achados
    itens = achados.get("itens") or []
    meus = await centro_custo_acesso.codigos_permitidos(
        session, cerca, [str(i.get("sku") or "") for i in itens]
    )
    ficam = [i for i in itens if str(i.get("sku") or "") in meus]
    return {**achados, "itens": ficam[: svc.BUSCA_MAXIMO], "total": len(ficam)}


# M-982: a busca inteira de quem tem cerca de centro (cortada nos 8 depois do corte por centro).
_BUSCA_INTEIRA = 100_000


async def _exigir_centro(session: AsyncSession, user: User, sku: str) -> None:
    """M-982: o produto que entra no pedido (Trocar por, Incluir) é de um centro da pessoa;
    senão 403 centro_nao_permitido, nada gravado. O que já está no pedido não é conferido."""
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if not await centro_custo_acesso.permite_codigo(session, cerca, sku.strip()):
        raise centro_custo_acesso.recusa()


@router.post("/{numero}/trocar-produto", status_code=status.HTTP_201_CREATED)
async def trocar_produto(
    numero: Numero,
    body: TrocarProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_altera)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    await _exigir_centro(session, user, body.sku_depois)
    # Antes do serviço: a recusa faz rollback e expira o usuário (a mesma sessão da autenticação).
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    flags = (True, True)
    try:
        alteracao, _nova = await svc.trocar_produto(
            session,
            numero=numero,
            sku_antes=body.sku_antes,
            sku_depois=body.sku_depois,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, alteracao, flags)


@router.post("/{numero}/incluir-produto", status_code=status.HTTP_201_CREATED)
async def incluir_produto(
    numero: Numero,
    body: IncluirProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_altera)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    await _exigir_centro(session, user, body.sku)
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    try:
        alteracao, _nova = await svc.incluir_produto(
            session,
            numero=numero,
            sku=body.sku,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, alteracao, (True, True))


@router.post("/{numero}/tirar-produto", status_code=status.HTTP_201_CREATED)
async def tirar_produto(
    numero: Numero,
    body: TirarProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_altera)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    try:
        alteracao, _nova = await svc.tirar_produto(
            session,
            numero=numero,
            sku=body.sku,
            sku_recebe=body.sku_recebe,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, alteracao, (True, True))
