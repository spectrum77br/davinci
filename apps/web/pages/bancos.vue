<script setup lang="ts">
// Cadastros › Banco (M-443, 04/12/2026): os bancos (agência e conta) de cada empresa, só para
// administrador. Barra, Layout ▾ e tabela como no Consórcio; a célula grava ao sair dela.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Plus, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

definePageMeta({ middleware: ['admin'] })

const { api } = useApi()

// ── O que vem do servidor (M-439) ─────────────────────────────────────
const ROTA = '/api/bancos'
// `empresa` é o apelido, só para mostrar; o que se grava é o company_id.
type Banco = { id: string, company_id: string | null, empresa: string, banco: string, agencia: string, conta: string }
type Empresa = { id: string, apelido: string }
// Na ordem de fábrica (a do "Ordem original").
const COLUNAS = [
  { chave: 'empresa', rotulo: 'Empresa' },
  { chave: 'banco', rotulo: 'Banco' },
  { chave: 'agencia', rotulo: 'Agência' },
  { chave: 'conta', rotulo: 'Conta' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']

const VAZIO = '—'
// Como está no servidor; `lido` = a última leitura deu certo.
const gravados = ref<Banco[]>([])
const lido = ref(false)
const empresas = ref<Empresa[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)

function msgErro(e: any): string {
  const detail = e?.data?.detail
  return typeof detail === 'string' ? detail : detail?.code || e?.message || 'erro'
}

// Uma ida ao servidor por vez, na ordem dos cliques: o Atualizar clicado logo depois de mexer numa
// célula só lê quando ela já gravou.
let fila = Promise.resolve()
function naFila(tarefa: () => Promise<void>): Promise<void> {
  erro.value = null
  fila = fila.then(tarefa).catch((e) => { erro.value = msgErro(e) })
  return fila
}

async function carregar() {
  carregando.value = true
  lido.value = false
  try {
    // As empresas primeiro: o menu delas abre mesmo se a lista de bancos falhar.
    empresas.value = await api<Empresa[]>('/api/companies')
    gravados.value = await api<Banco[]>(ROTA)
    lido.value = true
    aplicarFiltros()
  } finally {
    carregando.value = false
  }
}

// ── Editar e excluir ──────────────────────────────────────────────────
// A célula mostra o valor novo já ao sair dela, por cima do gravado; recusado, o gravado reaparece.
const emEspera = ref<{ id: string, naTela: Partial<Banco> }[]>([])
const bancos = computed(() => gravados.value.map((row): Banco =>
  Object.assign({}, row, ...emEspera.value.filter((m) => m.id === row.id).map((m) => m.naTela))))

// `mudou` vai no PATCH; `naTela`, o que a linha mostra.
function gravar(id: string, mudou: Partial<Banco>, naTela = mudou) {
  emEspera.value.push({ id, naTela })
  return naFila(async () => {
    try {
      const row = gravados.value.find((b) => b.id === id)
      if (!row) return
      await api(`${ROTA}/${id}`, { method: 'PATCH', body: mudou })
      Object.assign(row, naTela)
    } finally {
      emEspera.value.shift() // uma por vez, na ordem: a primeira é esta
    }
  })
}

// O campo fica por cima do texto da célula e só aparece no foco, já com o valor dela. Esse valor
// fica guardado no campo (defaultValue): sair sem digitar não grava, mesmo que a linha mude no meio.
function preencher(row: Banco, campo: Campo, e: Event) {
  const entrada = e.target as HTMLInputElement
  entrada.value = entrada.defaultValue = row[campo] ?? ''
}
function sair(e: Event) {
  (e.target as HTMLInputElement).blur()
}
function aoSair(row: Banco, campo: Campo, e: Event) {
  const entrada = e.target as HTMLInputElement
  const valor = entrada.value.trim()
  if (valor !== entrada.defaultValue) void gravar(row.id, { [campo]: valor })
}

function excluir(row: Banco) {
  if (!confirm(`Excluir ${row.banco} de ${row.empresa}?`)) return
  void naFila(async () => {
    if (!gravados.value.some((b) => b.id === row.id)) return // segundo clique: já saiu
    await api(`${ROTA}/${row.id}`, { method: 'DELETE' })
    gravados.value = gravados.value.filter((b) => b.id !== row.id)
  })
}

// ── Novo banco ────────────────────────────────────────────────────────
// A linha do topo, ainda sem id. Enquanto o servidor não responde (`salvando`), ela fica parada.
const novo = ref<Banco | null>(null)
const salvando = ref(false)
const moldura = ref<HTMLElement | null>(null)
function abrirNovo() {
  novo.value = { id: '', company_id: null, empresa: '', banco: '', agencia: '', conta: '' }
  moldura.value?.scrollTo(0, 0)
}
function cancelarNovo() {
  novo.value = null
  erro.value = null
}
function salvarNovo() {
  if (!novo.value || salvando.value) return
  const { company_id, banco, agencia, conta } = novo.value
  salvando.value = true
  void naFila(async () => {
    const criado = await api<Banco>(ROTA, { method: 'POST', body: { company_id, banco, agencia, conta } })
      .finally(() => { salvando.value = false })
    novo.value = null
    await carregar()
    // O banco novo aparece mesmo com busca ou filtro ligado.
    idsVisiveis.value.add(criado.id)
  })
}

// ── Menu da empresa ───────────────────────────────────────────────────
// O mesmo na linha nova e na célula Empresa; escolha única. Guarda o id da linha com o menu aberto.
const menuEmpresa = ref<string | null>(null)
const buscaEmpresa = ref('')
const empresasAZ = computed(() => [...empresas.value].sort((a, b) => a.apelido.localeCompare(b.apelido, 'pt-BR')))
function abrirMenuEmpresa(row: Banco, abrir: boolean) {
  menuEmpresa.value = abrir ? row.id : null
  buscaEmpresa.value = ''
}
// Desmarcar: a linha nova volta a "Escolher empresa *"; na gravada, nada muda (é obrigatória).
function escolherEmpresa(row: Banco, empresa: Empresa, sim: boolean) {
  const naTela = sim ? { company_id: empresa.id, empresa: empresa.apelido } : { company_id: null, empresa: '' }
  if (!row.id) Object.assign(row, naTela)
  else if (sim) void gravar(row.id, { company_id: empresa.id }, naTela)
  menuEmpresa.value = null
}

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'bancos.colunasOcultas'
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}

// M-471: a ordem das colunas (marcadas ou não), arrastando a linha no Layout ▾; fica neste
// navegador, numa chave junto da das escondidas. Marcar e desmarcar não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
} = useOrdemColunas(COLUNAS, { chave: 'bancos.colunasOrdem' })
// A linha nova precisa das 4, mesmo as escondidas.
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => novo.value || !colunasOcultas.value.includes(c.chave)))

// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_COLUNAS_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── Busca e filtros ───────────────────────────────────────────────────
const busca = ref('')
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro; valor novo entra marcado). Não
// fica guardado: recarregar a página limpa.
const filtros = reactive<Record<Campo, string[]>>({ empresa: [], banco: [], agencia: [], conta: [] })
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(bancos.value.map((row) => row[c.chave]))]),
) as Record<Campo, OpcaoFiltro[]>)
function filtroLigado(campo: Campo): boolean {
  return caixasLigado(filtros[campo], opcoes.value[campo])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar): editar uma célula
// não faz a linha sumir da tela.
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  idsVisiveis.value = new Set(bancos.value
    .filter((row) => passaBusca(COLUNAS.map((c) => row[c.chave]), busca.value)
      && COLUNAS.every((c) => passaCaixas(chaveNome(row[c.chave]), filtros[c.chave], opcoes.value[c.chave])))
    .map((row) => row.id))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
const linhas = computed(() => [
  ...(novo.value ? [novo.value] : []),
  ...bancos.value.filter((row) => idsVisiveis.value.has(row.id)),
])

// Quadros do "Filtrar" abertos no Layout ▾ (vários de uma vez): coluna -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(campo: Campo) {
  if (campo in quadros) delete quadros[campo]
  else quadros[campo] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(campo: Campo): boolean {
  return opcoes.value[campo].filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(campo: Campo, valor: string, sim: boolean) {
  const resto = filtros[campo].filter((v) => v !== valor)
  filtros[campo] = sim ? resto : [...resto, valor]
}
function marcarValores(campo: Campo, sim: boolean) {
  filtros[campo] = sim ? [] : opcoes.value[campo].map((o) => o.valor)
}

// Depois dos filtros: o carregar() já os aplica nas linhas que chegam.
await naFila(carregar)
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="buscar banco, agência, conta..."
            aria-label="Buscar banco"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ como o do Consórcio: as caixinhas das colunas e o "Filtrar" de cada uma, com o
             quadro logo abaixo. Filtro ligado: botão cheio na cor do tema. Arrastar a linha muda a
             ordem das colunas; a caixa aberta do Filtrar anda junto (o mesmo bloco). -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
            >
              Layout
              <ChevronDown class="ml-1 h-3 w-3" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
              <div class="border-t pt-1">
                <div
                  v-for="c in colunasOrdenadas"
                  :key="c.chave"
                  :class="classeDaColuna(c.chave)"
                  :style="estiloDaColuna(c.chave)"
                  :data-ordem-item="c.chave"
                >
                  <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="!colunasOcultas.includes(c.chave)"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                    <button
                      type="button"
                      class="shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                      :aria-expanded="c.chave in quadros"
                      :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                      @click="alternarQuadro(c.chave)"
                    >
                      {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div v-if="c.chave in quadros" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
                    <input
                      v-if="temBusca(c.chave)"
                      v-model="quadros[c.chave]"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar..."
                      :aria-label="`Buscar em ${c.rotulo}`"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="flex h-6 items-center gap-2">
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
                    </div>
                    <div class="max-h-[132px] overflow-y-auto">
                      <label
                        v-for="o in opcoes[c.chave]"
                        v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="!filtros[c.chave].includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="naFila(carregar)">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="!!novo" data-acao="novo-banco" @click="abrirNovo">
          <Plus class="size-4 mr-1" /> Novo banco
        </button>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só. A partir de 1024px rola por
         dentro, com o cabeçalho preso. -->
    <div ref="moldura" class="rounded border-[0.75px] overflow-x-auto scroll-pt-10 lg:overflow-auto lg:max-h-[max(240px,calc(100vh-240px))]">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] w-1/4 min-w-[120px] px-2 py-[5px]"
              :class="c.chave === 'empresa' ? 'text-left' : 'text-center'"
            >{{ c.rotulo }}</th>
            <th class="h-[34px] px-2 py-[5px]"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!linhas.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !bancos.length ? 'Nenhum banco cadastrado' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="row in linhas" :key="row.id" :data-linha="row.id || 'novo'">
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="c.chave === 'empresa' ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <PopoverRoot v-if="c.chave === 'empresa'" :open="menuEmpresa === row.id" @update:open="abrirMenuEmpresa(row, $event)">
                <PopoverTrigger
                  class="w-full text-left"
                  :class="[row.id ? 'h-[33px]' : 'h-6 rounded border bg-background px-1', { 'text-muted-foreground': !row.empresa }]"
                  :disabled="!row.id && salvando"
                >
                  {{ row.empresa || (row.id ? VAZIO : 'Escolher empresa *') }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-empresa
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
                  >
                    <input
                      v-model="buscaEmpresa"
                      type="text"
                      autocomplete="off"
                      placeholder="buscar empresa..."
                      aria-label="Buscar empresa"
                      class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="max-h-[240px] overflow-y-auto">
                      <label
                        v-for="e in empresasAZ"
                        v-show="passaBusca([e.apelido], buscaEmpresa)"
                        :key="e.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        :title="e.apelido"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="e.id === row.company_id"
                          @change="escolherEmpresa(row, e, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ e.apelido }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <input
                v-else-if="!row.id"
                v-model="row[c.chave]"
                type="text"
                maxlength="200"
                autocomplete="off"
                :readonly="salvando"
                :placeholder="`${c.rotulo} *`"
                :aria-label="c.rotulo"
                class="h-6 w-full rounded border bg-background px-1 text-center text-xs"
                @keydown.enter="salvarNovo"
              />
              <template v-else>
                {{ row[c.chave] || VAZIO }}
                <label class="absolute inset-0 flex cursor-text items-center px-0.5">
                  <input
                    type="text"
                    maxlength="200"
                    autocomplete="off"
                    :aria-label="c.rotulo"
                    class="h-6 w-full rounded border border-ring bg-background px-1 text-center text-xs opacity-0 outline-none focus:opacity-100"
                    @focus="preencher(row, c.chave, $event)"
                    @blur="aoSair(row, c.chave, $event)"
                    @keydown.enter="sair"
                    @keydown.esc="preencher(row, c.chave, $event); sair($event)"
                  />
                </label>
              </template>
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0">
              <button v-if="row.id" type="button" class="align-middle hover:text-destructive" title="Excluir" @click="excluir(row)">
                <Trash2 class="size-3.5" />
              </button>
              <template v-else>
                <button type="button" class="btn btn-sm btn-primary h-6 py-0" data-acao="salvar" :disabled="salvando" @click="salvarNovo">Salvar</button>
                <button type="button" class="btn btn-sm ml-1 h-6 py-0" data-acao="cancelar" :disabled="salvando" @click="cancelarNovo">Cancelar</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
