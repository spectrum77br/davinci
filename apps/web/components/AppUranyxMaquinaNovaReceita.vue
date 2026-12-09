<script setup lang="ts">
// App Uranyx › Smart Cooking: "Nova receita" (contrato 2, seção 6.6). Em
// branco (idioma e categoria) ou duplicando uma que já existe, de qualquer
// origem e idioma (busca por nome ou número em todos os idiomas). POST
// maquina/receitas → a receita nasce em rascunho, com um número de 20000 a
// 32767, e a tela abre o editor (`criada`). 409 = acabaram os números: a
// mensagem da API do app aparece como veio.
import { Copy, FilePlus2, Loader2, Search } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  carregarCategoriasMaquina, erroAppUranyx, IDIOMA_MAQUINA_LABEL, IDIOMA_RECEITA_LOCAL_PADRAO, linhasDoErro,
  LIMITES_RECEITA_LOCAL, ORIGEM_RECEITA_MAQUINA_LABEL, rotulo, urlArquivoMaquina,
  type AlvoReceitaMaquina, type CategoriaMaquina, type ReceitaLocalMaquina, type ReceitaMaquinaResumo,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  open: boolean
  // Os idiomas em que se cria receita nossa (do resumo).
  idiomas: string[]
  recuo?: Record<string, string[]> | null
  // Abre já duplicando esta (o botão da gaveta).
  origem?: (AlvoReceitaMaquina & { nome?: string; origem?: string | null }) | null
}>(), { recuo: null, origem: null })
const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'criada', r: ReceitaLocalMaquina): void
}>()

const { chamar } = useAppUranyx()
const toasts = useToasts()

type Modo = 'branco' | 'duplicar'
const modo = ref<Modo>('branco')
const idioma = ref(IDIOMA_RECEITA_LOCAL_PADRAO)
const nome = ref('')
const categoriaId = ref<number | ''>('')

const categorias = ref<CategoriaMaquina[]>([])
const carregandoCategorias = ref(false)

const busca = ref('')
const resultados = ref<ReceitaMaquinaResumo[]>([])
const buscando = ref(false)
const erroBusca = ref<string | null>(null)
const escolhida = ref<(AlvoReceitaMaquina & { nome?: string; origem?: string | null }) | null>(null)

const criando = ref(false)
const erro = ref<string | null>(null)
const errosCampos = ref<string[]>([])

const MAX_RESULTADOS = 30
const ESPERA_MS = 300
let timer: ReturnType<typeof setTimeout> | null = null
let seqBusca = 0
let seqCategorias = 0

const idiomasOk = computed(() => (props.idiomas.length ? props.idiomas : [IDIOMA_RECEITA_LOCAL_PADRAO]))

async function carregarCategorias() {
  const meu = ++seqCategorias
  carregandoCategorias.value = true
  try {
    const c = await carregarCategoriasMaquina(chamar, idioma.value, props.recuo)
    if (meu !== seqCategorias) return
    categorias.value = c
    const ativas = ordenadas.value.filter((x) => x.ativa)
    if (!categoriaId.value || !c.some((x) => x.id === categoriaId.value)) categoriaId.value = ativas[0]?.id ?? ''
  } catch {
    // Sem as categorias, a API do app escolhe a primeira ativa.
    if (meu === seqCategorias) categorias.value = []
  } finally {
    if (meu === seqCategorias) carregandoCategorias.value = false
  }
}

const ordenadas = computed(() => [...categorias.value].sort((a, b) => a.ordem - b.ordem || a.id - b.id))

async function procurar() {
  timer = null
  const q = busca.value.trim()
  const meu = ++seqBusca
  if (!q) {
    resultados.value = []
    buscando.value = false
    return
  }
  buscando.value = true
  erroBusca.value = null
  try {
    // Sem `idioma`: todas as versões, de todas as origens.
    const r = await chamar<ReceitaMaquinaResumo[]>('maquina/receitas', { query: { busca: q.slice(0, 80) } })
    if (meu !== seqBusca) return
    resultados.value = (Array.isArray(r) ? r : []).slice(0, MAX_RESULTADOS)
  } catch (e: any) {
    if (meu !== seqBusca) return
    erroBusca.value = erroAppUranyx(e, 'Não deu para buscar as receitas').texto
  } finally {
    if (meu === seqBusca) buscando.value = false
  }
}

watch(busca, () => {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    void procurar()
  }, ESPERA_MS)
})

watch(idioma, () => {
  if (props.open) void carregarCategorias()
})

// Abrir: limpa o que ficou da vez anterior; com `origem`, já duplicando ela.
watch(() => props.open, (aberta) => {
  if (!aberta) return
  erro.value = null
  errosCampos.value = []
  nome.value = ''
  idioma.value = idiomasOk.value.includes(IDIOMA_RECEITA_LOCAL_PADRAO) ? IDIOMA_RECEITA_LOCAL_PADRAO : idiomasOk.value[0]
  if (props.origem) {
    modo.value = 'duplicar'
    escolhida.value = { ...props.origem }
    busca.value = ''
    resultados.value = []
  } else {
    modo.value = 'branco'
    escolhida.value = null
  }
  void carregarCategorias()
}, { immediate: true })

function escolher(r: ReceitaMaquinaResumo) {
  escolhida.value = { id: r.id, idioma: r.idioma, nome: r.nome, origem: r.origem }
}

const podeCriar = computed(() => !criando.value && (modo.value === 'branco' || !!escolhida.value))

async function criar() {
  if (!podeCriar.value) return
  criando.value = true
  erro.value = null
  errosCampos.value = []
  const corpo: Record<string, unknown> = { idioma: idioma.value }
  const n = nome.value.trim()
  if (n) corpo.nome = n.slice(0, LIMITES_RECEITA_LOCAL.nome)
  if (modo.value === 'branco') {
    if (categoriaId.value) corpo.categoria_id = categoriaId.value
  } else if (escolhida.value) {
    corpo.duplicar = { id: escolhida.value.id, idioma: escolhida.value.idioma }
  }
  try {
    const r = await chamar<ReceitaLocalMaquina>('maquina/receitas', { method: 'POST', body: corpo })
    toasts.success('Receita criada', `nº ${r.id} (${r.idioma}), em rascunho: nenhuma máquina recebe até pôr em teste ou publicar.`)
    emit('criada', r)
    emit('update:open', false)
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para criar a receita')
    erro.value = er.status === 404 && corpo.duplicar ? 'A receita de origem não existe mais (atualize a lista).' : er.texto
    errosCampos.value = linhasDoErro(er)
  } finally {
    criando.value = false
  }
}

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
  seqBusca++
  seqCategorias++
})

const campo = 'h-9 w-full rounded-md border bg-background px-2 text-sm'
</script>

<template>
  <AppUranyxGaveta
    :open="open"
    titulo="Nova receita"
    subtitulo="Receita nossa: nasce em rascunho, com um número de 20000 a 32767."
    largura="md"
    @update:open="(v) => emit('update:open', v)"
  >
    <div class="inline-flex rounded-md border p-0.5" role="tablist">
      <button
        type="button"
        role="tab"
        :aria-selected="modo === 'branco'"
        class="inline-flex items-center gap-1 rounded px-3 py-1.5 text-sm"
        :class="modo === 'branco' ? 'bg-muted font-medium' : 'text-muted-foreground'"
        @click="modo = 'branco'"
      >
        <FilePlus2 class="size-4" /> Em branco
      </button>
      <button
        type="button"
        role="tab"
        :aria-selected="modo === 'duplicar'"
        class="inline-flex items-center gap-1 rounded px-3 py-1.5 text-sm"
        :class="modo === 'duplicar' ? 'bg-muted font-medium' : 'text-muted-foreground'"
        @click="modo = 'duplicar'"
      >
        <Copy class="size-4" /> Duplicar
      </button>
    </div>

    <section class="space-y-3">
      <div class="grid gap-3 sm:grid-cols-2">
        <label class="space-y-1 text-sm">
          <span class="text-muted-foreground">Idioma da receita nova</span>
          <select v-model="idioma" :class="campo">
            <option v-for="i in idiomasOk" :key="i" :value="i">{{ i }} · {{ IDIOMA_MAQUINA_LABEL[i] ?? i }}</option>
          </select>
        </label>
        <label v-if="modo === 'branco'" class="space-y-1 text-sm">
          <span class="text-muted-foreground">Categoria</span>
          <select v-model.number="categoriaId" :class="campo" :disabled="carregandoCategorias">
            <option v-if="!ordenadas.length" value="">{{ carregandoCategorias ? 'carregando…' : 'a primeira ativa' }}</option>
            <option v-for="c in ordenadas" :key="c.id" :value="c.id">{{ c.nome }}{{ c.ativa ? '' : ' (inativa)' }}</option>
          </select>
        </label>
      </div>
      <label class="block space-y-1 text-sm">
        <span class="text-muted-foreground">Nome (opcional)</span>
        <input
          v-model="nome"
          :maxlength="LIMITES_RECEITA_LOCAL.nome"
          :class="campo"
          :placeholder="modo === 'branco' ? 'Nova receita' : escolhida?.nome ? `${escolhida.nome} (cópia)` : 'o nome da origem + (cópia)'"
        />
      </label>
    </section>

    <section v-if="modo === 'duplicar'" class="space-y-2">
      <p class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
        Duplicar cria OUTRA receita: as duas aparecem na máquina. Para substituir a do fornecedor, oculte a original.
      </p>
      <div v-if="escolhida" class="flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-sm">
        <span class="min-w-0 flex-1">
          Duplicar <b>{{ escolhida.nome || `nº ${escolhida.id}` }}</b>
          <span class="text-muted-foreground"> · nº {{ escolhida.id }} · {{ escolhida.idioma }}<template v-if="escolhida.origem"> · {{ rotulo(ORIGEM_RECEITA_MAQUINA_LABEL, escolhida.origem) }}</template></span>
        </span>
        <button type="button" class="text-xs underline" @click="escolhida = null">trocar</button>
      </div>
      <template v-else>
        <div class="relative">
          <Search class="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            class="h-9 w-full rounded-md border bg-background pl-8 pr-3 text-sm"
            placeholder="Nome ou número, em qualquer idioma…"
            aria-label="Buscar a receita a duplicar"
          />
        </div>
        <p v-if="erroBusca" class="text-xs text-red-600 dark:text-red-400">{{ erroBusca }}</p>
        <p v-if="buscando" class="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 class="size-3 animate-spin" /> buscando…</p>
        <ul v-if="resultados.length" class="max-h-80 divide-y overflow-y-auto rounded-md border text-sm">
          <li v-for="r in resultados" :key="`${r.id}:${r.idioma}`">
            <button type="button" class="flex w-full items-center gap-2 px-2 py-1.5 text-left hover:bg-muted/50" @click="escolher(r)">
              <img v-if="urlArquivoMaquina(r.imagem)" :src="urlArquivoMaquina(r.imagem) || undefined" alt="" class="h-8 w-12 shrink-0 rounded object-cover" loading="lazy" />
              <span v-else class="h-8 w-12 shrink-0 rounded bg-muted" />
              <span class="min-w-0 flex-1">
                <span class="block truncate">{{ r.nome }}</span>
                <span class="text-xs text-muted-foreground">nº {{ r.id }} · <span class="font-mono">{{ r.idioma }}</span> · {{ rotulo(ORIGEM_RECEITA_MAQUINA_LABEL, r.origem) }}</span>
              </span>
            </button>
          </li>
        </ul>
        <p v-else-if="busca.trim() && !buscando && !erroBusca" class="text-xs text-muted-foreground">Nada com esse nome ou número.</p>
      </template>
    </section>

    <div v-if="erro" class="space-y-0.5 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      <p>{{ erro }}</p>
      <p v-for="(l, i) in errosCampos" :key="i">{{ l }}</p>
    </div>

    <template #rodape>
      <Button variant="ghost" class="ml-auto" @click="emit('update:open', false)">Cancelar</Button>
      <Button :disabled="!podeCriar" @click="criar">
        <Loader2 v-if="criando" class="mr-1 size-4 animate-spin" />
        {{ criando ? 'Criando…' : modo === 'branco' ? 'Criar e abrir o editor' : 'Duplicar e abrir o editor' }}
      </Button>
    </template>
  </AppUranyxGaveta>
</template>
