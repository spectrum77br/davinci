<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { RefreshCw, Activity, AlertCircle, CheckCircle2, Clock } from 'lucide-vue-next'

definePageMeta({ middleware: ['permission'], permission: { resource: 'sincronizacoes', action: 'view' } })

type Job = {
  id: string
  type: string
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  total: number
  processed: number
  payload: Record<string, unknown>
  result: Record<string, unknown>
  details: Array<Record<string, unknown>>
  error: string | null
  started_at: string | null
  finished_at: string | null
  last_heartbeat_at: string | null
  created_at: string
  updated_at: string
}
type JobPage = { items: Job[]; total: number; limit: number; offset: number }
type JobStats = { pending: number; running: number; succeeded: number; failed: number; cancelled: number }

const TYPE_LABELS: Record<string, string> = {
  sync_all: 'sync all',
  sync_product: 'sync produto',
  auto_link: 'auto-link',
  sync_bling_costs: 'custos Bling',
  import_listings: 'import anúncios',
  import_bling_products: 'import produtos Bling',
  push_prices_batch: 'push preços',
  backfill_ml_stock: 'backfill estoque ML',
  refresh_bling_stock: 'estoque Bling',
  // Ingest de pedido disparado pelo webhook do Bling. Sem o rótulo o tipo
  // aparecia cru e nem dava pra filtrar (TYPE_OPTIONS sai daqui) — é o que a
  // ocorrência "Pedido do Bling que não entra" (Ouvidoria › Robôs) aponta.
  ingest_bling_order: 'pedido Bling (webhook)',
}

const { api } = useApi()

const items = ref<Job[]>([])
const total = ref(0)
const stats = ref<JobStats>({ pending: 0, running: 0, succeeded: 0, failed: 0, cancelled: 0 })
const loading = ref(false)
const error = ref<string | null>(null)
const filterType = ref<string>('')
const filterStatus = ref<string>('')
const page = ref(1)
const pageSize = 50
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

const TYPE_OPTIONS = Object.keys(TYPE_LABELS)
const STATUS_OPTIONS = ['pending', 'running', 'succeeded', 'failed', 'cancelled']

async function refresh() {
  loading.value = true
  error.value = null
  try {
    const offset = (page.value - 1) * pageSize
    const params = new URLSearchParams()
    params.set('limit', String(pageSize))
    params.set('offset', String(offset))
    if (filterType.value) params.set('type', filterType.value)
    if (filterStatus.value) params.set('status', filterStatus.value)
    const [pg, st] = await Promise.all([
      api<JobPage>(`/api/jobs?${params.toString()}`),
      api<JobStats>('/api/jobs/stats?window_hours=24'),
    ])
    items.value = pg.items
    total.value = pg.total
    stats.value = st
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

let pollHandle: number | null = null
onMounted(() => {
  // `?type=…&status=…` na URL já entra nos filtros: é assim que a ocorrência
  // do robô da Ouvidoria abre a lista no job certo em vez de largar a pessoa
  // em centenas de sync_product.
  const q = useRoute().query
  const t = typeof q.type === 'string' ? q.type : ''
  const s = typeof q.status === 'string' ? q.status : ''
  if (t && TYPE_OPTIONS.includes(t)) filterType.value = t
  if (s && STATUS_OPTIONS.includes(s)) filterStatus.value = s
  refresh()
  pollHandle = window.setInterval(refresh, 5000)
})
onUnmounted(() => {
  if (pollHandle) clearInterval(pollHandle)
})

function fmtType(t: string): string {
  return TYPE_LABELS[t] ?? t
}

function pillClass(s: Job['status']): string {
  if (s === 'running') return 'pill pill-info'
  if (s === 'failed' || s === 'cancelled') return 'pill pill-danger'
  if (s === 'pending') return 'pill pill-warning'
  return 'pill pill-success'
}

function fmtDuration(j: Job): string {
  const a = j.started_at ? new Date(j.started_at).getTime() : null
  const b = j.finished_at ? new Date(j.finished_at).getTime() : null
  if (a == null) return '—'
  const end = b ?? Date.now()
  const ms = Math.max(0, end - a)
  if (ms < 1000) return `${ms}ms`
  const s = Math.floor(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  const rs = s % 60
  if (m < 60) return `${m}m ${rs}s`
  const h = Math.floor(m / 60)
  return `${h}h ${m % 60}m`
}

function fmtRelative(iso: string | null): string {
  if (!iso) return '—'
  const t = new Date(iso).getTime()
  const diff = Date.now() - t
  if (diff < 0) return '—'
  const s = Math.floor(diff / 1000)
  if (s < 60) return `${s}s atrás`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} min atrás`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h atrás`
  return `${Math.floor(h / 24)}d atrás`
}

function fmtPayloadHint(j: Job): string {
  const p = j.payload || {}
  const r = j.result || {}
  // Botão Atualizar da tela Produtos (17/11/2026): grava a lista de contas
  // (integration_ids), não uma conta só.
  if (p.trigger === 'botao_atualizar') {
    const n = Array.isArray(p.integration_ids) ? p.integration_ids.length : 0
    return `Atualizar: ${n} conta${n === 1 ? '' : 's'}`
  }
  // M-465: a limpeza dos anúncios inativos, no fim da varredura das 10h.
  if (p.trigger === 'anuncios_inativos') {
    return `Anúncios inativos: ${r.apagados ?? 0} apagados · ${r.ficaram ?? 0} ficaram`
  }
  if (j.type === 'import_listings') {
    return `integ ${(p.integration_id as string | undefined)?.slice(0, 8) ?? '?'}`
  }
  if (j.type === 'sync_all') {
    const prods = (p.total_products as number | undefined) ?? null
    // Produtos que deram erro inteiro (17/11/2026): o resumo do Sincronizar
    // conta e lista os primeiros SKUs.
    const falhas = Number(r.falhas_produto ?? 0) || 0
    const amostra = Array.isArray(r.falhas_amostra) ? (r.falhas_amostra as string[]) : []
    const tail = r.total_links != null
      ? ` · ${r.ok ?? 0} ok · ${r.fatal ?? 0} fatal · ${r.skipped ?? 0} skip` +
        (falhas ? ` · ${falhas} produto(s) com erro${amostra.length ? `: ${amostra.slice(0, 5).join(', ')}${falhas > 5 ? '…' : ''}` : ''}` : '')
      : ''
    if (prods != null) return `${prods} produtos${tail}`
    return tail.trim().replace(/^· /, '')
  }
  if (j.type === 'refresh_bling_stock' && r.updated != null) {
    return `${r.updated} updated · ${r.pages ?? 0} pages`
  }
  if (j.type === 'sync_product' && p.product_id) {
    return `produto ${(p.product_id as string).slice(0, 8)}`
  }
  return ''
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-417 (03/12/2026): o topo de Cadastros (components/IntegracoesTopo.vue), com os menus, o
         Atualizar e a contagem na barra; título e frase só para quem não vê a aba Integrações. -->
    <IntegracoesTopo titulo="Sincronizações" frase="Jobs em execução e histórico recente. Atualiza a cada 5s.">
      <template #barra>
        <select v-model="filterType" class="h-7 rounded border border-input bg-background px-2 py-0 text-xs" @change="page = 1; refresh()">
          <option value="">todos os tipos</option>
          <option v-for="t in TYPE_OPTIONS" :key="t" :value="t">{{ fmtType(t) }}</option>
        </select>
        <select v-model="filterStatus" class="h-7 rounded border border-input bg-background px-2 py-0 text-xs" @change="page = 1; refresh()">
          <option value="">todos os status</option>
          <option v-for="s in STATUS_OPTIONS" :key="s" :value="s">{{ s }}</option>
        </select>
      </template>
      <template #acoes>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" data-acao="atualizar" @click="refresh">
          <RefreshCw class="size-4 mr-1" :class="loading ? 'animate-spin' : ''" /> Atualizar
        </button>
      </template>
      <template #contador>
        <span class="text-xs text-muted-foreground whitespace-nowrap" data-contador>
          {{ items.length }} de {{ total }} jobs · pág {{ page }}/{{ totalPages }}
        </span>
      </template>
    </IntegracoesTopo>

    <div v-if="error" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
      {{ error }}
    </div>

    <div class="grid grid-cols-2 lg:grid-cols-5 gap-3">
      <StatCard label="OK (24h)" :value="stats.succeeded" :icon="CheckCircle2" tone="success" />
      <StatCard label="Em execução" :value="stats.running" :icon="Activity" />
      <StatCard label="Pendente" :value="stats.pending" :icon="Clock" />
      <StatCard label="Falhou (24h)" :value="stats.failed" :icon="AlertCircle" tone="danger" />
      <StatCard label="Cancelado (24h)" :value="stats.cancelled" :icon="AlertCircle" tone="warning" />
    </div>

    <!-- M-241 (02/12/2026): sai a .table-card (a moldura fica: uma só, 0,75px, raio 4px) e a tabela
         vai para o padrão do tema (.tabela-padrao, globals.css): cabeçalho e linha com o mouse na
         cor do tema, células brancas 12px/400 pretas, tudo no centro e à esquerda só o Tipo e o
         Erro (texto comprido), só o traço horizontal. Recuos de antes (12px × 10px); o erro segue
         vermelho e o status no selo. M-417: a partir de 1024px rola por dentro, com o cabeçalho
         parado. -->
    <div class="rounded border-[0.75px] bg-card overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]">
      <table class="tabela-padrao w-full">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-3 py-2.5">Tipo</th>
            <th class="px-3 py-2.5">Detalhe</th>
            <th class="px-3 py-2.5">Iniciado</th>
            <th class="px-3 py-2.5">Duração</th>
            <th class="px-3 py-2.5">Progresso</th>
            <th class="px-3 py-2.5">Status</th>
            <th class="px-3 py-2.5 text-left">Erro</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="j in items" :key="j.id">
            <td class="px-3 py-2.5">{{ fmtType(j.type) }}</td>
            <td class="px-3 py-2.5">{{ fmtPayloadHint(j) }}</td>
            <td class="px-3 py-2.5">{{ fmtRelative(j.started_at || j.created_at) }}</td>
            <td class="px-3 py-2.5 tabular-nums">{{ fmtDuration(j) }}</td>
            <td class="px-3 py-2.5 tabular-nums">
              <span v-if="j.total > 0">{{ j.processed }} / {{ j.total }} links</span>
              <span v-else class="text-muted-foreground">—</span>
            </td>
            <td class="px-3 py-2.5"><span :class="pillClass(j.status)">{{ j.status }}</span></td>
            <td class="px-3 py-2.5 text-left text-red-600 max-w-[260px] truncate" :title="j.error || ''">{{ j.error || '' }}</td>
          </tr>
          <tr v-if="items.length === 0 && !loading">
            <td colspan="7" class="py-8 text-center text-sm text-muted-foreground">
              Nenhum job no histórico. Rode "sync all" ou "estoque Bling" em /produtos.
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="flex justify-between items-center text-sm">
      <Button size="sm" variant="outline" :disabled="page <= 1" @click="page--; refresh()">anterior</Button>
      <span>página {{ page }} de {{ totalPages }}</span>
      <Button size="sm" variant="outline" :disabled="page >= totalPages" @click="page++; refresh()">próxima</Button>
    </div>
  </div>
</template>
