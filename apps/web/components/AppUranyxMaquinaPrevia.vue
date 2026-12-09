<script setup lang="ts">
// App Uranyx › Smart Cooking: "como a máquina recebe" uma receita (GET
// maquina/receitas/{id}/previa, contrato 2, seção 6.11), resolvido como o
// /iot/api responderia, sem registrar chamada. Escolhe o que a máquina pede
// (language, como ela pede: pt-PT por padrão), o modelo (JS6008 ou 6008), se
// conta como máquina de teste e um idioma a "simular publicada" (só para ver
// o formato). Mostra a linha servida e o porquê (ou por que nenhuma), as
// listas com a posição, o item formatado e os bytes do recipe/detail.
import { Check, Copy, Loader2, RefreshCw } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  DEVICE_CODES_MAQUINA, erroAppUranyx, IDIOMAS_PREVIA_MAQUINA, macMaquina, MAC_MAQUINA,
  SITUACAO_LINHA_MAQUINA_LABEL, type CategoriaMaquina, type PreviaMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  open: boolean
  id: number | null
  nome?: string
  // Os idiomas que a receita tem (para o "simular publicada").
  idiomas?: string[]
  categorias?: CategoriaMaquina[]
}>(), { nome: '', idiomas: () => [], categorias: () => [] })
const emit = defineEmits<{ (e: 'update:open', v: boolean): void }>()

const { chamar } = useAppUranyx()

const language = ref('pt-PT')
const deviceCode = ref(DEVICE_CODES_MAQUINA[0])
const deviceId = ref('')
const comoTeste = ref(false)
const simular = ref('')

const previa = ref<PreviaMaquina | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
const verBytes = ref(false)
const copiado = ref(false)

const macInvalido = computed(() => !!deviceId.value.trim() && !MAC_MAQUINA.test(macMaquina(deviceId.value)))

let seq = 0
async function carregar() {
  if (!props.id || macInvalido.value) return
  const meu = ++seq
  carregando.value = true
  erro.value = null
  try {
    const mac = macMaquina(deviceId.value)
    const r = await chamar<PreviaMaquina>(`maquina/receitas/${props.id}/previa`, {
      query: {
        language: language.value,
        device_code: deviceCode.value,
        teste: comoTeste.value ? 1 : 0,
        ...(mac ? { device_id: mac } : {}),
        ...(simular.value ? { simular: simular.value } : {}),
      },
    })
    if (meu !== seq) return
    previa.value = r
  } catch (e: any) {
    if (meu !== seq) return
    previa.value = null
    erro.value = erroAppUranyx(e, 'Não deu para montar a prévia').texto
  } finally {
    if (meu === seq) carregando.value = false
  }
}

watch(() => [props.open, props.id] as const, ([aberta]) => {
  if (!aberta) return
  verBytes.value = false
  void carregar()
}, { immediate: true })

watch([language, deviceCode, comoTeste, simular], () => {
  if (props.open) void carregar()
})

function nomeCategoria(id: number): string {
  return props.categorias.find((c) => c.id === id)?.nome ?? `categoria ${id}`
}

const itemFormatado = computed(() => (previa.value?.item ? JSON.stringify(previa.value.item, null, 2) : ''))

// Servida, mas em nenhuma lista (a categoria dela está desativada): a máquina
// abre a receita pelo número, só que quem navega pelas categorias não a acha.
const foraDasListas = computed(() => {
  const p = previa.value
  if (!p?.servida || p.listas.length) return null
  return p.motivo_ausente || 'em nenhuma categoria ativa'
})

let timerCopiado: ReturnType<typeof setTimeout> | null = null
async function copiar() {
  const texto = verBytes.value ? (previa.value?.corpo_detalhe ?? '') : itemFormatado.value
  if (!texto) return
  try {
    await navigator.clipboard.writeText(texto)
    copiado.value = true
    if (timerCopiado) clearTimeout(timerCopiado)
    timerCopiado = setTimeout(() => {
      copiado.value = false
    }, 2000)
  } catch {
    erro.value = 'O navegador não deixou copiar: selecione o texto e copie à mão.'
  }
}

onBeforeUnmount(() => {
  if (timerCopiado) clearTimeout(timerCopiado)
  seq++
})
</script>

<template>
  <AppUranyxGaveta
    :open="open"
    :titulo="nome ? `Prévia: ${nome}` : 'Prévia'"
    :subtitulo="id ? `Como a máquina recebe a receita nº ${id}` : undefined"
    @update:open="(v) => emit('update:open', v)"
  >
    <section class="space-y-3">
      <div class="grid gap-3 sm:grid-cols-2">
        <label class="space-y-1 text-sm">
          <span class="text-muted-foreground">A máquina pede (language)</span>
          <select v-model="language" class="h-9 w-full rounded-md border bg-background px-2 text-sm">
            <option v-for="o in IDIOMAS_PREVIA_MAQUINA" :key="o.valor" :value="o.valor">{{ o.label }}</option>
          </select>
        </label>
        <label class="space-y-1 text-sm">
          <span class="text-muted-foreground">Modelo (device_code)</span>
          <select v-model="deviceCode" class="h-9 w-full rounded-md border bg-background px-2 text-sm">
            <option v-for="c in DEVICE_CODES_MAQUINA" :key="c" :value="c">{{ c }}</option>
          </select>
        </label>
        <label class="space-y-1 text-sm">
          <span class="text-muted-foreground">MAC da máquina (opcional)</span>
          <input
            v-model="deviceId"
            class="h-9 w-full rounded-md border bg-background px-2 font-mono text-sm"
            placeholder="AABBCCDDEEFF"
            maxlength="17"
            @keydown.enter.prevent="carregar"
            @blur="carregar"
          />
          <span v-if="macInvalido" class="block text-xs text-red-600 dark:text-red-400">Use o MAC da máquina: 12 caracteres de 0-9 e A-F.</span>
        </label>
        <label class="space-y-1 text-sm">
          <span class="text-muted-foreground">Simular publicada (só nesta prévia)</span>
          <select v-model="simular" class="h-9 w-full rounded-md border bg-background px-2 text-sm">
            <option value="">não simular</option>
            <option v-for="i in idiomas" :key="i" :value="i">{{ i }}</option>
          </select>
        </label>
      </div>
      <div class="flex flex-wrap items-center gap-3">
        <label class="flex items-center gap-2 text-sm">
          <input v-model="comoTeste" type="checkbox" class="size-4" /> como máquina de teste
        </label>
        <Button type="button" size="sm" variant="ghost" class="ml-auto" :disabled="carregando || !id" @click="carregar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> atualizar
        </Button>
      </div>
    </section>

    <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{{ erro }}</div>
    <p v-if="carregando && !previa" class="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 class="size-4 animate-spin" /> montando…</p>

    <template v-if="previa">
      <section class="space-y-1.5 text-sm">
        <h3 class="font-semibold">O que a máquina recebe</h3>
        <p v-if="previa.servida" class="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          A versão <b class="font-mono">{{ previa.servida.idioma }}</b> ({{ SITUACAO_LINHA_MAQUINA_LABEL[previa.servida.situacao] ?? previa.servida.situacao }}),
          como <span class="font-mono">{{ previa.servida.language }}</span>: {{ previa.servida.motivo }}.
        </p>
        <p v-if="foraDasListas" class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          Mas ela não aparece em nenhuma lista da máquina: {{ foraDasListas }}. Quem navega pelas categorias não a encontra.
        </p>
        <p v-if="!previa.servida" class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          Nenhuma versão chega a esta máquina{{ previa.motivo_ausente ? `: ${previa.motivo_ausente}` : '' }}.
        </p>
        <ul class="text-xs text-muted-foreground">
          <li>Pedido: <span class="font-mono">{{ previa.pedido.language }}</span> · {{ previa.pedido.device_code }}<template v-if="previa.pedido.device_id"> · {{ previa.pedido.device_id }}</template></li>
          <li>{{ previa.pedido.maquina_de_teste ? 'Conta como máquina de teste.' : 'Máquina comum (não de teste).' }}</li>
          <li v-if="!previa.pedido.rotas_locais" class="text-amber-700 dark:text-amber-400">As rotas de receita ainda vão ao fornecedor: nenhuma máquina vê receita nossa.</li>
          <li v-else-if="!previa.pedido.idioma_com_copia">Este idioma não tem cópia aqui: a máquina recebe do fornecedor.</li>
        </ul>
      </section>

      <section v-if="previa.listas.length" class="space-y-1 text-sm">
        <h3 class="font-semibold">Nas listas</h3>
        <ul class="text-xs">
          <li v-for="l in previa.listas" :key="l.category_id">
            {{ nomeCategoria(l.category_id) }}: posição {{ l.posicao }} de {{ l.total }}
          </li>
        </ul>
      </section>

      <section v-if="previa.item || previa.corpo_detalhe || previa.detalhe" class="space-y-1.5 text-sm">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="font-semibold">{{ verBytes ? 'Os bytes do recipe/detail' : 'O item das listas' }}</h3>
          <button v-if="previa.corpo_detalhe" type="button" class="text-xs underline" @click="verBytes = !verBytes">
            {{ verBytes ? 'ver o item' : 'Ver os bytes' }}
          </button>
          <Button type="button" size="sm" variant="outline" class="ml-auto" :disabled="!(verBytes ? previa.corpo_detalhe : itemFormatado)" @click="copiar">
            <Check v-if="copiado" class="mr-1 size-4" /><Copy v-else class="mr-1 size-4" /> {{ copiado ? 'Copiado' : 'Copiar' }}
          </Button>
        </div>
        <pre v-if="verBytes" class="max-h-[50vh] overflow-auto whitespace-pre-wrap break-all rounded-md border bg-muted/30 p-2 font-mono text-xs">{{ previa.corpo_detalhe }}</pre>
        <pre v-else-if="itemFormatado" class="max-h-[50vh] overflow-auto rounded-md border bg-muted/30 p-2 font-mono text-xs">{{ itemFormatado }}</pre>
        <pre v-else-if="previa.detalhe" class="max-h-[50vh] overflow-auto rounded-md border bg-muted/30 p-2 font-mono text-xs">{{ JSON.stringify(previa.detalhe, null, 2) }}</pre>
      </section>
    </template>
  </AppUranyxGaveta>
</template>
