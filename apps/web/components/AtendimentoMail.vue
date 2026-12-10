<script setup lang="ts">
import { ChevronDown, Download, Folder, MessageSquare, Paperclip, RefreshCw, Search, Send, ShieldAlert, ShieldCheck, Trash2, X } from 'lucide-vue-next'
import { plataformaInfo, type ResumoLoja } from '~/components/AtendimentoPlataforma.vue'
import { useSelecaoLote, type RespostaLote } from '~/composables/useSelecaoLote'
import type { ContagensDeConversa } from '~/components/AtendimentoMailFilas.vue'
import type { MailAttachment } from '~/lib/mailHtml'
import type { ComposeAction, ComposeSource } from '~/lib/mailCompose'

type Mailbox = { id: string; label: string; address: string; aliases: string[]; state: string; send_enabled: boolean; can_send: boolean; last_sync_at: string | null; so_leitura?: boolean; leitura_filtrada?: boolean; pode_responder?: boolean; pode_compor?: boolean; pode_operar?: boolean; pode_gerenciar?: boolean }
type Summary = { id: string; subject: string; from_address: string; from_name: string; received_at: string; direction: string; folder: string; has_attachments: boolean; store?: StoreBadge; folder_id?: string; subject_hidden?: boolean; conversation_id?: string | null }
// Folders and store badges ("Caixas", 09/10/2026 — the owner: "bring the store
// name here too; keep it separate and looking like Tuta"). routers/mail_caixa.py:
// GET …/pastas = the folders (Tuta order, Portuguese names) and the stores of
// the mailbox, with counts; GET …/lista = a page of summaries with the folder
// and the store badge (never the body; a security email comes without its
// subject), filtered by folder and store. Both read a light index of the
// encrypted content. Without those routes (older API: 404/405) and with no
// filter chosen, the list falls back to …/messages. A server error does NOT
// fall back: the plain list shows a security email's subject, which the
// folder/store view never does — the error shows instead.
// `conversa_id` (13/10/2026): the email conversation the bridge put this email
// in (only for whoever sees /atendimento, within the team scope). Email no
// longer shows in the chat inbox ("Caixa"): opening it goes to that email
// conversation inside this tab (link to an order, pick the store, reply).
type StoreBadge = { tipo: string; rotulo: string; plataforma: string | null; loja?: string | null; chave?: string; provavel?: boolean }
type FolderItem = { id: string | null; nome: string; caminho: string | null; tipo: string; quantidade: number; total: number }
type StoreItem = StoreBadge & { chave: string; quantidade: number; total: number }
type IndexItem = { id: string; recebido_em: string; direcao: string; tem_anexos: boolean; ponte: string | null; conversa_id?: string | null; de: string | null; de_nome: string | null; assunto: string | null; assunto_oculto: boolean; pasta: { id: string; nome: string; tipo: string }; selo: StoreBadge }
type Outbox = { id: string; status: string; text: string; to: string; from_address: string; created_at: string; error_code: string | null; pode_conferir?: boolean }
type Detail = Summary & { text: string; html?: string | null; to: string[]; cc: string[]; reply_to: string | null; attachments: MailAttachment[]; reply: { to: string; from_address: string | null; allowed_from_addresses?: string[]; can_reply: boolean; send_ready: boolean }; outbox: Outbox[] }

// `canReadQueues` (04/11/2026, `atendimento_email_aba`) = vê todas as Filas, as
// pastas e a saúde, recortadas pelas lojas dela na API, sem nenhuma ação.
// `canOperate` = the person operates /atendimento (`atendimento_mexe`): sees the
// Atendimento queues ("Filas", AtendimentoMailFilas). `canView` (13/10/2026) =
// the person sees /atendimento (read-only included): email left the chat inbox,
// so whoever read the email conversations there sees the conversation queues
// here (site tickets, waiting for a reply) — only those. `stores` = the stores
// of the /atendimento summary, to pick one for an email without store.
// `waiting` (13/10/2026) = email conversations waiting for a reply (GET
// /api/atendimento/email/contagens, read by the page): initial section only.
// The badge uses conversationCounts.nao_lidas; reading never closes a ticket.
// `paused` = the page shows an email conversation over this component (kept
// mounted, hidden): no background refresh while nobody sees it.
// `refreshTick` = goes up on every 30 s poll of the page (the number of the
// E-mail tab): the conversation queues follow it (AtendimentoMailFilas `tique`).
// `rememberedSection` (v-model) = the section the person clicked earlier in
// this visit to /atendimento: the page keeps it, since this component mounts
// again every time the E-mail tab opens.
type Section = 'mailboxes' | 'queues' | 'admin'
const props = withDefaults(defineProps<{ isAdmin: boolean; isRoleAdmin?: boolean; canOperate?: boolean; canReadQueues?: boolean; canManageQueues?: boolean; canView?: boolean; stores?: ResumoLoja[]; waiting?: number; waitingReady?: boolean; conversationCounts?: ContagensDeConversa | null; refreshConversationCounts?: () => Promise<void>; paused?: boolean; refreshTick?: number; rememberedSection?: '' | Section }>(), { waitingReady: true })
const unreadCount = computed(() => props.conversationCounts?.nao_lidas?.total || 0)
const emit = defineEmits<{ (e: 'openConversation', id: string): void; (e: 'update:rememberedSection', value: Section): void }>()
const { api, url } = useApi()
const mailboxes = ref<Mailbox[]>([])
const mailboxId = ref('')
const mailbox = computed(() => mailboxes.value.find((item) => item.id === mailboxId.value))
// "Quem mais vê" (09/10/2026): the API marks a mailbox the person only READS
// (`so_leitura`): no reply, no resolve, no settings, no token.
const readOnly = computed(() => mailbox.value?.so_leitura === true)
// Operação exige a concessão nova além das capacidades da caixa.
// A concessão antiga de leitura continua sem permitir qualquer alteração.
const canAnswer = computed(() => !readOnly.value || (mailbox.value?.pode_operar === true && mailbox.value?.pode_responder === true))
const canCompose = computed(() => !readOnly.value || (mailbox.value?.pode_operar === true && mailbox.value?.pode_compor === true))
const messages = ref<Summary[]>([])
const detail = ref<Detail | null>(null)
const loading = ref(false)
const sending = ref(false)
const deleting = ref(false)
const deleteTarget = ref<{ id: string; mailbox: string; assunto: string } | null>(null)
const deleteReason = ref('')
const notice = ref('')
const error = ref('')
const more = ref(false)
const draft = ref('')
const fromAddress = ref('')
const draftRequestId = ref('')
const composer = ref<{ open: (action: ComposeAction, source: ComposeSource | null, text?: string, from?: string) => Promise<void>; composeAllowed: boolean } | null>(null)
const composerActive = ref(false)
const showSetup = ref(false)
const setupBusy = ref(false)
const setup = reactive({ label: '', address: '', aliases: '' })
const newAgentToken = ref('')
const newMailboxId = ref('')
let listGeneration = 0
let detailGeneration = 0
// Folders/stores of the selected mailbox (empty = routes unavailable: no column).
const folders = ref<FolderItem[]>([])
const mailStores = ref<StoreItem[]>([])
const folderId = ref<string | null>(null)
// M-732 (Harry 10/12/2026, Prévia 139): o filtro da linha — Plataforma (uma ou várias) e Conta (uma
// ou várias, com "Buscar conta…", "Marcar todas · Limpar" e o símbolo + nome + quantidade). Vão ao
// servidor como as CONTAS escolhidas (`?loja=a&loja=b`, routers/mail_caixa.py): a plataforma vira
// as contas dela. A lista e os números das pastas mostram só o que essas contas receberam.
// Substitui a lista CONTAS embaixo das pastas (o dono: "exclua a visualização de contas embaixo das
// pastas") e o seletor de conta da tela estreita.
const plataformasEscolhidas = ref<string[]>([])
const contasEscolhidas = ref<string[]>([])
const buscaConta = ref('')
const menuFiltro = ref<'' | 'plataforma' | 'conta'>('')
const searchInput = ref('')
const searchTerm = ref('')
const accessVersion = ref<string | null>(null)
const nextCursor = ref<string | null>(null)
const listSource = ref<'index' | 'plain'>('plain')
// Emails the index still has to sort (the worker job catches up in ~1 min).
const organizing = ref(0)
type InventarioTuta = { total: number; pendentes: number }
const inventarioTuta = ref<InventarioTuta | null>(null)
// The list entry of the open message: its store badge and folder for the header.
const openedSummary = ref<Summary | null>(null)
let foldersGeneration = 0
const POLL_MS = 5_000
const METADATA_MS = 30_000
const READ_OPTIONS = { timeout: 15_000, retry: 0 }
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
let mounted = false
let lastMailboxesAt = 0
let lastFoldersAt = 0
let lastDetailAt = 0
let paginated = false
let selectionEpoch = 0
let mailboxRequest: Promise<void> | null = null
let folderRequest: { key: string; promise: Promise<void> } | null = null
let listRequest: { key: string; append: boolean; promise: Promise<void> } | null = null
let refreshRequest: Promise<void> | null = null
let manualRefreshRequested = false
const currentFolder = computed(() => folders.value.find((item) => item.id === folderId.value) || null)
// As contas da caixa (as lojas com plataforma; "sem loja", "segurança" e "privado" não são conta).
const contasDaCaixa = computed(() => mailStores.value.filter((item) => !!item.plataforma))
const nomeDaConta = (item: StoreBadge) => item.loja || item.rotulo
const plataformasDaCaixa = computed(() => {
  const soma = new Map<string, number>()
  for (const item of contasDaCaixa.value) soma.set(item.plataforma!, (soma.get(item.plataforma!) ?? 0) + (Number(item.quantidade) || 0))
  return [...soma].map(([codigo, quantidade]) => ({ codigo, nome: plataformaInfo(codigo).nome, quantidade }))
    .sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR'))
})
// A lista do menu Conta: só as das plataformas escolhidas, e a busca pelo nome.
const contasNoMenu = computed(() => {
  const plats = new Set(plataformasEscolhidas.value)
  const termo = buscaConta.value.trim().toLocaleLowerCase('pt-BR')
  return contasDaCaixa.value.filter((item) => (!plats.size || plats.has(item.plataforma!)) && (!termo || nomeDaConta(item).toLocaleLowerCase('pt-BR').includes(termo)))
})
// O que vai ao servidor: as contas marcadas; sem nenhuma marcada, todas as das plataformas escolhidas.
const lojasDoFiltro = computed<string[]>(() => {
  if (contasEscolhidas.value.length) return [...contasEscolhidas.value].sort()
  if (!plataformasEscolhidas.value.length) return []
  const plats = new Set(plataformasEscolhidas.value)
  return contasDaCaixa.value.filter((item) => plats.has(item.plataforma!)).map((item) => item.chave).sort()
})
const filtrando = computed(() => lojasDoFiltro.value.length > 0)
// Sections (08/10/2026): "Caixas" is this screen, unchanged; "Filas" is the
// Atendimento layer on top of it (emails without store/link, suspicious,
// summaries, sends to review). Whoever is neither a mailbox owner nor an admin
// lands on "Filas" when they can see it.
// Who sees "Filas": whoever operates Atendimento (every queue) and whoever only
// reads it (the conversation queues only — AtendimentoMailFilas `podeMexer`).
const seesQueues = computed(() => !!props.canOperate || !!props.canView)
const canAdminister = computed(() => props.isAdmin && !!props.canOperate)
// A Administração (lista de usuários do e-mail): qualquer admin (12/11/2026,
// "habilite o user harry potter"). `isAdmin` aqui é admin E quem mexe; o papel
// de admin puro vem em `isRoleAdmin`.
const canAdministerUsers = computed(() => props.isAdmin || !!props.isRoleAdmin)
// Email waiting for a reply when the tab opens (13/10/2026 — it no longer
// counts in the Caixa Humano): the tab opens on "Filas", admins and mailbox
// owners included. Decided ONCE, when the tab opens (this component mounts
// with it): the number changing later never moves someone working in
// "Caixas", and a section clicked earlier in this visit wins (the page keeps
// it across tab switches) — whoever picked "Caixas" keeps landing there.
const initialSectionResolved = ref(props.waitingReady !== false)
const chosenSection = ref<'' | Section>(props.rememberedSection || (initialSectionResolved.value && seesQueues.value && (props.waiting ?? 0) > 0 ? 'queues' : ''))
function chooseSection(value: Section) {
  if (sending.value || deleting.value || composerActive.value || resolving.value || (value === 'admin' && !canAdministerUsers.value)) return
  chosenSection.value = value
  emit('update:rememberedSection', value)
}
// M-732: saem as subabas — a aba E-mail é só a visão das caixas (e só para administrador).
const section = computed<Section | 'loading'>(() => 'mailboxes')
watch(() => props.waitingReady, (ready) => {
  if (!ready || initialSectionResolved.value) return
  // Só decide o destino inicial; uma seção escolhida pela pessoa ou lembrada
  // da visita continua aberta quando a contagem chega mais tarde.
  if (!chosenSection.value && seesQueues.value && (props.waiting ?? 0) > 0) chosenSection.value = 'queues'
  initialSectionResolved.value = true
  if (mounted && !disposed && (!props.isAdmin || !chosenSection.value)) void loadMailboxes()
})
// "Configurar": aliases and the Atendimento settings of the selected mailbox
// (AtendimentoMailConfigurar) — admins who operate Atendimento only.
const configuring = ref(false)
const resolving = ref('')

const pending = computed(() => detail.value?.outbox.some((job) => ['queued', 'leased', 'uncertain'].includes(job.status)) ?? false)
const canReply = computed(() => !deleting.value && canAnswer.value && detail.value?.reply.can_reply && detail.value.reply.send_ready && !pending.value && replyAddresses.value.includes(fromAddress.value))
const canManageMessages = computed(() => (canAdminister.value && !readOnly.value) || mailbox.value?.pode_gerenciar === true)
const canDelete = computed(() => canManageMessages.value && !!detail.value && !sending.value && !deleting.value && !resolving.value && !pending.value)
// Uma caixa filtrada não revela os aliases das outras lojas. Quem já podia
// responder continua com o remetente deste e-mail autorizado no detalhe.
// The message detail applies strict sender and company mailbox rules. With an
// older API, offer only its suggested sender instead of every mailbox alias.
const replyAddresses = computed(() => detail.value?.reply.allowed_from_addresses ?? (detail.value?.reply.from_address ? [detail.value.reply.from_address] : []))
const states: Record<string, string> = { online: 'Conectada', offline: 'Mac desconectado', login_required: 'Faça login no Mac', error: 'Conexão precisa de atenção' }
const statuses: Record<string, string> = { queued: 'Na fila do Mac', leased: 'Envio em andamento', sent: 'Aceita pelo serviço de e-mail', failed: 'Não enviada', uncertain: 'Precisa conferir no Tuta — não reenviada' }

// The refusal (HTTP detail.code) or a failed job's error_code, in plain Portuguese.
const knownErrors: Record<string, string> = {
  admin_only: 'Esta ação exige um administrador. A leitura da caixa precisa de autorização específica.',
  sending_unavailable: 'O envio não está disponível. Confira a conexão do Mac e a permissão de envio.',
  reply_already_pending: 'Já existe uma resposta pendente para esta mensagem.',
  request_id_conflict: 'Esta tentativa já foi registrada com outro conteúdo. Atualize e confira a resposta anterior.',
  sender_not_authorized: 'Este remetente não pertence à caixa selecionada.',
  invalid_body: 'Revise os campos e tente novamente.',
  no_receiving_alias: 'Nenhum endereço desta caixa recebeu a mensagem: com o remetente estrito, não há de onde responder.',
  sender_not_receiving_alias: 'Com o remetente estrito, a resposta sai pelo endereço que recebeu a mensagem.',
  main_address_not_allowed: 'Caixa da empresa: o endereço principal (o login da conta do Tuta) nunca responde ao cliente. Responda por um alias que recebeu a mensagem.',
  visibilidade_mudou: 'A caixa passou de empresa para privada antes do envio: nada foi enviado. Responda de novo se ainda fizer sentido.',
  atendimento_permission_required: 'Caixa da empresa: só quem cuida do Atendimento pode fazer isso.',
  test_mode_recipient: 'Modo de teste: a resposta só sai para os endereços de teste desta caixa.',
  sending_paused: 'O envio desta caixa está pausado.',
  sending_disabled: 'O envio pelo DaVinci está desligado (ATENDIMENTO_ENVIO_ATIVO): nada sai desta caixa da empresa.',
  hourly_limit: 'Teto de respostas da hora desta caixa atingido.',
  daily_limit: 'Teto de respostas do dia desta caixa atingido.',
  account_hourly_limit: 'A conta do Tuta chegou ao teto de envios da hora.',
  job_not_uncertain: 'Esta resposta não está mais esperando conferência. Atualize.',
  job_not_found: 'Resposta não encontrada. Atualize.',
  queued_timeout: 'A resposta ficou mais de 2 h na fila sem sair: nada foi enviado. Responda de novo se ainda fizer sentido.',
  author_access_revoked: 'Quem respondeu perdeu o acesso à caixa antes do envio: nada foi enviado.',
  email_envio_pendente: 'Há uma resposta pendente ou em conferência para este e-mail. Confira o envio antes de excluir.',
  email_nao_encontrado: 'Este e-mail não está mais disponível. Atualize a lista.',
}

function errorText(reason: any) {
  const code = reason?.data?.detail?.code
  return knownErrors[code] || 'Não foi possível concluir. Atualize e tente novamente.'
}
function accessLost(reason: any) {
  return [403, 404].includes(Number(reason?.status || reason?.statusCode || reason?.response?.status))
}

// Why a queued reply did not go out (the lease marked it failed): e.g. the
// main address of a company mailbox, or the mailbox went back to private.
function jobFailure(code: string | null) {
  return (code && knownErrors[code]) || ''
}

function date(value: string | null) {
  return value ? new Date(value).toLocaleString('pt-BR') : 'Ainda não sincronizada'
}

// The list date, like Tuta: the time today, the day otherwise.
function shortDate(value: string) {
  const when = new Date(value)
  const now = new Date()
  if (when.toDateString() === now.toDateString()) return when.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
  return when.toLocaleDateString('pt-BR', when.getFullYear() === now.getFullYear() ? { day: '2-digit', month: '2-digit' } : { day: '2-digit', month: '2-digit', year: '2-digit' })
}

function fromIndex(item: IndexItem): Summary {
  return {
    id: item.id, subject: item.assunto || '', from_address: item.de || '', from_name: item.de_nome || '', received_at: item.recebido_em,
    direction: item.direcao, folder: item.pasta.nome, has_attachments: item.tem_anexos, store: item.selo, folder_id: item.pasta.id, subject_hidden: item.assunto_oculto,
    conversation_id: item.conversa_id ?? null,
  }
}

// Only a missing route (older API) permits the plain list. Network failures
// must not bypass the index, which hides sensitive security-email subjects.
function indexRouteMissing(reason: any) {
  const status = Number(reason?.status ?? reason?.statusCode ?? reason?.response?.status ?? 0)
  return status === 404 || status === 405
}

async function loadIndexed(id: string, append: boolean, cursor = nextCursor.value) {
  const query = new URLSearchParams({ limite: '50' })
  if (folderId.value) query.set('pasta', folderId.value)
  for (const loja of lojasDoFiltro.value) query.append('loja', loja)
  if (searchTerm.value) query.set('q', searchTerm.value)
  if (append && cursor) query.set('antes', cursor)
  const result = await api<{ itens: IndexItem[]; proximo: string | null; faltam: number }>(`/api/mail/mailboxes/${id}/lista?${query}`, READ_OPTIONS)
  return { items: result.itens.map(fromIndex), next: result.proximo, missing: result.faltam }
}

function listKey() {
  return JSON.stringify([mailboxId.value, folderId.value, lojasDoFiltro.value, searchTerm.value, selectionEpoch])
}

async function loadFolders(): Promise<void> {
  if (disposed || deleting.value || section.value !== 'mailboxes') return
  const key = listKey()
  if (folderRequest) {
    const previous = folderRequest
    await previous.promise
    if (disposed || section.value !== 'mailboxes' || key !== listKey() || previous.key === key) return
    return loadFolders()
  }
  const promise = readFolders(key)
  folderRequest = { key, promise }
  try { await promise } finally { if (folderRequest?.promise === promise) folderRequest = null }
}

async function readFolders(key: string) {
  if (!mailboxId.value) { folders.value = []; mailStores.value = []; return }
  const generation = ++foldersGeneration
  const id = mailboxId.value
  const query = new URLSearchParams()
  if (folderId.value) query.set('pasta', folderId.value)
  for (const loja of lojasDoFiltro.value) query.append('loja', loja)
  const search = query.toString()
  try {
    const result = await api<{ pastas: FolderItem[]; lojas: StoreItem[]; faltam: number; inventario_tuta?: InventarioTuta | null; acesso_versao?: string }>(`/api/mail/mailboxes/${id}/pastas${search ? `?${search}` : ''}`, READ_OPTIONS)
    if (disposed || section.value !== 'mailboxes' || generation !== foldersGeneration || key !== listKey()) return
    const scopeChanged = accessVersion.value !== null && !!result.acesso_versao && accessVersion.value !== result.acesso_versao
    if (result.acesso_versao) accessVersion.value = result.acesso_versao
    folders.value = result.pastas
    inventarioTuta.value = result.inventario_tuta ?? null
    mailStores.value = result.lojas
    organizing.value = result.faltam
    lastFoldersAt = Date.now()
    // The chosen folder/store is gone (emails moved away): back to all.
    const lostFolder = !!folderId.value && !result.pastas.some((item) => item.id === folderId.value)
    const vivas = new Set(result.lojas.map((item) => item.chave))
    const platsVivas = new Set(result.lojas.map((item) => item.plataforma).filter(Boolean))
    const lostStore = contasEscolhidas.value.some((chave) => !vivas.has(chave)) || plataformasEscolhidas.value.some((codigo) => !platsVivas.has(codigo))
    if (lostFolder) folderId.value = null
    if (lostStore) {
      contasEscolhidas.value = contasEscolhidas.value.filter((chave) => vivas.has(chave))
      plataformasEscolhidas.value = plataformasEscolhidas.value.filter((codigo) => platsVivas.has(codigo))
    }
    if (scopeChanged) {
      // Store/order access can change without removing the mailbox itself.
      // Close cached content; the person's unsent draft stays in memory.
      ++detailGeneration
      detail.value = null; openedSummary.value = null
      deleteTarget.value = null; deleteReason.value = ''
      lastDetailAt = 0
    }
    if (lostFolder || lostStore || scopeChanged) {
      resetList()
      void loadList()
    }
  } catch (reason) {
    if (!disposed && generation === foldersGeneration && key === listKey() && accessLost(reason)) {
      const legacyRouteMissing = listSource.value === 'plain' && !searchTerm.value && !folderId.value && !filtrando.value && indexRouteMissing(reason)
      folders.value = []; mailStores.value = []; organizing.value = 0
      if (!legacyRouteMissing) {
        resetList()
        ++detailGeneration; detail.value = null; openedSummary.value = null
      }
    }
    // Keeps the column it had; without the routes there is no column at all.
  }
}

// The list first (its route indexes what just arrived), then the counts, so
// both read the same index.
async function loadList() {
  if (disposed || deleting.value || section.value !== 'mailboxes') return
  const key = listKey()
  await loadMessages()
  if (!disposed && key === listKey()) await loadFolders()
}

function resetList() {
  ++selectionEpoch
  loading.value = false
  ++listGeneration
  ++foldersGeneration
  messages.value = []
  more.value = false
  nextCursor.value = null
  paginated = false
}

function chooseFilter(kind: 'folder' | 'store', value: string | null) {
  if (sending.value || deleting.value || disposed || section.value !== 'mailboxes') return
  if (kind !== 'folder') return // M-732: a conta é escolhida na linha do filtro
  folderId.value = value
  resetList()
  void loadList()
}

// O filtro Plataforma/Conta mudou: relê a lista e os números (só se o que vai ao servidor mudou).
function aplicarFiltro(antes: string) {
  if (disposed || section.value !== 'mailboxes' || antes === JSON.stringify(lojasDoFiltro.value)) return
  resetList()
  void loadList()
}
function mexerNoFiltro(mudar: () => void) {
  if (sending.value || deleting.value || disposed) return
  const antes = JSON.stringify(lojasDoFiltro.value)
  mudar()
  aplicarFiltro(antes)
}
function alternarPlataforma(codigo: string) {
  mexerNoFiltro(() => {
    const lista = plataformasEscolhidas.value
    plataformasEscolhidas.value = lista.includes(codigo) ? lista.filter((item) => item !== codigo) : [...lista, codigo]
    // Uma conta marcada que não é das plataformas escolhidas sai da escolha.
    const plats = new Set(plataformasEscolhidas.value)
    if (plats.size) contasEscolhidas.value = contasEscolhidas.value.filter((chave) => plats.has(contasDaCaixa.value.find((item) => item.chave === chave)?.plataforma ?? ''))
  })
}
function limparPlataformas() { mexerNoFiltro(() => { plataformasEscolhidas.value = [] }) }
function alternarConta(chave: string) {
  mexerNoFiltro(() => {
    const lista = contasEscolhidas.value
    contasEscolhidas.value = lista.includes(chave) ? lista.filter((item) => item !== chave) : [...lista, chave]
  })
}
function marcarTodasContas() {
  mexerNoFiltro(() => { contasEscolhidas.value = [...new Set([...contasEscolhidas.value, ...contasNoMenu.value.map((item) => item.chave)])] })
}
function limparContas() { mexerNoFiltro(() => { contasEscolhidas.value = [] }) }
function abrirMenu(qual: 'plataforma' | 'conta') {
  menuFiltro.value = menuFiltro.value === qual ? '' : qual
  if (menuFiltro.value === 'conta') buscaConta.value = ''
}
function fecharMenu() { menuFiltro.value = '' }
function fecharMenuNoEsc(event: KeyboardEvent) { if (event.key === 'Escape') fecharMenu() }

// O título de cada e-mail (M-732): só o símbolo da plataforma e o nome da conta, como no cadastro.
// E-mail sem conta (sem loja, segurança, privado) mostra o remetente.
function contaDoEmail(item: Summary): string {
  return item.store?.plataforma ? nomeDaConta(item.store) : ''
}

// A "Nova mensagem" (amarelo) da linha do filtro abre o mesmo editor de antes.
const podeNovaMensagem = computed(() => canCompose.value && !mailbox.value?.leitura_filtrada && composer.value?.composeAllowed === true)
function novaMensagem() {
  if (!podeNovaMensagem.value || sending.value || deleting.value) return
  void composer.value?.open('new', null)
}

// Search runs on Enter/Buscar: encrypted mail is searched on the server,
// beyond the loaded page. Changing the list never discards an open reply.
function submitSearch() {
  if (sending.value || deleting.value || disposed || !mailboxId.value || section.value !== 'mailboxes') return
  const term = searchInput.value.trim().slice(0, 120)
  searchInput.value = term
  if (term === searchTerm.value) { void refresh(); return }
  searchTerm.value = term
  error.value = ''
  resetList()
  void loadList()
}

function clearSearch() {
  searchInput.value = ''
  submitSearch()
}

async function loadMailboxes() {
  if (disposed) return
  if (mailboxRequest) return mailboxRequest
  const promise = (async () => {
    try {
      const result = await api<{ items: Mailbox[] }>('/api/mail/mailboxes', READ_OPTIONS)
      if (disposed) return
      mailboxes.value = result.items
      lastMailboxesAt = Date.now()
      if (!result.items.some((item) => item.id === mailboxId.value)) {
        // Open the primary account by default; polling keeps a valid manual choice.
        const primary = result.items.find((item) => item.address.trim().toLowerCase() === '061083.jf@tuta.com')
        mailboxId.value = primary?.id || result.items[0]?.id || ''
      }
    } catch (reason) {
      if (disposed) return
      // A permissão da aba, sozinha, só abre Filas. Uma seleção anterior de
      // Caixas não pode manter a pessoa numa seção cujo acesso foi recusado.
      if (!props.isAdmin && Number((reason as any)?.status ?? (reason as any)?.statusCode ?? (reason as any)?.response?.status) === 403) {
        mailboxes.value = []
        mailboxId.value = ''
        error.value = ''
        if (seesQueues.value && chosenSection.value !== 'queues') {
          chosenSection.value = 'queues'
          emit('update:rememberedSection', 'queues')
        }
      } else error.value = errorText(reason)
    }
  })()
  mailboxRequest = promise
  try { await promise } finally { if (mailboxRequest === promise) mailboxRequest = null }
}

// Share the current read instead of invalidating a page that is still loading.
// A different box/filter waits for that read, then fetches its own selection.
async function loadMessages(append = false, preservePages = false): Promise<void> {
  if (disposed || deleting.value || section.value !== 'mailboxes') return
  const key = listKey()
  if (listRequest) {
    const previous = listRequest
    await previous.promise
    if (disposed || section.value !== 'mailboxes' || key !== listKey()) return
    if (previous.key === key && previous.append === append) return
    return loadMessages(append, preservePages)
  }
  const promise = readMessages(append, preservePages, key)
  listRequest = { key, append, promise }
  try { await promise } finally { if (listRequest?.promise === promise) listRequest = null }
}

function applyPage(items: Summary[], append: boolean, preservePages: boolean, hasMore: boolean, cursor: string | null, source: 'index' | 'plain') {
  if (append) {
    messages.value = [...new Map([...messages.value, ...items].map((item) => [item.id, item])).values()]
    paginated = true
  } else {
    // Keep the older pages only when the refreshed page overlaps them. If more
    // than a whole page arrived, restart at the new cursor rather than skip a gap.
    const ids = new Set(items.map((item) => item.id))
    let boundary = -1
    if (preservePages && paginated && hasMore && source === listSource.value) {
      messages.value.forEach((item, index) => { if (ids.has(item.id)) boundary = index })
    }
    if (boundary >= 0) {
      messages.value = [...items, ...messages.value.slice(boundary + 1).filter((item) => !ids.has(item.id))]
      return // The cursor and `more` still describe the last loaded page.
    }
    messages.value = items
    paginated = false
  }
  more.value = hasMore
  nextCursor.value = cursor
  listSource.value = source
}

async function readMessages(append: boolean, preservePages: boolean, key: string) {
  if (!mailboxId.value) { messages.value = []; return }
  const generation = ++listGeneration
  const id = mailboxId.value
  loading.value = true
  const current = () => !disposed && !deleting.value && section.value === 'mailboxes' && generation === listGeneration && key === listKey()
  try {
    if (!append || listSource.value === 'index') {
      let indexed = await loadIndexed(id, append).catch((reason) => {
        // Filters require the index; only a missing unfiltered route falls back.
        if (append || folderId.value || filtrando.value || searchTerm.value || !indexRouteMissing(reason)) throw reason
        return null
      })
      if (!current()) return
      if (indexed) {
        // A limited scan may return no matches yet, with older mail remaining.
        // Continue a few pages automatically; keep a cursor for larger boxes.
        for (let page = 1; searchTerm.value && !indexed.items.length && indexed.next && page < 5; page++) {
          indexed = await loadIndexed(id, true, indexed.next)
          if (!current()) return
        }
        applyPage(indexed.items, append, preservePages, !!indexed.next, indexed.next, 'index')
        organizing.value = indexed.missing
        return
      }
    }
    const offset = append ? messages.value.length : 0
    const result = await api<{ items: Summary[]; more: boolean }>(`/api/mail/mailboxes/${id}/messages?limit=50&offset=${offset}`, READ_OPTIONS)
    if (!current()) return
    applyPage(result.items, append, preservePages, result.more, null, 'plain')
    organizing.value = 0
  } catch (reason) {
    if (current()) {
      error.value = errorText(reason)
      if (accessLost(reason)) {
        messages.value = []; more.value = false; nextCursor.value = null
        folders.value = []; mailStores.value = []; organizing.value = 0
        ++detailGeneration; detail.value = null; openedSummary.value = null
      }
    }
  }
  finally { if (!disposed && generation === listGeneration) loading.value = false }
}

async function openMessage(id: string, preserveDraft = false) {
  if (disposed || deleting.value || section.value !== 'mailboxes') return
  if (!preserveDraft && draft.value.trim() && detail.value?.id !== id && !window.confirm('Descartar o rascunho desta resposta e abrir outra mensagem?')) return
  const listed = messages.value.find((item) => item.id === id)
  if (listed || !preserveDraft) openedSummary.value = listed?.store ? listed : null
  const generation = ++detailGeneration
  if (!preserveDraft || deleteTarget.value?.id !== id) {
    deleteTarget.value = null
    deleteReason.value = ''
  }
  const selectedMailbox = mailboxId.value
  if (!preserveDraft) {
    detail.value = null
    draft.value = ''
    draftRequestId.value = ''
  }
  error.value = ''
  try {
    const result = await api<Detail>(`/api/mail/messages/${id}`, READ_OPTIONS)
    if (disposed || section.value !== 'mailboxes' || generation !== detailGeneration || mailboxId.value !== selectedMailbox) return
    detail.value = result
    lastDetailAt = Date.now()
    if (!preserveDraft) fromAddress.value = result.reply.from_address || replyAddresses.value[0] || ''
  } catch (reason) {
    if (!disposed && generation === detailGeneration) {
      error.value = accessLost(reason) ? 'Este e-mail não está mais disponível para seu usuário. O rascunho foi preservado, mas a mensagem foi fechada.' : errorText(reason)
      if (accessLost(reason)) { detail.value = null; openedSummary.value = null }
    }
  }
}

// One refresh at a time, including manual clicks and the two resume events.
// A manual request during polling is fulfilled as a full refresh afterwards.
async function refresh(background = false): Promise<void> {
  if (disposed || deleting.value || section.value !== 'mailboxes') return
  if (!background) manualRefreshRequested = true
  if (refreshRequest) return refreshRequest
  const promise = (async () => {
    do {
      const full = manualRefreshRequested
      manualRefreshRequested = false
      if (full) error.value = ''
      if (full || Date.now() - lastMailboxesAt >= METADATA_MS) await loadMailboxes()
      if (disposed || deleting.value || section.value !== 'mailboxes' || (background && document.hidden)) return
      const key = listKey()
      // Keep the search and its older pages until an explicit refresh. A
      // five-second poll must not repeatedly decrypt the same mailbox or
      // replace progress with an empty first scan. Access/detail still refresh.
      if (full || !searchTerm.value) await loadMessages(false, !full)
      if (disposed || deleting.value || section.value !== 'mailboxes' || key !== listKey() || (background && document.hidden)) return
      if (manualRefreshRequested && !full) continue
      if (full || organizing.value || Date.now() - lastFoldersAt >= METADATA_MS) await loadFolders()
      if (disposed || deleting.value || section.value !== 'mailboxes' || key !== listKey() || (background && document.hidden)) return
      if (detail.value && (full || pending.value || Date.now() - lastDetailAt >= METADATA_MS)) await openMessage(detail.value.id, true)
    } while (manualRefreshRequested && !disposed && section.value === 'mailboxes')
  })()
  refreshRequest = promise
  try { await promise } finally { if (refreshRequest === promise) refreshRequest = null }
}

function schedulePoll() {
  clearTimeout(timer)
  timer = undefined
  if (!mounted || disposed || document.hidden || props.paused || section.value !== 'mailboxes') return
  timer = setTimeout(() => { timer = undefined; void poll() }, POLL_MS)
}

async function poll() {
  if (!mounted || disposed || document.hidden || props.paused || section.value !== 'mailboxes') return
  try {
    if (!sending.value && !deleting.value && !resolving.value) await refresh(true)
  } finally { schedulePoll() }
}

function resumePolling() {
  clearTimeout(timer)
  timer = undefined
  if (!document.hidden) void poll()
}

watch(mailboxId, () => {
  if (disposed) return
  ++detailGeneration
  resetList()
  detail.value = null
  messages.value = []
  draft.value = ''
  draftRequestId.value = ''
  folders.value = []
  inventarioTuta.value = null
  mailStores.value = []
  folderId.value = null
  plataformasEscolhidas.value = []
  contasEscolhidas.value = []
  menuFiltro.value = ''
  nextCursor.value = null
  organizing.value = 0
  openedSummary.value = null
  deleteTarget.value = null
  deleteReason.value = ''
  lastFoldersAt = 0
  lastDetailAt = 0
  accessVersion.value = null
  void loadList()
})

async function createMailbox() {
  if (setupBusy.value) return
  setupBusy.value = true
  error.value = ''
  try {
    const created = await api<Mailbox & { agent_token: string }>('/api/mail/mailboxes', {
      method: 'POST', body: { label: setup.label.trim(), address: setup.address.trim(), aliases: setup.aliases.split(/[\n,;]/).map((item) => item.trim()).filter(Boolean) },
    })
    newAgentToken.value = created.agent_token
    newMailboxId.value = created.id
    showSetup.value = false
    setup.label = ''; setup.address = ''; setup.aliases = ''
    await loadMailboxes()
    mailboxId.value = created.id
  } catch (reason) { error.value = errorText(reason) }
  finally { setupBusy.value = false }
}

async function changeSending() {
  if (!mailbox.value || !props.isAdmin || readOnly.value) return
  const enabled = !mailbox.value.send_enabled
  if (enabled && !window.confirm('Permitir respostas escritas por pessoas nesta caixa? O Mac também precisa estar conectado e com o envio liberado.')) return
  try {
    await api(`/api/mail/mailboxes/${mailboxId.value}`, { method: 'PATCH', body: { send_enabled: enabled } })
    await refresh()
  } catch (reason) { error.value = errorText(reason) }
}

async function openComposer(action: ComposeAction) {
  if (!detail.value || !canCompose.value || mailbox.value?.leitura_filtrada || deleting.value || sending.value) return
  await composer.value?.open(action, detail.value, action === 'reply' ? draft.value : '', fromAddress.value)
}
async function composerSent(sourceId: string | null) {
  if (sourceId && detail.value?.id === sourceId) {
    draft.value = ''; draftRequestId.value = ''
    await openMessage(sourceId, true)
  }
}

async function sendReply() {
  if (!detail.value || !canReply.value || !draft.value.trim() || sending.value) return
  if (!window.confirm(`Enviar esta resposta de ${fromAddress.value} para ${detail.value.reply.to}?`)) return
  const id = detail.value.id
  draftRequestId.value ||= crypto.randomUUID()
  sending.value = true
  error.value = ''
  try {
    await api(`/api/mail/messages/${id}/reply`, { method: 'POST', body: { request_id: draftRequestId.value, text: draft.value, from_address: fromAddress.value } })
    draft.value = ''
    draftRequestId.value = ''
    await openMessage(id, true)
  } catch (reason) {
    const message = errorText(reason)
    await openMessage(id, true)
    error.value = message
  } finally { sending.value = false }
}

// A person checked Tuta: did the uncertain reply go out? Never resends.
async function resolveJob(job: Outbox, sent: boolean) {
  if (!detail.value || !canAnswer.value || job.pode_conferir === false || deleting.value || resolving.value) return
  const question = sent
    ? 'Confirmar que esta resposta aparece nos Enviados do Tuta?'
    : 'Marcar que esta resposta NÃO saiu?\n\nConfira nos Enviados do Tuta antes: se ela saiu e alguém responder de novo, o cliente recebe duas vezes.'
  if (!window.confirm(question)) return
  const id = detail.value.id
  resolving.value = job.id
  error.value = ''
  try {
    await api(`/api/mail/outbox/${job.id}/resolve`, { method: 'POST', body: { saiu: sent } })
    await openMessage(id, true)
  } catch (reason) { error.value = errorText(reason) }
  finally { resolving.value = '' }
}

// The email conversation of the open email (13/10/2026): the page opens it in this tab.
function openConversation() {
  const id = openedSummary.value?.conversation_id
  if (id) emit('openConversation', id)
}

function reviewDelete() {
  if (!canDelete.value || !detail.value) return
  deleteTarget.value = { id: detail.value.id, mailbox: mailboxId.value, assunto: detail.value.subject || '(Sem assunto)' }
  deleteReason.value = ''
}
async function deleteMessage() {
  const target = deleteTarget.value
  if (!canDelete.value || !target || target.id !== detail.value?.id || target.mailbox !== mailboxId.value) return
  deleting.value = true
  error.value = ''
  // A leitura iniciada antes da exclusão não pode recolocar o corpo ou a lista.
  ++detailGeneration; ++listGeneration; ++foldersGeneration
  loading.value = false
  try {
    await api(`/api/mail/messages/${encodeURIComponent(target.id)}/trash`, { method: 'POST', body: { motivo: deleteReason.value.trim() || null } })
    if (disposed) return
    ++detailGeneration
    resetList()
    detail.value = null; openedSummary.value = null
    draft.value = ''; draftRequestId.value = ''
    deleteTarget.value = null; deleteReason.value = ''
    notice.value = 'E-mail excluído do DaVinci. Você pode restaurá-lo na Lixeira desta caixa. O original continua no Tuta.'
  } catch (reason) { if (!disposed) error.value = errorText(reason) }
  finally {
    deleting.value = false
    if (!disposed) { if (!detail.value) await loadList(); schedulePoll() }
  }
}
// A caixinha de cada e-mail (M-732): "Selecionar todos" marca os e-mails carregados; a lixeira manda
// os marcados para a Lixeira desta caixa (dá para desfazer lá) — a mesma rota de lote das Filas
// (POST /api/atendimento/email/lixeira-lote, até 100 por vez; cada um com a regra do excluir de hoje).
const LOTE_LIXEIRA = 100
const selecao = useSelecaoLote<Summary>({
  itens: messages,
  idDe: (item) => item.id,
  nomeDe: (item) => item.subject || '(Sem assunto)',
  singular: 'e-mail',
  plural: 'e-mails',
  genero: 'o',
  limparAo: [mailboxId, folderId, lojasDoFiltro, searchTerm],
  excluir: {
    pode: canManageMessages,
    dica: 'Só administrador',
    titulo: 'Excluir os e-mails selecionados',
    frase: (itens) => itens.length === 1
      ? '1 e-mail vai para a Lixeira desta caixa. Dá para desfazer na Lixeira desta caixa; o original continua no Tuta.'
      : `${itens.length.toLocaleString('pt-BR')} e-mails vão para a Lixeira desta caixa. Dá para desfazer na Lixeira desta caixa; o original continua no Tuta.`,
    lote: async (ids) => {
      const resposta: RespostaLote & { excluidos: string[]; recusados: { id: string; motivo: string }[] } = { excluidos: [], recusados: [] }
      for (let i = 0; i < ids.length; i += LOTE_LIXEIRA) {
        const parte = ids.slice(i, i + LOTE_LIXEIRA)
        const r = await api<{ excluidos: string[]; falhas: { id: string; code: string }[] }>('/api/atendimento/email/lixeira-lote', {
          method: 'POST', body: { tipo: 'emails', itens: parte.map((id) => ({ id })) },
        })
        resposta.excluidos.push(...r.excluidos)
        resposta.recusados.push(...r.falhas.map((f) => ({ id: f.id, motivo: knownErrors[f.code] || 'Não foi possível excluir este e-mail.' })))
      }
      return resposta
    },
  },
  aoTerminar: (r) => {
    if (detail.value && r.feitos.includes(detail.value.id)) {
      ++detailGeneration
      detail.value = null; openedSummary.value = null
      draft.value = ''; draftRequestId.value = ''
      deleteTarget.value = null; deleteReason.value = ''
    }
    resetList()
    void loadList()
  },
})

// O Atualizar da linha limpa a seleção antes de reler (o padrão da peça de lote).
function atualizar() {
  selecao.limpar()
  void refresh()
}

function changedAdministration() {
  ++detailGeneration
  resetList()
  detail.value = null; openedSummary.value = null
  folders.value = []; mailStores.value = []; organizing.value = 0
}
watch(section, (value, previous) => {
  if (value !== 'mailboxes') {
    clearTimeout(timer); timer = undefined
    ++detailGeneration; ++listGeneration; ++foldersGeneration; ++selectionEpoch
    loading.value = false
    manualRefreshRequested = false
    deleteTarget.value = null
  } else if (previous !== 'mailboxes' && mounted) resumePolling()
}, { flush: 'sync' })

// Paused (an email conversation open over this tab): stop; back: refresh now.
watch(() => props.paused, (paused) => {
  if (paused) {
    clearTimeout(timer)
    timer = undefined
  } else resumePolling()
})

// A mailbox was just registered: open its settings (aliases, Atendimento).
watch(newMailboxId, (id) => { if (id && props.isAdmin) configuring.value = true })

onMounted(async () => {
  mounted = true
  document.addEventListener('click', fecharMenu)
  document.addEventListener('keydown', fecharMenuNoEsc)
  document.addEventListener('visibilitychange', resumePolling)
  window.addEventListener('focus', resumePolling)
  // Leitores precisam descobrir as caixas autorizadas mesmo começando nas
  // Filas: o botão Caixas depende dessa lista. Quem só tem acesso à aba recebe
  // 403 e continua nas Filas. Administradores já veem o botão sem essa consulta.
  if ((initialSectionResolved.value && (!props.isAdmin || !chosenSection.value)) || section.value === 'mailboxes') await loadMailboxes()
  if (!disposed) {
    if (section.value === 'mailboxes') await loadList()
    schedulePoll()
  }
})
onBeforeUnmount(() => {
  disposed = true
  mounted = false
  clearTimeout(timer)
  document.removeEventListener('click', fecharMenu)
  document.removeEventListener('keydown', fecharMenuNoEsc)
  document.removeEventListener('visibilitychange', resumePolling)
  window.removeEventListener('focus', resumePolling)
  ++listGeneration
  ++foldersGeneration
  ++detailGeneration
})
</script>

<template>
  <section class="space-y-3" aria-label="Central de e-mail">
    <!-- M-732 (Harry 10/12/2026, Prévia 139): sem título, sem subabas (Filas e Administração), sem
         o cadastro de caixa, sem Configurar e sem a linha Nova mensagem/Rascunhos do DaVinci/Meus envios.
         UMA linha de filtro: caixa | busca | Plataforma | Conta | Nova mensagem | Atualizar | Lixeira
         desta caixa | Desativar respostas e, à direita, Selecionar todos | lixeira | N selecionados. -->
    <p v-if="error" role="alert" class="rounded border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{{ error }}</p>
    <p v-if="notice" role="status" class="rounded border bg-muted/40 p-3 text-xs">{{ notice }}</p>

    <div v-if="!mailboxes.length && !loading" class="rounded-lg border border-dashed p-10 text-center text-muted-foreground">Nenhuma caixa de e-mail cadastrada.</div>

    <template v-if="mailbox">
      <div class="flex flex-wrap items-center gap-2" data-mail-filtro>
        <select v-model="mailboxId" aria-label="Caixa de e-mail" :disabled="sending || deleting || composerActive" class="h-9 max-w-[220px] rounded-md border bg-background px-2 text-sm" data-mail-caixa><option v-for="item in mailboxes" :key="item.id" :value="item.id">{{ item.label }}</option></select>
        <form class="flex h-9 min-w-[220px] flex-1 items-center gap-2 rounded-md border bg-background px-2 focus-within:ring-2 focus-within:ring-primary/40" role="search" aria-label="Buscar nesta caixa de e-mail" data-mail-search @submit.prevent="submitSearch">
          <Search class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <input v-model="searchInput" type="search" maxlength="120" autocomplete="off" class="min-w-0 flex-1 bg-transparent text-sm outline-none" placeholder="Buscar por nome, assunto ou remetente…" aria-label="Buscar por nome, assunto ou remetente" :disabled="sending || deleting" data-mail-search-input />
          <button v-if="searchInput || searchTerm" type="button" class="rounded p-1 text-muted-foreground hover:text-foreground" :disabled="sending || deleting" aria-label="Limpar a busca" data-mail-search-clear @click="clearSearch"><X class="h-4 w-4" /></button>
        </form>
        <div class="relative" data-mail-filtro-plataforma @click.stop>
          <button type="button" class="inline-flex h-9 items-center gap-1 rounded-md border px-3 text-sm" :class="plataformasEscolhidas.length ? 'border-primary text-primary' : ''" :aria-expanded="menuFiltro === 'plataforma'" :disabled="sending || deleting || !plataformasDaCaixa.length" data-mail-plataforma-botao @click="abrirMenu('plataforma')">Plataforma<template v-if="plataformasEscolhidas.length"> ({{ plataformasEscolhidas.length }})</template><ChevronDown class="h-3.5 w-3.5" /></button>
          <div v-if="menuFiltro === 'plataforma'" class="absolute left-0 z-30 mt-1 w-60 rounded-md border bg-background p-2 shadow-lg" role="group" aria-label="Plataforma" data-mail-plataforma-menu>
            <div class="px-1 pb-1 text-xs"><button type="button" class="text-primary hover:underline" data-mail-plataforma-limpar @click="limparPlataformas">Limpar</button></div>
            <ul class="max-h-72 overflow-y-auto">
              <li v-for="plat in plataformasDaCaixa" :key="plat.codigo">
                <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted" :data-mail-plataforma="plat.codigo">
                  <input type="checkbox" class="size-4 accent-primary" :checked="plataformasEscolhidas.includes(plat.codigo)" @change="alternarPlataforma(plat.codigo)" />
                  <AtendimentoIconePlataforma :plataforma="plat.codigo" :tamanho="16" decorativo />
                  <span class="min-w-0 flex-1 truncate">{{ plat.nome }}</span>
                  <span class="shrink-0 text-xs tabular-nums text-muted-foreground">{{ plat.quantidade.toLocaleString('pt-BR') }}</span>
                </label>
              </li>
            </ul>
          </div>
        </div>
        <div class="relative" data-mail-filtro-conta @click.stop>
          <button type="button" class="inline-flex h-9 items-center gap-1 rounded-md border px-3 text-sm" :class="contasEscolhidas.length ? 'border-primary text-primary' : ''" :aria-expanded="menuFiltro === 'conta'" :disabled="sending || deleting || !contasDaCaixa.length" data-mail-conta-botao @click="abrirMenu('conta')">Conta<template v-if="contasEscolhidas.length"> ({{ contasEscolhidas.length }})</template><ChevronDown class="h-3.5 w-3.5" /></button>
          <div v-if="menuFiltro === 'conta'" class="absolute left-0 z-30 mt-1 w-72 rounded-md border bg-background p-2 shadow-lg" role="group" aria-label="Conta" data-mail-conta-menu>
            <input v-model="buscaConta" type="search" autocomplete="off" class="h-8 w-full rounded border bg-background px-2 text-sm" placeholder="Buscar conta…" aria-label="Buscar conta" data-mail-conta-busca />
            <div class="flex gap-1 px-1 py-1 text-xs"><button type="button" class="text-primary hover:underline" data-mail-conta-todas @click="marcarTodasContas">Marcar todas</button><span class="text-muted-foreground">·</span><button type="button" class="text-primary hover:underline" data-mail-conta-limpar @click="limparContas">Limpar</button></div>
            <ul class="max-h-72 overflow-y-auto">
              <li v-for="conta in contasNoMenu" :key="conta.chave">
                <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted" :data-mail-conta="conta.chave">
                  <input type="checkbox" class="size-4 accent-primary" :checked="contasEscolhidas.includes(conta.chave)" @change="alternarConta(conta.chave)" />
                  <AtendimentoIconePlataforma :plataforma="conta.plataforma" :tamanho="16" />
                  <span class="min-w-0 flex-1 truncate">{{ nomeDaConta(conta) }}</span>
                  <span class="shrink-0 text-xs tabular-nums text-muted-foreground">{{ (conta.quantidade ?? 0).toLocaleString('pt-BR') }}</span>
                </label>
              </li>
              <li v-if="!contasNoMenu.length" class="px-1 py-2 text-xs text-muted-foreground">Nenhuma conta.</li>
            </ul>
          </div>
        </div>
        <button v-if="podeNovaMensagem" type="button" class="inline-flex h-9 items-center gap-1 rounded-md bg-amber-400 px-3 text-sm font-medium text-black hover:bg-amber-300 disabled:opacity-40" :disabled="sending || deleting" data-mail-nova @click="novaMensagem">Nova mensagem</button>
        <button type="button" class="inline-flex h-9 items-center gap-1 rounded-md border px-3 text-sm" :disabled="loading || sending || deleting" data-mail-atualizar @click="atualizar"><RefreshCw class="h-4 w-4" /> Atualizar</button>
        <AtendimentoMailLixeira v-if="canManageMessages" :key="`trash-${mailbox.id}`" :mailbox-id="mailbox.id" :disabled="sending || deleting || composerActive" @restaurado="refresh" />
        <button v-if="isAdmin && !readOnly" type="button" class="inline-flex h-9 items-center rounded-md border px-3 text-sm" data-mail-respostas @click="changeSending">{{ mailbox.send_enabled ? 'Desativar respostas' : 'Permitir respostas humanas' }}</button>
        <SelecaoLoteBarra :selecao="selecao" class="ml-auto" />
      </div>
      <SelecaoLoteResultado :selecao="selecao" />

      <AtendimentoMailComposer
        v-if="canCompose"
        ref="composer"
        :key="mailbox.id"
        sem-barra
        :mailbox-id="mailbox.id"
        :mailbox-label="mailbox.label"
        :own-addresses="mailbox.aliases"
        :disabled="sending || deleting"
        :restricted="mailbox.leitura_filtrada"
        @active="composerActive = $event"
        @sent="composerSent"
      />

        <!-- Like Tuta: folders (and stores) | list | reading. Below xl the folder and store selectors sit on top of the list. -->
        <div class="grid min-h-[520px] overflow-hidden rounded-lg border" :class="folders.length ? 'lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[230px_340px_minmax(0,1fr)]' : 'lg:grid-cols-[340px_1fr]'">
          <AtendimentoMailPastasDaCaixa
            v-if="folders.length"
            modo="coluna"
            class="hidden max-h-[760px] border-r xl:flex"
            :pastas="folders"
            :lojas="[]"
            :pasta="folderId"
            :loja="null"
            :desligado="sending || deleting"
            @pasta="(value: string | null) => chooseFilter('folder', value)"
          />
          <!-- relative: o "(loja provável)" sr-only (absolute) de cada selo fica DENTRO da rolagem; sem ele a página crescia um vão vazio embaixo (28/10/2026) -->
          <aside class="relative max-h-[760px] overflow-y-auto border-b lg:border-b-0 lg:border-r" aria-label="Mensagens">
            <div v-if="folders.length" class="sticky top-0 z-10 space-y-2 border-b bg-background/95 p-3 backdrop-blur" data-mail-list-header>
              <AtendimentoMailPastasDaCaixa
                modo="seletor"
                class="xl:hidden"
                :pastas="folders"
                :lojas="[]"
                :pasta="folderId"
                :loja="null"
                :desligado="sending || deleting"
                @pasta="(value: string | null) => chooseFilter('folder', value)"
              />
              <div class="flex min-w-0 items-center gap-2">
                <h3 class="min-w-0 truncate text-sm font-semibold">{{ searchTerm ? 'Resultados' : currentFolder?.nome || 'Todas' }}</h3>
                <span class="shrink-0 text-xs tabular-nums text-muted-foreground">{{ searchTerm ? `${messages.length.toLocaleString('pt-BR')}${more ? '+' : ''}` : (currentFolder?.quantidade ?? 0).toLocaleString('pt-BR') }}</span>
              </div>
              <p v-if="organizing" class="text-xs text-muted-foreground" data-mail-organizing>Organizando {{ organizing.toLocaleString('pt-BR') }} e-mail(s) por pasta e conta — as contagens se completam em instantes.</p>
              <p v-if="inventarioTuta?.pendentes && !folderId && !filtrando && !searchTerm" class="text-xs text-muted-foreground" data-mail-import-pending>Na última conferência, {{ inventarioTuta.pendentes.toLocaleString('pt-BR') }} de {{ inventarioTuta.total.toLocaleString('pt-BR') }} mensagens do Tuta aguardavam importação.</p>
            </div>
            <p v-if="loading && !messages.length" class="p-5 text-sm text-muted-foreground" role="status">{{ searchTerm ? 'Pesquisando e-mails…' : 'Carregando mensagens…' }}</p>
            <p v-else-if="!messages.length && searchTerm && error" class="p-5 text-sm text-muted-foreground">Não foi possível concluir a pesquisa. Tente Buscar novamente.</p>
            <p v-else-if="!messages.length && searchTerm" class="p-5 text-sm text-muted-foreground" role="status" data-mail-search-empty>{{ more ? 'Ainda há e-mails para pesquisar. Continue a busca para procurar nas mensagens mais antigas.' : 'Nenhum e-mail encontrado para esta pesquisa nos filtros selecionados.' }}</p>
            <p v-else-if="!messages.length && (folderId || filtrando)" class="p-5 text-sm text-muted-foreground">{{ folderId ? (filtrando ? 'Nenhum e-mail destas contas nesta pasta.' : 'Nenhum e-mail nesta pasta.') : 'Nenhum e-mail destas contas.' }}</p>
            <p v-else-if="!messages.length" class="p-5 text-sm text-muted-foreground">Nenhuma mensagem recebida pelo conector ainda. Os originais continuam no Tuta.</p>
            <div v-for="item in messages" :key="item.id" class="flex items-start gap-2 border-b py-3 pl-3 pr-4 hover:bg-muted/40" :class="detail?.id === item.id ? 'bg-muted' : ''" data-mail-linha>
              <SelecaoLoteCaixa :selecao="selecao" :item="item" class="mt-0.5" />
              <button type="button" :disabled="sending || deleting" class="block min-w-0 flex-1 space-y-1 text-left" :data-mail-item="item.id" @click="openMessage(item.id)">
                <div class="flex items-baseline gap-2">
                  <span class="flex min-w-0 flex-1 items-center gap-1.5 text-sm font-medium" data-mail-item-titulo>
                    <template v-if="contaDoEmail(item)"><AtendimentoIconePlataforma :plataforma="item.store?.plataforma" :tamanho="16" /><span class="truncate">{{ contaDoEmail(item) }}</span></template>
                    <span v-else class="truncate">{{ item.from_name || item.from_address || '(remetente ilegível)' }}</span>
                  </span>
                  <span class="shrink-0 text-xs text-muted-foreground" :title="date(item.received_at)">{{ shortDate(item.received_at) }}</span>
                </div>
                <div v-if="item.subject_hidden" class="flex items-center gap-1 truncate text-sm italic text-muted-foreground"><ShieldAlert class="h-3.5 w-3.5 shrink-0" />{{ item.subject }}</div>
                <div v-else class="truncate text-sm">{{ item.subject || '(Sem assunto)' }}</div>
                <div class="flex min-w-0 items-center gap-2 pt-0.5 text-xs text-muted-foreground">
                  <span v-if="!folderId && item.folder" class="inline-flex min-w-0 items-center gap-1 truncate" data-mail-item-folder><Folder class="h-3 w-3 shrink-0" />{{ item.folder }}</span>
                  <span class="ml-auto flex shrink-0 items-center gap-1">
                    <Paperclip v-if="item.has_attachments" class="h-3 w-3" aria-label="Com anexo" />
                    <span v-if="item.direction === 'sent'">Enviado</span>
                  </span>
                </div>
              </button>
            </div>
            <button v-if="more" class="w-full p-3 text-sm text-primary" :disabled="loading || deleting" data-mail-load-more @click="loadMessages(true)">{{ searchTerm ? (loading ? 'Pesquisando…' : 'Continuar busca') : 'Carregar mais' }}</button>
          </aside>

          <article v-if="detail" class="min-w-0 space-y-5 p-5">
            <header class="space-y-2 border-b pb-4">
              <h3 class="break-words text-lg font-semibold">{{ detail.subject || '(Sem assunto)' }}</h3>
              <p class="break-all text-sm"><span class="text-muted-foreground">De:</span> {{ detail.from_name }} &lt;{{ detail.from_address }}&gt;</p>
              <p class="break-all text-sm"><span class="text-muted-foreground">Para:</span> {{ detail.to.join(', ') }}</p>
              <p v-if="detail.cc.length" class="break-all text-sm"><span class="text-muted-foreground">Cc:</span> {{ detail.cc.join(', ') }}</p>
              <p class="text-xs text-muted-foreground">{{ date(detail.received_at) }}<template v-if="!openedSummary?.store"> · {{ detail.folder }}</template></p>
              <div v-if="openedSummary?.store" class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground" data-mail-open-badge>
                <span class="inline-flex min-w-0 items-center gap-1">Conta: <AtendimentoMailSelo :selo="openedSummary.store" /></span>
                <span class="inline-flex min-w-0 items-center gap-1">Pasta: <Folder class="h-3 w-3 shrink-0" /><span class="truncate text-foreground">{{ openedSummary.folder }}</span></span>
              </div>
              <!-- The email conversation of this email (13/10/2026): opens here, in the E-mail tab — never in the chat inbox. -->
              <button
                v-if="openedSummary?.conversation_id"
                type="button"
                class="inline-flex items-center gap-1 rounded border px-2 py-1 text-xs hover:bg-muted"
                title="Abre a conversa deste e-mail aqui na aba E-mail: vincular ao pedido, escolher a conta, responder"
                data-mail-open-conversation
                @click="openConversation"
              ><MessageSquare class="h-3.5 w-3.5" /> Abrir a conversa deste e-mail</button>
              <div v-if="canManageMessages" class="space-y-2 pt-1">
                <button v-if="!deleteTarget" type="button" class="inline-flex items-center gap-1 rounded border px-2 py-1 text-xs text-destructive disabled:opacity-40" :disabled="!canDelete" data-mail-delete-review @click="reviewDelete"><Trash2 class="size-3.5" /> Excluir do DaVinci</button>
                <p v-if="pending && !deleteTarget" class="text-[11px] text-muted-foreground">Confira a resposta pendente ou em conferência antes de excluir este e-mail.</p>
                <section v-if="deleteTarget" class="space-y-2 rounded border border-destructive/30 bg-destructive/5 p-3 text-xs" aria-label="Conferir exclusão do e-mail" data-mail-delete-confirm>
                  <p class="break-words font-medium">Excluir do DaVinci: {{ deleteTarget.assunto }}</p>
                  <p>Este e-mail sai das listas, das conversas e dos e-mails da venda no DaVinci. Você pode restaurá-lo na Lixeira desta caixa. O original continua no Tuta.</p>
                  <p v-if="draft.trim()" class="font-medium">O rascunho desta resposta será descartado ao confirmar.</p>
                  <p v-if="pending" class="font-medium">Há uma resposta pendente ou em conferência. Confira o envio antes de excluir.</p>
                  <label class="block">Motivo (opcional)<input v-model="deleteReason" maxlength="300" class="mt-1 block w-full rounded border bg-background p-2" :disabled="deleting" aria-label="Motivo da exclusão do e-mail" /></label>
                  <div class="flex flex-wrap gap-2"><button type="button" class="inline-flex items-center gap-1 rounded bg-destructive px-3 py-2 text-destructive-foreground disabled:opacity-40" :disabled="!canDelete" data-mail-delete-confirmar @click="deleteMessage"><Trash2 class="size-3.5" /> {{ deleting ? 'Excluindo…' : 'Confirmar exclusão do DaVinci' }}</button><button type="button" class="rounded border px-3 py-2 disabled:opacity-40" :disabled="deleting" data-mail-delete-cancelar @click="deleteTarget = null">Cancelar</button></div>
                </section>
              </div>
            </header>
            <div v-if="canCompose && !mailbox.leitura_filtrada" class="flex flex-wrap gap-2" data-mail-message-actions>
              <button v-if="detail.reply.can_reply" type="button" :disabled="sending || deleting || pending" class="inline-flex items-center gap-2 rounded border px-3 py-2 text-sm disabled:opacity-40" @click="openComposer('reply')"><Send class="size-4" /> Responder com anexos</button>
              <button v-if="detail.reply.can_reply" type="button" :disabled="sending || deleting || pending" class="rounded border px-3 py-2 text-sm disabled:opacity-40" @click="openComposer('reply_all')">Responder a todos</button>
              <button type="button" :disabled="sending || deleting || pending" class="rounded border px-3 py-2 text-sm disabled:opacity-40" @click="openComposer('forward')">Encaminhar</button>
            </div>
            <AtendimentoMailBody v-if="detail.html" :key="detail.id" :html="detail.html" :text="detail.text" :attachments="detail.attachments" />
            <pre v-else class="max-h-[480px] whitespace-pre-wrap break-words overflow-y-auto font-sans text-sm leading-relaxed">{{ detail.text || '(Mensagem sem texto)' }}</pre>
            <div v-if="detail.attachments.length" class="flex flex-wrap gap-2">
              <a v-for="attachment in detail.attachments" :key="attachment.id" :href="url(`/api/mail/attachments/${attachment.id}`)" class="inline-flex max-w-full items-center gap-2 rounded border px-3 py-2 text-sm"><Download class="h-4 w-4 shrink-0" /><span class="truncate">{{ attachment.filename }}</span><span class="shrink-0 text-xs text-muted-foreground">{{ Math.ceil(attachment.size / 1024) }} KB</span></a>
            </div>
            <section v-if="detail.outbox.length" class="space-y-3 border-t pt-4" aria-label="Respostas desta mensagem">
              <div v-for="job in detail.outbox" :key="job.id" class="space-y-2 rounded bg-muted/40 p-3">
                <p class="text-xs font-medium">{{ statuses[job.status] || job.status }} · {{ date(job.created_at) }}</p>
                <p class="break-all text-xs text-muted-foreground">{{ job.from_address }} → {{ job.to }}</p>
                <p v-if="job.status === 'failed' && jobFailure(job.error_code)" class="text-xs text-red-700">{{ jobFailure(job.error_code) }}</p>
                <p class="whitespace-pre-wrap break-words text-sm">{{ job.text }}</p>
                <div v-if="job.status === 'uncertain' && canAnswer && job.pode_conferir !== false" class="flex flex-wrap items-center gap-2 pt-1" data-mail-resolve>
                  <span class="text-xs text-muted-foreground">Conferiu nos Enviados do Tuta?</span>
                  <button type="button" class="rounded border px-2 py-1 text-xs" :disabled="!!resolving || deleting" @click="resolveJob(job, true)">Saiu</button>
                  <button type="button" class="rounded border px-2 py-1 text-xs" :disabled="!!resolving || deleting" @click="resolveJob(job, false)">Não saiu</button>
                </div>
              </div>
            </section>
            <form v-if="detail.reply.can_reply && canAnswer && (!readOnly || replyAddresses.length > 0)" class="space-y-3 border-t pt-4" @submit.prevent="sendReply">
              <h4 class="font-medium">Responder</h4>
              <p class="break-all text-sm">Para: <strong>{{ detail.reply.to }}</strong></p>
              <p v-if="detail.reply_to && detail.reply_to !== detail.from_address" class="text-xs text-amber-700">A mensagem indica este endereço de resposta, diferente do remetente. Confira antes de enviar.</p>
              <label class="block text-sm">Remetente<select v-model="fromAddress" class="ml-2 max-w-full rounded border bg-background p-2" :disabled="sending || deleting"><option v-for="address in replyAddresses" :key="address" :value="address">{{ address }}</option></select></label>
              <p v-if="!replyAddresses.includes(fromAddress)" class="text-xs text-muted-foreground">Escolha um remetente autorizado para este e-mail antes de enviar.</p>
              <textarea v-model="draft" rows="5" maxlength="100000" class="w-full rounded border bg-background p-3 text-sm" placeholder="Escreva sua resposta…" :disabled="sending || deleting || pending" aria-label="Texto da resposta" />
              <p v-if="!detail.reply.send_ready" class="text-xs text-muted-foreground">Envio indisponível. O Mac precisa estar conectado, com respostas habilitadas nesta caixa e no conector.</p>
              <p v-if="pending" class="text-xs text-muted-foreground">Confira a resposta pendente acima antes de preparar outra.</p>
              <button v-if="canCompose && !mailbox.leitura_filtrada" type="button" class="mr-2 inline-flex items-center gap-2 rounded border px-3 py-2 text-sm disabled:opacity-40" :disabled="sending || deleting || pending" data-mail-reply-attachments @click="openComposer('reply')"><Paperclip class="size-4" /> Anexos / CC / CCO</button>
              <button class="inline-flex items-center gap-2 rounded bg-primary px-4 py-2 text-sm text-primary-foreground disabled:opacity-40" :disabled="!canReply || !draft.trim() || sending"><Send class="h-4 w-4" />{{ sending ? 'Registrando…' : 'Conferir e enviar resposta' }}</button>
            </form>
          </article>
          <div v-else class="flex items-center justify-center p-10 text-sm text-muted-foreground"><ShieldCheck class="mr-2 h-5 w-5" /> Escolha uma mensagem para ler.</div>
        </div>
    </template>
  </section>
</template>
