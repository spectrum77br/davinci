<script setup lang="ts">
// App Uranyx › Smart Cooking: as categorias das receitas da máquina, por
// idioma (GET maquina/categorias?idioma=). Muda o nome, a ordem e se está
// ativa (PUT maquina/categorias/{id}?idioma=, só o que mudou). A
// sincronização com o fornecedor não desfaz o que foi editado aqui.
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  diferencas, erroAppUranyx, IDIOMA_MAQUINA_LABEL, IDIOMAS_MAQUINA, inteiroOuNull, linhasDoErro,
  type CategoriaMaquina,
} from '~/lib/appUranyx'

const props = defineProps<{ open: boolean; idioma: string }>()
const emit = defineEmits<{ (e: 'update:open', v: boolean): void; (e: 'mudou'): void }>()

const { chamar } = useAppUranyx()
const toasts = useToasts()

type Linha = { nome: string; ordem: string | number; ativa: boolean }

const idiomaAtual = ref(props.idioma)
const lista = ref<CategoriaMaquina[]>([])
const forms = reactive<Record<string, Linha>>({})
const erros = reactive<Record<string, string[]>>({})
const salvando = ref<number | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)

function preencher(c: CategoriaMaquina) {
  forms[String(c.id)] = { nome: c.nome, ordem: c.ordem, ativa: c.ativa }
  erros[String(c.id)] = []
}

let seq = 0
async function carregar() {
  const meu = ++seq
  carregando.value = true
  erro.value = null
  try {
    const r = await chamar<CategoriaMaquina[]>('maquina/categorias', { query: { idioma: idiomaAtual.value } })
    if (meu !== seq) return
    lista.value = [...r].sort((a, b) => a.ordem - b.ordem || a.nome.localeCompare(b.nome, 'pt-BR'))
    for (const k of Object.keys(forms)) delete forms[k]
    for (const c of lista.value) preencher(c)
  } catch (e: any) {
    if (meu !== seq) return
    erro.value = erroAppUranyx(e, 'Não deu para carregar as categorias').texto
  } finally {
    if (meu === seq) carregando.value = false
  }
}

// Abre no idioma da lista da aba; trocar aqui não troca a aba.
watch(() => props.open, (aberta) => {
  if (!aberta) return
  // Idioma diferente: quem carrega é o watch do idioma, logo abaixo.
  if (idiomaAtual.value !== props.idioma) idiomaAtual.value = props.idioma
  else void carregar()
}, { immediate: true })
watch(idiomaAtual, () => {
  if (props.open) void carregar()
})

// O corpo do PUT (só o que mudou) e o que não deixa sair.
function corpoDe(c: CategoriaMaquina): { corpo: Partial<Linha>; problemas: string[] } {
  const f = forms[String(c.id)]
  const problemas: string[] = []
  if (!f) return { corpo: {}, problemas }
  const nome = f.nome.trim()
  const ordem = inteiroOuNull(f.ordem, 0, 10000)
  if (nome.length < 2) problemas.push('Nome: use pelo menos 2 letras.')
  if (ordem === null) problemas.push('Ordem: um número de 0 a 10000.')
  const corpo = diferencas<Record<string, unknown>>(
    { nome: c.nome, ordem: c.ordem, ativa: c.ativa },
    { nome, ordem, ativa: f.ativa },
  ) as Partial<Linha>
  return { corpo, problemas }
}

function mudou(c: CategoriaMaquina): boolean {
  return Object.keys(corpoDe(c).corpo).length > 0
}

async function salvar(c: CategoriaMaquina) {
  if (salvando.value !== null) return
  const { corpo, problemas } = corpoDe(c)
  erros[String(c.id)] = problemas
  if (problemas.length || !Object.keys(corpo).length) return
  salvando.value = c.id
  try {
    const nova = await chamar<CategoriaMaquina>(`maquina/categorias/${c.id}`, {
      method: 'PUT',
      query: { idioma: c.idioma || idiomaAtual.value },
      body: corpo,
    })
    const atual: CategoriaMaquina = { ...c, ...(nova && typeof nova === 'object' ? nova : {}) }
    const i = lista.value.findIndex((x) => x.id === c.id)
    if (i >= 0) lista.value.splice(i, 1, atual)
    preencher(atual)
    toasts.success('Categoria salva', atual.nome)
    emit('mudou')
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para salvar a categoria')
    erros[String(c.id)] = [er.texto, ...linhasDoErro(er)]
  } finally {
    salvando.value = null
  }
}

const pequeno = 'h-8 w-full rounded-md border bg-background px-2 text-sm'
</script>

<template>
  <AppUranyxGaveta
    :open="open"
    titulo="Categorias das receitas da máquina"
    subtitulo="Nome, ordem e se aparece na máquina, por idioma. A sincronização com o fornecedor não desfaz o que mudar aqui."
    largura="md"
    @update:open="(v) => emit('update:open', v)"
  >
    <label class="flex items-center gap-2 text-sm">
      <span class="text-muted-foreground">Idioma</span>
      <select v-model="idiomaAtual" class="h-9 rounded-md border bg-background px-2 text-sm">
        <option v-for="i in IDIOMAS_MAQUINA" :key="i" :value="i">{{ i }} · {{ IDIOMA_MAQUINA_LABEL[i] }}</option>
      </select>
    </label>

    <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{{ erro }}</div>
    <p v-if="carregando && !lista.length" class="py-6 text-center text-sm text-muted-foreground">Carregando…</p>
    <p v-else-if="!lista.length && !erro" class="py-6 text-center text-sm text-muted-foreground">
      Nenhuma categoria neste idioma.
    </p>

    <ul v-else class="space-y-2">
      <li v-for="c in lista" :key="c.id" class="space-y-1.5 rounded-md border p-2">
        <div v-if="forms[String(c.id)]" class="grid grid-cols-[4.5rem_1fr_auto] items-center gap-2">
          <input v-model="forms[String(c.id)].ordem" type="number" min="0" max="10000" step="1" :class="pequeno" :aria-label="`Ordem de ${c.nome}`" />
          <input v-model="forms[String(c.id)].nome" maxlength="120" :class="pequeno" :aria-label="`Nome de ${c.nome}`" />
          <label class="flex items-center gap-1.5 text-sm">
            <input v-model="forms[String(c.id)].ativa" type="checkbox" class="size-4" /> ativa
          </label>
        </div>
        <div class="flex items-center gap-2">
          <span class="text-xs text-muted-foreground">nº {{ c.id }}</span>
          <span v-if="c.editada" class="pill-warning">editada</span>
          <Button size="sm" variant="outline" class="ml-auto h-7" :disabled="salvando !== null || !mudou(c)" @click="salvar(c)">
            {{ salvando === c.id ? 'Salvando…' : 'Salvar' }}
          </Button>
        </div>
        <p v-for="(l, i) in erros[String(c.id)] || []" :key="i" class="text-xs text-red-700 dark:text-red-300">{{ l }}</p>
      </li>
    </ul>

    <template #rodape>
      <Button variant="ghost" class="ml-auto" @click="emit('update:open', false)">Fechar</Button>
    </template>
  </AppUranyxGaveta>
</template>
