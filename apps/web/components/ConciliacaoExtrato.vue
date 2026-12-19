<script setup lang="ts">
// Conciliação › Extrato do dia (passo 2c, 14/10/2026). A tela de trabalho da
// manhã: cada linha do extrato de ontem precisa de um destino — um pedido ou
// uma classificação — e o dia só fecha com 100%. Prova dos nove no rodapé.
import { ChevronLeft, ChevronRight, Loader2, Lock, LockOpen, Search, Split } from 'lucide-vue-next'
import { periodoDaSemana } from '~/components/ConciliacaoRateio.vue'
import { usePlataformas } from '~/composables/usePlataformas'
import {
  CLASSIFICACAO_RATEADO,
  ERROS_RATEIO,
  STATUS_MOV,
  URL_RATEIOS,
  erroDoRateio,
  fmtDia,
  fmtDiaHora,
  fmtHora,
  fmtMoney,
  linhaDoMovimento,
  listaDeRateios,
  ontemISO,
  podeRatear,
  problemaDoMotivo,
  rotuloClassificacao,
  rotuloCriterio,
  sitCls,
  somaDias,
  temPedidoCancelado,
  textoDesfeito,
  textoRateada,
  tipoMov,
  urlDesfazerRateio,
  urlRateio,
  type LinhaDespesa,
  type Rateio,
  type RateioDaLinha,
} from '~/lib/conciliacao'

// 19/11 (tarefa 14): `integrationId` é a loja que o rateio usa (a página sabe; o extrato só traz o nome)
const props = defineProps<{ loja: string; canEdit: boolean; dia?: string; plataforma?: string; integrationId?: string | null }>()
const fonte = computed(() => (props.plataforma === 'shopee' ? 'carteira da Shopee' : props.plataforma === 'tiktok' ? 'extrato diário da TikTok' : props.plataforma === 'amazon' ? 'transações da Amazon' : props.plataforma === 'temu' ? 'extrato da Temu' : 'extrato do Mercado Pago'))
// M-764 (11/12/2026): quem informa o saldo no rodapé padrão — ML continua "Mercado Pago" (o saldo é
// da carteira); as outras que caem no rodapé padrão (hoje só a Shopee) usam o nome do cadastro de
// plataformas (fora do cadastro, o código). TikTok, Amazon e Temu têm rodapé próprio (abaixo).
const plataformas = usePlataformas()
const quemInforma = computed(() => (!props.plataforma || props.plataforma === 'ml' ? 'Mercado Pago' : plataformas.nome(props.plataforma)))
// TikTok não tem saldo: o extrato do dia começa em 0, cada pedido liquidado sobe e o
// repasse pro banco zera — a prova dos nove é "pedidos = extrato = repasse".
const rodape = computed(() =>
  props.plataforma === 'tiktok'
    ? { inicial: 'Início do extrato', creditos: 'Pedidos liquidados', debitos: 'Repasse pro banco', final: 'Pedidos − repasse', informado: 'Tem que dar', diferenca: 'Diferença' }
    : props.plataforma === 'amazon'
      ? { inicial: 'Soma do painel (início do dia)', creditos: 'Lançamentos e ajustes', debitos: 'Estornos, tarifas e repasses', final: 'Soma do painel (fim do dia)', informado: 'Saldo encadeado', diferenca: 'Diferença' }
      : props.plataforma === 'temu'
        ? { inicial: 'Saldo inicial', creditos: 'Entradas (pedidos pagos e reserva que volta)', debitos: 'Saídas (saques, reserva, reembolsos e cobranças)', final: 'Saldo final calculado', informado: 'Saldo total da tela da Temu', diferenca: 'Diferença' }
        : { inicial: 'Saldo inicial', creditos: 'Entradas (créditos)', debitos: 'Saídas (débitos)', final: 'Saldo final calculado', informado: `Saldo informado pelo ${quemInforma.value}`, diferenca: 'Diferença' },
)
const notaRodape = computed(() =>
  props.plataforma === 'tiktok'
    ? 'O dia só fecha com todas as linhas resolvidas (vinculada a um pedido ou classificada). A TikTok não guarda saldo: o extrato do dia soma os pedidos liquidados e o repasse leva tudo pro banco — extrato pago termina em zero. Extrato que a TikTok ainda não pagou fica com as linhas marcadas "aguardando o repasse": o "tem que dar" é o total dele, e o dia só fecha quando o repasse entrar.'
    : props.plataforma === 'amazon'
      ? 'O dia só fecha com todas as linhas resolvidas (vinculada a um pedido ou classificada). Cada pedido entra 3 a 4 dias depois do envio e fica "preso na reserva" até ~7 dias depois da entrega; o saldo aqui é reserva + disponível, e a cada 14 dias o repasse pro banco sai dele.'
      : props.plataforma === 'temu'
        ? 'O dia só fecha com todas as linhas resolvidas (vinculada a um pedido ou classificada). A Temu paga cada pedido 7 dias depois da entrega. O saldo é o Saldo total de Finanças › Pagamentos (reserva + fundos disponíveis), que o robô lê na tela. O saque pro banco entra como linha (lido da aba Pagamentos): a Temu saca a cada 14 dias e segura uma reserva, que sai no último dia do período e volta no dia seguinte. Se o saldo andar sem linha no extrato, a diferença aparece aqui e o dia não fecha.'
        : 'O dia só fecha com todas as linhas resolvidas (vinculada a um pedido ou classificada). Reservas são dinheiro travado: entram e saem, não contam como perda.',
)
// 16/10, revisão: `update:dia` deixa a página saber o dia que as setas escolheram
// (sair e voltar pro Extrato caía no dia de antes).
// 17/12 (M-1082): 'ver-pedido' leva a chave (nº de hoje) e o nº na plataforma (o que a aba
// Pedidos põe no campo de busca)
const emit = defineEmits<{ (e: 'ver-pedido', pedido: string, numero?: string): void; (e: 'update:dia', dia: string): void }>()

type Mov = {
  id: string
  origem?: string | null
  data: string | null
  tipo: string
  tipo_label: string
  descricao: string | null
  sub_tipo: string | null
  pagamento_id: string | null
  pedido_marketplace: string | null
  pack_id: string | null
  pedido_bling: string | null
  // 17/12 (M-1082): o nº na plataforma do pedido ligado (o servidor manda)
  pedido_numeroloja?: string | null
  bruto: number | null
  tarifa: number | null
  parcelamento: number | null
  frete: number | null
  cupom: number | null
  credito: number | null
  debito: number | null
  saldo_apos: number | null
  sku: string | null
  classificacao: string | null
  classificacao_label: string | null
  status: string
  vinculado_por: string | null
  vinculado_em: string | null
  pedido_situacao: string | null
  pedido_situacao_label: string | null
  pedido_etapa: string | null
  // reserva: true = retida (saiu e não voltou), false = par fechado; null nas outras linhas
  reserva_aberta?: boolean | null
  // fatura do ML: parte do débito paga com o segurado pra dívida (não saiu do disponível)
  pago_com_reserva?: number | null
  // linha rateada entre pedidos (tarefa 14): o rateio ativo dela (entre quantos, quem, quando)
  rateio?: RateioDaLinha | null
}
type Totais = {
  linhas: number
  saldo_inicial: number | null
  creditos: number | null
  debitos: number | null
  // fatura do ML paga com o "segurado pra dívida": está nos débitos, mas não saiu do saldo disponível (19/10)
  fatura_paga_com_reserva?: number | null
  saldo_final: number | null
  saldo_informado: number | null
  diferenca: number | null
}
type Extrato = {
  loja: string
  dia: string
  inicio?: string // 28/10: início da loja — a tela não volta antes dele
  movimentos: Mov[]
  totais: Totais
  contagem: Record<string, number>
  resolvidos: number
  fechado: { em: string; por: string; motivo?: string | null } | null
  classificacoes: Array<{ key: string; label: string }>
}
type Sugestao = { pedido_bling: string; numeroloja: string | null; data_pedido: string | null; total: number | null; motivo: string }

const { api } = useApi()
const toasts = useToasts()

const dia = ref('') // definido no cliente (onMounted), no fuso do navegador
const mostrar = ref<'todos' | 'pendentes' | 'divergentes' | 'sem_pedido'>('todos')
const q = ref('')
const dados = ref<Extrato | null>(null)
const loading = ref(false)
const erro = ref('')
const selecionado = ref<Mov | null>(null)
const sugestoes = ref<Sugestao[]>([])
const sugLoading = ref(false)
const pedidoInput = ref('')
const salvando = ref(false)
const fechando = ref(false)

const pendentes = computed(() => dados.value?.contagem.pendente || 0)
// Reservas (pro saque, por reclamação) vêm em pares que somam zero e a tela do
// Mercado Pago nem mostra: ficam escondidas por padrão, com um clique pra ver (15/10).
// 19/10 (revisão): só o PAR fechado se esconde — reserva que saiu e não voltou
// (`reserva_aberta`) ou ainda sem dono é dinheiro retido e aparece sempre (injox 15/10:
// a única linha pendente do dia estava escondida atrás de "vão e voltam, somam zero").
const mostrarReservas = ref(false)
// 18/11: a reserva da Temu NUNCA se esconde — a saída cai num dia e a volta no dia seguinte,
// então dentro do dia ela não soma zero: escondida, o saldo do dia andava sem linha à vista.
const escondivel = (m: Mov) => m.tipo.startsWith('reserva_') && m.tipo !== 'reserva_temu' && m.reserva_aberta !== true && m.status !== 'pendente'
const reservas = computed(() => (dados.value?.movimentos || []).filter(escondivel).length)
// retida = saiu e não voltou, ou ainda sem dono (o par fechado da Temu fica à mostra, mas não é retido)
const reservasRetidas = computed(() => (dados.value?.movimentos || []).filter((m) => m.tipo.startsWith('reserva_') && (m.reserva_aberta === true || m.status === 'pendente')).length)
const movimentosVisiveis = computed(() => {
  const todos = dados.value?.movimentos || []
  return mostrarReservas.value ? todos : todos.filter((m) => !escondivel(m))
})
const pct = computed(() => {
  const t = dados.value?.totais.linhas || 0
  return t ? Math.round(((dados.value?.resolvidos || 0) / t) * 100) : 0
})

// 16/10, revisão: cada leitura leva um número e resposta mais velha é descartada
// (trocar loja/dia rápido deixava o extrato de uma loja com o cabeçalho de outra).
let carregarSeq = 0
let sugSeq = 0
async function carregar() {
  if (!props.loja || !dia.value) return
  const seq = ++carregarSeq
  loading.value = true
  erro.value = ''
  try {
    const query: Record<string, string> = { loja: props.loja, dia: dia.value, mostrar: mostrar.value }
    if (q.value.trim()) query.q = q.value.trim()
    const r = await api<Extrato>('/api/conciliacao/extrato', { query })
    if (seq !== carregarSeq) return
    dados.value = r
    if (selecionado.value) {
      const atual = r.movimentos.find((m) => m.id === selecionado.value?.id)
      selecionado.value = atual || null
      if (!atual) {
        sugSeq++ // sugestões em voo de uma linha que sumiu não valem mais
        sugestoes.value = []
      }
    }
  } catch (e: any) {
    if (seq !== carregarSeq) return
    erro.value = e?.data?.detail?.code || e?.message || 'erro ao carregar'
  } finally {
    if (seq === carregarSeq) loading.value = false
  }
}

// 16/10, revisão: clique rápido em duas linhas mostrava as sugestões da primeira na
// segunda (e vinculava a linha B ao pedido de A). Só a última busca vale.
async function buscarSugestoes(m: Mov) {
  const seq = ++sugSeq
  sugestoes.value = []
  // linha rateada não se vincula (só o Desfazer tira o rateio): sem sugestões
  if (!(m.status === 'pendente' || !m.pedido_bling) || m.classificacao === CLASSIFICACAO_RATEADO) {
    sugLoading.value = false
    return
  }
  sugLoading.value = true
  try {
    const r = await api<{ sugestoes: Sugestao[] }>(`/api/conciliacao/movimentos/${m.id}/sugestoes`)
    if (seq !== sugSeq) return
    sugestoes.value = r.sugestoes
  } catch (e: any) {
    if (seq !== sugSeq) return
    sugestoes.value = []
    toasts.error?.(e?.data?.detail?.code || 'não consegui buscar as sugestões do robô')
  } finally {
    if (seq === sugSeq) sugLoading.value = false
  }
}

async function abrir(m: Mov) {
  selecionado.value = m
  pedidoInput.value = ''
  await Promise.all([buscarSugestoes(m), lerRateioDaLinha(m)])
}

// 17/12 (M-1082): o pedido ligado em texto — nome da plataforma + nº nela ("pedido Shopee
// 2612162AWPSD54"); sem o nº na plataforma, o nº de hoje sem o nome.
function pedidoNoTexto(m: Pick<Mov, 'pedido_bling' | 'pedido_numeroloja'>): string {
  if (m.pedido_numeroloja) return `${props.plataforma ? `${plataformas.nome(props.plataforma)} ` : ''}${m.pedido_numeroloja}`
  return m.pedido_bling || ''
}

async function marcar(body: Record<string, unknown>) {
  if (!selecionado.value || !props.canEdit) return
  if (body.desvincular && !confirm(`Desvincular esta linha do pedido ${pedidoNoTexto(selecionado.value)}? O robô não religa sozinho.`)) return
  salvando.value = true
  try {
    await api(`/api/conciliacao/movimentos/${selecionado.value.id}`, { method: 'PATCH', body: { loja: dados.value?.loja || props.loja, ...body } })
    toasts.success?.('salvo')
    await carregar()
    // 16/10, revisão: depois de desvincular/classificar a linha volta a precisar de sugestões
    if (selecionado.value) await buscarSugestoes(selecionado.value)
  } catch (e: any) {
    const d = e?.data?.detail
    toasts.error?.(
      d?.code === 'pedido_bling_nao_encontrado'
        ? `pedido ${d.pedido} não achado nesta conta`
        : d?.code === 'dia_fechado'
          ? `dia ${fmtDia(d.dia + 'T12:00:00')} fechado por ${d.por}: reabra pra mexer`
          : d?.code === 'linha_rateada'
            ? d.message || d.mensagem || ERROS_RATEIO.linha_rateada
            : d?.mensagem || d?.message || d?.code || 'não consegui salvar',
    )
  } finally {
    salvando.value = false
  }
}

// 16/10, revisão: fechar/reabrir usam a loja e o dia da resposta que está na tela
// (props.loja podia já ter trocado e fechava o dia da loja errada).
async function fecharDia(motivo?: string) {
  if (!dados.value || !props.canEdit) return
  const { loja, dia: diaAlvo } = dados.value
  fechando.value = true
  try {
    const query: Record<string, string> = { loja }
    if (motivo) query.motivo = motivo
    await api(`/api/conciliacao/dias/${diaAlvo}/fechar`, { method: 'POST', query })
    toasts.success?.('dia fechado')
    await carregar()
  } catch (e: any) {
    const d = e?.data?.detail
    if (d?.code === 'saldo_nao_bate' && !motivo) {
      // 16/10 (revisão, aprovado): com o saldo diferente só fecha com motivo, que fica
      // gravado no dia
      fechando.value = false
      const texto = window.prompt(
        `${d.mensagem || 'o saldo não bate'}\n\nMotivo pra fechar assim mesmo (fica gravado no dia):`,
        '',
      )
      if (texto && texto.trim()) await fecharDia(texto.trim())
      return
    }
    toasts.error?.(
      d?.code === 'dia_com_pendencias'
        ? `${d.pendentes} linha(s) ainda sem destino`
        : d?.code === 'aguardando_repasse'
          ? 'o extrato da TikTok ainda não foi pago; o dia fecha quando o repasse entrar'
          : d?.mensagem || d?.code || 'não consegui fechar',
    )
  } finally {
    fechando.value = false
  }
}

async function reabrirDia() {
  if (!dados.value || !props.canEdit) return
  const { loja, dia: diaAlvo } = dados.value
  fechando.value = true
  try {
    await api(`/api/conciliacao/dias/${diaAlvo}/reabrir`, { method: 'POST', query: { loja } })
    await carregar()
  } catch (e: any) {
    const d = e?.data?.detail
    toasts.error?.(d?.mensagem || d?.code || 'não consegui reabrir o dia')
  } finally {
    fechando.value = false
  }
}

// ---------------------------------------------------------------------------------
// Rateio de despesa entre pedidos (tarefa 14, 19/11/2026). Linha de débito sem pedido
// (Ads da Amazon, ajuste) pode ser dividida entre pedidos da loja: o "Ou ratear entre
// pedidos" fica FORA do bloco que some com o dia fechado, porque o rateio não muda o
// saldo do dia (decisão 7; quase todo dia está fechado). A linha rateada não oferece
// Vincular nem Classificar: a caixa dela diz entre quantos pedidos, quem e quando, e
// tem o Desfazer (com motivo).
const rateioAberto = ref(false)
const rateioLinhas = ref<LinhaDespesa[]>([])
const rateioPeriodo = ref<{ de: string; ate: string }>({ de: '', ate: '' })
const rateioDaLinha = ref<Rateio | null>(null)
const rateioLendo = ref(false)
const verPartes = ref(false)
const desfazendo = ref(false)
const motivoDesfazer = ref('')
const erroDesfazer = ref('')
const enviandoDesfazer = ref(false)
const linhaRateada = computed(() => selecionado.value?.classificacao === CLASSIFICACAO_RATEADO)
const podeRatearLinha = computed(() => props.canEdit && !!selecionado.value && podeRatear(selecionado.value))
// A loja que o rateio usa: o id da página; sem ele, o nome (o servidor resolve).
const lojaDoRateio = computed(() => props.integrationId || dados.value?.loja || props.loja)
// O rateio a desfazer: o inteiro lido ou, se a leitura falhou, o resumo que veio na linha.
const idRateioDaLinha = computed(() => rateioDaLinha.value?.id || selecionado.value?.rateio?.id || null)

function abrirRateio() {
  const m = selecionado.value
  if (!m || !dados.value || !podeRatearLinha.value) return
  rateioLinhas.value = [linhaDoMovimento(m, !!dados.value.fechado)]
  // a semana que termina no dia da linha; a pessoa ajusta De/Até no diálogo
  rateioPeriodo.value = periodoDaSemana(dados.value.dia, dados.value.inicio)
  rateioAberto.value = true
}

// "Rateada entre N pedidos por X em data": do rateio inteiro, ou do resumo que vem na linha.
const textoDaRateada = computed(() => {
  const m = selecionado.value
  const r = rateioDaLinha.value
  return textoRateada(r?.n_pedidos ?? r?.partes?.length ?? m?.rateio?.n_pedidos, r?.criado_por || m?.rateio?.criado_por || m?.vinculado_por, r?.criado_em || m?.rateio?.criado_em || m?.vinculado_em)
})
// O rateio inteiro da linha selecionada (partes, avisos): pelo id que vem na linha; sem
// ele, pela linha (GET /rateios?movimento_id=). Só a última leitura vale.
let rateioSeq = 0
async function lerRateioDaLinha(m: Mov) {
  const seq = ++rateioSeq
  rateioDaLinha.value = null
  verPartes.value = false
  desfazendo.value = false
  motivoDesfazer.value = ''
  erroDesfazer.value = ''
  if (m.classificacao !== CLASSIFICACAO_RATEADO) {
    rateioLendo.value = false
    return
  }
  rateioLendo.value = true
  try {
    const r = m.rateio?.id
      ? await api<Rateio>(urlRateio(m.rateio.id))
      : listaDeRateios(await api(URL_RATEIOS, { query: { loja: lojaDoRateio.value, movimento_id: m.id } })).find((x) => (x.origens || []).some((o) => o.movimento_id === m.id)) || null
    if (seq !== rateioSeq) return
    rateioDaLinha.value = r
  } catch {
    if (seq !== rateioSeq) return
    rateioDaLinha.value = null
  } finally {
    if (seq === rateioSeq) rateioLendo.value = false
  }
}

async function aposRatear() {
  await carregar()
  if (selecionado.value) await Promise.all([buscarSugestoes(selecionado.value), lerRateioDaLinha(selecionado.value)])
}

function pedirDesfazer() {
  desfazendo.value = true
  motivoDesfazer.value = ''
  erroDesfazer.value = ''
}
// Desfazer pede motivo (decisão 5). A linha volta como estava; se voltar sem destino
// num dia fechado, o servidor reabre o dia e a tela avisa.
async function confirmarDesfazer() {
  const id = idRateioDaLinha.value
  if (!id || !props.canEdit || enviandoDesfazer.value) return
  const problema = problemaDoMotivo(motivoDesfazer.value)
  if (problema) {
    erroDesfazer.value = problema
    return
  }
  enviandoDesfazer.value = true
  erroDesfazer.value = ''
  try {
    const resp = await api<{ ok: boolean; dias_reabertos?: string[] }>(urlDesfazerRateio(id), { method: 'POST', body: { motivo: motivoDesfazer.value.trim() } })
    toasts.success?.('Rateio desfeito', textoDesfeito(resp))
    desfazendo.value = false
    await aposRatear()
  } catch (e: any) {
    const er = erroDoRateio(e, 'Não consegui desfazer o rateio agora.')
    if (er.code === 'ja_desfeito') {
      toasts.info?.(er.texto)
      desfazendo.value = false
      await aposRatear()
      return
    }
    erroDesfazer.value = er.texto
  } finally {
    enviandoDesfazer.value = false
  }
}

function statusCls(s: string) {
  return STATUS_MOV[s]?.cls || 'bg-slate-200 text-slate-700'
}
function statusLabel(s: string) {
  return STATUS_MOV[s]?.label || s
}
// 02/12/2026 (M-239): a linha âmbar (pendente) virou branca, como as outras; a vermelha fica.
function rowCls(m: Mov) {
  if (m.status === 'divergente') return 'bg-red-50 dark:bg-red-950/20'
  return ''
}

watch(() => props.loja, () => carregar())
watch(() => props.dia, (v) => { if (v && v !== dia.value) dia.value = v })
watch([dia, mostrar], () => carregar())
watch(dia, (v) => { if (v && v !== props.dia) emit('update:dia', v) })
onMounted(() => {
  dia.value = props.dia || ontemISO() // dispara o watch → carregar()
})
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <!-- M-1122 (19/12/2026): a página põe aqui os filtros Plataforma e Conta -->
      <slot name="filtros" />
      <div class="inline-flex items-center gap-1 rounded-md border bg-card px-1 py-0.5">
        <button type="button" class="rounded px-1 py-0.5 hover:bg-muted disabled:opacity-40" title="dia anterior" :disabled="!!dados?.inicio && dia <= dados.inicio" @click="dia = somaDias(dia, -1)"><ChevronLeft class="size-3.5" /></button>
        <input v-model="dia" type="date" :min="dados?.inicio" class="bg-transparent outline-none" />
        <button type="button" class="rounded px-1 py-0.5 hover:bg-muted disabled:opacity-40" title="dia seguinte" :disabled="dia >= ontemISO()" @click="dia = somaDias(dia, 1)"><ChevronRight class="size-3.5" /></button>
        <button type="button" class="rounded px-1.5 py-0.5 text-muted-foreground underline" @click="dia = ontemISO()">ontem</button>
      </div>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Mostrar</span>
        <select v-model="mostrar" class="bg-transparent outline-none">
          <option value="todos">todos</option>
          <option value="pendentes">só pendentes</option>
          <option value="divergentes">só divergentes</option>
          <option value="sem_pedido">só sem pedido</option>
        </select>
      </label>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <Search class="size-3.5 text-muted-foreground" />
        <input v-model="q" placeholder="nº do pedido na plataforma, pagamento, SKU" class="w-48 bg-transparent outline-none" @keyup.enter="carregar()" />
      </label>
      <span v-if="dados" class="text-muted-foreground">{{ movimentosVisiveis.length }} de {{ dados.totais.linhas }} movimentos<template v-if="reservas"> · {{ reservas }} reserva(s) {{ mostrarReservas ? 'à mostra' : 'escondida(s)' }} (par fechado: foi e voltou, soma zero) <button type="button" class="underline" @click="mostrarReservas = !mostrarReservas">{{ mostrarReservas ? 'esconder' : 'mostrar' }}</button></template><template v-if="reservasRetidas"> · <b class="text-red-700 dark:text-red-400">{{ reservasRetidas }} reserva(s) retida(s)</b> à mostra: dinheiro que saiu e ainda não voltou</template></span>
      <span class="ml-auto inline-flex items-center gap-1.5">
        <template v-if="dados?.fechado">
          <span class="inline-flex items-center gap-1 rounded bg-slate-200 px-2 py-1 font-bold text-slate-800 dark:bg-slate-700 dark:text-slate-100"><Lock class="size-3.5" /> dia fechado por {{ dados.fechado.por }} em {{ fmtDiaHora(dados.fechado.em) }}<template v-if="dados.fechado.motivo"> · motivo: {{ dados.fechado.motivo }}</template></span>
          <button v-if="canEdit" type="button" class="rounded-md border px-2 py-1 font-semibold hover:bg-muted" :disabled="fechando" @click="reabrirDia()"><LockOpen class="mr-1 inline size-3.5" />Reabrir</button>
        </template>
        <button
          v-else-if="canEdit"
          type="button"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-2.5 py-1.5 font-semibold text-primary-foreground disabled:opacity-50"
          :disabled="fechando || !dados || pendentes > 0 || !dados.totais.linhas"
          :title="pendentes > 0 ? `${pendentes} linha(s) ainda sem destino` : 'fecha o dia: todas as linhas têm destino'"
          @click="fecharDia()"
        >
          <Lock class="size-3.5" /> Fechar o dia<span v-if="pendentes > 0"> ({{ pendentes }} pendentes)</span>
        </button>
      </span>
    </div>

    <div v-if="dados" class="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-2 text-xs">
      <span class="text-sm font-bold">{{ fmtDia(dados.dia + 'T12:00:00') }} · {{ dados.loja }}</span>
      <span class="inline-flex items-center gap-2">
        <span class="inline-block h-2.5 w-48 overflow-hidden rounded-full bg-muted"><span class="block h-full bg-emerald-600" :style="{ width: pct + '%' }" /></span>
        <b>{{ dados.resolvidos }} de {{ dados.totais.linhas }}</b> movimentos conciliados
      </span>
      <template v-for="(info, key) in STATUS_MOV" :key="key">
        <span v-if="dados.contagem[key]" class="rounded px-1.5 py-0.5 font-bold" :class="info.cls">{{ dados.contagem[key] }} {{ info.label }}</span>
      </template>
    </div>

    <div class="grid gap-3 xl:grid-cols-[1fr_420px]">
      <!-- 02/12/2026 (M-239): barra azul-marinho → nome da tabela (.nome-tabela); tabela no padrão
           do tema (.tabela-padrao): sem borda, fundo, hover, maiúsculas nem negrito próprios; UMA
           moldura, a de fora (0,75px, raio 4px); a linha escolhida com aria-selected -->
      <div class="flex min-h-0 min-w-0 flex-col rounded border-[0.75px] bg-card">
        <div class="flex items-center justify-between nome-tabela rounded-t px-3 py-1.5">
          <span>Movimentos do dia — {{ fonte }}</span>
          <span class="text-[11px] font-normal">cada linha precisa de um destino: um pedido ou uma classificação</span>
        </div>
        <div class="max-h-[62vh] overflow-auto">
          <table class="tabela-padrao w-full border-collapse">
            <thead class="sticky top-0 z-10">
              <tr>
                <th class="px-1.5 py-1">Hora</th>
                <th class="px-1.5 py-1">Nº pagamento</th>
                <th class="px-1.5 py-1">Tipo</th>
                <th class="px-1.5 py-1">Pedido</th>
                <th class="px-1.5 py-1">Bruto</th>
                <th class="px-1.5 py-1">Tarifa</th>
                <th class="px-1.5 py-1">Frete</th>
                <th class="px-1.5 py-1">Parc.</th>
                <th class="px-1.5 py-1">Débito</th>
                <th class="px-1.5 py-1">Crédito</th>
                <th class="px-1.5 py-1">Saldo</th>
                <th class="px-1.5 py-1">Conciliação</th>
                <th class="px-1.5 py-1">Quem / quando</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="loading && !dados"><td colspan="13" class="py-8 text-center text-muted-foreground"><Loader2 class="mr-1 inline size-4 animate-spin" /> carregando…</td></tr>
              <tr v-else-if="erro"><td colspan="13" class="py-8 text-center text-red-600">{{ erro }}</td></tr>
              <tr v-else-if="dados && !movimentosVisiveis.length"><td colspan="13" class="py-8 text-center text-muted-foreground">{{ dados.totais.linhas ? (dados.movimentos.length ? 'só reservas neste dia (escondidas)' : 'nada com esse filtro') : (props.plataforma === 'tiktok' ? 'nenhum extrato da TikTok neste dia (ela fecha um extrato por dia à meia-noite UTC; o robô lê às 06:00, pago ou não — "Sincronizar agora" busca o que já saiu)' : props.plataforma === 'amazon' ? 'nenhum lançamento da Amazon neste dia (os pedidos entram 3 a 4 dias depois do envio; "Sincronizar agora" relê os últimos dias)' : props.plataforma === 'temu' ? 'nenhum lançamento da Temu neste dia (o robô lê a tela dela às 06:00; "Sincronizar agora" pede uma leitura nova)' : 'nenhum movimento lido neste dia (o extrato é lido de madrugada; "Sincronizar agora" pede o de ontem)') }}</td></tr>
              <tr
                v-for="m in movimentosVisiveis"
                :key="m.id"
                class="cursor-pointer"
                :aria-selected="selecionado?.id === m.id"
                :class="[rowCls(m), selecionado?.id === m.id && 'outline outline-2 -outline-offset-2 outline-primary']"
                @click="abrir(m)"
              >
                <td class="whitespace-nowrap px-1.5 py-1 text-center tabular-nums">{{ fmtHora(m.data) }}</td>
                <!-- reserva da Temu: o "pagamento" é o nº do saque (31 letras), que empurrava os valores pra fora da tela; ele aparece no detalhe da linha -->
                <td class="whitespace-nowrap px-1.5 py-1" :title="m.pagamento_id || undefined">{{ m.tipo === 'reserva_temu' ? '' : m.pagamento_id }}</td>
                <td class="whitespace-nowrap px-1.5 py-1">{{ m.tipo_label }}<span v-if="m.descricao && m.descricao !== m.tipo" class="ml-1 text-muted-foreground">{{ m.descricao }}</span><span v-if="(m.pago_com_reserva || 0) > 0.005" class="ml-1 rounded bg-amber-100 px-1 text-[10px] font-semibold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" title="essa parte da fatura foi paga com o dinheiro que o Mercado Pago já tinha segurado pra dívida: não saiu do saldo disponível">{{ fmtMoney(m.pago_com_reserva) }} pagos com o segurado</span></td>
                <!-- 17/12 (M-1082): UMA coluna "Pedido": o nº na plataforma do pedido ligado; sem vínculo, o nº da própria linha (cinza) e rateada/sem pedido/? -->
                <td class="whitespace-nowrap px-1.5 py-1" data-celula-pedido>
                  <button v-if="m.pedido_bling" type="button" class="underline decoration-dotted" :title="m.pedido_situacao_label || ''" @click.stop="emit('ver-pedido', m.pedido_bling, m.pedido_numeroloja || '')">{{ m.pedido_numeroloja || m.pedido_bling }}</button>
                  <template v-else>
                    <span v-if="m.pedido_marketplace" class="mr-1 text-muted-foreground">{{ m.pedido_marketplace }}</span>
                    <span v-if="m.classificacao === CLASSIFICACAO_RATEADO" class="text-muted-foreground" title="rateada entre pedidos: a parte de cada um sai do Sobrou dele">rateada</span>
                    <span v-else-if="m.classificacao" class="text-muted-foreground">sem pedido</span>
                    <span v-else class="text-muted-foreground">?</span>
                  </template>
                  <span v-if="m.pack_id"> · pack</span>
                </td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums">{{ fmtMoney(m.bruto, '') }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums">{{ m.tarifa ? fmtMoney(Math.abs(m.tarifa)) : '' }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums">{{ m.frete ? fmtMoney(Math.abs(m.frete)) : '' }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums">{{ m.parcelamento ? fmtMoney(Math.abs(m.parcelamento)) : '' }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums text-red-600">{{ m.debito ? fmtMoney(m.debito) : '' }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums text-emerald-700">{{ m.credito ? fmtMoney(m.credito) : '' }}</td>
                <td class="whitespace-nowrap px-1.5 py-1 tabular-nums">{{ fmtMoney(m.saldo_apos, '') }}</td>
                <td class="whitespace-nowrap px-1.5 py-1"><span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="statusCls(m.status)">{{ STATUS_MOV[m.status]?.dot || '●' }} {{ statusLabel(m.status) }}<template v-if="m.classificacao && m.status !== 'anterior'"> · {{ rotuloClassificacao(m) }}</template></span></td>
                <td class="whitespace-nowrap px-1.5 py-1">
                  <template v-if="m.vinculado_por">{{ m.vinculado_por }} {{ fmtDiaHora(m.vinculado_em) }}</template>
                  <template v-else-if="m.status === 'divergente'">pedido {{ m.pedido_situacao_label }}</template>
                  <template v-else-if="m.pedido_bling || m.classificacao">robô</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="dados" class="grid grid-cols-3 border-t text-[11px] md:grid-cols-6">
          <div class="px-2 py-1.5"><div class="text-muted-foreground">{{ rodape.inicial }}</div><b class="text-xs tabular-nums">{{ fmtMoney(dados.totais.saldo_inicial) }}</b></div>
          <div class="px-2 py-1.5"><div class="text-muted-foreground">{{ rodape.creditos }}</div><b class="text-xs tabular-nums text-emerald-700">+ {{ fmtMoney(dados.totais.creditos) }}</b></div>
          <div class="px-2 py-1.5"><div class="text-muted-foreground">{{ rodape.debitos }}</div><b class="text-xs tabular-nums text-red-600">− {{ fmtMoney(dados.totais.debitos) }}</b></div>
          <div v-if="(dados.totais.fatura_paga_com_reserva || 0) > 0.005" class="px-2 py-1.5" title="a fatura do ML foi cobrada (está nas saídas), mas essa parte foi paga com o dinheiro que o Mercado Pago já tinha segurado pra dívida — não saiu do saldo disponível"><div class="text-muted-foreground">Fatura paga com o segurado</div><b class="text-xs tabular-nums text-amber-700">+ {{ fmtMoney(dados.totais.fatura_paga_com_reserva) }}</b></div>
          <div class="px-2 py-1.5"><div class="text-muted-foreground">{{ rodape.final }}</div><b class="text-xs tabular-nums">{{ fmtMoney(dados.totais.saldo_final) }}</b></div>
          <div class="px-2 py-1.5"><div class="text-muted-foreground">{{ rodape.informado }}</div><b class="text-xs tabular-nums">{{ fmtMoney(dados.totais.saldo_informado) }}</b></div>
          <div class="px-2 py-1.5"><div class="text-muted-foreground">Diferença</div><b class="text-xs tabular-nums" :class="dados.totais.diferenca === null ? '' : Math.abs(dados.totais.diferenca) <= 0.05 ? 'text-emerald-700' : 'text-red-600'">{{ fmtMoney(dados.totais.diferenca) }}<span v-if="dados.totais.diferenca !== null && Math.abs(dados.totais.diferenca) <= 0.05"> ✔ bate</span></b></div>
        </div>
        <div class="border-t px-3 py-1.5 text-[11px] text-muted-foreground">{{ notaRodape }}</div>
      </div>

      <!-- 02/12/2026 (M-239): barra azul-marinho → .nome-tabela (branco, preto, à esquerda) -->
      <div class="flex min-h-0 min-w-0 flex-col rounded border-[0.75px] bg-card">
        <div class="flex items-center justify-between nome-tabela rounded-t px-3 py-1.5">
          <span>{{ selecionado ? 'Movimento' : 'Vincular / classificar' }}</span>
          <span class="text-[11px] font-normal">o destino de cada linha</span>
        </div>
        <div v-if="!selecionado" class="p-6 text-center text-xs text-muted-foreground">clique numa linha pra ver o detalhe, vincular a um pedido ou classificar</div>
        <div v-else class="space-y-2 p-2.5 text-[11px]">
          <div class="rounded border bg-muted/40 px-2 py-1.5">
            <b>{{ fmtDiaHora(selecionado.data) }} · {{ selecionado.tipo_label }}</b>
            <span v-if="selecionado.descricao && selecionado.descricao !== selecionado.tipo" class="text-muted-foreground"> ({{ selecionado.descricao }})</span>
            <div class="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5 text-muted-foreground">
              <span>pagamento <b class="text-foreground">{{ selecionado.pagamento_id || '—' }}</b></span>
              <span>nº na plataforma <b class="text-foreground">{{ selecionado.pedido_marketplace || '—' }}</b><span v-if="selecionado.pack_id"> · pack {{ selecionado.pack_id }}</span></span>
              <span>bruto <b class="text-foreground">{{ fmtMoney(selecionado.bruto) }}</b></span>
              <span>SKU <b class="text-foreground">{{ selecionado.sku || '—' }}</b></span>
              <span>crédito <b class="text-emerald-700">{{ fmtMoney(selecionado.credito) }}</b></span>
              <span>débito <b class="text-red-600">{{ fmtMoney(selecionado.debito) }}</b></span>
            </div>
            <div class="mt-1"><span class="rounded px-1.5 py-0.5 font-bold" :class="statusCls(selecionado.status)">{{ statusLabel(selecionado.status) }}<template v-if="selecionado.classificacao && selecionado.status !== 'anterior'"> · {{ rotuloClassificacao(selecionado) }}</template></span></div>
          </div>

          <div v-if="selecionado.pedido_bling" class="rounded border px-2 py-1.5">
            Vinculado ao pedido <button type="button" class="font-bold underline decoration-dotted" data-vinculado-pedido @click="emit('ver-pedido', selecionado.pedido_bling!, selecionado.pedido_numeroloja || '')">{{ selecionado.pedido_numeroloja || selecionado.pedido_bling }}</button>
            <span v-if="selecionado.pedido_situacao" class="ml-1 rounded px-1.5 py-0.5 font-bold" :class="sitCls(selecionado.pedido_situacao)">{{ selecionado.pedido_situacao_label }}</span>
            <div v-if="selecionado.vinculado_por" class="text-muted-foreground">por {{ selecionado.vinculado_por }} em {{ fmtDiaHora(selecionado.vinculado_em) }}</div>
            <button v-if="canEdit && !dados?.fechado" type="button" class="mt-1 rounded border px-2 py-0.5 font-semibold hover:bg-muted" :disabled="salvando" @click="marcar({ desvincular: true })">Desvincular</button>
          </div>
          <div v-if="!selecionado.pedido_bling && !selecionado.classificacao && selecionado.vinculado_por" class="rounded border border-amber-300 bg-amber-50 px-2 py-1.5 text-amber-900 dark:bg-amber-950/20 dark:text-amber-200">
            desvinculada à mão por {{ selecionado.vinculado_por }} em {{ fmtDiaHora(selecionado.vinculado_em) }} — o robô não religa; vincule a outro pedido ou classifique
          </div>

          <!-- 19/11 (tarefa 14): linha rateada entre pedidos — sem Vincular/Classificar; só o Desfazer tira -->
          <div v-if="linhaRateada" class="space-y-1 rounded border border-indigo-200 bg-indigo-50/60 px-2 py-1.5 dark:border-indigo-900 dark:bg-indigo-950/30" data-linha-rateada>
            <div class="flex items-start gap-1.5 font-bold"><Split class="mt-px size-3.5 shrink-0" aria-hidden="true" /><span data-texto-rateada>{{ textoDaRateada }}</span></div>
            <div v-if="rateioLendo" class="text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" /> lendo o rateio…</div>
            <template v-else-if="rateioDaLinha">
              <div class="text-muted-foreground">{{ fmtMoney(rateioDaLinha.valor_total) }} · {{ rotuloCriterio(rateioDaLinha.criterio).toLowerCase() }}<template v-if="rateioDaLinha.descricao"> · {{ rateioDaLinha.descricao }}</template> · a parte de cada pedido sai do Sobrou dele</div>
              <div v-if="temPedidoCancelado(rateioDaLinha)" class="text-amber-800 dark:text-amber-300" data-aviso-pedido-cancelado>um pedido deste rateio deixou de ser venda depois (cancelado, devolvido, estornado ou saiu da conta): a parte continua nele. Para dividir de novo, use Refazer no Raio-X do pedido.</div>
            </template>
            <div v-else class="text-muted-foreground">{{ selecionado.rateio ? 'não consegui ler os pedidos deste rateio agora: leia de novo' : 'não achei o rateio desta linha: leia de novo' }}</div>
            <div v-if="!rateioLendo && (rateioDaLinha || (canEdit && !desfazendo && idRateioDaLinha))" class="flex flex-wrap gap-x-3">
              <button v-if="rateioDaLinha" type="button" class="underline" data-ver-pedidos-rateio @click="verPartes = !verPartes">{{ verPartes ? 'esconder pedidos' : 'ver pedidos' }}</button>
              <button v-if="canEdit && !desfazendo && idRateioDaLinha" type="button" class="font-semibold text-red-700 underline dark:text-red-400" data-desfazer-rateio @click="pedirDesfazer()">Desfazer</button>
            </div>
            <div v-if="verPartes && rateioDaLinha" class="max-h-40 overflow-auto rounded border bg-card" data-partes-rateio>
              <div v-for="p in rateioDaLinha.partes || []" :key="p.pedido_bling" class="flex items-center justify-between gap-2 border-b px-2 py-0.5 tabular-nums last:border-b-0">
                <button type="button" class="font-bold underline decoration-dotted" data-ver-pedido-parte @click="emit('ver-pedido', p.pedido_bling, p.numeroloja || '')">{{ p.numeroloja || p.pedido_bling }}</button>
                <span v-if="p.situacao" class="rounded px-1 text-[10px] font-bold" :class="sitCls(p.situacao)">{{ p.situacao_label || p.situacao }}</span>
                <span class="ml-auto text-red-600">− {{ fmtMoney(p.valor) }}</span>
              </div>
            </div>
            <div v-if="desfazendo" class="space-y-1.5 rounded border border-amber-300 bg-amber-50 px-2 py-1.5 dark:bg-amber-950/20" data-caixa-desfazer>
              <div class="font-semibold">Desfazer o rateio? A linha volta como estava e o Sobrou dos pedidos é refeito.</div>
              <input v-model="motivoDesfazer" placeholder="motivo (obrigatório, ex.: rateado no período errado)" class="w-full rounded border bg-background px-2 py-1 text-[11px]" data-motivo-desfazer @keyup.enter="confirmarDesfazer()" />
              <div v-if="erroDesfazer" class="text-red-700 dark:text-red-300" role="alert" data-erro-desfazer>{{ erroDesfazer }}</div>
              <div class="flex flex-wrap gap-1.5">
                <button type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground disabled:opacity-50" :disabled="enviandoDesfazer" data-confirmar-desfazer @click="confirmarDesfazer()">Desfazer rateio</button>
                <button type="button" class="px-2 py-1 text-muted-foreground hover:underline" :disabled="enviandoDesfazer" @click="desfazendo = false">cancelar</button>
              </div>
            </div>
          </div>

          <div v-if="dados?.fechado" class="rounded border bg-muted/60 px-2 py-1.5 text-muted-foreground">
            <Lock class="mr-1 inline size-3.5" /> dia fechado por {{ dados.fechado.por }} em {{ fmtDiaHora(dados.fechado.em) }}: pra vincular, classificar ou desvincular, clique em Reabrir lá em cima.<template v-if="podeRatearLinha || (linhaRateada && canEdit)"> Ratear entre pedidos (e desfazer) pode sem reabrir: não muda o saldo do dia.</template>
          </div>
          <template v-if="canEdit && !dados?.fechado && !selecionado.pedido_bling && !linhaRateada">
            <div class="font-bold text-[#1f3a5f] dark:text-slate-200">Vincular a um pedido</div>
            <div class="flex gap-1.5">
              <input v-model="pedidoInput" placeholder="nº do pedido na plataforma" class="w-full rounded border bg-background px-2 py-1" @keyup.enter="pedidoInput.trim() && marcar({ pedido_bling: pedidoInput.trim() })" />
              <button type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground disabled:opacity-50" :disabled="salvando || !pedidoInput.trim()" @click="marcar({ pedido_bling: pedidoInput.trim() })">Vincular</button>
            </div>
            <div v-if="sugLoading" class="text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" /> procurando sugestões…</div>
            <template v-else-if="sugestoes.length">
              <div class="text-muted-foreground">sugestões do robô:</div>
              <button
                v-for="s in sugestoes"
                :key="s.pedido_bling"
                type="button"
                class="flex w-full items-center justify-between rounded border px-2 py-1 text-left hover:bg-muted"
                :class="s.motivo === 'mesmo pagamento' && 'border-emerald-400 bg-emerald-50 dark:bg-emerald-950/20'"
                :disabled="salvando"
                @click="marcar({ pedido_bling: s.pedido_bling })"
              >
                <span><b>{{ s.numeroloja || s.pedido_bling }}</b><span v-if="s.data_pedido" class="text-muted-foreground"> · {{ fmtDia(s.data_pedido) }}</span><span v-if="s.total !== null" class="text-muted-foreground"> · {{ fmtMoney(s.total) }}</span></span>
                <span class="rounded bg-muted px-1.5 py-0.5 text-[10px] font-bold">{{ s.motivo }}</span>
              </button>
            </template>
            <div v-else class="text-muted-foreground">nenhuma sugestão: digite o pedido ou classifique</div>
            <div class="font-bold text-[#1f3a5f] dark:text-slate-200">Ou classificar sem pedido</div>
            <div class="flex flex-wrap gap-1">
              <button v-for="c in dados?.classificacoes || []" :key="c.key" type="button" class="rounded border px-2 py-0.5 font-semibold hover:bg-muted" :class="selecionado.classificacao === c.key && 'bg-muted'" :disabled="salvando" @click="marcar({ classificacao: c.key })">{{ c.label }}</button>
            </div>
          </template>
          <div v-else-if="!canEdit && !dados?.fechado" class="text-muted-foreground">você só pode ver; vincular e classificar pede permissão de edição</div>
          <!-- 19/11 (tarefa 14): fora do bloco de cima, que some com o dia fechado -->
          <template v-if="podeRatearLinha">
            <div class="font-bold text-[#1f3a5f] dark:text-slate-200">Ou ratear entre pedidos</div>
            <div class="flex flex-wrap items-center gap-1.5" data-ratear-linha>
              <button type="button" class="inline-flex items-center gap-1 rounded border px-2 py-0.5 font-semibold hover:bg-muted" :disabled="salvando" data-abrir-rateio @click="abrirRateio()"><Split class="size-3.5" aria-hidden="true" /> Ratear entre pedidos…</button>
              <span class="text-muted-foreground">divide {{ fmtMoney((selecionado.debito || 0) - (selecionado.credito || 0)) }} entre pedidos desta conta: a parte de cada um sai do Sobrou dele<template v-if="dados?.fechado"> · pode com o dia fechado</template></span>
            </div>
          </template>
        </div>
      </div>
    </div>

    <ConciliacaoRateio
      v-if="rateioAberto"
      v-model:aberto="rateioAberto"
      :loja="dados?.loja || loja"
      :integration-id="integrationId"
      :linhas="rateioLinhas"
      :de="rateioPeriodo.de"
      :ate="rateioPeriodo.ate"
      :inicio="dados?.inicio"
      :can-edit="canEdit"
      @rateado="aposRatear"
      @recarregar="aposRatear"
    />
  </div>
</template>
