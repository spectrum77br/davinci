<script lang="ts">
// Aba "Métricas" do Atendimento. M-729 (Prévia 138, 10/12/2026), pedido do dono: "métricas:
// plataforma, conta, equipe, IA resposta (só o percentual), tempo-resposta, tempo resposta no prazo,
// IA aprovação; filtro por plataforma, conta, data (datas específicas ou 7, 15, 30 dias), layout
// (visualizar e filtrar) e Excel"; "visual semelhante à tabela de vendas".
// Saíram da tela a Análise do dia (o agente continua gerando às 07:40; a rota
// /metricas/analise fica), o Período (24 h/7/15/30), o card "N% das respostas saíram sozinhas" e a
// tabela "Por equipe". Entrou UMA tabela por CONTA com o que o GET /metricas/equipes já devolve em
// `lojas[]` (a conta é de apps/api/app/services/atendimento/metricas_equipe.py):
//   Plataforma | Conta | Equipe | IA resposta (o que a IA respondeu sozinha: só o %, verde a
//   partir da meta de 60%, vermelho abaixo) | Tempo de resposta (o tempo médio, "3 h 57 min") |
//   Resposta no prazo (%) | IA aprovação (%; "—" sem decisão).
// A última linha, em negrito: "Todas as contas (N)", a soma das N contas que estão na tela (com a
// busca e os filtros de agora) — as contas por trás de cada % (respostas, decisões, esperas)
// vêm de cada linha, então a soma é a conta certa, não a média das %.
// Ordem: Plataforma e depois Conta. Barra: Buscar conta… | Plataforma | Conta | Data (7, 15 ou 30
// dias — padrão 30 — ou "Datas específicas" De/Até com Aplicar; a API aceita `de`/`ate`) | Layout
// (a caixinha de cada coluna e o "Filtrar" em TODAS, o padrão da M-721) | Excel (o que está na
// tela: as linhas filtradas e as colunas visíveis, com a linha do total) | Atualizar e, à direita,
// "N contas".
// 15/12/2026, o Marco: "não contar Carrefour e o que não responde automático pelo agente". A API
// manda só as contas em que o agente responde sozinho (um canal em `auto` com o agente ligado) e
// `contas_fora`, quantas contas com movimento no período ficaram de fora; a barra diz isso ao lado
// do "N contas": "Só as contas em que o agente responde sozinho · 9 fora" (sem o número se for 0).
// QUEM NÃO É ADMIN (as rotas das equipes são só de admin: 403 `admin_only`, a mesma permissão de
// hoje) continua vendo a tabela das contas do GET /metricas — o tempo de resposta, no escopo dele —
// com a Data de 7, 15 ou 30 dias. O admin que levar 403 ali (o papel mudou) cai na mesma tabela.
import { duracao, plataformaInfo } from '~/components/AtendimentoPlataforma.vue'

export type Periodo = { dias: number; de?: string | null; ate?: string | null }
export const PERIODOS = [7, 15, 30]
export const DIAS_PADRAO = 30
// As "Datas específicas": no máximo o mesmo tanto que a API aceita (MAX_DIAS do router).
export const MAX_DIAS = 90
export const ROTAS = {
  lojas: (dias: number) => `/api/atendimento/metricas?dias=${dias}`,
  contas: (p: Periodo) => (p.de && p.ate
    ? `/api/atendimento/metricas/equipes?de=${p.de}&ate=${p.ate}`
    : `/api/atendimento/metricas/equipes?dias=${p.dias}`),
}
// A meta do que a IA responde sozinha (13/11/2026, o dono: "o foco é chegar em 60% pelo menos auto").
export const META_SOZINHO = 0.6

export type Numeros = {
  decisoes: number
  acertos: number
  aprovacao?: number | null
  ia_enviou: number
  equipe_enviou: number
  respostas?: number
  pct_sozinho?: number | null
  respondidas?: number
  tempo_medio_min?: number | null
  pct_no_prazo?: number | null
  // M-729: as contas por trás do tempo médio e do no prazo (a soma da linha "Todas as contas").
  tempo_soma_min?: number
  no_prazo?: number
  vencidas?: number
}
export type LinhaConta = Numeros & { integration_id: string; loja: string; plataforma: string | null; equipe: string | null }
// `contas_fora` (15/12/2026): as contas com movimento no período que a API tirou — nelas o agente
// não responde sozinho.
export type MetricasContas = { dias: number; lojas: LinhaConta[]; total: Numeros; de?: string; ate?: string; contas_fora?: number | null }
export type LojaMetrica = {
  integration_id?: string | null
  conta: string | null
  plataforma: string
  recebidas: number
  respondidas: number
  mediana_primeira_resposta_min: number | null
  p90_primeira_resposta_min: number | null
  pct_no_prazo: number | null
}
export type MetricasLojas = { dias: number; lojas: LojaMetrica[] }

// As colunas, na ordem de fábrica (a do "Ordem original" do Layout).
export const COLUNAS = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'equipe', rotulo: 'Equipe' },
  { chave: 'ia_resposta', rotulo: 'IA resposta' },
  { chave: 'tempo', rotulo: 'Tempo de resposta' },
  { chave: 'no_prazo', rotulo: 'Resposta no prazo' },
  { chave: 'ia_aprovacao', rotulo: 'IA aprovação' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave']
export const COLUNAS_DE_TEXTO: ChaveColuna[] = ['plataforma', 'conta', 'equipe']
export const VAZIO = '—'

// O que a IA respondeu sozinha (0–1): o do backend; sem ele, a conta; sem resposta, null.
export function sozinho(n: Pick<Numeros, 'pct_sozinho' | 'ia_enviou' | 'respostas'> | null | undefined): number | null {
  if (!n) return null
  if (n.pct_sozinho !== undefined && n.pct_sozinho !== null) return n.pct_sozinho
  return n.respostas ? Math.min(1, (n.ia_enviou || 0) / n.respostas) : null
}
// Para BAIXO: 59,6% aparece "59%" — nunca a meta sem ter batido.
export function pct(a: number | null | undefined): string {
  return a === null || a === undefined || Number.isNaN(Number(a)) ? VAZIO : `${Math.floor(Number(a) * 100 + 1e-6)}%`
}
// Verde a partir da meta (60%), vermelho abaixo; sem número, sem cor.
export function corSozinho(a: number | null): string {
  if (a === null) return ''
  return a >= META_SOZINHO ? 'text-emerald-700 dark:text-emerald-300' : 'text-red-600 dark:text-red-400'
}
// A aprovação (0–1) pelas contagens; sem decisão, null ("—").
export function aprovacao(n: Pick<Numeros, 'decisoes' | 'acertos'> | null | undefined): number | null {
  if (!n || !n.decisoes) return null
  return (n.acertos || 0) / n.decisoes
}
// "no prazo" (0–100) como aparece: o inteiro, para BAIXO (89,6% é "89%").
export function pctPrazo(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return VAZIO
  return `${Math.floor(Number(v) + 1e-6)}%`
}
export function tempoTexto(min: number | null | undefined): string {
  return min === null || min === undefined || Number.isNaN(Number(min)) ? VAZIO : duracao(Number(min))
}
export function nomePlataforma(codigo: string | null | undefined): string {
  return codigo ? plataformaInfo(codigo).nome : ''
}

// O texto de cada célula: a tela, a busca, o "Filtrar" e o Excel ('' = "—" na tela).
export function textoDaCelula(l: LinhaConta | Numeros, c: ChaveColuna): string {
  const linha = l as Partial<LinhaConta>
  switch (c) {
    case 'plataforma': return nomePlataforma(linha.plataforma)
    case 'conta': return linha.loja && linha.loja !== VAZIO ? linha.loja : ''
    case 'equipe': return linha.equipe || ''
    case 'ia_resposta': { const t = pct(sozinho(l)); return t === VAZIO ? '' : t }
    case 'tempo': { const t = tempoTexto(l.tempo_medio_min); return t === VAZIO ? '' : t }
    case 'no_prazo': { const t = pctPrazo(l.pct_no_prazo); return t === VAZIO ? '' : t }
    case 'ia_aprovacao': { const t = pct(aprovacao(l)); return t === VAZIO ? '' : t }
  }
}

const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
// Plataforma (pelo nome que aparece) e depois Conta.
export function ordenarContas(lojas: readonly LinhaConta[]): LinhaConta[] {
  return [...lojas].sort((a, b) =>
    AZ.compare(nomePlataforma(a.plataforma), nomePlataforma(b.plataforma))
    || AZ.compare(a.loja || '', b.loja || '')
    || AZ.compare(a.integration_id, b.integration_id))
}

// A linha "Todas as contas (N)": a soma das contas (nunca a média das %). O tempo médio é a soma
// dos minutos sobre as esperas respondidas; o no prazo, as no prazo sobre as respondidas e as
// vencidas, para BAIXO com 1 casa (a mesma conta do backend, `Numeros.para_json`).
export function somarContas(lojas: readonly Numeros[]): Numeros {
  const t = { decisoes: 0, acertos: 0, ia_enviou: 0, equipe_enviou: 0, respostas: 0, respondidas: 0, tempo_soma_min: 0, no_prazo: 0, vencidas: 0 }
  for (const l of lojas) {
    const respondidas = l.respondidas || 0
    t.decisoes += l.decisoes || 0
    t.acertos += l.acertos || 0
    t.ia_enviou += l.ia_enviou || 0
    t.equipe_enviou += l.equipe_enviou || 0
    t.respostas += l.respostas || 0
    t.respondidas += respondidas
    // A API de antes (sem a soma): o médio vezes as respondidas.
    t.tempo_soma_min += l.tempo_soma_min ?? (l.tempo_medio_min ?? 0) * respondidas
    t.no_prazo += l.no_prazo || 0
    t.vencidas += l.vencidas || 0
  }
  const decididas = t.respondidas + t.vencidas
  return {
    ...t,
    pct_sozinho: t.respostas ? Math.min(1, t.ia_enviou / t.respostas) : null,
    aprovacao: t.decisoes ? t.acertos / t.decisoes : null,
    tempo_medio_min: t.respondidas ? Math.round((t.tempo_soma_min / t.respondidas) * 10) / 10 : null,
    pct_no_prazo: decididas ? Math.floor((1000 * t.no_prazo) / decididas) / 10 : null,
  }
}
export function rotuloTotal(n: number): string {
  return `Todas as contas (${n})`
}
export function contasTexto(n: number): string {
  return `${n} conta${n === 1 ? '' : 's'}`
}
// O aviso ao lado do "N contas" (15/12/2026, o Marco: "não contar Carrefour e o que não responde
// automático pelo agente"): o que a tela conta e quantas contas ficaram de fora (sem o número
// quando é 0 ou a API não mandou).
export const SO_AGENTE = 'Só as contas em que o agente responde sozinho'
export const SO_AGENTE_DICA = 'A conta com movimento no período em que o agente não responde sozinho fica fora das linhas e do total.'
export function soAgenteTexto(fora: number | null | undefined): string {
  const n = Math.floor(Number(fora))
  return n > 0 ? `${SO_AGENTE} · ${n} fora` : SO_AGENTE
}

// "AAAA-MM-DD" de verdade (o input date manda assim).
export function dataValida(v: string | null | undefined): boolean {
  if (!v || !/^\d{4}-\d{2}-\d{2}$/.test(v)) return false
  const d = new Date(`${v}T12:00:00Z`)
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v
}
// O que falta para o Aplicar das datas (null = pode aplicar).
export function problemaDasDatas(de: string | null | undefined, ate: string | null | undefined): string | null {
  if (!dataValida(de) || !dataValida(ate)) return 'Escolha as datas De e Até.'
  const dias = Math.round((Date.parse(`${ate}T12:00:00Z`) - Date.parse(`${de}T12:00:00Z`)) / 86_400_000) + 1
  if (dias < 1) return 'A data Até vem antes da De.'
  if (dias > MAX_DIAS) return `Escolha no máximo ${MAX_DIAS} dias entre De e Até.`
  return null
}
// "01/12 a 09/12" (o período das datas no nome do Excel e no título).
export function periodoTexto(p: Periodo): string {
  if (p.de && p.ate) {
    const br = (v: string) => `${v.slice(8, 10)}/${v.slice(5, 7)}/${v.slice(0, 4)}`
    return `${br(p.de)} a ${br(p.ate)}`
  }
  return `${p.dias} dias`
}
</script>

<script setup lang="ts">
import { Download, Loader2, RefreshCw, Search } from 'lucide-vue-next'
import { erroDaApi, statusDoErro } from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const { api } = useApi()
const ehAdmin = useIsAdmin()
// O admin que levou 403 nas rotas das equipes (o papel mudou): a tela de quem não é admin.
const semAcesso = ref(false)
const visaoAdmin = computed(() => ehAdmin.value && !semAcesso.value)

// ── o período ────────────────────────────────────────────────────────────────
// A escolha da barra: 7, 15, 30 ou 'datas'. O período APLICADO (o que está na tela) só muda com
// os dias ou com o Aplicar das datas.
const escolhaData = ref<string>(String(DIAS_PADRAO))
const periodo = ref<Periodo>({ dias: DIAS_PADRAO })
const de = ref('')
const ate = ref('')
const problemaData = ref<string | null>(null)
function mudarData() {
  problemaData.value = null
  if (escolhaData.value === 'datas') return // espera o Aplicar
  periodo.value = { dias: Number(escolhaData.value) || DIAS_PADRAO }
}
function aplicarDatas() {
  problemaData.value = problemaDasDatas(de.value, ate.value)
  if (problemaData.value) return
  periodo.value = { dias: periodo.value.dias, de: de.value, ate: ate.value }
}

// ── o que vem do servidor ────────────────────────────────────────────────────
const contas = ref<MetricasContas | null>(null)
const lojas = ref<MetricasLojas | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)

let geracao = 0
async function carregar() {
  const g = ++geracao
  carregando.value = true
  erro.value = null
  try {
    if (visaoAdmin.value) {
      try {
        const r = await api<MetricasContas>(ROTAS.contas(periodo.value))
        if (g !== geracao) return
        contas.value = r
        return
      } catch (e: any) {
        // O 403 das rotas de admin não é erro: vira a tela de quem não é admin.
        if (statusDoErro(e) !== 403) throw e
        semAcesso.value = true
      }
    }
    // Quem não é admin (ou o admin que levou 403): a tabela das contas de sempre, pelos dias.
    const l = await api<MetricasLojas>(ROTAS.lojas(periodo.value.de ? DIAS_PADRAO : periodo.value.dias))
    if (g !== geracao) return
    lojas.value = l
  } catch (e: any) {
    if (g !== geracao) return
    erro.value = erroDaApi(e, 'Não consegui carregar as métricas').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}
onMounted(carregar)
watch(periodo, () => void carregar(), { deep: true })

// ── colunas (Layout) ─────────────────────────────────────────────────────────
// As escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_OCULTAS = 'atendimento.metricas.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'atendimento.metricas.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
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
})

// ── busca e filtros ──────────────────────────────────────────────────────────
const busca = ref('')
const plataforma = ref('')
const conta = ref('')
const todas = computed(() => ordenarContas(contas.value?.lojas || []))
const plataformasDaTabela = computed(() => [...new Set(todas.value.map((l) => l.plataforma || ''))]
  .filter(Boolean)
  .map((p) => ({ value: p, nome: nomePlataforma(p) }))
  .sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR')))
// As contas do menu Conta: as da plataforma escolhida (ou todas).
const contasDoMenu = computed(() => todas.value
  .filter((l) => !plataforma.value || l.plataforma === plataforma.value)
  .map((l) => ({ value: l.integration_id, nome: plataforma.value ? l.loja : `${l.loja} · ${nomePlataforma(l.plataforma)}` })))
watch(plataforma, () => {
  if (conta.value && !contasDoMenu.value.some((c) => c.value === conta.value)) conta.value = ''
})
// O "Filtrar" do Layout em todas as colunas: guarda as DESMARCADAS (tudo marcado = sem filtro).
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(todas.value.map((l) => textoDaCelula(l, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
function passaFiltros(l: LinhaConta): boolean {
  return COLUNAS.every((c) => passaCaixas(chaveNome(textoDaCelula(l, c.chave)), filtros[c.chave], opcoes.value[c.chave] ?? []))
}
const naTela = computed(() => todas.value.filter((l) =>
  (!plataforma.value || l.plataforma === plataforma.value)
  && (!conta.value || l.integration_id === conta.value)
  && passaBusca([l.loja, nomePlataforma(l.plataforma), l.equipe], busca.value)
  && passaFiltros(l)))
const total = computed(() => somarContas(naTela.value))

// ── Excel ────────────────────────────────────────────────────────────────────
// O que está na tela: as linhas filtradas, as colunas visíveis (na ordem do Layout) e o total.
function baixarExcel() {
  const colunas = colunasVisiveis.value
  if (!colunas.length || !naTela.value.length) return
  const linhas: string[][] = [
    colunas.map((c) => c.rotulo),
    ...naTela.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave) || VAZIO)),
  ]
  const primeiraDeTexto = colunas.find((c) => COLUNAS_DE_TEXTO.includes(c.chave))?.chave
  linhas.push(colunas.map((c) => (COLUNAS_DE_TEXTO.includes(c.chave)
    ? (c.chave === primeiraDeTexto ? rotuloTotal(naTela.value.length) : '')
    : textoDaCelula(total.value, c.chave) || VAZIO)))
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `atendimento-metricas-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

function atualizar() {
  void carregar()
}

// A linha do total: o rótulo na primeira coluna de texto visível.
const primeiraColunaDeTexto = computed(() => colunasVisiveis.value.find((c) => COLUNAS_DE_TEXTO.includes(c.chave))?.chave)

// Quem não é admin: a tabela de sempre, a pior no prazo primeiro.
const lojasTempo = computed(() =>
  (lojas.value?.lojas || []).slice().sort((a, b) => (a.pct_no_prazo ?? 101) - (b.pct_no_prazo ?? 101) || b.recebidas - a.recebidas),
)
</script>

<template>
  <div class="space-y-3">
    <!-- A barra, no padrão da Vendas: 28px (h-7), da esquerda; à direita, "N contas". -->
    <div class="flex flex-wrap items-center gap-2" data-barra-metricas>
      <template v-if="visaoAdmin">
        <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="Buscar conta…"
            aria-label="Buscar conta"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
          />
        </div>
        <select v-model="plataforma" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Plataforma" data-filtro="plataforma">
          <option value="">Plataforma</option>
          <option v-for="p in plataformasDaTabela" :key="p.value" :value="p.value">{{ p.nome }}</option>
        </select>
        <select v-model="conta" class="h-7 max-w-[220px] rounded border border-input bg-background px-2 text-sm" aria-label="Conta" data-filtro="conta">
          <option value="">Conta</option>
          <option v-for="c in contasDoMenu" :key="c.value" :value="c.value">{{ c.nome }}</option>
        </select>
      </template>
      <select v-model="escolhaData" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Data" data-filtro="data" @change="mudarData">
        <option v-for="d in PERIODOS" :key="d" :value="String(d)">{{ d }} dias</option>
        <option v-if="visaoAdmin" value="datas">Datas específicas</option>
      </select>
      <template v-if="visaoAdmin && escolhaData === 'datas'">
        <label class="flex items-center gap-1 text-sm">De
          <input v-model="de" type="date" class="h-7 rounded border border-input bg-background px-1.5 text-sm" data-campo="de" />
        </label>
        <label class="flex items-center gap-1 text-sm">Até
          <input v-model="ate" type="date" class="h-7 rounded border border-input bg-background px-1.5 text-sm" data-campo="ate" />
        </label>
        <button type="button" class="btn btn-sm h-7 py-0" data-acao="aplicar-datas" @click="aplicarDatas">Aplicar</button>
      </template>
      <template v-if="visaoAdmin">
        <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length || !colunasVisiveis.length" title="Baixar o que está na tela (linhas filtradas e colunas visíveis)" data-acao="excel" @click="baixarExcel">
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
      </template>
      <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <!-- À direita: o que a tela conta (só as contas do agente no automático) e o "N contas". -->
      <span v-if="visaoAdmin" class="ml-auto flex flex-wrap items-center justify-end gap-x-3 text-muted-foreground">
        <span class="text-xs" :title="SO_AGENTE_DICA" data-so-agente>{{ soAgenteTexto(contas?.contas_fora) }}</span>
        <span class="text-sm tabular-nums" data-contador>{{ contasTexto(naTela.length) }}</span>
      </span>
    </div>
    <p v-if="problemaData" class="text-xs text-red-600 dark:text-red-400" role="alert" data-erro-datas>{{ problemaData }}</p>

    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400" role="alert">
      {{ erro }} <button type="button" class="ml-2 text-xs underline" @click="atualizar">tentar de novo</button>
    </div>

    <!-- ADMIN: a tabela por conta (.tabela-padrao, a mesma da Vendas) -->
    <div v-if="visaoAdmin" class="overflow-x-auto rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-260px))] lg:overflow-auto" data-tabela-contas>
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'conta' ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="Math.max(1, colunasVisiveis.length)" class="py-6 text-center text-muted-foreground">
              <template v-if="carregando && !contas"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else-if="contas && !contas.lojas.length">Nenhuma conta com movimento no período.</template>
              <template v-else>Nenhuma linha</template>
            </td>
          </tr>
          <tr v-for="l in naTela" :key="l.integration_id" :data-conta="l.integration_id">
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0 tabular-nums"
              :class="[c.chave === 'conta' ? 'text-left' : 'text-center', c.chave === 'ia_resposta' ? corSozinho(sozinho(l)) : '']"
              :data-celula="c.chave"
              :title="c.chave === 'ia_aprovacao' && l.decisoes ? `${l.acertos} de ${l.decisoes} decisões` : c.chave === 'ia_resposta' && l.respostas ? `${l.ia_enviou} de ${l.respostas} respostas` : undefined"
            >{{ textoDaCelula(l, c.chave) || VAZIO }}</td>
          </tr>
          <!-- Todas as contas (N): a soma das que estão na tela, em negrito -->
          <tr v-if="naTela.length" class="font-semibold" :title="rotuloTotal(naTela.length)" data-total>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0 tabular-nums"
              :class="[c.chave === 'conta' ? 'text-left' : 'text-center', c.chave === 'ia_resposta' ? corSozinho(sozinho(total)) : '']"
              :data-celula="c.chave"
            >
              <template v-if="COLUNAS_DE_TEXTO.includes(c.chave)">{{ c.chave === primeiraColunaDeTexto ? rotuloTotal(naTela.length) : '' }}</template>
              <template v-else>{{ textoDaCelula(total, c.chave) || VAZIO }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- quem não é admin: a tabela das contas de sempre (o tempo de resposta, no escopo dele) -->
    <section v-else-if="lojas" class="space-y-2" data-lojas-tempo>
      <div class="overflow-x-auto rounded border-[0.75px]">
        <table class="tabela-padrao w-full min-w-[720px] border-collapse">
          <thead>
            <tr>
              <th class="h-[34px] px-2 py-[5px] text-left">Conta</th>
              <th class="h-[34px] px-2 py-[5px] text-center" title="vezes em que o comprador falou e ficou esperando resposta (não é número de conversas: uma conversa com 3 idas e vindas conta 3)">Esperas</th>
              <th class="h-[34px] px-2 py-[5px] text-center" title="dessas vezes, quantas a loja já respondeu">Respondidas</th>
              <th class="h-[34px] px-2 py-[5px] text-center" title="metade das esperas foi respondida em até este tempo">Tempo típico</th>
              <th class="h-[34px] px-2 py-[5px] text-center" title="9 em cada 10 esperas foram respondidas em até este tempo">9 em 10 até</th>
              <th class="h-[34px] px-2 py-[5px] text-center" title="respondidas dentro do prazo da conta, sobre as respondidas e as que venceram sem resposta (Amazon cobra 90% em 24 h)">No prazo</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!lojasTempo.length">
              <td colspan="6" class="py-6 text-center text-muted-foreground">Sem conversas no período.</td>
            </tr>
            <tr v-for="(l, i) in lojasTempo" :key="`${l.plataforma}-${l.conta}-${i}`">
              <td class="h-[34px] px-2 py-0 text-left">
                <div class="flex items-center gap-1.5">
                  <AtendimentoPlataforma :codigo="l.plataforma" />
                  <span>{{ l.conta || VAZIO }}</span>
                </div>
              </td>
              <td class="h-[34px] px-2 py-0 text-center tabular-nums">{{ l.recebidas }}</td>
              <td class="h-[34px] px-2 py-0 text-center tabular-nums">{{ l.respondidas }}</td>
              <td class="h-[34px] px-2 py-0 text-center tabular-nums">{{ tempoTexto(l.mediana_primeira_resposta_min) }}</td>
              <td class="h-[34px] px-2 py-0 text-center tabular-nums">{{ tempoTexto(l.p90_primeira_resposta_min) }}</td>
              <td class="h-[34px] px-2 py-0 text-center tabular-nums">{{ pctPrazo(l.pct_no_prazo) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <div v-else-if="carregando" class="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 class="size-4 animate-spin" /> carregando…</div>
  </div>
</template>
