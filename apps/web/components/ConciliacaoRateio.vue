<script lang="ts">
// Conciliação › Ratear despesa entre pedidos (tarefa 14, aprovada pelo dono em 19/11/2026).
// O diálogo único do rateio. Abre por dois caminhos:
//  - Extrato do dia, painel da linha: "Ou ratear entre pedidos" (Ads da Amazon, ajustes).
//    A linha vem pronta (`linhas`); dá para ratear mesmo com o dia fechado, porque o
//    rateio não muda crédito, débito nem saldo do dia (decisão 7).
//  - Resumo › Cobranças da plataforma sem pedido: o link "Ratear" da loja no mês. É o
//    caminho do Product Ads do ML, que vem na fatura e não aparece no Extrato. Sem
//    `linhas`, o diálogo lista as despesas sem pedido da loja no período, com caixas.
// Os pedidos vêm por filtro (loja + De/Até pela data da venda + situação), com caixas
// para tirar um a um; o POST leva a LISTA FINAL (é uma foto: pedido que entrar depois
// no período não ganha parte). Critério: proporcional ao total do Bling (marcado),
// partes iguais ou digitado. A prévia é do servidor (POST /rateios/previa, sem gravar):
// o "Ratear" só liga com "Total rateado = R$ X ✔" — a soma bate no centavo.
// Antes de gravar, a pergunta; o botão não manda duas vezes. Sem resposta (a rede caiu),
// o rateio pode ter sido gravado: o "Ratear" trava até fechar e a tela de trás relê.
// Este bloco (não o setup) é o módulo dos ajudantes puros, testados em
// tests/conciliacao-rateio-sfc.cjs.
import { lerValor, moeda, valorNoCampo } from '~/components/AtendimentoReembolsoCliente.vue'
import { fmtDia, rotuloCriterio, somaDias, type CriterioRateio, type LinhaDespesa } from '~/lib/conciliacao'

// GET /rateios/pedidos-elegiveis
export type PedidoElegivel = {
  id: string
  pedido_bling: string
  // 17/12 (M-1081): o nº do pedido na plataforma (o servidor já manda)
  numeroloja?: string | null
  data_venda: string | null
  bling_total: number | null
  situacao: string
  situacao_label?: string | null
  situacao_bling?: string | null
  etapa?: string | null
  sobrou?: number | null
  rateio?: number | null
}
// POST /rateios/previa
export type PartePrevia = { pedido_id: string; pedido_bling: string; base: number | null; valor: number }
export type Previa = { valor_total: number; partes: PartePrevia[]; soma: number; confere: boolean }
export type CorpoRateio = {
  loja: string
  movimento_ids: string[]
  pedido_ids: string[]
  criterio: CriterioRateio
  partes?: Array<{ pedido_id: string; valor: number }>
}

// Decisão 10: loja sem pedido que possa receber no período não rateia.
export const NENHUM_PEDIDO = 'Nenhum pedido no período — a despesa continua nas Cobranças.'
// Não podem receber parte (decisão 2): o filtro de situação só oferece as outras.
// (devolvido e "bateu"/estornado sem sobrar dinheiro também não, mas isso não é uma
// situação do filtro: a lista vem do servidor já sem eles)
export const SITUACOES_SEM_PARTE = ['cancelado', 'fora_da_loja', 'sem_venda']
// Em devolução no Bling: pode receber (metade continua venda — medido em 20/11), mas a
// pessoa vê antes de marcar. PURA.
export function emDevolucaoNoBling(p: Pick<PedidoElegivel, 'situacao_bling'>) {
  return /devolu/i.test(p.situacao_bling || '')
}

export const centavos = (v: number | null | undefined) => Math.round((Number(v) || 0) * 100)

// 17/12 (M-1081): como o pedido aparece na janela — o nº na plataforma; sem ele (balcão),
// o nº que o pedido já tem. A chave (data-pedido, escolha, partes) segue o pedido_bling. PURA.
export function numeroDoPedido(p: Pick<PedidoElegivel, 'pedido_bling' | 'numeroloja'>): string {
  return p.numeroloja || p.pedido_bling
}

// A linha como aparece na tela ("11/11 Fatura: publicidade R$ 40,00"): é assim que a
// recusa do servidor diz qual linha, no lugar do id (que não aparece na tela). PURA.
export function nomeDaLinha(l: Pick<LinhaDespesa, 'data' | 'tipo' | 'tipo_label' | 'valor'>): string {
  return [fmtDia(l.data), l.tipo_label || l.tipo, moeda(l.valor)].filter(Boolean).join(' ')
}
// Os ids das linhas de uma recusa (409 linha_rateada: ids; 422 linha_nao_rateavel:
// {id, motivo, ...}). PURA.
export function idsDaRecusa(e: any): string[] {
  const lista = e?.data?.detail?.linhas
  if (!Array.isArray(lista)) return []
  return lista
    .map((x) => (typeof x === 'string' || typeof x === 'number' ? String(x) : x && typeof x === 'object' && x.id != null ? String(x.id) : ''))
    .filter(Boolean)
}
// As caixas depois de reler uma lista: quem continua nela fica como a pessoa deixou; só
// quem é novo recebe o padrão. PURA.
export function manterEscolha<T extends { id: string }>(novos: T[], antes: T[], marcadosAntes: Set<string>, padrao: (x: T) => boolean): string[] {
  const viu = new Set(antes.map((x) => x.id))
  return novos.filter((x) => (viu.has(x.id) ? marcadosAntes.has(x.id) : padrao(x))).map((x) => x.id)
}
// O aviso que fica quando a linha marcada mudou por trás e saiu do total.
export const LINHA_SAIU: Record<string, string> = {
  linha_rateada: 'Uma linha marcada acabou de ser rateada (por outra pessoa ou em outra aba) e saiu do total. Confira o total antes de ratear.',
  linha_nao_rateavel: 'O servidor não deixa ratear uma linha marcada: ela saiu do total. Confira o total antes de ratear.',
}
// A soma das linhas em centavos (sem o arredondamento do ponto flutuante). PURA.
export function totalDasLinhas(linhas: Array<{ valor: number }>): number {
  return linhas.reduce((s, l) => s + centavos(l.valor), 0) / 100
}

// O período do quadro de Cobranças (o mês): do dia 1º, ou do início da loja, até o
// fim do mês, ou ontem. A pessoa ajusta De/Até no diálogo. PURA.
export function periodoDoMes(mes: string, inicio?: string | null, ontem?: string | null): { de: string; ate: string } {
  const [ano, m] = mes.split('-').map(Number)
  const ultimo = new Date(ano, m, 0).getDate()
  let de = `${mes}-01`
  let ate = `${mes}-${String(ultimo).padStart(2, '0')}`
  if (inicio && inicio > de) de = inicio
  if (ontem && ontem < ate) ate = ontem
  if (ate < de) ate = de
  return { de, ate }
}
// O período padrão de uma linha do Extrato: a semana que termina no dia dela (sem
// voltar antes do início da loja). PURA.
export function periodoDaSemana(dia: string, inicio?: string | null): { de: string; ate: string } {
  const de = somaDias(dia, -6)
  return { de: inicio && inicio > de ? inicio : de, ate: dia }
}

// As partes digitadas, lidas no padrão brasileiro ("12,34"). A soma tem de bater no
// centavo com o total (decisão 1); nenhuma parte ≤ 0. PURA.
export function partesDigitadas(
  pedidos: PedidoElegivel[],
  textos: Record<string, string | undefined>,
  total: number,
): { partes: Array<{ pedido_id: string; valor: number }>; soma: number; problema: string | null } {
  const partes: Array<{ pedido_id: string; valor: number }> = []
  let problema: string | null = null
  for (const p of pedidos) {
    const lido = lerValor(textos[p.id])
    if (!lido) {
      problema = problema || `Digite a parte do pedido ${numeroDoPedido(p)}.`
      continue
    }
    if ('erro' in lido) {
      problema = problema || `Pedido ${numeroDoPedido(p)}: ${lido.erro}`
      continue
    }
    partes.push({ pedido_id: p.id, valor: centavos(lido.valor) / 100 })
  }
  const soma = partes.reduce((s, x) => s + centavos(x.valor), 0)
  const alvo = centavos(total)
  if (!problema && soma !== alvo) {
    problema = soma < alvo
      ? `Faltam ${moeda((alvo - soma) / 100)} para a soma chegar ao total de ${moeda(alvo / 100)}.`
      : `A soma passou ${moeda((soma - alvo) / 100)} do total de ${moeda(alvo / 100)}.`
  }
  return { partes, soma: soma / 100, problema }
}

// Por que ainda não dá para calcular a prévia (null = dá). O servidor confere tudo de
// novo; isto é o aviso antes. PURA.
export function problemaDoRateio(o: {
  linhas: Array<{ valor: number }>
  pedidosNoPeriodo: number
  pedidos: PedidoElegivel[]
  criterio: CriterioRateio
  digitadas?: { problema: string | null } | null
}): string | null {
  if (!o.linhas.length) return 'Marque pelo menos uma linha de despesa.'
  if (centavos(totalDasLinhas(o.linhas)) <= 0) return 'As linhas marcadas não somam despesa (o crédito é maior que o débito).'
  if (!o.pedidosNoPeriodo) return NENHUM_PEDIDO
  if (!o.pedidos.length) return 'Marque pelo menos um pedido.'
  if (o.criterio === 'proporcional') {
    const semBase = o.pedidos.find((p) => !(centavos(p.bling_total) > 0))
    if (semBase) return `O pedido ${numeroDoPedido(semBase)} não tem valor total: tire o pedido ou use partes iguais.`
  }
  if (o.criterio === 'digitado' && o.digitadas?.problema) return o.digitadas.problema
  return null
}

// O corpo da prévia e do POST (a lista FINAL de linhas e de pedidos). PURA.
export function corpoDoRateio(o: {
  loja: string
  linhas: Array<{ id: string }>
  pedidos: PedidoElegivel[]
  criterio: CriterioRateio
  partes?: Array<{ pedido_id: string; valor: number }> | null
}): CorpoRateio {
  const corpo: CorpoRateio = {
    loja: o.loja,
    movimento_ids: o.linhas.map((l) => l.id),
    pedido_ids: o.pedidos.map((p) => p.id),
    criterio: o.criterio,
  }
  if (o.criterio === 'digitado') corpo.partes = (o.partes || []).map((p) => ({ pedido_id: p.pedido_id, valor: p.valor }))
  return corpo
}

// A prévia fecha com a tela? Uma parte por pedido marcado e a soma igual ao total no
// centavo. Sem isso o "Ratear" não liga. PURA.
export function previaConfere(p: Previa | null | undefined, total: number, pedidos: PedidoElegivel[]): boolean {
  if (!p || p.confere === false) return false
  if (centavos(p.soma) !== centavos(total)) return false
  if (centavos(p.partes.reduce((s, x) => s + centavos(x.valor), 0) / 100) !== centavos(total)) return false
  const marcados = new Set(pedidos.map((x) => x.id))
  return p.partes.length === marcados.size && p.partes.every((x) => marcados.has(x.pedido_id))
}

// A pergunta antes de gravar. PURA.
export function perguntaDoRateio(o: { total: number; linhas: number; pedidos: number; conta: string; criterio: CriterioRateio }): string {
  const linhas = `${o.linhas} linha${o.linhas === 1 ? '' : 's'}`
  const pedidos = `${o.pedidos} pedido${o.pedidos === 1 ? '' : 's'}`
  return `Ratear ${moeda(o.total)} (${linhas}) entre ${pedidos} da conta ${o.conta} — ${rotuloCriterio(o.criterio).toLowerCase()}?\n\n`
    + 'A parte de cada pedido sai do Sobrou e da margem dele. Dá para desfazer depois, com motivo.'
}
</script>

<script setup lang="ts">
import { Loader2, Split, TriangleAlert } from 'lucide-vue-next'
import {
  CRITERIOS_RATEIO,
  SITUACOES,
  URL_RATEIOS,
  erroDoRateio,
  fmtDia,
  fmtMoney,
  idDaLoja,
  respostaIncerta,
  sitCls,
  type ErroRateio,
  type Rateio,
} from '~/lib/conciliacao'

const props = withDefaults(defineProps<{
  // a loja (nome, como no resto da Conciliação) e o id dela, que o rateio usa
  loja: string
  integrationId?: string | null
  // linhas já escolhidas (Extrato, Refazer); sem elas, o diálogo lista as do período
  linhas?: LinhaDespesa[] | null
  de?: string | null
  ate?: string | null
  // início da loja: o De não volta antes dele
  inicio?: string | null
  criterio?: CriterioRateio
  descricao?: string | null
  // Refazer: os pedidos do rateio desfeito (pelo nº do Bling) vêm marcados; os que não
  // podem mais receber (cancelado, saiu da loja) nem aparecem na lista. null = não é
  // Refazer; lista vazia = Refazer sem nenhum pedido que ainda valha (nada vem marcado)
  pedidosDeAntes?: string[] | null
  canEdit?: boolean
}>(), {
  integrationId: null,
  linhas: null,
  de: null,
  ate: null,
  inicio: null,
  criterio: 'proporcional',
  descricao: null,
  pedidosDeAntes: null,
  canEdit: false,
})
const aberto = defineModel<boolean>('aberto', { required: true })
const emit = defineEmits<{
  // gravou: a tela de trás relê (o Sobrou dos pedidos mudou)
  (e: 'rateado', r: Rateio | null): void
  // a recusa mudou o que vale (linha já rateada) ou fechou sem saber se gravou
  (e: 'recarregar'): void
}>()
const { api } = useApi()
const toasts = useToasts()

const SITUACOES_QUE_RECEBEM = SITUACOES.filter((s) => !SITUACOES_SEM_PARTE.includes(s.key))

const lojaId = ref<string | null>(null)
const de = ref('')
const ate = ref('')
const situacao = ref('')
const despesas = ref<LinhaDespesa[]>([])
const linhasMarcadas = ref<string[]>([])
const pedidos = ref<PedidoElegivel[]>([])
const pedidosTotal = ref(0)
// o servidor corta a lista num teto (muitos pedidos no período)
const pedidosCortado = ref(false)
const pedidosMarcados = ref<string[]>([])
const criterio = ref<CriterioRateio>('proporcional')
const digitados = ref<Record<string, string>>({})
const descricao = ref('')
const lendo = ref(false)
const erroLeitura = ref('')
const previa = ref<Previa | null>(null)
const previaErro = ref<ErroRateio | null>(null)
const calculando = ref(false)
const enviando = ref(false)
const erro = ref<ErroRateio | null>(null)
// a linha marcada mudou por trás (rateada em outra aba) e saiu do total: o porquê fica
const avisoLinhas = ref<ErroRateio | null>(null)
// a resposta do POST não chegou: o rateio pode ter sido gravado
const travado = ref<'incerto' | null>(null)
const caixa = ref<HTMLElement | null>(null)

const fixas = computed(() => (props.linhas && props.linhas.length ? props.linhas : null))
// em Set: com milhares de pedidos no período, o includes() a cada caixa pesava
const linhasMarcadasSet = computed(() => new Set(linhasMarcadas.value))
const pedidosMarcadosSet = computed(() => new Set(pedidosMarcados.value))
const linhasEscolhidas = computed<LinhaDespesa[]>(() => fixas.value || despesas.value.filter((l) => linhasMarcadasSet.value.has(l.id)))
const total = computed(() => totalDasLinhas(linhasEscolhidas.value))
const pedidosEscolhidos = computed(() => pedidos.value.filter((p) => pedidosMarcadosSet.value.has(p.id)))
const todosMarcados = computed(() => pedidos.value.length > 0 && pedidosEscolhidos.value.length === pedidos.value.length)
const digitadas = computed(() => (criterio.value === 'digitado' ? partesDigitadas(pedidosEscolhidos.value, digitados.value, total.value) : null))
const problema = computed(() =>
  problemaDoRateio({
    linhas: linhasEscolhidas.value,
    pedidosNoPeriodo: pedidos.value.length,
    pedidos: pedidosEscolhidos.value,
    criterio: criterio.value,
    digitadas: digitadas.value,
  }),
)
const corpo = computed<CorpoRateio | null>(() => {
  if (!lojaId.value || lendo.value || problema.value) return null
  return corpoDoRateio({ loja: lojaId.value, linhas: linhasEscolhidas.value, pedidos: pedidosEscolhidos.value, criterio: criterio.value, partes: digitadas.value?.partes })
})
const confere = computed(() => previaConfere(previa.value, total.value, pedidosEscolhidos.value))
const partePorPedido = computed(() => new Map((previa.value?.partes || []).map((p) => [p.pedido_id, p])))
// Por que o "Ratear" está desligado (null = pode ratear), por ordem.
const bloqueio = computed<string | null>(() => {
  if (!props.canEdit) return 'Ratear pede permissão de edição na Conciliação.'
  if (travado.value) return 'Feche e confira a linha: o rateio pode ter sido gravado.'
  if (lendo.value) return 'Lendo as despesas e os pedidos do período…'
  if (erroLeitura.value) return erroLeitura.value
  if (problema.value) return problema.value
  if (calculando.value || (!previa.value && !previaErro.value)) return 'Calculando a prévia…'
  if (previaErro.value) return previaErro.value.texto
  if (!confere.value) return 'A prévia não fecha no centavo com a despesa: confira antes de ratear.'
  return null
})

function marcado(p: PedidoElegivel) {
  return pedidosMarcadosSet.value.has(p.id)
}
function alternarTodos() {
  pedidosMarcados.value = todosMarcados.value ? [] : pedidos.value.map((p) => p.id)
}
// Ao sair do campo, a parte fica escrita do jeito certo ("1.234,50").
function formatarParte(id: string) {
  const lido = lerValor(digitados.value[id])
  if (lido && !('erro' in lido)) digitados.value = { ...digitados.value, [id]: valorNoCampo(lido.valor) }
}

// A loja pelo nome, quando quem abriu não sabe o id (o Resumo).
async function resolverLoja(): Promise<string | null> {
  return props.integrationId || idDaLoja(api, props.loja)
}

// A escolha de cada linha e pedido que já apareceu enquanto o diálogo está aberto: o que
// saiu da lista (Situação, período, De > Até) e voltou fica como a pessoa deixou; só quem
// nunca apareceu recebe o padrão (sem isso, o pedido desmarcado voltava marcado).
const lembradoLinhas = new Map<string, boolean>()
const lembradoPedidos = new Map<string, boolean>()
function lembrarEscolha() {
  for (const l of despesas.value) lembradoLinhas.set(l.id, linhasMarcadasSet.value.has(l.id))
  for (const p of pedidos.value) lembradoPedidos.set(p.id, pedidosMarcadosSet.value.has(p.id))
}

// Lê as despesas (sem linhas prontas) e os pedidos do período. Cada leitura leva um
// número: resposta de um período que já mudou é descartada. Ao reler, a escolha da
// pessoa fica (linha ou pedido que continua na lista, ou que já apareceu, fica como estava).
let leituraSeq = 0
// o período ("de|ate") das despesas na tela: a Situação filtra só os pedidos, e só relê
// as despesas se elas ainda não forem deste período
let despesasDoPeriodo: string | null = null
async function ler(inicial = false, comDespesas = true) {
  const seq = ++leituraSeq
  lendo.value = true
  erroLeitura.value = ''
  try {
    if (!lojaId.value) lojaId.value = await resolverLoja()
    if (seq !== leituraSeq) return
    if (!lojaId.value) {
      erroLeitura.value = `Não achei a conta ${props.loja} na Conciliação.`
      return
    }
    // campo vazio = período aberto: a chave nem vai ("?ate" vazio o servidor recusa com 422)
    const query: Record<string, string> = { loja: lojaId.value }
    if (de.value) query.de = de.value
    if (ate.value) query.ate = ate.value
    const periodo = `${de.value}|${ate.value}`
    const lerDespesas = !fixas.value && (comDespesas || despesasDoPeriodo !== periodo)
    const [rl, rp] = await Promise.all([
      lerDespesas ? api<{ linhas: LinhaDespesa[]; total?: number }>('/api/conciliacao/despesas-sem-pedido', { query }) : Promise.resolve(null),
      api<{ pedidos: PedidoElegivel[]; total?: number; cortado?: boolean }>(`${URL_RATEIOS}/pedidos-elegiveis`, { query: situacao.value ? { ...query, situacao: situacao.value } : query }),
    ])
    if (seq !== leituraSeq) return
    lembrarEscolha()
    if (rl) {
      const antes = despesas.value
      despesas.value = rl.linhas || []
      despesasDoPeriodo = periodo
      // linha nova começa marcada, menos o ajuste com crédito igual no mesmo dia (provavelmente se anula)
      linhasMarcadas.value = manterEscolha(despesas.value, antes, linhasMarcadasSet.value, (l) => lembradoLinhas.get(l.id) ?? !l.tem_credito_igual)
    }
    const pedidosAntes = pedidos.value
    pedidos.value = rp?.pedidos || []
    pedidosTotal.value = rp?.total ?? pedidos.value.length
    pedidosCortado.value = rp?.cortado === true
    // Refazer: na abertura, só os pedidos do rateio desfeito vêm marcados (lista vazia =
    // nenhum; null = não é Refazer, todos)
    const doRateioDesfeito = inicial && Array.isArray(props.pedidosDeAntes) ? new Set(props.pedidosDeAntes) : null
    pedidosMarcados.value = manterEscolha(pedidos.value, pedidosAntes, pedidosMarcadosSet.value, (p) => lembradoPedidos.get(p.id) ?? (!doRateioDesfeito || doRateioDesfeito.has(p.pedido_bling)))
  } catch (e: any) {
    if (seq !== leituraSeq) return
    erroLeitura.value = erroDoRateio(e, 'Não consegui ler as despesas e os pedidos do período.').texto
  } finally {
    if (seq === leituraSeq) lendo.value = false
  }
}
// De depois do Até: nem lê. A leitura em andamento é descartada, e o "lendo" dela também
// (senão o "lendo…" ficava no lugar do aviso).
function periodoInvalido() {
  if (de.value && ate.value && de.value > ate.value) {
    leituraSeq++
    lendo.value = false
    // a lista some até a data certa: a escolha fica guardada para quando voltar
    lembrarEscolha()
    pedidos.value = []
    erroLeitura.value = 'O "De" está depois do "Até".'
    return true
  }
  return false
}
function mudouPeriodo() {
  if (!periodoInvalido()) void ler()
}
// A Situação filtra só os pedidos: as despesas e as caixas delas ficam como estão.
function mudouSituacao() {
  if (!periodoInvalido()) void ler(false, false)
}

// A recusa em frase, com a linha como está na tela no lugar do id.
function erroDaTela(e: any, reserva?: string): ErroRateio {
  const naTela = fixas.value || despesas.value
  return erroDoRateio(e, reserva, (id) => {
    const l = naTela.find((x) => x.id === id)
    return l ? nomeDaLinha(l) : null
  })
}
// A linha marcada mudou por trás (rateada em outra aba, ou o servidor não deixa): a tela
// de trás relê. Sem linhas prontas, a linha recusada sai da conta (desmarcada: a prévia
// não a pede de novo, nem em laço) e a lista relê. Com linhas prontas não há o que
// desmarcar: o Ratear fica travado com o porquê. true = era isso.
function linhaMudouPorTras(e: any, er: ErroRateio): boolean {
  if (er.code !== 'linha_rateada' && er.code !== 'linha_nao_rateavel') return false
  emit('recarregar')
  if (!fixas.value) {
    const fora = new Set(idsDaRecusa(e))
    linhasMarcadas.value = linhasMarcadas.value.filter((id) => !fora.has(id))
    void ler()
  }
  return true
}
// O servidor recusou um pedido (deixou de ser venda desde que a lista foi lida): a lista
// relê — ele sai dela se a Conciliação já sabe; senão o motivo fica no erro, com o nº.
function pedidoMudouPorTras(er: ErroRateio) {
  if (er.code === 'pedido_nao_pode_receber') void ler(false, false)
}

// A prévia do servidor (sem gravar), um instante depois da última mudança. Só a
// última conta vale.
let previaSeq = 0
let previaTimer: ReturnType<typeof setTimeout> | null = null
function agendarPrevia() {
  previaSeq++
  previa.value = null
  previaErro.value = null
  if (previaTimer) clearTimeout(previaTimer)
  previaTimer = null
  if (!corpo.value) {
    calculando.value = false
    return
  }
  calculando.value = true
  previaTimer = setTimeout(() => {
    previaTimer = null
    void calcularPrevia()
  }, 300)
}
async function calcularPrevia() {
  const c = corpo.value
  if (!c) return
  const seq = ++previaSeq
  calculando.value = true
  try {
    const r = await api<Previa>(`${URL_RATEIOS}/previa`, { method: 'POST', body: c })
    if (seq !== previaSeq) return
    previa.value = r
  } catch (e: any) {
    if (seq !== previaSeq) return
    const er = erroDaTela(e, 'Não consegui calcular a prévia agora.')
    previaErro.value = er
    // a prévia é refeita sem a linha (e este erro some com ela): o porquê fica na seção 1
    if (linhaMudouPorTras(e, er) && !fixas.value && er.code) avisoLinhas.value = { code: er.code, texto: LINHA_SAIU[er.code], detalhes: er.detalhes }
    pedidoMudouPorTras(er)
  } finally {
    if (seq === previaSeq) calculando.value = false
  }
}
watch(() => JSON.stringify(corpo.value), () => agendarPrevia())
// Do proporcional/iguais para o digitado: os campos começam com a prévia, para ajustar.
// Síncrono: roda antes de a troca de critério limpar a prévia.
watch(criterio, (c) => {
  if (c !== 'digitado' || !previa.value) return
  const novos: Record<string, string> = { ...digitados.value }
  for (const p of previa.value.partes) if (!novos[p.pedido_id]) novos[p.pedido_id] = valorNoCampo(p.valor)
  digitados.value = novos
}, { flush: 'sync' })

async function ratear() {
  const c = corpo.value
  if (enviando.value || bloqueio.value || !c) return
  if (!confirm(perguntaDoRateio({ total: total.value, linhas: c.movimento_ids.length, pedidos: c.pedido_ids.length, conta: props.loja, criterio: c.criterio }))) return
  enviando.value = true
  erro.value = null
  try {
    const r = await api<Rateio>(URL_RATEIOS, {
      method: 'POST',
      body: {
        ...c,
        descricao: descricao.value.trim() || null,
        periodo_de: de.value || null,
        periodo_ate: ate.value || null,
        filtro: { de: de.value || null, ate: ate.value || null, situacao: situacao.value || null },
      },
    })
    toasts.success?.('Rateio gravado', `${moeda(total.value)} entre ${c.pedido_ids.length} pedido(s): a parte de cada um já saiu do Sobrou.`)
    aberto.value = false
    emit('rateado', r || null)
  } catch (e: any) {
    if (respostaIncerta(e)) {
      travado.value = 'incerto'
      erro.value = { code: null, texto: 'Não sei se o rateio foi gravado: a resposta do servidor não chegou.', detalhes: ['Feche e confira a linha antes de ratear de novo.'] }
      return
    }
    const er = erroDaTela(e)
    erro.value = er
    // a linha mudou por trás (outra pessoa, outra aba): a tela de trás e a lista releem
    linhaMudouPorTras(e, er)
    pedidoMudouPorTras(er)
  } finally {
    enviando.value = false
  }
}

function fechar() {
  // no meio da gravação não fecha: a resposta é o que diz se gravou
  if (enviando.value) return
  leituraSeq++
  previaSeq++
  if (previaTimer) clearTimeout(previaTimer)
  previaTimer = null
  if (travado.value) emit('recarregar')
  aberto.value = false
}
// O fundo escuro só fecha com o clique inteiro nele (o arrasto que sai de um campo não fecha).
let apertouNoFundo = false
function apertarFundo(e: MouseEvent) {
  apertouNoFundo = e.target === e.currentTarget
}
function clicarFundo(e: MouseEvent) {
  const noFundo = apertouNoFundo && e.target === e.currentTarget
  apertouNoFundo = false
  if (noFundo) fechar()
}

// Aberto: tudo do zero, com o que quem abriu mandou, e lê o período.
watch(aberto, (v) => {
  if (!v) return
  lojaId.value = props.integrationId || null
  de.value = props.de || ''
  ate.value = props.ate || ''
  situacao.value = ''
  despesas.value = []
  linhasMarcadas.value = []
  pedidos.value = []
  pedidosTotal.value = 0
  pedidosCortado.value = false
  pedidosMarcados.value = []
  criterio.value = props.criterio || 'proporcional'
  digitados.value = {}
  descricao.value = props.descricao || ''
  previa.value = null
  previaErro.value = null
  erro.value = null
  avisoLinhas.value = null
  travado.value = null
  erroLeitura.value = ''
  despesasDoPeriodo = null
  lembradoLinhas.clear()
  lembradoPedidos.clear()
  void ler(true)
  void nextTick(() => caixa.value?.focus())
}, { immediate: true })
</script>

<template>
  <div
    v-if="aberto"
    class="fixed inset-0 z-50 flex items-stretch justify-center bg-black/40 sm:items-center sm:p-4"
    data-dialogo-rateio
    @mousedown="apertarFundo"
    @click="clicarFundo"
    @keydown.esc.stop="fechar"
  >
    <div
      ref="caixa"
      role="dialog"
      aria-modal="true"
      aria-label="Ratear despesa entre pedidos"
      tabindex="-1"
      class="flex max-h-full w-full flex-col border bg-card text-xs shadow-lg outline-none sm:max-h-[92vh] sm:max-w-3xl sm:rounded-md"
    >
      <div class="flex shrink-0 items-center justify-between gap-2 bg-[#1f3a5f] px-3 py-2 font-semibold text-white sm:rounded-t-md">
        <span class="inline-flex min-w-0 items-center gap-1.5"><Split class="size-3.5 shrink-0" aria-hidden="true" /><span class="truncate">Ratear despesa entre pedidos · {{ loja }}</span></span>
        <button type="button" class="shrink-0 text-white/80 hover:text-white disabled:opacity-50" :disabled="enviando" @click="fechar">fechar</button>
      </div>

      <div class="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        <p class="rounded border bg-muted/40 px-2.5 py-2 text-[11px] text-muted-foreground">
          A despesa é dividida entre os pedidos marcados desta conta: a parte de cada um sai do <b>Sobrou</b> e da margem dele (marca <b>RAT</b> na aba Pedidos). Não muda o recebido, a situação do pedido nem o saldo do dia — por isso dá para ratear com o dia fechado. Dá para desfazer depois, com motivo.
        </p>
        <!-- Refazer: o rateio de antes já foi desfeito ao abrir -->
        <p v-if="pedidosDeAntes != null" class="rounded border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200" data-aviso-refazer>
          O rateio anterior já foi desfeito. Se fechar sem ratear, a despesa fica sem rateio, como depois de um Desfazer.
        </p>

        <!-- 1. as linhas de despesa -->
        <section class="space-y-1" data-rateio-linhas>
          <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
            <span class="font-bold text-[#1f3a5f] dark:text-slate-200">1. Despesa a ratear</span>
            <span class="tabular-nums">{{ linhasEscolhidas.length }} linha(s) · total <b class="text-red-600" data-total-linhas>{{ moeda(total) }}</b></span>
          </div>
          <div class="max-h-44 overflow-auto rounded border">
            <table class="w-full border-collapse text-[11px]">
              <tbody>
                <tr v-if="!fixas && lendo && !despesas.length"><td colspan="4" class="px-2 py-3 text-center text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" /> lendo as despesas…</td></tr>
                <tr v-else-if="!fixas && !despesas.length"><td colspan="4" class="px-2 py-3 text-center text-muted-foreground" data-sem-despesas>nenhuma despesa sem pedido desta conta no período (ou já foram rateadas)</td></tr>
                <tr v-for="l in fixas || despesas" :key="l.id" class="border-b last:border-b-0" data-linha-despesa :data-id="l.id">
                  <td class="w-6 px-1.5 py-1 align-top">
                    <input v-if="!fixas" v-model="linhasMarcadas" type="checkbox" :value="l.id" :aria-label="`ratear a linha de ${fmtDia(l.data)}`">
                  </td>
                  <td class="whitespace-nowrap px-1.5 py-1 align-top text-muted-foreground">{{ fmtDia(l.data) }}</td>
                  <td class="px-1.5 py-1">
                    <b>{{ l.tipo_label || l.tipo }}</b><span v-if="l.descricao && l.descricao !== l.tipo" class="ml-1 text-muted-foreground">{{ l.descricao }}</span>
                    <span v-if="l.dia_fechado" class="ml-1 whitespace-nowrap rounded bg-slate-200 px-1 text-[10px] text-slate-700 dark:bg-slate-700 dark:text-slate-200" title="o rateio não muda o saldo do dia: pode ratear sem reabrir">dia fechado</span>
                    <span v-if="l.tem_credito_igual" class="ml-1 rounded bg-amber-100 px-1 text-[10px] text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" title="tem um crédito do mesmo valor nesta conta no mesmo dia: provavelmente um anula o outro" data-aviso-credito-igual>tem crédito igual no dia: pode se anular</span>
                  </td>
                  <td class="whitespace-nowrap px-1.5 py-1 text-right align-top tabular-nums text-red-600">{{ fmtMoney(l.valor) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="!fixas && despesas.length > 1" class="flex gap-3 text-[11px]">
            <button type="button" class="underline" @click="linhasMarcadas = despesas.map((l) => l.id)">marcar todas</button>
            <button type="button" class="underline" @click="linhasMarcadas = []">desmarcar todas</button>
          </div>
          <div v-if="avisoLinhas" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200" role="status" data-aviso-linhas-tiradas :data-code="avisoLinhas.code">
            {{ avisoLinhas.texto }}<span v-for="(d, k) in avisoLinhas.detalhes" :key="k" class="block">· {{ d }}</span>
          </div>
        </section>

        <!-- 2. os pedidos (filtro + caixas) e como dividir -->
        <section class="space-y-1.5" data-rateio-pedidos>
          <div class="font-bold text-[#1f3a5f] dark:text-slate-200">2. Pedidos que recebem parte</div>
          <div class="flex flex-wrap items-center gap-2">
            <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
              <span class="font-semibold text-muted-foreground">De</span>
              <input v-model="de" type="date" :min="inicio || undefined" class="bg-transparent outline-none dark:[color-scheme:dark]" data-campo-de @change="mudouPeriodo">
              <span class="font-semibold text-muted-foreground">até</span>
              <input v-model="ate" type="date" :min="inicio || undefined" class="bg-transparent outline-none dark:[color-scheme:dark]" data-campo-ate @change="mudouPeriodo">
            </label>
            <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
              <span class="font-semibold text-muted-foreground">Situação</span>
              <select v-model="situacao" class="bg-transparent outline-none" data-campo-situacao @change="mudouSituacao">
                <option value="">todas que podem</option>
                <option v-for="s in SITUACOES_QUE_RECEBEM" :key="s.key" :value="s.key">{{ s.label }}</option>
              </select>
            </label>
          </div>
          <p class="text-[11px] text-muted-foreground">Pela data da venda, só desta conta. Pedido que deixou de ser venda (cancelado, devolvido, estornado sem sobrar dinheiro, que saiu da conta, devolvido antes de liquidar ou com a venda não lida) não recebe parte. A lista é uma foto: pedido que entrar depois no período não ganha parte.</p>

          <fieldset class="space-y-0.5" data-rateio-criterio>
            <legend class="font-semibold">Como dividir</legend>
            <label v-for="c in CRITERIOS_RATEIO" :key="c.key" class="flex items-start gap-1.5">
              <input v-model="criterio" type="radio" name="rateio-criterio" class="mt-0.5" :value="c.key" :data-criterio="c.key">
              <span>{{ c.label }} <span class="text-muted-foreground">— {{ c.dica }}</span></span>
            </label>
          </fieldset>

          <div class="max-h-72 overflow-auto rounded border">
            <table class="w-full border-collapse text-[11px]">
              <thead class="sticky top-0 z-10 bg-muted text-[10px] uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th class="w-6 border-b px-1.5 py-1"><input type="checkbox" :checked="todosMarcados" :disabled="!pedidos.length" aria-label="marcar ou desmarcar todos os pedidos" data-marcar-todos @change="alternarTodos"></th>
                  <th class="border-b px-1.5 py-1 text-left">Pedido</th>
                  <th class="border-b px-1.5 py-1 text-left">Venda</th>
                  <th class="border-b px-1.5 py-1 text-right" title="total do pedido: a base do proporcional">Total do pedido</th>
                  <th class="border-b px-1.5 py-1 text-left">Situação</th>
                  <th class="border-b px-1.5 py-1 text-right">Parte</th>
                </tr>
              </thead>
              <tbody class="tabular-nums">
                <tr v-if="lendo && !pedidos.length"><td colspan="6" class="px-2 py-3 text-center text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" /> lendo os pedidos…</td></tr>
                <tr v-else-if="erroLeitura"><td colspan="6" class="px-2 py-3 text-center text-red-600" data-erro-leitura>{{ erroLeitura }}</td></tr>
                <tr v-else-if="!pedidos.length"><td colspan="6" class="px-2 py-3 text-center text-amber-800 dark:text-amber-300" data-sem-pedidos>{{ NENHUM_PEDIDO }}</td></tr>
                <tr v-for="p in pedidos" :key="p.id" class="border-b" :class="!marcado(p) && 'text-muted-foreground'" data-pedido-elegivel :data-pedido="p.pedido_bling">
                  <td class="px-1.5 py-1"><input v-model="pedidosMarcados" type="checkbox" :value="p.id" :aria-label="`ratear para o pedido ${numeroDoPedido(p)}`"></td>
                  <td class="whitespace-nowrap px-1.5 py-1 font-bold">{{ numeroDoPedido(p) }}</td>
                  <td class="whitespace-nowrap px-1.5 py-1">{{ fmtDia(p.data_venda) }}</td>
                  <td class="whitespace-nowrap px-1.5 py-1 text-right">{{ fmtMoney(p.bling_total) }}</td>
                  <td class="px-1.5 py-1">
                    <span class="rounded px-1 py-0.5 text-[10px] font-bold" :class="sitCls(p.situacao)">{{ p.situacao_label || p.situacao }}</span>
                    <span v-if="p.rateio" class="ml-1 text-[10px] text-muted-foreground" :title="`já recebeu ${fmtMoney(p.rateio)} de outro rateio`">RAT</span>
                    <span v-if="emDevolucaoNoBling(p)" class="ml-1 whitespace-nowrap rounded bg-amber-100 px-1 text-[10px] text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" :title="'pedido em devolução: se a devolução se confirmar, o rateio ganha o aviso de pedido que deixou de ser venda'" data-devolucao-bling>devolução</span>
                  </td>
                  <td class="whitespace-nowrap px-1.5 py-1 text-right">
                    <input
                      v-if="criterio === 'digitado' && marcado(p)"
                      v-model="digitados[p.id]"
                      type="text"
                      inputmode="decimal"
                      autocomplete="off"
                      placeholder="0,00"
                      class="h-6 w-20 rounded border bg-background px-1 text-right tabular-nums"
                      :aria-label="`parte do pedido ${numeroDoPedido(p)}`"
                      data-campo-parte
                      @blur="formatarParte(p.id)"
                    >
                    <b v-else-if="marcado(p) && partePorPedido.get(p.id)" class="text-red-600" data-parte>{{ fmtMoney(partePorPedido.get(p.id)?.valor) }}</b>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px]">
            <span class="text-muted-foreground" data-pedidos-marcados>{{ pedidosEscolhidos.length }} de {{ pedidos.length }} pedido(s) marcados</span>
            <span v-if="pedidosCortado || pedidosTotal > pedidos.length" class="font-semibold text-amber-800 dark:text-amber-300" data-pedidos-cortados>a lista parou em {{ pedidos.length }} pedidos: encurte o período</span>
          </div>

          <!-- a prévia do servidor: o "Ratear" só liga com a soma batendo no centavo -->
          <div class="rounded border px-2 py-1.5" :class="confere ? 'border-emerald-300 bg-emerald-50 dark:border-emerald-900 dark:bg-emerald-950/20' : 'bg-muted/40'" data-rateio-total :data-confere="confere ? 'sim' : 'nao'">
            <template v-if="confere"><b class="text-emerald-800 dark:text-emerald-300">Total rateado = {{ moeda(previa?.soma) }} ✔</b> <span class="text-muted-foreground">bate no centavo com a despesa</span></template>
            <template v-else-if="calculando"><Loader2 class="mr-1 inline size-3.5 animate-spin" /> calculando a prévia…</template>
            <template v-else-if="previaErro"><span class="text-red-700 dark:text-red-300">{{ previaErro.texto }}</span><span v-for="(d, k) in previaErro.detalhes" :key="k" class="block text-red-700 dark:text-red-300">· {{ d }}</span></template>
            <template v-else-if="previa"><b class="text-red-700 dark:text-red-300">Total rateado = {{ moeda(previa.soma) }} ✖</b> <span class="text-muted-foreground">a despesa é {{ moeda(total) }}</span></template>
            <template v-else-if="digitadas"><span class="text-muted-foreground">Digitado {{ moeda(digitadas.soma) }} de {{ moeda(total) }}</span></template>
            <template v-else><span class="text-muted-foreground">A prévia aparece quando houver despesa e pedido marcado.</span></template>
          </div>
        </section>

        <!-- 3. descrição -->
        <label class="block space-y-1">
          <span class="font-bold text-[#1f3a5f] dark:text-slate-200">3. Descrição <span class="font-normal text-muted-foreground">(opcional, aparece no Raio-X de cada pedido)</span></span>
          <input v-model="descricao" type="text" maxlength="200" placeholder="ex.: Ads ML 09 a 15/11" class="w-full rounded border bg-background px-2 py-1.5" data-campo-descricao>
        </label>

        <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-2.5 py-2 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300" role="alert" data-erro-rateio :data-code="erro.code">
          <p class="flex items-start gap-1.5"><TriangleAlert class="mt-px size-3.5 shrink-0" aria-hidden="true" /><span>{{ erro.texto }}</span></p>
          <ul v-if="erro.detalhes.length" class="mt-0.5 list-disc pl-5">
            <li v-for="(d, k) in erro.detalhes" :key="k">{{ d }}</li>
          </ul>
        </div>
      </div>

      <div class="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t px-3 py-2">
        <p v-if="bloqueio" class="mr-auto min-w-0 flex-1 text-[11px] text-muted-foreground" data-motivo-sem-ratear>{{ bloqueio }}</p>
        <button type="button" class="rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted disabled:opacity-50" :disabled="enviando" @click="fechar">Cancelar</button>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-3 py-1.5 font-semibold text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50"
          :disabled="!!bloqueio || enviando"
          :title="bloqueio || ''"
          :data-trava="travado"
          data-botao-ratear
          @click="ratear"
        >
          <Loader2 v-if="enviando" class="size-3.5 animate-spin" /><Split v-else class="size-3.5" aria-hidden="true" /> Ratear
        </button>
      </div>
    </div>
  </div>
</template>
