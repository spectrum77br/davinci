<script setup lang="ts">
// Cadastros › Usuários (08/12/2026). Pedido do Marco: a lista de usuários sai de Configurações e
// vem para Cadastros, no padrão novo das tabelas (o de Categoria de venda, Banco, Origem fiscal), e
// as permissões deixam de ser as caixinhas por pessoa: são dos GRUPOS (a aba ao lado, Grupos). Só
// administrador (a aba, a página e as rotas). Fica na primeira fileira de Cadastros, na aba
// Usuários (lib/navGroups: TABS_USUARIOS), em /usuarios.
//   Barra: Buscar | Layout ▾ (colunas, "Filtrar" e a ordem; também arrastando o cabeçalho) | Excel |
//   Atualizar | + Incluir e, à direita, a peça de seleção (M-550): Selecionar todos | lixeira
//   (APAGA os marcados do banco, M-976; até 16/12 desabilitava, M-574) | "17 usuários · 0
//   selecionados" ×.
//   Tabela (.tabela-padrao): Nome | Grupos | Tags de envio | Centro de custo | UpSeller | AdsPower |
//   Threema | Status | Último login. Clicar na linha abre a janela da pessoa (components/UsuarioEditar.vue): os grupos,
//   os dados, as contas, o estoque, o marketing e a senha numa janela só.
//   M-952 (15/12/2026, Prévia 167): saíram da tabela (do Layout e do Excel junto) o E-mail, o Bling e
//   o botão Editar, como em 09/12 saíram Papel, Duoke, Tuta e Equipe: continuam no banco, e Tuta
//   também na janela da pessoa (M-965). Duoke e Equipe saíram da janela e do banco (M-977, 16/12).
//   O Threema é texto: troca na janela. O + Incluir pede o Nome e a Senha (letras e números).
//   O que já existia e continua: o Aprovar de quem está pendente ao lado do Status e os avisos do
//   Threema na janela da lixeira.
//   M-976 (16/12/2026, Prévia 172): a lista traz também os desabilitados de antes (Status "Inativo",
//   em cinza), para poder excluí-los; desativar continua pelo Status, na janela da pessoa.
//   M-1016 (17/12/2026): a coluna Centro de custo, logo depois das Tags de envio, só para ver: os
//   centros de Cadastros › Centro de custo que a pessoa enxerga (`centros_custo`, M-983). Troca na
//   janela da pessoa.
// Endereços de antes: /users vem para cá e /users/<id> abre aqui a janela da pessoa (?editar=<id>).
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Download, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import { textoAvisoPessoa, type EnviosDaPessoa } from '~/lib/enviosThreema'
import { caixasLigado, opcoesDeNomes, passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { detalheFalhouLote, rotaDeLote, useSelecaoLote, type DetalhesLote } from '~/composables/useSelecaoLote'
import { STATUS, csvDoExcel, erroDaApi, nomesDasTags, textoDosGrupos } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { CAMPO_DA_SENHA_NOVA, DICA_DA_SENHA, FRASE_DA_SENHA, SENHA_LETRAS_E_NUMEROS, faltaNaSenha } from '~/lib/senha'
import { TABS_USUARIOS } from '~/lib/navGroups'
import { compararNomes } from '~/lib/equipes'
import { TAGS_DE_ENVIO } from '~/lib/tagsDeEnvio'

definePageMeta({
  path: '/usuarios',
  middleware: ['admin'],
})

type UserRow = {
  id: string
  name: string | null
  role: 'admin' | 'user'
  status: 'pending' | 'active' | 'suspended'
  upseller: string | null
  adspower: string | null
  threema: string | null
  stock_tags: string[] | null
  // M-982: os id dos centros de custo que a pessoa vê; null = todos (também os criados depois).
  centros_custo?: string[] | null
  grupos: { id: number, nome: string }[]
  last_login_at: string | null
  disabled_at?: string | null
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
        { termo: 'Grupos', texto: 'o que a pessoa abre no DaVinci vem dos grupos em que ela está (a soma deles). As telas de cada grupo ficam na aba ao lado, Grupos. Quem ainda não entrou em nenhum (—) continua abrindo o que já abria.' },
        { termo: 'Administrador', texto: 'abre tudo e não entra em grupo.' },
        { termo: 'Tags de envio', texto: 'o que a pessoa vê do estoque: as tags de Cadastros › Estoque › Tag de envio.' },
        { termo: 'Centro de custo', texto: 'os produtos que a pessoa enxerga (Cadastros › Centro de custo). Troca na janela da pessoa.' },
        { termo: 'Clicar na linha', texto: 'abre a janela da pessoa: grupos, dados, contas (as equipes), tags de envio, marketing e senha. A caixinha só marca.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura em todas as colunas.' },
        { termo: 'Layout', texto: 'escolhe as colunas e, em "Filtrar", filtra por Grupos, Tags, Centro de custo e Status. Arraste a linha (ou o cabeçalho da tabela) para mudar a ordem.' },
        { termo: 'Excel', texto: 'baixa todos os usuários.' },
        { termo: '+ Incluir', texto: 'cadastra a pessoa com o nome e a senha e abre a janela dela, para marcar os grupos.' },
        { termo: 'Lixeira', texto: 'APAGA do DaVinci os usuários marcados (não voltam). Quem ainda responde por tarefa, garantia, Imobilizado ou cadastro em nome dele não sai: a janela mostra o motivo antes do Excluir. Para só desativar, troque o Status na janela da pessoa.' },
        { termo: 'Inativo', texto: 'quem foi desabilitado antes: aparece em cinza e pode ser excluído.' },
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
// As tags que existem hoje (Cadastros › Estoque › Tag de envio), sem o ponto: quem tem todas vê
// "Todas as tags". Sem resposta, valem as seis.
const tagsDoCadastro = ref<readonly string[]>(TAGS_DE_ENVIO)
async function carregarTags() {
  const r = await api<{ tags_envio?: string[] }>('/api/produto-cadastros/listas').catch(() => null)
  if (r?.tags_envio?.length) tagsDoCadastro.value = r.tags_envio.map((t) => t.replace(/^\./, '').toLowerCase())
}
// M-1016 (17/12/2026): os centros de custo de Cadastros › Centro de custo, para dar nome aos id da
// pessoa. Sem resposta (null), a coluna só sabe dizer "Todos os centros" de quem vê todos.
type Centro = { id: string, nome: string }
const centrosDoCadastro = ref<Centro[] | null>(null)
async function carregarCentros() {
  const r = await api<Centro[]>('/api/centros-custo').catch(() => null)
  if (r) centrosDoCadastro.value = r
}
async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    // M-976: com os desabilitados de antes (Inativo), para poder excluí-los.
    const [r] = await Promise.all([api<UserList>('/api/users?per_page=200&include_disabled=true'), carregarTags(), carregarCentros()])
    usuarios.value = [...r.items].sort((a, b) => (a.name || '').localeCompare(b.name || '', 'pt-BR'))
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
  { chave: 'grupos', rotulo: 'Grupos' },
  { chave: 'tags', rotulo: 'Tags de envio' },
  { chave: 'centro_custo', rotulo: 'Centro de custo' },
  { chave: 'upseller', rotulo: 'UpSeller' },
  { chave: 'adspower', rotulo: 'AdsPower' },
  { chave: 'threema', rotulo: 'Threema' },
  { chave: 'status', rotulo: 'Status' },
  { chave: 'ultimo_login', rotulo: 'Último login' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']
const VAZIO = '—'
const INATIVO = 'Inativo'

function fmtData(s: string | null): string {
  if (!s) return ''
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('pt-BR')
}
// As tags que a pessoa vê: as dela; o administrador, todas.
const tagsDe = (u: UserRow): readonly string[] => (u.role === 'admin' ? tagsDoCadastro.value : u.stock_tags ?? [])
// M-1016: os centros que a pessoa vê, pelo nome em A–Z; null = "Todos os centros" (o administrador,
// quem não tem lista e quem tem todos os do cadastro marcados); [] = nenhum ("—"). Sem a lista do
// cadastro, os nomes não aparecem: quem tem lista fica com "—".
const TODOS_OS_CENTROS = 'Todos os centros'
function centrosDe(u: UserRow): string[] | null {
  const dela = u.centros_custo
  if (u.role === 'admin' || dela == null) return null
  const cadastro = centrosDoCadastro.value
  if (!dela.length || !cadastro) return []
  if (cadastro.length && cadastro.every((c) => dela.includes(c.id))) return null
  return cadastro.filter((c) => dela.includes(c.id)).map((c) => c.nome).sort(compararNomes)
}
// O texto de cada célula (a busca, o Excel e a tela).
function texto(u: UserRow, c: Campo): string {
  switch (c) {
    case 'nome': return u.name || ''
    case 'grupos': return textoDosGrupos(u)
    case 'tags': return tagsDe(u).length && tagsDoCadastro.value.every((t) => tagsDe(u).includes(t)) ? 'Todas as tags' : nomesDasTags(u.stock_tags)
    case 'centro_custo': {
      const nomes = centrosDe(u)
      return nomes === null ? TODOS_OS_CENTROS : nomes.join(', ')
    }
    case 'upseller': return u.upseller || ''
    case 'adspower': return u.adspower || ''
    case 'threema': return u.threema || ''
    case 'status': return u.disabled_at ? INATIVO : STATUS[u.status] ?? u.status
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
// Grupos, Tags e Centro de custo têm vários por pessoa: a linha passa se ALGUM deles está marcado.
const FILTRAVEIS: Campo[] = ['grupos', 'tags', 'centro_custo', 'status']
function valores(u: UserRow, c: Campo): string[] {
  if (c === 'grupos') return u.role === 'admin' || !u.grupos?.length ? [textoDosGrupos(u)] : u.grupos.map((g) => g.nome)
  if (c === 'tags') return tagsDe(u).length ? tagsDe(u).map((t) => nomesDasTags([t])) : ['']
  if (c === 'centro_custo') {
    const nomes = centrosDe(u)
    return nomes === null ? [TODOS_OS_CENTROS] : nomes.length ? nomes : ['']
  }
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

// ── As marcadas: Excluir (M-976, a peça da M-550) ─────────────────────
// A lixeira APAGA os marcados do banco (até 16/12 desabilitava, M-574): a rota de lote apaga CADA um
// pela mesma função do DELETE (services/apagar_usuario) e recusa, com o motivo, o próprio usuário,
// administrador, sistema, gerente do OpenBot e quem tem tarefa, garantia, Imobilizado, e-mail ou
// dado do negócio em nome dele. Ao abrir, a janela pergunta a prévia (GET …/previa) e mostra, ao
// lado de cada nome, "pode excluir" ou o motivo; traz também o aviso e os do Threema ("Fulano recebe
// N envios"), que não seguram o botão. Trocar a busca ou o filtro e o Atualizar limpam a seleção.
const SO_ADMIN = 'Só administrador'
const AVISO_EXCLUIR =
  'Os usuários marcados são APAGADOS do DaVinci e não voltam. O que eles fizeram continua no Histórico, com o nome. Quem ainda responde por tarefa, garantia, Imobilizado ou cadastro em nome dele não sai: o motivo aparece aqui.'
const rotaUsuarios = rotaDeLote<UserRow>({ api, url: '/api/users/excluir-varios', idDe: (u) => u.id })
// A prévia, em pedaços de 50 (o endereço não cresce demais).
type Previa = { itens: { id: string, pode: boolean, motivo: string | null }[] }
async function previaDaLixeira(itens: UserRow[]): Promise<DetalhesLote> {
  const detalhes: DetalhesLote = {}
  for (let i = 0; i < itens.length; i += 50) {
    const ids = itens.slice(i, i + 50).map((u) => u.id).join(',')
    const r = await api<Previa>('/api/users/excluir-varios/previa', { query: { ids } })
    for (const x of r?.itens ?? []) detalhes[x.id] = x.pode ? 'pode excluir' : detalheFalhouLote(x.motivo || 'não sai')
  }
  return detalhes
}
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
        const aviso = textoAvisoPessoa(r, 'excluir este usuário')?.replace(/\nQuer mesmo [^\n]*$/, '')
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
  nomeDe: (u) => u.name || VAZIO,
  singular: 'usuário',
  plural: 'usuários',
  genero: 'o',
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    rotulo: 'Excluir',
    titulo: 'Excluir selecionados',
    frase: (itens) => (itens.length === 1 ? 'Excluir de vez o usuário marcado?' : `Excluir de vez os ${itens.length} usuários marcados?`),
    botao: 'Excluir',
    pode: isAdmin,
    dica: SO_ADMIN,
    detalhe: previaDaLixeira,
    lote: rotaUsuarios.lote,
    aoAbrir: (itens) => { void carregarAvisosThreema(itens) },
  },
  aoTerminar: () => carregar(),
})
async function atualizar() {
  selecao.limpar()
  await carregar()
}

// ── A janela da pessoa ────────────────────────────────────────────────
const editando = ref<string | null>(null)
function abrirEditar(id: string) {
  editando.value = id
}
function fecharEditar() {
  editando.value = null
  // O endereço de antes (/users/<id>) chega com ?editar=<id>: fechar a janela tira.
  if (route.query.editar) void router.replace({ query: { ...route.query, editar: undefined } })
}
// Clicar em qualquer lugar da linha abre a janela; na caixinha e no Aprovar, não.
function abrirPelaLinha(u: UserRow, e: Event) {
  const alvo = e.target as Element | null
  if (alvo?.closest?.('a, button, input, select, textarea, label, [data-caixa-selecao]')) return
  abrirEditar(u.id)
}

// ── + Incluir ─────────────────────────────────────────────────────────
// M-977 (16/12/2026): o Duoke saiu (da janela e do banco).
const LOGINS = [['tuta', 'Tuta'], ['upseller', 'UpSeller'], ['adspower', 'AdsPower'], ['threema', 'Threema']] as const
const rascunhoVazio = () => ({ name: '', password: '', tuta: '', upseller: '', adspower: '', threema: '' })
const CAMPO = 'mt-1 h-8 w-full rounded border border-input bg-background px-2 text-sm'
const showNew = ref(false)
const draft = ref(rascunhoVazio())
const creating = ref(false)
// O erro fica embaixo do campo dele; o de campo nenhum, no rodapé.
const errosNovo = reactive<{ name?: string, password?: string, geral?: string }>({})
const ERROS_DO_SERVIDOR: Record<string, ['name' | 'password', string]> = {
  nome_obrigatorio: ['name', 'Preencha o nome.'],
  nome_repetido: ['name', 'Já existe um usuário com este nome.'],
  // M-978 (16/12/2026): a regra é a de letras e números, a mesma do lib/senha e do servidor.
  senha_fraca: ['password', FRASE_DA_SENHA],
  senha_obvia: ['password', 'Senha fácil demais. Escolha outra.'],
}
function limparErrosNovo() {
  errosNovo.name = errosNovo.password = errosNovo.geral = undefined
}
function abrirNovo() {
  draft.value = rascunhoVazio()
  limparErrosNovo()
  showNew.value = true
}
async function createUser() {
  limparErrosNovo()
  // A senha vai como foi digitada (o espaço é recusado, não cortado).
  const d = Object.fromEntries(Object.entries(draft.value).map(([k, v]) => [k, k === 'password' ? v : v.trim()]).filter(([, v]) => v))
  if (!d.name) errosNovo.name = ERROS_DO_SERVIDOR.nome_obrigatorio[1]
  errosNovo.password = faltaNaSenha(d.password ?? '') || undefined
  if (errosNovo.name || errosNovo.password) return
  creating.value = true
  try {
    const criado = await api<UserRow>('/api/users', { method: 'POST', body: d })
    showNew.value = false
    await carregar()
    // A pessoa nasce pendente e sem grupo: a janela dela abre para marcar os grupos.
    if (criado?.id) abrirEditar(criado.id)
  } catch (e: any) {
    // A frase do servidor vale mais: no nome repetido, ela diz se a pessoa está desabilitada (fora da lista).
    const d = e?.data?.detail
    const [campo, frase] = ERROS_DO_SERVIDOR[d?.code] ?? ['geral', erroDaApi(e)]
    errosNovo[campo as 'geral'] = d?.mensagem || frase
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
            placeholder="buscar nome, grupo…"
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
        <button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrirNovo">
          <Plus class="mr-1 size-4" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela>
            <p class="rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-xs" data-aviso="excluir">
              {{ AVISO_EXCLUIR }}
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
         cabeçalho preso (duas fileiras de abas: 290px). Na frente a caixinha de seleção. -->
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
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !usuarios.length ? 'Nenhum usuário' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="u in naTela" :key="u.id" class="cursor-pointer" tabindex="0" :data-usuario="u.id" @click="abrirPelaLinha(u, $event)" @keydown.enter.self="abrirEditar(u.id)">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="u" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0"
              :class="[c.chave === 'nome' ? 'text-left' : 'text-center', c.chave === 'status' && u.disabled_at ? 'text-muted-foreground' : '']"
              :data-celula="c.chave"
              :data-inativo="c.chave === 'status' && u.disabled_at ? '' : undefined"
            >
              {{ texto(u, c.chave) || VAZIO }}
              <button v-if="c.chave === 'status' && u.status === 'pending' && !u.disabled_at" type="button" class="btn btn-sm ml-2 h-6 py-0" data-acao="aprovar" @click="approve(u)">Aprovar</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UsuarioEditar v-if="editando" :key="editando" class="!mt-0" :user-id="editando" :tags-de-envio="tagsDoCadastro" @fechar="fecharEditar" @mudou="carregar" />

    <!-- + Incluir: o Nome e a Senha; os grupos, as equipes e as tags, na janela que abre em seguida. -->
    <div v-if="showNew" class="fixed inset-0 !mt-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Novo usuário" data-usuario-novo @click.self="showNew = false">
      <form class="max-h-[92vh] w-full max-w-2xl space-y-4 overflow-y-auto rounded-lg border bg-background p-5 shadow-lg" novalidate @submit.prevent="createUser">
        <div class="flex items-center">
          <h2 class="font-semibold">Novo usuário</h2>
          <button type="button" class="ml-auto rounded p-1 hover:bg-muted" aria-label="Fechar" @click="showNew = false"><X class="size-4" /></button>
        </div>
        <section class="space-y-2" data-secao="dados">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Dados</h3>
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label class="block text-xs">Nome *
              <input v-model="draft.name" type="text" maxlength="255" autocomplete="off" :class="CAMPO" :aria-invalid="!!errosNovo.name" data-campo="nome" />
              <span v-if="errosNovo.name" role="alert" class="mt-1 block text-destructive" data-erro="nome">{{ errosNovo.name }}</span>
            </label>
            <label v-for="[k, nome] in LOGINS" :key="k" class="block text-xs">{{ nome }}
              <input v-model="draft[k]" type="text" autocomplete="off" :placeholder="k === 'threema' ? 'ex. CDSA84BZ' : undefined" :class="CAMPO" :data-campo="k" />
            </label>
          </div>
        </section>
        <section class="space-y-2" data-secao="senha">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Senha de acesso</h3>
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label class="block text-xs">Senha *
              <input v-model="draft.password" v-bind="CAMPO_DA_SENHA_NOVA" type="text" autocomplete="new-password" :placeholder="SENHA_LETRAS_E_NUMEROS" :class="CAMPO" :aria-invalid="!!errosNovo.password" data-campo="senha" />
              <span v-if="errosNovo.password" role="alert" class="mt-1 block text-destructive" data-erro="senha">{{ errosNovo.password }}</span>
              <span v-else class="mt-1 block text-muted-foreground" data-dica="senha">{{ DICA_DA_SENHA }}</span>
            </label>
          </div>
        </section>
        <div class="flex items-center justify-end gap-2">
          <p v-if="errosNovo.geral" role="alert" class="mr-auto min-w-0 flex-1 text-xs text-destructive" data-erro="geral">{{ errosNovo.geral }}</p>
          <button type="button" class="btn btn-sm h-8 py-0" :disabled="creating" @click="showNew = false">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-8 py-0" :disabled="creating" data-acao="criar">{{ creating ? 'Criando…' : 'Criar' }}</button>
        </div>
      </form>
    </div>
  </div>
</template>
