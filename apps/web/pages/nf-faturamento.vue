<script setup lang="ts">
import { TABS_NF } from '~/lib/navGroups'
import { computed, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, FileDown, Loader2, RefreshCw, Send, Truck, X } from 'lucide-vue-next'

definePageMeta({
  middleware: ['permission'],
  permission: { resource: 'nf_faturamento', action: 'view' },
})

const { api, url } = useApi()
const toasts = useToasts()
const canEdit = useCan('nf_faturamento', 'edit')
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
  conta: string | null
  status_bling: string | null
  status_faturamento: string
  erro_faturamento: string | null
  status_etiqueta: string
  erro_etiqueta: string | null
  status_impressao: string
  erro_impressao: string | null
  bloqueio?: Bloqueio | null
}

// "Abrir produto" leva ao Estoque já no produto (/erp-produtos?sku=…). Ligado desde a M-304 (a moldura
// do ERP, components/ErpTelas.vue, lê o ?sku= e abre o cadastro); só para quem abre o Estoque
// (administrador com o ERP completo, como em pages/erp-produtos.vue).
const ABRIR_PRODUTO_NA_TELA = true
const podeAbrirProduto = computed(
  () => ABRIR_PRODUTO_NA_TELA && auth.user?.role === 'admin' && auth.user?.erp === true,
)

// O bloqueio que a linha mostra: só em pedido "pendente" no faturamento e só nos modos conhecidos.
function bloqueioDe(r: Row): Bloqueio | null {
  const b = r.bloqueio
  if (!b || (b.modo !== 'ativo' && b.modo !== 'observar')) return null
  if ((r.status_faturamento || '').toLowerCase() !== 'pendente') return null
  if (typeof b.texto !== 'string' || !b.texto.trim()) return null
  return b
}
function statusFaturamento(r: Row): string {
  return bloqueioDe(r)?.modo === 'ativo' ? 'bloqueado' : r.status_faturamento
}
function linkProduto(r: Row): string | null {
  const sku = bloqueioDe(r)?.skus?.[0]
  if (!podeAbrirProduto.value || !sku) return null
  return `/erp-produtos?sku=${encodeURIComponent(sku)}`
}

const rows = ref<Row[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const dias = ref(7)

async function load() {
  loading.value = true
  error.value = null
  try {
    rows.value = await api<Row[]>(`/api/nf-cadastro/faturamento?dias=${dias.value}&limit=2000`)
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'Erro ao carregar'
  } finally {
    loading.value = false
  }
}
load()
watch(dias, () => load())

// -- Filtros client-side ----------------------------------------------------
const search = ref('')
const plataformaFilter = ref('')
const contaFilter = ref('')

const plataformas = computed(() =>
  Array.from(new Set(rows.value.map((r) => r.plataforma).filter((x): x is string => !!x))).sort(),
)
const contas = computed(() =>
  Array.from(new Set(rows.value.map((r) => r.conta).filter((x): x is string => !!x))).sort(),
)

const filteredRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  return rows.value.filter((r) => {
    if (plataformaFilter.value && r.plataforma !== plataformaFilter.value) return false
    if (contaFilter.value && r.conta !== contaFilter.value) return false
    if (q) {
      const hay = [
        r.pedido_bling,
        r.pedido_marketplace,
        r.plataforma,
        r.conta,
        r.status_bling,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

function limparFiltros() {
  search.value = ''
  plataformaFilter.value = ''
  contaFilter.value = ''
}

// M-303: depois do "N de N", sobre todas as linhas carregadas (não segue os filtros):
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

const allFilteredSelected = computed(
  () => filteredRows.value.length > 0 && filteredRows.value.every((r) => selected.value.has(r.pedido_bling)),
)
function toggleAll() {
  const s = new Set(selected.value)
  if (allFilteredSelected.value) {
    for (const r of filteredRows.value) s.delete(r.pedido_bling)
  } else {
    for (const r of filteredRows.value) s.add(r.pedido_bling)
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
        lines: avisos.map((d) => `${d.numero}: ${d.motivo}`),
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
        detalhe.map((d) => `${d.numero}: ${d.motivo}`),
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
  if (!confirm(`Enfileirar a importação de ${numeros.length} pedido(s)? A marionete vai importar no destino (Bling/Upseller) de cada faturador.`)) {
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
        res.pulados.map((d) => `${d.numero}: ${d.motivo}`),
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
      ? 'Pedido não encontrado no Bling'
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
      ? 'Pedido não encontrado no Bling'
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
watch([search, plataformaFilter, contaFilter, dias], () => {
  page.value = 1
})

// -- Helpers ----------------------------------------------------------------
function fmtData(d: string | null): string {
  if (!d) return '—'
  const [y, m, dd] = d.slice(0, 10).split('-')
  return `${dd}/${m}/${y}`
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
    <RouteTabs :tabs="TABS_NF" />
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <!-- M-241 (02/12/2026): título da tela 22px/600, −0,55px (como o PageHeader). -->
        <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Painel de Faturamento (NF)</h1>
        <p class="text-sm text-muted-foreground">
          Status por etapa (faturamento → etiqueta → impressão) dos pedidos das contas com cadastro de NF.
        </p>
      </div>
      <div class="flex items-center gap-2">
        <label class="text-sm text-muted-foreground">Janela</label>
        <select v-model.number="dias" class="rounded-md border bg-background px-2 py-1.5 text-sm">
          <option :value="1">Hoje</option>
          <option :value="3">3 dias</option>
          <option :value="7">7 dias</option>
          <option :value="15">15 dias</option>
          <option :value="30">30 dias</option>
          <option :value="60">60 dias</option>
          <option :value="90">90 dias</option>
        </select>
        <button
          class="inline-flex items-center gap-1 rounded-md border px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
          :disabled="loading"
          @click="load"
        >
          <RefreshCw class="h-4 w-4" :class="loading ? 'animate-spin' : ''" />
          Recarregar
        </button>
        <button
          v-if="canEdit"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          :disabled="gerando || !selected.size"
          @click="gerarPlanilha"
        >
          <FileDown v-if="!gerando" class="h-4 w-4" />
          <Loader2 v-else class="h-4 w-4 animate-spin" />
          Gerar planilha{{ selected.size ? ` (${selected.size})` : '' }}
        </button>
        <button
          v-if="canEdit"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          :disabled="enfileirando || !selected.size"
          @click="enfileirar"
        >
          <Send v-if="!enfileirando" class="h-4 w-4" />
          <Loader2 v-else class="h-4 w-4 animate-spin" />
          Enfileirar{{ selected.size ? ` (${selected.size})` : '' }}
        </button>
        <button
          v-if="canEdit"
          class="inline-flex items-center gap-1 rounded-md border px-3 py-1.5 text-sm hover:bg-muted"
          @click="abrirConfere"
        >
          <Truck class="h-4 w-4" />
          Conferir frete
        </button>
      </div>
    </div>

    <!-- Filtros -->
    <div class="flex flex-wrap items-center gap-2">
      <input
        v-model="search"
        type="text"
        placeholder="Buscar pedido, conta, status…"
        class="w-64 rounded-md border bg-background px-2 py-1.5 text-sm"
      />
      <select v-model="plataformaFilter" class="rounded-md border bg-background px-2 py-1.5 text-sm">
        <option value="">Todas as plataformas</option>
        <option v-for="p in plataformas" :key="p" :value="p">{{ p }}</option>
      </select>
      <select v-model="contaFilter" class="rounded-md border bg-background px-2 py-1.5 text-sm">
        <option value="">Todas as contas</option>
        <option v-for="c in contas" :key="c" :value="c">{{ c }}</option>
      </select>
      <button
        v-if="search || plataformaFilter || contaFilter"
        class="inline-flex items-center gap-1 rounded-md border px-2 py-1.5 text-sm hover:bg-muted"
        @click="limparFiltros"
      >
        <X class="h-4 w-4" /> Limpar
      </button>
      <span class="text-sm text-muted-foreground" data-contador>
        {{ filteredRows.length }} de {{ rows.length }}{{ contadorBloqueio }}
      </span>
    </div>

    <!-- M-303 (02/12/2026): os pedidos que o Enfileirar ou o Gerar planilha deixaram de fora por falta
         de DUIMP ou NCM no produto. Fica até fechar no "×". -->
    <div
      v-if="faixa"
      class="flex items-start gap-2 rounded-lg border border-[rgb(254,202,202)] bg-[rgb(254,242,242)] px-3 py-2 text-[13px] leading-[18px] text-[rgb(153,27,27)]"
      role="alert"
      data-faixa-bloqueio
    >
      <p class="min-w-0 flex-1" data-faixa-texto>{{ faixaTitulo }} <template v-for="(p, i) in faixaItens" :key="i">{{ i ? '; ' : '' }}<strong>{{ p.numero }}</strong>: {{ semPontoFinal(p.motivo) }}</template>{{ faixaFim }}</p>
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

    <div v-if="error" class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
      {{ error }}
    </div>

    <!-- Tabela. M-241 (02/12/2026): no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro (a Data
         também: é data) e à esquerda só a caixinha, só o traço horizontal; uma moldura só, a de
         fora (0,75px, raio 4px); caixinhas na cor do tema (accent-primary). Saíram o fundo, o
         negrito, o traço e o hover próprios, que venciam os comuns. Os selos das etapas ficam. -->
    <div class="overflow-x-auto rounded border-[0.75px]">
      <table class="tabela-padrao min-w-[1000px] w-full text-sm">
        <thead>
          <tr>
            <th v-if="canEdit" class="px-3 py-2">
              <input
                type="checkbox"
                class="accent-primary"
                :checked="allFilteredSelected"
                :disabled="!filteredRows.length"
                @change="toggleAll"
              />
            </th>
            <th class="px-3 py-2 text-center">Data</th>
            <th class="px-3 py-2">Pedido Bling</th>
            <th class="px-3 py-2">Pedido Marketplace</th>
            <th class="px-3 py-2">Plataforma</th>
            <th class="px-3 py-2">Conta</th>
            <th class="px-3 py-2">Status Bling</th>
            <th class="px-3 py-2">Faturamento</th>
            <th class="px-3 py-2">Etiqueta</th>
            <th class="px-3 py-2">Impressão</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td :colspan="canEdit ? 10 : 9" class="px-3 py-8 text-center text-muted-foreground">
              <Loader2 class="mx-auto h-5 w-5 animate-spin" />
            </td>
          </tr>
          <tr v-else-if="!filteredRows.length">
            <td :colspan="canEdit ? 10 : 9" class="px-3 py-8 text-center text-muted-foreground">
              Nenhum pedido. As contas precisam ter um cadastro de NF (Faturador/Etiqueta/Impressão) atribuído na tela Contas.
            </td>
          </tr>
          <tr v-for="r in pagedRows" :key="r.pedido_bling">
            <td v-if="canEdit" class="px-3 py-2">
              <input
                type="checkbox"
                class="accent-primary"
                :checked="selected.has(r.pedido_bling)"
                @change="toggle(r.pedido_bling)"
              />
            </td>
            <td class="whitespace-nowrap px-3 py-2 text-center">{{ fmtData(r.data) }}</td>
            <td class="whitespace-nowrap px-3 py-2">{{ r.pedido_bling }}</td>
            <td class="whitespace-nowrap px-3 py-2">{{ r.pedido_marketplace || '—' }}</td>
            <td class="whitespace-nowrap px-3 py-2">{{ r.plataforma || '—' }}</td>
            <td class="whitespace-nowrap px-3 py-2">{{ r.conta || '—' }}</td>
            <td class="whitespace-nowrap px-3 py-2">{{ r.status_bling || '—' }}</td>
            <td class="whitespace-nowrap px-3 py-2" data-celula-faturamento>
              <span
                class="rounded px-2 py-0.5 text-xs font-medium"
                :class="badgeClass(statusFaturamento(r))"
                :title="r.erro_faturamento || ''"
                data-selo-faturamento
              >{{ badgeLabel(statusFaturamento(r)) }}</span>
              <!-- M-303: o que falta (e "Abrir produto"). w-0 + min-w-full: quebra dentro da largura
                   da coluna, sem alargar a tabela. NuxtLink (um <a href> comum): o clique troca de
                   página DENTRO do DaVinci, sem recarregar — os quadros do ERP (Estoque, Pedidos 2)
                   continuam vivos e a trava do cadastro não salvo vale; Ctrl+clique abre outra aba. -->
              <div
                v-if="bloqueioDe(r)"
                class="mt-[3px] w-0 min-w-full whitespace-normal text-center text-[11px] leading-[14px]"
                :class="bloqueioDe(r)?.modo === 'ativo' ? 'text-foreground' : 'text-[rgb(107,114,128)]'"
                data-bloqueio
              >{{ bloqueioDe(r)?.texto }}<template v-if="linkProduto(r)"> · <NuxtLink :to="linkProduto(r) || ''" class="whitespace-nowrap font-medium text-primary no-underline" data-abrir-produto>Abrir produto</NuxtLink></template></div>
            </td>
            <td class="whitespace-nowrap px-3 py-2">
              <span
                class="rounded px-2 py-0.5 text-xs font-medium"
                :class="badgeClass(r.status_etiqueta)"
                :title="r.erro_etiqueta || ''"
              >{{ badgeLabel(r.status_etiqueta) }}</span>
            </td>
            <td class="whitespace-nowrap px-3 py-2">
              <span
                class="rounded px-2 py-0.5 text-xs font-medium"
                :class="badgeClass(r.status_impressao)"
                :title="r.erro_impressao || ''"
              >{{ badgeLabel(r.status_impressao) }}</span>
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
          Impressão "próprio" (Amazon): cota a etiqueta e vê se a menor opção cabe no frete projetado da Tabela de Preços. Só consulta — não compra.
        </p>

        <!-- Puxar do pedido: prefill de CEP destino, caixas e frete projetado -->
        <div class="mb-3 rounded-md border bg-muted/30 p-3">
          <label class="text-sm font-medium">Puxar do pedido</label>
          <div class="mt-1 flex items-center gap-2">
            <input
              v-model="pedidoAuto"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              placeholder="Nº do pedido no Bling"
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
