<script setup lang="ts">
import { ORDEM_CATEGORIAS, ROTULO_CATEGORIA, ordenarCategorias } from '~/lib/categorias'
import { vMenuCelula } from '~/lib/menuCelula'
import { apiErrMsg } from '~/lib/apiError'
import { EQUIPES_RESERVA, equipesDaApi, nomePeloNumero, type Equipe } from '~/lib/equipes'
import { EM_BRANCO, caixasLigado, nomeEscondido, opcoesDeNomes, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { numeroLote, rotaDeLote, useSelecaoLote, type AcaoLote, type ResultadoLote } from '~/composables/useSelecaoLote'
import { codigoDaPlataforma, usePlataformas } from '~/composables/usePlataformas'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { Plus, RefreshCw, Search, X, Check, Loader2, Eye, EyeOff, Copy, ExternalLink, AlertCircle, Unlink, Link2, Archive, ChevronDown } from 'lucide-vue-next'

definePageMeta({
  // `/store-info.` (trailing period) shows up consistently in prod logs —
  // browsers/copy-paste tend to inherit the period from surrounding text.
  // Without an alias, Nuxt 404s and the error page itself crashes (Pinia
  // SSR hydration bug, separate issue), surfacing as a hard 500.
  alias: ['/store-info.', '/store-info/'],
  middleware: ['permission'],
  permission: { resource: 'lojas_info', action: 'view' },
})

// Regra de exceção de envio da loja (as "Exceções" da Restrição) — o sweep automático
// de NF barra o pedido pras UFs do campo "Restrição" (uf_restrictions) com produto
// de um centro de custo marcado (restricao_centros, M-676) e LIBERA o que casa uma
// exceção; o resto vai pra Aguardando Cancelamento + "restrição". Vale também pro
// ML (trava do ML no sweep).
type StoreExcecao = {
  tipo: 'valor' | 'sku' | 'palavra'
  valor?: number | null
  termos?: string[] | null
}

type StoreInfo = {
  id: string
  user_id: string
  platform: string
  segment: string | null
  freight: string | null
  cpf_name: string | null
  account_name: string | null
  server: string | null
  cnpj: string | null
  // M-446: o banco da conta (só o nome); ausentes = a API ainda não tem o banco.
  banco_id?: string | null
  banco_nome?: string | null
  email: string | null
  observation: string | null
  shipping_address: string | null
  return_address: string | null
  phone: string | null
  link: string | null
  integration_id: string | null
  sort_order: number
  has_password: boolean
  departments: string[]
  has_pricing: boolean
  has_integration: boolean
  bling_store_id: string | null
  upseseller: boolean | null
  // `duoker` (Duoke) saiu da tela em 13/11/2026: o Duoke deixa de ser usado
  // (o atendimento vai pro Comunicador do DaVinci). A coluna continua no
  // banco e a API ainda devolve o campo — só não aparece mais aqui.
  uf_restrictions: string[] | null
  excecoes: StoreExcecao[] | null
  // M-676: os centros de custo que a Restrição barra ('celular', 'eletro', 'mala'); null = nenhum.
  restricao_centros?: string[] | null
  commercial_team: number | null
  nf_faturador_id: string | null
  // Faturador POR TIPO (0228): {"celular": "<uuid>", "eletro": "<uuid>"}.
  // Contas com 2+ tipos escolhem uma regra por tipo; null = regra única.
  nf_faturador_por_tipo: Record<string, string> | null
  nf_faturador_produto_id: string | null
  nf_etiqueta_id: string | null
  etiqueta_horarios: string | null
  etiqueta_sabado_horario: string | null
  etiqueta_sabado_tags: string | null
  nf_impressao_id: string | null
  // Tipos de Impressão ADICIONAIS da conta (0544), sem o principal.
  nf_impressao_extra_ids?: string[]
  // Tag de envio do Flex (0557): ".sp" ou null; ausente = a tabela ainda não está no banco.
  flex_tag?: string | null
  archived_at: string | null
  created_at: string
  updated_at: string
}

type NfRef = { id: string; label: string }

const UF_OPTIONS = [
  'AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT',
  'PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO',
]

// M-980 (Eduardo 16/12/2026: "troque a coluna tipo em contas por centro de custo"): a coluna
// "Centro de custo" (chave `departments`, a antiga "Tipo") mostra os NOMES dos centros de Cadastros ›
// Centro de custo que têm raiz em Segmentos (GET /api/pricing/store-info-centros, M-979), na ordem
// dessa lista (Celular, Eletro, Mala e os novos de A a Z). Se a lista não vier, ficam os três de
// lib/categorias. O slug é o mesmo de antes (o da raiz): marcar e desmarcar não mudam.
type CentroDaConta = { slug: string; nome: string }
const CENTROS_RESERVA: CentroDaConta[] = ORDEM_CATEGORIAS.map((slug) => ({ slug, nome: ROTULO_CATEGORIA[slug] }))
// Os slugs antigos que não são centro de custo (o Catálogo, que saiu em 06/10/2026, e a Shein): vêm
// no fim da célula com o nome de sempre, para a célula bater com o menu.
const ROTULO_ANTIGO: Record<string, string> = { catalogo: 'Catálogo', shein: 'Shein' }

function centrosDaApi(dados: unknown): CentroDaConta[] | null {
  if (!Array.isArray(dados)) return null
  const lidos = dados.filter((c): c is CentroDaConta =>
    !!c && typeof c.slug === 'string' && !!c.slug && typeof c.nome === 'string' && !!c.nome.trim())
  return lidos.length ? lidos.map((c) => ({ slug: c.slug, nome: c.nome.trim() })) : null
}

type IntegrationRef = {
  id: string
  platform: string
  name: string
  store_id: string | null
}

const STORE_INFO_TO_INTEGRATION_PLATFORM: Record<string, string> = {
  mercadolivre: 'ml',
  ml: 'ml',
  shopee: 'shopee',
  amazon: 'amazon',
  tiktok: 'tiktok',
  temu: 'temu',
  shein: 'shein',
}

const PLATFORM_ALIASES: Record<string, string> = {
  ml: 'mercadolivre',
  mercadolivre: 'mercadolivre',
}

function normPlatform(p: string | null | undefined): string {
  if (!p) return ''
  const lower = p.toLowerCase()
  return PLATFORM_ALIASES[lower] ?? lower
}

// M-757 (Prévia 144, 12/12/2026): o campo Plataforma (Incluir e editar) lista as plataformas do cadastro
// Cadastros › Contas › Plataforma (composables/usePlataformas.ts), em A–Z, com o Nome do cadastro; plataforma
// incluída lá aparece aqui na hora. O valor gravado continua o de hoje: o Mercado Livre segue 'mercadolivre'
// (a conta antiga com 'ml' é a mesma plataforma), as outras o código do cadastro.
const plataformas = usePlataformas()
const PLATFORMS = computed(() => plataformas.lista()
  .map((p) => ({ value: p.codigo === 'ml' ? 'mercadolivre' : p.codigo, label: p.nome }))
  .sort((a, b) => a.label.localeCompare(b.label, 'pt-BR')))

// M-445 (04/12/2026): célula de texto vazia ou "-" mostra "—". Só na tela: o valor gravado não muda.
function textoOuTraco(v: string | null | undefined): string {
  const t = String(v ?? '').trim()
  return !t || t === '-' ? '—' : t
}

// M-445: nome todo em minúsculas ("presencial") ganha a primeira maiúscula; "ML" e "AliExpress" ficam.
function platformLabel(p: string) {
  // M-757: o Nome do cadastro ('mercadolivre' e 'ml' = ML); conta com código fora do cadastro mostra o código.
  const nome = textoOuTraco(plataformas.nome(p, p ?? ''))
  return nome === nome.toLocaleLowerCase('pt-BR') ? nome.charAt(0).toLocaleUpperCase('pt-BR') + nome.slice(1) : nome
}

// M-445: a linha de grupo, com o mesmo nome da coluna Plataforma.
// M-782 (dono, 11/12/2026, Prévia 144): sem a contagem ("ML", não "ML · 7 CONTAS") — o número de
// contas continua no contador da barra.
function tituloGrupo(g: { platform: string }): string {
  return platformLabel(g.platform).toLocaleUpperCase('pt-BR')
}

// M-783: o símbolo vem do cadastro de Plataforma (components/PlataformaSimbolo.vue: a imagem enviada na
// coluna Símbolo ou, sem ela, o desenho). Trocar no cadastro aparece aqui na hora, sem publicar código.
// M-782: o símbolo na frente do nome do grupo é o desenho do Atendimento (AtendimentoIconePlataforma),
// que chama o Mercado Livre de "ml". Plataforma sem desenho (Shein, Presencial, código novo) sai
// como a bolinha cinza com a inicial, que o componente já faz.
function iconeGrupo(platform: string): string {
  const cod = normPlatform((platform || '').trim())
  return cod === 'mercadolivre' ? 'ml' : cod
}

const { api } = useApi()
// O acesso de leitura continua obedecendo a lojas_info e ao escopo da conta.
// Alterações no cadastro de lojas são exclusivas de administradores, mesmo
// quando um usuário tem permissões antigas de edição/exclusão do recurso.
const canEdit = useIsAdmin()
const canDelete = canEdit

const items = ref<StoreInfo[]>([])
const integrations = ref<IntegrationRef[]>([])
// M-980: as opções da coluna Centro de custo (a lista da M-979).
const centros = ref<CentroDaConta[]>(CENTROS_RESERVA)
// Cadastros de NF (admin-only). Não-admin recebe 403 → lista vazia (dropdowns
// ficam sem opção, o que é ok: quem gerencia NF é admin).
const faturadores = ref<NfRef[]>([])
const etiquetas = ref<NfRef[]>([])
const impressoes = ref<NfRef[]>([])
// As tags de Cadastros › Tag de envio (A–Z), para o menu do Flex; null = lista não lida.
const tagsEnvio = ref<string[] | null>(null)
// M-922: as equipes de Cadastros › Venda › Equipe, em A–Z (GET /api/equipes, todo logado); a reserva
// vale até a lista chegar e se a leitura falhar.
const equipes = ref<Equipe[]>([...EQUIPES_RESERVA])
const loading = ref(false)
const error = ref<string | null>(null)
const search = ref('')
const mobileTableView = ref(false)
async function openStoreTable(row: StoreInfo) {
  if (!canEdit.value) return
  mobileTableView.value = true
  await nextTick()
  document.getElementById(`store-row-${row.id}`)?.scrollIntoView({ block: 'center', inline: 'start' })
}
// false = Lojas ativas (default); true = aba "Arquivadas" (contas suspensas
// tiradas de circulação, com botão "Ativar" pra reverter).
const archivedView = ref(false)

// M-772: a coluna Etiqueta mostra o Nome de Cadastros › Plataformas da plataforma da etiqueta
// (pelo código, pelo Nome ou pelo apelido, sem diferenciar maiúsculas); o texto gravado quando não
// bate (a mesma regra de NF › Cadastros › Etiqueta). `plataformas` é o mesmo da M-757 (lá em cima).
function nomeDaEtiqueta(texto: string | null | undefined): string {
  const t = String(texto ?? '').trim()
  const lista = plataformas.lista()
  const achada = t
    ? lista.find((p) => p.codigo === codigoDaPlataforma(t))
      ?? lista.find((p) => p.nome.trim().toLocaleLowerCase('pt-BR') === t.toLocaleLowerCase('pt-BR'))
    : undefined
  return achada ? achada.nome : String(texto ?? '')
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const q = archivedView.value ? '?archived=true' : ''
    const [storeInfo, integs, fats, etqs, imps, listas, equipesLidas, centrosLidos] = await Promise.all([
      api<StoreInfo[]>(`/api/pricing/store-info${q}`),
      api<IntegrationRef[]>('/api/integrations').catch(() => [] as IntegrationRef[]),
      api<any[]>('/api/nf-cadastro/faturadores').catch(() => [] as any[]),
      api<any[]>('/api/nf-cadastro/etiquetas').catch(() => [] as any[]),
      api<any[]>('/api/nf-cadastro/impressoes').catch(() => [] as any[]),
      api<{ tags_envio: string[] }>('/api/produto-cadastros/listas').catch(() => null),
      api<unknown>('/api/equipes').catch(() => null),
      // M-980: os centros de custo da coluna Centro de custo (M-979); falhou = Celular, Eletro e Mala.
      api<unknown>('/api/pricing/store-info-centros').catch(() => null),
      plataformas.carregar().catch(() => undefined), // M-772: o cadastro de Plataformas (o Nome da coluna Etiqueta)
    ])
    items.value = storeInfo
    integrations.value = integs
    faturadores.value = fats.map((f) => ({ id: f.id, label: f.nome }))
    etiquetas.value = etqs.map((e) => ({ id: e.id, label: nomeDaEtiqueta(e.plataforma) }))
    impressoes.value = imps.map((i) => ({ id: i.id, label: i.tipo }))
    tagsEnvio.value = listas?.tags_envio ?? null
    equipes.value = equipesDaApi(equipesLidas) ?? equipes.value
    centros.value = centrosDaApi(centrosLidos) ?? CENTROS_RESERVA
    // M-444: a busca e os filtros (que ficam) valem para a lista que chegou.
    aplicarFiltros()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

function integrationFor(row: StoreInfo): IntegrationRef | null {
  if (!row.integration_id) return null
  return integrations.value.find((i) => i.id === row.integration_id) || null
}

function nfLabel(list: NfRef[], id: string | null): string {
  if (!id) return '—'
  return textoOuTraco(list.find((x) => x.id === id)?.label)
}

function availableIntegrationsFor(row: StoreInfo): IntegrationRef[] {
  const plat = STORE_INFO_TO_INTEGRATION_PLATFORM[normPlatform(row.platform)]
  if (!plat) return []
  return integrations.value.filter((i) => i.platform === plat)
}

async function attachIntegration(row: StoreInfo, integrationId: string) {
  if (!canEdit.value) return
  if (!integrationId || integrationId === row.integration_id) return
  try {
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${row.id}`, {
      method: 'PATCH',
      body: { integration_id: integrationId },
    })
    Object.assign(row, updated)
    flash(row.id, 'account_name')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  }
}

async function unlinkIntegration(row: StoreInfo) {
  if (!canEdit.value) return
  try {
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${row.id}`, {
      method: 'PATCH',
      body: { integration_id: null },
    })
    Object.assign(row, updated)
    flash(row.id, 'account_name')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  }
}

// Generic single-field PATCH used by the new Bling ID / UpseSeller / UF cells.
async function updateField(row: StoreInfo, field: keyof StoreInfo, value: unknown) {
  if (!canEdit.value) return
  try {
    const body: Record<string, unknown> = { [field]: value }
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${row.id}`, {
      method: 'PATCH',
      body,
    })
    Object.assign(row, updated)
    error.value = null // a recusa de antes já foi resolvida
    flash(row.id, String(field))
  } catch (e) {
    error.value = apiErrMsg(e)
  }
}

function boolFromSelect(v: string): boolean | null {
  if (v === 'sim') return true
  if (v === 'nao') return false
  return null
}

// M-676 (Harry 09/12/2026): a janela da Restrição — uma só no lugar das duas de antes (UF e
// Exceções), com três blocos: Centro de custo (restricao_centros), Estados (uf_restrictions) e
// Exceções (excecoes). Cada caixinha e cada regra grava na hora pelo PATCH de sempre (updateField).
// Tracks which row's window is open.
const openRestRowId = ref<string | null>(null)
function toggleRestPopover(id: string) {
  if (!canEdit.value) return
  openRestRowId.value = openRestRowId.value === id ? null : id
}
async function toggleUf(row: StoreInfo, uf: string, checked: boolean) {
  if (!canEdit.value) return
  const current = new Set(row.uf_restrictions || [])
  if (checked) current.add(uf)
  else current.delete(uf)
  const next = Array.from(current).sort()
  await updateField(row, 'uf_restrictions', next.length ? next : null)
}
// "Marcar todas · Limpar" do bloco Estados (Limpar = o "limpar tudo" de antes, sem fechar a janela).
async function marcarUfs(row: StoreInfo, sim: boolean) {
  if (!canEdit.value) return
  await updateField(row, 'uf_restrictions', sim ? [...UF_OPTIONS] : null)
}

// M-676: os centros de custo que a Restrição barra, na ordem alfabética dos rótulos (Celular,
// Eletro, Mala — a lista única de lib/categorias). Grava a lista em ordem; nenhum marcado = null.
const CENTROS_RESTRICAO = ORDEM_CATEGORIAS.map((slug) => ({ slug, label: ROTULO_CATEGORIA[slug] }))
function rotuloCentro(slug: string): string {
  return (ROTULO_CATEGORIA as Record<string, string>)[slug] || slug
}
async function toggleCentro(row: StoreInfo, slug: string, checked: boolean) {
  if (!canEdit.value) return
  const current = new Set(row.restricao_centros || [])
  if (checked) current.add(slug)
  else current.delete(slug)
  const next = ordenarCategorias(Array.from(current))
  await updateField(row, 'restricao_centros', next.length ? next : null)
}
// M-676: a célula da Restrição em texto simples — "RS · Celular, Eletro · 6 exceções". A parte
// vazia sai ("RS · 6 exceções", "RS · Celular"); nada marcado = "—".
function textoRestricao(row: StoreInfo): string {
  const n = row.excecoes?.length || 0
  return [
    (row.uf_restrictions || []).join(', '),
    ordenarCategorias(row.restricao_centros || []).map(rotuloCentro).join(', '),
    n ? `${n} ${n === 1 ? 'exceção' : 'exceções'}` : '',
  ].filter(Boolean).join(' · ') || '—'
}

// Tri-state boolean badge helpers (UpseSeller). Mirrors the
// "Sim / ✕ Não / —" visual that Tab.Preço and Integração use, plus an
// extra null state so the field stays "unset" until the user picks one.
function labelTriBool(v: boolean | null): string {
  if (v === true) return 'Sim'
  if (v === false) return '✕ Não'
  return '—'
}
function badgeClassTriBool(v: boolean | null): string {
  if (v === true) return 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
  if (v === false) return 'bg-red-500/15 text-red-400 border-red-500/40'
  return 'bg-muted/40 text-muted-foreground border-border'
}
async function cycleTriBool(row: StoreInfo, field: 'upseseller') {
  if (!canEdit.value) return
  const cur = row[field]
  const next: boolean | null = cur === null ? true : cur === true ? false : null
  await updateField(row, field, next)
}

// Computed for the Restrição window so the template can read the
// currently-open row reactively.
const openRestRow = computed(() =>
  openRestRowId.value ? items.value.find((r) => r.id === openRestRowId.value) || null : null
)

// Horário Etiqueta — mesmo padrão do popover de UF. O horário é escolhido no
// relógio do `input type=time` (BRT); nenhum horário na lista = contínuo
// (imprime quando a NF fecha).
const novoHorario = ref('')
const openHorRowId = ref<string | null>(null)
function toggleHorPopover(id: string) {
  if (!canEdit.value) return
  openHorRowId.value = openHorRowId.value === id ? null : id
}
const openHorRow = computed(() =>
  openHorRowId.value ? items.value.find((r) => r.id === openHorRowId.value) || null : null
)
function horariosDe(row: StoreInfo): string[] {
  return (row.etiqueta_horarios || '').split(',').map((s) => s.trim()).filter(Boolean)
}
async function setHorarios(row: StoreInfo, lista: string[]) {
  if (!canEdit.value) return
  const next = Array.from(new Set(lista)).sort()
  await updateField(row, 'etiqueta_horarios', next.length ? next.join(', ') : null)
}
async function addHorario(row: StoreInfo) {
  if (!canEdit.value) return
  if (!novoHorario.value) return
  await setHorarios(row, [...horariosDe(row), novoHorario.value])
  novoHorario.value = ''
}
async function removeHorario(row: StoreInfo, hhmm: string) {
  if (!canEdit.value) return
  await setHorarios(row, horariosDe(row).filter((h) => h !== hhmm))
}

// Sábado (só Mercado Livre): correios segue contínuo; agência emite uma vez
// no horário abaixo e só nos estoques/tags marcados.
const TAG_OPTIONS: { slug: string; label: string }[] = [
  { slug: 'ci', label: 'CI' },
  { slug: 'pi', label: 'PI' },
  { slug: 'ra', label: 'RA' },
  { slug: 'sa', label: 'SA' },
  { slug: 'sp', label: 'SP' },
  { slug: 'us', label: 'Usados' },
  { slug: 'cd', label: 'Centro de Distribuição' },
  { slug: 'fake', label: 'Fake' },
  { slug: 'mala', label: 'Mala' },
  { slug: 'eletro', label: 'Eletro' },
  { slug: 'insumos', label: 'Insumos' },
]
function tagsSabadoDe(row: StoreInfo): string[] {
  return (row.etiqueta_sabado_tags || '').split(',').map((s) => s.trim()).filter(Boolean)
}
function textoHorario(row: StoreInfo): string {
  return textoOuTraco(row.etiqueta_horarios || 'contínuo')
}
// O sábado na célula de quem só vê ('' = sem sábado).
function textoSabado(row: StoreInfo): string {
  if (!row.etiqueta_sabado_horario && !row.etiqueta_sabado_tags) return ''
  return `Sábado: ${row.etiqueta_sabado_horario || 'Sem horário'}${row.etiqueta_sabado_tags ? ` · ${row.etiqueta_sabado_tags}` : ''}`
}
async function toggleTagSabado(row: StoreInfo, slug: string) {
  if (!canEdit.value) return
  const atuais = tagsSabadoDe(row)
  const next = atuais.includes(slug)
    ? atuais.filter((t) => t !== slug)
    : TAG_OPTIONS.map((o) => o.slug).filter((s) => s === slug || atuais.includes(s))
  await updateField(row, 'etiqueta_sabado_tags', next.length ? next.join(', ') : null)
}
async function setHoraSabado(row: StoreInfo, hhmm: string) {
  if (!canEdit.value) return
  await updateField(row, 'etiqueta_sabado_horario', hhmm || null)
}

// Exceções — o 3º bloco da janela da Restrição (M-676; antes era uma janela própria).
// Each add/remove PATCHes `excecoes` via updateField. O seletor começa no 1º tipo da lista
// (Palavra no nome, SKU do item, Valor do pedido abaixo de).
const excDraft = reactive({
  tipo: 'palavra' as StoreExcecao['tipo'],
  valor: '',
  termos: '',
})
function excecaoLabel(r: StoreExcecao): string {
  if (r.tipo === 'valor') {
    const v = Number(r.valor ?? 0)
    return `valor abaixo de R$ ${v.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}`
  }
  const termos = (r.termos || []).join(', ')
  return r.tipo === 'sku' ? `SKU ${termos}` : `nome contém ${termos}`
}
async function addExcecao(row: StoreInfo) {
  if (!canEdit.value) return
  let regra: StoreExcecao
  if (excDraft.tipo === 'valor') {
    const v = Number(String(excDraft.valor).replace(/\./g, '').replace(',', '.'))
    if (!Number.isFinite(v) || v <= 0) return
    regra = { tipo: 'valor', valor: v }
  } else {
    const termos = excDraft.termos.split(',').map((t) => t.trim()).filter(Boolean)
    if (!termos.length) return
    regra = { tipo: excDraft.tipo, termos }
  }
  await updateField(row, 'excecoes', [...(row.excecoes || []), regra])
  excDraft.valor = ''
  excDraft.termos = ''
}
async function removeExcecao(row: StoreInfo, idx: number) {
  if (!canEdit.value) return
  const next = (row.excecoes || []).filter((_, i) => i !== idx)
  await updateField(row, 'excecoes', next.length ? next : null)
}

// =========================================================== Layout ▾ (M-444)

// M-444 (04/12/2026): saiu o menu de plataforma da barra (a busca segue achando a plataforma) e entrou o
// Layout ▾, como o do Consórcio: as caixinhas das colunas, na ordem e com o nome do cabeçalho (a
// última, a dos botões, não entra), e o "Filtrar" de cada uma. Vale na tabela, nas Arquivadas e no
// cartão do celular.
// Na ordem de fábrica (a do "Ordem original"). `th`: a largura e o lado do título; `dica`: a dele.
type ColunaLayout = { chave: string; rotulo: string; th: string; dica?: string }
const COLUNAS: ColunaLayout[] = [
  { chave: 'platform', rotulo: 'Plataforma', th: 'min-w-[110px] text-left' },
  { chave: 'account_name', rotulo: 'Conta', th: 'min-w-[120px] text-center' },
  { chave: 'nf_faturador_id', rotulo: 'Faturador', th: 'min-w-[120px] text-center' },
  { chave: 'nf_faturador_produto_id', rotulo: 'Faturador produto', th: 'min-w-[120px] text-center',
    dica: 'Faturador que emite a NF PRODUTO desta conta (a regra de emissão é programada depois)' },
  { chave: 'nf_etiqueta_id', rotulo: 'Etiqueta', th: 'min-w-[110px] text-center' },
  { chave: 'etiqueta_horarios', rotulo: 'Horário Etiqueta', th: 'min-w-[120px] text-center',
    dica: 'Horários (BRT) em que as etiquetas desta conta são impressas. Vazio = contínuo.' },
  { chave: 'nf_impressao_id', rotulo: 'Impressão', th: 'min-w-[110px] text-center' },
  { chave: 'cpf_name', rotulo: 'Responsável', th: 'min-w-[140px] text-center' },
  { chave: 'commercial_team', rotulo: 'Equipe', th: 'min-w-[130px] text-center',
    dica: 'É a equipe que vê a conta: trocar aqui muda quem a vê em Pedidos, Produtos, Vendas, Logística, Faturamento e no Atendimento (conversas, e-mails e Garantia). O Zap não muda: quem tem o Zap marcado no grupo vê todos os números.' },
  { chave: 'server', rotulo: 'Servidor', th: 'min-w-[80px] text-center' },
  { chave: 'cnpj', rotulo: 'CNPJ', th: 'min-w-[140px] text-center' },
  { chave: 'banco', rotulo: 'Banco', th: 'min-w-[110px] text-center' },
  { chave: 'email', rotulo: 'E-mail', th: 'min-w-[180px] text-center' },
  { chave: 'phone', rotulo: 'Fone', th: 'min-w-[120px] text-center' },
  { chave: 'password', rotulo: 'Senha', th: 'min-w-[120px] text-center' },
  { chave: 'shipping_address', rotulo: 'End. Envio', th: 'w-32 text-left' },
  { chave: 'return_address', rotulo: 'End. Devolução', th: 'w-32 text-left whitespace-nowrap' },
  { chave: 'flex_tag', rotulo: 'Flex', th: 'min-w-[70px] text-center' },
  { chave: 'observation', rotulo: 'Obs', th: 'min-w-[160px] text-left' },
  { chave: 'departments', rotulo: 'Centro de custo', th: 'min-w-[110px] text-center' },
  { chave: 'has_pricing', rotulo: 'Vendas', th: 'w-20 text-center' },
  { chave: 'has_integration', rotulo: 'Integração', th: 'w-20 text-center' },
  { chave: 'bling_store_id', rotulo: 'Bling ID', th: 'min-w-[110px] text-center' },
  { chave: 'upseseller', rotulo: 'Upseller', th: 'w-20 text-center' },
  // M-676: a coluna Exceções saiu; as regras ficam na janela da Restrição.
  { chave: 'uf_restrictions', rotulo: 'Restrição', th: 'min-w-[140px] text-center' },
]

// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS, pelo código: coluna nova nasce à
// vista). Valor estragado ou código desconhecido: ignorado.
const CHAVE_COLUNAS_OCULTAS = 'storeInfo.colunasOcultas'
function lerColunasOcultas(texto: unknown): string[] {
  if (typeof texto !== 'string') return []
  const lidas = texto.split(',').map((s) => s.trim()).filter((s) => COLUNAS.some((c) => c.chave === s))
  return [...new Set(lidas)]
}
const colunasOcultas = ref<string[]>([])
// 09/12/2026 (Marco): as colunas que os grupos da pessoa fecham (Cadastros › Usuários grupos) não
// aparecem em lugar nenhum (tabela, Arquivadas, cartão do celular e menu Layout), e o servidor nem
// manda o dado das de acesso e cadastro. Com o Layout tirado pelo grupo, valem as liberadas na
// ordem de fábrica (o que a pessoa escondeu antes neste navegador não conta). Administrador: tudo.
// A regra é a de lib/acessoGrupos (colunasDaPessoa), lida do /me (`colunas.contas`).
const regraDoGrupo = computed(() => {
  const u = useAuthStore().user
  const r = u && u.role !== 'admin' ? u.colunas?.contas : undefined
  return { ocultas: new Set<string>(r?.ocultas ?? []), semLayout: r?.sem_layout === true }
})
const doGrupo = {
  ve: (chave: string) => !regraDoGrupo.value.ocultas.has(chave),
  semLayout: computed(() => regraDoGrupo.value.semLayout),
}
function vis(chave: string): boolean {
  if (!doGrupo.ve(chave)) return false
  return doGrupo.semLayout.value || !colunasOcultas.value.includes(chave)
}
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}

// M-472: a ordem das colunas (marcadas ou não), arrastando a linha no Layout ▾; fica neste
// navegador, numa chave junto da das escondidas. Marcar e desmarcar não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: 'storeInfo.colunasOrdem' })
// As linhas do menu Layout: só as colunas liberadas para a pessoa.
const colunasDoLayout = computed(() => colunasOrdenadas.value.filter((c) => doGrupo.ve(c.chave)))
const colunasVisiveis = computed(() => (doGrupo.semLayout.value ? COLUNAS : colunasOrdenadas.value).filter((c) => vis(c.chave)))
// + 1: a coluna da caixinha de seleção (a 1ª, sem título; M-568 — antes era a dos botões, a
// última), sempre à vista. É o colSpan das linhas de grupo, de "carregando…" e de nenhuma conta.
const totalColunas = computed(() => colunasVisiveis.value.length + 1)
// Linha da conta nova (+ Incluir): a caixinha (vazia), Plataforma, Conta e os botões ficam sempre;
// a célula larga ocupa o resto.
const larguraNovaConta = computed(() => Math.max(1, totalColunas.value - 4))

// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// O que a célula mostra, para o "Filtrar". Senha: só a máscara (nunca lê a senha). Tab. Preço,
// Integração e Upseller: "Sim" ou "Não" (sem o ✕).
function textoCelula(row: StoreInfo, chave: string): string {
  switch (chave) {
    case 'platform': return platformLabel(row.platform)
    case 'nf_faturador_id':
      if (fatMulti(row) && fatTiposDefinidos(row).length) {
        return fatTiposDefinidos(row)
          .map((d) => `${nomeDoCentro(d)}: ${nfLabel(faturadores.value, row.nf_faturador_por_tipo?.[d] || null)}`)
          .join(', ')
      }
      return nfLabel(faturadores.value, row.nf_faturador_id)
    case 'nf_faturador_produto_id': return nfLabel(faturadores.value, row.nf_faturador_produto_id)
    case 'nf_etiqueta_id': return nfLabel(etiquetas.value, row.nf_etiqueta_id)
    case 'etiqueta_horarios':
      return [textoHorario(row), canEdit.value ? '' : textoSabado(row)].filter(Boolean).join(', ')
    case 'nf_impressao_id':
      return [nfLabel(impressoes.value, row.nf_impressao_id), ...impExtrasLabels(row).map((l) => `+ ${l}`)].join(' ')
    case 'commercial_team': return rotuloEquipeLoja(row.commercial_team)
    case 'banco': return textoOuTraco(row.banco_nome)
    case 'password': return row.has_password ? '••••••••' : '—'
    case 'flex_tag': return flexLabel(row)
    case 'departments': return textoCentros(row)
    case 'has_pricing': return row.has_pricing ? 'Sim' : 'Não'
    case 'has_integration': return row.has_integration ? 'Sim' : 'Não'
    case 'upseseller': return labelTriBool(row.upseseller).replace('✕ ', '')
    case 'uf_restrictions': return textoRestricao(row)
    default: {
      const v = (row as any)[chave]
      return v == null ? '' : String(v)
    }
  }
}
// Vazio, "-" e "—" são o "(em branco)", que fica no fim da lista.
const VAZIOS = new Set(['', '-', '—'])
function valorFiltro(row: StoreInfo, chave: string): string {
  const t = textoCelula(row, chave).trim()
  return VAZIOS.has(t) ? EM_BRANCO : t
}

// O "Filtrar" de cada coluna guarda as DESMARCADAS (tudo marcado = sem filtro; valor novo entra
// marcado). Não fica guardado: recarregar a página limpa.
const filtros = reactive<Record<string, string[]>>(Object.fromEntries(COLUNAS.map((c) => [c.chave, [] as string[]])))
// Os valores vêm de todas as contas da lista aberta (Ativas ou Arquivadas), A–Z, "(em branco)" no fim.
const opcoes = computed<Record<string, OpcaoFiltro[]>>(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(items.value.map((r) => valorFiltro(r, c.chave)))]),
))
function filtroLigado(chave: string): boolean {
  return caixasLigado(filtros[chave], opcoes.value[chave] ?? [])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quadros do "Filtrar" abertos no Layout ▾: chave -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(chave: string) {
  if (chave in quadros) delete quadros[chave]
  else quadros[chave] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(chave: string): boolean {
  return (opcoes.value[chave] ?? []).filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(chave: string, valor: string, sim: boolean) {
  const resto = (filtros[chave] ?? []).filter((v) => v !== valor)
  filtros[chave] = sim ? resto : [...resto, valor]
}
function marcarValores(chave: string, sim: boolean) {
  filtros[chave] = sim ? [] : (opcoes.value[chave] ?? []).map((o) => o.valor)
}

// A busca de sempre (conta, CPF, e-mail, CNPJ e a plataforma).
function passaNaBusca(s: StoreInfo, q: string): boolean {
  if (!q) return true
  return (
    (s.account_name || '').toLowerCase().includes(q) ||
    (s.cpf_name || '').toLowerCase().includes(q) ||
    (s.email || '').toLowerCase().includes(q) ||
    (s.cnpj || '').toLowerCase().includes(q) ||
    s.platform.toLowerCase().includes(q)
  )
}

// Busca e filtros valem juntos. Quem aparece é decidido quando a busca ou um filtro muda (e ao
// Atualizar), não a cada edição: mudar uma célula não faz a conta sumir da tela.
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  const q = search.value.trim().toLowerCase()
  const ligados = COLUNAS.filter((c) => filtroLigado(c.chave))
  idsVisiveis.value = new Set(items.value
    .filter((s) => passaNaBusca(s, q) && ligados.every((c) => passaCaixas(valorFiltro(s, c.chave), filtros[c.chave], opcoes.value[c.chave] ?? [])))
    .map((s) => s.id))
}
function buscaEFiltros(): string {
  return JSON.stringify([search.value, filtros])
}
watch(buscaEFiltros, aplicarFiltros)

const sorted = computed(() => items.value.filter((s) => idsVisiveis.value.has(s.id)))

// Grouped by platform (alphabetical platform order, alphabetical account_name
// within each group). Mirrors the SSH "Lojas" view with platform headers.
const groups = computed(() => {
  const map = new Map<string, StoreInfo[]>()
  for (const r of sorted.value) {
    const key = normPlatform(r.platform)
    if (!map.has(key)) map.set(key, [])
    map.get(key)!.push(r)
  }
  for (const arr of map.values()) {
    arr.sort((a, b) =>
      (a.account_name || '').localeCompare(b.account_name || '', 'pt-BR', { sensitivity: 'base' })
    )
  }
  return Array.from(map.keys())
    .sort()
    .map((platform) => ({
      platform,
      count: map.get(platform)!.length,
      rows: map.get(platform)!,
    }))
})

// =========================================================== inline edit

const editing = ref<{ id: string; field: string } | null>(null)
const editValue = ref<string>('')
const editOriginal = ref<string>('')
const editInputRef = ref<HTMLInputElement | HTMLSelectElement | null>(null)
function setEditInputRef(el: any) {
  if (el) editInputRef.value = el
}
const flashed = ref<Set<string>>(new Set())

function isEditing(id: string, field: string) {
  return canEdit.value && editing.value?.id === id && editing.value?.field === field
}

function isFlashed(id: string, field: string) {
  return flashed.value.has(`${id}::${field}`)
}

function flash(id: string, field: string) {
  const k = `${id}::${field}`
  flashed.value.add(k)
  setTimeout(() => flashed.value.delete(k), 1200)
}

async function startEdit(row: StoreInfo, field: string) {
  if (!canEdit.value) return
  editing.value = { id: row.id, field }
  let initial: string
  if (field === 'password') {
    // Revela a senha real ANTES de editar. Sem isso, o campo abria vazio
    // (a máscara não é a senha) e parecia que a senha tinha sumido ao
    // clicar nos pontos — e um blur poderia salvar em branco.
    if (row.has_password && !revealedPasswords.value.has(row.id)) {
      try {
        const r = await api<{ password: string }>(`/api/pricing/store-info/${row.id}/password`)
        revealedPasswords.value.set(row.id, r.password)
        revealed.value.add(row.id)
      } catch { /* mantém vazio se falhar */ }
    }
    initial = revealedPasswords.value.get(row.id) ?? ''
  } else {
    const raw = (row as any)[field]
    initial = raw == null ? '' : String(raw)
  }
  editValue.value = initial
  editOriginal.value = initial
  await nextTick()
  const el = editInputRef.value
  if (el) {
    el.focus()
    if ('select' in el) (el as HTMLInputElement).select?.()
  }
}

// Equipe da loja (03/11/2026): a mesma equipe de vendas que decide quem vê a
// loja (a API grava as duas juntas). M-922 (15/12/2026): a lista é a de
// Cadastros › Venda › Equipe, e a tela mostra o Nome de lá (hoje "Equipe 1",
// "Equipe 2" e "Equipe 3"); grava só o número.
function rotuloEquipeLoja(n: number | null | undefined): string {
  return nomePeloNumero(equipes.value, n)
}

function cancelEdit() {
  editing.value = null
  editValue.value = ''
  editOriginal.value = ''
}

async function commitEdit() {
  if (!canEdit.value) return cancelEdit()
  if (!editing.value) return
  const { id, field } = editing.value
  const row = items.value.find((x) => x.id === id)
  if (!row) return cancelEdit()

  if (editValue.value === editOriginal.value) {
    return cancelEdit()
  }

  const raw = String(editValue.value ?? '').trim()
  const payload: Record<string, unknown> = {}

  if (field === 'platform') {
    if (!raw) return cancelEdit()
    payload.platform = raw
  } else if (field === 'sort_order') {
    const n = parseInt(raw)
    if (Number.isNaN(n)) return cancelEdit()
    payload.sort_order = n
  } else if (field === 'commercial_team') {
    if (raw !== '' && !equipes.value.some((e) => e.numero === Number(raw))) return cancelEdit()
    const nova = raw ? Number(raw) : null
    // Trocar a equipe troca quem vê a loja (cerca por equipe): confirma antes.
    // O Atendimento (conversas, e-mails, Garantia) é por PESSOA desde a 0440
    // e não acompanha — o aviso diz isso.
    const loja = row.account_name || row.platform
    const antes = row.commercial_team == null ? 'Sem equipe' : rotuloEquipeLoja(row.commercial_team)
    const depois = rotuloEquipeLoja(nova)
    const aviso = nova == null
      ? `Tirar a equipe da conta "${loja}" (${antes})? Os vendedores de equipe deixam de ver esta conta em Pedidos, Produtos, Vendas, Logística e Faturamento.\n\nO Atendimento (conversas, e-mails e Garantia) muda junto. O Zap não muda: quem tem o Zap marcado no grupo vê todos os números.`
      : `Mudar a conta "${loja}" de ${antes} para ${depois}? Ela passa a aparecer para a ${depois} e sai da que via antes em Pedidos, Produtos, Vendas, Logística e Faturamento.\n\nO Atendimento (conversas, e-mails e Garantia) muda junto. O Zap não muda: quem tem o Zap marcado no grupo vê todos os números.`
    // Fecha a edição antes do confirm: o blur do select chamaria de novo.
    cancelEdit()
    if (!confirm(aviso)) return
    payload.commercial_team = nova
  } else if (field === 'password') {
    payload.password = raw || null
  } else {
    // M-445: o "—" é só da tela: nunca é gravado.
    payload[field] = raw === '—' ? null : raw || null
  }

  try {
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${id}`, {
      method: 'PATCH',
      body: payload,
    })
    Object.assign(row, updated)
    error.value = null // só depois de gravar: a faixa sumindo no meio do clique tiraria a célula do lugar
    flash(id, field)
  } catch (e) {
    error.value = apiErrMsg(e, { equipe_inexistente: 'Essa equipe não existe mais em Cadastros › Venda › Equipe. Clique em Atualizar.' })
  } finally {
    cancelEdit()
  }
}

// =========================================================== add row

const showAdd = ref(false)
const newRow = reactive({ platform: 'mercadolivre', account_name: '' })
const adding = ref(false)

function openAdd() {
  if (!canEdit.value) return
  newRow.platform = 'mercadolivre'
  newRow.account_name = ''
  showAdd.value = true
  nextTick(() => {
    const el = document.getElementById('new-store-account') as HTMLInputElement | null
    el?.focus()
  })
}

async function submitNew() {
  if (!canEdit.value) return
  if (!newRow.platform) return
  adding.value = true
  try {
    const body: Record<string, unknown> = { platform: newRow.platform }
    if (newRow.account_name) body.account_name = newRow.account_name
    const created = await api<StoreInfo>('/api/pricing/store-info', {
      method: 'POST',
      body,
    })
    items.value.push(created)
    // M-444: a conta nova aparece mesmo com busca ou filtro ligado.
    idsVisiveis.value.add(created.id)
    showAdd.value = false
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    adding.value = false
  }
}

// =========================================================== as marcadas (M-568)

// M-568 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550 —
// composables/useSelecaoLote.ts e components/SelecaoLote*.vue): saiu a última coluna (Arquivar ou
// Desarquivar e a lixeira de cada conta) e, nos cartões, "Arquivar", "Ativar conta" e "Excluir".
// No lugar: a caixinha na frente de cada conta (as linhas de grupo não têm nem contam) e, à direita
// da barra, Selecionar todos | Arquivar (nas Arquivadas, Desarquivar) | lixeira | "60 contas · 0
// selecionadas" ×. Só conta à vista: a busca, o filtro do Layout, a troca entre a lista e as
// Arquivadas e o Atualizar limpam a seleção; trocar Cartões/Tabela não. Cada ação pergunta numa
// janela com "Plataforma · Conta" de cada marcada (Arquivar com o aviso de hoje) e manda as marcadas
// à rota de lote, que faz em CADA conta o mesmo /archive, /unarchive ou DELETE de hoje (só
// administrador). As que passaram saem da lista (como hoje, sem reler) e da seleção; as recusadas
// ficam marcadas, com o motivo no aviso do fim.
const SO_ADMIN = 'Só administrador'
const visiveisEmOrdem = computed(() => groups.value.flatMap((g) => g.rows))
function nomeDaConta(row: StoreInfo): string {
  return `${platformLabel(row.platform)} · ${row.account_name || 'Sem nome de conta'}`
}
const rotaDasContas = (acao: string) => rotaDeLote<StoreInfo>({ api, url: `/api/pricing/store-info/${acao}`, idDe: (r) => r.id })
// Arquivar uma conta suspensa: some de Lojas, Tabela de Preço e Produtos, e o sync para de mirá-la.
// A integração vinculada é arquivada junto. Reversível pelo Desarquivar na aba Arquivadas.
const acaoArquivar: AcaoLote<StoreInfo> = {
  chave: 'arquivar',
  rotulo: 'Arquivar',
  pode: canEdit,
  dica: SO_ADMIN,
  frase: (l) => (l.length === 1
    ? 'Arquivar a conta marcada? Ela sai de Contas, Vendas e Produtos, e o sync para de empurrar estoque/preço. Reversível em "Arquivadas".'
    : `Arquivar as ${numeroLote(l.length)} contas marcadas? Elas saem de Contas, Vendas e Produtos, e o sync para de empurrar estoque/preço. Reversível em "Arquivadas".`),
  lote: rotaDasContas('arquivar-varios').lote,
}
const acaoDesarquivar: AcaoLote<StoreInfo> = {
  chave: 'desarquivar',
  rotulo: 'Desarquivar',
  pode: canEdit,
  dica: SO_ADMIN,
  lote: rotaDasContas('desarquivar-varios').lote,
}
// As que passaram saem da lista aberta (a releitura não é feita, como no botão de cada conta de antes).
function tirarDaLista(r: ResultadoLote) {
  const sairam = new Set(r.feitos)
  if (sairam.size) items.value = items.value.filter((x) => !sairam.has(x.id))
}
const selecao = useSelecaoLote<StoreInfo>({
  itens: visiveisEmOrdem,
  idDe: (r) => r.id,
  nomeDe: nomeDaConta,
  singular: 'conta',
  plural: 'contas',
  genero: 'a',
  // A busca e os filtros do Layout (o mesmo texto que decide quem aparece) e a troca lista/Arquivadas.
  limparAo: [buscaEFiltros, archivedView],
  excluir: { pode: canDelete, dica: SO_ADMIN, lote: rotaDasContas('excluir-varios').lote },
  extras: () => (archivedView.value ? [acaoDesarquivar] : [acaoArquivar]),
  aoTerminar: tirarDaLista,
})

// O Atualizar limpa a seleção e relê.
async function atualizar() {
  selecao.limpar()
  await load()
}

function toggleArchivedView() {
  archivedView.value = !archivedView.value
  load()
}

// =========================================================== bind dept

// "Catálogo" saiu dos tipos de loja em 06/10/2026: o catálogo do ML agora é
// ligado por conta em Tabela de Preços › Contas (e a API recusa o tipo).
// M-980 (16/12/2026): as opções são os centros de custo da M-979 (saiu a lista fixa Celular,
// Eletro, Mala): o centro novo marcado em Vendas aparece sozinho. Marcar cria a coluna da conta
// na Vendas e desmarcar apaga a coluna e os preços dela, como antes (o slug é o mesmo).
// Loja antiga que ainda tenha "Catálogo" marcado continua vendo a caixa,
// só para poder desmarcar.
function tipoOpcoes(row: StoreInfo): { slug: string; label: string }[] {
  const opcoes = centros.value.map((c) => ({ slug: c.slug, label: c.nome }))
  return row.departments.includes('catalogo')
    ? [...opcoes, { slug: 'catalogo', label: 'Catálogo (antigo)' }]
    : opcoes
}

// O nome de um slug na coluna: o do centro de custo; os antigos (Catálogo, Shein) com o nome de
// sempre; o que não se conhece, o próprio slug.
function nomeDoCentro(slug: string): string {
  return centros.value.find((c) => c.slug === slug)?.nome
    || ROTULO_ANTIGO[slug]
    || (ROTULO_CATEGORIA as Record<string, string>)[slug]
    || slug
}

// Os centros da conta na ordem da lista (Celular, Eletro, Mala, os novos); o que não está na lista
// (Catálogo, Shein) vem no fim, na ordem de sempre.
function centrosDaConta(row: StoreInfo): CentroDaConta[] {
  const tem = new Set(row.departments)
  const daLista = centros.value.filter((c) => tem.has(c.slug)).map((c) => ({ slug: c.slug, nome: c.nome }))
  const naLista = new Set(daLista.map((c) => c.slug))
  const posicao = (d: string) => (DEPT_ORDER.includes(d) ? DEPT_ORDER.indexOf(d) : DEPT_ORDER.length)
  const resto = [...tem].filter((d) => !naLista.has(d)).sort((a, b) => posicao(a) - posicao(b) || a.localeCompare(b))
  return [...daLista, ...resto.map((d) => ({ slug: d, nome: nomeDoCentro(d) }))]
}

// A célula e o Filtrar: "Celular, Eletro" (sem etiquetas); vazio = "".
function textoCentros(row: StoreInfo): string {
  return centrosDaConta(row).map((c) => c.nome).join(', ')
}

const tipoPopoverFor = ref<string | null>(null)
const tipoBusy = ref<Set<string>>(new Set())

function openTipoPopover(rowId: string) {
  if (!canEdit.value) return
  fatPopoverFor.value = null
  impPopoverFor.value = null
  tipoPopoverFor.value = rowId === tipoPopoverFor.value ? null : rowId
}

// Close the Tipo/Faturador popovers on any click outside the popover/cell.
const onDocClick = () => { tipoPopoverFor.value = null; fatPopoverFor.value = null; impPopoverFor.value = null }
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

// ==================================== faturador por tipo (migration 0228)
// Eduardo (26/08): "tem contas que tem dois tipos de produtos vendendo nela
// … celular e um faturador, eletro que vende na mesma conta e outra". Conta
// com 2+ tipos (coluna Centro de custo, antes Tipo) → a célula Faturador abre um popover com um
// select POR TIPO (grava o JSONB nf_faturador_por_tipo) + o select "Padrão"
// (o nf_faturador_id de sempre, fallback pros tipos sem regra). Conta de
// tipo único segue no select inline de hoje. "Faturador produto" NÃO muda.
// M-23 (23/11/2026): a ordem é a de lib/categorias.ts (Celular, Eletro, Mala);
// Catálogo e Shein, que não são categoria, depois.
const DEPT_ORDER = [...ORDEM_CATEGORIAS, 'catalogo', 'shein']

function fatTipos(row: StoreInfo): string[] {
  return DEPT_ORDER.filter((d) => row.departments.includes(d))
}

function fatMulti(row: StoreInfo): boolean {
  return fatTipos(row).length >= 2
}

const fatPopoverFor = ref<string | null>(null)
const fatBusy = ref<Set<string>>(new Set())

function openFatPopover(rowId: string) {
  if (!canEdit.value) return
  tipoPopoverFor.value = null
  impPopoverFor.value = null
  fatPopoverFor.value = rowId === fatPopoverFor.value ? null : rowId
}

async function patchFaturador(row: StoreInfo, key: string, body: Record<string, unknown>) {
  if (!canEdit.value) return
  if (fatBusy.value.has(key)) return
  fatBusy.value.add(key)
  try {
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${row.id}`, {
      method: 'PATCH',
      body,
    })
    Object.assign(row, updated)
    flash(row.id, 'nf_faturador_id')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    fatBusy.value.delete(key)
  }
}

function setFatPorTipo(row: StoreInfo, dept: string, faturadorId: string) {
  if (!canEdit.value) return
  const novo: Record<string, string> = { ...(row.nf_faturador_por_tipo || {}) }
  if (faturadorId) novo[dept] = faturadorId
  else delete novo[dept]
  void patchFaturador(row, `${row.id}:${dept}`, {
    nf_faturador_por_tipo: Object.keys(novo).length ? novo : null,
  })
}

function setFatPadrao(row: StoreInfo, faturadorId: string) {
  if (!canEdit.value) return
  void patchFaturador(row, `${row.id}:padrao`, { nf_faturador_id: faturadorId || null })
}

// Tipos com regra própria definida (pro display empilhado na célula).
function fatTiposDefinidos(row: StoreInfo): string[] {
  return fatTipos(row).filter((d) => row.nf_faturador_por_tipo?.[d])
}

// ==================================== impressão: principal + adicionais (migration 0544)
// Dono (02/12/2026): "tem lugar que faz agência, correios e flex" — a conta aceita mais de um
// tipo. O PRINCIPAL (nf_impressao_id) é o que o robô da NF usa e segue como sempre; os
// ADICIONAIS (nf_impressao_extra_ids) só registram os outros modos pelos quais a conta também
// despacha. O Flex é lido de cada pedido: entra como adicional, nunca como principal.
const impPopoverFor = ref<string | null>(null)
const impBusy = ref<Set<string>>(new Set())

function openImpPopover(rowId: string) {
  if (!canEdit.value) return
  tipoPopoverFor.value = null
  fatPopoverFor.value = null
  impPopoverFor.value = rowId === impPopoverFor.value ? null : rowId
}

function impExtras(row: StoreInfo): string[] {
  return (row.nf_impressao_extra_ids || []).filter((id) => id !== row.nf_impressao_id)
}

// Os adicionais pelo nome, na ordem do cadastro da Impressão.
function impExtrasLabels(row: StoreInfo): string[] {
  const marcados = new Set(impExtras(row))
  return impressoes.value.filter((o) => marcados.has(o.id)).map((o) => o.label)
}

// O que pode ser principal: tudo menos o Flex (a não ser que a conta já esteja nele).
function impPrincipais(row: StoreInfo): NfRef[] {
  return impressoes.value.filter(
    (o) => o.label.trim().toLowerCase() !== 'flex' || o.id === row.nf_impressao_id,
  )
}

function impAdicionais(row: StoreInfo): NfRef[] {
  return impressoes.value.filter((o) => o.id !== row.nf_impressao_id)
}

async function patchImpressao(row: StoreInfo, body: Record<string, unknown>) {
  if (!canEdit.value) return
  if (impBusy.value.has(row.id)) return
  impBusy.value.add(row.id)
  try {
    const updated = await api<StoreInfo>(`/api/pricing/store-info/${row.id}`, {
      method: 'PATCH',
      body,
    })
    Object.assign(row, updated)
    flash(row.id, 'nf_impressao_id')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    impBusy.value.delete(row.id)
  }
}

function setImpPrincipal(row: StoreInfo, impressaoId: string) {
  if ((impressaoId || null) === (row.nf_impressao_id || null)) return
  void patchImpressao(row, { nf_impressao_id: impressaoId || null })
}

function toggleImpExtra(row: StoreInfo, impressaoId: string, marcado: boolean) {
  const novo = new Set(impExtras(row))
  if (marcado) novo.add(impressaoId)
  else novo.delete(impressaoId)
  void patchImpressao(row, { nf_impressao_extra_ids: [...novo] })
}

// ==================================== Flex: a tag de envio da conta (M-357, migration 0557)
// Só cadastro (nenhum robô lê). O menu sai da tabela (a rolagem dela o cortaria): fica preso à
// janela, embaixo da célula ou em cima; clicar fora, rolar e Esc fecham sem mudar.
const FLEX_LARGURA = 256
const FLEX_LINHA = 24
const FLEX_FOLGA = 8
const flexMenu = ref<{ id: string; top: number; left: number } | null>(null)
const flexPainel = ref<HTMLElement | null>(null)
const flexBusy = ref<Set<string>>(new Set())
let flexCelula: HTMLElement | null = null

function temFlex(row: StoreInfo): boolean {
  return ['mercadolivre', 'shopee'].includes(normPlatform(row.platform))
}

function flexLabel(row: StoreInfo): string {
  return (temFlex(row) && row.flex_tag) || '—'
}

function flexAbre(row: StoreInfo): boolean {
  return canEdit.value && temFlex(row) && row.flex_tag !== undefined && !!tagsEnvio.value?.length
}

const flexRow = computed(() =>
  flexMenu.value ? items.value.find((r) => r.id === flexMenu.value!.id) || null : null
)

function abrirFlex(row: StoreInfo, ev: MouseEvent) {
  const mesma = flexMenu.value?.id === row.id
  fecharFlex()
  if (mesma || !flexAbre(row) || flexBusy.value.has(row.id)) return
  flexCelula = ev.currentTarget as HTMLElement
  const r = flexCelula.getBoundingClientRect()
  const altura = tagsEnvio.value!.length * FLEX_LINHA + 2 * FLEX_FOLGA + 2
  const cabe = r.bottom + altura + FLEX_FOLGA <= window.innerHeight
  flexMenu.value = {
    id: row.id,
    top: Math.max(FLEX_FOLGA, cabe ? r.bottom : r.top - altura),
    left: Math.max(FLEX_FOLGA, Math.min(r.left, window.innerWidth - FLEX_LARGURA - FLEX_FOLGA)),
  }
  document.addEventListener('pointerdown', flexFora, true)
  document.addEventListener('keydown', flexTecla)
  window.addEventListener('scroll', flexFora, true)
  window.addEventListener('resize', fecharFlex)
}

function fecharFlex() {
  if (!flexMenu.value) return
  flexMenu.value = null
  document.removeEventListener('pointerdown', flexFora, true)
  document.removeEventListener('keydown', flexTecla)
  window.removeEventListener('scroll', flexFora, true)
  window.removeEventListener('resize', fecharFlex)
}
onBeforeUnmount(fecharFlex)

// O clique na própria célula fecha pelo abrirFlex; a rolagem da lista do menu não fecha, nem a do
// que não tem a célula (o campo de texto que perde o foco rola sozinho de volta ao começo).
function flexFora(ev: Event) {
  const alvo = ev.target as Node
  if (flexPainel.value?.contains(alvo)) return
  if (ev.type === 'pointerdown' && flexCelula?.contains(alvo)) return
  if (ev.type === 'scroll' && !alvo.contains(flexCelula)) return
  fecharFlex()
}

function flexTecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') fecharFlex()
}

// Escolha única: marcar uma troca a outra; clicar na marcada desmarca ("—").
async function escolherFlex(row: StoreInfo, tag: string) {
  fecharFlex()
  if (flexBusy.value.has(row.id)) return
  flexBusy.value.add(row.id)
  await updateField(row, 'flex_tag', row.flex_tag === tag ? null : tag)
  flexBusy.value.delete(row.id)
}

// ==================================== Banco da conta (M-446)
// Escolha única entre os bancos da empresa do CNPJ da conta: quem filtra é a API, e a lista é lida a
// cada abertura (o CNPJ pode ter mudado).
const bancoMenu = ref<{ id: string; celula: HTMLElement; opcoes: { id: string | null; banco: string }[]; aviso: string } | null>(null)
const bancoBusy = new Set<string>()

function bancoAbre(row: StoreInfo): boolean {
  return canEdit.value && row.banco_id !== undefined
}

const bancoRow = computed(() => items.value.find((r) => r.id === bancoMenu.value?.id) || null)

async function abrirBanco(row: StoreInfo, ev: MouseEvent) {
  if (ev.detail > 1) return // o 2º clique do duplo clique na célula não fecha o menu
  const mesma = bancoMenu.value?.id === row.id
  bancoMenu.value = null
  if (mesma || !bancoAbre(row) || bancoBusy.has(row.id)) return
  bancoMenu.value = { id: row.id, celula: ev.currentTarget as HTMLElement, opcoes: [], aviso: 'Carregando…' }
  const menu = bancoMenu.value
  // O CNPJ digitado logo antes do clique ainda está sendo gravado: a lista espera por ele.
  if (editing.value) await new Promise<void>((pronto) => { watch(editing, () => pronto(), { once: true }) })
  try {
    const bancos = await api<{ id: string; banco: string }[]>(`/api/bancos/opcoes?conta=${row.id}`)
    menu.opcoes = [{ id: null, banco: '—' }, ...bancos]
    menu.aviso = bancos.length ? '' : 'Nenhum banco cadastrado para a empresa deste CNPJ'
  } catch (e) {
    menu.aviso = apiErrMsg(e)
  }
}

// A escolha fecha o menu, e o 2º clique do duplo clique cai na conta de baixo: não age nela, seja qual
// for a coluna. O próximo clique simples volta ao normal.
function barrarSegundoClique(ev: MouseEvent) {
  if (ev.detail > 1) ev.stopPropagation()
  else document.removeEventListener('click', barrarSegundoClique, true)
}

async function escolherBanco(row: StoreInfo, escolhido: string | null) {
  bancoMenu.value = null
  document.addEventListener('click', barrarSegundoClique, true)
  const novo = escolhido === row.banco_id ? null : escolhido // clicar no marcado desmarca
  if (novo === row.banco_id) return
  bancoBusy.add(row.id)
  await updateField(row, 'banco_id', novo)
  bancoBusy.delete(row.id)
}

async function toggleDepartment(row: StoreInfo, slug: string, input: HTMLInputElement) {
  if (!canEdit.value) { input.checked = row.departments.includes(slug); return }
  const key = `${row.id}:${slug}`
  if (tipoBusy.value.has(key)) return
  const checked = input.checked
  tipoBusy.value.add(key)
  error.value = null
  try {
    if (checked) {
      await api(`/api/pricing/store-info/${row.id}/department`, {
        method: 'POST',
        body: { department: slug },
      })
    } else {
      await api(
        `/api/pricing/store-info/${row.id}/department/${encodeURIComponent(slug)}`,
        { method: 'DELETE' },
      )
    }
    flash(row.id, 'department')
    // M-444: gravar o Centro de custo relê a lista, mas é uma edição: quem está na tela continua nela (menos
    // se a busca ou um filtro mudou enquanto a lista vinha).
    const naTela = [...idsVisiveis.value]
    const antes = buscaEFiltros()
    await load()
    if (buscaEFiltros() === antes) for (const id of naTela) idsVisiveis.value.add(id)
  } catch (e: any) {
    input.checked = row.departments.includes(slug)
    const code = e?.data?.detail?.code
    error.value = code === 'store_info_platform_unsupported'
      ? 'Esta plataforma ainda não permite configurar o centro de custo da conta.'
      : code === 'invalid_department'
        ? 'Centro de custo inválido.'
        : code === 'departamento_invalido'
          ? 'Catálogo não é mais tipo de conta: o Catálogo ML agora é ligado em Vendas › Contas.'
          : code || e?.message || 'Não foi possível salvar o centro de custo da conta.'
  } finally {
    tipoBusy.value.delete(key)
  }
}

// =========================================================== password reveal

const revealed = ref<Set<string>>(new Set())
const revealedPasswords = ref<Map<string, string>>(new Map())
async function toggleReveal(id: string) {
  if (revealed.value.has(id)) {
    revealed.value.delete(id)
    revealedPasswords.value.delete(id)
    return
  }
  try {
    const r = await api<{ password: string }>(`/api/pricing/store-info/${id}/password`)
    revealedPasswords.value.set(id, r.password)
    revealed.value.add(id)
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  }
}

const copiedId = ref<string | null>(null)
async function copyPassword(id: string) {
  let pw = revealedPasswords.value.get(id)
  if (pw == null) {
    try {
      const r = await api<{ password: string }>(`/api/pricing/store-info/${id}/password`)
      pw = r.password
      revealedPasswords.value.set(id, pw)
    } catch (e: any) {
      error.value = e?.data?.detail?.code || e?.message || 'erro'
      return
    }
  }
  try {
    await navigator.clipboard.writeText(pw ?? '')
    copiedId.value = id
    setTimeout(() => { if (copiedId.value === id) copiedId.value = null }, 1200)
  } catch { /* clipboard indisponível */ }
}

watch(canEdit, (allowed) => {
  if (allowed) return
  cancelEdit()
  showAdd.value = false
  openRestRowId.value = null
  openHorRowId.value = null
  tipoPopoverFor.value = null
  fatPopoverFor.value = null
  impPopoverFor.value = null
  fecharFlex()
  bancoMenu.value = null
}, { flush: 'sync' })

async function copyText(text: string) {
  await navigator.clipboard.writeText(text)
}

const copiedAddress = ref<string | null>(null)
async function copyAddress(row: StoreInfo, field: 'shipping_address' | 'return_address') {
  const address = row[field]
  if (!address) return
  const key = `${row.id}:${field}`
  const copyError = 'Não foi possível copiar o endereço. Verifique a permissão de cópia do navegador e tente novamente.'
  try {
    // Copy the stored value, including line breaks, rather than the clipped cell.
    await copyText(address)
    if (error.value === copyError) error.value = null
    copiedAddress.value = key
    setTimeout(() => { if (copiedAddress.value === key) copiedAddress.value = null }, 1500)
  } catch {
    copiedAddress.value = null
    error.value = copyError
  }
}

// M-444: lê depois de tudo declarado (o load() já aplica a busca e os filtros na lista que chega).
await load()
</script>

<template>
  <div class="stores-page min-w-0 space-y-4 lg:-mb-[3px]">
    <!-- M-415 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue), sem o título e a
         frase da tela. M-444 (04/12/2026): barra da esquerda, numa linha: busca | Layout ▾ |
         Atualizar | Arquivadas (com a classe e a cor do Atualizar; ligado vira "Ativas") | + Nova conta.
         Saiu o menu de plataforma. M-568 (06/12/2026): "+ Incluir" (branco) no lugar do "+ Nova
         conta" (a mesma linha nova) e, à direita, a barra da peça de seleção: Selecionar todos |
         Arquivar (nas Arquivadas, Desarquivar) | lixeira | "N contas · N selecionadas" ×. -->
    <CadastrosTopo>
      <!-- M-755 (11/12/2026): a fileira de Cadastros › Contas (Contas | Celular | E-mail | Plataforma |
           Servidor); some para quem só vê esta tabela. -->
      <CadastrosContasAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="search"
            type="text"
            placeholder="buscar conta, CPF, e-mail, CNPJ..."
            aria-label="Buscar conta"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ (M-444), como o do Consórcio: as caixinhas das colunas (lembradas neste
             navegador) e o "Filtrar" de cada uma, com o quadro logo abaixo. Filtro ligado: botão
             cheio na cor do tema. O menu abre alinhado à esquerda do botão, sem sair da tela.
             Arrastar a linha muda a ordem das colunas (M-472); a caixa aberta do Filtrar anda junto
             (o mesmo bloco). -->
        <PopoverRoot v-if="!doGrupo.semLayout.value">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :title="layoutLigado ? 'Escolher as colunas e filtrar as contas (há filtro ligado)' : 'Escolher as colunas e filtrar as contas'"
            >
              Layout
              <ChevronDown class="ml-1 h-3 w-3" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-layout-colunas="marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-layout-colunas="limpar" @click="marcarColunas(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-layout-colunas="ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
              <div class="border-t pt-1">
                <div
                  v-for="c in colunasDoLayout"
                  :key="c.chave"
                  :class="classeDaColuna(c.chave)"
                  :style="estiloDaColuna(c.chave)"
                  :data-ordem-item="c.chave"
                >
                  <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="vis(c.chave)"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                    <button
                      type="button"
                      class="shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                      :aria-expanded="c.chave in quadros"
                      :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                      :data-layout-filtrar="c.chave"
                      @click="alternarQuadro(c.chave)"
                    >
                      {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div
                    v-if="c.chave in quadros"
                    class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs"
                    :data-quadro="c.chave"
                  >
                    <input
                      v-if="temBusca(c.chave)"
                      v-model="quadros[c.chave]"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar..."
                      :aria-label="`Buscar em ${c.rotulo}`"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="flex h-6 items-center gap-2">
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
                    </div>
                    <div class="max-h-[132px] overflow-y-auto">
                      <label
                        v-for="o in opcoes[c.chave]"
                        v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :data-valor="o.valor"
                          :checked="!(filtros[c.chave] ?? []).includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="arquivadas" @click="toggleArchivedView">
          <Archive class="size-4 mr-1" /> {{ archivedView ? 'Ativas' : 'Arquivadas' }}
        </button>
        <button v-if="canEdit && !archivedView" type="button" class="btn btn-sm h-7 py-0" :disabled="showAdd" data-acao="incluir" @click="mobileTableView = true; openAdd()">
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" />
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>
    <!-- M-568: o fim de Arquivar, Desarquivar ou Excluir: quantas passaram e as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div class="flex flex-wrap items-center justify-between gap-2 lg:hidden">
      <p class="text-xs text-muted-foreground">{{ sorted.length }} conta{{ sorted.length === 1 ? '' : 's' }}{{ archivedView ? ' arquivada' + (sorted.length === 1 ? '' : 's') : '' }}</p>
      <div class="inline-flex rounded-lg border p-1" aria-label="Visualização das contas">
        <button type="button" class="rounded-md px-3 py-2 text-xs" :class="!mobileTableView ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'" :aria-pressed="!mobileTableView" @click="mobileTableView = false">Cartões</button>
        <button type="button" class="rounded-md px-3 py-2 text-xs" :class="mobileTableView ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'" :aria-pressed="mobileTableView" @click="mobileTableView = true">Tabela</button>
      </div>
    </div>
    <section v-if="!mobileTableView" class="space-y-4 lg:hidden" aria-label="Contas por plataforma" :aria-busy="loading">
      <p v-if="loading && !items.length" class="text-sm text-muted-foreground" role="status">Carregando contas…</p>
      <p v-else-if="!sorted.length" class="rounded-lg border p-4 text-sm text-muted-foreground">Nenhuma conta encontrada.</p>
      <div v-for="group in groups" :key="group.platform" class="space-y-2">
        <h2 class="flex items-center gap-1.5 text-[11px] font-bold leading-4 tracking-[0.55px] text-muted-foreground"><PlataformaSimbolo :plataforma="iconeGrupo(group.platform)" :tamanho="16" decorativo class="shrink-0" />{{ tituloGrupo(group) }}</h2>
        <div class="store-cards grid min-w-0 gap-3">
          <article v-for="row in group.rows" :key="row.id" class="store-card relative min-w-0 rounded-xl border bg-card p-3" :data-cartao="row.id">
            <!-- M-568: a caixinha de seleção no canto (só marca: não abre nada). -->
            <SelecaoLoteCaixa :selecao="selecao" :item="row" canto />
            <div class="flex items-start justify-between gap-2">
              <!-- M-444: cada pedaço do cartão segue a coluna dele no Layout ▾. -->
              <div class="min-w-0 pl-5"><h3 v-if="vis('account_name')" class="break-words text-sm font-semibold">{{ row.account_name || 'Sem nome de conta' }}</h3><p v-if="vis('platform') || vis('commercial_team')" class="mt-1 text-xs text-muted-foreground">{{ [vis('platform') ? platformLabel(row.platform) : '', vis('commercial_team') ? rotuloEquipeLoja(row.commercial_team) : ''].filter(Boolean).join(' · ') }}</p></div>
              <span v-if="archivedView" class="rounded-md border bg-muted px-2 py-1 text-xs">Arquivada</span>
            </div>
            <div v-if="vis('departments')" class="mt-3 flex flex-wrap gap-1.5" aria-label="Centros de custo da conta"><span v-for="c in centrosDaConta(row)" :key="c.slug" class="rounded-md border bg-muted/40 px-2 py-1 text-xs">{{ c.nome }}</span><span v-if="!row.departments.length" class="text-xs text-muted-foreground">Sem centro de custo</span></div>
            <dl class="store-card-data mt-3 grid grid-cols-2 gap-3 text-xs">
              <div v-if="vis('cpf_name')"><dt>Responsável</dt><dd>{{ row.cpf_name || '—' }}</dd></div>
              <div v-if="vis('server')"><dt>Servidor</dt><dd>{{ row.server || '—' }}</dd></div>
              <div v-if="vis('has_integration')"><dt>Integração</dt><dd :class="row.has_integration ? 'text-emerald-600' : 'text-muted-foreground'">{{ row.has_integration ? 'Sim' : 'Não' }}</dd></div>
              <div v-if="vis('has_pricing')"><dt>Vendas</dt><dd :class="row.has_pricing ? 'text-emerald-600' : 'text-muted-foreground'">{{ row.has_pricing ? 'Sim' : 'Não' }}</dd></div>
            </dl>
            <details class="mt-3 border-t pt-2">
              <summary class="cursor-pointer py-2 text-xs font-medium">Ver detalhes da conta</summary>
              <dl class="store-card-data grid gap-3 pt-2 text-xs">
                <div v-if="vis('cnpj')"><dt>CNPJ</dt><dd>{{ row.cnpj || '—' }}</dd></div>
                <div v-if="vis('banco')"><dt>Banco</dt><dd>{{ textoOuTraco(row.banco_nome) }}</dd></div>
                <div v-if="vis('email')"><dt>E-mail</dt><dd>{{ row.email || '—' }}</dd></div>
                <div v-if="vis('phone')"><dt>Fone</dt><dd>{{ row.phone || '—' }}</dd></div>
                <div v-if="vis('password')"><dt>Senha</dt><dd>{{ row.has_password ? (revealed.has(row.id) ? revealedPasswords.get(row.id) || '••••' : '••••••••') : 'Não cadastrada' }}</dd><div v-if="row.has_password" class="mt-1 flex flex-wrap gap-2"><Button size="sm" variant="outline" @click="toggleReveal(row.id)">{{ revealed.has(row.id) ? 'Ocultar senha' : 'Mostrar senha' }}</Button><Button size="sm" variant="outline" @click="copyPassword(row.id)">{{ copiedId === row.id ? 'Copiada' : 'Copiar senha' }}</Button></div></div>
                <div v-if="vis('nf_faturador_id')"><dt>Faturador</dt><dd>{{ nfLabel(faturadores, row.nf_faturador_id) }}</dd><dd v-for="d in fatTiposDefinidos(row)" :key="d">{{ nomeDoCentro(d) }}: {{ nfLabel(faturadores, row.nf_faturador_por_tipo?.[d] || null) }}</dd></div>
                <div v-if="vis('nf_faturador_produto_id')"><dt>Faturador produto</dt><dd>{{ nfLabel(faturadores, row.nf_faturador_produto_id) }}</dd></div>
                <div v-if="vis('nf_etiqueta_id')"><dt>Etiqueta</dt><dd>{{ nfLabel(etiquetas, row.nf_etiqueta_id) }}</dd></div>
                <div v-if="vis('etiqueta_horarios')"><dt>Horários da etiqueta</dt><dd>{{ row.etiqueta_horarios || 'Contínuo' }}</dd><dd v-if="row.etiqueta_sabado_horario">Sábado: {{ row.etiqueta_sabado_horario }}{{ row.etiqueta_sabado_tags ? ' · ' + row.etiqueta_sabado_tags : '' }}</dd></div>
                <div v-if="vis('nf_impressao_id')"><dt>Impressão</dt><dd>{{ nfLabel(impressoes, row.nf_impressao_id) }}</dd><dd v-for="l in impExtrasLabels(row)" :key="l">+ {{ l }}</dd></div>
                <div v-if="vis('shipping_address')">
                  <dt>Endereço de envio</dt><dd class="whitespace-pre-wrap select-text">{{ row.shipping_address || '—' }}</dd>
                  <Button v-if="row.shipping_address" size="sm" variant="outline" class="mt-1" aria-label="Copiar endereço de envio" @click.stop="copyAddress(row, 'shipping_address')">
                    <Check v-if="copiedAddress === `${row.id}:shipping_address`" class="mr-1 h-3 w-3 text-emerald-600" />
                    <Copy v-else class="mr-1 h-3 w-3" />
                    {{ copiedAddress === `${row.id}:shipping_address` ? 'Copiado!' : 'Copiar endereço' }}
                  </Button>
                </div>
                <div v-if="vis('return_address')">
                  <dt>Endereço de devolução</dt><dd class="whitespace-pre-wrap select-text">{{ row.return_address || '—' }}</dd>
                  <Button v-if="row.return_address" size="sm" variant="outline" class="mt-1" aria-label="Copiar endereço de devolução" @click.stop="copyAddress(row, 'return_address')">
                    <Check v-if="copiedAddress === `${row.id}:return_address`" class="mr-1 h-3 w-3 text-emerald-600" />
                    <Copy v-else class="mr-1 h-3 w-3" />
                    {{ copiedAddress === `${row.id}:return_address` ? 'Copiado!' : 'Copiar endereço' }}
                  </Button>
                </div>
                <div v-if="vis('flex_tag')"><dt>Flex</dt><dd>{{ flexLabel(row) }}</dd></div>
                <div v-if="vis('observation')"><dt>Observação</dt><dd class="whitespace-pre-wrap">{{ row.observation || '—' }}</dd></div>
                <div v-if="vis('has_integration')"><dt>Integração vinculada</dt><dd>{{ integrationFor(row)?.name || (row.integration_id ? 'Vinculada' : 'Nenhuma') }}</dd></div>
                <div v-if="vis('bling_store_id')"><dt>Bling ID</dt><dd>{{ row.bling_store_id || '—' }}</dd></div>
                <div v-if="vis('upseseller')"><dt>Upseller</dt><dd>{{ labelTriBool(row.upseseller) }}</dd></div>
                <!-- M-676: a Restrição com o texto da célula e, embaixo, as exceções (a coluna Exceções saiu). -->
                <div v-if="vis('uf_restrictions')"><dt>Restrição</dt><dd>{{ textoRestricao(row) }}</dd><dd v-for="(regra, idx) in row.excecoes || []" :key="idx">Exceção: {{ excecaoLabel(regra) }}</dd></div>
              </dl>
              <!-- M-568: saíram "Arquivar", "Ativar conta" e "Excluir" (agora nas marcadas, na barra). -->
              <div v-if="canEdit" class="mt-3 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" @click="openStoreTable(row)">Editar na tabela</Button>
              </div>
            </details>
          </article>
        </div>
      </div>
    </section>
    <p v-if="mobileTableView" class="text-xs text-muted-foreground lg:hidden">Modo tabela: deslize para acessar todas as colunas{{ canEdit ? ' de edição' : '' }}.</p>
    <!-- M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas na letra do sistema
         (CNPJ, Fone e Senha sem mono; o Sábado da etiqueta também), tudo no centro e à esquerda só
         a Plataforma e os textos compridos (endereços e Obs), sem linha vertical; uma moldura só,
         a de fora (0,75px, raio 4px). Saíram a borda, o fundo cinza, o hover e a letra próprios
         das células, que venciam os comuns. Ficam a linha nova (azul, com os campos dela), o
         contorno azul de edição, o verde ao gravar, os selos e a linha-título de cada grupo.
         M-415 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px, até
         calc(100vh − 240px) e nunca menos de 240px (no telefone, os 65dvh de antes). -->
    <div class="rounded border-[0.75px] overflow-auto max-h-[65dvh] lg:max-h-[max(240px,calc(100vh-290px))]" :class="mobileTableView ? 'block' : 'hidden lg:block'" role="region" aria-label="Dados das contas" tabindex="0" @scroll.passive="bancoMenu = null">
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- M-444: cada coluna some quando desmarcada no Layout ▾.
                 M-472: na ordem do Layout ▾, cada uma com a largura, o lado e a dica dela.
                 M-568: a 1ª é a da caixinha de seleção (sem título, sempre à vista); saiu a última,
                 a dos botões. -->
            <th class="px-2 py-2 w-8" aria-label="Seleção" data-coluna="selecao"></th>
            <th v-for="c in colunasVisiveis" :key="c.chave" class="px-2 py-2" :class="c.th" :title="c.dica" v-bind="doGrupo.semLayout.value ? {} : cabecalhoDaColuna(c.chave)">{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <!-- M-444: as linhas inteiras ocupam as colunas à vista (totalColunas). -->
          <tr v-if="loading && !items.length">
            <td :colspan="totalColunas" class="text-center py-6 text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!sorted.length && !showAdd">
            <td :colspan="totalColunas" class="text-center py-8 text-muted-foreground">Nenhuma conta cadastrada.</td>
          </tr>

          <!-- add row -->
          <tr v-if="canEdit && showAdd" class="bg-blue-50/40 dark:bg-blue-900/10">
            <td class="px-2 py-1" data-coluna="selecao"></td>
            <td class="px-1 py-1">
              <select v-model="newRow.platform" class="w-full text-xs border rounded px-1 py-1 bg-background">
                <option v-for="p in PLATFORMS" :key="p.value" :value="p.value">{{ p.label }}</option>
              </select>
            </td>
            <td class="px-1 py-1">
              <input
                id="new-store-account"
                v-model="newRow.account_name"
                type="text" placeholder="Nome da conta"
                class="w-full text-xs border rounded px-1.5 py-1 bg-background"
                @keydown.enter="submitNew"
                @keydown.escape="showAdd = false"
              />
            </td>
            <!-- M-444: a linha da Nova conta não passa pelo filtro e mantém os campos (mesmo com a
                 coluna escondida); a célula larga ocupa as colunas à vista que sobram. -->
            <td :colspan="larguraNovaConta" class="text-center text-xs text-muted-foreground" data-nova-conta-larga>—</td>
            <td class="px-1 py-1">
              <div class="flex gap-0.5 justify-center">
                <button class="p-1 text-emerald-600 hover:bg-emerald-50 rounded" :disabled="adding" @click="submitNew">
                  <Loader2 v-if="adding" class="h-3 w-3 animate-spin" />
                  <Check v-else class="h-3 w-3" />
                </button>
                <button class="p-1 text-destructive hover:bg-destructive/10 rounded" @click="showAdd = false">
                  <X class="h-3 w-3" />
                </button>
              </div>
            </td>
          </tr>

          <!-- platform groups: header + rows -->
          <template v-for="group in groups" :key="group.platform">
            <tr class="bg-muted/60">
              <td :colspan="totalColunas" class="px-3 py-1.5 text-left text-[11px] font-bold tracking-[0.55px] text-muted-foreground border-b border-border"><span class="inline-flex items-center gap-1.5 align-middle"><PlataformaSimbolo :plataforma="iconeGrupo(group.platform)" :tamanho="16" decorativo class="shrink-0" />{{ tituloGrupo(group) }}</span></td>
            </tr>
          <tr v-for="row in group.rows" :id="`store-row-${row.id}`" :key="row.id">
            <!-- M-568: a caixinha de seleção (só marca: não edita nem abre nada). -->
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <!-- M-472: uma célula por coluna à vista, na ordem do Layout ▾, cada uma com o desenho dela.
                 O lado (text-left, text-center) vai escrito: na .tabela-padrao a 1ª célula, seja
                 qual for, iria para a esquerda. -->
            <template v-for="c in colunasVisiveis" :key="c.chave">
            <td
              v-if="c.chave === 'platform'"
              class="px-2 py-1.5 text-left"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'platform'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'platform'),
              }"
              @click="!isEditing(row.id, 'platform') && startEdit(row, 'platform')"
            >
              <select
                v-if="isEditing(row.id, 'platform')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @change="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option v-for="p in PLATFORMS" :key="p.value" :value="p.value">{{ p.label }}</option>
              </select>
              <span v-else>{{ platformLabel(row.platform) }}</span>
            </td>
            <!-- account_name + integration link -->
            <td
              v-else-if="c.chave === 'account_name'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'account_name'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'account_name'),
              }"
            >
              <input
                v-if="isEditing(row.id, 'account_name')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <div v-else class="flex items-center justify-center gap-1 group min-w-0">
                <span
                  class="truncate flex-1 text-center"
                  :class="{ 'text-muted-foreground': !row.account_name, 'cursor-pointer': canEdit, 'select-text': !canEdit }"
                  :title="row.account_name || ''"
                  @click="startEdit(row, 'account_name')"
                >
                  {{ row.account_name || '—' }}
                </span>
                <button
                  v-if="row.integration_id && canEdit"
                  class="opacity-0 group-hover:opacity-100 p-0.5 hover:bg-muted rounded shrink-0"
                  :title="integrationFor(row) ? `Desvincular ${integrationFor(row)!.name}` : 'Desvincular integração'"
                  @click.stop="unlinkIntegration(row)"
                >
                  <Unlink class="h-3 w-3" />
                </button>
              </div>
            </td>
            <!-- NF: Faturador / Etiqueta / Impressão (esta última substitui a
                 antiga coluna "Frete"). Select inline igual ao de plataforma;
                 conta com 2+ tipos abre popover com um select POR TIPO (0228). -->
            <td
              v-else-if="c.chave === 'nf_faturador_id'"
              class="px-2 py-1.5 relative text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background':
                  isEditing(row.id, 'nf_faturador_id') || (canEdit && fatPopoverFor === row.id),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'nf_faturador_id'),
              }"
              @click.stop="fatMulti(row)
                ? openFatPopover(row.id)
                : (!isEditing(row.id, 'nf_faturador_id') && startEdit(row, 'nf_faturador_id'))"
            >
              <template v-if="fatMulti(row)">
                <!-- M-241 (02/12/2026): uma linha por tipo em 12px pretos, como o resto da célula
                     (saíram os 11px e o cinza do rótulo do tipo). -->
                <div v-if="fatTiposDefinidos(row).length" class="space-y-0.5">
                  <div
                    v-for="d in fatTiposDefinidos(row)"
                    :key="d"
                    class="whitespace-nowrap leading-tight"
                  >
                    <span>{{ nomeDoCentro(d) }}:</span>
                    {{ nfLabel(faturadores, row.nf_faturador_por_tipo?.[d] || null) }}
                  </div>
                </div>
                <span v-else :class="{ 'text-muted-foreground': !row.nf_faturador_id }">
                  {{ nfLabel(faturadores, row.nf_faturador_id) }}
                </span>
                <!-- popover: um select por tipo + o Padrão (regra única) -->
                <div
                  v-if="canEdit && fatPopoverFor === row.id"
                  v-menu-celula
                  class="fixed z-50 w-56 max-h-[calc(100dvh-16px)] overflow-y-auto rounded-md border bg-popover p-2 shadow-lg text-left space-y-1.5"
                  @click.stop
                >
                  <div v-for="d in fatTipos(row)" :key="d">
                    <div class="text-[10px] font-semibold text-muted-foreground mb-0.5">
                      {{ nomeDoCentro(d) }}
                    </div>
                    <select
                      class="w-full text-xs border border-border rounded px-1 py-0.5 bg-background outline-none"
                      :disabled="fatBusy.has(`${row.id}:${d}`)"
                      :value="row.nf_faturador_por_tipo?.[d] || ''"
                      @change="(e) => setFatPorTipo(row, d, (e.target as HTMLSelectElement).value)"
                    >
                      <option value="">—</option>
                      <option v-for="o in faturadores" :key="o.id" :value="o.id">{{ o.label }}</option>
                    </select>
                  </div>
                  <div class="pt-1 border-t border-border">
                    <div
                      class="text-[10px] text-muted-foreground mb-0.5"
                      title="Vale para o que não tiver regra por tipo"
                    >
                      Padrão
                    </div>
                    <select
                      class="w-full text-xs border border-border rounded px-1 py-0.5 bg-background outline-none"
                      :disabled="fatBusy.has(`${row.id}:padrao`)"
                      :value="row.nf_faturador_id || ''"
                      @change="(e) => setFatPadrao(row, (e.target as HTMLSelectElement).value)"
                    >
                      <option value="">—</option>
                      <option v-for="o in faturadores" :key="o.id" :value="o.id">{{ o.label }}</option>
                    </select>
                  </div>
                  <button
                    class="w-full text-center text-[10px] text-muted-foreground hover:text-foreground py-0.5"
                    @click="fatPopoverFor = null"
                  >
                    fechar
                  </button>
                </div>
              </template>
              <template v-else>
                <select
                  v-if="isEditing(row.id, 'nf_faturador_id')"
                  :ref="setEditInputRef"
                  v-model="editValue"
                  class="w-full text-xs bg-transparent outline-none"
                  @blur="commitEdit" @change="commitEdit" @keydown.escape.prevent="cancelEdit"
                >
                  <option value="">—</option>
                  <option v-for="o in faturadores" :key="o.id" :value="o.id">{{ o.label }}</option>
                </select>
                <span v-else :class="{ 'text-muted-foreground': !row.nf_faturador_id }">
                  {{ nfLabel(faturadores, row.nf_faturador_id) }}
                </span>
              </template>
            </td>
            <!-- Faturador produto: quem emite a NF PRODUTO da loja (mesma
                 lista de faturadores; a regra de emissão vem depois). -->
            <td
              v-else-if="c.chave === 'nf_faturador_produto_id'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'nf_faturador_produto_id'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'nf_faturador_produto_id'),
              }"
              @click="!isEditing(row.id, 'nf_faturador_produto_id') && startEdit(row, 'nf_faturador_produto_id')"
            >
              <select
                v-if="isEditing(row.id, 'nf_faturador_produto_id')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @change="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option value="">—</option>
                <option v-for="o in faturadores" :key="o.id" :value="o.id">{{ o.label }}</option>
              </select>
              <span v-else :class="{ 'text-muted-foreground': !row.nf_faturador_produto_id }">
                {{ nfLabel(faturadores, row.nf_faturador_produto_id) }}
              </span>
            </td>
            <td
              v-else-if="c.chave === 'nf_etiqueta_id'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'nf_etiqueta_id'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'nf_etiqueta_id'),
              }"
              @click="!isEditing(row.id, 'nf_etiqueta_id') && startEdit(row, 'nf_etiqueta_id')"
            >
              <select
                v-if="isEditing(row.id, 'nf_etiqueta_id')"
                :ref="setEditInputRef"
                v-model="editValue"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @change="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option value="">—</option>
                <option v-for="o in etiquetas" :key="o.id" :value="o.id">{{ o.label }}</option>
              </select>
              <span v-else :class="{ 'text-muted-foreground': !row.nf_etiqueta_id }">
                {{ nfLabel(etiquetas, row.nf_etiqueta_id) }}
              </span>
            </td>
            <!-- Horário Etiqueta: texto simples, sem caixinha (M-445); o clique do administrador abre o
                 editor dos horários. -->
            <td
              v-else-if="c.chave === 'etiqueta_horarios'"
              class="px-1 py-1 text-center"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'etiqueta_horarios') }"
            >
              <component :is="canEdit ? 'button' : 'span'"
                :type="canEdit ? 'button' : undefined"
                :class="{ 'text-muted-foreground': textoHorario(row) === '—' }"
                @click="canEdit && toggleHorPopover(row.id)"
              >
                {{ textoHorario(row) }}
              </component>
              <p v-if="!canEdit && textoSabado(row)" class="mt-1 select-text">{{ textoSabado(row) }}</p>
            </td>
            <!-- Impressão (0544): o tipo PRINCIPAL (o que o robô da NF usa) e, embaixo, os
                 ADICIONAIS da conta ("+ flex"). O clique abre o popover, como o do Faturador. -->
            <td
              v-else-if="c.chave === 'nf_impressao_id'"
              class="px-2 py-1.5 relative text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': canEdit && impPopoverFor === row.id,
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'nf_impressao_id'),
              }"
              @click.stop="openImpPopover(row.id)"
            >
              <div class="whitespace-nowrap leading-tight" :class="{ 'text-muted-foreground': !row.nf_impressao_id }">
                {{ nfLabel(impressoes, row.nf_impressao_id) }}
              </div>
              <div v-for="l in impExtrasLabels(row)" :key="l" class="whitespace-nowrap leading-tight">
                + {{ l }}
              </div>
              <div
                v-if="canEdit && impPopoverFor === row.id"
                v-menu-celula
                class="fixed z-50 w-56 max-h-[calc(100dvh-16px)] overflow-y-auto rounded-md border bg-popover p-2 shadow-lg text-left space-y-1.5"
                data-imp-popover
                @click.stop
              >
                <div>
                  <div
                    class="text-[10px] font-semibold text-muted-foreground mb-0.5"
                    title="O tipo que o robô da NF usa para esta conta"
                  >
                    Principal
                  </div>
                  <select
                    class="w-full text-xs border border-border rounded px-1 py-0.5 bg-background outline-none"
                    data-imp-principal
                    :disabled="impBusy.has(row.id)"
                    :value="row.nf_impressao_id || ''"
                    @change="(e) => setImpPrincipal(row, (e.target as HTMLSelectElement).value)"
                  >
                    <option value="">—</option>
                    <option v-for="o in impPrincipais(row)" :key="o.id" :value="o.id">{{ o.label }}</option>
                  </select>
                </div>
                <div class="pt-1 border-t border-border">
                  <div
                    class="text-[10px] text-muted-foreground mb-0.5"
                    title="Outros modos pelos quais a conta também despacha. Não mudam o robô da NF."
                  >
                    Também envia por
                  </div>
                  <label
                    v-for="o in impAdicionais(row)"
                    :key="o.id"
                    class="flex items-center gap-1.5 text-xs py-0.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      class="accent-primary"
                      :data-imp-extra="o.label"
                      :checked="impExtras(row).includes(o.id)"
                      :disabled="impBusy.has(row.id)"
                      @change="(e) => toggleImpExtra(row, o.id, (e.target as HTMLInputElement).checked)"
                    >
                    {{ o.label }}
                  </label>
                </div>
                <button
                  class="w-full text-center text-[10px] text-muted-foreground hover:text-foreground py-0.5"
                  @click="impPopoverFor = null"
                >
                  fechar
                </button>
              </div>
            </td>
            <!-- text field: cpf_name (responsável) -->
            <td
              v-else-if="c.chave === 'cpf_name'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'cpf_name'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'cpf_name'),
              }"
              @click="!isEditing(row.id, 'cpf_name') && startEdit(row, 'cpf_name')"
            >
              <input
                v-if="isEditing(row.id, 'cpf_name')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <span v-else :class="{ 'text-muted-foreground': textoOuTraco(row.cpf_name) === '—' }">
                {{ textoOuTraco(row.cpf_name) }}
              </span>
            </td>
            <!-- Equipe da loja (a lista de Cadastros › Venda › Equipe): decide quem vê a loja. -->
            <td
              v-else-if="c.chave === 'commercial_team'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'commercial_team'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'commercial_team'),
              }"
              @click="!isEditing(row.id, 'commercial_team') && startEdit(row, 'commercial_team')"
            >
              <select
                v-if="isEditing(row.id, 'commercial_team')"
                :ref="setEditInputRef"
                v-model="editValue"
                aria-label="Equipe da conta"
                class="w-full text-xs bg-background outline-none text-center"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              >
                <option value="">Sem equipe</option>
                <option v-for="e in equipes" :key="e.id" :value="String(e.numero)">{{ e.nome }}</option>
                <!-- O número que não está na lista (a leitura falhou): a conta não fica com o campo em branco. -->
                <option
                  v-if="editOriginal && !equipes.some((e) => String(e.numero) === editOriginal)"
                  :value="editOriginal"
                >{{ rotuloEquipeLoja(Number(editOriginal)) }}</option>
              </select>
              <span v-else class="whitespace-nowrap" :class="{ 'text-muted-foreground': row.commercial_team == null }">
                {{ rotuloEquipeLoja(row.commercial_team) }}
              </span>
            </td>
            <!-- text fields: server / cnpj / email / phone -->
            <td
              v-else-if="['server', 'cnpj', 'email', 'phone'].includes(c.chave)"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, c.chave),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, c.chave),
              }"
              @click="!isEditing(row.id, c.chave) && startEdit(row, c.chave)"
            >
              <input
                v-if="isEditing(row.id, c.chave)"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none text-center"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <span v-else :class="{ 'text-muted-foreground': textoOuTraco((row as any)[c.chave]) === '—' }">
                {{ textoOuTraco((row as any)[c.chave]) }}
              </span>
            </td>
            <!-- Banco (M-446): só o nome; o menu fica fora da tabela. -->
            <td
              v-else-if="c.chave === 'banco'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': bancoAbre(row), 'select-text': !bancoAbre(row),
                'ring-2 ring-primary ring-inset': bancoMenu?.id === row.id,
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'banco_id'),
              }"
              data-banco-celula
              @click="abrirBanco(row, $event)"
            >
              <span :class="{ 'text-muted-foreground': textoOuTraco(row.banco_nome) === '—' }">{{ textoOuTraco(row.banco_nome) }}</span>
            </td>
            <!-- password -->
            <td v-else-if="c.chave === 'password'" class="px-2 py-1.5 text-center">
              <div class="flex items-center justify-center gap-1 group">
                <span
                  class="truncate flex-1 text-center"
                  :class="{
                    'cursor-pointer': canEdit, 'select-text': !canEdit,
                    'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'password'),
                    'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'password'),
                    'text-muted-foreground': !row.has_password,
                  }"
                  @click="!isEditing(row.id, 'password') && startEdit(row, 'password')"
                >
                  <input
                    v-if="isEditing(row.id, 'password')"
                    :ref="setEditInputRef"
                    v-model="editValue" type="text"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
                  />
                  <template v-else>
                    {{ row.has_password ? (revealed.has(row.id) ? (revealedPasswords.get(row.id) || '••••') : '••••••••') : '—' }}
                  </template>
                </span>
                <button
                  v-if="row.has_password && !isEditing(row.id, 'password')"
                  class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                  :title="revealed.has(row.id) ? 'Ocultar' : 'Mostrar senha'"
                  @click="toggleReveal(row.id)"
                >
                  <EyeOff v-if="revealed.has(row.id)" class="h-3 w-3" />
                  <Eye v-else class="h-3 w-3" />
                </button>
                <button
                  v-if="row.has_password && !isEditing(row.id, 'password')"
                  class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                  :title="copiedId === row.id ? 'Copiado!' : 'Copiar senha'"
                  @click="copyPassword(row.id)"
                >
                  <Check v-if="copiedId === row.id" class="h-3 w-3 text-emerald-600" />
                  <Copy v-else class="h-3 w-3" />
                </button>
              </div>
            </td>
            <!-- Full address copy is available to every reader, without opening an editor. -->
            <td
              v-else-if="c.chave === 'shipping_address'"
              class="px-2 py-1.5 max-w-[140px] text-left"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'shipping_address'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'shipping_address'),
              }"
              :title="row.shipping_address || ''"
              @click="!isEditing(row.id, 'shipping_address') && startEdit(row, 'shipping_address')"
            >
              <input
                v-if="isEditing(row.id, 'shipping_address')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <div v-else class="flex items-center gap-1">
                <span class="min-w-0 flex-1 truncate" :class="{ 'text-muted-foreground': !row.shipping_address }">
                  {{ row.shipping_address || '—' }}
                </span>
                <button v-if="row.shipping_address" type="button" class="shrink-0 rounded p-1 hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring" aria-label="Copiar endereço de envio" :title="copiedAddress === `${row.id}:shipping_address` ? 'Copiado!' : 'Copiar endereço de envio completo'" @click.stop="copyAddress(row, 'shipping_address')">
                  <Check v-if="copiedAddress === `${row.id}:shipping_address`" class="h-3 w-3 text-emerald-600" />
                  <Copy v-else class="h-3 w-3" />
                </button>
              </div>
            </td>
            <!-- return_address (compact: truncate + tooltip) -->
            <td
              v-else-if="c.chave === 'return_address'"
              class="px-2 py-1.5 max-w-[140px] text-left"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'return_address'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'return_address'),
              }"
              :title="row.return_address || ''"
              @click="!isEditing(row.id, 'return_address') && startEdit(row, 'return_address')"
            >
              <input
                v-if="isEditing(row.id, 'return_address')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <div v-else class="flex items-center gap-1">
                <span class="min-w-0 flex-1 truncate" :class="{ 'text-muted-foreground': !row.return_address }">
                  {{ row.return_address || '—' }}
                </span>
                <button v-if="row.return_address" type="button" class="shrink-0 rounded p-1 hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring" aria-label="Copiar endereço de devolução" :title="copiedAddress === `${row.id}:return_address` ? 'Copiado!' : 'Copiar endereço de devolução completo'" @click.stop="copyAddress(row, 'return_address')">
                  <Check v-if="copiedAddress === `${row.id}:return_address`" class="h-3 w-3 text-emerald-600" />
                  <Copy v-else class="h-3 w-3" />
                </button>
              </div>
            </td>
            <!-- Flex (M-357): a tag de envio da conta; o menu fica fora da tabela. -->
            <td
              v-else-if="c.chave === 'flex_tag'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': flexAbre(row), 'select-text': !flexAbre(row),
                'ring-2 ring-primary ring-inset': flexMenu?.id === row.id,
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'flex_tag'),
              }"
              data-flex-celula
              @click="abrirFlex(row, $event)"
            >
              <span :class="{ 'text-muted-foreground': flexLabel(row) === '—' }">{{ flexLabel(row) }}</span>
            </td>
            <!-- observation -->
            <td
              v-else-if="c.chave === 'observation'"
              class="px-2 py-1.5 text-left"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'observation'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'observation'),
              }"
              @click="!isEditing(row.id, 'observation') && startEdit(row, 'observation')"
            >
              <input
                v-if="isEditing(row.id, 'observation')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <span v-else :class="{ 'text-muted-foreground': textoOuTraco(row.observation) === '—' }">
                {{ textoOuTraco(row.observation) }}
              </span>
            </td>
            <!-- M-980: Centro de custo (a antiga "Tipo"): os nomes do cadastro em texto simples, na
                 ordem da lista; clique para marcar os centros da conta. -->
            <td
              v-else-if="c.chave === 'departments'"
              class="px-2 py-1.5 relative text-center"
              :class="{ 'ring-2 ring-primary ring-inset bg-background': canEdit && tipoPopoverFor === row.id }"
              :title="canEdit ? 'Escolher o centro de custo' : ''"
              data-centro-celula
              @click.stop="openTipoPopover(row.id)"
            >
              <span
                :class="[textoCentros(row) ? '' : 'text-muted-foreground', canEdit ? 'cursor-pointer' : 'select-text']"
              >{{ textoCentros(row) || '—' }}</span>
              <!-- popover -->
              <div
                v-if="canEdit && tipoPopoverFor === row.id"
                v-menu-celula
                class="fixed z-50 w-36 max-h-[calc(100dvh-16px)] overflow-y-auto rounded-md border bg-popover p-2 shadow-lg text-left"
                @click.stop
              >
                <label
                  v-for="opt in tipoOpcoes(row)"
                  :key="opt.slug"
                  class="flex items-center gap-2 py-1 cursor-pointer text-xs hover:bg-accent/50 px-1 rounded"
                >
                  <input
                    type="checkbox"
                    class="accent-primary"
                    :checked="row.departments.includes(opt.slug)"
                    :disabled="tipoBusy.has(`${row.id}:${opt.slug}`)"
                    @change="(e) => toggleDepartment(row, opt.slug, e.target as HTMLInputElement)"
                  />
                  <span>{{ opt.label }}</span>
                </label>
                <button
                  class="mt-1 w-full text-center text-[10px] text-muted-foreground hover:text-foreground py-0.5"
                  @click="tipoPopoverFor = null"
                >
                  fechar
                </button>
              </div>
            </td>
            <!-- Tab. Preço -->
            <td v-else-if="c.chave === 'has_pricing'" class="px-1 py-1 text-center">
              <span
                class="inline-block px-1.5 py-0.5 rounded border text-[10px] font-semibold"
                :class="row.has_pricing
                  ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
                  : 'bg-red-500/15 text-red-400 border-red-500/40'"
              >
                {{ row.has_pricing ? 'Sim' : '✕ Não' }}
              </span>
            </td>
            <!-- Integração -->
            <td v-else-if="c.chave === 'has_integration'" class="px-1 py-1 text-center">
              <span
                class="inline-block px-1.5 py-0.5 rounded border text-[10px] font-semibold"
                :class="row.has_integration
                  ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
                  : 'bg-red-500/15 text-red-400 border-red-500/40'"
              >
                {{ row.has_integration ? 'Sim' : '✕ Não' }}
              </span>
            </td>
            <!-- Bling ID — click anywhere in the cell to edit (matches the
                 platform cell pattern). Empty cells get a "—" placeholder
                 but the whole <td> is the click target so a row with no
                 value is still trivially editable. -->
            <td
              v-else-if="c.chave === 'bling_store_id'"
              class="px-2 py-1.5 text-center"
              :class="{
                'cursor-pointer': canEdit, 'select-text': !canEdit,
                'ring-2 ring-blue-500 ring-inset bg-background': isEditing(row.id, 'bling_store_id'),
                'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'bling_store_id'),
              }"
              @click="!isEditing(row.id, 'bling_store_id') && canEdit && startEdit(row, 'bling_store_id')"
            >
              <input
                v-if="isEditing(row.id, 'bling_store_id')"
                :ref="setEditInputRef"
                v-model="editValue" type="text"
                class="w-full text-xs bg-transparent outline-none"
                @click.stop
                @blur="commitEdit" @keydown.enter.prevent="commitEdit" @keydown.escape.prevent="cancelEdit"
              />
              <span
                v-else
                :class="{ 'text-muted-foreground': textoOuTraco(row.bling_store_id) === '—' }"
              >{{ textoOuTraco(row.bling_store_id) }}</span>
            </td>
            <!-- UpseSeller — matches Tab.Preço/Integração badge style. Click cycles
                 null → Sim → Não → null. -->
            <td v-else-if="c.chave === 'upseseller'" class="px-1 py-1 text-center">
              <component :is="canEdit ? 'button' : 'span'"
                :type="canEdit ? 'button' : undefined"
                class="inline-block px-1.5 py-0.5 rounded border text-[10px] font-semibold transition-colors"
                :class="badgeClassTriBool(row.upseseller)"
                @click="canEdit && cycleTriBool(row, 'upseseller')"
              >
                {{ labelTriBool(row.upseseller) }}
              </component>
            </td>
            <!-- Restrição (M-676): texto simples 12px, sem botão colorido — "RS · Celular, Eletro ·
                 6 exceções" (nada = "—"). O clique de quem edita abre a janela da Restrição (fora
                 da tabela, para não ser cortada); a coluna Exceções saiu. -->
            <td
              v-else-if="c.chave === 'uf_restrictions'"
              class="px-1 py-1 text-center"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'uf_restrictions') || isFlashed(row.id, 'restricao_centros') || isFlashed(row.id, 'excecoes') }"
            >
              <component :is="canEdit ? 'button' : 'span'"
                :type="canEdit ? 'button' : undefined"
                :class="{ 'text-muted-foreground': textoRestricao(row) === '—', 'select-text': !canEdit }"
                :title="row.excecoes?.length ? `Exceções: ${row.excecoes.map(excecaoLabel).join('; ')}` : undefined"
                data-restricao-celula
                @click="canEdit && toggleRestPopover(row.id)"
              >
                {{ textoRestricao(row) }}
              </component>
            </td>
            </template>
          </tr>
          </template>
        </tbody>
      </table>
    </div>

    <!-- Flex (M-357): as tags de Cadastros › Tag de envio, escolha única. -->
    <div
      v-if="flexMenu && flexRow"
      ref="flexPainel"
      class="fixed z-50 !m-0 max-h-[calc(100dvh-16px)] w-64 overflow-y-auto rounded-[8px] border bg-popover p-2 shadow-lg"
      :style="{ top: `${flexMenu.top}px`, left: `${flexMenu.left}px` }"
      role="dialog"
      aria-label="Tag de envio do Flex"
      data-flex-menu
    >
      <label v-for="t in tagsEnvio" :key="t" class="flex h-6 cursor-pointer items-center gap-2 text-xs">
        <input
          type="checkbox"
          class="accent-primary size-4"
          :data-flex-tag="t"
          :checked="flexRow.flex_tag === t"
          @change="escolherFlex(flexRow, t)"
        >
        {{ t }}
      </label>
    </div>

    <!-- Banco (M-446): os bancos da empresa do CNPJ da conta, escolha única. O clique na própria célula
         fecha pelo abrirBanco; por isso o foco que sai do menu não fecha (o clique reabriria). -->
    <PopoverRoot :open="!!bancoMenu" @update:open="bancoMenu = null">
      <PopoverPortal>
        <PopoverContent
          :reference="bancoMenu?.celula"
          side="bottom"
          align="start"
          :collision-padding="8"
          hide-when-detached
          aria-label="Banco da conta"
          data-banco-menu
          class="z-50 w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-[8px] border bg-popover p-2 text-xs shadow-lg outline-none"
          @focus-outside.prevent
          @interact-outside="bancoMenu?.celula.contains($event.target as Node) && $event.preventDefault()"
        >
          <template v-if="bancoMenu && bancoRow">
            <label v-for="o in bancoMenu.opcoes" :key="o.id ?? ''" class="flex h-6 cursor-pointer items-center gap-2" :title="o.banco">
              <input
                type="checkbox"
                class="size-4 shrink-0 accent-primary"
                :checked="o.id === bancoRow.banco_id"
                @change="escolherBanco(bancoRow, o.id)"
              >
              <span class="truncate">{{ o.banco }}</span>
            </label>
            <p v-if="bancoMenu.aviso" class="break-words py-1 text-muted-foreground">{{ bancoMenu.aviso }}</p>
          </template>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>

    <!-- Restrição (M-676, Harry 09/12/2026) — uma janela só (antes: "UF" e "Exceções"), fora da
         tabela para escapar do corte. Título 16px/600 com o X no canto; o texto de ajuda; e três
         blocos, nesta ordem: Centro de custo, Estados (com "Marcar todas · Limpar") e Exceções
         (a lista, uma por linha com "Excluir", e embaixo o tipo, o valor e "Incluir"). Títulos dos
         blocos 11px/700 cinza em maiúsculas, opções 12px, caixinhas 16px e "Incluir" 28px na cor
         do tema. Cada caixinha e cada regra grava na hora; clicar fora ou no X fecha. -->
    <div
      v-if="canEdit && openRestRow"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-3"
      @click.self="openRestRowId = null"
    >
      <div
        class="bg-background border rounded-lg shadow-xl p-4 w-[26rem] max-w-full max-h-[calc(100dvh-2rem)] overflow-y-auto text-xs"
        role="dialog"
        aria-modal="true"
        :aria-label="`Restrição — ${openRestRow.platform} / ${openRestRow.account_name || '—'}`"
        data-janela="restricao"
      >
        <div class="flex items-start justify-between gap-2 mb-1">
          <h2 class="text-[16px] font-semibold leading-6" data-restricao-titulo>
            Restrição — {{ openRestRow.platform }} / {{ openRestRow.account_name || '—' }}
          </h2>
          <button
            type="button"
            class="mt-1 shrink-0 text-muted-foreground hover:text-foreground"
            aria-label="Fechar"
            title="Fechar"
            data-acao="fechar-restricao"
            @click="openRestRowId = null"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
        <p class="text-muted-foreground mb-3" data-restricao-ajuda>
          Pedido para um estado marcado, com produto de um centro de custo marcado, é barrado e vai para Aguardando Cancelamento. Só passa se casar com uma exceção.
        </p>

        <section class="mb-3" data-bloco="centros">
          <h3 class="flex h-6 items-center text-[11px] font-bold uppercase text-muted-foreground">Centro de custo</h3>
          <div class="flex flex-wrap gap-x-4">
            <label v-for="c in CENTROS_RESTRICAO" :key="c.slug" class="flex h-6 cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                class="accent-primary size-4"
                :data-centro="c.slug"
                :checked="(openRestRow.restricao_centros || []).includes(c.slug)"
                @change="toggleCentro(openRestRow, c.slug, ($event.target as HTMLInputElement).checked)"
              >
              <span>{{ c.label }}</span>
            </label>
          </div>
        </section>

        <section class="mb-3 border-t pt-2" data-bloco="estados">
          <h3 class="flex h-6 items-center text-[11px] font-bold uppercase text-muted-foreground">Estados</h3>
          <div class="flex h-6 items-center gap-[6px] whitespace-nowrap">
            <button type="button" class="text-primary hover:underline" data-acao="ufs-marcar-todas" @click="marcarUfs(openRestRow, true)">Marcar todas</button>
            <span class="text-muted-foreground">·</span>
            <button type="button" class="text-primary hover:underline" data-acao="ufs-limpar" @click="marcarUfs(openRestRow, false)">Limpar</button>
          </div>
          <div class="grid grid-cols-5 gap-1">
            <label
              v-for="uf in UF_OPTIONS"
              :key="uf"
              class="flex h-6 cursor-pointer items-center gap-1.5 rounded px-1 hover:bg-muted"
            >
              <input
                type="checkbox"
                class="accent-primary size-4"
                :data-uf="uf"
                :checked="(openRestRow.uf_restrictions || []).includes(uf)"
                @change="toggleUf(openRestRow, uf, ($event.target as HTMLInputElement).checked)"
              />
              <span>{{ uf }}</span>
            </label>
          </div>
        </section>

        <section class="border-t pt-2" data-bloco="excecoes">
          <h3 class="flex h-6 items-center text-[11px] font-bold uppercase text-muted-foreground">Exceções</h3>
          <div v-if="openRestRow.excecoes && openRestRow.excecoes.length" class="space-y-1 mb-2">
            <div
              v-for="(r, i) in openRestRow.excecoes"
              :key="i"
              class="flex h-7 items-center justify-between gap-2 rounded border bg-muted/30 px-2"
              data-excecao
            >
              <span class="truncate">{{ excecaoLabel(r) }}</span>
              <button
                type="button"
                class="shrink-0 text-destructive hover:underline"
                data-acao="excluir-excecao"
                @click="removeExcecao(openRestRow, i)"
              >
                Excluir
              </button>
            </div>
          </div>
          <p v-else class="mb-2 text-muted-foreground">Nenhuma exceção.</p>
          <div class="flex flex-wrap items-center gap-2">
            <select v-model="excDraft.tipo" class="h-7 rounded border bg-background px-1" aria-label="Tipo da exceção" data-campo="tipo-excecao">
              <option value="palavra">Palavra no nome</option>
              <option value="sku">SKU do item</option>
              <option value="valor">Valor do pedido abaixo de</option>
            </select>
            <input
              v-if="excDraft.tipo === 'valor'"
              v-model="excDraft.valor"
              placeholder="ex. 700"
              aria-label="Valor da exceção"
              class="h-7 min-w-[7rem] flex-1 rounded border bg-background px-2"
              data-campo="valor-excecao"
              @keydown.enter.prevent="addExcecao(openRestRow)"
            />
            <input
              v-else
              v-model="excDraft.termos"
              :placeholder="excDraft.tipo === 'sku' ? 'ex. a001, b002' : 'ex. mala, airfryer'"
              aria-label="Valor da exceção"
              class="h-7 min-w-[7rem] flex-1 rounded border bg-background px-2"
              data-campo="valor-excecao"
              @keydown.enter.prevent="addExcecao(openRestRow)"
            />
            <button
              type="button"
              class="h-7 shrink-0 rounded bg-primary px-3 text-primary-foreground hover:bg-primary/90"
              data-acao="incluir-excecao"
              @click="addExcecao(openRestRow)"
            >
              Incluir
            </button>
          </div>
        </section>
      </div>
    </div>

    <!-- Horário Etiqueta — escolhe os horários (BRT) no relógio do input time.
         Lista vazia = contínuo (imprime quando a NF fecha). -->
    <div
      v-if="canEdit && openHorRow"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-3"
      @click.self="openHorRowId = null"
    >
      <div class="bg-background border rounded-lg shadow-xl p-4 w-80 max-w-full max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <div class="flex items-center justify-between mb-1">
          <div class="text-sm font-semibold">
            Horário Etiqueta — {{ openHorRow.platform }} / {{ openHorRow.account_name || '—' }}
          </div>
          <button
            class="text-muted-foreground hover:text-foreground"
            @click="openHorRowId = null"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
        <p class="text-xs text-muted-foreground mb-2">
          Sem horário na lista = contínuo (imprime assim que a NF fecha).
        </p>
        <div class="flex flex-wrap gap-1 mb-2 text-xs">
          <span
            v-for="h in horariosDe(openHorRow)"
            :key="h"
            class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border bg-blue-500/15 text-blue-400 border-blue-500/40"
          >
            {{ h }}
            <button
              class="hover:text-foreground"
              title="remover"
              @click="removeHorario(openHorRow, h)"
            >
              <X class="h-3 w-3" />
            </button>
          </span>
          <span v-if="!horariosDe(openHorRow).length" class="text-muted-foreground">
            nenhum horário
          </span>
        </div>
        <div class="flex items-center gap-2 text-xs">
          <input
            v-model="novoHorario"
            type="time"
            class="flex-1 border rounded px-2 py-1 bg-background"
            @keydown.enter.prevent="addHorario(openHorRow)"
          >
          <button
            class="px-2 py-1 rounded border hover:bg-muted disabled:opacity-40"
            :disabled="!novoHorario"
            @click="addHorario(openHorRow)"
          >
            adicionar
          </button>
        </div>

        <!-- Sábado — regra só do Mercado Livre. -->
        <template v-if="openHorRow.platform === 'ml'">
          <div class="mt-4 pt-3 border-t">
            <div class="text-sm font-semibold mb-1">
              Sábado
            </div>
            <p class="text-xs text-muted-foreground mb-2">
              Correios segue contínuo. Agência emite uma vez neste horário, só
              nos estoques marcados. Sem horário = não emite no sábado.
            </p>
            <input
              :value="openHorRow.etiqueta_sabado_horario || ''"
              type="time"
              class="w-full border rounded px-2 py-1 bg-background text-xs mb-2"
              @change="setHoraSabado(openHorRow, ($event.target as HTMLInputElement).value)"
            >
            <div class="grid grid-cols-2 gap-1 text-xs">
              <label
                v-for="t in TAG_OPTIONS"
                :key="t.slug"
                class="flex items-center gap-1.5 cursor-pointer"
              >
                <input
                  type="checkbox"
                  class="accent-primary"
                  :checked="tagsSabadoDe(openHorRow).includes(t.slug)"
                  @change="toggleTagSabado(openHorRow, t.slug)"
                >
                {{ t.label }}
              </label>
            </div>
          </div>
        </template>

        <div class="mt-3 flex justify-end gap-2 text-xs">
          <button
            class="px-2 py-1 rounded border hover:bg-muted"
            @click="updateField(openHorRow, 'etiqueta_horarios', null); openHorRowId = null"
          >
            contínuo (limpar)
          </button>
          <button
            class="px-2 py-1 rounded bg-primary text-primary-foreground hover:bg-primary/90"
            @click="openHorRowId = null"
          >
            fechar
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.store-card { overflow-wrap: anywhere; }
.store-card-data > div { min-width: 0; }
.store-card-data dt { color: hsl(var(--muted-foreground)); }
.store-card-data dd { margin-top: .25rem; overflow-wrap: anywhere; }
@media (min-width: 640px) and (max-width: 1023px) {
  .store-cards { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 1023px) {
  .store-card summary, .store-card :deep(button) { min-height: 2.5rem; }
}
</style>
