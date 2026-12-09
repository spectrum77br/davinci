<script setup lang="ts">
// App Uranyx › Smart Cooking: a gaveta de uma receita da máquina, numa versão
// (id + idioma). Edita só os TEXTOS (nome, descrição, dica do chef,
// dificuldade, categoria, publicada e, em cada porção, quantidade/unidade,
// grupos, ingredientes e a descrição dos passos); o modo, o utensílio e os
// parâmetros de cozimento de cada passo só se leem. O PUT leva só o que mudou
// (nas porções, só o campo que mudou, na posição dele). A primeira edição
// copia a receita inteira (parâmetros inclusive) e a máquina passa a receber
// essa cópia: quando o fornecedor muda a receita depois, a gaveta avisa
// (`mudou_no_fornecedor`) e mostra os textos de lá.
// Na versão pt-PT, "Traduzir para pt-BR" cria a cópia editável e abre ela
// aqui (409 = a cópia já existe: abre a que existe). A tradução, ou a receita
// criada aqui, se apaga; a do fornecedor só se oculta (desmarcar "Publicada").
// Enquanto salva, traduz ou apaga, as outras versões não abrem; e a resposta
// que chega depois de a gaveta trocar de versão não cai na versão nova.
import { Languages, Trash2 } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  carregarCategoriasMaquina, corpoReceitaMaquina, dataHora, erroAppUranyx, formReceitaMaquina, IDIOMA_MAQUINA_LABEL,
  linhasDoErro, MODO_PASSO_MAQUINA_LABEL, opcoesDificuldadeMaquina, ORIGEM_RECEITA_MAQUINA_LABEL, parametrosTexto,
  receitaDoFornecedor, rotulo, textoMaquina, urlArquivoMaquina, UTENSILIO_MAQUINA_LABEL,
  type AlvoReceitaMaquina, type CategoriaMaquina, type FormReceitaMaquina, type ReceitaMaquina,
} from '~/lib/appUranyx'

// `recuo`: o recuo de idioma do servidor IoT (do resumo). Na tradução pt-BR, as
// categorias que ainda não têm nome pt-BR vêm do pt-PT.
const props = defineProps<{ open: boolean; alvo: AlvoReceitaMaquina | null; recuo?: Record<string, string[]> | null }>()
const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'salva', r: ReceitaMaquina): void
  (e: 'apagada', a: AlvoReceitaMaquina): void
  (e: 'traduzida', r: ReceitaMaquina): void
  (e: 'abrir', a: AlvoReceitaMaquina): void
}>()

const { chamar } = useAppUranyx()
const toasts = useToasts()

const receita = ref<ReceitaMaquina | null>(null)
const categorias = ref<CategoriaMaquina[]>([])
const form = reactive<FormReceitaMaquina>({
  nome: '', descricao: '', dica_do_chef: '', dificuldade: '', categoria_id: '', publicada: false, porcoes: [],
})
const carregando = ref(false)
const erroCarga = ref<string | null>(null)
const salvando = ref(false)
const traduzindo = ref(false)
const apagando = ref(false)
const erros = ref<string[]>([])
// O quadro de erros fica no topo da gaveta: quem salvou lá embaixo precisa vê-lo.
const caixaErros = ref<HTMLElement | null>(null)
watch(erros, (v) => {
  if (v.length) void nextTick(() => caixaErros.value?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }))
})

function preencher(r: ReceitaMaquina) {
  receita.value = r
  Object.assign(form, formReceitaMaquina(r))
  erros.value = []
}

let seq = 0
async function carregar() {
  const a = props.alvo
  if (!a) return
  const meu = ++seq
  carregando.value = true
  erroCarga.value = null
  receita.value = null
  erros.value = []
  try {
    const [r, c] = await Promise.all([
      chamar<ReceitaMaquina>(`maquina/receitas/${a.id}`, { query: { idioma: a.idioma } }),
      // Sem as categorias a receita ainda abre (a dela continua na lista).
      carregarCategoriasMaquina(chamar, a.idioma, props.recuo).catch(() => [] as CategoriaMaquina[]),
    ])
    if (meu !== seq) return
    categorias.value = c
    preencher(r)
  } catch (e: any) {
    if (meu !== seq) return
    erroCarga.value = erroAppUranyx(e, 'Não deu para abrir a receita').texto
  } finally {
    if (meu === seq) carregando.value = false
  }
}
watch(() => [props.open, props.alvo?.id, props.alvo?.idioma], () => {
  if (props.open && props.alvo) void carregar()
}, { immediate: true })

const opcoesCategoria = computed(() => {
  const lista = [...categorias.value]
    .sort((a, b) => a.ordem - b.ordem || a.nome.localeCompare(b.nome, 'pt-BR'))
    .map((c) => ({ valor: String(c.id), label: c.ativa ? c.nome : `${c.nome} (inativa)` }))
  const r = receita.value
  if (r?.categoria_id != null && !lista.some((o) => o.valor === String(r.categoria_id))) {
    lista.push({ valor: String(r.categoria_id), label: r.categoria_nome || `Categoria ${r.categoria_id}` })
  }
  return lista
})
const dificuldades = computed(() => opcoesDificuldadeMaquina(receita.value?.dificuldade))
const doFornecedor = computed(() => receitaDoFornecedor(receita.value))
const podeTraduzir = computed(() => receita.value?.idioma === 'pt-PT' && !(receita.value.idiomas ?? []).includes('pt-BR'))
const mudou = computed(() => (receita.value ? Object.keys(corpoReceitaMaquina(receita.value, form).corpo).length > 0 : false))
const imagem = computed(() => urlArquivoMaquina(receita.value?.imagem))

const ocupado = computed(() => salvando.value || traduzindo.value || apagando.value)

const subtitulo = computed(() => {
  const r = receita.value
  if (!r) return props.alvo ? `${props.alvo.idioma} · carregando…` : ''
  const partes = [
    `${r.idioma} · ${IDIOMA_MAQUINA_LABEL[r.idioma] ?? r.idioma}`,
    rotulo(ORIGEM_RECEITA_MAQUINA_LABEL, r.origem),
    r.sumiu
      ? 'saiu do fornecedor: não aparece na máquina'
      : r.publicada ? 'aparece na máquina' : 'oculta: não aparece na máquina',
  ]
  return partes.filter((p) => p && p !== '—').join(' · ')
})

// Os textos do fornecedor que diferem desta versão (quando lá mudou depois da edição).
const textosDoFornecedor = computed(() => {
  const r = receita.value
  const f = r?.fornecedor
  if (!r || !f) return []
  return [
    { campo: 'Nome', texto: f.nome, igual: textoMaquina(f.nome) === textoMaquina(r.nome) },
    { campo: 'Descrição', texto: f.descricao, igual: textoMaquina(f.descricao) === textoMaquina(r.descricao) },
    { campo: 'Dica do chef', texto: f.dica_do_chef, igual: textoMaquina(f.dica_do_chef) === textoMaquina(r.dica_do_chef) },
  ].filter((x) => !x.igual && textoMaquina(x.texto))
})

function trocarIdioma(idioma: string) {
  const r = receita.value
  if (!r || idioma === r.idioma || ocupado.value) return
  if (mudou.value && !window.confirm('As mudanças não salvas nesta versão se perdem. Abrir a outra assim mesmo?')) return
  emit('abrir', { id: r.id, idioma })
}

async function salvar() {
  const r = receita.value
  if (!r || ocupado.value) return
  const { corpo, problemas } = corpoReceitaMaquina(r, form)
  erros.value = problemas
  if (problemas.length) return
  if (!Object.keys(corpo).length) {
    emit('update:open', false)
    return
  }
  salvando.value = true
  // A gaveta pode ter trocado de versão (ou recarregado) até a resposta chegar:
  // aí ela não fecha nem mostra o erro na versão que está aberta agora.
  const meu = seq
  try {
    const resp = await chamar<ReceitaMaquina>(`maquina/receitas/${r.id}`, { method: 'PUT', query: { idioma: r.idioma }, body: corpo })
    const nova: ReceitaMaquina = { ...r, ...(resp && typeof resp === 'object' ? resp : {}) }
    emit('salva', nova)
    toasts.success('Receita salva', nova.publicada ? `${nova.nome} (${nova.idioma})` : `${nova.nome} (${nova.idioma}): oculta, não aparece na máquina.`)
    if (meu === seq) emit('update:open', false)
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para salvar a receita')
    if (meu === seq) erros.value = [er.texto, ...linhasDoErro(er)]
    else toasts.error(`Não deu para salvar ${r.nome} (${r.idioma})`, [er.texto, ...linhasDoErro(er)])
  } finally {
    salvando.value = false
  }
}

async function traduzir() {
  const r = receita.value
  if (!r || ocupado.value) return
  if (mudou.value && !window.confirm('As mudanças não salvas nesta versão (pt-PT) se perdem. Traduzir assim mesmo?')) return
  traduzindo.value = true
  const meu = seq
  try {
    const copia = await chamar<ReceitaMaquina>(`maquina/receitas/${r.id}/traduzir`, {
      method: 'POST',
      query: { de: 'pt-PT', para: 'pt-BR' },
    })
    emit('traduzida', copia)
    toasts.success(
      'Cópia em pt-BR criada',
      copia?.publicada === false
        ? 'Revise os textos para o português do Brasil, marque "Publicada" e salve: até lá a máquina segue com o pt-PT.'
        : 'Revise os textos para o português do Brasil e salve.',
    )
    if (meu === seq) emit('abrir', { id: copia?.id ?? r.id, idioma: copia?.idioma || 'pt-BR' })
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para traduzir')
    if (er.status === 409) {
      toasts.info('Já existe a versão pt-BR', meu === seq ? 'Abrindo ela para editar.' : `${r.nome}: abra a versão pt-BR para editar.`)
      if (meu === seq) emit('abrir', { id: r.id, idioma: 'pt-BR' })
    } else {
      toasts.error('Não deu para traduzir', [er.texto, ...linhasDoErro(er)])
    }
  } finally {
    traduzindo.value = false
  }
}

async function apagar() {
  const r = receita.value
  if (!r || doFornecedor.value || ocupado.value) return
  const oQue = r.origem === 'traducao' ? `a tradução ${r.idioma} de` : `a versão ${r.idioma} de`
  const volta = r.idioma === 'pt-BR' && (r.idiomas ?? []).includes('pt-PT') ? ' A máquina volta a mostrar a versão pt-PT.' : ''
  if (!window.confirm(`Apagar ${oQue} "${r.nome}"? Não dá para desfazer.${volta}`)) return
  apagando.value = true
  const meu = seq
  try {
    await chamar(`maquina/receitas/${r.id}`, { method: 'DELETE', query: { idioma: r.idioma } })
    emit('apagada', { id: r.id, idioma: r.idioma })
    toasts.success('Tradução apagada', `${r.nome} (${r.idioma})`)
    if (meu === seq) emit('update:open', false)
  } catch (e: any) {
    toasts.error('Não deu para apagar', erroAppUranyx(e, 'Não deu para apagar').texto)
  } finally {
    apagando.value = false
  }
}

const campo = 'h-9 w-full rounded-md border bg-background px-2 text-sm'
const area = 'w-full rounded-md border bg-background px-2 py-1.5 text-sm'
const pequeno = 'h-8 w-full rounded-md border bg-background px-2 text-sm'
</script>

<template>
  <AppUranyxGaveta
    :open="open"
    :titulo="receita ? receita.nome : 'Receita da máquina'"
    :subtitulo="subtitulo"
    @update:open="(v) => emit('update:open', v)"
  >
    <template #cabecalho-extra>
      <span v-if="receita?.editada" class="pill-warning" title="Editada aqui: a máquina recebe a cópia daqui (parâmetros de cozimento inclusive) e a sincronização com o fornecedor não troca">editada</span>
      <span v-if="receita?.mudou_no_fornecedor" class="pill-danger">mudou no fornecedor</span>
      <span v-if="receita?.sumiu" class="pill-danger">saiu do fornecedor</span>
      <span v-else-if="receita && !receita.publicada" class="pill-muted">oculta</span>
    </template>

    <p v-if="carregando" class="py-10 text-center text-sm text-muted-foreground">Carregando a receita…</p>
    <div v-else-if="erroCarga" class="space-y-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      <p>{{ erroCarga }}</p>
      <Button size="sm" variant="outline" @click="carregar">Tentar de novo</Button>
    </div>

    <template v-else-if="receita">
      <div v-if="erros.length" ref="caixaErros" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
        <p v-for="(l, i) in erros" :key="i">{{ l }}</p>
      </div>

      <div v-if="receita.mudou_no_fornecedor" class="space-y-1 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
        <p v-if="receita.origem === 'traducao'">
          A receita de origem ({{ receita.idioma_origem || 'pt-PT' }}) mudou no fornecedor depois desta tradução. Esta versão
          continua com os textos e os parâmetros de cozimento (tempos, temperaturas, velocidades) de quando foi traduzida:
          confira a de origem.
        </p>
        <p v-else>
          O fornecedor mudou esta receita depois da edição feita aqui. A máquina continua recebendo a versão editada, com os
          parâmetros de cozimento (tempos, temperaturas, velocidades) de quando ela foi editada: a sincronização não mexe nela.
        </p>
        <details v-if="textosDoFornecedor.length" class="text-xs">
          <summary class="cursor-pointer">Os textos do fornecedor agora</summary>
          <dl class="mt-1 space-y-1">
            <div v-for="t in textosDoFornecedor" :key="t.campo">
              <dt class="font-semibold">{{ t.campo }}</dt>
              <dd class="whitespace-pre-line">{{ t.texto }}</dd>
            </div>
          </dl>
        </details>
      </div>
      <div v-if="receita.sumiu" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
        O fornecedor tirou {{ receita.origem === 'traducao' ? 'a receita de origem' : 'esta receita' }}: a máquina não a recebe
        mais, mesmo marcada como publicada. Se ela voltar ao fornecedor, volta à máquina.
      </div>

      <section class="flex flex-wrap items-center gap-2">
        <span class="text-sm text-muted-foreground">Versões:</span>
        <button
          v-for="i in receita.idiomas"
          :key="i"
          type="button"
          :class="i === receita.idioma ? 'pill-info' : 'pill-muted'"
          class="font-mono"
          :disabled="i === receita.idioma || ocupado"
          :title="IDIOMA_MAQUINA_LABEL[i] ?? i"
          @click="trocarIdioma(i)"
        >
          {{ i }}
        </button>
        <Button v-if="podeTraduzir" size="sm" variant="outline" class="ml-auto" :disabled="ocupado" @click="traduzir">
          <Languages class="mr-1 size-4" /> {{ traduzindo ? 'Traduzindo…' : 'Traduzir para pt-BR' }}
        </Button>
      </section>

      <section class="space-y-3">
        <div class="flex gap-3">
          <div class="grid h-20 w-28 shrink-0 place-items-center overflow-hidden rounded-md border bg-muted/30">
            <img v-if="imagem" :src="imagem" :alt="receita.nome" class="size-full object-cover" />
            <span v-else class="text-xs text-muted-foreground">sem foto</span>
          </div>
          <label class="block flex-1 space-y-1 text-sm">
            <span class="text-muted-foreground">Nome</span>
            <input v-model="form.nome" maxlength="200" :class="campo" />
          </label>
        </div>
        <div class="grid gap-3 sm:grid-cols-3">
          <label class="space-y-1 text-sm">
            <span class="text-muted-foreground">Categoria</span>
            <select v-model="form.categoria_id" :class="campo">
              <option v-if="!form.categoria_id" value="">—</option>
              <option v-for="c in opcoesCategoria" :key="c.valor" :value="c.valor">{{ c.label }}</option>
            </select>
          </label>
          <label class="space-y-1 text-sm">
            <span class="text-muted-foreground">Dificuldade</span>
            <select v-model="form.dificuldade" :class="campo">
              <option v-if="!form.dificuldade" value="">—</option>
              <option v-for="d in dificuldades" :key="d.valor" :value="d.valor">{{ d.label }}</option>
            </select>
          </label>
          <label class="flex items-end gap-2 pb-2 text-sm">
            <input v-model="form.publicada" type="checkbox" class="size-4" />
            Publicada (aparece na máquina)
          </label>
        </div>
        <label class="block space-y-1 text-sm">
          <span class="text-muted-foreground">Descrição</span>
          <textarea v-model="form.descricao" rows="3" :class="area" />
        </label>
        <label class="block space-y-1 text-sm">
          <span class="text-muted-foreground">Dica do chef</span>
          <textarea v-model="form.dica_do_chef" rows="3" :class="area" />
        </label>
        <p v-if="receita.atualizado_em" class="text-xs text-muted-foreground">Atualizada em {{ dataHora(receita.atualizado_em) }}.</p>
      </section>

      <section v-for="(p, pi) in form.porcoes" :key="pi" class="space-y-4">
        <div class="flex flex-wrap items-end gap-3 border-t pt-4">
          <h3 class="text-sm font-semibold">{{ form.porcoes.length > 1 ? `Porção ${pi + 1}` : 'Porção' }}</h3>
          <label class="w-20 space-y-1 text-sm">
            <span class="text-xs text-muted-foreground">Quantidade</span>
            <input v-model="p.quantidade" :class="pequeno" />
          </label>
          <label class="w-32 space-y-1 text-sm">
            <span class="text-xs text-muted-foreground">Unidade</span>
            <input v-model="p.unidade" :class="pequeno" placeholder="porções" />
          </label>
          <span class="pb-1.5 text-xs text-muted-foreground">
            preparo {{ receita.porcoes[pi]?.preparo_min ?? '—' }} min · cozimento {{ receita.porcoes[pi]?.cozimento_min ?? '—' }} min
          </span>
        </div>

        <div v-for="(g, gi) in p.grupos" :key="gi" class="space-y-2">
          <label class="block space-y-1 text-sm">
            <span class="text-xs text-muted-foreground">Grupo de ingredientes</span>
            <input v-model="g.nome" :class="pequeno" placeholder="ex.: Ingrediente principal" />
          </label>
          <div class="space-y-1">
            <div class="grid grid-cols-[5rem_7rem_1fr] gap-1.5 text-[10px] uppercase tracking-wider text-muted-foreground">
              <span>Qtd.</span><span>Unidade</span><span>Ingrediente</span>
            </div>
            <div v-for="(x, xi) in g.ingredientes" :key="xi" class="grid grid-cols-[5rem_7rem_1fr] gap-1.5">
              <input v-model="x.quantidade" :class="pequeno" :aria-label="`Quantidade do ingrediente ${xi + 1}`" />
              <input v-model="x.unidade" :class="pequeno" :aria-label="`Unidade do ingrediente ${xi + 1}`" />
              <input v-model="x.nome" :class="pequeno" :aria-label="`Nome do ingrediente ${xi + 1}`" />
            </div>
          </div>
        </div>

        <div class="space-y-3">
          <h4 class="text-sm font-semibold">Passos</h4>
          <p class="text-xs text-muted-foreground">
            O modo, o utensílio e os parâmetros de cozimento não mudam aqui; só a descrição.
            <template v-if="receita.editada">
              Esta versão é uma cópia feita {{ receita.origem === 'traducao' ? 'na tradução' : 'na primeira edição' }}: os parâmetros
              são os do fornecedor naquele dia, e a sincronização não os atualiza.
            </template>
            <template v-else-if="doFornecedor">
              Ao salvar a primeira edição, a máquina passa a receber a cópia daqui, parâmetros inclusive; o que o fornecedor
              mudar depois não chega nela (a aba avisa com "mudou no fornecedor").
            </template>
          </p>
          <div v-for="(s, si) in p.passos" :key="si" class="space-y-1 rounded-md border p-2">
            <div class="flex flex-wrap items-center gap-1.5 text-xs">
              <span class="font-semibold">Passo {{ receita.porcoes[pi]?.passos[si]?.numero ?? si + 1 }}</span>
              <span
                v-if="receita.porcoes[pi]?.passos[si]?.modo"
                class="pill-muted"
                :title="receita.porcoes[pi]?.passos[si]?.modo_fornecedor || receita.porcoes[pi]?.passos[si]?.modo || ''"
              >{{ rotulo(MODO_PASSO_MAQUINA_LABEL, receita.porcoes[pi]?.passos[si]?.modo) }}</span>
              <span
                v-if="receita.porcoes[pi]?.passos[si]?.utensilio"
                class="pill-muted"
                :title="receita.porcoes[pi]?.passos[si]?.utensilio || ''"
              >{{ rotulo(UTENSILIO_MAQUINA_LABEL, receita.porcoes[pi]?.passos[si]?.utensilio) }}</span>
              <span
                v-for="(t, ti) in parametrosTexto(receita.porcoes[pi]?.passos[si]?.parametros)"
                :key="ti"
                class="pill-info"
                title="Parâmetro de cozimento (só leitura)"
              >{{ t }}</span>
            </div>
            <textarea v-model="s.descricao" rows="3" :class="area" :aria-label="`Descrição do passo ${si + 1}`" />
          </div>
        </div>
      </section>
    </template>

    <template #rodape>
      <Button
        v-if="receita && !doFornecedor"
        variant="ghost"
        class="text-red-600 hover:text-red-700"
        :disabled="ocupado"
        @click="apagar"
      >
        <Trash2 class="mr-1 size-4" /> {{ receita.origem === 'traducao' ? 'Apagar tradução' : 'Apagar esta versão' }}
      </Button>
      <span v-else-if="receita" class="text-xs text-muted-foreground">A do fornecedor não se apaga: desmarque "Publicada" para ocultar.</span>
      <Button variant="ghost" class="ml-auto" @click="emit('update:open', false)">Cancelar</Button>
      <Button :disabled="ocupado || !receita" @click="salvar">{{ salvando ? 'Salvando…' : 'Salvar' }}</Button>
    </template>
  </AppUranyxGaveta>
</template>
