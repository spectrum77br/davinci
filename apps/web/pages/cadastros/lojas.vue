<script setup lang="ts">
// Cadastros › Lojas e-mail / Lojas celular / Lojas servidor (M-148, Harry 28/11/2026): a tela
// Cadastros de antes (/cadastros, a planilha dos cadastros das lojas com Código, ID e uma coluna
// por plataforma) dividida em três sub-abas do grupo Cadastros, uma por tipo: e-mail = `email`,
// celular = `fone`, servidor = `servidor`. Mesma tabela de hoje, só com as linhas do tipo da
// sub-aba e sem a coluna Tipo; saíram "todos tipos", a caixa "provedor" e a opção "domínio" do
// Tipo (o tipo `dominio` continua no banco e no servidor, só não tem sub-aba — 0 cadastros em
// 28/11/2026). Barra: "N cadastro(s)", busca "código / ID", "Atualizar" (era "recarregar") e
// "+ Novo cadastro", que já abre no tipo da sub-aba. Letras do padrão de Cadastros › Produtos
// (título 22px/600, cabeçalho 11px/600 em fundo cinza-claro, células 12px com o Código em mono,
// linhas de 32px, botões btn btn-sm h-7 py-0) e as 11 colunas de plataforma com a mesma largura.
// Os dados vêm do mesmo GET /api/cadastros/grid de antes (todos os tipos; a tela separa) e a
// permissão é a de antes (`cadastro`). Uma página só para as três: o caminho
// /cadastros/<sub-aba> diz qual (definePageMeta.path).
// M-413 (Harry 03/12/2026): o topo é o de Cadastros (components/CadastrosTopo.vue): título
// "Cadastros", as duas fileiras e a barra da esquerda — busca "código / ID" (384px, com lupa) |
// Atualizar | + Novo cadastro | "N cadastro(s)". Saiu o título com o nome da sub-aba. A tabela é a
// de antes; só a moldura muda.
// M-555 (Harry 06/12/2026, pedido do dono; regra 18): incluir e excluir como Estoque › Produtos, com
// a peça comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue), igual nas três
// sub-abas. Saiu a coluna Ações (lápis e lixeira): na frente de cada linha, a caixinha de seleção
// (cabeçalho vazio; só marca). Na barra, da esquerda: código / ID | Atualizar | + Incluir (branco; o
// "+ Novo cadastro" de antes, que sai, com a mesma janela e a mesma trava: só quem edita vê) e, à
// direita, Selecionar todos | lixeira | "48 contas · 0 selecionadas" (as da busca de agora; o ×
// limpa). Trocar a busca, o Atualizar e outra sub-aba limpam a seleção. A lixeira abre "Excluir
// selecionadas" com os vínculos de cada conta, vindos do servidor ("ML jlas2", "sem vínculo"), e o
// aviso de hoje (irreversível; desfaz os vínculos com as plataformas); o Excluir só liga quando os
// vínculos chegam. A rota é POST /api/cadastros/excluir-varios (uma para as três): cada conta pela
// exclusão de hoje; as recusadas continuam marcadas, com o motivo no aviso do fim. Quem inclui é
// quem edita (`cadastro` › editar, como o POST); quem exclui, o de hoje: a lixeira aparecia para
// quem edita e o DELETE confere `cadastro` › excluir — aqui, as duas. Editar: um clique no Código
// (na sub-aba servidor, também no ID) abre a janela do lápis; nas outras células, o duplo clique
// continua.
import { ref, computed } from 'vue'
import { AlertCircle, Loader2, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import {
  MARKETPLACES,
  MARKETPLACE_SHORT,
  type Marketplace,
} from '~/composables/useMarketplaces'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  path: '/cadastros/:aba(lojas-email|lojas-celular|lojas-servidor)',
  middleware: ['permission'],
  permission: { resource: 'cadastro', action: 'view' },
})

// As três sub-abas: o caminho → o tipo do cadastro (o nome vem de lib/navGroups).
const SUBABAS = {
  'lojas-email': 'email',
  'lojas-celular': 'fone',
  'lojas-servidor': 'servidor',
} as const
type SubAba = keyof typeof SUBABAS

type CadastroOut = {
  id: string
  tipo: string
  provedor: string | null
  responsavel_id: string | null
  codigo: string
  label: string | null
  status: string
  obs: string | null
  raw_links: Record<string, string>
}

type Cell = {
  store_id: string
  alias: string | null
  company_apelido: string
  store_status: string
}

type Row = { cadastro: CadastroOut; cells: Record<string, Cell[]> }
type Grid = { marketplaces: string[]; rows: Row[] }

type StoreOut = {
  id: string
  company_id: string
  marketplace: string
  apelido_override: string | null
  status: string
}
type Company = { id: string; apelido: string; razao_social: string }

const { api } = useApi()
const grid = ref<Grid | null>(null)
const stores = ref<StoreOut[]>([])
const companies = ref<Company[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const search = ref('')
const showNew = ref(false)

const canEdit = useCan('cadastro', 'edit')
// M-555: excluir é o de hoje — a lixeira só aparecia para quem edita e o DELETE confere excluir.
const canDelete = useCan('cadastro', 'delete')
const podeExcluir = computed(() => canEdit.value && canDelete.value)

const route = useRoute()
const subAba = computed<SubAba>(() => {
  const a = String(route.params.aba ?? '')
  return (a in SUBABAS ? a : 'lojas-email') as SubAba
})
// O tipo das linhas desta sub-aba.
const tipoDaAba = computed(() => SUBABAS[subAba.value])

// O Tipo do "+ Novo cadastro" e do lápis: sem "domínio" (M-148).
const TIPOS = ['fone', 'email', 'servidor']

async function refresh() {
  loading.value = true
  error.value = null
  try {
    const [g, s, c] = await Promise.all([
      api<Grid>('/api/cadastros/grid'),
      api<StoreOut[]>('/api/stores'),
      api<Company[]>('/api/companies'),
    ])
    grid.value = g
    stores.value = s
    companies.value = c
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}
await refresh()

// As linhas do tipo da sub-aba (na ordem do servidor: por código) e, com a busca, só as que
// têm o texto no Código ou no ID.
const filteredRows = computed(() => {
  if (!grid.value) return []
  let rows = grid.value.rows.filter(r => r.cadastro.tipo === tipoDaAba.value)
  if (search.value) {
    const q = search.value.toLowerCase()
    rows = rows.filter(r =>
      r.cadastro.codigo.toLowerCase().includes(q) ||
      (r.cadastro.label || '').toLowerCase().includes(q)
    )
  }
  return rows
})

// Larguras das colunas (px). As 11 plataformas com a mesma; a tabela nunca fica mais estreita que
// a soma (rola para o lado) e, com mais espaço, as colunas crescem na mesma proporção.
// M-555: saiu Ações (72px); entrou a caixinha de seleção na frente (32px).
const LARGURAS = { selecao: 32, provedor: 96, codigo: 200, id: 120, plataforma: 110 }
// M-757 (Prévia 144, 12/12/2026): uma coluna por plataforma do cadastro Cadastros › Contas › Plataforma, na
// ordem e com o Nome do cadastro (MARKETPLACES e MARKETPLACE_SHORT de useMarketplaces, que lê o usePlataformas):
// plataforma nova = coluna nova. A largura e o número de colunas acompanham a lista quando ela chega.
const larguraTabela = computed(() => LARGURAS.selecao + LARGURAS.provedor + LARGURAS.codigo + LARGURAS.id
  + MARKETPLACES.length * LARGURAS.plataforma)
// A caixinha, Provedor, Código, ID e as plataformas.
const colunas = computed(() => 4 + MARKETPLACES.length)

// ── Excluir várias (M-555, a peça da M-550) ───────────────────────────
// As linhas da peça são as da tela (sub-aba e busca de agora): "48 contas · 0 selecionadas". O nome
// na janela e nas recusadas é o Código.
const lote = rotaDeLote<Row>({
  api,
  url: '/api/cadastros/excluir-varios',
  idDe: (r) => r.cadastro.id,
  corpo: () => ({ tipo: tipoDaAba.value }),
})
const selecao = useSelecaoLote<Row>({
  itens: filteredRows,
  idDe: (r) => r.cadastro.id,
  nomeDe: (r) => r.cadastro.codigo,
  singular: 'conta',
  plural: 'contas',
  genero: 'a',
  // Trocar a busca ou a sub-aba limpa (a releitura depois de uma ação, não).
  limparAo: [search, subAba],
  excluir: {
    pode: podeExcluir,
    // Os vínculos de cada conta ("ML jlas2", "sem vínculo"): o Excluir só liga quando chegam.
    detalhe: lote.detalhe,
    lote: lote.lote,
  },
  // A releitura depois do Excluir (as recusadas continuam marcadas).
  aoTerminar: () => refresh(),
})
// O Atualizar limpa a seleção antes de ler de novo.
async function atualizar() {
  selecao.limpar()
  await refresh()
}

const companyById = computed(() => {
  const m: Record<string, Company> = {}
  for (const c of companies.value) m[c.id] = c
  return m
})

const novoDraft = () => ({ tipo: tipoDaAba.value as string, provedor: '', codigo: '', label: '', obs: '', store_ids: [] as string[] })
const draft = ref(novoDraft())
const creating = ref(false)
const createErr = ref<string | null>(null)

// "+ Novo cadastro" já no tipo da sub-aba.
function abrirNovo() {
  draft.value = novoDraft()
  createErr.value = null
  showNew.value = true
}

function toggleStore(id: string) {
  const i = draft.value.store_ids.indexOf(id)
  if (i >= 0) draft.value.store_ids.splice(i, 1)
  else draft.value.store_ids.push(id)
}

async function createCadastro() {
  creating.value = true
  createErr.value = null
  try {
    const body: Record<string, any> = {
      tipo: draft.value.tipo,
      codigo: draft.value.codigo,
    }
    if (draft.value.provedor) body.provedor = draft.value.provedor
    if (draft.value.label) body.label = draft.value.label
    if (draft.value.obs) body.obs = draft.value.obs
    if (draft.value.store_ids.length) body.store_ids = draft.value.store_ids
    await api('/api/cadastros', { method: 'POST', body })
    showNew.value = false
    draft.value = novoDraft()
    await refresh()
  } catch (e: any) {
    createErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    creating.value = false
  }
}

async function updateAlias(cadastroId: string, storeId: string, currentAlias: string | null, newAlias: string) {
  if ((newAlias || null) === currentAlias) return
  // need full set of links — refetch detail
  try {
    const detail = await api<{ stores: { store_id: string; alias: string | null }[] }>(`/api/cadastros/${cadastroId}`)
    const links = detail.stores.map(l =>
      l.store_id === storeId ? { store_id: l.store_id, alias: newAlias || null } : l
    )
    await api(`/api/cadastros/${cadastroId}/stores`, { method: 'PUT', body: { links } })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

async function unlinkStore(cadastroId: string, storeId: string, label: string) {
  if (!confirm(`desvincular "${label}" deste cadastro?`)) return
  try {
    const detail = await api<{ stores: { store_id: string; alias: string | null }[] }>(`/api/cadastros/${cadastroId}`)
    const links = detail.stores
      .filter(l => l.store_id !== storeId)
      .map(l => ({ store_id: l.store_id, alias: l.alias }))
    await api(`/api/cadastros/${cadastroId}/stores`, { method: 'PUT', body: { links } })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

const editing = ref<CadastroOut | null>(null)
const editDraft = ref({ tipo: 'fone', provedor: '', codigo: '', label: '', obs: '' })
const editLinks = ref<Record<string, { selected: boolean; alias: string }>>({})
const editSubmitting = ref(false)
const editErr = ref<string | null>(null)

async function openEdit(cad: CadastroOut) {
  editing.value = cad
  editDraft.value = {
    tipo: cad.tipo,
    provedor: cad.provedor || '',
    codigo: cad.codigo,
    label: cad.label || '',
    obs: cad.obs || '',
  }
  editErr.value = null
  // load current links
  const links: Record<string, { selected: boolean; alias: string }> = {}
  for (const s of stores.value) links[s.id] = { selected: false, alias: '' }
  try {
    const detail = await api<{ stores: { store_id: string; alias: string | null }[] }>(`/api/cadastros/${cad.id}`)
    for (const l of detail.stores) {
      if (!links[l.store_id]) links[l.store_id] = { selected: false, alias: '' }
      links[l.store_id].selected = true
      links[l.store_id].alias = l.alias || ''
    }
  } catch (e: any) {
    editErr.value = e?.data?.detail?.code || e?.message || 'erro'
  }
  editLinks.value = links
}

function toggleEditStore(id: string) {
  const l = editLinks.value[id]
  if (l) l.selected = !l.selected
}

async function submitEdit() {
  if (!editing.value) return
  editSubmitting.value = true
  editErr.value = null
  try {
    const body: Record<string, any> = {
      tipo: editDraft.value.tipo,
      codigo: editDraft.value.codigo,
      provedor: editDraft.value.provedor || null,
      label: editDraft.value.label || null,
      obs: editDraft.value.obs || null,
    }
    await api(`/api/cadastros/${editing.value.id}`, { method: 'PATCH', body })
    const links = Object.entries(editLinks.value)
      .filter(([, v]) => v.selected)
      .map(([store_id, v]) => ({ store_id, alias: v.alias || null }))
    await api(`/api/cadastros/${editing.value.id}/stores`, { method: 'PUT', body: { links } })
    editing.value = null
    await refresh()
  } catch (e: any) {
    editErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    editSubmitting.value = false
  }
}

// M-555: o fundo da janela de editar fecha no clique, mas não no 2º clique de um duplo clique (quem
// ainda dá duplo clique no Código abre a janela com o 1º e o 2º cairia no fundo dela).
function fecharEdicaoPeloFundo(e: MouseEvent) {
  if (e.detail > 1) return
  editing.value = null
}

// M-555: na sub-aba servidor, o ID também abre a edição (um clique); nas outras, o duplo clique
// edita o ID na célula, como antes.
const idAbreEdicao = computed(() => tipoDaAba.value === 'servidor')

const storesByCompanyMk = computed(() => {
  const out: Record<string, StoreOut[]> = {}
  for (const s of stores.value) {
    const key = companyById.value[s.company_id]?.apelido || '?'
    out[key] ??= []
    out[key].push(s)
  }
  return out
})

function cellLabel(cell: Cell): string {
  // Sempre o nome da conta (account_name) — alias da integração não entra
  // aqui; mantém uma linha por loja por marketplace.
  return cell.company_apelido || cell.alias || ''
}

function cap(s: string | null | undefined): string {
  if (!s) return ''
  return s.charAt(0).toUpperCase() + s.slice(1)
}

// M-555: o Código saiu da edição na célula (um clique nele abre a janela do lápis).
const editingCell = ref<{ rowId: string; field: 'provedor' | 'label' } | null>(null)
const cellDraft = ref('')

function startCellEdit(cad: CadastroOut, field: 'provedor' | 'label') {
  if (!canEdit.value) return
  editingCell.value = { rowId: cad.id, field }
  cellDraft.value = (cad as any)[field] || ''
}

function isEditingCell(cad: CadastroOut, field: 'provedor' | 'label'): boolean {
  return editingCell.value?.rowId === cad.id && editingCell.value?.field === field
}

async function saveCellEdit(cad: CadastroOut) {
  if (!editingCell.value) return
  const field = editingCell.value.field
  const newVal: string | null = cellDraft.value.trim() || null
  const current = (cad as any)[field] ?? null
  if (newVal === current) {
    editingCell.value = null
    return
  }
  try {
    await api(`/api/cadastros/${cad.id}`, { method: 'PATCH', body: { [field]: newVal } })
    editingCell.value = null
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
    editingCell.value = null
  }
}

function cancelCellEdit() {
  editingCell.value = null
}

const vFocus = {
  mounted: (el: HTMLInputElement) => {
    el.focus()
    el.select()
  },
}

function cellClass(cell: Cell): string {
  if (cell.store_status === 'inactive') return 'line-through text-muted-foreground'
  if (cell.store_status === 'closing') return 'bg-amber-500/10 text-amber-400'
  if (cell.store_status === 'banned') return 'text-red-400'
  return ''
}

const resolving = ref<{ cadastroId: string; marketplace: string; rawValue: string } | null>(null)
const resolveStoreId = ref<string>('')
const resolveAlias = ref<string>('')
const resolveSubmitting = ref(false)
const resolveErr = ref<string | null>(null)

const storesForResolveMk = computed<StoreOut[]>(() => {
  if (!resolving.value) return []
  return stores.value.filter(s => s.marketplace === resolving.value!.marketplace)
})

function openResolve(cadastroId: string, marketplace: string, rawValue: string) {
  resolving.value = { cadastroId, marketplace, rawValue }
  resolveStoreId.value = ''
  resolveAlias.value = rawValue
  resolveErr.value = null
}

function onResolveStoreChange() {
  if (!resolveStoreId.value) return
  const s = stores.value.find(x => x.id === resolveStoreId.value)
  if (!s) return
  resolveAlias.value = s.apelido_override || companyById.value[s.company_id]?.apelido || resolveAlias.value
}

async function submitResolve() {
  if (!resolving.value || !resolveStoreId.value) return
  resolveSubmitting.value = true
  resolveErr.value = null
  try {
    const { cadastroId, marketplace } = resolving.value
    await api(`/api/cadastros/${cadastroId}/raw-links/${marketplace}/resolve`, {
      method: 'POST',
      body: { store_id: resolveStoreId.value, alias: resolveAlias.value || null },
    })
    resolving.value = null
    await refresh()
  } catch (e: any) {
    resolveErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    resolveSubmitting.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-413 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): o título
         "Cadastros", as duas fileiras e a barra. Saiu o título com o nome da sub-aba. -->
    <CadastrosTopo>
      <!-- M-755 (11/12/2026): Celular, E-mail e Servidor são abas de Cadastros › Contas (a fileira
           Contas | Celular | E-mail | Plataforma | Servidor), não mais do grupo Cadastros. -->
      <CadastrosContasAbas />
      <!-- M-148: busca código / ID, Atualizar e + Novo cadastro no tamanho da barra da Tabela de
           Preços (botões btn btn-sm h-7 py-0). M-413: da esquerda — busca de 384 × 28px com a
           lupa (em tela menor, a largura que couber) | Atualizar | + Novo cadastro (os dois cheios
           na cor do tema) | "N cadastro(s)" por último, 12px cinza. -->
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="search"
            type="text"
            placeholder="código / ID"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
        <!-- M-555: "+ Incluir" branco (o "+ Novo cadastro" de antes: a mesma janela, só de quem edita). -->
        <button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrirNovo">
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- M-555: à direita, a peça da M-550: Selecionar todos | lixeira | "48 contas · 0 selecionadas" ×.
             Na janela, o aviso de hoje (irreversível; desfaz os vínculos) e, na lista, os vínculos de cada conta. -->
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela>
            <p
              class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
              data-aviso="irreversivel"
            >Esta ação é irreversível e desfaz os vínculos com as plataformas (os de cada conta estão na lista).</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- M-555: o fim da lixeira — "2 excluídas" ou "1 excluída; 1 recusada:" e as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Linhas da mesma altura (h-8). table-fixed + as larguras do colgroup: as 11 plataformas
         ficam com a mesma largura, tenha a célula o nome que tiver.
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas na letra do sistema
         (Código também), tudo no centro e só a 1ª coluna à esquerda, sem linha vertical; uma
         moldura só, a de fora (0,75px, raio 4px). Saíram daqui a borda, o fundo cinza, o hover,
         o mono e a letra própria das células, que venciam as comuns.
         M-413 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 340px; 290 até a M-692, que trouxe a 3ª fileira) e nunca menos de 240px; abaixo
         disso a página rola (aqui só a rolagem de lado, que as 11 plataformas pedem).
         M-555: sem a coluna Ações; na frente, a caixinha de seleção (32px, cabeçalho vazio; o clique
         nela só marca). O Provedor continua à esquerda. Um clique no Código (na sub-aba servidor,
         também no ID) abre a janela do lápis; nas outras células, o duplo clique continua. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]">
      <table class="tabela-padrao w-full table-fixed text-sm border-collapse" :style="{ minWidth: `${larguraTabela}px` }">
        <colgroup>
          <col :style="{ width: `${LARGURAS.selecao}px` }" data-coluna="selecao" />
          <col :style="{ width: `${LARGURAS.provedor}px` }" />
          <col :style="{ width: `${LARGURAS.codigo}px` }" />
          <col :style="{ width: `${LARGURAS.id}px` }" />
          <col v-for="mk in MARKETPLACES" :key="mk" :style="{ width: `${LARGURAS.plataforma}px` }" data-coluna="plataforma" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-2 py-2" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="px-2 py-2 text-left">Provedor</th>
            <th class="px-2 py-2">Código</th>
            <th class="px-2 py-2">ID</th>
            <th v-for="mk in MARKETPLACES" :key="mk" class="px-2 py-2">
              {{ MARKETPLACE_SHORT[mk] }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !grid">
            <td :colspan="colunas" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-for="row in filteredRows" :key="row.cadastro.id" class="h-8" :data-cadastro="row.cadastro.codigo">
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <td class="px-2 py-1 text-left">
              <input
                v-if="isEditingCell(row.cadastro, 'provedor')"
                v-model="cellDraft"
                v-focus
                class="h-6 w-full rounded border border-transparent bg-transparent px-1 text-xs focus:border-input focus:outline-none"
                @blur="saveCellEdit(row.cadastro)"
                @keydown.enter.prevent="saveCellEdit(row.cadastro)"
                @keydown.esc.prevent="cancelCellEdit"
              />
              <span
                v-else
                class="block truncate"
                :title="canEdit ? 'duplo-clique para editar' : (row.cadastro.provedor || '')"
                @dblclick="startCellEdit(row.cadastro, 'provedor')"
              >{{ row.cadastro.provedor || '—' }}</span>
            </td>
            <td class="px-2 py-1">
              <button
                v-if="canEdit"
                type="button"
                class="block w-full truncate cursor-pointer hover:underline"
                :title="`${row.cadastro.codigo} — clique para editar`"
                data-acao="editar"
                @click="openEdit(row.cadastro)"
              >{{ row.cadastro.codigo }}</button>
              <span v-else class="block truncate" :title="row.cadastro.codigo">{{ row.cadastro.codigo }}</span>
            </td>
            <td class="px-2 py-1">
              <input
                v-if="isEditingCell(row.cadastro, 'label')"
                v-model="cellDraft"
                v-focus
                class="h-6 w-full rounded border border-transparent bg-transparent px-1 text-xs focus:border-input focus:outline-none text-center"
                @blur="saveCellEdit(row.cadastro)"
                @keydown.enter.prevent="saveCellEdit(row.cadastro)"
                @keydown.esc.prevent="cancelCellEdit"
              />
              <button
                v-else-if="idAbreEdicao && canEdit"
                type="button"
                class="block w-full truncate cursor-pointer hover:underline"
                :title="`${row.cadastro.label || '—'} — clique para editar`"
                data-acao="editar-id"
                @click="openEdit(row.cadastro)"
              >{{ row.cadastro.label || '—' }}</button>
              <span
                v-else
                class="block truncate"
                :title="canEdit ? 'duplo-clique para editar' : (row.cadastro.label || '')"
                @dblclick="startCellEdit(row.cadastro, 'label')"
              >{{ row.cadastro.label || '—' }}</span>
            </td>
            <td v-for="mk in MARKETPLACES" :key="mk" class="px-2 py-1">
              <div v-if="row.cells[mk]?.length" class="space-y-0.5">
                <div
                  v-for="(cell, idx) in row.cells[mk]"
                  :key="cell.store_id || `${mk}-si-${idx}`"
                  class="flex items-center justify-center gap-1 group/cell"
                  :class="cellClass(cell)"
                >
                  <span
                    class="min-w-0 truncate"
                    :title="canEdit ? `${cellLabel(cell)} — duplo-clique para editar alias` : cellLabel(cell)"
                    @dblclick="canEdit && (() => {
                      const v = prompt('alias', cell.alias || '')
                      if (v !== null) updateAlias(row.cadastro.id, cell.store_id, cell.alias, v)
                    })()"
                  >
                    {{ cellLabel(cell) }}
                  </span>
                  <button
                    v-if="canEdit"
                    type="button"
                    class="shrink-0 opacity-0 group-hover/cell:opacity-100 text-muted-foreground hover:text-red-400 transition"
                    title="desvincular"
                    @click="unlinkStore(row.cadastro.id, cell.store_id, cellLabel(cell))"
                  >
                    <X class="size-3" />
                  </button>
                </div>
              </div>
            </td>
          </tr>
          <tr v-if="!loading && grid && filteredRows.length === 0">
            <td :colspan="colunas" class="text-center py-6 text-xs text-muted-foreground">Nenhum cadastro.</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="showNew" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showNew = false">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Novo cadastro</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showNew = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <Label>Tipo *</Label>
            <select v-model="draft.tipo" class="w-full border rounded px-2 py-1 bg-background">
              <option v-for="t in TIPOS" :key="t" :value="t">{{ cap(t) }}</option>
            </select>
          </div>
          <div>
            <Label>Provedor</Label>
            <Input v-model="draft.provedor" placeholder="tim, vivo, …" />
          </div>
          <div>
            <Label>Código *</Label>
            <Input v-model="draft.codigo" required />
          </div>
          <div>
            <Label>Label</Label>
            <Input v-model="draft.label" />
          </div>
        </div>
        <div>
          <Label>Observação</Label>
          <Input v-model="draft.obs" />
        </div>

        <div>
          <Label>Vincular a contas</Label>
          <div class="border rounded p-2 max-h-64 overflow-auto space-y-2 mt-1">
            <div v-for="(group, apelido) in storesByCompanyMk" :key="apelido">
              <div class="text-xs font-semibold text-muted-foreground">{{ apelido }}</div>
              <label v-for="s in group" :key="s.id" class="flex items-center gap-2 text-xs px-2 py-0.5">
                <input
                  type="checkbox"
                  :checked="draft.store_ids.includes(s.id)"
                  @change="toggleStore(s.id)"
                />
                <span>{{ MARKETPLACE_SHORT[s.marketplace as Marketplace] ?? s.marketplace }} — {{ s.apelido_override || apelido }}</span>
              </label>
            </div>
            <div v-if="!stores.length" class="text-xs text-muted-foreground">nenhuma conta cadastrada</div>
          </div>
        </div>

        <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="creating" @click="showNew = false">cancelar</Button>
          <Button :disabled="creating || !draft.codigo" @click="createCadastro">
            {{ creating ? 'criando…' : 'Criar' }}
          </Button>
        </div>
      </div>
    </div>

    <div v-if="editing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="fecharEdicaoPeloFundo">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Editar cadastro</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="editing = null">
            <X class="size-4" />
          </Button>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <Label>Tipo *</Label>
            <select v-model="editDraft.tipo" class="w-full border rounded px-2 py-1 bg-background">
              <option v-for="t in TIPOS" :key="t" :value="t">{{ cap(t) }}</option>
            </select>
          </div>
          <div>
            <Label>Provedor</Label>
            <Input v-model="editDraft.provedor" placeholder="tim, vivo, …" />
          </div>
          <div>
            <Label>Código *</Label>
            <Input v-model="editDraft.codigo" required />
          </div>
          <div>
            <Label>Label</Label>
            <Input v-model="editDraft.label" />
          </div>
        </div>
        <div>
          <Label>Observação</Label>
          <Input v-model="editDraft.obs" />
        </div>

        <div>
          <Label>Vincular a contas</Label>
          <div class="border rounded p-2 max-h-64 overflow-auto space-y-2 mt-1">
            <div v-for="(group, apelido) in storesByCompanyMk" :key="apelido">
              <div class="text-xs font-semibold text-muted-foreground">{{ apelido }}</div>
              <div v-for="s in group" :key="s.id" class="flex items-center gap-2 text-xs px-2 py-0.5">
                <input
                  type="checkbox"
                  :checked="editLinks[s.id]?.selected"
                  @change="toggleEditStore(s.id)"
                />
                <span class="flex-1">{{ MARKETPLACE_SHORT[s.marketplace as Marketplace] ?? s.marketplace }} — {{ s.apelido_override || apelido }}</span>
                <Input
                  v-if="editLinks[s.id]?.selected"
                  v-model="editLinks[s.id].alias"
                  placeholder="alias"
                  class="h-6 w-32 text-xs"
                />
              </div>
            </div>
            <div v-if="!stores.length" class="text-xs text-muted-foreground">nenhuma conta cadastrada</div>
          </div>
        </div>

        <div v-if="editErr" class="text-sm text-red-500">erro: {{ editErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="editSubmitting" @click="editing = null">cancelar</Button>
          <Button :disabled="editSubmitting || !editDraft.codigo" @click="submitEdit">
            {{ editSubmitting ? 'salvando…' : 'Salvar' }}
          </Button>
        </div>
      </div>
    </div>

    <div v-if="resolving" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="resolving = null">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">
            Vincular {{ MARKETPLACE_SHORT[resolving.marketplace as Marketplace] ?? resolving.marketplace }} → conta
          </h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="resolving = null">
            <X class="size-4" />
          </Button>
        </div>
        <div class="text-xs text-muted-foreground">
          Valor original na planilha: <span class="font-mono">{{ resolving.rawValue }}</span>
        </div>
        <div>
          <Label>Conta</Label>
          <select v-model="resolveStoreId" class="w-full border rounded px-2 py-1 bg-background text-sm" @change="onResolveStoreChange">
            <option value="">— selecione —</option>
            <option v-for="s in storesForResolveMk" :key="s.id" :value="s.id">
              {{ companyById[s.company_id]?.apelido || '?' }}
              <template v-if="s.apelido_override"> ({{ s.apelido_override }})</template>
              — {{ s.status }}
            </option>
          </select>
          <div v-if="!storesForResolveMk.length" class="text-xs text-muted-foreground mt-1">
            nenhuma conta cadastrada nesse marketplace
          </div>
        </div>
        <div>
          <Label>Alias (opcional)</Label>
          <Input v-model="resolveAlias" :placeholder="resolving.rawValue" />
        </div>
        <div v-if="resolveErr" class="text-sm text-red-500">erro: {{ resolveErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="resolveSubmitting" @click="resolving = null">cancelar</Button>
          <Button :disabled="resolveSubmitting || !resolveStoreId" @click="submitResolve">
            {{ resolveSubmitting ? 'vinculando…' : 'Vincular' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
