<script setup lang="ts">
// Pós vendas: cada pedido ENVIADO com as duas notas fiscais do envio —
// NF EMBALAGEM (conta Bling da empresa dona da loja) e NF PRODUTO (nota
// cheia da conta avulsa). O backend casa pedido ↔ nota pelo espelho local
// `bling_notas_emitidas` (cron), então a página não consulta o Bling ao
// vivo; só o botão XML busca o arquivo na hora.
//
// 17/11/2026 (Novos procedimentos 7): a tela saiu do menu e virou a aba
// "Notas fiscais" da Logística (pages/logistica.vue, ?tab=notas); a rota
// /notas-fiscais só redireciona. Mesmos filtros, colunas e XML de antes, e:
// - o botão PDF ao lado do XML: a DANFE desenhada do XML guardado no DaVinci
//   (só aparece quando a nota tem o XML guardado, `xml_guardado`);
// - a etiqueta "Pedido cancelado — conferir NF" quando o pedido está em 12
//   (Cancelado) no Bling: o DaVinci não sabe se a NF foi cancelada.
// `embutido` (dentro da Logística) troca o título da página por uma linha
// de descrição: a barra de abas da Logística já diz onde a pessoa está.
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  FileDown,
  FileText,
  Loader2,
  Printer,
  Search,
  X,
} from 'lucide-vue-next'
import { isoDaysAgo, isoToday } from '~/lib/date'

const props = defineProps<{ embutido?: boolean }>()
const embutido = computed(() => !!props.embutido)

type PosVendaNf = {
  nota_id: string
  emitente: string | null
  cnpj: string | null
  numero: string | null
  valor: number | null
  data_emissao: string | null
  via: 'xml' | 'pedido' | 'cpf' | null
  // O XML assinado está guardado no DaVinci: dá para desenhar a DANFE (PDF).
  xml_guardado: boolean
}

type PosVendaRow = {
  pedido_bling: string
  pedido_marketplace: string | null
  data_envio: string | null
  envio_com_hora: boolean
  loja: string | null
  plataforma: string | null
  sku: string | null
  produto: string | null
  valor: number | null
  nf_embalagem: PosVendaNf | null
  nf_produto: PosVendaNf | null
  etiqueta_emissao: string | null
  etiqueta_impressao: string | null
  // Pedido em 12 (Cancelado) no Bling → "Pedido cancelado — conferir NF".
  pedido_cancelado: boolean
}

type PosVendasPage = { items: PosVendaRow[]; total: number }

const { api } = useApi()

// ---- carga (server: range de datas do ENVIO; máx. 62 dias) ----
// O link do Vigia de Nota Cheia (Ouvidoria) abre já no dia e no filtro:
// ?de=AAAA-MM-DD&ate=AAAA-MM-DD&nf=sem_produto.
const route = useRoute()
const queryData = (v: unknown) => (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : null)
const dateFrom = ref(queryData(route.query.de) ?? isoDaysAgo(7))
const dateTo = ref(queryData(route.query.ate) ?? isoToday())
const rows = ref<PosVendaRow[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

function apiError(e: any) {
  const detail = e?.data?.detail
  if (detail && typeof detail === 'object')
    return detail.message || detail.code || e?.message || 'erro'
  return detail || e?.message || 'erro'
}

async function carregar() {
  if (!dateFrom.value || !dateTo.value) return
  loading.value = true
  error.value = null
  try {
    const params = new URLSearchParams()
    params.set('date_from', dateFrom.value)
    params.set('date_to', dateTo.value)
    const res = await api<PosVendasPage>(`/api/notas-fiscais/pos-vendas?${params.toString()}`)
    rows.value = res.items
  } catch (e: any) {
    error.value = apiError(e)
    rows.value = []
  } finally {
    loading.value = false
  }
}

watch([dateFrom, dateTo], carregar)

// ---- filtros client-side (padrão das outras telas) ----
const search = ref('')
const lojaFilter = ref('all')
const NF_FILTROS = ['all', 'sem_embalagem', 'sem_produto', 'sem_nf', 'completas']
const nfFilter = ref(NF_FILTROS.includes(String(route.query.nf)) ? String(route.query.nf) : 'all')

const lojas = computed(() =>
  Array.from(new Set(rows.value.map((r) => r.loja).filter(Boolean) as string[])).sort(),
)

const filteredRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  return rows.value.filter((r) => {
    if (lojaFilter.value !== 'all' && r.loja !== lojaFilter.value) return false
    if (nfFilter.value === 'sem_embalagem' && r.nf_embalagem) return false
    if (nfFilter.value === 'sem_produto' && r.nf_produto) return false
    if (nfFilter.value === 'sem_nf' && (r.nf_embalagem || r.nf_produto)) return false
    if (nfFilter.value === 'completas' && (!r.nf_embalagem || !r.nf_produto)) return false
    if (!q) return true
    const alvo = [
      r.pedido_bling,
      r.pedido_marketplace,
      r.loja,
      r.plataforma,
      r.sku,
      r.produto,
      r.nf_embalagem?.numero,
      r.nf_embalagem?.emitente,
      r.nf_produto?.numero,
      r.nf_produto?.emitente,
    ]
    return alvo.some((v) => (v || '').toLowerCase().includes(q))
  })
})

const filtrosAtivos = computed(
  () => !!search.value.trim() || lojaFilter.value !== 'all' || nfFilter.value !== 'all',
)

function limparFiltros() {
  search.value = ''
  lojaFilter.value = 'all'
  nfFilter.value = 'all'
}

// ---- paginação (client-side; muitas linhas travam o DOM) ----
const PAGE_SIZE = 50
const page = ref(1)
const totalPages = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / PAGE_SIZE)))
const pagedRows = computed(() =>
  filteredRows.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
)
const pageStart = computed(() =>
  filteredRows.value.length ? (page.value - 1) * PAGE_SIZE + 1 : 0,
)
const pageEnd = computed(() => Math.min(page.value * PAGE_SIZE, filteredRows.value.length))
function goToPage(p: number) {
  page.value = Math.min(Math.max(1, p), totalPages.value)
}
watch([search, lojaFilter, nfFilter, dateFrom, dateTo], () => {
  page.value = 1
})
watch(totalPages, (tp) => {
  if (page.value > tp) page.value = tp
})

// ---- download do XML (e, desde 17/11/2026, do PDF) de UMA nota ----
type Arquivo = 'xml' | 'pdf'
// Chave `xml:<id>` / `pdf:<id>`: o spinner é de cada botão.
const baixando = ref<Set<string>>(new Set())
const ARQUIVO_NOME: Record<Arquivo, string> = { xml: 'XML', pdf: 'PDF' }

async function baixar(nf: PosVendaNf, arquivo: Arquivo) {
  const chave = `${arquivo}:${nf.nota_id}`
  if (baixando.value.has(chave)) return
  baixando.value = new Set(baixando.value).add(chave)
  error.value = null
  try {
    const blob = await api<Blob>(
      `/api/notas-fiscais/pos-vendas/nota/${nf.nota_id}/${arquivo}`,
      { responseType: 'blob' as any },
    )
    const href = URL.createObjectURL(blob as any)
    const a = document.createElement('a')
    a.href = href
    a.download = arquivo === 'pdf' ? `DANFE_NF_${nf.numero || nf.nota_id}.pdf` : `NF_${nf.numero || nf.nota_id}.xml`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(href)
  } catch (e: any) {
    // responseType blob → o corpo do erro chega como Blob; ler pra achar o detail.
    let msg = e?.message || `erro ao baixar o ${ARQUIVO_NOME[arquivo]}`
    const data = e?.data
    if (data instanceof Blob) {
      try {
        const detail = JSON.parse(await data.text())?.detail
        msg = detail?.message || detail?.code || msg
      } catch { /* mantém msg */ }
    } else if (data?.detail) {
      msg = data.detail.message || data.detail.code || msg
    }
    error.value = `${ARQUIVO_NOME[arquivo]} da nota ${nf.numero || ''}: ${msg}`
  } finally {
    const next = new Set(baixando.value)
    next.delete(chave)
    baixando.value = next
  }
}

function baixandoArq(nf: PosVendaNf, arquivo: Arquivo): boolean {
  return baixando.value.has(`${arquivo}:${nf.nota_id}`)
}

// A etiqueta só faz sentido com nota na linha: "conferir NF".
function conferirCancelado(r: PosVendaRow): boolean {
  return r.pedido_cancelado && !!(r.nf_embalagem || r.nf_produto)
}

// ---- formatação ----
function fmtEnvio(r: PosVendaRow): string {
  if (!r.data_envio) return '—'
  if (!r.envio_com_hora) {
    // Só a data (YYYY-MM-DD) — formatar na mão evita o pulo de fuso do new Date().
    const [y, m, d] = r.data_envio.slice(0, 10).split('-')
    return `${d}/${m}/${y.slice(2)}`
  }
  const dt = new Date(r.data_envio)
  if (Number.isNaN(dt.getTime())) return r.data_envio
  return dt.toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function brl(v: number | null) {
  if (v == null) return '—'
  return v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}

function fmtCnpj(v: string | null) {
  const d = (v || '').replace(/\D/g, '')
  if (d.length !== 14) return v || '—'
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`
}

// Data+hora das colunas de etiqueta (timestamps ISO vindos do banco).
function fmtDataHora(iso: string | null): string {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return iso
  return dt.toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// Os dois grupos de NF da tabela (colunas idênticas, cor do grupo diferente —
// mesmo esquema visual da tela de Margem: Frete âmbar, Saldo verde).
// `head` pinta o cabeçalho do grupo; `tint` pinta as células do corpo (mais suave).
const LADOS = [
  {
    campo: 'nf_embalagem',
    titulo: 'NF embalagem',
    head: 'bg-amber-50 dark:bg-amber-900/20',
    tint: 'bg-amber-50/40 dark:bg-amber-900/10',
  },
  {
    campo: 'nf_produto',
    titulo: 'NF produto',
    head: 'bg-emerald-50 dark:bg-emerald-900/20',
    tint: 'bg-emerald-50/40 dark:bg-emerald-900/10',
  },
] as const

// Borda grossa que separa os grupos de colunas (igual à Margem).
const SEP = 'border-l-[3px] border-gray-400 dark:border-gray-600'

// Grupo Etiqueta: azul (pra não confundir com o âmbar/verde das NFs).
const ETQ_HEAD = 'bg-sky-50 dark:bg-sky-900/20'
const ETQ_TINT = 'bg-sky-50/40 dark:bg-sky-900/10'

// Linha fina entre colunas do MESMO grupo (a grossa SEP separa grupos).
const SEP_FINA = 'border-l border-gray-300 dark:border-gray-600'

await carregar()
</script>

<template>
  <div class="space-y-4">
    <p v-if="embutido" class="text-xs text-muted-foreground">
      Pedidos enviados com as duas notas fiscais de cada envio: NF embalagem (empresa dona da conta) e NF produto (conta avulsa).
    </p>
    <PageHeader
      v-else
      title="Notas fiscais"
      description="Pedidos enviados com as duas notas fiscais de cada envio: NF embalagem (empresa dona da conta) e NF produto (conta avulsa)."
    />

    <div v-if="error" class="flex items-center gap-2 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-400">
      <AlertCircle class="size-4 shrink-0" />
      {{ error }}
    </div>

    <!-- Busca + filtros -->
    <div class="flex flex-wrap items-center gap-2">
      <div class="relative">
        <Search class="absolute left-2.5 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
        <input
          v-model="search"
          class="h-9 w-72 rounded-md border bg-background pl-8 pr-3 text-sm"
          placeholder="buscar pedido, conta, sku, produto, nota…"
        />
      </div>
      <select v-model="lojaFilter" class="h-9 rounded-md border bg-background px-2 text-sm">
        <option value="all">todas contas</option>
        <option v-for="l in lojas" :key="l" :value="l">{{ l }}</option>
      </select>
      <select v-model="nfFilter" class="h-9 rounded-md border bg-background px-2 text-sm">
        <option value="all">todas NFs</option>
        <option value="completas">com as duas NFs</option>
        <option value="sem_embalagem">sem NF embalagem</option>
        <option value="sem_produto">sem NF produto</option>
        <option value="sem_nf">sem nenhuma NF</option>
      </select>
      <div class="flex items-center gap-1.5 h-9 rounded-md border bg-background px-2" title="Período da data de envio">
        <span class="text-xs text-muted-foreground">de</span>
        <input
          v-model="dateFrom"
          type="date"
          :max="dateTo || undefined"
          title="Data inicial do envio"
          class="bg-transparent text-sm focus:outline-none"
        />
        <span class="text-xs text-muted-foreground">até</span>
        <input
          v-model="dateTo"
          type="date"
          :min="dateFrom || undefined"
          title="Data final do envio"
          class="bg-transparent text-sm focus:outline-none"
        />
      </div>
      <Button v-if="filtrosAtivos" size="sm" variant="ghost" @click="limparFiltros">
        <X class="size-4 mr-1" /> limpar
      </Button>
      <span class="text-xs text-muted-foreground ml-auto">
        {{ filteredRows.length }} de {{ rows.length }}
      </span>
    </div>

    <!-- Tabela (cabeçalho agrupado em 2 níveis, estilo da tela de Margem) -->
    <div class="overflow-auto rounded border max-h-[75vh]">
      <table class="w-full text-xs border-collapse">
        <thead class="bg-background sticky top-0 z-20">
          <!-- Nível 1: grupos -->
          <tr>
            <th class="px-2 py-1 text-left text-[11px] font-semibold border-b" colspan="3">Identificação</th>
            <th :class="['px-2 py-1 text-left text-[11px] font-semibold border-b', SEP]" colspan="4">Anúncio</th>
            <th
              v-for="lado in LADOS"
              :key="lado.campo"
              :class="['px-2 py-1 text-center text-[11px] font-semibold border-b', SEP, lado.head]"
              colspan="4"
            >{{ lado.titulo }}</th>
            <th :class="['px-2 py-1 text-center text-[11px] font-semibold border-b', SEP, ETQ_HEAD]" colspan="3">Etiqueta</th>
          </tr>
          <!-- Nível 2: colunas -->
          <tr class="border-b">
            <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[90px]">Data envio</th>
            <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[80px]', SEP_FINA]">Pedido Bling</th>
            <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[130px]', SEP_FINA]">Pedido Marketplace</th>
            <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[110px]', SEP]">Conta</th>
            <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[90px]', SEP_FINA]">SKU</th>
            <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[200px]', SEP_FINA]">Produto</th>
            <th :class="['px-2 py-1 text-right font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[80px]', SEP_FINA]">Valor</th>
            <template v-for="lado in LADOS" :key="lado.campo">
              <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[170px]', SEP, lado.head]">Nome</th>
              <th :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[130px]', SEP_FINA, lado.head]">CNPJ</th>
              <th :class="['px-2 py-1 text-right font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[85px]', SEP_FINA, lado.head]">Valor</th>
              <th
                :class="['px-2 py-1 text-center font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[60px]', SEP_FINA, lado.head]"
                title="Baixar o XML da nota; o PDF (DANFE) aparece quando o XML está guardado no DaVinci"
              >XML · PDF</th>
            </template>
            <th
              :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[105px]', SEP, ETQ_HEAD]"
              title="Quando a etiqueta ficou pronta e o envio foi liberado pro despacho"
            >Emissão</th>
            <th
              :class="['px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[105px]', SEP_FINA, ETQ_HEAD]"
              title="Quando a etiqueta foi impressa pela primeira vez"
            >Impressão</th>
            <th
              :class="['px-2 py-1 text-center font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[90px]', SEP_FINA, ETQ_HEAD]"
              title="Abre a etiqueta já pronta deste pedido para imprimir"
            >Imprimir</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="18" class="py-10 text-center text-muted-foreground">
              <Loader2 class="size-4 inline animate-spin mr-1.5" />
              carregando envios…
            </td>
          </tr>
          <tr v-else-if="!pagedRows.length">
            <td colspan="18" class="py-10 text-center text-muted-foreground">
              {{ rows.length === 0 ? 'nenhum pedido enviado no período' : 'nenhum pedido com esses filtros' }}
            </td>
          </tr>
          <!-- h-11: TODAS as fileiras com a mesma altura (linhas da grade
               uniformes); o conteúdo que passaria disso é cortado com "…"
               e aparece inteiro no tooltip. -->
          <tr
            v-for="r in pagedRows"
            :key="r.pedido_bling"
            class="h-11 border-t align-top hover:brightness-95 dark:hover:brightness-110"
          >
            <td class="px-2 py-1 whitespace-nowrap tabular-nums">{{ fmtEnvio(r) }}</td>
            <td :class="['px-2 py-1 whitespace-nowrap font-medium', SEP_FINA]">
              {{ r.pedido_bling }}
              <!-- 17/11/2026: o pedido foi cancelado no Bling; a NF pode ter sido
                   cancelada ou não (o XML guardado não traz o cancelamento). -->
              <span
                v-if="conferirCancelado(r)"
                class="mt-0.5 block w-fit rounded bg-red-100 px-1 text-[10px] font-semibold leading-4 text-red-700 dark:bg-red-900/40 dark:text-red-300"
                title="O pedido está Cancelado no Bling. O DaVinci não sabe se a NF também foi cancelada: confira no Bling/SEFAZ."
                data-pedido-cancelado
              >Pedido cancelado — conferir NF</span>
            </td>
            <td :class="['px-2 py-1 whitespace-nowrap font-mono text-[11px]', SEP_FINA]">{{ r.pedido_marketplace || '—' }}</td>
            <td :class="['px-2 py-1 whitespace-nowrap', SEP]">
              {{ r.loja || '—' }}
              <span v-if="r.plataforma" class="text-[10px] text-muted-foreground">· {{ r.plataforma }}</span>
            </td>
            <td :class="['px-2 py-1 font-mono text-[11px] max-w-[160px]', SEP_FINA]">
              <span class="line-clamp-2 break-words" :title="r.sku || undefined">{{ r.sku || '—' }}</span>
            </td>
            <td :class="['px-2 py-1 max-w-[260px]', SEP_FINA]">
              <span class="line-clamp-2" :title="r.produto || undefined">{{ r.produto || '—' }}</span>
            </td>
            <td :class="['px-2 py-1 whitespace-nowrap text-right tabular-nums', SEP_FINA]">{{ brl(r.valor) }}</td>
            <template v-for="lado in LADOS" :key="lado.campo">
              <!-- Nome (emitente) + nº da nota -->
              <td :class="['px-2 py-1', SEP, lado.tint]">
                <template v-if="r[lado.campo]">
                  <div
                    class="font-medium leading-snug line-clamp-1"
                    :title="r[lado.campo]!.emitente || undefined"
                  >{{ r[lado.campo]!.emitente || 'conta sem nome' }}</div>
                  <div class="text-[10px] text-muted-foreground whitespace-nowrap">
                    NF {{ r[lado.campo]!.numero || '—' }}
                    <span
                      v-if="r[lado.campo]!.via === 'cpf'"
                      class="text-amber-600 dark:text-amber-400"
                      title="Nota casada pelo CPF do destinatário + data (o pedido do marketplace não estava na nota)"
                    >· ≈ por CPF</span>
                  </div>
                </template>
                <span v-else class="text-muted-foreground">—</span>
              </td>
              <!-- CNPJ -->
              <td :class="['px-2 py-1 whitespace-nowrap tabular-nums', SEP_FINA, lado.tint]">
                <span v-if="r[lado.campo]">{{ fmtCnpj(r[lado.campo]!.cnpj) }}</span>
                <span v-else class="text-muted-foreground">—</span>
              </td>
              <!-- Valor da nota -->
              <td :class="['px-2 py-1 whitespace-nowrap text-right tabular-nums', SEP_FINA, lado.tint]">
                <span v-if="r[lado.campo]">{{ brl(r[lado.campo]!.valor) }}</span>
                <span v-else class="text-muted-foreground">—</span>
              </td>
              <!-- XML (e PDF da DANFE, quando o XML está guardado no DaVinci) -->
              <td :class="['px-2 py-1 text-center whitespace-nowrap', SEP_FINA, lado.tint]">
                <div v-if="r[lado.campo]" class="inline-flex items-center gap-1">
                  <button
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:text-foreground hover:bg-muted disabled:opacity-50"
                    :disabled="baixandoArq(r[lado.campo]!, 'xml')"
                    title="Baixar o XML da nota"
                    @click="baixar(r[lado.campo]!, 'xml')"
                  >
                    <Loader2 v-if="baixandoArq(r[lado.campo]!, 'xml')" class="size-3 animate-spin" />
                    <FileDown v-else class="size-3" />
                    XML
                  </button>
                  <button
                    v-if="r[lado.campo]!.xml_guardado"
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:text-foreground hover:bg-muted disabled:opacity-50"
                    :disabled="baixandoArq(r[lado.campo]!, 'pdf')"
                    title="Baixar a DANFE (PDF) desenhada do XML guardado no DaVinci"
                    data-botao-pdf
                    @click="baixar(r[lado.campo]!, 'pdf')"
                  >
                    <Loader2 v-if="baixandoArq(r[lado.campo]!, 'pdf')" class="size-3 animate-spin" />
                    <FileText v-else class="size-3" />
                    PDF
                  </button>
                </div>
                <span v-else class="text-muted-foreground">—</span>
              </td>
            </template>
            <!-- Etiqueta: emissão (liberou pro despacho) e 1ª impressão -->
            <td :class="['px-2 py-1 whitespace-nowrap tabular-nums', SEP, ETQ_TINT]">{{ fmtDataHora(r.etiqueta_emissao) }}</td>
            <td :class="['px-2 py-1 whitespace-nowrap tabular-nums', SEP_FINA, ETQ_TINT]">{{ fmtDataHora(r.etiqueta_impressao) }}</td>
            <td :class="['px-2 py-1 text-center whitespace-nowrap', SEP_FINA, ETQ_TINT]">
              <a
                v-if="r.etiqueta_emissao && r.pedido_bling"
                :href="`/api/estoque/pedidos/${encodeURIComponent(r.pedido_bling)}/etiqueta?carimbar=false`"
                target="_blank"
                rel="noopener"
                class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:text-foreground hover:bg-muted"
                title="Abrir a etiqueta pronta para impressão"
              >
                <Printer class="size-3" />
                Imprimir
              </a>
              <span v-else class="text-muted-foreground">—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Paginação -->
    <div v-if="filteredRows.length > PAGE_SIZE" class="flex items-center justify-between gap-3 pt-1">
      <span class="text-xs text-muted-foreground">
        {{ pageStart }}–{{ pageEnd }} de {{ filteredRows.length }}
      </span>
      <div class="flex items-center gap-1">
        <Button size="sm" variant="outline" :disabled="page <= 1" @click="goToPage(page - 1)">
          <ChevronLeft class="size-4" />
        </Button>
        <span class="text-xs text-muted-foreground px-2 whitespace-nowrap">
          página {{ page }} de {{ totalPages }}
        </span>
        <Button size="sm" variant="outline" :disabled="page >= totalPages" @click="goToPage(page + 1)">
          <ChevronRight class="size-4" />
        </Button>
      </div>
    </div>
  </div>
</template>
