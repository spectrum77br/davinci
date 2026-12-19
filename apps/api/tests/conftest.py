"""Test fixtures: isolated `davinci_test` schema in the same Postgres.

Strategy: override DATABASE_SCHEMA before app imports so all models bind to
`davinci_test`, then replace `app.db.engine` / `SessionLocal` with a NullPool
engine that bakes `search_path = davinci_test, public` into every new asyncpg
connection via `server_settings`.
"""

import os
import uuid
from collections.abc import AsyncIterator, Callable
from typing import NamedTuple

import pytest
import pytest_asyncio

# Cada lote de agentes roda no SEU schema (DAVINCI_TEST_SCHEMA) para não
# travar um no DROP SCHEMA do outro; sem a variável, o de sempre.
TEST_SCHEMA = os.environ.get("DAVINCI_TEST_SCHEMA", "davinci_test")

os.environ["DATABASE_SCHEMA"] = TEST_SCHEMA
os.environ.setdefault("OWNER_OPEN_ID", "email:owner@davinci-test.com")
# A caixa de e-mail da Amazon do atendimento (IMAP/SMTP) é de VERDADE quando
# o `.env` local a tem: teste nenhum pode ler nem mandar e-mail por ela (nem
# depender de ela existir — o teste que precisa liga por monkeypatch).
# Variável de ambiente vence o `.env` no pydantic-settings.
for _var in (
    "ATENDIMENTO_AMAZON_IMAP_HOST",
    "ATENDIMENTO_AMAZON_IMAP_USUARIO",
    "ATENDIMENTO_AMAZON_IMAP_SENHA",
    "ATENDIMENTO_AMAZON_SMTP_HOST",
    "ATENDIMENTO_AMAZON_SMTP_USUARIO",
    "ATENDIMENTO_AMAZON_SMTP_SENHA",
    "ATENDIMENTO_AMAZON_REMETENTE",
):
    os.environ[_var] = ""
# A NF automática espera o pedido ML/Shopee recém-chegado até o shipment check
# ler o envio e o CEP da entrega (services/cep_loja, 10 min em produção). Os
# pedidos dos testes acabaram de cair e ninguém lê o envio: sem isto, todo
# teste que roda o enfileirar com Shopee/ML ficaria esperando. Como a espera do
# Flex (`flex_espera_envio_min`, 0 de fábrica), a espera do CEP tem teste
# próprio (test_nf_auto_enfileirar, que liga por monkeypatch).
os.environ.setdefault("NF_CEP_LOJA_ESPERA_MIN", "0")
# A 2ª chance do agente (config `atendimento_agente_segunda_chance`, "sombra" em produção) faz
# uma rodada a mais do agente e do verificador depois do "não" de conteúdo: nos testes a API de
# mentira tem a fila contada, então ela fica desligada (o teste dela liga por monkeypatch —
# test_atendimento_agente_segunda_chance_0412).
os.environ.setdefault("ATENDIMENTO_AGENTE_SEGUNDA_CHANCE", "desligada")
# A LIBERAÇÃO de 15/12/2026 (config `atendimento_agente_solto`, ligada em produção) muda o que o
# agente manda sozinho. As suítes de antes conferem cada trava como ela era: nos testes a chave
# fica desligada, e os testes da liberação ligam por monkeypatch
# (test_atendimento_agente_solto_1512).
os.environ.setdefault("ATENDIMENTO_AGENTE_SOLTO", "false")

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

import app.db as _db  # noqa: E402
from app.config import get_settings  # noqa: E402

# Build a test engine that pins search_path at the asyncpg connection level.
# NullPool guarantees every checkout opens a fresh connection — no chance of
# inheriting a pre-cached statement tied to the wrong type OID.
_test_engine = create_async_engine(
    get_settings().database_url,
    echo=False,
    poolclass=NullPool,
    connect_args={
        "server_settings": {
            "search_path": f"{TEST_SCHEMA},public",
            "jit": "off",
        },
    },
)
_test_session = async_sessionmaker(_test_engine, expire_on_commit=False, class_=AsyncSession)

# Swap the module-level objects so `get_session`, `session_scope`, etc. all
# resolve to the test engine via attribute lookup at call time.
_db.engine = _test_engine
_db.SessionLocal = _test_session

from app.deps.auth import (  # noqa: E402
    get_current_user,
    require_active_user,
    require_admin,
    require_user,
)
from app.historico import sql as historico_sql  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, User, UserRole, UserStatus  # noqa: E402
from app.routers import nfse as nfse_router  # noqa: E402
from app.security.senha_extra import (  # noqa: E402
    require_empresas_unlock,
    require_nfse_unlock,
)
from app.services import contas_financeiras_cadastros as cadastros_conta  # noqa: E402
from app.services import equipes as equipes_svc  # noqa: E402


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _setup_schema():
    """Drop+recreate the test schema, manually create the PG enums (the User
    model declares enums with `create_type=False`), then run `create_all`."""
    enums = {
        "user_role": ("admin", "user"),
        "user_status": ("pending", "active", "suspended"),
        "marketplace": (
            "ml",
            "shopee",
            "amazon",
            "aliexpress",
            "temu",
            "tiktok",
            "shein",
            "magalu",
            "carrefour",
            "netshoes",
            "site",
        ),
        "store_status": (
            "active",
            "inactive",
            "closing",
            "banned",
            "pending",
            "under_review",
        ),
        "cadastro_tipo": ("fone", "email", "dominio", "servidor"),
        "cadastro_status": ("active", "inactive", "excluded"),
        # Match the model's IntegrationPlatform enum (models/enums.py). Without
        # tiktok/temu/shein even a `platform == 'tiktok'` filter fails casting
        # the literal to the enum type in the test schema.
        "integration_platform": (
            "bling",
            "ml",
            "shopee",
            "amazon",
            "tiktok",
            "temu",
            "shein",
            "magalu",
            "carrefour",
        ),
        "link_sync_status": (
            "ok",
            "skipped",
            "retryable",
            "fatal",
            "pending",
            "requires_review",
        ),
        "background_job_type": (
            "sync_all",
            "sync_product",
            "auto_link",
            "audit",
            "sync_bling_costs",
            "import_listings",
            "import_bling_products",
            "push_prices_batch",
            "backfill_ml_stock",
            "ingest_bling_order",
            "conferir_precos",
        ),
        "background_job_status": (
            "pending",
            "running",
            "succeeded",
            "failed",
            "cancelled",
        ),
        "sync_log_action": (
            "refresh_bling",
            "update_stock",
            "update_price",
            "store_status_change",
            "auto_link",
            "test_connection",
            "webhook_unmatched",
        ),
        "alert_type": (
            "low_stock",
            "sync_failure",
            "listing_banned",
            "requires_review",
            "daily_sync_completed",
            "token_expiring",
            "generic",
            "tarefa_atribuida",
            # 0542 (M-221): o aviso "Escreva a melhoria" do Resumo da Tabela de Preços.
            "tabela_precos_melhoria",
        ),
        "alert_severity": ("info", "warning", "error", "success"),
        "listing_status": (
            "active",
            "paused",
            "closed",
            "under_review",
            "inactive",
        ),
        "listing_request_status": (
            "pending",
            "in_progress",
            "completed",
            "rejected",
        ),
        "department": ("celular", "mala", "eletro", "catalogo"),
        "pricing_platform": (
            "mercadolivre",
            "shopee",
            "temu",
            "amazon",
            "aliexpress",
            "tiktok",
            "magalu",
            "shein",
            "carrefour",
            "netshoes",
        ),
        # Mesmos valores de produção (0021: NA/SV; 0040: error/no_link) — o
        # envio grava no_link/error na célula.
        "cell_status": ("auto", "manual", "locked", "disabled", "NA", "SV", "error", "no_link"),
    }
    async with _test_engine.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
        await conn.execute(text(f'CREATE SCHEMA "{TEST_SCHEMA}"'))
        for name, values in enums.items():
            vals = ", ".join(f"'{v}'" for v in values)
            await conn.execute(text(f'CREATE TYPE "{TEST_SCHEMA}".{name} AS ENUM ({vals})'))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(
            text(
                f"""
                CREATE TABLE "{TEST_SCHEMA}".verificar_margem (
                    bling_order_item_id uuid PRIMARY KEY,
                    pedido_bling text,
                    pedido_marketplace text,
                    bling_id bigint,
                    sku text,
                    produto text,
                    quantidade integer,
                    data timestamptz,
                    situacao text,
                    situacao_nome text,
                    loja_nome text,
                    bling_status_margem text,
                    aprovado_por uuid,
                    verificado boolean,
                    bling_valorbase_item numeric,
                    bling_custofrete_item numeric,
                    bling_taxacomissao_item numeric,
                    bling_custo_produtos numeric,
                    bling_lucro_calculado numeric,
                    bling_margem_calculado numeric,
                    bling_listing_type text,
                    plataforma_bling text,
                    plataforma_financeiro text,
                    marketplace_liquido_base_margem_item numeric,
                    marketplace_valor_bruto_item numeric,
                    marketplace_taxas_item numeric,
                    marketplace_frete_real_cobrado_item numeric,
                    marketplace_frete_item numeric,
                    marketplace_margem numeric,
                    -- Lucro real do item (marketplace): somado por pedido nas
                    -- mensagens Threema da Margem (Informar + aviso do
                    -- auto-hold). Existe em prod desde sempre; faltava aqui.
                    marketplace_lucro numeric,
                    evento_freight numeric,
                    evento_frete_anuncio numeric,
                    -- Carimbo do sync financeiro ('pending' = sem transação
                    -- ainda). Referenciado por _FRETE_PLATAFORMA_SQL
                    -- (amazon/tiktok) desde 6efb8ac/ee90ca3 — faltava aqui e
                    -- TODOS os testes de margem quebravam com UndefinedColumn.
                    financeiro_status text,
                    frete_projetado_item numeric,
                    margem_minima numeric,
                    ajustes numeric,
                    pricing_account_id uuid,
                    pricing_account_name text,
                    pricing_account_listing_type text,
                    -- Elo pedido→segmento (Datas Especiais, migration 0233):
                    -- existe em prod desde a view 0058, mas faltava aqui —
                    -- _MARGEM_DATA_ESPECIAL_SQL referencia a coluna em toda
                    -- listagem/triagem de margem.
                    pricing_leaf_segment_id uuid,
                    pricing_leaf_segment_name text,
                    item_proportion numeric,
                    saldo_final numeric,
                    -- Totais por pedido + carimbo do financeiro (raio-X do
                    -- saldo). Em sincronia com o snapshot real de prod.
                    bling_valorbase_pedido numeric,
                    bling_custofrete_pedido numeric,
                    bling_taxacomissao_pedido numeric,
                    marketplace_valor_bruto_pedido numeric,
                    marketplace_taxas_pedido numeric,
                    marketplace_frete_pedido numeric,
                    marketplace_rebate_pedido numeric,
                    marketplace_desconto_pedido numeric,
                    marketplace_reembolso_pedido numeric,
                    marketplace_imposto_pedido numeric,
                    marketplace_ajuste_pedido numeric,
                    marketplace_liquido_base_margem_pedido numeric,
                    financeiro_atualizado_em timestamptz
                )
                """
            )
        )
        # Snapshot de valuation (caixa/estoque/receber por dia). Tabela criada só
        # por migration (0017), sem ORM model → não vem do create_all. Recriada
        # aqui à mão pra os testes da página Valuation (giro de venda lê o
        # `estoque` daqui como denominador).
        await conn.execute(
            text(
                f"""
                CREATE TABLE "{TEST_SCHEMA}".valuation (
                    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    data date,
                    caixa double precision,
                    estoque double precision,
                    receber double precision,
                    rentabilidade double precision
                )
                """
            )
        )
        # Snapshot diário do estoque Bling por local (migration 0153, sem ORM
        # model → não vem do create_all). Denominador do Giro por categoria:
        # bucket Celular = soma de PI/SA/SP/RA/CD/CI/US; Mala/Eletro têm chave
        # própria em por_local.
        await conn.execute(
            text(
                f"""
                CREATE TABLE "{TEST_SCHEMA}".valuation_estoque_bling_diario (
                    data date PRIMARY KEY,
                    total_qtd bigint NOT NULL DEFAULT 0,
                    total_valor numeric(16,2) NOT NULL DEFAULT 0,
                    por_local jsonb NOT NULL DEFAULT '{{}}'::jsonb,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    updated_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        )
        # Ledger de envios por evento: as TABELAS vêm do create_all (são
        # models), mas a FUNÇÃO + TRIGGER não — recriadas aqui à mão, em
        # sincronia com alembic/versions/0157_bling_envio_correcao.py (corpo
        # atual da função; 0156 criou o trigger), pra que inserts/updates de
        # situação em bling_orders disparem a captura também nos testes.
        # Nomes NÃO-qualificados de propósito: o search_path do engine de teste
        # (davinci_test,public) resolve tudo pro schema de teste — e evita o
        # S608 que f-strings com INSERT disparam.
        await conn.execute(
            text(
                """
            CREATE OR REPLACE FUNCTION bling_envio_evento_capture_fn()
            RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE
                v_today date := ((now() AT TIME ZONE 'America/Sao_Paulo')
                                 - interval '10 hours')::date;
                v_old_day date;
                v_found boolean;
            BEGIN
                IF NEW.situacao IS DISTINCT FROM '15'
                   OR NEW.bling_id IS NULL OR NEW.item_index IS NULL THEN
                    RETURN NULL;
                END IF;

                SELECT shipping_day INTO v_old_day
                FROM bling_envio_evento
                WHERE bling_id = NEW.bling_id AND item_index = NEW.item_index;
                v_found := FOUND;

                IF NOT v_found THEN
                    INSERT INTO bling_envio_evento
                        (bling_id, item_index, item_codigo, numero,
                         occurred_at, shipping_day)
                    VALUES (NEW.bling_id, NEW.item_index, NEW.item_codigo,
                            NEW.numero, now(), v_today)
                    ON CONFLICT (bling_id, item_index) DO NOTHING;
                    RETURN NULL;
                END IF;

                IF TG_OP = 'UPDATE'
                   AND OLD.situacao IS DISTINCT FROM '15'
                   AND (OLD.situacao IS NULL OR OLD.situacao IN
                        ('6','12','21','83955','83962','83966','84686','545901','83965'))
                   AND v_old_day IS DISTINCT FROM v_today THEN
                    UPDATE bling_envio_evento
                    SET shipping_day = v_today, occurred_at = now(),
                        item_codigo = NEW.item_codigo, numero = NEW.numero
                    WHERE bling_id = NEW.bling_id AND item_index = NEW.item_index;

                    INSERT INTO bling_envio_correcao
                        (bling_id, numero, item_codigo, dia_anterior, dia_novo)
                    VALUES (NEW.bling_id, NEW.numero, NEW.item_codigo,
                            v_old_day, v_today)
                    ON CONFLICT (bling_id, dia_anterior, dia_novo) DO NOTHING;
                END IF;
                RETURN NULL;
            END;
            $$
            """
            )
        )
        await conn.execute(
            text(
                """
            CREATE TRIGGER bling_orders_envio_evento_capture
            AFTER INSERT OR UPDATE OF situacao
            ON bling_orders
            FOR EACH ROW
            EXECUTE FUNCTION bling_envio_evento_capture_fn()
            """
            )
        )
        # Histórico (25/09/2026): as mesmas funções e o mesmo gatilho da
        # migration 0331, em todas as tabelas de negócio do schema de teste.
        # Só gravam quando um pedido de pessoa marca a transação — os testes
        # que autenticam pelo `auth_as` não marcam nada.
        for comando in historico_sql.funcoes(TEST_SCHEMA):
            await conn.execute(text(comando))
        nomes = [
            r[0]
            for r in await conn.execute(
                text(historico_sql.TABELAS_SEM_GATILHO),
                {"schema": TEST_SCHEMA, "gatilho": historico_sql.NOME_GATILHO},
            )
        ]
        for tabela in historico_sql.a_cobrir(nomes):
            await conn.execute(text(historico_sql.criar_gatilho(TEST_SCHEMA, tabela)))
    yield
    async with _test_engine.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
    await _test_engine.dispose()


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    async with _test_session() as session:
        yield session


_CLEANUP_TABLES = (
    # 0653 (15/12/2026): registro dos logins de loja entregues ao Gerente de Chamados (FK SET
    # NULL → chamados_cerebros e store_info: a linha não some sozinha com a loja).
    "chamado_login_usos",
    # 0650 (M-867): o Financeiro por pedido da Devolução (FK → financeiro_contas, users).
    "devolucao_pedido_financeiro",
    # 0645 (13/12/2026): Pedidos › Envios Melhor Envio (FK SET NULL → users) e os remetentes.
    "melhor_envio_envios",
    "melhor_envio_remetentes",
    # 0532 (M-172/M-173/M-180): o quadro de transições (FK RESTRICT → situacao_bling e SET NULL →
    # users), o histórico de situação e as alterações do pedido (SET NULL → users): antes das duas.
    # Teste que precisa das 38 da carga as põe ele mesmo (pedido_situacao.TRANSICOES_INICIAIS).
    "pedido_transicoes",
    "pedido_situacao_historico",
    "pedido_alteracoes",
    # 0684 (M-1011): a situação dona no DaVinci (SET NULL → users).
    "pedido_situacao_local",
    # 0685 (M-1012): a nota do pedido (SET NULL → users).
    "pedido_nota_linha",
    # 0522 (M-122): a Condição marcada no produto (FK RESTRICT → produto_cadastros): antes dos
    # nomes.
    "produto_regra_condicoes",
    # 0539 (M-210): a Composição e o Produto modelo do produto (FK RESTRICT → produto_cadastros):
    # as regras do produto também antes dos nomes.
    "produto_regras",
    # 0580 (M-525, 06/12/2026): as cargas gravadas do Produtos 2 (sem FK).
    "produto_regras_cargas",
    # 0555 (M-356): as regras de prioridade (FK SET NULL → users) e o registro do robô.
    "produto_prioridade_regras",
    "prioridade_regras_registro",
    # 0556 (M-361): a Cidade da Tag de envio (FK CASCADE → produto_cadastros).
    "produto_tag_cidades",
    # 0646 (M-869): o Fornecedor da Tag de envio (CASCADE → produto_cadastros; SET NULL →
    # financeiro_agentes).
    "produto_tag_fornecedores",
    # 0603 (M-741): o "Texto na descrição" da Composição (FK CASCADE → produto_cadastros).
    "produto_composicao_textos",
    # 0557 (M-357): a tag do Flex da conta (FK RESTRICT → produto_cadastros): antes dos nomes.
    "store_info_flex",
    # 0558 (M-365): o que a rodada de observar a tag por conta guarda.
    "flex_tag_conta",
    "flex_tag_leitura",
    # 0508 (M-29): Cadastros › Produtos — os nomes antes dos tipos (FK RESTRICT).
    "produto_cadastros",
    "produto_cadastro_tipos",
    # 0387: as tabelas NOSSAS por cima da Central (FK → mail_*, users,
    # atendimento_*, integrations, store_info, marcas): antes de todas.
    "mail_reconciliation",
    "mail_message_tuta",
    "mail_agente_v2",
    "mail_outbox_meta",
    "mail_message_meta",
    "mail_folders",
    "atendimento_regras_pasta_email",
    "mail_mailbox_settings",
    "mail_outbox",
    "mail_attachments",
    "mail_messages",
    "mail_mailboxes",
    "historico_evento",  # FK SET NULL -> users
    "threema_envio_registro",  # 0505: FK SET NULL -> users (ator_id)
    "historico_alteracao",
    "historico_acesso",  # FK -> users: antes de users
    "claude_conectores",  # FK -> users: antes de users
    "sistema_mudanca",  # FK SET NULL -> users (0493)
    "sistema_mudanca_aprovador",  # FK -> users: antes de users
    "sistema_mudanca_robo",  # 0493 (presença do robô)
    "chamados_ia_regras",  # FK -> users: antes de users
    "chamados_ia_avaliacoes",  # FK -> users/chamados: antes dos dois
    "marketing_lives",  # FK -> integrations/users
    "marketing_postagens",  # FK -> criativos/redes_sociais: antes dos dois
    "marketing_creative_files",
    # marketing_creatives tem FK -> marketing_roteiros (SET NULL), então a
    # ordem entre os dois não trava o DELETE; os filhos do roteiro vêm antes
    # por clareza, já que a FK deles é CASCADE.
    "marketing_creatives",
    "marketing_roteiro_personagens",
    "marketing_roteiro_refs",
    "marketing_roteiros",
    "marketing_personagem_arquivos",
    # Requisição referencia personagem (SET NULL) e sobrevive à decisão: sem
    # limpar aqui, a fila de um teste aparece no de outro arquivo.
    # Referencia criativo e roteiro (SET NULL) e sobrevive à decisão: sem
    # limpar aqui, a fila de um teste aparece no de outro arquivo.
    "marketing_ideia_requisicoes",
    "marketing_personagem_requisicoes",
    "marketing_personagens",
    # Atendimento unificado: filhas antes das mães, todas antes de
    # integrations e users (FKs CASCADE/SET NULL para os dois).
    # 0430: o Zap — mídia (FK → mensagens CASCADE, números), eventos (FK →
    # apps), contato (FK → números RESTRICT, conversas), número (FK → contas
    # RESTRICT, canais, marcas), WABA (FK → apps RESTRICT) e app (FK → users):
    # nesta ordem, antes de mensagens/conversas/canais e de marcas/users.
    "atendimento_zap_midias",
    "atendimento_zap_eventos",
    "atendimento_zap_contatos",
    "atendimento_zap_numeros",
    # 0639 (M-855): os telefones do Zap (sem FK; o id do ligado = o do número).
    "atendimento_zap_linhas",
    "atendimento_zap_contas",
    "atendimento_zap_apps",
    # 0366: o registro das automáticas (FK → regras/conversas/mensagens) e
    # as regras (FK → integrations/users): antes de todas.
    "atendimento_automacao_registros",
    "atendimento_automacao_regras",
    # 0379: a troca de produto (FK → conversas/mensagens/users): antes delas.
    "atendimento_trocas",
    # 0420 (agente): os pares e o replay (FK → conversas/mensagens): antes
    # delas; os fatos (FK → integrations/products) e o instantâneo dos sites
    # da marca (sem FK) — os globais sobreviveriam entre os testes.
    "atendimento_pares",
    # 0479: o banco de respostas (FK → conversas/integrations, SET NULL): sem a
    # limpeza, a linha de um teste sobreviveria no seguinte.
    "atendimento_respostas",
    # 0480: o julgamento da edição (FK → avaliações/rascunhos CASCADE): antes delas.
    "atendimento_julgamentos",
    # 0480: o retrato da régua (FK → canais CASCADE): antes deles.
    "atendimento_regua",
    "atendimento_agente_replay",
    "atendimento_fatos",
    "atendimento_site_produtos",
    # 0353: histórico da etiqueta e reclamações (FK → conversas/users/integrations).
    "atendimento_etiquetas_historico",
    "atendimento_reclamacoes",
    # 0358: a avaliação ganhou FK → conversas e users (SET NULL): antes delas.
    "atendimento_avaliacoes_loja",
    # 0362: carrinho (FK → canais/conversas/users), comentário (FK →
    # publicação CASCADE, conversas) e publicação (FK → canais): antes delas.
    "atendimento_carrinhos",
    "atendimento_comentarios",
    "atendimento_publicacoes",
    "atendimento_avaliacoes",
    "atendimento_rascunhos",
    "atendimento_mensagens",
    "atendimento_conversas",
    "atendimento_canais",
    "atendimento_regras",
    "atendimento_modelos",
    # Parte 2: índices do cartão "Cliente" (FK CASCADE → integrations) e a
    # lista de assuntos do manual (sem FK).
    "atendimento_pedidos_comprador",
    "atendimento_categorias",
    "dm_mensagens",  # FK -> dm_conversas: antes dela
    "dm_contas",  # FK -> redes_sociais
    "dm_conversas",  # FK -> redes_sociais/users: antes dos dois
    "redes_sociais_tokens",
    "redes_sociais",  # FK CASCADE -> marcas: antes de marcas
    "marca_email_padroes",
    "marca_emails",
    "marcas",
    # Garantias (0380): anexo -> atendimento -> garantia; log -> garantia;
    # todas com FK RESTRICT -> users. As três primeiras só aceitam INSERT (o
    # gatilho garantia_so_insercao): o _wipe liga a marca de expurgo.
    "garantia_atendimento_anexos",
    "garantia_atendimentos",
    "garantia_log",
    # Garantia automática (0434): o ponteiro (CASCADE nos dois lados) e as
    # pendências do robô (sem FK).
    "garantia_conversas",
    "garantia_pendencias",
    # Garantia × SAC (0459): o caso do SAC (CASCADE na conversa, SET NULL na
    # garantia) e a vigência do prazo do produto (CASCADE no produto).
    "garantia_sac",
    "pricing_garantia_prazo",
    "garantias",
    "imobilizado_historico",  # FK RESTRICT -> imobilizado/users
    "imobilizado",  # FK RESTRICT -> users
    "tarefas",  # FK RESTRICT -> users
    "import_kit_marks",
    "import_kit_bases",
    "import_kit_variations",
    # Tabelas da aba Importação (etapas 1-4 do Celular). Ordem: filhas
    # antes das pais — items refs lotes+products, resumo refs lotes.
    "import_lote_divisoes",
    "import_lote_items",
    "import_resumo",
    "financeiro_simulacao",
    "import_lotes",
    "import_products",
    "import_cotacao_params",
    # 0680 (M-987): o Simulador de Compras (FK SET NULL → users), de volta aos valores de fábrica.
    "compras_simulador",
    # 0681 (M-988): a Cotação em lista (FK SET NULL → financeiro_agentes e users).
    "cotacao_arquivos",  # 0681 (M-989): as Fotos da linha (CASCADE → cotacao_itens)
    "cotacao_itens",
    "alerta_leituras",  # 0505 (M-19): FK -> alerts/users
    "alerts",
    "listing_requests",
    # 0529 (M-157): as variações (FK SET NULL → leitura) antes das leituras
    # (FK → integrations/background_jobs).
    "listing_variations",
    "listing_leituras",
    "listings",
    "pricing_overrides",
    # 0499 (M-2): a margem por produto (CASCADE no produto) e a Geral por
    # departamento (sem FK que a apague: a margem de um teste não vaza).
    "pricing_conferencia_margem_produto",
    "pricing_conferencia_margem",
    # 0542 (M-218/M-221): o Resumo (FK SET NULL → tarefa, conta, segmento e users) e as
    # Tarefas (FK RESTRICT → segments, SET NULL → users): antes das contas e dos segmentos.
    "pricing_tarefas_resumo",
    # 0573 (M-501): os centros da tarefa (CASCADE na tarefa, RESTRICT nos segmentos).
    "pricing_tarefa_centros",
    "pricing_tarefas",
    # 0503 (M-12): o Ads da conta e do produto (CASCADE na conta e no produto).
    "pricing_ads_produto",
    "pricing_ads_conta",
    # 0513 (M-74): Margem mín, DUIMP padrão e Condição especial por produto (FK SET NULL → users).
    "produto_condicoes_especiais",
    # (produto_regras: lá em cima, antes de produto_cadastros — 0539.)
    # 0524 (M-126): os quadros Fotos medidas / Fotos salvado do produto (FK SET NULL → users).
    "produto_midias",
    # 0525 (M-142): os códigos desmarcados no menu Certificado (FK SET NULL → users).
    "produto_sem_certificado",
    "verificar_margem",
    "valuation",
    "valuation_estoque_bling_diario",
    "pricing_products",
    "pricing_accounts",
    # 0607 (M-727): as contas do Financeiro apontam para o centro de custo e para o cadastro
    # Financeiro (RESTRICT): saem antes dos dois; o cadastro (0606, M-726) sai no fim, depois das
    # equipes.
    # 0615 (M-748): os reembolsos apontam para a conta (SET NULL), o tipo e o centro de custo
    # (RESTRICT): saem antes dos três. A virada (uma linha) junto.
    "reembolsos",
    "reembolso_virada",
    # 0647 (M-870): o que a Conferência pagou aponta para a conta (SET NULL).
    "conferencia_pagamentos",
    # 0664 (M-955): a comissão aponta para a conta (SET NULL) e para a equipe (RESTRICT).
    "comissao_pagamento_pedidos",
    "comissao_pagamentos",
    "comissao_pendencias",
    "financeiro_contas",
    # 0703 (M-1105): a Regra de lançamento aponta (RESTRICT) para empresa, categoria, centro e
    # parceiro: sai antes deles. Vazia no começo (a carga é da migration): quem grava cria a linha.
    "financeiro_juncoes",
    # 0614 (M-746): os tipos de reembolso (Cadastros › Pedidos › Reembolso); o teste põe os dele.
    "reembolso_tipos",
    # 0617 (M-756): o cadastro de Plataforma (cada teste põe o dele; vazio = a reserva).
    "plataformas",
    # 0514 (M-76): o centro de custo aponta para a raiz (RESTRICT): sai antes dos segmentos.
    "centros_custo",
    "segments",
    "audit_dismissed_skus",
    "pricing_push_idempotency",
    "store_info",
    # 0562 (M-438): as contas e as cotas apontam para o banco, e ele para a empresa (RESTRICT).
    "financeiro_consorcio",
    "bancos",
    # 0712 (M-1118): os cadastros da conta financeira (a conta aponta para os dois, RESTRICT, e o
    # banco para a categoria); o `_wipe` grava de novo a carga da migration.
    "conta_financeira_bancos",
    "conta_financeira_categorias",
    "sync_logs",
    "oauth_states",
    "cadastros_stores",
    "adspower_servidor_auto",  # 0594: FK SET NULL -> cadastros
    "cadastros",
    "product_links",
    "products",
    "product_categories",
    "margem_audit",
    "prioridade_estoque_movimentos",
    # 0453: linhas antes do cabeçalho (FK); o cabeçalho antes de users.
    "estoque_transferencia_linhas",
    "estoque_transferencias",
    # 0510 (M-43/M-46): entradas do "Incluir" e trocas de tag (itens antes do cabeçalho).
    "estoque_entradas",
    "produto_trocas_tag_itens",
    "produto_trocas_tag",
    "margens",
    "chamado_anexo",
    "chamado_mensagem",
    "chamado_revisao_dias",
    "chamados",
    "chamados_cerebros",
    "chamados_leitores",
    "refunds",
    "devolucao_mensagem_comprador",
    "devolutions",
    "bling_envio_correcao",
    "bling_envio_evento",
    "bling_orders",
    # 0535: o CEP da entrega que a loja diz (sem FK; por pedido do Bling).
    "pedido_cep_loja",
    # 0536: o prazo pela agenda (SET NULL → integrations) e a agenda de envio do ML
    # (CASCADE → integrations): antes de integrations.
    "ml_prazo_agenda",
    "ml_agenda_envio",
    "situacao_bling",
    "background_job_details",
    "background_jobs",
    # Flex (0367): FK → integrations (CASCADE/SET NULL) e users (SET NULL).
    "flex_robo_nao_mexe",  # 0595: anúncios em que o robô não mexe
    "flex_emergencia",
    "flex_local",  # o local de saída que um teste trocou volta ao de fábrica
    "flex_ajuste",  # o modo / a Shopee / o pedido no .sp que um teste trocou
    "flex_conta",
    "flex_log",
    "flex_anuncio_estado",
    "flex_pedido",
    "pedido_item_armazem",  # 0602: o armazém do item que chegou sem ele no código
    "pedido_item_local",  # 0613: o item que o DaVinci pôs no pedido (FK SET NULL → users)
    "pedido_ajuste_local",  # 0616: o Alterar e a lixeira do pedido (FK SET NULL → users)
    "pedido_item_armazem_leitura",
    "integrations",
    "stores",
    # NFS-e (antes de companies/company_certificates/users)
    "nfse_chamada",
    "nfse_evento",
    "nfse_emissao",
    "nfse_modelo",
    "nfse_tomador",
    "company_fiscal",
    "compra_pedido_item",
    "compra_pedido",
    "compra_produto",
    "compra_vendedora",
    "companies",
    "faturas",
    "nf_command",
    "nf_nota",
    "nf_etiqueta_arquivo",
    "nf_faturamento",
    "nf_catalogo_mala",
    "nf_faturador",
    "nf_etiqueta",
    "nf_impressao",
    "automacoes",
    # 0506 (Cadastro dos envios Threema): destinatário tem FK → envio,
    # logistica_status, users, grupo (RESTRICT) e contato; membro → grupo,
    # contato e users. Antes de todas elas.
    "threema_envio_destinatario",
    "threema_grupo_membro",
    "threema_grupo",
    "threema_contato",
    "threema_envio",
    "threema_cadastro_estado",
    "logistica_status_anexo",
    "logistica_status",
    "logistica_robo_comando",
    "logistica_mensagem_cliente",
    "logistica_mensagem_template",
    "logistica",
    "devolucao_rastreio",
    # Conferência Shopee (0375): a coleta tem FK → execução (CASCADE) e →
    # conta (SET NULL): vem antes das duas. O saldo não tem FK. O histórico por
    # dia (0561) tem FK → conta (RESTRICT).
    "conferencia_dia",
    "conferencia_shopee_coleta",
    "conferencia_shopee_execucao",
    "conferencia_shopee_conta",
    "conferencia_shopee_saldo",
    "threema_informar_config",
    "user_settings",
    "gerente_agentes",  # 0654: FK -> users (SET NULL, não some sozinha)
    "users",
    # 0678 (M-976): o nome de quem foi excluído; sem chave estrangeira, não some com a pessoa.
    "usuarios_excluidos",
    # 0658 (M-916): as equipes, depois de quem aponta para elas; o `_wipe` grava de novo as 3.
    "equipes",
    # 0606 (M-726): o cadastro Financeiro. Desde a 0661 (M-946) a equipe aponta para o Fornecedor
    # (RESTRICT): sai depois das equipes.
    "financeiro_agentes",
)


async def _wipe(db: AsyncSession) -> None:
    # Só nesta transação: libera o DELETE nas tabelas "só inserção" da garantia.
    await db.execute(text("SELECT set_config('davinci.garantia_expurgo', 'sim', true)"))
    # 0700 (M-1099): o Parceiro aponta para a Empresa do grupo (RESTRICT), e as empresas saem
    # antes dele (a equipe aponta para o Parceiro e sai depois das pessoas): solta antes.
    await db.execute(
        text("UPDATE financeiro_agentes SET company_id = NULL WHERE company_id IS NOT NULL")
    )
    # 0703 (M-1105): a Empresa pagadora da equipe (RESTRICT), pelo mesmo motivo.
    await db.execute(text("UPDATE equipes SET company_id = NULL WHERE company_id IS NOT NULL"))
    for tbl in _CLEANUP_TABLES:
        await db.execute(text(f"DELETE FROM {tbl}"))  # noqa: S608
    # As 3 equipes de hoje, como a 0658 deixa a produção: a próxima é a 104/4.
    await db.execute(
        text(
            "INSERT INTO equipes (id, numero, nome) VALUES "
            "(101, 1, 'Equipe 1'), (102, 2, 'Equipe 2'), (103, 3, 'Equipe 3')"
        )
    )
    await db.execute(text("SELECT setval('equipes_numero_seq', 3)"))
    # M-1118: as 3 categorias e os 11 bancos da conta financeira, como a 0712 deixa a produção.
    for nome in cadastros_conta.CATEGORIAS_INICIAIS:
        await db.execute(
            text("INSERT INTO conta_financeira_categorias (nome, funciona_como) VALUES (:n, :n)"),
            {"n": nome},
        )
    for nome, categoria in cadastros_conta.BANCOS_INICIAIS.items():
        await db.execute(
            text(
                "INSERT INTO conta_financeira_bancos (nome, categoria_id, ativo)"
                " SELECT :n, id, :a FROM conta_financeira_categorias WHERE nome = :c"
            ),
            {"n": nome, "c": categoria, "a": nome not in cadastros_conta.BANCOS_INATIVOS},
        )
    await db.commit()
    # A lista que este processo guarda volta à das três (M-917), no lugar: quem importou
    # `NOMES_EQUIPES` pelo nome continua com o mesmo objeto.
    equipes_svc._ultima = None
    equipes_svc._atualizar_mapas(equipes_svc.RESERVA_EQUIPES)


@pytest_asyncio.fixture(autouse=True)
async def _cleanup(db: AsyncSession):
    await _wipe(db)
    yield
    await _wipe(db)


async def _make_user(
    db: AsyncSession,
    *,
    email: str | None = None,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    permissions: dict | None = None,
) -> User:
    email = email or f"u-{uuid.uuid4().hex[:8]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=role,
        status=status,
        permissions=permissions or {},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def equipe_4(db: AsyncSession) -> int:
    """Uma equipe NOVA no cadastro, a 104/4 "Equipe 4" (as três de hoje já vêm do `_wipe`), sem
    nenhuma leitura guardada: só quem lê o cadastro a conhece."""
    from app.services import equipes as _equipes

    await db.execute(text("INSERT INTO equipes (id, numero, nome) VALUES (104, 4, 'Equipe 4')"))
    await db.execute(text("SELECT setval('equipes_numero_seq', 4)"))
    await db.commit()
    _equipes._ultima = None
    return 104


@pytest.fixture
def make_user(db: AsyncSession):
    async def _f(**kwargs) -> User:
        return await _make_user(db, **kwargs)

    return _f


class CategoriaDeVenda(NamedTuple):
    """O que `categoria_de_venda` cria: grave `categoria_id` em
    verificar_margem.pricing_leaf_segment_id e `conta_id` em pricing_account_id (e `conta` em
    pricing_account_name, que é o que a tela Margem mostra na coluna Conta)."""

    centro_id: uuid.UUID
    categoria_id: uuid.UUID
    conta_id: uuid.UUID | None
    centro: str
    categoria: str
    conta: str | None


@pytest.fixture
def categoria_de_venda(db: AsyncSession):
    """Centro de custo (segmento raiz) + categoria de venda (filha dele) + conta da Tabela de
    Preços › Contas, para dar margem mínima a um item da Margem.

    M-506 (05/12/2026): item da Margem sem categoria de venda, sem conta (categoria marcada) ou
    com a Margem mínima da conta vazia não é liberado (routers/margens._MOTIVO_SEM_MINIMA_SQL).
    Teste que grava em verificar_margem e quer o item com mínima usa este ajudante. Tudo
    explícito: nada de gatilho nem DEFAULT escondido na tabela.

        cat = await categoria_de_venda(minima_pct="9.00")       # marcada, conta com 9,00
        cat = await categoria_de_venda(obedece=False, conta=None)  # desmarcada: mínima 0
        cat = await categoria_de_venda(minima_pct=None)          # conta sem Margem mínima
        cat = await categoria_de_venda(conta=None, minima_pct=None)  # marcada, sem conta

    `minima_pct` é a Margem mínima (%) da conta como a tela grava (25.00 = 25%); a mínima do item
    na Margem é ela ÷ 100. Obrigatório de propósito (None = vazia). O centro de mesmo nome é
    reaproveitado dentro do teste; categoria e conta são sempre novas. Sem `dono`, a conta fica
    com um usuário criado na hora. Limpeza: segments e pricing_accounts estão no _wipe."""
    from decimal import Decimal

    from app.models import PricingAccount, PricingPlatform, Segment

    raizes: dict[str, uuid.UUID] = {}
    donos: list[User] = []

    async def _f(
        *,
        minima_pct: Decimal | str | float | None,
        centro: str = "Celular",
        categoria: str = "robusto",
        obedece: bool = True,
        conta: str | None = "Conta Teste",
        listing_type: str | None = None,
        plataforma: PricingPlatform = PricingPlatform.SHOPEE,
        dono: User | None = None,
    ) -> CategoriaDeVenda:
        sufixo = uuid.uuid4().hex[:8]
        if centro not in raizes:
            raiz = Segment(name=centro, slug=f"centro-{sufixo}")
            db.add(raiz)
            await db.flush()
            raizes[centro] = raiz.id
        cat = Segment(
            name=categoria,
            slug=f"categoria-{sufixo}",
            parent_id=raizes[centro],
            obedece_margem_minima=obedece,
        )
        db.add(cat)
        await db.flush()
        conta_id = None
        if conta is not None:
            if dono is None:
                if not donos:
                    donos.append(await _make_user(db))
                dono = donos[0]
            pa = PricingAccount(
                user_id=dono.id,
                name=conta,
                platform=plataforma,
                listing_type=listing_type,
                segment_id=raizes[centro],
                margem_minima_pct=None if minima_pct is None else Decimal(str(minima_pct)),
            )
            db.add(pa)
            await db.flush()
            conta_id = pa.id
        await db.commit()
        return CategoriaDeVenda(
            centro_id=raizes[centro],
            categoria_id=cat.id,
            conta_id=conta_id,
            centro=centro,
            categoria=categoria,
            conta=conta,
        )

    return _f


async def _liberado() -> None:
    return None


def _override_as(user: User) -> None:
    async def _get_current():
        return user

    async def _require():
        return user

    app.dependency_overrides[get_current_user] = _get_current
    app.dependency_overrides[require_user] = _require
    app.dependency_overrides[require_active_user] = _require
    app.dependency_overrides[require_admin] = _require
    # Senha extra da tela Empresas (25/09/2026): os testes de empresa já
    # autenticam aqui; a trava tem testes próprios, que tiram este desvio.
    app.dependency_overrides[require_empresas_unlock] = _liberado
    # Idem para a Emissão de Serviço (30/09/2026): test_nfse_senha_extra.py
    # tira este desvio e testa a trava de verdade.
    app.dependency_overrides[require_nfse_unlock] = _liberado
    app.dependency_overrides[nfse_router.trava_pdf] = _liberado
    app.dependency_overrides[nfse_router.trava_xml] = _liberado


@pytest.fixture
def auth_as() -> Callable[[User | None], None]:
    def setter(user: User | None):
        if user is None:
            app.dependency_overrides.clear()
            return
        _override_as(user)
        if user.role != UserRole.ADMIN:
            app.dependency_overrides.pop(require_admin, None)

    yield setter
    app.dependency_overrides.clear()


@pytest.fixture
def tela_antiga_aberta(monkeypatch: pytest.MonkeyPatch) -> None:
    """11/12/2026: as três listas do Controle de Estoque (GET /api/estoque/pedidos, /produtos e
    /envios) respondem 409 "aperte F5" ao pessoal de estoque, que já trabalha na tela Pedidos
    (routers/estoque.da_tela_antiga). Os testes das regras dessas listas (a cerca de tag e de
    equipe, o vídeo, o Flex: as mesmas contas que a tela Pedidos usa) continuam a pedi-las como o
    operador; este fixture tira só o aviso. O aviso em si está em
    tests/test_pedidos_estoque_migracao.py."""
    from app.routers import estoque

    monkeypatch.setattr(estoque, "_ja_trabalha_na_tela_pedidos", lambda user: False)


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def robo_margem(db: AsyncSession):
    """Configura o Robô da Margem na Ouvidoria — desde 25/09 o modo dele é o
    botão do robô e a lista "Avisar" é quem recebe o Threema. Sem a fixture o
    robô não tem linha (= `ligado`, ninguém recebe). As tabelas da Ouvidoria
    não estão no cleanup do conftest: a fixture limpa o que semeou."""
    from app.models import OuvidoriaRobo
    from app.services import ouvidoria

    async def _config(
        *, lista: str | None = None, modo: str = "ligado", margem_alta: bool = False
    ) -> None:
        await ouvidoria.sincronizar_catalogo(db)
        robo = await db.get(OuvidoriaRobo, "vigia_margem")
        robo.threema_recipients = lista
        robo.modo = modo
        # 12/11/2026: o aviso de margem fora do normal virou caixinha (nasce desligada)
        robo.config = {**(robo.config or {}), "avisar_margem_alta": margem_alta}
        await db.commit()

    yield _config
    for tbl in ("ouvidoria_ocorrencias", "ouvidoria_rodadas", "ouvidoria_robos"):
        await db.execute(text(f"DELETE FROM {tbl}"))  # noqa: S608
    await db.commit()


@pytest.fixture(autouse=True)
def _flex_local_de_fabrica():
    """O local de saída do Flex (services/flex_local) fica num cache do
    processo: cada teste começa — e termina — sem ele (vale o de fábrica,
    São Bernardo do Campo / .sp, até o teste gravar outro no banco)."""
    from app.services import flex_config, flex_local

    flex_local.limpar_cache()
    flex_config.limpar_cache()  # os ajustes da tela (modo, Shopee, pedido no .sp)
    yield
    flex_local.limpar_cache()
    flex_config.limpar_cache()


@pytest.fixture(autouse=True)
def _flex_pelo_estoque_legado(request, monkeypatch):
    """M-1110 (18/12/2026): a chave FLEX_PELO_ESTOQUE nasce LIGADA (o Flex pelo Estoque, sem
    aprovação). Os testes do Flex de ANTES foram escritos com o Flex passando pela trava das regras
    novas (ESTOQUE_VENDA_PRIORIDADE_FLEX: a aprovação, products.stock e o Bling): para eles a chave
    fica desligada. O teste marcado `flex_pelo_estoque` (os da M-1110 a M-1114) vê a chave como
    ela nasce."""
    if request.node.get_closest_marker("flex_pelo_estoque"):
        return
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", False)


@pytest.fixture(autouse=True)
def _registro_threema_sem_disjuntor():
    """O registro dos envios do Threema pula a gravação por 60 s depois de
    uma falha (disjuntor do processo, `threema_registro`): um teste que
    derruba o banco do registro não pode calar o registro dos seguintes."""
    from app.services import threema_registro

    threema_registro.reiniciar_disjuntor()
    yield
    threema_registro.reiniciar_disjuntor()


@pytest.fixture(autouse=True)
def _estoque_da_importacao_sem_cache():
    """M-270 (02/12/2026): a leitura do Estoque que a Importação usa fica 60 s
    num cache do processo (`importacao_estoque`): cada teste começa — e
    termina — sem ela."""
    from app.services import importacao_estoque

    importacao_estoque.limpar_cache()
    yield
    importacao_estoque.limpar_cache()


@pytest.fixture(autouse=True)
def _garantia_da_equipe_sem_cache():
    """O prazo da garantia como a equipe diz (`agente.garantia_equipe`, 16/11/2026) fica num
    cache do processo, por hora: cada teste começa — e termina — sem ele."""
    from app.services.atendimento.agente import garantia_equipe

    garantia_equipe.limpar_cache()
    yield
    garantia_equipe.limpar_cache()


@pytest.fixture(autouse=True)
def _numero_da_caixa_sem_o_corte_do_duoke(monkeypatch):
    """O número da Caixa conta desde que o Duoke foi zerado inteiro
    (`pendente.ZERADO_NO_DUOKE_EM`, 14/10/2026 12:35): nos testes, que usam
    o relógio de agora, o corte fica no passado — vale só a janela de 7 dias
    (o teste do corte põe o dele)."""
    from datetime import UTC, datetime

    from app.services.atendimento import pendente

    monkeypatch.setattr(pendente, "ZERADO_NO_DUOKE_EM", datetime(2000, 1, 1, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _erp_sem_kits_m518(monkeypatch):
    """Revisão M-518 (06/12/2026): o "é kit?" do Compras pergunta também ao ERP
    (`produto_compras_vendas.tipos_do_erp`, rede interna). Nos testes não há ERP: ele
    responde sem nenhum kit (vale o cadastro daqui, como antes). O teste do kit que só
    existe no Produtos 2 põe a resposta dele; o da pergunta usa a função de verdade."""
    from app.services import produto_compras_vendas as pcv

    pcv.limpar_cache_leitura()

    async def _nenhum(timeout: float) -> list[dict]:
        return []

    monkeypatch.setattr(pcv, "tipos_do_erp", _nenhum)


@pytest.fixture(autouse=True)
def _copia_sem_excluidos_do_erp_m618(monkeypatch):
    """07/12/2026 (M-618): a trava do "E" (services/produto_excluido_copia) lê o cadastro do ERP
    (o CSV de produtos, rede interna) quando a sincronização ou a leitura diária ia tirar um "E".
    Nos testes não há ERP: o cadastro responde sem nenhum excluído (tudo como antes) e cada teste
    começa sem a leitura guardada. Os testes da M-618 põem o cadastro deles."""
    from app.services import produto_excluido_copia

    produto_excluido_copia.limpar_cache()

    async def _sem_excluidos() -> list:
        return []

    monkeypatch.setattr(produto_excluido_copia, "_cadastro", _sem_excluidos)
    yield
    produto_excluido_copia.limpar_cache()


@pytest.fixture(autouse=True)
def _nota_sem_comprador_do_erp_m1008(monkeypatch):
    """17/12/2026 (M-1008): a nota lê o comprador e o endereço que o DaVinci guarda (o ERP, rede
    interna, `nf_emissao_gerar._comprador_davinci`) para comparar com o Bling. Nos testes não há
    ERP: a leitura responde vazia e a nota sai como antes (test_nf_command, test_nf_auto_enfileirar,
    test_simulacao_lote_di e os outros que geram planilha). Os testes da M-1008 usam a de verdade."""
    from app.services import nf_emissao_gerar

    async def _vazio(numerolojas) -> dict:
        return {}

    monkeypatch.setattr(nf_emissao_gerar, "_comprador_davinci", _vazio)


@pytest.fixture(autouse=True)
def _sem_espera_pela_chegada(request, monkeypatch):
    """A espera de silêncio também conta pela CHEGADA ao banco (`ia.ESPERA_CHEGADA`,
    03/11/2026). Nos testes de antes a mensagem nasce agora (`created_at` do servidor) e
    o relógio da plataforma é que "já passou": para eles a espera pela chegada fica
    desligada. O teste marcado `espera_na_chegada` vê a regra de verdade."""
    if request.node.get_closest_marker("espera_na_chegada"):
        return
    from datetime import timedelta

    from app.services.atendimento import ia

    monkeypatch.setattr(ia, "ESPERA_CHEGADA", timedelta(0))


# ── As contas do atendimento por equipe (30/10/2026; M-962, 15/12/2026) ───────
# Desde `services/atendimento/escopo.py`, quem não é admin vê no atendimento e na
# Garantia só as contas das Equipes dele — sem equipe, nenhuma. Os testes de ANTES
# foram escritos quando o não-admin sem equipe via tudo: para eles, quem não é
# admin e não tem equipe continua vendo tudo. O teste marcado `lojas_por_pessoa`
# (e todo teste em que a pessoa TEM equipe) vê a regra de verdade.
def pytest_configure(config):
    config.addinivalue_line(
        "markers", "lojas_por_pessoa: a regra de verdade das contas da pessoa, sem o legado"
    )
    config.addinivalue_line(
        "markers", "espera_na_chegada: a espera de silêncio pela chegada ao banco (03/11/2026)"
    )
    config.addinivalue_line(
        "markers",
        "flex_pelo_estoque: a chave FLEX_PELO_ESTOQUE como ela nasce (ligada, M-1110)",
    )


@pytest.fixture(autouse=True)
def _lojas_por_pessoa_legado(request, monkeypatch):
    if request.node.get_closest_marker("lojas_por_pessoa"):
        return
    import sys

    from app.deps.team_scope import resolve_team_scope
    from app.services.atendimento import escopo

    real = escopo.escopo_do_atendimento

    async def legado(session, user):
        if user.role != UserRole.ADMIN and not user.sales_teams:
            return await resolve_team_scope(session, user)
        return await real(session, user)

    for nome, mod in list(sys.modules.items()):
        if nome.startswith("app.") and getattr(mod, "escopo_do_atendimento", None) is real:
            monkeypatch.setattr(mod, "escopo_do_atendimento", legado)


@pytest.fixture(autouse=True)
def _custo_do_estoque_fora(monkeypatch):
    """11/12/2026: o custo carimbado no pedido segue o Custo do Estoque › Produtos
    (`services/custo_do_estoque`), lido do serviço erp pela rede. Nos testes não há rede: o
    cadastro "não foi lido" e o custo fica o do Bling, como antes. O teste que quer a regra põe o
    cadastro dele em `custo_do_estoque._ler_cadastro`."""
    from app.services import custo_do_estoque

    async def _nao_lido():
        return None

    monkeypatch.setattr(custo_do_estoque, "_ler_cadastro", _nao_lido)
    custo_do_estoque.limpar_cache()
    yield
    custo_do_estoque.limpar_cache()


@pytest.fixture(autouse=True)
def _estoque_da_valuation_fora(monkeypatch):
    """M-1062/M-1065 (17/12/2026): o estoque que sobrou da Valuation (Dashboard e o % vendido do
    Resumo) é o do Estoque do DaVinci, lido do serviço erp pela rede
    (`services/valuation_estoque_erp.valores_do_estoque`). Nos testes não há rede: o ERP "não
    respondeu" (None, a tela mostra "—") na hora, sem esperar o tempo da rede. O teste que quer o
    estoque põe o dele (no serviço ou em `valuation_dashboard.valores_do_estoque`)."""
    from app.services import valuation_dashboard, valuation_estoque_erp

    async def _fora(_ate):
        return None

    monkeypatch.setattr(valuation_estoque_erp, "valores_do_estoque", _fora)
    monkeypatch.setattr(valuation_dashboard, "valores_do_estoque", _fora)
