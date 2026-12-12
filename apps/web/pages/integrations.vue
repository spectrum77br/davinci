<script setup lang="ts">
// M-570 (07/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como Estoque ›
// Produtos, com a peça comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue).
// Saíram o lápis e a lixeira de cada cartão: a caixinha de seleção fica no canto de cima à esquerda
// do cartão (só marca) e clicar no cartão (ou no nome) abre a mesma edição do lápis, só para quem
// tem integracoes/edit. Os botões do cartão (testar, Autorizar, Modo férias, envio de estoque e de
// preços) ficam iguais e não abrem a edição nem marcam. Na barra, filtro | Atualizar | + Incluir
// (branco, no lugar do "Nova (manual)": a mesma janela; sem integracoes/edit, desligado com a dica)
// e, à direita, Selecionar todos | lixeira | "46 integrações · 0 selecionadas" ×. A lixeira (sem
// integracoes/delete, desligada com a dica) abre "Excluir selecionadas" com cada marcada como
// "Shopee · Barbosa" e o aviso das credenciais; só o Excluir chama o servidor (POST
// /api/integrations/excluir-varios: cada uma pela exclusão de hoje). As recusadas seguem marcadas,
// com o motivo. A seleção não fica guardada: o filtro, a aba Automações e o Atualizar limpam.
import { TABS_INTEGRACOES } from '~/lib/navGroups'
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Plus, RefreshCw, Zap, Search, KeyRound } from 'lucide-vue-next'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { usePlataformas } from '~/composables/usePlataformas'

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

// M-778 (11/12/2026): o nome que aparece (título do grupo, cartão, Excluir e busca) é o Nome do
// cadastro de Plataforma (Cadastros › Contas): "Mercado Livre" virou "ML", "TikTok Shop" virou
// "TikTok". Estes textos ficam só para o Bling (ERP, não é marketplace: fixo) e para o código que não
// está no cadastro (o texto de hoje). O código continua a chave de tudo.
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
const plataformas = usePlataformas()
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
// M-778: o servidor desenha os grupos na ordem da reserva de plataformas; no navegador a lista do
// cadastro chega antes da hidratação, e a hidratação corrige o texto, mas não as classes (selo
// "falhou" verde, "Férias ON" sem destaque no cartão de outra plataforma). Depois de montar, a
// chave dos grupos muda e eles são redesenhados com a ordem certa (como a Conciliação na M-764).
const montado = ref(false)
onMounted(() => {
  montado.value = true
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

// M-778: o nome da plataforma como aparece na tela.
function nomePlataforma(codigo: string): string {
  if (codigo === 'bling') return PLATFORM_LABELS.bling!
  return plataformas.nome(codigo, PLATFORM_LABELS[codigo] || codigo)
}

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
      nomePlataforma(i.platform), // M-778: o Nome do cadastro (e o código, acima)
      i.status,
      store?.marketplace,
      store?.apelido_override,
      company?.apelido,
      company?.razao_social,
    ].filter(Boolean).join(' ').toLowerCase()
    return hay.includes(q)
  })
})

// M-778 (11/12/2026): a ordem dos grupos é a do cadastro de Plataforma (Temu antes de TikTok); depois
// o Bling (ERP); por último os códigos fora do cadastro, em A–Z pelo texto de hoje. Só aparecem os
// grupos com integração.
function ordenarGrupos(codigos: string[]): string[] {
  const cadastro = plataformas.lista().map((p) => p.codigo)
  const faixa = (c: string) => (c === 'bling' ? 1 : cadastro.includes(c) ? 0 : 2)
  return [...codigos].sort((a, b) =>
    faixa(a) - faixa(b)
    || (faixa(a) === 0 ? cadastro.indexOf(a) - cadastro.indexOf(b) : 0)
    || nomePlataforma(a).localeCompare(nomePlataforma(b), 'pt-BR', { sensitivity: 'base' })
    || a.localeCompare(b))
}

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
  // headers in the cadastro order (M-778) instead of the JS object key order.
  return ordenarGrupos(Object.keys(map)).map(k => ({ platform: k, items: map[k]! }))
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
// M-570: clicar no cartão (ou no nome) abre a edição do lápis de antes, só para quem tem
// integracoes/edit. O clique na caixinha, num botão do cartão (testar, Autorizar, Modo férias,
// envio de estoque e de preços) ou num link não edita; nem o arrastar para copiar um texto.
function abrirCartao(i: Integration, e: MouseEvent) {
  if (!canEdit.value) return
  const alvo = e.target as Element | null
  if (alvo?.closest?.('a, button, input, select, textarea, label, [data-caixa-selecao]')) return
  if (window.getSelection?.()?.toString()) return
  openEdit(i)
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

// ── M-570: incluir e excluir várias (a peça da M-550) ─────────────────
// Os cartões à vista, na ordem da tela (seções por plataforma e, dentro, A–Z): o contador conta
// eles (com o filtro), o Selecionar todos marca eles e a janela lista nessa ordem.
const visiveis = computed(() => grouped.value.flatMap((g) => g.items))
// Cada marcada como no cartão: "Shopee · Barbosa" (M-778: o Nome do cadastro, "ML · Barbosa").
const nomeIntegracao = (i: Integration) => `${nomePlataforma(i.platform)} · ${i.name}`
const rotaLote = rotaDeLote<Integration>({ api, url: '/api/integrations/excluir-varios', idDe: (i) => i.id })
const selecao = useSelecaoLote<Integration>({
  itens: visiveis,
  idDe: (i) => i.id,
  nomeDe: nomeIntegracao,
  singular: 'integração',
  plural: 'integrações',
  genero: 'a',
  // Não fica guardada: mudar o filtro ou ir para Automações limpa (o Atualizar também, abaixo).
  limparAo: [filter, tab],
  excluir: {
    pode: canDelete,
    dica: 'Sem permissão para excluir integrações',
    lote: rotaLote.lote,
  },
  aoTerminar: () => refresh(),
})
// O Atualizar limpa a seleção e relê (a releitura depois do Excluir não limpa as recusadas).
function atualizar() {
  selecao.limpar()
  return refresh()
}
</script>

<template>
  <div class="integrations-page min-w-0 space-y-4">
    <!-- M-417 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): "Cadastros", as três
         fileiras e a barra numa linha. Saiu o título Integrações (o nome já está nas abas). -->
    <CadastrosTopo>
      <RouteTabs :tabs="TABS_INTEGRACOES" sub />
      <!-- M-241 (02/12/2026): Integrações | Automações no padrão das abas do tema (globals.css:
           .abas-padrao, .aba-padrao e .aba-ativa): botões de 34px, a ativa na cor do tema. -->
      <div class="abas-padrao">
        <button
          class="aba-padrao"
          :class="{ 'aba-ativa': tab === 'integracoes' }"
          @click="tab = 'integracoes'"
        >
          Integrações
        </button>
        <button
          class="aba-padrao"
          :class="{ 'aba-ativa': tab === 'automacoes' }"
          @click="tab = 'automacoes'"
        >
          Automações
        </button>
      </div>
      <template v-if="tab === 'integracoes'" #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="filter"
            type="search"
            placeholder="filtrar integrações..."
            aria-label="Filtrar integrações"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
          />
        </div>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" /> Atualizar
        </button>
        <!-- M-570: "+ Incluir" (branco) no lugar do "Nova (manual)": abre a mesma janela. Sem
             integracoes/edit fica desligado, com a dica (antes sumia). -->
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!canEdit"
          :title="canEdit ? undefined : 'Sem permissão para incluir integrações'"
          data-acao="incluir"
          @click="showNew = true"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- M-570: à direita, a peça: Selecionar todos | lixeira | "46 integrações · 0
             selecionadas" ×. Na janela, embaixo das marcadas, o aviso das credenciais. -->
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela>
            <p class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive" data-aviso="credenciais">
              Estas são as credenciais de acesso às plataformas. Depois de excluir, a conta deixa de se comunicar com a plataforma até ser incluída e autorizada de novo.
            </p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <!-- 16px da barra ao primeiro grupo (o topo tira 3px quando há barra). -->
    <div v-if="tab === 'integracoes'" class="space-y-4 pt-[3px]">
    <div v-if="oauthBanner" class="text-sm text-green-400 border border-green-500/40 rounded p-2">
      {{ oauthBanner }}
    </div>
    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>
    <!-- M-570: o fim da lixeira — "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div v-for="group in grouped" :key="(montado ? 'grupo-' : 'grupo-servidor-') + group.platform" class="space-y-2">
      <h2 class="font-bold text-xs uppercase tracking-wide text-foreground/80 border-b border-border pb-1">
        {{ nomePlataforma(group.platform).toUpperCase() }}
        <span class="font-normal text-muted-foreground normal-case">
          {{ group.items.length }} conta{{ group.items.length > 1 ? 's' : '' }}
        </span>
      </h2>
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        <!-- M-570: a caixinha no canto do cartão (só marca); clicar no cartão edita (integracoes/edit). -->
        <div
          v-for="i in group.items"
          :key="i.id"
          class="integration-card relative min-w-0 border rounded-md p-3 space-y-2"
          :class="{ 'cursor-pointer hover:bg-muted/20': canEdit }"
          :data-integracao="i.id"
          @click="abrirCartao(i, $event)"
        >
          <div class="flex flex-wrap items-center gap-2 pl-5">
            <!-- No canto de cima à esquerda do cartão (ele é o `relative`). Fica dentro da 1ª linha
                 para o espaço entre as linhas do cartão (space-y-2) não mudar. -->
            <SelecaoLoteCaixa :selecao="selecao" :item="i" canto />
            <span class="text-xs uppercase font-mono">{{ nomePlataforma(i.platform) }}</span>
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
    </div>

    <AutomacoesPanel v-else />
  </div>
</template>

<style scoped>
@media (max-width: 639px) {
  .integration-actions :deep(button) { min-height: 2.5rem; height: auto; max-width: 100%; white-space: normal; }
  .integration-actions :deep(button svg) { flex-shrink: 0; }
  .integration-error { white-space: normal; overflow-wrap: anywhere; }
}
</style>
