<script setup lang="ts">
import { Loader2, Search, X } from 'lucide-vue-next'

type Variant = { suffix: string; sku: string; name: string | null; exists: boolean }
type CodigoNovo = { sku: string; tag_envio: string | null; condicao: string }
type SuffixesResponse = { base: string; variants: Variant[]; novo: CodigoNovo }
type ProductHit = { sku: string; name: string; cost_price: number | null; saldo_virtual_total: number | null }

const props = defineProps<{
  open: boolean
  // SKU efetivo que vai voltar ao estoque (Novo/Usado, ou o troca_sku/Manutenção).
  sku: string
  // Condição efetiva (Novo/Usado).
  condicao?: string
}>()

const emit = defineEmits<{
  // Um dos dois é preenchido: o produto existente escolhido ou "criar novo".
  (e: 'confirm', payload: { destino_sku?: string; nova_tag?: string }): void
  (e: 'cancel'): void
}>()

const { api } = useApi()

// "Criar novo" no servidor (NOVA_TAG_SEM).
const CRIAR_NOVO = '-'

const loading = ref(false)
const errorMsg = ref<string | null>(null)
const data = ref<SuffixesResponse | null>(null)
const selectedExisting = ref<string | null>(null)
const criarNovo = ref(false)

// Busca por nome/SKU: achar um produto ATIVO já existente (ex.: outro avulso
// "Poco c65" = z0001) e somar a unidade nele em vez de criar um novo z.
const q = ref('')
const searching = ref(false)
const searchResults = ref<ProductHit[]>([])
const searchErr = ref<string | null>(null)
let searchTimer: ReturnType<typeof setTimeout> | null = null

watch(() => props.open, (open) => {
  if (open) {
    data.value = null
    selectedExisting.value = null
    criarNovo.value = false
    errorMsg.value = null
    q.value = ''
    searchResults.value = []
    searchErr.value = null
    fetchVariants()
  }
})

watch(q, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(runSearch, 300)
})

async function runSearch() {
  const term = q.value.trim()
  if (!term) { searchResults.value = []; searchErr.value = null; return }
  searching.value = true
  searchErr.value = null
  try {
    searchResults.value = await api<ProductHit[]>(`/api/devolutions/product-search?q=${encodeURIComponent(term)}`)
    if (!searchResults.value.length) searchErr.value = 'nenhum produto ativo encontrado'
  } catch (e: any) {
    searchErr.value = e?.data?.detail?.message || e?.message || 'erro na busca'
  } finally {
    searching.value = false
  }
}

function saldo(v: number | null) {
  return v == null ? '—' : `${v} un.`
}

async function fetchVariants() {
  loading.value = true
  errorMsg.value = null
  try {
    data.value = await api<SuffixesResponse>(`/api/devolutions/sku-suffixes?sku=${encodeURIComponent(props.sku)}&condicao=${encodeURIComponent(props.condicao || 'Novo')}`)
  } catch (e: any) {
    errorMsg.value = e?.data?.detail?.message || e?.message || 'erro ao carregar estoques'
  } finally {
    loading.value = false
  }
}

// Estoques que já existem.
const existing = computed(() => (data.value?.variants ?? []).filter((v) => v.exists))

const canConfirm = computed(() => !!selectedExisting.value || criarNovo.value)

function pickExisting(sku: string) {
  selectedExisting.value = sku
  criarNovo.value = false
}
function pickNovo() {
  selectedExisting.value = null
  criarNovo.value = true
}

function confirm() {
  if (!canConfirm.value) return
  emit('confirm', criarNovo.value ? { nova_tag: CRIAR_NOVO } : { destino_sku: selectedExisting.value! })
}
</script>

<template>
  <div v-if="open" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="emit('cancel')">
    <div class="bg-background border rounded-lg w-full max-w-xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
      <div class="flex items-start">
        <div>
          <h2 class="text-lg font-semibold">Devolver ao estoque</h2>
          <p class="text-sm text-muted-foreground">
            SKU <span class="font-mono">{{ sku }}</span>
            <template v-if="condicao"> · {{ condicao }}</template>.
            Escolha o estoque (bin) que vai receber a unidade.
          </p>
        </div>
        <Button class="ml-auto" size="sm" variant="ghost" @click="emit('cancel')">
          <X class="size-4" />
        </Button>
      </div>

      <div v-if="loading" class="py-6 text-center text-sm text-muted-foreground">
        <Loader2 class="size-4 inline animate-spin mr-1.5" /> carregando estoques…
      </div>
      <div v-else-if="errorMsg" class="py-6 text-center text-sm text-red-400">{{ errorMsg }}</div>

      <template v-else-if="data">
        <p class="text-xs text-muted-foreground">Base: <span class="font-mono">{{ data.base }}</span></p>

        <!-- Buscar produto ativo já existente por nome/SKU e somar a unidade nele
             (ex.: já existe um "Poco c65" = z0001 → volta no z0001, não cria outro). -->
        <div class="space-y-1.5">
          <p class="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Voltar num produto existente
          </p>
          <p class="text-xs text-muted-foreground">
            Se já existe um produto com esse nome, busque e some a unidade nele.
          </p>
          <div class="relative">
            <Search class="absolute left-2.5 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
            <input
              v-model="q"
              class="h-9 w-full rounded-md border bg-background pl-8 pr-3 text-sm"
              placeholder="buscar por nome ou SKU do produto"
              @keydown.enter.prevent="runSearch"
            />
          </div>
          <div v-if="searching" class="py-3 text-center text-sm text-muted-foreground">
            <Loader2 class="size-4 inline animate-spin mr-1.5" /> buscando…
          </div>
          <div v-else-if="searchErr" class="py-2 text-center text-xs text-muted-foreground">{{ searchErr }}</div>
          <div v-else-if="searchResults.length" class="rounded-md border max-h-[28vh] overflow-auto divide-y">
            <button
              v-for="r in searchResults"
              :key="r.sku"
              type="button"
              class="flex w-full items-center gap-3 px-3 py-2 text-left transition-colors"
              :class="selectedExisting === r.sku ? 'bg-primary/10' : 'hover:brightness-95 dark:hover:brightness-110'"
              @click="pickExisting(r.sku)"
            >
              <input type="radio" :checked="selectedExisting === r.sku" class="size-3.5 accent-primary shrink-0" />
              <span class="font-mono text-sm shrink-0">{{ r.sku }}</span>
              <span class="text-xs text-muted-foreground truncate flex-1">{{ r.name || '—' }}</span>
              <span class="text-[11px] text-muted-foreground tabular-nums shrink-0" title="saldo virtual">{{ saldo(r.saldo_virtual_total) }}</span>
            </button>
          </div>
        </div>

        <!-- Estoques que já existem: entrada direta de N unidades. -->
        <div v-if="existing.length" class="space-y-1.5">
          <p class="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Estoques existentes</p>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <button
              v-for="v in existing"
              :key="v.sku"
              type="button"
              class="flex flex-col items-start rounded-md border px-3 py-2 text-left transition-colors"
              :class="selectedExisting === v.sku ? 'border-primary bg-primary/10' : 'hover:border-primary/50'"
              @click="pickExisting(v.sku)"
            >
              <span class="font-mono text-sm">{{ v.sku }}</span>
              <span class="mt-0.5 text-[11px] text-muted-foreground truncate w-full">{{ v.name || '—' }}</span>
            </button>
          </div>
        </div>

        <!-- Criar novo: o código, a tag e a condição quem decide é o servidor. -->
        <div class="space-y-1.5">
          <p class="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Criar novo</p>
          <button
            type="button"
            class="flex w-full flex-col items-start rounded-md border px-3 py-2 text-left transition-colors"
            :class="criarNovo ? 'border-primary bg-primary/10' : 'hover:border-primary/50'"
            @click="pickNovo"
          >
            <span class="text-sm"><span class="font-mono">{{ data.novo.sku }}</span> (código previsto)</span>
            <span class="mt-0.5 text-[11px] text-muted-foreground">
              Tag de envio: {{ data.novo.tag_envio || 'escolha depois, no cadastro do produto' }} · Condição: {{ data.novo.condicao }}
            </span>
          </button>
        </div>
      </template>

      <div class="flex justify-end gap-2 pt-1">
        <Button size="sm" variant="ghost" @click="emit('cancel')">cancelar</Button>
        <Button size="sm" :disabled="!canConfirm" @click="confirm">confirmar</Button>
      </div>
    </div>
  </div>
</template>
