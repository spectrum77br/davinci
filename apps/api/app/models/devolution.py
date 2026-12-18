from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    event,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# A peça está em Manutenção (com o técnico): a linha antiga pela condição; a peça lançada pela
# janela do Pedidos (M-834, `peca_situacao_id`) pela situação dela.
CONDICAO_MANUTENCAO = "Manutenção"
SITUACAO_MANUTENCAO = 84677


def em_manutencao(condicao: str | None, situacao: int | None) -> bool:
    if situacao is not None:
        return situacao == SITUACAO_MANUTENCAO
    return (condicao or "").strip() == CONDICAO_MANUTENCAO


class Devolution(Base, TimestampMixin):
    __tablename__ = "devolutions"
    # M-834 (migration 0635): as peças lançadas pela janela do Pedidos, pelo pedido.
    __table_args__ = (
        Index(
            "ix_devolutions_peca_pedido",
            text("btrim(pedido_bling)"),
            postgresql_where=text("peca_situacao_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    data: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pedido_bling: Mapped[str | None] = mapped_column(Text, nullable=True)
    pedido_marketplace: Mapped[str | None] = mapped_column(Text, nullable=True)
    conta: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    produtos: Mapped[str | None] = mapped_column(Text, nullable=True)
    custo_produto: Mapped[float | None] = mapped_column(Float, nullable=True)
    condicao_produto: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_abertura: Mapped[str | None] = mapped_column(Text, nullable=True)
    reembolso: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    motivo_devolucao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Link do vídeo da devolução (a API do ML não aceita vídeo como anexo, então
    # o link vai no texto do chamado automático). Ver alembic 0244.
    # Link da prova da expedição (fotos/vídeo do pacote sendo fechado) — obrigatório
    # pra mala/eletro quando o motivo abre chamado (Eduardo 04/09). Ver alembic 0245.
    link_envio: Mapped[str | None] = mapped_column(Text, nullable=True)
    custo_manutencao: Mapped[float | None] = mapped_column(Float, nullable=True)
    tecnico: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-694 (10/12/2026, migration 0601): o Serviço do conserto, escolhido na subaba
    # Manutenção do Pedidos (do cadastro de Serviço, P-683, ainda não feito). NULL = "—".
    servico: Mapped[str | None] = mapped_column(Text, nullable=True)
    devolver_estoque: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # True quando a devolução (condição Manutenção) já PASSOU em manutenção —
    # marcado automaticamente ao devolver ao estoque (inclui Sucata). É um fato
    # histórico: não volta a false. Ver alembic 0129.
    manutencao: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Escolhas dos modais de devolução (ver alembic 0104). Persistidas para
    # auditoria e para o PATCH re-rodar o estoque de forma determinística.
    # M-1040 (17/12/2026): `troca_sku` saiu (migration 0697); `troca_condicao` fica (linhas
    # antigas "Trocado": Conciliação, painel).
    troca_condicao: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_suffix: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Unidades a lançar no estoque Bling (ver alembic 0110). Hoje a busca
    # expande 1 linha por unidade, então fica 1; guardado p/ a entrada e o
    # estoque inicial do produto z criado.
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    # Destino do estoque escolhido no modal (ver alembic 0110):
    #   estoque_destino_sku — produto que já existe (entrada direta) ou, com
    #                          `estoque_nova_tag`, o código que a devolução criou;
    #   estoque_nova_tag     — "-" = criar código novo (M-464; as linhas antigas
    #                          têm a tag do código, que não vale mais).
    estoque_destino_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_nova_tag: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 07/12/2026 (M-596): as respostas da pessoa na janela "Criar novo" para os campos que o
    # original não tem (nome, cor_id, centro_custo_id, categoria_id, custo, ncm, duimp_padrao),
    # já limpas; a nova tentativa (worker ou Tentar de novo) usa as mesmas. Ver alembic 0590.
    estoque_novo_campos: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # "Novo"/"Usado"/"Sucata" escolhido no modal quando condição == Manutenção.
    # M-695/M-863: também o "Finalizar" da subaba Manutenção do Pedidos ("Novo", "Usado", que a
    # tela chama de "Salvado", ou "Sucata").
    manutencao_destino: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-862 (14/12/2026, migration 0648): quando a peça ENTROU em Manutenção (a coluna Data da
    # subaba Manutenção do Pedidos). Gravado uma vez só, pelo evento no fim deste arquivo (vale
    # para todo caminho: criar, alterar, o Salvar por peça e a mudança de situação); não muda
    # depois. As linhas de antes da 0648 ficaram com o `created_at`.
    manutencao_entrou_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # M-695 (10/12/2026, migration 0605): quando e quem finalizou a manutenção pela subaba
    # Manutenção do Pedidos (a janela "Finalizar manutenção"). Gravado no MESMO commit que põe a
    # entrada em "conferindo" (a trava "1 finalização"); NULL = não finalizada por lá. Linha
    # finalizada: o PATCH da Devolução não troca o destino nem estorna/relança (409).
    manutencao_finalizada_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    manutencao_finalizada_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Tags de sufixo regional dos SKUs do pedido (`.sp`, `.ra`, …); ver 0105.
    tag: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Setado quando o toggle "devolver estoque" passa a TRUE (auto no router).
    data_devolvido_estoque: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Prazo = created_at + 30 dias. Só para Manutenção (NULL nas demais).
    # Preenchido no create/patch quando a condição é Manutenção. Ver alembic 0130.
    prazo: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Prazo da PLATAFORMA pra contestar a devolução recebida (Shopee
    # `return_seller_due_date`; TikTok `seller_next_action_response.deadline`).
    # Eduardo 09/09: o 291835 perdeu a contestação porque o motivo foi
    # preenchido 3 dias depois de o pacote voltar. `_at` = quando consultou;
    # `aviso_prazo_at` = quando o Threema avisou (uma vez só).
    prazo_contestacao: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    prazo_contestacao_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    aviso_prazo_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Movimento de estoque efetivamente lançado no Bling (ver alembic 0115).
    # Guardado pra poder ESTORNAR (dar baixa "S") quando o toggle "devolver
    # estoque" é desligado depois — ex.: Usado que vira Sucata. `*_action`
    # distingue bin existente de produto z criado; `*_revertido_at` marca o
    # estorno já feito (evita estornar duas vezes).
    estoque_mov_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_mov_bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    estoque_mov_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_mov_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estoque_mov_revertido_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Resultado da entrada no Bling (alembic 0421, caso 300588): ok | falhou |
    # conferindo | sem_confirmacao. NULL = não se aplica ou linha antiga (com
    # estoque_mov_* conta como ok — ver services/devolution_stock_return
    # .status_estoque). `data_devolvido_estoque` é a hora do PEDIDO; quem diz
    # se entrou é este campo.
    estoque_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_tentativa_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Entrada que o Bling respondeu com erro DEPOIS de receber (5xx/timeout):
    # o worker procura o movimento no espelho e confirma (ou desiste em 10 min).
    estoque_conferir_bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    estoque_conferir_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_conferir_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    # stock_movements.id usado pela conferência (um movimento confirma uma linha só).
    estoque_mov_ref: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # Tentativas automáticas do worker depois de o Bling recusar por excesso
    # de chamadas (21/10, caso 297390) — até 5, a cada ~2 min.
    estoque_auto_tentativas: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )

    # M-834 (13/12/2026, migration 0635, parte B da "Devolução vai para Pedidos"): a PEÇA lançada
    # pela janela "Devolução do pedido N" do Pedidos (services/devolucao_pecas.py), sem Bling.
    # `peca_situacao_id` NULL = linha antiga (segue pela condição e pelo robô antigo). Nas linhas
    # novas `condicao_produto` e `motivo_devolucao` ficam NULL.
    peca_situacao_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peca_chegou: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    peca_fabrica: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # [{"nome": "Limpeza", "valor": 30.0}] (só Manutenção).
    peca_servicos: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    peca_armazem: Mapped[str | None] = mapped_column(Text, nullable=True)
    peca_entrada_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    peca_entrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    peca_produto_veio: Mapped[str | None] = mapped_column(Text, nullable=True)
    peca_custo: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    peca_valor_cobrar: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    peca_responsavel_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    peca_salva_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    peca_salva_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    peca_chave: Mapped[str | None] = mapped_column(Text, nullable=True)
    peca_bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # M-865 (14/12/2026, migration 0649): a conta a pagar de quem administra as manutenções em que
    # esta peça entrou (o botão Financeiro da Manutenção; services/manutencao_financeiro). Uma peça
    # entra em UMA conta só. A peça está lançada quando tem a CONTA; a data sozinha não vale. Conta
    # excluída em Financeiro › Contas = as duas vazias, e a peça pode ser lançada de novo.
    financeiro_conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_contas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    financeiro_lancado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# --------------------------------------------------------------- M-862: a entrada em Manutenção


def _antes(d: Devolution, campo: str) -> object:
    """O valor do campo antes desta gravação (o de agora, se ele não mudou)."""
    historia = inspect(d).attrs[campo].history
    if historia.has_changes():
        return historia.deleted[0] if historia.deleted else None
    return getattr(d, campo)


@event.listens_for(Devolution, "before_insert")
@event.listens_for(Devolution, "before_update")
def _marcar_entrada_em_manutencao(_mapper, _conexao, d: Devolution) -> None:
    """A data e a hora em que a peça passa a Manutenção, no mesmo commit, uma vez só.

    A linha que já estava em Manutenção sem a data (criada pela versão anterior entre a migração e
    a troca do programa) fica com o `created_at`, como a carga da 0648."""
    if d.manutencao_entrou_em is not None:
        return
    if not em_manutencao(d.condicao_produto, d.peca_situacao_id):
        return
    ja_estava = inspect(d).persistent and em_manutencao(
        _antes(d, "condicao_produto"), _antes(d, "peca_situacao_id")
    )
    d.manutencao_entrou_em = (d.created_at if ja_estava else None) or datetime.now(UTC)
