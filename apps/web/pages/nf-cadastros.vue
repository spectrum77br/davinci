<script setup lang="ts">
// Faturador reúne os cadastros usados na emissão e a aba Upload NF.
// M-571 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como
// Estoque › Produtos, pela peça comum da M-550 (composables/useSelecaoLote.ts; como usar:
// components/SelecaoLote.LEIAME.md), do mesmo jeito nas três sub-abas. Caixinha na 1ª coluna
// (cabeçalho vazio; só marca, não abre a janela); clicar no resto da linha abre a janela de hoje,
// sem o "remover" (excluir só pela lixeira). Na barra, da esquerda: recarregar | + Incluir (branco,
// no lugar do "Novo faturador" / "Nova etiqueta" / "Nova impressão": a mesma janela do criar da
// sub-aba, para quem via o "Novo…", `nf_faturador` › editar) e, à direita, Selecionar todos |
// lixeira | "8 faturadores · 0 selecionados" / "8 etiquetas · 0 selecionadas" / "4 impressões · 0
// selecionadas" ×. Quem exclui = quem via o "remover": `nf_faturador` › excluir (administrador
// sempre); os outros veem a lixeira e as caixinhas desligadas, com a dica da peça ("Sem
// permissão"). Sem detalhe por item (o Excluir liga assim que a janela abre); a janela lista as
// marcadas pela 1ª coluna (Nome, Plataforma, Tipo), a pergunta do "remover" de hoje e o aviso da
// emissão. A rota é POST /api/nf-cadastro/excluir-varios com o tipo da sub-aba: cada id pelo
// "remover" de hoje, procurado só na tabela do tipo; os recusados seguem marcados, com o motivo.
// Trocar de sub-aba ou recarregar limpa a seleção (não guarda entre sub-abas).
import { TABS_NF } from '~/lib/navGroups'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { ChevronDown, Plus, RefreshCw, X, Lock, Eye, EyeOff } from 'lucide-vue-next'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { codigoDaPlataforma, usePlataformas } from '~/composables/usePlataformas'

// Prévia 176 (17/12/2026, dono: "Não tem acesso ao faturador, porém aparece o faturador no usuário"): a tela, inclusive
// o Upload NF, é só de quem tem a caixinha Faturador (nf_faturador). O Estoque › Movimentação não a abre mais.
definePageMeta({
  middleware: ['permission'],
  permission: { resource: 'nf_faturador', action: 'view' },
})

const { api } = useApi()
const portalEstoque = useRequestURL().hostname.toLowerCase().endsWith('gestaoestoque.com')
const canViewCadastros = useCan('nf_faturador', 'view')
// Upload NF (Prévia 176): a caixinha Faturador E o Estoque › Movimentação — o servidor do Upload NF pede o
// controle_estoque (routers/nf_upload.py). O administrador passa nas duas (useCan).
const canViewUploadEstoque = useCan('controle_estoque', 'view')
const canViewUpload = computed(() => canViewCadastros.value && canViewUploadEstoque.value)
const canEdit = useCan('nf_faturador', 'edit')
const canDelete = useCan('nf_faturador', 'delete')

type Cadastro = 'faturador' | 'etiqueta' | 'impressao'
type Tab = Cadastro | 'upload-nf'
const TABS: { key: Tab; label: string }[] = [
  { key: 'faturador', label: 'Faturador' },
  { key: 'etiqueta', label: 'Etiqueta' },
  { key: 'impressao', label: 'Impressão' },
  { key: 'upload-nf', label: 'Upload NF' },
]
const abasVisiveis = computed(() => TABS.filter(t => t.key === 'upload-nf' ? canViewUpload.value : canViewCadastros.value && !portalEstoque))
const abaEscolhida = ref<Tab>('faturador')
const tab = computed(() => abasVisiveis.value.find(t => t.key === abaEscolhida.value)?.key ?? abasVisiveis.value[0]?.key)

// ===========================================================================
// FATURADOR
// ===========================================================================
type Faturador = {
  id: string
  nome: string
  modo: string
  nf_cheia: boolean
  percentual: string | number | null
  sku_fonte: string | null
  nome_fonte: string | null
  ncm: string | null
  ncm_fonte: string | null
  observacao_duimp: boolean
  ads_power: string | null
  usuario: string | null
  has_senha: boolean
  observacao: string | null
  sort_order: number
}
type FatForm = {
  nome: string; modo: string; nf_cheia: boolean; percentual: string
  sku_fonte: string; nome_fonte: string; ncm: string; ncm_fonte: string
  observacao_duimp: boolean; ads_power: string
  usuario: string; senha: string; observacao: string; sort_order: string
}
function emptyFat(): FatForm {
  return { nome: '', modo: 'bling', nf_cheia: false, percentual: '', sku_fonte: '', nome_fonte: '', ncm: '', ncm_fonte: '', observacao_duimp: false, ads_power: '', usuario: '', senha: '', observacao: '', sort_order: '' }
}
const MODO_OPTIONS = [
  { value: 'bling', label: 'Bling (outra conta)' },
  { value: 'upseller', label: 'Upseller (serviço)' },
]
// De onde vem o NCM da nota ('' = padrão fixo). Quando é o da importação e o
// produto não tem NCM cadastrado, o padrão entra como reserva.
// M-278 (02/12/2026): "NCM do produto" ('produto') = a nota usa o NCM digitado em cada produto
// no Estoque (o padrão quando o produto não tem; services/nf_ncm). Nasce desligada (o faturador
// novo continua em "NCM padrão (fixo)") e só liga com o ok do contador: salvar a troca para ela
// pergunta antes. Opções em ordem A–Z.
// TRAVA (item 7 do pedido): a opção só entra na tela quando o NCM de cada linha chegar à nota (o
// robô da nota, equipe). Até lá fica false e a "NCM da nota" é a de hoje (as 2 opções, na ordem de
// hoje); o servidor já aceita 'produto' e, sem ninguém ligado, a nota sai igual. Quem já estiver em
// 'produto' (gravado por fora da tela) vê a própria escolha e pode voltar.
const NCM_PRODUTO_NA_TELA = false
const NCM_FONTE_PRODUTO = 'produto'
const NCM_FONTE_OPTIONS = [
  { value: NCM_FONTE_PRODUTO, label: 'NCM do produto' },
  { value: 'importacao', label: 'NCM do produto de importação' },
  { value: '', label: 'NCM padrão (fixo)' },
]
const NCM_FONTE_OPTIONS_HOJE = [
  { value: '', label: 'NCM padrão (fixo)' },
  { value: 'importacao', label: 'NCM do produto de importação' },
]
const ncmFonteOptions = computed(() =>
  NCM_PRODUTO_NA_TELA || fatEditing.value?.ncm_fonte === NCM_FONTE_PRODUTO ? NCM_FONTE_OPTIONS : NCM_FONTE_OPTIONS_HOJE)
// M-305 (02/12/2026): o texto embaixo da escolha "NCM do produto" (e o title da lista) é um só e
// fixo — não muda com a chave. Bloqueio do NCM = chave nf_exigir_ncm em "ativo" com 300 ou mais
// produtos com NCM (services/nf_falta_duimp_ncm); quem segura o pedido é a trava da M-302 no
// servidor, não esta tela. As outras duas opções seguem sem texto novo.
const NCM_PRODUTO_DICA = 'A nota usa o NCM digitado em cada produto no Estoque. Produto sem NCM: com o bloqueio do NCM ligado, o pedido não é faturado (fica bloqueado até cadastrar); com ele desligado, sai com o NCM padrão. Kit sem NCM próprio sai com o NCM padrão; com o bloqueio ligado, só se todas as peças tiverem NCM.'
const NCM_PRODUTO_PERGUNTA = 'Ligar o NCM do produto neste faturador? Confirme só com o ok do contador.'
// A pergunta aberta: o que fazer no "Ligar" (gravar). Cancelar fecha sem gravar.
const ncmPergunta = ref<null | (() => Promise<void>)>(null)
function ligaNcmDoProduto(antes: string | null | undefined, depois: string) {
  return depois === NCM_FONTE_PRODUTO && (antes || '') !== NCM_FONTE_PRODUTO
}
function ncmCancelar() { ncmPergunta.value = null }
async function ncmLigar() {
  const gravar = ncmPergunta.value
  ncmPergunta.value = null
  if (gravar) await gravar()
}
const SKU_FONTE_OPTIONS = [
  { value: '', label: '—' },
  { value: 'principal', label: 'SKU do produto (principal)' },
  { value: 'a001', label: 'a001' },
]
const NOME_FONTE_OPTIONS = [
  { value: '', label: '—' },
  { value: 'produto', label: 'Nome do produto (principal)' },
  { value: 'embalagem', label: 'embalagem' },
]

const faturadores = ref<Faturador[]>([])
const fatForm = ref<FatForm>(emptyFat())
const fatEditing = ref<Faturador | null>(null)
const fatShowNew = ref(false)
// Senha: campo mascarado sem acionar o gerenciador de senhas do navegador.
// senhaVisible alterna o disco; ao revelar uma senha JÁ salva busca o valor
// descriptografado no backend (a lista nunca devolve a senha por segurança).
const senhaVisible = ref(false)
const senhaRevealing = ref(false)

async function toggleSenha() {
  if (senhaVisible.value) { senhaVisible.value = false; return }
  if (canEdit.value && fatEditing.value?.has_senha && !fatForm.value.senha) {
    senhaRevealing.value = true
    try {
      const r = await api<{ senha: string }>(`/api/nf-cadastro/faturadores/${fatEditing.value.id}/senha`)
      fatForm.value.senha = r.senha || ''
    } catch (e: any) { saveErr.value = errCode(e); return }
    finally { senhaRevealing.value = false }
  }
  senhaVisible.value = true
}

function buildFatBody(f: FatForm) {
  return {
    nome: f.nome.trim(),
    modo: f.modo,
    nf_cheia: f.nf_cheia,
    percentual: f.percentual.trim() ? Number(f.percentual.replace(',', '.')) : null,
    sku_fonte: f.sku_fonte || null,
    nome_fonte: f.nome_fonte || null,
    ncm: f.ncm.trim() || null,
    ncm_fonte: f.ncm_fonte || null,
    observacao_duimp: f.observacao_duimp,
    ads_power: f.ads_power.trim() || null,
    usuario: f.usuario.trim() || null,
    observacao: f.observacao.trim() || null,
    sort_order: f.sort_order.trim() ? Number(f.sort_order) : 0,
  }
}
function openFatNew() { fatForm.value = emptyFat(); saveErr.value = null; senhaVisible.value = false; fatShowNew.value = true }
function openFatEdit(f: Faturador) {
  fatEditing.value = f
  senhaVisible.value = false
  fatForm.value = {
    nome: f.nome, modo: f.modo, nf_cheia: f.nf_cheia,
    percentual: f.percentual != null ? String(f.percentual) : '',
    sku_fonte: f.sku_fonte || '', nome_fonte: f.nome_fonte || '', ncm: f.ncm || '',
    ncm_fonte: f.ncm_fonte || '', observacao_duimp: !!f.observacao_duimp,
    ads_power: f.ads_power || '', usuario: f.usuario || '', senha: '',
    observacao: f.observacao || '', sort_order: String(f.sort_order ?? 0),
  }
  saveErr.value = null
}
async function createFat(confirmado = false) {
  if (!fatForm.value.nome.trim()) { saveErr.value = 'preencha o nome'; return }
  if (confirmado !== true && ligaNcmDoProduto('', fatForm.value.ncm_fonte)) { ncmPergunta.value = () => createFat(true); return }
  saving.value = true; saveErr.value = null
  try {
    const body: any = buildFatBody(fatForm.value)
    if (fatForm.value.senha) body.senha = fatForm.value.senha
    await api('/api/nf-cadastro/faturadores', { method: 'POST', body })
    fatShowNew.value = false; await loadFaturadores()
  } catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function saveFat(confirmado = false) {
  if (!fatEditing.value) return
  if (confirmado !== true && ligaNcmDoProduto(fatEditing.value.ncm_fonte, fatForm.value.ncm_fonte)) { ncmPergunta.value = () => saveFat(true); return }
  saving.value = true; saveErr.value = null
  try {
    const body: any = buildFatBody(fatForm.value)
    if (fatForm.value.senha) body.senha = fatForm.value.senha
    await api(`/api/nf-cadastro/faturadores/${fatEditing.value.id}`, { method: 'PATCH', body })
    fatEditing.value = null; await loadFaturadores()
  } catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function loadFaturadores() {
  loading.value = true; error.value = null
  try { faturadores.value = await api<Faturador[]>('/api/nf-cadastro/faturadores') }
  catch (e: any) { error.value = errCode(e) } finally { loading.value = false }
}
const sortedFaturadores = computed(() =>
  [...faturadores.value].sort((a, b) =>
    a.sort_order !== b.sort_order ? a.sort_order - b.sort_order
      : (a.nome || '').localeCompare(b.nome || '', 'pt-BR', { sensitivity: 'base', numeric: true })),
)
function fmtPercentual(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return `${n.toLocaleString('pt-BR', { maximumFractionDigits: 3 })}%`
}
function modoLabel(m: string) { return MODO_OPTIONS.find((o) => o.value === m)?.label || m }

// ===========================================================================
// ETIQUETA
// ===========================================================================
type Etiqueta = {
  id: string; plataforma: string; modo: string | null; ads_power: string | null
  observacao: string | null; sort_order: number
}
type EtqForm = { plataforma: string; modo: string; ads_power: string; observacao: string; sort_order: string }
function emptyEtq(): EtqForm { return { plataforma: '', modo: '', ads_power: '', observacao: '', sort_order: '' } }
const ETQ_MODO_OPTIONS = [
  { value: '', label: '— (sem regra ainda)' },
  { value: 'amazon', label: 'Amazon (site + agenda)' },
  { value: 'upseller', label: 'Upseller' },
]
const etiquetas = ref<Etiqueta[]>([])
const etqForm = ref<EtqForm>(emptyEtq())
const etqEditing = ref<Etiqueta | null>(null)
const etqShowNew = ref(false)

// M-772: a Plataforma da etiqueta é uma das de Cadastros › Plataformas e grava o código (ml,
// shopee…). A etiqueta antiga (texto livre) vale pelo código, pelo Nome ou pelo apelido
// ("Mercado Livre"), sem diferenciar maiúsculas; se não bate, o texto gravado continua aparecendo.
// Nada é migrado: o texto antigo só vira código quando alguém salva.
const plataformas = usePlataformas()
function plataformaDaEtiqueta(texto: string | null | undefined): string | null {
  const t = String(texto ?? '').trim()
  if (!t) return null
  const lista = plataformas.lista()
  const codigo = codigoDaPlataforma(t)
  const nome = t.toLocaleLowerCase('pt-BR')
  const achada = lista.find((p) => p.codigo === codigo)
    ?? lista.find((p) => p.nome.trim().toLocaleLowerCase('pt-BR') === nome)
  return achada?.codigo ?? null
}
// O que a lista mostra: o Nome do cadastro; o texto gravado quando não bate.
function nomeDaEtiqueta(texto: string | null | undefined): string {
  const codigo = plataformaDaEtiqueta(texto)
  return codigo ? plataformas.nome(codigo) : String(texto ?? '')
}
// As opções do campo: as do cadastro em A–Z pelo Nome (como o + Incluir da Contas); a etiqueta
// aberta com texto que não bate ganha a opção extra com o texto dela, para não sumir.
const etqPlataformaOpcoes = computed(() => {
  const opcoes = plataformas.lista()
    .map((p) => ({ value: p.codigo, label: p.nome }))
    .sort((a, b) => a.label.localeCompare(b.label, 'pt-BR'))
  const antiga = etqEditing.value?.plataforma?.trim() || ''
  if (antiga && !plataformaDaEtiqueta(antiga) && !opcoes.some((o) => o.value === antiga)) {
    opcoes.push({ value: antiga, label: antiga })
  }
  return opcoes
})

function buildEtqBody(f: EtqForm) {
  return {
    plataforma: f.plataforma.trim(),
    modo: f.modo || null,
    ads_power: f.ads_power.trim() || null,
    observacao: f.observacao.trim() || null,
    sort_order: f.sort_order.trim() ? Number(f.sort_order) : 0,
  }
}
function openEtqNew() { etqForm.value = emptyEtq(); saveErr.value = null; etqShowNew.value = true }
function openEtqEdit(e: Etiqueta) {
  etqEditing.value = e
  etqForm.value = { plataforma: plataformaDaEtiqueta(e.plataforma) ?? (e.plataforma || '').trim(), modo: e.modo || '', ads_power: e.ads_power || '', observacao: e.observacao || '', sort_order: String(e.sort_order ?? 0) }
  saveErr.value = null
}
async function createEtq() {
  if (!etqForm.value.plataforma.trim()) { saveErr.value = 'preencha a plataforma'; return }
  saving.value = true; saveErr.value = null
  try { await api('/api/nf-cadastro/etiquetas', { method: 'POST', body: buildEtqBody(etqForm.value) }); etqShowNew.value = false; await loadEtiquetas() }
  catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function saveEtq() {
  if (!etqEditing.value) return
  saving.value = true; saveErr.value = null
  try { await api(`/api/nf-cadastro/etiquetas/${etqEditing.value.id}`, { method: 'PATCH', body: buildEtqBody(etqForm.value) }); etqEditing.value = null; await loadEtiquetas() }
  catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function loadEtiquetas() {
  loading.value = true; error.value = null
  try { etiquetas.value = await api<Etiqueta[]>('/api/nf-cadastro/etiquetas') }
  catch (e: any) { error.value = errCode(e) } finally { loading.value = false }
}
const sortedEtiquetas = computed(() =>
  [...etiquetas.value].sort((a, b) =>
    a.sort_order !== b.sort_order ? a.sort_order - b.sort_order
      : nomeDaEtiqueta(a.plataforma).localeCompare(nomeDaEtiqueta(b.plataforma), 'pt-BR', { sensitivity: 'base', numeric: true })),
)
function etqModoLabel(m: string | null) { return ETQ_MODO_OPTIONS.find((o) => o.value === (m || ''))?.label || m || '—' }

// ===========================================================================
// IMPRESSÃO
// ===========================================================================
type Impressao = {
  id: string; tipo: string; observacao: string | null; visualizacao: string | null
  usa_etiqueta: boolean; usa_declaracao: boolean; usa_nota: boolean; sort_order: number
}
type ImpForm = {
  tipo: string; observacao: string; visualizacao: string
  usa_etiqueta: boolean; usa_declaracao: boolean; usa_nota: boolean; sort_order: string
}
function emptyImp(): ImpForm { return { tipo: '', observacao: '', visualizacao: '', usa_etiqueta: false, usa_declaracao: false, usa_nota: false, sort_order: '' } }
const impressoes = ref<Impressao[]>([])
const impForm = ref<ImpForm>(emptyImp())
const impEditing = ref<Impressao | null>(null)
const impShowNew = ref(false)

function buildImpBody(f: ImpForm) {
  return {
    tipo: f.tipo.trim(),
    observacao: f.observacao.trim() || null,
    visualizacao: f.visualizacao.trim() || null,
    usa_etiqueta: f.usa_etiqueta,
    usa_declaracao: f.usa_declaracao,
    usa_nota: f.usa_nota,
    sort_order: f.sort_order.trim() ? Number(f.sort_order) : 0,
  }
}
function openImpNew() { impForm.value = emptyImp(); saveErr.value = null; impShowNew.value = true }
function openImpEdit(i: Impressao) {
  impEditing.value = i
  impForm.value = { tipo: i.tipo, observacao: i.observacao || '', visualizacao: i.visualizacao || '', usa_etiqueta: i.usa_etiqueta, usa_declaracao: i.usa_declaracao, usa_nota: i.usa_nota, sort_order: String(i.sort_order ?? 0) }
  saveErr.value = null
}
async function createImp() {
  if (!impForm.value.tipo.trim()) { saveErr.value = 'preencha o tipo'; return }
  saving.value = true; saveErr.value = null
  try { await api('/api/nf-cadastro/impressoes', { method: 'POST', body: buildImpBody(impForm.value) }); impShowNew.value = false; await loadImpressoes() }
  catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function saveImp() {
  if (!impEditing.value) return
  saving.value = true; saveErr.value = null
  try { await api(`/api/nf-cadastro/impressoes/${impEditing.value.id}`, { method: 'PATCH', body: buildImpBody(impForm.value) }); impEditing.value = null; await loadImpressoes() }
  catch (e: any) { saveErr.value = errCode(e) } finally { saving.value = false }
}
async function loadImpressoes() {
  loading.value = true; error.value = null
  try { impressoes.value = await api<Impressao[]>('/api/nf-cadastro/impressoes') }
  catch (e: any) { error.value = errCode(e) } finally { loading.value = false }
}
const sortedImpressoes = computed(() =>
  [...impressoes.value].sort((a, b) =>
    a.sort_order !== b.sort_order ? a.sort_order - b.sort_order
      : (a.tipo || '').localeCompare(b.tipo || '', 'pt-BR', { sensitivity: 'base', numeric: true })),
)

// A mesma ordem governa as colunas da tabela, os campos dos cartões e o menu Layout.
type ColunaCadastro<T> = {
  chave: string
  rotulo: string
  texto: (registro: T) => string
  esquerda?: boolean
  dica?: string
  dicaCelula?: (registro: T) => string | undefined
}
function useLayoutCadastro<T>(aba: Cadastro, colunas: ColunaCadastro<T>[]) {
  const prefixo = `nfCadastro.${aba}`
  const ordem = useOrdemColunas(colunas, { chave: `${prefixo}.colunasOrdem` })
  const chaveOcultas = `${prefixo}.colunasOcultas`
  const ocultas = ref<string[]>([])
  onMounted(() => {
    try {
      const salvas = (localStorage.getItem(chaveOcultas) ?? '').split(',')
      ocultas.value = colunas.filter(c => salvas.includes(c.chave)).map(c => c.chave)
    } catch { /* sem armazenamento, usa o layout desta visita */ }
    watch(ocultas, valor => {
      try { localStorage.setItem(chaveOcultas, valor.join(',')) } catch { /* só nesta visita */ }
    })
  })
  function mostrar(chave: string, visivel: boolean) {
    ocultas.value = visivel ? ocultas.value.filter(c => c !== chave) : [...ocultas.value, chave]
  }
  function marcarTodas(visivel: boolean) {
    ocultas.value = visivel ? [] : colunas.map(c => c.chave)
  }
  const visiveis = computed(() => ordem.lista.value.filter(c => !ocultas.value.includes(c.chave)))
  return reactive({ ...ordem, ocultas, visiveis, mostrar, marcarTodas })
}

function ncmNaLista(f: Faturador) {
  const sufixo = f.ncm ? ` (${f.ncm})` : ''
  if (f.ncm_fonte === 'importacao') return `produto importação${sufixo}`
  if (f.ncm_fonte === NCM_FONTE_PRODUTO) return `produto${sufixo}`
  return f.ncm || '—'
}
const layoutFat = useLayoutCadastro<Faturador>('faturador', [
  { chave: 'nome', rotulo: 'Nome', esquerda: true, texto: f => f.nome },
  { chave: 'modo', rotulo: 'Modo', texto: f => modoLabel(f.modo) },
  { chave: 'nf_cheia', rotulo: 'NF cheia', texto: f => f.nf_cheia ? 'Sim' : '—' },
  { chave: 'observacao_duimp', rotulo: 'Obs DUIMP', dica: 'Sim = a nota leva o número da DUIMP cadastrado em Compras para o produto', texto: f => f.observacao_duimp ? 'Sim' : '—' },
  { chave: 'percentual', rotulo: '%', texto: f => fmtPercentual(f.percentual) },
  { chave: 'sku_fonte', rotulo: 'SKU', texto: f => f.sku_fonte || '—' },
  { chave: 'nome_fonte', rotulo: 'Nome produto', texto: f => f.nome_fonte || '—' },
  { chave: 'ncm', rotulo: 'NCM', texto: ncmNaLista, dicaCelula: f => f.ncm_fonte === 'importacao' ? 'NCM do produto de importação; padrão como reserva' : f.ncm_fonte === NCM_FONTE_PRODUTO ? NCM_PRODUTO_DICA : undefined },
  { chave: 'ads_power', rotulo: 'AdsPower', texto: f => f.ads_power || '—' },
  { chave: 'usuario', rotulo: 'Usuário', texto: f => f.usuario || '—' },
  { chave: 'has_senha', rotulo: 'Senha', texto: () => '—' },
])
const layoutEtq = useLayoutCadastro<Etiqueta>('etiqueta', [
  { chave: 'plataforma', rotulo: 'Plataforma', esquerda: true, texto: e => nomeDaEtiqueta(e.plataforma) },
  { chave: 'modo', rotulo: 'Regra', texto: e => etqModoLabel(e.modo) },
  { chave: 'ads_power', rotulo: 'AdsPower', texto: e => e.ads_power || '—' },
  { chave: 'observacao', rotulo: 'Observação', esquerda: true, texto: e => e.observacao || '—' },
])
const layoutImp = useLayoutCadastro<Impressao>('impressao', [
  { chave: 'tipo', rotulo: 'Tipo', esquerda: true, texto: i => i.tipo },
  { chave: 'usa_etiqueta', rotulo: 'Etiqueta', texto: i => i.usa_etiqueta ? 'x' : '—' },
  { chave: 'usa_declaracao', rotulo: 'Declaração', texto: i => i.usa_declaracao ? 'x' : '—' },
  { chave: 'usa_nota', rotulo: 'Nota', texto: i => i.usa_nota ? 'x' : '—' },
  { chave: 'visualizacao', rotulo: 'Visualização', texto: i => i.visualizacao || '—' },
  { chave: 'observacao', rotulo: 'Regra', esquerda: true, texto: i => i.observacao || '—' },
])
const layouts = { faturador: layoutFat, etiqueta: layoutEtq, impressao: layoutImp }
const layout = computed(() => tab.value && tab.value !== 'upload-nf' ? layouts[tab.value] : undefined)

// ===========================================================================
// Shared
// ===========================================================================
const loading = ref(false)
const error = ref<string | null>(null)
const saving = ref(false)
const saveErr = ref<string | null>(null)
function errCode(e: any) { return e?.data?.detail?.code || e?.message || 'erro' }

async function loadCurrent() {
  if (tab.value === 'faturador') return loadFaturadores()
  if (tab.value === 'etiqueta') return loadEtiquetas()
  if (tab.value === 'impressao') return loadImpressoes()
}

// ===========================================================================
// M-571: seleção e excluir vários (a peça da M-550), uma por sub-aba
// ===========================================================================
// O aviso da janela (do pedido do dono, letra por letra).
const AVISO_EMISSAO = 'Atenção: a exclusão pode afetar a emissão de notas e etiquetas das contas que usam este item.'
const URL_LOTE = '/api/nf-cadastro/excluir-varios'
// A pergunta do "remover" de hoje, copiada ("Remover este faturador?"); com várias, no plural.
const perguntaFat = (n: number) => (n === 1 ? 'Remover este faturador?' : `Remover estes ${numeroLote(n)} faturadores?`)
const perguntaEtq = (n: number) => (n === 1 ? 'Remover esta etiqueta?' : `Remover estas ${numeroLote(n)} etiquetas?`)
const perguntaImp = (n: number) => (n === 1 ? 'Remover esta impressão?' : `Remover estas ${numeroLote(n)} impressões?`)

const loteFat = rotaDeLote<Faturador>({ api, url: URL_LOTE, idDe: (f) => f.id, corpo: () => ({ tipo: 'faturador' }) })
const selFat = useSelecaoLote<Faturador>({
  itens: sortedFaturadores,
  idDe: (f) => f.id,
  nomeDe: (f) => f.nome,
  singular: 'faturador',
  plural: 'faturadores',
  genero: 'o', // "8 faturadores · 0 selecionados", "2 excluídos"
  limparAo: [tab],
  excluir: { pode: canDelete, lote: loteFat.lote, frase: (l) => perguntaFat(l.length) },
  aoTerminar: () => loadFaturadores(),
})
const loteEtq = rotaDeLote<Etiqueta>({ api, url: URL_LOTE, idDe: (e) => e.id, corpo: () => ({ tipo: 'etiqueta' }) })
const selEtq = useSelecaoLote<Etiqueta>({
  itens: sortedEtiquetas,
  idDe: (e) => e.id,
  nomeDe: (e) => nomeDaEtiqueta(e.plataforma),
  singular: 'etiqueta',
  plural: 'etiquetas',
  genero: 'a', // "8 etiquetas · 0 selecionadas", "2 excluídas"
  limparAo: [tab],
  excluir: { pode: canDelete, lote: loteEtq.lote, frase: (l) => perguntaEtq(l.length) },
  aoTerminar: () => loadEtiquetas(),
})
const loteImp = rotaDeLote<Impressao>({ api, url: URL_LOTE, idDe: (i) => i.id, corpo: () => ({ tipo: 'impressao' }) })
const selImp = useSelecaoLote<Impressao>({
  itens: sortedImpressoes,
  idDe: (i) => i.id,
  nomeDe: (i) => i.tipo,
  singular: 'impressão',
  plural: 'impressões',
  genero: 'a', // "4 impressões · 0 selecionadas", "2 excluídas"
  limparAo: [tab],
  excluir: { pode: canDelete, lote: loteImp.lote, frase: (l) => perguntaImp(l.length) },
  aoTerminar: () => loadImpressoes(),
})
// A peça da sub-aba aberta (a barra e o aviso do fim).
const selecao = computed(() => (tab.value === 'faturador' ? selFat : tab.value === 'etiqueta' ? selEtq : selImp))

// + Incluir: a janela do criar de hoje da sub-aba aberta.
function incluir() {
  if (tab.value === 'faturador') return openFatNew()
  if (tab.value === 'etiqueta') return openEtqNew()
  return openImpNew()
}
// O recarregar de hoje; agora também limpa a seleção da sub-aba.
async function recarregar() {
  selecao.value.limpar()
  await loadCurrent()
}

// Trocar de sub-aba relê a lista dela (a seleção já limpa pela peça) e fecha o aviso do fim.
watch(tab, () => {
  for (const s of [selFat, selEtq, selImp]) s.fecharResultado()
  void loadCurrent()
})
await loadCurrent()
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Faturador</h1>
    <RouteTabs v-if="!portalEstoque" :tabs="TABS_NF" />
    <div class="abas-padrao">
      <button
        v-for="t in abasVisiveis"
        :key="t.key"
        class="aba-padrao"
        :class="{ 'aba-ativa': tab === t.key }"
        @click="abaEscolhida = t.key"
      >
        {{ t.label }}
      </button>
    </div>

    <div v-if="layout" class="flex flex-wrap items-center gap-2">
      <PopoverRoot :key="tab">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout" title="Escolher e ordenar as colunas">
            Layout <ChevronDown class="ml-1 size-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-layout
            class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg">
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="layout.marcarTodas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="layout.marcarTodas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="layout.original()">Ordem original</button>
            </div>
            <div class="border-t pt-1">
              <div v-for="c in layout.lista" :key="c.chave" :data-ordem-item="c.chave" :class="layout.classe(c.chave)" :style="layout.estilo(c.chave)">
                <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" @pointerdown="layout.pegar(c.chave, $event)">
                  <span class="ordem-alca" :title="layout.dica" aria-hidden="true"></span>
                  <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="!layout.ocultas.includes(c.chave)" @change="layout.mostrar(c.chave, ($event.target as HTMLInputElement).checked)" />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <Button size="sm" variant="ghost" :disabled="loading" data-acao="recarregar" @click="recarregar">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="incluir">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <SelecaoLoteBarra :selecao="selecao">
        <template #janela>
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            data-aviso="emissao"
          >{{ AVISO_EMISSAO }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="layout && error" class="text-sm text-red-500">erro: {{ error }}</div>

    <!-- M-571: o fim da lixeira — "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado v-if="layout" :selecao="selecao" />

    <!-- ==================== FATURADOR ==================== -->
    <div v-if="tab === 'faturador'" class="space-y-3">
      <!-- M-571: o "Novo faturador" saiu daqui (é o + Incluir da barra). -->
      <p class="text-sm text-muted-foreground">
        Emissores de NF. Cada linha é um tipo (bling avulso, exclusivo, upseller…). Lista aberta —
        a regra de emissão é programada depois.
      </p>

      <!-- M-241 (02/12/2026): as três tabelas (Faturador, Etiqueta, Impressão) no padrão do tema
           (.tabela-padrao, globals.css): cabeçalho e linha com o mouse na cor do tema, células
           brancas 12px/400 pretas na letra do sistema (% e NCM sem mono), tudo no centro e à
           esquerda só a 1ª coluna e a Observação (texto comprido), sem linha vertical; uma
           moldura só, a de fora (0,75px, raio 4px). Saíram a grade da table, o fundo, o hover, o
           negrito, o cinza e o alinhamento próprios, que venciam os comuns.
           M-571: na frente, a caixinha de seleção (cabeçalho vazio; o clique nela só marca); a
           1ª coluna de dados (Nome, Plataforma, Tipo) continua à esquerda com text-left. -->
      <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
        <table class="tabela-padrao w-full text-sm min-w-[900px] border-collapse">
          <thead>
            <tr class="whitespace-nowrap">
              <th class="px-2 py-2 w-8" aria-label="Seleção"></th>
              <th v-for="c in layoutFat.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }" :title="c.dica" v-bind="layoutFat.cabecalho(c.chave)">{{ c.rotulo }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in sortedFaturadores" :key="f.id" class="cursor-pointer" @click="openFatEdit(f)">
              <td class="px-2 py-2 text-center" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selFat" :item="f" />
              </td>
              <td v-for="c in layoutFat.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }" :title="c.dicaCelula?.(f)">
                <Lock v-if="c.chave === 'has_senha' && f.has_senha" class="size-4 inline text-emerald-500" aria-label="Senha cadastrada" />
                <template v-else>{{ c.texto(f) }}</template>
              </td>
            </tr>
            <tr v-if="!loading && faturadores.length === 0">
              <td :colspan="layoutFat.visiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">nenhum faturador</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="md:hidden space-y-2">
        <div v-for="f in sortedFaturadores" :key="f.id" class="border rounded-md p-3 space-y-2 hover:bg-muted/20 cursor-pointer" @click="openFatEdit(f)">
          <div class="flex items-start gap-2">
            <SelecaoLoteCaixa :selecao="selFat" :item="f" class="mt-0.5" />
            <div class="grid flex-1 min-w-0 grid-cols-2 gap-x-3 gap-y-1 text-xs">
              <div v-for="c in layoutFat.visiveis" :key="c.chave" class="break-words">
                <span class="mr-1 text-muted-foreground">{{ c.rotulo }}:</span>
                <Lock v-if="c.chave === 'has_senha' && f.has_senha" class="size-4 inline text-emerald-500" aria-label="Senha cadastrada" />
                <template v-else>{{ c.texto(f) }}</template>
              </div>
            </div>
          </div>
        </div>
        <div v-if="!loading && faturadores.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">nenhum faturador</div>
      </div>
    </div>

    <!-- ==================== ETIQUETA ==================== -->
    <div v-else-if="tab === 'etiqueta'" class="space-y-3">
      <!-- M-571: o "Nova etiqueta" saiu daqui (é o + Incluir da barra). -->
      <p class="text-sm text-muted-foreground">
        Onde a NF já emitida é inserida na plataforma p/ liberar a etiqueta. Só a Amazon tem regra
        própria (site + agenda); o resto vai pelo Upseller.
      </p>

      <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
        <table class="tabela-padrao w-full text-sm min-w-[600px] border-collapse">
          <thead>
            <tr class="whitespace-nowrap">
              <th class="px-2 py-2 w-8" aria-label="Seleção"></th>
              <th v-for="c in layoutEtq.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }" :title="c.dica" v-bind="layoutEtq.cabecalho(c.chave)">{{ c.rotulo }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="e in sortedEtiquetas" :key="e.id" class="cursor-pointer" @click="openEtqEdit(e)">
              <td class="px-2 py-2 text-center" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selEtq" :item="e" />
              </td>
              <td v-for="c in layoutEtq.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }">
                {{ c.texto(e) }}
              </td>
            </tr>
            <tr v-if="!loading && etiquetas.length === 0">
              <td :colspan="layoutEtq.visiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">nenhuma etiqueta</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="md:hidden space-y-2">
        <div v-for="e in sortedEtiquetas" :key="e.id" class="border rounded-md p-3 space-y-1 hover:bg-muted/20 cursor-pointer" @click="openEtqEdit(e)">
          <div class="flex items-start gap-2">
            <SelecaoLoteCaixa :selecao="selEtq" :item="e" class="mt-0.5" />
            <div class="grid flex-1 min-w-0 grid-cols-2 gap-x-3 gap-y-1 text-xs">
              <div v-for="c in layoutEtq.visiveis" :key="c.chave" class="break-words">
                <span class="mr-1 text-muted-foreground">{{ c.rotulo }}:</span>
                {{ c.texto(e) }}
              </div>
            </div>
          </div>
        </div>
        <div v-if="!loading && etiquetas.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">nenhuma etiqueta</div>
      </div>
    </div>

    <!-- ==================== IMPRESSÃO ==================== -->
    <div v-else-if="tab === 'impressao'" class="space-y-3">
      <!-- M-571: o "Nova impressão" saiu daqui (é o + Incluir da barra). -->
      <p class="text-sm text-muted-foreground">
        Como a etiqueta é impressa depois da NF. Tipos: agência (etiqueta+declaração), correios
        (etiqueta+NF), próprio (Melhor Envio, só Amazon) e flex (lido de cada pedido). Uma conta
        pode ter mais de um: o principal, que o robô da NF usa, e os adicionais, marcados em
        Cadastros › Contas, na coluna Impressão.
      </p>

      <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
        <table class="tabela-padrao w-full text-sm min-w-[720px] border-collapse">
          <thead>
            <tr class="whitespace-nowrap">
              <th class="px-2 py-2 w-8" aria-label="Seleção"></th>
              <th v-for="c in layoutImp.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }" :title="c.dica" v-bind="layoutImp.cabecalho(c.chave)">{{ c.rotulo }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="i in sortedImpressoes" :key="i.id" class="cursor-pointer" @click="openImpEdit(i)">
              <td class="px-2 py-2 text-center" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selImp" :item="i" />
              </td>
              <td v-for="c in layoutImp.visiveis" :key="c.chave" class="px-3 py-2" :class="{ 'text-left': c.esquerda }">
                {{ c.texto(i) }}
              </td>
            </tr>
            <tr v-if="!loading && impressoes.length === 0">
              <td :colspan="layoutImp.visiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">nenhuma impressão</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="md:hidden space-y-2">
        <div v-for="i in sortedImpressoes" :key="i.id" class="border rounded-md p-3 space-y-1 hover:bg-muted/20 cursor-pointer" @click="openImpEdit(i)">
          <div class="flex items-start gap-2">
            <SelecaoLoteCaixa :selecao="selImp" :item="i" class="mt-0.5" />
            <div class="grid flex-1 min-w-0 grid-cols-2 gap-x-3 gap-y-1 text-xs">
              <div v-for="c in layoutImp.visiveis" :key="c.chave" class="break-words">
                <span class="mr-1 text-muted-foreground">{{ c.rotulo }}:</span>
                {{ c.texto(i) }}
              </div>
            </div>
          </div>
        </div>
        <div v-if="!loading && impressoes.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">nenhuma impressão</div>
      </div>
    </div>

    <KeepAlive v-if="canViewUpload">
      <FaturadorUploadNf v-if="tab === 'upload-nf'" />
    </KeepAlive>

    <!-- ==================== FATURADOR modals ==================== -->
    <div v-if="fatShowNew || fatEditing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="fatShowNew = false; fatEditing = null">
      <div class="bg-background border rounded-lg w-full max-w-lg p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ fatEditing ? 'Editar faturador' : 'Novo faturador' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="fatShowNew = false; fatEditing = null"><X class="size-4" /></Button>
        </div>
        <div class="space-y-3">
          <div><Label>Nome *</Label><Input v-model="fatForm.nome" placeholder="ex: Bling Avulso" /></div>
          <div class="grid grid-cols-2 gap-3">
            <div><Label>Modo</Label>
              <select v-model="fatForm.modo" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
                <option v-for="o in MODO_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </div>
            <div><Label>Percentual (%)</Label><Input v-model="fatForm.percentual" inputmode="decimal" placeholder="ex: 2 ou 0,1" /></div>
          </div>
          <label class="flex items-center gap-2 text-sm"><input v-model="fatForm.nf_cheia" type="checkbox" class="size-4" /> NF cheia (valor integral)</label>
          <label class="flex items-center gap-2 text-sm"><input v-model="fatForm.observacao_duimp" type="checkbox" class="size-4" /> Observação DUIMP (a nota leva o número da DUIMP cadastrado em Compras para o produto)</label>
          <div class="grid grid-cols-2 gap-3">
            <div><Label>SKU</Label>
              <select v-model="fatForm.sku_fonte" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
                <option v-for="o in SKU_FONTE_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </div>
            <div><Label>Nome do produto</Label>
              <select v-model="fatForm.nome_fonte" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
                <option v-for="o in NOME_FONTE_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </div>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div><Label>NCM padrão</Label><Input v-model="fatForm.ncm" placeholder="ex: 4202.12.10" /></div>
            <div><Label>NCM da nota</Label>
              <select v-model="fatForm.ncm_fonte" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
                <option v-for="o in ncmFonteOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </div>
          </div>
          <p v-if="fatForm.ncm_fonte === 'importacao'" class="text-xs text-muted-foreground -mt-1">
            usa o NCM cadastrado em Compras para o produto; se o produto não tiver NCM, entra o NCM padrão como reserva
          </p>
          <p v-else-if="fatForm.ncm_fonte === NCM_FONTE_PRODUTO" class="text-xs text-muted-foreground -mt-1" data-ncm-produto-dica>
            {{ NCM_PRODUTO_DICA }}
          </p>
          <div class="grid grid-cols-2 gap-3">
            <div><Label>AdsPower</Label><Input v-model="fatForm.ads_power" placeholder="perfil AdsPower" /></div>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div><Label>Usuário</Label><Input v-model="fatForm.usuario" autocomplete="off" /></div>
            <div><Label>Senha {{ fatEditing?.has_senha ? '(salva)' : '' }}</Label>
              <div class="relative">
                <Input
                  v-model="fatForm.senha"
                  type="text"
                  autocomplete="off"
                  data-1p-ignore
                  data-lpignore="true"
                  data-form-type="other"
                  name="nf-faturador-secret"
                  class="pr-9"
                  :style="senhaVisible ? undefined : { WebkitTextSecurity: 'disc' }"
                  :placeholder="fatEditing ? 'branco = manter' : ''"
                />
                <button
                  type="button"
                  class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground disabled:opacity-50"
                  :disabled="senhaRevealing"
                  :title="senhaVisible ? 'ocultar' : 'ver senha salva'"
                  @click="toggleSenha"
                >
                  <EyeOff v-if="senhaVisible" class="size-4" />
                  <Eye v-else class="size-4" />
                </button>
              </div>
            </div>
          </div>
          <div><Label>Observação</Label><textarea v-model="fatForm.observacao" rows="2" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y" /></div>
          <div><Label>Ordem</Label><Input v-model="fatForm.sort_order" inputmode="numeric" placeholder="0" /></div>
        </div>
        <div v-if="saveErr" class="text-sm text-red-500">erro: {{ saveErr }}</div>
        <!-- M-571: o "remover" saiu daqui (excluir só pela lixeira da barra). -->
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="fatShowNew = false; fatEditing = null">{{ canEdit ? 'cancelar' : 'fechar' }}</Button>
          <Button v-if="canEdit" :disabled="saving" @click="fatEditing ? saveFat() : createFat()">{{ saving ? 'salvando…' : (fatEditing ? 'Salvar' : 'Criar') }}</Button>
        </div>
      </div>
    </div>

    <!-- M-278: salvar a troca para "NCM do produto" pergunta antes (Cancelar não grava). -->
    <div v-if="ncmPergunta" class="fixed inset-0 bg-black/60 flex items-center justify-center z-[60] p-4" data-ncm-produto-pergunta @click.self="ncmCancelar">
      <div class="bg-background border rounded-lg w-full max-w-sm p-5 space-y-4" role="alertdialog" aria-modal="true">
        <p class="text-sm">{{ NCM_PRODUTO_PERGUNTA }}</p>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" data-ncm-produto-cancelar @click="ncmCancelar">Cancelar</Button>
          <Button data-ncm-produto-ligar @click="ncmLigar">Ligar</Button>
        </div>
      </div>
    </div>

    <!-- ==================== ETIQUETA modals ==================== -->
    <div v-if="etqShowNew || etqEditing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="etqShowNew = false; etqEditing = null">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ etqEditing ? 'Editar etiqueta' : 'Nova etiqueta' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="etqShowNew = false; etqEditing = null"><X class="size-4" /></Button>
        </div>
        <div class="space-y-3">
          <div><Label>Plataforma *</Label>
            <!-- M-772: a lista de Cadastros › Plataformas (grava o código). -->
            <select v-model="etqForm.plataforma" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" data-etq-plataforma>
              <option value="" disabled>Escolha a plataforma</option>
              <option v-for="o in etqPlataformaOpcoes" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
          </div>
          <div><Label>Regra</Label>
            <select v-model="etqForm.modo" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
              <option v-for="o in ETQ_MODO_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
          </div>
          <div><Label>AdsPower</Label><Input v-model="etqForm.ads_power" placeholder="usado no modo Amazon" /></div>
          <div><Label>Observação</Label><textarea v-model="etqForm.observacao" rows="2" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y" /></div>
          <div><Label>Ordem</Label><Input v-model="etqForm.sort_order" inputmode="numeric" placeholder="0" /></div>
        </div>
        <div v-if="saveErr" class="text-sm text-red-500">erro: {{ saveErr }}</div>
        <!-- M-571: o "remover" saiu daqui (excluir só pela lixeira da barra). -->
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="etqShowNew = false; etqEditing = null">{{ canEdit ? 'cancelar' : 'fechar' }}</Button>
          <Button v-if="canEdit" :disabled="saving" @click="etqEditing ? saveEtq() : createEtq()">{{ saving ? 'salvando…' : (etqEditing ? 'Salvar' : 'Criar') }}</Button>
        </div>
      </div>
    </div>

    <!-- ==================== IMPRESSÃO modals ==================== -->
    <div v-if="impShowNew || impEditing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="impShowNew = false; impEditing = null">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ impEditing ? 'Editar impressão' : 'Nova impressão' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="impShowNew = false; impEditing = null"><X class="size-4" /></Button>
        </div>
        <div class="space-y-3">
          <div><Label>Tipo *</Label><Input v-model="impForm.tipo" placeholder="ex: agencia, correios, proprio, flex" /></div>
          <div class="flex flex-wrap gap-4">
            <label class="flex items-center gap-2 text-sm"><input v-model="impForm.usa_etiqueta" type="checkbox" class="size-4" /> Etiqueta</label>
            <label class="flex items-center gap-2 text-sm"><input v-model="impForm.usa_declaracao" type="checkbox" class="size-4" /> Declaração</label>
            <label class="flex items-center gap-2 text-sm"><input v-model="impForm.usa_nota" type="checkbox" class="size-4" /> Nota</label>
          </div>
          <div><Label>Visualização</Label><textarea v-model="impForm.visualizacao" rows="3" placeholder="ex: trocar remetente = destinatário; apagar nº NF, cód. barras, chave; apagar marketplace" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y" /></div>
          <div><Label>Regra</Label><textarea v-model="impForm.observacao" rows="2" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y" /></div>
          <div><Label>Ordem</Label><Input v-model="impForm.sort_order" inputmode="numeric" placeholder="0" /></div>
        </div>
        <div v-if="saveErr" class="text-sm text-red-500">erro: {{ saveErr }}</div>
        <!-- M-571: o "remover" saiu daqui (excluir só pela lixeira da barra). -->
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="impShowNew = false; impEditing = null">{{ canEdit ? 'cancelar' : 'fechar' }}</Button>
          <Button v-if="canEdit" :disabled="saving" @click="impEditing ? saveImp() : createImp()">{{ saving ? 'salvando…' : (impEditing ? 'Salvar' : 'Criar') }}</Button>
        </div>
      </div>
    </div>

  </div>
</template>
