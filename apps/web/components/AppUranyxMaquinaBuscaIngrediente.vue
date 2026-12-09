<script setup lang="ts">
// App Uranyx › Smart Cooking › editor: a busca no catálogo de ingredientes (GET
// maquina/ingredientes, contrato 2, seção 6.3: os ingredientes de todas as
// receitas, sem acento e sem caixa, em qualquer idioma, e pelo número). Escolher
// um do catálogo leva o número dele (a máquina junta ingredientes pelo id);
// "novo ingrediente" fica sem número (a API do app procura pelo nome e, sem
// achar, dá um de 10000 a 19999 ao salvar).
import { Loader2, Plus, Search } from 'lucide-vue-next'
import { useAppUranyx } from '~/composables/useAppUranyx'
import { erroAppUranyx, urlArquivoMaquina, type IngredienteCatalogoMaquina } from '~/lib/appUranyx'

const props = withDefaults(defineProps<{ idioma: string; inicial?: string }>(), { inicial: '' })
const emit = defineEmits<{
  (e: 'escolher', item: IngredienteCatalogoMaquina): void
  (e: 'novo', nome: string): void
  (e: 'cancelar'): void
}>()

const { chamar } = useAppUranyx()

const ESPERA_MS = 300
const LIMITE = 20
const busca = ref(props.inicial)
const resultados = ref<IngredienteCatalogoMaquina[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)
let timer: ReturnType<typeof setTimeout> | null = null
let seq = 0

async function procurar() {
  timer = null
  const meu = ++seq
  carregando.value = true
  erro.value = null
  try {
    const q = busca.value.trim()
    const r = await chamar<IngredienteCatalogoMaquina[]>('maquina/ingredientes', {
      query: { idioma: props.idioma, limite: LIMITE, ...(q ? { busca: q.slice(0, 60) } : {}) },
    })
    if (meu !== seq) return
    resultados.value = Array.isArray(r) ? r : []
  } catch (e: any) {
    if (meu !== seq) return
    erro.value = erroAppUranyx(e, 'Não deu para buscar no catálogo').texto
  } finally {
    if (meu === seq) carregando.value = false
  }
}

function agendar() {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    void procurar()
  }, ESPERA_MS)
}

watch(busca, agendar)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
  seq++
})

const textoNovo = computed(() => busca.value.trim())

function escolher(item: IngredienteCatalogoMaquina) {
  emit('escolher', item)
}

function novo() {
  emit('novo', textoNovo.value)
}

// No fim: o onMounted dos testes roda na hora. Abre já com os mais usados.
onMounted(() => {
  void procurar()
})
</script>

<template>
  <div class="space-y-1.5 rounded-md border bg-background p-2 shadow-sm">
    <div class="relative">
      <Search class="absolute left-2 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
      <input
        v-model="busca"
        class="h-8 w-full rounded-md border bg-background pl-7 pr-2 text-sm"
        placeholder="Buscar no catálogo (nome ou número)…"
        aria-label="Buscar ingrediente no catálogo"
        maxlength="60"
        @keydown.esc.prevent="emit('cancelar')"
      />
    </div>
    <p v-if="erro" class="text-xs text-red-600 dark:text-red-400">{{ erro }}</p>
    <ul class="max-h-60 divide-y overflow-y-auto text-sm">
      <li v-for="i in resultados" :key="i.id">
        <button type="button" class="flex w-full items-center gap-2 px-1 py-1.5 text-left hover:bg-muted/50" @click="escolher(i)">
          <img v-if="urlArquivoMaquina(i.icone)" :src="urlArquivoMaquina(i.icone) || undefined" alt="" class="size-5 shrink-0" loading="lazy" />
          <span v-else class="size-5 shrink-0" />
          <span class="min-w-0 flex-1">
            {{ i.nome }}
            <span class="text-xs text-muted-foreground">· {{ i.categoria_rotulo || i.categoria_nome || 'sem categoria' }}<template v-if="i.idioma_nome && i.idioma_nome !== idioma"> · nome em {{ i.idioma_nome }}</template></span>
          </span>
          <span class="shrink-0 text-xs text-muted-foreground tabular-nums" :title="`Usado ${i.usos} vezes`">nº {{ i.id }}</span>
        </button>
      </li>
      <li v-if="!carregando && !resultados.length && !erro" class="px-1 py-1.5 text-xs text-muted-foreground">Nada no catálogo com esse nome.</li>
    </ul>
    <div class="flex flex-wrap items-center gap-2 border-t pt-1.5">
      <Loader2 v-if="carregando" class="size-4 animate-spin text-muted-foreground" />
      <button
        type="button"
        class="inline-flex items-center gap-1 text-xs font-medium underline disabled:opacity-50"
        :disabled="!textoNovo"
        :title="textoNovo ? '' : 'Escreva o nome primeiro'"
        @click="novo"
      >
        <Plus class="size-3" /> novo ingrediente{{ textoNovo ? ` "${textoNovo}"` : '' }}
      </button>
      <button type="button" class="ml-auto text-xs text-muted-foreground underline" @click="emit('cancelar')">cancelar</button>
    </div>
  </div>
</template>
