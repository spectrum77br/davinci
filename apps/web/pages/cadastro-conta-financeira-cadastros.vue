<script setup lang="ts">
// Cadastros › Cadastros › Financeiro › Conta financeira › Banco e › Categoria (M-1119, Prévia 202, 19/12/2026,
// pedido do dono: "Troque o nome da aba para banco. Crie uma subaba chamada categoria [...] Dessa forma, teremos
// categoria em contas, parceiro e contas financeiras"). Uma página para as duas subabas
// (/cadastros/financeiro-conta-banco e /cadastros/financeiro-conta-categoria; o :aba diz qual), os cadastros da
// M-1118 (/api/financeiro/contas-financeiras/bancos e /categorias), que eram texto digitado (o banco) e uma lista
// fixa no código (o tipo). Molde: Contas › Grupo e Tipo (pages/cadastro-financeiro-grupo-tipo.vue). Só
// administrador, como as outras do Financeiro (a aba, a página e o servidor).
//   - Banco: colunas Banco (à esquerda, digitado) | Categoria (menu: só as categorias ativas que funcionam como
//     banco ou carteira, A–Z) | Ativo. No Incluir, Banco * e Categoria * obrigatórios.
//   - Categoria: colunas Categoria (digitada) | O que a conta pede (menu: "Empresa, banco, agência e conta",
//     "Empresa", "Banco" = funciona como banco, caixa, carteira) | Ativa. No Incluir, Categoria * e O que a conta
//     pede * obrigatórios. É o "O que a conta pede" que decide os campos da conta financeira, nunca o nome.
//   - NÃO há coluna de contagem.
//   - Barra: buscar | Layout | Atualizar | + Incluir; à direita, a peça da M-550: Selecionar todos | lixeira
//     | "11 bancos · 0 selecionados" ("3 categorias · 0 selecionadas"). Excluir o que está em uso mostra o
//     motivo do servidor ("Em uso em 4 contas financeiras."; na categoria, "Em uso em 5 bancos e 4 contas
//     financeiras.") e oferece desativar. O inativo some dos menus da Conta financeira; quem já tem continua.
//   - O servidor grava os nomes em minúsculas ("stone", "mercado pago") e recusa o repetido; com uso, o que a
//     categoria pede e a categoria do banco não mudam (a frase dele aparece e a célula volta).
//   - A–Z pelo nome; a ordem e as colunas escondidas do Layout ficam neste navegador, uma chave por subaba.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { detalheTextoLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  path: '/cadastros/:aba(financeiro-conta-banco|financeiro-conta-categoria)',
  // Banco ↔ Categoria monta a tela de novo (lista, colunas, filtro e seleção de cada um).
  key: (r) => r.path,
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()
const route = useRoute()

// ── As duas subabas ───────────────────────────────────────────────────
type Campo = 'nome' | 'categoria_id' | 'funciona_como' | 'ativo'
type Opcao = { valor: string | boolean, rotulo: string }
const ROTA_CATEGORIAS = '/api/financeiro/contas-financeiras/categorias'
const ROTA_BANCOS = '/api/financeiro/contas-financeiras/bancos'
// O que a conta pede (o `funciona_como` que o servidor guarda e o que a tela mostra), na ordem do pedido.
const PEDE: Opcao[] = [
  { valor: 'banco', rotulo: 'Empresa, banco, agência e conta' },
  { valor: 'caixa', rotulo: 'Empresa' },
  { valor: 'carteira', rotulo: 'Banco' },
]
const SIM_NAO: Opcao[] = [{ valor: true, rotulo: 'Sim' }, { valor: false, rotulo: 'Não' }]
const SUBABAS = {
  'financeiro-conta-banco': {
    rota: ROTA_BANCOS,
    titulo: 'Banco',
    singular: 'banco',
    plural: 'bancos',
    genero: 'o',
    guardado: 'contaFinanceiraBancos',
    colunas: [
      { chave: 'nome', rotulo: 'Banco' },
      { chave: 'categoria_id', rotulo: 'Categoria' },
      { chave: 'ativo', rotulo: 'Ativo' },
    ],
  },
  'financeiro-conta-categoria': {
    rota: ROTA_CATEGORIAS,
    titulo: 'Categoria',
    singular: 'categoria',
    plural: 'categorias',
    genero: 'a',
    guardado: 'contaFinanceiraCategorias',
    colunas: [
      { chave: 'nome', rotulo: 'Categoria' },
      { chave: 'funciona_como', rotulo: 'O que a conta pede' },
      { chave: 'ativo', rotulo: 'Ativa' },
    ],
  },
} as const satisfies Record<string, { rota: string, titulo: string, singular: string, plural: string, genero: 'o' | 'a', guardado: string, colunas: ReadonlyArray<{ chave: Campo, rotulo: string }> }>
type Aba = keyof typeof SUBABAS
const aba: Aba = String(route.params.aba ?? '') in SUBABAS ? (String(route.params.aba) as Aba) : 'financeiro-conta-banco'
const sub = SUBABAS[aba]
const ehBanco = aba === 'financeiro-conta-banco'
const ROTA = sub.rota
const COLUNAS: ReadonlyArray<{ chave: Campo, rotulo: string }> = sub.colunas
// A ajuda da tela (o "?" do topo), com o caminho de cada subaba.
const CAMINHO = `Cadastros › Financeiro › Conta financeira › ${sub.titulo}`
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: ehBanco
        ? [
            { termo: CAMINHO, texto: 'os bancos que a Conta financeira escolhe na coluna Banco, em A–Z, cada um com a categoria dele.' },
            { termo: 'Categoria', texto: 'só as que funcionam como banco ou carteira (Cadastros › Financeiro › Conta financeira › Categoria). A conta financeira só oferece os bancos da categoria dela.' },
            { termo: 'Ativo', texto: 'o inativo sai do menu da Conta financeira; quem já tem continua mostrando.' },
          ]
        : [
            { termo: CAMINHO, texto: 'as categorias da coluna Categoria da Conta financeira, em A–Z.' },
            { termo: 'O que a conta pede', texto: '"Empresa, banco, agência e conta", "Empresa" ou "Banco": os campos que a conta financeira dessa categoria pede.' },
            { termo: 'Ativa', texto: 'a inativa sai do menu da Conta financeira; quem já tem continua mostrando.' },
          ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'mostra, esconde e muda a ordem das colunas e filtra as linhas. Fica neste navegador.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: ehBanco ? 'banco novo: Banco e Categoria obrigatórios (o nome não pode repetir).' : 'categoria nova: Categoria e O que a conta pede obrigatórios (o nome não pode repetir).' },
        { termo: 'Lixeira', texto: `exclui ${sub.genero === 'a' ? 'as marcadas' : 'os marcados'}. Em uso não sai: a janela diz o motivo e oferece desativar.` },
      ],
    },
  ],
})

// O campo do Ativo no servidor: `ativo` no banco, `ativa` na categoria (a coluna guarda 'ativo' nas duas).
const CAMPO_ATIVO = ehBanco ? 'ativo' : 'ativa'
// À esquerda só o nome; o resto no centro.
const ESQUERDA: Campo[] = ['nome']

// A linha como a tela usa: `ativo` nas duas (a categoria vem com `ativa`). No banco, a categoria (id e nome).
type Linha = { id: string, nome: string, categoria_id?: string, categoria?: string, funciona_como?: string, ativo: boolean }
type Categoria = { id: string, nome: string, funciona_como: string, ativa: boolean }
const daLinha = (r: any): Linha => ({ ...r, ativo: Boolean(r?.[CAMPO_ATIVO]) })

const VAZIO = '—'
// Como está no servidor; `lido` = a última leitura deu certo.
const gravados = ref<Linha[]>([])
// No Banco: as categorias, para o menu e para o nome da coluna.
const categorias = ref<Categoria[]>([])
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

function msgErro(e: any): string {
  const detail = e?.data?.detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, '')
  return typeof detail === 'string' ? detail : detail?.mensagem || detail?.code || e?.message || 'erro'
}

// Uma ida ao servidor por vez, na ordem dos cliques: o Atualizar clicado logo depois de mexer numa
// célula só lê quando ela já gravou.
let fila = Promise.resolve()
function naFila(tarefa: () => Promise<void>): Promise<void> {
  erro.value = null
  fila = fila.then(tarefa).catch((e) => { erro.value = msgErro(e) })
  return fila
}
// O mesmo lugar na fila para a rota de lote, mas a resposta e o erro voltam para a peça.
function naVez<T>(tarefa: () => Promise<T>): Promise<T> {
  const vez = fila.then(tarefa)
  fila = vez.then(() => {}, () => {})
  return vez
}

async function carregar() {
  carregando.value = true
  lido.value = false
  try {
    // No Banco, as categorias primeiro: o menu delas abre mesmo se a lista falhar.
    if (ehBanco) {
      const c = await api<Categoria[]>(ROTA_CATEGORIAS)
      categorias.value = Array.isArray(c) ? c : []
    }
    const r = await api<any[]>(ROTA)
    gravados.value = Array.isArray(r) ? r.map(daLinha) : []
    lido.value = true
    aplicarFiltros()
  } finally {
    carregando.value = false
  }
}

const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
// O menu Categoria do Banco: só as ativas que funcionam como banco ou carteira, em A–Z.
const categoriasDoBanco = computed(() => categorias.value
  .filter((c) => c.ativa && (c.funciona_como === 'banco' || c.funciona_como === 'carteira'))
  .sort((a, b) => az(a.nome, b.nome)))
const OPCOES = computed<Partial<Record<Campo, Opcao[]>>>(() => ({
  categoria_id: categoriasDoBanco.value.map((c) => ({ valor: c.id, rotulo: c.nome })),
  funciona_como: PEDE,
  ativo: SIM_NAO,
}))
// O nome da categoria do banco: o do cadastro (mesmo inativa) ou o que o servidor mandou.
const nomeDaCategoria = (row: Linha) => categorias.value.find((c) => c.id === row.categoria_id)?.nome ?? row.categoria ?? ''
function rotuloDe(campo: Campo, valor: unknown): string {
  return OPCOES.value[campo]?.find((o) => o.valor === valor)?.rotulo ?? ''
}

// ── Editar ────────────────────────────────────────────────────────────
// A célula mostra o valor novo já ao sair dela, por cima do gravado; recusado (em uso, nome repetido), o
// gravado reaparece e a frase do servidor aparece no alto.
const emEspera = ref<{ id: string, naTela: Partial<Linha> }[]>([])
const linhas = computed(() => gravados.value
  .map((row): Linha => Object.assign({}, row, ...emEspera.value.filter((m) => m.id === row.id).map((m) => m.naTela)))
  .sort((a, b) => az(a.nome, b.nome)))

// O corpo do PATCH (o Ativo com o nome do servidor) e o que a linha mostra.
function corpoDe(mudou: Partial<Linha>): Record<string, unknown> {
  const { ativo, ...resto } = mudou
  return ativo === undefined ? resto : { ...resto, [CAMPO_ATIVO]: ativo }
}
function gravar(id: string, mudou: Partial<Linha>, naTela: Partial<Linha> = mudou) {
  emEspera.value.push({ id, naTela })
  return naFila(async () => {
    try {
      const row = gravados.value.find((c) => c.id === id)
      if (!row) return
      const volta = await api<any>(`${ROTA}/${id}`, { method: 'PATCH', body: corpoDe(mudou) })
      Object.assign(row, volta && typeof volta === 'object' && 'id' in volta ? daLinha(volta) : naTela)
    } finally {
      emEspera.value.shift() // uma por vez, na ordem: a primeira é esta
    }
  })
}

// O que a célula mostra (e o que a busca e o Filtrar do Layout leem); vazio = "—" na tela.
function textoDe(row: Linha, campo: Campo): string {
  if (campo === 'nome') return row.nome ?? ''
  if (campo === 'categoria_id') return nomeDaCategoria(row)
  return rotuloDe(campo, row[campo])
}

// O nome: o campo fica por cima do texto da célula e só aparece no foco, já com o valor dela. Esse
// valor fica guardado no campo (defaultValue): sair sem digitar não grava.
function preencher(row: Linha, e: Event) {
  const entrada = e.target as HTMLInputElement
  entrada.value = entrada.defaultValue = row.nome ?? ''
}
function sair(e: Event) {
  (e.target as HTMLInputElement).blur()
}
function aoSair(row: Linha, e: Event) {
  const entrada = e.target as HTMLInputElement
  const valor = entrada.value.trim()
  if (valor === entrada.defaultValue.trim()) return
  if (!valor) {
    erro.value = `${ehBanco ? 'O Banco é obrigatório' : 'A Categoria é obrigatória'}.`
    return
  }
  void gravar(row.id, { nome: valor })
}

// ── Menus (Categoria, O que a conta pede e Ativo) ─────────────────────
// Um aberto por vez: "<campo>:<id da linha>" ('' = a linha nova).
const menuAberto = ref<string | null>(null)
function abrirMenu(campo: Campo, row: Linha, abrir: boolean) {
  menuAberto.value = abrir ? `${campo}:${row.id}` : null
}
const menuDe = (campo: Campo, row: Linha) => menuAberto.value === `${campo}:${row.id}`
function escolher(row: Linha, campo: Campo, valor: string | boolean) {
  // A categoria do banco: a linha mostra o nome dela até o servidor responder.
  const naTela = campo === 'categoria_id' ? { categoria_id: String(valor), categoria: rotuloDe(campo, valor) } : { [campo]: valor }
  if (!row.id) Object.assign(row, naTela)
  else if (valor !== row[campo]) void gravar(row.id, { [campo]: valor }, naTela)
  menuAberto.value = null
}

// ── Novo (o "+ Incluir" da barra) ─────────────────────────────────────
// A linha do topo, ainda sem id. Enquanto o servidor não responde (`salvando`), ela fica parada.
const novo = ref<Linha | null>(null)
const salvando = ref(false)
const moldura = ref<HTMLElement | null>(null)
function abrirNovo() {
  novo.value = ehBanco ? { id: '', nome: '', categoria_id: '', categoria: '', ativo: true } : { id: '', nome: '', funciona_como: '', ativo: true }
  moldura.value?.scrollTo(0, 0)
}
function cancelarNovo() {
  novo.value = null
  erro.value = null
}
function salvarNovo() {
  const n = novo.value
  if (!n || salvando.value) return
  if (!n.nome.trim() || (ehBanco ? !n.categoria_id : !n.funciona_como)) {
    erro.value = ehBanco ? 'Preencha o Banco e a Categoria.' : 'Preencha a Categoria e O que a conta pede.'
    return
  }
  const corpo = ehBanco
    ? { nome: n.nome.trim(), categoria_id: n.categoria_id, ativo: n.ativo }
    : { nome: n.nome.trim(), funciona_como: n.funciona_como, ativa: n.ativo }
  salvando.value = true
  return naFila(async () => {
    const criado = await api<Linha>(ROTA, { method: 'POST', body: corpo })
      .finally(() => { salvando.value = false })
    novo.value = null
    await carregar()
    // O novo aparece mesmo com busca ou filtro ligado.
    idsVisiveis.value.add(criado.id)
  })
}

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = `${sub.guardado}.colunasOcultas`
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}
// M-471: a ordem das colunas, arrastando a linha no Layout ▾; fica neste navegador.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: `${sub.guardado}.colunasOrdem` })
// A linha nova precisa de todas, mesmo as escondidas.
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => novo.value || !colunasOcultas.value.includes(c.chave)))

// Lido só depois de montar (no servidor não há localStorage).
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
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro; valor novo entra marcado).
const filtros = reactive(Object.fromEntries(COLUNAS.map((c) => [c.chave, [] as string[]])) as Record<Campo, string[]>)
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(linhas.value.map((row) => textoDe(row, c.chave)))]),
) as Record<Campo, OpcaoFiltro[]>)
function filtroLigado(campo: Campo): boolean {
  return caixasLigado(filtros[campo], opcoes.value[campo])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar): editar uma célula
// não faz a linha sumir da tela. A busca olha o nome (no Banco, também a categoria).
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  idsVisiveis.value = new Set(linhas.value
    .filter((row) => passaBusca(ehBanco ? [row.nome, nomeDaCategoria(row)] : [row.nome], busca.value)
      && COLUNAS.every((c) => passaCaixas(chaveNome(textoDe(row, c.chave)), filtros[c.chave], opcoes.value[c.chave])))
    .map((row) => row.id))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
const visiveis = computed(() => linhas.value.filter((row) => idsVisiveis.value.has(row.id)))
const nenhumaLinha = computed(() => !novo.value && !visiveis.value.length)
// Coluna da caixinha + as à vista.
const totalColunas = computed(() => colunasVisiveis.value.length + 1)

// ── Excluir vários (a peça da M-550) ──────────────────────────────────
const rotaLote = rotaDeLote<Linha>({ api, url: `${ROTA}/excluir-varios`, idDe: (c) => c.id })
const selecao = useSelecaoLote<Linha>({
  itens: () => visiveis.value,
  idDe: (c) => c.id,
  nomeDe: (c) => c.nome,
  singular: sub.singular,
  plural: sub.plural,
  genero: sub.genero,
  // Não fica guardada: mudar a busca ou o Filtrar do Layout limpa (o Atualizar também, abaixo).
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: (ids, ctx) => naVez(() => rotaLote.lote(ids, ctx)),
    lista: false, // a lista da janela é a da tela: "stone (em uso em 29 contas financeiras)"
  },
  aoTerminar: () => naFila(carregar),
})
// O Atualizar limpa a seleção e relê (a releitura depois do Excluir não limpa os recusados).
function atualizar() {
  selecao.limpar()
  return naFila(carregar)
}
// Excluir o que está em uso: o motivo (no resultado da peça) e, aqui, desativar os recusados que
// ainda estão ativos.
const recusadosAtivos = computed(() => {
  const ids = new Set((selecao.resultado?.recusados ?? []).map((r) => String(r.id)))
  return linhas.value.filter((c) => ids.has(c.id) && c.ativo)
})
const textoEmUso = ehBanco
  ? 'O banco em uso não sai: continua na lista e pode ser desativado.'
  : 'A categoria em uso não sai: continua na lista e pode ser desativada.'
const textoDesativar = computed(() => {
  const n = recusadosAtivos.value.length
  if (ehBanco) {
    return n === 1
      ? 'O banco que não pôde sair pode ser desativado: fica no cadastro, como inativo.'
      : `Os ${n} bancos que não puderam sair podem ser desativados: ficam no cadastro, como inativos.`
  }
  return n === 1
    ? 'A categoria que não pôde sair pode ser desativada: fica no cadastro, como inativa.'
    : `As ${n} categorias que não puderam sair podem ser desativadas: ficam no cadastro, como inativas.`
})
function desativarRecusados() {
  const alvo = recusadosAtivos.value.map((c) => c.id)
  return naFila(async () => {
    for (const id of alvo) await api(`${ROTA}/${id}`, { method: 'PATCH', body: { [CAMPO_ATIVO]: false } })
    // Feito: o aviso fecha e os que ficaram marcados saem da seleção.
    selecao.fecharResultado()
    selecao.limpar()
    await carregar()
  })
}

// Quadros do "Filtrar" abertos no Layout ▾ (vários de uma vez): coluna -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(campo: Campo) {
  if (campo in quadros) delete quadros[campo]
  else quadros[campo] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(campo: Campo): boolean {
  return opcoes.value[campo].filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(campo: Campo, valor: string, sim: boolean) {
  const resto = filtros[campo].filter((v) => v !== valor)
  filtros[campo] = sim ? resto : [...resto, valor]
}
function marcarValores(campo: Campo, sim: boolean) {
  filtros[campo] = sim ? [] : opcoes.value[campo].map((o) => o.valor)
}

// Depois dos filtros: o carregar() já os aplica nas linhas que chegam.
await naFila(carregar)
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            :placeholder="`buscar ${sub.singular}...`"
            :aria-label="`Buscar ${sub.singular}`"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ como o da Conta financeira: as caixinhas das colunas e o "Filtrar" de cada uma. Filtro
             ligado: botão cheio na cor do tema. Arrastar a linha muda a ordem das colunas. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
            >
              Layout
              <ChevronDown class="ml-1 h-3 w-3" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
              <div class="border-t pt-1">
                <div
                  v-for="c in colunasOrdenadas"
                  :key="c.chave"
                  :class="classeDaColuna(c.chave)"
                  :style="estiloDaColuna(c.chave)"
                  :data-ordem-item="c.chave"
                >
                  <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="!colunasOcultas.includes(c.chave)"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                    <button
                      type="button"
                      class="shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                      :aria-expanded="c.chave in quadros"
                      :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                      @click="alternarQuadro(c.chave)"
                    >
                      {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div v-if="c.chave in quadros" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
                    <input
                      v-if="temBusca(c.chave)"
                      v-model="quadros[c.chave]"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar..."
                      :aria-label="`Buscar em ${c.rotulo}`"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="flex h-6 items-center gap-2">
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
                    </div>
                    <div class="max-h-[132px] overflow-y-auto">
                      <label
                        v-for="o in opcoes[c.chave]"
                        v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="!filtros[c.chave].includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!!novo || !isAdmin"
          :title="isAdmin ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrirNovo"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- À direita, a barra da peça: Selecionar todos | lixeira | "11 bancos · 0 selecionados" ×. Na
             janela, cada um com o uso entre parênteses. -->
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela="{ itens, detalhes }">
            <ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-selecao>
              <li v-for="c in itens" :key="c.id">
                {{ c.nome }}<span v-if="detalheTextoLote(detalhes?.[c.id])" class="text-muted-foreground" data-detalhe> ({{ detalheTextoLote(detalhes?.[c.id]) }})</span>
              </li>
            </ul>
            <p class="text-xs text-muted-foreground" data-aviso="em-uso">{{ textoEmUso }}</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- O fim do Excluir: "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />
    <!-- Excluir o que está em uso: a oferta de desativar os recusados que ainda estão ativos. -->
    <div v-if="recusadosAtivos.length" class="flex items-center gap-2 rounded border px-3 py-2 text-xs" role="status" data-aviso="desativar-recusados">
      <span class="min-w-0 flex-1">{{ textoDesativar }}</span>
      <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="desativar-recusados" @click="desativarRecusados">
        Desativar
      </button>
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só. Quatro fileiras no topo (Cadastros ›
         Cadastros › Financeiro › Conta financeira): a partir de 1024px rola por dentro, com o cabeçalho preso. -->
    <div ref="moldura" class="rounded border-[0.75px] overflow-x-auto scroll-pt-10 lg:overflow-auto lg:max-h-[max(240px,calc(100vh-390px))]">
      <table class="tabela-padrao w-full border-collapse" :data-tabela-financeiro="aba">
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- A caixinha de seleção na 1ª coluna (cabeçalho vazio). -->
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] min-w-[96px] px-2 py-[5px]"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <!-- Ocupa também a coluna da caixinha. -->
          <tr v-if="nenhumaLinha">
            <td :colspan="totalColunas" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !linhas.length ? `Nenhum${sub.genero === 'a' ? 'a' : ''} ${sub.singular} cadastrad${sub.genero}` : 'Nenhuma linha' }}
            </td>
          </tr>
          <!-- A linha nova, no alto. -->
          <tr v-if="novo" data-linha="novo">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao"></td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <input
                v-if="c.chave === 'nome'"
                v-model="novo.nome"
                type="text"
                size="1"
                maxlength="100"
                autocomplete="off"
                :readonly="salvando"
                :placeholder="`${c.rotulo} *`"
                :aria-label="`${c.rotulo} *`"
                class="h-6 w-full min-w-0 rounded border bg-background px-1 text-left text-xs"
                data-novo-campo="nome"
                @keydown.enter="salvarNovo"
              />
              <!-- Ativo (marcado) e, ao lado, Salvar e Cancelar. -->
              <div v-else-if="c.chave === 'ativo'" class="flex items-center justify-center gap-1">
                <input v-model="novo.ativo" type="checkbox" class="size-4 shrink-0 accent-primary" :disabled="salvando" :aria-label="c.rotulo" data-novo-ativo />
                <button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar" :disabled="salvando" @click="salvarNovo">Salvar</button>
                <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar" :disabled="salvando" @click="cancelarNovo">Cancelar</button>
              </div>
              <!-- Categoria * (no Banco) e O que a conta pede * (na Categoria): pelo menu. -->
              <PopoverRoot v-else :open="menuDe(c.chave, novo)" @update:open="abrirMenu(c.chave, novo, $event)">
                <PopoverTrigger
                  class="h-6 w-full rounded border bg-background px-1"
                  :class="{ 'text-muted-foreground': !novo[c.chave] }"
                  :disabled="salvando"
                  :data-novo-menu="c.chave"
                >
                  {{ novo[c.chave] ? `${textoDe(novo, c.chave)} *` : `${c.rotulo} *` }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" :data-menu="c.chave" class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <label v-for="o in OPCOES[c.chave]" :key="String(o.valor)" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                      <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="o.valor === novo[c.chave]" @change="escolher(novo, c.chave, o.valor)" />
                      <span>{{ o.rotulo }}</span>
                    </label>
                    <p v-if="!OPCOES[c.chave]?.length" class="px-1 py-1 text-muted-foreground" data-aviso="menu-vazio">Nenhuma categoria de banco ou carteira cadastrada</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
            </td>
          </tr>
          <tr v-for="row in visiveis" :key="row.id" :data-linha="row.id">
            <!-- A caixinha só marca (não abre campo). -->
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <!-- O nome: a célula com o campo por cima, que só aparece no foco. -->
              <template v-if="c.chave === 'nome'">
                {{ row.nome || VAZIO }}
                <label class="absolute inset-0 flex cursor-text items-center px-0.5">
                  <input
                    type="text"
                    maxlength="100"
                    autocomplete="off"
                    :aria-label="c.rotulo"
                    class="h-6 w-full rounded border border-ring bg-background px-1 text-left text-xs opacity-0 outline-none focus:opacity-100"
                    @focus="preencher(row, $event)"
                    @blur="aoSair(row, $event)"
                    @keydown.enter="sair"
                    @keydown.esc="preencher(row, $event); sair($event)"
                  />
                </label>
              </template>
              <PopoverRoot v-else :open="menuDe(c.chave, row)" @update:open="abrirMenu(c.chave, row, $event)">
                <PopoverTrigger class="h-[33px] w-full">{{ textoDe(row, c.chave) || VAZIO }}</PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" :data-menu="c.chave" class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <label v-for="o in OPCOES[c.chave]" :key="String(o.valor)" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                      <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="o.valor === row[c.chave]" @change="escolher(row, c.chave, o.valor)" />
                      <span>{{ o.rotulo }}</span>
                    </label>
                    <p v-if="!OPCOES[c.chave]?.length" class="px-1 py-1 text-muted-foreground" data-aviso="menu-vazio">Nenhuma categoria de banco ou carteira cadastrada</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
