<script setup lang="ts">
// Tabela de Preços › Tarefas (M-219, 01/12/2026; aprovada na Prévia 66). Sub-aba
// por departamento, chamada de pages/pricing/[tab].vue: uma linha por tarefa
// (Plataforma | Conta | Tarefa | Frequência | Cobrança), lida de
// GET /api/pricing/tarefas (M-218). Quem tem o ver de tabela_precos_tarefas lê;
// só o administrador adiciona, muda e exclui (o servidor confere de novo). Os
// menus da edição e o total do "Todas (N)" das células vêm de
// GET /api/pricing/tarefas/opcoes (usuários e equipes da Cobrança, só para o
// administrador). As duas leem pelo slug do ?dept= (departamento): quem vê a
// Tabela de Preços sem a permissão segmentos não tem o id da raiz.
// Moldes, copiados da aba Contas do [tab].vue: a barra (Buscar | Plataforma ▾ |
// Contas ▾ | Layout ▾ | Excel … N tarefa(s) | Adicionar Tarefa), os filtros
// (guardam as opções DESMARCADAS: vazio = tudo marcado), o Layout lembrado
// neste navegador, o Excel (~/lib/planilhaXlsx), a edição que grava na hora com
// o verde de "gravado" e a lixeira com confirmação. A tabela no visual da
// sub-aba Tabela de Preços (M-198/M-217): cabeçalho branco de 24px, 11px/600;
// linhas de 34px só com o traço de cima; 12px; sem linha vertical nem de
// grupo; sem seta na célula.
// M-347 (03/12/2026): a Tarefa inteira (nome em negrito e um item por linha, só na
// tela; o texto gravado não muda) e editada numa caixa de várias linhas; a Plataforma
// inteira e a Conta em até 3 linhas; a linha de 34px cresce com o texto.
// M-349 (03/12/2026): Frequência sem 12x e 24x no menu; "1x por semana" com o dia, só
// quando o servidor devolve dia_da_semana; a célula e o Excel sem o fim de semana.
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Check, ChevronDown, Download, Loader2, Plus, Search, Trash2, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { isoToday } from '~/lib/date'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'

const props = defineProps<{ segmentId: string; departamentoNome: string; departamento?: string }>()
// 'mudou': depois de criar ou excluir (o [tab].vue relê o "Tarefas (N)").
const emit = defineEmits<{ (e: 'mudou'): void }>()

const { api } = useApi()
// Adicionar, mudar e excluir: só o administrador (o papel mesmo, como na rota).
const podeEditar = useIsAdmin()

type CobrancaTipo = 'plataforma' | 'equipe' | 'usuario'
type Campo = 'plataformas' | 'contas' | 'tarefa' | 'frequencia' | 'cobranca'
// equipe = o rótulo da coluna Equipe da aba Contas ("1", "1 / 2" ou null).
type ContaDaTarefa = { id: string; nome: string; plataforma: string; equipe: string | null }
type Usuario = { id: string; nome: string }
type Tarefa = {
  id: string
  segment_id: string
  plataformas: string[]
  contas: ContaDaTarefa[]
  tarefa: string
  vezes_por_dia: number
  fim_de_semana: boolean
  // M-349: semanal = número (0 = segunda … 6 = domingo); null = diária. Só vem
  // quando o servidor já aceita a tarefa semanal.
  dia_da_semana?: number | null
  cobranca_tipo: CobrancaTipo
  cobranca_usuario: Usuario | null
  ativo: boolean
  criado_em: string
  criado_por_nome: string | null
  ultimo_disparo_em: string | null
}
type Opcoes = {
  plataformas: { valor: string; rotulo: string }[]
  contas: ContaDaTarefa[]
  usuarios: Usuario[]
  equipes: { equipe: number; nomes: string[] }[]
}
// Uma linha da tela: a tarefa gravada ou a nova (a do "Adicionar Tarefa", no alto).
type Linha = {
  id: string
  nova: boolean
  plataformas: string[]
  contas: ContaDaTarefa[]
  tarefa: string
  vezes: number | null
  fimDeSemana: boolean
  dia: number | null
  cobrancaTipo: CobrancaTipo | null
  cobrancaUsuario: Usuario | null
}

// Os rótulos das plataformas, os mesmos da aba Contas (enquanto /tarefas/opcoes,
// que também traz os rótulos, não chega).
const PLATAFORMAS: Record<string, string> = {
  aliexpress: 'AliExpress',
  amazon: 'Amazon',
  carrefour: 'Carrefour',
  magalu: 'Magalu',
  mercadolivre: 'ML',
  netshoes: 'Netshoes',
  shein: 'Shein',
  shopee: 'Shopee',
  temu: 'Temu',
  tiktok: 'TikTok',
}

// As vezes por dia do menu: os horários se dividem por igual nas 24 horas, a partir
// das 09:00 (o disparo calcula igual, M-220). M-349: saíram 12 e 24 (o servidor ainda
// aceita; a tarefa gravada com elas mostra a dela, só no menu dela — vezesDoMenu).
const VEZES_POR_DIA = [1, 2, 3, 4, 6, 8]

// M-349: a semanal (dia_da_semana: 0 = segunda … 6 = domingo), sempre às 09:00.
const DIAS_DA_SEMANA = ['Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira', 'Sexta-feira', 'Sábado', 'Domingo']
const DIAS_NA_CELULA = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']

// Semanal = dia_da_semana com número de 0 a 6 (o 0 vale); null ou ausente = diária.
function ehSemanal(dia: number | null | undefined): dia is number {
  return typeof dia === 'number' && Number.isInteger(dia) && dia >= 0 && dia <= 6
}

const NOVA = 'nova'

function comparar(a: string, b: string): number {
  return a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
}

function rotuloPlataforma(p: string): string {
  return opcoes.value?.plataformas.find((o) => o.valor === p)?.rotulo ?? PLATAFORMAS[p] ?? p
}

function ordenarPlataformas(lista: string[]): string[] {
  return Array.from(new Set(lista)).sort((a, b) => comparar(rotuloPlataforma(a), rotuloPlataforma(b)))
}

// 09:00 + k × (24 ÷ vezes), k = 0 … vezes − 1, na ordem a partir das 09:00.
function horarios(vezes: number): string[] {
  const passo = 24 / vezes
  return Array.from({ length: vezes }, (_, k) => `${String((9 + k * passo) % 24).padStart(2, '0')}:00`)
}

function textoHorarios(vezes: number): string {
  return `Horários: ${horarios(vezes).join(', ')}.`
}

// À direita de cada opção do menu Frequência.
function detalheVezes(vezes: number): string {
  return vezes === 1 ? 'às 09:00' : `a cada ${24 / vezes} h`
}

// M-349: a célula e o Excel não citam mais o fim de semana (ele segue no menu e no
// disparo): "2x ao dia"; a semanal, "1x por semana · segunda".
function textoFrequencia(vezes: number | null, dia: number | null | undefined, vazio = '—'): string {
  if (ehSemanal(dia)) return `1x por semana · ${DIAS_NA_CELULA[dia]}`
  if (!vezes) return vazio
  return `${vezes}x ao dia`
}

// Nomes curtos (M-348): "Plataforma", "Equipes" ou só o nome do usuário.
function textoCobranca(tipo: CobrancaTipo | null, usuario: Usuario | null, vazio = '—'): string {
  if (tipo === 'plataforma') return 'Plataforma'
  if (tipo === 'equipe') return 'Equipes'
  if (tipo === 'usuario' && usuario) return usuario.nome
  return vazio
}

// tarefas-<departamento>-<data>.xlsx, como o contas-<departamento>-<data>.xlsx da
// aba Contas (o departamento em minúsculas, sem acento).
function nomeArquivoExcel(departamento: string, dia: string): string {
  const slug = departamento
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, '-')
  return `tarefas-${slug}-${dia}.xlsx`
}

// ------------------------------------------------------------------ dados
const tarefas = ref<Tarefa[]>([])
const opcoes = ref<Opcoes | null>(null)
const carregando = ref(true)
const erro = ref('')

function textoErro(e: any, padrao: string): string {
  const d = e?.data?.detail
  if (typeof d === 'string' && d) return d
  return d?.mensagem || d?.message || d?.code || padrao
}

// O departamento na busca: o slug do ?dept= ou, sem ele, o id da raiz.
function consultaDepartamento(): string {
  if (props.departamento) return `?dept=${encodeURIComponent(props.departamento)}`
  if (props.segmentId) return `?segment_id=${encodeURIComponent(props.segmentId)}`
  return ''
}

// Resposta de um departamento anterior ainda no ar é descartada.
let seqCarga = 0
async function carregar() {
  const qs = consultaDepartamento()
  const minha = ++seqCarga
  if (!qs) {
    tarefas.value = []
    opcoes.value = null
    carregando.value = false
    return
  }
  carregando.value = true
  erro.value = ''
  const [lista, op] = await Promise.allSettled([
    api<Tarefa[]>(`/api/pricing/tarefas${qs}`),
    api<Opcoes>(`/api/pricing/tarefas/opcoes${qs}`),
  ])
  if (minha !== seqCarga) return
  if (lista.status === 'fulfilled') tarefas.value = lista.value
  else erro.value = textoErro(lista.reason, 'load_failed')
  if (op.status === 'fulfilled') opcoes.value = op.value
  else if (!erro.value) erro.value = textoErro(op.reason, 'load_failed')
  carregando.value = false
}

// M-349: a semanal só aparece quando o servidor devolve dia_da_semana (alguma tarefa
// do departamento traz a chave, mesmo com null). Sem ela, nem a tela manda o campo.
const temDiaDaSemana = computed(() => tarefas.value.some((t) => 'dia_da_semana' in t))

function tarefaPorId(id: string): Tarefa | undefined {
  return tarefas.value.find((t) => t.id === id)
}

function contaPorId(id: string): ContaDaTarefa | undefined {
  return opcoes.value?.contas.find((c) => c.id === id)
}

// Linhas A–Z: pelo rótulo das plataformas e depois pela tarefa (como o servidor).
function chaveOrdem(t: Tarefa): string {
  return t.plataformas.map(rotuloPlataforma).sort(comparar).join(', ')
}

const tarefasOrdenadas = computed(() =>
  tarefas.value.slice().sort((a, b) => comparar(chaveOrdem(a), chaveOrdem(b)) || comparar(a.tarefa, b.tarefa)),
)

// --------------------------------------------------------------- filtros
const busca = ref('')
const plataformasDesmarcadas = ref<string[]>([])
// Contas ▾: pelo nome da conta, como na aba Contas ("atlas" vale para a atlas
// de todas as plataformas). Guarda o nome (minúsculo) DESMARCADO.
const nomesDesmarcados = ref<string[]>([])

function chaveNome(nome: string): string {
  return (nome || '').trim().toLocaleLowerCase('pt-BR')
}

function alternarNaLista(lista: string[], valor: string): string[] {
  return lista.includes(valor) ? lista.filter((v) => v !== valor) : [...lista, valor]
}

// As opções dos filtros: as plataformas e os nomes de conta das tarefas do departamento, A–Z.
const opcoesFiltroPlataforma = computed(() =>
  ordenarPlataformas(tarefas.value.flatMap((t) => t.plataformas)),
)

const opcoesFiltroContas = computed<{ valor: string; rotulo: string }[]>(() => {
  const porChave = new Map<string, string>()
  for (const t of tarefas.value) {
    for (const c of t.contas) {
      const chave = chaveNome(c.nome)
      if (!porChave.has(chave)) porChave.set(chave, (c.nome || '').trim())
    }
  }
  return Array.from(porChave, ([valor, rotulo]) => ({ valor, rotulo })).sort((x, y) => comparar(x.rotulo, y.rotulo))
})

// "Contas (2)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloFiltroContas = computed(() => {
  const total = opcoesFiltroContas.value.length
  const marcadas = opcoesFiltroContas.value.filter((o) => !nomesDesmarcados.value.includes(o.valor)).length
  return marcadas < total ? `Contas (${marcadas})` : 'Contas'
})

// Uma tarefa sai pelo filtro quando TODAS as plataformas (ou contas) dela estão
// desmarcadas; a que não tem nenhuma fica.
const tarefasVisiveis = computed(() => {
  const q = busca.value.trim().toLocaleLowerCase('pt-BR')
  const pd = plataformasDesmarcadas.value
  const nd = nomesDesmarcados.value
  return tarefasOrdenadas.value.filter((t) => {
    if (pd.length && t.plataformas.length && t.plataformas.every((p) => pd.includes(p))) return false
    if (nd.length && t.contas.length && t.contas.every((c) => nd.includes(chaveNome(c.nome)))) return false
    if (!q) return true
    return [t.tarefa, ...t.plataformas.map(rotuloPlataforma), ...t.contas.map((c) => c.nome)]
      .some((s) => (s || '').toLocaleLowerCase('pt-BR').includes(q))
  })
})

// ---------------------------------------------------------------- Layout
// Plataforma sempre; as outras, em A–Z, lembradas neste navegador.
const COLUNAS_LAYOUT = [
  { chave: 'cobranca', rotulo: 'Cobrança' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'frequencia', rotulo: 'Frequência' },
  { chave: 'tarefa', rotulo: 'Tarefa' },
]
const CHAVE_COLUNAS_OCULTAS = 'precos.tarefas.colunasOcultas'
// Guarda as DESMARCADAS: vazio = tudo à mostra (o começo).
const colunasOcultas = ref<string[]>([])

function mostra(chave: string): boolean {
  return !colunasOcultas.value.includes(chave)
}

function lerColunasOcultas(texto: string | null): string[] {
  const validas = new Set(COLUNAS_LAYOUT.map((c) => c.chave))
  return (texto || '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
}

function marcarColunas(marcar: boolean) {
  colunasOcultas.value = marcar ? [] : COLUNAS_LAYOUT.map((c) => c.chave)
}

// Na tabela: com a linha nova aberta, todas aparecem (ela só salva com tudo
// preenchido); o Layout e o Excel seguem a escolha.
function naTela(chave: string): boolean {
  return novaAberta.value || mostra(chave)
}

// Plataforma, as que estão na tela e a lixeira.
const totalColunas = computed(() => 2 + COLUNAS_LAYOUT.filter((c) => naTela(c.chave)).length)

// ----------------------------------------------------------------- textos
function textoPlataformas(lista: string[], vazio = '—'): string {
  if (!lista.length) return vazio
  const todas = opcoes.value?.plataformas ?? []
  if (todas.length > 1 && todas.every((o) => lista.includes(o.valor))) return `Todas (${todas.length})`
  return lista.map(rotuloPlataforma).sort(comparar).join(', ')
}

function tituloPlataformas(lista: string[]): string | undefined {
  return lista.length ? lista.map(rotuloPlataforma).sort(comparar).join(', ') : undefined
}

// A Plataforma na célula, inteira (M-347): o texto de textoPlataformas em pedaços que não
// quebram por dentro ("Amazon,", "ML,", "Shopee"); a linha só quebra entre os nomes.
// "Todas (N)" e o vazio são um pedaço só.
function pedacosPlataformas(lista: string[], vazio = '—'): string[] {
  const texto = textoPlataformas(lista, vazio)
  if (!lista.length || texto.startsWith('Todas (')) return [texto]
  const nomes = lista.map(rotuloPlataforma).sort(comparar)
  return nomes.map((n, i) => (i < nomes.length - 1 ? `${n},` : n))
}

// ------------------------------------------------- texto da tarefa (M-347)
// Só para mostrar e para abrir a caixa: o texto gravado não muda. A mesma regra de
// separar da mensagem do Threema (itens_da_tarefa, precos_tarefas_disparo.py, M-346).
// Quebra de linha: \r\n, \r ou \n.
const QUEBRA_TAREFA = /\r\n|\r|\n/
// Um número de item no meio de uma linha só: "1." (sem zero na frente), no início ou
// depois de espaço, e o ponto não seguido de dígito ("2.5%", "1.000" e "03.12" ficam).
const NUMERO_DO_ITEM = /(^|\s)([1-9][0-9]*)\.(?![0-9])/g
// A linha numerada: começa com número e ponto (sem dígito depois do ponto) e os espaços depois.
const COMECA_COM_NUMERO = /^([0-9]+)\.(?![0-9])\s*/

type ParteDaTarefa = { tipo: 'nome' | 'item' | 'texto'; numero: string; texto: string }

// Uma linha só: quebra antes de cada número de item que é o esperado (1, depois 2, 3…).
// Os fora de ordem ficam no texto: "x 2.a 1.b 3.c" → ["x 2.a", "1.b 3.c"].
function separarNumeros(linha: string): string[] {
  const cortes: number[] = []
  let esperado = 1
  for (const m of linha.matchAll(NUMERO_DO_ITEM)) {
    if (Number(m[2]) === esperado) {
      cortes.push((m.index ?? 0) + m[1].length)
      esperado += 1
    }
  }
  const limites = [0, ...cortes, linha.length]
  const pedacos: string[] = []
  for (let i = 0; i < limites.length - 1; i++) {
    const p = linha.slice(limites[i], limites[i + 1]).trim()
    if (p) pedacos.push(p)
  }
  return pedacos
}

// A linha numerada sai com um espaço só depois do ponto: "1.ativar" → "1. ativar".
function espacoDepoisDoNumero(linha: string): string {
  const m = COMECA_COM_NUMERO.exec(linha)
  if (!m) return linha
  const resto = linha.slice(m[0].length)
  return resto ? `${m[1]}. ${resto}` : `${m[1]}.`
}

// O texto em linhas: sem os espaços das pontas e sem as linhas vazias; com uma linha
// só, separada nos números ("1.", "2."…). Texto vazio: nenhuma linha.
function itensDaTarefa(texto: string): string[] {
  let linhas = (texto || '').split(QUEBRA_TAREFA).map((x) => x.trim()).filter((x) => x)
  if (linhas.length === 1) linhas = separarNumeros(linhas[0])
  return linhas.map(espacoDepoisDoNumero)
}

// Na célula: as linhas numeradas viram item ("1." e o texto recuado). Havendo alguma,
// a 1ª linha sem número é o nome (negrito); as outras sem número, texto normal. Sem
// nenhuma numerada: tudo texto normal, sem negrito.
function partesDaTarefa(texto: string): ParteDaTarefa[] {
  const itens = itensDaTarefa(texto)
  const numeros = itens.map((x) => COMECA_COM_NUMERO.exec(x))
  const algumaNumerada = numeros.some((m) => !!m)
  return itens.map((x, i): ParteDaTarefa => {
    const m = numeros[i]
    if (m) return { tipo: 'item', numero: m[1], texto: x.slice(m[0].length) }
    if (algumaNumerada && i === 0) return { tipo: 'nome', numero: '', texto: x }
    return { tipo: 'texto', numero: '', texto: x }
  })
}

// O que a caixa de editar abre: com quebras, o texto como gravado; numa linha só, já
// separado ("1. ativar…" em linhas).
function textoParaEditar(texto: string): string {
  return QUEBRA_TAREFA.test(texto || '') ? texto : itensDaTarefa(texto).join('\n')
}

// A caixa de várias linhas cresce com o texto (altura do conteúdo + a borda).
function ajustarAltura(el: HTMLTextAreaElement | null | undefined) {
  if (!el?.style) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`
}

function crescer(ev: Event) {
  ajustarAltura(ev.target as HTMLTextAreaElement | null)
}

// As contas que o menu Conta oferece: só as das plataformas escolhidas, A–Z
// (com várias plataformas, "Amazon · atlas").
function contasDisponiveis(plataformas: string[]): { conta: ContaDaTarefa; rotulo: string }[] {
  const varias = plataformas.length > 1
  return (opcoes.value?.contas ?? [])
    .filter((c) => plataformas.includes(c.plataforma))
    .map((c) => ({ conta: c, rotulo: varias ? `${rotuloPlataforma(c.plataforma)} · ${c.nome}` : c.nome }))
    .sort((a, b) => comparar(a.rotulo, b.rotulo))
}

function textoContas(plataformas: string[], contas: ContaDaTarefa[], vazio = '—'): string {
  if (!contas.length) return vazio
  const disponiveis = contasDisponiveis(plataformas)
  if (disponiveis.length > 1 && disponiveis.every((d) => contas.some((c) => c.id === d.conta.id))) {
    return `Todas (${disponiveis.length})`
  }
  return contas.map((c) => c.nome).sort(comparar).join(', ')
}

// Os nomes ao passar o mouse (com várias plataformas, "Amazon · atlas").
function tituloContas(plataformas: string[], contas: ContaDaTarefa[]): string | undefined {
  if (!contas.length) return undefined
  const varias = plataformas.length > 1
  return contas
    .map((c) => (varias ? `${rotuloPlataforma(c.plataforma)} · ${c.nome}` : c.nome))
    .sort(comparar)
    .join(', ')
}

function notaContas(plataformas: string[]): string {
  return plataformas.length === 1
    ? `Só as contas da plataforma escolhida (${rotuloPlataforma(plataformas[0])}).`
    : 'Só as contas das plataformas escolhidas.'
}

// Rodapé do menu Cobrança: as equipes de verdade (commercial_team dos usuários
// ativos com Threema), em ordem numérica.
const rodapeCobranca = computed(() => {
  const partes = (opcoes.value?.equipes ?? [])
    .slice()
    .sort((a, b) => a.equipe - b.equipe)
    .map((e) => `equipe ${e.equipe}: ${e.nomes.join(', ')}`)
  return 'Pelo Threema vai uma cobrança dividida por equipe. "Equipes": cada equipe recebe a sua parte'
    + (partes.length ? ` (${partes.join('; ')})` : '')
    + '.'
})

// --------------------------------------------------------- linha nova
const novaAberta = ref(false)
const salvandoNova = ref(false)
const nova = reactive({
  plataformas: [] as string[],
  conta_ids: [] as string[],
  tarefa: '',
  vezes_por_dia: null as number | null,
  fim_de_semana: false,
  dia_da_semana: null as number | null,
  cobranca_tipo: null as CobrancaTipo | null,
  cobranca_usuario_id: null as string | null,
})

// Salva só com tudo preenchido.
const novaCompleta = computed(() =>
  nova.plataformas.length > 0
  && nova.conta_ids.length > 0
  && nova.tarefa.trim() !== ''
  && nova.vezes_por_dia != null
  && nova.cobranca_tipo != null
  && (nova.cobranca_tipo !== 'usuario' || !!nova.cobranca_usuario_id),
)

function abrirNova() {
  if (!podeEditar.value) return
  nova.plataformas = []
  nova.conta_ids = []
  nova.tarefa = ''
  nova.vezes_por_dia = null
  nova.fim_de_semana = false
  nova.dia_da_semana = null
  nova.cobranca_tipo = null
  nova.cobranca_usuario_id = null
  novaAberta.value = true
  void nextTick(() => {
    const el = document.getElementById('nova-tarefa') as HTMLTextAreaElement | null
    el?.focus()
  })
}

function fecharNova() {
  novaAberta.value = false
  if (menu.value?.id === NOVA) menu.value = null
}

async function salvarNova() {
  if (!podeEditar.value || !novaCompleta.value || salvandoNova.value) return
  salvandoNova.value = true
  try {
    const corpo: Record<string, unknown> = {
      segment_id: props.segmentId,
      plataformas: nova.plataformas,
      conta_ids: nova.conta_ids,
      tarefa: nova.tarefa.trim(),
      vezes_por_dia: nova.vezes_por_dia,
      fim_de_semana: nova.fim_de_semana,
      cobranca_tipo: nova.cobranca_tipo,
    }
    if (nova.cobranca_tipo === 'usuario') corpo.cobranca_usuario_id = nova.cobranca_usuario_id
    // M-349: com a chave no servidor, o dia vai junto (null na diária); sem ela, não vai.
    if (temDiaDaSemana.value) corpo.dia_da_semana = ehSemanal(nova.dia_da_semana) ? nova.dia_da_semana : null
    const criada = await api<Tarefa>('/api/pricing/tarefas', { method: 'POST', body: corpo })
    if (!tarefas.value.some((t) => t.id === criada.id)) tarefas.value.push(criada)
    // Filtros que a esconderiam voltam a ficar marcados para ela aparecer.
    plataformasDesmarcadas.value = plataformasDesmarcadas.value.filter((p) => !criada.plataformas.includes(p))
    const nomes = new Set(criada.contas.map((c) => chaveNome(c.nome)))
    nomesDesmarcados.value = nomesDesmarcados.value.filter((n) => !nomes.has(n))
    fecharNova()
    emit('mudou')
  } catch (e: any) {
    erro.value = textoErro(e, 'create_failed')
  } finally {
    salvandoNova.value = false
  }
}

// As linhas da tela: a nova no alto (enquanto aberta) e as tarefas A–Z.
const linhas = computed<Linha[]>(() => {
  const out: Linha[] = []
  if (novaAberta.value) {
    out.push({
      id: NOVA,
      nova: true,
      plataformas: nova.plataformas,
      contas: nova.conta_ids.map(contaPorId).filter((c): c is ContaDaTarefa => !!c),
      tarefa: nova.tarefa,
      vezes: nova.vezes_por_dia,
      fimDeSemana: nova.fim_de_semana,
      dia: temDiaDaSemana.value ? nova.dia_da_semana : null,
      cobrancaTipo: nova.cobranca_tipo,
      cobrancaUsuario: opcoes.value?.usuarios.find((u) => u.id === nova.cobranca_usuario_id) ?? null,
    })
  }
  for (const t of tarefasVisiveis.value) {
    out.push({
      id: t.id,
      nova: false,
      plataformas: t.plataformas,
      contas: t.contas,
      tarefa: t.tarefa,
      vezes: t.vezes_por_dia,
      fimDeSemana: t.fim_de_semana,
      dia: t.dia_da_semana ?? null,
      cobrancaTipo: t.cobranca_tipo,
      cobrancaUsuario: t.cobranca_usuario,
    })
  }
  return out
})

// A célula vazia: "—" na tarefa gravada; "— escolha —" na nova.
function vazioDa(l: Linha): string {
  return l.nova ? '— escolha —' : '—'
}

// --------------------------------------------------- gravar (verde da Contas)
const verdes = ref<Set<string>>(new Set())

function flash(id: string, campo: Campo) {
  const k = `${id}::${campo}`
  verdes.value.add(k)
  setTimeout(() => verdes.value.delete(k), 1200)
}

function estaVerde(id: string, campo: Campo): boolean {
  return verdes.value.has(`${id}::${campo}`)
}

// Um PATCH por vez em cada tarefa (na ordem dos cliques); a resposta só entra
// se for a do último clique. Deu erro: relê a lista (o valor antigo volta) e
// mostra a recusa do servidor.
const filas = new Map<string, Promise<void>>()
const ultimos = new Map<string, number>()

function substituir(t: Tarefa) {
  const i = tarefas.value.findIndex((x) => x.id === t.id)
  if (i >= 0) tarefas.value[i] = t
}

function gravar(id: string, campo: Campo, corpo: Record<string, unknown>): Promise<void> {
  const seq = (ultimos.get(id) ?? 0) + 1
  ultimos.set(id, seq)
  const atual = (filas.get(id) ?? Promise.resolve()).then(async () => {
    try {
      const r = await api<Tarefa>(`/api/pricing/tarefas/${id}`, { method: 'PATCH', body: corpo })
      if (ultimos.get(id) === seq) {
        substituir(r)
        flash(id, campo)
      }
    } catch (e: any) {
      const texto = textoErro(e, 'save_failed')
      await carregar()
      erro.value = texto
    }
  })
  filas.set(id, atual)
  return atual
}

// ------------------------------------------------------ menus da célula
const menu = ref<{ id: string; campo: Campo } | null>(null)

function menuAberto(id: string, campo: Campo): boolean {
  return menu.value?.id === id && menu.value?.campo === campo
}

function alternarMenu(id: string, campo: Campo, aberto: boolean) {
  if (aberto) {
    if (!podeEditar.value) return
    if (editandoTarefa.value) gravarTarefa()
    menu.value = { id, campo }
  } else if (menuAberto(id, campo)) {
    menu.value = null
  }
}

// Plataforma: as que têm conta no departamento (e as que a linha já tem), A–Z.
function opcoesPlataformaDa(l: Linha): { valor: string; rotulo: string }[] {
  const valores = ordenarPlataformas([...(opcoes.value?.plataformas ?? []).map((o) => o.valor), ...l.plataformas])
  return valores.map((valor) => ({ valor, rotulo: rotuloPlataforma(valor) }))
}

function mudarPlataformas(l: Linha, lista: string[]) {
  const escolhidas = ordenarPlataformas(lista)
  if (l.nova) {
    nova.plataformas = escolhidas
    // Tirar uma plataforma tira as contas dela.
    nova.conta_ids = nova.conta_ids.filter((id) => {
      const c = contaPorId(id)
      return !!c && escolhidas.includes(c.plataforma)
    })
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.plataformas = escolhidas
  t.contas = t.contas.filter((c) => escolhidas.includes(c.plataforma))
  void gravar(t.id, 'plataformas', { plataformas: escolhidas })
}

function alternarPlataforma(l: Linha, p: string) {
  mudarPlataformas(l, alternarNaLista(l.plataformas, p))
}

function marcarPlataformas(l: Linha, marcar: boolean) {
  mudarPlataformas(l, marcar ? opcoesPlataformaDa(l).map((o) => o.valor) : [])
}

function mudarContas(l: Linha, ids: string[]) {
  if (l.nova) {
    nova.conta_ids = ids
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.contas = ids
    .map((id) => contaPorId(id) ?? t.contas.find((c) => c.id === id))
    .filter((c): c is ContaDaTarefa => !!c)
  void gravar(t.id, 'contas', { conta_ids: ids })
}

function alternarConta(l: Linha, id: string) {
  mudarContas(l, alternarNaLista(l.contas.map((c) => c.id), id))
}

function marcarContas(l: Linha, marcar: boolean) {
  mudarContas(l, marcar ? contasDisponiveis(l.plataformas).map((d) => d.conta.id) : [])
}

// Frequência e Cobrança são de uma escolha: a caixa marcada não desmarca
// sozinha (clicar nela de novo deixa como está), como o Data do Resumo.
function manterMarcada(ev?: Event) {
  if (ev?.target) (ev.target as HTMLInputElement).checked = true
}

// M-349: as vezes do menu desta linha. A tarefa gravada com 12 ou 24 (que saíram do
// menu) mostra a dela, marcada, depois de "8x ao dia"; trocada por outra, some.
function vezesDoMenu(l: Linha): number[] {
  if (l.nova || l.vezes == null || ehSemanal(l.dia) || VEZES_POR_DIA.includes(l.vezes)) return VEZES_POR_DIA
  return [...VEZES_POR_DIA, l.vezes].sort((a, b) => a - b)
}

// Na semanal, "1x ao dia" não fica marcada (embora vezes_por_dia seja 1).
function vezesMarcada(l: Linha, vezes: number): boolean {
  return !ehSemanal(l.dia) && l.vezes === vezes
}

// Rodapé do menu: na semanal, o dia escolhido ("Horário: segunda-feira, 09:00.");
// na diária, os horários, como antes.
function rodapeFrequencia(l: Linha): string {
  if (ehSemanal(l.dia)) return `Horário: ${DIAS_DA_SEMANA[l.dia].toLocaleLowerCase('pt-BR')}, 09:00.`
  return l.vezes ? textoHorarios(l.vezes) : ''
}

const notaFrequencia = computed(() => (temDiaDaSemana.value
  ? 'Escolha 1x por semana ou quantas vezes por dia. Os horários do dia se dividem por igual nas 24 horas, a partir das 09:00.'
  : 'Sempre diária: escolha quantas vezes por dia. Os horários se dividem por igual nas 24 horas, a partir das 09:00.'))

// Diária. Com a chave do servidor, vai junto dia_da_semana: null (sai da semanal,
// também para "1x ao dia", que tem as mesmas vezes mas grava); sem ela, só as vezes.
function escolherVezes(l: Linha, vezes: number, ev?: Event) {
  manterMarcada(ev)
  if (l.nova) {
    nova.vezes_por_dia = vezes
    nova.dia_da_semana = null
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || (!ehSemanal(t.dia_da_semana) && t.vezes_por_dia === vezes)) return
  t.vezes_por_dia = vezes
  const corpo: Record<string, unknown> = { vezes_por_dia: vezes }
  if (temDiaDaSemana.value) {
    t.dia_da_semana = null
    corpo.dia_da_semana = null
  }
  void gravar(t.id, 'frequencia', corpo)
}

// M-349: "1x por semana" (só com a chave do servidor). Marcar começa na segunda (0);
// já marcada, clicar de novo não grava nem troca o dia.
function escolherSemanal(l: Linha, ev?: Event) {
  manterMarcada(ev)
  if (!temDiaDaSemana.value) return
  if (l.nova) {
    if (ehSemanal(nova.dia_da_semana)) return
    nova.vezes_por_dia = 1
    nova.dia_da_semana = 0
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || ehSemanal(t.dia_da_semana)) return
  t.vezes_por_dia = 1
  t.dia_da_semana = 0
  void gravar(t.id, 'frequencia', { vezes_por_dia: 1, dia_da_semana: 0 })
}

// O dia da semanal: um só; o já marcado não grava.
function escolherDia(l: Linha, dia: number, ev?: Event) {
  manterMarcada(ev)
  if (!temDiaDaSemana.value || !ehSemanal(dia)) return
  if (l.nova) {
    nova.vezes_por_dia = 1
    nova.dia_da_semana = dia
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || t.dia_da_semana === dia) return
  t.vezes_por_dia = 1
  t.dia_da_semana = dia
  void gravar(t.id, 'frequencia', { vezes_por_dia: 1, dia_da_semana: dia })
}

function alternarFimDeSemana(l: Linha) {
  if (l.nova) {
    nova.fim_de_semana = !nova.fim_de_semana
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.fim_de_semana = !t.fim_de_semana
  void gravar(t.id, 'frequencia', { fim_de_semana: t.fim_de_semana })
}

// Uma escolha: "Plataforma", "Equipes" ou um usuário.
// O usuário só vai no tipo "usuario".
function escolherCobranca(l: Linha, tipo: CobrancaTipo, usuario: Usuario | null = null, ev?: Event) {
  manterMarcada(ev)
  if (l.nova) {
    nova.cobranca_tipo = tipo
    nova.cobranca_usuario_id = tipo === 'usuario' && usuario ? usuario.id : null
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  if (t.cobranca_tipo === tipo && (tipo !== 'usuario' || t.cobranca_usuario?.id === usuario?.id)) return
  t.cobranca_tipo = tipo
  t.cobranca_usuario = tipo === 'usuario' ? usuario : null
  const corpo: Record<string, unknown> = { cobranca_tipo: tipo }
  if (tipo === 'usuario' && usuario) corpo.cobranca_usuario_id = usuario.id
  void gravar(t.id, 'cobranca', corpo)
}

function cobrancaMarcada(l: Linha, tipo: CobrancaTipo, usuario: Usuario | null = null): boolean {
  if (l.cobrancaTipo !== tipo) return false
  return tipo !== 'usuario' || l.cobrancaUsuario?.id === usuario?.id
}

// ------------------------------------------------------------- Tarefa
// Caixa de várias linhas (M-347): Enter quebra a linha; sair ou Ctrl/Cmd+Enter grava
// (um PATCH só: quem grava fecha a caixa, e o sair que vem depois não acha o que gravar);
// Esc desiste (o sair depois também não grava).
const editandoTarefa = ref<string | null>(null)
const valorTarefa = ref('')
// O que a caixa abriu: sem mudança da pessoa, não grava.
let valorAberto = ''
let campoTarefa: HTMLTextAreaElement | null = null

function guardarCampoTarefa(el: any) {
  if (el) campoTarefa = el as HTMLTextAreaElement
}

function abrirTarefa(l: Linha) {
  if (!podeEditar.value || l.nova || editandoTarefa.value === l.id) return
  if (editandoTarefa.value) gravarTarefa()
  editandoTarefa.value = l.id
  valorAberto = textoParaEditar(l.tarefa)
  valorTarefa.value = valorAberto
  void nextTick(() => {
    ajustarAltura(campoTarefa)
    campoTarefa?.focus()
    campoTarefa?.select()
  })
}

function cancelarTarefa() {
  editandoTarefa.value = null
  valorTarefa.value = ''
  valorAberto = ''
}

// Síncrono: pega o valor e fecha o campo no mesmo instante (o PATCH vai depois).
function gravarTarefa() {
  const id = editandoTarefa.value
  if (!id) return
  const texto = valorTarefa.value.trim()
  const aberto = valorAberto.trim()
  editandoTarefa.value = null
  valorTarefa.value = ''
  valorAberto = ''
  const t = tarefaPorId(id)
  if (!t || !texto || texto === aberto || texto === t.tarefa) return
  t.tarefa = texto
  void gravar(id, 'tarefa', { tarefa: texto })
}

// Ctrl/Cmd+Enter grava; o Enter sozinho só quebra a linha.
function enterNaTarefa(ev: KeyboardEvent) {
  if (ev.isComposing || !(ev.ctrlKey || ev.metaKey)) return
  ev.preventDefault()
  gravarTarefa()
}

// Na tarefa nova, Ctrl/Cmd+Enter faz o que o Enter fazia: o ✓ (salva só com tudo preenchido).
function enterNaNova(ev: KeyboardEvent) {
  if (ev.isComposing || !(ev.ctrlKey || ev.metaKey)) return
  ev.preventDefault()
  void salvarNova()
}

// ------------------------------------------------------------- lixeira
async function excluir(l: Linha) {
  const t = tarefaPorId(l.id)
  if (!t || !podeEditar.value) return
  if (!confirm(`Excluir tarefa "${t.tarefa}"?`)) return
  try {
    await api(`/api/pricing/tarefas/${t.id}`, { method: 'DELETE' })
    tarefas.value = tarefas.value.filter((x) => x.id !== t.id)
    emit('mudou')
  } catch (e: any) {
    erro.value = textoErro(e, 'delete_failed')
  }
}

// --------------------------------------------------------------- Excel
// As linhas da tela (busca e filtros, na ordem da tabela) com as colunas à
// vista (Layout), com o texto da célula; vazio fica em branco, não "—".
function linhasExcel(): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  const cab: CelulaPlanilha[] = ['Plataforma']
  if (mostra('conta')) cab.push('Conta')
  if (mostra('tarefa')) cab.push('Tarefa')
  if (mostra('frequencia')) cab.push('Frequência')
  if (mostra('cobranca')) cab.push('Cobrança')
  const out: CelulaPlanilha[][] = [cab]
  for (const t of tarefasVisiveis.value) {
    const l: CelulaPlanilha[] = [semTraco(textoPlataformas(t.plataformas))]
    if (mostra('conta')) l.push(semTraco(textoContas(t.plataformas, t.contas)))
    if (mostra('tarefa')) l.push(t.tarefa)
    if (mostra('frequencia')) l.push(semTraco(textoFrequencia(t.vezes_por_dia, t.dia_da_semana)))
    if (mostra('cobranca')) l.push(semTraco(textoCobranca(t.cobranca_tipo, t.cobranca_usuario)))
    out.push(l)
  }
  return out
}

function exportarExcel() {
  if (!tarefasVisiveis.value.length) return
  const bytes = gerarXlsx(linhasExcel(), 'Tarefas')
  const blob = new Blob([bytes as BlobPart], { type: TIPO_XLSX })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = nomeArquivoExcel(props.departamentoNome, isoToday())
  a.click()
  URL.revokeObjectURL(url)
}

// --------------------------------------------------------------- ciclo
// Trocar de departamento: os filtros voltam tudo marcado e nada aberto fica.
// A chave é o slug (o id da raiz chega depois de /api/segments e não relê).
watch(
  () => props.departamento || props.segmentId,
  () => {
    busca.value = ''
    plataformasDesmarcadas.value = []
    nomesDesmarcados.value = []
    menu.value = null
    cancelarTarefa()
    novaAberta.value = false
    tarefas.value = []
    opcoes.value = null
    void carregar()
  },
)

onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS))
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch {
      /* navegador sem armazenamento: vale só nesta visita */
    }
  })
  void carregar()
})
</script>

<template>
  <div class="space-y-3">
    <!-- Barra (molde da aba Contas, tudo com 28px, h-7): Buscar | Plataforma ▾ |
         Contas ▾ | Layout ▾ | Excel … à direita N tarefa(s) e Adicionar Tarefa
         (só o administrador). Sem Equipes e sem Vincular Integrações. -->
    <div class="flex flex-wrap items-center gap-2" data-barra-tarefas>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          placeholder="Buscar tarefa..."
          class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          data-campo="busca-tarefas"
        />
      </div>
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': plataformasDesmarcadas.length }"
            data-filtro-plataforma
          >
            Plataforma
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-plataforma
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="plataformasDesmarcadas = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="plataformasDesmarcadas = [...opcoesFiltroPlataforma]">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="p in opcoesFiltroPlataforma"
                :key="p"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!plataformasDesmarcadas.includes(p)"
                  @change="plataformasDesmarcadas = alternarNaLista(plataformasDesmarcadas, p)"
                />
                {{ rotuloPlataforma(p) }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': nomesDesmarcados.length }"
            data-filtro-contas
          >
            {{ rotuloFiltroContas }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-contas
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="nomesDesmarcados = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="nomesDesmarcados = opcoesFiltroContas.map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in opcoesFiltroContas"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!nomesDesmarcados.includes(o.valor)"
                  @change="nomesDesmarcados = alternarNaLista(nomesDesmarcados, o.valor)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Layout ▾: "Marcar todas · Limpar" + Cobrança, Conta, Frequência e
           Tarefa (A–Z; a Plataforma fica sempre). Lembrado neste navegador. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout-tarefas">
            Layout
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-layout-tarefas
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex h-6 items-center gap-2 px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-limpar" @click="marcarColunas(false)">Limpar</button>
            </div>
            <label
              v-for="c in COLUNAS_LAYOUT"
              :key="c.chave"
              class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
            >
              <input
                type="checkbox"
                class="size-4 shrink-0 accent-primary"
                :checked="mostra(c.chave)"
                :data-campo="`layout-tarefas-${c.chave}`"
                @change="colunasOcultas = alternarNaLista(colunasOcultas, c.chave)"
              />
              <span class="truncate">{{ c.rotulo }}</span>
            </label>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button class="btn btn-sm h-7 py-0" :disabled="!tarefasVisiveis.length" data-acao="excel-tarefas" @click="exportarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <span class="ml-auto text-xs text-muted-foreground" data-contador-tarefas>
        {{ tarefasVisiveis.length }} tarefa(s)
      </span>
      <button
        v-if="podeEditar"
        class="btn btn-sm h-7 py-0 btn-primary"
        :disabled="novaAberta"
        data-acao="adicionar-tarefa"
        @click="abrirNova"
      >
        <Plus class="h-4 w-4 mr-1" /> Adicionar Tarefa
      </button>
    </div>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" data-erro-tarefas>
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <!-- Visual da sub-aba Tabela de Preços: moldura fina (rounded), cabeçalho
         de 24px, linhas de 34px só com o traço de cima, 12px, sem linha vertical.
         Plataforma (150px) e Tarefa à esquerda; as outras no centro.
         M-237 (02/12/2026): .tabela-padrao (globals.css): cabeçalho e linha com o
         mouse na cor do tema, letra preta de 11px/700 no cabeçalho e 12px/400 nas
         células; saíram o hover próprio e a letra cinza do "—" (a linha nova
         continua como era).
         M-347 (03/12/2026): Plataforma 150, Conta 130, Frequência 215, Cobrança 200;
         a Tarefa fica com o resto, nunca menos de 240px (tela estreita: a tabela rola
         de lado aqui dentro). Linha de no mínimo 34px, que cresce; tudo no meio. -->
    <div class="border rounded overflow-auto max-h-[calc(100vh-320px)]">
      <table class="tabela-padrao w-full text-xs border-collapse" data-tabela-tarefas>
        <thead class="sticky top-0 bg-background z-10">
          <tr>
            <th class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[150px] min-w-[150px] max-w-[150px]" data-coluna="plataforma">Plataforma</th>
            <th v-if="naTela('conta')" class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-[130px] min-w-[130px] max-w-[130px]" data-coluna="conta">Conta</th>
            <th v-if="naTela('tarefa')" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] min-w-[240px]" data-coluna="tarefa">Tarefa</th>
            <th v-if="naTela('frequencia')" class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-[215px] min-w-[215px] max-w-[215px]" data-coluna="frequencia">Frequência</th>
            <th v-if="naTela('cobranca')" class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-[200px] min-w-[200px] max-w-[200px]" data-coluna="cobranca">Cobrança</th>
            <th class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-16" data-coluna="lixeira"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !tarefas.length && !novaAberta" class="border-t">
            <td :colspan="totalColunas" class="text-center py-6 text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <!-- A nova (azul-claro, no alto) e as tarefas A–Z. -->
          <tr
            v-for="l in linhas"
            :key="l.id"
            class="h-[34px] border-t align-middle"
            :class="l.nova ? 'bg-blue-50/40 dark:bg-blue-900/10' : ''"
            :data-linha-tarefa="l.nova ? 'nova' : l.id"
          >
            <!-- Plataforma: várias; as que têm conta no departamento, A–Z. Inteira,
                 quebrando só entre os nomes (M-347). -->
            <td
              class="px-2 py-1 text-xs text-left w-[150px] min-w-[150px] max-w-[150px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'plataformas'), 'cursor-pointer': podeEditar }"
              data-coluna="plataforma"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'plataformas')"
                @update:open="alternarMenu(l.id, 'plataformas', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !l.plataformas.length }"
                    :title="tituloPlataformas(l.plataformas)"
                    data-celula="plataformas"
                  ><template v-for="(p, i) in pedacosPlataformas(l.plataformas, vazioDa(l))" :key="i">{{ i ? ' ' : '' }}<span class="whitespace-nowrap">{{ p }}</span></template></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="plataformas"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <label
                        v-for="o in opcoesPlataformaDa(l)"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.plataformas.includes(o.valor)"
                          :data-plataforma="o.valor"
                          @change="alternarPlataforma(l, o.valor)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else :title="tituloPlataformas(l.plataformas)" data-leitura="plataformas"><template v-for="(p, i) in pedacosPlataformas(l.plataformas)" :key="i">{{ i ? ' ' : '' }}<span class="whitespace-nowrap">{{ p }}</span></template></div>
            </td>

            <!-- Conta: várias; só as das plataformas escolhidas, A–Z. Até 3 linhas e
                 "…"; inteira ao passar o mouse (M-347). -->
            <td
              v-if="naTela('conta')"
              class="px-2 py-1 text-xs text-center w-[130px] min-w-[130px] max-w-[130px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'contas'), 'cursor-pointer': podeEditar }"
              data-coluna="conta"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'contas')"
                @update:open="alternarMenu(l.id, 'contas', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-center"
                    :class="{ 'text-muted-foreground': l.nova && !l.contas.length }"
                    :title="tituloContas(l.plataformas, l.contas)"
                    data-celula="contas"
                  ><span class="line-clamp-3 [overflow-wrap:anywhere]">{{ textoContas(l.plataformas, l.contas, vazioDa(l)) }}</span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="contas"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-contas>{{ notaContas(l.plataformas) }}</p>
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarContas(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarContas(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <label
                        v-for="d in contasDisponiveis(l.plataformas)"
                        :key="d.conta.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.contas.some((c) => c.id === d.conta.id)"
                          :data-conta="d.conta.id"
                          @change="alternarConta(l, d.conta.id)"
                        />
                        <span class="truncate">{{ d.rotulo }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="line-clamp-3 [overflow-wrap:anywhere]" :title="tituloContas(l.plataformas, l.contas)" data-leitura="contas">{{ textoContas(l.plataformas, l.contas) }}</div>
            </td>

            <!-- Tarefa (M-347): inteira, à esquerda; o nome em negrito e um item por
                 linha ("1. ativar…"), a continuação recuada no texto do item (só na
                 tela: o texto gravado não muda). Sempre como texto, nunca HTML.
                 Editar e a nova: caixa de várias linhas que cresce com o texto. -->
            <td
              v-if="naTela('tarefa')"
              class="w-full min-w-[240px] px-2 py-2 text-xs leading-[18px] text-left"
              :class="{
                'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'tarefa'),
                'cursor-pointer': podeEditar && !l.nova,
              }"
              data-coluna="tarefa"
              @click="abrirTarefa(l)"
            >
              <textarea
                v-if="l.nova"
                id="nova-tarefa"
                v-model="nova.tarefa"
                rows="1"
                placeholder="Descreva a tarefa"
                class="block w-full resize-none overflow-hidden rounded border bg-background px-1.5 py-1 text-xs leading-[18px]"
                data-campo="nova-tarefa"
                @input="crescer"
                @keydown.enter="enterNaNova"
                @keydown.escape.prevent="fecharNova"
              />
              <textarea
                v-else-if="editandoTarefa === l.id"
                :ref="guardarCampoTarefa"
                v-model="valorTarefa"
                rows="1"
                class="block w-full resize-none overflow-hidden rounded border bg-background px-1.5 py-1 text-xs leading-[18px] outline-none"
                data-campo="tarefa"
                @input="crescer"
                @blur="gravarTarefa"
                @keydown.enter="enterNaTarefa"
                @keydown.escape.prevent="cancelarTarefa"
              />
              <div v-else-if="!partesDaTarefa(l.tarefa).length" data-texto-tarefa>—</div>
              <div v-else class="[overflow-wrap:anywhere]" data-texto-tarefa>
                <div
                  v-for="(p, i) in partesDaTarefa(l.tarefa)"
                  :key="i"
                  :class="p.tipo === 'item' ? 'flex' : p.tipo === 'nome' ? 'font-bold' : ''"
                  :data-parte-tarefa="p.tipo"
                >
                  <template v-if="p.tipo === 'item'"><span class="shrink-0 whitespace-pre">{{ p.numero }}. </span><span class="min-w-0">{{ p.texto }}</span></template>
                  <template v-else>{{ p.texto }}</template>
                </div>
              </div>
            </td>

            <!-- Frequência: uma escolha + "Fazer aos finais de semana". M-349: sem 12x e
                 24x (a gravada com elas aparece só no menu dela); com a chave
                 dia_da_semana do servidor, "1x por semana" no alto e os dias abaixo dela
                 (recuados, em duas colunas); na semanal, sem o fim de semana. A célula
                 não cita mais o fim de semana. -->
            <td
              v-if="naTela('frequencia')"
              class="px-2 py-1 text-xs text-center w-[215px] min-w-[215px] max-w-[215px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'frequencia'), 'cursor-pointer': podeEditar }"
              data-coluna="frequencia"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'frequencia')"
                @update:open="alternarMenu(l.id, 'frequencia', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full truncate text-center"
                    :class="{ 'text-muted-foreground': l.nova && !l.vezes }"
                    :title="textoFrequencia(l.vezes, l.dia, '') || undefined"
                    data-celula="frequencia"
                  >{{ textoFrequencia(l.vezes, l.dia, vazioDa(l)) }}</button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="frequencia"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-frequencia>{{ notaFrequencia }}</p>
                    <div class="border-t pt-1">
                      <template v-if="temDiaDaSemana">
                        <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="ehSemanal(l.dia)"
                            data-frequencia="semanal"
                            @change="escolherSemanal(l, $event)"
                          />
                          <span>1x por semana</span>
                          <span class="ml-auto text-muted-foreground">às 09:00</span>
                        </label>
                        <div v-if="ehSemanal(l.dia)" class="grid grid-cols-2 pl-4" data-dias-semana>
                          <label
                            v-for="(nome, i) in DIAS_DA_SEMANA"
                            :key="i"
                            class="flex h-6 cursor-pointer items-center gap-1.5 rounded px-1 hover:bg-muted/50"
                          >
                            <input
                              type="checkbox"
                              class="size-4 shrink-0 accent-primary"
                              :checked="l.dia === i"
                              :data-dia="i"
                              @change="escolherDia(l, i, $event)"
                            />
                            <span class="whitespace-nowrap">{{ nome }}</span>
                          </label>
                        </div>
                      </template>
                      <label
                        v-for="v in vezesDoMenu(l)"
                        :key="v"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="vezesMarcada(l, v)"
                          :data-vezes="v"
                          @change="escolherVezes(l, v, $event)"
                        />
                        <span>{{ v }}x ao dia</span>
                        <span class="ml-auto text-muted-foreground">{{ detalheVezes(v) }}</span>
                      </label>
                    </div>
                    <template v-if="!ehSemanal(l.dia)">
                      <div class="my-1 border-t" />
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.fimDeSemana"
                          data-campo="fim-de-semana"
                          @change="alternarFimDeSemana(l)"
                        />
                        <span>Fazer aos finais de semana</span>
                      </label>
                    </template>
                    <p v-if="rodapeFrequencia(l)" class="mt-1 border-t px-1 pt-1 text-[11px] leading-snug text-muted-foreground" data-rodape-frequencia>{{ rodapeFrequencia(l) }}</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="truncate" :title="textoFrequencia(l.vezes, l.dia, '') || undefined">{{ textoFrequencia(l.vezes, l.dia) }}</div>
            </td>

            <!-- Cobrança: uma escolha; "Plataforma" ou pelo Threema. -->
            <td
              v-if="naTela('cobranca')"
              class="px-2 py-1 text-xs text-center w-[200px] min-w-[200px] max-w-[200px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'cobranca'), 'cursor-pointer': podeEditar }"
              data-coluna="cobranca"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'cobranca')"
                @update:open="alternarMenu(l.id, 'cobranca', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full truncate text-center"
                    :class="{ 'text-muted-foreground': l.nova && !l.cobrancaTipo }"
                    :title="textoCobranca(l.cobrancaTipo, l.cobrancaUsuario, '') || undefined"
                    data-celula="cobranca"
                  >{{ textoCobranca(l.cobrancaTipo, l.cobrancaUsuario, vazioDa(l)) }}</button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="cobranca"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-cobranca>Quem vai cobrar: um usuário pelo Threema ou a plataforma (o sistema faz sozinho, sem cobrar ninguém).</p>
                    <div class="border-t pt-1">
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'plataforma')"
                          data-cobranca="plataforma"
                          @change="escolherCobranca(l, 'plataforma', null, $event)"
                        />
                        <span>Plataforma</span>
                      </label>
                    </div>
                    <div class="my-1 border-t" />
                    <div class="flex h-6 items-center px-1 text-[11px] font-semibold text-muted-foreground">Pelo Threema</div>
                    <div class="max-h-60 overflow-y-auto">
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'equipe')"
                          data-cobranca="equipe"
                          @change="escolherCobranca(l, 'equipe', null, $event)"
                        />
                        <span>Equipes</span>
                      </label>
                      <label
                        v-for="u in opcoes?.usuarios ?? []"
                        :key="u.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'usuario', u)"
                          :data-cobranca-usuario="u.id"
                          @change="escolherCobranca(l, 'usuario', u, $event)"
                        />
                        <span class="truncate">{{ u.nome }}</span>
                      </label>
                    </div>
                    <p class="mt-1 border-t px-1 pt-1 text-[11px] leading-snug text-muted-foreground" data-rodape-cobranca>{{ rodapeCobranca }}</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="truncate" :title="textoCobranca(l.cobrancaTipo, l.cobrancaUsuario, '') || undefined">{{ textoCobranca(l.cobrancaTipo, l.cobrancaUsuario) }}</div>
            </td>

            <!-- ✓ / ✕ na nova; lixeira (só o administrador) nas gravadas. -->
            <td class="px-1 py-1 text-center w-16">
              <div v-if="l.nova" class="flex gap-0.5 justify-center">
                <button
                  class="p-1 text-emerald-600 hover:bg-emerald-50 rounded disabled:opacity-40"
                  :disabled="!novaCompleta || salvandoNova"
                  data-acao="salvar-tarefa"
                  @click="salvarNova"
                >
                  <Loader2 v-if="salvandoNova" class="h-3 w-3 animate-spin" />
                  <Check v-else class="h-3 w-3" />
                </button>
                <button class="p-1 text-destructive hover:bg-destructive/10 rounded" data-acao="desistir-tarefa" @click="fecharNova">
                  <X class="h-3 w-3" />
                </button>
              </div>
              <button
                v-else-if="podeEditar"
                class="p-1 text-destructive hover:bg-destructive/10 rounded"
                data-acao="excluir-tarefa"
                @click="excluir(l)"
              >
                <Trash2 class="h-3 w-3" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
