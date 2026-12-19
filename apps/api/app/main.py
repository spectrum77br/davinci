from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.db import engine
from app.historico import banco as historico_banco
from app.historico.middleware import HistoricoMiddleware
from app.redis_client import redis
from app.routers import adspower_agent as adspower_agent_router
from app.routers import alerts as alerts_router
from app.routers import app_uranyx as app_uranyx_router
from app.routers import aprovar_margem as aprovar_margem_router
from app.routers import atendimento as atendimento_router
from app.routers import atendimento_abas as atendimento_abas_router
from app.routers import atendimento_automacoes as atendimento_automacoes_router
from app.routers import atendimento_avaliacoes as atendimento_avaliacoes_router
from app.routers import atendimento_banco as atendimento_banco_router
from app.routers import atendimento_metricas_equipe as atendimento_metricas_equipe_router
from app.routers import atendimento_brinde as atendimento_brinde_router
from app.routers import atendimento_carrinhos as atendimento_carrinhos_router
from app.routers import atendimento_email as atendimento_email_router
from app.routers import atendimento_email_lixeira as atendimento_email_lixeira_router
from app.routers import atendimento_email_selecao as atendimento_email_selecao_router
from app.routers import atendimento_lida as atendimento_lida_router
from app.routers import atendimento_painel as atendimento_painel_router
from app.routers import atendimento_reclamacoes as atendimento_reclamacoes_router
from app.routers import atendimento_redes as atendimento_redes_router
from app.routers import atendimento_reembolso as atendimento_reembolso_router
from app.routers import atendimento_robo as atendimento_robo_router
from app.routers import atendimento_troca as atendimento_troca_router
from app.routers import atendimento_zap as atendimento_zap_router
from app.routers import audit as audit_router
from app.routers import auth as auth_router
from app.routers import automacoes as automacoes_router
from app.routers import bancos as bancos_router
from app.routers import cadastros as cadastros_router
from app.routers import celulares as celulares_router
from app.routers import celulares_sp as celulares_sp_router
from app.routers import chamados as chamados_router
from app.routers import chamados_emails as chamados_emails_router
from app.routers import chamados_gerente as chamados_gerente_router
from app.routers import chamados_ia as chamados_ia_router
from app.routers import claude_conector as claude_conector_router
from app.routers import comissao as comissao_router
from app.routers import companies as companies_router
from app.routers import company_certificates as company_certificates_router
from app.routers import company_proxy as company_proxy_router
from app.routers import contas_financeiras_cadastros as contas_financeiras_cadastros_router
from app.routers import dashboard as dashboard_router
from app.routers import dev as dev_router
from app.routers import devolucoes_painel as devolucoes_painel_router
from app.routers import devolutions as devolutions_router
from app.routers import erp_gate as erp_gate_router
from app.routers import discrepancies as discrepancies_router
from app.routers import email_padroes as email_padroes_router
from app.routers import estoque as estoque_router
from app.routers import estoque_consulta as estoque_consulta_router
from app.routers import pedidos_operacao as pedidos_operacao_router
from app.routers import estoque_entradas as estoque_entradas_router
from app.routers import estoque_anuncios as estoque_anuncios_router
from app.routers import anuncios_lixeira as anuncios_lixeira_router
from app.routers import estoque_movimentacao as estoque_movimentacao_router
from app.routers import estoque_saidas as estoque_saidas_router
from app.routers import estoque_transferencias as estoque_transferencias_router
from app.routers import faturamento as faturamento_router
from app.routers import conciliacao as conciliacao_router
from app.routers import financeiro_agente_modelos as financeiro_agente_modelos_router
from app.routers import financeiro_categorias as financeiro_categorias_router
from app.routers import financeiro_categoria_cadastros as financeiro_categoria_cadastros_router
from app.routers import financeiro_agentes as financeiro_agentes_router
from app.routers import financeiro_parceiros as financeiro_parceiros_router
from app.routers import financeiro_contas as financeiro_contas_router
from app.routers import financeiro_regras as financeiro_regras_router
from app.routers import financeiro_juncoes as financeiro_juncoes_router
from app.routers import historico as historico_router
from app.routers import financeiro as financeiro_router
from app.routers import flex as flex_router
from app.routers import flex_conferencia as flex_conferencia_router
from app.routers import gerente_agente as gerente_agente_router
from app.routers import gerentes_openbot as gerentes_openbot_router
from app.routers import imagens as imagens_router
from app.routers import importacao as importacao_router
from app.routers import informar as informar_router
from app.routers import integrations as integrations_router
from app.routers import ip_celular as ip_celular_router
from app.routers import jobs as jobs_router
from app.routers import listings as listings_router
from app.routers import logistica as logistica_router
from app.routers import logistica_track as logistica_track_router
from app.routers import mail as mail_router
from app.routers import mail_admin as mail_admin_router
from app.routers import mail_agent_v2 as mail_agent_v2_router
from app.routers import mail_atendimento as mail_atendimento_router
from app.routers import mail_caixa as mail_caixa_router
from app.routers import marca_emails as marca_emails_router
from app.routers import marcas as marcas_router
from app.routers import nfse as nfse_router
from app.routers import nfse_compras as nfse_compras_router
from app.routers import nfse_webhook as nfse_webhook_router
from app.routers import margem_audit as margem_audit_router
from app.routers import margens as margens_router
from app.routers import marketing_insumos as marketing_insumos_router
from app.routers import metrics as metrics_router
from app.routers import midias_dimensoes as midias_dimensoes_router
from app.routers import nf as nf_router
from app.routers import nf_upload as nf_upload_router
from app.routers import notas_fiscais as notas_fiscais_router
from app.routers import oauth as oauth_router
from app.routers import prioridade_conferencia as prioridade_conferencia_router
from app.routers import produto_cadastros as produto_cadastros_router
from app.routers import produto_midias as produto_midias_router
from app.routers import produto_regras as produto_regras_router
from app.routers import origens_fiscais as origens_fiscais_router  # M-532
from app.routers import acesso_grupos as acesso_grupos_router  # Cadastros › Usuários grupos
from app.routers import centros_custo as centros_custo_router
from app.routers import plataformas as plataformas_router
from app.routers import pedido_alteracoes as pedido_alteracoes_router
from app.routers import pedido_frete as pedido_frete_router
from app.routers import pedido_logistica as pedido_logistica_router
from app.routers import melhor_envio_envios as melhor_envio_envios_router
from app.routers import pedido_expedicao as pedido_expedicao_router
from app.routers import pedido_cortes as pedido_cortes_router
from app.routers import pedido_reembolso as pedido_reembolso_router
from app.routers import pedido_reembolsos as pedido_reembolsos_router
from app.routers import manutencao_financeiro as manutencao_financeiro_router
from app.routers import pedido_manutencao as pedido_manutencao_router
from app.routers import pedidos_consulta as pedidos_consulta_router
from app.routers import pedido_situacoes as pedido_situacoes_router
from app.routers import pedido_devolucao as pedido_devolucao_router
from app.routers import pedido_devolucoes as pedido_devolucoes_router
from app.routers import pedido_transicoes as pedido_transicoes_router
from app.routers import reembolso_tipos as reembolso_tipos_router
from app.routers import pedido_servicos as pedido_servicos_router
from app.routers import equipes as equipes_router
from app.routers import anuncios as anuncios_router
from app.routers import produtos_trocar_tag as produtos_trocar_tag_router
from app.routers import produtos_copiar as produtos_copiar_router
from app.routers import produtos_incluir as produtos_incluir_router
from app.routers import ouvidoria as ouvidoria_router
from app.routers import denuncia as denuncia_router
from app.routers import juridico as juridico_router
from app.routers import pricing as pricing_router
from app.routers import pricing_ads as pricing_ads_router
from app.routers import pricing_conferencia as pricing_conferencia_router
from app.routers import pricing_mega as pricing_mega_router
from app.routers import pricing_tarefas as pricing_tarefas_router
from app.routers import products as products_router
from app.routers import redes_sociais as redes_sociais_router
from app.routers import redes_sociais_cadastro as redes_sociais_cadastro_router
from app.routers import publico_imagens as publico_imagens_router  # M-855
from app.routers import reprovar_margem as reprovar_margem_router
from app.routers import segments as segments_router
from app.routers import settings as settings_router
from app.routers import sistema_mudancas as sistema_mudancas_router
from app.routers import sites_custos as sites_custos_router
from app.routers import sites_estoque as sites_estoque_router
from app.routers import sites_midia as sites_midia_router
from app.routers import sites_validar_nf as sites_validar_nf_router
from app.routers import stores as stores_router
from app.routers import sync as sync_router
from app.routers import tarefas as tarefas_router
from app.routers import threema_envios as threema_envios_router
from app.routers import imobilizado as imobilizado_router
from app.routers import garantias as garantias_router
from app.routers import users as users_router
from app.routers import vinculos as vinculos_router
from app.routers import webhooks as webhooks_router
from app.routers import whatsapp_webhook as whatsapp_webhook_router
from app.services.bootstrap import promote_owner_if_needed
from app.services.sentry import init_sentry
from app.worker_pool import close_arq_pool

logger = structlog.get_logger()
settings = get_settings()
init_sentry(component="api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "startup",
        env=settings.env,
        # M-620: o valor da chave da M-584 que a API leu (o mesmo dos workers).
        vendas_linhas_sem_produto_modelo=settings.vendas_linhas_sem_produto_modelo,
        # 07/12/2026 (M-618): a chave do "E" na cópia do produto excluído no cadastro do ERP.
        copia_marca_excluido_do_erp=settings.copia_marca_excluido_do_erp,
    )
    try:
        await promote_owner_if_needed()
    except Exception as e:
        logger.warning("bootstrap_owner_failed", err=str(e))
    # Celulares (09/12/2026): o authorized_keys do túnel nasce/volta a bater
    # com o banco a cada subida (volume recriado, publicação nova).
    try:
        from app.celulares import chaves as celulares_chaves

        if celulares_chaves.pasta_configurada() is not None:
            from app.db import SessionLocal

            async with SessionLocal() as s:
                await celulares_chaves.sincronizar(s)
    except Exception as e:  # noqa: BLE001 - nunca impede a api de subir
        logger.warning("celulares_chaves_boot_falhou", err=type(e).__name__)
    # Celulares (10/12/2026): a vigia do "stop" que não chegou ao celular volta a
    # rodar (sem marca, desliga sozinha) e, vencidas as travas de antes, uma
    # varredura marca a tela que ficou ligada sem sessão (a api reiniciou no
    # meio dela): routers/celulares.py `ligar_no_boot`. Sem esperar o Redis.
    try:
        celulares_router.ligar_no_boot()
    except Exception as e:  # noqa: BLE001 - nunca impede a api de subir
        logger.warning("celulares_pendentes_boot_falhou", err=type(e).__name__)
    yield
    await close_arq_pool()
    await engine.dispose()
    await redis.aclose()
    logger.info("shutdown")


_OPENAPI_TAGS = [
    {"name": "auth", "description": "Email-OTP login + JWT session."},
    {"name": "users", "description": "User accounts, RBAC, admin operations."},
    {"name": "companies", "description": "Tenant companies (razão social / CNPJ)."},
    {"name": "stores", "description": "Marketplaces lojas attached to a company."},
    {"name": "cadastros", "description": "Cadastros (telefone / e-mail / domínio)."},
    {"name": "integrations", "description": "Marketplace integrations + OAuth credentials."},
    {"name": "oauth", "description": "OAuth callback handlers."},
    {"name": "products", "description": "Local catalog (products + product_links)."},
    {"name": "sync", "description": "Triggered syncs and sync_logs."},
    {"name": "jobs", "description": "Background job status and enqueue."},
    {"name": "webhooks", "description": "Inbound marketplace webhooks (Bling first)."},
    {"name": "alerts", "description": "User alerts feed."},
    {"name": "listings", "description": "Cached marketplace listings."},
    {"name": "pricing", "description": "Catálogo, regras, push de preços, auditorias."},
    {"name": "segments", "description": "Taxonomia hierárquica (Celular/Mala/..., subtipos)."},
    {"name": "audit", "description": "Audit by spreadsheet — runs, items, fixes."},
    {"name": "discrepancies", "description": "Cross-platform stock divergences."},
    {"name": "dashboard", "description": "Onboarding + KPIs do dashboard."},
    {"name": "settings", "description": "User preferences (daily sync, notificações, etc)."},
    {"name": "metrics", "description": "Observability — counts, latency, error codes."},
    {
        "name": "tarefas",
        "description": "Tarefas atribuídas a usuários (admin gerencia, usuário vê as suas).",
    },
    {
        "name": "faturas",
        "description": "Assinaturas/planos recorrentes (admin) — aviso de vencimento.",
    },
    {
        "name": "automacoes",
        "description": "Catálogo manual das rotinas/crons do sistema (aba Integrações).",
    },
    {"name": "chamados", "description": "Chamados abertos nas plataformas (Margem/Logística/Devolução) — histórico, réplica manual/automática, status Bling."},
    {"name": "devolutions", "description": "Devoluções por pedido — controle manual de retorno de produto."},
    {
        "name": "atendimento",
        "description": "Caixa única de conversas (Shopee, ML, TikTok, Amazon; Instagram só "
        "leitura) com o rascunho da IA, a etiqueta (status atual), as reclamações da "
        "plataforma e o painel do pedido.",
    },
    {
        "name": "app-uranyx",
        "description": "Painel do app dos clientes da Uranyx: repasse para a API do app "
        "(catálogo, manuais, receitas, apps, contas, reclamações e fila do SAC).",
    },
    {"name": "financeiro", "description": "Consórcio, suprimentos (certificações) e simulação de cotações de importação."},
    {"name": "importacao", "description": "Controle de pedidos de importação de malas — SKUs, lotes, resumo financeiro."},
    {"name": "notas_fiscais", "description": "NF-e — upload de XML → ML e consulta/export (XML/XLSX) das contas bling_notas."},
    {"name": "conciliacao", "description": "Conciliação pedido × financeiro das lojas (14/10/2026: só a sondagem só-leitura do ML/Mercado Pago)."},
]

app = FastAPI(
    title="DaVinci API",
    version="0.1.0",
    description=(
        "REST backend for the DaVinci stock-sync platform. Routes are grouped by "
        "domain via OpenAPI tags. Authentication is cookie-based JWT issued by "
        "the email-OTP flow under `/api/auth`."
    ),
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    openapi_tags=_OPENAPI_TAGS,
    contact={"name": "DaVinci", "url": "https://app.hadken.com"},
)

# In prod, web and api share the same origin (Caddy path-routes /api/*
# to api:8000 on every host the page is served from), so CORS is largely
# a no-op. Allowlist is kept explicit anyway as defense-in-depth: SSR
# can occasionally emit a cross-origin fetch, and the operator portal
# at gestaoestoque.com is a second valid front-end host.
_DEV_ORIGINS = [
    "http://localhost:3000", "http://127.0.0.1:3000",
    "http://localhost:3001", "http://127.0.0.1:3001",
]
_PROD_ORIGINS = [
    settings.app_url,
    "https://gestaoestoque.com",
    "https://www.gestaoestoque.com",
]
# Histórico (Sistema › Histórico): quem mudou o quê. Ver app/historico/.
historico_banco.ligar()
app.add_middleware(HistoricoMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_PROD_ORIGINS if settings.is_prod else _DEV_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(users_router.router)
app.include_router(companies_router.router)
app.include_router(company_certificates_router.router)
app.include_router(company_proxy_router.router)
# Cadastros › Banco (M-439): o banco de cada empresa (só admin) e a lista de escolha.
app.include_router(bancos_router.router)
# Usar este IP no celular (16/11/2026): rotas do admin + página pública do iPhone.
app.include_router(ip_celular_router.router)
app.include_router(ip_celular_router.router_publico)
ip_celular_router.mascarar_codigo_no_access_log()  # código de uso único fora do access log
# Celulares de prontidão (09/12/2026): a tela do celular da empresa (noVNC + túnel SSH).
app.include_router(celulares_router.router)
app.include_router(celulares_router.router_tela)
celulares_router.mascarar_ticket_no_log()  # ticket de uso único fora dos logs do uvicorn
# Ponte de São Paulo (10/12/2026): as rotas de máquina da SP (Bearer, fora do openapi;
# 404 sem CELULARES_SP_TOKEN). A regra da tela continua aqui; lá passam só os bytes.
app.include_router(celulares_sp_router.router_sp)
app.include_router(adspower_agent_router.router)
app.include_router(stores_router.router)
app.include_router(cadastros_router.router)
app.include_router(imagens_router.router)
app.include_router(integrations_router.router)
app.include_router(oauth_router.router)
app.include_router(products_router.router)
# Vínculo manual por variação (M-158, 29/11/2026): Produtos › editar, com a cerca da equipe.
app.include_router(vinculos_router.router)
# Atualizar por conta (M-160, 29/11/2026): Produtos 2 › Anúncios; uma leitura por conta.
app.include_router(anuncios_router.router)
# Produtos 2 › Configuração › "Tag" (M-46): troca o código no Bling (só admin).
app.include_router(produtos_trocar_tag_router.router)
# Produtos 2 › Incluir › Copiar produto (M-230): cria a cópia com outra tag (só admin).
app.include_router(produtos_copiar_router.router)
app.include_router(produtos_incluir_router.router)
# Estoque só leitura para os sites Charlots/Uranyx (30/09/2026). Fecha
# sozinha se SITES_ESTOQUE_TOKENS estiver vazio; fora do openapi.
app.include_router(sites_estoque_router.router)
# Custo "Kit 1" da Tabela de Preços para o preço de atacado dos mesmos sites
# (02/10/2026): mesmo Bearer do estoque, recorte pela pasta de fotos; fora do openapi.
app.include_router(sites_custos_router.router)
# Fotos e vídeos com marca d'água para os mesmos sites (01/10/2026): mesmo
# Bearer do estoque; os bytes saem por link cifrado no PATH, fora do access log.
app.include_router(sites_midia_router.router)
sites_midia_router.mascarar_link_no_access_log()
# O SAC dos mesmos sites confere a NF (27/10/2026): mesmo Bearer do estoque,
# a marca vem do token; responde só {"encontrada": bool}. Fora do openapi.
app.include_router(sites_validar_nf_router.router)
app.include_router(jobs_router.router)
app.include_router(sync_router.router)
app.include_router(webhooks_router.router)
app.include_router(nfse_webhook_router.router)  # POST /api/webhooks/nfeio
# Zap (WhatsApp Cloud API, RF10 — docs/zap/desenho.md §5.1): GET/POST
# /api/webhooks/meta/whatsapp/{app_id}. Só grava o evento cru; o worker processa.
app.include_router(whatsapp_webhook_router.router)
app.include_router(settings_router.router)
app.include_router(alerts_router.router)
app.include_router(claude_conector_router.router)
app.include_router(sistema_mudancas_router.router)
app.include_router(sistema_mudancas_router.robo_router)
claude_conector_router.mascarar_token_no_access_log()  # token do conector fora do access log
# Porta de leitura dos gerentes do OpenBot (Eduardo, 14/12/2026): o agente só faz GET, com a senha
# própria (X-Gerente-Token); o cadastro das senhas é do administrador.
app.include_router(gerente_agente_router.router)
app.include_router(gerentes_openbot_router.router)
app.include_router(listings_router.router)
app.include_router(pricing_router.router)
app.include_router(pricing_conferencia_router.router)  # Conferência de preços (só admin)
app.include_router(pricing_ads_router.router)  # Ads da aba Contas (M-12)
app.include_router(pricing_mega_router.router)
app.include_router(pricing_tarefas_router.router)  # Tarefas e Resumo (M-218/M-221)
app.include_router(segments_router.router)
app.include_router(marcas_router.router)
app.include_router(nfse_router.router_desbloqueio)  # POST /api/nfse/unlock (sem a trava)
app.include_router(nfse_router.router_arquivos)  # PDF/XML: a chave OU o link de 60 s
app.include_router(nfse_router.router)
app.include_router(nfse_compras_router.router)  # Contabilidade › Compra (mesma trava)
# 04/11/2026: robô da compra (/api/nf-cadastro/agent/compras/*), FORA da senha extra
app.include_router(nfse_compras_router.agent_router)
app.include_router(redes_sociais_router.router)
app.include_router(redes_sociais_cadastro_router.router)  # M-720: prefixo próprio
app.include_router(publico_imagens_router.router)  # M-855: só a imagem, sem login
# M-788: Cadastros › Marketing › Tipos e Insumos (prefixos próprios, fora de /api/marketing).
app.include_router(marketing_insumos_router.router_tipos)
app.include_router(marketing_insumos_router.router_insumos)
app.include_router(email_padroes_router.router)
app.include_router(marca_emails_router.router)
app.include_router(audit_router.router)
app.include_router(discrepancies_router.router)
app.include_router(dashboard_router.router)
app.include_router(metrics_router.router)
app.include_router(margens_router.router)
app.include_router(aprovar_margem_router.router)
# Reprovar pelo celular (02/12/2026): o par do link de aprovar no aviso da Margem.
app.include_router(reprovar_margem_router.router)
app.include_router(margem_audit_router.router)
app.include_router(tarefas_router.router)
app.include_router(imobilizado_router.router)
# Cadastros › Produtos (M-29, 24/11/2026): categorias e tags de envio.
app.include_router(produto_cadastros_router.router)
# M-364: a conferência das regras de prioridade; antes das rotas de /api/produto-regras/{sku}.
app.include_router(prioridade_conferencia_router.router)
# Produtos 2 (M-74, 26/11/2026): Margem mín, Condição especial e DUIMP padrão por produto.
app.include_router(produto_regras_router.router)
app.include_router(origens_fiscais_router.router)  # M-532: Cadastros › Origem fiscal
# 08/12/2026: Cadastros › Usuários grupos (as permissões por grupo).
app.include_router(acesso_grupos_router.router)
app.include_router(produto_midias_router.router)
# M-453: a pasta "dimensões" do MEGA.
app.include_router(midias_dimensoes_router.router)
# M-76: Cadastros › Centro de custo (a aba logo depois de Produtos).
app.include_router(centros_custo_router.router)
app.include_router(plataformas_router.router)
# M-172…M-180 (29/11/2026, migration 0532): Cadastros › Pedidos transições e o que o Pedidos 2 lê e
# faz no DaVinci pelo número do pedido (situações, frete, alterações). Um arquivo por frente.
app.include_router(pedido_transicoes_router.router)
app.include_router(reembolso_tipos_router.router)
# M-832 (13/12/2026, migration 0633): Cadastros › Pedidos › Serviços.
app.include_router(pedido_servicos_router.router)
# M-918 (15/12/2026, migration 0658): Cadastros › Venda › Equipe.
app.include_router(equipes_router.router)
# M-955 (15/12/2026, migration 0664): Vendas › Faturamento › Comissão.
app.include_router(comissao_router.router)
app.include_router(pedido_situacoes_router.router)
app.include_router(pedido_devolucao_router.router)
app.include_router(pedido_alteracoes_router.router)
# 01/12/2026: o status na plataforma, o envio e a localização no Pedidos 2 (lê a Logística).
app.include_router(pedido_logistica_router.router)
# 13/12/2026: Pedidos › Envios Melhor Envio (a etiqueta do envio próprio pela API do Melhor Envio).
app.include_router(melhor_envio_envios_router.router)
# 08/12/2026: etiqueta, impressão, horário de corte e vídeos no Pedidos 2 (lê o Controle de Estoque
# e a Devolução).
app.include_router(pedido_expedicao_router.router)
# M-816 (12/12/2026): o Corte por dia dos pedidos a enviar (a base do filtro Corte da barra).
app.include_router(pedido_cortes_router.router)
# M-696 (10/12/2026): a coluna Reembolso no Pedidos (o valor do conserto, lido da Devolução).
app.include_router(pedido_reembolso_router.router)
app.include_router(pedido_reembolsos_router.router)
# M-694 (10/12/2026): a subaba Manutenção do Pedidos (a lista e o Técnico, Serviço e Valor
# do lançamento).
app.include_router(pedido_manutencao_router.router)
# M-865 (14/12/2026): o botão Financeiro da Manutenção (uma conta a pagar com as peças marcadas).
app.include_router(manutencao_financeiro_router.router)
# M-867 (14/12/2026): a subaba Devolução do Pedidos (a lista das peças e o Financeiro por pedido).
app.include_router(pedido_devolucoes_router.router)
app.include_router(pedidos_consulta_router.router)
app.include_router(pedido_frete_router.router)
app.include_router(garantias_router.router)
# Garantias: nada de query de /api/garantias no access log (nome/CPF ficam no corpo).
garantias_router.mascarar_query_no_access_log()
app.include_router(financeiro_agentes_router.router)
# M-1099 (18/12/2026): Cadastros › Financeiro › Parceiro (as rotas /agentes/{papel} ficam).
app.include_router(financeiro_parceiros_router.router)
# M-971: Cadastros › Financeiro › Cliente modelo e Fornecedor modelo (prefixo próprio).
app.include_router(financeiro_agente_modelos_router.router)
# M-1100 (18/12/2026): Cadastros › Financeiro › Parceiro modelo (as /agente-modelos/{papel} ficam).
app.include_router(financeiro_agente_modelos_router.router_parceiro)
# M-1093 (Financeiro fase 2, 17/12/2026): Cadastros › Financeiro › Categoria.
app.include_router(financeiro_categorias_router.router)
# M-1118 (19/12/2026): Cadastros › Financeiro › Conta financeira › Banco e Categoria.
app.include_router(contas_financeiras_cadastros_router.router_categorias)
app.include_router(contas_financeiras_cadastros_router.router_bancos)
# M-1115 (19/12/2026): o Grupo e o Tipo da categoria financeira, cadastros próprios.
app.include_router(financeiro_categoria_cadastros_router.grupos)
app.include_router(financeiro_categoria_cadastros_router.tipos)
app.include_router(financeiro_contas_router.router)
# M-1105 (18/12/2026): Cadastros › Financeiro › Regra de lançamento (as 7 junções).
app.include_router(financeiro_juncoes_router.router)
app.include_router(financeiro_regras_router.router)
app.include_router(automacoes_router.router)
app.include_router(logistica_router.router)
# M-368: a conferência da tag por conta do Flex; antes das rotas de /api/flex.
app.include_router(flex_conferencia_router.router)
# Flex por anúncio (projeto Flex, etapa 3): a aba Flex › Anúncios da Logística.
app.include_router(flex_router.router)
app.include_router(logistica_track_router.router)
app.include_router(informar_router.router)
# Cadastros › Envios Threema (tarefa 16): /api/threema (tela, atalho e robôs do Mac).
app.include_router(threema_envios_router.router)
# Rotas do robô (/api/chamados/agent/*) ANTES das rotas /{chamado_id} da aba.
app.include_router(chamados_router.agent_router)
# 15/12/2026: o gerente de chamados procura problema e cria o chamado (/agent/achados, /agent/novo)
app.include_router(chamados_gerente_router.router)
# 24/09: aba IA de Chamado (/api/chamados/ia) — também antes de /{chamado_id}
app.include_router(chamados_ia_router.router)
# 21/10/2026: os e-mails ligados ao chamado (/api/chamados/emails/*, /{id}/emails)
# — rotas NOVAS, só de leitura no chamado (services/mail_atendimento/posvenda).
app.include_router(chamados_emails_router.router)
app.include_router(chamados_router.router)
app.include_router(devolutions_router.router)
app.include_router(devolucoes_painel_router.router)
# Pós-venda › Atendimento (25/09/2026): caixa única das lojas + rascunho da IA.
app.include_router(atendimento_router.router)
app.include_router(mail_router.router)
app.include_router(mail_admin_router.router)
# 08/10/2026: a configuração NOSSA de cada caixa da Central (privada × empresa,
# ponte para o /atendimento, remetente estrito, modo de envio e tetos).
app.include_router(mail_atendimento_router.router)
# 09/10/2026: a aba E-mail › Caixas como no Tuta — as pastas (com a quantidade)
# e a LOJA de cada e-mail (o selo), pelo índice leve da caixa. Mesma trava da
# caixa dele (dono ou admin; quem não pode recebe 404).
app.include_router(mail_caixa_router.router)
# 08/10/2026: o contrato v2 do agente do Mac (o NOSSO conector do Tuta): ids e
# pastas do Tuta, aliases da conta, contagem e movido/apagado. O v1 não muda.
app.include_router(mail_agent_v2_router.router)
# 08/10/2026: o e-mail das lojas DENTRO do /atendimento (a ponte da Central):
# os cartões da conversa, as filas sem loja/sem vínculo, a prévia da resposta,
# os chamados dos sites (RF6), as pastas e a saúde. Mesma trava da caixa.
app.include_router(atendimento_email_router.router)
app.include_router(atendimento_email_lixeira_router.router)
app.include_router(atendimento_email_selecao_router.router)
# Comunicador (01/10/2026): o painel do pedido (estoque, margem, Observações
# do Bling, links, AdsPower), a nota interna e a foto; e o cartão das
# reclamações/devoluções da plataforma (só leitura). Mesmo prefixo e a mesma
# trava (`_so_admin`) da caixa.
app.include_router(atendimento_painel_router.router)
app.include_router(atendimento_reclamacoes_router.router)
# Item 4, fase 4b (05/10/2026): a lista Ag. cancelamento (pedidos em 83955,
# com ou sem conversa) com as sugestões de troca. Só leitura, sem Bling.
app.include_router(atendimento_troca_router.router)
# 05/11/2026: o brinde do pedido não pago (o botão e a lista "Brindes a adicionar").
app.include_router(atendimento_brinde_router.router)
# 17/11/2026 (Novos procedimentos 3/6): o reembolso ao cliente pela aba Pedido da conversa.
app.include_router(atendimento_reembolso_router.router)
# Avaliações de venda (02/10/2026): a aba ★ Avaliação (Shopee e ML), o
# "responder em público" (atrás do envio) e o "marcar como tratada".
app.include_router(atendimento_avaliacoes_router.router)
# Carrinho abandonado dos sites (RF9) e comentários/menções das redes (RF7),
# 02/10/2026: os cartões e as ações (as das redes atrás do envio).
app.include_router(atendimento_carrinhos_router.router)
app.include_router(atendimento_redes_router.router)
# As ABAS da conversa aberta (RF2, 02/10/2026): Pré-venda · Pós-venda ·
# Reclamação · Mediador · E-mail · Zap · Avaliação do mesmo comprador e
# pedido, na mesma loja (só leitura; a caixa responde pela conversa de origem).
app.include_router(atendimento_abas_router.router)
# Marcar como LIDA ao abrir (14/10/2026, Eduardo: "ao passar também tem que
# marcar como visto, igual lá no Duoke"): só a pessoa que mexe, só nas lojas
# em que o DaVinci responde (services/atendimento/lida.py).
app.include_router(atendimento_lida_router.router)
# 13/11/2026: a aba "Banco de respostas" (só admin) — a revisão diária do que a IA mandou
# sozinha (👍/👎 e a correção, que entra no banco) e a busca no banco. Mesma trava da caixa.
app.include_router(atendimento_banco_router.router)
# 13/11/2026: as métricas por equipe e a análise do dia (aba Métricas, só admin).
app.include_router(atendimento_metricas_equipe_router.router)
# Mensagens automáticas (05/10/2026): a aba "Automáticas" — as regras por
# loja (modo seco até a troca), o registro sem texto e a conta com o Duoke.
app.include_router(atendimento_automacoes_router.router)
# Zap (WhatsApp Cloud API, 27/10/2026 — docs/zap/desenho.md §8.5): as rotas
# internas `/api/atendimento/zap/*`. Onda 3: só a mídia (a nossa cópia, só
# admin, `nosniff` + CSP sandbox); o cadastro e a saúde vêm na Onda 4.
app.include_router(atendimento_zap_router.router)
# Onda 4 (27/10/2026): a tela "Números do WhatsApp" (só admin; 404 para os outros).
app.include_router(atendimento_zap_router.router_numeros)
# Temu/AliExpress (30/09/2026): o robô do Mac mini manda o que a página do
# Seller Center recebe (token próprio; vazio = desligado).
app.include_router(atendimento_robo_router.router)
# App Uranyx (06/10/2026): o painel do app dos clientes da Uranyx, repassado
# para a API do app com o token da equipe (só thorfinn e heisenberg).
app.include_router(app_uranyx_router.router)
app.include_router(estoque_router.router)
app.include_router(pedidos_operacao_router.router)
app.include_router(estoque_transferencias_router.router)
# Produtos 2 › estoque do produto › "Incluir" (M-43): entrada avulsa no Bling (só admin).
app.include_router(estoque_entradas_router.router)
# Estoque › painel de estoque › "Saída" (M-252): saída manual, até o disponível (só admin).
app.include_router(estoque_saidas_router.router)
# M-299: GET /api/estoque/disponivel — o disponível ao vivo para a janela da Saída (só admin).
app.include_router(estoque_saidas_router.disponivel_router)
# Estoque › aba Movimentação (M-253): entrada, saída, saldo e conferido por produto e período.
app.include_router(estoque_movimentacao_router.router)
# M-633: Estoque › aba Conferência: os pedidos conferidos por dia em cada armazém (só leitura).
app.include_router(estoque_movimentacao_router.conferencia_router)
app.include_router(estoque_anuncios_router.router)
# M-813: a lixeira dos anúncios (excluir só do DaVinci e restaurar), Estoque › Anúncios do ERP.
app.include_router(anuncios_lixeira_router.router)
# 05/12/2026: Estoque › aba Produtos só para consultar (permissão estoque_produtos, sem custo).
app.include_router(estoque_consulta_router.router)
app.include_router(faturamento_router.router)
app.include_router(financeiro_router.router)
app.include_router(importacao_router.router)
app.include_router(nf_router.router)
app.include_router(nf_upload_router.router)
app.include_router(notas_fiscais_router.router)
# Conciliação (14/10/2026): passo 1, sondagem só-leitura das fontes do ML/MP.
app.include_router(conciliacao_router.router)
# Ouvidoria › Robôs (21/09/2026): catálogo dos robôs + ocorrências.
app.include_router(ouvidoria_router.router)
# Denúncia (30/09/2026): cópia do sistema de Fiscalização que o Mac mini da
# Makisa manda (sync) + as três telas. O sync vem antes: rota fixa `/sync/…`.
app.include_router(denuncia_router.sync_router)
app.include_router(denuncia_router.router)
app.include_router(juridico_router.sync_router)
app.include_router(juridico_router.router)
# Sistema › Histórico (25/09/2026): invisível para quem não está na lista.
app.include_router(historico_router.router)
app.include_router(dev_router.router)
# ERP próprio (18/11/2026): o Caddy pergunta aqui quem é antes de abrir /erp (só admin, por enquanto).
app.include_router(erp_gate_router.router)

if settings.enable_marketing:
    # Optional Marketing module — see config.enable_marketing. Import lazily so
    # prod boots even when marketing_* tables don't exist on the DB.
    from app.routers import marketing as marketing_router
    from app.routers import marketing_conferencia as marketing_conferencia_router
    from app.routers import marketing_conferencia_excel as marketing_conferencia_excel_router
    from app.routers import marketing_conferencia_leituras as marketing_conferencia_leituras_router
    from app.routers import marketing_creatives as marketing_creatives_router
    from app.routers import marketing_legendas as marketing_legendas_router
    from app.routers import marketing_lives as marketing_lives_router
    from app.routers import marketing_metricas as marketing_metricas_router
    from app.routers import marketing_personagens as marketing_personagens_router
    from app.routers import marketing_plantao as marketing_plantao_router
    from app.routers import marketing_postagens as marketing_postagens_router
    from app.routers import marketing_roteiros as marketing_roteiros_router
    from app.routers import marketing_youtube_produtos as marketing_youtube_produtos_router
    from app.routers import portal_criativos as portal_criativos_router
    app.include_router(marketing_router.router)
    app.include_router(marketing_creatives_router.router)
    # Porta estreita pro site das agências. Fecha sozinha se PORTAL_TOKENS
    # estiver vazio — não depende de ninguém lembrar de configurar.
    app.include_router(portal_criativos_router.router)
    # Plantão de aprovação (18/12/2026): o gerente de marketing do OpenBot, com a senha da porta
    # dos gerentes e a área Marketing. Só aprova quem está em MARKETING_PLANTAO_GERENTES.
    app.include_router(marketing_plantao_router.router)
    # O link assinado do vídeo vai no PATH; fora do access log.
    marketing_creatives_router.mascarar_link_no_access_log()
    app.include_router(marketing_postagens_router.router)
    app.include_router(marketing_youtube_produtos_router.router)
    app.include_router(marketing_metricas_router.router)
    # Aba Roteiros + Personagens (migration 0299): o briefing saiu da linha
    # de produção e ganhou destino por agência.
    app.include_router(marketing_roteiros_router.router)
    app.include_router(marketing_personagens_router.router)
    app.include_router(marketing_legendas_router.router)
    # Marketing › Lives (03/11/2026): cadastro + porta do gravador do Mac.
    app.include_router(marketing_lives_router.router)
    # Excel do Resumo da Conferência (M-430): antes das rotas com parâmetro dela.
    app.include_router(marketing_conferencia_excel_router.router)
    # Conferência Shopee (06/10/2026, docs/conferencia-shopee.md): relatório
    # semanal por loja; o executor do Mac coleta pelo /agent/*. O link do
    # Excel que vai no Threema leva o token na query: fora do access log.
    app.include_router(marketing_conferencia_router.router)
    marketing_conferencia_router.mascarar_link_no_access_log()
    app.include_router(marketing_conferencia_leituras_router.router)


@app.get("/api/health")
async def health() -> dict:
    pg_ok = False
    redis_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        pg_ok = True
    except Exception as e:
        logger.warning("postgres_health_failed", err=str(e))
    try:
        await redis.ping()
        redis_ok = True
    except Exception as e:
        logger.warning("redis_health_failed", err=str(e))
    status = "ok" if pg_ok and redis_ok else "degraded"
    return {
        "status": status,
        "postgres": "ok" if pg_ok else "fail",
        "redis": "ok" if redis_ok else "fail",
    }
