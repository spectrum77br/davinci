<script setup lang="ts">
import type { IpCelularAlvo } from '~/lib/ipCelular'
import { vMenuCelula } from '~/lib/menuCelula'
import { fmtPct } from '~/lib/nfse'
import { PCT_EMPRESA_DICA, lerPctEmpresa, pctNormal, pctParaCampo } from '~/lib/percentualEmpresa'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { ref, computed, reactive, watch, nextTick } from 'vue'
import { Plus, RefreshCw, Search, X, ExternalLink, Trash2, Lock, SlidersHorizontal, ShieldCheck, KeyRound, Download, Pencil, Upload, Eye, EyeOff, Smartphone } from 'lucide-vue-next'
import {
  MARKETPLACES,
  MARKETPLACE_SHORT,
  STORE_STATUS_LABELS,
  STORE_STATUS_CLASSES,
  type Marketplace,
  type StoreStatus,
} from '~/composables/useMarketplaces'

// M-757 (Prévia 144, 12/12/2026): MARKETPLACES e MARKETPLACE_SHORT vêm do cadastro Cadastros › Contas ›
// Plataforma (useMarketplaces lê o usePlataformas): uma coluna por plataforma, na ordem do cadastro, com o Nome
// do cadastro ("AliExpress", "TikTok"); plataforma nova = coluna nova. As opções do filtro seguem a lista (A–Z).
const marketplaceOptions = computed(() => [...MARKETPLACES].sort((a, b) =>
  (MARKETPLACE_SHORT[a] ?? a).localeCompare(MARKETPLACE_SHORT[b] ?? b, 'pt-BR'),
))

definePageMeta({ middleware: ['permission'], permission: { resource: 'empresa', action: 'view' } })

type GridStoreCell = {
  id: string | null
  status: StoreStatus
  label: string
  integration_id: string | null
  bling_store_id: number | null
  from_store_info?: boolean
}

type CompanyOut = {
  id: string
  razao_social: string
  apelido: string
  responsavel_id: string | null
  responsavel_nome: string | null
  uf: string | null
  cnpj: string | null
  inscricao_estadual: string | null
  site_url: string | null
  operacao: string | null
  contabilidade: string | null
  // % padrão das notas de serviço de percentual ("0.5000" = 0,5%).
  percentual_servico?: string | null
  ip: string | null
  // O que o serviço do Mac confirmou no AdsPower (só leitura).
  ip_adspower: string | null
  ip_adspower_em: string | null
  ip_adspower_erro: string | null
  // Só o sinal de que porta/usuário/senha do proxy estão cadastrados.
  proxy_configurado?: boolean
  obs: string | null
  enabled_marketplaces: string[]
  created_at: string
  updated_at: string
}

// Resumo do certificado digital que a tabela recebe — só vem para admin, e
// nunca traz o arquivo nem a senha (esses ficam nas rotas de certificado).
type CertificadoResumo = {
  id: string
  filename: string
  has_password: boolean
  expires_at: string | null
  total: number
}

type GridRow = {
  company: CompanyOut
  stores: Record<string, GridStoreCell | null>
  certificado?: CertificadoResumo | null
}
type GridOut = { marketplaces: string[]; rows: GridRow[] }

type StoreInfoLite = {
  id: string
  account_name: string | null
  cpf_name: string | null
  platform: string
  phone: string | null
  email: string | null
  server: string | null
}

const { api } = useApi()

// ---------- senha extra (a mesma do Valuation) ----------
// Eduardo, 25/09/2026: "senha segura porque tem informações que muita gente
// não pode ver". O servidor recusa os dados sem a chave; esta trava só mostra
// o cadeado e manda a chave em toda chamada.
const trava = useSenhaExtra('empresas', '/api/companies/unlock', 'X-Empresas-Token', /^\/companies(\/|$)/)

async function apiE<T = any>(path: string, opts: any = {}): Promise<T> {
  try {
    return await api<T>(path, { ...opts, headers: { ...(opts.headers || {}), ...trava.headers() } })
  } catch (e: any) {
    // Venceu no meio do uso: volta para o cadeado em vez de mostrar erro.
    if (trava.eTravamento(e)) bloquear()
    throw e
  }
}

function bloquear() {
  trava.trancar()
  grid.value = null
}

// "Usar este IP no celular" (16/11/2026): a janela é o IpCelularPainel. Só
// para admin e para empresa com o proxy inteiro (porta, usuário e senha).
const ipCelular = ref<IpCelularAlvo | null>(null)
function abrirIpCelular(row: GridRow) {
  ipCelular.value = { company_id: row.company.id, titulo: row.company.apelido }
}
const grid = ref<GridOut | null>(null)
const storeInfos = ref<StoreInfoLite[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const filterMk = ref<string>('')
const filterUf = ref<string>('')
const filterResponsavel = ref<string>('')
const filterContabilidade = ref<string>('')
// Valor interno do filtro para empresa com a contabilidade em branco — usar
// string vazia colidiria com a opção "todas".
const SEM_CONTABILIDADE = '__sem__'
const search = ref<string>('')
const showMobileFilters = ref(false)
const mobileTableView = ref(false)
function mobileStoreStatus(status: StoreStatus): string {
  return { active: 'Ativa', inactive: 'Inativa', closing: 'Fechar', banned: 'Banida', pending: 'Pendente', under_review: 'Em análise' }[status]
}
async function openCompanyTable(row: GridRow) {
  mobileTableView.value = true
  await nextTick()
  document.getElementById(`company-row-${row.company.id}`)?.scrollIntoView({ block: 'center', inline: 'start' })
}
const showNew = ref(false)

const canEdit = useCan('empresa', 'edit')
const canDelete = useCan('empresa', 'delete')
// Certificado digital é só de admin (mesma regra das rotas de certificado).
const isAdmin = useIsAdmin()

// Compara nomes de conta ignorando espaços e maiúsculas ("dream 2" == "dream2")
// — mesmo normalizador do backend (companies.py/_norm_conta).
const normConta = (s: string | null | undefined) => (s || '').replace(/\s+/g, '').toLowerCase()

async function refresh() {
  loading.value = true
  error.value = null
  try {
    const [gridRes, storeRes] = await Promise.all([
      apiE<GridOut>('/api/companies/grid'),
      apiE<StoreInfoLite[]>('/api/pricing/store-info').catch(() => [] as StoreInfoLite[]),
    ])
    grid.value = gridRes
    storeInfos.value = storeRes
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}
// Sem `await refresh()` no carregamento: a chave só existe no navegador
// (sessionStorage), então a primeira carga acontece depois de montar a página.
// Carrega quando a chave aparece: já estava guardada na aba (iniciar) ou a
// pessoa acabou de digitar a senha. Não dá para esperar um aviso do cartão:
// ao desbloquear o cartão sai da tela, e o Vue descarta o aviso de componente
// que já saiu — a tabela ficava vazia (25/09/2026).
watch(() => trava.token.value, (agora, antes) => {
  if (agora && !antes) {
    // M-569: a grade abre sempre sem nada marcado e sem o aviso da última lixeira (a chave que
    // venceu no meio dela deixaria o aviso de antes do cadeado).
    selecao.limpar()
    selecao.fecharResultado()
    refresh()
  }
  // Trancou (os 15 min venceram): a senha de certificado digitada e não
  // confirmada não pode ficar na memória da página esperando o próximo.
  if (!agora && antes) {
    fecharCertificado()
    fecharProxy()
    ipCelular.value = null
    // M-569: trancou com empresas marcadas (ou a janela de excluir aberta): fecha e desmarca.
    selecao.fechar()
    selecao.limpar()
  }
})
// A lista e a ficha dividem a chave: vindo de uma para a outra ela já existe
// e o observador acima não dispara, então carrega aqui.
onMounted(() => { if (trava.iniciar()) refresh() })

// Responsáveis conhecidos (para o filtro e para o autocompletar do campo),
// tirados da própria grade — o Responsável é um dado DA EMPRESA.
// Contabilidades existentes + QUANTAS empresas em cada uma. A contagem sai da
// grade inteira, não das linhas filtradas: o número tem que dizer quantas
// existem, senão ele mudaria conforme o próprio filtro e não serviria de guia.
const contabilidadeOpts = computed(() => {
  const conta = new Map<string, number>()
  for (const r of grid.value?.rows || []) {
    const v = (r.company.contabilidade || '').trim()
    const chave = v || SEM_CONTABILIDADE
    conta.set(chave, (conta.get(chave) || 0) + 1)
  }
  return Array.from(conta.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'pt-BR'))
    .map(([valor, total]) => ({ valor, total }))
})

const responsaveisOpts = computed(() => {
  const set = new Set<string>()
  for (const r of grid.value?.rows || []) {
    const n = (r.company.responsavel_nome || '').trim()
    if (n) set.add(n)
  }
  return Array.from(set).sort((a, b) => a.localeCompare(b, 'pt-BR'))
})

const filteredRows = computed(() => {
  if (!grid.value) return []
  let rows = grid.value.rows
  if (filterUf.value) rows = rows.filter(r => (r.company.uf || '').toUpperCase() === filterUf.value.toUpperCase())
  if (filterMk.value) rows = rows.filter(r => r.stores[filterMk.value] != null)
  if (filterResponsavel.value) {
    rows = rows.filter(r => (r.company.responsavel_nome || '').trim() === filterResponsavel.value)
  }
  if (filterContabilidade.value) {
    rows = rows.filter((r) => {
      const v = (r.company.contabilidade || '').trim()
      return filterContabilidade.value === SEM_CONTABILIDADE ? !v : v === filterContabilidade.value
    })
  }
  if (search.value) {
    const q = search.value.toLowerCase()
    rows = rows.filter(r => {
      const resp = (r.company.responsavel_nome || '').toLowerCase()
      // Contabilidade e operação entram na busca porque é o movimento natural:
      // digitar "CT" ou "INTERMEDIAÇÃO" aqui e esperar a lista filtrar. Sem
      // isso a busca devolvia zero e parecia defeito.
      const contab = (r.company.contabilidade || '').toLowerCase()
      const oper = (r.company.operacao || '').toLowerCase()
      const ip = (r.company.ip || '').toLowerCase()
      return (
        r.company.razao_social.toLowerCase().includes(q) ||
        r.company.apelido.toLowerCase().includes(q) ||
        (r.company.cnpj || '').includes(q) ||
        resp.includes(q) ||
        contab.includes(q) ||
        oper.includes(q) ||
        ip.includes(q)
      )
    })
  }
  return rows
})

const rascunhoVazio = () => ({ razao_social: '', apelido: '', cnpj: '', uf: '', inscricao_estadual: '', site_url: '', operacao: '', contabilidade: '', percentual_servico: '', ip: '', obs: '' })
const draft = ref(rascunhoVazio())
const creating = ref(false)
const createErr = ref<string | null>(null)

// M-1123: o apelido (conta) vira minúscula enquanto se digita, com o cursor no mesmo lugar (como o
// Nome da M-986 em cadastro-financeiro.vue). Devolve o texto já em minúsculas.
function emMinusculas(e: Event): string {
  const alvo = e.target as HTMLInputElement
  const ini = alvo.selectionStart
  const fim = alvo.selectionEnd
  alvo.value = alvo.value.toLowerCase()
  if (ini !== null && fim !== null) alvo.setSelectionRange(ini, fim)
  return alvo.value
}

async function createCompany() {
  createErr.value = null
  const pct = lerPctEmpresa(draft.value.percentual_servico)
  if (!pct.ok) {
    createErr.value = pct.erro
    return
  }
  creating.value = true
  try {
    const body: Record<string, any> = {
      razao_social: draft.value.razao_social,
      apelido: draft.value.apelido.trim().toLowerCase(),
    }
    for (const k of ['cnpj', 'uf', 'inscricao_estadual', 'site_url', 'operacao', 'contabilidade', 'obs'] as const) {
      if (draft.value[k]) body[k] = draft.value[k]
    }
    if (draft.value.ip.trim()) body.ip = soOIp(draft.value.ip)
    if (pct.valor) body.percentual_servico = pct.valor
    await apiE('/api/companies', { method: 'POST', body })
    showNew.value = false
    draft.value = rascunhoVazio()
    await refresh()
  } catch (e: any) {
    // Two shapes: our HTTPException ({code: ...}) and Pydantic 422
    // (list of {loc, msg}). Surface the latter as "campo: motivo".
    const det = e?.data?.detail
    if (typeof det?.code === 'string' && det.code.startsWith('ip_')) {
      createErr.value = mensagemDeErro(e)
      return
    }
    if (Array.isArray(det)) {
      createErr.value = det.map((x: any) => {
        const field = Array.isArray(x?.loc) ? x.loc[x.loc.length - 1] : '?'
        const msg = (x?.msg || '').replace(/^Value error,\s*/i, '')
        return `${field}: ${msg}`
      }).join(' · ')
    } else {
      createErr.value = det?.code || e?.message || 'erro'
    }
  } finally {
    creating.value = false
  }
}

// ---------- inline Responsável edit ----------
// A chave é o ID DA EMPRESA, não o apelido: "dream 2" e "Dream 2" são duas
// empresas com o mesmo apelido normalizado — pelo apelido, clicar numa abria
// as duas e salvar numa escrevia na outra.
const editingResp = ref<string | null>(null) // company.id being edited
const respValue = ref('')
const respSaving = ref(false)
function startEditResp(row: GridRow) {
  if (!canEdit.value) return
  editingResp.value = row.company.id
  respValue.value = row.company.responsavel_nome || ''
}
function cancelEditResp() {
  editingResp.value = null
  respValue.value = ''
}
async function commitEditResp(row: GridRow) {
  if (editingResp.value !== row.company.id) return
  const next = respValue.value.trim()
  if (next === (row.company.responsavel_nome || '')) {
    cancelEditResp()
    return
  }
  respSaving.value = true
  try {
    // O Responsável é da EMPRESA: grava no cadastro dela e não depende de
    // existir loja. O responsável de cada LOJA continua na tela Lojas.
    await apiE(`/api/companies/${row.company.id}`, {
      method: 'PATCH',
      body: { responsavel_nome: next || null },
    })
    row.company.responsavel_nome = next || null
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    respSaving.value = false
    cancelEditResp()
  }
}

// ---------- generic inline edit for company text fields ----------
// percentual_servico: a porcentagem da empresa (lib/percentualEmpresa.ts) —
// edita como texto ("0,5") e vai para a API como "0.5".
type EditableField = 'razao_social' | 'apelido' | 'uf' | 'cnpj' | 'inscricao_estadual' | 'site_url' | 'operacao' | 'contabilidade' | 'percentual_servico' | 'ip'

const editingCell = ref<{ id: string; field: EditableField } | null>(null)
const editCellValue = ref('')
const editCellSaving = ref(false)
// Porcentagem digitada errada ("150", "0,5 porcento"): a célula fica aberta
// com o texto, com a borda vermelha, para só corrigir (Esc desiste).
const editCellInvalida = ref(false)

function startEditCell(row: GridRow, field: EditableField) {
  if (!canEdit.value) return
  largarPctInvalida()
  editingCell.value = { id: row.company.id, field }
  editCellValue.value = field === 'percentual_servico'
    ? pctParaCampo(row.company.percentual_servico)
    : (row.company[field] || '') as string
}
function cancelEditCell() {
  editingCell.value = null
  editCellValue.value = ''
  largarPctInvalida()
}
// Desistiu da % errada (Esc ou outra célula): a faixa de erro dela sai junto.
function largarPctInvalida() {
  if (!editCellInvalida.value) return
  editCellInvalida.value = false
  error.value = null
}
function isEditingCell(row: GridRow, field: EditableField) {
  return editingCell.value?.id === row.company.id && editingCell.value?.field === field
}
async function commitEditCell(row: GridRow, field: EditableField) {
  if (!isEditingCell(row, field)) return
  let next: string
  let prev: string
  if (field === 'percentual_servico') {
    const pct = lerPctEmpresa(editCellValue.value)
    if (!pct.ok) {
      error.value = pct.erro
      editCellInvalida.value = true
      return
    }
    // Corrigiu: a faixa não fica dizendo que a % está errada.
    largarPctInvalida()
    // "0,5" digitado e "0.5000" guardado são o mesmo número.
    next = pct.valor
    prev = pctNormal(row.company.percentual_servico)
  } else {
    next = field === 'ip' ? soOIp(editCellValue.value) : editCellValue.value.trim()
    // M-1123: o apelido vai sempre em minúsculas (o servidor grava assim).
    if (field === 'apelido') next = next.toLowerCase()
    prev = ((row.company[field] || '') as string).trim()
  }
  if (next === prev) return cancelEditCell()
  // razao_social and apelido are non-null on the server; refuse to blank them.
  if ((field === 'razao_social' || field === 'apelido') && !next) {
    error.value = `${field === 'razao_social' ? 'Razão social' : 'Apelido'} não pode ficar vazio.`
    return cancelEditCell()
  }
  editCellSaving.value = true
  try {
    const updated = await apiE<CompanyOut>(`/api/companies/${row.company.id}`, {
      method: 'PATCH',
      body: { [field]: next || null },
    })
    row.company[field] = updated[field] as any
    if (field === 'ip') {
      row.company.ip_adspower = updated.ip_adspower
      row.company.ip_adspower_em = updated.ip_adspower_em
      row.company.ip_adspower_erro = updated.ip_adspower_erro
      if (updated.ip && updated.ip !== updated.ip_adspower) ligarRelogio()
    }
    // Deu certo: a faixa de erro de uma tentativa anterior (ex.: IP repetido)
    // não pode continuar na tela dizendo que falhou.
    error.value = null
  } catch (e: any) {
    error.value = mensagemDeErro(e)
  } finally {
    editCellSaving.value = false
    cancelEditCell()
  }
}

// Traduz os erros que a pessoa consegue resolver sozinha. O resto segue como
// o código cru, como já era.
function mensagemDeErro(e: any, padrao = 'erro'): string {
  const d = e?.data?.detail
  if (d?.code === 'ip_exists') {
    return d.empresa
      ? `Esse IP já é da empresa ${d.empresa}. Cada empresa precisa de um IP só dela.`
      : 'Esse IP já é de outra empresa. Cada empresa precisa de um IP só dela.'
  }
  if (d?.code === 'ip_invalido') {
    return 'IP inválido. Use o formato 72.60.155.3 — pode colar a linha do proxy, fica só o IP.'
  }
  if (d?.code === 'ip_nao_publico') {
    return 'Esse é um IP de rede interna. Coloque o IP público de saída do proxy.'
  }
  if (d?.code === 'perfil_invalido') return 'Perfil do AdsPower inválido: use só o número (ex.: 61).'
  if (d?.code === 'perfil_de_outra_empresa') {
    return `O perfil ${d.perfil} já é da empresa ${d.empresa}. Um perfil só pode receber o proxy de uma empresa.`
  }
  if (d?.code === 'proxy_incompleto') return 'Para o robô usar o proxy, preencha porta, usuário e senha juntos (ou deixe os três vazios).'
  if (d?.code === 'ip_obrigatorio') return 'Coloque o IP do proxy.'
  if (d?.code === 'proxy_mudou_enquanto_editava') {
    return 'Alguém mudou este proxy enquanto você editava. Feche e abra de novo para ver o que está valendo.'
  }
  if (d?.code === 'ip_pelo_painel_proxy') {
    return 'Esta empresa tem proxy com usuário e senha: troque o IP pelo painel do proxy (a chave ao lado do IP), junto com o usuário e a senha novos.'
  }
  if (d?.code === 'certificado_repetido') {
    return `Esse arquivo já está cadastrado nesta empresa${d.filename ? ` (${d.filename})` : ''}. Para pôr a data ou a senha, use o lápis ao lado dele.`
  }
  if (d?.code === 'senha_incorreta') return 'Senha do certificado incorreta.'
  if (d?.code === 'senha_obrigatoria') return 'Digite a senha do certificado.'
  if (d?.code === 'muitas_tentativas') {
    return 'Muitas tentativas com a senha errada. Espere 15 minutos para tentar de novo.'
  }
  // Recusa do formulário (422): a API já escreve o motivo em português
  // (ex.: porcentagem acima de 100).
  if (Array.isArray(d)) {
    const motivos = d.map((x: any) => String(x?.msg || '').replace(/^Value error,\s*/i, '')).filter(Boolean)
    if (motivos.length) return motivos.join(' · ')
  }
  return d?.code || e?.message || padrao
}

// Fica só com o IP do que foi colado, ANTES de mandar para o servidor: a linha
// do proxy do AdsPower vem como "ip:porta:usuario:senha", e a senha do proxy
// não tem por que sair do navegador. O servidor repete a mesma limpeza.
function soOIp(texto: string): string {
  let s = (texto || '').trim()
  s = s.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '') // socks5://
  if (s.includes('@')) s = s.slice(s.lastIndexOf('@') + 1) // usuario:senha@
  if (s.startsWith('[')) {
    const fim = s.indexOf(']')
    return fim > 0 ? s.slice(1, fim) : s // [IPv6]:porta
  }
  const m = s.match(/^(\d{1,3}(?:\.\d{1,3}){3})(?::|$)/)
  return m ? m[1] : s // ip, ip:porta, ip:porta:usuario:senha
}

// ---------- IP (um por empresa) ----------
// O banco já recusa IP repetido; isto só pinta de vermelho se algum dado antigo
// escapou, para não passar despercebido.
const ipsRepetidos = computed(() => {
  const vezes = new Map<string, number>()
  for (const r of grid.value?.rows || []) {
    const ip = (r.company.ip || '').trim().toLowerCase()
    if (ip) vezes.set(ip, (vezes.get(ip) || 0) + 1)
  }
  return new Set([...vezes].filter(([, n]) => n > 1).map(([ip]) => ip))
})
function ipRepetido(row: GridRow) {
  const ip = (row.company.ip || '').trim().toLowerCase()
  return !!ip && ipsRepetidos.value.has(ip)
}

// ---------- IP no AdsPower ----------
// Quem aplica é o serviço do Mac, a cada minuto. A tela só mostra a situação.
type SituacaoAdspower = { simbolo: string; classe: string; texto: string }
function situacaoAdspower(c: CompanyOut): SituacaoAdspower | null {
  if (!c.ip) return null
  if (c.ip === c.ip_adspower) {
    const quando = c.ip_adspower_em ? new Date(c.ip_adspower_em).toLocaleString('pt-BR') : ''
    return { simbolo: '✓', classe: 'text-green-600', texto: `Já está no AdsPower${quando ? ` (desde ${quando})` : ''}` }
  }
  if (c.ip_adspower_erro) {
    return { simbolo: '✗', classe: 'text-red-600', texto: `Não foi para o AdsPower: ${c.ip_adspower_erro}. Tenta de novo sozinho em até 1 hora, ou na hora se você trocar o IP.` }
  }
  if (macSemResposta.value) {
    return { simbolo: '⏳', classe: 'text-amber-600', texto: 'O serviço do Mac ainda não aplicou (mais de 5 minutos). Ele pode estar desligado ou o AdsPower fechado.' }
  }
  return { simbolo: '⏳', classe: 'text-muted-foreground', texto: 'Indo para o AdsPower (leva até 1 minuto)' }
}
// Enquanto algum IP está a caminho, recarrega a tabela a cada 20 s para o
// relógio virar ✓ (ou ✗) sem a pessoa precisar apertar "recarregar". Para
// depois de 5 minutos: se o serviço do Mac está desligado, recarregar para
// sempre não resolve, e a tela passa a dizer isso.
const macSemResposta = ref(false)
let relogioAdspower: ReturnType<typeof setInterval> | null = null
let relogioDesde = 0
const algumIpACaminho = computed(() =>
  (grid.value?.rows || []).some(r => !!r.company.ip && r.company.ip !== r.company.ip_adspower && !r.company.ip_adspower_erro),
)
function pararRelogio() {
  if (relogioAdspower) clearInterval(relogioAdspower)
  relogioAdspower = null
}
// Recarrega só os dados, sem mexer na faixa de erro e sem atrapalhar quem está
// editando alguma coisa na tela.
async function recarregarEmSilencio() {
  if (!trava.token.value || loading.value || editingCell.value || editingResp.value || editingObs.value || certAberto.value || showNew.value) return
  try {
    grid.value = await apiE<GridOut>('/api/companies/grid')
  } catch {
    // silencioso: a tela continua com o que tem e tenta de novo em 20 s
  }
}
function ligarRelogio() {
  macSemResposta.value = false
  relogioDesde = Date.now()
  if (relogioAdspower) return
  relogioAdspower = setInterval(() => {
    if (Date.now() - relogioDesde > 5 * 60_000) {
      pararRelogio()
      macSemResposta.value = true
      return
    }
    recarregarEmSilencio()
  }, 20_000)
}
// `immediate`: se a página já abre com algum IP a caminho, liga na hora.
watch(algumIpACaminho, (sim) => {
  if (sim) ligarRelogio()
  else { pararRelogio(); macSemResposta.value = false }
}, { immediate: true })
onBeforeUnmount(pararRelogio)

// ---------- proxy da empresa ----------
// Eduardo (26/09/2026): "colocarmos usuário e senha, um toogle bem organizado,
// aí quando mudarmos o ip corrige corretamente e salva e já deixa no ar". O
// painel guarda IP, tipo, porta, usuário, senha e os perfis "extras" do
// AdsPower; o serviço do Mac testa o proxy e grava em todos os perfis da
// empresa (até 1 minuto). Só admin; a senha só aparece se a pessoa pedir.
// Um painel só, fora da tabela: filtrar ou recarregar a tabela não o fecha.
type PerfilDaEmpresa = { profile_no: string; nome: string | null; origem: 'loja' | 'extra'; compartilhado: boolean }
type ProxyDados = {
  ip: string | null
  tipo: string
  porta: number | null
  usuario: string | null
  tem_senha: boolean
  perfis_extras: string[]
  perfis: PerfilDaEmpresa[]
  sem_perfil: string[]
  ip_adspower: string | null
  ip_adspower_em: string | null
  ip_adspower_erro: string | null
  rev: number
}
const proxyAberto = ref<string | null>(null)
const proxyDados = ref<ProxyDados | null>(null)
const proxyForm = reactive({ ip: '', tipo: 'socks5', porta: '', usuario: '', senha: '' })
const proxyExtras = ref<string[]>([])
const proxyNovoExtra = ref('')
const proxyApagarSenha = ref(false)
const proxyMostrar = ref(false)
const proxySenhaVista = ref<string | null>(null)
const proxySalvando = ref(false)
const proxyErro = ref<string | null>(null)
const proxyAviso = ref<string | null>(null)
// A linha da tabela da empresa aberta (para o nome e a situação ao vivo).
const proxyLinha = computed(() => (grid.value?.rows || []).find(r => r.company.id === proxyAberto.value) || null)

function limparPainelProxy() {
  proxyDados.value = null
  Object.assign(proxyForm, { ip: '', tipo: 'socks5', porta: '', usuario: '', senha: '' })
  proxyExtras.value = []
  proxyNovoExtra.value = ''
  proxyApagarSenha.value = false
  proxyMostrar.value = false
  proxySenhaVista.value = null
  proxyErro.value = null
  proxyAviso.value = null
}
function preencherProxy(d: ProxyDados) {
  proxyDados.value = d
  Object.assign(proxyForm, {
    ip: d.ip || '',
    tipo: d.tipo || 'socks5',
    porta: d.porta ? String(d.porta) : '',
    usuario: d.usuario || '',
    senha: '',
  })
  proxyExtras.value = [...(d.perfis_extras || [])]
  proxyApagarSenha.value = false
}
async function abrirProxy(row: GridRow) {
  limparPainelProxy()
  proxyAberto.value = row.company.id
  const empresa = row.company.id
  try {
    const d = await apiE<ProxyDados>(`/api/companies/${empresa}/proxy`)
    if (proxyAberto.value === empresa) preencherProxy(d)
  } catch (e: any) {
    if (proxyAberto.value === empresa) proxyErro.value = mensagemDeErro(e, 'não foi possível ler o proxy')
  }
}
function fecharProxy() {
  limparPainelProxy()
  proxyAberto.value = null
}
// Colar a linha do proxy no campo IP ("ip:porta:usuario:senha", como o
// AdsPower exporta, ou "socks5://usuario:senha@ip:porta") separa nos campos:
// a senha vai para o campo de senha e nunca fica escrita no campo do IP.
function separarLinhaDoProxy(texto: string) {
  let s = (texto || '').trim()
  let tipo: string | null = null
  const esquema = s.match(/^([a-z][a-z0-9+.-]*):\/\//i)
  if (esquema) {
    const e = esquema[1].toLowerCase()
    tipo = e.startsWith('socks') ? 'socks5' : e.startsWith('http') ? 'http' : null
    s = s.slice(esquema[0].length)
  }
  let usuario: string | null = null
  let senha: string | null = null
  if (s.includes('@')) {
    const cred = s.slice(0, s.lastIndexOf('@'))
    s = s.slice(s.lastIndexOf('@') + 1)
    const i = cred.indexOf(':')
    usuario = i >= 0 ? cred.slice(0, i) : cred
    senha = i >= 0 ? cred.slice(i + 1) : null
  }
  const m = s.match(/^(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(?::([^:]*)(?::([\s\S]*))?)?$/)
  if (!m) return null
  if (m[3] !== undefined) usuario = m[3]
  if (m[4] !== undefined) senha = m[4]
  return { ip: m[1], porta: m[2] || null, usuario, senha, tipo }
}
watch(() => proxyForm.ip, (texto) => {
  if (!/[:@]/.test(texto || '')) return
  const l = separarLinhaDoProxy(texto)
  if (!l) return
  proxyForm.ip = l.ip
  if (l.porta) proxyForm.porta = l.porta
  if (l.usuario) proxyForm.usuario = l.usuario
  if (l.senha) {
    proxyForm.senha = l.senha
    proxyApagarSenha.value = false
  }
  if (l.tipo) proxyForm.tipo = l.tipo
  if (l.usuario || l.senha) proxyAviso.value = 'Linha do proxy separada nos campos. Confira e clique em Salvar e aplicar.'
})
// Marcar "apagar a senha guardada" descarta a que estiver digitada.
watch(proxyApagarSenha, (apagar) => {
  if (apagar) proxyForm.senha = ''
})
function adicionarExtras() {
  proxyErro.value = null
  const numeros = proxyNovoExtra.value.split(/[\s,;]+/).map(x => x.replace(/^[nN#]/, '').trim()).filter(Boolean)
  for (const n of numeros) {
    if (!/^\d{1,6}$/.test(n)) {
      proxyErro.value = 'Perfil do AdsPower inválido: use só o número (ex.: 61).'
      return
    }
    if (!proxyExtras.value.includes(n)) proxyExtras.value.push(n)
  }
  proxyNovoExtra.value = ''
}
function removerExtra(n: string) {
  proxyExtras.value = proxyExtras.value.filter(x => x !== n)
}
// Como mostrar um perfil extra: o nome dele no AdsPower, ⚠ se também é de
// outra empresa, ⚠ se o número não existe lá, e "novo" antes de salvar.
function chipDoExtra(n: string): { classe: string; titulo: string; marca: string } {
  const d = proxyDados.value
  const p = d?.perfis.find(x => x.profile_no === n)
  if (p?.compartilhado) {
    return { classe: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300', titulo: `${p.nome || ''} — também é de outra empresa: o robô NÃO troca`, marca: ' ⚠' }
  }
  if (p) return { classe: 'bg-primary/10 text-primary', titulo: `${p.nome || 'perfil extra'}`, marca: '' }
  if (d?.perfis_extras.includes(n)) {
    return { classe: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300', titulo: 'Esse número não existe no AdsPower — confira', marca: ' ⚠' }
  }
  return { classe: 'bg-primary/10 text-primary', titulo: 'Novo: salve para conferir no AdsPower', marca: ' (novo)' }
}
async function verSenhaProxy() {
  const empresa = proxyAberto.value
  if (!empresa) return
  proxyErro.value = null
  try {
    const r = await apiE<{ senha: string | null }>(`/api/companies/${empresa}/proxy/senha`)
    if (proxyAberto.value === empresa) proxySenhaVista.value = r.senha || '(nenhuma senha guardada)'
  } catch (e: any) {
    if (proxyAberto.value === empresa) proxyErro.value = mensagemDeErro(e, 'não foi possível mostrar a senha')
  }
}
async function salvarProxy() {
  const empresa = proxyAberto.value
  const antes = proxyDados.value
  if (proxySalvando.value || !empresa || !antes) return
  proxyErro.value = null
  proxyAviso.value = null
  if (proxyNovoExtra.value.trim()) adicionarExtras()
  if (proxyErro.value) return
  const ip = soOIp(proxyForm.ip)
  const porta = proxyForm.porta.trim() ? Number(proxyForm.porta.trim()) : null
  if (porta !== null && (!Number.isInteger(porta) || porta < 1 || porta > 65535)) {
    proxyErro.value = 'Porta inválida (1 a 65535).'
    return
  }
  const usuario = proxyForm.usuario.trim()
  const senhaDigitada = proxyForm.senha.trim() ? proxyForm.senha : null
  const temSenha = !proxyApagarSenha.value && (!!senhaDigitada || antes.tem_senha)
  // Tudo ou nada: o robô só usa o proxy inteiro (o servidor recusa o meio).
  const partes = [porta !== null, !!usuario, temSenha]
  if (partes.some(Boolean) && !partes.every(Boolean)) {
    proxyErro.value = 'Para o robô usar o proxy, preencha porta, usuário e senha juntos (ou deixe os três vazios).'
    return
  }
  if (partes.every(Boolean) && !ip) {
    proxyErro.value = 'Coloque o IP do proxy.'
    return
  }
  // Cada proxy novo tem usuário e senha próprios: trocar só o IP e manter os
  // antigos quase sempre é engano (o robô testa e marca ✗).
  const mudouIp = !!antes.ip && ip !== antes.ip
  const credsIguais = usuario === (antes.usuario || '') && !senhaDigitada && !proxyApagarSenha.value && temSenha
  if (mudouIp && credsIguais && !confirm(
    'Você trocou o IP mas manteve o mesmo usuário e senha. Cada proxy novo tem usuário e senha próprios. Salvar assim mesmo?',
  )) return
  proxySalvando.value = true
  try {
    const d = await apiE<ProxyDados>(`/api/companies/${empresa}/proxy`, {
      method: 'PUT',
      body: {
        ip: ip || null,
        tipo: proxyForm.tipo,
        porta,
        usuario: usuario || null,
        // Vazio no campo = mantém a guardada; "apagar senha" manda "".
        senha: proxyApagarSenha.value ? '' : senhaDigitada,
        perfis_extras: proxyExtras.value,
        // Versão que o painel abriu: se outra pessoa mudou, o servidor recusa.
        rev: antes.rev,
      },
    })
    if (proxyAberto.value === empresa) {
      preencherProxy(d)
      proxySenhaVista.value = null
      proxyAviso.value = d.ip && d.ip !== d.ip_adspower
        ? 'Salvo. O robô testa o proxy e aplica nos perfis em até 1 minuto.'
        : 'Salvo.'
    }
    await refresh()
    if (d.ip && d.ip !== d.ip_adspower) ligarRelogio()
  } catch (e: any) {
    if (proxyAberto.value === empresa) proxyErro.value = mensagemDeErro(e, 'erro ao salvar o proxy')
  } finally {
    proxySalvando.value = false
  }
}
// Situação no topo do painel: a da tabela (que o relógio recarrega) quando é
// o mesmo IP; senão a do que o painel leu.
function situacaoDoPainel(): SituacaoAdspower | null {
  const d = proxyDados.value
  if (!d?.ip) return null
  const c = proxyLinha.value?.company
  if (c && c.ip === d.ip) return situacaoAdspower(c)
  return situacaoAdspower({ ip: d.ip, ip_adspower: d.ip_adspower, ip_adspower_em: d.ip_adspower_em, ip_adspower_erro: d.ip_adspower_erro } as CompanyOut)
}
// Clique na célula do IP: empresa com proxy cadastrado troca o IP pelo painel
// (IP e senha andam juntos); as outras seguem editando ali mesmo.
function cliqueNoIp(row: GridRow) {
  if (isEditingCell(row, 'ip')) return
  if (row.company.proxy_configurado) {
    if (isAdmin.value) abrirProxy(row)
    else error.value = 'O IP desta empresa muda pelo painel do proxy (só administrador), junto com o usuário e a senha.'
    return
  }
  if (canEdit.value) startEditCell(row, 'ip')
}

// ---------- certificado digital ----------
// Clicar na célula abre o painel do certificado: cada certificado da empresa é
// um cartão com baixar / editar (vencimento e senha) / excluir, e embaixo uma
// seção separada para adicionar (Eduardo, 25/09/2026: "não estou achando
// organizado e clean"). A senha é a TRAVA do certificado: com senha, baixar
// pede a senha e trocar ou excluir a senha pede a atual. A senha guardada não
// aparece na tela — mostrar furava a trava.
const certAberto = ref<string | null>(null)
const certErro = ref<string | null>(null)
// Todos os certificados da empresa aberta (o resumo da tabela só conhece o mais
// novo; renovação subida em dobro deixa mais de um).
type CertificadoItem = { id: string; filename: string; has_password: boolean; expires_at: string | null }
const certLista = ref<CertificadoItem[] | null>(null)
const certExcluindo = ref<string | null>(null)
// Ação aberta dentro de UM cartão: pedir a senha para baixar, ou editar.
type AcaoCertificado = { tipo: 'baixar' | 'editar'; id: string }
const certAcao = ref<AcaoCertificado | null>(null)
const certSenhaAcao = ref('')
// Editar: vencimento (AAAA-MM-DD), senha atual e nova senha. Pôr a data num
// certificado já cadastrado era impossível — por isso subiam o MESMO arquivo de
// novo só para ter a data (5 empresas com o arquivo em dobro em 25/09).
const certEdVence = ref('')
const certEdSenhaAtual = ref('')
const certEdNovaSenha = ref('')
const certAcaoRodando = ref(false)
const certBaixandoId = ref<string | null>(null)
// Adicionar certificado (seção de baixo; já vem aberta quando a empresa não tem).
const certNovoAberto = ref(false)
const certArquivo = ref<File | null>(null)
const certSenha = ref('')
const certMostrarDigitada = ref(false)
// Vencimento do arquivo novo: sem ele o selo "vence DD/MM/AAAA" some justo no
// certificado renovado, que é o que vai vencer da próxima vez.
const certVence = ref('')
const certSalvando = ref(false)

function certOcupado() {
  return certSalvando.value || !!certExcluindo.value || certAcaoRodando.value
}
function fecharAcaoCertificado() {
  certAcao.value = null
  certSenhaAcao.value = ''
  certEdVence.value = ''
  certEdSenhaAtual.value = ''
  certEdNovaSenha.value = ''
}
function limparNovoCertificado() {
  certArquivo.value = null
  certSenha.value = ''
  certMostrarDigitada.value = false
  certVence.value = ''
}
function limparPainelCertificado() {
  certErro.value = null
  certLista.value = null
  certNovoAberto.value = false
  fecharAcaoCertificado()
  limparNovoCertificado()
}
function alternarCertificado(row: GridRow) {
  const abrindo = certAberto.value !== row.company.id
  limparPainelCertificado()
  certAberto.value = abrindo ? row.company.id : null
  if (!abrindo) return
  if (row.certificado) carregarListaCertificados(row.company.id)
  else certNovoAberto.value = true
}
async function carregarListaCertificados(empresa: string) {
  try {
    const lista = await apiE<CertificadoItem[]>(`/api/companies/${empresa}/certificates`)
    // A pessoa pode ter trocado de empresa enquanto a lista vinha.
    if (certAberto.value === empresa) certLista.value = lista
  } catch (e: any) {
    if (certAberto.value === empresa) certErro.value = mensagemDeErro(e, 'não foi possível listar os certificados')
  }
}
// Enquanto a lista não chega (ou se falhar), o mais novo da tabela já aparece.
function certificadosDoPainel(row: GridRow): CertificadoItem[] {
  if (certLista.value) return certLista.value
  return row.certificado ? [row.certificado] : []
}
async function excluirCertificado(row: GridRow, cert: CertificadoItem) {
  if (certOcupado()) return
  const empresa = row.company.id
  const vence = cert.expires_at ? ` (vence ${dataBR(cert.expires_at)})` : ''
  if (!confirm(`Excluir o certificado ${cert.filename}${vence} de ${row.company.apelido}? O arquivo e a senha guardada são apagados de vez.`)) return
  certExcluindo.value = cert.id
  certErro.value = null
  try {
    try {
      await apiE(`/api/companies/${empresa}/certificates/${cert.id}`, { method: 'DELETE' })
    } catch (e: any) {
      // Já excluído em outra aba ou por outro admin: para a tela é o mesmo que ter dado certo.
      if (e?.data?.detail?.code !== 'certificate_not_found') throw e
    }
    tirarCertificadoDaTela(empresa, cert.id)
    await refresh()
    if (certAberto.value === empresa) await carregarListaCertificados(empresa)
  } catch (e: any) {
    if (certAberto.value === empresa) certErro.value = mensagemDeErro(e, 'erro ao excluir o certificado')
  } finally {
    certExcluindo.value = null
  }
}
// Some da tela logo depois do DELETE, sem esperar a recarga: se ela falhar (rede,
// trava da tela vencendo), o painel e o selo não ficam apontando para um
// certificado que já não existe.
function tirarCertificadoDaTela(empresa: string, certId: string) {
  if (certAberto.value === empresa) {
    if (certAcao.value?.id === certId) fecharAcaoCertificado()
    if (certLista.value) certLista.value = certLista.value.filter(c => c.id !== certId)
  }
  const linha = grid.value?.rows.find(r => r.company.id === empresa)
  const selo = linha?.certificado
  if (!linha || !selo) return
  if (selo.id !== certId) {
    selo.total = Math.max(1, selo.total - 1)
    return
  }
  // Era o mais novo: o próximo da lista (que vem do mais novo para o mais antigo)
  // passa a representar a empresa. Sem a lista, só dá para saber se era o único.
  const proximo = certAberto.value === empresa ? certLista.value?.[0] : undefined
  if (proximo) linha.certificado = { ...proximo, total: certLista.value!.length }
  else if (selo.total <= 1) linha.certificado = null
}
function fecharCertificado() {
  limparPainelCertificado()
  certAberto.value = null
}
function escolherArquivoCertificado(ev: Event) {
  const f = (ev.target as HTMLInputElement)?.files?.[0] || null
  certErro.value = null
  if (f && !/\.(p12|pfx)$/i.test(f.name)) {
    certErro.value = 'O arquivo do certificado precisa ser .pfx ou .p12.'
    certArquivo.value = null
    return
  }
  certArquivo.value = f
}
function pedirAcaoCertificado(row: GridRow, c: CertificadoItem, tipo: AcaoCertificado['tipo']) {
  if (certOcupado()) return
  certErro.value = null
  const jaAberta = certAcao.value?.id === c.id && certAcao.value?.tipo === tipo
  fecharAcaoCertificado()
  if (jaAberta) return // clicar de novo no mesmo ícone fecha
  if (tipo === 'baixar' && !c.has_password) {
    baixarCertificado(row, c, '')
    return
  }
  certAcao.value = { tipo, id: c.id }
  if (tipo === 'editar') certEdVence.value = c.expires_at || ''
}
async function confirmarBaixarCertificado(row: GridRow, c: CertificadoItem) {
  if (certAcao.value?.tipo !== 'baixar' || certAcao.value.id !== c.id || certOcupado()) return
  if (!certSenhaAcao.value.trim()) {
    certErro.value = 'Digite a senha do certificado para baixar.'
    return
  }
  await baixarCertificado(row, c, certSenhaAcao.value)
}
// Com `responseType: 'blob'` o erro também chega como arquivo: lê o JSON de
// dentro para a mensagem ("senha incorreta") e a trava da tela funcionarem.
// Devolve um erro NOVO: o `data` do erro do $fetch é só-leitura, atribuir nele
// lança TypeError e a mensagem nunca aparecia.
async function lerErroDeArquivo(e: any): Promise<any> {
  if (typeof Blob === 'undefined' || !(e?.data instanceof Blob)) return e
  let data: any = null
  try {
    data = JSON.parse(await e.data.text())
  } catch {
    /* corpo que não é JSON: fica a mensagem padrão */
  }
  const lido = { data, message: e?.message }
  if (trava.eTravamento(lido)) bloquear()
  return lido
}
function salvarArquivoNoComputador(arquivo: Blob, nome: string) {
  const href = URL.createObjectURL(arquivo)
  const a = document.createElement('a')
  a.href = href
  a.download = nome
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(href)
}
async function baixarCertificado(row: GridRow, c: CertificadoItem, senha: string) {
  if (certAcaoRodando.value) return
  const empresa = row.company.id
  certAcaoRodando.value = true
  certBaixandoId.value = c.id
  certErro.value = null
  try {
    // POST com a senha no corpo (nunca na URL). Sem senha o servidor só entrega
    // se o certificado não tiver senha.
    const arquivo = await apiE<Blob>(`/api/companies/${empresa}/certificates/${c.id}/download`, {
      method: 'POST',
      body: { password: senha || null },
      responseType: 'blob',
    })
    salvarArquivoNoComputador(arquivo, c.filename)
    if (certAberto.value === empresa) fecharAcaoCertificado()
  } catch (e: any) {
    const lido = await lerErroDeArquivo(e)
    if (certAberto.value === empresa) certErro.value = mensagemDeErro(lido, 'erro ao baixar o certificado')
  } finally {
    certAcaoRodando.value = false
    certBaixandoId.value = null
  }
}
// PATCH de um certificado e reflexo na hora (cartão e selo da tabela), sem
// depender da recarga dar certo.
async function alterarCertificado(row: GridRow, c: CertificadoItem, body: Record<string, any>, padrao: string) {
  const empresa = row.company.id
  certAcaoRodando.value = true
  certErro.value = null
  try {
    const r = await apiE<CertificadoItem>(`/api/companies/${empresa}/certificates/${c.id}`, { method: 'PATCH', body })
    const novo = { has_password: !!r?.has_password, expires_at: r?.expires_at ?? null }
    if (certAberto.value === empresa) {
      fecharAcaoCertificado()
      if (certLista.value) certLista.value = certLista.value.map(x => (x.id === c.id ? { ...x, ...novo } : x))
    }
    const selo = grid.value?.rows.find(x => x.company.id === empresa)?.certificado
    if (selo?.id === c.id) Object.assign(selo, novo)
    await refresh()
  } catch (e: any) {
    if (certAberto.value === empresa) certErro.value = mensagemDeErro(e, padrao)
  } finally {
    certAcaoRodando.value = false
  }
}
async function salvarEdicaoCertificado(row: GridRow, c: CertificadoItem) {
  if (certAcao.value?.tipo !== 'editar' || certAcao.value.id !== c.id || certOcupado()) return
  certErro.value = null
  const body: Record<string, any> = {}
  const venceNovo = certEdVence.value || null
  if (venceNovo !== (c.expires_at || null)) body.expires_at = venceNovo
  // A API tira os espaços das pontas: uma "senha" só de espaços chegaria vazia
  // e APAGARIA a senha guardada. Por isso a conta aqui é sobre o texto limpo.
  if (certEdNovaSenha.value.trim()) {
    if (c.has_password && !certEdSenhaAtual.value.trim()) {
      certErro.value = 'Digite a senha atual para trocar a senha.'
      return
    }
    body.password = certEdNovaSenha.value
    if (c.has_password) body.current_password = certEdSenhaAtual.value
  }
  if (!Object.keys(body).length) {
    fecharAcaoCertificado()
    return
  }
  await alterarCertificado(row, c, body, 'erro ao salvar o certificado')
}
async function excluirSenhaCertificado(row: GridRow, c: CertificadoItem) {
  if (certAcao.value?.tipo !== 'editar' || certAcao.value.id !== c.id || certOcupado()) return
  if (!certEdSenhaAtual.value.trim()) {
    certErro.value = 'Digite a senha atual para excluir a senha.'
    return
  }
  await alterarCertificado(row, c, { password: null, current_password: certEdSenhaAtual.value }, 'erro ao excluir a senha')
}
async function adicionarCertificado(row: GridRow) {
  // Enter apertado duas vezes (ou durante o envio) não pode subir o mesmo
  // certificado duas vezes; nem subir no meio de outra ação.
  if (certOcupado()) return
  const empresa = row.company.id
  certErro.value = null
  if (!certArquivo.value) {
    certErro.value = 'Escolha o arquivo do certificado (.pfx ou .p12).'
    return
  }
  certSalvando.value = true
  try {
    const fd = new FormData()
    fd.append('file', certArquivo.value)
    if (certSenha.value.trim()) fd.append('password', certSenha.value)
    if (certVence.value) fd.append('expires_at', certVence.value)
    await apiE(`/api/companies/${empresa}/certificates`, { method: 'POST', body: fd })
    if (certAberto.value === empresa) {
      limparNovoCertificado()
      certNovoAberto.value = false
    }
    await refresh()
    if (certAberto.value === empresa) await carregarListaCertificados(empresa)
  } catch (e: any) {
    if (certAberto.value === empresa) certErro.value = mensagemDeErro(e, 'erro ao adicionar o certificado')
  } finally {
    certSalvando.value = false
  }
}
// "2027-01-15" → "15/01/2027". Eduardo (25/09/2026): só mês/ano não bastava,
// precisa do dia em que vence.
function dataBR(iso: string): string {
  const [ano, mes, dia] = iso.split('-')
  return `${dia}/${mes}/${ano}`
}
// Situação para o selo da célula: vencido, vencendo em 30 dias, ou ok.
// Conta dias de calendário: no próprio dia do vencimento ainda "vence" (amarelo),
// "venceu" só a partir do dia seguinte.
function vencimentoCertificado(cert: { expires_at: string | null } | null | undefined) {
  if (!cert?.expires_at) return null
  const hoje = new Date()
  hoje.setHours(0, 0, 0, 0)
  const dias = Math.round((new Date(cert.expires_at + 'T00:00:00').getTime() - hoje.getTime()) / 86_400_000)
  return { texto: dataBR(cert.expires_at), vencido: dias < 0, vencendo: dias >= 0 && dias <= 30 }
}

// ---------- inline obs edit ----------
const editingObs = ref<string | null>(null)
const obsValue = ref('')
const obsSaving = ref(false)
function startEditObs(row: GridRow) {
  if (!canEdit.value) return
  editingObs.value = row.company.id
  obsValue.value = row.company.obs || ''
}
function cancelEditObs() {
  editingObs.value = null
  obsValue.value = ''
}
async function commitEditObs(row: GridRow) {
  if (editingObs.value !== row.company.id) return
  const next = obsValue.value.trim()
  const prev = row.company.obs || ''
  if (next === prev.trim()) return cancelEditObs()
  obsSaving.value = true
  try {
    await apiE(`/api/companies/${row.company.id}`, {
      method: 'PATCH',
      body: { obs: next || null },
    })
    row.company.obs = next || null
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    obsSaving.value = false
    cancelEditObs()
  }
}

// ---------- new account modal (Store + store_info) ----------
type CadastroLite = { id: string; codigo: string; label: string | null }

const newAccountFor = ref<{ company: CompanyOut; mk: Marketplace } | null>(null)
const newAccountForm = reactive({ phoneId: '', emailId: '', serverId: '' })
const availablePhones = ref<CadastroLite[]>([])
const availableEmails = ref<CadastroLite[]>([])
const availableServers = ref<CadastroLite[]>([])
const availableCadastrosLoading = ref(false)
const availableCadastrosLoaded = ref(false)
const availableCadastrosError = ref<string | null>(null)
let availableCadastrosRequest = 0
const newAccountSaving = ref(false)
const newAccountErr = ref<string | null>(null)
const newAccountResult = ref<string | null>(null)

async function loadAvailableCadastros(mk: Marketplace) {
  const target = newAccountFor.value
  if (!target || target.mk !== mk || newAccountSaving.value) return
  const request = ++availableCadastrosRequest
  const isCurrentRequest = () => (
    request === availableCadastrosRequest && newAccountFor.value === target && target.mk === mk
  )
  availableCadastrosLoading.value = true
  availableCadastrosLoaded.value = false
  availableCadastrosError.value = null
  availablePhones.value = []
  availableEmails.value = []
  availableServers.value = []
  newAccountForm.phoneId = ''
  newAccountForm.emailId = ''
  newAccountForm.serverId = ''
  try {
    const [phones, emails, servers] = await Promise.all([
      apiE<CadastroLite[]>(`/api/cadastros/available?tipo=fone&marketplace=${mk}`),
      apiE<CadastroLite[]>(`/api/cadastros/available?tipo=email&marketplace=${mk}`),
      apiE<CadastroLite[]>(`/api/cadastros/available?tipo=servidor&marketplace=${mk}`),
    ])
    if (!isCurrentRequest()) return
    availablePhones.value = phones
    availableEmails.value = emails
    availableServers.value = servers
    availableCadastrosLoaded.value = true
  } catch (e: any) {
    if (!isCurrentRequest()) return
    availableCadastrosError.value = e?.data?.detail?.code || e?.message || 'erro ao carregar cadastros'
  } finally {
    if (isCurrentRequest()) availableCadastrosLoading.value = false
  }
}

async function openNewAccount(row: GridRow, mk: Marketplace) {
  if (!isAdmin.value) return
  newAccountFor.value = { company: row.company, mk }
  newAccountForm.phoneId = ''
  newAccountForm.emailId = ''
  newAccountForm.serverId = ''
  newAccountErr.value = null
  newAccountResult.value = null
  await loadAvailableCadastros(mk)
}

function closeNewAccount() {
  if (newAccountSaving.value) return
  availableCadastrosRequest++
  availableCadastrosLoading.value = false
  newAccountFor.value = null
}

async function submitNewAccount() {
  if (!isAdmin.value) return
  if (!newAccountFor.value || newAccountSaving.value || newAccountResult.value || availableCadastrosLoading.value || !availableCadastrosLoaded.value) return
  const target = newAccountFor.value
  const { company, mk } = target
  const phoneCad = availablePhones.value.find((c) => c.id === newAccountForm.phoneId)
  const emailCad = availableEmails.value.find((c) => c.id === newAccountForm.emailId)
  const serverCad = availableServers.value.find((c) => c.id === newAccountForm.serverId)
  if (!phoneCad || !emailCad || !serverCad) {
    newAccountErr.value = 'Fone, e-mail e servidor são obrigatórios.'
    return
  }
  newAccountSaving.value = true
  newAccountErr.value = null
  try {
    // A API reserva os cadastros e cria todos os vínculos na mesma transação.
    await apiE('/api/stores/account', {
      method: 'POST',
      body: {
        company_id: company.id,
        marketplace: mk,
        phone_id: phoneCad.id,
        email_id: emailCad.id,
        server_id: serverCad.id,
      },
    })

    newAccountResult.value =
      `Conta criada: ${company.apelido} · ${MARKETPLACE_SHORT[mk]} — ` +
      `Fone ${phoneCad.codigo} · Email ${emailCad.codigo} · Servidor ${serverCad.codigo}`
    await refresh()
    // Keep modal open briefly so user sees the result toast, then close.
    setTimeout(() => {
      if (newAccountFor.value === target) closeNewAccount()
    }, 1500)
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (code === 'cadastro_unavailable') {
      newAccountErr.value = 'Um dos cadastros já está em uso nesta plataforma. A lista foi atualizada; selecione novamente.'
      newAccountSaving.value = false
      await loadAvailableCadastros(mk)
    } else if (code === 'store_already_exists') {
      newAccountErr.value = 'Esta empresa já tem uma conta nesta plataforma. Recarregue a lista de empresas.'
    } else if (code === 'forbidden' || code === 'admin_only') {
      newAccountErr.value = 'Somente administradores podem criar contas.'
    } else {
      newAccountErr.value = code || e?.message || 'Não foi possível criar a conta.'
    }
  } finally {
    if (newAccountFor.value === target) newAccountSaving.value = false
  }
}

async function createStoreCell(companyId: string, mk: Marketplace) {
  // Kept for backward compat — the "+" button now opens the modal instead.
  const row = grid.value?.rows.find((r) => r.company.id === companyId)
  if (!row) return
  openNewAccount(row, mk)
}

// ---------- store cell popover (Ver detalhes / Remover conta) ----------
const cellPopoverFor = ref<string | null>(null) // `${companyId}:${mk}`
function openCellPopover(companyId: string, mk: Marketplace) {
  if (!canEdit.value) return
  const key = `${companyId}:${mk}`
  cellPopoverFor.value = cellPopoverFor.value === key ? null : key
}
function closeCellPopover() { cellPopoverFor.value = null }

// ---------- troca do e-mail da conta (balão da loja) ----------
// O e-mail do balão é o da aba Lojas (store_info): a API grava lá e move o
// vínculo em Cadastros. Mesmas permissões da criação de conta.
const canEditCadastro = useCan('cadastro', 'edit')
const canEditLojas = useCan('lojas_info', 'edit')
const podeTrocarEmail = computed(() => canEdit.value && canEditCadastro.value && canEditLojas.value)
const emailEditFor = ref<string | null>(null) // `${companyId}:${mk}`
const emailNovo = ref('')
const emailsLivres = ref<CadastroLite[]>([])
const emailSalvando = ref(false)
const emailErro = ref<string | null>(null)
const emailAviso = ref<{ key: string; texto: string } | null>(null)
watch(cellPopoverFor, () => {
  emailEditFor.value = null
  emailErro.value = null
  emailAviso.value = null
})

let emailsLivresReq = 0
async function abrirTrocaEmail(row: GridRow, mk: Marketplace) {
  if (!podeTrocarEmail.value) return
  const key = `${row.company.id}:${mk}`
  const req = ++emailsLivresReq
  emailEditFor.value = key
  emailNovo.value = ''
  emailErro.value = null
  emailAviso.value = null
  emailsLivres.value = []
  // Nas últimas linhas o balão passa da borda da tabela: rola até o campo.
  // Foco à mão: o atributo autofocus só vale uma vez por página.
  nextTick(() => {
    const box = document.querySelector('[data-troca-email]')
    box?.scrollIntoView({ block: 'nearest' })
    ;(box?.querySelector('input') as HTMLInputElement | null)?.focus()
  })
  try {
    const lista = await apiE<CadastroLite[]>(`/api/cadastros/available?tipo=email&marketplace=${mk}`)
    // Resposta atrasada de outra célula não vira sugestão desta.
    if (req === emailsLivresReq && emailEditFor.value === key) emailsLivres.value = lista
  } catch {
    // Sugestões são só ajuda: dá para digitar o e-mail mesmo sem elas.
  }
}

function fecharTrocaEmail() {
  emailsLivresReq++
  emailEditFor.value = null
  emailErro.value = null
}

async function salvarEmail(row: GridRow, mk: Marketplace) {
  if (!podeTrocarEmail.value) return
  const email = emailNovo.value.trim()
  if (!email || emailSalvando.value) return
  const key = `${row.company.id}:${mk}`
  emailSalvando.value = true
  emailErro.value = null
  try {
    const r = await apiE<{ email: string; em_cadastros: boolean }>('/api/stores/account/email', {
      method: 'PUT',
      body: { company_id: row.company.id, marketplace: mk, email },
    })
    const info = storeInfoFor(row, mk)
    if (info) info.email = r.email
    if (emailEditFor.value === key) emailEditFor.value = null
    emailAviso.value = {
      key,
      texto: r.em_cadastros
        ? `Trocado para ${r.email}. Contas e Cadastros já estão com o novo.`
        : `Trocado para ${r.email}. Contas já está com o novo. Esse e-mail não está na lista de Cadastros.`,
    }
    // Recarrega só os dados das lojas, sem piscar a tabela.
    apiE<StoreInfoLite[]>('/api/pricing/store-info').then((v) => { storeInfos.value = v }).catch(() => {})
  } catch (e: any) {
    if (emailEditFor.value !== key) return
    const d = e?.data?.detail
    if (d?.code === 'email_desativado') {
      emailErro.value = `Esse e-mail está desativado em Cadastros (${d.codigo}). Reative lá para usar.`
    } else if (d?.code === 'email_em_uso') {
      emailErro.value = `Esse e-mail já está em uso na ${MARKETPLACE_SHORT[mk]}: ${d.conta}.`
    } else if (d?.code === 'forbidden') {
      emailErro.value = 'Para trocar, você precisa de permissão para editar Empresas, Cadastros e Contas.'
    } else if (d?.code === 'store_info_not_found') {
      emailErro.value = 'Não achei os dados desta conta na aba Contas. Recarregue a página.'
    } else {
      emailErro.value = d?.code || e?.message || 'Não foi possível trocar o e-mail.'
    }
  } finally {
    emailSalvando.value = false
  }
}

// Um clique que COMEÇOU dentro do balão (ex.: arrastar a seleção do campo de
// e-mail e soltar fora) não fecha o balão nem perde o que foi digitado.
let mousedownNoBalao = false
const onDocMouseDownCell = (e: MouseEvent) => {
  mousedownNoBalao = !!(e.target as Element | null)?.closest?.('[data-cell-popover]')
}
const onDocClickCell = () => {
  if (mousedownNoBalao) { mousedownNoBalao = false; return }
  cellPopoverFor.value = null
}
onMounted(() => {
  document.addEventListener('mousedown', onDocMouseDownCell, true)
  document.addEventListener('click', onDocClickCell)
})
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocMouseDownCell, true)
  document.removeEventListener('click', onDocClickCell)
})

function storeInfoFor(row: GridRow, mk: Marketplace): StoreInfoLite | undefined {
  const apelido = normConta(row.company.apelido)
  return storeInfos.value.find(
    (s) => s.platform === mk && normConta(s.account_name) === apelido,
  )
}

async function removeStoreCell(row: GridRow, mk: Marketplace) {
  if (!isAdmin.value) return
  const cell = row.stores[mk]
  if (!cell || !cell.id) return
  const apelido = row.company.apelido
  if (!confirm(`Remover conta de ${apelido} no ${MARKETPLACE_SHORT[mk]}? Vai apagar a conta, dados em store_info e vínculos em Cadastros.`)) return
  try {
    await apiE(`/api/stores/${cell.id}`, { method: 'DELETE' })
    closeCellPopover()
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro ao remover'
  }
}

// ---------- incluir e excluir como Estoque › Produtos (M-569) ----------
// Harry 06/12/2026, pedido do dono (regra 18): saem a lixeira do nome e o "excluir" da página da
// empresa; caixinha na frente de cada linha (e no canto do cartão, no celular); na barra
// Atualizar | + Incluir (o "Nova empresa" de antes: a mesma janela) e, à direita, a peça comum da
// M-550 (components/SelecaoLoteBarra.vue): Selecionar todos | lixeira | "50 empresas · 0
// selecionadas" ×. Tudo só com a grade aberta pela senha extra, como o "Nova empresa".
// Quem marca e exclui: a permissão `empresa`/excluir de hoje (sem ela, caixinhas e lixeira
// desligadas). A seleção é só do que está na tela: a busca, os filtros, o Atualizar e o cadeado
// limpam; nunca vai linha escondida.
// A janela "Excluir selecionadas": a pergunta, os nomes (apelido e razão social, como na
// confirmação de hoje), o aviso de hoje ("apaga TODAS as contas e vínculos") e a 2ª confirmação
// de hoje da página da empresa ("Confirmar novamente — ação irreversível.", agora uma caixinha):
// Excluir só liga com ela marcada, e ela volta desmarcada a cada janela. Sem detalhe por empresa
// (a confirmação de hoje não mostra quantas contas a empresa tem). O servidor (POST
// /api/companies/excluir-varios) faz em cada uma a mesma exclusão do DELETE de hoje; as que não
// saem (ex. com banco cadastrado) continuam marcadas, com o motivo.
const confirmouDeNovo = ref(false)
const rotaExcluir = rotaDeLote<GridRow>({ api: apiE, url: '/api/companies/excluir-varios', idDe: (r) => r.company.id })
const selecao = useSelecaoLote<GridRow>({
  itens: filteredRows,
  idDe: (r) => r.company.id,
  nomeDe: (r) => `${r.company.apelido} (${r.company.razao_social})`,
  singular: 'empresa',
  plural: 'empresas',
  genero: 'a',
  limparAo: [search, filterUf, filterMk, filterResponsavel, filterContabilidade],
  excluir: {
    pode: canDelete,
    lote: rotaExcluir.lote,
    podeConfirmar: () => confirmouDeNovo.value,
    aoAbrir: () => { confirmouDeNovo.value = false },
  },
  // Relê a grade (os recusados continuam marcados); trancada no meio, não relê.
  aoTerminar: () => (trava.token.value ? refresh() : undefined),
})
// O Atualizar limpa a seleção e relê.
async function atualizar() {
  selecao.limpar()
  await refresh()
}

async function toggleMarketplaceEnabled(row: GridRow, mk: Marketplace) {
  if (!canEdit.value) return
  const enabled = new Set(row.company.enabled_marketplaces || [])
  const willEnable = !enabled.has(mk)
  const verb = willEnable ? 'Liberar' : 'Bloquear'
  if (!confirm(`${verb} ${MARKETPLACE_SHORT[mk]} para ${row.company.apelido}?`)) return
  if (willEnable) enabled.add(mk)
  else enabled.delete(mk)
  try {
    const updated = await apiE<CompanyOut>(`/api/companies/${row.company.id}`, {
      method: 'PATCH',
      body: { enabled_marketplaces: Array.from(enabled) },
    })
    row.company.enabled_marketplaces = updated.enabled_marketplaces
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  }
}
</script>

<template>
  <div class="companies-page min-w-0 space-y-4 lg:-mb-[3px]">
    <!-- M-417 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): "Cadastros", a 1ª
         fileira e, SÓ depois da senha (v-if: antes ela nem é montada), a barra numa linha. Saiu o
         título Empresas. No celular os filtros seguem atrás do botão Filtros. -->
    <CadastrosTopo>
      <template v-if="trava.token.value" #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="search"
            type="text"
            aria-label="Buscar empresa"
            placeholder="Buscar empresa, conta ou CNPJ"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
          />
        </div>
        <button type="button" class="btn btn-sm h-7 py-0 lg:hidden" :aria-expanded="showMobileFilters" aria-controls="company-filter-fields" @click="showMobileFilters = !showMobileFilters">
          <SlidersHorizontal class="size-4 mr-1" /> Filtros
          <span v-if="filterUf || filterMk || filterResponsavel || filterContabilidade" class="ml-1 size-2 rounded-full bg-primary" aria-label="Filtros ativos" />
        </button>
        <div id="company-filter-fields" class="grid basis-full grid-cols-2 gap-2 lg:contents" :class="{ 'hidden': !showMobileFilters }">
          <input v-model="filterUf" type="text" aria-label="Filtrar por UF" placeholder="UF" class="h-7 min-w-0 w-full rounded border border-input bg-background px-2 py-0 text-xs lg:w-20" />
          <select v-model="filterMk" aria-label="Filtrar por marketplace" class="h-7 min-w-0 rounded border border-input bg-background px-2 py-0 text-xs">
            <option value="">todos marketplaces</option>
            <option v-for="mk in marketplaceOptions" :key="mk" :value="mk">{{ MARKETPLACE_SHORT[mk] }}</option>
          </select>
          <select v-model="filterResponsavel" aria-label="Filtrar por responsável" class="h-7 min-w-0 rounded border border-input bg-background px-2 py-0 text-xs">
            <option value="">todos responsáveis</option>
            <option v-for="r in responsaveisOpts" :key="r" :value="r">{{ r }}</option>
          </select>
          <select v-model="filterContabilidade" aria-label="Filtrar por contabilidade" class="h-7 min-w-0 rounded border border-input bg-background px-2 py-0 text-xs">
            <option value="">todas contabilidades</option>
            <option v-for="c in contabilidadeOpts" :key="c.valor" :value="c.valor">
              {{ c.valor === SEM_CONTABILIDADE ? 'sem contabilidade' : c.valor }} ({{ c.total }})
            </option>
          </select>
        </div>
        <button type="button" class="btn btn-sm h-7 py-0" title="tranca a página de novo nesta aba" data-acao="bloquear" @click="bloquear">
          <Lock class="size-4 mr-1" /> Bloquear
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" /> Atualizar
        </button>
        <!-- M-569: "+ Incluir" branco no lugar do "Nova empresa" (a mesma janela, a mesma permissão)
             e, à direita, a peça comum: Selecionar todos | lixeira | "50 empresas · 0 selecionadas". -->
        <button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="showNew = true">
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela="{ itens }">
            <p class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" data-aviso="contas-vinculos">
              Isso apaga TODAS as contas e vínculos {{ itens.length === 1 ? 'dela' : 'de cada uma' }}. Não dá pra desfazer.
            </p>
            <label class="flex cursor-pointer items-center gap-1.5 text-xs font-medium">
              <input
                v-model="confirmouDeNovo"
                type="checkbox"
                class="size-4 shrink-0 accent-primary"
                :disabled="selecao.rodando"
                data-confirmar-de-novo
              />
              Confirmar novamente — ação irreversível.
            </label>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>
    <SenhaExtraTrava v-if="!trava.token.value" titulo="Empresas" :trava="trava" />
    <template v-else>
    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>
    <!-- M-569: o fim da lixeira (quantas saíram e, em vermelho, as recusadas com o motivo). -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div class="flex flex-wrap items-center justify-between gap-2 lg:hidden">
      <p class="text-xs text-muted-foreground">{{ filteredRows.length }} empresa{{ filteredRows.length === 1 ? '' : 's' }}</p>
      <div class="inline-flex rounded-lg border p-1" aria-label="Visualização das empresas">
        <button type="button" class="rounded-md px-3 py-2 text-xs" :class="!mobileTableView ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'" :aria-pressed="!mobileTableView" @click="mobileTableView = false">Cartões</button>
        <button type="button" class="rounded-md px-3 py-2 text-xs" :class="mobileTableView ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'" :aria-pressed="mobileTableView" @click="mobileTableView = true">Tabela</button>
      </div>
    </div>
    <section v-if="!mobileTableView" class="company-cards grid min-w-0 gap-3 lg:hidden" aria-label="Empresas" :aria-busy="loading">
      <p v-if="loading && !grid" class="text-sm text-muted-foreground" role="status">Carregando empresas…</p>
      <p v-else-if="!filteredRows.length" class="rounded-lg border p-4 text-sm text-muted-foreground">Nenhuma empresa encontrada.</p>
      <article v-for="row in filteredRows" :key="row.company.id" class="registry-card relative min-w-0 rounded-xl border bg-card p-3">
        <!-- M-569: a caixinha de seleção no canto do cartão (só marca). -->
        <SelecaoLoteCaixa :selecao="selecao" :item="row" canto />
        <div class="flex items-start justify-between gap-2 pl-5">
          <div class="min-w-0">
            <h2 class="break-words text-sm font-semibold">{{ row.company.apelido || row.company.razao_social }}</h2>
            <p class="mt-1 break-words text-xs text-muted-foreground">{{ row.company.razao_social }}</p>
          </div>
          <NuxtLink :to="`/companies/${row.company.id}`" class="inline-flex shrink-0 items-center gap-1 rounded-md border px-2.5 py-2 text-xs" :aria-label="`Abrir empresa ${row.company.apelido}`">Abrir <ExternalLink class="size-3.5" /></NuxtLink>
        </div>
        <dl class="registry-card-data mt-3 grid grid-cols-2 gap-3 text-xs">
          <div><dt>Responsável</dt><dd>{{ row.company.responsavel_nome || '—' }}</dd></div>
          <div><dt>UF</dt><dd>{{ row.company.uf || '—' }}</dd></div>
          <div><dt>CNPJ</dt><dd>{{ row.company.cnpj || '—' }}</dd></div>
          <div><dt>Contabilidade</dt><dd>{{ row.company.contabilidade || '—' }}</dd></div>
        </dl>
        <div class="mt-3 flex flex-wrap gap-1.5" aria-label="Contas da empresa">
          <span v-for="mk in MARKETPLACES.filter(m => row.stores[m])" :key="mk" class="rounded-md border bg-muted/30 px-2 py-1 text-xs" :class="STORE_STATUS_CLASSES[row.stores[mk]!.status]">{{ MARKETPLACE_SHORT[mk] }} · {{ mobileStoreStatus(row.stores[mk]!.status) }}</span>
          <span v-if="!MARKETPLACES.some(m => row.stores[m])" class="text-xs text-muted-foreground">Nenhuma conta vinculada.</span>
        </div>
        <details class="mt-3 border-t pt-2">
          <summary class="cursor-pointer py-2 text-xs font-medium">Ver detalhes da empresa</summary>
          <dl class="registry-card-data grid gap-3 pt-2 text-xs">
            <div><dt>Inscrição estadual</dt><dd>{{ row.company.inscricao_estadual || '—' }}</dd></div>
            <div><dt>Operação</dt><dd>{{ row.company.operacao || '—' }}</dd></div>
            <div><dt>Porcentagem de serviço</dt><dd>{{ fmtPct(row.company.percentual_servico) }}</dd></div>
            <div><dt>Site</dt><dd>{{ row.company.site_url || '—' }}</dd></div>
            <div><dt>IP</dt><dd :class="{ 'text-red-600': ipRepetido(row) }">{{ row.company.ip || '—' }}{{ ipRepetido(row) ? ' · repetido' : '' }}</dd><dd v-if="situacaoAdspower(row.company)" :class="situacaoAdspower(row.company)!.classe">{{ situacaoAdspower(row.company)!.texto }}</dd></div>
            <div><dt>Observação</dt><dd class="whitespace-pre-wrap">{{ row.company.obs || '—' }}</dd></div>
            <div><dt>Marketplaces</dt><dd class="mt-1 space-y-1"><div v-for="mk in MARKETPLACES" :key="mk">{{ MARKETPLACE_SHORT[mk] }}: {{ row.stores[mk] ? mobileStoreStatus(row.stores[mk]!.status) : (row.company.enabled_marketplaces || []).includes(mk) ? 'Sem conta' : 'Bloqueado' }}</div></dd></div>
            <div v-if="isAdmin"><dt>Certificado digital</dt><dd>{{ row.certificado ? row.certificado.filename : 'Nenhum cadastrado' }}</dd><dd v-if="row.certificado">{{ row.certificado.has_password ? 'Com senha' : 'Sem senha' }}<span v-if="vencimentoCertificado(row.certificado)"> · {{ vencimentoCertificado(row.certificado)!.vencido ? 'Venceu' : 'Vence' }} {{ vencimentoCertificado(row.certificado)!.texto }}</span></dd></div>
          </dl>
          <div class="mt-3 flex flex-wrap gap-2">
            <Button v-if="isAdmin" size="sm" variant="outline" @click="alternarCertificado(row)">Certificados</Button>
            <Button v-if="isAdmin" size="sm" variant="outline" @click="abrirProxy(row)">Proxy</Button>
            <Button v-if="isAdmin && row.company.proxy_configurado" size="sm" variant="outline" @click="abrirIpCelular(row)">Usar este IP no celular</Button>
            <Button v-if="canEdit" size="sm" variant="outline" @click="openCompanyTable(row)">Editar na tabela</Button>
          </div>
        </details>
      </article>
    </section>
    <p v-if="mobileTableView" class="text-xs text-muted-foreground lg:hidden">Modo tabela: deslize para acessar todas as colunas de edição.</p>
    <!-- M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho
         inteiro e linha com o mouse na cor do tema (a Empresa, fixa, também, e segue opaca),
         células brancas 12px/400 pretas na letra do sistema (CNPJ e IP sem mono), tudo no centro
         e à esquerda só a Empresa e a Obs (texto comprido), sem maiúsculas no cabeçalho (siglas
         ficam), sem linha vertical nem sombra; uma moldura só, a de fora (0,75px, raio 4px).
         Saíram o fundo, a sombra, o traço, o hover da linha e das células, o negrito e o mono
         próprios, que venciam os comuns. Ficam o sublinhado azul de edição, o IP repetido em
         vermelho e os selos das plataformas. Os campos de edição das colunas do centro também
         escrevem no centro (o texto não pula para a esquerda ao editar).
         M-417: rola por dentro até o pé da tela (abaixo de 1024px, os 65dvh de antes); o balão da
         loja fica solto da rolagem (v-menu-celula), para não ser cortado na última linha nem na
         última coluna, e some com a célula. O cabeçalho (z-20) passa por cima da coluna parada
         (z-10) ao rolar. -->
    <div class="companies-table min-w-0 rounded border-[0.75px] overflow-auto overscroll-x-contain max-h-[65dvh] lg:max-h-[max(240px,calc(100vh-240px))]" :class="mobileTableView ? 'block' : 'hidden lg:block'" role="region" aria-label="Empresas e marketplaces" tabindex="0">
      <table class="tabela-padrao w-full text-sm">
        <thead class="sticky top-0 z-20">
          <tr>
            <th class="w-8 px-2 py-2" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="px-3 py-2 sticky left-0 z-20">Empresa</th>
            <th class="px-3 py-2">UF</th>
            <th class="px-3 py-2">CNPJ</th>
            <th class="px-3 py-2">I.E.</th>
            <th class="px-3 py-2">conta</th>
            <th class="px-3 py-2">Responsável</th>
            <th class="px-3 py-2">operação</th>
            <th class="px-3 py-2">contabilidade</th>
            <th class="px-3 py-2 whitespace-nowrap" :title="`${PCT_EMPRESA_DICA} (Emissão de Serviço)`">Porcentagem</th>
            <th class="px-3 py-2" title="IP de saída da empresa nos marketplaces — cada empresa tem o seu, sem repetir">IP</th>
            <th v-if="isAdmin" class="px-3 py-2 whitespace-nowrap">certificado digital</th>
            <th v-for="mk in MARKETPLACES" :key="mk" class="px-2 py-2">
              {{ MARKETPLACE_SHORT[mk] }}
            </th>
            <th class="px-3 py-2 text-left">obs</th>
          </tr>
        </thead>
        <!-- M-1123: o texto das linhas em minúsculas, só na exibição (o cabeçalho fica como está e o
             campo aberto para editar mostra o texto como está gravado). -->
        <tbody class="empresas-minusculas">
          <tr v-for="row in filteredRows" :id="`company-row-${row.company.id}`" :key="row.company.id">
            <!-- M-569: a caixinha de seleção (1ª coluna; só marca, não abre nem edita). -->
            <td class="w-8 px-2 py-2 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <td
              class="px-3 py-2 sticky left-0 z-10 bg-background"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'razao_social') }"
              @click="canEdit && !isEditingCell(row, 'razao_social') && startEditCell(row, 'razao_social')"
            >
              <input
                v-if="isEditingCell(row, 'razao_social')"
                v-model="editCellValue"
                type="text"
                class="w-full text-sm bg-transparent outline-none border-b border-blue-500"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'razao_social')"
                @keydown.enter.prevent="commitEditCell(row, 'razao_social')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <!-- M-569: sem a lixeira e sem o "Abrir empresa" do nome (abrir passou ao apelido, na
                   coluna conta); excluir só pela lixeira da barra. -->
              <div v-else class="flex items-center gap-1">
                <span class="company-name min-w-0 flex-1 truncate" :title="row.company.razao_social">
                  {{ row.company.razao_social }}
                </span>
              </div>
            </td>
            <td
              class="px-3 py-2"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'uf') }"
              @click="canEdit && !isEditingCell(row, 'uf') && startEditCell(row, 'uf')"
            >
              <input
                v-if="isEditingCell(row, 'uf')"
                v-model="editCellValue"
                type="text"
                maxlength="2"
                class="w-12 text-sm bg-transparent outline-none border-b border-blue-500 uppercase text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'uf')"
                @keydown.enter.prevent="commitEditCell(row, 'uf')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.uf }">{{ row.company.uf || '—' }}</span>
            </td>
            <td
              class="px-3 py-2"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'cnpj') }"
              @click="canEdit && !isEditingCell(row, 'cnpj') && startEditCell(row, 'cnpj')"
            >
              <input
                v-if="isEditingCell(row, 'cnpj')"
                v-model="editCellValue"
                type="text"
                class="w-full text-xs bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'cnpj')"
                @keydown.enter.prevent="commitEditCell(row, 'cnpj')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.cnpj }">{{ row.company.cnpj || '—' }}</span>
            </td>
            <td
              class="px-3 py-2"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'inscricao_estadual') }"
              @click="canEdit && !isEditingCell(row, 'inscricao_estadual') && startEditCell(row, 'inscricao_estadual')"
            >
              <input
                v-if="isEditingCell(row, 'inscricao_estadual')"
                v-model="editCellValue"
                type="text"
                class="w-full text-sm bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'inscricao_estadual')"
                @keydown.enter.prevent="commitEditCell(row, 'inscricao_estadual')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.inscricao_estadual }">
                {{ row.company.inscricao_estadual || '—' }}
              </span>
            </td>
            <td
              class="px-3 py-2"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'apelido') }"
              @click="canEdit && !isEditingCell(row, 'apelido') && startEditCell(row, 'apelido')"
            >
              <input
                v-if="isEditingCell(row, 'apelido')"
                v-model="editCellValue"
                type="text"
                class="w-full text-sm bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                data-campo-apelido
                @input="editCellValue = emMinusculas($event)"
                @blur="commitEditCell(row, 'apelido')"
                @keydown.enter.prevent="commitEditCell(row, 'apelido')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <!-- M-569: o apelido abre a página da empresa (era o símbolo "Abrir empresa" ao lado
                   da razão social). O resto da célula continua editando o apelido, como hoje. -->
              <NuxtLink
                v-else
                :to="`/companies/${row.company.id}`"
                class="text-primary hover:underline"
                title="Abrir empresa"
                data-abrir-empresa
                @click.stop
              >{{ row.company.apelido }}</NuxtLink>
            </td>
            <td
              class="px-3 py-2 max-w-40"
              :class="{
                'cursor-pointer': canEdit && editingResp !== row.company.id,
              }"
              :title="row.company.responsavel_nome || ''"
              @click="canEdit && editingResp !== row.company.id && startEditResp(row)"
            >
              <input
                v-if="editingResp === row.company.id"
                v-model="respValue"
                type="text"
                list="resp-nomes"
                class="w-full text-xs bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="respSaving"
                autofocus
                @blur="commitEditResp(row)"
                @keydown.enter.prevent="commitEditResp(row)"
                @keydown.escape.prevent="cancelEditResp"
              />
              <span
                v-else
                :class="{ 'text-muted-foreground': !row.company.responsavel_nome }"
                class="block truncate"
              >
                {{ row.company.responsavel_nome || '—' }}
              </span>
            </td>
            <td
              class="px-3 py-2 max-w-40"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'operacao') }"
              :title="row.company.operacao || ''"
              @click="canEdit && !isEditingCell(row, 'operacao') && startEditCell(row, 'operacao')"
            >
              <input
                v-if="isEditingCell(row, 'operacao')"
                v-model="editCellValue"
                type="text"
                class="w-full text-xs bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'operacao')"
                @keydown.enter.prevent="commitEditCell(row, 'operacao')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.operacao }" class="block truncate">
                {{ row.company.operacao || '—' }}
              </span>
            </td>
            <td
              class="px-3 py-2 max-w-40"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'contabilidade') }"
              :title="row.company.contabilidade || ''"
              @click="canEdit && !isEditingCell(row, 'contabilidade') && startEditCell(row, 'contabilidade')"
            >
              <input
                v-if="isEditingCell(row, 'contabilidade')"
                v-model="editCellValue"
                type="text"
                class="w-full text-xs bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'contabilidade')"
                @keydown.enter.prevent="commitEditCell(row, 'contabilidade')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.contabilidade }" class="block truncate">
                {{ row.company.contabilidade || '—' }}
              </span>
            </td>
            <td
              class="px-3 py-2 whitespace-nowrap tabular-nums"
              :class="{ 'cursor-pointer': canEdit && !isEditingCell(row, 'percentual_servico') }"
              :title="PCT_EMPRESA_DICA"
              @click="canEdit && !isEditingCell(row, 'percentual_servico') && startEditCell(row, 'percentual_servico')"
            >
              <span v-if="isEditingCell(row, 'percentual_servico')" class="inline-flex items-center gap-0.5">
                <input
                  v-model="editCellValue"
                  type="text"
                  inputmode="decimal"
                  placeholder="0,5"
                  :aria-label="`Porcentagem de ${row.company.apelido} (${PCT_EMPRESA_DICA})`"
                  class="w-14 text-xs bg-transparent outline-none border-b tabular-nums"
                  :class="editCellInvalida ? 'border-red-500 dark:border-red-400' : 'border-blue-500'"
                  :aria-invalid="editCellInvalida ? 'true' : undefined"
                  :disabled="editCellSaving"
                  autofocus
                  @blur="commitEditCell(row, 'percentual_servico')"
                  @keydown.enter.prevent="commitEditCell(row, 'percentual_servico')"
                  @keydown.escape.prevent="cancelEditCell"
                />
                <span class="text-muted-foreground">%</span>
              </span>
              <span v-else :class="{ 'text-muted-foreground': !row.company.percentual_servico }">
                {{ fmtPct(row.company.percentual_servico) }}
              </span>
            </td>
            <td
              class="px-3 py-2 whitespace-nowrap"
              :class="{ 'cursor-pointer': (row.company.proxy_configurado ? isAdmin : canEdit) && !isEditingCell(row, 'ip') }"
              :title="ipRepetido(row) ? 'Esse IP aparece em mais de uma empresa' : (row.company.ip || 'sem IP')"
              @click="cliqueNoIp(row)"
            >
              <input
                v-if="isEditingCell(row, 'ip')"
                v-model="editCellValue"
                type="text"
                autocapitalize="off"
                spellcheck="false"
                placeholder="72.60.155.3"
                class="w-32 text-xs bg-transparent outline-none border-b border-blue-500 text-center"
                :disabled="editCellSaving"
                autofocus
                @blur="commitEditCell(row, 'ip')"
                @keydown.enter.prevent="commitEditCell(row, 'ip')"
                @keydown.escape.prevent="cancelEditCell"
              />
              <span
                v-else
                :class="ipRepetido(row) ? 'text-red-600 font-semibold' : !row.company.ip ? 'text-muted-foreground' : ''"
              >
                {{ row.company.ip || '—' }}<span v-if="ipRepetido(row)"> ⚠ repetido</span>
              </span>
              <span
                v-if="!isEditingCell(row, 'ip') && situacaoAdspower(row.company)"
                class="ml-1 font-sans"
                :class="situacaoAdspower(row.company)!.classe"
                :title="situacaoAdspower(row.company)!.texto"
                :aria-label="situacaoAdspower(row.company)!.texto"
              >{{ situacaoAdspower(row.company)!.simbolo }}</span>
              <button
                v-if="isAdmin && !isEditingCell(row, 'ip')"
                type="button"
                class="ml-1 inline-flex rounded p-0.5 align-middle font-sans hover:bg-accent"
                :class="row.company.proxy_configurado ? 'text-green-600' : 'text-muted-foreground'"
                :title="row.company.proxy_configurado ? 'Proxy com usuário e senha — editar' : 'Configurar proxy (porta, usuário e senha)'"
                :aria-label="`Proxy de ${row.company.apelido}`"
                @click.stop="abrirProxy(row)"
              >
                <KeyRound class="size-3.5" />
              </button>
              <button
                v-if="isAdmin && !isEditingCell(row, 'ip') && row.company.proxy_configurado"
                type="button"
                class="ml-0.5 inline-flex rounded p-0.5 align-middle font-sans text-primary hover:bg-accent"
                title="Usar este IP no celular"
                :aria-label="`Usar o IP de ${row.company.apelido} no celular`"
                @click.stop="abrirIpCelular(row)"
              >
                <Smartphone class="size-3.5" />
              </button>

            </td>
            <td v-if="isAdmin" class="px-3 py-2 whitespace-nowrap">
              <button
                type="button"
                class="rounded px-1.5 py-0.5 hover:bg-accent/40"
                :aria-expanded="certAberto === row.company.id"
                @click="alternarCertificado(row)"
              >
                <template v-if="!row.certificado">
                  <span class="text-muted-foreground">+ adicionar</span>
                </template>
                <template v-else>
                  <span v-if="row.certificado.has_password" class="text-green-600">🔒 com senha</span>
                  <span v-else class="text-amber-600">⚠ sem senha</span>
                  <span
                    v-if="vencimentoCertificado(row.certificado)"
                    class="ml-1"
                    :class="vencimentoCertificado(row.certificado)!.vencido
                      ? 'text-red-600 font-semibold'
                      : vencimentoCertificado(row.certificado)!.vencendo ? 'text-amber-600' : 'text-muted-foreground'"
                  >
                    · {{ vencimentoCertificado(row.certificado)!.vencido ? 'venceu' : 'vence' }}
                    {{ vencimentoCertificado(row.certificado)!.texto }}
                  </span>
                </template>
              </button>

              <!-- Abre fora da tabela: dentro dela a caixa de rolagem cortava o
                   painel, e com a busca filtrando uma empresa ele sumia. -->
              <Teleport to="body">
              <div
                v-if="certAberto === row.company.id"
                class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
                @click.self="fecharCertificado"
                @keydown.escape="fecharCertificado"
              >
              <div
                role="dialog"
                aria-modal="true"
                :aria-label="`Certificado digital de ${row.company.apelido}`"
                class="company-dialog flex w-full max-w-lg max-h-[calc(100vh-2rem)] flex-col rounded-xl border bg-background text-left text-sm shadow-xl whitespace-normal"
              >
                <!-- cabeçalho -->
                <div class="flex items-start gap-3 border-b px-5 py-4">
                  <div class="rounded-lg bg-primary/10 p-2 text-primary">
                    <ShieldCheck class="size-5" />
                  </div>
                  <div class="min-w-0 flex-1">
                    <h2 class="font-semibold leading-tight">Certificado digital</h2>
                    <p class="truncate text-xs text-muted-foreground">
                      {{ row.company.apelido }}
                      <template v-if="certificadosDoPainel(row).length">
                        · {{ certificadosDoPainel(row).length }}
                        {{ certificadosDoPainel(row).length === 1 ? 'certificado' : 'certificados' }}
                      </template>
                    </p>
                  </div>
                  <button
                    type="button"
                    class="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
                    aria-label="fechar"
                    @click="fecharCertificado"
                  >
                    <X class="size-4" />
                  </button>
                </div>

                <!-- certificados -->
                <div
                  v-if="certErro || certificadosDoPainel(row).length || !certNovoAberto"
                  class="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 sm:px-5 py-4"
                >
                  <div
                    v-if="certErro"
                    role="alert"
                    class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
                  >
                    {{ certErro }}
                  </div>

                  <ul v-if="certificadosDoPainel(row).length" class="space-y-2">
                    <li
                      v-for="(c, i) in certificadosDoPainel(row)"
                      :key="c.id"
                      class="overflow-hidden rounded-lg border transition-colors"
                      :class="certAcao?.id === c.id ? 'border-primary/50 ring-1 ring-primary/20' : ''"
                    >
                      <div class="flex items-start gap-3 p-3">
                        <KeyRound class="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                        <div class="min-w-0 flex-1">
                          <div class="flex items-start gap-2">
                            <span class="line-clamp-2 break-words font-medium leading-snug" :title="c.filename">{{ c.filename }}</span>
                            <span
                              v-if="i === 0 && certificadosDoPainel(row).length > 1"
                              class="shrink-0 rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary"
                              title="É o que aparece na tabela"
                            >atual</span>
                          </div>
                          <div class="mt-1.5 flex flex-wrap gap-1.5 text-[11px] font-medium">
                            <span
                              v-if="c.has_password"
                              class="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-0.5 text-green-800 dark:bg-green-950/50 dark:text-green-300"
                            ><Lock class="size-3" /> com senha</span>
                            <span
                              v-else
                              class="rounded-full bg-amber-100 px-2 py-0.5 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300"
                            >sem senha</span>
                            <span
                              v-if="vencimentoCertificado(c)"
                              class="rounded-full px-2 py-0.5"
                              :class="vencimentoCertificado(c)!.vencido
                                ? 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300'
                                : vencimentoCertificado(c)!.vencendo
                                  ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300'
                                  : 'bg-muted text-muted-foreground'"
                            >{{ vencimentoCertificado(c)!.vencido ? 'venceu' : 'vence' }} {{ vencimentoCertificado(c)!.texto }}</span>
                            <span v-else class="rounded-full bg-muted px-2 py-0.5 text-muted-foreground">sem data de vencimento</span>
                          </div>
                        </div>
                        <div class="flex shrink-0 items-center">
                          <button
                            type="button"
                            class="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40"
                            :title="certBaixandoId === c.id ? 'baixando…' : 'Baixar'"
                            :aria-label="`Baixar ${c.filename}`"
                            :disabled="certOcupado()"
                            @click="pedirAcaoCertificado(row, c, 'baixar')"
                          >
                            <RefreshCw v-if="certBaixandoId === c.id" class="size-4 animate-spin" />
                            <Download v-else class="size-4" />
                          </button>
                          <button
                            type="button"
                            class="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40"
                            title="Editar vencimento e senha"
                            :aria-label="`Editar vencimento e senha de ${c.filename}`"
                            :aria-expanded="certAcao?.id === c.id && certAcao?.tipo === 'editar'"
                            :disabled="certOcupado()"
                            @click="pedirAcaoCertificado(row, c, 'editar')"
                          >
                            <Pencil class="size-4" />
                          </button>
                          <button
                            type="button"
                            class="rounded-md p-1.5 text-muted-foreground hover:bg-red-50 hover:text-red-600 disabled:opacity-40 dark:hover:bg-red-950/40"
                            :title="certExcluindo === c.id ? 'excluindo…' : 'Excluir certificado'"
                            :aria-label="`Excluir ${c.filename}`"
                            :disabled="certOcupado()"
                            @click="excluirCertificado(row, c)"
                          >
                            <Trash2 class="size-4" />
                          </button>
                        </div>
                      </div>

                      <!-- baixar: a senha é a trava -->
                      <div v-if="certAcao?.id === c.id && certAcao.tipo === 'baixar'" class="space-y-2 border-t bg-muted/30 px-3 py-3">
                        <div class="text-xs font-medium">Senha do certificado para baixar</div>
                        <div class="flex items-center gap-2">
                          <Input
                            v-model="certSenhaAcao"
                            type="password"
                            autocomplete="off"
                            data-lpignore="true"
                            data-1p-ignore
                            placeholder="senha do certificado"
                            :aria-label="`Senha para baixar ${c.filename}`"
                            class="h-9"
                            @keydown.enter.prevent="confirmarBaixarCertificado(row, c)"
                            @keydown.escape.stop="fecharAcaoCertificado"
                          />
                          <Button size="sm" :disabled="certAcaoRodando" @click="confirmarBaixarCertificado(row, c)">Baixar</Button>
                          <Button size="sm" variant="ghost" @click="fecharAcaoCertificado">Cancelar</Button>
                        </div>
                      </div>

                      <!-- editar: vencimento e senha -->
                      <div v-if="certAcao?.id === c.id && certAcao.tipo === 'editar'" class="space-y-3 border-t bg-muted/30 px-3 py-3">
                        <div class="grid gap-3 sm:grid-cols-2">
                          <label class="space-y-1">
                            <span class="text-xs font-medium">Vencimento</span>
                            <Input v-model="certEdVence" type="date" class="h-9" />
                          </label>
                          <label v-if="c.has_password" class="space-y-1">
                            <span class="text-xs font-medium">Senha atual</span>
                            <Input
                              v-model="certEdSenhaAtual"
                              type="password"
                              autocomplete="off"
                              data-lpignore="true"
                              data-1p-ignore
                              placeholder="para trocar ou excluir"
                              class="h-9"
                            />
                          </label>
                        </div>
                        <label class="block space-y-1">
                          <span class="text-xs font-medium">{{ c.has_password ? 'Nova senha (opcional)' : 'Senha (opcional) — trava o download' }}</span>
                          <Input
                            v-model="certEdNovaSenha"
                            type="password"
                            autocomplete="new-password"
                            data-lpignore="true"
                            data-1p-ignore
                            :placeholder="c.has_password ? 'deixe em branco para manter' : 'sem senha, qualquer admin baixa'"
                            class="h-9"
                            @keydown.enter.prevent="salvarEdicaoCertificado(row, c)"
                          />
                        </label>
                        <div class="flex items-center justify-between gap-2 pt-1">
                          <button
                            v-if="c.has_password"
                            type="button"
                            class="text-xs font-medium text-red-600 hover:underline disabled:opacity-50"
                            :disabled="certAcaoRodando"
                            @click="excluirSenhaCertificado(row, c)"
                          >
                            Excluir senha
                          </button>
                          <span v-else />
                          <div class="flex gap-2">
                            <Button size="sm" variant="ghost" @click="fecharAcaoCertificado">Cancelar</Button>
                            <Button size="sm" :disabled="certAcaoRodando" @click="salvarEdicaoCertificado(row, c)">
                              {{ certAcaoRodando ? 'Salvando…' : 'Salvar' }}
                            </Button>
                          </div>
                        </div>
                      </div>
                    </li>
                  </ul>
                  <p v-else-if="!certNovoAberto" class="py-2 text-center text-xs text-muted-foreground">
                    Nenhum certificado cadastrado.
                  </p>
                </div>

                <!-- adicionar certificado -->
                <div class="px-5 py-4" :class="certErro || certificadosDoPainel(row).length || !certNovoAberto ? 'border-t' : ''">
                  <button
                    v-if="!certNovoAberto"
                    type="button"
                    class="flex w-full items-center justify-center gap-2 rounded-lg border border-dashed py-2.5 text-sm text-muted-foreground transition-colors hover:border-primary hover:text-primary disabled:opacity-50"
                    :disabled="certOcupado()"
                    @click="certNovoAberto = true"
                  >
                    <Plus class="size-4" /> Adicionar certificado
                  </button>
                  <div v-else class="space-y-3">
                    <div class="text-sm font-medium">Adicionar certificado</div>
                    <label
                      class="flex cursor-pointer items-center gap-3 rounded-lg border border-dashed px-3 py-3 transition-colors hover:border-primary hover:bg-muted/40"
                    >
                      <Upload class="size-4 shrink-0 text-muted-foreground" />
                      <span class="min-w-0 flex-1 truncate" :class="certArquivo ? 'font-medium' : 'text-muted-foreground'">
                        {{ certArquivo ? certArquivo.name : 'Escolher arquivo .pfx ou .p12' }}
                      </span>
                      <input type="file" accept=".pfx,.p12" class="sr-only" @change="escolherArquivoCertificado" />
                    </label>
                    <div class="grid gap-3 sm:grid-cols-2">
                      <label class="space-y-1">
                        <span class="text-xs font-medium">Senha (opcional)</span>
                        <div class="relative">
                          <Input
                            v-model="certSenha"
                            :type="certMostrarDigitada ? 'text' : 'password'"
                            autocomplete="new-password"
                            data-lpignore="true"
                            data-1p-ignore
                            placeholder="trava o download"
                            class="h-9 pr-9"
                            @keydown.enter.prevent="adicionarCertificado(row)"
                          />
                          <button
                            type="button"
                            class="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground hover:text-foreground"
                            :aria-label="certMostrarDigitada ? 'esconder a senha' : 'mostrar o que estou digitando'"
                            @click="certMostrarDigitada = !certMostrarDigitada"
                          >
                            <EyeOff v-if="certMostrarDigitada" class="size-4" />
                            <Eye v-else class="size-4" />
                          </button>
                        </div>
                      </label>
                      <label class="space-y-1">
                        <span class="text-xs font-medium">Vence em</span>
                        <Input v-model="certVence" type="date" class="h-9" />
                      </label>
                    </div>
                    <div class="flex justify-end gap-2">
                      <Button
                        v-if="certificadosDoPainel(row).length"
                        size="sm"
                        variant="ghost"
                        @click="limparNovoCertificado(); certNovoAberto = false"
                      >Cancelar</Button>
                      <Button size="sm" :disabled="certOcupado() || !certArquivo" @click="adicionarCertificado(row)">
                        {{ certSalvando ? 'Adicionando…' : 'Adicionar' }}
                      </Button>
                    </div>
                  </div>
                </div>
              </div>
              </div>
              </Teleport>
            </td>
            <td v-for="mk in MARKETPLACES" :key="mk" class="px-2 py-2 relative">
              <template v-if="row.stores[mk]">
                <button
                  v-if="canEdit"
                  :class="[STORE_STATUS_CLASSES[row.stores[mk]!.status], 'cursor-pointer hover:bg-accent/40 px-1.5 rounded']"
                  :title="`${MARKETPLACE_SHORT[mk]} — clique para opções`"
                  @click.stop="openCellPopover(row.company.id, mk)"
                >{{ STORE_STATUS_LABELS[row.stores[mk]!.status] }}</button>
                <span v-else :class="STORE_STATUS_CLASSES[row.stores[mk]!.status]">
                  {{ STORE_STATUS_LABELS[row.stores[mk]!.status] }}
                </span>
                <div
                  v-if="cellPopoverFor === `${row.company.id}:${mk}`"
                  v-menu-celula
                  data-cell-popover
                  class="fixed z-[45] w-56 max-h-[calc(100dvh-16px)] overflow-y-auto rounded-md border bg-popover p-2 shadow-lg text-left text-xs"
                  @click.stop
                >
                  <div class="px-1 pb-2 border-b border-border space-y-0.5">
                    <div class="font-semibold uppercase text-[10px] text-muted-foreground">
                      {{ row.company.apelido }} · {{ MARKETPLACE_SHORT[mk] }}
                    </div>
                    <template v-if="storeInfoFor(row, mk)">
                      <div><span class="text-muted-foreground">Fone:</span> {{ storeInfoFor(row, mk)!.phone || '—' }}</div>
                      <div class="flex items-center gap-1">
                        <span class="text-muted-foreground">Email:</span>
                        <span class="truncate">{{ storeInfoFor(row, mk)!.email || '—' }}</span>
                        <button
                          v-if="podeTrocarEmail && emailEditFor !== `${row.company.id}:${mk}`"
                          class="ml-auto shrink-0 inline-flex items-center gap-0.5 text-primary hover:underline"
                          title="Trocar o e-mail desta conta (muda também na aba Contas)"
                          @click="abrirTrocaEmail(row, mk)"
                        ><Pencil class="w-3 h-3" />trocar</button>
                      </div>
                      <div v-if="podeTrocarEmail && emailEditFor === `${row.company.id}:${mk}`" data-troca-email class="py-1 space-y-1">
                        <Input
                          v-model="emailNovo"
                          list="emails-livres-conta"
                          placeholder="novo e-mail"
                          class="h-7 text-xs"
                          maxlength="256"
                          @keydown.enter.prevent="salvarEmail(row, mk)"
                          @keydown.esc.prevent="fecharTrocaEmail()"
                        />
                        <datalist id="emails-livres-conta">
                          <option v-for="c in emailsLivres" :key="c.id" :value="c.codigo" />
                        </datalist>
                        <p class="text-[10px] text-muted-foreground leading-tight">
                          Muda também na aba Contas. As sugestões são os e-mails livres na {{ MARKETPLACE_SHORT[mk] }}.
                        </p>
                        <p v-if="emailErro" class="text-[10px] text-destructive leading-tight">{{ emailErro }}</p>
                        <div class="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" class="h-6 px-2 text-xs" @click="fecharTrocaEmail()">Cancelar</Button>
                          <Button
                            size="sm"
                            class="h-6 px-2 text-xs"
                            :disabled="emailSalvando || !emailNovo.trim()"
                            @click="salvarEmail(row, mk)"
                          >{{ emailSalvando ? 'Salvando…' : 'Salvar' }}</Button>
                        </div>
                      </div>
                      <p
                        v-if="emailAviso && emailAviso.key === `${row.company.id}:${mk}`"
                        class="text-[10px] text-green-600 leading-tight"
                      >{{ emailAviso.texto }}</p>
                      <div><span class="text-muted-foreground">Servidor:</span> {{ storeInfoFor(row, mk)!.server || '—' }}</div>
                    </template>
                    <div v-else class="text-muted-foreground">Sem store_info vinculada.</div>
                  </div>
                  <button
                    v-if="isAdmin && row.stores[mk]?.id"
                    class="w-full text-left mt-1 px-2 py-1 rounded hover:bg-destructive/10 text-destructive"
                    @click="removeStoreCell(row, mk)"
                  >
                    Remover conta
                  </button>
                  <p v-else-if="!row.stores[mk]?.id && isAdmin" class="mt-1 text-[10px] text-muted-foreground italic">
                    Detectado via store_info — sem registro em stores. Remova pela aba Contas.
                  </p>
                </div>
              </template>
              <template v-else-if="!(row.company.enabled_marketplaces || []).includes(mk)">
                <button
                  v-if="canEdit"
                  class="text-red-500 font-semibold"
                  :title="`${MARKETPLACE_SHORT[mk]} bloqueado para esta empresa — clique para liberar`"
                  @click="toggleMarketplaceEnabled(row, mk)"
                >×</button>
                <span v-else class="text-red-500" :title="`${MARKETPLACE_SHORT[mk]} bloqueado`">×</span>
              </template>
              <button
                v-else-if="isAdmin"
                class="text-muted-foreground hover:text-foreground"
                :title="`Criar conta em ${MARKETPLACE_SHORT[mk]}`"
                @click="createStoreCell(row.company.id, mk)"
              >+</button>
            </td>
            <td
              class="px-3 py-2 max-w-48 text-left"
              :class="{ 'cursor-pointer': canEdit && editingObs !== row.company.id }"
              :title="row.company.obs || ''"
              @click="canEdit && editingObs !== row.company.id && startEditObs(row)"
            >
              <input
                v-if="editingObs === row.company.id"
                v-model="obsValue"
                type="text"
                class="w-full text-xs bg-transparent outline-none border-b border-blue-500"
                :disabled="obsSaving"
                autofocus
                @blur="commitEditObs(row)"
                @keydown.enter.prevent="commitEditObs(row)"
                @keydown.escape.prevent="cancelEditObs"
              />
              <span v-else :class="{ 'text-muted-foreground': !row.company.obs }" class="block truncate">
                {{ row.company.obs || '—' }}
              </span>
            </td>
          </tr>
          <tr v-if="!loading && filteredRows.length === 0">
            <td :colspan="MARKETPLACES.length + (isAdmin ? 13 : 12)" class="px-3 py-6 text-center text-muted-foreground">nenhuma empresa</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Nova conta (Store + store_info) -->
    <div
      v-if="isAdmin && newAccountFor"
      class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4"
      @click.self="closeNewAccount"
    >
      <div class="company-dialog bg-background border rounded-lg w-full max-w-md p-4 sm:p-5 space-y-4"
        role="dialog" aria-modal="true" aria-labelledby="new-account-title">
        <div class="flex items-center">
          <div>
            <h2 id="new-account-title" class="text-lg font-semibold">Nova conta</h2>
            <p class="text-xs text-muted-foreground">
              {{ newAccountFor.company.apelido }} · {{ MARKETPLACE_SHORT[newAccountFor.mk] }}
            </p>
          </div>
          <Button class="ml-auto" size="sm" variant="ghost" aria-label="Fechar nova conta" :disabled="newAccountSaving" @click="closeNewAccount">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <p v-if="availableCadastrosLoading" role="status" class="text-sm text-muted-foreground">
            Carregando cadastros disponíveis…
          </p>
          <div>
            <Label>Fone <span class="text-red-500">*</span></Label>
            <select
              v-model="newAccountForm.phoneId"
              :disabled="newAccountSaving || availableCadastrosLoading || !availableCadastrosLoaded"
              class="w-full border rounded px-2 py-1 bg-background text-sm"
            >
              <option value="">— selecione um fone disponível —</option>
              <option v-for="c in availablePhones" :key="c.id" :value="c.id">
                {{ c.codigo }}{{ c.label ? ` · ${c.label}` : '' }}
              </option>
            </select>
            <p v-if="availableCadastrosLoaded && !availablePhones.length" class="text-xs text-amber-600 mt-1">
              Sem fones disponíveis para esta plataforma. Cadastre um em /cadastros.
            </p>
          </div>
          <div>
            <Label>E-mail <span class="text-red-500">*</span></Label>
            <select
              v-model="newAccountForm.emailId"
              :disabled="newAccountSaving || availableCadastrosLoading || !availableCadastrosLoaded"
              class="w-full border rounded px-2 py-1 bg-background text-sm"
            >
              <option value="">— selecione um e-mail disponível —</option>
              <option v-for="c in availableEmails" :key="c.id" :value="c.id">
                {{ c.codigo }}{{ c.label ? ` · ${c.label}` : '' }}
              </option>
            </select>
            <p v-if="availableCadastrosLoaded && !availableEmails.length" class="text-xs text-amber-600 mt-1">
              Sem e-mails disponíveis para esta plataforma. Cadastre um em /cadastros.
            </p>
          </div>
          <div>
            <Label>Servidor <span class="text-red-500">*</span></Label>
            <select
              v-model="newAccountForm.serverId"
              :disabled="newAccountSaving || availableCadastrosLoading || !availableCadastrosLoaded"
              class="w-full border rounded px-2 py-1 bg-background text-sm"
            >
              <option value="">— selecione um servidor disponível —</option>
              <option v-for="c in availableServers" :key="c.id" :value="c.id">
                {{ c.codigo }}{{ c.label ? ` · ${c.label}` : '' }}
              </option>
            </select>
            <p v-if="availableCadastrosLoaded && !availableServers.length" class="text-xs text-amber-600 mt-1">
              Sem servidores disponíveis para esta plataforma. Cadastre um em /cadastros.
            </p>
          </div>
          <p class="text-xs text-muted-foreground">
            Apenas cadastros livres no {{ MARKETPLACE_SHORT[newAccountFor.mk] }} aparecem aqui.
            Cadastros usados somente em outras plataformas continuam disponíveis.
          </p>
        </div>
        <div v-if="availableCadastrosError" role="alert" class="space-y-2">
          <p class="text-sm text-red-500">Não foi possível carregar os cadastros: {{ availableCadastrosError }}</p>
          <Button variant="outline" size="sm" @click="loadAvailableCadastros(newAccountFor.mk)">
            Tentar novamente
          </Button>
        </div>
        <div v-if="newAccountErr" class="text-sm text-red-500">erro: {{ newAccountErr }}</div>
        <div v-if="newAccountResult" class="text-sm rounded border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 px-3 py-2">
          ✓ {{ newAccountResult }}
        </div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="newAccountSaving" @click="closeNewAccount">cancelar</Button>
          <Button
            :disabled="newAccountSaving || !!newAccountResult || availableCadastrosLoading || !availableCadastrosLoaded || !newAccountForm.phoneId || !newAccountForm.emailId || !newAccountForm.serverId"
            @click="submitNewAccount"
          >
            {{ newAccountSaving ? 'criando…' : 'Criar conta' }}
          </Button>
        </div>
      </div>
    </div>

    <div v-if="showNew" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showNew = false">
      <div class="company-dialog bg-background border rounded-lg w-full max-w-lg p-4 sm:p-5 space-y-4" role="dialog" aria-modal="true" aria-labelledby="new-company-title">
        <div class="flex items-center">
          <h2 id="new-company-title" class="text-lg font-semibold">Nova empresa</h2>
          <Button class="ml-auto" size="sm" variant="ghost" aria-label="Fechar nova empresa" @click="showNew = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <div>
            <Label>Razão social *</Label>
            <Input v-model="draft.razao_social" required />
          </div>
          <div class="grid grid-cols-1 min-[400px]:grid-cols-2 gap-3">
            <div>
              <Label>Apelido *</Label>
              <Input v-model="draft.apelido" required data-novo-apelido @input="draft.apelido = emMinusculas($event)" />
            </div>
            <div>
              <Label>UF</Label>
              <Input v-model="draft.uf" maxlength="2" />
            </div>
            <div>
              <Label>CNPJ</Label>
              <Input v-model="draft.cnpj" />
            </div>
            <div>
              <Label>I.E.</Label>
              <Input v-model="draft.inscricao_estadual" />
            </div>
          </div>
          <div>
            <Label>Site</Label>
            <Input v-model="draft.site_url" />
          </div>
          <div class="grid grid-cols-1 min-[400px]:grid-cols-2 gap-3">
            <div>
              <Label>Operação</Label>
              <Input v-model="draft.operacao" />
            </div>
            <div>
              <Label>Contabilidade</Label>
              <Input v-model="draft.contabilidade" />
            </div>
            <div>
              <Label>IP</Label>
              <Input v-model="draft.ip" placeholder="72.60.155.3" autocapitalize="off" spellcheck="false" />
            </div>
            <div>
              <Label for="nova-empresa-pct">Porcentagem</Label>
              <div class="relative">
                <Input
                  id="nova-empresa-pct"
                  v-model="draft.percentual_servico"
                  inputmode="decimal"
                  placeholder="ex.: 0,5"
                  class="pr-7"
                  aria-describedby="nova-empresa-pct-dica"
                />
                <span class="pointer-events-none absolute inset-y-0 right-2.5 flex items-center text-sm text-muted-foreground">%</span>
              </div>
              <p id="nova-empresa-pct-dica" class="mt-1 text-xs text-muted-foreground">{{ PCT_EMPRESA_DICA }}</p>
            </div>
          </div>
          <div>
            <Label>Observação</Label>
            <Input v-model="draft.obs" />
          </div>
        </div>
        <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="creating" @click="showNew = false">cancelar</Button>
          <Button :disabled="creating || !draft.razao_social || !draft.apelido" @click="createCompany">
            {{ creating ? 'criando…' : 'Criar' }}
          </Button>
        </div>
      </div>
    </div>
        <IpCelularPainel v-if="isAdmin" :alvo="ipCelular" :area="/^\/companies(\/|$)/" @fechar="ipCelular = null" />
        <!-- Painel do proxy: um só, fora da tabela (a rolagem cortava e o filtro o fechava). -->
        <Teleport to="body">
        <div
          v-if="proxyAberto"
          class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          @click.self="fecharProxy"
          @keydown.escape="fecharProxy"
        >
        <div
          role="dialog"
          aria-modal="true"
          :aria-label="`Proxy de ${proxyLinha?.company.apelido || ''}`"
          class="company-dialog flex w-full max-w-lg max-h-[calc(100vh-2rem)] flex-col rounded-xl border bg-background text-left text-sm font-sans shadow-xl whitespace-normal"
        >
          <div class="flex items-start gap-3 border-b px-5 py-4">
            <div class="rounded-lg bg-primary/10 p-2 text-primary">
              <KeyRound class="size-5" />
            </div>
            <div class="min-w-0 flex-1">
              <h2 class="font-semibold leading-tight">Proxy</h2>
              <p class="truncate text-xs text-muted-foreground">
                {{ proxyLinha?.company.apelido }}
                <template v-if="situacaoDoPainel()">
                  · <span :class="situacaoDoPainel()!.classe">{{ situacaoDoPainel()!.simbolo }}
                    {{ situacaoDoPainel()!.texto }}</span>
                </template>
              </p>
            </div>
            <button
              type="button"
              class="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
              aria-label="fechar"
              @click="fecharProxy"
            >
              <X class="size-4" />
            </button>
          </div>

          <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 sm:px-5 py-4">
            <div
              v-if="proxyErro"
              role="alert"
              class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
            >{{ proxyErro }}</div>
            <div
              v-if="proxyAviso"
              class="rounded-md border border-green-200 bg-green-50 px-3 py-2 text-xs text-green-800 dark:border-green-900 dark:bg-green-950/40 dark:text-green-300"
            >{{ proxyAviso }}</div>
            <p v-if="!proxyDados && !proxyErro" class="text-xs text-muted-foreground">carregando…</p>

            <template v-if="proxyDados">
              <div class="grid gap-3 sm:grid-cols-[1fr_7rem_6rem]">
                <label class="space-y-1">
                  <span class="text-xs font-medium">IP</span>
                  <Input v-model="proxyForm.ip" placeholder="IP público do proxy (ou cole a linha inteira)" class="h-9 font-mono" autocomplete="off" spellcheck="false" />
                </label>
                <label class="space-y-1">
                  <span class="text-xs font-medium">Tipo</span>
                  <select v-model="proxyForm.tipo" class="h-9 w-full rounded-md border border-input bg-background px-2 text-sm">
                    <option value="socks5">SOCKS5</option>
                    <option value="http">HTTP</option>
                  </select>
                </label>
                <label class="space-y-1">
                  <span class="text-xs font-medium">Porta</span>
                  <Input v-model="proxyForm.porta" inputmode="numeric" placeholder="7128" class="h-9 font-mono" />
                </label>
              </div>
              <div class="grid gap-3 sm:grid-cols-2">
                <label class="space-y-1">
                  <span class="text-xs font-medium">Usuário</span>
                  <Input v-model="proxyForm.usuario" placeholder="px…" class="h-9 font-mono" autocomplete="off" spellcheck="false" data-lpignore="true" data-1p-ignore />
                </label>
                <label class="space-y-1">
                  <span class="text-xs font-medium">Senha</span>
                  <div class="relative">
                    <Input
                      v-model="proxyForm.senha"
                      :type="proxyMostrar ? 'text' : 'password'"
                      autocomplete="new-password"
                      data-lpignore="true"
                      data-1p-ignore
                      :disabled="proxyApagarSenha"
                      :placeholder="proxyDados.tem_senha ? '•••••• guardada' : 'senha do proxy'"
                      class="h-9 pr-9 font-mono"
                    />
                    <button
                      type="button"
                      class="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground hover:text-foreground"
                      :aria-label="proxyMostrar ? 'esconder a senha' : 'mostrar o que estou digitando'"
                      @click="proxyMostrar = !proxyMostrar"
                    >
                      <EyeOff v-if="proxyMostrar" class="size-4" />
                      <Eye v-else class="size-4" />
                    </button>
                  </div>
                </label>
              </div>
              <div v-if="proxyDados.tem_senha" class="flex flex-wrap items-center gap-3 text-xs">
                <template v-if="!proxySenhaVista">
                  <button type="button" class="text-primary hover:underline" @click="verSenhaProxy()">ver a senha guardada</button>
                </template>
                <template v-else>
                  <span class="font-mono select-all">{{ proxySenhaVista }}</span>
                  <button type="button" class="text-primary hover:underline" @click="proxySenhaVista = null">ocultar</button>
                </template>
                <label class="inline-flex items-center gap-1.5 text-red-600">
                  <input v-model="proxyApagarSenha" type="checkbox" class="size-3.5" /> apagar a senha guardada
                </label>
              </div>

              <div class="space-y-2">
                <div class="text-xs font-medium">Perfis do AdsPower que recebem este proxy</div>
                <div class="flex flex-wrap gap-1.5">
                  <span
                    v-for="pf in proxyDados.perfis.filter(x => x.origem === 'loja')"
                    :key="'l' + pf.profile_no"
                    class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                    :class="pf.compartilhado ? 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300' : 'bg-muted text-foreground'"
                    :title="pf.compartilhado ? 'Também é de outra empresa: o robô NÃO troca' : `${pf.nome || ''} (vem das contas)`"
                  >n{{ pf.profile_no }}<span v-if="pf.compartilhado"> ⚠</span></span>
                  <span
                    v-for="n in proxyExtras"
                    :key="'e' + n"
                    class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                    :class="chipDoExtra(n).classe"
                    :title="chipDoExtra(n).titulo"
                  >
                    n{{ n }}{{ chipDoExtra(n).marca }}
                    <button type="button" class="hover:text-red-600" :aria-label="`tirar o perfil ${n}`" @click="removerExtra(n)"><X class="size-3" /></button>
                  </span>
                  <span v-if="!proxyDados.perfis.length && !proxyExtras.length" class="text-xs text-muted-foreground">nenhum perfil ligado a esta empresa</span>
                </div>
                <div class="flex items-center gap-2">
                  <Input
                    v-model="proxyNovoExtra"
                    inputmode="numeric"
                    placeholder="acrescentar perfil (ex.: 61, 109)"
                    class="h-8 text-xs"
                    @keydown.enter.prevent="adicionarExtras"
                  />
                  <Button size="sm" variant="outline" class="h-8" @click="adicionarExtras">Acrescentar</Button>
                </div>
                <p class="text-[11px] text-muted-foreground">
                  Os cinza vêm das contas (campo servidor). Os azuis são extras desta empresa. ⚠ vermelho = perfil de mais de uma empresa (o robô não troca); ⚠ amarelo = número que não existe no AdsPower.
                </p>
                <ul v-if="proxyDados.sem_perfil.length" class="list-disc pl-5 text-[11px] text-amber-700 dark:text-amber-400">
                  <li v-for="x in proxyDados.sem_perfil" :key="x">{{ x }}</li>
                </ul>
              </div>
            </template>
          </div>

          <div class="flex justify-end gap-2 border-t px-5 py-3">
            <Button size="sm" variant="ghost" @click="fecharProxy">Fechar</Button>
            <Button size="sm" :disabled="proxySalvando || !proxyDados" @click="salvarProxy()">
              {{ proxySalvando ? 'Salvando…' : 'Salvar e aplicar' }}
            </Button>
          </div>
        </div>
        </div>
        </Teleport>
    </template>
  </div>
  <datalist id="resp-nomes">
    <option v-for="n in responsaveisOpts" :key="n" :value="n" />
  </datalist>
</template>

<style scoped>
.company-dialog { max-height: calc(100dvh - 2rem); overflow-y: auto; overscroll-behavior: contain; }
@media (min-width: 640px) and (max-width: 1023px) {
  .company-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.registry-card { overflow-wrap: anywhere; }
/* M-1123 (19/12/2026): tudo em minúsculas nas linhas da tabela e nos cartões do celular, só na
   exibição: o cabeçalho, os rótulos do cartão e os botões ficam como estão, e o campo aberto para
   editar mostra o texto como está gravado. */
.empresas-minusculas,
.registry-card :is(h2, p),
.registry-card-data dd,
.registry-card [aria-label="Contas da empresa"] > span { text-transform: lowercase; }
.empresas-minusculas :is(input, textarea, select):not(.uppercase) { text-transform: none; }
.registry-card-data > div { min-width: 0; }
.registry-card-data dt { color: hsl(var(--muted-foreground)); }
.registry-card-data dd { margin-top: .25rem; overflow-wrap: anywhere; }
/* M-569: a Empresa continua à esquerda. O padrão das tabelas (.tabela-padrao, globals.css) põe à
   esquerda só a 1ª coluna, que agora é a caixinha de seleção; sem isto a razão social (e o
   título "Empresa") iria para o centro. */
.companies-table > table > :is(thead, tbody) > tr > :is(th, td):nth-child(2):not(:only-child) { text-align: left; }
@media (max-width: 1023px) {
  .companies-table > table { min-width: 90rem; }
  /* A Empresa (a 2ª: a 1ª é a caixinha de seleção, M-569). */
  .companies-table :is(th, td):nth-child(2) { width: 10.5rem; min-width: 10.5rem; max-width: 10.5rem; padding-inline: .5rem; }
  .company-name { white-space: normal; overflow-wrap: anywhere; font-size: .75rem; line-height: 1.2rem; }
  .company-dialog :deep(input), .company-dialog select { min-width: 0; max-width: 100%; }
  .company-dialog :deep(button) { min-height: 2.5rem; }
}
</style>
