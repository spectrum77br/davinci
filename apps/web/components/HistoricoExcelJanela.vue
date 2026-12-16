<script setup lang="ts">
// A janela "Período do Excel" do Histórico (M-967; foto 4 do pedido): Hoje | Últimos 7 dias | Últimos 30
// dias (uma só) e De / Até, começando no período do Layout. Gerar baixa a planilha com as colunas, o
// filtro e a busca da tela; quem pede o arquivo é a página (`gerar`). Erro em vermelho, aqui dentro.
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { AlertCircle, Download, Loader2, X } from 'lucide-vue-next'
import {
  ATALHOS, MAX_DIAS, atalhoDoPeriodo, diasDoPeriodo, erroDoPeriodo, periodoDoAtalho, type Atalho, type Periodo,
} from '~/lib/historico'

const props = defineProps<{ inicio: Periodo; gerando: boolean; erro: string }>()
const emit = defineEmits<{ (e: 'gerar', p: Periodo): void; (e: 'fechar'): void }>()

const periodo = reactive<Periodo>({ ...props.inicio })
const atalho = computed(() => atalhoDoPeriodo(periodo))
const erroDaTela = computed(() => erroDoPeriodo(periodo))
// O erro do servidor some quando a pessoa muda o período.
const mudou = ref(false)
const aviso = computed(() => erroDaTela.value || (mudou.value ? '' : props.erro))
const conta = computed(() => {
  const n = erroDaTela.value ? 0 : diasDoPeriodo(periodo)
  return `${n ? `${n} ${n === 1 ? 'dia' : 'dias'} · ` : ''}até ${MAX_DIAS} dias`
})

// Escolha única: clicar na marcada deixa marcada (aqui sempre há um período).
function escolher(valor: Atalho, ev: Event) {
  ;(ev.target as HTMLInputElement).checked = true
  Object.assign(periodo, periodoDoAtalho(valor))
  mudou.value = true
}
function gerar() {
  if (erroDaTela.value || props.gerando) return
  mudou.value = false
  emit('gerar', { ...periodo })
}

const caixa = ref<HTMLElement | null>(null)
function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('fechar')
}
onMounted(() => {
  window.addEventListener('keydown', aoTeclar)
  nextTick(() => caixa.value?.focus?.())
})
onBeforeUnmount(() => window.removeEventListener('keydown', aoTeclar))
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-janela="excel" @click.self="emit('fechar')">
      <form
        ref="caixa"
        class="max-h-[calc(100vh-32px)] w-full max-w-sm space-y-3 overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl outline-none"
        role="dialog"
        aria-modal="true"
        aria-label="Período do Excel"
        tabindex="-1"
        novalidate
        @submit.prevent="gerar"
      >
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">Período do Excel</h3>
          <button type="button" class="rounded p-1 hover:bg-muted" title="Fechar" @click="emit('fechar')"><X class="h-4 w-4" /></button>
        </div>
        <div class="space-y-1">
          <label v-for="a in ATALHOS" :key="a.valor" class="flex h-7 cursor-pointer items-center gap-2 rounded px-1 text-sm hover:bg-muted/50">
            <input type="checkbox" class="size-4 accent-primary" :checked="atalho === a.valor" :data-atalho="a.valor" @change="escolher(a.valor, $event)" />
            {{ a.rotulo }}
          </label>
        </div>
        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            De
            <input v-model="periodo.de" type="date" class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground" data-campo="excel-de" @input="mudou = true" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Até
            <input v-model="periodo.ate" type="date" class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground" data-campo="excel-ate" @input="mudou = true" />
          </label>
        </div>
        <p v-if="aviso" class="flex items-center gap-2 text-xs text-destructive" role="alert" data-aviso="periodo">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ aviso }}
        </p>
        <div class="space-y-0.5 text-xs text-muted-foreground">
          <p data-conta-dias>{{ conta }}</p>
          <p>Sai com as colunas, o filtro e a busca da tela.</p>
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm" data-acao="cancelar" @click="emit('fechar')">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary" :disabled="!!erroDaTela || gerando" data-acao="gerar">
            <Loader2 v-if="gerando" class="mr-1 h-4 w-4 animate-spin" /><Download v-else class="mr-1 h-4 w-4" /> Gerar
          </button>
        </div>
      </form>
    </div>
  </Teleport>
</template>
