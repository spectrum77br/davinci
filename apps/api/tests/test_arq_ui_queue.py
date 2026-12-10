"""Worker UI dedicado: jobs disparados por click do operador vão pra
fila `davinci_ui` (alta prioridade), não pra fila default que tem
volume alto de webhooks/syncs.

Smoke checks: WorkerSettingsUI configurada com queue/functions/timeouts
corretos; pool UI usa default_queue_name diferente do pool default.
"""
from __future__ import annotations

from app.worker import (
    WorkerSettings,
    WorkerSettingsMarketplace,
    WorkerSettingsUI,
    check_marketplace_shipped_orders,
    create_bling_kit_for_mark_job,
    lancar_lote_no_estoque_job,
    push_lote_stock_to_bling_job,
    sync_import_product_to_bling_job,
)
from app.worker_pool import (
    ARQ_DEFAULT_QUEUE,
    ARQ_MARKETPLACE_QUEUE,
    ARQ_UI_QUEUE,
)


def _nomes(fns) -> set[str]:
    """arq aceita a função crua OU embrulhada em `func(fn, timeout=...)`.
    Comparar por identidade quebra quando alguém só acrescenta um timeout —
    o que já aconteceu duas vezes. Compara por nome."""
    nomes = set()
    for f in fns:
        nome = getattr(f, "name", None) or getattr(f, "__name__", None)
        if nome:
            nomes.add(nome)
    return nomes


def test_filas_separadas():
    """Default, UI e Marketplace usam queue names distintos."""
    assert ARQ_DEFAULT_QUEUE != ARQ_UI_QUEUE
    assert ARQ_DEFAULT_QUEUE != ARQ_MARKETPLACE_QUEUE
    assert ARQ_UI_QUEUE != ARQ_MARKETPLACE_QUEUE
    assert ARQ_UI_QUEUE == "davinci_ui"
    assert ARQ_MARKETPLACE_QUEUE == "davinci_marketplace"


def test_worker_ui_so_tem_jobs_ui():
    """WorkerSettingsUI registra APENAS os jobs UI-triggered (curtos, disparados
    por click do operador). Webhooks/syncs/crons NÃO devem rodar nele pra não
    bloquear. Hoje são 4: criar produto no Bling, criar kit, push de lote de
    estoque e — desde 24/09/2026 — o "Atualizar agora" da tela Desempenho
    (Marketing), que é clique de operador e esperaria horas atrás dos webhooks
    na fila default. Ele é o 4º de propósito, por isso a contagem subiu. Depois: o Atualizar da
    aba Chamados (09/11/2026) e o acerto da linha da tela Vendas logo depois de gravar o produto
    no Produtos 2 (M-526, 06/12/2026) — 6. E o que o DaVinci faz logo depois de excluir produto
    no ERP (Prévia 113, M-617, 07/12/2026) — 7. E a Entrada no Estoque do DaVinci ao fechar o
    lote da Compras (M-679, 09/12/2026) — 8; o push antigo ao Bling fica registrado para o que
    já estava na fila."""
    nomes = _nomes(WorkerSettingsUI.functions)
    assert len(WorkerSettingsUI.functions) == 8
    assert lancar_lote_no_estoque_job.__name__ in nomes
    assert sync_import_product_to_bling_job.__name__ in nomes
    assert create_bling_kit_for_mark_job.__name__ in nomes
    assert push_lote_stock_to_bling_job.__name__ in nomes
    assert "marketing_postagens_metricas_agora" in nomes
    assert "chamados_atualizar_api" in nomes
    assert "vendas_linhas_acerto" in nomes
    assert "produtos_excluidos_no_erp" in nomes


def test_worker_ui_consome_da_fila_correta():
    """`queue_name` aponta pra fila UI — sem isso o worker UI
    consumiria da fila default e o split seria fake."""
    assert WorkerSettingsUI.queue_name == ARQ_UI_QUEUE


def test_worker_ui_sem_cron_jobs():
    """Crons rodam no worker default. UI worker é só pra ondemand —
    cron rodando aqui seria duplicação."""
    assert not hasattr(WorkerSettingsUI, "cron_jobs") or not WorkerSettingsUI.cron_jobs


def test_worker_ui_timeouts_curtos():
    """Job UI deve ser curto (POST + PUT + supplier no Bling ≈ 5s).
    60s cobre retry no Bling sem trancar a fila."""
    assert WorkerSettingsUI.job_timeout == 60
    # Concorrência baixa pra não estourar rate limit do Bling.
    assert WorkerSettingsUI.max_jobs <= 10


def test_worker_default_ainda_tem_os_2_jobs():
    """Pra cobrir cenário de re-enqueue manual / fallback: WorkerSettings
    (default) também aceita esses jobs. Não é o caminho normal mas evita
    perder jobs antigos enfileirados antes deste fix."""
    fns = WorkerSettings.functions
    assert sync_import_product_to_bling_job in fns
    assert create_bling_kit_for_mark_job in fns


# ── WorkerSettingsMarketplace ────────────────────────────────────────


def test_worker_marketplace_tem_check_shipped_e_o_motor_da_logistica():
    """Worker marketplace roda o check de envio E o motor rápido da Logística
    (movido pra cá em 15/09/2026 pra não disputar slot com os webhooks da fila
    default). Nada além disso — sync/cron pesado fica no default."""
    nomes = _nomes(WorkerSettingsMarketplace.functions)
    assert nomes == {check_marketplace_shipped_orders.__name__, "logistica_recarregar"}


def test_worker_marketplace_queue_correta():
    assert WorkerSettingsMarketplace.queue_name == ARQ_MARKETPLACE_QUEUE


def test_worker_marketplace_tem_cron_a_cada_5min():
    """O cron tem que estar registrado AQUI (não no default). Padrão
    `minute=_FIVE_MIN` = {0,5,10,...,55}."""
    crons = WorkerSettingsMarketplace.cron_jobs
    nomes = {c.name or "" for c in crons}
    assert any("check_marketplace_shipped_orders" in n for n in nomes)
    assert any("logistica_recarregar" in n for n in nomes)


def test_worker_marketplace_timeouts_e_concorrencia():
    """Tick demora ~tens of seconds (consulta N marketplaces) — timeout
    2 min cobre. Concorrência baixa: a cada 5 min, overlap raro."""
    assert WorkerSettingsMarketplace.job_timeout == 120
    assert WorkerSettingsMarketplace.max_jobs <= 5


def test_default_nao_tem_mais_cron_de_check_shipped():
    """Cron MOVIDO pro marketplace worker — não pode estar duplicado
    no default (rodaria 2x a cada 5 min, hits dobrado nos marketplaces).
    Função fica em `functions` do default como fallback de enqueue manual."""
    default_crons = WorkerSettings.cron_jobs
    cron_names = [c.name or "" for c in default_crons]
    assert not any("check_marketplace_shipped_orders" in n for n in cron_names)
    # Mas a função continua registrada (fallback enqueue manual).
    assert check_marketplace_shipped_orders in WorkerSettings.functions
