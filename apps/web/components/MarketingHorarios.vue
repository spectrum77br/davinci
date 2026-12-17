<script lang="ts">
// A fila de gravação é do arquivo, não da tela montada: quem clica nas horas, sai do Horário
// e volta logo só lê o servidor depois desses cliques salvos (M-425; sem isso, o clique
// seguinte apagava as horas que ainda estavam indo).
let fila: Promise<unknown> = Promise.resolve()
</script>

<script setup lang="ts">
/**
 * Conferência › Horário (08/10/2026; M-428, 04/12/2026): à esquerda, as contas com
 * tabela em Tabela de Preços › Contas, com os centros de custo e o último saldo de
 * Ads; à direita, o mapa 7×24 da conta escolhida, pintado pelo ACOS dos últimos 30
 * dias, onde cada clique liga ou desliga aquela hora. Conta sem horário no DaVinci:
 * o mapa só com "—".
 *
 * Na Shopee quem liga e desliga os anúncios de verdade é o robô do Mac, que segue
 * ESTE mapa (lê GET /api/marketing/agent/horarios de 5 em 5 min). A agenda própria do
 * DaVinci não age na Shopee (reconcile.py): seria um segundo robô brigando com ele.
 *
 * Rotas: as contas em /horarios?platform=, as janelas em /schedules/{id} (GET; PUT com
 * a lista inteira, só com marketing:edit) e as cores em /schedules/{id}/heatmap.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertTriangle, Loader2 } from 'lucide-vue-next'
import { apiErrMsg } from '~/lib/apiError'

type PlataformaHorario = 'shopee' | 'ml' | 'amazon' | 'tiktok'
const props = defineProps<{
  plataforma: PlataformaHorario
  /** Os centros marcados no Layout; [] = nenhum; sem a prop = todos. M-1001: casa pelo id da raiz
   *  quando a Tabela de Preços o tem (/api/segments) e, sem ele, pelo nome (como a aba Conferência). */
  centros?: { nome: string; segmentId?: string }[]
}>()
// Quantas contas estão à vista (null = ainda lendo).
const emit = defineEmits<{ contas: [total: number | null] }>()

type Conta = {
  // O account_id das rotas /schedules; null = conta sem horário.
  horario_id: string | null
  nome: string
  centros: { id: string; nome: string }[]
  // O último saldo de Ads lido; null = sem leitura.
  saldo: number | null
}
type Schedule = {
  id: string
  account_id: string
  day_of_week: number
  start_hour: number
  end_hour: number
}
type Bloco = { day_of_week: number; start_hour: number; end_hour: number }
type HeatmapCell = {
  spend: number
  revenue: number
  impressions: number
  acos: number | null
}
type Heatmap = {
  acos_target: number
  cells: Record<string, HeatmapCell>
}

const { api } = useApi()
const toasts = useToasts()
// O PUT das janelas pede marketing:edit (routers/marketing.py): quem só vê,
// vê o mapa sem conseguir clicar.
const canEdit = useCan('marketing', 'edit')
const route = useRoute()
const router = useRouter()

const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']

// ---------- contas

const contas = ref<Conta[] | null>(null)
const erroContas = ref<string | null>(null)
const mesmoNome = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }) === 0
const marcado = (x: { id: string; nome: string }) =>
  props.centros?.some((m) => (m.segmentId ? m.segmentId === x.id : mesmoNome(m.nome, x.nome)))
const linhas = computed(() => (contas.value ?? []).filter((c) => !props.centros || c.centros.some(marcado)))
const total = computed(() => contas.value && linhas.value.length)
watch(total, (n) => emit('contas', n), { immediate: true })

// A conta escolhida em cada plataforma, enquanto a sessão durar (memória do Nuxt,
// nada no navegador).
const escolhidas = useState<Partial<Record<PlataformaHorario, string>>>('marketing:horarios-conta', () => ({}))
const chave = (c: Conta) => c.horario_id ?? c.nome
const conta = computed(() =>
  linhas.value.find((c) => chave(c) === escolhidas.value[props.plataforma]) ?? linhas.value[0] ?? null)
const contaId = computed(() => conta.value?.horario_id ?? null)

/** O link (?horario=) leva a conta que está na tela: é nela que o F5 abre. */
function escreverLink() {
  if (conta.value) void router.replace({ query: { ...route.query, horario: chave(conta.value) } })
}
/** A conta fica lembrada e vai para o link. */
function escolherConta(c: Conta) {
  escolhidas.value = { ...escolhidas.value, [props.plataforma]: chave(c) }
  escreverLink()
}
// O Layout escondeu a escolhida (ou a trouxe de volta).
watch(() => props.centros, () => {
  if (route.query.horario) escreverLink()
})

// Trocou de plataforma no meio da leitura: a lista velha não escreve na tela.
let geracaoContas = 0
async function lerContas() {
  const minha = ++geracaoContas
  erroContas.value = null
  try {
    const r = await api<{ contas: Conta[] }>(`/api/marketing/horarios?platform=${props.plataforma}`)
    if (minha !== geracaoContas) return
    contas.value = r.contas
    // Abre na conta do link (F5); sem ela, na última escolhida nesta plataforma.
    const achar = (k: unknown) => r.contas.find((c) => chave(c) === k)
    const aberta = achar(route.query.horario) ?? achar(escolhidas.value[props.plataforma])
    if (aberta) escolherConta(aberta)
  } catch (e: any) {
    if (minha !== geracaoContas) return
    // Releitura que falhou: a lista que está na tela continua valendo.
    if (contas.value) toasts.error('Não consegui atualizar as contas', apiErrMsg(e))
    else erroContas.value = apiErrMsg(e)
  }
}

/** O Atualizar: relê as contas e o mapa aberto. */
function ler() {
  void carregarMapa()
  return lerContas()
}
defineExpose({ ler })

function fmtMoney(v: number | null | undefined): string {
  if (v == null) return '—'
  return v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
function corSaldo(v: number | null): string {
  return v === 0 ? 'text-red-600 dark:text-red-400' : 'text-foreground'
}

// ---------- mapa da conta escolhida (janelas + ACOS por hora)

const schedules = ref<Schedule[]>([])
const heatmap = ref<Heatmap | null>(null)
// A conta cujo mapa está na tela: trocou de conta, o mapa da outra não aparece
// com o nome desta enquanto a nova não chega. Enquanto relê fica null: a grade
// vira esqueleto e ninguém clica em cima de um mapa que pode estar velho.
const mapaDe = ref<string | null>(null)
const erroMapa = ref<string | null>(null)
let geracaoMapa = 0

// Cliques rápidos: a tela muda na hora e os PUTs saem um atrás do outro, cada
// um com a lista inteira daquele momento — o último a chegar no servidor é o
// do último clique (a aba antiga mandava em paralelo e podia perder um clique).
// A `fila` fica no <script> de cima.
let ultimoClique = 0
// PUTs que falharam, por conta. Os cliques que esperavam na fila atrás de um que
// falhou foram montados em cima da hora que não salvou (salvariam ela assim
// mesmo): não saem, a tela relê o servidor e a pessoa clica de novo.
const falhasPorConta = new Map<string, number>()
const salvando = ref(0)

async function carregarMapa() {
  const id = contaId.value
  const minha = ++geracaoMapa
  erroMapa.value = null
  mapaDe.value = null
  if (!id) {
    schedules.value = []
    heatmap.value = null
    return
  }
  try {
    // Primeiro os PUTs que ainda estão na fila: um GET que saísse antes leria o
    // servidor de antes do clique e, chegando depois, apagaria o clique da tela.
    await fila
    if (minha !== geracaoMapa) return
    const [s, h] = await Promise.all([
      api<Schedule[]>(`/api/marketing/schedules/${id}`),
      api<Heatmap>(`/api/marketing/schedules/${id}/heatmap`),
    ])
    if (minha !== geracaoMapa) return
    schedules.value = Array.isArray(s) ? s : []
    heatmap.value = h && typeof h === 'object' ? { acos_target: h.acos_target, cells: h.cells ?? {} } : null
    mapaDe.value = id
  } catch (e: any) {
    if (minha !== geracaoMapa) return
    erroMapa.value = apiErrMsg(e)
  }
}

const mapaPronto = computed(() => !!contaId.value && mapaDe.value === contaId.value)

// Mesma leitura da aba antiga (e do agente, services/marketing/agent.py):
// fim <= início é uma janela que vira a meia-noite.
const scheduleSet = computed(() => {
  const s = new Set<string>()
  if (!mapaPronto.value) return s
  for (const sch of schedules.value) {
    if (sch.end_hour <= sch.start_hour) {
      for (let h = sch.start_hour; h < 24; h++) s.add(`${sch.day_of_week}-${h}`)
      for (let h = 0; h < sch.end_hour; h++) s.add(`${sch.day_of_week}-${h}`)
    } else {
      for (let h = sch.start_hour; h < sch.end_hour; h++) s.add(`${sch.day_of_week}-${h}`)
    }
  }
  return s
})

const alvoAcos = computed(() => heatmap.value?.acos_target ?? 7)

// ---------- células: cor, dica e clique

// Classes por extenso pro Tailwind enxergar. Sem edição, a célula não muda no
// hover (não parece clicável).
const COR_CELULA = {
  desligado: 'bg-muted',
  semDados: 'bg-sky-400/60',
  bom: 'bg-emerald-500/80',
  medio: 'bg-amber-400/80',
  ruim: 'bg-red-500/80',
} as const
const HOVER_CELULA: Record<keyof typeof COR_CELULA, string> = {
  desligado: 'hover:bg-muted-foreground/30',
  semDados: 'hover:bg-sky-500/80',
  bom: 'hover:bg-emerald-500',
  medio: 'hover:bg-amber-500',
  ruim: 'hover:bg-red-600',
}

function tomCelula(dow: number, hour: number): keyof typeof COR_CELULA {
  if (!scheduleSet.value.has(`${dow}-${hour}`)) return 'desligado'
  const cell = heatmap.value?.cells[`${dow}-${hour}`]
  const target = alvoAcos.value
  if (!cell || cell.acos == null) return 'semDados'
  if (cell.acos < target) return 'bom'
  if (cell.acos < target * 1.5) return 'medio'
  return 'ruim'
}

function heatmapCellClass(dow: number, hour: number): string {
  const tom = tomCelula(dow, hour)
  return canEdit.value
    ? `${COR_CELULA[tom]} ${HOVER_CELULA[tom]} cursor-pointer`
    : `${COR_CELULA[tom]} cursor-default`
}

function heatmapTooltip(dow: number, hour: number): string {
  const cell = heatmap.value?.cells[`${dow}-${hour}`]
  const on = scheduleSet.value.has(`${dow}-${hour}`)
  const lines = [`${DIAS[dow]} ${hour}:00${on ? ' — ligado' : ' — desligado'}`]
  if (cell) {
    lines.push(`ACOS: ${cell.acos != null ? cell.acos.toFixed(1) + '%' : '—'}`)
    lines.push(`Gasto: ${fmtMoney(cell.spend)}`)
    lines.push(`Faturamento: ${fmtMoney(cell.revenue)}`)
    lines.push(`Impressões: ${(cell.impressions ?? 0).toLocaleString('pt-BR')}`)
  } else {
    lines.push('Sem dados nesse horário')
  }
  return lines.join('\n')
}

function toggleScheduleCell(dow: number, hour: number): Promise<void> {
  const id = contaId.value
  if (!canEdit.value || !id || !mapaPronto.value) return Promise.resolve()
  // A mesma conta da aba antiga: liga/desliga a célula e manda TODAS as horas
  // ligadas, uma janela de 1 h por célula.
  const key = `${dow}-${hour}`
  const set = new Set(scheduleSet.value)
  if (set.has(key)) set.delete(key)
  else set.add(key)
  const blocks: Bloco[] = []
  for (const cell of set) {
    const [d, h] = cell.split('-').map(Number)
    // 23h termina à meia-noite: fim 0 (fim <= início = vira a meia-noite, na
    // tela e no agente). A aba antiga mandava 24 e o servidor recusava (422,
    // ScheduleIn aceita 0–23): conta com 23h ligada não salvava mais nada.
    blocks.push({ day_of_week: d, start_hour: h, end_hour: (h + 1) % 24 })
  }
  schedules.value = blocks.map((b, i) => ({ id: `local-${i}`, account_id: id, ...b }))
  const meu = ++ultimoClique
  const falhas = falhasPorConta.get(id) ?? 0
  salvando.value++
  const envio = fila.then(async () => {
    // Um PUT desta conta falhou enquanto este esperava: não sai (null).
    if ((falhasPorConta.get(id) ?? 0) !== falhas) return null
    try {
      return await api<Schedule[]>(`/api/marketing/schedules/${id}`, {
        method: 'PUT',
        body: blocks,
      })
    } catch (e) {
      // Marca antes de a fila andar: o próximo da fila já enxerga a falha.
      falhasPorConta.set(id, falhas + 1)
      throw e
    }
  })
  fila = envio.catch(() => undefined)
  return envio.then(
    (r) => {
      // Só a resposta do último clique (na mesma conta) substitui a tela.
      if (meu === ultimoClique && contaId.value === id && Array.isArray(r)) schedules.value = r
    },
    (e: any) => {
      toasts.error('Não consegui salvar o horário', apiErrMsg(e))
      // A tela volta ao que está salvo no servidor (a releitura espera a fila).
      if (contaId.value === id) void carregarMapa()
    },
  ).finally(() => {
    salvando.value--
  })
}

// ---------- ciclo de vida

watch(contaId, () => {
  void carregarMapa()
})
watch(() => props.plataforma, () => {
  contas.value = null
  void lerContas()
})
onMounted(lerContas)
// Saiu da tela com a lista ainda vindo: a resposta atrasada não escreve o ?horario= no endereço.
onBeforeUnmount(() => {
  geracaoContas++
})
</script>

<template>
  <div class="min-w-0 space-y-4">
    <div
      v-if="erroContas"
      class="flex flex-wrap items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
    >
      <AlertTriangle class="size-4 shrink-0" />
      <span>Não consegui carregar as contas ({{ erroContas }}).</span>
      <button class="btn btn-xs" @click="lerContas">Tentar de novo</button>
    </div>

    <div v-else-if="!contas" class="space-y-1.5" aria-busy="true">
      <div v-for="i in 7" :key="i" class="h-6 animate-pulse rounded bg-muted/40" />
    </div>

    <div v-else class="flex flex-col gap-6 lg:flex-row lg:items-start">
      <div class="w-full shrink-0 overflow-hidden rounded border-[0.75px] lg:w-[420px]">
        <table class="tabela-padrao w-full table-fixed border-collapse text-xs" aria-label="Contas">
          <thead>
            <tr>
              <th class="px-2 py-2">Conta</th>
              <th class="w-[140px] px-2 py-2">Centro de custo</th>
              <th class="w-[110px] px-2 py-2">Saldo Ads</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!linhas.length">
              <td colspan="3" class="py-6 text-center text-muted-foreground">Nenhuma conta.</td>
            </tr>
            <tr
              v-for="c in linhas" :key="chave(c)"
              class="h-[34px] cursor-pointer"
              :class="c === conta && 'bg-[hsl(var(--tema-cabecalho))] font-semibold'"
              :aria-selected="c === conta"
              @click="escolherConta(c)"
            >
              <td class="px-2 py-1"><button type="button" class="text-left">{{ c.nome }}</button></td>
              <td class="px-2 py-1">{{ c.centros.map((x) => x.nome).join(', ') || '—' }}</td>
              <td class="whitespace-nowrap px-2 py-1 tabular-nums" :class="corSaldo(c.saldo)">{{ fmtMoney(c.saldo) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- o mapa da conta escolhida -->
      <div v-if="conta" class="min-w-0 flex-1 space-y-3">
        <div class="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <h3 class="text-sm font-semibold">{{ conta.nome }}</h3>
          <span class="text-xs text-muted-foreground">
            Saldo Ads <span class="tabular-nums" :class="corSaldo(conta.saldo)">{{ fmtMoney(conta.saldo) }}</span>
            <template v-if="contaId">
              · {{ canEdit ? 'clique nas horas para ligar/desligar' : 'só quem edita o Marketing liga/desliga' }}
            </template>
          </span>
          <span v-if="salvando > 0" class="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Loader2 class="size-3.5 animate-spin" /> salvando…
          </span>
        </div>

        <!-- estados do mapa da conta escolhida -->
        <div
          v-if="erroMapa && !mapaPronto"
          class="flex flex-wrap items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
        >
          <AlertTriangle class="size-4 shrink-0" />
          <span>Não consegui carregar os horários de {{ conta.nome }} ({{ erroMapa }}).</span>
          <button class="btn btn-xs" @click="carregarMapa">Tentar de novo</button>
        </div>

        <div v-else-if="contaId && !mapaPronto" class="space-y-1.5" aria-busy="true">
          <div v-for="i in 7" :key="i" class="h-6 animate-pulse rounded bg-muted/40" />
        </div>

        <div v-else class="overflow-x-auto">
          <table class="border-separate border-spacing-0.5 text-[10px]" :aria-label="`Horários de ${conta.nome}`">
            <thead>
              <tr>
                <th class="w-10" />
                <th v-for="h in 24" :key="h" scope="col" class="w-6 text-center font-normal text-muted-foreground">{{ h - 1 }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(d, dIdx) in DIAS" :key="d">
                <th scope="row" class="pr-2 text-right font-medium text-muted-foreground">{{ d }}</th>
                <td v-for="h in 24" :key="h" class="p-0">
                  <button
                    v-if="contaId"
                    type="button"
                    class="block size-6 rounded transition-colors"
                    :class="heatmapCellClass(dIdx, h - 1)"
                    :title="heatmapTooltip(dIdx, h - 1)"
                    :aria-label="heatmapTooltip(dIdx, h - 1)"
                    :aria-pressed="scheduleSet.has(`${dIdx}-${h - 1}`)"
                    :aria-disabled="!canEdit || undefined"
                    @click="toggleScheduleCell(dIdx, h - 1)"
                  />
                  <span v-else class="block size-6 text-center leading-6">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>
