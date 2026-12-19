<script setup lang="ts">
import { ref, reactive, computed, watch } from 'vue'
import { ArrowLeft, Save, Trash2, Plus, Unlink } from 'lucide-vue-next'
import {
  MARKETPLACES,
  MARKETPLACE_LABELS,
  type Marketplace,
  type StoreStatus,
} from '~/composables/useMarketplaces'
import { PCT_EMPRESA_DICA, lerPctEmpresa, pctParaCampo } from '~/lib/percentualEmpresa'

definePageMeta({ middleware: ['permission'], permission: { resource: 'empresa', action: 'view' } })

type StoreOut = {
  id: string
  company_id: string
  marketplace: string
  apelido_override: string | null
  status: StoreStatus
  integration_id: string | null
  bling_store_id: number | null
  notes: string | null
  created_at: string
  updated_at: string
}

type CompanyDetail = {
  id: string
  razao_social: string
  apelido: string
  responsavel_id: string | null
  uf: string | null
  cnpj: string | null
  inscricao_estadual: string | null
  site_url: string | null
  operacao: string | null
  contabilidade: string | null
  // % padrão das notas de serviço de percentual ("0.5000" = 0,5%).
  percentual_servico?: string | null
  obs: string | null
  created_at: string
  updated_at: string
  stores: StoreOut[]
}

type CompanyCertificate = {
  id: string
  company_id: string
  filename: string
  content_type: string | null
  size_bytes: number
  label: string | null
  expires_at: string | null
  notes: string | null
  has_password: boolean
  uploaded_by: string | null
  uploaded_by_name: string | null
  created_at: string
  updated_at: string
}

const route = useRoute()
const { api } = useApi()

// Senha extra da tela Empresas (a mesma do Valuation) — ver pages/companies/index.vue.
const trava = useSenhaExtra('empresas', '/api/companies/unlock', 'X-Empresas-Token', /^\/companies(\/|$)/)

async function apiE<T = any>(path: string, opts: any = {}): Promise<T> {
  try {
    return await api<T>(path, { ...opts, headers: { ...(opts.headers || {}), ...trava.headers() } })
  } catch (e: any) {
    if (trava.eTravamento(e)) trava.trancar()
    throw e
  }
}
const company = ref<CompanyDetail | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const saveMsg = ref<string | null>(null)
// A porcentagem edita como texto ("0,5"); a API guarda e devolve "0.5000".
const pctCampo = ref('')

// Os campos de texto vêm como null da API e o <Input> só aceita texto: o null
// aparece vazio e só muda quando a pessoa digita — sem mexer, continua null e
// o salvar manda null como antes.
type CampoTexto = 'cnpj' | 'uf' | 'inscricao_estadual' | 'site_url' | 'operacao' | 'contabilidade' | 'obs'
function textoDe(k: CampoTexto): string {
  return company.value?.[k] ?? ''
}
function mudarTexto(k: CampoTexto, v: string | number) {
  if (company.value) company.value[k] = String(v)
}

const canEdit = useCan('empresa', 'edit')

const STORE_STATUSES: StoreStatus[] = ['active', 'inactive', 'closing', 'banned', 'pending', 'under_review']

// Marketplace → integration platform (for the manual creds modal).
const MK_TO_INTEGRATION_PLATFORM: Record<string, 'bling' | 'ml' | 'shopee' | 'amazon' | 'tiktok' | 'temu' | 'magalu' | 'carrefour' | null> = {
  ml: 'ml',
  shopee: 'shopee',
  amazon: 'amazon',
  tiktok: 'tiktok',
  temu: 'temu',
  magalu: 'magalu',
  carrefour: 'carrefour',
  // Bling is multi-channel and lives at the company level — we surface it separately.
  site: null, aliexpress: null, shein: null, netshoes: null,
}

type IntegrationRef = { id: string; platform: string; name: string; store_id: string | null }
const integrations = ref<IntegrationRef[]>([])
const blingStoresByIntegration = ref<Record<string, { id: number; nome: string | null }[]>>({})

async function loadIntegrations() {
  try {
    integrations.value = await apiE<IntegrationRef[]>('/api/integrations')
  } catch { /* ignore */ }
}

const blingIntegrationForCompany = computed(() => {
  if (!company.value) return null
  const myStoreIds = new Set(company.value.stores.map(s => s.id))
  return integrations.value.find(i => i.platform === 'bling' && i.store_id && myStoreIds.has(i.store_id)) || null
})

async function loadBlingStores(integrationId: string) {
  if (blingStoresByIntegration.value[integrationId]) return
  try {
    const r = await apiE<{ items: { id: number; nome: string | null }[] }>(
      `/api/integrations/${integrationId}/bling-stores`
    )
    blingStoresByIntegration.value[integrationId] = r.items
  } catch { /* ignore */ }
}

watch(blingIntegrationForCompany, (v) => { if (v) loadBlingStores(v.id) }, { immediate: false })

async function load() {
  loading.value = true
  error.value = null
  try {
    company.value = await apiE<CompanyDetail>(`/api/companies/${route.params.id}`)
    pctCampo.value = pctParaCampo(company.value.percentual_servico)
    await loadIntegrations()
    if (blingIntegrationForCompany.value) await loadBlingStores(blingIntegrationForCompany.value.id)
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}


// ---------- certificados digitais (admin only) ----------
const isAdmin = useIsAdmin()
const certificates = ref<CompanyCertificate[]>([])
const certLoading = ref(false)
const certError = ref<string | null>(null)
const certForm = reactive({ password: '', label: '', expires_at: '', notes: '' })
const certFileEl = ref<HTMLInputElement | null>(null)
const certUploading = ref(false)
// A senha é a TRAVA do certificado (Eduardo, 25/09/2026): com senha, baixar
// pede a senha e excluir a senha pede a atual. A senha guardada não aparece
// mais — mostrar furava a trava. Quando pede, abre um campo na linha.
const certPedido = ref<{ id: string; tipo: 'baixar' | 'tirar_senha' } | null>(null)
const certSenhaDigitada = ref('')
const certRodando = ref(false)

async function loadCertificates() {
  if (!isAdmin.value || !company.value) return
  certLoading.value = true
  certError.value = null
  try {
    certificates.value = await apiE<CompanyCertificate[]>(
      `/api/companies/${company.value.id}/certificates`,
    )
  } catch (e: any) {
    certError.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    certLoading.value = false
  }
}

async function uploadCertificate() {
  if (!company.value) return
  const input = certFileEl.value
  const f = input?.files?.[0]
  if (!f) { certError.value = 'Selecione um arquivo .p12 ou .pfx'; return }
  const lower = f.name.toLowerCase()
  if (!lower.endsWith('.p12') && !lower.endsWith('.pfx')) {
    certError.value = 'O arquivo precisa ser .p12 ou .pfx'; return
  }
  certUploading.value = true
  certError.value = null
  try {
    const fd = new FormData()
    fd.append('file', f)
    if (certForm.password) fd.append('password', certForm.password)
    if (certForm.label) fd.append('label', certForm.label)
    if (certForm.expires_at) fd.append('expires_at', certForm.expires_at)
    if (certForm.notes) fd.append('notes', certForm.notes)
    await apiE(`/api/companies/${company.value.id}/certificates`, { method: 'POST', body: fd })
    certForm.password = ''; certForm.label = ''; certForm.expires_at = ''; certForm.notes = ''
    if (input) input.value = ''
    await loadCertificates()
  } catch (e: any) {
    certError.value = mensagemCertificado(e, 'erro ao enviar')
  } finally {
    certUploading.value = false
  }
}

function mensagemCertificado(e: any, padrao: string): string {
  const code = e?.data?.detail?.code
  if (code === 'certificado_repetido') {
    const nome = e?.data?.detail?.filename
    return `Esse arquivo já está cadastrado nesta empresa${nome ? ` (${nome})` : ''}. Para pôr a data, edite o que já existe na lista de Empresas.`
  }
  if (code === 'senha_incorreta') return 'Senha do certificado incorreta.'
  if (code === 'senha_obrigatoria') return 'Digite a senha do certificado.'
  if (code === 'muitas_tentativas') return 'Muitas tentativas com a senha errada. Espere 15 minutos.'
  return code || e?.message || padrao
}

function pedirSenhaCertificado(cert: CompanyCertificate, tipo: 'baixar' | 'tirar_senha') {
  if (certRodando.value) return
  certError.value = null
  if (tipo === 'baixar' && !cert.has_password) {
    certPedido.value = null
    downloadCertificate(cert, '')
    return
  }
  certPedido.value = { id: cert.id, tipo }
  certSenhaDigitada.value = ''
}

async function confirmarSenhaCertificado(cert: CompanyCertificate) {
  const pedido = certPedido.value
  if (!pedido || pedido.id !== cert.id || certRodando.value) return
  if (!certSenhaDigitada.value.trim()) {
    certError.value = pedido.tipo === 'baixar'
      ? 'Digite a senha do certificado para baixar.'
      : 'Digite a senha atual para excluir a senha.'
    return
  }
  if (pedido.tipo === 'baixar') await downloadCertificate(cert, certSenhaDigitada.value)
  else await removerSenhaCertificado(cert, certSenhaDigitada.value)
}

function cancelarSenhaCertificado() {
  certPedido.value = null
  certSenhaDigitada.value = ''
}

async function downloadCertificate(cert: CompanyCertificate, senha: string) {
  if (!company.value || certRodando.value) return
  certRodando.value = true
  certError.value = null
  try {
    // POST com a senha no corpo (nunca na URL).
    const blob = await apiE<Blob>(
      `/api/companies/${company.value.id}/certificates/${cert.id}/download`,
      { method: 'POST', body: { password: senha || null }, responseType: 'blob' as any },
    )
    const href = URL.createObjectURL(blob as any)
    const a = document.createElement('a')
    a.href = href
    a.download = cert.filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(href)
    cancelarSenhaCertificado()
  } catch (e: any) {
    // Com responseType blob o erro também chega como arquivo: lê o JSON de
    // dentro num erro NOVO (o `data` do erro do $fetch é só-leitura).
    let lido: any = e
    if (typeof Blob !== 'undefined' && e?.data instanceof Blob) {
      let data: any = null
      try { data = JSON.parse(await e.data.text()) } catch { /* não era JSON */ }
      lido = { data, message: e?.message }
    }
    certError.value = mensagemCertificado(lido, 'erro ao baixar')
  } finally {
    certRodando.value = false
  }
}

async function removerSenhaCertificado(cert: CompanyCertificate, senhaAtual: string) {
  if (!company.value || certRodando.value) return
  certRodando.value = true
  certError.value = null
  try {
    await apiE(`/api/companies/${company.value.id}/certificates/${cert.id}`, {
      method: 'PATCH',
      body: { password: null, current_password: senhaAtual },
    })
    cancelarSenhaCertificado()
    await loadCertificates()
  } catch (e: any) {
    certError.value = mensagemCertificado(e, 'erro ao excluir a senha')
  } finally {
    certRodando.value = false
  }
}

async function deleteCertificate(cert: CompanyCertificate) {
  if (!company.value) return
  if (!confirm(`Excluir o certificado "${cert.label || cert.filename}"? Não dá pra desfazer.`)) return
  try {
    await apiE(`/api/companies/${company.value.id}/certificates/${cert.id}`, { method: 'DELETE' })
    await loadCertificates()
  } catch (e: any) {
    certError.value = e?.data?.detail?.code || e?.message || 'erro ao excluir'
  }
}

function fmtBytes(n: number) {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

function isExpired(cert: CompanyCertificate) {
  if (!cert.expires_at) return false
  return new Date(cert.expires_at) < new Date(new Date().toDateString())
}



const showNewIntegration = ref(false)
const newIntegrationStoreId = ref<string | null>(null)
const newIntegrationPlatform = ref<'bling' | 'ml' | 'shopee' | 'amazon' | 'tiktok' | 'temu' | 'magalu' | 'carrefour' | null>(null)

function openNewIntegration(s: StoreOut) {
  const platform = MK_TO_INTEGRATION_PLATFORM[s.marketplace]
  if (!platform) return
  newIntegrationStoreId.value = s.id
  newIntegrationPlatform.value = platform
  showNewIntegration.value = true
}

async function unlinkStoreIntegration(s: StoreOut) {
  try {
    await apiE(`/api/stores/${s.id}/unlink-integration`, { method: 'POST' })
    await load()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

const MK_TO_PLATFORM: Record<string, string> = {
  ml: 'ml',
  shopee: 'shopee',
  amazon: 'amazon',
}

function availableIntegrationsFor(s: StoreOut): IntegrationRef[] {
  const platform = MK_TO_PLATFORM[s.marketplace]
  if (!platform) return []
  return integrations.value.filter(i =>
    i.platform === platform && (i.store_id == null || i.store_id === s.id)
  )
}

async function attachIntegration(s: StoreOut, integrationId: string) {
  if (!integrationId || integrationId === s.integration_id) return
  try {
    await apiE(`/api/stores/${s.id}`, {
      method: 'PATCH',
      body: { integration_id: integrationId },
    })
    await load()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

// M-1123: o apelido (conta) vira minúscula enquanto se digita, com o cursor no mesmo lugar (como
// o Nome da M-986 em cadastro-financeiro.vue).
function digitarApelido(e: Event) {
  if (!company.value) return
  const alvo = e.target as HTMLInputElement
  const ini = alvo.selectionStart
  const fim = alvo.selectionEnd
  company.value.apelido = alvo.value.toLowerCase()
  alvo.value = company.value.apelido
  if (ini !== null && fim !== null) alvo.setSelectionRange(ini, fim)
}

function storeFor(mk: Marketplace): StoreOut | null {
  return company.value?.stores.find(s => s.marketplace === mk) ?? null
}

async function saveCompany() {
  if (!company.value) return
  saveMsg.value = null
  const pct = lerPctEmpresa(pctCampo.value)
  if (!pct.ok) {
    error.value = pct.erro
    return
  }
  try {
    const c = company.value
    const salvo = await apiE<CompanyDetail>(`/api/companies/${c.id}`, {
      method: 'PATCH',
      body: {
        razao_social: c.razao_social,
        apelido: (c.apelido || '').trim().toLowerCase(),
        uf: c.uf,
        cnpj: c.cnpj,
        inscricao_estadual: c.inscricao_estadual,
        site_url: c.site_url,
        operacao: c.operacao,
        contabilidade: c.contabilidade,
        percentual_servico: pct.valor || null,
        obs: c.obs,
      },
    })
    c.percentual_servico = salvo?.percentual_servico ?? null
    // M-1123: a ficha mostra o nome que o servidor gravou (minúsculas, sem espaço nas pontas).
    if (salvo?.apelido) c.apelido = salvo.apelido
    pctCampo.value = pctParaCampo(c.percentual_servico)
    error.value = null
    saveMsg.value = 'salvo'
    setTimeout(() => (saveMsg.value = null), 2000)
  } catch (e: any) {
    const d = e?.data?.detail
    // Recusa do formulário (422): a API já escreve o motivo em português.
    const motivos = Array.isArray(d)
      ? d.map((x: any) => String(x?.msg || '').replace(/^Value error,\s*/i, '')).filter(Boolean)
      : []
    error.value = motivos.length ? motivos.join(' · ') : d?.code || 'erro'
  }
}

async function createStore(mk: Marketplace) {
  if (!company.value || !canEdit.value) return
  try {
    await apiE('/api/stores', {
      method: 'POST',
      body: { company_id: company.value.id, marketplace: mk, status: 'pending' },
    })
    await load()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

async function patchStore(s: StoreOut, patch: Partial<StoreOut>) {
  try {
    await apiE(`/api/stores/${s.id}`, { method: 'PATCH', body: patch })
    await load()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

async function deleteStore(s: StoreOut) {
  if (!isAdmin.value) return
  if (!confirm(`Excluir conta ${s.marketplace}? (cascade em cadastros vinculados)`)) return
  try {
    await apiE(`/api/stores/${s.id}`, { method: 'DELETE' })
    await load()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

// A chave só existe no navegador: carrega depois de montar a página, e de novo
// quando a pessoa desbloqueia.
async function carregarTudo() {
  await load()
  await loadCertificates()
}
// Carrega quando a chave aparece: já estava guardada na aba (iniciar) ou a
// pessoa acabou de digitar a senha. Não dá para esperar um aviso do cartão:
// ao desbloquear o cartão sai da tela, e o Vue descarta o aviso de componente
// que já saiu — a tabela ficava vazia (25/09/2026).
watch(() => trava.token.value, (agora, antes) => {
  if (agora && !antes) carregarTudo()
  // Trancou: senha de certificado digitada e não confirmada não fica na memória.
  if (!agora && antes) {
    cancelarSenhaCertificado()
    certForm.password = ''
  }
})
// A lista e a ficha dividem a chave: vindo de uma para a outra ela já existe
// e o observador acima não dispara, então carrega aqui.
onMounted(() => { if (trava.iniciar()) carregarTudo() })
</script>

<template>
  <SenhaExtraTrava v-if="!trava.token.value" titulo="Empresas" :trava="trava" />
  <div v-else-if="company" class="space-y-6">
    <div class="flex items-center gap-3">
      <NuxtLink to="/companies" class="text-muted-foreground hover:text-foreground">
        <ArrowLeft class="size-5" />
      </NuxtLink>
      <!-- M-1123: o título da ficha em minúsculas (só na exibição; a razão social gravada fica
           como está, porque sai em nota de serviço e em documento). -->
      <h1 class="text-2xl font-semibold lowercase" data-titulo-ficha>{{ company.apelido }}</h1>
      <span class="text-sm text-muted-foreground lowercase">{{ company.razao_social }}</span>
      <!-- M-569 (Harry 06/12/2026): saiu o "excluir" daqui; a empresa sai pela lixeira da barra
           de Cadastros › Empresas (marcar e excluir), com as duas confirmações de antes. -->
    </div>

    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>

    <section class="border rounded-md p-4 space-y-3">
      <h2 class="font-semibold">Dados cadastrais</h2>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <Label>Razão social</Label>
          <Input v-model="company.razao_social" :disabled="!canEdit" />
        </div>
        <div>
          <Label>Apelido (conta)</Label>
          <Input v-model="company.apelido" :disabled="!canEdit" data-campo-apelido @input="digitarApelido" />
        </div>
        <div>
          <Label>CNPJ</Label>
          <Input :model-value="textoDe('cnpj')" :disabled="!canEdit" @update:model-value="mudarTexto('cnpj', $event)" />
        </div>
        <div>
          <Label>UF</Label>
          <Input :model-value="textoDe('uf')" maxlength="2" :disabled="!canEdit" @update:model-value="mudarTexto('uf', $event)" />
        </div>
        <div>
          <Label>Inscrição estadual</Label>
          <Input :model-value="textoDe('inscricao_estadual')" :disabled="!canEdit" @update:model-value="mudarTexto('inscricao_estadual', $event)" />
        </div>
        <div>
          <Label>Site</Label>
          <Input :model-value="textoDe('site_url')" :disabled="!canEdit" @update:model-value="mudarTexto('site_url', $event)" />
        </div>
        <div>
          <Label>Operação</Label>
          <Input :model-value="textoDe('operacao')" :disabled="!canEdit" @update:model-value="mudarTexto('operacao', $event)" />
        </div>
        <div>
          <Label>Contabilidade</Label>
          <Input :model-value="textoDe('contabilidade')" :disabled="!canEdit" @update:model-value="mudarTexto('contabilidade', $event)" />
        </div>
        <div>
          <Label for="empresa-pct">Porcentagem</Label>
          <div class="relative">
            <Input
              id="empresa-pct"
              v-model="pctCampo"
              inputmode="decimal"
              placeholder="ex.: 0,5"
              class="pr-7"
              aria-describedby="empresa-pct-dica"
              :disabled="!canEdit"
            />
            <span class="pointer-events-none absolute inset-y-0 right-2.5 flex items-center text-sm text-muted-foreground">%</span>
          </div>
          <p id="empresa-pct-dica" class="mt-1 text-xs text-muted-foreground">{{ PCT_EMPRESA_DICA }}</p>
        </div>
      </div>
      <div>
        <Label>Observação</Label>
        <Input :model-value="textoDe('obs')" :disabled="!canEdit" @update:model-value="mudarTexto('obs', $event)" />
      </div>
      <div class="flex gap-2 items-center">
        <Button v-if="canEdit" size="sm" @click="saveCompany">
          <Save class="size-4 mr-1" /> salvar
        </Button>
        <span v-if="saveMsg" class="text-xs text-green-400">{{ saveMsg }}</span>
      </div>
    </section>

    <section class="border rounded-md p-4 space-y-3">
      <h2 class="font-semibold">Contas desta empresa</h2>
      <div class="overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="bg-muted/40 text-left">
            <tr>
              <th class="px-3 py-2">Marketplace</th>
              <th class="px-3 py-2">Status</th>
              <th class="px-3 py-2">Apelido override</th>
              <th class="px-3 py-2">Loja no Bling</th>
              <th class="px-3 py-2">Integração</th>
              <th class="px-3 py-2">Notas</th>
              <th class="px-3 py-2 text-right"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="mk in MARKETPLACES" :key="mk" class="border-t">
              <td class="px-3 py-2 font-medium">{{ MARKETPLACE_LABELS[mk] }}</td>
              <template v-if="storeFor(mk)">
                <td class="px-3 py-2">
                  <select
                    :value="storeFor(mk)!.status"
                    :disabled="!canEdit"
                    class="border rounded px-1 text-xs bg-background"
                    @change="(e: any) => patchStore(storeFor(mk)!, { status: e.target.value })"
                  >
                    <option v-for="st in STORE_STATUSES" :key="st" :value="st">{{ st }}</option>
                  </select>
                </td>
                <td class="px-3 py-2">
                  <Input
                    :model-value="storeFor(mk)!.apelido_override || ''"
                    :disabled="!canEdit"
                    class="h-8"
                    @blur="(e: any) => {
                      const v = e.target.value || null
                      if (v !== storeFor(mk)!.apelido_override) patchStore(storeFor(mk)!, { apelido_override: v })
                    }"
                  />
                </td>
                <td class="px-3 py-2">
                  <select
                    v-if="blingIntegrationForCompany && blingStoresByIntegration[blingIntegrationForCompany.id]"
                    :value="storeFor(mk)!.bling_store_id ?? ''"
                    :disabled="!canEdit"
                    class="border rounded px-1 text-xs bg-background h-8 max-w-44"
                    @change="(e: any) => {
                      const v = e.target.value ? Number(e.target.value) : null
                      if (v !== storeFor(mk)!.bling_store_id) patchStore(storeFor(mk)!, { bling_store_id: v as any })
                    }"
                  >
                    <option value="">— nenhum —</option>
                    <option
                      v-for="bs in blingStoresByIntegration[blingIntegrationForCompany.id]"
                      :key="bs.id"
                      :value="bs.id"
                    >
                      {{ bs.nome || `loja` }} (id: {{ bs.id }})
                    </option>
                  </select>
                  <Input
                    v-else
                    type="number"
                    :model-value="storeFor(mk)!.bling_store_id ?? ''"
                    :disabled="!canEdit"
                    class="h-8 w-32"
                    @blur="(e: any) => {
                      const v = e.target.value ? Number(e.target.value) : null
                      if (v !== storeFor(mk)!.bling_store_id) patchStore(storeFor(mk)!, { bling_store_id: v as any })
                    }"
                  />
                </td>
                <td class="px-3 py-2 text-xs">
                  <div v-if="storeFor(mk)!.integration_id" class="flex items-center gap-1">
                    <span class="text-green-400">
                      {{ integrations.find(i => i.id === storeFor(mk)!.integration_id)?.name || 'conectada' }}
                    </span>
                    <Button
                      v-if="canEdit"
                      size="sm"
                      variant="ghost"
                      class="h-7"
                      title="desvincular"
                      @click="unlinkStoreIntegration(storeFor(mk)!)"
                    >
                      <Unlink class="size-3" />
                    </Button>
                  </div>
                  <div v-else class="flex items-center gap-1 flex-wrap">
                    <select
                      v-if="canEdit && availableIntegrationsFor(storeFor(mk)!).length"
                      class="border rounded px-1 text-xs bg-background h-7 max-w-44"
                      @change="(e: any) => attachIntegration(storeFor(mk)!, e.target.value)"
                    >
                      <option value="">— vincular existente —</option>
                      <option v-for="i in availableIntegrationsFor(storeFor(mk)!)" :key="i.id" :value="i.id">
                        {{ i.name }}
                      </option>
                    </select>
                    <Button
                      v-if="canEdit && MK_TO_INTEGRATION_PLATFORM[mk]"
                      size="sm"
                      variant="outline"
                      class="h-7"
                      @click="openNewIntegration(storeFor(mk)!)"
                    >
                      <Plus class="size-3 mr-1" /> Nova integração
                    </Button>
                    <span v-if="!canEdit || (!MK_TO_INTEGRATION_PLATFORM[mk] && !availableIntegrationsFor(storeFor(mk)!).length)" class="text-muted-foreground">
                      sem integração
                    </span>
                  </div>
                </td>
                <td class="px-3 py-2">
                  <Input
                    :model-value="storeFor(mk)!.notes || ''"
                    :disabled="!canEdit"
                    class="h-8"
                    @blur="(e: any) => {
                      const v = e.target.value || null
                      if (v !== storeFor(mk)!.notes) patchStore(storeFor(mk)!, { notes: v })
                    }"
                  />
                </td>
                <td class="px-3 py-2 text-right">
                  <Button v-if="isAdmin" size="sm" variant="ghost" @click="deleteStore(storeFor(mk)!)">
                    <Trash2 class="size-4" />
                  </Button>
                </td>
              </template>
              <template v-else>
                <td colspan="6" class="px-3 py-2 text-xs text-muted-foreground">— sem conta —</td>
                <td class="px-3 py-2 text-right">
                  <Button v-if="canEdit" size="sm" variant="outline" @click="createStore(mk)">criar</Button>
                </td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!blingIntegrationForCompany" class="text-xs text-muted-foreground">
        Conecte uma integração Bling em qualquer conta desta empresa para habilitar o select "Loja no Bling".
      </p>
    </section>

    <section v-if="isAdmin" class="border rounded-md p-4 space-y-4">
      <div class="flex items-center gap-2 flex-wrap">
        <h2 class="font-semibold">Certificados digitais</h2>
        <span class="text-xs text-muted-foreground">.p12 / .pfx — guardado criptografado, visível só para admin</span>
      </div>

      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 items-end border-b border-border pb-4">
        <div class="sm:col-span-2 lg:col-span-1">
          <Label>Arquivo (.p12/.pfx)</Label>
          <input
            ref="certFileEl"
            type="file"
            accept=".p12,.pfx,application/x-pkcs12"
            class="block w-full text-sm text-muted-foreground file:mr-3 file:rounded file:border file:border-input file:bg-background file:px-3 file:py-1 file:text-sm hover:file:bg-accent"
          />
        </div>
        <div>
          <Label>Senha do certificado</Label>
          <Input v-model="certForm.password" type="password" placeholder="opcional" autocomplete="off" />
        </div>
        <div>
          <Label>Rótulo</Label>
          <Input v-model="certForm.label" placeholder="ex.: A1 2026" />
        </div>
        <div>
          <Label>Validade</Label>
          <Input v-model="certForm.expires_at" type="date" />
        </div>
        <div>
          <Label>Notas</Label>
          <Input v-model="certForm.notes" />
        </div>
        <div>
          <Button :disabled="certUploading" @click="uploadCertificate">
            {{ certUploading ? 'enviando…' : 'Enviar certificado' }}
          </Button>
        </div>
      </div>

      <div v-if="certError" class="text-sm text-red-500">erro: {{ certError }}</div>

      <div class="overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="bg-muted/40 text-left">
            <tr>
              <th class="px-3 py-2">Arquivo</th>
              <th class="px-3 py-2">Rótulo</th>
              <th class="px-3 py-2">Validade</th>
              <th class="px-3 py-2">Senha</th>
              <th class="px-3 py-2">Tamanho</th>
              <th class="px-3 py-2">Enviado por</th>
              <th class="px-3 py-2 text-right">Ações</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="cert in certificates" :key="cert.id" class="border-t align-top">
              <td class="px-3 py-2 font-mono text-xs" :title="cert.notes || ''">{{ cert.filename }}</td>
              <td class="px-3 py-2">{{ cert.label || '—' }}</td>
              <td class="px-3 py-2">
                <span v-if="cert.expires_at" :class="isExpired(cert) ? 'text-red-500 font-semibold' : ''">
                  {{ cert.expires_at }}{{ isExpired(cert) ? ' (vencido)' : '' }}
                </span>
                <span v-else class="text-muted-foreground">—</span>
              </td>
              <td class="px-3 py-2 text-xs">
                <template v-if="cert.has_password">
                  <span class="text-green-600">🔒 com senha</span>
                  <button
                    class="ml-2 text-amber-700 hover:underline disabled:opacity-50"
                    :disabled="certRodando"
                    @click="pedirSenhaCertificado(cert, 'tirar_senha')"
                  >
                    excluir senha
                  </button>
                </template>
                <span v-else class="text-muted-foreground">—</span>
                <div v-if="certPedido?.id === cert.id" class="mt-1 flex items-center gap-1">
                  <input
                    v-model="certSenhaDigitada"
                    type="password"
                    autocomplete="off"
                    data-lpignore="true"
                    data-1p-ignore
                    :placeholder="certPedido.tipo === 'baixar' ? 'senha do certificado' : 'senha atual'"
                    class="w-36 border rounded px-2 py-1 bg-background"
                    @keydown.enter.prevent="confirmarSenhaCertificado(cert)"
                  />
                  <Button size="sm" variant="outline" :disabled="certRodando" @click="confirmarSenhaCertificado(cert)">
                    {{ certPedido.tipo === 'baixar' ? 'baixar' : 'excluir senha' }}
                  </Button>
                  <Button size="sm" variant="ghost" @click="cancelarSenhaCertificado">cancelar</Button>
                </div>
              </td>
              <td class="px-3 py-2 text-xs whitespace-nowrap">{{ fmtBytes(cert.size_bytes) }}</td>
              <td class="px-3 py-2 text-xs">{{ cert.uploaded_by_name || '—' }}</td>
              <td class="px-3 py-2 text-right whitespace-nowrap">
                <Button size="sm" variant="ghost" :disabled="certRodando" @click="pedirSenhaCertificado(cert, 'baixar')">baixar</Button>
                <Button size="sm" variant="ghost" class="text-destructive" title="excluir" @click="deleteCertificate(cert)">
                  <Trash2 class="size-4" />
                </Button>
              </td>
            </tr>
            <tr v-if="!certLoading && certificates.length === 0">
              <td colspan="7" class="px-3 py-4 text-center text-muted-foreground">nenhum certificado</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <IntegrationFormModal
      v-model:open="showNewIntegration"
      :prefill-store-id="newIntegrationStoreId"
      :prefill-platform="newIntegrationPlatform"
      lock-store
      @created="load"
    />
  </div>
  <div v-else-if="loading" class="text-muted-foreground">carregando…</div>
  <div v-else class="text-red-500">erro: {{ error || 'não encontrado' }}</div>
</template>
