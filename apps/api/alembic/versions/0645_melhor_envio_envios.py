"""Pedidos › Envios Melhor Envio: a etiqueta do envio próprio dentro do DaVinci (13/12/2026)

Pedido do Eduardo (13/12/2026): a etiqueta do envio próprio (Amazon KIA, SEDEX pelo Melhor Envio)
feita dentro do DaVinci, pela API do Melhor Envio, como no Bling. Ver `app/models/melhor_envio.py`.

ESTRUTURA (só aditiva, duas tabelas novas, vazias):
- `melhor_envio_envios`: um envio por pedido (o número do sistema), com o formulário, o resultado
  de cada etapa e o histórico. Índice único parcial: no máximo um envio vivo por pedido (o
  cancelado fica guardado).
- `melhor_envio_remetentes`: o remetente do carrinho (`padrao` ou o id da conta).

DOWNGRADE: para e avisa se houver envio gravado (perderia a ligação com o Melhor Envio).

`SET LOCAL lock_timeout`: a chave estrangeira pega um lock curto em `users`.

Revision ID: 0645_melhor_envio_envios
Revises: 0636_chamados_valor_cobrado
Create Date: 2026-12-13
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0645_melhor_envio_envios"
down_revision: str | None = "0636_chamados_valor_cobrado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".melhor_envio_envios (
            id                  uuid NOT NULL DEFAULT gen_random_uuid(),
            pedido_bling        text NOT NULL,
            pedido_marketplace  text,
            plataforma          text,
            conta               text,
            store_info_id       uuid,
            ambiente            text NOT NULL DEFAULT 'producao',
            status              text NOT NULL DEFAULT 'rascunho',
            servico_id          integer NOT NULL DEFAULT 2,
            servico_nome        text,
            altura              integer NOT NULL DEFAULT 15,
            largura             integer NOT NULL DEFAULT 15,
            comprimento         integer NOT NULL DEFAULT 15,
            peso                numeric(8, 3) NOT NULL DEFAULT 0.5,
            valor_declarado     numeric(12, 2) NOT NULL DEFAULT 1000,
            destinatario        jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            remetente           jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            produtos            jsonb NOT NULL DEFAULT '[]'::jsonb,
            nf_chave            text,
            frete_cotado        numeric(12, 2),
            prazo_dias          integer,
            frete_projetado     numeric(12, 2),
            cotado_em           timestamptz,
            autorizado_em       timestamptz,
            autorizado_por      text,
            autorizacao_motivo  text,
            me_id               text,
            me_protocolo        text,
            me_preco            numeric(12, 2),
            carrinho_em         timestamptz,
            me_compra_id        text,
            comprado_em         timestamptz,
            comprado_por        text,
            gerado_em           timestamptz,
            etiqueta_url        text,
            impresso_em         timestamptz,
            rastreio            text,
            rastreio_em         timestamptz,
            etiqueta_guardada_em timestamptz,
            etiqueta_sha256     text,
            amazon_avisado_em   timestamptz,
            amazon_aviso        text,
            cancelado_em        timestamptz,
            cancelado_por       text,
            erro                text,
            erro_etapa          text,
            historico           jsonb NOT NULL DEFAULT '[]'::jsonb,
            created_by          uuid,
            created_at          timestamptz NOT NULL DEFAULT now(),
            updated_at          timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_melhor_envio_envios PRIMARY KEY (id),
            CONSTRAINT fk_melhor_envio_envios_created_by_users FOREIGN KEY (created_by)
                REFERENCES "{SCHEMA}".users (id) ON DELETE SET NULL
        )
        """
    )
    op.execute(
        f'CREATE UNIQUE INDEX uq_melhor_envio_envios_pedido_vivo ON "{SCHEMA}".melhor_envio_envios'
        " (pedido_bling) WHERE cancelado_em IS NULL"
    )
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".melhor_envio_remetentes (
            chave           text NOT NULL,
            dados           jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            atualizado_por  text,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_melhor_envio_remetentes PRIMARY KEY (chave)
        )
        """
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    gravados = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".melhor_envio_envios'))
        .scalar_one()
    )
    if gravados:
        raise RuntimeError(
            f"{gravados} envio(s) do Melhor Envio gravado(s): o downgrade apagaria a ligação "
            "com o Melhor Envio. Confira antes de desfazer."
        )
    op.execute(f'DROP TABLE "{SCHEMA}".melhor_envio_remetentes')
    op.execute(f'DROP TABLE "{SCHEMA}".melhor_envio_envios')
