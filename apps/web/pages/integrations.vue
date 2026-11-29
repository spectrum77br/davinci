<script setup lang="ts">
import { TABS_CADASTROS, TABS_INTEGRACOES } from '~/lib/navGroups'
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { SquarePen, Plus, RefreshCw, Trash2, Zap, Search, KeyRound } from 'lucide-vue-next'

definePageMeta({ middleware: ['permission'], permission: { resource: 'integracoes', action: 'view' } })

type Platform = 'bling' | 'ml' | 'shopee' | 'amazon' | 'tiktok' | 'temu' | 'magalu' | 'carrefour'

type Integration = {
  id: string
  user_id: string
  store_id: string | null
  company_id: string | null
  platform: Platform
  name: string
  status: string
  token_expires_at: string | null
  last_test_at: string | null
  last_test_ok: boolean | null
  last_error: string | null
  vacation_mode: boolean
  carrefour_stock_write_enabled?: boolean
  carrefour_price_write_enabled?: boolean
  temu_stock_write_enabled?: boolean
  temu_loja?: string | null
  created_at: string
  updated_at: string
}

type Company = { id: string; apelido: string; razao_social: string }
type Store = {
  id: string; company_id: string; marketplace: string; status: string;
  apelido_override: string | null; integration_id: string | null
}

const PLATFORM_LABELS: Record<string, string> = {
  bling: 'Bling (ERP)',
  ml: 'Mercado Livre',
  shopee: 'Shopee',
  amazon: 'Amazon',
  tiktok: 'TikTok Shop',
  temu: 'Temu',
  magalu: 'Magalu',
  carrefour: 'Carrefour',
}

const { api } = useApi()
const items = ref<Integration[]>([])
const carrefourChecks = ref<Record<string, { checkedAt: string; cached: boolean }>>({})
type CarrefourWrites = { linked: number; pending: number; review: number; confirmed: number; blocked: boolean; last_error: string | null }
const carrefourWrites = ref<Record<string, CarrefourWrites | null>>({})
const companies = ref<Company[]>([])
const stores = ref<Store[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const testingId = ref<string | null>(null)
// Temu: resumo do último "testar" OK, mostrado no próprio cartão (loja,
// validade e aviso de permissões). Só campos que o servidor já libera: nunca
// token nem segredo. Fica até o próximo teste da conta (some ao recarregar).
type TemuTesteResumo = { texto: string; avisos: string[]; pronto: boolean }
const temuTeste = ref<Record<string, TemuTesteResumo>>({})
function resumoTesteTemu(info: Record<string, any> | null | undefined): TemuTesteResumo {
  const partes = [`Teste OK: conta ${info?.mall_id || '(não informada)'}`]
  if (info?.expira_em_texto) partes.push(`token vale até ${info.expira_em_texto}`)
  const avisos = Array.isArray(info?.avisos) ? info!.avisos.filter((a: unknown) => typeof a === 'string' && a) : []
  return { texto: partes.join('; ') + '.', avisos, pronto: info?.pronto_para_estoque === true }
}
// Cooldown CF do Bling por integração (epoch de fim). Enquanto ativo o
// botão "testar" fica desabilitado com contagem regressiva — não adianta
// bater na API (re-armaria o cooldown).
const cooldownUntil = ref<Record<string, number>>({})
const nowTs = ref(Math.floor(Date.now() / 1000))
let _cooldownTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  _cooldownTimer = setInterval(() => { nowTs.value = Math.floor(Date.now() / 1000) }, 1000)
})
onUnmounted(() => { if (_cooldownTimer) clearInterval(_cooldownTimer) })
function cooldownLeft(id: string): number {
  const until = cooldownUntil.value[id]
  return until ? Math.max(0, until - nowTs.value) : 0
}
const showNew = ref(false)
const filter = ref('')

const canEdit = useCan('integracoes', 'edit')
const canDelete = useCan('integracoes', 'delete')
const isAdmin = useIsAdmin()

async function refresh() {
  loading.value = true
  error.value = null
  try {
    const [i, c, s] = await Promise.all([
      api<Integration[]>('/api/integrations'),
      api<Company[]>('/api/companies'),
      api<Store[]>('/api/stores'),
    ])
    items.value = i
    companies.value = c
    stores.value = s
    const writeStates = await Promise.all(i.filter(x => x.platform === 'carrefour').map(async x => {
      try { return [x.id, await api<CarrefourWrites>(`/api/integrations/${x.id}/carrefour-writes`)] as const }
      catch { return [x.id, null] as const }
    }))
    carrefourWrites.value = Object.fromEntries(writeStates)
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}
await refresh()

const companyById = computed(() => Object.fromEntries(companies.value.map(c => [c.id, c])))
const storeById = computed(() => Object.fromEntries(stores.value.map(s => [s.id, s])))

const filtered = computed(() => {
  const q = filter.value.trim().toLowerCase()
  if (!q) return items.value
  return items.value.filter(i => {
    const store = i.store_id ? storeById.value[i.store_id] : null
    const company = i.company_id ? companyById.value[i.company_id] : null
    const hay = [
      i.name,
      i.platform,
      PLATFORM_LABELS[i.platform],
      i.status,
      store?.marketplace,
      store?.apelido_override,
      company?.apelido,
      company?.razao_social,
    ].filter(Boolean).join(' ').toLowerCase()
    return hay.includes(q)
  })
})

// Display order for the platform headers — alphabetical by long name with
// the most-used marketplaces first; everything else falls through alphabetically.
const PLATFORM_ORDER: string[] = [
  'ml', 'shopee', 'amazon', 'tiktok', 'temu', 'aliexpress', 'shein', 'magalu', 'carrefour', 'site', 'bling',
]

const grouped = computed(() => {
  const map: Record<string, Integration[]> = {}
  for (const i of filtered.value) {
    const key = i.platform || 'outras'
    map[key] ??= []
    map[key].push(i)
  }
  // Sort each group by integration name (alpha, pt-BR, case-insensitive).
  for (const arr of Object.values(map)) {
    arr.sort((a, b) =>
      (a.name || '').localeCompare(b.name || '', 'pt-BR', { sensitivity: 'base' })
    )
  }
  // Return as ordered array of {platform, items} so the template can render
  // headers in PLATFORM_ORDER instead of the JS object key order.
  const keys = Object.keys(map)
  keys.sort((a, b) => {
    const ai = PLATFORM_ORDER.indexOf(a)
    const bi = PLATFORM_ORDER.indexOf(b)
    if (ai === -1 && bi === -1) return a.localeCompare(b)
    if (ai === -1) return 1
    if (bi === -1) return -1
    return ai - bi
  })
  return keys.map(k => ({ platform: k, items: map[k] }))
})

async function testIntegration(i: Integration) {
  testingId.value = i.id
  try {
    const r = await api<{
      ok: boolean; detail: string | null
      code?: string; ttl_seconds?: number; retry_after_epoch?: number
      info?: { cached?: boolean; checked_at?: number; [k: string]: any } | null
    }>(
      `/api/integrations/${i.id}/test`,
      { method: 'POST' }
    )
    if (i.platform === 'carrefour') {
      const checks = { ...carrefourChecks.value }
      const checkedAt = r.info?.checked_at
      if (typeof checkedAt === 'number' && Number.isFinite(checkedAt) && checkedAt > 0) {
        checks[i.id] = { checkedAt: new Date(checkedAt * 1000).toISOString(), cached: r.info?.cached === true }
      } else {
        delete checks[i.id]
      }
      carrefourChecks.value = checks
    }
    if (i.platform === 'temu') {
      const resumos = { ...temuTeste.value }
      if (r.ok) resumos[i.id] = resumoTesteTemu(r.info)
      else delete resumos[i.id]
      temuTeste.value = resumos
    }
    if (r.code === 'bling_cf_cooldown_active' && r.retry_after_epoch) {
      cooldownUntil.value = { ...cooldownUntil.value, [i.id]: r.retry_after_epoch }
      error.value = r.detail || 'Bling em cooldown (Cloudflare rate-limit). Tente mais tarde.'
      return
    }
    if (r.code === 'bling_reauth_needed') {
      error.value = r.detail || 'Reconectar Bling — refresh_token expirou'
      await refresh()
      return
    }
    if (r.code === 'carrefour_credentials_changed') {
      await refresh()
      error.value = r.detail || 'A chave do Carrefour mudou. Teste novamente.'
      return
    }
    if (!r.ok) error.value = `teste falhou: ${r.detail || 'erro'}`
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  } finally {
    testingId.value = null
  }
}

const editing = ref<Integration | null>(null)
function openEdit(i: Integration) {
  editing.value = i
  showNew.value = true
}
function onModalClose(open: boolean) {
  showNew.value = open
  if (!open) editing.value = null
}

// Platforms that connect via integration-bound OAuth "login" (the seller logs
// into their own app). Same start/callback shape — endpoint keyed by platform.
const OAUTH_LOGIN_PLATFORMS: Platform[] = ['tiktok', 'ml', 'shopee', 'magalu']
const OAUTH_START_TITLES: Partial<Record<Platform, string>> = {
  ml: 'Iniciar OAuth no Mercado Livre',
  tiktok: 'Iniciar OAuth no TikTok Partner Center',
  shopee: 'Iniciar OAuth na Shopee (auth_partner)',
  magalu: 'Iniciar OAuth no ID Magalu',
}
const OAUTH_AUTHORIZE_LABELS: Partial<Record<Platform, string>> = {
  ml: 'Autorizar no Mercado Livre',
  tiktok: 'Autorizar no TikTok',
  shopee: 'Autorizar na Shopee',
  magalu: 'Autorizar no Magalu',
}
const authorizingId = ref<string | null>(null)
async function authorizeOAuth(i: Integration) {
  authorizingId.value = i.id
  try {
    const r = await api<{ url: string; state: string }>(
      `/api/integrations/${i.platform}/start?integrationId=${i.id}&origin=${encodeURIComponent(window.location.origin)}`,
    )
    if (r?.url) window.location.href = r.url
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'authorize_failed'
  } finally {
    authorizingId.value = null
  }
}

async function deleteIntegration(i: Integration) {
  if (!confirm(`Excluir integração ${i.name}?`)) return
  try {
    await api(`/api/integrations/${i.id}`, { method: 'DELETE' })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

const vacationId = ref<string | null>(null)
const carrefourWriteId = ref<string | null>(null)
async function toggleCarrefourWrite(i: Integration, kind: 'stock' | 'price') {
  const field = kind === 'stock' ? 'carrefour_stock_write_enabled' : 'carrefour_price_write_enabled'
  const enabled = !i[field]
  const label = kind === 'stock' ? 'estoque' : 'preços'
  if (enabled && !confirm(
    `Habilitar envio de ${label} para "${i.name}"?\n\n`
    + 'Os próximos envios dos produtos vinculados poderão atualizar os anúncios desta conta. '
    + 'O Carrefour processa as alterações antes de confirmar o resultado.'
  )) return
  carrefourWriteId.value = i.id
  error.value = null
  try {
    await api(`/api/integrations/${i.id}`, { method: 'PATCH', body: { [field]: enabled } })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'Não foi possível alterar o envio.'
  } finally {
    carrefourWriteId.value = null
  }
}

// Temu (24/11/2026): o envio de ESTOQUE do DaVinci para a conta nasce
// desligado; só o administrador liga. Desligado, o DaVinci lê e vincula os
// anúncios, mas não envia nada. Preço da Temu ainda não é enviado.
const temuWriteId = ref<string | null>(null)
// O servidor só liga depois de um "testar" OK do token atual (loja local do
// Brasil, com as permissões de estoque) e na mesma loja de antes.
const TEMU_WRITE_ERRORS: Record<string, string> = {
  temu_teste_necessario: 'Clique em "testar" (e veja o teste passar) antes de ligar o envio de estoque.',
  temu_loja_nao_pronta: 'O último teste não liberou o envio: a conta precisa ser local do Brasil e o token precisa das permissões de estoque (Product Management).',
  temu_loja_diferente: 'O token testado é de outra conta Temu. Para outra conta, crie outra integração.',
  temu_token_vencido: 'O token da Temu venceu: gere outro no Seller Center, salve e teste.',
}
async function toggleTemuStockWrite(i: Integration) {
  const enabled = !i.temu_stock_write_enabled
  if (enabled && !confirm(
    `Ligar o envio de estoque do DaVinci para "${i.name}"`
    + (i.temu_loja ? ` (conta Temu ${i.temu_loja})` : '') + '?\n\n'
    + 'A partir de agora, cada mudança de estoque dos produtos vinculados será enviada para a Temu. '
    + 'Se o Bling também envia estoque para esta conta, desligue lá para não ter dois enviando.'
  )) return
  temuWriteId.value = i.id
  error.value = null
  try {
    await api(`/api/integrations/${i.id}/temu-writes`, { method: 'PUT', body: { stock_write_enabled: enabled } })
    await refresh()
  } catch (e: any) {
    const code = e?.data?.detail?.code
    error.value = `${i.name}: ${(code && TEMU_WRITE_ERRORS[code]) || code || 'Não foi possível alterar o envio.'}`
  } finally {
    temuWriteId.value = null
  }
}

async function toggleVacation(i: Integration) {
  const turningOn = !i.vacation_mode
  if (turningOn && !confirm(
    `Ativar modo férias em "${i.name}"?\n\n`
    + 'O DaVinci vai PARAR de enviar estoque para esta conta '
    + '(o anúncio mantém o estoque atual). Preço, pedidos e anúncios continuam normais.'
  )) return
  vacationId.value = i.id
  try {
    await api(`/api/integrations/${i.id}`, {
      method: 'PATCH',
      body: { vacation_mode: turningOn },
    })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  } finally {
    vacationId.value = null
  }
}

function fmtDate(s: string | null) {
  if (!s) return '—'
  return new Date(s).toLocaleString('pt-BR')
}

function carrefourCheck(i: Integration) {
  const check = carrefourChecks.value[i.id]
  // A key update clears last_test_at. Never show the old key's cached result.
  if (i.platform !== 'carrefour' || !i.last_test_at || !check) return null
  return new Date(i.last_test_at).getTime() === new Date(check.checkedAt).getTime() ? check : null
}

function statusClass(i: Integration) {
  if (i.last_test_ok === true) return 'border-green-500 text-green-400'
  if (i.last_test_ok === false) return 'border-red-500 text-red-400'
  return 'border-muted text-muted-foreground'
}

const route = useRoute()
const oauthBanner = computed(() => route.query.oauth === 'ok' ? `OAuth concluído (${route.query.platform})` : null)

// Abas: "Integrações" (contas de marketplace) e "Automações" (catálogo das
// rotinas/crons do sistema — registro manual pra visibilidade). Começa em
// Automações se a URL vier com ?tab=automacoes.
const tab = ref<'integracoes' | 'automacoes'>(
  route.query.tab === 'automacoes' ? 'automacoes' : 'integracoes',
)
</script>

<template>
  <div class="integrations-page min-w-0 space-y-4">
    <RouteTabs :tabs="TABS_CADASTROS" />
    <RouteTabs :tabs="TABS_INTEGRACOES" sub />
    <h1 class="text-2xl font-semibold">Integrações</h1>

    <div class="flex items-center gap-1 border-b border-border">
      <button
        class="px-3 h-9 text-sm font-medium border-b-2 -mb-px transition-colors"
        :class="tab === 'integracoes'
          ? 'border-primary text-foreground'
          : 'border-transparent text-muted-foreground hover:text-foreground'"
        @click="tab = 'integracoes'"
      >
        Integrações
      </button>
      <button
        class="px-3 h-9 text-sm font-medium border-b-2 -mb-px transition-colors"
        :class="tab === 'automacoes'
          ? 'border-primary text-foreground'
          : 'border-transparent text-muted-foreground hover:text-foreground'"
        @click="tab = 'automacoes'"
      >
        Automações
      </button>
    </div>

    <template v-if="tab === 'integracoes'">
    <div class="integration-toolbar grid grid-cols-2 items-center gap-2 sm:flex sm:flex-wrap sm:gap-3">
      <Button size="sm" variant="ghost" :disabled="loading" @click="refresh">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <div class="integration-search relative col-span-2 row-start-1 min-w-0 w-full sm:ml-auto sm:w-72">
        <Search class="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
        <input
          v-model="filter"
          type="search"
          placeholder="filtrar integrações…"
          aria-label="Filtrar integrações"
          class="w-full h-9 rounded-lg border bg-muted/40 pl-9 pr-3 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring focus:bg-background"
        />
      </div>
      <Button v-if="canEdit" size="sm" @click="showNew = true">
        <Plus class="size-4 mr-1" /> Nova (manual)
      </Button>
    </div>

    <div v-if="oauthBanner" class="text-sm text-green-400 border border-green-500/40 rounded p-2">
      {{ oauthBanner }}
    </div>
    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>

    <div v-for="group in grouped" :key="group.platform" class="space-y-2">
      <h2 class="font-bold text-xs uppercase tracking-wide text-foreground/80 border-b border-border pb-1">
        {{ (PLATFORM_LABELS[group.platform] || group.platform).toUpperCase() }}
        <span class="font-normal text-muted-foreground normal-case">
          {{ group.items.length }} conta{{ group.items.length > 1 ? 's' : '' }}
        </span>
      </h2>
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        <div v-for="i in group.items" :key="i.id" class="integration-card min-w-0 border rounded-md p-3 space-y-2">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs uppercase font-mono">{{ PLATFORM_LABELS[i.platform] }}</span>
            <span
              v-if="i.vacation_mode"
              class="text-xs px-2 py-0.5 rounded border border-amber-500 text-amber-400 bg-amber-500/10"
              title="Modo férias ativo — estoque não é enviado para esta conta"
            >
              FÉRIAS
            </span>
            <span class="text-xs px-2 py-0.5 rounded border ml-auto" :class="statusClass(i)">
              {{ i.last_test_ok === null ? 'não testado'
                 : i.last_test_ok ? 'ok' : 'falhou' }}
            </span>
          </div>
          <div class="break-words font-medium">{{ i.name }}</div>
          <p v-if="i.platform === 'carrefour'" class="text-xs text-muted-foreground">
            Estoque: {{ i.carrefour_stock_write_enabled ? 'envio habilitado' : 'envio desativado' }}.
            Preços: {{ i.carrefour_price_write_enabled ? 'envio habilitado' : 'envio desativado' }}.
            As alterações ficam pendentes até a confirmação do Carrefour.
          </p>
          <p v-if="i.platform === 'temu'" class="text-xs text-muted-foreground">
            <template v-if="i.temu_loja">Conta Temu {{ i.temu_loja }}. </template>
            Estoque: {{ i.temu_stock_write_enabled ? 'envio habilitado' : 'envio desativado (só lê e vincula)' }}.
            Preços: ainda não enviados (falta a liberação da Temu).
          </p>
          <div v-if="i.platform === 'temu' && temuTeste[i.id]" class="text-xs space-y-0.5">
            <p class="text-green-600">{{ temuTeste[i.id]!.texto }}</p>
            <p v-for="(a, k) in temuTeste[i.id]!.avisos" :key="k" class="text-amber-600">Atenção: {{ a }}</p>
            <p v-if="!i.temu_stock_write_enabled" class="text-muted-foreground">
              {{ temuTeste[i.id]!.pronto
                ? 'Pronta para ligar o envio de estoque.'
                : (temuTeste[i.id]!.avisos.length
                  ? 'Ainda não dá para ligar o envio de estoque (veja o aviso acima).'
                  : 'Ainda não dá para ligar o envio de estoque (a Temu não informou a conta).') }}
            </p>
          </div>
          <div v-if="i.platform === 'carrefour'" class="text-xs text-muted-foreground">
            <template v-if="carrefourWrites[i.id]">
              {{ carrefourWrites[i.id]!.linked }} anúncios vinculados ·
              {{ carrefourWrites[i.id]!.pending }} envios pendentes ·
              {{ carrefourWrites[i.id]!.review }} para conferir ·
              {{ carrefourWrites[i.id]!.confirmed }} confirmados.
              <p v-if="!carrefourWrites[i.id]!.linked">Vincule os anúncios aos produtos para sincronizar estoque e preços.</p>
              <p v-if="carrefourWrites[i.id]!.blocked" class="text-amber-600">Envios pausados: uma carga anterior precisa ser conferida no Carrefour.</p>
              <p v-else-if="carrefourWrites[i.id]!.review" class="text-amber-600">Há alterações não confirmadas. Confira o histórico de sincronização antes de reenviar.</p>
            </template>
            <template v-else>Não foi possível consultar a fila de envios.</template>
          </div>
          <div class="break-words text-xs text-muted-foreground space-y-0.5">
            <div v-if="i.store_id">
              conta: <code>{{ storeById[i.store_id]?.marketplace }}</code> /
              {{ storeById[i.store_id]?.apelido_override
                  || companyById[storeById[i.store_id]?.company_id || '']?.apelido || '?' }}
            </div>
            <div v-if="i.token_expires_at">token expira: {{ fmtDate(i.token_expires_at) }}</div>
            <div v-if="i.last_test_at">
              {{ i.platform === 'carrefour' ? 'verificação Carrefour' : 'testada' }}:
              {{ fmtDate(carrefourCheck(i)?.checkedAt || i.last_test_at) }}
              <span v-if="carrefourCheck(i)?.cached"> · resultado armazenado, sem nova consulta</span>
            </div>
            <div v-if="i.last_error" class="integration-error text-red-400 truncate" :title="i.last_error">
              erro: {{ i.last_error }}
            </div>
          </div>
          <div class="integration-actions flex gap-2 pt-1 flex-wrap">
            <Button size="sm" variant="outline" :disabled="testingId === i.id || cooldownLeft(i.id) > 0" @click="testIntegration(i)">
              <Zap class="size-3 mr-1" /> {{ cooldownLeft(i.id) > 0
                ? `Aguardando cooldown (${Math.ceil(cooldownLeft(i.id) / 60)}m)`
                : (testingId === i.id ? 'testando…' : 'testar') }}
            </Button>
            <Button
              v-if="canEdit && OAUTH_LOGIN_PLATFORMS.includes(i.platform)"
              size="sm"
              variant="outline"
              :disabled="authorizingId === i.id"
              :title="OAUTH_START_TITLES[i.platform]"
              @click="authorizeOAuth(i)"
            >
              <KeyRound class="size-3 mr-1" />
              {{ authorizingId === i.id
                ? 'redirecionando…'
                : OAUTH_AUTHORIZE_LABELS[i.platform] }}
            </Button>
            <Button
              v-if="canEdit && i.platform !== 'bling'
                && (i.platform !== 'carrefour' || i.carrefour_stock_write_enabled)
                && (i.platform !== 'temu' || i.temu_stock_write_enabled)"
              size="sm"
              :variant="i.vacation_mode ? 'default' : 'outline'"
              :disabled="vacationId === i.id"
              :title="i.vacation_mode
                ? 'Modo férias ativo — clique para retomar o envio de estoque'
                : 'Ativar modo férias — para de enviar estoque para esta conta'"
              @click="toggleVacation(i)"
            >
              {{ vacationId === i.id ? '…' : (i.vacation_mode ? 'Férias ON' : 'Modo férias') }}
            </Button>
            <template v-if="canEdit && i.platform === 'carrefour'">
              <Button size="sm" variant="outline" :disabled="carrefourWriteId === i.id" @click="toggleCarrefourWrite(i, 'stock')">
                {{ i.carrefour_stock_write_enabled ? 'Desativar envio de estoque' : 'Habilitar envio de estoque' }}
              </Button>
              <Button size="sm" variant="outline" :disabled="carrefourWriteId === i.id" @click="toggleCarrefourWrite(i, 'price')">
                {{ i.carrefour_price_write_enabled ? 'Desativar envio de preços' : 'Habilitar envio de preços' }}
              </Button>
            </template>
            <Button
              v-if="isAdmin && i.platform === 'temu'"
              size="sm"
              variant="outline"
              :disabled="temuWriteId === i.id"
              @click="toggleTemuStockWrite(i)"
            >
              {{ temuWriteId === i.id ? '…' : (i.temu_stock_write_enabled ? 'Desativar envio de estoque' : 'Habilitar envio de estoque') }}
            </Button>
            <Button v-if="canEdit" size="sm" variant="ghost" :aria-label="`Editar integração ${i.name}`" title="editar" @click="openEdit(i)">
              <SquarePen class="size-4" />
            </Button>
            <Button v-if="canDelete" size="sm" variant="ghost" :aria-label="`Excluir integração ${i.name}`" @click="deleteIntegration(i)">
              <Trash2 class="size-3" />
            </Button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="!loading && items.length === 0" class="text-muted-foreground text-sm">
      nenhuma integração — conecte via OAuth na página da empresa, ou crie manualmente.
    </div>
    <div v-else-if="!loading && filtered.length === 0" class="text-muted-foreground text-sm">
      nenhuma integração corresponde ao filtro “{{ filter }}”.
    </div>

    <IntegrationFormModal
      :open="showNew"
      :stores="stores"
      :companies="companies"
      :editing="editing"
      @update:open="onModalClose"
      @created="refresh"
      @updated="refresh"
    />
    </template>

    <AutomacoesPanel v-else />
  </div>
</template>

<style scoped>
@media (max-width: 639px) {
  .integration-toolbar > button { min-width: 0; min-height: 2.5rem; }
  .integration-actions :deep(button) { min-height: 2.5rem; height: auto; max-width: 100%; white-space: normal; }
  .integration-actions :deep(button svg) { flex-shrink: 0; }
  .integration-error { white-space: normal; overflow-wrap: anywhere; }
}
</style>
