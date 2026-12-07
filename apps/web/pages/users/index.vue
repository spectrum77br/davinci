<script setup lang="ts">
import { TABS_CONFIGURACOES, TABS_USUARIOS } from '~/lib/navGroups'
import { normalizarThreema, textoAvisoPessoa, threemaIdValido, type EnviosDaPessoa } from '~/lib/enviosThreema'
import { computed, ref } from 'vue'
import { Plus, RefreshCw, X } from 'lucide-vue-next'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({ middleware: ['admin'] })

type UserRow = {
  id: string
  email: string
  name: string | null
  role: 'admin' | 'user'
  status: 'pending' | 'active' | 'suspended'
  tuta: string | null
  upseller: string | null
  bling_login: string | null
  adspower: string | null
  duoke: string | null
  threema: string | null
  last_login_at: string | null
  disabled_at: string | null
}

type UserList = { items: UserRow[]; total: number; page: number; per_page: number }

const { api } = useApi()
const router = useRouter()
const isAdmin = useIsAdmin()
const list = ref<UserList | null>(null)
const loading = ref(false)
const q = ref('')
// M-574: a busca da lista à vista (a do campo vale no Enter ou no recarregar, como hoje).
const qAplicada = ref('')
const showNew = ref(false)
const error = ref<string | null>(null)

async function refresh(busca: string = q.value) {
  loading.value = true
  error.value = null
  qAplicada.value = busca
  try {
    const params = new URLSearchParams()
    if (busca) params.set('q', busca)
    params.set('per_page', '100')
    list.value = await api<UserList>(`/api/users?${params.toString()}`)
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

await refresh()

// ============================================== as marcadas (M-574)
// Harry 06/12/2026, pedido do dono (regra 18, a peça da M-550 — composables/useSelecaoLote.ts e
// components/SelecaoLote*.vue): saiu a coluna Ações (o link "permissões" levava à página da pessoa,
// a mesma do clique no nome). No lugar: a caixinha na frente de cada usuário e, à direita da barra,
// Selecionar todos | lixeira | "17 usuários · 0 selecionados" ×. A lixeira DESABILITA os marcados
// (não apaga), como o "excluir" da página da pessoa fazia (que saiu de lá): só administrador, a
// rota de lote faz em CADA um o mesmo "excluir" de hoje (nunca o próprio usuário, nunca o último
// administrador, a trava do Imobilizado). Sem detalhe por usuário: o Desabilitar liga assim que a
// janela abre; a janela traz o aviso de que nada é apagado e os avisos de hoje do Threema ("Fulano
// recebe N envios"), que não seguram o botão. Só usuário à vista: trocar a busca e o recarregar
// limpam. Os desabilitados saem da lista (a releitura); os recusados ficam marcados, com o motivo.
const SO_ADMIN = 'Só administrador'
const AVISO_DESABILITAR =
  'Os usuários marcados serão DESABILITADOS, não apagados: deixam de entrar no sistema e o cadastro continua guardado.'
const usuariosVisiveis = computed(() => list.value?.items ?? [])
const rotaUsuarios = rotaDeLote<UserRow>({ api, url: '/api/users/desabilitar-varios', idDe: (u) => u.id })

// Os avisos do "excluir" de hoje: quem recebe envios do Threema (Cadastros › Envios Threema,
// tarefa 16). Melhor esforço, como hoje: a consulta que falha não avisa nem trava nada.
const avisosThreema = ref<{ id: string; texto: string }[]>([])
const conferindoThreema = ref(false)
let pedidoThreema = 0
async function carregarAvisosThreema(itens: UserRow[]) {
  const pedido = ++pedidoThreema
  avisosThreema.value = []
  conferindoThreema.value = itens.length > 0
  const achados = new Map<string, string>()
  const fila = [...itens]
  const consultar = async () => {
    for (let u = fila.shift(); u; u = fila.shift()) {
      try {
        const r = await api<EnviosDaPessoa>(`/api/threema/pessoas/${u.id}/envios`)
        // O texto de hoje sem a pergunta do fim (a pergunta é a da janela).
        const texto = textoAvisoPessoa(r, 'desabilitar este usuário')?.replace(/\nQuer mesmo [^\n]*$/, '')
        if (texto) achados.set(u.id, texto)
      } catch {
        // melhor esforço: sem o aviso desta pessoa
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(4, itens.length) }, consultar))
  if (pedido !== pedidoThreema) return
  avisosThreema.value = itens.filter((u) => achados.has(u.id)).map((u) => ({ id: u.id, texto: achados.get(u.id)! }))
  conferindoThreema.value = false
}

const selecao = useSelecaoLote<UserRow>({
  itens: usuariosVisiveis,
  idDe: (u) => u.id,
  nomeDe: (u) => u.name || u.email,
  singular: 'usuário',
  plural: 'usuários',
  genero: 'o',
  total: () => list.value?.total ?? 0, // o número da busca de agora
  limparAo: [qAplicada],
  excluir: {
    rotulo: 'Desabilitar',
    pode: isAdmin,
    dica: SO_ADMIN,
    lote: rotaUsuarios.lote,
    aoAbrir: (itens) => { void carregarAvisosThreema(itens) },
  },
  aoTerminar: () => refresh(qAplicada.value),
})

// O recarregar limpa a seleção e relê.
async function atualizar() {
  selecao.limpar()
  await refresh()
}

// Clicar na linha (ou no cartão) abre a página da pessoa, como o nome; na caixinha, no nome (que
// já é o link), no Threema e no Aprovar, não.
function abrirPessoa(u: UserRow, e?: Event) {
  const alvo = e?.target as Element | null
  if (alvo?.closest?.('a, button, input, select, textarea, label, [data-caixa-selecao]')) return
  router.push(`/users/${u.id}`)
}

const draft = ref({
  email: '',
  name: '',
  password: '',
  tuta: '',
  upseller: '',
  bling_login: '',
  adspower: '',
  duoke: '',
  threema: '',
})
const creating = ref(false)
const createErr = ref<string | null>(null)

async function createUser() {
  creating.value = true
  createErr.value = null
  try {
    const body: Record<string, any> = { email: draft.value.email }
    for (const k of ['name', 'password', 'tuta', 'upseller', 'bling_login', 'adspower', 'duoke', 'threema'] as const) {
      if (draft.value[k]) body[k] = draft.value[k]
    }
    await api('/api/users', { method: 'POST', body })
    showNew.value = false
    draft.value = { email: '', name: '', password: '', tuta: '', upseller: '', bling_login: '', adspower: '', duoke: '', threema: '' }
    await refresh()
  } catch (e: any) {
    createErr.value = e?.data?.detail?.message || e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    creating.value = false
  }
}

async function approve(u: UserRow) {
  try {
    await api(`/api/users/${u.id}`, { method: 'PATCH', body: { status: 'active' } })
    await refresh()
  } catch (e: any) {
    error.value = e?.data?.detail?.code || 'erro'
  }
}

const editingThreema = ref<string | null>(null)
const threemaDraft = ref('')
const savingThreema = ref(false)

function startEditThreema(u: UserRow) {
  editingThreema.value = u.id
  threemaDraft.value = u.threema || ''
}

// Antes de trocar ou apagar o Threema de quem recebe aviso: "Fulano recebe N
// envios; em X é a única" (Cadastros › Envios Threema, tarefa 16). O aviso é
// de melhor esforço: se a consulta falhar, segue sem perguntar.
async function confirmarEnviosThreema(u: UserRow, acao: string): Promise<boolean> {
  try {
    const r = await api<EnviosDaPessoa>(`/api/threema/pessoas/${u.id}/envios`)
    const texto = textoAvisoPessoa(r, acao)
    return !texto || confirm(texto)
  } catch {
    return true
  }
}

async function saveThreema(u: UserRow) {
  // Enter e blur chamam os dois: o Enter fecha o campo e o blur que vem logo
  // depois (o campo sumindo, ou a janela de confirmação roubando o foco)
  // chamava de novo — dois avisos, e cancelar o primeiro não adiantava. Esc
  // também fecha o campo antes do blur: cancela de verdade.
  if (editingThreema.value !== u.id) return
  const v = normalizarThreema(threemaDraft.value) || null
  editingThreema.value = null
  if (v === (u.threema || null)) return
  if (v && !threemaIdValido(v)) {
    error.value = `Threema "${v}": o ID tem 8 letras/números (ex.: ABCD1234). Nada foi salvo.`
    return
  }
  if (u.threema && !(await confirmarEnviosThreema(u, v ? 'trocar o Threema' : 'apagar o Threema'))) return
  savingThreema.value = true
  try {
    await api(`/api/users/${u.id}`, { method: 'PATCH', body: { threema: v } })
    u.threema = v
  } catch (e: any) {
    error.value = e?.data?.detail?.message || e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    savingThreema.value = false
  }
}

function fmtDate(s: string | null) {
  if (!s) return '—'
  return new Date(s).toLocaleString('pt-BR')
}
</script>

<template>
  <div class="space-y-4">
    <RouteTabs :tabs="TABS_CONFIGURACOES" />
    <RouteTabs :tabs="TABS_USUARIOS" sub />
    <!-- M-574: à esquerda recarregar | + Incluir (branco, no lugar do "Novo usuário"; abre o
         mesmo cadastro) | busca; à direita a peça: Selecionar todos | lixeira (Desabilitar) |
         "17 usuários · 0 selecionados" ×. -->
    <div class="flex flex-wrap items-center gap-3">
      <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Usuários</h1>
      <Button size="sm" variant="ghost" :disabled="loading" data-acao="recarregar" @click="atualizar()">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="showNew = true">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <Input v-model="q" placeholder="buscar e-mail/nome" class="w-full sm:w-64" data-campo="busca" @keydown.enter="refresh()" />
      <SelecaoLoteBarra :selecao="selecao">
        <template #janela>
          <p class="rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-xs" data-aviso="desabilitar">
            {{ AVISO_DESABILITAR }}
          </p>
          <p v-if="conferindoThreema" class="text-xs text-muted-foreground" data-aviso="threema-conferindo">
            Conferindo os envios do Threema…
          </p>
          <p
            v-for="a in avisosThreema"
            :key="a.id"
            class="max-h-40 overflow-y-auto whitespace-pre-line rounded border px-3 py-2 text-xs"
            data-aviso="threema"
          >{{ a.texto }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Desktop table
         M-242 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro e só a
         1ª coluna (Nome) à esquerda, sem linha vertical; uma moldura só, a de fora (0,75px, raio
         4px). O cabeçalho não quebra linha, como hoje (o whitespace-nowrap vai em cada th: a classe
         comum põe white-space: normal direto no th). Saíram o fundo cinza e o alinhamento do
         cabeçalho, o traço e o hover da linha e o cinza/alinhamento à direita das células, que
         venciam os comuns: "Último login" e o link "permissões" ficam pretos (o link segue
         sublinhado). O campo do Threema (lápis) é texto simples, sem caixinha: borda só no foco
         (o contorno de foco fica). Ficam os selos de Role e Status e o "nenhum usuário". -->
    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[900px]">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Nome</th>
            <th class="px-3 py-2 whitespace-nowrap">E-mail</th>
            <th class="px-3 py-2 whitespace-nowrap hidden lg:table-cell">Tuta</th>
            <th class="px-3 py-2 whitespace-nowrap hidden lg:table-cell">Upseller</th>
            <th class="px-3 py-2 whitespace-nowrap hidden xl:table-cell">Bling</th>
            <th class="px-3 py-2 whitespace-nowrap hidden xl:table-cell">AdsPower</th>
            <th class="px-3 py-2 whitespace-nowrap hidden xl:table-cell">Duoke</th>
            <th class="px-3 py-2 whitespace-nowrap hidden xl:table-cell">Threema</th>
            <th class="px-3 py-2 whitespace-nowrap">Role</th>
            <th class="px-3 py-2 whitespace-nowrap">Status</th>
            <th class="px-3 py-2 whitespace-nowrap hidden lg:table-cell">Último login</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="u in list?.items || []"
            :key="u.id"
            class="whitespace-nowrap cursor-pointer"
            :data-usuario="u.id"
            @click="abrirPessoa(u, $event)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="u" />
            </td>
            <td class="px-3 py-2 text-left">
              <NuxtLink :to="`/users/${u.id}`" class="hover:underline">
                {{ u.name || '—' }}
              </NuxtLink>
            </td>
            <td class="px-3 py-2 whitespace-nowrap">{{ u.email }}</td>
            <td class="px-3 py-2 hidden lg:table-cell">{{ u.tuta || '—' }}</td>
            <td class="px-3 py-2 hidden lg:table-cell">{{ u.upseller || '—' }}</td>
            <td class="px-3 py-2 hidden xl:table-cell">{{ u.bling_login || '—' }}</td>
            <td class="px-3 py-2 hidden xl:table-cell">{{ u.adspower || '—' }}</td>
            <td class="px-3 py-2 hidden xl:table-cell">{{ u.duoke || '—' }}</td>
            <td class="px-3 py-2 hidden xl:table-cell">
              <Input
                v-if="editingThreema === u.id"
                v-model="threemaDraft"
                class="h-7 w-28 text-xs text-center border-transparent bg-transparent focus:border-input"
                placeholder="ex. CDSA84BZ"
                autofocus
                :disabled="savingThreema"
                @keydown.enter="saveThreema(u)"
                @keydown.esc="editingThreema = null"
                @blur="saveThreema(u)"
              />
              <button
                v-else
                class="text-left hover:underline decoration-dotted"
                :title="'clique para editar'"
                @click="startEditThreema(u)"
              >
                {{ u.threema || '—' }}
              </button>
            </td>
            <td class="px-3 py-2">
              <span class="text-xs px-2 py-0.5 rounded border" :class="u.role === 'admin' ? 'border-amber-400 text-amber-300' : ''">
                {{ u.role }}
              </span>
            </td>
            <!-- M-574: o "Aprovar" de quem está pendente (era da coluna Ações) fica ao lado do status. -->
            <td class="px-3 py-2 space-x-2">
              <span class="text-xs px-2 py-0.5 rounded border" :class="{
                'border-green-500 text-green-400': u.status === 'active',
                'border-amber-500 text-amber-400': u.status === 'pending',
                'border-red-500 text-red-400': u.status === 'suspended',
              }">{{ u.status }}</span>
              <Button v-if="u.status === 'pending'" size="sm" variant="outline" data-acao="aprovar" @click="approve(u)">
                Aprovar
              </Button>
            </td>
            <td class="px-3 py-2 hidden lg:table-cell">{{ fmtDate(u.last_login_at) }}</td>
          </tr>
          <tr v-if="!loading && (list?.items?.length || 0) === 0">
            <td colspan="12" class="px-3 py-6 text-center text-muted-foreground">nenhum usuário</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile cards -->
    <div class="md:hidden space-y-2">
      <div
        v-for="u in list?.items || []"
        :key="u.id"
        class="relative border rounded-md p-3 pl-8 space-y-2 hover:bg-muted/20 cursor-pointer"
        :data-cartao="u.id"
        @click="abrirPessoa(u, $event)"
      >
        <SelecaoLoteCaixa :selecao="selecao" :item="u" canto />
        <div class="flex items-start gap-2">
          <div class="flex-1 min-w-0">
            <NuxtLink :to="`/users/${u.id}`" class="font-medium hover:underline block truncate">
              {{ u.name || '—' }}
            </NuxtLink>
            <div class="text-xs text-muted-foreground break-all">{{ u.email }}</div>
          </div>
          <div class="flex flex-col items-end gap-1 shrink-0">
            <span class="text-[10px] px-1.5 py-0.5 rounded border" :class="u.role === 'admin' ? 'border-amber-400 text-amber-300' : ''">
              {{ u.role }}
            </span>
            <span class="text-[10px] px-1.5 py-0.5 rounded border" :class="{
              'border-green-500 text-green-400': u.status === 'active',
              'border-amber-500 text-amber-400': u.status === 'pending',
              'border-red-500 text-red-400': u.status === 'suspended',
            }">{{ u.status }}</span>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
          <div><span class="text-muted-foreground">Tuta:</span> {{ u.tuta || '—' }}</div>
          <div><span class="text-muted-foreground">Upseller:</span> {{ u.upseller || '—' }}</div>
          <div><span class="text-muted-foreground">Bling:</span> {{ u.bling_login || '—' }}</div>
          <div><span class="text-muted-foreground">AdsPower:</span> {{ u.adspower || '—' }}</div>
          <div><span class="text-muted-foreground">Duoke:</span> {{ u.duoke || '—' }}</div>
          <div class="col-span-2 flex items-center gap-2">
            <span class="text-muted-foreground">Threema:</span>
            <Input
              v-if="editingThreema === u.id"
              v-model="threemaDraft"
              class="h-7 w-28 text-xs"
              placeholder="ex. CDSA84BZ"
              :disabled="savingThreema"
              @keydown.enter="saveThreema(u)"
              @blur="saveThreema(u)"
            />
            <button v-else class="hover:underline decoration-dotted" @click="startEditThreema(u)">
              {{ u.threema || '—' }}
            </button>
          </div>
          <div><span class="text-muted-foreground">Último:</span> {{ fmtDate(u.last_login_at) }}</div>
        </div>
        <div v-if="u.status === 'pending'" class="flex flex-wrap gap-2 pt-1 border-t">
          <Button size="sm" variant="outline" data-acao="aprovar" @click="approve(u)">
            Aprovar
          </Button>
        </div>
      </div>
      <div v-if="!loading && (list?.items?.length || 0) === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
        nenhum usuário
      </div>
    </div>

    <!-- New user modal -->
    <div v-if="showNew" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showNew = false">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Novo usuário</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showNew = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <div>
            <Label>E-mail *</Label>
            <Input v-model="draft.email" type="email" required />
          </div>
          <div>
            <Label>Nome</Label>
            <Input v-model="draft.name" />
          </div>
          <div>
            <Label>Senha</Label>
            <Input v-model="draft.password" type="text" autocomplete="new-password" placeholder="opcional — mín. 8 caracteres" />
            <p class="text-[11px] text-muted-foreground mt-1">
              Se deixar em branco, defina depois na página da pessoa. Sem senha, o usuário só entra por código.
            </p>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <Label>Tuta</Label>
              <Input v-model="draft.tuta" />
            </div>
            <div>
              <Label>Upseller</Label>
              <Input v-model="draft.upseller" />
            </div>
            <div>
              <Label>Bling login</Label>
              <Input v-model="draft.bling_login" />
            </div>
            <div>
              <Label>AdsPower</Label>
              <Input v-model="draft.adspower" />
            </div>
            <div>
              <Label>Duoke</Label>
              <Input v-model="draft.duoke" />
            </div>
            <div>
              <Label>Threema</Label>
              <Input v-model="draft.threema" placeholder="ex. CDSA84BZ" />
            </div>
          </div>
        </div>
        <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
        <div class="text-xs text-muted-foreground">
          Usuário nasce <code>user/pending</code>. Defina permissões depois na página da pessoa.
        </div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="creating" @click="showNew = false">cancelar</Button>
          <Button :disabled="creating || !draft.email" @click="createUser">
            {{ creating ? 'criando…' : 'Criar' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
