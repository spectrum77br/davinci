"""Tabela de Preços › Tarefas e Resumo (M-218 e M-221, 01/12/2026; migration 0542).

O dono: "tabela de preços --> tarefas" — uma linha por tarefa, com as plataformas, as
contas, o texto da tarefa, quantas vezes por dia (diária: os horários se dividem por igual
nas 24 h a partir das 09:00; ou 1x por semana, no dia escolhido, às 09:00 — M-345, migration
0554) e quem cobra ("Direto na plataforma", a equipe das contas ou um usuário, pelo
Threema). E o "resumo": uma linha por tarefa × conta × disparo, com o que aconteceu, o erro e
a melhoria que a pessoa escreve para o erro não voltar.

As regras (validação, equipe da conta, o que a tela recebe) ficam em
`services/precos_tarefas.py`; o disparo e a cobrança pelo Threema, no worker.

M-501 (05/12/2026, migration 0573): a tarefa guarda um ou mais centros de custo
(`PricingTarefaCentro`); contas, plataformas, cobrança e Resumo usam todos os marcados.

M-504 (05/12/2026, migration 0574): a cobrança pode ser "nenhuma" (ninguém cobra, nada sai) e a
tarefa ganha o Informativo (`informativo_tipo`/`informativo_usuario_id`): um aviso pelo Threema,
sem cobrança e sem linha no Resumo, para as equipes das contas ou para um usuário.

M-728 (10/12/2026, migration 0612): a tarefa da Contas (Financeiro › Contas › Gerente) tem os
centros de custo do cadastro (`centro_custo_ids`, opcional) e o Agente (`agente_tipo` e
`agente_ids`); a Observação dela é só Nenhuma/Usuário (cobrança) e Nenhum/Usuário (informativo).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# As 8 escolhas da Frequência (M-218 item 1): 24 ÷ vezes dá horas inteiras. É o que o banco
# aceita (CHECK da 0542) e o que o disparo sabe fazer: a tarefa 12x ou 24x já gravada segue
# disparando.
VEZES_POR_DIA: tuple[int, ...] = (1, 2, 3, 4, 6, 8, 12, 24)
# O que se grava de novo (M-345): sem 12 e 24. O 12x/24x antigo só passa regravando o mesmo
# valor (services/precos_tarefas.aplicar).
VEZES_GRAVAVEIS: tuple[int, ...] = (1, 2, 3, 4, 6, 8)

# Quem cobra (M-218): "plataforma" = Direto na plataforma (o sistema faz sozinho, sem
# cobrar ninguém); "equipe" = pelo Threema, cada equipe das contas recebe a sua parte;
# "usuario" = pelo Threema, só o usuário escolhido (`cobranca_usuario_id`).
# M-504 (05/12/2026, migration 0574): "nenhuma" = ninguém cobra — nenhuma mensagem, nada no
# Resumo nem no sino, nem com o envio desligado.
COBRANCA_PLATAFORMA = "plataforma"
COBRANCA_EQUIPE = "equipe"
COBRANCA_USUARIO = "usuario"
COBRANCA_NENHUMA = "nenhuma"
TIPOS_COBRANCA: tuple[str, ...] = (
    COBRANCA_PLATAFORMA,
    COBRANCA_EQUIPE,
    COBRANCA_USUARIO,
    COBRANCA_NENHUMA,
)
# O `modo` de uma linha do Resumo: só os 3 tipos que gravam linha (M-221). A cobrança "nenhuma"
# (M-504) não grava nada, e o informativo também não (o Resumo mede só a cobrança).
MODOS_RESUMO: tuple[str, ...] = (COBRANCA_PLATAFORMA, COBRANCA_EQUIPE, COBRANCA_USUARIO)

# Quem recebe o Informativo (M-504, 05/12/2026, migration 0574): um aviso pelo Threema, SEM
# cobrança, no horário da tarefa. "nenhum" = ninguém (o padrão; as tarefas de antes ficam
# assim); "equipe" = cada equipe das contas recebe a sua parte, como a cobrança por equipe;
# "usuario" = só o usuário escolhido (`informativo_usuario_id`), com todas as contas.
INFORMATIVO_NENHUM = "nenhum"
INFORMATIVO_EQUIPE = "equipe"
INFORMATIVO_USUARIO = "usuario"
TIPOS_INFORMATIVO: tuple[str, ...] = (INFORMATIVO_NENHUM, INFORMATIVO_EQUIPE, INFORMATIVO_USUARIO)


# A área da tarefa (M-718, 10/12/2026, migration 0608): de qual tela "Gerente" ela é. A Vendas
# (as tarefas de antes, o padrão), o Estoque (M-718), a Marketing (M-722), a Conciliação (M-723),
# a Pedidos (M-724), a Contas (M-728) e o Atendimento (M-730): as 7 num lugar só (o CHECK da 0608
# tem a mesma lista). M-801: a 0625 recria o CHECK com a Valuation e a Compras (9 áreas).
# Cada Gerente lê só as tarefas e o Resumo da sua área; o disparo é o mesmo.
# A API recusa a área que ainda não tem tela (services/gerentes.AREAS_COM_TELA).
AREA_VENDAS = "vendas"
AREA_ESTOQUE = "estoque"
AREA_MARKETING = "marketing"
AREA_CONCILIACAO = "conciliacao"
AREA_PEDIDOS = "pedidos"
AREA_CONTAS = "contas"
AREA_ATENDIMENTO = "atendimento"
# M-801 (11/12/2026, migration 0625): o Gerente da Financeiro › Valuation e o da Compras.
AREA_VALUATION = "valuation"
AREA_COMPRAS = "compras"
# M-825 (13/12/2026, migration 0632): o Gerente da Ouvidoria › Jurídico (só do administrador), como
# a Valuation e a Compras: Tarefa, Frequência e Observação, cobrança Nenhuma ou um usuário, nada no
# Resumo.
AREA_JURIDICO = "juridico"
# M-830 (13/12/2026, migration 0638): o Gerente da Pós-venda › Chamados (só do administrador), com
# centro, plataformas e contas como a Pedidos.
AREA_CHAMADOS = "chamados"
AREAS: tuple[str, ...] = (
    AREA_VENDAS,
    AREA_ESTOQUE,
    AREA_MARKETING,
    AREA_CONCILIACAO,
    AREA_PEDIDOS,
    AREA_CONTAS,
    AREA_ATENDIMENTO,
    AREA_VALUATION,
    AREA_COMPRAS,
    AREA_JURIDICO,
    AREA_CHAMADOS,
)
# M-722 (migration 0609): as áreas cuja tarefa não tem centro de custo (nem plataforma, nem conta).
# A Marketing tem as marcas e as redes sociais; a Contas (M-728, Financeiro) vem depois.
# M-728 (10/12/2026, migration 0612): "sem centro" = sem o centro da Vendas (`segments`). A Contas
# tem o centro do CADASTRO de centros (`centro_custo_ids`, opcional) e o Agente.
# M-801 (migration 0625): a Valuation e a Compras também, sem centro nenhum (nem o do cadastro).
# M-825 (migration 0632): e o Jurídico.
AREAS_SEM_CENTRO: tuple[str, ...] = (
    AREA_MARKETING,
    AREA_CONTAS,
    AREA_VALUATION,
    AREA_COMPRAS,
    AREA_JURIDICO,
)
# M-801: as áreas sem centro que funcionam como a Contas: cobrança Nenhuma ou um usuário,
# Informativo Nenhum ou um usuário, a mensagem sem contas e nada no Resumo. Sem marcas e redes (da
# Marketing); o centro do cadastro e o Agente seguem só da Contas (o CHECK `so_na_contas`).
# M-825: e o Jurídico.
AREAS_COMO_CONTAS: tuple[str, ...] = (AREA_CONTAS, AREA_VALUATION, AREA_COMPRAS, AREA_JURIDICO)

# M-728 (10/12/2026, migration 0612): o Agente da tarefa da Contas — o tipo ("Todos (fornecedores
# e clientes)", "Só fornecedores", "Só clientes") e, se marcados, só alguns nomes de Cadastros ›
# Financeiro › Fornecedor / Cliente (`agente_ids`; vazio = todos os agentes do tipo).
# M-1099 (18/12/2026, migration 0700): Fornecedor e Cliente viraram o Parceiro: o tipo gravado é
# SEMPRE "todos" (o CHECK só aceita ele) e a lista de parceiros marcados é o que vale (vazia =
# todos).
# A rota ainda aceita "fornecedor"/"cliente" (a tela antiga) e grava "todos".
AGENTE_TODOS = "todos"
AGENTE_FORNECEDOR = "fornecedor"
AGENTE_CLIENTE = "cliente"
TIPOS_AGENTE: tuple[str, ...] = (AGENTE_TODOS, AGENTE_FORNECEDOR, AGENTE_CLIENTE)
TIPOS_AGENTE_GRAVADOS: tuple[str, ...] = (AGENTE_TODOS,)
# A Observação da Contas (M-728): a cobrança é Nenhuma ou um usuário, e o Informativo, Nenhum ou um
# usuário (sem "Direto na plataforma" e sem equipes: a cobrança da Contas nunca vai à equipe de
# vendas). O CHECK `contas_observacao` defende o banco.
COBRANCAS_DA_CONTAS: tuple[str, ...] = (COBRANCA_NENHUMA, COBRANCA_USUARIO)
INFORMATIVOS_DA_CONTAS: tuple[str, ...] = (INFORMATIVO_NENHUM, INFORMATIVO_USUARIO)


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


# M-728 (migration 0612, o mesmo texto lá): o centro do cadastro e o Agente só na Contas (nas
# outras áreas, vazios e "todos"); a Observação da Contas só Nenhuma/Usuário e Nenhum/Usuário.
SO_NA_CONTAS = (
    f"area = '{AREA_CONTAS}' OR (centro_custo_ids = '{{}}' AND agente_ids = '{{}}'"
    f" AND agente_tipo = '{AGENTE_TODOS}')"
)
CONTAS_OBSERVACAO = (
    f"area <> '{AREA_CONTAS}' OR ({_in('cobranca_tipo', COBRANCAS_DA_CONTAS)}"
    f" AND {_in('informativo_tipo', INFORMATIVOS_DA_CONTAS)})"
)


class PricingTarefa(Base):
    """Uma tarefa da sub-aba Tarefas (M-218). Nasce vazia; só o administrador cria,
    edita e exclui (conferido na rota). `conta_ids` não tem FK (é lista): conta
    arquivada ou excluída depois fica de fora do que a rota devolve e do disparo."""

    __tablename__ = "pricing_tarefas"
    __table_args__ = (
        CheckConstraint(_in("vezes_por_dia", VEZES_POR_DIA), name="vezes_por_dia"),
        CheckConstraint("dia_da_semana BETWEEN 0 AND 6", name="dia_da_semana"),
        CheckConstraint(_in("cobranca_tipo", TIPOS_COBRANCA), name="cobranca_tipo"),
        # O usuário só vale na cobrança por usuário. Não exige o usuário no tipo
        # "usuario": a FK é SET NULL (a pessoa apagada não trava nada).
        CheckConstraint(
            "cobranca_tipo = 'usuario' OR cobranca_usuario_id IS NULL",
            name="cobranca_usuario_so_no_tipo_usuario",
        ),
        # M-504 (migration 0574): o Informativo, com o mesmo par da cobrança.
        CheckConstraint(_in("informativo_tipo", TIPOS_INFORMATIVO), name="informativo_tipo"),
        CheckConstraint(
            "informativo_tipo = 'usuario' OR informativo_usuario_id IS NULL",
            name="informativo_usuario_so_no_tipo_usuario",
        ),
        CheckConstraint("btrim(tarefa) <> ''", name="tarefa_preenchida"),
        # M-718 (migration 0608): a área da tarefa.
        CheckConstraint(_in("area", AREAS), name="area"),
        # M-722 (migration 0609): sem centro só nas áreas sem centro (Marketing, Contas; M-801,
        # migration 0625: Valuation e Compras).
        CheckConstraint(
            f"segment_id IS NOT NULL OR {_in('area', AREAS_SEM_CENTRO)}", name="centro"
        ),
        Index("ix_pricing_tarefas_segment_id", "segment_id"),
        # M-728 (migration 0612): o Agente da Contas; centro do cadastro e Agente só na Contas; e a
        # Observação da Contas (cobrança Nenhuma/Usuário, informativo Nenhum/Usuário).
        # M-1099 (migration 0700): só "todos".
        CheckConstraint("agente_tipo = 'todos'", name="agente_tipo"),
        CheckConstraint(SO_NA_CONTAS, name="so_na_contas"),
        CheckConstraint(CONTAS_OBSERVACAO, name="contas_observacao"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # O departamento (Celular, Eletro, Mala), como a conta (`pricing_accounts.segment_id`).
    # M-501 (05/12/2026, migration 0573): os centros da tarefa moram em
    # `pricing_tarefa_centros` (um ou mais). Esta coluna fica só para compatibilidade: é
    # gravada com o PRIMEIRO centro da lista, A–Z pelo nome (`services/precos_tarefas`).
    # M-722 (migration 0609): vazia só nas áreas sem centro (`AREAS_SEM_CENTRO`).
    segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # Valores de `PricingPlatform` ('amazon', 'mercadolivre'...), A–Z.
    plataformas: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    # Ids de `pricing_accounts` (só das plataformas escolhidas e do departamento).
    conta_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)),
        nullable=False,
        default=list,
        server_default=text("'{}'::uuid[]"),
    )
    tarefa: Mapped[str] = mapped_column(Text, nullable=False)
    vezes_por_dia: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default=text("1")
    )
    fim_de_semana: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # 1x por semana (M-345): o dia (0 = segunda … 6 = domingo), às 09:00 de Brasília, sempre
    # com vezes_por_dia = 1 (conferido em services/precos_tarefas.aplicar). Vazia = diária. Na
    # semanal o fim_de_semana fica gravado e não vale (sábado e domingo saem).
    dia_da_semana: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    cobranca_tipo: Mapped[str] = mapped_column(Text, nullable=False)
    cobranca_usuario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # M-504 (05/12/2026, migration 0574): quem recebe o Informativo (`TIPOS_INFORMATIVO`) e o
    # usuário, só no tipo "usuario" (SET NULL como o da cobrança: a pessoa apagada não trava
    # nada; o disparo avisa o sino dos administradores).
    informativo_tipo: Mapped[str] = mapped_column(
        Text, nullable=False, default=INFORMATIVO_NENHUM, server_default=text("'nenhum'")
    )
    informativo_usuario_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    # O último horário disparado (o disparo grava e confere antes: não repete o horário).
    ultimo_disparo_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # M-718 (10/12/2026, migration 0608): de qual Gerente é a tarefa (`AREAS`). As de antes são
    # da Vendas; não muda depois de criada.
    area: Mapped[str] = mapped_column(
        Text, nullable=False, default=AREA_VENDAS, server_default=text("'vendas'")
    )
    # M-722 (10/12/2026, migration 0609): a Marketing — as marcas (ids de `marcas`, sem FK, como
    # o `conta_ids`) e as redes sociais (os códigos de `redes_sociais.plataforma`, nunca o nome).
    marca_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)),
        nullable=False,
        default=list,
        server_default=text("'{}'::uuid[]"),
    )
    redes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    # M-728 (10/12/2026, migration 0612): a Contas — os centros de custo do CADASTRO (ids de
    # `centros_custo`, opcionais, vários; sem FK, como o `conta_ids`: o cadastro não deixa excluir
    # o centro marcado, services/centros_custo.uso_do_centro), o tipo do Agente (`TIPOS_AGENTE`) e
    # os agentes marcados (ids de `financeiro_agentes`, sem FK; vazio = todos os do tipo; o
    # cadastro não deixa excluir o marcado, services/financeiro_agentes.usos).
    centro_custo_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)),
        nullable=False,
        default=list,
        server_default=text("'{}'::uuid[]"),
    )
    agente_tipo: Mapped[str] = mapped_column(
        Text, nullable=False, default=AGENTE_TODOS, server_default=text("'todos'")
    )
    agente_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)),
        nullable=False,
        default=list,
        server_default=text("'{}'::uuid[]"),
    )


class PricingTarefaCentro(Base):
    """Os centros de custo de uma tarefa (M-501, 05/12/2026, migration 0573): "cada linha
    poderá ter mais de um centro de custo para selecionar plataforma e conta". Uma linha por
    tarefa × centro (a raiz de `segments`, como `pricing_accounts.segment_id`); o par é a
    chave. Apagar a tarefa apaga os centros dela (CASCADE); o centro com tarefa não se apaga
    (RESTRICT, como `pricing_tarefas.segment_id`).

    Tarefa sem nenhuma linha aqui (gravada direto no banco, fora da rota) vale com o
    `pricing_tarefas.segment_id` como centro único (`services/precos_tarefas.centros_das_tarefas`).
    """

    __tablename__ = "pricing_tarefa_centros"
    __table_args__ = (Index("ix_pricing_tarefa_centros_segment_id", "segment_id"),)

    tarefa_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_tarefas.id", ondelete="CASCADE"),
        primary_key=True,
    )
    segment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="RESTRICT"),
        primary_key=True,
    )


class PricingTarefaResumo(Base):
    """Uma linha do Resumo (M-221): tarefa × conta × disparo. Plataforma, conta, tarefa e
    equipes são a FOTO da hora do disparo (a conta que muda de equipe depois não leva o
    erro antigo junto). As FKs são SET NULL: apagar a tarefa, a conta ou a pessoa não
    apaga a linha. Guarda 180 dias (`services/precos_tarefas.apagar_resumo_antigo`)."""

    __tablename__ = "pricing_tarefas_resumo"
    __table_args__ = (
        CheckConstraint(_in("modo", MODOS_RESUMO), name="modo"),
        Index("ix_pricing_tarefas_resumo_executada", text("executada_em DESC")),
        Index(
            "ix_pricing_tarefas_resumo_segmento_executada",
            "segment_id",
            text("executada_em DESC"),
        ),
        # A pendência: linha com erro e sem melhoria (molde ix_threema_envio_registro_falhas).
        Index(
            "ix_pricing_tarefas_resumo_sem_melhoria",
            text("executada_em DESC"),
            postgresql_where=text("erro AND melhoria IS NULL"),
        ),
        # Para o SET NULL de apagar a tarefa ou a conta não varrer a tabela inteira.
        Index("ix_pricing_tarefas_resumo_tarefa_id", "tarefa_id"),
        Index("ix_pricing_tarefas_resumo_conta_id", "conta_id"),
        # M-718 (migration 0608): a área da linha (a da tarefa no disparo) e a leitura por área.
        CheckConstraint(_in("area", AREAS), name="area"),
        Index("ix_pricing_tarefas_resumo_area_executada", "area", text("executada_em DESC")),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # O mesmo para todas as contas do mesmo disparo (como threema_envio_registro.lote_id).
    lote_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    tarefa_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_tarefas.id", ondelete="SET NULL"),
        nullable=True,
    )
    conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O departamento da tarefa na hora do disparo. Desde a M-501 (05/12/2026), a linha nova
    # grava o centro da CONTA (`pricing_accounts.segment_id`): a tarefa pode ter vários. As
    # linhas antigas ficam como estão.
    segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
    )
    plataforma: Mapped[str] = mapped_column(Text, nullable=False)
    conta: Mapped[str] = mapped_column(Text, nullable=False)
    tarefa: Mapped[str] = mapped_column(Text, nullable=False)
    # As equipes da conta (1/2/3, como a coluna Equipe da aba Contas); vazia = sem equipe.
    equipes: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, default=list, server_default=text("'{}'::integer[]")
    )
    # O horário do disparo: o MESMO em todas as linhas do lote.
    executada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    modo: Mapped[str] = mapped_column(Text, nullable=False)
    resumo: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    erro_detalhe: Mapped[str | None] = mapped_column(Text, nullable=True)
    melhoria: Mapped[str | None] = mapped_column(Text, nullable=True)
    melhoria_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O nome de quem escreveu, na hora (a pessoa pode sair do cadastro).
    melhoria_por_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    melhoria_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # M-828 (13/12/2026, migration 0638): a Melhoria da EQUIPE — a orientação que a equipe escreve
    # na linha para o gerente (o robô lê, M-829). O `melhoria` acima (o texto que o robô escrevia
    # até 13/12) fica como está e some da tela.
    melhoria_equipe: Mapped[str | None] = mapped_column(Text, nullable=True)
    melhoria_equipe_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    melhoria_equipe_por_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    melhoria_equipe_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # M-718 (10/12/2026, migration 0608): a área da tarefa na hora do disparo (a foto, como o
    # resto da linha). As linhas de antes são da Vendas.
    area: Mapped[str] = mapped_column(
        Text, nullable=False, default=AREA_VENDAS, server_default=text("'vendas'")
    )
