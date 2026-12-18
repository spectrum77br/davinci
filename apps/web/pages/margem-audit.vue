<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  Filter,
  RefreshCw,
  ChevronLeft,
  ChevronRight,
  ArrowRight,
} from 'lucide-vue-next'

definePageMeta({
  middleware: ['owner'],
})

type MargemAudit = {
  id: string
  created_at: string
  acao: string
  pedido_bling: string
  // M-1091 (17/12/2026): o nº do pedido NA PLATAFORMA e o código da loja (M-1076, no servidor);
  // null no balcão/interno e no pedido fora do espelho (a célula mostra o pedido_bling).
  pedido_plataforma: string | null
  plataforma: string | null
  bling_id: string | null
  sku: string | null
  valor_antigo: string | null
  valor_novo: string | null
  origem: string
  mudado_por: string | null
  mudado_por_nome: string | null
}

type Page = { items: MargemAudit[]; total: number; limit: number; offset: number }

const { api } = useApi()

const items = ref<MargemAudit[]>([])
const total = ref(0)
const limit = ref(50)
const offset = ref(0)
const loading = ref(false)
const error = ref<string | null>(null)

const filtroPedido = ref('')
const filtroAcao = ref('')
const filtroOrigem = ref('')

const ACAO_LABEL: Record<string, string> = {
  situacao: 'Situação',
  saldo_final: 'Saldo Final',
  observacao: 'Observação',
}
const ORIGEM_LABEL: Record<string, string> = {
  margens: 'Margem',
  devolucao: 'Devolução',
  job_envio: 'Job de envio',
}

const acaoLabel = (a: string) => ACAO_LABEL[a] || a
const origemLabel = (o: string) => ORIGEM_LABEL[o] || o

function acaoPill(a: string) {
  if (a === 'situacao') return 'pill pill-success'
  if (a === 'saldo_final') return 'pill pill-warning'
  return 'pill pill-muted'
}

function quem(row: MargemAudit) {
  if (!row.mudado_por) return 'sistema'
  return row.mudado_por_nome?.trim() || '—' // M-954: o nome; nunca o e-mail nem o começo do id
}

function val(row: MargemAudit, v: string | null) {
  if (v === null || v === '') return '—'
  // Saldo Final é dinheiro: formata em 2 casas (evita float cru tipo 145.5399999…).
  if (row.acao === 'saldo_final') {
    const n = Number(v)
    if (Number.isFinite(n)) {
      return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    }
  }
  return v
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const qs = new URLSearchParams()
    qs.set('limit', String(limit.value))
    qs.set('offset', String(offset.value))
    if (filtroPedido.value.trim()) qs.set('pedido_bling', filtroPedido.value.trim())
    if (filtroAcao.value) qs.set('acao', filtroAcao.value)
    if (filtroOrigem.value) qs.set('origem', filtroOrigem.value)
    const r = await api<Page>(`/api/margem-audit?${qs}`)
    items.value = r.items
    total.value = r.total
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  offset.value = 0
  await load()
}

function fmtDate(iso: string) {
  const d = new Date(iso)
  return d.toLocaleString('pt-BR', { hour12: false })
}

function pageNext() {
  if (offset.value + limit.value < total.value) {
    offset.value += limit.value
    void load()
  }
}
function pagePrev() {
  if (offset.value > 0) {
    offset.value = Math.max(0, offset.value - limit.value)
    void load()
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="space-y-5">
    <PageHeader
      title="Auditoria de pedidos"
      description="Quem e quando alterou situação, Saldo Final ou Observação de pedidos pelo app (margem, devolução, job de envio)."
    >
      <template #actions>
        <Button size="sm" variant="outline" @click="refreshAll">
          <RefreshCw class="size-4 mr-1.5" /> recarregar
        </Button>
      </template>
    </PageHeader>

    <div v-if="error" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
      {{ error }}
    </div>

    <div class="flex flex-wrap gap-2 items-center">
      <Input v-model="filtroPedido" placeholder="nº do pedido na plataforma…" class="w-56" @keyup.enter="refreshAll" />
      <select v-model="filtroAcao" class="h-9 rounded-md border bg-background px-2 text-sm" @change="refreshAll">
        <option value="">todas ações</option>
        <option value="situacao">Situação</option>
        <option value="saldo_final">Saldo Final</option>
        <option value="observacao">Observação</option>
      </select>
      <select v-model="filtroOrigem" class="h-9 rounded-md border bg-background px-2 text-sm" @change="refreshAll">
        <option value="">todas origens</option>
        <option value="margens">Margem</option>
        <option value="devolucao">Devolução</option>
        <option value="job_envio">Job de envio</option>
      </select>
      <Button size="sm" variant="outline" @click="refreshAll">
        <Filter class="size-4 mr-1.5" /> aplicar
      </Button>
    </div>

    <div class="table-card">
      <table class="w-full">
        <thead>
          <tr>
            <th>Quando</th>
            <th>Pedido</th>
            <th>SKU</th>
            <th>Ação</th>
            <th>Valor</th>
            <th>Origem</th>
            <th>Quem</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && items.length === 0">
            <td colspan="7" class="text-center text-muted-foreground py-6">carregando…</td>
          </tr>
          <tr v-else-if="items.length === 0">
            <td colspan="7" class="text-center text-muted-foreground py-6">sem registros</td>
          </tr>
          <tr v-for="row in items" :key="row.id" class="hover:bg-muted/40">
            <td class="text-xs text-muted-foreground tabular-nums">{{ fmtDate(row.created_at) }}</td>
            <!-- M-1091: símbolo + nº da plataforma (a tabela não tem coluna Plataforma); sem ele, o nº
                 que o pedido já tem, sem símbolo. A busca acha pelos dois (o servidor, M-1076). -->
            <td class="font-mono text-xs" data-col="pedido">
              <span v-if="row.pedido_plataforma" class="inline-flex items-center gap-1 whitespace-nowrap"><PlataformaSimbolo v-if="row.plataforma" :plataforma="row.plataforma" :tamanho="14" />{{ row.pedido_plataforma }}</span>
              <template v-else>{{ row.pedido_bling }}</template>
            </td>
            <td class="text-xs">{{ row.sku || '—' }}</td>
            <td><span :class="acaoPill(row.acao)">{{ acaoLabel(row.acao) }}</span></td>
            <td class="text-xs tabular-nums whitespace-nowrap">
              <span class="text-muted-foreground">{{ val(row, row.valor_antigo) }}</span>
              <ArrowRight class="inline size-3 mx-1 text-muted-foreground" />
              <span class="font-medium">{{ val(row, row.valor_novo) }}</span>
            </td>
            <td class="text-xs">{{ origemLabel(row.origem) }}</td>
            <td class="text-xs whitespace-nowrap">{{ quem(row) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="flex items-center justify-between text-sm text-muted-foreground">
      <div>{{ total }} registros</div>
      <div class="flex items-center gap-1">
        <Button size="sm" variant="ghost" :disabled="offset === 0" @click="pagePrev">
          <ChevronLeft class="size-4" />
        </Button>
        <span class="tabular-nums">
          {{ total === 0 ? 0 : offset + 1 }}–{{ Math.min(offset + limit, total) }}
        </span>
        <Button size="sm" variant="ghost" :disabled="offset + limit >= total" @click="pageNext">
          <ChevronRight class="size-4" />
        </Button>
      </div>
    </div>
  </div>
</template>
