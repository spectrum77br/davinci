<script setup lang="ts">
import { TABS_USUARIOS } from '~/lib/navGroups'
import { computed, ref } from 'vue'
import { Plus, RefreshCw, X, Bot, Copy, Check, KeyRound, Loader2 } from 'lucide-vue-next'
import { isoToday } from '~/lib/date'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

const { api } = useApi()
const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)

type Tarefa = {
  id: string
  responsavel_id: string
  responsavel_name: string | null
  responsavel_email: string | null
  data_inicio: string
  data_conclusao: string | null
  tarefa: string
  observacao: string | null
  created_by: string | null
  created_at: string
  updated_at: string
}

type UserOption = {
  id: string
  email: string
  name: string | null
}

const rows = ref<Tarefa[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

const users = ref<UserOption[]>([])
const filterResponsavel = ref<string>('all')

const filteredRows = computed(() => {
  if (!isAdmin.value || filterResponsavel.value === 'all') return rows.value
  return rows.value.filter((t) => t.responsavel_id === filterResponsavel.value)
})

// ---- M-559 (06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como
// Estoque › Produtos, pela peça comum da M-550 (composables/useSelecaoLote.ts; como usar:
// components/SelecaoLote.LEIAME.md). Caixinha na frente de cada linha (marca sem abrir a janela da
// tarefa); "+ Incluir" (branco) na barra, no lugar do "Nova tarefa" (a mesma janela, para quem via
// o "Nova tarefa": administrador); à direita, Selecionar todos | lixeira | "61 tarefas · 0
// selecionadas" ×. A lixeira exclui as marcadas pela rota de lote (POST
// /api/tarefas/excluir-varios: cada uma passa pela mesma exclusão do "deletar" de hoje, que saiu
// da janela da tarefa). Quem pode excluir = quem via o "deletar" (administrador); os outros veem a
// lixeira e as caixinhas desligadas, com a dica. Sem detalhe por tarefa (o Excluir liga assim que
// a janela abre); a janela lista as marcadas (tarefa · responsável) e pergunta como o "deletar"
// perguntava. Não guarda seleção: trocar o responsável ou recarregar limpa. As recusadas seguem
// marcadas, com o motivo.
const responsavelDe = (t: Tarefa) => t.responsavel_name || t.responsavel_email || '—'
function resumoTarefa(texto: string, limite = 100): string {
  const t = (texto || '').replace(/\s+/g, ' ').trim()
  return t.length <= limite ? t : `${t.slice(0, limite - 1).trimEnd()}…`
}
const rotaLote = rotaDeLote<Tarefa>({ api, url: '/api/tarefas/excluir-varios', idDe: (t) => t.id })
const selecao = useSelecaoLote<Tarefa>({
  itens: filteredRows,
  idDe: (t) => t.id,
  nomeDe: (t) => `${resumoTarefa(t.tarefa)} · ${responsavelDe(t)}`,
  singular: 'tarefa',
  plural: 'tarefas',
  genero: 'a', // "61 tarefas · 0 selecionadas", "2 excluídas"
  limparAo: [filterResponsavel],
  excluir: { pode: isAdmin, dica: 'Só administrador', lote: rotaLote.lote },
  aoTerminar: () => refresh(),
})

// O recarregar de hoje; agora também limpa a seleção.
async function recarregar() {
  selecao.limpar()
  await refresh()
}

// ---- Botão do canto da linha (17/11/2026): "Concluir" marca a tarefa como feita
// (conclusão = hoje, BRT); "Concluída" volta para pendente, com confirmação. Antes
// só dava abrindo a tarefa e digitando a data. Só admin: a API só deixa admin mudar
// a data de conclusão (quem não é admin só edita a observação).
const toasts = useToasts()
// A mesma contagem da bolinha do menu (AppSidebar busca a cada 15 s): some na hora.
const minhasPendentes = useState<number>('davinci.pendentes.tarefas', () => 0)
const marcando = ref<string | null>(null)

async function alternarFeita(t: Tarefa) {
  if (!isAdmin.value || marcando.value) return
  const feita = Boolean(t.data_conclusao)
  if (feita && !confirm('Voltar esta tarefa para pendente?')) return
  marcando.value = t.id
  try {
    const atualizada = await api<Tarefa>(`/api/tarefas/${t.id}`, {
      method: 'PATCH',
      body: { data_conclusao: feita ? null : isoToday() },
    })
    // Atualiza a linha no lugar (sem recarregar a lista nem pular de posição).
    const i = rows.value.findIndex((r) => r.id === t.id)
    if (i >= 0) rows.value[i] = { ...rows.value[i], ...atualizada }
    if (t.responsavel_id === auth.user?.id) {
      minhasPendentes.value = Math.max(0, minhasPendentes.value + (feita ? 1 : -1))
    }
  } catch (e: any) {
    toasts.error('Não deu para marcar a tarefa', e?.data?.detail?.code || e?.message || 'erro')
  } finally {
    marcando.value = null
  }
}

async function refresh() {
  loading.value = true
  error.value = null
  try {
    rows.value = await api<Tarefa[]>('/api/tarefas')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

async function loadUsers() {
  if (!isAdmin.value || users.value.length > 0) return
  try {
    type UserList = { items: { id: string; email: string; name: string | null }[] }
    const r = await api<UserList>('/api/users?per_page=200')
    users.value = r.items.map((u) => ({ id: u.id, email: u.email, name: u.name }))
  } catch (e: any) {
    // Non-fatal: the picker will just be empty.
    error.value = e?.data?.detail?.code || e?.message || 'erro ao carregar usuários'
  }
}

// ---- Conector do Claude (admin): link secreto que liga o chat do Claude de
// uma pessoa ao DaVinci — ela dita a tarefa por áudio e cai aqui.
type Conector = {
  id: string
  user_id: string
  user_nome: string | null
  nome: string
  url: string | null
  criado_por: string | null
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
  ultimo_erro: string | null
}
const showConector = ref(false)
const conectores = ref<Conector[]>([])
const conectorErr = ref<string | null>(null)
const conectorBusy = ref(false)
const conectorDraft = ref({ user_id: '', nome: '' })
const conectorNovoUrl = ref<string | null>(null)
const conectorNovoId = ref<string | null>(null)
const copiado = ref(false)

async function openConector() {
  showConector.value = true
  conectorErr.value = null
  conectorNovoUrl.value = null
  await loadUsers()
  await loadConectores()
}

async function loadConectores() {
  try {
    conectores.value = await api<Conector[]>('/api/claude-conector')
  } catch (e: any) {
    conectorErr.value = e?.data?.detail?.code || e?.message || 'erro'
  }
}

async function criarConector() {
  if (!conectorDraft.value.user_id || !conectorDraft.value.nome.trim()) return
  conectorBusy.value = true
  conectorErr.value = null
  try {
    const c = await api<Conector>('/api/claude-conector', {
      method: 'POST',
      body: { user_id: conectorDraft.value.user_id, nome: conectorDraft.value.nome.trim() },
    })
    conectorNovoUrl.value = c.url
    conectorNovoId.value = c.id
    conectorDraft.value = { user_id: '', nome: '' }
    await loadConectores()
  } catch (e: any) {
    const code = e?.data?.detail?.code
    conectorErr.value = code === 'user_not_found' ? 'pessoa não encontrada ou inativa' : code || e?.message || 'erro'
  } finally {
    conectorBusy.value = false
  }
}

async function revogarConector(c: Conector) {
  if (!confirm(`Revogar o conector "${c.nome}" de ${c.user_nome || ''}? O Claude dessa pessoa para de criar tarefas.`)) return
  conectorBusy.value = true
  try {
    await api(`/api/claude-conector/${c.id}`, { method: 'DELETE' })
    if (conectorNovoId.value === c.id) conectorNovoUrl.value = null
    await loadConectores()
  } catch (e: any) {
    conectorErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    conectorBusy.value = false
  }
}

async function copiarUrl(url: string) {
  try {
    await navigator.clipboard.writeText(url)
    copiado.value = true
    setTimeout(() => (copiado.value = false), 2000)
  } catch {
    /* sem clipboard: o usuário seleciona o texto */
  }
}

function fmtDataHora(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// ---- Gerentes do OpenBot (admin; Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot): a
// janela é toda do components/GerentesPortaSenhas.vue (a senha não passa por aqui, só a digital dela).
const showGerentes = ref(false)

await refresh()
if (isAdmin.value) await loadUsers()

// ---- Create modal (admin only) ----
const showNew = ref(false)
const draft = ref<{ responsavel_id: string; data_inicio: string; tarefa: string }>({
  responsavel_id: '',
  data_inicio: isoToday(),
  tarefa: '',
})
const creating = ref(false)
const createErr = ref<string | null>(null)

function openNew() {
  draft.value = {
    responsavel_id: '',
    data_inicio: isoToday(),
    tarefa: '',
  }
  createErr.value = null
  showNew.value = true
}

async function createTarefa() {
  if (!draft.value.responsavel_id || !draft.value.data_inicio || !draft.value.tarefa.trim()) {
    createErr.value = 'preencha responsável, data início e descrição'
    return
  }
  creating.value = true
  createErr.value = null
  try {
    await api('/api/tarefas', {
      method: 'POST',
      body: {
        responsavel_id: draft.value.responsavel_id,
        data_inicio: draft.value.data_inicio,
        tarefa: draft.value.tarefa.trim(),
      },
    })
    showNew.value = false
    await refresh()
  } catch (e: any) {
    createErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    creating.value = false
  }
}

// ---- Edit modal (admin: all fields; user: only observacao) ----
const editing = ref<Tarefa | null>(null)
const editDraft = ref<{
  responsavel_id: string
  data_inicio: string
  data_conclusao: string
  tarefa: string
  observacao: string
}>({
  responsavel_id: '',
  data_inicio: '',
  data_conclusao: '',
  tarefa: '',
  observacao: '',
})
const saving = ref(false)
const editErr = ref<string | null>(null)

function openEdit(t: Tarefa) {
  editing.value = t
  editDraft.value = {
    responsavel_id: t.responsavel_id,
    data_inicio: t.data_inicio,
    data_conclusao: t.data_conclusao || '',
    tarefa: t.tarefa,
    observacao: t.observacao || '',
  }
  editErr.value = null
}

async function saveEdit() {
  if (!editing.value) return
  saving.value = true
  editErr.value = null
  try {
    const body: Record<string, any> = {}
    if (isAdmin.value) {
      body.responsavel_id = editDraft.value.responsavel_id
      body.data_inicio = editDraft.value.data_inicio
      body.data_conclusao = editDraft.value.data_conclusao || null
      body.tarefa = editDraft.value.tarefa.trim()
      body.observacao = editDraft.value.observacao || null
    } else {
      body.observacao = editDraft.value.observacao || null
    }
    await api(`/api/tarefas/${editing.value.id}`, { method: 'PATCH', body })
    editing.value = null
    await refresh()
  } catch (e: any) {
    editErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    saving.value = false
  }
}

function fmtDate(s: string | null) {
  if (!s) return '—'
  // s is YYYY-MM-DD; parse as local date to avoid TZ shift.
  const [y, m, d] = s.split('-').map((n) => Number(n))
  if (!y || !m || !d) return s
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}

function userLabel(u: UserOption) {
  return u.name ? `${u.name} (${u.email})` : u.email
}
</script>

<template>
  <div class="space-y-4">
    <!-- 09/12/2026 (Marco): Tarefas saiu de Configurações e virou a 3ª aba de Cadastros › Usuários
         (Usuários | Usuários grupos | Tarefas). O topo de Cadastros é só de administrador, que é
         quem vê essas abas; os outros seguem com o item Tarefas do menu, sem barra e com o título. -->
    <CadastrosTopo v-if="isAdmin"><RouteTabs :tabs="TABS_USUARIOS" sub /></CadastrosTopo>
    <!-- M-559: à esquerda, recarregar | + Incluir | Todos responsáveis | Conector do Claude (o
         "+ Incluir" branco, no tamanho da barra do molde, abre a janela do "Nova tarefa" de hoje,
         que saiu da direita); à direita, a peça da M-550: Selecionar todos | lixeira | contador.
         14/12/2026: + Gerentes do OpenBot, depois do Conector. -->
    <div class="flex flex-wrap items-center gap-3">
      <h1 v-if="!isAdmin" class="text-[22px] font-semibold tracking-[-0.55px]">Tarefas</h1>
      <Button size="sm" variant="ghost" :disabled="loading" data-acao="recarregar" @click="recarregar">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <button v-if="isAdmin" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="openNew">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <select
        v-if="isAdmin"
        v-model="filterResponsavel"
        class="border rounded-md px-2 py-1 text-sm bg-background"
        data-filtro="responsavel"
      >
        <option value="all">Todos responsáveis</option>
        <option v-for="u in users" :key="u.id" :value="u.id">{{ u.name || u.email }}</option>
      </select>
      <Button v-if="isAdmin" size="sm" variant="outline" @click="openConector">
        <Bot class="size-4 mr-1" /> Conector do Claude
      </Button>
      <Button v-if="isAdmin" size="sm" variant="outline" data-acao="gerentes-openbot" @click="showGerentes = true">
        <KeyRound class="size-4 mr-1" /> Gerentes do OpenBot
      </Button>
      <SelecaoLoteBarra :selecao="selecao" />
    </div>

    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>

    <!-- M-559: o fim da lixeira — "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Desktop table
         M-242 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro; à
         esquerda só a 1ª coluna (Responsável) e os textos compridos (Tarefa e Observação, no
         cabeçalho também), sem linha vertical; o cabeçalho não quebra linha, como hoje (o
         whitespace-nowrap vai em cada th: a classe comum põe white-space: normal direto no th);
         uma moldura só, a de fora (0,75px, raio 4px). Saíram o fundo cinza e o alinhamento do
         cabeçalho, o traço e o hover da linha e o cinza/alinhamento à direita das
         células, que venciam os comuns. Ficam a linha apagada da tarefa feita, o selo "pendente",
         o botão Concluir/Concluída (verde) e o "nenhuma tarefa". A tabela da janela do Conector
         do Claude não muda.
         M-559: a caixinha virou a 1ª coluna (32px: a caixinha de 16px ocupa a célula); o
         Responsável continua à esquerda com text-left, cabeçalho e célula (não é mais a 1ª
         coluna, que o tema põe à esquerda). -->
    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[900px]">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção"></th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Responsável</th>
            <th class="px-3 py-2 whitespace-nowrap">Data início</th>
            <th class="px-3 py-2 whitespace-nowrap">Data conclusão</th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Tarefa</th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Observação</th>
            <th v-if="isAdmin" class="px-3 py-2 whitespace-nowrap">Feita?</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="t in filteredRows"
            :key="t.id"
            class="cursor-pointer"
            :class="{ 'opacity-60': t.data_conclusao }"
            @click="openEdit(t)"
          >
            <td class="px-2 py-2" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="t" />
            </td>
            <td class="px-3 py-2 whitespace-nowrap text-left">{{ t.responsavel_name || t.responsavel_email || '—' }}</td>
            <td class="px-3 py-2 whitespace-nowrap">{{ fmtDate(t.data_inicio) }}</td>
            <td class="px-3 py-2 whitespace-nowrap">
              <span v-if="t.data_conclusao">{{ fmtDate(t.data_conclusao) }}</span>
              <span v-else class="text-xs px-2 py-0.5 rounded border border-amber-500 text-amber-400">pendente</span>
            </td>
            <td class="px-3 py-2 text-left">{{ t.tarefa }}</td>
            <td class="px-3 py-2 text-left">{{ t.observacao || '—' }}</td>
            <td v-if="isAdmin" class="px-3 py-2 whitespace-nowrap">
              <button
                type="button"
                data-concluir
                class="inline-flex items-center gap-1.5 rounded-md border px-2.5 h-8 text-xs font-medium transition-colors disabled:opacity-50"
                :class="t.data_conclusao
                  ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-700 hover:bg-emerald-500/25 dark:text-emerald-300'
                  : 'text-muted-foreground hover:bg-muted hover:text-foreground'"
                :disabled="marcando === t.id"
                :aria-pressed="Boolean(t.data_conclusao)"
                :title="t.data_conclusao
                  ? `Feita em ${fmtDate(t.data_conclusao)}. Clique para voltar a pendente.`
                  : 'Marcar como feita (conclusão hoje)'"
                @click.stop="alternarFeita(t)"
              >
                <Loader2 v-if="marcando === t.id" class="size-3.5 animate-spin" />
                <Check v-else class="size-3.5" />
                {{ t.data_conclusao ? 'Concluída' : 'Concluir' }}
              </button>
            </td>
          </tr>
          <tr v-if="!loading && filteredRows.length === 0">
            <td :colspan="isAdmin ? 7 : 6" class="px-3 py-6 text-center text-muted-foreground">nenhuma tarefa</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile cards -->
    <div class="md:hidden space-y-2">
      <div
        v-for="t in filteredRows"
        :key="t.id"
        class="border rounded-md p-3 space-y-2 hover:bg-muted/20 cursor-pointer"
        :class="{ 'opacity-60': t.data_conclusao }"
        @click="openEdit(t)"
      >
        <div class="flex items-start gap-2">
          <SelecaoLoteCaixa :selecao="selecao" :item="t" class="mt-0.5" />
          <div class="flex-1 min-w-0">
            <div class="font-medium truncate">{{ t.tarefa }}</div>
            <div class="text-xs text-muted-foreground truncate">{{ t.responsavel_name || t.responsavel_email || '—' }}</div>
          </div>
          <button
            v-if="isAdmin"
            type="button"
            data-concluir
            class="shrink-0 inline-flex items-center gap-1.5 rounded-md border px-2.5 h-9 text-xs font-medium transition-colors disabled:opacity-50"
            :class="t.data_conclusao
              ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-700 hover:bg-emerald-500/25 dark:text-emerald-300'
              : 'text-muted-foreground hover:bg-muted hover:text-foreground'"
            :disabled="marcando === t.id"
            :aria-pressed="Boolean(t.data_conclusao)"
            :title="t.data_conclusao
              ? `Feita em ${fmtDate(t.data_conclusao)}. Clique para voltar a pendente.`
              : 'Marcar como feita (conclusão hoje)'"
            @click.stop="alternarFeita(t)"
          >
            <Loader2 v-if="marcando === t.id" class="size-3.5 animate-spin" />
            <Check v-else class="size-3.5" />
            {{ t.data_conclusao ? 'Concluída' : 'Concluir' }}
          </button>
          <span
            v-else-if="!t.data_conclusao"
            class="text-[10px] px-1.5 py-0.5 rounded border border-amber-500 text-amber-400 shrink-0"
          >pendente</span>
        </div>
        <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
          <div><span class="text-muted-foreground">Início:</span> {{ fmtDate(t.data_inicio) }}</div>
          <div><span class="text-muted-foreground">Concl.:</span> {{ fmtDate(t.data_conclusao) }}</div>
        </div>
        <div v-if="t.observacao" class="text-xs">
          <span class="text-muted-foreground">Obs.:</span> {{ t.observacao }}
        </div>
      </div>
      <div v-if="!loading && filteredRows.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
        nenhuma tarefa
      </div>
    </div>

    <!-- Conector do Claude (admin) -->
    <div v-if="showConector" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showConector = false">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold flex items-center gap-2"><Bot class="size-5" /> Conector do Claude</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showConector = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="text-sm text-muted-foreground space-y-1">
          <p>
            Gera um link secreto que liga o Claude de uma pessoa ao DaVinci: ela dita a tarefa por áudio no
            chat do Claude e a tarefa entra nesta aba, com ela como responsável (ou com quem ela citar).
          </p>
          <p>
            <b>Como a pessoa ativa (uma vez, pelo computador):</b> claude.ai → <b>Personalizar → Conectores →
            Adicionar conector personalizado</b> → colar o link → em autenticação escolher <b>"Nenhuma"</b>.
            No celular o conector aparece sozinho depois; na conversa, ative-o no botão “+” → Conectores.
            Na primeira tarefa o Claude pede permissão — tocar em <b>"Permitir sempre"</b>.
            Em conta de empresa (Team/Enterprise), quem adiciona é o administrador da organização.
          </p>
          <p>O link aparece <b>uma única vez</b>, ao gerar. Se perder, revogue e gere outro.</p>
        </div>

        <div class="grid gap-3 sm:grid-cols-[1fr_1fr_auto] items-end">
          <div>
            <Label>Pessoa</Label>
            <select v-model="conectorDraft.user_id" class="w-full h-9 rounded-md border bg-background px-2 text-sm">
              <option value="">— selecione —</option>
              <option v-for="u in users" :key="u.id" :value="u.id">{{ userLabel(u) }}</option>
            </select>
          </div>
          <div>
            <Label>Nome do conector</Label>
            <Input v-model="conectorDraft.nome" placeholder="ex.: Celular do chefe" />
          </div>
          <Button :disabled="conectorBusy || !conectorDraft.user_id || !conectorDraft.nome.trim()" @click="criarConector">
            Gerar link
          </Button>
        </div>

        <div v-if="conectorNovoUrl" class="rounded-md border border-emerald-500/40 bg-emerald-500/10 p-3 space-y-2">
          <div class="text-sm font-medium">Link gerado — mande para a pessoa colar no app do Claude:</div>
          <div class="flex items-center gap-2">
            <code class="text-xs break-all flex-1 select-all">{{ conectorNovoUrl }}</code>
            <Button size="sm" variant="outline" @click="copiarUrl(conectorNovoUrl)">
              <Copy class="size-4 mr-1" /> {{ copiado ? 'copiado!' : 'copiar' }}
            </Button>
          </div>
          <div class="text-xs text-muted-foreground">
            Quem tiver este link consegue criar tarefas em nome dessa pessoa. Se vazar, revogue abaixo e gere outro.
          </div>
        </div>

        <div v-if="conectorErr" class="text-sm text-red-500">erro: {{ conectorErr }}</div>

        <div class="border rounded-md overflow-x-auto">
          <table class="w-full text-sm">
            <thead class="bg-muted/40 text-left">
              <tr class="whitespace-nowrap">
                <th class="px-3 py-2">Pessoa</th>
                <th class="px-3 py-2">Conector</th>
                <th class="px-3 py-2">Criado</th>
                <th class="px-3 py-2">Por</th>
                <th class="px-3 py-2">Último uso</th>
                <th class="px-3 py-2">Situação</th>
                <th class="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="c in conectores" :key="c.id" class="border-t" :class="c.revoked_at ? 'opacity-50' : ''">
                <td class="px-3 py-2">{{ c.user_nome || '—' }}</td>
                <td class="px-3 py-2">
                  <div>{{ c.nome }}</div>
                  <div v-if="c.ultimo_erro && !c.revoked_at" class="text-xs text-amber-600" :title="c.ultimo_erro">última resposta: {{ c.ultimo_erro.length > 80 ? c.ultimo_erro.slice(0, 80) + '…' : c.ultimo_erro }}</div>
                </td>
                <td class="px-3 py-2 whitespace-nowrap">{{ fmtDataHora(c.created_at) }}</td>
                <td class="px-3 py-2 whitespace-nowrap">{{ c.criado_por || '—' }}</td>
                <td class="px-3 py-2 whitespace-nowrap">{{ fmtDataHora(c.last_used_at) }}</td>
                <td class="px-3 py-2 whitespace-nowrap">{{ c.revoked_at ? 'revogado' : 'ativo' }}</td>
                <td class="px-3 py-2 whitespace-nowrap text-right">
                  <Button v-if="!c.revoked_at" size="sm" variant="ghost" class="text-red-500" :disabled="conectorBusy" @click="revogarConector(c)">revogar</Button>
                </td>
              </tr>
              <tr v-if="conectores.length === 0">
                <td colspan="7" class="px-3 py-4 text-center text-muted-foreground">nenhum conector ainda</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- Gerentes do OpenBot (admin) -->
    <GerentesPortaSenhas v-if="isAdmin && showGerentes" @fechar="showGerentes = false" />

    <!-- Create modal (admin) -->
    <div v-if="showNew" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showNew = false">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Nova tarefa</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showNew = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <div>
            <Label>Responsável *</Label>
            <select
              v-model="draft.responsavel_id"
              class="w-full h-9 rounded-md border bg-background px-2 text-sm"
            >
              <option value="">— selecione —</option>
              <option v-for="u in users" :key="u.id" :value="u.id">{{ userLabel(u) }}</option>
            </select>
          </div>
          <div>
            <Label>Data de início *</Label>
            <Input v-model="draft.data_inicio" type="date" />
          </div>
          <div>
            <Label>Descrição *</Label>
            <textarea
              v-model="draft.tarefa"
              rows="3"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
            />
          </div>
        </div>
        <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="creating" @click="showNew = false">cancelar</Button>
          <Button :disabled="creating" @click="createTarefa">
            {{ creating ? 'criando…' : 'Criar' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Edit modal -->
    <div v-if="editing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="editing = null">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ isAdmin ? 'Editar tarefa' : 'Detalhes da tarefa' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="editing = null">
            <X class="size-4" />
          </Button>
        </div>

        <!-- Admin: all fields editable -->
        <template v-if="isAdmin">
          <div class="space-y-3">
            <div>
              <Label>Responsável</Label>
              <select
                v-model="editDraft.responsavel_id"
                class="w-full h-9 rounded-md border bg-background px-2 text-sm"
              >
                <option v-for="u in users" :key="u.id" :value="u.id">{{ userLabel(u) }}</option>
              </select>
            </div>
            <div class="grid grid-cols-2 gap-3">
              <div>
                <Label>Data início</Label>
                <Input v-model="editDraft.data_inicio" type="date" />
              </div>
              <div>
                <Label>Data conclusão</Label>
                <Input v-model="editDraft.data_conclusao" type="date" />
              </div>
            </div>
            <div>
              <Label>Tarefa</Label>
              <textarea
                v-model="editDraft.tarefa"
                rows="3"
                class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
              />
            </div>
            <div>
              <Label>Observação</Label>
              <textarea
                v-model="editDraft.observacao"
                rows="3"
                class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
              />
            </div>
          </div>
        </template>

        <!-- Non-admin: read-only fields, only observacao editable -->
        <template v-else>
          <div class="space-y-3 text-sm">
            <div>
              <div class="text-xs text-muted-foreground">Tarefa</div>
              <div class="font-medium whitespace-pre-wrap">{{ editing?.tarefa }}</div>
            </div>
            <div class="grid grid-cols-2 gap-3 text-xs">
              <div>
                <div class="text-muted-foreground">Data início</div>
                <div>{{ fmtDate(editing?.data_inicio ?? null) }}</div>
              </div>
              <div>
                <div class="text-muted-foreground">Data conclusão</div>
                <div>
                  <span v-if="editing?.data_conclusao">{{ fmtDate(editing.data_conclusao) }}</span>
                  <span v-else class="text-amber-400">pendente</span>
                </div>
              </div>
            </div>
            <div>
              <Label>Observação</Label>
              <textarea
                v-model="editDraft.observacao"
                rows="4"
                class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
              />
            </div>
          </div>
        </template>

        <div v-if="editErr" class="text-sm text-red-500">erro: {{ editErr }}</div>
        <!-- M-559: o "deletar" saiu daqui (excluir só pela lixeira da barra). -->
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="editing = null">cancelar</Button>
          <Button :disabled="saving" @click="saveEdit">
            {{ saving ? 'salvando…' : 'Salvar' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
