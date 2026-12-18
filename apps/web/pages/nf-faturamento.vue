<script setup lang="ts">
import { TABS_NF } from '~/lib/navGroups'
import { computed, onMounted, ref, watch } from 'vue'
import { ChevronDown, ChevronLeft, ChevronRight, Download, FileDown, FileText, Loader2, RefreshCw, Search, Send, Truck, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { codigoDaPlataforma, usePlataformas } from '~/composables/usePlataformas'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { isoDateBrt, isoToday } from '~/lib/date'

// M-807 (11/12/2026, Prévia 146, 1 de 3): o Faturamento NF recebe as colunas da Logística › Notas
// fiscais, UMA linha por pedido (casando pelo número do pedido), sem as colunas de Etiqueta, e a
// barra da Pedidos: busca | Plataforma | Contas | Faturamento | Notas | Data | Conferir
// frete | Enfileirar | Gerar planilha | Layout | Excel | Atualizar e o contador à direita.
// M-1084 (17/12/2026, Prévia 185 lote 2): saem as colunas Pedido e Situação (e o filtro Situação);
// o pedido aparece pelo nº da plataforma (sem ele, o nº que o pedido já tem).
// É tela de NF: só lê e mostra. Duas leituras, cada uma com a cerca de sempre:
//   - /api/nf-cadastro/faturamento (permissão do Faturamento NF): os pedidos das contas com cadastro
//     de NF, as etapas e, desde a M-807, SKU/Produto/Valor do pedido e o dia do envio;
//   - /api/notas-fiscais/pos-vendas (permissão e equipe da Notas fiscais): as duas notas de cada envio,
//     com os mesmos botões XML/PDF. Sem essa permissão a tela nem pede: as notas ficam "—".
// Pela Data do envio entram também os enviados que só a Notas fiscais tem (os mesmos pedidos dela).
// A Logística › Notas fiscais (components/NotasFiscaisPainel.vue) continua igual.
// M-772 (Prévia 144): a plataforma segue Cadastros › Contas › Plataforma (M-756). O servidor manda o
// código (`plataforma_codigo`) e o Nome do cadastro (`plataforma`); o filtro Plataforma tem só as das
// linhas, na ordem do cadastro (as de fora no fim, em A–Z), e compara pelo código.

definePageMeta({
  middleware: ['permission'],
  permission: { resource: 'nf_faturamento', action: 'view' },
})

const { api, url } = useApi()
const toasts = useToasts()
const canEdit = useCan('nf_faturamento', 'edit')
const veNotas = useCan('notas_fiscais', 'view')
const auth = useAuthStore()

// M-303 (02/12/2026): pedido sem DUIMP ou sem NCM no produto. Quem segura é o servidor; a tela só
// mostra. Na linha vem `bloqueio` (null ou {modo, texto, skus}); "ativo" vira o selo "Bloqueado" e
// "observar" deixa o "Pendente" com o texto em cinza. Sem o campo, ou com outro modo: igual a antes.
type Bloqueio = { modo: string; texto: string; skus?: string[] | null }

type Row = {
  data: string | null
  pedido_bling: string
  pedido_marketplace: string | null
  plataforma: string | null
  // M-772: o código da plataforma da conta (a chave do filtro); `plataforma` é o Nome do cadastro.
  plataforma_codigo?: string | null
  conta: string | null
  status_bling: string | null
  status_faturamento: string
  erro_faturamento: string | null
  status_etiqueta: string
  erro_etiqueta: string | null
  status_impressao: string
  erro_impressao: string | null
  // M-1009: o recado da nota gravado no DaVinci; só vem com a troca ligada (BLING_API_BASE).
  recado?: string | null
  bloqueio?: Bloqueio | null
  // M-807: do próprio pedido (vêm com `por`).
  sku?: string | null
  produto?: string | null
  valor?: number | null
  data_envio?: string | null
}

// Uma nota da Logística › Notas fiscais (PosVendaNfOut).
type Nf = {
  nota_id: string
  emitente: string | null
  cnpj: string | null
  numero: string | null
  valor: number | null
  data_emissao: string | null
  via: string | null
  xml_guardado: boolean
}
type NotaLinha = {
  pedido_bling: string
  pedido_marketplace: string | null
  data_envio: string | null
  envio_com_hora?: boolean
  loja: string | null
  plataforma: string | null
  sku: string | null
  produto: string | null
  valor: number | null
  nf_embalagem: Nf | null
  nf_produto: Nf | null
  pedido_cancelado: boolean
}
// A linha da tela: a do Faturamento com as notas; `soNotas` = enviado que só a Notas fiscais tem
// (sem etapa: "—").
type Linha = Row & {
  nf_embalagem: Nf | null
  nf_produto: Nf | null
  pedido_cancelado: boolean
  soNotas: boolean
}

// "Abrir produto" leva ao Estoque já no produto (/erp-produtos?sku=…). Ligado desde a M-304 (a moldura
// do ERP, components/ErpTelas.vue, lê o ?sku= e abre o cadastro); só para quem abre o Estoque
// (administrador com o ERP completo, como em pages/erp-produtos.vue).
const ABRIR_PRODUTO_NA_TELA = true
const podeAbrirProduto = computed(
  () => ABRIR_PRODUTO_NA_TELA && auth.user?.role === 'admin' && auth.user?.erp === true,
)

// M-807, item 3: a NF embalagem já emitida e a etapa em Erro, Pendente ou Processando → "OK".
const ETAPAS_QUE_A_NOTA_FECHA = new Set(['erro', 'pendente', 'processando'])
function okPelaNota(r: Linha): boolean {
  return !!r.nf_embalagem && ETAPAS_QUE_A_NOTA_FECHA.has((r.status_faturamento || '').toLowerCase())
}

// O bloqueio que a linha mostra: só em pedido "pendente" no faturamento e só nos modos conhecidos.
function bloqueioDe(r: Linha): Bloqueio | null {
  const b = r.bloqueio
  if (!b || (b.modo !== 'ativo' && b.modo !== 'observar')) return null
  if ((r.status_faturamento || '').toLowerCase() !== 'pendente') return null
  if (okPelaNota(r)) return null
  if (typeof b.texto !== 'string' || !b.texto.trim()) return null
  return b
}
function statusFaturamento(r: Linha): string {
  if (r.soNotas) return ''
  if (okPelaNota(r)) return 'ok'
  return bloqueioDe(r)?.modo === 'ativo' ? 'bloqueado' : r.status_faturamento
}
function tituloFaturamento(r: Linha): string {
  if (okPelaNota(r)) {
    const etapa = badgeLabel(r.status_faturamento)
    return `NF embalagem ${r.nf_embalagem?.numero || ''} já emitida (a etapa estava "${etapa}")${r.erro_faturamento ? ` · ${r.erro_faturamento}` : ''}`
  }
  return r.erro_faturamento || r.recado || ''
}
function linkProduto(r: Linha): string | null {
  const sku = bloqueioDe(r)?.skus?.[0]
  if (!podeAbrirProduto.value || !sku) return null
  return `/erp-produtos?sku=${encodeURIComponent(sku)}`
}

// -- Data ▾ (o período vai ao servidor) ----------------------------------------
// Dia da compra ou Dia do envio; Hoje, Últimos 7 dias (hoje e os 6 de antes), Últimos 30 dias, ou De e
// Até. Abre em Dia da compra, Últimos 7 dias. Até 62 dias (o teto da Notas fiscais).
type PorData = 'compra' | 'envio'
type EscolhaData = 'hoje' | 'dias7' | 'dias30' | 'periodo'
const OPCOES_DATA: { valor: EscolhaData; rotulo: string }[] = [
  { valor: 'hoje', rotulo: 'Hoje' },
  { valor: 'dias7', rotulo: 'Últimos 7 dias' },
  { valor: 'dias30', rotulo: 'Últimos 30 dias' },
]
const MAX_DIAS = 62
const LIMITE = 10000
const porData = ref<PorData>('compra')
const escolhaData = ref<EscolhaData>('dias7')
const hoje = ref(isoToday())
const periodoDe = ref('')
const periodoAte = ref('')

// 'AAAA-MM-DD' mais n dias (conta de calendário, sem fuso).
function somarDias(iso: string, n: number): string {
  const [a, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(a, m - 1, d + n)).toISOString().slice(0, 10)
}
function diasEntre(de: string, ate: string): number {
  const [a1, m1, d1] = de.split('-').map(Number)
  const [a2, m2, d2] = ate.split('-').map(Number)
  return Math.round((Date.UTC(a2, m2 - 1, d2) - Date.UTC(a1, m1 - 1, d1)) / 86400000)
}
const intervalo = computed<{ de: string; ate: string } | null>(() => {
  switch (escolhaData.value) {
    case 'hoje': return { de: hoje.value, ate: hoje.value }
    case 'dias7': return { de: somarDias(hoje.value, -6), ate: hoje.value }
    case 'dias30': return { de: somarDias(hoje.value, -29), ate: hoje.value }
    default: {
      const de = periodoDe.value
      const ate = periodoAte.value
      if (!/^\d{4}-\d{2}-\d{2}$/.test(de) || !/^\d{4}-\d{2}-\d{2}$/.test(ate) || de > ate) return null
      if (diasEntre(de, ate) > MAX_DIAS) return null
      return { de, ate }
    }
  }
})
const avisoPeriodo = computed(() => {
  if (escolhaData.value !== 'periodo' || intervalo.value) return ''
  if (!periodoDe.value || !periodoAte.value) return 'Escolha a data inicial e a final.'
  if (periodoDe.value > periodoAte.value) return 'A data inicial precisa ser antes da final.'
  return `Período máximo de ${MAX_DIAS} dias.`
})
function escolherData(v: EscolhaData) {
  escolhaData.value = v
  const i = intervalo.value
  if (i) {
    periodoDe.value = i.de
    periodoAte.value = i.ate
  }
}
// A caixinha da Data é escolha de uma só: clicar de novo na marcada não a desmarca.
function marcarData(e: Event, v: EscolhaData) {
  const caixa = e.target as HTMLInputElement | null
  if (caixa) caixa.checked = true
  escolherData(v)
}
function mudouPeriodo() {
  escolhaData.value = 'periodo'
}
// De / Até já abrem com o período escolhido (Últimos 7 dias).
periodoDe.value = intervalo.value?.de ?? ''
periodoAte.value = intervalo.value?.ate ?? ''
// Ligado (cheio na cor do tema) fora do de fábrica: Dia da compra, Últimos 7 dias.
const dataLigada = computed(() => porData.value !== 'compra' || escolhaData.value !== 'dias7')

// -- Carga: as duas leituras, juntas pelo número do pedido ---------------------------------
const rows = ref<Linha[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const avisoNotas = ref<string | null>(null)
const cortado = ref(false)
let leitura = 0

function erroDaApi(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object') return d.message || d.code || e?.message || 'erro'
  return d || e?.message || 'erro'
}

// M-772: o nome da plataforma dos enviados que só a Notas fiscais tem (ela manda o código) é o mesmo
// que o servidor do Faturamento dá (nf.py, _com_plataforma): o Nome do cadastro e, fora dele, o código
// com a 1ª letra maiúscula. Até 11/12 era uma cópia fixa de 8 nomes (ML "Mercado Livre").
const cadastroPlataformas = usePlataformas()
function rotuloPlataforma(codigo: string | null): string | null {
  if (!codigo) return null
  const antes = codigo.replace(/\w+/g, (p) => p.charAt(0).toUpperCase() + p.slice(1).toLowerCase())
  return cadastroPlataformas.nome(codigo, antes)
}

// O dia do envio da Notas fiscais: com etiqueta é o horário dela (UTC), então o dia é o de Brasília
// (a etiqueta das 21h às 23h59 não pode cair no dia seguinte); sem etiqueta já é o dia.
function diaDoEnvio(n: NotaLinha): string | null {
  if (!n.data_envio) return null
  if (!n.envio_com_hora) return n.data_envio.slice(0, 10)
  const d = new Date(n.data_envio)
  return Number.isNaN(d.getTime()) ? n.data_envio.slice(0, 10) : isoDateBrt(d)
}

function juntar(fat: Row[], notas: NotaLinha[], por: PorData): Linha[] {
  const porPedido = new Map(notas.map((n) => [n.pedido_bling, n]))
  const out: Linha[] = fat.map((r) => {
    const n = porPedido.get(r.pedido_bling)
    return {
      ...r,
      // M-807, item 2: SKU, Produto e Valor da Notas fiscais; não enviado: os do próprio pedido.
      sku: n ? n.sku : r.sku ?? null,
      produto: n ? n.produto : r.produto ?? null,
      valor: n ? n.valor : r.valor ?? null,
      nf_embalagem: n?.nf_embalagem ?? null,
      nf_produto: n?.nf_produto ?? null,
      pedido_cancelado: !!n?.pedido_cancelado,
      soNotas: false,
    }
  })
  if (por === 'envio') {
    const ja = new Set(fat.map((r) => r.pedido_bling))
    for (const n of notas) {
      if (ja.has(n.pedido_bling)) continue
      out.push({
        data: null,
        pedido_bling: n.pedido_bling,
        pedido_marketplace: n.pedido_marketplace,
        plataforma: rotuloPlataforma(n.plataforma),
        plataforma_codigo: codigoDaPlataforma(n.plataforma) || null,
        conta: n.loja,
        status_bling: null,
        status_faturamento: '',
        erro_faturamento: null,
        status_etiqueta: '',
        erro_etiqueta: null,
        status_impressao: '',
        erro_impressao: null,
        sku: n.sku,
        produto: n.produto,
        valor: n.valor,
        data_envio: diaDoEnvio(n),
        nf_embalagem: n.nf_embalagem,
        nf_produto: n.nf_produto,
        pedido_cancelado: !!n.pedido_cancelado,
        soNotas: true,
      })
    }
  }
  const dia = (r: Linha) => (por === 'envio' ? r.data_envio : r.data) || ''
  return out.sort((a, b) => (dia(a) === dia(b) ? (a.pedido_bling < b.pedido_bling ? -1 : a.pedido_bling > b.pedido_bling ? 1 : 0) : dia(a) < dia(b) ? 1 : -1))
}

async function lerNotas(por: PorData, de: string, ate: string): Promise<NotaLinha[]> {
  // Pelo dia da compra, o envio vem depois: do De até hoje (no máximo 62 dias depois do De).
  let fim = ate
  if (por === 'compra') {
    fim = hoje.value
    if (diasEntre(de, fim) > MAX_DIAS) fim = somarDias(de, MAX_DIAS)
  }
  const res = await api<{ items: NotaLinha[] }>(`/api/notas-fiscais/pos-vendas?date_from=${de}&date_to=${fim}`)
  return res.items
}

async function load() {
  const i = intervalo.value
  if (!i) return
  const minha = ++leitura
  const por = porData.value
  loading.value = true
  error.value = null
  avisoNotas.value = null
  const [fat, notas] = await Promise.allSettled([
    api<Row[]>(`/api/nf-cadastro/faturamento?por=${por}&de=${i.de}&ate=${i.ate}&limit=${LIMITE}`),
    veNotas.value ? lerNotas(por, i.de, i.ate) : Promise.resolve([] as NotaLinha[]),
    // M-772: o cadastro de Plataformas lido antes de juntar (o nome dos enviados só da Notas fiscais).
    // Espera no máximo 3 s: se /api/plataformas não responder, a tabela sai com a lista de agora.
    Promise.race([cadastroPlataformas.carregar(false), new Promise<void>((ok) => setTimeout(ok, 3000))]),
  ])
  if (minha !== leitura) return // outra leitura (Data trocada) já começou
  if (fat.status === 'rejected') {
    error.value = erroDaApi(fat.reason) || 'Erro ao carregar'
  }
  if (notas.status === 'rejected') {
    avisoNotas.value = `As notas fiscais não carregaram (${erroDaApi(notas.reason)}): as colunas das notas ficam "—".`
  }
  const linhasFat = fat.status === 'fulfilled' ? fat.value : []
  cortado.value = linhasFat.length >= LIMITE
  // Sem o Faturamento, as notas sozinhas não viram linhas: pareceriam pedidos sem cadastro de NF.
  rows.value = fat.status === 'fulfilled' ? juntar(linhasFat, notas.status === 'fulfilled' ? notas.value : [], por) : []
  // Linha que só a Notas fiscais tem nunca fica marcada (não vai para Enfileirar nem Gerar planilha).
  const soNotas = new Set(rows.value.filter((r) => r.soNotas).map((r) => r.pedido_bling))
  if ([...selected.value].some((n) => soNotas.has(n))) selected.value = new Set([...selected.value].filter((n) => !soNotas.has(n)))
  loading.value = false
}
// Lê só no navegador: no servidor do Nuxt as duas leituras pesadas rodariam à toa (o resultado não
// vai para a página) e o navegador leria tudo de novo.
onMounted(() => {
  void load()
})
// A Data trocada relê; o mesmo período (outra escolha que dá as mesmas datas) não.
watch(
  () => [porData.value, intervalo.value?.de ?? '', intervalo.value?.ate ?? ''].join('|'),
  () => load(),
)
// O Atualizar traz o "hoje" de agora (tela aberta de um dia para o outro): os atalhos regravam De/Até
// e o Dia da compra lê as notas até hoje. Se o período mudou, o watch relê; senão relê aqui.
function atualizar() {
  const chave = () => [porData.value, intervalo.value?.de ?? '', intervalo.value?.ate ?? ''].join('|')
  const antes = chave()
  hoje.value = isoToday()
  if (escolhaData.value !== 'periodo') escolherData(escolhaData.value)
  if (chave() === antes) void load()
}

// -- Filtros da barra (na tela; guardam os DESMARCADOS: tudo marcado = sem filtro) ----------
const search = ref('')
const plataformasDesmarcadas = ref<string[]>([])
const contasDesmarcadas = ref<string[]>([])
const faturamentosDesmarcados = ref<string[]>([])
const notasDesmarcadas = ref<string[]>([])
const buscaContas = ref('')
const SEM = '—'

type Opcao = { valor: string; rotulo: string }
function opcoesDe(valores: (string | null | undefined)[]): Opcao[] {
  const set = new Set(valores.map((v) => (v && v.trim() ? v : SEM)))
  return [...set].sort((a, b) => (a === SEM ? 1 : b === SEM ? -1 : a.localeCompare(b, 'pt-BR'))).map((v) => ({ valor: v, rotulo: v }))
}
function rotuloFaturamento(r: Linha): string {
  const s = statusFaturamento(r)
  return s ? badgeLabel(s) : SEM
}
// M-807, item 4: Notas (Com as duas notas, Sem NF embalagem, Sem NF produto, Sem nenhuma nota) —
// cada pedido em uma só.
const OPCOES_NOTAS: Opcao[] = [
  { valor: 'duas', rotulo: 'Com as duas notas' },
  { valor: 'sem_embalagem', rotulo: 'Sem NF embalagem' },
  { valor: 'sem_produto', rotulo: 'Sem NF produto' },
  { valor: 'nenhuma', rotulo: 'Sem nenhuma nota' },
]
function notasDe(r: Linha): string {
  if (r.nf_embalagem && r.nf_produto) return 'duas'
  if (r.nf_produto) return 'sem_embalagem'
  if (r.nf_embalagem) return 'sem_produto'
  return 'nenhuma'
}
// M-772: Plataforma pelo código (o valor) com o Nome do cadastro (o texto), só as das linhas, na ordem
// do cadastro; as de fora dele no fim, em A–Z; "—" (sem plataforma) por último.
// (Servidor de antes, sem `plataforma_codigo`: o texto da plataforma.)
const codigoDe = (r: Row) => r.plataforma_codigo ?? r.plataforma ?? ''
const plataformasPresentes = computed<Opcao[]>(() => {
  const vistas = new Map<string, string>()
  let sem = false
  for (const r of rows.value) {
    const codigo = codigoDe(r)
    if (!codigo.trim()) sem = true
    else if (!vistas.has(codigo)) vistas.set(codigo, r.plataforma || codigo)
  }
  const lista = [...vistas]
    .map(([valor, rotulo]) => ({ valor, rotulo, ordem: cadastroPlataformas.ordem(valor) }))
    .sort((a, b) => a.ordem - b.ordem || a.rotulo.localeCompare(b.rotulo, 'pt-BR', { sensitivity: 'base' }))
    .map(({ valor, rotulo }) => ({ valor, rotulo }))
  return sem ? [...lista, { valor: SEM, rotulo: SEM }] : lista
})
const contasPresentes = computed(() => opcoesDe(rows.value.map((r) => r.conta)))
const faturamentosPresentes = computed(() => opcoesDe(rows.value.map(rotuloFaturamento)))
const contasBuscadas = computed(() => {
  const q = buscaContas.value.trim().toLowerCase()
  return q ? contasPresentes.value.filter((o) => o.rotulo.toLowerCase().includes(q)) : contasPresentes.value
})

type ChaveFiltro = 'plataforma' | 'contas' | 'faturamento' | 'notas'
const FILTROS: { chave: ChaveFiltro; rotulo: string }[] = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'contas', rotulo: 'Contas' },
  { chave: 'faturamento', rotulo: 'Faturamento' },
  { chave: 'notas', rotulo: 'Notas' },
]
const desmarcadosDe: Record<ChaveFiltro, typeof plataformasDesmarcadas> = {
  plataforma: plataformasDesmarcadas,
  contas: contasDesmarcadas,
  faturamento: faturamentosDesmarcados,
  notas: notasDesmarcadas,
}
const presentesDe = computed<Record<ChaveFiltro, Opcao[]>>(() => ({
  plataforma: plataformasPresentes.value,
  contas: contasBuscadas.value,
  faturamento: faturamentosPresentes.value,
  notas: OPCOES_NOTAS,
}))
function filtroLigado(chave: ChaveFiltro): boolean {
  const fora = desmarcadosDe[chave].value
  const todas = chave === 'contas' ? contasPresentes.value : presentesDe.value[chave]
  return todas.some((o) => fora.includes(o.valor))
}
function marcar(chave: ChaveFiltro, valor: string, sim: boolean) {
  const resto = desmarcadosDe[chave].value.filter((v) => v !== valor)
  desmarcadosDe[chave].value = sim ? resto : [...resto, valor]
}
// "Marcar todas · Limpar": a lista à vista (nas Contas, com a busca, só as encontradas).
function marcarTodas(chave: ChaveFiltro, sim: boolean) {
  const vistas = presentesDe.value[chave].map((o) => o.valor)
  const resto = desmarcadosDe[chave].value.filter((v) => !vistas.includes(v))
  desmarcadosDe[chave].value = sim ? resto : [...resto, ...vistas]
}
function marcado(chave: ChaveFiltro, valor: string): boolean {
  return !desmarcadosDe[chave].value.includes(valor)
}

function semAcento(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}
const filteredRows = computed(() => {
  const q = semAcento(search.value.trim())
  const fora = {
    plataforma: new Set(plataformasDesmarcadas.value),
    contas: new Set(contasDesmarcadas.value),
    faturamento: new Set(faturamentosDesmarcados.value),
    notas: new Set(notasDesmarcadas.value),
  }
  const ou = (v: string | null | undefined) => (v && v.trim() ? v : SEM)
  return rows.value.filter((r) => {
    if (fora.plataforma.has(ou(codigoDe(r)))) return false
    if (fora.contas.has(ou(r.conta))) return false
    if (fora.faturamento.has(rotuloFaturamento(r))) return false
    if (fora.notas.has(notasDe(r))) return false
    if (q) {
      // pedido, nº na plataforma, conta, SKU, produto, emitente e nº da nota
      const hay = [
        r.pedido_bling, r.pedido_marketplace, r.conta, r.sku, r.produto,
        r.nf_embalagem?.emitente, r.nf_embalagem?.numero, r.nf_produto?.emitente, r.nf_produto?.numero,
      ].filter(Boolean).join(' ')
      if (!semAcento(hay).includes(q)) return false
    }
    return true
  })
})

// M-303: depois do contador, sobre todas as linhas carregadas (não segue os filtros):
// " · 8 bloqueados" (ativo) e " · 8 sem DUIMP ou NCM" (observar). Zero: nada.
const contadorBloqueio = computed(() => {
  let ativos = 0
  let observados = 0
  for (const r of rows.value) {
    const modo = bloqueioDe(r)?.modo
    if (modo === 'ativo') ativos++
    else if (modo === 'observar') observados++
  }
  let s = ''
  if (ativos) s += ` · ${ativos} ${ativos === 1 ? 'bloqueado' : 'bloqueados'}`
  if (observados) s += ` · ${observados} sem DUIMP ou NCM`
  return s
})

// -- Seleção + gerar planilha ----------------------------------------------
const selected = ref<Set<string>>(new Set())
const gerando = ref(false)

function toggle(numero: string) {
  const s = new Set(selected.value)
  if (s.has(numero)) s.delete(numero)
  else s.add(numero)
  selected.value = s
}

// Só as linhas do Faturamento podem ser marcadas: a que só a Notas fiscais tem (conta sem cadastro
// de NF, arquivada, pedido excluído) nunca vai para Enfileirar nem Gerar planilha.
const selecionaveis = computed(() => filteredRows.value.filter((r) => !r.soNotas))
const allFilteredSelected = computed(
  () => selecionaveis.value.length > 0 && selecionaveis.value.every((r) => selected.value.has(r.pedido_bling)),
)
function toggleAll() {
  const s = new Set(selected.value)
  if (allFilteredSelected.value) {
    for (const r of selecionaveis.value) s.delete(r.pedido_bling)
  } else {
    for (const r of selecionaveis.value) s.add(r.pedido_bling)
  }
  selected.value = s
}

// M-303: o servidor marca `bloqueado: true` no pulado que ficou de fora por falta de DUIMP ou NCM.
type Pulado = { numero: string; motivo: string; bloqueado?: boolean }

function decodePulados(b64: string | null): Pulado[] {
  if (!b64) return []
  try {
    return JSON.parse(decodeURIComponent(escape(atob(b64))))
  } catch {
    return []
  }
}

// -- Faixa vermelha dos bloqueados (M-303) -----------------------------------
// Aparece depois do Enfileirar ou do Gerar planilha quando algum pulado veio com `bloqueado: true`.
// Fica até fechar no "×": recarregar, trocar a Janela ou os filtros não a tiram; o próximo clique
// num dos dois botões troca pelo resultado dele (sem bloqueado, some).
const FAIXA_MAX = 10
const faixa = ref<{ destino: 'fila' | 'planilha'; itens: Pulado[] } | null>(null)

function soPulados(v: unknown): Pulado[] {
  return Array.isArray(v) ? v.filter((p) => p && typeof p === 'object' && p.numero != null) : []
}
function abrirFaixa(destino: 'fila' | 'planilha', pulados: Pulado[]) {
  const itens = pulados.filter((p) => p.bloqueado === true)
  faixa.value = itens.length ? { destino, itens } : null
}
// M-1084: o pedido dos avisos e da faixa pelo nº da plataforma ("Shopee 2612162AWPSD54"), lido da
// linha carregada; sem a linha ou sem o nº da plataforma, o número como veio. A seleção e o corpo do
// Enfileirar/Gerar planilha seguem pelo nº de hoje.
function pedidoDoAviso(numero: string): string {
  const r = rows.value.find((x) => x.pedido_bling === String(numero))
  const na = r?.pedido_marketplace?.trim()
  if (!r || !na) return String(numero)
  const nome = (r.plataforma || '').trim()
  return nome ? `${nome} ${na}` : na
}
function semPontoFinal(s: string): string {
  return String(s ?? '').trim().replace(/[.\s]+$/, '')
}
const faixaTitulo = computed(() => {
  if (!faixa.value) return ''
  const n = faixa.value.itens.length
  const onde = faixa.value.destino === 'planilha' ? 'na planilha' : 'na fila'
  return n === 1 ? `1 pedido não entrou ${onde}.` : `${n} pedidos não entraram ${onde}.`
})
const faixaItens = computed(() => (faixa.value?.itens ?? []).slice(0, FAIXA_MAX))
const faixaFim = computed(() => {
  const resto = (faixa.value?.itens.length ?? 0) - FAIXA_MAX
  return `${resto > 0 ? ` e mais ${resto}` : ''}. Cadastre no produto (Estoque) para faturar.`
})
// Todos pulados (422): o aviso com o código só quando algum ficou de fora por outro motivo.
function soBloqueados(pulados: Pulado[]): boolean {
  return pulados.length > 0 && pulados.every((p) => p.bloqueado === true)
}

// Avisos que não travam: o pedido saiu, mas com aviso. M-278: faturador com "NCM do produto" e
// item sem NCM no produto (saiu com o NCM padrão); M-284, item 8: a DUIMP não coube inteira na
// observação da nota. Vêm junto dos pulados e no mesmo formato {numero, motivo}: header na
// planilha, `avisos` no Enfileirar.
type AvisoPedido = { numero: string; motivo: string }
function decodeAvisos(b64: string | null): AvisoPedido[] {
  const v = decodePulados(b64)
  return Array.isArray(v) ? v : []
}
function avisarPedidos(avisos: AvisoPedido[] | undefined) {
  if (avisos?.length) {
    toasts.push(
      {
        kind: 'warning',
        title: `${avisos.length} aviso(s) — o pedido saiu`,
        lines: avisos.map((d) => `${pedidoDoAviso(d.numero)}: ${d.motivo}`),
      },
      15000,
    )
  }
}

async function gerarPlanilha() {
  const numeros = Array.from(selected.value)
  if (!numeros.length) {
    toasts.warning('Selecione ao menos um pedido')
    return
  }
  gerando.value = true
  let faixaFeita = false
  try {
    const resp = await fetch(url('/api/nf-cadastro/faturamento/gerar-planilha'), {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ numeros }),
    })
    if (!resp.ok) {
      let code = `HTTP ${resp.status}`
      // M-303: todos pulados (422) vêm no JSON (`detail.pulados`); se vierem no cabeçalho, vale também.
      let puladosErro: Pulado[] = []
      try {
        const detail = (await resp.json())?.detail
        code = detail?.code || code
        puladosErro = soPulados(detail?.pulados)
      } catch {}
      if (!puladosErro.length) puladosErro = soPulados(decodePulados(resp.headers.get('X-Pedidos-Pulados-Detalhe')))
      abrirFaixa('planilha', puladosErro)
      faixaFeita = true
      if (!soBloqueados(puladosErro)) toasts.error('Não foi possível gerar a planilha', code)
      return
    }
    const blob = await resp.blob()
    const ok = resp.headers.get('X-Pedidos-Ok') || '0'
    const pulados = resp.headers.get('X-Pedidos-Pulados') || '0'
    const detalhe = soPulados(decodePulados(resp.headers.get('X-Pedidos-Pulados-Detalhe')))
    abrirFaixa('planilha', detalhe)
    faixaFeita = true

    const cd = resp.headers.get('Content-Disposition') || ''
    const m = cd.match(/filename="?([^"]+)"?/)
    const fname = m?.[1] || 'nf_avulsa.csv'

    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = fname
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(link.href)

    if (Number(pulados) > 0) {
      toasts.warning(
        `${ok} pedido(s) na planilha · ${pulados} pulado(s)`,
        detalhe.map((d) => `${pedidoDoAviso(d.numero)}: ${d.motivo}`),
      )
    } else {
      toasts.success(`Planilha gerada com ${ok} pedido(s)`)
    }
    avisarPedidos(decodeAvisos(resp.headers.get('X-Pedidos-Avisos-Detalhe')))
  } catch (e: any) {
    if (!faixaFeita) abrirFaixa('planilha', [])
    toasts.error('Não foi possível gerar a planilha', e?.message || 'erro')
  } finally {
    gerando.value = false
  }
}

// -- Enfileirar importação (marionete) -------------------------------------
const enfileirando = ref(false)

async function enfileirar() {
  const numeros = Array.from(selected.value)
  if (!numeros.length) {
    toasts.warning('Selecione ao menos um pedido')
    return
  }
  if (!confirm(`Enfileirar a importação de ${numeros.length} pedido(s)? A marionete vai importar no sistema de destino de cada faturador.`)) {
    return
  }
  enfileirando.value = true
  try {
    const res = await api<{ comandos: number; pedidos_ok: number; pulados: Pulado[]; avisos?: AvisoPedido[] }>(
      '/api/nf-cadastro/faturamento/enfileirar',
      { method: 'POST', body: { numeros } },
    )
    abrirFaixa('fila', soPulados(res.pulados))
    if (res.pulados.length > 0) {
      toasts.warning(
        `${res.comandos} comando(s) · ${res.pedidos_ok} pedido(s) · ${res.pulados.length} pulado(s)`,
        res.pulados.map((d) => `${pedidoDoAviso(d.numero)}: ${d.motivo}`),
      )
    } else {
      toasts.success(`${res.comandos} comando(s) enfileirado(s) com ${res.pedidos_ok} pedido(s)`)
    }
    avisarPedidos(res.avisos)
    selected.value = new Set()
    await load()
  } catch (e: any) {
    // M-303: todos pulados (422) trazem `detail.pulados`; os bloqueados vão para a faixa.
    const puladosErro = soPulados(e?.data?.detail?.pulados)
    abrirFaixa('fila', puladosErro)
    if (!soBloqueados(puladosErro)) {
      toasts.error('Não foi possível enfileirar', e?.data?.detail?.code || e?.message || 'erro')
    }
  } finally {
    enfileirando.value = false
  }
}

// -- Conferir frete (Melhor Envio × frete projetado) -----------------------
type ConfereCotacao = {
  servico_id: number | null
  servico_nome: string
  empresa: string
  preco: string | null
  prazo_dias: number | null
  erro: string | null
}
type ConfereResult = {
  libera: boolean
  motivo: string
  menor_frete: string | null
  servico_escolhido: string | null
  empresa_escolhida: string | null
  prazo_dias: number | null
  frete_projetado: string | null
  diferenca: string | null
  cotacoes: ConfereCotacao[]
}
type ConfereProduto = {
  id: string
  width: string
  height: string
  length: string
  weight: string
  insurance_value: string
  quantity: number
}
type ConfereAutoResult = {
  from_cep: string
  to_cep: string
  produtos: ConfereProduto[]
  frete_projetado: string | null
  plataforma: string | null
  conta: string | null
  nome_destinatario: string | null
  avisos: string[]
}
const confereOpen = ref(false)
const conferindo = ref(false)
const confereErro = ref<string | null>(null)
const confereRes = ref<ConfereResult | null>(null)
const confere = ref({
  from_cep: '',
  to_cep: '',
  width: '20',
  height: '10',
  length: '20',
  weight: '1',
  insurance_value: '0',
  frete_projetado: '',
})
// Prefill "puxar do pedido": quando ativo, `autoProdutos` tem as caixas do
// pedido (uma por item) e a cotação manda TODAS — a caixa editável abaixo só
// espelha a 1ª. Editar qualquer campo cai pro modo manual (limpa autoProdutos).
const pedidoAuto = ref('')
const prefilling = ref(false)
const autoProdutos = ref<ConfereProduto[]>([])
const autoInfo = ref<{ plataforma: string | null; conta: string | null; nome: string | null } | null>(null)
const autoAvisos = ref<string[]>([])

function abrirConfere() {
  confereErro.value = null
  confereRes.value = null
  pedidoAuto.value = ''
  autoProdutos.value = []
  autoInfo.value = null
  autoAvisos.value = []
  confereOpen.value = true
}

async function prefillDoPedido() {
  const numero = pedidoAuto.value.trim()
  if (!numero) return
  prefilling.value = true
  confereErro.value = null
  confereRes.value = null
  autoAvisos.value = []
  try {
    const res = await api<ConfereAutoResult>('/api/nf-cadastro/faturamento/conferir-frete/auto', {
      method: 'POST',
      body: { pedido_bling: numero },
    })
    confere.value.from_cep = res.from_cep || confere.value.from_cep
    confere.value.to_cep = res.to_cep || ''
    confere.value.frete_projetado = res.frete_projetado ?? ''
    autoProdutos.value = res.produtos
    const p0 = res.produtos[0]
    if (p0) {
      confere.value.width = p0.width
      confere.value.height = p0.height
      confere.value.length = p0.length
      confere.value.weight = p0.weight
      confere.value.insurance_value = p0.insurance_value || '0'
    }
    autoInfo.value = { plataforma: res.plataforma, conta: res.conta, nome: res.nome_destinatario }
    autoAvisos.value = res.avisos || []
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    confereErro.value = code === 'nf_pedido_nao_encontrado'
      ? 'Pedido não encontrado'
      : code === 'nf_origem_cep_missing'
        ? 'CEP de origem não configurado (NF_ORIGEM_CEP)'
        : code
  } finally {
    prefilling.value = false
  }
}

// Fio automático: um clique puxa CEP/caixa/frete do pedido E já cota no Melhor
// Envio, mostrando a decisão libera — sem o passo manual de "Puxar" + "Cotar".
type ConferePedidoResult = {
  pedido_bling: string
  from_cep: string
  to_cep: string
  plataforma: string | null
  conta: string | null
  nome_destinatario: string | null
  avisos: string[]
  prefill_ok: boolean
  conferencia: ConfereResult
}
const cotandoPedido = ref(false)
async function cotarDoPedido() {
  const numero = pedidoAuto.value.trim()
  if (!numero) return
  cotandoPedido.value = true
  confereErro.value = null
  confereRes.value = null
  autoAvisos.value = []
  try {
    const res = await api<ConferePedidoResult>(
      '/api/nf-cadastro/faturamento/conferir-frete/pedido',
      { method: 'POST', body: { pedido_bling: numero } },
    )
    confere.value.from_cep = res.from_cep || confere.value.from_cep
    confere.value.to_cep = res.to_cep || ''
    confere.value.frete_projetado = res.conferencia.frete_projetado ?? ''
    autoInfo.value = { plataforma: res.plataforma, conta: res.conta, nome: res.nome_destinatario }
    autoAvisos.value = res.avisos || []
    confereRes.value = res.conferencia
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    confereErro.value = code === 'nf_pedido_nao_encontrado'
      ? 'Pedido não encontrado'
      : code === 'nf_origem_cep_missing'
        ? 'CEP de origem não configurado (NF_ORIGEM_CEP)'
        : code === 'melhor_envio_token_missing'
          ? 'Token do Melhor Envio não configurado'
          : code === 'melhor_envio_erro'
            ? 'Melhor Envio indisponível — tente de novo'
            : code
  } finally {
    cotandoPedido.value = false
  }
}

// Editar a caixa à mão descola do prefill: cota só a caixa visível.
function onBoxEdit() {
  autoProdutos.value = []
  autoInfo.value = null
}

async function conferirFrete() {
  conferindo.value = true
  confereErro.value = null
  confereRes.value = null
  try {
    const produtos = autoProdutos.value.length
      ? autoProdutos.value.map((p) => ({
          id: p.id,
          width: p.width,
          height: p.height,
          length: p.length,
          weight: p.weight,
          insurance_value: p.insurance_value || '0',
          quantity: p.quantity,
        }))
      : [
          {
            id: '1',
            width: confere.value.width,
            height: confere.value.height,
            length: confere.value.length,
            weight: confere.value.weight,
            insurance_value: confere.value.insurance_value || '0',
            quantity: 1,
          },
        ]
    const body: Record<string, unknown> = {
      from_cep: confere.value.from_cep,
      to_cep: confere.value.to_cep,
      produtos,
    }
    if (confere.value.frete_projetado.trim()) {
      body.frete_projetado = confere.value.frete_projetado.replace(',', '.')
    }
    confereRes.value = await api<ConfereResult>('/api/nf-cadastro/faturamento/conferir-frete', {
      method: 'POST',
      body,
    })
  } catch (e: any) {
    confereErro.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    conferindo.value = false
  }
}

const CONFERE_MOTIVO: Record<string, string> = {
  dentro_do_projetado: 'Menor frete cabe no projetado — libera a etiqueta',
  acima_do_projetado: 'Menor frete acima do projetado — não libera',
  sem_cotacao: 'Nenhuma transportadora atende este trecho',
  sem_frete_projetado: 'Informe o frete projetado para decidir',
}
function fmtBrl(v: string | null): string {
  if (v == null) return '—'
  const n = Number(v)
  return Number.isFinite(n) ? n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' }) : v
}

// -- Contador "N pedidos · N selecionados" (M-807, item 4) ---------------------------------
function plural(n: number, um: string, varios: string): string {
  return `${n.toLocaleString('pt-BR')} ${n === 1 ? um : varios}`
}
const contador = computed(
  () => `${plural(filteredRows.value.length, 'pedido', 'pedidos')} · ${plural(selected.value.size, 'selecionado', 'selecionados')}`,
)

// -- Layout ▾ em grupos (M-807, item 5) ------------------------------------------------------
// Pedido, Anúncio, Faturamento, NF embalagem e NF produto, como o Layout da Pedidos (M-786): a
// linha-título de cada grupo marca ou desmarca todas as colunas dele e a alça leva a coluna para
// outro lugar do MESMO grupo. "Marcar todas · Limpar · Ordem original" no alto. Os dois CNPJ vêm
// desmarcados. As escolhas ficam guardadas neste navegador.
type GrupoId = 'pedido' | 'anuncio' | 'faturamento' | 'nf_embalagem' | 'nf_produto'
type Coluna = { chave: string; rotulo: string; grupo: GrupoId; soNaTela?: boolean }
const GRUPOS: { id: GrupoId; nome: string }[] = [
  { id: 'pedido', nome: 'Pedido' },
  { id: 'anuncio', nome: 'Anúncio' },
  { id: 'faturamento', nome: 'Faturamento' },
  { id: 'nf_embalagem', nome: 'NF embalagem' },
  { id: 'nf_produto', nome: 'NF produto' },
]
const COLUNAS: Coluna[] = [
  { chave: 'data', rotulo: 'Data', grupo: 'pedido' },
  { chave: 'pedido_marketplace', rotulo: 'Nº na plataforma', grupo: 'pedido' },
  { chave: 'plataforma', rotulo: 'Plataforma', grupo: 'pedido' },
  { chave: 'conta', rotulo: 'Conta', grupo: 'pedido' },
  { chave: 'sku', rotulo: 'SKU', grupo: 'anuncio' },
  { chave: 'produto', rotulo: 'Produto', grupo: 'anuncio' },
  { chave: 'valor', rotulo: 'Valor', grupo: 'anuncio' },
  { chave: 'faturamento', rotulo: 'Faturamento', grupo: 'faturamento' },
  { chave: 'emb_emitente', rotulo: 'Emitente embalagem', grupo: 'nf_embalagem' },
  { chave: 'emb_numero', rotulo: 'NF embalagem', grupo: 'nf_embalagem' },
  { chave: 'emb_cnpj', rotulo: 'CNPJ embalagem', grupo: 'nf_embalagem' },
  { chave: 'emb_valor', rotulo: 'Valor NF embalagem', grupo: 'nf_embalagem' },
  // Os botões XML · PDF ficam só na tela: o Excel não os leva.
  { chave: 'emb_arquivos', rotulo: 'XML · PDF embalagem', grupo: 'nf_embalagem', soNaTela: true },
  { chave: 'prod_emitente', rotulo: 'Emitente produto', grupo: 'nf_produto' },
  { chave: 'prod_numero', rotulo: 'NF produto', grupo: 'nf_produto' },
  { chave: 'prod_cnpj', rotulo: 'CNPJ produto', grupo: 'nf_produto' },
  { chave: 'prod_valor', rotulo: 'Valor NF produto', grupo: 'nf_produto' },
  { chave: 'prod_arquivos', rotulo: 'XML · PDF produto', grupo: 'nf_produto', soNaTela: true },
]
const OCULTAS_DE_FABRICA = ['emb_cnpj', 'prod_cnpj']
const CHAVE_OCULTAS = 'nf-faturamento.colunasOcultas'
const colunasOcultas = ref<string[]>([...OCULTAS_DE_FABRICA])
const ordens = Object.fromEntries(
  GRUPOS.map((g) => [g.id, useOrdemColunas(COLUNAS.filter((c) => c.grupo === g.id), { chave: `nf-faturamento.colunasOrdem.${g.id}` })]),
) as Record<GrupoId, ReturnType<typeof useOrdemColunas>>
function ordemOriginal() {
  for (const g of GRUPOS) ordens[g.id].original()
}
const colunasDoGrupo = (g: GrupoId): Coluna[] => [...ordens[g].lista.value] as Coluna[]
const mostra = (chave: string) => !colunasOcultas.value.includes(chave)
const colunasVisiveis = computed(() => GRUPOS.flatMap((g) => colunasDoGrupo(g.id)).filter((c) => mostra(c.chave)))
function guardarOcultas() {
  try {
    localStorage.setItem(CHAVE_OCULTAS, JSON.stringify(colunasOcultas.value))
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
}
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
  guardarOcultas()
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
  guardarOcultas()
}
const grupoTodo = (g: GrupoId) => COLUNAS.filter((c) => c.grupo === g).every((c) => mostra(c.chave))
function marcarGrupo(g: GrupoId, sim: boolean) {
  const dele = COLUNAS.filter((c) => c.grupo === g).map((c) => c.chave)
  const resto = colunasOcultas.value.filter((c) => !dele.includes(c))
  colunasOcultas.value = sim ? resto : [...resto, ...dele]
  guardarOcultas()
}
// M-1084: a coluna Pedido saiu e o nº do pedido (com o selo de cancelado) foi para "Nº na plataforma".
// Quem tinha escondido "Nº na plataforma" com o Pedido à mostra continua vendo o pedido: na primeira
// visita depois da troca ela volta (uma vez só; depois vale o que a pessoa marcar).
const CHAVE_OCULTAS_M1084 = 'nf-faturamento.colunasOcultas.m1084'
onMounted(() => {
  try {
    const v = JSON.parse(localStorage.getItem(CHAVE_OCULTAS) || 'null')
    if (Array.isArray(v) && v.every((x) => typeof x === 'string')) {
      colunasOcultas.value = v
      if (!localStorage.getItem(CHAVE_OCULTAS_M1084) && v.includes('pedido_marketplace') && !v.includes('pedido')) {
        mostrarColuna('pedido_marketplace', true)
      }
    }
  } catch {
    /* guardado estragado: fica o de fábrica */
  }
  try {
    localStorage.setItem(CHAVE_OCULTAS_M1084, '1')
  } catch {
    /* navegador sem armazenamento */
  }
})

// -- XML e PDF de UMA nota (os mesmos botões e a mesma rota da Notas fiscais) ----------------------
type Arquivo = 'xml' | 'pdf'
const baixando = ref<Set<string>>(new Set())
const ARQUIVO_NOME: Record<Arquivo, string> = { xml: 'XML', pdf: 'PDF' }
const erroArquivo = ref<string | null>(null)

async function baixar(nf: Nf, arquivo: Arquivo) {
  const chave = `${arquivo}:${nf.nota_id}`
  if (baixando.value.has(chave)) return
  baixando.value = new Set(baixando.value).add(chave)
  erroArquivo.value = null
  try {
    const blob = await api<Blob>(`/api/notas-fiscais/pos-vendas/nota/${nf.nota_id}/${arquivo}`, { responseType: 'blob' as any })
    const href = URL.createObjectURL(blob as any)
    const a = document.createElement('a')
    a.href = href
    a.download = arquivo === 'pdf' ? `DANFE_NF_${nf.numero || nf.nota_id}.pdf` : `NF_${nf.numero || nf.nota_id}.xml`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(href)
  } catch (e: any) {
    // responseType blob → o corpo do erro chega como Blob; ler para achar o detail.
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
    erroArquivo.value = `${ARQUIVO_NOME[arquivo]} da nota ${nf.numero || ''}: ${msg}`
  } finally {
    const next = new Set(baixando.value)
    next.delete(chave)
    baixando.value = next
  }
}
function baixandoArq(nf: Nf, arquivo: Arquivo): boolean {
  return baixando.value.has(`${arquivo}:${nf.nota_id}`)
}
// A etiqueta "Pedido cancelado — conferir NF" da Notas fiscais: só com nota na linha.
function conferirCancelado(r: Linha): boolean {
  return r.pedido_cancelado && !!(r.nf_embalagem || r.nf_produto)
}
const LADOS = { emb: 'nf_embalagem', prod: 'nf_produto' } as const
function nfDe(r: Linha, chave: string): Nf | null {
  return chave.startsWith('emb_') ? r[LADOS.emb] : chave.startsWith('prod_') ? r[LADOS.prod] : null
}

// -- Excel (M-807, item 6): as linhas filtradas, nas colunas marcadas no Layout ------------------
function dataDaLinha(r: Linha): string | null {
  return (porData.value === 'envio' ? r.data_envio : r.data) || null
}
function celulaExcel(r: Linha, c: Coluna): CelulaPlanilha {
  const nf = nfDe(r, c.chave)
  switch (c.chave) {
    case 'data': { const d = dataDaLinha(r); return d ? { data: d.slice(0, 10) } : null }
    case 'pedido_marketplace': return r.pedido_marketplace || r.pedido_bling
    case 'plataforma': return r.plataforma
    case 'conta': return r.conta
    case 'sku': return r.sku
    case 'produto': return r.produto
    case 'valor': return r.valor ?? null
    case 'faturamento': { const s = statusFaturamento(r); return s ? badgeLabel(s) : null }
    case 'emb_emitente': case 'prod_emitente': return nf ? nf.emitente || 'conta sem nome' : null
    case 'emb_numero': case 'prod_numero': return nf ? `${nf.numero || '—'}${nf.via === 'cpf' ? ' · por CPF' : ''}` : null
    case 'emb_cnpj': case 'prod_cnpj': return nf ? fmtCnpj(nf.cnpj) : null
    case 'emb_valor': case 'prod_valor': return nf?.valor ?? null
    default: return null
  }
}
function exportarExcel() {
  if (!filteredRows.value.length) return
  const cols = colunasVisiveis.value.filter((c) => !c.soNaTela)
  const linhas: CelulaPlanilha[][] = [cols.map((c) => c.rotulo), ...filteredRows.value.map((r) => cols.map((c) => celulaExcel(r, c)))]
  const blob = new Blob([gerarXlsx(linhas, 'Faturamento NF') as BlobPart], { type: TIPO_XLSX })
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = `faturamento-nf-${isoToday()}.xlsx`
  a.click()
  URL.revokeObjectURL(href)
}

// -- Paginação --------------------------------------------------------------
const PAGE_SIZE = 50
const page = ref(1)
const totalPages = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / PAGE_SIZE)))
const pagedRows = computed(() =>
  filteredRows.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
)
function goToPage(p: number) {
  page.value = Math.min(Math.max(1, p), totalPages.value)
}
watch(
  [search, plataformasDesmarcadas, contasDesmarcadas, faturamentosDesmarcados, notasDesmarcadas, porData, intervalo],
  () => {
    page.value = 1
  },
)
watch(totalPages, (tp) => {
  if (page.value > tp) page.value = tp
})

// -- Helpers ----------------------------------------------------------------
function fmtData(d: string | null): string {
  if (!d) return '—'
  const [y, m, dd] = d.slice(0, 10).split('-')
  return `${dd}/${m}/${y}`
}
function brl(v: number | null | undefined): string {
  if (v == null) return '—'
  return v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
function fmtCnpj(v: string | null): string {
  const d = (v || '').replace(/\D/g, '')
  if (d.length !== 14) return v || '—'
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`
}
function badgeClass(status: string): string {
  const s = (status || '').toLowerCase()
  if (s === 'ok') return 'bg-emerald-100 text-emerald-700'
  if (s === 'erro') return 'bg-red-100 text-red-700'
  if (s === 'processando') return 'bg-amber-100 text-amber-700'
  if (s === 'sem_estoque') return 'bg-orange-100 text-orange-700'
  // M-303: pedido sem DUIMP ou NCM no modo "ativo" (statusFaturamento), no formato do "Erro".
  if (s === 'bloqueado') return 'bg-[rgb(254,226,226)] text-[rgb(153,27,27)]'
  return 'bg-gray-100 text-gray-600'
}
function badgeLabel(status: string): string {
  const s = (status || '').toLowerCase()
  if (s === 'ok') return 'OK'
  if (s === 'erro') return 'Erro'
  if (s === 'processando') return 'Processando'
  if (s === 'sem_estoque') return 'Sem estoque'
  if (s === 'pendente') return 'Pendente'
  if (s === 'bloqueado') return 'Bloqueado'
  return status
}
</script>

<template>
  <div class="space-y-4 p-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Faturamento NF</h1>
    <RouteTabs :tabs="TABS_NF" />

    <!-- M-807: a barra da Pedidos, tudo à esquerda e o contador à direita. Cada filtro é um botão com
         menu (Marcar todas · Limpar); ligado, fica cheio na cor do tema. 28px (h-7), como as outras. -->
    <div class="flex flex-wrap items-center gap-2" data-barra>
      <label class="relative">
        <Search class="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="search"
          type="text"
          placeholder="Buscar por número ou nome..."
          aria-label="Buscar por número ou nome"
          title="Pedido, nº na plataforma, conta, SKU, produto, emitente ou nº da nota"
          class="h-7 w-64 rounded-md border bg-background pl-7 pr-2 text-sm"
          data-busca
        />
      </label>

      <PopoverRoot v-for="f in FILTROS" :key="f.chave">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': filtroLigado(f.chave) }"
            :data-filtro="f.chave"
            :data-ligado="filtroLigado(f.chave) ? '1' : undefined"
          >
            {{ f.rotulo }}
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            :data-menu="f.chave"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div v-if="f.chave === 'contas'" class="relative px-1 pb-1">
              <Search class="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                v-model="buscaContas"
                placeholder="Buscar conta…"
                class="h-7 w-full rounded border bg-background pl-7 pr-2 text-sm"
                data-busca-contas
              />
            </div>
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" :data-acao="`${f.chave}-marcar-todas`" @click="marcarTodas(f.chave, true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" :data-acao="`${f.chave}-limpar`" @click="marcarTodas(f.chave, false)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in presentesDe[f.chave]"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="marcado(f.chave, o.valor)"
                  :data-opcao="o.valor"
                  @change="marcar(f.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
              <p v-if="!presentesDe[f.chave].length" class="px-1 py-1 text-[11px] text-muted-foreground">
                {{ f.chave === 'contas' && buscaContas.trim() ? 'Nenhuma conta encontrada.' : 'Nada para escolher.' }}
              </p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <!-- Data ▾: o dia que filtra (compra ou envio), os atalhos e De / Até (vão ao servidor). -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': dataLigada }"
            data-filtro="data"
            :data-ligado="dataLigada ? '1' : undefined"
            :title="porData === 'envio' ? 'Dia do envio: o dia em que o pedido saiu' : 'Dia da compra'"
          >
            {{ porData === 'envio' ? 'Data do envio' : 'Data' }}
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu="data"
            class="z-[70] w-80 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex flex-col gap-0.5 pb-1" role="radiogroup" aria-label="Dia que a Data filtra">
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50" title="O dia em que a venda foi feita">
                <input v-model="porData" type="radio" value="compra" class="size-4 accent-primary" data-por="compra" />
                Dia da compra
              </label>
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50" title="O dia em que o pedido saiu, como na Logística › Notas fiscais">
                <input v-model="porData" type="radio" value="envio" class="size-4 accent-primary" data-por="envio" />
                Dia do envio
              </label>
            </div>
            <div class="border-t pt-1">
              <label
                v-for="o in OPCOES_DATA"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="escolhaData === o.valor"
                  :data-data="o.valor"
                  @change="marcarData($event, o.valor)"
                />
                {{ o.rotulo }}
              </label>
              <div class="flex flex-wrap items-center gap-1 px-1 pt-1 text-xs" :class="{ 'opacity-60': escolhaData !== 'periodo' }">
                <span class="text-muted-foreground">De</span>
                <input v-model="periodoDe" type="date" aria-label="Data inicial" class="h-7 rounded border bg-background px-1 text-xs" data-campo="de" @change="mudouPeriodo" />
                <span class="text-muted-foreground">Até</span>
                <input v-model="periodoAte" type="date" aria-label="Data final" class="h-7 rounded border bg-background px-1 text-xs" data-campo="ate" @change="mudouPeriodo" />
              </div>
              <p v-if="avisoPeriodo" class="px-1 pt-1 text-[11px] text-destructive" data-aviso-periodo>{{ avisoPeriodo }}</p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <button
        v-if="canEdit"
        type="button"
        class="btn btn-sm h-7 py-0"
        data-acao="conferir-frete"
        @click="abrirConfere"
      >
        <Truck class="mr-1 h-4 w-4" />
        Conferir frete
      </button>
      <button
        v-if="canEdit"
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="enfileirando || !selected.size"
        data-acao="enfileirar"
        @click="enfileirar"
      >
        <Send v-if="!enfileirando" class="mr-1 h-4 w-4" />
        <Loader2 v-else class="mr-1 h-4 w-4 animate-spin" />
        Enfileirar{{ selected.size ? ` (${selected.size})` : '' }}
      </button>
      <button
        v-if="canEdit"
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="gerando || !selected.size"
        data-acao="gerar-planilha"
        @click="gerarPlanilha"
      >
        <FileDown v-if="!gerando" class="mr-1 h-4 w-4" />
        <Loader2 v-else class="mr-1 h-4 w-4 animate-spin" />
        Gerar planilha{{ selected.size ? ` (${selected.size})` : '' }}
      </button>

      <!-- Layout ▾ em grupos (M-807, item 5) -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout" title="Escolher as colunas que a lista mostra">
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
            data-menu="layout"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <div
              v-for="(g, gi) in GRUPOS"
              :key="g.id"
              class="py-1"
              :class="{ 'border-t': gi > 0 }"
              role="group"
              :aria-label="g.nome"
              :data-layout-grupo="g.id"
            >
              <label class="flex h-6 cursor-pointer items-center gap-2 px-1 text-xs font-semibold" :title="`Marcar ou desmarcar todas as colunas de ${g.nome}`">
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="grupoTodo(g.id)"
                  :data-grupo="g.id"
                  @change="marcarGrupo(g.id, ($event.target as HTMLInputElement).checked)"
                />
                {{ g.nome }}
              </label>
              <div>
                <div
                  v-for="c in colunasDoGrupo(g.id)"
                  :key="c.chave"
                  :data-ordem-item="c.chave"
                  :class="ordens[g.id].classe(c.chave)"
                  :style="ordens[g.id].estilo(c.chave)"
                >
                  <div class="ordem-linha flex h-6 items-center gap-1 pl-4 pr-1 text-xs" @pointerdown="ordens[g.id].pegar(c.chave, $event)">
                    <span class="ordem-alca" :title="ordens[g.id].dica" aria-hidden="true"></span>
                    <label class="flex flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 accent-primary"
                        :checked="mostra(c.chave)"
                        :data-coluna="c.chave"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!filteredRows.length" data-acao="excel" title="Baixar a lista filtrada, nas colunas do Layout" @click="exportarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 border-primary bg-primary py-0 text-primary-foreground hover:bg-primary/90"
        :disabled="loading"
        data-acao="atualizar"
        title="Ler de novo os pedidos"
        @click="atualizar"
      >
        <RefreshCw class="mr-1 h-4 w-4" :class="{ 'animate-spin': loading }" /> Atualizar
      </button>
      <span class="ml-auto text-xs text-muted-foreground" data-contador>{{ contador }}{{ contadorBloqueio }}</span>
    </div>


    <!-- M-303 (02/12/2026): os pedidos que o Enfileirar ou o Gerar planilha deixaram de fora por falta
         de DUIMP ou NCM no produto. Fica até fechar no "×". -->
    <div
      v-if="faixa"
      class="flex items-start gap-2 rounded-lg border border-[rgb(254,202,202)] bg-[rgb(254,242,242)] px-3 py-2 text-[13px] leading-[18px] text-[rgb(153,27,27)]"
      role="alert"
      data-faixa-bloqueio
    >
      <p class="min-w-0 flex-1" data-faixa-texto>{{ faixaTitulo }} <template v-for="(p, i) in faixaItens" :key="i">{{ i ? '; ' : '' }}<strong>{{ pedidoDoAviso(p.numero) }}</strong>: {{ semPontoFinal(p.motivo) }}</template>{{ faixaFim }}</p>
      <button
        type="button"
        class="-mr-1 shrink-0 rounded p-0.5 hover:bg-[rgb(254,226,226)]"
        title="Fechar"
        aria-label="Fechar"
        data-faixa-fechar
        @click="faixa = null"
      >
        <X class="h-4 w-4" />
      </button>
    </div>

    <div v-if="error" class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700" data-erro>
      {{ error }}
    </div>
    <div v-if="avisoNotas" class="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800" data-aviso-notas>
      {{ avisoNotas }}
    </div>
    <div v-if="erroArquivo" class="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700" data-erro-arquivo>
      <span class="min-w-0 flex-1">{{ erroArquivo }}</span>
      <button type="button" class="shrink-0 rounded p-0.5 hover:bg-red-100" title="Fechar" aria-label="Fechar" @click="erroArquivo = null"><X class="h-4 w-4" /></button>
    </div>
    <p v-if="cortado" class="text-xs text-muted-foreground" data-cortado>
      A lista mostra os {{ LIMITE.toLocaleString('pt-BR') }} pedidos mais novos do período: escolha um período menor para ver todos.
    </p>

    <!-- Tabela. M-241 (02/12/2026): no padrão do tema (.tabela-padrao, globals.css). M-807: uma linha
         de títulos só (sem a linha de grupos), nas colunas e na ordem do Layout; a caixinha no título
         marca todos os pedidos filtrados. -->
    <div class="overflow-x-auto rounded border-[0.75px]">
      <table class="tabela-padrao min-w-[1000px] w-full text-sm">
        <thead>
          <tr>
            <th v-if="canEdit" class="px-3 py-2">
              <input
                type="checkbox"
                class="accent-primary"
                :checked="allFilteredSelected"
                :disabled="!selecionaveis.length"
                title="Marcar todos os pedidos filtrados"
                data-marcar-todos
                @change="toggleAll"
              />
            </th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="whitespace-nowrap px-3 py-2"
              :data-th="c.chave"
              v-bind="ordens[c.grupo].cabecalho(c.chave)"
              :title="c.chave === 'data' ? (porData === 'envio' ? 'Dia do envio' : 'Dia da compra') : undefined"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !rows.length">
            <td :colspan="colunasVisiveis.length + (canEdit ? 1 : 0)" class="px-3 py-8 text-center text-muted-foreground">
              <Loader2 class="mx-auto h-5 w-5 animate-spin" />
            </td>
          </tr>
          <tr v-else-if="!filteredRows.length">
            <td :colspan="colunasVisiveis.length + (canEdit ? 1 : 0)" class="px-3 py-8 text-center text-muted-foreground" data-vazio>
              {{ rows.length
                ? 'Nenhum pedido com esses filtros.'
                : 'Nenhum pedido. As contas precisam ter um cadastro de NF (Faturador/Etiqueta/Impressão) atribuído na tela Contas.' }}
            </td>
          </tr>
          <tr v-for="r in pagedRows" :key="r.pedido_bling" :data-pedido="r.pedido_bling">
            <td v-if="canEdit" class="px-3 py-2">
              <input
                v-if="!r.soNotas"
                type="checkbox"
                class="accent-primary"
                :checked="selected.has(r.pedido_bling)"
                @change="toggle(r.pedido_bling)"
              />
            </td>
            <td v-for="c in colunasVisiveis" :key="c.chave" class="px-3 py-2" :data-col="c.chave" v-bind="c.chave === 'faturamento' ? { 'data-celula-faturamento': '' } : {}">
              <template v-if="c.chave === 'data'"><span class="whitespace-nowrap">{{ fmtData(dataDaLinha(r)) }}</span></template>
              <template v-else-if="c.chave === 'pedido_marketplace'">
                <!-- M-1084: o nº da plataforma (sem ele, o nº que o pedido já tem); sem símbolo, a
                     tabela tem a coluna Plataforma. -->
                <span class="whitespace-nowrap">{{ r.pedido_marketplace || r.pedido_bling }}</span>
                <!-- O pedido está cancelado e a nota pode não estar (igual à Notas fiscais). -->
                <span
                  v-if="conferirCancelado(r)"
                  class="mx-auto mt-0.5 block w-fit whitespace-nowrap rounded bg-red-100 px-1 text-[10px] font-semibold leading-4 text-red-700"
                  title="O pedido está cancelado. O DaVinci não sabe se a NF também foi cancelada: confira na SEFAZ."
                  data-pedido-cancelado
                >Pedido cancelado — conferir NF</span>
              </template>
              <template v-else-if="c.chave === 'plataforma'"><span class="whitespace-nowrap">{{ r.plataforma || '—' }}</span></template>
              <template v-else-if="c.chave === 'conta'"><span class="whitespace-nowrap">{{ r.conta || '—' }}</span></template>
              <template v-else-if="c.chave === 'sku'">
                <span class="mx-auto line-clamp-2 block min-w-[90px] max-w-[160px] break-words" :title="r.sku || undefined">{{ r.sku || '—' }}</span>
              </template>
              <template v-else-if="c.chave === 'produto'">
                <span class="mx-auto line-clamp-2 block min-w-[200px] max-w-[260px]" :title="r.produto || undefined">{{ r.produto || '—' }}</span>
              </template>
              <template v-else-if="c.chave === 'valor'"><span class="whitespace-nowrap tabular-nums">{{ brl(r.valor) }}</span></template>
              <template v-else-if="c.chave === 'faturamento'">
                <span v-if="r.soNotas" class="text-muted-foreground" title="Pedido que só a Logística › Notas fiscais mostra (a conta não tem cadastro de NF)">—</span>
                <template v-else>
                  <span
                    class="whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium"
                    :class="badgeClass(statusFaturamento(r))"
                    :title="tituloFaturamento(r)"
                    data-selo-faturamento
                  >{{ badgeLabel(statusFaturamento(r)) }}</span>
                  <!-- M-303: o que falta (e "Abrir produto"). w-0 + min-w-full: quebra dentro da largura
                       da coluna, sem alargar a tabela. NuxtLink (um <a href> comum): o clique troca de
                       página DENTRO do DaVinci, sem recarregar; Ctrl+clique abre outra aba. -->
                  <div
                    v-if="bloqueioDe(r)"
                    class="mt-[3px] w-0 min-w-full whitespace-normal text-center text-[11px] leading-[14px]"
                    :class="bloqueioDe(r)?.modo === 'ativo' ? 'text-foreground' : 'text-[rgb(107,114,128)]'"
                    data-bloqueio
                  >{{ bloqueioDe(r)?.texto }}<template v-if="linkProduto(r)"> · <NuxtLink :to="linkProduto(r) || ''" class="whitespace-nowrap font-medium text-primary no-underline" data-abrir-produto>Abrir produto</NuxtLink></template></div>
                </template>
              </template>
              <template v-else-if="nfDe(r, c.chave)">
                <template v-if="c.chave.endsWith('_emitente')">
                  <span class="mx-auto line-clamp-2 block min-w-[170px] max-w-[220px]" :title="nfDe(r, c.chave)!.emitente || undefined">{{ nfDe(r, c.chave)!.emitente || 'conta sem nome' }}</span>
                </template>
                <template v-else-if="c.chave.endsWith('_numero')">
                  <span class="whitespace-nowrap">{{ nfDe(r, c.chave)!.numero || '—' }}<span
                    v-if="nfDe(r, c.chave)!.via === 'cpf'"
                    class="text-amber-600"
                    title="Nota casada pelo CPF do destinatário + data (o pedido do marketplace não estava na nota)"
                    data-por-cpf
                  > · por CPF</span></span>
                </template>
                <template v-else-if="c.chave.endsWith('_cnpj')"><span class="whitespace-nowrap tabular-nums">{{ fmtCnpj(nfDe(r, c.chave)!.cnpj) }}</span></template>
                <template v-else-if="c.chave.endsWith('_valor')"><span class="whitespace-nowrap tabular-nums">{{ brl(nfDe(r, c.chave)!.valor) }}</span></template>
                <template v-else-if="c.chave.endsWith('_arquivos')">
                  <!-- XML sempre; PDF (a DANFE desenhada do XML guardado no DaVinci) só com o XML guardado. -->
                  <div class="inline-flex items-center gap-1 whitespace-nowrap">
                    <button
                      type="button"
                      class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                      :disabled="baixandoArq(nfDe(r, c.chave)!, 'xml')"
                      title="Baixar o XML da nota"
                      data-botao-xml
                      @click="baixar(nfDe(r, c.chave)!, 'xml')"
                    >
                      <Loader2 v-if="baixandoArq(nfDe(r, c.chave)!, 'xml')" class="size-3 animate-spin" />
                      <FileDown v-else class="size-3" />
                      XML
                    </button>
                    <button
                      v-if="nfDe(r, c.chave)!.xml_guardado"
                      type="button"
                      class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                      :disabled="baixandoArq(nfDe(r, c.chave)!, 'pdf')"
                      title="Baixar a DANFE (PDF) desenhada do XML guardado no DaVinci"
                      data-botao-pdf
                      @click="baixar(nfDe(r, c.chave)!, 'pdf')"
                    >
                      <Loader2 v-if="baixandoArq(nfDe(r, c.chave)!, 'pdf')" class="size-3 animate-spin" />
                      <FileText v-else class="size-3" />
                      PDF
                    </button>
                  </div>
                </template>
              </template>
              <span v-else class="text-muted-foreground">—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Paginação -->
    <div v-if="filteredRows.length > PAGE_SIZE" class="flex items-center justify-center gap-2">
      <button
        class="inline-flex items-center rounded-md border px-2 py-1 text-sm hover:bg-muted disabled:opacity-50"
        :disabled="page <= 1"
        @click="goToPage(page - 1)"
      >
        <ChevronLeft class="h-4 w-4" />
      </button>
      <span class="text-sm text-muted-foreground">Página {{ page }} de {{ totalPages }}</span>
      <button
        class="inline-flex items-center rounded-md border px-2 py-1 text-sm hover:bg-muted disabled:opacity-50"
        :disabled="page >= totalPages"
        @click="goToPage(page + 1)"
      >
        <ChevronRight class="h-4 w-4" />
      </button>
    </div>

    <!-- Modal: Conferir frete (Melhor Envio) -->
    <div
      v-if="confereOpen"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      @click.self="confereOpen = false"
    >
      <div class="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg bg-background p-4 shadow-lg">
        <div class="mb-3 flex items-center justify-between">
          <h2 class="text-lg font-semibold">Conferir frete (Melhor Envio)</h2>
          <button class="rounded p-1 hover:bg-muted" @click="confereOpen = false">
            <X class="h-4 w-4" />
          </button>
        </div>
        <p class="mb-3 text-xs text-muted-foreground">
          Impressão "próprio" (Amazon): cota a etiqueta e vê se a menor opção cabe no frete projetado da tela Vendas. Só consulta — não compra.
        </p>

        <!-- Puxar do pedido: prefill de CEP destino, caixas e frete projetado -->
        <div class="mb-3 rounded-md border bg-muted/30 p-3">
          <label class="text-sm font-medium">Puxar do pedido</label>
          <div class="mt-1 flex items-center gap-2">
            <input
              v-model="pedidoAuto"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              placeholder="Nº do pedido na plataforma"
              @keyup.enter="prefillDoPedido"
            />
            <button
              class="inline-flex shrink-0 items-center gap-1 rounded-md border px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
              :disabled="prefilling || cotandoPedido || !pedidoAuto.trim()"
              @click="prefillDoPedido"
            >
              <Loader2 v-if="prefilling" class="h-4 w-4 animate-spin" />
              <FileDown v-else class="h-4 w-4" />
              Puxar
            </button>
            <button
              class="inline-flex shrink-0 items-center gap-1 rounded-md bg-primary px-3 py-1.5 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
              :disabled="prefilling || cotandoPedido || !pedidoAuto.trim()"
              @click="cotarDoPedido"
            >
              <Loader2 v-if="cotandoPedido" class="h-4 w-4 animate-spin" />
              <Truck v-else class="h-4 w-4" />
              Cotar
            </button>
          </div>
          <p class="mt-1 text-xs text-muted-foreground">
            "Cotar" puxa e cota o frete do pedido de uma vez; "Puxar" só preenche pra você revisar antes.
          </p>
          <div v-if="autoInfo" class="mt-2 text-xs text-muted-foreground">
            <span v-if="autoInfo.plataforma">{{ autoInfo.plataforma }}</span>
            <span v-if="autoInfo.conta"> · {{ autoInfo.conta }}</span>
            <span v-if="autoInfo.nome"> · {{ autoInfo.nome }}</span>
          </div>
          <div v-if="autoProdutos.length > 1" class="mt-1 text-xs text-emerald-700">
            {{ autoProdutos.length }} caixas do pedido serão cotadas (a caixa abaixo mostra a 1ª).
          </div>
          <ul v-if="autoAvisos.length" class="mt-2 space-y-1">
            <li v-for="(a, i) in autoAvisos" :key="i" class="text-xs text-amber-700">• {{ a }}</li>
          </ul>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <label class="text-sm">
            CEP origem
            <input v-model="confere.from_cep" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" placeholder="13400-000" />
          </label>
          <label class="text-sm">
            CEP destino
            <input v-model="confere.to_cep" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" placeholder="01310-100" />
          </label>
          <label class="text-sm">
            Largura (cm)
            <input v-model="confere.width" type="number" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" @input="onBoxEdit" />
          </label>
          <label class="text-sm">
            Altura (cm)
            <input v-model="confere.height" type="number" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" @input="onBoxEdit" />
          </label>
          <label class="text-sm">
            Comprimento (cm)
            <input v-model="confere.length" type="number" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" @input="onBoxEdit" />
          </label>
          <label class="text-sm">
            Peso (kg)
            <input v-model="confere.weight" type="number" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" @input="onBoxEdit" />
          </label>
          <label class="text-sm">
            Valor segurado (R$)
            <input v-model="confere.insurance_value" type="number" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" @input="onBoxEdit" />
          </label>
          <label class="text-sm">
            Frete projetado (R$)
            <input v-model="confere.frete_projetado" class="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm" placeholder="opcional" />
          </label>
        </div>

        <button
          class="mt-3 inline-flex items-center gap-1 rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          :disabled="conferindo || !confere.from_cep || !confere.to_cep"
          @click="conferirFrete"
        >
          <Loader2 v-if="conferindo" class="h-4 w-4 animate-spin" />
          <Truck v-else class="h-4 w-4" />
          Cotar
        </button>

        <div v-if="confereErro" class="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {{ confereErro }}
        </div>

        <div v-if="confereRes" class="mt-3 space-y-2">
          <div
            class="rounded-md px-3 py-2 text-sm font-medium"
            :class="confereRes.libera ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700'"
          >
            {{ confereRes.libera ? 'LIBERA' : 'NÃO LIBERA' }} — {{ CONFERE_MOTIVO[confereRes.motivo] || confereRes.motivo }}
          </div>
          <div class="grid grid-cols-2 gap-2 text-sm">
            <div>Menor frete: <strong>{{ fmtBrl(confereRes.menor_frete) }}</strong></div>
            <div>Projetado: <strong>{{ fmtBrl(confereRes.frete_projetado) }}</strong></div>
            <div v-if="confereRes.servico_escolhido">Serviço: {{ confereRes.empresa_escolhida }} {{ confereRes.servico_escolhido }}</div>
            <div v-if="confereRes.prazo_dias != null">Prazo: {{ confereRes.prazo_dias }} dia(s)</div>
            <div v-if="confereRes.diferenca != null">Folga: <strong>{{ fmtBrl(confereRes.diferenca) }}</strong></div>
          </div>
          <!-- M-241 (02/12/2026): as cotações no padrão do tema (.tabela-padrao), moldura única. -->
          <div v-if="confereRes.cotacoes.length" class="overflow-x-auto rounded border-[0.75px]">
            <table class="tabela-padrao w-full text-xs">
              <thead>
                <tr>
                  <th class="px-2 py-1">Transportadora</th>
                  <th class="px-2 py-1">Preço</th>
                  <th class="px-2 py-1">Prazo</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(c, i) in confereRes.cotacoes" :key="i">
                  <td class="px-2 py-1">{{ c.empresa }} {{ c.servico_nome }}</td>
                  <td class="px-2 py-1">{{ c.erro ? '—' : fmtBrl(c.preco) }}</td>
                  <td class="px-2 py-1">{{ c.erro ? c.erro : (c.prazo_dias != null ? `${c.prazo_dias}d` : '—') }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
