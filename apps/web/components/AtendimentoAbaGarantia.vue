<script lang="ts">
// Aba "Garantia" do Atendimento. M-737 (Prévia 140, 10/12/2026), pedido do dono: "incluir a aba
// garantia abaixo de atendimento"; "Coloque todos esses itens do item 2 em colunas e colunas custo,
// finalizado (sim ou não). Fazer filtros Pesquisa por descrição, centro de custo, finalizado, layout
// com abas faltantes na opção de visualizar e filtrar. Excel, atualizar"; "acrescente nome";
// "incluir coluna defeito"; "prazo… 30 dias… após a data do defeito… como se fosse um cronômetro".
// Uma linha por formulário do SAC do site (GET /api/garantias/sac/formularios), com caixinha:
//   Nome | CPF | E-mail | Telefone | CEP | Endereço | Nota fiscal | Produto descrição | Produto modelo
//   | Centro de custo | Data do defeito | Defeito | Queda | Conexão | Fotos | Vídeo | Prazo | Custo |
//   Finalizado.
// - A venda achada (pela NF do produto ou pelo CPF, M-738) dá a NF, a descrição, o modelo e o centro
//   de custo do Estoque; sem venda, "não reconhecida" (vermelho), o que o cliente digitou em cinza com
//   "(cliente)" e o botão "Vincular venda" (o mesmo vincular de hoje).
// - Prazo = data do defeito + 30 dias, contando sozinho; finalizado, "resolvido em N dias".
// - Finalizado (Sim/Não) na linha: Sim = o encerrar de hoje (o caso ainda sem confirmação é
//   confirmado antes, como o botão Confirmar da tela de Garantia, com o mesmo aviso de garantia
//   vencida); Não = o reabrir. Sem venda achada não finaliza (o encerrar pede a venda).
// - Custo (R$) digitado na linha: ao salvar vai para o Reembolso (linha Manutenção do pedido).
// - M-878 (14/12/2026), pedido do dono: "todos os e-mails trocados com ele… independente da pasta…
//   uma seta para expandir e encolher": a setinha à esquerda do nome (com o Nome oculto no Layout,
//   ao lado da caixinha) abre embaixo da linha os e-mails do cliente (GET /sac/{id}/emails, M-877).
//   Busca na 1ª abertura e guarda; o Atualizar joga fora o guardado e busca de novo as abertas.
import { isoToday } from '~/lib/date'
import { dataHoraBR, type SacAnexo } from '~/lib/garantias'

export const PRAZO_DIAS = 30
export const ROTA = '/api/garantias/sac/formularios'
export const VAZIO = '—'
export const NAO_RECONHECIDA = 'não reconhecida'
export const CENTROS = ['Celular', 'Eletro', 'Mala']

export type Anexo = { id: string; nome: string | null; tipo: string | null; papel: string | null; url: string }
export type Formulario = {
  id: number
  protocolo: string
  recebido_em: string
  nome: string | null
  cpf: string | null
  email: string | null
  telefone: string | null
  cep: string | null
  endereco: string | null
  reconhecida: boolean
  nota_fiscal: string | null
  nf_cliente: string | null
  produto_descricao: string | null
  produto_modelo: string | null
  centro_custo: string | null
  produto_cliente: string | null
  data_defeito: string | null
  data_defeito_texto: string | null
  defeito: string | null
  queda: boolean | null
  conexao: string | null
  fotos: Anexo[]
  video: Anexo | null
  custo: number | null
  confirmado: boolean
  finalizado: boolean
  encerrado_em: string | null
  garantia_id: number | null
  // A conversa do caso (M-898): é por ela que a resposta sai.
  conversa_id: string
  // O produto no Estoque (M-897); sem venda ou sem cadastro, null. O custo, só para quem o vê lá.
  estoque_codigo: string | null
  estoque_descricao: string | null
  estoque_produto_modelo: string | null
  estoque_cor: string | null
  estoque_condicao: string | null
  estoque_custo: number | null
}
export type Formularios = { itens: Formulario[]; total: number; prazo_dias: number }

// Os e-mails trocados com o cliente (M-877), do mais antigo para o mais novo: `direcao` "inbound"
// (recebido) ou "sent" (enviado); `texto` (M-899) sem a citação, null no que não abre e no do
// `formulario`, que a tela mostra como cartão.
export type EmailTrocado = {
  id: string
  recebido_em: string
  direcao: string
  de: string | null
  de_nome: string | null
  assunto: string
  pasta: string
  tem_anexos: boolean
  texto: string | null
  anexos: SacAnexo[]
  formulario: boolean
}
export const COLUNAS_EMAILS = ['Data', 'Sentido', 'De', 'Assunto', 'Pasta'] as const
export const SEM_EMAILS = 'Nenhum e-mail com este cliente'
export const CARREGANDO_EMAILS = 'Carregando…'
export const SEM_ACESSO_EMAILS = 'Sem acesso aos e-mails deste formulário'
export function rotaDosEmails(id: number): string {
  return `/api/garantias/sac/${id}/emails`
}
export function sentido(direcao: string): string {
  return direcao === 'sent' ? 'Enviado' : 'Recebido'
}
// "14/12/2026 14:16", no horário de Brasília.
export function dataHora(instante: string | null | undefined): string {
  return dataHoraBR(instante).replace(',', '')
}

// As colunas, na ordem do pedido (a do "Ordem original" do Layout).
export const COLUNAS = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'cpf', rotulo: 'CPF' },
  { chave: 'email', rotulo: 'E-mail' },
  { chave: 'telefone', rotulo: 'Telefone' },
  { chave: 'cep', rotulo: 'CEP' },
  { chave: 'endereco', rotulo: 'Endereço' },
  { chave: 'nota_fiscal', rotulo: 'Nota fiscal' },
  { chave: 'produto_descricao', rotulo: 'Produto descrição' },
  { chave: 'produto_modelo', rotulo: 'Produto modelo' },
  { chave: 'centro_custo', rotulo: 'Centro de custo' },
  { chave: 'data_defeito', rotulo: 'Data do defeito' },
  { chave: 'defeito', rotulo: 'Defeito' },
  { chave: 'queda', rotulo: 'Queda' },
  { chave: 'conexao', rotulo: 'Conexão' },
  { chave: 'fotos', rotulo: 'Fotos' },
  { chave: 'video', rotulo: 'Vídeo' },
  { chave: 'prazo', rotulo: 'Prazo' },
  { chave: 'custo', rotulo: 'Custo' },
  { chave: 'finalizado', rotulo: 'Finalizado' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave']

const DIA = 86_400_000
function diaUTC(iso: string): number {
  return Date.parse(`${iso.slice(0, 10)}T12:00:00Z`)
}
// "dd/mm/aaaa" de "aaaa-mm-dd".
export function dataBR(iso: string | null | undefined): string {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return ''
  return `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`
}
// O dia (em São Paulo) de um instante ISO: "2026-12-10T02:00:00Z" → "2026-12-09".
export function diaEmSP(instante: string | null | undefined): string | null {
  if (!instante) return null
  const d = new Date(instante)
  if (Number.isNaN(d.getTime())) return null
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d)
}
export type Prazo = { texto: string; vencido: boolean; parado: boolean }
// O cronômetro: a data do defeito + 30 dias. Finalizado: para e mostra "resolvido em N dias".
export function prazo(f: Pick<Formulario, 'data_defeito' | 'finalizado' | 'encerrado_em'>, hoje: string, dias = PRAZO_DIAS): Prazo {
  if (!f.data_defeito) return { texto: 'sem data', vencido: false, parado: f.finalizado }
  const inicio = diaUTC(f.data_defeito)
  if (f.finalizado) {
    const fim = diaEmSP(f.encerrado_em) || hoje
    const n = Math.max(0, Math.round((diaUTC(fim) - inicio) / DIA))
    return { texto: `resolvido em ${n} dia${n === 1 ? '' : 's'}`, vencido: false, parado: true }
  }
  const resta = Math.round((inicio + dias * DIA - diaUTC(hoje)) / DIA)
  if (resta > 0) return { texto: `falta${resta === 1 ? '' : 'm'} ${resta} dia${resta === 1 ? '' : 's'}`, vencido: false, parado: false }
  if (resta === 0) return { texto: 'vence hoje', vencido: false, parado: false }
  const n = -resta
  return { texto: `vencido há ${n} dia${n === 1 ? '' : 's'}`, vencido: true, parado: false }
}
const BRL = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
export function custoTexto(v: number | null | undefined): string {
  return v === null || v === undefined ? '' : BRL.format(v)
}
// "150,50", "R$ 1.234,5", "90" → número; vazio → null; inválido → undefined.
export function lerCusto(texto: string | null | undefined): number | null | undefined {
  const t = (texto || '').replace(/R\$/i, '').replace(/\s/g, '')
  if (!t) return null
  const normal = t.includes(',') ? t.replace(/\./g, '').replace(',', '.') : t
  if (!/^\d+(\.\d{1,2})?$/.test(normal)) return undefined
  return Number(normal)
}
export function fotosTexto(n: number): string {
  return n ? `${n} foto${n === 1 ? '' : 's'}` : ''
}
// A descrição que a tela mostra e a busca procura: a do Estoque ou, sem venda, a do cliente.
export function descricao(f: Formulario): string {
  return f.reconhecida ? (f.produto_descricao || '') : (f.produto_cliente || '')
}
// O texto de cada célula: a tela, a busca, o "Filtrar" e o Excel ('' = "—").
export function textoDaCelula(f: Formulario, c: ChaveColuna, hoje: string): string {
  switch (c) {
    case 'nome': return f.nome || ''
    case 'cpf': return f.cpf || ''
    case 'email': return f.email || ''
    case 'telefone': return f.telefone || ''
    case 'cep': return f.cep || ''
    case 'endereco': return f.endereco || ''
    case 'nota_fiscal': return f.reconhecida ? (f.nota_fiscal || '') : NAO_RECONHECIDA
    case 'produto_descricao': return f.reconhecida ? (f.produto_descricao || '') : (f.produto_cliente ? `${f.produto_cliente} (cliente)` : '')
    case 'produto_modelo': return f.produto_modelo || ''
    case 'centro_custo': return f.centro_custo || ''
    case 'data_defeito': return dataBR(f.data_defeito) || (f.data_defeito_texto || '')
    case 'defeito': return f.defeito || ''
    case 'queda': return f.queda === null ? '' : (f.queda ? 'Sim' : 'Não')
    case 'conexao': return f.conexao || ''
    case 'fotos': return fotosTexto(f.fotos.length)
    case 'video': return f.video ? 'Vídeo' : ''
    case 'prazo': return prazo(f, hoje).texto
    case 'custo': return custoTexto(f.custo)
    case 'finalizado': return f.finalizado ? 'Sim' : 'Não'
  }
}
export function linhasTexto(n: number): string {
  return `${n} formulário${n === 1 ? '' : 's'}`
}
export function hojeSP(): string {
  return diaEmSP(new Date().toISOString()) || isoToday()
}

// ── as 3 colunas (M-903) ──
// "Ivan S.": o 1º nome e a inicial do último. A lista e o cabeçalho do caso usam a mesma.
export function nomeCurto(nome: string | null | undefined): string {
  const partes = (nome || '').trim().split(/\s+/).filter(Boolean)
  if (!partes.length) return VAZIO
  if (partes.length === 1) return partes[0]
  return `${partes[0]} ${[...partes[partes.length - 1]][0].toLocaleUpperCase('pt-BR')}.`
}
// As abas da lista = o `?situacao=` da rota (M-898). "Não reconhecida" nunca finaliza: é Aberta.
export const ABAS = [
  { valor: 'abertas', rotulo: 'Abertas', vazia: 'Nenhuma garantia aberta' },
  { valor: 'fechadas', rotulo: 'Fechadas', vazia: 'Nenhuma garantia fechada' },
  { valor: 'todas', rotulo: 'Todas', vazia: 'Nenhuma garantia' },
] as const
export type Situacao = (typeof ABAS)[number]['valor']
export function daSituacao(f: Pick<Formulario, 'finalizado'>, situacao: Situacao): boolean {
  return situacao === 'todas' || f.finalizado === (situacao === 'fechadas')
}
// A busca da lista: "buscar nome, protocolo, NF ou produto".
export function camposDaBusca(f: Formulario): (string | null)[] {
  return [f.nome, f.protocolo, f.nota_fiscal, f.nf_cliente, f.produto_descricao, f.produto_cliente]
}
// A altura das colunas, pela regra da Caixa (pages/atendimento.vue, `alturaCaixa`): cabe com folga
// até o fim da janela, vai até o fim; não cabe, fica com a janela inteira abaixo da barra do topo.
export const TOPO_FIXO = 56 + 8
const ALTURA_CONFORTO = 600
const ALTURA_MIN = 420
export function alturaDasColunas(janela: number, topo: number, folga: number): string {
  // Antes da primeira medida: a conta aproximada.
  if (!janela || !topo) return 'calc(100dvh - 15rem)'
  const cabe = janela - topo - folga
  if (cabe >= ALTURA_CONFORTO) return `${Math.floor(cabe)}px`
  return `${Math.max(Math.floor(janela - TOPO_FIXO - folga), ALTURA_MIN)}px`
}
// O resumo escondido na tela larga, lembrado no navegador (o da Caixa tem a chave dele).
export const RESUMO_KEY = 'davinci.atendimento.garantia.resumoRecolhido'
</script>

<script setup lang="ts">
import { Download, RefreshCw, RotateCcw, Search, ShieldCheck, X } from 'lucide-vue-next'
import { useMediaQuery, useResizeObserver, useWindowSize } from '@vueuse/core'
import { erroDaApi, horaLista, statusDoErro, type Flags } from '~/components/AtendimentoPlataforma.vue'
import { useGarantiaCaso } from '~/composables/useGarantiaCaso'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { passaBusca } from '~/lib/importacaoFiltros'

withDefaults(defineProps<{
  // Quem responde à conversa do caso e as flags do /resumo: vão para a caixa de resposta (M-907).
  canResponder?: boolean
  flags?: Flags | null
}>(), { canResponder: false, flags: null })

const { api } = useApi()
const toasts = useToasts()
// Mexer no caso (finalizar, custo, vincular): quem registra atendimento de garantia (a API confere).
const podeMexer = useCan('garantias_atendimento', 'edit')

// ── a lista ──────────────────────────────────────────────────────────────────
const situacao = ref<Situacao>('abertas')
const dados = ref<Formularios | null>(null)
// De qual aba é a lista guardada: se a leitura da outra falha, a velha não fica no lugar dela.
let dadosDe: Situacao | null = null
const carregando = ref(false)
const erro = ref<string | null>(null)
const hoje = ref(hojeSP())
const agora = ref(Date.now())
// O caso aberto no meio. Guardado à parte: finalizado, ele sai da lista da aba e continua aberto.
const escolhido = ref<Formulario | null>(null)
// O que mudou na tela com uma leitura a caminho (ela pode ser de antes da mudança).
const mudouNoCaminho = new Map<number, Partial<Formulario>>()
let geracao = 0
async function carregar() {
  const g = ++geracao
  const qual = situacao.value
  mudouNoCaminho.clear()
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Formularios>(`${ROTA}?situacao=${qual}`)
    if (g !== geracao) return
    // O caso aberto que a leitura não traz mais é solto.
    const id = escolhido.value?.id
    const veio = r.itens.some((f) => f.id === id && daSituacao(f, qual))
    const itens = r.itens.map((f) => ({ ...f, ...mudouNoCaminho.get(f.id) }))
    dados.value = { ...r, itens }
    dadosDe = qual
    escolhido.value = (veio && itens.find((f) => f.id === id)) || null
    hoje.value = hojeSP()
    agora.value = Date.now()
  } catch (e: any) {
    if (g !== geracao) return
    if (dadosDe !== qual) dados.value = null
    erro.value = statusDoErro(e) === 403
      ? 'Você não tem acesso aos formulários do SAC.'
      : erroDaApi(e, 'Não consegui carregar os formulários do SAC').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}
onMounted(carregar)
watch(situacao, () => { void carregar() })
// O cronômetro anda sozinho: o "hoje" vira à meia-noite com a tela aberta.
let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => { relogio = setInterval(() => { hoje.value = hojeSP(); agora.value = Date.now() }, 60_000) })
onBeforeUnmount(() => { if (relogio) clearInterval(relogio) })
// O Atualizar da barra: a lista e, pelo tique, as leituras do caso aberto (o meio e o resumo).
const atualizarTique = ref(0)
function atualizar() {
  atualizarTique.value++
  return carregar()
}
const leitura = useGarantiaCaso(escolhido, atualizarTique)

const busca = ref('')
const centro = ref('')
const naTela = computed(() => (dados.value?.itens || []).filter((f) =>
  daSituacao(f, situacao.value)
  && (!centro.value || f.centro_custo === centro.value)
  && passaBusca(camposDaBusca(f), busca.value)))
const textoVazio = computed(() => {
  const frase = ABAS.find((a) => a.valor === situacao.value)!.vazia
  return busca.value.trim() || centro.value ? `${frase} com este filtro` : frase
})

// "vencido" e "não reconhecida" em vermelho; na linha escolhida (fundo da cor do tema), em negrito.
function vermelho(f: Formulario): string {
  return f.id === escolhido.value?.id ? 'font-semibold' : 'text-red-600 dark:text-red-400'
}

// ── escolher (o clique e ↑↓, como na Caixa) ──────────────────────────────────
const listaRef = ref<HTMLElement | null>(null)
function opcaoId(id: number) {
  return `garantia-caso-${id}`
}
const ativa = computed(() => (escolhido.value && naTela.value.some((f) => f.id === escolhido.value!.id) ? opcaoId(escolhido.value.id) : undefined))
function escolher(f: Formulario) {
  escolhido.value = f
}
function mover(delta: number) {
  if (!naTela.value.length) return
  const i = naTela.value.findIndex((f) => f.id === escolhido.value?.id)
  const alvo = naTela.value[i < 0 ? 0 : Math.min(naTela.value.length - 1, Math.max(0, i + delta))]
  if (!alvo) return
  escolher(alvo)
  void nextTick(() => listaRef.value?.querySelector<HTMLElement>(`#${opcaoId(alvo.id)}`)?.scrollIntoView({ block: 'nearest' }))
}

// ── o resumo: coluna recolhível (lembrada) na tela larga, gaveta abaixo de 1400 px, como a Caixa ──
const telaLarga = useMediaQuery('(min-width: 1400px)')
const recolhido = ref(false)
const gaveta = ref(false)
onMounted(() => {
  try {
    recolhido.value = localStorage.getItem(RESUMO_KEY) === '1'
  } catch {
    // sem localStorage: começa aberto
  }
})
function alternarResumo() {
  if (telaLarga.value) {
    recolhido.value = !recolhido.value
    try {
      localStorage.setItem(RESUMO_KEY, recolhido.value ? '1' : '0')
    } catch {
      // só não lembra
    }
  } else {
    gaveta.value = !gaveta.value
  }
}
const resumoVisivel = computed(() => (telaLarga.value ? !recolhido.value : gaveta.value))

// ── a altura das colunas (a regra da Caixa, medida neste contêiner) ──────────
const colunasEl = ref<HTMLElement | null>(null)
const principalEl = ref<HTMLElement | null>(null)
const { height: alturaJanela } = useWindowSize()
const topo = ref(0)
// O respiro de baixo é o padding do <main> do layout.
const folgaBaixo = ref(24)
function medir() {
  const el = colunasEl.value
  if (!el) return
  topo.value = el.getBoundingClientRect().top + window.scrollY
  const pb = principalEl.value ? Number.parseFloat(getComputedStyle(principalEl.value).paddingBottom) : Number.NaN
  folgaBaixo.value = Number.isFinite(pb) ? pb : 24
}
onMounted(() => {
  principalEl.value = colunasEl.value?.closest('main') ?? null
  void nextTick(medir)
})
// O que fica acima (o título, os avisos, a barra) muda de altura: mede de novo.
useResizeObserver(principalEl, medir)
watch(alturaJanela, medir)
const altura = computed(() => alturaDasColunas(alturaJanela.value, topo.value, folgaBaixo.value))
// Abriu um caso e as colunas não estão inteiras na tela: rola a página até elas, como na Caixa.
function mostrarInteira() {
  const el = colunasEl.value
  if (!el) return
  const r = el.getBoundingClientRect()
  if (r.top >= TOPO_FIXO - 8 && r.bottom <= window.innerHeight) return
  let suave = true
  try {
    suave = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    // sem matchMedia: rola suave
  }
  window.scrollTo({ top: Math.max(0, r.top + window.scrollY - TOPO_FIXO), behavior: suave ? 'smooth' : 'auto' })
}
watch(() => escolhido.value?.id, (id) => {
  gaveta.value = false
  if (id !== undefined) void nextTick(mostrarInteira)
})

// ── Excel ────────────────────────────────────────────────────────────────────
// A lista à vista (a aba, a busca e o centro), com o Protocolo e todas as colunas.
function baixarExcel() {
  if (!naTela.value.length) return
  const linhas: string[][] = [
    ['Protocolo', ...COLUNAS.map((c) => c.rotulo)],
    ...naTela.value.map((f) => [f.protocolo, ...COLUNAS.map((c) => textoDaCelula(f, c.chave, hoje.value) || VAZIO)]),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `atendimento-garantia-${hoje.value}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── mexer no caso ────────────────────────────────────────────────────────────
const salvando = ref<Set<number>>(new Set())
const erroDaLinha = ref<Record<number, string>>({})
function ocupado(id: number, sim: boolean) {
  const s = new Set(salvando.value)
  if (sim) s.add(id)
  else s.delete(id)
  salvando.value = s
}
function avisar(id: number, texto: string | null) {
  const e = { ...erroDaLinha.value }
  if (texto) e[id] = texto
  else delete e[id]
  erroDaLinha.value = e
}
// Muda o caso na lista e no meio.
function trocar(f: Formulario, parte: Partial<Formulario>) {
  if (carregando.value) mudouNoCaminho.set(f.id, { ...mudouNoCaminho.get(f.id), ...parte })
  if (dados.value) dados.value = { ...dados.value, itens: dados.value.itens.map((x) => (x.id === f.id ? { ...x, ...parte } : x)) }
  if (escolhido.value?.id === f.id) escolhido.value = { ...escolhido.value, ...parte }
}

// Finalizado: Sim = encerrar (confirma antes o caso ainda sem confirmação); Não = reabrir.
async function mudarFinalizado(f: Formulario, valor: string) {
  const sim = valor === 'sim'
  if (sim === f.finalizado || salvando.value.has(f.id)) return
  ocupado(f.id, true)
  avisar(f.id, null)
  try {
    if (sim) {
      if (!f.confirmado) {
        try {
          await api(`/api/garantias/sac/${f.id}/confirmar`, { method: 'POST', body: { ciente_vencida: false } })
        } catch (e: any) {
          const code = e?.data?.detail?.code
          if (statusDoErro(e) !== 409 || !['garantia_vencida', 'produto_sem_garantia'].includes(code)) throw e
          const frase = code === 'garantia_vencida' ? 'A garantia desta venda está vencida.' : 'Este produto foi vendido sem garantia.'
          if (!window.confirm(`${frase} Finalizar mesmo assim?`)) return
          await api(`/api/garantias/sac/${f.id}/confirmar`, { method: 'POST', body: { ciente_vencida: true } })
        }
      }
      const r = await api<{ encerrado_em: string | null }>(`/api/garantias/sac/${f.id}/encerrar`, { method: 'POST' })
      trocar(f, { confirmado: true, finalizado: true, encerrado_em: r?.encerrado_em || new Date().toISOString() })
    } else {
      await api(`/api/garantias/sac/${f.id}/reabrir`, { method: 'POST' })
      trocar(f, { finalizado: false, encerrado_em: null })
    }
  } catch (e: any) {
    avisar(f.id, erroDaApi(e, sim ? 'Não deu para finalizar' : 'Não deu para reabrir').texto)
  } finally {
    ocupado(f.id, false)
  }
}

// Custo: salva ao sair do campo (ou Enter); vazio apaga.
const rascunhoCusto = ref<Record<number, string>>({})
function textoDoCampo(f: Formulario): string {
  return f.id in rascunhoCusto.value ? rascunhoCusto.value[f.id] : (f.custo === null ? '' : String(f.custo).replace('.', ','))
}
async function salvarCusto(f: Formulario) {
  if (!(f.id in rascunhoCusto.value)) return
  const valor = lerCusto(rascunhoCusto.value[f.id])
  if (valor === undefined) {
    avisar(f.id, 'Custo inválido: use só números, com até 2 casas (ex.: 150,50).')
    return
  }
  const r = { ...rascunhoCusto.value }
  delete r[f.id]
  if (valor === f.custo) {
    rascunhoCusto.value = r
    return
  }
  ocupado(f.id, true)
  avisar(f.id, null)
  try {
    const res = await api<{ custo: number | null }>(`/api/garantias/sac/${f.id}/custo`, { method: 'PUT', body: { custo: valor } })
    rascunhoCusto.value = r
    trocar(f, { custo: res?.custo ?? valor })
  } catch (e: any) {
    avisar(f.id, erroDaApi(e, 'Não deu para salvar o custo').texto)
  } finally {
    ocupado(f.id, false)
  }
}

// Vincular venda: a busca de hoje (pedido, NF, CPF ou nome) e o vincular de hoje.
type Venda = { id: number; cliente_nome: string; nf_numero: string; pedido_bling: string; conta: string | null }
const vinculando = ref<number | null>(null)
const termo = ref('')
const vendas = ref<Venda[]>([])
const buscando = ref(false)
const erroBusca = ref('')
function abrirVincular(f: Formulario) {
  vinculando.value = vinculando.value === f.id ? null : f.id
  termo.value = (f.nf_cliente || '').trim()
  vendas.value = []
  erroBusca.value = ''
  if (termo.value) void buscarVenda()
}
async function buscarVenda() {
  const q = termo.value.trim()
  if (!q) return
  buscando.value = true
  erroBusca.value = ''
  try {
    vendas.value = await api<Venda[]>('/api/garantias/busca', { method: 'POST', body: { q } })
    if (!vendas.value.length) erroBusca.value = 'Nenhuma venda encontrada.'
  } catch (e: any) {
    erroBusca.value = erroDaApi(e, 'Não deu para buscar').texto
  } finally {
    buscando.value = false
  }
}
async function vincular(f: Formulario, v: Venda) {
  if (!window.confirm(`Vincular o SAC ${f.protocolo} à venda do pedido ${v.pedido_bling} (NF ${v.nf_numero})?`)) return
  ocupado(f.id, true)
  try {
    await api(`/api/garantias/sac/${f.id}/vincular`, { method: 'POST', body: { garantia_id: v.id } })
    vinculando.value = null
    await carregar()
  } catch (e: any) {
    erroBusca.value = erroDaApi(e, 'Não deu para vincular').texto
  } finally {
    ocupado(f.id, false)
  }
}

// Fotos, vídeo e anexos: o arquivo vem pela API (autenticada) e abre numa aba nova.
async function abrirAnexo(a: Pick<Anexo, 'url' | 'nome'>) {
  const janela = typeof window !== 'undefined' ? window.open('', '_blank') : null
  try {
    const blob = await api<Blob>(a.url, { responseType: 'blob' as any })
    const u = URL.createObjectURL(blob)
    if (janela) janela.location.href = u
    else window.location.href = u
  } catch (e: any) {
    janela?.close()
    // Aviso solto: o botão pode estar no resumo, com a gaveta por cima do meio.
    toasts.error(`Não consegui abrir ${a.nome || 'o arquivo'}`, erroDaApi(e, 'Tente de novo').texto)
  }
}
</script>

<template>
  <div class="space-y-3" data-aba-garantia>
    <div class="flex flex-wrap items-center gap-2" data-barra-garantia>
      <select v-model="centro" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Centro de custo" data-filtro="centro">
        <option value="">Centro de custo</option>
        <option v-for="c in CENTROS" :key="c" :value="c">{{ c }}</option>
      </select>
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length" title="Baixar a lista que está na tela, com todas as colunas" data-acao="excel" @click="baixarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
    </div>

    <!-- lista | caso | resumo, na casca da Caixa -->
    <div ref="colunasEl" class="flex min-h-[420px] overflow-hidden rounded-lg border bg-card" :style="{ height: altura }" data-garantia-colunas>
      <aside class="min-h-0 w-full flex-col border-r lg:flex lg:w-[300px] lg:shrink-0 2xl:w-[330px]" :class="escolhido ? 'hidden' : 'flex'" data-garantia-lista>
        <div class="shrink-0 space-y-2 border-b p-2">
          <div class="relative">
            <Search class="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input v-model="busca" type="text" autocomplete="off" class="h-8 w-full rounded-md border bg-background pl-8 pr-7 text-sm" placeholder="buscar nome, protocolo, NF ou produto" aria-label="buscar garantias" />
            <button v-if="busca" type="button" class="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:bg-muted" title="limpar busca" data-acao="limpar-busca" @click="busca = ''">
              <X class="size-3.5" />
            </button>
          </div>
          <div class="flex items-end gap-3 border-b" role="tablist" aria-label="garantias">
            <button
              v-for="a in ABAS"
              :key="a.valor"
              type="button"
              role="tab"
              class="-mb-px inline-flex items-center gap-1 border-b-2 px-0.5 pb-1.5 text-xs font-medium transition-colors"
              :class="situacao === a.valor ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
              :aria-selected="situacao === a.valor"
              :data-situacao="a.valor"
              @click="situacao = a.valor"
            >{{ a.rotulo }}</button>
          </div>
        </div>

        <div ref="listaRef" class="min-h-0 flex-1 overflow-y-auto">
          <div v-if="erro" class="m-2 space-y-1 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400" role="alert" data-erro-lista>
            <div>{{ erro }}</div>
            <button type="button" class="inline-flex items-center gap-1 underline" @click="carregar"><RotateCcw class="size-3" /> tentar de novo</button>
          </div>
          <div v-if="carregando && !naTela.length" class="space-y-2 p-3" aria-busy="true" data-carregando>
            <div v-for="i in 6" :key="i" class="space-y-1.5 rounded-md border p-2">
              <div class="h-3 w-1/3 animate-pulse rounded bg-muted" />
              <div class="h-3 w-2/3 animate-pulse rounded bg-muted" />
              <div class="h-3 w-full animate-pulse rounded bg-muted" />
            </div>
          </div>
          <div v-else-if="!naTela.length && !erro" class="px-4 py-10 text-center text-sm text-muted-foreground" data-lista-vazia>
            <ShieldCheck class="mx-auto mb-2 size-6 opacity-60" />
            {{ textoVazio }}
          </div>
          <ul
            v-else-if="naTela.length"
            class="space-y-0.5 px-1.5 py-1 focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-primary"
            tabindex="0"
            role="listbox"
            aria-label="garantias"
            :aria-activedescendant="ativa"
            :aria-busy="carregando || undefined"
            @keydown.down.prevent="mover(1)"
            @keydown.up.prevent="mover(-1)"
          >
            <li v-for="f in naTela" :key="f.id" role="presentation">
              <button
                :id="opcaoId(f.id)"
                type="button"
                role="option"
                tabindex="-1"
                :aria-selected="f.id === escolhido?.id"
                :data-formulario="f.protocolo"
                class="block w-full rounded-lg px-2 py-2 text-left transition-colors"
                :class="[
                  f.id === escolhido?.id ? 'bg-primary text-primary-foreground shadow-sm' : 'hover:bg-muted/70',
                  situacao === 'todas' && f.finalizado && f.id !== escolhido?.id ? 'opacity-60' : '',
                ]"
                @click="escolher(f)"
              >
                <span class="flex items-center gap-1 text-[13px] leading-5">
                  <span class="min-w-0 truncate font-medium" :title="f.nome || undefined" data-nome>{{ nomeCurto(f.nome) }}</span>
                  <span class="ml-auto shrink-0 pl-1 text-[11px] tabular-nums" :class="f.id === escolhido?.id ? 'text-primary-foreground/80' : 'text-muted-foreground'" :title="`recebido em ${dataHora(f.recebido_em)}`" data-hora>{{ horaLista(f.recebido_em, agora) }}</span>
                </span>
                <span class="mt-0.5 block truncate text-xs" :class="f.id === escolhido?.id ? 'text-primary-foreground/85' : 'text-muted-foreground'" :title="`${f.protocolo} · ${textoDaCelula(f, 'produto_descricao', hoje) || VAZIO}`" data-produto>{{ f.protocolo }} · {{ textoDaCelula(f, 'produto_descricao', hoje) || VAZIO }}</span>
                <span class="mt-0.5 block truncate text-xs" :class="f.id === escolhido?.id ? 'text-primary-foreground/85' : 'text-muted-foreground'" data-situacao-linha>
                  {{ f.centro_custo || VAZIO }} · <span :class="prazo(f, hoje).vencido ? vermelho(f) : ''" data-prazo>{{ prazo(f, hoje).texto }}</span><template v-if="!f.reconhecida"> · <span :class="vermelho(f)" data-nao-reconhecida>{{ NAO_RECONHECIDA }}</span></template>
                </span>
              </button>
            </li>
          </ul>
        </div>
      </aside>

      <section class="relative min-h-0 min-w-0 flex-1 lg:flex" :class="escolhido ? 'flex' : 'hidden'">
        <div v-if="!escolhido" class="flex flex-1 items-center justify-center p-6" data-garantia-vazia>
          <EmptyState :icon="ShieldCheck" title="Escolha uma garantia" description="O caso abre aqui, com os e-mails trocados com o cliente e o resumo do pedido ao lado. Dica: com o foco na lista, ↑ e ↓ andam pelas garantias." />
        </div>
        <template v-else>
          <div class="flex min-h-0 min-w-0 flex-1" data-garantia-meio>
            <AtendimentoGarantiaCaso
              :caso="escolhido"
              :leitura="leitura"
              :pode-mexer="podeMexer"
              :hoje="hoje"
              :resumo-aberto="resumoVisivel"
              :can-responder="canResponder"
              :flags="flags"
              :ocupado="salvando.has(escolhido.id)"
              :erro="erroDaLinha[escolhido.id] ?? null"
              @voltar="escolhido = null"
              @abrir-resumo="alternarResumo"
              @finalizar="(sim: boolean) => mudarFinalizado(escolhido!, sim ? 'sim' : 'nao')"
              @abrir-anexo="(url: string, nome: string | null) => abrirAnexo({ url, nome })"
              @vinculado="carregar"
            />
          </div>
          <div v-if="gaveta && !telaLarga" class="fixed inset-0 z-40 bg-black/40" data-fundo-resumo @click="gaveta = false" />
          <!-- escondido, continua montado: o que se digita no laudo não se perde -->
          <aside
            v-show="resumoVisivel"
            class="flex min-h-0 flex-col border-l bg-card"
            :class="telaLarga ? 'w-[340px] shrink-0' : 'fixed inset-y-0 right-0 z-50 w-[min(380px,92vw)] shadow-2xl'"
            data-garantia-resumo
          >
            <AtendimentoGarantiaResumo
              :caso="escolhido"
              :leitura="leitura"
              :pode-mexer="podeMexer"
              :hoje="hoje"
              @fechar="alternarResumo"
              @custo-salvo="(f: Formulario) => trocar(f, { custo: f.custo })"
              @abrir-anexo="(url: string, nome: string | null) => abrirAnexo({ url, nome })"
            />
          </aside>
        </template>
      </section>
    </div>
  </div>
</template>
