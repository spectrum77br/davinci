<script setup lang="ts">
// Cadastros › Grupos (08/12/2026; "Usuários grupos" até a M-952). Pedido do Marco: as permissões
// saem das caixinhas por pessoa (Configurações › Usuários e Permissões) e passam a ser de GRUPOS ("Vendas", "Estoque"…):
// cada grupo diz quais telas libera (ver, editar, excluir) e a pessoa abre a soma dos grupos em
// que está (quem entra e quem sai: Cadastros › Usuários, clicando na pessoa). Administrador abre tudo, sem
// grupo. Só administrador (a aba, a página e as rotas: routers/acesso_grupos.py). Fica na primeira
// fileira de Cadastros, dentro da aba Usuários (lib/navGroups: TABS_USUARIOS), em /usuarios-grupos.
//   Barra: Buscar | Layout ▾ | Excel | Atualizar | + Incluir e, à direita, a peça de seleção
//   (M-550): Selecionar todos | lixeira | "3 grupos · 0 selecionados" ×. A lixeira mostra o uso de
//   cada grupo ("Sem pessoas", "3 pessoas"); o grupo que ainda tem pessoas não sai.
//   Tabela (.tabela-padrao): Grupo | Descrição | Telas | Colunas fechadas | Pessoas e, no fim, o
//   botão Editar (a linha também abre): components/UsuarioGrupoEditar.vue, com as caixinhas das
//   telas e, desde 09/12/2026, as colunas das tabelas de cada tela (o que o grupo desliga).
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Download, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { caixasLigado, opcoesDeNomes, passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { csvDoExcel, erroDaApi, textoDasColunas, type Grupo, type ListaDeGrupos, type TabelaDoGrupo } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { TABS_USUARIOS } from '~/lib/navGroups'

definePageMeta({
  path: '/usuarios-grupos',
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Grupos',
      itens: [
        { termo: 'Grupo', texto: 'um conjunto de telas do DaVinci (ver, editar, excluir). A pessoa abre a soma dos grupos em que está.' },
        { termo: 'Pessoas', texto: 'quem está no grupo. Para pôr ou tirar alguém: Cadastros › Usuários, clique na pessoa.' },
        { termo: 'Editar', texto: 'abre o grupo com as caixinhas das telas. Se a mudança tirar ou der tela a alguém do grupo, a janela mostra quem muda antes de gravar.' },
        { termo: 'Lojas e tags', texto: 'não são do grupo: ficam em cada pessoa (equipe, contas e tags de envio).' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: '+ Incluir', texto: 'cria um grupo; dá para começar copiando as telas que uma pessoa abre hoje.' },
        { termo: 'Lixeira', texto: 'exclui os grupos marcados. O grupo que ainda tem pessoas não sai: tire as pessoas antes.' },
      ],
    },
    { titulo: 'Observação', itens: ['Esta tela é só para administradores.'] },
  ],
})

// ── O que vem do servidor ─────────────────────────────────────────────
type PessoaParaCopiar = { id: string, nome: string, permissions: Record<string, any> }
const grupos = ref<Grupo[]>([])
const telas = ref<string[]>([])
// As tabelas com colunas que um grupo pode desligar (09/12/2026), para a janela e a coluna Colunas.
const tabelas = ref<TabelaDoGrupo[]>([])
const pessoas = ref<PessoaParaCopiar[]>([])
const carregando = ref(false)
const lido = ref(false)
const erro = ref<string | null>(null)
async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<ListaDeGrupos>('/api/acesso/grupos')
    grupos.value = r.grupos
    telas.value = r.telas
    tabelas.value = r.tabelas ?? []
    lido.value = true
  } catch (e) {
    erro.value = erroDaApi(e, 'Não consegui carregar os grupos.')
  } finally {
    carregando.value = false
  }
}
// Para o "Copiar as telas de" do grupo novo: quem não é administrador (melhor esforço).
async function carregarPessoas() {
  try {
    const r = await api<{ items: { id: string, name: string | null, email: string, role: string, permissions: Record<string, any> }[] }>('/api/users?per_page=200')
    pessoas.value = r.items
      .filter((u) => u.role !== 'admin')
      .map((u) => ({ id: u.id, nome: u.name || u.email, permissions: u.permissions || {} }))
      .sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR'))
  } catch { pessoas.value = [] }
}

// ── Colunas ───────────────────────────────────────────────────────────
const COLUNAS = [
  { chave: 'nome', rotulo: 'Grupo' },
  { chave: 'descricao', rotulo: 'Descrição' },
  { chave: 'telas', rotulo: 'Telas' },
  // 09/12/2026: o que o grupo fecha nas tabelas ("Contas: sem Senha · sem Layout"); vazio = tudo à vista.
  { chave: 'colunas', rotulo: 'Colunas fechadas' },
  { chave: 'pessoas', rotulo: 'Pessoas' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']
const VAZIO = '—'
const nomesDasPessoas = (g: Grupo) => g.pessoas.map((p) => p.nome)
function texto(g: Grupo, c: Campo): string {
  switch (c) {
    case 'nome': return g.nome
    case 'descricao': return g.descricao
    case 'telas': return `${g.telas} ${g.telas === 1 ? 'tela' : 'telas'}`
    case 'colunas': return textoDasColunas(g, tabelas.value)
    case 'pessoas': return nomesDasPessoas(g).join(', ')
  }
}

const CHAVE_COLUNAS_OCULTAS = 'cadastroUsuariosGrupos.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastroUsuariosGrupos.colunasOrdem' })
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
  void carregarPessoas()
})

// ── Busca e filtro ────────────────────────────────────────────────────
const busca = ref('')
// "Filtrar" só nas Pessoas (o grupo passa se ALGUMA das marcadas está nele; o vazio = sem pessoas).
const filtros = reactive<Record<string, string[]>>({})
const pessoasDoFiltro = (g: Grupo) => (g.pessoas.length ? nomesDasPessoas(g) : [''])
const opcoes = computed(() => ({ pessoas: opcoesDeNomes(grupos.value.flatMap(pessoasDoFiltro)) }) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const naTela = computed(() => grupos.value.filter((g) =>
  passaBusca(COLUNAS.map((c) => texto(g, c.chave)), busca.value)
  && (!caixasLigado(filtros.pessoas, opcoes.value.pessoas) || pessoasDoFiltro(g).some((n) => !filtros.pessoas.includes(n)))))

// ── Excluir vários (a peça da M-550) ──────────────────────────────────
const lote = rotaDeLote<Grupo>({ api, url: '/api/acesso/grupos/excluir-varios', idDe: (g) => String(g.id) })
const selecao = useSelecaoLote<Grupo>({
  itens: naTela,
  idDe: (g) => String(g.id),
  nomeDe: (g) => g.nome,
  singular: 'grupo',
  plural: 'grupos',
  genero: 'o',
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    // O uso de cada um ("Sem pessoas", "3 pessoas"): o que tem pessoas volta recusado.
    detalhe: lote.detalhe,
    lote: lote.lote,
    frase: (itens) => (itens.length === 1 ? `Excluir o grupo ${itens[0].nome}?` : `Excluir os ${itens.length} grupos marcados?`),
  },
  aoTerminar: () => carregar(),
})
async function atualizar() {
  selecao.limpar()
  await carregar()
}

// ── Editar e + Incluir (a janela do grupo) ────────────────────────────
// `false` = fechada; `null` = grupo novo.
const editando = ref<Grupo | null | false>(false)
function abrirPelaLinha(g: Grupo, e: Event) {
  const alvo = e.target as Element | null
  if (alvo?.closest?.('a, button, input, select, textarea, label, [data-caixa-selecao]')) return
  editando.value = g
}

// ── Excel ─────────────────────────────────────────────────────────────
function baixarExcel() {
  if (!grupos.value.length) return
  const colunas = colunasOrdenadas.value
  const linhas = [colunas.map((c) => c.rotulo), ...grupos.value.map((g) => colunas.map((c) => texto(g, c.chave) || VAZIO))]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-usuarios-grupos-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

await carregar()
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
            placeholder="buscar grupo, pessoa..."
            aria-label="Buscar grupo"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
            data-campo="busca"
          />
        </div>
        <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!grupos.length" title="Baixar todas as informações desta tabela" data-acao="excel" @click="baixarExcel">
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="editando = null">
          <Plus class="mr-1 size-4" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>
    <SelecaoLoteResultado :selecao="selecao" />

    <div class="overflow-x-auto scroll-pt-10 rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-290px))] lg:overflow-auto">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'telas' ? 'w-28 text-center' : 'text-left'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
            <th class="h-[34px] w-20 px-2 py-[5px]" aria-label="Editar" data-coluna="editar"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="colunasVisiveis.length + 2" class="py-6 text-center text-muted-foreground" data-vazio>
              {{ carregando ? 'Carregando...' : lido && !grupos.length ? 'Nenhum grupo ainda: use + Incluir (dá para copiar as telas de uma pessoa)' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="g in naTela" :key="g.id" class="cursor-pointer" :data-grupo="g.id" @click="abrirPelaLinha(g, $event)">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="g" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] px-2 py-0"
              :class="c.chave === 'telas' ? 'whitespace-nowrap text-center' : 'text-left'"
              :data-celula="c.chave"
            >{{ texto(g, c.chave) || VAZIO }}</td>
            <td class="h-[34px] w-20 px-2 py-0 text-center" data-coluna="editar">
              <button type="button" class="btn btn-sm btn-primary h-6 py-0" data-acao="editar" @click="editando = g">Editar</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UsuarioGrupoEditar
      v-if="editando !== false"
      :key="editando ? editando.id : 'novo'"
      :grupo="editando"
      :telas="telas"
      :tabelas="tabelas"
      :pessoas="pessoas"
      @fechar="editando = false"
      @salvo="carregar"
    />
  </div>
</template>
