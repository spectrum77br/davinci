<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { X } from 'lucide-vue-next'

type Platform = 'bling' | 'ml' | 'shopee' | 'amazon' | 'tiktok' | 'temu' | 'magalu' | 'carrefour'

type Field = {
  key: string
  label: string
  placeholder?: string
  type?: 'text' | 'password'
  required?: boolean
  createOnly?: boolean
}
type PlatformSpec = {
  label: string
  marketplace: string
  hint?: { tone: 'info' | 'warn' | 'oauth-ml' | 'oauth-shopee' | 'tiktok' | 'temu'; lines: string[] }
  fields: Field[]
}

const PLATFORM_SPECS: Record<Platform, PlatformSpec> = {
  bling: {
    label: 'Bling (ERP)',
    marketplace: 'site',
    fields: [
      { key: 'api_key', label: 'API Key (Bearer Token)', type: 'password', required: true },
    ],
  },
  ml: {
    label: 'Mercado Livre',
    marketplace: 'ml',
    hint: {
      tone: 'oauth-ml',
      lines: [
        '**Mercado Livre:** preencha Client ID e Client Secret (do seu app no DevCenter do Mercado Livre).',
        'Depois de salvar, clique em **Autorizar no Mercado Livre** na página de Integrações para gerar Access/Refresh Token via login OAuth.',
        'Os campos de token abaixo são opcionais — só preencha se quiser colar as credenciais manualmente.',
      ],
    },
    fields: [
      { key: 'client_id', label: 'Client ID (App ID)', placeholder: 'ID do seu aplicativo ML', required: true },
      { key: 'client_secret', label: 'Client Secret', type: 'password', required: true },
      { key: 'refresh_token', label: 'Refresh Token (opcional)', type: 'password', placeholder: 'Gerado via OAuth — ou cole manualmente' },
      { key: 'access_token', label: 'Access Token (opcional)', type: 'password', placeholder: 'Gerado via OAuth' },
      { key: 'user_id', label: 'User ID (opcional)', placeholder: 'Seu ID de usuário ML' },
    ],
  },
  shopee: {
    label: 'Shopee',
    marketplace: 'shopee',
    hint: {
      tone: 'oauth-shopee',
      lines: [
        '**Shopee:** preencha Partner ID e Partner Key (do seu app na Shopee Open Platform).',
        'Depois de salvar, clique em **Autorizar na Shopee** na página de Integrações para gerar Access/Refresh Token e capturar o Shop ID via login OAuth.',
        'Os campos de token abaixo são opcionais — só preencha se quiser colar as credenciais manualmente.',
      ],
    },
    fields: [
      { key: 'partner_id', label: 'Partner ID', placeholder: 'Ex: 2012455', required: true },
      { key: 'partner_key', label: 'Partner Key', type: 'password', required: true },
      { key: 'shop_id', label: 'Shop ID (opcional)', placeholder: 'Capturado via OAuth — ou cole manualmente' },
      { key: 'refresh_token', label: 'Refresh Token (opcional)', type: 'password', placeholder: 'Gerado via OAuth' },
      { key: 'access_token', label: 'Access Token (opcional)', type: 'password', placeholder: 'Gerado via OAuth' },
    ],
  },
  amazon: {
    label: 'Amazon',
    marketplace: 'amazon',
    fields: [
      { key: 'seller_id', label: 'Seller ID', placeholder: 'Seu ID de vendedor Amazon', required: true },
      { key: 'marketplace_id', label: 'Marketplace ID', placeholder: 'Ex: A2Q3Y263D00KWC (Brasil)', required: true },
      { key: 'lwa_app_id', label: 'LWA Client ID', placeholder: 'Client ID do app LWA', required: true },
      { key: 'lwa_client_secret', label: 'LWA Client Secret', type: 'password', required: true },
      { key: 'refresh_token', label: 'Refresh Token', placeholder: 'Token de atualização OAuth', required: true },
      { key: 'region', label: 'Região', placeholder: 'Ex: us-east-1' },
    ],
  },
  tiktok: {
    label: 'TikTok Shop',
    marketplace: 'tiktok',
    hint: {
      tone: 'tiktok',
      lines: [
        '**TikTok Shop:** preencha App Key, App Secret e Service ID (TikTok Shop Partner Center).',
        'Depois de salvar, clique em **Autorizar no TikTok** na página de Integrações para gerar Access Token e Shop Cipher via OAuth.',
      ],
    },
    fields: [
      { key: 'app_key', label: 'App Key', placeholder: 'App Key do TikTok Shop Partner Center', required: true },
      { key: 'app_secret', label: 'App Secret', type: 'password', required: true },
      { key: 'service_id', label: 'Service ID', placeholder: 'ID do serviço no Partner Center', required: true },
    ],
  },
  temu: {
    label: 'Temu',
    marketplace: 'temu',
    hint: {
      tone: 'temu',
      lines: [
        '**Temu:** App Key e App Secret ficam no app da conta em partner.temu.com.',
        'O Access Token sai do Seller Center (Gerenciamento de autorização). Brasil usa a região global (padrão).',
        'Salvar não envia estoque: o envio é ligado à parte pelo administrador em Integrações. Trocar o token desliga o envio até testar de novo.',
      ],
    },
    fields: [
      { key: 'app_key', label: 'App Key', placeholder: 'App Key da Temu Open Platform', required: true },
      { key: 'app_secret', label: 'App Secret', type: 'password', required: true },
      { key: 'access_token', label: 'Access Token', type: 'password', placeholder: 'Token de acesso da API', required: true },
      { key: 'region', label: 'Região', placeholder: 'global (Brasil), us ou eu — padrão: global' },
    ],
  },
  magalu: {
    label: 'Magalu',
    marketplace: 'magalu',
    hint: {
      tone: 'info',
      lines: [
        '**Magalu:** não precisa colar credenciais — o app OAuth é compartilhado.',
        'Salve a integração (nome + conta) e clique em **Autorizar no Magalu** na página de Integrações para logar no ID Magalu e conceder acesso à sua conta.',
      ],
    },
    fields: [],
  },
  carrefour: {
    label: 'Carrefour',
    marketplace: 'carrefour',
    hint: {
      tone: 'info',
      lines: [
        '**Carrefour:** selecione a conta e informe a chave da API e o ID dessa conta no portal Carrefour.',
        'Esta conexão permite testar o acesso e consultar os anúncios. Depois de salvar, habilite o envio de estoque e de preços separadamente para cada conta na página **Integrações**.',
        'O envio exige anúncios vinculados aos produtos correspondentes no Bling. O estoque é conferido no Bling antes de cada envio.',
        'O ID da conta fica fixo após salvar. Cada conta Carrefour precisa de sua própria integração.',
      ],
    },
    fields: [
      { key: 'api_key', label: 'Chave da API', type: 'password', required: true },
      { key: 'shop_id', label: 'ID da conta (Shop ID)', placeholder: 'Número da conta no Carrefour', required: true, createOnly: true },
    ],
  },
}

const PLATFORMS = Object.keys(PLATFORM_SPECS) as Platform[]
const PLATFORM_LABELS: Record<string, string> = Object.fromEntries(
  (Object.entries(PLATFORM_SPECS) as [Platform, PlatformSpec][]).map(([k, v]) => [k, v.label]),
)
const PLATFORM_MK: Record<string, string> = Object.fromEntries(
  (Object.entries(PLATFORM_SPECS) as [Platform, PlatformSpec][]).map(([k, v]) => [k, v.marketplace]),
)

const HINT_CLASSES: Record<NonNullable<PlatformSpec['hint']>['tone'], string> = {
  info: 'border-blue-500/40 bg-blue-500/5 text-blue-300',
  warn: 'border-amber-500/40 bg-amber-500/5 text-amber-300',
  'oauth-ml': 'border-yellow-500/40 bg-yellow-500/5 text-yellow-300',
  'oauth-shopee': 'border-orange-500/40 bg-orange-500/5 text-orange-300',
  tiktok: 'border-pink-500/40 bg-pink-500/5 text-pink-300',
  temu: 'border-purple-500/40 bg-purple-500/5 text-purple-300',
}

function renderHintLine(s: string): string {
  const escaped = s.replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] as string
  ))
  return escaped.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
}

type Company = { id: string; apelido: string; razao_social: string }
type Store = {
  id: string; company_id: string; marketplace: string; status: string;
  apelido_override: string | null; integration_id: string | null
}

type EditingIntegration = {
  id: string
  name: string
  platform: Platform
  store_id: string | null
}

const props = defineProps<{
  open: boolean
  prefillStoreId?: string | null
  prefillPlatform?: Platform | null
  lockStore?: boolean
  stores?: Store[]
  companies?: Company[]
  editing?: EditingIntegration | null
}>()

const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'created', integrationId: string): void
  (e: 'updated', integrationId: string): void
}>()

const isEdit = computed(() => !!props.editing)

const { api } = useApi()
const auth = useAuthStore()
// M-954 (15/12/2026): o campo vem com o nome da pessoa (vinha com o e-mail dela).
const defaultName = computed(() => auth.user?.name?.trim() || '')

const localStores = ref<Store[]>([])
const localCompanies = ref<Company[]>([])

const stores = computed<Store[]>(() => props.stores ?? localStores.value)
const companies = computed<Company[]>(() => props.companies ?? localCompanies.value)
const companyById = computed(() => Object.fromEntries(companies.value.map(c => [c.id, c])))

async function loadIfNeeded() {
  const tasks: Promise<unknown>[] = []
  if (!props.stores) tasks.push(api<Store[]>('/api/stores').then(r => { localStores.value = r }))
  if (!props.companies) tasks.push(api<Company[]>('/api/companies').then(r => { localCompanies.value = r }))
  if (tasks.length) await Promise.all(tasks)
}

const draft = ref<{ store_id: string; platform: Platform; name: string; creds: Record<string, string> }>({
  store_id: '', platform: 'bling', name: '', creds: {},
})
const creating = ref(false)
const createErr = ref<string | null>(null)

const currentSpec = computed<PlatformSpec>(() => PLATFORM_SPECS[draft.value.platform])
const visibleFields = computed(() => currentSpec.value.fields.filter(f => !isEdit.value || !f.createOnly))

const eligibleStores = computed(() => {
  const mk = PLATFORM_MK[draft.value.platform]
  return stores.value.filter(s =>
    s.integration_id === null && (s.marketplace === mk || draft.value.platform === 'bling')
  )
})

function resetDraftCreds() {
  const next: Record<string, string> = {}
  for (const f of currentSpec.value.fields) next[f.key] = ''
  draft.value.creds = next
}

watch(() => draft.value.platform, resetDraftCreds)

watch(() => props.open, async (open) => {
  if (!open) return
  await loadIfNeeded()
  if (props.editing) {
    draft.value = {
      store_id: props.editing.store_id || '',
      platform: props.editing.platform,
      name: props.editing.name,
      creds: {},
    }
  } else {
    const platform: Platform = props.prefillPlatform || 'bling'
    draft.value = {
      store_id: props.prefillStoreId || '',
      platform,
      name: defaultName.value,
      creds: {},
    }
  }
  resetDraftCreds()
  createErr.value = null
}, { immediate: true })

const requiredOk = computed(() => {
  if (isEdit.value) return draft.value.name.trim().length > 0
  if (draft.value.platform === 'carrefour' && !eligibleStores.value.some(s => s.id === draft.value.store_id)) return false
  return currentSpec.value.fields.every(f => !f.required || (draft.value.creds[f.key] || '').trim() !== '')
})

const CARREFOUR_ERRORS: Record<string, string> = {
  carrefour_store_required: 'Selecione a conta Carrefour que deseja conectar.',
  integration_store_platform_mismatch: 'A conta selecionada precisa ser do Carrefour.',
  carrefour_api_key_required: 'Informe a chave da API do Carrefour.',
  carrefour_api_key_invalid: 'A chave da API contém caracteres inválidos.',
  carrefour_shop_id_invalid: 'Informe o ID numérico da conta no Carrefour.',
  carrefour_shop_id_immutable: 'O ID da conta não pode ser alterado nesta integração.',
  carrefour_credentials_invalid: 'Confira os campos da integração Carrefour.',
  temu_credentials_invalid: 'Confira os campos da integração Temu (App Key, App Secret, Access Token e Região).',
  temu_region_invalid: 'Região da Temu inválida: use global (Brasil), us ou eu.',
}

async function submitForm() {
  creating.value = true
  createErr.value = null
  try {
    const creds: Record<string, string> = {}
    for (const f of currentSpec.value.fields) {
      const v = (draft.value.creds[f.key] || '').trim()
      if (v) creds[f.key] = v
    }
    if (isEdit.value && props.editing) {
      const body: Record<string, unknown> = { name: draft.value.name }
      if (Object.keys(creds).length) body.credentials = creds
      const r = await api<{ id: string }>(`/api/integrations/${props.editing.id}`, {
        method: 'PATCH',
        body,
      })
      emit('updated', r.id)
    } else {
      const r = await api<{ id: string }>('/api/integrations', {
        method: 'POST',
        body: {
          store_id: draft.value.store_id || null,
          platform: draft.value.platform,
          name: draft.value.name || defaultName.value || `${draft.value.platform}-manual`,
          credentials: creds,
        },
      })
      emit('created', r.id)
    }
    emit('update:open', false)
  } catch (e: any) {
    const code = e?.data?.detail?.code
    createErr.value = CARREFOUR_ERRORS[code] || code || e?.message || 'erro'
  } finally {
    creating.value = false
  }
}

function close() {
  if (!creating.value) emit('update:open', false)
}
</script>

<template>
  <div v-if="open" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-3 sm:p-4" @click.self="close">
    <div class="bg-background border rounded-lg w-full max-w-lg p-4 sm:p-5 space-y-4 max-h-[calc(100dvh-2rem)] overflow-y-auto">
      <div class="flex items-start">
        <div>
          <h2 class="text-lg font-semibold">{{ isEdit ? 'Editar Integração' : 'Nova Integração' }}</h2>
          <p class="text-sm text-muted-foreground">
            {{ isEdit
              ? 'Atualize o nome e/ou substitua credenciais (campos vazios = manter atual).'
              : 'Configure as credenciais de acesso à API do marketplace.' }}
          </p>
        </div>
        <Button class="ml-auto shrink-0" size="sm" variant="ghost" aria-label="Fechar integração" @click="close">
          <X class="size-4" />
        </Button>
      </div>

      <div class="space-y-3">
        <div>
          <Label>Plataforma</Label>
          <select
            v-model="draft.platform"
            :disabled="!!prefillPlatform || isEdit"
            class="w-full border rounded px-2 py-1 bg-background"
          >
            <option v-for="p in PLATFORMS" :key="p" :value="p">{{ PLATFORM_LABELS[p] }}</option>
          </select>
        </div>

        <div v-if="!lockStore && !isEdit">
          <Label>Conta <span class="text-xs text-muted-foreground">{{ draft.platform === 'carrefour' ? '(obrigatória)' : '(opcional)' }}</span></Label>
          <select v-model="draft.store_id" class="w-full border rounded px-2 py-1 bg-background">
            <option value="">— nenhuma —</option>
            <option v-for="s in eligibleStores" :key="s.id" :value="s.id">
              {{ companyById[s.company_id]?.apelido || '?' }} / {{ s.marketplace }}
            </option>
          </select>
        </div>

        <div>
          <Label>Nome da Integração</Label>
          <Input v-model="draft.name" :placeholder="defaultName" />
        </div>

        <div
          v-if="currentSpec.hint"
          class="border rounded-md p-3 text-xs space-y-1"
          :class="HINT_CLASSES[currentSpec.hint.tone]"
        >
          <p
            v-for="(line, idx) in currentSpec.hint.lines"
            :key="idx"
            v-html="renderHintLine(line)"
          />
        </div>

        <div v-for="f in visibleFields" :key="f.key">
          <Label>
            {{ f.label }}
            <span v-if="f.required && !isEdit" class="text-red-500">*</span>
          </Label>
          <Input
            v-model="draft.creds[f.key]"
            :type="f.type === 'password' ? 'password' : 'text'"
            :placeholder="isEdit ? '(em branco = manter atual)' : (f.placeholder || '')"
          />
        </div>

        <p class="text-xs text-muted-foreground">
          Credenciais armazenadas cifradas (AES-GCM).
        </p>
      </div>

      <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
      <div class="flex justify-end gap-2">
        <Button variant="outline" :disabled="creating" @click="close">Cancelar</Button>
        <Button :disabled="creating || !requiredOk" @click="submitForm">
          {{ creating ? 'salvando…' : (isEdit ? 'Salvar Alterações' : 'Salvar Integração') }}
        </Button>
      </div>
    </div>
  </div>
</template>
