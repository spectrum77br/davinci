<script setup lang="ts">
// Cadastros › Usuários (08/12/2026). Pedido do Marco: a lista de usuários sai de Configurações e
// vem para Cadastros, no padrão novo das tabelas (o de Categoria de venda, Banco, Origem fiscal), e
// as permissões deixam de ser as caixinhas por pessoa: são dos GRUPOS (a aba ao lado, Usuários
// grupos). Só administrador (a aba, a página e as rotas). Fica na primeira fileira de Cadastros,
// na aba Usuários (lib/navGroups: TABS_USUARIOS), em /usuarios.
//   Barra: Buscar | Layout ▾ (colunas, "Filtrar" e a ordem; também arrastando o cabeçalho) | Excel |
//   Atualizar | + Incluir e, à direita, a peça de seleção (M-550/M-574): Selecionar todos | lixeira
//   (DESABILITA os marcados, não apaga) | "17 usuários · 0 selecionados" ×.
//   Tabela (.tabela-padrao): Nome | E-mail | Grupos | Equipe | Tags de estoque | os logins (Tuta,
//   UpSeller, Bling, AdsPower, Duoke, Threema) | Papel | Status | Último login e, no fim, o botão
//   Editar. Clicar na linha também abre o Editar (components/UsuarioEditar.vue): os grupos, os
//   dados, as lojas, o estoque, o marketing e a senha da pessoa numa janela só.
//   O que já existia e continua: o lápis do Threema na própria célula (tarefa 16), o Aprovar de
//   quem está pendente ao lado do Status e os avisos do Threema na janela do Desabilitar.
// Endereços de antes: /users vem para cá e /users/<id> abre aqui o Editar da pessoa (?editar=<id>).
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Download, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import { normalizarThreema, textoAvisoPessoa, threemaIdValido, type EnviosDaPessoa } from '~/lib/enviosThreema'
import { caixasLigado, opcoesDeNomes, passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { PAPEIS, STATUS, csvDoExcel, erroDaApi, nomeDaEquipe, nomesDasTags, textoDosGrupos } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { TABS_USUARIOS } from '~/lib/navGroups'

definePageMeta({
  path: '/usuarios',
  middleware: ['admin'],
})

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
  stock_tags: string[] | null
  commercial_team: number | null
  grupos: { id: number, nome: string }[]
  last_login_at: string | null
  disabled_at: string | null
}
type UserList = { items: UserRow[], total: number, page: number, per_page: number }

const { api } = useApi()
const route = useRoute()
const router = useRouter()
const isAdmin = useIsAdmin()

useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Usuários',
      itens: [
        { termo: 'Grupos', texto: 'o que a pessoa abre no DaVinci vem dos grupos em que ela está (a soma deles). As telas de cada grupo ficam na aba ao lado, Usuários grupos.' },
        { termo: 'Sem grupo', texto: 'quem ainda não entrou em nenhum grupo continua abrindo o que já abria.' },
        { termo: 'Administrador', texto: 'abre tudo e não entra em grupo.' },
        { termo: 'Editar', texto: 'abre a pessoa: grupos, dados, lojas (equipe e contas), tags de estoque, marketing e senha. Clicar na linha faz o mesmo.' },
        { termo: 'Threema', texto: 'clique na célula para trocar o ID; grava no Enter ou ao sair dela. Esc desfaz.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura em todas as colunas.' },
        { termo: 'Layout', texto: 'escolhe as colunas e, em "Filtrar", filtra por Grupos, Equipe, Tags, Papel e Status. Arraste a linha (ou o cabeçalho da tabela) para mudar a ordem.' },
        { termo: 'Excel', texto: 'baixa todos os usuários.' },
        { termo: '+ Incluir', texto: 'cadastra a pessoa e abre o Editar dela, para marcar os grupos.' },
        { termo: 'Lixeira', texto: 'DESABILITA os usuários marcados (não apaga): deixam de entrar e o cadastro continua guardado.' },
      ],
    },
    { titulo: 'Observação', itens: ['Esta tela é só para administradores.'] },
  ],
})

// ── O que vem do servidor ─────────────────────────────────────────────
const usuarios = ref<UserRow[]>([])
const carregando = ref(false)
const lido = ref(false)
const erro = ref<string | null>(null)
async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<UserList>('/api/users?per_page=200')
    usuarios.value = [...r.items].sort((a, b) => (a.name || a.email).localeCompare(b.name || b.email, 'pt-BR'))
    lido.value = true
  } catch (e) {
    erro.value = erroDaApi(e, 'Não consegui carregar os usuários.')
  } finally {
    carregando.value = false
  }
}

// ── Colunas ───────────────────────────────────────────────────────────
// Na ordem de fábrica (a do "Ordem original").
const COLUNAS = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'email', rotulo: 'E-mail' },
  { chave: 'grupos', rotulo: 'Grupos' },
  { chave: 'equipe', rotulo: 'Equipe' },
  { chave: 'tags', rotulo: 'Tags de estoque' },
  { chave: 'tuta', rotulo: 'Tuta' },
  { chave: 'upseller', rotulo: 'UpSeller' },
  { chave: 'bling', rotulo: 'Bling' },
  { chave: 'adspower', rotulo: 'AdsPower' },
  { chave: 'duoke', rotulo: 'Duoke' },
  { chave: 'threema', rotulo: 'Threema' },
  { chave: 'papel', rotulo: 'Papel' },
  { chave: 'status', rotulo: 'Status' },
  { chave: 'ultimo_login', rotulo: 'Último login' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']
const VAZIO = '—'

function fmtData(s: string | null): string {
  if (!s) return ''
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('pt-BR')
}
// O texto de cada célula (a busca, o Excel e a tela).
function texto(u: UserRow, c: Campo): string {
  switch (c) {
    case 'nome': return u.name || ''
    case 'email': return u.email
    case 'grupos': return textoDosGrupos(u)
    case 'equipe': return nomeDaEquipe(u.commercial_team)
    case 'tags': return nomesDasTags(u.stock_tags)
    case 'tuta': return u.tuta || ''
    case 'upseller': return u.upseller || ''
    case 'bling': return u.bling_login || ''
    case 'adspower': return u.adspower || ''
    case 'duoke': return u.duoke || ''
    case 'threema': return u.threema || ''
    case 'papel': return PAPEIS[u.role] ?? u.role
    case 'status': return STATUS[u.status] ?? u.status
    case 'ultimo_login': return fmtData(u.last_login_at)
  }
}

// As escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'cadastroUsuarios.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastroUsuarios.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_COLUNAS_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── Busca e filtros ───────────────────────────────────────────────────
const busca = ref('')
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro). Só nas colunas de poucos valores;
// Grupos e Tags têm vários por pessoa: a linha passa se ALGUM deles está marcado.
const FILTRAVEIS: Campo[] = ['grupos', 'equipe', 'tags', 'papel', 'status']
function valores(u: UserRow, c: Campo): string[] {
  if (c === 'grupos') return u.role === 'admin' || !u.grupos?.length ? [textoDosGrupos(u)] : u.grupos.map((g) => g.nome)
  if (c === 'tags') return u.stock_tags?.length ? u.stock_tags.map((t) => nomesDasTags([t])) : ['']
  return [texto(u, c)]
}
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  FILTRAVEIS.map((c) => [c, opcoesDeNomes(usuarios.value.flatMap((u) => valores(u, c)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
function passaFiltro(u: UserRow, c: Campo): boolean {
  if (!caixasLigado(filtros[c], opcoes.value[c] ?? [])) return true
  return valores(u, c).some((v) => !filtros[c].includes(v))
}
const naTela = computed(() => usuarios.value.filter((u) =>
  passaBusca(COLUNAS.map((c) => texto(u, c.chave)), busca.value) && FILTRAVEIS.every((c) => passaFiltro(u, c))))

// ── As marcadas: Desabilitar (M-574, a peça da M-550) ─────────────────
// A lixeira DESABILITA os marcados (não apaga): a rota de lote faz em CADA um o "excluir" de sempre
// (nunca o próprio usuário, nunca o último administrador, a trava do Imobilizado). A janela traz o
// aviso de que nada é apagado e os avisos do Threema ("Fulano recebe N envios"), que não seguram o
// botão. Trocar a busca ou o filtro e o Atualizar limpam a seleção.
const SO_ADMIN = 'Só administrador'
const AVISO_DESABILITAR =
  'Os usuários marcados serão DESABILITADOS, não apagados: deixam de entrar no sistema e o cadastro continua guardado.'
const rotaUsuarios = rotaDeLote<UserRow>({ api, url: '/api/users/desabilitar-varios', idDe: (u) => u.id })
const avisosThreema = ref<{ id: string, texto: string }[]>([])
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
        // O texto de sempre sem a pergunta do fim (a pergunta é a da janela).
        const aviso = textoAvisoPessoa(r, 'desabilitar este usuário')?.replace(/\nQuer mesmo [^\n]*$/, '')
        if (aviso) achados.set(u.id, aviso)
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
  itens: naTela,
  idDe: (u) => u.id,
  nomeDe: (u) => u.name || u.email,
  singular: 'usuário',
  plural: 'usuários',
  genero: 'o',
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    rotulo: 'Desabilitar',
    pode: isAdmin,
    dica: SO_ADMIN,
    lote: rotaUsuarios.lote,
    aoAbrir: (itens) => { void carregarAvisosThreema(itens) },
  },
  aoTerminar: () => carregar(),
})
async function atualizar() {
  selecao.limpar()
  await carregar()
}

// ── Editar (a janela da pessoa) ───────────────────────────────────────
const editando = ref<string | null>(null)
function abrirEditar(id: string) {
  editando.value = id
}
function fecharEditar() {
  editando.value = null
  // O endereço de antes (/users/<id>) chega com ?editar=<id>: fechar a janela tira.
  if (route.query.editar) void router.replace({ query: { ...route.query, editar: undefined } })
}
// Clicar na linha abre o Editar; na caixinha, no Threema, no Aprovar e no próprio botão, não.
function abrirPelaLinha(u: UserRow, e: Event) {
  const alvo = e.target as Element | null
  if (alvo?.closest?.('a, button, input, select, textarea, label, [data-caixa-selecao]')) return
  abrirEditar(u.id)
}

// ── + Incluir ─────────────────────────────────────────────────────────
const CAMPOS_NOVO = ['name', 'password', 'tuta', 'upseller', 'bling_login', 'adspower', 'duoke', 'threema'] as const
const rascunhoVazio = () => ({ email: '', name: '', password: '', tuta: '', upseller: '', bling_login: '', adspower: '', duoke: '', threema: '' })
const showNew = ref(false)
const draft = ref(rascunhoVazio())
const creating = ref(false)
const createErr = ref<string | null>(null)
async function createUser() {
  creating.value = true
  createErr.value = null
  try {
    const body: Record<string, any> = { email: draft.value.email }
    for (const k of CAMPOS_NOVO) if (draft.value[k]) body[k] = draft.value[k]
    const criado = await api<UserRow>('/api/users', { method: 'POST', body })
    showNew.value = false
    draft.value = rascunhoVazio()
    await carregar()
    // A pessoa nasce pendente e sem grupo: o Editar dela abre para marcar os grupos.
    if (criado?.id) abrirEditar(criado.id)
  } catch (e: any) {
    createErr.value = erroDaApi(e)
  } finally {
    creating.value = false
  }
}

async function approve(u: UserRow) {
  try {
    await api(`/api/users/${u.id}`, { method: 'PATCH', body: { status: 'active' } })
    await carregar()
  } catch (e: any) {
    erro.value = erroDaApi(e)
  }
}

// ── O lápis do Threema na célula (tarefa 16) ──────────────────────────
const editingThreema = ref<string | null>(null)
const threemaDraft = ref('')
const savingThreema = ref(false)
function startEditThreema(u: UserRow) {
  editingThreema.value = u.id
  threemaDraft.value = u.threema || ''
}
// Antes de trocar ou apagar o Threema de quem recebe aviso: "Fulano recebe N envios; em X é a
// única". Melhor esforço: se a consulta falhar, segue sem perguntar.
async function confirmarEnviosThreema(u: UserRow, acao: string): Promise<boolean> {
  try {
    const r = await api<EnviosDaPessoa>(`/api/threema/pessoas/${u.id}/envios`)
    const aviso = textoAvisoPessoa(r, acao)
    return !aviso || confirm(aviso)
  } catch {
    return true
  }
}
async function saveThreema(u: UserRow) {
  // Enter e blur chamam os dois: o Enter fecha o campo e o blur que vem logo depois (o campo
  // sumindo, ou a janela de confirmação roubando o foco) chamava de novo — dois avisos, e cancelar
  // o primeiro não adiantava. Esc também fecha o campo antes do blur: cancela de verdade.
  if (editingThreema.value !== u.id) return
  const v = normalizarThreema(threemaDraft.value) || null
  editingThreema.value = null
  if (v === (u.threema || null)) return
  if (v && !threemaIdValido(v)) {
    erro.value = `Threema "${v}": o ID tem 8 letras/números (ex.: ABCD1234). Nada foi salvo.`
    return
  }
  if (u.threema && !(await confirmarEnviosThreema(u, v ? 'trocar o Threema' : 'apagar o Threema'))) return
  savingThreema.value = true
  try {
    await api(`/api/users/${u.id}`, { method: 'PATCH', body: { threema: v } })
    u.threema = v
  } catch (e: any) {
    erro.value = erroDaApi(e)
  } finally {
    savingThreema.value = false
  }
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todos os usuários (com ou sem busca e filtro), todas as colunas, na ordem do Layout.
function baixarExcel() {
  if (!usuarios.value.length) return
  const colunas = colunasOrdenadas.value
  const linhas = [colunas.map((c) => c.rotulo), ...usuarios.value.map((u) => colunas.map((c) => texto(u, c.chave) || VAZIO))]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-usuarios-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

const CLASSE_STATUS: Record<string, string> = {
  active: 'border-green-600/50 text-green-700 dark:text-green-400',
  pending: 'border-amber-500/60 text-amber-700 dark:text-amber-400',
  suspended: 'border-red-500/60 text-red-700 dark:text-red-400',
}

await carregar()
onMounted(() => {
  const id = route.query.editar
  if (typeof id === 'string' && id) abrirEditar(id)
})
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <RouteTabs :tabs="TABS_USUARIOS" sub />
      <template #barra>
        <div class="relative min-w-[200px] max-w-sm flex-1" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="buscar nome, e-mail, grupo..."
            aria-label="Buscar usuário"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
            data-campo="busca"
          />
        </div>
        <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!usuarios.length" title="Baixar todas as informações desta tabela" data-acao="excel" @click="baixarExcel">
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="showNew = true">
          <Plus class="mr-1 size-4" /> Incluir
        </button>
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
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só; a partir de 1024px rola por dentro, com o
         cabeçalho preso (duas fileiras de abas: 290px). Na frente a caixinha de seleção; no fim, o Editar. -->
    <div class="overflow-x-auto scroll-pt-10 rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-290px))] lg:overflow-auto">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'nome' ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
            <th class="h-[34px] w-20 px-2 py-[5px]" aria-label="Editar" data-coluna="editar"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="colunasVisiveis.length + 2" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !usuarios.length ? 'Nenhum usuário' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="u in naTela" :key="u.id" class="cursor-pointer" :data-usuario="u.id" @click="abrirPelaLinha(u, $event)">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="u" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0"
              :class="c.chave === 'nome' ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <template v-if="c.chave === 'threema'">
                <input
                  v-if="editingThreema === u.id"
                  v-model="threemaDraft"
                  type="text"
                  autocomplete="off"
                  class="h-6 w-28 rounded border border-ring bg-background px-1 text-center text-xs outline-none"
                  placeholder="ex. CDSA84BZ"
                  autofocus
                  :disabled="savingThreema"
                  @keydown.enter="saveThreema(u)"
                  @keydown.esc="editingThreema = null"
                  @blur="saveThreema(u)"
                />
                <button v-else type="button" class="decoration-dotted hover:underline" title="clique para editar" data-acao="threema" @click="startEditThreema(u)">
                  {{ u.threema || VAZIO }}
                </button>
              </template>
              <template v-else-if="c.chave === 'status'">
                <span class="rounded border px-2 py-0.5 text-xs" :class="CLASSE_STATUS[u.status]">{{ texto(u, 'status') }}</span>
                <button v-if="u.status === 'pending'" type="button" class="btn btn-sm ml-2 h-6 py-0" data-acao="aprovar" @click="approve(u)">Aprovar</button>
              </template>
              <template v-else>{{ texto(u, c.chave) || VAZIO }}</template>
            </td>
            <td class="h-[34px] w-20 px-2 py-0 text-center" data-coluna="editar">
              <button type="button" class="btn btn-sm btn-primary h-6 py-0" data-acao="editar" @click="abrirEditar(u.id)">Editar</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UsuarioEditar v-if="editando" :key="editando" :user-id="editando" @fechar="fecharEditar" @mudou="carregar" />

    <!-- + Incluir: o cadastro de sempre (a pessoa nasce pendente; os grupos, no Editar que abre em seguida). -->
    <div v-if="showNew" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Novo usuário" data-usuario-novo @click.self="showNew = false">
      <form class="w-full max-w-md space-y-4 rounded-lg border bg-background p-5 shadow-lg" @submit.prevent="createUser">
        <div class="flex items-center">
          <h2 class="font-semibold">Novo usuário</h2>
          <button type="button" class="ml-auto rounded p-1 hover:bg-muted" aria-label="Fechar" @click="showNew = false"><X class="size-4" /></button>
        </div>
        <div class="space-y-3">
          <label class="block text-xs">E-mail *<input v-model="draft.email" type="email" required autocomplete="off" class="h-8 w-full rounded border border-input bg-background px-2 text-sm" /></label>
          <label class="block text-xs">Nome<input v-model="draft.name" type="text" autocomplete="off" class="h-8 w-full rounded border border-input bg-background px-2 text-sm" /></label>
          <label class="block text-xs">Senha
            <input v-model="draft.password" type="text" autocomplete="new-password" placeholder="opcional — mín. 8 caracteres" class="h-8 w-full rounded border border-input bg-background px-2 text-sm" />
            <span class="mt-1 block text-[11px] text-muted-foreground">Em branco, a pessoa só entra por código até a senha ser definida no Editar.</span>
          </label>
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label v-for="[k, nome] in ([['tuta', 'Tuta'], ['upseller', 'UpSeller'], ['bling_login', 'Bling login'], ['adspower', 'AdsPower'], ['duoke', 'Duoke'], ['threema', 'Threema']] as const)" :key="k" class="block text-xs">{{ nome }}
              <input v-model="draft[k]" type="text" autocomplete="off" :placeholder="k === 'threema' ? 'ex. CDSA84BZ' : undefined" class="h-8 w-full rounded border border-input bg-background px-2 text-sm" />
            </label>
          </div>
        </div>
        <p v-if="createErr" role="alert" class="text-xs text-destructive">{{ createErr }}</p>
        <p class="text-[11px] text-muted-foreground">A pessoa nasce pendente e sem grupo. Depois de criar, o Editar dela abre para marcar os grupos.</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm h-8 py-0" :disabled="creating" @click="showNew = false">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-8 py-0" :disabled="creating || !draft.email">{{ creating ? 'Criando…' : 'Criar' }}</button>
        </div>
      </form>
    </div>
  </div>
</template>
