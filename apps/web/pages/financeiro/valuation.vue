<script setup lang="ts">
// Valuation — duas abas:
//   1) Resumo: relatório de faturamento dos últimos 3 meses (porta web do
//      antigo PDF diário). Consulta ao vivo davinci.bling_orders / valuation
//      / stores (atualizadas pela rotina das 5h).
//   2) Estoque Bling: último snapshot diário do estoque por local
//      (PI/SA/SP/RA/CD/CI/US/Eletro/Mala/Outros). Gravado pelo cron arq
//      `valuation_estoque_snapshot` (~08h BRT) em valuation_estoque_bling_diario.
//
// M-802 (11/12/2026; regra do dono: o Gerente é a 1ª aba e é ela que abre; as demais em A–Z): as abas
// Gerente | A Receber | Estoque Bling | Resumo, no padrão .abas-padrao das outras telas. O Gerente é o
// GerenteArea com a lista PRÓPRIA da Valuation (area = 'valuation', M-801; só administrador, como a
// tela). A aba fica no endereço (?tab=gerente|saldo|estoque|resumo: lida na entrada, gravada ao trocar;
// sem ?tab=, o Gerente, depois da senha extra como hoje); a sub-aba do Gerente, no ?gerente=
// (tarefas|resumo; o link do sino abre o Resumo), que sai fora do Gerente. O Gerente não carrega nada
// da Valuation (nem o Recarregar aparece); as outras abas não mudam por dentro.
//
// M-1064 (Prévia 156, 17/12/2026): a aba Dashboard, a ÚLTIMA, depois do Resumo (decisão do dono, fora
// do A–Z da M-802), com a mesma senha. A tela mora em components/ValuationDashboard.vue (Dia | Mês,
// filtros, Indicadores, Comparar, gráficos só em barras e Vendas por horário), que recebe o `api` da
// Valuation (manda o X-Valuation-Token), carrega sozinha ao abrir e tem o próprio Atualizar: aqui o
// Recarregar some nela (como no Gerente). Trancar desmonta a aba (some tudo o que ela leu).
import { computed, onMounted, ref, watch } from 'vue'
import { Info, Loader2, RefreshCw } from 'lucide-vue-next'
import { usePlataformas } from '~/composables/usePlataformas'

definePageMeta({
  middleware: ['admin'],
})

const acesso = useAcessoValuation()
const { api, token: unlockToken, trancar: lockOut } = acesso

type ValuationMes = {
  mes: string
  caixa: number | null
  receber: number | null
  estoque: number | null
  total: number | null
  rentabilidade: number | null
  data_snapshot: string | null
  caixa_em: string | null
  receber_em: string | null
  estoque_em: string | null
}
type OperacionalLinha = {
  chave: string
  label: string
  formato: 'brl' | 'pct'
  descricao: string
  valores: (number | null)[]
}
type OperacionalSecao = {
  meses: string[]
  linhas: OperacionalLinha[]
}
type ComercialEquipe = {
  // O número da equipe do cadastro (M-938); null = Sem equipe.
  empresa: number | null
  label: string
  aguardando_devolucao: (number | null)[]
  taxa_devolucao: (number | null)[]
}
type ComercialSecao = {
  meses: string[]
  total_aguardando_devolucao: (number | null)[]
  total_taxa_devolucao: (number | null)[]
  desc_aguardando_devolucao: string
  desc_taxa_devolucao: string
  empresas: ComercialEquipe[]
}
type FaturamentoGrpLinha = {
  grp: string
  faturamento: number
  custo: number
  rentabilidade: number
  margem: number | null
  // M-1065: no lugar do Giro (passava de 100%). Só no bloco por categoria; null = "—".
  pct_vendido: number | null
  meses_vender: number | null
}
type FaturamentoMesSecao = {
  mes: string
  linhas: FaturamentoGrpLinha[]
  total_faturamento: number
  total_custo: number
  total_rentabilidade: number
  total_margem: number | null
  total_pct_vendido: number | null
  total_meses_vender: number | null
}
type Report = {
  gerado_em: string
  situacoes_label: string
  valuation_meses: ValuationMes[]
  operacional: OperacionalSecao
  comercial: ComercialSecao
  por_marketplace: FaturamentoMesSecao[]
  por_categoria: FaturamentoMesSecao[]
}
type EstoqueLocal = { local: string; qtd: number; valor: number }
type EstoqueSnapshot = {
  data: string
  updated_at: string
  total_qtd: number
  total_valor: number
  locais: EstoqueLocal[]
}
type SaldoCelula = { disponivel: number | null; a_receber: number | null; nota?: string | null }
type SaldoLoja = {
  loja: string
  saldos: Record<string, SaldoCelula>
  total_a_receber: number
}
type SaldoSnapshot = {
  data: string
  updated_at: string
  marketplaces: string[]
  lojas: SaldoLoja[]
  total_a_receber: number
  total_disponivel: number
}

type Tab = 'gerente' | 'saldo' | 'estoque' | 'resumo' | 'dashboard'
// M-802: o Gerente primeiro; as demais em A–Z (A Receber, Estoque Bling, Resumo). M-1064: o Dashboard
// por último, depois do Resumo (decisão do dono, fora do A–Z).
const ABAS: { valor: Tab; rotulo: string }[] = [
  { valor: 'gerente', rotulo: 'Gerente' },
  { valor: 'saldo', rotulo: 'A Receber' },
  { valor: 'estoque', rotulo: 'Estoque Bling' },
  { valor: 'resumo', rotulo: 'Resumo' },
  { valor: 'dashboard', rotulo: 'Dashboard' },
]
function ehTab(v: unknown): v is Tab {
  return typeof v === 'string' && ABAS.some((a) => a.valor === v)
}
const route = useRoute()
const router = useRouter()
// M-802: a aba do endereço; sem ela (ou com uma que não existe), o Gerente.
const tab = ref<Tab>(ehTab(route.query.tab) ? route.query.tab : 'gerente')
// M-802: a sub-aba do Gerente (Tarefas | Resumo) no endereço; o link do sino abre o Resumo.
const gerenteAba = ref<'tarefas' | 'resumo'>(route.query.gerente === 'resumo' ? 'resumo' : 'tarefas')

// Loading/erro por aba — cada uma carrega na primeira ativação (lazy).
const loadingResumo = ref(false)
const loadingEstoque = ref(false)
const loadingSaldo = ref(false)
const errorResumo = ref<string | null>(null)
const errorEstoque = ref<string | null>(null)
const errorSaldo = ref<string | null>(null)
const resumo = ref<Report | null>(null)
const estoque = ref<EstoqueSnapshot | null>(null)
const saldo = ref<SaldoSnapshot | null>(null)

// Total e equipes comerciais, sem subdivisão por membros. A chave é a equipe, não o nome: uma equipe
// pode se chamar "Total" ou "Sem equipe" (M-938).
type ComRow = {
  chave: string
  label: string
  aguardando_devolucao: (number | null)[]
  taxa_devolucao: (number | null)[]
  isTotal?: boolean
}
const comRows = computed<ComRow[]>(() => {
  const c = resumo.value?.comercial
  if (!c) return []
  return [
    {
      chave: 'total', label: 'Total', aguardando_devolucao: c.total_aguardando_devolucao,
      taxa_devolucao: c.total_taxa_devolucao, isTotal: true,
    },
    ...c.empresas.map((e) => ({
      chave: e.empresa == null ? 'sem' : `e${e.empresa}`, label: e.label, aguardando_devolucao: e.aguardando_devolucao,
      taxa_devolucao: e.taxa_devolucao,
    })),
  ]
})

// Margem operacional (categoria / plataforma). O backend manda uma seção por
// mês (com linhas por grupo); aqui pivotamos p/ linhas = grupo, colunas = mês
// × (valor, %). valor = lucro (faturamento − custo); % = lucro ÷ faturamento.
type MargemRow = {
  grp: string
  faturamento: (number | null)[]
  valor: (number | null)[]
  pct: (number | null)[]
  pctVendido: (number | null)[]
  mesesVender: (number | null)[]
}
type MargemTabela = {
  meses: string[]
  rows: MargemRow[]
  totalFaturamento: (number | null)[]
  totalValor: (number | null)[]
  totalPct: (number | null)[]
  totalPctVendido: (number | null)[]
  totalMesesVender: (number | null)[]
}
// M-777: nomes e ordem das plataformas vêm do cadastro (lido uma vez para o app inteiro).
const plataformas = usePlataformas()
// `ordenar` (M-777): a ordem das linhas; sem ele, A–Z como sempre (o bloco por categoria).
function pivotMargem(
  secoes: FaturamentoMesSecao[] | undefined,
  ordenar: (a: string, b: string) => number = (a, b) => a.localeCompare(b, 'pt-BR'),
): MargemTabela {
  const secs = secoes ?? []
  const meses = secs.map((s) => s.mes)
  const grps = new Set<string>()
  for (const s of secs) for (const l of s.linhas) grps.add(l.grp)
  const rows: MargemRow[] = [...grps]
    .sort(ordenar)
    .map((grp) => ({
      grp,
      faturamento: secs.map((s) => s.linhas.find((l) => l.grp === grp)?.faturamento ?? null),
      valor: secs.map((s) => s.linhas.find((l) => l.grp === grp)?.rentabilidade ?? null),
      pct: secs.map((s) => s.linhas.find((l) => l.grp === grp)?.margem ?? null),
      pctVendido: secs.map((s) => s.linhas.find((l) => l.grp === grp)?.pct_vendido ?? null),
      mesesVender: secs.map((s) => s.linhas.find((l) => l.grp === grp)?.meses_vender ?? null),
    }))
  return {
    meses,
    rows,
    totalFaturamento: secs.map((s) => s.total_faturamento ?? null),
    totalValor: secs.map((s) => s.total_rentabilidade ?? null),
    totalPct: secs.map((s) => s.total_margem ?? null),
    totalPctVendido: secs.map((s) => s.total_pct_vendido ?? null),
    totalMesesVender: secs.map((s) => s.total_meses_vender ?? null),
  }
}
// Bandas de cor por mês (estilo Excel): cada mês (grupo de colunas) recebe uma
// cor rotativa — cabeçalho mais forte, células mais suaves e uma borda grossa
// à esquerda separando os grupos. Reusado por todas as tabelas com meses.
const MES_BANDS = [
  {
    head: 'bg-sky-100 dark:bg-sky-900/40',
    cell: 'bg-sky-50/60 dark:bg-sky-900/10',
    sep: 'border-l-[3px] border-sky-400 dark:border-sky-600',
  },
  {
    head: 'bg-amber-100 dark:bg-amber-900/40',
    cell: 'bg-amber-50/60 dark:bg-amber-900/10',
    sep: 'border-l-[3px] border-amber-400 dark:border-amber-600',
  },
  {
    head: 'bg-emerald-100 dark:bg-emerald-900/40',
    cell: 'bg-emerald-50/60 dark:bg-emerald-900/10',
    sep: 'border-l-[3px] border-emerald-400 dark:border-emerald-600',
  },
]
function mesBand(i: number) {
  return MES_BANDS[((i % MES_BANDS.length) + MES_BANDS.length) % MES_BANDS.length]
}

const catTabela = computed(() => pivotMargem(resumo.value?.por_categoria))
// M-1065: as dicas (i) das duas colunas novas do bloco por categoria (a mesma explicação do título).
const DICA_ESTOQUE_QUE_SOBROU = 'Estoque que sobrou no fim do mês: de 12/2026 em diante, o valor do Estoque do DaVinci, '
  + 'separado em Celular/Mala/Eletro pelo centro de custo do produto; antes, a foto do Estoque Bling (Celular = soma dos 7 '
  + 'armazéns). Kit, Acessórios e Insumos usam o estoque de Celular. Sem estoque no mês: "—".'
const DICA_PCT_VENDIDO = '% vendido = custo dos produtos vendidos da categoria no mês ÷ (esse vendido + o estoque que '
  + `sobrou) × 100. Nunca passa de 100%. ${DICA_ESTOQUE_QUE_SOBROU}`
const DICA_MESES_VENDER = 'Meses p/ vender o estoque = estoque que sobrou ÷ custo vendido no mês. No mês em andamento a '
  + 'venda é projetada (vendido até hoje ÷ dias passados × dias do mês). Nada vendido: "—". ' + DICA_ESTOQUE_QUE_SOBROU
// M-777 (11/12/2026): o bloco plataforma segue a ordem do cadastro de Plataforma (Cadastros › Contas);
// o que não está no cadastro, inclusive "Sem marketplace", vai para o fim, em A–Z pelo nome que aparece.
// Só as linhas com venda no período (as que vieram do servidor), como antes.
// (fora do cadastro, plataformas.ordem() dá 9999)
function ordemPlataforma(a: string, b: string): number {
  return plataformas.ordem(a) - plataformas.ordem(b)
    || (plataformas.ordem(a) >= 9999 ? mktTitle(a).localeCompare(mktTitle(b), 'pt-BR') : 0)
    || a.localeCompare(b, 'pt-BR')
}
const mktTabela = computed(() => pivotMargem(resumo.value?.por_marketplace, ordemPlataforma))
// `rich` = bloco por categoria (colunas Faturamento + Rent. + Rent.% + % vendido + Meses p/ vender;
// M-1065: o Giro% saiu, ele passava de 100%).
// Plataforma segue enxuto (só Valor + %).
const margemBlocos = computed(() => [
  {
    key: 'categoria',
    titulo: 'Margem operacional — categoria',
    tabela: catTabela.value,
    label: (g: string) => g,
    rich: true,
  },
  {
    key: 'plataforma',
    titulo: 'Margem operacional — plataforma',
    tabela: mktTabela.value,
    label: (g: string) => mktTitle(g),
    rich: false,
  },
])

async function loadResumo() {
  if (!unlockToken.value) return
  loadingResumo.value = true
  errorResumo.value = null
  try {
    resumo.value = await api<Report>('/api/financeiro/valuation')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (unlockToken.value) errorResumo.value = code || e?.message || 'erro'
  } finally {
    loadingResumo.value = false
  }
}

async function loadEstoque() {
  if (!unlockToken.value) return
  loadingEstoque.value = true
  errorEstoque.value = null
  try {
    estoque.value = await api<EstoqueSnapshot>(
      '/api/financeiro/valuation/estoque-bling',
    )
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (unlockToken.value) errorEstoque.value = code || e?.message || 'erro'
  } finally {
    loadingEstoque.value = false
  }
}

async function loadSaldo() {
  if (!unlockToken.value) return
  loadingSaldo.value = true
  errorSaldo.value = null
  try {
    saldo.value = await api<SaldoSnapshot>(
      '/api/financeiro/valuation/saldo-marketplace',
    )
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (unlockToken.value) errorSaldo.value = code || e?.message || 'erro'
  } finally {
    loadingSaldo.value = false
  }
}

function setTab(t: Tab) {
  tab.value = t
  // M-802: o Gerente não carrega nada da Valuation (o GerenteArea lê as tarefas dele). M-1064: o
  // Dashboard carrega sozinho ao abrir (ValuationDashboard).
  if (t === 'gerente' || t === 'dashboard') return
  if (!unlockToken.value) return
  if (t === 'resumo' && !resumo.value && !loadingResumo.value) void loadResumo()
  if (t === 'estoque' && !estoque.value && !loadingEstoque.value) void loadEstoque()
  if (t === 'saldo' && !saldo.value && !loadingSaldo.value) void loadSaldo()
}

function reload() {
  if (!unlockToken.value) return
  // M-802: no Gerente, nada (sem cair no A Receber). M-1064: no Dashboard também (ele tem o
  // próprio Atualizar e carrega sozinho ao montar, inclusive depois da senha).
  if (tab.value === 'gerente' || tab.value === 'dashboard') return
  if (tab.value === 'resumo') void loadResumo()
  else if (tab.value === 'estoque') void loadEstoque()
  else if (tab.value === 'saldo') void loadSaldo()
}

watch(unlockToken, (chave) => {
  if (chave) reload()
  else {
    resumo.value = null
    estoque.value = null
    saldo.value = null
  }
}, { flush: 'sync' })

// M-802: a aba e a sub-aba do Gerente vão para o endereço ao trocar (o F5 volta nelas); fora do
// Gerente o ?gerente= sai. Também ao montar (só no navegador): quem chega a outra aba com ?gerente=
// perde o dele.
function sincronizarUrl() {
  const query = { ...route.query }
  query.tab = tab.value
  if (tab.value === 'gerente') query.gerente = gerenteAba.value
  else delete query.gerente
  if (query.tab === route.query.tab && query.gerente === route.query.gerente) return
  void router.replace({ query })
}
watch([tab, gerenteAba], sincronizarUrl)
onMounted(() => {
  if (tab.value !== 'gerente' && 'gerente' in route.query) sincronizarUrl()
})
// O endereço muda com a página aberta (o link do sino, voltar/avançar): a aba e a sub-aba seguem.
watch(
  () => [route.query.tab, route.query.gerente],
  ([t, g]) => {
    const nova: Tab = ehTab(t) ? t : 'gerente'
    if (nova !== tab.value) setTab(nova)
    if (nova === 'gerente') gerenteAba.value = g === 'resumo' ? 'resumo' : 'tarefas'
  },
)

function fmtBRL(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
function fmtInt(n: number | null | undefined): string {
  if (n == null) return '—'
  return Number(n).toLocaleString('pt-BR')
}
function fmtPct(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return `${n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
}
// M-1065: Meses p/ vender o estoque, com 1 casa ("5,7"); null (sem estoque ou nada vendido) = "—".
function fmtMeses(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
}
function mesLabel(iso: string): string {
  const [y, m] = iso.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleDateString('pt-BR', { month: 'short', year: 'numeric' })
}
function diaCurto(iso: string | null): string {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  return `${String(d).padStart(2, '0')}/${String(m).padStart(2, '0')}`
}
function diaLabel(iso: string | null): string {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}
// Tooltip das células de saldo: cada campo vem da última leitura preenchida
// do mês (podem ser dias diferentes — caixa de hoje, estoque de ontem).
function leituraDe(iso: string | null): string {
  return iso ? `Leitura de ${diaLabel(iso)}` : ''
}
// Leitura de um dia diferente do "(até dd/mm)" do cabeçalho → mostra a data
// embaixo do valor (visível sem hover; Eduardo prefere informação à vista).
function leituraDefasada(iso: string | null, m: ValuationMes): boolean {
  return !!iso && !!m.data_snapshot && iso !== m.data_snapshot
}

const valMeses = computed(() => resumo.value?.valuation_meses ?? [])
const geradoEm = computed(() =>
  resumo.value ? new Date(resumo.value.gerado_em).toLocaleString('pt-BR') : '',
)
const estoqueUpdatedEm = computed(() =>
  estoque.value ? new Date(estoque.value.updated_at).toLocaleString('pt-BR') : '',
)
const saldoUpdatedEm = computed(() =>
  saldo.value ? new Date(saldo.value.updated_at).toLocaleString('pt-BR') : '',
)
// M-777 (11/12/2026): o nome é o do cadastro de Plataforma (Cadastros › Contas): "Mercado Livre"
// virou "ML"; 'mercadolivre' vale ml. Saiu o dicionário fixo. Chave fora do cadastro: 1ª letra
// maiúscula, como antes. A chave (o código) continua a mesma em tudo; só o texto muda.
function mktTitle(m: string): string {
  return plataformas.nome(m, m.charAt(0).toUpperCase() + m.slice(1))
}
// Totais por coluna de marketplace (rodapé da planilha).
function colTotalReceber(m: string): number {
  return (saldo.value?.lojas ?? []).reduce((s, l) => s + (l.saldos[m]?.a_receber ?? 0), 0)
}
function colTotalDisp(m: string): number {
  return (saldo.value?.lojas ?? []).reduce((s, l) => s + (l.saldos[m]?.disponivel ?? 0), 0)
}
const loading = computed(() =>
  tab.value === 'gerente' || tab.value === 'dashboard'
    ? false
    : tab.value === 'resumo'
      ? loadingResumo.value
      : tab.value === 'estoque'
        ? loadingEstoque.value
        : loadingSaldo.value,
)
</script>

<template>
  <SenhaExtraTrava v-if="!unlockToken" titulo="Valuation" :trava="acesso" />

  <!-- ─────────────────────────────────── Conteúdo desbloqueado ─────────── -->
  <div v-else class="space-y-4 p-4">
    <div class="flex flex-wrap items-center gap-2">
      <h1 class="text-xl font-semibold">Valuation</h1>
      <span class="text-xs text-muted-foreground ml-2">
        {{ tab === 'gerente'
          ? 'Tarefas e resumo do Gerente da Valuation.'
          : tab === 'resumo'
            ? 'Faturamento, custo, rentabilidade e margem dos últimos 3 meses.'
            : tab === 'dashboard'
              ? 'Faturamento, rentabilidade e % vendido do estoque por dia ou mês, com filtros e comparativo.'
            : tab === 'estoque'
              ? 'Estoque Bling por local — snapshot diário.'
              : 'Saldo das contas por marketplace — snapshot diário.' }}
      </span>
      <FinanceiroBloquear class="ml-auto" @click="lockOut" />
      <!-- M-802: no Gerente, sem o Recarregar (ele não carrega nada da Valuation). M-1064: no
           Dashboard também (ele tem o Atualizar dele). -->
      <button
        v-if="tab !== 'gerente' && tab !== 'dashboard'"
        class="inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
        :disabled="loading"
        @click="reload"
      >
        <RefreshCw class="size-3.5" :class="{ 'animate-spin': loading }" /> Recarregar
      </button>
    </div>

    <!-- M-802: as abas no padrão das outras telas (.abas-padrao/.aba-padrao/.aba-ativa, do
         globals.css): Gerente primeiro, as demais em A–Z. -->
    <div class="abas-padrao" role="tablist" aria-label="Abas da Valuation" data-abas-valuation>
      <button
        v-for="a in ABAS"
        :key="a.valor"
        type="button"
        role="tab"
        class="aba-padrao"
        :class="tab === a.valor ? 'aba-ativa' : ''"
        :aria-selected="tab === a.valor"
        :data-aba="a.valor"
        @click="setTab(a.valor)"
      >
        {{ a.rotulo }}
      </button>
    </div>

    <!-- M-802: o Gerente (Tarefas | Resumo, a lista da Valuation). -->
    <GerenteArea v-if="tab === 'gerente'" v-model:aba="gerenteAba" area="valuation" />

    <!-- M-1064: o Dashboard (a mesma senha: o api da Valuation manda o X-Valuation-Token). -->
    <ValuationDashboard v-if="tab === 'dashboard'" :api="api" />

    <!-- ─────────────────────────────────────────  Aba RESUMO  ───────────────────── -->
    <template v-if="tab === 'resumo'">
      <p v-if="resumo" class="text-xs text-muted-foreground">
        Atualizado às 5h diariamente · gerado {{ geradoEm }}.
        Faturamento considera: {{ resumo.situacoes_label }}.
        Custo / Rentabilidade / Margem: <b>Em aberto, Em andamento e Entregue</b>. Margem = Rentabilidade ÷ Custo.
      </p>

      <div v-if="errorResumo" class="text-sm text-destructive">{{ errorResumo }}</div>
      <div v-if="loadingResumo && !resumo" class="text-sm text-muted-foreground">
        <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
      </div>

      <template v-if="resumo">
        <!-- 1. Valuation 3 meses -->
        <section class="space-y-2">
          <h2 class="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Valuation — 3 meses
          </h2>
          <div class="overflow-auto rounded border max-h-[75vh] focus:outline-none" tabindex="0">
            <table class="w-full text-xs border-collapse">
              <thead class="bg-background sticky top-0 z-20">
                <tr>
                  <th class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Componente</th>
                  <th
                    v-for="(m, mi) in valMeses"
                    :key="m.mes"
                    class="text-right px-2 py-1 font-semibold text-[11px] border capitalize"
                    :class="[mesBand(mi).head, mesBand(mi).sep]"
                  >
                    {{ mesLabel(m.mes) }}
                    <span v-if="m.data_snapshot" class="block text-[10px] normal-case font-normal text-muted-foreground/70">
                      (até {{ diaCurto(m.data_snapshot) }})
                    </span>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr class="border-t hover:brightness-95 dark:hover:brightness-110">
                  <td class="px-2 py-1 border font-medium">Caixa</td>
                  <td v-for="(m, mi) in valMeses" :key="m.mes" class="px-2 py-1 text-right tabular-nums border" :class="mesBand(mi).sep" :title="leituraDe(m.caixa_em)">
                    {{ fmtBRL(m.caixa) }}
                    <span v-if="leituraDefasada(m.caixa_em, m)" class="block text-[10px] font-normal text-muted-foreground">leitura de {{ diaCurto(m.caixa_em) }}</span>
                  </td>
                </tr>
                <tr class="border-t bg-muted/20 hover:brightness-95 dark:hover:brightness-110">
                  <td class="px-2 py-1 border font-medium">A Receber</td>
                  <td v-for="(m, mi) in valMeses" :key="m.mes" class="px-2 py-1 text-right tabular-nums border" :class="mesBand(mi).sep" :title="leituraDe(m.receber_em)">
                    {{ fmtBRL(m.receber) }}
                    <span v-if="leituraDefasada(m.receber_em, m)" class="block text-[10px] font-normal text-muted-foreground">leitura de {{ diaCurto(m.receber_em) }}</span>
                  </td>
                </tr>
                <tr class="border-t hover:brightness-95 dark:hover:brightness-110">
                  <td class="px-2 py-1 border font-medium">Estoque</td>
                  <td v-for="(m, mi) in valMeses" :key="m.mes" class="px-2 py-1 text-right tabular-nums border" :class="mesBand(mi).sep" :title="leituraDe(m.estoque_em)">
                    {{ fmtBRL(m.estoque) }}
                    <span v-if="leituraDefasada(m.estoque_em, m)" class="block text-[10px] font-normal text-muted-foreground">leitura de {{ diaCurto(m.estoque_em) }}</span>
                  </td>
                </tr>
                <tr class="bg-muted/40 font-semibold">
                  <td class="px-2 py-1.5 border">TOTAL VALUATION</td>
                  <td v-for="(m, mi) in valMeses" :key="m.mes" class="px-2 py-1.5 text-right tabular-nums border" :class="mesBand(mi).sep">
                    {{ fmtBRL(m.total) }}
                  </td>
                </tr>
                <tr class="bg-amber-50 dark:bg-amber-950/30 font-semibold">
                  <td class="px-2 py-1.5 border">Rentabilidade (mês)</td>
                  <td v-for="(m, mi) in valMeses" :key="m.mes" class="px-2 py-1.5 text-right tabular-nums border" :class="mesBand(mi).sep">
                    {{ fmtBRL(m.rentabilidade) }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- 3. Operacional — 3 meses (situações / reembolso / devoluções por mês) -->
        <section class="space-y-2">
          <h2 class="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Operacional — 3 meses
            <span class="normal-case text-xs text-muted-foreground">(situações, reembolso e devoluções por mês)</span>
          </h2>
          <div class="overflow-auto rounded border max-h-[75vh] focus:outline-none" tabindex="0">
            <table class="w-full text-xs border-collapse">
              <thead class="bg-background sticky top-0 z-20">
                <tr>
                  <th class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Métrica</th>
                  <th
                    v-for="(m, mi) in resumo.operacional.meses"
                    :key="m"
                    class="text-right px-2 py-1 font-semibold text-[11px] border capitalize"
                    :class="[mesBand(mi).head, mesBand(mi).sep]"
                  >
                    {{ mesLabel(m) }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="linha in resumo.operacional.linhas"
                  :key="linha.chave"
                  class="border-t hover:brightness-95 dark:hover:brightness-110"
                >
                  <td class="px-2 py-1 border font-medium">
                    <span
                      class="inline-flex items-center gap-1.5 cursor-help"
                      :title="linha.descricao"
                    >
                      {{ linha.label }}
                      <Info class="h-3.5 w-3.5 text-muted-foreground/60 shrink-0" />
                    </span>
                  </td>
                  <td
                    v-for="(v, i) in linha.valores"
                    :key="resumo.operacional.meses[i]"
                    class="px-2 py-1 text-right tabular-nums border"
                    :class="[mesBand(i).cell, mesBand(i).sep]"
                  >
                    {{ linha.formato === 'pct' ? fmtPct(v) : fmtBRL(v) }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- 4. Comercial — 3 meses, por equipe -->
        <section class="space-y-2">
          <h2 class="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Comercial — 3 meses
            <span class="normal-case text-xs text-muted-foreground">(aguardando devolução e taxa de devolução, por equipe)</span>
          </h2>

          <div class="overflow-x-auto rounded border">
            <table class="w-full text-xs border-collapse">
              <thead class="bg-background">
                <tr>
                  <th rowspan="2" class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border align-bottom">
                    Equipe
                  </th>
                  <th
                    v-for="(m, mi) in resumo.comercial.meses"
                    :key="m"
                    colspan="2"
                    class="text-center px-2 py-1 font-semibold text-[11px] border capitalize"
                    :class="[mesBand(mi).head, mesBand(mi).sep]"
                  >
                    {{ mesLabel(m) }}
                  </th>
                </tr>
                <tr>
                  <template v-for="(m, mi) in resumo.comercial.meses" :key="`h-${m}`">
                    <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="[mesBand(mi).head, mesBand(mi).sep]">
                      <span class="inline-flex items-center gap-1 cursor-help" :title="resumo.comercial.desc_aguardando_devolucao">
                        Aguard. Devol. <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                      </span>
                    </th>
                    <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                      <span class="inline-flex items-center gap-1 cursor-help" :title="resumo.comercial.desc_taxa_devolucao">
                        Taxa <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                      </span>
                    </th>
                  </template>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in comRows"
                  :key="row.chave"
                  class="border-t hover:brightness-95 dark:hover:brightness-110"
                  :class="{ 'font-semibold': row.isTotal }"
                >
                  <td class="px-2 py-1 border">
                    {{ row.label }}
                  </td>
                  <template v-for="(m, i) in resumo.comercial.meses" :key="`${row.chave}-${m}`">
                    <td class="px-2 py-1 text-right tabular-nums border" :class="[mesBand(i).cell, mesBand(i).sep]">{{ fmtBRL(row.aguardando_devolucao[i]) }}</td>
                    <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtPct(row.taxa_devolucao[i]) }}</td>
                  </template>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- 5. Margem operacional — categoria e plataforma (3 meses).
             Rentabilidade: valor = lucro (faturamento − custo); % = lucro ÷
             faturamento × 100. Status: Em andamento, Entregue, Perdimento,
             Resolvido, Enviado Fake.
             No bloco por CATEGORIA (rich): Faturamento, Rentabilidade (valor +
             %), % vendido (custo dos produtos vendidos ÷ (esse vendido + o
             estoque que sobrou no bucket no fim do mês), até 100%) e Meses p/
             vender (estoque que sobrou ÷ venda do mês; no mês em andamento a
             venda é projetada) — M-1065, no lugar do Giro%, que passava de
             100%. Estoque: de 12/2026 em diante, o do Estoque do DaVinci pelo
             centro de custo (Celular/Mala/Eletro); antes, a foto do Bling.
             Kit, Acessórios e Insumos usam o estoque de Celular. -->
        <section v-for="bloco in margemBlocos" :key="bloco.key" class="space-y-2">
          <h2 class="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            {{ bloco.titulo }}
            <span v-if="bloco.rich" class="normal-case text-xs text-muted-foreground">(Rent.: lucro ÷ faturamento · % vendido: vendido ÷ (vendido + estoque que sobrou) · Meses: estoque ÷ venda do mês)</span>
            <span v-else class="normal-case text-xs text-muted-foreground">(valor = lucro do pedido · % = lucro ÷ faturamento)</span>
          </h2>
          <div class="overflow-x-auto rounded border">
            <table class="w-full text-xs border-collapse">
              <thead class="bg-background">
                <tr>
                  <th rowspan="2" class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border align-bottom">
                    {{ bloco.key === 'categoria' ? 'Categoria' : 'Plataforma' }}
                  </th>
                  <th
                    v-for="(m, mi) in bloco.tabela.meses"
                    :key="m"
                    :colspan="bloco.rich ? 5 : 2"
                    class="text-center px-2 py-1 font-semibold text-[11px] border capitalize"
                    :class="[mesBand(mi).head, mesBand(mi).sep]"
                  >
                    {{ mesLabel(m) }}
                  </th>
                </tr>
                <tr>
                  <template v-for="(m, mi) in bloco.tabela.meses" :key="`h-${bloco.key}-${m}`">
                    <template v-if="bloco.rich">
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="[mesBand(mi).head, mesBand(mi).sep]">
                        <span class="inline-flex items-center gap-1 cursor-help" title="Faturamento do mês (status: Em andamento, Entregue, Perdimento, Resolvido, Enviado Fake).">
                          Fat. <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                        <span class="inline-flex items-center gap-1 cursor-help" title="Rentabilidade (lucro) = faturamento − custo.">
                          Rent. <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                        <span class="inline-flex items-center gap-1 cursor-help" title="% Rentabilidade = (Lucro ÷ Faturamento) × 100.">
                          Rent.% <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                        <span class="inline-flex items-center gap-1 cursor-help whitespace-nowrap" :title="DICA_PCT_VENDIDO">
                          % vendido <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                        <span class="inline-flex items-center gap-1 cursor-help whitespace-nowrap" :title="DICA_MESES_VENDER">
                          Meses p/ vender <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                    </template>
                    <template v-else>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="[mesBand(mi).head, mesBand(mi).sep]">
                        <span class="inline-flex items-center gap-1 cursor-help" title="Lucro do mês = faturamento − custo (status: Em andamento, Entregue, Perdimento, Resolvido, Enviado Fake).">
                          Valor <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                      <th class="text-right px-2 py-1 font-medium text-[10px] text-muted-foreground border" :class="mesBand(mi).head">
                        <span class="inline-flex items-center gap-1 cursor-help" title="Margem = (Lucro ÷ Faturamento) × 100.">
                          % <Info class="h-3 w-3 text-muted-foreground/60 shrink-0" />
                        </span>
                      </th>
                    </template>
                  </template>
                </tr>
              </thead>
              <tbody>
                <tr v-if="!bloco.tabela.rows.length">
                  <td :colspan="bloco.tabela.meses.length * (bloco.rich ? 5 : 2) + 1" class="text-center py-6 text-muted-foreground">
                    Sem dados no período.
                  </td>
                </tr>
                <tr
                  v-for="row in bloco.tabela.rows"
                  :key="row.grp"
                  class="border-t hover:brightness-95 dark:hover:brightness-110"
                >
                  <td class="px-2 py-1 border font-medium">{{ bloco.label(row.grp) }}</td>
                  <template v-for="(m, i) in bloco.tabela.meses" :key="`${bloco.key}-${row.grp}-${m}`">
                    <template v-if="bloco.rich">
                      <td class="px-2 py-1 text-right tabular-nums border" :class="[mesBand(i).cell, mesBand(i).sep]">{{ fmtBRL(row.faturamento[i]) }}</td>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtBRL(row.valor[i]) }}</td>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtPct(row.pct[i]) }}</td>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtPct(row.pctVendido[i]) }}</td>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtMeses(row.mesesVender[i]) }}</td>
                    </template>
                    <template v-else>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="[mesBand(i).cell, mesBand(i).sep]">{{ fmtBRL(row.valor[i]) }}</td>
                      <td class="px-2 py-1 text-right tabular-nums border" :class="mesBand(i).cell">{{ fmtPct(row.pct[i]) }}</td>
                    </template>
                  </template>
                </tr>
              </tbody>
              <tfoot v-if="bloco.tabela.rows.length" class="bg-muted/40 font-semibold">
                <tr>
                  <td class="px-2 py-1.5 border">Total</td>
                  <template v-for="(m, i) in bloco.tabela.meses" :key="`tot-${bloco.key}-${m}`">
                    <template v-if="bloco.rich">
                      <td class="px-2 py-1.5 text-right tabular-nums border" :class="mesBand(i).sep">{{ fmtBRL(bloco.tabela.totalFaturamento[i]) }}</td>
                      <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtBRL(bloco.tabela.totalValor[i]) }}</td>
                      <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtPct(bloco.tabela.totalPct[i]) }}</td>
                      <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtPct(bloco.tabela.totalPctVendido[i]) }}</td>
                      <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtMeses(bloco.tabela.totalMesesVender[i]) }}</td>
                    </template>
                    <template v-else>
                      <td class="px-2 py-1.5 text-right tabular-nums border" :class="mesBand(i).sep">{{ fmtBRL(bloco.tabela.totalValor[i]) }}</td>
                      <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtPct(bloco.tabela.totalPct[i]) }}</td>
                    </template>
                  </template>
                </tr>
              </tfoot>
            </table>
          </div>
        </section>
      </template>
    </template>

    <!-- ─────────────────────────────────────────  Aba ESTOQUE BLING  ──────────── -->
    <template v-if="tab === 'estoque'">
      <p class="text-xs text-muted-foreground">
        Snapshot diário do estoque por local (PI/SA/SP/RA/CD/CI/US/Eletro/Mala/Outros),
        valor = saldo físico × preço de custo. Roda às 8h BRT.
        <template v-if="estoque">
          · data {{ diaLabel(estoque.data) }} · gravado {{ estoqueUpdatedEm }}.
        </template>
      </p>

      <div v-if="errorEstoque === 'estoque_bling_sem_snapshot'" class="text-sm text-muted-foreground">
        Nenhum snapshot ainda — aguarde a primeira execução do cron diário (≈08h BRT).
      </div>
      <div v-else-if="errorEstoque" class="text-sm text-destructive">{{ errorEstoque }}</div>
      <div v-if="loadingEstoque && !estoque" class="text-sm text-muted-foreground">
        <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
      </div>

      <template v-if="estoque">
        <div class="overflow-auto rounded border max-h-[75vh] focus:outline-none" tabindex="0">
          <table class="w-full text-xs border-collapse">
            <thead class="bg-background sticky top-0 z-20">
              <tr>
                <th class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Local</th>
                <th class="text-right px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Quantidade</th>
                <th class="text-right px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Valor</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!estoque.locais.length">
                <td colspan="3" class="text-center py-6 text-muted-foreground">Sem itens em estoque.</td>
              </tr>
              <tr
                v-for="r in estoque.locais"
                :key="r.local"
                class="hover:brightness-95 dark:hover:brightness-110"
              >
                <td class="px-2 py-1 font-medium border">{{ r.local }}</td>
                <td class="px-2 py-1 text-right tabular-nums border">{{ fmtInt(r.qtd) }}</td>
                <td class="px-2 py-1 text-right tabular-nums border">{{ fmtBRL(r.valor) }}</td>
              </tr>
            </tbody>
            <tfoot class="bg-muted/30 font-semibold">
              <tr>
                <td class="px-2 py-1.5 border">TOTAL</td>
                <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtInt(estoque.total_qtd) }}</td>
                <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtBRL(estoque.total_valor) }}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      </template>
    </template>

    <!-- ─────────────────────────────────────────  Aba SALDO MARKETPLACE  ──────── -->
    <template v-if="tab === 'saldo'">
      <p class="text-xs text-muted-foreground">
        Saldo das contas por marketplace. Cada célula mostra
        <span class="text-muted-foreground/70">disponível</span> /
        <span class="font-medium">a receber</span>. Snapshot diário pela rotina AdsPower.
        <template v-if="saldo">
          · data {{ diaLabel(saldo.data) }} · gravado {{ saldoUpdatedEm }}.
        </template>
      </p>

      <div v-if="errorSaldo === 'saldo_marketplace_sem_snapshot'" class="text-sm text-muted-foreground">
        Nenhum snapshot ainda — aguarde a próxima execução da rotina AdsPower (≈08h BRT).
      </div>
      <div v-else-if="errorSaldo" class="text-sm text-destructive">{{ errorSaldo }}</div>
      <div v-if="loadingSaldo && !saldo" class="text-sm text-muted-foreground">
        <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
      </div>

      <template v-if="saldo">
        <div class="overflow-auto rounded border max-h-[75vh] focus:outline-none" tabindex="0">
          <table class="w-full text-xs border-collapse">
            <thead class="bg-background sticky top-0 z-20">
              <tr>
                <th class="text-left px-2 py-1 font-semibold text-[11px] text-muted-foreground border sticky left-0 z-30 bg-background">Conta</th>
                <th
                  v-for="m in saldo.marketplaces"
                  :key="m"
                  class="text-right px-2 py-1 font-semibold text-[11px] text-muted-foreground border"
                >
                  {{ mktTitle(m) }}
                </th>
                <th class="text-right px-2 py-1 font-semibold text-[11px] text-muted-foreground border">Total a receber</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!saldo.lojas.length">
                <td :colspan="saldo.marketplaces.length + 2" class="text-center py-6 text-muted-foreground">
                  Sem contas no snapshot.
                </td>
              </tr>
              <tr
                v-for="l in saldo.lojas"
                :key="l.loja"
                class="hover:brightness-95 dark:hover:brightness-110"
              >
                <td class="px-2 py-1 font-medium border sticky left-0 z-10 bg-background">{{ l.loja }}</td>
                <td
                  v-for="m in saldo.marketplaces"
                  :key="m"
                  class="px-2 py-1 text-right tabular-nums border"
                >
                  <template v-if="l.saldos[m]?.nota">
                    <span
                      class="inline-block rounded px-1.5 py-0.5 text-[11px] font-medium text-amber-600 bg-amber-500/10"
                      :title="l.saldos[m].nota || ''"
                    >{{ l.saldos[m].nota }}</span>
                  </template>
                  <template v-else-if="l.saldos[m]">
                    <div class="text-[11px] text-muted-foreground">{{ fmtBRL(l.saldos[m].disponivel) }}</div>
                    <div class="font-medium">{{ fmtBRL(l.saldos[m].a_receber) }}</div>
                  </template>
                  <span v-else class="text-muted-foreground">—</span>
                </td>
                <td class="px-2 py-1 text-right tabular-nums font-medium border">{{ fmtBRL(l.total_a_receber) }}</td>
              </tr>
            </tbody>
            <tfoot class="bg-muted/30 font-semibold">
              <tr>
                <td class="px-2 py-1.5 border sticky left-0 z-10 bg-muted/30">TOTAL</td>
                <td
                  v-for="m in saldo.marketplaces"
                  :key="m"
                  class="px-2 py-1.5 text-right tabular-nums border"
                >
                  <div class="text-[11px] text-muted-foreground font-normal">{{ fmtBRL(colTotalDisp(m)) }}</div>
                  <div>{{ fmtBRL(colTotalReceber(m)) }}</div>
                </td>
                <td class="px-2 py-1.5 text-right tabular-nums border">{{ fmtBRL(saldo.total_a_receber) }}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        <p class="text-[11px] text-muted-foreground">
          Total disponível (todas as contas): {{ fmtBRL(saldo.total_disponivel) }}.
          O total a receber reconcilia com "A Receber" da aba Resumo.
        </p>
      </template>
    </template>
  </div>
</template>
