<script lang="ts">
// Aba "Mensagens" do Atendimento (M-1060, Prévia 186, aprovado pelo dono em 17/12/2026: "Sim, pode
// pedir"). Uma lista só com as mensagens automáticas de EVENTO: as 5 da Amazon (e-mail ao comprador,
// os textos da Logística) e as do chat da Shopee e da TikTok (convite, dúvida, pedido recebido,
// entregue, pós-conclusão, não pago, avaliação). Os dados vêm do GET /api/atendimento/mensagens
// (M-1059, só administrador; a aba também é só dele).
// Barra: Buscar mensagem… (mensagem, situação e texto) | Contas | Plataforma | Layout | Excel e, à
// direita, "N mensagens" (as à vista).
//  - Plataforma: Amazon / Shopee / TikTok.
//  - Contas: as lojas do chat ("Mini · TikTok", A–Z). Com filtro, aparecem as linhas em que uma conta
//    marcada está em enviar e as da Amazon (valem para todas as contas).
//  - Layout e Excel como a aba Métricas (LayoutColunasMenu + useOrdemColunas): ordem, colunas
//    escondidas e filtros guardados neste navegador (atendimento.mensagens.*). O Excel leva as linhas
//    e as colunas à vista, na ordem do Layout.
// Tabela (.tabela-padrao): Plataforma | Situação | Mensagem | Canal | Contas ligadas | Texto | Enviadas
// 7 dias; por Plataforma e depois Mensagem (A–Z). Clicar na linha marca a linha.
// Nada muda na Logística, nos robôs nem na Caixa.

export type LojaDaMensagem = {
  integration_id: string
  loja: string
  modo: 'desligado' | 'simular' | 'enviar'
  partes: { tipo: string; texto?: string | null; figurinha?: string | null; pacote?: string | null }[]
  pode_enviar: boolean
  por_que_nao_enviar: string[]
  pode_trocar: boolean
}
export type DetalheAmazon = {
  evento: string
  assunto: string
  corpo: string
  ativo: boolean
  enviadas_total: number
  campos: Record<string, string>
}
export type DetalheChat = {
  automacao: string
  campos: Record<string, string>
  so_simulacao: string | null
  travada: boolean
  duoke_nao_manda: boolean
  textos_iguais: boolean
  lojas: LojaDaMensagem[]
}
export type LinhaMensagem = {
  chave: string
  plataforma: 'Amazon' | 'Shopee' | 'TikTok'
  mensagem: string
  situacao: string
  canal: 'E-mail' | 'Chat'
  contas_ligadas: string
  texto: string
  enviadas_7d: number
  detalhe: DetalheAmazon | DetalheChat
}
export type ListaMensagens = { envio_amazon_ligado: boolean; chaves?: Record<string, unknown>; linhas: LinhaMensagem[] }

export const ROTAS = {
  lista: () => '/api/atendimento/mensagens',
}
export const PLATAFORMAS = ['Amazon', 'Shopee', 'TikTok'] as const
export const NENHUMA = 'Nenhuma'
export const VAZIO = '—'
export const AVISO_AMAZON_DESLIGADA = 'Envio da Amazon desligado no servidor'

// As colunas, na ordem de fábrica (a do "Ordem original" do Layout).
export const COLUNAS = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'situacao', rotulo: 'Situação' },
  { chave: 'mensagem', rotulo: 'Mensagem' },
  { chave: 'canal', rotulo: 'Canal' },
  { chave: 'contas_ligadas', rotulo: 'Contas ligadas' },
  { chave: 'texto', rotulo: 'Texto' },
  { chave: 'enviadas_7d', rotulo: 'Enviadas 7 dias' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave']
// O que fica guardado neste navegador.
export const GUARDA = {
  ocultas: 'atendimento.mensagens.colunasOcultas',
  ordem: 'atendimento.mensagens.colunasOrdem',
  filtros: 'atendimento.mensagens.filtros',
}

export function ehAmazon(l: Pick<LinhaMensagem, 'plataforma'>): boolean {
  return l.plataforma === 'Amazon'
}
export function lojasDaLinha(l: LinhaMensagem): LojaDaMensagem[] {
  return ehAmazon(l) ? [] : ((l.detalhe as DetalheChat).lojas || [])
}

// O texto de cada célula: a tela, a busca, o "Filtrar" e o Excel.
export function textoDaCelula(l: LinhaMensagem, c: ChaveColuna): string {
  switch (c) {
    case 'plataforma': return l.plataforma
    case 'situacao': return l.situacao || VAZIO
    case 'mensagem': return l.mensagem
    case 'canal': return l.canal
    case 'contas_ligadas': return l.contas_ligadas || NENHUMA
    case 'texto': return l.texto || ''
    case 'enviadas_7d': return String(l.enviadas_7d ?? 0)
  }
}

const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
// Por Plataforma (Amazon, Shopee, TikTok) e depois Mensagem (A–Z).
export function ordenarLinhas(linhas: readonly LinhaMensagem[]): LinhaMensagem[] {
  const ordem = (p: string) => {
    const i = (PLATAFORMAS as readonly string[]).indexOf(p)
    return i < 0 ? PLATAFORMAS.length : i
  }
  return [...linhas].sort((a, b) => ordem(a.plataforma) - ordem(b.plataforma) || AZ.compare(a.mensagem, b.mensagem) || AZ.compare(a.chave, b.chave))
}

// As contas do botão Contas: as lojas do chat ("Mini · TikTok"), uma vez cada, A–Z.
export function opcoesDeContas(linhas: readonly LinhaMensagem[]): { valor: string; rotulo: string }[] {
  const vistas = new Map<string, string>()
  for (const l of linhas) {
    for (const loja of lojasDaLinha(l)) {
      if (!vistas.has(loja.integration_id)) vistas.set(loja.integration_id, `${loja.loja} · ${l.plataforma}`)
    }
  }
  return [...vistas].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => AZ.compare(a.rotulo, b.rotulo))
}
// O filtro Contas: sem conta desmarcada, tudo; com filtro, a Amazon e as linhas em que uma conta
// MARCADA está em enviar.
export function passaContas(l: LinhaMensagem, desmarcadas: readonly string[], todas: readonly string[]): boolean {
  const fora = new Set(desmarcadas)
  if (!todas.some((v) => fora.has(v))) return true
  if (ehAmazon(l)) return true
  return lojasDaLinha(l).some((x) => x.modo === 'enviar' && !fora.has(x.integration_id))
}
export function contadorTexto(n: number): string {
  return `${n} mensage${n === 1 ? 'm' : 'ns'}`
}
// Os filtros guardados: { coluna: desmarcados[] } (o Layout, o Contas e a Plataforma juntos).
export function lerFiltros(texto: string | null | undefined): Record<string, string[]> {
  try {
    const bruto = JSON.parse(texto || '{}')
    if (!bruto || typeof bruto !== 'object' || Array.isArray(bruto)) return {}
    return Object.fromEntries(Object.entries(bruto)
      .filter(([, v]) => Array.isArray(v))
      .map(([k, v]) => [k, (v as unknown[]).map(String)]))
  } catch {
    return {}
  }
}
</script>

<script setup lang="ts">
import { Download, Loader2, Search } from 'lucide-vue-next'
import { erroDaApi } from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const { api } = useApi()

// ── o que vem do servidor ────────────────────────────────────────────────────
const lista = ref<ListaMensagens | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
let geracao = 0
async function carregar() {
  const g = ++geracao
  carregando.value = true
  erro.value = null
  try {
    const r = await api<ListaMensagens>(ROTAS.lista())
    if (g !== geracao) return
    lista.value = r
  } catch (e: any) {
    if (g !== geracao) return
    erro.value = erroDaApi(e, 'Não consegui carregar as mensagens').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}
onMounted(carregar)

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: GUARDA.ordem })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// ── busca e filtros ──────────────────────────────────────────────────────────
// Guardam as DESMARCADAS (tudo marcado = sem filtro; valor novo entra marcado). `_plataforma` e
// `_contas` são os botões da barra; o resto, o "Filtrar" de cada coluna no Layout.
const FILTRO_PLATAFORMA = '_plataforma'
const FILTRO_CONTAS = '_contas'
const busca = ref('')
const filtros = reactive<Record<string, string[]>>({})
const todas = computed(() => ordenarLinhas(lista.value?.linhas || []))
const opPlataforma = computed<OpcaoFiltro[]>(() => PLATAFORMAS.map((p) => ({ valor: p, rotulo: p })))
const opContas = computed<OpcaoFiltro[]>(() => opcoesDeContas(todas.value))
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(todas.value.map((l) => textoDaCelula(l, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
function passaFiltros(l: LinhaMensagem): boolean {
  return COLUNAS.every((c) => passaCaixas(chaveNome(textoDaCelula(l, c.chave)), filtros[c.chave], opcoes.value[c.chave] ?? []))
}
const naTela = computed(() => todas.value.filter((l) =>
  passaCaixas(l.plataforma, filtros[FILTRO_PLATAFORMA], opPlataforma.value)
  && passaContas(l, filtros[FILTRO_CONTAS] || [], opContas.value.map((o) => o.valor))
  && passaBusca([l.mensagem, l.situacao, l.texto], busca.value)
  && passaFiltros(l)))

// Ocultas e filtros neste navegador (a ordem, o useOrdemColunas guarda).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(GUARDA.ocultas) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
    Object.assign(filtros, lerFiltros(localStorage.getItem(GUARDA.filtros)))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(GUARDA.ocultas, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  watch(filtros, (v) => {
    try {
      localStorage.setItem(GUARDA.filtros, JSON.stringify(v))
    } catch { /* vale só nesta visita */ }
  }, { deep: true })
})

// ── a linha marcada ──────────────────────────────────────────────────────────
const selecionada = ref<string | null>(null)
function abrir(l: LinhaMensagem) {
  selecionada.value = l.chave
}

// ── Excel ────────────────────────────────────────────────────────────────────
// O que está na tela: as linhas filtradas e as colunas visíveis, na ordem do Layout.
function baixarExcel() {
  const colunas = colunasVisiveis.value
  if (!colunas.length || !naTela.value.length) return
  const linhas: string[][] = [
    colunas.map((c) => c.rotulo),
    ...naTela.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave) || VAZIO)),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `atendimento-mensagens-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

function classeDaCelula(c: ChaveColuna, l: LinhaMensagem): string {
  if (c === 'enviadas_7d') return 'text-right tabular-nums'
  if (c === 'texto') return 'max-w-[360px] truncate text-left'
  if (c === 'contas_ligadas' && (l.contas_ligadas || NENHUMA) === NENHUMA) return 'text-left text-muted-foreground'
  return 'text-left'
}
</script>

<template>
  <div class="space-y-3" data-aba-mensagens>
    <div v-if="lista && !lista.envio_amazon_ligado" class="rounded border border-amber-300 bg-amber-50 px-3 py-1 text-xs text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200" data-aviso="amazon-desligada">
      {{ AVISO_AMAZON_DESLIGADA }}
    </div>

    <!-- A barra, no padrão da Vendas: 28px (h-7), da esquerda; à direita, "N mensagens". -->
    <div class="flex flex-wrap items-center gap-2" data-barra-mensagens>
      <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
        <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="busca"
          type="text"
          autocomplete="off"
          placeholder="Buscar mensagem…"
          aria-label="Buscar mensagem"
          class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
        />
      </div>
      <AtendimentoCaixaFiltroBotao
        rotulo="Contas"
        acao="mensagens-contas"
        baixo
        dica="Marque as contas: aparecem as mensagens ligadas nelas e as da Amazon (valem para todas as contas)"
        :opcoes="opContas"
        :desmarcados="filtros[FILTRO_CONTAS] || []"
        @update:desmarcados="(v: string[]) => filtrar(FILTRO_CONTAS, v)"
      />
      <AtendimentoCaixaFiltroBotao
        rotulo="Plataforma"
        acao="mensagens-plataforma"
        baixo
        dica="Amazon, Shopee ou TikTok"
        :opcoes="opPlataforma"
        :desmarcados="filtros[FILTRO_PLATAFORMA] || []"
        @update:desmarcados="(v: string[]) => filtrar(FILTRO_PLATAFORMA, v)"
      />
      <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length || !colunasVisiveis.length" title="Baixar o que está na tela (linhas filtradas e colunas visíveis)" data-acao="excel" @click="baixarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <span class="ml-auto text-sm tabular-nums text-muted-foreground" data-contador>{{ contadorTexto(naTela.length) }}</span>
    </div>

    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400" role="alert">
      {{ erro }} <button type="button" class="ml-2 text-xs underline" @click="carregar">tentar de novo</button>
    </div>

    <div class="overflow-x-auto rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-260px))] lg:overflow-auto" data-tabela-mensagens>
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'enviadas_7d' ? 'text-right' : 'text-left'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="Math.max(1, colunasVisiveis.length)" class="py-6 text-center text-muted-foreground">
              <template v-if="carregando && !lista"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else>Nenhuma mensagem</template>
            </td>
          </tr>
          <tr
            v-for="l in naTela"
            :key="l.chave"
            class="cursor-pointer"
            :class="selecionada === l.chave ? 'linha-selecionada bg-primary/10' : 'hover:bg-muted/40'"
            :aria-selected="selecionada === l.chave"
            :data-mensagem="l.chave"
            @click="abrir(l)"
          >
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0"
              :class="classeDaCelula(c.chave, l)"
              :data-celula="c.chave"
              :title="c.chave === 'texto' && l.texto ? l.texto : undefined"
            >{{ textoDaCelula(l, c.chave) || VAZIO }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
