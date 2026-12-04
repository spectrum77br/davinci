<script setup lang="ts">
// Cadastros › Marcas (Eduardo, 15/09/2026): as marcas da operação (poofy,
// locagil, 7buyers…) com situação no INPI, login/senha, e-mail, domínios e
// validade — vindas da aba `marcas` da planilha "redes sociais.xlsx". A aba
// Redes Sociais (/redes-sociais) pendura as contas por plataforma nesta lista.
//
// v3 (15/09/2026, tarde): a marca ganhou o que a ASSINATURA dos e-mails
// automáticos precisa — empresa (razão social/CNPJ, via company_id), site e
// logo (bytes no banco, PUT/DELETE /api/marcas/{id}/logo). Fone / e-mail /
// senha das redes e do SAC e a verificação do WhatsApp são da aba Redes
// Sociais (PATCH /api/redes-sociais/marca/{id}): aqui só aparecem como
// informação no modal, com link pra lá — MarcaCreate/MarcaPatch nem têm
// esses campos.
//
// Tela no molde de store-info.vue: tabela com edição inline por clique
// simples, barra com busca/toggle/atualizar, modal de criar/editar
// (cadastros/index.vue). Senha NUNCA vem na listagem (`has_senha` só diz se
// existe): o olho busca em GET /api/marcas/{id}/senha, que exige edit e fica
// no log do backend. Regras de higiene da senha (SPEC v2): revela só no
// clique, esconde sozinha em 30 s, some ao recarregar/filtrar/sair da tela,
// e "copiar" busca e escreve no clipboard sem guardar.
//
// M-150 (Harry 28/11/2026): saem as colunas Empresa, Site, Função, Tipo e Obs (também em
// "Inativas"), a frase de baixo do título e, na janela da marca (a mesma do "+ Nova marca" e do
// lápis), os cinco campos. Nada é apagado: Empresa e Site continuam guardados e passam a ser
// editados em Cadastros › E-mails; Função, Tipo e Obs ficam no banco (Obs segue editável em Redes
// sociais). Gravar outro campo NÃO manda nenhum dos cinco (nem vazio). Barra: busca ("buscar marca,
// domínio"; o que a busca acha não muda) | Inativas | + Nova marca | Atualizar (o "recarregar").
// M-151: INPI em texto simples ("Aguardando" / "Registrado"; nao_registrado, indeferido e expirado
// = "—"), sem selo nem cor. O clique abre, logo abaixo da célula e por cima das linhas (o menu vai
// para o <body>: a moldura da tabela não o corta), duas caixinhas de escolha única em A–Z:
// marcar grava e fecha, desmarcar a marcada grava nao_registrado; clique fora / Esc fecha sem
// gravar. Na janela, as mesmas duas caixinhas (marca nova: nenhuma marcada = nao_registrado).
// M-152: Classe = as classes do INPI (marcas.classes_inpi, 1 a 45, até 6), em ordem numérica
// ("9, 18, 35"; sem classe "—"). O clique abre a grade de caixinhas 1–45 (5 colunas) com
// "Classes do INPI — até 6 (N de 6)"; cada caixinha grava a lista inteira na hora e o menu fica
// aberto; com 6, as outras ficam desativadas. O texto antigo (`classe`) fica guardado, não
// aparece e nunca é mandado; o campo Classe saiu da janela. A busca acha também pelo número
// inteiro da classe ("18" acha a 18; "1" não acha a 18), como o servidor (routers/marcas.py).
// Letras do padrão de Cadastros › Produtos (P-135): cabeçalho 11px/600, células 12px, linhas de
// 32px, moldura com raio 4px, barra com botões btn-sm de 28px e busca de 28px com letra 14px.
// M-414 (03/12/2026): o topo é o de Cadastros (CadastrosTopo): "Cadastros" em cima, sem o nome da
// sub-aba; a barra numa linha, da esquerda: busca | Inativas | Atualizar | + Nova marca.
import { apiErrMsg, MARCAS_ERROS } from '~/lib/apiError'
import { isoToday } from '~/lib/date'
import { fmtFone, type InpiStatus } from '~/lib/redesSociais'
import { AlertCircle, Archive, Check, Copy, Eye, EyeOff, Loader2, Pencil, Plus, RefreshCw, Search, Trash2, Upload, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

definePageMeta({
  // M-148: sub-aba do grupo Cadastros, em /cadastros/marcas; o endereço antigo
  // leva para cá (nuxt.config.ts, routeRules).
  path: '/cadastros/marcas',
  middleware: ['permission'],
  permission: { resource: 'marcas', action: 'view' },
})

// Espelha app/schemas/marcas.py::MarcaOut — sem senha, só `has_senha`
// (idem `has_sac_senha`); `has_logo` diz se tem logo sem trazer os bytes.
type MarcaOut = {
  id: string
  nome: string
  slug: string
  inpi_status: InpiStatus | string
  usuario: string | null
  has_senha: boolean
  email: string | null
  dominio_br: string | null
  dominio: string | null
  dono_dominio: string | null
  dominio_validade: string | null
  classe: string | null
  // M-152: as classes do INPI (1 a 45, até 6), em ordem numérica.
  classes_inpi: number[]
  funcao: string | null
  tipo: string | null
  obs: string | null
  ativo: boolean
  // Só leitura aqui (dono: aba Redes Sociais).
  sac_fone: string | null
  sac_email: string | null
  has_sac_senha: boolean
  whatsapp_verificacao_status: string
  whatsapp_verificacao_obs: string | null
  // Assinatura dos e-mails.
  company_id: string | null
  empresa_razao_social: string | null
  site: string | null
  has_logo: boolean
  created_at: string
  updated_at: string
}

// Campos de texto editáveis inline (clique simples). Senha e validade NÃO:
// senha só pelo modal (mascarada), validade é <input type=date> no modal.
// INPI e Classe abrem os menus de caixinhas (M-151 / M-152).
type TextField = 'nome' | 'usuario' | 'email' | 'dominio_br' | 'dominio' | 'dono_dominio'
type EditField = TextField | 'inpi_status' | 'classes_inpi'

// Colunas na ordem da tela — thead, tbody e colspan saem daqui, então não
// desalinham (padrão dos loops de cadastros/index.vue). `truncate` = célula
// compacta com o texto inteiro no title.
type Col =
  | { kind: 'text'; key: TextField; label: string; th?: string; truncate?: boolean }
  | { kind: 'inpi' | 'classes' | 'senha' | 'validade' | 'ativo' | 'acoes'; key: string; label: string; th?: string }

// M-150: Marca | INPI | Classe | Usuário | Senha | E-mail | Domínio .br | Domínio | Dono |
// Validade domínio | Ativo | (lápis/lixeira). Saíram Empresa, Site, Função, Tipo e Obs.
const COLS: Col[] = [
  { kind: 'text', key: 'nome', label: 'Marca', th: 'min-w-[140px]' },
  { kind: 'inpi', key: 'inpi_status', label: 'INPI', th: 'min-w-[110px]' },
  { kind: 'classes', key: 'classes_inpi', label: 'Classe', th: 'whitespace-nowrap' },
  { kind: 'text', key: 'usuario', label: 'Usuário', th: 'min-w-[120px]' },
  { kind: 'senha', key: 'senha', label: 'Senha', th: 'min-w-[120px]' },
  { kind: 'text', key: 'email', label: 'E-mail', th: 'min-w-[180px]', truncate: true },
  { kind: 'text', key: 'dominio_br', label: 'Domínio .br', th: 'min-w-[160px]', truncate: true },
  { kind: 'text', key: 'dominio', label: 'Domínio', th: 'min-w-[140px]', truncate: true },
  { kind: 'text', key: 'dono_dominio', label: 'Dono' },
  { kind: 'validade', key: 'dominio_validade', label: 'Validade domínio', th: 'whitespace-nowrap' },
  { kind: 'ativo', key: 'ativo', label: 'Ativo', th: 'w-16' },
  { kind: 'acoes', key: 'acoes', label: '', th: 'w-20 whitespace-nowrap' },
]

const { api } = useApi()
const canEdit = useCan('marcas', 'edit')
const canDelete = useCan('marcas', 'delete')

// Senhas reveladas na tabela (SPEC v2): id → plaintext só enquanto o olho
// está aberto; timer de auto-ocultar por id. Declarado ANTES do load() porque
// ele chama clearRevealed() já na carga inicial (top-level await).
const REVEAL_TTL_MS = 30_000
const revealed = ref<Set<string>>(new Set())
const revealedPasswords = ref<Map<string, string>>(new Map())
const revealTimers = new Map<string, ReturnType<typeof setTimeout>>()

function hideSenha(id: string) {
  revealed.value.delete(id)
  revealedPasswords.value.delete(id)
  const t = revealTimers.get(id)
  if (t) {
    clearTimeout(t)
    revealTimers.delete(id)
  }
}

function clearRevealed() {
  for (const t of revealTimers.values()) clearTimeout(t)
  revealTimers.clear()
  revealed.value.clear()
  revealedPasswords.value.clear()
}

const items = ref<MarcaOut[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const search = ref('')
// false = marcas ativas (default); true = aba "Inativas" (mesma ideia do
// toggle Arquivadas de store-info). A API filtra por ?ativo=.
const showInativas = ref(false)

async function load() {
  loading.value = true
  error.value = null
  // Recarregar descarta qualquer senha revelada (SPEC v2).
  clearRevealed()
  try {
    items.value = await api<MarcaOut[]>(`/api/marcas?ativo=${showInativas.value ? 'false' : 'true'}`)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    loading.value = false
  }
}

await load()

function toggleInativas() {
  showInativas.value = !showInativas.value
  load()
}

// Busca no cliente pelos mesmos campos do `search` da API (routers/marcas.py)
// + empresa e site (M-150: saíram da tela, mas o que a busca acha não muda; o
// texto antigo da Classe também). M-152: e pelo número INTEIRO da classe do
// INPI ("18" acha quem tem a 18; "1" não acha ninguém pela 18).
const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return items.value
  const n = /^\d{1,3}$/.test(q) ? Number(q) : null
  return items.value.filter((m) =>
    [m.nome, m.slug, m.dominio_br, m.dominio, m.classe, m.empresa_razao_social, m.site]
      .some((v) => (v || '').toLowerCase().includes(q))
    || (n !== null && (m.classes_inpi ?? []).includes(n)),
  )
})
// Filtrar também esconde o que estava revelado.
watch(search, () => clearRevealed())

function cell(row: MarcaOut, key: TextField): string | null {
  return row[key]
}

// Atualização de uma linha vinda da API (PATCH, PUT/DELETE do logo): muda no
// lugar pra célula/miniatura/modal (que apontam pro mesmo objeto) refletirem.
function applyRow(updated: MarcaOut): MarcaOut {
  const row = items.value.find((x) => x.id === updated.id)
  if (row) {
    Object.assign(row, updated)
    return row
  }
  return updated
}

// =========================================================== logo

// Miniatura: o `?v=updated_at` fura o cache (Cache-Control private,
// max-age=300 do GET /logo) quando o logo é trocado — o PUT bumpa updated_at.
function logoSrc(m: Pick<MarcaOut, 'id' | 'updated_at'>): string {
  return `/api/marcas/${m.id}/logo?v=${encodeURIComponent(m.updated_at)}`
}

// =========================================================== INPI (M-151)
// Só dois valores aparecem, em texto simples: "Aguardando" e "Registrado" (A–Z, a ordem das
// caixinhas). nao_registrado (o de marca nova), indeferido e expirado aparecem como "—": os
// cinco continuam valendo no banco e no servidor; nenhuma marca muda de valor sozinha.
const INPI_OPCOES: { valor: InpiStatus; label: string }[] = [
  { valor: 'aguardando', label: 'Aguardando' },
  { valor: 'registrado', label: 'Registrado' },
]
const INPI_NENHUM: InpiStatus = 'nao_registrado'

function inpiTexto(s: string): string {
  return INPI_OPCOES.find((o) => o.valor === s)?.label ?? '—'
}

// Escolha única: marcar a outra troca; desmarcar a marcada volta a nao_registrado ("—").
function inpiDepois(atual: string, valor: InpiStatus): InpiStatus {
  return atual === valor ? INPI_NENHUM : valor
}

// =========================================================== Classe (M-152)
const CLASSES_INPI = Array.from({ length: 45 }, (_, i) => i + 1)
const CLASSES_LIMITE = 6

function classesTexto(c: number[] | null | undefined): string {
  const l = [...(c ?? [])].sort((a, b) => a - b)
  return l.length ? l.join(', ') : '—'
}

// Com 6 marcadas, as outras ficam desativadas (desmarcar uma libera de novo).
function classeTravada(row: MarcaOut, n: number): boolean {
  const l = row.classes_inpi ?? []
  return !l.includes(n) && l.length >= CLASSES_LIMITE
}

// =========================================================== datas

// Data ISO → pt-BR sem `new Date(iso)` (que cai em UTC e volta um dia) —
// mesmo helper de faturas.vue.
function fmtDate(s: string | null) {
  if (!s) return '—'
  const [y, m, d] = s.split('-').map((n) => Number(n))
  if (!y || !m || !d) return s
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}

// Dias até a validade (negativo = já venceu). Compara datas locais (faturas.vue).
function daysUntil(s: string): number {
  const [y, m, d] = s.split('-').map((n) => Number(n))
  const venc = new Date(y, m - 1, d)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  venc.setHours(0, 0, 0, 0)
  return Math.round((venc.getTime() - today.getTime()) / 86_400_000)
}

function validadeVencida(s: string | null): boolean {
  // Comparação de strings ISO com o hoje em BRT (lib/date) — sem Date/UTC.
  return !!s && s < isoToday()
}

function validadeClass(s: string | null): string {
  if (!s) return 'text-muted-foreground'
  if (validadeVencida(s)) return 'text-red-500 font-semibold'
  if (daysUntil(s) <= 90) return 'text-amber-500'
  return ''
}

// =========================================================== inline edit
// Padrão store-info.vue: clique abre input na célula (ring azul), Enter/blur
// salva PATCH parcial, Esc cancela, flash verde 1,2 s ao salvar.

const editing = ref<{ id: string; field: EditField } | null>(null)
const editValue = ref<string>('')
const editOriginal = ref<string>('')
const editInputRef = ref<HTMLInputElement | HTMLSelectElement | null>(null)
function setEditInputRef(el: any) {
  if (el) editInputRef.value = el
}
const flashed = ref<Set<string>>(new Set())

function isEditing(id: string, field: EditField) {
  return editing.value?.id === id && editing.value?.field === field
}

function isFlashed(id: string, field: EditField) {
  return flashed.value.has(`${id}::${field}`)
}

function flash(id: string, field: EditField) {
  const k = `${id}::${field}`
  flashed.value.add(k)
  setTimeout(() => flashed.value.delete(k), 1200)
}

async function startEdit(row: MarcaOut, field: TextField) {
  if (!canEdit.value) return
  editing.value = { id: row.id, field }
  const raw = row[field]
  const initial = raw == null ? '' : String(raw)
  editValue.value = initial
  editOriginal.value = initial
  await nextTick()
  const el = editInputRef.value
  if (el) {
    el.focus()
    if ('select' in el) (el as HTMLInputElement).select?.()
  }
}

function cancelEdit() {
  editing.value = null
  editValue.value = ''
  editOriginal.value = ''
}

async function commitEdit() {
  if (!editing.value) return
  const { id, field } = editing.value
  const raw = String(editValue.value ?? '').trim()
  const changed = editValue.value !== editOriginal.value
  // Fecha o input ANTES do PATCH: o input dispara Enter E blur — se o estado
  // ficasse aberto até a resposta, o segundo evento mandaria um PATCH repetido.
  cancelEdit()
  if (!changed) return
  const row = items.value.find((x) => x.id === id)
  if (!row) return

  // Só o campo mexido vai no corpo (M-150: nunca empresa, site, função, tipo nem obs).
  const payload: Record<string, unknown> = {}
  if (field === 'nome') {
    // nome é obrigatório (schemas/marcas.py nome_required) — vazio não salva.
    if (!raw) return
    payload.nome = raw
  } else {
    payload[field] = raw || null
  }

  try {
    const updated = await api<MarcaOut>(`/api/marcas/${id}`, { method: 'PATCH', body: payload })
    applyRow(updated)
    flash(id, field)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

// =========================================================== INPI (M-151): menu de caixinhas

// O id da marca com o menu do INPI aberto (um por vez). Clique fora / Esc fecham sem gravar.
const inpiAberto = ref<string | null>(null)

function abrirInpi(row: MarcaOut, aberto: boolean) {
  inpiAberto.value = aberto && canEdit.value ? row.id : null
}

// Marcar grava e fecha; marcar a outra troca; desmarcar a marcada grava nao_registrado.
async function escolherInpi(row: MarcaOut, valor: InpiStatus) {
  inpiAberto.value = null
  if (!canEdit.value) return
  const novo = inpiDepois(row.inpi_status, valor)
  if (novo === row.inpi_status) return
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { inpi_status: novo } })
    applyRow(updated)
    flash(row.id, 'inpi_status')
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

// =========================================================== Classe (M-152): menu de caixinhas

// O id da marca com o menu das classes aberto. Fica aberto para marcar várias; fecha com clique
// fora ou Esc.
const classesAberto = ref<string | null>(null)

function abrirClasses(row: MarcaOut, aberto: boolean) {
  classesAberto.value = aberto && canEdit.value ? row.id : null
}

// Cada caixinha grava a lista inteira na hora (só `classes_inpi`; o texto antigo nunca vai). A
// célula muda na hora e os pedidos da mesma marca saem um depois do outro (fila): a lista que
// fica no servidor é a do último clique. Se um falhar, a linha volta ao que o servidor tem.
const classesFila = new Map<string, Promise<void>>()

function alternarClasse(row: MarcaOut, n: number): Promise<void> {
  if (!canEdit.value) return Promise.resolve()
  const atual = row.classes_inpi ?? []
  const marcada = atual.includes(n)
  if (!marcada && atual.length >= CLASSES_LIMITE) return Promise.resolve()
  const nova = marcada ? atual.filter((x) => x !== n) : [...atual, n].sort((a, b) => a - b)
  row.classes_inpi = nova
  const antes = classesFila.get(row.id) ?? Promise.resolve()
  const pedido: Promise<void> = antes.then(async () => {
    const ultimo = () => classesFila.get(row.id) === pedido
    try {
      const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { classes_inpi: nova } })
      if (ultimo()) {
        applyRow(updated)
        flash(row.id, 'classes_inpi')
      }
    } catch (e: any) {
      error.value = apiErrMsg(e, MARCAS_ERROS)
      if (ultimo()) {
        try {
          applyRow(await api<MarcaOut>(`/api/marcas/${row.id}`))
        } catch { /* fica o erro acima */ }
      }
    } finally {
      if (ultimo()) classesFila.delete(row.id)
    }
  })
  classesFila.set(row.id, pedido)
  return pedido
}

// =========================================================== ativo

const ativoBusy = ref<Set<string>>(new Set())

async function toggleAtivo(row: MarcaOut) {
  if (!canEdit.value || ativoBusy.value.has(row.id)) return
  ativoBusy.value.add(row.id)
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { ativo: !row.ativo } })
    // A lista é filtrada por ?ativo= — a marca muda de aba (Ativas ⇄
    // Inativas) e sai daqui, como o arquivar de store-info.
    items.value = items.value.filter((x) => x.id !== updated.id)
    hideSenha(row.id)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    ativoBusy.value.delete(row.id)
  }
}

// =========================================================== delete

async function remove(row: MarcaOut) {
  if (!confirm(`Excluir a marca "${row.nome}"?\n\nAs contas de redes sociais e os padrões de e-mail dessa marca são excluídos junto. Não dá pra desfazer.`)) return
  try {
    await api(`/api/marcas/${row.id}`, { method: 'DELETE' })
    items.value = items.value.filter((x) => x.id !== row.id)
    hideSenha(row.id)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

// =========================================================== senha (tabela)
// store-info.vue:725-762, com os cuidados da SPEC v2: revela só no clique,
// esconde sozinha em 30 s, e tudo some em recarregar/filtro/onUnmounted
// (estado e clearRevealed ficam declarados antes do load(), lá em cima).

async function toggleReveal(id: string) {
  if (revealed.value.has(id)) {
    hideSenha(id)
    return
  }
  try {
    const r = await api<{ senha: string }>(`/api/marcas/${id}/senha`)
    revealedPasswords.value.set(id, r.senha)
    revealed.value.add(id)
    revealTimers.set(id, setTimeout(() => hideSenha(id), REVEAL_TTL_MS))
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

const copiedId = ref<string | null>(null)
async function copySenha(id: string) {
  // Se não está revelada, busca e escreve direto no clipboard — sem guardar.
  let pw = revealedPasswords.value.get(id)
  if (pw == null) {
    try {
      pw = (await api<{ senha: string }>(`/api/marcas/${id}/senha`)).senha
    } catch (e: any) {
      error.value = apiErrMsg(e, MARCAS_ERROS)
      return
    }
  }
  try {
    await navigator.clipboard.writeText(pw ?? '')
    copiedId.value = id
    setTimeout(() => { if (copiedId.value === id) copiedId.value = null }, 1200)
  } catch { /* clipboard indisponível */ }
}

onUnmounted(() => clearRevealed())

// =========================================================== modal
// Mesmo form pra "Nova marca" e "Editar marca" (cadastros/index.vue). Senha
// no padrão nf-cadastros.vue:575-600: <Input type=text> com
// -webkit-text-security (não aciona o gerenciador de senhas do navegador),
// olho revela a senha salva via GET /senha, "branco = manter" no editar,
// "limpar senha" manda senha: null. O campo é zerado ao fechar.

// M-150 / M-152: sem Empresa, Site, Classe, Função, Tipo e Obs (o corpo nunca os manda).
type MarcaForm = {
  nome: string
  // Pode vir indeferido/expirado da marca (as caixinhas mostram nenhuma marcada).
  inpi_status: InpiStatus | string
  usuario: string
  senha: string
  email: string
  dominio_br: string
  dominio: string
  dono_dominio: string
  dominio_validade: string
  ativo: boolean
}

// M-151: marca nova nasce sem nenhuma caixinha do INPI marcada (grava nao_registrado).
function emptyForm(): MarcaForm {
  return {
    nome: '', inpi_status: INPI_NENHUM,
    usuario: '', senha: '', email: '',
    dominio_br: '', dominio: '', dono_dominio: '', dominio_validade: '',
    ativo: true,
  }
}

// As duas caixinhas do INPI na janela (escolha única, como na célula).
function escolherInpiNoForm(valor: InpiStatus) {
  form.value.inpi_status = inpiDepois(form.value.inpi_status, valor)
}

const showModal = ref(false)
const modalEditing = ref<MarcaOut | null>(null)
const form = ref<MarcaForm>(emptyForm())
const saving = ref(false)
const saveErr = ref<string | null>(null)
const senhaVisible = ref(false)
const senhaRevealing = ref(false)
// Senha salva que o olho trouxe do backend: se o campo continua igual a ela
// no salvar, não reenviamos (evita re-cifrar e trafegar a senha à toa).
const senhaRevelada = ref<string | null>(null)
// "limpar senha": o PATCH manda senha: null. Digitar uma senha nova vence.
const limparSenha = ref(false)

function resetSenhaState() {
  form.value.senha = ''
  senhaVisible.value = false
  senhaRevealing.value = false
  senhaRevelada.value = null
  limparSenha.value = false
}

function openNew() {
  form.value = emptyForm()
  modalEditing.value = null
  saveErr.value = null
  logoErr.value = null
  resetSenhaState()
  showModal.value = true
}

function openEdit(m: MarcaOut) {
  form.value = {
    nome: m.nome,
    inpi_status: m.inpi_status,
    usuario: m.usuario || '',
    senha: '',
    email: m.email || '',
    dominio_br: m.dominio_br || '',
    dominio: m.dominio || '',
    dono_dominio: m.dono_dominio || '',
    dominio_validade: m.dominio_validade || '',
    ativo: m.ativo,
  }
  modalEditing.value = m
  saveErr.value = null
  logoErr.value = null
  resetSenhaState()
  showModal.value = true
}

function closeModal() {
  showModal.value = false
  modalEditing.value = null
  // Zera a senha ao fechar — nada de plaintext sobrando no estado da tela.
  resetSenhaState()
}

async function toggleSenha() {
  if (senhaVisible.value) { senhaVisible.value = false; return }
  const m = modalEditing.value
  if (m && m.has_senha && !form.value.senha && !limparSenha.value) {
    senhaRevealing.value = true
    try {
      const r = await api<{ senha: string }>(`/api/marcas/${m.id}/senha`)
      form.value.senha = r.senha || ''
      senhaRevelada.value = form.value.senha
    } catch (e: any) { saveErr.value = apiErrMsg(e, MARCAS_ERROS); return }
    finally { senhaRevealing.value = false }
  }
  senhaVisible.value = true
}

function marcarLimparSenha() {
  limparSenha.value = true
  form.value.senha = ''
  senhaVisible.value = false
  senhaRevelada.value = null
}

// Corpo do POST/PATCH: texto vazio → null; validade "" → null; `senha` só
// entra quando digitada (e diferente da salva revelada) — ou null quando o
// usuário pediu pra limpar. `ativo` só no editar (criar nasce ativa).
// M-150 / M-152: empresa, site, classe, função, tipo e obs NUNCA vão (nem
// vazios): continuam guardados como estão. M-151: no editar, o INPI só vai
// se a pessoa mexeu nas caixinhas (indeferido/expirado não viram
// nao_registrado sozinhos); no criar, vai sempre (nenhuma = nao_registrado).
function buildBody(
  f: MarcaForm,
  opts: { editing: boolean; limpar: boolean; senhaSalva: string | null; inpiAntes?: string | null },
): Record<string, unknown> {
  const t = (s: string) => s.trim() || null
  const body: Record<string, unknown> = {
    nome: f.nome.trim(),
    usuario: t(f.usuario),
    email: t(f.email),
    dominio_br: t(f.dominio_br),
    dominio: t(f.dominio),
    dono_dominio: t(f.dono_dominio),
    dominio_validade: f.dominio_validade || null,
  }
  if (!opts.editing || f.inpi_status !== opts.inpiAntes) body.inpi_status = f.inpi_status
  if (opts.editing) body.ativo = f.ativo
  if (f.senha) {
    if (f.senha !== opts.senhaSalva) body.senha = f.senha
  } else if (opts.editing && opts.limpar) {
    body.senha = null
  }
  return body
}

async function saveModal() {
  if (!form.value.nome.trim()) { saveErr.value = 'Informe o nome'; return }
  saving.value = true
  saveErr.value = null
  const m = modalEditing.value
  try {
    const body = buildBody(form.value, {
      editing: !!m, limpar: limparSenha.value, senhaSalva: senhaRevelada.value, inpiAntes: m?.inpi_status ?? null,
    })
    if (m) {
      const updated = await api<MarcaOut>(`/api/marcas/${m.id}`, { method: 'PATCH', body })
      if (updated.ativo === !showInativas.value) applyRow(updated)
      else items.value = items.value.filter((x) => x.id !== m.id) // trocou de aba
      hideSenha(m.id)
    } else {
      const created = await api<MarcaOut>('/api/marcas', { method: 'POST', body })
      if (!showInativas.value) {
        items.value = [...items.value, created].sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }))
      }
    }
    closeModal()
  } catch (e: any) {
    saveErr.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    saving.value = false
  }
}

// =========================================================== logo (modal de edição)
// O logo não passa pelo form: o PUT multipart sobe na hora em que o arquivo é
// escolhido (spinner no botão) e a linha/modal recarregam com o MarcaOut que
// volta. O ui <Input> não suporta type=file, daí o <input> nativo escondido
// disparado pelo botão "Escolher logo" (padrão de logistica/chamados). Em
// "Nova marca" ainda não há id — o modal só avisa pra salvar antes.

// Mesmos limites do backend (routers/marcas.py: ≤ 1 MB, png/jpeg/gif pelos
// magic bytes) — checar aqui evita subir 5 MB pra receber um 413.
const LOGO_MAX_BYTES = 1_048_576
const LOGO_TIPOS = ['image/png', 'image/jpeg', 'image/gif']
const LOGO_ACCEPT = LOGO_TIPOS.join(',')

const logoInputRef = ref<HTMLInputElement | null>(null)
const logoBusy = ref(false)
const logoErr = ref<string | null>(null)

// null = pode subir; senão a mensagem (mesmos textos do MARCAS_ERROS). Tipo
// vazio (navegador não soube) passa — o backend valida pelos magic bytes.
function checkLogoFile(f: { size: number; type: string }): string | null {
  if (f.size > LOGO_MAX_BYTES) return MARCAS_ERROS.logo_too_large
  if (f.type && !LOGO_TIPOS.includes(f.type)) return MARCAS_ERROS.logo_tipo_invalido
  return null
}

function pickLogo() {
  if (logoBusy.value) return
  logoInputRef.value?.click()
}

function onLogoChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // permite escolher o mesmo arquivo de novo
  if (file) void uploadLogo(file)
}

async function uploadLogo(file: File) {
  const m = modalEditing.value
  if (!m || logoBusy.value) return
  const msg = checkLogoFile(file)
  if (msg) { logoErr.value = msg; return }
  logoBusy.value = true
  logoErr.value = null
  try {
    const fd = new FormData()
    fd.append('file', file)
    const updated = await api<MarcaOut>(`/api/marcas/${m.id}/logo`, { method: 'PUT', body: fd })
    modalEditing.value = applyRow(updated)
  } catch (e: any) {
    logoErr.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    logoBusy.value = false
  }
}

async function removeLogo() {
  const m = modalEditing.value
  if (!m || !m.has_logo || logoBusy.value) return
  if (!confirm(`Remover o logo de "${m.nome}"?`)) return
  logoBusy.value = true
  logoErr.value = null
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${m.id}/logo`, { method: 'DELETE' })
    modalEditing.value = applyRow(updated)
  } catch (e: any) {
    logoErr.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    logoBusy.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-414 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue). Barra da esquerda:
         busca de 384 × 28px com a lupa (em tela menor, a largura que couber) | Inativas (ligado =
         cheio na cor do tema) | Atualizar | + Nova marca. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="search"
            type="text"
            placeholder="buscar marca, domínio"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :class="{ 'btn-primary': showInativas }"
          :disabled="loading"
          :title="showInativas ? 'Voltar às marcas ativas' : 'Ver marcas inativas'"
          data-acao="inativas"
          @click="toggleInativas"
        >
          <Archive class="size-4 mr-1" /> {{ showInativas ? 'Ativas' : 'Inativas' }}
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="load">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
        <button v-if="canEdit" type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="showModal" data-acao="nova-marca" @click="openNew">
          <Plus class="size-4 mr-1" /> Nova marca
        </button>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- Células com recuo 6px 8px, linhas de 32px. Os menus do INPI e da Classe vão para o <body>
         (PopoverPortal): a moldura não os corta; o botão da célula é a âncora (o menu abre 6px
         abaixo dele = logo abaixo da célula).
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas (Senha sem mono), tudo
         no centro e só a 1ª coluna (Marca) à esquerda, sem linha vertical; uma moldura só, a de
         fora (0,75px, raio 4px). Saíram a borda, o fundo cinza, o hover, o negrito, o cinza e o
         alinhamento próprios das células, que venciam os comuns. Ficam o contorno azul de
         edição, o verde ao gravar, a validade vermelha/âmbar e os selos de Ativo.
         M-414 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 290px) e nunca menos de 240px. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]">
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="col in COLS"
              :key="col.key"
              class="px-2 py-2"
              :class="col.th"
            >{{ col.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !items.length">
            <td :colspan="COLS.length" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!filtered.length">
            <td :colspan="COLS.length" class="text-center py-8 text-xs text-muted-foreground">
              nenhuma marca{{ showInativas ? ' inativa' : '' }}{{ search ? ' encontrada' : ' cadastrada' }}
            </td>
          </tr>

          <tr v-for="row in filtered" :key="row.id" class="h-8" :data-marca="row.nome">
            <template v-for="col in COLS" :key="col.key">
              <!-- texto editável inline (nome, usuário, e-mail, domínios, dono) -->
              <td
                v-if="col.kind === 'text'"
                class="px-2 py-1.5"
                :class="[
                  col.truncate ? 'max-w-[240px]' : '',
                  canEdit ? 'cursor-pointer' : '',
                  {
                    'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, col.key),
                    'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, col.key),
                    'opacity-50': col.key === 'nome' && !row.ativo,
                  },
                ]"
                :title="col.truncate ? (cell(row, col.key) || '') : (col.key === 'nome' ? row.slug : undefined)"
                @click="!isEditing(row.id, col.key) && startEdit(row, col.key)"
              >
                <input
                  v-if="isEditing(row.id, col.key)"
                  :ref="setEditInputRef"
                  v-model="editValue" type="text"
                  class="w-full text-xs bg-transparent outline-none"
                  :class="col.key === 'nome' ? undefined : 'text-center'"
                  @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
                />
                <!-- Marca: miniatura do logo antes do nome (só quando tem; 20px para a linha ficar em 32px) -->
                <span v-else-if="col.key === 'nome'" class="flex items-center gap-1.5">
                  <img
                    v-if="row.has_logo"
                    :src="logoSrc(row)"
                    :alt="`logo ${row.nome}`"
                    class="h-5 max-w-[64px] rounded object-contain shrink-0"
                  />
                  <span class="truncate">{{ row.nome }}</span>
                </span>
                <span
                  v-else
                  :class="{ 'block truncate': col.truncate, 'text-muted-foreground': !cell(row, col.key) }"
                >
                  {{ cell(row, col.key) || '—' }}
                </span>
              </td>

              <!-- M-151 INPI: texto simples ("Aguardando" / "Registrado"; o resto "—"), sem selo nem
                   cor. Com edit, o clique abre logo abaixo da célula as duas caixinhas (escolha única). -->
              <td
                v-else-if="col.kind === 'inpi'"
                class="px-2 py-1.5"
                :class="{
                  'ring-2 ring-blue-500 ring-inset': inpiAberto === row.id,
                  'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'inpi_status'),
                }"
                data-coluna="inpi"
              >
                <PopoverRoot v-if="canEdit" :open="inpiAberto === row.id" @update:open="(v) => abrirInpi(row, v)">
                  <PopoverTrigger as-child>
                    <button type="button" class="block w-full text-center" :title="`INPI de ${row.nome}`" data-acao="inpi">
                      {{ inpiTexto(row.inpi_status) }}
                    </button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="6"
                      :collision-padding="8"
                      data-menu-inpi
                      class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                    >
                      <label
                        v-for="o in INPI_OPCOES"
                        :key="o.valor"
                        class="flex cursor-pointer items-center gap-2 rounded px-1 text-xs font-normal leading-6 text-foreground hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="row.inpi_status === o.valor"
                          :data-valor="o.valor"
                          @change="escolherInpi(row, o.valor)"
                        />
                        {{ o.label }}
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <span v-else>{{ inpiTexto(row.inpi_status) }}</span>
              </td>

              <!-- M-152 Classe: as classes do INPI em ordem numérica ("9, 18, 35"; sem classe "—"), sem
                   quebrar linha. Com edit, o clique abre a grade 1–45 (até 6); cada caixinha grava. -->
              <td
                v-else-if="col.kind === 'classes'"
                class="px-2 py-1.5 whitespace-nowrap"
                :class="{
                  'ring-2 ring-blue-500 ring-inset': classesAberto === row.id,
                  'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'classes_inpi'),
                }"
                data-coluna="classes"
              >
                <PopoverRoot v-if="canEdit" :open="classesAberto === row.id" @update:open="(v) => abrirClasses(row, v)">
                  <PopoverTrigger as-child>
                    <button type="button" class="block w-full text-center whitespace-nowrap" :title="`Classes do INPI de ${row.nome}`" data-acao="classes">
                      {{ classesTexto(row.classes_inpi) }}
                    </button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="6"
                      :collision-padding="8"
                      data-menu-classes
                      class="z-[70] w-[330px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                    >
                      <div class="px-1 pb-1 text-xs text-muted-foreground" data-contador-classes>
                        Classes do INPI — até {{ CLASSES_LIMITE }} ({{ (row.classes_inpi ?? []).length }} de {{ CLASSES_LIMITE }})
                      </div>
                      <div class="grid grid-cols-5 border-t pt-1">
                        <label
                          v-for="n in CLASSES_INPI"
                          :key="n"
                          class="flex items-center gap-2 rounded px-1 text-xs font-normal leading-6"
                          :class="classeTravada(row, n) ? 'cursor-default text-gray-400' : 'cursor-pointer text-foreground hover:bg-muted/50'"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="(row.classes_inpi ?? []).includes(n)"
                            :disabled="classeTravada(row, n)"
                            :data-classe="n"
                            @change="alternarClasse(row, n)"
                          />
                          {{ n }}
                        </label>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <span v-else>{{ classesTexto(row.classes_inpi) }}</span>
              </td>

              <!-- senha: nunca inline; olho/copiar só com edit (GET /senha exige edit) -->
              <td v-else-if="col.kind === 'senha'" class="px-2 py-1.5">
                <div class="flex items-center justify-center gap-1 group">
                  <span
                    class="truncate flex-1 text-center"
                    :class="{ 'text-muted-foreground': !row.has_senha }"
                  >
                    {{ row.has_senha ? (revealed.has(row.id) ? (revealedPasswords.get(row.id) || '••••') : '••••••••') : '—' }}
                  </span>
                  <button
                    v-if="row.has_senha && canEdit"
                    type="button"
                    class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                    :title="revealed.has(row.id) ? 'Ocultar' : 'Mostrar senha'"
                    @click="toggleReveal(row.id)"
                  >
                    <EyeOff v-if="revealed.has(row.id)" class="h-3 w-3" />
                    <Eye v-else class="h-3 w-3" />
                  </button>
                  <button
                    v-if="row.has_senha && canEdit"
                    type="button"
                    class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                    :title="copiedId === row.id ? 'Copiado!' : 'Copiar senha'"
                    @click="copySenha(row.id)"
                  >
                    <Check v-if="copiedId === row.id" class="h-3 w-3 text-emerald-600" />
                    <Copy v-else class="h-3 w-3" />
                  </button>
                </div>
              </td>

              <!-- validade do domínio: vermelho vencida, âmbar < 90 dias; edita no modal -->
              <td
                v-else-if="col.kind === 'validade'"
                class="px-2 py-1.5 whitespace-nowrap"
                :class="validadeClass(row.dominio_validade)"
                :title="row.dominio_validade ? `${daysUntil(row.dominio_validade)} dia(s)` : ''"
              >
                {{ fmtDate(row.dominio_validade) }}{{ validadeVencida(row.dominio_validade) ? ' (vencida)' : '' }}
              </td>

              <!-- ativo: botão-pill do SegmentRow (toggle PATCH {ativo}) -->
              <td v-else-if="col.kind === 'ativo'" class="px-2 py-1.5">
                <button
                  v-if="canEdit"
                  type="button"
                  class="px-2 py-0.5 rounded text-[11px] font-medium disabled:opacity-50"
                  :class="row.ativo
                    ? 'bg-emerald-100 dark:bg-emerald-900/40 text-emerald-700 dark:text-emerald-300'
                    : 'bg-muted text-muted-foreground'"
                  :disabled="ativoBusy.has(row.id)"
                  :title="row.ativo ? 'Inativar marca' : 'Reativar marca'"
                  @click="toggleAtivo(row)"
                >
                  {{ row.ativo ? 'ativa' : 'inativa' }}
                </button>
                <span v-else class="text-[11px]" :class="row.ativo ? 'text-emerald-600' : 'text-muted-foreground'">
                  {{ row.ativo ? 'sim' : 'não' }}
                </span>
              </td>

              <!-- ações: lápis abre o modal, lixeira exclui (cascateia nas redes sociais e nos e-mails) -->
              <td v-else-if="col.kind === 'acoes'" class="px-1 py-1 whitespace-nowrap">
                <button
                  v-if="canEdit"
                  type="button"
                  class="p-1 text-muted-foreground hover:text-foreground hover:bg-muted rounded"
                  :title="`Editar ${row.nome}`"
                  @click="openEdit(row)"
                >
                  <Pencil class="h-3 w-3" />
                </button>
                <button
                  v-if="canDelete"
                  type="button"
                  class="p-1 text-destructive hover:bg-destructive/10 rounded"
                  :title="`Excluir ${row.nome}`"
                  @click="remove(row)"
                >
                  <Trash2 class="h-3 w-3" />
                </button>
              </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- modal Nova marca / Editar marca -->
    <div v-if="showModal" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="closeModal">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ modalEditing ? 'Editar marca' : 'Nova marca' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="closeModal">
            <X class="size-4" />
          </Button>
        </div>

        <!-- Logo: sobe na hora (PUT multipart) — só depois da marca existir -->
        <div class="rounded-md border bg-muted/30 px-3 py-2">
          <div class="flex items-center gap-3">
            <Label class="shrink-0">Logo</Label>
            <template v-if="modalEditing">
              <img
                v-if="modalEditing.has_logo"
                :src="logoSrc(modalEditing)"
                :alt="`logo ${modalEditing.nome}`"
                class="h-12 max-w-[160px] rounded border bg-white object-contain"
              />
              <span v-else class="text-xs text-muted-foreground">sem logo</span>
              <input
                ref="logoInputRef"
                type="file"
                :accept="LOGO_ACCEPT"
                class="hidden"
                :disabled="logoBusy"
                @change="onLogoChange"
              />
              <Button size="sm" variant="outline" class="ml-auto" :disabled="logoBusy" @click="pickLogo">
                <Loader2 v-if="logoBusy" class="size-4 mr-1 animate-spin" />
                <Upload v-else class="size-4 mr-1" />
                {{ modalEditing.has_logo ? 'Trocar logo' : 'Escolher logo' }}
              </Button>
              <Button
                v-if="modalEditing.has_logo"
                size="sm"
                variant="ghost"
                class="text-destructive"
                :disabled="logoBusy"
                @click="removeLogo"
              >
                <Trash2 class="size-4 mr-1" /> Remover logo
              </Button>
            </template>
            <span v-else class="text-xs text-muted-foreground">salve a marca para enviar o logo</span>
          </div>
          <p class="text-[11px] text-muted-foreground mt-1">
            PNG, JPG ou GIF até 1 MB — usada na assinatura dos e-mails e na miniatura da lista.
          </p>
          <p v-if="logoErr" class="text-xs text-red-500 mt-1">erro: {{ logoErr }}</p>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <Label>Nome *</Label>
            <Input v-model="form.nome" required placeholder="poofy" @keydown.enter="saveModal" />
          </div>
          <!-- M-151: as mesmas duas caixinhas da célula, sem cor (marca nova: nenhuma marcada). -->
          <div data-campo="inpi">
            <Label>INPI</Label>
            <div class="flex h-10 items-center gap-4">
              <label v-for="o in INPI_OPCOES" :key="o.valor" class="flex cursor-pointer items-center gap-2 text-sm font-normal">
                <input
                  type="checkbox"
                  class="size-4 shrink-0"
                  :checked="form.inpi_status === o.valor"
                  :data-valor="o.valor"
                  @change="escolherInpiNoForm(o.valor)"
                />
                {{ o.label }}
              </label>
            </div>
          </div>
          <div>
            <Label>Usuário</Label>
            <Input v-model="form.usuario" autocomplete="off" />
          </div>
          <div>
            <div class="flex items-center justify-between">
              <Label>Senha</Label>
              <button
                v-if="modalEditing?.has_senha && !limparSenha"
                type="button"
                class="text-[11px] text-muted-foreground hover:text-destructive underline underline-offset-2"
                title="Remove a senha salva ao salvar"
                @click="marcarLimparSenha"
              >
                limpar senha
              </button>
            </div>
            <div class="relative">
              <Input
                v-model="form.senha"
                type="text"
                autocomplete="off"
                data-1p-ignore
                data-lpignore="true"
                data-form-type="other"
                name="marca-secret"
                class="pr-9"
                :style="senhaVisible ? undefined : { WebkitTextSecurity: 'disc' }"
                :placeholder="modalEditing ? (limparSenha ? 'será removida ao salvar' : 'branco = manter') : ''"
              />
              <button
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground disabled:opacity-50"
                :disabled="senhaRevealing"
                :title="senhaVisible ? 'ocultar' : 'ver senha salva'"
                @click="toggleSenha"
              >
                <Loader2 v-if="senhaRevealing" class="size-4 animate-spin" />
                <EyeOff v-else-if="senhaVisible" class="size-4" />
                <Eye v-else class="size-4" />
              </button>
            </div>
            <p v-if="limparSenha" class="text-[11px] text-amber-600 dark:text-amber-400 mt-1">
              a senha salva será removida ao salvar ·
              <button type="button" class="underline underline-offset-2" @click="limparSenha = false">desfazer</button>
            </p>
          </div>
          <div>
            <Label>E-mail</Label>
            <Input v-model="form.email" type="email" autocomplete="off" />
          </div>
          <div>
            <Label>Dono do domínio</Label>
            <Input v-model="form.dono_dominio" placeholder="omar, jessica…" />
          </div>
          <div>
            <Label>Domínio .br</Label>
            <Input v-model="form.dominio_br" placeholder="marca.com.br, marca.net.br" />
          </div>
          <div>
            <Label>Domínio</Label>
            <Input v-model="form.dominio" placeholder="marca.com" />
          </div>
          <div>
            <Label>Validade do domínio</Label>
            <Input v-model="form.dominio_validade" type="date" />
          </div>
        </div>
        <!-- M-150 / M-152: saíram Empresa e Site (editados em Cadastros › E-mails), Classe (marcada
             na tabela), Função, Tipo e Observação (ficam guardados). -->

        <!-- Fone/e-mail das redes e do SAC: só informação — o dono é a aba Redes Sociais -->
        <p v-if="modalEditing" class="text-xs text-muted-foreground">
          Redes / SAC:
          <span :class="{ italic: !modalEditing.sac_fone }">{{ modalEditing.sac_fone ? fmtFone(modalEditing.sac_fone) : 'sem fone' }}</span>
          ·
          <span :class="{ italic: !modalEditing.sac_email }">{{ modalEditing.sac_email || 'sem e-mail' }}</span>
          ·
          <NuxtLink to="/cadastros/redes-sociais" class="underline underline-offset-2 hover:text-foreground">editar em Redes Sociais</NuxtLink>
        </p>

        <label v-if="modalEditing" class="flex items-center gap-2 text-sm">
          <input v-model="form.ativo" type="checkbox" /> marca ativa
        </label>

        <div v-if="saveErr" class="text-sm text-red-500">erro: {{ saveErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="closeModal">cancelar</Button>
          <Button :disabled="saving || !form.nome.trim()" @click="saveModal">
            {{ saving ? 'salvando…' : (modalEditing ? 'Salvar' : 'Criar') }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
