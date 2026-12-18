from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve .env at monorepo root (3 levels up from this file: app/ → api/ → apps/ → root)
_ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
_ENV_FILE = _ROOT_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")

    env: str = "development"
    app_url: str = "http://localhost:3000"
    api_url: str = "http://localhost:8000"
    port: int = 8000

    database_url: str
    database_schema: str = "davinci"
    # Etiqueta passada pro Postgres via asyncpg `server_settings`. Cada
    # processo (api / worker / worker_ui / worker_marketplace) recebe um
    # nome diferente via docker-compose (env APP_NAME), alimentando
    # audit triggers (audit_em_andamento_data_fn) e pg_stat_activity
    # sem precisar rastrear PID. Default mantém dev local sem env.
    app_name: str = "davinci-api"

    redis_url: str = "redis://redis:6379/0"
    arq_redis_url: str = "redis://redis:6379/1"

    uploads_dir: str = "/data/uploads"

    # Sidecar MEGAcmd (fotos dos produtos da Tabela de Preços).
    # mega_fotos_root: pasta da conta MEGA onde ficam as pastas de fotos
    # por produto — ajustar via env quando a estrutura real for conhecida.
    mega_sidecar_url: str = "http://megacmd:9000"
    mega_sidecar_token: str = ""
    mega_fotos_root: str = "/"

    jwt_secret: str = "dev-secret-change-me"
    jwt_ttl_seconds: int = 7 * 24 * 3600
    # Senha extra que protege a página /financeiro/valuation, exigida
    # depois do login independentemente do user. Em prod vem da env
    # VALUATION_PASSWORD. TTL curto (15min) — janela apertada pra não
    # deixar o navegador desbloqueado por horas sem atenção.
    # Senha extra do Valuation e da tela Empresas. NUNCA com valor aqui: o código
    # vai para o GitHub. Vem do VALUATION_PASSWORD no .env do servidor; vazio =
    # trancado para todos (app/security/senha_extra.py). Até 25/09/2026 o valor
    # ficava escrito aqui — por isso deve ser trocado.
    valuation_password: str = ""
    valuation_unlock_ttl_seconds: int = 15 * 60
    # Emissão de Serviço: a chave vale 30 min (30/09/2026, Eduardo: "aumente o
    # tempo de acesso para 30 min"). Empresas e Valuation continuam nos 15 acima.
    nfse_unlock_ttl_seconds: int = 30 * 60
    credentials_key: str = "dev-credentials-key-change-me"
    cookie_name: str = "davinci_session"
    cookie_domain: str = ""
    owner_open_id: str = "email:spectrum77@tuta.com"

    otp_code_ttl_ms: int = 600_000
    otp_max_attempts: int = 5
    otp_rate_per_ip: int = 3
    otp_rate_per_email: int = 3
    otp_prefix_len: int = 4
    otp_code_len: int = 8

    # Login por senha. Os rate limits do login (por hora) protegem contra
    # brute-force — mais folgados que o OTP porque não disparam e-mail. A regra
    # da senha nova (letras e números, M-978) e a trava por pessoa (M-948) ficam em
    # services/senha_trava.py.
    login_rate_per_ip: int = 20
    login_rate_per_pessoa: int = 8
    # A pessoa entra pelo nome (M-950). Na transição o mesmo campo aceita o e-mail, e o corpo de
    # antes ({email, password}) também. Desligar só com o ok do dono.
    login_aceita_email: bool = True
    # A "senha longa do administrador" (SENHA_LONGA_DO_ADMINISTRADOR) saiu em 16/12/2026 (M-978):
    # todos na mesma regra, a de services/senha_trava. Variável velha no .env é ignorada.

    log_level: str = "info"
    sentry_dsn: str = ""

    turnstile_secret_key: str = ""

    mailjet_api_key: str = ""
    mailjet_secret_key: str = ""
    email_from: str = "DaVinci <no-reply@hadken.com>"
    email_from_name: str = "DaVinci"

    bling_client_id: str = ""
    bling_client_secret: str = ""
    bling_redirect_uri: str = ""
    bling_webhook_secret: str = ""
    bling_basic_auth: str = ""
    # Fornecedor padrão usado pra ancorar precoCusto no POST /produtos.
    # Bling V3 descarta precoCusto silenciosamente quando fornecedor.id
    # está vazio — sempre que o sistema cria produto com custo, vincula
    # ao contato com esse nome (resolvido via /contatos?pesquisa=).
    bling_default_supplier_name: str = "000000111111111ll"

    # 17track — rastreamento físico real dos Correios (`...BR`) na Logística.
    # `logi_17track_token`: API token da conta 17track (register/gettrackinfo).
    # `logi_17track_webhook_secret`: segmento secreto no path do webhook público
    # (o 17track não assina o push, então o segredo no URL é o guard).
    logi_17track_token: str = ""
    logi_17track_webhook_secret: str = ""

    # Mensagens ao comprador da Amazon (e-mail pro endereço de retransmissão
    # …@marketplace.amazon.com.br): problema nos Correios, previsão vencida e
    # entrega. Nasce DESLIGADO — só ligar depois de cadastrar `email_from`
    # como remetente aprovado no Seller Central de cada conta (sem isso a
    # Amazon descarta o e-mail). Ver services/logistica_cliente_mensagens.
    amazon_mensagens_cliente: bool = False

    # Chamados (M-820, 12/12/2026; dono: "Encerrado é o fim"): o cron de hora em
    # hora (:55) que FECHA de vez (resolvido) o chamado em Encerrado parado há 30
    # dias, com o valor sugerido. Nasce DESLIGADO: desligado só conta e escreve no
    # log `chamados_fechar_encerrado_previa` (o dono quer ver o total antes).
    # Ligar: CHAMADOS_FECHAR_ENCERRADO_ATIVO=true no .env.
    chamados_fechar_encerrado_ativo: bool = False
    # M-822 (13/12/2026): a reclamação, mediação, disputa ou devolução do cliente
    # que o Atendimento já lê (ML, Shopee, TikTok) vira chamado em Robô na tela
    # Chamados, e a IA de Chamado responde (services/chamados_atendimento.py). Nasce
    # DESLIGADA: desligada, nenhum chamado nasce e a IA não responde os que nasceram.
    # Ligar: CHAMADOS_ATENDIMENTO_ATIVA=true no .env.
    chamados_atendimento_ativa: bool = False

    # M-835 (13/12/2026): o chamado da devolução por peça COBRA a plataforma pelo custo das
    # peças (services/chamados_cobranca.py). Nasce DESLIGADA: desligada, o chamado e o valor
    # ficam registrados no DaVinci e NADA novo vai para ML/Shopee/TikTok. As linhas em
    # Pedidos › Reembolsos quando a pessoa grava o Valor são internas e não dependem dela.
    # Ligar: CHAMADOS_COBRANCA_PLATAFORMA_ATIVA=true no .env.
    chamados_cobranca_plataforma_ativa: bool = False

    # Amazon envio próprio: transportadora "MelhorEnvio" → "Correios"
    # (16/11/2026, Eduardo; services/amazon_transportadora). A integração do
    # Bling confirma o envio com "MelhorEnvio", que a Amazon não reconhece (a
    # entrega nunca é registrada → risco de A a Z); o worker reconfirma o MESMO
    # pacote (rastreio, serviço, data e itens iguais) com "Correios", só em
    # pacote despachado nas últimas 72 h, no máximo 2 vezes por pedido e só no
    # servidor (ENV=production). LIGADO de fábrica, como o
    # `flex_nao_entregue_auto` e o `shopee_mensagens_comprador`: a chamada exata
    # já foi validada à mão em 11 pedidos em 16/11 (HTTP 204, pacote virou
    # "Correios"). ATENÇÃO: por isso o próprio deploy já liga a escrita na
    # Amazon (confirmShipment a cada 15 min em todas as contas Amazon); para
    # publicar desligado, pôr AMAZON_TRANSPORTADORA_CORREIOS=false no .env do
    # servidor ANTES do deploy.
    # Freio de mão: AMAZON_TRANSPORTADORA_CORREIOS=false no .env do servidor e
    # RECRIAR o worker (sem deploy de código):
    #   docker compose -f docker-compose.yml -f docker-compose.prod.yml \
    #     up -d --no-deps --force-recreate worker
    # `docker compose restart worker` NÃO basta: o worker recebe o .env pelo
    # `env_file` do compose e o container guarda as variáveis da hora em que foi
    # criado (o .env não é lido de dentro do container). Conferir com
    # `docker exec davinci-worker-1 env | grep AMAZON_TRANSPORTADORA` e, no log,
    # `amazon_transportadora_correios_tick` com desligado=True.
    amazon_transportadora_correios: bool = True

    # Mensagem ao COMPRADOR pelo chat da Shopee quando a devolução volta
    # travada (motivo "Bloqueado"): pede a senha da tela / o segredo do
    # cadeado. Ver services/devolucao_mensagem_comprador. Ligado — foi pedido
    # explicitamente em 22/09; desligar aqui é o freio de mão se a Shopee
    # reclamar do envio automático (a FAQ do Chat API proíbe "proactive order
    # updates" e a conta é da casa).
    shopee_mensagens_comprador: bool = True
    # O mesmo pedido de senha na TikTok (29/09): sem API de chat, quem escreve
    # é o executor do Mac Santiago pelo AdsPower (fila `tiktok_senha` do robô da
    # Logística). Desligado = a linha fica "na fila" e nenhuma tarefa é criada.
    tiktok_mensagens_comprador: bool = True

    # Melhor Envio — confere o frete da impressão tipo "próprio" (só Amazon).
    # `melhor_envio_token`: Bearer token OAuth2 da conta ME (calcula frete).
    # `melhor_envio_sandbox`: usa o ambiente de testes do ME quando True.
    # Inerte vazio — sem token o cálculo levanta MelhorEnvioConfigError.
    melhor_envio_token: str = ""
    melhor_envio_sandbox: bool = False
    # Pedidos › Envios Melhor Envio (14/12/2026): com o rastreio dos Correios, o DaVinci avisa a
    # Amazon que o pedido saiu (transportadora "Correios"). Só no servidor e fora do sandbox.
    # false = não avisa (a tela mostra que ficou para fazer à mão).
    melhor_envio_avisar_amazon: bool = True
    # CEP de ORIGEM da postagem (remetente) usado no confere-frete automático.
    # Não fica no cadastro de empresa/loja — vem do .env. Inerte vazio: o
    # prefill do confere-frete AUTO levanta 400 nf_origem_cep_missing.
    nf_origem_cep: str = ""

    shopee_partner_id: str = ""
    shopee_partner_key: str = ""
    shopee_use_sandbox: bool = False
    # Public callback URL registered for the Shopee OAuth "login" flow. The
    # per-request `state` is appended as a PATH segment (not a query param) —
    # Shopee appends `?code=&shop_id=` to the redirect and does not reliably
    # preserve pre-existing query strings, so the state must live in the path.
    shopee_redirect_uri: str = ""
    # Shopee Vídeo (08/10/2026): origem pública (sem barra no fim) para onde a
    # Shopee devolve o vendedor depois de autorizar o app de VÍDEO — a rota é
    # sempre `/api/redes-sociais/shopee/callback/{state}`. Tem de estar no
    # domínio cadastrado no app da Shopee (hoje https://app.hadken.com). Vazio
    # = a origem do `shopee_redirect_uri` (mesmo host), senão o `app_url`.
    # O partner_id/partner_key do app de vídeo NÃO ficam aqui: são por conta,
    # digitados na tela e cifrados em redes_sociais_tokens.
    shopee_video_redirect_base: str = ""

    ml_client_id: str = ""
    ml_client_secret: str = ""
    ml_redirect_uri: str = ""

    # Magalu (Magazine Luiza) — app OAuth único/compartilhado no ID Magalu
    # ("DavinciERP"). Diferente do ML, TODAS as integrações usam o MESMO
    # client_id/secret (nível env), e cada seller autoriza o próprio tenant no
    # login (choose_tenants=true). O client_secret vem SÓ da env em prod
    # (MAGALU_CLIENT_SECRET) — nunca commitado. redirect_uri tem que bater
    # exatamente com o registrado no app.
    magalu_client_id: str = ""
    magalu_client_secret: str = ""
    magalu_redirect_uri: str = ""
    # Proxy de saída EXCLUSIVO da Magalu (formato "http://user:senha@host:porta").
    # A conexão direta do servidor foi recusada em testes; o Mac alcança a API.
    # Isso não estabelece uma regra geral de bloqueio por país/provedor.
    # Setando isto, o tráfego da Magalu (OAuth + API) — e SÓ ele — sai por um
    # proxy BR; as demais integrações continuam saindo direto. Vazia = conexão
    # direta (sem proxy), o comportamento padrão.
    magalu_proxy_url: str = ""

    amazon_client_id: str = ""
    amazon_client_secret: str = ""
    amazon_refresh_token: str = ""
    amazon_marketplace_id: str = ""

    # Amazon Advertising API — separate OAuth app from SP-API. Leave blank
    # to disable; sync orchestrator returns {status: skipped, reason:
    # missing_amazon_ads_credentials} so the rest of the marketing pull
    # keeps working. `amazon_ads_profile_id` is per-region (one per
    # marketplace); look it up once via GET /v2/profiles.
    amazon_ads_client_id: str = ""
    amazon_ads_client_secret: str = ""
    amazon_ads_refresh_token: str = ""
    amazon_ads_profile_id: str = ""
    amazon_ads_region: str = "na"  # na | eu | fe — SA shares the NA cluster

    # Shopee Ads — separate feature flag from `enable_marketing` so the
    # operator can pause JUST Shopee (e.g. while a quota issue with
    # Shopee Open Platform is open) without affecting ML/Amazon sync.
    # Default off — flip to true via prod .env once the partner_id
    # rate-limit is confirmed cleared.
    enable_shopee_ads: bool = False
    # Pause between successive Ads API calls within a single shop sync.
    # 30s is conservative — Shopee's per-partner Ads throttle is
    # empirically <1 call/min, so spacing balance/daily/campaign calls
    # 30s apart keeps a single-shop sync under the ceiling.
    shopee_ads_delay_between_calls_s: int = 30
    # Global cooldown after the first `ads_rate_limit_total_api` hit.
    # During cooldown, the round-robin cron skips Shopee entirely.
    # Default 3600 (1h) — operator can shorten via env.
    shopee_ads_cooldown_on_rate_limit_s: int = 3600

    tiktok_app_key: str = ""
    tiktok_app_secret: str = ""
    tiktok_shop_cipher: str = ""
    tiktok_access_token: str = ""
    tiktok_refresh_token: str = ""

    temu_app_key: str = ""
    temu_app_secret: str = ""
    temu_access_token: str = ""

    # M-20 (23/11/2026): saíram `telegram_bot_token` e `telegram_chat_id` — o
    # DaVinci não fala mais com o Telegram. TELEGRAM_* velho no .env é
    # ignorado (extra="ignore").

    # Threema Gateway (Basic mode) — notifica as pessoas de um caso de
    # logística. `threema_gateway_id`: o *ID de 8 chars (ex. "*3MAGW01").
    # `threema_gateway_secret`: API secret do painel. `threema_recipients`:
    # Threema IDs destino separados por vírgula (8 chars cada). Tudo inerte
    # vazio — sem config o envio levanta threema_nao_configurado.
    threema_gateway_id: str = ""
    threema_gateway_secret: str = ""
    # Conversas privadas por assunto: cada canal precisa de um ID Gateway
    # próprio. Durante a configuração, canais vazios ainda usam o remetente
    # legado. Ative separate_chats após cadastrar os canais em uso para
    # impedir fallback e IDs repetidos. Ver docs/THREEMA_CHATS.md.
    threema_separate_chats: bool = False
    # JSON contexto -> canal de credenciais (ou "geral" para o par global).
    # O destino "desativado" bloqueia os avisos daquele contexto.
    # Mapeamento vazio não agrupa nenhum assunto; valores não são encadeados.
    threema_context_channels: dict[str, str] = {}
    threema_logistica_gateway_id: str = ""
    threema_logistica_gateway_secret: str = ""
    threema_margem_gateway_id: str = ""
    threema_margem_gateway_secret: str = ""
    threema_estoque_gateway_id: str = ""
    threema_estoque_gateway_secret: str = ""
    threema_devolucoes_gateway_id: str = ""
    threema_devolucoes_gateway_secret: str = ""
    threema_juridico_gateway_id: str = ""
    threema_juridico_gateway_secret: str = ""
    threema_importacao_gateway_id: str = ""
    threema_importacao_gateway_secret: str = ""
    threema_flex_gateway_id: str = ""
    threema_flex_gateway_secret: str = ""
    threema_recipients: str = ""
    # Nomes dos destinatários pro seletor (`ID:Nome` separados por vírgula, ex.
    # "7KMPCBS5:Londres,M5TT27JA:Cairo,444UXUXN:Churchill"). ID sem nome cai no
    # próprio ID.
    threema_recipient_names: str = ""
    # Registro de cada envio (tabela `threema_envio_registro`, tarefa 16):
    # uma linha por destinatário, com quando, para quem e se chegou. É de
    # melhor esforço (nunca derruba o envio). `false` desliga a gravação; o
    # envio continua igual. Como `get_settings` guarda o valor, mudar o .env
    # exige RECRIAR os containers (`up -d` com o compose de prod), não restart.
    threema_registro_ativo: bool = True
    # Cadastro dos envios (Cadastros › Envios Threema, tarefa 16): `false` é o
    # PISO da emergência — todo envio volta à configuração antiga (o .env, as
    # listas do Informar, dos robôs e das regras), mesmo com o banco fora. O
    # botão de emergência da tela (`threema_cadastro_estado.usar_legado`) faz
    # o mesmo sem recriar container. Como `get_settings` guarda o valor, mudar
    # o .env exige RECRIAR os containers (`up -d` com o compose de prod).
    threema_cadastro_ativo: bool = True

    # M-174 (29/11/2026): liberar o pedido segurado (Aguardando Cancelamento,
    # 83955) DIRETO para Em aberto (6), sem a volta por Atendido (9) — Robô da
    # Margem, Aprovar da aba Margem (e o do celular) e a troca de produto do
    # Atendimento (services/liberacao_em_aberto). Se a conta recusar a direta,
    # o pedido é relido e, ainda em 83955, faz os dois passos de antes.
    # `false` (PEDIDO_LIBERACAO_DIRETA=false) volta sempre aos dois passos.
    # Como `get_settings` guarda o valor, mudar o .env exige RECRIAR os
    # containers (`up -d` com o compose de prod), não restart.
    pedido_liberacao_direta: bool = True

    # Dev: enables /api/dev/mock-login (gated by ENV=development too).
    dev_mock_login: bool = False

    # Marketing module is in active development; off in prod until the
    # tables (`alembic upgrade head` after 0065_marketing_module) are
    # explicitly applied. Locally we enable it via ENABLE_MARKETING=true.
    enable_marketing: bool = False

    # Robô de DEMONSTRAÇÃO do Marketing (services/marketing/agent.py + POST
    # /api/marketing/seed): inventa gasto/faturamento/impressões com números
    # aleatórios e grava em marketing_metrics a cada 15 min. Foi ele que
    # encheu as 2 contas "Kfa" da Amazon com ~190 linhas falsas por dia
    # (descoberto em 07/10/2026). Desligado de fábrica: com False o cron
    # marketing_agent_cycle, o "rodar ciclo agora" e o /seed não escrevem
    # nada. Só ligue (MARKETING_AGENTE_SIMULADO=true) numa base de teste.
    marketing_agente_simulado: bool = False

    # Marketing AGENT NODE — the single dedicated machine allowed to talk
    # to Shopee/ML Ads (works around the per-partner rate-limit). ONLY when
    # this is true does the worker REGISTER the marketing command-consumer
    # and schedule-reconciler crons. The central server keeps it absent/0 so
    # it never executes ad actions (the registration itself is gated, not
    # just the cron body). Flip to true via env on the dedicated node.
    marketing_agent_node: bool = False

    # Machine-to-machine token the LOCAL external executor (marionete) sends on
    # the /marketing/agent/* endpoints (lease/result/heartbeat). Empty = those
    # endpoints stay CLOSED (401). This is how Shopee ad actions actually run:
    # the official Shopee Ads API is blocked by the partner quota, so DaVinci is
    # only the control plane (UI + BRT schedule + outbox) and the local Mac
    # drives Shopee via AdsPower, polling this token-gated queue over NAT. Set
    # via env MARKETING_AGENT_TOKEN on the server AND the same value in the
    # marionete .env to turn the integration on.
    marketing_agent_token: str = ""
    # YouTube Shopping afiliado (01/12/2026): o robô do Mac marca o anúncio do
    # Mercado Livre nos Shorts destas contas (conta = redes_sociais.conta,
    # separadas por vírgula) — só o canal da Charlots está no programa. A loja
    # preferida é a primeira escolha; outra loja ML só entra com anúncio de
    # catálogo. Mesmo token do executor (`marketing_agent_token`).
    youtube_produtos_contas: str = "CharlotsMalas"
    youtube_produtos_loja_preferida: str = "Poofy"
    # Sistema › Mudanças (17/11/2026): token do robô do Mac que faz e publica as
    # mudanças pedidas pelo Claude (apps/mudancas-robo). Próprio — não é o
    # token do executor. Vazio = rotas do robô fechadas (401).
    mudancas_agent_token: str = ""

    # ─── Conferência Shopee (06/10/2026, docs/conferencia-shopee.md) ──────
    # Relatório de marketing por loja (Mala · Celular · Eletro): o executor do
    # Mac lê a Central do Vendedor de cada loja pelo perfil do AdsPower e o
    # servidor monta o relatório. Usa o mesmo `marketing_agent_token` acima.
    #
    # `conferencia_shopee_cron`: a agenda do worker (segunda e quarta 13:30 BRT,
    # as duas com a semana fechada domingo–sábado) só cria a rodada com true. O botão
    # "Gerar agora" da tela funciona com ela desligada. O worker lê na SUBIDA:
    # mudou, reinicia o worker. Liga com CONFERENCIA_SHOPEE_CRON=true.
    conferencia_shopee_cron: bool = False
    # Aviso no Threema quando a rodada fecha (resumo + link do Excel), para
    # quem estiver no "Quem recebe" do Informar (contexto conferencia_shopee).
    # Desligado = o relatório fica só na tela. CONFERENCIA_SHOPEE_THREEMA=true.
    conferencia_shopee_threema: bool = False
    # Vai para o executor em cada coleta: com true, a loja que caiu na tela de
    # login e já tem usuário e senha preenchidos no perfil leva UM clique em
    # "Entrar" (decisão do usuário, 06/10/2026). Código ou captcha nunca: a
    # loja fica "deslogada". CONFERENCIA_SHOPEE_LOGIN_AUTO=false desliga.
    conferencia_shopee_login_auto: bool = True
    # M-434 (04/12/2026): a Shopee lida por DIA, para o histórico. Com true, as
    # rodadas leem também os dias da semana e o dia anterior, e nos outros dias
    # abre uma leitura só do dia anterior (13:30 BRT). Precisa do robô do Mac
    # novo. A API e o worker leem na SUBIDA. CONFERENCIA_SHOPEE_DIARIA=true.
    conferencia_shopee_diaria: bool = False
    # Conferência do Mercado Livre e da Amazon (07/10/2026): o mesmo relatório,
    # coletado pelo SERVIDOR (pedidos do Bling + API de Anúncios do ML; sem
    # AdsPower). A agenda (segunda/quarta 13:30 BRT, como a Shopee) só cria a
    # rodada com true; "Gerar agora" funciona com elas desligadas. O worker lê
    # na SUBIDA. CONFERENCIA_ML_CRON=true / CONFERENCIA_AMAZON_CRON=true.
    conferencia_ml_cron: bool = False
    conferencia_amazon_cron: bool = False
    # O aviso no Threema de cada um (mesmo cadastro "Quem recebe" da Shopee),
    # com chave PRÓPRIA: ligar CONFERENCIA_SHOPEE_THREEMA depois do piloto da
    # Shopee não manda o do ML/Amazon antes de ele ser aprovado.
    # CONFERENCIA_ML_THREEMA=true / CONFERENCIA_AMAZON_THREEMA=true.
    conferencia_ml_threema: bool = False
    conferencia_amazon_threema: bool = False
    # As leituras do robô do Mac que enchem o histórico por dia (M-435 a M-437,
    # 04/12/2026): a hora (Brasília) em que a de cada plataforma abre, todo dia.
    # Vazia, ou sem a plataforma, nada é lido, nem pelo Atualizar. A API e o
    # worker leem na SUBIDA. CONFERENCIA_LEITURAS="amazon=08:00;tiktok=15:15;ml=15:30"
    conferencia_leituras: str = ""

    # ─── Robô de postagem dos criativos (Marketing × Redes Sociais) ───────
    # `marketing_postagem_commit` é a TRAVA, no espírito do SELECTORS_
    # CALIBRATED do executor: com False o robô percorre tudo (valida arquivo,
    # monta o payload, grava o resultado) mas NÃO chama a Meta — é assim que
    # se testa local e em produção antes de soltar de verdade.
    marketing_postagem_commit: bool = False
    # Versão da Graph API em UM lugar só.
    meta_graph_version: str = "v26.0"
    # Teto saudável por conta (o técnico é 100/24h no IG e 30/24h no FB).
    marketing_postagem_max_dia: int = 2
    marketing_postagem_intervalo_min: int = 90
    # Agendamento que venceu demais (worker parado) não sai sozinho: vira
    # `revisar` e alguém decide.
    marketing_postagem_atraso_max_min: int = 360
    # Quanto tempo à frente dá pra agendar. Trava contra ano digitado errado
    # ("2027") — o post ficaria pendurado meses sem ninguém lembrar.
    marketing_postagem_horizonte_dias: int = 60
    # Como o vídeo chega na Meta no Instagram:
    #   "link"    = a Meta BAIXA de um link assinado de 15 min (funciona sem
    #               Página do Facebook — é o caso das marcas hoje);
    #   "binario" = upload direto do servidor (não expõe nada), mas só existe
    #               na trilha Facebook Login, que exige Página vinculada.
    # Quando as marcas ganharem Página, virar "binario" (e só isso).
    marketing_postagem_upload: str = "link"

    # ─── YouTube (Shorts) ────────────────────────────────────────────────
    # Credenciais do CLIENTE OAuth, não da conta: são do app inteiro e as
    # mesmas para os quatro canais. O que é por canal é o refresh token, que
    # vive cifrado na linha da conta em `redes_sociais_tokens`.
    #
    # Descoberto por teste em 18/09/2026, contra o que a doc do Google diz:
    # projeto NÃO verificado e NÃO auditado publica PÚBLICO normalmente. A
    # doc afirma que todo upload de projeto criado depois de 28/07/2020 nasce
    # privado; subimos um vídeo e ele saiu público (isPrivate=false,
    # playabilityStatus=OK). Mesmo padrão da Meta esta semana — a doc
    # descrevia uma trava que não é aplicada.
    #
    # O que a tela de consentimento PRECISA estar é "Em produção": em modo de
    # testes o refresh token morre em 7 dias e o robô emudece sem avisar.
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    # Privacidade do que o robô publica. "public" é o que o fluxo quer; deixar
    # configurável porque "unlisted" é o modo de ensaio de verdade aqui — não
    # existe dry-run que prove upload sem gastar um vídeo real.
    youtube_privacidade: str = "public"

    # ─── Portal do time de criação ───────────────────────────────────────
    # As agências não têm conta no DaVinci e não vão ter: quem autentica
    # PESSOA é o site delas (PHP, na Hostinger). O que atravessa a internet é
    # uma chamada servidor-a-servidor, com este token no header — o navegador
    # do criativo nunca o vê.
    #
    # Formato: "token:equipe,token:equipe". Uma linha por agência, e o token
    # carrega a equipe: é ela que vira WHERE no SELECT, nunca filtro em
    # memória. Revogar uma agência é apagar a linha e subir a api.
    #
    # Com digital (18/12/2026): "sha256=<64 hex>:equipe". A senha nasce no
    # computador de quem chama e aqui fica só o sha256 dela; quem lê este
    # arquivo não entra. É a forma da equipe OpenBot (o gerente de marketing).
    #
    # VAZIO = PORTAL FECHADO (401), nunca aberto. É o mesmo desenho do
    # `marketing_agent_token` (routers/marketing.py:975) e o oposto do
    # webhook do Bling, que não rejeita nunca.
    portal_tokens: str = ""

    # ─── Plantão de aprovação dos vídeos (18/12/2026) ────────────────────
    # O gerente de marketing do OpenBot aprova 1 vídeo pendente por marca
    # quando o robô de postagem ficaria sem vídeo no próximo horário
    # (services/marketing/plantao.py, rotas em routers/marketing_plantao.py).
    # Quem chama entra pela porta dos gerentes, com a área Marketing.
    #
    # `gerentes`: os NOMES (como em Cadastros › Usuários › Tarefas › Gerentes
    # do OpenBot) de quem pode aprovar, separados por vírgula. VAZIO = NINGUÉM
    # APROVA; ler o estado e os pendentes continua valendo para quem tem a área.
    marketing_plantao_gerentes: str = ""
    # As marcas do plantão, pelo slug (a Charlots é `poofy`).
    marketing_plantao_marcas: str = "uranyx,poofy"
    # Quantos minutos antes do horário a janela abre (12:00 → 11:40). Antes
    # disso quem escolhe é gente. Ela fecha na rodada do robô que atende a
    # vaga (12:02 e 19:02), que não se configura aqui.
    marketing_plantao_abre_min: int = 20
    # Equipe cujos vídeos o plantão NÃO aprova (esperam uma pessoa). Vazio =
    # aprova de qualquer equipe.
    marketing_plantao_equipe_propria: str = ""

    # ─── Estoque para os sites Charlots e Uranyx (30/09/2026) ───────────
    # GET /api/sites/estoque, só leitura (routers/sites_estoque.py). O site
    # PHP chama servidor-a-servidor com `Authorization: Bearer <token>` e o
    # token diz QUAL site é — o recorte de SKUs vem do site, nunca do
    # request.
    #
    # Formato: "token:site,token:site" (site = charlots | uranyx). Revogar é
    # apagar a entrada e recriar só a api.
    #
    # VAZIO = ROTA FECHADA (401), nunca aberta — o mesmo desenho do
    # `portal_tokens` acima. Os mesmos tokens abrem POST /api/sites/validar-nf
    # (routers/sites_validar_nf.py, 27/10/2026): o SAC do site confere a NF.
    sites_estoque_tokens: str = ""

    # ─── Garantia automática (28/10/2026) ───────────────────────────────
    # O robô `garantias_automaticas` (worker, a cada 15 min) cria a garantia
    # do pedido Uranyx pela NF de produto e liga as conversas do pedido
    # (services/garantia_auto.py). Desligado = o painel continua como antes
    # (cadastro manual); as garantias já criadas ficam.
    garantia_automatica: bool = False

    # ─── Fotos e vídeos com marca d'água para os sites (01/10/2026) ──────
    # GET /api/sites/midia (routers/sites_midia.py) usa os MESMOS tokens de
    # `sites_estoque_tokens` — não há token novo. As derivadas (foto e vídeo
    # já com o logo do site) ficam em disco, neste diretório do volume de
    # uploads, com TETO rígido: passou de `sites_midia_cache_mb`, a varredura
    # apaga pelo uso mais antigo até 85% do teto. Abaixo de
    # `sites_midia_disco_min_mb` livres no disco, nada novo é gerado (503).
    # O essencial dos dois sites ocupa ~0,6 GB (SPEC-midia §5).
    sites_midia_dir: str = "/data/uploads/sites-midia"
    sites_midia_cache_mb: int = 2048
    sites_midia_disco_min_mb: int = 3072

    # ─── Robô de resposta das DMs do Instagram ───────────────────────────
    # A CHAVE SECRETA DO APP da Meta. Ela valida o `X-Hub-Signature-256` de
    # todo webhook de mensagem — e é a MESMA que hoje falta para renovar o
    # token sozinho. Sem ela o webhook não é confiável e a rota recusa tudo:
    # endpoint público que manda mensagem no nome da marca não pode aceitar
    # payload não assinado.
    meta_app_secret: str = ""
    # A trilha Instagram Login tem um app ANINHADO com chave secreta PRÓPRIA
    # (Painel → Instagram → Configuração da API com login do Instagram). O
    # webhook do objeto `instagram` é assinado com ELA, não com a do app Meta
    # — trocar as duas dá 403 em todo evento, e o sintoma parece "a Meta não
    # está mandando nada". Vazia = cai no `meta_app_secret`.
    instagram_app_secret: str = ""
    # String que NÓS inventamos e digitamos no painel da Meta ao cadastrar o
    # callback. A Meta devolve no handshake (GET) para provar que a URL é
    # nossa. Não é senha da Meta; gerar com `openssl rand -hex 24`.
    meta_webhook_verify_token: str = ""
    # A TRAVA, gêmea do `marketing_postagem_commit`: com False o robô faz o
    # caminho inteiro (classifica, escolhe a resposta, confere a janela de
    # 24h) e grava `seco` em vez de enviar. É assim que se roda uma semana em
    # produção, contra DM real, lendo o que ele TERIA dito.
    dm_resposta_commit: bool = False
    # IGSIDs separados por vírgula que recebem resposta REAL mesmo com o
    # commit desligado. A Meta não tem sandbox de DM — esta lista é o
    # sandbox: o Instagram pessoal do Eduardo vê o caminho inteiro rodar
    # enquanto o mundo fica no seco.
    dm_resposta_allowlist: str = ""
    # Teto por conta por dia. Tempestade de webhook ou laço de eco não pode
    # virar 400 DMs — espelha o marketing_postagem_max_dia.
    dm_resposta_max_dia: int = 50
    # Janela da Meta para responder sem tag. Fora dela vai pra humano; NUNCA
    # se contorna com uma tag que não fomos aprovados a usar.
    dm_janela_horas: int = 24

    # ─── O cérebro da resposta de DM ──────────────────────────────────────
    # Provedor compatível com a interface da OpenAI (Groq, e qualquer outro
    # depois) — por isso base_url e modelo são setting, não constante: trocar
    # de provedor não pode obrigar a mexer no DaVinci.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_api_key: str = ""
    # O microfone da conversa do Atendimento (M-891, 14/12/2026): o modelo que
    # transcreve o áudio, na mesma conta e endereço acima. Vazio desliga — e sem
    # a chave também (a tela usa então o reconhecimento de voz do navegador).
    atendimento_transcricao_modelo: str = "whisper-large-v3"
    # Liga o cérebro. Separado do `dm_resposta_commit`: dá pra GERAR resposta
    # sem ENVIAR (é o modo seco), que é como se lê uma semana do que ele teria
    # dito antes de soltar.
    dm_ia_ativa: bool = False
    # Teto de segurança por chamada — prompt gigante é conta grande e resposta
    # ruim. O modelo só precisa da última mensagem pra decidir.
    dm_ia_max_chars_entrada: int = 1500
    # Quantas trocas vão junto. Sem histórico o modelo perde o referente
    # ("essa mala"); com histórico demais, gasta token e sai dado à toa.
    dm_ia_max_trocas: int = 6

    # ─── Atendimento unificado (Shopee, ML, TikTok, Amazon) ───────────────
    # A caixa `/atendimento` (docs/atendimento-unificado.md). TUDO nasce
    # desligado: deploy não liga nada, cada interruptor é decisão do Eduardo.
    # Mesmo ligado, cada canal nasce em modo `observar` (só lê) na tela Lojas.
    #
    # Cron que lê as conversas de cada loja (consulta periódica). A leitura
    # NUNCA marca nada como lido (o Duoke usa o "não lido" da plataforma).
    # 14/10/2026 (Eduardo: "ao passar também tem que marcar como visto, igual
    # lá no Duoke"): só a PESSOA que mexe marca, ao abrir a conversa de uma
    # loja em que o DaVinci responde (services/atendimento/lida.py).
    atendimento_leitura_ativa: bool = False
    # Comunicador (01/10/2026): os dois crons novos têm interruptor PRÓPRIO,
    # além da leitura (os dois precisam estar ligados). Com a leitura já
    # ligada em produção, sem isto o deploy ligaria sozinho:
    #   • `atendimento_reclamacoes` (:06…): GET nas reclamações de todas as
    #     contas do ML (busca, mensagens, devolução, reputação) e as conversas
    #     `reclamacao` com prazo — que entram em "Falta responder";
    #   • `atendimento_etiquetas` (:08…): grava etiqueta e histórico em ~3.700
    #     conversas a cada 10 min.
    # Desligado aqui = só aquele cron fica parado; a leitura das caixas segue.
    atendimento_reclamacoes_ativa: bool = False
    atendimento_etiquetas_ativa: bool = False
    # Avaliações de venda (RF8, 02/10/2026): o cron `atendimento_avaliacoes`
    # (:12/:42) lê as avaliações da Shopee (`get_comment`, toda rodada) e as
    # opiniões do produto do ML (`/reviews/item`, a cada 4 h), marca as SEM
    # resposta como pendentes (com carência) e abre a conversa `avaliacao`
    # com a etiqueta AVALIAÇÃO. Só GET. Mesmo esquema dos dois de cima:
    # interruptor próprio E a leitura. Ligado, ele também passa a ser quem lê
    # as avaliações da Shopee (o `atendimento_indexar_pedidos` fica só com
    # os pedidos). A RESPOSTA (pública, no anúncio) segue o envio
    # (`atendimento_envio_ativo`), não este interruptor.
    atendimento_avaliacoes_ativa: bool = False
    # Carrinho abandonado dos sites (RF9, 02/10/2026): o cron
    # `atendimento_carrinhos` chama, servidor a servidor, a rota de LEITURA
    # de cada site (`GET <site>/api/davinci/carrinhos`, com o MESMO token do
    # estoque — `sites_estoque_tokens`), abre a conversa `carrinho` do
    # lojista com a etiqueta CARRINHO e fecha como recuperado/não recuperado
    # (services/atendimento/carrinhos.py). Só GET no site; nada é mandado ao
    # lojista. Mesmo esquema dos de cima: interruptor próprio E a leitura.
    atendimento_carrinhos_ativa: bool = False
    # Carrinho parado há mais que isto (horas, desde o último mexido) vira
    # conversa. Atacado decide devagar: o padrão do levantamento é 24 h.
    atendimento_carrinho_horas: int = 24
    # Endereço de cada site ("charlots=https://...,uranyx=https://..."). Vazio
    # = os de produção (`constantes.URL_SITE`); o ensaio local aponta para o
    # PHP no localhost. Só https (http só para localhost/127.0.0.1).
    atendimento_sites_urls: str = ""
    # Comentários e menções das redes (RF7, 02/10/2026): o cron
    # `atendimento_redes` lê, só com GET na Graph API e o token do usuário de
    # sistema do "DaVinci Publicador" (`redes_sociais_tokens`), as mídias dos
    # últimos 30 dias, os comentários e as menções do Instagram e da Página
    # do Facebook da Charlots e da Uranyx (services/atendimento/redes.py). Sem
    # o escopo de comentários no token, o canal fica `sem_escopo` na aba
    # Lojas. Responder/ocultar seguem o envio (`atendimento_envio_ativo`),
    # não este interruptor. Interruptor próprio E a leitura.
    atendimento_redes_ativa: bool = False
    # Permite enviar — inclusive a pessoa pela tela. Desligado, o botão
    # "Enviar" recusa com `envio_desligado`; o canal ainda precisa estar em
    # humano/copiloto/auto.
    atendimento_envio_ativo: bool = False
    # Zap (WhatsApp Cloud API oficial da Meta, RF10 — docs/zap/desenho.md §6.1):
    # TUDO nasce desligado. O webhook (`/api/webhooks/meta/whatsapp/{app_id}`)
    # guarda o evento cru mesmo com as chaves desligadas — quem decide
    # processar é o worker. Para sair mensagem, tudo ao mesmo tempo: o freio
    # único (`atendimento_envio_ativo`), `atendimento_zap_envio_ativo`, o
    # botão do número (`atendimento_zap_numeros.envio_ligado`, no banco) e o
    # canal num modo que envia. Nenhuma lista libera uma chave desligada: as de
    # teste só RESTRINGEM.
    #   • leitura: o worker processa os eventos (também precisa da
    #     `atendimento_leitura_ativa`);
    #   • destinos_teste: wa_ids por vírgula; não vazia = SÓ eles recebem
    #     (comparados pelo número normalizado, com ou sem o 9º dígito);
    #   • max_dia_numero: o teto PADRÃO por número por dia — cada número tem o
    #     seu (`numeros.teto_dia`, a partir do volume medido no Duoke);
    #   • max_contato_10min: contra laço, envios ao MESMO contato em 10 min;
    #   • retencao_midia_dias: [VETÁVEL] decisão LGPD do Eduardo;
    #   • marcar_lida (tiques azuis) e modelos (pagos): Onda 5; ia: Onda 7.
    atendimento_zap_leitura_ativa: bool = False
    atendimento_zap_envio_ativo: bool = False
    atendimento_zap_destinos_teste: str = ""
    atendimento_zap_max_dia_numero: int = 300
    atendimento_zap_max_contato_10min: int = 8
    # 09/11/2026, o dono: o vídeo do cliente passava de 32 MB e ficava "grande demais".
    atendimento_zap_midia_max_mb: int = 100
    # Versão da Graph API PRÓPRIA do Zap: subir a do Instagram
    # (`meta_graph_version`) não muda os payloads do WhatsApp sem aviso.
    meta_whatsapp_graph_version: str = "v26.0"
    atendimento_zap_retencao_eventos_dias: int = 30
    atendimento_zap_retencao_midia_dias: int = 180
    atendimento_zap_marcar_lida: bool = False
    atendimento_zap_modelos_ativo: bool = False
    atendimento_zap_ia_ativa: bool = False
    # Onda 4 (27/10/2026, docs/zap/desenho.md §8.4/§8.5): a tela "Números do
    # WhatsApp" (Lojas e modo, só admin) CADASTRA e fala com a Meta — app,
    # conta (token), inscrever, testar, registrar, mudar etapa/teto/envio.
    # Desligada, a tela só MOSTRA (e o "pausar"/"pausar todos" continuam
    # valendo: parar nunca espera chave). Os crons `atendimento_zap_saude`
    # (alarmes, a cada 15 min) e `atendimento_zap_limpeza` (retenção) andam
    # com a LEITURA do Zap (`atendimento_zap_leitura_ativa`).
    atendimento_zap_cadastro_ativo: bool = False
    # M-861 (Harry 13/12/2026): o símbolo do número do Zap (ou o logo da marca, no número de marca)
    # vira a FOTO DO PERFIL do WhatsApp Business na Meta — ao Trocar e no "Reenviar". DESLIGADA ao
    # subir: desligada, nada chama a Meta e a coluna "Foto no WhatsApp" mostra "Desligado". Liga
    # depois de a equipe conferir a permissão whatsapp_business_management de cada App da Meta.
    zap_foto_perfil_ativo: bool = False
    # Gera rascunhos com a IA. Separado do envio pelo mesmo motivo do
    # `dm_ia_ativa`: dá pra ler uma semana do que ela TERIA dito antes de
    # deixar alguém enviar.
    atendimento_ia_ativa: bool = False
    # CAIXA HUMANO (09/10/2026, services/atendimento/humano.py): o cron
    # `atendimento_humano` (a cada minuto) tria as conversas esperando
    # resposta pela régua da IA, SEM chamar o modelo, e grava só o código dos
    # motivos em `atendimento_conversas.dados.humano` — a aba "Caixa Humano".
    # A EXCEÇÃO ao "tudo nasce desligado": só lê o nosso banco e grava esse
    # cache, nada sai para a plataforma nem para o provedor; desligado, a
    # Caixa Humano só mostra as de IA pausada. Também precisa da leitura
    # (`atendimento_leitura_ativa`).
    atendimento_humano_ativa: bool = True
    # Os MODOS de loja que a Caixa Humano mostra (14/10/2026, decisão do dono:
    # "a Caixa Humano só para as lojas que estão automáticas"): códigos de
    # `constantes.MODOS` separados por vírgula ("auto,copiloto"). Vazia (o
    # padrão) = só `auto` — não precisa do .env. "todos" = toda loja, como
    # antes. A TRIAGEM continua para todas as lojas: pôr outra loja no modo faz
    # as conversas dela aparecerem na hora (`humano.modos_da_caixa`).
    atendimento_humano_modos: str = ""
    # Envio AUTOMÁTICO. Só vale para canal em modo `auto` e categoria liberada
    # nele — os três precisam concordar.
    atendimento_auto_ativo: bool = False
    # A NF pelo agente SOZINHA nas lojas no automático (28/10/2026, OK do Eduardo;
    # `services/atendimento/nf_automatica.py`). Desligada, a NF fica com a pessoa
    # (o "Anexar a NF" do cartão da sugestão).
    atendimento_nf_automatica: bool = True
    # MENSAGENS AUTOMÁTICAS (05/10/2026, docs/atendimento-automacoes.md): o
    # motor que recria no DaVinci as automações que o Duoke manda hoje (menu
    # e respostas das opções, "aguarde", convite para seguir, "ficou alguma
    # dúvida", pedido recebido, entregue, pós-conclusão). Começa em MODO SECO:
    # registra o que mandaria, para quem e quando, e compara com o que o Duoke
    # mandou de verdade — nada sai.
    #   • `atendimento_automacoes_ativa`: o cron `atendimento_automacoes` roda
    #     (descobre, decide, registra e compara). Também exige a leitura
    #     (`atendimento_leitura_ativa`). Desligado = nada é simulado.
    #   • `atendimento_automacoes_envio`: sem ela, NENHUMA regra envia — a regra
    #     em `enviar` vira simulação com o motivo `envio_desligado`, e a tela
    #     recusa pôr regra em `enviar`. Mesmo ligada, a mensagem só sai com o
    #     interruptor geral `atendimento_envio_ativo` (o FREIO ÚNICO: desligado,
    #     nada sai pelo DaVinci — pessoa, IA ou automação) e a regra da loja em
    #     `enviar`. O modo `observar` do canal NÃO segura as automáticas: a
    #     equipe segue respondendo pelo Duoke enquanto elas saem por aqui.
    #   • `atendimento_automacoes_teto_dia`: teto de mensagens automáticas por
    #     loja e por família (as que respondem conversa × as do pedido), em
    #     24 h corridas. No modo seco, passar dele vira diferença combinada.
    #   • `atendimento_automacoes_shopee_auto_reply`: o teste de permissão do
    #     `send_autoreply_message` passou (só com o OK do Eduardo). As campanhas
    #     da Shopee (pedido recebido, entregue, pós-conclusão, convite e "ficou
    #     alguma dúvida") só vão para `enviar` com ela E com o envio por resposta
    #     automática no adaptador (`enviar_parte(auto_reply=True)` em
    #     `services/atendimento/shopee.py`, que manda pelo
    #     `send_autoreply_message` — existe desde 05/10/2026; com a chave
    #     desligada, elas não saem). Nunca saem como mensagem normal: ela
    #     conta como resposta da loja e entra no limite de mensagens por
    #     comprador da Shopee (a FAQ do Chat API proíbe "proactive order
    #     updates" — ver `shopee_mensagens_comprador`).
    atendimento_automacoes_ativa: bool = False
    atendimento_automacoes_envio: bool = False
    atendimento_automacoes_teto_dia: int = 400
    # A VIRADA do agente (13/11/2026, o Eduardo): todas as lojas vão para o automático do
    # agente; as automáticas de RESPOSTA acabam (menu, opções, "aguarde" — no automático
    # elas já não saem) e as de EVENTO que chamam o cliente FICAM: não pago com cupom
    # ("carrinho"), entregue, convite para seguir a loja, "ficou alguma dúvida?" e o chat da
    # avaliação (o brinde e o lembrete já saíam). 23/11/2026: o pedido recebido e a
    # pós-conclusão também ficam (`automacoes_catalogo.TIPOS_SEGUEM_NO_AUTOMATICO`). Ligar
    # junto com a virada; desligada, nada muda.
    atendimento_automacoes_eventos_no_auto: bool = False
    # A RÉGUA mede só a partir daqui (ISO 8601; vazio = os últimos 30 dias). 13/11/2026, a
    # virada: só o agente novo (Opus + banco, desde 2026-11-13T13:49:00+00:00) — o resultado
    # do agente antigo não segura o novo.
    atendimento_regua_desde: str = ""
    # O PORTÃO DO BANCO ("sem_banco": só sai sozinho com resposta do banco do mesmo tipo no
    # pacote). 13/11/2026: DESLIGADO — no teste da virada ele segurou 11 de 40 respostas de
    # assuntos que já saíam sozinhos (o pacote nem sempre traz o banco do mesmo tipo). O
    # código fica; ligar só com o dono.
    atendimento_portao_banco: bool = False
    atendimento_automacoes_shopee_auto_reply: bool = False
    # O brinde do pedido não pago no TikTok (05/11/2026):
    #   • `atendimento_tiktok_nao_pagos_ativa`: a rodada `atendimento_tiktok_nao_pagos`
    #     lê os não pagos das lojas com a regra ligada (GETs/busca, nenhuma mensagem).
    #   • `atendimento_tiktok_criar_conversa`: abre conversa com quem nunca falou com a
    #     loja (POST da Customer Service API). Fica desligada até o dono decidir: a
    #     política do TikTok proíbe marketing não solicitado, e só um envio real diz se o
    #     pedido não pago conta como critério (erro 45109003).
    atendimento_tiktok_nao_pagos_ativa: bool = False
    atendimento_tiktok_criar_conversa: bool = False
    # O BRINDE AUTOMÁTICO (07/12/2026, o dono: "se a compra foi feita daí já altera no pedidos
    # aqui do DaVinci e Bling adicionando já o chaveiro … alteração agora é automática pelo
    # sistema"): o cron `atendimento_brinde_auto` põe o brinde no pedido da oferta assim que
    # ele chega pago ao espelho do Bling (`services/atendimento/brinde_auto.py`), pelos mesmos
    # passos e travas do botão. Em 30 dias, 8 de 12 ofertas pagas ficaram sem o brinde porque
    # ninguém clicou em 12 h. LIGADO de fábrica (é o pedido do dono); `false` volta a depender
    # só do botão (ATENDIMENTO_BRINDE_AUTO=false).
    atendimento_brinde_auto: bool = True
    # O brinde entra no pedido pelo DaVinci (11/12/2026, o Marco: "alterar tem que alterar no
    # DaVinci e mostrar que alterou, não tem mais Bling"): o item fica em `pedido_item_local`, o
    # espelho do pedido o mantém e o Estoque reserva por ele. True volta ao PUT no pedido do Bling
    # (o caminho de antes, que o Bling recusa no pedido de código sem armazém).
    atendimento_brinde_pelo_bling: bool = False
    # O "Incluir" do painel do pedido entra pelo DaVinci (11/12/2026, o Marco: "tem que adicionar
    # e entrar se tiver no estoque"): o item fica em `pedido_item_local` com o código SEM o
    # armazém, o saldo é o do Estoque do DaVinci e a reserva do Estoque escolhe o armazém. True
    # volta ao PUT no pedido do Bling (o caminho de antes, que o Bling recusa: "Não é possível
    # integrar o estoque…"). A mesma chave vale para o "Alterar" e a lixeira dos produtos vendidos
    # (`pedido_ajuste_local`, migration 0616): False = a mudança fica só no DaVinci.
    pedidos_incluir_pelo_bling: bool = False

    # Sugestões de TROCA DE PRODUTO no pedido em "Aguardando Cancelamento" por
    # falta de estoque (item 4, fase 4b, 05/10/2026): o painel do pedido e a
    # lista Ag. cancelamento mostram até 3 produtos parecidos com estoque no
    # DaVinci e o texto da oferta para copiar (services/atendimento/
    # troca_sugestoes.py). SÓ LEITURA: nada vai ao Bling (o botão Trocar é a
    # 4c). Desligado = o painel não traz `sugestoes_troca`.
    atendimento_troca_sugestoes_ativa: bool = False
    # O NOSSO custo pode subir até isto (%) nos níveis 1 e 2 — o cliente paga o
    # mesmo (regra do Eduardo: outra cor do mesmo modelo primeiro; outro modelo
    # com a mesma especificação só se o custo subir no máximo 5%).
    atendimento_troca_teto_custo_pct: float = 5.0
    # Piso do custo no nível 2 (%): bem mais barato é rebaixar o produto do
    # comprador (ex.: F109S → G1 a −12%).
    atendimento_troca_piso_nivel2_pct: float = -10.0
    # O BOTÃO de troca (item 4, fase 4c, 07/10/2026): troca o item do pedido
    # em 83955 por falta de estoque no Bling (PUT dos itens) e devolve o
    # pedido para Em aberto (83955 → 9 → 6), com a Margem aprovada por quem
    # clicou (services/atendimento/troca.py). Desligado = as rotas respondem
    # 409 `troca_desligada`. A primeira troca é acompanhada pelo dono: nasce
    # desligado E com a lista piloto.
    atendimento_troca_ativa: bool = False
    # Piloto: nº do Bling separados por vírgula. Preenchida, SÓ esses pedidos
    # podem ser trocados (pela pessoa e pelo robô); vazia = todos.
    atendimento_troca_pedidos: str = ""
    # Recusa a troca se o prazo de envio na plataforma vence em menos disto (h).
    atendimento_troca_folga_prazo_horas: float = 2.0
    # A prova do aceite (a mensagem do cliente ou a resposta colada do Duoke)
    # vale até isto (dias).
    atendimento_troca_aceite_max_dias: int = 7
    # O nível 0 (o MESMO produto em outro lote, ex. dg053.ci → dg053.sp) troca
    # SOZINHO, sem aceite do cliente, como o robô de lote — mas só com esta
    # chave E `atendimento_troca_ativa` ligadas, e respeitando o piloto
    # (Eduardo, 07/10/2026). Níveis 1 e 2 sempre pedem o clique de pessoa.
    atendimento_troca_lote_auto: bool = False
    # A RESPOSTA DA DEVOLUÇÃO DO TIKTOK pelo DaVinci (18/11/2026, o dono: "se der
    # p eles responder a devolução por ali tbm" → tudo, inclusive o pacote):
    # aprovar/recusar o pedido e confirmar/recusar o pacote que voltou, no bloco
    # da devolução da aba Pedido (services/atendimento/devolucao_detalhe.py).
    # Desligado = a tela mostra os botões travados e a rota responde 409
    # `devolucao_acoes_desligadas`. Nasce desligado, como a troca: a primeira
    # resposta é acompanhada pelo dono. Ler o histórico não depende disto.
    atendimento_devolucao_acoes_ativa: bool = False
    # Aviso de conversa com prazo vencendo/vencido no sino dos administradores
    # (alerta ADM). M-20 (23/11/2026): era `atendimento_alerta_telegram` (ia ao
    # Telegram, desligado na produção); a variável velha é ignorada. Nasce
    # desligado, como antes: ligar é decisão do dono.
    atendimento_alerta_prazos: bool = False
    # SÓ LOCAL: o envio vai para um simulador que finge sucesso (externo_id
    # `sim:...`). É como se testa a tela de ponta a ponta sem escrever para
    # comprador nenhum. Nunca ligar em produção.
    atendimento_simulador: bool = False
    # SÓ LOCAL: plataformas (separadas por vírgula) que ESCAPAM do simulador
    # e saem de verdade — o `scripts.atendimento_local api --envio-real-amazon`
    # põe `amazon` para responder pela tela a um e-mail de teste real, com as
    # outras lojas ainda no simulador. Sem o simulador não muda nada (tudo já
    # sai de verdade); com o simulador em produção o envio é recusado do mesmo
    # jeito. Em produção fica vazia.
    atendimento_simulador_exceto: str = ""
    # Provedor do cérebro do atendimento. Vazio = usa o mesmo `llm_*` da DM;
    # separado para poder trocar de modelo (ou de conta, e de teto de gasto)
    # sem mexer no robô do Instagram.
    atendimento_llm_base_url: str = ""
    atendimento_llm_model: str = ""
    atendimento_llm_api_key: str = ""
    # AGENTE de atendimento (20/10/2026, decisão 2 do dono): o Claude (Haiku até
    # 23/10/2026, Sonnet 5.5 desde o item 5 da rodada "redondo") com ferramentas SÓ
    # DE LEITURA (anúncio, pedido, garantia, manual, respostas da equipe, troca, o
    # catálogo da loja) no lugar da IA de uma chamada, CANAL POR
    # CANAL. Roda num canal só com os três juntos
    # (`services/atendimento/agente_config.agente_ligado`):
    #   • `atendimento_agente_ativo` — o interruptor geral. Nasce LIGADO de
    #     propósito: sem chave Claude nada roda, e é o botão do canal que
    #     decide (desligar aqui volta tudo ao legado sem deploy);
    #   • a chave Claude: `atendimento_agente_api_key` ou, se ela não for
    #     `sk-ant-`, a `atendimento_llm_api_key` quando for `sk-ant-` — nunca
    #     a do Groq. Sem chave = legado em todos os canais, sem mudança;
    #   • `atendimento_canais.agente` — o botão "Agente (Claude)" da tela de
    #     canais (só admin). NÃO há lista de canais aqui: é a coluna.
    # O que sai sozinho também é do canal (`auto_categorias` e
    # `auto_orientacao`), não daqui.
    atendimento_agente_ativo: bool = True
    # O banco de respostas (13/11/2026, services/atendimento/banco_respostas.py): o cron
    # `atendimento_indexar_banco` (:38) enche `atendimento_respostas` com as respostas de
    # PESSOA, mascaradas. Só dado: não muda o agente. Desligado = o cron sai na hora.
    atendimento_banco_respostas_ativo: bool = True
    # O agente LÊ o banco de respostas no lugar dos `atendimento_pares` (13/11/2026): os
    # exemplos da equipe do pacote e da ferramenta vêm de `atendimento_respostas`. Desligado
    # até o teste com o Eduardo (o eval liga só no processo dele: `rodar --le-banco`).
    atendimento_agente_le_banco: bool = False
    # O juiz da edição (13/11/2026, services/atendimento/juiz_edicao.py): o cron
    # `atendimento_julgar_edicoes` (:28 e :58) julga cada decisão da pessoa sobre o rascunho
    # (forma × conteúdo) — a base da régua do envio sozinho. Usa o modelo do agente e o
    # teto do dia dele. Desligado = o cron sai na hora.
    atendimento_juiz_ativo: bool = True
    # A régua por tipo (13/11/2026, services/atendimento/regua.py): depois do juiz, o mesmo
    # cron refaz o retrato `atendimento_regua` (sempre) e, com esta chave, escreve nas listas
    # de cada canal no Automático (`auto_categorias`/`auto_agente`/`auto_orientacao`) os
    # tipos com 80% de aprovação da equipe (90% nos sensíveis). Desligada até o OK do Eduardo.
    atendimento_regua_ativa: bool = False
    atendimento_agente_api_key: str = ""
    # Item 5 da rodada "redondo" (23/10/2026, decisão do dono: "troca para o Sonnet";
    # eval cego de 23/10, 20 turnos reais da Shopee: o Sonnet 5.5 melhor em 9, o Haiku
    # em 5, 6 empates). O Sonnet 5.5 pensa sozinho (raciocínio adaptativo, o padrão):
    # NUNCA mandar `thinking` {"type": "disabled"} (dá 400 nele) nem `temperature`,
    # `top_p` ou `top_k`; o esforço vai em `output_config.effort`. O VERIFICADOR
    # continua no Haiku 5.5 (`agente.verificador.MODELO`, fixo no código). Voltar ao
    # Haiku é só `ATENDIMENTO_AGENTE_MODELO=claude-haiku-5-5` no .env (e os tetos).
    # 13/11/2026 (o dono, "opus com 50 dol"): o Opus 5.5. No eval cego com o banco de
    # respostas (40 conversas reais, nota sem saber o modelo) empatou com o Sonnet em
    # "mandaria sem editar" (62% × 65%), não teve erro grave (o Sonnet teve 1, numa
    # disputa) e foi melhor em reembolso; custa ~US$ 0,07 por resposta (o Sonnet, 0,033).
    atendimento_agente_modelo: str = "claude-opus-5-5"
    # low | medium | high — o eval decide; `medium` (o eval S1) é o ponto de partida
    # do Sonnet 5.5 para várias ferramentas por resposta.
    atendimento_agente_effort: str = "medium"
    # Requisições ao modelo por resposta (o `max_iterations` do tool runner). Rodada
    # "fechar o eval" (23/10/2026): 5 → 8 — no eval real do Sonnet 5.5 (27 turnos da
    # Shopee), 4 pararam no 5º pedido ainda consultando o manual, sem texto (pessoa). O
    # último pedido permitido vai SEM ferramentas (`tool_choice` none: o laço sempre fecha
    # com a Proposta) e a consulta repetida volta curta ("já consultado"). Custo: cada
    # pedido a mais lê o prefixo do cache (~US$ 0,01 no Sonnet); o prazo (60 s) e os
    # tetos em dólar continuam valendo.
    atendimento_agente_max_turnos: int = 8
    # Prazo COOPERATIVO por conversa (s), conferido entre um turno e outro. Item 5
    # (23/10/2026): 45 → 60 — o Sonnet pensa antes de quase toda resposta e o COMO
    # PENSAR do bloco 2 o manda pesquisar (anúncio, catálogo, equipe); a rodada do cron
    # continua limitando (`ia.AGENTE_FIM_DO_LACO_S`), e o "Sugerir" também
    # (`ia.PRAZO_SUGERIR_COOPERATIVO_S`).
    atendimento_agente_prazo_s: int = 60
    # Teto de gasto (US$, pelo `usage` real, somado no Redis): por dia (fuso
    # de São Paulo; o replay/eval tem o dia deles desde 28/10/2026) e por conversa. Estourou: a conversa
    # fica sem rascunho e a Caixa Humano a pega. Item 5 (23/10/2026): o Sonnet custa
    # ~US$ 0,035 por resposta (frio, com o cache gravado, 0,09–0,11) — o da conversa
    # 0,05 → 0,50 (várias rodadas numa conversa) e o do dia 5 → 10. 28/10/2026 (o
    # dono, "mude pra 30 dol"): 10 → 30 — o "Sugerir" de toda a equipe passou para o
    # agente (o legado da Groq saiu) e soma no mesmo dia do automático. 13/11/2026 (o
    # dono, "opus com 50 dol"): 30 → 50 com o Opus (~2× o Sonnet por resposta).
    atendimento_agente_teto_usd_dia: float = 50.0
    atendimento_agente_teto_usd_conversa: float = 0.50
    # O dia dos TESTES (o replay da noite, o eval e a calibração) é outro (o dono,
    # 28/10/2026: em 27/10 o eval comeu o dia único e o agente ao vivo parou às 13:06):
    # o gasto deles nunca tira o do agente ao vivo (`agente.custo.CHAVE_DIA_REPLAY`).
    atendimento_agente_teto_usd_dia_replay: float = 20.0
    # O VERIFICADOR semântico do agente (20/10/2026,
    # `services/atendimento/agente/verificador.py`): depois das checagens de
    # frase, UMA requisição ao Haiku 5.5 (sem ferramentas, mesmo teto em
    # dólar) confere o rascunho que poderia sair sozinho. OBRIGATÓRIO para o
    # envio sozinho do agente: `false` = nenhum rascunho do agente sai
    # sozinho (vai para pessoa). O copiloto e o "Sugerir" não o chamam.
    atendimento_agente_verificador: bool = True
    # O MODELO do verificador (16/11/2026, o Eduardo: "se tiver que trocar o Haiku pelo Sonnet,
    # faça"): vazio = o do código (`agente.verificador.MODELO`, Haiku 5.5). O teste de 16/11 (129
    # conversas, os dois nos mesmos rascunhos): o Haiku liberou 32 de 70, o Sonnet 38 — 29% → 34%
    # saindo sozinho —, e nos 12 em que discordaram o Sonnet acertou a maioria; ~US$ 0,02 a
    # conferência (o Haiku, ~US$ 0,001). Voltar ao Haiku: ATENDIMENTO_VERIFICADOR_MODELO=claude-haiku-5-5.
    atendimento_verificador_modelo: str = "claude-sonnet-5-5"
    # Só o PERIGOSO segura (16/11/2026, o Eduardo: "sim, vamos tentar"): sem o "ok" do verificador,
    # o rascunho segura só com a marca perigosa (promete ação da equipe, nega direito ou garantia,
    # contradiz a restrição de região, manda resolver fora da plataforma, revela dado interno), o
    # "não liberou" e a afirmação sem lastro sobre o PEDIDO; a afirmação de produto ou de política
    # e o "não responde" SAEM com a ressalva, e a Revisão do dia mostra todas. Voltar ao de antes
    # (todo "não" vai para pessoa): ATENDIMENTO_VERIFICADOR_SO_PERIGOSO=false.
    atendimento_verificador_so_perigoso: bool = True
    # Solta pela equipe (04/12/2026, o Eduardo: "tire essas travas precisa de pessoa"; "temos que
    # tirar e nunca adicionar novas travas"): só solta. Com o "só o perigoso segura" ligado, o "não"
    # do verificador só de afirmação sem lastro ou de "não responde" (sem marca perigosa, sem perigo
    # no motivo nem no texto, sem afirmação sobre o pedido) sai com a ressalva sem a resposta da
    # equipe citada, quando o assunto do rascunho (produto, cortesia ou pedido) é um que a equipe da
    # loja aprova na régua (pela loja ou pela equipe; pela plataforma, só a cortesia) e a 1ª camada
    # só deu aviso de produto (`verificador.solta_pela_equipe`). Voltar ao de antes:
    # ATENDIMENTO_VERIFICADOR_SOLTA_PELA_EQUIPE=false.
    atendimento_verificador_solta_pela_equipe: bool = True
    # A 2ª chance do agente (04/12/2026, o Eduardo: "eu quero no mínimo 50% de envios sozinhos"):
    # só solta. O "não" do verificador só de afirmação sem lastro ou de "não responde" que nada
    # soltou volta ao agente com a reclamação, UMA vez; a resposta nova passa pela 1ª camada e
    # pelo verificador e sai só com o "ok" (`agente._segunda_chance`). Sem o "ok", o rascunho de
    # antes fica como estava. Custa uma rodada do agente e uma do verificador a mais nesses
    # rascunhos (~US$ 0,065 cada, ~26 por dia = ~US$ 1,70/dia). "desligada" | "sombra" (tenta e
    # só grava o que sairia em `fatos.agente.segunda_chance`; nada sai diferente) | "ligada".
    # Entra na SOMBRA: mede em produção o que a 2ª chance mandaria, contra o que a equipe mandou,
    # antes de mandar de verdade (os testes fixam "desligada" no conftest).
    # 15/12/2026 (o Marco: "meta de 60%"): LIGADA. Em 14 dias de sombra, 51 das 171 tentativas
    # sairiam (30%), e das lidas contra a resposta da equipe 7 em 8 estavam boas. Voltar à sombra:
    # ATENDIMENTO_AGENTE_SEGUNDA_CHANCE=sombra.
    atendimento_agente_segunda_chance: str = "ligada"
    # A LIBERAÇÃO de 15/12/2026 (o Marco: "tiremos a grande maioria das travas, quase todas, e
    # fazemos o juiz aceitar tudo quase — temos que chegar a pelo menos 60% de envio automático";
    # "mesmo se não estiver tão certo, faz aprovar mesmo assim, bem mais flexível"). Medido em 14
    # dias (2.693 turnos): 41,8% saíam sozinhos; o juiz segurava 15,8%, a ação de pessoa 16,5%, o
    # assunto fora das listas do canal 8,4%, a devolução ou o chamado aberto 2,5% e outras regras
    # 4,5%. Com a chave ligada, no automático do agente:
    #  - a ação de pessoa não segura mais a resposta: ela SAI e a conversa continua marcada para a
    #    equipe na Caixa Humano com a ação (`contexto.ACOES_QUE_O_SOLTO_SOLTA`) — menos o texto com
    #    cara de instrução, Procon/Justiça/golpe/ofensa, o arquivo da NF (que tem o caminho dele)
    #    e o pedido em Ag. cancelamento;
    #  - das regras da 1ª camada só segura o perigoso (`checagens.DURAS_NO_SOLTO`: Pix e dados
    #    bancários, resultado prometido, caminho fora da plataforma, dado interno, região
    #    contrariada, o destino do pedido em Ag. cancelamento, contradizer a equipe, recusa de
    #    direito, confiança abaixo de 0,50) e o bloqueio do validador; o resto avisa (também o
    #    que vem na caixa sem o dado, a tela quebrada e a compra nova no defeito — o Marco, na
    #    mesma tarde: "tire tudo quase, deixe ele passar tudo quase");
    #  - o "não" do juiz só segura com marca perigosa (nega direito ou garantia, região, fora da
    #    plataforma, dado interno) ou com dinheiro, ameaça ou tom no motivo — a afirmação sem
    #    lastro, o "não responde" e o "não liberou" saem com a ressalva (a Revisão do dia mostra
    #    todas); a promessa de ação da equipe ("vamos verificar e retornamos") também sai, e a
    #    conversa fica marcada para a pessoa cumprir ("Falta o dado para responder");
    #  - o assunto fora das listas do canal não segura (a reclamação forte continua de pessoa);
    #  - a devolução, o chamado e a reclamação abertos não seguram: a resposta sai e a conversa
    #    continua na Caixa Humano.
    # As guardas do turno (o cliente escreveu de novo, a pessoa respondeu, a pausa humana, o
    # gatilho antigo, a conversa fechada, a mediação aberta no ML) não mudam.
    # O risco aceito (430 rascunhos presos lidos contra a resposta da equipe): do que passa a
    # sair, perto de metade está bom, um terço é fraco (não resolve) e 1 em 6 está errado.
    # Voltar ao de antes, sem deploy de código: ATENDIMENTO_AGENTE_SOLTO=false.
    atendimento_agente_solto: bool = True
    # Conferência do motivo da devolução antes de a disputa sair (16/11/2026, o dono:
    # "será que o painel consegue analisar o real motivo antes de abrir chamado?" e
    # "se não bate, segurar e perguntar"). Usa a chave do agente do atendimento; sem a
    # chave, a disputa sai como sempre saiu. Desligar: DEVOLUCAO_CONFERENCIA_LIGADA=false.
    devolucao_conferencia_ligada: bool = True
    devolucao_conferencia_modelo: str = "claude-opus-5-5"
    # Fraude automática (16/11/2026, services/devolucao_fraude_auto): o só reembolso
    # da TikTok/Shopee pede o vídeo da embalagem sozinho e, quando ele chega, lança
    # "Não devolvido" e a resposta sai pela API. ligado | so_video | desligado.
    devolucao_fraude_auto: str = "ligado"
    # Só no processo do eval (`scripts.agente_eval.rodar --verificador`): o verificador roda no
    # replay (como ao vivo) e, com o modelo de SOMBRA, roda de novo com ele e grava o veredito ao
    # lado, sem decidir — a comparação dos dois modelos nas mesmas respostas.
    atendimento_verificador_no_replay: bool = False
    atendimento_verificador_sombra: str = ""
    # Item 32 da auditoria ao vivo (22/10/2026, 3c): a devolução já aberta na Shopee
    # ("Em andamento") ou no TikTok ("Esperando o comprador enviar") sem nada para a
    # loja decidir, com o cliente só perguntando o andamento ou o prazo do reembolso,
    # deixa de ser pessoa no agente (`agente.acao_pessoa.devolucao_de_rotina`).
    # LIGADA com o OK do dono (22/10/2026: "se a devolução de rotina fizer sentido pros
    # contextos pode sim"); `false` = a régua de antes (toda devolução aberta é
    # pessoa). O legado não lê.
    atendimento_agente_devolucao_rotina: bool = True
    # D1 (decisão do dono, 23/10/2026 ~12:40): "responde e marca" — com a devolução/
    # reclamação ABERTA na plataforma (Shopee/TikTok) e o turno só informativo, a resposta
    # do agente pode sair sozinha e a conversa CONTINUA na Caixa Humano com a ação
    # (aprovar/recusar na Central do Vendedor): `agente.acao_pessoa.responde_e_marca_do_turno`
    # e `atendimento_conversas.dados.humano_pos_envio`. `false` = a régua de antes (toda
    # devolução aberta vai inteira para pessoa). O legado não lê.
    atendimento_agente_responde_e_marca: bool = True
    # Itens 7, 9 e 10 da análise de 31/10–02/11 (o dono, 03/11/2026: "aplique as
    # correções"): o Abrir chamado (entrega) e o Ag. cancelamento viram ETIQUETA (a resposta
    # informativa sai e a conversa fica na Caixa Humano com o rótulo), a evidência pedida
    # ganha o recibo na hora (no topo da Caixa Humano), e o D1 vale também na disputa e no
    # defeito que só repete o motivo da devolução aberta. `false` = a régua de antes. O
    # legado não lê.
    atendimento_agente_etiquetas_pos_envio: bool = True
    # O replay noturno (sombra): refaz os gatilhos do dia anterior e grava só
    # em `atendimento_agente_replay`, nunca na caixa. Plataformas separadas
    # por vírgula.
    atendimento_agente_replay: bool = False
    atendimento_agente_replay_plataformas: str = "shopee"
    # O instantâneo das páginas de PRODUTO dos sites da marca (Uranyx,
    # Charlots) em `atendimento_site_produtos`: cron de madrugada, só GET
    # (o dono aprovou os sites como fonte em 20/10/2026). Desligado = o
    # agente fica só com o anúncio e o cadastro.
    atendimento_sites_marca_ativo: bool = True
    # Em quais modos de canal o cron da IA escreve sugestão (lista separada
    # por vírgula). Padrão só `copiloto,auto`: ligar a IA para as 1–2 lojas
    # piloto (postas em copiloto na tela Lojas e modo) não gasta token com as
    # ~35 lojas em `observar`. Para ler "o que a IA TERIA dito" nas lojas que
    # o Duoke responde, acrescente `observar`. O botão "Sugerir" da tela vale
    # em qualquer modo.
    atendimento_ia_modos: str = "copiloto,auto"
    # Teto de chamadas ao modelo por dia (fuso de São Paulo), só do cron:
    # freio de gasto para bug de fila ou primeira leitura de loja grande.
    # 0 = sem teto. Estimativa do plano: 200–500 mensagens/dia.
    atendimento_ia_teto_diario: int = 1000
    # Quantos canais leem ao mesmo tempo. Shopee e ML limitam por app; mais
    # que isso vira 429 e rodada mais lenta, não mais rápida.
    atendimento_sync_concorrencia: int = 4
    # Teto de conversas lidas por canal por rodada: a primeira rodada de uma
    # loja com meses de histórico não pode prender o worker. O resto vem nas
    # próximas (o cursor anda).
    atendimento_sync_max_conversas: int = 40
    # Amazon não tem API de leitura de mensagem de comprador: ela manda cada
    # mensagem para o e-mail cadastrado no Seller Central, e a resposta é um
    # e-mail de volta ao endereço de retransmissão, saindo do e-mail
    # AUTORIZADO. Leitura só com EXAMINE/BODY.PEEK (não marca como lido).
    # Host vazio = canal Amazon `desligado`. Senha é senha de app, no .env do
    # servidor — nunca em código nem em log.
    atendimento_amazon_imap_host: str = ""
    atendimento_amazon_imap_port: int = 993
    atendimento_amazon_imap_usuario: str = ""
    atendimento_amazon_imap_senha: str = ""
    atendimento_amazon_imap_pasta: str = "INBOX"
    atendimento_amazon_smtp_host: str = ""
    atendimento_amazon_smtp_port: int = 587
    # Login do SMTP. Vazios = os mesmos do IMAP (o caso comum: uma caixa só,
    # Gmail/Workspace/Zoho). Separados para o provedor que usa outra conta ou
    # outra senha de app para enviar. Senha só no .env do servidor.
    atendimento_amazon_smtp_usuario: str = ""
    atendimento_amazon_smtp_senha: str = ""
    # O e-mail autorizado em Seller Central → Mensagens → E-mails autorizados.
    # Resposta que sai de outro endereço a Amazon descarta sem avisar.
    atendimento_amazon_remetente: str = ""
    # Temu e AliExpress não têm API de chat: um robô no Mac mini mantém um
    # perfil do AdsPower por loja com o chat aberto, só ESCUTA o que a página
    # recebe e manda para /api/atendimento/robo/* (routers/atendimento_robo.py)
    # com `Authorization: Bearer <token>`. Vazio = endpoints DESLIGADOS (404):
    # nada entra. O mesmo valor vai no DAVINCI_ROBO_TOKEN do robô. Só no .env.
    atendimento_robo_token: str = ""
    # Sem pulso do robô há mais que isto (minutos), a loja aparece como
    # "leitura parada" na barra de lojas: o Seller Center continua recebendo,
    # só não chega aqui — ninguém pode achar que "não tem mensagem".
    atendimento_robo_parado_min: int = 5
    # Quem MEXE na caixa /atendimento enquanto ela é só observação: e-mails
    # de login separados por vírgula, e só entre os admins. Vazio = todo
    # admin. Fica no .env (não no código) para trocar sem deploy de código.
    # Até 07/10/2026 era quem VIA a caixa; desde então toda pessoa ativa vê
    # (só leitura, com "Sugerir" e 👍/👎) e só esta lista responde e muda
    # (services/atendimento/acesso.py).
    atendimento_usuarios: str = ""

    # Módulo "App Uranyx" (06/10/2026; contrato `conteudo-e-catalogo-v1.md`,
    # seção 6, no repositório app-uranyx): o DaVinci repassa /api/app-uranyx/*
    # para o painel da API do app (`{APP_URANYX_API_URL}/admin/*`) com o token
    # da equipe, que fica SÓ aqui no servidor — o navegador nunca o vê, e ele
    # nunca vai para log (SecretStr). Sem URL ou sem token = 503
    # `app_uranyx_indisponivel`. Dev: http://localhost:8020/api/app/v1.
    app_uranyx_api_url: str = ""
    app_uranyx_admin_token: SecretStr = SecretStr("")
    # Quem vê o módulo: e-mails de login separados por vírgula, só entre os
    # admins (Eduardo, 06/10/2026: thorfinn e heisenberg). Vazio = módulo
    # DESLIGADO para todo mundo — ao contrário do ATENDIMENTO_USUARIOS, em que
    # vazio libera todo admin.
    app_uranyx_usuarios: str = ""
    # DaVinci ERP (Marco, 18/11/2026): quem abre /erp, só entre os admins, e-mails
    # separados por vírgula. Vazio = a mesma lista do App Uranyx (hoje thorfinn e
    # heisenberg), para não depender de mexer no .env agora.
    erp_usuarios: str = ""
    # Endereço do serviço erp dentro da davinci_net (M-29, 24/11/2026): Cadastros › Produtos
    # pergunta a ele quantos produtos usam uma categoria/tag antes de excluir ou renomear.
    # Sem o serviço no ar, a exclusão de categoria fica recusada (não dá para conferir).
    erp_interno_url: str = "http://erp:8765"
    # Troca de autoridade (etapa 2): vazio = Bling. Preenchido = o ERP próprio responde no lugar
    # do Bling, com token fixo. Só muda com o OK do Eduardo, no .env do servidor.
    bling_api_base: str = ""
    bling_api_token: str = ""

    # Token M2M do executor de IMPORTAÇÃO DE NF (marionete AdsPower da Fase
    # 3a-4). Guarda os /nf-cadastro/agent/* (lease/result). Vazio = endpoints
    # FECHADOS (401). O executor local abre o AdsPower do faturador, loga no
    # Bling destino e importa a planilha avulsa. Set via NF_AGENT_TOKEN no
    # servidor E o mesmo valor no .env do executor pra ligar a integração.
    nf_agent_token: str = ""

    # Token M2M do serviço do Mac que aplica o IP de cada empresa no AdsPower
    # (a API do AdsPower só responde na máquina dele). Guarda
    # /api/agent/adspower/*. Vazio = FECHADO (401), e aí nada vai para o
    # AdsPower. Set via ADSPOWER_AGENT_TOKEN no servidor E o mesmo valor no
    # arquivo de token do serviço no Mac.
    adspower_agent_token: str = ""

    # Auto-enfileirador de NF (sweep): a cada tick varre pedidos Shopee/TikTok/Temu
    # "Em aberto" (situacao=6) de loja com faturador atribuído, confere o
    # estoque (saldo negativo → Aguardando Cancelamento) e enfileira a
    # importação avulsa sozinho — mesma cadeia do botão "Enfileirar" do
    # painel Faturamento. Desligado por default; ligar via
    # NF_AUTO_ENFILEIRAR=true no .env.
    nf_auto_enfileirar: bool = False

    # M-1009 (Prévia 177, 17/12/2026): o recado da nota ("Sem estoque — saldo negativo: …",
    # "restrição") é gravado no DaVinci (nf_faturamento.recado) e, com esta chave ligada (o
    # padrão), também nas Observações do pedido no Bling, como sempre. Desligada: só no DaVinci,
    # sem GET nem PUT do pedido (o 83955 não muda). Ninguém desliga nesta fase.
    nf_recado_nas_observacoes: bool = True

    # Libera ML/Amazon no sweep (dentro das janelas 10h/14h BRT). Desligado
    # por default — usuário quer testar supervisionado antes de ligar
    # ("nao e para ativar mercado livre ainda", 15/08). Ligar via
    # NF_AUTO_ML_AMAZON=true no .env.
    nf_auto_ml_amazon: bool = False

    # Libera SÓ o Mercado Livre no sweep (Eduardo, 15/09: "vamos ligar o
    # automático igual da Shopee" — só ML, Amazon continua fora). A
    # `nf_auto_ml_amazon` acima segue valendo como interruptor dos dois. Ligar
    # via NF_AUTO_ML=true no .env. Cada loja ML ainda precisa de faturador e
    # do horário da tela Lojas (agência); correios é contínuo.
    nf_auto_ml: bool = False

    # Temu no sweep, com as MESMAS regras da Shopee (Eduardo, 18/11: contínuo
    # 24/7, sem estoque → Aguardando Cancelamento com aviso, prioridade de
    # estoque). LIGADA por padrão — é chave de emergência, não de teste. O
    # avulso Temu manual parou de ser pedido no mesmo dia (NF em dobro).
    # PUBLICAR JUNTO com o casamento da etiqueta Anjun no lote + a declaração
    # da Temu (nf_etiqueta_lote / _declaracao_do_bling): sem ele a etiqueta
    # Temu some no passe em lote e o painel mostra 'erro' na etiqueta. Se este
    # código tiver de sair antes, publique com NF_AUTO_TEMU=false.
    # O QUE A CHAVE FAZ (e o que NÃO faz): NF_AUTO_TEMU=false só impede o sweep
    # de criar import NOVO da Temu. Vale depois de recriar o worker E a api
    # (backup do /opt/davinci/.env, depois `docker compose -f docker-compose.yml
    # -f docker-compose.prod.yml up -d worker api`, sem build). Os comandos
    # Temu que JÁ estão na fila (import, emitir_nf_upseller, imprimir_etiqueta)
    # seguem indo pra nuvem (a Temu fica no _PLATAFORMAS_PADRAO do lease) e o
    # recuperador segue devolvendo os 'failed' com attempts<3. Pra matar esses:
    # attempts=3 + marca no nf_faturamento — escrita no banco, só com o OK do
    # Eduardo.
    nf_auto_temu: bool = True

    # NF automática segura o pedido cujo CEP da ENTREGA (o que a loja ML/Shopee
    # diz, lido pelo shipment check — services/cep_loja) é diferente do CEP do
    # Bling (dono, 30/11/2026, pedido 311099: o cliente mudou o endereço na
    # loja e a NF sairia com o endereço velho). LIGADA por padrão — é chave de
    # emergência: NF_SEGURAR_CEP_LOJA=false volta ao de antes (a NF não olha o
    # CEP da loja). A leitura do CEP continua de qualquer jeito.
    nf_segurar_cep_loja: bool = True
    # Com a chave acima ligada: quantos minutos, NO MÍNIMO, o pedido ML/Shopee
    # recém-chegado espera o shipment check (de minuto em minuto) ler o CEP da
    # entrega antes da NF automática (services/cep_loja.conferir_nf). Própria
    # da conferência do CEP — a espera do Flex (`flex_espera_envio_min` / o
    # "pedido Flex no .sp" da tela) vira 0 quando o .sp é desligado, e a NF
    # sairia antes de o CEP ser lido (revisão de 30/11). Vale a maior das duas.
    # Termina antes quando o pedido ganha prazo de despacho ou CEP (1ª leitura).
    nf_cep_loja_espera_min: int = 10

    # M-277 (02/12/2026): de onde vem a DUIMP da nota, da etiqueta e do cinza do cadastro do
    # produto (services/nf_emissao_gerar.duimp_com_origem). As DUAS nascem DESLIGADAS (= a regra de
    # antes: a Importação primeiro). Sem botão na tela: a equipe liga no .env (o mesmo da api e dos
    # workers) as duas juntas ou só a de cima (M-284, item 10: a de baixo já tem o ok do dono),
    # no dia em que rodar a carga da M-273 de novo e a conferência
    # (GET /api/nf-cadastro/duimp/conferencia.xlsx) e só com a lista vazia ou com o ok do dono nela.
    # Desligar volta à regra de antes na hora (recriar api e workers).
    # O cinza e a dica do cadastro do produto seguem a chave: o GET de routers/produto_regras.py já
    # usa nf_emissao_gerar.duimp_do_cadastro (duimp_herdada, duimp_herdada_origem e
    # duimp_importacao).
    # NF_DUIMP_PRODUTO_PRIMEIRO: a DUIMP padrão do próprio produto (no kit, a do kit) vence a da
    # Importação; sem ela, a regra de antes.
    nf_duimp_produto_primeiro: bool = False
    # NF_DUIMP_KIT_PELAS_PECAS (só vale com a de cima): o kit sem DUIMP própria vai peça a peça
    # (a composição), cada peça pela regra do produto simples. Muda a decisão da M-74. M-284
    # (02/12/2026): o dono deu o ok ("se o produto for composto envie a duimp de todos os
    # produtos [...]"): as DUIMPs das peças num texto só, a igual uma vez, as diferentes com ", ".
    # Continua DESLIGADA ao publicar; liga com a de cima, nas mesmas condições (carga e
    # conferência). A etiqueta quebra na ", " a linha do kit que não cabe
    # (nf_etiqueta_transform._linhas_duimp).
    nf_duimp_kit_pelas_pecas: bool = False
    # M-406 (03/12/2026) — NF_DUIMP_SO_PRODUTO: a nota, a etiqueta e o cinza do cadastro leem a
    # DUIMP só do produto do Estoque (nf_emissao_gerar._duimp_so_produto), sem a Importação; a
    # última reserva segue sendo o texto do segmento. Nasceu DESLIGADA, sem botão, como as de cima
    # (LIGADA desde a M-516, abaixo).
    # Com ela ligada:
    #   - NF_DUIMP_PRODUTO_PRIMEIRO não é consultada e NF_DUIMP_KIT_PELAS_PECAS decide só o
    #     separador das peças do kit: desligada " | ", ligada ", " (M-284). Desligada, as duas
    #     valem como está escrito nelas;
    #   - quem lê as chaves da M-277 fora da nota, da etiqueta e do cadastro não muda: a coluna e o
    #     filtro DUIMP do Estoque (duimp_tem). O bloqueio da M-301/M-308 não lê chave nenhuma daqui;
    #   - a conferência (nf_duimp_conferencia) mostra o que ela muda na nota, ligada ou não (M-407);
    #   - a trava da troca de código (importacao_estoque.duimp_igual) compara sempre pela regra COM
    #     a Importação, ligada ou não;
    #   - na carga (produto_ncm_carga, "nota igual") a DUIMP nova mudaria a nota: a do código fica
    #     de fora e o relatório diz "DUIMP mudaria a nota" (o NCM segue);
    #   - falha ao ler a DUIMP ou a composição, ou nenhum produto com DUIMP no banco, não é "sem
    #     DUIMP": o pedido que depende dela não é emitido na passada (nf_emissao_gerar.
    #     DuimpNaoLidaError) e a etiqueta falha;
    #   - o kit sem "+" no código cuja composição ainda não veio do Bling (kit novo: o robô lê aos
    #     domingos) espera do mesmo jeito, até ela entrar ou alguém digitar a DUIMP no kit. Antes de
    #     ligar, ele aparece na conferência, na aba "Só o produto", sem texto ("Some").
    # M-516 (06/12/2026; dono: "O faturamento deve consultar essas informações na tabela de
    # estoque", e depois vão sair as colunas DUIMP e NCM da Importação): passa a nascer LIGADA, na
    # api e nos workers (o mesmo config). As duas da M-277 seguem desligadas (com esta ligada não
    # são consultadas; a "Kit pelas peças" desligada deixa o kit com " | ") e a regra antiga
    # continua no código: para voltar, NF_DUIMP_SO_PRODUTO=false no .env e recriar api e workers
    # (import_products.duimp continua guardada). Antes de publicar, a conferência do dia (aba
    # "Só o produto") só pode ter o dg111 (e os kits com ele) e "Só a vírgula do kit".
    nf_duimp_so_produto: bool = True

    # M-301 (02/12/2026): a falta de DUIMP (peça Novo) ou de NCM (toda peça) no produto do pedido
    # segura a nota (services/nf_falta_duimp_ncm; quem segura é o pedido M-302). Uma chave por
    # falta, em texto, no molde do modo do Flex (services/flex_config.modo):
    #   desligado  o padrão — e qualquer valor errado: a falta não conta e nada é consultado;
    #   observar   a falta só aparece no Painel da NF; ninguém é segurado;
    #   ativo      a falta segura o pedido (Em aberto, sem nota, sem etiqueta e fora da fila).
    # As DUAS nascem DESLIGADAS. Sem botão na tela: a equipe muda no .env (o mesmo da api e dos
    # workers) e recria api e workers. Ligar uma chave por vez e antes em "observar", com o ok do
    # dono na conferência do dia (GET /api/nf-cadastro/duimp-ncm/conferencia e .xlsx, só
    # administrador). Com menos de 300 produtos com NCM, a do NCM vale "desligado" (e avisa).
    # M-308: com menos de 300 códigos (sku_base) com DUIMP no produto, a da DUIMP (só ela) vale
    # "desligado" (log, conferência e, em "ativo", sino). A da DUIMP só sai de "desligado" depois
    # da carga da M-273 gravada, conferida pelo dono e refeita no dia, com os kits abrindo em
    # peças: em "ativo" antes disso, ela seguraria sozinha assim que a carga gravasse.
    nf_exigir_duimp: str = "desligado"
    nf_exigir_ncm: str = "desligado"

    # Conferência de estoque nos marketplaces (ML e Shopee): compara o que o
    # anúncio mostra com o que o DaVinci acha que devia mostrar. Ficou QUEBRADA
    # desde que nasceu (ImportError) — 12 rodadas por dia sem tocar em nada.
    # Consertada em 22/09/2026 e religada em modo SÓ RELATÓRIO: ligar a escrita
    # sem antes ver o tamanho do estrago empurraria estoque para centenas de
    # anúncios dessincronizados há meses. Set via DISCREPANCY_CHECK_COMMIT.
    discrepancy_check_commit: bool = False

    # Estoque somado por familia (Eduardo, 22/09/2026): o anuncio mostra o total
    # do MESMO produto em todos os lotes de venda, para nao zerar enquanto houver
    # peca em outro lote. Nao muda de onde a peca sai na venda — isso continua
    # sendo o lote do anuncio ou a prioridade.
    #   ativo     desligado por padrao; ligar so depois de conferir o ensaio.
    #   prefixos  limita a soma a certas linhas ("dg052,dg053,..." = so o A17);
    #             vazio = todas as familias.
    #   minimo    piso de seguranca: somar faz TODOS os anuncios da familia
    #             mostrarem o mesmo numero, entao 1 peca em 14 anuncios vira a
    #             mesma peca oferecida 14 vezes. Abaixo do piso nao soma.
    estoque_familia_ativo: bool = False
    estoque_familia_prefixos: str = ""
    estoque_familia_minimo: int = 5
    # O outro lado da soma: se o anuncio promete o total de todos os lotes, a
    # venda precisa saber sair de qualquer um deles. Com isto ligado, o robo de
    # prioridade procura um lote irmao com peca quando o lote da prioridade (ou
    # o proprio lote do anuncio) esta vazio. So vale nas linhas em que a soma
    # esta ligada.
    estoque_familia_redireciona: bool = False

    # M-465: a varredura das 10h apaga os anúncios inativos da base
    # (services/anuncios_inativos). Nasce DESLIGADA: só com o ok do dono.
    # Set via ANUNCIOS_INATIVOS_APAGAR no .env.
    anuncios_inativos_apagar: bool = False

    # M-814 (13/12/2026): o vínculo automático também casa o código do anúncio SEM a tag
    # (dg1010.pi → o produto dg1010, ativo e sem tag; kit dg110.pi+a001.pi → o kit dg110+a001
    # que já existe), só em anúncio ATIVO na loja e ainda sem vínculo (services/vinculo_sem_tag).
    # Nasce DESLIGADA: desligada, o vínculo é só pelo código exato, como antes. Só ligar com o OK
    # do Eduardo: todo vínculo novo recebe o Estoque de venda do DaVinci em ~1 min.
    # Set via ANUNCIOS_VINCULO_SEM_TAG no .env.
    anuncios_vinculo_sem_tag: bool = False

    # M-549 (06/12/2026): a regra da queima de estoque (services/vendas_queima, a cada 5 min no
    # worker, logo antes do acerto das linhas da tela Vendas): o número de categoria de venda que
    # não obedece à margem mínima com o Disponível do ERP ≤ 0 tem o Vendas desligado pelo sistema,
    # e religado quando volta peça (só o que ela desligou). Nasce LIGADA (pedido do dono). Desliga
    # com VENDAS_QUEIMA_ESTOQUE=false no .env (refazer o worker): nada mais é desligado nem
    # religado; o que já está desligado fica como está, com a marca.
    vendas_queima_estoque: bool = True

    # M-636 (08/12/2026): no mesmo ciclo, depois da queima (services/estoque_queima_excluir): o
    # número de categoria de venda que não obedece à margem mínima, com Vendas = Não e Físico e
    # Reservado 0 em todos os códigos, é excluído do Estoque › Produtos pelo comando da lixeira
    # (product.delete no ERP; no máximo 20 códigos por rodada); o excluído em que entra peça volta
    # (product.restore + Ativo). Só vale com a vendas_queima_estoque ligada. Nasce LIGADA (pedido
    # do dono). Desliga com ESTOQUE_QUEIMA_EXCLUIR=false no .env (refazer o worker): nada mais é
    # excluído nem restaurado; o que já saiu fica como está.
    estoque_queima_excluir: bool = True

    # M-584 (07/12/2026): o Produto modelo sai da regra da linha da tela Vendas (mesma Descrição,
    # Condição, Custo e Categoria de venda = uma linha, mesmo com modelos diferentes); a linha que
    # fica é a de mais números (empate: mesma Condição e Categoria, depois a mais antiga); a linha
    # que perde e tem todos os códigos em linhas que ficam sai mesmo protegida (services/pricing/
    # linhas_do_cadastro, `agrupar(sem_modelo=…)` e `planejar(juntar=…)`). Nasceu desligada;
    # LIGADA em 07/12/2026 com o ok do dono (M-614/M-620), pelo padrão aqui (não pelo .env).
    # Desligar: padrão False (ou VENDAS_LINHAS_SEM_PRODUTO_MODELO=false no .env, que vence o
    # padrão), recriar a API e TODOS os workers juntos e rodar o acerto — ele reativa o mesmo id
    # (um worker com o valor antigo desfaz o que o outro faz). Cada processo escreve no log, ao
    # subir, o valor lido (`vendas_linhas_sem_produto_modelo` em `startup` e `worker_startup`).
    vendas_linhas_sem_produto_modelo: bool = True
    # M-617 item 3 (07/12/2026): a rede de segurança do acerto de 5 min — a linha (mesmo protegida:
    # anúncio ativo, preço fixado, cartão da Conferência, margem própria) cujos códigos estão TODOS
    # "deleted" no cadastro do ERP sai, com o Histórico "desativada: produto excluído na tabela de
    # produtos (…)". Código que falta no CSV não conta (a linha continua protegida). Ligada junto
    # com a limpeza única das linhas de hoje (item 5, scripts/vendas_excluidos_limpeza_m617.py),
    # simulada antes na produção: saíam só as 11 esperadas. Desligar: padrão False (ou
    # VENDAS_LINHAS_REDE_PRODUTO_EXCLUIDO=false no .env), recriando a API e TODOS os workers.
    vendas_linhas_rede_produto_excluido: bool = True

    # 07/12/2026 (M-618): o produto excluído no cadastro do ERP (lixeira do Estoque › Produtos
    # ou API, product.delete) fica "E" na cópia products logo depois (services/
    # produto_excluido_copia, `marcar_na_copia`, chamada pela M-617 depois de cada exclusão) — e
    # "E" publica 0 em todos os anúncios do produto (estoque_familia.saldo_publicavel). Nasce
    # DESLIGADA: a função só simula e escreve no log o que faria. A limpeza única dos que já estão
    # excluídos é o script scripts/produtos_excluidos_copia_m618 (--simular, o padrão; só grava
    # com --gravar). A trava que impede a leitura diária e a sincronização de trocar esse "E" por
    # "A" ou "I" vale sempre (não depende desta chave). 07/12/2026 (M-618, revisão): ligada, a
    # rede de segurança (cron de 1 h no worker default, `produtos_excluidos_copia_rede`) marca o
    # que a parte da M-617 não marcou — e, na 1ª volta depois de ligar, TODOS os excluídos do
    # cadastro que ainda não são "E" (o mesmo que o --gravar do script: ver a simulação antes de
    # ligar; ligar já faz a limpeza). Ligar: COPIA_MARCA_EXCLUIDO_DO_ERP=true
    # no .env (ou o padrão aqui) e recriar a API e os workers; cada processo escreve no log, ao
    # subir, o valor lido (`copia_marca_excluido_do_erp` em `startup` e `worker_startup`).
    copia_marca_excluido_do_erp: bool = False

    # 08/12/2026 (M-616 item 7): a rede de segurança dos vínculos de produto excluído — depois
    # da varredura das 10h, todo vínculo de marketplace que ainda aponte para produto "deleted"
    # no cadastro do ERP é desfeito pela mesma função da exclusão (o anúncio com estoque recebe 0
    # antes; services/vinculo_manual.rede_produto_excluido). Nasce DESLIGADA: LIGAR já faz, na 1ª
    # varredura, a limpeza de todos os que hoje apontam para excluído (ver antes a simulação:
    # scripts/vinculos_excluidos_limpeza_m616, que só grava com --gravar). A exclusão de cada
    # produto (o vigia, produtos_excluidos.vinculos) NÃO depende desta chave. Ligar:
    # VINCULOS_REDE_PRODUTO_EXCLUIDO=true no .env (ou o padrão aqui) e recriar os workers.
    vinculos_rede_produto_excluido: bool = False

    # Prioridade de estoque: como o robô troca o SKU do pedido no Bling.
    # False (hoje) = EDITA o item; o Bling guarda a composição antiga colada
    # nesse item e baixa o kit velho, por isso o robô compensa com POST
    # /estoques. True = SUBSTITUI o item (tira o antigo, põe um novo sem id)
    # pra o Bling refazer a composição e baixar o kit certo sozinho — aí a
    # compensação é desligada. Set via PRIORIDADE_SUBSTITUI_ITEM no .env.
    prioridade_substitui_item: bool = False
    # Pedido num estoque só (Vinicius, 23/09/2026): pedido com itens em
    # estoques diferentes (dg054.ci + dg052.sp) vai todo pro estoque que tem
    # tudo — prioridade primeiro, senão o que tem mais estoque; se nenhum tem
    # tudo, fica a regra item a item. Ligado por padrão; desliga com
    # PRIORIDADE_PEDIDO_ESTOQUE_UNICO=false no .env.
    prioridade_pedido_estoque_unico: bool = True
    # M-360 (03/12/2026): o que o robô da prioridade faz com as regras por dia e horário do produto
    # (services/prioridade_regras_robo). Em texto, como `nf_exigir_duimp`: valor errado = desligado.
    #   desligado  o padrão: as regras não são lidas;
    #   observar   a troca segue a de sempre e, depois dela, a rodada de 2 minutos registra onde as
    #              regras deixariam cada item (tabela prioridade_regras_registro);
    #   ativo      M-367: os pedidos que entraram a partir de `prioridade_regras_desde` trocam pelas
    #              regras; os de antes e o produto só com o 1º, como sempre. O registro continua.
    # Nasce DESLIGADA e só muda com o ok do dono. Sem botão na tela: PRIORIDADE_REGRAS_MODO no .env
    # (o mesmo da api e dos workers), recriando os dois.
    prioridade_regras_modo: str = "desligado"
    # M-367: de quando em diante o "ativo" vale, na hora de São Paulo: "2026-12-07T08:00" (ou com
    # espaço no lugar do T). Vazia ou inválida: o "ativo" vale como observar. Pôr alguns minutos à
    # frente, igual na api e no worker: ligar não troca pedido já separado.
    prioridade_regras_desde: str = ""

    # Flex por anúncio (procedimento-flex.md + Flex_analise_02-10-2026.md):
    # o Flex (ML Envios Flex / Shopee Entrega Direta) só fica ligado no
    # anúncio que tem peça em São Bernardo (.sp). Tudo desligado por padrão —
    # quem liga é o dono, conta por conta, depois de ver o modo "observar".
    #   modo        desligado (não faz nada) | observar (calcula, lê o estado
    #               real e grava estado+log, mas NUNCA escreve na plataforma) |
    #               piloto / ativo (escreve só nas contas de flex_contas).
    #               Valor desconhecido vale como "desligado"
    #               (services/flex_config) — um erro de digitação no .env não
    #               pode derrubar a api.
    #               Desligar é automático; LIGAR fica aguardando aprovação na
    #               tela (o ML pede para não automatizar a ativação).
    #   contas      integration_id das contas permitidas, separados por
    #               vírgula. Vazio = NENHUMA (negação por padrão). Estar na
    #               lista não basta: o motor confere de hora em hora se a
    #               conta PODE ter Flex (ML: assinatura "in"; Shopee: Entrega
    #               Direta ligada na loja) e, se não puder, não mexe nela.
    #   n_liga/n_desliga  histerese por família: liga com saldo Flex (.sp livre
    #               menos pedidos Flex ainda fora do .sp) >= n_liga e só
    #               desliga abaixo de n_desliga — sem isso o Flex pisca a cada
    #               venda (o ML desaconselha trocas em sequência).
    #   kits        kit (SKU com '+') entra na regra? Fase 1: não.
    #   max_anuncios_por_familia  quantos anúncios com Flex ligado por
    #               família: o mesmo .sp aparece em N anúncios (clássico,
    #               premium, várias contas) e cada um pode vender tudo.
    #               0 = sem limite — o padrão desde 11/11/2026 (era 2).
    #   teto_escritas_por_rodada  máximo de chamadas de escrita por rodada
    #               (1/5 dele, no mínimo 1, fica guardado para os LIGAR que
    #               uma pessoa aprovou — não esperam a fila de desligar).
    #   shopee_canais  logistics_channel_id da Shopee Entrega Direta (vírgula).
    #               90022 pelo guia 290 da Open Platform; a confirmar num
    #               pedido real — por isso fica em configuração.
    #   shopee_escrita  a escrita por anúncio (`logistic_info` no update_item)
    #               saiu da lista de parâmetros da doc atual da Shopee: até um
    #               teste num item provar que funciona, a Shopee só é lida.
    #   intervalo_min  de quantos em quantos minutos a varredura roda (cron
    #               do worker, lido na SUBIDA dele — mudou, reinicia o worker).
    # O motor (etapa 3) é services/flex_motor; a tela usa /api/flex/*
    # (routers/flex.py): aprovar o ligar, sincronizar agora e a emergência.
    flex_modo: str = "desligado"
    flex_contas: str = ""
    flex_n_liga: int = 3
    flex_n_desliga: int = 1
    flex_kits: bool = False
    # Aprovar sozinho (13/11/2026): o motor aprova LIGAR o anúncio que passou em
    # todas as conferências, menos o desligado por uma pessoa. A tela manda
    # (flex_ajuste.aprovar_sozinho); isto vale só sem ajuste na tela.
    flex_aprovar_sozinho: bool = False
    flex_max_anuncios_por_familia: int = 0
    flex_teto_escritas_por_rodada: int = 50
    flex_shopee_canais: str = "90022"
    flex_shopee_escrita: bool = False
    flex_intervalo_min: int = 15
    # M-365 (03/12/2026): o Flex de cada conta pela tag de envio dela (Cadastros › Contas, coluna
    # Flex) em vez do local único. Não é o modo do Flex acima. Lida por flex_config.tag_por_conta:
    #   desligado  o padrão — e qualquer valor errado: tudo como antes, sem consulta a mais;
    #   observar   de hora em hora calcula o que faria em cada conta e guarda só em flex_tag_conta
    #              (services/flex_tag_conta); o robô decide e escreve como em "desligado";
    #   ativo      o robô segue a tag em uso de cada conta (M-370, services/flex_tag_em_uso), e o
    #              pedido Flex também (M-373, services/flex_pedido_tag); vale como "observar" sem a
    #              migration 0560 e até o comando de entrada (scripts/flex_tag_entrada_m370). Só
    #              volta com todas as contas na tag do local de saída.
    # Nasce DESLIGADA. Liga com FLEX_TAG_POR_CONTA=observar no .env (o mesmo da api e dos workers)
    # e recriando api e worker (`restart` não relê o .env), só com a migration 0558 aplicada.
    flex_tag_por_conta: str = "desligado"
    # "Não conseguiu entregar" automático (Vinicius, 16/11/2026): quando o
    # Tracken registra tentativa sem entrega num pedido Flex, o sistema abre o
    # chamado e manda a mensagem ao cliente sozinho (services/flex_nao_entregue).
    # False = só o botão do Raio-X.
    flex_nao_entregue_auto: bool = True
    # Quem VÊ o Flex: admin + cairo SA e churchill (services/flex_config.pode_ver,
    # 05/11 e 11/11/2026).
    # A lista `FLEX_USUARIOS` de 05/10 saiu; variável velha no .env é ignorada.
    # Pedido Flex SEMPRE sai do .sp (etapa 2, services/prioridade_estoque): o
    # robô de prioridade leva cada item do pedido Flex para o lote .sp, acima
    # do mapa de prioridades, da trava anti-volta e do pedido num estoque só;
    # sem peça no .sp, não troca e avisa. NÃO depende do `flex_modo`: o modo
    # manda no Flex dos ANÚNCIOS (escrever na plataforma); o pedido Flex
    # existe mesmo com o modo desligado (conta com Flex ligado no painel) e
    # sai fisicamente de São Bernardo. DESLIGADO de fábrica (05/10/2026): o
    # Flex entrou só para heisenberg/thorfinn verem, sem mudar a rotina da
    # equipe — liga com FLEX_PEDIDO_NO_SP=true no .env quando o Flex for de
    # todos (desligado = o robô de antes, sem aviso de Flex no sino).
    flex_pedido_no_sp: bool = False
    # Pedido ML/Shopee que acabou de cair espera o shipment check ler o tipo
    # de envio (Flex ou não) antes de o robô de prioridade e a NF automática
    # mexerem nele — senão o pedido Flex sai com o lote errado. Teto da espera
    # em minutos, contado de quando o pedido entrou no espelho do Bling (conta
    # sem acesso à API não segura o pedido para sempre). 0 = não espera.
    # 0 de fábrica (05/10/2026), pelo mesmo motivo do `flex_pedido_no_sp`: a
    # espera vale para TODO pedido ML/Shopee; volta a 10 junto com ele.
    flex_espera_envio_min: int = 0
    # M-706/M-707 (11/12/2026): a trava das regras novas da Prioridade e do Flex pelo Estoque de
    # venda (services/saldo_lojas_erp.com_regras). O Estoque de venda foi LIGADO em 11/12 08:27,
    # antes de a M-706 e a M-707 existirem: sem esta trava, publicar as duas ligaria na hora a troca
    # do armazém do pedido no Bling e o liga/desliga do Flex nos anúncios pela regra nova. Valores:
    #   desligado  o padrão (e qualquer valor errado): a Prioridade, o Flex, o brinde e a Troca do
    #              Atendimento letra por letra como antes da M-706/M-707 (o Bling, a aprovação do
    #              Flex, o desligado à mão), em qualquer posição do Estoque de venda;
    #   observar   com o Estoque de venda em Observar ou Ligado, as duas regras novas só anotam o que
    #              fariam (ALTERAÇÕES do pedido; o registro da tag por conta) — nada vai ao Bling nem
    #              à loja pela regra nova;
    #   ligado     vale a posição do Estoque de venda, como o texto das M-706/M-707 pede (e o Flex
    #              sem aprovação, item 6).
    # Só muda com o ok do dono: ESTOQUE_VENDA_PRIORIDADE_FLEX no .env (o mesmo da api e dos
    # workers), recriando api, worker e worker_sync.
    estoque_venda_prioridade_flex: str = "desligado"
    # M-1110 (18/12/2026): o Flex pelo Estoque do DaVinci, com chave própria (o dono aprovou que
    # nasça LIGADA). Ligada, o Flex usa a posição do Estoque de venda como o ERP diz (sem a trava
    # acima, que segue só para a Prioridade, o brinde e a Troca do Atendimento — a M-706 continua
    # desligada): liga com Disponível 1 ou mais no armazém da conta (Cadastros › Contas, coluna
    # Flex), desliga com 0, sem consultar o Bling e sem "Esperando aprovação" nem "desligado à
    # mão". Desligada (FLEX_PELO_ESTOQUE=false no .env): o Flex volta a passar pela trava acima,
    # como antes da M-1110 — MAS não é bem o de antes (revisão de 18/12/2026): o Aprovar e o
    # "Tentar de novo" saíram na M-1114, então o "desligado à mão" (com a chave das regras novas
    # desligada) e a recusa da plataforma ("a plataforma recusou ligar") ficam presos: nada os
    # solta pela tela (o "Aprovar sozinho" não solta o desligado à mão). Voltar só com o dono
    # sabendo disso.
    flex_pelo_estoque: bool = True

    # Threema IDs (vírgula) avisados quando o sweep move um pedido pra
    # Aguardando Cancelamento por estoque negativo. Vazio = aviso desligado
    # (o sweep segue funcionando normal). Set via
    # NF_SEM_ESTOQUE_THREEMA_RECIPIENTS no .env.
    nf_sem_estoque_threema_recipients: str = ""
    # Quem recebe o aviso "comprador pediu SÓ REEMBOLSO na TikTok — contestar até X"
    # (services/chamados_tiktok_reembolso, Eduardo 16/09). Vazio = mesmo grupo do
    # aviso de estoque acima. Set via TIKTOK_REEMBOLSO_THREEMA_RECIPIENTS no .env.
    tiktok_reembolso_threema_recipients: str = ""
    # Quem recebe o aviso "loja parou de responder sobre envio"
    # (marketplace_shipment_check). Eduardo, 15/09: esse aviso é técnico — vai
    # só pra ele, não pra lista geral de operação. Vazio = cai na lista geral.
    shipment_muda_threema_recipients: str = ""

    # VIGIA_IMPORTACAO_THREEMA_RECIPIENTS saiu com o robô (M-1021, 17/12/2026):
    # variável velha no .env é ignorada (extra="ignore").

    # Vigia da soma por familia: avisa quando um anuncio fica com o numero
    # antigo por mais de algumas horas. Vazio = vigia mede e loga, mas nao
    # manda mensagem (bom para acompanhar o numero antes de acordar alguem).
    vigia_estoque_familia_threema_recipients: str = ""
    # Fallback GENÉRICO da Ouvidoria (services/ouvidoria.py): quem recebe o
    # aviso de um robô que não tem override na tela (ouvidoria_robos.
    # threema_recipients) nem env próprio (RoboDef.env_threema_recipients). Vazio = o
    # robô roda e registra, mas ninguém é avisado. Set via
    # OUVIDORIA_THREEMA_RECIPIENTS no .env.
    ouvidoria_threema_recipients: str = ""

    # O auto-hold da Margem e a reavaliação dos reprovados NÃO têm mais
    # kill-switch aqui (MARGEM_AUTO_HOLD / MARGEM_REAVALIAR_REPROVADOS saíram
    # em 25/09/2026): quem liga e desliga é o modo do "Robô da Margem" em
    # Ouvidoria › Robôs. Variável velha no .env é ignorada (extra="ignore").

    # Safety-net cron que re-sincroniza pedidos suspeitos de stale com o
    # Bling (webhooks perdidos). Desligável via ENABLE_BLING_ORDERS_SAFETY_NET=false.
    enable_bling_orders_safety_net: bool = True

    # Varredura horária por período: lista pedidos alterados nas últimas 2h
    # (dataAlteracao do Bling) e re-ingere — recupera QUALQUER webhook
    # perdido, situação-agnóstica. Desligável via ENABLE_BLING_ORDERS_PERIOD_SYNC=false.
    enable_bling_orders_period_sync: bool = True

    # Varredura DIÁRIA por data de emissão: lista todos os pedidos do dia no
    # Bling e ingere os AUSENTES do banco (insert) ou com situação divergente
    # (update) — única rede que recupera pedido nunca-ingerido. Pula os já
    # presentes e inalterados. Desligável via ENABLE_BLING_ORDERS_DAILY_BACKFILL=false.
    enable_bling_orders_daily_backfill: bool = True

    # Sweep que re-dirige o ingest de pedidos que esgotou os retries do arq.
    # Cada webhook de pedido grava um BackgroundJob durável (type=ingest_bling_order);
    # ao falhar em definitivo ele fica FAILED e este cron re-enfileira (já tem o
    # bling_id, sem re-listar o Bling) com teto de tentativas — recuperação em
    # minutos, não no backfill diário. Desligável via ENABLE_INGEST_ORDERS_RETRY_SWEEP=false.
    enable_ingest_orders_retry_sweep: bool = True

    # NFS-e (aba NF Faturador › Emissão de Serviço): desde 29/09/2026 o motor
    # é a NFE.io. A chave "Nota Fiscal" da conta emite por TODAS as empresas:
    # fica só aqui (.env) — nunca em log, banco, resposta ou front. A chave
    # "Dados" (consulta CNPJ/CEP) fica guardada, ainda sem uso.
    nfeio_api_key: str = ""
    nfeio_dados_api_key: str = ""
    nfeio_base_url: str = "https://api.nfe.io"
    nfeio_nfse_base_url: str = "https://api.nfse.io"
    # Segredo do webhook (32 a 64 caracteres). Vazio = a rota do webhook
    # responde 503. Cadastrar na conta NFE.io só com OK do Eduardo.
    nfeio_webhook_secret: str = ""
    # Empresa em Production na NFE.io (nota real) só emite com isto E
    # ENV=production. No localhost fica false: nenhuma nota real sai daqui.
    nfse_producao_liberada: bool = False
    # 01/10/2026 (Eduardo: "precisa integrar"): criar empresa/mandar certificado na
    # NFE.io só com ENV=production E isto. No localhost (chave real no .env) fica false.
    nfse_integrar_liberado: bool = False

    # ─── IP da loja no celular (16/11/2026, app/ip_celular) ─────────────
    # Eduardo: "se eu jogar um link para o meu celular, o meu celular usa o
    # IP da loja por um tempo". A API cria uma credencial temporária e o
    # intermediário SOCKS5 (serviço `ipcel_relay`) leva o iPhone até o proxy
    # da empresa. Ver docs/ip-celular.md.
    # `ipcel_relay_key`: chave SÓ deste recurso (32+ caracteres), a mesma no
    # .env da api e na variável do serviço `ipcel_relay`. Vazia = desligado
    # (a tela responde "ainda não foi ligado no servidor").
    ipcel_relay_key: str = ""
    # Para onde o iPhone aponta o proxy. Vazio = o host do APP_URL.
    ipcel_host_publico: str = ""
    # Porta pública do intermediário (aberta no Firewall da Hetzner).
    ipcel_porta_publica: int = 21080
    # Começo do link curto (`<base>/api/ipcel/<código>`). Vazio = APP_URL.
    ipcel_link_base: str = ""
    ipcel_prefixo: str = "davinci:ipcel:"
    # O Redis PRÓPRIO do recurso (serviço `ipcel_redis` no docker compose,
    # sem disco). O intermediário, exposto na internet, só alcança este — nunca
    # o Redis principal (sem senha, com os jobs dos workers). Vazio = o
    # principal (testes e máquina local).
    ipcel_redis_url: str = ""
    # Limites por link: conexões ao mesmo tempo, banda (bytes/s, somando as
    # conexões) e teto de dados (bytes) — passou, o link é cortado.
    ipcel_max_conexoes: int = 48
    ipcel_banda_bytes_s: int = 3_000_000
    ipcel_teto_bytes: int = 2_000_000_000
    # Quantos links valendo ao mesmo tempo (por empresa / no total).
    ipcel_max_links_empresa: int = 3
    ipcel_max_links_total: int = 10

    # ─── Celulares de prontidão (09/12/2026, app/celulares) ──────────────
    # Dono: o admin abre, pelo DaVinci, a tela de um celular da empresa que
    # fica na casa do titular (droidVNC-NG + túnel SSH). Plano em
    # relatorios/celulares_prontidao/plano.md. Nada aqui muda o IP da loja.
    # Quem abre: o dono SEMPRE (owner_open_id) e, além dele, os admins desta
    # lista: o ID (UUID) do usuário, separados por vírgula. E-mail NÃO vale
    # (se troca na tela de Usuários). Vazia = só o dono. Não é a permissão dos
    # grupos: lá todo admin passa.
    celulares_usuarios: str = ""
    # Pasta onde a api grava o authorized_keys do túnel (volume dividido com o
    # serviço `celulares_tunel`, que o lê só para leitura). Vazia = a api não
    # grava nada (máquina local e testes).
    celulares_chaves_dir: str = ""
    # Pasta onde o túnel deixa a chave PÚBLICA do servidor (os celulares a
    # fixam no preparo). Vazia = a tela não mostra a chave.
    celulares_publico_dir: str = ""
    # Nome do contêiner do túnel na rede `celulares_net` (só a api alcança).
    celulares_tunel_host: str = "celulares_tunel"
    # Para onde o celular aponta o túnel. Vazio = o host do APP_URL.
    celulares_tunel_host_publico: str = ""
    celulares_tunel_porta_publica: int = 2222
    # Uma sessão de tela dura no máximo isto e cai sozinha sem toque/tecla.
    celulares_sessao_max_min: int = 20
    celulares_ocioso_min: int = 5
    # Ponte de São Paulo (10/12/2026, app/celulares/sp.py): os BYTES da tela
    # passam navegador ⇄ SP ⇄ celular (tudo no Brasil); a regra (ticket, trava,
    # Encerrar, Histórico, stop) continua aqui, pelas rotas /api/celulares-sp.
    # Endereço do WebSocket da SP (ex. wss://tela-sp.hadken.com/tela); o Abrir
    # devolve <endereço>/<id> (só com o relato da SP em dia com aquele celular:
    # POST /api/celulares-sp/estado). Vazio = SP desligada (tudo como antes).
    celulares_sp_ws_url: str = ""
    # Segredo dividido com a ponte da SP (Bearer, 32 caracteres ou mais). Vazio
    # ou curto = as rotas /api/celulares-sp respondem 404 e o Abrir não oferece a SP.
    celulares_sp_token: str = ""
    # IPs de onde a SP chama (vírgulas, ex. 216.238.120.147). Vazio = não confere.
    celulares_sp_ips: str = ""

    @property
    def is_prod(self) -> bool:
        return self.env == "production"

    @property
    def prioridade_regras(self) -> str:
        """`prioridade_regras_modo` como vale agora: "desligado", "observar" ou "ativo" (este só com
        `prioridade_regras_desde` válida; sem ela, "observar")."""
        modo = self.prioridade_regras_modo.strip().lower()
        if modo == "ativo" and self.prioridade_regras_inicio is None:
            return "observar"
        return modo if modo in ("observar", "ativo") else "desligado"

    @property
    def prioridade_regras_inicio(self) -> datetime | None:
        """`prioridade_regras_desde` com o fuso de São Paulo. None: vazia ou inválida (a data sem a
        hora também: valeria para os pedidos desde a meia-noite)."""
        texto = self.prioridade_regras_desde.strip().replace("T", " ")
        try:
            quando = datetime.strptime(texto, "%Y-%m-%d %H:%M")
        except ValueError:
            return None
        return quando.replace(tzinfo=ZoneInfo("America/Sao_Paulo"))


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
