<script setup lang="ts">
import { Loader2, Search, X } from 'lucide-vue-next'

type Variant = { suffix: string; sku: string; name: string | null; exists: boolean }
// 07/12/2026 (M-597): um dos 11 campos com que o produto novo nasce (M-596, CampoNovoOut).
// `resposta` = a chave em `campos` da confirmação (null = a pessoa não muda); `falta` = o
// produto de origem não tem.
// 07/12/2026 (M-596, acabamento): `pergunta` = a janela pergunta (o que falta e tem resposta; o
// Centro de custo também quando falta a Categoria de venda dele).
type CampoNovo = { campo: string; resposta: string | null; valor: string | number | null; id: string | null; falta: boolean; pergunta?: boolean }
type Opcao = { id: string; nome: string }
type CentroOpcao = Opcao & { categoria_venda_id: string | null; categoria_venda: string | null; condicao: string }
type CategoriaOpcao = Opcao & { centro_custo_id: string | null }
type CodigoNovo = {
  sku: string
  tag_envio: string | null
  condicao: string
  // M-597: o produto de origem, os 11 campos, os que faltam, o porquê da Categoria de venda e
  // da Condição e as listas da janela (cores, centros, categorias).
  origem?: string | null
  campos?: CampoNovo[]
  faltam?: string[]
  motivo?: string
  opcoes?: { cores?: Opcao[]; centros?: CentroOpcao[]; categorias?: CategoriaOpcao[] }
  // M-596 (acabamento): o ERP não respondeu ("ERP fora do ar, tente de novo em instantes."):
  // agora não dá para criar.
  erro?: string | null
}
type SuffixesResponse = { base: string; variants: Variant[]; novo: CodigoNovo }
type ProductHit = { sku: string; name: string; cost_price: number | null; saldo_virtual_total: number | null }
// M-597: a recusa (422) do servidor ao "Criar novo": a página manda e a janela mostra.
type Recusa = { message: string; campo?: string | null; faltam?: string[] }

const props = defineProps<{
  open: boolean
  // SKU efetivo que vai voltar ao estoque (Novo/Usado, ou o destino da Manutenção).
  sku: string
  // Condição efetiva (Novo/Usado).
  condicao?: string
  // 07/12/2026 (M-597): o custo da linha (o Custo do produto novo na prévia).
  custo?: number | null
  // M-597: só "Criar novo" (Tentar de novo de uma linha em que o produto novo não nasceu).
  soNovo?: boolean
  // M-597: a página está mandando ao servidor (a janela espera aberta) e a recusa dele.
  enviando?: boolean
  recusa?: Recusa | null
  // 07/12/2026 (M-596, acabamento): o texto "produtos" da linha (o Nome do produto novo quando o
  // de origem não tem nome, como na criação).
  produtos?: string | null
}>()

const emit = defineEmits<{
  // Um dos dois é preenchido: o produto existente escolhido ou "criar novo" (com as respostas).
  (e: 'confirm', payload: { destino_sku?: string; nova_tag?: string; campos?: Record<string, string | number> }): void
  (e: 'cancel'): void
}>()

const { api } = useApi()

// "Criar novo" no servidor (NOVA_TAG_SEM).
const CRIAR_NOVO = '-'
// O padrão das caixas da janela da Devolução (components/DevolucaoLancar.vue).
const CAMPO = 'h-8 w-full rounded-md border bg-background px-2 text-xs disabled:cursor-default disabled:opacity-70'
const CAMPO_ERRO = 'border-red-400 ring-1 ring-red-400'
const ROTULO_DO_CAMPO: Record<string, string> = { Custo: 'Custo (R$)' }

const loading = ref(false)
const errorMsg = ref<string | null>(null)
const data = ref<SuffixesResponse | null>(null)
const selectedExisting = ref<string | null>(null)
const criarNovo = ref(false)
// M-597: os campos que a janela pergunta (os que o produto de origem não tem e os que o
// servidor recusou) e as respostas da pessoa, pela chave da confirmação.
const perguntas = ref<string[]>([])
const respostas = ref<Record<string, string | number>>({})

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
    perguntas.value = []
    respostas.value = {}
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
    const custo = props.custo != null && props.custo > 0 ? `&custo=${encodeURIComponent(String(props.custo))}` : ''
    const produtos = (props.produtos || '').trim().slice(0, 200)
    const nome = produtos ? `&produtos=${encodeURIComponent(produtos)}` : ''
    data.value = await api<SuffixesResponse>(`/api/devolutions/sku-suffixes?sku=${encodeURIComponent(props.sku)}&condicao=${encodeURIComponent(props.condicao || 'Novo')}${custo}${nome}`)
    // M-597: o que o produto de origem não tem vira pergunta (Formato, Código, Categoria de
    // venda e Condição nunca: não têm `resposta`). M-596 (acabamento): o servidor diz quais
    // (`pergunta`: o Centro de custo também quando falta a Categoria de venda dele).
    perguntas.value = (data.value.novo.campos ?? [])
      .filter((c) => (c.pergunta ?? c.falta) && c.resposta)
      .map((c) => c.campo)
    // A recusa que chegou antes da lista (Tentar de novo recusado): os campos dela também.
    if (props.recusa) aplicarRecusa(props.recusa)
    if (props.soNovo) criarNovo.value = true
  } catch (e: any) {
    errorMsg.value = e?.data?.detail?.message || e?.message || 'erro ao carregar estoques'
  } finally {
    loading.value = false
  }
}

// Estoques que já existem.
const existing = computed(() => (data.value?.variants ?? []).filter((v) => v.exists))

// ── M-597: com o que o produto novo nasce ────────────────────────────────────
const campos = computed<CampoNovo[]>(() => data.value?.novo.campos ?? [])
const opcoes = computed<NonNullable<CodigoNovo['opcoes']>>(() => data.value?.novo.opcoes ?? {})
const origem = computed(() => data.value?.novo.origem || props.sku)
function campoDe(nome: string) {
  return campos.value.find((c) => c.campo === nome) ?? null
}

// O servidor recusou (422) um campo que o produto de origem tinha: ele também vira pergunta.
// 07/12/2026 (M-596, acabamento): faltando a Categoria de venda, quem vira pergunta é o Centro de
// custo (ela sai do centro).
function aplicarRecusa(r: Recusa) {
  for (const falta of [...(r.faltam ?? []), r.campo ?? '']) {
    const nome = falta === 'Categoria de venda' ? 'Centro de custo' : falta
    if (campoDe(nome)?.resposta && !perguntas.value.includes(nome)) perguntas.value = [...perguntas.value, nome]
  }
}
watch(() => props.recusa, (r) => {
  if (r) aplicarRecusa(r)
})
function recusado(nome: string) {
  return !!props.recusa && (props.recusa.campo === nome || (props.recusa.faltam ?? []).includes(nome))
}

function resposta(chave: string) {
  return String(respostas.value[chave] ?? '').trim()
}

// O Centro de custo escolhido na janela (só quando ele é perguntado): Categoria de venda e
// Condição saem dele (a "salvado" ou a "avulso" daquele centro, que o servidor manda na lista).
const centroEscolhido = computed<CentroOpcao | null>(() => {
  const id = perguntas.value.includes('Centro de custo') ? resposta('centro_custo_id') : ''
  return id ? (opcoes.value.centros ?? []).find((c) => c.id === id) ?? null : null
})
// As Categorias do centro que vale (o escolhido; sem ele, o do produto de origem), como o
// Produtos 2. Sem o centro das categorias, todas.
const categoriasDoCentro = computed<CategoriaOpcao[]>(() => {
  const todas = opcoes.value.categorias ?? []
  if (!todas.some((c) => c.centro_custo_id)) return todas
  const centro = centroEscolhido.value?.id ?? campoDe('Centro de custo')?.id ?? null
  return centro ? todas.filter((c) => c.centro_custo_id === centro) : []
})
// 07/12/2026 (M-596, revisão): o centro do produto de origem não tem nenhuma Categoria que o ERP
// aceite (o menu dela fica vazio). Com a Categoria perguntada, o Centro de custo também é (o
// servidor já manda `pergunta`; aqui também para a recusa que chega depois): sem isso o confirmar
// ficava desligado para sempre.
const centroSemCategoria = computed(() => {
  const todas = opcoes.value.categorias ?? []
  const centro = campoDe('Centro de custo')?.id
  return !!centro && todas.some((c) => c.centro_custo_id) && !todas.some((c) => c.centro_custo_id === centro)
})
watch(() => perguntas.value.includes('Categoria') && centroSemCategoria.value, (sim) => {
  if (sim && campoDe('Centro de custo')?.resposta && !perguntas.value.includes('Centro de custo')) {
    perguntas.value = [...perguntas.value, 'Centro de custo']
  }
})
// 07/12/2026 (M-597, revisão): a lista de Categorias que o ERP aceita veio vazia (nenhuma em
// nenhum centro): trocar o centro não resolve; a linha da Categoria diz por que o confirmar está
// desligado e onde cadastrar.
const nenhumaCategoria = computed(() => !(opcoes.value.categorias ?? []).length)
const TEXTO_NENHUMA_CATEGORIA = 'nenhuma Categoria cadastrada que o ERP aceite: cadastre em Cadastros › Produtos'
// Trocou o centro: a Categoria escolhida que não é dele sai.
watch(categoriasDoCentro, (lista) => {
  const escolhida = resposta('categoria_id')
  if (escolhida && !lista.some((c) => c.id === escolhida)) respostas.value = { ...respostas.value, categoria_id: '' }
})
// 07/12/2026 (M-596, acabamento): o centro escolhido não é o da Categoria do produto de origem
// (ex.: o dele não tem a "salvado"): a Categoria também vira pergunta (o servidor a deixaria
// faltando).
const categoriaDeOutroCentro = computed(() => {
  const centro = centroEscolhido.value
  const cat = campoDe('Categoria')
  if (!centro || !cat?.id) return false
  const dela = (opcoes.value.categorias ?? []).find((c) => c.id === cat.id)?.centro_custo_id
  return !!dela && dela !== centro.id
})
watch(categoriaDeOutroCentro, (sim) => {
  if (sim && !perguntas.value.includes('Categoria')) perguntas.value = [...perguntas.value, 'Categoria']
})

function respostaValida(chave: string): boolean {
  const v = resposta(chave)
  if (!v) return false
  if (chave === 'ncm') return /^\d{8}$/.test(v)
  if (chave === 'custo') {
    const n = Number(v.replace(',', '.'))
    return Number.isFinite(n) && n > 0
  }
  if (chave === 'categoria_id') return categoriasDoCentro.value.some((c) => c.id === v)
  return true
}

function textoDoValor(c: CampoNovo): string {
  if (c.campo === 'Código') return `${c.valor || data.value?.novo.sku || ''} (previsto)`
  if (c.valor == null || c.valor === '') return '—'
  if (c.campo === 'Custo' && typeof c.valor === 'number') {
    return c.valor.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  }
  return String(c.valor)
}

type Linha = { campo: string; rotulo: string; chave: string | null; valor: string; pergunta: boolean; falta: boolean; erro: boolean }
const linhas = computed<Linha[]>(() => campos.value.map((c) => {
  const pergunta = !!c.resposta && perguntas.value.includes(c.campo)
  let valor = textoDoValor(c)
  let falta = c.falta
  const centro = centroEscolhido.value
  if (pergunta) {
    falta = !respostaValida(c.resposta as string)
  } else if (centro && c.campo === 'Categoria de venda') {
    valor = centro.categoria_venda || '—'
    falta = !centro.categoria_venda_id
  } else if (centro && c.campo === 'Condição') {
    valor = centro.condicao || valor
  }
  return { campo: c.campo, rotulo: ROTULO_DO_CAMPO[c.campo] || c.campo, chave: c.resposta, valor, pergunta, falta, erro: recusado(c.campo) }
}))
const faltamAgora = computed(() => linhas.value.filter((l) => l.falta).map((l) => l.campo))

// Por que a Categoria de venda e a Condição (o texto do servidor; trocou o centro, o do centro
// escolhido, com as mesmas palavras).
const motivo = computed(() => {
  const c = centroEscolhido.value
  if (!c) return data.value?.novo.motivo || ''
  const usado = props.condicao === 'Usado'
  if (c.categoria_venda) {
    return usado
      ? `Categoria de venda "${c.categoria_venda}" porque voltou Usado; Condição Salvado.`
      : `Categoria de venda "${c.categoria_venda}" porque voltou Novo e o produto é criado (não tem na tabela); Condição Novo.`
  }
  return `O centro de custo ${c.nome} não tem a categoria de venda "${usado ? 'salvado' : 'avulso'}" ativa (Cadastros › Categorias de venda).`
})

// NCM: só os 8 números (colar "8517.13.00" vira 85171300).
function digitarNcm(e: Event) {
  const el = e.target as HTMLInputElement
  const v = el.value.replace(/\D/g, '').slice(0, 8)
  el.value = v
  respostas.value = { ...respostas.value, ncm: v }
}

// As respostas que vão na confirmação: só as dos campos perguntados (ausente = o do original).
function respostasDoNovo(): Record<string, string | number> {
  const out: Record<string, string | number> = {}
  for (const c of campos.value) {
    const chave = c.resposta
    if (!chave || !perguntas.value.includes(c.campo)) continue
    const v = resposta(chave)
    if (!v) continue
    out[chave] = chave === 'custo' ? Number(v.replace(',', '.')) : v
  }
  return out
}

// M-596 (acabamento): com o ERP fora do ar o servidor não cria (erro temporário): só voltar num
// produto existente.
const erroDoNovo = computed(() => data.value?.novo.erro || null)
const canConfirm = computed(() => !props.enviando
  && (!!selectedExisting.value || (criarNovo.value && !erroDoNovo.value && faltamAgora.value.length === 0)))

// Por que a pergunta aparece: o produto de origem não tem o campo; o Centro de custo perguntado
// porque o dele não tem a Categoria de venda (M-596, acabamento) ou nenhuma Categoria que o ERP
// aceite (07/12/2026, M-596 revisão).
function porqueDaPergunta(l: Linha): string {
  const c = campoDe(l.campo)
  if (l.campo === 'Centro de custo' && c?.valor && !c.falta) {
    const alvo = props.condicao === 'Usado' ? 'salvado' : 'avulso'
    const semCategoria = perguntas.value.includes('Categoria') && centroSemCategoria.value
    const semCv = !!campoDe('Categoria de venda')?.falta || !!props.recusa?.faltam?.includes('Categoria de venda')
    const semNenhuma = 'nenhuma Categoria que o ERP (Produtos 2) aceite'
    if (semCategoria && semCv) return `o centro de custo ${c.valor} não tem a categoria de venda "${alvo}" ativa nem ${semNenhuma}: escolha outro`
    if (semCategoria) return `o centro de custo ${c.valor} não tem ${semNenhuma}: escolha outro`
    return `o centro de custo ${c.valor} não tem a categoria de venda "${alvo}" ativa: escolha outro`
  }
  if (l.campo === 'Categoria' && nenhumaCategoria.value) return TEXTO_NENHUMA_CATEGORIA
  if (l.campo === 'Categoria' && c?.valor && !c.falta && centroEscolhido.value) {
    return `a Categoria ${c.valor} do produto de origem é de outro centro de custo: escolha uma do ${centroEscolhido.value.nome}`
  }
  return `o produto de origem ${origem.value} não tem ${l.campo}`
}

function pickExisting(sku: string) {
  if (props.enviando) return
  selectedExisting.value = sku
  criarNovo.value = false
}
function pickNovo() {
  if (props.enviando) return
  selectedExisting.value = null
  criarNovo.value = true
}

function confirm() {
  if (!canConfirm.value) return
  emit('confirm', criarNovo.value ? { nova_tag: CRIAR_NOVO, campos: respostasDoNovo() } : { destino_sku: selectedExisting.value! })
}
// Com a página mandando ao servidor, a janela espera a resposta (não fecha).
function cancelar() {
  if (props.enviando) return
  emit('cancel')
}
</script>

<template>
  <div v-if="open" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="cancelar">
    <div class="bg-background border rounded-lg w-full max-w-xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
      <div class="flex items-start">
        <div>
          <h2 class="text-lg font-semibold">Devolver ao estoque</h2>
          <p class="text-sm text-muted-foreground">
            SKU <span class="font-mono">{{ sku }}</span>
            <template v-if="condicao"> · {{ condicao }}</template>.
            <template v-if="soNovo">Preencha o que falta para criar o produto novo.</template>
            <template v-else>Escolha o estoque (bin) que vai receber a unidade.</template>
          </p>
        </div>
        <Button class="ml-auto" size="sm" variant="ghost" :disabled="enviando" @click="cancelar">
          <X class="size-4" />
        </Button>
      </div>

      <div v-if="loading" class="py-6 text-center text-sm text-muted-foreground">
        <Loader2 class="size-4 inline animate-spin mr-1.5" /> carregando estoques…
      </div>
      <div v-else-if="errorMsg" class="py-6 text-center text-sm text-red-400">{{ errorMsg }}</div>

      <template v-else-if="data">
        <p class="text-xs text-muted-foreground">Base: <span class="font-mono">{{ data.base }}</span></p>

        <template v-if="!soNovo">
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
                :disabled="enviando"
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
        </template>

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

        <!-- 07/12/2026 (M-597): os 11 campos obrigatórios com que o produto novo nasce (M-596).
             O que o produto de origem não tem vira pergunta; sem resposta, nada é criado. -->
        <!-- M-596 (acabamento): o ERP não respondeu: agora não dá para criar (tente de novo). -->
        <p v-if="criarNovo && erroDoNovo" class="text-xs text-red-400" data-novo-erro>{{ erroDoNovo }}</p>
        <div v-else-if="criarNovo && linhas.length" class="space-y-1.5" data-novo-nasce>
          <p class="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">O produto novo nasce com</p>
          <table class="w-full text-xs border-collapse">
            <tbody>
              <tr v-for="l in linhas" :key="l.campo" class="border-t first:border-t-0 align-top" :data-campo="l.campo" :data-falta="l.falta ? '' : undefined">
                <th class="w-36 px-2 py-1.5 text-left font-semibold text-[11px] text-muted-foreground">{{ l.rotulo }} *</th>
                <td class="px-2 py-1.5">
                  <template v-if="l.pergunta">
                    <select
                      v-if="l.chave === 'cor_id'"
                      v-model="respostas.cor_id"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                    >
                      <option value="">escolha a cor</option>
                      <option v-for="o in opcoes.cores ?? []" :key="o.id" :value="o.id">{{ o.nome }}</option>
                    </select>
                    <select
                      v-else-if="l.chave === 'centro_custo_id'"
                      v-model="respostas.centro_custo_id"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                    >
                      <option value="">escolha o centro de custo</option>
                      <option v-for="o in opcoes.centros ?? []" :key="o.id" :value="o.id">{{ o.nome }}</option>
                    </select>
                    <select
                      v-else-if="l.chave === 'categoria_id'"
                      v-model="respostas.categoria_id"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando || !categoriasDoCentro.length"
                    >
                      <option value="">{{ categoriasDoCentro.length ? 'escolha a categoria' : nenhumaCategoria ? 'nenhuma Categoria' : 'escolha o centro de custo antes' }}</option>
                      <option v-for="o in categoriasDoCentro" :key="o.id" :value="o.id">{{ o.nome }}</option>
                    </select>
                    <input
                      v-else-if="l.chave === 'ncm'"
                      :value="respostas.ncm ?? ''"
                      inputmode="numeric"
                      placeholder="8 números"
                      :class="[CAMPO, 'font-mono', l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                      @input="digitarNcm"
                    />
                    <input
                      v-else-if="l.chave === 'custo'"
                      v-model="respostas.custo"
                      type="number"
                      min="0"
                      step="0.01"
                      inputmode="decimal"
                      placeholder="0,00"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                    />
                    <input
                      v-else-if="l.chave === 'duimp_padrao'"
                      v-model="respostas.duimp_padrao"
                      maxlength="75"
                      placeholder="até 75 letras"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                    />
                    <input
                      v-else
                      v-model="respostas.nome"
                      maxlength="120"
                      placeholder="nome do produto"
                      :class="[CAMPO, l.falta || l.erro ? CAMPO_ERRO : '']"
                      :disabled="enviando"
                    />
                    <p class="mt-0.5 text-[11px]" :class="l.falta || l.erro ? 'text-red-400' : 'text-muted-foreground'">
                      {{ porqueDaPergunta(l) }}<template v-if="l.chave === 'nome' && condicao === 'Usado'"> (vai com " SALVADO" no fim)</template>
                    </p>
                  </template>
                  <span v-else :class="l.falta || l.erro ? 'text-red-400' : ''">{{ l.valor }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p class="text-[11px] text-muted-foreground" data-novo-origem>
            Vêm do produto de origem <span class="font-mono">{{ origem }}</span>. {{ motivo }}
          </p>
        </div>
      </template>

      <!-- M-597: a recusa do servidor ao "Criar novo" (422), com o que a pessoa preencheu. -->
      <p v-if="recusa?.message" class="text-xs text-red-400" data-recusa>{{ recusa.message }}</p>

      <div class="flex items-center justify-end gap-2 pt-1">
        <span v-if="criarNovo && !erroDoNovo && faltamAgora.length" class="text-[11px] text-red-400" data-falta-preencher>
          Falta preencher: {{ faltamAgora.join(', ') }}
        </span>
        <Button size="sm" variant="ghost" :disabled="enviando" @click="cancelar">cancelar</Button>
        <Button size="sm" :disabled="!canConfirm" @click="confirm">
          <Loader2 v-if="enviando" class="size-3.5 animate-spin mr-1" />
          {{ enviando ? 'enviando…' : 'confirmar' }}
        </Button>
      </div>
    </div>
  </div>
</template>
