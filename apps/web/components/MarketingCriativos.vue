<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import {
  Check, X, Trash2, Upload, Loader2, Plus, Download, CloudUpload, Search,
  Film, Image as ImageIcon, File as FileIcon,
  Send, CalendarClock, ExternalLink, AlertTriangle,
  MessageSquare, NotebookPen, ChevronUp, ChevronDown,
} from 'lucide-vue-next'
import { apiErrMsg, MARCAS_ERROS } from '~/lib/apiError'
import { isoToday } from '~/lib/date'
import { PLATAFORMA_LABELS, type Plataforma } from '~/lib/redesSociais'

type CreativeFile = {
  id: string
  file_name: string
  file_mime: string | null
  file_size: number | null
  // QUANDO o vídeo chegou. A data da LINHA não serve: ela nasce na abertura da
  // entrega, e o vídeo pode chegar dias depois — ou de novo, depois de uma
  // recusa, e aí é esta data que diz qual arquivo é o novo.
  enviado_em?: string | null
}

type Creative = {
  id: string
  modelo: string
  marca: string | null
  // migration 0279: a coluna `marca` (texto) continua, mas quem diz QUAIS
  // contas de rede social o robô pode usar é o `marca_id`. Opcional aqui
  // porque a listagem antiga (sem o campo) tem que continuar abrindo.
  marca_id?: string | null
  sku: string | null
  equipe: string | null
  files: CreativeFile[]
  // O briefing virou entidade própria (migration 0299) e mora na aba
  // Roteiros. Aqui fica só o ponteiro — `roteiro_titulo` vem junto pra
  // célula ter o que mostrar sem uma segunda chamada. Opcionais porque uma
  // listagem de backend antigo tem que continuar abrindo a tela.
  roteiro_id?: string | null
  roteiro_titulo?: string | null
  // "historia" | "produto" (migration 0444). Produto entra também na grade do
  // Instagram; história só nos Reels. Opcional pelo mesmo motivo acima.
  tipo_conteudo?: 'historia' | 'produto'
  aprovado: boolean | null
  // Recado da recusa/aprovação — o mesmo texto que a agência lê no portal.
  // Fica na ENTREGA ("por que este vídeo voltou"), não no briefing.
  feedback?: string | null
  feedback_em?: string | null
  pushed_at: string | null
  pushed_dest: string | null
  created_at: string | null
  // Fila do robô (migration 0327, Eduardo 25/09/2026): NULL = ordem normal (o
  // aprovado mais recente sai primeiro); número = "furou a fila", o menor sai
  // antes. A listagem manda a posição EFETIVA (quem já saiu em todas as contas
  // volta a NULL). Opcional pelo mesmo motivo do `marca_id`.
  fila_posicao?: number | null
}

type Field = 'modelo' | 'marca' | 'sku' | 'equipe'

// A célula do Roteiro leva pra aba Roteiros — quem troca de aba é a página
// (`pages/marketing.vue`), dona do estado `aba`.
const emit = defineEmits<{ (e: 'abrir-roteiro', id: string): void }>()

const { api } = useApi()
const toasts = useToasts()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')
const canEdit = useCan('marketing_criativos', 'edit')

// Opções fixas — modelo e marca são escolhidos, não digitados.
const MODELO_OPTIONS = ['imagem', 'carrossel', 'video 15s', 'video 30s', 'video 60s']
// Dica mostrada ao passar o mouse por cima (atributo title do navegador).
const MODELO_HINTS: Record<string, string> = { carrossel: 'carrossel com 6 imagens' }

// Marcas de Cadastros › Marcas. Antes era a lista fixa
// `['uranyx', 'charlots']` aqui dentro; com o robô de postagem (Eduardo,
// 15/09/2026) a marca deixou de ser enfeite — é ela que decide as contas de
// rede social oferecidas no modal —, então vem do cadastro.
type Marca = { id: string; nome: string; slug: string; ativo: boolean }

// Se /api/marcas falhar (ou o usuário não tiver `marcas:view`), o select não
// pode ficar vazio e travar a edição das linhas que já existem.
const MARCA_FALLBACK = ['uranyx', 'charlots']

const marcas = ref<Marca[]>([])

// O valor gravado na coluna sempre foi o SLUG ('uranyx') — continua sendo,
// pra não reescrever o histórico das linhas antigas.
const marcaOptions = computed<{ value: string; label: string }[]>(() =>
  marcas.value.length
    ? marcas.value.map((m) => ({ value: m.slug, label: m.nome || m.slug }))
    : MARCA_FALLBACK.map((v) => ({ value: v, label: v })),
)
const marcaValues = computed(() => marcaOptions.value.map((o) => o.value))

async function loadMarcas() {
  try {
    marcas.value = await api<Marca[]>('/api/marcas?ativo=true')
  } catch {
    marcas.value = []
  }
}

// Equipes de marketing conhecidas (cadastradas nos usuários) — opções do
// seletor da coluna Equipe.
const equipeOptions = ref<string[]>([])
async function loadEquipes() {
  try {
    equipeOptions.value = await api<string[]>('/api/marketing/creatives/equipes')
  } catch {
    equipeOptions.value = []
  }
}

const rows = ref<Creative[]>([])
const loading = ref(false)
const uploadingId = ref<string | null>(null)
const approvingId = ref<string | null>(null)

const ERR_PT: Record<string, string> = {
  ja_enviado_pro_mega: 'Essa linha já foi pro MEGA — não dá mais pra mexer nos arquivos.',
  sem_arquivo: 'Falta anexar pelo menos um arquivo antes de aprovar.',
  sem_sku: 'Preencha o SKU antes de aprovar.',
  produto_nao_encontrado: 'Nenhum produto na tela Vendas tem esse SKU.',
  produto_sem_pasta: 'O produto desse SKU ainda não tem pasta no MEGA.',
  modelo_obrigatorio: 'O campo modelo é obrigatório.',
  arquivo_sumiu: 'O arquivo não foi encontrado no servidor — anexe de novo.',
  fora_da_sua_equipe: 'Essa linha é de outra equipe de marketing.',
  muitos_arquivos: 'Limite de 20 arquivos por linha.',
  nome_invalido: 'Nome de arquivo inválido.',
  forbidden: 'Você não tem permissão pra isso.',
  roteiro_nao_encontrado: 'Esse roteiro não existe mais.',
  titulo_obrigatorio: 'O roteiro precisa de um título.',
  roteiro_mudou_de_lugar: 'O roteiro agora é escrito na aba Roteiros.',
}

function errMsg(e: any): string {
  const code = e?.data?.detail?.code
  if (code && ERR_PT[code]) return ERR_PT[code]
  if (code === 'mega_error') {
    return `Erro no MEGA: ${e?.data?.detail?.message ?? 'falha no envio'}`
  }
  return e?.data?.detail?.message ?? e?.message ?? 'Erro inesperado'
}

async function load() {
  loading.value = true
  try {
    rows.value = await api<Creative[]>('/api/marketing/creatives')
  } catch (e: any) {
    toasts.error('Erro ao carregar criativos', errMsg(e))
  } finally {
    loading.value = false
  }
}
onMounted(() => { void load(); void loadEquipes(); void loadMarcas() })

// ---- filtro ---------------------------------------------------------------
const q = ref('')
// 'fila' não filtra a planilha: troca a tela pela fila do robô (mais abaixo).
type StatusFilter = 'todos' | 'pendente' | 'aprovado' | 'reprovado' | 'fila'
const statusFilter = ref<StatusFilter>('todos')
// Dia BRT em que o vídeo chegou (`diaDaLinha`), 'YYYY-MM-DD' (o que o
// <input type="date"> devolve). Só na tela: não vai pra URL nem pro servidor.
const dataDe = ref('')
const dataAte = ref('')

function limparDatas() {
  dataDe.value = ''
  dataAte.value = ''
}

// Equipe que enviou (Eduardo, 13/10/2026). null = todas; '' = sem equipe;
// senão a `equipeChave`. Só na tela, como as datas.
const equipeFiltro = ref<string | null>(null)

const filteredRows = computed(() => {
  const term = q.value.trim().toLowerCase()
  const eq = equipeFiltro.value
  return rows.value.filter((r) => {
    if (statusFilter.value === 'pendente' && r.aprovado !== null) return false
    if (statusFilter.value === 'aprovado' && r.aprovado !== true) return false
    if (statusFilter.value === 'reprovado' && r.aprovado !== false) return false
    if (!diaNoIntervalo(diaDaLinha(r), dataDe.value, dataAte.value)) return false
    if (eq !== null && equipeChave(r.equipe) !== eq) return false
    if (!term) return true
    const hay = [r.modelo, r.marca, r.sku, r.equipe, r.roteiro_titulo, ...r.files.map((f) => f.file_name)]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    return hay.includes(term)
  })
})

// Opções do seletor: as equipes que têm linha (todas as linhas, não só as do
// filtro — a opção não some quando o texto muda), em ordem alfabética e
// "sem equipe" no fim. A equipe escolhida fica na lista mesmo quando a última
// linha dela sai (apagada ou trocada de equipe): sem a opção, o seletor
// ficaria em branco.
const equipeOpcoes = computed(() => {
  const lista = resumoPorEquipe(rows.value, equipeOptions.value)
  const eq = equipeFiltro.value
  if (eq !== null && !lista.some((e) => e.chave === eq)) {
    const nome = eq ? (equipeOptions.value.find((n) => equipeChave(n) === eq) ?? eq) : 'sem equipe'
    lista.push({ chave: eq, nome, criativos: 0, videos: 0 })
  }
  return lista.sort((a, b) => {
    if (!a.chave !== !b.chave) return a.chave ? -1 : 1
    return a.nome.localeCompare(b.nome, 'pt-BR')
  })
})

// Contador do topo: vídeos enviados por equipe dentro de TODOS os filtros —
// texto, status, datas e a própria equipe. Com uma equipe escolhida fica só
// ela (com 0 se não sobrou nada no recorte); clicar nela volta pra "todas".
const resumoEquipes = computed<ResumoEquipe[]>(() => {
  const lista = resumoPorEquipe(filteredRows.value, equipeOptions.value)
  const eq = equipeFiltro.value
  if (eq !== null && !lista.length) {
    const nome = equipeOpcoes.value.find((e) => e.chave === eq)?.nome ?? eq
    lista.push({ chave: eq, nome, criativos: 0, videos: 0 })
  }
  return lista
})

function alternaEquipe(chave: string) {
  equipeFiltro.value = equipeFiltro.value === chave ? null : chave
}

// Por dia de chegada do vídeo, com um cabeçalho por dia (`agrupaPorDia`).
const gruposPorDia = computed(() => agrupaPorDia(filteredRows.value))
const videosFiltrados = computed(() =>
  filteredRows.value.reduce((n, r) => n + r.files.filter(ehVideo).length, 0),
)

// ---- edição estilo planilha (clica na célula → edita; Enter/blur salva,
// ---- Esc cancela; flash verde ao salvar — mesmo padrão da Tabela de Preços)
const editing = ref<{ id: string; field: Field } | null>(null)
const editValue = ref('')
const flashed = ref<{ id: string; field: Field } | null>(null)

function isEditing(id: string, field: Field) {
  return editing.value?.id === id && editing.value?.field === field
}
function isFlashed(id: string, field: Field) {
  return flashed.value?.id === id && flashed.value?.field === field
}

function setEditInputRef(el: any) {
  if (el && typeof el.focus === 'function') {
    el.focus()
    if (el.tagName === 'INPUT' && typeof el.select === 'function') el.select()
  }
}

function startEdit(r: Creative, field: Field) {
  if (!canEdit.value) return
  editing.value = { id: r.id, field }
  editValue.value = (r[field] ?? '') as string
  void nextTick()
}

function cancelEdit() {
  editing.value = null
}

async function commitEdit() {
  const cur = editing.value
  if (!cur) return
  const r = rows.value.find((x) => x.id === cur.id)
  editing.value = null
  if (!r) return
  const before = (r[cur.field] ?? '') as string
  if (editValue.value === before) return
  try {
    const updated = await api<Creative>(`/api/marketing/creatives/${r.id}`, {
      method: 'PATCH',
      body: { [cur.field]: editValue.value },
    })
    Object.assign(r, updated)
    flashed.value = { id: r.id, field: cur.field }
    setTimeout(() => {
      if (flashed.value?.id === r.id && flashed.value?.field === cur.field) {
        flashed.value = null
      }
    }, 1200)
  } catch (e: any) {
    toasts.error('Erro ao salvar', errMsg(e))
  }
}

// Troca história ⇄ produto direto na célula. Vídeo ligado a uma ideia segue o
// tipo dela; trocar aqui é a exceção pra um vídeo só (o autoral, por exemplo).
const trocandoTipo = ref<string | null>(null)
async function trocarTipo(r: Creative) {
  const novo = r.tipo_conteudo === 'produto' ? 'historia' : 'produto'
  trocandoTipo.value = r.id
  try {
    const updated = await api<Creative>(`/api/marketing/creatives/${r.id}`, {
      method: 'PATCH',
      body: { tipo_conteudo: novo },
    })
    Object.assign(r, updated)
  } catch (e: any) {
    toasts.error('Erro ao salvar', errMsg(e))
  } finally {
    trocandoTipo.value = null
  }
}

// ---- adicionar linha ------------------------------------------------------
const newRow = reactive({ modelo: '', marca: '', sku: '', equipe: '' })
const adding = ref(false)

async function addRow() {
  if (!newRow.modelo.trim()) {
    toasts.warning('Escolha o modelo (imagem, video 15s, video 30s ou video 60s)')
    return
  }
  adding.value = true
  try {
    const created = await api<Creative>('/api/marketing/creatives', {
      method: 'POST',
      body: { modelo: newRow.modelo, marca: newRow.marca || null, sku: newRow.sku || null, equipe: newRow.equipe || null },
    })
    rows.value = [...rows.value, created]
    newRow.modelo = ''
    newRow.marca = ''
    newRow.sku = ''
    newRow.equipe = ''
  } catch (e: any) {
    toasts.error('Erro ao adicionar', errMsg(e))
  } finally {
    adding.value = false
  }
}

// ---- arquivos (vários por linha) ------------------------------------------
const fileInput = ref<HTMLInputElement | null>(null)
const fileTarget = ref<Creative | null>(null)

function pickFile(r: Creative) {
  if (r.pushed_at) {
    toasts.warning(ERR_PT.ja_enviado_pro_mega)
    return
  }
  // Arquivo novo zera `aprovado` (routers/marketing_creatives.py) e o robô só
  // publica criativo aprovado — quem já tem post na agenda precisa saber
  // disso ANTES de subir, senão a postagem fica esperando aprovação calada.
  if (temPostagemEmVoo(r) && !window.confirm(
    'Essa linha tem postagem agendada. Subir arquivo novo volta a linha pra pendente '
    + 'de aprovação, e o robô não publica sem aprovação. Continuar?',
  )) return
  fileTarget.value = r
  fileInput.value?.click()
}

async function onFilePicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  const target = fileTarget.value
  input.value = ''
  if (!files.length || !target) return
  uploadingId.value = target.id
  const tinhaAgendada = temPostagemEmVoo(target)
  try {
    const fd = new FormData()
    for (const f of files) fd.append('files', f)
    const updated = await api<Creative>(
      `/api/marketing/creatives/${target.id}/arquivo`,
      { method: 'POST', body: fd },
    )
    Object.assign(target, updated)
    toasts.success(
      files.length === 1 ? 'Arquivo anexado' : `${files.length} arquivos anexados`,
      files.map((f) => f.name).join(', '),
    )
    if (tinhaAgendada) {
      toasts.warning(
        'Aprovação zerada — a postagem agendada não sai assim',
        'Aprove a linha de novo pro robô publicar, ou cancele o agendamento na coluna Publicação.',
      )
      await loadPostagens()
    }
  } catch (e: any) {
    toasts.error('Erro no upload', errMsg(e))
  } finally {
    uploadingId.value = null
  }
}

async function removeFile(r: Creative, f: CreativeFile) {
  // Apagar o arquivo de uma postagem em voo deixa o robô sem o que publicar
  // (o backend responde `arquivo_sumiu`) — avisa antes de deixar apagar.
  const presas = postagensDe(r).filter((p) => p.file_id === f.id && STATUS_EM_VOO.includes(p.status))
  if (presas.length && !window.confirm(
    `Esse arquivo tem ${presas.length} postagem(ns) esperando pra sair. `
    + 'Apagar agora faz o robô falhar por arquivo sumido. Apagar mesmo assim?',
  )) return
  if (!window.confirm(`Apagar o arquivo "${f.file_name}"?`)) return
  try {
    const updated = await api<Creative>(
      `/api/marketing/creatives/${r.id}/arquivo/${f.id}`,
      { method: 'DELETE' },
    )
    Object.assign(r, updated)
    toasts.info('Arquivo apagado', f.file_name)
  } catch (e: any) {
    toasts.error('Erro ao apagar arquivo', errMsg(e))
  }
}

function fmtDataCurta(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  const hoje = new Date()
  const mesmoDia = d.toDateString() === hoje.toDateString()
  // Hoje vira hora: numa fila que se olha várias vezes ao dia, "14:32" diz
  // mais que a data de hoje repetida em toda linha.
  return mesmoDia
    ? d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })
}

function fmtSize(n: number | null): string {
  if (!n) return ''
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

// ---- preview (imagem/vídeo no modal, com botão de baixar) ------------------
const preview = ref<{ row: Creative; file: CreativeFile } | null>(null)

function fileUrl(r: Creative, f: CreativeFile, download = false) {
  return `/api/marketing/creatives/${r.id}/arquivo/${f.id}${download ? '?download=1' : ''}`
}

const previewIsImage = computed(() => preview.value?.file.file_mime?.startsWith('image/') ?? false)
const previewIsVideo = computed(() => preview.value?.file.file_mime?.startsWith('video/') ?? false)

function openPreview(r: Creative, f: CreativeFile) {
  preview.value = { row: r, file: f }
}
function closePreview() {
  preview.value = null
}

function onKeydown(e: KeyboardEvent) {
  // Preview primeiro: ele abre POR CIMA do modal de publicação (o operador
  // confere o vídeo antes de agendar), então Esc fecha o de cima.
  if (e.key !== 'Escape') return
  if (preview.value) closePreview()
  else if (recusa.value) closeRecusa()
  else if (pub.value) closePublicar()
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))

// ---- roteiro da linha -----------------------------------------------------
//
// O briefing saiu daqui (migration 0299) e virou a aba Roteiros. O que ficou
// nesta tela é o ponteiro — MAIS o atalho de criar: o pedido era desacoplar o
// armazenamento, não tirar a porta de entrada. Sem este botão, escrever
// roteiro pra um item passaria de um clique para "troca de aba, cria, redigita
// marca e SKU, volta, vincula".

const criandoRoteiro = ref<string | null>(null)

async function criarRoteiroDaLinha(r: Creative) {
  criandoRoteiro.value = r.id
  try {
    // Nasce já com o que a linha sabe: título, marca e SKU. O backend
    // resolve marca_id/product_id a partir desses textos, igual ao criativo.
    const rot = await api<{ id: string }>('/api/marketing/roteiros', {
      method: 'POST',
      body: { titulo: r.modelo, marca: r.marca, sku: r.sku },
    })
    Object.assign(r, await api<Creative>(`/api/marketing/creatives/${r.id}`, {
      method: 'PATCH',
      body: { roteiro_id: rot.id },
    }))
    emit('abrir-roteiro', rot.id)
  } catch (e: any) {
    toasts.error('Erro ao criar o roteiro', errMsg(e))
  } finally {
    criandoRoteiro.value = null
  }
}

// ---- recusa com recado ----------------------------------------------------
//
// O X sozinho deixava a agência no escuro: ela vê "recusado" no portal e
// regrava adivinhando. Aqui o motivo entra junto da decisão, num POST só —
// não dá pra reprovar e "escrever depois" e esquecer.

const recusa = ref<Creative | null>(null)
const recusaTexto = ref('')

function openRecusa(r: Creative) {
  recusa.value = r
  recusaTexto.value = r.feedback ?? ''
}
function closeRecusa() {
  recusa.value = null
}
async function confirmarRecusa() {
  const r = recusa.value
  if (!r) return
  closeRecusa()
  await aprovar(r, false, recusaTexto.value)
}

// ---- aprovação (admin) ----------------------------------------------------
async function aprovar(r: Creative, ok: boolean, feedback?: string) {
  approvingId.value = r.id
  const t = ok && !r.pushed_at
    ? toasts.push({ kind: 'info', title: 'Aprovando…', lines: 'Enviando os arquivos pra pasta do produto no MEGA.' }, 0)
    : null
  try {
    const updated = await api<Creative & { enviados?: number; fotos_count?: number | null }>(
      `/api/marketing/creatives/${r.id}/aprovar`,
      // `feedback` ausente mantém o recado anterior no backend; string vazia
      // apaga. Por isso só entra no corpo quando o operador abriu a caixa.
      { method: 'POST', body: feedback === undefined ? { aprovado: ok } : { aprovado: ok, feedback } },
    )
    Object.assign(r, updated)
    if (ok && updated.pushed_dest) {
      const n = updated.enviados ?? r.files.length
      toasts.success(
        n === 1 ? 'Aprovado — arquivo no MEGA' : `Aprovado — ${n} arquivos no MEGA`,
        `Pasta: ${updated.pushed_dest}`,
      )
    } else if (!ok) {
      toasts.info(
        'Marcado como não aprovado',
        updated.feedback ? 'O recado já aparece no portal do time de criação.' : undefined,
      )
    }
  } catch (e: any) {
    toasts.error('Erro na aprovação', errMsg(e))
  } finally {
    if (t !== null) toasts.dismiss(t)
    approvingId.value = null
  }
}

// ---- excluir --------------------------------------------------------------
async function remove(r: Creative) {
  if (!window.confirm(`Excluir a linha "${r.modelo}"?`)) return
  try {
    await api(`/api/marketing/creatives/${r.id}`, { method: 'DELETE' })
    rows.value = rows.value.filter((x) => x.id !== r.id)
  } catch (e: any) {
    toasts.error('Erro ao excluir', errMsg(e))
  }
}

// ---- robô de postagem (Marketing › Criativos × Cadastros › Redes Sociais) --
//
// Spec de 15/09/2026: o criativo APROVADO vira post nas contas da marca. Quem
// publica é o SERVIDOR (Graph API da Meta, worker + modo seco) — esta tela só
// agenda e acompanha. Por isso a coluna Publicação mostra uma pill por conta
// e o botão abre um modal em vez de disparar qualquer coisa direto.

// Espelha PostagemOut de app/routers/marketing_postagens.py.
type Postagem = {
  id: string
  creative_id: string
  file_id: string | null
  rede_social_id: string | null
  plataforma: string
  conta: string | null
  status: string
  agendado_para: string | null
  publicado_em: string | null
  post_url: string | null
  result: string | null
  // O vídeo chegou a subir pra Meta — existe algo lá pra conferir antes de
  // tentar de novo. É booleano de propósito: o id do container é da Meta.
  tem_container?: boolean
  created_at: string | null
  // Só da tela: quantas tentativas nesta conta falharam ANTES deste sucesso.
  // Não vem da API — é montado por escondeFalhasSuperadas pro tooltip.
  falhas_antes?: number
}

// Uma conta da marca no modal. `pode_postar=false` vem com `motivo` — o
// backend manda o CÓDIGO (conta_sem_token…), traduzido aqui embaixo.
type ContaPostagem = {
  id: string
  plataforma: string
  conta: string | null
  pode_postar: boolean
  motivo: string | null
}

// ---------- helpers puros (sem estado — travados em tests/marketing-criativos-sfc.cjs)

// Limite de legenda do Instagram (2200). O Facebook aceita mais, mas o menor
// dos dois é o que vale pra um texto que vai pros dois.
const LEGENDA_MAX = 2200
// Shopee Vídeo (08/10/2026): até 150, contado como lá (unidades UTF-16 — o
// `String.length` do JS já conta assim, emoji = 2). A legenda da biblioteca
// sai cortada sozinha pra Shopee; a escrita à mão vai IGUAL pra todas as
// contas marcadas, então com a Shopee junto ela tem de caber em 150.
const LEGENDA_MAX_SHOPEE = 150

// O teto que vale pro textarea com estas contas marcadas.
function legendaMaxPara(plataformas: string[], origem: string): number {
  return origem === 'manual' && plataformas.includes('shopee') ? LEGENDA_MAX_SHOPEE : LEGENDA_MAX
}

// De onde saiu o texto que está no textarea (cascata do backend:
// postagem → criativo → produto → marca → nada). Traduzido aqui porque o
// endpoint manda o código; origem que a tela não conhecer passa crua, igual
// ao statusLabel — backend novo não pode virar rótulo mentiroso.
const LEGENDA_ORIGEM_LABEL: Record<string, string> = {
  manual: 'escrita agora',
  criativo: 'legenda deste vídeo',
  produto: 'legenda do produto',
  marca: 'padrão da marca',
  nenhuma: 'sem legenda',
}

// Resposta de GET /api/marketing/legendas/resolvida, já limpa.
type LegendaResolvida = { texto: string; origem: string; total: number; indice: number }

// O backend pode mandar lixo (ou nada) sem derrubar o modal. Duas decisões
// moram aqui: o texto é cortado no limite do Instagram — não adianta mostrar o
// que não caberia no post — e texto VAZIO é sempre `nenhuma`, venha a origem
// que vier, porque é o texto que vai (ou não vai) pro Instagram e é ele que o
// aviso âmbar descreve.
function normalizaLegenda(resp: any): LegendaResolvida {
  const texto = typeof resp?.texto === 'string' ? resp.texto.slice(0, LEGENDA_MAX) : ''
  const total = Number.isFinite(resp?.total_variacoes) ? Math.trunc(resp.total_variacoes) : 0
  const bruto = Number.isFinite(resp?.indice) ? Math.trunc(resp.indice) : 0
  // `indice` é 1-based (variação 2 de 4); fora da faixa vira 0 = não mostra.
  const indice = bruto >= 1 && bruto <= total ? bruto : 0
  const origem = texto.trim() ? String(resp?.origem ?? '').trim() : 'nenhuma'
  return { texto, origem, total: total > 0 ? total : 0, indice }
}

// Rótulo discreto acima do textarea: "padrão da marca · variação 2 de 4 ·
// 412/2200". É o único contador da caixa — o operador precisa saber de onde
// veio aquele texto ANTES de decidir editar.
function legendaRotulo(o: { origem: string; total: number; indice: number; tamanho: number; max?: number }): string {
  const partes: string[] = []
  const org = (o.origem || '').trim()
  if (org) partes.push(LEGENDA_ORIGEM_LABEL[org] || org)
  // "variação 1 de 1" é ruído: o rodízio só interessa quando há mais de um
  // texto disputando a vez naquela conta.
  if (o.total > 1 && o.indice >= 1) partes.push(`variação ${o.indice} de ${o.total}`)
  partes.push(`${o.tamanho}/${o.max ?? LEGENDA_MAX}`)
  return partes.join(' · ')
}

// Espelha STATUS_EM_VOO de app/models/marketing_postagem.py: enquanto está
// num desses, a postagem ainda vai acontecer.
const STATUS_EM_VOO = ['agendado', 'pendente', 'containering', 'publicando']

// Cancelar só faz sentido antes de a Meta receber qualquer coisa:
// `containering`/`publicando` já estão lá e publicar não tem desfazer.
const STATUS_CANCELAVEIS = ['agendado', 'pendente', 'revisar']

const STATUS_LABEL: Record<string, string> = {
  agendado: 'agendado',
  pendente: 'na fila',
  containering: 'processando',
  publicando: 'publicando',
  publicado: 'publicado',
  falhou: 'falhou',
  cancelado: 'cancelado',
  revisar: 'revisar',
}

const STATUS_PILL: Record<string, string> = {
  agendado: 'pill-warning',
  pendente: 'pill-warning',
  containering: 'pill-warning',
  publicando: 'pill-warning',
  publicado: 'pill-success',
  falhou: 'pill-danger',
  cancelado: 'pill-muted',
  // `revisar` = o horário passou faz tempo e ninguém publicou (worker parado).
  // Não sai sozinho desse estado, então pede atenção como uma falha.
  revisar: 'pill-danger',
}

function statusLabel(st: string): string {
  return STATUS_LABEL[st] || st
}
function statusPill(st: string): string {
  return STATUS_PILL[st] || 'pill-muted'
}
function emVoo(st: string): boolean {
  return STATUS_EM_VOO.includes(st)
}
function podeCancelar(p: Postagem): boolean {
  return STATUS_CANCELAVEIS.includes(p.status)
}

// BRT é UTC-3 FIXO (o Brasil não tem horário de verão desde 2019), então dá
// pra deslocar o instante e ler os campos UTC — sem depender do fuso da
// máquina de quem abriu a tela. É o mesmo motivo de ~/lib/date existir.
const BRT_OFFSET_MIN = -180
const BRT_OFFSET = '-03:00'

function brtPartes(iso: string | null | undefined): { data: string; hora: string } | null {
  if (!iso) return null
  const t = new Date(iso)
  if (Number.isNaN(t.getTime())) return null
  const s = new Date(t.getTime() + BRT_OFFSET_MIN * 60_000).toISOString()
  return { data: s.slice(0, 10), hora: s.slice(11, 16) }
}

// Pill: "14:30" quando é hoje, "16/09 14:30" quando não é — mesma ideia do
// fmtDate/daysUntil de pages/faturas.vue (data curta, que cabe na célula).
// `hojeBrt` sai de isoToday() (~/lib/date), nunca de toISOString() cru.
function fmtBrtCurto(iso: string | null | undefined, hojeBrt: string = isoToday()): string {
  const p = brtPartes(iso)
  if (!p) return ''
  if (p.data === hojeBrt) return p.hora
  return `${p.data.slice(8, 10)}/${p.data.slice(5, 7)} ${p.hora}`
}

// Completa, pro title: "16/09/2026 14:30".
function fmtBrtLongo(iso: string | null | undefined): string {
  const p = brtPartes(iso)
  if (!p) return ''
  return `${p.data.slice(8, 10)}/${p.data.slice(5, 7)}/${p.data.slice(0, 4)} ${p.hora}`
}

// Valor inicial do <input type="datetime-local">: próxima hora cheia, sempre
// pelo menos 1h à frente. O agendamento nativo do Facebook exige 10 min de
// antecedência — "daqui a dois minutos" seria recusado pela Meta.
function proximaHoraBrt(agora: Date = new Date()): string {
  const h = 3_600_000
  const cheia = Math.ceil((agora.getTime() + h) / h) * h
  return new Date(cheia + BRT_OFFSET_MIN * 60_000).toISOString().slice(0, 16)
}

// 'YYYY-MM-DDTHH:mm' (o que o datetime-local devolve, no relógio de quem
// digitou) → ISO com offset EXPLÍCITO. Sem offset o backend teria que
// adivinhar o fuso; com o offset da MÁQUINA, um notebook viajando agendaria
// na hora errada. O operador sempre pensa em BRT, então é BRT que vai.
function brtParaIso(local: string | null | undefined): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2})?$/.exec((local || '').trim())
  if (!m) return null
  const [, ano, mes, dia, hora, min] = m
  if (+mes < 1 || +mes > 12 || +dia < 1 || +dia > 31 || +hora > 23 || +min > 59) return null
  return `${ano}-${mes}-${dia}T${hora}:${min}:00${BRT_OFFSET}`
}

// O backend grava a conta sem "@" (schemas/marcas._handle); aqui a gente põe
// de volta pro operador reconhecer o perfil.
function contaLabel(x: { conta: string | null }): string {
  const c = (x.conta || '').trim().replace(/^@+/, '')
  return c ? `@${c}` : '(conta removida)'
}

function plataformaLabel(p: string): string {
  return PLATAFORMA_LABELS[p as Plataforma] || p
}

// Motivo de uma conta não poder receber post. O backend manda código; se um
// dia mandar frase pronta, ela passa direto em vez de virar "indisponível".
const CONTA_MOTIVO_PT: Record<string, string> = {
  conta_sem_token: 'conta não conectada — conecte em Cadastros › Marketing › Marcas x redes sociais',
  sem_token: 'conta não conectada — conecte em Cadastros › Marketing › Marcas x redes sociais',
  token_expirado: 'acesso expirado — reconecte a conta',
  token_revogado: 'acesso revogado — reconecte a conta',
  conta_inativa: 'conta inativa no cadastro',
  inativa: 'conta inativa no cadastro',
  plataforma_nao_suportada: 'o robô ainda não publica nessa rede',
  sem_conta: 'linha sem @ cadastrado',
  limite_diario: 'limite de posts do dia já batido',
  intervalo_curto: 'postou faz pouco — espere o intervalo',
  // Shopee Vídeo (08/10/2026)
  conta_sem_loja: 'falta escolher a conta Shopee em Cadastros › Marketing › Marcas x redes sociais',
  conta_sem_autorizacao_shopee: 'conta ainda não autorizou o app de vídeo — autorize em Cadastros › Marketing › Marcas x redes sociais',
  conta_shopee_reautorizar: 'autorização da Shopee vencida — autorize de novo',
  conta_shopee_bloqueada: 'Shopee parada: ela recusou (Termos, toggle…) — resolva e libere em Cadastros › Marketing › Marcas x redes sociais',
  sem_anuncio_na_loja: 'A conta não tem anúncio desse aparelho (avulso ou kit com acessório)',
  anuncio_so_em_kit: 'nesta conta o aparelho só está em kit com outro aparelho/produto',
  anuncio_sem_estoque: 'anúncio desta conta sem estoque',
  sku_ambiguo: 'SKU do vídeo cai em mais de um anúncio',
  criativo_sem_sku: 'vídeo sem SKU — não dá pra achar o anúncio',
  video_fora_da_duracao: 'na Shopee o vídeo tem de ter de 3 a 60 s',
  video_resolucao_baixa: 'na Shopee o vídeo tem de ter 720p ou mais',
  video_formato_nao_aceito: 'formato/codec que a Shopee não aceita e não dá pra converter (ex.: imagem, HDR)',
  video_ilegivel: 'não deu pra ler o vídeo (duração/formato)',
  video_grande_demais: 'vídeo acima de 1 GB',
  video_ja_na_shopee_em_outra_loja: 'já foi postado (ou está na fila) na Shopee — em alguma conta, esta inclusive',
}

function motivoConta(motivo: string | null | undefined): string {
  const m = (motivo || '').trim()
  if (!m) return 'indisponível'
  return CONTA_MOTIVO_PT[m] || m
}

// Por que o botão "publicar" está desabilitado (null = pode publicar). A
// trava de verdade é do backend; aqui é só pra não deixar o operador clicar
// num caminho que já se sabe que vai dar 422.
function motivoPublicar(r: Creative, podeEditar: boolean): string | null {
  if (!podeEditar) return 'Você não tem permissão de edição em Criativos.'
  if (!r.files.length) return 'Anexe o arquivo (vídeo ou imagem) antes de publicar.'
  if (r.aprovado !== true) return 'Só criativo aprovado vai pro ar — aprove a linha primeiro.'
  return null
}

// Data que importa em cada estado: publicado mostra quando saiu; o resto,
// quando vai (ou ia) sair.
function postagemQuando(p: Postagem, hojeBrt: string = isoToday()): string {
  const iso = p.status === 'publicado'
    ? (p.publicado_em || p.agendado_para)
    : (p.agendado_para || p.publicado_em || p.created_at)
  return fmtBrtCurto(iso, hojeBrt)
}

// Tooltip da pill: conta, estado, horário completo e — quando falhou — o erro
// que o worker gravou em `result`.
function postagemTitle(p: Postagem): string {
  const partes: string[] = [`${plataformaLabel(p.plataforma)} ${contaLabel(p)}`, statusLabel(p.status)]
  if (p.status === 'publicado' && p.publicado_em) {
    partes.push(`publicado em ${fmtBrtLongo(p.publicado_em)}`)
  } else if (p.agendado_para) {
    partes.push(`${emVoo(p.status) ? 'agendado para' : 'era para'} ${fmtBrtLongo(p.agendado_para)} (BRT)`)
  } else if (emVoo(p.status)) {
    partes.push('sai no próximo ciclo do robô')
  }
  if (p.status === 'revisar') {
    // Duas histórias bem diferentes moram no mesmo estado, e confundi-las
    // custa um Reel repetido no perfil da marca.
    partes.push(p.tem_container
      ? 'o vídeo subiu e a Meta não confirmou — CONFIRA A CONTA antes de tentar de novo'
      : 'o horário passou faz tempo e não publicou — decida se ainda vale')
  }
  if (p.result && p.status !== 'publicado') partes.push(p.result)
  // As tentativas que falharam antes deste sucesso saem da linha (senão viram
  // tarja vermelha permanente ao lado do post que deu certo), mas não podem
  // sumir de vez: quem for entender por que o post demorou precisa saber.
  if (p.falhas_antes) {
    partes.push(p.falhas_antes === 1
      ? '1 tentativa falhou antes desta'
      : `${p.falhas_antes} tentativas falharam antes desta`)
  }
  if (p.post_url) partes.push(p.post_url)
  return partes.join(' · ')
}

// Em voo primeiro (é o que ainda dá pra cancelar), depois o que já foi ao ar,
// e o histórico no fim; dentro do grupo, mais recente primeiro.
function ordemStatus(st: string): number {
  if (emVoo(st)) return 0
  if (st === 'publicado') return 1
  return 2
}

// Conta+plataforma: duas tentativas na MESMA conta são a mesma história.
function chaveConta(p: Postagem): string {
  return `${p.plataforma}|${(p.conta || '').trim().toLowerCase()}`
}

// Esconde da linha as falhas que a conta já superou.
//
// Pedido do Eduardo (23/09/2026): cada tentativa virava uma pill vermelha
// permanente, então um criativo que falhou duas vezes e publicou na terceira
// ficava com duas tarjas de erro pra sempre ao lado do sucesso. O que importa
// na linha é que o vídeo está no ar.
//
// Some da TELA, não do banco: o histórico continua inteiro, e o tooltip do
// post que deu certo diz quantas tentativas vieram antes. E some só o que veio
// ANTES do sucesso — falha posterior é notícia nova e continua aparecendo.
function escondeFalhasSuperadas(list: Postagem[]): Postagem[] {
  const publicou = new Map<string, string>()
  for (const p of list) {
    if (p.status !== 'publicado') continue
    const k = chaveConta(p)
    const quando = p.publicado_em || p.created_at || ''
    if (quando > (publicou.get(k) ?? '')) publicou.set(k, quando)
  }
  if (!publicou.size) return list

  const ocultas = new Map<string, number>()
  const visiveis = list.filter((p) => {
    if (p.status !== 'falhou') return true
    const k = chaveConta(p)
    const sucesso = publicou.get(k)
    if (!sucesso || (p.created_at || '') > sucesso) return true
    ocultas.set(k, (ocultas.get(k) ?? 0) + 1)
    return false
  })
  if (!ocultas.size) return list
  // Cópia: não mexo no objeto que veio da API — a mesma lista alimenta outras
  // contas da tela.
  return visiveis.map((p) =>
    p.status === 'publicado' && ocultas.get(chaveConta(p))
      ? { ...p, falhas_antes: ocultas.get(chaveConta(p)) }
      : p,
  )
}

function ordenaPostagens(list: Postagem[]): Postagem[] {
  return [...list].sort((a, b) => {
    const g = ordemStatus(a.status) - ordemStatus(b.status)
    if (g !== 0) return g
    const ka = a.publicado_em || a.agendado_para || a.created_at || ''
    const kb = b.publicado_em || b.agendado_para || b.created_at || ''
    return kb.localeCompare(ka)
  })
}

// Corpo do POST /api/marketing/postagens.
function montaBody(o: {
  creativeId: string
  fileId: string
  redeSocialIds: string[]
  legenda: string
  legendaOrigem: string
  quando: 'agora' | 'agendar'
  dataHora: string
  shareToFeed: boolean
  temInstagram: boolean
}): Record<string, any> {
  // A legenda SÓ viaja quando o operador reescreveu o texto. O que a tela
  // mostra é a legenda resolvida para UMA conta — mandá-la de volta faria o
  // @ daquela conta ir pras outras (`{{ instagram }}`) e congelaria o rodízio
  // em uma variação só. Vindo vazia, o backend resolve por conta, dentro do
  // laço do `agendar()`.
  const legenda = o.legendaOrigem === 'manual' ? (o.legenda || '').trim() : ''
  // share_to_feed só existe no Instagram (o Reel aparecer também no feed);
  // mandar pro Facebook seria opção morta viajando no payload.
  const opcoes: Record<string, any> = o.temInstagram ? { share_to_feed: o.shareToFeed } : {}
  return {
    creative_id: o.creativeId,
    file_id: o.fileId,
    rede_social_ids: [...o.redeSocialIds],
    legenda: legenda || null,
    // null = "publica no próximo tick" (app/models/marketing_postagem.py).
    agendado_para: o.quando === 'agendar' ? brtParaIso(o.dataHora) : null,
    opcoes,
  }
}

// GET /contas pode vir como lista pura ou como envelope {commit, contas}.
// O modo seco (settings.marketing_postagem_commit) é informação do SERVIDOR:
// `commit: null` = não veio, e aí a tela avisa baixinho em vez de prometer
// que o post vai ao ar.
function normalizaContas(resp: any): { contas: ContaPostagem[]; commit: boolean | null } {
  const lista: any[] = Array.isArray(resp) ? resp : Array.isArray(resp?.contas) ? resp.contas : []
  const commit = typeof resp?.commit === 'boolean'
    ? resp.commit
    : typeof resp?.modo_seco === 'boolean'
      ? !resp.modo_seco
      : null
  const contas = lista
    .map((c: any): ContaPostagem => ({
      id: String(c?.id ?? c?.rede_social_id ?? ''),
      plataforma: String(c?.plataforma ?? ''),
      conta: c?.conta ?? null,
      pode_postar: c?.pode_postar === true,
      motivo: c?.motivo ?? null,
    }))
    .filter((c) => !!c.id)
  return { contas, commit }
}

// Códigos novos do robô de postagem, traduzidos AQUI (lib/apiError.ts é de
// outro dono — ver notes do PR pra subir esses códigos pro MARCAS_ERROS).
const POSTAGEM_ERROS: Record<string, string> = {
  criativo_nao_aprovado: 'Esse criativo não está aprovado — aprove a linha antes de publicar.',
  postagem_em_voo: 'Já existe uma postagem desse arquivo nessa conta esperando pra sair.',
  video_ja_usado_em_outra_marca: 'Esse mesmo vídeo já foi usado por outra marca — escolha outro arquivo.',
  conta_sem_token: 'A conta não está conectada — conecte em Cadastros › Marketing › Marcas x redes sociais.',
  conta_inativa: 'Essa conta está marcada como inativa no cadastro.',
  plataforma_nao_suportada: 'O robô ainda não publica nessa rede.',
  limite_diario: 'Essa conta já bateu o limite de postagens do dia.',
  intervalo_curto: 'Muito perto da postagem anterior dessa conta — espace mais.',
  arquivo_sumiu: 'O arquivo não foi encontrado no servidor — anexe de novo.',
  conta_sem_postagem_auto: 'Essa conta está com a publicação automática desligada — ligue em Cadastros › Marketing › Marcas x redes sociais ou publique agora.',
  postagem_em_revisao: 'A tentativa anterior desse vídeo nessa conta ficou sem resposta da Meta — confira a conta e resolva aquela linha antes de agendar outra.',
  postagem_precisa_conferir_na_meta: 'Essa postagem chegou a subir o vídeo pra Meta — confira se o post saiu na conta antes de tentar de novo.',
  criativo_sem_marca: 'Escolha a marca do criativo antes de publicar.',
  conta_de_outra_marca: 'Essa conta é de outra marca — só dá pra publicar nas contas da marca do criativo.',
  agendamento_longe_demais: 'Data muito à frente — confira o ano/mês escolhido.',
  agendamento_no_passado: 'Essa data já passou — escolha um horário à frente.',
  // Shopee Vídeo (08/10/2026)
  legenda_longa_shopee: 'Na Shopee a legenda vai até 150 caracteres — encurte o texto (ele vai igual pra todas as contas marcadas).',
  conta_sem_loja: 'Falta escolher a conta Shopee em Cadastros › Marketing › Marcas x redes sociais.',
  conta_sem_autorizacao_shopee: 'A conta ainda não autorizou o app de vídeo da Shopee — autorize em Cadastros › Marketing › Marcas x redes sociais.',
  conta_shopee_reautorizar: 'A autorização da Shopee venceu — autorize de novo em Cadastros › Marketing › Marcas x redes sociais.',
  conta_shopee_bloqueada:
    'A conta da Shopee está parada: a Shopee recusou por algo que só gente resolve (Termos do Shopee Vídeo, liberação da API…). Resolva e libere a conta em Cadastros › Marketing › Marcas x redes sociais.',
  sem_anuncio_na_loja: 'A conta não tem anúncio desse aparelho (avulso ou kit com acessório) — o vídeo não sai nela.',
  anuncio_so_em_kit: 'Nessa conta o aparelho só está em kit com outro aparelho/produto — o vídeo de um aparelho não vai nesse kit.',
  anuncio_sem_estoque: 'O anúncio desse aparelho na conta está sem estoque.',
  sku_ambiguo: 'O SKU do vídeo cai em mais de um anúncio — deixe só o SKU do aparelho que aparece no vídeo.',
  criativo_sem_sku: 'O vídeo não tem SKU — preencha o SKU da linha pra achar o anúncio.',
  video_fora_da_duracao: 'Na Shopee o vídeo tem de ter de 3 a 60 segundos.',
  video_resolucao_baixa: 'Na Shopee o vídeo tem de ter 720p ou mais.',
  video_formato_nao_aceito: 'O vídeo está num formato/codec que a Shopee não aceita e não dá pra converter (ex.: imagem, HDR).',
  video_ilegivel: 'Não deu pra ler a duração/formato do vídeo.',
  video_grande_demais: 'O vídeo passa de 1 GB.',
  video_ja_na_shopee_em_outra_loja: 'Esse vídeo já foi postado (ou está na fila) na Shopee — em alguma conta, esta inclusive. O mesmo vídeo nunca sai duas vezes lá.',
}
const POSTAGEM_ERR_MAP: Record<string, string> = { ...MARCAS_ERROS, ...POSTAGEM_ERROS }

// ---- filtro por dia (Eduardo, 25/09/2026)
//
// "Quantos vídeos apareceram por dia" é conta que o Eduardo faz olhando esta
// tela — por isso a lista continua por data e ganha um cabeçalho por dia em
// vez de virar outra ordenação.
//
// O dia é o de CHEGADA DO VÍDEO (`enviado_em`), não o da linha: a linha nasce
// quando a entrega é aberta e o vídeo pode chegar dias depois (ver o
// comentário de CreativeFile). Contar pela linha jogava o vídeo de 27/09
// no cabeçalho de 25/09. Linha sem vídeo (ou backend sem `enviado_em`) fica
// no dia em que foi criada.

// Dia BRT ('YYYY-MM-DD') de um instante; '' quando não há data. Sai do mesmo
// brtPartes das pills: o dia do operador, não o da máquina nem o UTC.
function diaBrt(iso: string | null | undefined): string {
  return brtPartes(iso)?.data ?? ''
}

const DIA_SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb']

// "qui, 25/09" — o ano só aparece quando não é o corrente (lista longa passa
// da virada do ano e "25/09" sozinho mentiria).
function diaRotulo(dia: string, hojeBrt: string = isoToday()): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dia || '')
  if (!m) return 'sem data'
  const [, ano, mes, d] = m
  const semana = DIA_SEMANA[new Date(Date.UTC(+ano, +mes - 1, +d)).getUTCDay()]
  return `${semana}, ${d}/${mes}${ano === hojeBrt.slice(0, 4) ? '' : `/${ano}`}`
}

function ehVideo(f: { file_mime: string | null }): boolean {
  return !!f.file_mime?.startsWith('video/')
}

type LinhaComData = {
  created_at: string | null
  files: { file_mime: string | null; enviado_em?: string | null }[]
}

// Dia BRT em que a linha "apareceu" com vídeo: o do vídeo MAIS NOVO dela (o
// que acabou de chegar — inclusive o reenvio depois de uma recusa). Sem vídeo
// com data, o dia em que a linha foi criada.
function diaDaLinha(r: LinhaComData): string {
  let dia = ''
  for (const f of r.files) {
    if (!ehVideo(f)) continue
    const d = diaBrt(f.enviado_em)
    if (d > dia) dia = d
  }
  return dia || diaBrt(r.created_at)
}

// "de"/"até" (os dois inclusivos, valores do <input type="date">). Sem
// nenhum, tudo passa — inclusive linha sem data; com algum, linha sem data
// fica de fora, porque não dá pra dizer que ela é "do dia 25".
function noIntervalo(iso: string | null | undefined, de: string, ate: string): boolean {
  return diaNoIntervalo(diaBrt(iso), de, ate)
}

// O mesmo, pra um dia já calculado ('YYYY-MM-DD' ou '' = sem data).
function diaNoIntervalo(d: string, de: string, ate: string): boolean {
  if (!de && !ate) return true
  if (!d) return false
  if (de && d < de) return false
  if (ate && d > ate) return false
  return true
}

type GrupoDia<T> = { dia: string; criativos: number; videos: number; rows: T[] }

// Instante (ms) em que a linha "apareceu" — o mesmo critério do `diaDaLinha`,
// com a hora: o do vídeo MAIS NOVO dela; sem vídeo com data, o da criação da
// linha. 0 = sem data nenhuma.
function momentoDaLinha(r: LinhaComData): number {
  let t = 0
  for (const f of r.files) {
    if (!ehVideo(f) || !f.enviado_em) continue
    const ms = Date.parse(f.enviado_em)
    if (ms > t) t = ms
  }
  if (t) return t
  const c = r.created_at ? Date.parse(r.created_at) : NaN
  return Number.isNaN(c) ? 0 : c
}

// Um grupo por `diaDaLinha`. Mais novos em cima (Eduardo, 13/10/2026: "agora
// os mais novos vão aparecer ali em cima"): dias do mais novo pro mais antigo,
// "sem data" no fim; dentro do dia, o vídeo que chegou por último primeiro.
// A API manda por created_at crescente — virada de trás pra frente antes de
// ordenar, no empate de hora a linha criada por último fica em cima.
function agrupaPorDia<T extends LinhaComData>(list: readonly T[]): GrupoDia<T>[] {
  const grupos = new Map<string, GrupoDia<T>>()
  const novasPrimeiro = [...list].reverse().sort((a, b) => momentoDaLinha(b) - momentoDaLinha(a))
  for (const r of novasPrimeiro) {
    const dia = diaDaLinha(r)
    let g = grupos.get(dia)
    if (!g) {
      g = { dia, criativos: 0, videos: 0, rows: [] }
      grupos.set(dia, g)
    }
    g.rows.push(r)
    g.criativos += 1
    g.videos += r.files.filter(ehVideo).length
  }
  return [...grupos.values()].sort((a, b) => {
    if (a.dia === b.dia) return 0
    if (!a.dia) return 1
    if (!b.dia) return -1
    return a.dia > b.dia ? -1 : 1
  })
}

function plural(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`
}

// ---- vídeos enviados por equipe (Eduardo, 13/10/2026)
//
// "mostrará cada pessoa a quantidade de cada que enviou — Mindset e Bill
// Gates": um contador por equipe no topo, que respeita todos os filtros do topo
// (texto, status, datas e a própria equipe), e o filtro por equipe ao lado.

// A equipe da linha pra comparar: sem caixa e sem espaço nas pontas, como o
// backend compara (`_user_equipes`). '' = linha sem equipe.
function equipeChave(equipe: string | null | undefined): string {
  return (equipe || '').trim().toLowerCase()
}

type ResumoEquipe = { chave: string; nome: string; criativos: number; videos: number }

// Uma entrada por equipe: vídeo conta ARQUIVO de vídeo (o mesmo número do
// cabeçalho do dia). Quem mandou mais vídeos primeiro, empate pelo nome;
// "sem equipe" sempre no fim. O nome é a grafia de `nomes` (a lista de
// /creatives/equipes, dona da grafia) e, fora dela, a da primeira linha vista.
function resumoPorEquipe(
  list: readonly { equipe: string | null; files: { file_mime: string | null }[] }[],
  nomes: readonly string[] = [],
): ResumoEquipe[] {
  const m = new Map<string, ResumoEquipe>()
  for (const r of list) {
    const chave = equipeChave(r.equipe)
    let e = m.get(chave)
    if (!e) {
      const nome = chave
        ? (nomes.find((n) => equipeChave(n) === chave) ?? (r.equipe || '').trim())
        : 'sem equipe'
      e = { chave, nome, criativos: 0, videos: 0 }
      m.set(chave, e)
    }
    e.criativos += 1
    e.videos += r.files.filter(ehVideo).length
  }
  return [...m.values()].sort((a, b) => {
    if (!a.chave !== !b.chave) return a.chave ? -1 : 1
    if (a.videos !== b.videos) return b.videos - a.videos
    return a.nome.localeCompare(b.nome, 'pt-BR')
  })
}

// Cabeçalho do dia: "qui, 25/09 · 7 criativos · 9 vídeos". Vídeo conta
// ARQUIVO (uma linha pode ter mais de um), que é o que o robô posta.
function grupoResumo(g: { dia: string; criativos: number; videos: number }, hojeBrt: string = isoToday()): string {
  return `${diaRotulo(g.dia, hojeBrt)} · ${plural(g.criativos, 'criativo', 'criativos')} · ${plural(g.videos, 'vídeo', 'vídeos')}`
}

// ---- fila do robô (Eduardo, 25/09/2026)
//
// O robô tira, por conta, o aprovado MAIS RECENTE que ainda não saiu nela
// (services/marketing/autopostagem.py). O pedido: arrastar um vídeo mais
// antigo pra frente. Quem guarda a ordem é o backend (`fila_posicao`, a mesma
// ordenação que o robô usa) — a tela só mostra e reordena.

// `sorteio: true` = nesta conta (Shopee Vídeo) o robô SORTEIA o vídeo, sem vez marcada.
type FilaConta = { rede_id: string; plataforma: string; conta: string | null; sorteio?: boolean }

// Um item de GET /api/marketing/creatives/fila: um por ARQUIVO de vídeo, já na
// ordem do robô.
type FilaItem = {
  creative_id: string
  file_id: string
  fila_posicao: number | null
  created_at: string | null
  modelo: string
  sku: string | null
  equipe: string | null
  file_name: string
  // Quando o VÍDEO chegou (o `created_at` acima é o da linha — é por ele que
  // o robô ordena). Opcionais: backend antigo não manda.
  enviado_em?: string | null
  // O robô pula este vídeo em toda conta ("arquivo_sumiu", "sem_arquivo").
  bloqueado?: string | null
  pendente_em: FilaConta[]
}

// O que se arrasta é o CRIATIVO (é ele que tem `fila_posicao`); os arquivos
// de vídeo dele vão juntos, cada um com as contas onde ainda não saiu.
type FilaEntrada = {
  creative_id: string
  fila_posicao: number | null
  created_at: string | null
  modelo: string
  sku: string | null
  equipe: string | null
  arquivos: {
    file_id: string
    file_name: string
    enviado_em: string | null
    bloqueado: string | null
    pendente_em: FilaConta[]
  }[]
}

function agrupaFila(resp: any): FilaEntrada[] {
  const lista: any[] = Array.isArray(resp) ? resp : []
  const porId = new Map<string, FilaEntrada>()
  for (const it of lista) {
    const id = String(it?.creative_id ?? '')
    if (!id) continue
    let e = porId.get(id)
    if (!e) {
      e = {
        creative_id: id,
        fila_posicao: Number.isFinite(it?.fila_posicao) ? Math.trunc(it.fila_posicao) : null,
        created_at: it?.created_at ?? null,
        modelo: String(it?.modelo ?? ''),
        sku: it?.sku ?? null,
        equipe: it?.equipe ?? null,
        arquivos: [],
      }
      porId.set(id, e)
    }
    e.arquivos.push({
      file_id: String(it?.file_id ?? ''),
      file_name: String(it?.file_name ?? ''),
      enviado_em: it?.enviado_em ?? null,
      bloqueado: it?.bloqueado ? String(it.bloqueado) : null,
      pendente_em: Array.isArray(it?.pendente_em) ? it.pendente_em : [],
    })
  }
  return [...porId.values()]
}

// Tira o item de `de` e põe em `para` (índices da lista ORIGINAL). Fora da
// faixa ou parado no lugar = cópia igual.
function moveItem<T>(arr: readonly T[], de: number, para: number): T[] {
  const out = [...arr]
  if (de === para || de < 0 || para < 0 || de >= out.length || para >= out.length) return out
  const [x] = out.splice(de, 1)
  out.splice(para, 0, x as T)
  return out
}

// ids do PUT depois de mover `movido` pra nova ordem `lista`: tudo até o
// último item que é o movido OU já tinha furado a fila. Os de cima dele
// precisam de número pra continuar na frente (pela data sairiam depois); os
// de baixo continuam pela data — furar a fila de um não congela o resto.
function filaIdsAposMover(
  lista: readonly { creative_id: string; fila_posicao: number | null }[],
  movido: string,
): string[] {
  let k = -1
  lista.forEach((e, i) => {
    if (e.creative_id === movido || e.fila_posicao != null) k = i
  })
  const ids: string[] = []
  for (const e of lista.slice(0, k + 1)) {
    if (!ids.includes(e.creative_id)) ids.push(e.creative_id)
  }
  return ids
}

// Códigos do PUT da fila. `criativo_nao_aprovado` já existe no mapa do
// publicar, mas lá a frase fala em publicar — aqui é entrar na fila.
const FILA_ERR_MAP: Record<string, string> = {
  ...POSTAGEM_ERR_MAP,
  criativo_nao_aprovado: 'Só criativo aprovado entra na fila do robô — aprove a linha primeiro.',
  criativo_de_outra_marca: 'Esse criativo é de outra marca — a fila é por marca.',
  marca_nao_encontrada: 'Essa marca não existe mais no cadastro — recarregue a página.',
  not_found: 'Algum criativo da fila não existe mais — recarregue a página.',
  fora_da_sua_equipe: 'Essa linha é de outra equipe de marketing.',
}

// Por que o robô vai pular um vídeo da fila (`bloqueado` do GET /fila). Ele
// pula e segue pro próximo; o vídeo fica na posição até alguém resolver.
const FILA_BLOQUEIO: Record<string, string> = {
  arquivo_sumiu: 'o vídeo sumiu do servidor — o robô pula este (anexe de novo)',
  sem_arquivo: 'sem arquivo — o robô pula este',
}

function bloqueioRotulo(code: string | null | undefined): string {
  if (!code) return ''
  return FILA_BLOQUEIO[code] ?? 'o robô pula este vídeo'
}

// ---------- fim helpers puros

function pubErrMsg(e: any): string {
  return apiErrMsg(e, POSTAGEM_ERR_MAP)
}

const postagens = ref<Postagem[]>([])

// Hook próprio (o arquivo já tem mais de um): mantém a carga da agenda junto
// do resto do robô, sem depender da ordem de declaração lá de cima.
onMounted(() => { void loadPostagens() })

async function loadPostagens() {
  try {
    postagens.value = await api<Postagem[]>('/api/marketing/postagens')
  } catch {
    // Endpoint novo: se o backend ainda não subiu (ou o usuário não enxerga),
    // a tela continua inteira — só a coluna Publicação fica vazia.
    postagens.value = []
  }
}

const postagensPorCriativo = computed(() => {
  const m = new Map<string, Postagem[]>()
  for (const p of postagens.value) {
    const atual = m.get(p.creative_id)
    if (atual) atual.push(p)
    else m.set(p.creative_id, [p])
  }
  for (const [k, v] of m) m.set(k, ordenaPostagens(escondeFalhasSuperadas(v)))
  return m
})

function postagensDe(r: Creative): Postagem[] {
  return postagensPorCriativo.value.get(r.id) ?? []
}
function temPostagemEmVoo(r: Creative): boolean {
  return postagensDe(r).some((p) => emVoo(p.status))
}

// ---- modal Publicar / Agendar ---------------------------------------------
const pub = ref<Creative | null>(null)
const pubFileId = ref('')
const pubMarcaId = ref('')
const pubContas = ref<ContaPostagem[]>([])
const pubContasLoading = ref(false)
const pubSel = ref<string[]>([])
const pubLegenda = ref('')
// De onde veio o texto do textarea. Começa em `nenhuma` (e não em `manual`),
// senão o carregador abaixo se recusaria a preencher o campo do próprio modal
// que acabou de abrir.
const pubLegendaOrigem = ref('nenhuma')
const pubLegendaTotal = ref(0)
const pubLegendaIndice = ref(0)
const pubLegendaLoading = ref(false)
// A consulta da legenda falhou (backend antigo ou sem permissão). Não é erro
// de operação — é aviso pra escrever à mão, então não vai pro `pubErr`.
const pubLegendaErro = ref(false)
const pubQuando = ref<'agora' | 'agendar'>('agora')
const pubDataHora = ref('')
const pubShareToFeed = ref(true)
const pubCommit = ref<boolean | null>(null)
const pubSaving = ref(false)
const pubErr = ref('')

const pubFiles = computed<CreativeFile[]>(() => pub.value?.files ?? [])
const pubMarcaNome = computed(() => {
  const m = marcas.value.find((x) => x.id === pubMarcaId.value)
  return m ? (m.nome || m.slug) : ''
})
const pubContasSel = computed(() => pubContas.value.filter((c) => pubSel.value.includes(c.id)))
const pubTemInstagram = computed(() => pubContasSel.value.some((c) => c.plataforma === 'instagram'))
// Shopee Vídeo: o teto da legenda escrita à mão cai pra 150 com ela marcada.
const pubTemShopee = computed(() => pubContasSel.value.some((c) => c.plataforma === 'shopee'))
const pubLegendaMax = computed(() =>
  legendaMaxPara(pubContasSel.value.map((c) => c.plataforma), pubLegendaOrigem.value),
)
// A versão CURTA que a Shopee recebe quando o texto vem da biblioteca e a
// primeira conta marcada é outra (o textarea mostra a dela). Só aviso.
const pubLegendaShopee = ref('')

// Quem manda no aviso é o TEXTO, não a origem: apagar à mão a legenda que veio
// do padrão da marca deixa o post tão mudo quanto não ter achado modelo nenhum.
const pubSemLegenda = computed(() => !pubLegenda.value.trim())
const pubLegendaRotulo = computed(() => legendaRotulo({
  origem: pubLegendaOrigem.value,
  total: pubLegendaTotal.value,
  indice: pubLegendaIndice.value,
  tamanho: pubLegenda.value.length,
  max: pubLegendaMax.value,
}))

// A marca do criativo: `marca_id` quando o backend manda; senão casa o texto
// da coluna (que sempre foi o slug) com o cadastro, pra não obrigar o
// operador a reescolher o que já está escrito na linha.
function marcaDoCriativo(r: Creative): string {
  if (r.marca_id) return r.marca_id
  const alvo = (r.marca || '').trim().toLowerCase()
  if (!alvo) return ''
  const m = marcas.value.find(
    (x) => x.slug.toLowerCase() === alvo || (x.nome || '').toLowerCase() === alvo,
  )
  return m?.id ?? ''
}

function openPublicar(r: Creative) {
  const motivo = motivoPublicar(r, canEdit.value)
  if (motivo) {
    toasts.warning('Ainda não dá pra publicar', motivo)
    return
  }
  pub.value = r
  // Vídeo primeiro: o robô publica Reels; imagem é a exceção.
  const video = r.files.find((f) => f.file_mime?.startsWith('video/'))
  pubFileId.value = (video ?? r.files[0])?.id ?? ''
  // A legenda NÃO sai mais do `roteiro`: roteiro é prompt de geração do vídeo
  // (em inglês, "cena, fala, texto na tela") e os dois únicos preenchidos em
  // produção são assim — não é texto de Instagram. Quem diz a legenda é a
  // cascata do backend (legenda do criativo → produto → padrão da marca),
  // pedida logo abaixo já RENDERIZADA, pra tela e post baterem byte a byte.
  pubLegenda.value = ''
  pubLegendaOrigem.value = 'nenhuma'
  pubLegendaTotal.value = 0
  pubLegendaIndice.value = 0
  pubLegendaErro.value = false
  pubQuando.value = 'agora'
  pubDataHora.value = proximaHoraBrt()
  // Produto entra também na grade; história fica só nos Reels — a mesma regra
  // do robô (Eduardo, 03/11/2026). A caixa continua lá pra exceção. Sem o
  // campo (backend antigo) fica marcada, como era antes.
  pubShareToFeed.value = r.tipo_conteudo !== 'historia'
  pubCommit.value = null
  pubErr.value = ''
  pubMarcaId.value = marcaDoCriativo(r)
  void loadContas()
}

function closePublicar() {
  pub.value = null
  pubContas.value = []
  pubSel.value = []
  pubLegenda.value = ''
  pubLegendaOrigem.value = 'nenhuma'
  pubLegendaTotal.value = 0
  pubLegendaIndice.value = 0
  pubLegendaLoading.value = false
  pubLegendaErro.value = false
  pubLegendaShopee.value = ''
  pubErr.value = ''
}

async function loadContas() {
  pubContas.value = []
  pubSel.value = []
  pubCommit.value = null
  if (!pubMarcaId.value) {
    pubErr.value = 'Escolha a marca pra ver as contas de rede social.'
    // Sem marca ainda pode haver legenda do próprio vídeo ou do produto (quem
    // resolve a cascata é o backend, pelo criativo) — só o @ da conta é que
    // ainda não existe.
    await carregaLegenda()
    return
  }
  pubContasLoading.value = true
  pubErr.value = ''
  try {
    // creative_id + file_id junto de propósito: com os dois o backend responde
    // com o MESMO veredito que o publicador usa (vídeo já usado em outra
    // marca, postagem em voo, teto do dia), então o checkbox desabilitado na
    // tela e a recusa do robô nunca discordam. Por isso trocar o arquivo
    // recarrega esta lista.
    const q = new URLSearchParams({ marca_id: pubMarcaId.value })
    if (pub.value && pubFileId.value) {
      q.set('creative_id', pub.value.id)
      q.set('file_id', pubFileId.value)
    }
    const resp = await api<any>(`/api/marketing/postagens/contas?${q.toString()}`)
    const { contas, commit } = normalizaContas(resp)
    pubContas.value = contas
    pubCommit.value = commit
    // Uma conta liberada só: já marca (o caso comum). Com várias o operador
    // escolhe — publicar em tudo por engano não tem desfazer.
    const liberadas = contas.filter((c) => c.pode_postar)
    const primeira = liberadas[0]
    pubSel.value = liberadas.length === 1 && primeira ? [primeira.id] : []
  } catch (e: any) {
    pubErr.value = pubErrMsg(e)
  } finally {
    pubContasLoading.value = false
  }
  // Depois das contas, nunca antes: o `{{ instagram }}` da legenda é o @ da
  // conta que vai receber o post, então só dá pra renderizar o texto sabendo
  // qual conta ficou marcada. Vale pro arquivo e pra marca também (os dois
  // recarregam esta lista).
  await carregaLegenda()
}

function toggleConta(c: ContaPostagem) {
  if (!c.pode_postar) return
  pubSel.value = pubSel.value.includes(c.id)
    ? pubSel.value.filter((x) => x !== c.id)
    : [...pubSel.value, c.id]
  void carregaLegenda()
}

// Cada consulta leva um número; só a última manda no textarea. Trocar de conta
// depressa dispara duas idas ao servidor e a que volta por último não é
// necessariamente a mais nova — escrever a resposta velha por cima poria no
// campo um texto que não é o da conta marcada, e o que está no campo é o que
// vai pro Instagram.
let legendaSeq = 0

async function carregaLegenda() {
  const r = pub.value
  if (!r) return
  // Texto escrito à mão é do operador: trocar a conta muda o @ do modelo, mas
  // não pode apagar o que ele digitou.
  if (pubLegendaOrigem.value === 'manual') return
  const seq = ++legendaSeq
  pubLegendaLoading.value = true
  pubLegendaErro.value = false
  try {
    const q = new URLSearchParams({ creative_id: r.id })
    if (pubFileId.value) q.set('file_id', pubFileId.value)
    // Uma conta só: o texto mostrado é o da PRIMEIRA marcada (é dela o @ do
    // placeholder). Com várias marcadas o backend resolve de novo pra cada uma
    // ao agendar — inclusive o rodízio, que é por conta.
    const conta = pubSel.value[0]
    if (conta) q.set('rede_social_id', conta)
    const resp = await api<any>(`/api/marketing/legendas/resolvida?${q.toString()}`)
    if (seq !== legendaSeq || pub.value !== r) return
    const l = normalizaLegenda(resp)
    pubLegenda.value = l.texto
    pubLegendaOrigem.value = l.origem
    pubLegendaTotal.value = l.total
    pubLegendaIndice.value = l.indice
    // Shopee marcada, mas não como primeira: mostra também a versão curta
    // que vai pra ela (o backend corta a da biblioteca pra 150).
    pubLegendaShopee.value = ''
    const shopee = pubContasSel.value.find((c) => c.plataforma === 'shopee')
    if (shopee && shopee.id !== conta) {
      const qs = new URLSearchParams(q)
      qs.set('rede_social_id', shopee.id)
      try {
        const curta = normalizaLegenda(await api<any>(`/api/marketing/legendas/resolvida?${qs.toString()}`))
        if (seq === legendaSeq && pub.value === r) pubLegendaShopee.value = curta.texto
      } catch {
        // Só o aviso fica sem a prévia — a legenda principal já está no campo.
      }
    }
  } catch {
    if (seq !== legendaSeq || pub.value !== r) return
    // 404 (backend antigo, sem o endpoint) ou 403 (sem permissão): textarea
    // vazio e a tela inteira. O que NÃO pode voltar a acontecer é cair no
    // roteiro — é prompt de vídeo em inglês, não legenda.
    pubLegenda.value = ''
    pubLegendaOrigem.value = 'nenhuma'
    pubLegendaTotal.value = 0
    pubLegendaIndice.value = 0
    pubLegendaErro.value = true
  } finally {
    if (seq === legendaSeq) pubLegendaLoading.value = false
  }
}

// Sem `v-model` de propósito: a mesma digitação que muda o texto muda a ORIGEM
// pra "manual", e ler o valor do evento não depende da ordem em que os dois
// listeners (o do v-model e este) correriam.
function onLegendaInput(e: Event) {
  const alvo = e.target as HTMLTextAreaElement | null
  pubLegenda.value = alvo && typeof alvo.value === 'string' ? alvo.value : ''
  // Apagar tudo à mão volta a ser "sem legenda" — e volta a pedir confirmação
  // no publicar.
  pubLegendaOrigem.value = pubLegenda.value.trim() ? 'manual' : 'nenhuma'
  // Variação é do modelo que veio do cadastro; texto editado não é mais ela.
  pubLegendaTotal.value = 0
  pubLegendaIndice.value = 0
  pubLegendaErro.value = false
}

async function salvarPostagem() {
  const r = pub.value
  if (!r) return
  pubErr.value = ''
  if (!pubFileId.value) {
    pubErr.value = 'Escolha o arquivo que vai pro ar.'
    return
  }
  if (!pubSel.value.length) {
    pubErr.value = 'Marque pelo menos uma conta.'
    return
  }
  if (pubLegenda.value.length > pubLegendaMax.value) {
    pubErr.value = pubLegendaMax.value === LEGENDA_MAX_SHOPEE
      ? `Com a Shopee marcada, a legenda escrita à mão vai até ${LEGENDA_MAX_SHOPEE} caracteres (ela vai igual pra todas as contas).`
      : `A legenda passa de ${LEGENDA_MAX} caracteres.`
    return
  }
  if (pubQuando.value === 'agendar' && !brtParaIso(pubDataHora.value)) {
    pubErr.value = 'Data e hora do agendamento inválidas.'
    return
  }
  // Reel sem legenda é criativo queimado: a legenda é o único texto que a
  // busca do Instagram e o Google leem daquele vídeo — e post não se edita
  // depois. Mesma régua do cancelar: o que não tem desfazer pede confirm.
  if (pubSemLegenda.value && !window.confirm(
    'Esse post vai pro ar SEM legenda nenhuma — e legenda não dá pra acrescentar depois. '
    + 'Publicar assim mesmo?',
  )) return
  pubSaving.value = true
  try {
    await api('/api/marketing/postagens', {
      method: 'POST',
      body: montaBody({
        creativeId: r.id,
        fileId: pubFileId.value,
        redeSocialIds: pubSel.value,
        legenda: pubLegenda.value,
        legendaOrigem: pubLegendaOrigem.value,
        quando: pubQuando.value,
        dataHora: pubDataHora.value,
        shareToFeed: pubShareToFeed.value,
        temInstagram: pubTemInstagram.value,
      }),
    })
    const n = pubSel.value.length
    const agora = pubQuando.value === 'agora'
    toasts.success(
      agora
        ? (n === 1 ? 'Postagem na fila' : `${n} postagens na fila`)
        : (n === 1 ? 'Postagem agendada' : `${n} postagens agendadas`),
      agora
        ? 'O robô publica no próximo ciclo.'
        : `Para ${pubDataHora.value.replace('T', ' ')} (BRT).`,
    )
    closePublicar()
    await loadPostagens()
  } catch (e: any) {
    pubErr.value = pubErrMsg(e)
  } finally {
    pubSaving.value = false
  }
}

async function cancelarPostagem(p: Postagem) {
  // Cancelar libera a conta pra um novo agendamento do mesmo vídeo. Quando o
  // upload já chegou na Meta, isso só é seguro DEPOIS de olhar o perfil —
  // senão o "novo agendamento" vira o segundo post.
  const aviso = p.tem_container
    ? `O vídeo dessa postagem chegou a subir pra Meta e ela não confirmou. `
      + `Abra ${contaLabel(p)} e confira se o post saiu ANTES de cancelar — `
      + `cancelar libera um novo agendamento do mesmo vídeo. Cancelar mesmo assim?`
    : `Cancelar a postagem em ${contaLabel(p)}?`
  if (!window.confirm(aviso)) return
  try {
    await api(`/api/marketing/postagens/${p.id}`, { method: 'DELETE' })
    toasts.info('Agendamento cancelado', contaLabel(p))
    await loadPostagens()
  } catch (e: any) {
    toasts.error('Erro ao cancelar', pubErrMsg(e))
  }
}

// ---- fila do robô ----------------------------------------------------------
//
// Duas portas pro mesmo PUT /api/marketing/creatives/fila: na planilha, o
// "⤒ frente da fila" e o × do selo "#n na fila"; e a visão "fila do robô"
// (opção do select de status), que mostra a ordem de verdade do robô pra uma
// marca e deixa arrastar. O PUT manda a lista INTEIRA dos que furam a fila —
// quem fica de fora volta pra ordem por data.

function filaErrMsg(e: any): string {
  return apiErrMsg(e, FILA_ERR_MAP)
}

const fila = ref<FilaEntrada[]>([])
const filaMarcaId = ref('')
const filaLoading = ref(false)
const filaSaving = ref(false)
const filaErro = ref('')

// Escolher "fila do robô" no select já abre a fila. Setter no lugar de um
// watch: a troca vem de um gesto do operador, e é nele que a carga acontece.
const statusModel = computed<StatusFilter>({
  get: () => statusFilter.value,
  set: (v) => {
    statusFilter.value = v
    if (v === 'fila') abrirFila()
  },
})

const filaMarca = computed<string>({
  get: () => filaMarcaId.value,
  set: (v) => {
    filaMarcaId.value = v
    void loadFila()
  },
})

const filaMarcaNome = computed(() => {
  const m = marcas.value.find((x) => x.id === filaMarcaId.value)
  return m ? (m.nome || m.slug) : ''
})

function abrirFila() {
  if (!filaMarcaId.value) filaMarcaId.value = marcas.value[0]?.id ?? ''
  void loadFila()
}

// Mesmo esquema da legenda: trocar de marca depressa dispara duas cargas, e
// só a última pode escrever na tela.
let filaSeq = 0

async function loadFila() {
  const marcaId = filaMarcaId.value
  const seq = ++filaSeq
  filaErro.value = ''
  if (!marcaId) {
    fila.value = []
    filaLoading.value = false
    return
  }
  filaLoading.value = true
  try {
    const q = new URLSearchParams({ marca_id: marcaId })
    const resp = await api<FilaItem[]>(`/api/marketing/creatives/fila?${q.toString()}`)
    if (seq !== filaSeq) return
    fila.value = agrupaFila(resp)
  } catch (e: any) {
    if (seq !== filaSeq) return
    fila.value = []
    filaErro.value = filaErrMsg(e)
  } finally {
    if (seq === filaSeq) filaLoading.value = false
  }
}

// A marca da linha PRA FILA: só o `marca_id`. Diferente do modal de publicar
// (`marcaDoCriativo`), aqui não vale casar o texto da coluna com o cadastro:
// o robô e o PUT /fila olham só o `marca_id`, e a linha com NULL nem entra na
// fila — o botão prometeria algo que o servidor recusa (criativo_de_outra_marca).
function marcaDaFila(r: Creative): string {
  return r.marca_id ?? ''
}

// O selo "#n na fila" da planilha segue o que o servidor gravou: posição pra
// quem está na lista, NULL pro resto da marca (o PUT zera quem ficou de fora).
function aplicaFilaNasLinhas(marcaId: string, ids: string[]) {
  for (const r of rows.value) {
    if (marcaDaFila(r) !== marcaId) continue
    const i = ids.indexOf(r.id)
    r.fila_posicao = i >= 0 ? i + 1 : null
  }
}

async function salvarFila(marcaId: string, ids: string[]): Promise<void> {
  const resp = await api<{ ids?: string[] }>('/api/marketing/creatives/fila', {
    method: 'PUT',
    body: { marca_id: marcaId, ids },
  })
  aplicaFilaNasLinhas(marcaId, Array.isArray(resp?.ids) ? resp.ids.map(String) : ids)
}

// Os que já furaram a fila da marca, na ordem. Só aprovado: linha que perdeu a
// aprovação (arquivo novo zera) com número velho faria o PUT inteiro voltar
// 422 `criativo_nao_aprovado`, e o operador nem saberia qual linha é.
function prioritariosDaMarca(marcaId: string): string[] {
  return rows.value
    .filter((r) => r.fila_posicao != null && r.aprovado === true && marcaDaFila(r) === marcaId)
    .sort((a, b) => (a.fila_posicao ?? 0) - (b.fila_posicao ?? 0))
    .map((r) => r.id)
}

// O robô só posta vídeo, então o botão só aparece em linha aprovada com vídeo
// e marca do cadastro (a fila é por marca).
function podeFurarFila(r: Creative): boolean {
  return canEdit.value && r.aprovado === true && r.files.some(ehVideo) && !!marcaDaFila(r)
}

// Aprovada, com vídeo, mas sem `marca_id`: o robô não a enxerga. Em vez do
// botão, uma dica de como ligar a linha ao cadastro.
function filaSemMarca(r: Creative): boolean {
  return canEdit.value && r.aprovado === true && r.files.some(ehVideo) && !marcaDaFila(r)
}

async function frenteDaFila(r: Creative) {
  const marcaId = marcaDaFila(r)
  if (!marcaId) {
    toasts.warning(
      'Linha sem marca do cadastro',
      'Reescolha a marca na célula pra ligar a linha a Cadastros › Marcas — a fila do robô é por marca.',
    )
    return
  }
  filaSaving.value = true
  try {
    await salvarFila(marcaId, [r.id, ...prioritariosDaMarca(marcaId).filter((id) => id !== r.id)])
    toasts.success(
      'Na frente da fila',
      'É o próximo vídeo que o robô posta nas contas da marca onde ele ainda não saiu.',
    )
    if (statusFilter.value === 'fila' && filaMarcaId.value === marcaId) await loadFila()
  } catch (e: any) {
    toasts.error('Erro ao mexer na fila', filaErrMsg(e))
  } finally {
    filaSaving.value = false
  }
}

async function tirarDaFila(creativeId: string, marcaId: string, prioritarios: string[]) {
  if (!marcaId) return
  filaSaving.value = true
  try {
    await salvarFila(marcaId, prioritarios.filter((id) => id !== creativeId))
    toasts.info('Saiu da frente da fila', 'Volta pra ordem normal: do mais recente pro mais antigo.')
    if (statusFilter.value === 'fila' && filaMarcaId.value === marcaId) await loadFila()
  } catch (e: any) {
    toasts.error('Erro ao mexer na fila', filaErrMsg(e))
  } finally {
    filaSaving.value = false
  }
}

function tirarDaFilaLinha(r: Creative) {
  const marcaId = marcaDaFila(r)
  void tirarDaFila(r.id, marcaId, prioritariosDaMarca(marcaId))
}

function tirarDaFilaEntrada(e: FilaEntrada) {
  // Na visão da fila a lista de quem furou é a própria fila (já na ordem).
  const prioritarios = fila.value.filter((x) => x.fila_posicao != null).map((x) => x.creative_id)
  void tirarDaFila(e.creative_id, filaMarcaId.value, prioritarios)
}

// Arrastar (ou ↑/↓) = mover na lista e mandar o PUT com a regra de
// filaIdsAposMover. Otimista: a lista muda na hora e volta se o PUT falhar.
async function moverFila(de: number, para: number) {
  if (!canEdit.value || filaSaving.value) return
  const antes = fila.value
  const marcaId = filaMarcaId.value
  const item = antes[de]
  if (!marcaId || !item || de === para || para < 0 || para >= antes.length) return
  const nova = moveItem(antes, de, para)
  const ids = filaIdsAposMover(nova, item.creative_id)
  fila.value = nova.map((x, i) => (i < ids.length ? { ...x, fila_posicao: i + 1 } : x))
  filaSaving.value = true
  try {
    await salvarFila(marcaId, ids)
    await loadFila()
  } catch (e: any) {
    if (filaMarcaId.value === marcaId) fila.value = antes
    toasts.error('Não deu pra reordenar a fila', filaErrMsg(e))
  } finally {
    filaSaving.value = false
  }
}

// Arrastar nativo do HTML5 (o repo não tem lib de drag-and-drop). No celular
// o arraste nativo não funciona — pra isso existem os botões ↑/↓.
const arrastando = ref<number | null>(null)
const arrastoAlvo = ref<number | null>(null)

function onFilaDragStart(i: number, e: DragEvent) {
  if (!canEdit.value || filaSaving.value) {
    e.preventDefault()
    return
  }
  arrastando.value = i
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    // O Firefox só começa o arraste se houver algum dado no dataTransfer.
    e.dataTransfer.setData('text/plain', fila.value[i]?.creative_id ?? '')
  }
}

function onFilaDragOver(i: number, e: DragEvent) {
  // Só aceita soltar o que saiu desta lista (arquivo do Finder, texto etc. não).
  if (arrastando.value === null) return
  e.preventDefault()
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
  arrastoAlvo.value = i
}

function onFilaDrop(i: number) {
  const de = arrastando.value
  arrastando.value = null
  arrastoAlvo.value = null
  if (de !== null) void moverFila(de, i)
}

function onFilaDragEnd() {
  arrastando.value = null
  arrastoAlvo.value = null
}

// Linha-alvo do arraste: a borda mostra onde o item vai cair — em cima de
// quem estava lá quando sobe, embaixo quando desce. Vai nas CÉLULAS: com
// border-collapse a borda do <tr> perde pra das células e não aparece.
// 02/12/2026 (M-239): com !important, porque a .tabela-padrao (globals.css) zera a borda de cima
// e põe o traço cinza de 1px embaixo das células, e sem isso o traço do arraste sumia.
function filaDropClass(i: number): string {
  const de = arrastando.value
  if (de === null || arrastoAlvo.value !== i || de === i) return ''
  return de > i
    ? '[&>td]:!border-t-2 [&>td]:!border-t-primary'
    : '[&>td]:!border-b-2 [&>td]:!border-b-primary'
}
</script>

<template>
  <div class="space-y-3">
    <!-- M-394 (03/12/2026): o atributo `hidden` tira o campo escondido da conta do space-y-3
         (o filtro abaixo deixava de ganhar 12px em cima). Só a folga de cima muda. -->
    <input
      ref="fileInput"
      type="file"
      accept="image/*,video/*"
      multiple
      hidden
      class="hidden"
      @change="onFilePicked"
    >

    <!-- filtro -->
    <div class="flex flex-wrap items-center gap-2">
      <div v-if="statusFilter !== 'fila'" class="relative">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
        <input
          v-model="q"
          type="text"
          placeholder="filtrar por modelo, marca, SKU, arquivo…"
          class="h-8 w-72 max-w-full rounded-md border bg-background pl-7 pr-2 text-xs outline-none focus:ring-2 focus:ring-ring"
        />
      </div>
      <select
        v-model="statusModel"
        class="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-2 focus:ring-ring"
      >
        <option value="todos">todos</option>
        <option value="pendente">pendentes</option>
        <option value="aprovado">aprovados</option>
        <option value="reprovado">não aprovados</option>
        <option value="fila">fila do robô</option>
      </select>
      <!-- equipe que enviou o vídeo (coluna Equipe) -->
      <select
        v-if="statusFilter !== 'fila'"
        v-model="equipeFiltro"
        title="Equipe que enviou o vídeo"
        class="h-8 rounded-md border px-2 text-xs outline-none focus:ring-2 focus:ring-ring"
        :class="equipeFiltro !== null ? 'border-primary bg-primary text-primary-foreground' : 'bg-background'"
      >
        <option :value="null">todas as equipes</option>
        <option v-for="e in equipeOpcoes" :key="`eqo-${e.chave}`" :value="e.chave">{{ e.nome }}</option>
      </select>
      <!-- fila do robô: é por marca (as contas de rede social são da marca) -->
      <select
        v-if="statusFilter === 'fila'"
        v-model="filaMarca"
        class="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-2 focus:ring-ring"
      >
        <option value="">escolha a marca…</option>
        <option v-for="m in marcas" :key="m.id" :value="m.id">{{ m.nome || m.slug }}</option>
      </select>
      <!-- filtro por dia de chegada do vídeo (enviado_em, horário de Brasília) -->
      <template v-else>
        <label
          class="inline-flex items-center gap-1 text-xs text-muted-foreground"
          title="Dia em que o vídeo chegou (horário de Brasília). Linha sem vídeo conta pelo dia em que foi criada."
        >
          de
          <input
            v-model="dataDe"
            type="date"
            :max="dataAte || undefined"
            class="h-8 rounded-md border bg-background px-1.5 text-xs text-foreground outline-none focus:ring-2 focus:ring-ring"
          />
        </label>
        <label
          class="inline-flex items-center gap-1 text-xs text-muted-foreground"
          title="Dia em que o vídeo chegou (horário de Brasília). Linha sem vídeo conta pelo dia em que foi criada."
        >
          até
          <input
            v-model="dataAte"
            type="date"
            :min="dataDe || undefined"
            class="h-8 rounded-md border bg-background px-1.5 text-xs text-foreground outline-none focus:ring-2 focus:ring-ring"
          />
        </label>
        <button
          v-if="dataDe || dataAte"
          type="button"
          class="text-xs text-primary hover:underline"
          @click="limparDatas"
        >limpar datas</button>
      </template>
      <span v-if="statusFilter === 'fila'" class="ml-auto text-xs text-muted-foreground">
        {{ plural(fila.length, 'criativo na fila', 'criativos na fila') }}
      </span>
      <span v-else class="ml-auto text-xs text-muted-foreground">
        {{ filteredRows.length }} de {{ rows.length }} · {{ plural(videosFiltrados, 'vídeo', 'vídeos') }}
      </span>
    </div>

    <!-- vídeos enviados por equipe (respeita todos os filtros, a equipe também); clicar filtra -->
    <div
      v-if="statusFilter !== 'fila' && resumoEquipes.length"
      class="flex flex-wrap items-center gap-1.5 text-xs"
    >
      <span class="text-muted-foreground">Vídeos enviados por equipe:</span>
      <button
        v-for="e in resumoEquipes"
        :key="`eq-${e.chave}`"
        type="button"
        class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 transition-colors"
        :class="equipeFiltro === e.chave
          ? 'border-primary bg-primary text-primary-foreground'
          : 'bg-background hover:bg-accent'"
        :title="`${e.nome}: ${plural(e.videos, 'vídeo enviado', 'vídeos enviados')} em ${plural(e.criativos, 'criativo', 'criativos')} — ${equipeFiltro === e.chave ? 'clique pra ver todas as equipes' : 'clique pra ver só esta equipe'}`"
        @click="alternaEquipe(e.chave)"
      >
        <span :class="{ italic: !e.chave }">{{ e.nome }}</span>
        <b class="tabular-nums">{{ e.videos }}</b>
      </button>
    </div>

    <!-- 02/12/2026 (M-239): tabelas no padrão do tema (.tabela-padrao): cabeçalho e linha com o
         mouse na cor do tema, células brancas e sem borda, UMA moldura (a de fora) -->
    <div v-if="statusFilter !== 'fila'" class="rounded border-[0.75px] overflow-auto max-h-[calc(100vh-300px)]">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="text-center px-2 py-2 min-w-[120px]">Modelo</th>
            <th class="px-2 py-2 min-w-[95px]">Marca</th>
            <th class="px-2 py-2 min-w-[90px]">Equipe</th>
            <th class="px-2 py-2 w-28 min-w-[80px]">SKU</th>
            <th class="px-2 py-2 min-w-[150px]">Roteiro</th>
            <th class="px-2 py-2 min-w-[200px]">Arquivos</th>
            <th class="text-center px-2 py-2 w-24">Aprovado</th>
            <th class="px-2 py-2 min-w-[190px]">Publicação</th>
            <th class="text-center px-2 py-2 w-12"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !rows.length">
            <td colspan="9" class="text-center py-6 text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!rows.length">
            <td colspan="9" class="text-center py-6 text-muted-foreground">
              Nenhum criativo ainda — adicione a primeira linha abaixo.
            </td>
          </tr>
          <tr v-else-if="!filteredRows.length">
            <td colspan="9" class="text-center py-6 text-muted-foreground">
              Nenhuma linha bate com o filtro.
            </td>
          </tr>

        </tbody>
        <tbody>
          <!-- add row: em cima, junto dos mais novos (a linha nova entra no dia de hoje, logo abaixo) -->
          <tr v-if="canEdit" class="bg-blue-50/40 dark:bg-blue-900/10">
            <td class="px-1 py-1">
              <select
                v-model="newRow.modelo"
                class="w-full appearance-none rounded border border-transparent bg-transparent px-1.5 py-1 text-center [text-align-last:center] focus:border-ring focus:bg-white focus:outline-none"
                :class="{ 'text-muted-foreground': !newRow.modelo }"
              >
                <option value="" disabled>modelo…</option>
                <option v-for="o in MODELO_OPTIONS" :key="o" :value="o" :title="MODELO_HINTS[o]">{{ o }}</option>
              </select>
            </td>
            <td class="px-1 py-1">
              <select
                v-model="newRow.marca"
                class="w-full appearance-none rounded border border-transparent bg-transparent px-1.5 py-1 text-center [text-align-last:center] focus:border-ring focus:bg-white focus:outline-none"
                :class="{ 'text-muted-foreground': !newRow.marca }"
              >
                <option value="">marca —</option>
                <option v-for="o in marcaOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </td>
            <td class="px-1 py-1">
              <select
                v-model="newRow.equipe"
                class="w-full appearance-none rounded border border-transparent bg-transparent px-1.5 py-1 text-center [text-align-last:center] focus:border-ring focus:bg-white focus:outline-none"
                :class="{ 'text-muted-foreground': !newRow.equipe }"
              >
                <option value="">equipe —</option>
                <option v-for="o in equipeOptions" :key="o" :value="o">{{ o }}</option>
              </select>
            </td>
            <td class="px-1 py-1">
              <input
                v-model="newRow.sku"
                type="text" placeholder="SKU"
                class="w-full appearance-none rounded border border-transparent bg-transparent px-1.5 py-1 text-center [text-align-last:center] focus:border-ring focus:bg-white focus:outline-none"
                @keydown.enter="addRow"
              />
            </td>
            <td colspan="4" class="px-2 py-1 text-[11px] text-muted-foreground align-middle">
              Arquivos e roteiro você preenche na linha, depois de adicionar.
            </td>
            <td class="px-1 py-1 text-center">
              <button
                class="inline-flex items-center justify-center rounded bg-primary text-primary-foreground p-1.5 disabled:opacity-50"
                title="Adicionar linha"
                :disabled="adding"
                @click="addRow"
              >
                <Loader2 v-if="adding" class="size-3.5 animate-spin" />
                <Plus v-else class="size-3.5" />
              </button>
            </td>
          </tr>
        </tbody>
        <!-- data rows: um tbody por dia de chegada (BRT), com o cabeçalho do dia -->
        <tbody v-for="g in gruposPorDia" :key="`dia-${g.dia}`">
          <tr class="bg-muted/50">
            <td
              colspan="9"
              class="border-b px-2 py-1 text-[11px] font-medium text-muted-foreground"
              :title="g.dia ? `Criativos que chegaram em ${diaRotulo(g.dia)} (horário de Brasília)` : 'Linhas sem data de criação'"
            >{{ grupoResumo(g) }}</td>
          </tr>
          <tr v-for="r in g.rows" :key="r.id" class="align-top">
            <!-- modelo -->
            <td
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(r.id, 'modelo'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(r.id, 'modelo'),
              }"
              @click="!isEditing(r.id, 'modelo') && startEdit(r, 'modelo')"
            >
              <select
                v-if="isEditing(r.id, 'modelo')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-background outline-none rounded"
                @change="commitEdit" @blur="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option
                  v-if="editValue && !MODELO_OPTIONS.includes(editValue)"
                  :value="editValue"
                >{{ editValue }}</option>
                <option v-for="o in MODELO_OPTIONS" :key="o" :value="o" :title="MODELO_HINTS[o]">{{ o }}</option>
              </select>
              <span v-else :title="MODELO_HINTS[r.modelo]">{{ r.modelo }}</span>
            </td>
            <!-- marca -->
            <td
              class="px-2 py-1.5"
              :class="{
                'cursor-pointer': canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(r.id, 'marca'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(r.id, 'marca'),
              }"
              @click="!isEditing(r.id, 'marca') && startEdit(r, 'marca')"
            >
              <select
                v-if="isEditing(r.id, 'marca')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-background outline-none rounded"
                @change="commitEdit" @blur="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option value="">—</option>
                <option
                  v-if="editValue && !marcaValues.includes(editValue)"
                  :value="editValue"
                >{{ editValue }}</option>
                <option v-for="o in marcaOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
              <span v-else>{{ r.marca || '—' }}</span>
            </td>
            <!-- equipe -->
            <td
              class="px-2 py-1.5"
              :class="{
                'cursor-pointer': canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(r.id, 'equipe'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(r.id, 'equipe'),
              }"
              @click="!isEditing(r.id, 'equipe') && startEdit(r, 'equipe')"
            >
              <select
                v-if="isEditing(r.id, 'equipe')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-background outline-none rounded"
                @change="commitEdit" @blur="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option value="">—</option>
                <option
                  v-if="editValue && !equipeOptions.includes(editValue)"
                  :value="editValue"
                >{{ editValue }}</option>
                <option v-for="o in equipeOptions" :key="o" :value="o">{{ o }}</option>
              </select>
              <span v-else>{{ r.equipe || '—' }}</span>
            </td>
            <!-- sku -->
            <td
              class="px-2 py-1.5"
              :class="{
                'cursor-pointer': canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(r.id, 'sku'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(r.id, 'sku'),
              }"
              @click="!isEditing(r.id, 'sku') && startEdit(r, 'sku')"
            >
              <input
                v-if="isEditing(r.id, 'sku')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none font-mono"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <span v-else class="break-all">{{ r.sku || '—' }}</span>
            </td>
            <!-- roteiro: ponteiro pra aba Roteiros (o texto saiu daqui) -->
            <td class="px-2 py-1.5 text-left">
              <div class="flex flex-col items-start gap-1">
                <button
                  v-if="r.roteiro_id"
                  type="button"
                  class="inline-flex max-w-full items-center gap-1 text-primary hover:underline"
                  :title="`Abrir o briefing na aba Roteiros: ${r.roteiro_titulo || 'sem título'}`"
                  @click.stop="emit('abrir-roteiro', r.roteiro_id)"
                >
                  <NotebookPen class="size-3.5 shrink-0" />
                  <span class="truncate">{{ r.roteiro_titulo || 'sem título' }}</span>
                </button>
                <button
                  v-else-if="canEdit"
                  type="button"
                  class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] bg-background hover:bg-muted disabled:opacity-50"
                  title="Cria o roteiro já com o modelo, a marca e o SKU desta linha, e abre pra escrever"
                  :disabled="criandoRoteiro === r.id"
                  @click.stop="criarRoteiroDaLinha(r)"
                >
                  <Loader2 v-if="criandoRoteiro === r.id" class="size-3 animate-spin" />
                  <Plus v-else class="size-3" />
                  escrever roteiro
                </button>
                <span v-else class="text-muted-foreground italic">sem roteiro</span>
                <button
                  type="button"
                  class="rounded px-1 py-px text-[10px] disabled:opacity-50"
                  :class="r.tipo_conteudo === 'produto'
                    ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
                    : 'bg-muted text-muted-foreground'"
                  :disabled="!canEdit || trocandoTipo === r.id"
                  :title="r.tipo_conteudo === 'produto'
                    ? 'Produto: no Instagram entra também na grade do perfil. Clique para virar história.'
                    : 'História: no Instagram fica só na aba Reels. Clique para virar produto.'"
                  @click.stop="trocarTipo(r)"
                >{{ r.tipo_conteudo === 'produto' ? 'produto' : 'história' }}</button>
                <span
                  v-if="r.feedback"
                  class="pill-warning"
                  :title="`Recado no portal do time de criação: ${r.feedback}`"
                >
                  <MessageSquare class="size-3" /> recado
                </span>
              </div>
            </td>
            <!-- arquivos -->
            <td class="px-2 py-1.5 text-left">
              <div class="space-y-1">
                <div v-for="f in r.files" :key="f.id" class="flex items-center gap-1">
                  <button
                    type="button"
                    class="inline-flex min-w-0 items-center gap-1 text-primary hover:underline"
                    :title="`Visualizar ${f.file_name}`"
                    @click.stop="openPreview(r, f)"
                  >
                    <ImageIcon v-if="f.file_mime?.startsWith('image/')" class="size-3.5 shrink-0" />
                    <Film v-else-if="f.file_mime?.startsWith('video/')" class="size-3.5 shrink-0" />
                    <FileIcon v-else class="size-3.5 shrink-0" />
                    <span class="truncate max-w-[140px]">{{ f.file_name }}</span>
                  </button>
                  <span class="text-muted-foreground shrink-0 text-[10px]">{{ fmtSize(f.file_size) }}</span>
                  <span
                    v-if="f.enviado_em"
                    class="text-muted-foreground shrink-0 text-[10px]"
                    :title="`Enviado em ${new Date(f.enviado_em).toLocaleString('pt-BR')}`"
                  >{{ fmtDataCurta(f.enviado_em) }}</span>
                  <button
                    v-if="canEdit && !r.pushed_at"
                    class="shrink-0 rounded p-0.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                    title="Apagar arquivo"
                    @click.stop="removeFile(r, f)"
                  >
                    <X class="size-3" />
                  </button>
                </div>
                <div class="flex items-center gap-1.5">
                  <button
                    v-if="canEdit && !r.pushed_at"
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] bg-background hover:bg-muted disabled:opacity-50"
                    :disabled="uploadingId === r.id"
                    @click.stop="pickFile(r)"
                  >
                    <Loader2 v-if="uploadingId === r.id" class="size-3 animate-spin" />
                    <Upload v-else class="size-3" />
                    {{ r.files.length ? 'adicionar' : 'anexar' }}
                  </button>
                  <span
                    v-if="r.pushed_at"
                    class="pill-success"
                    :title="`Enviado pro MEGA: ${r.pushed_dest}`"
                  >
                    <CloudUpload class="size-3" /> no MEGA
                  </span>
                </div>
              </div>
            </td>
            <!-- aprovado -->
            <td class="px-2 py-1.5 text-center">
              <div v-if="isAdmin" class="inline-flex items-center gap-1">
                <button
                  class="rounded p-1 border transition-colors disabled:opacity-50"
                  :class="r.aprovado === true
                    ? 'bg-emerald-500 text-white border-emerald-500'
                    : 'text-emerald-600 bg-background hover:bg-emerald-500/10'"
                  :disabled="approvingId === r.id"
                  title="Aprovar (envia os arquivos pro MEGA)"
                  @click.stop="aprovar(r, true)"
                >
                  <Loader2 v-if="approvingId === r.id" class="size-3.5 animate-spin" />
                  <Check v-else class="size-3.5" />
                </button>
                <button
                  class="rounded p-1 border transition-colors disabled:opacity-50"
                  :class="r.aprovado === false
                    ? 'bg-red-500 text-white border-red-500'
                    : 'text-red-600 bg-background hover:bg-red-500/10'"
                  :disabled="approvingId === r.id"
                  title="Não aprovar — abre a caixa do motivo, que a agência lê no portal"
                  @click.stop="openRecusa(r)"
                >
                  <X class="size-3.5" />
                </button>
              </div>
              <span v-else-if="r.aprovado === true" class="pill-success"><Check class="size-3" /> aprovado</span>
              <span v-else-if="r.aprovado === false" class="pill-danger"><X class="size-3" /> não aprovado</span>
              <span v-else class="pill-muted">pendente</span>
            </td>
            <!-- publicação (robô de postagem — Cadastros › Redes Sociais) -->
            <td class="px-2 py-1.5 text-left">
              <div class="space-y-1">
                <div v-for="p in postagensDe(r)" :key="p.id" class="flex items-center gap-1">
                  <a
                    v-if="p.post_url"
                    :href="p.post_url"
                    target="_blank"
                    rel="noopener"
                    :class="statusPill(p.status)"
                    :title="postagemTitle(p)"
                  >
                    <span class="truncate max-w-[110px]">{{ contaLabel(p) }}</span>
                    <span class="shrink-0">{{ statusLabel(p.status) }}</span>
                    <span class="shrink-0 opacity-70">{{ postagemQuando(p) }}</span>
                    <ExternalLink class="size-3 shrink-0" />
                  </a>
                  <span v-else :class="statusPill(p.status)" :title="postagemTitle(p)">
                    <Loader2
                      v-if="p.status === 'publicando' || p.status === 'containering'"
                      class="size-3 shrink-0 animate-spin"
                    />
                    <CalendarClock
                      v-else-if="p.status === 'agendado' || p.status === 'pendente'"
                      class="size-3 shrink-0"
                    />
                    <AlertTriangle
                      v-else-if="p.status === 'falhou' || p.status === 'revisar'"
                      class="size-3 shrink-0"
                    />
                    <span class="truncate max-w-[110px]">{{ contaLabel(p) }}</span>
                    <span class="shrink-0">{{ statusLabel(p.status) }}</span>
                    <span class="shrink-0 opacity-70">{{ postagemQuando(p) }}</span>
                  </span>
                  <button
                    v-if="canEdit && podeCancelar(p)"
                    class="shrink-0 rounded p-0.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                    :title="`Cancelar a postagem em ${contaLabel(p)}`"
                    @click.stop="cancelarPostagem(p)"
                  >
                    <X class="size-3" />
                  </button>
                </div>
                <!-- O title fica no SPAN de fora: botão desabilitado não
                     dispara hover no Chrome/Safari, e o motivo é justamente o
                     que o operador precisa ler quando não dá pra publicar. -->
                <span
                  class="inline-block"
                  :title="motivoPublicar(r, canEdit) || 'Publicar agora ou agendar nas contas da marca'"
                >
                  <button
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] bg-background hover:bg-muted disabled:opacity-50"
                    :disabled="!!motivoPublicar(r, canEdit)"
                    @click.stop="openPublicar(r)"
                  >
                    <Send class="size-3" /> publicar / agendar
                  </button>
                </span>
                <!-- fila do robô: o selo diz a posição de quem furou a fila;
                     o botão põe esta linha em primeiro na marca. -->
                <div
                  v-if="r.aprovado === true && (r.fila_posicao != null || podeFurarFila(r) || filaSemMarca(r))"
                  class="flex flex-wrap items-center gap-1"
                >
                  <span
                    v-if="r.fila_posicao != null"
                    class="pill-info whitespace-nowrap"
                    title="Furou a fila do robô: sai antes dos vídeos que estão pela data"
                  >
                    #{{ r.fila_posicao }} na fila
                    <button
                      v-if="canEdit"
                      type="button"
                      class="-mr-1 rounded-full p-0.5 hover:bg-primary/20 disabled:opacity-50"
                      title="Tirar da frente da fila — volta pra ordem por data"
                      :disabled="filaSaving"
                      @click.stop="tirarDaFilaLinha(r)"
                    >
                      <X class="size-3" />
                    </button>
                  </span>
                  <button
                    v-if="podeFurarFila(r) && r.fila_posicao !== 1"
                    type="button"
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] bg-background hover:bg-muted disabled:opacity-50"
                    title="Põe este vídeo em primeiro na fila do robô da marca — ele sai antes dos mais novos. Na Shopee não: lá o robô sorteia e ignora a prioridade."
                    :disabled="filaSaving"
                    @click.stop="frenteDaFila(r)"
                  >
                    ⤒ frente da fila
                  </button>
                  <span
                    v-else-if="filaSemMarca(r)"
                    class="text-[11px] text-muted-foreground"
                    title="O robô só enxerga linha ligada a Cadastros › Marcas. Reescolha a marca na célula pra ligar."
                  >fila: reescolha a marca</span>
                </div>
              </div>
            </td>
            <!-- ações -->
            <td class="px-1 py-1.5 text-center">
              <button
                v-if="canEdit && (!r.pushed_at || isAdmin)"
                class="p-1 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded"
                title="Excluir linha"
                @click.stop="remove(r)"
              >
                <Trash2 class="size-3.5" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- fila do robô: a ordem em que ele vai postar os vídeos da marca -->
    <div v-else class="space-y-2">
      <p class="text-xs text-muted-foreground">
        Ordem em que o robô posta os vídeos aprovados<template v-if="filaMarcaNome"> de <b class="text-foreground">{{ filaMarcaNome }}</b></template>.
        Sem mexer, sai o mais recente primeiro. Arraste pelo <span class="font-mono">⠿</span> (ou use
        <ChevronUp class="inline size-3" />/<ChevronDown class="inline size-3" />) pra pôr um vídeo na frente
        — o que você move e os de cima dele ficam fixos; os de baixo continuam pela data. Cada conta pula
        o que já saiu nela, e o robô pula o vídeo com aviso em vermelho e segue pro próximo.
      </p>
      <div class="rounded border-[0.75px] overflow-auto max-h-[calc(100vh-300px)]">
        <table class="tabela-padrao w-full border-collapse">
          <thead class="sticky top-0 z-10">
            <tr>
              <th class="px-2 py-2 w-20"></th>
              <th class="px-2 py-2 w-10">#</th>
              <th class="px-2 py-2 min-w-[140px]">Criativo</th>
              <th class="px-2 py-2 min-w-[240px]">Vídeo · falta sair em</th>
              <th
                class="px-2 py-2 w-28"
                title="Dia em que a linha foi criada — é por ele que o robô ordena quem não furou a fila (o mais recente primeiro). O dia em que cada vídeo chegou fica ao lado do nome do arquivo."
              >Criado</th>
              <th class="text-center px-2 py-2 w-28">Prioridade</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!filaMarcaId">
              <td colspan="6" class="text-center py-6 text-muted-foreground">
                {{ marcas.length ? 'Escolha a marca pra ver a fila.' : 'Não deu pra carregar as marcas (Cadastros › Marcas).' }}
              </td>
            </tr>
            <tr v-else-if="filaLoading && !fila.length">
              <td colspan="6" class="text-center py-6 text-muted-foreground">
                <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
              </td>
            </tr>
            <tr v-else-if="filaErro">
              <td colspan="6" class="text-center py-6 text-destructive">
                Erro ao carregar a fila: {{ filaErro }}
              </td>
            </tr>
            <tr v-else-if="!fila.length">
              <td colspan="6" class="text-center py-6 text-muted-foreground">
                Nenhum vídeo aprovado esperando pra sair nas contas dessa marca.
              </td>
            </tr>
            <template v-else>
              <tr
                v-for="(e, i) in fila"
                :key="e.creative_id"
                class="align-top"
                :class="[filaDropClass(i), { 'opacity-50': arrastando === i }]"
                :draggable="canEdit && !filaSaving"
                @dragstart="onFilaDragStart(i, $event)"
                @dragover="onFilaDragOver(i, $event)"
                @drop.prevent="onFilaDrop(i)"
                @dragend="onFilaDragEnd"
              >
                <!-- alça + ↑/↓ (teclado e celular, onde o arraste nativo não vai) -->
                <td class="px-1 py-1.5">
                  <div class="flex items-center gap-0.5">
                    <span
                      class="select-none px-1 font-mono text-base leading-none text-muted-foreground"
                      :class="canEdit ? 'cursor-grab active:cursor-grabbing' : 'opacity-40'"
                      :title="canEdit ? 'Arraste pra mudar a ordem' : 'Você não tem permissão de edição em Criativos.'"
                      aria-hidden="true"
                    >⠿</span>
                    <template v-if="canEdit">
                      <button
                        type="button"
                        class="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
                        title="Subir uma posição"
                        :aria-label="`Subir ${e.modelo} uma posição`"
                        :disabled="filaSaving || i === 0"
                        @click.stop="moverFila(i, i - 1)"
                      >
                        <ChevronUp class="size-3.5" />
                      </button>
                      <button
                        type="button"
                        class="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
                        title="Descer uma posição"
                        :aria-label="`Descer ${e.modelo} uma posição`"
                        :disabled="filaSaving || i === fila.length - 1"
                        @click.stop="moverFila(i, i + 1)"
                      >
                        <ChevronDown class="size-3.5" />
                      </button>
                    </template>
                  </div>
                </td>
                <td class="px-2 py-1.5 tabular-nums">{{ i + 1 }}</td>
                <td class="px-2 py-1.5">
                  <div>{{ e.modelo }}</div>
                  <div>
                    <span v-if="e.sku">{{ e.sku }}</span>
                    <span v-if="e.sku && e.equipe"> · </span>
                    <span v-if="e.equipe">{{ e.equipe }}</span>
                  </div>
                </td>
                <td class="px-2 py-1.5 text-left">
                  <div class="space-y-1.5">
                    <div v-for="a in e.arquivos" :key="a.file_id" class="space-y-0.5">
                      <div class="flex items-center gap-1">
                        <Film class="size-3.5 shrink-0 text-muted-foreground" />
                        <span class="truncate max-w-[220px]" :title="a.file_name">{{ a.file_name }}</span>
                        <span
                          v-if="a.enviado_em"
                          class="shrink-0 text-[10px] text-muted-foreground tabular-nums"
                          :title="`Vídeo chegou em ${fmtBrtLongo(a.enviado_em)}`"
                        >chegou {{ fmtBrtCurto(a.enviado_em) }}</span>
                      </div>
                      <div
                        v-if="a.bloqueado"
                        class="flex items-center gap-1 text-[11px] text-destructive"
                      >
                        <AlertTriangle class="size-3 shrink-0" />
                        <span>{{ bloqueioRotulo(a.bloqueado) }}</span>
                      </div>
                      <div class="flex flex-wrap gap-1">
                        <span
                          v-for="c in a.pendente_em"
                          :key="c.rede_id"
                          class="pill-muted"
                          :title="c.sorteio
                            ? `Ainda não saiu em ${plataformaLabel(c.plataforma)} ${contaLabel(c)} — lá o robô sorteia o vídeo (sem vez na fila)`
                            : `Ainda não saiu em ${plataformaLabel(c.plataforma)} ${contaLabel(c)}`"
                        >
                          <span class="shrink-0">{{ plataformaLabel(c.plataforma) }}</span>
                          <span class="truncate max-w-[110px]">{{ contaLabel(c) }}</span>
                          <span v-if="c.sorteio" class="shrink-0 text-[10px] opacity-70">· sorteio</span>
                        </span>
                      </div>
                    </div>
                  </div>
                </td>
                <td class="px-2 py-1.5" :title="fmtBrtLongo(e.created_at)">
                  {{ fmtBrtCurto(e.created_at) }}
                </td>
                <td class="px-2 py-1.5 text-center">
                  <span
                    v-if="e.fila_posicao != null"
                    class="pill-info whitespace-nowrap"
                    :title="`Furou a fila (#${e.fila_posicao}): sai antes dos que estão pela data`"
                  >
                    furou a fila
                    <button
                      v-if="canEdit"
                      type="button"
                      class="-mr-1 rounded-full p-0.5 hover:bg-primary/20 disabled:opacity-50"
                      title="Tirar da frente da fila — volta pra ordem por data"
                      :disabled="filaSaving"
                      @click.stop="tirarDaFilaEntrada(e)"
                    >
                      <X class="size-3" />
                    </button>
                  </span>
                  <span v-else class="text-muted-foreground" title="Sem prioridade: sai pela data, do mais recente pro mais antigo">pela data</span>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>

    <p v-if="statusFilter !== 'fila'" class="text-xs text-muted-foreground">
      Clique numa célula pra editar (Enter salva, Esc cancela). O roteiro é escrito
      na aba Roteiros — "escrever roteiro" cria um já com a marca e o SKU da linha.
      Dá pra anexar vários
      arquivos por linha; clique no nome pra visualizar a imagem ou o vídeo (com opção
      de baixar). Ao aprovar (<Check class="size-3 inline text-emerald-600" />), todos os
      arquivos sobem pra pasta do produto no MEGA — o produto é achado pelo SKU na
      grade da tela Vendas. Depois de aprovado, "publicar / agendar"
      (<Send class="size-3 inline text-muted-foreground" />) manda o arquivo pras
      contas da marca em Cadastros › Marketing › Marcas x redes sociais — quem publica é o robô no
      servidor, na hora marcada (BRT). Sozinho, o robô posta o aprovado mais recente
      primeiro; "⤒ frente da fila" põe um vídeo mais antigo antes dos outros, e a
      ordem inteira (com arrastar) fica em "fila do robô", no filtro. As linhas vêm
      agrupadas pelo dia em que chegaram, as mais novas em cima — use "de"/"até" pra contar
      os vídeos de um período, e a equipe (no seletor ou clicando no contador) pra ver só os de uma equipe.
    </p>

    <!-- recusa com motivo -->
    <div
      v-if="recusa"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      @click.self="closeRecusa"
    >
      <div class="w-full max-w-md rounded-lg border border-border bg-card shadow-xl">
        <div class="flex items-center gap-2 border-b px-4 py-3">
          <MessageSquare class="size-4 shrink-0 text-red-600" />
          <span class="text-sm font-medium">Não aprovar</span>
          <button class="btn btn-sm btn-ghost ml-auto px-1.5" title="Fechar (Esc)" @click="closeRecusa">
            <X class="size-4" />
          </button>
        </div>
        <div class="space-y-2 px-4 py-4">
          <p class="text-xs text-muted-foreground">
            <b class="text-foreground">{{ recusa.modelo }}</b>
            <span v-if="recusa.sku" class="font-mono"> · {{ recusa.sku }}</span>
          </p>
          <textarea
            v-model="recusaTexto"
            rows="4"
            autofocus
            class="w-full resize-y rounded-md border bg-background px-2.5 py-2 text-xs leading-relaxed outline-none focus:ring-2 focus:ring-ring"
            placeholder="Por que voltou? Ex.: áudio estourado nos 3s finais; falta o SKU na tela."
          />
          <p class="text-[11px] text-muted-foreground">
            Esse texto aparece no portal do time de criação, junto do criativo. Sem
            ele a agência regrava adivinhando.
          </p>
        </div>
        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
          <button class="btn btn-sm btn-ghost" @click="closeRecusa">cancelar</button>
          <button class="btn btn-sm btn-destructive gap-1" @click="confirmarRecusa">
            <X class="size-3.5" /> não aprovar
          </button>
        </div>
      </div>
    </div>

    <!-- preview modal -->
    <div
      v-if="preview"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
      @click.self="closePreview"
    >
      <div class="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-lg border border-border bg-card shadow-xl">
        <div class="flex items-center gap-2 border-b px-3 py-2">
          <ImageIcon v-if="previewIsImage" class="size-4 shrink-0 text-muted-foreground" />
          <Film v-else-if="previewIsVideo" class="size-4 shrink-0 text-muted-foreground" />
          <FileIcon v-else class="size-4 shrink-0 text-muted-foreground" />
          <span class="truncate text-sm font-medium">{{ preview.file.file_name }}</span>
          <span class="shrink-0 text-xs text-muted-foreground">{{ fmtSize(preview.file.file_size) }}</span>
          <div class="ml-auto flex shrink-0 items-center gap-1.5">
            <a
              :href="fileUrl(preview.row, preview.file, true)"
              class="btn btn-sm gap-1"
            >
              <Download class="size-3.5" /> baixar
            </a>
            <button class="btn btn-sm btn-ghost px-1.5" title="Fechar (Esc)" @click="closePreview">
              <X class="size-4" />
            </button>
          </div>
        </div>
        <div class="flex min-h-[200px] flex-1 items-center justify-center overflow-auto bg-black/40 p-2">
          <img
            v-if="previewIsImage"
            :src="fileUrl(preview.row, preview.file)"
            :alt="preview.file.file_name"
            class="max-h-[75vh] max-w-full object-contain"
          />
          <video
            v-else-if="previewIsVideo"
            :src="fileUrl(preview.row, preview.file)"
            controls
            autoplay
            class="max-h-[75vh] max-w-full"
          />
          <div v-else class="p-8 text-center text-sm text-muted-foreground">
            Não dá pra visualizar esse tipo de arquivo aqui — use o botão baixar.
          </div>
        </div>
      </div>
    </div>

    <!-- modal Publicar / Agendar -->
    <div
      v-if="pub"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      @click.self="closePublicar"
    >
      <div class="flex max-h-full w-full max-w-2xl flex-col overflow-hidden rounded-lg border border-border bg-card shadow-xl">
        <div class="flex items-center gap-2 border-b px-3 py-2">
          <Send class="size-4 shrink-0 text-muted-foreground" />
          <span class="truncate text-sm font-medium">
            Publicar / agendar — {{ pub.modelo }}<span v-if="pub.sku" class="text-muted-foreground"> · {{ pub.sku }}</span>
          </span>
          <button class="btn btn-sm btn-ghost ml-auto px-1.5" title="Fechar (Esc)" @click="closePublicar">
            <X class="size-4" />
          </button>
        </div>

        <div class="flex-1 space-y-3 overflow-auto p-3 text-xs">
          <!-- modo seco: o robô registra tudo e NÃO chama a Meta -->
          <p
            v-if="pubCommit === false"
            class="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-amber-700 dark:text-amber-400"
          >
            <AlertTriangle class="mr-1 inline size-3.5" />
            Modo seco ligado no servidor: o robô vai registrar a postagem e <strong>não publica</strong> nas redes.
          </p>
          <p v-else-if="pubCommit === null" class="text-[11px] text-muted-foreground">
            Se o robô estiver em modo seco no servidor, a postagem fica só registrada e nada vai ao ar.
          </p>

          <!-- arquivo -->
          <div>
            <div class="mb-1 font-medium">Arquivo</div>
            <div v-if="pubFiles.length > 1" class="space-y-1">
              <label v-for="f in pubFiles" :key="f.id" class="flex cursor-pointer items-center gap-1.5">
                <input class="accent-primary" v-model="pubFileId" type="radio" :value="f.id" @change="loadContas" />
                <Film v-if="f.file_mime?.startsWith('video/')" class="size-3.5 shrink-0 text-muted-foreground" />
                <ImageIcon v-else-if="f.file_mime?.startsWith('image/')" class="size-3.5 shrink-0 text-muted-foreground" />
                <FileIcon v-else class="size-3.5 shrink-0 text-muted-foreground" />
                <span class="truncate">{{ f.file_name }}</span>
                <span class="shrink-0 text-muted-foreground">{{ fmtSize(f.file_size) }}</span>
              </label>
            </div>
            <div v-else-if="pubFiles.length" class="flex items-center gap-1.5">
              <Film v-if="pubFiles[0].file_mime?.startsWith('video/')" class="size-3.5 shrink-0 text-muted-foreground" />
              <ImageIcon v-else-if="pubFiles[0].file_mime?.startsWith('image/')" class="size-3.5 shrink-0 text-muted-foreground" />
              <FileIcon v-else class="size-3.5 shrink-0 text-muted-foreground" />
              <span class="truncate">{{ pubFiles[0].file_name }}</span>
              <span class="shrink-0 text-muted-foreground">{{ fmtSize(pubFiles[0].file_size) }}</span>
            </div>
          </div>

          <!-- marca (manda nas contas oferecidas) -->
          <div>
            <div class="mb-1 font-medium">Marca</div>
            <span v-if="pub.marca_id && pubMarcaNome" class="pill-muted">{{ pubMarcaNome }}</span>
            <select
              v-else
              v-model="pubMarcaId"
              class="h-8 w-full max-w-xs rounded-md border bg-background px-2 text-xs outline-none focus:ring-2 focus:ring-ring"
              @change="loadContas"
            >
              <option value="">escolha a marca…</option>
              <option v-for="m in marcas" :key="m.id" :value="m.id">{{ m.nome || m.slug }}</option>
            </select>
            <p class="mt-1 text-[11px] text-muted-foreground">
              As contas abaixo são as dessa marca em Cadastros › Marketing › Marcas x redes sociais.
            </p>
          </div>

          <!-- contas -->
          <div>
            <div class="mb-1 font-medium">Contas</div>
            <div v-if="pubContasLoading" class="text-muted-foreground">
              <Loader2 class="inline size-3 animate-spin" /> carregando contas…
            </div>
            <div v-else-if="!pubContas.length" class="text-muted-foreground">
              Nenhuma conta cadastrada pra essa marca.
            </div>
            <div v-else class="space-y-1">
              <label
                v-for="c in pubContas"
                :key="c.id"
                class="flex items-center gap-1.5"
                :class="c.pode_postar ? 'cursor-pointer' : 'opacity-60'"
              >
                <input
                  type="checkbox" class="accent-primary"
                  :disabled="!c.pode_postar"
                  :checked="pubSel.includes(c.id)"
                  @change="toggleConta(c)"
                />
                <span class="shrink-0 text-muted-foreground">{{ plataformaLabel(c.plataforma) }}</span>
                <span class="truncate">{{ contaLabel(c) }}</span>
                <!-- M-719: o motivo (com "Cadastros › Marketing › Marcas x redes sociais") quebra a linha
                     dentro da pílula, em vez de empurrar o @conta para fora da janela. -->
                <span v-if="!c.pode_postar" class="pill-muted min-w-0 rounded-md">{{ motivoConta(c.motivo) }}</span>
              </label>
            </div>
          </div>

          <!-- legenda -->
          <div>
            <div class="mb-1 flex items-center gap-2 font-medium">
              Legenda
              <Loader2 v-if="pubLegendaLoading" class="size-3 shrink-0 animate-spin text-muted-foreground" />
              <span
                class="ml-auto truncate font-normal"
                :class="pubLegenda.length > pubLegendaMax ? 'text-destructive' : 'text-muted-foreground'"
              >{{ pubLegendaRotulo }}</span>
            </div>
            <textarea
              :value="pubLegenda"
              rows="5"
              :maxlength="pubLegendaMax"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-xs leading-snug outline-none focus:ring-2 focus:ring-ring"
              placeholder="Texto que vai junto do post…"
              @input="onLegendaInput"
            />
            <p
              v-if="pubSemLegenda && !pubLegendaLoading"
              class="mt-1 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-amber-700 dark:text-amber-400"
            >
              <AlertTriangle class="mr-1 inline size-3.5" />
              Esse post vai sair <strong>sem legenda</strong> — e legenda não dá pra acrescentar
              depois que o post está no ar. Escreva aqui, ou cadastre o padrão da marca.
            </p>
            <p v-else class="mt-1 text-[11px] text-muted-foreground">
              Texto já pronto: é exatamente isso que vai pro post. Editar aqui vale só pra esta
              postagem — o padrão fica em Cadastros › Marcas.
            </p>
            <!-- Sem o v-else-if de propósito: quando a consulta falha o campo
                 fica vazio, então o aviso âmbar de cima aparece e este aqui é o
                 que explica POR QUE não veio nada. -->
            <p v-if="pubLegendaErro" class="mt-1 text-[11px] text-muted-foreground">
              Não deu pra consultar a legenda padrão (servidor desatualizado ou sem permissão) —
              escreva a legenda à mão.
            </p>
            <!-- Shopee Vídeo: a biblioteca sai curta (até 150, sem WhatsApp) só nela. -->
            <p v-if="pubTemShopee && pubLegendaOrigem !== 'manual'" class="mt-1 text-[11px] text-muted-foreground">
              Na Shopee sai a versão curta (até {{ LEGENDA_MAX_SHOPEE }} caracteres, sem WhatsApp/@/link), com o
              selo de conteúdo feito por IA e o anúncio avulso do aparelho na conta<template v-if="pubLegendaShopee">:
                <span class="whitespace-pre-line text-foreground">«{{ pubLegendaShopee }}»</span></template>.
            </p>
            <p v-else-if="pubTemShopee" class="mt-1 text-[11px] text-amber-700 dark:text-amber-400">
              Com a Shopee marcada, o texto escrito à mão vai igual pra todas as contas — até
              {{ LEGENDA_MAX_SHOPEE }} caracteres.
            </p>
          </div>

          <!-- quando -->
          <div>
            <div class="mb-1 font-medium">Quando</div>
            <label class="flex cursor-pointer items-center gap-1.5">
              <input class="accent-primary" v-model="pubQuando" type="radio" value="agora" />
              publicar agora (no próximo ciclo do robô)
            </label>
            <label class="mt-1 flex cursor-pointer flex-wrap items-center gap-1.5">
              <input class="accent-primary" v-model="pubQuando" type="radio" value="agendar" />
              agendar para
              <input
                v-model="pubDataHora"
                type="datetime-local"
                :disabled="pubQuando !== 'agendar'"
                class="h-7 rounded-md border bg-background px-1.5 text-xs outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
              />
              <span class="text-muted-foreground">horário de Brasília</span>
            </label>
          </div>

          <!-- opções da plataforma -->
          <label v-if="pubTemInstagram" class="flex cursor-pointer items-center gap-1.5">
            <input class="accent-primary" v-model="pubShareToFeed" type="checkbox" />
            mostrar o Reel também no feed do Instagram
          </label>

          <p
            v-if="pubErr"
            class="rounded border border-red-500/30 bg-red-500/10 px-2 py-1.5 text-red-700 dark:text-red-400"
          >{{ pubErr }}</p>
        </div>

        <div class="flex items-center gap-2 border-t px-3 py-2">
          <span class="text-[11px] text-muted-foreground">
            {{ pubSel.length }} de {{ pubContas.length }} conta(s) marcada(s)
          </span>
          <button class="btn btn-sm ml-auto" @click="closePublicar">cancelar</button>
          <button
            class="btn btn-sm btn-primary gap-1"
            :disabled="pubSaving || !pubSel.length"
            @click="salvarPostagem"
          >
            <Loader2 v-if="pubSaving" class="size-3.5 animate-spin" />
            <CalendarClock v-else-if="pubQuando === 'agendar'" class="size-3.5" />
            <Send v-else class="size-3.5" />
            {{ pubQuando === 'agendar' ? 'agendar' : 'publicar' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
