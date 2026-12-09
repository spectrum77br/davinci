<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { RefreshCw, Search } from 'lucide-vue-next'

type Produto = { sku: string; produto: string; tag: string | null; fisico: number | null; reserva: number | null; disponivel: number | null }
const { api } = useApi()
const linhas = shallowRef<Produto[]>([])
const busca = ref('')
const carregando = ref(false)
const erro = ref('')
let controller: AbortController | undefined
let relogio: ReturnType<typeof setInterval> | undefined
const filtrados = computed(() => {
  const q = busca.value.trim().toLocaleLowerCase('pt-BR')
  return q ? linhas.value.filter(p => [p.sku, p.produto, p.tag].some(v => v?.toLocaleLowerCase('pt-BR').includes(q))) : linhas.value
})
const numero = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 3 })
function saldo(n: number | null) { return n === null ? '—' : numero.format(n) }
async function atualizar() {
  if (carregando.value) return
  const req = new AbortController()
  controller = req
  carregando.value = true
  erro.value = ''
  try {
    const resposta = await api<{ data: Produto[] }>('/api/estoque/pedidos/catalogo', { signal: req.signal })
    if (!req.signal.aborted) linhas.value = resposta.data
  } catch {
    if (!req.signal.aborted) {
      linhas.value = []
      erro.value = 'Não foi possível consultar o estoque da sua equipe.'
    }
  } finally {
    if (!req.signal.aborted) carregando.value = false
  }
}
function atualizarSeVisivel() { if (!document.hidden) void atualizar() }
onMounted(() => {
  void atualizar()
  relogio = setInterval(atualizarSeVisivel, 60_000)
  document.addEventListener('visibilitychange', atualizarSeVisivel)
})
onBeforeUnmount(() => {
  controller?.abort()
  clearInterval(relogio)
  document.removeEventListener('visibilitychange', atualizarSeVisivel)
})
</script>

<template>
  <section class="space-y-3" aria-label="Estoque da equipe">
    <div class="flex flex-wrap items-center gap-2">
      <label class="relative">
        <Search class="absolute left-2 top-2 h-4 w-4 text-muted-foreground" aria-hidden="true" />
        <input v-model="busca" type="search" class="h-8 w-64 rounded-md border bg-background pl-8 pr-2 text-sm" placeholder="Buscar por SKU, produto ou tag" aria-label="Buscar no estoque" />
      </label>
      <button type="button" class="btn btn-primary btn-sm h-8" :disabled="carregando" @click="atualizar"><RefreshCw class="size-3.5" /> Atualizar</button>
      <span class="ml-auto text-xs text-muted-foreground">{{ filtrados.length }} {{ filtrados.length === 1 ? 'produto' : 'produtos' }}</span>
    </div>
    <p v-if="erro" role="alert" class="text-sm text-destructive">{{ erro }}</p>
    <div v-else class="overflow-auto rounded-md border">
      <table class="grid-table w-full text-xs" aria-label="Produtos da equipe">
        <thead class="bg-muted text-left"><tr><th>SKU</th><th>Produto</th><th>Tag de estoque</th><th class="text-right">Físico</th><th class="text-right">Reserva</th><th class="text-right">Disponível</th></tr></thead>
        <tbody class="divide-y">
          <tr v-for="p in filtrados" :key="p.sku">
            <td>{{ p.sku }}</td><td>{{ p.produto }}</td><td>{{ p.tag || '—' }}</td>
            <td class="text-right tabular-nums">{{ saldo(p.fisico) }}</td><td class="text-right tabular-nums">{{ saldo(p.reserva) }}</td><td class="text-right font-medium tabular-nums">{{ saldo(p.disponivel) }}</td>
          </tr>
          <tr v-if="!filtrados.length"><td colspan="6" class="py-5 text-center text-muted-foreground">{{ carregando ? 'Carregando…' : 'Nenhum produto encontrado.' }}</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
