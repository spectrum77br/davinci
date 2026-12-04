<script setup lang="ts">
/**
 * Marketing › Conferência Shopee (06/10/2026).
 *
 * O relatório que o conferencia.js montava à mão, agora no DaVinci: o robô do
 * Mac coleta loja por loja (segunda e quarta, as duas com a semana fechada de
 * domingo a sábado — até 30/10/2026 era terça semanal e quinta parcial, semana
 * segunda a domingo) e o servidor congela o relatório quando a última loja chega. Esta
 * aba LÊ esse relatório congelado (contrato §5) — as contas, os "—" e as cores
 * das variações saem de lib/conferencia.ts, que segue as mesmas regras do
 * Excel/CSV/MD/HTML e do Threema. Enquanto uma rodada coleta, a tela relê a cada
 * 20 s, só com a aba visível e montada.
 *
 * 07/10/2026: o Resumo virou a planilha antiga do dono ("mais ou menos desse
 * jeito"): métrica × (semana × Celular/Eletro/Mala/Geral — ordem da M-23,
 * 23/11/2026), semanas da mais velha pra mais nova, e o bloco Variação
 * (semana atual × anterior) no fim.
 * As linhas e colunas saem de planilhaResumo() (lib/conferencia.ts), o mesmo
 * desenho do Excel e do HTML.
 *
 * 07/10/2026 (tarde): o mesmo relatório para o Mercado Livre e a Amazon — um
 * por marketplace, escolhido no seletor Shopee | Mercado Livre | Amazon (vai
 * pra URL como ?conf=ml / ?conf=amazon; sem nada = Shopee). No ML e na Amazon
 * quem coleta é o servidor (vendas do Bling + Ads pela API), sem AdsPower. O
 * que o marketplace não dá vem em `relatorio.estados` e a célula mostra "não
 * coletado" / "não se aplica" / "aguardando acesso" numa pílula cinza, no
 * lugar do "—" (que continua sendo "faltou o dado").
 *
 * 08/10/2026: as abas Mercado Livre e Shopee da página saíram; o heatmap de
 * horários de cada uma veio pra cá (MarketingHorarios), embaixo do relatório
 * do mesmo marketplace.
 *
 * 04/12/2026 (pedido do Marco): a Conferência saiu do Marketing e virou a
 * sub-aba "Conferência" da Tabela de Preços (pages/pricing/[tab].vue,
 * /pricing/conferencia), que é por departamento. A permissão é a mesma
 * (`marketing`).
 *
 * 04/12/2026 (M-425): a plataforma (Shopee | Mercado Livre | Amazon | TikTok) e
 * o que aparece dela (Resumo | Horário | Conferência) são abas, montadas pelo
 * components/PrecosConferencia.vue. Saíram o menu Relatório, o botão do Threema
 * (quem recebe fica em Cadastros › Envios Threema), Recalcular, o título e os
 * avisos de baixo. O Resumo mostra o semanal pronto mais novo da plataforma (ou
 * o relatório do link, ?execucao=); a rodada coletando não troca a tabela. O
 * TikTok ainda não tem relatório no servidor: mostra tudo "—".
 *
 * 04/12/2026 (M-427): a barra Layout | Excel | Atualizar | "Atualizado em". O
 * Layout escolhe os centros de custo (abre só com o departamento aberto na Tabela
 * de Preços) e o modo de exibição; o Atualizar, por plataforma ou Geral, ficou no
 * lugar do Tipo e do Gerar agora.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertTriangle, Ban, ChevronDown, ChevronRight, Download, FileCode, FileJson, FileText, Loader2, RefreshCw,
} from 'lucide-vue-next'
import { PopoverClose, PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { apiErrMsg } from '~/lib/apiError'
import {
  ERROS_CONFERENCIA, GRUPOS_PLANILHA,
  coletaTerminou, dataHoraBr, ddmm, grupoDoDepartamento, horaBr, infoPlataforma, nomeArquivo, nomeDoCabecalho,
  planilhaResumo, plataformaValida, rotuloStatusColeta, tituloRelatorio, tomStatusColeta,
  type Coleta, type ContaConferencia, type Cor, type DetalheExecucao, type ExecucaoResumo, type Formato,
  type IntegracaoConferencia, type Plataforma, type SemanaPeriodo,
} from '~/lib/conferencia'
import { isoToday } from '~/lib/date'

// Quem monta é o components/PrecosConferencia.vue, que tem as abas:
//  - plataforma: a aba aberta (trocou, a tela troca para o relatório da nova);
//  - aba: o que mostrar dela;
//  - departamento: o aberto na Tabela de Preços (o slug do ?dept=);
//  - centros: os botões de departamento dela, A–Z: os centros de custo do Layout
//    (sem /api/segments, a lista fixa da página, sem o segmentId).
type Centro = { slug: string; nome: string; segmentId: string }
const props = defineProps<{
  plataforma: Plataforma | 'tiktok'
  aba: 'resumo' | 'horario' | 'conferencia'
  departamento?: string
  centros: Centro[]
}>()
// O relatório do link é de outro marketplace: quem monta abre a aba dele.
const emit = defineEmits<{ 'outra-plataforma': [p: Plataforma] }>()

const { api } = useApi()
const toasts = useToasts()
const canEdit = useCan('marketing', 'edit')
const route = useRoute()
const router = useRouter()

// O prefixo continua o da Shopee (o router é um só): o marketplace vai no
// ?plataforma= da lista e das contas.
const BASE = '/api/marketing/conferencia-shopee'
// Enquanto coleta, relê a cada 20 s (contrato da tela).
const INTERVALO_ACOMPANHAMENTO = 20_000
const ID_VALIDO = /^[0-9a-f-]{36}$/i

// Classes por extenso pro Tailwind enxergar (lib/ não é varrido).
const COR: Record<Cor, string> = {
  verde: 'text-emerald-600 dark:text-emerald-400',
  vermelho: 'text-red-600 dark:text-red-400',
  cinza: 'text-muted-foreground',
}
const PILL_TOM: Record<string, string> = {
  ok: 'pill-success', alerta: 'pill-warning', erro: 'pill-danger', andamento: 'pill-info', neutro: 'pill-muted',
}
const ROTULO_GRUPO: Record<string, string> = { celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }
const FORMATOS: { fmt: Formato; rotulo: string; icone: any; dica: string }[] = [
  { fmt: 'xlsx', rotulo: 'Excel', icone: Download, dica: 'Planilha com as 4 semanas' },
  { fmt: 'csv', rotulo: 'CSV', icone: FileText, dica: 'Separado por ";" com vírgula decimal (abre no Excel)' },
  { fmt: 'md', rotulo: 'MD', icone: FileText, dica: 'Texto (Markdown)' },
  { fmt: 'json', rotulo: 'JSON', icone: FileJson, dica: 'Dados brutos do relatório' },
  { fmt: 'html', rotulo: 'HTML', icone: FileCode, dica: 'Abre o relatório numa aba nova (dá pra imprimir)' },
]
// Na tela só o Excel (pedido de 07/10/2026: "só o resumo"). Os outros formatos
// seguem na API para quem precisar dos dados.
const FORMATOS_NA_TELA = FORMATOS.filter((f) => f.fmt === 'xlsx')

// Quem coleta em cada marketplace, nas frases da tela: na Shopee é o robô do
// Mac pelo AdsPower; no ML e na Amazon é o servidor, pelas APIs e pelo Bling.
const COLETA_TXT: Record<Plataforma, string> = {
  shopee: 'O robô do Mac abre uma conta por vez.',
  ml: 'O servidor lê uma conta por vez: vendas e Ads pela API do Mercado Livre.',
  amazon: 'O servidor lê uma conta por vez: só as vendas (o Ads da Amazon ainda aguarda acesso).',
}

// ---------- Layout: os centros de custo marcados e o modo de exibição (M-427)
// Valem para as 4 plataformas e as 3 abas; recarregar a página volta ao padrão.

const slugsMarcados = ref<string[]>([])
const centrosMarcados = computed(() => props.centros.filter((c) => slugsMarcados.value.includes(c.slug)))
const filtroLigado = computed(() => centrosMarcados.value.length < props.centros.length)

function marcarCentros(quais: Centro[]) {
  slugsMarcados.value = quais.map((c) => c.slug)
}
// Só o departamento aberto na Tabela de Preços; sem ele na lista, todos.
watch(() => props.departamento, (slug) => {
  const dele = props.centros.filter((c) => c.slug === slug)
  marcarCentros(dele.length ? dele : props.centros)
}, { immediate: true })

type Modo = 'diario' | 'semanal' | 'quinzenal' | 'mensal'
const MODOS: { chave: Modo; rotulo: string }[] = [
  { chave: 'diario', rotulo: 'Diário' },
  { chave: 'mensal', rotulo: 'Mensal' },
  { chave: 'quinzenal', rotulo: 'Quinzenal' },
  { chave: 'semanal', rotulo: 'Semanal' },
]
const modo = ref<Modo>('semanal')

// A linha do Layout com as opções à vista (uma por vez).
const linhaAberta = ref<'centros' | 'modo' | null>(null)
function abrirLinha(l: 'centros' | 'modo') {
  linhaAberta.value = linhaAberta.value === l ? null : l
}

// O grupo do relatório, com um centro só marcado.
const grupo = computed(() => {
  const [c, outro] = centrosMarcados.value
  return outro ? null : grupoDoDepartamento(c?.slug)
})

// ---------- o relatório do Resumo

const execucoes = ref<ExecucaoResumo[]>([])
const listaCarregada = ref(false)
const erro = ref<string | null>(null)
const detalhe = ref<DetalheExecucao | null>(null)
const carregandoDetalhe = ref(false)

const rel = computed(() => detalhe.value?.relatorio ?? null)
// A primeira leitura da plataforma (o TikTok não tem o que ler).
const carregando = computed(() =>
  props.plataforma !== 'tiktok' && !detalhe.value && (!listaCarregada.value || carregandoDetalhe.value))

// O semanal pronto mais novo da plataforma (parcial e coletando não entram na tabela).
const semanalPronto = computed(() => execucoes.value.find((e) => e.status === 'pronto' && e.tipo === 'semanal')?.id)

/** A lista das rodadas da plataforma aberta; false = não deu (ou trocou de plataforma no caminho). */
async function carregarLista(): Promise<boolean> {
  const p = props.plataforma
  try {
    const r = await api<ExecucaoResumo[]>(`${BASE}/execucoes?limite=30&plataforma=${p}`)
    if (desmontado || p !== props.plataforma) return false
    const antes = semanalPronto.value
    execucoes.value = Array.isArray(r) ? r : []
    // Na releitura: ficou pronto um semanal que a tela ainda não conhecia.
    if (listaCarregada.value && semanalPronto.value && semanalPronto.value !== antes) semanalNovo()
    return true
  } catch (e: any) {
    if (p === props.plataforma) erro.value = apiErrMsg(e, ERROS_CONFERENCIA)
    return false
  }
}

// Relatório pedido duas vezes seguidas: a resposta velha pode chegar depois da
// nova. Só a última chamada escreve na tela.
let geracao = 0
// O relatório do link que é de outro marketplace, até a aba dele abrir.
let linkDeOutra = ''

function mostrarSemanal() {
  if (semanalPronto.value) void carregarRelatorio(semanalPronto.value)
}

/** Ficou pronto um semanal com a tela aberta: passa a ser o da tabela, no lugar até do relatório do link. */
function semanalNovo() {
  toasts.success('Conferência pronta', 'O Resumo já mostra a semana nova.')
  const { execucao: doLink, ...query } = route.query
  if (doLink) void router.replace({ query })
  mostrarSemanal()
}

async function carregarRelatorio(id: string, doLink = false) {
  const minha = ++geracao
  carregandoDetalhe.value = true
  erro.value = null
  try {
    const r = await api<DetalheExecucao>(`${BASE}/execucoes/${encodeURIComponent(id)}`)
    if (minha !== geracao) return
    const dele = plataformaValida(r.execucao?.plataforma)
    if (doLink && dele && dele !== props.plataforma) {
      linkDeOutra = id
      return emit('outra-plataforma', dele)
    }
    if (doLink && !r.relatorio) return mostrarSemanal()
    detalhe.value = r
  } catch (e: any) {
    if (minha !== geracao) return
    // Link de uma rodada que não existe mais: o semanal mais novo no lugar.
    if (doLink && e?.statusCode === 404) return mostrarSemanal()
    detalhe.value = null
    erro.value = apiErrMsg(e, ERROS_CONFERENCIA)
  } finally {
    if (minha === geracao) carregandoDetalhe.value = false
  }
}

/** `pedida`: o relatório do link (?execucao=, o do aviso do Threema). */
async function iniciar(pedida = String(route.query.execucao || '')) {
  const p = props.plataforma
  erro.value = null
  listaCarregada.value = false
  if (p === 'tiktok') return
  const leu = await carregarLista()
  // Trocou de plataforma enquanto lia: quem manda agora é o iniciar() da nova.
  if (p !== props.plataforma) return
  listaCarregada.value = true
  if (leu) void (ID_VALIDO.test(pedida) ? carregarRelatorio(pedida, true) : mostrarSemanal())
}

/** Relê a lista; se a tela estava em "Não consegui carregar", começa de novo. */
async function reler() {
  if (erro.value && !detalhe.value) await iniciar()
  else await carregarLista()
}

// Trocou a aba da plataforma: tudo da outra sai da tela (lista, relatório,
// andamento) e entra o semanal mais novo desta, ou o relatório do link que
// trouxe a pessoa para cá.
watch(() => props.plataforma, () => {
  const pedida = linkDeOutra
  linkDeOutra = ''
  geracao++
  execucoes.value = []
  detalhe.value = null
  carregandoDetalhe.value = false
  void iniciar(pedida)
})

// ---------- a rodada coletando (relê a cada 20 s, só com a aba visível)

const emAndamento = computed(() => execucoes.value.find((e) => e.status === 'coletando') ?? null)
const andamento = ref<DetalheExecucao | null>(null)
const coletas = computed<Coleta[]>(() => andamento.value?.coletas ?? [])

let timer: number | undefined
let desmontado = false
async function acompanhar() {
  window.clearTimeout(timer)
  const id = emAndamento.value?.id
  if (andamento.value?.execucao.id !== id) andamento.value = null
  if (!id || document.visibilityState === 'hidden') return
  try {
    const r = await api<DetalheExecucao>(`${BASE}/execucoes/${encodeURIComponent(id)}`)
    if (desmontado || id !== emAndamento.value?.id) return
    if (r.execucao.status !== 'coletando') return terminou(r)
    andamento.value = r
  } catch {
    // Falhou uma releitura: a próxima resolve.
    if (desmontado || id !== emAndamento.value?.id) return
  }
  window.clearTimeout(timer)
  timer = window.setTimeout(acompanhar, INTERVALO_ACOMPANHAMENTO)
}
watch(() => emAndamento.value?.id, acompanhar)

/** A rodada acabou: o semanal que ficou pronto passa a ser o da tabela; parcial e cancelada, não. */
function terminou({ execucao }: DetalheExecucao) {
  execucoes.value = execucoes.value.map((e) => (e.id === execucao.id ? execucao : e))
  if (execucao.status !== 'pronto') return
  if (execucao.tipo === 'semanal') return semanalNovo()
  toasts.success('Conferência pronta', 'É parcial: o Resumo continua na última semana fechada.')
}

/** Voltou para a aba do navegador ou para o Resumo: lê na hora o que mudou enquanto ninguém olhava. */
function voltou() {
  if (emAndamento.value) void acompanhar()
  // Nada coletando: a rodada da agenda pode ter começado (ou acabado) depois de a tela abrir.
  else if (listaCarregada.value && document.visibilityState !== 'hidden') void reler()
}
watch(() => props.aba, (a) => {
  if (a === 'resumo') voltou()
})
onMounted(() => {
  document.addEventListener('visibilitychange', voltou)
  void iniciar()
})
onBeforeUnmount(() => {
  desmontado = true
  window.clearTimeout(timer)
  document.removeEventListener('visibilitychange', voltou)
})

const concluidas = computed(() => coletas.value.filter((c) => coletaTerminou(c.status)).length)
const pctConcluidas = computed(() =>
  coletas.value.length ? Math.round((concluidas.value / coletas.value.length) * 100) : 0,
)
const prazosTxt = computed(() => {
  const e = andamento.value?.execucao
  if (!e) return ''
  const frases: string[] = []
  if (e.esperar_afiliados_ate && e.afiliados_ate) {
    frases.push(`Espera os afiliados de ${ddmm(e.afiliados_ate)} até ${horaBr(e.esperar_afiliados_ate)}.`)
  }
  if (e.corte && e.prazo) {
    frases.push(`Conta nova só começa até ${horaBr(e.corte)}; o que faltar às ${horaBr(e.prazo)} fica de fora.`)
  } else if (e.corte) {
    frases.push(`Conta nova só começa até ${horaBr(e.corte)}.`)
  }
  return frases.join(' ')
})
function detalheColeta(c: Coleta): string {
  const partes: string[] = []
  if (c.erro) partes.push(c.erro)
  if (c.tentativas > 1) partes.push(`${c.tentativas}ª tentativa`)
  if (c.adiamentos > 0) {
    // adiamentos_perfil: só os de perfil em uso; o resto foi espera dos afiliados.
    const perfil = c.adiamentos_perfil ?? 0
    const motivo = perfil >= c.adiamentos ? 'perfil em uso'
      : perfil > 0 ? `${perfil}× perfil em uso, ${c.adiamentos - perfil}× esperando os afiliados`
        : 'esperando os afiliados'
    partes.push(`adiada ${c.adiamentos}× (${motivo})`)
  }
  if (c.concluido_em && coletaTerminou(c.status)) partes.push(`às ${horaBr(c.concluido_em)}`)
  return partes.join(' · ')
}

// ---------- Atualizar (M-424): uma plataforma ou Geral, com o Tipo decidido pelo servidor

const OPCOES_ATUALIZAR = [
  { chave: 'amazon', rotulo: 'Amazon' },
  { chave: 'geral', rotulo: 'Geral' },
  { chave: 'ml', rotulo: 'Mercado Livre' },
  { chave: 'shopee', rotulo: 'Shopee' },
  { chave: 'tiktok', rotulo: 'TikTok' },
]
const AVISO_DA_SITUACAO = { iniciada: 'success', ja_atualizando: 'warning', sem_leitura: 'warning', erro: 'error' } as const
const atualizando = ref(false)

async function atualizar(qual: string) {
  if (atualizando.value) return
  atualizando.value = true
  try {
    // Uma linha por plataforma pedida, com a mensagem pronta.
    const linhas = await api<{ situacao: keyof typeof AVISO_DA_SITUACAO; mensagem: string }[]>(
      `${BASE}/atualizar`, { method: 'POST', body: { plataforma: qual } },
    )
    for (const l of linhas) toasts[AVISO_DA_SITUACAO[l.situacao]](l.mensagem)
    // A rodada nova da plataforma aberta aparece no andamento.
    if (props.plataforma !== 'tiktok') await reler()
  } catch (e: any) {
    toasts.error('Não consegui atualizar', apiErrMsg(e, ERROS_CONFERENCIA))
  } finally {
    atualizando.value = false
  }
}

// A hora dos números da tabela, e não a da última rodada (a parcial não entra nela).
const atualizadoEm = computed(() => `Atualizado em ${dataHoraBr(rel.value?.gerado_em) || '—'}`)

// ---------- a rodada coletando: cancelar

const cancelando = ref(false)

async function cancelar() {
  const e = emAndamento.value
  if (!e || cancelando.value) return
  if (!window.confirm('Cancelar esta conferência? As contas que ainda não foram coletadas ficam de fora e não sai relatório.')) return
  cancelando.value = true
  try {
    await api(`${BASE}/execucoes/${encodeURIComponent(e.id)}/cancelar`, { method: 'POST' })
    toasts.success('Conferência cancelada')
    await reler()
  } catch (err: any) {
    toasts.error('Não consegui cancelar', apiErrMsg(err, ERROS_CONFERENCIA))
  } finally {
    cancelando.value = false
  }
}

// ---------- arquivos

const baixando = ref<Formato | null>(null)

// Com responseType 'blob', o erro da API também chega como Blob: lê o JSON dele.
async function lerErroDeArquivo(e: any): Promise<any> {
  if (typeof Blob === 'undefined' || !(e?.data instanceof Blob)) return e
  let data: any = null
  try {
    data = JSON.parse(await e.data.text())
  } catch {
    // corpo que não é JSON (proxy fora do ar, por exemplo): fica a mensagem padrão
  }
  return { data, message: e?.message, status: e?.status, statusCode: e?.statusCode }
}

function salvarBlob(arquivo: Blob, nome: string) {
  const href = URL.createObjectURL(arquivo)
  const a = document.createElement('a')
  a.href = href
  a.download = nome
  document.body.appendChild(a)
  a.click()
  a.remove()
  // Revogar na hora corta o download em alguns navegadores.
  window.setTimeout(() => URL.revokeObjectURL(href), 60_000)
}

async function baixar(fmt: Formato) {
  const d = detalhe.value
  if (!d?.relatorio || baixando.value) return
  const rotulo = FORMATOS.find((f) => f.fmt === fmt)?.rotulo ?? fmt
  // O HTML abre numa aba nova, aberta JÁ no clique: depois do await o
  // navegador trata como pop-up e bloqueia.
  const aba = fmt === 'html' ? window.open('', '_blank') : null
  // Por departamento, o Excel é o da tela: só a coluna do grupo (?grupo=).
  const g = fmt === 'xlsx' ? grupo.value : null
  let nome = nomeArquivo(d.relatorio.semanas, fmt, props.plataforma, g)
  baixando.value = fmt
  try {
    const blob = await api<Blob>(`${BASE}/execucoes/${encodeURIComponent(d.execucao.id)}/arquivo/${fmt}${g ? `?grupo=${g}` : ''}`, {
      responseType: 'blob',
      onResponse({ response }: { response: Response }) {
        if (response.ok) nome = nomeDoCabecalho(response.headers.get('Content-Disposition')) || nome
      },
    })
    if (aba && !aba.closed) {
      const href = URL.createObjectURL(new Blob([blob], { type: 'text/html;charset=utf-8' }))
      aba.location.href = href
      window.setTimeout(() => URL.revokeObjectURL(href), 60_000)
    } else {
      // Pop-up bloqueado: o HTML vem como arquivo, igual aos outros.
      salvarBlob(blob, nome)
    }
  } catch (e: any) {
    aba?.close()
    toasts.error(`Não deu para baixar o ${rotulo}`, apiErrMsg(await lerErroDeArquivo(e), ERROS_CONFERENCIA))
  } finally {
    baixando.value = null
  }
}

// ---------- a planilha do Resumo

/** As 4 últimas semanas fechadas (domingo a sábado), da mais nova para a mais velha, como no relatório. */
function semanasFechadas(): SemanaPeriodo[] {
  const hoje = new Date(`${isoToday()}T00:00:00Z`)
  const dia = (atras: number) => new Date(hoje.getTime() - atras * 86_400_000).toISOString().slice(0, 10)
  const sabado = hoje.getUTCDay() + 1 // há quantos dias foi o último sábado (no sábado, o da semana passada)
  return [0, 7, 14, 21].map((n) => ({ inicio: dia(sabado + n + 6), fim: dia(sabado + n) }))
}

// As linhas, colunas, textos e cores já prontos. Sem relatório semanal pronto (e no
// TikTok), a mesma tabela com tudo "—".
// Só as colunas dos centros marcados. O Geral soma todos: com algum desmarcado, sai. Centro
// que o relatório não tem (novo): "—".
const planilha = computed(() => {
  const p = planilhaResumo(
    rel.value ?? { semanas: semanasFechadas(), grupos: [], geral: { contas: 0, sem_dados: 0, semanas: [] } },
  )
  if (!p) return p
  const grupos: { chave: string; rotulo: string }[] = centrosMarcados.value.map((c) => ({ chave: c.slug, rotulo: c.nome }))
  if (!filtroLigado.value) grupos.push({ chave: 'geral', rotulo: 'Geral' })
  const colunas = grupos.map((g) => p.grupos.findIndex((x) => x.chave === g.chave))
  return {
    ...p,
    grupos,
    linhas: p.linhas.map((l) => ({
      ...l,
      valores: l.valores.map((semana) => colunas.map((i) => semana[i] ?? '—')),
      variacoes: colunas.map((i) => l.variacoes[i] ?? { texto: '—', cor: 'cinza' as const }),
    })),
  }
})
// Quantas colunas cada semana tem: os centros marcados (e o Geral, com todos).
const colunasPorBloco = computed(() => planilha.value?.grupos.length ?? 0)
// Blocos de colunas no 2º cabeçalho: uma por semana + a Variação.
const blocosCab = computed(() => (planilha.value ? planilha.value.semanas.length + 1 : 0))

// ---------- contas (quem entra, grupo e nome)

const contasAberto = ref(true)
const contas = ref<ContaConferencia[] | null>(null)
const contasCarregando = ref(false)
const contasErro = ref<string | null>(null)
const salvandoConta = ref<string | null>(null)
// Rascunho do nome de cada conta: só vai pro servidor no Enter ou ao sair do campo.
const nomes = ref<Record<string, string>>({})
// ML e Amazon: o mesmo rascunho para o id da loja do Bling.
const lojas = ref<Record<string, string>>({})
// As integrações do DaVinci deste marketplace, para ligar a uma conta (ML/Amazon).
const integracoes = ref<IntegracaoConferencia[] | null>(null)
// Salvamento que falhou (ou foi ignorado): as linhas redesenham e o select e a
// caixinha voltam ao que está salvo — senão mostrariam a escolha que não pegou.
const versaoContas = ref(0)

// M-23 (23/11/2026): as contas por grupo na ordem das colunas da planilha
// (Celular antes de Mala, a ordem alfabética de todas as telas) e, dentro do
// grupo, A–Z. Antes a Mala vinha primeiro.
function posicaoGrupo(g: string): number {
  const i = GRUPOS_PLANILHA.findIndex((x) => x.chave === g)
  return i < 0 ? GRUPOS_PLANILHA.length : i
}
const contasOrdenadas = computed(() => [...(contas.value ?? [])].sort((a, b) =>
  posicaoGrupo(a.grupo) - posicaoGrupo(b.grupo)
  || a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }),
))

async function carregarContas() {
  const p = props.plataforma
  if (p === 'tiktok') {
    contas.value = []
    return
  }
  contasCarregando.value = true
  contasErro.value = null
  if (p !== 'shopee') void carregarIntegracoes(p)
  try {
    const r = await api<ContaConferencia[]>(`${BASE}/contas?plataforma=${p}`)
    if (p !== props.plataforma) return
    // Conta sem cadastro na conferência vem sem id (M-423): não dá para editar aqui, fica fora até a M-431.
    contas.value = (Array.isArray(r) ? r : []).filter((c) => c.id)
    nomes.value = Object.fromEntries(contas.value.map((c) => [c.id, c.nome]))
    lojas.value = Object.fromEntries(contas.value.map((c) => [c.id, c.bling_loja_id ?? '']))
  } catch (e: any) {
    if (p === props.plataforma) contasErro.value = apiErrMsg(e, ERROS_CONFERENCIA)
  } finally {
    if (p === props.plataforma) contasCarregando.value = false
  }
}
async function carregarIntegracoes(p: Plataforma) {
  try {
    const r = await api<IntegracaoConferencia[]>(`${BASE}/contas/integracoes?plataforma=${p}`)
    if (p === props.plataforma) integracoes.value = Array.isArray(r) ? r : []
  } catch {
    // Sem a lista, a tela mostra só o nome da integração ligada (sem o select).
  }
}
const contasNaTela = computed(() => props.aba === 'conferencia' && contasAberto.value && canEdit.value)
watch(contasNaTela, (naTela) => {
  if (naTela && !contas.value && !contasCarregando.value) void carregarContas()
}, { immediate: true })
// Cada marketplace tem as suas contas: trocou, as do outro saem (e as deste
// entram, se a lista estiver na tela).
watch(() => props.plataforma, () => {
  contas.value = null
  nomes.value = {}
  lojas.value = {}
  integracoes.value = null
  contasErro.value = null
  contasCarregando.value = false
  if (contasNaTela.value) void carregarContas()
})
// No ML e na Amazon a conta vem de uma integração do DaVinci (não de um perfil
// do AdsPower): é ela que a tabela mostra.
const contasPorIntegracao = computed(() => props.plataforma === 'ml' || props.plataforma === 'amazon')
/**
 * Conta do ML/Amazon sem a integração do DaVinci ou sem a loja do Bling não tem
 * de onde ler (Ads / vendas): não dá pra colocar na conferência.
 */
function semVinculo(c: ContaConferencia): boolean {
  return contasPorIntegracao.value && (!c.integration_id || !c.bling_loja_id)
}
/** Outra conta da lista já usa essa integração (o servidor recusa com integracao_em_uso). */
function usadaPor(integracaoId: string, contaId: string): string | null {
  return (contas.value ?? []).find((x) => x.id !== contaId && x.integration_id === integracaoId)?.nome ?? null
}

type CamposConta = Partial<Pick<ContaConferencia, 'nome' | 'grupo' | 'ativo' | 'integration_id' | 'bling_loja_id'>>
async function salvarConta(c: ContaConferencia, campos: CamposConta) {
  if (salvandoConta.value) {
    versaoContas.value++
    return
  }
  salvandoConta.value = c.id
  try {
    const r = await api<ContaConferencia>(`${BASE}/contas/${encodeURIComponent(c.id)}`, { method: 'PUT', body: campos })
    const nova: ContaConferencia = r && typeof r === 'object' && 'id' in r ? r : { ...c, ...campos }
    // Trocou de plataforma enquanto salvava: a lista da outra ainda não foi lida e continua assim.
    if (contas.value) contas.value = contas.value.map((x) => (x.id === c.id ? nova : x))
    nomes.value = { ...nomes.value, [c.id]: nova.nome }
    lojas.value = { ...lojas.value, [c.id]: nova.bling_loja_id ?? '' }
    toasts.success('Conta salva', `${nova.nome}: vale a partir da próxima conferência.`)
  } catch (e: any) {
    nomes.value = { ...nomes.value, [c.id]: c.nome }
    lojas.value = { ...lojas.value, [c.id]: c.bling_loja_id ?? '' }
    versaoContas.value++
    toasts.error('Não consegui salvar a conta', apiErrMsg(e, ERROS_CONFERENCIA))
  } finally {
    salvandoConta.value = null
  }
}
/** Integração escolhida no select ('' = desligar). */
function salvarIntegracao(c: ContaConferencia, id: string) {
  const nova = id || null
  if (nova !== (c.integration_id ?? null)) void salvarConta(c, { integration_id: nova })
}
/** Loja do Bling: só número (o servidor recusa o resto); vazio desliga. */
function salvarLoja(c: ContaConferencia) {
  const v = (lojas.value[c.id] ?? '').trim()
  if (v && !/^\d{1,20}$/.test(v)) {
    lojas.value = { ...lojas.value, [c.id]: c.bling_loja_id ?? '' }
    toasts.error('Id da loja inválido', 'O id da loja é só número (ex.: 204438129).')
    return
  }
  if (v !== (c.bling_loja_id ?? '')) void salvarConta(c, { bling_loja_id: v || null })
}
function salvarNome(c: ContaConferencia) {
  const n = (nomes.value[c.id] ?? '').trim()
  if (!n) {
    nomes.value = { ...nomes.value, [c.id]: c.nome }
    return
  }
  if (n !== c.nome) void salvarConta(c, { nome: n })
}

</script>

<template>
  <div class="conferencia min-w-0 space-y-3">
    <!-- a barra das 4 plataformas e das 3 abas (M-427), no desenho da barra da Tabela de Preços -->
    <div class="flex flex-wrap items-center gap-2" data-barra-conferencia>
      <PopoverRoot @update:open="linhaAberta = null">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="filtroLigado && 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground'"
            data-acao="layout"
          >
            Layout
            <ChevronDown class="ml-1 size-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom" align="start" :side-offset="4" :collision-padding="8"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
            data-menu-layout
          >
            <div class="flex h-6 items-center justify-between gap-2 rounded px-1 hover:bg-muted/50">
              Centro de custo
              <button
                type="button"
                class="text-[11px] text-primary hover:underline" :class="filtroLigado ? 'font-bold' : 'font-medium'"
                :aria-expanded="linhaAberta === 'centros'"
                @click="abrirLinha('centros')"
              >
                {{ filtroLigado ? 'Filtro ligado' : 'Filtrar' }}
              </button>
            </div>
            <div v-if="linhaAberta === 'centros'" class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1">
              <div class="flex h-6 items-center gap-2">
                <button type="button" class="text-primary hover:underline" @click="marcarCentros(centros)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarCentros([])">Limpar</button>
              </div>
              <label v-for="c in centros" :key="c.slug" class="flex h-6 cursor-pointer items-center gap-2">
                <input v-model="slugsMarcados" type="checkbox" class="size-4 shrink-0 accent-primary" :value="c.slug">
                <span class="truncate">{{ c.nome }}</span>
              </label>
            </div>
            <template v-if="aba === 'resumo'">
              <div class="flex h-6 items-center justify-between gap-2 rounded px-1 hover:bg-muted/50">
                Modo de exibição
                <button
                  type="button" class="text-[11px] font-bold text-primary hover:underline"
                  :aria-expanded="linhaAberta === 'modo'"
                  @click="abrirLinha('modo')"
                >
                  {{ MODOS.find((m) => m.chave === modo)?.rotulo }}
                </button>
              </div>
              <div v-if="linhaAberta === 'modo'" class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1">
                <!-- escolha única: clicar na marcada não desmarca -->
                <label v-for="m in MODOS" :key="m.chave" class="flex h-6 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox" class="size-4 shrink-0 accent-primary" :checked="modo === m.chave"
                    @change="modo = m.chave; ($event.target as HTMLInputElement).checked = true"
                  >
                  {{ m.rotulo }}
                </label>
              </div>
            </template>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <template v-if="aba === 'resumo'">
        <button
          v-for="f in FORMATOS_NA_TELA" :key="f.fmt"
          type="button" class="btn btn-sm h-7 py-0"
          :title="f.dica" :disabled="!rel || !!baixando"
          @click="baixar(f.fmt)"
        >
          <Loader2 v-if="baixando === f.fmt" class="mr-1 size-4 animate-spin" />
          <component :is="f.icone" v-else class="mr-1 size-4" />
          {{ f.rotulo }}
        </button>
      </template>

      <PopoverRoot v-if="canEdit">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="atualizando" data-acao="atualizar">
            <Loader2 v-if="atualizando" class="mr-1 size-4 animate-spin" />
            <RefreshCw v-else class="mr-1 size-4" />
            Atualizar
            <ChevronDown class="ml-1 size-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom" align="start" :side-offset="4" :collision-padding="8"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
            data-menu-atualizar
          >
            <!-- no celular, 40px como os outros botões do site: o toque já começa a coleta -->
            <PopoverClose
              v-for="o in OPCOES_ATUALIZAR" :key="o.chave"
              class="flex h-6 w-full items-center rounded px-1 hover:bg-muted/50 max-lg:h-10"
              @click="atualizar(o.chave)"
            >
              {{ o.rotulo }}
            </PopoverClose>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <span v-if="aba === 'resumo'" class="text-xs text-muted-foreground" data-atualizado-em>{{ atualizadoEm }}</span>
    </div>

    <template v-if="aba === 'resumo'">
      <!-- andamento da coleta -->
      <section v-if="andamento && plataforma !== 'tiktok'" class="space-y-3 rounded-xl border bg-card p-4">
        <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
          <h3 class="text-sm font-semibold">Coletando as contas</h3>
          <span class="text-xs text-muted-foreground">
            {{ concluidas }} de {{ coletas.length }} concluídas · {{ tituloRelatorio(andamento.execucao.semanas, plataforma) }}
          </span>
          <span class="text-xs text-muted-foreground">· atualiza sozinho a cada 20 s</span>
          <button
            v-if="canEdit"
            type="button" class="btn btn-sm ml-auto h-7 py-0 text-red-600 dark:text-red-400"
            :disabled="cancelando" @click="cancelar"
          >
            <Loader2 v-if="cancelando" class="mr-1 size-3.5 animate-spin" />
            <Ban v-else class="mr-1 size-3.5" />
            Cancelar
          </button>
        </div>
        <p class="text-xs text-muted-foreground">{{ COLETA_TXT[plataforma] }} {{ prazosTxt }}</p>
        <div class="h-1.5 overflow-hidden rounded-full bg-muted">
          <div class="h-full rounded-full bg-primary transition-all" :style="{ width: `${pctConcluidas}%` }" />
        </div>
        <!-- 02/12/2026 (M-239): tabela no padrão do tema (.tabela-padrao) com UMA moldura, a de fora.
             Baixa (rola por dentro): fica aberta a coleta inteira, sem empurrar o Resumo -->
        <div class="max-h-52 overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao apoio w-full min-w-[560px]">
            <thead>
              <tr>
                <th>Conta</th>
                <th>Grupo</th>
                <th>Situação</th>
                <th>Detalhe</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!coletas.length">
                <td colspan="4" class="py-4 text-center text-muted-foreground">Nenhuma conta nesta conferência.</td>
              </tr>
              <tr v-for="c in coletas" :key="c.id">
                <td>{{ c.nome }}</td>
                <td>{{ ROTULO_GRUPO[c.grupo] ?? c.grupo }}</td>
                <td>
                  <span :class="PILL_TOM[tomStatusColeta(c.status)]">
                    <Loader2 v-if="c.status === 'coletando'" class="size-3 animate-spin" />
                    {{ rotuloStatusColeta(c.status, plataforma) }}
                  </span>
                </td>
                <td class="max-w-[24rem] text-left">
                  <span class="line-clamp-2 break-words" :title="detalheColeta(c)">{{ detalheColeta(c) || '—' }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- a tabela, com a primeira carga e o erro no lugar dela -->
      <div v-if="carregando" class="space-y-2" aria-busy="true">
        <div v-for="i in 8" :key="i" class="h-9 animate-pulse rounded-md bg-muted/40" />
      </div>

      <div
        v-else-if="erro && !detalhe"
        class="space-y-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-700 dark:text-amber-400"
      >
        <p class="flex items-center gap-1.5">
          <AlertTriangle class="size-4 shrink-0" /> Não consegui carregar a conferência agora.
        </p>
        <div class="flex flex-wrap items-center gap-3">
          <button class="btn btn-sm" @click="iniciar()">Tentar de novo</button>
          <span class="break-all text-[11px] opacity-80">{{ erro }}</span>
        </div>
      </div>

      <div v-else class="transition-opacity" :class="carregandoDetalhe && 'pointer-events-none opacity-60'">
        <!-- RESUMO no formato da planilha antiga do dono (07/10/2026, "mais ou menos
             desse jeito"): categoria + sub-rótulo, cada semana (da mais velha pra mais
             nova) com os centros marcados (M-427), e a Variação no fim.
             Larga: rola pro lado com as duas colunas de rótulo paradas. -->
        <p v-if="planilha && !colunasPorBloco" class="text-sm text-muted-foreground">Nenhum centro de custo marcado no Layout.</p>
        <div v-else-if="planilha" class="planilha overflow-x-auto rounded border-[0.75px]" :class="['', 'um-grupo', 'dois-grupos'][colunasPorBloco]">
          <table class="tabela-padrao" aria-label="Resumo da conferência por semana e grupo">
            <thead>
              <tr>
                <th class="rotulo-cab" colspan="2" rowspan="2" scope="col">Métrica</th>
                <!-- o texto num span "parado": no celular a célula mesclada (4 colunas) é mais
                     larga que o que sobra ao lado das colunas de rótulo, e a data centrada
                     ficava fora da tela, em cima de números sem semana -->
                <th
                  v-for="s in planilha.semanas" :key="s.indice"
                  :colspan="colunasPorBloco" scope="colgroup" class="semana-cab whitespace-nowrap"
                >
                  <span class="semana-txt">{{ s.rotulo }}</span>
                </th>
                <th :colspan="colunasPorBloco" scope="colgroup" class="semana-cab whitespace-nowrap">
                  <span class="semana-txt">{{ planilha.variacao }}</span>
                </th>
              </tr>
              <tr>
                <template v-for="b in blocosCab" :key="b">
                  <th
                    v-for="g in planilha.grupos" :key="`${b}-${g.chave}`"
                    scope="col" class="grupo-cab whitespace-nowrap" :class="g.chave === 'geral' && 'geral'"
                  >
                    {{ g.rotulo }}
                  </th>
                </template>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(l, k) in planilha.linhas" :key="l.chave">
                <th
                  v-if="l.span" :rowspan="l.span" scope="rowgroup"
                  class="cat" :class="k + l.span >= planilha.linhas.length && 'ultima'"
                >
                  {{ l.categoria }}
                </th>
                <th scope="row" class="sub">{{ l.sub }}</th>
                <!-- métrica que este marketplace não dá ("não coletado", "não se aplica",
                     "aguardando acesso"): a linha inteira com o texto numa pílula cinza, no
                     lugar do número e do "—" -->
                <template v-if="l.estado">
                  <template v-for="(sem, i) in l.valores" :key="i">
                    <td
                      v-for="(v, j) in sem" :key="j"
                      class="estado" :class="planilha.grupos[j]?.chave === 'geral' && 'geral'"
                    >
                      <span class="pill-muted">{{ v }}</span>
                    </td>
                  </template>
                  <td
                    v-for="(v, j) in l.variacoes" :key="`var-${j}`"
                    class="var estado" :class="planilha.grupos[j]?.chave === 'geral' && 'geral'"
                  >
                    <span class="pill-muted">{{ v.texto }}</span>
                  </td>
                </template>
                <template v-else>
                  <template v-for="(sem, i) in l.valores" :key="i">
                    <td
                      v-for="(v, j) in sem" :key="j"
                      class="num" :class="planilha.grupos[j]?.chave === 'geral' && 'geral'"
                    >
                      {{ v }}
                    </td>
                  </template>
                  <td
                    v-for="(v, j) in l.variacoes" :key="`var-${j}`"
                    class="var" :class="[COR[v.cor], planilha.grupos[j]?.chave === 'geral' && 'geral']"
                  >
                    {{ v.texto }}
                  </td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <!-- HORÁRIO: as contas e o mapa dos anúncios de cada uma -->
    <MarketingHorarios v-else-if="aba === 'horario'" :plataforma="plataforma" />

    <!-- CONFERÊNCIA: as contas, quem entra, em que grupo e com que nome (só quem edita) -->
    <p v-else-if="!canEdit" class="rounded-md border p-6 text-center text-sm text-muted-foreground">
      Só quem edita o Marketing vê as contas da conferência.
    </p>
    <section v-else class="rounded-xl border bg-card">
      <button
        class="flex w-full flex-wrap items-center gap-x-2 gap-y-0.5 px-4 py-3 text-left text-sm font-semibold"
        :aria-expanded="contasAberto"
        @click="contasAberto = !contasAberto"
      >
        <ChevronRight class="size-4 shrink-0 transition-transform" :class="contasAberto && 'rotate-90'" />
        Contas da conferência
        <span class="text-xs font-normal text-muted-foreground">{{ plataforma === 'tiktok' ? 'TikTok' : infoPlataforma(plataforma).rotulo }} · quem entra, em que grupo e com que nome</span>
      </button>
      <div v-if="contasAberto" class="space-y-2 border-t p-4">
        <p class="text-xs text-muted-foreground">
          Vale a partir da próxima conferência — relatório já gerado não muda. Eletro não é conta: sai dos produtos de
          eletro das contas de Celular.
          <template v-if="contasPorIntegracao">
            Cada conta {{ infoPlataforma(plataforma).da }} lê o Ads da integração do DaVinci e as vendas da loja; sem as duas
            ligadas, a conta não entra.
          </template>
        </p>
        <div v-if="contasCarregando && !contas" class="space-y-2" aria-busy="true">
          <div v-for="i in 4" :key="i" class="h-9 animate-pulse rounded-md bg-muted/40" />
        </div>
        <div
          v-else-if="contasErro && !contas"
          class="flex flex-wrap items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
        >
          <span>Não consegui carregar as contas ({{ contasErro }}).</span>
          <button class="btn btn-xs" @click="carregarContas">Tentar de novo</button>
        </div>
        <div v-else-if="contas" class="overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao apoio w-full" :class="contasPorIntegracao ? 'min-w-[760px]' : 'min-w-[640px]'">
            <thead>
              <tr>
                <th>Nome no relatório</th>
                <th>Grupo</th>
                <th>Entra na conferência</th>
                <template v-if="contasPorIntegracao">
                  <th>Integração no DaVinci</th>
                  <th>Loja</th>
                </template>
                <template v-else>
                  <th>Perfil AdsPower</th>
                  <th>Conta no DaVinci</th>
                </template>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!contasOrdenadas.length">
                <td colspan="5" class="py-4 text-center text-muted-foreground">{{ plataforma === 'tiktok' ? '—' : 'Nenhuma conta cadastrada.' }}</td>
              </tr>
              <tr v-for="c in contasOrdenadas" :key="`${c.id}:${versaoContas}`" :class="!c.ativo && 'text-muted-foreground'">
                <td>
                  <input
                    v-model="nomes[c.id]"
                    class="campo-celula h-8 w-40 px-2 text-left"
                    maxlength="60"
                    aria-label="Nome no relatório"
                    :disabled="salvandoConta === c.id"
                    @keydown.enter="($event.target as HTMLInputElement).blur()"
                    @change="salvarNome(c)"
                  >
                </td>
                <td>
                  <select
                    :value="c.grupo"
                    class="campo-celula h-8 px-2"
                    aria-label="Grupo"
                    :disabled="salvandoConta === c.id"
                    @change="(e) => salvarConta(c, { grupo: (e.target as HTMLSelectElement).value as 'mala' | 'celular' })"
                  >
                    <option value="celular">Celular</option>
                    <option value="mala">Mala</option>
                  </select>
                </td>
                <td>
                  <label
                    class="inline-flex items-center gap-1.5"
                    :class="semVinculo(c) && !c.ativo ? 'cursor-not-allowed' : 'cursor-pointer'"
                    :title="semVinculo(c) && !c.ativo ? 'Falta ligar a integração do DaVinci e a loja: sem elas não tem de onde ler os números' : undefined"
                  >
                    <input
                      type="checkbox" class="size-4 accent-primary"
                      :checked="c.ativo"
                      :disabled="salvandoConta === c.id || (semVinculo(c) && !c.ativo)"
                      @change="salvarConta(c, { ativo: !c.ativo })"
                    >
                    {{ c.ativo ? 'sim' : 'não' }}
                    <Loader2 v-if="salvandoConta === c.id" class="size-3 animate-spin" />
                  </label>
                </td>
                <template v-if="contasPorIntegracao">
                  <td class="max-w-[18rem]">
                    <!-- a lista das integrações deste marketplace; sem ela (falhou), só o nome -->
                    <select
                      v-if="integracoes"
                      :value="c.integration_id ?? ''"
                      class="campo-celula h-8 w-56 max-w-full px-2"
                      aria-label="Integração no DaVinci"
                      :disabled="salvandoConta === c.id"
                      @change="(e) => salvarIntegracao(c, (e.target as HTMLSelectElement).value)"
                    >
                      <option value="">— sem integração —</option>
                      <option v-if="c.integration_id && !integracoes.some((i) => i.id === c.integration_id)" :value="c.integration_id">
                        {{ c.integracao_nome || 'integração ligada' }}
                      </option>
                      <option v-for="i in integracoes" :key="i.id" :value="i.id" :disabled="!!usadaPor(i.id, c.id)">
                        {{ i.nome }}{{ i.arquivada ? ' (arquivada)' : '' }}{{ usadaPor(i.id, c.id) ? ` — já em ${usadaPor(i.id, c.id)}` : '' }}
                      </option>
                    </select>
                    <template v-else>
                      <span v-if="c.integration_id" class="text-foreground">{{ c.integracao_nome || 'integração ligada' }}</span>
                      <span v-else class="pill-muted">sem integração</span>
                    </template>
                    <span v-if="c.integracao_arquivada" class="pill-warning ml-1">arquivada</span>
                    <span v-if="c.observacao" class="mt-0.5 block whitespace-normal text-[11px] text-muted-foreground" :title="c.observacao">
                      {{ c.observacao }}
                    </span>
                  </td>
                  <td>
                    <input
                      v-model="lojas[c.id]"
                      class="campo-celula h-8 w-28 px-2"
                      inputmode="numeric" maxlength="20" placeholder="id da loja"
                      aria-label="Id da loja"
                      :disabled="salvandoConta === c.id"
                      @keydown.enter="($event.target as HTMLInputElement).blur()"
                      @change="salvarLoja(c)"
                    >
                  </td>
                </template>
                <template v-else>
                  <td class="whitespace-nowrap">{{ c.adspower_user_id || '—' }}</td>
                  <td>{{ c.conta_key || '—' }}</td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* Planilha do Resumo (07/10/2026: categoria + sub-rótulo, semanas lado a lado, as duas
   colunas de rótulo paradas ao rolar pro lado).
   02/12/2026 (M-239): no padrão do tema (.tabela-padrao, globals.css): cabeçalho e linha com
   o mouse na cor do tema, células brancas, sem linha vertical (no lugar da de grupo, 16px no
   início de cada semana) e UMA moldura, a de fora. Saíram o azul-marinho do cabeçalho, o bege
   dos rótulos e do Geral, a grade, a listra, o hover próprio e o escuro (o conteúdo não fica
   mais escuro). Aqui só ficou o que a classe comum não faz: colunas paradas, recuo, largura. */
.conferencia {
  /* largura da coluna da categoria = onde a 2ª coluna parada começa */
  --conf-cat-w: 6.5rem;
  /* largura da 2ª coluna parada: cat + sub = onde a data da semana gruda */
  --conf-sub-w: 11rem;
}
@media (max-width: 639px) {
  .conferencia { --conf-cat-w: 5.75rem; --conf-sub-w: 6.5rem; }
}

/* ── tabelas de apoio (lojas coletando, contas): só o recuo das células ── */
.apoio > thead > tr > th { padding: 0.45rem 0.6rem; }
.apoio > tbody > tr > td { padding: 0.4rem 0.6rem; }

/* campo dentro da tabela (contas): texto simples, sem seta, caixinha só no foco */
.campo-celula {
  appearance: none;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 0.375rem;
  color: inherit;
  font-size: 12px;
  text-align: center;
  text-align-last: center;
}
.campo-celula.text-left { text-align-last: left; }
.campo-celula:focus {
  background: #fff;
  border-color: hsl(var(--ring));
  outline: none;
}

/* ── a planilha do Resumo ──
   border-collapse: separate (cada célula com a sua borda embaixo): com "collapse" a borda
   das colunas paradas fica pra trás ao rolar pro lado. */
.planilha table {
  border-collapse: separate;
  border-spacing: 0;
  min-width: 100%;
}
.planilha th,
.planilha td {
  padding: 0.4rem 0.6rem;
  white-space: nowrap;
}
/* a última categoria (2 linhas) encosta na moldura: sem o traço de baixo */
.planilha tbody .cat.ultima { border-bottom-width: 0; }
/* 16px no início de cada semana (e da Variação), no lugar da linha de grupo: no cabeçalho
   a data e o 1º grupo; no corpo a 1ª de cada 4 células de número (os rótulos são th) */
.planilha:not(.um-grupo) thead th.semana-cab,
.planilha:not(.um-grupo) thead tr:nth-child(2) > th:nth-of-type(4n + 1),
.planilha:not(.um-grupo) tbody td:nth-of-type(4n + 1) {
  padding-left: calc(0.6rem + 16px);
}
/* dois centros marcados (M-427): a 1ª de cada 2 células */
.planilha.dois-grupos thead tr:nth-child(2) > th:nth-of-type(2n + 1),
.planilha.dois-grupos tbody td:nth-of-type(2n + 1) { padding-left: calc(0.6rem + 16px); }
/* um centro só: uma coluna por semana, já separadas — sem o recuo de grupo, e a coluna com
   largura para o número não encostar no vizinho */
.planilha.um-grupo th.semana-cab,
.planilha.um-grupo td { min-width: 8.5rem; }

/* corpo: números no centro; negrito só na coluna Geral */
.planilha td.num,
.planilha td.var { font-variant-numeric: tabular-nums; }
.planilha td.geral { font-weight: 700; }
/* "Métrica" e os rótulos à esquerda */
.planilha thead th.rotulo-cab,
.planilha tbody th { text-align: left; }
.planilha tbody th.cat { vertical-align: middle; }

/* as duas colunas de rótulo ficam paradas ao rolar pro lado: sem sombra, fundo branco
   opaco (o que passa por baixo não aparece) e, com o mouse, a cor do tema como a linha
   (o rótulo de 2 linhas pinta com o mouse em qualquer uma das duas) */
.planilha .rotulo-cab,
.planilha .cat,
.planilha .sub {
  position: sticky;
  z-index: 1;
}
.planilha tbody th { background-color: #fff; }
.planilha tbody tr:hover > th,
.planilha tbody tr:has(+ tr:hover) > th[rowspan="2"] {
  background-color: hsl(var(--tema-cabecalho));
}
.planilha .rotulo-cab {
  left: 0;
  z-index: 2;
}
.planilha .cat {
  left: 0;
  width: var(--conf-cat-w);
  min-width: var(--conf-cat-w);
  max-width: var(--conf-cat-w);
  overflow: hidden;
  text-overflow: ellipsis;
}
.planilha .sub {
  left: var(--conf-cat-w);
  width: var(--conf-sub-w);
  min-width: var(--conf-sub-w);
  max-width: var(--conf-sub-w);
}
/* A data da semana (e o "Variação (…)") fica à vista enquanto o bloco dela
   estiver na tela: gruda logo depois das 2 colunas paradas e não passa da
   borda direita. No desktop, com a tabela no começo, fica centrada como na
   planilha. */
.planilha .semana-txt {
  display: inline-block;
  position: sticky;
  left: calc(var(--conf-cat-w) + var(--conf-sub-w) + 0.6rem);
  right: 0.6rem;
}
@media (max-width: 639px) {
  /* celular: células mais justas e "% investimento / vendas" em 2 linhas, pra as
     duas colunas paradas não comerem a tela dos números */
  .planilha th,
  .planilha td { padding: 0.35rem 0.45rem; }
  .planilha:not(.um-grupo) thead th.semana-cab,
  .planilha:not(.um-grupo) thead tr:nth-child(2) > th:nth-of-type(4n + 1),
  .planilha:not(.um-grupo) tbody td:nth-of-type(4n + 1),
  .planilha.dois-grupos thead tr:nth-child(2) > th:nth-of-type(2n + 1),
  .planilha.dois-grupos tbody td:nth-of-type(2n + 1) { padding-left: calc(0.45rem + 16px); }
  .planilha .sub { white-space: normal; }
  /* data à esquerda, grudada só pela esquerda, e o "Variação (…)" quebrando em
     linhas: mais largo que o que sobra da tela, ele escorregava pra baixo das
     colunas paradas no fim da rolagem e só o fim aparecia */
  .planilha thead th.semana-cab { text-align: left; }
  .planilha .semana-txt {
    left: calc(var(--conf-cat-w) + var(--conf-sub-w) + 0.45rem);
    right: auto;
    max-width: 6.5rem;
    white-space: normal;
  }
}
</style>
