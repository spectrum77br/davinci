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
</script>

<script setup lang="ts">
import { ChevronRight, Download, Loader2, RefreshCw, Search } from 'lucide-vue-next'
import { erroDaApi, statusDoErro } from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { ERROS as ERROS_DA_GARANTIA } from '~/lib/garantias'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const { api } = useApi()
// Mexer no caso (finalizar, custo, vincular): quem registra atendimento de garantia (a API confere).
const podeMexer = useCan('garantias_atendimento', 'edit')

const dados = ref<Formularios | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
const hoje = ref(hojeSP())
let geracao = 0
async function carregar() {
  const g = ++geracao
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Formularios>(ROTA)
    if (g !== geracao) return
    dados.value = r
    hoje.value = hojeSP()
  } catch (e: any) {
    if (g !== geracao) return
    erro.value = statusDoErro(e) === 403
      ? 'Você não tem acesso aos formulários do SAC.'
      : erroDaApi(e, 'Não consegui carregar os formulários do SAC').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}
onMounted(carregar)
// O cronômetro anda sozinho: o "hoje" vira à meia-noite com a tela aberta.
let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => { relogio = setInterval(() => { hoje.value = hojeSP() }, 60_000) })
onBeforeUnmount(() => { if (relogio) clearInterval(relogio) })

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const CHAVE_OCULTAS = 'atendimento.garantia.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'atendimento.garantia.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})

// ── busca e filtros ──────────────────────────────────────────────────────────
const busca = ref('')
const centro = ref('')
const finalizado = ref('')
const todas = computed(() => dados.value?.itens || [])
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(todas.value.map((f) => textoDaCelula(f, c.chave, hoje.value)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
function passaFiltros(f: Formulario): boolean {
  return COLUNAS.every((c) => passaCaixas(chaveNome(textoDaCelula(f, c.chave, hoje.value)), filtros[c.chave], opcoes.value[c.chave] ?? []))
}
const naTela = computed(() => todas.value.filter((f) =>
  (!centro.value || f.centro_custo === centro.value)
  && (!finalizado.value || (finalizado.value === 'sim') === f.finalizado)
  && passaBusca([descricao(f), f.produto_modelo], busca.value)
  && passaFiltros(f)))

// ── caixinhas ────────────────────────────────────────────────────────────────
const marcados = ref<Set<number>>(new Set())
function marcar(id: number, sim: boolean) {
  const s = new Set(marcados.value)
  if (sim) s.add(id)
  else s.delete(id)
  marcados.value = s
}
const todosMarcados = computed(() => naTela.value.length > 0 && naTela.value.every((f) => marcados.value.has(f.id)))
function marcarTodos(sim: boolean) {
  marcados.value = sim ? new Set(naTela.value.map((f) => f.id)) : new Set()
}

// ── os e-mails do cliente, embaixo da linha ──────────────────────────────────
type EmailsDaLinha = { itens: EmailTrocado[] | null; aviso: string | null; falhou: boolean }
const emailsAbertos = ref<Set<number>>(new Set())
const emailsDaLinha = ref<Record<number, EmailsDaLinha>>({})
const pedidoDosEmails = new Map<number, number>()
function guardarEmails(id: number, e: EmailsDaLinha) {
  emailsDaLinha.value = { ...emailsDaLinha.value, [id]: e }
}
async function carregarEmails(id: number) {
  const pedido = (pedidoDosEmails.get(id) ?? 0) + 1
  pedidoDosEmails.set(id, pedido)
  guardarEmails(id, { itens: null, aviso: CARREGANDO_EMAILS, falhou: false })
  let novo: EmailsDaLinha
  try {
    const r = await api<{ itens: EmailTrocado[] }>(rotaDosEmails(id))
    novo = { itens: r.itens, aviso: r.itens.length ? null : SEM_EMAILS, falhou: false }
  } catch (e: any) {
    const semAcesso = statusDoErro(e) === 403
    novo = { itens: null, aviso: semAcesso ? SEM_ACESSO_EMAILS : erroDosEmails(e), falhou: !semAcesso }
  }
  // A resposta que o Atualizar deixou para trás não entra.
  if (pedidoDosEmails.get(id) === pedido) guardarEmails(id, novo)
}
function erroDosEmails(e: any): string {
  const code = e?.data?.detail?.code
  if (code && ERROS_DA_GARANTIA[code]) return ERROS_DA_GARANTIA[code]
  const { texto, motivos } = erroDaApi(e, 'Não consegui carregar os e-mails')
  return [texto, ...motivos].join(': ')
}
function alternarEmails(f: Formulario) {
  const s = new Set(emailsAbertos.value)
  if (!s.delete(f.id)) {
    s.add(f.id)
    // Só na 1ª vez; a que deu erro tenta de novo ao reabrir.
    const guardado = emailsDaLinha.value[f.id]
    if (!guardado || guardado.falhou) void carregarEmails(f.id)
  }
  emailsAbertos.value = s
}
// O Atualizar da barra: os formulários e, na hora, os e-mails das linhas abertas (que ficam abertas).
function atualizar() {
  emailsDaLinha.value = {}
  for (const f of todas.value) if (emailsAbertos.value.has(f.id)) void carregarEmails(f.id)
  return carregar()
}
const semNome = computed(() => !colunasVisiveis.value.some((c) => c.chave === 'nome'))
function botaoDosEmails(f: Formulario) {
  const aberta = emailsAbertos.value.has(f.id)
  const titulo = `${aberta ? 'Esconder' : 'Mostrar'} os e-mails trocados com ${f.nome || f.protocolo}`
  return {
    type: 'button' as const,
    class: 'inline-flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
    title: titulo,
    'aria-label': titulo,
    'aria-expanded': aberta,
    'data-acao': 'emails',
  }
}
// O bloco dos e-mails fica preso à esquerda, na largura à vista da tabela: não rola com as colunas.
const moldura = ref<HTMLElement | null>(null)
const larguraVisivel = ref(0)
let observador: ResizeObserver | null = null
onMounted(() => {
  if (!moldura.value || typeof ResizeObserver === 'undefined') return
  observador = new ResizeObserver(() => { larguraVisivel.value = moldura.value?.clientWidth ?? 0 })
  observador.observe(moldura.value)
})
onBeforeUnmount(() => observador?.disconnect())

// ── Excel ────────────────────────────────────────────────────────────────────
// O que está na tela (só as marcadas, se houver): as linhas filtradas e as colunas visíveis.
function baixarExcel() {
  const colunas = colunasVisiveis.value
  const linhasTela = marcados.value.size ? naTela.value.filter((f) => marcados.value.has(f.id)) : naTela.value
  if (!colunas.length || !linhasTela.length) return
  const linhas: string[][] = [
    ['Protocolo', ...colunas.map((c) => c.rotulo)],
    ...linhasTela.map((f) => [f.protocolo, ...colunas.map((c) => textoDaCelula(f, c.chave, hoje.value) || VAZIO)]),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `atendimento-garantia-${hoje.value}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── mexer na linha ───────────────────────────────────────────────────────────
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
function trocar(f: Formulario, parte: Partial<Formulario>) {
  if (!dados.value) return
  dados.value = { ...dados.value, itens: dados.value.itens.map((x) => (x.id === f.id ? { ...x, ...parte } : x)) }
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

// Fotos e vídeo: o arquivo vem pela API (autenticada) e abre numa aba nova.
async function abrirAnexo(a: Anexo) {
  const janela = typeof window !== 'undefined' ? window.open('', '_blank') : null
  try {
    const blob = await api<Blob>(a.url, { responseType: 'blob' as any })
    const u = URL.createObjectURL(blob)
    if (janela) janela.location.href = u
    else window.location.href = u
  } catch (e: any) {
    janela?.close()
    erro.value = erroDaApi(e, `Não consegui abrir ${a.nome || 'o arquivo'}`).texto
  }
}
const fotosAbertas = ref<number | null>(null)
</script>

<template>
  <div class="space-y-3" data-aba-garantia>
    <!-- A barra, no padrão da Vendas: 28px (h-7), numa linha. -->
    <div class="flex flex-wrap items-center gap-2" data-barra-garantia>
      <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
        <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input v-model="busca" type="text" autocomplete="off" placeholder="Buscar por descrição…" aria-label="Buscar por descrição" class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm" />
      </div>
      <select v-model="centro" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Centro de custo" data-filtro="centro">
        <option value="">Centro de custo</option>
        <option v-for="c in CENTROS" :key="c" :value="c">{{ c }}</option>
      </select>
      <select v-model="finalizado" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Finalizado" data-filtro="finalizado">
        <option value="">Finalizado</option>
        <option value="sim">Sim</option>
        <option value="nao">Não</option>
      </select>
      <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length || !colunasVisiveis.length" title="Baixar o que está na tela (as linhas marcadas, ou as filtradas, e as colunas visíveis)" data-acao="excel" @click="baixarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <span class="ml-auto text-sm text-muted-foreground tabular-nums" data-contador>{{ linhasTexto(naTela.length) }}</span>
    </div>

    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400" role="alert">
      {{ erro }} <button type="button" class="ml-2 text-xs underline" @click="carregar">tentar de novo</button>
    </div>

    <div ref="moldura" class="overflow-x-auto rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-260px))] lg:overflow-auto" data-tabela-garantia>
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px] text-center">
              <input type="checkbox" :checked="todosMarcados" aria-label="Marcar todos" data-marcar-todos @change="marcarTodos(($event.target as HTMLInputElement).checked)" />
            </th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="['nome', 'endereco', 'defeito', 'produto_descricao', 'email'].includes(c.chave) ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              <template v-if="carregando && !dados"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else-if="dados && !dados.itens.length">Nenhum formulário do SAC.</template>
              <template v-else>Nenhuma linha</template>
            </td>
          </tr>
          <template v-for="f in naTela" :key="f.id">
            <tr :data-formulario="f.protocolo" :class="{ 'opacity-60': salvando.has(f.id) }">
              <td class="h-[34px] px-2 py-0 text-center" :class="{ 'whitespace-nowrap': semNome }" data-celula-caixinha>
                <input type="checkbox" class="align-middle" :checked="marcados.has(f.id)" :aria-label="`Marcar ${f.protocolo}`" @change="marcar(f.id, ($event.target as HTMLInputElement).checked)" />
                <button v-if="semNome" v-bind="botaoDosEmails(f)" class="ml-1 align-middle" @click.stop="alternarEmails(f)">
                  <ChevronRight class="size-3.5 transition-transform" :class="emailsAbertos.has(f.id) ? 'rotate-90' : ''" />
                </button>
              </td>
              <td
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="h-[34px] px-2 py-0"
                :class="['nome', 'endereco', 'defeito', 'produto_descricao', 'email'].includes(c.chave) ? 'text-left' : 'text-center whitespace-nowrap'"
                :data-celula="c.chave"
              >
                <template v-if="c.chave === 'nome'">
                  <span class="flex items-center gap-1">
                    <button v-bind="botaoDosEmails(f)" @click.stop="alternarEmails(f)">
                      <ChevronRight class="size-3.5 transition-transform" :class="emailsAbertos.has(f.id) ? 'rotate-90' : ''" />
                    </button>
                    <span>
                      <span class="block whitespace-nowrap">{{ f.nome || VAZIO }}</span>
                      <span class="block text-[10px] text-muted-foreground" data-protocolo>{{ f.protocolo }}</span>
                    </span>
                  </span>
                </template>
                <template v-else-if="c.chave === 'nota_fiscal'">
                  <span v-if="f.reconhecida" class="tabular-nums">{{ f.nota_fiscal || VAZIO }}</span>
                  <span v-else class="flex items-center justify-center gap-1.5">
                    <span class="text-red-600 dark:text-red-400" :title="f.nf_cliente ? `O cliente digitou: ${f.nf_cliente}` : 'O cliente não digitou a NF'" data-nao-reconhecida>{{ NAO_RECONHECIDA }}</span>
                    <button v-if="podeMexer" type="button" class="btn btn-sm h-6 py-0 text-xs" data-acao="vincular" @click="abrirVincular(f)">Vincular venda</button>
                  </span>
                </template>
                <template v-else-if="c.chave === 'produto_descricao'">
                  <span v-if="f.reconhecida" class="block max-w-[240px] truncate" :title="f.produto_descricao || ''">{{ f.produto_descricao || VAZIO }}</span>
                  <span v-else-if="f.produto_cliente" class="block max-w-[240px] truncate text-muted-foreground" :title="f.produto_cliente" data-cliente>{{ f.produto_cliente }} (cliente)</span>
                  <span v-else>{{ VAZIO }}</span>
                </template>
                <template v-else-if="c.chave === 'endereco' || c.chave === 'defeito'">
                  <span class="block max-w-[260px] truncate" :title="(c.chave === 'endereco' ? f.endereco : f.defeito) || ''">{{ textoDaCelula(f, c.chave, hoje) || VAZIO }}</span>
                </template>
                <template v-else-if="c.chave === 'fotos'">
                  <button v-if="f.fotos.length" type="button" class="text-primary underline-offset-2 hover:underline" data-acao="fotos" @click="fotosAbertas = fotosAbertas === f.id ? null : f.id">{{ fotosTexto(f.fotos.length) }}</button>
                  <span v-else>{{ VAZIO }}</span>
                </template>
                <template v-else-if="c.chave === 'video'">
                  <button v-if="f.video" type="button" class="text-primary underline-offset-2 hover:underline" data-acao="video" @click="abrirAnexo(f.video)">abrir</button>
                  <span v-else>{{ VAZIO }}</span>
                </template>
                <template v-else-if="c.chave === 'prazo'">
                  <span :class="prazo(f, hoje).vencido ? 'font-medium text-red-600 dark:text-red-400' : (prazo(f, hoje).parado ? 'text-emerald-700 dark:text-emerald-300' : '')" data-prazo>{{ prazo(f, hoje).texto }}</span>
                </template>
                <template v-else-if="c.chave === 'custo'">
                  <input
                    type="text"
                    inputmode="decimal"
                    class="h-6 w-24 rounded border border-input bg-background px-1.5 text-right text-sm tabular-nums"
                    :value="textoDoCampo(f)"
                    :disabled="!podeMexer || salvando.has(f.id)"
                    placeholder="R$"
                    :aria-label="`Custo de ${f.protocolo}`"
                    data-campo-custo
                    @input="rascunhoCusto = { ...rascunhoCusto, [f.id]: ($event.target as HTMLInputElement).value }"
                    @blur="salvarCusto(f)"
                    @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
                  />
                </template>
                <template v-else-if="c.chave === 'finalizado'">
                  <select
                    class="h-6 rounded border border-input bg-background px-1 text-sm"
                    :value="f.finalizado ? 'sim' : 'nao'"
                    :disabled="!podeMexer || salvando.has(f.id) || f.garantia_id === null"
                    :title="f.garantia_id === null ? 'Vincule a venda antes de finalizar' : undefined"
                    :aria-label="`Finalizado ${f.protocolo}`"
                    data-campo-finalizado
                    @change="mudarFinalizado(f, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="nao">Não</option>
                    <option value="sim">Sim</option>
                  </select>
                </template>
                <template v-else>{{ textoDaCelula(f, c.chave, hoje) || VAZIO }}</template>
              </td>
            </tr>
            <tr v-if="emailsAbertos.has(f.id)" data-emails-abertos>
              <td :colspan="colunasVisiveis.length + 1" class="p-0">
                <div class="sticky left-0 pb-[10px] pl-10 pr-3 pt-[6px]" :style="{ width: larguraVisivel ? `${larguraVisivel}px` : undefined }" data-bloco-emails>
                  <div class="overflow-x-auto rounded border-[0.75px]">
                    <table class="tabela-padrao w-full min-w-[640px] table-fixed border-collapse" :aria-label="`E-mails trocados com ${f.nome || f.protocolo}`">
                      <thead>
                        <tr>
                          <th class="h-[30px] w-[130px] px-2 py-0 text-center">{{ COLUNAS_EMAILS[0] }}</th>
                          <th class="h-[30px] w-[84px] px-2 py-0">{{ COLUNAS_EMAILS[1] }}</th>
                          <th class="h-[30px] w-[240px] px-2 py-0">{{ COLUNAS_EMAILS[2] }}</th>
                          <th class="h-[30px] px-2 py-0 text-left">{{ COLUNAS_EMAILS[3] }}</th>
                          <th class="h-[30px] w-[130px] px-2 py-0">{{ COLUNAS_EMAILS[4] }}</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-if="emailsDaLinha[f.id]?.aviso">
                          <td
                            :colspan="COLUNAS_EMAILS.length"
                            class="h-[30px] px-2 py-0 text-center text-xs"
                            :class="emailsDaLinha[f.id].falhou ? 'text-red-600 dark:text-red-400' : 'text-muted-foreground'"
                            :role="emailsDaLinha[f.id].falhou ? 'alert' : 'status'"
                            data-aviso-emails
                          >{{ emailsDaLinha[f.id].aviso }}</td>
                        </tr>
                        <tr v-for="e in emailsDaLinha[f.id]?.itens || []" :key="e.id" data-email>
                          <td class="h-[30px] whitespace-nowrap px-2 py-0 text-center tabular-nums">{{ dataHora(e.recebido_em) }}</td>
                          <td class="h-[30px] px-2 py-0">{{ sentido(e.direcao) }}</td>
                          <td class="h-[30px] truncate px-2 py-0" :title="e.de || undefined">{{ e.de || VAZIO }}</td>
                          <td class="h-[30px] truncate px-2 py-0 text-left" :title="e.assunto || undefined">{{ e.assunto || VAZIO }}</td>
                          <td class="h-[30px] truncate px-2 py-0" :title="e.pasta || undefined">{{ e.pasta || VAZIO }}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>
              </td>
            </tr>
            <tr v-if="erroDaLinha[f.id]" data-erro-linha>
              <td :colspan="colunasVisiveis.length + 1" class="px-2 py-1 text-xs text-red-600 dark:text-red-400" role="alert">{{ f.protocolo }}: {{ erroDaLinha[f.id] }}</td>
            </tr>
            <tr v-if="fotosAbertas === f.id" data-fotos-abertas>
              <td :colspan="colunasVisiveis.length + 1" class="px-2 py-1.5">
                <span class="mr-2 text-xs text-muted-foreground">Fotos de {{ f.protocolo }}:</span>
                <button v-for="a in f.fotos" :key="a.id" type="button" class="btn btn-sm mr-1 h-6 py-0 text-xs" @click="abrirAnexo(a)">{{ a.papel || a.nome || 'foto' }}</button>
              </td>
            </tr>
            <tr v-if="vinculando === f.id" data-vincular-aberto>
              <td :colspan="colunasVisiveis.length + 1" class="space-y-1.5 px-2 py-2">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="text-xs text-muted-foreground">Vincular {{ f.protocolo }} a uma venda:</span>
                  <input v-model="termo" type="text" class="h-7 w-60 rounded border border-input bg-background px-2 text-sm" placeholder="Pedido, NF, CPF ou nome" aria-label="Buscar venda" @keydown.enter.prevent="buscarVenda" />
                  <button type="button" class="btn btn-sm h-7 py-0" :disabled="buscando || !termo.trim()" data-acao="buscar-venda" @click="buscarVenda">Buscar</button>
                  <span v-if="erroBusca" class="text-xs text-red-600 dark:text-red-400">{{ erroBusca }}</span>
                </div>
                <ul v-if="vendas.length" class="space-y-1">
                  <li v-for="v in vendas" :key="v.id" class="flex items-center gap-2 text-sm">
                    <span>Pedido {{ v.pedido_bling }} · NF {{ v.nf_numero }} · {{ v.cliente_nome }}<template v-if="v.conta"> · {{ v.conta }}</template></span>
                    <button type="button" class="btn btn-sm h-6 py-0 text-xs" @click="vincular(f, v)">Vincular</button>
                  </li>
                </ul>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>
