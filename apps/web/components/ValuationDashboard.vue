<script setup lang="ts">
// Financeiro › Valuation › aba Dashboard (M-1064, Prévia 156 aprovada pelo dono em 17/12/2026).
// Abas internas Dia | Mês (o `agrupar` da rota; padrão Dia, últimos 30 dias; NÃO tem Hora). Barra no
// padrão da Vendas (h-7): Plataforma, Centro de custo, Produto (com busca; cores, kits e salvados
// juntos), Data, Indicadores, Comparar, Layout, Excel e Atualizar. As opções vêm da rota
// ("opcoes"); a tela manda plataformas (código), centros (id), produtos (nome) e comparar como chave
// repetida, iguais nas duas rotas: M-1062 GET /api/financeiro/valuation/dashboard e M-1063
// GET /api/financeiro/valuation/dashboard/horario (chamadas juntas; a do horário com erro mostra o
// aviso só na caixa dela). Cards com os totais, gráficos SEMPRE EM BARRAS (SVG à mão, com a linha do
// zero: rentabilidade negativa desce abaixo dela), a caixa "Vendas por horário" e a tabela das séries
// com Excel. Os números vêm prontos da rota: aqui só a barra de cada dia/mês
// (lib/valuationDashboard.valorDoPonto) e o desenho. O `api` é o da Valuation (manda o
// X-Valuation-Token): a mesma senha da tela.
import { computed, onMounted, ref, watch } from 'vue'
import { Download, Loader2, RefreshCw } from 'lucide-vue-next'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { csvDoExcel, erroDaApi } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import {
  CHAVE_TOTAL, COLUNAS, COMPARAR, COR_INDICADOR, DIAS_PADRAO, INDICADORES, PERIODOS, ROTA_DASHBOARD,
  ROTA_HORARIO, consulta, corDaSerie, fmtBRL, fmtEixo, fmtMeses, fmtPct, fmtValor, geomBarrasGrupo, hh,
  horasTexto, linhasDaTabela, problemaDasDatas, rotuloComparar, rotuloData, rotuloFiltro, rotuloIndicadores,
  rotulosVisiveis, textoDaCelula, ultimosDias, valorDoPonto,
  type Agrupar, type Dashboard, type Horario, type Indicador,
} from '~/lib/valuationDashboard'

const props = defineProps<{ api: <T>(path: string) => Promise<T> }>()

// ── o que a barra escolhe ─────────────────────────────────────────────────────
const agrupar = ref<Agrupar>('dia')
const escolhaData = ref(String(DIAS_PADRAO))
const de = ref('')
const ate = ref('')
const problemaData = ref<string | null>(null)
const periodo = ref(ultimosDias(DIAS_PADRAO, isoToday()))
function mudarData() {
  problemaData.value = null
  if (escolhaData.value === 'datas') {
    de.value = de.value || periodo.value.inicio
    ate.value = ate.value || periodo.value.fim
    return // espera o Aplicar
  }
  periodo.value = ultimosDias(Number(escolhaData.value) || DIAS_PADRAO, isoToday())
}
function aplicarDatas() {
  problemaData.value = problemaDasDatas(de.value, ate.value)
  if (problemaData.value) return
  periodo.value = { inicio: de.value, fim: ate.value }
}
const plataformas = ref<string[]>([])
const centros = ref<string[]>([])
const produtos = ref<string[]>([])
const comparar = ref<string[]>([])
const indicadores = ref<string[]>(INDICADORES.map((i) => i.valor))

// ── o que vem do servidor ─────────────────────────────────────────────────────
const dash = ref<Dashboard | null>(null)
const horario = ref<Horario | null>(null)
const carregando = ref(false)
const carregandoHora = ref(false)
const erro = ref<string | null>(null)
const erroHorario = ref<string | null>(null)
// Cada rota com a sua vez: a resposta velha (filtro trocado no meio) não entra; o Dia | Mês relê só o
// Dashboard sem jogar fora o horário que ainda está chegando.
let vezDash = 0
let vezHora = 0
async function carregar(soDashboard = false) {
  const base = {
    inicio: periodo.value.inicio, fim: periodo.value.fim, comparar: comparar.value,
    plataformas: plataformas.value, centros: centros.value, produtos: produtos.value,
  }
  const minhaDash = ++vezDash
  carregando.value = true
  erro.value = null
  const lerDash = props.api<Dashboard>(`${ROTA_DASHBOARD}?${consulta({ ...base, agrupar: agrupar.value })}`).then(
    (d) => { if (minhaDash === vezDash) dash.value = d },
    (e) => {
      if (minhaDash !== vezDash) return
      dash.value = null
      erro.value = erroDaApi(e, 'Não deu para ler o Dashboard agora.')
    },
  ).finally(() => { if (minhaDash === vezDash) carregando.value = false })
  let lerHora: Promise<void> = Promise.resolve()
  if (!soDashboard) {
    const minhaHora = ++vezHora
    carregandoHora.value = true
    lerHora = props.api<Horario>(`${ROTA_HORARIO}?${consulta(base)}`).then(
      (h) => {
        if (minhaHora !== vezHora) return
        horario.value = h
        erroHorario.value = null
      },
      (e) => {
        if (minhaHora !== vezHora) return
        horario.value = null
        erroHorario.value = erroDaApi(e, 'Não deu para ler as vendas por horário agora.')
      },
    ).finally(() => { if (minhaHora === vezHora) carregandoHora.value = false })
  }
  await Promise.all([lerDash, lerHora])
}
defineExpose({ carregar })
onMounted(() => { void carregar() })
// Dia | Mês muda só o Dashboard (o horário não tem agrupar); o resto, as duas rotas.
watch(agrupar, () => { void carregar(true) })
let espera: ReturnType<typeof setTimeout> | undefined
watch([periodo, plataformas, centros, produtos, comparar], () => {
  clearTimeout(espera)
  espera = setTimeout(() => { void carregar() }, 350)
}, { deep: true })
function atualizar() {
  clearTimeout(espera)
  void carregar()
}

// ── as opções dos filtros (da rota; o que está marcado fica na lista mesmo sem venda) ──────────
const opcoesPlataforma = computed(() => {
  const lista = (dash.value?.opcoes.plataformas ?? []).map((p) => ({ valor: p.codigo, nome: p.nome }))
  return [...lista, ...plataformas.value.filter((v) => !lista.some((o) => o.valor === v)).map((v) => ({ valor: v, nome: v }))]
})
const opcoesCentro = computed(() => {
  const lista = (dash.value?.opcoes.centros ?? []).map((c) => ({ valor: c.id, nome: c.nome }))
  return [...lista, ...centros.value.filter((v) => !lista.some((o) => o.valor === v)).map((v) => ({ valor: v, nome: v }))]
})
const opcoesProduto = computed(() => {
  const lista = (dash.value?.opcoes.produtos ?? []).map((p) => ({ valor: p, nome: p }))
  return [...lista, ...produtos.value.filter((v) => !lista.some((o) => o.valor === v)).map((v) => ({ valor: v, nome: v }))]
})
const nomeDe = (lista: { valor: string; nome: string }[]) => (v: string) => lista.find((o) => o.valor === v)?.nome ?? v
const OPCOES_INDICADORES = INDICADORES.map((i) => ({ valor: i.valor, nome: i.nome }))
const OPCOES_COMPARAR = COMPARAR.map((c) => ({ valor: c.valor, nome: c.nome }))
const marcado = (ind: Indicador) => indicadores.value.includes(ind)

// ── os gráficos (sempre em barras) ───────────────────────────────────────────
type Grafico = {
  chave: string
  titulo: string
  subtitulo?: string
  formato: 'brl' | 'pct'
  legenda: { nome: string; cor: string }[]
  cores: string[]
  nomes: string[]
  rotulos: string[]
  geom: ReturnType<typeof geomBarrasGrupo>
  indicadores: Indicador[]
}
const SUB_PCT = '% vendido = custo do que foi vendido ÷ (vendido + estoque que sobrou)'
const porQuando = computed(() => (dash.value?.agrupar === 'mes' ? 'por mês' : 'por dia'))
const comComparar = computed(() => !!dash.value && !(dash.value.series.length === 1 && dash.value.series[0].chave === CHAVE_TOTAL))
const graficos = computed<Grafico[]>(() => {
  const d = dash.value
  if (!d || !d.series.length) return []
  const rotulos = d.series[0].pontos.map((p) => rotuloData(p.data, d.agrupar))
  const out: Grafico[] = []
  if (!comComparar.value) {
    const s = d.series[0]
    const grupo = (chave: string, inds: Indicador[], formato: 'brl' | 'pct', subtitulo?: string) => {
      const vis = inds.filter(marcado)
      if (!vis.length) return
      const nomes = vis.map((i) => INDICADORES.find((x) => x.valor === i)!.nome)
      out.push({
        chave, titulo: `${nomes.join(' × ')} ${porQuando.value}`, subtitulo: vis.includes('pct_vendido') ? subtitulo : undefined,
        formato, cores: vis.map((i) => COR_INDICADOR[i]), nomes, rotulos, indicadores: vis,
        legenda: vis.map((i, k) => ({ nome: nomes[k], cor: COR_INDICADOR[i] })),
        geom: geomBarrasGrupo(vis.map((i) => s.pontos.map((p) => valorDoPonto(i, p, s)))),
      })
    }
    grupo('valores', ['faturamento', 'rentabilidade'], 'brl')
    grupo('pcts', ['rentabilidade_pct', 'pct_vendido'], 'pct', SUB_PCT)
    return out
  }
  for (const ind of INDICADORES) {
    if (!marcado(ind.valor)) continue
    const cores = d.series.map((s, i) => corDaSerie(s.chave, i))
    out.push({
      chave: ind.valor, titulo: `${ind.nome} ${porQuando.value}`, formato: ind.formato,
      subtitulo: ind.valor === 'pct_vendido' ? SUB_PCT : undefined,
      cores, nomes: d.series.map((s) => s.nome), rotulos, indicadores: [ind.valor],
      legenda: d.series.map((s, i) => ({ nome: s.nome, cor: cores[i] })),
      geom: geomBarrasGrupo(d.series.map((s) => s.pontos.map((p) => valorDoPonto(ind.valor, p, s)))),
    })
  }
  return out
})
function dicaDaBarra(g: Grafico, s: number, i: number, v: number): string {
  const ind = g.indicadores.length > 1 ? g.indicadores[s] : g.indicadores[0]
  return `${g.nomes[s]} · ${g.rotulos[i]}: ${fmtValor(ind, v)}`
}
// As marcas do eixo y: o maior, o zero e, com negativo, o menor.
function marcasDoEixo(g: Grafico) {
  const { geom } = g
  const marcas = [{ v: 0, y: geom.zeroY }]
  if (geom.yMax > 0) marcas.unshift({ v: geom.yMax, y: geom.PAD.t })
  if (geom.yMin < 0) marcas.push({ v: geom.yMin, y: geom.H - geom.PAD.b })
  return marcas
}

// ── a caixa Vendas por horário ───────────────────────────────────────────────
const HORAS = Array.from({ length: 24 }, (_, h) => h)
const COR_FORTE = 'hsl(var(--primary))'
const COR_FRACA = 'hsl(var(--tema-cabecalho))'
const graficoHora = computed(() => {
  const h = horario.value
  if (!h) return null
  const pctDa = (horas: { hora: number; pct: number }[]) => HORAS.map((x) => horas.find((y) => y.hora === x)?.pct ?? 0)
  if (!comComparar.value) {
    return {
      geom: geomBarrasGrupo([pctDa(h.horas)], 1200, 170, { t: 8, r: 8, b: 22, l: 40 }),
      cor: (_s: number, i: number) => (h.fortes.includes(i) ? COR_FORTE : COR_FRACA),
      nomes: ['Todas'],
      legenda: [] as { nome: string; cor: string }[],
    }
  }
  const ordem = dash.value?.series.map((s) => s.chave) ?? []
  // A mesma cor da série nos outros gráficos (ligada pela chave).
  const cores = h.series.map((s, i) => {
    const k = ordem.indexOf(s.chave)
    return corDaSerie(s.chave, k >= 0 ? k : i)
  })
  return {
    geom: geomBarrasGrupo(h.series.map((s) => pctDa(s.horas)), 1200, 170, { t: 8, r: 8, b: 22, l: 40 }),
    cor: (s: number) => cores[s],
    nomes: h.series.map((s) => s.nome),
    legenda: h.series.map((s, i) => ({ nome: s.nome, cor: cores[i] })),
  }
})
const textoHorario = computed(() => {
  const h = horario.value
  if (!h) return ''
  if (!h.pedidos) return 'Nenhuma venda com horário no período.'
  return `Horários mais fortes: ${horasTexto(h.fortes)} (${fmtPct(h.pct_fortes, 0)} do valor) · mais fracos: ${horasTexto(h.fracas)}`
})

// ── a tabela, o Layout e o Excel ─────────────────────────────────────────────
const CHAVE_OCULTAS = 'valuation.dashboard.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'valuation.dashboard.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = JSON.parse(localStorage.getItem(CHAVE_OCULTAS) || '[]')
    if (Array.isArray(guardadas)) colunasOcultas.value = guardadas.filter((c) => COLUNAS.some((x) => x.chave === c))
  } catch { /* sem localStorage: todas à mostra */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, JSON.stringify(v)) } catch { /* só nesta aba */ }
  })
})
const SEM_FILTROS: Record<string, string[]> = {}
const SEM_OPCOES = {}
const linhas = computed(() => linhasDaTabela(dash.value, horario.value))
function baixarExcel() {
  const colunas = colunasVisiveis.value
  if (!colunas.length || !linhas.value.length || !dash.value) return
  const tabela = [colunas.map((c) => c.rotulo), ...linhas.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave)))]
  const url = URL.createObjectURL(new Blob([csvDoExcel(tabela)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `valuation-dashboard-${dash.value.inicio}-a-${dash.value.fim}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

const cards = computed(() => {
  const t = dash.value?.totais
  return [
    { chave: 'faturamento', nome: 'Faturamento', valor: fmtBRL(t?.faturamento) },
    { chave: 'rentabilidade', nome: 'Rentabilidade', valor: fmtBRL(t?.rentabilidade), negativo: (t?.rentabilidade ?? 0) < 0 },
    { chave: 'rentabilidade_pct', nome: 'Rentabilidade %', valor: fmtPct(t?.rentabilidade_pct) },
    { chave: 'pct_vendido', nome: '% vendido do estoque', valor: fmtPct(t?.pct_vendido), dica: SUB_PCT },
    { chave: 'meses', nome: 'Meses para vender o estoque', valor: fmtMeses(t?.meses_para_vender), dica: 'Estoque que sobrou ÷ custo vendido por mês no período.' },
  ]
})
</script>

<template>
  <div class="space-y-3" data-valuation-dashboard>
    <!-- Dia | Mês (o agrupar da rota). Não tem Hora. -->
    <div class="abas-padrao" role="tablist" aria-label="Agrupar" data-subabas-dashboard>
      <button
        v-for="a in ([['dia', 'Dia'], ['mes', 'Mês']] as const)"
        :key="a[0]"
        type="button"
        role="tab"
        class="aba-padrao"
        :class="agrupar === a[0] ? 'aba-ativa' : ''"
        :aria-selected="agrupar === a[0]"
        :data-agrupar="a[0]"
        @click="agrupar = a[0]"
      >
        {{ a[1] }}
      </button>
    </div>

    <!-- A barra, no padrão da Vendas: 28px (h-7). -->
    <div class="flex flex-wrap items-center gap-2" data-barra-dashboard>
      <ValuationDashboardEscolha
        v-model="plataformas"
        :opcoes="opcoesPlataforma"
        :rotulo="rotuloFiltro('Plataforma', plataformas, nomeDe(opcoesPlataforma))"
        titulo="Plataforma"
        data-filtro="plataforma"
      />
      <ValuationDashboardEscolha
        v-model="centros"
        :opcoes="opcoesCentro"
        :rotulo="rotuloFiltro('Centro de custo', centros, nomeDe(opcoesCentro))"
        titulo="Centro de custo"
        data-filtro="centro"
      />
      <ValuationDashboardEscolha
        v-model="produtos"
        :opcoes="opcoesProduto"
        :rotulo="rotuloFiltro('Produto', produtos, nomeDe(opcoesProduto))"
        titulo="Produto"
        dica="Cores, kits e salvados juntos."
        busca
        data-filtro="produto"
      />
      <select v-model="escolhaData" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Data" data-filtro="data" @change="mudarData">
        <option v-for="d in PERIODOS" :key="d" :value="String(d)">{{ d }} dias</option>
        <option value="datas">Datas específicas</option>
      </select>
      <template v-if="escolhaData === 'datas'">
        <label class="flex items-center gap-1 text-sm">De
          <input v-model="de" type="date" class="h-7 rounded border border-input bg-background px-1.5 text-sm" data-campo="de" />
        </label>
        <label class="flex items-center gap-1 text-sm">Até
          <input v-model="ate" type="date" class="h-7 rounded border border-input bg-background px-1.5 text-sm" data-campo="ate" />
        </label>
        <button type="button" class="btn btn-sm h-7 py-0" data-acao="aplicar-datas" @click="aplicarDatas">Aplicar</button>
      </template>
      <ValuationDashboardEscolha
        v-model="indicadores"
        :opcoes="OPCOES_INDICADORES"
        :rotulo="rotuloIndicadores(indicadores)"
        titulo="Indicadores dos gráficos"
        :limpar="false"
        :ativo="indicadores.length !== INDICADORES.length"
        data-filtro="indicadores"
      />
      <ValuationDashboardEscolha
        v-model="comparar"
        :opcoes="OPCOES_COMPARAR"
        :rotulo="rotuloComparar(comparar)"
        titulo="Comparar (um ou mais)"
        dica="Até 5 séries de maior faturamento + Outros."
        data-filtro="comparar"
      />
      <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="SEM_FILTROS" :opcoes="SEM_OPCOES" :ordem="ordem" />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!linhas.length || !colunasVisiveis.length" title="Baixar a tabela (colunas visíveis)" data-acao="excel" @click="baixarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <span v-if="dash" class="ml-auto text-xs text-muted-foreground tabular-nums" data-periodo>
        {{ rotuloData(dash.inicio, 'dia') }}/{{ dash.inicio.slice(0, 4) }} a {{ rotuloData(dash.fim, 'dia') }}/{{ dash.fim.slice(0, 4) }}
      </span>
    </div>
    <p v-if="problemaData" class="text-xs text-red-600 dark:text-red-400" role="alert" data-erro-datas>{{ problemaData }}</p>

    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400" role="alert" data-erro>
      {{ erro }} <button type="button" class="ml-2 text-xs underline" @click="atualizar">tentar de novo</button>
    </div>
    <div v-if="carregando && !dash" class="text-sm text-muted-foreground">
      <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
    </div>

    <template v-if="dash">
      <!-- Cards: os totais ("—" quando vier null) -->
      <div class="grid grid-cols-2 gap-2 md:grid-cols-5" data-cards>
        <div v-for="c in cards" :key="c.chave" class="rounded-md border px-3 py-2" :title="c.dica" :data-card="c.chave">
          <div class="text-[11px] text-muted-foreground">{{ c.nome }}</div>
          <div class="text-lg font-semibold tabular-nums" :class="c.negativo ? 'text-red-600 dark:text-red-400' : ''">{{ c.valor }}</div>
        </div>
      </div>

      <!-- Gráficos SEMPRE em barras (nunca linha) -->
      <div class="grid gap-3 xl:grid-cols-2">
        <section v-for="g in graficos" :key="g.chave" class="rounded-md border p-2" :data-grafico="g.chave">
          <h3 class="text-sm font-semibold">{{ g.titulo }}</h3>
          <p v-if="g.subtitulo" class="text-[11px] text-muted-foreground">{{ g.subtitulo }}</p>
          <svg :viewBox="`0 0 ${g.geom.W} ${g.geom.H}`" class="mt-1 h-auto w-full" role="img" :aria-label="g.titulo">
            <g v-for="m in marcasDoEixo(g)" :key="`m${m.v}`">
              <line v-if="m.v !== 0" :x1="g.geom.PAD.l" :x2="g.geom.W - g.geom.PAD.r" :y1="m.y" :y2="m.y" stroke="currentColor" stroke-opacity="0.12" />
              <text :x="g.geom.PAD.l - 4" :y="m.y + 3" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.6">{{ fmtEixo(m.v, g.formato) }}</text>
            </g>
            <rect
              v-for="b in g.geom.barras"
              :key="`${b.s}-${b.i}`"
              :x="b.x" :y="b.y" :width="Math.max(0.5, b.w - 0.5)" :height="Math.max(b.h, 0.5)"
              :fill="g.cores[b.s]"
              :data-barra="`${b.s}-${b.i}`"
              :data-valor="b.v"
            ><title>{{ dicaDaBarra(g, b.s, b.i, b.v) }}</title></rect>
            <line data-zero :x1="g.geom.PAD.l" :x2="g.geom.W - g.geom.PAD.r" :y1="g.geom.zeroY" :y2="g.geom.zeroY" stroke="currentColor" stroke-opacity="0.6" />
            <template v-for="(r, i) in g.rotulos" :key="`x${i}`">
              <text
                v-if="rotulosVisiveis(g.rotulos.length)[i]"
                :x="g.geom.PAD.l + i * g.geom.passo + g.geom.passo / 2" :y="g.geom.H - 6"
                text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.6"
              >{{ r }}</text>
            </template>
          </svg>
          <div class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px]" data-legenda>
            <span v-for="l in g.legenda" :key="l.nome" class="inline-flex items-center gap-1">
              <span class="inline-block size-2.5 rounded-sm" :style="{ background: l.cor }" />{{ l.nome }}
            </span>
          </div>
        </section>
      </div>
      <p v-if="!graficos.length" class="text-xs text-muted-foreground">Marque um ou mais Indicadores para ver os gráficos.</p>

      <!-- Vendas por horário (da rota /horario) -->
      <section class="rounded-md border p-2" data-horario>
        <h3 class="text-sm font-semibold">Vendas por horário</h3>
        <div v-if="erroHorario" class="mt-1 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-xs text-amber-700 dark:text-amber-300" role="alert" data-erro-horario>
          {{ erroHorario }}
        </div>
        <template v-else-if="horario && graficoHora">
          <p class="text-xs" data-texto-horario>{{ textoHorario }}</p>
          <p class="text-[11px] text-muted-foreground" data-pedidos-horario>
            {{ horario.pedidos.toLocaleString('pt-BR') }} pedidos com horário (a hora existe desde 09/11)
          </p>
          <svg :viewBox="`0 0 ${graficoHora.geom.W} ${graficoHora.geom.H}`" class="mt-1 h-auto w-full" role="img" aria-label="Vendas por horário">
            <line :x1="graficoHora.geom.PAD.l" :x2="graficoHora.geom.W - graficoHora.geom.PAD.r" :y1="graficoHora.geom.PAD.t" :y2="graficoHora.geom.PAD.t" stroke="currentColor" stroke-opacity="0.12" />
            <text :x="graficoHora.geom.PAD.l - 4" :y="graficoHora.geom.PAD.t + 3" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.6">{{ fmtEixo(graficoHora.geom.yMax, 'pct') }}</text>
            <rect
              v-for="b in graficoHora.geom.barras"
              :key="`h${b.s}-${b.i}`"
              :x="b.x" :y="b.y" :width="Math.max(0.5, b.w - 0.5)" :height="Math.max(b.h, 0.5)"
              :fill="graficoHora.cor(b.s, b.i)"
              :data-hora="`${b.s}-${b.i}`"
            ><title>{{ graficoHora.nomes[b.s] }} · {{ hh(b.i) }}: {{ fmtPct(b.v) }}</title></rect>
            <line :x1="graficoHora.geom.PAD.l" :x2="graficoHora.geom.W - graficoHora.geom.PAD.r" :y1="graficoHora.geom.zeroY" :y2="graficoHora.geom.zeroY" stroke="currentColor" stroke-opacity="0.6" />
            <text
              v-for="hora in HORAS"
              :key="`t${hora}`"
              :x="graficoHora.geom.PAD.l + hora * graficoHora.geom.passo + graficoHora.geom.passo / 2" :y="graficoHora.geom.H - 6"
              text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.6"
            >{{ hh(hora) }}</text>
          </svg>
          <div v-if="graficoHora.legenda.length" class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px]" data-legenda-horario>
            <span v-for="l in graficoHora.legenda" :key="l.nome" class="inline-flex items-center gap-1">
              <span class="inline-block size-2.5 rounded-sm" :style="{ background: l.cor }" />{{ l.nome }}
            </span>
          </div>
        </template>
        <p v-else-if="carregandoHora" class="text-xs text-muted-foreground"><Loader2 class="inline h-3.5 w-3.5 animate-spin" /> carregando…</p>
      </section>

      <!-- A tabela das séries (.tabela-padrao) -->
      <div class="overflow-x-auto rounded border-[0.75px]" data-tabela-dashboard>
        <table class="tabela-padrao w-full border-collapse">
          <thead>
            <tr>
              <th
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="h-[34px] whitespace-nowrap px-2 py-[5px]"
                :class="c.chave === 'serie' ? 'text-left' : 'text-center'"
                v-bind="cabecalhoDaColuna(c.chave)"
              >{{ c.rotulo }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!linhas.length">
              <td :colspan="Math.max(1, colunasVisiveis.length)" class="py-6 text-center text-muted-foreground">Sem vendas no período.</td>
            </tr>
            <tr v-for="l in linhas" :key="l.chave" :class="l.total ? 'font-semibold' : ''" :data-serie="l.chave">
              <td
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="h-[34px] whitespace-nowrap px-2 py-0 tabular-nums"
                :class="[c.chave === 'serie' ? 'text-left' : 'text-center', c.chave === 'rentabilidade' && l.totais.rentabilidade < 0 ? 'text-red-600 dark:text-red-400' : '']"
                :data-celula="c.chave"
              >{{ textoDaCelula(l, c.chave) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
