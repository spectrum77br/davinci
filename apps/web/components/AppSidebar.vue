<script setup lang="ts">
import { computed, nextTick, onMounted, onScopeDispose, ref, watch } from 'vue'
import {
  ContactRound,
  Package, DollarSign, Undo2, Warehouse,
  Settings, BarChart3,
  ClipboardList, ChevronDown, ChevronLeft, ChevronRight,
  Ship, Landmark, Headset,
  ReceiptText, MessagesSquare, Radar, Flag, Inbox, Smartphone, X, Scale, Gavel,
  GitPullRequest, ShoppingCart,
} from 'lucide-vue-next'
import { allowedTabs, destinoDoGrupo, tabRoutes, TABS_CADASTROS, TABS_CONFIGURACOES, TABS_CONTAS, TABS_NF } from '~/lib/navGroups'

const props = withDefaults(defineProps<{ collapsed: boolean; mobile?: boolean; mobileOpen?: boolean }>(), {
  mobile: false,
  mobileOpen: false,
})
const emit = defineEmits<{ (e: 'toggle'): void; (e: 'close'): void }>()
const compact = computed(() => props.collapsed && !props.mobile)
const sidebarElement = ref<HTMLElement | null>(null)
const closeButton = ref<HTMLButtonElement | null>(null)
let previousFocus: HTMLElement | null = null

watch(() => props.mobileOpen, async (open) => {
  if (open) {
    previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    closeButton.value?.focus()
  } else {
    await nextTick()
    if (previousFocus?.isConnected && previousFocus.getClientRects().length) previousFocus.focus()
    previousFocus = null
  }
})

function onMenuKeydown(event: KeyboardEvent) {
  if (!props.mobileOpen) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    emit('close')
    return
  }
  if (event.key !== 'Tab') return
  const elements = Array.from(sidebarElement.value?.querySelectorAll<HTMLElement>(
    'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
  ) ?? []).filter((element) => element.getClientRects().length > 0)
  const first = elements[0]
  const last = elements[elements.length - 1]
  if (!first || !last) return
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

const auth = useAuthStore()
const route = useRoute()
const runtimeConfig = useRuntimeConfig()
const enableMarketing = computed(() => Boolean(runtimeConfig.public.enableMarketing))

// Pulsing red dot on the "Tarefas" row when the current user has open
// tarefas (data_conclusao IS NULL). Polls /api/tarefas/meu-pendente-count
// every 15s + on auth-state change. Independent from the modal so the
// dot stays even after the modal is dismissed.
const { api } = useApi()
// useState: a barra de abas (RouteTabs) mostra a mesma bolinha na aba.
const pendingTarefasCount = useState<number>('davinci.pendentes.tarefas', () => 0)
// M-727: o item Contas (e a aba Pagar) mostra ao administrador as contas a pagar vencidas ou
// vencendo (antes, o item Contas a pagar, com as faturas).
const pendingContasCount = useState<number>('davinci.pendentes.contas', () => 0)
// M-974 (16/12/2026): a contagem e a bolinha da Pagar também para quem vê a aba pelo grupo (financeiro_pagar).
const vePagar = computed(() => auth.isAdmin || auth.user?.permissions?.financeiro_pagar?.view === true)
// M-789: a subaba Insumos de Cadastros › Marketing (e, por ela, Marketing e Cadastros na fileira
// de cima) mostra ao administrador os insumos vencidos ou vencendo até amanhã. Só a fileira de
// abas (RouteTabs) usa: o menu lateral não ganha bolinha (pontoDe não muda).
const pendingInsumosCount = useState<number>('davinci.pendentes.insumos', () => 0)

async function fetchPendingTarefas() {
  if (!auth.user) return
  try {
    const r = await api<{ count: number }>('/api/tarefas/meu-pendente-count')
    pendingTarefasCount.value = r.count ?? 0
  } catch {
    // Silent — the modal's polling will surface real outages.
  }
}

async function fetchPendingContas() {
  if (!auth.user || !vePagar.value) return
  try {
    const r = await api<{ count: number }>('/api/financeiro/contas/vencendo-count')
    pendingContasCount.value = r.count ?? 0
  } catch {
    // Silent.
  }
}

async function fetchPendingInsumos() {
  if (!auth.user || !auth.isAdmin) return
  try {
    const r = await api<{ count: number }>('/api/marketing-insumos/vencendo-count')
    pendingInsumosCount.value = r.count ?? 0
  } catch {
    // Silent.
  }
}

let pendingPoll: ReturnType<typeof setInterval> | null = null
watch(
  () => auth.user?.id ?? null,
  (uid) => {
    if (pendingPoll) {
      clearInterval(pendingPoll)
      pendingPoll = null
    }
    pendingTarefasCount.value = 0
    pendingContasCount.value = 0
    pendingInsumosCount.value = 0
    if (uid && import.meta.client) {
      void fetchPendingTarefas()
      void fetchPendingContas()
      void fetchPendingInsumos()
      pendingPoll = setInterval(() => {
        void fetchPendingTarefas()
        void fetchPendingContas()
        void fetchPendingInsumos()
      }, 15_000)
    }
  },
  { immediate: true },
)
onScopeDispose(() => {
  if (pendingPoll) {
    clearInterval(pendingPoll)
    pendingPoll = null
  }
})

type Item = {
  to: string
  label: string
  icon: any
  // ERP próprio (18/11/2026): página fora do Nuxt (rota /erp do Caddy), abre em nova aba.
  external?: boolean
  resource?: string
  adminOnly?: boolean
  // /atendimento: só quem vem com `atendimento: true` no /me (fase de
  // observação: toda pessoa ativa, menos o operador de estoque).
  atendimentoOnly?: boolean
  // /celulares (09/12/2026): só quem vem com `celulares: true` no /me (o dono e
  // CELULARES_USUARIOS; nem todo admin). M-975 (16/12/2026): o item lê `celulares_ver` (também quem tem a
  // caixinha Celulares Ver do grupo, só para ver a lista).
  celularesOnly?: boolean
  // DaVinci ERP: só quem vem com `erp: true` no /me (por enquanto thorfinn e heisenberg).
  erpOnly?: boolean
  // M-258: com erpOnly, também aparece para quem vem com `erp_movimentacao: true` (só a aba
  // Movimentação do Estoque), menos no gestaoestoque.com.
  erpMovimentacao?: boolean
  pedidos?: boolean
  // Some do menu de quem não tem `view` no `resource` (admin sempre vê). Os
  // itens antigos com `resource` aparecem para todos e a página manda para o
  // 403; o de Garantias (07/10/2026) já nasce escondido de quem não consulta.
  // Prévia 176 (17/12/2026): Compras, Jurídico e Denúncia também ficam escondidos de quem não tem a caixinha.
  soComPermissao?: boolean
  // Com soComPermissao: também aparece pra quem tem `view` num destes recursos.
  tambemCom?: string[]
  featureFlag?: 'marketing'
  // Grupo unificado (lib/navGroups): o item destaca quando QUALQUER rota
  // do grupo está ativa, e some quando o usuário não pode ver nenhuma aba.
  match?: string[]
  // Item que só aparece pra NÃO-admin (Tarefas: o admin chega pela aba de Cadastros › Usuários).
  hideForAdmin?: boolean
  // /mudancas (18/12/2026): só quem vem com `mudancas_ver: true` no /me (os aprovadores e quem tem a caixinha
  // Mudanças do grupo). O administrador tem o item na seção Retirar, como antes.
  mudancasOnly?: boolean
}

// adminOnly (M-960): a seção inteira é só do administrador e diz isso embaixo do título.
type Section = { label?: string; adminOnly?: boolean; items: Item[] }

// Itens de grupo unificado: Cadastros abre a aba de entrada (Categoria de
// venda, M-442) para quem a vê; os outros grupos, e quem não a vê, seguem com a
// primeira aba que o usuário pode ver (admin vê todas). Devolve null quando
// nenhuma — o item some do menu.
function groupItem(
  tabs: typeof TABS_CADASTROS,
  base: { label: string; icon: any },
): Item | null {
  const allowed = allowedTabs(tabs, auth.user as any)
  const to = destinoDoGrupo(tabs, auth.user as any)
  if (!to) return null
  return {
    ...base,
    // Com UMA aba visível não existe "grupo" pra essa pessoa: o item assume
    // o nome da própria página (ex.: só vê Lojas → item vira "Lojas").
    label: allowed.length === 1 ? allowed[0].label : base.label,
    to,
    // Só as abas que a pessoa vê: a aba Tarefas de Configurações é só de admin,
    // e quem não é admin continua com o item Tarefas marcado em /tarefas.
    match: allowed.flatMap(tabRoutes),
  }
}

const itemPedidos: Item = { to: '/erp-pedidos', label: 'Pedidos', icon: ShoppingCart, pedidos: true }
const itemFaturadorUpload: Item = { to: '/nf-cadastros', label: 'Faturador', icon: ReceiptText }

// M-960 (16/12/2026, Prévia 167): as seções e a ordem dos itens são as do dono, não A–Z. O que sobrou fica em
// Retirar, por último e só para o administrador. Quem perdeu o item não perdeu nada além dele: as páginas e as
// permissões continuam as mesmas, pelo endereço e pelos links de sempre.
const sections = computed<Section[]>(() => [
  {
    label: 'Operação',
    items: [
      // 23/11/2026 (Marco): as tabelas de produtos e pedidos do DaVinci ERP aqui dentro, só para quem entra no
      // ERP. M-258: também para quem tem só a aba Movimentação (erp_movimentacao); `erp` já é só de administrador.
      { to: '/erp-produtos', label: 'Estoque', icon: Package, erpOnly: true, erpMovimentacao: true },
      { to: '/marketing', label: 'Marketing', icon: BarChart3, featureFlag: 'marketing' },
      // 13/11/2026: o Faturamento é um botão da Tabela de Preços (/pricing/faturamento; /faturamento
      // redireciona); o item fica marcado em qualquer aba dela.
      // M-527 (06/12/2026): o nome virou "Vendas" (só o nome; rota /pricing e permissão tabela_precos ficam).
      // M-797 (11/12/2026): aponta para /pricing, que abre no Gerente (a 1ª aba); /pricing/tabela continua
      // sendo o link direto de Vendas.
      { to: '/pricing', label: 'Vendas', icon: DollarSign, resource: 'tabela_precos', match: ['/pricing', '/faturamento'] },
      itemPedidos,
      // Atendimento (25/09/2026): conversas de Shopee, ML, TikTok e Amazon numa
      // caixa só, com a resposta sugerida pela IA. Fase de observação
      // (07/10/2026): só leitura, com "Sugerir" e 👍/👎; desde a M-959 vê quem tem a Caixa, as
      // Métricas ou a Garantia no grupo, o administrador e o dono.
      // Só ATENDIMENTO_USUARIOS mexe — a mesma regra da página e da API, pelo
      // /me. Quando a fase acabar, volta para `resource: 'atendimento'` (ver useCan.ts).
      { to: '/atendimento', label: 'Atendimento', icon: Inbox, atendimentoOnly: true },
      { to: '/chamados', label: 'Chamados', icon: MessagesSquare, resource: 'chamados' },
    ],
  },
  {
    label: 'Financeiro',
    items: [
      { to: '/financeiro/valuation', label: 'Valuation', icon: Landmark, adminOnly: true },
      // M-727: um item só, "Contas" (abas Pagar | Receber), no lugar de Contas a pagar e Contas a
      // receber; os endereços antigos levam à aba certa.
      // M-800 (11/12/2026): o item abre o Gerente, a 1ª aba da Contas.
      // M-805 (11/12/2026): o item Consórcio saiu: o Consórcio é a aba Consórcio da Contas. O item
      // Contas aparece também para quem não é administrador e tem o Consórcio "ver"
      // (financeiro_consorcio), e para essa pessoa abre a aba Consórcio, sem bolinha (a contagem das
      // contas vencendo é só do administrador).
      // M-974 (16/12/2026): também com Pagar ou Receber do grupo; leva à 1ª aba da fileira que a pessoa vê (o
      // administrador ao Gerente; os outros a Consórcio, Pagar ou Receber) e a bolinha aparece para quem vê a Pagar.
      {
        to: allowedTabs(TABS_CONTAS, auth.user)[0]?.to ?? '/financeiro/contas/consorcio',
        label: 'Contas', icon: ReceiptText, resource: 'financeiro_consorcio', tambemCom: ['financeiro_pagar', 'financeiro_receber'],
        soComPermissao: true, match: ['/financeiro/contas'],
      },
      // 15/12/2026 (Eduardo): a Conciliação saiu de Operação e veio para cá; a tela e a permissão são as mesmas.
      // 19/10 (Vinicius): a Margem saiu do menu — já é aba da Conciliação. Quem só tem
      // Margem continua chegando por aqui (a página aceita conciliacao OU margem).
      { to: '/conciliacao', label: 'Conciliação', icon: Scale, resource: 'conciliacao', tambemCom: ['margem'], soComPermissao: true },
      // Celulares de prontidão (09/12/2026): a tela do celular da facial, na casa do
      // titular. Só o dono e quem ele pôs em CELULARES_USUARIOS (a mesma regra da página e da API).
      // M-975 (16/12/2026): também quem tem a caixinha Celulares Ver do grupo, só para ver a lista (`celulares_ver`).
      { to: '/celulares', label: 'Celulares', icon: Smartphone, celularesOnly: true },
    ],
  },
  {
    label: 'Suprimentos',
    items: [
      // Certificações saiu do menu em 05/11/2026 (Eduardo: "pode sumir
      // daqui"): fica só como aba de Compras. A rota
      // /financeiro/suprimentos continua abrindo para links antigos.
      // M-517 (05/12/2026): Importação virou "Compras" (só o nome; a rota fica).
      { to: '/importacao', label: 'Compras', icon: Ship, resource: 'importacao', soComPermissao: true },
      // Simulação e DNP saíram em 05/11/2026 (Eduardo: "pode excluir"); as
      // tabelas financeiro_simulacao/dnp_* e a API continuam no banco.
    ],
  },
  {
    label: 'Cadastro',
    items: [
      // Empresas + Cadastros + Lojas + Segmentos viraram abas de um item só;
      // Integrações (com Sincronizações, Alertas e Histórico) também.
      groupItem(TABS_CADASTROS, { label: 'Cadastros', icon: ContactRound }),
      // No portal de estoque o Faturador abre exclusivamente o Upload NF.
      // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): ali ele é só do administrador e de
      // quem tem a tela Faturador liberada no grupo (nf_faturador "ver"); o Controle de Estoque não o abre mais.
      naGestaoEstoque
        ? (auth.isAdmin || auth.user?.permissions?.nf_faturador?.view === true ? itemFaturadorUpload : null)
        : groupItem(TABS_NF, { label: 'Faturador', icon: ReceiptText }),
    ].filter((x): x is Item => x !== null),
  },
  {
    label: 'Ouvidoria',
    items: [
      // Jurídico (11/11/2026): os processos judiciais num lugar só — os casos da Denúncia que
      // foram ao advogado, os chamados encaminhados ao jurídico e os incluídos à mão.
      { to: '/ouvidoria/juridico', label: 'Jurídico', icon: Gavel, resource: 'denuncia', soComPermissao: true },
      // Denúncia (30/09/2026): fiscalização da marca (cópia que o Mac mini da
      // Makisa manda) + o Jurídico que saiu de Chamados. Vinicius: um item só,
      // com abas (Anúncios · Denúncias · Casos · Jurídico), dentro da Ouvidoria.
      { to: '/denuncia', label: 'Denúncia', icon: Flag, resource: 'denuncia', soComPermissao: true },
    ],
  },
  {
    // Os 8 itens, em A–Z, aparecem para todo administrador, e cada página continua com a regra dela: App Uranyx
    // (APP_URANYX_USUARIOS), Mudanças (os aprovadores) e Auditoria de pedidos (o dono) não abrem para os outros.
    label: 'Retirar',
    adminOnly: true,
    items: [
      { to: '/app-uranyx/catalogo', label: 'App Uranyx', icon: Smartphone, match: ['/app-uranyx'] },
      { to: '/margem-audit', label: 'Auditoria de pedidos', icon: ClipboardList },
      // Configurações só tem Faturas: Usuários, Permissões e Tarefas foram para Cadastros › Usuários.
      groupItem(TABS_CONFIGURACOES, { label: 'Configurações', icon: Settings }),
      { to: '/controle-estoque', label: 'Controle de Estoque', icon: Warehouse },
      { to: '/devolucoes', label: 'Devoluções', icon: Undo2 },
      // Notas fiscais é uma aba da Logística (/logistica?tab=notas; /notas-fiscais redireciona).
      { to: '/logistica', label: 'Logística', icon: Headset, match: ['/logistica', '/notas-fiscais'] },
      { to: '/mudancas', label: 'Mudanças', icon: GitPullRequest },
      // Os robôs que vigiam a operação (Vigia de importação…) e as ocorrências que eles abrem.
      { to: '/ouvidoria/robos', label: 'Robôs', icon: Radar },
    ].filter((x): x is Item => x !== null),
  },
  {
    // Sem título, no fim: o item próprio de quem não é administrador (só as tarefas dele).
    // O administrador chega pela aba Tarefas de Cadastros › Usuários.
    // 18/12/2026: e a Mudanças de quem não é administrador e tem a caixinha Mudanças (Ver) do grupo: a seção
    // Retirar, onde o administrador a tem, é só dele.
    items: [
      { to: '/mudancas', label: 'Mudanças', icon: GitPullRequest, hideForAdmin: true, mudancasOnly: true },
      { to: '/tarefas', label: 'Tarefas', icon: ClipboardList, hideForAdmin: true },
    ],
  },
])

// "Operador de estoque" = role !== 'admin' AND has at least one stock tag
// AND has no view permission on any resource other than controle_estoque
// (estoque_produtos, 05/12/2026, is one more tab of the stock screen; estoque_gerente, Eduardo 12/12/2026,
// the Gerente tab of the stock screen, too; tabela_precos_tarefas, M-823 13/12/2026: hidden from the groups
// screen and opens nothing anymore, so it can't take anyone out of the operator view).
// Users who also hold other permissions (margem, devolucoes, etc.) see the
// full sidebar even if they happen to have stock tags assigned.
const isOperator = computed(() => {
  if (auth.isAdmin) return false
  if (!(auth.user?.stock_tags?.length ?? 0)) return false
  const perms = auth.user?.permissions ?? {}
  const hasOtherAccess = Object.entries(perms).some(
    ([key, val]) => key !== 'controle_estoque' && key !== 'estoque_produtos' && key !== 'erp_pedidos' && key !== 'pedidos_manutencao' && key !== 'estoque_gerente' && key !== 'tabela_precos_tarefas' && !/^atendimento_(caixa|metricas|redes|zap)$/.test(key) && (val as any)?.view === true,
  )
  return !hasOtherAccess
})

// M-258: o item "Estoque" para quem tem só a aba Movimentação.
// 11/12/2026 (Eduardo: "não aparece a conferência de estoque para eles"): também no gestaoestoque.com, para quem
// tem o Controle de Estoque "ver" (o portal é só dele, middleware/operator-domain.global.ts): o Estoque do ERP
// com as abas Movimentação e Conferência, na cerca das tags da pessoa.
// O host da requisição (useRequestURL, como o middleware operator-domain): o servidor e o navegador desenham o
// mesmo menu (sem diferença na hidratação). Fora do Nuxt (os testes que montam o menu), o window.
function hostAtual(): string {
  if (typeof useRequestURL === 'function') return String(useRequestURL().hostname ?? '')
  return typeof window !== 'undefined' ? String(window.location?.hostname ?? '') : ''
}
const naGestaoEstoque = hostAtual().toLowerCase().endsWith('gestaoestoque.com')
// 05/12/2026: ou só a aba Produtos de consulta (erp_produtos). 16/12/2026: ou só os Anúncios (erp_anuncios), porque o
// item Produtos do menu virou só do administrador (M-960).
const soMovimentacao = computed(() => auth.user?.erp !== true && (auth.user?.erp_movimentacao === true || auth.user?.erp_produtos === true || auth.user?.erp_anuncios === true)
  && (!naGestaoEstoque || auth.user?.permissions?.controle_estoque?.view === true))

// M-959 (16/12/2026): ou só a subaba Devolução da Pedidos (a linha Devoluções dos grupos: erp_devolucao). M-1015
// (17/12/2026): ou só a subaba Manutenção (a linha Manutenção dos grupos: erp_manutencao).
const soPedidos = computed(() => !naGestaoEstoque && (auth.user?.erp_pedidos === true || auth.user?.erp_devolucao === true || auth.user?.erp_manutencao === true))
// 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): o pessoal de estoque que já vem
// com erp_pedidos (não administrador, Controle de Estoque "ver" + tag) fica com Pedidos, em qualquer domínio
// (middleware/auth.global.ts leva o endereço antigo para /erp-pedidos). 11/12/2026: o item Controle de Estoque
// saiu do menu de todos (ver acima de itemPedidos).
const temPedidos = computed(() => auth.isAdmin || auth.user?.erp_pedidos_estoque === true ||
  auth.user?.permissions?.controle_estoque?.view === true || soPedidos.value || (auth.user?.erp === true && !naGestaoEstoque))

const visibleSections = computed(() => {
  if (isOperator.value) {
    return [
      {
        items: [
          // 11/12/2026: sem o item Controle de Estoque, também com o servidor de antes (sem erp_pedidos): quem
          // ainda tem a página como tela continua chegando a ela pelo início (/), como o auth.global manda.
          ...(temPedidos.value ? [itemPedidos] : []),
          // M-258: o operador de estoque ganha só o item e a página "Estoque" (a aba Movimentação).
          ...(soMovimentacao.value ? [{ to: '/erp-produtos', label: 'Estoque', icon: Package }] : []),
          // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): o Faturador (Upload NF) saiu daqui.
          // Ele é do administrador e de quem tem a tela Faturador liberada no grupo (nf_faturador "ver"), e quem a
          // tem já não é operador: vê o menu inteiro, com o Faturador em Cadastros.
        ],
      },
    ]
  }
  return sections.value
    .filter((s) => !s.adminOnly || auth.isAdmin)
    .map((s) => ({
      ...s,
      items: s.items.filter((it) => {
        if (it.adminOnly && !auth.isAdmin) return false
        if (it.hideForAdmin && auth.isAdmin) return false
        if (it.atendimentoOnly && auth.user?.atendimento !== true) return false
        if (it.celularesOnly && auth.user?.celulares_ver !== true) return false
        if (it.mudancasOnly && auth.user?.mudancas_ver !== true) return false
        if (it.pedidos && !temPedidos.value) return false
        if (it.erpOnly && !(it.erpMovimentacao && soMovimentacao.value) && (naGestaoEstoque || auth.user?.erp !== true)) return false
        if (
          it.soComPermissao && it.resource && !auth.isAdmin
          && ![it.resource, ...(it.tambemCom ?? [])].some((r) => auth.user?.permissions?.[r]?.view === true)
        ) return false
        if (it.featureFlag === 'marketing' && !enableMarketing.value) return false
        return true
      }),
    }))
    .filter((s) => s.items.length > 0)
})

// Bolinha vermelha do item: tarefas pendentes (item Tarefas ou o grupo que a
// contém) e vencimentos em Contas › Pagar (M-727: no item Contas).
function pontoDe(it: Item): string | null {
  const rotas = it.match ?? [it.to]
  const partes: string[] = []
  const t = pendingTarefasCount.value
  const f = pendingContasCount.value
  if (rotas.includes('/tarefas') && t > 0) partes.push(`${t} tarefa${t === 1 ? '' : 's'} pendente${t === 1 ? '' : 's'}`)
  // M-805: o item Contas de quem não é administrador (só a aba Consórcio) fica sem bolinha. M-974: quem vê a Pagar
  // pelo grupo tem a bolinha.
  if (vePagar.value && rotas.includes('/financeiro/contas') && f > 0) partes.push(`${f} conta${f === 1 ? '' : 's'} vencendo`)
  return partes.length ? partes.join(' · ') : null
}

function isActive(it: Item) {
  if (it.to === '/') return route.path === '/'
  const targets = it.match ?? [it.to]
  return targets.some((to) => route.path === to || route.path.startsWith(to + '/'))
}

// ── Grupos recolhíveis ─────────────────────────────────────────────────
// Clicar no título da seção (Operação, Financeiro…) abre/fecha o grupo.
// O que ficou fechado é lembrado no navegador (localStorage) e o grupo
// da página atual reabre sozinho ao navegar pra ela.
const CLOSED_KEY = 'davinci.sidebar.closed'
const closedGroups = ref<string[]>([])

function persistClosed() {
  try {
    localStorage.setItem(CLOSED_KEY, JSON.stringify(closedGroups.value))
  } catch {
    // navegador sem localStorage — só não lembra entre visitas
  }
}

function toggleGroup(label?: string) {
  if (!label) return
  closedGroups.value = closedGroups.value.includes(label)
    ? closedGroups.value.filter((l) => l !== label)
    : [...closedGroups.value, label]
  persistClosed()
}

function isGroupOpen(section: Section) {
  if (!section.label) return true
  return !closedGroups.value.includes(section.label)
}

// Reabre o grupo que contém a rota atual (se estiver fechado).
function openSectionOf(path: string) {
  const label = sections.value.find((s) =>
    s.label && s.items.some((it) =>
      it.to !== '/' && (it.match ?? [it.to]).some((to) => path === to || path.startsWith(to + '/')),
    ),
  )?.label
  if (label && closedGroups.value.includes(label)) {
    closedGroups.value = closedGroups.value.filter((l) => l !== label)
    persistClosed()
  }
}

onMounted(() => {
  try {
    const raw = localStorage.getItem(CLOSED_KEY)
    if (raw) {
      const arr = JSON.parse(raw)
      if (Array.isArray(arr)) closedGroups.value = arr.filter((x): x is string => typeof x === 'string')
    }
  } catch {
    // JSON inválido/localStorage bloqueado — começa tudo aberto
  }
  openSectionOf(route.path)
})

watch(() => route.path, (p) => openSectionOf(p))
</script>

<template>
  <aside
    id="davinci-navigation"
    ref="sidebarElement"
    class="app-sidebar shrink-0 border-r bg-[hsl(var(--sidebar))] text-[hsl(var(--sidebar-foreground))] transition-[width] duration-200 flex-col fixed inset-y-0 left-0 z-50 lg:sticky lg:top-0 lg:bottom-auto lg:left-auto lg:z-30 lg:h-screen"
    :class="[compact ? 'w-[68px]' : 'w-[248px]', props.mobileOpen ? 'flex' : 'hidden lg:flex']"
    :role="props.mobileOpen ? 'dialog' : undefined"
    :aria-modal="props.mobileOpen ? true : undefined"
    :aria-label="props.mobileOpen ? 'Menu principal' : undefined"
    @keydown="onMenuKeydown"
  >
    <div class="sidebar-heading h-14 shrink-0 flex items-center gap-2 px-4 border-b">
      <LogoMark class="size-7 shrink-0" />
      <strong v-if="!compact" class="text-[15px] font-extrabold tracking-tight">DaVinci</strong>
      <button
        ref="closeButton"
        type="button"
        class="ml-auto size-11 grid place-items-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted lg:hidden"
        aria-label="Fechar menu"
        @click="emit('close')"
      >
        <X class="size-5" />
      </button>
      <button
        type="button"
        class="ml-auto hidden lg:block rounded-md p-1 text-muted-foreground hover:text-foreground hover:bg-muted"
        :aria-label="compact ? 'Expandir menu' : 'Recolher menu'"
        @click="emit('toggle')"
      >
        <ChevronLeft v-if="!compact" class="size-4" />
        <ChevronRight v-else class="size-4" />
      </button>
    </div>

    <nav aria-label="Navegação principal" class="flex-1 min-h-0 overflow-y-auto overscroll-contain py-2 space-y-1.5">
      <div v-for="(section, idx) in visibleSections" :key="idx">
        <button
          v-if="section.label && !compact"
          type="button"
          class="w-full flex items-center min-h-10 lg:min-h-0 px-4 py-1 text-[10px] uppercase tracking-[0.12em] font-semibold text-[hsl(var(--sidebar-muted))] hover:text-foreground transition-colors"
          :aria-expanded="isGroupOpen(section)"
          @click="toggleGroup(section.label)"
        >
          <span class="text-left">
            <span class="block">{{ section.label }}</span>
            <span v-if="section.adminOnly" class="block normal-case tracking-normal font-normal">Só administrador vê</span>
          </span>
          <ChevronDown v-if="isGroupOpen(section)" class="size-3 ml-auto" />
          <ChevronRight v-else class="size-3 ml-auto" />
        </button>
        <ul v-show="compact || isGroupOpen(section)" class="px-2 space-y-px">
          <li v-for="it in section.items" :key="it.to">
            <!-- Item ligado na cor do tema (M-236), no Dia e no Noite: fundo --sidebar-active-bg
                 (= --primary), letra e ícone --primary-foreground (brancos; pretos no Amarelo). -->
            <NuxtLink
              :to="it.to"
              :external="it.external"
              :target="it.external ? '_blank' : undefined"
              :rel="it.external ? 'noopener' : undefined"
              :title="compact ? it.label : undefined"
              class="group relative flex items-center gap-2.5 rounded-md px-2.5 h-11 lg:h-8 text-[13px] font-medium transition-colors"
              :aria-current="isActive(it) ? 'page' : undefined"
              @click="props.mobileOpen && emit('close')"
              :class="isActive(it)
                ? 'bg-[hsl(var(--sidebar-active-bg))] text-primary-foreground'
                : 'text-[hsl(var(--sidebar-foreground))] hover:bg-muted'"
            >
              <component :is="it.icon" class="size-4 shrink-0" />
              <span v-if="!compact" class="truncate">{{ it.label }}</span>
              <!-- Solid red dot when this user has pending tarefas.
                   Static (no animation) — the pulsing version was too
                   visually noisy. Expanded layout: right-aligned next
                   to the label. Collapsed: top-right of the icon. -->
              <!-- Pro admin o item Tarefas não existe — a bolinha aparece no
                   item Cadastros (que contém Usuários › Tarefas via `match`). -->
              <span
                v-if="pontoDe(it)"
                :class="compact
                  ? 'absolute top-1 right-1 inline-block size-2.5 rounded-full bg-red-500'
                  : 'ml-auto inline-block size-2.5 rounded-full bg-red-500'"
                :title="pontoDe(it) ?? undefined"
              />
            </NuxtLink>
          </li>
        </ul>
      </div>
    </nav>

    <div v-if="!compact" class="sidebar-account shrink-0 border-t p-3 text-[11px] text-muted-foreground">
      <!-- M-954 (15/12/2026): quem está logado aparece só com o nome; sem nome, "—", nunca o e-mail. -->
      <div class="font-medium text-foreground truncate" data-menu-pessoa>{{ auth.user?.name?.trim() || '—' }}</div>
    </div>
  </aside>
</template>

<style scoped>
@media (max-width: 1023px) {
  .app-sidebar {
    width: min(20rem, calc(100vw - 3rem));
    height: 100vh;
    height: 100dvh;
    padding-top: env(safe-area-inset-top);
    padding-left: env(safe-area-inset-left);
  }
  .sidebar-account {
    padding-bottom: max(0.75rem, env(safe-area-inset-bottom));
  }
}
@media (max-width: 1023px) and (max-height: 500px) and (orientation: landscape) {
  .sidebar-heading { height: 3rem; }
  .sidebar-account {
    padding-top: 0.5rem;
    padding-bottom: max(0.5rem, env(safe-area-inset-bottom));
  }
}
</style>
