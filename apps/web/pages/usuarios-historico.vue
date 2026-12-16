<script setup lang="ts">
// Cadastros › Usuários › Histórico (M-967, 16/12/2026): o que cada pessoa fez no DaVinci, um registro por
// linha, no padrão das tabelas: Nome | Local | Ação | Horário, mais novo primeiro, 100 por página.
//  - Quem vê: quem está na lista "Quem pode ver" ou tem o Histórico no grupo (a chave `historico` do /me).
//    Para os outros, inclusive administrador, a página responde como uma que não existe.
//  - Local: o caminho da tela (menu › aba › subaba; lib/localDaTela.ts) que o servidor gravou.
//  - Busca, filtros e período vão ao servidor (GET /api/historico); só as colunas e a ordem delas ficam
//    neste navegador. O "Filtrar" guarda os DESMARCADOS; sem escolha de período, valem os 366 dias.
//  - Clicar na linha abre a gaveta (components/HistoricoDetalhe.vue). Nada é gravado por esta tela.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Download, Loader2, RefreshCw, Search, UserCheck } from 'lucide-vue-next'
import { TABS_USUARIOS } from '~/lib/navGroups'
import { isoToday } from '~/lib/date'
import type { OpcaoFiltro } from '~/lib/importacaoFiltros'
import {
  ATALHOS, MAX_DIAS, diaEHora, erroDoPeriodo, periodoDoAtalho, ultimosDias, type Atalho, type Evento, type Opcao, type Periodo,
} from '~/lib/historico'

definePageMeta({
  middleware: [
    (to) => {
      // M-968: o endereço antigo dos Envios do Threema (/historico?ver=threema…), com os filtros dele.
      if (to.query.ver === 'threema') {
        const { ver: _ver, ...query } = to.query
        return navigateTo({ path: '/threema-envios', query }, { replace: true })
      }
      const auth = useAuthStore()
      if (auth.user?.historico !== true) {
        // Mesma mensagem do Nuxt para rota inexistente.
        return abortNavigation(
          createError({ statusCode: 404, statusMessage: `Page not found: ${to.fullPath}`, fatal: true }),
        )
      }
    },
  ],
})

type ChaveColuna = 'nome' | 'local' | 'acao' | 'horario'
const COLUNAS: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'local', rotulo: 'Local' },
  { chave: 'acao', rotulo: 'Ação' },
  { chave: 'horario', rotulo: 'Horário' },
]
// Larguras fixas em px; a Ação fica com o resto (no celular, no mínimo 320, e a tabela rola de lado).
const LARGURA: Record<ChaveColuna, number | null> = { nome: 150, local: 330, acao: null, horario: 160 }
const ACAO_MINIMA = 320
const VAZIO = '—'
const POR_PAGINA = 100

const { api } = useApi()

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const CHAVE_OCULTAS = 'cadastros.usuarios.historico.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastros.usuarios.historico.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
const estiloDaTabela = computed(() => {
  const fixas = colunasVisiveis.value.reduce((s, c) => s + (LARGURA[c.chave] ?? 0), 0)
  return colunasVisiveis.value.some((c) => c.chave === 'acao')
    ? { width: '100%', minWidth: `${fixas + ACAO_MINIMA}px` }
    : { width: `${fixas}px` }
})

// ── período (o Filtrar do Horário) ───────────────────────────────────────────
// Uma escolha só: um atalho, 'entre' (De / Até) ou '' (nenhuma: os 366 dias até hoje).
const hoje = ref(isoToday())
const escolha = ref<Atalho | 'entre' | ''>('7')
const entre = reactive<Periodo>({ de: '', ate: '' })
const erroEntre = computed(() => (escolha.value === 'entre' ? erroDoPeriodo(entre) : ''))
const periodoPedido = computed<Periodo>(() => {
  if (escolha.value === 'entre') return { ...entre }
  return escolha.value ? periodoDoAtalho(escolha.value, hoje.value) : ultimosDias(MAX_DIAS, hoje.value)
})
// Com o De / Até pela metade ou errado, a tabela continua no último período que valeu.
const periodo = ref<Periodo>(periodoPedido.value)
watch(periodoPedido, (p) => { if (!erroDoPeriodo(p)) periodo.value = p })
function escolher(valor: Atalho | 'entre', ev: Event) {
  const marcar = (ev.target as HTMLInputElement).checked
  if (marcar && valor === 'entre') Object.assign(entre, periodo.value)
  escolha.value = marcar ? valor : ''
}
const ligadas = computed(() => ({ horario: escolha.value !== '7' && escolha.value !== '' }))

// ── os outros filtros e a busca ──────────────────────────────────────────────
const busca = ref('')
const filtros = reactive<Record<string, string[]>>({})
const opcoes = ref<Record<string, OpcaoFiltro[]>>({})
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
// As opções do período, mais as desmarcadas que não estão nele: elas continuam à vista para remarcar.
function comAsDesmarcadas(coluna: string, lidas: Opcao[] | undefined): OpcaoFiltro[] {
  const novas = (lidas ?? []).map((o) => ({ valor: o.id, rotulo: o.nome }))
  const presentes = new Set(novas.map((o) => o.valor))
  const fora = (opcoes.value[coluna] ?? []).filter((o) => !presentes.has(o.valor) && filtros[coluna]?.includes(o.valor))
  return [...novas, ...fora]
}
// O que vai nas duas rotas (a lista e o Excel).
const consulta = computed(() => {
  const q: Record<string, string> = {}
  if (busca.value.trim()) q.busca = busca.value.trim()
  if (filtros.nome?.length) q.sem_ator = filtros.nome.join(',')
  if (filtros.local?.length) q.sem_tela = filtros.local.join(',')
  if (filtros.acao?.length) q.sem_acao = filtros.acao.join(',')
  return q
})
const temFiltro = computed(() => Object.keys(consulta.value).length > 0)

// ── a lista ──────────────────────────────────────────────────────────────────
const itens = ref<Evento[]>([])
const total = ref(0)
const pagina = ref(1)
const carregando = ref(false)
const lido = ref(false)
const erro = ref('')
const paginas = computed(() => Math.max(1, Math.ceil(total.value / POR_PAGINA)))
const contador = computed(() => {
  const n = (v: number) => v.toLocaleString('pt-BR')
  const primeiro = total.value ? (pagina.value - 1) * POR_PAGINA + 1 : 0
  return `${n(primeiro)}–${n(Math.min(total.value, pagina.value * POR_PAGINA))} de ${n(total.value)}`
})

// Quem muda a lista "Quem pode ver" (M-968); o servidor diz.
const podeGerenciar = ref(false)
const quemPodeVer = ref(false)

type Resposta = { items: Evento[]; total: number; atores: Opcao[]; locais: Opcao[]; acoes: Opcao[]; pode_gerenciar: boolean }
let seq = 0
async function carregar() {
  const meu = ++seq
  carregando.value = true
  erro.value = ''
  try {
    const r = await api<Resposta>('/api/historico', {
      query: { ...periodo.value, ...consulta.value, limit: POR_PAGINA, offset: (pagina.value - 1) * POR_PAGINA },
    })
    if (meu !== seq) return
    itens.value = r.items
    total.value = r.total
    podeGerenciar.value = r.pode_gerenciar === true
    opcoes.value = {
      nome: comAsDesmarcadas('nome', r.atores),
      local: comAsDesmarcadas('local', r.locais),
      acao: comAsDesmarcadas('acao', r.acoes),
    }
    lido.value = true
    // A lista encolheu e a página pedida não existe mais: vai para a última.
    if (!r.items.length && pagina.value > paginas.value) await irPara(paginas.value)
  } catch (e: any) {
    if (meu !== seq) return
    const frase = e?.data?.detail
    erro.value = typeof frase === 'string' && frase ? frase : 'Não deu para carregar o Histórico. Tente atualizar.'
  } finally {
    if (meu === seq) carregando.value = false
  }
}
function irPara(n: number) {
  pagina.value = n
  return carregar()
}
function atualizar() {
  hoje.value = isoToday()
  return carregar()
}
// Letra a letra e caixinha a caixinha: uma leitura só, 300 ms depois da última.
let espera: ReturnType<typeof setTimeout> | undefined
watch(() => JSON.stringify([periodo.value, consulta.value]), () => {
  clearTimeout(espera)
  espera = setTimeout(() => irPara(1), 300)
})

onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  return carregar()
})

// ── células ──────────────────────────────────────────────────────────────────
// O "terminou com erro" vem no fim do texto da Ação; na linha ele é um selo, que nunca é cortado.
const FIM_COM_ERRO = /\s*·\s*terminou com erro$/
const acaoSemErro = (e: Evento) => (e.acao_texto ?? e.acao ?? '').replace(FIM_COM_ERRO, '')
const VIA: Record<string, { selo: string; dica: string }> = {
  claude: { selo: 'via Claude', dica: 'Pelo Claude conectado, em nome desta pessoa' },
  gerente: { selo: 'IA', dica: 'Um gerente do OpenBot, com a senha dele' },
}

const aberto = ref<number | null>(null)

// ── Excel ────────────────────────────────────────────────────────────────────
const excelAberto = ref(false)
const gerando = ref(false)
const erroExcel = ref('')
function abrirExcel() {
  erroExcel.value = ''
  excelAberto.value = true
}
// Com o arquivo pedido, a recusa também chega como arquivo: a frase está no texto dele.
async function fraseDaRecusa(e: any): Promise<string> {
  let frase = e?.data?.detail
  try {
    if (e?.data instanceof Blob) frase = JSON.parse(await e.data.text()).detail
  } catch { /* não veio JSON */ }
  return typeof frase === 'string' && frase ? frase : 'Não deu para gerar o Excel. Tente de novo.'
}
async function gerarExcel(p: Periodo) {
  gerando.value = true
  erroExcel.value = ''
  try {
    const blob = await api<Blob>('/api/historico/excel', {
      query: { ...p, ...consulta.value, colunas: colunasVisiveis.value.map((c) => c.chave).join(',') },
      responseType: 'blob',
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `historico_${p.de}_a_${p.ate}.xlsx`
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
    excelAberto.value = false
  } catch (e: any) {
    erroExcel.value = await fraseDaRecusa(e)
  } finally {
    gerando.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <RouteTabs :tabs="TABS_USUARIOS" sub mesmo-com-uma />
      <template #barra>
        <div class="relative min-w-[200px] max-w-sm flex-1" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="buscar nome, local, ação…"
            aria-label="Buscar no Histórico"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
            data-campo="busca"
          />
        </div>
        <LayoutColunasMenu
          v-model:ocultas="colunasOcultas"
          :colunas="colunasOrdenadas"
          :filtros="filtros"
          :opcoes="opcoes"
          :ordem="ordem"
          :ligadas="ligadas"
          @filtrar="filtrar"
        >
          <template #quadro-horario>
            <label v-for="a in ATALHOS" :key="a.valor" class="flex h-6 cursor-pointer items-center gap-2">
              <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="escolha === a.valor" :data-periodo="a.valor" @change="escolher(a.valor, $event)" />
              {{ a.rotulo }}
            </label>
            <label class="flex h-6 cursor-pointer items-center gap-2">
              <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="escolha === 'entre'" data-periodo="entre" @change="escolher('entre', $event)" />
              De / Até
            </label>
            <div v-if="escolha === 'entre'" class="space-y-1 py-1 pl-6">
              <label class="flex items-center gap-2"><span class="w-6 text-muted-foreground">De</span>
                <input v-model="entre.de" type="date" class="h-6 min-w-0 flex-1 rounded border bg-background px-1 text-xs" data-campo="periodo-de" />
              </label>
              <label class="flex items-center gap-2"><span class="w-6 text-muted-foreground">Até</span>
                <input v-model="entre.ate" type="date" class="h-6 min-w-0 flex-1 rounded border bg-background px-1 text-xs" data-campo="periodo-ate" />
              </label>
              <p v-if="erroEntre" class="text-[11px] text-destructive" role="alert" data-aviso="periodo">{{ erroEntre }}</p>
            </div>
            <p class="pb-0.5 text-[11px] text-muted-foreground">Sem nenhum marcado: os últimos {{ MAX_DIAS }} dias.</p>
          </template>
        </LayoutColunasMenu>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!colunasVisiveis.length"
          :title="colunasVisiveis.length ? 'Escolher o período e baixar a planilha' : 'Marque ao menos uma coluna no Layout'"
          data-acao="excel"
          @click="abrirExcel"
        >
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button v-if="podeGerenciar" type="button" class="btn btn-sm h-7 py-0" title="Escolher quais administradores veem o Histórico" data-acao="quem-pode-ver" @click="quemPodeVer = true">
          <UserCheck class="mr-1 size-4" /> Quem pode ver
        </button>
        <span class="ml-auto whitespace-nowrap text-xs text-muted-foreground" data-contador>{{ contador }}</span>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert" data-aviso="erro">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- A tabela no padrão (.tabela-padrao): linhas de 34px, uma linha de texto só em cada célula (o que
         não cabe termina em "…" e o mouse mostra inteiro). A partir de 1024px rola por dentro, com o
         cabeçalho parado; com mais de uma página, sobra embaixo o lugar dos botões de página. -->
    <div
      class="w-fit max-w-full overflow-x-auto rounded border-[0.75px] lg:overflow-auto"
      :class="[paginas > 1 ? 'lg:max-h-[max(240px,calc(100vh-334px))]' : 'lg:max-h-[max(240px,calc(100vh-290px))]', { 'min-w-full': estiloDaTabela.minWidth || !colunasVisiveis.length }]"
      data-tabela-historico
    >
      <table class="tabela-padrao table-fixed border-collapse" :style="estiloDaTabela">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'horario' ? 'text-center' : 'text-left'"
              v-bind="cabecalhoDaColuna(c.chave)"
              :style="LARGURA[c.chave] ? { width: `${LARGURA[c.chave]}px` } : undefined"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!itens.length || !colunasVisiveis.length">
            <td :colspan="colunasVisiveis.length || 1" class="py-6 text-center text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ !colunasVisiveis.length ? 'Nenhuma coluna marcada no Layout.' : carregando ? 'Carregando…' : !lido ? 'Nenhuma linha.' : temFiltro ? 'Nada com esses filtros.' : 'Nada registrado neste período.' }}
            </td>
          </tr>
          <template v-else>
            <tr
              v-for="e in itens"
              :key="e.id"
              class="cursor-pointer"
              tabindex="0"
              :data-registro="e.id"
              @click="aberto = e.id"
              @keydown.enter.self="aberto = e.id"
            >
              <td
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="h-[34px] whitespace-nowrap px-2 py-0"
                :class="c.chave === 'horario' ? 'text-center' : 'text-left'"
                :data-celula="c.chave"
              >
                <div v-if="c.chave === 'nome'" class="flex items-center gap-1">
                  <span class="min-w-0 truncate" :title="e.ator || 'Sistema'">{{ e.ator || 'Sistema' }}</span>
                  <span v-if="VIA[e.via]" class="pill-muted shrink-0" :title="VIA[e.via].dica">{{ VIA[e.via].selo }}</span>
                </div>
                <div v-else-if="c.chave === 'local'" class="truncate" :title="e.tela || undefined">{{ e.tela || VAZIO }}</div>
                <div v-else-if="c.chave === 'acao'" class="flex items-center gap-1.5">
                  <span class="min-w-0 truncate" :title="acaoSemErro(e)">{{ acaoSemErro(e) || VAZIO }}</span>
                  <span
                    v-if="e.status >= 400"
                    class="pill-warning shrink-0"
                    :title="e.alteracoes.length ? 'A ação terminou com erro depois de já ter mudado algo: confira o detalhe' : 'A ação terminou com erro'"
                  >terminou com erro</span>
                </div>
                <template v-else>{{ diaEHora(e.criado_em) }}</template>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <div v-if="paginas > 1" class="!mt-3 flex items-center justify-center gap-2 text-sm" data-paginas>
      <button type="button" class="h-8 w-8 rounded border disabled:opacity-40" aria-label="Primeira página" :disabled="pagina === 1" @click="irPara(1)">«</button>
      <button type="button" class="h-8 w-8 rounded border disabled:opacity-40" aria-label="Página anterior" :disabled="pagina === 1" @click="irPara(pagina - 1)">‹</button>
      <span>página {{ pagina }} de {{ paginas }}</span>
      <button type="button" class="h-8 w-8 rounded border disabled:opacity-40" aria-label="Próxima página" :disabled="pagina >= paginas" @click="irPara(pagina + 1)">›</button>
      <button type="button" class="h-8 w-8 rounded border disabled:opacity-40" aria-label="Última página" :disabled="pagina >= paginas" @click="irPara(paginas)">»</button>
    </div>

    <HistoricoQuemPodeVer v-if="quemPodeVer" @fechar="quemPodeVer = false" />
    <HistoricoDetalhe :id="aberto" @fechar="aberto = null" />
    <HistoricoExcelJanela v-if="excelAberto" :inicio="periodo" :gerando="gerando" :erro="erroExcel" @gerar="gerarExcel" @fechar="excelAberto = false" />
  </div>
</template>
