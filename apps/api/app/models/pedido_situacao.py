"""Situações dos pedidos de venda, em paralelo ao Bling (M-172, M-173, M-180; migration 0532).

Três tabelas novas, todas no grão do PEDIDO (o espelho `bling_orders` tem uma linha por ITEM):

- `pedido_transicoes` (M-172, Cadastros › Pedidos transições): o quadro de transições de situação
  do DaVinci, uma linha por par origem → destino (ids de `situacao_bling`, FK RESTRICT — a
  sincronização das situações nunca apaga, só desliga com `ativo = false`). As três ações
  (Estornar contas, Estornar estoque, Lançar estoque) e o Status (`ativa`) são só o desenho:
  nada é executado por elas enquanto o Bling comandar estoque e contas (M-172 item 9). O banco
  recusa origem = destino (CHECK) e par repetido (UNIQUE); a rota devolve as frases da tela.
  Nasce com a carga das 38 transições do pedido (TRANSICOES_INICIAIS). Fica NO Histórico (gatilho
  posto pela 0532): é cadastro mexido por pessoa (só administrador). As colunas são
  `origem_situacao_id` / `destino_situacao_id`: o final `_id` põe as duas na identificação da
  linha (o Histórico mostra "Em aberto · Atendido", `historico/leitura.ITEM_FKS`) e o nome é único
  no schema (o Histórico dá nome de coluna só pelo nome; `origem_id` já é de `marketing_roteiros`).
  M-543 (06/12/2026, migration 0585): mais três caixinhas, no mesmo desenho — Lançar contas
  (`lancar_contas`, ainda sem efeito; para a Conciliação), Retornar reserva (`retornar_reserva`) e
  Lançar reserva (`lancar_reserva`), estas duas lidas pela regra do Reservado (M-544). A carga
  inicial delas é do script scripts/pedido_transicoes_reserva_carga_m543.py.
- `pedido_situacao_historico` (M-173): uma linha por TROCA de situação do pedido (não por item):
  `bling_id` e `numero` (os de `bling_orders`), de → para (ids de `situacao_bling`, SEM FK: o
  registro nunca pode falhar por uma situação que a sincronização ainda não trouxe), quando, quem
  (`usuario_id` da pessoa ou nulo; `usuario_nome` = login, nome do robô, "DaVinci" ou "Fora do
  DaVinci"), observação, `fora_da_tabela` (não havia linha ATIVA de/para no quadro acima),
  `acoes_previstas` (cópia das caixinhas da linha naquele momento, com `linha_ativa`; também da
  linha Inativa, desde a M-543 — a regra do Reservado lê as caixinhas de reserva dela; nula só
  quando não há linha de/para nenhuma) e
  `origem` ('davinci' = troca pedida pelo DaVinci; 'fora' = vista pela releitura do pedido).
  FORA do Histórico (`historico/sql.EXCLUIDAS`): é escrita pela máquina (~460 por dia) e já é,
  ela mesma, a trilha (quem, quando, de, para).
- `pedido_alteracoes` (M-180): o que foi alterado dentro do pedido (hoje só 'produto_trocado';
  `tipo` é texto livre em minúsculas para os próximos), com quem, quando e o antes/depois; `dados`
  (jsonb) guarda o resto que cada tipo precisar e `idem_key` a chave da tela (única quando
  preenchida: o mesmo clique repetido devolve a mesma alteração, sem refazer). FORA
  do Histórico pelo mesmo motivo (é a trilha); a ação aparece lá pelo rótulo da rota
  (`historico/nomes.ACOES`).

Ordem das listas: `quando DESC, id DESC` (duas trocas na mesma transação têm o mesmo `now()`).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# --- os nomes e a carga (os MESMOS da migration 0532, que tem a cópia fixa; o teste confere) ----

# As 13 situações da carga, com o nome que têm em `situacao_bling` na produção (29/11/2026).
SITUACOES_DA_CARGA: dict[int, str] = {
    6: "Em aberto",
    9: "Atendido",
    12: "Cancelado",
    15: "Em andamento",
    21: "Em digitação",
    83953: "Entregue",
    83955: "Aguardando Cancelamento",
    83956: "Perdimento",
    83957: "Aguardando Devolução",
    83960: "Problemas",
    83962: "Verificar Cancelamento",
    84677: "Manutenção",
    545902: "Resolvido",
}

# (origem, destino, estornar_contas, estornar_estoque, lancar_estoque, ativa) — as 38 do pedido
# M-172 ("CARGA INICIAL"), na ordem do texto: LE = Lançar estoque, EE = Estornar estoque,
# EC = Estornar contas; sem sigla = sem ação; sem "Inativa" = Ativa.
TRANSICOES_INICIAIS: tuple[tuple[int, int, bool, bool, bool, bool], ...] = (
    (6, 9, False, False, True, False),  # LE, Inativa
    (6, 12, False, True, False, True),  # EE
    (6, 15, False, False, True, True),  # LE
    (6, 21, False, False, False, True),
    (6, 83953, False, False, True, True),  # LE
    (6, 83955, False, True, False, True),  # EE
    (6, 83962, False, False, False, True),
    (9, 6, False, True, False, True),  # EE
    (12, 9, False, False, False, True),
    (15, 21, False, True, False, False),  # EE, Inativa
    (15, 83953, False, False, False, True),
    (15, 83957, False, False, False, True),
    (15, 83960, False, False, False, True),
    (21, 6, False, True, False, True),  # EE
    (21, 12, True, True, False, True),  # EC, EE
    (21, 15, False, False, True, True),  # LE
    (21, 83953, False, False, False, True),
    (21, 83955, False, True, False, True),  # EE
    (83953, 83957, False, False, False, True),
    (83953, 83960, False, False, False, True),
    (83955, 6, False, False, False, True),  # a nova (M-174: liberação direta)
    (83955, 9, False, False, True, True),  # LE
    (83955, 12, False, True, False, True),  # EE
    (83956, 83957, False, False, False, True),
    (83956, 83960, False, False, False, True),
    (83957, 83953, False, False, False, True),
    (83957, 83956, False, False, False, True),
    (83957, 83960, False, False, False, True),
    (83957, 84677, False, False, False, True),
    (83957, 545902, False, False, False, True),
    (83960, 9, False, False, True, True),  # LE
    (83960, 83953, False, False, False, True),
    (83960, 83956, False, False, False, True),
    (83960, 83957, False, False, False, True),
    (83960, 545902, False, False, False, True),
    (83962, 12, False, True, False, True),  # EE
    (84677, 545902, False, False, False, True),
    (545902, 83957, False, False, False, True),
)

# `pedido_situacao_historico.origem`
ORIGEM_DAVINCI = "davinci"  # a troca foi pedida pelo DaVinci (update_order_situacao)
ORIGEM_FORA = "fora"  # vista na releitura do pedido (upsert_order): pessoa ou integração
ORIGENS_HISTORICO = (ORIGEM_DAVINCI, ORIGEM_FORA)
# `usuario_nome` sem pessoa: robô sem nome / troca feita fora do DaVinci (M-173 itens 3 e 4).
USUARIO_DAVINCI = "DaVinci"
USUARIO_FORA = "Fora do DaVinci"
# `acoes_previstas.estado` (interno, não vai à tela — M-173 item 6).
ACOES_NAO_EXECUTADAS = "nao_executada"
ACOES_MOTIVO = "o Bling comanda o estoque"

# `pedido_alteracoes.tipo`
TIPO_PRODUTO_TROCADO = "produto_trocado"
# M-188/M-189 (30/11/2026): o "Incluir" e a lixeira do resumo do Pedidos 2 (sem migration: o CHECK
# do tipo é só do formato).
TIPO_PRODUTO_INCLUIDO = "produto_incluido"
TIPO_PRODUTO_REMOVIDO = "produto_removido"
# O Tirar guardado ANTES do PUT (o estado do pedido de antes), apagado quando o Tirar é registrado
# ou não valeu. Fica só quando o PUT ficou `incerto`: o clique seguinte compara com ele. Nunca vai à
# tela (`pedido_alteracoes.listar` o deixa de fora).
TIPO_PRODUTO_REMOVIDO_PENDENTE = "produto_removido_pendente"

CHECK_TIPO = "tipo ~ '^[a-z][a-z_]*$'"
CHECK_NUMERO = "numero ~ '^[0-9]{1,20}$'"


class PedidoTransicao(Base):
    __tablename__ = "pedido_transicoes"
    __table_args__ = (
        UniqueConstraint("origem_situacao_id", "destino_situacao_id"),
        CheckConstraint("origem_situacao_id <> destino_situacao_id", name="origem_destino"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    origem_situacao_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("situacao_bling.id", ondelete="RESTRICT"), nullable=False
    )
    destino_situacao_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("situacao_bling.id", ondelete="RESTRICT"), nullable=False
    )
    estornar_contas: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    estornar_estoque: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    lancar_estoque: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # M-543 (06/12/2026, migration 0585): as três caixinhas novas, iguais às de estoque. Lançar
    # contas ainda sem efeito (a Conciliação vai usar); Retornar e Lançar reserva são lidas pela
    # regra do Reservado (M-544). A linha nova nasce com as três vazias.
    lancar_contas: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    retornar_reserva: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    lancar_reserva: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class PedidoSituacaoHistorico(Base):
    __tablename__ = "pedido_situacao_historico"
    __table_args__ = (
        CheckConstraint("origem IN ('" + "', '".join(ORIGENS_HISTORICO) + "')", name="origem"),
        CheckConstraint("length(btrim(usuario_nome)) > 0", name="usuario_nome"),
        CheckConstraint(f"numero IS NULL OR {CHECK_NUMERO}", name="numero"),
        # A rota do Pedidos 2 (pelo número), o "último para" de cada troca (pelo id do Bling) e
        # as contagens por dia (por quando).
        Index("ix_pedido_situacao_historico_numero_quando_id", "numero", "quando", "id"),
        Index("ix_pedido_situacao_historico_bling_id_quando_id", "bling_id", "quando", "id"),
        Index("ix_pedido_situacao_historico_quando", "quando"),
        # Apagar usuário não varre a tabela (quase toda linha é de robô, sem pessoa).
        Index(
            "ix_pedido_situacao_historico_usuario_id",
            "usuario_id",
            postgresql_where=text("usuario_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    bling_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    de_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    para_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quando: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    usuario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    usuario_nome: Mapped[str] = mapped_column(Text, nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    fora_da_tabela: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    acoes_previstas: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    origem: Mapped[str] = mapped_column(Text, nullable=False)


class PedidoAlteracao(Base):
    __tablename__ = "pedido_alteracoes"
    __table_args__ = (
        CheckConstraint(CHECK_TIPO, name="tipo"),
        CheckConstraint(CHECK_NUMERO, name="numero"),
        CheckConstraint("length(btrim(usuario_nome)) > 0", name="usuario_nome"),
        Index("ix_pedido_alteracoes_numero_quando_id", "numero", "quando", "id"),
        # A chave da tela (Idempotency-Key): repetir o mesmo clique devolve a mesma alteração.
        Index(
            "uq_pedido_alteracoes_idem_key",
            "idem_key",
            unique=True,
            postgresql_where=text("idem_key IS NOT NULL"),
        ),
        Index(
            "ix_pedido_alteracoes_usuario_id",
            "usuario_id",
            postgresql_where=text("usuario_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    numero: Mapped[str] = mapped_column(Text, nullable=False)
    bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    quando: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    usuario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    usuario_nome: Mapped[str] = mapped_column(Text, nullable=False)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    sku_antes: Mapped[str | None] = mapped_column(Text, nullable=True)
    nome_antes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sku_depois: Mapped[str | None] = mapped_column(Text, nullable=True)
    nome_depois: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O resto do que o tipo precisa guardar (ex.: produto_trocado = id do produto novo, quantidade
    # e valor do item), sem migration nova para cada tipo. Não vai à tela.
    dados: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    idem_key: Mapped[str | None] = mapped_column(Text, nullable=True)


# M-1011 (17/12/2026, Prévia 177, Fase 1, item 7; migration 0684): a situação que o DaVinci deu ao
# pedido, dona dele aqui. Uma linha por pedido (a chave é o `bling_id` do pedido que já existe no
# espelho; nenhum número de pedido novo), gravada só por `services/situacao_local.mudar`, que
# ninguém chama nesta fase: a tabela nasce e fica vazia, e todo pedido segue o Bling como hoje.
# Com a marca, a releitura do pedido (`bling_orders.upsert_order`) não desfaz a situação do DaVinci,
# salvo Cancelado (12) e Verificar Cancelamento (83962), em que o Bling vence e a marca sai. As
# peças da devolução (M-834) vencem a marca. FORA do Histórico (`historico/sql.EXCLUIDAS`): a troca
# já fica no `pedido_situacao_historico` (origem DaVinci), quem, quando, de e para.
SITUACOES_QUE_O_BLING_VENCE = frozenset({12, 83962})


class PedidoSituacaoLocal(Base):
    __tablename__ = "pedido_situacao_local"
    __table_args__ = (
        CheckConstraint("length(btrim(usuario_nome)) > 0", name="usuario_nome"),
        Index(
            "ix_pedido_situacao_local_usuario_id",
            "usuario_id",
            postgresql_where=text("usuario_id IS NOT NULL"),
        ),
    )

    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    situacao: Mapped[int] = mapped_column(BigInteger, nullable=False)
    usuario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    usuario_nome: Mapped[str] = mapped_column(Text, nullable=False)
    quando: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
